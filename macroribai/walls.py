"""Wall search in the Build & Heroes panel's right-side upgrades list.

Opens the panel with the Build button, reads the list with OCR and looks for rows whose name
starts with "Wall". If none are visible it scrolls down inside the right-side list and reads
again, until walls are found or the list stops moving (end of list).
"""
import os
import re
import time

import cv2
import numpy as np
from . import config, detect, device, digits, history, log, loot, mouse, points, snips, stats, verify, vision

LIST_SNIP = "recommended_upgrades"     # snip geometry = the right-side Build & Heroes list area
PANEL_OPEN_SNIP = "Buildings_Heroes_open"  # title in the open panel header
OPEN_POINT = "Build"                    # click point = the Build button on the home village
PANEL_CLOSE_REL = (0.983, 0.033)         # red X in the panel header, relative to the game area
MAX_SCROLLS = 25      # walls can be at the very bottom of a long list
DEBUG_DIR = os.path.join(config.ROOT, "debug")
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
    """Keep only list entries: text starting in the name column, at the list's text size.
    The list can be narrower than the snip (width only), so the column is where most names line
    up; game text showing through elsewhere (e.g. 'Wall Level 13' above a selected wall) is dropped."""
    if not rows:
        return []
    hs = sorted(r[1][3] for r in rows)
    typical = hs[len(hs) // 2]
    big = [r for r in rows if r[1][3] >= typical * 0.7 and r[1][0] < width * 0.5]
    if not big:
        return []
    bins = {}
    for r in big:                                   # most common left edge = the name column
        bins.setdefault(r[1][0] // 20, []).append(r)
    anchor = min(r[1][0] for r in max(bins.values(), key=len))
    return [r for r in big if anchor - 15 <= r[1][0] <= anchor + 90]   # +90: names after an icon


class WallError(Exception):
    pass


class WallStopped(Exception):
    """Stop / Shift+Esc pressed during a wall search or upgrade."""


def _check(stop):
    """Raise WallStopped if Stop was pressed or Shift+Esc is held (checked before every action)."""
    from .replay import emergency_pressed
    if emergency_pressed() and stop is not None:
        stop.set()
    if (stop is not None and stop.is_set()) or emergency_pressed():
        raise WallStopped


def list_box():
    region = config.get("game_region")
    info = snips.load_all().get(LIST_SNIP)
    if not region or not info:
        raise WallError(f"missing: {'Area Screen' if not region else f'snip {LIST_SNIP}'}")
    return snips.to_screen(info["images"][0]["rel"], region)


def _open_point():
    """Prefer the updated Build point; fall back to the old point name for existing installs."""
    pts = config.get("points") or {}
    return OPEN_POINT if OPEN_POINT in pts else points.for_snip(LIST_SNIP) or (
        "recommended_upgrades" if "recommended_upgrades" in pts else None)


def grab_list(box):
    x, y, w, h = box
    return cv2.cvtColor(np.array(device.grab((x, y, x + w, y + h))), cv2.COLOR_RGB2BGR)


def read_rows(img):
    """OCR the list image -> [(text, (x, y, w, h) box inside the image)] top to bottom."""
    rows = []
    for quad, text, _conf in vision.reader().readtext(img, detail=1, paragraph=False):
        xs, ys = [p[0] for p in quad], [p[1] for p in quad]
        rows.append((text.strip(), (int(min(xs)), int(min(ys)), int(max(xs) - min(xs)), int(max(ys) - min(ys)))))
    return merge_lines(rows)


def merge_lines(rows):
    """OCR sometimes splits one name ('Wall' + 'x43'); join pieces on the same line that sit close together."""
    out = []
    for text, (x, y, w, h) in sorted(rows, key=lambda r: (r[1][1], r[1][0])):
        if out:
            pt, (px, py, pw, ph) = out[-1]
            same_line = abs((y + h / 2) - (py + ph / 2)) < max(h, ph) * 0.5
            close = 0 <= x - (px + pw) < max(h, ph) * 1.5
            if same_line and close and not re.fullmatch(r"[\d\s]+", text):   # never glue the price on
                nx, ny = min(x, px), min(y, py)
                out[-1] = (f"{pt} {text}", (nx, ny, max(x + w, px + pw) - nx, max(y + h, py + ph) - ny))
                continue
        out.append((text, (x, y, w, h)))
    return sorted(out, key=lambda r: r[1][1])


def _price_band(img, name_box):
    """Right part of a list row: currency icon + price. Returns (band, x0, y0).

    In the current Build panel, the item name and its price are stacked on two lines. Keep
    enough room below the name for the price, without reaching the next list row.
    """
    _, ny, _, nh = name_box
    y0, y1 = max(0, int(ny - nh * 0.25)), min(img.shape[0], int(ny + nh * 3.1))
    x0 = int(img.shape[1] * 0.55)
    return img[y0:y1, x0:], x0, y0


def _ocr_price(band):
    """(price, (x, y, w, h) in band) via OCR (digits only), or (None, None)."""
    big = cv2.resize(band, None, fx=2, fy=2, interpolation=cv2.INTER_CUBIC)
    res = vision.reader().readtext(big, detail=1, paragraph=False, allowlist="0123456789 ")
    best = None
    for quad, text, _conf in res:
        d = re.sub(r"\D", "", text)
        if len(d) >= 4 and int(d) >= 1000 and (best is None or len(d) > len(best[0])):
            xs, ys = [p[0] / 2 for p in quad], [p[1] / 2 for p in quad]
            best = (d, (int(min(xs)), int(min(ys)), int(max(xs) - min(xs)), int(max(ys) - min(ys))))
    return (int(best[0]), best[1]) if best else (None, None)


def read_price(img, name_box, with_box=False):
    """(price or None, "gold" | "elixir" | "dark" | None) for the row whose name is at name_box.
    with_box=True adds the price's (x, y, w, h) inside img (or None)."""
    band, bx, by = _price_band(img, name_box)
    if band.size == 0:
        return (None, None, None) if with_box else (None, None)
    mask, pos = loot._digit_mask(band, red=True, min_h=0.12)
    price = pbox = None
    if pos:
        mask = digits.trim_junk(mask)
        value, confident = digits.read(mask, min_score=PRICE_MIN_SCORE)
        if confident and value >= 1000:      # list prices are never below 1 000
            price = value
            ys, xs = np.where(mask > 0)
            if len(xs):
                pbox = (bx + int(xs.min()), by + int(ys.min()), int(xs.max() - xs.min()), int(ys.max() - ys.min()))
    if price is None:                         # busy background or unsure: OCR the band, digits only
        price, ob = _ocr_price(band)
        if ob:
            pbox = (bx + ob[0], by + ob[1], ob[2], ob[3])
    # currency = colour of the icon next to the digits (left in older UI, right in current UI)
    cols = np.where(mask.max(axis=0) > 0)[0]
    if len(cols):
        left = int(cols.min())
        right = int(cols.max()) + 1
        icon = np.hstack([band[:, :max(1, left)], band[:, min(band.shape[1] - 1, right):]])
    else:
        icon = band
    hsv = cv2.cvtColor(icon, cv2.COLOR_BGR2HSV).reshape(-1, 3)
    vivid = hsv[(hsv[:, 1] > 120) & (hsv[:, 2] > 120)]
    currency = None
    if len(vivid) > 20:
        hue = np.median(vivid[:, 0])
        currency = "gold" if 15 <= hue <= 40 else "elixir" if 125 <= hue <= 175 else None
    elif ((hsv[:, 2] < 70) & (hsv[:, 1] < 120)).sum() > 40:
        currency = "dark"
    return (price, currency, pbox) if with_box else (price, currency)


def scroll_down(box, px=None, rows=None, strong=False):
    """Drag the list up, slowly and with a pause so it doesn't fling. The drag always spans the same part of the list
    (from near the bottom to about the upper third; strong=True goes further), whatever the OCR found, and stays
    inside the list (a tap outside closes it). rows only tell where the names column is."""
    x, y, w, h = box
    cx = x + min(b[0] for _, b in rows) + 20 if rows else x + w * 0.25
    start = y + h * 0.80
    end = y + h * (0.12 if strong else 0.30)
    if px is not None:                                       # a specific distance (the small "reveal" scroll)
        end = max(y + h * 0.05, start - px)
        if start - end < 10:
            return False
    mouse.drag(cx, start, cx, end, duration=0.7 if strong else 0.6, hold_end=0.3)
    return True


def list_open(rows, width):
    """The list is open when several entries line up in the left name column at the same size."""
    names = name_rows(rows, width)
    return len(names) >= 3


def _save_debug(img, n):
    """Keep what each scan saw (debug/walls_scan_N.png) so a failed search can be checked."""
    try:
        os.makedirs(DEBUG_DIR, exist_ok=True)
        cv2.imwrite(os.path.join(DEBUG_DIR, f"walls_scan_{n}.png"), img)
    except OSError:
        pass


def read_count(img, name_box):
    """How many walls the row has ('x42'): the piece of the line right of the word 'Wall' (the 'x' and the digits) is
    read again on its own, digits only, in colour and in grey at two sizes; the answer most reads agree on wins.
    (The first read of the whole line turns digits hidden behind a little bubble icon into '?'.) None if unreadable."""
    x, y, w, h = name_box
    x0 = x + int(h * 1.85)                                       # right after "Wall "
    x1 = min(int(img.shape[1] * 0.68), x + w + 70)               # include the full x-count, stop before the price column
    y0, y1 = max(0, y - 3), min(img.shape[0], y + h + 3)
    if x1 - x0 < 10 or y1 - y0 < 8:
        return None
    crop = img[y0:y1, x0:x1]
    votes = {}
    for scale in (3, 4):
        big = cv2.resize(crop, None, fx=scale, fy=scale, interpolation=cv2.INTER_CUBIC)
        for variant in (big, cv2.cvtColor(big, cv2.COLOR_BGR2GRAY)):
            text = " ".join(vision.reader().readtext(variant, detail=0, paragraph=False, allowlist="xX0123456789"))
            m = re.search(r"[xX]\s*(\d+)", text)
            digits_only = re.sub(r"\D", "", text)
            n = int(m.group(1)) if m else (int(digits_only) if digits_only else None)
            if n:
                votes[n] = votes.get(n, 0) + 1
    return max(votes, key=lambda n: (votes[n], n)) if votes else None


def walls_in(img, box, rows=None):
    """Wall rows in a list screenshot (see find_walls for the dict format)."""
    out = []
    rows = rows if rows is not None else read_rows(img)
    for t, b in name_rows(rows, img.shape[1]):
        if not WALL_RE.match(t) or re.search(r"level", t, re.I):
            continue
        if not re.search(r"[xX×]\s*\w", t[3:]):
            # OCR may split "Wall" and "x42": take the "x.." piece to the right on the same line
            cy = b[1] + b[3] / 2
            for t2, b2 in rows:
                if (re.match(r"^\s*[xX×]\s*[0-9A-Za-z|!]+\s*$", t2) and b2[0] > b[0]
                        and abs(b2[1] + b2[3] / 2 - cy) < max(b[3], b2[3]) * 0.6 and b2[0] - (b[0] + b[2]) < b[3] * 3):
                    t = f"{t} {t2}"
                    break
        label = wall_label(t)
        count = read_count(img, b)                    # the number again, closer: more reliable than the line read
        parsed_count = int(label[6:]) if label[6:].isdigit() else None
        if count and not (parsed_count and str(parsed_count).startswith(str(count))):
            label = f"Wall x{count}"
        price, currency, pb = read_price(img, b, with_box=True)
        out.append({"label": label, "count": int(label[6:]) if label[6:].isdigit() else None,
                    "price": price, "currency": currency,
                    "box": (box[0] + b[0], box[1] + b[1], b[2], b[3]),
                    "price_box": (box[0] + pb[0], box[1] + pb[1], pb[2], pb[3]) if pb else None})
    return out


REVEAL_MARGIN = 12      # px kept between the top found wall and the top of the list


def _wall_row_fully_visible(wall, box):
    """True only when the row has enough space to show its complete price line.

    A Wall name can appear in the final few pixels above the panel navigation
    bar while the price is clipped. OCR then turns values such as 4,000,000
    into 406,000. Require both the normal two-line row space and a price box
    with a safe bottom margin before the value can drive wall-count planning.
    """
    _bx, by, _bw, bh = box
    bottom = by + bh
    _x, y, _w, h = wall["box"]
    price_box = wall.get("price_box")
    if not price_box:
        return False
    _px, py, _pw, ph = price_box
    row_space_ok = y + h * 3.1 <= bottom - 4
    price_margin_ok = py + ph <= bottom - max(8, round(h * 0.4))
    return row_space_ok and price_margin_ok


def reveal_more(box, found, rows=None):
    """Scroll a little so rows below come into view, but never past the first wall we found.
    Returns only a fresh scan after scrolling; stale partially hidden prices
    are never returned as a fallback."""
    top_gap = min(w["box"][1] for w in found) - box[1] - REVEAL_MARGIN
    px = min(top_gap, box[3] * 0.45)
    if px < box[3] * 0.08:            # the walls are already at the top: nothing to gain
        return []
    log.log("Walls found - scrolling a bit to see more below")
    if not scroll_down(box, px, rows):
        return []
    time.sleep(0.6)
    return walls_in(grab_list(box), box)


last_search = {"no_walls": False}
_cost_sort_checked = None

# Centers in the Build panel's filter popup, relative to the saved game area.
# Cost Min is the only selection wall search needs; every other yellow item narrows the list.
FILTER_POINTS = {
    "gold": (0.420, 0.241), "elixir": (0.563, 0.241), "dark": (0.706, 0.241),
    "army": (0.420, 0.397), "defense": (0.563, 0.397), "hero": (0.706, 0.397),
    "resource": (0.420, 0.496), "new": (0.563, 0.496), "permanent": (0.706, 0.496),
    "cost_max": (0.420, 0.650), "cost_min": (0.563, 0.650),
}


def reset_cost_sort_check():
    """Force the next wall pass to behave like the filter was reset after an attack."""
    global _cost_sort_checked
    _cost_sort_checked = None


def _point_is_yellow(name):
    """Read the selected-state colour around a saved point at the current game scale."""
    region = config.get("game_region")
    info = (config.get("points") or {}).get(name)
    if not region or not info:
        raise WallError(f"missing: game region or click point '{name}'")
    x, y = points.to_screen(info["rel"], region)
    dx, dy = max(8, round(region[2] * 0.020)), max(6, round(region[3] * 0.016))
    image = grab_list((x - dx, y - dy, dx * 2, dy * 2))
    hsv = cv2.cvtColor(image, cv2.COLOR_BGR2HSV)
    yellow = cv2.inRange(hsv, (15, 100, 130), (40, 255, 255))
    return float(np.count_nonzero(yellow)) / yellow.size > 0.20


def _filter_xy(name):
    region = config.get("game_region")
    if not region or name not in FILTER_POINTS:
        raise WallError(f"missing filter position '{name}'")
    gx, gy, gw, gh = region
    rx, ry = FILTER_POINTS[name]
    return round(gx + rx * gw), round(gy + ry * gh)


def _filter_is_yellow(name):
    """Selected-state check for one button inside the open filter popup."""
    region = config.get("game_region")
    x, y = _filter_xy(name)
    # Sample the empty left side of the button. The resource icons themselves are
    # brightly coloured (especially the gold coin) and would otherwise look selected.
    x -= round(region[2] * 0.055)
    dx, dy = max(10, round(region[2] * 0.009)), max(7, round(region[3] * 0.010))
    image = grab_list((x - dx, y - dy, dx * 2, dy * 2))
    hsv = cv2.cvtColor(image, cv2.COLOR_BGR2HSV)
    yellow = cv2.inRange(hsv, (15, 100, 130), (40, 255, 255))
    return float(np.count_nonzero(yellow)) / yellow.size > 0.20


def _click_filter(name, stop):
    _check(stop)
    mouse.click_xy(*_filter_xy(name))
    time.sleep(0.45)


def _ensure_cost_min(stop):
    """After a reset/attack, leave Cost Min as the popup's only yellow selection."""
    global _cost_sort_checked
    _check(stop)
    key = (config.get("device"), tuple(config.get("game_region") or ()))
    # Clash resets the filter after an attack. The yellow toolbar button survives
    # between gold/elixir wall passes in the same home visit, so only reopen when
    # that live selected-state has disappeared.
    if _cost_sort_checked == key and _point_is_yellow("sort"):
        log.log("Cost Min was already verified - skipping sort menu")
        return
    _cost_sort_checked = None
    _press("sort", 0.7, stop)
    others = [name for name in FILTER_POINTS if name != "cost_min"]
    enabled = [name for name in others if _filter_is_yellow(name)]
    for name in enabled:
        log.log(f"Removing wall filter: {name}")
        _click_filter(name, stop)
        if _filter_is_yellow(name):
            raise WallError(f"wall filter '{name}' stayed yellow")
    if not _filter_is_yellow("cost_min"):
        log.log("Selecting Cost Min")
        _click_filter("cost_min", stop)
    if not _filter_is_yellow("cost_min"):
        raise WallError("Cost Min did not become yellow - stopping wall search")
    if any(_filter_is_yellow(name) for name in others):
        raise WallError("another wall filter is still yellow")
    log.log("Cost Min is the only yellow wall filter")
    # The sort point is outside this popup; tap it to dismiss the menu.
    _press("sort", 0.7, stop, check=False)
    _check(stop)
    if not _point_is_yellow("sort"):
        raise WallError("Sort is not active after selecting Cost Min")
    _cost_sort_checked = key
    log.log("Cost Min verified for this device")


def find_walls(stop=None):
    """Open the list and search it. Returns the Wall rows (may be []):
    [{"label": "Wall x41", "count": 41, "price": 5000000, "currency": "elixir", "box": (x, y, w, h) screen}]
    last_search["no_walls"] is True afterwards when the whole list was read and had no walls.
    """
    last_search["no_walls"] = False
    for name in ("sort", "cost_min"):
        if name not in (config.get("points") or {}):
            raise WallError(f"missing: click point '{name}' (wall cost sorting)")
    point = _open_point()
    if not point:
        raise WallError(f"missing: click point '{OPEN_POINT}' (the Build button)")
    box = list_box()
    if list_open(read_rows(grab_list(box)), box[2]):
        log.log("Recommended Upgrades already open")   # clicking the icon again would close it
    else:
        log.log("Opening Recommended Upgrades")
        # the list snip only appears after this click; reading the list below is the check
        verify.click(point, lambda: _check(stop), snip=False)
        time.sleep(1.2)
    _ensure_cost_min(stop)
    last = None
    same = 0                       # scrolls in a row that did not move the list
    for n in range(MAX_SCROLLS + 1):
        _check(stop)
        log.log("Searching for walls..." if n == 0 else f"Searching for walls (scroll {n})...")
        img = grab_list(box)
        rows = read_rows(img)   # also used to notice the end of the list
        _save_debug(img, n)
        if not list_open(rows, img.shape[1]):
            log.log("Recommended Upgrades list is not open" + (" (it closed while scrolling)" if n else ""))
            return []
        walls = walls_in(img, box, rows)
        if walls:
            hidden = [wall for wall in walls if not _wall_row_fully_visible(wall, box)]
            if hidden:
                log.log("Wall row is partly hidden by the bottom bar - scrolling it fully into view")
                revealed = reveal_more(box, walls, name_rows(rows, img.shape[1]))
                safe = [wall for wall in revealed if _wall_row_fully_visible(wall, box)]
                if safe:
                    return safe
                log.log("Wall price is still not fully visible - rescanning before using it")
                continue
            # Cost Min already orders the list. Once a complete wall row is
            # visible, do not scroll farther and accidentally move away from it.
            return walls
        small = cv2.resize(cv2.cvtColor(img, cv2.COLOR_BGR2GRAY), (120, 160)).astype(np.float32)
        if last is not None and float(np.abs(small - last).mean()) < 3.0:   # picture didn't change
            same += 1
            if same >= 2:                       # twice in a row (one drag may simply not register): the end
                log.log("End of list - no walls")
                last_search["no_walls"] = True
                return []
            log.log("The list did not move - trying again")
        else:
            same = 0
        last = small
        _check(stop)
        scroll_down(box, rows=name_rows(rows, img.shape[1]), strong=same > 0)
        time.sleep(0.8)
    log.log("No walls after scrolling")
    last_search["no_walls"] = True
    return []


def close_panel(stop=None):
    """Click the Buildings & Heroes X and verify that its list disappeared.

    The normalized header position follows emulator resizing just like saved
    click points. Returns True when already closed or closed successfully.
    """
    box = list_box()

    def is_open():
        # The title snip remains stable even when the list is scrolled to a
        # sparse/blank section after an upgrade.  Keep the row check as a
        # fallback for older profiles that do not yet have the title snip.
        return detect.find_snip(PANEL_OPEN_SNIP)[0] or list_open(read_rows(grab_list(box)), box[2])

    if not is_open():
        return True
    _check(stop)
    region = config.get("game_region")
    gx, gy, gw, gh = region
    mouse.click_xy(gx + gw * PANEL_CLOSE_REL[0], gy + gh * PANEL_CLOSE_REL[1])
    log.log("Closing Buildings & Heroes")
    end = time.time() + 3.0
    while time.time() < end:
        _check(stop)
        time.sleep(0.3)
        if not is_open():
            log.log("Buildings & Heroes closed")
            return True
    log.log("Buildings & Heroes stayed open")
    return False


def cheapest(found):
    """The wall row with the lowest price (top-most on a tie), or None if no valid price was read."""
    priced = [w for w in found if (w.get("price") or 0) >= 1000]
    return min(priced, key=lambda w: (w["price"], w["box"][1])) if priced else None


def click_wall(wall):
    """Check the wall row is still where we saw it, then click its name. Returns True if clicked."""
    box = list_box()
    now = walls_in(grab_list(box), box)
    cy = wall["box"][1] + wall["box"][3] / 2
    match = [w for w in now if w["label"] == wall["label"] and abs(w["box"][1] + w["box"][3] / 2 - cy) < 20]
    if not match:
        log.log(f"{wall['label']} moved or disappeared - not clicking")
        return False
    x, y, w, h = match[0]["box"]
    mouse.click_xy(x + w / 2, y + h / 2)
    return True


COUNT_POINT = "upgrade_wall_count"     # Upgrade More / Add Wall +1
COUNT_ACTION_POINT = {"add10": "wall_upgrade_plus_10", "add1": "wall_upgrade_plus_1"}
PRICE_MIN_SCORE = 0.70                 # prices: trust the digit templates a bit sooner (group check still applies)
PAY_SNIP = {"gold": "upgrade_using_gold", "elixir": "upgrade_using_elixir"}
GOLD_POINT = "upgrade_using_gold"
ELIXIR_POINT = "upgrade_using_elixir"
PAY_POINT = {"gold": GOLD_POINT, "elixir": ELIXIR_POINT}
KEEP = {"gold": 100_000, "elixir": 0}  # always keep 100k gold; elixir may be fully spent
MAX_WALLS_PER_UPGRADE = 170
OKAY_POINT = "okay_upgrade"
SINGLE_SNIP = "wall_confirm_single"   # ONE wall left: its own window 'Upgrade Wall to Level N?' with a green CONFIRM
SINGLE_POINT = "wall_confirm_single"  # (gold or elixir look the same; Confirm upgrades at once, no Okay window after it)
WALL_UI_SCALES = (0.85, 0.90, 0.95, 1.0, 1.05, 1.10)
# When at most ten walls remain, Clash removes the +10 button and redistributes
# the five remaining controls across the row.  In that compact layout Add Wall
# +1 sits one slot to the left of Gold Upgrade; it is not at the old +10 point.
COMPACT_ADD1_FROM_GOLD_X = 0.109
COMPACT_ADD1_FALLBACK = (0.255, 0.785)
COMPACT_COUNT_BOX = (0.535, 0.680, 0.640, 0.790)
_wall_cache = None       # cheapest row reused only within one post-attack home cycle
last_upgrade = {"count": 0, "spent": 0, "price": None, "resource": None}


def reset_upgrade_cache():
    """Forget the cached wall row before a new Home-village upgrade cycle."""
    global _wall_cache
    _wall_cache = None


def _invalidate_upgrade_cache():
    """An attempted upgrade left the UI/count uncertain; never reuse that row for Elixir."""
    global _wall_cache
    _wall_cache = None


def _cache_wall(best, resource):
    global _wall_cache
    _wall_cache = {"wall": dict(best), "remaining": int(best.get("count") or 1),
                   "resource": resource}


def _spend_cached_walls(best, count):
    """Reduce the cached count only after the game's final confirmation succeeded."""
    if not _wall_cache:
        return
    cached = _wall_cache["wall"]
    if cached.get("price") == best.get("price") and cached.get("box") == best.get("box"):
        _wall_cache["remaining"] = max(0, _wall_cache["remaining"] - count)


def _locate_wall_controls(name, rel_box, threshold):
    """Find wall controls despite the game's new, slightly smaller action buttons and moved panel.

    rel_box is a safe area of the game screen in normalized coordinates. Trying nearby template sizes lets the
    same saved image survive the game's UI scale change; caller-specific areas keep lookalikes out.
    """
    region = config.get("game_region")
    info = snips.load_all().get(name)
    if not region or not info:
        return []
    gx, gy, gw, gh = region
    x0, y0, x1, y1 = rel_box
    x0, y0 = int(gw * x0), int(gh * y0)
    x1, y1 = int(gw * x1), int(gh * y1)
    shot = grab_list((gx + x0, gy + y0, x1 - x0, y1 - y0))
    hits = []
    for im in info["images"]:
        tpl0 = cv2.imread(os.path.join(snips.SNIP_DIR, im["file"]), cv2.IMREAD_COLOR)
        if tpl0 is None:
            continue
        base_scale = gw / im["base"][0]
        for extra in WALL_UI_SCALES:
            scale = base_scale * extra
            w, h = round(tpl0.shape[1] * scale), round(tpl0.shape[0] * scale)
            if w < 8 or h < 8 or w > shot.shape[1] or h > shot.shape[0]:
                continue
            tpl = cv2.resize(tpl0, (w, h), interpolation=cv2.INTER_AREA if scale < 1 else cv2.INTER_CUBIC)
            scores = cv2.matchTemplate(shot, tpl, cv2.TM_CCOEFF_NORMED)
            for _ in range(8):
                _, score, _, loc = cv2.minMaxLoc(scores)
                if score < threshold:
                    break
                center = (gx + x0 + loc[0] + w // 2, gy + y0 + loc[1] + h // 2)
                if all(abs(center[0] - old[1][0]) > w * 0.45 or abs(center[1] - old[1][1]) > h * 0.45
                       for old in hits):
                    hits.append((float(score), center))
                xa, ya = max(0, loc[0] - w // 3), max(0, loc[1] - h // 3)
                xb, yb = min(scores.shape[1], loc[0] + w // 3 + 1), min(scores.shape[0], loc[1] + h // 3 + 1)
                scores[ya:yb, xa:xb] = -1
    return sorted(hits, key=lambda hit: hit[0], reverse=True)


def price_is_red(img):
    """True when the price digits are red/salmon (the game's way of saying: not enough resources)."""
    hsv = cv2.cvtColor(img, cv2.COLOR_BGR2HSV)
    red = cv2.inRange(hsv, (0, 60, 150), (12, 255, 255)) | cv2.inRange(hsv, (165, 60, 150), (180, 255, 255))
    return float(red.mean()) / 255 > 0.08      # the box background is white, so judge by share of red


CONFIRM_SNIP = "new_wall_price_check"    # total price in the confirm window (dark digits, no spaces)
CANCEL_POINT = "cancel_upgrade"          # Cancel button of that window (used when the total is wrong)


def _fast_confirm_price(bgr, min_score=0.72):
    """Read the compact dark number in the wall-confirmation sentence.

    The number stays centred in the saved confirmation band even as its length
    changes. Three cheap binary thresholds must agree; words around it form
    shorter/low-score component runs and are ignored.
    """
    gray = cv2.cvtColor(bgr, cv2.COLOR_BGR2GRAY)
    H = gray.shape[0]
    values = []
    # Thin leading ``1`` glyphs disappear below roughly 140 in the current UI.
    # Use three nearby dark-text thresholds and accept their majority result.
    for threshold in (140, 150, 160):
        mask = cv2.inRange(gray, 0, threshold)
        n, labels, stats_, _ = cv2.connectedComponentsWithStats(mask)
        candidates = []
        for i in range(1, n):
            x, y, w, h, area = (int(v) for v in stats_[i])
            if 0.35 * H <= h <= 0.75 * H and w <= 1.1 * h and area >= 0.12 * w * h:
                candidates.append((x, y, w, h, i))
        candidates.sort()
        groups = []
        for item in candidates:
            if groups:
                old = groups[-1][-1]
                gap = item[0] - (old[0] + old[2])
                same_line = abs(item[1] - old[1]) <= 3 and abs(item[3] - old[3]) <= 3
            else:
                gap, same_line = 999, False
            # Digits in the total are tightly spaced.  The first rounded
            # letter in the following currency word (the G in Gold) can be
            # only 8-9 px away and used to join ``20000000`` as a ninth zero.
            # Keep the run boundary below that word gap while still scaling
            # with the confirmation font.
            if groups and same_line and gap <= max(5, round(item[3] * 0.25)):
                groups[-1].append(item)
            else:
                groups.append([item])
        choices = []
        for group in groups:
            if len(group) < 4:                 # wall totals are at least four digits
                continue
            number_mask = np.zeros_like(mask)
            for _x, _y, _w, _h, i in group:
                number_mask[labels == i] = 255
            value, confident = digits.read(number_mask, min_score=min_score, grouped=False)
            if confident:
                center = (group[0][0] + group[-1][0] + group[-1][2]) / 2
                choices.append((abs(center - mask.shape[1] / 2), value))
        values.append(min(choices)[1] if choices else None)
    good = [value for value in values if value is not None]
    if len(good) < 2:
        return None
    counts = {value: good.count(value) for value in set(good)}
    value, votes = max(counts.items(), key=lambda item: item[1])
    return value if votes >= 2 else None


def read_confirm_price(allow_ocr=True, expected=None):
    """Total in the confirm window ("...upgrade the selected Walls for 20000000 Gold?").
    The whole line is read (the number moves with its length); the part between "for" and
    "Gold/Elixir" is taken, look-alike letters fixed (O->0, l->1). Two reads must agree, else None."""
    region = config.get("game_region")
    info = snips.load_all().get(CONFIRM_SNIP)
    if not region or not info:
        raise WallError(f"missing: snip '{CONFIRM_SNIP}'")
    x, y, w, h = snips.to_screen(info["images"][0]["rel"], region)
    gx, gy, gw, gh = region
    # A narrow centred band is enough for the fast digit reader and excludes
    # most of the sentence. Keep the old wider OCR crop only as fallback.
    fast_x0 = gx + int(gw * (info["images"][0]["rel"][0] - 0.035))
    fast_x1 = gx + int(gw * (info["images"][0]["rel"][0] + info["images"][0]["rel"][2] + 0.035))
    fast_pad = int(h * 0.26)
    fast = device.grab((fast_x0, y - fast_pad, fast_x1, y + h + fast_pad))
    fast_bgr = cv2.cvtColor(np.array(fast), cv2.COLOR_RGB2BGR)
    # When the caller knows the exact expected total, a lower template score is
    # safe: the value still has to equal price × selected walls before Okay is
    # pressed. This lets confirm-font 3/8/9 use the fast path more often.
    value = _fast_confirm_price(fast_bgr, min_score=0.60 if expected is not None else 0.72)
    # A confident template mismatch is still only a mismatch, not a reason to
    # skip the slower reader. On the final attempt let OCR settle the result;
    # Okay remains gated by exact equality with ``expected`` in the caller.
    if value is not None and (expected is None or value == expected):
        return value
    if not allow_ocr:
        return value
    if expected is not None:
        shown = f"{value:,}" if value is not None else "nothing readable"
        log.log(f"Confirm fast read mismatch: expected {expected:,}, shows {shown} - checking OCR")
    pad = int(h * 0.3)
    line = device.grab((gx + int(gw * 0.25), y - pad, gx + int(gw * 0.75), y + h + pad))
    line_bgr = cv2.cvtColor(np.array(line), cv2.COLOR_RGB2BGR)
    gray = cv2.cvtColor(line_bgr, cv2.COLOR_BGR2GRAY)
    reads = []
    for scale in (2, 3):
        big = cv2.resize(gray, None, fx=scale, fy=scale, interpolation=cv2.INTER_CUBIC)
        text = " ".join(vision.reader().readtext(big, detail=0, paragraph=True))
        m = re.search(r"for\s*(.+?)\s*(gold|elixir|dark|$)", text, re.I)
        digits_txt = re.sub(r"\D", "", m.group(1).translate(_LOOKALIKE)) if m else ""
        reads.append(int(digits_txt) if len(digits_txt) >= 3 else None)
    ocr_value = reads[0] if reads[0] is not None and reads[0] == reads[1] else None
    if expected is not None:
        os.makedirs(DEBUG_DIR, exist_ok=True)
        stamp = time.strftime("%Y%m%d_%H%M%S")
        path = os.path.join(DEBUG_DIR, f"confirm_fast_mismatch_{stamp}.png")
        cv2.imwrite(path, line_bgr)
        shown = f"{ocr_value:,}" if ocr_value is not None else "nothing readable"
        log.log(f"Confirm OCR read: {shown} · saved {os.path.relpath(path, config.ROOT)}")
    return ocr_value


def _confirm_resource_from_text(text):
    """Return the payment resource named in a wall-confirmation OCR result."""
    lowered = str(text or "").lower()
    if re.search(r"\bg[o0]ld\b", lowered):
        return "gold"
    # EasyOCR occasionally substitutes a neighbouring glyph in ``Elixir``.
    if re.search(r"\beli[xk][i1l]r\b", lowered):
        return "elixir"
    return None


def read_confirm_resource():
    """Read Gold/Elixir from the final multi-wall confirmation sentence.

    This is intentionally independent of the button colour check. Even if a
    moved control resembles the other payment button, Okay is never pressed
    until the popup itself names the requested resource.
    """
    region = config.get("game_region")
    info = snips.load_all().get(CONFIRM_SNIP)
    if not region or not info:
        raise WallError(f"missing: snip '{CONFIRM_SNIP}'")
    _x, y, _w, h = snips.to_screen(info["images"][0]["rel"], region)
    gx, _gy, gw, _gh = region
    # Include the complete sentence; the amount and resource move horizontally
    # as the total gains digits. The vertical band remains fixed by the saved
    # confirmation-price reference.
    pad = int(h * 1.25)
    line = device.grab((gx + int(gw * 0.24), y - pad,
                        gx + int(gw * 0.76), y + h + pad))
    line_bgr = cv2.cvtColor(np.array(line), cv2.COLOR_RGB2BGR)
    gray = cv2.cvtColor(line_bgr, cv2.COLOR_BGR2GRAY)
    seen = []
    for scale in (1.5, 2.0):
        big = cv2.resize(gray, None, fx=scale, fy=scale, interpolation=cv2.INTER_CUBIC)
        text = " ".join(vision.reader().readtext(big, detail=0, paragraph=True))
        resource = _confirm_resource_from_text(text)
        if resource:
            seen.append(resource)
    if seen and len(set(seen)) == 1:
        return seen[0]
    return None


def _wait_confirm_price(expected, stop, attempts=4):
    """Use fast digits while the popup settles; run general OCR only on the last attempt."""
    last = None
    for attempt in range(attempts):
        _check(stop)
        last = read_confirm_price(allow_ocr=attempt + 1 == attempts, expected=expected)
        if last == expected:
            return last
        if attempt + 1 < attempts:
            time.sleep(0.35)
    return last


def price_box(resource="gold"):
    """Screen box of the price above this resource's button, anchored to its current location."""
    region = config.get("game_region")
    all_s = snips.load_all()
    info = all_s.get(PAY_SNIP.get(resource, ""))
    if not region or not info:
        raise WallError(f"missing: snip '{PAY_SNIP.get(resource, resource)}'")
    x, y, w, h = snips.to_screen(info["images"][0]["rel"], region)
    spot = _find_pay_button(resource)
    cx, cy = spot if spot else (x + w // 2, y + h // 2)
    # Current UI shows the amount just above the large Upgrade button. Keep a generous band for OCR/digit masks.
    return int(cx - w / 2), int(cy - h * 0.62), w, max(24, int(h * 0.38))


def read_upgrade_price(with_red=False, resource="gold"):
    """Price shown above the `resource` upgrade button (digits reader first, OCR fallback).
    with_red=True returns (price, is_red)."""
    x, y, w, h = price_box(resource)
    img = cv2.cvtColor(np.array(device.grab((x, y, x + w, y + h))), cv2.COLOR_RGB2BGR)
    mask, pos = loot._digit_mask(img, red=True)
    value = None
    if pos:
        v, confident = digits.read(digits.trim_junk(mask), min_score=PRICE_MIN_SCORE)
        if confident and v >= 1000:
            value = v
    if value is None:
        value = _ocr_price(img)[0]
    return (value, price_is_red(img)) if with_red else value


def _currency_icon_counts(img):
    """Count saturated Gold/Elixir pixels in a tightly cropped resource icon."""
    hsv = cv2.cvtColor(img, cv2.COLOR_BGR2HSV).reshape(-1, 3)
    vivid = hsv[(hsv[:, 1] > 120) & (hsv[:, 2] > 140)]
    yellow = int(((vivid[:, 0] >= 15) & (vivid[:, 0] <= 40)).sum())
    # The bright edge of the elixir drop can reach OpenCV hue 179.
    pink = int(((vivid[:, 0] >= 130) & (vivid[:, 0] <= 179)).sum())
    return yellow, pink


def currency_ok(resource, center=None):
    """The Gold and Elixir upgrade buttons look the same; only the price icon above them differs
    (yellow coin / pink drop). Check that colour just above the button we are about to press.
    Returns (ok, message)."""
    region = config.get("game_region")
    info = snips.load_all().get(PAY_SNIP[resource])
    if not region or not info:
        return True, "no button snip to check"          # nothing to compare with: as before
    x, y, w, h = snips.to_screen(info["images"][0]["rel"], region)
    cx, cy = center if center else (x + w / 2, y + h / 2)
    # The icon sits at the top-right of either Upgrade button. Anchor this
    # small patch to the matched button centre. The previous x=.83..1.00
    # crop extended into the pink village decoration beside the Gold button,
    # producing almost equal yellow/pink counts and falsely rejecting Gold.
    left, right = int(cx + w * 0.28), int(cx + w * 0.42)
    top = max(region[1], int(cy - h * 0.60))
    bottom = int(cy - h * 0.38)
    img = cv2.cvtColor(np.array(device.grab((left, top, right, bottom))), cv2.COLOR_RGB2BGR)
    yellow, pink = _currency_icon_counts(img)
    want, other = (yellow, pink) if resource == "gold" else (pink, yellow)
    if want >= 20 and want > other * 1.5:
        return True, f"{resource} icon found"
    return False, f"{resource} icon not found above the button (yellow {yellow}, pink {pink})"


def _find_pay_button(resource, compact=False):
    """The Upgrade button that pays with `resource`, wherever the row of buttons has put it: every button that looks
    like it is tried, the one whose price icon has the right colour (coin / drop) wins. Returns (x, y) or None."""
    snip = PAY_SNIP[resource]
    # The new panel moved these controls to the lower middle of the screen. Search there at nearby UI scales;
    # reject any visually similar button unless its adjacent currency icon is the requested resource.
    # With no +10 control the Gold button moves one row upward (about y=.70),
    # outside the normal y=.74 search band. Keep the wider band limited to the
    # compact layout, then retain the same coin/drop colour verification.
    roi = (0.16, 0.60, 0.55, 0.99) if compact else (0.16, 0.74, 0.55, 0.99)
    for _score, spot in _locate_wall_controls(snip, roi, 0.68):
        if currency_ok(resource, spot)[0]:
            return spot
    return None


def _locate_count(action="more", compact=False):
    """Locate the requested wall-count action in the current selection mode.

    The new panel puts Add Wall +10 on the left and Add Wall +1 on the right. Their
    templates are visually similar, so use both candidates and their stable left/right
    order instead of accepting only the strongest (usually +1) match.
    """
    # User-picked points are the authoritative targets in multi-select mode. The
    # old visual fallback was about 38 px too low in the current game layout.
    # Before multi-select opens, Upgrade More occupies the same right-hand slot
    # that becomes Add Wall +1.  The user re-picked that point after the UI
    # update; the old upgrade_wall_count locator is lower and can miss the
    # button while our internal counter still assumes the first wall selected.
    action_point = (COUNT_ACTION_POINT["add1"] if action == "more"
                    else COUNT_ACTION_POINT.get(action))
    # With ten or fewer walls, the game removes +10 and redistributes all five
    # remaining controls. Anchor +1 to the live Gold Upgrade button instead of
    # reusing either saved point: both belong to the six-control layout.
    if compact and action == "add1":
        region = config.get("game_region")
        if region:
            gx, gy, gw, gh = region
            gold = _find_pay_button("gold", compact=True)
            if gold:
                return (round(gold[0] - gw * COMPACT_ADD1_FROM_GOLD_X), gold[1])
            return (round(gx + gw * COMPACT_ADD1_FALLBACK[0]),
                    round(gy + gh * COMPACT_ADD1_FALLBACK[1]))
        return None
    region = config.get("game_region")
    saved = (config.get("points") or {}).get(action_point) if action_point else None
    if region and saved:
        return points.to_screen(saved["rel"], region)
    snip = verify.snip_of(COUNT_POINT)
    found = _locate_wall_controls(snip, (0.25, 0.62, 0.59, 0.85), 0.58) if snip else []
    # The live emulator occasionally renders the +10 artwork too differently for
    # template matching. These normalized centers are the current panel layout;
    # the displayed total is checked immediately after every fallback click.
    fallback = None
    if region and action in ("add10", "add1"):
        gx, gy, gw, gh = region
        rel_x = 0.365 if action == "add10" else 0.474
        rel_y = 0.736
        fallback = (int(gx + gw * rel_x), int(gy + gh * rel_y))
    if not found:
        return fallback
    if action == "more":
        return found[0][1]
    if action == "add10":
        # Only trust +10 when both Add Wall controls are visible. A lone match is more
        # likely the +1 button or a stale screen, and must not be treated as a batch click.
        if len(found) < 2:
            return fallback
        return min(found, key=lambda hit: hit[1][0])[1]
    if action == "add1":
        return max(found, key=lambda hit: hit[1][0])[1] if found else fallback
    raise ValueError(f"unknown wall-count action: {action}")


def _press_count(spot, stop, action="more"):
    """Press a positively located count action; don't fall back to a stale point in multi-select mode."""
    _check(stop)
    if spot:
        # A quick 60 ms ADB tap can be swallowed while the wall-selection
        # buttons are animating. Hold these controls slightly longer; this is
        # still much faster than OCR-verifying every individual click.
        mouse.click_xy(*spot, hold=0.14 if action == "add10" else 0.10)
    else:
        if action != "more":
            raise WallError(f"could not safely locate Add Wall {action[3:]} button")
        if COUNT_POINT not in (config.get("points") or {}):
            raise WallError(f"missing: click point '{COUNT_POINT}'")
        mouse.click_point(COUNT_POINT)
    # Opening multi-select needs time for the controls to appear. +10 also has a
    # longer selection animation than +1 and needs a little more settling time.
    wait = 0.9 if action == "more" else (0.7 if action == "add10" else 0.38)
    time.sleep(wait)


def _read_displayed_wall_count(stop, compact=False):
    """Read the large selected-wall count on the blue Upgrade button.

    This is more reliable than deriving the count from totals such as 3 000 000,
    whose spaced digits sometimes disappear from the price OCR.
    """
    _check(stop)
    region = config.get("game_region")
    if not region:
        return None
    gx, gy, gw, gh = region
    # With no +10 control the row moves upward and is redistributed. The blue
    # Upgrade/count button becomes the right-most control (not the old shifted-
    # left position), so both axes need their own compact crop.
    if compact:
        x0, y0, x1, y1 = COMPACT_COUNT_BOX
    else:
        x0, y0, x1, y1 = 0.425, 0.785, 0.525, 0.865
    box = (gx + int(gw * x0), gy + int(gh * y0),
           gx + int(gw * x1), gy + int(gh * y1))
    img = cv2.cvtColor(np.array(device.grab(box)), cv2.COLOR_RGB2BGR)
    # The selected count is salmon/red. Template digits are fast and distinguish
    # 9 from 8 better than the general OCR on this outlined game font.
    mask, pos = loot._digit_mask(img, red=True)
    if pos:
        value, confident = digits.read(digits.trim_junk(mask), min_score=0.58)
        if confident and 1 <= value <= MAX_WALLS_PER_UPGRADE:
            return value
    gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
    big = cv2.resize(gray, None, fx=2.5, fy=2.5, interpolation=cv2.INTER_CUBIC)
    reads = vision.reader().readtext(big, detail=1, paragraph=False, allowlist="0123456789")
    candidates = []
    for _quad, text, confidence in reads:
        raw = re.sub(r"\D", "", text)
        if raw:
            value = int(raw)
            if 1 <= value <= MAX_WALLS_PER_UPGRADE:
                candidates.append((float(confidence), value))
    return max(candidates)[1] if candidates else None


def _read_selected_wall_count(price, resource, stop, compact=False):
    """Infer the selected count from the displayed total; refuse uncertain or mismatched totals."""
    _check(stop)
    displayed = _read_displayed_wall_count(stop, compact=compact)
    if displayed is not None:
        return displayed
    shown = read_upgrade_price(resource=resource)
    if not shown or shown < price or shown % price:
        return None
    return shown // price


def _wait_selected_wall_count(price, resource, stop, expected, previous=None, reads=6, compact=False):
    """Wait for the total to settle without clicking again on an unreadable frame.

    Returns (count, unchanged).  ``unchanged`` is true only after the old count was
    read repeatedly; an OCR miss (None) is never treated as proof that the click was
    ignored.  This prevents an unreadable +10 result from becoming a second +10.
    """
    seen = []
    for attempt in range(reads):
        _check(stop)
        value = _read_selected_wall_count(price, resource, stop, compact=compact)
        # A +1/+10 click can never reduce the selected count. A cropped "97"
        # occasionally reads as "7"; reject that impossible result and try the
        # independently positioned total-price reader before deciding.
        if value != expected:
            shown = read_upgrade_price(resource=resource)
            derived = shown // price if shown and shown >= price and shown % price == 0 else None
            if derived is not None:
                value = derived
        if value is not None:
            if previous is not None and value < previous:
                value = None
            else:
                seen.append(value)
        if value is not None:
            if value == expected or value > expected:
                return value, False
        if attempt + 1 < reads:
            time.sleep(0.35)
    unchanged = previous is not None and len(seen) >= 3 and all(value == previous for value in seen[-3:])
    return (seen[-1] if seen else None), unchanged


def _set_wall_selection_count(target, price, resource, stop, available=None):
    """Build the ones digit first, then use +10 batches without per-click OCR.

    Upgrade More establishes the first selected wall. For 36, that first selection plus
    five +1 clicks makes 6, then three +10 clicks make 36. ``have`` is the planned
    count; the confirmation window's total price is the single authoritative check.
    """
    if target <= 1:
        return True
    compact = available is not None and available <= 10
    more = _locate_count("more")
    _press_count(more, stop, "more")
    have = 1
    log.log(f"Selected {have} of {target} wall(s)")
    ones_target = target % 10 or min(target, 10)
    while have < ones_target:
        _check(stop)
        spot = _locate_count("add1", compact=compact)
        if not spot:
            log.log("Could not safely locate Add Wall 1 - not pressing Upgrade")
            return False
        _press_count(spot, stop, "add1")
        have += 1
        log.log(f"Selected {have} of {target} wall(s)")
    while have < target:
        _check(stop)
        if have == ones_target:
            # The button row is changing from repeated +1 animation to +10.
            # Let it settle once before the first batch tap.
            time.sleep(0.6)
        spot = _locate_count("add10")
        if not spot:
            log.log("Could not safely locate Add Wall 10 - not pressing Upgrade")
            return False
        _press_count(spot, stop, "add10")
        have += 10
        log.log(f"Selected {have} of {target} wall(s)")

    # One verification after all fast taps (not after every tap). The log above
    # is only the intended count; ADB can swallow a tap during UI animation.
    actual, _unchanged = _wait_selected_wall_count(
        price, resource, stop, target, reads=4, compact=compact)
    if actual == target:
        log.log(f"Wall selection verified: {actual}")
        return True
    if actual is None or actual > target:
        # The large red count occasionally absorbs a nearby outlined glyph
        # (most recently 2 -> 20).  Do not let that unreliable intermediate
        # read skip an otherwise valid resource pass.  The next screen has an
        # independent total-price reader and Okay is still gated by exact
        # equality with ``price * target``; a genuinely excessive selection is
        # therefore cancelled safely instead of being purchased.
        log.log(f"Wall selection scan inconclusive: expected {target}, shows "
                f"{actual if actual is not None else 'nothing readable'} - verifying the confirmation total")
        return True

    # A non-target read must be stable before acting on it; this prevents a
    # cropped 97->87 OCR read from causing an accidental extra +10.
    confirmed, unchanged = _wait_selected_wall_count(
        price, resource, stop, target, previous=actual, reads=4, compact=compact)
    if confirmed != actual or not unchanged:
        log.log(f"Wall selection mismatch was not stable (read {actual}, then {confirmed}) - not correcting")
        return False

    missing = target - actual
    log.log(f"Only {actual} of {target} wall(s) registered - adding the missing {missing}")
    while missing >= 10:
        _press_count(_locate_count("add10", compact=compact), stop, "add10")
        missing -= 10
    while missing > 0:
        _press_count(_locate_count("add1", compact=compact), stop, "add1")
        missing -= 1
    repaired, _ = _wait_selected_wall_count(
        price, resource, stop, target, reads=5, compact=compact)
    if repaired != target:
        log.log(f"Wall selection repair failed: expected {target}, shows "
                f"{repaired if repaired is not None else 'nothing readable'}")
        return False
    log.log(f"Wall selection repaired and verified: {repaired}")
    return True


def _cancel_upgrade_confirm():
    """Close the multi-wall confirmation after a failed total-price check.

    A saved Cancel point is preferred.  Older profiles only have the Okay
    point; both buttons share the same row, so mirror Okay across the centre of
    the game area as a safe fallback.
    """
    pts = config.get("points") or {}
    if CANCEL_POINT in pts:
        mouse.click_point(CANCEL_POINT)
        return True
    region = config.get("game_region")
    okay = pts.get(OKAY_POINT)
    if not region or not okay:
        return False
    gx, gy, gw, gh = region
    okay_x, okay_y = points.to_screen(okay["rel"], region)
    cancel_x = round(gx + gw - (okay_x - gx))
    mouse.click_xy(cancel_x, okay_y)
    return True


def _press(name, wait, stop=None, check=True):
    """Click a point; if a snip is assigned to it, that snip must be on screen first (unless check=False)."""
    pts = config.get("points") or {}
    if name not in pts:
        raise WallError(f"missing: click point '{name}'")
    if not verify.click(name, lambda: _check(stop), timeout=5.0, snip=None if check else False):
        raise WallError(f"'{verify.snip_of(name)}' not on screen - stopped before clicking {name}")
    time.sleep(wait)


def _single_confirm_shows(stop, wait=3.0):
    """After pressing Upgrade: True when the one-wall window (green CONFIRM) shows. False when the usual Okay window
    shows, or when nothing known appears (the old way then decides)."""
    if SINGLE_SNIP not in snips.load_all():
        return False
    end = time.time() + wait
    while time.time() < end:
        _check(stop)
        seen, _score = detect.find_first((SINGLE_SNIP, OKAY_POINT))
        if seen == SINGLE_SNIP:
            return True
        if seen == OKAY_POINT:
            return False
        time.sleep(0.15)
    return False


def upgrade_cheapest(amount, stop=None, show=None, resource="gold"):
    """Find walls, pick the cheapest, upgrade as many as `amount` of `resource` ("gold"/"elixir")
    pays for. Returns walls upgraded. show(found, best) is called once the walls are read."""
    last_upgrade.update(count=0, spent=0, price=None, resource=resource)
    keep = KEEP[resource]
    spendable = max(0, amount - keep)
    reused = False

    # A completed Gold upgrade can reorder the list or move the wall row.
    # Its saved coordinates must never be reused for the first Elixir upgrade.
    if resource == "elixir" and _wall_cache and _wall_cache.get("resource") != "elixir":
        reset_upgrade_cache()
        log.log("Gold wall result cleared - searching again for Elixir walls")

    # Within one resource pass, a remaining on-screen tier may still be reused.
    # Crossing from Gold to Elixir always performs a fresh wall search above.
    if resource == "elixir" and _wall_cache:
        price = _wall_cache["wall"].get("price")
        affordable = min(spendable // price, MAX_WALLS_PER_UPGRADE) if price else 0
        remaining = _wall_cache["remaining"]
        if remaining > 0:
            best = dict(_wall_cache["wall"])
            best["count"] = remaining
            best["label"] = f"Wall x{remaining}"
            found = [best]
            reused = True
            suffix = ("enough for this Elixir pass" if affordable <= remaining
                      else "use this tier first, then scan the next tier")
            log.log(f"Reusing Gold wall scan: {remaining} wall(s) remain at {price:,} - {suffix}")
        else:
            log.log("Cached Gold wall tier is exhausted - scanning the next tier")
            found = find_walls(stop)
            best = cheapest(found)
    else:
        found = find_walls(stop)
        best = cheapest(found)
    _check(stop)
    if not best or (best.get("price") or 0) < 1000:
        log.log("No wall with a readable price - no upgrade")
        return 0
    price = best["price"]
    n = min(best["count"] or 1, spendable // price, MAX_WALLS_PER_UPGRADE)
    if not reused:
        _cache_wall(best, resource)
    if show and found:
        show(found, best, {"resource": resource, "count": n, "unit_price": price, "total": price * n})
    log.log(f"Cheapest: {best['label']} at {price:,} · my {resource} {amount:,}"
            + (f" (keeping {keep:,})" if keep else "") + f" -> upgrade {n}")
    if n < 1:
        log.log(f"Not enough {resource} for one wall")
        return 0
    _check(stop)
    if reused:
        x, y, w, h = best["box"]
        mouse.click_xy(x + w / 2, y + h / 2)
        log.log(f"Clicking cached wall row ({best['label']})")
    elif not click_wall(best):
        return 0
    time.sleep(1.0)
    _check(stop)

    if not _set_wall_selection_count(n, price, resource, stop, available=best.get("count")):
        _invalidate_upgrade_cache()
        return 0
    _check(stop)
    compact = best.get("count") is not None and best["count"] <= 10
    pay_spot = _find_pay_button(resource, compact=compact)
    ok, why = (True, "") if pay_spot else currency_ok(resource)     # not found by picture: the old fixed spot
    if not ok:     # e.g. only one button showed up and it is the other currency
        log.log(f"Not pressing Upgrade: {why}")
        _invalidate_upgrade_cache()
        return 0
    log.log(f"Upgrading {n} wall(s) with {resource} ({price * n:,})")
    if pay_spot:
        mouse.click_xy(*pay_spot)
        time.sleep(0.15)   # confirmation detection below supplies the real wait
    else:
        # currency_ok just verified the relocated coin/drop icon; the old fixed-position image snip is stale.
        _press(PAY_POINT[resource], 0.15, stop, check=False)
    _check(stop)
    if _single_confirm_shows(stop):          # one wall: Confirm upgrades it at once
        if n != 1:
            log.log(f"Expected {n} walls but the single-wall Confirm appeared - not confirming")
            if _cancel_upgrade_confirm():
                log.log("Pressed Cancel")
            _invalidate_upgrade_cache()
            return 0
        log.log("One wall: pressing Confirm")
        _press(SINGLE_POINT, 1.5, stop)
        log.log(f"Upgraded {n} wall(s) with {resource}")
        _spend_cached_walls(best, n)
        stats.walls_upgraded(n, resource, price * n)
        history.wall_upgraded(n, resource, price)
        last_upgrade.update(count=n, spent=price * n, price=price, resource=resource)
        return n
    # the confirm window shows the total: it must be exactly price x walls before pressing Okay
    total = _wait_confirm_price(price * n, stop)
    if total != price * n:
        log.log(f"Confirm price check failed: expected {price * n:,}, shows "
                f"{f'{total:,}' if total is not None else 'nothing readable'} - not pressing Okay")
        if _cancel_upgrade_confirm():
            log.log("Pressed Cancel")
        else:
            log.log(f"No '{CANCEL_POINT}' or Okay reference point - the confirm window stays open")
        _invalidate_upgrade_cache()
        return 0
    log.log(f"Confirm price OK ({total:,})")
    confirmed_resource = read_confirm_resource()
    if confirmed_resource != resource:
        shown = confirmed_resource or "nothing readable"
        log.log(f"Confirm resource check failed: expected {resource}, shows {shown} - not pressing Okay")
        if _cancel_upgrade_confirm():
            log.log("Pressed Cancel")
        else:
            log.log(f"No '{CANCEL_POINT}' or Okay reference point - the confirm window stays open")
        _invalidate_upgrade_cache()
        return 0
    log.log(f"Confirm resource OK ({confirmed_resource.title()})")
    _press(OKAY_POINT, 1.0, stop)
    log.log(f"Upgraded {n} wall(s) with {resource}")
    _spend_cached_walls(best, n)
    stats.walls_upgraded(n, resource, price * n)
    history.wall_upgraded(n, resource, price)
    last_upgrade.update(count=n, spent=price * n, price=price, resource=resource)
    return n


def upgrade_affordable(amount, stop=None, show=None, resource="gold"):
    """Spend this resource across consecutive affordable wall-price tiers.

    Each confirmation remains capped by ``MAX_WALLS_PER_UPGRADE``. After a
    tier is exhausted, the remaining resource is carried into another scan so
    (for example) one 100k wall can be followed by nine 200k walls.
    """
    remaining = amount
    upgraded = 0
    for _ in range(20):                 # defensive bound; real villages have far fewer tiers
        n = upgrade_cheapest(remaining, stop, show=show, resource=resource)
        if n < 1:
            break
        spent = int(last_upgrade.get("spent") or 0)
        price = int(last_upgrade.get("price") or 0)
        if spent <= 0 or spent > remaining:
            log.log("Wall resource accounting became uncertain - stopping this resource")
            break
        remaining -= spent
        upgraded += n
        # Cost Min means the next tier cannot be cheaper than the one just
        # bought. Avoid another expensive list scan when even that price is no
        # longer affordable (while still preserving the 100k Gold reserve).
        if remaining - KEEP[resource] < price:
            break
        time.sleep(0.2)
    return upgraded
