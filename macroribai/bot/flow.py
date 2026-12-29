"""Start sequence: Home village -> Attack -> Find a Match -> Confirm attack.

Each step waits until its snip is visible, then clicks the click point assigned to
that snip (Settings > Click Points > Snip). Stops early if `stop` is set.
"""
import inspect
import os
import re
import threading
import time

import cv2
import numpy as np

from .. import (attacks, config, detect, device, donate, history, leftovers, licensing, log, loot, mouse,
                pick_reward_event, points, replay, smart_attack, snips, stats, treasure, verify, vision, walls)

_EXPECTED_LIC_URL = "https://macroribai-license.attackermax23.workers.dev"
_EXPECTED_LIC_PUBKEY = "26LbUzWBcFEQmQaRAUe3MewQINbEkAp4aFX213jKqQo="


def _assert_licensing_integrity() -> None:
    """When flow is compiled (`.pyd`), verify licensing was not swapped with a spoofed module."""
    if not str(__file__).lower().endswith(".pyd"):
        return
    if (
        not str(getattr(licensing, "__file__", "")).lower().endswith(".pyd")
        or not getattr(licensing, "COMPILED_REQUIRED", False)
        or getattr(licensing, "LICENSE_SERVER_URL", "") != _EXPECTED_LIC_URL
        or getattr(licensing, "PUBLIC_KEY_B64", "") != _EXPECTED_LIC_PUBKEY
        or not licensing.binary_integrity_ok()
    ):
        raise licensing.LicenseError("Application integrity check failed.")

# (what the user sees, snip that proves we're on that screen, what we click)
START_STEPS = [
    ("Home village", "Home_screen", "Clicking attack button"),
    ("Find a Match", "Find_a_Match", "Clicking Find a Match"),
    ("Confirm attack", "confirm_attack", "Clicking Attack"),
]
STEP_TIMEOUT = 10.0   # seconds to wait for each screen
POLL = 0.15           # screenshots already wait for the game; keep extra polling delay short
AFTER_CLICK = 0.15    # only for isolated clicks; chained steps wait for their next screen


HOME_SNIP = "Home_screen"   # zoom out here before clicking Attack
BUILDINGS_SNIP = "Buildings_Heroes_open"  # title in the open Buildings & Heroes side panel
SEARCH_SNIP = "next"        # Next button visible = enemy base loaded, loot readable
SEARCH_TIMEOUT = 30.0       # clouds between bases can take a while
SEARCH_BATTLE = object()     # the search screen turned into a battle before Next appeared
SEARCH_BATTLE_GRACE = 8.0   # End Battle also shows briefly while clouds are loading
NAMES = {"gold": "Gold", "elixir": "Elixir", "dark": "Dark"}
_mine_seen = []          # my last two loot readings at home (to see that the storages stopped growing)
_run_fresh = [True]      # no loot reading yet in this run (Start was just pressed)


def _storage_bar_is_empty(mine, key):
    """True when the live HUD storage bar's left tip is visibly unfilled (rejects false round-thousand full hits)."""
    bars = mine.get("_bar_full") if isinstance(mine, dict) else None
    return isinstance(bars, dict) and bars.get(key) is False


def _stop_reached(mine, stop_at):
    """'Stop when my loot reaches': the text of what was reached (e.g. 'Gold 22,000,000, Dark full') or None.
    stop_at = ({"gold": target, ...}, "any" | "all", {"gold": True, ...}). Each storage counts when it is at its
    target, or - if its 'Max' box is ticked (the third part) - when it is full (two readings in a row the same and
    ending in 000, e.g. 12,500,000) - or, for the very first reading after Start, simply ending in 000: you pressed
    Start while it is full, so it stops at once. The Max ticks travel with the run, they are not read from the settings: an extra
    bot's settings are replaced by the main app's while it runs.
    Mode "all": every storage that has a target or a Max tick must count; "any": one is enough."""
    targets, mode, *rest = stop_at
    max_flags = rest[0] if rest else {}
    _mine_seen.append({k: mine.get(k) for k in ("gold", "elixir", "dark")})
    del _mine_seen[:-2]
    fresh, _run_fresh[0] = _run_fresh[0], False
    n_watched = sum(1 for k in ("gold", "elixir", "dark") if targets.get(k, 0) or max_flags.get(k))
    # one round reading is enough right after Start - and also in mode "all" with 2+ storages watched: all of them
    # ending in 000 at the same time cannot be chance. Otherwise a round number must stay the same twice.
    single_ok = fresh or (mode == "all" and n_watched >= 2)
    watched, met = [], []
    for k in ("gold", "elixir", "dark"):
        target, maxed = targets.get(k, 0), max_flags.get(k)
        if not target and not maxed:
            continue
        watched.append(k)
        if target and (mine.get(k) or 0) >= target:
            met.append(f"{NAMES[k]} {target:,}")
        elif maxed:
            old, new = _mine_seen[0], _mine_seen[-1]
            if (
                new[k]
                and new[k] % 1_000 == 0
                and not _storage_bar_is_empty(mine, k)
                and (single_ok or (len(_mine_seen) == 2 and old[k] == new[k]))
            ):
                met.append(f"{NAMES[k]} full")
    if not watched or not met:
        return None
    return ", ".join(met) if (mode != "all" or len(met) == len(watched)) else None


def _all_storages_full(mine):
    """True when all readable Home storages (at least Gold & Elixir) show a full round value ending in 000."""
    if not mine or mine.get("gold") is None or mine.get("elixir") is None:
        return False
    readable = [k for k in ("gold", "elixir", "dark") if mine.get(k) is not None]
    return len(readable) >= 2 and all(
        mine[k] > 0 and mine[k] % 1_000 == 0 and not _storage_bar_is_empty(mine, k)
        for k in readable
    )


no_walls_seen = [0]      # wall searches in a row that found no walls (one miss must not stop the bot)
ICON_NAME = {"gold": "🪙", "elixir": "🧪", "dark": "🟣"}


def _recording_text(folder):
    """'4 valk eq · recording 2/3' for the history."""
    atk = attacks.load(folder) if folder else None
    if not atk:
        return ""
    return atk["name"] + (f" · recording {atk['recordings'].index(atk['active_recording']) + 1}/{atk['count']}"
                          if atk["count"] > 1 and atk["active_recording"] else "")


class Stopped(Exception):
    pass


def _has_snip(name):
    return name in snips.load_all()


def _find_snip_optional(name, threshold=None):
    """Like detect.find_snip, but returns (False, 0.0) when an optional snip hasn't been captured."""
    try:
        return detect.find_snip(name) if threshold is None else detect.find_snip(name, threshold=threshold)
    except ValueError as e:
        if "missing: snip" in str(e).lower():
            return False, 0.0
        raise


def checkpoint(stop, pause):
    """Raise Stopped if Stop / Shift+Esc was pressed; while paused, wait here (timeouts don't run)."""
    if replay.emergency_pressed():
        stop.set()
    if stop.is_set():
        raise Stopped
    if pause is not None and pause.is_set():
        log.log("Paused")
        while pause.is_set():
            if stop.is_set():
                raise Stopped
            time.sleep(0.1)
        log.log("Resumed")
        return True
    return False


def sleep(seconds, stop, pause=None):
    end = time.monotonic() + max(0.0, float(seconds or 0.0))
    while True:
        rem = end - time.monotonic()
        if checkpoint(stop, pause):
            end = time.monotonic() + max(0.0, rem)
            rem = end - time.monotonic()
        if rem <= 0:
            break
        time.sleep(min(0.1, rem))


def wait_for(snip, stop, pause=None, timeout=STEP_TIMEOUT, *, on_unexpected_battle=None):
    """Wait for a snip, or report an active battle that persists before matchmaking finishes."""
    end = time.time() + timeout
    best = 0.0
    battle_frames = 0
    while time.time() < end:
        if checkpoint(stop, pause):
            end = time.time() + timeout
            battle_frames = 0
        if on_unexpected_battle:
            with device.look(fresh=True):
                found, score = detect.find_snip(snip)
                # End Battle also appears while loading a base. Surrender identifies an active battle.
                active_battle = (not found and _find_snip_optional("surrender")[0]
                                 and not _find_snip_optional(SEARCH_SNIP)[0])
                battle_frames = battle_frames + 1 if active_battle else 0
                if battle_frames == 2:
                    on_unexpected_battle()
                    return False, max(best, score)
        else:
            found, score = detect.find_snip(snip)
        best = max(best, score)
        if found:
            return True, score
        time.sleep(POLL)
    return False, best


def _wait_home_or_chest(stop, pause=None, timeout=STEP_TIMEOUT):
    """Wait for Home_screen, clearing any unexpected Treasure/Battle Bake chest overlay if it pops up on Home."""
    end = time.time() + timeout
    next_chest_check = time.time() + 1.2
    best = 0.0
    while time.time() < end:
        if checkpoint(stop, pause):
            end = time.time() + timeout
        found, score = detect.find_snip(HOME_SNIP)
        best = max(best, score)
        if found:
            return True, score
        now = time.time()
        if score < 0.65 and now >= next_chest_check:
            next_chest_check = now + 1.2
            if dismiss_popups():
                end = time.time() + timeout
                continue
            if treasure.ready():
                check = lambda: checkpoint(stop, pause)
                if treasure.tap_visible():
                    if not treasure.tap_chest(check):
                        return False, best
                    end = time.time() + timeout
                    continue
                if treasure.continue_visible():
                    if not treasure.finish(check):
                        return False, best
                    end = time.time() + timeout
                    continue
        time.sleep(POLL)
    return False, best


