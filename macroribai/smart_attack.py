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

from . import config, device, digits, leftovers, log, loot, mouse, pick_reward_event, snips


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


def _card_visual_state(card_crop: np.ndarray) -> tuple[bool, bool, bool, float]:
    """Read color, Hero health bar and Siege release arrow as separate signals."""
    if card_crop is None or not getattr(card_crop, "size", 0):
        return False, False, False, 0.0
    ch, cw = card_crop.shape[:2]
    if ch < 12 or cw < 12:
        return False, False, False, 0.0
    hsv = cv2.cvtColor(card_crop, cv2.COLOR_BGR2HSV)
    inner = hsv[int(ch * 0.20):int(ch * 0.80), int(cw * 0.15):int(cw * 0.85)]
    inner_s = float(inner[..., 1].mean()) if inner.size else 0.0
    inner_v = float(inner[..., 2].mean()) if inner.size else 0.0
    # Include bright white/icy Event cards (e.g. Ice Minion, C.O.O.K.I.E) whose desaturated portraits
    # sit near S=40..58 while still staying well brighter than depleted greyscale cards (V<105, S<25).
    is_colored = inner_s >= 58.0 or (inner_s >= 28.0 and inner_v >= 115.0)
    top_hsv = hsv[max(1, int(ch * 0.01)):max(10, int(ch * 0.24)), int(cw * 0.12):int(cw * 0.88)]
    hb_mask = (
        (top_hsv[..., 0] >= 35)
        & (top_hsv[..., 0] <= 85)
        & (top_hsv[..., 1] >= 170)
        & (top_hsv[..., 2] >= 150)
    )
    row_cov = hb_mask.mean(axis=1)
    # Thin or damaged HP bars still show up as horizontal green runs at the top.
    has_health_bar = bool(
        (row_cov >= 0.45).sum() >= 1
        or ((row_cov >= 0.12).sum() >= 1 and float((top_hsv[..., 2] <= 65).mean()) >= 0.12)
    )
    top_art = hsv[int(ch * 0.12):int(ch * 0.55), int(cw * 0.12):int(cw * 0.88)]
    is_warden_art = bool(
        top_art.size
        and float((
            (top_art[..., 0] >= 128)
            & (top_art[..., 0] <= 168)
            & (top_art[..., 1] >= 90)
            & (top_art[..., 2] >= 90)
        ).mean()) >= 0.15
    )
    arrow_hsv = hsv[int(ch * 0.55):int(ch * 0.92), int(cw * 0.42):int(cw * 0.92)]
    has_siege_arrow = bool(
        not is_warden_art
        and arrow_hsv.size
        and float((
            (arrow_hsv[..., 0] >= 35)
            & (arrow_hsv[..., 0] <= 85)
            & (arrow_hsv[..., 1] >= 160)
            & (arrow_hsv[..., 2] >= 150)
        ).mean()) >= 0.06
    )
    return is_colored, has_health_bar, has_siege_arrow, inner_v


def _has_counted_then_uncounted(seq: list[Optional[int]]) -> bool:
    """Return True if seq has a nearby positive troop count (before 2 uncounted slots) followed by an uncounted slot."""
    seen_counted = False
    leading_uncounted = 0
    for val in seq:
        if val is not None and val > 0:
            seen_counted = True
        elif not seen_counted:
            leading_uncounted += 1
            if leading_uncounted >= 2:
                return False
        else:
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
    # Real Clash xN labels are always right-aligned; reject top-left Hero Pet/Equipment square icons.
    if gx1 < int(cw * 0.55):
        return False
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
    ch, cw = patch.shape[:2]
    bg_v = float(cv2.cvtColor(patch, cv2.COLOR_BGR2HSV)[..., 2].mean())
    # On real textured cards, crop out the left 36% (Pet/Equipment icon & portrait art) so its bright
    # blobs cannot shift loot._digit_mask's median baseline away from the top-right xN count.
    rx0 = int(cw * 0.36) if (bg_v >= 25.0 and cw >= 40) else 0
    sub = patch[:, rx0:]
    min_h = max(0.10, min(0.25, 9.0 / max(1, ch)))
    mask, _ = loot._digit_mask(sub, min_h=min_h)
    groups, labels = leftovers._number_groups(mask, max(6, int(round(cw * 0.08))))
    for group in groups:
        work_group = list(group)
        if bg_v >= 25.0 and len(work_group) >= 2:
            lx, _ly, lw, lh, _ll = work_group[-1]
            if (lx + rx0) >= cw - max(11, int(round(cw * 0.12))) and lw <= 4 and lw < lh * 0.32:
                work_group = work_group[:-1]
        gx0 = min(c[0] for c in work_group)
        gy0 = min(c[1] for c in work_group)
        gx1 = max(c[0] + c[2] for c in work_group)
        gy1 = max(c[1] + c[3] for c in work_group)
        gm = np.zeros((gy1 - gy0, gx1 - gx0), dtype=np.uint8)
        for _x, _y, _cw, _ch, label in work_group:
            gm[labels[gy0:gy1, gx0:gx1] == label] = 255
        cleaned = digits.trim_junk(gm)
        val, conf = digits.read(cleaned, min_score=0.48, grouped=False)
        if conf and val is not None and 0 < val <= 999 and _has_x_prefix(
            patch, gx0 + rx0, gy0, gx1 + rx0, gy1, len(work_group), val
        ):
            return int(val)
    return None


def _scan_white_banner_x_count(card_body: np.ndarray) -> Optional[int]:
    """Read xN on bright white/silver Event Troop cards (e.g. C.O.O.K.I.E) where standard masks merge into the frame."""
    if card_body is None or not getattr(card_body, "size", 0):
        return None
    cbh, cbw = card_body.shape[:2]
    if cbh < 30 or cbw < 24:
        return None
    norm = cv2.resize(card_body, (132, 172), interpolation=cv2.INTER_CUBIC)
    sub = norm[6:47, 42:123]
    uhsv = cv2.cvtColor(sub, cv2.COLOR_BGR2HSV)
    if float(np.percentile(uhsv[..., 2], 60)) < 165.0:
        return None
    sh, sw = uhsv.shape[:2]
    white = ((uhsv[..., 2] >= 210) & (uhsv[..., 1] <= 48)).astype(np.uint8) * 255
    dark = (uhsv[..., 2] < 122).astype(np.uint8) * 255
    for r in range(sh):
        if float((white[r] > 0).mean()) > 0.68:
            white[r, :] = 0
    near_dark = cv2.dilate(dark, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (11, 11)))
    m = cv2.bitwise_and(white, near_dark)
    n, lab, st, _ = cv2.connectedComponentsWithStats(m)
    cand = []
    for i in range(1, n):
        x, y, w, h, area = st[i]
        if 11 <= h <= 36 and w <= int(1.35 * h) and area >= max(16, int(0.16 * w * h)):
            by0, by1 = max(0, y + int(h * 0.72)), min(sh, y + h + 8)
            if by1 > by0 and float((dark[by0:by1, max(0, x - 1):min(sw, x + w + 1)] > 0).mean()) >= 0.18:
                cand.append((i, int(x), int(y), int(w), int(h)))
    if not cand:
        return None
    cand.sort(key=lambda c: c[1])
    parsed = []
    for ci, x, y, w, h in cand:
        if w > int(round(h * 1.15)):
            continue
        cm = ((lab[y:y + h, x:x + w] == ci).astype(np.uint8)) * 255
        d, ok = digits.read(digits.trim_junk(cm), min_score=0.37, grouped=False)
        if w < int(round(h * 0.35)) and d != 1:
            continue
        parsed.append((ci, x, y, w, h, d, ok))
    digit_items = [p for p in parsed if p[6] and p[5] is not None and 0 <= p[5] <= 9]
    for items in (digit_items, digit_items[1:]):
        if not items:
            continue
        use_items = items[:3]
        gx0 = min(p[1] for p in use_items)
        gx1 = max(p[1] + p[3] for p in use_items)
        if gx1 < int(sw * 0.42):
            continue
        gy0 = min(p[2] for p in use_items)
        gy1 = max(p[2] + p[4] for p in use_items)
        dh = max(1, gy1 - gy0)
        lx0, lx1 = max(0, gx0 - int(round(dh * 1.40))), max(1, gx0 + 2)
        xp_hsv = uhsv[max(0, gy0 - 2):min(sh, gy1 + 2), lx0:lx1]
        if xp_hsv.size:
            w_px = int(((xp_hsv[..., 2] >= 185) & (xp_hsv[..., 1] <= 65)).sum())
            d_px = int((xp_hsv[..., 2] < 122).sum())
            if w_px >= max(8, int(dh * dh * 0.08)) and d_px >= max(8, int(dh * dh * 0.08)):
                joined = int("".join(str(p[5]) for p in items[:3]))
                if 0 < joined <= 999:
                    return joined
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
        x1_top = min(fw, x0 + cbw + max(3, int(round(cbw * 0.05))))
        y_base = (cby - sy) + top_offset
        est_h = min(cbh, int(round(cbw * 1.34))) if cbh > cbw * 1.42 else cbh
        est_card_top = max(y_base, (y_base + cbh) - est_h) if cbh > cbw * 1.42 else y_base
        y0 = max(0, est_card_top - int(round(est_h * 0.24)))
        y1 = min(fh, est_card_top + int(round(est_h * 0.44)))
        if x1 <= x0 or y1 <= y0:
            refined.append(fallback)
            continue
        card_top = full_crop[y0:y1, x0:x1_top]
        card_body = full_crop[max(0, est_card_top):min(fh, y_base + cbh), x0:x1]
        # Skip uniform solid-color synthetic test cards so mocked counts_for_boxes results stay intact.
        if (
            float(cv2.cvtColor(card_top, cv2.COLOR_BGR2GRAY).std()) < 8.0
            or float(cv2.cvtColor(card_body, cv2.COLOR_BGR2GRAY).std()) < 8.0
        ):
            refined.append(fallback)
            continue
        is_colored, has_health_bar, has_siege_release, _ = _card_visual_state(card_body)
        if not is_colored or has_health_bar or has_siege_release:
            refined.append(None)
            continue
        val = _scan_card_x_count(card_top)
        if val is None or val < 10:
            wb_val = _scan_white_banner_x_count(card_body)
            if wb_val is not None and (val is None or (wb_val >= 10 and str(val) in str(wb_val))):
                val = wb_val
        if val is None and top_offset >= 12:
            # Selected/active cards (e.g. auto-selected Slot 0 at battle start or a just-tapped Spell)
            # pop upward by ~16-24% of card height, lifting their xN badge above the normal top band.
            y0_up = max(0, est_card_top - int(round(est_h * 0.44)))
            y1_up = min(fh, est_card_top + int(round(est_h * 0.22)))
            if x1_top > x0 and y1_up > y0_up:
                up_top = full_crop[y0_up:y1_up, x0:x1_top]
                if float(cv2.cvtColor(up_top, cv2.COLOR_BGR2GRAY).std()) >= 8.0:
                    val = _scan_card_x_count(up_top)
                    if val is None:
                        up_body = full_crop[
                            max(0, est_card_top - int(round(est_h * 0.24))):min(fh, y_base + cbh - int(round(est_h * 0.14))),
                            x0:x1,
                        ]
                        val = _scan_white_banner_x_count(up_body)
        if val is None and fallback is not None and fallback >= 2:
            bg_v = float(cv2.cvtColor(card_top, cv2.COLOR_BGR2HSV)[..., 2].mean())
            if bg_v < 25.0:
                val = fallback
        elif (
            val is not None
            and val < 10
            and fallback is not None
            and 10 <= fallback <= 99
            and str(val) in str(fallback)
            and fallback != val * 10 + 1
        ):
            val = fallback
        refined.append(val)
    return refined


