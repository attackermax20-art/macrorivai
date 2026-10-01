"""Floating chat-head: a round bubble that stays on top. Click = expand round buttons toward the
screen center (left when the bubble is on the right half, right when on the left half).
Drag the bubble to move it."""
import tkinter as tk

KEY = "#010203"          # transparent color (window background that becomes see-through)
BUBBLE = 44              # main bubble diameter
BTN = 34                 # action button diameter
GAP = 6
PAD = 4                  # margin so circle edges are not clipped


class ChatHead(tk.Tk):
    def __init__(self, buttons):
        """buttons: list of (icon, tooltip, callback). Shown right-to-left, nearest first."""
        super().__init__()
        self.buttons = buttons
        self.expanded = False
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
        self.canvas.bind("<Leave>", lambda e: self._hover(None))

        self.h = BUBBLE + 2 * PAD
        self._cx = self.winfo_screenwidth() - 20 - BUBBLE / 2   # bubble center x on screen (fixed)
        self._open_left = True
        self._top = int(self.winfo_screenheight() * 0.4)
        self._hovered = None
        self._render()

    # ---------- layout ----------
    def _width(self):
        n = len(self.buttons) if self.expanded else 0
        return BUBBLE + 2 * PAD + n * (BTN + GAP)

    def _render(self):
        w = self._width()
        self.canvas.config(width=w, height=self.h)
        self.geometry(f"{w}x{self.h}+{self._win_x()}+{self._top}")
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
        if self.expanded and not self._open_left:
            return PAD + BUBBLE / 2, self.h / 2
        return self._width() - PAD - BUBBLE / 2, self.h / 2

    def _draw(self):
        c = self.canvas
        c.delete("all")
        if self.expanded:
            for i, ((x, y), (icon, _tip, _cb)) in enumerate(zip(self._btn_centers(), self.buttons)):
                r = BTN / 2
                fill = "#3a3f4b" if self._hovered == i else "#262a33"
                c.create_oval(x - r, y - r, x + r, y + r, fill=fill, outline="#5b6270", width=2)
                c.create_text(x, y, text=icon, fill="white", font=("Segoe UI Emoji", 12))
        x, y = self._bubble_center()
        r = BUBBLE / 2
        c.create_oval(x - r, y - r, x + r, y + r, fill="#e8a317", outline="#fff3c4", width=2)
        c.create_text(x, y, text="✕" if self.expanded else "M", fill="#2b1a00",
                      font=("Segoe UI", 15, "bold"))

    # ---------- hit testing ----------
    def _hit(self, ex, ey):
        bx, by = self._bubble_center()
        if (ex - bx) ** 2 + (ey - by) ** 2 <= (BUBBLE / 2) ** 2:
            return "bubble"
        if self.expanded:
            for i, (x, y) in enumerate(self._btn_centers()):
                if (ex - x) ** 2 + (ey - y) ** 2 <= (BTN / 2) ** 2:
                    return i
        return None

    def _hover(self, idx):
        if idx != self._hovered:
            self._hovered = idx
            self._draw()

    def _on_motion(self, e):
        hit = self._hit(e.x, e.y)
        self._hover(hit if isinstance(hit, int) else None)
        self.canvas.config(cursor="hand2" if hit is not None else "")

    # ---------- click vs drag ----------
    def _on_press(self, e):
        self._press = (e.x_root, e.y_root, self._cx, self._top, self._hit(e.x, e.y), False)

    def _on_drag(self, e):
        if not self._press or self._press[4] != "bubble":
            return
        sx, sy, r0, t0, hit, _ = self._press
        dx, dy = e.x_root - sx, e.y_root - sy
        if abs(dx) + abs(dy) > 4:
            self._press = (sx, sy, r0, t0, hit, True)
        if self._press[5]:
            self._cx, self._top = r0 + dx, t0 + dy
            self.geometry(f"+{self._win_x()}+{self._top}")

    def _on_release(self, e):
        if not self._press:
            return
        _, _, _, _, hit, dragged = self._press
        self._press = None
        if dragged:
            return
        if hit == "bubble":
            self.expanded = not self.expanded
            if self.expanded:
                self._open_left = self._cx > self.winfo_screenwidth() / 2
            self._render()
        elif isinstance(hit, int) and hit == self._hit(e.x, e.y):
            self.buttons[hit][2]()
