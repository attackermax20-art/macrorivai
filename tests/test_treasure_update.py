import contextlib
import itertools
import threading
import unittest
from unittest import mock

import cv2
import numpy as np
from PIL import Image

from macroribai import loot, pick_reward_event, treasure
from macroribai.bot import flow


class TreasureUpdateTests(unittest.TestCase):
    def test_tap_chest_uses_center_fallback_when_chest_point_missing(self):
        region = [100, 200, 1000, 500]
        with mock.patch.object(treasure.device, "current_region", return_value=region), \
             mock.patch.object(treasure.points, "for_snip", return_value=None), \
             mock.patch.object(treasure.config, "get", return_value={}), \
             mock.patch.object(treasure.mouse, "click_xy") as click_xy:
            treasure._tap_chest_once()

        click_xy.assert_called_once_with(590.0, 430.0)

    def test_tap_chest_collects_box_without_claim_screen(self):
        taps = []
        clicks = []
        # After 4 taps, Continue appears and is clicked once.
        spots = [(500, 600), (500, 600)]

        with mock.patch.object(treasure, "_tap_chest_once", side_effect=lambda: taps.append(1)), \
             mock.patch.object(treasure, "_wait"), \
             mock.patch.object(treasure, "MORE_ITEMS", 1), \
             mock.patch.object(treasure.time, "sleep"), \
             mock.patch.object(treasure, "_locate_button", side_effect=spots), \
             mock.patch.object(treasure.mouse, "click_xy", side_effect=lambda x, y: clicks.append((x, y))), \
             mock.patch.object(treasure.history, "event") as hist_event, \
             mock.patch.object(treasure.log, "log"):
            ok = treasure.tap_chest(lambda: None)

        self.assertTrue(ok)
        self.assertEqual(len(taps), treasure.TAPS)
        self.assertEqual(clicks, [(500, 600)])
        hist_event.assert_called_once_with("🧰", "Treasure chest", "claimed")

    def test_locate_button_finds_shifted_continue_in_wider_band(self):
        region = [0, 0, 1000, 500]
        tpl = np.full((40, 120, 3), 255, dtype=np.uint8)
        # Put a distinct gradient inside the template so TM_CCOEFF_NORMED is well-defined
        tpl[:, :, 0] = np.tile(np.arange(120, dtype=np.uint8), (40, 1))
        tpl[10:30, 20:100, 1] = 200

        canvas = np.zeros((500, 1000, 3), dtype=np.uint8)
        # Place the button higher than old spot (y=400 vs 450, well inside BUTTON_BAND_REL)
        canvas[400:440, 430:550] = tpl
        pil_canvas = Image.fromarray(cv2.cvtColor(canvas, cv2.COLOR_BGR2RGB))

        info = {"images": [{"file": "Treasure_continue_1.png", "rel": [0.43, 0.88, 0.12, 0.08], "base": [1000, 500]}]}
        with mock.patch.object(treasure.snips, "load_all", return_value={"Treasure_continue": info}), \
             mock.patch.object(treasure.device, "current_region", return_value=region), \
             mock.patch.object(treasure.detect, "find_snip_match", return_value=(False, 0.2, None, None)), \
             mock.patch.object(treasure.detect, "_load", return_value=tpl), \
             mock.patch.object(treasure.device, "grab", side_effect=lambda box, **k: pil_canvas.crop(box)):
            spot = treasure._locate_button("Treasure_continue")

        self.assertIsNotNone(spot)
        self.assertAlmostEqual(spot[0], 490, delta=3)
        self.assertAlmostEqual(spot[1], 420, delta=3)

    def test_tap_visible_skips_ocr_on_bright_screen_and_detects_dark_tap_banner(self):
        region = [0, 0, 500, 300]
        bright = Image.new("RGB", (500, 300), (220, 220, 220))
        with mock.patch.object(treasure, "ready", return_value=True), \
             mock.patch.object(treasure.device, "current_region", return_value=region), \
             mock.patch.object(treasure.device, "grab", side_effect=lambda box, **k: bright.crop(box)), \
             mock.patch.object(treasure.vision, "read_text") as read_text:
            self.assertFalse(treasure.tap_visible())
        read_text.assert_not_called()

        dark = Image.new("RGB", (500, 300), (30, 30, 30))
        with mock.patch.object(treasure, "ready", return_value=True), \
             mock.patch.object(treasure.device, "current_region", return_value=region), \
             mock.patch.object(treasure.device, "grab", side_effect=lambda box, **k: dark.crop(box)), \
             mock.patch.object(treasure.vision, "read_text", return_value="Tap!"):
            self.assertTrue(treasure.tap_visible())

        with mock.patch.object(treasure, "ready", return_value=True), \
             mock.patch.object(treasure.device, "current_region", return_value=region), \
             mock.patch.object(treasure.device, "grab", side_effect=lambda box, **k: dark.crop(box)), \
             mock.patch.object(treasure.vision, "read_text", return_value=""), \
             mock.patch.object(treasure.vision, "reader", return_value=mock.MagicMock(readtext=lambda *_a, **_k: [(None, "Tap !", 0.9)])):
            self.assertTrue(treasure.tap_visible())

    def test_tap_visible_detects_battle_bake_chest_table_when_tap_text_missing(self):
        region = [0, 0, 1000, 500]
        canvas = np.full((500, 1000, 3), 25, dtype=np.uint8)
        # Crimson Battle Bake chest in center (0.36..0.62, 0.25..0.62)
        canvas[140:290, 400:580] = (40, 35, 210)  # BGR crimson
        # Golden rolling pins in bottom tray pill (0.40..0.57, 0.80..0.855 -> x=400..570, y=400..427)
        for px in (420, 460, 500, 540):
            canvas[406:424, px:px + 18] = (45, 200, 230)  # BGR golden yellow
        pil_chest = Image.fromarray(cv2.cvtColor(canvas, cv2.COLOR_BGR2RGB))

        with mock.patch.object(treasure, "ready", return_value=True), \
             mock.patch.object(treasure.device, "current_region", return_value=region), \
             mock.patch.object(treasure.device, "grab", side_effect=lambda box, **k: pil_chest.crop(box)), \
             mock.patch.object(treasure.vision, "read_text", return_value=""), \
             mock.patch.object(treasure.vision, "reader", return_value=mock.MagicMock(readtext=lambda *_a, **_k: [])):
            self.assertTrue(treasure.tap_visible())

        # If a green Claim button overlays the bottom tray, fallback must reject it
        btn_canvas = canvas.copy()
        btn_canvas[392:434, 410:560] = (40, 210, 50)
        pil_btn = Image.fromarray(cv2.cvtColor(btn_canvas, cv2.COLOR_BGR2RGB))
        with mock.patch.object(treasure, "ready", return_value=True), \
             mock.patch.object(treasure.device, "current_region", return_value=region), \
             mock.patch.object(treasure.device, "grab", side_effect=lambda box, **k: pil_btn.crop(box)), \
             mock.patch.object(treasure.vision, "read_text", return_value=""), \
             mock.patch.object(treasure.vision, "reader", return_value=mock.MagicMock(readtext=lambda *_a, **_k: [])):
            self.assertFalse(treasure.tap_visible())

    def test_wait_home_or_chest_clears_tap_popup_during_home_wait(self):
        fake_now = [100.0]

        def advance_time():
            fake_now[0] += 0.7
            return fake_now[0]

        find_results = [(False, 0.35), (False, 0.35), (False, 0.35), (True, 0.98)]
        with mock.patch.object(flow.time, "time", side_effect=advance_time), \
             mock.patch.object(flow.time, "sleep"), \
             mock.patch.object(flow, "dismiss_popups", return_value=[]), \
             mock.patch.object(flow.detect, "find_snip", side_effect=find_results), \
             mock.patch.object(flow.treasure, "ready", return_value=True), \
             mock.patch.object(flow.treasure, "tap_visible", side_effect=[True, False, False]), \
             mock.patch.object(flow.treasure, "continue_visible", return_value=False), \
             mock.patch.object(flow.treasure, "tap_chest", return_value=True) as tap_chest:
            found, score = flow._wait_home_or_chest(threading.Event(), timeout=10.0)

        self.assertTrue(found)
        self.assertGreaterEqual(score, 0.95)
        tap_chest.assert_called_once()

    def test_dismiss_popups_handles_updated_star_bonus_claim_modal(self):
        region = [0, 0, 1000, 500]
        canvas = np.full((500, 1000, 3), (40, 70, 110), dtype=np.uint8)
        # Bright white header letters in (0.28..0.72, 0.13..0.26)
        canvas[75:115, 340:660] = (255, 255, 255)
        # Green Claim button in (0.38..0.62, 0.71..0.86) -> center ~(500, 392)
        canvas[368:418, 430:570] = (30, 210, 45)
        pil = Image.fromarray(cv2.cvtColor(canvas, cv2.COLOR_BGR2RGB))

        with mock.patch.object(flow.config, "get", side_effect=lambda k, d=None: region if k == "game_region" else (["star_bonus"] if k == "popups" else d)), \
             mock.patch.object(flow.snips, "load_all", return_value={}), \
             mock.patch.object(flow.device, "look", side_effect=lambda *a, **k: contextlib.nullcontext()), \
             mock.patch.object(flow.device, "grab", side_effect=lambda box, **k: pil.crop(box)), \
             mock.patch.object(flow.vision, "read_text", return_value="Star Bonus received!"), \
             mock.patch.object(flow.mouse, "click_xy") as click_xy, \
             mock.patch.object(flow.time, "sleep"), \
             mock.patch.object(flow.log, "log"):
            closed = flow.dismiss_popups()

        self.assertEqual(closed, ["star_bonus"])
        click_xy.assert_called_once()
        cx, cy = click_xy.call_args.args
        self.assertAlmostEqual(cx, 500, delta=4)
        self.assertAlmostEqual(cy, 392, delta=4)

    def test_flow_detect_stage_recognizes_treasure_tap(self):
        from macroribai.ui import chathead

        with mock.patch.object(flow.device, "look", side_effect=lambda *a, **k: contextlib.nullcontext()), \
             mock.patch.object(flow.detect, "find_snip", return_value=(False, 0.0)), \
             mock.patch.object(flow.detect, "find_snip_match", return_value=(False, 0.0, None, None)), \
             mock.patch.object(flow, "dismiss_popups", return_value=[]), \
             mock.patch.object(flow.treasure, "ready", return_value=True), \
             mock.patch.object(flow.treasure, "claim_visible", return_value=False) as claim_vis, \
             mock.patch.object(flow.treasure, "continue_visible", return_value=False) as cont_vis, \
             mock.patch.object(flow.treasure, "tap_visible", return_value=True):
            stage = flow.detect_stage(threading.Event())

        self.assertEqual(stage, "treasure_tap")
        claim_vis.assert_not_called()
        cont_vis.assert_not_called()
        self.assertEqual(chathead.short_status("Treasure Hunt: tapping the chest"), "Opening chest…")
        self.assertEqual(chathead.short_status("Closing popup: star_bonus (Claim)"), "Claiming Star Bonus…")

    def test_start_sequence_clears_chest_that_appears_during_home_zoom(self):
        with mock.patch.object(flow.points, "for_snip", return_value="pt"), \
             mock.patch.object(flow, "_wait_home_or_chest", return_value=(True, 0.98)) as wait_home, \
             mock.patch.object(flow, "wait_for", return_value=(True, 0.98)), \
             mock.patch.object(flow.detect, "find_snip", return_value=(False, 0.30)), \
             mock.patch.object(flow.mouse, "zoom_out"), \
             mock.patch.object(flow, "dismiss_popups", return_value=[]), \
             mock.patch.object(flow.treasure, "ready", return_value=True), \
             mock.patch.object(flow.treasure, "tap_visible", return_value=True), \
             mock.patch.object(flow.treasure, "tap_chest", return_value=True) as tap_chest, \
             mock.patch.object(flow.verify, "click", return_value=True) as click_btn, \
             mock.patch.object(flow, "sleep"), \
             mock.patch.object(flow.log, "log"):
            ok = flow.run_start_sequence(threading.Event(), from_step=0)

        self.assertTrue(ok)
        tap_chest.assert_called_once()
        self.assertEqual(wait_home.call_count, 2)
        self.assertEqual(click_btn.call_count, len(flow.START_STEPS))

    def test_start_sequence_retries_fading_in_chest_without_star_bonus_popup(self):
        # Chest appears over Home during zoom/loot check and takes 3 polls before Tap! shows.
        with mock.patch.object(flow.points, "for_snip", return_value="pt"), \
             mock.patch.object(flow, "_wait_home_or_chest", return_value=(True, 0.98)) as wait_home, \
             mock.patch.object(flow, "wait_for", return_value=(True, 0.98)), \
             mock.patch.object(flow.detect, "find_snip", return_value=(False, 0.30)), \
             mock.patch.object(flow.mouse, "zoom_out"), \
             mock.patch.object(flow, "dismiss_popups", return_value=[]), \
             mock.patch.object(flow.treasure, "ready", return_value=True), \
             mock.patch.object(flow.treasure, "tap_visible", side_effect=[False, False, True]), \
             mock.patch.object(flow.treasure, "continue_visible", return_value=False), \
             mock.patch.object(flow.treasure, "claim_visible", return_value=False), \
             mock.patch.object(flow.treasure, "tap_chest", return_value=True) as tap_chest, \
             mock.patch.object(flow.verify, "click", return_value=True) as click_btn, \
             mock.patch.object(flow, "sleep"), \
             mock.patch.object(flow.log, "log"):
            ok = flow.run_start_sequence(threading.Event(), from_step=0)

        self.assertTrue(ok)
        tap_chest.assert_called_once()
        self.assertEqual(wait_home.call_count, 2)
        self.assertEqual(click_btn.call_count, len(flow.START_STEPS))

    def test_start_sequence_skips_second_resource_wall_scan_when_first_finds_no_walls(self):
        def fake_upgrade(_amt, _stop, show=None, resource="gold"):
            flow.walls.last_search["no_walls"] = True
            return 0

        with mock.patch.object(flow.points, "for_snip", return_value="pt"), \
             mock.patch.object(flow, "_wait_home_or_chest", return_value=(True, 0.98)), \
             mock.patch.object(flow, "wait_for", return_value=(True, 0.98)), \
             mock.patch.object(flow.detect, "find_snip", return_value=(False, 0.30)), \
             mock.patch.object(flow.mouse, "zoom_out"), \
             mock.patch.object(flow, "dismiss_popups", return_value=[]), \
             mock.patch.object(flow.treasure, "ready", return_value=False), \
             mock.patch.object(flow.verify, "click", return_value=True), \
             mock.patch.object(flow.walls, "upgrade_affordable", side_effect=fake_upgrade) as upg, \
             mock.patch.object(flow.walls, "close_panel", return_value=True), \
             mock.patch.object(flow.history, "village"), \
             mock.patch.object(flow.history, "flush_walls"), \
             mock.patch.object(flow, "no_walls_seen", [0]), \
             mock.patch.object(flow, "sleep"), \
             mock.patch.object(flow.log, "log"):
            ok = flow.run_start_sequence(
                threading.Event(),
                from_step=0,
                read_home_loot=lambda: {"gold": 20_000_000, "elixir": 20_000_000, "dark": 0},
                wall_gold={"gold": 10_000_000, "elixir": 10_000_000, "mode": "any"},
            )

        self.assertTrue(ok)
        upg.assert_called_once()  # gold ran and exhausted list; elixir search was skipped

    def test_start_sequence_skips_home_zoom_when_no_wall_upgrade_needed(self):
        with mock.patch.object(flow.points, "for_snip", return_value="pt"), \
             mock.patch.object(flow, "_wait_home_or_chest", return_value=(True, 0.98)), \
             mock.patch.object(flow, "wait_for", return_value=(True, 0.98)), \
             mock.patch.object(flow.detect, "find_snip", return_value=(False, 0.30)), \
             mock.patch.object(flow.mouse, "zoom_out") as zoom_out, \
             mock.patch.object(flow, "dismiss_popups", return_value=[]), \
             mock.patch.object(flow.treasure, "ready", return_value=False), \
             mock.patch.object(flow.verify, "click", return_value=True), \
             mock.patch.object(flow.history, "village"), \
             mock.patch.object(flow, "sleep"), \
             mock.patch.object(flow.log, "log"):
            ok = flow.run_start_sequence(
                threading.Event(),
                from_step=0,
                read_home_loot=lambda: {"gold": 500_000, "elixir": 500_000, "dark": 0},
                wall_gold={"gold": 10_000_000, "elixir": 10_000_000, "mode": "any"},
            )

        self.assertTrue(ok)
        zoom_out.assert_not_called()


