"""Treasure Hunt helper (Settings > Automation). Works with the event and without it.

While the event runs, a battle that found a chest ends on a result screen with a green 'Claim Reward' button
(instead of 'Return Home'). Then the chest has to be tapped a few times, an item screen shows with 'Continue',
and the game goes on. Only 2 chests can be collected per reset, after that the result screen is the normal one.

Nothing here runs unless one of those screens is actually on the screen, so with the event over (or the switch
OFF) the bot works exactly as before.
"""
import time

from . import config, detect, history, log, mouse, snips, verify

CLAIM_SNIP = "Treasure_claim"            # the green 'Claim Reward' button of the result screen
CONTINUE_SNIP = "Treasure_continue"      # the green 'Continue' button of the item screen
CLAIM_POINT = "Treasure_claim"           # click points (same names), the chest point has no snip
CONTINUE_POINT = "Treasure_continue"
CHEST_POINT = "Treasure_chest"
STAGES = ("treasure_claim", "treasure_continue")
CHEST_WAIT = 2.0          # seconds for the chest screen to come up after Claim Reward
TAP_EVERY = 0.8           # interval between the first chest taps
LAST_TAP_WAIT = 2.0       # the opening animation starts on the final required hit
TAPS = 4                  # make four initial hammer hits before looking for Continue
EXTRA_TAPS = 8            # if it is not open yet, retry one hit at a time (bounded for safety)
MORE_ITEMS = 3            # a reward screen can be followed by another one


def ready():
    """Switch ON and both snips saved (the screens of the event are then part of the screen detection)."""
    if not config.get("treasure_enabled"):
        return False
    have = snips.load_all()
    return CLAIM_SNIP in have and CONTINUE_SNIP in have and config.get("game_region") is not None


def claim_visible():
    return ready() and detect.find_snip(CLAIM_SNIP)[0]


def _wait(seconds, check):
    """Responsive wait: keep honoring Stop/Pause while an animation is playing."""
    end = time.time() + seconds
    while time.time() < end:
        check()
        time.sleep(min(0.1, max(0.0, end - time.time())))


def _continue(check):
    """Click 'Continue' while it is on the screen (more than one item can come). Returns how many were clicked."""
    clicked = 0
    for _i in range(MORE_ITEMS):
        end = time.time() + (6.0 if clicked == 0 else 2.5)
        while time.time() < end and not detect.find_snip(CONTINUE_SNIP)[0]:
            check()
            time.sleep(0.3)
        if not detect.find_snip(CONTINUE_SNIP)[0]:
            break
        if not verify.click(CONTINUE_POINT, check, label="Continue", snip=CONTINUE_SNIP):
            break
        clicked += 1
        time.sleep(1.2)
    return clicked


def collect(check):
    """From the result screen: Claim Reward -> tap the chest until the item screen -> Continue. True when done."""
    log.log("Treasure Hunt: claiming the chest")
    if not verify.click(CLAIM_POINT, check, label="Claim Reward", snip=CLAIM_SNIP):
        return False
    _wait(CHEST_WAIT, check)
    taps = 0
    # Exactly four initial hits.  The first three are spaced by 0.8 s; after the
    # fourth, allow two full seconds for the chest-opening animation.
    for i in range(TAPS):
        check()
        mouse.click_point(CHEST_POINT)
        taps += 1
        _wait(LAST_TAP_WAIT if i == TAPS - 1 else TAP_EVERY, check)

    # Do not spend another long detection timeout before retrying.  If Continue
    # is not visible after the animation wait, add one hit, wait for animation,
    # and check again.  Once visible, _continue handles and clicks it.
    extra = 0
    while not detect.find_snip(CONTINUE_SNIP)[0] and extra < EXTRA_TAPS:
        check()
        mouse.click_point(CHEST_POINT)
        taps += 1
        extra += 1
        _wait(LAST_TAP_WAIT, check)

    if not detect.find_snip(CONTINUE_SNIP)[0] or not _continue(check):
        log.log("Treasure Hunt: the item screen (Continue) did not show")
        return False
    log.log(f"Treasure Hunt: chest tapped {taps}x")
    history.event("🧰", "Treasure chest", "claimed")
    log.log("Treasure Hunt: chest claimed")
    return True


def finish(check):
    """Started on the item screen (e.g. the bot was restarted there): just Continue."""
    if not _continue(check):
        return False
    log.log("Treasure Hunt: item collected")
    return True
