"""Settings load/save. Thread-safe and atomic so the JSON can never be half-written."""
import copy
import json
import os
import threading

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SETTINGS_PATH = os.path.join(ROOT, "macroribai_settings.json")

DEFAULTS = {
    "adb_path": r"C:\LDPlayer\LDPlayer9\adb.exe",
    "device": "emulator-5554",
    "screen_w": 1280,
    "screen_h": 720,
    "game_region": None,  # [x, y, w, h] screen pixels of the LDPlayer game area
    "adb_mode": False,    # background mode: look at the game and touch it over ADB (LDPlayer may be covered)
    "min_gold": 1_000_000,
    "min_elixir": 1_000_000,
    "min_dark": 0,
    "zoom_out_steps": 10,  # Ctrl+scroll notches on the home village before attacking
    "auto_end_enabled": True,  # surrender at auto_end_percent destruction, then Return Home
    "auto_end_percent": 50,
    "no_end_gold": 0,        # don't auto end when the base has at least this much (0 = ignore)
    "no_end_elixir": 0,
    "no_end_dark": 0,
    "auto_stop_enabled": False,  # stop the bot when MY loot reaches these (0 = ignore)
    "auto_stop_mode": "any",
    "auto_stop_gold": 0,
    "auto_stop_elixir": 0,
    "auto_stop_dark": 0,
    "loot_mode": "any",  # "any" = one resource is enough, "all" = every set minimum must be met
    "stats_total": {"seconds": 0.0, "attacks": 0, "walls": 0},   # all-time stats (Settings > Stats)
    "stats_last_run": None,      # the last run, kept so it shows after reopening the app
    "auto_shutdown_enabled": False,
    "auto_shutdown_hours": 5.0,
    "auto_shutdown_pc": False,   # also turn the PC off (60 s warning, cancel with: shutdown /a)
    "pc_off_on_stop": False,     # turn the PC off when the bot stops by itself (loot reached, error...)
    "popups": ["star_bonus"],    # snips of popups to close (plus any snip named popup_...)
    "reward_enabled": False,     # event: 'Pick a Reward' cards during battle (Settings > Update)
    "reward_prefer": "loot",     # "loot" or "troops"
    "reward_troops": "",         # favourite troops, comma separated, best first
    "reward_fallback": "most",
    "reward_loot_types": ["gold", "elixir"],   # loot cards worth taking (never Dark, never a Full! one)
    "leftovers_enabled": False,  # after the recording, deploy troops still left in the troop bar
    "leftovers_path": None,      # [[rx, ry], ...] drag path for leftovers (Settings > Update)
    "leftovers_drag_sec": 1.5,   # seconds per drag along the path
    "leftovers_repeats": 5,      # drags per card at most   # no loot and none from the list: "most" troops or "first" card
    "wall_upgrade_enabled": False,
    "wall_confirm_check": False,   # check the total in the Upgrade Walls window before Okay (off for now)
    "wall_min_gold": 0,     # upgrade walls with gold when my gold is at least this (0 = off)
    "wall_min_elixir": 0,   # upgrade walls with elixir when my elixir is at least this (0 = off)
    "wall_mode": "any",     # "any": each resource on its own amount · "all": only when every set amount is met
    "snips": {},  # name -> {"file", "rel": [rx, ry, rw, rh] of game area, "base": [w, h]}
    "points": {},  # name -> {"rel": [rx, ry] of game area, "file": thumbnail}
    "wall_grid": None,  # {"x", "y", "w", "h", "rows", "split_pct"} in emulator pixels
    "active_attack": "4 valk eq",  # folder name inside attacks_dir
    "attacks_dir": r"C:\Users\Administrator\Desktop\TelegramBot\macroribai\attacks",
}

_lock = threading.Lock()
_data = None


def _merge(defaults, loaded):
    out = copy.deepcopy(defaults)
    out.update(loaded or {})
    return out


def load():
    """Return a copy of settings (loaded from disk once, then cached)."""
    global _data
    with _lock:
        if _data is None:
            loaded = {}
            if os.path.exists(SETTINGS_PATH):
                try:
                    with open(SETTINGS_PATH, "r", encoding="utf-8") as f:
                        loaded = json.load(f)
                except (OSError, ValueError):
                    # Keep the broken file for inspection instead of overwriting it silently.
                    os.replace(SETTINGS_PATH, SETTINGS_PATH + ".broken")
            _data = _merge(DEFAULTS, loaded)
        return copy.deepcopy(_data)


def get(key):
    return load()[key]


def update(**changes):
    """Apply changes and save atomically (write .tmp, then os.replace)."""
    global _data
    load()
    with _lock:
        _data.update(changes)
        tmp = SETTINGS_PATH + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(_data, f, indent=2)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, SETTINGS_PATH)
        return copy.deepcopy(_data)
