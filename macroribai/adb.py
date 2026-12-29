"""ADB wrapper for LDPlayer: screenshot, tap, swipe. All coords are emulator pixels."""
import subprocess
import threading

import cv2
import numpy as np

from . import config

_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)


class AdbError(RuntimeError):
    pass


class Adb:
    def __init__(self, adb_path=None, device=None):
        self.adb_path = adb_path or config.get("adb_path")
        self.device = device or config.get("device")
        self._shell = None
        self._shell_lock = threading.Lock()

    def _run(self, *args, timeout=10):
        cmd = [self.adb_path, "-s", self.device, *args]
        try:
            res = subprocess.run(cmd, capture_output=True, timeout=timeout, creationflags=_NO_WINDOW)
        except (OSError, subprocess.TimeoutExpired) as e:
            raise AdbError(f"adb failed: {e}") from e
        if res.returncode != 0:
            raise AdbError(res.stderr.decode(errors="replace").strip() or "adb returned non-zero")
        return res.stdout

    def is_connected(self):
        try:
            out = subprocess.run([self.adb_path, "devices"], capture_output=True, timeout=10,
                                 creationflags=_NO_WINDOW).stdout.decode(errors="replace")
        except (OSError, subprocess.TimeoutExpired):
            return False
        return any(line.split("\t")[:2] == [self.device, "device"] for line in out.splitlines())

    def screenshot(self):
        """Return the emulator screen as a BGR numpy array."""
        raw = self._run("exec-out", "screencap", "-p")
        img = cv2.imdecode(np.frombuffer(raw, np.uint8), cv2.IMREAD_COLOR)
        if img is None:
            raise AdbError("screencap returned no image")
        return img

    # --- input: goes through one persistent shell so commands have low latency ---

    def _send(self, line):
        with self._shell_lock:
            if self._shell is None or self._shell.poll() is not None:
                self._shell = subprocess.Popen(
                    [self.adb_path, "-s", self.device, "shell"],
                    stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                    creationflags=_NO_WINDOW)
            try:
                self._shell.stdin.write((line + "\n").encode())
                self._shell.stdin.flush()
            except OSError as e:
                proc = self._shell
                self._shell = None
                try:
                    if proc and proc.poll() is None:
                        proc.terminate()
                        proc.wait(timeout=1.0)
                except (OSError, subprocess.TimeoutExpired):
                    pass
                raise AdbError(f"adb shell write failed: {e}") from e

    def tap(self, x, y):
        self._send(f"input tap {int(x)} {int(y)}")

    def swipe(self, x1, y1, x2, y2, duration_ms=300):
        self._send(f"input swipe {int(x1)} {int(y1)} {int(x2)} {int(y2)} {int(duration_ms)}")

    def close(self):
        with self._shell_lock:
            proc = self._shell
            self._shell = None
            if proc and proc.poll() is None:
                try:
                    if proc.stdin is not None:
                        proc.stdin.close()
                except OSError:
                    pass
                try:
                    proc.terminate()
                    proc.wait(timeout=1.0)
                except (OSError, subprocess.TimeoutExpired):
                    try:
                        proc.kill()
                        proc.wait(timeout=1.0)
                    except (OSError, subprocess.TimeoutExpired):
                        pass
