"""Macroribai launcher: floating chat-head."""
import ctypes
import json
import os
import queue
import subprocess
import sys
import threading
import time
import winsound
from tkinter import messagebox

try:  # keep tkinter pixels == real pixels on scaled displays
    ctypes.windll.shcore.SetProcessDpiAwareness(2)
except (AttributeError, OSError):
    pass

import cv2  # noqa: E402
import numpy as np  # noqa: E402

from macroribai import app_update, attacks, config, detect, device, firstrun, history, launcher, leftovers, licensing, log, mouse, presets, replay, screen, smart_attack, snips, stats, vision, walls  # noqa: E402
from macroribai.bot import flow  # noqa: E402
from macroribai.recorder import Recorder  # noqa: E402
from macroribai import bug_reports, os_popups  # noqa: E402
from macroribai.loot import (  # noqa: E402
    has_top_header, read_loot, read_number_area, read_percent,
    storage_bar_left_box, storage_bar_left_filled,
)
from macroribai.ui.bug_report_dialog import BugReportDialog  # noqa: E402
from macroribai.ui.chathead import ChatHead  # noqa: E402
from macroribai.ui.license_dialog import prompt_activation  # noqa: E402
from macroribai.ui.loot_hud import HomeLootHud, LootHud  # noqa: E402
from macroribai.ui.monitor import SystemMonitor  # noqa: E402
from macroribai.ui.settings import AreaConfirmOverlay, FlashBox, RecordedSlotsOverlay, SettingsWindow  # noqa: E402
from macroribai.ui.snip import CalibrationOverlay, MultiPointOverlay  # noqa: E402
from macroribai.ui.start_dialog import StartDialog, parse_stop  # noqa: E402

LOOT_SNIP = "Attack_Loot"
PERCENT_SNIP = "percent"
# Gold Pass / Season Bank payouts can temporarily overflow normal storage capacity.
# Keep a generous ceiling so those legitimate balances are accepted while still
# rejecting obviously corrupted OCR values.
MY_LOOT_MAX = {"gold": 100_000_000, "elixir": 100_000_000, "dark": 1_000_000}
HOME_LOOT_SNIPS = {"gold": "home_gold", "elixir": "home_elixir", "dark": "home_dark_elixir"}
# what it means when a snip is visible (snips not listed here are just reported by name)
SCREEN_OF_SNIP = {
    "Home_screen": "Home village",
    "Find_a_Match": "Find a Match",
    "confirm_attack": "Confirm attack",
    "Attack_Loot": "Enemy base (searching)",
    "end_battle": "In battle",
    "return_home": "Battle ended",
}


def beep(kind):
    """The app's sounds; off when Settings > Game Screen > Sounds is switched off."""
    if config.get("sounds"):
        winsound.MessageBeep(kind)


def already_running():
    """True if another Macroribai (for the same LDPlayer) is open (named mutex lives as long as that process)."""
    global _mutex
    _mutex = ctypes.windll.kernel32.CreateMutexW(None, False, launcher.mutex_name(config.INSTANCE))
    return ctypes.windll.kernel32.GetLastError() == 183  # ERROR_ALREADY_EXISTS


def release_mutex():
    """Release the single-instance mutex so a restarted process can acquire it immediately."""
    global _mutex
    handle, _mutex = globals().get("_mutex"), None
    if handle:
        ctypes.windll.kernel32.CloseHandle(handle)


def loot_area():
    """Current screen box (x, y, w, h) of the Attack_Loot snip, or None with a reason logged."""
    region = config.get("game_region")
    info = snips.load_all().get(LOOT_SNIP)
    if not region:
        log.log("No Area Screen. Detect it in Settings first.")
        return None
    if not info:
        log.log(f"No '{LOOT_SNIP}' snip in Settings.")
        return None
    return snips.to_screen(info["images"][0]["rel"], region)


def overlay_region():
    """Where the game area really is on the screen, for the loot numbers and labels. In background mode the
    LDPlayer window can be anywhere and any size, so it is read live; None when the window is not showing."""
    if device.on():
        return launcher.live_region(config.get("device"))
    return config.get("game_region")


def to_overlay(box):
    """A box in the stored game-area space (x, y, w, h) -> the same spot on the LDPlayer window as it is now."""
    cfg, live = config.get("game_region"), overlay_region()
    if not cfg or not live or not box:
        return None
    sx, sy = live[2] / cfg[2], live[3] / cfg[3]
    x, y, w, h = box
    return (int(live[0] + (x - cfg[0]) * sx), int(live[1] + (y - cfg[1]) * sy), max(1, int(w * sx)), max(1, int(h * sy)))


def suppress_child_error_dialogs():
    """Prevent blocking Windows Application Error dialogs in child processes like adb.exe."""
    if os.name != "nt":
        return
    try:
        kernel32 = ctypes.windll.kernel32
        flags = 0x0001 | 0x0002  # SEM_FAILCRITICALERRORS | SEM_NOGPFAULTERRORBOX
        prev = kernel32.SetErrorMode(flags)
        if prev & ~flags:
            kernel32.SetErrorMode(prev | flags)
    except Exception:
        pass


def resolve_auto_shutdown(enabled, text, hours, shutdown_pc, now=None):
    """Resolve `(hours, shutdown_pc)` for saved/autostart runs, re-parsing clock targets dynamically."""
    if not enabled:
        return None
    parsed = parse_stop(str(text or "").strip(), now=now)
    if parsed is not None:
        resolved_hours, _, is_clock = parsed
        minimum = 1 / 60 if is_clock else 0.1
    else:
        resolved_hours = float(hours or 5.0)
        minimum = 0.1
    return (max(minimum, float(resolved_hours)), bool(shutdown_pc))


def should_turn_off_pc(timer_fired, shutdown, finished, pc_off_on_stop, errored, pc_off_on_error):
    """True when this bot should power off the PC (honors per-bot Turn off PC ticks on any instance)."""
    error_off = bool(errored and not timer_fired and pc_off_on_error)
    return bool((timer_fired and shutdown and shutdown[1]) or (finished and pc_off_on_stop) or error_off)


def build_restart_args(argv_rest, autostart=None, hide_snips=False, was_running=False):
    """Build CLI arguments for relaunching Macroribai, enabling --autostart in dev or active runs."""
    args = list(argv_rest)
    if autostart is False:
        return [arg for arg in args if arg != "--autostart"]
    should_autostart = bool(autostart) if autostart is not None else (
        not hide_snips or was_running or "--autostart" in args
    )
    if should_autostart and "--autostart" not in args:
        args.append("--autostart")
    return args


