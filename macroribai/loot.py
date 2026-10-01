"""Read enemy loot (Gold / Elixir / Dark Elixir) from the 'Attack_Loot' snip area.

The area holds 3 stacked rows: icon on the left, number on the right. Each row is
cropped, the bright number text is isolated, then OCR reads digits only.
"""
import re

import cv2
import numpy as np

from . import vision

ROWS = ("gold", "elixir", "dark")
NUMBER_X = 0.22   # numbers start right of the icons (fraction of the area width)


def _row_crops(bgr):
    h, w = bgr.shape[:2]
    rh = h / 3
    x0 = int(w * NUMBER_X)
    return [bgr[int(i * rh):int((i + 1) * rh), x0:] for i in range(3)]


def _prep(crop, gap=8):
    """Keep only the bright (white/cream) digits -> black text on white, upscaled.

    Small blobs (sparkles, leaves) are dropped, and a gap is put between glyphs so
    narrow digits like '111' are not read as one.
    """
    big = cv2.resize(crop, None, fx=3, fy=3, interpolation=cv2.INTER_CUBIC)
    hsv = cv2.cvtColor(big, cv2.COLOR_BGR2HSV)
    m = cv2.inRange(hsv, (0, 0, 175), (180, 90, 255))   # bright, low saturation
    n, lab, st, _ = cv2.connectedComponentsWithStats(m)
    if n > 1:
        hmax = st[1:, cv2.CC_STAT_HEIGHT].max()
        keep = np.zeros_like(m)
        for i in range(1, n):
            if st[i, cv2.CC_STAT_HEIGHT] >= 0.6 * hmax:   # digit-height blobs only
                keep[lab == i] = 255
        m = keep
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


def read_loot(bgr):
    """bgr: numpy image of the loot area. Returns {"gold": int|None, "elixir": ..., "dark": ...}."""
    return {name: _read_number(_prep(crop)) for name, crop in zip(ROWS, _row_crops(bgr))}
