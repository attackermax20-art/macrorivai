"""Read enemy loot (Gold / Elixir / Dark Elixir) from the 'Attack_Loot' snip area.

The area holds 3 stacked rows: icon on the left, number on the right. Each row is
cropped and only digit-shaped, near-white blobs on one baseline are kept (busy
backgrounds such as troops are dropped), then OCR reads digits only.
"""
import re

import cv2
import numpy as np

from . import digits, vision

ROWS = ("gold", "elixir", "dark")
NUMBER_X = 0.22          # numbers start right of the icons (fraction of the area width)
V_MIN, S_MAX = 185, 85   # digit colour: bright cream/white, low saturation (gold digits reach S~69)


def _row_crops(bgr):
    h, w = bgr.shape[:2]
    rh = h / 3
    x0 = int(w * NUMBER_X)
    return [bgr[int(i * rh):int((i + 1) * rh), x0:] for i in range(3)]


def _digit_mask(crop, red=False, min_h=0.25):
    """Mask of the digits only + (center_y, digit_height) in crop px, or None if none found.

    red=True also accepts red digits (prices you can't afford yet).
    """
    hsv = cv2.cvtColor(crop, cv2.COLOR_BGR2HSV)
    m = cv2.inRange(hsv, (0, 0, V_MIN), (180, S_MAX, 255))
    if red:
        # red or salmon digits (can't afford): any reddish hue that is bright enough
        m |= cv2.inRange(hsv, (0, 60, 150), (12, 255, 255)) | cv2.inRange(hsv, (165, 60, 150), (180, 255, 255))
    H = crop.shape[0]
    n, lab, st, _ = cv2.connectedComponentsWithStats(m)
    cand = []
    for i in range(1, n):
        x, y, w, h, area = st[i]
        if min_h * H <= h <= 0.80 * H and w <= 1.2 * h and area >= 0.15 * w * h:   # digit-shaped
            cand.append((i, y + h / 2, h))
    keep = np.zeros_like(m)
    if not cand:
        return keep, None
    mid = float(np.median([c[1] for c in cand]))
    hmed = float(np.median([c[2] for c in cand]))
    for i, cy, h in cand:
        if abs(cy - mid) <= 0.2 * H and 0.7 * hmed <= h <= 1.3 * hmed:              # same baseline/size
            keep[lab == i] = 255
    return keep, (mid, hmed)


def _prep(mask, gap=8):
    """Upscale, put a gap between glyphs (so '111' stays 3 digits), black-on-white for OCR."""
    m = cv2.resize(mask, None, fx=3, fy=3, interpolation=cv2.INTER_NEAREST)
    cols = np.where(m.max(axis=0) > 0)[0]
    if len(cols):
        runs, start = [], cols[0]
        for a, b in zip(cols, cols[1:]):
            if b != a + 1:
                runs.append((start, a))
                start = b
        runs.append((start, cols[-1]))
        blank = np.zeros((m.shape[0], gap), np.uint8)
        parts = [blank]
        for s, e in runs:
            parts += [m[:, s:e + 1], blank]
        m = np.hstack(parts)
    return cv2.copyMakeBorder(255 - m, 12, 12, 12, 12, cv2.BORDER_CONSTANT, value=255)


def _read_number(img):
    res = vision.reader().readtext(img, detail=1, paragraph=False, allowlist="0123456789 ",
                                   text_threshold=0.5, low_text=0.3)
    res.sort(key=lambda r: min(p[0] for p in r[0]))
    digits = re.sub(r"\D", "", "".join(r[1] for r in res))
    return int(digits) if digits else None


def _number_from_mask_with_source(mask):
    """Fast digit templates first (~1 ms); return (value, used_ocr)."""
    mask = digits.trim_junk(mask)      # never let edge junk become an extra digit (also for OCR)
    value, confident = digits.read(mask)
    if confident:
        return value, False
    return _read_number(_prep(mask)), True


def _number_from_mask(mask):
    """Fast digit templates first (~1 ms); OCR only when they aren't sure."""
    value, _used_ocr = _number_from_mask_with_source(mask)
    return value


