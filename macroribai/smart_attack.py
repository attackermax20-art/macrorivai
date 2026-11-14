"""Smart Auto-Deployer: No attack recording needed.

Scans the battlefield troop bar from left to right, classifies:
- Troops: leading cards with top xN counts
- Siege Machine: first card without count
- Heroes: subsequent cards without counts
- Spells: trailing cards with xN counts

Deploys troops, siege, heroes, and spells in optimal sequence around the base.
"""
from __future__ import annotations

import math
import random
import time
from typing import Callable, Optional

import cv2
import numpy as np

from . import config, device, leftovers, log, mouse, snips


SMART_SURROUND = "⚡ Smart Auto Deploy (4-Sides Surround)"
SMART_FUNNEL = "⚡ Smart Auto Deploy (2-Sides Funnel)"
SMART_LINE = "⚡ Smart Auto Deploy (1-Side Line)"

# Keep a single streamlined preset ("kalat" / 4-Sides Surround) in the dropdown while
# retaining the legacy constants and is_smart_attack() prefix check for saved configs.
SMART_PRESETS = (SMART_SURROUND,)


def is_smart_attack(folder_or_name: Optional[str]) -> bool:
    """Return True if the selected attack is one of the built-in Smart Auto Deployers."""
    if not folder_or_name:
        return False
    return folder_or_name in SMART_PRESETS or folder_or_name.startswith("⚡ Smart Auto")


def _card_visual_state(card_crop: np.ndarray) -> tuple[bool, bool, float]:
    """Return (is_colored, has_health_bar, inner_v) for a single troop-bar card crop."""
    if card_crop is None or not getattr(card_crop, "size", 0):
        return False, False, 0.0
    ch, cw = card_crop.shape[:2]
    if ch < 12 or cw < 12:
        return False, False, 0.0
    hsv = cv2.cvtColor(card_crop, cv2.COLOR_BGR2HSV)
    inner = hsv[int(ch * 0.20):int(ch * 0.80), int(cw * 0.15):int(cw * 0.85)]
    inner_s = float(inner[..., 1].mean()) if inner.size else 0.0
    inner_v = float(inner[..., 2].mean()) if inner.size else 0.0
    is_colored = inner_s >= 58.0
    top_hsv = hsv[:max(8, int(ch * 0.16)), int(cw * 0.12):int(cw * 0.88)]
    if not top_hsv.size:
        return is_colored, False, inner_v
    hb_mask = (
        (top_hsv[..., 0] >= 25)
        & (top_hsv[..., 0] <= 90)
        & (top_hsv[..., 1] > 90)
        & (top_hsv[..., 2] > 120)
    )
    has_health_bar = bool(hb_mask.mean() >= 0.08)
    return is_colored, has_health_bar, inner_v


def _has_counted_then_uncounted(seq: list[Optional[int]]) -> bool:
    """Return True if seq contains a positive count followed later by an uncounted slot."""
    seen_counted = False
    for val in seq:
        if val is not None and val > 0:
            seen_counted = True
        elif seen_counted and (val is None or val == 0):
            return True
    return False


