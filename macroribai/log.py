"""User-facing status: what the bot is doing now ("Home village detected", "Clicking attack button").

Safe to call from any thread: messages go into a queue that the UI drains on its own thread.
"""
import queue

_q = queue.Queue()
_last = ""


def log(msg):
    global _last
    _last = msg
    _q.put(msg)


def last():
    """The most recent status line (any thread; used by the emergency recorder)."""
    return _last


def drain():
    """Return all pending lines (UI thread only)."""
    out = []
    try:
        while True:
            out.append(_q.get_nowait())
    except queue.Empty:
        return out
