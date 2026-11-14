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
    counts = leftovers.counts_for_boxes(counted, boxes)

    troops = []
    siege = None
    heroes = []
    spells = []
    all_cards = []

    phase = 0  # 0: troops, 1: siege/heroes, 2: spells
    uncounted_run = 0

    for idx, (c_box, count) in enumerate(zip(boxes, counts)):
        bx, by, bw, bh = c_box
        center = (int(bx + bw / 2), int(by + bh * 0.55))
        card_info = {
            "slot": idx,
            "box": c_box,
            "center": center,
            "count": count,
        }
        all_cards.append(card_info)

        if phase == 0:
            if count is not None and count > 0:
                troops.append(card_info)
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


def perimeter_points(style="surround", region=None) -> list[tuple[int, int]]:
    """Return screen coordinates along the outer grass/beach border outside the red area.

    Because the bottom vertex of the isometric map sits beneath the troop bar on 16:9
    displays, the visible outer perimeter consists of four distinct border segments
    (BL beach, TL forest edge, TR forest edge, BR forest edge) rather than a 4-vertex
    diamond ending at y=0.74.
    """
    reg = region or config.get("game_region")
    if not reg:
        return []
    gx, gy, gw, gh = reg

    bl_edge = ((0.075, 0.46), (0.26, 0.73))
    tl_edge = ((0.085, 0.41), (0.35, 0.05))
    tr_edge = ((0.61, 0.05), (0.865, 0.38))
    br_edge = ((0.865, 0.44), (0.68, 0.72))

    if style == "one_side":
        return _interp_edge(gx, gy, gw, gh, *bl_edge, 12)

    if style == "two_sides":
        return (
            _interp_edge(gx, gy, gw, gh, *bl_edge, 8)
            + _interp_edge(gx, gy, gw, gh, *tl_edge, 8)
        )

    # Default: 4-sides balanced outer perimeter (24 points, 6 per outer border segment)
    return (
        _interp_edge(gx, gy, gw, gh, *bl_edge, 6)
        + _interp_edge(gx, gy, gw, gh, *tl_edge, 6)
        + _interp_edge(gx, gy, gw, gh, *tr_edge, 6)
        + _interp_edge(gx, gy, gw, gh, *br_edge, 6)
    )


def safe_fallback_points(region=None) -> list[tuple[int, int]]:
    """Widest guaranteed-safe outer beach & top-right forest border spots outside any red line."""
    reg = region or config.get("game_region")
    if not reg:
        return []
    gx, gy, gw, gh = reg
    return (
        _interp_edge(gx, gy, gw, gh, (0.075, 0.46), (0.25, 0.72), 6)
        + _interp_edge(gx, gy, gw, gh, (0.62, 0.05), (0.86, 0.37), 6)
    )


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
    cx, cy = gx + int(0.48 * gw), gy + int(0.38 * gh)
    min_x, max_x = gx + 15, max(gx + 15, gx + gw - 15)
    min_y, max_y = gy + 15, max(gy + 15, gy + int(gh * 0.74))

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
        return "safe beach & top-right edges", safe_fallback_points(region=reg)
    if retry == 1:
        try:
            custom = leftovers.path_screen()
        except TypeError:
            custom = None
        if custom:
            return "saved custom deploy points", custom
        if not reg or len(reg) != 4:
            return "bottom-left beach coastline", []
        gx, gy, gw, gh = reg
        return "bottom-left beach coastline", _interp_edge(
            gx, gy, gw, gh, (0.075, 0.46), (0.25, 0.72), 8
        )
    if not reg or len(reg) != 4:
        return "top-left forest edge", []
    gx, gy, gw, gh = reg
    return "top-left forest edge", _interp_edge(
        gx, gy, gw, gh, (0.085, 0.41), (0.34, 0.05), 8
    )


