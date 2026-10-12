"""Start sequence: Home village -> Attack -> Find a Match -> Confirm attack.

Each step waits until its snip is visible, then clicks the click point assigned to
that snip (Settings > Click Points > Snip). Stops early if `stop` is set.
"""
import threading
import time

from .. import (attacks, config, detect, device, history, leftovers, log, mouse, points, replay, snips, stats,
                treasure, verify, walls)

# (what the user sees, snip that proves we're on that screen, what we click)
START_STEPS = [
    ("Home village", "Home_screen", "Clicking attack button"),
    ("Find a Match", "Find_a_Match", "Clicking Find a Match"),
    ("Confirm attack", "confirm_attack", "Clicking Attack"),
]
STEP_TIMEOUT = 10.0   # seconds to wait for each screen
POLL = 0.4            # seconds between checks
AFTER_CLICK = 1.0     # let the game react before checking the next screen


HOME_SNIP = "Home_screen"   # zoom out here before clicking Attack
SEARCH_SNIP = "next"        # Next button visible = enemy base loaded, loot readable
SEARCH_TIMEOUT = 30.0       # clouds between bases can take a while
NAMES = {"gold": "Gold", "elixir": "Elixir", "dark": "Dark"}
_mine_seen = []          # my last two loot readings at home (to see that the storages stopped growing)
_run_fresh = [True]      # no loot reading yet in this run (Start was just pressed)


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
            if new[k] and new[k] % 1_000 == 0 and (single_ok or (len(_mine_seen) == 2 and old[k] == new[k])):
                met.append(f"{NAMES[k]} full")
    if not watched or not met:
        return None
    return ", ".join(met) if (mode != "all" or len(met) == len(watched)) else None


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
    for _ in range(max(1, int(seconds / 0.1))):
        checkpoint(stop, pause)
        time.sleep(0.1)


