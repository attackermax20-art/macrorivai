"""Macroribai launcher: floating chat-head."""
import ctypes

try:  # keep tkinter pixels == real pixels on scaled displays
    ctypes.windll.shcore.SetProcessDpiAwareness(2)
except (AttributeError, OSError):
    pass

from macroribai import log  # noqa: E402
from macroribai.ui.chathead import ChatHead  # noqa: E402
from macroribai.ui.settings import SettingsWindow  # noqa: E402


def todo(name):
    return lambda: log.log(f"{name}: wala pang laman")


def already_running():
    """True if another Macroribai is open (named mutex lives as long as that process)."""
    global _mutex
    _mutex = ctypes.windll.kernel32.CreateMutexW(None, False, "Macroribai_FullMacro_SingleInstance")
    return ctypes.windll.kernel32.GetLastError() == 183  # ERROR_ALREADY_EXISTS


if __name__ == "__main__":
    if already_running():
        ctypes.windll.user32.MessageBoxW(
            None, "Bukas na ang Macroribai.\nHanapin ang bilog na logo sa gilid ng screen.", "Macroribai", 0x40 | 0x40000)
        raise SystemExit
    app = None
    settings_win = None

    def open_settings():
        global settings_win
        if settings_win is not None and settings_win.winfo_exists():
            settings_win.lift()
            return
        settings_win = SettingsWindow(app)

    def start():
        # Settings must not cover the game while the bot runs
        if settings_win is not None and settings_win.winfo_exists():
            settings_win.destroy()
        todo("Start")()

    app = ChatHead([
        ("▶", "Start", start),
        ("⚙", "Settings", open_settings),
        ("⏻", "Exit", lambda: app.destroy()),
    ])
    log.log("Macroribai ready")
    app.mainloop()
