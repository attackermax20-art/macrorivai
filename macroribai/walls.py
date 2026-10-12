"""Wall search in the builder's Recommended Upgrades list.

Opens the list (click point 'recommended_upgrades'), reads it with OCR and looks for rows
whose name starts with "Wall". If none are visible it scrolls down and reads again, until
walls are found or the list stops moving (end of list).
"""
import os
import re
import time

import cv2
import numpy as np
from . import config, detect, device, digits, history, log, loot, mouse, points, snips, stats, verify, vision

LIST_SNIP = "recommended_upgrades"     # snip = the list area
OPEN_POINT = "recommended_upgrades"    # click point = the builder icon that opens the list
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
    """Right part of the list on the same line as the name: currency icon + price. Returns (band, x0, y0)."""
    _, ny, _, nh = name_box
    cy, half = ny + nh / 2, nh * 0.95
    y0, y1 = max(0, int(cy - half)), min(img.shape[0], int(cy + half))
    x0 = int(img.shape[1] * 0.55)
    return img[y0:y1, x0:], x0, y0


def _ocr_price(band):
    """(price, (x, y, w, h) in band) via OCR (digits only), or (None, None)."""
    big = cv2.resize(band, None, fx=2, fy=2, interpolation=cv2.INTER_CUBIC)
    res = vision.reader().readtext(big, detail=1, paragraph=False, allowlist="0123456789 ")
    best = None
    for quad, text, _conf in res:
        d = re.sub(r"\D", "", text)
        if len(d) >= 4 and (best is None or len(d) > len(best[0])):
            xs, ys = [p[0] / 2 for p in quad], [p[1] / 2 for p in quad]
            best = (d, (int(min(xs)), int(min(ys)), int(max(xs) - min(xs)), int(max(ys) - min(ys))))
    return (int(best[0]), best[1]) if best else (None, None)


def read_price(img, name_box, with_box=False):
    """(price or None, "gold" | "elixir" | "dark" | None) for the row whose name is at name_box.
    with_box=True adds the price's (x, y, w, h) inside img (or None)."""
    band, bx, by = _price_band(img, name_box)
    if band.size == 0:
        return (None, None, None) if with_box else (None, None)
    mask, pos = loot._digit_mask(band, red=True)
    price = pbox = None
    if pos:
        value, confident = digits.read(mask, min_score=PRICE_MIN_SCORE)
        if confident and value >= 1000:      # list prices are never below 1 000
            price = value
            ys, xs = np.where(mask > 0)
            pbox = (bx + int(xs.min()), by + int(ys.min()), int(xs.max() - xs.min()), int(ys.max() - ys.min()))
    if price is None:                         # busy background or unsure: OCR the band, digits only
        price, ob = _ocr_price(band)
        if ob:
            pbox = (bx + ob[0], by + ob[1], ob[2], ob[3])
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
    x1 = min(int(img.shape[1] * 0.52), x + w + 12)               # never into the price column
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
        if count:
            label = f"Wall x{count}"
        price, currency, pb = read_price(img, b, with_box=True)
        out.append({"label": label, "count": int(label[6:]) if label[6:].isdigit() else None,
                    "price": price, "currency": currency,
                    "box": (box[0] + b[0], box[1] + b[1], b[2], b[3]),
                    "price_box": (box[0] + pb[0], box[1] + pb[1], pb[2], pb[3]) if pb else None})
    return out


REVEAL_MARGIN = 12      # px kept between the top found wall and the top of the list


def reveal_more(box, found, rows=None):
    """Scroll a little so rows below come into view, but never past the first wall we found.
    Returns the walls on screen afterwards (with fresh positions), or `found` if no room to scroll."""
    top_gap = min(w["box"][1] for w in found) - box[1] - REVEAL_MARGIN
    px = min(top_gap, box[3] * 0.45)
    if px < box[3] * 0.08:            # the walls are already at the top: nothing to gain
        return found
    log.log("Walls found - scrolling a bit to see more below")
    if not scroll_down(box, px, rows):
        return found
    time.sleep(0.6)
    again = walls_in(grab_list(box), box)
    return again if len(again) >= len(found) else found


