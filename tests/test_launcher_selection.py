import time
import unittest
from unittest import mock

from macroribai import launcher


class SoleRunningInstanceTests(unittest.TestCase):
    def test_selects_the_only_open_instance(self):
        rows = [
            {"serial": "emulator-5554", "name": "Onyx | Munchkin", "running": False},
            {"serial": "emulator-5556", "name": "Ashy | Mallow", "running": True},
        ]
        self.assertEqual(launcher.sole_running_instance(rows)["serial"], "emulator-5556")

    def test_does_not_guess_when_multiple_instances_are_open(self):
        rows = [
            {"serial": "emulator-5554", "name": "Onyx | Munchkin", "running": True},
            {"serial": "emulator-5556", "name": "Ashy | Mallow", "running": True},
        ]
        self.assertIsNone(launcher.sole_running_instance(rows))

    def test_returns_none_when_no_instance_is_open(self):
        rows = [{"serial": "emulator-5554", "name": "Onyx | Munchkin", "running": False}]
        self.assertIsNone(launcher.sole_running_instance(rows))

    def test_select_open_device_follows_open_ldplayer_and_foreground_when_saved_closed(self):
        rows = [
            {"serial": "emulator-5554", "name": "Onyx | Munchkin", "running": False, "top": 100},
            {"serial": "emulator-5556", "name": "Ashy | Mallow", "running": True, "top": 200},
            {"serial": "emulator-5558", "name": "Kuromi | Mocha", "running": True, "top": 300},
        ]
        # Saved device is open -> keep manual selection
        self.assertIsNone(launcher.select_open_device(rows, saved_serial="emulator-5556"))
        # Saved device is closed while 2 others are open -> pick foreground open LDPlayer
        with mock.patch.object(launcher.ctypes.windll.user32, "GetForegroundWindow", return_value=300):
            self.assertEqual(launcher.select_open_device(rows, saved_serial="emulator-5554")["serial"], "emulator-5558")
        # Single open LDPlayer -> always pick it regardless of saved device
        only_kuromi = [
            {"serial": "emulator-5554", "name": "Onyx | Munchkin", "running": False, "top": 100},
            {"serial": "emulator-5558", "name": "Kuromi | Mocha", "running": True, "top": 300},
        ]
        self.assertEqual(launcher.select_open_device(only_kuromi, saved_serial="emulator-5554")["serial"], "emulator-5558")


class OwnTopNonBlockingTests(unittest.TestCase):
    def test_own_top_never_blocks_ui_on_expired_cache(self):
        with launcher._win_lock:
            launcher._win_cache.update({"at": 0.0, "rows": []})
            launcher._top_by_serial.clear()
            launcher._top_by_serial["emulator-5554"] = 98765

        with mock.patch.object(launcher.ctypes.windll.user32, "IsWindow", return_value=1), \
             mock.patch.object(launcher, "list_instances") as list_mock:
            hwnd = launcher.own_top("emulator-5554")

        self.assertEqual(hwnd, 98765)
        list_mock.assert_not_called()

    def test_own_top_refreshes_in_background_when_handle_invalid_or_missing(self):
        with launcher._win_lock:
            launcher._win_cache.update({"at": 0.0, "rows": []})
            launcher._top_by_serial.clear()

        with mock.patch.object(launcher.ctypes.windll.user32, "IsWindow", return_value=0), \
             mock.patch.object(launcher, "_schedule_rows_refresh") as bg_mock, \
             mock.patch.object(launcher, "list_instances") as list_mock:
            t0 = time.monotonic()
            hwnd = launcher.own_top("emulator-5554")
            elapsed = time.monotonic() - t0

        self.assertIsNone(hwnd)
        self.assertLess(elapsed, 0.2)
        bg_mock.assert_called_once()
        list_mock.assert_not_called()


