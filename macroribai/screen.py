"""Find the LDPlayer game area on screen (the render surface, without title bar / sidebar),
and tell whether it is really visible (open, not minimized, nothing in front of it)."""
import ctypes
import ctypes.wintypes as W
import os
import time

user32 = ctypes.windll.user32
_ENUM = ctypes.WINFUNCTYPE(ctypes.c_bool, W.HWND, W.LPARAM)

# LDPlayer 9: top window class "LDPlayerMainFrame", game surface child "RenderWindow" / "TheRender"
TOP_CLASSES = ("LDPlayerMainFrame",)
RENDER_CLASSES = ("RenderWindow",)
RENDER_TITLES = ("TheRender",)


def _text(hwnd):
    buf = ctypes.create_unicode_buffer(256)
    user32.GetWindowTextW(hwnd, buf, 256)
    return buf.value


def _class(hwnd):
    buf = ctypes.create_unicode_buffer(256)
    user32.GetClassNameW(hwnd, buf, 256)
    return buf.value


def _rect(hwnd):
    r = W.RECT()
    user32.GetWindowRect(hwnd, ctypes.byref(r))
    return [r.left, r.top, r.right - r.left, r.bottom - r.top]


def _client_rect(hwnd):
    r = W.RECT()
    user32.GetClientRect(hwnd, ctypes.byref(r))
    pt = W.POINT(0, 0)
    user32.ClientToScreen(hwnd, ctypes.byref(pt))
    return [pt.x, pt.y, r.right, r.bottom]


def _find_top():
    found = []

    def cb(hwnd, _):
        if user32.IsWindowVisible(hwnd) and not user32.IsIconic(hwnd):
            if _class(hwnd) in TOP_CLASSES or _text(hwnd).startswith("LDPlayer"):
                found.append(hwnd)
        return True

    user32.EnumWindows(_ENUM(cb), 0)
    return found[0] if found else None


def detect_game_region():
    """Return [x, y, w, h] in screen pixels, or None if LDPlayer is not found / minimized."""
    top = (own_top() if own_top else None) or _find_top()
    if not top:
        return None
    children = []

    def cb(hwnd, _):
        if user32.IsWindowVisible(hwnd):
            children.append(hwnd)
        return True

    user32.EnumChildWindows(top, _ENUM(cb), 0)
    for hwnd in children:
        if _class(hwnd) in RENDER_CLASSES or _text(hwnd) in RENDER_TITLES:
            return _rect(hwnd)
    # Fallback: biggest visible child (the render surface dwarfs the toolbar), else the client area.
    if children:
        best = max(children, key=lambda h: _rect(h)[2] * _rect(h)[3])
        r = _rect(best)
        if r[2] > 200 and r[3] > 200:
            return r
    return _client_rect(top)


# ---------------------------------------------------------------------------------------------
# Is LDPlayer visible at some screen points? (overlays such as the loot numbers only belong there)
# ---------------------------------------------------------------------------------------------
_w = ctypes.WinDLL("user32")             # own copy, so the argument types below stay private to this module
_w.GetTopWindow.argtypes = [W.HWND]
_w.GetTopWindow.restype = W.HWND
_w.GetWindow.argtypes = [W.HWND, W.UINT]
_w.GetWindow.restype = W.HWND
_w.IsWindowVisible.argtypes = [W.HWND]
_w.IsIconic.argtypes = [W.HWND]
_w.GetWindowRect.argtypes = [W.HWND, ctypes.POINTER(W.RECT)]
_w.GetWindowThreadProcessId.argtypes = [W.HWND, ctypes.POINTER(W.DWORD)]
_w.GetWindowLongW.argtypes = [W.HWND, ctypes.c_int]
_w.GetWindowLongW.restype = ctypes.c_long
_w.GetLayeredWindowAttributes.argtypes = [W.HWND, ctypes.POINTER(W.DWORD), ctypes.POINTER(ctypes.c_ubyte),
                                          ctypes.POINTER(W.DWORD)]
_dwm = ctypes.WinDLL("dwmapi")
_dwm.DwmGetWindowAttribute.argtypes = [W.HWND, W.DWORD, ctypes.c_void_p, W.DWORD]
GW_HWNDNEXT, GWL_EXSTYLE = 2, -20
WS_EX_LAYERED, WS_EX_TRANSPARENT, LWA_ALPHA = 0x80000, 0x20, 0x2
DWMWA_CLOAKED = 14


def _pid(hwnd):
    pid = W.DWORD()
    _w.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
    return pid.value


def _counts_as_cover(hwnd, me):
    """Can this window hide LDPlayer? Not our own overlays, click-through / invisible layers or hidden (cloaked) windows."""
    if _pid(hwnd) == me:
        return False
    ex = _w.GetWindowLongW(hwnd, GWL_EXSTYLE)
    if ex & WS_EX_LAYERED:
        if ex & WS_EX_TRANSPARENT:
            return False
        alpha, flags, key = ctypes.c_ubyte(255), W.DWORD(0), W.DWORD(0)
        if _w.GetLayeredWindowAttributes(hwnd, ctypes.byref(key), ctypes.byref(alpha), ctypes.byref(flags))                 and flags.value & LWA_ALPHA and alpha.value < 20:
            return False
    cloaked = W.DWORD(0)
    if _dwm.DwmGetWindowAttribute(hwnd, DWMWA_CLOAKED, ctypes.byref(cloaked), 4) == 0 and cloaked.value:
        return False
    return True


own_top = None        # callable -> handle of THIS bot's LDPlayer window (set by main; several LDPlayers can be open)


def shows_ldplayer(points):
    """True when LDPlayer is open (not minimized) and is the window you see at every one of `points`
    (screen pixels): no other program's window is in front of it there."""
    top = (own_top() if own_top else None) or _find_top()
    if not top or _w.IsIconic(top) or not _w.IsWindowVisible(top):
        return False
    me, ld = os.getpid(), _pid(top)
    open_pts = [(int(x), int(y)) for x, y in points]
    if not open_pts:
        return False
    hwnd = _w.GetTopWindow(None)             # front to back
    while hwnd and open_pts:
        if _w.IsWindowVisible(hwnd) and not _w.IsIconic(hwnd):
            r = W.RECT()
            _w.GetWindowRect(hwnd, ctypes.byref(r))
            inside = [p for p in open_pts if r.left <= p[0] < r.right and r.top <= p[1] < r.bottom]
            if inside and _counts_as_cover(hwnd, me):
                if hwnd != top and _pid(hwnd) != ld:
                    return False             # something else is in front of the game here
                open_pts = [p for p in open_pts if p not in inside]
        hwnd = _w.GetWindow(hwnd, GW_HWNDNEXT)
    return not open_pts                      # a point no window covers is not on the game either