def walls_to_upgrade(mine, wall):
    """[(resource, target)] to upgrade now. The upgrade is triggered when any ('any') or every ('all')
    set target is met; once triggered, every resource with a target is spent (gold first, then elixir),
    even one that is still below its own target."""
    if not wall:
        return []
    targets = [(res, wall.get(res)) for res in ("gold", "elixir") if wall.get(res)]
    met = [(res, t) for res, t in targets if (mine.get(res) or 0) >= t]
    trigger = len(met) == len(targets) if wall.get("mode") == "all" else bool(met)
    return targets if targets and trigger else []


def run_start_sequence(stop, pause=None, from_step=0, read_home_loot=None, show_home_loot=None, stop_at=None,
                       wall_gold=None, show_walls=None, timer_stop=None, stop_no_walls=False, on_problem=None):
    """Returns True when all steps were done, False if a screen never showed up.

    from_step lets the bot start mid-way (e.g. already on the Find a Match screen).
    read_home_loot() -> {"gold", "elixir", "dark"}: your own loot, read while zooming out.
    stop_at = ({"gold": n, ...}, "any"|"all"): stop instead of attacking once my loot reaches it.
    wall_gold = {"gold": n, "elixir": m, "mode": "any"|"all"}: when my loot reaches it, upgrade the
    cheapest walls with that resource first (gold, then elixir). 0 = off.
    """
    previous_click = None
    try:
        for label, snip, click_msg in START_STEPS[from_step:]:
            point = points.for_snip(snip)
            if not point:
                log.log(f"No click point assigned to '{snip}' (Settings > Click Points)")
                return False
            log.log(f"Checking {label}...")
            if snip == HOME_SNIP:
                found, score = _wait_home_or_chest(stop, pause)
            elif on_problem and previous_click:
                previous_screen, clicked = previous_click

                def report_unexpected_battle():
                    detail = f"{previous_screen} → {clicked} → In battle. Expected {label}."
                    on_problem("unexpected_battle_transition", detail=detail)

                found, score = wait_for(snip, stop, pause, on_unexpected_battle=report_unexpected_battle)
            else:
                found, score = wait_for(snip, stop, pause)
            if not found:
                log.log(f"{label} not detected ({score:.2f}) - stopped")
                return False
            checkpoint(stop, pause)   # never click while paused
            log.log(f"{label} detected ({score:.2f})")
            if snip == HOME_SNIP:
                mine = {}
                if read_home_loot:
                    # Skip slow Home pinch zoom when we only need HUD loot + Attack (walls zoom after upgrading).
                    log.log("Checking my loot")
                    try:
                        mine.update(read_home_loot())
                    except Exception as e:  # never break the attack because of this
                        mine["error"] = str(e)
                    if "error" in mine or not mine:
                        log.log(f"My loot: could not read ({mine.get('error', 'timeout')})")
                    else:
                        log.log(f"My loot: {fmt_loot(mine)}")
                        history.village(mine)
                        if show_home_loot:
                            show_home_loot(mine)
                        donate_when_full = (
                            bool(config.get("auto_donate"))
                            and str(config.get("auto_donate_mode") or "after_attack") == "when_full"
                        )
                        goal = _stop_reached(mine, stop_at) if stop_at else None
                        if goal:
                            if donate_when_full:
                                log.log(f"My loot reached {goal} - switching to Auto Donate (watch Clan Chat)")
                                history.event("🎁", "Loot full", f"My loot reached {goal} → watching Clan Chat to donate")
                                return DONATE_WATCH
                            log.log(f"My loot reached {goal} - auto stop")
                            stop.by_itself = True      # not you: may turn the PC off
                            stop.reason = f"Target reached: my loot {goal}"
                            stop.set()
                            raise Stopped
                        waiting_full = bool(timer_stop and timer_stop.get("due")
                                            and timer_stop["due"].is_set() and timer_stop.get("require_full"))
                        if waiting_full:
                            if _all_storages_full(mine):
                                log.log("Time limit reached & loot is full - stopping the bot")
                                if callable(timer_stop.get("on_fired")):
                                    timer_stop["on_fired"]()
                                stop.by_itself = True
                                stop.reason = "Time limit reached & loot full"
                                stop.set()
                                raise Stopped
                            if not timer_stop.get("notified"):
                                timer_stop["notified"] = True
                                log.log("Time limit reached - filling storages before stopping (skipping wall upgrades)")
                        if donate_when_full and not stop_at and not waiting_full and _all_storages_full(mine):
                            log.log("Loot is full - switching to Auto Donate (watch Clan Chat)")
                            history.event("🎁", "Loot full", "Storages full → watching Clan Chat to donate")
                            return DONATE_WATCH
                        did_walls = False
                        empty_passes = []               # per resource: did the list have no walls at all?
                        skip_empty = False
                        upgraded_any = False
                        walls.reset_upgrade_cache()      # cache is valid only during this one home visit
                        walls_exhausted = no_walls_seen[0] >= 2
                        wall_passes = ([] if (waiting_full or walls_exhausted)
                                       else walls_to_upgrade(mine, wall_gold))
                        for res, target in wall_passes:
                            if mine.get(res) is None:          # not read this time: skip, never guess
                                log.log(f"My {res} unknown - no wall upgrade with {res} this time")
                                continue
                            if skip_empty:
                                log.log(f"Skipping {res} wall search - no walls found in previous scan")
                                empty_passes.append(True)
                                continue
                            log.log(f"Upgrading walls with {res} (my {res} {mine[res]:,})")
                            did_walls = True
                            try:
                                report_wall_problem = {"on_problem": on_problem} if on_problem else {}
                                upgraded = walls.upgrade_affordable(mine[res], stop, show=show_walls, resource=res,
                                                                    **report_wall_problem)
                                if isinstance(upgraded, (int, float)) and not isinstance(upgraded, bool) and upgraded > 0:
                                    upgraded_any = True
                            except walls.WallError as e:
                                log.log(f"Wall upgrade ({res}): {e}")
                            except walls.WallStopped:
                                raise Stopped
                            empty_passes.append(bool(walls.last_search["no_walls"]))
                            if walls.last_search["no_walls"]:
                                skip_empty = True
                            checkpoint(stop, pause)
                            sleep(0.2, stop, pause)
                        history.flush_walls()
                        if empty_passes:
                            if not upgraded_any and any(empty_passes):
                                no_walls_seen[0] += 1
                                log.log(f"No walls found ({no_walls_seen[0]}/2 attacks in a row)")
                            else:
                                no_walls_seen[0] = 0
                            if no_walls_seen[0] >= 2:      # two attacks in a row: every wall is done, nothing left to do
                                if stop_no_walls:
                                    log.log("No walls left to upgrade - stopping the bot")
                                    stop.by_itself = True
                                    stop.reason = "No walls left to upgrade"
                                    stop.set()
                                    raise Stopped
                                log.log("No walls left to upgrade - continuing to farm")
                        if did_walls:
                            # Wall work leaves Buildings & Heroes covering the right
                            # side. Close it and let the plain village settle before
                            # sending pinch gestures; input sent during the close/camera
                            # animation can be swallowed by the game.
                            if not walls.close_panel(stop):
                                return False
                            checkpoint(stop, pause)
                            found, score = _wait_home_or_chest(stop, pause)
                            if not found:
                                log.log(f"Home village not detected after walls ({score:.2f}) - stopped")
                                return False
                            sleep(0.6, stop, pause)
                            log.log("Zooming out after wall upgrade")
                            mouse.zoom_out(config.get("zoom_out_steps"))
                            sleep(0.7, stop, pause)
                            found, score = _wait_home_or_chest(stop, pause)   # zoom completed on the plain home screen?
                            if not found:
                                log.log(f"Home village not detected after walls ({score:.2f}) - stopped")
                                return False
                else:
                    log.log("Zooming out")
                    mouse.zoom_out(config.get("zoom_out_steps"))
                    sleep(0.5, stop, pause)
            closed_popups = dismiss_popups()
            if closed_popups:                 # a popup appeared on top: close it first
                sleep(0.5, stop, pause)
            if snip == HOME_SNIP and treasure.ready():
                # Clear a chest/reward popup if Star Bonus opened one OR if Battle Bake
                # popped over the village while zooming out / reading home loot.
                check_chest = "star_bonus" in closed_popups or not detect.find_snip(HOME_SNIP)[0]
                if check_chest:
                    for attempt in range(10):
                        checkpoint(stop, pause)
                        if attempt > 0 and detect.find_snip(HOME_SNIP)[0]:
                            break
                        if treasure.tap_visible():
                            treasure.tap_chest(lambda: checkpoint(stop, pause))
                            _wait_home_or_chest(stop, pause)
                            break
                        if treasure.continue_visible():
                            treasure.finish(lambda: checkpoint(stop, pause))
                            _wait_home_or_chest(stop, pause)
                            break
                        if treasure.claim_visible():
                            treasure.collect(lambda: checkpoint(stop, pause))
                            _wait_home_or_chest(stop, pause)
                            break
                        if attempt + 1 < 10:
                            sleep(0.35, stop, pause)
            log.log(click_msg)
            # zoom / loot reading / walls happened since the snip was seen: verify it again now
            if not verify.click(point, lambda: checkpoint(stop, pause), label=label, snip=snip):
                return False
            previous_click = (label, "Find a Match" if snip == "Find_a_Match" else "Attack")
            # The next step waits for its own snip. A fixed one-second sleep
            # here only delayed fast transitions; device.grab already rejects
            # frames captured too soon after the touch.
        log.log("Attack started")
        return True
    except Stopped:
        log.log("Stopped")
        return False


