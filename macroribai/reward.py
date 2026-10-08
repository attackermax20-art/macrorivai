"""'Pick a Reward!' during battle: 3 cards (troops or loot) appear and one must be picked.

Also shown after every battle (loot only). The 3 cards are found on screen by their bright
frames, so both layouts work; each card is then read (name at the bottom, loot amount or troop
count, "Full!" ribbon) and the best one is clicked according to Settings > Update.
"""
import re
import time

import cv2
import numpy as np
from . import config, device, log, mouse, snips, vision

CARD_SNIPS = ("Pick_reward_1", "Pick_reward_2", "Pick_reward_3")
BAR_SNIP = "troop_bar"
SLOTS = 11
LOOT_NAMES = {"gold": "gold", "elixir": "elixir", "dark elixir": "dark", "darkelixir": "dark"}
FRAME_MIN = 0.80        # how much of a frame line must be bright to count as a card edge


def card_boxes():
    """The game area (cards are searched in its middle part), or None without an Area Screen."""
    return config.get("game_region")


def find_cards(region=None, nowait=False):
    """Screen boxes (x, y, w, h) of the 3 reward cards, left to right, or [] if not exactly 3.
    Cards are tall rectangles with a bright (or grey, when 'Full!') frame in the middle of the screen.
    nowait: background mode only - look at the latest frame at once instead of waiting for a new one."""
    region = region or config.get("game_region")
    if not region:
        return []
    gx, gy, gw, gh = region
    x0, y0 = gx + int(gw * 0.15), gy + int(gh * 0.20)
    x1, y1 = gx + int(gw * 0.85), gy + int(gh * 0.90)
    shot = device.grab((x0, y0, x1, y1), wait=not nowait)
    if shot is None:
        return []
    roi = cv2.cvtColor(np.array(shot), cv2.COLOR_RGB2BGR)
    hsv = cv2.cvtColor(roi, cv2.COLOR_BGR2HSV)
    mask = ((hsv[..., 2] > 120) & (hsv[..., 1] < 70)).astype(np.uint8) * 255
    cnts, _ = cv2.findContours(mask, cv2.RETR_CCOMP, cv2.CHAIN_APPROX_SIMPLE)
    boxes = []
    for c in cnts:
        x, y, w, h = cv2.boundingRect(c)
        if gw * 0.13 < w < gw * 0.22 and gh * 0.35 < h < gh * 0.55 and 0.5 < w / h < 0.8:
            boxes.append((x + x0, y + y0, w, h))
    cards = []
    for b in sorted(boxes, key=lambda b: -b[2] * b[3]):      # outer frame first, drop the inner one
        if all(abs(b[0] - c[0]) > gw * 0.05 for c in cards):
            cards.append(b)
    cards.sort()
    if len(cards) != 3:
        return []
    ys = [c[1] for c in cards]
    if max(ys) - min(ys) > gh * 0.05:                          # all three on one row
        return []
    return cards


def _bright(px):
    hsv = cv2.cvtColor(px, cv2.COLOR_BGR2HSV)
    return (hsv[..., 2] > 170) & (hsv[..., 1] < 90)


