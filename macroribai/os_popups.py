"""Close small pop-ups from other apps (e.g. 360 Total Security ads) that can cover the game."""
import ctypes
import ctypes.wintypes as W
import os
import time

from . import log

_u = ctypes.windll.user32
_k = ctypes.windll.kernel32
WM_CLOSE, SW_HIDE = 0x0010, 0
MAX_W, MAX_H = 800, 600         # only small pop-up windows, never a main app window


def _exe_path(hwnd):
    pid = W.DWORD()
    _u.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
    h = _k.OpenProcess(0x1000, False, pid.value)      # PROCESS_QUERY_LIMITED_INFORMATION
    if not h:
        return ""
    try:
        buf, size = ctypes.create_unicode_buffer(520), W.DWORD(520)
        return buf.value if _k.QueryFullProcessImageNameW(h, 0, buf, ctypes.byref(size)) else ""
    finally:
        _k.CloseHandle(h)


def _is_360(path):
    p = path.lower()
    return "\\360\\" in p or os.path.basename(p).startswith("360")


def close_all():
    """Close every visible small 360 window. Returns how many were closed."""
    found = []

    @ctypes.WINFUNCTYPE(W.BOOL, W.HWND, W.LPARAM)
    def cb(hwnd, _):
        if _u.IsWindowVisible(hwnd):
            r = W.RECT()
            _u.GetWindowRect(hwnd, ctypes.byref(r))
            w, h = r.right - r.left, r.bottom - r.top
            if 50 < w <= MAX_W and 50 < h <= MAX_H and _is_360(_exe_path(hwnd)):
                found.append(hwnd)
        return True

    _u.EnumWindows(cb, 0)
    for hwnd in found:
        _u.PostMessageW(hwnd, WM_CLOSE, 0, 0)
        time.sleep(0.3)
        if _u.IsWindowVisible(hwnd):          # some ads ignore close: just hide them
            _u.ShowWindow(hwnd, SW_HIDE)
    if found:
        log.log(f"Closed {len(found)} 360 pop-up(s) covering the screen")
    return len(found)


def watcher(stop_event=None, every=2.0):
    """Background loop: keep the screen clear of those pop-ups."""
    while not (stop_event and stop_event.is_set()):
        try:
            close_all()
        except Exception:
            pass
        time.sleep(every)