def loot_ok(values, mins, mode):
    """mins of 0 are ignored. mode "any": one resource is enough; "all": every set minimum."""
    wanted = {k: m for k, m in mins.items() if m > 0}
    if not wanted:
        return True
    hits = [values.get(k) is not None and values[k] >= m for k, m in wanted.items()]
    return all(hits) if mode == "all" else any(hits)


def fmt_stop(stop_at):
    """'G Max · E 22,000,000 · D -' for the log: the 'Stop when my loot reaches' targets of a run."""
    targets, _mode, *rest = stop_at
    flags = rest[0] if rest else {}
    return " · ".join(f"{NAMES[k][0]} Max" if flags.get(k) else
                      (f"{NAMES[k][0]} {targets[k]:,}" if targets.get(k) else f"{NAMES[k][0]} -")
                      for k in ("gold", "elixir", "dark"))


def wanted_loot_keys(mins, no_end=None):
    """Resources actively sought (> 0 in mins or no_end). Falls back to all 3 when every filter is 0."""
    keys = tuple(k for k in ("gold", "elixir", "dark")
                 if (mins.get(k) or 0) > 0 or ((no_end or {}).get(k) or 0) > 0)
    return keys or ("gold", "elixir", "dark")


def fmt_loot(values, keys=None):
    active = keys if keys is not None else tuple(k for k in ("gold", "elixir", "dark") if k in values)
    if not active:
        active = ("gold", "elixir", "dark")
    return " · ".join(f"{NAMES[k][0]} {values[k]:,}" if values.get(k) is not None else f"{NAMES[k][0]} ?"
                      for k in active)


def run_search(stop, pause, mins, mode, read_loot, show_loot, skip_first_base=False, read_loot_multiplier=None,
               no_end=None):
    """On the enemy base: read loot; good enough -> stop with 'Target found', else click Next.

    read_loot() -> {"gold", "elixir", "dark"} (int or None); show_loot(values) draws the HUD.
    Returns the target loot when found, SEARCH_BATTLE if a battle starts before Next appears,
    or False when the screen cannot be recognized.
    """
    try:
        point = points.for_snip(SEARCH_SNIP)
        if not point:
            log.log(f"No click point assigned to '{SEARCH_SNIP}' (Settings > Click Points)")
            return False
        scan_keys = wanted_loot_keys(mins, no_end)
        display_keys = wanted_loot_keys(mins)
        try:
            sig = inspect.signature(read_loot)
            accepts_kw = any(p.kind == inspect.Parameter.VAR_KEYWORD for p in sig.parameters.values())
            pass_fresh = accepts_kw or "fresh" in sig.parameters
            pass_keys = accepts_kw or "keys" in sig.parameters
        except (TypeError, ValueError):
            pass_fresh, pass_keys = False, False
        last = None
        bases = 0
        first_base_skipped = False
        while True:
            log.log("Waiting for enemy base...")
            search_end = time.monotonic() + SEARCH_TIMEOUT
            battle_since = None
            best_score = 0.0
            while time.monotonic() < search_end:
                if checkpoint(stop, pause):
                    search_end = time.monotonic() + SEARCH_TIMEOUT
                    battle_since = None
                with device.look():
                    found, score = detect.find_snip(SEARCH_SNIP)
                    in_battle, _battle_score = _find_snip_optional("end_battle")
                best_score = max(best_score, score)
                if found:
                    break
                now = time.monotonic()
                if in_battle:
                    if battle_since is None:
                        battle_since = now
                    elif now - battle_since >= SEARCH_BATTLE_GRACE:
                        log.log("Battle started before the enemy base could be checked")
                        return SEARCH_BATTLE
                else:
                    battle_since = None
                time.sleep(POLL)
            else:
                log.log(f"Enemy base not detected ({best_score:.2f}) - stopped")
                return False

            # The Start toggle is explicit: the event adds a troop card and shifts every recorded
            # slot. Skip the first enemy immediately, before OCR, so the normal slot order is used.
            if skip_first_base and not first_base_skipped:
                first_base_skipped = True
                bases += 1
                history.base_seen()
                log.log("Extra troop event enabled - skipping first base before loot scan")
                if verify.click(point, lambda: checkpoint(stop, pause), timeout=3.0, label="Next",
                                snip=SEARCH_SNIP):
                    last = None
                    continue
                log.log("Extra troop event: could not skip the first base - stopped before attacking")
                return False

            # Zooming is not needed to read the fixed loot HUD: skip zoom on rejected Next bases
            # and zoom out once only after Target found! before attack deployment begins.
            def ready_loot(fresh=False):
                """One base-ready frame: Next and all loot digits must describe the same screenshot."""
                seq0 = loot.read_seq
                call_kw = {}
                if pass_fresh:
                    call_kw["fresh"] = fresh
                if pass_keys:
                    call_kw["keys"] = scan_keys
                with device.look(fresh=fresh):
                    if not detect.find_snip(SEARCH_SNIP)[0]:
                        return None, False, ()
                    vals = read_loot(**call_kw)
                if loot.read_seq != seq0:
                    meta = loot.last_meta
                    return vals, bool(meta.get("all_confident")), tuple(meta.get("ocr_rows") or ())
                return vals, False, ()

            sleep(0.08, stop, pause)
            values, fast_ok, ocr_rows = ready_loot(fresh=True)
            stable = None
            deadline = time.monotonic() + 24.0
            retry_at = time.monotonic() + 8.0
            pressed_again = False
            while time.monotonic() < deadline:   # OCR miss, or still showing the previous base (a slow search)
                if checkpoint(stop, pause):
                    deadline = time.monotonic() + 24.0
                    retry_at = time.monotonic() + 8.0
                complete = values is not None and all(values.get(k) is not None for k in scan_keys)
                # If every resource matched confident digit templates on the first fresh frame and
                # changed from the previous base, skip the redundant second ADB capture/OCR pass.
                if complete and last is not None and values != last and fast_ok:
                    break
                if complete and values != last and values == stable:
                    break                       # two fresh, complete, identical base-ready frames
                stable = dict(values) if complete and values != last else None
                if last is not None and values == last and time.monotonic() >= retry_at and not pressed_again:
                    pressed_again = True      # the first Next may not have registered
                    if detect.find_snip(SEARCH_SNIP)[0]:
                        log.log("Still the previous base - pressing Next again")
                        verify.click(point, lambda: checkpoint(stop, pause), timeout=3.0, label="Next",
                                     snip=SEARCH_SNIP)
                sleep(0.15, stop, pause)
                values, fast_ok, ocr_rows = ready_loot(fresh=True)
            else:
                log.log("No new base after 24 s - using what the screen shows")
                values = values or {k: None for k in scan_keys}
            bases += 1
            history.base_seen()
            display_values = {k: values.get(k) for k in display_keys if k in values}
            show_loot(display_values or values)
            ocr_note = f" [OCR: {', '.join(ocr_rows)}]" if ocr_rows else ""
            log.log(f"Base {bases}: {fmt_loot(values, keys=display_keys)}{ocr_note}")
            if loot_ok(values, mins, mode):
                log.log("Target found!")
                try:
                    log.log("Zooming out before attack")
                    mouse.zoom_out(config.get("zoom_out_steps"))
                except Exception as e:
                    log.log(f"Search zoom unavailable: {e}")
                return values or True        # the base's loot (used by "don't auto end if ...")
            checkpoint(stop, pause)
            log.log("Loot too low - clicking Next")
            clicked_next = verify.click(point, lambda: checkpoint(stop, pause), timeout=3.0,
                                        label="Next", snip=SEARCH_SNIP)
            if not clicked_next:
                # If Next already disappeared into clouds/battle, keep moving rather than stalling on `last`.
                last = values if not detect.find_snip(SEARCH_SNIP)[0] else last
                continue
            last = values
            # The outer loop immediately waits for the next base and only
            # accepts changed, complete loot, so no fixed one-second delay.
    except Stopped:
        log.log("Stopped")
        return False


