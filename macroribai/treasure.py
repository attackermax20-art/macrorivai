"""Treasure Hunt & Battle Bake chest helper (Settings > Automation). Works with events and without them.

Supports both classic Treasure Hunt (Claim Reward -> tap chest -> Continue) and updated chest/lunchbox
screens (e.g. rolling-pin 'Tap!' boxes and shifted 'Continue' reward screens). Nothing runs unless
one of those screens is actually visible, so with the event over (or the switch OFF) normal play is unchanged.
"""
import os
import re
import time

import cv2
import numpy as np

from . import config, detect, device, history, log, mouse, points, snips, verify, vision

CLAIM_SNIP = "Treasure_claim"            # the green 'Claim Reward' button of the result screen
CONTINUE_SNIP = "Treasure_continue"      # the green 'Continue' button of the item screen
CLAIM_POINT = "Treasure_claim"           # click points (same names), chest falls back to center when unset
CONTINUE_POINT = "Treasure_continue"
CHEST_POINT = "Treasure_chest"
STAGES = ("treasure_claim", "treasure_tap", "treasure_continue")
CHEST_WAIT = 1.0          # seconds for the chest screen to come up after Claim Reward
TAP_EVERY = 0.16          # rapid interval between chest hits so all 4+ hits land quickly
LAST_TAP_WAIT = 0.45      # brief settle after the initial burst before checking Continue
EXTRA_TAP_WAIT = 0.22     # rapid follow-up interval until Continue appears
TAPS = 4                  # make four rapid initial hits before checking Continue
EXTRA_TAPS = 18           # keep tapping rapidly (up to ~4s) until Continue appears
MORE_ITEMS = 3            # a reward screen can be followed by another one
CHEST_CENTER_REL = (0.49, 0.46)          # fallback chest/box center if Treasure_chest click point is unset
BUTTON_BAND_REL = (0.25, 0.65, 0.75, 0.98)
BAND_SCALE_MULTS = (1.0, 1.08, 0.92, 1.15)


def ready():
    """Switch ON and at least one Treasure snip saved (event screens are then part of screen detection)."""
    if not config.get("treasure_enabled") or config.get("game_region") is None:
        return False
    have = snips.load_all()
    return CLAIM_SNIP in have or CONTINUE_SNIP in have


def find_continue_button(region=None):
    """Locate a green 'Continue' button in the lower-center band via color mask + OCR fallback."""
    region = region or device.current_region()
    if not region:
        return None
    gx, gy, gw, gh = region
    x0, y0 = gx + int(gw * 0.36), gy + int(gh * 0.78)
    x1, y1 = gx + int(gw * 0.64), gy + int(gh * 0.95)
    roi_img = device.grab((x0, y0, x1, y1))
    if roi_img is None:
        return None
    roi = cv2.cvtColor(np.array(roi_img), cv2.COLOR_RGB2BGR)
    hsv = cv2.cvtColor(roi, cv2.COLOR_BGR2HSV)
    gmask = (hsv[:, :, 0] >= 35) & (hsv[:, :, 0] <= 85) & (hsv[:, :, 1] >= 120) & (hsv[:, :, 2] >= 120)
    if float(gmask.mean()) < 0.04:
        return None
    ys, xs = np.where(gmask)
    bx0, bx1 = int(xs.min()), int(xs.max())
    by0, by1 = int(ys.min()), int(ys.max())
    if (bx1 - bx0 + 1) < int(gw * 0.06) or (by1 - by0 + 1) < int(gh * 0.025):
        return None
    btn_crop = roi[by0:by1 + 1, bx0:bx1 + 1]
    txt = (vision.read_text(btn_crop) or "").strip()
    if not re.search(r"c[o0]n[tf][il1]nue", txt, re.I):
        return None
    return (int(x0 + (bx0 + bx1) / 2), int(y0 + (by0 + by1) / 2))


