"""Several LDPlayers at once: one isolated bot process per LDPlayer, controlled from one Play menu."""
import csv
import ctypes
import ctypes.wintypes
import io
import json
import os
import re
import subprocess
import sys
import tempfile
import threading
import time
import uuid

from . import config

_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)
BASE_PORT = 5554            # LDPlayer instance 0 is emulator-5554, instance 1 emulator-5556, ...
SYNCHRONIZE = 0x00100000
RUNTIME_DIR = os.path.join(tempfile.gettempdir(), "Macroribai-runtime")


def mutex_name(instance=""):
    return "Macroribai_FullMacro_SingleInstance" + (f"_{instance}" if instance else "")


def _pythonw():
    pyw = sys.executable.replace("python.exe", "pythonw.exe")
    return pyw if os.path.exists(pyw) else sys.executable


def _mutex_held(name):
    """True while the named Windows mutex exists in any process."""
    h = ctypes.windll.kernel32.OpenMutexW(SYNCHRONIZE, False, name)
    if h:
        ctypes.windll.kernel32.CloseHandle(h)
        return True
    return False


def is_running(instance=""):
    """True while a bot for this LDPlayer is open (its named mutex exists)."""
    return _mutex_held(mutex_name(instance))


def serial_index(serial):
    """LDPlayer index for an ADB serial like 'emulator-5556' -> 1, or None."""
    m = re.fullmatch(r"emulator-(\d+)", str(serial or "").strip())
    if m:
        offset = int(m.group(1)) - BASE_PORT
        if offset >= 0 and offset % 2 == 0:
            return offset // 2
    with _win_lock:
        rows = list(_win_cache["rows"])
    return next((r["index"] for r in rows if r.get("serial") == serial), None)


def config_player_name(serial):
    """Read LDPlayer's configured instance name (statusSettings.playerName) without running ldconsole."""
    idx = serial_index(serial)
    adb_bin = config.get("adb_path") or ""
    if idx is None or not adb_bin:
        return ""
    cfg_path = os.path.join(os.path.dirname(adb_bin), "vms", "config", f"leidian{idx}.config")
    try:
        with open(cfg_path, "r", encoding="utf-8") as f:
            return str(json.load(f).get("statusSettings.playerName") or "").strip()
    except (OSError, ValueError, TypeError):
        return ""


def device_label(serial=""):
    """Short user-friendly name shown on a ChatHead pill for `serial` (e.g. 'Onyx | Munchkin' -> 'Onyx')."""
    serial = serial or config.get("device") or ""
    raw = ""
    if config.INSTANCE and config.LABEL and serial == config.get("device"):
        raw = config.LABEL
    if not raw:
        with _win_lock:
            rows = list(_win_cache["rows"])
        raw = next((r.get("name", "") for r in rows if r.get("serial") == serial and r.get("name")), "")
    if not raw:
        raw = config_player_name(serial) or serial
    return raw.split("|")[0].strip() or raw


def _console():
    return os.path.join(os.path.dirname(config.get("adb_path")), "ldconsole.exe")


def list_instances():
    """[{index, name, running, serial, main}] of the LDPlayers on this PC (ldconsole list2)."""
    try:
        out = subprocess.run([_console(), "list2"], capture_output=True, timeout=10,
                             creationflags=_NO_WINDOW).stdout.decode("utf-8", "replace")
    except (OSError, subprocess.TimeoutExpired):
        return []
    main_device = config.get("device")
    result = []
    for row in csv.reader(io.StringIO(out)):
        if len(row) < 5 or not row[0].strip().isdigit():
            continue
        index = int(row[0])
        serial = f"emulator-{BASE_PORT + 2 * index}"
        result.append({"index": index, "name": row[1].strip(), "running": row[4].strip() == "1",
                       "serial": serial, "main": serial == main_device and not config.INSTANCE,
                       "top": int(row[2] or 0), "bind": int(row[3] or 0)})      # window handles of the LDPlayer
    with _win_lock:
        _win_cache["rows"], _win_cache["at"] = list(result), time.time()
        for r in result:
            if r["top"]:
                _top_by_serial[r["serial"]] = r["top"]
            else:
                _top_by_serial.pop(r["serial"], None)
    return result