def wait_for(snip, stop, pause=None, timeout=STEP_TIMEOUT):
    """Poll until `snip` is visible. Returns (found, best_score). Pausing restarts the timeout."""
    end = time.time() + timeout
    best = 0.0
    while time.time() < end:
        if checkpoint(stop, pause):
            end = time.time() + timeout
        found, score = detect.find_snip(snip)
        best = max(best, score)
        if found:
            return True, score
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
                       wall_gold=None, show_walls=None):
    """Returns True when all steps were done, False if a screen never showed up.

    from_step lets the bot start mid-way (e.g. already on the Find a Match screen).
    read_home_loot() -> {"gold", "elixir", "dark"}: your own loot, read while zooming out.
    stop_at = ({"gold": n, ...}, "any"|"all"): stop instead of attacking once my loot reaches it.
    wall_gold = {"gold": n, "elixir": m, "mode": "any"|"all"}: when my loot reaches it, upgrade the
    cheapest walls with that resource first (gold, then elixir). 0 = off.
    """
    try:
        for label, snip, click_msg in START_STEPS[from_step:]:
            point = points.for_snip(snip)
            if not point:
                log.log(f"No click point assigned to '{snip}' (Settings > Click Points)")
                return False
            log.log(f"Checking {label}...")
            found, score = wait_for(snip, stop, pause)
            if not found:
                log.log(f"{label} not detected ({score:.2f}) - stopped")
                return False
            checkpoint(stop, pause)   # never click while paused
            log.log(f"{label} detected ({score:.2f})")
            if snip == HOME_SNIP:
                mine = {}
                reader = None
                if read_home_loot:   # the loot bar doesn't move when zooming, so read it at the same time
                    def _read():
                        try:
                            mine.update(read_home_loot())
                        except Exception as e:  # never break the attack because of this
                            mine["error"] = str(e)
                    reader = threading.Thread(target=_read, daemon=True)
                    reader.start()
                log.log("Zooming out + checking my loot")
                mouse.zoom_out(config.get("zoom_out_steps"))
                sleep(0.5, stop, pause)
                if reader:
                    reader.join(10)
                    if "error" in mine or not mine:
                        log.log(f"My loot: could not read ({mine.get('error', 'timeout')})")
                    else:
                        log.log(f"My loot: {fmt_loot(mine)}")
                        history.village(mine)
                        if show_home_loot:
                            show_home_loot(mine)
                        goal = _stop_reached(mine, stop_at) if stop_at else None
                        if goal:
                            log.log(f"My loot reached {goal} - auto stop")
                            stop.by_itself = True      # not you: may turn the PC off
                            stop.reason = f"Target reached: my loot {goal}"
                            stop.set()
                            raise Stopped
                        did_walls = False
                        empty_passes = []               # per resource: did the list have no walls at all?
                        for res, target in walls_to_upgrade(mine, wall_gold):
                            if mine.get(res) is None:          # not read this time: skip, never guess
                                log.log(f"My {res} unknown - no wall upgrade with {res} this time")
                                continue
                            log.log(f"Upgrading walls with {res} (my {res} {mine[res]:,})")
                            did_walls = True
                            try:
                                walls.upgrade_cheapest(mine[res], stop, show=show_walls, resource=res)
                            except walls.WallError as e:
                                log.log(f"Wall upgrade ({res}): {e}")
                            except walls.WallStopped:
                                raise Stopped
                            empty_passes.append(bool(walls.last_search["no_walls"]))
                            checkpoint(stop, pause)
                            sleep(1.0, stop, pause)
                        history.flush_walls()
                        if empty_passes:
                            if all(empty_passes):
                                no_walls_seen[0] += 1
                                log.log(f"No walls found ({no_walls_seen[0]}/2 attacks in a row)")
                            else:
                                no_walls_seen[0] = 0
                            if no_walls_seen[0] >= 2:      # two attacks in a row: every wall is done, nothing left to do
                                log.log("No walls left to upgrade - stopping the bot")
                                stop.by_itself = True
                                stop.reason = "No walls left to upgrade"
                                stop.set()
                                raise Stopped
                        if did_walls:
                            found, score = wait_for(HOME_SNIP, stop, pause)   # back on the plain home screen?
                            if not found:
                                log.log(f"Home village not detected after walls ({score:.2f}) - stopped")
                                return False
            if dismiss_popups():                 # a popup appeared on top: close it first
                sleep(0.5, stop, pause)
            log.log(click_msg)
            # zoom / loot reading / walls happened since the snip was seen: verify it again now
            if not verify.click(point, lambda: checkpoint(stop, pause), label=label, snip=snip):
                return False
            sleep(AFTER_CLICK, stop, pause)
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


def fmt_loot(values):
    return " · ".join(f"{NAMES[k][0]} {values[k]:,}" if values.get(k) is not None else f"{NAMES[k][0]} ?"
                      for k in ("gold", "elixir", "dark"))


