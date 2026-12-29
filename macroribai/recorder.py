"""Emergency recorder: keeps the last 5 minutes of the screen in memory (1080p, JPEG frames)
and writes them to a sharp MJPG .avi when asked (Ctrl+Shift+R, or when the bot stops on an error).
Each frame also shows the time, the mouse cursor and the bot's current status, so mistakes are easy
to follow. In background mode (ADB) the frames are the ones the bot itself looked at, with a red
circle where it touched the game.
"""
import collections
import ctypes
import ctypes.wintypes as W
import os
import threading
import time

import cv2
import mss
import numpy as np

from . import config, device

FPS = 5
SECONDS = 300     # last 5 minutes
VIDEO_FPS = 12          # background mode: enough detail for diagnosis without excessive RAM
VIDEO_SIZE = (1280, 720)    # background mode: size of the saved video (the live video is smaller and is scaled up)
VIDEO_BUFFER_SIZE = (640, 360)  # keep in-memory JPEGs compact even when the live ADB stream runs at 720p
VIDEO_JPEG = 80         # background mode: quality of the frames kept in memory
VIDEO_MEMORY_LIMIT = 180 * 1024 * 1024  # hard ceiling for buffered background-video JPEGs
SIZE = (1920, 1080)
JPEG_QUALITY = 90       # frames kept in memory
VIDEO_QUALITY = 95      # MJPG quality in the saved file (no blurry video codec)
MAX_RECORDINGS = 10     # keep only the newest emergency recordings per bot folder
# every bot (every LDPlayer) keeps its videos in its own folder: recordings/emulator-5554, recordings/emulator-5560...
BOT_KEY = config.INSTANCE or config._safe(config.get("device") or "bot")
OUT_DIR = os.path.join(config.ROOT, "recordings", BOT_KEY)


def cleanup_old_recordings(folder=None, keep=MAX_RECORDINGS):
    """Keep only the newest `keep` saved recordings (.mp4 / .avi) in `folder` so disk space never fills up."""
    target = folder or OUT_DIR
    if keep < 1 or not os.path.isdir(target):
        return 0
    entries = []
    try:
        for name in os.listdir(target):
            low = name.lower()
            if not (low.startswith("macroribai_") and low.endswith((".mp4", ".avi"))):
                continue
            full = os.path.join(target, name)
            try:
                if os.path.isfile(full):
                    entries.append((os.path.getmtime(full), name, full))
            except OSError:
                continue
    except OSError:
        return 0
    entries.sort(reverse=True)
    removed = 0
    for _mtime, _name, full in entries[keep:]:
        try:
            os.remove(full)
            removed += 1
        except OSError:
            pass
    return removed


class _Mp4Writer:
    """H.264 mp4 through PyAV: small files and quick to write, so a 5 minute video at 16 fps is ready in seconds."""

    def __init__(self, base):
        import av
        self.av = av
        self.path = base + ".mp4"
        self.container = av.open(self.path, "w")
        try:
            self.stream = self.container.add_stream("libx264", rate=VIDEO_FPS)
            self.stream.width, self.stream.height = VIDEO_SIZE
            self.stream.pix_fmt = "yuv420p"
            # Open eagerly with bounded threads so low-memory/libx264 errors trigger the AVI fallback in _open_writer.
            self.stream.options = {"preset": "veryfast", "crf": "22", "threads": "2"}
            self.stream.codec_context.open()
        except Exception:
            try:
                self.container.close()
            except Exception:
                pass
            if os.path.exists(self.path):
                try:
                    os.remove(self.path)
                except OSError:
                    pass
            raise

    def write(self, img):
        for pkt in self.stream.encode(self.av.VideoFrame.from_ndarray(img, format="bgr24")):
            self.container.mux(pkt)

    def close(self):
        try:
            for pkt in self.stream.encode():
                self.container.mux(pkt)
        finally:
            self.container.close()


class _AviWriter:
    """Fallback without PyAV: sharp MJPG (big files)."""

    def __init__(self, base):
        self.path = base + ".avi"
        self.out = cv2.VideoWriter(self.path, cv2.VideoWriter_fourcc(*"MJPG"), VIDEO_FPS, VIDEO_SIZE)
        if not self.out.isOpened():
            raise RuntimeError(f"Could not open video writer: {self.path}")
        self.out.set(cv2.VIDEOWRITER_PROP_QUALITY, VIDEO_QUALITY)

    def write(self, img):
        self.out.write(img)

    def close(self):
        self.out.release()


def _open_writer(base):
    try:
        return _Mp4Writer(base)
    except Exception:
        return _AviWriter(base)


