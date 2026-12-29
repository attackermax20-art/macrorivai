"""Snipping overlay: freezes the screen, user drags a box inside the game area."""
import ctypes
import time
import tkinter as tk

from PIL import ImageEnhance, ImageGrab, ImageTk
from .chathead import _click_through
from .overlay import GameOnly

GREEN = "#00e05a"


def _virtual_desktop():
    """Return virtual screen (vx, vy, vw, vh) across all monitors."""
    try:
        u = ctypes.windll.user32
        vx = int(u.GetSystemMetrics(76) or 0)
        vy = int(u.GetSystemMetrics(77) or 0)
        vw = int(u.GetSystemMetrics(78) or 0)
        vh = int(u.GetSystemMetrics(79) or 0)
        return vx, vy, vw, vh
    except Exception:
        return 0, 0, 0, 0


def _grab_all_screens():
    """Capture all connected displays as one virtual-desktop image paired with (vx, vy)."""
    vx, vy, vw, vh = _virtual_desktop()
    try:
        shot = ImageGrab.grab(all_screens=True)
    except TypeError:
        shot = ImageGrab.grab()
        vx, vy = 0, 0
    sw, sh = shot.size
    return shot, vx, vy, (sw if vw <= 0 else sw), (sh if vh <= 0 else sh)


class SnipOverlay(tk.Toplevel):
    def __init__(self, master, game_region, on_done, on_close=None):
        """on_done(pil_image, (x1, y1, x2, y2)) with screen px, clamped to the game area.
        on_close() runs whenever the overlay goes away (done or cancelled)."""
        super().__init__(master)
        self.on_done = on_done
        self.on_close = on_close
        self.region = game_region
        self.shot, self._vx, self._vy, sw, sh = _grab_all_screens()  # caller hides our own windows first

        self.overrideredirect(True)
        self.attributes("-topmost", True)
        self.geometry(f"{sw}x{sh}+{self._vx}+{self._vy}")
        dim = ImageEnhance.Brightness(self.shot).enhance(0.45)
        self._bg = ImageTk.PhotoImage(dim)

        c = self.c = tk.Canvas(self, width=sw, height=sh, highlightthickness=0, cursor="crosshair")
        c.pack()
        c.create_image(0, 0, image=self._bg, anchor="nw")
        gx, gy, gw, gh = game_region
        rgx, rgy = gx - self._vx, gy - self._vy
        c.create_rectangle(rgx, rgy, rgx + gw, rgy + gh, outline=GREEN, width=2, dash=(6, 4))
        c.create_text(rgx + gw // 2, max(30, rgy - 20), fill="white", font=("Segoe UI", 13, "bold"),
                      text="Drag over the area to snip (inside the green area) · Esc = cancel")
        self.start = None
        self.sel = None
        c.bind("<ButtonPress-1>", self._press)
        c.bind("<B1-Motion>", self._drag)
        c.bind("<ButtonRelease-1>", self._release)
        self.bind("<Escape>", lambda e: self.destroy())
        self.focus_force()

    def _clamp(self, x, y):
        gx, gy, gw, gh = self.region
        rgx, rgy = gx - self._vx, gy - self._vy
        return min(max(x, rgx), rgx + gw), min(max(y, rgy), rgy + gh)

    def _press(self, e):
        self.start = self._clamp(e.x, e.y)

    def _drag(self, e):
        if not self.start:
            return
        x0, y0 = self.start
        x1, y1 = self._clamp(e.x, e.y)
        lx, rx, ty, by = min(x0, x1), max(x0, x1), min(y0, y1), max(y0, y1)
        self.c.delete("sel")
        # show the selected part un-dimmed, like the Windows snipping tool
        if rx - lx > 1 and by - ty > 1:
            crop = self.shot.crop((lx, ty, rx, by))
            self._crop_photo = ImageTk.PhotoImage(crop)
            self.c.create_image(lx, ty, image=self._crop_photo, anchor="nw", tags="sel")
        self.c.create_rectangle(lx, ty, rx, by, outline=GREEN, width=2, tags="sel")
        self.c.create_text(lx, by + 4, anchor="nw", fill=GREEN, font=("Segoe UI", 10, "bold"),
                           text=f"{rx - lx}x{by - ty}", tags="sel")
        self.sel = (lx, ty, rx, by)

    def _release(self, e):
        if not self.sel or self.sel[2] - self.sel[0] < 4 or self.sel[3] - self.sel[1] < 4:
            self.start, self.sel = None, None
            self.c.delete("sel")
            return
        img = self.shot.crop(self.sel)
        lx, ty, rx, by = self.sel
        box = (lx + self._vx, ty + self._vy, rx + self._vx, by + self._vy)
        self.destroy()
        self.on_done(img, box)

    def destroy(self):
        cb, self.on_close = self.on_close, None
        super().destroy()
        if cb:
            cb()


