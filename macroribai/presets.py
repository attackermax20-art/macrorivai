"""Start presets: named sets of the Play (Start) window's values - e.g. one for Onyx, one for Ashy.

One shared file (start_presets.json), so every bot (every LDPlayer) sees the same list. Each bot remembers which
preset it used last (config "start_preset"). The 'turn off the PC' tick is never part of a preset.
"""
import json
import os

from . import config

PATH = os.path.join(config.ROOT, "start_presets.json")


def load():
    """{name: {setting: value}}, in the order they were saved (empty when there is none)."""
    try:
        with open(PATH, "r", encoding="utf-8") as f:
            data = json.load(f)
    except (OSError, ValueError):
        return {}
    return {str(k): v for k, v in data.items() if isinstance(v, dict)} if isinstance(data, dict) else {}


def _write(data):
    tmp = PATH + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2, ensure_ascii=False)
    os.replace(tmp, PATH)


def save(name, values):
    data = load()
    data[name] = values
    _write(data)


def delete(name):
    data = load()
    if data.pop(name, None) is not None:
        _write(data)