class Recorder:
    def __init__(self, status_fn=None):
        """status_fn() -> str shown on every frame (e.g. the bot's current status)."""
        self.status_fn = status_fn or (lambda: "")
        self.frames = collections.deque(maxlen=FPS * SECONDS)   # (timestamp, jpeg bytes)
        self.vframes = collections.deque()        # background mode: (time, jpeg of the plain emulator frame)
        self.status = collections.deque(maxlen=6000)    # (time, status text)
        self.touches = collections.deque(maxlen=6000)   # (time, x, y) of the bot's touches
        self._vlast = 0.0
        self._vbytes = 0
        self._lock = threading.Lock()
        self._stop = threading.Event()
        self._thread = None
        self._active = threading.Event()   # capturing right now
        self.saving = threading.Event()

    def begin(self):
        """Start a fresh recording (called on Play). Old frames are dropped."""
        cleanup_old_recordings()
        with self._lock:
            self.frames.clear()
            self.vframes.clear()
            self._vbytes = 0
        self._active.set()
        if self._thread is None:
            self._thread = threading.Thread(target=self._run, daemon=True)
            self._thread.start()

    def end(self):
        """Stop capturing (bot stopped) but keep the last minute so it can still be saved."""
        self._active.clear()

    def stop(self):
        self._stop.set()
        self._active.set()   # wake the thread so it can exit
        thread = self._thread
        if thread is not None and thread.is_alive():
            thread.join(timeout=2.0)
        self._thread = None

    def _run(self):
        user32 = ctypes.windll.user32
        pt = W.POINT()
        with mss.mss() as sct:
            mon = sct.monitors[0] if len(sct.monitors) > 0 else sct.monitors[1]   # virtual desktop (all screens)
            sx, sy = SIZE[0] / max(1, mon["width"]), SIZE[1] / max(1, mon["height"])
            next_t = time.time()
            while not self._stop.is_set():
                if not self._active.is_set():
                    self._active.wait()
                    next_t = time.time()
                    continue
                if device.on():             # background mode: push() records what the bot sees instead
                    time.sleep(0.3)
                    next_t = time.time()
                    continue
                try:
                    img = np.asarray(sct.grab(mon))[:, :, :3]
                    if img.shape[1] != SIZE[0] or img.shape[0] != SIZE[1]:
                        img = cv2.resize(img, SIZE, interpolation=cv2.INTER_AREA)
                    else:
                        img = img.copy()
                    user32.GetCursorPos(ctypes.byref(pt))
                    cx, cy = int((pt.x - mon["left"]) * sx), int((pt.y - mon["top"]) * sy)
                    cv2.circle(img, (cx, cy), 9, (0, 0, 255), 2)          # mouse position
                    cv2.circle(img, (cx, cy), 2, (0, 0, 255), -1)
                    now = time.time()
                    label = time.strftime("%H:%M:%S", time.localtime(now)) + f".{int(now % 1 * 10)}  " \
                        + (self.status_fn() or "")
                    cv2.rectangle(img, (0, 0), (SIZE[0], 34), (0, 0, 0), -1)
                    cv2.putText(img, label, (10, 24), cv2.FONT_HERSHEY_SIMPLEX, 0.7, (255, 255, 255), 2,
                                cv2.LINE_AA)
                    ok, jpg = cv2.imencode(".jpg", img, [cv2.IMWRITE_JPEG_QUALITY, JPEG_QUALITY])
                    if ok:
                        with self._lock:
                            self.frames.append((now, jpg.tobytes()))
                except Exception:
                    time.sleep(0.5)      # e.g. screen locked; try again
                next_t += 1 / FPS
                delay = next_t - time.time()
                if delay > 0:
                    time.sleep(delay)
                else:
                    next_t = time.time()  # running behind: don't try to catch up

    # ---- background mode (ADB): live video + a timeline of statuses and touches, put together when saving ----
    def note_status(self, msg):
        self.status.append((time.time(), str(msg)))

    def note_touch(self, t, x, y):
        self.touches.append((t, x, y))

    def push_video(self, frame, t):
        """One frame of the live video of the emulator (about 30 a second; at most VIDEO_FPS are kept)."""
        if not self._active.is_set() or t - self._vlast < 1.0 / VIDEO_FPS - 0.005:
            return
        self._keep(frame, t)

    def push(self, frame):
        """A screenshot the bot took (only used when there is no live video, e.g. no decoder)."""
        if self._active.is_set() and time.time() - self._vlast > 3.0:
            self._keep(frame, time.time())

    def _keep(self, frame, t):
        if frame.shape[1] > VIDEO_BUFFER_SIZE[0] or frame.shape[0] > VIDEO_BUFFER_SIZE[1]:
            frame = cv2.resize(frame, VIDEO_BUFFER_SIZE, interpolation=cv2.INTER_AREA)
        ok, jpg = cv2.imencode(".jpg", frame, [cv2.IMWRITE_JPEG_QUALITY, VIDEO_JPEG])
        if ok:
            data = jpg.tobytes()
            with self._lock:
                self._vlast = t
                self.vframes.append((t, data))
                self._vbytes += len(data)
                while self.vframes and (t - self.vframes[0][0] > SECONDS + 5
                                        or self._vbytes > VIDEO_MEMORY_LIMIT):
                    _old_t, old = self.vframes.popleft()
                    self._vbytes -= len(old)

    def _save_video(self, vf):
        """Constant-speed video from the kept frames: every moment shows the latest frame at that time, the time,
        what the bot was doing, and a red circle where it touched."""
        st, tc = list(self.status), list(self.touches)
        t_end = min(time.time(), max([vf[-1][0]] + [x[0] for x in st[-1:]] + [x[0] for x in tc[-1:]]))
        t_start = max(vf[0][0], t_end - SECONDS)
        os.makedirs(OUT_DIR, exist_ok=True)
        writer = _open_writer(os.path.join(OUT_DIR, time.strftime("macroribai_%Y%m%d_%H%M%S")))
        path = writer.path
        i = j = 0
        cached, base = -1, None
        try:
            for k in range(int((t_end - t_start) * VIDEO_FPS) + 1):
                t = t_start + k / VIDEO_FPS
                while i + 1 < len(vf) and vf[i + 1][0] <= t:
                    i += 1
                while j + 1 < len(st) and st[j + 1][0] <= t:
                    j += 1
                if i != cached:
                    decoded = cv2.imdecode(np.frombuffer(vf[i][1], np.uint8), cv2.IMREAD_COLOR)
                    if decoded is None:
                        continue
                    base = decoded
                    if base.shape[1] != VIDEO_SIZE[0] or base.shape[0] != VIDEO_SIZE[1]:
                        base = cv2.resize(base, VIDEO_SIZE, interpolation=cv2.INTER_CUBIC)
                    cached = i
                if base is None:
                    continue
                img = base.copy()
                for tt, x, y in tc:                              # touches of the last 1.2 s
                    if t - 1.2 <= tt <= t:
                        px, py = int(x * VIDEO_SIZE[0] / 1920), int(y * VIDEO_SIZE[1] / 1080)
                        cv2.circle(img, (px, py), 14, (0, 0, 255), 3)
                        cv2.circle(img, (px, py), 3, (0, 0, 255), -1)
                label = time.strftime("%H:%M:%S", time.localtime(t)) + f".{int(t % 1 * 10)}  " \
                    + (st[j][1] if st and st[j][0] <= t else "")
                cv2.rectangle(img, (0, 0), (VIDEO_SIZE[0], 30), (0, 0, 0), -1)
                cv2.putText(img, label, (10, 22), cv2.FONT_HERSHEY_SIMPLEX, 0.65, (255, 255, 255), 2, cv2.LINE_AA)
                writer.write(img)
        finally:
            writer.close()
        return path

    def save(self):
        """Write the buffered minute to recordings/macroribai_YYYYmmdd_HHMMSS.avi (sharp MJPG). Returns path or None."""
        with self._lock:
            frames = list(self.frames)
            vf = list(self.vframes)
        if vf:                                           # background mode: video
            path = self._save_video(vf)
            cleanup_old_recordings()
            return path
        if not frames:
            return None
        os.makedirs(OUT_DIR, exist_ok=True)
        path = os.path.join(OUT_DIR, time.strftime("macroribai_%Y%m%d_%H%M%S.avi"))
        span = frames[-1][0] - frames[0][0]
        fps = max(1.0, (len(frames) - 1) / span) if span > 0 else FPS   # real capture rate -> real-time video
        out = cv2.VideoWriter(path, cv2.VideoWriter_fourcc(*"MJPG"), fps, SIZE)
        if not out.isOpened():
            out.release()
            return None
        out.set(cv2.VIDEOWRITER_PROP_QUALITY, VIDEO_QUALITY)
        try:
            for _, jpg in frames:
                img = cv2.imdecode(np.frombuffer(jpg, np.uint8), cv2.IMREAD_COLOR)
                if img is not None:
                    out.write(img)
        finally:
            out.release()
        cleanup_old_recordings()
        return path
