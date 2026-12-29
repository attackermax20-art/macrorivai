"""Regression tests for reliability, security, automation, and UI hardening fixes."""
from __future__ import annotations

import os
import tempfile
import threading
import unittest
from unittest import mock

import numpy as np


class HardeningRegressionTests(unittest.TestCase):
    def test_safe_child_path_and_unicode_image_roundtrip(self):
        from macroribai import config, detect

        with tempfile.TemporaryDirectory() as tmp:
            ok_path = config.safe_child_path(tmp, "folder/sub.json")
            self.assertTrue(ok_path.startswith(os.path.abspath(tmp)))
            with self.assertRaises(ValueError):
                config.safe_child_path(tmp, "../escape.json")

            unicode_img = os.path.join(tmp, "Café_日本語_テスト.png")
            arr = np.full((24, 32, 3), 123, dtype=np.uint8)
            self.assertTrue(detect.imwrite_unicode(unicode_img, arr))
            loaded = detect.imread_unicode(unicode_img)
            self.assertIsNotNone(loaded)
            self.assertEqual(loaded.shape, (24, 32, 3))

    def test_walls_grab_list_none_and_sort_cleanup(self):
        from macroribai import walls

        with mock.patch.object(walls.device, "grab", return_value=None):
            with self.assertRaises(walls.WallError):
                walls.grab_list((0, 0, 100, 100))

        pressed = []
        with mock.patch.object(walls, "_press", side_effect=lambda name, *_a, **_kw: pressed.append(name)), \
             mock.patch.object(walls, "grab_list", return_value=np.zeros((10, 10, 3), dtype=np.uint8)), \
             mock.patch.object(walls, "_filter_is_yellow", return_value=True), \
             mock.patch.object(walls, "_click_filter"):
            with self.assertRaises(walls.WallError):
                walls._ensure_cost_min(None)
        self.assertEqual(pressed, ["sort", "sort"])

    def test_device_multitap_without_input_pipe_and_minimized_region_clear(self):
        from macroribai import config, device

        with mock.patch.object(device, "_input", None), \
             mock.patch.object(device, "tap_path") as tap_path:
            device.multi_tap([(100, 200), (150, 250)])
        tap_path.assert_called_once_with([(100, 200), (150, 250)])

        with mock.patch.object(config, "get", return_value=[10, 10, 800, 600]), \
             mock.patch.object(config, "runtime_update") as rt_upd, \
             mock.patch("macroribai.launcher.live_region", return_value=None):
            res = device.refresh_screen_region(persist=False)
        self.assertIsNone(res)
        rt_upd.assert_called_once_with(game_region=None)

    def test_flow_optional_snip_and_pop_command_atomic(self):
        from macroribai import launcher
        from macroribai.bot import flow

        with mock.patch.object(flow.detect, "find_snip", side_effect=ValueError("missing: snip foo")):
            self.assertEqual(flow._find_snip_optional("foo"), (False, 0.0))
        with mock.patch.object(flow.detect, "find_snip", side_effect=ValueError("missing: Area Screen")):
            with self.assertRaises(ValueError):
                flow._find_snip_optional("foo")

        with tempfile.TemporaryDirectory() as tmp:
            with mock.patch.object(launcher, "RUNTIME_DIR", tmp):
                launcher.send_command("emulator-5554", "start")
                got = launcher.pop_command("emulator-5554")
                self.assertIsNotNone(got)
                self.assertEqual(got["command"], "start")
                self.assertIsNone(launcher.pop_command("emulator-5554"))
                self.assertEqual(os.listdir(tmp), [])

    def test_smart_attack_activates_first_hero_when_no_siege_brought(self):
        from macroribai import smart_attack

        hero_bar = {
            "troops": [],
            "siege": {"slot": 0, "box": (10, 600, 60, 80), "center": (40, 630), "count": None, "undeployed": True},
            "heroes": [],
            "spells": [],
            "raw": [
                {"slot": 0, "box": (10, 600, 60, 80), "center": (40, 630), "count": None,
                 "is_colored": True, "has_health_bar": True, "has_siege_release": False, "undeployed": False}
            ],
        }
        taps = []
        with mock.patch.object(smart_attack, "classify_bar", return_value=hero_bar), \
             mock.patch.object(smart_attack, "filter_safe_points", return_value=[(300, 300)]), \
             mock.patch.object(smart_attack, "_tap", side_effect=lambda pt, **_kw: taps.append(pt)), \
             mock.patch.object(smart_attack, "_drop_spread_spots"), \
             mock.patch.object(smart_attack.time, "sleep"):
            ok = smart_attack.run(threading.Event(), None, preset_name=smart_attack.SMART_SURROUND)
        self.assertTrue(ok)
        # Deployed once + activated Hero #1 ability once
        self.assertEqual(taps.count((40, 630)), 2)

    def test_verify_online_handles_license_error_cleanly(self):
        from macroribai import licensing

        with mock.patch.object(licensing, "_load_saved_license", return_value=("MR-TEST", {}, 1000)), \
             mock.patch.object(licensing, "machine_hwid", return_value="x" * 32), \
             mock.patch.object(licensing, "_post_json", return_value=(200, {"ok": True, "payload": {}, "signature": "bad"})), \
             mock.patch.object(licensing, "verify_envelope", side_effect=licensing.LicenseError("Invalid license signature.")), \
             mock.patch.object(licensing, "clear_saved_license") as cleared:
            ok, msg, state = licensing.verify_online()
        self.assertFalse(ok)
        self.assertIn("signature", msg.lower())
        self.assertIsNone(state)
        cleared.assert_called_once()

    def test_start_dialog_parse_suffixes_and_admin_https(self):
        from macroribai.ui.start_dialog import _parse
        import argparse
        from tools import license_admin

        self.assertEqual(_parse("1.5m"), 1_500_000)
        self.assertEqual(_parse("750k"), 750_000)
        self.assertEqual(_parse("1,200,000"), 1_200_000)
        self.assertEqual(_parse("-"), 0)

        with self.assertRaises(SystemExit):
            license_admin._cfg(argparse.Namespace(url="http://example.workers.dev", secret="s"))
        url, secret = license_admin._cfg(argparse.Namespace(url="http://localhost:8787/", secret="s"))
        self.assertEqual(url, "http://localhost:8787")
        self.assertEqual(secret, "s")


if __name__ == "__main__":
    unittest.main()
