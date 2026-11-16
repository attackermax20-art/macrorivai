"""Build the zip for other people:  python tools/build_package.py
Puts Macroribai-vX.Y.Z.zip in the release folder. Only the program, the snips / click points, one attack and a clean
settings file go in - never your recordings, logs, profiles, presets, history or personal settings."""
import json
import os
import shutil
import sys
import zipfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
from macroribai import config  # noqa: E402

VERSION = open(os.path.join(ROOT, "VERSION"), encoding="utf-8").read().strip()
RELEASE = os.path.join(ROOT, "release")
os.makedirs(RELEASE, exist_ok=True)
OUT = os.path.join(RELEASE, f"Macroribai-v{VERSION}.zip")
ATTACK = "4 valk eq"
DEFAULT_ATTACK = "⚡ Smart Auto Deploy (4-Sides Surround)"
KEEP = ("snips", "points", "wall_grid", "zoom_out_steps", "screen_w", "record_size", "game_region")   # tuned, not personal
SKIP_DIRS = {"__pycache__"}
MANAGED_EXCLUDED_FILES = {
    "macroribai_settings.json", "start_presets.json", "update_snips.json",
    "managed_files.json", "managed_files.next.json",
}
MANAGED_EXCLUDED_PREFIXES = (
    "attacks/", "recordings/", "logs/", "profiles/", "debug/", "reports/",
    "macroribai/templates/", "macroribai/points/",
)


def managed_package_files(names):
    """Return package-owned files; user-created/runtime paths are deliberately absent."""
    managed = []
    for name in names:
        path = name.replace("\\", "/")
        if not path.startswith("Macroribai/") or path.endswith("/"):
            continue
        rel = path[len("Macroribai/"):]
        if rel in MANAGED_EXCLUDED_FILES or rel.startswith(MANAGED_EXCLUDED_PREFIXES):
            continue
        managed.append(rel)
    return sorted(set(managed))


def add_tree(z, src, dst):
    for d, dirs, files in os.walk(src):
        dirs[:] = [x for x in dirs if x not in SKIP_DIRS]
        for f in files:
            if f.endswith((".pyc", ".tmp", ".broken")):
                continue
            full = os.path.join(d, f)
            z.write(full, os.path.join("Macroribai", dst, os.path.relpath(full, src)))


GENERIC_BAT = (
    '@echo off\r\n'
    'cd /d "%~dp0"\r\n'
    'if not exist "venv\\Scripts\\pythonw.exe" (\r\n'
    '  echo Run Setup.bat first.\r\n'
    '  pause\r\n'
    '  exit /b 1\r\n'
    ')\r\n'
    'start "" "venv\\Scripts\\pythonw.exe" main.py\r\n'
)


def main():
    with open(os.path.join(ROOT, "macroribai_settings.json"), encoding="utf-8") as f:
        mine = json.load(f)
    clean = {k: mine[k] for k in KEEP if k in mine}
    clean.update(adb_mode=True, active_attack=DEFAULT_ATTACK, device="emulator-5554", device_chosen=False, hide_snips=True, tutorial_completed=False)      # ADB (background) mode from the start
    if os.path.exists(OUT):
        os.remove(OUT)
    with zipfile.ZipFile(OUT, "w", zipfile.ZIP_DEFLATED) as z:
        for name in ("main.py", "requirements.txt", "VERSION", "Setup.bat", "debug_tutorial.py", "debug_tutorial.bat"):
            p = os.path.join(ROOT, name)
            if os.path.exists(p):
                z.write(p, os.path.join("Macroribai", name))
        z.writestr("Macroribai/Macroribai.bat", GENERIC_BAT)
        add_tree(z, os.path.join(ROOT, "macroribai"), "macroribai")
        add_tree(z, os.path.join(ROOT, "docs"), "docs")
        add_tree(z, os.path.join(config.get("attacks_dir"), ATTACK), os.path.join("attacks", ATTACK))
        z.writestr("Macroribai/macroribai_settings.json", json.dumps(clean, indent=2, ensure_ascii=False))
        z.writestr("Macroribai/update_snips.json", json.dumps({"snips": mine.get("snips", {}), "points": mine.get("points", {})},
                                                              indent=2, ensure_ascii=False))     # for the update installer
        models = os.path.join(os.path.expanduser("~"), ".EasyOCR", "model")
        for m in ("craft_mlt_25k.pth", "english_g2.pth"):
            if os.path.exists(os.path.join(models, m)):
                z.write(os.path.join(models, m), os.path.join("Macroribai", "models", m))
        z.writestr("Macroribai/managed_files.next.json", json.dumps(
            {"version": VERSION, "files": managed_package_files(z.namelist())}, indent=2))
    print(f"{OUT}  ({os.path.getsize(OUT) / 1e6:.0f} MB)")


if __name__ == "__main__":
    main()
