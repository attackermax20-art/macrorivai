"""Close pop-ups from other apps (e.g. 360 Total Security ads, LDPlayer Top-Up/promo overlays, and Windows dialogs) that can cover the game."""
import ctypes
import ctypes.wintypes as W
import os
import time

from . import log

_u = ctypes.windll.user32
_k = ctypes.windll.kernel32
WM_CLOSE, SW_HIDE, WM_COMMAND, BM_CLICK = 0x0010, 0, 0x0111, 0x00F5
WM_KEYDOWN, VK_ESCAPE = 0x0100, 0x1B
DEFAULT_BTN_ID = {"security_alert": 7, "app_error": 1}  # IDNO = 7, IDOK = 1
MAX_W, MAX_H = 1280, 920        # ignore full-screen / main app windows

_LDPLAYER_SAFE_CLASSES = (
    "ldplayermainframe",
    "ldplayersettingframe",
    "multiplayerframe",
    "settingdialog",
    "gamesettingdialog",
    "globalsettingdialog",
    "exitconfirmdialog",
    "closemessageboxpromo",
    "installapkdialog",
    "operaterecordframe",
    "recordvideoframe",
    "downloadmanagerframe",
    "renderwindow",
    "ldshadowwindow",
)
_LDPLAYER_SAFE_TITLES = (
    "prompt",
    "exit",
    "quit",
    "confirm",
)
_LDPLAYER_EXIT_TEXTS = (
    "exit ldplayer",
    "want to exit",
    "no more prompt",
)
_LDPLAYER_POPUP_CLASSES = (
    "broadscreen",
    "newtopupdialog",
    "asktopupdialog",
    "topup",
    "promotionwindow",
    "adfullscreenframe",
    "dnadframe",
    "adframe",
    "floatad",
    "launchad",
    "loadingad",
    "videoad",
    "welfare",
    "updatecheck",
    "centerwebviewwindow",
    "commonwebviewwindow",
    "showwebwindow",
    "webviewwindow",
    "popdialog",
    "vipdialog",
    "ldplayermsgframe",
    "ldshadowbgframe",
)
_LDPLAYER_PROMO_TITLES = (
    "top-up",
    "via ldplayer",
    "% off",
    "%off",
    "special offer",
    "promotion",
)


def _dpi_max_size():
    """Return high-DPI-aware upper bounds for popup windows without swallowing full-screen main windows."""
    try:
        vw = int(_u.GetSystemMetrics(78) or 0)   # SM_CXVIRTUALSCREEN
        vh = int(_u.GetSystemMetrics(79) or 0)   # SM_CYVIRTUALSCREEN
    except Exception:
        vw, vh = 0, 0
    return max(MAX_W, int(vw * 0.72) if vw > 0 else MAX_W), max(MAX_H, int(vh * 0.75) if vh > 0 else MAX_H)


def _exe_path(hwnd):
    pid = W.DWORD()
    _u.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
    if pid.value == os.getpid():
        return ""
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


def _is_360(path, hwnd=None):
    p = path.lower()
    if "\\360\\" not in p and not os.path.basename(p).startswith("360"):
        return False
    if hwnd is not None and _window_text(hwnd).lower() == "360 total security":
        r = W.RECT()
        _u.GetWindowRect(hwnd, ctypes.byref(r))
        if (r.right - r.left) > 950:
            return False
    return True


def _is_ldplayer(path):
    p = path.lower()
    base = os.path.basename(p)
    return base == "dnplayer.exe" or ("\\ldplayer" in p and base != "dnmultiplayerex.exe")


