"""Clicks at saved click points (relative to the game area): the real mouse, or touches over ADB in background mode."""
import ctypes
import ctypes.wintypes as W
import time

from . import config, device, points

_user32 = ctypes.windll.user32
_LEFTDOWN, _LEFTUP = 0x0002, 0x0004


def click_xy(x, y, hold=0.05):
    """Left-click at screen (x, y), then put the cursor back where the user had it."""
    if device.on():
        device.tap(x, y, hold)
        return
    old = W.POINT()
    _user32.GetCursorPos(ctypes.byref(old))
    _user32.SetCursorPos(int(x), int(y))
    time.sleep(0.03)
    _user32.mouse_event(_LEFTDOWN, 0, 0, 0, 0)
    time.sleep(hold)
    _user32.mouse_event(_LEFTUP, 0, 0, 0, 0)
    time.sleep(0.03)
    _user32.SetCursorPos(old.x, old.y)


_WHEEL, _VK_CONTROL, _KEYUP = 0x0800, 0x11, 0x0002


def zoom_out(steps=10, delay=0.05):
    """Zoom out without disturbing the user's desktop when ADB is active.

    ADB mode injects the equivalent two-contact zoom directly into the selected
    emulator. Ctrl+scroll-down is only the foreground fallback when ADB is off.
    """
    # Twelve is the new minimum strength.  Keep this guard in the execution
    # path as well as the saved/default setting so an older open profile that
    # still says 10 cannot silently reduce the zoom again.
    steps = max(12, int(steps or 0))
    region = device.current_region()
    if not region:
        raise ValueError("missing: Area Screen")
    if device.on():
        device.zoom_out(steps)
        return
    gx, gy, gw, gh = region
    cx, cy = int(gx + gw / 2), int(gy + gh / 2)
    old = W.POINT()
    _user32.GetCursorPos(ctypes.byref(old))
    _user32.SetCursorPos(cx, cy)
    time.sleep(0.05)
    _user32.keybd_event(_VK_CONTROL, 0, 0, 0)
    try:
        for _ in range(steps):
            # Keep every wheel notch anchored to the game centre.  A physical
            # mouse nudge during the sequence must not move the zoom focus and
            # leave the village at a different camera position for playback.
            _user32.SetCursorPos(cx, cy)
            _user32.mouse_event(_WHEEL, 0, 0, ctypes.c_uint32(-120 & 0xFFFFFFFF).value, 0)  # one notch down
            time.sleep(delay)
    finally:
        _user32.keybd_event(_VK_CONTROL, 0, _KEYUP, 0)   # never leave Ctrl stuck down
    time.sleep(0.05)
    _user32.SetCursorPos(old.x, old.y)


def drag(x1, y1, x2, y2, duration=0.5, hold_end=0.2, steps=20):
    """Press at (x1, y1), move smoothly to (x2, y2), wait, release (e.g. to scroll a list)."""
    if device.on():
        device.drag(x1, y1, x2, y2, duration, hold_end, steps)
        return
    old = W.POINT()
    _user32.GetCursorPos(ctypes.byref(old))
    _user32.SetCursorPos(int(x1), int(y1))
    time.sleep(0.05)
    _user32.mouse_event(_LEFTDOWN, 0, 0, 0, 0)
    try:
        for i in range(1, steps + 1):
            t = i / steps
            _user32.SetCursorPos(int(x1 + (x2 - x1) * t), int(y1 + (y2 - y1) * t))
            time.sleep(duration / steps)
        time.sleep(hold_end)   # stop before letting go, so the list doesn't keep sliding
    finally:
        _user32.mouse_event(_LEFTUP, 0, 0, 0, 0)
    time.sleep(0.03)
    _user32.SetCursorPos(old.x, old.y)


def press(x, y):
    """Button down at (x, y) and keep it down (finger down in background mode). Always pair with release()."""
    if device.on():
        device.touch_down(x, y)
        return
    _user32.SetCursorPos(int(x), int(y))
    time.sleep(0.05)
    _user32.mouse_event(_LEFTDOWN, 0, 0, 0, 0)


def move_to(x, y):
    """Move to (x, y); while pressed this drags."""
    if device.on():
        device.touch_move(x, y)
        return
    _user32.SetCursorPos(int(x), int(y))


def release():
    if device.on():
        device.touch_up()
        return
    _user32.mouse_event(_LEFTUP, 0, 0, 0, 0)


def click_point(name):
    """Click a saved Click Point. Raises ValueError if it or the game area is missing."""
    region = device.current_region()
    info = (config.get("points") or {}).get(name)
    if not region or not info:
        raise ValueError(f"missing: {'Area Screen' if not region else f'click point {name}'}")
    click_xy(*points.to_screen(info["rel"], region))
