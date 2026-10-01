"""Loot HUD: the numbers OCR read, drawn just to the RIGHT of the loot area.

See-through background and click-through, so it never blocks the game and is not
inside the area being read.
"""
import tkinter as tk

from .chathead import KEY, _click_through

COLORS = {"gold": "#ffd84a", "elixir": "#ff7bf2", "dark": "#c9a7ff"}
LABELS = {"gold": "Gold", "elixir": "Elixir", "dark": "Dark"}
FONT = ("Segoe UI", 11, "bold")


class LootHud(tk.Toplevel):
    def __init__(self, master):
        super().__init__(master)
        self.overrideredirect(True)
        self.attributes("-topmost", True)
        self.config(bg=KEY)
        self.attributes("-transparentcolor", KEY)
        self.c = tk.Canvas(self, bg=KEY, highlightthickness=0, width=10, height=10)
        self.c.pack()
        self._hide_job = None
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
        for i, key in enumerate(("gold", "elixir", "dark")):
            v = values.get(key)
            txt = f"{LABELS[key]}: {v:,}" if v is not None else f"{LABELS[key]}: ?"
            cy = layout[key][0] if key in layout else row_h * i + row_h / 2
            for dx, dy in ((-1, 0), (1, 0), (0, -1), (0, 1), (1, 1)):  # dark outline, readable anywhere
                c.create_text(4 + dx, cy + dy, text=txt, anchor="w", font=font, fill="#111111")
            tid = c.create_text(4, cy, text=txt, anchor="w", font=font, fill=COLORS[key])
            width = max(width, c.bbox(tid)[2] + 6)
        c.config(width=width, height=int(h))
        self.geometry(f"{width}x{int(h)}+{int(x + w + 6)}+{int(y)}")
        self.deiconify()
        self.lift()
        if self._hide_job:
            self.after_cancel(self._hide_job)
        self._hide_job = self.after(int(seconds * 1000), self.withdraw) if seconds else None
