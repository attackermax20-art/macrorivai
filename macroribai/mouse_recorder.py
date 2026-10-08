"""Record an attack: your left-button presses, drags and releases over the game, with their timing.

Events use the same format the replay plays: {"time", "rx", "ry", "button", "pressed"} for a press / release and
{"time", "rx", "ry", "type": "move"} while the button is held (rx, ry relative to the game area).
"""
import ctypes
import ctypes.wintypes as W
import threading
import time

_u = ctypes.windll.user32
VK_LBUTTON, VK_ESCAPE = 0x01, 0x1B
SAMPLE = 0.012          # seconds between samples


class MouseRecorder:
    def __init__(self, region, ignore=None, on_escape=None):
        """region: game area [x, y, w, h]. ignore: (x, y, w, h) screen box that is never recorded (our own bar).
        on_escape(): called once when Esc is pressed."""
        self.region, self.ignore, self.on_escape = region, ignore, on_escape
        self.events = []
        self._stop = threading.Event()
        self._thread = None

    def start(self):
        self._thread = threading.Thread(target=self._run, daemon=True)
        self._thread.start()

    def stop(self):
        """Stop and return the events (a press that is still held is released at the end)."""
        self._stop.set()
        if self._thread:
            self._thread.join(1.0)
        return self.events

    def _rel(self, x, y):
        gx, gy, gw, gh = self.region
        return round(min(1.0, max(0.0, (x - gx) / gw)), 4), round(min(1.0, max(0.0, (y - gy) / gh)), 4)

    def _skip(self, x, y):
        if not self.ignore:
            return False
        ix, iy, iw, ih = self.ignore
        return ix <= x < ix + iw and iy <= y < iy + ih

    def _run(self):
        t0 = time.time()
        pt = W.POINT()
        down, last, esc_was = False, None, True
        while not self._stop.is_set():
            _u.GetCursorPos(ctypes.byref(pt))
            x, y = pt.x, pt.y
            now = time.time() - t0
            pressed = bool(_u.GetAsyncKeyState(VK_LBUTTON) & 0x8000) and not self._skip(x, y)
            esc = bool(_u.GetAsyncKeyState(VK_ESCAPE) & 0x8000)
            if esc and not esc_was and self.on_escape:
                self.on_escape()
            esc_was = esc
            rx, ry = self._rel(x, y)
            if pressed != down:
                self.events.append({"time": now, "rx": rx, "ry": ry, "button": "left", "pressed": pressed})
                down, last = pressed, (rx, ry)
            elif down and (rx, ry) != last:
                self.events.append({"time": now, "rx": rx, "ry": ry, "type": "move"})
                last = (rx, ry)
            time.sleep(SAMPLE)
        if down and last:                              # still held when stopped: let go
            self.events.append({"time": time.time() - t0, "rx": last[0], "ry": last[1], "button": "left",
                                "pressed": False})
