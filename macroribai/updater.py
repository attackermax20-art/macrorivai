"""Post-install migration that preserves user data and removes obsolete app-owned files."""
import json
import os

from . import config, log, snips


_INSTALLED_MANIFEST = "managed_files.json"
_NEXT_MANIFEST = "managed_files.next.json"
_PROTECTED_FILES = frozenset(("macroribai_settings.json", "start_presets.json"))
_PROTECTED_PREFIXES = (
    "attacks/", "recordings/", "logs/", "profiles/", "debug/", "reports/",
    "macroribai/templates/", "macroribai/points/",
)


def _manifest(path):
    try:
        with open(path, "r", encoding="utf-8") as f:
            data = json.load(f)
        files = data.get("files") if isinstance(data, dict) else None
        if not isinstance(files, list):
            return None
        return {str(item).replace("\\", "/").strip("/") for item in files if str(item).strip("/")}
    except (OSError, ValueError, TypeError):
        return None


def _safe_managed_path(rel):
    """Resolve a manifest entry only when it stays inside the install and outside user-data paths."""
    rel = str(rel).replace("\\", "/").strip("/")
    if (not rel or rel in _PROTECTED_FILES or rel.startswith(_PROTECTED_PREFIXES)
            or any(part in ("", ".", "..") for part in rel.split("/"))):
        return None
    root = os.path.abspath(config.ROOT)
    path = os.path.abspath(os.path.join(root, *rel.split("/")))
    try:
        if os.path.commonpath((root, path)) != root:
            return None
    except ValueError:
        return None
    return path


def _remove_empty_parents(path):
    root = os.path.abspath(config.ROOT)
    parent = os.path.dirname(path)
    while parent != root:
        try:
            os.rmdir(parent)
        except OSError:
            break
        parent = os.path.dirname(parent)


def cleanup_obsolete():
    """Delete only files tracked by the previous package and absent from the new package."""
    current_path = os.path.join(config.ROOT, _INSTALLED_MANIFEST)
    next_path = os.path.join(config.ROOT, _NEXT_MANIFEST)
    new_files = _manifest(next_path)
    if new_files is None:
        return 0
    old_files = _manifest(current_path)
    removed = 0
    remaining = set(new_files)
    if old_files is not None:
        for rel in sorted(old_files - new_files):
            path = _safe_managed_path(rel)
            if path is None:
                continue
            try:
                if os.path.isfile(path) or os.path.islink(path):
                    os.remove(path)
                    _remove_empty_parents(path)
                    removed += 1
            except OSError:
                # Keep failed entries tracked so a later update can retry them.
                remaining.add(rel)
    # Also remove any uncompiled `.py` superseded by a compiled `.pyd` in this release
    # (handles upgrades from pre-manifest builds that lacked `managed_files.json`).
    for rel in sorted(new_files):
        if rel.endswith(".pyd"):
            stem_rel = rel.split(".", 1)[0] + ".py"
            if stem_rel not in new_files:
                stale_py = _safe_managed_path(stem_rel)
                if stale_py and (os.path.isfile(stale_py) or os.path.islink(stale_py)):
                    try:
                        os.remove(stale_py)
                        removed += 1
                    except OSError:
                        pass
    temp = current_path + ".tmp"
    try:
        with open(temp, "w", encoding="utf-8") as f:
            json.dump({"files": sorted(remaining)}, f, indent=2)
        os.replace(temp, current_path)
        os.remove(next_path)
    except OSError:
        try:
            os.remove(temp)
        except OSError:
            pass
        return removed
    if removed:
        log.log(f"Update cleanup removed {removed} obsolete app file(s)")
    return removed


def merge():
    """Returns (new snips, new images, new click points)."""
    path = os.path.join(config.ROOT, "update_snips.json")
    try:
        with open(path, "r", encoding="utf-8") as f:
            new = json.load(f)
    except (OSError, ValueError):
        new = {}
    mine = snips.load_all()                      # the user's snips (old formats are converted)
    pts = dict(config.get("points") or {})
    n_snips = n_images = n_points = 0
    for name, info in (new.get("snips") or {}).items():
        have = mine.get(name)
        if not have:
            mine[name] = info
            n_snips += 1
            continue
        files = {im["file"] for im in have["images"]}
        for im in info["images"]:
            if im["file"] not in files:
                have["images"].append(im)
                n_images += 1
    for name, info in (new.get("points") or {}).items():
        if name not in pts:
            pts[name] = info
            n_points += 1
    config.update(snips=mine, points=pts, hide_snips=True)      # the package copy has no Snips / Click Points pages
    cleanup_obsolete()
    try:
        os.remove(path)
    except OSError:
        pass
    version = ""
    try:
        with open(os.path.join(config.ROOT, "VERSION"), encoding="utf-8") as f:
            version = f.read().strip()
    except OSError:
        pass
    log.log(f"Updated to {version}: {n_snips} new snips, {n_images} new snip images, {n_points} new click points")
    return n_snips, n_images, n_points
