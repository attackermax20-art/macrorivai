"""Count and deploy troop/spell leftovers after a recorded attack.

Only the white ``xN`` labels at the TOP of troop and spell cards are numeric counts. Hero level
badges live at the bottom of their cards and must never be added to the remaining-unit total.
Heroes are checked separately by card state; this helper does not treat a hero level as a troop.
"""
import re
import random
import threading
import time

import cv2
import numpy as np
from . import attacks, config, device, digits, log, loot, mouse, snips, vision

BAR_SNIP = "troop_bar"
SLOTS = 11            # card slots across the bar
HOLD = 2.0            # seconds to hold on the deploy spot per try
TRIES = 3             # holds per card before giving up on it
DEPLOY_BATCH = 4      # four rapid independent placements before the next batch
COUNT_TOP = 0.30      # xN labels are in this top band; hero levels are below it
COUNT_GAP = 0.018     # horizontal gap (fraction of bar width) separating two card labels
EVENT_COUNT = 24
EVENT_LEFT_LIMIT = 0.38
_event_card = [None]  # {count, rel_x}; remembered from the first skipped enemy base
_deploying = threading.Event()
_deploy_lock = threading.Lock()


def is_deploying():
    """True while normal or Debug leftover deployment still owns the input path."""
    return _deploying.is_set()


def bar_box():
    region = config.get("game_region")
    info = snips.load_all().get(BAR_SNIP)
    if not region or not info:
        return None
    return snips.to_screen(info["images"][0]["rel"], region)


def slot_state(crop):
    """'ready' (coloured card), 'used' (grey card) or 'empty' (map showing through)."""
    hsv = cv2.cvtColor(crop, cv2.COLOR_BGR2HSV)
    green = ((hsv[..., 0] > 35) & (hsv[..., 0] < 85) & (hsv[..., 1] > 60)).mean()
    if green > 0.3:
        return "empty"
    return "ready" if hsv[..., 1].mean() > 70 else "used"