def run_search(stop, pause, mins, mode, read_loot, show_loot):
    """On the enemy base: read loot; good enough -> stop with 'Target found', else click Next.

    read_loot() -> {"gold", "elixir", "dark"} (int or None); show_loot(values) draws the HUD.
    Returns True when a target is found.
    """
    try:
        point = points.for_snip(SEARCH_SNIP)
        if not point:
            log.log(f"No click point assigned to '{SEARCH_SNIP}' (Settings > Click Points)")
            return False
        last = None
        bases = 0
        while True:
            log.log("Waiting for enemy base...")
            found, score = wait_for(SEARCH_SNIP, stop, pause, timeout=SEARCH_TIMEOUT)
            if not found:
                log.log(f"Enemy base not detected ({score:.2f}) - stopped")
                return False
            sleep(0.5, stop, pause)           # let the loot numbers finish appearing
            values = read_loot()
            waited, pressed_again = 0.0, False
            while waited < 24.0:              # OCR miss, or still showing the previous base (a slow search)
                if None not in values.values() and values != last:
                    break
                if last is not None and values == last and waited >= 8.0 and not pressed_again:
                    pressed_again = True      # the first Next may not have registered
                    if detect.find_snip(SEARCH_SNIP)[0]:
                        log.log("Still the previous base - pressing Next again")
                        verify.click(point, lambda: checkpoint(stop, pause), timeout=3.0, label="Next",
                                     snip=SEARCH_SNIP)
                sleep(0.4, stop, pause)
                waited += 0.4
                values = read_loot()
            else:
                log.log("No new base after 24 s - using what the screen shows")
            bases += 1
            history.base_seen()
            show_loot(values)
            log.log(f"Base {bases}: {fmt_loot(values)}")
            if loot_ok(values, mins, mode):
                log.log("Target found!")
                return values or True        # the base's loot (used by "don't auto end if ...")
            checkpoint(stop, pause)
            found, _ = detect.find_snip(SEARCH_SNIP)   # check again right before clicking
            if not found:
                continue
            log.log("Loot too low - clicking Next")
            if not verify.click(point, lambda: checkpoint(stop, pause), timeout=3.0, label="Next",
                                snip=SEARCH_SNIP):
                continue
            last = values
            sleep(1.0, stop, pause)
    except Stopped:
        log.log("Stopped")
        return False


def run_attack(stop, pause, folder, event=None):
    """Replay the chosen recorded attack. Returns True when it played to the end."""
    if folder:
        attacks.choose(folder)                       # several recordings in the folder: one at random
    atk = attacks.load(folder) if folder else None
    if not atk or not atk["events"]:
        log.log("No attack selected, or its folder has no recording (Settings > Attacks)")
        return False
    which = f" · recording {atk['recordings'].index(atk['active_recording']) + 1}/{atk['count']}"         if atk["count"] > 1 else ""
    log.log(f"Performing attack: {atk['name']}{which} ({atk['duration']:.0f}s)")
    try:
        replay.play(atk["events"], stop, pause, event=event)
    except replay.Stopped:
        log.log("Stopped")
        return False
    if config.get("leftovers_enabled"):          # event helper (Settings > Update), OFF = as before
        try:
            leftovers.deploy(folder, lambda: checkpoint(stop, pause))
        except Stopped:
            log.log("Stopped")
            return False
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
        for name in snip_names:
            found, score = detect.find_snip(name)
            best = max(best, score)
            if found:
                return name, score
        time.sleep(POLL)
    return None, best


def _click_when_seen(snip_names, label, stop, pause, fallback_point=None, timeout=STEP_TIMEOUT):
    """Wait until one of `snip_names` is detected, then click its point. Returns True if clicked."""
    log.log(f"Checking {label}...")
    seen, score = wait_any(snip_names, stop, pause, timeout)
    if not seen:
        log.log(f"{label} not detected ({score:.2f}) - stopped")
        return False
    point = _point(seen, *(snip_names + ((fallback_point,) if fallback_point else ())))
    if not point:
        log.log(f"No click point for '{seen}' (Settings > Click Points)")
        return False
    checkpoint(stop, pause)   # never click while paused
    log.log(f"{label} detected ({score:.2f}) - clicking")
    if not verify.click(point, lambda: checkpoint(stop, pause), label=label, snip=seen):
        return False
    sleep(AFTER_CLICK, stop, pause)
    return True


def _go_home(stop, pause):
    end = time.time() + 20.0
    while time.time() < end:                                 # Return Home - or, in the Treasure Hunt event, a chest
        checkpoint(stop, pause)
        if treasure.claim_visible():
            return bool(treasure.collect(lambda: checkpoint(stop, pause)))
        if any(detect.find_snip(n)[0] for n in RETURN_SNIPS):
            break
        sleep(0.4, stop, pause)
    if _click_when_seen(RETURN_SNIPS, "Return Home", stop, pause, timeout=20.0):
        log.log("Back home")
        return True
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


