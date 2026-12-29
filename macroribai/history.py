"""History log for the user: logs/history_log.txt - a readable story of every session (what was found, attacked,
gained, upgraded, why it stopped) ending with a summary report. Separate from logs/macroribai.log, which is
the technical log.
"""
import json
import os
import threading
import time
import unicodedata

from . import config, log

HISTORY_FILE = os.path.join(log.LOG_DIR, "history_log.txt")
SNAPSHOT = os.path.join(log.LOG_DIR, "history_last.json")     # numbers of the current / last session
MARKER = os.path.join(log.LOG_DIR, "history_open.json")     # exists while a session is running
LOG_FILE = HISTORY_FILE      # same name the Settings log viewer uses
MAX_BYTES = 5_000_000
WIDTH = 78
ICON = {"gold": "🪙", "elixir": "🧪", "dark": "🟣"}
_lock = threading.RLock()
_session = None            # the running session's numbers, or None
_prev_mine = None          # my loot at the previous attack (for the storage gain)
_walls = []                # [(resource, walls, price each)] waiting for the next summary box
_problem = ""              # the last "... - stopped" / error line of the session
_day = None


# ---------------------------------------------------------------------------------------------
# writing
# ---------------------------------------------------------------------------------------------
def _write(text):
    global _day
    try:
        with _lock:
            os.makedirs(log.LOG_DIR, exist_ok=True)
            if os.path.exists(HISTORY_FILE) and os.path.getsize(HISTORY_FILE) > MAX_BYTES:
                os.replace(HISTORY_FILE, HISTORY_FILE + ".old")
            today = time.strftime("%Y-%m-%d")
            lines = []
            if today != _day:
                _day = today
                lines += ["", "═" * WIDTH, f"  📅  {time.strftime('%A, %d %B %Y')}", "═" * WIDTH]
            lines.append(text)
            with open(HISTORY_FILE, "a", encoding="utf-8") as f:
                f.write("\n".join(lines) + "\n")
    except OSError:
        pass     # logging must never break the bot


def _stamp():
    return time.strftime("%I:%M:%S %p")


def event(icon, label, text=""):
    """One line: time · icon label · text."""
    _write(f"{_stamp()}   {icon} {label:<15}{text}".rstrip())


def _cw(text):
    """Columns the text takes: emoji and wide symbols count 2 (monospace editors draw them double width)."""
    w = 0
    for i, c in enumerate(text):
        nxt = text[i + 1] if i + 1 < len(text) else ""
        if c in "\ufe0f\u200d":
            continue
        w += 2 if (nxt == "\ufe0f" or unicodedata.east_asian_width(c) in ("W", "F") or ord(c) >= 0x1F000) else 1
    return w


def _wrap(text, room):
    """Split a row at spaces so every piece fits `room` columns; the rest continues on the next line, indented."""
    out, cur = [], ""
    for word in text.split(" "):
        trial = f"{cur} {word}" if cur else word
        if cur and _cw(trial) > room:
            out.append(cur)
            cur = "    " + word
        else:
            cur = trial
    out.append(cur)
    return out


def _box(title, rows, foot=None):
    """A closed box with a title and rows; a row that is too long continues on the next line."""
    inner = WIDTH - 2

    def row(text):
        pieces = _wrap(text, inner - 3) if text else [""]
        return ["│ " + p + " " * max(0, inner - 1 - _cw(p)) + "│" for p in pieces]

    out = ["", "┌" + "─" * inner + "┐"] + row(title) + ["├" + "─" * inner + "┤"]
    for r in rows:
        out += row(r)
    if foot:
        out += ["├" + "─" * inner + "┤"]
        for r in foot:
            out += row(r)
    out += ["└" + "─" * inner + "┘"]
    _write("\n".join(out))


def _n(v):
    return f"{v:,}" if v is not None else "?"


def _short(v):
    a = abs(v)
    if a >= 1_000_000:
        s = f"{a / 1_000_000:.2f}".rstrip("0").rstrip(".") + "M"
    elif a >= 1_000:
        s = f"{a / 1_000:.1f}".rstrip("0").rstrip(".") + "K"
    else:
        s = str(a)
    return ("+" if v > 0 else "-" if v < 0 else "") + s


