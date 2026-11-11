"""Build the full no-download Windows installer and wrap it in one ZIP.

Usage: python tools/build_offline_installer.py

The generated ZIP contains one EXE.  That EXE ships Python 3.10 plus every
wheel required by Macroribai, installs only from local files, preserves user
data on updates, and creates the normal Desktop/Start Menu shortcuts.
"""
from __future__ import annotations

import hashlib
import os
import shutil
import subprocess
import sys
import tempfile
import urllib.request
import zipfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "tools"))

import build_installer  # noqa: E402
import build_package  # noqa: E402


RELEASE = build_package.RELEASE
CACHE = os.path.join(RELEASE, ".offline_cache")
WHEELS = os.path.join(CACHE, "wheels")
PYTHON_EXE = os.path.join(CACHE, "python-3.10.11-amd64.exe")
PYTHON_URL = "https://www.python.org/ftp/python/3.10.11/python-3.10.11-amd64.exe"
EXE_NAME = f"Install Macroribai Full v{build_package.VERSION}.exe"
ZIP_NAME = f"Macroribai-Full-Offline-v{build_package.VERSION}.zip"


def _download_python() -> None:
    if os.path.getsize(PYTHON_EXE) > 20_000_000 if os.path.exists(PYTHON_EXE) else False:
        print("Bundled Python: cached")
        return
    os.makedirs(CACHE, exist_ok=True)
    partial = PYTHON_EXE + ".part"
    if os.path.exists(partial):
        os.remove(partial)
    print("Downloading Python 3.10.11 installer...")
    urllib.request.urlretrieve(PYTHON_URL, partial)
    if os.path.getsize(partial) < 20_000_000:
        raise RuntimeError("downloaded Python installer is unexpectedly small")
    os.replace(partial, PYTHON_EXE)


def _download_wheels() -> None:
    os.makedirs(WHEELS, exist_ok=True)
    print("Resolving and downloading Windows/Python 3.10 wheels...")
    cmd = [
        sys.executable, "-m", "pip", "download",
        "--dest", WHEELS,
        "--only-binary=:all:",
        "--platform", "win_amd64",
        "--python-version", "310",
        "--implementation", "cp",
        "--abi", "cp310",
        "-r", os.path.join(ROOT, "requirements.txt"),
    ]
    subprocess.check_call(cmd, cwd=ROOT)
    wheels = [name for name in os.listdir(WHEELS) if name.lower().endswith(".whl")]
    if not wheels:
        raise RuntimeError("pip produced no offline wheels")
    print(f"Offline wheelhouse: {len(wheels)} files, "
          f"{sum(os.path.getsize(os.path.join(WHEELS, n)) for n in wheels) / 1e6:.0f} MB")


def _sha256(path: str) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as src:
        for block in iter(lambda: src.read(1024 * 1024), b""):
            h.update(block)
    return h.hexdigest().upper()


def main() -> None:
    if not build_installer.ISCC:
        raise SystemExit("Inno Setup 6 not found")
    os.makedirs(RELEASE, exist_ok=True)
    _download_python()
    _download_wheels()
    build_package.main()

    stage = tempfile.mkdtemp(prefix="mr_offline_stage_")
    try:
        with zipfile.ZipFile(build_package.OUT) as archive:
            archive.extractall(stage)
        app = os.path.join(stage, "Macroribai")
        offline = os.path.join(app, "offline")
        os.makedirs(offline, exist_ok=True)
        shutil.copy2(PYTHON_EXE, os.path.join(offline, "python310.exe"))
        shutil.copytree(WHEELS, os.path.join(offline, "wheels"), dirs_exist_ok=True)
        # A requirements-file index directive is processed after pip's command-
        # line flags and can re-enable a network index. The offline copy contains
        # package requirements only; Setup also uses --no-index and --no-cache-dir.
        with open(os.path.join(ROOT, "requirements.txt"), encoding="utf-8") as src:
            offline_requirements = "".join(
                line for line in src if not line.lstrip().startswith(("--index-url", "--extra-index-url"))
            )
        with open(os.path.join(offline, "requirements-offline.txt"), "w", encoding="utf-8") as out:
            out.write(offline_requirements)
        build_installer.make_images(stage)

        iss = build_installer.ISS
        iss = iss.replace("Macroribai-Update-v@VERSION@", "Install Macroribai Full v@VERSION@")
        iss = iss.replace(
            "This single file installs Macroribai on a new PC or safely updates an existing copy.%n%n"
            "Your settings, presets, attacks, recordings and logs are kept.%n%nBefore you continue:%n"
            "  - LDPlayer 9 is installed%n  - You have internet (up to about 1 GB on a new PC)%n"
            "  - A new install can take 10-20 minutes%n%nTemporary download/setup errors are retried automatically.",
            "This full package installs Macroribai without downloading Python libraries.%n%n"
            "Your settings, presets, attacks, recordings and logs are kept.%n%nBefore you continue:%n"
            "  - Extract the complete ZIP first%n  - LDPlayer 9 is installed%n"
            "  - Keep about 3 GB of free disk space%n%nInstallation uses only files included in this package."
        )
        iss = iss.replace("ExtraDiskSpaceRequired=1400000000", "ExtraDiskSpaceRequired=3000000000")
        iss = iss.replace("@VERSION@", build_package.VERSION).replace("@STAGE@", stage).replace("@OUT@", RELEASE)
        iss_path = os.path.join(stage, "macroribai-full-offline.iss")
        with open(iss_path, "w", encoding="utf-8-sig") as out:
            out.write(iss)
        result = subprocess.run([build_installer.ISCC, "/Q", iss_path], capture_output=True, text=True)
        if result.returncode:
            raise SystemExit((result.stdout + result.stderr)[-3000:])
    finally:
        shutil.rmtree(stage, ignore_errors=True)

    exe = os.path.join(RELEASE, EXE_NAME)
    if not os.path.exists(exe):
        raise RuntimeError(f"offline installer was not produced: {exe}")
    zip_path = os.path.join(RELEASE, ZIP_NAME)
    if os.path.exists(zip_path):
        os.remove(zip_path)
    # The EXE is already LZMA-compressed; storing it avoids wasting many minutes
    # trying to compress incompressible bytes again.
    with zipfile.ZipFile(zip_path, "w", compression=zipfile.ZIP_STORED, allowZip64=True) as archive:
        archive.write(exe, EXE_NAME)
        archive.writestr("README - INSTALL.txt",
                         "1. Extract this entire ZIP.\r\n"
                         f"2. Open {EXE_NAME}.\r\n"
                         "3. Finish the installer. No library download is required.\r\n"
                         "4. Search Windows for Macroribai or use the Desktop shortcut.\r\n")
    print(exe)
    print(f"SHA256 { _sha256(exe) }")
    print(f"{zip_path} ({os.path.getsize(zip_path) / 1e9:.2f} GB)")


if __name__ == "__main__":
    main()