def cached_instances(max_age=3.0, force=False):
    """Non-blocking LDPlayer list for UI callers: returns cached rows and refreshes stale cache in background."""
    if not force:
        with _win_lock:
            at = _win_cache["at"]
            rows = list(_win_cache["rows"])
        if at > 0.0:
            if time.time() - at > max_age:
                _schedule_rows_refresh()
            return rows
    return list_instances()


def sole_running_instance(rows=None, cached=False):
    """Return the only open LDPlayer, or ``None`` when zero/more than one are open.

    The main Play button uses this to follow the active user automatically
    without guessing when several LDPlayers are available.  ``rows`` keeps the
    selection rule independently testable without starting LDPlayer.
    """
    if rows is None:
        rows = cached_instances() if cached else list_instances()
    running = [row for row in rows if row.get("running")]
    return running[0] if len(running) == 1 else None


def select_open_device(rows=None, *, cached=False, saved_serial=None, fallback_when_saved_closed=True):
    """Pick the open LDPlayer the main controller should follow, or ``None`` to keep the current one."""
    if rows is None:
        rows = cached_instances() if cached else list_instances()
    running = [row for row in rows if row.get("running")]
    if not running:
        return None
    if len(running) == 1:
        return running[0]
    if not fallback_when_saved_closed:
        return None
    saved = saved_serial if saved_serial is not None else config.get("device")
    if any(row.get("serial") == saved for row in running):
        return None
    unowned = [
        row for row in running
        if not is_running(config._safe(row["serial"]))
        and not ((read_status(row["serial"]) or {}).get("pid") not in (None, os.getpid()))
    ]
    pool = unowned or running
    try:
        fg = int(ctypes.windll.user32.GetForegroundWindow() or 0)
    except Exception:
        fg = 0
    if fg:
        for row in pool:
            if row.get("top") == fg:
                return row
    return pool[0]


_win_cache = {"at": 0.0, "rows": []}
_win_lock = threading.Lock()
_top_by_serial = {}
_refresh_in_flight = False


def _schedule_rows_refresh():
    """Refresh ldconsole window handles in the background so UI threads never block on subprocess.run."""
    global _refresh_in_flight
    with _win_lock:
        if _refresh_in_flight:
            return
        _refresh_in_flight = True

    def _bg():
        global _refresh_in_flight
        try:
            list_instances()
        finally:
            with _win_lock:
                _refresh_in_flight = False

    threading.Thread(target=_bg, name="Macroribai-ldconsole-refresh", daemon=True).start()


def _rows():
    with _win_lock:
        stale = time.time() - _win_cache["at"] > 0.6
        cached = list(_win_cache["rows"])
    if stale:
        return list_instances()
    return cached


def own_top(serial):
    """Handle of the LDPlayer window that belongs to this ADB device (non-blocking for UI overlays)."""
    is_win = ctypes.windll.user32.IsWindow
    with _win_lock:
        hwnd = _top_by_serial.get(serial)
        cached = list(_win_cache["rows"])
        stale = time.time() - _win_cache["at"] > 2.5
    if hwnd and is_win(hwnd):
        return hwnd
    for r in cached:
        if r.get("serial") == serial and r.get("top") and is_win(r["top"]):
            with _win_lock:
                _top_by_serial[serial] = r["top"]
            return r["top"]
    with _win_lock:
        _top_by_serial.pop(serial, None)
    if stale or not hwnd:
        _schedule_rows_refresh()
    return None


def visible_render_window(serial):
    """Return the visible LDPlayer game renderer HWND, or None when hidden or minimized."""
    u = ctypes.windll.user32
    for r in _rows():
        if r["serial"] == serial and r["bind"] and r["top"]:
            if u.IsIconic(r["top"]) or not u.IsWindowVisible(r["bind"]):
                return None
            return r["bind"]
    return None


def live_region(serial):
    """[x, y, w, h] of the live LDPlayer render surface, or None."""
    hwnd = visible_render_window(serial)
    if not hwnd:
        return None
    rect = ctypes.wintypes.RECT()
    if not ctypes.windll.user32.GetWindowRect(hwnd, ctypes.byref(rect)):
        return None
    w, h = rect.right - rect.left, rect.bottom - rect.top
    return [rect.left, rect.top, w, h] if w > 50 and h > 50 else None


