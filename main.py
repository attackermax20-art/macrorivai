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


if __name__ == "__main__":
    app = None
    settings_win = None

    def open_settings():
        global settings_win
        if settings_win is not None and settings_win.winfo_exists():
            settings_win.lift()
            return
        settings_win = SettingsWindow(app)

    app = ChatHead([
        ("▶", "Start", todo("Start")),
        ("⚙", "Settings", open_settings),
        ("⏻", "Exit", lambda: app.destroy()),
    ])
    log.log("Macroribai ready")
    app.mainloop()
