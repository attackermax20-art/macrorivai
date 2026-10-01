"""Small window shown on Play: minimum loot + match mode, then Start."""
import tkinter as tk

import customtkinter as ctk

from .. import config
from .settings import ACCENT, ACCENT_HOVER, BORDER, MUTED, TEXT

ROWS = (("min_gold", "Gold", "#c99a00"), ("min_elixir", "Elixir", "#c23bb5"), ("min_dark", "Dark Elixir", "#5b3f8c"))
MODES = {"any": "Any one of them", "all": "All of them"}


def _parse(text):
    digits = "".join(ch for ch in text if ch.isdigit())
    return int(digits) if digits else 0


class StartDialog(ctk.CTkToplevel):
    def __init__(self, master, on_start):
        """on_start(mins: dict, mode: "any"|"all") is called after the values are saved."""
        super().__init__(master)
        self.on_start = on_start
        self.title("Start")
        self.resizable(False, False)
        self.configure(fg_color="white")
        self.attributes("-topmost", True)

        ctk.CTkLabel(self, text="Minimum loot", text_color=TEXT,
                     font=ctk.CTkFont("Segoe UI", 16, "bold")).pack(anchor="w", padx=18, pady=(14, 0))
        ctk.CTkLabel(self, text="0 = ignore", text_color=MUTED,
                     font=ctk.CTkFont("Segoe UI", 11)).pack(anchor="w", padx=18)

        form = ctk.CTkFrame(self, fg_color="#f8fafb", corner_radius=10, border_width=1, border_color=BORDER)
        form.pack(fill="x", padx=14, pady=8)
        self.entries = {}
        for i, (key, label, color) in enumerate(ROWS):
            ctk.CTkLabel(form, text="●", text_color=color, font=ctk.CTkFont("Segoe UI", 14)).grid(
                row=i, column=0, padx=(12, 4), pady=6)
            ctk.CTkLabel(form, text=label, text_color=TEXT, font=ctk.CTkFont("Segoe UI", 12)).grid(
                row=i, column=1, sticky="w")
            e = ctk.CTkEntry(form, width=130, height=28, justify="right", fg_color="white",
                             border_color="#d1d5db", text_color=TEXT)
            e.insert(0, f"{int(config.get(key) or 0):,}")
            e.grid(row=i, column=2, padx=12, pady=6)
            e.bind("<FocusOut>", lambda ev, w=e: self._reformat(w))
            self.entries[key] = e

        ctk.CTkLabel(self, text="Attack when loot meets", text_color=TEXT,
                     font=ctk.CTkFont("Segoe UI", 12, "bold")).pack(anchor="w", padx=18, pady=(4, 2))
        self.mode = tk.StringVar(value=config.get("loot_mode") or "any")
        modes = ctk.CTkFrame(self, fg_color="transparent")
        modes.pack(fill="x", padx=16)
        for value, text in MODES.items():
            ctk.CTkRadioButton(modes, text=text, value=value, variable=self.mode, text_color=TEXT,
                               fg_color=ACCENT, hover_color=ACCENT_HOVER,
                               font=ctk.CTkFont("Segoe UI", 12)).pack(side="left", padx=(2, 14), pady=4)

        btns = ctk.CTkFrame(self, fg_color="transparent")
        btns.pack(fill="x", padx=14, pady=(10, 14))
        ctk.CTkButton(btns, text="Start", fg_color=ACCENT, hover_color=ACCENT_HOVER, width=110,
                      font=ctk.CTkFont("Segoe UI", 13, "bold"), command=self._start).pack(side="right")
        ctk.CTkButton(btns, text="Cancel", width=80, fg_color="transparent", border_width=1,
                      border_color="#d1d5db", text_color=TEXT, hover_color="#eef2f5",
                      command=self.destroy).pack(side="right", padx=8)
        self.bind("<Return>", lambda e: self._start())
        self.bind("<Escape>", lambda e: self.destroy())
        self.after(50, self._center)

    def _center(self):
        self.update_idletasks()
        w, h = self.winfo_width(), self.winfo_height()
        x = (self.winfo_screenwidth() - w) // 2
        y = (self.winfo_screenheight() - h) // 3
        self.geometry(f"+{x}+{y}")
        self.focus_force()

    def _reformat(self, entry):
        v = _parse(entry.get())
        entry.delete(0, "end")
        entry.insert(0, f"{v:,}")

    def _start(self):
        mins = {key: _parse(e.get()) for key, e in self.entries.items()}
        mode = self.mode.get()
        config.update(loot_mode=mode, **mins)
        self.destroy()
        self.on_start({"gold": mins["min_gold"], "elixir": mins["min_elixir"], "dark": mins["min_dark"]}, mode)