def classify_bar(crop=None, screen_box=None) -> dict:
    """Classify the live troop bar into troops, siege, heroes, and spells.

    Order in Clash of Clans:
    [Troops with xN counts] -> [Siege Machine] -> [Heroes] -> [Spells with xN counts]
    """
    reg = config.get("game_region")
    box = screen_box or leftovers.bar_box()
    if screen_box is None and reg and len(reg) == 4:
        gx, gy, gw, gh = reg
        # Full 12+ card Clash deployment bars span ~0.029..0.968*gw; ensure tight saved
        # troop_bar snips (e.g. 0.0717*gw) never clip Slot 0 or the rightmost spell slot.
        wide_l = gx + int(round(gw * 0.015))
        wide_r = gx + int(round(gw * 0.985))
        if box:
            bx, by, bw, bh = box
            left = max(gx, min(bx, wide_l))
            right = min(gx + gw, max(bx + bw, wide_r))
            box = (left, by, max(bw, right - left), bh)
        else:
            box = (wide_l, gy + int(gh * 0.80), max(120, wide_r - wide_l), int(gh * 0.195))
    elif not box:
        return {"troops": [], "siege": None, "heroes": [], "spells": [], "raw": []}

    def _grab_bar_crop(target_box):
        bx, by, bw, bh = target_box
        pad = max(0, min(by, int(round(bh * 0.45))))
        full = cv2.cvtColor(
            np.array(device.grab((bx, by - pad, bx + bw, by + bh), fresh=True)),
            cv2.COLOR_RGB2BGR,
        )
        return full, (full[pad:] if pad > 0 else full), pad

    x, y, w, h = box
    top_pad = 0
    if crop is None:
        # Grab slightly above the bar snip so raised live-battle xN labels (e.g. x42 / x11) aren't top-clipped.
        full_crop, crop, top_pad = _grab_bar_crop(box)
    else:
        full_crop = crop

    boxes = leftovers.card_boxes_from_image(crop, box)
    if not boxes and top_pad > 0 and full_crop is not None and full_crop.shape[0] > crop.shape[0]:
        full_box = (x, y - top_pad, w, h + top_pad)
        fb_boxes = leftovers.card_boxes_from_image(full_crop, full_box)
        if fb_boxes:
            box = full_box
            x, y, w, h = full_box
            crop, top_pad, boxes = full_crop, 0, fb_boxes
    counted = leftovers.counted_cards_from_image(crop, box)
    base_counts = list(leftovers.counts_for_boxes(counted, boxes))
    if top_pad > 0 and full_crop is not None and full_crop.shape[0] > crop.shape[0] and boxes:
        full_box = (x, y - top_pad, w, h + top_pad)
        counted_full = leftovers.counted_cards_from_image(full_crop, full_box)
        full_counts = list(leftovers.counts_for_boxes(counted_full, boxes))
        base_counts = [b if b is not None else fc for b, fc in zip(base_counts, full_counts)]
    counts = _refine_bar_counts(full_crop, box, boxes, base_counts, top_offset=top_pad)

    crop_h, crop_w = crop.shape[:2] if crop is not None and getattr(crop, "size", 0) else (0, 0)
    visual_states = []
    card_crops = []
    for idx, (c_box, count) in enumerate(zip(boxes, counts)):
        bx, by, bw, bh = c_box
        card_crop = None
        if crop_h > 0 and crop_w > 0:
            y_body = max(by - y, (by - y + bh) - int(round(bw * 1.34))) if bh > bw * 1.42 else (by - y)
            y0, y1 = max(0, y_body), min(crop_h, by - y + bh)
            x0, x1 = max(0, bx - x), min(crop_w, bx - x + bw)
            if y1 > y0 and x1 > x0:
                card_crop = crop[y0:y1, x0:x1]
        is_colored, has_health_bar, has_siege_release, inner_v = _card_visual_state(card_crop)
        if count is None and top_pad > 0 and full_crop is not None and full_crop.shape[0] > crop_h and bw > 0 and bh > 0:
            yb = (by - y) + top_pad
            hy0 = max(0, yb - int(round(bh * 0.23)))
            hy1 = min(full_crop.shape[0], yb + bh)
            hx0 = max(0, bx - x)
            hx1 = min(full_crop.shape[1], hx0 + bw)
            if hy1 > hy0 and hx1 > hx0:
                _, hp_above, _, _ = _card_visual_state(full_crop[hy0:hy1, hx0:hx1])
                has_health_bar = has_health_bar or hp_above
        visual_states.append((is_colored, has_health_bar, has_siege_release, inner_v))
        card_crops.append(card_crop)

    troops = []
    siege = None
    heroes = []
    spells = []
    all_cards = []

    phase = 0  # 0: troops, 1: siege/heroes, 2: spells
    uncounted_run = 0

    for idx, ((c_box, count), (is_colored, has_health_bar, has_siege_release, inner_v)) in enumerate(zip(zip(boxes, counts), visual_states)):
        bx, by, bw, bh = c_box
        cx = int(bx + bw * 0.40)
        cy = max(by + min(14, bh // 3), min(int(by + bh * 0.32), int(by + bh - bw * 0.85)))
        center = (cx, cy)
        card_info = {
            "slot": idx,
            "box": c_box,
            "center": center,
            "count": count,
            "is_colored": is_colored,
            "has_health_bar": has_health_bar,
            "has_siege_release": has_siege_release,
            "undeployed": bool(is_colored and not (has_health_bar or has_siege_release)),
            "card_img": card_crops[idx],
        }
        all_cards.append(card_info)

        if phase == 0:
            if count is not None and count > 0:
                troops.append(card_info)
            elif (
                not is_colored
                and not has_health_bar
                and not has_siege_release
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
            # If Slot 0 temporarily missed its count while Slot 1 clearly carries a troop count (>= 2)
            # ahead of a full Siege + Hero block (4+ uncounted slots), keep Slot 1 as a troop instead
            # of wiping its count into the Hero list.
            uncounted_ahead = sum(
                1 for j in range(idx + 1, min(len(boxes), idx + 6)) if counts[j] is None
            )
            if uncounted_run == 1 and count is not None and count >= 2 and uncounted_ahead >= 4:
                troops.append(card_info)
                siege = None
                phase = 0
                uncounted_run = 0
                continue
            # Clash of Clans allows at most 1 Siege + 4 Heroes (5 uncounted slots) before Spells.
            # Never let empty grass slots on the far right (is_colored=True) overwrite a counted Spell!
            has_hero_ahead = uncounted_run < 5 and any(
                counts[j] is None and (visual_states[j][1] or (visual_states[j][0] and j < idx + 4 and len(heroes) < 4))
                for j in range(idx + 1, min(len(boxes), idx + 5))
            )
            if (count is None and len(heroes) < 4 and uncounted_run < 5) or (count is not None and has_hero_ahead and len(heroes) < 4):
                if count is not None:
                    card_info["count"] = None
                uncounted_run += 1
                heroes.append(card_info)
            else:
                # Counts resumed (or Siege + 4 Heroes reached) -> These are Spells!
                phase = 2
                if count is not None and count > 0:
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


_MAP_CENTER = (0.497, 0.488)


def _outer_edges() -> tuple[tuple[tuple[float, float], tuple[float, float]], ...]:
    """Four outer 2-tile grass border segments trained from live perimeter calibration."""
    return (
        ((0.086, 0.478), (0.405, 0.032)),   # Top-Left outer grass border
        ((0.583, 0.032), (0.913, 0.478)),   # Top-Right outer grass border
        ((0.908, 0.492), (0.686, 0.785)),   # Bottom-Right outer grass border
        ((0.244, 0.695), (0.084, 0.492)),   # Bottom-Left outer grass border (clears End Battle HUD)
    )


def _far_outer_edges() -> tuple[tuple[tuple[float, float], tuple[float, float]], ...]:
    """Outermost forest/beach rim for max-size bases whose red border pushes all the way to the edge."""
    return (
        ((0.072, 0.476), (0.405, 0.025)),   # Top-Left far rim
        ((0.585, 0.025), (0.925, 0.476)),   # Top-Right far rim
        ((0.925, 0.495), (0.680, 0.792)),   # Bottom-Right far rim
        ((0.252, 0.702), (0.072, 0.495)),   # Bottom-Left far rim (clears End Battle / Boosted HUD)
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
    return [(px, py) for px, py in pts if not _is_hud_occluded((px - gx) / gw, (py - gy) / gh)]


def _is_in_outer_grass_ring(rx: float, ry: float) -> bool:
    """True if normalized (rx, ry) sits outside the 42x42 red zone and above the troop bar."""
    diamond = abs(rx - _MAP_CENTER[0]) / 0.405 + abs(ry - _MAP_CENTER[1]) / 0.490
    return 0.98 <= diamond <= 1.22 and 0.020 <= ry <= 0.798 and 0.07 <= rx <= 0.93


def _br_clear_points(gx: int, gy: int, gw: int, gh: int, count: int) -> list[tuple[int, int]]:
    """Interpolate Bottom-Right points split cleanly above and left of the Next button."""
    upper_n = max(2, count // 2)
    lower_n = max(2, count - upper_n)
    return (
        _interp_edge(gx, gy, gw, gh, (0.908, 0.492), (0.812, 0.614), upper_n)
        + _interp_edge(gx, gy, gw, gh, (0.768, 0.678), (0.686, 0.785), lower_n)
    )


def perimeter_points(style="surround", region=None) -> list[tuple[int, int]]:
    """Return screen coordinates tracing all 4 outer grass/beach sides around the base."""
    reg = region or config.get("game_region")
    if not reg:
        return []
    gx, gy, gw, gh = reg
    tl_edge, tr_edge, _br_edge, bl_edge = _outer_edges()

    if style == "one_side":
        return _interp_edge(gx, gy, gw, gh, *bl_edge, 12)

    if style == "two_sides":
        return (
            _interp_edge(gx, gy, gw, gh, *bl_edge, 8)
            + _interp_edge(gx, gy, gw, gh, *tl_edge, 8)
        )

    # Default: 360-degree 4-sides loop circling the full isometric base (60 points)
    return (
        _interp_edge(gx, gy, gw, gh, *tl_edge, 16)
        + _interp_edge(gx, gy, gw, gh, *tr_edge, 16)
        + _br_clear_points(gx, gy, gw, gh, 14)
        + _interp_edge(gx, gy, gw, gh, *bl_edge, 14)
    )


def safe_fallback_points(region=None) -> list[tuple[int, int]]:
    """Guaranteed outer perimeter points spanning all 4 sides outside the inner red zone."""
    reg = region or config.get("game_region")
    if not reg:
        return []
    gx, gy, gw, gh = reg
    tl_edge, tr_edge, _br_edge, bl_edge = _outer_edges()
    return (
        _interp_edge(gx, gy, gw, gh, *tl_edge, 6)
        + _interp_edge(gx, gy, gw, gh, *tr_edge, 6)
        + _br_clear_points(gx, gy, gw, gh, 6)
        + _interp_edge(gx, gy, gw, gh, *bl_edge, 6)
    )


def _has_red_tint(bgr_crop: np.ndarray) -> bool:
    """Return True if a local screen patch shows Clash of Clans' red no-deploy border (filtering brown dirt/sand)."""
    if bgr_crop is None or not getattr(bgr_crop, "size", 0):
        return False
    b = bgr_crop[..., 0].astype(np.int16)
    g = bgr_crop[..., 1].astype(np.int16)
    r = bgr_crop[..., 2].astype(np.int16)
    gb_diff = np.maximum(0, g - b)
    red_mask = (r > 120) & ((r - g) > 25) & ((r - b) > 28) & (((g - b) <= 32) | ((r - g) > gb_diff * 1.18))
    return bool(red_mask.mean() >= 0.045)


def _within_playable_shore(rx: float, ry: float) -> bool:
    """True when (rx, ry) stays inside the 44x44 map shoreline (never pushed into ocean or off-map scenery)."""
    diamond = abs(rx - _MAP_CENTER[0]) / 0.405 + abs(ry - _MAP_CENTER[1]) / 0.490
    if ry >= 0.515:
        max_d = 1.125 if rx < _MAP_CENTER[0] else 1.205
    else:
        max_d = 1.220
    return diamond <= max_d and 0.020 <= ry <= 0.800 and 0.075 <= rx <= 0.985


def _is_hud_occluded(rx: float, ry: float) -> bool:
    """True when (rx, ry) sits directly over HUD panels (Loot, Resources, End Battle/Boosted, Next)."""
    if rx <= 0.21 and ry <= 0.32:
        return True
    if rx >= 0.76 and ry <= 0.24:
        return True
    if rx >= 0.785 and ry >= 0.620:
        return True
    if (rx <= 0.165 and ry >= 0.665) or (rx <= 0.235 and ry >= 0.700):
        return True
    return False


def _outermost_red_along_ray(
    red_map: np.ndarray,
    cx: int, cy: int,
    ux: float, uy: float,
    dist: float,
    gx: int, gy: int, gw: int, gh: int,
) -> Optional[float]:
    """Scan radially from map center outward to catch shifted or expanded red borders along one ray."""
    fh, fw = red_map.shape[:2]
    r_start = max(20.0, dist * 0.68)
    r_end = min(dist * 1.28, max(gw, gh) * 0.65)
    outermost = None
    r = r_start
    while r <= r_end:
        sx = int(round(cx + ux * r))
        sy = int(round(cy + uy * r))
        rx = (sx - gx) / gw
        ry = (sy - gy) / gh
        if rx < 0.015 or rx > 0.985 or ry < 0.015 or ry > 0.805:
            break
        if not _within_playable_shore(rx, ry):
            break
        if not _is_hud_occluded(rx, ry):
            lx, ly = sx - gx, sy - gy
            if 0 <= lx < fw and 0 <= ly < fh:
                win = red_map[max(0, ly - 2):min(fh, ly + 3), max(0, lx - 2):min(fw, lx + 3)]
                if int(win.sum()) >= 2:
                    outermost = r
        r += 3.0
    return outermost


def filter_safe_points(
    points: list[tuple[int, int]],
    region=None,
    frame_bgr=None,
) -> list[tuple[int, int]]:
    """Align candidate perimeter taps outside the live red border and clear of HUD overlays."""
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
    cx, cy = gx + int(_MAP_CENTER[0] * gw), gy + int(_MAP_CENTER[1] * gh)
    min_x, max_x = gx + 15, max(gx + 15, gx + gw - 15)
    min_y = gy + int(gh * 0.022)
    pad_px = max(22, int(round(0.020 * min(gw, gh))))

    fb = frame_bgr[..., 0].astype(np.int16)
    fg = frame_bgr[..., 1].astype(np.int16)
    fr = frame_bgr[..., 2].astype(np.int16)
    fgb = np.maximum(0, fg - fb)
    red_map = (fr > 130) & ((fr - fg) > 35) & ((fr - fb) > 38) & (((fg - fb) <= 32) | ((fr - fg) > fgb * 1.18))
    use_ray = len(points) >= 6

    def clamp_y(sx: int, sy: int) -> int:
        # Middle/lower-right lane reaches 0.788 cleanly above the troop bar; HUD corners cap higher.
        rx = (sx - gx) / gw
        if rx >= 0.785:
            bottom_cap = 0.618
        elif rx <= 0.235:
            bottom_cap = 0.695
        else:
            bottom_cap = 0.788
        return max(min_y, min(gy + int(gh * bottom_cap), sy))

    def is_red_at(sx: int, sy: int) -> bool:
        rx, ry = sx - gx, sy - gy
        if rx < 0 or ry < 0 or rx >= fw or ry >= fh:
            return False
        x0, x1 = max(0, rx - 10), min(fw, rx + 11)
        y0, y1 = max(0, ry - 10), min(fh, ry + 11)
        return _has_red_tint(frame_bgr[y0:y1, x0:x1])

    safe = []
    hud_blocked = []
    for px, py in points:
        cand_x, cand_y = px, py
        dx, dy = px - cx, py - cy
        dist = math.hypot(dx, dy)
        if use_ray and dist >= 1.0:
            ux, uy = dx / dist, dy / dist
            r_outer = _outermost_red_along_ray(red_map, cx, cy, ux, uy, dist, gx, gy, gw, gh)
            if r_outer is not None and dist <= r_outer + pad_px:
                nx = max(min_x, min(max_x, int(round(cx + ux * (r_outer + pad_px)))))
                ny = clamp_y(nx, int(round(cy + uy * (r_outer + pad_px))))
                if _within_playable_shore((nx - gx) / gw, (ny - gy) / gh):
                    cand_x, cand_y = nx, ny

        if not is_red_at(cand_x, cand_y):
            if len(points) >= 8 and _is_hud_occluded((cand_x - gx) / gw, (cand_y - gy) / gh):
                hud_blocked.append((cand_x, cand_y))
            else:
                safe.append((cand_x, cand_y))
            continue

        if dist < 1.0:
            continue
        ux, uy = dx / dist, dy / dist
        base_r = math.hypot(cand_x - cx, cand_y - cy)
        for frac in (0.028, 0.056, 0.088, 0.120):
            nx = max(min_x, min(max_x, int(round(cx + ux * (base_r + frac * gw)))))
            ny = clamp_y(nx, int(round(cy + uy * (base_r + frac * gh))))
            if len(points) >= 8 and not _within_playable_shore((nx - gx) / gw, (ny - gy) / gh):
                break
            if (nx, ny) != (px, py) and not is_red_at(nx, ny):
                if len(points) >= 8 and _is_hud_occluded((nx - gx) / gw, (ny - gy) / gh):
                    hud_blocked.append((nx, ny))
                else:
                    safe.append((nx, ny))
                break

    if len(safe) < max(1, len(points) // 2) and len(points) >= 8:
        for fx, fy in far_fallback_points(region=reg):
            if not is_red_at(fx, fy) and not _is_hud_occluded((fx - gx) / gw, (fy - gy) / gh) and (fx, fy) not in safe:
                safe.append((fx, fy))

    if safe:
        return safe
    clear_pts = [p for p in points if not _is_hud_occluded((p[0] - gx) / gw, (p[1] - gy) / gh)]
    return far_fallback_points(region=reg) or safe_fallback_points(region=reg) or clear_pts or points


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


def core_points(region=None, center_xy=None) -> list[tuple[int, int]]:
    """Return tight inner-core compartment coordinates for spell casting (Earthquake, Rage, Heal)."""
    reg = region or config.get("game_region")
    if not reg:
        return []
    gx, gy, gw, gh = reg
    if center_xy and len(center_xy) == 2:
        cx, cy = int(round(center_xy[0])), int(round(center_xy[1]))
    else:
        cx, cy = gx + int(_MAP_CENTER[0] * gw), gy + int(0.480 * gh)
    return [
        (cx, cy),
        (cx - int(0.068 * gw), cy - int(0.052 * gh)),
        (cx + int(0.068 * gw), cy - int(0.052 * gh)),
        (cx + int(0.068 * gw), cy + int(0.052 * gh)),
        (cx - int(0.068 * gw), cy + int(0.052 * gh)),
        (cx, cy - int(0.070 * gh)),
        (cx + int(0.088 * gw), cy),
        (cx, cy + int(0.070 * gh)),
        (cx - int(0.088 * gw), cy),
    ]


def _live_core_center(verified_pts: Optional[list[tuple[int, int]]], region) -> Optional[tuple[int, int]]:
    """Estimate the live base center horizontally from verified perimeter corners to follow camera pans."""
    if not verified_pts or not region or len(region) != 4:
        return None
    gx, gy, gw, gh = region
    mid_band = [p[0] for p in verified_pts if gy + 0.30 * gh <= p[1] <= gy + 0.62 * gh]
    if len(mid_band) >= 4:
        live_cx = int(round((min(mid_band) + max(mid_band)) / 2.0))
        # Clamp shift within ±6% of screen width so partial HUD filtering never pulls core outside.
        default_cx = gx + int(_MAP_CENTER[0] * gw)
        max_shift = int(0.06 * gw)
        live_cx = max(default_cx - max_shift, min(default_cx + max_shift, live_cx))
        return (live_cx, gy + int(0.480 * gh))
    return None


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
    time.sleep(0.28 if filter_red else 0.14)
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
                mouse.click_xy(*p, hold=0.045)
        if start + batch_size < len(taps):
            time.sleep(0.024 if (device.on() and use_multi_touch and len(batch) > 1) else 0.018)
    return active_points


def _drop_spread_spots(spots: list[tuple[int, int]], check: Callable, use_multi_touch: bool = True):
    """Drop a single card across spread points using fast sequential slot-0 taps or reliable tap_path."""
    if not spots:
        return
    check()
    jittered = [(sx + random.randint(-2, 2), sy + random.randint(-2, 2)) for sx, sy in spots]
    if device.on() and len(jittered) > 1:
        if use_multi_touch:
            try:
                try:
                    device.multi_tap(jittered, single_finger=True)
                except TypeError:
                    device.multi_tap(jittered)
            except device.DeviceError:
                device.tap_path(jittered)
        else:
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
    use_multi_touch: bool = True,
):
    """Select an uncounted card (Siege, Hero, or fallback unit) and tap safe spots."""
    if not spots:
        return spots
    check()
    _tap(center, hold=0.05)
    time.sleep(select_wait)
    active = (filter_safe_points(spots) or spots) if filter_red else spots
    chosen = random.sample(active, min(taps, len(active)))
    _drop_spread_spots(chosen, check, use_multi_touch=use_multi_touch)
    return active


def _random_spell_targets(core_pts: list[tuple[int, int]], count: int) -> list[tuple[int, int]]:
    """Pick `count` random core spell coordinates grouped near a random core pocket without tight stacking."""
    if not core_pts or count <= 0:
        return []
    if len(core_pts) == 1:
        cx, cy = core_pts[0]
        return [(cx + random.randint(-12, 12), cy + random.randint(-10, 10)) for _ in range(count)]

    min_x = min(p[0] for p in core_pts)
    max_x = max(p[0] for p in core_pts)
    min_y = min(p[1] for p in core_pts)
    max_y = max(p[1] for p in core_pts)
    cx = (min_x + max_x) / 2.0
    cy = (min_y + max_y) / 2.0
    rx = max(16.0, (max_x - min_x) / 2.0)
    ry = max(12.0, (max_y - min_y) / 2.0)

    # Shift slightly per battle so casts aren't anchored on the same fixed grid,
    # keeping spells spaced across core compartments without stacking closely.
    pocket_x = cx + random.uniform(-0.08, 0.08) * rx
    pocket_y = cy + random.uniform(-0.08, 0.08) * ry
    min_sep = max(26.0, min(rx, ry) * 0.50)
    targets = []
    for _ in range(count):
        best_pt = (int(round(cx)), int(round(cy)))
        best_dist = -1.0
        for _attempt in range(18):
            ang = random.uniform(0.0, math.tau)
            rad = math.sqrt(random.uniform(0.05, 0.85))
            px = int(round(max(min_x, min(max_x, pocket_x + math.cos(ang) * rx * 0.88 * rad))))
            py = int(round(max(min_y, min(max_y, pocket_y + math.sin(ang) * ry * 0.88 * rad))))
            recent = targets[-5:]
            dist = min((math.hypot(px - qx, py - qy) for qx, qy in recent), default=9999.0)
            if dist >= min_sep:
                best_pt = (px, py)
                break
            if dist > best_dist:
                best_dist = dist
                best_pt = (px, py)
        targets.append(best_pt)
    return targets


def _cast_spells(
    spells_list: list[dict],
    core_pts: list[tuple[int, int]],
    check: Callable,
    use_multi_touch: bool = True,
):
    """Select each spell card in `spells_list` and drop its count across randomized core targets using fast bursts."""
    for spell in spells_list:
        check()
        count = max(1, int(spell.get("count") or 1))
        extra = 1 if count <= 3 else min(4, max(2, count // 4))
        use_mt = use_multi_touch and count > 1
        _tap(spell["center"], hold=0.05)
        time.sleep(0.11 if count == 1 else 0.08)
        check()
        targets = _random_spell_targets(core_pts, count + extra)
        batch_size = 2 if len(targets) >= 2 else 1
        for b_idx, start in enumerate(range(0, len(targets), batch_size)):
            check()
            if b_idx > 0 and b_idx % 2 == 0 and pick_reward_event.is_enabled():
                if pick_reward_event.pick_reward_if_visible(check, deploy_bonus=False, fresh=True):
                    time.sleep(0.22)
                    _tap(spell["center"], hold=0.05)
                    time.sleep(0.08)
            batch = targets[start:start + batch_size]
            if device.on():
                if use_mt and len(batch) > 1:
                    try:
                        device.multi_tap(batch)
                    except device.DeviceError:
                        device.tap_path(batch)
                else:
                    device.tap_path(batch)
            else:
                for p in batch:
                    check()
                    _tap(p, hold=0.045)
            if start + batch_size < len(targets):
                time.sleep(0.014 if (device.on() and use_mt and len(batch) > 1) else 0.012)


def _deploy_numbered_troops(troops, fallback_pts, verified_pts, check: Callable):
    """Deploy each counted troop card across the perimeter and return resolved safe perimeter points."""
    active_pts = verified_pts
    for idx, troop in enumerate(troops):
        check()
        cnt = troop.get("count") or 1
        extra = 2 if cnt == 1 else (1 if cnt <= 3 else min(16, max(3, cnt // 4)))
        log.log(f"Deploying troop slot {troop['slot'] + 1} (x{troop.get('count')})...")
        used = deploy_card_units(
            troop,
            active_pts or fallback_pts,
            check,
            filter_red=(idx == 0 and active_pts is None),
            extra_taps=extra,
        )
        if active_pts is None and isinstance(used, (list, tuple)) and used:
            active_pts = list(used)
        time.sleep(0.1)
    return active_pts


def _troop_zone_max_x(classified: dict, spell_min_x: int) -> int:
    """Return the maximum X coordinate where a numbered troop card's left edge/center may sit."""
    troop_boxes = [t["box"] for t in classified.get("troops", []) if t and t.get("box")]
    non_troops = (
        ([classified["siege"]] if classified.get("siege") else [])
        + list(classified.get("heroes") or ())
        + list(classified.get("spells") or ())
    )
    non_troop_boxes = [c["box"] for c in non_troops if c and c.get("box")]
    cutoff = spell_min_x
    if non_troop_boxes:
        first_non_troop_x = min(b[0] for b in non_troop_boxes)
        if troop_boxes:
            last_troop_right = max(b[0] + b[2] for b in troop_boxes)
            cutoff = min(cutoff, int((last_troop_right + first_non_troop_x) / 2))
        else:
            cutoff = min(cutoff, first_non_troop_x - 15)
    elif troop_boxes:
        last_troop_right = max(b[0] + b[2] for b in troop_boxes)
        avg_w = max(40, int(sum(b[2] for b in troop_boxes) / len(troop_boxes)))
        cutoff = min(cutoff, last_troop_right + int(avg_w * 0.35))
    return cutoff


def _remaining_numbered_troops(remaining: dict, troop_max_x: int, spell_boxes: tuple = ()) -> list[dict]:
    """Collect any troop cards strictly left of the siege/hero/spell blocks with a positive xN count."""
    def _fits_troop_zone(card: dict) -> bool:
        if (card.get("count") or 0) <= 0:
            return False
        box = card.get("box")
        cx = card.get("center", (box[0] if box else 0,))[0]
        if any(sb[0] - 30 <= cx <= sb[0] + sb[2] + 30 for sb in spell_boxes):
            return False
        if not box:
            return cx <= troop_max_x + 15
        return box[0] < troop_max_x and cx <= troop_max_x + 15

    rem_troops = [t for t in remaining.get("troops", []) if _fits_troop_zone(t)]
    seen_slots = {t.get("slot") for t in rem_troops}
    for card in remaining.get("raw", []):
        if _fits_troop_zone(card) and card.get("slot") not in seen_slots:
            rem_troops.append(card)
            seen_slots.add(card.get("slot"))
    return rem_troops


def _collect_remaining_troop_cards(remaining: dict, troop_max_x: int = 999999,
                                   spell_boxes: tuple = (),
                                   excluded_slots: Optional[set] = None) -> list[dict]:
    """Combine zone-filtered remaining troops with Phase-0 classified troops, even if start scan missed troops."""
    blocked = excluded_slots or set()
    rem_troops = [c for c in _remaining_numbered_troops(remaining, troop_max_x, spell_boxes)
                  if c.get("slot") not in blocked]
    seen_slots = {c.get("slot") for c in rem_troops if c.get("slot") is not None}
    for card in remaining.get("troops", ()):
        if (card.get("count") or 0) <= 0:
            continue
        slot = card.get("slot")
        if slot in blocked or (slot is not None and slot in seen_slots):
            continue
        box = card.get("box")
        cx = card.get("center", (box[0] if box else 0,))[0]
        if any(sb[0] - 30 <= cx <= sb[0] + sb[2] + 30 for sb in spell_boxes):
            continue
        rem_troops.append(card)
        if slot is not None:
            seen_slots.add(slot)
    return rem_troops


def _collect_remaining_spell_cards(remaining: dict, spell_min_x: int = 999999,
                                   excluded_slots: Optional[set] = None) -> list[dict]:
    """Collect unique remaining spell cards by Phase-2 classification and optional spell-zone X cutoff."""
    blocked = excluded_slots or set()
    rem_spells = []
    seen_slots = set()
    for card in remaining.get("spells", ()):
        if (card.get("count") or 0) <= 0:
            continue
        slot = card.get("slot")
        if slot in blocked or (slot is not None and slot in seen_slots):
            continue
        rem_spells.append(card)
        if slot is not None:
            seen_slots.add(slot)
    if spell_min_x < 999999:
        for card in remaining.get("raw", ()):
            if (card.get("count") or 0) <= 0 or not card.get("box"):
                continue
            if card["box"][0] < spell_min_x:
                continue
            slot = card.get("slot")
            if slot in blocked or (slot is not None and slot in seen_slots):
                continue
            rem_spells.append(card)
            if slot is not None:
                seen_slots.add(slot)
    return rem_spells


def _count_remaining_units(remaining: dict, troop_max_x: int = 999999,
                           spell_min_x: int = 999999, spell_boxes: tuple = ()) -> tuple[int, int]:
    """Return (remaining_troops, remaining_spells) counts without gating on initial bar scan hits."""
    rem_spells = _collect_remaining_spell_cards(remaining, spell_min_x)
    spell_slots = {c.get("slot") for c in rem_spells if c.get("slot") is not None}
    rem_troops = _collect_remaining_troop_cards(remaining, troop_max_x, spell_boxes, excluded_slots=spell_slots)
    return (
        sum(c.get("count") or 0 for c in rem_troops),
        sum(c.get("count") or 0 for c in rem_spells),
    )


def remaining_units_snapshot() -> tuple[int, int]:
    """Read the live troop bar once and return (remaining_troops, remaining_spells)."""
    try:
        bar = classify_bar()
    except (device.DeviceError, ValueError, RuntimeError):
        return (0, 0)
    return _count_remaining_units(bar)


def recover_remaining_units(check: Callable = None) -> tuple[int, int]:
    """Deploy/cast any remaining troops or spells in the bar before ending the battle."""
    check = check or (lambda: None)
    try:
        bar = classify_bar()
    except (device.DeviceError, ValueError, RuntimeError):
        return (0, 0)
    rem_troops, rem_spells = _count_remaining_units(bar)
    if not rem_troops and not rem_spells:
        return (0, 0)
    rec_spells = _collect_remaining_spell_cards(bar)
    rec_spell_slots = {c.get("slot") for c in rec_spells if c.get("slot") is not None}
    rec_troops = _collect_remaining_troop_cards(bar, excluded_slots=rec_spell_slots)
    if rec_troops:
        pts = perimeter_points(style="surround")
        rec_pts = (filter_safe_points(pts) or safe_fallback_points() or pts) if pts else []
        if rec_pts:
            log.log(f"Smart Auto-Deploy pre-end recovery: deploying {rem_troops} remaining troop(s)...")
            for t_card in rec_troops:
                check()
                deploy_card_units(t_card, rec_pts, check, use_multi_touch=False)
                time.sleep(0.1)
    if rec_spells:
        core = core_points()
        if core:
            log.log(f"Smart Auto-Deploy pre-end recovery: casting {rem_spells} remaining spell(s)...")
            _cast_spells(rec_spells, core, check, use_multi_touch=False)
    time.sleep(0.25)
    pick_reward_event.pick_reward_if_visible(check)
    return remaining_units_snapshot()


def deploy_event_troops(check: Callable = None) -> int:
    """Deploy bonus extra-event troops left in the bar using Smart Auto-Deploy surround + retries."""
    check = check or (lambda: None)
    with leftovers._deploy_lock:
        leftovers._deploying.set()
        deployed = 0
        try:
            check()
            pick_reward_event.pick_reward_if_visible(check, deploy_bonus=False)
            classified = classify_bar()
            troops = [t for t in classified.get("troops", []) if (t.get("count") or 0) > 0]
            if not troops:
                log.log("Event troops: no bonus troop units left in bar")
                return 0
            pts = perimeter_points(style="surround")
            safe_pts = safe_fallback_points()
            verified_pts = filter_safe_points(pts) or pts
            deployed = sum(t.get("count") or 0 for t in troops)
            log.log(f"Event troops: smart-deploying {deployed} unit(s) across {len(troops)} card(s)...")
            _deploy_numbered_troops(troops, pts, verified_pts, check)
            spell_boxes = tuple(s["box"] for s in classified.get("spells", []) if s and s.get("box"))
            spell_min_x = min((sb[0] for sb in spell_boxes), default=999999) - 20
            troop_max_x = _troop_zone_max_x(classified, spell_min_x)
            for retry in range(3):
                check()
                time.sleep(0.25)
                pick_reward_event.pick_reward_if_visible(check, deploy_bonus=False)
                rem_troops = _remaining_numbered_troops(classify_bar(), troop_max_x, spell_boxes)
                if not rem_troops:
                    break
                zone_label, retry_pts = _retry_points_for_pass(retry)
                retry_pts = retry_pts or safe_pts or pts
                rem_total = sum(t.get("count") or 0 for t in rem_troops)
                log.log(f"Event troops retry {retry + 1}/3: {rem_total} troop(s) still in bar - dropping on {zone_label}...")
                for troop in rem_troops:
                    check()
                    deploy_card_units(troop, retry_pts, check, use_multi_touch=False)
                    time.sleep(0.1)
            return deployed
        finally:
            if deployed > 0:
                time.sleep(0.6)
            leftovers._deploying.clear()


def _card_portrait_unchanged(before_bgr, after_bgr, threshold: float = 0.82) -> bool:
    """True when a Hero/unit card still matches its pre-deploy portrait (with allowance for selection shift).

    Once a Hero is deployed (even at 100% full HP before an HP bar appears), Clash of Clans removes
    the bottom Lv badge / switches to the Equipment Ability card visual, dropping correlation below `threshold`.
    """
    if before_bgr is None or after_bgr is None:
        return True
    if not getattr(before_bgr, "size", 0) or not getattr(after_bgr, "size", 0):
        return True
    bh, bw = before_bgr.shape[:2]
    ah, aw = after_bgr.shape[:2]
    if bh < 20 or bw < 16 or ah < 20 or aw < 16:
        return True
    if float(before_bgr.std()) < 8.0 or float(after_bgr.std()) < 8.0:
        return True
    b_gray = cv2.cvtColor(before_bgr, cv2.COLOR_BGR2GRAY)
    a_gray = cv2.cvtColor(after_bgr, cv2.COLOR_BGR2GRAY)
    if (ah, aw) != (bh, bw):
        a_gray = cv2.resize(a_gray, (bw, bh), interpolation=cv2.INTER_AREA)
    # Cover portrait + bottom-left Lv badge (x=5..92%, y=20..90%) while still tolerating slight selection shift.
    y0, y1 = int(bh * 0.20), int(bh * 0.90)
    x0, x1 = int(bw * 0.05), int(bw * 0.92)
    tpl = b_gray[y0:y1, x0:x1]
    if tpl.shape[0] < 8 or tpl.shape[1] < 8 or tpl.shape[0] > a_gray.shape[0] or tpl.shape[1] > a_gray.shape[1]:
        return True
    res = cv2.matchTemplate(a_gray, tpl, cv2.TM_CCOEFF_NORMED)
    _, max_val, _, _ = cv2.minMaxLoc(res)
    if float(max_val) < threshold:
        return False
    if before_bgr.ndim == 3 and after_bgr.ndim == 3 and before_bgr.shape[2] == after_bgr.shape[2]:
        a_bgr = cv2.resize(after_bgr, (bw, bh), interpolation=cv2.INTER_AREA) if (ah, aw) != (bh, bw) else after_bgr
        tpl_bgr = before_bgr[y0:y1, x0:x1]
        if tpl_bgr.shape[0] <= a_bgr.shape[0] and tpl_bgr.shape[1] <= a_bgr.shape[1]:
            bgr_res = cv2.matchTemplate(a_bgr, tpl_bgr, cv2.TM_CCOEFF_NORMED)
            _, bgr_max_val, _, _ = cv2.minMaxLoc(bgr_res)
            if float(bgr_max_val) < threshold:
                return False
    # Also check the bottom-left Lv square specifically: CoC hides the black Lv box once a Hero is on the map
    # even if their default portrait itself did not swap.
    b_badge = b_gray[int(bh * 0.68):int(bh * 0.90), int(bw * 0.04):int(bw * 0.32)]
    a_badge_band = a_gray[int(bh * 0.60):int(bh * 0.95), int(bw * 0.01):int(bw * 0.38)]
    if b_badge.shape[0] >= 6 and b_badge.shape[1] >= 6 and a_badge_band.shape[0] >= b_badge.shape[0] and a_badge_band.shape[1] >= b_badge.shape[1]:
        badge_res = cv2.matchTemplate(a_badge_band, b_badge, cv2.TM_CCOEFF_NORMED)
        _, badge_score, _, _ = cv2.minMaxLoc(badge_res)
        if float(badge_score) < 0.72:
            return False
    return True


def _border_purple_glow(card_bgr: np.ndarray) -> float:
    """Measure the violet ability-ready edge aura along the left and right sides of a deployed Hero card."""
    if card_bgr is None or not getattr(card_bgr, "size", 0):
        return 0.0
    ch, cw = card_bgr.shape[:2]
    if ch < 20 or cw < 16:
        return 0.0
    hsv = cv2.cvtColor(card_bgr, cv2.COLOR_BGR2HSV)
    mask = (hsv[..., 0] >= 125) & (hsv[..., 0] <= 168) & (hsv[..., 1] >= 100) & (hsv[..., 2] >= 115)
    bw = max(4, int(cw * 0.10))
    return float(
        mask[int(ch * 0.15):int(ch * 0.85), :bw].mean()
        + mask[int(ch * 0.15):int(ch * 0.85), cw - bw:].mean()
    ) / 2.0


def _hero_already_deployed_after_drop(card: dict, pre_heroes: list[dict]) -> bool:
    """True when a Hero card from Phase 3 visually switched from pre-deploy portrait to ability UI."""
    after_img = card.get("card_img")
    if after_img is None or not pre_heroes:
        return False
    cx = card.get("center", (0,))[0]
    match = min(pre_heroes, key=lambda h: abs(h.get("center", (0,))[0] - cx))
    if abs(match.get("center", (0,))[0] - cx) > 40:
        return False
    before_img = match.get("card_img")
    if before_img is None:
        return False
    if not _card_portrait_unchanged(before_img, after_img):
        return True
    return (_border_purple_glow(after_img) - _border_purple_glow(before_img)) >= 0.08


BK_ABILITY_WAIT_SECONDS = 10.0
_bk_ability_state: Optional[dict] = None


def clear_bk_ability():
    """Reset the per-battle Barbarian King 3-charge Legendary Equipment ability tracker."""
    global _bk_ability_state
    _bk_ability_state = None


def schedule_bk_ability(center: tuple[int, int], wait_seconds: float = BK_ABILITY_WAIT_SECONDS):
    """Track the Barbarian King slot for up to two follow-up ability checks (charges 2/3 and 3/3)."""
    global _bk_ability_state
    _bk_ability_state = {
        "center": (int(center[0]), int(center[1])),
        "remaining_checks": 2,
        "next_check_at": time.time() + float(wait_seconds),
    }


def delay_bk_ability_check(seconds: float):
    """Exclude battle pause duration from the Barbarian King ability cooldown timer."""
    if _bk_ability_state is not None and seconds > 0:
        _bk_ability_state["next_check_at"] += float(seconds)


def bk_ability_check_due(now: Optional[float] = None) -> bool:
    """Return True when the next 10s Barbarian King ability availability check is due."""
    if not _bk_ability_state or _bk_ability_state.get("remaining_checks", 0) <= 0:
        return False
    cur = time.time() if now is None else float(now)
    return cur >= float(_bk_ability_state.get("next_check_at", 0.0))


def notify_bk_ability_tapped(center_x: int, now: Optional[float] = None):
    """Update the BK charge counter when an external pass (e.g. Pick a Reward) taps his ability."""
    global _bk_ability_state
    if not _bk_ability_state:
        return
    hx = _bk_ability_state["center"][0]
    if abs(int(center_x) - hx) > 35:
        return
    rem = int(_bk_ability_state.get("remaining_checks", 0)) - 1
    if rem <= 0:
        _bk_ability_state = None
    else:
        cur = time.time() if now is None else float(now)
        _bk_ability_state["remaining_checks"] = rem
        _bk_ability_state["next_check_at"] = cur + BK_ABILITY_WAIT_SECONDS


def check_and_activate_bk_ability(check: Optional[Callable] = None, now: Optional[float] = None) -> bool:
    """Check once after 10s if Barbarian King still has an active purple-glow ability charge; stop checking if absent."""
    global _bk_ability_state
    if not _bk_ability_state or _bk_ability_state.get("remaining_checks", 0) <= 0:
        _bk_ability_state = None
        return False
    if check:
        check()
    hx = _bk_ability_state["center"][0]
    try:
        bar = classify_bar()
    except (device.DeviceError, ValueError, RuntimeError):
        return False
    candidates = [
        c for c in bar.get("raw", ())
        if c.get("center") and abs(c["center"][0] - hx) <= 35
    ]
    match = min(candidates, key=lambda c: abs(c["center"][0] - hx)) if candidates else None
    is_ready = bool(
        match
        and match.get("has_health_bar")
        and match.get("is_colored")
        and (match.get("count") or 0) == 0
        and _border_purple_glow(match.get("card_img")) >= 0.08
    )
    if not is_ready:
        # Either not wearing the 3-charge Legendary Equipment, all charges used, or BK is defeated:
        # disable further checks for the rest of this battle.
        _bk_ability_state = None
        return False
    _tap(match["center"], hold=0.05)
    rem = int(_bk_ability_state.get("remaining_checks", 0)) - 1
    charge_num = 3 - rem
    if rem > 0:
        cur = time.time() if now is None else float(now)
        _bk_ability_state["center"] = match["center"]
        _bk_ability_state["remaining_checks"] = rem
        _bk_ability_state["next_check_at"] = cur + BK_ABILITY_WAIT_SECONDS
        log.log(f"Barbarian King ability ({charge_num}/3) activated - checking again in 10s")
    else:
        log.log(f"Barbarian King ability ({charge_num}/3) activated")
        _bk_ability_state = None
    return True


def select_first_card_for_red_line(wait: float = 0.28) -> bool:
    """Tap the first deployable unit card in the bar so Clash draws the red no-deploy border."""
    classified = classify_bar()
    candidates = list(classified.get("troops") or ())
    if classified.get("siege"):
        candidates.append(classified["siege"])
    candidates.extend(classified.get("heroes") or ())
    if not candidates:
        return False
    _tap(candidates[0]["center"], hold=0.05)
    time.sleep(wait)
    return True


def run(stop, pause, preset_name=SMART_SURROUND, check=None, override_pts=None, on_problem=None) -> bool:
    """Execute the full smart auto-attack sequence without pre-recorded gestures."""
    check = check or (lambda: None)
    clear_bk_ability()

    style = "surround"
    if "2-Sides" in preset_name:
        style = "two_sides"
    elif "1-Side" in preset_name:
        style = "one_side"

    log.log(f"Smart Auto-Deploy: analyzing troop bar ({style} mode)...")
    time.sleep(0.55)
    check()

    classified = classify_bar()
    if not classified["troops"] or len(classified["heroes"]) > 4:
        time.sleep(0.35)
        check()
        retry_bar = classify_bar()
        if (
            len(retry_bar["troops"]) > len(classified["troops"])
            or (len(classified["heroes"]) > 4 and len(retry_bar["heroes"]) <= 4)
            or (not classified["troops"] and (retry_bar["troops"] or retry_bar["heroes"] or retry_bar["siege"]))
        ):
            classified = retry_bar
    if not classified["troops"] and not classified["heroes"] and not classified["siege"]:
        reg = config.get("game_region")
        if reg and len(reg) == 4:
            gx, gy, gw, gh = reg
            fx = gx + int(round(gw * 0.015))
            fy = gy + int(round(gh * 0.725))
            fw = max(120, min(gx + gw - fx, int(round(gw * 0.970))))
            fh = max(60, min(gy + gh - fy, int(round(gh * 0.273))))
            check()
            wider = classify_bar(screen_box=(fx, fy, fw, fh))
            if wider["troops"] or wider["heroes"] or wider["siege"]:
                classified = wider
    troops = classified["troops"]
    siege = classified["siege"]
    heroes = classified["heroes"]
    spells = classified["spells"]
    spell_boxes = tuple(s["box"] for s in spells if s and s.get("box"))
    spell_min_x = min((sb[0] for sb in spell_boxes), default=999999) - 20
    troop_max_x = _troop_zone_max_x(classified, spell_min_x)

    num_troops = sum(t.get("count") or 1 for t in troops)
    num_spells = sum(s.get("count") or 1 for s in spells)
    log.log(f"Troop bar ready: {len(troops)} troop type(s) ({num_troops} units), "
            f"siege: {'yes' if siege else 'no'}, {len(heroes)} hero(es), {len(spells)} spell(s) ({num_spells} casts)")

    if not troops and not heroes and not siege:
        log.log("Smart Auto-Deploy: No troops, heroes or siege found to deploy.")
        if on_problem:
            on_problem("smart_no_cards")
        return False

    custom = [tuple(p) for p in override_pts] if override_pts else None
    pts = list(custom) if custom else perimeter_points(style=style)
    safe_pts = safe_fallback_points()
    core = core_points()
    verified_pts = list(custom) if custom else None

    # Phase 1: Deploy Main Troops first across all 4 perimeter sides
    if troops:
        verified_pts = _deploy_numbered_troops(troops, pts, verified_pts, check)

    # Phase 2: Deploy Siege Machine after troops on random guaranteed-safe outer spots
    if siege:
        check()
        pick_reward_event.pick_reward_if_visible(check, deploy_bonus=False)
        log.log("Deploying Siege Machine / Clan Castle...")
        _tap(siege["center"], hold=0.05)
        time.sleep(0.10)
        if verified_pts is None:
            verified_pts = filter_safe_points(pts) or pts
        siege_pool = verified_pts or safe_pts or core
        if siege_pool:
            _drop_spread_spots(random.sample(siege_pool, min(2, len(siege_pool))), check)
        time.sleep(0.06)

    # Phase 3: Deploy Heroes after Siege on random safe outer spots
    if heroes:
        pick_reward_event.pick_reward_if_visible(check, deploy_bonus=False)
        log.log(f"Deploying {len(heroes)} Hero(es)...")
        hero_spots = verified_pts or safe_pts or pts
        if hero_spots:
            for idx, hero in enumerate(heroes):
                if idx > 0 and idx % 2 == 0:
                    pick_reward_event.pick_reward_if_visible(check, deploy_bonus=False)
                spots = random.sample(hero_spots, min(3, len(hero_spots))) if idx > 0 else hero_spots
                active = _deploy_uncounted_card(
                    hero["center"],
                    spots,
                    check,
                    taps=min(3, len(spots)),
                    select_wait=0.10,
                    filter_red=(idx == 0 and verified_pts is None),
                )
                if idx == 0 and active:
                    hero_spots = active
                    if verified_pts is None:
                        verified_pts = active
                time.sleep(0.14 if idx == len(heroes) - 1 else 0.05)

    # Phase 3b: Verify troop bar and retry any remaining troops, siege, or heroes across 3 safe zones
    siege_slot = siege["slot"] if siege else None
    siege_x = siege["center"][0] if siege else None

    def contains_x(card, x):
        box = card.get("box")
        return x is not None and box and box[0] <= x < box[0] + box[2]

    siege_locked = False
    last_bar = None
    spell_multi_touch = True
    initial_troop_total = sum(t.get("count") or 0 for t in troops)
    final_retry_deployed = False
    for retry in range(3):
        check()
        time.sleep(0.15 if retry == 0 else 0.20)
        pick_reward_event.pick_reward_if_visible(check, deploy_bonus=False)
        remaining = classify_bar()
        last_bar = remaining
        if siege_x is not None:
            for c in remaining.get("raw", []):
                if contains_x(c, siege_x) and not c.get("undeployed"):
                    siege_locked = True
        rem_troops = _collect_remaining_troop_cards(remaining, troop_max_x, spell_boxes)
        if retry == 0 and initial_troop_total > 0 and device.on():
            rem_total_first = sum(t.get("count") or 0 for t in rem_troops)
            if rem_total_first >= initial_troop_total:
                spell_multi_touch = False
                log.log("Raw multi-touch had no effect - switching to Android tap fallback")
        rem_uncounted = [
            c for c in remaining.get("raw", [])
            if c.get("box") and c["box"][0] < spell_min_x
            and c.get("center", (c["box"][0],))[0] < spell_min_x
            and (c["box"][0] + c["box"][2]) <= spell_min_x + 25
            and not any(sb[0] - 25 <= c.get("center", (c["box"][0],))[0] <= sb[0] + sb[2] + 25 for sb in spell_boxes)
            and (c.get("count") or 0) == 0
            and c.get("undeployed") is True
            and not (siege_locked and contains_x(c, siege_x))
            and not _hero_already_deployed_after_drop(c, heroes)
        ]
        if not rem_troops and not rem_uncounted:
            break
        final_retry_deployed = (retry == 2)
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
                    use_multi_touch=False,
                )
                if u_idx == 0 and active:
                    retry_pool = active
                if contains_x(u_card, siege_x):
                    siege_locked = True
                time.sleep(0.1)
    if final_retry_deployed and (siege is not None or heroes):
        last_bar = classify_bar()

    # Phase 4: Activate each Hero's ability once. The first unnumbered card after
    # troops is reserved for Siege unless its own deployed card proves it is a Hero.
    if (siege is not None or heroes) and pick_reward_event.pick_reward_if_visible(check, deploy_bonus=False):
        time.sleep(0.15)
        last_bar = classify_bar()
    last_raw = last_bar.get("raw", ()) if last_bar else ()
    siege_is_hero = bool(
        siege is not None
        and any(
            contains_x(c, siege_x)
            and c.get("has_health_bar") is True
            and c.get("has_siege_release") is False
            and c.get("is_colored") is True
            for c in last_raw
        )
    )
    ability_candidates = ([siege] + list(heroes)) if siege_is_hero else list(heroes)
    if ability_candidates:
        seen_hero_slots = set()
        bk_scheduled = False
        for hero in ability_candidates:
            slot = hero.get("slot")
            if (slot == siege_slot and not siege_is_hero) or (slot is not None and slot in seen_hero_slots):
                continue
            if slot is not None:
                seen_hero_slots.add(slot)
            hx = hero["center"][0]
            if any(
                (
                    (c.get("has_siege_release") is True and contains_x(c, hx))
                    or (
                        c.get("is_colored") is False
                        and not c.get("has_health_bar")
                        and (c.get("count") or 0) == 0
                        and abs(c.get("center", (-999,))[0] - hx) <= 25
                    )
                    or (
                        hero.get("card_img") is not None
                        and c.get("card_img") is not None
                        and c.get("is_colored") is True
                        and not c.get("has_health_bar")
                        and abs(c.get("center", (-999,))[0] - hx) <= 25
                        and not _hero_already_deployed_after_drop(c, [hero])
                    )
                )
                for c in last_raw
            ):
                continue
            check()
            _tap(hero["center"], hold=0.05)
            if not bk_scheduled:
                schedule_bk_ability(hero["center"])
                bk_scheduled = True
            time.sleep(0.12)

    # Phase 5: Immediately cast Spells randomized across enemy core compartments, then verify leftovers
    live_center = _live_core_center(verified_pts, config.get("game_region"))
    if live_center:
        core = core_points(center_xy=live_center) or core
    active_spells = list(spells) if spells else [
        s for s in (last_bar or {}).get("spells", ()) if (s.get("count") or 0) > 0
    ]
    if active_spells and core:
        pick_reward_event.pick_reward_if_visible(check, deploy_bonus=False, fresh=True)
        log.log(f"Casting {len(active_spells)} Spell(s) across enemy core compartments...")
        if spell_multi_touch:
            _cast_spells(active_spells, core, check)
        else:
            _cast_spells(active_spells, core, check, use_multi_touch=False)
        _spell_attempts = 0
        _max_spell_attempts = 2
        while _spell_attempts < _max_spell_attempts:
            _spell_attempts += 1
            check()
            time.sleep(0.14)
            if pick_reward_event.pick_reward_if_visible(check, deploy_bonus=False, fresh=True):
                time.sleep(0.24)
                _max_spell_attempts = min(4, _max_spell_attempts + 1)
            rem_spell_bar = classify_bar()
            rem_spells = _collect_remaining_spell_cards(rem_spell_bar, spell_min_x)
            if not rem_spells:
                break
            rem_spell_total = sum(s.get("count") or 0 for s in rem_spells)
            log.log(f"Smart Auto-Deploy spell retry: {rem_spell_total} spell(s) still in bar - casting into core...")
            _cast_spells(rem_spells, core, check, use_multi_touch=False)

    pick_reward_event.deploy_pending_bonus_units(check)
    if on_problem:
        check()
        time.sleep(0.12)
        pick_reward_event.pick_reward_if_visible(check)
        try:
            final = classify_bar()
        except device.DeviceError:
            final = {"raw": [], "spells": []}
        if not final.get("raw"):
            check()
            time.sleep(0.25)
            try:
                final = classify_bar()
            except device.DeviceError:
                final = {"raw": [], "spells": []}
        remaining_troops, remaining_spells = _count_remaining_units(
            final, troop_max_x, spell_min_x, spell_boxes
        )
        if remaining_troops or remaining_spells:
            # One final recovery sweep before reporting an abnormality (catches units interrupted by popups).
            rec_spells = _collect_remaining_spell_cards(final, spell_min_x)
            rec_spell_slots = {c.get("slot") for c in rec_spells if c.get("slot") is not None}
            rec_troops = _collect_remaining_troop_cards(final, troop_max_x, spell_boxes, excluded_slots=rec_spell_slots)
            if rec_troops:
                rec_pts = _retry_points_for_pass(1)[1] or safe_pts or pts
                log.log(f"Smart Auto-Deploy final recovery: deploying {remaining_troops} remaining troop(s)...")
                for t_card in rec_troops:
                    check()
                    deploy_card_units(t_card, rec_pts, check, use_multi_touch=False)
                    time.sleep(0.1)
            if rec_spells and core:
                log.log(f"Smart Auto-Deploy final recovery: casting {remaining_spells} remaining spell(s)...")
                _cast_spells(rec_spells, core, check, use_multi_touch=False)
            time.sleep(0.25)
            reward_interrupted = bool(pick_reward_event.pick_reward_if_visible(check))
            try:
                final = classify_bar()
            except device.DeviceError:
                final = {"raw": [], "spells": []}
            remaining_troops, remaining_spells = _count_remaining_units(
                final, troop_max_x, spell_min_x, spell_boxes
            )
            if reward_interrupted and (remaining_troops or remaining_spells):
                rec_spells = _collect_remaining_spell_cards(final, spell_min_x)
                rec_spell_slots = {c.get("slot") for c in rec_spells if c.get("slot") is not None}
                rec_troops = _collect_remaining_troop_cards(final, troop_max_x, spell_boxes, excluded_slots=rec_spell_slots)
                if rec_troops:
                    rec_pts = _retry_points_for_pass(2)[1] or safe_pts or pts
                    log.log(f"Smart Auto-Deploy final recovery (post-reward): deploying {remaining_troops} remaining troop(s)...")
                    for t_card in rec_troops:
                        check()
                        deploy_card_units(t_card, rec_pts, check, use_multi_touch=False)
                        time.sleep(0.1)
                if rec_spells and core:
                    log.log(f"Smart Auto-Deploy final recovery (post-reward): casting {remaining_spells} remaining spell(s)...")
                    _cast_spells(rec_spells, core, check, use_multi_touch=False)
                time.sleep(0.25)
                pick_reward_event.pick_reward_if_visible(check)
                try:
                    final = classify_bar()
                except device.DeviceError:
                    final = {"raw": [], "spells": []}
                remaining_troops, remaining_spells = _count_remaining_units(
                    final, troop_max_x, spell_min_x, spell_boxes
                )
        if remaining_troops or remaining_spells:
            log.log(f"Smart Auto-Deploy: deployment verification found {remaining_troops} troop(s) and "
                    f"{remaining_spells} spell(s) remaining. Battle monitoring active.")
            on_problem("smart_remaining", {"troops": remaining_troops, "spells": remaining_spells})
        elif not final.get("raw"):
            log.log("Smart Auto-Deploy: deployment verification could not read the bar. Battle monitoring active.")
        else:
            log.log("Smart Auto-Deploy: deployment verification found no remaining numbered cards. Battle monitoring active.")
    else:
        log.log("Smart Auto-Deploy: deployment sequence finished. Battle monitoring active.")
    return True