def _loot(d, sep="   "):
    keys = [k for k in ("gold", "elixir", "dark") if k in d] or ["gold", "elixir", "dark"]
    return sep.join(f"{ICON[k]} {_n(d.get(k))}" for k in keys)


def _dur(seconds):
    s = int(seconds)
    return f"{s // 3600}h {s % 3600 // 60:02d}m {s % 60:02d}s"


# ---------------------------------------------------------------------------------------------
# session
# ---------------------------------------------------------------------------------------------
def _save_snapshot(reason="", ended=None):
    """Keep the session's numbers on disk: the History page shows them without reading the whole log."""
    with _lock:
        s = _session
        if not s:
            return
        payload = {"running": ended is None, "t0": s["t0"], "seconds": (ended or time.time()) - s["t0"],
                   "started": s["started"], "ended": ended and time.strftime("%I:%M:%S %p"),
                   "reason": reason, "attacks": s["attacks"], "searches": s["searches"], "loot": s["loot"],
                   "peak": {k: list(v) for k, v in s["peak"].items()}, "peak_total": list(s["peak_total"][:2]),
                   "walls": s["walls"], "gold_spent": s["gold_spent"], "elixir_spent": s["elixir_spent"],
                   "mine0": s["mine0"], "mine1": s["mine1"]}
    try:
        config.atomic_write_json(SNAPSHOT, payload, indent=None)
    except (OSError, TypeError):
        pass


def last_session():
    """The current or last session's numbers (dict), or None."""
    try:
        with open(SNAPSHOT, encoding="utf-8") as f:
            d = json.load(f)
    except (OSError, ValueError):
        return None
    if d.get("running"):
        d["seconds"] = time.time() - d["t0"]
    return d


def tail_lines(path, max_lines=400, max_bytes=262_144):
    """Read at most the last `max_lines` lines from `path` without loading multi-MB logs."""
    try:
        size = os.path.getsize(path)
        start = max(0, size - max_bytes)
        with open(path, "rb") as f:
            if start:
                f.seek(start)
            raw = f.read()
    except OSError:
        return []
    text = raw.decode("utf-8", errors="replace")
    lines = text.splitlines(keepends=True)
    if start and lines:
        lines = lines[1:]   # drop partial line when seeked into the middle of the file
    return lines[-max_lines:]


def recent_events(n=7):
    """The last n event lines of the history file (lines that start with a time)."""
    lines = tail_lines(HISTORY_FILE, max_lines=400, max_bytes=262_144)
    ev = [ln.rstrip("\r\n") for ln in lines if ln[:2].isdigit() and ln[8:12].strip() in ("AM", "PM")]
    return ev[-n:]


def _mark():
    """Remember the running session on disk, so a crash / PC shutdown still leaves a note next time."""
    with _lock:
        if not _session:
            return
        payload = {"started": _session["started"], "attacks": _session["attacks"], "last": _stamp()}
    try:
        config.atomic_write_json(MARKER, payload, indent=None)
    except (OSError, TypeError):
        pass


def recover():
    """At app start: if the last session never wrote its report (app closed, PC turned off, crash), say so."""
    try:
        with open(MARKER, encoding="utf-8") as f:
            m = json.load(f)
        os.remove(MARKER)
    except (OSError, ValueError):
        return
    event("⚠️", "Interrupted", f"the session started {m.get('started')} ended without a report "
                               f"(app closed or PC turned off) · {m.get('attacks', 0)} attacks done, last seen {m.get('last')}")
    _write("")



def session_start(info):
    """info: {"looking": text, "attack": text, "extra": [text, ...]} shown in the start box."""
    global _session, _prev_mine, _walls, _problem
    with _lock:
        if _session:
            session_end("The previous session never closed")
        _session = {"t0": time.time(), "attacks": 0, "searches": 0, "searches_now": 0, "loot": dict.fromkeys(ICON, 0),
                    "peak": dict.fromkeys(ICON, (0, "")), "peak_total": (0, "", {}), "walls": 0,
                    "gold_spent": 0, "elixir_spent": 0, "started": _stamp(), "mine0": None, "mine1": None}
        _prev_mine, _walls, _problem = None, [], ""
        rows = [f"🎯 Looking for  {info.get('looking', '-')}", f"⚔️ Attack       {info.get('attack', '-')}"]
        rows += [f"{x}" for x in info.get("extra", [])]
        _box(f"🟢 SESSION STARTED · {_stamp()}", rows)
        _mark()
        _save_snapshot()


