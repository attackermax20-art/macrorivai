import cv2
import numpy as np

from macroribai import walls


def _solid_hsv(hue, saturation=240, value=240):
    hsv = np.full((30, 24, 3), (hue, saturation, value), dtype=np.uint8)
    return cv2.cvtColor(hsv, cv2.COLOR_HSV2BGR)


def test_currency_icon_counts_separates_gold_and_elixir():
    assert walls._currency_icon_counts(_solid_hsv(25)) == (30 * 24, 0)
    assert walls._currency_icon_counts(_solid_hsv(165)) == (0, 30 * 24)


def test_confirm_resource_parser_accepts_common_ocr_variants():
    assert walls._confirm_resource_from_text("Walls For 28000000 Gold?") == "gold"
    assert walls._confirm_resource_from_text("Walls For 600000 Elixir?") == "elixir"
    assert walls._confirm_resource_from_text("Walls For 600000 Elixlr?") == "elixir"
    assert walls._confirm_resource_from_text("nothing readable") is None


def test_partial_wall_row_is_rejected_until_price_has_room():
    list_box = (100, 100, 477, 820)
    partial = {
        "box": (182, 876, 106, 26),
        "price_box": (417, 901, 122, 16),
    }
    complete = {
        "box": (182, 700, 106, 26),
        "price_box": (417, 730, 122, 16),
    }
    assert not walls._wall_row_fully_visible(partial, list_box)
    assert walls._wall_row_fully_visible(complete, list_box)
    assert not walls._wall_row_fully_visible({"box": complete["box"], "price_box": None}, list_box)
