"""Is a snip visible on screen right now? (template matching near where it was snipped)"""
import os
import threading

import cv2
import numpy as np
from . import config, device, snips

MATCH_THRESHOLD = 0.80   # 1.0 = identical
SEARCH_MARGIN = 0.5      # look this much (x snip size) around the saved spot
_template_cache = {}     # path -> (mtime_ns, BGR image)
_scaled_cache = {}       # (path, mtime_ns, target width, base width) -> BGR image
_cache_lock = threading.Lock()


def imread_unicode(path, flags=cv2.IMREAD_COLOR):
    """Read an image from any path (including non-ASCII paths) safely on Windows."""
    try:
        buf = np.fromfile(path, dtype=np.uint8)
    except OSError:
        return None
    if buf.size == 0:
        return None
    return cv2.imdecode(buf, flags)


def imwrite_unicode(path, img):
    """Write an image to any path (including non-ASCII paths) safely on Windows."""
    ext = os.path.splitext(path)[1] or ".png"
    ok, buf = cv2.imencode(ext, img)
    if not ok:
        return False
    try:
        buf.tofile(path)
        return True
    except OSError:
        return False


def _load(path):
    path = os.path.abspath(path)
    stamp = os.stat(path).st_mtime_ns
    with _cache_lock:
        saved = _template_cache.get(path)
        if saved and saved[0] == stamp:
            return saved[1]
    img = imread_unicode(path, cv2.IMREAD_COLOR)
    if img is None:
        raise FileNotFoundError(path)
    with _cache_lock:
        _template_cache[path] = (stamp, img)
        # A snip edited in Settings gets a new timestamp. Remove only its old
        # scaled variants; unrelated templates remain hot.
        for key in [key for key in _scaled_cache if key[0] == path and key[1] != stamp]:
            _scaled_cache.pop(key, None)
    return img


def _scaled(path, target_width, base_width):
    """Load and resize one snip once per live game width."""
    path = os.path.abspath(path)
    tpl = _load(path)
    stamp = os.stat(path).st_mtime_ns
    key = (path, stamp, int(target_width), int(base_width))
    with _cache_lock:
        saved = _scaled_cache.get(key)
        if saved is not None:
            return saved
    scale = target_width / base_width
    out = tpl if abs(scale - 1) <= 0.01 else cv2.resize(
        tpl, None, fx=scale, fy=scale,
        interpolation=cv2.INTER_AREA if scale < 1 else cv2.INTER_CUBIC)
    with _cache_lock:
        _scaled_cache[key] = out
    return out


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
        return 0.0, None
    res = np.nan_to_num(cv2.matchTemplate(shot, tpl, cv2.TM_CCOEFF_NORMED, mask=mask), nan=0.0, posinf=0.0)
    _min, score, _min_loc, loc = cv2.minMaxLoc(res)
    return float(score), loc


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


def find_first(names, threshold=MATCH_THRESHOLD):
    """Find the first visible snip in priority order using one screen frame.

    This is the fast path for state machines that ask several questions about
    the same screen.  In ADB mode a screencap is comparatively expensive, so
    pinning the frame prevents every snip from requesting another capture.
    Returns ``(name or None, best_score)``.
    """
    best = 0.0
    with device.look():
        for name in names:
            try:
                found, score = find_snip(name, threshold)
            except (OSError, ValueError):
                found, score = False, 0.0
            best = max(best, score)
            if found:
                return name, score
    return None, best


def find_snip(name, threshold=MATCH_THRESHOLD):
    found, score, _file, _box = find_snip_match(name, threshold)
    return found, score


def find_snip_match(name, threshold=MATCH_THRESHOLD):
    """Return (found, best_score, matched_file, screen_box) for the best matching saved image."""
    region = device.current_region()
    info = snips.load_all().get(name)
    if not region or not info:
        raise ValueError(f"missing: {'Area Screen' if not region else f'snip {name}'}")
    gx, gy, gw, gh = region
    best = 0.0
    best_file = None
    best_box = None
    for im in info["images"]:
        tpl = _scaled(os.path.join(snips.SNIP_DIR, im["file"]), gw, im["base"][0])
        th, tw = tpl.shape[:2]
        x, y, w, h = snips.to_screen(im["rel"], region)
        mx, my = int(w * SEARCH_MARGIN), int(h * SEARCH_MARGIN)
        box = (max(gx, x - mx), max(gy, y - my), min(gx + gw, x + w + mx), min(gy + gh, y + h + my))
        raw = device.grab(box)
        if raw is None:
            continue
        shot = cv2.cvtColor(np.array(raw), cv2.COLOR_RGB2BGR)
        if shot.shape[0] < th or shot.shape[1] < tw:
            continue
        _min, score, _min_loc, loc = cv2.minMaxLoc(cv2.matchTemplate(shot, tpl, cv2.TM_CCOEFF_NORMED))
        score = float(score)
        if score < threshold:             # second try: ignore see-through background (e.g. transparent buttons)
            solid_score, solid_loc = _solid_score(shot, tpl)
            if solid_score > score:
                score, loc = solid_score, solid_loc
        if score > best:
            best, best_file = score, im["file"]
            best_box = (box[0] + loc[0], box[1] + loc[1], tw, th)
        if best >= threshold:
            break
    return best >= threshold, best, best_file, best_box


def locate_snip_all(name, threshold=0.7):
    """Every place along the snip's band where one of its images matches (best first, neighbours merged):
    [(score, (x, y))] in screen pixels. For rows of similar buttons (e.g. the Gold and Elixir Upgrade buttons)."""
    region = device.current_region()
    info = snips.load_all().get(name)
    if not region or not info:
        return []
    gx, gy, gw, gh = region
    hits = []
    for im in info["images"]:
        tpl = _scaled(os.path.join(snips.SNIP_DIR, im["file"]), gw, im["base"][0])
        th, tw = tpl.shape[:2]
        x, y, w, h = snips.to_screen(im["rel"], region)
        box = (gx, max(gy, y - int(h * 0.5)), gx + gw, min(gy + gh, y + h + int(h * 0.5)))
        raw = device.grab(box)
        if raw is None:
            continue
        shot = cv2.cvtColor(np.array(raw), cv2.COLOR_RGB2BGR)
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
    region = device.current_region()
    info = snips.load_all().get(name)
    if not region or not info:
        return None
    gx, gy, gw, gh = region
    best = None
    for im in info["images"]:
        tpl = _scaled(os.path.join(snips.SNIP_DIR, im["file"]), gw, im["base"][0])
        th, tw = tpl.shape[:2]
        x, y, w, h = snips.to_screen(im["rel"], region)
        box = (gx, max(gy, y - int(h * 0.5)), gx + gw, min(gy + gh, y + h + int(h * 0.5)))
        raw = device.grab(box)
        if raw is None:
            continue
        shot = cv2.cvtColor(np.array(raw), cv2.COLOR_RGB2BGR)
        if shot.shape[0] < th or shot.shape[1] < tw:
            continue
        _, score, _, loc = cv2.minMaxLoc(cv2.matchTemplate(shot, tpl, cv2.TM_CCOEFF_NORMED))
        if score >= threshold and (best is None or score > best[0]):
            best = (float(score), (box[0] + loc[0] + tw // 2, box[1] + loc[1] + th // 2))
    return best
