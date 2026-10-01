"""Play a recorded attack: mouse presses, drags and wheel events with their original timing.

Event coords (rx, ry) are relative to the game area, so they map onto the current window.
Stop ends playback at once; Pause lifts any held button and the clock waits, Resume presses
it again where it was and carries on.
"""
import ctypes
import ctypes.wintypes as W
import time

from . import config, log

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
    old = W.POINT()
    _u.GetCursorPos(ctypes.byref(old))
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
                        _u.mouse_event(_UP[b], 0, 0, 0, 0)
                    log.log("Paused")
                    while pause.is_set():
                        if emergency_pressed():
                            stop.set()
                        if stop.is_set():
                            raise Stopped
                        time.sleep(0.05)
                    log.log("Resumed")
                    _u.SetCursorPos(*pos)
                    for b in held:
                        _u.mouse_event(_DOWN[b], 0, 0, 0, 0)
                    shift = time.time() - paused_at     # the timeline waits while paused
                    start += shift
                    target += shift
                if event is not None and event.visible():
                    paused_at = time.time()
                    for b in held:                      # don't drag troops onto the popup
                        _u.mouse_event(_UP[b], 0, 0, 0, 0)
                    event.handle()
                    _u.SetCursorPos(*pos)
                    for b in held:
                        _u.mouse_event(_DOWN[b], 0, 0, 0, 0)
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
            _u.SetCursorPos(*pos)
            kind = ev.get("type", "button")
            if kind == "move":
                continue
            if kind == "wheel":
                ctrl = bool(ev.get("ctrl"))
                if ctrl:
                    _u.keybd_event(_VK_CONTROL, 0, 0, 0)
                try:
                    delta = int(round(float(ev.get("delta", 0)) * 120))
                    _u.mouse_event(_WHEEL, 0, 0, ctypes.c_uint32(delta & 0xFFFFFFFF).value, 0)
                finally:
                    if ctrl:
                        _u.keybd_event(_VK_CONTROL, 0, _KEYUP, 0)
                continue
            btn = ev.get("button", "left")
            btn = btn if btn in _DOWN else "left"
            if ev.get("pressed"):
                _u.mouse_event(_DOWN[btn], 0, 0, 0, 0)
                held.add(btn)
            else:
                _u.mouse_event(_UP[btn], 0, 0, 0, 0)
                held.discard(btn)
    finally:
        for b in held:
            _u.mouse_event(_UP[b], 0, 0, 0, 0)
        _u.SetCursorPos(old.x, old.y)