def run_attack(stop, pause, folder, trace=None, event_extra_troops=False, override_pts=None, on_problem=None):
    """Replay the chosen recorded attack or run Smart Auto-Deploy. Returns True when it played to the end."""
    if folder:
        attacks.choose(folder)                       # several recordings in the folder: one at random
    if smart_attack.is_smart_attack(folder):
        try:
            return smart_attack.run(
                stop, pause, preset_name=folder, check=lambda: checkpoint(stop, pause),
                override_pts=override_pts, on_problem=on_problem,
            )
        except Stopped:
            log.log("Stopped")
            return False
        except Exception as e:
            log.log(f"Smart Auto-Deploy error: {e}")
            if on_problem:
                on_problem("smart_error")
            return False
    atk = attacks.load(folder) if folder else None
    if not atk or not atk["events"]:
        log.log("No attack selected, or its folder has no recording (Settings > Attacks)")
        return False
    which = f" · recording {atk['recordings'].index(atk['active_recording']) + 1}/{atk['count']}"         if atk["count"] > 1 else ""
    log.log(f"Performing attack: {atk['name']}{which} ({atk['duration']:.0f}s)")
    try:
        replay.play(atk["events"], stop, pause, trace=trace, event_slots=event_extra_troops)
    except replay.Stopped:
        log.log("Stopped")
        return False
    pick_reward_event.pick_reward_if_visible(lambda: checkpoint(stop, pause))
    # Event Slot 2 is intentionally left alone during the recording. Once the
    # recording has finished, deploy any remaining bonus event troop cards using
    # Smart Auto-Deploy perimeter + verification before battle auto-end starts.
    if event_extra_troops:
        try:
            smart_attack.deploy_event_troops(lambda: checkpoint(stop, pause))
        except Stopped:
            log.log("Stopped")
            return False
        except Exception as e:
            # The event helper must never discard an otherwise completed recorded attack.
            log.log(f"Event troops: deploy check unavailable ({e}) - recorded attack kept")
    log.log("Attack deployed")
    return True


END_SNIPS = ("surrender", "end_battle")   # End Battle before anything is deployed, Surrender after
CONFIRM_SNIP = "okay_surrender"
RETURN_SNIP = "return_home"
RETURN_SNIPS = (RETURN_SNIP, "Unable_return_home")    # after a battle - or the search screen's 'Unable to attack Village!' 
BATTLE_TIMEOUT = 240.0                    # a battle lasts at most 3 minutes (+ margin)
STALL_SECONDS = 25.0                      # nothing that looks like a battle for this long: go and look at the screen


def _point(snip, *fallback_names):
    """Click point assigned to `snip`, else a click point with one of the given names."""
    name = points.for_snip(snip)
    if name:
        return name
    pts = config.get("points") or {}
    return next((n for n in (snip, *fallback_names) if n in pts), None)


def wait_any(snip_names, stop, pause=None, timeout=STEP_TIMEOUT):
    """Poll until one of the snips is visible. Returns (name or None, best_score)."""
    end = time.time() + timeout
    best = 0.0
    while time.time() < end:
        if checkpoint(stop, pause):
            end = time.time() + timeout
        name, score = detect.find_first(snip_names)
        best = max(best, score)
        if name:
            return name, score
        time.sleep(POLL)
    return None, best


def _click_detected(seen, score, snip_names, label, stop, pause, fallback_point=None):
    """Verify and click an already-detected snip. Returns True if clicked."""
    point = _point(seen, *(tuple(snip_names) + ((fallback_point,) if fallback_point else ())))
    if not point:
        log.log(f"No click point for '{seen}' (Settings > Click Points)")
        return False
    checkpoint(stop, pause)   # never click while paused
    log.log(f"{label} detected ({score:.2f}) - clicking")
    if not verify.click(point, lambda: checkpoint(stop, pause), label=label, snip=seen):
        return False
    sleep(AFTER_CLICK, stop, pause)
    return True


def _click_when_seen(snip_names, label, stop, pause, fallback_point=None, timeout=STEP_TIMEOUT):
    """Wait until one of `snip_names` is detected, then click its point. Returns True if clicked."""
    log.log(f"Checking {label}...")
    seen, score = wait_any(snip_names, stop, pause, timeout)
    if not seen:
        log.log(f"{label} not detected ({score:.2f}) - stopped")
        return False
    return _click_detected(seen, score, snip_names, label, stop, pause, fallback_point)


def _end_battle_to_home(stop, pause):
    """Leave scouting via End Battle (no troops deployed) and wait until back at Home."""
    if not _click_when_seen(("end_battle", "surrender"), "End Battle", stop, pause, fallback_point="surrender"):
        return False
    targets = (HOME_SNIP,) + RETURN_SNIPS + (CONFIRM_SNIP,)
    end = time.time() + 20.0
    best = 0.0
    while time.time() < end:
        if checkpoint(stop, pause):
            end = time.time() + 20.0
        seen, score = detect.find_first(targets)
        best = max(best, score)
        if seen == HOME_SNIP:
            log.log("Back home")
            return True
        if seen in RETURN_SNIPS:
            return _go_home(stop, pause)
        if seen == CONFIRM_SNIP:
            if not _click_detected(seen, score, (CONFIRM_SNIP,), "Surrender confirm", stop, pause):
                return False
            post, post_score = wait_any((HOME_SNIP,) + RETURN_SNIPS, stop, pause, timeout=20.0)
            if post == HOME_SNIP:
                log.log("Back home")
                return True
            if post in RETURN_SNIPS:
                return _go_home(stop, pause)
            log.log(f"Home village not detected after End Battle ({post_score:.2f})")
            return False
        if dismiss_popups():
            continue
        time.sleep(POLL)
    log.log(f"Home village not detected after End Battle ({best:.2f})")
    return False


def _end_battle_and_go_home(stop, pause):
    """Click Surrender -> Confirm, or exit straight to Return Home if the battle already ended."""
    pick_reward_event.pick_reward_if_visible(lambda: checkpoint(stop, pause), deploy_bonus=False)
    steps = (
        (END_SNIPS, "Surrender / End Battle", "surrender"),
        ((CONFIRM_SNIP,), "Surrender confirm", None),
    )
    for snips_to_wait, label, fallback_point in steps:
        log.log(f"Checking {label}...")
        seen, score = wait_any(tuple(snips_to_wait) + RETURN_SNIPS, stop, pause, STEP_TIMEOUT)
        if seen in RETURN_SNIPS:
            log.log("Battle already ended (Return Home visible) - returning home")
            return _go_home(stop, pause)
        if not seen:
            log.log(f"{label} not detected ({score:.2f}) - stopped")
            return False
        if not _click_detected(seen, score, snips_to_wait, label, stop, pause, fallback_point):
            return False
    return _go_home(stop, pause)


def _go_home(stop, pause):
    end = time.time() + 20.0
    while time.time() < end:                                 # Return Home - or, in the Treasure Hunt event, a chest
        checkpoint(stop, pause)
        if pick_reward_event.pick_reward_if_visible(lambda: checkpoint(stop, pause)):
            end = max(end, time.time() + 12.0)
            continue
        if treasure.claim_visible():
            return bool(treasure.collect(lambda: checkpoint(stop, pause)))
        if treasure.tap_visible():
            return bool(treasure.tap_chest(lambda: checkpoint(stop, pause)))
        if treasure.continue_visible():
            return bool(treasure.finish(lambda: checkpoint(stop, pause)))
        if any(_find_snip_optional(n)[0] for n in RETURN_SNIPS):
            break
        sleep(0.4, stop, pause)
    if _click_when_seen(RETURN_SNIPS, "Return Home", stop, pause, timeout=20.0):
        # Do not declare success while the result screen is still animating
        # away. Otherwise the main loop sees Return Home again and clicks it a
        # second time, sometimes wasting a full recovery timeout.
        found, score = wait_for(HOME_SNIP, stop, pause, timeout=20.0)
        if found:
            log.log("Back home")
            return True
        log.log(f"Home village not detected after Return Home ({score:.2f})")
    return False


def _already_attacked(read_percent):
    """Was this battle already attacked? Damage above 0%, or troop cards already used (grey) in the bar.
    The End Battle button alone does not tell: it also shows when the troops are gone."""
    try:
        pct = read_percent()
        if pct:
            log.log(f"Battle is already at {pct}% - the attack was already deployed")
            return True
        if any(state == "used" for _i, _c, state in leftovers.scan()):
            log.log("Troop cards are already used - the attack was already deployed")
            return True
    except Exception:
        pass
    return False


FAST_SNIP = "fast_forward"       # the 1x speed button of a battle
STALLED_BATTLE_SECONDS = 12.0


def _stalled_battle_seconds():
    """Configured stalled-battle surrender timeout in seconds (clamped to 5..120)."""
    raw = config.get("stalled_battle_seconds")
    try:
        value = float(STALLED_BATTLE_SECONDS if raw is None or raw == "" else raw)
    except (TypeError, ValueError):
        value = STALLED_BATTLE_SECONDS
    return max(5.0, min(120.0, value))


