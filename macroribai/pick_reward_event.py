"""Temporary 'Pick a Reward!' 3-card event handler (30% / 70% / 100% Victory)."""
import re
import time

import cv2
import numpy as np

from . import config, device, history, log, mouse, vision

# =============================================================================
# TEMPORARY EVENT: "Pick a Reward!" (30% / 70% / 100% Victory)
# Event ended (2026-12-29): disabled cleanly via ENABLED = False.
# =============================================================================
# ENABLED = True
ENABLED = False

REWARD_RARITY = {"rune": 4, "clay": 3, "rock": 2, "wood": 1}
REWARD_LABELS = {"rune": "Rune", "clay": "Clay", "rock": "Rock", "wood": "Wood"}
REWARD_LAYOUTS = (
    ("in_battle", (0.138, 0.205), (0.305, 0.737), ((0.221, 0.382), (0.422, 0.583), (0.622, 0.784))),
    ("victory", (0.250, 0.308), (0.331, 0.782), ((0.209, 0.377), (0.419, 0.587), (0.628, 0.795))),
)
_SPELL_NAME_RE = re.compile(
    r"\b(santa|surprise|spell|potion|freeze|rage|heal|poison|earthquake|"
    r"haste|invis|clone|jump|lightning|overgrowth|revive|totem|recall|skeleton|bat)\b",
    re.I,
)
_LOOT_NAME_RE = re.compile(r"\b(gold|elixir)\b", re.I)
_pending_bonus_deploy = False
_pending_bonus_is_spell = False
_pending_bonus_expect_added = False
_pending_bonus_reward_kind = None
_recheck_bonus_polls = 0
_recheck_bonus_is_spell = False
_recheck_bonus_reward_kind = None


def is_enabled():
    """Return True while this temporary event is active (commenting out ENABLED safely disables it)."""
    return bool(globals().get("ENABLED", False))


def _wait(seconds, check):
    """Responsive wait: keep honoring Stop/Pause while an animation is playing."""
    end = time.time() + seconds
    while time.time() < end:
        check()
        time.sleep(min(0.1, max(0.0, end - time.time())))


def _grab_game_bgr(region=None, fresh=False):
    """Grab the full configured game canvas as BGR array, tolerating 1-arg test grab mocks."""
    try:
        reg = region or device.current_region()
    except (OSError, ValueError, RuntimeError, TypeError, device.DeviceError):
        reg = config.get("game_region")
    if not isinstance(reg, (list, tuple)) or len(reg) != 4:
        return None
    gx, gy, gw, gh = (int(v) for v in reg)
    if gw < 120 or gh < 80:
        return None
    box = (gx, gy, gx + gw, gy + gh)
    try:
        if fresh:
            try:
                raw = device.grab(box, fresh=True)
            except TypeError:
                raw = device.grab(box)
        else:
            raw = device.grab(box)
    except (OSError, ValueError, RuntimeError, TypeError, device.DeviceError):
        return None
    if raw is None:
        return None
    arr = np.array(raw)
    if arr.ndim != 3 or arr.shape[0] < 80 or arr.shape[1] < 120:
        return None
    return cv2.cvtColor(arr, cv2.COLOR_RGB2BGR), (gx, gy, gw, gh)


