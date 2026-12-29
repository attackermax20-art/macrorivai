"""Settings load/save. Thread-safe and atomic so the JSON can never be half-written."""
import copy
import json
import os
import re
import sys
import threading

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
MAIN_SETTINGS = os.path.join(ROOT, "macroribai_settings.json")


def _arg(name):
    for i, x in enumerate(sys.argv):
        if x == name and i + 1 < len(sys.argv):
            return sys.argv[i + 1]
        if x.startswith(name + "="):
            return x.split("=", 1)[1]
    return None


# One more LDPlayer = one more copy of the app: `main.py --instance NAME --device emulator-5556 --slot 1`.
# Each has its own settings (profiles/NAME.json), logs, history, recordings and selected input mode.
def _safe(text):
    return re.sub(r'[\\/:*?"<>|]', "", text or "").strip()


# A bot is known by its LDPlayer's ADB device (emulator-5558), never by the LDPlayer's name: you can rename an
# LDPlayer and the bot, its settings, history and recordings stay the same. LABEL is just the name to show.
DEVICE_ARG = _arg("--device")
INPUT_MODE = (_arg("--input-mode") or "").strip().lower()
INSTANCE = _safe(DEVICE_ARG) if (_arg("--instance") and DEVICE_ARG) else _safe(_arg("--instance"))
LABEL = (_arg("--label") or _arg("--instance") or "").strip()
SLOT = int(_arg("--slot") or 0)
SETTINGS_PATH = os.path.join(ROOT, "profiles", INSTANCE + ".json") if INSTANCE else MAIN_SETTINGS
# What is really only ONE bot's (its LDPlayer, its stats, no PC power-off / screen overlays / monitor). Every other
# setting - snips, click points, loot targets, attack, fast forward, events, sounds... - follows the main app,
# so whatever the main app has, the other bots have too.
PER_BOT_KEYS = frozenset((
    "device", "device_chosen", "adb_mode", "game_region", "stats_total", "stats_last_run", "start_preset",
    "pc_off_on_stop", "pc_off_on_error", "auto_shutdown_pc", "monitor_on", "monitor_pos", "monitor_alpha",
    "monitor_pin", "monitor_folded",
    "bug_report_auto_send",
    "min_gold", "min_elixir", "min_dark", "loot_mode", "active_attack", "event_extra_troops_enabled",
    "auto_end_enabled", "auto_end_percent", "no_end_gold", "no_end_elixir", "no_end_dark",
    "wall_upgrade_enabled", "wall_mode", "wall_min_gold", "wall_min_elixir",
    "auto_stop_enabled", "auto_stop_mode", "auto_stop_gold", "auto_stop_elixir", "auto_stop_dark",
    "auto_stop_full_gold", "auto_stop_full_elixir", "auto_stop_full_dark", "auto_stop_no_walls",
    "auto_shutdown_enabled", "auto_shutdown_hours", "auto_shutdown_text", "auto_shutdown_full_loot",
))

