"""Run by the update installer: adds the NEW snips, snip images and click points of a new version to the user's own
settings. Nothing the user has is replaced or removed (their snips, points, presets, attacks and settings stay)."""
import json
import os

from . import config, log, snips


def merge():
    """Returns (new snips, new images, new click points)."""
    path = os.path.join(config.ROOT, "update_snips.json")
    try:
        with open(path, "r", encoding="utf-8") as f:
            new = json.load(f)
    except (OSError, ValueError):
        return 0, 0, 0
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
    version = ""
    try:
        with open(os.path.join(config.ROOT, "VERSION"), encoding="utf-8") as f:
            version = f.read().strip()
    except OSError:
        pass
    log.log(f"Updated to {version}: {n_snips} new snips, {n_images} new snip images, {n_points} new click points")
    return n_snips, n_images, n_points