def build_chathead_buttons(hide_snips, *, start_cb, pause_cb, debug_deploy_cb, adb_cb=None, scan_cb=None,
                           debug_leftovers_cb, settings_cb, restart_cb, exit_cb):
    """Build Floating Controller buttons, hiding developer/debug actions in customer builds."""
    buttons = [
        ("▶", "Start / Stop", start_cb),
        ("⏸", "Pause / Resume", pause_cb),
    ]
    if not hide_snips:
        buttons.append(("⚡", "Debug: Smart Auto-Deploy (Scan & Deploy)", debug_deploy_cb))
    buttons.append(("📱", "ADB & Instances", adb_cb if adb_cb is not None else scan_cb))
    if not hide_snips:
        buttons.append(("🐞", "Debug: Reopen LDPlayer & Clash of Clans", debug_leftovers_cb))
    buttons.append(("⚙", "Settings", settings_cb))
    if not hide_snips:
        buttons.append(("🔄", "Restart Macrorivai", restart_cb))
    buttons.append(("⏻", "Exit", exit_cb))
    return buttons


if __name__ == "__main__":
    suppress_child_error_dialogs()
    if already_running():
        ctypes.windll.user32.MessageBoxW(
            None, "Macrorivai is already running.\nLook for the round logo at the edge of the screen.", "Macrorivai", 0x40 | 0x40000)
        raise SystemExit
    lic_ok, lic_msg, _lic_state = licensing.startup_verify()
    if not lic_ok:
        if not prompt_activation(lic_msg):
            release_mutex()
            raise SystemExit
    firstrun.ensure()          # a new PC: find where LDPlayer is installed
    firstrun.choose_device()   # ... and which LDPlayer the main bot works on
    if not config.INSTANCE and "--autostart" not in sys.argv:
        launcher.disarm_stale_watchdogs()
        picked = launcher.select_open_device(cached=False)
        if picked and picked["serial"] != config.get("device"):
            config.update(device=picked["serial"], device_chosen=True)
            log.log(f"Using open LDPlayer: {picked['name']} ({picked['serial']})")
    app = None
    settings_win = None
    start_dialog = None
    last_layout = {}
    loot_hud = None
    results = queue.Queue()     # worker threads -> UI thread
    scanning = threading.Event()
    bot_running = threading.Event()   # only one bot run at a time
    user_stopped = threading.Event()   # Stop / Shift+Esc pressed by you (never turn the PC off then)
    bot_stop = threading.Event()
    task_stop = threading.Event()     # stops the debug / scan buttons
    bot_pause = threading.Event()
    heartbeat_stop_ref = [None]

    def open_settings(page=None):
        global settings_win
        if settings_win is not None and settings_win.winfo_exists():
            settings_win.present()
        else:
            settings_win = SettingsWindow(app, reusable=True)
        if page:
            settings_win.show_page(page)

    def auto_select_open_device():
        """Make the main controller follow the currently open LDPlayer.

        Extra controllers always remain bound to their own device.  With two
        or more open LDPlayers we keep the saved manual choice while it is open,
        and switch to the foreground/first running one if the saved one is closed.
        """
        if config.INSTANCE:
            return None
        target = launcher.select_open_device(cached=True)
        if target and target["serial"] != config.get("device"):
            config.update(device=target["serial"], device_chosen=True)
            log.log(f"Play auto-detected {target['name']} ({target['serial']})")
        return target

    def start():
        """Play: ask for minimum loot, then run. While running the button shows Stop."""
        global start_dialog
        if bot_running.is_set():
            if bot_stop.is_set():
                return
            user_stopped.set()
            bot_stop.set()
            if heartbeat_stop_ref[0] is not None:
                heartbeat_stop_ref[0].set()
            bot_pause.clear()
            log.log("Stopping...")
            return
        if start_dialog is not None and start_dialog.winfo_exists():
            if start_dialog.winfo_viewable():
                start_dialog.lift()
                return
            if settings_win is not None and settings_win.winfo_exists():
                settings_win.dismiss()
            auto_select_open_device()
            start_dialog.reopen()
            return
        # Settings must not cover the game while the bot runs
        if settings_win is not None and settings_win.winfo_exists():
            settings_win.dismiss()
        auto_select_open_device()
        start_dialog = StartDialog(app, start_from_dialog, reusable=True)

    def start_from_dialog(adb_mode, *run_args, before_attack=None, max_rounds=None):
        """Apply the Play input mode; Screen + Mouse must confirm its live game area first."""
        # The open emulator can change while the Start window is visible.  Do
        # one final sole-device check immediately before the run begins.
        auto_select_open_device()
        if adb_mode:
            config.update(adb_mode=True)
            device.end()
            run_bot(*run_args, before_attack=before_attack, max_rounds=max_rounds)
            return

        # An extra chathead owns exactly one LDPlayer.  The main chathead may
        # instead follow the selected/foreground (or sole visible) LDPlayer.
        if config.INSTANCE:
            region = launcher.live_region(config.get("device"))
            target = {"serial": config.get("device"), "region": region} if region else None
        else:
            target = launcher.screen_target(config.get("device"))
            region = target["region"] if target else None
        if not target or not region:
            messagebox.showwarning(
                "Screen + Mouse",
                "Clash of Clans was not found on a visible LDPlayer.\n\n"
                "Open the correct LDPlayer (not minimized), then press Start again.",
                parent=app)
            return

        launcher.focus_instance(target["serial"])

        def confirmed(detected):
            # Persist the exact window the user approved.  This also makes the
            # following device.begin() target the same LDPlayer after the
            # confirmation overlay closes.
            config.update(adb_mode=False, device=target["serial"], device_chosen=True,
                          game_region=list(detected))
            device.end()
            app.after(100, lambda: run_bot(*run_args, before_attack=before_attack, max_rounds=max_rounds))

        AreaConfirmOverlay(app, region, confirmed)

    def run_bot(mins, mode, attack, end_pct, stop_at, wall_gold, no_end=None, shutdown=None,
                event_extra_troops=False, before_attack=None, max_rounds=None, stop_no_walls=None):
        if bot_running.is_set():
            return
        bot_stop.clear()
        user_stopped.clear()
        bot_stop.by_itself = False
        bot_stop.reason = ""
        bot_pause.clear()
        bot_running.set()
        stats.start()
        watch_serial = config.get("device")
        launcher.register_watchdog(watch_serial, sys.argv[1:], instance=config.INSTANCE)
        if stop_no_walls is None:
            stop_no_walls = bool(wall_gold and config.get("auto_stop_no_walls"))
        wait_full = bool(shutdown and ((len(shutdown) > 2 and shutdown[2])
                                       or (len(shutdown) == 2 and config.get("auto_shutdown_full_loot"))))
        log.log(f"Looking for {flow.fmt_loot(mins, keys=flow.wanted_loot_keys(mins))} ({mode}) · attack: {attack or 'none'}"
                + (f" · end at {end_pct}%" if end_pct else "")
                + (f" · stop at my {flow.fmt_stop(stop_at)} ({stop_at[1]})" if stop_at else "")
                + (" · stop when no walls left" if stop_no_walls and wall_gold else "")
                + (" · walls at " + ", ".join(f"{k} {wall_gold[k]:,}" for k in ("gold", "elixir")
                                              if wall_gold.get(k)) + f" ({wall_gold.get('mode', 'any')})"
                   if wall_gold else "")
                + (f" · stop after {shutdown[0]:g} h"
                   + (" (ensure full loot)" if wait_full else "")
                   + (" (PC off)" if shutdown[1] else "") if shutdown else ""))
        timer = {"fired": False}
        timer_due = threading.Event()
        timer_stop = ({"due": timer_due, "require_full": wait_full, "notified": False,
                       "on_fired": lambda: timer.__setitem__("fired", True)}
                      if shutdown and wait_full else None)
        run_done = threading.Event()

        def shutdown_timer():
            """Auto shutdown: after the set hours, stop the bot (or wait until loot is full if requested)."""
            end = time.time() + shutdown[0] * 3600
            while not run_done.is_set():
                remaining = end - time.time()
                if remaining <= 0:
                    break
                run_done.wait(min(1.0, remaining))
            if not run_done.is_set() and bot_running.is_set():
                if wait_full:
                    timer_due.set()
                    log.log(f"Time limit: {shutdown[0]:g} hours reached - waiting until loot is full before stopping")
                    return
                timer["fired"] = True
                log.log(f"Time limit: {shutdown[0]:g} hours reached - stopping the bot")
                bot_stop.set()
                bot_pause.clear()

        def work():
            input_ready = False
            run_error = False
            report_pending = []
            report_lock = threading.Lock()
            popup_stop = threading.Event()
            popup_watcher = None
            heartbeat_stop = threading.Event()
            heartbeat_stop_ref[0] = heartbeat_stop

            def report_problem(reason, counts=None, **evidence):
                with report_lock:
                    report_id = bug_reports.record_detected(reason, counts, **evidence)
                    if report_id:
                        report_pending.append(report_id)

            try:
                def _on_license_revoked(reason):
                    bot_stop.reason = f"License: {reason}"
                    heartbeat_stop.set()
                    bot_stop.set()
                    bot_pause.clear()
                    results.put(("license_revoked", None, reason))

                try:
                    licensing.verify_before_start()
                    licensing.runtime_guard()
                except licensing.LicenseError as le:
                    _on_license_revoked(str(le))
                    return
                licensing.start_heartbeat(
                    heartbeat_stop,
                    on_revoked=_on_license_revoked,
                    check_immediately=True,
                )
                try:
                    device.begin()      # background mode (ADB) or screen + mouse: fixed for this whole run
                except device.DeviceError as begin_err:
                    if config.get("adb_mode") and not bot_stop.is_set():
                        log.log("ADB/LDPlayer not responding at start - reopening this bot's LDPlayer...")
                        device._on = True
                        if not device.restart_emulator(bot_stop):
                            device._on = False
                            raise begin_err
                    else:
                        raise
                input_ready = True
                device.start_stream()   # background mode: keep frames coming for the recording
                popup_watcher = threading.Thread(target=os_popups.watch_blocking_ldplayer, args=(
                    popup_stop, device.active_serial,
                    lambda hwnd: report_problem("ldplayer_popup", window=hwnd),
                ), name="ldplayer-popup-detection", daemon=True)
                popup_watcher.start()
                extra = [f"🖥️ Mode         {'Background (ADB)' if device.on() else 'Screen + mouse'}"]
                if end_pct:
                    extra.append(f"🏁 Auto end     at {end_pct}% destruction")
                if stop_at:
                    extra.append(f"🛑 Auto stop    my {flow.fmt_stop(stop_at)} ({stop_at[1]})")
                if wall_gold:
                    extra.append("🧱 Walls        at " + ", ".join(f"{k} {wall_gold[k]:,}" for k in ("gold", "elixir")
                                                                if wall_gold.get(k)) + f" ({wall_gold.get('mode', 'any')})")
                if shutdown:
                    extra.append(
                        f"⏱️ Time limit   {shutdown[0]:g} h"
                        + (" · wait for full loot" if wait_full else "")
                        + ("  ·  then the PC turns off" if shutdown[1] else "")
                    )
                if event_extra_troops:
                    extra.append("🎁 Event troops  extra troop event · smart-deploy bonus troops")
                folder = next((a for a in attacks.list_all() if a["folder"] == attack), None)
                history.session_start({"looking": f"{flow.fmt_loot(mins, keys=flow.wanted_loot_keys(mins))} ({mode})", "extra": extra,
                                       "attack": f"{attack} ({folder['count']} recording{'s' if folder['count'] != 1 else ''}"
                                                 f"{', random' if folder['count'] > 1 else ''})" if folder else "none"})
                flow.run_loop(bot_stop, bot_pause, mins, mode, attack, end_pct, read_enemy_loot, show_loot,
                              read_battle_percent, on_target=lambda: beep(winsound.MB_ICONASTERISK),
                              read_home_loot=read_home_loot, show_home_loot=show_home_loot, stop_at=stop_at,
                              wall_gold=wall_gold, show_walls=show_walls,
                              no_end=no_end, event_extra_troops=event_extra_troops,
                              before_attack=before_attack, max_rounds=max_rounds, timer_stop=timer_stop,
                              stop_no_walls=bool(stop_no_walls and wall_gold),
                              on_problem=report_problem)
            except Exception as e:  # show the problem instead of failing silently
                run_error = True
                log.log(f"Error: {e}")
            finally:
                popup_stop.set()
                if popup_watcher is not None and popup_watcher.ident is not None:
                    popup_watcher.join(timeout=2)
                try:
                    if (input_ready or run_error) and not bot_stop.is_set():
                        report_problem("macro_stopped")
                except Exception:
                    pass  # reporting must never prevent macro cleanup or shutdown
                heartbeat_stop.set()
                if heartbeat_stop_ref[0] is heartbeat_stop:
                    heartbeat_stop_ref[0] = None
                launcher.unregister_watchdog(watch_serial)
                run_done.set()
                try:
                    device.stop_stream()
                    if device.on():
                        device.release_all()    # never leave a finger down
                    adb_run = device.on()                    # (read before anything else can change it)
                    errored = not bot_stop.is_set()          # stopped by an error (nobody pressed Stop, no auto stop)
                    if input_ready and (errored or (config.get("save_video_any_stop") and not user_stopped.is_set())):
                        save_recording()                     # keep the last 5 minutes (also on auto stop when switched on)
                    stats.stop()       # saves the run, so it still shows after the PC restarts
                    # by itself = an error (stop never pressed) or auto stop (loot reached / no walls)
                    by_itself = not timer["fired"] and (not bot_stop.is_set() or getattr(bot_stop, "by_itself", False))
                    # the PC turns off when the work is done (time limit, loot target) - never because of an error
                    finished = bot_stop.is_set() and getattr(bot_stop, "by_itself", False) and not user_stopped.is_set()
                    if timer["fired"]:
                        reason = f"Time limit reached ({shutdown[0]:g} h)"
                    elif user_stopped.is_set():
                        reason = "Stopped by you"
                    elif getattr(bot_stop, "by_itself", False):
                        reason = getattr(bot_stop, "reason", "Auto stop")
                    elif getattr(bot_stop, "reason", ""):
                        reason = bot_stop.reason
                    else:
                        reason = history._problem or "Stopped"
                    error_off = bool(errored and not timer["fired"] and config.get("pc_off_on_error"))   # Settings
                    if errored:                       # the error video (and its note in the History) must be on the disk first
                        end = time.time() + 180
                        while recorder.saving.is_set() and time.time() < end:
                            time.sleep(0.5)
                    turn_off = should_turn_off_pc(
                        timer["fired"], shutdown, finished, config.get("pc_off_on_stop"),
                        errored, config.get("pc_off_on_error"),
                    )
                    if by_itself and not finished and not timer["fired"] and config.get("pc_off_on_stop") and not error_off:
                        log.log("The bot stopped because of an error - the PC stays on")
                    if turn_off:
                        log.log("Turning off the PC in 60 seconds")
                        subprocess.Popen(["shutdown", "/s", "/f", "/t", "60", "/c", "Macrorivai: auto shutdown"],  # /f = force
                                         creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
                    history.session_end(reason)
                    if config.get("close_ld_on_stop") and not user_stopped.is_set():
                        if not adb_run:
                            log.log("Close LDPlayer: skipped (not in background mode, so this bot's LDPlayer is not known)")
                        else:
                            log.log("Closing this bot's LDPlayer")
                            if not launcher.quit_instance(config.get("device")):
                                log.log("Close LDPlayer: it was not running")
                finally:
                    bot_running.clear()
                    try:
                        with report_lock:
                            reports = bug_reports.reports_after_stop(report_pending)
                        if reports:
                            results.put(("review_bug_report", None, reports))
                    except Exception:
                        pass  # Saved reports survive a failed notification.
                if turn_off:
                    # on top of everything: one click cancels it
                    if ctypes.windll.user32.MessageBoxW(
                            None, "The PC will turn off in 60 seconds.\n\nPress Cancel to keep it on.",
                            "Macrorivai", 0x1 | 0x30 | 0x40000 | 0x10000) == 2:     # OK/Cancel, warning, topmost
                        subprocess.Popen(["shutdown", "/a"], creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
                        log.log("PC turn-off cancelled")

        threading.Thread(target=work, daemon=True).start()
        if shutdown:
            threading.Thread(target=shutdown_timer, daemon=True).start()

    def start_saved(include_extras=True, before_attack=None, max_rounds=None, banner="Auto-starting with the saved Play settings"):
        """Start this chathead with the values already saved in its Play window."""
        preset_name = config.get("start_preset")
        preset_vals = (presets.load().get(preset_name) if preset_name else None) or {}
        if preset_vals:
            config.update(**preset_vals)
        mins = {key: int(config.get(f"min_{key}") or 0) for key in ("gold", "elixir", "dark")}
        stop_vals = {key: int(config.get(f"auto_stop_{key}") or 0) for key in ("gold", "elixir", "dark")}
        max_flags = {key: bool(config.get(f"auto_stop_full_{key}")) for key in ("gold", "elixir", "dark")}
        stop_at = ((stop_vals, config.get("auto_stop_mode") or "all", max_flags)
                   if include_extras and config.get("auto_stop_enabled") and (any(stop_vals.values()) or any(max_flags.values())) else None)
        wall_vals = {key: int(config.get(f"wall_min_{key}") or 0) for key in ("gold", "elixir")}
        wall_gold = (dict(wall_vals, mode=config.get("wall_mode") or "any")
                     if include_extras and config.get("wall_upgrade_enabled") and any(wall_vals.values()) else None)
        no_end = {key: int(config.get(f"no_end_{key}") or 0) for key in ("gold", "elixir", "dark")}
        end_pct = int(config.get("auto_end_percent") or 50) if config.get("auto_end_enabled") else None
        shutdown = resolve_auto_shutdown(
            config.get("auto_shutdown_enabled"),
            config.get("auto_shutdown_text"),
            config.get("auto_shutdown_hours"),
            config.get("auto_shutdown_pc"),
        ) if include_extras else None
        log.log(banner)
        start_from_dialog(bool(config.get("adb_mode")), mins, config.get("loot_mode") or "all",
                          config.get("active_attack"), end_pct, stop_at, wall_gold,
                          no_end if include_extras and end_pct and any(no_end.values()) else None, shutdown,
                          False,
                          before_attack=before_attack, max_rounds=max_rounds)

    def read_enemy_loot(keys=None):
        """Worker thread: OCR the loot area -> {"gold", "elixir", "dark"} (filtered to requested keys)."""
        area = loot_area()
        region = config.get("game_region")
        if not area:
            raise RuntimeError("loot area missing")
        x, y, w, h = area
        bgr = cv2.cvtColor(np.array(device.grab((x, y, x + w, y + h))), cv2.COLOR_RGB2BGR)
        layout = {}
        dy = 0
        if region and has_top_header(bgr):
            gx, gy, gw, gh = region
            dy = int(h * 0.12)
            sx1 = min(gx + gw, x + int(w * 1.08))
            sy1 = min(gy + gh, y + int(h * 1.12))
            if sx1 > x and sy1 > y + dy:
                bgr = cv2.cvtColor(np.array(device.grab((x, y + dy, sx1, sy1))), cv2.COLOR_RGB2BGR)
        values = read_loot(bgr, layout, keys=keys)
        if dy:
            layout = {k: (cy + dy, dh) for k, (cy, dh) in layout.items()}
        last_layout.clear()
        last_layout.update(layout)   # where each number sits, for the HUD
        return values

    def read_home_loot():
        """Worker thread: your own Gold / Elixir / Dark. Read twice (and again if they differ);
        a value is only trusted when two reads agree, otherwise it is None (= not used)."""
        reads = [read_home_loot_once()]
        for _ in range(3):
            time.sleep(0.15)
            reads.append(read_home_loot_once(fresh=True))     # background mode: a new frame, not the same one
            agreed = {k: reads[-1][k] if reads[-1][k] is not None and reads[-1][k] == reads[-2][k] else None
                      for k in HOME_LOOT_SNIPS}
            if all(v is not None for k, v in agreed.items() if reads[-1].get(k) is not None):
                break
        unsure = [k for k, v in agreed.items() if v is None and reads[-1].get(k) is not None]
        if unsure:
            log.log("My loot not stable (" + ", ".join(unsure) + ") - not used this time")
        for k, cap in MY_LOOT_MAX.items():       # storages can't hold more: a misread, don't use it
            if agreed.get(k) is not None and agreed[k] > cap:
                log.log(f"My {k} read as {agreed[k]:,} - impossible, not used this time")
                agreed[k] = None
        bars_full = reads[-1].get("_bar_full")
        if isinstance(bars_full, dict) and bars_full:
            agreed["_bar_full"] = dict(bars_full)
        return agreed

    def read_home_loot_once(fresh=False):
        region = config.get("game_region")
        all_snips = snips.load_all()
        shots = {}
        bar_lefts = {}
        # Gold, Elixir and Dark must come from the same screenshot.  In ADB
        # mode passing fresh=True to each crop separately used to transfer
        # three 1920x1080 frames per stability read (six for the usual pair).
        # Pin one fresh frame and cut all three areas from it instead.
        with device.look(fresh=fresh):
            for key, name in HOME_LOOT_SNIPS.items():
                info = all_snips.get(name)
                if region and info:
                    x, y, w, h = snips.to_screen(info["images"][0]["rel"], region)
                    shots[key] = cv2.cvtColor(np.array(device.grab((x, y, x + w, y + h))), cv2.COLOR_RGB2BGR)
                    lbox = storage_bar_left_box((x, y, w, h), key, region)
                    if lbox:
                        bar_lefts[key] = cv2.cvtColor(np.array(device.grab(lbox)), cv2.COLOR_RGB2BGR)
        out = {key: read_number_area(shots[key]) if key in shots else None for key in HOME_LOOT_SNIPS}
        if bar_lefts:
            bars_full = {}
            for key, lcrop in bar_lefts.items():
                filled = storage_bar_left_filled(lcrop, key)
                if filled is not None:
                    bars_full[key] = filled
            if bars_full:
                out["_bar_full"] = bars_full
        return out

    def home_loot_boxes():
        region = overlay_region()                       # drawn on the LDPlayer window, wherever it is now
        all_snips = snips.load_all()
        return {key: snips.to_screen(all_snips[name]["images"][0]["rel"], region)
                for key, name in HOME_LOOT_SNIPS.items() if region and name in all_snips}

    def show_home_loot(values):
        if not config.get("show_overlays"):
            return
        results.put(("homehud", None, (home_loot_boxes(), values)))   # drawn on the UI thread

    def read_battle_percent():
        """Worker thread: OCR the destruction % from the 'percent' snip area."""
        region = config.get("game_region")
        info = snips.load_all().get(PERCENT_SNIP)
        if not region or not info:
            return None
        x, y, w, h = snips.to_screen(info["images"][0]["rel"], region)
        bgr = cv2.cvtColor(np.array(device.grab((x, y, x + w, y + h))), cv2.COLOR_RGB2BGR)
        return read_percent(bgr)

    def show_loot(values):
        if not config.get("show_overlays"):
            return
        region, cfg = overlay_region(), config.get("game_region")
        info = snips.load_all().get(LOOT_SNIP)
        if not region or not cfg or not info:
            return
        area = snips.to_screen(info["images"][0]["rel"], region)        # on the LDPlayer window as it is now
        k = region[3] / cfg[3]                                          # window size vs the size the numbers were read at
        layout = {key: (cy * k, dh * k) for key, (cy, dh) in last_layout.items()}
        results.put(("hud", area, (values, layout)))   # HUD is drawn on the UI thread

    def save_recording():
        if recorder.saving.is_set():
            return
        recorder.saving.set()
        log.log("Saving the last 5 minutes of the screen...")

        def work():
            try:
                path = recorder.save()
                shown = os.path.relpath(path, config.ROOT).replace("\\", "/") if path else None
                log.log(f"Recording saved: {shown}" if path else "Nothing recorded yet")
                if path:
                    history.event("🎥", "Video saved", shown)       # the History log says where to watch it
                beep(winsound.MB_OK)
            except Exception as e:  # show the problem instead of failing silently
                detail = f"{type(e).__name__}: {e}" if str(e) else type(e).__name__
                log.log(f"Recording error: {detail}")
            finally:
                recorder.saving.clear()

        threading.Thread(target=work, daemon=True).start()

    def launch_tutorial():
        from macroribai.ui.tutorial import start_tutorial
        start_tutorial(app, force=True, on_run_bot=start_from_dialog)

    def hotkey_watcher():
        """Global hotkeys (work even while the game has focus):
        Shift+Esc = force-stop the bot, Ctrl+Shift+R = save the last 5 minutes of the screen,
        Ctrl+Shift+T (or F1 while Macrorivai is focused) = launch tutorial guide walkthrough."""
        user32 = ctypes.windll.user32
        key_down = user32.GetAsyncKeyState
        held = lambda vk: bool(key_down(vk) & 0x8000)  # noqa: E731
        my_pid = os.getpid()

        def fg_is_ours():
            try:
                fg = user32.GetForegroundWindow()
                if not fg:
                    return False
                pid = ctypes.wintypes.DWORD()
                user32.GetWindowThreadProcessId(fg, ctypes.byref(pid))
                return pid.value == my_pid
            except Exception:
                return False

        stop_was = rec_was = tut_was = False
        while True:
            stop_now = held(0x10) and held(0x1B)                       # Shift + Esc
            rec_now = held(0x11) and held(0x10) and held(0x52)         # Ctrl + Shift + R
            tut_now = (held(0x11) and held(0x10) and held(0x54)) or (held(0x70) and fg_is_ours())
            if stop_now and not stop_was and (bot_running.is_set() or scanning.is_set()):
                user_stopped.set()
                bot_stop.set()
                if heartbeat_stop_ref[0] is not None:
                    heartbeat_stop_ref[0].set()
                bot_pause.clear()
                task_stop.set()          # debug / scan buttons
                log.log("EMERGENCY STOP (Shift+Esc)")
                beep(winsound.MB_ICONHAND)
            if rec_now and not rec_was:
                save_recording()
            if tut_now and not tut_was:
                log.log("Tutorial hotkey triggered (Ctrl+Shift+T / F1)")
                results.put(("tutorial", None, None))
            stop_was, rec_was, tut_was = stop_now, rec_now, tut_now
            time.sleep(0.03)
    def toggle_pause():
        if not bot_running.is_set():
            log.log("Not running")
            return
        if bot_pause.is_set():
            bot_pause.clear()
        else:
            bot_pause.set()

    def debug_check_loot():
        """Debug: read the loot that is on screen now (my loot at home, enemy loot while searching)."""
        log.log("Debug: checking loot...")
        if detect.find_snip(flow.HOME_SNIP)[0]:
            mine = read_home_loot()
            log.log(f"Debug · my loot: {flow.fmt_loot(mine)}")
            show_home_loot(mine)
            return
        if detect.find_snip(flow.SEARCH_SNIP)[0] or detect.find_snip(LOOT_SNIP)[0]:
            enemy = read_enemy_loot()
            log.log(f"Debug · enemy loot: {flow.fmt_loot(enemy)}")
            show_loot(enemy)
            return
        log.log("Debug: no loot on screen (not home, not searching)")

    def debug_calibrate_perimeter():
        """Search like Play, pause after zoom-out + red-line select for user perimeter clicks across 20 bases."""
        if bot_running.is_set():
            log.log("Debug calibration: stop the current run first")
            return
        scr_reg = overlay_region()
        if not scr_reg:
            log.log("Debug calibration: the LDPlayer game window must be visible")
            return
        cal_path = os.path.join(config.ROOT, "reports", "perimeter_calibration.json")
        os.makedirs(os.path.dirname(cal_path), exist_ok=True)
        samples = []

        def mark_base(base_idx):
            if bot_stop.is_set():
                return False
            region_live = overlay_region() or config.get("game_region")
            if not region_live:
                log.log("Debug calibration: LDPlayer window disappeared")
                return False
            if not smart_attack.select_first_card_for_red_line(wait=0.30):
                log.log("Debug calibration: could not select a troop card to show the red line")
            cfg_reg = config.get("game_region")
            frame_img = device.grab(cfg_reg, fresh=True) if (device.on() and cfg_reg) else None
            done_ev = threading.Event()
            state = {"pts": None, "cancelled": False, "win": None}

            def on_done(pts):
                state["pts"] = list(pts)
                done_ev.set()

            def on_close():
                if state["pts"] is None:
                    state["cancelled"] = True
                done_ev.set()

            results.put(("calibrate", region_live, {
                "index": base_idx,
                "total": 20,
                "frame": frame_img,
                "on_done": on_done,
                "on_close": on_close,
                "state": state,
            }))
            while not done_ev.wait(0.1):
                if bot_stop.is_set():
                    state["cancelled"] = True
                    win = state.get("win")
                    if win is not None:
                        app.after(0, lambda w=win: w.winfo_exists() and w.destroy())
                    return False
            if state["cancelled"] or not state["pts"]:
                user_stopped.set()
                bot_stop.set()
                return False

            sx, sy, sw, sh = region_live
            rel = [[round(min(1.0, max(0.0, (px - sx) / sw)), 5),
                    round(min(1.0, max(0.0, (py - sy) / sh)), 5)] for px, py in state["pts"]]
            samples.append({
                "index": base_idx,
                "timestamp": time.strftime("%Y-%m-%d %H:%M:%S"),
                "points": rel,
            })
            with open(cal_path, "w", encoding="utf-8") as fh:
                json.dump({"target": 20, "bases": samples}, fh, indent=2)
            log.log(f"Calibration {base_idx}/20 saved ({len(rel)} points) -> ending battle & returning home")
            return flow.SKIP_ATTACK

        start_saved(
            include_extras=False,
            before_attack=mark_base,
            max_rounds=20,
            banner="Debug calibration (20 bases): search & stop after zoom-out so you can mark outside red area",
        )

    def debug_smart_deploy():
        """Debug button: scan troop bar, show counts/labels over cards, and auto-deploy live."""
        try:
            mouse.zoom_out(config.get("zoom_out_steps"))
            time.sleep(0.3)
        except Exception:
            pass
        log.log("⚡ Debug Smart Deploy: scanning troop bar...")
        classified = smart_attack.classify_bar()
        troops = classified["troops"]
        siege = classified["siege"]
        heroes = classified["heroes"]
        spells = classified["spells"]

        if not troops and not heroes and not siege and not spells:
            log.log("Debug Smart Deploy: No cards detected in the troop bar. Open a battle first.")
            return

        num_troops = sum(t.get("count") or 1 for t in troops)
        num_spells = sum(s.get("count") or 1 for s in spells)
        summary = (f"⚡ Smart Bar: {len(troops)} troop type(s) ({num_troops} units) · "
                   f"Siege: {'Yes' if siege else 'No'} · {len(heroes)} Heroes · {len(spells)} Spells ({num_spells} casts)")
        log.log(summary)

        # Show visual flash boxes on top of LDPlayer
        boxes = []
        for t in troops:
            b = to_overlay(t["box"])
            if b:
                boxes.append((b, f"Troop #{t['slot'] + 1} (x{t.get('count')})"))
        if siege:
            b = to_overlay(siege["box"])
            if b:
                boxes.append((b, f"Siege #{siege['slot'] + 1}"))
        for h in heroes:
            b = to_overlay(h["box"])
            if b:
                boxes.append((b, f"Hero #{h['slot'] + 1}"))
        for s in spells:
            b = to_overlay(s["box"])
            if b:
                boxes.append((b, f"Spell #{s['slot'] + 1} (x{s.get('count')})"))

        if boxes:
            results.put(("flash", None, boxes))

        time.sleep(1.0)  # Give user a moment to see the detected boxes on screen

        # Now deploy live!
        preset = config.get("active_attack")
        if not smart_attack.is_smart_attack(preset):
            preset = smart_attack.SMART_SURROUND

        def check():
            if task_stop.is_set():
                raise flow.Stopped()

        log.log(f"⚡ Deploying via {preset}...")
        smart_attack.run(task_stop, threading.Event(), preset_name=preset, check=check)

    def show_walls(found, best, details=None):
        """Green boxes: name label over each wall name, price label over each price."""
        log.log(f"Found {len(found)} wall row(s): " + " | ".join(
            f"{w['label']} {w['price']:,}" if w["price"] is not None else f"{w['label']} ?" for w in found))
        boxes = []
        for w in found:
            boxes.append((w["box"], ("★ CHEAPEST  " if w is best else "") + w["label"]))
            if w["price_box"]:
                boxes.append((w["price_box"], f"{w['price']:,} {w['currency'] or ''}".strip()))
        if config.get("show_overlays"):
            boxes = [(to_overlay(b), text) for b, text in boxes]
            results.put(("flash", None, [(b, t) for b, t in boxes if b]))

    def debug_wall_upgrade():
        """Debug: read my gold, then upgrade the cheapest walls (same steps the bot uses at home)."""
        if not detect.find_snip(flow.HOME_SNIP)[0]:
            log.log("Debug: go to the home village first")
            return
        mine = read_home_loot()
        gold = mine.get("gold")
        if gold is None:
            log.log("Debug: could not read my gold")
            return
        log.log(f"Debug · my gold: {gold:,} · elixir: {mine.get('elixir') or 0:,}")
        for res in ("gold", "elixir"):      # same order as the bot: gold first, then elixir
            amount = mine.get(res)
            if not amount:
                continue
            try:
                walls.upgrade_cheapest(amount, task_stop, show=show_walls, resource=res)
            except walls.WallError as e:
                log.log(f"Wall upgrade ({res}): {e}")
            time.sleep(1.0)
            if task_stop.is_set():
                return

    def scan_screen():
        """Which saved snips are visible right now -> which screen the game is on."""
        log.log("Scanning screen...")
        hits = [(n, s) for n, found, s in detect.scan_all() if found]
        if not hits:
            log.log("Screen: unknown (no snip found)")
            return
        name, score = hits[0]
        label = SCREEN_OF_SNIP.get(name, name)
        others = ", ".join(n for n, _ in hits[1:])
        log.log(f"Screen: {label} ({name} {score:.2f})" + (f" + {others}" if others else ""))

    def test_emulator_restart():
        """Restart this bot's LDPlayer, sweep startup pop-ups, open Clash of Clans, and verify Home village."""
        was_running = bot_running.is_set()
        if was_running:
            log.log("Stopping current run before reopening LDPlayer...")
            user_stopped.set()
            bot_stop.set()
            bot_pause.clear()
            deadline = time.time() + 15.0
            while bot_running.is_set() and time.time() < deadline:
                if task_stop.is_set():
                    return
                time.sleep(0.2)
        auto_select_open_device()
        was_on = device.on()
        restarted = False
        try:
            config.update(adb_mode=True)
            device._on = True
            ok = device.restart_emulator(task_stop)
            if not ok:
                device._on = was_on
                log.log("LDPlayer restart did not complete")
                return
            restarted = True
            log.log("Waiting for Clash of Clans Home village after LDPlayer restart...")
            home_ok = False
            try:
                home_ok = flow._wait_home(task_stop, bot_pause)
            except flow.Stopped:
                raise
            except Exception as e:
                log.log(f"Home check after LDPlayer restart interrupted ({e}) - resuming anyway")
            if home_ok:
                log.log("LDPlayer & Clash of Clans ready - Home village detected!")
            else:
                log.log("LDPlayer restarted, but Home village was not detected within timeout")
        finally:
            device.stop_stream()
        if was_running and restarted and not task_stop.is_set():
            app.after(200, lambda: start_saved(banner="Resuming farming after LDPlayer reopen"))

    def run_in_background(fn, connect=True):
        """Debug / scan buttons. Shift+Esc stops them too (task_stop)."""
        if scanning.is_set():
            return
        task_stop.clear()
        scanning.set()

        def work():
            try:
                if connect and not bot_running.is_set():    # while the bot runs its mode is already decided
                    device.begin()
                fn()
            except (walls.WallStopped, flow.Stopped):
                log.log("Stopped")
            except Exception as e:  # show the problem instead of failing silently
                log.log(f"Error: {e}")
            finally:
                if device.on() and not bot_running.is_set():
                    device.release_all()
                scanning.clear()

        threading.Thread(target=work, daemon=True).start()

    startup_ts = time.time()
    reload_flag = os.path.join(config.ROOT, "logs", ".reload_trigger")
    license_prompt_open = [False]

    def handle_license_revoked(reason):
        global settings_win, start_dialog
        if license_prompt_open[0]:
            return
        license_prompt_open[0] = True
        try:
            for win in (start_dialog, settings_win):
                if win is not None:
                    try:
                        if win.winfo_exists():
                            win.destroy()
                    except Exception:
                        pass
            start_dialog = None
            settings_win = None
            from macroribai.ui.license_dialog import LicenseDialog
            dlg = LicenseDialog(app, status_message=str(reason or "Access code is no longer active."), allow_cancel=False)
            app.wait_window(dlg)
            if dlg.activated_state is None:
                release_mutex()
                exit_app()
        finally:
            license_prompt_open[0] = False

    def poll_results():
        global startup_ts
        try:
            while True:
                kind, area, data = results.get_nowait()
                if kind == "flash":
                    for box, text in data:
                        FlashBox(app, box, text, ms=4000, over_game=True)
                elif kind == "attack_slots":
                    RecordedSlotsOverlay(app, area, data)
                elif kind == "calibrate":
                    ov = CalibrationOverlay(
                        app, area, data["on_done"], on_close=data["on_close"],
                        banner=f"Base {data['index']}/{data['total']} · Click outside the red line, then press Enter / Save & End Battle",
                        save_label="Save & End Battle",
                        game_frame=data.get("frame"),
                    )
                    data["state"]["win"] = ov
                elif kind == "homehud":
                    home_hud.show(*data)
                elif kind == "hud":
                    loot_hud.show(area, *data)
                elif kind == "license_revoked":
                    handle_license_revoked(data)
                    if not app.winfo_exists():
                        return
                elif kind == "tutorial":
                    launch_tutorial()
                elif kind == "review_bug_report":
                    if config.get("bug_report_auto_send"):
                        bug_reports.reports_after_stop({report["id"] for report in data})
                    else:
                        BugReportDialog(app, data)
                else:
                    log.log(f"Scan error: {data}")
        except queue.Empty:
            pass
        # Play shows Stop while the bot runs; Pause is highlighted while paused
        if monitor is not None:
            monitor.set_visible(bool(config.get("monitor_on")))
        app.set_state("pause" if bot_running.is_set() and bot_pause.is_set()
                      else "run" if bot_running.is_set() else "idle")
        app._tick = getattr(app, "_tick", 0) + 1
        if config.INSTANCE and app._tick % 150 == 0:   # about every 5 s: follow the main app's settings
            config.sync_from_main()
        if app._tick % 30 == 1:                  # about once a second: background mode switch -> small pill & label
            app.set_compact(bool(config.get("adb_mode")))
            if not config.INSTANCE and not bot_running.is_set() and app._tick % 60 == 1:
                auto_select_open_device()
            new_tag = launcher.device_label(config.get("device"))
            if new_tag and new_tag != app.tag:
                app.tag = new_tag
                app._render("none")
        if app._tick % 15 == 5 and not scanning.is_set():
            cmd = launcher.pop_command(config.get("device"))
            action = cmd.get("command") if cmd else None
            if action == "stop" and bot_running.is_set():
                start()
            elif action == "start" and not bot_running.is_set():
                start_saved()
            elif action == "restart_emulator":
                run_in_background(test_emulator_restart, connect=False)
        if app._tick % 30 == 0:
            try:
                if os.path.exists(reload_flag):
                    now = time.time()
                    mtime = os.path.getmtime(reload_flag)
                    if startup_ts + 1.0 < mtime <= now + 60.0:
                        startup_ts = now + 1e9
                        restart_app(autostart=True)
                        return
            except Exception:
                pass
        app.set_button(0, "⏳" if bot_running.is_set() and bot_stop.is_set() else ("■" if bot_running.is_set() else "▶"))
        app.set_button(1, "⏸", active=bot_running.is_set() and bot_pause.is_set())
        app.after(33, poll_results)

    def _shutdown_runtime():
        """Shared clean shutdown for exit and restart: stop workers, release inputs, close overlays, free mutex."""
        launcher.unregister_watchdog(config.get("device"))
        user_stopped.set()
        bot_stop.set()
        if heartbeat_stop_ref[0] is not None:
            heartbeat_stop_ref[0].set()
        bot_pause.clear()
        task_stop.set()
        try:
            recorder.stop()
        except Exception:
            pass
        try:
            device.stop_stream()
            if device.on():
                device.release_all()
        except Exception:
            pass
        if monitor is not None:
            try:
                if hasattr(monitor, "close"):
                    monitor.close()
                else:
                    monitor.destroy()
            except Exception:
                pass
        release_mutex()

    def restart_app(autostart=None):
        """Cleanly stop active workers, release the mutex, and relaunch Macrorivai in the user's desktop session."""
        was_running = bot_running.is_set()
        log.log("Restarting Macrorivai...")
        _shutdown_runtime()
        pyw = sys.executable.replace("python.exe", "pythonw.exe")
        if not os.path.exists(pyw):
            pyw = sys.executable
        args = build_restart_args(
            sys.argv[1:],
            autostart=autostart,
            hide_snips=bool(config.get("hide_snips")),
            was_running=was_running,
        )
        subprocess.Popen([pyw, os.path.abspath(__file__), *args],
                         cwd=config.ROOT, close_fds=True,
                         creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        app.destroy()

    def exit_app():
        _shutdown_runtime()
        app.destroy()

    app = ChatHead(build_chathead_buttons(
        bool(config.get("hide_snips")),
        start_cb=start,
        pause_cb=toggle_pause,
        debug_deploy_cb=lambda: run_in_background(debug_smart_deploy),
        adb_cb=lambda: open_settings("ADB"),
        debug_leftovers_cb=lambda: run_in_background(test_emulator_restart, connect=False),
        settings_cb=open_settings,
        restart_cb=restart_app,
        exit_cb=exit_app,
    ))
    app._restart_app = restart_app
    loot_hud = LootHud(app)
    home_hud = HomeLootHud(app)
    monitor = None if config.INSTANCE else SystemMonitor(app)      # one monitor for the whole PC
    if not config.INSTANCE:
        threading.Thread(target=launcher.ensure_recording_folders, daemon=True).start()   # recordings/Old + one per LDPlayer
    screen.own_top = lambda: launcher.own_top(device.active_serial())   # this bot's exact LDPlayer in either mode
    def _prewarm_dialogs():
        global start_dialog, settings_win
        if not app.winfo_exists():
            return
        if start_dialog is None and not bot_running.is_set():
            start_dialog = StartDialog(app, start_from_dialog, hidden=True, reusable=True)
        if settings_win is None:
            settings_win = SettingsWindow(app, hidden=True, reusable=True)

    app.after(33, poll_results)
    app.after(300, launcher._schedule_rows_refresh)
    app.after(1500, _prewarm_dialogs)
    # load the OCR model in the background so the first scan is not slow
    threading.Thread(target=vision.reader, daemon=True).start()
    history.recover()   # a session that never closed (PC turned off, crash) gets a note in the history
    recorder = Recorder(status_fn=log.last)
    recorder.begin()   # always keeps the last minutes (even before Play); saved with Ctrl+Shift+R
    device.add_video_listener(recorder.push_video)   # background mode: live video of the emulator screen
    device.add_frame_listener(recorder.push)         # ...or, without a decoder, the screenshots the bot takes
    device.add_touch_listener(recorder.note_touch)   # red circles where the bot touched
    log.add_hook(recorder.note_status)               # what the bot was doing, moment by moment
    threading.Thread(target=hotkey_watcher, daemon=True).start()
    if not config.INSTANCE:      # one watcher is enough for the whole PC
        threading.Thread(target=os_popups.watcher, daemon=True).start()   # 360 ads / error dialogs can cover buttons
    else:
        # Failover watcher on extra instances: stays idle while main runs, takes over if main closes/crashes.
        def _backup_popup_watcher():
            while True:
                try:
                    if not launcher.is_running(""):
                        os_popups.close_all()
                except Exception:
                    pass
                time.sleep(3.0)
        threading.Thread(target=_backup_popup_watcher, daemon=True).start()
    app.set_tag(launcher.device_label(config.get("device")), config.SLOT)
    log.log("Macrorivai ready · Shift+Esc = stop · Ctrl+Shift+R = save last 5 min")
    if "--autostart" in sys.argv:
        app.after(700, start_saved)
    elif not config.INSTANCE and not config.get("tutorial_completed"):
        from macroribai.ui.tutorial import start_tutorial
        app.after(600, lambda: start_tutorial(app, on_run_bot=start_from_dialog))
    app.after(300, lambda: (app.deiconify(), app.lift()))
    if not config.INSTANCE:
        app_update.schedule_startup_check(app, is_running=bot_running.is_set)
    app.mainloop()