last_search = {"no_walls": False}


def find_walls(stop=None):
    """Open the list and search it. Returns the Wall rows (may be []):
    [{"label": "Wall x41", "count": 41, "price": 5000000, "currency": "elixir", "box": (x, y, w, h) screen}]
    last_search["no_walls"] is True afterwards when the whole list was read and had no walls.
    """
    last_search["no_walls"] = False
    point = points.for_snip(LIST_SNIP) or (OPEN_POINT if OPEN_POINT in (config.get("points") or {}) else None)
    if not point:
        raise WallError(f"missing: click point '{OPEN_POINT}' (the builder icon)")
    box = list_box()
    if list_open(read_rows(grab_list(box)), box[2]):
        log.log("Recommended Upgrades already open")   # clicking the icon again would close it
    else:
        log.log("Opening Recommended Upgrades")
        # the list snip only appears after this click; reading the list below is the check
        verify.click(point, lambda: _check(stop), snip=False)
        time.sleep(1.2)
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
            return reveal_more(box, walls, name_rows(rows, img.shape[1]))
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


def cheapest(found):
    """The wall row with the lowest price (top-most on a tie), or None if no price was read."""
    priced = [w for w in found if w["price"] is not None]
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


COUNT_POINT = "upgrade_wall_count"     # each press adds one more wall to the upgrade
PRICE_SNIP = "wall_price"              # where the upgrade price shows after selecting
PRICE_MIN_SCORE = 0.70                 # prices: trust the digit templates a bit sooner (group check still applies)
PAY_SNIP = {"gold": "upgrade_using_gold", "elixir": "upgrade_using_elixir"}
GOLD_POINT = "upgrade_using_gold"
ELIXIR_POINT = "upgrade_using_elixir"
PAY_POINT = {"gold": GOLD_POINT, "elixir": ELIXIR_POINT}
KEEP = {"gold": 50_000, "elixir": 0}   # gold left over so the next attack can still start
OKAY_POINT = "okay_upgrade"
SINGLE_SNIP = "wall_confirm_single"   # ONE wall left: its own window 'Upgrade Wall to Level N?' with a green CONFIRM
SINGLE_POINT = "wall_confirm_single"  # (gold or elixir look the same; Confirm upgrades at once, no Okay window after it)


def price_is_red(img):
    """True when the price digits are red/salmon (the game's way of saying: not enough resources)."""
    hsv = cv2.cvtColor(img, cv2.COLOR_BGR2HSV)
    red = cv2.inRange(hsv, (0, 60, 150), (12, 255, 255)) | cv2.inRange(hsv, (165, 60, 150), (180, 255, 255))
    return float(red.mean()) / 255 > 0.08      # the box background is white, so judge by share of red


CONFIRM_SNIP = "new_wall_price_check"    # total price in the confirm window (dark digits, no spaces)
CANCEL_POINT = "cancel_upgrade"          # Cancel button of that window (used when the total is wrong)


def read_confirm_price():
    """Total in the confirm window ("...upgrade the selected Walls for 20000000 Gold?").
    The whole line is read (the number moves with its length); the part between "for" and
    "Gold/Elixir" is taken, look-alike letters fixed (O->0, l->1). Two reads must agree, else None."""
    region = config.get("game_region")
    info = snips.load_all().get(CONFIRM_SNIP)
    if not region or not info:
        raise WallError(f"missing: snip '{CONFIRM_SNIP}'")
    x, y, w, h = snips.to_screen(info["images"][0]["rel"], region)
    gx, gy, gw, gh = region
    pad = int(h * 0.3)
    line = device.grab((gx + int(gw * 0.25), y - pad, gx + int(gw * 0.75), y + h + pad))
    gray = cv2.cvtColor(np.array(line), cv2.COLOR_RGB2GRAY)
    reads = []
    for scale in (2, 3):
        big = cv2.resize(gray, None, fx=scale, fy=scale, interpolation=cv2.INTER_CUBIC)
        text = " ".join(vision.reader().readtext(big, detail=0, paragraph=True))
        m = re.search(r"for\s*(.+?)\s*(gold|elixir|dark|$)", text, re.I)
        digits_txt = re.sub(r"\D", "", m.group(1).translate(_LOOKALIKE)) if m else ""
        reads.append(int(digits_txt) if len(digits_txt) >= 3 else None)
    return reads[0] if reads[0] is not None and reads[0] == reads[1] else None


