"""Macroribai launcher: floating chat-head."""
import ctypes
import queue
import threading

try:  # keep tkinter pixels == real pixels on scaled displays
    ctypes.windll.shcore.SetProcessDpiAwareness(2)
except (AttributeError, OSError):
    pass

import cv2  # noqa: E402
import numpy as np  # noqa: E402
from PIL import ImageGrab  # noqa: E402

from macroribai import config, log, snips, vision  # noqa: E402
from macroribai.loot import read_loot  # noqa: E402
from macroribai.ui.chathead import ChatHead  # noqa: E402
from macroribai.ui.loot_hud import LootHud  # noqa: E402
from macroribai.ui.settings import SettingsWindow  # noqa: E402

LOOT_SNIP = "Attack_Loot"


def todo(name):
    return lambda: log.log(f"{name}: wala pang laman")


def already_running():
    """True if another Macroribai is open (named mutex lives as long as that process)."""
    global _mutex
    _mutex = ctypes.windll.kernel32.CreateMutexW(None, False, "Macroribai_FullMacro_SingleInstance")
    return ctypes.windll.kernel32.GetLastError() == 183  # ERROR_ALREADY_EXISTS


def loot_area():
    """Current screen box (x, y, w, h) of the Attack_Loot snip, or None with a reason logged."""
    region = config.get("game_region")
    info = snips.load_all().get(LOOT_SNIP)
    if not region:
        log.log("Walang Area Screen. I-Detect muna sa Settings.")
        return None
    if not info:
        log.log(f"Walang '{LOOT_SNIP}' snip sa Settings.")
        return None
    return snips.to_screen(info["images"][0]["rel"], region)


if __name__ == "__main__":
    if already_running():
        ctypes.windll.user32.MessageBoxW(
            None, "Bukas na ang Macroribai.\nHanapin ang bilog na logo sa gilid ng screen.", "Macroribai", 0x40 | 0x40000)
        raise SystemExit
    app = None
    settings_win = None
    loot_hud = None
    results = queue.Queue()     # worker threads -> UI thread
    scanning = threading.Event()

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

    def test_scan():
        if scanning.is_set():
            return
        area = loot_area()
        if not area:
            return
        scanning.set()
        log.log("Scanning loot...")

        def work():
            try:
                x, y, w, h = area
                shot = ImageGrab.grab((x, y, x + w, y + h))
                bgr = cv2.cvtColor(np.array(shot), cv2.COLOR_RGB2BGR)
                results.put(("loot", area, read_loot(bgr)))
            except Exception as e:  # show the problem instead of failing silently
                results.put(("error", None, str(e)))
            finally:
                scanning.clear()

        threading.Thread(target=work, daemon=True).start()

    def poll_results():
        try:
            while True:
                kind, area, data = results.get_nowait()
                if kind == "loot":
                    loot_hud.show(area, data)
                    fmt = lambda v: f"{v:,}" if v is not None else "?"  # noqa: E731
                    log.log(f"Loot: G {fmt(data['gold'])} · E {fmt(data['elixir'])} · D {fmt(data['dark'])}")
                else:
                    log.log(f"Scan error: {data}")
        except queue.Empty:
            pass
        app.after(100, poll_results)

    app = ChatHead([
        ("▶", "Start", start),
        ("🔍", "Test loot scan", test_scan),
        ("⚙", "Settings", open_settings),
        ("⏻", "Exit", lambda: app.destroy()),
    ])
    loot_hud = LootHud(app)
    app.after(100, poll_results)
    # load the OCR model in the background so the first scan is not slow
    threading.Thread(target=vision.reader, daemon=True).start()
    log.log("Macroribai ready")
    app.mainloop()
