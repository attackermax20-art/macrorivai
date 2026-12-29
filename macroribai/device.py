"""Background mode: see and touch the game through ADB instead of the screen and the mouse.

The rest of the bot keeps working in screen pixels of the game area (config game_region); this module
turns them into emulator pixels. The game is read with `screencap` (about 0.4 s a frame; calls that come
right after a frame arrived share it) and touches are written straight to the emulator's touch device,
so the real mouse is never used and LDPlayer may be covered by other windows while the bot works.

With background mode OFF every function falls back to the screen / mouse, exactly as before.
"""
import atexit
import contextlib
import os
import queue
import re
import struct
import subprocess
import threading
import time
import zlib

import cv2
import numpy as np
from PIL import Image, ImageGrab

from . import config, log

_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)
CAPTURE = "screencap | gzip -1"   # raw RGBA frame, compressed on the emulator (the transfer is the slow part)
SNAP_DELAY = 0.08       # the screen is sampled about this long after the capture command starts
REUSE_SECONDS = 0.45    # nearby read-only checks share a frame; every touch still invalidates it immediately
STREAM_STATIC_REUSE = 3.0   # live H.264 screenrecord only emits on pixel change; reuse static frames safely
STREAM_FRESH_WAIT = 0.55    # wait briefly for a post-touch stream frame before falling back to screencap
STREAM_SNAP_LAG = 0.25      # Android H.264 encode + pipe latency between game render and host decode
STREAM_FALLBACK_STALE = 2.5 # if no stream frame arrived in this long, fall back immediately instead of waiting
SETTLE = 0.15           # after a touch the game needs this long to react before a frame counts
MIN_HOLD = 0.06         # shortest touch that registers as a tap
RETRIES = 5             # failed captures in a row before giving up


class DeviceError(RuntimeError):
    pass


def _adb(*args, timeout=10):
    cmd = [config.get("adb_path"), "-s", config.get("device"), *args]
    try:
        res = subprocess.run(cmd, capture_output=True, timeout=timeout, creationflags=_NO_WINDOW)
    except (OSError, subprocess.TimeoutExpired) as e:
        raise DeviceError(f"adb failed: {e}") from e
    return res.returncode, res.stdout, res.stderr


# ---------------------------------------------------------------------------------------------
# mode
# ---------------------------------------------------------------------------------------------
_on = False
_input = None            # _TouchPipe once background mode is on
_touch_info = None       # (event device, max x, max y)
_display_size = None     # (width, height) of Android screen for `input touchscreen` commands
_screen_region = None
_screen_serial = None    # Screen + Mouse may auto-bind the one visible LDPlayer when the saved one is closed
_region_checked = 0.0
_region_lock = threading.Lock()


def active_serial():
    """ADB serial whose window this run owns (also identifies the Screen + Mouse target)."""
    return _screen_serial or config.get("device")


def on():
    """True while the bot works through ADB (decided by begin(), fixed for the whole run)."""
    return _on


def refresh_screen_region(persist=False):
    """Track this bot's exact LDPlayer render surface while Screen + Mouse mode is active."""
    global _screen_region
    from . import launcher
    region = launcher.live_region(active_serial())
    if not region:
        if _screen_region is not None or config.get("game_region") is not None:
            _screen_region = None
            config.runtime_update(game_region=None)
        return None
    if region != _screen_region:
        _screen_region = list(region)
        if persist:
            config.update(game_region=_screen_region)
        else:
            config.runtime_update(game_region=_screen_region)
    return list(_screen_region)


def current_region(max_age=0.5):
    """Current game area, refreshed cheaply while Screen + Mouse is active.

    ADB coordinates live in the saved normalized game space and need no window
    query.  Foreground mode rechecks at most twice a second, so moving or
    resizing LDPlayer is followed without enumerating windows for every snip.
    """
    global _region_checked
    if _on:
        return config.get("game_region")
    now = time.monotonic()
    with _region_lock:
        if now - _region_checked >= max_age:
            refresh_screen_region(persist=False)
            _region_checked = now
    return config.get("game_region")


def check():
    """(ok, text): is ADB usable? Looks for the emulator and its touch device. Used by begin() and Settings."""
    try:
        code, out, _ = _adb("devices")
        if not any(line.split("\t")[:2] == [config.get("device"), "device"]
                   for line in out.decode(errors="replace").splitlines()):
            return False, "LDPlayer not connected over ADB (LDPlayer Settings > Other settings > ADB debugging > Open local connection)"
        global _touch_info, _display_size
        _display_size = _probe_display_size()
        _touch_info = _find_touch()
        if not _touch_info:
            return False, "touch device not found in the emulator"
        t = time.time()
        try:
            frame = _capture()
        except DeviceError:
            reconnect()
            frame = _capture()
        h, w = frame.shape[:2]
        return True, f"connected · {w}×{h} · screenshot {time.time() - t:.2f} s"
    except DeviceError as e:
        return False, str(e)


GAME_PACKAGE = "com.supercell.clashofclans"


def back():
    """The Android Back key (background mode only). True when it was sent."""
    if not _on:
        return False
    _adb("shell", "input", "keyevent", "4")
    return True


def _game_activity():
    """The game's launch screen (asked from the emulator, with a fallback to the known one)."""
    _code, out, _err = _adb("shell", "cmd", "package", "resolve-activity", "--brief", "-c",
                            "android.intent.category.LAUNCHER", GAME_PACKAGE)
    for line in reversed(out.decode(errors="replace").splitlines()):
        line = line.strip()
        if line.startswith(GAME_PACKAGE + "/"):
            return line
    return GAME_PACKAGE + "/com.supercell.titan.GameApp"


def game_in_front():
    """Is Clash of Clans the app on the emulator's screen? True / False, or None when that cannot be told."""
    if not _on:
        return None
    try:
        _code, out, _err = _adb("shell", "dumpsys activity activities | grep -i mResumedActivity", timeout=15)
    except DeviceError:
        return None
    text = out.decode(errors="replace")
    if "ActivityRecord" not in text:
        return None
    return (GAME_PACKAGE + "/") in text


