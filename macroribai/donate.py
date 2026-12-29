"""Snip-free Clan Chat Auto Donate (Elixir / Dark Elixir only, never 1-Gem)."""
import time

import cv2
import numpy as np

from . import config, device, history, log, mouse

# Normalized coordinates inside Clash of Clans 16:9 game canvas (0.0 .. 1.0)
_OPEN_TAB_POS = (0.020, 0.445)       # '>' tab on far-left edge when Clan Chat is collapsed
_CLOSE_TAB_POS = (0.400, 0.445)      # '<' orange tab when Clan Chat is open
_CHAT_SCROLL_POS = (0.200, 0.480)    # center of Clan Chat message list
_POPUP_DISMISS_POS = (0.180, 0.140)  # inside Clan Chat header area to close Donation Resource

# Search regions (normalized)
_ORANGE_TAB_BOX = (0.365, 0.350, 0.650, 0.550)
_CLAN_TAB_Y = 0.305
_ORANGE_CLAN_MAX_X = 0.425
_DONATE_BTN_BOX = (0.220, 0.080, 0.365, 0.900)
_JUMP_ARROW_BOX = (0.315, 0.090, 0.365, 0.855)
_SCROLL_DOWN_BOX = (0.015, 0.740, 0.110, 0.880)
_MODAL_HEADER_BOX = (0.370, 0.050, 0.900, 0.170)
_MODAL_BODY_BOX = (0.380, 0.170, 0.890, 0.950)

# Donation Resource card grid (2 troop rows x 7 cols, 1 spell row x 7 cols)
# Strictly below y=0.22 so the top-right 1-Gem Quick Donate button (y < 0.19) is NEVER clicked.
_SLOT_ROWS = (
    ("troop", 0.305),
    ("troop", 0.465),
    ("spell", 0.675),
)
_SLOT_COLS_X = (0.435,) + tuple(0.422 + c * 0.068 for c in range(1, 7))


def _wait(seconds, check):
    end = time.time() + seconds
    while time.time() < end:
        check()
        time.sleep(min(0.1, max(0.0, end - time.time())))


def _grab_game_bgr(region=None, fresh=False):
    """Grab the full configured game canvas as (BGR ndarray, (gx, gy, gw, gh))."""
    try:
        reg = region or device.current_region()
    except (OSError, ValueError, RuntimeError, TypeError, device.DeviceError):
        reg = config.get("game_region")
    if not isinstance(reg, (list, tuple)) or len(reg) != 4:
        return None
    gx, gy, gw, gh = (int(v) for v in reg)
    if gw < 120 or gh < 80:
        return None
    box = (gx, gy, gx + gw, gy + gh)
    try:
        if fresh:
            try:
                raw = device.grab(box, fresh=True)
            except TypeError:
                raw = device.grab(box)
        else:
            raw = device.grab(box)
    except (OSError, ValueError, RuntimeError, TypeError, device.DeviceError):
        return None
    if raw is None:
        return None
    arr = np.array(raw)
    if arr.ndim != 3 or arr.shape[0] < 80 or arr.shape[1] < 120:
        return None
    return cv2.cvtColor(arr, cv2.COLOR_RGB2BGR), (gx, gy, gw, gh)


def _crop_norm(arr, box):
    h, w = arr.shape[:2]
    x0 = max(0, min(w - 1, int(round(box[0] * w))))
    y0 = max(0, min(h - 1, int(round(box[1] * h))))
    x1 = max(x0 + 1, min(w, int(round(box[2] * w))))
    y1 = max(y0 + 1, min(h, int(round(box[3] * h))))
    return arr[y0:y1, x0:x1]


def _click_norm(nx, ny, region):
    gx, gy, gw, gh = region
    px = gx + int(round(nx * gw))
    py = gy + int(round(ny * gh))
    mouse.click_xy(px, py)


def _find_orange_tab(bgr):
    """Return (cx, cy) of the orange '<' chat collapse tab if visible, else None."""
    if bgr is None or bgr.size == 0:
        return None
    h, w = bgr.shape[:2]
    x0 = int(round(_ORANGE_TAB_BOX[0] * w))
    y0 = int(round(_ORANGE_TAB_BOX[1] * h))
    x1 = int(round(_ORANGE_TAB_BOX[2] * w))
    y1 = int(round(_ORANGE_TAB_BOX[3] * h))
    hsv = cv2.cvtColor(bgr[y0:y1, x0:x1], cv2.COLOR_BGR2HSV)
    orange = ((hsv[:, :, 0] <= 22) & (hsv[:, :, 1] >= 130) & (hsv[:, :, 2] >= 140)).astype(np.uint8)
    num, _labels, stats, _cent = cv2.connectedComponentsWithStats(orange)
    best = None
    best_area = 0
    for idx in range(1, num):
        bx, by, bw, bh, area = stats[idx]
        if bw >= w * 0.020 and bh >= h * 0.050 and area > best_area:
            best_area = area
            best = (round((x0 + bx + bw * 0.5) / w, 4), round((y0 + by + bh * 0.5) / h, 4))
    return best


