"""Compile core Macroribai modules into native `.pyd` C extensions via Cython.

Protects the licensing client and core bot engines from plain-text `.py` edits before
packaging a customer release (`python tools/build_package.py --compile`).

Requirements on the build machine only (end users do NOT need a compiler):
    pip install cython setuptools
    + Microsoft Visual C++ Build Tools (`winget install Microsoft.VisualStudio.2022.BuildTools`)
"""
from __future__ import annotations

import os
import shutil
import subprocess
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

# Package relative paths (forward slashes) whose `.py` sources are replaced with
# compiled `.pyd` binaries when `--compile` builds run.
PROTECTED_MODULES = (
    "macroribai/licensing.py",
    "macroribai/bot/flow.py",
    "macroribai/smart_attack.py",
    "macroribai/walls.py",
    "macroribai/loot.py",
    "macroribai/leftovers.py",
    "macroribai/treasure.py",
    "macroribai/device.py",
)


def compile_tree(stage_root: str) -> dict[str, str]:
    """Compile PROTECTED_MODULES inside `stage_root`, returning {rel_py: compiled_pyd_abs_path}."""
    import struct
    if sys.version_info[:2] != (3, 10) or struct.calcsize("P") * 8 != 64:
        raise SystemExit(
            f"Compiled releases require 64-bit Python 3.10 (got Python {sys.version_info.major}.{sys.version_info.minor} "
            f"{struct.calcsize('P') * 8}-bit). Run with `py -3.10`."
        )
    try:
        import Cython  # noqa: F401
    except ImportError as exc:
        raise SystemExit(
            "Cython is not installed. Run:\n"
            "  pip install cython setuptools\n"
            "and ensure Microsoft C++ Build Tools are installed."
        ) from exc

    staging_pkg = os.path.join(stage_root, "macroribai")
    lic_path = os.path.join(staging_pkg, "licensing.py")
    if os.path.exists(lic_path):
        with open(lic_path, "r", encoding="utf-8") as fh:
            src = fh.read()
        src = src.replace("COMPILED_REQUIRED = False", "COMPILED_REQUIRED = True")
        with open(lic_path, "w", encoding="utf-8") as fh:
            fh.write(src)

    ext_pairs = []
    for rel in PROTECTED_MODULES:
        mod_name = rel[:-3].replace("/", ".")
        ext_pairs.append((mod_name, os.path.join(stage_root, *rel.split("/"))))

    setup_code = f"""
from setuptools import Extension, setup
from Cython.Build import cythonize

extensions = [
    Extension(name, [path])
    for name, path in {ext_pairs!r}
]
setup(
    name="macroribai_protected",
    ext_modules=cythonize(extensions, compiler_directives={{"language_level": "3"}}),
)
"""
    setup_file = os.path.join(stage_root, "_setup_cython.py")
    with open(setup_file, "w", encoding="utf-8") as fh:
        fh.write(setup_code)

    proc = subprocess.run(
        [sys.executable, setup_file, "build_ext", "--inplace"],
        cwd=stage_root,
        capture_output=True,
        text=True,
    )
    if proc.returncode != 0:
        raise SystemExit(
            "Cython .pyd compilation failed (check Visual Studio C++ Build Tools):\n"
            + (proc.stdout + proc.stderr)[-2000:]
        )

    out: dict[str, str] = {}
    for rel in PROTECTED_MODULES:
        rel_dir = os.path.dirname(rel)
        stem = os.path.splitext(os.path.basename(rel))[0]
        target_dir = os.path.join(stage_root, *rel_dir.split("/"))
        matches = [
            f for f in os.listdir(target_dir)
            if f.startswith(stem + ".") and f.lower().endswith(".pyd")
        ]
        if not matches:
            raise SystemExit(f"Expected compiled .pyd missing for {rel}")
        out[rel] = os.path.join(target_dir, matches[0])
    return out


def stage_and_compile() -> tuple[str, dict[str, str]]:
    """Copy `macroribai/` to a temp staging directory and compile protected modules cleanly."""
    stage = tempfile.mkdtemp(prefix="mr_cython_")
    shutil.copytree(os.path.join(ROOT, "macroribai"), os.path.join(stage, "macroribai"))
    compiled = compile_tree(stage)
    return stage, compiled


if __name__ == "__main__":
    stage_dir, artifacts = stage_and_compile()
    try:
        print(f"Compiled {len(artifacts)} protected module(s):")
        for rel, pyd in artifacts.items():
            print(f"  {rel} -> {os.path.basename(pyd)}")
    finally:
        shutil.rmtree(stage_dir, ignore_errors=True)
