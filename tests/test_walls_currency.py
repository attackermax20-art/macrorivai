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

        self.assertIsNone(walls.cheapest([{"label": "Wall x1", "price": 0, "box": (0, 0, 10, 10)}]))
        with mock.patch.object(walls, "find_walls", return_value=[{"label": "Wall x1", "price": 0, "count": 1, "box": (0, 0, 10, 10)}]):
            self.assertEqual(walls.upgrade_cheapest(16_000_000, resource="elixir"), 0)


if __name__ == "__main__":
    unittest.main()