def _speed_up():
    """Tap the 1x button (it becomes 2x). True once tapped. It is found by its picture, wherever it sits."""
    if not detect.find_snip(FAST_SNIP)[0]:
        return False
    spot = detect.locate_snip(FAST_SNIP, 0.7)
    if not spot:
        return False
    mouse.click_xy(*spot[1])
    log.log("Fast forward (1x) tapped to speed up the battle")
    time.sleep(0.5)
    return True


def _stall_update(previous, changed_at, current, now, limit=STALLED_BATTLE_SECONDS):
    """Track a valid destruction reading. None never starts or advances the stall timer."""
    if current is None:
        return previous, changed_at, False
    if previous is None or current != previous:
        return current, now, False
    return previous, changed_at, changed_at is not None and now - changed_at >= limit


def _wait_for_leftovers(stop, pause=None):
    """Block every explicit battle end until leftover input and its settle delay are complete."""
    announced = False
    while leftovers.is_deploying():
        if not announced:
            log.log("Waiting for leftover troop deployment before ending battle")
            announced = True
        sleep(0.15, stop, pause)


def run_battle(stop, pause, target_pct, read_percent, check_remaining=None):
    """After deploying: end at `target_pct`% (None = let it finish), then Return Home.

    read_percent() -> int or None. Returns True when back home.
    """
    try:
        end = time.time() + BATTLE_TIMEOUT
        last = None
        speeding = bool(config.get("fast_forward"))
        end_stalled = bool(config.get("end_stalled_battle"))
        progress_pct = None
        progress_changed_at = None
        lost_since = None                                    # since when the screen shows nothing of a battle
        while time.time() < end:
            pause_t0 = time.time()
            if checkpoint(stop, pause):
                paused_secs = max(0.0, time.time() - pause_t0)
                smart_attack.delay_bk_ability_check(paused_secs)
                end = time.time() + BATTLE_TIMEOUT
                lost_since = None
                if progress_pct is not None:
                    progress_changed_at = time.time()         # paused time never counts as a stalled battle
            if pick_reward_event.pick_reward_if_visible(lambda: checkpoint(stop, pause)):
                lost_since = None
                if progress_pct is not None:
                    progress_changed_at = time.time()
                continue
            if pick_reward_event.has_pending_bonus_recheck():
                pick_reward_event.recheck_pending_bonus_units(lambda: checkpoint(stop, pause))
            if smart_attack.bk_ability_check_due():
                smart_attack.check_and_activate_bk_ability(lambda: checkpoint(stop, pause))
            if speeding:
                speeding = not _speed_up()               # until it has been tapped once
            if detect.find_snip(RETURN_SNIP)[0]:            # battle already over
                log.log("Battle ended")
                history.battle_end("finished", last)
                return _go_home(stop, pause)
            if treasure.claim_visible():                    # Treasure Hunt: the result screen has a chest to claim
                log.log("Battle ended")
                history.battle_end("finished", last)
                return bool(treasure.collect(lambda: checkpoint(stop, pause)))   # then the loop finds the next screen
            pct = read_percent() if (target_pct or end_stalled) else None
            if pct is not None and last is not None and (pct - last) >= 45:
                sleep(0.35, stop, pause)
                confirm_pct = read_percent()
                if confirm_pct is None or abs(confirm_pct - pct) > 12:
                    pct = confirm_pct
            now = time.time()
            stall_secs = _stalled_battle_seconds()
            progress_pct, progress_changed_at, stalled = _stall_update(
                progress_pct, progress_changed_at, pct, now, limit=stall_secs)
            if pct is None:
                # still a battle? (the Surrender / End Battle button is there) - if not, e.g. a popup covers it
                if any(_find_snip_optional(n)[0] for n in END_SNIPS):
                    lost_since = None
                else:
                    lost_since = lost_since or time.time()
                    if time.time() - lost_since > STALL_SECONDS:
                        log.log(f"Nothing like a battle on the screen for {STALL_SECONDS:.0f} s - checking the screen")
                        return False                         # the main loop scans; unknown screen = stop + recording
            else:
                lost_since = None
            if target_pct:
                if pct is not None and pct != last:
                    log.log(f"Destruction: {pct}% (end at {target_pct}%)")
                    last = pct
                if pct is not None and pct >= target_pct:
                    _wait_for_leftovers(stop, pause)
                    pick_reward_event.pick_reward_if_visible(lambda: checkpoint(stop, pause), deploy_bonus=False)
                    if pick_reward_event.has_pending_bonus_recheck():
                        pick_reward_event.recheck_pending_bonus_units(lambda: checkpoint(stop, pause))
                    if check_remaining:
                        check_remaining()
                    log.log(f"Reached {pct}% - ending battle")
                    history.battle_end("surrendered", pct, target_pct)
                    return _end_battle_and_go_home(stop, pause)
            if end_stalled and stalled:
                _wait_for_leftovers(stop, pause)
                pick_reward_event.pick_reward_if_visible(lambda: checkpoint(stop, pause), deploy_bonus=False)
                if pick_reward_event.has_pending_bonus_recheck():
                    if pick_reward_event.recheck_pending_bonus_units(lambda: checkpoint(stop, pause)) > 0:
                        progress_changed_at = time.time()
                        continue
                if check_remaining:
                    check_remaining()
                log.log(f"Destruction stayed at {pct}% for {stall_secs:.0f}s - ending battle")
                history.battle_end("surrendered", pct)
                return _end_battle_and_go_home(stop, pause)
            sleep(1.0, stop, pause)
        log.log("Battle did not finish in time - stopped")
        return False
    except Stopped:
        log.log("Stopped")
        return False
    finally:
        smart_attack.clear_bk_ability()


# ---------------------------------------------------------------------------
# Main loop: works from any screen. Each round: find out where the game is,
# continue from there, and after Return Home start over.
# ---------------------------------------------------------------------------
# (stage, snips that prove it) in the order they are checked
STAGES = [
    ("reload", ("Connection_lost_reload",)),     # connection lost / reload game
    ("surrender_confirm", ("okay_surrender",)),  # surrender popup is open
    ("return_home", RETURN_SNIPS),
    ("treasure_claim", ("Treasure_claim",)),         # Treasure Hunt event: result screen with Claim Reward
    ("treasure_continue", ("Treasure_continue",)),   # ... and the item screen with Continue
    ("search", ("next",)),               # before End Battle: that button also shows while searching
    ("confirm", ("confirm_attack",)),
    ("find_match", ("Find_a_Match",)),
    ("buildings", (BUILDINGS_SNIP,)),     # home village with Buildings & Heroes still open
    ("home", ("Home_screen",)),
    ("pick_reward", ()),                 # event modal: "Pick a Reward!" overlays End Battle / Surrender
    ("battle_new", ("end_battle",)),     # in battle, nothing deployed yet (button says End Battle)
    ("battle", ("surrender",)),          # troops deployed (button says Surrender)
    ("treasure_tap", ()),                # 'Tap!' chest/rolling-pin screen (checked after normal stages)
]
STAGE_LABEL = {"reload": "Connection lost", "surrender_confirm": "Surrender confirm",
               "return_home": "Battle over", "battle": "In battle", "battle_new": "In battle (not deployed yet)",
               "pick_reward": "Pick a Reward",
               "search": "Enemy base (searching)", "treasure_claim": "Treasure Hunt: claim reward",
               "treasure_tap": "Treasure Hunt: chest", "treasure_continue": "Treasure Hunt: item",
               "confirm": "Confirm attack", "find_match": "Find a Match",
               "buildings": "Buildings & Heroes open", "home": "Home village"}
DETECT_TIMEOUT = 30.0   # e.g. clouds or loading screens
MAX_FAILS = 3           # steps in a row that may fail (each followed by a fresh screen scan) before stopping


POPUP_PREFIX = "popup_"   # any snip named popup_... is a popup to close: its centre (the button) is clicked


def _find_star_bonus_button(region):
    """Locate the green Claim/Okay button on the updated 'Star Bonus received!' modal when the old snip misses."""
    gx, gy, gw, gh = region
    hdr_img = device.grab((gx + int(gw * 0.28), gy + int(gh * 0.13), gx + int(gw * 0.72), gy + int(gh * 0.26)))
    btn_img = device.grab((gx + int(gw * 0.38), gy + int(gh * 0.71), gx + int(gw * 0.62), gy + int(gh * 0.86)))
    if hdr_img is None or btn_img is None:
        return None
    hdr = cv2.cvtColor(np.array(hdr_img), cv2.COLOR_RGB2BGR)
    btn = cv2.cvtColor(np.array(btn_img), cv2.COLOR_RGB2BGR)
    hhsv = cv2.cvtColor(hdr, cv2.COLOR_BGR2HSV)
    bhsv = cv2.cvtColor(btn, cv2.COLOR_BGR2HSV)
    white_cov = float(((hhsv[:, :, 1] < 55) & (hhsv[:, :, 2] > 210)).mean())
    gmask = ((bhsv[:, :, 0] >= 35) & (bhsv[:, :, 0] <= 85) & (bhsv[:, :, 1] >= 120) & (bhsv[:, :, 2] >= 120))
    if white_cov < 0.05 or float(gmask.mean()) < 0.12:
        return None
    if not re.search(r"star\s*bonus", vision.read_text(hdr) or "", re.I):
        return None
    ys, xs = np.where(gmask)
    return (int(gx + gw * 0.38 + (xs.min() + xs.max()) / 2), int(gy + gh * 0.71 + (ys.min() + ys.max()) / 2))


