"""System monitor: a small card you can pin anywhere on the screen. CPU, RAM, GPU, VRAM, temperatures, and what the
bots and the LDPlayers use. Drag it to move, double-click to fold it, right-click to close.

The numbers are read on a background thread (nvidia-smi and the temperature counter are slow); the card only draws.
"""
import ctypes
import ctypes.wintypes as W
import shutil
import subprocess
import threading
import time
import tkinter as tk
import tkinter.font as tkfont

import psutil

from .. import config
from .chathead import KEY

_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)
TITLE = "Macroribai monitor"
WIDTH = 262
ROW = 38
BG, EDGE, TEXT, MUTED, TRACK = "#0b0f15", "#2b3442", "#ffffff", "#a7b1c2", "#2a3341"
GOOD, WARN, BAD, ACCENT = "#3ddc84", "#ffb020", "#ff5d5d", "#12b8b8"
LD_NAMES = ("ld9boxheadless.exe", "ld9boxsvc.exe", "dnplayer.exe", "ldvboxheadless.exe")   # headless = the Android VM


def level_color(pct):
    return GOOD if pct < 60 else WARN if pct < 85 else BAD


def temp_color(c):
    return GOOD if c < 60 else WARN if c < 80 else BAD


class Sampler(threading.Thread):
    """Reads the machine's numbers every second or two into `self.data` (a plain dict; read it from anywhere)."""

    def __init__(self):
        super().__init__(daemon=True)
        self.data = {}
        self._halt = threading.Event()
        self._gpu_at = self._temp_at = self._proc_at = 0.0
        self._procs = {}
        psutil.cpu_percent(None)

    def stop(self):
        self._halt.set()

    def run(self):
        while not self._halt.is_set():
            try:
                self._tick()
            except Exception:
                pass
            self._halt.wait(1.0)

    def _tick(self):
        now = time.time()
        d = self.data
        d["cpu"] = psutil.cpu_percent(None)
        mem = psutil.virtual_memory()
        d["ram"], d["ram_used"], d["ram_total"] = mem.percent, mem.used, mem.total
        if now - self._gpu_at > 2.5:
            self._gpu_at = now
            d.update(self._gpu())
        if now - self._temp_at > 6:
            self._temp_at = now
            d["sys_temp"] = self._zone_temp()
        if now - self._proc_at > 2.5:
            self._proc_at = now
            d.update(self._processes())

    @staticmethod
    def _gpu():
        exe = shutil.which("nvidia-smi")
        if not exe:
            return {"gpu": None}
        try:
            out = subprocess.run([exe, "--query-gpu=name,utilization.gpu,temperature.gpu,memory.used,memory.total",
                                  "--format=csv,noheader,nounits"], capture_output=True, text=True, timeout=5,
                                 creationflags=_NO_WINDOW).stdout.strip().splitlines()[0]
            name, util, temp, used, total = [x.strip() for x in out.split(",")]
            return {"gpu": float(util), "gpu_temp": float(temp), "vram_used": float(used) * 2**20,
                    "vram_total": float(total) * 2**20, "gpu_name": name.replace("NVIDIA GeForce ", "")}
        except (OSError, ValueError, IndexError, subprocess.TimeoutExpired):
            return {"gpu": None}

    @staticmethod
    def _zone_temp():
        """Temperature of the board's thermal zone (the only one Windows shows without extra software), in C."""
        try:
            out = subprocess.run(
                ["powershell", "-NoProfile", "-Command",
                 "(Get-Counter '\\Thermal Zone Information(*)\\Temperature').CounterSamples | "
                 "ForEach-Object { $_.CookedValue }"],
                capture_output=True, text=True, timeout=8, creationflags=_NO_WINDOW).stdout.split()
            temps = [float(x) - 273.15 for x in out if x.replace(".", "").isdigit()]
            return max(temps) if temps else None
        except (OSError, ValueError, subprocess.TimeoutExpired):
            return None

    def _processes(self):
        bots = {"n": 0, "ram": 0, "cpu": 0.0}
        ld = {"n": 0, "ram": 0, "cpu": 0.0}
        seen = set()
        for p in psutil.process_iter(["pid", "name", "cmdline"]):
            try:
                name = (p.info["name"] or "").lower()
                cmd = " ".join(p.info["cmdline"] or [])
                if name.startswith("python") and "main.py" in cmd and "Full Macro" in cmd:
                    group = bots
                elif name in LD_NAMES:
                    group = ld
                else:
                    continue
                pid = p.info["pid"]
                proc = self._procs.setdefault(pid, p)
                seen.add(pid)
                group["ram"] += proc.memory_info().rss
                group["cpu"] += proc.cpu_percent(None) / max(1, psutil.cpu_count())
                if group is bots or name in ("ld9boxheadless.exe", "ldvboxheadless.exe"):
                    group["n"] += 1
            except (psutil.Error, OSError):
                continue
        for pid in set(self._procs) - seen:
            self._procs.pop(pid, None)
        return {"bots": bots, "ld": ld}


