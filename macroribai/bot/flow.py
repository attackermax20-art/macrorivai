"""Start sequence: Home village -> Attack -> Find a Match -> Confirm attack.

Each step waits until its snip is visible, then clicks the click point assigned to
that snip (Settings > Click Points > Snip). Stops early if `stop` is set.
"""
import time

from .. import detect, log, mouse, points

# (what the user sees, snip that proves we're on that screen, what we click)
START_STEPS = [
    ("Home village", "Home_screen", "Clicking attack button"),
    ("Find a Match", "Find_a_Match", "Clicking Find a Match"),
    ("Confirm attack", "confirm_attack", "Clicking Attack"),
]
STEP_TIMEOUT = 10.0   # seconds to wait for each screen
POLL = 0.4            # seconds between checks
AFTER_CLICK = 1.0     # let the game react before checking the next screen


class Stopped(Exception):
    pass


def checkpoint(stop, pause):
    """Raise Stopped if Stop was pressed; while paused, wait here (timeouts don't run)."""
    if stop.is_set():
        raise Stopped
    if pause is not None and pause.is_set():
        log.log("Paused")
        while pause.is_set():
            if stop.is_set():
                raise Stopped
            time.sleep(0.1)
        log.log("Resumed")
        return True
    return False


def sleep(seconds, stop, pause=None):
    for _ in range(max(1, int(seconds / 0.1))):
        checkpoint(stop, pause)
        time.sleep(0.1)


def wait_for(snip, stop, pause=None, timeout=STEP_TIMEOUT):
    """Poll until `snip` is visible. Returns (found, best_score). Pausing restarts the timeout."""
    end = time.time() + timeout
    best = 0.0
    while time.time() < end:
        if checkpoint(stop, pause):
            end = time.time() + timeout
        found, score = detect.find_snip(snip)
        best = max(best, score)
        if found:
            return True, score
        time.sleep(POLL)
    return False, best


def run_start_sequence(stop, pause=None):
    """Returns True when all steps were done, False if a screen never showed up."""
    try:
        for label, snip, click_msg in START_STEPS:
            point = points.for_snip(snip)
            if not point:
                log.log(f"No click point assigned to '{snip}' (Settings > Click Points)")
                return False
            log.log(f"Checking {label}...")
            found, score = wait_for(snip, stop, pause)
            if not found:
                log.log(f"{label} not detected ({score:.2f}) - stopped")
                return False
            checkpoint(stop, pause)   # never click while paused
            log.log(f"{label} detected ({score:.2f})")
            log.log(click_msg)
            mouse.click_point(point)
            sleep(AFTER_CLICK, stop, pause)
        log.log("Attack started")
        return True
    except Stopped:
        log.log("Stopped")
        return False
