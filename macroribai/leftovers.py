"""Deploy leftover troops after the recorded attack (event helper, Settings > Update).

Reward troops are added at the FRONT of the troop bar, which shifts every card and makes the
recording tap the wrong slots. So after the recording, look at the bar: a coloured card still has
something to deploy, a grey card is used up, a green (map) slot is empty. Each coloured card is
tapped and then held down on the deploy spot the recording used first.
"""
import ctypes
import time

import cv2
import numpy as np
from PIL import ImageGrab

from . import attacks, config, log, mouse, snips

BAR_SNIP = "troop_bar"
SLOTS = 11            # card slots across the bar
HOLD = 2.0            # seconds to hold on the deploy spot per try
TRIES = 3             # holds per card before giving up on it
_u = ctypes.windll.user32


def bar_box():
    region = config.get("game_region")
    info = snips.load_all().get(BAR_SNIP)
    if not region or not info:
        return None
    return snips.to_screen(info["images"][0]["rel"], region)


def slot_state(crop):
    """'ready' (coloured card), 'used' (grey card) or 'empty' (map showing through)."""
    hsv = cv2.cvtColor(crop, cv2.COLOR_BGR2HSV)
    green = ((hsv[..., 0] > 35) & (hsv[..., 0] < 85) & (hsv[..., 1] > 60)).mean()
    if green > 0.3:
        return "empty"
    return "ready" if hsv[..., 1].mean() > 70 else "used"


def scan(box=None):
    """[(slot index, (x, y) screen centre, state)] left to right."""
    box = box or bar_box()
    x, y, w, h = box
    img = cv2.cvtColor(np.array(ImageGrab.grab((x, y, x + w, y + h))), cv2.COLOR_RGB2BGR)
    out = []
    for i in range(SLOTS):
        cx = int(w * (i + 0.5) / SLOTS)
        half = max(4, int(w / SLOTS * 0.33))
        crop = img[int(h * 0.1):int(h * 0.9), max(0, cx - half):cx + half]
        out.append((i, (x + cx, y + h // 2), slot_state(crop)))
    return out


def deploy_spot(folder):
    """First place the recording tapped outside the troop bar (camera drags are skipped)."""
    atk = attacks.load(folder) if folder else None
    region = config.get("game_region")
    info = snips.load_all().get(BAR_SNIP)
    if not atk or not region or not info:
        return None
    bar_top = info["images"][0]["rel"][1]
    down = None
    for e in atk["events"]:
        if e.get("pressed") is True:
            down = e
        elif e.get("pressed") is False and down:
            moved = abs(e["rx"] - down["rx"]) + abs(e["ry"] - down["ry"])
            if moved < 0.02 and down["ry"] < bar_top - 0.02:
                gx, gy, gw, gh = region
                return int(gx + down["rx"] * gw), int(gy + down["ry"] * gh)
            down = None
    return None


def _hold(x, y, seconds, check):
    _u.SetCursorPos(int(x), int(y))
    time.sleep(0.05)
    _u.mouse_event(0x0002, 0, 0, 0, 0)          # left down
    try:
        end = time.time() + seconds
        while time.time() < end:
            check()
            time.sleep(0.05)
    finally:
        _u.mouse_event(0x0004, 0, 0, 0, 0)      # always let go


def path_screen():
    """The recorded deploy path (Settings > Update) as screen points, or None."""
    rel = config.get("leftovers_path")
    region = config.get("game_region")
    if not rel or not region or len(rel) < 2:
        return None
    gx, gy, gw, gh = region
    return [(int(gx + rx * gw), int(gy + ry * gh)) for rx, ry in rel]


def _drag_path(pts, seconds, check):
    """Press at the start of the path, move along it over `seconds`, release (troops pour out)."""
    seg = [((ax, ay), (bx, by)) for (ax, ay), (bx, by) in zip(pts, pts[1:])]
    total = sum(abs(bx - ax) + abs(by - ay) for (ax, ay), (bx, by) in seg) or 1
    _u.SetCursorPos(*pts[0])
    time.sleep(0.05)
    _u.mouse_event(0x0002, 0, 0, 0, 0)          # left down
    try:
        for (ax, ay), (bx, by) in seg:
            dur = seconds * (abs(bx - ax) + abs(by - ay)) / total
            steps = max(1, int(dur / 0.02))
            for k in range(1, steps + 1):
                check()
                _u.SetCursorPos(int(ax + (bx - ax) * k / steps), int(ay + (by - ay) * k / steps))
                time.sleep(dur / steps)
    finally:
        _u.mouse_event(0x0004, 0, 0, 0, 0)      # always let go


def deploy_slots(slots, folder, check=None):
    """Deploy the given troop-bar slots (e.g. new reward cards) at the recording's first deploy spot:
    tap the card, hold on the spot, again until the card turns grey. Returns cards emptied."""
    check = check or (lambda: None)
    box = bar_box()
    spot = deploy_spot(folder)
    if not box or not spot:
        log.log("Reward troops: need the 'troop_bar' snip and a recorded attack")
        return 0
    done = 0
    for i in slots:
        for _try in range(TRIES + 2):
            check()
            state = scan(box)[i]
            if state[2] != "ready":                 # verify the card right before tapping it
                break
            mouse.click_xy(*state[1])
            time.sleep(0.2)
            _hold(*spot, HOLD, check)
        if scan(box)[i][2] != "ready":
            done += 1
    return done


def deploy(folder, check=None):
    """Deploy whatever is left in the troop bar. check() raises to stop / waits while paused.
    Returns the number of cards deployed."""
    check = check or (lambda: None)
    box = bar_box()
    path = path_screen()                 # your recorded drag path (fast for big troop counts)
    spot = None if path else deploy_spot(folder)
    if not box or not (path or spot):
        log.log("Leftovers: need the 'troop_bar' snip and a deploy path or recorded attack")
        return 0
    tries = int(config.get("leftovers_repeats") or TRIES) if path else TRIES
    ready = [s for s in scan(box) if s[2] == "ready"]
    if not ready:
        log.log("Leftovers: nothing left to deploy")
        return 0
    log.log(f"Leftovers: {len(ready)} card(s) still have troops - deploying")
    done = 0
    for i, centre, _ in ready:
        for _try in range(tries):
            check()
            if scan(box)[i][2] != "ready":      # verify the card right before tapping it
                break
            mouse.click_xy(*centre)
            time.sleep(0.2)
            if path:
                _drag_path(path, float(config.get("leftovers_drag_sec") or 1.5), check)
            else:
                _hold(*spot, HOLD, check)
        if scan(box)[i][2] != "ready":
            done += 1
    log.log(f"Leftovers: deployed {done} card(s)")
    return done
