"""Small window shown on Play: minimum loot + match mode, then Start.

Borderless (no minimize / maximize / close buttons), rounded card, draggable by its header.
"""
import ctypes
import datetime
import math
import os
import re
import tkinter as tk

import customtkinter as ctk
import numpy as np
from PIL import Image, ImageDraw, ImageFilter

from .. import attacks, config, launcher, presets, smart_attack
from .settings import ACCENT, ACCENT_HOVER, BORDER, LOGO, MUTED, TEXT

KEY = "#010203"   # see-through colour around the rounded card
ROWS = (("min_gold", "Gold", "#c99a00"), ("min_elixir", "Elixir", "#c23bb5"), ("min_dark", "Dark Elixir", "#5b3f8c"))
MODES = {"any": "Any", "all": "All"}
WALL_HINT = {"any": "Upgrades walls once ANY storage hits its minimum · 0 = skip",
             "all": "Upgrades walls once ALL storages hit their minimums · 0 = skip"}
MODE_HINT = {"any": "Attacks if ANY one target above is met", "all": "Attacks only if ALL targets above are met"}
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
    """Parse loot/number input with optional K/M/B suffixes (e.g. '1.5M', '750k', '1,200,000')."""
    s = str(text or "").strip().lower().replace(",", "").replace(" ", "")
    if not s or s == "-":
        return 0
    mult = 1
    if s.endswith("b"):
        mult, s = 1_000_000_000, s[:-1]
    elif s.endswith("m"):
        mult, s = 1_000_000, s[:-1]
    elif s.endswith("k"):
        mult, s = 1_000, s[:-1]
    m = re.search(r"\d+(?:\.\d+)?", s)
    if not m:
        return 0
    try:
        return int(round(float(m.group(0)) * mult))
    except (ValueError, OverflowError):
        return 0


def _money_text(value):
    """Show an unset resource target as '-', while keeping 0 as its internal disabled value."""
    value = int(value or 0)
    return f"{value:,}" if value > 0 else "-"


def _cubic_bezier(p0, p1, p2, p3, n=16):
    pts = []
    for i in range(n + 1):
        t = i / n
        mt = 1.0 - t
        pts.append((
            mt**3 * p0[0] + 3 * mt**2 * t * p1[0] + 3 * mt * t**2 * p2[0] + t**3 * p3[0],
            mt**3 * p0[1] + 3 * mt**2 * t * p1[1] + 3 * mt * t**2 * p2[1] + t**3 * p3[1],
        ))
    return pts


def _droplet_points(u):
    """Clash-style plump teardrop leaning slightly upper-right."""
    pts = []
    pts += _cubic_bezier((13.9 * u, 2.3 * u), (10.8 * u, 3.8 * u), (5.0 * u, 4.6 * u), (3.1 * u, 9.2 * u), 18)
    pts += _cubic_bezier((3.1 * u, 9.2 * u), (2.2 * u, 12.8 * u), (5.2 * u, 15.8 * u), (9.2 * u, 15.7 * u), 18)[1:]
    pts += _cubic_bezier((9.2 * u, 15.7 * u), (13.7 * u, 15.6 * u), (15.3 * u, 11.4 * u), (14.5 * u, 7.6 * u), 18)[1:]
    pts += _cubic_bezier((14.5 * u, 7.6 * u), (13.9 * u, 5.4 * u), (13.9 * u, 3.8 * u), (13.9 * u, 2.3 * u), 14)[1:]
    return pts


def _draw_gold_coin(size):
    """Clash-style 3D gold coin with thick black rim, diagonal shine, and clean inner ring."""
    S = size * 6
    u = S / 18.0
    yy, xx = np.mgrid[0:S, 0:S].astype(np.float32)
    img = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    d.ellipse((1.4 * u, 2.1 * u, 15.8 * u, 16.5 * u), fill=(18, 14, 10, 255))
    d.ellipse((2.2 * u, 1.3 * u, 16.6 * u, 15.7 * u), fill=(18, 14, 10, 255))
    d.ellipse((2.1 * u, 2.7 * u, 15.1 * u, 15.7 * u), fill=(214, 142, 12, 255))

    face_mask = Image.new("L", (S, S), 0)
    ImageDraw.Draw(face_mask).ellipse((2.9 * u, 2.0 * u, 15.9 * u, 15.0 * u), fill=255)
    m = np.array(face_mask) > 0
    # '/' diagonal shine matching Clash HUD coin
    diag = (xx - yy) / S
    t = np.clip((diag - 0.02) * 14.0, 0.0, 1.0)
    r = 255 * (1 - t) + 252 * t
    g = 244 * (1 - t) + 198 * t
    b = 92 * (1 - t) + 18 * t
    dist = np.sqrt(((xx - 9.4 * u) / (6.5 * u)) ** 2 + ((yy - 8.5 * u) / (6.5 * u)) ** 2)
    rim = np.clip((dist - 0.82) * 3.0, 0.0, 0.25)
    face = np.zeros((S, S, 4), dtype=np.uint8)
    face[..., 0] = np.clip(r * (1 - rim * 0.35), 0, 255).astype(np.uint8)
    face[..., 1] = np.clip(g * (1 - rim * 0.55), 0, 255).astype(np.uint8)
    face[..., 2] = np.clip(b * (1 - rim * 0.8), 0, 255).astype(np.uint8)
    face[..., 3] = np.where(m, 255, 0).astype(np.uint8)
    img.alpha_composite(Image.fromarray(face, "RGBA"))
    ImageDraw.Draw(img).ellipse((4.6 * u, 3.7 * u, 14.2 * u, 13.3 * u),
                                outline=(176, 114, 12, 230), width=max(2, round(0.55 * u)))
    return img.resize((size, size), Image.LANCZOS)


def _draw_loot_droplet(kind, size):
    """Clash-style glossy 3D Elixir or Dark Elixir droplet with black outline."""
    S = size * 6
    u = S / 18.0
    yy, xx = np.mgrid[0:S, 0:S].astype(np.float32)
    mask_im = Image.new("L", (S, S), 0)
    ImageDraw.Draw(mask_im).polygon(_droplet_points(u), fill=255)
    outer_im = mask_im.filter(ImageFilter.MaxFilter(max(3, round(1.9 * u)) | 1))

    dx = (xx - 10.6 * u) / (8.5 * u)
    dy = (yy - 7.8 * u) / (8.5 * u)
    d0 = np.clip(np.sqrt(dx * dx + dy * dy), 0.0, 1.0)
    sx = (xx - 10.7 * u) / (1.7 * u)
    sy = (yy - 7.3 * u) / (1.4 * u)
    spec = np.exp(-(sx * sx + sy * sy) * 1.5)
    if kind == "elixir":
        base = np.array([252, 122, 255], dtype=np.float32)
        mid = np.array([224, 38, 236], dtype=np.float32)
        edge = np.array([112, 12, 142], dtype=np.float32)
    else:
        base = np.array([128, 116, 140], dtype=np.float32)
        mid = np.array([62, 52, 74], dtype=np.float32)
        edge = np.array([26, 20, 34], dtype=np.float32)
    t1 = np.clip(d0 * 1.6, 0.0, 1.0)[..., None]
    t2 = np.clip((d0 - 0.55) / 0.45, 0.0, 1.0)[..., None]
    col = base * (1 - t1) + mid * t1
    col = col * (1 - t2) + edge * t2
    col = col * (1 - spec[..., None]) + np.array([255, 255, 255], dtype=np.float32) * spec[..., None]
    col = np.clip(col, 0, 255).astype(np.uint8)
    out = np.zeros((S, S, 4), dtype=np.uint8)
    om = np.array(outer_im) > 0
    im_m = np.array(mask_im) > 0
    out[om] = [18, 16, 20, 255]
    out[im_m, :3] = col[im_m]
    out[im_m, 3] = 255
    return Image.fromarray(out, "RGBA").resize((size, size), Image.LANCZOS)