def is_clan_chat_open(bgr):
    """Return True when the chat drawer's orange '<' collapse tab is visible."""
    return _find_orange_tab(bgr) is not None


def is_global_chat_open(bgr):
    """Return True when the chat drawer is open on Global/Group chat (tab shifted right)."""
    tab = _find_orange_tab(bgr)
    return bool(tab is not None and tab[0] >= _ORANGE_CLAN_MAX_X)


def is_donation_popup_open(bgr):
    """Return True when the 'Donation Resource' popup is open on the right of Clan Chat."""
    if bgr is None or bgr.size == 0:
        return False
    hdr_hsv = cv2.cvtColor(_crop_norm(bgr, _MODAL_HEADER_BOX), cv2.COLOR_BGR2HSV)
    body_hsv = cv2.cvtColor(_crop_norm(bgr, _MODAL_BODY_BOX), cv2.COLOR_BGR2HSV)
    dark_hdr = float((hdr_hsv[:, :, 2] < 130).mean())
    light_body = float(((body_hsv[:, :, 1] < 32) & (body_hsv[:, :, 2] > 200)).mean())
    # Also confirm the Elixir/Dark Elixir toggle or 1-Gem button is in the header band
    gold_or_elixir = (
        ((hdr_hsv[:, :, 0] >= 18) & (hdr_hsv[:, :, 0] <= 34) & (hdr_hsv[:, :, 1] >= 110))
        | ((hdr_hsv[:, :, 0] >= 135) & (hdr_hsv[:, :, 0] <= 172) & (hdr_hsv[:, :, 1] >= 90))
    )
    return dark_hdr >= 0.08 and light_body >= 0.25 and float(gold_or_elixir.mean()) >= 0.04


def find_donate_buttons(bgr):
    """Return list of normalized (cx, cy) centers for green 'Donate' buttons in Clan Chat."""
    if bgr is None or bgr.size == 0:
        return []
    h, w = bgr.shape[:2]
    x0 = int(round(_DONATE_BTN_BOX[0] * w))
    y0 = int(round(_DONATE_BTN_BOX[1] * h))
    x1 = int(round(_DONATE_BTN_BOX[2] * w))
    y1 = int(round(_DONATE_BTN_BOX[3] * h))
    roi = cv2.cvtColor(bgr[y0:y1, x0:x1], cv2.COLOR_BGR2HSV)
    gmask = (
        (roi[:, :, 0] >= 35) & (roi[:, :, 0] <= 75)
        & (roi[:, :, 1] >= 120) & (roi[:, :, 2] >= 110)
    ).astype(np.uint8)
    num, _labels, stats, _cent = cv2.connectedComponentsWithStats(gmask)
    buttons = []
    for idx in range(1, num):
        bx, by, bw, bh, area = stats[idx]
        if bw >= w * 0.045 and bh >= h * 0.024 and area >= max(120, int(w * h * 0.0005)):
            cx = (x0 + bx + bw * 0.5) / w
            cy = (y0 + by + bh * 0.5) / h
            buttons.append((round(float(cx), 4), round(float(cy), 4)))
    buttons.sort(key=lambda pt: pt[1], reverse=True)  # newest request at bottom first
    return buttons


def find_request_jump_arrows(bgr):
    """Return normalized (cx, cy) centers for green '!' jump-to-request arrows in Clan Chat."""
    if bgr is None or bgr.size == 0:
        return []
    h, w = bgr.shape[:2]
    x0 = int(round(_JUMP_ARROW_BOX[0] * w))
    y0 = int(round(_JUMP_ARROW_BOX[1] * h))
    x1 = int(round(_JUMP_ARROW_BOX[2] * w))
    y1 = int(round(_JUMP_ARROW_BOX[3] * h))
    roi = cv2.cvtColor(bgr[y0:y1, x0:x1], cv2.COLOR_BGR2HSV)
    gmask = (
        (roi[:, :, 0] >= 35) & (roi[:, :, 0] <= 75)
        & (roi[:, :, 1] >= 120) & (roi[:, :, 2] >= 110)
    ).astype(np.uint8)
    num, _labels, stats, _cent = cv2.connectedComponentsWithStats(gmask)
    arrows = []
    for idx in range(1, num):
        bx, by, bw, bh, area = stats[idx]
        if (w * 0.012 <= bw <= w * 0.038) and (h * 0.030 <= bh <= h * 0.085) and area >= max(60, int(w * h * 0.0002)):
            patch = roi[by : by + bh, bx : bx + bw]
            white_frac = float(((patch[:, :, 1] < 55) & (patch[:, :, 2] > 195)).mean())
            if white_frac >= 0.05:
                cx = (x0 + bx + bw * 0.5) / w
                cy = (y0 + by + bh * 0.5) / h
                arrows.append((round(float(cx), 4), round(float(cy), 4)))
    return arrows


