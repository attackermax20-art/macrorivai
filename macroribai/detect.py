"""Is a snip visible on screen right now? (template matching near where it was snipped)"""
import os

import cv2
import numpy as np
from . import config, device, snips

MATCH_THRESHOLD = 0.80   # 1.0 = identical
SEARCH_MARGIN = 0.5      # look this much (x snip size) around the saved spot


def _load(path):
    img = cv2.imread(path, cv2.IMREAD_COLOR)
    if img is None:
        raise FileNotFoundError(path)
    return img


def _solid_mask(tpl):
    """Pixels that belong to the button itself: white text/icons, strong colours, dark outlines.
    Semi-transparent background (which changes with the base behind it) is left out."""
    hsv = cv2.cvtColor(tpl, cv2.COLOR_BGR2HSV)
    h, s, v = cv2.split(hsv)
    m = ((v > 200) & (s < 70)) | ((s > 140) & (v > 120)) | (v < 60)
    return (m * 255).astype(np.uint8)


def _solid_score(shot, tpl):
    mask = _solid_mask(tpl)
    if mask.mean() < 255 * 0.15:          # too little solid detail to judge by
        return 0.0
    res = np.nan_to_num(cv2.matchTemplate(shot, tpl, cv2.TM_CCOEFF_NORMED, mask=mask), nan=0.0, posinf=0.0)
    return float(res.max())


def scan_all(threshold=MATCH_THRESHOLD):
    """Check every saved snip. Returns [(name, found, score)], best score first."""
    out = []
    with device.look():                   # background mode: all snips are checked on one and the same frame
        for name in snips.load_all():
            try:
                found, score = find_snip(name, threshold)
            except (OSError, ValueError):
                found, score = False, 0.0
            out.append((name, found, score))
    return sorted(out, key=lambda r: -r[2])


def find_snip(name, threshold=MATCH_THRESHOLD):
    """Return (found, best_score). Any of the snip's images counts as a match."""
    region = config.get("game_region")
    info = snips.load_all().get(name)
    if not region or not info:
        raise ValueError(f"missing: {'Area Screen' if not region else f'snip {name}'}")
    gx, gy, gw, gh = region
    best = 0.0
    for im in info["images"]:
        tpl = _load(f"{snips.SNIP_DIR}\\{im['file']}")
        scale = gw / im["base"][0]            # window may be bigger/smaller than when snipped
        if abs(scale - 1) > 0.01:
            tpl = cv2.resize(tpl, None, fx=scale, fy=scale, interpolation=cv2.INTER_AREA)
        th, tw = tpl.shape[:2]
        x, y, w, h = snips.to_screen(im["rel"], region)
        mx, my = int(w * SEARCH_MARGIN), int(h * SEARCH_MARGIN)
        box = (max(gx, x - mx), max(gy, y - my), min(gx + gw, x + w + mx), min(gy + gh, y + h + my))
        shot = cv2.cvtColor(np.array(device.grab(box)), cv2.COLOR_RGB2BGR)
        if shot.shape[0] < th or shot.shape[1] < tw:
            continue
        score = float(cv2.minMaxLoc(cv2.matchTemplate(shot, tpl, cv2.TM_CCOEFF_NORMED))[1])
        if score < threshold:             # second try: ignore see-through background (e.g. transparent buttons)
            score = max(score, _solid_score(shot, tpl))
        best = max(best, score)
        if best >= threshold:
            break
    return best >= threshold, best


def locate_snip_all(name, threshold=0.7):
    """Every place along the snip's band where one of its images matches (best first, neighbours merged):
    [(score, (x, y))] in screen pixels. For rows of similar buttons (e.g. the Gold and Elixir Upgrade buttons)."""
    region = config.get("game_region")
    info = snips.load_all().get(name)
    if not region or not info:
        return []
    gx, gy, gw, gh = region
    hits = []
    for im in info["images"]:
        tpl = _load(os.path.join(snips.SNIP_DIR, im["file"]))
        scale = gw / im["base"][0]
        if abs(scale - 1) > 0.01:
            tpl = cv2.resize(tpl, None, fx=scale, fy=scale, interpolation=cv2.INTER_AREA)
        th, tw = tpl.shape[:2]
        x, y, w, h = snips.to_screen(im["rel"], region)
        box = (gx, max(gy, y - int(h * 0.5)), gx + gw, min(gy + gh, y + h + int(h * 0.5)))
        shot = cv2.cvtColor(np.array(device.grab(box)), cv2.COLOR_RGB2BGR)
        if shot.shape[0] < th or shot.shape[1] < tw:
            continue
        res = cv2.matchTemplate(shot, tpl, cv2.TM_CCOEFF_NORMED)
        for _ in range(6):                                   # the best few places, each only once
            _, score, _, loc = cv2.minMaxLoc(res)
            if score < threshold:
                break
            hits.append((float(score), (box[0] + loc[0] + tw // 2, box[1] + loc[1] + th // 2)))
            x0, y0 = max(0, loc[0] - tw // 2), max(0, loc[1] - th // 2)
            res[y0:loc[1] + th // 2 + 1, x0:loc[0] + tw // 2 + 1] = -1
    merged = []
    for score, (cx, cy) in sorted(hits, reverse=True):
        if all(abs(cx - mx) > 40 or abs(cy - my) > 40 for _, (mx, my) in merged):
            merged.append((score, (cx, cy)))
    return merged


def locate_snip(name, threshold=0.75):
    """Where is a button that may sit at a different spot (e.g. a row of buttons that shifts)? Looks for any image of
    the snip along the band the snip was cut from, across the whole game width. Returns (score, (x, y)) of the
    best match centre in screen pixels, or None."""
    region = config.get("game_region")
    info = snips.load_all().get(name)
    if not region or not info:
        return None
    gx, gy, gw, gh = region
    best = None
    for im in info["images"]:
        tpl = _load(os.path.join(snips.SNIP_DIR, im["file"]))
        scale = gw / im["base"][0]
        if abs(scale - 1) > 0.01:
            tpl = cv2.resize(tpl, None, fx=scale, fy=scale, interpolation=cv2.INTER_AREA)
        th, tw = tpl.shape[:2]
        x, y, w, h = snips.to_screen(im["rel"], region)
        box = (gx, max(gy, y - int(h * 0.5)), gx + gw, min(gy + gh, y + h + int(h * 0.5)))
        shot = cv2.cvtColor(np.array(device.grab(box)), cv2.COLOR_RGB2BGR)
        if shot.shape[0] < th or shot.shape[1] < tw:
            continue
        _, score, _, loc = cv2.minMaxLoc(cv2.matchTemplate(shot, tpl, cv2.TM_CCOEFF_NORMED))
        if score >= threshold and (best is None or score > best[0]):
            best = (float(score), (box[0] + loc[0] + tw // 2, box[1] + loc[1] + th // 2))
    return best
