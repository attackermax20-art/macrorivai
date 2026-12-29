"""Small bar shown while an attack is being recorded: 3-2-1 countdown, then a red REC timer.
Esc or the Save button finishes, Cancel throws the recording away."""
import time
import tkinter as tk

from ..mouse_recorder import MouseRecorder

BG, FG, RED, GREEN = "#1f2937", "#ffffff", "#ff4d4f", "#12b8b8"


class RecordBar(tk.Toplevel):
    def __init__(self, master, region, on_done):
        """on_done(events or None): events when saved, None when cancelled."""
        super().__init__(master)
        self.region, self.on_done = region, on_done
        self.overrideredirect(True)
        self.attributes("-topmost", True)
        self.config(bg=BG)
        w, h = 400, 46
        self.geometry(f"{w}x{h}+{(self.winfo_screenwidth() - w) // 2}+8")
        self.label = tk.Label(self, text="", bg=BG, fg=FG, font=("Segoe UI", 11, "bold"), anchor="w")
        self.label.pack(side="left", padx=(14, 6), fill="x", expand=True)
        for text, color, cmd in (("Cancel", "#4b5563", self.cancel), ("Save", GREEN, self.save)):
            tk.Button(self, text=text, command=cmd, bg=color, fg=FG, activebackground=color, activeforeground=FG,
                      relief="flat", bd=0, font=("Segoe UI", 10, "bold"), padx=12, pady=4,
                      cursor="hand2").pack(side="right", padx=(0, 8), pady=8)
        self.update_idletasks()
        self._box = (self.winfo_x(), self.winfo_y(), self.winfo_width(), self.winfo_height())
        self._rec = None
        self._finished = False
        self._esc = False
        self._job = None
        self.protocol("WM_DELETE_WINDOW", self.cancel)
        self._countdown(3)

    def _countdown(self, n):
        if self._finished:
            return
        try:
            if not self.winfo_exists():
                return
        except tk.TclError:
            return
        if n:
            self.label.config(text=f"Get ready…  {n}    (open the game)", fg=FG)
            self._job = self.after(1000, lambda: self._countdown(n - 1))
            return
        self._t0 = time.time()
        self._rec = MouseRecorder(self.region, ignore=self._box, on_escape=lambda: setattr(self, "_esc", True))
        self._rec.start()
        self._tick()

    def _tick(self):
        if self._finished:
            return
        try:
            if not self.winfo_exists():
                return
        except tk.TclError:
            return
        if self._esc:
            self.save()
            return
        s = int(time.time() - self._t0)
        self.label.config(text=f"●  REC  {s // 60:02d}:{s % 60:02d}     Esc = save", fg=RED)
        self._job = self.after(200, self._tick)

    def _finish(self, keep):
        if self._finished:
            return
        self._finished = True
        if self._job is not None:
            try:
                self.after_cancel(self._job)
            except tk.TclError:
                pass
            self._job = None
        events = self._rec.stop() if self._rec else []
        try:
            if self.winfo_exists():
                self.destroy()
        except tk.TclError:
            pass
        self.on_done(events if keep else None)

    def save(self):
        self._finish(True)

    def cancel(self):
        self._finish(False)
