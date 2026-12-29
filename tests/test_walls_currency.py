import os
import unittest
from unittest import mock

import cv2
import numpy as np

from macroribai import digits, walls


def _solid_hsv(hue, saturation=240, value=240):
    hsv = np.full((30, 24, 3), (hue, saturation, value), dtype=np.uint8)
    return cv2.cvtColor(hsv, cv2.COLOR_HSV2BGR)


class WallCurrencyAndPriceTests(unittest.TestCase):
    def test_currency_icon_counts_separates_gold_and_elixir(self):
        self.assertEqual(walls._currency_icon_counts(_solid_hsv(25)), (30 * 24, 0))
        self.assertEqual(walls._currency_icon_counts(_solid_hsv(165)), (0, 30 * 24))

    def test_confirm_resource_parser_accepts_common_ocr_variants(self):
        self.assertEqual(walls._confirm_resource_from_text("Walls For 28000000 Gold?"), "gold")
        self.assertEqual(walls._confirm_resource_from_text("Walls For 600000 Elixir?"), "elixir")
        self.assertEqual(walls._confirm_resource_from_text("Walls For 600000 Elixlr?"), "elixir")
        self.assertIsNone(walls._confirm_resource_from_text("nothing readable"))

    def test_partial_wall_row_is_rejected_until_price_has_room(self):
        list_box = (100, 100, 477, 820)
        partial = {
            "box": (182, 876, 106, 26),
            "price_box": (417, 901, 122, 16),
        }
        complete = {
            "box": (182, 700, 106, 26),
            "price_box": (417, 730, 122, 16),
        }
        self.assertFalse(walls._wall_row_fully_visible(partial, list_box))
        self.assertTrue(walls._wall_row_fully_visible(complete, list_box))
        self.assertFalse(walls._wall_row_fully_visible({"box": complete["box"], "price_box": None}, list_box))

    def test_two_line_price_band_reads_16px_digits_and_rejects_zero_price(self):
        img = np.full((101, 517, 3), (45, 55, 70), dtype=np.uint8)
        g4 = cv2.imread(os.path.join(digits.TEMPLATE_DIR, "4_001.png"), cv2.IMREAD_GRAYSCALE)
        g0 = cv2.imread(os.path.join(digits.TEMPLATE_DIR, "0_001.png"), cv2.IMREAD_GRAYSCALE)
        self.assertIsNotNone(g4)
        self.assertIsNotNone(g0)

        x = 344
        y = 40
        for idx, glyph in enumerate([g4, g0, g0, g0, g0, g0, g0]):
            resized = cv2.resize(glyph, (15, 16), interpolation=cv2.INTER_AREA)
            mask = resized > 127
            patch = img[y:y + 16, x:x + 15]
            patch[mask] = (255, 255, 255)
            x += 17 + (6 if idx in (0, 3) else 0)

        # Place elixir icon to the right of the price digits (matching current UI)
        elixir_patch = _solid_hsv(165)
        img[36:56, 488:510] = elixir_patch[:20, :22]

        with mock.patch.object(walls.vision, "reader") as ocr_reader:
            price, currency, pbox = walls.read_price(img, (88, 8, 126, 30), with_box=True)

        self.assertEqual(price, 4000000)
        self.assertEqual(currency, "elixir")
        self.assertIsNotNone(pbox)
        ocr_reader.assert_not_called()

        fake_reader = mock.Mock()
        fake_reader.readtext.return_value = [
            ([(0, 0), (100, 0), (100, 20), (0, 20)], "000 @0-", 0.9),
        ]
        with mock.patch.object(walls.vision, "reader", return_value=fake_reader):
            self.assertEqual(walls._ocr_price(img[:, 284:]), (None, None))

        # Split thousands group ('2 400' + '000') on one line must join into 2400000, not 2400
        fake_split = mock.Mock()
        fake_split.readtext.return_value = [
            ([(20, 20), (140, 20), (140, 56), (20, 56)], "2 400", 0.92),
            ([(168, 20), (252, 20), (252, 56), (168, 56)], "000", 0.90),
        ]
        with mock.patch.object(walls.vision, "reader", return_value=fake_split):
            price_split, box_split = walls._ocr_price(img[:, 284:])
            self.assertEqual(price_split, 2400000)
            self.assertIsNotNone(box_split)

        self.assertIsNone(walls.cheapest([{"label": "Wall x1", "price": 0, "box": (0, 0, 10, 10)}]))
        with mock.patch.object(walls, "find_walls", return_value=[{"label": "Wall x1", "price": 0, "count": 1, "box": (0, 0, 10, 10)}]):
            self.assertEqual(walls.upgrade_cheapest(16_000_000, resource="elixir"), 0)

    def test_fast_confirm_price_ignores_nearby_currency_letter_at_1440p_scale(self):
        # Simulate 1440p confirm text ("2400000" followed 9 px later by an unrelated dark blob 'G')
        by_digit = {d: cv2.imread(os.path.join(digits.TEMPLATE_DIR, f"{d}_001.png"), cv2.IMREAD_GRAYSCALE)
                    for d in ("0", "2", "4")}
        canvas = np.full((60, 320, 3), 245, dtype=np.uint8)
        x = 60
        for ch in "2400000":
            glyph = cv2.resize(by_digit[ch], (20, 34), interpolation=cv2.INTER_AREA)
            canvas[12:46, x:x + 20][glyph > 127] = (30, 30, 30)
            x += 23  # 3 px intra-digit gap
        # Place a trailing 'G'-sized dark blob 9 px after the last digit
        canvas[12:46, x + 6:x + 26] = (30, 30, 30)
        self.assertEqual(walls._fast_confirm_price(canvas, min_score=0.60), 2400000)

    def test_upgrade_cheapest_always_rescans_instead_of_reusing_stale_elixir_cache(self):
        wall_row = {"label": "Wall x200", "count": 200, "price": 50_000, "currency": "elixir", "box": (100, 200, 120, 30)}
        with mock.patch.object(walls, "find_walls", return_value=[wall_row]) as find_mock, \
             mock.patch.object(walls, "click_wall", return_value=True) as click_mock, \
             mock.patch.object(walls, "_set_wall_selection_count", return_value=True), \
             mock.patch.object(walls, "_find_pay_button", return_value=(300, 400)), \
             mock.patch.object(walls, "_single_confirm_shows", return_value=False), \
             mock.patch.object(walls, "_wait_confirm_price", return_value=170 * 50_000), \
             mock.patch.object(walls, "read_confirm_resource", return_value="elixir"), \
             mock.patch.object(walls, "_press"), \
             mock.patch.object(walls.mouse, "click_xy"), \
             mock.patch.object(walls.time, "sleep"), \
             mock.patch.object(walls.stats, "walls_upgraded"), \
             mock.patch.object(walls.history, "wall_upgraded"):
            first = walls.upgrade_cheapest(20_000_000, resource="elixir")
            second = walls.upgrade_cheapest(11_500_000, resource="elixir")

        self.assertEqual(first, 170)
        self.assertEqual(second, 170)
        self.assertEqual(find_mock.call_count, 2)
        self.assertEqual(click_mock.call_count, 2)

    def test_read_name_rows_crops_left_column_only(self):
        img = np.zeros((200, 500, 3), dtype=np.uint8)
        fake_reader = mock.Mock()
        fake_reader.readtext.return_value = [
            ([(20, 40), (140, 40), (140, 68), (20, 68)], "Wall x203", 0.95),
        ]
        with mock.patch.object(walls.vision, "reader", return_value=fake_reader):
            rows = walls.read_name_rows(img)

        passed = fake_reader.readtext.call_args[0][0]
        self.assertEqual(passed.shape[1], int(500 * 0.56))
        self.assertEqual(rows[0][0], "Wall x203")

    def test_ensure_cost_min_uses_single_screen_capture_per_pass(self):
        screen = np.zeros((720, 1280, 3), dtype=np.uint8)
        region = (0, 0, 1280, 720)
        with mock.patch.object(walls.config, "get", side_effect=lambda k, d=None: {
            "game_region": region,
            "device": "emu-test",
        }.get(k, d)), \
             mock.patch.object(walls, "_press"), \
             mock.patch.object(walls, "_point_is_yellow", return_value=True), \
             mock.patch.object(walls, "grab_list", return_value=screen) as grab_mock, \
             mock.patch.object(walls, "_click_filter") as click_filter, \
             mock.patch.object(walls.log, "log"):
            # Only cost_min strip is bright yellow in the single captured frame.
            x0, y0, x1, y1 = walls._filter_box_rel("cost_min", region)
            screen[y0:y1, x0:x1] = (0, 220, 230)  # BGR yellow
            walls._cost_sort_checked = None
            walls._ensure_cost_min(None)

        click_filter.assert_not_called()
        self.assertEqual(grab_mock.call_count, 2)  # initial scan + post-verify

    def test_click_wall_without_rescan_skips_duplicate_list_ocr(self):
        wall_row = {"label": "Wall x203", "box": (100, 200, 120, 30)}
        with mock.patch.object(walls, "grab_list") as grab_mock, \
             mock.patch.object(walls, "walls_in") as walls_in_mock, \
             mock.patch.object(walls.mouse, "click_xy") as click_xy:
            self.assertTrue(walls.click_wall(wall_row, rescan=False))

        grab_mock.assert_not_called()
        walls_in_mock.assert_not_called()
        click_xy.assert_called_once_with(160.0, 215.0)

    def test_confirm_price_ocr_stops_at_first_exact_match_and_reuses_resource(self):
        fake_reader = mock.Mock()
        fake_reader.readtext.return_value = ["Walls For 19200000 Gold?"]
        snips_data = {walls.CONFIRM_SNIP: {"images": [{"rel": [0.40, 0.50, 0.12, 0.05]}]}}
        frame = np.full((60, 400, 3), 240, dtype=np.uint8)
        with mock.patch.object(walls.config, "get", return_value=(0, 0, 1280, 720)), \
             mock.patch.object(walls.snips, "load_all", return_value=snips_data), \
             mock.patch.object(walls.device, "grab", return_value=frame), \
             mock.patch.object(walls, "_fast_confirm_price", return_value=10200000), \
             mock.patch.object(walls.vision, "reader", return_value=fake_reader), \
             mock.patch.object(walls.os, "makedirs"), \
             mock.patch.object(walls.cv2, "imwrite"), \
             mock.patch.object(walls.log, "log"):
            total = walls.read_confirm_price(allow_ocr=True, expected=19_200_000)
            res = walls.read_confirm_resource()

        self.assertEqual(total, 19_200_000)
        self.assertEqual(res, "gold")
        self.assertEqual(fake_reader.readtext.call_count, 1)  # 1 pass read both price & resource
        # Cache is single-use; second standalone read runs its own single-scale OCR check
        with mock.patch.object(walls.config, "get", return_value=(0, 0, 1280, 720)), \
             mock.patch.object(walls.snips, "load_all", return_value=snips_data), \
             mock.patch.object(walls.device, "grab", return_value=frame), \
             mock.patch.object(walls.vision, "reader", return_value=fake_reader):
            res2 = walls.read_confirm_resource()
        self.assertEqual(res2, "gold")
        self.assertEqual(fake_reader.readtext.call_count, 2)

    def test_find_walls_refuses_blind_build_click_when_home_screen_disappeared(self):
        snips_data = {
            walls.LIST_SNIP: {"images": [{"rel": [0.50, 0.10, 0.25, 0.80]}]},
            walls.PANEL_OPEN_SNIP: {"images": [{"rel": [0.60, 0.02, 0.15, 0.05]}]},
            "Home_screen": {"images": [{"rel": [0.02, 0.02, 0.10, 0.10]}]},
        }
        pts = {"Build": {"rel": [0.93, 0.89]}, "sort": {"rel": [0.76, 0.03]}, "cost_min": {"rel": [0.56, 0.65]}}
        with mock.patch.object(walls.config, "get", side_effect=lambda k, d=None: {
            "game_region": (0, 0, 1920, 1080),
            "points": pts,
        }.get(k, d)), \
             mock.patch.object(walls.snips, "load_all", return_value=snips_data), \
             mock.patch.object(walls.detect, "find_snip", return_value=(False, 0.20)), \
             mock.patch.object(walls.verify, "click") as verify_click:
            with self.assertRaises(walls.WallError):
                walls.find_walls(None)

        verify_click.assert_not_called()

    def test_find_walls_stops_before_sort_if_panel_fails_to_open(self):
        snips_data = {
            walls.LIST_SNIP: {"images": [{"rel": [0.50, 0.10, 0.25, 0.80]}]},
            walls.PANEL_OPEN_SNIP: {"images": [{"rel": [0.60, 0.02, 0.15, 0.05]}]},
            "Home_screen": {"images": [{"rel": [0.02, 0.02, 0.10, 0.10]}]},
        }
        pts = {"Build": {"rel": [0.93, 0.89]}, "sort": {"rel": [0.76, 0.03]}, "cost_min": {"rel": [0.56, 0.65]}}

        def find_snip(name):
            return (True, 0.96) if name == "Home_screen" else (False, 0.20)

        with mock.patch.object(walls.config, "get", side_effect=lambda k, d=None: {
            "game_region": (0, 0, 1920, 1080),
            "points": pts,
        }.get(k, d)), \
             mock.patch.object(walls.snips, "load_all", return_value=snips_data), \
             mock.patch.object(walls.detect, "find_snip", side_effect=find_snip), \
             mock.patch.object(walls.verify, "click", return_value=True) as verify_click, \
             mock.patch.object(walls, "_ensure_cost_min") as ensure_sort, \
             mock.patch.object(walls.time, "sleep"), \
             mock.patch.object(walls.log, "log"):
            with self.assertRaises(walls.WallError):
                walls.find_walls(None)

        verify_click.assert_called_once()
        ensure_sort.assert_not_called()

    def test_set_wall_selection_count_closes_single_wall_confirm_when_more_opens_modal(self):
        actions = []
        with mock.patch.object(walls, "_locate_count", side_effect=lambda action, **_k: (actions.append(action), (900, 750))[1]), \
             mock.patch.object(walls, "_press_count"), \
             mock.patch.object(walls.snips, "load_all", return_value={walls.SINGLE_SNIP: {"images": [{"rel": [0.55, 0.72, 0.1, 0.08]}]}}), \
             mock.patch.object(walls.detect, "find_snip_match", return_value=(True, 0.95, "c.png", (1050, 770, 120, 60))), \
             mock.patch.object(walls, "_cancel_upgrade_confirm", return_value=True) as cancel_confirm, \
             mock.patch.object(walls.time, "sleep"), \
             mock.patch.object(walls.log, "log"):
            ok = walls._set_wall_selection_count(12, 1_000_000, "gold", None, available=55)

        self.assertFalse(ok)
        self.assertEqual(actions, ["more"])
        cancel_confirm.assert_called_once()

    def test_locate_count_more_prefers_visual_match_over_add1_spot(self):
        pts = {
            "wall_upgrade_plus_1": {"rel": [0.4719, 0.6972]},
            "wall_upgrade_plus_10": {"rel": [0.3635, 0.6972]},
        }
        with mock.patch.object(walls.config, "get", side_effect=lambda k, d=None: {
            "game_region": (0, 0, 1920, 1080),
            "points": pts,
        }.get(k, d)), \
             mock.patch.object(walls.verify, "snip_of", return_value="upgrade_wall_count"), \
             mock.patch.object(walls, "_locate_wall_controls", return_value=[(0.71, (700, 795))]) as loc_mock:
            spot = walls._locate_count("more")

        self.assertEqual(spot, (700, 795))
        loc_mock.assert_called_once()

    def test_compact_wall_layout_applies_below_ten_walls_not_at_exact_ten(self):
        compacts = []
        with mock.patch.object(walls, "_locate_count", side_effect=lambda action, compact=False, **_k: (compacts.append((action, compact)), (700, 750))[1]), \
             mock.patch.object(walls, "_press_count"), \
             mock.patch.object(walls, "_single_confirm_visible", return_value=None), \
             mock.patch.object(walls, "_has_plus10_control", return_value=False), \
             mock.patch.object(walls, "_wait_selected_wall_count", return_value=(3, False)), \
             mock.patch.object(walls.time, "sleep"), \
             mock.patch.object(walls.log, "log"):
            self.assertTrue(walls._set_wall_selection_count(3, 4_800_000, "elixir", None, available=10))
            self.assertTrue(walls._set_wall_selection_count(3, 4_800_000, "elixir", None, available=9))

        self.assertIn(("add1", False), compacts)
        self.assertIn(("add1", True), compacts)

    def test_set_wall_selection_count_overrides_compact_when_two_row_6_button_layout_detected(self):
        compacts = []
        region = (0, 0, 1920, 1080)
        pts = {
            "upgrade_wall_count": {"rel": [0.474, 0.747], "snip": "upgrade_wall_count"},
            "wall_upgrade_plus_1": {"rel": [0.47235, 0.69709]},
            "wall_upgrade_plus_10": {"rel": [0.36287, 0.6991]},
        }
        wrapped_gold = (round(1920 * 0.257), round(1080 * 0.880))

        with mock.patch.object(walls.config, "get", side_effect=lambda k, d=None: {
            "game_region": region,
            "points": pts,
        }.get(k, d)), \
             mock.patch.object(walls.snips, "load_all", return_value={"upgrade_wall_count": {"images": []}}), \
             mock.patch.object(walls, "_locate_wall_controls", return_value=[]), \
             mock.patch.object(walls, "_find_pay_button", return_value=wrapped_gold):
            # When Gold Upgrade sits on the wrapped 2nd row (rel_x=0.257, rel_y=0.88),
            # compact=True must not click left of Gold (grass); it must fall back to the 6-button add1 spot.
            spot = walls._locate_count("add1", compact=True)
            self.assertEqual(spot, walls.points.to_screen(pts["wall_upgrade_plus_1"]["rel"], region))

            # Misreading Wall x77 as Wall x7 (available=7) must be overridden via _has_plus10_control().
            with mock.patch.object(walls, "_locate_count", side_effect=lambda action, compact=False, **_k: (compacts.append((action, compact)), (907, 753))[1]), \
                 mock.patch.object(walls, "_press_count"), \
                 mock.patch.object(walls, "_single_confirm_visible", return_value=None), \
                 mock.patch.object(walls, "_wait_selected_wall_count", return_value=(3, False)), \
                 mock.patch.object(walls.time, "sleep"), \
                 mock.patch.object(walls.log, "log"):
                self.assertTrue(walls._set_wall_selection_count(3, 8_000_000, "gold", None, available=7))

        self.assertEqual(compacts, [("more", False), ("add1", False), ("add1", False)])

    def test_low_th_2x2_gold_only_wall_grid_detection_and_header_count(self):
        import numpy as np
        region = (0, 0, 1280, 720)
        # Synthetic ROI crop for (0.20..0.55, 0.58..0.92) -> 448x245 RGB
        roi_w = int(1280 * 0.55) - int(1280 * 0.20)
        roi_h = int(720 * 0.92) - int(720 * 0.58)
        roi = np.full((roi_h, roi_w, 3), (40, 80, 40), dtype=np.uint8)
        # Draw 4 cream button tiles at ~2x2 positions:
        # (-1 top-left), (+10 top-right), (+1 bottom-left), (Upgrade Gold bottom-right)
        tiles = [
            (int(roi_w * 0.20), int(roi_h * 0.12), int(roi_w * 0.44), int(roi_h * 0.34)),  # -1
            (int(roi_w * 0.54), int(roi_h * 0.12), int(roi_w * 0.78), int(roi_h * 0.34)),  # +10
            (int(roi_w * 0.20), int(roi_h * 0.56), int(roi_w * 0.44), int(roi_h * 0.78)),  # +1
            (int(roi_w * 0.54), int(roi_h * 0.56), int(roi_w * 0.78), int(roi_h * 0.78)),  # Gold
        ]
        for x0, y0, x1, y1 in tiles:
            roi[y0:y1, x0:x1] = (232, 226, 210)
        # Add a 5th stray bright snow/building patch to ensure extra blobs never break 2x2 detection
        roi[int(roi_h * 0.02):int(roi_h * 0.16), int(roi_w * 0.02):int(roi_w * 0.18)] = (245, 245, 245)

        with mock.patch.object(walls.config, "get", side_effect=lambda k, d=None: region if k == "game_region" else d), \
             mock.patch.object(walls.device, "grab", return_value=roi), \
             mock.patch.object(walls, "currency_ok", return_value=(True, "gold ok")), \
             mock.patch.object(walls.vision, "read_text", return_value="Wall (Level 3)x 15"):
            grid = walls._detect_2x2_wall_grid()
            self.assertIsNotNone(grid)
            self.assertEqual(walls._locate_count("add10"), grid["add10"])
            self.assertEqual(walls._locate_count("add1"), grid["add1"])
            self.assertEqual(walls._locate_count("more"), grid["add1"])
            self.assertEqual(walls._find_pay_button("gold"), grid["gold"])
            self.assertEqual(walls._read_displayed_wall_count(None, compact=False), 15)

        # Full _set_wall_selection_count in 2x2 mode: adds +10 then +1s, and if over-selected (17 > 15),
        # repairs cleanly with 2 taps on sub1 (Remove Wall -1).
        taps = []
        reads = iter([17, 17, 15])
        with mock.patch.object(walls, "_locate_count", return_value=(460, 530)), \
             mock.patch.object(walls, "_press_count"), \
             mock.patch.object(walls, "_single_confirm_visible", return_value=None), \
             mock.patch.object(walls, "_detect_2x2_wall_grid", return_value=grid), \
             mock.patch.object(walls, "_read_2x2_header_count", side_effect=lambda _s: next(reads)), \
             mock.patch.object(walls.mouse, "click_xy", side_effect=lambda x, y, hold=0.05: taps.append((x, y, hold))), \
             mock.patch.object(walls.time, "sleep"), \
             mock.patch.object(walls.log, "log"):
            self.assertTrue(walls._set_wall_selection_count(15, 10_000, "gold", None, available=99))
        # Expected taps: 1x add10, 4x add1, then 2x sub1 to repair 17 -> 15 (all hold=0.05)
        self.assertEqual(taps.count((*grid["add10"], 0.05)), 1)
        self.assertEqual(taps.count((*grid["add1"], 0.05)), 4)
        self.assertEqual(taps.count((*grid["sub1"], 0.05)), 2)

        # Impossible OCR read (> available, e.g. '11' misread as '17' with available=11) must NOT press -1
        taps2 = []
        with mock.patch.object(walls, "_locate_count", return_value=(460, 530)), \
             mock.patch.object(walls, "_press_count"), \
             mock.patch.object(walls, "_single_confirm_visible", return_value=None), \
             mock.patch.object(walls, "_detect_2x2_wall_grid", return_value=grid), \
             mock.patch.object(walls, "_read_2x2_header_count", return_value=17), \
             mock.patch.object(walls.mouse, "click_xy", side_effect=lambda x, y, hold=0.05: taps2.append((x, y, hold))), \
             mock.patch.object(walls.time, "sleep"), \
             mock.patch.object(walls.log, "log"):
            self.assertTrue(walls._set_wall_selection_count(11, 10_000, "gold", None, available=11))
        self.assertEqual(taps2.count((*grid["sub1"], 0.05)), 0)

        # Single-row 3-button low-TH bar: [Info, Upgrade More, Upgrade Gold]
        # Even if template matching false-hits grass below the bar (y=880), _locate_count("more")
        # must choose the 2nd tile (Upgrade More) and _find_pay_button("gold") must find the 3rd tile.
        row_w = int(1280 * 0.64) - int(1280 * 0.16)
        row_h = int(720 * 0.90) - int(720 * 0.62)
        row_roi = np.full((row_h, row_w, 3), (40, 80, 40), dtype=np.uint8)
        for rx0, rx1 in ((0.14, 0.30), (0.36, 0.52), (0.58, 0.74)):
            row_roi[int(row_h * 0.30):int(row_h * 0.62), int(row_w * rx0):int(row_w * rx1)] = (232, 226, 210)
        with mock.patch.object(walls.config, "get", side_effect=lambda k, d=None: region if k == "game_region" else d), \
             mock.patch.object(walls.device, "grab", return_value=row_roi), \
             mock.patch.object(walls, "_locate_wall_controls", side_effect=lambda snip, *a, **kw: [] if snip == walls.PAY_SNIP["gold"] else [(0.61, (460, 620))]), \
             mock.patch.object(walls, "currency_ok", return_value=(True, "gold ok")):
            row = walls._detect_wall_button_row()
            self.assertIsNotNone(row)
            self.assertEqual(walls._locate_count("more"), row["more"])
            self.assertEqual(walls._find_pay_button("gold"), row["pay"][0])

    def test_gold_reserve_scales_with_wall_min_gold(self):
        self.assertEqual(walls.gold_reserve("elixir", min_loot=150_000), 0)
        self.assertEqual(walls.gold_reserve("gold", min_loot=150_000), 5_000)
        self.assertEqual(walls.gold_reserve("gold", min_loot=250_000), 5_000)
        self.assertEqual(walls.gold_reserve("gold", min_loot=350_000), 15_000)
        self.assertEqual(walls.gold_reserve("gold", min_loot=600_000), 50_000)
        self.assertEqual(walls.gold_reserve("gold", min_loot=1_000_000), 100_000)
        self.assertEqual(walls.gold_reserve("gold", min_loot=0), 100_000)

    def test_cheapest_skips_gold_only_walls_below_20k_for_elixir(self):
        found = [
            {"label": "Wall x55", "count": 55, "price": 10_000, "currency": "gold", "box": (1400, 290, 110, 28)},
            {"label": "Wall x44", "count": 44, "price": 20_000, "currency": "elixir", "box": (1400, 410, 110, 28)},
        ]
        self.assertEqual(walls.cheapest(found, resource="gold")["label"], "Wall x55")
        self.assertEqual(walls.cheapest(found, resource="elixir")["label"], "Wall x44")
        # If only <20k Gold-only walls exist, Elixir returns None cleanly
        self.assertIsNone(walls.cheapest([found[0]], resource="elixir"))

    def test_find_walls_returns_immediately_when_cheapest_wall_is_visible_above_clipped_row(self):
        snips_data = {
            walls.LIST_SNIP: {"images": [{"rel": [0.50, 0.10, 0.25, 0.80]}]},
            walls.PANEL_OPEN_SNIP: {"images": [{"rel": [0.60, 0.02, 0.15, 0.05]}]},
        }
        pts = {"Build": {"rel": [0.93, 0.89]}, "sort": {"rel": [0.76, 0.03]}, "cost_min": {"rel": [0.56, 0.65]}}
        complete_wall = {
            "label": "Wall x7", "count": 7, "price": 3_000_000, "currency": "elixir",
            "box": (582, 400, 106, 26), "price_box": (817, 430, 122, 16),
        }
        clipped_wall = {
            "label": "Wall x8", "count": 8, "price": 4_000_000, "currency": "elixir",
            "box": (582, 876, 106, 26), "price_box": (817, 901, 122, 16),
        }
        img = np.zeros((820, 477, 3), dtype=np.uint8)
        rows = [("Mortar x 3", (82, 100, 106, 26)), ("Wall x7", (82, 300, 106, 26)), ("Wall x8", (82, 776, 106, 26))]

        with mock.patch.object(walls.config, "get", side_effect=lambda k, d=None: {
            "game_region": (0, 0, 1920, 1080),
            "points": pts,
        }.get(k, d)), \
             mock.patch.object(walls.snips, "load_all", return_value=snips_data), \
             mock.patch.object(walls, "list_box", return_value=(500, 100, 477, 820)), \
             mock.patch.object(walls.detect, "find_snip", return_value=(True, 0.96)), \
             mock.patch.object(walls, "_ensure_cost_min"), \
             mock.patch.object(walls, "grab_list", return_value=img), \
             mock.patch.object(walls, "read_name_rows", return_value=rows), \
             mock.patch.object(walls, "walls_in", return_value=[complete_wall, clipped_wall]), \
             mock.patch.object(walls, "reveal_more") as reveal_mock, \
             mock.patch.object(walls.log, "log"):
            found = walls.find_walls(None)

        self.assertEqual(found, [complete_wall])
        reveal_mock.assert_not_called()


if __name__ == "__main__":
    unittest.main()
