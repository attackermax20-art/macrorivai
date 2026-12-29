"""Lightweight stdlib-free-of-UI crash guardian for active Macroribai bot processes."""
import ctypes
import time

from . import launcher

IDLE_EXIT_SECONDS = 60.0
POLL_SECONDS = 4.0


def main():
    mutex = ctypes.windll.kernel32.CreateMutexW(None, False, launcher.WATCHDOG_MUTEX)
    if ctypes.windll.kernel32.GetLastError() == 183:  # ERROR_ALREADY_EXISTS
        if mutex:
            ctypes.windll.kernel32.CloseHandle(mutex)
        return
    idle_since = None
    try:
        while True:
            try:
                launcher.check_crashed_bots()
                active = launcher.has_active_watchdogs()
            except Exception:
                active = True
            if active:
                idle_since = None
            else:
                idle_since = idle_since or time.monotonic()
                if time.monotonic() - idle_since >= IDLE_EXIT_SECONDS:
                    return
            time.sleep(POLL_SECONDS)
    finally:
        if mutex:
            ctypes.windll.kernel32.CloseHandle(mutex)


if __name__ == "__main__":
    main()
