"""Loot HUD: the numbers OCR read, drawn just to the RIGHT of the loot area.

See-through background and click-through, so it never blocks the game and is not
inside the area being read. It only shows while LDPlayer is open and uncovered where the numbers
sit (see overlay.py), so it never floats over other programs.
"""
import tkinter as tk

from .chathead import KEY, _click_through
from .overlay import GameOnly

COLORS = {"gold": "#ffd84a", "elixir": "#ff7bf2", "dark": "#c9a7ff"}
FONT = ("Segoe UI", 11, "bold")


class LootHud(GameOnly, tk.Toplevel):
    def __init__(self, master):
        super().__init__(master)
        self.overrideredirect(True)
        self.attributes("-topmost", True)
        self.config(bg=KEY)
        self.attributes("-transparentcolor", KEY)
        self.c = tk.Canvas(self, bg=KEY, highlightthickness=0, width=10, height=10)
        self.c.pack()
        self.withdraw()
        self.update_idletasks()
        _click_through(self)

    def show(self, area, values, layout=None, seconds=10):
        """area: (x, y, w, h) screen box of the loot. values: {"gold": int|None, ...}.

        layout: {"gold": (center_y, digit_height), ...} in area px (from loot.read_loot), so
        each line sits level with its number and uses the same digit size.
        """
        x, y, w, h = area
        row_h = h / 3
        layout = layout or {}
        sizes = [d for _, d in layout.values()]
        digit_h = sum(sizes) / len(sizes) if sizes else 0
        # tk: negative size = pixels; digits are ~72% of the font's pixel size
        font = ("Segoe UI", -max(10, round(digit_h / 0.72)), "bold") if digit_h else FONT
        c = self.c
        c.delete("all")
        width = 10
        rows = []
        for i, key in enumerate(("gold", "elixir", "dark")):
            if key not in values:
                continue
            v = values.get(key)
            txt = f"{v:,}" if v is not None else "?"   # numbers only; colour tells which
            cy = layout[key][0] if key in layout else row_h * i + row_h / 2
            rows.append(cy)
            for dx, dy in ((-1, 0), (1, 0), (0, -1), (0, 1), (1, 1)):  # dark outline, readable anywhere
                c.create_text(4 + dx, cy + dy, text=txt, anchor="w", font=font, fill="#111111")
            tid = c.create_text(4, cy, text=txt, anchor="w", font=font, fill=COLORS[key])
            width = max(width, c.bbox(tid)[2] + 6)
        if not rows:
            return
        c.config(width=width, height=int(h))
        hx, hy = int(x + w + 6), int(y)
        self.geometry(f"{width}x{int(h)}+{hx}+{hy}")
        points = [(hx + dx, hy + cy) for cy in rows for dx in (4, width - 8)]
        self.present(points, seconds)             # only visible while LDPlayer shows there


class HomeLootHud(GameOnly, tk.Toplevel):
    """Your own loot: each scanned number sits just OUTSIDE the left edge of its resource box."""

    def __init__(self, master):
        super().__init__(master)
        self.overrideredirect(True)
        self.attributes("-topmost", True)
        self.config(bg=KEY)
        self.attributes("-transparentcolor", KEY)
        self.c = tk.Canvas(self, bg=KEY, highlightthickness=0, width=10, height=10)
        self.c.pack()
        self.withdraw()
        self.update_idletasks()
        _click_through(self)

    def show(self, boxes, values, seconds=15):
        """boxes: {"gold": (x, y, w, h) screen box of that snip, ...}. values: {"gold": int|None, ...}."""
        if not boxes:
            return
        # Resource boxes do not all start at the same x or have exactly the
        # same height. Use one shared left-side anchor and one shared font size
        # so all scanned values form a clean, right-aligned column outside
        # every box.
        anchor_x = min(box[0] for box in boxes.values()) - 8
        heights = sorted(box[3] for box in boxes.values())
        common_h = heights[len(heights) // 2]
        common_px = max(11, round(common_h * 0.55))
        items = []
        for key, (x, y, w, h) in boxes.items():
            v = values.get(key)
            # Vertically centre on each original row, but keep the same x/font.
            items.append((anchor_x, y + h / 2, f"{v:,}" if v is not None else "?",
                          COLORS[key], common_px))
        pad = 4
        left = min(x for x, *_ in items) - 400   # room for right-aligned text
        top = min(y - px for _, y, _, _, px in items)
        right = max(x for x, *_ in items) + pad
        bottom = max(y + px for _, y, _, _, px in items)
        left = max(0, left)
        top = max(0, top)
        c = self.c
        c.delete("all")
        points = []
        for x, y, txt, color, px in items:
            font = ("Segoe UI", -px, "bold")
            cx, cy = x - left, y - top
            for dx, dy in ((-1, 0), (1, 0), (0, -1), (0, 1), (1, 1)):   # dark outline, readable anywhere
                c.create_text(cx + dx, cy + dy, text=txt, anchor="e", font=font, fill="#111111")
            tid = c.create_text(cx, cy, text=txt, anchor="e", font=font, fill=color)
            x1, y1, x2, y2 = c.bbox(tid)
            points += [(left + x1 + 2, top + (y1 + y2) / 2), (left + x2 - 2, top + (y1 + y2) / 2)]
        w, h = int(right - left), int(bottom - top)
        c.config(width=w, height=h)
        self.geometry(f"{w}x{h}+{int(left)}+{int(top)}")
        self.present(points, seconds)             # only visible while LDPlayer shows there