def screen_target(preferred_serial=""):
    """The LDPlayer Screen + Mouse should control.

    Prefer the chathead's own device.  If that window is closed, accept the
    foreground LDPlayer, or the only visible LDPlayer.  Never guess when two
    different visible windows are possible targets.
    Returns a list2 row plus ``region``, or None.
    """
    visible = []
    for row in list_instances():
        region = live_region(row["serial"])
        if region:
            item = dict(row)
            item["region"] = region
            if row["serial"] == preferred_serial:
                return item
            visible.append(item)
    if not visible:
        return None
    user32 = ctypes.windll.user32
    user32.GetAncestor.argtypes = [ctypes.wintypes.HWND, ctypes.wintypes.UINT]
    user32.GetAncestor.restype = ctypes.wintypes.HWND
    foreground = user32.GetForegroundWindow()
    for item in visible:
        if foreground in (item["top"], item["bind"]):
            return item
        if foreground and user32.GetAncestor(foreground, 2) == item["top"]:  # GA_ROOT
            return item
    return visible[0] if len(visible) == 1 else None


def focus_instance(serial):
    """Restore and foreground one LDPlayer. Screen + Mouse mode must always target this exact window."""
    u = ctypes.windll.user32
    for r in _rows():
        if r["serial"] == serial and r["top"]:
            if u.IsIconic(r["top"]):
                u.ShowWindow(r["top"], 9)       # SW_RESTORE only when minimized
            u.BringWindowToTop(r["top"])
            u.SetForegroundWindow(r["top"])
            return True
    return False


def quit_instance(serial):
    """Close the LDPlayer that belongs to this ADB device - only that one. True when it was running and told to quit."""
    for r in list_instances():
        if r["serial"] == serial and r["running"]:
            try:
                subprocess.run([_console(), "quit", "--index", str(r["index"])], capture_output=True, timeout=30,
                               creationflags=_NO_WINDOW)
            except (OSError, subprocess.TimeoutExpired):
                return False
            return True
    return False


def ensure_recording_folders():
    """recordings/Old (the videos from before) and one folder per LDPlayer, named by its ADB device
    (emulator-5554...): every bot saves its new videos in its own folder."""
    base = os.path.join(config.ROOT, "recordings")
    try:
        os.makedirs(os.path.join(base, "Old"), exist_ok=True)
        for r in list_instances():
            os.makedirs(os.path.join(base, r["serial"]), exist_ok=True)
    except OSError:
        pass


def instance_name(name):
    return re.sub(r'[\\/:*?"<>|]', "", name).strip()


def adb_devices():
    """Authorized serials from one `adb devices` call."""
    try:
        out = subprocess.run([config.get("adb_path"), "devices"], capture_output=True, timeout=10,
                             creationflags=_NO_WINDOW).stdout.decode("utf-8", "replace")
    except (OSError, subprocess.TimeoutExpired):
        return set()
    return {parts[0] for line in out.splitlines() if len(parts := line.split("\t")) >= 2 and parts[1] == "device"}


def adb_ready(serial):
    """True when this serial is present and authorized in `adb devices`."""
    return serial in adb_devices()


def launch_instance(info):
    """Launch a closed LDPlayer. Returns None, or a short error."""
    try:
        subprocess.Popen([_console(), "launch", "--index", str(info["index"])],
                         creationflags=_NO_WINDOW)
        _win_cache["at"] = 0.0
        return None
    except OSError as e:
        return f"Could not open {info['name']}: {e}"


def _instance_pids(idx):
    """Process IDs for LDPlayer instance `idx` (`dnplayer.exe` + `Ld9BoxHeadless.exe`)."""
    ps = (
        f"Get-CimInstance Win32_Process -Filter \"Name='dnplayer.exe' OR Name='Ld9BoxHeadless.exe'\" | "
        f"Where-Object {{ ($_.Name -eq 'dnplayer.exe' -and $_.CommandLine -like '*index={idx}|*') -or "
        f"($_.Name -eq 'Ld9BoxHeadless.exe' -and $_.CommandLine -like '*leidian{idx} *') }} | "
        f"ForEach-Object {{ $_.ProcessId }}"
    )
    try:
        out = subprocess.run(["powershell", "-NoProfile", "-Command", ps],
                             capture_output=True, timeout=6, creationflags=_NO_WINDOW).stdout.decode("utf-8", "replace")
        return [int(line.strip()) for line in out.splitlines() if line.strip().isdigit()]
    except (OSError, subprocess.TimeoutExpired):
        return []


