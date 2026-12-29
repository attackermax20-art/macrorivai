"""Unit tests for snip-free Clan Chat Auto Donate and flow integration."""
import threading
import unittest
from unittest.mock import patch

import cv2
import numpy as np

from macroribai import config, donate
from macroribai.bot import flow


def _blank_game(w=1280, h=720):
    return np.full((h, w, 3), (45, 55, 45), dtype=np.uint8)


def _draw_clan_chat(bgr, with_donate_btn=True):
    h, w = bgr.shape[:2]
    # Dark chat sidebar on left
    bgr[:, : int(w * 0.36)] = (35, 38, 42)
    # Orange '<' collapse tab on x=0.37..0.43, y=0.35..0.55 (BGR orange: B=20, G=130, R=240)
    bgr[int(h * 0.37) : int(h * 0.52), int(w * 0.375) : int(w * 0.425)] = (20, 130, 240)
    if with_donate_btn:
        # Bright green Donate button in x=0.25..0.34, y=0.77..0.82 (BGR green: B=40, G=190, R=70)
        bgr[int(h * 0.77) : int(h * 0.82), int(w * 0.25) : int(w * 0.34)] = (40, 190, 70)
    return bgr


def _draw_donation_popup(bgr, colored_slots=()):
    h, w = bgr.shape[:2]
    # Dark header band (y=0.05..0.17, x=0.37..0.90)
    bgr[int(h * 0.05) : int(h * 0.17), int(w * 0.37) : int(w * 0.90)] = (55, 55, 55)
    # Pink Elixir icon in header (x=0.64..0.72, y=0.08..0.15)
    bgr[int(h * 0.08) : int(h * 0.15), int(w * 0.64) : int(w * 0.72)] = (210, 50, 220)
    # Gold 1-Gem button in header (x=0.77..0.88, y=0.08..0.15) - MUST NEVER BE CLICKED
    bgr[int(h * 0.08) : int(h * 0.15), int(w * 0.77) : int(w * 0.88)] = (50, 200, 240)
    # Light-gray modal body (y=0.17..0.95, x=0.38..0.89)
    bgr[int(h * 0.17) : int(h * 0.95), int(w * 0.38) : int(w * 0.89)] = (232, 232, 232)
    # Draw 7x3 card placeholders: greyscale by default, vivid BGR if in colored_slots
    for r_idx, (_kind, cy) in enumerate(donate._SLOT_ROWS):
        y0, y1 = int(h * (cy - 0.04)), int(h * (cy + 0.04))
        for c_idx, cx in enumerate(donate._SLOT_COLS_X):
            x0, x1 = int(w * (cx - 0.026)), int(w * (cx + 0.026))
            if (r_idx, c_idx) in colored_slots:
                bgr[y0:y1, x0:x1] = (40, 140, 240)  # high saturation orange/gold card
            else:
                bgr[y0:y1, x0:x1] = (145, 145, 145)  # greyscale unavailable/filled card
    return bgr


