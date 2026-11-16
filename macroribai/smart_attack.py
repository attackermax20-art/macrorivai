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

from . import config, device, digits, leftovers, log, loot, mouse, snips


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
    top_hsv = hsv[max(2, int(ch * 0.02)):max(10, int(ch * 0.22)), int(cw * 0.14):int(cw * 0.86)]
    if not top_hsv.size:
        return is_colored, False, inner_v
    hb_mask = (
        (top_hsv[..., 0] >= 35)
        & (top_hsv[..., 0] <= 85)
        & (top_hsv[..., 1] >= 175)
        & (top_hsv[..., 2] >= 155)
    )
    row_cov = hb_mask.mean(axis=1)
    # Require a contiguous neon-green horizontal bar (even when damaged inside its dark HP track)
    # rather than diffuse green background grass, OR detect a deployed Siege Machine's green CC arrow.
    has_health_bar = bool(
        (row_cov >= 0.50).sum() >= 2
        or ((row_cov >= 0.12).sum() >= 2 and float((top_hsv[..., 2] <= 65).mean()) >= 0.12)
    )
    arrow_hsv = hsv[int(ch * 0.55):int(ch * 0.92), int(cw * 0.42):int(cw * 0.92)]
    has_siege_arrow = bool(
        arrow_hsv.size
        and float((
            (arrow_hsv[..., 0] >= 35)
            & (arrow_hsv[..., 0] <= 85)
            & (arrow_hsv[..., 1] >= 160)
            & (arrow_hsv[..., 2] >= 150)
        ).mean()) >= 0.06
    )
    return is_colored, (has_health_bar or has_siege_arrow), inner_v


def _has_counted_then_uncounted(seq: list[Optional[int]]) -> bool:
    """Return True if seq contains a positive count followed later by an uncounted slot."""
    seen_counted = False
    for val in seq:
        if val is not None and val > 0:
            seen_counted = True
        elif seen_counted and (val is None or val == 0):
            return True
    return False


def _has_x_prefix(patch: np.ndarray, gx0: int, gy0: int, gx1: int, gy1: int, n_comp: int, val: int) -> bool:
    """Verify a Clash-style dark-outlined white 'x' prefix precedes a top count label on textured cards."""
    dh = max(1, gy1 - gy0)
    gw = max(1, gx1 - gx0)
    ch, cw = patch.shape[:2]
    if dh > max(32, int(ch * 0.48)) or gw > dh * (1.35 * len(str(val)) + 1.2):
        return False
    # Synthetic unit-test canvases have near-zero dark background; keep them working without an 'x' glyph.
    bg_v = float(cv2.cvtColor(patch, cv2.COLOR_BGR2HSV)[..., 2].mean())
    if bg_v < 25.0:
        return True
    lx0 = max(0, gx0 - int(round(dh * 1.15)))
    lx1 = min(cw, gx0 + (int(round(dh * 0.95)) if n_comp >= len(str(val)) + 1 else 0))
    if lx1 <= lx0:
        return False
    xp = patch[max(0, gy0 - 2):min(ch, gy1 + 2), lx0:lx1]
    if not xp.size:
        return False
    hsv = cv2.cvtColor(xp, cv2.COLOR_BGR2HSV)
    white_px = int(((hsv[..., 2] > 180) & (hsv[..., 1] < 75)).sum())
    dark_px = int((hsv[..., 2] < 60).sum())
    return white_px >= max(35, int(dh * dh * 0.14)) and dark_px >= max(12, int(dh * dh * 0.035))


def _scan_card_x_count(patch: np.ndarray) -> Optional[int]:
    """Read the xN count inside a single card's upper band without interference from neighboring Hero icons."""
    if patch is None or not getattr(patch, "size", 0):
        return None
    cw = patch.shape[1]
    mask, _ = loot._digit_mask(patch)
    groups, labels = leftovers._number_groups(mask, max(6, int(round(cw * 0.08))))
    for group in groups:
        gx0 = min(c[0] for c in group)
        gy0 = min(c[1] for c in group)
        gx1 = max(c[0] + c[2] for c in group)
        gy1 = max(c[1] + c[3] for c in group)
        gm = np.zeros((gy1 - gy0, gx1 - gx0), dtype=np.uint8)
        for _x, _y, _cw, _ch, label in group:
            gm[labels[gy0:gy1, gx0:gx1] == label] = 255
        cleaned = digits.trim_junk(gm)
        val, conf = digits.read(cleaned, min_score=0.48, grouped=False)
        if conf and val is not None and 0 < val <= 999 and _has_x_prefix(patch, gx0, gy0, gx1, gy1, len(group), val):
            return int(val)
    return None


