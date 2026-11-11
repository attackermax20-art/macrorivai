"""Temporary live watcher for the follow-up no-auto-end comparison.

Extend the 1M/1M no-auto-end sample until its accumulated measured duration
matches the accepted 50% baseline. At the next safe home-loot boundary, save a
matched-duration result, change both loot targets to 1.2M, keep Auto End off,
restart Macroribai, record the new test start, and remove this watcher.
"""
from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import time
from datetime import datetime
from pathlib import Path

import psutil

ROOT = Path(__file__).resolve().parents[1]
LOG = ROOT / "logs" / "macroribai.log"
SETTINGS = ROOT / "macroribai_settings.json"
REPORT = ROOT / "reports" / "auto-end-experiment-20261031-192331.json"
STATE = ROOT / "reports" / ".no_auto_end_match_state.json"
NEXT_TEST = ROOT / "reports" / "no-auto-end-1.2m-start.json"
STAMP = "%Y-%m-%d %H:%M:%S"
LINE = re.compile(r"^(\d{4}-\d\d-\d\d \d\d:\d\d:\d\d)  (.*)$")
LOOT = re.compile(r"My loot: G ([\d,]+) · E ([\d,]+) · D ([\d,]+)")


def _main_process():
    for proc in psutil.process_iter(("name", "cmdline")):
        try:
            cmd = " ".join(proc.info.get("cmdline") or [])
            if (proc.info.get("name") or "").lower() == "pythonw.exe" and "main.py" in cmd:
                return proc
        except (psutil.NoSuchProcess, psutil.AccessDenied):
            pass
    return None