class PointOverlay(tk.Toplevel):
    """Freezes the screen; the user clicks the exact spot. Live crosshair + coords while moving."""

    def __init__(self, master, game_region, on_done, on_close=None):
        """on_done(x, y, thumb_pil) in screen px. on_close() runs whenever the overlay goes away."""
        super().__init__(master)
        self.on_done = on_done
        self.on_close = on_close
        self.region = game_region
        self.shot, self._vx, self._vy, sw, sh = _grab_all_screens()  # caller hides our own windows first

        self.overrideredirect(True)
        self.attributes("-topmost", True)
        self.geometry(f"{sw}x{sh}+{self._vx}+{self._vy}")
        self._img = ImageTk.PhotoImage(self.shot)
        c = self.c = tk.Canvas(self, width=sw, height=sh, highlightthickness=0, cursor="tcross")
        c.pack()
        c.create_image(0, 0, image=self._img, anchor="nw")
        gx, gy, gw, gh = game_region
        rgx, rgy = gx - self._vx, gy - self._vy
        c.create_rectangle(rgx, rgy, rgx + gw, rgy + gh, outline=GREEN, width=2, dash=(6, 4))
        cx = rgx + gw // 2
        c.create_rectangle(cx - 330, 12, cx + 330, 48, fill="#1e1e1e", outline="")
        c.create_text(cx, 30, fill="white", font=("Segoe UI", 12, "bold"),
                      text="Click the exact spot to save (inside the green area) · Esc = cancel")
        c.bind("<Motion>", self._move)
        c.bind("<ButtonRelease-1>", self._click)
        self.bind("<Escape>", lambda e: self.destroy())
        self.focus_force()

    def _inside(self, x, y):
        gx, gy, gw, gh = self.region
        rgx, rgy = gx - self._vx, gy - self._vy
        return rgx <= x <= rgx + gw and rgy <= y <= rgy + gh

    def _move(self, e):
        c = self.c
        c.delete("cross")
        if not self._inside(e.x, e.y):
            return
        gx, gy, gw, gh = self.region
        rgx, rgy = gx - self._vx, gy - self._vy
        col = GREEN
        c.create_line(e.x - 14, e.y, e.x - 3, e.y, fill=col, width=2, tags="cross")
        c.create_line(e.x + 3, e.y, e.x + 14, e.y, fill=col, width=2, tags="cross")
        c.create_line(e.x, e.y - 14, e.x, e.y - 3, fill=col, width=2, tags="cross")
        c.create_line(e.x, e.y + 3, e.x, e.y + 14, fill=col, width=2, tags="cross")
        txt = f"x {(e.x - rgx) / gw:.3f}  y {(e.y - rgy) / gh:.3f}"
        c.create_rectangle(e.x + 16, e.y + 14, e.x + 136, e.y + 34, fill="#1e1e1e", outline="", tags="cross")
        c.create_text(e.x + 22, e.y + 24, anchor="w", text=txt, fill=GREEN,
                      font=("Consolas", 10, "bold"), tags="cross")

    def _click(self, e):
        if not self._inside(e.x, e.y):
            return
        r = 30
        thumb = self.shot.crop((e.x - r, e.y - r, e.x + r, e.y + r))
        x, y = e.x + self._vx, e.y + self._vy
        self.destroy()
        self.on_done(x, y, thumb)

    def destroy(self):
        cb, self.on_close = self.on_close, None
        super().destroy()
        if cb:
            cb()