def has_frame(card):
    """True if the card image shows the popup card's bright frame on all four sides."""
    h, w = card.shape[:2]
    if h < 20 or w < 20:
        return False
    t = max(4, int(min(w, h) * 0.06))
    b = _bright(card)
    mid_x, mid_y = slice(w // 4, 3 * w // 4), slice(h // 4, 3 * h // 4)
    top = b[:t, mid_x].mean(axis=1).max()
    bottom = b[h - t:, mid_x].mean(axis=1).max()
    left = b[mid_y, :t].mean(axis=0).max()
    right = b[mid_y, w - t:].mean(axis=0).max()
    return min(top, bottom, left, right) >= FRAME_MIN


def grab_cards(boxes):
    x0 = min(b[0] for b in boxes)
    y0 = min(b[1] for b in boxes)
    x1 = max(b[0] + b[2] for b in boxes)
    y1 = max(b[1] + b[3] for b in boxes)
    shot = cv2.cvtColor(np.array(device.grab((x0, y0, x1, y1))), cv2.COLOR_RGB2BGR)
    return [shot[y - y0:y - y0 + h, x - x0:x - x0 + w] for x, y, w, h in boxes]


def popup_visible(boxes=None):
    """Fast check (~10 ms): are three reward cards on screen?"""
    return bool(find_cards(nowait=True))


def read_card(card):
    """{"kind": "loot"|"troop"|"?", "name", "amount" (loot) or "count" (troops)}."""
    h = card.shape[0]
    res = vision.reader().readtext(card, detail=1, paragraph=False)
    words = []
    for quad, text, _c in res:
        ys = [p[1] for p in quad]
        words.append((text.strip(), (min(ys) + max(ys)) / 2))
    # the name is the bottom-most word(s) in the lower part of the card
    full = any(re.fullmatch(r"\s*full\W*", t, re.I) for t, y in words if y < h * 0.3)
    lower = [t for t, y in words if y > h * 0.6 and re.search(r"[A-Za-z]{2,}", t)]
    name = " ".join(lower).strip()
    key = re.sub(r"[^a-z ]", "", name.lower()).strip()
    if key in LOOT_NAMES or key.replace(" ", "") in LOOT_NAMES:
        kind = LOOT_NAMES.get(key) or LOOT_NAMES[key.replace(" ", "")]
        amount = None
        for t, y in words:                    # the amount sits under the loot icon, e.g. "303 020"
            d = re.sub(r"\D", "", t)
            if len(d) >= 3 and h * 0.35 < y < h * 0.68:
                amount = int(d)
        return {"kind": "loot", "name": kind.capitalize() if kind != "dark" else "Dark Elixir",
                "resource": kind, "amount": amount, "full": full}
    return {"kind": "troop" if name else "?", "name": name or "?", "count": read_count(card)}


def read_count(card):
    """Troop count from the small 'x11' badge at the top-left of the troop icon (tie-breaker only)."""
    h, w = card.shape[:2]
    badge = card[int(h * 0.20):int(h * 0.38), int(w * 0.22):int(w * 0.52)]
    big = cv2.resize(badge, None, fx=3, fy=3, interpolation=cv2.INTER_CUBIC)
    text = "".join(vision.reader().readtext(big, detail=0, paragraph=True, allowlist="xX0123456789"))
    m = re.search(r"[xX](\d+)", text)
    return int(m.group(1)) if m else None


def describe(c):
    if c["kind"] == "loot":
        txt = f"{c['name']} {c['amount']:,}" if c.get("amount") is not None else c["name"]
        return txt + (" (Full)" if c.get("full") else "")
    return f"{c['name']} x{c['count']}" if c.get("count") else c["name"]


def choose(cards, prefer="loot", troop_list=(), fallback="most", loot_types=("gold", "elixir")):
    """Index of the card to take, and why. Loot: only `loot_types`, never one marked Full!."""
    loots = [(i, c) for i, c in enumerate(cards) if c["kind"] == "loot"
             and c.get("resource", "gold") in loot_types and not c.get("full")]
    troops = [(i, c) for i, c in enumerate(cards) if c["kind"] == "troop"]
    wanted = [t.strip().lower() for t in troop_list if t.strip()]

    def best_loot():
        if not loots:
            return None
        i, c = max(loots, key=lambda ic: ic[1].get("amount") or 0)
        return i, "biggest loot"

    def best_troop():
        for w in wanted:                       # your list, in your order
            for i, c in troops:
                if w in c["name"].lower():
                    return i, f"in your list ({w})"
        if troops and fallback == "most":
            i, c = max(troops, key=lambda ic: ic[1].get("count") or 0)
            return i, "most troops"
        if troops:
            return troops[0][0], "first troop"
        return None

    order = (best_loot, best_troop) if prefer == "loot" else (best_troop, best_loot)
    for pick in order:
        got = pick()
        if got:
            return got
    for i, c in enumerate(cards):                   # nothing wanted: anything that isn't Full
        if not c.get("full") and c["kind"] != "?":
            return i, "nothing preferred - first usable card"
    return 0, "first card (could not read)"


def handle(stop=None):
    """Read the 3 cards, click the chosen one and wait for the popup to close. Returns True if handled."""
    boxes = find_cards()
    if not boxes:
        return False
    cards = [read_card(c) for c in grab_cards(boxes)]
    i, why = choose(cards, config.get("reward_prefer") or "loot",
                    [t for t in (config.get("reward_troops") or "").split(",")],
                    config.get("reward_fallback") or "most",
                    tuple(config.get("reward_loot_types") or ("gold", "elixir")))
    log.log("Reward: " + " | ".join(describe(c) for c in cards) + f" -> {describe(cards[i])} ({why})")
    if stop is not None and stop.is_set():
        return True
    if not find_cards():                       # check again right before clicking
        return True
    x, y, w, h = boxes[i]
    mouse.click_xy(x + w / 2, y + h / 2)
    end = time.time() + 5
    while time.time() < end and find_cards():
        time.sleep(0.2)
    return True


def bar_shift(before, after, max_k=3):
    """How many slots the troop-bar cards moved right between two screenshots (0 if none).
    Compares each slot with the slot k places further right afterwards."""
    h, w = before.shape[:2]
    sw = w / SLOTS

    def slot(img, i):
        c = img[int(h * 0.1):int(h * 0.9), int(i * sw + sw * 0.15):int((i + 1) * sw - sw * 0.15)]
        return cv2.resize(cv2.cvtColor(c, cv2.COLOR_BGR2GRAY), (24, 32)).astype(np.float32)

    scores = []
    for k in range(max_k + 1):
        diffs = [np.abs(slot(before, i) - slot(after, i + k)).mean() for i in range(SLOTS - k)]
        scores.append(float(np.mean(diffs)))
    best = int(np.argmin(scores))
    return best if best and scores[best] < scores[0] * 0.6 else 0


class EventHook:
    """Plugged into the attack replay and the battle loop only when the event is ON in Settings.
    visible() is the cheap check (~6 ms); handle() reads, picks and clicks."""

    def __init__(self, stop=None, every=0.3, attack=None):
        self.stop = stop
        self.attack = attack            # recorded attack folder: its first deploy spot is used
        self.every = every
        self._next = 0.0
        self._boxes = card_boxes()
        self.shift = 0                  # troop-bar slots the cards moved right (new reward cards)
        bar = snips.load_all().get(BAR_SNIP)
        self._bar_rel = bar["images"][0]["rel"] if bar else None

    def visible(self):
        if not self._boxes or time.time() < self._next:
            return False
        self._next = time.time() + self.every
        return popup_visible(self._boxes)

    def handle(self):
        before = self._bar()
        done = handle(self.stop)
        after = self._bar()
        if before is not None and after is not None:
            k = bar_shift(before, after)
            if k:
                self.shift += k
                log.log(f"Troop bar moved {k} slot(s) right - recording taps on the bar follow it")
                self._deploy_new(k)
        return done

    def _deploy_new(self, k):
        """The k new cards sit at the front of the bar: deploy them now, then the recording goes on."""
        from . import leftovers

        def check():
            if self.stop is not None and self.stop.is_set():
                raise StopIteration
        log.log(f"Deploying {k} new reward troop card(s)")
        try:
            n = leftovers.deploy_slots(range(k), self.attack, check)
            log.log(f"Reward troops deployed ({n}/{k} card(s) emptied)")
        except StopIteration:
            pass

    def _bar(self):
        if not self._bar_rel:
            return None
        region = config.get("game_region")
        x, y, w, h = snips.to_screen(self._bar_rel, region)
        return cv2.cvtColor(np.array(device.grab((x, y, x + w, y + h))), cv2.COLOR_RGB2BGR)

    def adjust(self, ev):
        """Recorded taps inside the troop bar move right by the slots new cards pushed them."""
        if not self.shift or not self._bar_rel or "rx" not in ev:
            return ev
        bx, by, bw, bh = self._bar_rel
        if not (by <= ev["ry"] <= by + bh):
            return ev
        return dict(ev, rx=ev["rx"] + self.shift * bw / SLOTS)


def make_hook(stop=None, attack=None):
    """EventHook when 'Pick a Reward' is enabled (Settings > Update) and the card snips exist, else None."""
    if not config.get("reward_enabled"):
        return None
    if not card_boxes():
        log.log("Reward event is ON but there is no Area Screen")
        return None
    return EventHook(stop, attack=attack)