def classify_bar(crop=None, screen_box=None) -> dict:
    """Classify the live troop bar into troops, siege, heroes, and spells.

    Order in Clash of Clans:
    [Troops with xN counts] -> [Siege Machine] -> [Heroes] -> [Spells with xN counts]
    """
    box = screen_box or leftovers.bar_box()
    if not box:
        reg = config.get("game_region")
        if reg:
            gx, gy, gw, gh = reg
            box = (gx + int(gw * 0.071), gy + int(gh * 0.78), int(gw * 0.855), int(gh * 0.17))
        else:
            return {"troops": [], "siege": None, "heroes": [], "spells": [], "raw": []}

    x, y, w, h = box
    if crop is None:
        crop = cv2.cvtColor(np.array(device.grab((x, y, x + w, y + h), fresh=True)), cv2.COLOR_RGB2BGR)

    boxes = leftovers.card_boxes_from_image(crop, box)
    counted = leftovers.counted_cards_from_image(crop, box)
    counts = list(leftovers.counts_for_boxes(counted, boxes))

    crop_h, crop_w = crop.shape[:2] if crop is not None and getattr(crop, "size", 0) else (0, 0)
    visual_states = []
    for idx, (c_box, count) in enumerate(zip(boxes, counts)):
        bx, by, bw, bh = c_box
        card_crop = None
        if crop_h > 0 and crop_w > 0:
            y0, y1 = max(0, by - y), min(crop_h, by - y + bh)
            x0, x1 = max(0, bx - x), min(crop_w, bx - x + bw)
            if y1 > y0 and x1 > x0:
                card_crop = crop[y0:y1, x0:x1]
        is_colored, has_health_bar, inner_v = _card_visual_state(card_crop)
        visual_states.append((is_colored, has_health_bar, inner_v))

    troops = []
    siege = None
    heroes = []
    spells = []
    all_cards = []

    phase = 0  # 0: troops, 1: siege/heroes, 2: spells
    uncounted_run = 0

    for idx, ((c_box, count), (is_colored, has_health_bar, inner_v)) in enumerate(zip(zip(boxes, counts), visual_states)):
        bx, by, bw, bh = c_box
        center = (int(bx + bw * 0.55), int(by + bh * 0.36))
        card_info = {
            "slot": idx,
            "box": c_box,
            "center": center,
            "count": count,
            "is_colored": is_colored,
            "has_health_bar": has_health_bar,
            "undeployed": bool(is_colored and not has_health_bar),
        }
        all_cards.append(card_info)

        if phase == 0:
            if count is not None and count > 0:
                troops.append(card_info)
            elif (
                not is_colored
                and not has_health_bar
                and inner_v >= 20.0
                and _has_counted_then_uncounted(counts[idx + 1:])
            ):
                # Exhausted greyscale (x0) troop slot before remaining troops and the siege/hero block.
                continue
            else:
                # Transition to uncounted (siege or heroes)
                phase = 1
                uncounted_run += 1
                # First uncounted card is typically the Siege Machine (if brought)
                siege = card_info
        elif phase == 1:
            if count is None:
                uncounted_run += 1
                heroes.append(card_info)
            else:
                # Counts resumed -> These are Spells!
                phase = 2
                if count > 0:
                    spells.append(card_info)
        elif phase == 2:
            if count is not None and count > 0:
                spells.append(card_info)

    return {
        "troops": troops,
        "siege": siege,
        "heroes": heroes,
        "spells": spells,
        "raw": all_cards,
    }


def _interp_edge(gx: int, gy: int, gw: int, gh: int,
                 start_rel: tuple[float, float], end_rel: tuple[float, float],
                 count: int) -> list[tuple[int, int]]:
    """Interpolate `count` coordinates evenly along one straight outer-border segment."""
    pts = []
    denom = max(1, count - 1)
    for i in range(count):
        t = i / denom
        rx = start_rel[0] + (end_rel[0] - start_rel[0]) * t
        ry = start_rel[1] + (end_rel[1] - start_rel[1]) * t
        pts.append((gx + int(rx * gw), gy + int(ry * gh)))
    return pts


def _outer_edges() -> tuple[tuple[tuple[float, float], tuple[float, float]], ...]:
    """Four outer 2-tile grass border segments circling the 44x44 map outside the 42x42 red line."""
    return (
        ((0.105, 0.480), (0.420, 0.045)),   # Top-Left outer 2-tile grass border
        ((0.590, 0.045), (0.905, 0.485)),   # Top-Right outer 2-tile grass border
        ((0.905, 0.515), (0.795, 0.665)),   # Bottom-Right outer 2-tile grass border
        ((0.225, 0.665), (0.105, 0.505)),   # Bottom-Left outer 2-tile grass border
    )


def _is_in_outer_grass_ring(rx: float, ry: float) -> bool:
    """True if normalized (rx, ry) sits outside the 42x42 red zone and above the troop bar."""
    diamond = abs(rx - 0.505) / 0.400 + abs(ry - 0.495) / 0.500
    return 0.99 <= diamond <= 1.16 and 0.03 <= ry <= 0.745 and 0.08 <= rx <= 0.93


