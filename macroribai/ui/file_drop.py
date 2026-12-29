"""Accept files dropped from Windows Explorer within a Tk widget."""
import ctypes
from ctypes import wintypes


WM_DROPFILES = 0x0233
WM_NCDESTROY = 0x0082
_UINT_PTR = ctypes.c_size_t
_RESULT = ctypes.c_ssize_t
_SUBCLASS = ctypes.WINFUNCTYPE(_RESULT, wintypes.HWND, wintypes.UINT, _UINT_PTR,
                               _RESULT, _UINT_PTR, _UINT_PTR)

_user = ctypes.WinDLL("user32", use_last_error=True)
_shell = ctypes.WinDLL("shell32", use_last_error=True)
_controls = ctypes.WinDLL("comctl32", use_last_error=True)

_user.GetAncestor.argtypes = (wintypes.HWND, wintypes.UINT)
_user.GetAncestor.restype = wintypes.HWND
_user.ClientToScreen.argtypes = (wintypes.HWND, ctypes.POINTER(wintypes.POINT))
_user.GetWindowRect.argtypes = (wintypes.HWND, ctypes.POINTER(wintypes.RECT))
_user.IsWindowVisible.argtypes = (wintypes.HWND,)
_user.WindowFromPoint.argtypes = (wintypes.POINT,)
_user.WindowFromPoint.restype = wintypes.HWND
_user.IsChild.argtypes = (wintypes.HWND, wintypes.HWND)
_shell.DragAcceptFiles.argtypes = (wintypes.HWND, wintypes.BOOL)
_shell.DragAcceptFiles.restype = None
_shell.DragQueryPoint.argtypes = (wintypes.HANDLE, ctypes.POINTER(wintypes.POINT))
_shell.DragQueryFileW.argtypes = (wintypes.HANDLE, wintypes.UINT, wintypes.LPWSTR, wintypes.UINT)
_shell.DragQueryFileW.restype = wintypes.UINT
_shell.DragFinish.argtypes = (wintypes.HANDLE,)
_shell.DragFinish.restype = None
_controls.SetWindowSubclass.argtypes = (wintypes.HWND, _SUBCLASS, _UINT_PTR, _UINT_PTR)
_controls.RemoveWindowSubclass.argtypes = (wintypes.HWND, _SUBCLASS, _UINT_PTR)
_controls.DefSubclassProc.argtypes = (wintypes.HWND, wintypes.UINT, _UINT_PTR, _RESULT)
_controls.DefSubclassProc.restype = _RESULT


def bind_file_drop(widget, on_drop, max_files):
    """Route file drops over the widget through its native Tk toplevel."""
    target = widget.winfo_id()
    wrapper = _user.GetAncestor(widget.winfo_toplevel().winfo_id(), 2)  # GA_ROOT
    if not wrapper:
        return False
    subclass_id = id(widget)

    def unbind():
        nonlocal wrapper
        if wrapper:
            _shell.DragAcceptFiles(wrapper, False)
            _controls.RemoveWindowSubclass(wrapper, callback, subclass_id)
            wrapper = None

    @_SUBCLASS
    def callback(hwnd, message, wparam, lparam, _id, _data):
        if message == WM_NCDESTROY:
            unbind()
        if message != WM_DROPFILES:
            return _controls.DefSubclassProc(hwnd, message, wparam, lparam)
        try:
            point = wintypes.POINT()
            bounds = wintypes.RECT()
            if (_user.IsWindowVisible(target) and _shell.DragQueryPoint(wparam, ctypes.byref(point))
                    and _user.ClientToScreen(hwnd, ctypes.byref(point))
                    and _user.GetWindowRect(target, ctypes.byref(bounds))
                    and bounds.left <= point.x < bounds.right and bounds.top <= point.y < bounds.bottom):
                hover = _user.WindowFromPoint(point)
                if hover != target and not _user.IsChild(target, hover):
                    return 0
                count = _shell.DragQueryFileW(wparam, 0xFFFFFFFF, None, 0)
                paths = []
                for index in range(min(count, max_files + 1)):
                    size = _shell.DragQueryFileW(wparam, index, None, 0)
                    buffer = ctypes.create_unicode_buffer(size + 1)
                    if _shell.DragQueryFileW(wparam, index, buffer, len(buffer)):
                        paths.append(buffer.value)
                if paths:
                    widget.after_idle(on_drop, tuple(paths))
        finally:
            _shell.DragFinish(wparam)
        return 0

    if not _controls.SetWindowSubclass(wrapper, callback, subclass_id, 0):
        return False
    _shell.DragAcceptFiles(wrapper, True)
    widget.bind("<Destroy>", lambda _event: unbind(), add="+")
    return True