def run_battle(stop, pause, target_pct, read_percent, event=None):
    """After deploying: end at `target_pct`% (None = let it finish), then Return Home.

    read_percent() -> int or None. Returns True when back home.
    """
    try:
        end = time.time() + BATTLE_TIMEOUT
        last = None
        speeding = bool(config.get("fast_forward"))
        lost_since = None                                    # since when the screen shows nothing of a battle
        while time.time() < end:
            if checkpoint(stop, pause):
                end = time.time() + BATTLE_TIMEOUT
                lost_since = None
            if speeding:
                speeding = not _speed_up()               # until it has been tapped once
            if event is not None and event.visible():      # optional event (Settings > Update)
                event.handle()
                continue
            if detect.find_snip(RETURN_SNIP)[0]:            # battle already over
                log.log("Battle ended")
                history.battle_end("finished", last)
                return _go_home(stop, pause)
            if treasure.claim_visible():                    # Treasure Hunt: the result screen has a chest to claim
                log.log("Battle ended")
                history.battle_end("finished", last)
                return bool(treasure.collect(lambda: checkpoint(stop, pause)))   # then the loop finds the next screen
            pct = read_percent() if target_pct else None
            if pct is None:
                # still a battle? (the Surrender / End Battle button is there) - if not, e.g. a popup covers it
                if any(detect.find_snip(n)[0] for n in END_SNIPS):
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
                    log.log(f"Reached {pct}% - ending battle")
                    history.battle_end("surrendered", pct, target_pct)
                    if not _click_when_seen(END_SNIPS, "Surrender / End Battle", stop, pause, "surrender"):
                        return False
                    if not _click_when_seen((CONFIRM_SNIP,), "Surrender confirm", stop, pause):
                        return False
                    return _go_home(stop, pause)
            sleep(1.0, stop, pause)
        log.log("Battle did not finish in time - stopped")
        return False
    except Stopped:
        log.log("Stopped")
        return False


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
    ("home", ("Home_screen",)),
    ("battle_new", ("end_battle",)),     # in battle, nothing deployed yet (button says End Battle)
    ("battle", ("surrender",)),          # troops deployed (button says Surrender)
]
STAGE_LABEL = {"reload": "Connection lost", "surrender_confirm": "Surrender confirm",
               "reward": "Pick a Reward", "return_home": "Battle over", "battle": "In battle", "battle_new": "In battle (not deployed yet)",
               "search": "Enemy base (searching)", "treasure_claim": "Treasure Hunt: claim reward",
               "treasure_continue": "Treasure Hunt: item",
               "confirm": "Confirm attack", "find_match": "Find a Match", "home": "Home village"}
DETECT_TIMEOUT = 30.0   # e.g. clouds or loading screens
MAX_FAILS = 3           # steps in a row that may fail (each followed by a fresh screen scan) before stopping


POPUP_PREFIX = "popup_"   # any snip named popup_... is a popup to close: its centre (the button) is clicked


def dismiss_popups():
    """Close every visible popup: snips named popup_... or listed in settings 'popups' (e.g. star_bonus).
    Clicks the click point assigned to that snip (e.g. its Okay button), else the middle of the snip."""
    region = config.get("game_region")
    if not region:
        return []
    listed = set(config.get("popups") or [])
    closed = []
    for name, info in snips.load_all().items():
        if not (name.startswith(POPUP_PREFIX) or name in listed):
            continue
        if not detect.find_snip(name)[0]:
            continue
        label = name[len(POPUP_PREFIX):] if name.startswith(POPUP_PREFIX) else name
        log.log(f"Closing popup: {label}")
        point = points.for_snip(name)
        if point:
            mouse.click_point(point)
        else:
            x, y, w, h = snips.to_screen(info["images"][0]["rel"], region)
            mouse.click_xy(x + w / 2, y + h / 2)
        time.sleep(1.0)
        closed.append(name)
    return closed


