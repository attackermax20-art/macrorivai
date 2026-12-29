import glob
import os
import random
import unittest
from unittest import mock

import cv2
import numpy as np

from macroribai import leftovers


class LeftoverCountTests(unittest.TestCase):
    @staticmethod
    def _glyph(digit):
        root = os.path.join(os.path.dirname(leftovers.__file__), "assets", "digits")
        path = next(path for path in glob.glob(os.path.join(root, f"{digit}_*.png"))
                    if "confirm" not in os.path.basename(path))
        return cv2.imread(path, cv2.IMREAD_GRAYSCALE)

    def _put(self, image, text, x, y):
        for digit in text:
            glyph = self._glyph(digit)
            h, w = glyph.shape
            image[y:y + h, x:x + w][glyph > 0] = 255
            x += w + 3

    def test_reads_only_top_troop_and_spell_counts(self):
        image = np.zeros((160, 1200, 3), np.uint8)
        self._put(image, "24", 120, 10)   # event troop
        self._put(image, "11", 700, 10)  # spell
        self._put(image, "2", 900, 10)   # spell
        self._put(image, "110", 520, 120)  # hero level: deliberately below the count band

        cards = leftovers.counted_cards_from_image(image, (10, 20, 1200, 160))

        self.assertEqual([card["count"] for card in cards], [24, 11, 2])
        self.assertNotIn(110, [card["count"] for card in cards])

    def test_event_requires_two_matching_left_side_reads(self):
        reads = [
            [{"count": 24, "rel_x": 0.14, "centre": (100, 100)}],
            [{"count": 24, "rel_x": 0.15, "centre": (101, 100)}],
        ]
        leftovers.clear_event()
        with mock.patch.object(leftovers, "scan_counts", side_effect=reads), \
             mock.patch.object(leftovers.time, "sleep"):
            found = leftovers.detect_event_troop()

        self.assertIsNotNone(found)
        self.assertTrue(leftovers.event_seen())

    def test_event_rejects_spell_or_right_side_x24(self):
        reads = [
            [{"count": 24, "rel_x": 0.75, "centre": (800, 100)}],
            [{"count": 24, "rel_x": 0.75, "centre": (800, 100)}],
        ]
        leftovers.clear_event()
        with mock.patch.object(leftovers, "scan_counts", side_effect=reads), \
             mock.patch.object(leftovers.time, "sleep"):
            found = leftovers.detect_event_troop()

        self.assertIsNone(found)
        self.assertFalse(leftovers.event_seen())

    def test_path_sampling_sends_exact_requested_count(self):
        path = [(0, 0), (50, 10), (100, 20)]
        self.assertEqual(len(leftovers._sample_path(path, 24)), 24)
        self.assertEqual(leftovers._sample_path(path, 1), [(0, 0)])

    def test_path_sampling_uses_distance_not_dense_point_clusters(self):
        path = [(0, 0), (1, 0), (2, 0), (100, 0)]
        self.assertEqual(leftovers._sample_path(path, 3), [(0, 0), (50, 0), (100, 0)])

    def test_single_spot_fallback_scatters_along_nearest_edge(self):
        points = leftovers._spread_near_spot((500, 100), 9, (0, 0, 1000, 800))

        self.assertEqual(len(points), 9)
        self.assertEqual(len(set(points)), 9)
        self.assertTrue(all(y == 100 for _x, y in points))
        self.assertLess(points[0][0], 500)
        self.assertGreater(points[-1][0], 500)

    def test_random_saved_spots_use_only_recorded_coordinates(self):
        saved = [(10, 10), (20, 20), (30, 30), (40, 40), (50, 50)]
        chosen = leftovers._random_saved_spots(saved, 12, rng=random.Random(7))

        self.assertEqual(len(chosen), 12)
        self.assertTrue(set(chosen).issubset(set(saved)))
        self.assertEqual(len(set(chosen[:4])), 4)

    def test_reliable_taps_are_sent_in_groups_of_four(self):
        points = [(i, i) for i in range(10)]
        with mock.patch.object(leftovers.device, "on", return_value=True), \
             mock.patch.object(leftovers.device, "tap_path") as tap_path, \
             mock.patch.object(leftovers.time, "sleep"):
            leftovers._reliable_taps(points, lambda: None)

        self.assertEqual([len(call.args[0]) for call in tap_path.call_args_list], [4, 4, 2])
        self.assertEqual([point for call in tap_path.call_args_list for point in call.args[0]], points)

    def test_deploy_exposes_busy_state_until_settle_finishes(self):
        observed = []

        def fake_deploy(*_args, **_kwargs):
            observed.append(leftovers.is_deploying())
            return 4

        with mock.patch.object(leftovers, "_deploy", side_effect=fake_deploy), \
             mock.patch.object(leftovers.time, "sleep", side_effect=lambda _s: observed.append(leftovers.is_deploying())):
            result = leftovers.deploy("folder")

        self.assertEqual(result, 4)
        self.assertEqual(observed, [True, True])
        self.assertFalse(leftovers.is_deploying())

    def test_count_identity_survives_card_shift(self):
        cards = [
            {"count": 11, "rel_x": 0.61, "centre": (610, 100)},
            {"count": 2, "rel_x": 0.71, "centre": (710, 100)},
        ]
        found = leftovers._same_card(cards, rel_x=0.70, expected=11)
        self.assertEqual(found["count"], 11)
        self.assertEqual(found["rel_x"], 0.61)

    def test_troop_scope_stops_before_heroes_and_spells(self):
        cards = [
            {"count": 25}, {"count": 4},       # troops
            {"count": None},                    # siege
            {"count": None}, {"count": None}, # heroes
            {"count": 11}, {"count": 2},      # spells
        ]

        found = leftovers.troop_cards_before_heroes(cards)

        self.assertEqual([card["count"] for card in found], [25, 4])

    def test_used_troop_card_does_not_start_the_hero_block(self):
        cards = [
            {"count": None}, {"count": 6},     # used troop, remaining troop
            {"count": None}, {"count": None}, # siege/hero block
            {"count": 11},                     # spell
        ]

        found = leftovers.troop_cards_before_heroes(cards)

        self.assertEqual([card["count"] for card in found], [6])

    def test_top_counts_are_matched_to_calibrated_boxes_only(self):
        cards = [
            {"count": 25, "centre": (150, 30), "rel_x": 0.10},
            {"count": 42, "centre": (300, 30), "rel_x": 0.20},
            {"count": 11, "centre": (900, 30), "rel_x": 0.75},
        ]
        boxes = [(100, 20, 100, 150), (430, 20, 100, 150), (850, 20, 100, 150)]

        self.assertEqual(leftovers.counts_for_boxes(cards, boxes), [25, None, 11])

    def test_detects_occupied_cards_and_rejects_dashed_empty_slot(self):
        image = np.zeros((180, 900, 3), np.uint8)
        image[:] = (45, 95, 45)
        for x in (80, 155, 230):
            cv2.rectangle(image, (x, 18), (x + 62, 172), (190, 80, 35), -1)
            cv2.rectangle(image, (x, 18), (x + 62, 172), (245, 245, 245), 2)
        for y in range(18, 173, 18):
            cv2.line(image, (305, y), (305, min(172, y + 8)), (200, 200, 200), 2)
            cv2.line(image, (367, y), (367, min(172, y + 8)), (200, 200, 200), 2)
        for x in range(305, 368, 18):
            cv2.line(image, (x, 18), (min(367, x + 8), 18), (200, 200, 200), 2)
            cv2.line(image, (x, 172), (min(367, x + 8), 172), (200, 200, 200), 2)

        boxes = leftovers.card_boxes_from_image(image, (10, 20, 900, 180))

        self.assertEqual(len(boxes), 3)
        self.assertEqual([box[0] for box in boxes], sorted(box[0] for box in boxes))
        self.assertTrue(all(box[0] < 305 + 10 for box in boxes))

    def test_detects_cards_of_different_sizes_even_when_quick_scan_finds_a_partial_bar(self):
        for width, height in ((76, 105), (98, 132), (135, 169), (174, 194)):
            with self.subTest(width=width):
                image = np.full((215, 1718, 3), (55, 95, 55), np.uint8)
                top, bottom = 210 - height, 210
                starts = [255 + i * (width + 9) for i in range(6)]
                for i, x in enumerate(starts):
                    # One wider outline creates a partial match at the wrong scale.
                    card_width = width + 15 if i == 3 else width
                    color = (55, 78, 190) if i % 2 else (180, 90, 50)
                    cv2.rectangle(image, (x, top), (x + card_width, bottom), color, -1)
                    cv2.rectangle(image, (x, top), (x + card_width, bottom), (245, 245, 245), 2)

                empty = starts[-1] + width + 22
                for y in range(top, bottom, 15):
                    for x in (empty, empty + width):
                        cv2.line(image, (x, y), (x, min(bottom, y + 6)), (200, 200, 200), 2)
                for x in range(empty, empty + width, 15):
                    for y in (top, bottom):
                        cv2.line(image, (x, y), (min(empty + width, x + 6), y), (200, 200, 200), 2)

                boxes = leftovers.card_boxes_from_image(image, (60, 800, 1718, 215))

                self.assertEqual(len(boxes), len(starts))
                for box, expected_x in zip(boxes, starts):
                    x, y, w, h = box
                    self.assertLessEqual(abs(x - (60 + expected_x)), 12)
                    self.assertLessEqual(abs(y - (800 + top)), 4)
                    self.assertLessEqual(abs(y + h - (800 + bottom)), 5)
                    self.assertLessEqual(abs(w - width), 24)

    def test_normal_size_card_artwork_is_not_split_into_smaller_cards(self):
        image = np.full((162, 1718, 3), (45, 95, 45), np.uint8)
        starts = (100, 260, 398, 532, 667, 801, 950)
        for i, x in enumerate(starts):
            width = 122 if i < 2 else 127
            cv2.rectangle(image, (x, 2), (x + width, 157), (145, 100, 38), -1)
            cv2.rectangle(image, (x, 2), (x + width, 157), (240, 240, 240), 2)
            # Tall artwork in the lower half can look like a narrow card's edge.
            for offset in (53, 69):
                cv2.line(image, (x + offset, 98), (x + offset, 157), (240, 240, 240), 2)

        boxes = leftovers.card_boxes_from_image(image)

        self.assertEqual(len(boxes), len(starts))
        for (left, _top, width, _height), start in zip(boxes, starts):
            self.assertLessEqual(left, start + 12)
            self.assertGreaterEqual(left + width, start + 110)
            self.assertLessEqual(width, 150)


if __name__ == "__main__":
    unittest.main()
