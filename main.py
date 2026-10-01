"""Macroribai launcher: floating chat-head."""
import ctypes

try:  # keep tkinter pixels == real pixels on scaled displays
    ctypes.windll.shcore.SetProcessDpiAwareness(2)
except (AttributeError, OSError):
    pass

from macroribai.ui.chathead import ChatHead  # noqa: E402


def todo(name):
    return lambda: print(f"[{name}] wala pang laman")


if __name__ == "__main__":
    app = None
    app = ChatHead([
        ("▶", "Start", todo("Start")),
        ("⚙", "Settings", todo("Settings")),
        ("⏻", "Exit", lambda: app.destroy()),
    ])
    app.mainloop()