def _draw_symbol_pil(name, size=18):
    """Draw crisp 6x-supersampled colored icons in Python (no external PNG files needed)."""
    if name == "gold":
        return _draw_gold_coin(size)
    if name in ("elixir", "dark"):
        return _draw_loot_droplet(name, size)
    s = 6
    S = size * s
    img = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    u = S / 18.0
    teal, teal_dark = (18, 184, 184, 255), (14, 145, 145, 255)
    slate, slate_light = (51, 65, 85, 255), (100, 116, 139, 255)
    red, amber, brick = (229, 72, 77, 255), (245, 158, 11, 255), (217, 119, 6, 255)
    white = (255, 255, 255, 255)

    if name == "monitor":
        d.rounded_rectangle((1.5 * u, 2.5 * u, 16.5 * u, 12.5 * u), radius=2 * u, fill=slate)
        d.rounded_rectangle((3 * u, 4 * u, 15 * u, 11 * u), radius=1 * u, fill=teal)
        d.rectangle((7.5 * u, 12.5 * u, 10.5 * u, 14.5 * u), fill=slate_light)
        d.rounded_rectangle((5 * u, 14.3 * u, 13 * u, 15.8 * u), radius=0.7 * u, fill=slate)
    elif name == "target":
        d.ellipse((1.5 * u, 1.5 * u, 16.5 * u, 16.5 * u), fill=red)
        d.ellipse((4.2 * u, 4.2 * u, 13.8 * u, 13.8 * u), fill=white)
        d.ellipse((6.8 * u, 6.8 * u, 11.2 * u, 11.2 * u), fill=red)
    elif name == "sword":
        # Angled steel blade + gold crossguard & pommel
        d.polygon([(14.8 * u, 2.2 * u), (15.8 * u, 3.2 * u), (7.6 * u, 11.6 * u), (6.4 * u, 10.4 * u)], fill=slate_light)
        d.polygon([(14.8 * u, 2.2 * u), (15.8 * u, 3.2 * u), (12 * u, 7 * u)], fill=slate)
        d.line((4.2 * u, 8.2 * u, 9.8 * u, 13.8 * u), fill=amber, width=max(2, round(1.8 * u)))
        d.line((6.4 * u, 11.6 * u, 3.2 * u, 14.8 * u), fill=slate, width=max(2, round(1.9 * u)))
        d.ellipse((2 * u, 13.5 * u, 4.5 * u, 16 * u), fill=amber)
    elif name == "gift":
        d.rounded_rectangle((2.5 * u, 6.5 * u, 15.5 * u, 15.5 * u), radius=1.5 * u, fill=teal)
        d.rounded_rectangle((2 * u, 4.8 * u, 16 * u, 7.6 * u), radius=1.1 * u, fill=teal_dark)
        d.rectangle((8 * u, 4.8 * u, 10 * u, 15.5 * u), fill=amber)
        d.ellipse((4.5 * u, 2.2 * u, 8.8 * u, 5.4 * u), outline=amber, width=max(2, round(1.3 * u)))
        d.ellipse((9.2 * u, 2.2 * u, 13.5 * u, 5.4 * u), outline=amber, width=max(2, round(1.3 * u)))
    elif name == "flag":
        d.line((3.8 * u, 2.5 * u, 3.8 * u, 15.8 * u), fill=slate, width=max(2, round(1.7 * u)))
        d.rounded_rectangle((4.5 * u, 2.8 * u, 15.5 * u, 10.6 * u), radius=1 * u, fill=white, outline=slate_light, width=max(1, round(0.8 * u)))
        cw, ch = 11 * u / 4, 7.8 * u / 3
        for r in range(3):
            for c in range(4):
                if (r + c) % 2 == 0:
                    d.rectangle((4.5 * u + c * cw, 2.8 * u + r * ch, 4.5 * u + (c + 1) * cw, 2.8 * u + (r + 1) * ch), fill=teal_dark)
    elif name == "wall":
        rows_b = [
            [(2 * u, 3 * u, 8.5 * u, 6.4 * u), (9.5 * u, 3 * u, 16 * u, 6.4 * u)],
            [(2 * u, 7.3 * u, 5.5 * u, 10.7 * u), (6.5 * u, 7.3 * u, 12.2 * u, 10.7 * u), (13.2 * u, 7.3 * u, 16 * u, 10.7 * u)],
            [(2 * u, 11.6 * u, 8.5 * u, 15 * u), (9.5 * u, 11.6 * u, 16 * u, 15 * u)],
        ]
        for row_idx, rects in enumerate(rows_b):
            col = brick if row_idx != 1 else amber
            for x0, y0, x1, y1 in rects:
                d.rounded_rectangle((x0, y0, x1, y1), radius=0.8 * u, fill=col)
    elif name == "stop":
        cx, cy, rad = S / 2, S / 2, 7.3 * u
        pts = [(cx + rad * math.cos(math.pi / 8 + i * math.pi / 4),
                cy + rad * math.sin(math.pi / 8 + i * math.pi / 4)) for i in range(8)]
        d.polygon(pts, fill=red)
        d.rounded_rectangle((5 * u, 7.8 * u, 13 * u, 10.2 * u), radius=0.9 * u, fill=white)
    elif name == "timer":
        d.rounded_rectangle((7.2 * u, 1.5 * u, 10.8 * u, 3.2 * u), radius=0.6 * u, fill=slate)
        d.ellipse((2.5 * u, 3.2 * u, 15.5 * u, 16.2 * u), fill=teal_dark)
        d.ellipse((4.3 * u, 5 * u, 13.7 * u, 14.4 * u), fill=white)
        d.line((9 * u, 9.7 * u, 9 * u, 6.3 * u), fill=slate, width=max(2, round(1.5 * u)))
        d.line((9 * u, 9.7 * u, 11.8 * u, 11.2 * u), fill=red, width=max(2, round(1.5 * u)))
    return img.resize((size, size), Image.LANCZOS)


_PIL_ICON_CACHE = {}


def _cached_symbol_pil(name, size=18):
    key = (name, size)
    img = _PIL_ICON_CACHE.get(key)
    if img is None:
        img = _draw_symbol_pil(name, size)
        _PIL_ICON_CACHE[key] = img
    return img


def _loot_icons(size=24):
    """Gold / Elixir / Dark icons generated cleanly with transparent edges."""
    return [ctk.CTkImage(_cached_symbol_pil(k, size), size=(size, size)) for k in ("gold", "elixir", "dark")]


def _symbol_icons(size=18):
    names = ("monitor", "target", "sword", "gift", "flag", "wall", "stop", "timer")
    return {name: ctk.CTkImage(_cached_symbol_pil(name, size), size=(size, size)) for name in names}


def clamp_window_position(x, y, win_w, win_h, screen_w, screen_h, bottom_margin=48):
    """Keep a floating window inside the visible screen work area."""
    max_x = max(8, int(screen_w) - int(win_w) - 8)
    max_y = max(8, int(screen_h) - int(win_h) - int(bottom_margin))
    return (max(8, min(int(x), max_x)), max(8, min(int(y), max_y)))


