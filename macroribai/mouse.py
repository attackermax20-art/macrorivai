"""Real mouse clicks at saved click points (relative to the game area)."""
import ctypes
import ctypes.wintypes as W
import time

from . import config, points

_user32 = ctypes.windll.user32
_LEFTDOWN, _LEFTUP = 0x0002, 0x0004


def click_xy(x, y, hold=0.05):
    """Left-click at screen (x, y), then put the cursor back where the user had it."""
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
    """LDPlayer zoom out: mouse at the middle of the game, then Ctrl + scroll down."""
    region = config.get("game_region")
    if not region:
        raise ValueError("missing: Area Screen")
    gx, gy, gw, gh = region
    old = W.POINT()
    _user32.GetCursorPos(ctypes.byref(old))
    _user32.SetCursorPos(int(gx + gw / 2), int(gy + gh / 2))
    time.sleep(0.05)
    _user32.keybd_event(_VK_CONTROL, 0, 0, 0)
    try:
        for _ in range(steps):
            _user32.mouse_event(_WHEEL, 0, 0, ctypes.c_uint32(-120 & 0xFFFFFFFF).value, 0)  # one notch down
            time.sleep(delay)
    finally:
        _user32.keybd_event(_VK_CONTROL, 0, _KEYUP, 0)   # never leave Ctrl stuck down
    time.sleep(0.05)
    _user32.SetCursorPos(old.x, old.y)


def click_point(name):
    """Click a saved Click Point. Raises ValueError if it or the game area is missing."""
    region = config.get("game_region")
    info = (config.get("points") or {}).get(name)
    if not region or not info:
        raise ValueError(f"missing: {'Area Screen' if not region else f'click point {name}'}")
    click_xy(*points.to_screen(info["rel"], region))