class AutoDonateTests(unittest.TestCase):
    def test_config_defaults(self):
        self.assertIn("auto_donate", config.DEFAULTS)
        self.assertFalse(config.DEFAULTS["auto_donate"])
        self.assertEqual(config.DEFAULTS["auto_donate_mode"], "after_attack")

    def test_detects_chat_donate_button_and_colored_slots_without_gem_button(self):
        chat_only = _draw_clan_chat(_blank_game(), with_donate_btn=True)
        self.assertTrue(donate.is_clan_chat_open(chat_only))
        self.assertFalse(donate.is_donation_popup_open(chat_only))
        btns = donate.find_donate_buttons(chat_only)
        self.assertEqual(len(btns), 1)
        self.assertAlmostEqual(btns[0][0], 0.295, delta=0.02)
        self.assertAlmostEqual(btns[0][1], 0.795, delta=0.02)

        popup = _draw_donation_popup(_draw_clan_chat(_blank_game()), colored_slots={(0, 0), (0, 2), (2, 0)})
        self.assertTrue(donate.is_donation_popup_open(popup))
        slots = donate.find_donatable_slots(popup)
        self.assertEqual([(s[0], s[1], s[2]) for s in slots], [("troop", 0, 0), ("troop", 0, 2), ("spell", 2, 0)])
        # Safety: never click in the 1-Gem header band (y < 0.22)
        self.assertTrue(all(s[4] >= 0.22 for s in slots))

    def test_donate_all_open_requests_fills_colored_cards_and_closes_chat(self):
        home_frame = cv2.cvtColor(_blank_game(), cv2.COLOR_BGR2RGB)
        chat_frame = cv2.cvtColor(_draw_clan_chat(_blank_game(), with_donate_btn=True), cv2.COLOR_BGR2RGB)
        pop_full = cv2.cvtColor(
            _draw_donation_popup(_draw_clan_chat(_blank_game()), colored_slots={(0, 0), (2, 0)}),
            cv2.COLOR_BGR2RGB,
        )
        pop_after_one = cv2.cvtColor(
            _draw_donation_popup(_draw_clan_chat(_blank_game()), colored_slots={(2, 0)}),
            cv2.COLOR_BGR2RGB,
        )
        chat_done = cv2.cvtColor(_draw_clan_chat(_blank_game(), with_donate_btn=False), cv2.COLOR_BGR2RGB)

        clicks = []
        state = {"stage": "home"}

        def fake_grab(_box, fresh=False):
            return {
                "home": home_frame,
                "chat": chat_frame,
                "pop_full": pop_full,
                "pop_after_one": pop_after_one,
                "chat_done": chat_done,
            }[state["stage"]]

        def fake_click(px, py):
            clicks.append((px, py))
            # Never click 1-Gem area (x > 940, y < 155)
            self.assertFalse(px > 940 and py < 155, f"Unsafe click near 1-Gem button: {(px, py)}")
            if state["stage"] == "home" and px < 60:
                state["stage"] = "chat"
            elif state["stage"] == "chat" and 280 <= px <= 460 and py >= 500:
                state["stage"] = "pop_full"
            elif state["stage"] == "pop_full":
                state["stage"] = "pop_after_one"
            elif state["stage"] == "pop_after_one":
                state["stage"] = "chat_done"
            elif state["stage"] == "chat_done" and 470 <= px <= 560:
                state["stage"] = "home"

        with patch.object(donate.device, "current_region", return_value=(0, 0, 1280, 720)), \
             patch.object(donate.device, "grab", side_effect=fake_grab), \
             patch.object(donate.mouse, "click_xy", side_effect=fake_click), \
             patch.object(donate, "_wait", return_value=None):
            filled = donate.donate_all_open_requests(lambda: None, close_after=True)

        self.assertEqual(filled, 1)
        self.assertEqual(state["stage"], "home")
        self.assertGreaterEqual(len(clicks), 5)

    def test_flow_after_attack_and_watch_only_modes(self):
        stop = threading.Event()
        pause = threading.Event()

        # 1) watch_only mode: calls donate_all_open_requests(close_after=False) and does NOT attack
        donate_calls = []

        def fake_donate(_check, close_after=True, max_requests=6):
            donate_calls.append(close_after)
            stop.set()
            return 1

        def fake_cfg_get(key, default=None):
            return {
                "auto_donate": True,
                "auto_donate_mode": "watch_only",
            }.get(key, config.DEFAULTS.get(key, default))

        with patch.object(flow.config, "get", side_effect=fake_cfg_get), \
             patch.object(flow.licensing, "runtime_guard", return_value=None), \
             patch.object(flow, "_ensure_game_open", return_value=None), \
             patch.object(flow, "detect_stage", return_value="home"), \
             patch.object(flow, "run_start_sequence", side_effect=AssertionError("Should not attack in watch_only")), \
             patch.object(flow.donate, "donate_all_open_requests", side_effect=fake_donate), \
             patch.object(flow.donate, "close_clan_chat", return_value=None):
            flow.run_loop(stop, pause, {}, "any", "smart_surround", 50, lambda: {}, lambda *a: None, lambda: 50)

        self.assertEqual(donate_calls, [False])

        # 2) after_attack mode: donates on home ONLY after an attack round completes
        stop2 = threading.Event()
        donate_calls2 = []
        stages = iter(["home", "home"])

        def fake_cfg_after(key, default=None):
            return {
                "auto_donate": True,
                "auto_donate_mode": "after_attack",
            }.get(key, config.DEFAULTS.get(key, default))

        def fake_donate_after(_check, close_after=True, max_requests=6):
            donate_calls2.append(close_after)
            stop2.set()
            return 1

        with patch.object(flow.config, "get", side_effect=fake_cfg_after), \
             patch.object(flow.licensing, "runtime_guard", return_value=None), \
             patch.object(flow, "_ensure_game_open", return_value=None), \
             patch.object(flow, "detect_stage", side_effect=lambda *a, **kw: next(stages, "home")), \
             patch.object(flow, "run_start_sequence", return_value=True), \
             patch.object(flow, "run_search", return_value={"gold": 1_000_000, "elixir": 1_000_000, "dark": 0}), \
             patch.object(flow, "run_attack", return_value=True), \
             patch.object(flow, "run_battle", return_value=True), \
             patch.object(flow.donate, "donate_all_open_requests", side_effect=fake_donate_after):
            flow.run_loop(stop2, pause, {}, "any", "smart_surround", 50, lambda: {}, lambda *a: None, lambda: 50)

        self.assertEqual(donate_calls2, [True])

    def test_jump_arrow_and_scroll_bottom_button_detection_and_flow(self):
        # 1) Green '!' jump-to-request arrow on right edge of Clan Chat (x~0.34, y~0.13)
        chat_jump = _draw_clan_chat(_blank_game(), with_donate_btn=False)
        h, w = chat_jump.shape[:2]
        # Green pentagon (bw ~ 0.02*w, bh ~ 0.05*h) with white '!' inside
        ax0, ay0, ax1, ay1 = int(w * 0.335), int(h * 0.105), int(w * 0.355), int(h * 0.155)
        chat_jump[ay0:ay1, ax0:ax1] = (40, 190, 70)
        chat_jump[ay0 + 6 : ay1 - 6, ax0 + 8 : ax1 - 8] = (245, 245, 245)
        arrows = donate.find_request_jump_arrows(chat_jump)
        self.assertEqual(len(arrows), 1)
        self.assertAlmostEqual(arrows[0][0], 0.345, delta=0.015)

        # 2) Green scroll-to-bottom button on bottom-left of Clan Chat (x~0.055, y~0.82)
        chat_scroll = _draw_clan_chat(_blank_game(), with_donate_btn=False)
        sx0, sy0, sx1, sy1 = int(w * 0.035), int(h * 0.78), int(w * 0.075), int(h * 0.86)
        chat_scroll[sy0:sy1, sx0:sx1] = (40, 190, 70)
        chat_scroll[sy0 + 10 : sy1 - 10, sx0 + 12 : sx1 - 12] = (245, 245, 245)
        sbtn = donate.find_scroll_bottom_button(chat_scroll)
        self.assertIsNotNone(sbtn)
        self.assertAlmostEqual(sbtn[0], 0.055, delta=0.015)

        # 3) Global/Group chat (orange '<' tab shifted right up to x~0.587) switches to Clan Chat
        global_chat = _blank_game()
        global_chat[int(h * 0.37) : int(h * 0.52), int(w * 0.562) : int(w * 0.612)] = (20, 130, 240)
        self.assertTrue(donate.is_global_chat_open(global_chat))
        self.assertFalse(donate.is_global_chat_open(chat_jump))

        global_rgb = cv2.cvtColor(global_chat, cv2.COLOR_BGR2RGB)
        clan_rgb = cv2.cvtColor(chat_jump, cv2.COLOR_BGR2RGB)
        state = {"global": True}
        clicks = []

        def fake_grab(_box, fresh=False):
            return global_rgb if state["global"] else clan_rgb

        def fake_click(px, py):
            clicks.append((px, py))
            # Clicking Clan Chat tab above shifted '<' (x~0.587*1280=751, y~0.305*720=220)
            if 710 <= px <= 790 and 190 <= py <= 260:
                state["global"] = False

        with patch.object(donate.device, "current_region", return_value=(0, 0, 1280, 720)), \
             patch.object(donate.device, "grab", side_effect=fake_grab), \
             patch.object(donate.mouse, "click_xy", side_effect=fake_click), \
             patch.object(donate, "_wait", return_value=None):
            ok = donate.open_clan_chat(lambda: None)

        self.assertTrue(ok)
        self.assertFalse(state["global"])
        self.assertEqual(len(clicks), 1)

    def test_fill_popup_taps_all_lit_slots_per_pass_and_rechecks(self):
        # Slot (0, 1) stays blocked (still lit), slot (1, 0) gets donated on pass 1 and turns grey
        pop_both = cv2.cvtColor(
            _draw_donation_popup(_draw_clan_chat(_blank_game()), colored_slots={(0, 1), (1, 0)}),
            cv2.COLOR_BGR2RGB,
        )
        pop_only_blocked = cv2.cvtColor(
            _draw_donation_popup(_draw_clan_chat(_blank_game()), colored_slots={(0, 1)}),
            cv2.COLOR_BGR2RGB,
        )
        tapped_coords = []
        state = {"donated_1_0": False}

        def fake_grab(_box, fresh=False):
            return pop_only_blocked if state["donated_1_0"] else pop_both

        def fake_click(px, py):
            tapped_coords.append((px, py))
            # Row 1 col 0 is around cy=0.465*720=335
            if 300 <= py <= 370:
                state["donated_1_0"] = True

        with patch.object(donate.device, "current_region", return_value=(0, 0, 1280, 720)), \
             patch.object(donate.device, "grab", side_effect=fake_grab), \
             patch.object(donate.mouse, "click_xy", side_effect=fake_click), \
             patch.object(donate, "_wait", return_value=None):
            taps = donate._fill_open_donation_popup(lambda: None)

        self.assertTrue(state["donated_1_0"])
        self.assertGreater(taps, 1)
        # Stopped cleanly after unchanged blocked slot instead of looping forever
        self.assertLess(taps, 15)

    def test_when_full_mode_switches_to_watch_chat_instead_of_stopping(self):
        stop = threading.Event()
        pause = threading.Event()
        donate_calls = []

        def fake_cfg_full(key, default=None):
            return {
                "auto_donate": True,
                "auto_donate_mode": "when_full",
            }.get(key, config.DEFAULTS.get(key, default))

        def fake_donate(_check, close_after=True, max_requests=6):
            donate_calls.append(close_after)
            stop.set()
            return 1

        # 1) When storages are full (no stop_at set), run_start_sequence returns DONATE_WATCH
        with patch.object(flow.config, "get", side_effect=fake_cfg_full), \
             patch.object(flow.points, "for_snip", return_value="pt"), \
             patch.object(flow, "_wait_home_or_chest", return_value=(True, 0.98)), \
             patch.object(flow.history, "village"), \
             patch.object(flow.history, "event"), \
             patch.object(flow.log, "log"):
            res = flow.run_start_sequence(
                stop, pause, from_step=0,
                read_home_loot=lambda: {"gold": 20_000_000, "elixir": 20_000_000, "dark": 300_000},
            )
        self.assertIs(res, flow.DONATE_WATCH)
        self.assertFalse(stop.is_set())

        # 2) When stop_at ("At my loot") is reached, when_full also switches to DONATE_WATCH instead of stopping
        flow._mine_seen.clear()
        flow._run_fresh[0] = True
        with patch.object(flow.config, "get", side_effect=fake_cfg_full), \
             patch.object(flow.points, "for_snip", return_value="pt"), \
             patch.object(flow, "_wait_home_or_chest", return_value=(True, 0.98)), \
             patch.object(flow.history, "village"), \
             patch.object(flow.history, "event"), \
             patch.object(flow.log, "log"):
            res2 = flow.run_start_sequence(
                stop, pause, from_step=0,
                read_home_loot=lambda: {"gold": 20_000_000, "elixir": 20_000_000, "dark": 300_000},
                stop_at=({"gold": 0, "elixir": 0, "dark": 0}, "all", {"gold": True, "elixir": True, "dark": True}),
            )
        self.assertIs(res2, flow.DONATE_WATCH)
        self.assertFalse(stop.is_set())

        # 3) run_loop transitions into _watch_clan_chat when run_start_sequence returns DONATE_WATCH
        # and cleanly respects a dict timer_stop without raising TypeError
        due = threading.Event()
        with patch.object(flow.config, "get", side_effect=fake_cfg_full), \
             patch.object(flow.licensing, "runtime_guard", return_value=None), \
             patch.object(flow, "_ensure_game_open", return_value=None), \
             patch.object(flow, "detect_stage", return_value="home"), \
             patch.object(flow, "run_start_sequence", return_value=flow.DONATE_WATCH), \
             patch.object(flow.donate, "donate_all_open_requests", side_effect=fake_donate), \
             patch.object(flow.donate, "close_clan_chat", return_value=None):
            flow.run_loop(
                stop, pause, {}, "any", "smart_surround", 50,
                lambda: {}, lambda *a: None, lambda: 50,
                timer_stop={"due": due, "require_full": False},
            )
        self.assertEqual(donate_calls, [False])


if __name__ == "__main__":
    unittest.main()