def _locate_button(snip_name, threshold=detect.MATCH_THRESHOLD):
    """Return screen (cx, cy) of `snip_name`, checking saved spot first then wider lower-center band."""
    info = snips.load_all().get(snip_name)
    region = device.current_region()
    if not region:
        return None
    if info:
        found, _score, _file, box = detect.find_snip_match(snip_name, threshold)
        if found and box:
            return (box[0] + box[2] // 2, box[1] + box[3] // 2)
        gx, gy, gw, gh = region
        x0, y0 = gx + int(gw * BUTTON_BAND_REL[0]), gy + int(gh * BUTTON_BAND_REL[1])
        x1, y1 = gx + int(gw * BUTTON_BAND_REL[2]), gy + int(gh * BUTTON_BAND_REL[3])
        band_img = device.grab((x0, y0, x1, y1))
        if band_img is not None:
            band = cv2.cvtColor(np.array(band_img), cv2.COLOR_RGB2BGR)
            best = None
            for im in info["images"]:
                path = os.path.join(snips.SNIP_DIR, im["file"])
                try:
                    tpl = detect._load(path)
                except OSError:
                    continue
                base_w = im["base"][0]
                for mul in BAND_SCALE_MULTS:
                    scale = (gw / base_w) * mul
                    tw, th = max(8, int(tpl.shape[1] * scale)), max(8, int(tpl.shape[0] * scale))
                    if band.shape[0] < th or band.shape[1] < tw:
                        continue
                    resized = tpl if abs(scale - 1.0) <= 0.01 else cv2.resize(
                        tpl, (tw, th), interpolation=cv2.INTER_AREA if scale < 1 else cv2.INTER_CUBIC)
                    _min, score, _min_loc, loc = cv2.minMaxLoc(cv2.matchTemplate(band, resized, cv2.TM_CCOEFF_NORMED))
                    score = float(score)
                    if score >= threshold and (best is None or score > best[0]):
                        best = (score, (x0 + loc[0] + tw // 2, y0 + loc[1] + th // 2))
            if best:
                return best[1]
    if snip_name == CONTINUE_SNIP:
        return find_continue_button(region)
    return None


def claim_visible():
    return ready() and _locate_button(CLAIM_SNIP) is not None


def continue_visible():
    return ready() and _locate_button(CONTINUE_SNIP) is not None


def _chest_table_visible(gx, gy, gw, gh):
    """Fallback for Battle Bake's lunchbox or Treasure Hunt wooden chest table when 'Tap!' fades or blinks."""
    chest_img = device.grab((gx + int(gw * 0.36), gy + int(gh * 0.25), gx + int(gw * 0.62), gy + int(gh * 0.62)))
    tray_img = device.grab((gx + int(gw * 0.36), gy + int(gh * 0.78), gx + int(gw * 0.64), gy + int(gh * 0.90)))
    if chest_img is None or tray_img is None:
        return False
    chest_hsv = cv2.cvtColor(np.array(chest_img), cv2.COLOR_RGB2HSV)
    red_frac = float((((chest_hsv[:, :, 0] <= 12) | (chest_hsv[:, :, 0] >= 170))
                      & (chest_hsv[:, :, 1] >= 120) & (chest_hsv[:, :, 2] >= 90)).mean())
    wood_frac = float(((chest_hsv[:, :, 0] >= 8) & (chest_hsv[:, :, 0] <= 26)
                       & (chest_hsv[:, :, 1] >= 55) & (chest_hsv[:, :, 2] >= 60)).mean())
    if red_frac < 0.20 and wood_frac < 0.15:
        return False
    tray_hsv = cv2.cvtColor(np.array(tray_img), cv2.COLOR_RGB2HSV)
    btn_frac = float(((tray_hsv[:, :, 0] >= 35) & (tray_hsv[:, :, 0] <= 125)
                      & (tray_hsv[:, :, 1] >= 100) & (tray_hsv[:, :, 2] >= 100)).mean())
    if btn_frac >= 0.05:
        return False
    th, tw = tray_hsv.shape[:2]
    inner = tray_hsv[int(th * 0.15):int(th * 0.86), int(tw * 0.05):int(tw * 0.95)]
    if inner.size == 0:
        return False
    if red_frac >= 0.20:
        pins = ((inner[:, :, 0] >= 15) & (inner[:, :, 0] <= 35)
                & (inner[:, :, 1] >= 120) & (inner[:, :, 2] >= 140))
        n, _labels, stats, _ = cv2.connectedComponentsWithStats(pins.astype(np.uint8))
        min_area = max(12, int(inner.shape[0] * inner.shape[1] * 0.015))
        if any(int(stats[i][4]) >= min_area for i in range(1, n)):
            return True
    dark_bg = float((tray_hsv[:, :, 2] <= 75).mean())
    if dark_bg >= 0.35:
        silver = (inner[:, :, 1] <= 65) & (inner[:, :, 2] >= 150)
        n, _labels, stats, _ = cv2.connectedComponentsWithStats(silver.astype(np.uint8))
        min_head = max(20, int(inner.shape[0] * inner.shape[1] * 0.004))
        heads = sum(1 for i in range(1, n) if int(stats[i][4]) >= min_head)
        if heads >= 3:
            return True
    return False


def tap_visible():
    """True when the darkened 'Tap!' chest/lunchbox opening screen is on screen."""
    if not ready():
        return False
    region = device.current_region()
    if not region:
        return False
    gx, gy, gw, gh = region
    # Fast vignette guard: both upper corners are dark (< 95) on the chest table, skipping clouds/daylight screens.
    for rx0, rx1 in ((0.04, 0.18), (0.82, 0.96)):
        corner = device.grab((gx + int(gw * rx0), gy + int(gh * 0.05), gx + int(gw * rx1), gy + int(gh * 0.18)))
        if corner is None or float(np.array(corner).mean()) >= 95.0:
            return False
    header = device.grab((gx + int(gw * 0.36), gy + int(gh * 0.08), gx + int(gw * 0.64), gy + int(gh * 0.28)))
    if header is None:
        return False
    crop = cv2.cvtColor(np.array(header), cv2.COLOR_RGB2BGR)
    text = (vision.read_text(crop) or "").strip().lower()
    if re.fullmatch(r"[t7]ap[\s!1|il.,:'`\-]*", text):
        return True
    raw = " ".join(r[1] for r in vision.reader().readtext(crop, detail=1, paragraph=False)).strip().lower()
    if re.fullmatch(r"[t7]ap[\s!1|il.,:'`\-]*", raw):
        return True
    return _chest_table_visible(gx, gy, gw, gh)


def _tap_chest_once():
    """Tap the saved chest click point, falling back to the centered box/chest when unconfigured."""
    region = device.current_region()
    if points.for_snip(CHEST_POINT) or (config.get("points") or {}).get(CHEST_POINT):
        mouse.click_point(CHEST_POINT)
    elif region:
        gx, gy, gw, gh = region
        mouse.click_xy(gx + gw * CHEST_CENTER_REL[0], gy + gh * CHEST_CENTER_REL[1])


def _wait(seconds, check):
    """Responsive wait: keep honoring Stop/Pause while an animation is playing."""
    end = time.time() + seconds
    while time.time() < end:
        check()
        time.sleep(min(0.1, max(0.0, end - time.time())))


def _continue(check):
    """Click 'Continue' while it is on the screen (more than one item can come). Returns how many were clicked."""
    clicked = 0
    for _i in range(MORE_ITEMS):
        end = time.time() + (6.0 if clicked == 0 else 2.5)
        spot = None
        while time.time() < end:
            check()
            spot = _locate_button(CONTINUE_SNIP)
            if spot:
                break
            time.sleep(0.15)
        if not spot:
            break
        mouse.click_xy(*spot)
        clicked += 1
        time.sleep(0.5)
    return clicked


def _open_chest_and_collect(check):
    """Tap the chest/box rapidly until the reward screen opens, then click Continue. Returns tap count or 0."""
    taps = 0
    # Rapid burst of hits spaced by TAP_EVERY, then check Continue and keep tapping until it appears.
    for i in range(TAPS):
        check()
        _tap_chest_once()
        taps += 1
        _wait(LAST_TAP_WAIT if i == TAPS - 1 else TAP_EVERY, check)

    extra = 0
    spot = _locate_button(CONTINUE_SNIP)
    while spot is None and extra < EXTRA_TAPS:
        check()
        _tap_chest_once()
        taps += 1
        extra += 1
        _wait(EXTRA_TAP_WAIT, check)
        spot = _locate_button(CONTINUE_SNIP)

    if spot is None or not _continue(check):
        log.log("Treasure Hunt: the item screen (Continue) did not show")
        return 0
    return taps


def collect(check):
    """From the result screen: Claim Reward -> tap the chest until the item screen -> Continue. True when done."""
    log.log("Treasure Hunt: claiming the chest")
    claim_spot = _locate_button(CLAIM_SNIP)
    if claim_spot:
        check()
        mouse.click_xy(*claim_spot)
    elif not verify.click(CLAIM_POINT, check, label="Claim Reward", snip=CLAIM_SNIP):
        return False
    _wait(CHEST_WAIT, check)
    taps = _open_chest_and_collect(check)
    if not taps:
        return False
    log.log(f"Treasure Hunt: chest tapped {taps}x")
    history.event("🧰", "Treasure chest", "claimed")
    log.log("Treasure Hunt: chest claimed")
    return True


def tap_chest(check):
    """Already on the 'Tap!' chest/box screen: tap until opened, then click Continue."""
    log.log("Treasure Hunt: tapping the chest")
    taps = _open_chest_and_collect(check)
    if not taps:
        return False
    log.log(f"Treasure Hunt: chest tapped {taps}x")
    history.event("🧰", "Treasure chest", "claimed")
    log.log("Treasure Hunt: chest claimed")
    return True


def finish(check):
    """Started on the item screen (e.g. the bot was restarted there): just Continue."""
    if not _continue(check):
        return False
    log.log("Treasure Hunt: item collected")
    return True