def open_game():
    """Open Clash of Clans (what tapping its icon on the LDPlayer home does). It comes to the front if it is still
    open in the background, else it starts. Background mode only. True when it was asked to."""
    if not _on:
        return False
    _code, out, _err = _adb("shell", "am", "start", "-n", _game_activity(), timeout=20)
    if b"Error" in out:                                   # the other way to open an app
        _adb("shell", "monkey", "-p", GAME_PACKAGE, "-c", "android.intent.category.LAUNCHER", "1", timeout=20)
    return True


def restart_game():
    """Close Clash of Clans completely and open it again (background mode only). True when it was asked to."""
    if not _on:
        return False
    _adb("shell", "am", "force-stop", GAME_PACKAGE, timeout=20)
    time.sleep(2.0)
    return open_game()


def restart_emulator(stop_event=None):
    """Quit the active LDPlayer instance, wait for full Android boot, re-bind ADB, and open Clash of Clans."""
    if not _on:
        return False
    stop_stream()
    if _input is not None:
        _input.close()
    with _grabber.cond:
        _grabber.error = None
        _grabber.fails = 0
        _grabber.capture_err_at = 0.0
    from . import launcher
    if not launcher.restart_instance(config.get("device"), stop_event=stop_event):
        return False
    if not begin():
        return False
    start_stream()
    return open_game()


def _enter_screen_mode():
    """Bind, measure, and foreground the active LDPlayer window for Screen + Mouse mode."""
    global _screen_serial
    _screen_serial = config.get("device")
    region = refresh_screen_region(persist=True)
    target = None
    if not region and not config.INSTANCE:
        from . import launcher
        target = launcher.screen_target(_screen_serial)
        if target:
            _screen_serial = target["serial"]
            region = refresh_screen_region(persist=True)
    if not region:
        from . import launcher
        visible = [r["name"] for r in launcher.list_instances() if launcher.live_region(r["serial"])]
        if len(visible) > 1:
            raise DeviceError("Screen + Mouse: more than one LDPlayer is visible. Minimize the others, then Play again")
        raise DeviceError(f"LDPlayer window not visible for {config.get('device')}")
    from . import launcher
    launcher.focus_instance(_screen_serial)
    if _screen_serial != config.get("device"):
        name = (target or {}).get("name") or _screen_serial
        log.log(f"Screen + Mouse: using visible LDPlayer {name} ({_screen_serial})")
    log.log(f"Screen + Mouse: window detected · {region[2]}×{region[3]}")
    return False


def begin():
    """Decide the mode for the next run: background mode when it is switched on in Settings and ADB works,
    else the screen and the mouse. Returns True for background mode."""
    global _on, _input, _screen_serial
    if not config.get("adb_mode"):
        _on = False
        return _enter_screen_mode()
    ok, text = check()
    if not ok:
        _on = False
        if config.INSTANCE:        # an extra LDPlayer has no screen / mouse of its own: never fall back
            raise DeviceError(f"ADB not available for {config.get('device')}: {text}")
        log.log(f"Background mode (ADB) not available - using the screen and the mouse instead. {text}")
        return _enter_screen_mode()
    # A secondary ADB bot can be created without ever using the visible-screen
    # confirmation flow, so its per-device profile may not have an Area Screen
    # yet.  ADB screenshots are already the exact game canvas: use the complete
    # emulator frame as the normalized coordinate reference.  Existing snips
    # and click points are relative, so they remain valid at any resolution.
    if not config.get("game_region"):
        frame = _capture()
        height, width = frame.shape[:2]
        config.update(game_region=[0, 0, width, height])
        log.log(f"ADB Area Screen auto-detected · {width}×{height}")
    if _input is not None:
        _input.close()
    global _display_size
    _display_size = _probe_display_size()
    writable = _probe_touch_writable(_touch_info[0])
    _input = _TouchPipe(*_touch_info, writable=writable)
    _on = True
    if writable:
        release_all()                                   # never start with a finger stuck down
        log.log(f"Background mode (ADB): {text}")
    else:
        log.log(f"Background mode (ADB): {text} (Root off - using Android tap fallback)")
    return True


def end():
    """Back to the screen and the mouse (e.g. when the switch is turned off)."""
    global _on, _screen_serial, _display_size, _last_touch
    if _on:
        release_all()
    _on = False
    _screen_serial = None
    _last_touch = 0.0
    _display_size = None


def _at_exit():
    if _on:
        try:
            release_all()
        except Exception:
            pass
    if _input is not None:
        _input.close()


atexit.register(_at_exit)


def reconnect():
    """Kick a stalled or offline ADB connection for the active device so screencap and touch recover."""
    serial = config.get("device")
    adb_bin = config.get("adb_path")
    if not serial or not adb_bin:
        return False
    try:
        log.log(f"ADB connection stalled - reconnecting ({serial})...")
        subprocess.run([adb_bin, "-s", serial, "reconnect"], capture_output=True, timeout=6,
                       creationflags=_NO_WINDOW)
        if ":" in serial:
            subprocess.run([adb_bin, "connect", serial], capture_output=True, timeout=6,
                           creationflags=_NO_WINDOW)
        else:
            subprocess.run([adb_bin, "reconnect", "offline"], capture_output=True, timeout=6,
                           creationflags=_NO_WINDOW)
        if _input is not None:
            _input._abort()
            _input.proc = None
        proc = _stream.get("proc")
        if proc is not None:
            _close_stream_process(proc)
        try:
            subprocess.run([adb_bin, "-s", serial, "shell", "pkill", "-f", "screencap"],
                           capture_output=True, timeout=3, creationflags=_NO_WINDOW)
        except (OSError, subprocess.TimeoutExpired):
            pass
        return True
    except (OSError, subprocess.TimeoutExpired):
        return False