def scan(box=None):
    """[(slot index, (x, y) screen centre, state)] left to right."""
    box = box or bar_box()
    x, y, w, h = box
    raw = device.grab((x, y, x + w, y + h))
    if raw is None:
        return []
    img = cv2.cvtColor(np.array(raw), cv2.COLOR_RGB2BGR)
    out = []
    for i in range(SLOTS):
        cx = int(w * (i + 0.5) / SLOTS)
        half = max(4, int(w / SLOTS * 0.33))
        crop = img[int(h * 0.1):int(h * 0.9), max(0, cx - half):cx + half]
        out.append((i, (x + cx, y + h // 2), slot_state(crop)))
    return out


def _number_groups(mask, gap):
    """Return component groups separated by a card-sized horizontal gap."""
    n, labels, stats, _ = cv2.connectedComponentsWithStats(mask)
    components = []
    for i in range(1, n):
        x, y, w, h, area = stats[i]
        if area >= 3:
            components.append((x, y, w, h, i))
    components.sort(key=lambda item: item[0])
    groups = []
    for component in components:
        x, _y, w, _h, _i = component
        if not groups or x - (groups[-1][-1][0] + groups[-1][-1][2]) > gap:
            groups.append([component])
        else:
            groups[-1].append(component)
    return groups, labels


def counted_cards_from_image(bgr, screen_box=(0, 0, 1, 1)):
    """Read positive top ``xN`` labels as [{count, centre, rel_x}].

    The cropped top band deliberately excludes bottom hero/spell/troop level badges. ``grouped=False``
    is correct here because compact card counts have no thousands separators.
    """
    if bgr is None or not getattr(bgr, "size", 0):
        return []
    h, w = bgr.shape[:2]
    top_h = max(12, min(h, int(round(h * COUNT_TOP))))
    mask, _position = loot._digit_mask(bgr[:top_h])
    groups, labels = _number_groups(mask, max(8, int(round(w * COUNT_GAP))))
    sx, sy, sw, sh = screen_box
    cards = []
    for group in groups:
        x0 = min(c[0] for c in group)
        y0 = min(c[1] for c in group)
        x1 = max(c[0] + c[2] for c in group)
        y1 = max(c[1] + c[3] for c in group)
        group_mask = np.zeros((y1 - y0, x1 - x0), dtype=np.uint8)
        for _x, _y, _cw, _ch, label in group:
            group_mask[labels[y0:y1, x0:x1] == label] = 255
        cleaned = digits.trim_junk(group_mask)
        # The troop-bar snip can clip the very top row of an outlined digit by one pixel. The
        # second independent event read plus exact x24/left-position check guards that case.
        value, confident = digits.read(cleaned, min_score=0.48, grouped=False)
        if not confident or value is None or not 0 < value <= 999:
            continue
        rel_x = ((x0 + x1) / 2) / max(1, w)
        cards.append({
            "count": value,
            # The label sits inside the upper part of its own card; its x is a safe selection x.
            "centre": (int(sx + rel_x * sw), int(sy + sh * 0.55)),
            "rel_x": float(rel_x),
        })
    return sorted(cards, key=lambda card: card["rel_x"])


def scan_counts(box=None, fresh=False):
    """Read remaining numeric troop/spell counts. Hero levels are outside the sampled band."""
    box = box or bar_box()
    if not box:
        return []
    x, y, w, h = box
    raw = device.grab((x, y, x + w, y + h), fresh=fresh)
    if raw is None:
        return []
    img = cv2.cvtColor(np.array(raw), cv2.COLOR_RGB2BGR)
    return counted_cards_from_image(img, box)


def counts_for_boxes(cards, boxes):
    """Return one top ``xN`` count per screen-space box, or ``None``.

    ``counted_cards_from_image`` already excludes bottom hero/level badges. Matching
    by the detected label's screen x keeps this independent of fixed slot spacing.
    """
    out = []
    for x, _y, w, _h in boxes:
        centre = x + w / 2
        inside = [card for card in cards if x <= card["centre"][0] <= x + w]
        chosen = min(inside, key=lambda card: abs(card["centre"][0] - centre)) if inside else None
        out.append(chosen["count"] if chosen else None)
    return out


def _longest_run_with_small_gaps(values, max_gap=2):
    indices = np.flatnonzero(values)
    if not indices.size:
        return 0
    current_start = previous = int(indices[0])
    best = 1
    for value in indices[1:]:
        value = int(value)
        if value - previous > max_gap + 1:
            current_start = value
        previous = value
        best = max(best, previous - current_start + 1)
    return best


def _cluster_lines(edges_slice, min_proj):
    """Return column indices of clustered strong vertical edges."""
    projection = (edges_slice > 0).sum(axis=0)
    strong = np.flatnonzero(projection >= min_proj)
    clusters = []
    for x in strong.tolist():
        if not clusters or x - clusters[-1][-1] > 3:
            clusters.append([x])
        else:
            clusters[-1].append(x)
    return [max(group, key=lambda x: int(projection[x])) for group in clusters], projection


def _scan_card_pairs(lines, projection, edges, band_top, band_bottom, expected, min_width, max_width,
                     solid_thresh, *, refine=True, upper_sides=None):
    """Pair vertical card borders whose lower frame has a continuous horizontal edge."""
    bottom_band = edges[max(0, band_top):max(1, band_bottom)]
    bottom_columns = (bottom_band > 0).any(axis=0)
    required = 0.68 if refine else 0.80
    width_weight = 2.0 if refine else 5.0

    def has_solid_bottom(x0: int, x1: int) -> bool:
        width = x1 - x0 + 1
        return _longest_run_with_small_gaps(bottom_columns[x0:x0 + width]) >= width * required

    candidates = []
    for i, x0 in enumerate(lines):
        for x1 in lines[i + 1:]:
            width = x1 - x0 + 1
            if width < min_width:
                continue
            if width > max_width:
                break
            if upper_sides is not None and min(upper_sides[x0], upper_sides[x1]) < 0.72:
                continue
            if not has_solid_bottom(x0, x1):
                continue
            score = float(projection[x0] + projection[x1] - abs(width - expected) * width_weight)
            candidates.append((score, x0, x1))
    pairs = []
    for _score, x0, x1 in sorted(candidates, reverse=True):
        # Neighbouring cards may share one detected border pixel.
        if any(not (x1 <= left or x0 >= right) for left, right in pairs):
            continue
        pairs.append((x0, x1))
    pairs.sort()
    if not pairs or not refine:
        return pairs, has_solid_bottom

    # The first pass reliably finds card starts, but an artwork edge inside a
    # wide spell card can look like its right border. Refine every right edge
    # to the last strong boundary before the next card starts. For the final
    # occupied card, allow a wider card and stop at its last solid boundary;
    # dashed empty-slot borders are weaker and do not qualify.
    starts = [left for left, _right in pairs]
    solid_lines = [x for x in lines if projection[x] >= solid_thresh]
    refined = []
    for index, left in enumerate(starts):
        limit = min(left + max_width, starts[index + 1] - 4) if index + 1 < len(starts) else left + max(max_width, expected * 1.75)
        rights = [x for x in solid_lines if left + min_width <= x <= limit and has_solid_bottom(left, x)]
        refined.append((left, max(rights) if rights else pairs[index][1]))
    return refined, has_solid_bottom


def _candidate_bottom_rows(edges, w, h):
    """Find strong horizontal bottom-border rows in the lower half of a bar crop."""
    row_edges = (edges > 0).sum(axis=1)
    start_y = max(20, int(h * 0.45))
    min_row_edges = max(45, int(w * 0.045))
    peaks = []
    ranked = sorted(range(start_y, h), key=lambda y: int(row_edges[y]), reverse=True)
    for y in ranked:
        if int(row_edges[y]) < min_row_edges:
            break
        if all(abs(y - prev) >= 8 for prev in peaks):
            peaks.append(y)
        if len(peaks) >= 6:
            break
    if (h - 1) not in peaks:
        peaks.append(h - 1)
    return peaks


def _estimate_card_top(edges, pairs, bottom_y, h):
    """Estimate the top border row of detected cards inside their column intervals."""
    avg_w = max(36.0, sum((x1 - x0 + 1) for x0, x1 in pairs) / len(pairs))
    max_top = max(0, bottom_y - int(round(avg_w * 0.75)))
    if max_top <= 4:
        return 0
    col_mask = np.zeros(edges.shape[1], dtype=bool)
    for x0, x1 in pairs:
        col_mask[max(0, x0 + 3):min(edges.shape[1], x1 - 2)] = True
    total_cols = int(col_mask.sum())
    if total_cols <= 0:
        return 0
    row_cov = (edges[:max_top, col_mask] > 0).sum(axis=1) / float(total_cols)
    best_top = int(np.argmax(row_cov))
    if float(row_cov[best_top]) >= 0.35:
        return best_top
    if bottom_y < h - 1 and h > avg_w * 1.45:
        return max(0, bottom_y - int(round(avg_w * 1.26)))
    return 0


def _scaled_card_pairs(edges, expected):
    """Match card borders at several scales on a shared, near-bottom edge row."""
    h = edges.shape[0]
    rows = (edges > 0).sum(axis=1)
    bottom = max(range(max(20, h - 15), h), key=lambda y: int(rows[y]))
    best_score = 0.0
    best = []
    for scale in (0.52, 0.61, 0.67, 0.70, 0.75, 0.80, 0.91, 1.03, 1.16, 1.30):
        width = expected * scale
        start = max(0, bottom - int(round(width * 1.65)))
        lines, projection = _cluster_lines(edges[start:bottom + 1], max(15, int(width * 0.42)))
        radius = max(4, min(6, int(round(width * 0.04))))
        # Both sides should be traceable through the upper half of the card.
        # This rejects portrait/details that split full-size cards into fake small ones.
        upper = edges[max(0, bottom - round(width * 1.31)):max(1, bottom - round(width * 0.68))]
        if not upper.size:
            continue
        upper_sides = (cv2.dilate(upper, np.ones((1, 7), np.uint8)) > 0).mean(axis=0)
        pairs, _ = _scan_card_pairs(
            lines, projection, edges, bottom - radius, min(h, bottom + radius + 1),
            width, width * 0.86, width * 1.14, width * 0.52, refine=False, upper_sides=upper_sides,
        )
        # A common width with strong vertical and lower borders beats a few
        # oversized boxes assembled from adjacent cards or map artwork.
        score = sum(1 - 2.5 * abs((x1 - x0 + 1) / width - 1) for x0, x1 in pairs)
        if score > best_score:
            best_score, best = score, pairs
    if len(best) < 2:
        return [], 0, bottom
    width = float(np.median([x1 - x0 + 1 for x0, x1 in best]))
    predicted_top = bottom - int(round(width * 1.31))
    # Keep the top search near the estimated card height. A shared HUD divider
    # above a compact bar can be stronger than the actual portrait borders.
    radius = max(5, int(round(width * 0.30)))
    lo, hi = max(0, predicted_top - radius), min(bottom, predicted_top + radius + 1)
    if hi <= lo:
        return best, 0, bottom
    columns = np.zeros(edges.shape[1], dtype=bool)
    for left, right in best:
        inset = max(3, int(round((right - left) * 0.08)))
        columns[left + inset:right - inset + 1] = True
    coverage = (edges[lo:hi, columns] > 0).mean(axis=1)
    distance = np.abs(np.arange(lo, hi) - predicted_top) / radius
    top = lo + int(np.argmax(coverage - 0.30 * distance))
    return best, top, bottom


def card_boxes_from_image(bgr, screen_box=(0, 0, 1, 1)):
    """Detect occupied card rectangles from the full troop bar.

    The strong near-vertical card borders determine each left/right edge. The
    saved troop-bar snip already spans the common card height, while a real
    card's lower frame is continuous and an empty battlefield slot is dashed.
    When DPI or Clash Deployment Bar sizing shifts or resizes cards, fallback
    passes scan shifted horizontal bottom bands and wider card-width limits.
    """
    if bgr is None or not getattr(bgr, "size", 0):
        return []
    h, w = bgr.shape[:2]
    if h < 40 or w < 100:
        return []
    gray = cv2.cvtColor(bgr, cv2.COLOR_BGR2GRAY)
    edges = cv2.Canny(gray, 60, 160)

    expected = max(36.0, (w / SLOTS) * 0.90)
    min_width, max_width = expected * 0.72, expected * 1.23
    common_top = 0
    common_bottom = h - 1

    lines, projection = _cluster_lines(edges, max(18, int(round(h * 0.30))))
    pairs, has_solid_bottom = _scan_card_pairs(
        lines, projection, edges,
        max(0, common_bottom - 14), common_bottom + 1,
        expected, min_width, max_width, h * 0.40,
    )

    scaled_pairs, scaled_top, scaled_bottom = _scaled_card_pairs(edges, expected)
    same_cards = len(scaled_pairs) == len(pairs) and all(
        min(right, scaled_right) - max(left, scaled_left) >= 0.70 * min(right - left, scaled_right - scaled_left)
        for (left, right), (scaled_left, scaled_right) in zip(pairs, scaled_pairs)
    )
    if scaled_pairs and (len(scaled_pairs) > len(pairs) or (same_cards and scaled_top > 0)):
        sx, sy, _sw, _sh = screen_box
        return [(sx + x0, sy + scaled_top, x1 - x0 + 1, scaled_bottom - scaled_top + 1)
                for x0, x1 in scaled_pairs]

    if not pairs:
        width_bounds = (
            (min_width, max_width),
            (max(28.0, expected * 0.50), max(72.0, expected * 1.65)),
        )
        for bottom_y in _candidate_bottom_rows(edges, w, h):
            band_span = min(bottom_y + 1, max(90, int(round(expected * 2.2))))
            scan_top = max(0, bottom_y + 1 - band_span)
            sub_h = bottom_y + 1 - scan_top
            sub_lines, sub_proj = _cluster_lines(
                edges[scan_top:bottom_y + 1],
                max(18, int(round(sub_h * 0.25))),
            )
            if len(sub_lines) < 2:
                continue
            for w_min, w_max in width_bounds:
                cand_pairs, cand_solid = _scan_card_pairs(
                    sub_lines, sub_proj, edges,
                    max(0, bottom_y - 8), min(h, bottom_y + 7),
                    expected, w_min, w_max, sub_h * 0.34,
                )
                if cand_pairs:
                    pairs = cand_pairs
                    has_solid_bottom = cand_solid
                    common_bottom = bottom_y
                    common_top = _estimate_card_top(edges, pairs, common_bottom, h)
                    break
            if pairs:
                break

    if not pairs:
        return []

    sx, sy, _sw, _sh = screen_box
    found = []
    for x0, x1 in pairs:
        x, width = x0, x1 - x0 + 1
        crop = bgr[common_top:common_bottom + 1, x:x + width]
        if crop.size and has_solid_bottom(x0, x1):
            found.append((int(sx + x), int(sy + common_top), int(width),
                          int(common_bottom - common_top + 1)))
    return found


def _explicit_x_count(crop):
    """Read only a literal top ``xN`` label; plain hero/upgrade levels are rejected.

    EasyOCR is used only to prove that an ``x`` prefix is present. The existing
    fast digit templates then supply the value, preserving repeated narrow
    digits such as ``x11`` that general OCR can collapse to ``x1``.
    """
    if crop is None or not getattr(crop, "size", 0):
        return None
    h = crop.shape[0]
    candidates = []
    prefix_seen = False
    # The shallow first crop keeps bottom level badges out and preserves narrow
    # repeated digits such as x11. The second pass is a fallback for clipped text.
    for fraction, scale in ((0.22, 3), (0.30, 2)):
        top = crop[:max(12, int(round(h * fraction)))]
        big = cv2.resize(top, None, fx=scale, fy=scale, interpolation=cv2.INTER_CUBIC)
        for _quad, text, confidence in vision.reader().readtext(
                big, detail=1, paragraph=False, allowlist="xX0123456789"):
            match = re.search(r"[xX]\s*(\d{1,3})", text or "")
            # General OCR can score the narrow game-font x11 quite low even
            # when the literal prefix is correct. The independent fast digit
            # templates below must also recognize the number, so this prefix
            # gate can safely be permissive without accepting hero levels.
            if match and float(confidence) >= 0.15:
                prefix_seen = True
                digits_text = match.group(1)
                value = int(digits_text)
                if 0 < value <= 999:
                    candidates.append((len(digits_text), float(confidence), value))
        if candidates:
            break
    if not prefix_seen:
        return None
    fast = counted_cards_from_image(crop, (0, 0, crop.shape[1], crop.shape[0]))
    if fast:
        # The top label is normally the only accepted group. If edge artwork
        # survives the mask, the rightmost group is the real top-right count.
        return fast[-1]["count"]
    return max(candidates)[2] if candidates else None


def scan_card_boxes(box=None, fresh=False):
    """Detect all occupied troop-bar cards and their explicit top xN counts."""
    box = box or bar_box()
    if not box:
        return []
    x, y, w, h = box
    raw = device.grab((x, y, x + w, y + h), fresh=fresh)
    if raw is None:
        return []
    bgr = cv2.cvtColor(np.array(raw), cv2.COLOR_RGB2BGR)
    boxes = card_boxes_from_image(bgr, box)
    out = []
    for card_box in boxes:
        bx, by, bw, bh = card_box
        crop = bgr[by - y:by - y + bh, bx - x:bx - x + bw]
        out.append({"box": card_box, "count": _explicit_x_count(crop)})
    return out


def troop_cards_before_heroes(cards):
    """Return numbered troop cards to the left of the hero block.

    A siege card plus the heroes form a run of cards without a top ``xN``.
    A later numbered run is spells, so it and everything after the hero block
    must remain untouched. If no later numbered card exists, every visible
    top count is necessarily still on the troop side and is safe to deploy.
    """
    boundary = len(cards)
    index = 0
    while index < len(cards):
        if cards[index].get("count") is not None:
            index += 1
            continue
        end = index
        while end < len(cards) and cards[end].get("count") is None:
            end += 1
        has_number_after = any(card.get("count") is not None for card in cards[end:])
        if end - index >= 2 and has_number_after:
            boundary = index
            break
        index = end
    return [card for card in cards[:boundary] if card.get("count") is not None]


def scan_troop_counts(box=None, fresh=False):
    """Numbered leftover troop cards only; heroes and everything right of them are excluded."""
    box = box or bar_box()
    if not box:
        return []
    x, _y, w, _h = box
    cards = scan_card_boxes(box, fresh=fresh)
    for card in cards:
        bx, by, bw, bh = card["box"]
        centre_x = bx + bw // 2
        card["centre"] = (centre_x, by + bh // 2)
        card["rel_x"] = (centre_x - x) / max(1, w)
    return troop_cards_before_heroes(cards)


def clear_event():
    _event_card[0] = None


def event_seen():
    return _event_card[0] is not None


def detect_event_troop(expected=EVENT_COUNT, check=None):
    """Confirm the left-side event ``x24`` twice and remember its relative card position."""
    check = check or (lambda: None)
    reads = []
    for attempt in range(2):
        check()
        cards = [card for card in scan_counts(fresh=True)
                 if card["count"] == expected and card["rel_x"] <= EVENT_LEFT_LIMIT]
        reads.append(cards[0] if cards else None)
        if attempt == 0:
            time.sleep(0.15)
    first, second = reads
    if not first or not second or abs(first["rel_x"] - second["rel_x"]) > 0.035:
        return None
    _event_card[0] = {"count": expected, "rel_x": (first["rel_x"] + second["rel_x"]) / 2}
    return dict(_event_card[0])


def deploy_spot(folder):
    """First place the recording tapped outside the troop bar (camera drags are skipped)."""
    atk = attacks.load(folder) if folder else None
    region = config.get("game_region")
    info = snips.load_all().get(BAR_SNIP)
    if not atk or not region or not info:
        return None
    bar_top = info["images"][0]["rel"][1]
    down = None
    for e in atk["events"]:
        if e.get("pressed") is True:
            down = e
        elif e.get("pressed") is False and down:
            moved = abs(e["rx"] - down["rx"]) + abs(e["ry"] - down["ry"])
            if moved < 0.02 and down["ry"] < bar_top - 0.02:
                gx, gy, gw, gh = region
                return int(gx + down["rx"] * gw), int(gy + down["ry"] * gh)
            down = None
    return None


def _hold(x, y, seconds, check):
    mouse.press(x, y)                           # left down
    try:
        end = time.time() + seconds
        while time.time() < end:
            check()
            time.sleep(0.05)
    finally:
        mouse.release()                         # always let go


def path_screen():
    """The recorded deploy path (Settings > Automation) as screen points, or None."""
    rel = config.get("leftovers_path")
    region = config.get("game_region")
    if not rel or not region or len(rel) < 2:
        return None
    gx, gy, gw, gh = region
    return [(int(gx + rx * gw), int(gy + ry * gh)) for rx, ry in rel]


def _drag_path(pts, seconds, check):
    """Press at the start of the path, move along it over `seconds`, release (troops pour out)."""
    seg = [((ax, ay), (bx, by)) for (ax, ay), (bx, by) in zip(pts, pts[1:])]
    total = sum(abs(bx - ax) + abs(by - ay) for (ax, ay), (bx, by) in seg) or 1
    mouse.press(*pts[0])                        # left down
    try:
        for (ax, ay), (bx, by) in seg:
            dur = seconds * (abs(bx - ax) + abs(by - ay)) / total
            steps = max(1, int(dur / 0.02))
            for k in range(1, steps + 1):
                check()
                mouse.move_to(int(ax + (bx - ax) * k / steps), int(ay + (by - ay) * k / steps))
                time.sleep(dur / steps)
    finally:
        mouse.release()                         # always let go


def _sample_path(points, count):
    """Spread exactly ``count`` independent deployment taps over the full saved route by distance."""
    if count <= 0 or not points:
        return []
    if len(points) == 1:
        return [points[0]] * count
    segments = []
    total = 0.0
    for (ax, ay), (bx, by) in zip(points, points[1:]):
        length = float(np.hypot(bx - ax, by - ay))
        if length > 0:
            segments.append((total, total + length, (ax, ay), (bx, by)))
            total += length
    if not segments:
        return [points[0]] * count

    sampled = []
    for i in range(count):
        target = total * i / max(1, count - 1)
        start, end, (ax, ay), (bx, by) = next(
            (segment for segment in segments if target <= segment[1]), segments[-1])
        ratio = 0.0 if end == start else (target - start) / (end - start)
        sampled.append((int(round(ax + (bx - ax) * ratio)), int(round(ay + (by - ay) * ratio))))
    return sampled


def _spread_near_spot(spot, count, region):
    """Fallback scatter along the nearest battlefield edge instead of stacking every tap on one point."""
    if count <= 0:
        return []
    if count == 1 or not region:
        return [spot] * count
    gx, gy, gw, gh = region
    x, y = spot
    # A recorded troop drop is normally beside one edge of the deployable base.
    # Spread parallel to that nearest edge so taps remain near the known-valid
    # deployment line rather than wandering into the protected centre.
    horizontal = min(y - gy, gy + gh - y) <= min(x - gx, gx + gw - x)
    half_span = max(55, min(150, int(min(gw, gh) * 0.11)))
    pad = 12
    if horizontal:
        start = (max(gx + pad, x - half_span), y)
        end = (min(gx + gw - pad, x + half_span), y)
    else:
        start = (x, max(gy + pad, y - half_span))
        end = (x, min(gy + gh - pad, y + half_span))
    return _sample_path([start, end], count)


def _random_saved_spots(points, count, rng=None):
    """Choose exactly ``count`` saved click spots in shuffled cycles without inventing coordinates."""
    if count <= 0 or not points:
        return []
    rng = rng or random.SystemRandom()
    unique = list(dict.fromkeys((int(x), int(y)) for x, y in points))
    chosen = []
    while len(chosen) < count:
        cycle = list(unique)
        rng.shuffle(cycle)
        chosen.extend(cycle[:count - len(chosen)])
    return chosen


def _reliable_taps(points, check):
    """Send rapid four-placement batches in both modes, preserving independent taps."""
    if not points:
        return
    for start in range(0, len(points), DEPLOY_BATCH):
        check()
        batch = points[start:start + DEPLOY_BATCH]
        if device.on():
            device.tap_path(batch)
        else:
            for point in batch:
                check()
                mouse.click_xy(*point, hold=0.035)
        # Keep batches visually near-simultaneous while giving the game one
        # render/input slice before the next four placements.
        time.sleep(0.06)


def _same_card(cards, rel_x, expected=None, tolerance=0.055):
    if not cards:
        return None
    # Emptying an event card can shift every later card one slot left. Prefer the
    # original visible count wherever it moved before considering a nearby label.
    if expected is not None:
        # One emptied event card can move later cards about one slot left, but
        # an equally numbered spell far to the right must never be selected.
        exact = [card for card in cards if card["count"] == expected
                 and abs(card["rel_x"] - rel_x) <= max(tolerance, 0.12)]
        if exact:
            return min(exact, key=lambda card: abs(card["rel_x"] - rel_x))
    nearest = min(cards, key=lambda card: abs(card["rel_x"] - rel_x))
    if abs(nearest["rel_x"] - rel_x) <= tolerance and (expected is None or nearest["count"] <= expected):
        return nearest
    return None


def hero_status(box=None):
    """Conservative hero deployment status, kept separate from numeric xN counts.

    Grey middle cards have already been used/deployed. A coloured middle card with a bright ability
    badge is an active deployed hero. Anything else is reported as unconfirmed; this function never
    turns a hero level into a unit count and never clicks a hero based on an uncertain visual state.
    """
    box = box or bar_box()
    if not box:
        return {"deployed": 0, "unconfirmed": 0}
    x, y, w, h = box
    raw = device.grab((x, y, x + w, y + h), fresh=True)
    if raw is None:
        return {"deployed": 0, "unconfirmed": 0}
    img = cv2.cvtColor(np.array(raw), cv2.COLOR_RGB2BGR)
    counted = counted_cards_from_image(img, box)
    left = next((card for card in counted if card["rel_x"] <= EVENT_LEFT_LIMIT), None)
    right = next((card for card in counted if card["rel_x"] > 0.55), None)
    if not left or not right:
        return {"deployed": 0, "unconfirmed": 0}

    # In the event layout: event troop, siege, then heroes, then the first counted spell.
    start = min(0.82, left["rel_x"] + 1.5 / SLOTS)   # skip the siege card after the event troop
    end = max(start, right["rel_x"] - 0.50 / SLOTS)  # stop before the first counted spell card
    deployed = unconfirmed = 0
    for i in range(SLOTS):
        rel = (i + 0.5) / SLOTS
        if not start <= rel <= end:
            continue
        x0, x1 = int(i * w / SLOTS), int((i + 1) * w / SLOTS)
        crop = img[:int(h * 0.82), x0:x1]
        if crop.size == 0:
            continue
        state = slot_state(crop)
        if state == "empty":
            continue
        if state == "used":
            deployed += 1
            continue
        hsv = cv2.cvtColor(crop, cv2.COLOR_BGR2HSV)
        badge = ((hsv[:max(1, int(hsv.shape[0] * 0.55)), :max(1, int(hsv.shape[1] * 0.55)), 1] < 55) &
                 (hsv[:max(1, int(hsv.shape[0] * 0.55)), :max(1, int(hsv.shape[1] * 0.55)), 2] > 205)).mean()
        if badge >= 0.06:
            deployed += 1
        else:
            unconfirmed += 1
    return {"deployed": deployed, "unconfirmed": unconfirmed}


def deploy_slots(slots, folder, check=None):
    """Deploy the given troop-bar slots (e.g. new reward cards) at the recording's first deploy spot:
    tap the card, hold on the spot, again until the card turns grey. Returns cards emptied."""
    check = check or (lambda: None)
    box = bar_box()
    spot = deploy_spot(folder)
    if not box or not spot:
        log.log("Reward troops: need the 'troop_bar' snip and a recorded attack")
        return 0
    done = 0
    for i in slots:
        for _try in range(TRIES + 2):
            check()
            state = scan(box)[i]
            if state[2] != "ready":                 # verify the card right before tapping it
                break
            mouse.click_xy(*state[1])
            time.sleep(0.2)
            _hold(*spot, HOLD, check)
        if scan(box)[i][2] != "ready":
            done += 1
    return done


def _deploy(folder, check=None):
    """Deploy positive xN troop cards before the hero block and verify each batch.

    Siege, heroes, spells, and every card to the right of the heroes are deliberately untouched.
    Returns the number of troop units removed from the bar.
    """
    check = check or (lambda: None)
    box = bar_box()
    path = path_screen()
    spot = None if path else deploy_spot(folder)
    if not box or not (path or spot):
        log.log("Leftovers: need the 'troop_bar' snip and a deploy path or recorded attack")
        return 0
    cards = scan_troop_counts(box, fresh=True)
    total_before = sum(card["count"] for card in cards)
    if not cards:
        log.log("Leftovers: no numbered troop units remain before the heroes")
    else:
        log.log(f"Leftovers: {total_before} troop unit(s) remain before the heroes across {len(cards)} card(s)")

    for original in cards:
        rel_x = original["rel_x"]
        expected = original["count"]
        for attempt in range(TRIES):
            check()
            current = _same_card(scan_troop_counts(box, fresh=True), rel_x, expected=expected)
            if not current:
                break
            remaining = current["count"]
            log.log(f"Leftovers: card {rel_x:.3f} has {remaining} remaining"
                    + (f" (retry {attempt + 1}/{TRIES})" if attempt else ""))
            mouse.click_xy(*current["centre"])
            time.sleep(0.12)
            if path and config.get("leftovers_points_mode"):
                route = _random_saved_spots(path, remaining)
            elif path:
                route = _sample_path(path, remaining)
                random.SystemRandom().shuffle(route)
            else:
                route = _spread_near_spot(spot, remaining, config.get("game_region"))
                random.SystemRandom().shuffle(route)
            log.log(f"Leftovers: deploying {remaining} in random batches of up to {DEPLOY_BATCH}")
            _reliable_taps(route, check)
            time.sleep(0.35)

    remaining_cards = scan_troop_counts(box, fresh=True)
    total_after = sum(card["count"] for card in remaining_cards)
    deployed = max(0, total_before - total_after)
    if total_after:
        log.log(f"Leftovers: deployed {deployed}; {total_after} troop unit(s) still remain before the heroes")
    else:
        log.log(f"Leftovers: deployed {deployed}; numbered troop count before the heroes is now 0")
    return deployed


def deploy(folder, check=None):
    """Serialize leftover deployment and expose its lifetime to the battle auto-ender."""
    with _deploy_lock:
        _deploying.set()
        try:
            return _deploy(folder, check)
        finally:
            # Let the final input/render frame settle before auto-end is allowed
            # to click Surrender / End Battle.
            time.sleep(0.6)
            _deploying.clear()