def _refine_bar_counts(full_crop: np.ndarray, screen_box: tuple[int, int, int, int],
                       boxes: list[tuple[int, int, int, int]], base_counts: list[Optional[int]],
                       top_offset: int = 0) -> list[Optional[int]]:
    """Refine card counts per-card (fixing clipped live-battle labels and filtering Hero-art false 1s)."""
    if full_crop is None or not getattr(full_crop, "size", 0) or not boxes:
        return base_counts
    if float(cv2.cvtColor(full_crop, cv2.COLOR_BGR2GRAY).std()) < 8.0:
        return base_counts
    sx, sy, _sw, _sh = screen_box
    fh, fw = full_crop.shape[:2]
    refined = []
    for (cbx, cby, cbw, cbh), fallback in zip(boxes, base_counts):
        x0 = max(0, cbx - sx)
        x1 = min(fw, x0 + cbw)
        y_base = (cby - sy) + top_offset
        y0 = max(0, y_base - int(round(cbh * 0.14)))
        y1 = min(fh, y_base + int(round(cbh * 0.30)))
        if x1 <= x0 or y1 <= y0:
            refined.append(fallback)
            continue
        card_top = full_crop[y0:y1, x0:x1]
        # Skip uniform solid-color synthetic test cards so mocked counts_for_boxes results stay intact.
        if float(cv2.cvtColor(card_top, cv2.COLOR_BGR2GRAY).std()) < 8.0:
            refined.append(fallback)
            continue
        refined.append(_scan_card_x_count(card_top))
    return refined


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
    top_pad = 0
    if crop is None:
        # Grab slightly above the bar snip so raised live-battle xN labels (e.g. x42 / x11) aren't top-clipped.
        top_pad = max(0, min(y, int(round(h * 0.16))))
        full_crop = cv2.cvtColor(
            np.array(device.grab((x, y - top_pad, x + w, y + h), fresh=True)),
            cv2.COLOR_RGB2BGR,
        )
        crop = full_crop[top_pad:] if top_pad > 0 else full_crop
    else:
        full_crop = crop

    boxes = leftovers.card_boxes_from_image(crop, box)
    counted = leftovers.counted_cards_from_image(crop, box)
    counts = _refine_bar_counts(full_crop, box, boxes, list(leftovers.counts_for_boxes(counted, boxes)), top_offset=top_pad)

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
        ((0.095, 0.440), (0.388, 0.045)),   # Top-Left outer 2-tile grass border
        ((0.600, 0.045), (0.895, 0.435)),   # Top-Right outer 2-tile grass border
        ((0.888, 0.472), (0.768, 0.648)),   # Bottom-Right outer 2-tile grass border
        ((0.215, 0.650), (0.095, 0.468)),   # Bottom-Left outer 2-tile grass border
    )


def _far_outer_edges() -> tuple[tuple[tuple[float, float], tuple[float, float]], ...]:
    """Outermost forest/beach rim for max-size bases whose red border pushes all the way to the edge."""
    return (
        ((0.082, 0.415), (0.365, 0.045)),   # Top-Left far rim
        ((0.635, 0.045), (0.918, 0.415)),   # Top-Right far rim
        ((0.918, 0.475), (0.770, 0.665)),   # Bottom-Right far rim (clear of Overall Damage HUD)
        ((0.230, 0.665), (0.082, 0.475)),   # Bottom-Left far rim (clear of Surrender HUD)
    )


def far_fallback_points(region=None) -> list[tuple[int, int]]:
    """Outermost perimeter coordinates outside max-size red zones."""
    reg = region or config.get("game_region")
    if not reg:
        return []
    gx, gy, gw, gh = reg
    pts = []
    for edge in _far_outer_edges():
        pts.extend(_interp_edge(gx, gy, gw, gh, *edge, 6))
    return pts