def _kill_instance_pids(idx):
    """Terminate any lingering `dnplayer.exe` / `Ld9BoxHeadless.exe` processes for instance `idx`."""
    for pid in _instance_pids(idx):
        try:
            subprocess.run(["taskkill", "/F", "/PID", str(pid)], capture_output=True, timeout=5,
                           creationflags=_NO_WINDOW)
        except (OSError, subprocess.TimeoutExpired):
            pass


def restart_instance(serial, stop_event=None, boot_timeout=120.0, log_fn=None):
    """Quit an LDPlayer instance, relaunch it, dismiss startup pop-ups, and wait for Android boot + ADB."""
    idx = serial_index(serial)
    if idx is None:
        return False
    if log_fn is None:
        from . import log
        log_fn = log.log
    from . import os_popups

    def _aborted():
        return stop_event is not None and stop_event.is_set()

    def _sweep_sleep(seconds):
        end = time.time() + seconds
        while time.time() < end:
            if _aborted():
                return False
            try:
                os_popups.close_all()
            except Exception:
                pass
            time.sleep(min(0.4, max(0.05, end - time.time())))
        return not _aborted()

    log_fn(f"Restarting LDPlayer ({device_label(serial)} · {serial})...")
    try:
        subprocess.run([_console(), "quit", "--index", str(idx)], capture_output=True, timeout=25,
                       creationflags=_NO_WINDOW)
    except (OSError, subprocess.TimeoutExpired):
        pass
    _win_cache["at"] = 0.0
    quit_deadline = time.time() + 6.0
    while time.time() < quit_deadline:
        if not adb_ready(serial):
            break
        if not _sweep_sleep(0.5):
            return False
    _kill_instance_pids(idx)
    if not _sweep_sleep(2.0):
        return False
    try:
        subprocess.Popen([_console(), "launch", "--index", str(idx)])
    except OSError as e:
        log_fn(f"Could not launch LDPlayer ({serial}): {e}")
        return False

    if not _sweep_sleep(4.0):
        return False
    adb_bin = config.get("adb_path") or ""
    if not _instance_pids(idx) and adb_bin:
        dnplayer_exe = os.path.join(os.path.dirname(adb_bin), "dnplayer.exe")
        if os.path.exists(dnplayer_exe):
            try:
                subprocess.Popen([dnplayer_exe, f"index={idx}|"])
            except OSError:
                pass

    boot_deadline = time.time() + boot_timeout
    while time.time() < boot_deadline:
        if not _sweep_sleep(0.4):
            return False
        if adb_ready(serial):
            try:
                res = subprocess.run([adb_bin, "-s", serial, "shell", "getprop", "sys.boot_completed"],
                                     capture_output=True, timeout=6, creationflags=_NO_WINDOW)
                if res.stdout.decode("utf-8", "replace").strip() == "1":
                    _sweep_sleep(2.0)
                    _win_cache["at"] = 0.0
                    log_fn(f"LDPlayer ready ({device_label(serial)} · {serial})")
                    return True
            except (OSError, subprocess.TimeoutExpired):
                pass
    log_fn(f"LDPlayer restart timed out ({serial})")
    return False


def start(info, slot, autostart=False, input_mode="adb"):
    """Open a bot for this LDPlayer (a new copy of the app). Returns None, or a text saying what is wrong."""
    label = instance_name(info["name"])
    if is_running(config._safe(info["serial"])):          # the bot is known by its device, not by the name
        return "A bot for it is already open."
    if input_mode == "adb" and not adb_ready(info["serial"]):
        return (f"{info['name']} is not connected over ADB ({info['serial']}).\nOpen it and turn on ADB debugging "
                "(LDPlayer Settings > Other settings > ADB debugging > Open local connection).")
    main_py = os.path.join(config.ROOT, "main.py")
    args = [_pythonw(), main_py, "--instance", label or info["serial"], "--device", info["serial"],
            "--slot", str(slot), "--label", info["name"], "--input-mode", input_mode]
    if autostart:
        args.append("--autostart")
    subprocess.Popen(args, cwd=config.ROOT, creationflags=_NO_WINDOW)
    return None