def detect_reward_layout(game_bgr):
    """Detect the 'Pick a Reward!' 3-card popup in battle (30%/70%) or Victory (100%) screens."""
    if game_bgr is None or getattr(game_bgr, "ndim", 0) != 3:
        return None
    gh, gw = game_bgr.shape[:2]
    if gh < 80 or gw < 120:
        return None
    hsv = cv2.cvtColor(game_bgr, cv2.COLOR_BGR2HSV)
    rx0, rx1 = int(gw * 0.34), int(gw * 0.66)
    for name, (ry0, ry1), (cy0, cy1), card_xs in REWARD_LAYOUTS:
        rib = hsv[int(gh * ry0):int(gh * ry1), rx0:rx1]
        if not rib.size:
            continue
        red = (((rib[..., 0] <= 11) | (rib[..., 0] >= 168)) & (rib[..., 1] >= 110) & (rib[..., 2] >= 80))
        white = ((rib[..., 1] <= 60) & (rib[..., 2] >= 195))
        if float(red.mean()) < 0.40 or float(white.mean()) < 0.022:
            continue
        by0, by1 = int(gh * (cy0 + 0.04)), int(gh * (cy1 - 0.04))
        active_cards = 0
        full_badges = 0
        for cx0, cx1 in card_xs:
            pair_hits = 0
            for edge_x in (cx0, cx1):
                sx0 = max(0, int(gw * (edge_x - 0.008)))
                sx1 = min(gw, max(sx0 + 2, int(gw * (edge_x + 0.008))))
                strip = hsv[by0:by1, sx0:sx1, 2]
                if strip.size and float((strip >= 140).max(axis=1).mean()) >= 0.62:
                    pair_hits += 1
            if pair_hits == 2:
                active_cards += 1
            else:
                c_slice = hsv[int(gh * (cy0 + 0.02)):int(gh * (cy0 + 0.12)), int(gw * cx0):int(gw * min(1.0, cx0 + 0.08))]
                if c_slice.size:
                    rf = (((c_slice[..., 0] <= 11) | (c_slice[..., 0] >= 168))
                          & (c_slice[..., 1] >= 125) & (c_slice[..., 2] >= 110))
                    if float(rf.mean()) >= 0.08:
                        full_badges += 1
        if (active_cards >= 2) or (active_cards >= 1 and full_badges >= 1) or (full_badges >= 2):
            return (name, (cy0, cy1), card_xs)
    return None


def _detect_in_battle_ribbon(game_bgr):
    """Return True when the in-battle 'Pick a Reward!' red title ribbon is visible even if cards are still animating in."""
    if game_bgr is None or getattr(game_bgr, "ndim", 0) != 3:
        return False
    gh, gw = game_bgr.shape[:2]
    if gh < 80 or gw < 120:
        return False
    hsv = cv2.cvtColor(game_bgr, cv2.COLOR_BGR2HSV)
    rx0, rx1 = int(gw * 0.34), int(gw * 0.66)
    _name, (ry0, ry1), _cy, _card_xs = REWARD_LAYOUTS[0]
    rib = hsv[int(gh * ry0):int(gh * ry1), rx0:rx1]
    if not rib.size:
        return False
    red = (((rib[..., 0] <= 11) | (rib[..., 0] >= 168)) & (rib[..., 1] >= 110) & (rib[..., 2] >= 80))
    white = ((rib[..., 1] <= 60) & (rib[..., 2] >= 195))
    return float(red.mean()) >= 0.40 and float(white.mean()) >= 0.022


