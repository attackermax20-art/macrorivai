"""Macroribai launcher window."""
import ctypes
import tkinter as tk

try:  # keep tkinter pixels == real pixels on scaled displays
    ctypes.windll.shcore.SetProcessDpiAwareness(2)
except (AttributeError, OSError):
    pass

from macroribai.adb import Adb  # noqa: E402
from macroribai.ui.calibrator import GridCalibrator  # noqa: E402


class App(tk.Tk):
    def __init__(self):
        super().__init__()
        self.title("Macroribai")
        self.resizable(False, False)
        pad = {"padx": 12, "pady": 4, "sticky": "ew"}
        tk.Label(self, text="Macroribai", font=("Segoe UI", 16, "bold")).grid(row=0, column=0, pady=(12, 4))
        self.adb_label = tk.Label(self, text="ADB: checking...", font=("Segoe UI", 9))
        self.adb_label.grid(row=1, column=0, **pad)
        tk.Button(self, text="🔄 Check ADB", command=self.check_adb).grid(row=2, column=0, **pad)
        tk.Button(self, text="🧱 Wall Table Grid Calibrator",
                  command=lambda: GridCalibrator(self)).grid(row=3, column=0, **pad)
        tk.Label(self, text="(Start Bot — susunod)", fg="gray").grid(row=4, column=0, pady=(4, 12))
        self.after(200, self.check_adb)

    def check_adb(self):
        ok = Adb().is_connected()
        self.adb_label.config(text="ADB: connected ✅" if ok else "ADB: not connected ❌ (buksan ang LDPlayer)",
                              fg="green" if ok else "red")


if __name__ == "__main__":
    App().mainloop()
