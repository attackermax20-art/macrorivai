import contextlib
import threading
import unittest
from unittest import mock

import cv2
import numpy as np
from PIL import Image

from macroribai import loot, treasure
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


class LootMultiplierTests(unittest.TestCase):
    def test_detect_loot_multiplier_from_header_and_badges(self):
        img = np.zeros((40, 120, 3), dtype=np.uint8)
        with mock.patch.object(loot.vision, "read_text", return_value="Loot Available 2x:"):
            self.assertEqual(loot.detect_loot_multiplier(header_bgr=img), 2)

        with mock.patch.object(loot.vision, "read_text", return_value="Available Loot:"):
            fake_reader = mock.MagicMock()
            fake_reader.readtext.return_value = [
                (None, "2x", 0.72),
                (None, "2X", 0.65),
            ]
            with mock.patch.object(loot.vision, "reader", return_value=fake_reader):
                self.assertEqual(loot.detect_loot_multiplier(badge_bgr=img, header_bgr=img), 2)

        with mock.patch.object(loot.vision, "read_text", return_value="Available Loot:"):
            fake_reader = mock.MagicMock()
            fake_reader.readtext.return_value = [(None, "80X", 0.13)]
            with mock.patch.object(loot.vision, "reader", return_value=fake_reader):
                self.assertEqual(loot.detect_loot_multiplier(badge_bgr=img, header_bgr=img), 1)

    def test_run_search_scales_minimum_loot_when_boost_active(self):
        base1 = {"gold": 700_000, "elixir": 700_000, "dark": 2_000}
        base2 = {"gold": 1_100_000, "elixir": 1_050_000, "dark": 4_000}
        # Two identical reads per base for stability check
        reads = [base1, base1, base2, base2]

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
                read_loot_multiplier=lambda: 2,
            )

        self.assertEqual(result, base2)
        click_next.assert_called_once()

    def test_pick_raw_number_drops_top_header_and_trailing_badge(self):
        # Simulate EasyOCR boxes: low-conf header at top y=0..25, real loot y=50..105, trailing cupcake badge far right
        detections = [
            ([[10, 0], [180, 0], [180, 25], [10, 25]], "2", 0.15),
            ([[10, 50], [140, 50], [140, 105], [10, 105]], "1 588 022", 0.85),
            ([[210, 55], [250, 55], [250, 100], [210, 100]], "2", 0.70),
        ]
        self.assertEqual(loot._pick_raw_number(detections, height=108), 1588022)

    def test_has_top_header_distinguishes_yellow_header_from_white_digits(self):
        normal = np.zeros((100, 160, 3), dtype=np.uint8)
        normal[:16, 40:120] = (255, 255, 255)   # bright white Gold digits right at top
        self.assertFalse(loot.has_top_header(normal))

        shifted = np.zeros((100, 160, 3), dtype=np.uint8)
        shifted[:16, 40:140] = (40, 200, 245)   # yellow/amber 'Loot Available 2x:' header in BGR
        shifted[24:56, 40:130] = (255, 255, 255)
        self.assertTrue(loot.has_top_header(shifted))


if __name__ == "__main__":
    unittest.main()