def find_scroll_bottom_button(bgr):
    """Return normalized (cx, cy) for the green 'scroll to bottom' button in Clan Chat, or None."""
    if bgr is None or bgr.size == 0:
        return None
    h, w = bgr.shape[:2]
    x0 = int(round(_SCROLL_DOWN_BOX[0] * w))
    y0 = int(round(_SCROLL_DOWN_BOX[1] * h))
    x1 = int(round(_SCROLL_DOWN_BOX[2] * w))
    y1 = int(round(_SCROLL_DOWN_BOX[3] * h))
    roi = cv2.cvtColor(bgr[y0:y1, x0:x1], cv2.COLOR_BGR2HSV)
    gmask = (
        (roi[:, :, 0] >= 35) & (roi[:, :, 0] <= 75)
        & (roi[:, :, 1] >= 120) & (roi[:, :, 2] >= 110)
    ).astype(np.uint8)
    num, _labels, stats, _cent = cv2.connectedComponentsWithStats(gmask)
    for idx in range(1, num):
        bx, by, bw, bh, area = stats[idx]
        if (w * 0.020 <= bw <= w * 0.065) and (h * 0.045 <= bh <= h * 0.110) and area >= max(120, int(w * h * 0.0005)):
            patch = roi[by : by + bh, bx : bx + bw]
            white_frac = float(((patch[:, :, 1] < 55) & (patch[:, :, 2] > 195)).mean())
            if white_frac >= 0.06:
                cx = (x0 + bx + bw * 0.5) / w
                cy = (y0 + by + bh * 0.5) / h
                return (round(float(cx), 4), round(float(cy), 4))
    return None


def scroll_chat_to_bottom(check):
    """Tap the green 'scroll to bottom' button in Clan Chat if visible."""
    check()
    grab = _grab_game_bgr(fresh=True)
    if grab is None:
        return False
    bgr, region = grab
    if not is_clan_chat_open(bgr) or is_donation_popup_open(bgr):
        return False
    btn = find_scroll_bottom_button(bgr)
    if not btn:
        return False
    _click_norm(*btn, region)
    _wait(0.30, check)
    return True


def find_donatable_slots(bgr):
    """Return list of (kind, row_idx, col_idx, nx, ny) for colored (affordable/unfilled) cards.

    Greyscale cards (already filled, unavailable, or unaffordable) have p80(S) <= ~15;
    colored cards have p80(S) >= 65. Never returns coordinates in the 1-Gem header.
    """
    if not is_donation_popup_open(bgr):
        return []
    h, w = bgr.shape[:2]
    hsv = cv2.cvtColor(bgr, cv2.COLOR_BGR2HSV)
    slots = []
    for row_idx, (kind, cy) in enumerate(_SLOT_ROWS):
        y0 = max(0, int(round((cy - 0.030) * h)))
        y1 = min(h, int(round((cy + 0.030) * h)))
        for col_idx, cx in enumerate(_SLOT_COLS_X):
            x0 = max(0, int(round((cx - 0.022) * w)))
            x1 = min(w, int(round((cx + 0.022) * w)))
            patch = hsv[y0:y1, x0:x1]
            if patch.size == 0:
                continue
            p80_s = float(np.percentile(patch[:, :, 1], 80))
            if p80_s >= 55.0:
                slots.append((kind, row_idx, col_idx, round(cx, 4), round(cy, 4)))
    return slots


def open_clan_chat(check):
    """Ensure Clan Chat is open (switching from Global/Group chat if needed). Returns True if open."""
    grab = _grab_game_bgr(fresh=True)
    if grab is None:
        return False
    bgr, region = grab
    if is_donation_popup_open(bgr):
        return True
    tab = _find_orange_tab(bgr)
    if tab is None:
        _click_norm(*_OPEN_TAB_POS, region)
        _wait(0.45, check)
        grab = _grab_game_bgr(region, fresh=True)
        if grab is None:
            return False
        bgr, region = grab
        tab = _find_orange_tab(bgr)
    if tab is not None and tab[0] >= _ORANGE_CLAN_MAX_X:
        # Global / Group chat sidebar shifted the drawer right — click the Clan Chat tab above '<'
        _click_norm(tab[0], _CLAN_TAB_Y, region)
        _wait(0.40, check)
        grab = _grab_game_bgr(region, fresh=True)
        tab = _find_orange_tab(grab[0]) if grab is not None else None
    return bool(tab is not None or (grab is not None and is_donation_popup_open(grab[0])))