class StartDialog(ctk.CTkToplevel):
    def __init__(self, master, on_start, hidden=False, reusable=False):
        """Settings for the bot that owns this chathead."""
        super().__init__(master)
        if hidden:
            self.withdraw()
        self.on_start = on_start
        self._reusable = reusable
        self._panels = []                    # (switch variable, details frame): the details show only while it is on
        self.overrideredirect(True)          # no title bar: no minimize / maximize / close
        self.attributes("-topmost", True)
        self.configure(fg_color=KEY)
        self.attributes("-transparentcolor", KEY)

        card = ctk.CTkFrame(self, fg_color="white", corner_radius=16, border_width=1, border_color="#dde3ea")
        card.pack(padx=2, pady=2)

        # header (drag here to move the window)
        head = ctk.CTkFrame(card, fg_color="transparent")
        head.pack(fill="x", padx=18, pady=(12, 4))
        try:
            self._logo = ctk.CTkImage(Image.open(LOGO), size=(32, 32))
            ctk.CTkLabel(head, image=self._logo, text="").pack(side="left")
        except OSError:
            pass
        titles = ctk.CTkFrame(head, fg_color="transparent")
        titles.pack(side="left", padx=10)
        ctk.CTkLabel(titles, text="Start", text_color=TEXT, height=22,
                     font=ctk.CTkFont("Segoe UI", 17, "bold")).pack(anchor="w")
        for w in (head, titles, *titles.winfo_children()):
            w.bind("<ButtonPress-1>", self._drag_start)
            w.bind("<B1-Motion>", self._drag_move)
        preset_row = ctk.CTkFrame(head, fg_color="transparent")
        preset_row.pack(side="right")
        ctk.CTkLabel(preset_row, text="Preset", width=42, anchor="w", text_color=MUTED,
                     font=ctk.CTkFont("Segoe UI", 11, "bold")).pack(side="left", padx=(0, 6))
        self.preset_var = tk.StringVar(value=PRESET_TITLE)
        self.preset_menu = ctk.CTkOptionMenu(
            preset_row, values=[PRESET_NEW], variable=self.preset_var, command=self._preset_chosen, width=170, height=28,
            corner_radius=8, fg_color="#f3f5f8", button_color="#e5e9ef", button_hover_color="#d7dde5",
            text_color=TEXT, dropdown_fg_color="white", dropdown_text_color=TEXT, dropdown_hover_color="#eef2f5",
            font=ctk.CTkFont("Segoe UI", 12, "bold"), dropdown_font=ctk.CTkFont("Segoe UI", 12))
        self.preset_menu.pack(side="left")

        self._icons = _loot_icons(24)
        self._mini_icons = _loot_icons(20)
        self._sym = _symbol_icons(18)
        self.entries = {}
        PANEL = "#f4f6f9"

        body_wrap = tk.Canvas(card, bg="white", highlightthickness=0, bd=0)
        body_wrap.pack(fill="both", expand=True, padx=18, pady=(6, 0))
        body = ctk.CTkFrame(body_wrap, fg_color="transparent")
        body_win = body_wrap.create_window((0, 0), window=body, anchor="nw")
        body.grid_columnconfigure(0, weight=1, minsize=352)
        body.grid_columnconfigure(2, weight=1, minsize=395)
        left_col = ctk.CTkFrame(body, fg_color="transparent")
        left_col.grid(row=0, column=0, sticky="new", padx=(0, 12))
        right_col = ctk.CTkFrame(body, fg_color="transparent")
        right_col.grid(row=0, column=2, sticky="new", padx=(12, 0))
        self._head = head
        self._body_wrap = body_wrap
        self._body_win = body_win
        self._body = body

        def _sync_body_canvas(_ev=None):
            bw = max(1, body.winfo_reqwidth())
            bh = max(1, body.winfo_reqheight())
            max_bh = max(240, self.winfo_screenheight() - 185)
            body_wrap.configure(width=bw, height=min(bh, max_bh), scrollregion=(0, 0, bw, bh))

        body.bind("<Configure>", _sync_body_canvas)
        body_wrap.bind("<MouseWheel>", lambda e: (
            body_wrap.yview_scroll(int(-1 * (e.delta / 120)), "units")
            if body.winfo_reqheight() > body_wrap.winfo_height() else None
        ))

        def sym_label(parent, sym_key, pady=0):
            lbl = ctk.CTkLabel(parent, image=self._sym[sym_key], text="", width=20, height=20)
            lbl.pack(side="left", padx=(0, 8), pady=pady)
            return lbl

        # Input mode belongs to this chathead.  Keeping it in the Play window lets every
        # bot (including extra LDPlayer chatheads) choose ADB or Screen + Mouse at start.
        input_row = ctk.CTkFrame(left_col, fg_color=PANEL, corner_radius=12)
        input_row.pack(fill="x", pady=(0, 8))
        input_left = ctk.CTkFrame(input_row, fg_color="transparent")
        input_left.pack(side="left", fill="x", expand=True, padx=(12, 6), pady=7)
        input_top = ctk.CTkFrame(input_left, fg_color="transparent")
        input_top.pack(fill="x")
        sym_label(input_top, "monitor")
        ctk.CTkLabel(input_top, text="Background mode", text_color=TEXT, anchor="w", height=18,
                     font=ctk.CTkFont("Segoe UI", 12, "bold")).pack(side="left")
        self.input_hint = ctk.CTkLabel(input_left, text="", text_color=MUTED, anchor="w", height=13,
                                       font=ctk.CTkFont("Segoe UI", 10))
        self.input_hint.pack(fill="x", padx=(28, 0), pady=(1, 0))
        self.adb_mode = tk.BooleanVar(value=bool(config.get("adb_mode")))
        self.adb_switch = ctk.CTkSwitch(input_row, text="", variable=self.adb_mode, width=44, height=20,
                                        progress_color=ACCENT, command=self._input_mode_changed)
        self.adb_switch.pack(side="right", padx=12)
        self._input_mode_changed()

        def entry_box(parent, value, width=90, size=13, height=28):
            e = ctk.CTkEntry(parent, width=width, height=height, justify="right", corner_radius=8, fg_color="white",
                             border_width=1, border_color="#dde3ea", text_color=TEXT,
                             font=ctk.CTkFont("Segoe UI", size, "bold"))
            e.insert(0, value)
            e.bind("<FocusIn>", lambda ev, w=e: (
                w.configure(border_color=ACCENT),
                w.after(10, lambda: w.select_range(0, "end") if str(w.cget("state")) != "disabled" else None),
            ))
            e.bind("<FocusOut>", lambda ev, w=e: w.configure(border_color="#dde3ea"), add="+")
            return e

        def money_row(parent, items, store, width=88, max_boxes=None):
            """Clean single-row icon + entry groups (icon stays centered with the entry box)."""
            row = ctk.CTkFrame(parent, fg_color="transparent")
            row.pack(fill="x")
            for pos, (idx, key, cfg) in enumerate(items):
                cell = ctk.CTkFrame(row, fg_color="transparent")
                cell.pack(side="left", expand=True, fill="x", padx=(0 if pos == 0 else 6, 0))
                top = ctk.CTkFrame(cell, fg_color="transparent")
                top.pack(fill="x")
                if self._mini_icons[idx]:
                    ctk.CTkLabel(top, image=self._mini_icons[idx], text="", width=20, height=20).pack(side="left")
                e = entry_box(top, _money_text(config.get(cfg)), width, 12, height=27)
                e.pack(side="left", padx=(5, 0), fill="x", expand=True)
                e.bind("<FocusOut>", lambda ev, w=e: self._reformat(w), add="+")
                foot = ctk.CTkFrame(cell, fg_color="transparent")
                foot.pack(fill="x", padx=(25 if self._mini_icons[idx] else 0, 0), pady=(2, 0))
                self._add_hint(e, size=10, below=foot, side="left")
                store[key] = (cfg, e)
                e._kept = int(config.get(cfg) or 0)              # the number typed here (kept while 'Max' shows '-')
                if max_boxes is not None:
                    var = tk.BooleanVar(value=bool(config.get(f"auto_stop_full_{key}")))
                    box = ctk.CTkCheckBox(foot, text="Max", variable=var, fg_color=ACCENT, hover_color=ACCENT_HOVER,
                                          text_color=TEXT, font=ctk.CTkFont("Segoe UI", 10, "bold"), checkbox_width=14,
                                          checkbox_height=14, width=44, height=16,
                                          command=lambda k=key: self._max_toggled(k))
                    box.pack(side="right")
                    max_boxes[key] = (var, box)
            return row

        def segmented(parent, value, command):
            return ctk.CTkSegmentedButton(
                parent, values=list(MODES.values()), width=78, height=22, selected_color=ACCENT,
                selected_hover_color=ACCENT_HOVER, unselected_color="#e5e9ef", unselected_hover_color="#d9dfe7",
                fg_color="#e5e9ef", text_color=TEXT, font=ctk.CTkFont("Segoe UI", 11, "bold"),
                command=command, variable=tk.StringVar(value=MODES[value]))

        def option(sym_key, label, var, command, parent=right_col, pady=(0, 8)):
            """Calm borderless section card with switch + generated symbol icon."""
            holder = ctk.CTkFrame(parent, fg_color=PANEL, corner_radius=12)
            holder.pack(fill="x", pady=pady)
            line = ctk.CTkFrame(holder, fg_color="transparent")
            line.pack(fill="x", padx=12, pady=7)
            extra = ctk.CTkFrame(holder, fg_color="transparent")
            extra.pack(fill="x")
            self._panels.append((var, extra))

            def toggled():
                command()
                self._sync_panels()                  # off: the details fold away and the window gets smaller

            sw = ctk.CTkSwitch(line, text="", variable=var, width=42, height=20,
                               progress_color=ACCENT, command=toggled)
            sw.pack(side="left")
            icon_lbl = sym_label(line, sym_key)
            txt_lbl = ctk.CTkLabel(line, text=label, text_color=TEXT, height=20,
                                   font=ctk.CTkFont("Segoe UI", 12, "bold"))
            txt_lbl.pack(side="left")
            for clickable in (icon_lbl, txt_lbl):
                clickable.bind("<Button-1>", lambda _e, s=sw: s.toggle())
            return line, extra, toggled

        # ---- left: target loot + attack + bonus event troops ------------------------------
        loot_card = ctk.CTkFrame(left_col, fg_color=PANEL, corner_radius=12)
        self._loot_card = loot_card
        loot_card.pack(fill="x", pady=(0, 8))
        loot_top = ctk.CTkFrame(loot_card, fg_color="transparent")
        loot_top.pack(fill="x", padx=12, pady=(8, 6))
        sym_label(loot_top, "target")
        ctk.CTkLabel(loot_top, text="Target loot", text_color=TEXT, height=18,
                     font=ctk.CTkFont("Segoe UI", 12, "bold")).pack(side="left")
        self.mode = tk.StringVar(value=config.get("loot_mode") or "any")
        self.mode_seg = segmented(loot_top, self.mode.get(), self._mode_changed)
        self.mode_seg.pack(side="right")

        for i, (key, label, color) in enumerate(ROWS):
            r = ctk.CTkFrame(loot_card, fg_color="transparent")
            r.pack(fill="x", padx=12, pady=3)
            if self._icons[i]:
                ctk.CTkLabel(r, image=self._icons[i], text="", width=24, height=24).pack(side="left")
            else:
                ctk.CTkLabel(r, text="●", text_color=color, height=24, font=ctk.CTkFont("Segoe UI", 16)).pack(
                    side="left", padx=(2, 0))
            ctk.CTkLabel(r, text=label, text_color=TEXT, height=22,
                         font=ctk.CTkFont("Segoe UI", 12, "bold")).pack(side="left", padx=(8, 0))
            e = entry_box(r, _money_text(config.get(key)), 148, 13, height=29)
            e.pack(side="right")
            e.bind("<FocusOut>", lambda ev, w=e: self._reformat(w), add="+")
            self._add_hint(e)
            self.entries[key] = e
        self.target_loot_anchor = self.entries["min_gold"]
        self.hint = ctk.CTkLabel(loot_card, text=MODE_HINT.get(self.mode.get(), ""), text_color=MUTED, height=13,
                                 anchor="w", font=ctk.CTkFont("Segoe UI", 10))
        self.hint.pack(fill="x", padx=12, pady=(2, 7))

        atk_card = ctk.CTkFrame(left_col, fg_color=PANEL, corner_radius=12)
        self._atk_card = atk_card
        atk_card.pack(fill="x")
        all_attacks = attacks.list_all()
        self._recorded_attacks = {
            f"{a['name']}  ({a['count']})": a["folder"]
            for a in all_attacks if not smart_attack.is_smart_attack(a["folder"])
        }
        rec_names = list(self._recorded_attacks) or ["(no recordings)"]
        saved_rec = next((n for n, f in self._recorded_attacks.items() if f == config.get("active_attack")), rec_names[0])

        smart_row = ctk.CTkFrame(atk_card, fg_color="transparent")
        smart_row.pack(fill="x", padx=12, pady=(8, 6))
        smart_left = ctk.CTkFrame(smart_row, fg_color="transparent")
        smart_left.pack(side="left", fill="x", expand=True, padx=(0, 6))
        smart_top = ctk.CTkFrame(smart_left, fg_color="transparent")
        smart_top.pack(fill="x")
        sym_label(smart_top, "sword")
        ctk.CTkLabel(smart_top, text="Smart Auto Deploy", text_color=TEXT, anchor="w", height=18,
                     font=ctk.CTkFont("Segoe UI", 12, "bold")).pack(side="left")
        self.smart_hint = ctk.CTkLabel(
            smart_left,
            text=("On · 4-sides surround · turn off to use a recording" if self._recorded_attacks
                  else "On · 4-sides surround · no saved recordings yet"),
            text_color=MUTED, anchor="w", height=13, font=ctk.CTkFont("Segoe UI", 10))
        self.smart_hint.pack(fill="x", padx=(28, 0), pady=(1, 0))
        self.smart_on = tk.BooleanVar(value=True)
        self.smart_switch = ctk.CTkSwitch(
            smart_row, text="", variable=self.smart_on, width=44, height=20,
            progress_color=ACCENT, command=lambda: self._smart_changed(),
            state="normal" if self._recorded_attacks else "disabled")
        self.smart_switch.pack(side="right")

        self.rec_extra = ctk.CTkFrame(atk_card, fg_color="transparent")
        rec_inner = ctk.CTkFrame(self.rec_extra, fg_color="transparent")
        rec_inner.pack(fill="x", padx=12, pady=(0, 8))
        ctk.CTkLabel(rec_inner, text="Recorded attack", text_color=TEXT, height=18,
                     font=ctk.CTkFont("Segoe UI", 11, "bold")).pack(side="left", padx=(28, 8))
        self.attack_var = tk.StringVar(value=saved_rec)
        self._attack_menu = ctk.CTkOptionMenu(
            rec_inner, values=rec_names, variable=self.attack_var, width=204, height=28,
            corner_radius=8, fg_color="white", button_color="#e5e9ef",
            button_hover_color="#d7dde5", text_color=TEXT, dropdown_fg_color="white",
            dropdown_text_color=TEXT, dropdown_hover_color="#eef2f5",
            font=ctk.CTkFont("Segoe UI", 11, "bold"), dropdown_font=ctk.CTkFont("Segoe UI", 11),
            state="normal" if self._recorded_attacks else "disabled",
        )
        self._attack_menu.pack(side="right")

        # Auto Donate (after each attack OR watch chat only without attacking)
        donate_card = ctk.CTkFrame(left_col, fg_color=PANEL, corner_radius=12)
        self._donate_card = donate_card
        donate_card.pack(fill="x", pady=(8, 0))
        donate_row = ctk.CTkFrame(donate_card, fg_color="transparent")
        donate_row.pack(fill="x", padx=12, pady=(8, 4))
        donate_left = ctk.CTkFrame(donate_row, fg_color="transparent")
        donate_left.pack(side="left", fill="x", expand=True, padx=(0, 6))
        donate_top = ctk.CTkFrame(donate_left, fg_color="transparent")
        donate_top.pack(fill="x")
        ctk.CTkLabel(donate_top, text="Auto Donate", text_color=TEXT, anchor="w", height=18,
                     font=ctk.CTkFont("Segoe UI", 12, "bold")).pack(side="left")
        self.donate_hint = ctk.CTkLabel(
            donate_left, text="", text_color=MUTED, anchor="w", height=13,
            font=ctk.CTkFont("Segoe UI", 10))
        self.donate_hint.pack(fill="x", pady=(1, 0))
        self.donate_on = tk.BooleanVar(value=bool(config.get("auto_donate")))
        ctk.CTkSwitch(
            donate_row, text="", variable=self.donate_on, width=44, height=20,
            progress_color=ACCENT, command=lambda: self._donate_changed(),
        ).pack(side="right")
        donate_mode_row = ctk.CTkFrame(donate_card, fg_color="transparent")
        donate_mode_row.pack(fill="x", padx=12, pady=(0, 8))
        ctk.CTkLabel(donate_mode_row, text="Mode", text_color=MUTED, height=18,
                     font=ctk.CTkFont("Segoe UI", 11)).pack(side="left")
        self._donate_labels = {
            "after_attack": "After attack",
            "when_full": "When full",
            "watch_only": "Watch only",
        }
        self._donate_keys = {v: k for k, v in self._donate_labels.items()}
        self.donate_mode = str(config.get("auto_donate_mode") or "after_attack")
        if self.donate_mode not in self._donate_labels:
            self.donate_mode = "after_attack"
        self.donate_seg = ctk.CTkSegmentedButton(
            donate_mode_row, values=["After attack", "When full", "Watch only"],
            selected_color=ACCENT, selected_hover_color=ACCENT_HOVER,
            font=ctk.CTkFont("Segoe UI", 10, "bold"), height=26,
            command=self._donate_mode_changed,
        )
        self.donate_seg.set(self._donate_labels[self.donate_mode])
        self.donate_seg.pack(side="right")
        self._donate_changed()

        # ---- right: battle rules, walls & auto-stop ---------------------------------------
        self.auto_end = tk.BooleanVar(value=bool(config.get("auto_end_enabled")))
        line, extra, toggled_end = option("flag", "End battle at", self.auto_end, lambda: self._auto_end_changed(), parent=right_col)
        self._end_card = line.master
        ctk.CTkLabel(line, text="%", text_color=TEXT, height=18, font=ctk.CTkFont("Segoe UI", 12, "bold")).pack(
            side="right", padx=(4, 0))
        self.end_pct = entry_box(line, str(config.get("auto_end_percent") or 50), 54, 13, height=26)
        self.end_pct.pack(side="right")
        self.ne_label = ctk.CTkLabel(extra, text="Keep fighting if base still has", text_color=MUTED, anchor="w", height=14,
                                     font=ctk.CTkFont("Segoe UI", 10))
        self.ne_label.pack(fill="x", padx=12, pady=(0, 4))
        inner = ctk.CTkFrame(extra, fg_color="transparent")
        inner.pack(fill="x", padx=12, pady=(0, 7))
        self.no_end_entries = {}
        money_row(inner, [(0, "gold", "no_end_gold"), (1, "elixir", "no_end_elixir"), (2, "dark", "no_end_dark")],
                  self.no_end_entries, 86)
        self._auto_end_changed()

        self.wall_on = tk.BooleanVar(value=bool(config.get("wall_upgrade_enabled")))
        line, extra, toggled = option("wall", "Upgrade walls", self.wall_on, lambda: self._wall_changed())
        self._wall_card = line.master
        self.wall_mode = config.get("wall_mode") or "any"
        self.wall_seg = segmented(line, self.wall_mode, self._wall_mode_changed)
        self.wall_seg.pack(side="right")
        ctk.CTkLabel(extra, text="When my loot is at least", text_color=MUTED, anchor="w", height=14,
                     font=ctk.CTkFont("Segoe UI", 10)).pack(fill="x", padx=12, pady=(0, 4))
        inner = ctk.CTkFrame(extra, fg_color="transparent")
        inner.pack(fill="x", padx=12, pady=(0, 2))
        self.wall_entries = {}
        money_row(inner, [(0, "gold", "wall_min_gold"), (1, "elixir", "wall_min_elixir")], self.wall_entries, 130)
        self.wall_hint = ctk.CTkLabel(extra, text="", text_color=MUTED, height=12, anchor="w",
                                      font=ctk.CTkFont("Segoe UI", 10))
        self.wall_hint.pack(fill="x", padx=12, pady=(0, 6))
        self._wall_changed()

        stop_card = ctk.CTkFrame(right_col, fg_color=PANEL, corner_radius=12)
        self._stop_card = stop_card
        stop_card.pack(fill="x")
        stop_head = ctk.CTkFrame(stop_card, fg_color="transparent")
        stop_head.pack(fill="x", padx=12, pady=(5, 0))
        sym_label(stop_head, "stop")
        ctk.CTkLabel(stop_head, text="Auto-stop", text_color=TEXT, height=18,
                     font=ctk.CTkFont("Segoe UI", 12, "bold")).pack(side="left")
        self._kept_no_walls = bool(config.get("auto_stop_no_walls"))
        self._had_wall_on = bool(self.wall_on.get())
        self.stop_no_walls = tk.BooleanVar(value=self._kept_no_walls if self._had_wall_on else False)
        self.sd_no_walls_box = ctk.CTkCheckBox(stop_head, text="When no walls left", variable=self.stop_no_walls,
                                               fg_color=ACCENT, hover_color=ACCENT_HOVER, text_color=TEXT,
                                               text_color_disabled=MUTED, font=ctk.CTkFont("Segoe UI", 11),
                                               checkbox_width=15, checkbox_height=15, height=18,
                                               command=self._no_walls_changed)
        self.sd_no_walls_box.pack(side="right")

        # Sub-section 1: At my loot
        self.auto_stop = tk.BooleanVar(value=bool(config.get("auto_stop_enabled")))
        loot_row = ctk.CTkFrame(stop_card, fg_color="transparent")
        self._stop_loot_row = loot_row
        loot_row.pack(fill="x", padx=12, pady=(3, 2))
        loot_extra = ctk.CTkFrame(stop_card, fg_color="transparent")
        self._stop_loot_extra = loot_extra
        loot_extra.pack(fill="x")
        self._panels.append((self.auto_stop, loot_extra))

        def _toggle_loot_stop():
            self._auto_stop_changed()
            self._sync_panels()

        ctk.CTkSwitch(loot_row, text="", variable=self.auto_stop, width=42, height=20,
                      progress_color=ACCENT, command=_toggle_loot_stop).pack(side="left")
        ctk.CTkLabel(loot_row, text="At my loot", text_color=TEXT, height=20,
                     font=ctk.CTkFont("Segoe UI", 12, "bold")).pack(side="left", padx=(6, 0))
        self.stop_mode = config.get("auto_stop_mode") or "any"
        self.stop_seg = segmented(loot_row, self.stop_mode, self._stop_mode_changed)
        self.stop_seg.pack(side="right")
        inner = ctk.CTkFrame(loot_extra, fg_color="transparent")
        inner.pack(fill="x", padx=12, pady=(1, 4))
        self.stop_entries = {}
        self.max_boxes = {}
        money_row(inner, [(0, "gold", "auto_stop_gold"), (1, "elixir", "auto_stop_elixir"),
                          (2, "dark", "auto_stop_dark")], self.stop_entries, 86, self.max_boxes)
        self._refresh_max()

        self._stop_loot_sep = ctk.CTkFrame(stop_card, height=1, fg_color="#e6ebf1")
        self._stop_loot_sep.pack(fill="x", padx=12)

        # Sub-section 2: At timer (with optional wait-until-loot-full guard)
        self.sd_on = tk.BooleanVar(value=bool(config.get("auto_shutdown_enabled")))
        timer_row = ctk.CTkFrame(stop_card, fg_color="transparent")
        self._stop_timer_row = timer_row
        timer_row.pack(fill="x", padx=12, pady=(4, 2))
        timer_extra = ctk.CTkFrame(stop_card, fg_color="transparent")
        timer_extra.pack(fill="x")
        self._panels.append((self.sd_on, timer_extra))

        def _toggle_timer_stop():
            self._sd_changed()
            self._sync_panels()

        ctk.CTkSwitch(timer_row, text="", variable=self.sd_on, width=42, height=20,
                      progress_color=ACCENT, command=_toggle_timer_stop).pack(side="left")
        ctk.CTkLabel(timer_row, text="At timer", text_color=TEXT, height=20,
                     font=ctk.CTkFont("Segoe UI", 12, "bold")).pack(side="left", padx=(6, 0))
        self.sd_unit = ctk.CTkLabel(timer_row, text="hours", text_color=TEXT, width=40, height=18, anchor="w",
                                    font=ctk.CTkFont("Segoe UI", 12, "bold"))
        self.sd_unit.pack(side="right", padx=(4, 0))
        self.sd_hours = entry_box(timer_row, config.get("auto_shutdown_text") or f"{float(config.get('auto_shutdown_hours') or 5):g}",
                                  88, 13, height=26)
        self.sd_hours.pack(side="right")
        self._stop_target = None        # a stop time set by hand (box / buttons); None = follow the hours box
        self._hours_shown = ""
        trow = ctk.CTkFrame(timer_extra, fg_color="transparent")
        trow.pack(fill="x", padx=12, pady=(1, 0))
        small = dict(width=42, height=24, corner_radius=7, fg_color="#e5e9ef", hover_color="#d7dde5", text_color=TEXT,
                     font=ctk.CTkFont("Segoe UI", 10, "bold"))
        ctk.CTkLabel(trow, text="At", text_color=MUTED, height=16,
                     font=ctk.CTkFont("Segoe UI", 10, "bold")).pack(side="left", padx=(0, 6))
        for label, mins in (("-1h", -60), ("-10m", -10)):
            ctk.CTkButton(trow, text=label, command=lambda m=mins: self._nudge(m), **small).pack(side="left", padx=2)
        self.sd_time = entry_box(trow, "", 88, 12, height=24)
        self.sd_time.configure(justify="center")
        self.sd_time.pack(side="left", padx=4)
        for label, mins in (("+10m", 10), ("+1h", 60)):
            ctk.CTkButton(trow, text=label, command=lambda m=mins: self._nudge(m), **small).pack(side="left", padx=2)
        self.sd_hint = ctk.CTkLabel(timer_extra, text="", text_color=ACCENT, anchor="w", height=14,
                                    font=ctk.CTkFont("Segoe UI", 10, "bold"))
        self.sd_hint.pack(fill="x", padx=12, pady=(2, 1))
        self.sd_hours.bind("<KeyRelease>", self._hours_typed)
        self.sd_time.bind("<KeyRelease>", self._time_typed)
        self.sd_time.bind("<FocusOut>", lambda e: self._sd_hint())
        self.sd_full_loot = tk.BooleanVar(value=bool(config.get("auto_shutdown_full_loot")))
        self.sd_full_box = ctk.CTkCheckBox(timer_extra, text="Wait until loot is full after timer",
                                           variable=self.sd_full_loot, fg_color=ACCENT, hover_color=ACCENT_HOVER,
                                           text_color=TEXT, font=ctk.CTkFont("Segoe UI", 11),
                                           checkbox_width=15, checkbox_height=15, height=18)
        self.sd_full_box.pack(anchor="w", padx=12, pady=(1, 4))

        # Shared PC shutdown options on one compact row (available when At my loot, At timer, or both are on)
        ctk.CTkFrame(stop_card, height=1, fg_color="#e6ebf1").pack(fill="x", padx=12)
        pc_row = ctk.CTkFrame(stop_card, fg_color="transparent")
        pc_row.pack(fill="x", padx=12, pady=(5, 7))
        ctk.CTkLabel(pc_row, text="Turn off PC:", text_color=MUTED,
                     font=ctk.CTkFont("Segoe UI", 11, "bold")).pack(side="left", padx=(0, 8))
        self._kept_pc = bool(config.get("pc_off_on_stop") or config.get("auto_shutdown_pc"))
        self._kept_err = bool(config.get("pc_off_on_error"))
        self._had_any_stop = self._any_stop_enabled()
        self.sd_pc = tk.BooleanVar(value=self._kept_pc if self._had_any_stop else False)
        self.sd_pc_box = ctk.CTkCheckBox(pc_row, text="When done", variable=self.sd_pc,
                                         fg_color=ACCENT, hover_color=ACCENT_HOVER, text_color=TEXT,
                                         font=ctk.CTkFont("Segoe UI", 11), checkbox_width=15, checkbox_height=15,
                                         height=18, width=104, command=self._pc_option_changed)
        self.sd_pc_box.pack(side="left", padx=(0, 10))
        self.sd_err = tk.BooleanVar(value=self._kept_err if self._had_any_stop else False)
        self.sd_err_box = ctk.CTkCheckBox(pc_row, text="On error", variable=self.sd_err,
                                          fg_color=ACCENT, hover_color=ACCENT_HOVER, text_color=TEXT,
                                          font=ctk.CTkFont("Segoe UI", 11), checkbox_width=15, checkbox_height=15,
                                          height=18, width=90, command=self._pc_option_changed)
        self.sd_err_box.pack(side="left")
        self._auto_stop_changed()
        self._sd_changed()
        self._sync_no_walls_box()

        # actions
        btns = ctk.CTkFrame(card, fg_color="transparent")
        btns.pack(fill="x", padx=18, pady=(12, 14))
        self._btns = btns
        ctk.CTkButton(btns, text="Cancel", width=110, height=36, corner_radius=10, fg_color="transparent",
                      border_width=1, border_color="#dde3ea", text_color=TEXT, hover_color="#eef2f5",
                      font=ctk.CTkFont("Segoe UI", 13), command=self.dismiss).pack(side="left", padx=(0, 8))
        self.start_button = ctk.CTkButton(btns, text="▶  Start", height=36, corner_radius=10, fg_color=ACCENT,
                                          hover_color=ACCENT_HOVER, font=ctk.CTkFont("Segoe UI", 14, "bold"),
                                          command=self._start)
        self.start_button.pack(side="left", fill="x", expand=True)

        self._sync_panels()
        self._sync_watch_only_ui()
        self._refresh_presets()
        last = config.get("start_preset")
        if last and last in presets.load():          # this bot opens with the preset it used last
            self._apply(presets.load()[last])
            self.preset_var.set(last)
        # Always start with Smart Auto Deploy enabled whenever Play is opened.
        self.smart_on.set(True)
        self._smart_changed()
        self.bind("<Return>", lambda e: self._start())
        self.bind("<Escape>", lambda e: self.dismiss())
        if not hidden:
            self.after(10, self._center)

    def dismiss(self):
        """Hide reusable StartDialog instantly so subsequent Play clicks take ~5 ms."""
        job = getattr(self, "_sd_job", None)
        if job:
            try:
                self.after_cancel(job)
            except tk.TclError:
                pass
            self._sd_job = None
        if getattr(self, "_reusable", False):
            self.withdraw()
        else:
            self.destroy()

    def reopen(self):
        """Refresh dynamic state and show a pre-warmed StartDialog immediately."""
        self.adb_mode.set(bool(config.get("adb_mode")))
        self._input_mode_changed()
        all_attacks = attacks.list_all()
        self._recorded_attacks = {
            f"{a['name']}  ({a['count']})": a["folder"]
            for a in all_attacks if not smart_attack.is_smart_attack(a["folder"])
        }
        rec_names = list(self._recorded_attacks) or ["(no recordings)"]
        saved_rec = next((n for n, f in self._recorded_attacks.items() if f == config.get("active_attack")), rec_names[0])
        self._attack_menu.configure(values=rec_names, state="normal" if self._recorded_attacks else "disabled")
        self.attack_var.set(saved_rec)
        self.smart_switch.configure(state="normal" if self._recorded_attacks else "disabled")
        self.smart_hint.configure(
            text=("On · 4-sides surround · turn off to use a recording" if self._recorded_attacks
                  else "On · 4-sides surround · no saved recordings yet")
        )
        self._refresh_presets()
        last = config.get("start_preset")
        if last and last in presets.load():
            self._apply(presets.load()[last])
            self.preset_var.set(last)
        self.smart_on.set(True)
        self._smart_changed()
        self._sync_panels()
        self._sync_watch_only_ui()
        self.deiconify()
        self.lift()
        self.after(1, self._center)

    # ---------- window ----------
    def _fit_to_screen(self, recenter=False):
        self.update_idletasks()
        if hasattr(self, "_body_wrap") and hasattr(self, "_body"):
            bw = max(1, self._body.winfo_reqwidth())
            bh = max(1, self._body.winfo_reqheight())
            max_bh = max(240, self.winfo_screenheight() - 185)
            self._body_wrap.configure(width=bw, height=min(bh, max_bh), scrollregion=(0, 0, bw, bh))
            self.update_idletasks()
        screen_w, screen_h = self.winfo_screenwidth(), self.winfo_screenheight()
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
    def _add_hint(self, entry, size=11, below=None, side=None):
        """Short form of the typed number (e.g. 1M), updated while typing: inside the box on the
        left, or under it when `below` (the box's parent) is given."""
        if below is None:
            hint = ctk.CTkLabel(entry, text="", fg_color="white", text_color=ACCENT, height=16,
                                font=ctk.CTkFont("Segoe UI", size, "bold"))
            hint.place(x=7, rely=0.5, anchor="w")
        else:
            hint = ctk.CTkLabel(below, text="", fg_color="transparent", text_color=ACCENT, height=14,
                                font=ctk.CTkFont("Segoe UI", size, "bold"))
            if side:
                hint.pack(side=side, padx=(2, 0))
            else:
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
        rows = launcher.cached_instances()
        current = next((row for row in rows if row["serial"] == config.get("device")), None)
        sole = launcher.sole_running_instance(rows)
        target = current.get("name") if current else config.get("device")
        selected = (f"{target} (auto)" if sole and sole["serial"] == config.get("device")
                    else target or "")
        if self.adb_mode.get():
            text = f"On · {selected} runs in background" if selected else "On · LDPlayer can stay minimized"
        else:
            text = f"Off · uses visible {selected} screen & mouse" if selected else "Off · uses visible screen & mouse"
        self.input_hint.configure(text=text)

    def _donate_mode_changed(self, value):
        self.donate_mode = self._donate_keys.get(value, "after_attack")
        self._donate_changed()

    def _donate_changed(self):
        on = bool(self.donate_on.get())
        self.donate_seg.configure(state="normal" if on else "disabled")
        if not on:
            self.donate_hint.configure(text="Off · Elixir / Dark Elixir only (never 1-Gem)")
        elif self.donate_mode == "watch_only":
            self.donate_hint.configure(text="Watch Clan Chat only & donate (no attacks)")
        elif self.donate_mode == "when_full":
            self.donate_hint.configure(text="Farm until loot is full, then watch chat & donate")
        else:
            self.donate_hint.configure(text="Donates open clan requests after each attack")
        self._sync_watch_only_ui()

    def _sync_watch_only_ui(self):
        if not hasattr(self, "_stop_timer_row"):
            return
        watch_only = bool(self.donate_on.get()) and self.donate_mode == "watch_only"
        if watch_only:
            for w in (self._loot_card, self._atk_card, self._end_card, self._wall_card,
                      self.sd_no_walls_box, self._stop_loot_row, self._stop_loot_extra, self._stop_loot_sep):
                w.pack_forget()
            self._donate_card.pack(fill="x", pady=(0, 0))
        else:
            if not self._loot_card.winfo_manager():
                self._loot_card.pack(fill="x", pady=(0, 8), before=self._donate_card)
            if not self._atk_card.winfo_manager():
                self._atk_card.pack(fill="x", before=self._donate_card)
            self._donate_card.pack(fill="x", pady=(8, 0))
            if not self._end_card.winfo_manager():
                self._end_card.pack(fill="x", pady=(0, 8), before=self._stop_card)
            if not self._wall_card.winfo_manager():
                self._wall_card.pack(fill="x", pady=(0, 8), before=self._stop_card)
            if not self.sd_no_walls_box.winfo_manager():
                self.sd_no_walls_box.pack(side="right")
            if not self._stop_loot_row.winfo_manager():
                self._stop_loot_row.pack(fill="x", padx=12, pady=(3, 2), before=self._stop_timer_row)
            if not self._stop_loot_extra.winfo_manager():
                self._stop_loot_extra.pack(fill="x", before=self._stop_timer_row)
            if not self._stop_loot_sep.winfo_manager():
                self._stop_loot_sep.pack(fill="x", padx=12, before=self._stop_timer_row)
            self._sync_panels()

    def _auto_end_changed(self):
        on = bool(self.auto_end.get())
        bg = "white" if on else "#f1f5f9"
        self.end_pct.configure(state="normal" if on else "disabled", fg_color=bg, text_color=TEXT if on else MUTED)
        if hasattr(self, "no_end_entries"):
            self.ne_label.configure(text_color=TEXT if on else MUTED)
            for _, e in self.no_end_entries.values():
                e.configure(state="normal" if on else "disabled", fg_color=bg, text_color=TEXT if on else MUTED)
                e._hint_update()

    def _wall_mode_changed(self, label):
        self.wall_mode = next(k for k, v in MODES.items() if v == label)
        self._wall_changed()

    def _wall_changed(self):
        on = bool(self.wall_on.get())
        bg = "white" if on else "#f1f5f9"
        for _, e in self.wall_entries.values():
            e.configure(state="normal" if on else "disabled", fg_color=bg, text_color=TEXT if on else MUTED)
            e._hint_update()
        self.wall_seg.configure(state="normal" if on else "disabled")
        self.wall_hint.configure(text=WALL_HINT[self.wall_mode] if on else "")
        self._sync_no_walls_box()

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
                    w.configure(state="disabled", fg_color="#f1f5f9", text_color=MUTED)
            self._sd_job = self.after(20000, self._sd_hint)
        except tk.TclError:
            pass

    def _any_stop_enabled(self):
        no_walls = bool(self.wall_on.get() and hasattr(self, "stop_no_walls") and self.stop_no_walls.get())
        return bool(self.auto_stop.get() or self.sd_on.get() or no_walls)

    def _no_walls_changed(self):
        if self.wall_on.get():
            self._kept_no_walls = bool(self.stop_no_walls.get())
        self._sync_shutdown_boxes()

    def _sync_no_walls_box(self):
        if not hasattr(self, "sd_no_walls_box"):
            return
        wall_on = bool(self.wall_on.get())
        had = getattr(self, "_had_wall_on", wall_on)
        self._had_wall_on = wall_on
        if not wall_on:
            self.stop_no_walls.set(False)
        elif not had:
            self.stop_no_walls.set(bool(getattr(self, "_kept_no_walls", False)))
        self.sd_no_walls_box.configure(state="normal" if wall_on else "disabled")
        self._sync_shutdown_boxes()

    def _pc_option_changed(self):
        if self._any_stop_enabled():
            self._kept_pc = bool(self.sd_pc.get())
            self._kept_err = bool(self.sd_err.get())

    def _sync_shutdown_boxes(self):
        """Allow PC shutdown toggles whenever any Auto-stop condition is enabled; clear ticks when none are on."""
        any_stop = self._any_stop_enabled()
        had = getattr(self, "_had_any_stop", any_stop)
        self._had_any_stop = any_stop
        state = "normal" if any_stop else "disabled"
        if not any_stop:
            self.sd_pc.set(False)
            self.sd_err.set(False)
        elif not had:
            self.sd_pc.set(bool(getattr(self, "_kept_pc", False)))
            self.sd_err.set(bool(getattr(self, "_kept_err", False)))
        if hasattr(self, "sd_pc_box"):
            self.sd_pc_box.configure(state=state)
        if hasattr(self, "sd_err_box"):
            self.sd_err_box.configure(state=state)

    def _sd_changed(self):
        on = bool(self.sd_on.get())
        bg = "white" if on else "#f1f5f9"
        for w in (self.sd_hours, self.sd_time):
            w.configure(state="normal", fg_color=bg)
        self._sd_hint()
        for w in (self.sd_hours, self.sd_time):
            w.configure(state="normal" if on else "disabled", fg_color=bg, text_color=TEXT if on else MUTED)
        self.sd_full_box.configure(state="normal" if on else "disabled")
        self._sync_shutdown_boxes()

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
            e.configure(state="normal" if live else "disabled", fg_color="white" if live else "#f1f5f9",
                        text_color=TEXT if live else MUTED)
            e._hint_update()
        self.stop_seg.configure(state="normal" if on else "disabled")
        for _var, box in getattr(self, "max_boxes", {}).values():
            box.configure(state="normal" if on else "disabled")
        self._sync_shutdown_boxes()

    # ---------- presets ----------
    def _refresh_presets(self):
        """The menu: the saved presets, then the actions (save / delete only make sense with a preset chosen)."""
        names = list(presets.load())
        chosen = self.preset_var.get() in names
        actions = [PRESET_NEW] + ([PRESET_SAVE, PRESET_DELETE] if chosen else [])
        self.preset_menu.configure(values=names + actions)

    def _chosen_attack(self):
        if self.smart_on.get() or not self._recorded_attacks:
            return smart_attack.SMART_SURROUND
        return self._recorded_attacks.get(self.attack_var.get())

    def _smart_changed(self):
        on = bool(self.smart_on.get())
        if on:
            hint = ("On · 4-sides surround · turn off to use a recording" if self._recorded_attacks
                    else "On · 4-sides surround · no saved recordings yet")
        else:
            hint = "Off · using your recorded attack below"
        self.smart_hint.configure(text=hint)
        self._sync_panels()

    def _snapshot(self):
        """Everything the window shows now, as settings (the 'turn off the PC' tick is left out on purpose)."""
        v = {key: _parse(e.get()) for key, e in self.entries.items()}
        parsed = self._stop_info()
        hours = max(0.1, parsed[0]) if parsed else 5.0
        v.update(auto_shutdown_text=self._stop_text(), loot_mode=self.mode.get(), active_attack=self._chosen_attack(),
                 event_extra_troops_enabled=False,
                 auto_donate=bool(self.donate_on.get()), auto_donate_mode=self.donate_mode,
                 auto_end_enabled=bool(self.auto_end.get()),
                 auto_end_percent=min(100, max(1, _parse(self.end_pct.get()) or 50)),
                 wall_upgrade_enabled=bool(self.wall_on.get()), wall_mode=self.wall_mode,
                 auto_stop_no_walls=bool(self.stop_no_walls.get() if self.wall_on.get() else self._kept_no_walls),
                 auto_stop_enabled=bool(self.auto_stop.get()), auto_stop_mode=self.stop_mode,
                 auto_shutdown_enabled=bool(self.sd_on.get()), auto_shutdown_hours=hours,
                 auto_shutdown_full_loot=bool(self.sd_full_loot.get()))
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

    def _apply(self, v, apply_attack=False):
        """Fill the window with a preset (missing values stay as they are)."""
        for key, e in self.entries.items():
            if key in v:
                self._put_money(e, v[key])
        if v.get("loot_mode") in MODES:
            self.mode.set(v["loot_mode"])
            self.mode_seg.set(MODES[v["loot_mode"]])
        name = next((n for n, f in self._recorded_attacks.items() if f == v.get("active_attack")), None)
        if name:
            self.attack_var.set(name)
        if apply_attack and "active_attack" in v:
            use_smart = smart_attack.is_smart_attack(v.get("active_attack")) or not self._recorded_attacks
            self.smart_on.set(use_smart)
            self._smart_changed()
        if "auto_donate" in v:
            self.donate_on.set(bool(v["auto_donate"]))
        if v.get("auto_donate_mode") in self._donate_labels:
            self.donate_mode = v["auto_donate_mode"]
            self.donate_seg.set(self._donate_labels[self.donate_mode])
        self._donate_changed()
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
        if "auto_stop_no_walls" in v:
            self._kept_no_walls = bool(v["auto_stop_no_walls"])
            self.stop_no_walls.set(self._kept_no_walls if self.wall_on.get() else False)
            self._had_wall_on = bool(self.wall_on.get())
            self._sync_no_walls_box()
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
        if "auto_shutdown_full_loot" in v:
            self.sd_full_loot.set(bool(v["auto_shutdown_full_loot"]))
        if v.get("auto_shutdown_text"):
            self._stop_target = None
            self._put(self.sd_hours, v["auto_shutdown_text"])
        elif "auto_shutdown_hours" in v:
            self._put(self.sd_hours, f"{float(v['auto_shutdown_hours']):g}")
        self._sd_changed()
        self._sync_panels()

    def _sync_panels(self):
        """Show the details of every switch that is on, fold away the others (the window follows the size)."""
        if not self.smart_on.get() and self._recorded_attacks:
            self.rec_extra.pack(fill="x")
        else:
            self.rec_extra.pack_forget()
        for var, extra in self._panels:
            if var.get():
                extra.pack(fill="x")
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
            self._apply(presets.load().get(value, {}), apply_attack=True)
        config.update(start_preset=value)
        self.preset_var.set(value)
        self._refresh_presets()

    def _confirm(self, text):
        """Yes / No on top of everything (this window is always on top, a normal box would hide behind it)."""
        return ctypes.windll.user32.MessageBoxW(None, text, "Macrorivai", 0x4 | 0x20 | 0x40000 | 0x10000) == 6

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
        mins = {key: _parse(e.get()) for key, e in self.entries.items()}
        mode = self.mode.get()
        attack = self._chosen_attack()
        pct = min(100, max(1, _parse(self.end_pct.get()) or 50))
        enabled = bool(self.auto_end.get())
        stop_vals = {key: _parse(e.get()) for key, (cfg, e) in self.stop_entries.items()}
        max_flags = {k: bool(v.get()) for k, (v, _b) in self.max_boxes.items()}
        stop_on = bool(self.auto_stop.get()) and (any(stop_vals.values()) or any(max_flags.values()))
        parsed = self._stop_info()
        hours = max(0.1, parsed[0]) if parsed else 5.0
        config.update(auto_shutdown_text=self._stop_text())
        config.update(**{f"auto_stop_full_{k}": v for k, v in max_flags.items()})
        no_walls_stop = bool(self.wall_on.get() and self.stop_no_walls.get())
        any_stop = bool(self.auto_stop.get()) or bool(self.sd_on.get()) or no_walls_stop
        wait_full_loot = bool(self.sd_full_loot.get())
        config.update(auto_shutdown_enabled=bool(self.sd_on.get()), auto_shutdown_hours=hours,
                      auto_shutdown_full_loot=wait_full_loot,
                      auto_stop_no_walls=no_walls_stop,
                      auto_shutdown_pc=bool(self.sd_pc.get()),
                      pc_off_on_stop=bool(self.sd_pc.get()) and any_stop,
                      pc_off_on_error=bool(self.sd_err.get()) and any_stop)
        shutdown = (hours, bool(self.sd_pc.get()), wait_full_loot) if self.sd_on.get() else None
        no_end = {k: _parse(e.get()) for k, (cfg, e) in self.no_end_entries.items()}
        config.update(**{cfg: no_end[k] for k, (cfg, e) in self.no_end_entries.items()})
        wall_vals = {res: _parse(e.get()) for res, (cfg, e) in self.wall_entries.items()}
        wall_on = bool(self.wall_on.get()) and any(wall_vals.values())
        config.update(wall_upgrade_enabled=bool(self.wall_on.get()), wall_min_gold=wall_vals["gold"],
                      wall_min_elixir=wall_vals["elixir"], wall_mode=self.wall_mode)
        config.update(loot_mode=mode, active_attack=attack, auto_end_enabled=enabled, auto_end_percent=pct,
                      event_extra_troops_enabled=False,
                      auto_donate=bool(self.donate_on.get()), auto_donate_mode=self.donate_mode,
                      auto_stop_enabled=bool(self.auto_stop.get()), auto_stop_mode=self.stop_mode,
                      **{cfg: self._stop_kept(key) for key, (cfg, e) in self.stop_entries.items()}, **mins)
        self.dismiss()
        self.on_start(bool(self.adb_mode.get()),
                      {"gold": mins["min_gold"], "elixir": mins["min_elixir"], "dark": mins["min_dark"]},
                      mode, attack, pct if enabled else None, (stop_vals, self.stop_mode, max_flags) if stop_on else None,
                      dict(wall_vals, mode=self.wall_mode) if wall_on else None,
                      no_end if enabled and any(no_end.values()) else None,
                      shutdown, False)