def perimeter_points(style="surround", region=None) -> list[tuple[int, int]]:
    """Return screen coordinates tracing all 4 outer grass/beach sides around the base."""
    reg = region or config.get("game_region")
    if not reg:
        return []
    gx, gy, gw, gh = reg
    tl_edge, tr_edge, br_edge, bl_edge = _outer_edges()

    if style == "one_side":
        return _interp_edge(gx, gy, gw, gh, *bl_edge, 12)

    if style == "two_sides":
        return (
            _interp_edge(gx, gy, gw, gh, *bl_edge, 8)
            + _interp_edge(gx, gy, gw, gh, *tl_edge, 8)
        )

    # Default: 360-degree 4-sides loop circling the full isometric base (28 points)
    return (
        _interp_edge(gx, gy, gw, gh, *tl_edge, 8)
        + _interp_edge(gx, gy, gw, gh, *tr_edge, 8)
        + _interp_edge(gx, gy, gw, gh, *br_edge, 6)
        + _interp_edge(gx, gy, gw, gh, *bl_edge, 6)
    )


def safe_fallback_points(region=None) -> list[tuple[int, int]]:
    """Guaranteed outer perimeter points spanning all 4 sides outside the inner red zone."""
    reg = region or config.get("game_region")
    if not reg:
        return []
    gx, gy, gw, gh = reg
    pts = []
    for edge in _outer_edges():
        pts.extend(_interp_edge(gx, gy, gw, gh, *edge, 6))
    return pts


def _has_red_tint(bgr_crop: np.ndarray) -> bool:
    """Return True if a local screen patch shows Clash of Clans' red no-deploy border."""
    if bgr_crop is None or not getattr(bgr_crop, "size", 0):
        return False
    b = bgr_crop[..., 0].astype(np.int16)
    g = bgr_crop[..., 1].astype(np.int16)
    r = bgr_crop[..., 2].astype(np.int16)
    red_mask = (r > 150) & ((r - g) > 35) & ((r - b) > 35)
    return bool(red_mask.mean() >= 0.12)


def filter_safe_points(
    points: list[tuple[int, int]],
    region=None,
    frame_bgr=None,
) -> list[tuple[int, int]]:
    """Verify candidate tap coordinates on the live frame and nudge red hits outward."""
    if not points:
        return points
    reg = region or config.get("game_region")
    if not reg or len(reg) != 4:
        return points
    gx, gy, gw, gh = reg
    if gw <= 0 or gh <= 0:
        return points

    if frame_bgr is None:
        try:
            frame_bgr = cv2.cvtColor(
                np.array(device.grab((gx, gy, gx + gw, gy + gh), fresh=True)),
                cv2.COLOR_RGB2BGR,
            )
        except Exception:
            return points
    if frame_bgr is None or not getattr(frame_bgr, "size", 0):
        return points

    fh, fw = frame_bgr.shape[:2]
    cx, cy = gx + int(0.505 * gw), gy + int(0.495 * gh)
    min_x, max_x = gx + 15, max(gx + 15, gx + gw - 15)
    min_y, max_y = gy + int(gh * 0.035), max(gy + 15, gy + int(gh * 0.74))

    def is_red_at(sx: int, sy: int) -> bool:
        rx, ry = sx - gx, sy - gy
        if rx < 0 or ry < 0 or rx >= fw or ry >= fh:
            return False
        x0, x1 = max(0, rx - 4), min(fw, rx + 5)
        y0, y1 = max(0, ry - 4), min(fh, ry + 5)
        return _has_red_tint(frame_bgr[y0:y1, x0:x1])

    safe = []
    for px, py in points:
        if not is_red_at(px, py):
            safe.append((px, py))
            continue
        dx, dy = px - cx, py - cy
        dist = math.hypot(dx, dy)
        if dist < 1.0:
            continue
        ux, uy = dx / dist, dy / dist
        for frac in (0.04, 0.07):
            nx = max(min_x, min(max_x, int(round(px + ux * frac * gw))))
            ny = max(min_y, min(max_y, int(round(py + uy * frac * gh))))
            if (nx, ny) != (px, py) and not is_red_at(nx, ny):
                safe.append((nx, ny))
                break

    if safe:
        return safe
    fallback = safe_fallback_points(region=reg)
    return fallback or points


