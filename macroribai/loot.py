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
V_MIN, S_MAX = 185, 70   # digit colour: bright, almost no saturation (tested on busy bases)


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


def _number_from_mask(mask):
    """Fast digit templates first (~1 ms); OCR only when they aren't sure."""
    mask = digits.trim_junk(mask)      # never let edge junk become an extra digit (also for OCR)
    value, confident = digits.read(mask)
    if confident:
        return value
    return _read_number(_prep(mask))


def _pick_raw_number(res, height):
    """Extract the dominant single-line number from raw EasyOCR detections, ignoring headers and far badges."""
    lines = []
    for box, text, conf in res or ():
        ys = [p[1] for p in box]
        xs = [p[0] for p in box]
        digits_only = re.sub(r"\D", "", text or "")
        if not digits_only:
            continue
        lines.append(((min(ys) + max(ys)) / 2, max(ys) - min(ys), min(xs), max(xs), digits_only, float(conf)))
    if not lines:
        return None
    best_cy = max(lines, key=lambda item: (item[1] * (0.5 + item[5]), item[0]))[0]
    kept = sorted([item for item in lines if abs(item[0] - best_cy) <= 0.28 * height], key=lambda item: item[2])
    joined = [kept[0][4]]
    for prev, cur in zip(kept, kept[1:]):
        if cur[2] - prev[3] > max(prev[1], cur[1]) * 0.9:
            break
        joined.append(cur[4])
    value = "".join(joined)
    return int(value) if value else None


def _read_number_raw(crop):
    """OCR a number directly when the colour/shape filter found no usable digits."""
    if crop is None or crop.size == 0:
        return None
    big = cv2.resize(crop, None, fx=2, fy=2, interpolation=cv2.INTER_CUBIC)
    res = vision.reader().readtext(big, detail=1, paragraph=False, allowlist="0123456789 ",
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


def read_number_area(bgr):
    """A single number in its own snip area (e.g. your home Gold) -> int or None."""
    mask, pos = _digit_mask(bgr)
    if not pos:
        return _read_number_raw(bgr)
    value = _number_from_mask(mask)
    # A nearly vertical highlight at the left edge of a partly empty storage bar
    # can look exactly like a leading 1 (102 345 -> 1 102 345).  Cross-check only
    # this suspicious seven-plus-digit shape against OCR of the unmasked pixels.
    # Requiring the OCR value to be the exact suffix makes this correction narrow:
    # genuine values such as 1 102 345 remain untouched when both readers agree.
    text = str(value) if value is not None else ""
    if len(text) >= 7 and text.startswith("1"):
        raw = _read_number_raw(bgr)
        raw_text = str(raw) if raw is not None else ""
        extra = len(text) - len(raw_text)
        if 1 <= extra <= 2 and text.endswith(raw_text):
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


def read_loot(bgr, layout=None):
    """bgr: numpy image of the loot area. Returns {"gold": int|None, "elixir": ..., "dark": ...}.

    If `layout` (a dict) is given it is filled with {name: (center_y, digit_height)} in
    area pixels, so the HUD can line up with each number at the same size.
    """
    out = {}
    rh = bgr.shape[0] / 3
    for i, (name, crop) in enumerate(zip(ROWS, _row_crops(bgr))):
        mask, pos = _digit_mask(crop)
        val = _number_from_mask(mask) if pos else None
        out[name] = val if val is not None else _read_number_raw(crop)
        if layout is not None and pos:
            layout[name] = (i * rh + pos[0], pos[1])
    return out


def detect_loot_multiplier(badge_bgr=None, header_bgr=None):
    """Return active enemy loot multiplier (e.g. 2 during Battle Bake 'Loot Available 2x:'), else 1."""
    if header_bgr is not None and header_bgr.size > 0:
        header_text = vision.read_text(header_bgr) or ""
        m = re.search(r"loot\s*available\s*([2-9])\s*[x×*]?", header_text, re.I)
        if m:
            return int(m.group(1))
    if badge_bgr is not None and badge_bgr.size > 0:
        big = cv2.resize(badge_bgr, None, fx=2, fy=2, interpolation=cv2.INTER_CUBIC)
        hits = []
        for _box, text, conf in vision.reader().readtext(
                big, detail=1, paragraph=False, allowlist="0123456789xX"):
            if float(conf) < 0.35:
                continue
            m = re.fullmatch(r"([2-9])\s*[xX]", (text or "").strip())
            if m:
                hits.append(int(m.group(1)))
        if len(hits) >= 2:
            return max(set(hits), key=hits.count)
    return 1