def _find_bank_rewards_button(region):
    """Locate the green Continue button on 'Hoggy Bank Rewards' / Season Bank summary screens."""
    # Check the green Continue pill first so white clouds / bright villages skip OCR completely.
    btn_spot = treasure.find_continue_button(region)
    if not btn_spot:
        return None
    gx, gy, gw, gh = region
    hdr_img = device.grab((gx + int(gw * 0.24), gy + int(gh * 0.06), gx + int(gw * 0.76), gy + int(gh * 0.24)))
    if hdr_img is None:
        return None
    hdr = cv2.cvtColor(np.array(hdr_img), cv2.COLOR_RGB2BGR)
    hhsv = cv2.cvtColor(hdr, cv2.COLOR_BGR2HSV)
    if float(((hhsv[:, :, 1] < 55) & (hhsv[:, :, 2] > 210)).mean()) < 0.02:
        return None
    if not re.search(r"(?:hoggy|season)\s*bank|bank\s*rewards", vision.read_text(hdr) or "", re.I):
        return None
    return btn_spot


def _find_npc_dialogue_button(region):
    """Locate a Clash NPC tutorial/event speech bubble covering the lower-left Attack button."""
    gx, gy, gw, gh = region
    bub_img = device.grab((gx + int(gw * 0.26), gy + int(gh * 0.50), gx + int(gw * 0.48), gy + int(gh * 0.63)))
    adj_img = device.grab((gx + int(gw * 0.55), gy + int(gh * 0.50), gx + int(gw * 0.78), gy + int(gh * 0.63)))
    if bub_img is None or adj_img is None:
        return None
    bhsv = cv2.cvtColor(np.array(bub_img), cv2.COLOR_RGB2HSV)
    ahsv = cv2.cvtColor(np.array(adj_img), cv2.COLOR_RGB2HSV)
    bub_white = float(((bhsv[:, :, 1] <= 35) & (bhsv[:, :, 2] >= 215)).mean())
    bub_dark = float((bhsv[:, :, 2] <= 85).mean())
    adj_white = float(((ahsv[:, :, 1] <= 35) & (ahsv[:, :, 2] >= 215)).mean())
    if bub_white >= 0.55 and 0.02 <= bub_dark <= 0.35 and adj_white <= 0.20:
        return (int(gx + gw * 0.37), int(gy + gh * 0.56))
    return None


def dismiss_popups():
    """Close one visible popup using a shared frame.

    Repeated detection cycles close stacked popups safely; scanning/clicking all
    matches from a now-stale frame could otherwise hit the screen underneath.
    """
    region = config.get("game_region")
    if not region:
        return []
    listed = set(config.get("popups") or [])
    closed = []
    candidates = [(name, info) for name, info in snips.load_all().items()
                  if name.startswith(POPUP_PREFIX) or name in listed]
    # Detect all candidates on one frame, then close one. The screen changes
    # after that click, so the next detect_stage cycle handles another popup.
    visible = None
    star_btn = None
    bank_btn = None
    npc_btn = None
    with device.look():
        for name, info in candidates:
            if detect.find_snip(name)[0]:
                visible = (name, info)
                break
        if not visible and ("star_bonus" in listed or not listed):
            star_btn = _find_star_bonus_button(region)
        if not visible and not star_btn:
            bank_btn = _find_bank_rewards_button(region)
        if not visible and not star_btn and not bank_btn:
            npc_btn = _find_npc_dialogue_button(region)
    if visible:
        name, info = visible
        label = name[len(POPUP_PREFIX):] if name.startswith(POPUP_PREFIX) else name
        log.log(f"Closing popup: {label}")
        point = points.for_snip(name)
        if point:
            mouse.click_point(point)
        else:
            x, y, w, h = snips.to_screen(info["images"][0]["rel"], region)
            mouse.click_xy(x + w / 2, y + h / 2)
        time.sleep(AFTER_CLICK)
        closed.append(name)
    elif star_btn:
        log.log("Closing popup: star_bonus (Claim)")
        mouse.click_xy(*star_btn)
        time.sleep(AFTER_CLICK)
        closed.append("star_bonus")
    elif bank_btn:
        log.log("Closing popup: bank_rewards (Continue)")
        mouse.click_xy(*bank_btn)
        time.sleep(AFTER_CLICK)
        closed.append("bank_rewards")
    elif npc_btn:
        log.log("Closing popup: npc_dialogue")
        mouse.click_xy(*npc_btn)
        time.sleep(AFTER_CLICK)
        closed.append("npc_dialogue")
    return closed


def close_buildings_panel(stop, pause=None):
    """Close an open Buildings & Heroes panel using its fixed header X.

    The title snip is deliberately separate from the wall-list reader: this
    recovery also works when the list is scrolled, filtered, or a building is
    selected, which used to make the whole screen look unknown.
    """
    region = config.get("game_region")
    if not region:
        return False
    gx, gy, gw, gh = region
    log.log("Buildings & Heroes is open - closing it")
    mouse.click_xy(gx + gw * walls.PANEL_CLOSE_REL[0], gy + gh * walls.PANEL_CLOSE_REL[1])
    end = time.time() + 4.0
    while time.time() < end:
        checkpoint(stop, pause)
        time.sleep(POLL)
        if not detect.find_snip(BUILDINGS_SNIP)[0]:
            log.log("Buildings & Heroes closed - back at Home village")
            return True
    log.log("Buildings & Heroes stayed open")
    return False


RELOAD_SNIP = "Connection_lost_reload"
RELOAD_WAIT = 120.0       # after Reload Game: wait this long for the home village
DISCONNECT_WAIT = 60.0    # steps keep failing: the game may be frozen - wait this long for its 'disconnected' popup
GAME_RESTARTS = 3         # in a row: how many times the game is closed and opened again before giving up
EMULATOR_RESTARTS = 2     # in a row: how many times LDPlayer itself is restarted when game restarts fail
RESTART_WAIT = 150.0      # after opening the game again: wait this long for the home village


def _wait_disconnected(stop, pause):
    """The game doesn't react (taps do nothing) and no popup yet: when it finally says 'You have been disconnected
    due to inactivity', Reload Game gets it going again. True when that popup showed up."""
    log.log(f"The game does not react - waiting up to {DISCONNECT_WAIT / 60:.0f} minutes for the 'disconnected' popup")
    end = time.time() + DISCONNECT_WAIT
    try:
        while time.time() < end:
            checkpoint(stop, pause)
            with device.look():
                if _find_snip_optional(RELOAD_SNIP)[0] or _find_connection_retry():
                    return True
            sleep(3.0, stop, pause)
    except Stopped:
        return False
    return False


def _find_connection_retry():
    """Find the Try Again button by matching the native Connection lost dialog's text and button together."""
    region = device.current_region()
    if not region:
        return None
    gx, gy, width, height = region
    left, top = gx + round(width * 0.14), gy + round(height * 0.29)
    raw = device.grab((left, top, gx + round(width * 0.86), gy + round(height * 0.72)))
    if raw is None:
        return None
    shot = cv2.cvtColor(np.array(raw), cv2.COLOR_RGB2GRAY)
    path = os.path.join(snips.SNIP_DIR, "connection_retry_dialog.png")
    for scale in (1.0, 0.90, 1.10, 0.80, 1.20):
        template = cv2.cvtColor(detect._scaled(path, round(width * scale), 960), cv2.COLOR_BGR2GRAY)
        th, tw = template.shape
        if th > shot.shape[0] or tw > shot.shape[1]:
            continue
        matches = cv2.matchTemplate(shot, template, cv2.TM_CCOEFF_NORMED)
        _, score, _, (x, y) = cv2.minMaxLoc(matches)
        if score >= 0.78:
            return left + x + round(tw * 0.113), top + y + round(th * 0.897)
    return None


def _back_to_home(stop, pause):
    """The step did nothing (e.g. Attack does not start the search): press Back until the home village shows."""
    for _ in range(3):
        if detect.find_snip(HOME_SNIP)[0]:
            return True
        device.back()
        sleep(1.5, stop, pause)
    return bool(detect.find_snip(HOME_SNIP)[0])


def _wait_home(stop, pause):
    """After the game was opened again: popups away, wait for the home village."""
    started = time.time()
    end = started + RESTART_WAIT
    last_open_check = started
    restarted_loading = False
    while time.time() < end:
        checkpoint(stop, pause)
        try:
            if detect.find_snip(HOME_SNIP)[0]:
                return True
            dismiss_popups()
            now = time.time()
            if device.on() and not restarted_loading and now - started >= 55.0:
                restarted_loading = True
                log.log("Still on loading screen - closing and reopening Clash of Clans...")
                device.restart_game()
            elif device.on() and now - last_open_check >= 20.0:
                last_open_check = now
                if device.game_in_front() is False:
                    device.open_game()
        except device.DeviceError:
            if device.on():
                try:
                    device.reconnect()
                    device.start_stream()
                except Exception:
                    pass
        sleep(3.0, stop, pause)
    return False


