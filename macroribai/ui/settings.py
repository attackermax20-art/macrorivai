"""Settings window. Section: Game Screen (auto-detect area + green confirm overlay)."""
import tkinter as tk
from tkinter import messagebox

from .. import config, screen

KEY = "#010203"
GREEN = "#00e05a"


class AreaConfirmOverlay(tk.Toplevel):
    """Fullscreen see-through layer with a green box on the detected area + Confirm/Cancel."""

    def __init__(self, master, region, on_confirm):
        super().__init__(master)
        self.on_confirm = on_confirm
        self.region = region
        self.overrideredirect(True)
        self.attributes("-topmost", True)
        self.config(bg=KEY)
        self.attributes("-transparentcolor", KEY)
        sw, sh = self.winfo_screenwidth(), self.winfo_screenheight()
        self.geometry(f"{sw}x{sh}+0+0")

        c = tk.Canvas(self, bg=KEY, highlightthickness=0, width=sw, height=sh)
        c.pack()
        x, y, w, h = region
        c.create_rectangle(x, y, x + w, y + h, outline=GREEN, width=4)
        c.create_text(x + 10, y + 10, anchor="nw", fill=GREEN, font=("Segoe UI", 12, "bold"),
                      text=f"Area screen: {w}x{h} @ ({x},{y})")

        bar = tk.Frame(c, bg="#1e1e1e", padx=8, pady=8)
        tk.Label(bar, text="Ito ba ang game screen?", fg="white", bg="#1e1e1e",
                 font=("Segoe UI", 11)).pack(side="top", pady=(0, 6))
        tk.Button(bar, text="✅ Confirm area screen", bg=GREEN, font=("Segoe UI", 10, "bold"),
                  command=self.confirm).pack(side="left", padx=4)
        tk.Button(bar, text="Cancel", command=self.destroy).pack(side="left", padx=4)
        bx = min(max(x + w // 2, 150), sw - 150)
        by = min(max(y + h // 2, 50), sh - 50)
        c.create_window(bx, by, window=bar)
        self.bind("<Escape>", lambda e: self.destroy())
        self.focus_force()

    def confirm(self):
        self.on_confirm(self.region)
        self.destroy()


class SettingsWindow(tk.Toplevel):
    def __init__(self, master):
        super().__init__(master)
        self.title("Macroribai — Settings")
        self.attributes("-topmost", True)
        self.resizable(False, False)

        box = tk.LabelFrame(self, text="Game Screen", padx=10, pady=8)
        box.pack(fill="x", padx=10, pady=10)
        self.region_label = tk.Label(box, anchor="w", width=42)
        self.region_label.pack(fill="x")
        tk.Button(box, text="🔍 Detect Area Screen", command=self.detect).pack(fill="x", pady=(6, 0))
        self._show_region()

    def _show_region(self):
        r = config.get("game_region")
        self.region_label.config(text=f"Area: {r[2]}x{r[3]} @ ({r[0]},{r[1]})" if r else "Area: (wala pa)")

    def detect(self):
        region = screen.detect_game_region()
        if not region:
            messagebox.showwarning("Detect Area Screen",
                                   "Hindi makita ang LDPlayer.\nBuksan ito (huwag naka-minimize) at subukan ulit.",
                                   parent=self)
            return
        AreaConfirmOverlay(self, region, self._save_region)

    def _save_region(self, region):
        config.update(game_region=region)
        self._show_region()
