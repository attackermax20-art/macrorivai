"""Floating chat-head: a round bubble that stays on top. Click = expand round buttons toward the
screen center (left when the bubble is on the right half, right when on the left half).
Drag the bubble to move it. While expanded, a one-line status (what the bot is doing now) shows under (or above) it."""
import ctypes
import ctypes.wintypes as W
import os
import re
import time
import tkinter as tk
import tkinter.font as tkfont

from PIL import Image, ImageDraw, ImageTk

from .. import log

_ENUM_PROC = ctypes.WINFUNCTYPE(ctypes.c_bool, W.HWND, W.LPARAM)


def _click_through(win):
    """Let mouse clicks pass through a window (WS_EX_LAYERED | WS_EX_TRANSPARENT)."""
    hwnd = ctypes.windll.user32.GetParent(win.winfo_id()) or win.winfo_id()
    style = ctypes.windll.user32.GetWindowLongW(hwnd, -20)
    ctypes.windll.user32.SetWindowLongW(hwnd, -20, style | 0x80000 | 0x20)

LOGO_SRC = os.path.join(os.path.dirname(os.path.dirname(__file__)), "assets", "logo.png")
LOGO_CROP = None  # full circular Macrorivai emblem

KEY = "#010203"          # transparent color (window background that becomes see-through)
BUBBLE = 44              # main bubble diameter
BTN = 34                 # action button diameter
GAP = 6
PAD = 4                  # margin so circle edges are not clipped
STATUS_H = 18
STATUS_FONT = ("Segoe UI", 8, "bold")
HEAD_TITLE = "Macrorivai head"
HEAD_GAP = 6             # space kept between two heads
COMPACT_LOGO = 44        # background mode: keep full-size floating circle + status pill
PILL_H = 24
PILL_MAX = 250
PILL_BG = "#1b2029"
DOTS = {"idle": "#8b93a1", "run": "#3ddc84", "pause": "#ffb020"}


def _k(text):
    """'1,411,655' -> '1.4M', '18,695' -> '18.7K', '?' stays."""
    try:
        n = int(text.replace(",", ""))
    except ValueError:
        return text
    if n >= 1_000_000:
        return f"{n / 1_000_000:.1f}".rstrip("0").rstrip(".") + "M"
    if n >= 1_000:
        return f"{n / 1_000:.1f}".rstrip("0").rstrip(".") + "K"
    return str(n)


def short_status(msg):
    """A status line as a short, friendly phrase for the small pill."""
    m = re.search(r"G ([\d,?]+) · E ([\d,?]+) · D ([\d,?]+)", msg)
    if m and (msg.startswith("Base ") or msg.startswith("My loot")):
        label = "My loot" if msg.startswith("My loot") else "Loot"
        return f"{label}: G {_k(m.group(1))} · E {_k(m.group(2))} · D {_k(m.group(3))}"
    rules = [
        (r"^(.*?)(?: \(.*\))? - stopped$", lambda m: "Stopped: " + m.group(1)),
        (r"^Target found", "Target found!"),
        (r"^Performing attack", "Attacking…"),
        (r"^Attack deployed", "Attack deployed"),
        (r"^Destruction: (\d+)%", lambda m: f"Destroyed {m.group(1)}%"),
        (r"^Waiting for enemy base", "Searching for a base…"),
        (r"^Loot too low", "Next base…"),
        (r"^Zooming out", "Getting ready…"),
        (r"^Clicking (attack|Find a Match|Attack)", "Starting an attack…"),
        (r"^(Checking|Scanning)", "Looking at the screen…"),
        (r"^Upgrading walls with (\w+)", lambda m: f"Upgrading walls ({m.group(1)})…"),
        (r"^Upgraded (\d+) wall", lambda m: f"Upgraded {m.group(1)} wall(s)"),
        (r"^(Battle ended|Reached \d+%)", "Ending the battle…"),
        (r"^Back home", "Back home"),
        (r"^Looking for", "Started"),
        (r"^Macrori[bv]ai ready", "Ready"),
        (r"^Paused", "Paused"),
        (r"^Resumed", "Resumed"),
        (r"^Stopped", "Stopped"),
        (r"^Pick a Reward.*selected (.+)$", lambda m: f"Reward: {m.group(1)}"),
        (r"^Pick a Reward: (?:deploying|casting)", "Deploying bonus troops…"),
        (r"^Pick a Reward", "Picking a reward…"),
        (r"^Reward:", "Picking a reward…"),
        (r"^Treasure Hunt: tapping", "Opening chest…"),
        (r"^Treasure Hunt: claiming", "Claiming chest…"),
        (r"^Treasure Hunt: chest claimed", "Chest claimed"),
        (r"^Closing popup: star_bonus", "Claiming Star Bonus…"),
        (r"^Background mode", "Background mode"),
    ]
    for pattern, out in rules:
        m = re.search(pattern, msg)
        if m:
            return out(m) if callable(out) else out
    return msg if len(msg) <= 40 else msg[:38] + "…"


