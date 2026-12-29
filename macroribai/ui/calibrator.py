"""Wall Table Grid Calibrator.

Shows an emulator screenshot; the user drags the table box, the row divider and the
green Name|Price split. "Test Scan" OCRs every cell so the grid can be checked before saving.
"""
import queue
import threading
import tkinter as tk
from tkinter import filedialog, messagebox

import cv2
from PIL import Image, ImageTk

from .. import config, detect, grid, vision
from ..adb import Adb, AdbError

HANDLE = 8  # px (canvas) grab tolerance


class GridCalibrator(tk.Toplevel):
    def __init__(self, master=None, on_saved=None):
        super().__init__(master)
        self.title("Wall Table Grid Calibrator")
        self.on_saved = on_saved
        self.g = grid.normalize(config.get("wall_grid"))
        self.img = None          # BGR emulator-sized image
        self.scale = 1.0         # canvas px per emulator px
        self.drag = None         # (mode, start_x, start_y, grid_snapshot)
        self.results = queue.Queue()
        self.scan_rows = {}      # row -> (name, price)

        self._build_ui()
        self.after(50, self.refresh_screenshot)
        self.after(100, self._poll_results)

    # ---------- UI ----------
    def _build_ui(self):
        bar = tk.Frame(self)
        bar.pack(side="top", fill="x", padx=6, pady=4)
        tk.Button(bar, text="📷 Refresh (ADB)", command=self.refresh_screenshot).pack(side="left")
        tk.Button(bar, text="📂 Load image", command=self.load_image).pack(side="left", padx=4)
        tk.Label(bar, text="Rows:").pack(side="left", padx=(12, 2))
        self.rows_var = tk.IntVar(value=self.g["rows"])
        tk.Spinbox(bar, from_=1, to=12, width=4, textvariable=self.rows_var,
                   command=self._rows_changed).pack(side="left")
        self.rows_var.trace_add("write", lambda *_: self._rows_changed())
        tk.Button(bar, text="🔍 Test Scan", command=self.test_scan).pack(side="left", padx=12)
        tk.Button(bar, text="💾 Save", command=self.save).pack(side="right")
        tk.Button(bar, text="Cancel", command=self.destroy).pack(side="right", padx=4)

        self.canvas = tk.Canvas(self, bg="#222", highlightthickness=0, cursor="crosshair")
        self.canvas.pack(side="top")
        self.canvas.bind("<ButtonPress-1>", self._on_press)
        self.canvas.bind("<B1-Motion>", self._on_drag)
        self.canvas.bind("<ButtonRelease-1>", lambda e: setattr(self, "drag", None))
        self.canvas.bind("<Motion>", self._on_hover)

        self.status = tk.Label(self, anchor="w", justify="left", font=("Consolas", 9))
        self.status.pack(side="top", fill="x", padx=6, pady=4)

    # ---------- image sources ----------
    def refresh_screenshot(self):
        self.status.config(text="Refreshing ADB screenshot...")

        def work():
            try:
                img = Adb().screenshot()
                self.results.put(("screenshot", img, None))
            except AdbError as e:
                self.results.put(("adb_err", str(e), None))

        threading.Thread(target=work, daemon=True).start()

    def load_image(self):
        path = filedialog.askopenfilename(parent=self, filetypes=[("Images", "*.png *.jpg *.jpeg *.bmp")])
        if path:
            img = detect.imread_unicode(path)
            if img is None:
                messagebox.showerror("Load image", "Could not read the image.", parent=self)
                return
            self._set_image(img)

    def _set_image(self, img):
        if img is None:
            img = self._blank()
        self.img = img
        h, w = img.shape[:2]
        max_w = self.winfo_screenwidth() - 80
        max_h = self.winfo_screenheight() - 180
        self.scale = min(1.0, max_w / w, max_h / h)
        self.canvas.config(width=int(w * self.scale), height=int(h * self.scale))
        rgb = cv2.cvtColor(img, cv2.COLOR_BGR2RGB)
        pil = Image.fromarray(rgb).resize((int(w * self.scale), int(h * self.scale)))
        self._photo = ImageTk.PhotoImage(pil)
        self.scan_rows.clear()
        self.redraw()

    def _blank(self):
        import numpy as np
        return np.full((config.get("screen_h"), config.get("screen_w"), 3), 40, np.uint8)

    # ---------- drawing ----------
    def _c(self, v):
        return v * self.scale

    def redraw(self):
        c, g = self.canvas, self.g
        c.delete("all")
        c.create_image(0, 0, image=self._photo, anchor="nw")
        x1, y1 = self._c(g["x"]), self._c(g["y"])
        x2, y2 = self._c(g["x"] + g["w"]), self._c(g["y"] + g["h"])
        c.create_rectangle(x1, y1, x2, y2, outline="#ffd400", width=2)
        for cell in grid.cells(g)[1:]:
            yy = self._c(cell["name"][1])
            first = cell["row"] == 1  # the draggable divider
            c.create_line(x1, yy, x2, yy, fill="#ff8c00" if first else "#ffd400",
                          width=3 if first else 1, dash=() if first else (4, 3))
        sx = self._c(grid.split_x(g))
        c.create_line(sx, y1, sx, y2, fill="#00e05a", width=3)
        for cell in grid.cells(g):
            txt = self.scan_rows.get(cell["row"])
            if txt:
                nx, ny = self._c(cell["name"][0]) + 4, self._c(cell["name"][1]) + 2
                c.create_text(nx, ny, anchor="nw", text=f"{txt[0]}  |  {txt[1]}",
                              fill="#00ffff", font=("Consolas", 9, "bold"))
        self._update_status()

    def _update_status(self):
        g = self.g
        self.status.config(text=(
            f"x={g['x']} y={g['y']} w={g['w']} h={g['h']} rows={g['rows']} "
            f"row_h={grid.row_height(g):.1f}px split={g['split_pct']:.2f}\n"
            "Drag: loob=ilipat · gilid/kanto=resize · orange line=row height · green line=hati"))

    # ---------- hit testing / dragging ----------
    def _hit(self, ex, ey):
        g, s = self.g, HANDLE
        x1, y1 = self._c(g["x"]), self._c(g["y"])
        x2, y2 = self._c(g["x"] + g["w"]), self._c(g["y"] + g["h"])
        inside_y = y1 - s <= ey <= y2 + s
        inside_x = x1 - s <= ex <= x2 + s
        if not (inside_x and inside_y):
            return None
        if abs(ex - self._c(grid.split_x(g))) <= s and y1 < ey < y2:
            return "split"
        if g["rows"] > 1 and abs(ey - self._c(g["y"] + grid.row_height(g))) <= s and x1 < ex < x2:
            return "row"
        edge = ""
        if abs(ey - y1) <= s:
            edge += "n"
        elif abs(ey - y2) <= s:
            edge += "s"
        if abs(ex - x1) <= s:
            edge += "w"
        elif abs(ex - x2) <= s:
            edge += "e"
        return edge or "move"

    _CURSORS = {"move": "fleur", "split": "sb_h_double_arrow", "row": "sb_v_double_arrow",
                "n": "sb_v_double_arrow", "s": "sb_v_double_arrow", "e": "sb_h_double_arrow",
                "w": "sb_h_double_arrow", "nw": "size_nw_se", "se": "size_nw_se",
                "ne": "size_ne_sw", "sw": "size_ne_sw"}

    def _on_hover(self, e):
        if not self.drag:
            self.canvas.config(cursor=self._CURSORS.get(self._hit(e.x, e.y), "crosshair"))

    def _on_press(self, e):
        mode = self._hit(e.x, e.y)
        self.drag = (mode, e.x, e.y, dict(self.g)) if mode else None

    def _on_drag(self, e):
        if not self.drag:
            return
        mode, sx, sy, g0 = self.drag
        dx, dy = (e.x - sx) / self.scale, (e.y - sy) / self.scale
        g = dict(g0)
        if mode == "move":
            g["x"], g["y"] = g0["x"] + dx, g0["y"] + dy
        elif mode == "split":
            g["split_pct"] = (g0["x"] + g0["w"] * g0["split_pct"] + dx - g0["x"]) / g0["w"]
        elif mode == "row":
            new_rh = max(8, g0["h"] / g0["rows"] + dy)
            g["h"] = new_rh * g0["rows"]
        else:
            if "n" in mode:
                g["y"], g["h"] = g0["y"] + dy, g0["h"] - dy
            if "s" in mode:
                g["h"] = g0["h"] + dy
            if "w" in mode:
                g["x"], g["w"] = g0["x"] + dx, g0["w"] - dx
            if "e" in mode:
                g["w"] = g0["w"] + dx
        self.g = grid.normalize(g)
        self.scan_rows.clear()
        self.redraw()

    def _rows_changed(self):
        try:
            rows = int(self.rows_var.get())
        except (tk.TclError, ValueError):
            return
        if rows != self.g["rows"] and 1 <= rows <= 12:
            self.g = grid.normalize(dict(self.g, rows=rows))
            self.scan_rows.clear()
            self.redraw()

    # ---------- OCR test ----------
    def test_scan(self):
        if self.img is None:
            return
        img, cells = self.img.copy(), grid.cells(self.g)
        self.status.config(text="Scanning... (first scan is slow while OCR loads)")

        def work():
            try:
                for cell in cells:
                    name = vision.read_text(grid.crop(img, cell["name"]))
                    price = vision.read_number(grid.crop(img, cell["price"]))
                    self.results.put((cell["row"], name or "—", f"{price:,}" if price else "—"))
                self.results.put(("done", None, None))
            except Exception as ex:  # surface OCR errors in the UI instead of dying silently
                self.results.put(("error", str(ex), None))

        threading.Thread(target=work, daemon=True).start()

    def _poll_results(self):
        # Worker thread never touches tkinter; results come through the queue.
        try:
            while True:
                row, a, b = self.results.get_nowait()
                if row == "screenshot":
                    self._set_image(a)
                elif row == "adb_err":
                    self._set_image(None)
                    self.status.config(text=f"ADB error: {a}\nOpen LDPlayer, or use 'Load image'.")
                elif row == "done":
                    self._update_status()
                elif row == "error":
                    self.status.config(text=f"OCR error: {a}")
                else:
                    self.scan_rows[row] = (a, b)
                    self.redraw()
        except queue.Empty:
            pass
        except tk.TclError:
            return
        try:
            if self.winfo_exists():
                self.after(100, self._poll_results)
        except tk.TclError:
            pass

    # ---------- save ----------
    def save(self):
        config.update(wall_grid=self.g)
        if self.on_saved:
            self.on_saved(self.g)
        messagebox.showinfo("Saved", "Wall grid saved.", parent=self)
        self.destroy()


if __name__ == "__main__":
    root = tk.Tk()
    root.withdraw()
    win = GridCalibrator(root)
    win.protocol("WM_DELETE_WINDOW", root.destroy)
    win.bind("<Destroy>", lambda e: root.destroy() if e.widget is win else None)
    root.mainloop()
