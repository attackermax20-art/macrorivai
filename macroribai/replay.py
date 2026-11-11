"""Play a recorded attack: mouse presses, drags and wheel events with their original timing.

Event coords (rx, ry) are relative to the game area, so they map onto the current window.
Stop ends playback at once; Pause lifts any held button and the clock waits, Resume presses
it again where it was and carries on.
"""
import ctypes
import ctypes.wintypes as W
import time

from . import config, device, log, snips

_u = ctypes.windll.user32
_DOWN = {"left": 0x0002, "right": 0x0008, "middle": 0x0020}
_UP = {"left": 0x0004, "right": 0x0010, "middle": 0x0040}
_WHEEL, _VK_CONTROL, _KEYUP = 0x0800, 0x11, 0x0002
LEAD_IN = 0.3   # skip the human pause before the first event, keep a small lead-in
TROOP_BAR_SNIP = "troop_bar"
TROOP_SLOTS = 11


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


def _troop_bar_rel():
    """Saved troop-bar rectangle as normalized game coordinates."""
    info = snips.load_all().get(TROOP_BAR_SNIP) or {}
    images = info.get("images") or []
    rel = images[0].get("rel") if images else None
    return tuple(map(float, rel)) if rel and len(rel) == 4 else None


def _slot_at(rx, ry, bar=None):
    """Return the zero-based recorded troop slot at a normalized point, or None."""
    bar = bar or _troop_bar_rel()
    if not bar:
        return None
    left, top, width, height = bar
    if not (left <= rx < left + width and top <= ry < top + height):
        return None
    slot = int((rx - left) / (width / TROOP_SLOTS))
    return min(TROOP_SLOTS - 1, max(0, slot))


def map_event_troop_slots(events, enabled=False):
    """Copy a recording and shift old troop selections after Slot 1 one card right.

    The event inserts its own troop at Slot 2. Only points inside the saved troop bar are
    shifted; battlefield deployment coordinates, camera gestures and timing are untouched.
    """
    if not enabled:
        return [dict(ev) for ev in events]
    bar = _troop_bar_rel()
    if not bar:
        raise ValueError("missing: troop_bar snip")
    step = bar[2] / TROOP_SLOTS
    mapped = []
    for original in events:
        ev = dict(original)
        slot = _slot_at(float(ev.get("rx", 0)), float(ev.get("ry", 0)), bar)
        if slot is not None and slot >= 1:
            ev["rx"] = min(1.0, float(ev.get("rx", 0)) + step)
        mapped.append(ev)
    return mapped


def recorded_troop_selections(events, event_slots=False):
    """Unique troop slots selected by a recording, with old/new boxes and click coordinates."""
    bar = _troop_bar_rel()
    if not bar:
        return []
    left, top, width, height = bar
    step = width / TROOP_SLOTS
    # CoC leaves a visible gap between cards. ``step`` is the slot pitch, not the
    # card's painted width; using the full pitch made each green box spill into
    # the next card. The card itself occupies about nine tenths of that pitch.
    card_width = step * 0.90
    # The saved troop-bar crop also contains a few transparent pixels above and
    # below the painted cards. Inset the debug outline vertically so cards with
    # artwork near the top (notably the old Slot 3 -> event Slot 4 card) do not
    # make the box appear shifted upward. This affects only the overlay.
    card_top = top + height * 0.02
    card_height = height * 0.96
    found = {}
    for ev in events:
        if ev.get("type", "button") != "button" or ev.get("button", "left") != "left" or not ev.get("pressed"):
            continue
        old = _slot_at(float(ev.get("rx", 0)), float(ev.get("ry", 0)), bar)
        if old is None:
            continue
        new = old + 1 if event_slots and old >= 1 else old
        key = (old, new)
        item = found.setdefault(key, {
            "old_slot": old + 1,
            "new_slot": new + 1,
            "clicks": 0,
            "recorded_rel": (float(ev.get("rx", 0)), float(ev.get("ry", 0))),
            "mapped_rel": (float(ev.get("rx", 0)) + (step if new != old else 0.0), float(ev.get("ry", 0))),
            "box_rel": (left + new * step, card_top, card_width, card_height),
        })
        item["clicks"] += 1
    return list(found.values())


def play(events, stop, pause=None, trace=None, event_slots=False):
    """Blocks until done. Raises Stopped if `stop` is set. Never leaves a button held down."""
    region = config.get("game_region")
    if not region:
        raise ValueError("missing: Area Screen")
    if not events:
        return
    events = map_event_troop_slots(events, enabled=event_slots)
    held = set()
    inp = _TouchInput() if device.on() else _MouseInput()
    if device.on():
        # A forced stop or a failed pinch can leave slot 0 logically held in
        # the emulator. Lift it before the first deployment; otherwise the
        # next down may omit BTN_TOUCH and the game ignores the whole gesture.
        device.release_all()
        log.log("ADB deployment input: replaying raw recorded down/move/up gestures")
    inp.start()
    start = time.time()
    t0 = events[0]["time"] - LEAD_IN
    pos = (0, 0)
    try:
        for _index, ev in enumerate(events):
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
                now = time.time()
                if now >= target:
                    break
                time.sleep(min(0.005, target - now))

            pos = _to_screen(ev, region)
            inp.move(pos)
            kind = ev.get("type", "button")
            if kind == "move":
                if trace:
                    trace("move", pos)
                continue
            if kind == "wheel":
                inp.wheel(bool(ev.get("ctrl")), int(round(float(ev.get("delta", 0)) * 120)))
                continue
            btn = ev.get("button", "left")
            btn = btn if btn in _DOWN else "left"
            if ev.get("pressed"):
                inp.down(btn, pos)
                held.add(btn)
                if trace:
                    trace("down", pos)
            else:
                inp.up(btn)
                held.discard(btn)
                if trace:
                    trace("up", pos)
    finally:
        for b in held:
            inp.up(b)
        inp.finish()
