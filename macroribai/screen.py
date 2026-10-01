"""Find the LDPlayer game area on screen (the render surface, without title bar / sidebar)."""
import ctypes
import ctypes.wintypes as W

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
    top = _find_top()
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
