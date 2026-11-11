"""One rule for every click: if the click point has a snip assigned (Settings > Click Points),
that snip must be on screen right before the click. Otherwise nothing is clicked.

check() is called while waiting: it raises to stop (Stop / Shift+Esc) and blocks while paused.
"""
import time

from . import config, detect, log, mouse

POLL = 0.15


def snip_of(point):
    return ((config.get("points") or {}).get(point) or {}).get("snip")


def click(point, check=None, timeout=10.0, label=None, snip=None):
    """Click `point` after verifying its snip. Returns True if clicked, False if the snip never showed.

    snip: verify this snip instead of the assigned one (e.g. 'end_battle' for the surrender point);
    snip=False: no check (only for a click that makes its snip appear, like opening a list)."""
    if point not in (config.get("points") or {}):
        raise ValueError(f"missing: click point '{point}'")
    snip = None if snip is False else (snip or snip_of(point))
    label = label or point
    if not snip:                       # no snip to check: plain click, as before
        if check:
            check()
        mouse.click_point(point)
        return True
    end = time.time() + timeout
    best = 0.0
    while time.time() < end:
        if check:
            check()                    # may wait here while paused, or raise to stop
        found, score = detect.find_snip(snip)
        best = max(best, score)
        if found:
            if check:
                # checkpoint returns True only when it actually waited through
                # Pause.  Re-scan after that wait because the screen may have
                # changed; otherwise the just-seen frame is still authoritative
                # and a second full ADB screenshot only delays every click.
                waited = bool(check())
                if waited:
                    found, score = detect.find_snip(snip)
                    if not found:
                        continue
            mouse.click_point(point)
            return True
        time.sleep(POLL)
    log.log(f"{label}: '{snip}' not on screen ({best:.2f}) - not clicking")
    return False