def _try_emulator_restart(state, stop, pause, reason):
    """Restart the bot's LDPlayer instance when game restarts / ADB are wedged. True when LDPlayer rebooted."""
    if not device.on() or state.get("emu_restarts", 0) >= EMULATOR_RESTARTS:
        return False
    state["emu_restarts"] = state.get("emu_restarts", 0) + 1
    log.log(f"{reason} - restarting LDPlayer ({state['emu_restarts']}/{EMULATOR_RESTARTS})")
    if not device.restart_emulator(stop):
        return False
    state["restarts"] = 0
    if not _wait_home(stop, pause):
        log.log("The home village did not show after restarting LDPlayer")
    return True


def _recover(fails, state, stop, pause):
    """After a failed step: 'scan' (look at the screen again), 'reset' (the game/emulator was reopened, start
    counting again) or 'stop'. 2nd failure in a row: back to home. 3rd+: restart game, then LDPlayer."""
    if fails == 2 and device.on():
        log.log("It did not work twice - going back to the home village to start again")
        _back_to_home(stop, pause)
        return "scan"
    if fails >= MAX_FAILS:
        if device.on() and state["restarts"] < GAME_RESTARTS:
            state["restarts"] += 1
            log.log(f"Still nothing - closing and opening the game again ({state['restarts']}/{GAME_RESTARTS})")
            if device.restart_game():
                if not _wait_home(stop, pause):
                    log.log("The home village did not show after opening the game")
                return "reset"
        if _try_emulator_restart(state, stop, pause, "Game still not responding"):
            return "reset"
        if _wait_disconnected(stop, pause):                # a frozen game shows 'disconnected' a little later
            return "reload"
        return "stop"
    return "scan"


def _ensure_game_open(stop, pause):
    """Background mode: Clash of Clans is closed or behind another app (e.g. the LDPlayer home screen): open it, like
    tapping its icon, and wait for the village. True when it had to be opened."""
    if not device.on() or device.game_in_front() is not False:
        return False
    log.log("Clash of Clans is not open (the LDPlayer home?) - opening it")
    if not device.open_game():
        return False
    if not _wait_home(stop, pause):
        log.log("The village did not show after opening the game")
    return True


def _unknown_screen(state, stop, pause):
    """A screen nobody taught the bot (e.g. frozen loading or league popup): press Back once, restart the
    game up to GAME_RESTARTS times, then restart LDPlayer before giving up. Returns 'retry' or 'stop'."""
    state["unknown"] += 1
    if not device.on() and state["unknown"] == 1:
        from .. import launcher
        log.log("Screen unknown - bringing LDPlayer to front and re-checking")
        launcher.focus_instance(device.active_serial())
        device.refresh_screen_region(persist=False)
        sleep(0.4, stop, pause)
        return "retry"
    if device.on():
        if state["unknown"] == 1:
            log.log("Screen unknown - pressing Back to get to the home village")
            _back_to_home(stop, pause)
            return "retry"
        if state["unknown"] >= 2:
            if state["restarts"] < GAME_RESTARTS:
                state["restarts"] += 1
                log.log(f"Screen still unknown - closing and opening the game again ({state['restarts']}/{GAME_RESTARTS})")
                if device.restart_game():
                    _wait_home(stop, pause)
                    return "retry"
            if _try_emulator_restart(state, stop, pause, "Screen still unknown"):
                state["unknown"] = 0
                return "retry"
    log.log("Screen unknown - stopped")
    return "stop"


def detect_stage(stop, pause=None, timeout=DETECT_TIMEOUT):
    """Which screen the game is on. Waits through clouds/loading. Returns stage name or None."""
    end = time.time() + timeout
    while time.time() < end:
        if checkpoint(stop, pause):
            end = time.time() + timeout
        if dismiss_popups():                     # e.g. Star Bonus: close it, then look again
            continue
        use_treasure = treasure.ready()          # the event screens are only looked for while the switch is ON
        matched = None
        with device.look():
            for stage, names in STAGES:
                if stage in treasure.STAGES and not use_treasure:
                    continue
                if stage == "treasure_claim":
                    if _has_snip(treasure.CLAIM_SNIP) and detect.find_snip_match(treasure.CLAIM_SNIP)[0]:
                        matched = stage
                        break
                    continue
                if stage == "treasure_continue":
                    if _has_snip(treasure.CONTINUE_SNIP) and detect.find_snip_match(treasure.CONTINUE_SNIP)[0]:
                        matched = stage
                        break
                    continue
                if stage == "treasure_tap":
                    if treasure.tap_visible():
                        matched = stage
                        break
                    continue
                if stage == "pick_reward":
                    if pick_reward_event.pick_reward_visible():
                        matched = stage
                        break
                    continue
                for name in names:
                    if _find_snip_optional(name)[0]:
                        if stage == "surrender_confirm" and _find_snip_optional(HOME_SNIP)[0]:
                            continue    # that Okay belongs to a home popup, not a surrender
                        matched = stage
                        break
                if stage == "reload" and not matched and _find_connection_retry():
                    matched = stage
                if matched:
                    break
            if not matched and use_treasure:
                # Shifted event buttons only run multi-scale band matching when fast exact snips and Tap! missed.
                if treasure.claim_visible():
                    matched = "treasure_claim"
                elif treasure.continue_visible():
                    matched = "treasure_continue"
        if matched == "battle_new":
            # "End Battle" also shows while the next enemy base is loading.
            wait_end = time.time() + 8.0
            while time.time() < wait_end:
                checkpoint(stop, pause)
                if detect.find_snip(SEARCH_SNIP)[0]:
                    log.log("Still searching for a base (not a battle)")
                    return "search"
                time.sleep(POLL)
        if matched:
            return matched
        time.sleep(POLL)
    return None


SKIP_ATTACK = "skip_attack"
DONATE_WATCH = "donate_watch"


