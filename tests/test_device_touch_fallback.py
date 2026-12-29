import os
import unittest
from unittest import mock

import cv2
import numpy as np
from PIL import Image

from macroribai import config, device, leftovers, smart_attack


class NonRootAdbTouchFallbackTests(unittest.TestCase):
    def test_multi_tap_and_pinch_handle_unwritable_evdev_cleanly(self):
        pipe = device._TouchPipe("/dev/input/event1", 1919, 1079, writable=False)
        self.assertIsNone(pipe._worker)
        pts = [(100, 200), (400, 500)]
        with mock.patch.object(device, "_input", pipe), \
             mock.patch.object(config, "get", side_effect=lambda k: [0, 0, 1920, 1080] if k == "game_region" else ""), \
             mock.patch.object(device, "tap_path") as mocked_tap_path:
            device.multi_tap(pts)
        mocked_tap_path.assert_called_once_with(pts)

        with mock.patch.object(device, "_input", pipe):
            with self.assertRaises(device.DeviceError):
                device.pinch(300, 100)

    def test_recorded_touch_drag_falls_back_to_android_swipe_when_unwritable(self):
        pipe = device._TouchPipe("/dev/input/event1", 1919, 1079, writable=False)
        with mock.patch.object(device, "_input", pipe), \
             mock.patch.object(config, "get", side_effect=lambda k: [0, 0, 1920, 1080] if k == "game_region" else ""), \
             mock.patch.object(device, "_adb", return_value=(0, b"", b"")) as mocked_adb:
            device.touch_down(100, 200)
            device.touch_move(400, 500)
            device.touch_up()
        mocked_adb.assert_called_once()
        args = mocked_adb.call_args.args
        self.assertEqual(args[:4], ("shell", "input", "touchscreen", "swipe"))

    def test_drop_spread_spots_retry_bypasses_multi_tap_when_requested(self):
        spots = [(200, 300), (600, 350)]
        with mock.patch.object(smart_attack.device, "on", return_value=True), \
             mock.patch.object(smart_attack.device, "multi_tap") as mocked_multi, \
             mock.patch.object(smart_attack.device, "tap_path") as mocked_tap_path:
            smart_attack._drop_spread_spots(spots, lambda: None, use_multi_touch=False)
        mocked_multi.assert_not_called()
        mocked_tap_path.assert_called_once()

    def test_tap_path_omits_trailing_sleep_and_supports_usleep_fallback(self):
        pipe = device._TouchPipe("/dev/input/event1", 1919, 1079, writable=False)
        with mock.patch.object(device, "_input", pipe), \
             mock.patch.object(config, "get", side_effect=lambda k: [0, 0, 1920, 1080] if k == "game_region" else ""), \
             mock.patch.object(device, "_adb", return_value=(0, b"", b"")) as mocked_adb:
            device.tap_path([(100, 200), (300, 400)])
        shell_cmd = mocked_adb.call_args.args[1]
        self.assertIn("usleep 25000", shell_cmd)
        self.assertTrue(shell_cmd.endswith("input touchscreen tap 300 400"))

    def test_shifted_and_wider_troop_bar_still_detects_cards_not_dashed_slots(self):
        tpl_path = os.path.join(os.path.dirname(os.path.dirname(__file__)), "macroribai", "templates", "troop_bar_1.png")
        tpl = cv2.imread(tpl_path)
        self.assertIsNotNone(tpl)
        h, w = tpl.shape[:2]
        padded = np.full((h + 70, w, 3), 65, dtype=np.uint8)
        padded[42:42 + h, :w] = tpl
        boxes = leftovers.card_boxes_from_image(padded, (138, 850, w, h + 70))
        self.assertGreaterEqual(len(boxes), 6)
        self.assertTrue(all(880 <= b[1] <= 905 for b in boxes))

        # Narrower cards (smaller Deployment Bar Size) + dashed empty slot still reject the dashed slot.
        syn = np.full((210, 1400, 3), (45, 95, 45), dtype=np.uint8)
        for x in (60, 130, 200):
            cv2.rectangle(syn, (x, 28), (x + 56, 178), (190, 80, 35), -1)
            cv2.rectangle(syn, (x, 28), (x + 56, 178), (245, 245, 245), 2)
        for y in range(28, 179, 18):
            cv2.line(syn, (275, y), (275, min(178, y + 8)), (200, 200, 200), 2)
            cv2.line(syn, (331, y), (331, min(178, y + 8)), (200, 200, 200), 2)
        for x in range(275, 332, 18):
            cv2.line(syn, (x, 28), (min(331, x + 8), 28), (200, 200, 200), 2)
            cv2.line(syn, (x, 178), (min(331, x + 8), 178), (200, 200, 200), 2)
        syn_boxes = leftovers.card_boxes_from_image(syn, (0, 800, 1400, 210))
        self.assertEqual(len(syn_boxes), 3)
        self.assertTrue(all(b[0] < 270 for b in syn_boxes))

    def test_run_falls_back_to_wider_lower_hud_when_bar_snip_misses_cards(self):
        import threading
        tpl_path = os.path.join(os.path.dirname(os.path.dirname(__file__)), "macroribai", "templates", "troop_bar_1.png")
        tpl = cv2.imread(tpl_path)
        self.assertIsNotNone(tpl)
        canvas = np.full((1080, 1920, 3), (50, 95, 50), dtype=np.uint8)
        th, tw = tpl.shape[:2]
        # Place cards shifted up at y=790..952 so a narrow bottom snip below y=975 sees nothing.
        canvas[790:790 + th, 138:138 + tw] = tpl

        def fake_grab(box, fresh=True, wait=True, crisp=False):
            x0, y0, x1, y1 = [int(v) for v in box]
            crop_bgr = canvas[max(0, y0):min(1080, y1), max(0, x0):min(1920, x1)]
            return Image.fromarray(cv2.cvtColor(crop_bgr, cv2.COLOR_BGR2RGB))

        with mock.patch.object(smart_attack.leftovers, "bar_box", return_value=[138, 975, 1642, 95]), \
             mock.patch.object(smart_attack.config, "get", side_effect=lambda k: [0, 0, 1920, 1080] if k == "game_region" else None), \
             mock.patch.object(smart_attack.device, "grab", side_effect=fake_grab), \
             mock.patch.object(smart_attack, "_deploy_numbered_troops", return_value=[(200, 300)]) as deployed_fn, \
             mock.patch.object(smart_attack, "_drop_spread_spots"), \
             mock.patch.object(smart_attack, "_deploy_uncounted_card", return_value=[(200, 300)]), \
             mock.patch.object(smart_attack, "_cast_spells"), \
             mock.patch.object(smart_attack, "_tap"), \
             mock.patch.object(smart_attack.time, "sleep"), \
             mock.patch.object(smart_attack.log, "log"):
            ok = smart_attack.run(threading.Event(), None, preset_name=smart_attack.SMART_SURROUND)
        self.assertTrue(ok)
        deployed_fn.assert_called_once()

    def test_filter_safe_points_never_returns_hud_points_even_on_all_red_base(self):
        # Entire frame red -> even when safe outer ring is all red, Next / End Battle HUD must never be returned.
        red_frame = np.full((1000, 1000, 3), (20, 20, 220), dtype=np.uint8)
        pts = [(900, 700), (100, 740), (500, 300), (850, 680)]  # includes Next & End Battle HUD areas
        with mock.patch.object(smart_attack, "far_fallback_points", return_value=[]), \
             mock.patch.object(smart_attack, "safe_fallback_points", return_value=[]):
            res = smart_attack.filter_safe_points(pts, region=(0, 0, 1000, 1000), frame_bgr=red_frame)
        self.assertEqual(res, [(500, 300)])

    def test_display_xy_uses_android_display_size_when_evdev_max_differs(self):
        pipe = device._TouchPipe("/dev/input/event1", 32767, 32767, writable=False)
        with mock.patch.object(device, "_input", pipe), \
             mock.patch.object(device, "_display_size", (1920, 1080)), \
             mock.patch.object(config, "get", side_effect=lambda k: [0, 0, 1920, 1080] if k == "game_region" else ""), \
             mock.patch.object(device, "_adb", return_value=(0, b"", b"")) as mocked_adb:
            device.tap(960, 540)
        args = mocked_adb.call_args.args
        self.assertEqual(args, ("shell", "input", "touchscreen", "tap", "960", "540"))

    def test_zoom_out_uses_ldconsole_fallback_when_root_disabled(self):
        pipe = device._TouchPipe("/dev/input/event1", 1919, 1079, writable=False)
        with mock.patch.object(device, "_input", pipe), \
             mock.patch.object(device, "_ldconsole_zoom_out", return_value=True) as mocked_ldc:
            device.zoom_out(12)
        mocked_ldc.assert_called_once_with(3)

    def test_smart_attack_switches_spells_to_tap_path_when_phase1_multitouch_ignored(self):
        import threading
        troop = {"slot": 0, "box": (100, 892, 120, 160), "center": (160, 950), "count": 10}
        spell = {"slot": 1, "box": (300, 892, 120, 160), "center": (360, 950), "count": 2}
        bar_full = {"troops": [troop], "siege": None, "heroes": [], "spells": [spell], "raw": [troop, spell]}
        bar_done = {"troops": [], "siege": None, "heroes": [], "spells": [], "raw": []}
        with mock.patch.object(smart_attack.config, "get", side_effect=lambda k: (0, 0, 1920, 1080) if k == "game_region" else None), \
             mock.patch.object(smart_attack.device, "on", return_value=True), \
             mock.patch.object(smart_attack, "classify_bar", side_effect=[bar_full, bar_full, bar_done, bar_done]), \
             mock.patch.object(smart_attack, "_deploy_numbered_troops", return_value=[(200, 300)]), \
             mock.patch.object(smart_attack, "deploy_card_units"), \
             mock.patch.object(smart_attack, "_cast_spells") as cast_spells, \
             mock.patch.object(smart_attack.time, "sleep"), \
             mock.patch.object(smart_attack.log, "log"):
            ok = smart_attack.run(threading.Event(), None, preset_name=smart_attack.SMART_SURROUND)
        self.assertTrue(ok)
        cast_spells.assert_called_once()
        self.assertEqual(cast_spells.call_args.kwargs.get("use_multi_touch"), False)


if __name__ == "__main__":
    unittest.main()
