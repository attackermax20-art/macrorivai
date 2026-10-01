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

from macroribai import config, detect, log, mouse, points, snips, vision  # noqa: E402
from macroribai.bot import flow  # noqa: E402
from macroribai.loot import read_loot  # noqa: E402
from macroribai.ui.chathead import ChatHead  # noqa: E402
from macroribai.ui.loot_hud import LootHud  # noqa: E402
from macroribai.ui.settings import SettingsWindow  # noqa: E402

LOOT_SNIP = "Attack_Loot"
HOME_SNIP = "Home_screen"   # visible only in the home village
ATTACK_POINT = "Attack"       # click point the user picked on the Attack button
# what it means when a snip is visible (snips not listed here are just reported by name)
SCREEN_OF_SNIP = {
    "Home_screen": "Home village",
    "Find_a_Match": "Find a Match",
    "confirm_attack": "Confirm attack",
    "Attack_Loot": "Enemy base (searching)",
    "end_battle": "In battle",
    "return_home": "Battle ended",
}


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
    bot_running = threading.Event()   # only one bot run at a time
    bot_stop = threading.Event()

    def open_settings():
        global settings_win
        if settings_win is not None and settings_win.winfo_exists():
            settings_win.lift()
            return
        settings_win = SettingsWindow(app)

    def start():
        """Play: run the start sequence. Pressing Play again while it runs stops it."""
        if bot_running.is_set():
            bot_stop.set()
            log.log("Stopping...")
            return
        # Settings must not cover the game while the bot runs
        if settings_win is not None and settings_win.winfo_exists():
            settings_win.destroy()
        bot_stop.clear()
        bot_running.set()

        def work():
            try:
                flow.run_start_sequence(bot_stop)
            except Exception as e:  # show the problem instead of failing silently
                log.log(f"Error: {e}")
            finally:
                bot_running.clear()

        threading.Thread(target=work, daemon=True).start()

    def scan_loot():
        """Read enemy loot and show it beside the loot area (used later by the bot)."""
        area = loot_area()
        if not area:
            return
        log.log("Scanning loot...")
        x, y, w, h = area
        shot = ImageGrab.grab((x, y, x + w, y + h))
        bgr = cv2.cvtColor(np.array(shot), cv2.COLOR_RGB2BGR)
        results.put(("loot", area, read_loot(bgr)))

    def test_home_attack():
        """Test: if the home village is showing (Attack button visible), click Attack."""
        log.log("Checking home village...")
        found, score = detect.find_snip(HOME_SNIP)
        if not found:
            log.log(f"Home village not detected ({score:.2f})")
            return
        log.log(f"Home village detected ({score:.2f})")
        point = points.for_snip(HOME_SNIP) or ATTACK_POINT   # point assigned in Settings wins
        log.log("Clicking attack button")
        mouse.click_point(point)
        log.log("Attack button clicked")

    def scan_screen():
        """Which saved snips are visible right now -> which screen the game is on."""
        log.log("Scanning screen...")
        hits = [(n, s) for n, found, s in detect.scan_all() if found]
        if not hits:
            log.log("Screen: unknown (walang nakitang snip)")
            return
        name, score = hits[0]
        label = SCREEN_OF_SNIP.get(name, name)
        others = ", ".join(n for n, _ in hits[1:])
        log.log(f"Screen: {label} ({name} {score:.2f})" + (f" + {others}" if others else ""))

    def run_in_background(fn):
        if scanning.is_set():
            return
        scanning.set()

        def work():
            try:
                fn()
            except Exception as e:  # show the problem instead of failing silently
                log.log(f"Error: {e}")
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
        ("🔍", "Test", lambda: run_in_background(test_home_attack)),
        ("🖥", "Scan screen", lambda: run_in_background(scan_screen)),
        ("⚙", "Settings", open_settings),
        ("⏻", "Exit", lambda: app.destroy()),
    ])
    loot_hud = LootHud(app)
    app.after(100, poll_results)
    # load the OCR model in the background so the first scan is not slow
    threading.Thread(target=vision.reader, daemon=True).start()
    log.log("Macroribai ready")
    app.mainloop()