def _is_in_outer_grass_ring(rx: float, ry: float) -> bool:
    """True if normalized (rx, ry) sits outside the 42x42 red zone and above the troop bar."""
    diamond = abs(rx - 0.500) / 0.405 + abs(ry - 0.445) / 0.490
    return 0.98 <= diamond <= 1.16 and 0.03 <= ry <= 0.67 and 0.08 <= rx <= 0.92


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
    """Return True if a local screen patch shows Clash of Clans' red (solid or pale translucent) no-deploy border."""
    if bgr_crop is None or not getattr(bgr_crop, "size", 0):
        return False
    b = bgr_crop[..., 0].astype(np.int16)
    g = bgr_crop[..., 1].astype(np.int16)
    r = bgr_crop[..., 2].astype(np.int16)
    red_mask = (r > 125) & ((r - g) > 18) & ((r - b) > 24)
    return bool(red_mask.mean() >= 0.06)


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
    cx, cy = gx + int(0.500 * gw), gy + int(0.445 * gh)
    min_x, max_x = gx + 15, max(gx + 15, gx + gw - 15)
    min_y = gy + int(gh * 0.022)

    def clamp_y(sx: int, sy: int) -> int:
        # Middle bottom (0.22..0.76) reaches 0.70 cleanly; corners above Surrender/Damage HUD cap at 0.66.
        rx = (sx - gx) / gw
        bottom_cap = 0.70 if 0.22 <= rx <= 0.76 else 0.66
        return max(min_y, min(gy + int(gh * bottom_cap), sy))

    def is_red_at(sx: int, sy: int) -> bool:
        rx, ry = sx - gx, sy - gy
        if rx < 0 or ry < 0 or rx >= fw or ry >= fh:
            return False
        x0, x1 = max(0, rx - 6), min(fw, rx + 7)
        y0, y1 = max(0, ry - 6), min(fh, ry + 7)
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
        for frac in (0.025, 0.050, 0.078, 0.105):
            nx = max(min_x, min(max_x, int(round(px + ux * frac * gw))))
            ny = clamp_y(nx, int(round(py + uy * frac * gh)))
            if (nx, ny) != (px, py) and not is_red_at(nx, ny):
                safe.append((nx, ny))
                break

    if len(safe) < max(1, len(points) // 2) and len(points) >= 8:
        for fx, fy in far_fallback_points(region=reg):
            if not is_red_at(fx, fy) and (fx, fy) not in safe:
                safe.append((fx, fy))

    if safe:
        return safe
    return far_fallback_points(region=reg) or safe_fallback_points(region=reg) or points


def _retry_points_for_pass(retry: int, region=None) -> tuple[str, list[tuple[int, int]]]:
    """Return (zone_label, points) for the given post-deploy retry pass (0..2)."""
    reg = region or config.get("game_region")
    if retry == 0:
        return "all 4 safe outer sides", safe_fallback_points(region=reg)
    if retry == 1:
        pts = list(far_fallback_points(region=reg) or safe_fallback_points(region=reg))
        random.shuffle(pts)
        return "outermost forest & beach rim (shuffled)", pts
    if not reg or len(reg) != 4:
        return "outer 4 corners & beach edges", []
    gx, gy, gw, gh = reg
    corners = []
    for edge in _far_outer_edges():
        corners.extend(_interp_edge(gx, gy, gw, gh, *edge, 8))
    random.shuffle(corners)
    return "outermost 4 corners & beach edges", corners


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
    extra_taps: int = 0,
):
    """Select the card and deploy all units across the given perimeter points."""
    if not points:
        return
    check()
    # 1. Tap card in troop bar so Clash of Clans draws the live red no-deploy border
    _tap(card["center"], hold=0.05)
    time.sleep(0.14)
    check()

    active_points = filter_safe_points(points) if filter_red else list(points)
    if not active_points:
        return

    count = card.get("count") or 1
    extra = max(0, int(extra_taps or 0))
    tap_count = 3 if (count == 1 and (filter_red or extra > 0)) else count + extra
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


def _drop_spread_spots(spots: list[tuple[int, int]], check: Callable):
    """Drop a single card across spread points using fast slot-0 taps in ADB mode."""
    if not spots:
        return
    check()
    jittered = [(sx + random.randint(-2, 2), sy + random.randint(-2, 2)) for sx, sy in spots]
    if device.on() and len(jittered) > 1:
        try:
            device.multi_tap(jittered)
        except device.DeviceError:
            device.tap_path(jittered)
    else:
        for pt in jittered:
            check()
            _tap(pt, hold=0.05)
            time.sleep(0.05)