def core_points(region=None) -> list[tuple[int, int]]:
    """Return core area coordinates for spell casting (Earthquake, Rage, Heal)."""
    reg = region or config.get("game_region")
    if not reg:
        return []
    gx, gy, gw, gh = reg
    cx, cy = gx + int(0.48 * gw), gy + int(0.38 * gh)
    return [
        (cx, cy),
        (cx - int(0.05 * gw), cy + int(0.02 * gh)),
        (cx + int(0.05 * gw), cy - int(0.02 * gh)),
        (cx, cy + int(0.04 * gh)),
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
):
    """Select the card and deploy all units across the given perimeter points."""
    if not points:
        return
    check()
    # 1. Tap card in troop bar so Clash of Clans draws the live red no-deploy border
    _tap(card["center"], hold=0.05)
    time.sleep(0.12)
    check()

    active_points = filter_safe_points(points) if filter_red else points
    if not active_points:
        return

    count = card.get("count") or 1
    # Rapid placement batches across points
    taps = []
    for i in range(count):
        pt = active_points[i % len(active_points)]
        # Add slight jitter (±3 pixels) so taps stay outside narrow red boundaries
        jx = pt[0] + random.randint(-3, 3)
        jy = pt[1] + random.randint(-3, 3)
        taps.append((jx, jy))

    batch_size = 6 if count > 25 else 4
    for start in range(0, len(taps), batch_size):
        check()
        batch = taps[start:start + batch_size]
        if device.on():
            device.tap_path(batch)
        else:
            for p in batch:
                check()
                mouse.click_xy(*p, hold=0.035)
        time.sleep(0.04)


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

    # Phase 1: Deploy Siege Machine (if available) on guaranteed-safe outer frontline
    if siege:
        check()
        frontline = safe_pts[len(safe_pts) // 4] if safe_pts else (pts[0] if pts else core[0])
        log.log("Deploying Siege Machine / Clan Castle...")
        _tap(siege["center"], hold=0.05)
        time.sleep(0.12)
        _tap(frontline, hold=0.06)
        time.sleep(0.2)

    # Phase 2: Deploy Main Troops
    for troop in troops:
        check()
        log.log(f"Deploying troop slot {troop['slot'] + 1} (x{troop.get('count')})...")
        deploy_card_units(troop, pts, check)
        time.sleep(0.1)

    # Phase 3: Deploy Heroes on safe outer border spots
    if heroes:
        log.log(f"Deploying {len(heroes)} Hero(es)...")
        hero_spots = safe_pts or pts
        for idx, hero in enumerate(heroes):
            check()
            spot = hero_spots[idx % len(hero_spots)]
            _tap(hero["center"], hold=0.05)
            time.sleep(0.12)
            _tap(spot, hold=0.05)
            time.sleep(0.15)

    # Phase 3b: Verify troop bar and retry any remaining undeployed troops across 3 safe zones
    for retry in range(3):
        check()
        time.sleep(0.25)
        remaining = classify_bar()
        rem_troops = [t for t in remaining["troops"] if (t.get("count") or 0) > 0]
        if not rem_troops:
            break
        rem_total = sum(t.get("count") or 0 for t in rem_troops)
        zone_label, retry_pts = _retry_points_for_pass(retry)
        if not retry_pts:
            retry_pts = safe_pts or pts
        log.log(f"Smart Auto-Deploy retry {retry + 1}/3: {rem_total} troop(s) still in bar - dropping on {zone_label}...")
        for troop in rem_troops:
            check()
            deploy_card_units(troop, retry_pts, check)
            time.sleep(0.1)

    # Phase 4: Cast Spells
    if spells:
        log.log(f"Casting {len(spells)} Spell(s) into enemy core...")
        for spell in spells:
            check()
            count = spell.get("count") or 1
            _tap(spell["center"], hold=0.05)
            time.sleep(0.12)
            for i in range(count):
                check()
                target_core = core[i % len(core)]
                cx = target_core[0] + random.randint(-15, 15)
                cy = target_core[1] + random.randint(-15, 15)
                _tap((cx, cy), hold=0.05)
                time.sleep(0.18)

    # Phase 5: Activate Hero abilities after core spell drop
    if heroes:
        for hero in heroes:
            check()
            _tap(hero["center"], hold=0.04)
            time.sleep(0.08)

    log.log("Smart Auto-Deploy: All units deployed! Battle monitoring active.")
    return True