def _gb(n):
    return f"{n / 2**30:.1f}"


class SystemMonitor(tk.Toplevel):
    def __init__(self, master):
        super().__init__(master)
        self.title(TITLE)
        self.overrideredirect(True)
        self.attributes("-topmost", bool(config.get("monitor_pin")))     # not pinned: other windows can cover it
        self.config(bg=KEY)
        self.attributes("-transparentcolor", KEY)
        self._alpha = float(config.get("monitor_alpha") or 0.78)
        self.attributes("-alpha", self._alpha)          # see-through card: the game shows through it
        self._font_small = tkfont.Font(family="Segoe UI", size=9, weight="bold")
        self.sampler = Sampler()
        self.sampler.start()
        self.folded = bool(config.get("monitor_folded"))
        self.canvas = tk.Canvas(self, bg=KEY, highlightthickness=0, width=WIDTH, height=10)
        self.canvas.pack()
        self.canvas.bind("<ButtonPress-1>", self._press)
        self.canvas.bind("<B1-Motion>", self._drag)
        self.canvas.bind("<ButtonRelease-1>", self._release)
        self.canvas.bind("<Double-Button-1>", self._fold)
        self.canvas.bind("<Button-3>", self._menu)
        self.canvas.bind("<MouseWheel>", self._wheel)
        pos = config.get("monitor_pos")
        self._x, self._y = (pos if pos else (self.winfo_screenwidth() - WIDTH - 24, 24))
        self._moved = False
        self.withdraw()
        self._shown = False
        self.after(300, self._tick)

    # ---------- show / hide ----------
    def set_visible(self, on):
        if on and not self._shown:
            self._shown = True
            self._draw()
            self.deiconify()
            if config.get("monitor_pin"):
                self.lift()
        elif not on and self._shown:
            self._shown = False
            self.withdraw()

    def close(self):
        self.sampler.stop()
        self.destroy()

    # ---------- move ----------
    def _press(self, e):
        self._grab = (e.x_root - self._x, e.y_root - self._y)
        self._moved = False

    def _drag(self, e):
        self._moved = True
        self._x, self._y = e.x_root - self._grab[0], e.y_root - self._grab[1]
        self._place()

    def _release(self, e):
        if self._moved:
            config.update(monitor_pos=[self._x, self._y])

    def _menu(self, e):
        """Right-click: pin it on top of every window (or not), or close it."""
        menu = tk.Menu(self, tearoff=0)
        pinned = bool(config.get("monitor_pin"))
        menu.add_command(label=("Unpin (let windows cover it)" if pinned else "Pin on top of all windows"),
                         command=self._toggle_pin)
        menu.add_command(label="Close", command=lambda: config.update(monitor_on=False))
        menu.tk_popup(e.x_root, e.y_root)

    def _toggle_pin(self):
        pin = not bool(config.get("monitor_pin"))
        config.update(monitor_pin=pin)
        self.attributes("-topmost", pin)
        if not pin:
            self.lower()

    def _wheel(self, e):
        """Scroll over the card: more or less see-through (saved)."""
        self._alpha = max(0.35, min(1.0, self._alpha + (0.05 if e.delta > 0 else -0.05)))
        self.attributes("-alpha", self._alpha)
        config.update(monitor_alpha=round(self._alpha, 2))

    def _fold(self, e):
        self.folded = not self.folded
        config.update(monitor_folded=self.folded)
        self._draw()

    def _place(self):
        """Anywhere on the screen - the taskbar too (the folded card is slim enough to sit in it)."""
        work = W.RECT()
        ctypes.windll.user32.SystemParametersInfoW(0x0030, 0, ctypes.byref(work), 0)      # the area above the taskbar
        w, h = int(self.canvas["width"]), int(self.canvas["height"])
        sw, sh = self.winfo_screenwidth(), self.winfo_screenheight()
        self._x = int(max(0, min(self._x, sw - w)))
        self._y = int(max(0, min(self._y, sh - h)))
        self.geometry(f"{w}x{h}+{self._x}+{self._y}")
        # on the taskbar the card must be on top of it to be seen at all; elsewhere it follows the pin setting
        over_bar = (self._x < work.left or self._y < work.top or self._x + w > work.right or self._y + h > work.bottom)
        self._over_bar = over_bar
        top = over_bar or bool(config.get("monitor_pin"))
        if top != getattr(self, "_topmost", None):
            self._topmost = top
            self.attributes("-topmost", top)

    def _bar_colors(self):
        """On the taskbar: the card takes the taskbar's own colour (sampled next to it) and a text colour that
        reads on it, so it looks like part of the taskbar. None elsewhere (the dark card)."""
        if not getattr(self, "_over_bar", False):
            return None
        now = time.time()
        cached = getattr(self, "_bar_cache", None)
        if cached and now - cached[0] < 4:
            return cached[1]
        try:
            import numpy as np
            from PIL import ImageGrab
            work = W.RECT()
            ctypes.windll.user32.SystemParametersInfoW(0x0030, 0, ctypes.byref(work), 0)
            w = int(self.canvas["width"])
            y = min(self.winfo_screenheight() - 3, work.bottom + 4)            # just inside the top edge of the taskbar
            xs = [(max(0, self._x - 90), self._x - 8), (self._x + w + 8, min(self.winfo_screenwidth(), self._x + w + 90))]
            strip = [np.asarray(ImageGrab.grab((a1, y, b1, y + 1)).convert("RGB")).reshape(-1, 3)
                     for a1, b1 in xs if b1 - a1 > 4]
            r, g, b = (int(v) for v in np.median(np.vstack(strip), axis=0))       # median: icons / text do not matter
        except Exception:
            return None
        light = (0.299 * r + 0.587 * g + 0.114 * b) > 150
        shade = lambda k: "#%02x%02x%02x" % tuple(max(0, min(255, int(c * k))) for c in (r, g, b))     # noqa: E731
        theme = {"bg": "#%02x%02x%02x" % (r, g, b), "edge": shade(0.88 if light else 1.35),
                 "text": "#1b2330" if light else "#ffffff"}
        self._bar_cache = (now, theme)
        return theme

    # ---------- drawing ----------
    def _raise(self):
        """Keep it above the taskbar. Both are 'topmost' and the taskbar climbs over every time it is clicked;
        asking for TOPMOST again does nothing for a window that already is, so when the taskbar is above us we drop
        out of the topmost group and come back, which puts us on top of it."""
        if not getattr(self, "_topmost", False):
            return
        u = ctypes.windll.user32
        hwnd = u.GetParent(self.winfo_id()) or self.winfo_id()
        above, covered = u.GetWindow(hwnd, 3), False                  # GW_HWNDPREV: the window just above ours
        for _ in range(6):
            if not above:
                break
            cls = ctypes.create_unicode_buffer(40)
            u.GetClassNameW(above, cls, 40)
            if cls.value in ("Shell_TrayWnd", "Shell_SecondaryTrayWnd"):
                covered = True
                break
            above = u.GetWindow(above, 3)
        if covered:
            flags = 0x0001 | 0x0002 | 0x0010                          # no size, no move, no activate
            u.SetWindowPos(hwnd, -2, 0, 0, 0, 0, flags)               # HWND_NOTOPMOST
            u.SetWindowPos(hwnd, -1, 0, 0, 0, 0, flags)               # HWND_TOPMOST

    def _tick(self):
        now = time.time()
        d = self.data
        d["cpu"] = psutil.cpu_percent(None)
        mem = psutil.virtual_memory()
        d["ram"], d["ram_used"], d["ram_total"] = mem.percent, mem.used, mem.total
        if now - self._gpu_at > 2.5:
            self._gpu_at = now
            d.update(self._gpu())
        if now - self._temp_at > 6:
            self._temp_at = now
            d["sys_temp"] = self._zone_temp()
        if now - self._proc_at > 2.5:
            self._proc_at = now
            d.update(self._processes())

    @staticmethod
    def _gpu():
        exe = shutil.which("nvidia-smi")
        if not exe:
            return {"gpu": None}
        try:
            out = subprocess.run([exe, "--query-gpu=name,utilization.gpu,temperature.gpu,memory.used,memory.total",
                                  "--format=csv,noheader,nounits"], capture_output=True, text=True, timeout=5,
                                 creationflags=_NO_WINDOW).stdout.strip().splitlines()[0]
            name, util, temp, used, total = [x.strip() for x in out.split(",")]
            return {"gpu": float(util), "gpu_temp": float(temp), "vram_used": float(used) * 2**20,
                    "vram_total": float(total) * 2**20, "gpu_name": name.replace("NVIDIA GeForce ", "")}
        except (OSError, ValueError, IndexError, subprocess.TimeoutExpired):
            return {"gpu": None}

    @staticmethod
    def _zone_temp():
        """Temperature of the board's thermal zone (the only one Windows shows without extra software), in C."""
        try:
            out = subprocess.run(
                ["powershell", "-NoProfile", "-Command",
                 "(Get-Counter '\\Thermal Zone Information(*)\\Temperature').CounterSamples | "
                 "ForEach-Object { $_.CookedValue }"],
                capture_output=True, text=True, timeout=8, creationflags=_NO_WINDOW).stdout.split()
            temps = [float(x) - 273.15 for x in out if x.replace(".", "").isdigit()]
            return max(temps) if temps else None
        except (OSError, ValueError, subprocess.TimeoutExpired):
            return None

    def _processes(self):
        bots = {"n": 0, "ram": 0, "cpu": 0.0}
        ld = {"n": 0, "ram": 0, "cpu": 0.0}
        seen = set()
        for p in psutil.process_iter(["pid", "name", "cmdline"]):
            try:
                name = (p.info["name"] or "").lower()
                cmd = " ".join(p.info["cmdline"] or [])
                if name.startswith("python") and "main.py" in cmd and "Full Macro" in cmd:
                    group = bots
                elif name in LD_NAMES:
                    group = ld
                else:
                    continue
                pid = p.info["pid"]
                proc = self._procs.setdefault(pid, p)
                seen.add(pid)
                group["ram"] += proc.memory_info().rss
                group["cpu"] += proc.cpu_percent(None) / max(1, psutil.cpu_count())
                if group is bots or name in ("ld9boxheadless.exe", "ldvboxheadless.exe"):
                    group["n"] += 1
            except (psutil.Error, OSError):
                continue
        for pid in set(self._procs) - seen:
            self._procs.pop(pid, None)
        return {"bots": bots, "ld": ld}