def classify_reward_card(game_bgr, cy0, cy1, cx0, cx1, use_ocr=True):
    """Classify one reward card's Event Currency rarity, thumbs-up badge, and capacity status."""
    gh, gw = game_bgr.shape[:2]
    card = game_bgr[int(gh * cy0):int(gh * cy1), int(gw * cx0):int(gw * cx1)]
    ch, cw = card.shape[:2]
    if ch < 20 or cw < 16:
        return {"kind": None, "category": "other", "rarity": 0, "thumb": False, "full": False, "is_spell": False}
    chsv = cv2.cvtColor(card, cv2.COLOR_BGR2HSV)

    thumb = chsv[int(ch * 0.04):int(ch * 0.22), int(cw * 0.68):int(cw * 0.94)]
    has_thumb = bool(thumb.size and float((
        (thumb[..., 0] >= 8) & (thumb[..., 0] <= 25)
        & (thumb[..., 1] >= 70) & (thumb[..., 1] <= 195) & (thumb[..., 2] >= 135)
    ).mean()) >= 0.10)

    bdr = chsv[0:max(3, int(ch * 0.045)), int(cw * 0.15):int(cw * 0.85)]
    has_gold_border = bool(bdr.size and float((
        (bdr[..., 0] >= 14) & (bdr[..., 0] <= 32)
        & (bdr[..., 1] >= 90) & (bdr[..., 2] >= 135)
    ).mean()) >= 0.12)

    sub = chsv[int(ch * 0.77):int(ch * 0.85), int(cw * 0.14):int(cw * 0.86)]
    has_currency_sub = bool(sub.size and float(((sub[..., 1] <= 65) & (sub[..., 2] >= 150)).mean()) >= 0.032)

    icon = chsv[int(ch * 0.23):int(ch * 0.50), int(cw * 0.26):int(cw * 0.74)]
    tot = max(1, icon.shape[0] * icon.shape[1])
    violet = float((((icon[..., 0] >= 130) & (icon[..., 0] <= 170)) & (icon[..., 1] >= 85) & (icon[..., 2] >= 90)).sum()) / tot
    yellow = float((((icon[..., 0] >= 17) & (icon[..., 0] <= 29)) & (icon[..., 1] >= 105) & (icon[..., 2] >= 120)).sum()) / tot
    wood = float((((icon[..., 0] >= 6) & (icon[..., 0] <= 16)) & (icon[..., 1] >= 90) & (icon[..., 2] >= 80) & (icon[..., 2] <= 215)).sum()) / tot
    rock = float(((icon[..., 1] <= 45) & (icon[..., 2] >= 120) & (icon[..., 2] <= 225)).sum()) / tot

    kind = None
    txt = ""
    if use_ocr:
        lbl = card[int(ch * 0.59):int(ch * 0.88), int(cw * 0.08):int(cw * 0.92)]
        try:
            txt = (vision.read_text(lbl) or "").lower()
        except Exception:
            txt = ""
        if re.search(r"\brune\b", txt):
            kind = "rune"
        elif re.search(r"\bc[l1i]ay\b", txt):
            kind = "clay"
        elif re.search(r"\br[o0]ck\b", txt):
            kind = "rock"
        elif re.search(r"\bw[o0]{2}d\b", txt):
            kind = "wood"
        elif "event" in txt or "curren" in txt:
            has_currency_sub = True

    mid_amt = chsv[int(ch * 0.52):int(ch * 0.61), int(cw * 0.22):int(cw * 0.78)]
    mid_white = float(((mid_amt[..., 1] <= 65) & (mid_amt[..., 2] >= 185)).mean()) if mid_amt.size else 0.0
    tl_icon = chsv[int(ch * 0.22):int(ch * 0.33), int(cw * 0.22):int(cw * 0.48)]
    tl_white = float(((tl_icon[..., 1] <= 65) & (tl_icon[..., 2] >= 195)).mean()) if tl_icon.size else 0.0
    is_troop_frame = tl_white >= 0.10 and mid_white <= 0.11

    if kind is None and not is_troop_frame:
        if has_gold_border and violet >= 0.18:
            kind = "rune"
        elif has_currency_sub or has_thumb:
            if violet >= 0.22 and has_gold_border:
                kind = "rune"
            elif yellow >= 0.24:
                kind = "clay"
            elif wood >= 0.30:
                kind = "wood"
            elif rock >= 0.30:
                kind = "rock"

    is_full = False
    tl_badge = chsv[int(ch * 0.04):int(ch * 0.25), int(cw * 0.02):int(cw * 0.48)]
    if tl_badge.size:
        red_full = (((tl_badge[..., 0] <= 11) | (tl_badge[..., 0] >= 168))
                    & (tl_badge[..., 1] >= 125) & (tl_badge[..., 2] >= 110))
        if float(red_full.mean()) >= 0.08:
            is_full = True
    if not is_full:
        hsv_full = cv2.cvtColor(game_bgr, cv2.COLOR_BGR2HSV)
        by0, by1 = int(gh * (cy0 + 0.04)), int(gh * (cy1 - 0.04))
        edge_miss = 0
        for edge_x in (cx0, cx1):
            sx0 = max(0, int(gw * (edge_x - 0.008)))
            sx1 = min(gw, max(sx0 + 2, int(gw * (edge_x + 0.008))))
            strip = hsv_full[by0:by1, sx0:sx1, 2]
            if not strip.size or float((strip >= 140).max(axis=1).mean()) < 0.45:
                edge_miss += 1
        if edge_miss == 2:
            is_full = True
    if use_ocr and not is_full and re.search(r"\bfull\b", txt):
        is_full = True
    below = game_bgr[int(gh * cy1):min(gh, int(gh * (cy1 + 0.068))), int(gw * cx0):int(gw * cx1)]
    if use_ocr and kind and below.size and not is_full:
        try:
            btxt = vision.read_text(below) or ""
        except Exception:
            btxt = ""
        m = re.search(r"(\d+)\s*/\s*(\d+)", btxt.replace(",", ""))
        if m and int(m.group(2)) > 0 and int(m.group(1)) >= int(m.group(2)):
            is_full = True

    is_spell = False
    if kind in REWARD_RARITY:
        category = "currency"
    else:
        if use_ocr and _LOOT_NAME_RE.search(txt):
            category = "loot"
        elif is_troop_frame:
            category = "troop"
            is_spell = bool(use_ocr and _SPELL_NAME_RE.search(txt))
        elif mid_white >= 0.11 and tl_white < 0.10:
            category = "loot"
        else:
            category = "other"

    return {
        "kind": kind,
        "category": category,
        "rarity": REWARD_RARITY.get(kind, 0),
        "thumb": has_thumb,
        "full": is_full,
        "is_spell": is_spell,
    }


