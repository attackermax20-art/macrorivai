"""Build the zip for other people:  python tools/build_package.py
Puts Macrorivai-vX.Y.Z.zip in the release folder. Only the program, the snips / click points, one attack and a clean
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
OUT = os.path.join(RELEASE, f"Macrorivai-v{VERSION}.zip")
ATTACK = "4 valk eq"
DEFAULT_ATTACK = "⚡ Smart Auto Deploy (4-Sides Surround)"
KEEP = ("snips", "points", "wall_grid", "screen_w", "record_size")   # tuned, not personal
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
        if not path.startswith("Macrorivai/") or path.endswith("/"):
            continue
        rel = path[len("Macrorivai/"):]
        if rel in MANAGED_EXCLUDED_FILES or rel.startswith(MANAGED_EXCLUDED_PREFIXES):
            continue
        managed.append(rel)
    return sorted(set(managed))


def add_tree(z, src, dst, *, exclude_rels=()):
    excluded = {r.replace("\\", "/") for r in exclude_rels}
    for d, dirs, files in os.walk(src):
        dirs[:] = [x for x in dirs if x not in SKIP_DIRS]
        for f in files:
            if f.endswith((".pyc", ".tmp", ".broken", ".c")):
                continue
            full = os.path.join(d, f)
            rel_dst = os.path.join(dst, os.path.relpath(full, src)).replace("\\", "/")
            if rel_dst in excluded:
                continue
            z.write(full, os.path.join("Macrorivai", rel_dst))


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


def main(argv=None):
    import argparse
    import tempfile
    from macroribai import licensing
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    import compile_protected

    ap = argparse.ArgumentParser(description="Package Macrorivai release zip")
    ap.add_argument("--compile", action="store_true", help="Compile protected core modules to Cython .pyd binaries")
    ap.add_argument("--allow-unlicensed", action="store_true", help="Allow building even if LICENSE_SERVER_URL is not set")
    args = ap.parse_args([] if argv is None else argv)

    if not licensing.is_configured() and not args.allow_unlicensed:
        raise SystemExit(
            "License server is not configured in macroribai/licensing.py "
            "(deploy server/cloudflare-worker & set LICENSE_SERVER_URL + PUBLIC_KEY_B64, "
            "or pass --allow-unlicensed for an internal dev zip)."
        )

    stage_dir = None
    src_pkg = os.path.join(ROOT, "macroribai")
    excluded_sources = ()
    if args.compile:
        stage_dir, compiled = compile_protected.stage_and_compile()
        src_pkg = os.path.join(stage_dir, "macroribai")
        excluded_sources = tuple(compiled.keys())

    try:
        with open(os.path.join(ROOT, "macroribai_settings.json"), encoding="utf-8") as f:
            mine = json.load(f)
        clean = {k: mine[k] for k in KEEP if k in mine}
        clean.update(
            adb_mode=True,
            active_attack=DEFAULT_ATTACK,
            device="emulator-5554",
            device_chosen=False,
            hide_snips=True,
            tutorial_completed=False,
            game_region=None,
            zoom_out_steps=config.DEFAULTS["zoom_out_steps"],
        )      # ADB (background) mode from the start
        if os.path.exists(OUT):
            os.remove(OUT)
        with zipfile.ZipFile(OUT, "w", zipfile.ZIP_DEFLATED) as z:
            for name in ("main.py", "requirements.txt", "VERSION", "Setup.bat"):
                p = os.path.join(ROOT, name)
                if os.path.exists(p):
                    z.write(p, os.path.join("Macrorivai", name))
            z.writestr("Macrorivai/Macrorivai.bat", GENERIC_BAT)
            add_tree(z, src_pkg, "macroribai", exclude_rels=excluded_sources)
            add_tree(z, os.path.join(ROOT, "docs"), "docs")
            atk_src = os.path.join(ROOT, "attacks", ATTACK)
            if not os.path.isdir(atk_src):
                atk_src = os.path.join(config.get("attacks_dir"), ATTACK)
            add_tree(z, atk_src, os.path.join("attacks", ATTACK))
            z.writestr("Macrorivai/macroribai_settings.json", json.dumps(clean, indent=2, ensure_ascii=False))
            z.writestr("Macrorivai/update_snips.json", json.dumps({"snips": mine.get("snips", {}), "points": mine.get("points", {})},
                                                                  indent=2, ensure_ascii=False))     # for the update installer
            models = os.path.join(os.path.expanduser("~"), ".EasyOCR", "model")
            for m in ("craft_mlt_25k.pth", "english_g2.pth"):
                mp = os.path.join(models, m)
                if os.path.exists(mp):
                    z.write(mp, os.path.join("Macrorivai", "models", m))
                else:
                    print(f"Warning: EasyOCR model missing from bundle cache: {mp}")
            z.writestr("Macrorivai/managed_files.next.json", json.dumps(
                {"version": VERSION, "files": managed_package_files(z.namelist())}, indent=2))
        print(f"{OUT}  ({os.path.getsize(OUT) / 1e6:.0f} MB)")
    finally:
        if stage_dir:
            shutil.rmtree(stage_dir, ignore_errors=True)


if __name__ == "__main__":
    main()