def _retry_points_for_pass(retry: int, region=None) -> tuple[str, list[tuple[int, int]]]:
    """Return (zone_label, points) for the given post-deploy retry pass (0..2)."""
    reg = region or config.get("game_region")
    if retry == 0:
        try:
            custom = leftovers.path_screen()
        except TypeError:
            custom = None
        if custom and reg and len(reg) == 4:
            gx, gy, gw, gh = reg
            if gw > 0 and gh > 0:
                safe_custom = [
                    (x, y) for x, y in custom
                    if _is_in_outer_grass_ring((x - gx) / gw, (y - gy) / gh)
                ]
                if len(safe_custom) >= 8:
                    random.shuffle(safe_custom)
                    return "saved custom 4-sides points", safe_custom
        return "all 4 safe outer sides", safe_fallback_points(region=reg)
    if retry == 1:
        pts = list(safe_fallback_points(region=reg))
        random.shuffle(pts)
        return "all 4 safe outer sides (shuffled)", pts
    if not reg or len(reg) != 4:
        return "outer 4 corners & beach edges", []
    gx, gy, gw, gh = reg
    corners = []
    for edge in _outer_edges():
        corners.extend(_interp_edge(gx, gy, gw, gh, *edge, 8))
    random.shuffle(corners)
    return "outer 4 corners & beach edges", corners


def core_points(region=None) -> list[tuple[int, int]]:
    """Return core and mid-compartment coordinates for spell casting (Earthquake, Rage, Heal)."""
    reg = region or config.get("game_region")
    if not reg:
        return []
    gx, gy, gw, gh = reg
    cx, cy = gx + int(0.50 * gw), gy + int(0.45 * gh)
    return [
        (cx, cy),
        (cx - int(0.11 * gw), cy - int(0.08 * gh)),
        (cx + int(0.11 * gw), cy - int(0.08 * gh)),
        (cx + int(0.11 * gw), cy + int(0.08 * gh)),
        (cx - int(0.11 * gw), cy + int(0.08 * gh)),
        (cx, cy - int(0.12 * gh)),
        (cx + int(0.15 * gw), cy),
        (cx, cy + int(0.12 * gh)),
        (cx - int(0.15 * gw), cy),
    ]


def _tap(point: tuple[int, int], hold=0.04):
    if device.on():
        device.tap(*point)
    else:
        mouse.click_xy(*point, hold=hold)


def deploy_card_units(
    card: dict,
    points: list[tuple[int, int]],
    check: Callable,
    filter_red: bool = True,
    randomize: bool = True,
    use_multi_touch: bool = True,
):
    """Select the card and deploy all units across the given perimeter points."""
    if not points:
        return
    check()
    # 1. Tap card in troop bar so Clash of Clans draws the live red no-deploy border
    _tap(card["center"], hold=0.05)
    time.sleep(0.12)
    check()

    active_points = filter_safe_points(points) if filter_red else list(points)
    if not active_points:
        return

    count = card.get("count") or 1
    tap_count = 3 if (count == 1 and filter_red) else count
    taps = []
    shuffled_points = list(active_points)
    for i in range(tap_count):
        if randomize and len(active_points) > 1 and i % len(active_points) == 0:
            shuffled_points = random.sample(active_points, len(active_points))
        pt = shuffled_points[i % len(shuffled_points)]
        # Add slight jitter (±2 pixels) so taps stay inside the outer 2-tile grass border
        jx = pt[0] + random.randint(-2, 2)
        jy = pt[1] + random.randint(-2, 2)
        taps.append((jx, jy))

    batch_size = 2 if tap_count >= 2 else 1
    for start in range(0, len(taps), batch_size):
        check()
        batch = taps[start:start + batch_size]
        if device.on():
            if use_multi_touch and len(batch) > 1:
                try:
                    device.multi_tap(batch)
                except device.DeviceError:
                    device.tap_path(batch)
            else:
                device.tap_path(batch)
        else:
            for p in batch:
                check()
                mouse.click_xy(*p, hold=0.035)
        time.sleep(0.042)


