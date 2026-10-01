"""Run statistics for the user: running time, attacks, walls upgraded.

'run' = since Play was pressed (until it stops); 'total' = all runs together (saved in settings).
"""
import threading
import time

from . import config

_lock = threading.Lock()
_run = {"seconds": 0.0, "attacks": 0, "walls": 0, "gold_spent": 0, "elixir_spent": 0}
_started = None          # time.time() while running, else None


def start():
    """Play pressed: a new run begins."""
    global _started
    with _lock:
        _run.update(seconds=0.0, attacks=0, walls=0, gold_spent=0, elixir_spent=0)
        _started = time.time()


def stop():
    """Bot stopped: add this run's time to the all-time total."""
    global _started
    with _lock:
        if _started is None:
            return
        elapsed = time.time() - _started
        _run["seconds"] += elapsed
        _started = None
    _add_total(seconds=elapsed)
    _save_last()


def attack_done():
    with _lock:
        _run["attacks"] += 1
    _add_total(attacks=1)
    _save_last()


def walls_upgraded(n, resource=None, cost=0):
    """n walls upgraded, paid `cost` of `resource` ("gold"/"elixir")."""
    if n <= 0:
        return
    with _lock:
        _run["walls"] += n
        if resource in ("gold", "elixir"):
            _run[f"{resource}_spent"] += cost
    _add_total(walls=n)
    _save_last()


def _save_last():
    """Keep this run on disk (shown as 'Last run' after a restart / shutdown)."""
    with _lock:
        run = dict(_run)
        if _started is not None:
            run["seconds"] += time.time() - _started
    run["ended"] = time.strftime("%Y-%m-%d %H:%M")
    config.update(stats_last_run=run)


def _add_total(seconds=0.0, attacks=0, walls=0):
    t = dict(config.get("stats_total") or {"seconds": 0.0, "attacks": 0, "walls": 0})
    t["seconds"] = t.get("seconds", 0.0) + seconds
    t["attacks"] = t.get("attacks", 0) + attacks
    t["walls"] = t.get("walls", 0) + walls
    config.update(stats_total=t)


def reset_total():
    config.update(stats_total={"seconds": 0.0, "attacks": 0, "walls": 0})


def snapshot():
    """{"run": {...}, "total": {...}} with seconds, attacks, walls, per_hour, min_per_wall, running."""
    with _lock:
        run = dict(_run)
        live = time.time() - _started if _started is not None else 0.0
        running = _started is not None
    run["seconds"] += live
    if not running and not run["seconds"]:          # app reopened: show the last run from disk
        run = dict(config.get("stats_last_run") or run)
    run.setdefault("ended", None)
    run.setdefault("gold_spent", 0)
    run.setdefault("elixir_spent", 0)
    total = dict(config.get("stats_total") or {"seconds": 0.0, "attacks": 0, "walls": 0})
    total["seconds"] = total.get("seconds", 0.0) + live
    for d in (run, total):
        hours = d["seconds"] / 3600
        d["per_hour"] = d["attacks"] / hours if hours > 0 else 0.0
        d["walls_per_hour"] = d["walls"] / hours if hours > 0 else 0.0
        d["min_per_wall"] = (d["seconds"] / 60) / d["walls"] if d["walls"] else None
    return {"run": run, "total": total, "running": running}


def fmt_time(seconds):
    m = int(seconds // 60)
    return f"{m // 60}h {m % 60:02d}m" if m >= 60 else f"{m}m {int(seconds % 60):02d}s"
