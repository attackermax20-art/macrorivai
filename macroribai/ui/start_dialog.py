"""Small window shown on Play: minimum loot + match mode, then Start.

Borderless (no minimize / maximize / close buttons), rounded card, draggable by its header.
"""
import ctypes
import datetime
import os
import re
import tkinter as tk

import customtkinter as ctk
from PIL import Image

from .. import attacks, config, launcher, presets, snips
from .settings import ACCENT, ACCENT_HOVER, BORDER, LOGO, MUTED, TEXT

KEY = "#010203"   # see-through colour around the rounded card
ROWS = (("min_gold", "Gold", "#c99a00"), ("min_elixir", "Elixir", "#c23bb5"), ("min_dark", "Dark Elixir", "#5b3f8c"))
MODES = {"any": "Any", "all": "All"}
WALL_HINT = {"any": "Starts when ANY amount is reached, then uses both · 0 = off",
             "all": "Starts when ALL amounts are reached, then uses both · 0 = off"}
MODE_HINT = {"any": "Attack if ANY one minimum is met", "all": "Attack only if ALL minimums are met"}
PRESET_TITLE = "Presets"
PRESET_NEW, PRESET_SAVE, PRESET_DELETE = "Save as new preset…", "Save changes to this preset", "Delete this preset"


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


def parse_stop(text, now=None):
    """'Stop after' box: '4', '4.5', '4h30m' = hours from now; '4 am', '4:30 pm', '16:30' = the next time the clock
    shows that. Returns (hours, stop datetime, is_clock) or None when it cannot be read."""
    now = now or datetime.datetime.now()
    t = text.strip().lower().replace(",", ".")
    if not t:
        return None
    clock = None
    m = re.fullmatch(r"(\d{1,2})(?::(\d{2}))?\s*([ap])\.?m\.?", t)
    if m:
        h, mi = int(m.group(1)), int(m.group(2) or 0)
        if not (1 <= h <= 12 and mi < 60):
            return None
        clock = (h % 12 + (12 if m.group(3) == "p" else 0), mi)
    else:
        m = re.fullmatch(r"(\d{1,2}):(\d{2})", t)
        if m and int(m.group(1)) < 24 and int(m.group(2)) < 60:
            clock = (int(m.group(1)), int(m.group(2)))
    if clock:
        target = now.replace(hour=clock[0], minute=clock[1], second=0, microsecond=0)
        if target <= now + datetime.timedelta(minutes=1):
            target += datetime.timedelta(days=1)
        return (target - now).total_seconds() / 3600, target, True
    hours = None
    m = re.fullmatch(r"(\d+(?:\.\d+)?)\s*(?:h|hr|hrs|hour|hours)?", t)
    if m:
        hours = float(m.group(1))
    else:
        m = re.fullmatch(r"(?:(\d+(?:\.\d+)?)\s*h(?:ours?|rs?)?)?\s*(?:(\d+)\s*m(?:in(?:ute)?s?)?)?", t)
        if m and (m.group(1) or m.group(2)):
            hours = float(m.group(1) or 0) + int(m.group(2) or 0) / 60
    if not hours or hours <= 0:
        return None
    return hours, now + datetime.timedelta(hours=hours), False


def describe_stop(parsed, now=None):
    """The line under 'Stop after': how long it is and when it stops."""
    now = now or datetime.datetime.now()
    hours, when, is_clock = parsed
    mins = int(round(hours * 60))
    length = f"{mins // 60} h {mins % 60:02d} min" if mins >= 60 else f"{mins} min"
    day = "today" if when.date() == now.date() else "tomorrow" if when.date() == (now + datetime.timedelta(days=1)).date() \
        else when.strftime("%a")
    clock = when.strftime("%I:%M %p").lstrip("0")
    return f"stops at {clock} {day}  -  in {length}" if is_clock else f"= {length}  -  stops at {clock} {day}"


def _parse(text):
    digits = "".join(ch for ch in text if ch.isdigit())
    return int(digits) if digits else 0


def _money_text(value):
    """Show an unset resource target as '-', while keeping 0 as its internal disabled value."""
    value = int(value or 0)
    return f"{value:,}" if value > 0 else "-"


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


def fit_dialog_bounds(screen_w, screen_h, req_body_w, req_body_h, chrome_h, scale=1.0):
    """Compute logical (width, height) for the scrollable body so Start fits inside small laptop screens."""
    scale = max(0.5, float(scale or 1.0))
    usable_w = max(320, int(screen_w) - 36)
    usable_h = max(320, int(screen_h) - 64)
    max_body_px = max(140, usable_h - max(0, int(chrome_h)))
    body_px = min(max(140, int(req_body_h)), max_body_px)
    body_w_px = min(max(300, int(req_body_w)), max(280, usable_w - 48))
    return (max(260, int(round(body_w_px / scale))), max(120, int(round(body_px / scale))))


def clamp_window_position(x, y, win_w, win_h, screen_w, screen_h, bottom_margin=48):
    """Keep a floating window inside the visible screen work area."""
    max_x = max(8, int(screen_w) - int(win_w) - 8)
    max_y = max(8, int(screen_h) - int(win_h) - int(bottom_margin))
    return (max(8, min(int(x), max_x)), max(8, min(int(y), max_y)))


