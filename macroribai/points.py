"""Saved click points: an exact spot the user clicked, stored RELATIVE to the game area (0..1).

rel = [rx, ry] -> still the same spot when the LDPlayer window is bigger/smaller.
A small image around the spot is kept as a thumbnail so the user can recognise it.
"""
import os

from . import config
from .snips import SNIP_DIR

POINT_DIR = os.path.join(os.path.dirname(SNIP_DIR), "points")


def save(name, x, y, game_region, thumb=None):
    gx, gy, gw, gh = game_region
    rel = [round((x - gx) / gw, 5), round((y - gy) / gh, 5)]
    fname = None
    if thumb is not None:
        os.makedirs(POINT_DIR, exist_ok=True)
        fname = f"{name}.png"
        thumb.save(os.path.join(POINT_DIR, fname))
    pts = config.get("points") or {}
    pts[name] = {"rel": rel, "file": fname}
    config.update(points=pts)
    return pts[name]


def assign_snip(name, snip):
    """Link a click point to a snip (None = unlink). One snip can have one click point."""
    pts = config.get("points") or {}
    if name not in pts:
        return
    if snip:
        for other, info in pts.items():   # a snip keeps a single click point
            if other != name and info.get("snip") == snip:
                info.pop("snip")
        pts[name]["snip"] = snip
    else:
        pts[name].pop("snip", None)
    config.update(points=pts)


def relink_snip(old, new):
    """Snip renamed (new) or deleted (None): keep click point links in sync."""
    pts = config.get("points") or {}
    changed = False
    for info in pts.values():
        if info.get("snip") == old:
            if new:
                info["snip"] = new
            else:
                info.pop("snip")
            changed = True
    if changed:
        config.update(points=pts)


def for_snip(snip):
    """Name of the click point assigned to `snip`, or None."""
    for name, info in (config.get("points") or {}).items():
        if info.get("snip") == snip:
            return name
    return None


def to_screen(rel, game_region):
    gx, gy, gw, gh = game_region
    return round(gx + rel[0] * gw), round(gy + rel[1] * gh)


def rename(old, new):
    pts = config.get("points") or {}
    if old not in pts or new in pts:
        return False
    info = pts.pop(old)
    if info.get("file"):
        src = os.path.join(POINT_DIR, info["file"])
        info["file"] = f"{new}.png"
        if os.path.exists(src):
            os.replace(src, os.path.join(POINT_DIR, info["file"]))
    pts[new] = info
    config.update(points=pts)
    return True


def delete(name):
    pts = config.get("points") or {}
    info = pts.pop(name, None)
    if info:
        if info.get("file"):
            p = config.safe_child_path(POINT_DIR, info["file"])
            if os.path.exists(p):
                os.remove(p)
        config.update(points=pts)