def price_box(resource="gold"):
    """Screen box of the upgrade price for `resource`. The 'wall_price' snip sits on the gold
    button's price; for elixir the same box is moved over to the elixir button."""
    region = config.get("game_region")
    all_s = snips.load_all()
    info = all_s.get(PRICE_SNIP)
    if not region or not info:
        raise WallError(f"missing: snip '{PRICE_SNIP}'")
    x, y, w, h = snips.to_screen(info["images"][0]["rel"], region)
    if resource != "gold" and all(n in all_s for n in PAY_SNIP.values()):
        gold_x = snips.to_screen(all_s[PAY_SNIP["gold"]]["images"][0]["rel"], region)[0]
        other_x = snips.to_screen(all_s[PAY_SNIP[resource]]["images"][0]["rel"], region)[0]
        x += other_x - gold_x
    return x, y, w, h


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


def currency_ok(resource, center=None):
    """The Gold and Elixir upgrade buttons look the same; only the price icon above them differs
    (yellow coin / pink drop). Check that colour just above the button we are about to press.
    Returns (ok, message)."""
    region = config.get("game_region")
    info = snips.load_all().get(PAY_SNIP[resource])
    if not region or not info:
        return True, "no button snip to check"          # nothing to compare with: as before
    x, y, w, h = snips.to_screen(info["images"][0]["rel"], region)
    if center:                                           # the button is somewhere else than where it was snipped
        x, y = int(center[0] - w / 2), int(center[1] - h / 2)
    # the icon sits at the button's top-right corner, next to the price
    top, bottom = max(region[1], int(y - h * 0.20)), int(y + h * 0.12)
    left, right = int(x + w * 0.72), int(x + w * 0.98)
    img = cv2.cvtColor(np.array(device.grab((left, top, right, bottom))), cv2.COLOR_RGB2BGR)
    hsv = cv2.cvtColor(img, cv2.COLOR_BGR2HSV).reshape(-1, 3)
    vivid = hsv[(hsv[:, 1] > 120) & (hsv[:, 2] > 140)]
    yellow = int(((vivid[:, 0] >= 15) & (vivid[:, 0] <= 40)).sum())
    pink = int(((vivid[:, 0] >= 130) & (vivid[:, 0] <= 170)).sum())
    want, other = (yellow, pink) if resource == "gold" else (pink, yellow)
    if want >= 20 and want > other * 2:
        return True, f"{resource} icon found"
    return False, f"{resource} icon not found above the button (yellow {yellow}, pink {pink})"


def _find_pay_button(resource):
    """The Upgrade button that pays with `resource`, wherever the row of buttons has put it: every button that looks
    like it is tried, the one whose price icon has the right colour (coin / drop) wins. Returns (x, y) or None."""
    snip = PAY_SNIP[resource]
    for _score, spot in detect.locate_snip_all(snip):
        if currency_ok(resource, spot)[0]:
            return spot
    return None


def _locate_count():
    """Where the 'Upgrade More' / 'Add Wall' button is right now (screen pixels), or None (then the fixed point is used)."""
    snip = verify.snip_of(COUNT_POINT)
    found = detect.locate_snip(snip) if snip else None
    return found[1] if found else None


def _press_count(spot, stop):
    """Press the count button where it was found, else at its click point. Never refuses."""
    if spot:
        mouse.click_xy(*spot)
    else:
        if COUNT_POINT not in (config.get("points") or {}):
            raise WallError(f"missing: click point '{COUNT_POINT}'")
        mouse.click_point(COUNT_POINT)
    time.sleep(0.6)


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
        if detect.find_snip(SINGLE_SNIP)[0]:
            return True
        if detect.find_snip(OKAY_POINT)[0]:
            return False
        time.sleep(0.3)
    return False


