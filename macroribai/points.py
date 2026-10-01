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
            p = os.path.join(POINT_DIR, info["file"])
            if os.path.exists(p):
                os.remove(p)
        config.update(points=pts)