def choose_best_reward_card(cards):
    """Pick highest uncapped Event Currency (Rune > Clay > Rock > Wood); when Full, pick Troop then Loot."""
    def _rank(i):
        card = cards[i]
        is_full = bool(card.get("full", False))
        rarity = card.get("rarity", 0)
        not_full_currency = (not is_full) and rarity > 0
        cat = card.get("category")
        fallback_prio = 2 if cat == "troop" else (1 if cat == "loot" else 0)
        has_thumb = bool(card.get("thumb", False))
        return (
            0 if is_full else 1,
            1 if not_full_currency else 0,
            rarity if not_full_currency else 0,
            fallback_prio,
            1 if has_thumb else 0,
            rarity,
            -i,
        )

    return max(range(len(cards)), key=_rank)


def _deploy_bonus_units_after_pick(check=None, is_spell=False, expect_added=True, initial_wait=None, reward_kind=None,
                                   _from_recheck=False):
    """Scan the troop bar after an in-battle reward pick and deploy any leftover or newly added units."""
    global _recheck_bonus_polls, _recheck_bonus_is_spell, _recheck_bonus_reward_kind
    if not is_enabled():
        _recheck_bonus_polls = 0
        _recheck_bonus_is_spell = False
        _recheck_bonus_reward_kind = None
        return (0, False) if _from_recheck else 0
    check = check or (lambda: None)
    from . import leftovers, smart_attack

    if reward_kind is None and expect_added:
        reward_kind = "spell" if is_spell else None
    expect_reward = expect_added or _from_recheck

    def _is_reward_satisfied(troops_count, spells_count):
        if reward_kind == "spell" or is_spell:
            return spells_count > 0
        if reward_kind == "troop":
            return troops_count > 0
        return (troops_count + spells_count) > 0

    def _update_recheck(satisfied):
        global _recheck_bonus_polls, _recheck_bonus_is_spell, _recheck_bonus_reward_kind
        if _from_recheck:
            return
        if satisfied or not expect_added:
            _recheck_bonus_polls = 0
            _recheck_bonus_is_spell = False
            _recheck_bonus_reward_kind = None
        else:
            _recheck_bonus_polls = 5 if reward_kind in ("troop", "spell") else 4
            _recheck_bonus_is_spell = bool(is_spell)
            _recheck_bonus_reward_kind = reward_kind

    def _split_remaining(bar):
        raw = [c for c in bar.get("raw", ()) if (c.get("count") or 0) > 0]
        t_cards = [c for c in bar.get("troops", ()) if (c.get("count") or 0) > 0]
        s_cards = [c for c in bar.get("spells", ()) if (c.get("count") or 0) > 0]
        has_heroes_or_siege = bool(bar.get("heroes") or bar.get("siege"))
        if expect_reward and not is_spell and not has_heroes_or_siege:
            return raw, []
        if expect_reward and is_spell and not t_cards:
            return [], raw
        seen = {c.get("slot") for c in t_cards + s_cards if c.get("slot") is not None}
        for c in raw:
            if c.get("slot") not in seen:
                t_cards.append(c)
        return t_cards, s_cards

    def _has_uncounted_slot0(bar):
        raw = bar.get("raw", ())
        if not raw:
            return False
        if len(raw) < 5 and reward_kind != "troop":
            return False
        spell_slots = {c.get("slot") for c in bar.get("spells", ()) if c.get("slot") is not None}
        for idx_c, c in enumerate(raw):
            if not (c.get("undeployed") and (c.get("count") or 0) == 0 and c.get("center")):
                continue
            slot = c.get("slot")
            if slot in spell_slots or (len(raw) >= 7 and idx_c >= 6):
                continue
            if slot == 0 or idx_c == 0:
                return True
        return False

    def _has_uncounted_spell_card(bar):
        if reward_kind != "spell":
            return False
        raw = bar.get("raw", ())
        if not raw:
            return False
        return any(
            (c.get("count") or 0) == 0
            and c.get("undeployed")
            and c.get("center")
            and (c.get("slot") or idx_c) >= max(1, len(raw) - 2)
            for idx_c, c in enumerate(raw)
        )

    def _scan_units():
        try:
            bar = smart_attack.classify_bar()
        except (device.DeviceError, ValueError, RuntimeError):
            return [], [], False
        t_cards, s_cards = _split_remaining(bar)
        has_uncounted = _has_uncounted_slot0(bar) or _has_uncounted_spell_card(bar)
        return t_cards, s_cards, has_uncounted

    def _hero_pass():
        """Deploy Heroes/Siege/bonus slots still undeployed, and tap ready Hero abilities."""
        try:
            bar = smart_attack.classify_bar()
        except (device.DeviceError, ValueError, RuntimeError):
            return 0, 0, 0
        raw = bar.get("raw", ())
        spell_slots = {c.get("slot") for c in bar.get("spells", ()) if c.get("slot") is not None}
        hero_slots = {c.get("slot") for c in bar.get("heroes", ()) if c.get("slot") is not None}
        siege_card = bar.get("siege")
        siege_slot = siege_card.get("slot") if isinstance(siege_card, dict) else None
        undeployed_troop_slot0 = []
        undeployed_spell_cards = []
        undeployed_heroes = []
        for idx_c, c in enumerate(raw):
            if not (c.get("undeployed") and (c.get("count") or 0) == 0 and c.get("center")):
                continue
            slot = c.get("slot")
            if reward_kind == "spell" and (
                slot in spell_slots
                or (len(raw) >= 7 and idx_c >= 6)
                or (slot is not None and slot not in hero_slots and slot != siege_slot and idx_c >= max(1, len(raw) - 2))
            ):
                undeployed_spell_cards.append(c)
                continue
            if slot in spell_slots or (len(raw) >= 7 and idx_c >= 6):
                continue
            if (slot == 0 or (slot is None and idx_c == 0)) and (len(raw) >= 5 or reward_kind == "troop"):
                undeployed_troop_slot0.append(c)
            else:
                undeployed_heroes.append(c)
        ready = [c for c in raw if c.get("has_health_bar") and c.get("is_colored")
                 and (c.get("count") or 0) == 0 and c.get("center")
                 and smart_attack._border_purple_glow(c.get("card_img")) >= 0.10]
        troop_done = 0
        spell_done = 0
        hero_done = 0
        if undeployed_troop_slot0 or undeployed_heroes:
            pts = smart_attack.perimeter_points(style="surround")
            spots = smart_attack.filter_safe_points(pts) or pts
            if undeployed_troop_slot0:
                log.log(f"Pick a Reward: deploying {len(undeployed_troop_slot0)} uncounted bonus troop card(s)...")
                for card in undeployed_troop_slot0:
                    check()
                    smart_attack.deploy_card_units(dict(card, count=32), spots, check, use_multi_touch=False)
                    time.sleep(0.12)
                    troop_done += 32
            if undeployed_heroes:
                log.log(f"Pick a Reward: deploying {len(undeployed_heroes)} Hero/Siege card(s) still in bar...")
                for card in undeployed_heroes:
                    check()
                    smart_attack._deploy_uncounted_card(card["center"], spots, check,
                                                        taps=min(5, len(spots)), select_wait=0.16,
                                                        use_multi_touch=False)
                    time.sleep(0.12)
                    hero_done += 1
        if undeployed_spell_cards:
            core_pts = smart_attack.core_points() or smart_attack.perimeter_points(style="surround")
            if core_pts:
                log.log(f"Pick a Reward: casting {len(undeployed_spell_cards)} uncounted bonus spell card(s)...")
                smart_attack._cast_spells(
                    [dict(c, count=3) for c in undeployed_spell_cards],
                    core_pts, check, use_multi_touch=False,
                )
                spell_done += 3 * len(undeployed_spell_cards)
        if ready:
            log.log(f"Pick a Reward: activating {len(ready)} Hero ability(ies) not yet used...")
            for card in ready:
                check()
                smart_attack._tap(card["center"], hold=0.05)
                smart_attack.notify_bk_ability_tapped(card["center"][0])
                time.sleep(0.12)
                hero_done += 1
        return troop_done + spell_done + hero_done, troop_done, spell_done

    wait_secs = (0.42 if expect_added else 0.25) if initial_wait is None else initial_wait
    if wait_secs > 0:
        _wait(wait_secs, check)
    deployed = 0
    with leftovers._deploy_lock:
        leftovers._deploying.set()
        try:
            troop_cards, spell_cards, has_slot0 = _scan_units()
            extra_polls = 6 if expect_added else (0 if initial_wait == 0 else 1)
            for _poll in range(extra_polls):
                if troop_cards or spell_cards or (expect_added and has_slot0):
                    break
                _wait(0.35 if expect_added else 0.22, check)
                troop_cards, spell_cards, has_slot0 = _scan_units()
            if not troop_cards and not spell_cards:
                deployed, h_troops, h_spells = _hero_pass()
                satisfied = _is_reward_satisfied(h_troops, h_spells)
                _update_recheck(satisfied)
                return (deployed, satisfied) if _from_recheck else deployed
            pts = smart_attack.perimeter_points(style="surround")
            safe_pts = smart_attack.safe_fallback_points()
            verified_pts = (smart_attack.filter_safe_points(pts) or pts) if troop_cards else pts
            core_pts = (smart_attack.core_points() or pts) if spell_cards else pts
            n_troops = sum(c.get("count") or 0 for c in troop_cards)
            n_spells = sum(c.get("count") or 0 for c in spell_cards)
            if n_troops:
                log.log(f"Pick a Reward: deploying {n_troops} bonus/remaining troop(s)...")
                for card in troop_cards:
                    check()
                    smart_attack.deploy_card_units(card, verified_pts, check, use_multi_touch=False)
                    time.sleep(0.1)
            if n_spells:
                log.log(f"Pick a Reward: casting {n_spells} bonus/remaining spell(s)...")
                smart_attack._cast_spells(spell_cards, core_pts, check, use_multi_touch=False)
            deployed_troops = n_troops
            deployed_spells = n_spells
            deployed = n_troops + n_spells
            for retry in range(2):
                _wait(0.25, check)
                pick_reward_if_visible(check, deploy_bonus=False)
                rem_troops, rem_spells, _ = _scan_units()
                if not rem_troops and not rem_spells:
                    break
                if rem_troops:
                    deployed_troops += sum(c.get("count") or 0 for c in rem_troops)
                    retry_pts = smart_attack._retry_points_for_pass(retry)[1] or safe_pts or pts
                    for card in rem_troops:
                        check()
                        smart_attack.deploy_card_units(card, retry_pts, check, use_multi_touch=False)
                        time.sleep(0.1)
                if rem_spells:
                    deployed_spells += sum(c.get("count") or 0 for c in rem_spells)
                    if not spell_cards:
                        core_pts = smart_attack.core_points() or pts
                    smart_attack._cast_spells(rem_spells, core_pts, check, use_multi_touch=False)
            h_total, h_troops, h_spells = _hero_pass()
            deployed += h_total
            satisfied = _is_reward_satisfied(deployed_troops + h_troops, deployed_spells + h_spells)
            _update_recheck(satisfied)
            return (deployed, satisfied) if _from_recheck else deployed
        finally:
            if deployed > 0:
                time.sleep(0.4)
            leftovers._deploying.clear()


