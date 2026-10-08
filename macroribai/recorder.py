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
SIZE = (1920, 1080)
JPEG_QUALITY = 90       # frames kept in memory
VIDEO_QUALITY = 95      # MJPG quality in the saved file (no blurry video codec)
OUT_DIR = os.path.join(config.ROOT, "recordings", config.INSTANCE)


class Recorder:
    def __init__(self, status_fn=None):
        """status_fn() -> str shown on every frame (e.g. the bot's current status)."""
        self.status_fn = status_fn or (lambda: "")
        self.frames = collections.deque(maxlen=FPS * SECONDS)   # (timestamp, jpeg bytes)
        self._lock = threading.Lock()
        self._stop = threading.Event()
        self._thread = None
        self._active = threading.Event()   # capturing right now
        self.saving = threading.Event()

    def begin(self):
        """Start a fresh recording (called on Play). Old frames are dropped."""
        with self._lock:
            self.frames.clear()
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

    def _run(self):
        user32 = ctypes.windll.user32
        pt = W.POINT()
        with mss.mss() as sct:
            mon = sct.monitors[1]   # primary screen
            sx, sy = SIZE[0] / mon["width"], SIZE[1] / mon["height"]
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

    def push(self, frame):
        """Background mode: one emulator frame the bot just looked at (called for every new frame)."""
        if not self._active.is_set():
            return
        img = frame if frame.shape[1] == SIZE[0] and frame.shape[0] == SIZE[1] else             cv2.resize(frame, SIZE, interpolation=cv2.INTER_AREA)
        img = img.copy()
        sx, sy = SIZE[0] / frame.shape[1], SIZE[1] / frame.shape[0]
        for age, x, y in device.recent_touches():            # where the bot touched the game
            cv2.circle(img, (int(x * sx), int(y * sy)), 18, (0, 0, 255), 3)
            cv2.circle(img, (int(x * sx), int(y * sy)), 3, (0, 0, 255), -1)
        now = time.time()
        label = time.strftime("%H:%M:%S", time.localtime(now)) + f".{int(now % 1 * 10)}  " + (self.status_fn() or "")
        cv2.rectangle(img, (0, 0), (SIZE[0], 34), (0, 0, 0), -1)
        cv2.putText(img, label, (10, 24), cv2.FONT_HERSHEY_SIMPLEX, 0.7, (255, 255, 255), 2, cv2.LINE_AA)
        ok, jpg = cv2.imencode(".jpg", img, [cv2.IMWRITE_JPEG_QUALITY, JPEG_QUALITY])
        if ok:
            with self._lock:
                self.frames.append((now, jpg.tobytes()))
                while self.frames and now - self.frames[0][0] > SECONDS:
                    self.frames.popleft()

    def save(self):
        """Write the buffered minute to recordings/macroribai_YYYYmmdd_HHMMSS.avi (sharp MJPG). Returns path or None."""
        with self._lock:
            frames = list(self.frames)
        if not frames:
            return None
        os.makedirs(OUT_DIR, exist_ok=True)
        path = os.path.join(OUT_DIR, time.strftime("macroribai_%Y%m%d_%H%M%S.avi"))
        span = frames[-1][0] - frames[0][0]
        fps = max(1.0, (len(frames) - 1) / span) if span > 0 else FPS   # real capture rate -> real-time video
        out = cv2.VideoWriter(path, cv2.VideoWriter_fourcc(*"MJPG"), fps, SIZE)
        out.set(cv2.VIDEOWRITER_PROP_QUALITY, VIDEO_QUALITY)
        try:
            for _, jpg in frames:
                out.write(cv2.imdecode(np.frombuffer(jpg, np.uint8), cv2.IMREAD_COLOR))
        finally:
            out.release()
        return path
