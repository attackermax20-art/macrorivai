"""Close small pop-ups from other apps (e.g. 360 Total Security ads and Windows Security Alert dialogs) that can cover the game."""
import ctypes
import ctypes.wintypes as W
import os
import time

from . import log

_u = ctypes.windll.user32
_k = ctypes.windll.kernel32
WM_CLOSE, SW_HIDE, BM_CLICK = 0x0010, 0, 0x00F5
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


def _window_text(hwnd, limit=512):
    buf = ctypes.create_unicode_buffer(limit)
    _u.GetWindowTextW(hwnd, buf, limit)
    return buf.value.strip()


def _class_name(hwnd):
    buf = ctypes.create_unicode_buffer(128)
    _u.GetClassNameW(hwnd, buf, 128)
    return buf.value


def _child_controls(hwnd):
    """Return [(child_hwnd, class_name, text), ...] for a dialog window."""
    children = []

    @ctypes.WINFUNCTYPE(W.BOOL, W.HWND, W.LPARAM)
    def cb(child, _):
        children.append((child, _class_name(child), _window_text(child)))
        return True

    _u.EnumChildWindows(hwnd, cb, 0)
    return children


def _is_360(path):
    p = path.lower()
    return "\\360\\" in p or os.path.basename(p).startswith("360")


def _is_security_alert(hwnd):
    """True for Windows WinINet/MSHTML HTTPS certificate revocation 'Security Alert' dialogs."""
    if _class_name(hwnd) != "#32770":
        return False
    if _window_text(hwnd).lower() != "security alert":
        return False
    body = " ".join(text.lower() for _, _, text in _child_controls(hwnd) if text)
    return "revocation information" in body or "security certificate" in body


def _dismiss_window(hwnd, kind):
    if kind == "security_alert":
        for child, cls, text in _child_controls(hwnd):
            if cls.lower() == "button" and text.replace("&", "").strip().lower() == "no":
                _u.PostMessageW(child, BM_CLICK, 0, 0)
                time.sleep(0.2)
                break
        if _u.IsWindowVisible(hwnd):
            _u.PostMessageW(hwnd, WM_CLOSE, 0, 0)
            time.sleep(0.2)
        return
    _u.PostMessageW(hwnd, WM_CLOSE, 0, 0)
    time.sleep(0.3)
    if _u.IsWindowVisible(hwnd):          # some ads ignore close: just hide them
        _u.ShowWindow(hwnd, SW_HIDE)


def close_all():
    """Close every visible small 360 or Windows Security Alert pop-up. Returns how many were closed."""
    found = []

    @ctypes.WINFUNCTYPE(W.BOOL, W.HWND, W.LPARAM)
    def cb(hwnd, _):
        if _u.IsWindowVisible(hwnd):
            r = W.RECT()
            _u.GetWindowRect(hwnd, ctypes.byref(r))
            w, h = r.right - r.left, r.bottom - r.top
            if 50 < w <= MAX_W and 50 < h <= MAX_H:
                if _is_360(_exe_path(hwnd)):
                    found.append((hwnd, "360"))
                elif _is_security_alert(hwnd):
                    found.append((hwnd, "security_alert"))
        return True

    _u.EnumWindows(cb, 0)
    counts = {"360": 0, "security_alert": 0}
    for hwnd, kind in found:
        _dismiss_window(hwnd, kind)
        counts[kind] += 1
    if counts["360"]:
        log.log(f"Closed {counts['360']} 360 pop-up(s) covering the screen")
    if counts["security_alert"]:
        log.log(f"Closed {counts['security_alert']} Security Alert pop-up(s) covering the screen")
    return len(found)


def watcher(stop_event=None, every=2.0):
    """Background loop: keep the screen clear of those pop-ups."""
    while not (stop_event and stop_event.is_set()):
        try:
            close_all()
        except Exception:
            pass
        time.sleep(every)
