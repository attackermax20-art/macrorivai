"""Snipping overlay: freezes the screen, user drags a box inside the game area."""
import tkinter as tk

from PIL import ImageEnhance, ImageGrab, ImageTk

GREEN = "#00e05a"


class SnipOverlay(tk.Toplevel):
    def __init__(self, master, game_region, on_done, on_close=None):
        """on_done(pil_image, (x1, y1, x2, y2)) with screen px, clamped to the game area.
        on_close() runs whenever the overlay goes away (done or cancelled)."""
        super().__init__(master)
        self.on_done = on_done
        self.on_close = on_close
        self.region = game_region
        self.shot = ImageGrab.grab()  # caller hides our own windows first
        sw, sh = self.shot.size

        self.overrideredirect(True)
        self.attributes("-topmost", True)
        self.geometry(f"{sw}x{sh}+0+0")
        dim = ImageEnhance.Brightness(self.shot).enhance(0.45)
        self._bg = ImageTk.PhotoImage(dim)

        c = self.c = tk.Canvas(self, width=sw, height=sh, highlightthickness=0, cursor="crosshair")
        c.pack()
        c.create_image(0, 0, image=self._bg, anchor="nw")
        gx, gy, gw, gh = game_region
        c.create_rectangle(gx, gy, gx + gw, gy + gh, outline=GREEN, width=2, dash=(6, 4))
        c.create_text(sw // 2, 30, fill="white", font=("Segoe UI", 13, "bold"),
                      text="I-drag ang area na ii-snip (sa loob ng green na area) · Esc = cancel")
        self.start = None
        self.sel = None
        c.bind("<ButtonPress-1>", self._press)
        c.bind("<B1-Motion>", self._drag)
        c.bind("<ButtonRelease-1>", self._release)
        self.bind("<Escape>", lambda e: self.destroy())
        self.focus_force()

    def _clamp(self, x, y):
        gx, gy, gw, gh = self.region
        return min(max(x, gx), gx + gw), min(max(y, gy), gy + gh)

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
        box = self.sel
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
        self.shot = ImageGrab.grab()  # caller hides our own windows first
        sw, sh = self.shot.size

        self.overrideredirect(True)
        self.attributes("-topmost", True)
        self.geometry(f"{sw}x{sh}+0+0")
        self._img = ImageTk.PhotoImage(self.shot)
        c = self.c = tk.Canvas(self, width=sw, height=sh, highlightthickness=0, cursor="tcross")
        c.pack()
        c.create_image(0, 0, image=self._img, anchor="nw")
        gx, gy, gw, gh = game_region
        c.create_rectangle(gx, gy, gx + gw, gy + gh, outline=GREEN, width=2, dash=(6, 4))
        c.create_rectangle(sw // 2 - 330, 12, sw // 2 + 330, 48, fill="#1e1e1e", outline="")
        c.create_text(sw // 2, 30, fill="white", font=("Segoe UI", 12, "bold"),
                      text="I-click ang eksaktong pupuntahan ng click (sa loob ng green na area) · Esc = cancel")
        c.bind("<Motion>", self._move)
        c.bind("<ButtonRelease-1>", self._click)
        self.bind("<Escape>", lambda e: self.destroy())
        self.focus_force()

    def _inside(self, x, y):
        gx, gy, gw, gh = self.region
        return gx <= x <= gx + gw and gy <= y <= gy + gh

    def _move(self, e):
        c = self.c
        c.delete("cross")
        if not self._inside(e.x, e.y):
            return
        gx, gy, gw, gh = self.region
        col = GREEN
        c.create_line(e.x - 14, e.y, e.x - 3, e.y, fill=col, width=2, tags="cross")
        c.create_line(e.x + 3, e.y, e.x + 14, e.y, fill=col, width=2, tags="cross")
        c.create_line(e.x, e.y - 14, e.x, e.y - 3, fill=col, width=2, tags="cross")
        c.create_line(e.x, e.y + 3, e.x, e.y + 14, fill=col, width=2, tags="cross")
        txt = f"x {(e.x - gx) / gw:.3f}  y {(e.y - gy) / gh:.3f}"
        c.create_rectangle(e.x + 16, e.y + 14, e.x + 136, e.y + 34, fill="#1e1e1e", outline="", tags="cross")
        c.create_text(e.x + 22, e.y + 24, anchor="w", text=txt, fill=GREEN,
                      font=("Consolas", 10, "bold"), tags="cross")

    def _click(self, e):
        if not self._inside(e.x, e.y):
            return
        r = 30
        thumb = self.shot.crop((e.x - r, e.y - r, e.x + r, e.y + r))
        x, y = e.x, e.y
        self.destroy()
        self.on_done(x, y, thumb)

    def destroy(self):
        cb, self.on_close = self.on_close, None
        super().destroy()
        if cb:
            cb()