# ---------------------------------------------------------------------------------------------
# seeing: screencap frames
# ---------------------------------------------------------------------------------------------
def _capture():
    """One full emulator screenshot as a BGR array."""
    code, out, err = _adb("exec-out", CAPTURE, timeout=8)
    if code != 0 or not out:
        raise DeviceError(err.decode(errors="replace").strip() or "screencap returned nothing")
    try:
        raw = zlib.decompress(out, 16 + zlib.MAX_WBITS)
    except zlib.error as e:
        raise DeviceError(f"screencap data broken: {e}") from e
    if len(raw) < 16:
        raise DeviceError("screencap data too short")
    w, h = struct.unpack_from("<II", raw)
    skip = len(raw) - w * h * 4                      # header: 12 bytes (Android 9) or 16 (newer)
    if not 0 < skip <= 16:
        raise DeviceError("screencap size does not match")
    px = np.frombuffer(raw, np.uint8, count=w * h * 4, offset=skip).reshape(h, w, 4)
    return cv2.cvtColor(px, cv2.COLOR_RGBA2BGR)


class _Grabber:
    """Provides emulator frames from the live H.264 stream (zero LDPlayer screencap leak) with screencap fallback."""

    def __init__(self):
        self.cond = threading.Condition()
        self.frame = None
        self.snap = 0.0          # when the screen in `frame` was sampled
        self.arrived = 0.0       # when `frame` arrived
        self.stream_frame = None
        self.stream_snap = 0.0
        self.stream_frame_at = 0.0
        self.stream_active = False
        self.crisp_frame = None
        self.crisp_snap = 0.0
        self.crisp_arrived = 0.0
        self.capture_err_at = 0.0
        self.need = 0.0          # a frame sampled at or after this time is wanted
        self.need_crisp = False
        self.inflight = False
        self.fails = 0
        self.error = None
        self.thread = None
        self.listeners = []

    def _start(self):
        if self.thread is None or not self.thread.is_alive():
            self.thread = threading.Thread(target=self._loop, daemon=True)
            self.thread.start()

    def set_stream_active(self, active):
        with self.cond:
            self.stream_active = bool(active)
            self.cond.notify_all()

    def feed_stream(self, frame, t=None):
        """Publish a frame decoded from the continuous ADB screenrecord stream (avoids LDPlayer's 8 MB/call screencap leak)."""
        now = time.time() if t is None else t
        snap_t = now - STREAM_SNAP_LAG
        with self.cond:
            self.frame = frame
            self.snap = snap_t
            self.arrived = now
            self.stream_frame = frame
            self.stream_snap = snap_t
            self.stream_frame_at = now
            self.stream_active = True
            if not self.inflight and not self.need_crisp:
                self.fails = 0
                self.error = None
            self.cond.notify_all()

    def _loop(self):
        while True:
            with self.cond:
                while self.need <= self.snap and not self.need_crisp:
                    self.cond.wait()
                need = self.need
                self.need_crisp = False
                self.inflight = True
            pause = need - SNAP_DELAY - time.time()
            if pause > 0:
                time.sleep(pause)                    # e.g. let the game react to a touch first
            started = time.time()
            frame = err = None
            try:
                frame = _capture()
            except DeviceError as e:
                err = e
            with self.cond:
                self.inflight = False
                if frame is not None:
                    now = time.time()
                    snap_t = started + SNAP_DELAY
                    self.frame, self.snap, self.arrived = frame, snap_t, now
                    self.crisp_frame, self.crisp_snap, self.crisp_arrived = frame, snap_t, now
                    self.fails, self.error = 0, None
                else:
                    self.fails += 1
                    self.capture_err_at = time.time()
                    if self.fails >= RETRIES:
                        self.error = err
                        self.need = self.snap        # stop trying until someone asks again
                self.cond.notify_all()
            if frame is not None:
                for fn in list(self.listeners):
                    try:
                        fn(frame)
                    except Exception:
                        pass
            elif self.fails == 2 and _on:
                try:
                    reconnect()
                except Exception:
                    pass
                time.sleep(0.6)
            elif self.fails < RETRIES:
                time.sleep(1.0)

    def get(self, fresh=False, wait=True, timeout=28.0, crisp=False):
        """(frame, snap) for a call made now. fresh: the screen must be sampled after this call.
        Otherwise a frame that arrived a moment ago is fine (but never one from before the last touch).
        crisp=True requests a lossless screencap frame (with stream fallback if screencap fails).
        wait=False never blocks: returns the latest frame (None at first) and asks for a newer one."""
        now = time.time()
        floor = _last_touch + SETTLE
        end = now + timeout
        stream_deadline = max(now, floor) + STREAM_FRESH_WAIT
        with self.cond:
            self._start()
            if self.error and self.snap < now:
                self.error, self.fails = None, 0     # someone asks again: try again
            while True:
                t_now = time.time()
                use_stream = self.stream_active and not crisp
                if crisp:
                    f_cur, s_cur, a_cur = self.crisp_frame, self.crisp_snap, self.crisp_arrived
                    max_age = REUSE_SECONDS
                else:
                    f_cur, s_cur, a_cur = self.frame, self.snap, self.arrived
                    max_age = STREAM_STATIC_REUSE if use_stream else REUSE_SECONDS
                ok = f_cur is not None and s_cur >= floor and \
                    ((s_cur >= now) if fresh else (a_cur >= t_now - max_age))
                if not wait:
                    if not self.inflight and not use_stream:
                        self.need = max(self.need, now)
                        if crisp:
                            self.need_crisp = True
                        self.cond.notify_all()
                    return (f_cur, s_cur) if f_cur is not None else (self.frame, self.snap)
                if ok:
                    return f_cur, s_cur
                if crisp and self.capture_err_at >= now and self.stream_active and \
                        self.stream_frame is not None and self.stream_snap >= floor:
                    return self.stream_frame, self.stream_snap
                if self.error:
                    if crisp and self.stream_active and self.stream_frame is not None and self.stream_snap >= floor:
                        return self.stream_frame, self.stream_snap
                    raise DeviceError(f"screenshot failed: {self.error}")
                # Prefer waiting briefly for the live H.264 stream instead of spawning screencap.
                if use_stream and (t_now - self.stream_frame_at < STREAM_FALLBACK_STALE):
                    if t_now < stream_deadline:
                        wait_for = min(end - t_now, stream_deadline - t_now)
                        if wait_for <= 0:
                            if t_now >= end:
                                raise DeviceError("screenshot timed out")
                            continue
                        self.cond.wait(wait_for)
                        continue
                    if (not fresh or self.stream_snap >= now) and self.stream_frame is not None and self.stream_snap >= floor:
                        return self.stream_frame, self.stream_snap
                if not self.inflight or fresh or crisp:
                    self.need = max(self.need, now, floor)
                    if crisp:
                        self.need_crisp = True
                    self.cond.notify_all()
                left = end - time.time()
                if left <= 0:
                    raise DeviceError("screenshot timed out")
                self.cond.wait(left)


