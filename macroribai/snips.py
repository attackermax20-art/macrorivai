"""Saved snips: a template image + where it sits, stored RELATIVE to the game area (0..1).

rel = [rx, ry, rw, rh] -> fraction of game_region, so it still lines up when the
LDPlayer window is bigger/smaller. base = game size when snipped (to rescale the image).
"""
import os
import re

from . import config

SNIP_DIR = os.path.join(config.ROOT, "macroribai", "templates")


def safe_name(name):
    return re.sub(r"[^A-Za-z0-9_\- ]", "", name).strip().replace(" ", "_")


def save(name, image, abs_box, game_region):
    """image: PIL image of the snip. abs_box: (x1, y1, x2, y2) screen px."""
    gx, gy, gw, gh = game_region
    x1, y1, x2, y2 = abs_box
    rel = [round((x1 - gx) / gw, 5), round((y1 - gy) / gh, 5),
           round((x2 - x1) / gw, 5), round((y2 - y1) / gh, 5)]
    os.makedirs(SNIP_DIR, exist_ok=True)
    fname = f"{name}.png"
    image.save(os.path.join(SNIP_DIR, fname))
    snips = config.get("snips") or {}
    snips[name] = {"file": fname, "rel": rel, "base": [gw, gh]}
    config.update(snips=snips)
    return snips[name]


def to_screen(rel, game_region):
    """rel [rx, ry, rw, rh] -> current screen box (x, y, w, h)."""
    gx, gy, gw, gh = game_region
    rx, ry, rw, rh = rel
    return [round(gx + rx * gw), round(gy + ry * gh), round(rw * gw), round(rh * gh)]


def delete(name):
    snips = config.get("snips") or {}
    info = snips.pop(name, None)
    if info:
        path = os.path.join(SNIP_DIR, info["file"])
        if os.path.exists(path):
            os.remove(path)
        config.update(snips=snips)