def _deploy_uncounted_card(
    center: tuple[int, int],
    spots: list[tuple[int, int]],
    check: Callable,
    taps: int = 3,
    select_wait: float = 0.12,
):
    """Select an uncounted card (Siege, Hero, or fallback unit) and tap safe spots."""
    if not spots:
        return
    chosen = random.sample(spots, min(taps, len(spots)))
    check()
    _tap(center, hold=0.05)
    time.sleep(select_wait)
    for base_spot in chosen:
        check()
        pt = (base_spot[0] + random.randint(-2, 2), base_spot[1] + random.randint(-2, 2))
        _tap(pt, hold=0.05)
        time.sleep(0.06)


def _cast_spells(spells_list: list[dict], core_pts: list[tuple[int, int]], check: Callable):
    """Select each spell card in `spells_list` and drop its count across `core_pts`."""
    for spell in spells_list:
        check()
        count = spell.get("count") or 1
        _tap(spell["center"], hold=0.05)
        time.sleep(0.12)
        spread_core = (
            [core_pts[0]] + random.sample(core_pts[1:], len(core_pts) - 1)
            if len(core_pts) > 1
            else list(core_pts)
        )
        for i in range(count):
            check()
            target_core = spread_core[i % len(spread_core)]
            cx = target_core[0] + random.randint(-20, 20)
            cy = target_core[1] + random.randint(-16, 16)
            _tap((cx, cy), hold=0.05)
            time.sleep(0.12)