def village(mine):
    """My own loot at home (read before each attack) + how much the storages gained since the last attack."""
    global _prev_mine
    with _lock:
        if not _session:
            return
        event("🏡", "Village", _loot(mine))
        now = {k: mine.get(k) for k in ICON}
        if _session["mine0"] is None and any(v is not None for v in now.values()):
            _session["mine0"] = now                    # where my storages stood when the bot started
        if any(v is not None for v in now.values()):
            _session["mine1"] = {k: (now[k] if now[k] is not None else (_session["mine1"] or {}).get(k)) for k in ICON}
        _save_snapshot()
        if _prev_mine:
            gains = {k: (mine[k] - _prev_mine[k]) for k in ICON if mine.get(k) is not None and _prev_mine.get(k) is not None}
            if gains:
                event("📈", "Storage gain", "   ".join(f"{ICON[k]} {_short(v)}" for k, v in gains.items()))
        _prev_mine = {k: mine.get(k) for k in ICON}


def base_seen():
    with _lock:
        if _session:
            _session["searches"] += 1
            _session["searches_now"] += 1


def attack(found, recording=""):
    """An attack was deployed on a base with this loot (found = {"gold", ...} or None)."""
    if not _session:
        return
    s = _session
    s["attacks"] += 1
    searches = max(1, s["searches_now"])
    s["searches_now"] = 0
    when = time.strftime("%I:%M %p")
    if isinstance(found, dict):
        total = 0
        for k in ICON:
            v = found.get(k) or 0
            s["loot"][k] += v
            total += v
            if v > s["peak"][k][0]:
                s["peak"][k] = (v, when)
        if total > s["peak_total"][0]:
            s["peak_total"] = (total, when, {k: found.get(k) or 0 for k in ICON})
    tail = f"   ({searches} search{'es' if searches != 1 else ''}" + (f" · {recording}" if recording else "") + ")"
    _mark()
    _save_snapshot()
    event("⚔️", f"Attack #{s['attacks']}", (_loot(found) if isinstance(found, dict) else "loot unknown") + tail)


def battle_end(kind, pct=None, target=None):
    """kind: 'surrendered' (ended at the target %) or 'finished' (played to the end)."""
    if not _session:
        return
    if kind == "surrendered":
        text = f"Surrendered at {pct}%" + (f"  (target {target}%)" if target else "")
    else:
        text = "Played to the end" + (f" · {pct}%" if pct is not None else "")
    event("💥", "Battle ended", text)


def wall_upgraded(n, resource, each):
    with _lock:
        _walls.append((resource, n, each))


def flush_walls():
    """Print the wall upgrades since the last summary as one box."""
    with _lock:
        todo, _walls[:] = list(_walls), []
    if not todo:
        return
    rows, total_walls, spent = [], 0, {"gold": 0, "elixir": 0}
    for res in ("gold", "elixir"):
        mine = [(n, each) for r, n, each in todo if r == res]
        if not mine:
            continue
        rows.append(f"{ICON[res]} {res.upper()} UPGRADES")
        for n, each in mine:
            rows.append(f"   • {n}× wall @ {each:,} each  {ICON[res]} {n * each:,}")
        sub = sum(n * each for n, each in mine)
        spent[res] += sub
        total_walls += sum(n for n, _ in mine)
        cnt = sum(n for n, _ in mine)
        rows.append(f"   Subtotal: {cnt} wall{'s' if cnt != 1 else ''} ({ICON[res]} {sub:,})")
        rows.append("")
    foot = [f"🏆 {total_walls} wall{'s' if total_walls != 1 else ''} upgraded",
            f"💰 Spent  🪙 {spent['gold']:,}   🧪 {spent['elixir']:,}   (total {spent['gold'] + spent['elixir']:,})"]
    if _session:
        _session["walls"] += total_walls
        _session["gold_spent"] += spent["gold"]
        _session["elixir_spent"] += spent["elixir"]
    _box(f"🧱 WALL UPGRADE · {_stamp()}", rows[:-1] if rows and rows[-1] == "" else rows, foot)


def note_problem(text):
    global _problem
    _problem = text