def _start_main():
    pythonw = Path(sys.executable).with_name("pythonw.exe")
    flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    subprocess.Popen([str(pythonw), "main.py", "--autostart"], cwd=ROOT,
                     creationflags=flags, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def _restart_main():
    proc = _main_process()
    if proc:
        proc.terminate()
        try:
            proc.wait(5)
        except psutil.TimeoutExpired:
            proc.kill()
            proc.wait(3)
    time.sleep(0.5)
    _start_main()


def _wait_boundary(not_before):
    pos = LOG.stat().st_size
    home = False
    while True:
        if not _main_process():
            _start_main()
            time.sleep(3)
        with LOG.open("r", encoding="utf-8", errors="replace") as stream:
            stream.seek(pos)
            for raw in stream:
                match = LINE.match(raw.rstrip())
                if not match:
                    continue
                when = datetime.strptime(match.group(1), STAMP).timestamp()
                if when < not_before:
                    continue
                message = match.group(2)
                if message == "Back home":
                    home = True
                elif home and LOOT.search(message):
                    return when
            pos = stream.tell()
        time.sleep(0.1)


def _entries(start, end):
    rows = []
    with LOG.open("r", encoding="utf-8", errors="replace") as stream:
        for raw in stream:
            match = LINE.match(raw.rstrip())
            if not match:
                continue
            when = datetime.strptime(match.group(1), STAMP).timestamp()
            if start <= when <= end:
                rows.append((when, match.group(2)))
    return rows


def _segment(start, end):
    homes = []
    attacks = bases = stalls = errors = 0
    walls = {"gold": 0, "elixir": 0}
    spent = {"gold": 0, "elixir": 0}
    pending = {"gold": [], "elixir": []}
    for _when, message in _entries(start, end):
        match = LOOT.search(message)
        if match:
            homes.append({"gold": int(match.group(1).replace(",", "")),
                          "elixir": int(match.group(2).replace(",", "")),
                          "dark": int(match.group(3).replace(",", ""))})
        if re.match(r"Base \d+:", message):
            bases += 1
        if re.match(r"Attack #\d+ done", message):
            attacks += 1
        if "Destruction stayed at" in message:
            stalls += 1
        if re.search(r"Error|failed|timeout|stalled|not detected|could not", message, re.I):
            errors += 1
        match = re.search(r"Upgrading (\d+) wall\(s\) with (gold|elixir) \(([\d,]+)\)", message)
        if match:
            pending[match.group(2)].append((int(match.group(1)), int(match.group(3).replace(",", ""))))
        match = re.search(r"Upgraded (\d+) wall\(s\) with (gold|elixir)", message)
        if match:
            resource = match.group(2)
            walls[resource] += int(match.group(1))
            if pending[resource]:
                _count, total = pending[resource].pop(0)
                spent[resource] += total
    first = homes[0] if homes else {"gold": 0, "elixir": 0, "dark": 0}
    last = homes[-1] if homes else first
    gained = {"gold": max(0, last["gold"] - first["gold"] + spent["gold"]),
              "elixir": max(0, last["elixir"] - first["elixir"] + spent["elixir"]),
              "dark": max(0, last["dark"] - first["dark"])}
    return {"seconds": max(1.0, end - start), "attacks": attacks, "bases": bases,
            "gold": gained["gold"], "elixir": gained["elixir"], "dark": gained["dark"],
            "gold_walls": walls["gold"], "elixir_walls": walls["elixir"],
            "gold_spent": spent["gold"], "elixir_spent": spent["elixir"],
            "stalls": stalls, "errors": errors, "homes": len(homes)}


def _matched_phase(prior, extension, extension_end):
    total = {key: prior.get(key, 0) for key in ()}
    seconds = float(prior["seconds"]) + extension["seconds"]
    hours = seconds / 3600
    attacks = int(prior["attacks"]) + extension["attacks"]
    bases = int(prior["bases_checked"]) + extension["bases"]
    gold = int(prior["gold_gained"]) + extension["gold"]
    elixir = int(prior["elixir_gained"]) + extension["elixir"]
    dark = int(prior["dark_gained"]) + extension["dark"]
    gold_walls = int(prior["gold_walls"]) + extension["gold_walls"]
    elixir_walls = int(prior["elixir_walls"]) + extension["elixir_walls"]
    return {
        "label": "No auto-end (matched 50% duration)", "auto_end_percent": None,
        "started": prior["started"], "ended": datetime.fromtimestamp(extension_end).strftime(STAMP),
        "seconds": round(seconds, 1), "hours": round(hours, 4), "attacks": attacks,
        "attacks_per_hour": round(attacks / hours, 3), "bases_checked": bases,
        "bases_per_attack": round(bases / attacks, 3) if attacks else None,
        "gold_gained": gold, "elixir_gained": elixir, "dark_gained": dark,
        "combined_gained": gold + elixir + dark, "combined_per_hour": round((gold + elixir + dark) / hours),
        "gold_per_hour": round(gold / hours), "elixir_per_hour": round(elixir / hours),
        "dark_per_hour": round(dark / hours), "gold_walls": gold_walls,
        "elixir_walls": elixir_walls, "walls_total": gold_walls + elixir_walls,
        "gold_spent_on_walls": int(prior["gold_spent_on_walls"]) + extension["gold_spent"],
        "elixir_spent_on_walls": int(prior["elixir_spent_on_walls"]) + extension["elixir_spent"],
        "average_end_destruction": None, "average_battle_seconds": None,
        "twenty_second_stalls": int(prior["twenty_second_stalls"]) + extension["stalls"],
        "logged_errors": int(prior["logged_errors"]) + extension["errors"],
        "home_samples": int(prior["home_samples"]) + extension["homes"],
    }


def main():
    payload = json.loads(REPORT.read_text(encoding="utf-8"))
    baseline = next(row for row in payload["phases"] if row["label"] == "50% baseline")
    prior = next(row for row in payload["phases"] if row["label"] == "No auto-end")
    last_phase = payload["phases"][-1]
    extension_start = datetime.strptime(last_phase["ended"], STAMP).timestamp()
    remaining = max(1.0, float(baseline["seconds"]) - float(prior["seconds"]))
    due = extension_start + remaining
    STATE.write_text(json.dumps({"pid": os.getpid(), "due": datetime.fromtimestamp(due).strftime(STAMP),
                                 "remaining_seconds": remaining}, indent=2), encoding="utf-8")
    try:
        extension_end = _wait_boundary(due)
        extension = _segment(extension_start, extension_end)
        matched = _matched_phase(prior, extension, extension_end)
        payload["phases"] = [row for row in payload["phases"]
                             if row.get("label") != matched["label"]] + [matched]
        payload["ranking_by_combined_loot_per_hour"] = [
            row["label"] for row in sorted(payload["phases"],
                                            key=lambda row: row.get("combined_per_hour", 0), reverse=True)]
        REPORT.write_text(json.dumps(payload, indent=2), encoding="utf-8")

        settings = json.loads(SETTINGS.read_text(encoding="utf-8"))
        settings["min_gold"] = 1_200_000
        settings["min_elixir"] = 1_200_000
        settings["auto_end_enabled"] = False
        temp = SETTINGS.with_suffix(".json.loot-transition.tmp")
        temp.write_text(json.dumps(settings, indent=2), encoding="utf-8")
        os.replace(temp, SETTINGS)
        NEXT_TEST.write_text(json.dumps({"started": datetime.fromtimestamp(extension_end).strftime(STAMP),
                                         "min_gold": 1_200_000, "min_elixir": 1_200_000,
                                         "auto_end_enabled": False}, indent=2), encoding="utf-8")
        _restart_main()
    finally:
        STATE.unlink(missing_ok=True)
    try:
        Path(__file__).unlink()
    except OSError:
        pass


if __name__ == "__main__":
    main()
