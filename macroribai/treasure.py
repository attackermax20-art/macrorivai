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
CHEST_WAIT = 2.0          # seconds for the chest screen to come up after Claim Reward
TAP_EVERY = 0.8           # interval between the first chest taps
LAST_TAP_WAIT = 2.0       # the opening animation starts on the final required hit
TAPS = 4                  # make four initial hits before looking for Continue
EXTRA_TAPS = 8            # if it is not open yet, retry one hit at a time (bounded for safety)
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


def _locate_button(snip_name, threshold=detect.MATCH_THRESHOLD):
    """Return screen (cx, cy) of `snip_name`, checking saved spot first then wider lower-center band."""
    info = snips.load_all().get(snip_name)
    region = device.current_region()
    if not info or not region:
        return None
    found, _score, _file, box = detect.find_snip_match(snip_name, threshold)
    if found and box:
        return (box[0] + box[2] // 2, box[1] + box[3] // 2)
    gx, gy, gw, gh = region
    x0, y0 = gx + int(gw * BUTTON_BAND_REL[0]), gy + int(gh * BUTTON_BAND_REL[1])
    x1, y1 = gx + int(gw * BUTTON_BAND_REL[2]), gy + int(gh * BUTTON_BAND_REL[3])
    band_img = device.grab((x0, y0, x1, y1))
    if band_img is None:
        return None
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
    return best[1] if best else None


def claim_visible():
    return ready() and _locate_button(CLAIM_SNIP) is not None


def continue_visible():
    return ready() and _locate_button(CONTINUE_SNIP) is not None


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
    return bool(re.fullmatch(r"[t7]ap[\s!1|il.,:'`\-]*", raw))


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
            time.sleep(0.3)
        if not spot:
            break
        mouse.click_xy(*spot)
        clicked += 1
        time.sleep(1.2)
    return clicked


def _open_chest_and_collect(check):
    """Tap the chest/box until the reward screen opens, then click Continue. Returns tap count or 0."""
    taps = 0
    # Four initial hits spaced by 0.8 s, then wait 2.0 s for the opening animation.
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
        _wait(LAST_TAP_WAIT, check)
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