_grabber = _Grabber()
_cache = {"key": None, "rgb": None}
_cache_lock = threading.Lock()
_pin = threading.local()


def add_frame_listener(fn):
    """fn(bgr_frame) is called for every new emulator frame (the recorder keeps them)."""
    _grabber.listeners.append(fn)


@contextlib.contextmanager
def look(fresh=False, crisp=False):
    """Everything grabbed inside the block comes from one and the same frame.

    ``fresh=True`` starts the transaction with a frame sampled after this call;
    useful for repeated stability reads that must not accidentally reuse the
    preceding transaction's image.
    """
    if not _on or getattr(_pin, "frame", None) is not None:
        yield
        return
    _pin.frame = _grabber.get(fresh=fresh, crisp=crisp)
    try:
        yield
    finally:
        _pin.frame = None


_stream_lock = threading.Lock()
_stream = {"on": False, "proc": None}
_video_listeners = []
# The emulator encodes H.264 in software: 1280x720 runs ~3-6 fps (~200-340 ms/frame, faster than screencap)
# with crisp snips/HUD OCR and ZERO LDPlayer 9 host-memory/handle leak (unlike screencap's ~5-8 MB/call leak).
STREAM_SIZE = "1280x720"
STREAM_BITRATE = "6000000"
RECORD_SIZE = "640x360"
RECORD_BITRATE = "2500000"
RECORD_LIMIT = "170"           # screenrecord stops by itself after 3 minutes: a new one is started at once


def _stream_dimensions():
    """Choose the live screenrecord size: at least 1280x720 for reliable snip & loot recognition."""
    raw = str(config.get("record_size") or "").strip().lower()
    m = re.fullmatch(r"(\d+)x(\d+)", raw)
    if m and int(m.group(1)) >= 1280 and int(m.group(2)) >= 720:
        return raw, "8000000"
    return STREAM_SIZE, STREAM_BITRATE


def add_video_listener(fn):
    """fn(bgr_frame, time) for every frame of the live video of the emulator screen (the recorder keeps them)."""
    _video_listeners.append(fn)


def start_stream():
    """Stream the emulator screen over ADB screenrecord to feed both live vision and the emergency recorder."""
    with _stream_lock:
        if _stream["on"] or not _on:
            return
        _stream["on"] = True
        threading.Thread(target=_video_loop, daemon=True).start()


def stop_stream():
    with _stream_lock:
        _stream["on"] = False
        proc = _stream.get("proc")
        _stream["proc"] = None
    _grabber.set_stream_active(False)
    if proc is not None:
        _close_stream_process(proc)


def _close_stream_process(proc):
    """Fully reap screenrecord and close its pipe.

    Merely terminating the repeated ADB screenrecord child left Windows and
    LDPlayer handles alive during long sessions.  Explicit close/wait keeps
    both processes' handle and committed-memory counts bounded.
    """
    try:
        if proc.poll() is None:
            proc.terminate()
        proc.wait(timeout=2)
    except (OSError, subprocess.TimeoutExpired):
        try:
            proc.kill()
            proc.wait(timeout=2)
        except (OSError, subprocess.TimeoutExpired):
            pass
    finally:
        try:
            if proc.stdout is not None:
                proc.stdout.close()
        except OSError:
            pass


def _video_loop():
    try:
        import av
    except ImportError:                                  # no decoder: keep the slow screenshots coming instead
        while _stream["on"]:
            try:
                _grabber.get(fresh=True)
            except DeviceError:
                time.sleep(1.0)
        return
    size, bitrate = _stream_dimensions()
    while True:
        with _stream_lock:
            if not _stream["on"]:
                break
        proc = None
        codec = None
        try:
            proc = subprocess.Popen(
                [config.get("adb_path"), "-s", config.get("device"), "exec-out", "screenrecord",
                 "--output-format=h264", "--size", size, "--bit-rate", bitrate,
                 "--time-limit", RECORD_LIMIT, "-"],
                stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, creationflags=_NO_WINDOW)
            with _stream_lock:
                _stream["proc"] = proc
            codec = av.CodecContext.create("h264", "r")
            # Keep FFmpeg single-threaded: default multi-thread contexts spawn ~15 worker threads each
            # and accumulated ~150 threads / >2.5 GB across 170 s screenrecord restarts.
            codec.thread_count = 1
            got = False
            while True:
                with _stream_lock:
                    if not _stream["on"]:
                        break
                chunk = proc.stdout.read1(65536)         # whatever has arrived: never wait for a full block
                if not chunk:
                    break
                for pkt in codec.parse(chunk):
                    for frame in codec.decode(pkt):
                        got = True
                        t = time.time()
                        img = frame.to_ndarray(format="bgr24")
                        _grabber.feed_stream(img, t)
                        for fn in list(_video_listeners):
                            try:
                                fn(img, t)
                            except Exception:
                                pass
            if not got:
                _grabber.set_stream_active(False)
                time.sleep(2.0)                          # screenrecord did not start: do not spin
        except Exception:
            _grabber.set_stream_active(False)
            time.sleep(2.0)
        finally:
            codec = None
            with _stream_lock:
                if _stream.get("proc") is proc:
                    _stream["proc"] = None
            if proc is not None:
                _close_stream_process(proc)
    _grabber.set_stream_active(False)


