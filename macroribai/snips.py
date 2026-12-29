"""Saved snips: one name -> one or more template images (variants of the same thing,
e.g. a button in different states). The bot treats a match on ANY image as a match.

Each image keeps where it sits, RELATIVE to the game area (0..1):
    rel = [rx, ry, rw, rh] -> fraction of game_region, so it still lines up when the
    LDPlayer window is bigger/smaller. base = game size when snipped (to rescale the image).

Stored as: snips[name] = {"images": [{"file", "rel", "base"}, ...]}
"""
import os
import re

from . import config

SNIP_DIR = os.path.join(config.ROOT, "macroribai", "templates")


def safe_name(name):
    return re.sub(r"[^A-Za-z0-9_\- ]", "", name).strip().replace(" ", "_")


def _normalize(info):
    """Old format {"file","rel","base"} -> {"images": [that]}."""
    if "images" in info:
        return info
    return {"images": [{k: info[k] for k in ("file", "rel", "base") if k in info}]}


def load_all():
    """All snips in the current format (migrates old entries once)."""
    snips = config.get("snips") or {}
    fixed = {n: _normalize(i) for n, i in snips.items()}
    if fixed != snips:
        config.update(snips=fixed)
    return fixed


def _rel(abs_box, game_region):
    gx, gy, gw, gh = game_region
    x1, y1, x2, y2 = abs_box
    return [round((x1 - gx) / gw, 5), round((y1 - gy) / gh, 5),
            round((x2 - x1) / gw, 5), round((y2 - y1) / gh, 5)]


def _free_file(name):
    taken = {im["file"] for info in load_all().values() for im in info["images"]}
    i = 1
    while f"{name}_{i}.png" in taken or os.path.exists(os.path.join(SNIP_DIR, f"{name}_{i}.png")):
        i += 1
    return f"{name}_{i}.png"


def add_image(name, image, abs_box, game_region):
    """Add one image to `name` (creates the snip if new). image: PIL. abs_box: (x1, y1, x2, y2) screen px."""
    os.makedirs(SNIP_DIR, exist_ok=True)
    snips = load_all()
    fname = _free_file(name)
    image.save(os.path.join(SNIP_DIR, fname))
    entry = {"file": fname, "rel": _rel(abs_box, game_region), "base": [game_region[2], game_region[3]]}
    snips.setdefault(name, {"images": []})["images"].append(entry)
    config.update(snips=snips)
    return entry


def remove_image(name, index):
    """Remove one image; the snip itself is removed when its last image goes."""
    snips = load_all()
    info = snips.get(name)
    if not info or not (0 <= index < len(info["images"])):
        return
    im = info["images"].pop(index)
    p = config.safe_child_path(SNIP_DIR, im["file"])
    if os.path.exists(p):
        os.remove(p)
    if not info["images"]:
        snips.pop(name)
    config.update(snips=snips)


def to_screen(rel, game_region):
    """rel [rx, ry, rw, rh] -> current screen box (x, y, w, h)."""
    gx, gy, gw, gh = game_region
    rx, ry, rw, rh = rel
    return [round(gx + rx * gw), round(gy + ry * gh), round(rw * gw), round(rh * gh)]


def rename(old, new):
    """Rename a snip (and its image files). Returns False if `new` is taken."""
    snips = load_all()
    if old not in snips or new in snips:
        return False
    info = snips.pop(old)
    snips[new] = info
    for i, im in enumerate(info["images"], 1):
        new_file = f"{new}_{i}.png"
        src = os.path.join(SNIP_DIR, im["file"])
        if os.path.exists(src):
            os.replace(src, os.path.join(SNIP_DIR, new_file))
        im["file"] = new_file
    config.update(snips=snips)
    return True


def delete(name):
    snips = load_all()
    info = snips.pop(name, None)
    if info:
        for im in info["images"]:
            p = config.safe_child_path(SNIP_DIR, im["file"])
            if os.path.exists(p):
                os.remove(p)
        config.update(snips=snips)