_gear_cache = {}


def _gear_photo(bg, size=20):
    """Standard settings gear, drawn 8x bigger then shrunk so the edges are smooth."""
    if bg in _gear_cache:
        return _gear_cache[bg]
    import math
    ss = 8
    S = size * ss
    c = S / 2
    img = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    body, tooth_len, tooth_w = S * 0.34, S * 0.13, S * 0.17
    for k in range(8):
        a = k * math.pi / 4
        ca, sa = math.cos(a), math.sin(a)
        pts = []
        for along, across in ((body - 2 * ss, -tooth_w / 2), (body + tooth_len, -tooth_w * 0.4),
                              (body + tooth_len, tooth_w * 0.4), (body - 2 * ss, tooth_w / 2)):
            pts.append((c + along * ca - across * sa, c + along * sa + across * ca))
        d.polygon(pts, fill="white")
    d.ellipse((c - body, c - body, c + body, c + body), fill="white")
    hole = S * 0.15
    d.ellipse((c - hole, c - hole, c + hole, c + hole), fill=(0, 0, 0, 0))
    out = Image.new("RGBA", (size, size), bg)
    out.alpha_composite(img.resize((size, size), Image.LANCZOS))
    _gear_cache[bg] = ImageTk.PhotoImage(out)
    return _gear_cache[bg]


def _draw_icon(c, icon, x, y, bg, color="white"):
    """Drawn icons so they look clean at any size (emoji glyphs render poorly in tkinter)."""
    if icon == "▶":
        c.create_polygon(x - 4, y - 7, x - 4, y + 7, x + 8, y, fill=color, outline=color, joinstyle="round")
    elif icon == "⚙":
        img = _gear_photo(bg)
        c.create_image(int(x), int(y), image=img)
    elif icon == "🔍":
        c.create_oval(x - 7, y - 7, x + 3, y + 3, outline=color, width=2)
        c.create_line(x + 2, y + 2, x + 8, y + 8, fill=color, width=3, capstyle="round")
    elif icon == "📱":   # ADB / LDPlayer instances
        c.create_rectangle(x - 6, y - 9, x + 6, y + 9, outline=color, width=2)
        c.create_line(x - 3, y - 6, x + 3, y - 6, fill=color, width=1)
        c.create_oval(x - 1, y + 5, x + 1, y + 7, fill=color, outline=color)
    elif icon == "■":   # stop
        c.create_rectangle(x - 6, y - 6, x + 6, y + 6, fill=color, outline=color)
    elif icon == "⏸":   # pause
        c.create_rectangle(x - 6, y - 7, x - 2, y + 7, fill=color, outline=color)
        c.create_rectangle(x + 2, y - 7, x + 6, y + 7, fill=color, outline=color)
    elif icon == "🐞":   # bug: body, head, legs
        c.create_oval(x - 5, y - 4, x + 5, y + 8, fill=color, outline=color)
        c.create_oval(x - 3, y - 8, x + 3, y - 3, fill=color, outline=color)
        c.create_line(x, y - 3, x, y + 8, fill=bg, width=1)
        for dy in (-1, 3, 7):
            c.create_line(x - 5, y + dy - 1, x - 9, y + dy - 3, fill=color, width=2)
            c.create_line(x + 5, y + dy - 1, x + 9, y + dy - 3, fill=color, width=2)
    elif icon == "⏻":
        c.create_arc(x - 8, y - 8, x + 8, y + 8, start=120, extent=300, style="arc", outline=color, width=2)
        c.create_line(x, y - 9, x, y - 1, fill=color, width=2, capstyle="round")
    elif icon == "+":
        c.create_line(x - 7, y, x + 7, y, fill=color, width=3, capstyle="round")
        c.create_line(x, y - 7, x, y + 7, fill=color, width=3, capstyle="round")
    elif icon == "💡":
        # Lightbulb icon for tutorial guide
        c.create_oval(x - 6, y - 8, x + 6, y + 2, fill="#facc15", outline="#fef08a", width=1)
        c.create_rectangle(x - 3, y + 2, x + 3, y + 6, fill="#cbd5e1", outline="#94a3b8", width=1)
        c.create_line(x - 2, y + 7, x + 2, y + 7, fill="#94a3b8", width=1)
    elif icon == "⚡":
        # Lightning bolt for Smart Auto Deploy debug
        pts = [x + 1, y - 8, x - 5, y - 1, x - 1, y - 1, x - 3, y + 8, x + 5, y + 1, x + 1, y + 1]
        c.create_polygon(pts, fill="#fbbf24", outline="#f59e0b", width=1)
    elif icon == "🔄":
        # Circular refresh arrow for 1-click app restart
        c.create_arc(x - 7, y - 7, x + 7, y + 7, start=45, extent=275, style="arc", outline="#38bdf8", width=2)
        c.create_polygon(x + 5, y - 8, x + 9, y - 2, x + 2, y - 2, fill="#38bdf8", outline="#38bdf8")
    else:
        c.create_text(x, y, text=icon, fill=color, font=("Segoe UI Symbol", 12))