class PathOverlay(tk.Toplevel):
    """Freezes the screen; the user drags a path (e.g. where to lay down troops). Esc = cancel."""

    def __init__(self, master, game_region, on_done, on_close=None):
        """on_done([(x, y), ...]) screen px, inside the game area. on_close() runs whenever it closes."""
        super().__init__(master)
        self.on_done = on_done
        self.on_close = on_close
        self.region = game_region
        self.shot, self._vx, self._vy, sw, sh = _grab_all_screens()
        self.overrideredirect(True)
        self.attributes("-topmost", True)
        self.geometry(f"{sw}x{sh}+{self._vx}+{self._vy}")
        self._img = ImageTk.PhotoImage(self.shot)
        c = self.c = tk.Canvas(self, width=sw, height=sh, highlightthickness=0, cursor="tcross")
        c.pack()
        c.create_image(0, 0, image=self._img, anchor="nw")
        gx, gy, gw, gh = game_region
        rgx, rgy = gx - self._vx, gy - self._vy
        c.create_rectangle(rgx, rgy, rgx + gw, rgy + gh, outline=GREEN, width=2, dash=(6, 4))
        cx = rgx + gw // 2
        c.create_rectangle(cx - 330, 12, cx + 330, 48, fill="#1e1e1e", outline="")
        c.create_text(cx, 30, fill="white", font=("Segoe UI", 12, "bold"),
                      text="Drag the path where troops should be laid down · Esc = cancel")
        self.pts = []
        c.bind("<ButtonPress-1>", self._press)
        c.bind("<B1-Motion>", self._move)
        c.bind("<ButtonRelease-1>", self._release)
        self.bind("<Escape>", lambda e: self.destroy())
        self.focus_force()

    def _clamp(self, x, y):
        gx, gy, gw, gh = self.region
        rgx, rgy = gx - self._vx, gy - self._vy
        return min(max(x, rgx), rgx + gw), min(max(y, rgy), rgy + gh)

    def _press(self, e):
        self.pts = [self._clamp(e.x, e.y)]
        self.c.delete("path")

    def _move(self, e):
        if not self.pts:
            return
        p = self._clamp(e.x, e.y)
        if abs(p[0] - self.pts[-1][0]) + abs(p[1] - self.pts[-1][1]) >= 4:
            self.c.create_line(*self.pts[-1], *p, fill=GREEN, width=4, capstyle="round", tags="path")
            self.pts.append(p)

    def _release(self, e):
        if len(self.pts) < 2:
            self.pts = []
            return
        pts = [(x + self._vx, y + self._vy) for x, y in self.pts]
        self.destroy()
        self.on_done(pts)

    def destroy(self):
        cb, self.on_close = self.on_close, None
        super().destroy()
        if cb:
            cb()


class MultiPointOverlay(tk.Toplevel):
    """Freeze the screen and record many independent deployment points."""

    def __init__(self, master, game_region, on_done, on_close=None):
        super().__init__(master)
        self.on_done = on_done
        self.on_close = on_close
        self.region = game_region
        self.points = []
        self.shot, self._vx, self._vy, sw, sh = _grab_all_screens()
        self.overrideredirect(True)
        self.attributes("-topmost", True)
        self.geometry(f"{sw}x{sh}+{self._vx}+{self._vy}")
        self._img = ImageTk.PhotoImage(self.shot)
        self.c = tk.Canvas(self, width=sw, height=sh, highlightthickness=0, cursor="crosshair")
        self.c.pack()
        self.c.create_image(0, 0, image=self._img, anchor="nw")
        gx, gy, gw, gh = game_region
        rgx, rgy = gx - self._vx, gy - self._vy
        self.c.create_rectangle(rgx, rgy, rgx + gw, rgy + gh, outline=GREEN, width=2, dash=(6, 4))
        self.c.bind("<Button-1>", self._add)
        self.c.bind("<Button-3>", lambda _e: self._undo())
        if getattr(self, "_game_frame", None) is not None and gw > 0 and gh > 0:
            pasted = self._game_frame if self._game_frame.size == (gw, gh) else self._game_frame.resize((gw, gh))
            self.shot.paste(pasted, (rgx, rgy))
            self._img = ImageTk.PhotoImage(self.shot)
            self.c.create_image(0, 0, image=self._img, anchor="nw")
            self.c.create_rectangle(rgx, rgy, rgx + gw, rgy + gh, outline=GREEN, width=2, dash=(6, 4))

        bar = tk.Frame(self, bg="#1e1e1e", padx=8, pady=6)
        bar.place(relx=0.5, y=10, anchor="n")
        tk.Label(bar, text=getattr(self, "_banner", None) or "Click many deploy spots · right-click/Backspace = undo",
                 bg="#1e1e1e", fg="white", font=("Segoe UI", 11, "bold")).pack(side="left", padx=(0, 10))
        tk.Button(bar, text=getattr(self, "_save_label", "Save points"), bg=GREEN, fg="black", command=self._save).pack(side="left", padx=2)
        tk.Button(bar, text="Undo", command=self._undo).pack(side="left", padx=2)
        tk.Button(bar, text="Cancel", command=self.destroy).pack(side="left", padx=2)
        self.bind("<Return>", lambda _e: self._save())
        self.bind("<BackSpace>", lambda _e: self._undo())
        self.bind("<Escape>", lambda _e: self.destroy())
        self.focus_force()

    def _inside(self, x, y):
        gx, gy, gw, gh = self.region
        rgx, rgy = gx - self._vx, gy - self._vy
        return rgx <= x <= rgx + gw and rgy <= y <= rgy + gh

    def _add(self, event):
        if self._inside(event.x, event.y):
            self.points.append((event.x, event.y))
            self._draw()

    def _undo(self):
        if self.points:
            self.points.pop()
            self._draw()

    def _draw(self):
        self.c.delete("deploy_point")
        if getattr(self, "_connect_line", False) and len(self.points) >= 2:
            self.c.create_line(*[v for pt in self.points for v in pt], fill=GREEN, width=2,
                               dash=(6, 4), tags="deploy_point")
        for index, (x, y) in enumerate(self.points, 1):
            self.c.create_oval(x - 10, y - 10, x + 10, y + 10, fill=GREEN, outline="black", width=2,
                               tags="deploy_point")
            self.c.create_text(x, y, text=str(index), fill="black", font=("Segoe UI", 9, "bold"),
                               tags="deploy_point")

    def _save(self):
        if not self.points:
            return
        points = [(x + self._vx, y + self._vy) for x, y in self.points]
        callback = self.on_done
        self.on_done = None
        # Deliver saved points before destroy()/on_close() so waiters never misread Save as Cancel.
        self.withdraw()
        callback(points)
        self.destroy()

    def destroy(self):
        callback, self.on_close = self.on_close, None
        super().destroy()
        if callback:
            callback()