def run(stop, pause, preset_name=SMART_SURROUND, check=None) -> bool:
    """Execute the full smart auto-attack sequence without pre-recorded gestures."""
    check = check or (lambda: None)

    style = "surround"
    if "2-Sides" in preset_name:
        style = "two_sides"
    elif "1-Side" in preset_name:
        style = "one_side"

    log.log(f"Smart Auto-Deploy: analyzing troop bar ({style} mode)...")
    time.sleep(0.4)
    check()

    classified = classify_bar()
    troops = classified["troops"]
    siege = classified["siege"]
    heroes = classified["heroes"]
    spells = classified["spells"]
    spell_min_x = min((s["box"][0] for s in spells if "box" in s), default=999999) - 20

    num_troops = sum(t.get("count") or 1 for t in troops)
    num_spells = sum(s.get("count") or 1 for s in spells)
    log.log(f"Troop bar ready: {len(troops)} troop type(s) ({num_troops} units), "
            f"siege: {'yes' if siege else 'no'}, {len(heroes)} hero(es), {len(spells)} spell(s) ({num_spells} casts)")

    if not troops and not heroes and not siege:
        log.log("Smart Auto-Deploy: No troops, heroes or siege found to deploy.")
        return False

    pts = perimeter_points(style=style)
    safe_pts = safe_fallback_points()
    core = core_points()

    # Phase 1: Deploy Siege Machine (if available) on random guaranteed-safe outer spots
    if siege:
        check()
        log.log("Deploying Siege Machine / Clan Castle...")
        _tap(siege["center"], hold=0.05)
        time.sleep(0.14)
        siege_pool = filter_safe_points(safe_pts or pts) or safe_pts or pts or core
        if siege_pool:
            spots = random.sample(siege_pool, min(3, len(siege_pool)))
            for base_spot in spots:
                check()
                pt = (base_spot[0] + random.randint(-2, 2), base_spot[1] + random.randint(-2, 2))
                _tap(pt, hold=0.05)
                time.sleep(0.06)
        time.sleep(0.14)

    # Phase 2: Deploy Main Troops
    for troop in troops:
        check()
        log.log(f"Deploying troop slot {troop['slot'] + 1} (x{troop.get('count')})...")
        deploy_card_units(troop, pts, check)
        time.sleep(0.1)

    # Phase 3: Deploy Heroes on random safe outer spots (3 taps each for reliability)
    if heroes:
        log.log(f"Deploying {len(heroes)} Hero(es)...")
        hero_spots = filter_safe_points(safe_pts or pts) or safe_pts or pts
        if hero_spots:
            if len(hero_spots) >= len(heroes):
                chosen_spots = random.sample(hero_spots, len(heroes))
            else:
                chosen_spots = [random.choice(hero_spots) for _ in heroes]
            for hero, base_spot in zip(heroes, chosen_spots):
                check()
                spots = [base_spot, random.choice(hero_spots), random.choice(hero_spots)]
                _tap(hero["center"], hold=0.05)
                time.sleep(0.12)
                for h_spot in spots:
                    check()
                    pt = (h_spot[0] + random.randint(-2, 2), h_spot[1] + random.randint(-2, 2))
                    _tap(pt, hold=0.05)
                    time.sleep(0.06)
                time.sleep(0.12)

    # Phase 3b: Verify troop bar and retry any remaining troops, siege, or heroes across 3 safe zones
    for retry in range(3):
        check()
        time.sleep(0.25)
        remaining = classify_bar()
        rem_troops = [t for t in remaining.get("troops", []) if (t.get("count") or 0) > 0]
        seen_slots = {t.get("slot") for t in rem_troops}
        for card in remaining.get("raw", []):
            box = card.get("box")
            if box and box[0] < spell_min_x and (card.get("count") or 0) > 0 and card.get("slot") not in seen_slots:
                rem_troops.append(card)
                seen_slots.add(card.get("slot"))
        rem_uncounted = [
            c for c in remaining.get("raw", [])
            if c.get("box") and c["box"][0] < spell_min_x
            and (c.get("count") or 0) == 0
            and c.get("undeployed") is True
        ]
        if not rem_troops and not rem_uncounted:
            break
        zone_label, retry_pts = _retry_points_for_pass(retry)
        if not retry_pts:
            retry_pts = safe_pts or pts
        if rem_troops:
            rem_total = sum(t.get("count") or 0 for t in rem_troops)
            log.log(f"Smart Auto-Deploy retry {retry + 1}/3: {rem_total} troop(s) still in bar - dropping on {zone_label}...")
            for troop in rem_troops:
                check()
                deploy_card_units(troop, retry_pts, check, use_multi_touch=False)
                time.sleep(0.1)
        if rem_uncounted:
            safe_retry = filter_safe_points(retry_pts) or retry_pts
            log.log(f"Smart Auto-Deploy retry {retry + 1}/3: {len(rem_uncounted)} undeployed unit card(s) still active - dropping on {zone_label}...")
            for u_card in rem_uncounted:
                _deploy_uncounted_card(
                    u_card["center"],
                    safe_retry,
                    check,
                    taps=min(3, len(safe_retry)) if safe_retry else 0,
                    select_wait=0.12,
                )
                time.sleep(0.1)

    # Phase 4: Cast Spells spread across core and inner compartments, then verify any leftovers
    if spells and core:
        log.log(f"Casting {len(spells)} Spell(s) across enemy core compartments...")
        _cast_spells(spells, core, check)
        check()
        time.sleep(0.20)
        rem_spell_bar = classify_bar()
        rem_spells = [s for s in rem_spell_bar.get("spells", []) if (s.get("count") or 0) > 0]
        if rem_spells:
            rem_spell_total = sum(s.get("count") or 0 for s in rem_spells)
            log.log(f"Smart Auto-Deploy spell retry: {rem_spell_total} spell(s) still in bar - casting into core...")
            _cast_spells(rem_spells, core, check)

    # Phase 5: Activate Hero abilities after core spell drop
    if heroes:
        for hero in heroes:
            check()
            _tap(hero["center"], hold=0.04)
            time.sleep(0.08)

    log.log("Smart Auto-Deploy: All units deployed! Battle monitoring active.")
    return True
