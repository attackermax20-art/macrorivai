"""Settings window. Section: Game Screen (auto-detect area + green confirm overlay)."""
import tkinter as tk
from tkinter import messagebox, simpledialog

from .. import config, screen, snips
from .snip import SnipOverlay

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

        sbox = tk.LabelFrame(self, text="Snips (templates)", padx=10, pady=8)
        sbox.pack(fill="x", padx=10, pady=(0, 10))
        tk.Button(sbox, text="✂ Snip", command=self.snip).pack(fill="x")
        self.snip_list = tk.Listbox(sbox, height=6, font=("Consolas", 9))
        self.snip_list.pack(fill="x", pady=(6, 0))
        tk.Button(sbox, text="🗑 Delete selected", command=self.delete_snip).pack(fill="x", pady=(6, 0))
        self._show_snips()

    # ---------- snips ----------
    def _show_snips(self):
        self.snip_list.delete(0, "end")
        for name, info in (config.get("snips") or {}).items():
            rx, ry, rw, rh = info["rel"]
            self.snip_list.insert("end", f"{name:<18} x={rx:.3f} y={ry:.3f} w={rw:.3f} h={rh:.3f}")

    def snip(self):
        region = config.get("game_region")
        if not region:
            messagebox.showwarning("Snip", "I-detect muna ang Area Screen.", parent=self)
            return
        # hide our own windows so they are not in the screenshot
        root = self.master
        self.withdraw()
        root.withdraw()
        for w in root.winfo_children():
            if isinstance(w, tk.Toplevel) and w is not self:
                w.withdraw()
        self.after(250, lambda: SnipOverlay(self, region, self._snip_done, on_close=self._restore_windows))

    def _restore_windows(self):
        self.master.deiconify()
        self.deiconify()
        self.lift()

    def _snip_done(self, img, box):
        name = simpledialog.askstring("Snip name", "Pangalan ng snip (hal. attack_button):", parent=self)
        name = snips.safe_name(name or "")
        if not name:
            return
        if name in (config.get("snips") or {}) and not messagebox.askyesno(
                "Snip", f"May '{name}' na. Palitan?", parent=self):
            return
        snips.save(name, img, box, config.get("game_region"))
        self._show_snips()

    def delete_snip(self):
        sel = self.snip_list.curselection()
        if not sel:
            return
        name = list((config.get("snips") or {}).keys())[sel[0]]
        if messagebox.askyesno("Delete snip", f"Burahin ang '{name}'?", parent=self):
            snips.delete(name)
            self._show_snips()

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