def _runtime_file(serial, kind):
    os.makedirs(RUNTIME_DIR, exist_ok=True)
    return os.path.join(RUNTIME_DIR, f"{config._safe(serial)}.{kind}.json")


def _write_json(path, data):
    tmp = path + f".{os.getpid()}.tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f)
    os.replace(tmp, path)


def publish_status(serial, playing, adb_mode, label="", message=""):
    """Publish a tiny heartbeat used by the Play device menu and keep the crash watchdog fresh."""
    now = time.time()
    _write_json(_runtime_file(serial, "status"), {
        "serial": serial, "pid": os.getpid(), "at": now, "playing": bool(playing),
        "mode": "adb" if adb_mode else "screen", "label": label, "message": message,
    })
    watch_path = _runtime_file(serial, "watch")
    watch_data = _read_json(watch_path)
    if (
        watch_data
        and watch_data.get("active")
        and watch_data.get("pid") in (None, os.getpid())
        and now - float(watch_data.get("at", 0) or 0) >= 15.0
    ):
        watch_data["at"] = now
        try:
            _write_json(watch_path, watch_data)
        except OSError:
            pass


def read_status(serial, max_age=3.0):
    try:
        with open(_runtime_file(serial, "status"), "r", encoding="utf-8") as f:
            data = json.load(f)
        return data if time.time() - float(data.get("at", 0)) <= max_age else None
    except (OSError, ValueError, TypeError):
        return None


def clear_status(serial):
    """Remove only this process's heartbeat; never erase another process's newer one."""
    path = _runtime_file(serial, "status")
    try:
        with open(path, "r", encoding="utf-8") as f:
            data = json.load(f)
        if int(data.get("pid", -1)) == os.getpid():
            os.remove(path)
    except (OSError, ValueError, TypeError):
        pass


def send_command(serial, command, **values):
    """Send Play/Stop/Show/mode to an already-open bot process."""
    _write_json(_runtime_file(serial, "command"), {
        "id": uuid.uuid4().hex, "at": time.time(), "command": command, **values,
    })


def pop_command(serial):
    path = _runtime_file(serial, "command")
    claimed = f"{path}.{os.getpid()}.{uuid.uuid4().hex}.claimed"
    try:
        os.replace(path, claimed)
    except FileNotFoundError:
        return None
    except OSError:
        return None
    try:
        with open(claimed, "r", encoding="utf-8") as f:
            data = json.load(f)
        return data if time.time() - float(data.get("at", 0)) < 10 else None
    except (OSError, ValueError, TypeError):
        return None
    finally:
        try:
            os.remove(claimed)
        except OSError:
            pass


def screen_mode_busy(exclude_serial=""):
    """Serial of another actively playing Screen + Mouse bot, or None."""
    for info in list_instances():
        if info["serial"] == exclude_serial:
            continue
        status = read_status(info["serial"])
        if status and status.get("playing") and status.get("mode") == "screen":
            return info["serial"]
    return None


def set_profile_mode(serial, adb_mode):
    """Remember an unopened extra bot's selected input mode."""
    folder = os.path.join(config.ROOT, "profiles")
    os.makedirs(folder, exist_ok=True)
    path = os.path.join(folder, config._safe(serial) + ".json")
    try:
        with open(path, "r", encoding="utf-8") as f:
            data = json.load(f)
    except (OSError, ValueError):
        data = {}
    data.update(device=serial, device_chosen=True, adb_mode=bool(adb_mode))
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2)
    os.replace(tmp, path)


def profile_mode(serial):
    path = os.path.join(config.ROOT, "profiles", config._safe(serial) + ".json")
    try:
        with open(path, "r", encoding="utf-8") as f:
            return "adb" if json.load(f).get("adb_mode", True) else "screen"
    except (OSError, ValueError):
        return "adb"


CRASH_MAX_RESTARTS = 3
CRASH_WINDOW_SEC = 3600.0
CRASH_STALE_SEC = 120.0
WATCHDOG_MUTEX = "Macroribai_FullMacro_CrashWatchdog"
_crash_check_lock = threading.Lock()


def _read_json(path):
    try:
        with open(path, "r", encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError, TypeError):
        return None


