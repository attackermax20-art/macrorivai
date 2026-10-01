"""User-facing activity log ("Home village detected", "Upgrading wall", ...).

Safe to call from any thread: messages go into a queue that the UI drains on its own thread.
"""
import queue
import time

_q = queue.Queue()


def log(msg):
    _q.put(f"{time.strftime('%H:%M:%S')}  {msg}")


def drain():
    """Return all pending lines (UI thread only)."""
    out = []
    try:
        while True:
            out.append(_q.get_nowait())
    except queue.Empty:
        return out