DEFAULTS = {
    "adb_path": r"C:\LDPlayer\LDPlayer9\adb.exe",
    "device": "emulator-5554",
    "hide_snips": False,         # the copy for other people: no Snips / Click Points pages, no debug button
    "tutorial_completed": False, # first-time walkthrough tutorial
    "device_chosen": True,       # False in the package for other people: the first run picks the right LDPlayer
    "screen_w": 1280,
    "screen_h": 720,
    "game_region": None,  # [x, y, w, h] screen pixels of the LDPlayer game area
    "record_size": "640x360",   # size of the live video kept for the recording (smaller = smoother)
    "monitor_on": False,      # system monitor card pinned on the screen
    "monitor_alpha": 0.78,    # how solid the monitor card is (scroll over it to change)
    "monitor_folded": False,  # the monitor is shown as one slim line (fits in the taskbar)
    "monitor_pin": False,     # keep the monitor on top of every window (off: other windows can cover it)
    "monitor_pos": None,      # [x, y] of the monitor card
    "save_video_any_stop": False,   # also save the recording when the bot stops by itself (loot reached...), not only on errors
    "bug_report_auto_send": False,  # opt in to sending detected reports when the macro stops
    "pc_off_on_error": False,    # turn the PC off when the bot stops because of an error (after saving the error video)
    "close_ld_on_stop": False,   # close this bot's LDPlayer (only its own, found by its ADB device) when the bot stops by itself
    "start_preset": "",          # the Start window preset this bot used last (presets: start_presets.json)
    "fast_forward": True,    # tap the 1x speed button once in every battle (plays at 2x)
    "end_stalled_battle": True,  # surrender if a valid destruction percentage stays unchanged for the stall timeout
    "stalled_battle_seconds": 12,  # seconds of unchanged destruction % before surrendering a stalled battle
    "auto_donate": False,        # donate troops/spells in Clan Chat using Elixir / Dark Elixir (never 1-Gem)
    "auto_donate_mode": "after_attack",  # "after_attack" | "when_full" | "watch_only"
    "sounds": True,           # beeps: target found, recording saved, emergency stop
    "show_overlays": True,   # loot numbers / wall labels drawn on the screen (off for extra LDPlayers)
    "adb_mode": True,     # default: background mode; turning it off confirms the visible game area before Start
    "min_gold": 1_000_000,
    "min_elixir": 1_000_000,
    "min_dark": 0,
    "zoom_out_steps": 12,  # zoom-out strength before attacking (ADB pinch passes or Ctrl+wheel fallback)
    "auto_end_enabled": True,  # surrender at auto_end_percent destruction, then Return Home
    "auto_end_percent": 50,
    "no_end_gold": 0,        # don't auto end when the base has at least this much (0 = ignore)
    "no_end_elixir": 0,
    "no_end_dark": 0,
    "auto_stop_enabled": False,  # stop the bot when MY loot reaches these (0 = ignore)
    "auto_stop_mode": "any",
    "auto_stop_full_gold": False, "auto_stop_full_elixir": False, "auto_stop_full_dark": False,   # "Max" ticks:
    # a storage that is full (two readings in a row the same, ending in 000) counts as reaching its stop target
    "auto_stop_gold": 0,
    "auto_stop_elixir": 0,
    "auto_stop_dark": 0,
    "auto_stop_no_walls": False,  # stop (and optionally turn off PC) after two empty wall scans in a row
    "loot_mode": "any",  # "any" = one resource is enough, "all" = every set minimum must be met
    "stats_total": {"seconds": 0.0, "attacks": 0, "walls": 0},   # all-time stats (Settings > Stats)
    "stats_last_run": None,      # the last run, kept so it shows after reopening the app
    "auto_shutdown_enabled": False,
    "auto_shutdown_hours": 5.0,
    "auto_shutdown_text": "",    # what was typed in "Stop after": hours (4.5, 4h30m) or a clock time (4 am, 16:30)
    "auto_shutdown_full_loot": False,  # when timer ends, pause walls and wait until readable storages are full
    "auto_shutdown_pc": False,   # also turn the PC off (60 s warning, cancel with: shutdown /a)
    "pc_off_on_stop": False,     # turn the PC off when the bot stops by itself (loot reached, error...)
    "popups": ["star_bonus"],    # snips of popups to close (plus any snip named popup_...)
    "treasure_enabled": True,    # event: Treasure Hunt (Claim Reward -> tap the chest -> Continue); harmless when no event
    "event_extra_troops_enabled": False,  # per-run Start toggle: skip the first base before reading loot
    "leftovers_enabled": False,  # after the recording, deploy troops still left in the troop bar
    "leftovers_path": None,      # [[rx, ry], ...] drag path for leftovers (Settings > Automation)
    "leftovers_points_mode": False,  # True = independent click spots; never interpolate between them
    "leftovers_drag_sec": 1.5,   # seconds per drag along the path
    "leftovers_repeats": 5,      # drags per card at most   # no loot and none from the list: "most" troops or "first" card
    "wall_upgrade_enabled": False,
    "wall_confirm_check": True,    # legacy setting; final wall total is always checked before Okay
    "wall_min_gold": 0,     # upgrade walls with gold when my gold is at least this (0 = off)
    "wall_min_elixir": 0,   # upgrade walls with elixir when my elixir is at least this (0 = off)
    "wall_mode": "any",     # "any": each resource on its own amount · "all": only when every set amount is met
    "snips": {},  # name -> {"file", "rel": [rx, ry, rw, rh] of game area, "base": [w, h]}
    "points": {},  # name -> {"rel": [rx, ry] of game area, "file": thumbnail}
    "wall_grid": None,  # {"x", "y", "w", "h", "rows", "split_pct"} in emulator pixels
    "active_attack": "⚡ Smart Auto Deploy (4-Sides Surround)",  # default Smart Auto-Deploy; saved custom attacks stay preserved
    # Manually calibrated debug troop-card boxes. Values are relative to the
    # current game area so they survive emulator moves and resizes.
    "attack_slot_box_overrides": {},
    "attacks_dir": os.path.join(ROOT, "attacks"),
}

_lock = threading.Lock()
_data = None


def _merge(defaults, loaded):
    out = copy.deepcopy(defaults)
    out.update(loaded or {})
    return out


def _instance_setup(data):
    """An extra LDPlayer follows shared automation settings but keeps its device, input mode and live window area."""
    try:
        with open(MAIN_SETTINGS, "r", encoding="utf-8") as f:
            main = json.load(f)
    except (OSError, ValueError):
        main = {}
    for key, value in main.items():
        if key not in PER_BOT_KEYS:
            data[key] = copy.deepcopy(value)
    dev = _arg("--device")
    if dev:
        data["device"] = dev
    if INPUT_MODE in ("adb", "screen"):
        data["adb_mode"] = INPUT_MODE == "adb"
    elif not os.path.exists(SETTINGS_PATH):
        data["adb_mode"] = True
    data.update(pc_off_on_stop=False, pc_off_on_error=False, auto_shutdown_pc=False)
    if not os.path.exists(SETTINGS_PATH):            # first start of this profile: its own numbers
        data.update(stats_total={"seconds": 0.0, "attacks": 0, "walls": 0}, stats_last_run=None)
        if main.get("active_attack"):
            data["active_attack"] = main["active_attack"]