def _region_rgb(frame, snap, region):
    """The frame scaled to the size of the game area on screen (what snips and digits were made from)."""
    key = (snap, frame.shape[:2], tuple(region))
    with _cache_lock:
        if _cache["key"] == key:
            return _cache["rgb"]
    gw, gh = region[2], region[3]
    fh, fw = frame.shape[:2]
    if fw == gw and fh == gh:
        small = frame
    else:
        interp = cv2.INTER_CUBIC if (gw > fw or gh > fh) else cv2.INTER_AREA
        small = cv2.resize(frame, (gw, gh), interpolation=interp)
    rgb = cv2.cvtColor(small, cv2.COLOR_BGR2RGB)
    with _cache_lock:
        _cache["key"], _cache["rgb"] = key, rgb
    return rgb


def grab(box, fresh=False, wait=True, crisp=False):
    """Drop-in for ImageGrab.grab(box): `box` in screen pixels of the game area.
    Background mode: cut out of the emulator frame instead (None only with wait=False before any frame)."""
    if not _on:
        return ImageGrab.grab(box)
    region = config.get("game_region")
    if not region:
        raise DeviceError("missing: Area Screen")
    pinned = getattr(_pin, "frame", None)
    frame, snap = pinned if (pinned is not None and not crisp) else _grabber.get(fresh, wait, crisp=crisp)
    if frame is None:
        return None
    rgb = _region_rgb(frame, snap, region)
    gx, gy, gw, gh = region
    x0, y0, x1, y1 = (int(v) for v in box)
    out = np.zeros((max(1, y1 - y0), max(1, x1 - x0), 3), np.uint8)
    sx0, sy0, sx1, sy1 = max(0, x0 - gx), max(0, y0 - gy), min(gw, x1 - gx), min(gh, y1 - gy)
    if sx1 > sx0 and sy1 > sy0:
        out[sy0 - (y0 - gy):sy1 - (y0 - gy), sx0 - (x0 - gx):sx1 - (x0 - gx)] = rgb[sy0:sy1, sx0:sx1]
    return Image.fromarray(out)


def screenshot_size():
    """(w, h) of the emulator screen, from the last frame."""
    f = _grabber.frame
    return (f.shape[1], f.shape[0]) if f is not None else None


# ---------------------------------------------------------------------------------------------
# touching: events written to the emulator's touch device
# ---------------------------------------------------------------------------------------------
_EV_SYN, _EV_KEY, _EV_ABS = 0, 1, 3
_SLOT, _TRACK, _POS_X, _POS_Y, _PRESSURE = 0x2F, 0x39, 0x35, 0x36, 0x3A
_BTN_TOOL_FINGER, _BTN_TOUCH = 0x145, 0x14A
_last_touch = 0.0
_fingers = {}              # slot -> tracking id of the fingers that are down
_next_id = [100]
_marks = []                # (time, x, y) of recent touches in emulator pixels (shown in the recording)
_touch_lock = threading.RLock()


def _probe_display_size():
    """Return Android display (width, height) for `adb shell input touchscreen` commands."""
    try:
        code, out, _ = _adb("shell", "wm", "size", timeout=4)
        if code == 0 and out:
            text = out.decode(errors="replace")
            matches = re.findall(r"(?:Override|Physical)\s+size:\s*(\d+)\s*x\s*(\d+)", text, re.I)
            if matches:
                w, h = int(matches[-1][0]), int(matches[-1][1])
                if w > 0 and h > 0:
                    return (max(w, h), min(w, h))
    except DeviceError:
        pass
    return screenshot_size()


def _find_touch():
    """(event device path, max x, max y) of the touch screen, from `getevent -lp`."""
    code, out, _ = _adb("shell", "getevent -lp")
    text = out.decode(errors="replace")
    disp = _display_size or screenshot_size()
    candidates = []
    for idx, block in enumerate(re.split(r"add device \d+: ", text)):
        if "ABS_MT_POSITION_X" not in block:
            continue
        path = block.split("\n", 1)[0].strip()
        mx = re.search(r"ABS_MT_POSITION_X\s*:.*?max (\d+)", block)
        my = re.search(r"ABS_MT_POSITION_Y\s*:.*?max (\d+)", block)
        if not (path.startswith("/dev/input/") and mx and my):
            continue
        max_x, max_y = int(mx.group(1)), int(my.group(1))
        low = block.lower()
        score = 0
        if any(tok in low for tok in ("touch", "vtouch", "ft5", "goodix", "synaptics", "screen")):
            score += 2
        if any(tok in low for tok in ("mouse", "keyboard", "gamepad")):
            score -= 2
        if disp and abs((max_x + 1) - disp[0]) <= 2 and abs((max_y + 1) - disp[1]) <= 2:
            score += 2
        candidates.append((-score, idx, path, max_x, max_y))
    if not candidates:
        return None
    candidates.sort()
    _, _, path, max_x, max_y = candidates[0]
    return path, max_x, max_y


def _probe_touch_writable(path):
    """Return True when `adb shell` can write directly to the emulator touch device."""
    try:
        code, out, _ = _adb("shell", f"test -w '{path}' && echo WRITABLE", timeout=5)
        if code == 0 and b"WRITABLE" in out:
            return True
        # Some emulators enable `su` without exposing /dev/input/eventN to the shell user.
        _adb("shell", "su", "-c", f"chmod 666 '{path}'", timeout=5)
        code, out, _ = _adb("shell", f"test -w '{path}' && echo WRITABLE", timeout=5)
        return code == 0 and b"WRITABLE" in out
    except DeviceError:
        return False