def close_clan_chat(check):
    """Close Donation Resource (if open) and collapse Clan Chat."""
    grab = _grab_game_bgr(fresh=True)
    if grab is None:
        return
    bgr, region = grab
    if is_donation_popup_open(bgr):
        _click_norm(*_POPUP_DISMISS_POS, region)
        _wait(0.30, check)
        grab = _grab_game_bgr(region, fresh=True)
        if grab is None:
            return
        bgr, region = grab
    tab = _find_orange_tab(bgr)
    if tab is not None:
        _click_norm(*tab, region)
        _wait(0.35, check)


def _fill_open_donation_popup(check, max_passes=15):
    """Tap every colored troop/spell card 1x per cycle, then re-check until none remain or popup closes."""
    taps = 0
    prev_keys = None
    unchanged = 0
    for _pass_idx in range(max_passes):
        check()
        grab = _grab_game_bgr(fresh=True)
        if grab is None:
            break
        bgr, region = grab
        if not is_donation_popup_open(bgr):
            break
        slots = find_donatable_slots(bgr)
        if not slots:
            break
        cur_keys = tuple((s[0], s[1], s[2]) for s in slots)
        if cur_keys == prev_keys:
            unchanged += 1
            if unchanged >= 3:
                break
        else:
            prev_keys = cur_keys
            unchanged = 0
        # Always 1 tap per lit card per cycle, re-checking popup state between clicks when >1 slot is lit
        # so closing the popup mid-pass never clicks the Globe/Global tab behind it.
        for idx, (_kind, _r_idx, _c_idx, nx, ny) in enumerate(slots):
            if idx > 0:
                _wait(0.08, check)
                chk = _grab_game_bgr(region, fresh=True)
                if chk is None or not is_donation_popup_open(chk[0]):
                    return taps
            check()
            _click_norm(nx, ny, region)
            taps += 1
        _wait(0.25, check)
    return taps


def donate_all_open_requests(check, close_after=True, max_requests=6):
    """Open Clan Chat, fill all visible green 'Donate' requests, and optionally close chat.

    Returns the number of donation popups fulfilled (>0 if any troops/spells were donated).
    """
    check()
    if not open_clan_chat(check):
        return 0
    fulfilled = 0
    tried_y = []
    jumped = 0
    for _ in range(max_requests + 3):
        check()
        grab = _grab_game_bgr(fresh=True)
        if grab is None:
            break
        bgr, region = grab
        if is_donation_popup_open(bgr):
            taps = _fill_open_donation_popup(check)
            if taps > 0:
                fulfilled += 1
            # Dismiss if popup stayed open (e.g. out of matching troops)
            grab2 = _grab_game_bgr(region, fresh=True)
            if grab2 is not None and is_donation_popup_open(grab2[0]):
                _click_norm(*_POPUP_DISMISS_POS, region)
                _wait(0.25, check)
            continue
        buttons = [
            pt for pt in find_donate_buttons(bgr)
            if all(abs(pt[1] - prev_y) > 0.045 for prev_y in tried_y)
        ]
        if not buttons:
            arrows = find_request_jump_arrows(bgr) if jumped < 3 else []
            if arrows:
                jumped += 1
                tried_y.clear()
                _click_norm(*arrows[0], region)
                _wait(0.45, check)
                continue
            break
        bx, by = buttons[0]
        tried_y.append(by)
        _click_norm(bx, by, region)
        _wait(0.40, check)
        grab_pop = _grab_game_bgr(region, fresh=True)
        if grab_pop is not None and is_donation_popup_open(grab_pop[0]):
            taps = _fill_open_donation_popup(check)
            if taps > 0:
                fulfilled += 1
            grab_after = _grab_game_bgr(region, fresh=True)
            if grab_after is not None and is_donation_popup_open(grab_after[0]):
                _click_norm(*_POPUP_DISMISS_POS, region)
                _wait(0.25, check)
    if fulfilled > 0:
        log.log(f"Auto Donate: filled {fulfilled} clan request(s)")
        history.event("🎁", "Auto Donate", f"Filled {fulfilled} clan request(s)")
    if close_after:
        close_clan_chat(check)
    else:
        scroll_chat_to_bottom(check)
    return fulfilled