def _pick_raw_number(res, height):
    """Extract the dominant single-line number from raw EasyOCR detections, ignoring headers and boost badges."""
    lines = []
    for box, text, conf in res or ():
        raw_txt = (text or "").strip()
        # Strip trailing multiplier badges like "2x", "3x", "4X" if EasyOCR attached them,
        # and skip standalone badge boxes ("2x") so 'x' never turns into an extra digit.
        if re.fullmatch(r"\d*\s*[xX]+", raw_txt):
            continue
        cleaned = re.sub(r"(?:\s+|^)[2-9]\s*[xX]+\s*$", "", raw_txt)
        ys = [p[1] for p in box]
        xs = [p[0] for p in box]
        digits_only = re.sub(r"\D", "", cleaned)
        if not digits_only:
            continue
        lines.append(((min(ys) + max(ys)) / 2, max(ys) - min(ys), min(xs), max(xs), digits_only, float(conf)))
    if not lines:
        return None
    best_cy = max(lines, key=lambda item: (item[1] * (0.5 + item[5]), item[0]))[0]
    kept = sorted([item for item in lines if abs(item[0] - best_cy) <= 0.28 * height], key=lambda item: item[2])
    joined = [kept[0][4]]
    for prev, cur in zip(kept, kept[1:]):
        gap = cur[2] - prev[3]
        h_ref = max(prev[1], cur[1])
        # Keep 3-digit thousands groups (e.g. '000' after '2 400') even with
        # wider EasyOCR spacing, while still stopping before detached badges ('2x').
        if gap > h_ref * 1.15 or (gap > h_ref * 0.85 and len(cur[4]) != 3):
            break
        joined.append(cur[4])
    value = "".join(joined)
    return int(value) if value else None


def _read_number_raw(crop):
    """OCR a number directly when the colour/shape filter found no usable digits."""
    if crop is None or crop.size == 0:
        return None
    big = cv2.resize(crop, None, fx=2, fy=2, interpolation=cv2.INTER_CUBIC)
    res = vision.reader().readtext(big, detail=1, paragraph=False, allowlist="0123456789 xX",
                                   text_threshold=0.5, low_text=0.3)
    return _pick_raw_number(res, big.shape[0])


def has_top_header(bgr):
    """True when yellow header text (e.g. 'Loot Available 2x:') intrudes into the top of the Attack_Loot crop."""
    if bgr is None or bgr.size == 0:
        return False
    h, w = bgr.shape[:2]
    top = bgr[:max(1, int(h * 0.16)), int(w * NUMBER_X):]
    if top.size == 0:
        return False
    hsv = cv2.cvtColor(top, cv2.COLOR_BGR2HSV)
    white = float(((hsv[:, :, 1] < S_MAX) & (hsv[:, :, 2] > V_MIN)).mean())
    gold_txt = float(((hsv[:, :, 0] >= 12) & (hsv[:, :, 0] <= 38)
                      & (hsv[:, :, 1] >= 100) & (hsv[:, :, 2] >= 150)).mean())
    return white < 0.03 and gold_txt >= 0.05


def storage_bar_left_box(snip_box, resource, region=None):
    """Return screen (x0, y0, x1, y1) of the left inner tip of a Home storage bar.

    Clash of Clans fills Home resource bars right-to-left, so a round value like
    3,000,000 / 29,000,000 still shows an empty translucent grey left tip while a
    truly full storage shows solid Gold/Elixir/Dark fill all the way to the left.
    """
    if not snip_box or len(snip_box) != 4:
        return None
    x, y, w, h = (int(v) for v in snip_box)
    if w < 16 or h < 8:
        return None
    gx = int(region[0]) if region and len(region) == 4 else 0
    gx2 = (int(region[0]) + int(region[2])) if region and len(region) == 4 else (x + w)
    if resource == "dark":
        x0 = max(gx, x - int(w * 0.12))
        x1 = min(gx2, x + int(w * 0.10))
    else:
        x0 = max(gx, x - int(w * 0.28))
        x1 = max(x0 + 4, x - int(w * 0.04))
    if x1 <= x0 + 2:
        return None
    return (x0, y, x1, y + h)


def storage_bar_left_filled(crop, resource):
    """Return True when the left inner tip of a Home storage bar shows its full fill color."""
    if crop is None or not getattr(crop, "size", 0):
        return None
    ch, cw = crop.shape[:2]
    if ch < 6 or cw < 4:
        return None
    hsv = cv2.cvtColor(crop, cv2.COLOR_BGR2HSV)
    if resource == "gold":
        band = hsv[int(ch * 0.25):max(int(ch * 0.25) + 2, int(ch * 0.85)), :]
        H, S, V = band[..., 0], band[..., 1], band[..., 2]
        filled = (H >= 14) & (H <= 30) & (S >= 120) & (V >= 130)
    elif resource == "elixir":
        band = hsv[int(ch * 0.20):max(int(ch * 0.20) + 2, int(ch * 0.85)), :]
        H, S, V = band[..., 0], band[..., 1], band[..., 2]
        filled = (H >= 135) & (H <= 168) & (S >= 115) & (V >= 115)
    elif resource == "dark":
        band = hsv[int(ch * 0.50):max(int(ch * 0.50) + 2, int(ch * 0.90)), :]
        H, S, V = band[..., 0], band[..., 1], band[..., 2]
        filled = (H >= 125) & (H <= 168) & (S >= 110) & (V >= 18) & (V <= 180)
    else:
        return None
    return bool(float(filled.mean()) >= 0.35)