def _is_ldplayer_popup(hwnd, path, *, is_child=False):
    """True for LDPlayer Top-Up / promo / ad overlays (never main frame, settings, or render view)."""
    if not _is_ldplayer(path):
        return False
    cls = _class_name(hwnd).lower()
    title = _window_text(hwnd).lower()
    if any(safe in cls for safe in _LDPLAYER_SAFE_CLASSES) or title == "therender":
        return False
    has_promo_title = any(tok in title for tok in _LDPLAYER_PROMO_TITLES)
    if not has_promo_title and title and (title in _LDPLAYER_SAFE_TITLES or any(tok in title for tok in ("exit", "quit", "confirm"))):
        return False
    if not has_promo_title:
        body = " ".join(txt.lower() for _, _, txt in _child_controls(hwnd) if txt)
        if any(tok in body for tok in _LDPLAYER_EXIT_TEXTS):
            return False
    if any(tok in cls for tok in _LDPLAYER_POPUP_CLASSES):
        return True
    if has_promo_title:
        return True
    # Only match child WebView/CEF promo overlays if they carry promo classes or promo titles above
    if not is_child and cls.startswith(("chrome_widgetwin", "cefbrowser")) and title:
        return "ldplayer" in title
    return False


def _is_security_alert(hwnd):
    """True for Windows WinINet/MSHTML HTTPS certificate revocation 'Security Alert' dialogs."""
    if _class_name(hwnd) != "#32770":
        return False
    if _window_text(hwnd).lower() != "security alert":
        return False
    body = " ".join(text.lower() for _, _, text in _child_controls(hwnd) if text)
    return "revocation information" in body or "security certificate" in body


def _is_app_error(hwnd):
    """True for Windows 'adb.exe - Application Error' dialogs (e.g. 0xc0000142 spawned by LDPlayer)."""
    if _class_name(hwnd) != "#32770":
        return False
    title = _window_text(hwnd).lower()
    if "adb.exe" not in title or "application error" not in title:
        return False
    body = " ".join(text.lower() for _, _, text in _child_controls(hwnd) if text)
    return "unable to start correctly" in body or "0xc0000142" in body or "click ok to close" in body


def _dismiss_window(hwnd, kind):
    if kind in ("security_alert", "app_error"):
        want = "no" if kind == "security_alert" else "ok"
        for child, cls, text in _child_controls(hwnd):
            if cls.lower() == "button" and text.replace("&", "").strip().lower() == want:
                ctrl_id = _u.GetDlgCtrlID(child) or DEFAULT_BTN_ID[kind]
                # Send both WM_COMMAND (works even when unfocused) and BM_CLICK so #32770 closes on first pass.
                _u.PostMessageW(hwnd, WM_COMMAND, int(ctrl_id) & 0xFFFF, child)
                _u.PostMessageW(child, BM_CLICK, 0, 0)
                time.sleep(0.15)
                break
        if _u.IsWindowVisible(hwnd):
            _u.PostMessageW(hwnd, WM_CLOSE, 0, 0)
            time.sleep(0.15)
        return
    if kind == "ldplayer":
        _u.PostMessageW(hwnd, WM_CLOSE, 0, 0)
        time.sleep(0.2)
        if _u.IsWindowVisible(hwnd):
            _u.PostMessageW(hwnd, WM_KEYDOWN, VK_ESCAPE, 0)
            time.sleep(0.1)
        if _u.IsWindowVisible(hwnd):
            _u.ShowWindow(hwnd, SW_HIDE)
        return
    _u.PostMessageW(hwnd, WM_CLOSE, 0, 0)
    time.sleep(0.3)
    if _u.IsWindowVisible(hwnd):          # some ads ignore close: just hide them
        _u.ShowWindow(hwnd, SW_HIDE)


def _rect_size(hwnd):
    r = W.RECT()
    _u.GetWindowRect(hwnd, ctypes.byref(r))
    return r.right - r.left, r.bottom - r.top


