"""Wall table grid math: turns the saved {"x","y","w","h","rows","split_pct"} into cells.

All values are emulator pixels. Rows are equal height (row_h = h / rows).
"""

DEFAULT_GRID = {"x": 700, "y": 200, "w": 480, "h": 360, "rows": 4, "split_pct": 0.65}


def normalize(g):
    g = dict(DEFAULT_GRID, **(g or {}))
    g["rows"] = max(1, int(g["rows"]))
    g["w"] = max(20, int(g["w"]))
    g["h"] = max(g["rows"] * 8, int(g["h"]))
    g["x"], g["y"] = int(g["x"]), int(g["y"])
    g["split_pct"] = min(0.95, max(0.05, float(g["split_pct"])))
    return g


def row_height(g):
    return g["h"] / g["rows"]


def split_x(g):
    return g["x"] + g["w"] * g["split_pct"]


def cells(g):
    """List of rows: {"row", "name": (x1,y1,x2,y2), "price": (x1,y1,x2,y2), "center": (cx,cy)}."""
    g = normalize(g)
    rh, sx = row_height(g), split_x(g)
    out = []
    for i in range(g["rows"]):
        y1, y2 = g["y"] + i * rh, g["y"] + (i + 1) * rh
        out.append({
            "row": i,
            "name": (g["x"], int(y1), int(sx), int(y2)),
            "price": (int(sx), int(y1), g["x"] + g["w"], int(y2)),
            "center": (int(g["x"] + g["w"] / 2), int((y1 + y2) / 2)),
        })
    return out


def crop(img, box):
    x1, y1, x2, y2 = box
    h, w = img.shape[:2]
    return img[max(0, y1):min(h, y2), max(0, x1):min(w, x2)]