class LootMultiplierTests(unittest.TestCase):
    def test_run_search_uses_unscaled_minimums_without_multiplier_ocr_delay(self):
        base1 = {"gold": 700_000, "elixir": 700_000, "dark": 2_000}
        # Two identical reads per base for stability check
        reads = [base1, base1]
        mult_cb = mock.Mock(return_value=3)

        with mock.patch.object(flow.points, "for_snip", return_value="Next point"), \
             mock.patch.object(flow.detect, "find_snip", side_effect=lambda n: (True, 1.0) if n == flow.SEARCH_SNIP else (False, 0.0)), \
             mock.patch.object(flow.device, "look", side_effect=lambda *a, **k: contextlib.nullcontext()), \
             mock.patch.object(flow, "checkpoint", return_value=False), \
             mock.patch.object(flow, "sleep"), \
             mock.patch.object(flow.mouse, "zoom_out"), \
             mock.patch.object(flow.verify, "click", return_value=True) as click_next, \
             mock.patch.object(flow.history, "base_seen"), \
             mock.patch.object(flow.log, "log"):
            result = flow.run_search(
                threading.Event(),
                None,
                {"gold": 500_000, "elixir": 500_000, "dark": 0},
                "all",
                lambda **_k: reads.pop(0),
                mock.Mock(),
                read_loot_multiplier=mult_cb,
            )

        self.assertEqual(result, base1)
        mult_cb.assert_not_called()
        click_next.assert_not_called()

    def test_pick_raw_number_drops_top_header_and_trailing_badge(self):
        # Simulate EasyOCR boxes: low-conf header at top y=0..25, real loot y=50..105, trailing 2x/3x/4x badge far or close right
        for badge_digit in ("2", "3", "4"):
            detections = [
                ([[10, 0], [180, 0], [180, 25], [10, 25]], badge_digit, 0.15),
                ([[10, 50], [140, 50], [140, 105], [10, 105]], "1 588 022", 0.85),
                ([[210, 55], [250, 55], [250, 100], [210, 100]], badge_digit, 0.70),
            ]
            self.assertEqual(loot._pick_raw_number(detections, height=108), 1588022)
            close_badge = [
                ([[10, 50], [140, 50], [140, 105], [10, 105]], f"989 081 {badge_digit}x", 0.88),
            ]
            self.assertEqual(loot._pick_raw_number(close_badge, height=108), 989081)
            split_badge = [
                ([[10, 50], [140, 50], [140, 105], [10, 105]], "989 081", 0.88),
                ([[160, 55], [190, 55], [190, 100], [160, 100]], f"{badge_digit}X", 0.80),
            ]
            self.assertEqual(loot._pick_raw_number(split_badge, height=108), 989081)

        # Thousands group ('000' after '2 400') with a 0.95x gap must stay joined instead of becoming 2400
        split_24m = [
            ([[10, 40], [100, 40], [100, 90], [10, 90]], "2 400", 0.90),
            ([[148, 40], [215, 40], [215, 90], [148, 90]], "000", 0.88),
        ]
        self.assertEqual(loot._pick_raw_number(split_24m, height=100), 2400000)

    def test_trim_junk_does_not_collapse_truncated_2400000_to_2400(self):
        from macroribai import digits

        # Build a synthetic 6-digit mask shaped like [2] [400] [00] using real digit templates
        by_digit = {d: img for d, img in digits.templates()}
        glyph_imgs = [by_digit[d] for d in "240000"]
        # Match Clash grouping gaps: [2]  [4 0 0]  [0 0]
        xs = [5, 32, 50, 68, 95, 113]
        mask = np.zeros((32, 136), dtype=np.uint8)
        for x, tpl in zip(xs, glyph_imgs):
            tile = ((tpl - tpl.min()) > (tpl.max() - tpl.min()) * 0.5).astype(np.uint8) * 255
            h, w = tile.shape
            mask[4:4 + h, x:x + w] = tile

        cleaned = digits.trim_junk(mask)
        value, confident = digits.read(cleaned)
        self.assertNotEqual(value, 2400)
        self.assertFalse(confident)

    def test_has_top_header_distinguishes_yellow_header_from_white_digits(self):
        normal = np.zeros((100, 160, 3), dtype=np.uint8)
        normal[:16, 40:120] = (255, 255, 255)   # bright white Gold digits right at top
        self.assertFalse(loot.has_top_header(normal))

        shifted = np.zeros((100, 160, 3), dtype=np.uint8)
        shifted[:16, 40:140] = (40, 200, 245)   # yellow/amber 'Loot Available 2x:' header in BGR
        shifted[24:56, 40:130] = (255, 255, 255)
        self.assertTrue(loot.has_top_header(shifted))

    def test_read_number_area_rejects_phantom_leading_digit_confirmed_by_raw_ocr(self):
        fake = np.zeros((40, 120, 3), dtype=np.uint8)
        with mock.patch.object(loot, "_digit_mask", return_value=(np.zeros((40, 120), dtype=np.uint8), (20.0, 18.0))), \
             mock.patch.object(loot, "_number_from_mask_with_source", return_value=(26034865, True)), \
             mock.patch.object(loot, "_read_number_raw", return_value=6034865) as raw_ocr:
            self.assertEqual(loot.read_number_area(fake), 6034865)
        raw_ocr.assert_called_once()

        with mock.patch.object(loot, "_digit_mask", return_value=(np.zeros((40, 120), dtype=np.uint8), (20.0, 18.0))), \
             mock.patch.object(loot, "_number_from_mask_with_source", return_value=(26034865, False)), \
             mock.patch.object(loot, "_read_number_raw", return_value=26034865):
            self.assertEqual(loot.read_number_area(fake), 26034865)

    def test_tap_chest_bursts_rapidly_until_continue_appears(self):
        waits = []
        spots = [None, None, (500, 600), (500, 600)]
        with mock.patch.object(treasure, "_tap_chest_once"), \
             mock.patch.object(treasure, "_wait", side_effect=lambda secs, _c: waits.append(secs)), \
             mock.patch.object(treasure, "MORE_ITEMS", 1), \
             mock.patch.object(treasure.time, "sleep"), \
             mock.patch.object(treasure, "_locate_button", side_effect=spots), \
             mock.patch.object(treasure.mouse, "click_xy") as click_xy, \
             mock.patch.object(treasure.history, "event"), \
             mock.patch.object(treasure.log, "log"):
            ok = treasure.tap_chest(lambda: None)

        self.assertTrue(ok)
        click_xy.assert_called_once_with(500, 600)
        self.assertEqual(waits, [
            treasure.TAP_EVERY,
            treasure.TAP_EVERY,
            treasure.TAP_EVERY,
            treasure.LAST_TAP_WAIT,
            treasure.EXTRA_TAP_WAIT,
            treasure.EXTRA_TAP_WAIT,
        ])
        self.assertLessEqual(treasure.TAP_EVERY, 0.20)
        self.assertLessEqual(treasure.EXTRA_TAP_WAIT, 0.25)

    def test_hoggy_bank_continue_and_wooden_chest_hammer_tray_detection(self):
        from PIL import Image
        import numpy as np

        # 1) Green Continue button fallback via color mask + OCR when template misses
        canvas = np.full((1080, 1920, 3), (25, 25, 35), dtype=np.uint8)
        # Bright green Continue button at x=855..1065, y=905..955 (inside 0.36..0.64, 0.78..0.95)
        canvas[905:955, 855:1065] = (40, 210, 80)  # BGR bright lime green
        # White header pixels for Hoggy Bank Rewards guard
        canvas[110:150, 760:1160] = (245, 245, 245)

        def grab_canvas(box):
            x0, y0, x1, y1 = [int(v) for v in box]
            crop_bgr = canvas[max(0, y0):min(1080, y1), max(0, x0):min(1920, x1)]
            return Image.fromarray(cv2.cvtColor(crop_bgr, cv2.COLOR_BGR2RGB))

        with mock.patch.object(treasure.device, "current_region", return_value=(0, 0, 1920, 1080)), \
             mock.patch.object(treasure.device, "grab", side_effect=grab_canvas), \
             mock.patch.object(treasure.vision, "read_text", return_value="Continue"):
            spot = treasure.find_continue_button((0, 0, 1920, 1080))
        self.assertIsNotNone(spot)
        self.assertAlmostEqual(spot[0], 960, delta=6)
        self.assertAlmostEqual(spot[1], 930, delta=6)

        with mock.patch.object(flow.device, "grab", side_effect=grab_canvas), \
             mock.patch.object(flow.vision, "read_text", side_effect=["Continue", "Hoggy Bank Rewards"]):
            bank_spot = flow._find_bank_rewards_button((0, 0, 1920, 1080))
        self.assertEqual(bank_spot, spot)

        # 2) Common wooden chest + 4 silver hammers tray fallback when Tap! fades
        chest_canvas = np.full((1080, 1920, 3), (15, 15, 20), dtype=np.uint8)
        # Warm brown chest in center (x=0.36..0.62, y=0.25..0.62 -> x=691..1190, y=270..669)
        chest_canvas[340:590, 810:1090] = (55, 110, 175)  # BGR brown/amber (H~16, S~175, V~175)
        # Dark wooden tray with 4 bright silver hammer heads at x=0.36..0.64, y=0.78..0.90 (x=691..1228, y=842..972)
        for hx in (770, 870, 970, 1070):
            chest_canvas[870:905, hx:hx + 34] = (205, 205, 210)

        with mock.patch.object(treasure.device, "grab", side_effect=lambda b: Image.fromarray(cv2.cvtColor(chest_canvas[b[1]:b[3], b[0]:b[2]], cv2.COLOR_BGR2RGB))):
            self.assertTrue(treasure._chest_table_visible(0, 0, 1920, 1080))