def has_pending_bonus_recheck():
    """Return True when a recent reward pick expected bonus units that have not landed yet."""
    return bool(is_enabled() and _recheck_bonus_polls > 0)


def recheck_pending_bonus_units(check=None):
    """Re-scan once during battle monitoring if a recent reward troop/spell was still animating in."""
    global _recheck_bonus_polls, _recheck_bonus_is_spell, _recheck_bonus_reward_kind
    if not is_enabled() or _recheck_bonus_polls <= 0:
        _recheck_bonus_polls = 0
        _recheck_bonus_is_spell = False
        _recheck_bonus_reward_kind = None
        return 0
    _recheck_bonus_polls -= 1
    was_spell = _recheck_bonus_is_spell
    was_kind = _recheck_bonus_reward_kind
    res = _deploy_bonus_units_after_pick(
        check, is_spell=was_spell, expect_added=False, initial_wait=0.0,
        reward_kind=was_kind, _from_recheck=True,
    )
    deployed, satisfied = res if isinstance(res, tuple) else (res, res > 0)
    if satisfied or _recheck_bonus_polls <= 0:
        _recheck_bonus_polls = 0
        _recheck_bonus_is_spell = False
        _recheck_bonus_reward_kind = None
    return deployed


def deploy_pending_bonus_units(check=None):
    """Deploy any leftover or bonus reward troops/spells deferred during mid-deployment picks."""
    global _pending_bonus_deploy, _pending_bonus_is_spell, _pending_bonus_expect_added, _pending_bonus_reward_kind
    if not is_enabled() or not _pending_bonus_deploy:
        _pending_bonus_deploy = False
        _pending_bonus_is_spell = False
        _pending_bonus_expect_added = False
        _pending_bonus_reward_kind = None
        return 0
    was_spell = _pending_bonus_is_spell
    was_added = _pending_bonus_expect_added
    was_kind = _pending_bonus_reward_kind
    _pending_bonus_deploy = False
    _pending_bonus_is_spell = False
    _pending_bonus_expect_added = False
    _pending_bonus_reward_kind = None
    return _deploy_bonus_units_after_pick(
        check, is_spell=was_spell, expect_added=was_added, reward_kind=was_kind
    )


