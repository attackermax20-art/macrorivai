"""Several LDPlayers at once: one copy of the app (one process) per LDPlayer, each with its own settings, log,
history and recordings, all working through ADB. This module finds the LDPlayers and starts / detects those bots."""
import csv
import ctypes
import io
import os
import re
import subprocess
import sys

from . import config

_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)
BASE_PORT = 5554            # LDPlayer instance 0 is emulator-5554, instance 1 emulator-5556, ...
SYNCHRONIZE = 0x00100000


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
                       "serial": serial, "main": serial == main_device and not config.INSTANCE})
    return result


def instance_name(name):
    return re.sub(r'[\\/:*?"<>|]', "", name).strip()


def start(info, slot):
    """Open a bot for this LDPlayer (a new copy of the app). Returns None, or a text saying what is wrong."""
    label = instance_name(info["name"])
    if is_running(config._safe(info["serial"])):          # the bot is known by its device, not by the name
        return "A bot for it is already open."
    try:
        listed = subprocess.run([config.get("adb_path"), "devices"], capture_output=True, timeout=10,
                                creationflags=_NO_WINDOW).stdout.decode("utf-8", "replace")
    except (OSError, subprocess.TimeoutExpired):
        listed = ""
    if info["serial"] not in listed:
        return (f"{info['name']} is not connected over ADB ({info['serial']}).\nOpen it and turn on ADB debugging "
                "(LDPlayer Settings > Other settings > ADB debugging > Open local connection).")
    pyw = sys.executable.replace("python.exe", "pythonw.exe")
    if not os.path.exists(pyw):
        pyw = sys.executable
    main = os.path.join(config.ROOT, "main.py")
    subprocess.Popen([pyw, main, "--instance", label or info["serial"], "--device", info["serial"],
                      "--slot", str(slot), "--label", info["name"]],
                     cwd=config.ROOT, creationflags=_NO_WINDOW)
    return None
