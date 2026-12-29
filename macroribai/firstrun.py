"""First run on a new PC: find where LDPlayer is installed (adb.exe and ldconsole.exe live in its folder) and
remember it, so nobody has to type a path. Does nothing when the saved path already works."""
import os
import subprocess

from . import config, launcher, log

DEFAULT_FOLDERS = [
    r"C:\LDPlayer\LDPlayer9", r"C:\Program Files\LDPlayer\LDPlayer9", r"C:\Program Files (x86)\LDPlayer\LDPlayer9",
    r"D:\LDPlayer\LDPlayer9", r"E:\LDPlayer\LDPlayer9", r"C:\LDPlayer\LDPlayer4", r"D:\LDPlayer\LDPlayer4",
    r"C:\leidian\LDPlayer9", r"D:\leidian\LDPlayer9", r"E:\leidian\LDPlayer9",
]


def _from_registry():
    try:
        import winreg
    except ImportError:
        return []
    found = []
    for hive in (winreg.HKEY_CURRENT_USER, winreg.HKEY_LOCAL_MACHINE):
        for sub in (r"Software\leidian\LDPlayer9", r"Software\leidian\LDPlayer", r"Software\Wow6432Node\leidian\LDPlayer9"):
            try:
                with winreg.OpenKey(hive, sub) as key:
                    for name in ("InstallDir", "InstallPath", "Path"):
                        try:
                            found.append(winreg.QueryValueEx(key, name)[0])
                        except OSError:
                            pass
            except OSError:
                pass
    return found


def _from_running():
    """The folder of an LDPlayer that is open right now."""
    try:
        import psutil
        return [os.path.dirname(p.info["exe"]) for p in psutil.process_iter(["name", "exe"])
                if (p.info["name"] or "").lower() == "dnplayer.exe" and p.info["exe"]]
    except Exception:
        return []


def find_ldplayer():
    """Folder that has adb.exe (and ldconsole.exe), or None."""
    for folder in _from_running() + _from_registry() + DEFAULT_FOLDERS:
        if folder and os.path.exists(os.path.join(folder, "adb.exe")):
            return folder
    return None


def ensure():
    """Point `adb_path` at this PC's LDPlayer when the saved one does not exist. Returns a text when LDPlayer
    cannot be found (shown in the log), else None."""
    if config.INSTANCE or os.path.exists(config.get("adb_path") or ""):
        return None
    folder = find_ldplayer()
    if not folder:
        msg = ("LDPlayer was not found. Install LDPlayer 9 (or open it), then restart Macrorivai - "
               "or set the path in Settings > ADB.")
        log.log(msg)
        return msg
    config.update(adb_path=os.path.join(folder, "adb.exe"))
    log.log(f"LDPlayer found: {folder}")
    return None


def choose_device():
    """First run on a new PC: the main bot works on the LDPlayer that is open and has Clash of Clans on it (it is
    not always the first one). Nothing open yet: try again on the next start. Settings > ADB can change it any time."""
    if config.INSTANCE or config.get("device_chosen"):
        return
    running = [r for r in launcher.list_instances() if r["running"]]
    if not running:
        return
    pick = None
    for r in running:
        try:
            out = subprocess.run([config.get("adb_path"), "-s", r["serial"], "shell", "pm", "list", "packages",
                                  "com.supercell.clashofclans"], capture_output=True, timeout=10,
                                 creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)).stdout.decode("utf-8", "replace")
        except (OSError, subprocess.TimeoutExpired):
            continue
        if "com.supercell.clashofclans" in out:
            pick = r
            break
    pick = pick or running[0]
    config.update(device=pick["serial"], device_chosen=True)
    log.log(f"The main bot works on {pick['name']} ({pick['serial']})")