class _TouchPipe:
    """A persistent `adb shell cat > /dev/input/eventN`: raw input_event structs go in, touches come out."""

    WRITE_TIMEOUT = 1.5
    RECOVER_WAIT = 0.75

    def __init__(self, path, max_x, max_y, writable=True):
        self.path, self.max_x, self.max_y = path, max_x, max_y
        self.writable = bool(writable)
        self.proc = None
        self._proc_lock = threading.Lock()
        self._queue = queue.Queue()
        self._closed = threading.Event()
        self._worker = None
        if self.writable:
            self._worker = threading.Thread(target=self._run, name="Macroribai-ADB-touch", daemon=True)
            self._worker.start()

    def _open(self):
        proc = subprocess.Popen(
            [config.get("adb_path"), "-s", config.get("device"), "shell", "-T", f"cat > {self.path}"],
            stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            creationflags=_NO_WINDOW)
        # Brief guard on first open so immediate `Permission denied` exits are detected before writing.
        time.sleep(0.015)
        if proc.poll() is not None:
            raise OSError(f"Touch pipe exited ({proc.returncode})")
        with self._proc_lock:
            self.proc = proc

    def _abort(self):
        """Break a blocked stdin write without waiting for the writer thread's lock."""
        with self._proc_lock:
            proc = self.proc
            self.proc = None
        if proc is not None:
            try:
                if proc.stdin is not None:
                    proc.stdin.close()
            except OSError:
                pass
            if proc.poll() is None:
                try:
                    proc.terminate()
                except OSError:
                    pass

    def _write_now(self, data):
        for _ in range(2):
            try:
                with self._proc_lock:
                    proc = self.proc
                if proc is None or proc.poll() is not None:
                    self._open()
                    with self._proc_lock:
                        proc = self.proc
                proc.stdin.write(data)
                proc.stdin.flush()
                return
            except (OSError, ValueError) as e:
                self._abort()
                error = e
        raise error

    def _run(self):
        while True:
            request = self._queue.get()
            if request is None:
                return
            data, done, result = request
            try:
                self._write_now(data)
            except (OSError, ValueError) as e:
                result["error"] = e
            finally:
                done.set()

    def write(self, data):
        """Write one event with a deadline; reconnect once if the ADB pipe wedges."""
        if self._closed.is_set():
            raise DeviceError("ADB touch pipe is closed")
        last = None
        for _ in range(2):
            done, result = threading.Event(), {}
            self._queue.put((data, done, result))
            if not done.wait(self.WRITE_TIMEOUT):
                last = "ADB touch write timed out"
                log.log("ADB touch input stalled - reconnecting")
                self._abort()                         # makes the worker's blocked write return
                if not done.wait(self.RECOVER_WAIT):
                    raise DeviceError(last)
                if "error" not in result:             # it completed just before/while being aborted
                    return                             # do not risk sending the touch twice
            elif "error" in result:
                last = str(result["error"]) or "ADB touch write failed"
            else:
                return
            self._abort()
            self.proc = None                         # the next request opens a clean pipe
        raise DeviceError(last or "could not send the touch to the emulator")

    def close(self):
        if self._closed.is_set():
            return
        self._closed.set()
        with self._proc_lock:
            proc = self.proc
        self._abort()
        self._queue.put(None)
        worker = self._worker
        if worker is not None and worker.is_alive():
            worker.join(timeout=1.5)
        self._worker = None
        if proc is not None:
            try:
                proc.wait(timeout=1.0)
            except (OSError, subprocess.TimeoutExpired):
                pass


def _ev(kind, code, value):
    return struct.pack("<qqHHi", 0, 0, kind, code, value)


_SYN = _ev(_EV_SYN, 0, 0)


def _send(data):
    if _input is None:
        raise DeviceError("background mode is not on")
    _input.write(data)


def _touched():
    global _last_touch
    _last_touch = time.time()


def _norm_xy(x, y):
    region = config.get("game_region")
    if not region or _input is None:
        raise DeviceError("missing: Area Screen" if not region else "background mode is not on")
    gx, gy, gw, gh = region
    rx = min(1.0, max(0.0, (x - gx) / gw))
    ry = min(1.0, max(0.0, (y - gy) / gh))
    return rx, ry


def _dev_xy(x, y):
    """Screen pixels (inside the game area) -> raw evdev touch coordinates."""
    rx, ry = _norm_xy(x, y)
    return int(round(rx * _input.max_x)), int(round(ry * _input.max_y))


def _display_xy(x, y):
    """Screen pixels (inside the game area) -> Android display coordinates for `input touchscreen`."""
    rx, ry = _norm_xy(x, y)
    disp = _display_size or screenshot_size()
    if disp and disp[0] > 0 and disp[1] > 0:
        max_x, max_y = disp[0] - 1, disp[1] - 1
    else:
        max_x, max_y = _input.max_x, _input.max_y
    return int(round(rx * max_x)), int(round(ry * max_y))


def _next_tracking_id():
    _next_id[0] = (_next_id[0] + 1) % 60000 + 100
    return _next_id[0]


def _finger_down(slot, ex, ey):
    with _touch_lock:
        first = not _fingers
        _fingers[slot] = _next_tracking_id()
        data = _ev(_EV_ABS, _SLOT, slot) + _ev(_EV_ABS, _TRACK, _fingers[slot])
        if first:
            data += _ev(_EV_KEY, _BTN_TOUCH, 1) + _ev(_EV_KEY, _BTN_TOOL_FINGER, 1)
        _send(data + _ev(_EV_ABS, _POS_X, ex) + _ev(_EV_ABS, _POS_Y, ey) + _ev(_EV_ABS, _PRESSURE, 1) + _SYN)
    _touched()


def _finger_move(slot, ex, ey):
    with _touch_lock:
        _send(_ev(_EV_ABS, _SLOT, slot) + _ev(_EV_ABS, _POS_X, ex) + _ev(_EV_ABS, _POS_Y, ey) + _SYN)
    _touched()


