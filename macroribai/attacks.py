"""Recorded attacks: one folder per attack with meta.json + rec_*.json recordings.

meta.json: {"name", "active_recording", "zoom_out_before_play"}
recording: list of mouse events {"time", "rx", "ry", "button"/"type", "pressed"} relative to the game area.
"""
import json
import os
import shutil
import subprocess

from . import config


def attacks_dir():
    return config.get("attacks_dir")


def _read_json(path, default):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return default


def load(folder):
    """One attack's info, or None if the folder is not an attack."""
    path = os.path.join(attacks_dir(), folder)
    if not os.path.isdir(path):
        return None
    meta = _read_json(os.path.join(path, "meta.json"), {})
    recs = sorted(f for f in os.listdir(path) if f.startswith("rec_") and f.endswith(".json"))
    active = meta.get("active_recording") if meta.get("active_recording") in recs else (recs[-1] if recs else None)
    events = _read_json(os.path.join(path, active), []) if active else []
    taps = sum(1 for e in events if e.get("pressed") is True)
    return {
        "folder": folder,
        "name": meta.get("name") or folder,
        "recordings": recs,
        "active_recording": active,
        "events": events,
        "gestures": taps,
        "duration": events[-1]["time"] if events else 0.0,
    }


def list_all():
    base = attacks_dir()
    if not base or not os.path.isdir(base):
        return []
    out = [load(f) for f in sorted(os.listdir(base))]
    return [a for a in out if a]


def rename(folder, new_name):
    """Changes the display name in meta.json (the folder keeps its name)."""
    path = os.path.join(attacks_dir(), folder, "meta.json")
    meta = _read_json(path, {})
    meta["name"] = new_name
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(meta, f, indent=4)
    os.replace(tmp, path)


def delete(folder):
    shutil.rmtree(os.path.join(attacks_dir(), folder))
    if config.get("active_attack") == folder:
        config.update(active_attack=None)


def open_folder(folder=""):
    subprocess.Popen(["explorer", os.path.normpath(os.path.join(attacks_dir(), folder))])