class DeviceLabelAndWatchdogTests(unittest.TestCase):
    def test_device_label_reads_ldplayer_config_name_even_when_cache_empty(self):
        import json
        import os
        import tempfile

        with tempfile.TemporaryDirectory() as tmpdir:
            cfg_dir = os.path.join(tmpdir, "vms", "config")
            os.makedirs(cfg_dir, exist_ok=True)
            with open(os.path.join(cfg_dir, "leidian0.config"), "w", encoding="utf-8") as f:
                json.dump({"statusSettings.playerName": "Onyx | Munchkin"}, f)
            with launcher._win_lock:
                old_rows = list(launcher._win_cache["rows"])
                launcher._win_cache["rows"] = []
            try:
                with mock.patch.object(launcher.config, "INSTANCE", ""), \
                     mock.patch.object(launcher.config, "get", return_value=os.path.join(tmpdir, "adb.exe")):
                    self.assertEqual(launcher.serial_index("emulator-5554"), 0)
                    self.assertEqual(launcher.serial_index("emulator-5560"), 3)
                    self.assertEqual(launcher.device_label("emulator-5554"), "Onyx")
            finally:
                with launcher._win_lock:
                    launcher._win_cache["rows"] = old_rows

    def test_watchdog_relaunches_crashed_bot_up_to_cap_and_skips_unregistered(self):
        import tempfile

        with tempfile.TemporaryDirectory() as tmpdir:
            with mock.patch.object(launcher, "RUNTIME_DIR", tmpdir), \
                 mock.patch.object(launcher, "ensure_watchdog_daemon"), \
                 mock.patch.object(launcher, "is_running", return_value=False), \
                 mock.patch.object(launcher.subprocess, "Popen") as popen_mock:
                launcher.register_watchdog("emulator-5560", ["--instance", "Darwin  Macha", "--device", "emulator-5560"],
                                           instance="emulator-5560")

                # Too fresh (< 2s grace): must not relaunch immediately
                now = time.time()
                self.assertEqual(launcher.check_crashed_bots(now=now + 0.5), [])
                popen_mock.assert_not_called()

                # Crash #1, #2, #3 all relaunch with --autostart
                for attempt in range(launcher.CRASH_MAX_RESTARTS):
                    now += 15.0
                    restarted = launcher.check_crashed_bots(now=now)
                    self.assertEqual(restarted, ["emulator-5560"])
                self.assertEqual(popen_mock.call_count, launcher.CRASH_MAX_RESTARTS)
                launched_cmd = popen_mock.call_args[0][0]
                self.assertIn("--autostart", launched_cmd)

                # Crash #4 inside the same hour hits cap and disarms itself
                now += 15.0
                self.assertEqual(launcher.check_crashed_bots(now=now), [])
                self.assertFalse(launcher.has_active_watchdogs())

                # Unregistering an active bot prevents any relaunch
                launcher.register_watchdog("emulator-5554", [], instance="")
                launcher.unregister_watchdog("emulator-5554")
                self.assertEqual(launcher.check_crashed_bots(now=time.time() + 30.0), [])

                # Stale watchdogs (> CRASH_STALE_SEC) must disarm without relaunching old bots
                popen_mock.reset_mock()
                launcher.register_watchdog("emulator-5560", ["--instance", "Darwin  Macha", "--device", "emulator-5560"],
                                           instance="emulator-5560")
                stale_now = time.time() + launcher.CRASH_STALE_SEC + 30.0
                self.assertEqual(launcher.check_crashed_bots(now=stale_now), [])
                popen_mock.assert_not_called()
                self.assertFalse(launcher.has_active_watchdogs())

                # Manual startup cleanup disarms all non-running watchdogs immediately
                launcher.register_watchdog("emulator-5554", ["--instance", "Onyx  Munchkin", "--device", "emulator-5554"],
                                           instance="emulator-5554")
                self.assertEqual(launcher.disarm_stale_watchdogs(), 1)
                self.assertFalse(launcher.has_active_watchdogs())

    def test_chathead_always_uses_compact_pill_when_tag_is_set(self):
        from macroribai.ui.chathead import ChatHead

        stub = mock.MagicMock()
        stub.tag = "Onyx"
        stub.compact = False
        stub.expanded = False
        stub._status = "Attacking..."
        stub.device_statuses = []
        self.assertTrue(ChatHead._compact_view(stub))
        stub.expanded = True
        self.assertFalse(ChatHead._compact_view(stub))
        self.assertGreater(ChatHead._status_row(stub), 0)


if __name__ == "__main__":
    unittest.main()