def _finger_up(slot):
    with _touch_lock:
        if slot not in _fingers:
            return
        del _fingers[slot]
        data = _ev(_EV_ABS, _SLOT, slot) + _ev(_EV_ABS, _TRACK, -1)
        if not _fingers:
            data += _ev(_EV_KEY, _BTN_TOUCH, 0) + _ev(_EV_KEY, _BTN_TOOL_FINGER, 0)
        _send(data + _SYN)
    _touched()


_fallback_touch = [None, None]  # [start_ex_ey, latest_ex_ey] when raw evdev is not writable


def touch_down(x, y):
    """Finger down at screen pixel (x, y)."""
    if _input is not None and not getattr(_input, "writable", True):
        dx, dy = _display_xy(x, y)
        _mark(dx, dy)
        _fallback_touch[0] = (dx, dy)
        _fallback_touch[1] = (dx, dy)
        _touched()
        return
    ex, ey = _dev_xy(x, y)
    _mark(ex, ey)
    _finger_down(0, ex, ey)


def touch_move(x, y):
    if _input is not None and not getattr(_input, "writable", True):
        if _fallback_touch[0] is not None:
            _fallback_touch[1] = _display_xy(x, y)
            _touched()
        return
    if 0 in _fingers:
        _finger_move(0, *_dev_xy(x, y))


def touch_up():
    if _input is not None and not getattr(_input, "writable", True):
        start_pt, end_pt = _fallback_touch[0], _fallback_touch[1]
        _fallback_touch[0] = _fallback_touch[1] = None
        if start_pt is None:
            return
        sx, sy = start_pt
        ex, ey = end_pt or start_pt
        if ((ex - sx) ** 2 + (ey - sy) ** 2) >= 12 * 12:
            code, _out, err = _adb("shell", "input", "touchscreen", "swipe",
                                   str(sx), str(sy), str(ex), str(ey), "250", timeout=8)
        else:
            code, _out, err = _adb("shell", "input", "touchscreen", "tap", str(sx), str(sy), timeout=5)
        if code != 0:
            raise DeviceError(err.decode(errors="replace").strip() or "ADB touch fallback failed")
        _touched()
        return
    _finger_up(0)


def release_all():
    """Lift every finger (never leave a touch stuck down)."""
    _fallback_touch[0] = _fallback_touch[1] = None
    if _input is None or not getattr(_input, "writable", True):
        return
    with _touch_lock:
        # Release higher slots first so evdev always finishes on slot 0.
        slots = sorted(_fingers or (0, 1), reverse=True)
        for s in slots:
            try:
                _send(_ev(_EV_ABS, _SLOT, s) + _ev(_EV_ABS, _TRACK, -1) + _SYN)
            except DeviceError:
                break
        try:
            _send(_ev(_EV_KEY, _BTN_TOUCH, 0) + _ev(_EV_KEY, _BTN_TOOL_FINGER, 0) + _SYN)
        except DeviceError:
            pass
        _fingers.clear()
    _touched()


def tap(x, y, hold=0.05):
    """One robust background tap.

    LDPlayer can accept a raw ``/dev/input/event`` pipe yet silently ignore its
    events after an emulator reboot. Android's own ``input`` command survives
    that device renumbering, so use it for discrete clicks. Keep the raw pipe
    for gestures that need simultaneous fingers or intermediate move events.
    """
    ex, ey = _display_xy(x, y)
    _mark(ex, ey)
    duration = max(0, int(round(hold * 1000)))
    if duration >= 80:
        code, _out, err = _adb("shell", "input", "touchscreen", "swipe",
                               str(ex), str(ey), str(ex), str(ey), str(duration), timeout=5)
    else:
        code, _out, err = _adb("shell", "input", "touchscreen", "tap",
                               str(ex), str(ey), timeout=5)
    if code != 0:
        raise DeviceError(err.decode(errors="replace").strip() or "ADB tap failed")
    _touched()


def multi_tap(points, hold=0.045, single_finger=False):
    """Tap points in 2-finger Protocol B bursts, using sequential slot-0 taps when close or single_finger=True."""
    if not points:
        return
    if _input is None or not getattr(_input, "writable", True):
        tap_path(points)
        return
    converted = [_dev_xy(x, y) for x, y in points]
    if not converted:
        return
    for ex, ey in converted:
        _mark(ex, ey)
    down_points = converted[:10]
    hold_s = max(0.038, hold)
    min_pair_sq = 260 * 260
    try:
        for start in range(0, len(down_points), 2):
            pair = down_points[start:start + 2]
            use_sequential = (
                single_finger
                or len(pair) == 1
                or ((pair[0][0] - pair[1][0]) ** 2 + (pair[0][1] - pair[1][1]) ** 2) < min_pair_sq
            )
            if use_sequential:
                for p_idx, (ex, ey) in enumerate(pair):
                    _finger_down(0, ex, ey)
                    time.sleep(hold_s)
                    _finger_up(0)
                    if p_idx + 1 < len(pair):
                        time.sleep(0.022)
            else:
                for slot, (ex, ey) in enumerate(pair):
                    _finger_down(slot, ex, ey)
                # Hold > 33 ms (one 30 fps frame) so Clash registers both stationary drops cleanly.
                time.sleep(hold_s)
                for slot in range(len(pair) - 1, -1, -1):
                    _finger_up(slot)
            if start + 2 < len(down_points):
                time.sleep(0.026)
    except Exception:
        release_all()
        raise


def tap_path(points):
    """Replay many deployment points through one reliable Android shell.

    A single ADB process avoids the large per-tap desktop overhead while every
    point remains an independent Android input gesture. This is used only for
    a recorded long troop-pouring path.
    """
    converted = [_display_xy(x, y) for x, y in points]
    if not converted:
        return
    for ex, ey in converted:
        _mark(ex, ey)
    # A small gap lets the game consume each independent down/up pair. Without
    # it, Android can dispatch a long burst faster than Clash's render/input
    # loop and coalesce or drop deployment taps. Support both toybox (float sleep)
    # and legacy toolbox (usleep) without ending the script on a failing sleep.
    pause_cmd = "; (sleep 0.025 2>/dev/null || usleep 25000 2>/dev/null || true); "
    script = pause_cmd.join(f"input touchscreen tap {ex} {ey}" for ex, ey in converted)
    code, _out, err = _adb("shell", script, timeout=max(10, len(converted) * 0.20))
    if code != 0:
        raise DeviceError(err.decode(errors="replace").strip() or "ADB deployment path failed")
    _touched()