def session_end(reason):
    """Close the session with the summary report. reason: why it stopped (shown in the report)."""
    global _session
    with _lock:
        flush_walls()
        _save_snapshot(reason, ended=time.time())
    s, _session = _session, None
    try:
        os.remove(MARKER)
    except OSError:
        pass
    if not s:
        return
    secs = time.time() - s["t0"]
    hours = secs / 3600
    att = s["attacks"]
    rate = lambda per: f"{att / hours * per:.1f}" if hours > 0 else "0.0"        # noqa: E731
    wrate = lambda per: f"{s['walls'] / hours * per:.1f}" if hours > 0 else "0.0"  # noqa: E731
    gathered = s["loot"]
    combined = sum(gathered.values())
    avg = {k: (gathered[k] // att if att else 0) for k in ICON}
    pt = s["peak_total"]
    plural = lambda n, word: f"{n:,} {word}{'' if n == 1 else 's'}"            # noqa: E731
    rows = [
        # every row is "label  value" (two spaces between them): the History page lines the columns up
        f"⏱️ Time  {_dur(secs)} · started {s['started']} · ended {_stamp()}",
        f"⚔️ Attacks  {plural(att, 'attack')} completed · {plural(s['searches'], 'base')} searched",
        f"📈 Pace  {rate(1 / 6)} / 10 min · {rate(0.5)} / 30 min · {rate(1)} / hour",
        "",
        "🏡 MY STORAGES (start → end)",
    ]
    m0, m1 = s["mine0"] or {}, s["mine1"] or {}
    for k, name in (("gold", "Gold"), ("elixir", "Elixir"), ("dark", "Dark Elixir")):
        a, b = m0.get(k), m1.get(k)
        if a is None or b is None:
            rows.append(f"{ICON[k]} {name}  not read")
        else:
            rows.append(f"{ICON[k]} {name}  {a:,} → {b:,} · {_short(b - a) if b != a else 'no change'}")
    rows += [
        "",
        "💰 LOOT GATHERED (from the bases attacked)",
    ]
    for k, name in (("gold", "Gold"), ("elixir", "Elixir"), ("dark", "Dark Elixir")):
        rows.append(f"{ICON[k]} {name}  {gathered[k]:,} · average {avg[k]:,}")
    rows += [f"💎 Combined  {combined:,} · average {sum(avg.values()):,}", "", "🔥 BEST SINGLE ATTACK"]
    for k, name in (("gold", "Gold"), ("elixir", "Elixir"), ("dark", "Dark Elixir")):
        v, when = s["peak"][k]
        rows.append(f"{ICON[k]} {name}  {v:,}" + (f" · at {when}" if when else ""))
    rows += ["", "🧱 WALLS",
             f"🧱 Upgraded  {plural(s['walls'], 'wall')} · spent 🪙 {s['gold_spent']:,} · 🧪 {s['elixir_spent']:,} "
             f"· total {s['gold_spent'] + s['elixir_spent']:,}",
             f"📈 Pace  {wrate(1 / 6)} / 10 min · {wrate(0.5)} / 30 min · {wrate(1)} / hour"]
    _box(f"🏁 SESSION REPORT · {reason}", rows)


# ---------------------------------------------------------------------------------------------
# lines picked up from the status messages
# ---------------------------------------------------------------------------------------------
def on_status(msg):
    """Called for every status line the bot shows; picks out what belongs in the history."""
    if not _session or not isinstance(msg, str):
        return
    if msg.endswith("- stopped") or msg.startswith("Error"):
        text = msg[:-len(" - stopped")] if msg.endswith("- stopped") else msg
        note_problem(text)
        event("🛑", "Stopped", text)
    elif msg.startswith("Reloading the game"):
        event("⚠️", "Connection lost", "reloading the game")
    elif msg == "Paused":
        event("⏸️", "Paused")
    elif msg == "Resumed":
        event("▶️", "Resumed")
    elif msg.startswith("Closing popup:"):
        event("🧹", "Popup closed", msg.split(":", 1)[1].strip())
    elif msg.startswith("Turning off the PC"):
        event("🔌", "PC turn-off", "in 60 seconds")
    elif msg == "PC turn-off cancelled":
        event("🔌", "PC turn-off", "cancelled")
    elif msg.startswith("Background mode (ADB) not available"):
        event("⚠️", "ADB", "not available - using the screen and the mouse")


log.add_hook(on_status)