def upgrade_cheapest(amount, stop=None, show=None, resource="gold"):
    """Find walls, pick the cheapest, upgrade as many as `amount` of `resource` ("gold"/"elixir")
    pays for. Returns walls upgraded. show(found, best) is called once the walls are read."""
    found = find_walls(stop)
    best = cheapest(found)
    if show and found:
        show(found, best)
    _check(stop)
    if not best:
        log.log("No wall with a readable price - no upgrade")
        return 0
    price = best["price"]
    keep = KEEP[resource]
    n = min(best["count"] or 1, max(0, amount - keep) // price)
    log.log(f"Cheapest: {best['label']} at {price:,} · my {resource} {amount:,}"
            + (f" (keeping {keep:,})" if keep else "") + f" -> upgrade {n}")
    if n < 1:
        log.log(f"Not enough {resource} for one wall")
        return 0
    _check(stop)
    if not click_wall(best):
        return 0
    time.sleep(1.0)
    _check(stop)

    # add walls: one press per wall we can pay for (never more than the row has)
    spot = None
    for k in range(n):
        _check(stop)
        if k < 2:     # the row of buttons shifts after the first press (Upgrade More -> Add Wall): look again
            spot = _locate_count()
        _press_count(spot, stop)
    _check(stop)
    # the price over the Upgrade button is price x selected walls: when fewer than wanted are selected (a press that
    # did not register), add the missing ones, one press at a time
    for _ in range(n):
        try:
            shown = read_upgrade_price(resource=resource)
        except WallError:
            break
        if not shown or shown >= price * n:
            break
        have = max(1, round(shown / price))
        if have >= n:
            break
        log.log(f"Only {have} of {n} wall(s) selected - adding one more")
        _press_count(_locate_count(), stop)
        _check(stop)
    pay_spot = _find_pay_button(resource)
    ok, why = (True, "") if pay_spot else currency_ok(resource)     # not found by picture: the old fixed spot
    if not ok:     # e.g. only one button showed up and it is the other currency
        log.log(f"Not pressing Upgrade: {why}")
        return 0
    log.log(f"Upgrading {n} wall(s) with {resource} ({price * n:,})")
    if pay_spot:
        mouse.click_xy(*pay_spot)
        time.sleep(1.2)
    else:
        _press(PAY_POINT[resource], 1.2, stop)
    _check(stop)
    if _single_confirm_shows(stop):          # one wall: Confirm upgrades it at once
        log.log("One wall: pressing Confirm")
        _press(SINGLE_POINT, 1.5, stop)
        log.log(f"Upgraded {n} wall(s) with {resource}")
        stats.walls_upgraded(n, resource, price * n)
        history.wall_upgraded(n, resource, price)
        return n
    # the confirm window shows the total: it must be exactly price x walls before pressing Okay
    total = read_confirm_price()
    if not config.get("wall_confirm_check"):   # check switched off for now: only note what was read
        log.log(f"Confirm total read: {f'{total:,}' if total is not None else 'nothing'} "
                f"(expected {price * n:,}) - check is off, pressing Okay")
        _press(OKAY_POINT, 1.0, stop)
        if total and total % price == 0 and 0 < total // price < n:      # fewer walls were selected than planned
            n = total // price
            log.log(f"Only {n} wall(s) were selected")
        log.log(f"Upgraded {n} wall(s) with {resource}")
        stats.walls_upgraded(n, resource, price * n)
        history.wall_upgraded(n, resource, price)
        return n
    if total != price * n:
        log.log(f"Confirm price check failed: expected {price * n:,}, shows "
                f"{f'{total:,}' if total is not None else 'nothing readable'} - not pressing Okay")
        if CANCEL_POINT in (config.get("points") or {}):
            mouse.click_point(CANCEL_POINT)
            log.log("Pressed Cancel")
        else:
            log.log(f"No '{CANCEL_POINT}' click point - the confirm window stays open")
        return 0
    log.log(f"Confirm price OK ({total:,})")
    _press(OKAY_POINT, 1.0, stop)
    log.log(f"Upgraded {n} wall(s) with {resource}")
    stats.walls_upgraded(n, resource, price * n)
    history.wall_upgraded(n, resource, price)
    return n
