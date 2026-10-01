"""Wall search in the builder's Recommended Upgrades list.

Opens the list (click point 'recommended_upgrades'), reads it with OCR and looks for rows
whose name starts with "Wall". If none are visible it scrolls down and reads again, until
walls are found or the list stops moving (end of list).
"""
import re
import time

import cv2
import numpy as np
from PIL import ImageGrab

from . import config, digits, log, loot, mouse, points, snips, vision

LIST_SNIP = "recommended_upgrades"     # snip = the list area
OPEN_POINT = "recommended_upgrades"    # click point = the builder icon that opens the list
MAX_SCROLLS = 10
WALL_RE = re.compile(r"^\s*w\s*[a@4]\s*[l1i|]\s*[l1i|]", re.I)   # "Wall", tolerant of OCR slips


# letters OCR confuses with digits; after "Wall x" only digits can appear
_LOOKALIKE = str.maketrans({"l": "1", "i": "1", "I": "1", "|": "1", "!": "1", "j": "1", "o": "0", "O": "0",
                            "D": "0", "Q": "0", "g": "9", "q": "9", "a": "4", "A": "4", "s": "5", "S": "5",
                            "z": "2", "Z": "2", "b": "6", "G": "6", "B": "8", "t": "7", "T": "7"})


def wall_label(text):
    """'Wall xai' -> 'Wall x41', 'Wall x14g' -> 'Wall x149'. No 'x' means a single wall: 'Wall x1'."""
    m = re.search(r"[xX×]\s*([0-9A-Za-z|!]+)\s*$", text)
    if not m:
        return "Wall x1"
    digits = re.sub(r"\D", "", m.group(1).translate(_LOOKALIKE))
    return f"Wall x{digits}" if digits else "Wall x1"


def name_rows(rows, width):
    """Keep only list entries: text starting in the left name column, at the list's text size.
    Drops game text showing through behind the list (e.g. 'Wall Level 13' above a selected wall)."""
    left = [r for r in rows if r[1][0] < width * 0.20]
    if not left:
        return []
    hs = sorted(r[1][3] for r in left)
    typical = hs[len(hs) // 2]
    return [r for r in left if r[1][3] >= typical * 0.7]


class WallError(Exception):
    pass


def list_box():
    region = config.get("game_region")
    info = snips.load_all().get(LIST_SNIP)
    if not region or not info:
        raise WallError(f"missing: {'Area Screen' if not region else f'snip {LIST_SNIP}'}")
    return snips.to_screen(info["images"][0]["rel"], region)


def grab_list(box):
    x, y, w, h = box
    return cv2.cvtColor(np.array(ImageGrab.grab((x, y, x + w, y + h))), cv2.COLOR_RGB2BGR)


def read_rows(img):
    """OCR the list image -> [(text, (x, y, w, h) box inside the image)] top to bottom."""
    rows = []
    for quad, text, _conf in vision.reader().readtext(img, detail=1, paragraph=False):
        xs, ys = [p[0] for p in quad], [p[1] for p in quad]
        rows.append((text.strip(), (int(min(xs)), int(min(ys)), int(max(xs) - min(xs)), int(max(ys) - min(ys)))))
    return sorted(rows, key=lambda r: r[1][1])


def _price_band(img, name_box):
    """Right part of the list on the same line as the name: currency icon + price."""
    _, ny, _, nh = name_box
    cy, half = ny + nh / 2, nh * 0.95
    y0, y1 = max(0, int(cy - half)), min(img.shape[0], int(cy + half))
    return img[y0:y1, int(img.shape[1] * 0.55):]


def _ocr_price(band):
    big = cv2.resize(band, None, fx=2, fy=2, interpolation=cv2.INTER_CUBIC)
    res = vision.reader().readtext(big, detail=1, paragraph=False, allowlist="0123456789 ")
    best = None
    for _quad, text, _conf in res:
        d = re.sub(r"\D", "", text)
        if len(d) >= 4 and (best is None or len(d) > len(best)):
            best = d
    return int(best) if best else None


def read_price(img, name_box):
    """(price or None, "gold" | "elixir" | "dark" | None) for the row whose name is at name_box."""
    band = _price_band(img, name_box)
    if band.size == 0:
        return None, None
    mask, pos = loot._digit_mask(band, red=True)
    price = None
    if pos:
        value, confident = digits.read(mask)
        if confident and value >= 1000:      # list prices are never below 1 000
            price = value
    if price is None:                         # busy background or unsure: OCR the band, digits only
        price = _ocr_price(band)
    # currency = colour of the icon left of the digits
    cols = np.where(mask.max(axis=0) > 0)[0]
    left = cols.min() if len(cols) and price is not None else int(band.shape[1] * 0.35)
    icon = band[:, :max(1, left)]
    hsv = cv2.cvtColor(icon, cv2.COLOR_BGR2HSV).reshape(-1, 3)
    vivid = hsv[(hsv[:, 1] > 120) & (hsv[:, 2] > 120)]
    currency = None
    if len(vivid) > 20:
        hue = np.median(vivid[:, 0])
        currency = "gold" if 15 <= hue <= 40 else "elixir" if 125 <= hue <= 175 else None
    elif ((hsv[:, 2] < 70) & (hsv[:, 1] < 120)).sum() > 40:
        currency = "dark"
    return price, currency


def scroll_down(box):
    """Drag the list up by about half its height (slow, with a pause, so it doesn't fling)."""
    x, y, w, h = box
    cx = x + w * 0.25                 # left side: on the names, away from buttons
    mouse.drag(cx, y + h * 0.80, cx, y + h * 0.30, duration=0.6, hold_end=0.3)


def find_walls(stop=None):
    """Open the list and search it. Returns the Wall rows (may be []):
    [{"label": "Wall x41", "count": 41, "price": 5000000, "currency": "elixir", "box": (x, y, w, h) screen}]
    """
    point = points.for_snip(LIST_SNIP) or (OPEN_POINT if OPEN_POINT in (config.get("points") or {}) else None)
    if not point:
        raise WallError(f"missing: click point '{OPEN_POINT}' (the builder icon)")
    box = list_box()
    log.log("Opening Recommended Upgrades")
    mouse.click_point(point)
    time.sleep(1.2)
    last = None
    for n in range(MAX_SCROLLS + 1):
        if stop is not None and stop.is_set():
            return []
        log.log("Searching for walls..." if n == 0 else f"Searching for walls (scroll {n})...")
        img = grab_list(box)
        rows = read_rows(img)
        if not rows:
            log.log("Recommended Upgrades list not found")
            return []
        walls = []
        for t, b in name_rows(rows, img.shape[1]):
            if not WALL_RE.match(t) or re.search(r"level", t, re.I):
                continue
            label = wall_label(t)
            price, currency = read_price(img, b)
            walls.append({"label": label, "count": int(label[6:]) if label[6:].isdigit() else None,
                          "price": price, "currency": currency,
                          "box": (box[0] + b[0], box[1] + b[1], b[2], b[3])})
        if walls:
            return walls
        texts = [t for t, _ in rows]
        if texts == last:                     # list didn't move: we're at the end
            log.log("End of list - no walls")
            return []
        last = texts
        scroll_down(box)
        time.sleep(0.6)
    log.log("No walls after scrolling")
    return []