def drag(x1, y1, x2, y2, duration=0.5, hold_end=0.2, steps=20):
    """Reliable single-finger swipe through Android's input service."""
    ex1, ey1 = _display_xy(x1, y1)
    ex2, ey2 = _display_xy(x2, y2)
    _mark(ex1, ey1)
    _mark(ex2, ey2)
    milliseconds = max(1, int(round((duration + hold_end) * 1000)))
    code, _out, err = _adb("shell", "input", "touchscreen", "swipe",
                           str(ex1), str(ey1), str(ex2), str(ey2), str(milliseconds), timeout=8)
    if code != 0:
        raise DeviceError(err.decode(errors="replace").strip() or "ADB swipe failed")
    _touched()


def _pinch_move(x0, y0, x1, y1):
    """Move both pinch fingers together in one SYN_REPORT frame (no unilateral 1-finger pan step)."""
    with _touch_lock:
        data = (
            _ev(_EV_ABS, _SLOT, 0) + _ev(_EV_ABS, _POS_X, x0) + _ev(_EV_ABS, _POS_Y, y0)
            + _ev(_EV_ABS, _SLOT, 1) + _ev(_EV_ABS, _POS_X, x1) + _ev(_EV_ABS, _POS_Y, y1)
            + _SYN
        )
        _send(data)
    _touched()


def pinch(r_from, r_to, seconds=0.5, steps=12):
    """Two fingers centred on the playable village diamond (above the troop bar), spread r_from -> r_to.
    Closing in zooms out, spreading zooms in."""
    if _input is None or not getattr(_input, "writable", True):
        raise DeviceError("pinch zoom requires Root permission in LDPlayer")
    if _fingers:
        release_all()
    mx, my = _input.max_x, _input.max_y
    cx, cy = mx // 2, int(my * 0.445)
    _mark(cx, cy)
    # Stagger ACTION_DOWN (slot 0) -> ACTION_POINTER_DOWN (slot 1) and reverse on release so Android/CoC
    # never coalesces both slots into one instant and misreads the gesture as a 1-finger sideways pan.
    _finger_down(0, max(0, cx - r_from), cy)
    try:
        time.sleep(0.03)
        _finger_down(1, min(mx, cx + r_from), cy)
        time.sleep(0.03)
        for i in range(1, steps + 1):
            r = int(r_from + (r_to - r_from) * i / steps)
            _pinch_move(max(0, cx - r), cy, min(mx, cx + r), cy)
            time.sleep(seconds / steps)
        time.sleep(0.10)
        _finger_up(1)
        time.sleep(0.03)
        _finger_up(0)
    finally:
        if _fingers:
            release_all()


def _ldconsole_zoom_out(passes):
    """Zoom out in background via LDPlayer's host ldconsole interface when Root/evdev is disabled."""
    adb_bin = str(config.get("adb_path") or "").strip()
    if not adb_bin:
        return False
    ldc = os.path.join(os.path.dirname(adb_bin), "ldconsole.exe")
    if not os.path.exists(ldc):
        return False
    from . import launcher
    idx = launcher.serial_index(config.get("device"))
    if idx is None:
        return False
    for _ in range(max(1, passes)):
        try:
            res = subprocess.run([ldc, "zoomOut", "--index", str(idx)], capture_output=True,
                                 timeout=4, creationflags=_NO_WINDOW)
        except (OSError, subprocess.TimeoutExpired):
            return False
        if res.returncode != 0:
            return False
        msg = (res.stdout + res.stderr).decode(errors="replace").lower()
        if any(tok in msg for tok in ("don't exist", "does not exist", "not exist", "not running", "error", "failed")):
            return False
        time.sleep(0.08)
    _touched()
    return True


def zoom_out(steps=10):
    """Zoom the village all the way out with staggered ADB pinch passes (or ldconsole fallback without Root)."""
    passes = 3 if steps >= 12 else (2 if steps >= 6 else 1)
    if _input is None or not getattr(_input, "writable", True):
        if _ldconsole_zoom_out(passes):
            return
        raise DeviceError("pinch zoom requires Root permission in LDPlayer")
    mx = _input.max_x
    # Three staggered wide-span closing pinches zoom a maxed-in village all the way out without
    # risking sideways camera drift from repeated simultaneous two-finger landings.
    for _ in range(passes):
        pinch(int(mx * 0.32), int(mx * 0.06), seconds=0.40, steps=12)
        time.sleep(0.08)


def zoom_wheel(delta):
    """A recorded Ctrl + mouse wheel event (delta in notches): scroll up zooms in, down zooms out."""
    if _input is None or not getattr(_input, "writable", True):
        return
    mx = _input.max_x
    span = int(mx * 0.03 * min(5, max(1, round(abs(delta)))))
    if delta > 0:
        pinch(int(mx * 0.08), int(mx * 0.08) + span, 0.2, 5)
    else:
        pinch(int(mx * 0.08) + span, int(mx * 0.08), 0.2, 5)


_touch_listeners = []


def add_touch_listener(fn):
    """fn(time, x, y) for every touch the bot makes (emulator pixels)."""
    _touch_listeners.append(fn)


def _mark(ex, ey):
    now = time.time()
    for fn in list(_touch_listeners):
        try:
            fn(now, ex, ey)
        except Exception:
            pass
    _marks[:] = [m for m in _marks if now - m[0] < 3.0][-30:]
    _marks.append((now, ex, ey))


def recent_touches(seconds=1.5):
    """[(age, x, y)] of the latest touches in emulator pixels (drawn into the recording)."""
    now = time.time()
    return [(now - t, x, y) for t, x, y in list(_marks) if now - t < seconds]