def run_loop(stop, pause, mins, mode, attack, end_pct, read_loot, show_loot, read_percent, on_target=None,
             read_home_loot=None, show_home_loot=None, stop_at=None, wall_gold=None, show_walls=None,
             no_end=None, event_extra_troops=False, read_loot_multiplier=None,
             before_attack=None, max_rounds=None, timer_stop=None, stop_no_walls=False,
             on_problem=None):
    """Keep attacking until Stop. Returns when stopped or when a screen can't be recognised.

    no_end = {"gold": n, ...}: when the base found has at least this much of any one, don't auto end."""
    rounds = 0
    fails = 0
    recover_state = {"restarts": 0, "emu_restarts": 0, "unknown": 0}
    _mine_seen.clear()
    _run_fresh[0] = True
    no_walls_seen[0] = 0
    deployed = False     # this battle already got its attack (the button also says End Battle once the troops are gone)
    pending_donate = False

    def _run_attack_and_finish(found_loot=None, battle_pct=end_pct, record_round=True):
        nonlocal rounds, deployed, pending_donate
        override_pts = None
        if before_attack is not None:
            res = before_attack(rounds + 1)
            if res is False:
                return False
            if res == SKIP_ATTACK:
                if not _end_battle_to_home(stop, pause):
                    return False
                if record_round:
                    rounds += 1
                    deployed = False
                    log.log(f"Calibration base #{rounds} saved")
                    if max_rounds and rounds >= max_rounds:
                        log.log(f"Calibration complete ({rounds}/{max_rounds} bases saved)")
                        stop.by_itself = True
                        stop.set()
                return True
            if isinstance(res, (list, tuple)) and res:
                override_pts = res
        reported_remaining = [False]

        def _attack_problem(reason, counts=None, **evidence):
            if reason == "smart_remaining":
                reported_remaining[0] = True
            if on_problem:
                on_problem(reason, counts, **evidence)

        def _check_remaining_before_end():
            if not on_problem or reported_remaining[0] or not smart_attack.is_smart_attack(attack):
                return
            rem_troops, rem_spells = smart_attack.remaining_units_snapshot()
            if rem_troops or rem_spells:
                rem_troops, rem_spells = smart_attack.recover_remaining_units(
                    lambda: checkpoint(stop, pause)
                )
            if rem_troops or rem_spells:
                reported_remaining[0] = True
                log.log(f"Smart Auto-Deploy: deployment verification found {rem_troops} troop(s) and "
                        f"{rem_spells} spell(s) remaining before ending battle.")
                on_problem("smart_remaining", {"troops": rem_troops, "spells": rem_spells})

        if not run_attack(stop, pause, attack, event_extra_troops=event_extra_troops, override_pts=override_pts,
                          on_problem=_attack_problem if on_problem else None):
            return False
        deployed = True
        if found_loot is not _NO_HISTORY:
            history.attack(found_loot if isinstance(found_loot, dict) else None, _recording_text(attack))
        battle_kwargs = (
            {"check_remaining": _check_remaining_before_end}
            if (on_problem and smart_attack.is_smart_attack(attack) and not reported_remaining[0])
            else {}
        )
        if not run_battle(stop, pause, battle_pct, read_percent, **battle_kwargs):
            return False
        if record_round:
            rounds += 1
            deployed = False
            pending_donate = True
            stats.attack_done()
            log.log(f"Attack #{rounds} done")
            if max_rounds and rounds >= max_rounds:
                log.log(f"Calibration complete ({rounds}/{max_rounds} bases saved)")
                stop.by_itself = True
                stop.set()
        return True

    _NO_HISTORY = object()

    def _watch_clan_chat():
        log.log("Auto Donate: watching Clan Chat...")
        check = lambda: checkpoint(stop, pause)
        while (not stop.is_set() and config.get("auto_donate")
               and str(config.get("auto_donate_mode") or "after_attack") in ("watch_only", "when_full")):
            check()
            due = timer_stop.get("due") if isinstance(timer_stop, dict) else None
            if (due is not None and due.is_set()) or (callable(timer_stop) and timer_stop()):
                if isinstance(timer_stop, dict) and callable(timer_stop.get("on_fired")):
                    timer_stop["on_fired"]()
                stop.by_itself = True
                stop.set()
                return True
            donate.donate_all_open_requests(check, close_after=False)
            grab = donate._grab_game_bgr(fresh=True)
            if grab is None or (not donate.is_clan_chat_open(grab[0]) and not donate.is_donation_popup_open(grab[0])):
                return True
            sleep(2.5, stop, pause)
        donate.close_clan_chat(check)
        return True

    def do_stage(stage):
        """Run one step from the detected screen. True = went fine, False = something didn't work."""
        nonlocal rounds, deployed, pending_donate
        if stage in ("home", "find_match", "confirm", "search", "return_home"):
            deployed = False                         # a new battle starts from here
        if stage == "battle_new" and not deployed and _already_attacked(read_percent):
            deployed = True                          # e.g. the bot was started / restarted in the middle of a battle
        if stage == "battle_new" and deployed:
            log.log("Attack already deployed in this battle - not deploying again")
            stage = "battle"
        if stage == "reload":
            checkpoint(stop, pause)
            with device.look(fresh=True):
                retry = _find_connection_retry()
            if retry:
                mouse.click_xy(*retry)
                log.log("Connection lost - clicked Try Again")
                sleep(5.0, stop, pause)
                return _find_connection_retry() is None
            point = _point("Connection_lost_reload", "connection_lost_reload")
            if not point or not verify.click(point, lambda: checkpoint(stop, pause), label="Reload",
                                             snip="Connection_lost_reload"):
                return False
            log.log("Reloading the game...")
            sleep(10.0, stop, pause)
            end = time.time() + RELOAD_WAIT
            while time.time() < end and not detect.find_snip(HOME_SNIP)[0]:     # the game takes a while to load
                sleep(2.0, stop, pause)
            return True
        if stage == "surrender_confirm":
            return bool(_click_when_seen((CONFIRM_SNIP,), "Surrender confirm", stop, pause) and _go_home(stop, pause))
        if stage == "return_home":
            return bool(_go_home(stop, pause))
        if stage == "treasure_claim":
            return bool(treasure.collect(lambda: checkpoint(stop, pause)))
        if stage == "treasure_tap":
            return bool(treasure.tap_chest(lambda: checkpoint(stop, pause)))
        if stage == "treasure_continue":
            return bool(treasure.finish(lambda: checkpoint(stop, pause)))
        if stage == "pick_reward":
            return bool(pick_reward_event.pick_reward_if_visible(lambda: checkpoint(stop, pause)))
        if stage == "buildings":
            return close_buildings_panel(stop, pause)
        if stage == "battle":
            return bool(run_battle(stop, pause, end_pct, read_percent))
        if stage == "battle_new":
            return _run_attack_and_finish(found_loot=_NO_HISTORY, battle_pct=end_pct,
                                          record_round=bool(before_attack is not None))
        if stage != "search":
            if stage == "home" and before_attack is None and config.get("auto_donate"):
                donate_mode = str(config.get("auto_donate_mode") or "after_attack")
                if donate_mode == "watch_only":
                    return _watch_clan_chat()
                if pending_donate:
                    pending_donate = False
                    donate.donate_all_open_requests(lambda: checkpoint(stop, pause), close_after=True)
            step = {"home": 0, "find_match": 1, "confirm": 2}[stage]
            start_res = run_start_sequence(stop, pause, from_step=step, read_home_loot=read_home_loot,
                                           show_home_loot=show_home_loot, stop_at=stop_at,
                                           wall_gold=wall_gold, show_walls=show_walls,
                                           timer_stop=timer_stop, stop_no_walls=stop_no_walls, on_problem=on_problem)
            if start_res is DONATE_WATCH:
                return _watch_clan_chat()
            if not start_res:
                return False
        found = run_search(stop, pause, mins, mode, read_loot, show_loot,
                           skip_first_base=event_extra_troops, read_loot_multiplier=read_loot_multiplier,
                           no_end=no_end)
        if found is SEARCH_BATTLE:
            # The game can enter the battle screen before the Next button ever becomes visible.
            # Do not leave the selected attack idle while run_search waits only for Next.
            return _run_attack_and_finish(found_loot=None, battle_pct=end_pct, record_round=True)
        if not found:
            return False
        if on_target:
            on_target()
        pct = end_pct
        big = [k for k, v in (no_end or {}).items() if v and isinstance(found, dict) and (found.get(k) or 0) >= v]
        if pct and big:
            log.log(f"Big loot ({', '.join(f'{NAMES[k]} {found[k]:,}' for k in big)}) - no auto end this battle")
            history.event("💎", "High loot", f"{', '.join(f'{ICON_NAME[k]} {found[k]:,}' for k in big)} → auto end skipped")
            pct = None
        return _run_attack_and_finish(found_loot=found, battle_pct=pct, record_round=True)

    def _handle_step_failure(err=None, step="Screen scan"):
        nonlocal fails
        fails += 1
        if on_problem and (err is not None or fails == MAX_FAILS):
            detail = f"Step: {step} ({type(err).__name__})" if err is not None else f"{step} did not complete after retries."
            on_problem("step_failed", detail=detail)
        if err is not None and device.on():
            msg = str(err).lower()
            if "screenshot" in msg or "adb" in msg:
                try:
                    device.reconnect()
                except Exception:
                    pass
        try:
            action = _recover(fails, recover_state, stop, pause)
            if action == "reload":
                do_stage("reload")
        except Stopped:
            return "stop"
        except Exception as rec_err:
            log.log(f"Recovery error: {rec_err}")
            action = "scan"
            if fails >= MAX_FAILS and recover_state["restarts"] >= GAME_RESTARTS:
                try:
                    if _try_emulator_restart(recover_state, stop, pause, "ADB recovery failed"):
                        action = "reset"
                except Stopped:
                    return "stop"
                except Exception as emu_err:
                    log.log(f"LDPlayer restart error: {emu_err}")
            if action != "reset":
                exhausted = fails >= MAX_FAILS and (
                    not device.on() or (
                        recover_state["restarts"] >= GAME_RESTARTS
                        and recover_state.get("emu_restarts", 0) >= EMULATOR_RESTARTS
                    )
                )
                if exhausted:
                    action = "stop"
        if action in ("reset", "reload"):
            fails = 0
            return "continue"
        if action == "stop":
            log.log(f"{fails} steps in a row didn't work - stopped")
            return "abort"
        log.log(f"Something didn't work ({fails}/{MAX_FAILS}) - scanning the screen again")
        try:
            sleep(1.0, stop, pause)
        except Stopped:
            return "stop"
        return "continue"

    while not stop.is_set():
        try:
            _assert_licensing_integrity()
            licensing.runtime_guard()
            _ensure_game_open(stop, pause)
            log.log("Scanning screen...")
            stage = detect_stage(stop, pause)
        except Stopped:
            break
        except licensing.LicenseError as le:
            log.log(f"License error: {le}")
            stop.reason = str(le)
            return
        except Exception as e:
            log.log(f"Error scanning screen: {e}")
            outcome = _handle_step_failure(e)
            if outcome == "stop":
                break
            if outcome == "abort":
                return
            continue
        if stage is None:
            if on_problem and recover_state["unknown"] == 0:
                on_problem("unknown_screen")
            if _unknown_screen(recover_state, stop, pause) == "retry":
                continue
            return
        recover_state["unknown"] = 0
        log.log(f"Screen: {STAGE_LABEL[stage]}")
        step_err = None
        try:
            ok = do_stage(stage)
        except Stopped:
            break
        except Exception as e:      # a step crashed: look at the screen again instead of giving up
            log.log(f"Error in {STAGE_LABEL[stage]}: {e}")
            step_err = e
            ok = False
        if stop.is_set():
            break
        if ok:
            fails = 0
            recover_state["restarts"] = 0
            recover_state["emu_restarts"] = 0
            continue
        outcome = _handle_step_failure(step_err, STAGE_LABEL[stage])
        if outcome == "stop":
            break
        if outcome == "abort":
            return
    log.log("Stopped")