RELOAD_SNIP = "Connection_lost_reload"
RELOAD_WAIT = 120.0       # after Reload Game: wait this long for the home village
DISCONNECT_WAIT = 60.0    # steps keep failing: the game may be frozen - wait this long for its 'disconnected' popup
GAME_RESTARTS = 3         # in a row: how many times the game is closed and opened again before giving up
RESTART_WAIT = 150.0      # after opening the game again: wait this long for the home village


def _wait_disconnected(stop, pause):
    """The game doesn't react (taps do nothing) and no popup yet: when it finally says 'You have been disconnected
    due to inactivity', Reload Game gets it going again. True when that popup showed up."""
    if RELOAD_SNIP not in snips.load_all():
        return False
    log.log(f"The game does not react - waiting up to {DISCONNECT_WAIT / 60:.0f} minutes for the 'disconnected' popup")
    end = time.time() + DISCONNECT_WAIT
    try:
        while time.time() < end:
            checkpoint(stop, pause)
            if detect.find_snip(RELOAD_SNIP)[0]:
                return True
            sleep(3.0, stop, pause)
    except Stopped:
        return False
    return False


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
    end = time.time() + RESTART_WAIT
    while time.time() < end:
        checkpoint(stop, pause)
        if detect.find_snip(HOME_SNIP)[0]:
            return True
        dismiss_popups()
        sleep(3.0, stop, pause)
    return False


def _recover(fails, state, stop, pause):
    """After a failed step: 'scan' (look at the screen again), 'reset' (the game was reopened, start counting again)
    or 'stop'. 2nd failure in a row: back to the home village and start over. 3rd: close and open the game again."""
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
    """A screen nobody taught the bot (e.g. the league result window): 1st time press Back until the home village
    shows, 2nd time close and open the game, after that give up. Returns 'retry' or 'stop'."""
    state["unknown"] += 1
    if device.on():
        if state["unknown"] == 1:
            log.log("Screen unknown - pressing Back to get to the home village")
            _back_to_home(stop, pause)
            return "retry"
        if state["unknown"] == 2 and state["restarts"] < GAME_RESTARTS:
            state["restarts"] += 1
            log.log(f"Screen still unknown - closing and opening the game again ({state['restarts']}/{GAME_RESTARTS})")
            if device.restart_game():
                _wait_home(stop, pause)
                return "retry"
    log.log("Screen unknown - stopped")
    return "stop"


def detect_stage(stop, pause=None, timeout=DETECT_TIMEOUT, event=None):
    """Which screen the game is on. Waits through clouds/loading. Returns stage name or None."""
    end = time.time() + timeout
    while time.time() < end:
        if checkpoint(stop, pause):
            end = time.time() + timeout
        if event is not None:
            event._next = 0                      # check now, not on its timer
            if event.visible():
                return "reward"
        if dismiss_popups():                     # e.g. Star Bonus: close it, then look again
            continue
        use_treasure = treasure.ready()          # the event screens are only looked for while the switch is ON
        for stage, names in STAGES:
            if stage in treasure.STAGES and not use_treasure:
                continue
            for name in names:
                if detect.find_snip(name)[0]:
                    if stage == "surrender_confirm" and detect.find_snip(HOME_SNIP)[0]:
                        continue    # that Okay belongs to a home popup (e.g. Upgrade Walls), not a surrender
                    if stage == "battle_new":
                        # "End Battle" also shows while the next enemy base is still loading (Next not there yet):
                        # give Next a moment before treating this as a battle that needs its attack
                        wait_end = time.time() + 8.0
                        while time.time() < wait_end:
                            checkpoint(stop, pause)
                            if detect.find_snip(SEARCH_SNIP)[0]:
                                log.log("Still searching for a base (not a battle)")
                                return "search"
                            time.sleep(0.5)
                    return stage
        time.sleep(POLL)
    return None


