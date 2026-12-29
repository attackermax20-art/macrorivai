"""Fast digit reader for Clash of Clans numbers: each glyph is matched against saved 0-9
templates cut from real game screenshots (same font every time), so it is both quicker
and more reliable than general OCR. Callers fall back to OCR when this isn't confident.
"""
import glob
import os

import cv2
import numpy as np

TEMPLATE_DIR = os.path.join(os.path.dirname(__file__), "assets", "digits")
GLYPH_SIZE = (16, 24)        # w, h every glyph is normalised to
MIN_SCORE = 0.80             # per-glyph similarity needed to trust a digit (1.0 = identical)

_templates = None            # [(digit, normalised glyph)]


def glyphs(mask):
    """Digit blobs of a 0/255 mask, left to right: [(x, w, crop)]."""
    n, lab, st, _ = cv2.connectedComponentsWithStats(mask)
    out = []
    for i in range(1, n):
        x, y, w, h, _ = st[i]
        out.append((x, w, (lab[y:y + h, x:x + w] == i).astype(np.uint8) * 255))
    return sorted(out, key=lambda g: g[0])


def normalise(crop):
    g = cv2.resize(crop, GLYPH_SIZE, interpolation=cv2.INTER_AREA).astype(np.float32)
    g -= g.mean()
    norm = np.linalg.norm(g)
    return g / norm if norm else g


def templates():
    global _templates
    if _templates is None:
        from .detect import imread_unicode
        _templates = []
        for path in glob.glob(os.path.join(TEMPLATE_DIR, "*.png")):
            d = os.path.basename(path)[0]
            img = imread_unicode(path, cv2.IMREAD_GRAYSCALE)
            if d.isdigit() and img is not None:
                _templates.append((d, normalise(img)))
    return _templates


def classify(crop):
    """(digit, score) of the best matching template."""
    g = normalise(crop)
    best = ("?", -1.0)
    for d, t in templates():
        s = float((g * t).sum())   # correlation of two unit vectors
        if s > best[1]:
            best = (d, s)
    return best


def groups_ok(gl, digit_count):
    """CoC writes numbers in groups of 3 from the right (e.g. 2 057 845). Check the gaps agree."""
    if digit_count <= 3:
        return True
    gaps = [gl[i + 1][0] - (gl[i][0] + gl[i][1]) for i in range(len(gl) - 1)]
    small = sorted(gaps)[len(gaps) // 2]          # typical gap inside a group
    breaks = [i for i, g in enumerate(gaps) if g > small * 1.8 + 2]
    expected = [i for i in range(len(gl) - 1) if (len(gl) - 1 - i) % 3 == 0]
    return breaks == expected


JUNK_SCORE = 0.5           # a glyph this unlike every digit is not a digit


def trim_junk(mask):
    """Erase blobs at the start/end of the number that don't look like any digit
    (e.g. the shine at the edge of a loot bar). Returns a cleaned copy of the mask."""
    gl = glyphs(mask)
    if not templates() or len(gl) < 2:
        return mask
    scores = [classify(c)[1] for _, _, c in gl]
    out = mask.copy()
    lo, hi = 0, len(gl) - 1
    while lo < hi and scores[lo] < JUNK_SCORE:
        x, w, _ = gl[lo]
        out[:, x:x + w] = 0
        lo += 1
    while hi > lo and scores[hi] < JUNK_SCORE:
        x, w, _ = gl[hi]
        out[:, x:x + w] = 0
        hi -= 1
    # anywhere in the number: hair-thin slivers (e.g. where a loot bar's fill colour ends)
    # or blobs that look like no digit at all ('1' is thin too, but matches its template well)
    widths = sorted(w for _, w, _ in gl[lo:hi + 1])
    typical = widths[len(widths) // 2] if widths else 0
    for i in range(lo, hi + 1):
        x, w, _ = gl[i]
        if (typical and w < typical * 0.3) or scores[i] < 0.3:
            out[:, x:x + w] = 0
    return _fit_groups(out)


def _fit_groups(mask):
    """An extra digit-like blob at an end (e.g. a flag of a passing balloon next to the loot) breaks the groups
    of 3: 274 516 + '1' reads as 2,745,161. If dropping one or two end glyphs makes the groups right, drop them."""
    gl = glyphs(mask)
    if len(gl) < 4 or groups_ok(gl, len(gl)):
        return mask
    for first, last in ((0, 1), (1, 0), (0, 2), (2, 0), (1, 1)):
        sub = gl[first:len(gl) - last]
        if len(sub) < 4 or not groups_ok(sub, len(sub)):
            continue
        if min(classify(c)[1] for _, _, c in sub) < MIN_SCORE:
            continue
        dropped = gl[:first] + (gl[len(gl) - last:] if last else [])
        # Never strip 2 clean digit blobs (e.g. truncated '00' in '2 400 00',
        # which would falsely collapse 2,400,000 into a 'confident' 2,400).
        if (first >= 2 or last >= 2) and all(classify(c)[1] >= MIN_SCORE for _, _, c in dropped):
            continue
        out = mask.copy()
        for x, w, _ in dropped:
            out[:, x:x + w] = 0
        return out
    return mask


def read(mask, min_score=MIN_SCORE, grouped=True):
    """Number in a digit mask -> (value or None, confident: bool).

    ``grouped=False`` is for compact numbers without thousands gaps, such as
    the wall-confirmation total (``1200000`` rather than ``1 200 000``).
    """
    if not templates():
        return None, False
    gl = glyphs(mask)
    if not gl:
        return None, False
    found = [classify(c) for _, _, c in gl]
    digits = "".join(d for d, _ in found)
    worst = min(s for _, s in found)
    confident = worst >= min_score and (not grouped or groups_ok(gl, len(gl)))
    return int(digits), confident
