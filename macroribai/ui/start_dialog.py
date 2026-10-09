"""Small window shown on Play: minimum loot + match mode, then Start.

Borderless (no minimize / maximize / close buttons), rounded card, draggable by its header.
"""
import os
import tkinter as tk

import customtkinter as ctk
from PIL import Image

from .. import attacks, config, snips
from .settings import ACCENT, ACCENT_HOVER, BORDER, LOGO, MUTED, TEXT

KEY = "#010203"   # see-through colour around the rounded card
ROWS = (("min_gold", "Gold", "#c99a00"), ("min_elixir", "Elixir", "#c23bb5"), ("min_dark", "Dark Elixir", "#5b3f8c"))
MODES = {"any": "Any", "all": "All"}
WALL_HINT = {"any": "Starts when ANY amount is reached, then uses both · 0 = off",
             "all": "Starts when ALL amounts are reached, then uses both · 0 = off"}
MODE_HINT = {"any": "Attack if ANY one minimum is met", "all": "Attack only if ALL minimums are met"}


def short(n):
    """1000000 -> '1M', 1500000 -> '1.5M', 250000 -> '250K' (empty for 0)."""
    if not n:
        return ""
    for div, unit in ((1_000_000_000, "B"), (1_000_000, "M"), (1_000, "K")):
        if n >= div:
            v = n / div
            txt = f"{v:.2f}".rstrip("0").rstrip(".") if v < 100 else f"{v:.0f}"
            return txt + unit
    return str(n)


def _parse(text):
    digits = "".join(ch for ch in text if ch.isdigit())
    return int(digits) if digits else 0


def _loot_icons(size=26):
    """Gold / Elixir / Dark icons cut from the user's Attack_Loot snip (left part of each row)."""
    info = snips.load_all().get("Attack_Loot")
    if not info:
        return [None, None, None]
    try:
        img = Image.open(os.path.join(snips.SNIP_DIR, info["images"][0]["file"])).convert("RGB")
    except OSError:
        return [None, None, None]
    w, h = img.size
    rh, iw = h / 3, w * 0.22
    out = []
    for i in range(3):
        side = min(rh, iw)
        cx, cy = iw / 2, i * rh + rh / 2
        icon = img.crop((int(cx - side / 2), int(cy - side / 2), int(cx + side / 2), int(cy + side / 2)))
        out.append(ctk.CTkImage(icon, size=(size, size)))
    return out