def ensure_watchdog_daemon():
    """Start the background crash-watchdog process if it is not already running."""
    if _mutex_held(WATCHDOG_MUTEX):
        return False
    try:
        subprocess.Popen([_pythonw(), "-m", "macroribai.watchdog"],
                         cwd=config.ROOT, creationflags=_NO_WINDOW)
        return True
    except OSError:
        return False


def register_watchdog(serial, argv_rest, instance=""):
    """Mark this running bot for crash auto-reopen until it stops or exits cleanly."""
    if not serial:
        return
    path = _runtime_file(serial, "watch")
    now = time.time()
    prev = _read_json(path) or {}
    restarts = [float(t) for t in prev.get("restarts", []) if now - float(t) < CRASH_WINDOW_SEC]
    _write_json(path, {
        "serial": serial,
        "instance": instance or "",
        "pid": os.getpid(),
        "args": [str(a) for a in argv_rest],
        "active": True,
        "at": now,
        "relaunch_at": float(prev.get("relaunch_at", 0) or 0),
        "restarts": restarts,
    })
    ensure_watchdog_daemon()


def unregister_watchdog(serial):
    """Disarm crash auto-reopen when the bot stops normally, restarts intentionally, or exits."""
    if not serial:
        return
    path = _runtime_file(serial, "watch")
    data = _read_json(path)
    if not data or not data.get("active"):
        return
    if data.get("pid") not in (None, os.getpid()):
        return
    data["active"] = False
    data["at"] = time.time()
    _write_json(path, data)


def has_active_watchdogs():
    """True when at least one registered bot is marked active."""
    if not os.path.isdir(RUNTIME_DIR):
        return False
    for name in os.listdir(RUNTIME_DIR):
        if not name.endswith(".watch.json"):
            continue
        data = _read_json(os.path.join(RUNTIME_DIR, name))
        if data and data.get("active"):
            return True
    return False


def disarm_stale_watchdogs():
    """Clear leftover active watchdogs from earlier closed/rebooted runs on manual startup."""
    if not os.path.isdir(RUNTIME_DIR):
        return 0
    cleared = 0
    now = time.time()
    for name in sorted(os.listdir(RUNTIME_DIR)):
        if not name.endswith(".watch.json"):
            continue
        path = os.path.join(RUNTIME_DIR, name)
        data = _read_json(path)
        if not data or not data.get("active"):
            continue
        inst = data.get("instance") or ""
        if is_running(inst):
            continue
        data["active"] = False
        data["at"] = now
        _write_json(path, data)
        cleared += 1
    return cleared


def check_crashed_bots(now=None):
    """Relaunch any active bot whose single-instance mutex disappeared unexpectedly."""
    if not os.path.isdir(RUNTIME_DIR):
        return []
    if not _crash_check_lock.acquire(blocking=False):
        return []
    try:
        now = time.time() if now is None else float(now)
        relaunched = []
        main_py = os.path.join(config.ROOT, "main.py")
        for name in sorted(os.listdir(RUNTIME_DIR)):
            if not name.endswith(".watch.json"):
                continue
            path = os.path.join(RUNTIME_DIR, name)
            data = _read_json(path)
            if not data or not data.get("active"):
                continue
            inst = data.get("instance") or ""
            if is_running(inst):
                continue
            age = now - float(data.get("at", 0) or 0)
            if age < 2.0:
                continue
            if age > CRASH_STALE_SEC:
                data["active"] = False
                data["at"] = now
                _write_json(path, data)
                continue
            if now - float(data.get("relaunch_at", 0) or 0) < 10.0:
                continue
            restarts = [float(t) for t in data.get("restarts", []) if now - float(t) < CRASH_WINDOW_SEC]
            if len(restarts) >= CRASH_MAX_RESTARTS:
                data["active"] = False
                data["at"] = now
                _write_json(path, data)
                continue
            restarts.append(now)
            args = [a for a in data.get("args", []) if a != "--autostart"] + ["--autostart"]
            data["restarts"] = restarts
            data["at"] = now
            data["relaunch_at"] = now
            _write_json(path, data)
            try:
                subprocess.Popen([_pythonw(), main_py, *args], cwd=config.ROOT, creationflags=_NO_WINDOW)
                relaunched.append(data.get("serial") or name)
            except OSError:
                pass
        return relaunched
    finally:
        _crash_check_lock.release()
