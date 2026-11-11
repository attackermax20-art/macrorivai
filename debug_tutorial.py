"""Debug Launcher for Macroribai Interactive Tutorial Guide.
Run this script to immediately test and preview the 6-step tutorial walkthrough on your desktop.
"""
import ctypes
import os
import sys

try:
    ctypes.windll.shcore.SetProcessDpiAwareness(2)
except (AttributeError, OSError):
    pass

ROOT = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, ROOT)

from macroribai import config
from macroribai.ui.chathead import ChatHead
from macroribai.ui.tutorial import start_tutorial


def main():
    print("Launching Macroribai Tutorial Debug Mode...")

    def dummy_run_bot(*args, **kwargs):
        print("Bot started from tutorial with args:", args, kwargs)

    def show_tutorial():
        guide = start_tutorial(app, force=True, on_run_bot=dummy_run_bot)
        step = max(1, min(6, int(os.environ.get("MACRORIBAI_TUTORIAL_STEP", "1"))))
        if guide is not None and step > 1:
            app.after(250, lambda: guide.show_step(step - 1))

    app = ChatHead([
        ("▶", "Start / Stop", lambda: print("Play clicked")),
        ("⏸", "Pause / Resume", lambda: print("Pause clicked")),
        ("🔍", "Scan screen", lambda: print("Scan clicked")),
        ("🐞", "Debug: test tutorial", show_tutorial),
        ("⚙", "Settings", lambda: print("Settings clicked")),
        ("⏻", "Exit", lambda: app.destroy()),
    ])

    # Automatically trigger tutorial after controller renders
    app.after(500, show_tutorial)
    app.mainloop()


if __name__ == "__main__":
    main()