def close_all():
    """Close every visible 360, LDPlayer promo, Security Alert, or adb.exe Application Error pop-up."""
    found = []
    seen = set()
    ld_frames = []

    def _add(hwnd, kind):
        if hwnd not in seen:
            seen.add(hwnd)
            found.append((hwnd, kind))

    max_w, max_h = _dpi_max_size()
    my_pid = os.getpid()

    @ctypes.WINFUNCTYPE(W.BOOL, W.HWND, W.LPARAM)
    def cb(hwnd, _):
        if _u.IsWindowVisible(hwnd):
            pid = W.DWORD()
            _u.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
            if pid.value == my_pid:
                return True
            w, h = _rect_size(hwnd)
            path = _exe_path(hwnd)
            if _class_name(hwnd) == "LDPlayerMainFrame" and _is_ldplayer(path):
                ld_frames.append((hwnd, path))
            if 50 < w <= max_w and 50 < h <= max_h:
                if _is_360(path, hwnd):
                    _add(hwnd, "360")
                elif _is_security_alert(hwnd):
                    _add(hwnd, "security_alert")
                elif _is_app_error(hwnd):
                    _add(hwnd, "app_error")
                elif _is_ldplayer_popup(hwnd, path):
                    _add(hwnd, "ldplayer")
            elif w > 50 and h > 50 and _is_ldplayer(path):
                if _is_ldplayer_popup(hwnd, path):
                    _add(hwnd, "ldplayer")
        return True

    _u.EnumWindows(cb, 0)
    for top_hwnd, top_path in ld_frames:
        for child, _cls, _txt in _child_controls(top_hwnd):
            if _u.IsWindowVisible(child):
                cw, ch = _rect_size(child)
                if cw > 150 and ch > 100 and _is_ldplayer_popup(child, top_path, is_child=True):
                    _add(child, "ldplayer")

    counts = {"360": 0, "security_alert": 0, "app_error": 0, "ldplayer": 0}
    for hwnd, kind in found:
        _dismiss_window(hwnd, kind)
        counts[kind] += 1
    if counts["360"]:
        log.log(f"Closed {counts['360']} 360 pop-up(s) covering the screen")
    if counts["security_alert"]:
        log.log(f"Closed {counts['security_alert']} Security Alert pop-up(s) covering the screen")
    if counts["app_error"]:
        log.log(f"Closed {counts['app_error']} adb.exe Application Error dialog(s)")
    if counts["ldplayer"]:
        log.log(f"Closed {counts['ldplayer']} LDPlayer promo pop-up(s) covering the screen")
    return len(found)


def watcher(stop_event=None, every=0.8):
    """Background loop: keep the screen clear of those pop-ups."""
    while not (stop_event and stop_event.is_set()):
        closed = 0
        try:
            closed = close_all()
        except Exception:
            pass
        time.sleep(0.2 if closed else every)


def _blocking_ldplayer_windows(top, render):
    if not top or not render or _u.IsIconic(top):
        return set()
    game = W.RECT()
    if not _u.GetWindowRect(render, ctypes.byref(game)):
        return set()
    blocking = set()

    def check(hwnd):
        if hwnd in (top, render) or not _u.IsWindowVisible(hwnd) or _u.IsIconic(hwnd):
            return
        cls = _class_name(hwnd).lower()
        if any(safe in cls for safe in _LDPLAYER_SAFE_CLASSES):
            return
        rect = W.RECT()
        if not _u.GetWindowRect(hwnd, ctypes.byref(rect)):
            return
        width = min(rect.right, game.right) - max(rect.left, game.left)
        height = min(rect.bottom, game.bottom) - max(rect.top, game.top)
        if width >= 110 and height >= 65:
            blocking.add(hwnd)

    @ctypes.WINFUNCTYPE(W.BOOL, W.HWND, W.LPARAM)
    def owned(hwnd, _):
        if _u.GetAncestor(hwnd, 3) == top:  # GA_ROOTOWNER: exact emulator instance
            check(hwnd)
        return True

    _u.EnumWindows(owned, 0)
    path = _exe_path(top)
    for child, cls, _ in _child_controls(top):
        if _u.GetParent(child) == top and (cls == "#32770" or _is_ldplayer_popup(child, path, is_child=True)):
            check(child)
    return blocking


def watch_blocking_ldplayer(stop, serial, on_blocked):
    """Report windows that stay in front of this instance's game through three checks."""
    from . import launcher

    streaks = {}
    while not stop.wait(0.8):
        try:
            target = serial()
            visible = _blocking_ldplayer_windows(launcher.own_top(target), launcher.visible_render_window(target))
            streaks = {hwnd: streaks.get(hwnd, 0) + 1 for hwnd in visible}
            for hwnd, streak in streaks.items():
                if streak == 3 and not stop.is_set():
                    on_blocked(hwnd)
        except Exception:
            continue  # Window handles can disappear during a scan.