class StartDialog(ctk.CTkToplevel):
    def __init__(self, master, on_start):
        """Settings for the bot that owns this chathead."""
        super().__init__(master)
        self.on_start = on_start
        self._panels = []                    # (switch variable, details frame): the details show only while it is on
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
        ctk.CTkLabel(titles, text="Start", text_color=TEXT, height=20,
                     font=ctk.CTkFont("Segoe UI", 16, "bold")).pack(anchor="w")
        for w in (head, titles, *titles.winfo_children()):
            w.bind("<ButtonPress-1>", self._drag_start)
            w.bind("<B1-Motion>", self._drag_move)
        preset_row = ctk.CTkFrame(head, fg_color="transparent")
        preset_row.pack(side="right")
        ctk.CTkLabel(preset_row, text="Preset:", width=48, anchor="w", text_color=MUTED,
                     font=ctk.CTkFont("Segoe UI", 11, "bold")).pack(side="left", padx=(0, 5))
        self.preset_var = tk.StringVar(value=PRESET_TITLE)
        self.preset_menu = ctk.CTkOptionMenu(
            preset_row, values=[PRESET_NEW], variable=self.preset_var, command=self._preset_chosen, width=170, height=26,
            corner_radius=8, fg_color="#e6eaee", button_color="#dde2e7", button_hover_color="#d0d6dc",
            text_color=TEXT, dropdown_fg_color="white", dropdown_text_color=TEXT, dropdown_hover_color="#eef2f5",
            font=ctk.CTkFont("Segoe UI", 12, "bold"), dropdown_font=ctk.CTkFont("Segoe UI", 12))
        self.preset_menu.pack(side="left")

        self._icons = _loot_icons()
        self.entries = {}
        body = ctk.CTkScrollableFrame(card, fg_color="transparent",
                                      scrollbar_button_color="#d1d5db", scrollbar_button_hover_color="#b8bec6")
        body.pack(fill="both", expand=True, padx=14, pady=(4, 0))
        self._head = head
        self._body = body

        # Input mode belongs to this chathead.  Keeping it in the Play window lets every
        # bot (including extra LDPlayer chatheads) choose ADB or Screen + Mouse at start.
        input_row = ctk.CTkFrame(body, fg_color="#f6f8fa", corner_radius=10)
        input_row.pack(fill="x", pady=(0, 7))
        input_text = ctk.CTkFrame(input_row, fg_color="transparent")
        input_text.pack(side="left", fill="x", expand=True, padx=(11, 6), pady=7)
        ctk.CTkLabel(input_text, text="Background mode (ADB)", text_color=TEXT, anchor="w",
                     font=ctk.CTkFont("Segoe UI", 12, "bold")).pack(fill="x")
        self.input_hint = ctk.CTkLabel(input_text, text="", text_color=MUTED, anchor="w",
                                       font=ctk.CTkFont("Segoe UI", 10))
        self.input_hint.pack(fill="x")
        self.adb_mode = tk.BooleanVar(value=bool(config.get("adb_mode")))
        self.adb_switch = ctk.CTkSwitch(input_row, text="", variable=self.adb_mode, width=46,
                                        progress_color=ACCENT, command=self._input_mode_changed)
        self.adb_switch.pack(side="right", padx=11)
        self._input_mode_changed()

        ctk.CTkLabel(body, text="Target loot:", text_color=MUTED, anchor="w",
                     font=ctk.CTkFont("Segoe UI", 11, "bold")).pack(fill="x", padx=4, pady=(3, 1))

        def entry_box(parent, value, width=90, size=13):
            e = ctk.CTkEntry(parent, width=width, height=30, justify="right", corner_radius=8, fg_color="white",
                             border_width=1, border_color="#d6dbe1", text_color=TEXT,
                             font=ctk.CTkFont("Segoe UI", size, "bold"))
            e.insert(0, value)
            return e

        def money_row(parent, items, store, width=96, max_boxes=None):
            """Icon + money box, side by side (the short form, e.g. 1M, shows under each box).
            max_boxes (a dict): also a 'Max' tick under each box - the target is reached when that storage is full."""
            row = ctk.CTkFrame(parent, fg_color="transparent")
            row.pack(fill="x")
            for idx, key, cfg in items:
                cell = ctk.CTkFrame(row, fg_color="transparent")
                cell.pack(side="left", expand=True, fill="x", padx=2)
                if self._icons[idx]:
                    ctk.CTkLabel(cell, image=self._icons[idx], text="", width=22).pack(side="left")
                col = ctk.CTkFrame(cell, fg_color="transparent")
                col.pack(side="left", padx=(3, 0), fill="x", expand=True)
                e = entry_box(col, _money_text(config.get(cfg)), width, 12)
                e.pack(fill="x")
                e.bind("<FocusOut>", lambda ev, w=e: self._reformat(w))
                e.bind("<FocusIn>", lambda ev, w=e: w.configure(border_color=ACCENT))
                e.bind("<FocusOut>", lambda ev, w=e: w.configure(border_color="#d6dbe1"), add="+")
                self._add_hint(e, size=10, below=col)
                store[key] = (cfg, e)
                e._kept = int(config.get(cfg) or 0)              # the number typed here (kept while 'Max' shows '-')
                if max_boxes is not None:
                    var = tk.BooleanVar(value=bool(config.get(f"auto_stop_full_{key}")))
                    box = ctk.CTkCheckBox(col, text="Max", variable=var, fg_color=ACCENT, hover_color=ACCENT_HOVER,
                                          text_color=TEXT, font=ctk.CTkFont("Segoe UI", 11), checkbox_width=16,
                                          checkbox_height=16, width=50, command=lambda k=key: self._max_toggled(k))
                    box.pack(anchor="e", pady=(0, 2))
                    max_boxes[key] = (var, box)
            return row

        def segmented(parent, value, command):
            return ctk.CTkSegmentedButton(
                parent, values=list(MODES.values()), width=84, height=24, selected_color=ACCENT,
                selected_hover_color=ACCENT_HOVER, unselected_color="#e6eaee", unselected_hover_color="#dde2e7",
                fg_color="#e6eaee", text_color=TEXT, font=ctk.CTkFont("Segoe UI", 11, "bold"),
                command=command, variable=tk.StringVar(value=MODES[value]))

        def option(label, var, command):
            """One line with a switch. Returns (line, extra): `extra` is shown under the line only while it is on."""
            holder = ctk.CTkFrame(body, fg_color="transparent")
            holder.pack(fill="x", pady=(8, 0))
            line = ctk.CTkFrame(holder, fg_color="transparent")
            line.pack(fill="x")
            extra = ctk.CTkFrame(holder, fg_color="#f6f8fa", corner_radius=10)
            extra.pack(fill="x", pady=(6, 0))
            self._panels.append((var, extra))

            def toggled():
                command()
                self._sync_panels()                  # off: the details fold away and the window gets smaller

            ctk.CTkSwitch(line, text=label, variable=var, progress_color=ACCENT, text_color=TEXT,
                          font=ctk.CTkFont("Segoe UI", 13), command=toggled).pack(side="left")
            return line, extra, toggled

        # ---- what to look for: always visible ----------------------------------------------
        for i, (key, label, color) in enumerate(ROWS):
            r = ctk.CTkFrame(body, fg_color="#f6f8fa", corner_radius=10)
            r.pack(fill="x", pady=2)
            if self._icons[i]:
                ctk.CTkLabel(r, image=self._icons[i], text="").pack(side="left", padx=(10, 6), pady=5)
            else:
                ctk.CTkLabel(r, text="●", text_color=color, font=ctk.CTkFont("Segoe UI", 18)).pack(
                    side="left", padx=(12, 6), pady=5)
            ctk.CTkLabel(r, text=label, text_color=TEXT, font=ctk.CTkFont("Segoe UI", 13)).pack(side="left")
            e = entry_box(r, _money_text(config.get(key)), 140, 14)
            e.configure(height=32)
            e.pack(side="right", padx=8, pady=5)
            e.bind("<FocusOut>", lambda ev, w=e: self._reformat(w))
            e.bind("<FocusIn>", lambda ev, w=e: w.configure(border_color=ACCENT))
            e.bind("<FocusOut>", lambda ev, w=e: w.configure(border_color="#d6dbe1"), add="+")
            self._add_hint(e)
            self.entries[key] = e
        self.target_loot_anchor = self.entries["min_gold"]
        mode_row = ctk.CTkFrame(body, fg_color="transparent")
        mode_row.pack(fill="x", pady=(6, 0), padx=4)
        ctk.CTkLabel(mode_row, text="Attack when", text_color=MUTED, font=ctk.CTkFont("Segoe UI", 12)).pack(side="left")
        self.mode = tk.StringVar(value=config.get("loot_mode") or "any")
        self.mode_seg = segmented(mode_row, self.mode.get(), self._mode_changed)
        self.mode_seg.pack(side="right")
        self.hint = ctk.CTkLabel(mode_row, text="", text_color=MUTED)       # (kept for the Any / All switch)
        atk_row = ctk.CTkFrame(body, fg_color="transparent")
        atk_row.pack(fill="x", pady=(10, 0), padx=4)
        ctk.CTkLabel(atk_row, text="Attack", text_color=TEXT, font=ctk.CTkFont("Segoe UI", 13, "bold")).pack(side="left")
        self._attacks = {
            a["name"] if a.get("is_smart") else f"{a['name']}  ({a['count']})": a["folder"]
            for a in attacks.list_all()
        }
        names = list(self._attacks) or ["(no attacks)"]
        current = next((n for n, f in self._attacks.items() if f == config.get("active_attack")), names[0])
        self.attack_var = tk.StringVar(value=current)
        ctk.CTkOptionMenu(atk_row, values=names, variable=self.attack_var, width=200, height=30,
                          corner_radius=8, fg_color="#e6eaee", button_color="#dde2e7",
                          button_hover_color="#d0d6dc", text_color=TEXT, dropdown_fg_color="white",
                          dropdown_text_color=TEXT, dropdown_hover_color="#eef2f5",
                          font=ctk.CTkFont("Segoe UI", 12), dropdown_font=ctk.CTkFont("Segoe UI", 12),
                          state="normal" if self._attacks else "disabled").pack(side="right")

        event_row = ctk.CTkFrame(body, fg_color="#f6f8fa", corner_radius=10)
        event_row.pack(fill="x", pady=(8, 0))
        event_text = ctk.CTkFrame(event_row, fg_color="transparent")
        event_text.pack(side="left", fill="x", expand=True, padx=(11, 6), pady=7)
        ctk.CTkLabel(event_text, text="Event troops / Deploy leftover troops", text_color=TEXT, anchor="w",
                     font=ctk.CTkFont("Segoe UI", 12, "bold")).pack(fill="x")
        ctk.CTkLabel(event_text, text="Skip first base; after the recording deploy remaining troops before heroes",
                     text_color=MUTED, anchor="w",
                     font=ctk.CTkFont("Segoe UI", 10)).pack(fill="x")
        self.event_troops = tk.BooleanVar(value=bool(config.get("event_extra_troops_enabled")))
        ctk.CTkSwitch(event_row, text="", variable=self.event_troops, width=46,
                      progress_color=ACCENT,
                      command=lambda: config.update(
                          event_extra_troops_enabled=bool(self.event_troops.get()))).pack(side="right", padx=11)
        ctk.CTkFrame(body, height=1, fg_color="#e6eaee").pack(fill="x", pady=(12, 0))

        # ---- options: one line each, details only while switched on -------------------------
        self.auto_end = tk.BooleanVar(value=bool(config.get("auto_end_enabled")))
        line, extra, toggled_end = option("End battle at", self.auto_end, lambda: self._auto_end_changed())
        ctk.CTkLabel(line, text="%", text_color=TEXT, font=ctk.CTkFont("Segoe UI", 13, "bold")).pack(
            side="right", padx=(4, 0))
        self.end_pct = entry_box(line, str(config.get("auto_end_percent") or 50), 56, 14)
        self.end_pct.pack(side="right")
        self.ne_label = ctk.CTkLabel(extra, text="Keep fighting if the base has", text_color=MUTED, anchor="w",
                                     font=ctk.CTkFont("Segoe UI", 11))
        self.ne_label.pack(fill="x", padx=10, pady=(8, 0))
        inner = ctk.CTkFrame(extra, fg_color="transparent")
        inner.pack(fill="x", padx=6, pady=(2, 8))
        self.no_end_entries = {}
        money_row(inner, [(0, "gold", "no_end_gold"), (1, "elixir", "no_end_elixir"), (2, "dark", "no_end_dark")],
                  self.no_end_entries, 84)
        self._auto_end_changed()

        self.wall_on = tk.BooleanVar(value=bool(config.get("wall_upgrade_enabled")))
        line, extra, toggled = option("Upgrade walls", self.wall_on, lambda: self._wall_changed())
        self.wall_mode = config.get("wall_mode") or "any"
        self.wall_seg = segmented(line, self.wall_mode, self._wall_mode_changed)
        self.wall_seg.pack(side="right")
        ctk.CTkLabel(extra, text="when my loot is at least", text_color=MUTED, anchor="w",
                     font=ctk.CTkFont("Segoe UI", 11)).pack(fill="x", padx=10, pady=(8, 0))
        inner = ctk.CTkFrame(extra, fg_color="transparent")
        inner.pack(fill="x", padx=6, pady=(2, 4))
        self.wall_entries = {}
        money_row(inner, [(0, "gold", "wall_min_gold"), (1, "elixir", "wall_min_elixir")], self.wall_entries, 130)
        self.wall_hint = ctk.CTkLabel(extra, text="", text_color=MUTED, height=12, anchor="w",
                                      font=ctk.CTkFont("Segoe UI", 10))
        ctk.CTkFrame(extra, height=4, fg_color="transparent").pack()       # (the hint text stays hidden: less to read)
        self._wall_changed()

        self.auto_stop = tk.BooleanVar(value=bool(config.get("auto_stop_enabled")))
        line, extra, toggled = option("Stop when my loot reaches", self.auto_stop, lambda: self._auto_stop_changed())
        self.stop_mode = config.get("auto_stop_mode") or "any"
        self.stop_seg = segmented(line, self.stop_mode, self._stop_mode_changed)
        self.stop_seg.pack(side="right")
        inner = ctk.CTkFrame(extra, fg_color="transparent")
        inner.pack(fill="x", padx=6, pady=(8, 8))
        self.stop_entries = {}
        self.max_boxes = {}
        money_row(inner, [(0, "gold", "auto_stop_gold"), (1, "elixir", "auto_stop_elixir"),
                          (2, "dark", "auto_stop_dark")], self.stop_entries, 84, self.max_boxes)
        self._refresh_max()
        self._auto_stop_changed()

        self.sd_on = tk.BooleanVar(value=bool(config.get("auto_shutdown_enabled")))
        line, extra, toggled = option("Stop after", self.sd_on, lambda: self._sd_changed())
        self.sd_unit = ctk.CTkLabel(line, text="hours", text_color=TEXT, width=44, anchor="w",
                                    font=ctk.CTkFont("Segoe UI", 13, "bold"))
        self.sd_unit.pack(side="right", padx=(4, 0))
        self.sd_hours = entry_box(line, config.get("auto_shutdown_text") or f"{float(config.get('auto_shutdown_hours') or 5):g}",
                                  96, 14)
        self.sd_hours.pack(side="right")
        self._stop_target = None        # a stop time set by hand (box / buttons); None = follow the hours box
        self._hours_shown = ""
        trow = ctk.CTkFrame(extra, fg_color="transparent")
        trow.pack(fill="x", padx=10, pady=(8, 0))
        small = dict(width=44, height=28, corner_radius=8, fg_color="#e6eaee", hover_color="#dde2e7", text_color=TEXT,
                     font=ctk.CTkFont("Segoe UI", 11, "bold"))
        ctk.CTkLabel(trow, text="Stops at", text_color=MUTED, font=ctk.CTkFont("Segoe UI", 11)).pack(side="left", padx=(2, 6))
        for label, mins in (("-1h", -60), ("-10m", -10)):
            ctk.CTkButton(trow, text=label, command=lambda m=mins: self._nudge(m), **small).pack(side="left", padx=2)
        self.sd_time = entry_box(trow, "", 92, 13)
        self.sd_time.configure(justify="center")
        self.sd_time.pack(side="left", padx=4)
        for label, mins in (("+10m", 10), ("+1h", 60)):
            ctk.CTkButton(trow, text=label, command=lambda m=mins: self._nudge(m), **small).pack(side="left", padx=2)
        self.sd_hint = ctk.CTkLabel(extra, text="", text_color=ACCENT, anchor="w", font=ctk.CTkFont("Segoe UI", 11, "bold"))
        self.sd_hint.pack(fill="x", padx=12, pady=(4, 0))
        self.sd_hours.bind("<KeyRelease>", self._hours_typed)
        self.sd_time.bind("<KeyRelease>", self._time_typed)
        self.sd_time.bind("<FocusOut>", lambda e: self._sd_hint())
        self.sd_pc = tk.BooleanVar(value=bool(config.get("pc_off_on_stop") or config.get("auto_shutdown_pc")))
        self.sd_pc_box = ctk.CTkCheckBox(extra, text="Turn off the PC when done (not on errors)", variable=self.sd_pc,
                                         fg_color=ACCENT, hover_color=ACCENT_HOVER, text_color=TEXT,
                                         font=ctk.CTkFont("Segoe UI", 12), checkbox_width=18, checkbox_height=18)
        self.sd_pc_box.pack(anchor="w", padx=12, pady=(10, 4))
        self.sd_err = tk.BooleanVar(value=bool(config.get("pc_off_on_error")))
        self.sd_err_box = ctk.CTkCheckBox(extra, text="Turn off the PC if an error happens", variable=self.sd_err,
                                          fg_color=ACCENT, hover_color=ACCENT_HOVER, text_color=TEXT,
                                          font=ctk.CTkFont("Segoe UI", 12), checkbox_width=18, checkbox_height=18)
        self.sd_err_box.pack(anchor="w", padx=12, pady=(4, 10))
        self._sd_changed()

        # actions
        btns = ctk.CTkFrame(card, fg_color="transparent")
        btns.pack(fill="x", padx=14, pady=(14, 16))
        self._btns = btns
        ctk.CTkButton(btns, text="Cancel", width=100, height=40, corner_radius=10, fg_color="transparent",
                      border_width=1, border_color="#d6dbe1", text_color=TEXT, hover_color="#eef2f5",
                      font=ctk.CTkFont("Segoe UI", 13), command=self.destroy).pack(side="left", padx=4)
        self.start_button = ctk.CTkButton(btns, text="▶  Start", height=40, corner_radius=10, fg_color=ACCENT,
                                          hover_color=ACCENT_HOVER, font=ctk.CTkFont("Segoe UI", 14, "bold"),
                                          command=self._start)
        self.start_button.pack(side="left", fill="x", expand=True, padx=4)

        self._sync_panels()
        self._refresh_presets()
        last = config.get("start_preset")
        if last and last in presets.load():          # this bot opens with the preset it used last
            self._apply(presets.load()[last])
            self.preset_var.set(last)
        self.bind("<Return>", lambda e: self._start())
        self.bind("<Escape>", lambda e: self.destroy())
        self.after(50, self._center)

    # ---------- window ----------
    def _fit_to_screen(self, recenter=False):
        if not hasattr(self, "_body"):
            return
        self.update_idletasks()
        scale = ctk.ScalingTracker.get_widget_scaling(self)
        screen_w, screen_h = self.winfo_screenwidth(), self.winfo_screenheight()
        chrome_h = self._head.winfo_reqheight() + self._btns.winfo_reqheight() + int(round(60 * scale))
        req_w = max(self._body.winfo_reqwidth(), int(round(370 * scale)))
        req_h = self._body.winfo_reqheight()
        logical_w, logical_h = fit_dialog_bounds(screen_w, screen_h, req_w, req_h, chrome_h, scale=scale)
        self._body.configure(width=logical_w, height=logical_h)
        self.update_idletasks()
        w, h = self.winfo_reqwidth(), self.winfo_reqheight()
        if recenter:
            x = (screen_w - w) // 2
            y = (screen_h - h) // 3
        else:
            x, y = self.winfo_x(), self.winfo_y()
        x, y = clamp_window_position(x, y, w, h, screen_w, screen_h)
        self.geometry(f"+{x}+{y}")

    def _center(self):
        self._fit_to_screen(recenter=True)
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
        entry.insert(0, _money_text(v))

    def _mode_changed(self, label):
        self.mode.set(next(k for k, v in MODES.items() if v == label))
        self.hint.configure(text=MODE_HINT[self.mode.get()])

    def _input_mode_changed(self):
        rows = launcher.list_instances()
        current = next((row for row in rows if row["serial"] == config.get("device")), None)
        sole = launcher.sole_running_instance(rows)
        target = current.get("name") if current else config.get("device")
        selected = (f" · {target} · auto" if sole and sole["serial"] == config.get("device")
                    else f" · {target}" if target else "")
        self.input_hint.configure(text=(("On · can run in the background" if self.adb_mode.get()
                                         else "Off · uses the visible screen and physical mouse") + selected))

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

    def _stop_info(self):
        """(hours from now, stop datetime, is_clock) for what the window says now, or None."""
        if self._stop_target is not None:
            now = datetime.datetime.now()
            t = self._stop_target
            if t <= now + datetime.timedelta(minutes=1):
                t += datetime.timedelta(days=1)
            return (t - now).total_seconds() / 3600, t, True
        return parse_stop(self.sd_hours.get())

    def _stop_text(self):
        """What is kept for next time: the clock time when it was set by time, else the hours box."""
        if self._stop_target is not None:
            info = self._stop_info()
            return info[1].strftime("%I:%M %p").lstrip("0").lower()
        return self.sd_hours.get().strip()

    def _hours_typed(self, _e=None):
        if self.sd_hours.get() != self._hours_shown:        # typed by hand (not a key like Tab): follow the hours
            self._stop_target = None
        self._sd_hint()

    def _time_typed(self, _e=None):
        parsed = parse_stop(self.sd_time.get())
        if parsed and parsed[2]:
            self._stop_target = parsed[1]
        self._sd_hint(editing_time=True)

    def _nudge(self, minutes):
        """-1h / -10m / +10m / +1h on the stop time."""
        if str(self.sd_hours.cget("state")) == "disabled":
            return
        now = datetime.datetime.now()
        info = self._stop_info()
        base = info[1] if info else now + datetime.timedelta(hours=1)
        new = (base + datetime.timedelta(minutes=minutes)).replace(second=0, microsecond=0)
        self._stop_target = max(new, now + datetime.timedelta(minutes=5))
        self._sd_hint()

    def _sd_hint(self, editing_time=False):
        """Keeps the hours box, the stop time and the line under them in step. Refreshes by itself."""
        try:
            if not self.sd_hint.winfo_exists():
                return
            if getattr(self, "_sd_job", None):
                self.after_cancel(self._sd_job)
            info = self._stop_info()
            if info:
                hours, when, is_clock = info
                if not editing_time:
                    self._put(self.sd_time, when.strftime("%I:%M %p").lstrip("0"))
                if self._stop_target is not None:                # set by time: the hours box shows what it equals
                    self._hours_shown = f"{hours:.2f}".rstrip("0").rstrip(".")
                    self._put(self.sd_hours, self._hours_shown)
                    self.sd_unit.configure(text="hours")
                else:
                    self.sd_unit.configure(text="" if is_clock else "hours")
                self.sd_hint.configure(text=describe_stop(info), text_color=ACCENT)
            else:
                self.sd_hint.configure(text="Type hours (4 or 4.5) or a time (4 am, 16:30)", text_color=MUTED)
                self.sd_unit.configure(text="hours")
            if not self.sd_on.get():                              # a switched-off box stays greyed out
                for w in (self.sd_hours, self.sd_time):
                    w.configure(state="disabled", text_color=MUTED)
            self._sd_job = self.after(20000, self._sd_hint)
        except tk.TclError:
            pass

    def _sd_changed(self):
        on = bool(self.sd_on.get())
        self._sd_hint()
        for w in (self.sd_hours, self.sd_time):
            w.configure(state="normal" if on else "disabled", text_color=TEXT if on else MUTED)
        self.sd_pc_box.configure(state="normal" if on else "disabled")
        self.sd_err_box.configure(state="normal" if on else "disabled")

    def _stop_mode_changed(self, label):
        self.stop_mode = next(k for k, v in MODES.items() if v == label)

    def _max_toggled(self, key):
        """'Max' ticked: that box shows '-' (its number is ignored, the storage being full is the target). Unticked:
        the number typed before comes back."""
        e = self.stop_entries[key][1]
        if self.max_boxes[key][0].get():
            if e.get().strip() != "-":
                e._kept = _parse(e.get())
            self._put(e, "-")
        else:
            self._put_money(e, e._kept)
        e._hint_update()
        self._auto_stop_changed()

    def _refresh_max(self):
        for key, (cfg, e) in self.stop_entries.items():
            if self.max_boxes[key][0].get():
                if e.get().strip() != "-":
                    e._kept = _parse(e.get())
                self._put(e, "-")
            elif e.get().strip() == "-":
                self._put_money(e, e._kept)

    def _stop_kept(self, key):
        """The number of a 'Stop when my loot reaches' box (the typed one, also while 'Max' shows '-')."""
        e = self.stop_entries[key][1]
        return e._kept if self.max_boxes[key][0].get() else _parse(e.get())

    def _auto_stop_changed(self):
        on = bool(self.auto_stop.get())
        for key, (_cfg, e) in self.stop_entries.items():
            live = on and not self.max_boxes[key][0].get()
            e.configure(state="normal" if live else "disabled", text_color=TEXT if live else MUTED)
            e._hint_update()
        self.stop_seg.configure(state="normal" if on else "disabled")
        for _var, box in getattr(self, "max_boxes", {}).values():
            box.configure(state="normal" if on else "disabled")

    # ---------- presets ----------
    def _refresh_presets(self):
        """The menu: the saved presets, then the actions (save / delete only make sense with a preset chosen)."""
        names = list(presets.load())
        chosen = self.preset_var.get() in names
        actions = [PRESET_NEW] + ([PRESET_SAVE, PRESET_DELETE] if chosen else [])
        self.preset_menu.configure(values=names + actions)

    def _snapshot(self):
        """Everything the window shows now, as settings (the 'turn off the PC' tick is left out on purpose)."""
        v = {key: _parse(e.get()) for key, e in self.entries.items()}
        parsed = self._stop_info()
        hours = max(0.1, parsed[0]) if parsed else 5.0
        v.update(auto_shutdown_text=self._stop_text(), loot_mode=self.mode.get(), active_attack=self._attacks.get(self.attack_var.get()),
                 event_extra_troops_enabled=bool(self.event_troops.get()),
                 auto_end_enabled=bool(self.auto_end.get()),
                 auto_end_percent=min(100, max(1, _parse(self.end_pct.get()) or 50)),
                 wall_upgrade_enabled=bool(self.wall_on.get()), wall_mode=self.wall_mode,
                 auto_stop_enabled=bool(self.auto_stop.get()), auto_stop_mode=self.stop_mode,
                 auto_shutdown_enabled=bool(self.sd_on.get()), auto_shutdown_hours=hours)
        for store in (self.no_end_entries, self.wall_entries):
            v.update({cfg: _parse(e.get()) for cfg, e in store.values()})
        v.update({cfg: self._stop_kept(key) for key, (cfg, e) in self.stop_entries.items()})
        v.update({f"auto_stop_full_{k}": bool(var.get()) for k, (var, _b) in self.max_boxes.items()})
        return v

    @staticmethod
    def _put(entry, text):
        entry.configure(state="normal")              # a switched-off box can't be written to
        entry.delete(0, "end")
        entry.insert(0, text)
        if hasattr(entry, "_hint_update"):
            entry._hint_update()                     # the short form (1M, 700K) follows the new number

    def _put_money(self, entry, value):
        self._put(entry, _money_text(value))

    def _apply(self, v):
        """Fill the window with a preset (missing values stay as they are)."""
        for key, e in self.entries.items():
            if key in v:
                self._put_money(e, v[key])
        if v.get("loot_mode") in MODES:
            self.mode.set(v["loot_mode"])
            self.mode_seg.set(MODES[v["loot_mode"]])
        name = next((n for n, f in self._attacks.items() if f == v.get("active_attack")), None)
        if name:
            self.attack_var.set(name)
        if "event_extra_troops_enabled" in v:
            self.event_troops.set(bool(v["event_extra_troops_enabled"]))
        if "auto_end_enabled" in v:
            self.auto_end.set(bool(v["auto_end_enabled"]))
        if "auto_end_percent" in v:
            self._put(self.end_pct, str(v["auto_end_percent"]))
        for cfg, e in self.no_end_entries.values():
            if cfg in v:
                self._put_money(e, v[cfg])
        self._auto_end_changed()
        if "wall_upgrade_enabled" in v:
            self.wall_on.set(bool(v["wall_upgrade_enabled"]))
        if v.get("wall_mode") in MODES:
            self.wall_mode = v["wall_mode"]
            self.wall_seg.set(MODES[self.wall_mode])
        for cfg, e in self.wall_entries.values():
            if cfg in v:
                self._put_money(e, v[cfg])
        self._wall_changed()
        if "auto_stop_enabled" in v:
            self.auto_stop.set(bool(v["auto_stop_enabled"]))
        if v.get("auto_stop_mode") in MODES:
            self.stop_mode = v["auto_stop_mode"]
            self.stop_seg.set(MODES[self.stop_mode])
        for cfg, e in self.stop_entries.values():
            if cfg in v:
                e._kept = int(v[cfg] or 0)
                self._put_money(e, e._kept)
        for k, (var, _b) in self.max_boxes.items():
            if f"auto_stop_full_{k}" in v:
                var.set(bool(v[f"auto_stop_full_{k}"]))
        self._refresh_max()
        self._auto_stop_changed()
        if "auto_shutdown_enabled" in v:
            self.sd_on.set(bool(v["auto_shutdown_enabled"]))
        if v.get("auto_shutdown_text"):
            self._stop_target = None
            self._put(self.sd_hours, v["auto_shutdown_text"])
        elif "auto_shutdown_hours" in v:
            self._put(self.sd_hours, f"{float(v['auto_shutdown_hours']):g}")
        self._sd_changed()
        self._sync_panels()

    def _sync_panels(self):
        """Show the details of every switch that is on, fold away the others (the window follows the size)."""
        for var, extra in self._panels:
            if var.get():
                extra.pack(fill="x", pady=(6, 0))
            else:
                extra.pack_forget()
        if self.winfo_viewable():
            self._fit_to_screen(recenter=False)

    def _preset_chosen(self, value):
        current = config.get("start_preset")
        if value == PRESET_NEW or (value == PRESET_SAVE and current not in presets.load()):
            name = self._ask_name()
            if not name:
                self.preset_var.set(current if current in presets.load() else PRESET_TITLE)
                return
            if name in presets.load() and not self._confirm(f"A preset named '{name}' already exists. Replace it?"):
                self.preset_var.set(current if current in presets.load() else PRESET_TITLE)
                return
            presets.save(name, self._snapshot())
            value = name
        elif value == PRESET_SAVE:
            presets.save(current, self._snapshot())
            value = current
        elif value == PRESET_DELETE:
            if self._confirm(f"Delete the preset '{current}'?"):
                presets.delete(current)
                config.update(start_preset="")
                self.preset_var.set(PRESET_TITLE)
            else:
                self.preset_var.set(current)
            self._refresh_presets()
            return
        else:
            self._apply(presets.load().get(value, {}))
        config.update(start_preset=value)
        self.preset_var.set(value)
        self._refresh_presets()

    def _confirm(self, text):
        """Yes / No on top of everything (this window is always on top, a normal box would hide behind it)."""
        return ctypes.windll.user32.MessageBoxW(None, text, "Macroribai", 0x4 | 0x20 | 0x40000 | 0x10000) == 6

    def _ask_name(self):
        """A small name box over this window. Returns the name, or None when cancelled."""
        win = ctk.CTkToplevel(self)
        win.overrideredirect(True)
        win.attributes("-topmost", True)
        card = ctk.CTkFrame(win, fg_color="white", corner_radius=12, border_width=1, border_color=BORDER)
        card.pack()
        ctk.CTkLabel(card, text="Preset name", text_color=TEXT, font=ctk.CTkFont("Segoe UI", 13, "bold")).pack(
            anchor="w", padx=16, pady=(14, 4))
        box = ctk.CTkEntry(card, width=230, height=32, corner_radius=8, fg_color="white", border_width=1,
                           border_color="#d6dbe1", text_color=TEXT, font=ctk.CTkFont("Segoe UI", 13),
                           placeholder_text="e.g. Main account")
        box.pack(padx=16)
        result = {"name": None}

        def ok(_e=None):
            name = box.get().strip()[:30]
            if name and name not in (PRESET_TITLE, PRESET_NEW, PRESET_SAVE, PRESET_DELETE):
                result["name"] = name
                win.destroy()

        row = ctk.CTkFrame(card, fg_color="transparent")
        row.pack(fill="x", padx=16, pady=(10, 14))
        ctk.CTkButton(row, text="Cancel", width=80, height=32, fg_color="transparent", border_width=1,
                      border_color="#d6dbe1", text_color=TEXT, hover_color="#eef2f5",
                      font=ctk.CTkFont("Segoe UI", 12), command=win.destroy).pack(side="left")
        ctk.CTkButton(row, text="Save", height=32, fg_color=ACCENT, hover_color=ACCENT_HOVER,
                      font=ctk.CTkFont("Segoe UI", 12, "bold"), command=ok).pack(side="left", fill="x", expand=True,
                                                                                  padx=(8, 0))
        box.bind("<Return>", ok)
        win.bind("<Escape>", lambda e: win.destroy())
        win.update_idletasks()
        win.geometry(f"+{self.winfo_x() + (self.winfo_width() - win.winfo_width()) // 2}+{self.winfo_y() + 90}")
        win.grab_set()
        win.after(80, lambda: (win.focus_force(), box.focus_set()))
        self.wait_window(win)
        return result["name"]

    def _start(self):
        current = config.get("start_preset")
        if current and current in presets.load():        # Start also saves the changes into the chosen preset
            presets.save(current, self._snapshot())
        mins = {key: _parse(e.get()) for key, e in self.entries.items()}
        mode = self.mode.get()
        attack = self._attacks.get(self.attack_var.get())
        pct = min(100, max(1, _parse(self.end_pct.get()) or 50))
        enabled = bool(self.auto_end.get())
        stop_vals = {key: _parse(e.get()) for key, (cfg, e) in self.stop_entries.items()}
        max_flags = {k: bool(v.get()) for k, (v, _b) in self.max_boxes.items()}
        stop_on = bool(self.auto_stop.get()) and (any(stop_vals.values()) or any(max_flags.values()))
        parsed = self._stop_info()
        hours = max(0.1, parsed[0]) if parsed else 5.0
        config.update(auto_shutdown_text=self._stop_text())
        config.update(**{f"auto_stop_full_{k}": v for k, v in max_flags.items()})
        config.update(auto_shutdown_enabled=bool(self.sd_on.get()), auto_shutdown_hours=hours,
                      auto_shutdown_pc=bool(self.sd_pc.get()), pc_off_on_stop=bool(self.sd_pc.get()) and bool(self.sd_on.get()),
                      pc_off_on_error=bool(self.sd_err.get()) and bool(self.sd_on.get()))
        shutdown = (hours, bool(self.sd_pc.get())) if self.sd_on.get() else None
        no_end = {k: _parse(e.get()) for k, (cfg, e) in self.no_end_entries.items()}
        config.update(**{cfg: no_end[k] for k, (cfg, e) in self.no_end_entries.items()})
        wall_vals = {res: _parse(e.get()) for res, (cfg, e) in self.wall_entries.items()}
        wall_on = bool(self.wall_on.get()) and any(wall_vals.values())
        config.update(wall_upgrade_enabled=bool(self.wall_on.get()), wall_min_gold=wall_vals["gold"],
                      wall_min_elixir=wall_vals["elixir"], wall_mode=self.wall_mode)
        config.update(loot_mode=mode, active_attack=attack, auto_end_enabled=enabled, auto_end_percent=pct,
                      event_extra_troops_enabled=bool(self.event_troops.get()),
                      auto_stop_enabled=bool(self.auto_stop.get()), auto_stop_mode=self.stop_mode,
                      **{cfg: self._stop_kept(key) for key, (cfg, e) in self.stop_entries.items()}, **mins)
        self.destroy()
        self.on_start(bool(self.adb_mode.get()),
                      {"gold": mins["min_gold"], "elixir": mins["min_elixir"], "dark": mins["min_dark"]},
                      mode, attack, pct if enabled else None, (stop_vals, self.stop_mode, max_flags) if stop_on else None,
                      dict(wall_vals, mode=self.wall_mode) if wall_on else None,
                      no_end if enabled and any(no_end.values()) else None,
                      shutdown, bool(self.event_troops.get()))
