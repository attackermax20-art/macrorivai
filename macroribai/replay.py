"""Play a recorded attack: mouse presses, drags and wheel events with their original timing.

Event coords (rx, ry) are relative to the game area, so they map onto the current window.
Stop ends playback at once; Pause lifts any held button and the clock waits, Resume presses
it again where it was and carries on.
"""
import ctypes
import ctypes.wintypes as W
import time

from . import config, device, log

_u = ctypes.windll.user32
_DOWN = {"left": 0x0002, "right": 0x0008, "middle": 0x0020}
_UP = {"left": 0x0004, "right": 0x0010, "middle": 0x0040}
_WHEEL, _VK_CONTROL, _KEYUP = 0x0800, 0x11, 0x0002
LEAD_IN = 0.3   # skip the human pause before the first event, keep a small lead-in


class Stopped(Exception):
    pass


def emergency_pressed():
    """Shift+Esc held right now (checked directly, so it works even mid-attack)."""
    return bool(_u.GetAsyncKeyState(0x10) & 0x8000) and bool(_u.GetAsyncKeyState(0x1B) & 0x8000)


def _to_screen(ev, region):
    gx, gy, gw, gh = region
    rx = min(1.0, max(0.0, float(ev.get("rx", 0))))
    ry = min(1.0, max(0.0, float(ev.get("ry", 0))))
    return min(gx + gw - 1, int(gx + rx * gw)), min(gy + gh - 1, int(gy + ry * gh))


class _MouseInput:
    """The real mouse: the cursor moves over the LDPlayer window."""

    def start(self):
        self.old = W.POINT()
        _u.GetCursorPos(ctypes.byref(self.old))

    def move(self, pos):
        _u.SetCursorPos(*pos)

    def down(self, btn, pos):
        _u.mouse_event(_DOWN[btn], 0, 0, 0, 0)

    def up(self, btn):
        _u.mouse_event(_UP[btn], 0, 0, 0, 0)

    def wheel(self, ctrl, delta):
        if ctrl:
            _u.keybd_event(_VK_CONTROL, 0, 0, 0)
        try:
            _u.mouse_event(_WHEEL, 0, 0, ctypes.c_uint32(delta & 0xFFFFFFFF).value, 0)
        finally:
            if ctrl:
                _u.keybd_event(_VK_CONTROL, 0, _KEYUP, 0)

    def finish(self):
        _u.SetCursorPos(self.old.x, self.old.y)


class _TouchInput:
    """Background mode: the left button is a finger on the emulator's touch screen (ADB)."""

    def start(self):
        self.touching = False

    def move(self, pos):
        if self.touching:
            device.touch_move(*pos)

    def down(self, btn, pos):
        if btn == "left" and not self.touching:
            device.touch_down(*pos)
            self.touching = True

    def up(self, btn):
        if btn == "left" and self.touching:
            device.touch_up()
            self.touching = False

    def wheel(self, ctrl, delta):
        if ctrl:
            device.zoom_wheel(delta / 120)         # notches

    def finish(self):
        self.up("left")


def play(events, stop, pause=None, event=None):
    """Blocks until done. Raises Stopped if `stop` is set. Never leaves a button held down.

    event: optional EventHook (e.g. 'Pick a Reward'); None = plain replay, exactly as before.
    When its popup shows up, the replay pauses, the hook handles it, then the replay goes on."""
    region = config.get("game_region")
    if not region:
        raise ValueError("missing: Area Screen")
    if not events:
        return
    held = set()
    inp = _TouchInput() if device.on() else _MouseInput()
    inp.start()
    start = time.time()
    t0 = events[0]["time"] - LEAD_IN
    pos = (0, 0)
    try:
        for ev in events:
            target = start + max(0.0, ev["time"] - t0)
            while True:
                if emergency_pressed():
                    stop.set()
                if stop.is_set():
                    raise Stopped
                if pause is not None and pause.is_set():
                    paused_at = time.time()
                    for b in held:                      # don't keep dragging troops while paused
                        inp.up(b)
                    log.log("Paused")
                    while pause.is_set():
                        if emergency_pressed():
                            stop.set()
                        if stop.is_set():
                            raise Stopped
                        time.sleep(0.05)
                    log.log("Resumed")
                    inp.move(pos)
                    for b in held:
                        inp.down(b, pos)
                    shift = time.time() - paused_at     # the timeline waits while paused
                    start += shift
                    target += shift
                if event is not None and event.visible():
                    paused_at = time.time()
                    for b in held:                      # don't drag troops onto the popup
                        inp.up(b)
                    event.handle()
                    inp.move(pos)
                    for b in held:
                        inp.down(b, pos)
                    shift = time.time() - paused_at     # the timeline waits for the event
                    start += shift
                    target += shift
                now = time.time()
                if now >= target:
                    break
                time.sleep(min(0.005, target - now))

            if event is not None and hasattr(event, "adjust"):
                ev = event.adjust(ev)               # e.g. troop bar moved after a reward card
            pos = _to_screen(ev, region)
            inp.move(pos)
            kind = ev.get("type", "button")
            if kind == "move":
                continue
            if kind == "wheel":
                inp.wheel(bool(ev.get("ctrl")), int(round(float(ev.get("delta", 0)) * 120)))
                continue
            btn = ev.get("button", "left")
            btn = btn if btn in _DOWN else "left"
            if ev.get("pressed"):
                inp.down(btn, pos)
                held.add(btn)
            else:
                inp.up(btn)
                held.discard(btn)
    finally:
        for b in held:
            inp.up(b)
        inp.finish()
