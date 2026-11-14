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
import time
import uuid

from . import config

_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)
BASE_PORT = 5554            # LDPlayer instance 0 is emulator-5554, instance 1 emulator-5556, ...
SYNCHRONIZE = 0x00100000
RUNTIME_DIR = os.path.join(tempfile.gettempdir(), "Macroribai-runtime")


def mutex_name(instance=""):
    return "Macroribai_FullMacro_SingleInstance" + (f"_{instance}" if instance else "")


def is_running(instance=""):
    """True while a bot for this LDPlayer is open (its named mutex exists)."""
    h = ctypes.windll.kernel32.OpenMutexW(SYNCHRONIZE, False, mutex_name(instance))
    if h:
        ctypes.windll.kernel32.CloseHandle(h)
        return True
    return False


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
    return result


def sole_running_instance(rows=None):
    """Return the only open LDPlayer, or ``None`` when zero/more than one are open.

    The main Play button uses this to follow the active user automatically
    without guessing when several LDPlayers are available.  ``rows`` keeps the
    selection rule independently testable without starting LDPlayer.
    """
    rows = list_instances() if rows is None else rows
    running = [row for row in rows if row.get("running")]
    return running[0] if len(running) == 1 else None


_win_cache = {"at": 0.0, "rows": []}


def _rows():
    if time.time() - _win_cache["at"] > 0.6:
        _win_cache["rows"], _win_cache["at"] = list_instances(), time.time()
    return _win_cache["rows"]


def own_top(serial):
    """Handle of the LDPlayer window that belongs to this ADB device (None when it is not open)."""
    for r in _rows():
        if r["serial"] == serial and r["top"]:
            return r["top"]
    return None


def live_region(serial):
    """[x, y, w, h] of the game area of this device's LDPlayer window as it is on the screen right now, or None
    (closed or minimized). Overlays follow the window wherever you move or resize it."""
    u = ctypes.windll.user32
    for r in _rows():
        if r["serial"] == serial and r["bind"] and r["top"]:
            if u.IsIconic(r["top"]) or not u.IsWindowVisible(r["bind"]):
                return None
            rect = ctypes.wintypes.RECT()
            u.GetWindowRect(r["bind"], ctypes.byref(rect))
            w, h = rect.right - rect.left, rect.bottom - rect.top
            return [rect.left, rect.top, w, h] if w > 50 and h > 50 else None
    return None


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
            u.ShowWindow(r["top"], 9)       # SW_RESTORE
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


def start(info, slot, autostart=False, input_mode="adb"):
    """Open a bot for this LDPlayer (a new copy of the app). Returns None, or a text saying what is wrong."""
    label = instance_name(info["name"])
    if is_running(config._safe(info["serial"])):          # the bot is known by its device, not by the name
        return "A bot for it is already open."
    if input_mode == "adb" and not adb_ready(info["serial"]):
        return (f"{info['name']} is not connected over ADB ({info['serial']}).\nOpen it and turn on ADB debugging "
                "(LDPlayer Settings > Other settings > ADB debugging > Open local connection).")
    pyw = sys.executable.replace("python.exe", "pythonw.exe")
    if not os.path.exists(pyw):
        pyw = sys.executable
    main = os.path.join(config.ROOT, "main.py")
    args = [pyw, main, "--instance", label or info["serial"], "--device", info["serial"],
            "--slot", str(slot), "--label", info["name"], "--input-mode", input_mode]
    if autostart:
        args.append("--autostart")
    subprocess.Popen(args,
                     cwd=config.ROOT, creationflags=_NO_WINDOW)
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
    """Publish a tiny heartbeat used by the Play device menu."""
    _write_json(_runtime_file(serial, "status"), {
        "serial": serial, "pid": os.getpid(), "at": time.time(), "playing": bool(playing),
        "mode": "adb" if adb_mode else "screen", "label": label, "message": message,
    })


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
    try:
        with open(path, "r", encoding="utf-8") as f:
            data = json.load(f)
        os.remove(path)
        return data if time.time() - float(data.get("at", 0)) < 10 else None
    except (OSError, ValueError, TypeError):
        return None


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