def _gb(n):
    return f"{n / 2**30:.1f}"


class SystemMonitor(tk.Toplevel):
    def __init__(self, master):
        super().__init__(master)
        self.title(TITLE)
        self.overrideredirect(True)
        self.attributes("-topmost", bool(config.get("monitor_pin")))     # not pinned: other windows can cover it
        self.config(bg=KEY)
        self.attributes("-transparentcolor", KEY)
        self._alpha = float(config.get("monitor_alpha") or 0.78)
        self.attributes("-alpha", self._alpha)          # see-through card: the game shows through it
        self._font_small = tkfont.Font(family="Segoe UI", size=9, weight="bold")
        self.sampler = Sampler()
        self.sampler.start()
        self.folded = bool(config.get("monitor_folded"))
        self.canvas = tk.Canvas(self, bg=KEY, highlightthickness=0, width=WIDTH, height=10)
        self.canvas.pack()
        self.canvas.bind("<ButtonPress-1>", self._press)
        self.canvas.bind("<B1-Motion>", self._drag)
        self.canvas.bind("<ButtonRelease-1>", self._release)
        self.canvas.bind("<Double-Button-1>", self._fold)
        self.canvas.bind("<Button-3>", self._menu)
        self.canvas.bind("<MouseWheel>", self._wheel)
        pos = config.get("monitor_pos")
        self._x, self._y = (pos if pos else (self.winfo_screenwidth() - WIDTH - 24, 24))
        self._moved = False
        self.withdraw()
        self._shown = False
        self.after(300, self._tick)

    # ---------- show / hide ----------
    def set_visible(self, on):
        if on and not self._shown:
            self._shown = True
            self._draw()
            self.deiconify()
            if config.get("monitor_pin"):
                self.lift()
        elif not on and self._shown:
            self._shown = False
            self.withdraw()

    def close(self):
        self.sampler.stop()
        self.destroy()

    # ---------- move ----------
    def _press(self, e):
        self._grab = (e.x_root - self._x, e.y_root - self._y)
        self._moved = False

    def _drag(self, e):
        self._moved = True
        self._x, self._y = e.x_root - self._grab[0], e.y_root - self._grab[1]
        self._place()

    def _release(self, e):
        if self._moved:
            config.update(monitor_pos=[self._x, self._y])

    def _menu(self, e):
        """Right-click: pin it on top of every window (or not), or close it."""
        menu = tk.Menu(self, tearoff=0)
        pinned = bool(config.get("monitor_pin"))
        menu.add_command(label=("Unpin (let windows cover it)" if pinned else "Pin on top of all windows"),
                         command=self._toggle_pin)
        menu.add_command(label="Close", command=lambda: config.update(monitor_on=False))
        menu.tk_popup(e.x_root, e.y_root)

    def _toggle_pin(self):
        pin = not bool(config.get("monitor_pin"))
        config.update(monitor_pin=pin)
        self.attributes("-topmost", pin)
        if not pin:
            self.lower()

    def _wheel(self, e):
        """Scroll over the card: more or less see-through (saved)."""
        self._alpha = max(0.35, min(1.0, self._alpha + (0.05 if e.delta > 0 else -0.05)))
        self.attributes("-alpha", self._alpha)
        config.update(monitor_alpha=round(self._alpha, 2))

    def _fold(self, e):
        self.folded = not self.folded
        config.update(monitor_folded=self.folded)
        self._draw()

    def _place(self):
        """Anywhere on the screen - the taskbar too (the folded card is slim enough to sit in it)."""
        work = W.RECT()
        ctypes.windll.user32.SystemParametersInfoW(0x0030, 0, ctypes.byref(work), 0)      # the area above the taskbar
        w, h = int(self.canvas["width"]), int(self.canvas["height"])
        sw, sh = self.winfo_screenwidth(), self.winfo_screenheight()
        self._x = int(max(0, min(self._x, sw - w)))
        self._y = int(max(0, min(self._y, sh - h)))
        self.geometry(f"{w}x{h}+{self._x}+{self._y}")
        # on the taskbar the card must be on top of it to be seen at all; elsewhere it follows the pin setting
        over_bar = (self._x < work.left or self._y < work.top or self._x + w > work.right or self._y + h > work.bottom)
        self._over_bar = over_bar
        top = over_bar or bool(config.get("monitor_pin"))
        if top != getattr(self, "_topmost", None):
            self._topmost = top
            self.attributes("-topmost", top)

    def _bar_colors(self):
        """On the taskbar: the card takes the taskbar's own colour (sampled next to it) and a text colour that
        reads on it, so it looks like part of the taskbar. None elsewhere (the dark card)."""
        if not getattr(self, "_over_bar", False):
            return None
        now = time.time()
        cached = getattr(self, "_bar_cache", None)
        if cached and now - cached[0] < 4:
            return cached[1]
        try:
            import numpy as np
            from PIL import ImageGrab
            work = W.RECT()
            ctypes.windll.user32.SystemParametersInfoW(0x0030, 0, ctypes.byref(work), 0)
            w = int(self.canvas["width"])
            y = min(self.winfo_screenheight() - 3, work.bottom + 4)            # just inside the top edge of the taskbar
            xs = [(max(0, self._x - 90), self._x - 8), (self._x + w + 8, min(self.winfo_screenwidth(), self._x + w + 90))]
            strip = [np.asarray(ImageGrab.grab((a1, y, b1, y + 1)).convert("RGB")).reshape(-1, 3)
                     for a1, b1 in xs if b1 - a1 > 4]
            r, g, b = (int(v) for v in np.median(np.vstack(strip), axis=0))       # median: icons / text do not matter
        except Exception:
            return None
        light = (0.299 * r + 0.587 * g + 0.114 * b) > 150
        shade = lambda k: "#%02x%02x%02x" % tuple(max(0, min(255, int(c * k))) for c in (r, g, b))     # noqa: E731
        theme = {"bg": "#%02x%02x%02x" % (r, g, b), "edge": shade(0.88 if light else 1.35),
                 "text": "#1b2330" if light else "#ffffff"}
        self._bar_cache = (now, theme)
        return theme

    # ---------- drawing ----------
    def _raise(self):
        """Keep it above the taskbar (a topmost window the taskbar can still climb over whenever it is clicked)."""
        if getattr(self, "_topmost", False):
            u = ctypes.windll.user32
            hwnd = u.GetParent(self.winfo_id()) or self.winfo_id()
            # HWND_TOPMOST = -1; SWP_NOSIZE | SWP_NOMOVE | SWP_NOACTIVATE
            u.SetWindowPos(hwnd, -1, 0, 0, 0, 0, 0x0001 | 0x0002 | 0x0010)

    def _tick(self):
        if self._shown:
            self._draw()
            self._raise()
        self.after(1000, self._tick)

    @staticmethod
    def _round(c, x0, y0, x1, y1, r, **kw):
        pts = [x0 + r, y0, x1 - r, y0, x1, y0, x1, y0 + r, x1, y1 - r, x1, y1, x1 - r, y1, x0 + r, y1,
               x0, y1, x0, y1 - r, x0, y0 + r, x0, y0]
        return c.create_polygon(pts, smooth=True, **kw)

    def _bar(self, c, x, y, w, pct, color):
        self._round(c, x, y, x + w, y + 6, 3, fill=TRACK, outline="")
        fill = max(0, min(100, pct)) / 100 * w
        if fill >= 6:
            self._round(c, x, y, x + fill, y + 6, 3, fill=color, outline="")

    def _row(self, c, y, label, pct, right, color, sub=""):
        c.create_text(16, y + 9, text=label, anchor="w", fill=MUTED, font=("Segoe UI", 9, "bold"))
        c.create_text(WIDTH - 16, y + 9, text=right, anchor="e", fill=TEXT, font=("Segoe UI", 11, "bold"))
        self._bar(c, 16, y + 22, WIDTH - 32, pct, color)
        if sub:
            c.create_text(62, y + 9, text=sub, anchor="w", fill=MUTED, font=("Segoe UI", 8))

    def _draw_slim(self, c, d):
        """One slim card: CPU | RAM | GPU | GPU temperature, each with its value and a thin gauge under it."""
        cpu, ram = d.get("cpu", 0), d.get("ram", 0)
        segs = [("CPU", f"{cpu:.0f}%", cpu)]
        segs.append(("RAM", f"{ram:.0f}%", ram))
        if d.get("gpu") is not None:
            segs.append(("GPU", f"{d['gpu']:.0f}%", d["gpu"]))
            if d.get("gpu_temp") is not None:
                segs.append(("TEMP", f"{d['gpu_temp']:.0f}°", d["gpu_temp"]))      # a 100° scale for the gauge
        pad, seg_w = 12, 56
        width = pad * 2 + seg_w * len(segs)
        theme = self._bar_colors()
        light = theme is not None and theme["text"] != "#ffffff"
        bg = theme["bg"] if theme else BG
        edge = theme["edge"] if theme else EDGE
        value_c = theme["text"] if theme else TEXT
        label_c = "#5a6a7c" if light else "#9aa7b8"
        track = edge if light else TRACK
        good = "#12a37f" if light else GOOD
        c.config(width=width, height=36)
        self._round(c, 1, 1, width - 1, 35, 12, fill=bg, outline=edge)
        for i, (label, value, pct) in enumerate(segs):
            x0 = pad + i * seg_w
            if i:
                c.create_line(x0 - 4, 9, x0 - 4, 27, fill=edge)
            color = good if pct < 60 else WARN if pct < 85 else BAD
            c.create_text(x0 + 2, 10, text=label, anchor="w", fill=label_c, font=("Segoe UI", 7, "bold"))
            c.create_text(x0 + 2, 21, text=value, anchor="w", fill=value_c, font=("Segoe UI", 11, "bold"))
            gw = seg_w - 14
            self._round(c, x0 + 2, 30, x0 + 2 + gw, 33, 1, fill=track, outline="")
            fill = max(0, min(100, pct)) / 100 * gw
            if fill >= 3:
                self._round(c, x0 + 2, 30, x0 + 2 + fill, 33, 1, fill=color, outline="")

    def _draw(self):
        d = self.sampler.data
        c = self.canvas
        c.delete("all")
        if not d:
            c.config(height=40)
            self._round(c, 1, 1, WIDTH - 1, 39, 14, fill=BG, outline=EDGE)
            c.create_text(WIDTH / 2, 20, text="reading…", fill=MUTED, font=("Segoe UI", 10))
            self._place()
            return
        cpu, ram = d.get("cpu", 0), d.get("ram", 0)
        if self.folded:                          # slim: fits in the taskbar (36 px high)
            self._draw_slim(c, d)
            self._place()
            return
        c.config(width=WIDTH)
        rows = []
        tz = d.get("sys_temp")
        rows.append(("CPU", cpu, f"{cpu:.0f}%", level_color(cpu),
                     f"board {tz:.0f}°C" if tz is not None else ""))
        rows.append(("RAM", ram, f"{_gb(d.get('ram_used', 0))} / {_gb(d.get('ram_total', 0))} GB",
                     level_color(ram), f"{ram:.0f}%"))
        if d.get("gpu") is not None:
            rows.append(("GPU", d["gpu"], f"{d['gpu']:.0f}%", level_color(d["gpu"]),
                         f"{d.get('gpu_temp', 0):.0f}°C  {d.get('gpu_name', '')}"))
            vp = d["vram_used"] / d["vram_total"] * 100 if d.get("vram_total") else 0
            rows.append(("VRAM", vp, f"{_gb(d['vram_used'])} / {_gb(d['vram_total'])} GB", level_color(vp), f"{vp:.0f}%"))
        height = 34 + ROW * len(rows) + 52
        c.config(height=height)
        self._round(c, 1, 1, WIDTH - 1, height - 1, 16, fill=BG, outline=EDGE)
        c.create_oval(16, 15, 24, 23, fill=ACCENT, outline="")
        c.create_text(32, 19, text="SYSTEM", anchor="w", fill=TEXT, font=("Segoe UI", 10, "bold"))
        c.create_text(WIDTH - 16, 19, text=time.strftime("%I:%M %p"), anchor="e", fill=MUTED, font=("Segoe UI", 9))
        y = 36
        for label, pct, right, color, sub in rows:
            self._row(c, y, label, pct, right, color, sub)
            y += ROW
        # what the bots and the LDPlayers use
        bots, ld = d.get("bots", {}), d.get("ld", {})
        c.create_line(16, y + 2, WIDTH - 16, y + 2, fill=EDGE)
        for k, (label, g) in enumerate((("Bots", bots), ("LDPlayer", ld))):
            yy = y + 10 + k * 20
            c.create_text(16, yy + 8, text=label, anchor="w", fill=MUTED, font=("Segoe UI", 9, "bold"))
            c.create_text(WIDTH - 16, yy + 8, anchor="e", fill=TEXT, font=("Segoe UI", 10, "bold"),
                          text=f"{g.get('n', 0)} running   {_gb(g.get('ram', 0))} GB   {g.get('cpu', 0):.0f}% CPU")
        self._place()