class CalibrationOverlay(MultiPointOverlay):
    """Per-base perimeter calibration overlay showing the live red line and connected drop path."""

    def __init__(self, master, game_region, on_done, on_close=None, *,
                 banner=None, save_label="Save & End Battle", game_frame=None):
        self._banner = banner
        self._save_label = save_label
        self._connect_line = True
        self._game_frame = game_frame
        super().__init__(master, game_region, on_done, on_close=on_close)


class FlashPath(tk.Toplevel):
    """Briefly draws a path on the screen (Preview)."""

    def __init__(self, master, pts, ms=2000):
        super().__init__(master)
        key = "#010203"
        self.overrideredirect(True)
        self.attributes("-topmost", True)
        self.config(bg=key)
        self.attributes("-transparentcolor", key)
        xs, ys = [p[0] for p in pts], [p[1] for p in pts]
        pad = 10
        x0, y0 = min(xs) - pad, min(ys) - pad
        w, h = max(xs) - x0 + pad, max(ys) - y0 + pad
        self.geometry(f"{w}x{h}+{x0}+{y0}")
        c = tk.Canvas(self, bg=key, highlightthickness=0, width=w, height=h)
        c.pack()
        c.create_line(*[v for p in pts for v in (p[0] - x0, p[1] - y0)], fill=GREEN, width=5, capstyle="round")
        c.create_oval(pts[0][0] - x0 - 6, pts[0][1] - y0 - 6, pts[0][0] - x0 + 6, pts[0][1] - y0 + 6, fill=GREEN)
        self.after(ms, self.destroy)


class AttackTraceOverlay(GameOnly, tk.Toplevel):
    """Live click-through green trace for a debug attack replay."""

    def __init__(self, master, region):
        super().__init__(master)
        self.region = region
        self.last = None
        self.overrideredirect(True)
        self.attributes("-topmost", True)
        self.config(bg=GREEN)
        self.attributes("-transparentcolor", GREEN)
        x, y, w, h = region
        self.geometry(f"{w}x{h}+{x}+{y}")
        self.c = tk.Canvas(self, bg=GREEN, highlightthickness=0, width=w, height=h)
        self.c.pack()
        self.update_idletasks()
        _click_through(self)
        self.withdraw()
        self.present([(x + 4, y + 4), (x + w - 4, y + h - 4), (x + w / 2, y + h / 2)])

    def mark(self, kind, pos):
        x, y = pos[0] - self.region[0], pos[1] - self.region[1]
        if kind == "down":
            self.last = (x, y)
            r = 7
            self.c.create_oval(x - r, y - r, x + r, y + r, outline="#00ff66", width=4)
        elif kind == "move" and self.last is not None:
            self.c.create_line(*self.last, x, y, fill="#00ff66", width=4, capstyle="round")
            self.last = (x, y)
        elif kind == "up":
            if self.last is not None and self.last != (x, y):
                self.c.create_line(*self.last, x, y, fill="#00ff66", width=4, capstyle="round")
            self.last = None

    def finish(self, ms=4000):
        self._until = time.time() + ms / 1000

    def _expired(self):
        self.destroy()