class PickRewardEventTests(unittest.TestCase):
    def setUp(self):
        self._orig_enabled = getattr(pick_reward_event, "ENABLED", False)
        pick_reward_event.ENABLED = True

    def tearDown(self):
        pick_reward_event.ENABLED = self._orig_enabled

    def test_event_is_disabled_by_default(self):
        self.assertFalse(self._orig_enabled)

    @staticmethod
    def _make_reward_frame(layout="in_battle", cards_spec=()):
        """Build a synthetic 1280x720 BGR Pick a Reward frame matching normalized banner and card geometry."""
        w, h = 1280, 720
        canvas = np.full((h, w, 3), (45, 75, 45), dtype=np.uint8)
        ry0, ry1, cy0, cy1, cxs = (
            (0.138, 0.205, 0.305, 0.737, ((0.221, 0.382), (0.422, 0.583), (0.622, 0.784)))
            if layout == "in_battle"
            else (0.250, 0.308, 0.331, 0.782, ((0.209, 0.377), (0.419, 0.587), (0.628, 0.795)))
        )
        # Crimson banner + white text strokes in center
        canvas[int(h * ry0):int(h * ry1), int(w * 0.34):int(w * 0.66)] = (35, 35, 195)
        canvas[int(h * (ry0 + 0.015)):int(h * (ry1 - 0.015)), int(w * 0.42):int(w * 0.58)] = (250, 250, 250)

        for idx, (cx0, cx1) in enumerate(cxs):
            x0, x1 = int(w * cx0), int(w * cx1)
            y0, y1 = int(h * cy0), int(h * cy1)
            spec = cards_spec[idx] if idx < len(cards_spec) else {}
            # Dark grey/slate card body
            canvas[y0:y1, x0:x1] = (70, 62, 55)
            bdr_col = (40, 195, 235) if spec.get("gold_border") else (220, 220, 225)
            cv2.rectangle(canvas, (x0, y0), (x1, y1), bdr_col, 4)
            cw, ch = x1 - x0, y1 - y0
            if spec.get("thumb"):
                # Warm peach/gold thumbs-up badge in top-right (BGR)
                ty0, ty1 = y0 + int(ch * 0.06), y0 + int(ch * 0.20)
                tx0, tx1 = x0 + int(cw * 0.70), x0 + int(cw * 0.92)
                canvas[ty0:ty1, tx0:tx1] = (120, 175, 235)
            if spec.get("sub"):
                # Light EVENT CURRENCY subtitle strip at y=0.78..0.84
                canvas[y0 + int(ch * 0.79):y0 + int(ch * 0.83), x0 + int(cw * 0.20):x0 + int(cw * 0.80)] = (230, 230, 230)
            icon_col = spec.get("icon_bgr")
            if icon_col is not None:
                iy0, iy1 = y0 + int(ch * 0.25), y0 + int(ch * 0.48)
                ix0, ix1 = x0 + int(cw * 0.28), x0 + int(cw * 0.72)
                canvas[iy0:iy1, ix0:ix1] = icon_col
        return canvas

    def test_detect_reward_layout_matches_both_modes_and_skips_ocr_on_negative(self):
        in_battle = self._make_reward_frame("in_battle")
        victory = self._make_reward_frame("victory")
        plain = np.full((720, 1280, 3), (45, 90, 45), dtype=np.uint8)

        self.assertEqual(pick_reward_event.detect_reward_layout(in_battle)[0], "in_battle")
        self.assertEqual(pick_reward_event.detect_reward_layout(victory)[0], "victory")
        with mock.patch.object(pick_reward_event.vision, "read_text") as read_text:
            self.assertIsNone(pick_reward_event.detect_reward_layout(plain))
        read_text.assert_not_called()

    def test_rarity_order_dual_thumbs_elixir_guard_and_full_cap(self):
        # 1) Dual thumbs-up on Clay + Rune: must pick Rune (Card 2) over Clay (Card 0) and Wood (Card 1)
        dual = self._make_reward_frame("victory", cards_spec=[
            {"icon_bgr": (35, 195, 225), "thumb": True, "sub": True},                         # Clay (Yellow) 👍
            {"icon_bgr": (55, 100, 175), "thumb": False, "sub": True},                        # Wood (Brown)
            {"icon_bgr": (200, 45, 190), "thumb": True, "sub": True, "gold_border": True},    # Rune (Violet) 👍
        ])
        det = pick_reward_event.detect_reward_layout(dual)
        cards = [pick_reward_event.classify_reward_card(dual, det[1][0], det[1][1], cx0, cx1, use_ocr=False) for cx0, cx1 in det[2]]
        self.assertEqual([c["kind"] for c in cards], ["clay", "wood", "rune"])
        self.assertEqual(pick_reward_event.choose_best_reward_card(cards), 2)

        # 2) Violet Elixir in Card 1 without gold border / Event Currency subtitle must NOT look like Rune
        elixir_frame = self._make_reward_frame("in_battle", cards_spec=[
            {"icon_bgr": (175, 175, 175), "thumb": True, "sub": True},   # Rock (Grey) 👍
            {"icon_bgr": (210, 40, 195), "thumb": False, "sub": False},   # Elixir (Violet, NOT currency)
            {"icon_bgr": (55, 100, 175), "thumb": False, "sub": False},   # Troop
        ])
        det2 = pick_reward_event.detect_reward_layout(elixir_frame)
        cards2 = [pick_reward_event.classify_reward_card(elixir_frame, det2[1][0], det2[1][1], cx0, cx1, use_ocr=False) for cx0, cx1 in det2[2]]
        self.assertIsNone(cards2[1]["kind"])
        self.assertEqual(pick_reward_event.choose_best_reward_card(cards2), 0)

        # 3) Full Rune capacity (You have: 250/250) skips Rune and picks uncapped Clay
        full_rune_cards = [
            {"kind": "clay", "rarity": 3, "thumb": True, "full": False},
            {"kind": "wood", "rarity": 1, "thumb": False, "full": False},
            {"kind": "rune", "rarity": 4, "thumb": True, "full": True},
        ]
        self.assertEqual(pick_reward_event.choose_best_reward_card(full_rune_cards), 0)

        # Verify You have: 250/250 OCR cap detection on classify_reward_card
        with mock.patch.object(pick_reward_event.vision, "read_text", side_effect=["Rune Event Currency", "You have: 250/250"]):
            capped = pick_reward_event.classify_reward_card(dual, det[1][0], det[1][1], det[2][2][0], det[2][2][1], use_ocr=True)
        self.assertEqual(capped["kind"], "rune")
        self.assertTrue(capped["full"])

    def test_pick_reward_if_visible_works_without_legacy_snips_and_integrates_with_flow(self):
        from macroribai import smart_attack
        from macroribai.ui import chathead

        frame = self._make_reward_frame("in_battle", cards_spec=[
            {"icon_bgr": (35, 195, 225), "thumb": True, "sub": True},   # Clay
            {"icon_bgr": (210, 40, 195), "thumb": False, "sub": False},  # Elixir
            {"icon_bgr": (175, 175, 175), "thumb": False, "sub": True},  # Rock
        ])
        pil_reward = Image.fromarray(cv2.cvtColor(frame, cv2.COLOR_BGR2RGB))
        pil_plain = Image.new("RGB", (1280, 720), (45, 90, 45))
        grabs = [pil_reward, pil_reward, pil_plain]

        with mock.patch.object(treasure, "ready", return_value=False), \
             mock.patch.object(pick_reward_event.device, "current_region", return_value=(0, 0, 1280, 720)), \
             mock.patch.object(pick_reward_event.device, "grab", side_effect=lambda *_a, **_k: grabs.pop(0) if grabs else pil_plain), \
             mock.patch.object(pick_reward_event, "_wait"), \
             mock.patch.object(pick_reward_event.mouse, "click_xy") as click_xy, \
             mock.patch.object(pick_reward_event.history, "event") as hist_event, \
             mock.patch.object(pick_reward_event.log, "log") as log_msg, \
             mock.patch.object(smart_attack, "classify_bar", return_value={"troops": [], "spells": [], "raw": []}) as scan_bar:
            picked = pick_reward_event.pick_reward_if_visible(use_ocr=False)

        self.assertTrue(picked)
        self.assertGreaterEqual(scan_bar.call_count, 1)
        click_xy.assert_called_once()
        cx, _cy = click_xy.call_args.args
        self.assertTrue(int(1280 * 0.221) <= cx <= int(1280 * 0.382))
        hist_event.assert_called_once_with("🎁", "Pick a Reward", "Clay")
        log_msg.assert_called_once_with("Pick a Reward (battle): selected Clay")
        self.assertEqual(chathead.short_status("Pick a Reward (100%): selected Rune"), "Reward: Rune")

        # Stage detection must prioritize Pick a Reward over Surrender/End Battle underneath
        with mock.patch.object(flow.device, "look", side_effect=lambda *a, **k: contextlib.nullcontext()), \
             mock.patch.object(flow, "dismiss_popups", return_value=[]), \
             mock.patch.object(flow.treasure, "ready", return_value=False), \
             mock.patch.object(flow.pick_reward_event, "pick_reward_visible", return_value=True), \
             mock.patch.object(flow, "_find_snip_optional", side_effect=lambda n: (n in ("end_battle", "surrender"), 0.99 if n in ("end_battle", "surrender") else 0.0)):
            self.assertEqual(flow.detect_stage(threading.Event()), "pick_reward")

        # run_battle must claim Pick a Reward before surrendering at target_pct
        with mock.patch.object(flow.config, "get", return_value=False), \
             mock.patch.object(flow.detect, "find_snip", return_value=(False, 0.0)), \
             mock.patch.object(flow.treasure, "claim_visible", return_value=False), \
             mock.patch.object(flow.pick_reward_event, "pick_reward_if_visible", side_effect=[True, False, False]) as pick_fn, \
             mock.patch.object(flow, "_wait_for_leftovers"), \
             mock.patch.object(flow, "_end_battle_and_go_home", return_value=True), \
             mock.patch.object(flow.history, "battle_end"):
            self.assertTrue(flow.run_battle(threading.Event(), None, 30, lambda: 30))
        self.assertEqual(pick_fn.call_count, 3)

    def test_victory_with_shrunk_full_card_detects_layout_and_skips_full_card(self):
        # Build a 100% Victory frame where Card 0 is shrunk/dimmed with a red "Full!" badge
        frame = self._make_reward_frame("victory", cards_spec=[
            {},  # overwritten below with shrunk Full! card
            {"icon_bgr": (55, 100, 175), "thumb": False, "sub": True},                        # Wood
            {"icon_bgr": (200, 45, 190), "thumb": True, "sub": True, "gold_border": True},    # Rune 👍
        ])
        h, w = frame.shape[:2]
        # Erase Card 0 outer bright borders and draw a smaller dimmed card with red "Full!" ribbon at top-left
        x0, x1 = int(w * 0.200), int(w * 0.386)
        y0, y1 = int(h * 0.325), int(h * 0.790)
        frame[y0:y1, x0:x1] = (45, 75, 45)
        sx0, sx1 = int(w * 0.236), int(w * 0.361)
        sy0, sy1 = int(h * 0.380), int(h * 0.718)
        frame[sy0:sy1, sx0:sx1] = (60, 56, 52)
        cv2.rectangle(frame, (sx0, sy0), (sx1, sy1), (110, 110, 115), 3)
        # Red "Full!" ribbon at top-left of Card 0 slot
        frame[int(h * 0.370):int(h * 0.420), int(w * 0.228):int(w * 0.290)] = (35, 35, 200)

        det = pick_reward_event.detect_reward_layout(frame)
        self.assertIsNotNone(det)
        self.assertEqual(det[0], "victory")
        cards = [pick_reward_event.classify_reward_card(frame, det[1][0], det[1][1], cx0, cx1, use_ocr=False) for cx0, cx1 in det[2]]
        self.assertTrue(cards[0]["full"])
        self.assertEqual(cards[1]["kind"], "wood")
        self.assertEqual(cards[2]["kind"], "rune")
        self.assertEqual(pick_reward_event.choose_best_reward_card(cards), 2)

    def test_disabled_or_commented_out_flag_turns_event_into_instant_noop(self):
        orig_enabled = getattr(pick_reward_event, "ENABLED", True)
        try:
            with mock.patch.object(pick_reward_event.device, "grab") as grab:
                pick_reward_event.ENABLED = False
                self.assertFalse(pick_reward_event.is_enabled())
                self.assertFalse(pick_reward_event.pick_reward_visible(region=(0, 0, 1280, 720)))
                self.assertFalse(pick_reward_event.pick_reward_if_visible(region=(0, 0, 1280, 720)))
                grab.assert_not_called()

                # Simulating commenting out `ENABLED = True` (`# ENABLED = True`)
                delattr(pick_reward_event, "ENABLED")
                self.assertFalse(pick_reward_event.is_enabled())
                self.assertFalse(pick_reward_event.pick_reward_visible(region=(0, 0, 1280, 720)))
                self.assertFalse(pick_reward_event.pick_reward_if_visible(region=(0, 0, 1280, 720)))
                grab.assert_not_called()
        finally:
            pick_reward_event.ENABLED = orig_enabled

    def test_full_event_currency_picks_troops_then_loot_and_deploys_bonus_troops(self):
        from macroribai import smart_attack
        from macroribai.ui import chathead

        # Build an in-battle frame where Card 0 is shrunk Full! Rock, Card 1 is Loot (Elixir),
        # and Card 2 is a Troop card (top-left white x6 count inside icon, dark mid band).
        frame = self._make_reward_frame("in_battle", cards_spec=[
            {},  # overwritten with shrunk Full! card below
            {"icon_bgr": (210, 40, 195), "thumb": False, "sub": False},  # Elixir
            {"icon_bgr": (95, 75, 115), "thumb": False, "sub": False},   # Troop portrait
        ])
        h, w = frame.shape[:2]
        # Card 0 shrunk Full! ribbon
        frame[int(h * 0.300):int(h * 0.742), int(w * 0.215):int(w * 0.388)] = (45, 75, 45)
        sx0, sx1 = int(w * 0.242), int(w * 0.362)
        sy0, sy1 = int(h * 0.355), int(h * 0.690)
        frame[sy0:sy1, sx0:sx1] = (60, 56, 52)
        cv2.rectangle(frame, (sx0, sy0), (sx1, sy1), (110, 110, 115), 3)
        frame[int(h * 0.345):int(h * 0.395), int(w * 0.236):int(w * 0.296)] = (35, 35, 200)

        # Card 1 white numeric amount strip in y=0.52..0.61 of the card (Loot)
        cx1_x0, cx1_x1 = int(w * 0.422), int(w * 0.583)
        cy_y0, cy_y1 = int(h * 0.305), int(h * 0.737)
        cw1, ch1 = cx1_x1 - cx1_x0, cy_y1 - cy_y0
        frame[cy_y0 + int(ch1 * 0.53):cy_y0 + int(ch1 * 0.59), cx1_x0 + int(cw1 * 0.26):cx1_x0 + int(cw1 * 0.74)] = (245, 245, 245)

        # Card 2 white xN badge in top-left of icon box y=0.22..0.33, x=0.22..0.48 (Troop)
        cx2_x0, cx2_x1 = int(w * 0.622), int(w * 0.784)
        cw2 = cx2_x1 - cx2_x0
        frame[cy_y0 + int(ch1 * 0.23):cy_y0 + int(ch1 * 0.32), cx2_x0 + int(cw2 * 0.24):cx2_x0 + int(cw2 * 0.46)] = (248, 248, 248)

        det = pick_reward_event.detect_reward_layout(frame)
        self.assertIsNotNone(det)
        cards = [pick_reward_event.classify_reward_card(frame, det[1][0], det[1][1], cx0, cx1, use_ocr=False) for cx0, cx1 in det[2]]
        self.assertTrue(cards[0]["full"])
        self.assertEqual(cards[1]["category"], "loot")
        self.assertEqual(cards[2]["category"], "troop")
        self.assertEqual(pick_reward_event.choose_best_reward_card(cards), 2)

        # If Troop card is somehow also Full, Loot beats the Full Troop card
        troop_full = [dict(cards[0]), dict(cards[1]), dict(cards[2], full=True)]
        self.assertEqual(pick_reward_event.choose_best_reward_card(troop_full), 1)

        # Even if Card 0 Full had thumbs-up or rarity, non-full Loot beats it cleanly
        self.assertEqual(
            pick_reward_event.choose_best_reward_card([
                {"kind": "rock", "category": "currency", "rarity": 2, "thumb": True, "full": True},
                {"kind": None, "category": "loot", "rarity": 0, "thumb": False, "full": False},
                {"kind": None, "category": "other", "rarity": 0, "thumb": False, "full": False},
            ]),
            1,
        )

        # Picking Troop in battle must scan the troop bar and deploy bonus units placed in right-side dashed slots
        bonus_card = {"slot": 7, "count": 6, "center": (900, 660), "box": (870, 620, 60, 80)}
        pil_reward = Image.fromarray(cv2.cvtColor(frame, cv2.COLOR_BGR2RGB))
        pil_plain = Image.new("RGB", (1280, 720), (45, 90, 45))
        grabs = [pil_reward, pil_reward, pil_plain]
        bar_scans = [
            {"troops": [], "spells": [bonus_card], "raw": [bonus_card]},
            {"troops": [], "spells": [], "raw": []},
        ]

        try:
            with mock.patch.object(pick_reward_event.device, "current_region", return_value=(0, 0, 1280, 720)), \
                 mock.patch.object(pick_reward_event.device, "grab", side_effect=lambda *_a, **_k: grabs.pop(0) if grabs else pil_plain), \
                 mock.patch.object(pick_reward_event, "_wait"), \
                 mock.patch.object(pick_reward_event.time, "sleep"), \
                 mock.patch.object(pick_reward_event.mouse, "click_xy") as click_xy, \
                 mock.patch.object(pick_reward_event.history, "event") as hist_event, \
                 mock.patch.object(pick_reward_event.log, "log") as log_msg, \
                 mock.patch.object(smart_attack, "classify_bar", side_effect=itertools.chain(bar_scans, itertools.repeat({"troops": [], "spells": [], "raw": []}))), \
                 mock.patch.object(smart_attack, "perimeter_points", return_value=[(200, 200), (800, 200)]), \
                 mock.patch.object(smart_attack, "safe_fallback_points", return_value=[(200, 200)]), \
                 mock.patch.object(smart_attack, "filter_safe_points", side_effect=lambda pts: list(pts)), \
                 mock.patch.object(smart_attack, "deploy_card_units") as deploy_card:
                picked = pick_reward_event.pick_reward_if_visible(use_ocr=False)

            self.assertTrue(picked)
            click_xy.assert_called_once()
            cx, _cy = click_xy.call_args.args
            self.assertTrue(int(1280 * 0.622) <= cx <= int(1280 * 0.784))
            hist_event.assert_called_once_with("🎁", "Pick a Reward", "Troops")
            deploy_card.assert_called_once()
            self.assertEqual(deploy_card.call_args.args[0], bonus_card)
            self.assertEqual(chathead.short_status("Pick a Reward: deploying 6 bonus unit(s)..."), "Deploying bonus troops…")
            log_msg.assert_any_call("Pick a Reward (battle): selected Troops")

            # Picking with deploy_bonus=False sets pending flag and deploy_pending_bonus_units deploys it later
            grabs2 = [pil_reward, pil_reward, pil_plain]
            bar_scans2 = [
                {"troops": [], "spells": [bonus_card], "raw": [bonus_card]},
                {"troops": [], "spells": [], "raw": []},
            ]
            with mock.patch.object(pick_reward_event.device, "current_region", return_value=(0, 0, 1280, 720)), \
                 mock.patch.object(pick_reward_event.device, "grab", side_effect=lambda *_a, **_k: grabs2.pop(0) if grabs2 else pil_plain), \
                 mock.patch.object(pick_reward_event, "_wait"), \
                 mock.patch.object(pick_reward_event.time, "sleep"), \
                 mock.patch.object(pick_reward_event.mouse, "click_xy"), \
                 mock.patch.object(smart_attack, "classify_bar", side_effect=itertools.chain(bar_scans2, itertools.repeat({"troops": [], "spells": [], "raw": []}))), \
                 mock.patch.object(smart_attack, "perimeter_points", return_value=[(200, 200)]), \
                 mock.patch.object(smart_attack, "safe_fallback_points", return_value=[(200, 200)]), \
                 mock.patch.object(smart_attack, "filter_safe_points", side_effect=lambda pts: list(pts)), \
                 mock.patch.object(smart_attack, "deploy_card_units") as deploy_deferred:
                self.assertTrue(pick_reward_event.pick_reward_if_visible(use_ocr=False, deploy_bonus=False))
                deploy_deferred.assert_not_called()
                self.assertEqual(pick_reward_event.deploy_pending_bonus_units(), 6)
                deploy_deferred.assert_called_once()
                self.assertEqual(pick_reward_event.deploy_pending_bonus_units(), 0)
        finally:
            pick_reward_event._pending_bonus_deploy = False
            pick_reward_event._pending_bonus_is_spell = False
            pick_reward_event._pending_bonus_expect_added = False

    def test_in_battle_pick_also_deploys_undeployed_hero_and_taps_ready_ability(self):
        from macroribai import smart_attack

        frame = self._make_reward_frame("in_battle", cards_spec=[
            {"icon_bgr": (35, 195, 225), "thumb": True, "sub": True},
            {"icon_bgr": (210, 40, 195), "thumb": False, "sub": False},
            {"icon_bgr": (175, 175, 175), "thumb": False, "sub": True},
        ])
        pil_reward = Image.fromarray(cv2.cvtColor(frame, cv2.COLOR_BGR2RGB))
        pil_plain = Image.new("RGB", (1280, 720), (45, 90, 45))
        grabs = [pil_reward, pil_reward, pil_plain]
        undeployed = {"slot": 3, "count": None, "undeployed": True, "center": (420, 660),
                      "box": (390, 620, 60, 80), "is_colored": True, "has_health_bar": False}
        ready = {"slot": 4, "count": None, "undeployed": False, "center": (520, 660),
                 "box": (490, 620, 60, 80), "is_colored": True, "has_health_bar": True, "card_img": object()}
        bar = {"troops": [], "spells": [], "raw": [undeployed, ready]}
        scans = itertools.repeat(bar)

        with mock.patch.object(pick_reward_event.device, "current_region", return_value=(0, 0, 1280, 720)), \
             mock.patch.object(pick_reward_event.device, "grab", side_effect=lambda *_a, **_k: grabs.pop(0) if grabs else pil_plain), \
             mock.patch.object(pick_reward_event, "_wait"), \
             mock.patch.object(pick_reward_event.time, "sleep"), \
             mock.patch.object(pick_reward_event.mouse, "click_xy"), \
             mock.patch.object(smart_attack, "classify_bar", side_effect=lambda *a, **k: next(scans)), \
             mock.patch.object(smart_attack, "perimeter_points", return_value=[(200, 200)]), \
             mock.patch.object(smart_attack, "filter_safe_points", side_effect=lambda pts: list(pts)), \
             mock.patch.object(smart_attack, "_border_purple_glow", side_effect=lambda img: 0.3 if img is ready["card_img"] else 0.0), \
             mock.patch.object(smart_attack, "_deploy_uncounted_card") as deploy_hero, \
             mock.patch.object(smart_attack, "_tap") as tap:
            self.assertTrue(pick_reward_event.pick_reward_if_visible(use_ocr=False))

        deploy_hero.assert_called_once()
        self.assertEqual(deploy_hero.call_args.args[0], undeployed["center"])
        tap.assert_called_once()
        self.assertEqual(tap.call_args.args[0], ready["center"])

    def test_purple_troop_card_never_misclassifies_as_rune_and_final_recovery_clears_spells(self):
        from macroribai import smart_attack

        # Purple troop portrait (like C.O.O.K.I.E) with white top-left xN badge + white text in lower label strip
        # must classify as category="troop" (kind=None), NEVER kind="rune".
        frame = self._make_reward_frame("in_battle", cards_spec=[
            {"icon_bgr": (175, 175, 175), "thumb": False, "sub": True},  # Rock (will mark full below)
            {"icon_bgr": (210, 40, 195), "thumb": False, "sub": False},  # Elixir
            {"icon_bgr": (200, 45, 190), "thumb": True, "sub": True},    # Purple Troop (silver border, NO gold border!)
        ])
        h, w = frame.shape[:2]
        cy_y0, cy_y1 = int(h * 0.305), int(h * 0.737)
        ch1 = cy_y1 - cy_y0
        cx2_x0, cx2_x1 = int(w * 0.622), int(w * 0.784)
        cw2 = cx2_x1 - cx2_x0
        frame[cy_y0 + int(ch1 * 0.23):cy_y0 + int(ch1 * 0.32), cx2_x0 + int(cw2 * 0.24):cx2_x0 + int(cw2 * 0.46)] = (248, 248, 248)

        det = pick_reward_event.detect_reward_layout(frame)
        c2 = pick_reward_event.classify_reward_card(frame, det[1][0], det[1][1], det[2][2][0], det[2][2][1], use_ocr=False)
        self.assertIsNone(c2["kind"])
        self.assertEqual(c2["category"], "troop")

        # Also verify Phase 6 final recovery sweep in smart_attack.run() casts remaining spells interrupted by a popup
        siege = {"box": (300, 800, 80, 150), "slot": 2, "center": (340, 850), "count": None,
                 "undeployed": False, "is_colored": False, "has_health_bar": False, "has_siege_release": False}
        eq = {"box": (700, 800, 80, 150), "slot": 6, "center": (740, 850), "count": 6}
        initial_bar = {"troops": [], "heroes": [], "siege": siege, "spells": [eq], "raw": [siege, eq]}
        empty_bar = {"troops": [], "heroes": [], "siege": siege, "spells": [], "raw": [siege, {"slot": 6, "count": None, "box": (700, 800, 80, 150)}]}
        # initial + retry_bar (2) + Phase 3b retry 0 break (1) + Phase 5 retry 0 break (1) + Phase 6 initial final (sees eq x6!) + Phase 6 post-recovery (empty!)
        seq = [initial_bar, initial_bar, empty_bar, empty_bar, initial_bar, empty_bar]
        detected = mock.Mock()
        with mock.patch.object(smart_attack.config, "get", return_value=(0, 0, 1000, 1000)), \
             mock.patch.object(smart_attack, "classify_bar", side_effect=itertools.chain(seq, itertools.repeat(empty_bar))), \
             mock.patch.object(smart_attack, "filter_safe_points", return_value=[(500, 500)]), \
             mock.patch.object(smart_attack, "core_points", return_value=[(500, 500)]), \
             mock.patch.object(smart_attack, "_tap"), \
             mock.patch.object(smart_attack, "_drop_spread_spots"), \
             mock.patch.object(smart_attack, "_cast_spells") as cast_spells, \
             mock.patch.object(smart_attack.pick_reward_event, "pick_reward_if_visible", return_value=False), \
             mock.patch.object(smart_attack.device, "on", return_value=False), \
             mock.patch.object(smart_attack.time, "sleep"):
            self.assertTrue(smart_attack.run(threading.Event(), None, on_problem=detected))
        self.assertEqual(cast_spells.call_count, 2)
        detected.assert_not_called()

    def test_npc_dialogue_dismissal_and_mid_cast_reward_guard(self):
        # 1) _find_npc_dialogue_button detects white speech bubble on lower-left without false positives on plain grass
        w, h = 960, 540
        npc_frame = np.full((h, w, 3), (45, 95, 45), dtype=np.uint8)
        npc_frame[int(h * 0.50):int(h * 0.63), int(w * 0.26):int(w * 0.48)] = (245, 245, 245)
        npc_frame[int(h * 0.54):int(h * 0.59), int(w * 0.30):int(w * 0.44)] = (25, 25, 25)
        rgb = cv2.cvtColor(npc_frame, cv2.COLOR_BGR2RGB)
        with mock.patch.object(flow.device, "grab", side_effect=lambda b, **_k: Image.fromarray(rgb[b[1]:b[3], b[0]:b[2]])):
            spot = flow._find_npc_dialogue_button((0, 0, w, h))
        self.assertIsNotNone(spot)

        plain_rgb = np.full((h, w, 3), (45, 95, 45), dtype=np.uint8)
        with mock.patch.object(flow.device, "grab", side_effect=lambda b, **_k: Image.fromarray(plain_rgb[b[1]:b[3], b[0]:b[2]])):
            self.assertIsNone(flow._find_npc_dialogue_button((0, 0, w, h)))

        # 2) _cast_spells checks pick_reward_if_visible mid-way when casting multi-batch spells
        from macroribai import smart_attack
        spell = {"center": (700, 650), "count": 6}
        with mock.patch.object(smart_attack.pick_reward_event, "is_enabled", return_value=True), \
             mock.patch.object(smart_attack.pick_reward_event, "pick_reward_if_visible", return_value=False) as mid_chk, \
             mock.patch.object(smart_attack.device, "on", return_value=False), \
             mock.patch.object(smart_attack, "_tap"), \
             mock.patch.object(smart_attack.time, "sleep"):
            smart_attack._cast_spells([spell], [(400, 300), (550, 400)], lambda: None)
        self.assertGreaterEqual(mid_chk.call_count, 1)

    def test_grand_warden_land_air_toggle_is_not_mistaken_for_siege_release(self):
        from macroribai import smart_attack

        # Build a synthetic Grand Warden card: purple portrait in top half + green/blue Land/Air toggle at bottom-right
        card = np.full((120, 90, 3), (65, 55, 50), dtype=np.uint8)
        card[16:66, 12:78] = (205, 55, 195)   # BGR violet Warden portrait
        card[80:110, 46:80] = (40, 215, 50)   # BGR green Land/Air toggle arrow
        is_colored, has_hp, has_siege, _ = smart_attack._card_visual_state(card)
        self.assertTrue(is_colored)
        self.assertFalse(has_hp)
        self.assertFalse(has_siege)

    def test_hero_card_equipment_false_digit_fallback_stays_uncounted(self):
        from macroribai import smart_attack

        # Textured colored Hero card (e.g. Dragon Duke) where base_counts falsely read "7" from artwork
        # without an 'x' prefix must refine to None (not 7) so undeployed=True stays intact.
        bar = np.zeros((160, 300, 3), dtype=np.uint8)
        rng = np.random.default_rng(42)
        bar[:, 60:180, 0] = rng.integers(15, 55, size=(160, 120), dtype=np.uint8)
        bar[:, 60:180, 1] = rng.integers(25, 75, size=(160, 120), dtype=np.uint8)
        bar[:, 60:180, 2] = rng.integers(160, 240, size=(160, 120), dtype=np.uint8)
        boxes = [(60, 800, 120, 160)]
        with mock.patch.object(smart_attack.leftovers, "card_boxes_from_image", return_value=boxes), \
             mock.patch.object(smart_attack.leftovers, "counted_cards_from_image", return_value=[]), \
             mock.patch.object(smart_attack.leftovers, "counts_for_boxes", return_value=[7]):
            res = smart_attack.classify_bar(crop=bar, screen_box=(0, 800, 300, 160))
        self.assertEqual(res["raw"][0]["count"], None)
        self.assertTrue(res["raw"][0]["undeployed"])

        # Top-left Pet/Equipment square icon (gx1 < 0.55*cw) must never pass _has_x_prefix on textured cards,
        # even when bright white + dark outline pixels sit to its left (exact Dragon Duke v1.2.22 bug).
        patch = np.full((68, 104, 3), (45, 70, 175), dtype=np.uint8)
        patch[49:68, 14:22] = (15, 15, 15)      # dark outline inside left Pet icon
        patch[49:68, 22:32] = (245, 245, 245)   # bright white highlight inside left Pet icon
        self.assertFalse(smart_attack._has_x_prefix(patch, 32, 51, 45, 68, 1, 1))
        # Same 'x' prefix signature on the right half of the card (real top-right xN label) passes.
        patch[12:30, 62:68] = (15, 15, 15)
        patch[12:30, 68:78] = (245, 245, 245)
        self.assertTrue(smart_attack._has_x_prefix(patch, 78, 14, 92, 30, 1, 1))

    def test_currency_pick_in_battle_also_checks_bar_and_deploys_leftover_troops_and_spells(self):
        from macroribai import smart_attack

        frame = self._make_reward_frame("in_battle", cards_spec=[
            {"icon_bgr": (35, 195, 225), "thumb": True, "sub": True},    # Clay
            {"icon_bgr": (210, 40, 195), "thumb": False, "sub": False},   # Elixir
            {"icon_bgr": (175, 175, 175), "thumb": False, "sub": True},   # Rock
        ])
        pil_reward = Image.fromarray(cv2.cvtColor(frame, cv2.COLOR_BGR2RGB))
        pil_plain = Image.new("RGB", (1280, 720), (45, 90, 45))
        grabs = [pil_reward, pil_reward, pil_plain]
        leftover_troop = {"slot": 0, "count": 4, "center": (120, 660), "box": (90, 620, 60, 80)}
        leftover_spell = {"slot": 6, "count": 2, "center": (760, 660), "box": (730, 620, 60, 80)}
        hero_card = {"slot": 3, "count": None, "center": (420, 660), "box": (390, 620, 60, 80)}
        bar_scans = [
            {"troops": [leftover_troop], "spells": [leftover_spell], "raw": [leftover_troop, hero_card, leftover_spell]},
            {"troops": [], "spells": [], "raw": [hero_card]},
        ]

        try:
            with mock.patch.object(pick_reward_event.device, "current_region", return_value=(0, 0, 1280, 720)), \
                 mock.patch.object(pick_reward_event.device, "grab", side_effect=lambda *_a, **_k: grabs.pop(0) if grabs else pil_plain), \
                 mock.patch.object(pick_reward_event, "_wait"), \
                 mock.patch.object(pick_reward_event.time, "sleep"), \
                 mock.patch.object(pick_reward_event.mouse, "click_xy"), \
                 mock.patch.object(smart_attack, "classify_bar", side_effect=itertools.chain(bar_scans, itertools.repeat({"troops": [], "spells": [], "raw": []}))), \
                 mock.patch.object(smart_attack, "perimeter_points", return_value=[(200, 200)]), \
                 mock.patch.object(smart_attack, "safe_fallback_points", return_value=[(200, 200)]), \
                 mock.patch.object(smart_attack, "filter_safe_points", side_effect=lambda pts: list(pts)), \
                 mock.patch.object(smart_attack, "core_points", return_value=[(640, 360)]), \
                 mock.patch.object(smart_attack, "deploy_card_units") as deploy_card, \
                 mock.patch.object(smart_attack, "_cast_spells") as cast_spells:
                self.assertTrue(pick_reward_event.pick_reward_if_visible(use_ocr=False))

            deploy_card.assert_called_once()
            self.assertEqual(deploy_card.call_args.args[0], leftover_troop)
            cast_spells.assert_called_once()
            self.assertEqual(cast_spells.call_args.args[0], [leftover_spell])

            # Victory (100%) screen must NOT scan the battle troop bar
            v_frame = self._make_reward_frame("victory", cards_spec=[
                {"icon_bgr": (35, 195, 225), "thumb": True, "sub": True},
                {"icon_bgr": (55, 100, 175), "thumb": False, "sub": True},
                {"icon_bgr": (200, 45, 190), "thumb": True, "sub": True, "gold_border": True},
            ])
            pil_v = Image.fromarray(cv2.cvtColor(v_frame, cv2.COLOR_BGR2RGB))
            v_grabs = [pil_v, pil_v, pil_plain]
            with mock.patch.object(pick_reward_event.device, "current_region", return_value=(0, 0, 1280, 720)), \
                 mock.patch.object(pick_reward_event.device, "grab", side_effect=lambda *_a, **_k: v_grabs.pop(0) if v_grabs else pil_plain), \
                 mock.patch.object(pick_reward_event, "_wait"), \
                 mock.patch.object(pick_reward_event.mouse, "click_xy"), \
                 mock.patch.object(smart_attack, "classify_bar") as v_scan:
                self.assertTrue(pick_reward_event.pick_reward_if_visible(use_ocr=False))
            v_scan.assert_not_called()
        finally:
            pick_reward_event._pending_bonus_deploy = False
            pick_reward_event._pending_bonus_is_spell = False
            pick_reward_event._pending_bonus_expect_added = False
            pick_reward_event._recheck_bonus_polls = 0
            pick_reward_event._recheck_bonus_is_spell = False

    def test_slow_bonus_troop_animation_polls_longer_and_rechecks_in_run_battle(self):
        from macroribai import smart_attack

        frame = self._make_reward_frame("in_battle", cards_spec=[
            {"icon_bgr": (175, 175, 175), "thumb": False, "sub": True},  # Rock (Full!)
            {"icon_bgr": (210, 40, 195), "thumb": False, "sub": False},  # Elixir
            {"icon_bgr": (200, 45, 190), "thumb": True, "sub": True},    # Troop card
        ])
        h, w = frame.shape[:2]
        rx0, rx1 = int(w * 0.221), int(w * 0.382)
        ry0, ry1 = int(h * 0.305), int(h * 0.737)
        cv2.rectangle(frame, (rx0, ry0), (rx0 + int((rx1 - rx0) * 0.35), ry0 + int((ry1 - ry0) * 0.14)), (25, 25, 220), -1)
        tx0, tx1 = int(w * 0.622), int(w * 0.784)
        cv2.rectangle(frame, (tx0 + int((tx1 - tx0) * 0.25), ry0 + int((ry1 - ry0) * 0.24)),
                      (tx0 + int((tx1 - tx0) * 0.44), ry0 + int((ry1 - ry0) * 0.31)), (245, 245, 245), -1)
        pil_reward = Image.fromarray(cv2.cvtColor(frame, cv2.COLOR_BGR2RGB))
        pil_plain = Image.new("RGB", (1280, 720), (45, 90, 45))

        bonus_card = {"slot": 0, "count": 6, "center": (120, 660), "box": (90, 620, 60, 80)}
        try:
            # 1) Appears on the 5th poll (past the old 3-poll cutoff) -> deployed immediately
            grabs = [pil_reward, pil_reward, pil_plain]
            scans = [
                {"troops": [], "spells": [], "raw": []},
                {"troops": [], "spells": [], "raw": []},
                {"troops": [], "spells": [], "raw": []},
                {"troops": [], "spells": [], "raw": []},
                {"troops": [bonus_card], "spells": [], "raw": [bonus_card]},
                {"troops": [], "spells": [], "raw": []},
            ]
            with mock.patch.object(pick_reward_event.device, "current_region", return_value=(0, 0, 1280, 720)), \
                 mock.patch.object(pick_reward_event.device, "grab", side_effect=lambda *_a, **_k: grabs.pop(0) if grabs else pil_plain), \
                 mock.patch.object(pick_reward_event, "_wait"), \
                 mock.patch.object(pick_reward_event.time, "sleep"), \
                 mock.patch.object(pick_reward_event.mouse, "click_xy"), \
                 mock.patch.object(smart_attack, "classify_bar", side_effect=itertools.chain(scans, itertools.repeat({"troops": [], "spells": [], "raw": []}))), \
                 mock.patch.object(smart_attack, "perimeter_points", return_value=[(200, 200)]), \
                 mock.patch.object(smart_attack, "safe_fallback_points", return_value=[(200, 200)]), \
                 mock.patch.object(smart_attack, "filter_safe_points", side_effect=lambda pts: list(pts)), \
                 mock.patch.object(smart_attack, "deploy_card_units") as deploy_card:
                self.assertTrue(pick_reward_event.pick_reward_if_visible(use_ocr=False))
            deploy_card.assert_called_once()
            self.assertFalse(pick_reward_event.has_pending_bonus_recheck())

            # 2) If even 7 scans miss it, recheck flag triggers on the next run_battle tick
            pick_reward_event._recheck_bonus_polls = 0
            grabs2 = [pil_reward, pil_reward, pil_plain]
            with mock.patch.object(pick_reward_event.device, "current_region", return_value=(0, 0, 1280, 720)), \
                 mock.patch.object(pick_reward_event.device, "grab", side_effect=lambda *_a, **_k: grabs2.pop(0) if grabs2 else pil_plain), \
                 mock.patch.object(pick_reward_event, "_wait"), \
                 mock.patch.object(pick_reward_event.time, "sleep"), \
                 mock.patch.object(pick_reward_event.mouse, "click_xy"), \
                 mock.patch.object(smart_attack, "classify_bar", return_value={"troops": [], "spells": [], "raw": []}):
                self.assertTrue(pick_reward_event.pick_reward_if_visible(use_ocr=False))
            self.assertTrue(pick_reward_event.has_pending_bonus_recheck())
            with mock.patch.object(smart_attack, "classify_bar", side_effect=itertools.chain([
                    {"troops": [bonus_card], "spells": [], "raw": [bonus_card]},
                    {"troops": [], "spells": [], "raw": []},
                ], itertools.repeat({"troops": [], "spells": [], "raw": []}))), \
                 mock.patch.object(smart_attack, "perimeter_points", return_value=[(200, 200)]), \
                 mock.patch.object(smart_attack, "safe_fallback_points", return_value=[(200, 200)]), \
                 mock.patch.object(smart_attack, "filter_safe_points", side_effect=lambda pts: list(pts)), \
                 mock.patch.object(smart_attack, "deploy_card_units") as deploy_recheck, \
                 mock.patch.object(pick_reward_event.time, "sleep"):
                self.assertEqual(pick_reward_event.recheck_pending_bonus_units(), 6)
            deploy_recheck.assert_called_once()
            self.assertFalse(pick_reward_event.has_pending_bonus_recheck())
        finally:
            pick_reward_event._pending_bonus_deploy = False
            pick_reward_event._pending_bonus_is_spell = False
            pick_reward_event._pending_bonus_expect_added = False
            pick_reward_event._recheck_bonus_polls = 0
            pick_reward_event._recheck_bonus_is_spell = False

    def test_emerging_reward_ribbon_waits_for_cards_before_returning_false(self):
        # Frame with ONLY the red in-battle "Pick a Reward!" ribbon (cards still animating in),
        # followed on the next fresh grab by the full 3-card frame.
        full_frame = self._make_reward_frame("in_battle", cards_spec=[
            {"icon_bgr": (35, 195, 225), "thumb": True, "sub": True},   # Clay
            {"icon_bgr": (210, 40, 195), "thumb": False, "sub": False},  # Elixir
            {"icon_bgr": (175, 175, 175), "thumb": False, "sub": True},  # Rock
        ])
        h, w = full_frame.shape[:2]
        ribbon_only = np.full_like(full_frame, (45, 90, 45))
        ribbon_only[int(h * 0.138):int(h * 0.205), int(w * 0.34):int(w * 0.66)] = full_frame[
            int(h * 0.138):int(h * 0.205), int(w * 0.34):int(w * 0.66)
        ]
        pil_ribbon = Image.fromarray(cv2.cvtColor(ribbon_only, cv2.COLOR_BGR2RGB))
        pil_full = Image.fromarray(cv2.cvtColor(full_frame, cv2.COLOR_BGR2RGB))
        pil_plain = Image.new("RGB", (w, h), (45, 90, 45))
        grabs = [pil_ribbon, pil_full, pil_full, pil_plain]

        with mock.patch.object(pick_reward_event.device, "current_region", return_value=(0, 0, w, h)), \
             mock.patch.object(pick_reward_event.device, "grab", side_effect=lambda *_a, **_k: grabs.pop(0) if grabs else pil_plain), \
             mock.patch.object(pick_reward_event, "_wait"), \
             mock.patch.object(pick_reward_event.mouse, "click_xy") as click_xy:
            self.assertTrue(pick_reward_event.pick_reward_if_visible(use_ocr=False, deploy_bonus=False, fresh=True))
        click_xy.assert_called_once()
        cx, _cy = click_xy.call_args.args
        self.assertTrue(int(w * 0.221) <= cx <= int(w * 0.382))
        pick_reward_event._pending_bonus_deploy = False
        pick_reward_event._pending_bonus_is_spell = False
        pick_reward_event._pending_bonus_expect_added = False

    def test_small_720p_spell_x2_count_in_tall_card_top_is_read(self):
        import glob
        import os
        from macroribai import digits, smart_attack
        from macroribai.detect import imread_unicode

        # 78px-tall 1280x720 spell card_top with a 15px-tall "x2" at top-right (15/78 = 0.19 < old 0.25 min_h)
        # plus bright left-side artwork at a different y-row that previously shifted loot._digit_mask median.
        tpl2 = imread_unicode(sorted(glob.glob(os.path.join(digits.TEMPLATE_DIR, "2*.png")))[0], cv2.IMREAD_GRAYSCALE)
        g2 = cv2.resize(tpl2, (11, 15), interpolation=cv2.INTER_AREA)
        patch = np.full((78, 102, 3), (185, 85, 115), dtype=np.uint8)
        patch[46:66, 8:26] = (250, 250, 250)   # left-side bright blob below baseline
        patch[19:39, 64:96] = (15, 15, 15)     # dark outline box behind x2
        patch[24:36, 68:76] = (245, 245, 245)  # white 'x' prefix pixels to left of digit
        mask2 = g2 > 127
        patch[22:37, 80:91][mask2] = (255, 255, 255)
        self.assertEqual(smart_attack._scan_card_x_count(patch), 2)

    def test_ice_event_troop_visual_state_and_wide_digit_8_read(self):
        from macroribai import digits, smart_attack
        from macroribai.detect import imread_unicode
        import glob, os

        # Pale icy-blue bright Event Troop card (S~55, V~153 like Ice Minion) must count as is_colored=True,
        # while dark depleted greyscale card (S~10, V~75) must remain False.
        ice_card = np.full((120, 90, 3), (155, 130, 100), dtype=np.uint8)
        self.assertTrue(smart_attack._card_visual_state(ice_card)[0])
        grey_card = np.full((120, 90, 3), (75, 72, 70), dtype=np.uint8)
        self.assertFalse(smart_attack._card_visual_state(grey_card)[0])

        # Rounded wide '8' (width ~ 0.95*h) next to '1' in white banner must read 18, not 1.
        cb = np.full((125, 100, 3), (225, 225, 225), dtype=np.uint8)
        norm_shape = (172, 132, 3)
        cb_hi = np.full(norm_shape, (230, 230, 230), dtype=np.uint8)
        tpl1 = imread_unicode(sorted(glob.glob(os.path.join(digits.TEMPLATE_DIR, "1*.png")))[0], cv2.IMREAD_GRAYSCALE)
        tpl8 = imread_unicode(sorted(glob.glob(os.path.join(digits.TEMPLATE_DIR, "8*.png")))[0], cv2.IMREAD_GRAYSCALE)
        cb_hi[9:33, 62:122] = (40, 40, 40)
        cb_hi[14:28, 66:76] = (245, 245, 245)  # 'x' prefix
        cb_hi[11:31, 84:91][cv2.resize(tpl1, (7, 20)) > 127] = (255, 255, 255)
        cb_hi[11:31, 95:114][cv2.resize(tpl8, (19, 20)) > 127] = (255, 255, 255)  # w=19, h=20 (w/h=0.95)
        cb = cv2.resize(cb_hi, (100, 125), interpolation=cv2.INTER_AREA)
        self.assertEqual(smart_attack._scan_white_banner_x_count(cb), 18)

    def test_reward_aware_fallback_deploys_picked_troop_and_casts_picked_spell(self):
        from macroribai import smart_attack

        frame = self._make_reward_frame("in_battle", cards_spec=[
            {"icon_bgr": (175, 175, 175), "thumb": False, "sub": True},  # Rock (Full!)
            {"icon_bgr": (210, 40, 195), "thumb": False, "sub": False},  # Elixir
            {"icon_bgr": (200, 45, 190), "thumb": True, "sub": True},    # Troop/Spell card
        ])
        h, w = frame.shape[:2]
        rx0, rx1 = int(w * 0.221), int(w * 0.382)
        ry0, ry1 = int(h * 0.305), int(h * 0.737)
        cv2.rectangle(frame, (rx0, ry0), (rx0 + int((rx1 - rx0) * 0.35), ry0 + int((ry1 - ry0) * 0.14)), (25, 25, 220), -1)
        tx0, tx1 = int(w * 0.622), int(w * 0.784)
        cv2.rectangle(frame, (tx0 + int((tx1 - tx0) * 0.25), ry0 + int((ry1 - ry0) * 0.24)),
                      (tx0 + int((tx1 - tx0) * 0.44), ry0 + int((ry1 - ry0) * 0.31)), (245, 245, 245), -1)
        pil_reward = Image.fromarray(cv2.cvtColor(frame, cv2.COLOR_BGR2RGB))
        pil_plain = Image.new("RGB", (w, h), (45, 90, 45))

        slot0 = {"slot": 0, "count": None, "undeployed": True, "is_colored": True,
                 "center": (120, 660), "box": (90, 620, 60, 80)}
        slot3 = {"slot": 3, "count": None, "undeployed": True, "is_colored": True,
                 "center": (760, 660), "box": (730, 620, 60, 80)}
        hero1 = {"slot": 1, "count": None, "undeployed": False, "is_colored": False,
                 "center": (320, 660), "box": (290, 620, 60, 80)}
        try:
            # 1) Troop reward + narrow <5-card bar with uncounted Slot 0 -> still deploys Slot 0 on perimeter
            grabs1 = [pil_reward, pil_reward, pil_plain]
            with mock.patch.object(pick_reward_event.device, "current_region", return_value=(0, 0, w, h)), \
                 mock.patch.object(pick_reward_event.device, "grab", side_effect=lambda *_a, **_k: grabs1.pop(0) if grabs1 else pil_plain), \
                 mock.patch.object(pick_reward_event, "_wait"), \
                 mock.patch.object(pick_reward_event.time, "sleep"), \
                 mock.patch.object(pick_reward_event.mouse, "click_xy"), \
                 mock.patch.object(smart_attack, "classify_bar", return_value={"troops": [], "spells": [], "heroes": [hero1], "siege": None, "raw": [slot0, hero1]}), \
                 mock.patch.object(smart_attack, "perimeter_points", return_value=[(200, 200)]), \
                 mock.patch.object(smart_attack, "safe_fallback_points", return_value=[(200, 200)]), \
                 mock.patch.object(smart_attack, "filter_safe_points", side_effect=lambda pts: list(pts)), \
                 mock.patch.object(smart_attack, "deploy_card_units") as deploy_unit:
                self.assertTrue(pick_reward_event.pick_reward_if_visible(use_ocr=False))
            deploy_unit.assert_called_once()
            self.assertEqual(deploy_unit.call_args.args[0]["slot"], 0)

            # 2) Spell reward + uncounted post-Hero right slot -> casts into core_pts instead of outer perimeter
            with mock.patch.object(smart_attack, "classify_bar", return_value={"troops": [], "spells": [], "heroes": [hero1], "siege": None, "raw": [hero1, slot3]}), \
                 mock.patch.object(smart_attack, "core_points", return_value=[(640, 360)]), \
                 mock.patch.object(smart_attack, "perimeter_points", return_value=[(200, 200)]), \
                 mock.patch.object(smart_attack, "filter_safe_points", side_effect=lambda pts: list(pts)), \
                 mock.patch.object(smart_attack, "_cast_spells") as cast_spell:
                deployed = pick_reward_event._deploy_bonus_units_after_pick(
                    is_spell=True, expect_added=True, initial_wait=0.0, reward_kind="spell"
                )
            cast_spell.assert_called_once()
            self.assertEqual(cast_spell.call_args.args[0][0]["slot"], 3)
            self.assertGreater(deployed, 0)
        finally:
            pick_reward_event._pending_bonus_deploy = False
            pick_reward_event._pending_bonus_is_spell = False
            pick_reward_event._pending_bonus_expect_added = False
            pick_reward_event._pending_bonus_reward_kind = None
            pick_reward_event._recheck_bonus_polls = 0
            pick_reward_event._recheck_bonus_is_spell = False
            pick_reward_event._recheck_bonus_reward_kind = None

    def test_hero_pass_during_troop_pick_keeps_bonus_recheck_alive_until_x18_lands(self):
        from macroribai import smart_attack

        spent_slot0 = {"slot": 0, "count": None, "undeployed": False, "is_colored": False,
                       "has_health_bar": False, "center": (120, 660), "box": (90, 620, 60, 80)}
        spent_slot1 = {"slot": 1, "count": None, "undeployed": False, "is_colored": False,
                       "has_health_bar": False, "center": (230, 660), "box": (200, 620, 60, 80)}
        hero_siege = {"slot": 2, "count": None, "undeployed": True, "is_colored": True,
                      "has_health_bar": False, "center": (340, 660), "box": (310, 620, 60, 80)}
        ready_hero = {"slot": 3, "count": None, "undeployed": False, "is_colored": True,
                      "has_health_bar": True, "center": (440, 660), "box": (410, 620, 60, 80), "card_img": object()}
        x18_ice = {"slot": 0, "count": 18, "undeployed": True, "is_colored": True,
                   "has_health_bar": False, "center": (120, 660), "box": (90, 620, 60, 80)}
        empty_bar = {"troops": [], "spells": [], "heroes": [], "siege": None, "raw": [spent_slot0, spent_slot1]}
        try:
            # 1) Troop reward picked, initial polls only see an undeployed Hero/Siege card -> recheck MUST remain active
            with mock.patch.object(smart_attack, "classify_bar", side_effect=itertools.chain(
                    [empty_bar] * 7,
                    [{"troops": [], "spells": [], "heroes": [hero_siege], "siege": None, "raw": [spent_slot0, spent_slot1, hero_siege]}],
                 )), \
                 mock.patch.object(smart_attack, "perimeter_points", return_value=[(200, 200)]), \
                 mock.patch.object(smart_attack, "filter_safe_points", side_effect=lambda pts: list(pts)), \
                 mock.patch.object(smart_attack, "_deploy_uncounted_card") as deploy_hero, \
                 mock.patch.object(pick_reward_event, "_wait"), \
                 mock.patch.object(pick_reward_event.time, "sleep"):
                deployed = pick_reward_event._deploy_bonus_units_after_pick(
                    is_spell=False, expect_added=True, initial_wait=0.0, reward_kind="troop"
                )
            self.assertEqual(deployed, 1)
            deploy_hero.assert_called_once()
            self.assertTrue(pick_reward_event.has_pending_bonus_recheck())

            # 2) First recheck poll only taps a ready Hero ability -> still keeps rechecking for the missing bonus troop
            with mock.patch.object(smart_attack, "classify_bar", return_value={
                    "troops": [], "spells": [], "heroes": [ready_hero], "siege": None, "raw": [ready_hero]
                 }), \
                 mock.patch.object(smart_attack, "_border_purple_glow", return_value=0.30), \
                 mock.patch.object(smart_attack, "_tap") as tap_ability, \
                 mock.patch.object(pick_reward_event.time, "sleep"):
                self.assertEqual(pick_reward_event.recheck_pending_bonus_units(), 1)
            tap_ability.assert_called_once()
            self.assertTrue(pick_reward_event.has_pending_bonus_recheck())

            # 3) Second recheck poll sees the delayed x18 bonus troop card -> deploys all 18 and clears recheck
            with mock.patch.object(smart_attack, "classify_bar", side_effect=itertools.chain([
                    {"troops": [x18_ice], "spells": [], "heroes": [], "siege": None, "raw": [x18_ice]},
                    empty_bar,
                 ], itertools.repeat(empty_bar))), \
                 mock.patch.object(smart_attack, "perimeter_points", return_value=[(200, 200)]), \
                 mock.patch.object(smart_attack, "safe_fallback_points", return_value=[(200, 200)]), \
                 mock.patch.object(smart_attack, "filter_safe_points", side_effect=lambda pts: list(pts)), \
                 mock.patch.object(smart_attack, "deploy_card_units") as deploy_x18, \
                 mock.patch.object(pick_reward_event, "_wait"), \
                 mock.patch.object(pick_reward_event.time, "sleep"):
                self.assertEqual(pick_reward_event.recheck_pending_bonus_units(), 18)
            deploy_x18.assert_called_once()
            self.assertEqual(deploy_x18.call_args.args[0]["count"], 18)
            self.assertFalse(pick_reward_event.has_pending_bonus_recheck())
        finally:
            pick_reward_event._pending_bonus_deploy = False
            pick_reward_event._pending_bonus_is_spell = False
            pick_reward_event._pending_bonus_expect_added = False
            pick_reward_event._pending_bonus_reward_kind = None
            pick_reward_event._recheck_bonus_polls = 0
            pick_reward_event._recheck_bonus_is_spell = False
            pick_reward_event._recheck_bonus_reward_kind = None

    def test_bk_legendary_equipment_3_charge_ability_recheck_and_early_stop(self):
        from macroribai import smart_attack

        glow_img = object()
        dim_img = object()
        bk_ready = {"slot": 2, "count": None, "undeployed": False, "is_colored": True,
                    "has_health_bar": True, "center": (345, 611), "box": (300, 580, 90, 120), "card_img": glow_img}
        bk_spent = {"slot": 2, "count": None, "undeployed": False, "is_colored": False,
                    "has_health_bar": False, "center": (345, 611), "box": (300, 580, 90, 120), "card_img": dim_img}
        try:
            # 1) Equipped: initial Phase 4 tap schedules 10s check -> +10s active (2/3) -> +10s active (3/3) -> stops
            smart_attack.schedule_bk_ability((345, 611), wait_seconds=10.0)
            t0 = smart_attack._bk_ability_state["next_check_at"] - 10.0
            self.assertFalse(smart_attack.bk_ability_check_due(now=t0 + 9.0))
            self.assertTrue(smart_attack.bk_ability_check_due(now=t0 + 10.0))

            with mock.patch.object(smart_attack, "classify_bar", return_value={"raw": [bk_ready]}), \
                 mock.patch.object(smart_attack, "_border_purple_glow", side_effect=lambda im: 0.16 if im is glow_img else 0.0), \
                 mock.patch.object(smart_attack, "_tap") as tap_fn:
                self.assertTrue(smart_attack.check_and_activate_bk_ability(now=t0 + 10.0))
                tap_fn.assert_called_once_with((345, 611), hold=0.05)
                self.assertFalse(smart_attack.bk_ability_check_due(now=t0 + 19.0))
                self.assertTrue(smart_attack.bk_ability_check_due(now=t0 + 20.0))
                self.assertTrue(smart_attack.check_and_activate_bk_ability(now=t0 + 20.0))
                self.assertEqual(tap_fn.call_count, 2)
            self.assertIsNone(smart_attack._bk_ability_state)
            self.assertFalse(smart_attack.bk_ability_check_due(now=t0 + 30.0))

            # 2) Not equipped / spent after first tap -> 10s check sees inactive card and stops for rest of battle
            smart_attack.schedule_bk_ability((345, 611), wait_seconds=10.0)
            t1 = smart_attack._bk_ability_state["next_check_at"]
            with mock.patch.object(smart_attack, "classify_bar", return_value={"raw": [bk_spent]}), \
                 mock.patch.object(smart_attack, "_border_purple_glow", return_value=0.0), \
                 mock.patch.object(smart_attack, "_tap") as tap_off:
                self.assertFalse(smart_attack.check_and_activate_bk_ability(now=t1))
                tap_off.assert_not_called()
            self.assertIsNone(smart_attack._bk_ability_state)
            self.assertFalse(smart_attack.bk_ability_check_due(now=t1 + 10.0))
        finally:
            smart_attack.clear_bk_ability()

    def test_adb_fallback_to_screen_mode_focuses_window_and_unknown_screen_refocuses(self):
        from macroribai import device, launcher

        old_serial = device._screen_serial
        old_on = device._on
        try:
            with mock.patch.object(device.config, "get", side_effect=lambda k, d=None: True if k == "adb_mode" else ("emulator-5554" if k == "device" else d)), \
                 mock.patch.object(device, "check", return_value=(False, "ADB offline")), \
                 mock.patch.object(device, "refresh_screen_region", return_value=[100, 50, 1280, 720]) as ref_reg, \
                 mock.patch.object(launcher, "focus_instance", return_value=True) as foc_win, \
                 mock.patch.object(device.log, "log"):
                self.assertFalse(device.begin())
            ref_reg.assert_called_once_with(persist=True)
            foc_win.assert_called_once_with("emulator-5554")

            stop = threading.Event()
            state = {"restarts": 0, "emu_restarts": 0, "unknown": 0}
            with mock.patch.object(flow.device, "on", return_value=False), \
                 mock.patch.object(flow.device, "active_serial", return_value="emulator-5554"), \
                 mock.patch.object(flow.device, "refresh_screen_region", return_value=[100, 50, 1280, 720]) as ref2, \
                 mock.patch.object(launcher, "focus_instance", return_value=True) as foc2, \
                 mock.patch.object(flow, "sleep"), \
                 mock.patch.object(flow.log, "log"):
                res1 = flow._unknown_screen(state, stop, None)
                res2 = flow._unknown_screen(state, stop, None)
            self.assertEqual(res1, "retry")
            self.assertEqual(res2, "stop")
            foc2.assert_called_once_with("emulator-5554")
            ref2.assert_called_once_with(persist=False)
        finally:
            device._screen_serial = old_serial
            device._on = old_on

    def test_classify_bar_caps_heroes_before_spells_and_run_battle_rejects_ocr_spike(self):
        from macroribai import smart_attack

        # 1) 1 troop + 1 siege + 4 heroes + 1 spell (x8) + 2 empty grass slots (colored, count=None):
        #    empty grass slots to the right must NEVER pull the spell into heroes or inflate hero count > 4.
        bar = np.zeros((160, 960, 3), dtype=np.uint8)
        boxes = [(i * 95 + 10, 800, 80, 160) for i in range(9)]
        # Make slots 0..5 + 7..8 colored (green grass in empty slots 7..8), slot 6 purple spell
        for i in (0, 2, 3, 4, 5, 6, 7, 8):
            bar[:, i * 95 + 10:i * 95 + 90] = (45, 175, 60) if i != 6 else (180, 60, 170)
        counts = [21, None, None, None, None, None, 8, None, None]
        with mock.patch.object(smart_attack.leftovers, "card_boxes_from_image", return_value=boxes), \
             mock.patch.object(smart_attack.leftovers, "counted_cards_from_image", return_value=[]), \
             mock.patch.object(smart_attack.leftovers, "counts_for_boxes", return_value=counts):
            res = smart_attack.classify_bar(crop=bar, screen_box=(0, 800, 960, 160))
        self.assertEqual([c["slot"] for c in res["heroes"]], [2, 3, 4, 5])
        self.assertEqual([(c["slot"], c["count"]) for c in res["spells"]], [(6, 8)])

        # 2) Destruction OCR spike (6% -> 93% -> confirmed 13%) must NOT end battle at target_pct=50;
        #    only genuine >= 50% ends it.
        readings = iter([6, 93, 13, 52])
        with mock.patch.object(flow.config, "get", return_value=False), \
             mock.patch.object(flow.detect, "find_snip", return_value=(False, 0.0)), \
             mock.patch.object(flow.treasure, "claim_visible", return_value=False), \
             mock.patch.object(flow.pick_reward_event, "pick_reward_if_visible", return_value=False), \
             mock.patch.object(flow.pick_reward_event, "has_pending_bonus_recheck", return_value=False), \
             mock.patch.object(flow, "_wait_for_leftovers"), \
             mock.patch.object(flow, "_end_battle_and_go_home", return_value=True) as end_battle, \
             mock.patch.object(flow.history, "battle_end") as hist_end, \
             mock.patch.object(flow, "sleep"), \
             mock.patch.object(flow.log, "log"):
            self.assertTrue(flow.run_battle(threading.Event(), None, 50, lambda: next(readings)))
        end_battle.assert_called_once()
        hist_end.assert_called_once_with("surrendered", 52, 50)

    def test_os_popups_never_closes_ldplayer_exit_prompt_dialog(self):
        from macroribai import os_popups

        path = r"C:\LDPlayer\LDPlayer9\dnplayer.exe"
        # 1) LDPlayer exit confirmation dialog ("CloseMessageBoxPromo", even with blank Qt Win32 title/children) must NOT be treated as a promo popup
        with mock.patch.object(os_popups, "_class_name", return_value="CloseMessageBoxPromo"), \
             mock.patch.object(os_popups, "_window_text", return_value=""), \
             mock.patch.object(os_popups, "_child_controls", return_value=[]):
            self.assertFalse(os_popups._is_ldplayer_popup(101, path))

        # 2) Even if window title is blank, child text containing "Do you want to exit LDPlayer?" / "No more prompt" is protected
        with mock.patch.object(os_popups, "_class_name", return_value="LDPlayerMsgFrame"), \
             mock.patch.object(os_popups, "_window_text", return_value=""), \
             mock.patch.object(os_popups, "_child_controls", return_value=[(202, "Static", "Do you want to exit LDPlayer?")]):
            self.assertFalse(os_popups._is_ldplayer_popup(102, path))

        # 3) Actual promo/top-up popups still get detected and closed
        with mock.patch.object(os_popups, "_class_name", return_value="NewTopUpDialog"), \
             mock.patch.object(os_popups, "_window_text", return_value="Top-up via LDPlayer"), \
             mock.patch.object(os_popups, "_child_controls", return_value=[]):
            self.assertTrue(os_popups._is_ldplayer_popup(103, path))

    def test_monitor_place_defines_work_area_and_pre_end_recovery_clears_spells(self):
        import glob
        import os
        from macroribai import digits, smart_attack
        from macroribai.detect import imread_unicode
        from macroribai.ui import monitor

        # 1) SystemMonitor._place() must not raise NameError("name 'work' is not defined")
        win = monitor.SystemMonitor.__new__(monitor.SystemMonitor)
        win._x, win._y = 100, 100
        win.canvas = {"width": "220", "height": "60"}
        win._topmost = None
        win.winfo_screenwidth = lambda: 1920
        win.winfo_screenheight = lambda: 1080
        win.geometry = mock.MagicMock()
        win.attributes = mock.MagicMock()
        with mock.patch.object(monitor.config, "get", return_value=False):
            win._place()
        win.geometry.assert_called_once()

        # 2) Right-border <=4px white sliver next to 'x2' must be stripped so Ice Golem x2 reads 2, not 21
        tpl2 = imread_unicode(sorted(glob.glob(os.path.join(digits.TEMPLATE_DIR, "2*.png")))[0], cv2.IMREAD_GRAYSCALE)
        patch = np.full((88, 94, 3), (170, 130, 110), dtype=np.uint8)
        patch[49:70, 56:88] = (20, 20, 20)
        patch[54:67, 58:70] = (245, 245, 245)  # 'x'
        patch[52:68, 72:83][cv2.resize(tpl2, (11, 16)) > 127] = (255, 255, 255)
        patch[51:65, 84:88] = (245, 245, 245)  # 4px card right-border sliver
        self.assertEqual(smart_attack._scan_card_x_count(patch), 2)

        # 3) recover_remaining_units casts remaining spells before ending battle
        eq = {"box": (700, 800, 80, 150), "slot": 6, "center": (740, 850), "count": 2}
        bar_before = {"troops": [], "heroes": [], "siege": None, "spells": [eq], "raw": [eq]}
        bar_after = {"troops": [], "heroes": [], "siege": None, "spells": [], "raw": []}
        with mock.patch.object(smart_attack, "classify_bar", side_effect=[bar_before, bar_after]), \
             mock.patch.object(smart_attack, "core_points", return_value=[(640, 360)]), \
             mock.patch.object(smart_attack, "_cast_spells") as cast_fn, \
             mock.patch.object(smart_attack.pick_reward_event, "pick_reward_if_visible", return_value=False), \
             mock.patch.object(smart_attack.time, "sleep"):
            rem = smart_attack.recover_remaining_units()
        cast_fn.assert_called_once()
        self.assertEqual(rem, (0, 0))

    def test_storage_bar_left_filled_rejects_round_nonfull_gold_like_3m_of_29m(self):
        from macroribai.bot import flow

        # Left-tip boxes stay inside game region for all three storage bars
        reg = (0, 0, 960, 540)
        self.assertIsNotNone(loot.storage_bar_left_box((795, 20, 125, 24), "gold", reg))
        self.assertIsNotNone(loot.storage_bar_left_box((794, 54, 125, 28), "elixir", reg))
        self.assertIsNotNone(loot.storage_bar_left_box((818, 90, 101, 27), "dark", reg))

        # Empty translucent grey bar vs full Gold / Elixir / Dark fills (BGR)
        empty_grey = np.full((24, 30, 3), (120, 130, 125), dtype=np.uint8)
        full_gold = np.full((24, 30, 3), (30, 195, 240), dtype=np.uint8)
        full_elixir = np.full((24, 30, 3), (210, 45, 215), dtype=np.uint8)
        full_dark = np.full((24, 30, 3), (85, 18, 65), dtype=np.uint8)

        self.assertFalse(loot.storage_bar_left_filled(empty_grey, "gold"))
        self.assertTrue(loot.storage_bar_left_filled(full_gold, "gold"))
        self.assertFalse(loot.storage_bar_left_filled(empty_grey, "elixir"))
        self.assertTrue(loot.storage_bar_left_filled(full_elixir, "elixir"))
        self.assertFalse(loot.storage_bar_left_filled(empty_grey, "dark"))
        self.assertTrue(loot.storage_bar_left_filled(full_dark, "dark"))

        # Round 3,000,000 Gold with an empty Gold bar must NOT trigger "Gold full" auto-stop or full-storage standby
        stop_at = ({"gold": 0, "elixir": 0, "dark": 0}, "all", {"gold": True, "elixir": True, "dark": True})
        mine_3m = {
            "gold": 3_000_000, "elixir": 29_000_000, "dark": 470_000,
            "_bar_full": {"gold": False, "elixir": True, "dark": True},
        }
        flow._mine_seen.clear()
        flow._run_fresh[0] = True
        self.assertIsNone(flow._stop_reached(mine_3m, stop_at))
        self.assertFalse(flow._all_storages_full(mine_3m))

        # Truly full bars still stop immediately
        mine_full = {
            "gold": 29_000_000, "elixir": 29_000_000, "dark": 470_000,
            "_bar_full": {"gold": True, "elixir": True, "dark": True},
        }
        flow._mine_seen.clear()
        flow._run_fresh[0] = True
        self.assertEqual(flow._stop_reached(mine_full, stop_at), "Gold full, Elixir full, Dark full")
        self.assertTrue(flow._all_storages_full(mine_full))

    def test_refine_bar_counts_reads_popped_up_selected_card_and_preserves_slot1_troop(self):
        import glob
        import os
        from macroribai import digits, smart_attack
        from macroribai.detect import imread_unicode

        # 1) Selected/popped-up card: x2 label shifted 26px ABOVE the normal card top (inside top_offset=40 pad)
        tpl2 = imread_unicode(sorted(glob.glob(os.path.join(digits.TEMPLATE_DIR, "2*.png")))[0], cv2.IMREAD_GRAYSCALE)
        top_offset = 40
        full_crop = np.full((130, 120, 3), (60, 110, 55), dtype=np.uint8)
        # Textured colored card body at y=40..128, x=15..85
        rng = np.random.default_rng(7)
        full_crop[40:128, 15:85] = rng.integers(80, 220, size=(88, 70, 3), dtype=np.uint8)
        full_crop[40:128, 15:85, 0] = np.clip(full_crop[40:128, 15:85, 0].astype(np.int16) + 40, 0, 255).astype(np.uint8)
        # Place dark-outlined white 'x2' raised into y=10..30 (above normal card_top y0=19)
        full_crop[8:30, 50:84] = (18, 18, 18)
        full_crop[13:26, 52:64] = (245, 245, 245)  # 'x'
        full_crop[11:27, 67:78][cv2.resize(tpl2, (11, 16)) > 127] = (255, 255, 255)

        refined = smart_attack._refine_bar_counts(
            full_crop, (0, 446, 120, 90), [(15, 446, 70, 88)], [None], top_offset=top_offset
        )
        self.assertEqual(refined, [2])

        # 2) If Slot 0 misses its count while Slot 1 has x5 ahead of Siege + 4 Heroes (5 uncounted),
        #    Slot 1 must stay in troops rather than being wiped into heroes.
        boxes = [(60 + i * 74, 446, 68, 88) for i in range(8)]
        crop = np.full((88, 700, 3), (40, 140, 200), dtype=np.uint8)
        with mock.patch.object(smart_attack.leftovers, "card_boxes_from_image", return_value=boxes), \
             mock.patch.object(smart_attack.leftovers, "counted_cards_from_image", return_value=[]), \
             mock.patch.object(smart_attack.leftovers, "counts_for_boxes", return_value=[None, 5, None, None, None, None, None, 11]), \
             mock.patch.object(smart_attack, "_refine_bar_counts", return_value=[None, 5, None, None, None, None, None, 11]):
            res = smart_attack.classify_bar(crop=crop, screen_box=(0, 446, 700, 88))
        self.assertEqual([c["count"] for c in res["troops"]], [5])
        self.assertEqual([c["count"] for c in res["spells"]], [11])
        self.assertEqual(len(res["heroes"]), 4)


if __name__ == "__main__":
    unittest.main()