class StartDialog(ctk.CTkToplevel):
    def __init__(self, master, on_start):
        """on_start(mins, mode, attack_folder, end_percent|None, (stop_at, stop_mode)|None) runs after saving."""
        super().__init__(master)
        self.on_start = on_start
        self.overrideredirect(True)          # no title bar: no minimize / maximize / close
        self.attributes("-topmost", True)
        self.configure(fg_color=KEY)
        self.attributes("-transparentcolor", KEY)

        card = ctk.CTkFrame(self, fg_color="white", corner_radius=16, border_width=1, border_color=BORDER)
        card.pack(padx=2, pady=2)

        # header (drag here to move the window)
        head = ctk.CTkFrame(card, fg_color="transparent")
        head.pack(fill="x", padx=18, pady=(16, 6))
        try:
            self._logo = ctk.CTkImage(Image.open(LOGO), size=(34, 34))
            ctk.CTkLabel(head, image=self._logo, text="").pack(side="left")
        except OSError:
            pass
        titles = ctk.CTkFrame(head, fg_color="transparent")
        titles.pack(side="left", padx=10)
        ctk.CTkLabel(titles, text="Start the bot", text_color=TEXT, height=20,
                     font=ctk.CTkFont("Segoe UI", 16, "bold")).pack(anchor="w")
        ctk.CTkLabel(titles, text="Choose what to look for, then press Start", text_color=MUTED, height=16,
                     font=ctk.CTkFont("Segoe UI", 11)).pack(anchor="w")
        for w in (head, titles, *titles.winfo_children()):
            w.bind("<ButtonPress-1>", self._drag_start)
            w.bind("<B1-Motion>", self._drag_move)

        self._icons = _loot_icons()
        self.entries = {}
        body = ctk.CTkFrame(card, fg_color="transparent")
        body.pack(fill="x", padx=14, pady=(8, 0))
        body.grid_columnconfigure((0, 1), weight=1, uniform="col")
        left = ctk.CTkFrame(body, fg_color="transparent")
        left.grid(row=0, column=0, sticky="new", padx=(0, 6))
        right = ctk.CTkFrame(body, fg_color="transparent")
        right.grid(row=0, column=1, sticky="new", padx=(6, 0))

        def section(parent, number, title, text):
            """A numbered box: title + one plain sentence saying what it does. Returns the frame to fill."""
            box = ctk.CTkFrame(parent, fg_color="#f6f8fa", corner_radius=12)
            box.pack(fill="x", pady=(0, 10))
            head_row = ctk.CTkFrame(box, fg_color="transparent")
            head_row.pack(fill="x", padx=12, pady=(10, 0))
            ctk.CTkLabel(head_row, text=str(number), width=22, height=22, corner_radius=11, fg_color=ACCENT,
                         text_color="white", font=ctk.CTkFont("Segoe UI", 11, "bold")).pack(side="left")
            ctk.CTkLabel(head_row, text=title, text_color=TEXT, font=ctk.CTkFont("Segoe UI", 14, "bold")).pack(
                side="left", padx=8)
            ctk.CTkLabel(box, text=text, text_color=MUTED, wraplength=360, justify="left", anchor="w",
                         font=ctk.CTkFont("Segoe UI", 11)).pack(fill="x", padx=14, pady=(2, 6))
            inner = ctk.CTkFrame(box, fg_color="transparent")
            inner.pack(fill="x", padx=10, pady=(0, 10))
            return inner

        def switch(parent, text, var, command):
            return ctk.CTkSwitch(parent, text=text, variable=var, progress_color=ACCENT, text_color=TEXT,
                                 font=ctk.CTkFont("Segoe UI", 12, "bold"), command=command)

        def segmented(parent, value, command):
            return ctk.CTkSegmentedButton(
                parent, values=list(MODES.values()), width=90, height=26, selected_color=ACCENT,
                selected_hover_color=ACCENT_HOVER, unselected_color="#e6eaee", unselected_hover_color="#dde2e7",
                fg_color="#e6eaee", text_color=TEXT, font=ctk.CTkFont("Segoe UI", 11, "bold"),
                command=command, variable=tk.StringVar(value=MODES[value]))

        def boxed_entry(parent, value, width=60, size=14):
            e = ctk.CTkEntry(parent, width=width, height=30, justify="right", corner_radius=8, fg_color="white",
                             border_width=1, border_color="#d6dbe1", text_color=TEXT,
                             font=ctk.CTkFont("Segoe UI", size, "bold"))
            e.insert(0, value)
            return e

        def trio(parent, items, store):
            """A row of money boxes, each with its icon and a short form (1M) under it."""
            row = ctk.CTkFrame(parent, fg_color="transparent")
            row.pack(fill="x")
            for idx, (key, cfg) in items:
                cell = ctk.CTkFrame(row, fg_color="transparent")
                cell.pack(side="left", expand=True, fill="x", padx=2)
                if self._icons[idx]:
                    ctk.CTkLabel(cell, image=self._icons[idx], text="", width=22).pack(side="left")
                col = ctk.CTkFrame(cell, fg_color="transparent")
                col.pack(side="left", padx=(3, 0), fill="x", expand=True)
                e = ctk.CTkEntry(col, width=92, height=28, justify="right", corner_radius=8, fg_color="white",
                                 border_width=1, border_color="#d6dbe1", text_color=TEXT,
                                 font=ctk.CTkFont("Segoe UI", 12, "bold"))
                e.insert(0, f"{int(config.get(cfg) or 0):,}")
                e.pack(fill="x")
                e.bind("<FocusOut>", lambda ev, w=e: self._reformat(w))
                self._add_hint(e, size=10, below=col)
                store[key] = (cfg, e)

        # ---- 1 · find a base --------------------------------------------------------------
        find = section(left, 1, "Find a base", "The bot keeps searching until a base has at least this much loot. "
                                                "0 = don't care about that one.")
        for i, (key, label, color) in enumerate(ROWS):
            r = ctk.CTkFrame(find, fg_color="white", corner_radius=10)
            r.pack(fill="x", pady=2)
            if self._icons[i]:
                ctk.CTkLabel(r, image=self._icons[i], text="").pack(side="left", padx=(10, 6), pady=5)
            else:
                ctk.CTkLabel(r, text="●", text_color=color, font=ctk.CTkFont("Segoe UI", 18)).pack(
                    side="left", padx=(12, 6), pady=5)
            ctk.CTkLabel(r, text=label, text_color=TEXT, font=ctk.CTkFont("Segoe UI", 13)).pack(side="left")
            e = ctk.CTkEntry(r, width=140, height=32, justify="right", corner_radius=8, fg_color="white",
                             border_width=1, border_color="#d6dbe1", text_color=TEXT,
                             font=ctk.CTkFont("Segoe UI", 14, "bold"))
            e.insert(0, f"{int(config.get(key) or 0):,}")
            e.pack(side="right", padx=8, pady=5)
            e.bind("<FocusOut>", lambda ev, w=e: self._reformat(w))
            e.bind("<FocusIn>", lambda ev, w=e: w.configure(border_color=ACCENT))
            e.bind("<FocusOut>", lambda ev, w=e: w.configure(border_color="#d6dbe1"), add="+")
            self._add_hint(e)
            self.entries[key] = e
        mode_row = ctk.CTkFrame(find, fg_color="transparent")
        mode_row.pack(fill="x", pady=(8, 0), padx=4)
        ctk.CTkLabel(mode_row, text="Attack when", text_color=TEXT, font=ctk.CTkFont("Segoe UI", 12, "bold")).pack(
            side="left")
        self.mode = tk.StringVar(value=config.get("loot_mode") or "any")
        ctk.CTkSegmentedButton(mode_row, values=list(MODES.values()), width=120, height=28,
                               selected_color=ACCENT, selected_hover_color=ACCENT_HOVER,
                               unselected_color="#e6eaee", unselected_hover_color="#dde2e7",
                               fg_color="#e6eaee", text_color=TEXT, font=ctk.CTkFont("Segoe UI", 11, "bold"),
                               command=self._mode_changed,
                               variable=tk.StringVar(value=MODES[self.mode.get()])).pack(side="right")
        self.hint = ctk.CTkLabel(find, text=MODE_HINT[self.mode.get()], text_color=MUTED, anchor="e",
                                 font=ctk.CTkFont("Segoe UI", 10))
        self.hint.pack(fill="x", padx=6)

        # ---- 2 · attack -------------------------------------------------------------------
        atk = section(left, 2, "Attack", "What to play on the base it found, and when to stop the battle.")
        atk_row = ctk.CTkFrame(atk, fg_color="transparent")
        atk_row.pack(fill="x", padx=4)
        ctk.CTkLabel(atk_row, text="Attack to play", text_color=TEXT, font=ctk.CTkFont("Segoe UI", 12, "bold")).pack(
            side="left")
        self._attacks = {f"{a['name']}  ({a['count']})": a["folder"] for a in attacks.list_all()}   # (recordings)
        names = list(self._attacks) or ["(no attacks)"]
        current = next((n for n, f in self._attacks.items() if f == config.get("active_attack")), names[0])
        self.attack_var = tk.StringVar(value=current)
        ctk.CTkOptionMenu(atk_row, values=names, variable=self.attack_var, width=190, height=30,
                          corner_radius=8, fg_color="#e6eaee", button_color="#dde2e7",
                          button_hover_color="#d0d6dc", text_color=TEXT, dropdown_fg_color="white",
                          dropdown_text_color=TEXT, dropdown_hover_color="#eef2f5",
                          font=ctk.CTkFont("Segoe UI", 12), dropdown_font=ctk.CTkFont("Segoe UI", 12),
                          state="normal" if self._attacks else "disabled").pack(side="right")
        end_row = ctk.CTkFrame(atk, fg_color="transparent")
        end_row.pack(fill="x", padx=4, pady=(10, 0))
        self.auto_end = tk.BooleanVar(value=bool(config.get("auto_end_enabled")))
        switch(end_row, "End the battle at", self.auto_end, self._auto_end_changed).pack(side="left")
        ctk.CTkLabel(end_row, text="% destroyed", text_color=TEXT, font=ctk.CTkFont("Segoe UI", 12, "bold")).pack(
            side="right", padx=(4, 0))
        self.end_pct = boxed_entry(end_row, str(config.get("auto_end_percent") or 50))
        self.end_pct.pack(side="right")
        self.ne_label = ctk.CTkLabel(atk, text="…but let it finish if the base has at least:", text_color=TEXT,
                                     anchor="w", font=ctk.CTkFont("Segoe UI", 11))
        self.ne_label.pack(fill="x", padx=6, pady=(8, 2))
        self.no_end_entries = {}
        trio(atk, [(0, ("gold", "no_end_gold")), (1, ("elixir", "no_end_elixir")), (2, ("dark", "no_end_dark"))],
             self.no_end_entries)
        self._auto_end_changed()

        # ---- 3 · upgrade walls ------------------------------------------------------------
        wall_in = section(right, 3, "Upgrade walls", "At home, before attacking: when my loot is high enough, "
                                                     "spend it on the cheapest walls.")
        wtop = ctk.CTkFrame(wall_in, fg_color="transparent")
        wtop.pack(fill="x", padx=4, pady=(0, 6))
        self.wall_on = tk.BooleanVar(value=bool(config.get("wall_upgrade_enabled")))
        switch(wtop, "Upgrade walls when my loot is at least", self.wall_on, self._wall_changed).pack(side="left")
        self.wall_mode = config.get("wall_mode") or "any"
        self.wall_seg = segmented(wtop, self.wall_mode, self._wall_mode_changed)
        self.wall_seg.pack(side="right")
        self.wall_entries = {}
        trio(wall_in, [(0, ("gold", "wall_min_gold")), (1, ("elixir", "wall_min_elixir"))], self.wall_entries)
        self.wall_hint = ctk.CTkLabel(wall_in, text="", text_color=MUTED, height=14, anchor="w", wraplength=360,
                                      font=ctk.CTkFont("Segoe UI", 10))
        self.wall_hint.pack(fill="x", padx=6, pady=(2, 0))
        self._wall_changed()

        # ---- 4 · stop the bot -------------------------------------------------------------
        stop_in = section(right, 4, "Stop the bot", "The bot keeps going until one of these happens "
                                                    "(or you press Stop).")
        top = ctk.CTkFrame(stop_in, fg_color="transparent")
        top.pack(fill="x", padx=4, pady=(0, 6))
        self.auto_stop = tk.BooleanVar(value=bool(config.get("auto_stop_enabled")))
        switch(top, "When my loot reaches", self.auto_stop, self._auto_stop_changed).pack(side="left")
        self.stop_mode = config.get("auto_stop_mode") or "any"
        self.stop_seg = segmented(top, self.stop_mode, self._stop_mode_changed)
        self.stop_seg.pack(side="right")
        self.stop_entries = {}
        trio(stop_in, [(0, ("gold", "auto_stop_gold")), (1, ("elixir", "auto_stop_elixir")),
                       (2, ("dark", "auto_stop_dark"))], self.stop_entries)
        self._auto_stop_changed()
        sd_row = ctk.CTkFrame(stop_in, fg_color="transparent")
        sd_row.pack(fill="x", padx=4, pady=(12, 0))
        self.sd_on = tk.BooleanVar(value=bool(config.get("auto_shutdown_enabled")))
        switch(sd_row, "After", self.sd_on, self._sd_changed).pack(side="left")
        ctk.CTkLabel(sd_row, text="hours", text_color=TEXT, font=ctk.CTkFont("Segoe UI", 12, "bold")).pack(
            side="right", padx=(4, 0))
        self.sd_hours = boxed_entry(sd_row, f"{float(config.get('auto_shutdown_hours') or 5):g}")
        self.sd_hours.pack(side="right")
        self.sd_pc = tk.BooleanVar(value=bool(config.get("pc_off_on_stop") or config.get("auto_shutdown_pc")))
        self.sd_pc_box = ctk.CTkCheckBox(stop_in, text="Turn off the PC when it stops (time up, loot reached, error)",
                                         variable=self.sd_pc, fg_color=ACCENT, hover_color=ACCENT_HOVER,
                                         text_color=TEXT, font=ctk.CTkFont("Segoe UI", 11), checkbox_width=18,
                                         checkbox_height=18)
        self.sd_pc_box.pack(anchor="w", padx=8, pady=(8, 0))
        self._sd_changed()

        # actions
        btns = ctk.CTkFrame(card, fg_color="transparent")
        btns.pack(fill="x", padx=14, pady=(2, 16))
        ctk.CTkButton(btns, text="Cancel", width=110, height=40, corner_radius=10, fg_color="transparent",
                      border_width=1, border_color="#d6dbe1", text_color=TEXT, hover_color="#eef2f5",
                      font=ctk.CTkFont("Segoe UI", 13), command=self.destroy).pack(side="left", padx=4)
        ctk.CTkButton(btns, text="▶  Start", height=40, corner_radius=10, fg_color=ACCENT,
                      hover_color=ACCENT_HOVER, font=ctk.CTkFont("Segoe UI", 14, "bold"),
                      command=self._start).pack(side="left", fill="x", expand=True, padx=4)

        self.bind("<Return>", lambda e: self._start())
        self.bind("<Escape>", lambda e: self.destroy())
        self.after(50, self._center)

    # ---------- window ----------
    def _center(self):
        self.update_idletasks()
        w, h = self.winfo_width(), self.winfo_height()
        x = (self.winfo_screenwidth() - w) // 2
        y = (self.winfo_screenheight() - h) // 3
        self.geometry(f"+{x}+{y}")
        self.focus_force()
        first = self.entries["min_gold"]
        first.focus_set()
        first.select_range(0, "end")

    def _drag_start(self, e):
        self._drag = (e.x_root - self.winfo_x(), e.y_root - self.winfo_y())

    def _drag_move(self, e):
        dx, dy = self._drag
        self.geometry(f"+{e.x_root - dx}+{e.y_root - dy}")

    # ---------- values ----------
    def _add_hint(self, entry, size=11, below=None):
        """Short form of the typed number (e.g. 1M), updated while typing: inside the box on the
        left, or under it when `below` (the box's parent) is given."""
        if below is None:
            hint = ctk.CTkLabel(entry, text="", fg_color="white", text_color=ACCENT, height=16,
                                font=ctk.CTkFont("Segoe UI", size, "bold"))
            hint.place(x=7, rely=0.5, anchor="w")
        else:
            hint = ctk.CTkLabel(below, text="", fg_color="transparent", text_color=ACCENT, height=14,
                                font=ctk.CTkFont("Segoe UI", size, "bold"))
            hint.pack(anchor="e", padx=4)
        hint.bind("<Button-1>", lambda e: entry.focus_set())

        def update(*_):
            on = str(entry.cget("state")) != "disabled"
            hint.configure(text=short(_parse(entry.get())) if on else "")

        entry.bind("<KeyRelease>", update, add="+")
        entry.bind("<FocusOut>", update, add="+")
        entry._hint_update = update
        update()

    def _reformat(self, entry):
        v = _parse(entry.get())
        entry.delete(0, "end")
        entry.insert(0, f"{v:,}")

    def _mode_changed(self, label):
        self.mode.set(next(k for k, v in MODES.items() if v == label))
        self.hint.configure(text=MODE_HINT[self.mode.get()])

    def _auto_end_changed(self):
        on = bool(self.auto_end.get())
        self.end_pct.configure(state="normal" if on else "disabled", text_color=TEXT if on else MUTED)
        if hasattr(self, "no_end_entries"):
            self.ne_label.configure(text_color=TEXT if on else MUTED)
            for _, e in self.no_end_entries.values():
                e.configure(state="normal" if on else "disabled", text_color=TEXT if on else MUTED)
                e._hint_update()

    def _wall_mode_changed(self, label):
        self.wall_mode = next(k for k, v in MODES.items() if v == label)
        self._wall_changed()

    def _wall_changed(self):
        on = bool(self.wall_on.get())
        for _, e in self.wall_entries.values():
            e.configure(state="normal" if on else "disabled", text_color=TEXT if on else MUTED)
            e._hint_update()
        self.wall_seg.configure(state="normal" if on else "disabled")
        self.wall_hint.configure(text=WALL_HINT[self.wall_mode] if on else "")

    def _sd_changed(self):
        on = bool(self.sd_on.get())
        self.sd_hours.configure(state="normal" if on else "disabled", text_color=TEXT if on else MUTED)
        self.sd_pc_box.configure(state="normal" if on else "disabled")

    def _stop_mode_changed(self, label):
        self.stop_mode = next(k for k, v in MODES.items() if v == label)

    def _auto_stop_changed(self):
        on = bool(self.auto_stop.get())
        for _, e in self.stop_entries.values():
            e.configure(state="normal" if on else "disabled", text_color=TEXT if on else MUTED)
            e._hint_update()
        self.stop_seg.configure(state="normal" if on else "disabled")

    def _start(self):
        mins = {key: _parse(e.get()) for key, e in self.entries.items()}
        mode = self.mode.get()
        attack = self._attacks.get(self.attack_var.get())
        pct = min(100, max(1, _parse(self.end_pct.get()) or 50))
        enabled = bool(self.auto_end.get())
        stop_vals = {key: _parse(e.get()) for key, (cfg, e) in self.stop_entries.items()}
        stop_on = bool(self.auto_stop.get()) and any(stop_vals.values())
        try:
            hours = max(0.1, float(self.sd_hours.get().replace(",", ".")))
        except ValueError:
            hours = 5.0
        config.update(auto_shutdown_enabled=bool(self.sd_on.get()), auto_shutdown_hours=hours,
                      auto_shutdown_pc=bool(self.sd_pc.get()), pc_off_on_stop=bool(self.sd_pc.get()) and bool(self.sd_on.get()))
        shutdown = (hours, bool(self.sd_pc.get())) if self.sd_on.get() else None
        no_end = {k: _parse(e.get()) for k, (cfg, e) in self.no_end_entries.items()}
        config.update(**{cfg: no_end[k] for k, (cfg, e) in self.no_end_entries.items()})
        wall_vals = {res: _parse(e.get()) for res, (cfg, e) in self.wall_entries.items()}
        wall_on = bool(self.wall_on.get()) and any(wall_vals.values())
        config.update(wall_upgrade_enabled=bool(self.wall_on.get()), wall_min_gold=wall_vals["gold"],
                      wall_min_elixir=wall_vals["elixir"], wall_mode=self.wall_mode)
        config.update(loot_mode=mode, active_attack=attack, auto_end_enabled=enabled, auto_end_percent=pct,
                      auto_stop_enabled=bool(self.auto_stop.get()), auto_stop_mode=self.stop_mode,
                      **{cfg: stop_vals[key] for key, (cfg, e) in self.stop_entries.items()}, **mins)
        self.destroy()
        self.on_start({"gold": mins["min_gold"], "elixir": mins["min_elixir"], "dark": mins["min_dark"]},
                      mode, attack, pct if enabled else None, (stop_vals, self.stop_mode) if stop_on else None,
                      dict(wall_vals, mode=self.wall_mode) if wall_on else None,
                      no_end if enabled and any(no_end.values()) else None,
                      shutdown)