def _adopt_old_profile():
    """Profiles used to be named after the LDPlayer (profiles/My LDPlayer.json). Move the newest one of this bot's
    device to the device name, with its logs and recordings, so a renamed LDPlayer keeps its history."""
    if not INSTANCE or not DEVICE_ARG or os.path.exists(SETTINGS_PATH):
        return
    folder = os.path.dirname(SETTINGS_PATH)
    if not os.path.isdir(folder):
        return
    found = []
    for name in os.listdir(folder):
        path = os.path.join(folder, name)
        if name.endswith(".json") and name[:-5] != INSTANCE:
            try:
                with open(path, "r", encoding="utf-8") as f:
                    if json.load(f).get("device") == DEVICE_ARG:
                        found.append((os.path.getmtime(path), name[:-5], path))
            except (OSError, ValueError):
                continue
    if not found:
        return
    _t, old, path = max(found)
    os.replace(path, SETTINGS_PATH)
    for parent in ("logs", "recordings"):
        src, dst = os.path.join(ROOT, parent, old), os.path.join(ROOT, parent, INSTANCE)
        if os.path.isdir(src) and not os.path.exists(dst):
            os.replace(src, dst)


try:
    _adopt_old_profile()
except OSError:
    pass


_main_mtime = [0.0]


def sync_from_main():
    """Extra bots: pick up changes made in the main app's settings while this bot is running. Returns True if
    something was read."""
    if not INSTANCE:
        return False
    try:
        mtime = os.path.getmtime(MAIN_SETTINGS)
        if mtime == _main_mtime[0]:
            return False
        with open(MAIN_SETTINGS, "r", encoding="utf-8") as f:
            main = json.load(f)
    except (OSError, ValueError):
        return False
    _main_mtime[0] = mtime
    load()
    with _lock:
        for key, value in main.items():
            if key not in PER_BOT_KEYS:
                _data[key] = copy.deepcopy(value)
    return True


def safe_child_path(base_dir, *parts):
    """Resolve `parts` under `base_dir` and reject path traversal outside `base_dir`."""
    base_abs = os.path.abspath(base_dir)
    target_abs = os.path.abspath(os.path.join(base_abs, *parts))
    if target_abs == base_abs or os.path.commonpath([base_abs, target_abs]) != base_abs:
        raise ValueError(f"Path escapes target folder: {target_abs}")
    return target_abs


def atomic_write_json(path, data, *, indent=2, ensure_ascii=True):
    """Write JSON atomically using a unique temp file and Windows PermissionError retries."""
    import time
    parent = os.path.dirname(os.path.abspath(path))
    if parent:
        os.makedirs(parent, exist_ok=True)
    tmp = f"{path}.{os.getpid()}.{threading.get_ident()}.tmp"
    try:
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(data, f, indent=indent, ensure_ascii=ensure_ascii)
            f.flush()
            try:
                os.fsync(f.fileno())
            except OSError:
                pass
        for attempt in range(6):
            try:
                os.replace(tmp, path)
                return
            except PermissionError:
                if attempt < 5:
                    time.sleep(0.025)
                    continue
                raise
    finally:
        try:
            if os.path.exists(tmp):
                os.remove(tmp)
        except OSError:
            pass


def _load_locked():
    """Return the cached config dict while holding `_lock`."""
    global _data
    if _data is None:
        import time
        loaded = {}
        if os.path.exists(SETTINGS_PATH):
            for attempt in range(4):
                try:
                    with open(SETTINGS_PATH, "r", encoding="utf-8") as f:
                        loaded = json.load(f)
                    break
                except (ValueError, json.JSONDecodeError):
                    # Keep genuinely corrupt JSON for inspection instead of overwriting it silently.
                    try:
                        os.replace(SETTINGS_PATH, SETTINGS_PATH + ".broken")
                    except OSError:
                        pass
                    loaded = {}
                    break
                except OSError:
                    if attempt < 3:
                        time.sleep(0.03)
                        continue
                    loaded = {}
        _data = _merge(DEFAULTS, loaded)
        if INSTANCE:
            fresh = not os.path.exists(SETTINGS_PATH)
            _instance_setup(_data)
            if fresh:                                # the profile exists from the first start
                atomic_write_json(SETTINGS_PATH, _data)
    return _data


def load():
    """Return a copy of settings (loaded from disk once, then cached)."""
    with _lock:
        return copy.deepcopy(_load_locked())


def get(key):
    """Return a copy of a single setting without deep-copying unrelated large keys."""
    with _lock:
        return copy.deepcopy(_load_locked()[key])


def update(**changes):
    """Apply changes and save atomically (write .tmp, then os.replace)."""
    global _data
    load()
    with _lock:
        _data.update(changes)
        atomic_write_json(SETTINGS_PATH, _data)
        return copy.deepcopy(_data)


def runtime_update(**changes):
    """Change live geometry/state without writing on every window resize tick."""
    global _data
    load()
    with _lock:
        _data.update(copy.deepcopy(changes))
        return copy.deepcopy(_data)