def pick_reward_visible(region=None):
    """Return True when the 'Pick a Reward!' 3-card event modal is currently visible."""
    if not is_enabled():
        return False
    grabbed = _grab_game_bgr(region)
    return bool(grabbed and detect_reward_layout(grabbed[0]))


def pick_reward_if_visible(check=None, region=None, use_ocr=True, deploy_bonus=True, fresh=False):
    """Detect 'Pick a Reward!', pick uncapped Event Currency (or Troop/Loot when Full), and dismiss it."""
    global _pending_bonus_deploy, _pending_bonus_is_spell, _pending_bonus_expect_added, _pending_bonus_reward_kind
    if not is_enabled():
        return False
    check = check or (lambda: None)
    grabbed = _grab_game_bgr(region, fresh=fresh)
    if not grabbed:
        return False
    game_bgr, rect = grabbed
    det = detect_reward_layout(game_bgr)
    if not det and _detect_in_battle_ribbon(game_bgr):
        for _anim in range(5):
            _wait(0.15, check)
            anim_grab = _grab_game_bgr(rect, fresh=True)
            if not anim_grab:
                break
            anim_det = detect_reward_layout(anim_grab[0])
            if anim_det:
                game_bgr, det = anim_grab[0], anim_det
                break
            if not _detect_in_battle_ribbon(anim_grab[0]):
                break
    if not det:
        return False

    _wait(0.12, check)
    fresh_grab = _grab_game_bgr(rect, fresh=True)
    if fresh_grab:
        fresh_det = detect_reward_layout(fresh_grab[0])
        if fresh_det:
            game_bgr, det = fresh_grab[0], fresh_det

    layout_name, (cy0, cy1), card_xs = det
    cards = [classify_reward_card(game_bgr, cy0, cy1, cx0, cx1, use_ocr=use_ocr) for cx0, cx1 in card_xs]
    best_idx = choose_best_reward_card(cards)
    chosen = cards[best_idx]

    gx, gy, gw, gh = rect
    cx0, cx1 = card_xs[best_idx]
    click_x = int(gx + gw * ((cx0 + cx1) / 2.0))
    click_y = int(gy + gh * (cy0 + (cy1 - cy0) * 0.46))

    name = (
        REWARD_LABELS.get(chosen["kind"])
        or ("Spell" if chosen.get("category") == "troop" and chosen.get("is_spell") else None)
        or ("Troops" if chosen.get("category") == "troop" else None)
        or ("Loot" if chosen.get("category") == "loot" else None)
        or ("Recommended" if chosen["thumb"] else f"Card {best_idx + 1}")
    )
    where = "100%" if layout_name == "victory" else "battle"
    log.log(f"Pick a Reward ({where}): selected {name}")
    history.event("🎁", "Pick a Reward", name)

    check()
    mouse.click_xy(click_x, click_y)
    deadline = time.time() + 1.2
    reclicked = False
    while time.time() < deadline:
        _wait(0.2, check)
        after = _grab_game_bgr(rect, fresh=True)
        if not after or not detect_reward_layout(after[0]):
            break
        if not reclicked and deadline - time.time() <= 0.6:
            reclicked = True
            mouse.click_xy(click_x, click_y)

    if layout_name == "in_battle":
        # Allow the dark modal overlay fade-out animation to clear before reading the troop bar.
        _wait(0.30, check)
        expect_added = chosen.get("category") not in ("currency", "loot")
        is_spell = bool(chosen.get("is_spell"))
        reward_kind = "spell" if is_spell else ("troop" if chosen.get("category") == "troop" else None)
        if deploy_bonus:
            _deploy_bonus_units_after_pick(
                check, is_spell=is_spell, expect_added=expect_added, reward_kind=reward_kind
            )
        else:
            _pending_bonus_deploy = True
            _pending_bonus_is_spell = is_spell
            _pending_bonus_expect_added = _pending_bonus_expect_added or expect_added
            if reward_kind is not None:
                _pending_bonus_reward_kind = reward_kind
    return True