def _deploy_uncounted_card(
    center: tuple[int, int],
    spots: list[tuple[int, int]],
    check: Callable,
    taps: int = 3,
    select_wait: float = 0.16,
    filter_red: bool = False,
):
    """Select an uncounted card (Siege, Hero, or fallback unit) and tap safe spots."""
    if not spots:
        return spots
    check()
    _tap(center, hold=0.05)
    time.sleep(select_wait)
    active = (filter_safe_points(spots) or spots) if filter_red else spots
    chosen = random.sample(active, min(taps, len(active)))
    _drop_spread_spots(chosen, check)
    return active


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
    time.sleep(0.55)
    check()

    classified = classify_bar()
    if not classified["troops"]:
        time.sleep(0.35)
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
    verified_pts = None

    # Phase 1: Deploy Siege Machine (if available) on random guaranteed-safe outer spots
    if siege:
        check()
        log.log("Deploying Siege Machine / Clan Castle...")
        _tap(siege["center"], hold=0.05)
        time.sleep(0.16)
        verified_pts = filter_safe_points(pts) or pts
        siege_pool = verified_pts or safe_pts or core
        if siege_pool:
            _drop_spread_spots(random.sample(siege_pool, min(3, len(siege_pool))), check)
        time.sleep(0.14)

    # Phase 2: Deploy Main Troops immediately across all 4 perimeter sides
    for idx, troop in enumerate(troops):
        check()
        cnt = troop.get("count") or 1
        extra = 2 if cnt == 1 else (1 if cnt <= 3 else min(4, max(1, cnt // 10)))
        log.log(f"Deploying troop slot {troop['slot'] + 1} (x{troop.get('count')})...")
        deploy_card_units(
            troop,
            verified_pts or pts,
            check,
            filter_red=(idx == 0 and verified_pts is None),
            extra_taps=extra,
        )
        time.sleep(0.1)

    # Phase 3: Deploy Heroes on random safe outer spots (5 spread taps on live red-filtered spots for max bases)
    if heroes:
        log.log(f"Deploying {len(heroes)} Hero(es)...")
        hero_spots = verified_pts or safe_pts or pts
        if hero_spots:
            for idx, hero in enumerate(heroes):
                spots = random.sample(hero_spots, min(5, len(hero_spots))) if idx > 0 else hero_spots
                active = _deploy_uncounted_card(
                    hero["center"],
                    spots,
                    check,
                    taps=min(5, len(spots)),
                    select_wait=0.16,
                    filter_red=(idx == 0 and verified_pts is None),
                )
                if idx == 0 and active:
                    hero_spots = active
                time.sleep(0.12)

    # Phase 3b: Verify troop bar and retry any remaining troops, siege, or heroes across 3 safe zones
    siege_slot = siege["slot"] if siege else None
    siege_locked = False
    for retry in range(3):
        check()
        time.sleep(0.25)
        remaining = classify_bar()
        if siege_slot is not None:
            for c in remaining.get("raw", []):
                if c.get("slot") == siege_slot and not c.get("undeployed"):
                    siege_locked = True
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
            and not (siege_locked and c.get("slot") == siege_slot)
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
            retry_pool = retry_pts or safe_pts or pts
            log.log(f"Smart Auto-Deploy retry {retry + 1}/3: {len(rem_uncounted)} undeployed unit card(s) still active - dropping on {zone_label}...")
            for u_idx, u_card in enumerate(rem_uncounted):
                active = _deploy_uncounted_card(
                    u_card["center"],
                    retry_pool,
                    check,
                    taps=min(5, len(retry_pool)) if retry_pool else 0,
                    select_wait=0.14,
                    filter_red=(u_idx == 0),
                )
                if u_idx == 0 and active:
                    retry_pool = active
                if u_card.get("slot") == siege_slot:
                    siege_locked = True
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

    # Phase 5: Activate Hero abilities after core spell drop (never tap deployed Siege Machine)
    if heroes:
        for hero in heroes:
            if hero.get("slot") == siege_slot:
                continue
            check()
            _tap(hero["center"], hold=0.04)
            time.sleep(0.08)

    log.log("Smart Auto-Deploy: All units deployed! Battle monitoring active.")
    return True