def read_number_area(bgr):
    """A single number in its own snip area (e.g. your home Gold) -> int or None."""
    mask, pos = _digit_mask(bgr)
    if not pos:
        return _read_number_raw(bgr)
    value, used_ocr = _number_from_mask_with_source(mask)
    # Highlights on a partly empty storage bar or white roofs behind it can mimic a
    # leading digit (e.g. 102 345 -> 1 102 345, or 6 034 865 -> 26 034 865). Cross-check
    # 8+ digit reads, OCR-fallback >= 1M reads, or leading-'1' 7+ digit reads against raw
    # color OCR and prefer the raw suffix when 1-2 phantom digits led.
    text = str(value) if value is not None else ""
    if len(text) >= 8 or (len(text) >= 7 and (used_ocr or text.startswith("1"))):
        raw = _read_number_raw(bgr)
        raw_text = str(raw) if raw is not None else ""
        extra = len(text) - len(raw_text)
        if raw_text and 1 <= extra <= 2 and text.endswith(raw_text):
            return raw
    return value


def read_percent(bgr):
    """Destruction % from the 'percent' snip area (e.g. '52%') -> 52, or None."""
    hsv = cv2.cvtColor(bgr, cv2.COLOR_BGR2HSV)
    m = cv2.inRange(hsv, (0, 0, V_MIN), (180, S_MAX, 255))
    img = cv2.copyMakeBorder(255 - cv2.resize(m, None, fx=3, fy=3, interpolation=cv2.INTER_NEAREST),
                             12, 12, 12, 12, cv2.BORDER_CONSTANT, value=255)
    res = vision.reader().readtext(img, detail=1, paragraph=False, allowlist="0123456789%",
                                   text_threshold=0.5, low_text=0.3)
    res.sort(key=lambda r: min(p[0] for p in r[0]))
    text = "".join(r[1] for r in res)
    digits = re.sub(r"\D", "", text.split("%")[0])   # everything before the % sign
    v = int(digits) if digits else None
    if v is not None and 0 <= v <= 100:
        return v
    # fallback: keep digit-shaped glyphs, drop the rightmost one (the % sign), read digits only
    mask, pos = _digit_mask(bgr)
    if not pos:
        return None
    n, lab, st, _ = cv2.connectedComponentsWithStats(mask)
    if n > 2:
        right = max(range(1, n), key=lambda i: st[i, cv2.CC_STAT_LEFT])
        mask[lab == right] = 0
    v = _read_number(_prep(mask))
    return v if v is not None and 0 <= v <= 100 else None


read_seq = 0
last_meta = {"ocr_rows": (), "all_confident": False}


def read_loot(bgr, layout=None, keys=None):
    """bgr: numpy image of the loot area. Returns {"gold": int|None, "elixir": ..., "dark": ...}
    for the requested `keys` (or all 3 rows when `keys` is None).

    If `layout` (a dict) is given it is filled with {name: (center_y, digit_height)} in
    area pixels, so the HUD can line up with each number at the same size.
    """
    global read_seq, last_meta
    active = tuple(k for k in ROWS if k in keys) if keys is not None else ROWS
    out = {}
    ocr_rows = []
    rh = bgr.shape[0] / 3
    for i, (name, crop) in enumerate(zip(ROWS, _row_crops(bgr))):
        if name not in active:
            continue
        mask, pos = _digit_mask(crop)
        if pos:
            val, used_ocr = _number_from_mask_with_source(mask)
            if val is None:
                val = _read_number_raw(crop)
                used_ocr = True
        else:
            val = _read_number_raw(crop)
            used_ocr = True
        if used_ocr:
            ocr_rows.append(name)
        out[name] = val
        if layout is not None and pos:
            layout[name] = (i * rh + pos[0], pos[1])
    read_seq += 1
    last_meta = {"ocr_rows": tuple(ocr_rows), "all_confident": not ocr_rows}
    return out
