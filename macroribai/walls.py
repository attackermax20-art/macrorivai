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

from . import config, log, mouse, points, snips, vision

LIST_SNIP = "recommended_upgrades"     # snip = the list area
OPEN_POINT = "recommended_upgrades"    # click point = the builder icon that opens the list
MAX_SCROLLS = 10
WALL_RE = re.compile(r"^\s*w\s*[a@4]\s*[l1i|]\s*[l1i|]", re.I)   # "Wall", tolerant of OCR slips


class WallError(Exception):
    pass


def list_box():
    region = config.get("game_region")
    info = snips.load_all().get(LIST_SNIP)
    if not region or not info:
        raise WallError(f"missing: {'Area Screen' if not region else f'snip {LIST_SNIP}'}")
    return snips.to_screen(info["images"][0]["rel"], region)


def read_rows(box):
    """OCR the list -> [(text, (x, y, w, h) screen box)] top to bottom."""
    x, y, w, h = box
    img = cv2.cvtColor(np.array(ImageGrab.grab((x, y, x + w, y + h))), cv2.COLOR_RGB2BGR)
    rows = []
    for quad, text, _conf in vision.reader().readtext(img, detail=1, paragraph=False):
        xs, ys = [p[0] for p in quad], [p[1] for p in quad]
        rows.append((text.strip(), (x + int(min(xs)), y + int(min(ys)),
                                    int(max(xs) - min(xs)), int(max(ys) - min(ys)))))
    return sorted(rows, key=lambda r: r[1][1])


def scroll_down(box):
    """Drag the list up by about half its height (slow, with a pause, so it doesn't fling)."""
    x, y, w, h = box
    cx = x + w * 0.25                 # left side: on the names, away from buttons
    mouse.drag(cx, y + h * 0.80, cx, y + h * 0.30, duration=0.6, hold_end=0.3)


def find_walls(stop=None):
    """Open the list and search it. Returns [(text, screen box)] of the Wall rows (may be [])."""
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
        rows = read_rows(box)
        if not rows:
            log.log("Recommended Upgrades list not found")
            return []
        walls = [r for r in rows if WALL_RE.match(r[0])]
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