def run_loop(stop, pause, mins, mode, attack, end_pct, read_loot, show_loot, read_percent, on_target=None,
             read_home_loot=None, show_home_loot=None, stop_at=None, wall_gold=None, show_walls=None,
             event=None, no_end=None):
    """Keep attacking until Stop. Returns when stopped or when a screen can't be recognised.

    no_end = {"gold": n, ...}: when the base found has at least this much of any one, don't auto end."""
    rounds = 0
    fails = 0
    recover_state = {"restarts": 0, "unknown": 0}
    _run_fresh[0] = True
    deployed = False     # this battle already got its attack (the button also says End Battle once the troops are gone)

    def do_stage(stage):
        """Run one step from the detected screen. True = went fine, False = something didn't work."""
        nonlocal rounds, deployed
        if stage in ("home", "find_match", "confirm", "search", "return_home"):
            deployed = False                         # a new battle starts from here
        if stage == "battle_new" and not deployed and _already_attacked(read_percent):
            deployed = True                          # e.g. the bot was started / restarted in the middle of a battle
        if stage == "battle_new" and deployed:
            log.log("Attack already deployed in this battle - not deploying again")
            stage = "battle"
        if stage == "reload":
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
        if stage == "reward":
            event.handle()
            return True
        if stage == "surrender_confirm":
            return bool(_click_when_seen((CONFIRM_SNIP,), "Surrender confirm", stop, pause) and _go_home(stop, pause))
        if stage == "return_home":
            return bool(_go_home(stop, pause))
        if stage == "treasure_claim":
            return bool(treasure.collect(lambda: checkpoint(stop, pause)))
        if stage == "treasure_continue":
            return bool(treasure.finish(lambda: checkpoint(stop, pause)))
        if stage == "battle":
            return bool(run_battle(stop, pause, end_pct, read_percent, event))
        if stage == "battle_new":
            if not run_attack(stop, pause, attack, event):
                return False
            deployed = True
            return bool(run_battle(stop, pause, end_pct, read_percent, event))
        if stage != "search":
            step = {"home": 0, "find_match": 1, "confirm": 2}[stage]
            if not run_start_sequence(stop, pause, from_step=step, read_home_loot=read_home_loot,
                                      show_home_loot=show_home_loot, stop_at=stop_at,
                                      wall_gold=wall_gold, show_walls=show_walls):
                return False
        found = run_search(stop, pause, mins, mode, read_loot, show_loot)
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
        if not run_attack(stop, pause, attack, event):
            return False
        deployed = True
        history.attack(found if isinstance(found, dict) else None, _recording_text(attack))
        if not run_battle(stop, pause, pct, read_percent, event):
            return False
        rounds += 1
        deployed = False
        log.log(f"Attack #{rounds} done")
        stats.attack_done()
        return True

    while not stop.is_set():
        try:
            _ensure_game_open(stop, pause)
            log.log("Scanning screen...")
            stage = detect_stage(stop, pause, event=event)
        except Stopped:
            break
        if stage is None:
            if _unknown_screen(recover_state, stop, pause) == "retry":
                continue
            return
        recover_state["unknown"] = 0
        log.log(f"Screen: {STAGE_LABEL[stage]}")
        try:
            ok = do_stage(stage)
        except Stopped:
            break
        except Exception as e:      # a step crashed: look at the screen again instead of giving up
            log.log(f"Error in {STAGE_LABEL[stage]}: {e}")
            ok = False
        if stop.is_set():
            break
        if ok:
            fails = 0
            recover_state["restarts"] = 0
            continue
        fails += 1
        try:
            action = _recover(fails, recover_state, stop, pause)
            if action == "reload":
                do_stage("reload")
        except Stopped:
            break
        if action in ("reset", "reload"):
            fails = 0
            continue
        if action == "stop":
            log.log(f"{fails} steps in a row didn't work - stopped")
            return
        log.log(f"Something didn't work ({fails}/{MAX_FAILS}) - scanning the screen again")
        try:
            sleep(1.0, stop, pause)
        except Stopped:
            break
    log.log("Stopped")
