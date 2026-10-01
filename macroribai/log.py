"""User-facing status: what the bot is doing now ("Home village detected", "Clicking attack button").

Safe to call from any thread: messages go into a queue that the UI drains on its own thread.
"""
import queue

_q = queue.Queue()


def log(msg):
    _q.put(msg)


def drain():
    """Return all pending lines (UI thread only)."""
    out = []
    try:
        while True:
            out.append(_q.get_nowait())
    except queue.Empty:
        return out