class ChatHead(tk.Tk):
    def __init__(self, buttons):
        """buttons: list of (icon, tooltip, callback). Shown right-to-left, nearest first."""
        super().__init__()
        self.buttons = buttons
        self.title(HEAD_TITLE)          # other bots find this head by the title (so the heads never overlap)
        self.expanded = False
        self.compact = False           # background mode: small logo + status pill when not expanded
        self.tag = ""                  # name of this LDPlayer's bot (several bots, several heads)
        self._pill_text = "Ready"
        self._dot = DOTS["idle"]
        self._pill_rect = None
        self._font = tkfont.Font(family="Segoe UI", size=9, weight="bold")
        self._status_font = tkfont.Font(family="Segoe UI", size=8, weight="bold")
        self.device_statuses = []        # [(LDPlayer name, current action, uses_adb)] from the one main controller
        self._press = None

        self.overrideredirect(True)
        self.attributes("-topmost", True)
        self.config(bg=KEY)
        self.attributes("-transparentcolor", KEY)

        self.canvas = tk.Canvas(self, bg=KEY, highlightthickness=0)
        self.canvas.pack()
        self.canvas.bind("<ButtonPress-1>", self._on_press)
        self.canvas.bind("<B1-Motion>", self._on_drag)
        self.canvas.bind("<ButtonRelease-1>", self._on_release)
        self.canvas.bind("<Motion>", self._on_motion)
        self.canvas.bind("<Leave>", lambda e: self._clear_hover())

        self._cx = self.winfo_screenwidth() - 20 - BUBBLE / 2   # bubble center x on screen (fixed)
        self._open_left = True
        self._top = int(self.winfo_screenheight() * 0.4)
        self._hovered = None
        self._pressed_btn = None
        self._button_state = {}   # index -> (icon, active) set via set_button()
        self._logos = {}
        self._build_log_panel()
        self._render()
        self.after(33, self._poll_log)

    @property
    def h(self):
        return self._bsize() + 2 * PAD

    def _compact_view(self):
        return (self.compact or bool(self.tag)) and not self.expanded

    def _bsize(self):
        return COMPACT_LOGO if self._compact_view() else BUBBLE

    @property
    def _logo(self):
        size = self._bsize()
        if size not in self._logos:
            self._logos[size] = self._load_logo(size)
        return self._logos[size]

    def _load_logo(self, BUBBLE=BUBBLE):
        """Logo centered on the face, white ring baked in, smooth edge; outside pixels = KEY (see-through)."""
        try:
            src = Image.open(LOGO_SRC).convert("RGBA")
        except OSError:
            return None
        ss = BUBBLE * 4  # supersample for smooth edges
        cropped = src.crop(LOGO_CROP) if LOGO_CROP else src
        img = cropped.resize((ss, ss), Image.LANCZOS)
        mask = Image.new("L", (ss, ss), 0)
        ImageDraw.Draw(mask).ellipse((0, 0, ss - 1, ss - 1), fill=255)
        face = Image.new("RGBA", (ss, ss), (0, 0, 0, 0))
        face.paste(img, (0, 0), mask)
        ImageDraw.Draw(face).ellipse((2, 2, ss - 3, ss - 3), outline=(255, 255, 255, 255), width=8)
        face = face.resize((BUBBLE, BUBBLE), Image.LANCZOS)
        # Edge pixels blend into white (the ring), fully outside ones become the transparent key.
        flat = Image.alpha_composite(Image.new("RGBA", face.size, (255, 255, 255, 255)), face).convert("RGB")
        key = Image.new("RGB", face.size, (1, 2, 3))
        key.paste(flat, (0, 0), face.getchannel("A").point(lambda a: 255 if a >= 110 else 0))
        return ImageTk.PhotoImage(key)

    # ---------- current status ----------
    def _build_log_panel(self):
        self._status = ""

    def _status_row(self):
        """Height of the live device rows below the one chathead."""
        count = len(self.device_statuses) or (1 if self.expanded and (self._status or self.tag) else 0)
        return count * (STATUS_H + 2)

    def _total_h(self):
        return self.h + self._status_row()

    def _place_log_panel(self):
        pass                                     # (the text is drawn inside the head's window now)

    def _keep_clear(self):
        """Other bots' heads can move or grow: if one stays on top of this head for two checks in a row, step aside
        (never because of a passing overlap, so heads do not keep jumping)."""
        before = (self._cx, self._top)
        self._clamp(mode="yield")
        if (self._cx, self._top) == before:
            self._pending = 0
            return
        self._pending = getattr(self, "_pending", 0) + 1
        if self._pending < 2:
            self._cx, self._top = before                 # not yet: look again at the next check
            return
        self._pending = 0
        self.geometry(f"+{self._win_x()}+{self._top}")

    def _poll_log(self):
        try:
            if not self.winfo_exists():
                return
        except tk.TclError:
            return
        self._polls = getattr(self, "_polls", 0) + 1
        if self._polls % 75 == 0 and not self._press:
            self._keep_clear()
        lines = log.drain()
        if lines:
            self._status = lines[-1]  # only what is happening now
            text = short_status(self._status)
            if text != self._pill_text:
                self._pill_text = text
            if self.expanded or self._compact_view():
                self._render("none")              # a new text must never move the head
        try:
            if self.winfo_exists():
                self.after(33, self._poll_log)
        except tk.TclError:
            pass

    def _work_area(self):
        """Return (left, top, right, bottom) of the monitor work area nearest the chathead."""
        class _MONITORINFO(ctypes.Structure):
            _fields_ = [("cbSize", W.DWORD), ("rcMonitor", W.RECT), ("rcWork", W.RECT), ("dwFlags", W.DWORD)]
        try:
            u = ctypes.windll.user32
            pt = W.POINT(int(self._cx), int(self._top))
            mon = u.MonitorFromPoint(pt, 2)  # MONITOR_DEFAULTTONEAREST
            if mon:
                mi = _MONITORINFO(cbSize=ctypes.sizeof(_MONITORINFO))
                if u.GetMonitorInfoW(mon, ctypes.byref(mi)):
                    return mi.rcWork
        except Exception:
            pass
        area = W.RECT()
        ctypes.windll.user32.SystemParametersInfoW(0x0030, 0, ctypes.byref(area), 0)
        return area

    # ---------- layout ----------
    def _text_left(self):
        """Background mode: the pill grows toward the middle of the screen."""
        area = self._work_area()
        return self._cx > (area.left + area.right) / 2

    def _shown_text(self):
        if self.device_statuses:
            n = len(self.device_statuses)
            return f"{n} bot{'s' if n != 1 else ''} running"
        return f"{self.tag} · {self._pill_text}" if self.tag else self._pill_text

    def _pill_len(self):
        return min(PILL_MAX + (50 if self.tag else 0), self._font.measure(self._shown_text()) + 34)

    def _width(self):
        if self._compact_view():
            base = 2 * PAD + COMPACT_LOGO + 6 + self._pill_len()
        else:
            n = len(self.buttons) if self.expanded else 0
            base = BUBBLE + 2 * PAD + n * (BTN + GAP)
        if self.device_statuses:
            needed = max(self._status_font.measure(f"{name} · {message}") + 34
                         for name, message, _adb in self.device_statuses)
            base = max(base, min(430, needed))
        return base

    def _other_heads(self, max_age=0.25):
        """Screen rects (l, t, r, b) of the heads of the OTHER bots (other LDPlayers) that are showing."""
        cached = getattr(self, "_others_cache", None)
        if cached and time.time() - cached[0] < max_age:             # dragging fires many moves a second
            return cached[1]
        found = self._scan_heads()
        self._others_cache = (time.time(), found)
        return found

    def _scan_heads(self):
        u = ctypes.windll.user32
        mine = u.GetParent(self.winfo_id()) or self.winfo_id()
        found = []

        def cb(h, _):
            if h != mine and u.IsWindowVisible(h):
                buf = ctypes.create_unicode_buffer(32)
                u.GetWindowTextW(h, buf, 32)
                if buf.value == HEAD_TITLE:
                    r = W.RECT()
                    u.GetWindowRect(h, ctypes.byref(r))
                    found.append((r.left, r.top, r.right, r.bottom, h))
            return True

        u.EnumWindows(_ENUM_PROC(cb), 0)
        return found

    def _clamp(self, mode="all"):
        """Keep the whole head (logo, status pill or buttons) inside its monitor work area,
        clear of the heads of the other bots."""
        area = self._work_area()
        w, h = self._width(), self.h
        hh = self._total_h()                                       # the status text under the buttons belongs to it
        top = int(max(area.top, min(self._top, area.bottom - hh)))
        x = max(area.left, min(self._win_x(), area.right - w))
        others = self._other_heads(2.5 if mode == "yield" else 0.25) if mode != "none" else []
        movers = others                       # the heads whose overlap makes THIS head move
        if mode == "yield":                   # routine check: only the head with the higher window number gives way
            mine = ctypes.windll.user32.GetParent(self.winfo_id()) or self.winfo_id()
            movers = [o for o in others if o[4] < mine]
        UNDER = 0                                                  # (a head's text is inside its own window)

        def hits(xx, tt, group=None):
            return [o for o in (others if group is None else group)
                    if xx < o[2] + HEAD_GAP and xx + w > o[0] - HEAD_GAP
                    and tt < o[3] + UNDER + HEAD_GAP and tt + hh > o[1] - HEAD_GAP]

        if hits(x, top, movers):                              # on top of another head: step aside SIDEWAYS (same height)
            spots = []
            for o in others:
                for xx in (o[0] - w - HEAD_GAP, o[2] + HEAD_GAP):                                         # beside it
                    spots.append((0, abs(xx - x), xx, top))
                spots.append((1, abs(o[3] + UNDER + HEAD_GAP - top), x, o[3] + UNDER + HEAD_GAP))        # below
                spots.append((2, abs(o[1] - hh - HEAD_GAP - top), x, o[1] - hh - HEAD_GAP))              # above
            for _tier, _d, xx, tt in sorted(spots):
                if area.left <= xx <= area.right - w and area.top <= tt <= area.bottom - hh and not hits(xx, tt):
                    x, top = xx, tt
                    break
        self._top = int(top)
        self._cx = x + self._bubble_center()[0]

    def _render(self, mode="all"):
        self._clamp(mode)
        w = self._width()
        hh = self._total_h()
        geom = (w, hh, self._win_x(), self._top)
        if geom != getattr(self, "_last_geom", None):
            self._last_geom = geom
            self.canvas.config(width=w, height=hh)
            self.geometry(f"{w}x{hh}+{geom[2]}+{geom[3]}")
        self._draw()

    def _win_x(self):
        return int(self._cx - self._bubble_center()[0])

    def _btn_centers(self):
        cy = self.h / 2
        bx = self._bubble_center()[0]
        step = -(BTN + GAP) if self._open_left else (BTN + GAP)
        first = bx + (-1 if self._open_left else 1) * (BUBBLE / 2 + GAP + BTN / 2)
        return [(first + i * step, cy) for i in range(len(self.buttons))]

    def _bubble_center(self):
        if self._compact_view():
            if self._text_left():
                return self._width() - PAD - COMPACT_LOGO / 2, self.h / 2
            return PAD + COMPACT_LOGO / 2, self.h / 2
        if self.expanded and not self._open_left:
            return PAD + BUBBLE / 2, self.h / 2
        return self._width() - PAD - BUBBLE / 2, self.h / 2

    def set_tag(self, tag, slot=0):
        """Name shown in front of the status; slot moves the head down so several bots do not overlap."""
        self.tag = tag
        self._top += slot * 46
        self._render()

    def set_compact(self, on):
        """Background mode on/off (UI thread only): small logo + status pill instead of the big bubble."""
        if on != self.compact:
            self.compact = on
            self._render()

    def set_state(self, state):
        """'idle' / 'run' / 'pause': colour of the dot in the pill."""
        color = DOTS.get(state, DOTS["idle"])
        if color != self._dot:
            self._dot = color
            if self._compact_view():
                self._draw()

    def show_controls(self):
        """Bring this bot's head forward and open its buttons."""
        self.deiconify()
        self.lift()
        if not self.expanded:
            self.expanded = True
            self._open_left = self._text_left()
            self._render()

    def set_device_statuses(self, rows):
        """Show every active LDPlayer as its own line below the single visible chathead."""
        rows = list(rows or [])
        if rows != self.device_statuses:
            self.device_statuses = rows
            self._render("none")

    def set_button(self, index, icon=None, active=False):
        """Change a button's icon / highlight (UI thread only). Redraws only if something changed."""
        state = (icon or self.buttons[index][0], active)
        if self._button_state.get(index, (self.buttons[index][0], False)) != state:
            self._button_state[index] = state
            self._draw()

    def _draw(self):
        c = self.canvas
        c.delete("all")
        if self.expanded:
            for i, ((x, y), (icon, _tip, _cb)) in enumerate(zip(self._btn_centers(), self.buttons)):
                r = BTN / 2
                icon, active = self._button_state.get(i, (icon, False))
                if self._pressed_btn == i:
                    fill, outline = "#12b8b8", "#a5f3fc"
                elif active:      # e.g. Pause while paused
                    fill, outline = ("#16a3a3" if self._hovered == i else "#12b8b8"), "#7fe0e0"
                else:
                    fill, outline = ("#3a3f4b" if self._hovered == i else "#262a33"), "#5b6270"
                c.create_oval(x - r, y - r, x + r, y + r, fill=fill, outline=outline, width=2)
                _draw_icon(c, icon, x, y, fill)
        if self._status_row():
            self._draw_status_text(c)
        x, y = self._bubble_center()
        r = self._bsize() / 2
        if self._compact_view():
            self._draw_pill(c, x, y, r)
        if self._logo:
            c.create_image(int(x - r), int(y - r), image=self._logo, anchor="nw")
        else:
            c.create_oval(x - r, y - r, x + r, y + r, fill="#12b8b8", outline="white", width=2)
            c.create_text(x, y, text="M", fill="white", font=("Segoe UI", 15, "bold"))

    def _draw_status_text(self, c):
        """What the bot is doing, under the buttons: white with a dark outline so it reads on any background."""
        w = self._width()
        rows = self.device_statuses or [(self.tag, self._status or self._pill_text, self.compact)]
        for i, (name, message, adb) in enumerate(rows):
            text = f"{name} · {message}" if name else message
            while len(text) > 4 and self._status_font.measure(text) > w - 26:
                text = text[:-2] + "…" if not text.endswith("…") else text[:-2] + "…"
            y0 = self.h + i * (STATUS_H + 2)
            y = y0 + STATUS_H / 2
            c.create_rectangle(2, y0, w - 2, y0 + STATUS_H, fill=PILL_BG, outline="#454b58")
            c.create_oval(8, y - 3, 14, y + 3, fill="#42d392" if adb else "#f5c451", outline="")
            c.create_text(20, y, text=text, anchor="w", font=STATUS_FONT, fill="white")

    def _draw_pill(self, c, bx, by, r):
        """Rounded dark pill behind the logo with a state dot and the short status text."""
        left = self._text_left()
        w = self._width()
        x0, x1 = (PAD, bx) if left else (bx, w - PAD)
        y0, y1 = by - PILL_H / 2, by + PILL_H / 2
        self._pill_rect = (x0, y0, x1, y1)
        c.create_oval(x0, y0, x0 + PILL_H, y1, fill=PILL_BG, outline=PILL_BG)
        c.create_oval(x1 - PILL_H, y0, x1, y1, fill=PILL_BG, outline=PILL_BG)
        c.create_rectangle(x0 + PILL_H / 2, y0, x1 - PILL_H / 2, y1, fill=PILL_BG, outline=PILL_BG)
        tx0 = x0 + 8 if left else bx + r + 4
        tx1 = bx - r - 4 if left else x1 - 8
        c.create_oval(tx0, by - 3, tx0 + 6, by + 3, fill=self._dot, outline=self._dot)
        text, room = self._shown_text(), tx1 - tx0 - 12
        while len(text) > 3 and self._font.measure(text) > room:
            text = text[:-2].rstrip() + "…" if not text.endswith("…") else text[:-2] + "…"
        c.create_text(tx0 + 12, by, text=text, anchor="w", fill="white", font=self._font)

    # ---------- hit testing ----------
    def _hit(self, ex, ey):
        bx, by = self._bubble_center()
        if (ex - bx) ** 2 + (ey - by) ** 2 <= (self._bsize() / 2) ** 2:
            return "bubble"
        if self._compact_view() and self._pill_rect:
            x0, y0, x1, y1 = self._pill_rect
            if x0 <= ex <= x1 and y0 <= ey <= y1:
                return "bubble"
        if self.expanded:
            for i, (x, y) in enumerate(self._btn_centers()):
                if (ex - x) ** 2 + (ey - y) ** 2 <= (BTN / 2) ** 2:
                    return i
        return None

    def _show_tooltip(self, idx):
        if idx is None or not self.expanded or not (0 <= idx < len(self.buttons)):
            self._hide_tooltip()
            return
        text = self.buttons[idx][1]
        if not text:
            self._hide_tooltip()
            return
        tip = getattr(self, "_tip_win", None)
        if tip is None or not tip.winfo_exists():
            tip = tk.Toplevel(self)
            tip.overrideredirect(True)
            tip.attributes("-topmost", True)
            lbl = tk.Label(tip, text=text, bg="#1b2029", fg="white", padx=8, pady=3,
                           font=("Segoe UI", 8, "bold"), borderwidth=1, relief="solid")
            lbl.pack()
            tip._lbl = lbl
            self._tip_win = tip
        else:
            tip._lbl.config(text=text)
            tip.deiconify()
        bx, by = self._btn_centers()[idx]
        tip.update_idletasks()
        tw, th = tip.winfo_reqwidth(), tip.winfo_reqheight()
        area = self._work_area()
        tx = int(max(area.left + 4, min(self._win_x() + bx - tw / 2, area.right - tw - 4)))
        ty = int(self._top + by - BTN / 2 - th - 6)
        if ty < area.top + 4:
            ty = int(self._top + by + BTN / 2 + 6)
        tip.geometry(f"+{tx}+{ty}")

    def _hide_tooltip(self):
        tip = getattr(self, "_tip_win", None)
        if tip is not None:
            try:
                if tip.winfo_exists():
                    tip.withdraw()
            except tk.TclError:
                pass

    def _hover(self, idx):
        if self._press:                       # while dragging, the pointer leaves / enters the head all the time:
            return                            # redrawing then is what made it flicker
        if idx != self._hovered:
            self._hovered = idx
            self._draw()
            self._show_tooltip(idx)

    def _clear_hover(self):
        self._hide_tooltip()
        if self._hovered is not None or self._pressed_btn is not None:
            self._hovered = None
            self._pressed_btn = None
            self._draw()

    def _on_motion(self, e):
        hit = self._hit(e.x, e.y)
        self._hover(hit if isinstance(hit, int) else None)
        self.canvas.config(cursor="hand2" if hit is not None else "")

    # ---------- click vs drag ----------
    def _on_press(self, e):
        hit = self._hit(e.x, e.y)
        self._press = (e.x_root, e.y_root, self._cx, self._top, hit, False)
        if isinstance(hit, int) and self._pressed_btn != hit:
            self._pressed_btn = hit
            self._draw()

    def _on_drag(self, e):
        if not self._press or self._press[4] != "bubble":
            return
        sx, sy, r0, t0, hit, _ = self._press
        dx, dy = e.x_root - sx, e.y_root - sy
        if abs(dx) + abs(dy) > 4:
            self._press = (sx, sy, r0, t0, hit, True)
        if self._press[5]:
            self._cx, self._top = r0 + dx, t0 + dy
            self._clamp()
            self.geometry(f"+{self._win_x()}+{self._top}")

    def _on_release(self, e):
        if not self._press:
            return
        was_pressed = self._pressed_btn is not None
        self._pressed_btn = None
        _, _, _, _, hit, dragged = self._press
        self._press = None
        if dragged:
            return
        if hit == "bubble":
            self._hide_tooltip()
            self.expanded = not self.expanded
            if self.expanded:
                self._open_left = self._text_left()
            self._render()
        elif isinstance(hit, int) and hit == self._hit(e.x, e.y):
            self._draw()
            self.buttons[hit][2]()
        elif was_pressed:
            self._draw()
