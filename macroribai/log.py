"""User-facing status: what the bot is doing now ("Home village detected", "Clicking attack button").

Safe to call from any thread: messages go into a queue that the UI drains on its own thread.
Every line is also written to logs/macroribai.log (with time) so a run can be checked afterwards.
"""
from collections import deque
import os
import queue
import sys
import threading
import time

from . import config

_q = queue.Queue()
_last = ""
_file_lock = threading.Lock()
_recent = deque(maxlen=600)
_DEFAULT_LOG_DIR = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "logs", config.INSTANCE)
LOG_DIR = _DEFAULT_LOG_DIR
LOG_FILE = os.path.join(LOG_DIR, "macroribai.log")
MAX_BYTES = 2_000_000      # start a fresh file (keeping one old copy) when it gets this big


def _running_under_tests():
    # Runtime deps like torch import unittest transitively, so check the entrypoint, not sys.modules["unittest"].
    main_mod = sys.modules.get("__main__")
    pkg = getattr(main_mod, "__package__", None)
    main_file = getattr(main_mod, "__file__", "") or ""
    base = os.path.basename(main_file).lower()
    return pkg in ("unittest", "pytest") or base.startswith("test_") or "pytest" in sys.modules


def _write(msg):
    if _running_under_tests() and LOG_DIR == _DEFAULT_LOG_DIR:
        return
    entry = f"{time.strftime('%Y-%m-%d %H:%M:%S')}  {msg}"
    with _file_lock:
        _recent.append(entry)
        try:
            os.makedirs(LOG_DIR, exist_ok=True)
            if os.path.exists(LOG_FILE) and os.path.getsize(LOG_FILE) > MAX_BYTES:
                os.replace(LOG_FILE, LOG_FILE + ".old")
            with open(LOG_FILE, "a", encoding="utf-8") as f:
                f.write(entry + "\n")
        except OSError:
            pass     # logging must never break the bot


def recent_lines():
    """Return recent timestamped status lines recorded in this process."""
    with _file_lock:
        return list(_recent)


_hooks = []


def add_hook(fn):
    """fn(msg) is called for every status line (the history log picks its lines from them)."""
    _hooks.append(fn)


def log(msg):
    global _last
    _last = msg
    _q.put(msg)
    _write(msg)
    for fn in _hooks:
        try:
            fn(msg)
        except Exception:
            pass     # never let a hook break the bot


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
