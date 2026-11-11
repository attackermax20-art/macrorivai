"""Recorded attacks: one folder per attack with meta.json + rec_*.json recordings.

one folder = one attack; every rec_*.json inside is a recording and the bot plays one at random
meta.json (optional): {"name", "active_recording"}
recording: list of mouse events {"time", "rx", "ry", "button"/"type", "pressed"} relative to the game area.
"""
import json
import os
import random
import re
import shutil
import subprocess
import time

from . import config, smart_attack


def attacks_dir():
    return config.get("attacks_dir")


def _read_json(path, default):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return default


_current = {}      # folder -> recording picked for the attack that is running now


def _rec_files(path):
    return sorted(f for f in os.listdir(path) if f.startswith("rec_") and f.endswith(".json"))


def load(folder, rec=None):
    """One attack folder's info with one of its recordings loaded, or None if it is not a folder.
    rec: which recording (default: the one picked for the current attack, else the saved active one)."""
    if smart_attack.is_smart_attack(folder):
        return {
            "folder": folder,
            "name": folder,
            "recordings": ["smart_auto_deploy"],
            "count": 1,
            "active_recording": "smart_auto_deploy",
            "events": [{"time": 30.0, "rx": 0.5, "ry": 0.5, "button": "left", "pressed": False}],
            "gestures": 0,
            "duration": 30.0,
            "is_smart": True,
        }
    path = os.path.join(attacks_dir(), folder)
    if not os.path.isdir(path):
        return None
    meta = _read_json(os.path.join(path, "meta.json"), {})
    recs = _rec_files(path)
    pick = rec or _current.get(folder)
    active = pick if pick in recs else (meta.get("active_recording") if meta.get("active_recording") in recs
                                        else (recs[-1] if recs else None))
    events = _read_json(os.path.join(path, active), []) if active else []
    taps = sum(1 for e in events if e.get("pressed") is True)
    return {
        "folder": folder,
        "name": folder,
        "recordings": recs,
        "count": len(recs),
        "active_recording": active,
        "events": events,
        "gestures": taps,
        "duration": events[-1]["time"] if events else 0.0,
        "is_smart": False,
    }


def recordings(folder):
    """[{file, when, actions, duration}] of every recording in the folder, oldest first."""
    if smart_attack.is_smart_attack(folder):
        return [{"file": "smart_auto_deploy", "when": "Built-in AI", "actions": 0, "duration": 30.0}]
    path = os.path.join(attacks_dir(), folder)
    out = []
    for f in _rec_files(path) if os.path.isdir(path) else []:
        ev = _read_json(os.path.join(path, f), [])
        when = f[4:-5]                                  # rec_26-09-27-20-58-51 -> 26-09-27 20:58
        parts = when.split("-")
        label = f"20{parts[0]}-{parts[1]}-{parts[2]}  {parts[3]}:{parts[4]}" if len(parts) >= 5 else when
        out.append({"file": f, "when": label, "actions": sum(1 for e in ev if e.get("pressed") is True),
                    "duration": ev[-1]["time"] if ev else 0.0})
    return out


def choose(folder):
    """Pick one recording of the folder at random for the next attack. Returns its file name or None."""
    if smart_attack.is_smart_attack(folder):
        _current[folder] = "smart_auto_deploy"
        return "smart_auto_deploy"
    path = os.path.join(attacks_dir(), folder)
    recs = _rec_files(path) if os.path.isdir(path) else []
    if not recs:
        _current.pop(folder, None)
        return None
    _current[folder] = random.choice(recs)
    return _current[folder]


def list_all():
    smart = [load(preset) for preset in smart_attack.SMART_PRESETS]
    base = attacks_dir()
    if not base or not os.path.isdir(base):
        return [a for a in smart if a]
    out = [load(f) for f in sorted(os.listdir(base))]
    return [a for a in smart if a] + [a for a in out if a]


def safe_folder(name):
    """A folder name Windows accepts."""
    return re.sub(r'[\/:*?"<>|]', "", name or "").strip().rstrip(".")


def create(name):
    """New empty attack folder. Returns its name; ValueError if the name is bad or taken."""
    folder = safe_folder(name)
    if not folder:
        raise ValueError("Type a name for the folder.")
    path = os.path.join(attacks_dir(), folder)
    if os.path.exists(path):
        raise ValueError(f"'{folder}' already exists.")
    os.makedirs(path)
    return folder


def rename(folder, new_name):
    """Rename the attack folder itself. Returns the new folder name; ValueError if the name is bad or taken."""
    if smart_attack.is_smart_attack(folder):
        return folder
    new = safe_folder(new_name)
    if not new:
        raise ValueError("Type a name for the folder.")
    if new == folder:
        return folder
    dst = os.path.join(attacks_dir(), new)
    if os.path.exists(dst):
        raise ValueError(f"'{new}' already exists.")
    os.rename(os.path.join(attacks_dir(), folder), dst)
    meta_path = os.path.join(dst, "meta.json")
    meta = _read_json(meta_path, None)
    if meta is not None:
        meta["name"] = new
        _write_json(meta_path, meta)
    if config.get("active_attack") == folder:
        config.update(active_attack=new)
    _current.pop(folder, None)
    return new


def delete(folder):
    if smart_attack.is_smart_attack(folder):
        return
    shutil.rmtree(os.path.join(attacks_dir(), folder))
    _current.pop(folder, None)
    if config.get("active_attack") == folder:
        config.update(active_attack=None)


def delete_recording(folder, rec):
    if smart_attack.is_smart_attack(folder):
        return
    os.remove(os.path.join(attacks_dir(), folder, rec))
    if _current.get(folder) == rec:
        _current.pop(folder, None)


def save_recording(folder, events):
    """Store a new recording in the folder. Returns its file name."""
    if smart_attack.is_smart_attack(folder):
        raise ValueError("Cannot save custom recordings into built-in Smart Auto Deploy.")
    path = os.path.join(attacks_dir(), folder)
    os.makedirs(path, exist_ok=True)
    name = time.strftime("rec_%y-%m-%d-%H-%M-%S.json")
    _write_json(os.path.join(path, name), events)
    return name


def _write_json(path, data):
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=4)
    os.replace(tmp, path)


def open_folder(folder=""):
    if smart_attack.is_smart_attack(folder):
        folder = ""
    subprocess.Popen(["explorer", os.path.normpath(os.path.join(attacks_dir(), folder))])
