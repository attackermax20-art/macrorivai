import datetime
import os
import sys
import tempfile
import unittest
from unittest import mock

import main
from macroribai import recorder


class AutoShutdownAndBatTests(unittest.TestCase):
    def test_resolve_auto_shutdown_reparses_clock_time_at_launch(self):
        now = datetime.datetime(2026, 11, 15, 7, 30, 0)
        resolved = main.resolve_auto_shutdown(True, "9:59 am", 9.0, True, now=now)
        self.assertIsNotNone(resolved)
        hours, pc_off = resolved
        self.assertAlmostEqual(hours, (2 * 60 + 29) / 60, places=4)
        self.assertTrue(pc_off)

    def test_resolve_auto_shutdown_rolls_past_clock_time_to_next_day(self):
        now = datetime.datetime(2026, 11, 15, 10, 5, 0)
        resolved = main.resolve_auto_shutdown(True, "9:59 am", 1.0, False, now=now)
        self.assertIsNotNone(resolved)
        hours, pc_off = resolved
        self.assertAlmostEqual(hours, 23 + 54 / 60, places=4)
        self.assertFalse(pc_off)

    def test_resolve_auto_shutdown_handles_durations_fallback_and_disabled(self):
        self.assertIsNone(main.resolve_auto_shutdown(False, "9:59 am", 5.0, True))
        self.assertEqual(main.resolve_auto_shutdown(True, "4h30m", 2.0, True), (4.5, True))
        self.assertEqual(main.resolve_auto_shutdown(True, "", 3.25, False), (3.25, False))
        # Near-term clock stops stay accurate down to 1 minute instead of stretching to 0.1 h
        now = datetime.datetime(2026, 11, 15, 9, 55, 0)
        hours, _ = main.resolve_auto_shutdown(True, "9:59 am", 5.0, False, now=now)
        self.assertAlmostEqual(hours, 4 / 60, places=4)

    def test_bat_launcher_only_kills_python_processes(self):
        bat_path = os.path.join(os.path.dirname(os.path.dirname(__file__)), "Macroribai.bat")
        with open(bat_path, "r", encoding="utf-8") as fh:
            content = fh.read()
        self.assertIn("$_.Name -like 'python*'", content)
        self.assertIn("$_.CommandLine -like '*Full Macro*main.py*'", content)

    def test_should_turn_off_pc_honors_done_timer_and_error_ticks(self):
        self.assertTrue(main.should_turn_off_pc(True, (4.0, True), False, False, False, False))
        self.assertFalse(main.should_turn_off_pc(True, (4.0, False), False, False, False, False))
        self.assertTrue(main.should_turn_off_pc(False, None, True, True, False, False))
        self.assertTrue(main.should_turn_off_pc(False, None, False, False, True, True))
        self.assertFalse(main.should_turn_off_pc(False, None, False, True, True, False))
        self.assertFalse(main.should_turn_off_pc(True, (4.0, False), False, False, True, True))


class RecorderWriterFallbackTests(unittest.TestCase):
    def test_open_writer_falls_back_to_avi_when_libx264_codec_open_fails(self):
        fake_stream = mock.MagicMock()
        fake_stream.codec_context.open.side_effect = OSError(
            542398533,
            'Generic error in an external library: avcodec_open2("libx264")',
        )
        fake_container = mock.MagicMock()
        fake_container.add_stream.return_value = fake_stream
        fake_av = mock.MagicMock()
        fake_av.open.return_value = fake_container

        with tempfile.TemporaryDirectory() as tmpdir:
            base = os.path.join(tmpdir, "sample")
            # Simulate container creating a partial mp4 before avcodec_open2 fails
            with open(base + ".mp4", "wb") as fh:
                fh.write(b"partial")

            with mock.patch.dict(sys.modules, {"av": fake_av}):
                writer = recorder._open_writer(base)
                try:
                    self.assertIsInstance(writer, recorder._AviWriter)
                    self.assertEqual(writer.path, base + ".avi")
                    self.assertEqual(fake_stream.options["threads"], "2")
                    fake_stream.codec_context.open.assert_called_once_with()
                    fake_container.close.assert_called_once_with()
                    self.assertFalse(os.path.exists(base + ".mp4"))
                finally:
                    writer.close()


class RestartAutostartTests(unittest.TestCase):
    def test_dev_mode_restart_adds_autostart_even_when_idle(self):
        self.assertEqual(
            main.build_restart_args([], autostart=None, hide_snips=False, was_running=False),
            ["--autostart"],
        )

    def test_dev_mode_extra_instance_preserves_flags_without_duplicating_autostart(self):
        base = ["--instance", "Darwin  Macha", "--device", "emulator-5560", "--slot", "3"]
        self.assertEqual(
            main.build_restart_args(base, autostart=None, hide_snips=False, was_running=False),
            base + ["--autostart"],
        )
        self.assertEqual(
            main.build_restart_args(base + ["--autostart"], autostart=None, hide_snips=False, was_running=False),
            base + ["--autostart"],
        )

    def test_running_bot_in_non_dev_mode_resumes_autostart_on_restart(self):
        self.assertEqual(
            main.build_restart_args([], autostart=None, hide_snips=True, was_running=True),
            ["--autostart"],
        )
        self.assertEqual(
            main.build_restart_args([], autostart=None, hide_snips=True, was_running=False),
            [],
        )

    def test_explicit_autostart_overrides_default_policy(self):
        self.assertEqual(
            main.build_restart_args(["--autostart"], autostart=False, hide_snips=False, was_running=True),
            [],
        )
        self.assertEqual(
            main.build_restart_args([], autostart=True, hide_snips=True, was_running=False),
            ["--autostart"],
        )


class ChatHeadButtonsTests(unittest.TestCase):
    def _build(self, hide_snips):
        noop = lambda: None
        return main.build_chathead_buttons(
            hide_snips,
            start_cb=noop,
            pause_cb=noop,
            debug_deploy_cb=noop,
            scan_cb=noop,
            debug_leftovers_cb=noop,
            settings_cb=noop,
            restart_cb=noop,
            exit_cb=noop,
        )

    def test_customer_mode_hides_lightning_bug_and_restart_buttons(self):
        icons = [icon for icon, _tip, _cb in self._build(hide_snips=True)]
        self.assertEqual(icons, ["▶", "⏸", "📱", "⚙", "⏻"])

    def test_developer_mode_keeps_lightning_bug_and_restart_buttons(self):
        icons = [icon for icon, _tip, _cb in self._build(hide_snips=False)]
        self.assertEqual(icons, ["▶", "⏸", "⚡", "📱", "🐞", "⚙", "🔄", "⏻"])


class TimerWaitFullLootTests(unittest.TestCase):
    def test_timer_due_waits_and_skips_walls_until_all_storages_full(self):
        import threading
        from macroribai.bot import flow

        due = threading.Event()
        due.set()
        fired = [False]
        timer_stop = {"due": due, "require_full": True, "notified": False,
                      "on_fired": lambda: fired.__setitem__(0, True)}
        stop = threading.Event()

        with mock.patch.object(flow.points, "for_snip", return_value="pt"), \
             mock.patch.object(flow, "_wait_home_or_chest", return_value=(True, 0.98)), \
             mock.patch.object(flow, "wait_for", return_value=(True, 0.98)), \
             mock.patch.object(flow.detect, "find_snip", return_value=(True, 0.98)), \
             mock.patch.object(flow, "dismiss_popups", return_value=[]), \
             mock.patch.object(flow.verify, "click", return_value=True), \
             mock.patch.object(flow.walls, "upgrade_affordable") as wall_upg, \
             mock.patch.object(flow.history, "village"), \
             mock.patch.object(flow.history, "flush_walls"), \
             mock.patch.object(flow, "sleep"), \
             mock.patch.object(flow.log, "log"):
            # Elixir not full yet -> continues attacking and skips wall upgrades so storages can fill
            ok = flow.run_start_sequence(
                stop,
                read_home_loot=lambda: {"gold": 31_000_000, "elixir": 24_201_459, "dark": 500_000},
                wall_gold={"gold": 10_000_000, "elixir": 10_000_000, "mode": "any"},
                timer_stop=timer_stop,
            )
            self.assertTrue(ok)
            self.assertFalse(fired[0])
            self.assertFalse(stop.is_set())
            wall_upg.assert_not_called()

            # All readable storages full -> triggers timer stop cleanly
            ok2 = flow.run_start_sequence(
                stop,
                read_home_loot=lambda: {"gold": 31_000_000, "elixir": 31_000_000, "dark": 500_000},
                wall_gold={"gold": 10_000_000, "elixir": 10_000_000, "mode": "any"},
                timer_stop=timer_stop,
            )
            self.assertFalse(ok2)
            self.assertTrue(fired[0])
            self.assertTrue(stop.is_set())
            self.assertTrue(getattr(stop, "by_itself", False))
            self.assertIn("loot full", getattr(stop, "reason", ""))

    def test_stop_no_walls_stops_when_enabled_and_continues_when_disabled(self):
        import threading
        from macroribai.bot import flow

        for enabled in (False, True):
            stop = threading.Event()
            seen = [1]
            with mock.patch.object(flow, "no_walls_seen", seen), \
                 mock.patch.object(flow.points, "for_snip", return_value="pt"), \
                 mock.patch.object(flow, "_wait_home_or_chest", return_value=(True, 0.98)), \
                 mock.patch.object(flow, "wait_for", return_value=(True, 0.98)), \
                 mock.patch.object(flow.detect, "find_snip", return_value=(True, 0.98)), \
                 mock.patch.object(flow, "dismiss_popups", return_value=[]), \
                 mock.patch.object(flow.verify, "click", return_value=True), \
                 mock.patch.object(flow.walls, "upgrade_affordable"), \
                 mock.patch.object(flow.walls, "close_panel", return_value=True), \
                 mock.patch.dict(flow.walls.last_search, {"no_walls": True}, clear=False), \
                 mock.patch.object(flow.mouse, "zoom_out"), \
                 mock.patch.object(flow.history, "village"), \
                 mock.patch.object(flow.history, "flush_walls"), \
                 mock.patch.object(flow, "sleep"), \
                 mock.patch.object(flow.log, "log"):
                ok = flow.run_start_sequence(
                    stop,
                    read_home_loot=lambda: {"gold": 20_000_000, "elixir": 5_000_000, "dark": 100_000},
                    wall_gold={"gold": 10_000_000, "elixir": 10_000_000, "mode": "any"},
                    stop_no_walls=enabled,
                )
            self.assertEqual(seen[0], 2)
            if enabled:
                self.assertFalse(ok)
                self.assertTrue(stop.is_set())
                self.assertTrue(getattr(stop, "by_itself", False))
                self.assertEqual(getattr(stop, "reason", ""), "No walls left to upgrade")
            else:
                self.assertTrue(ok)
                self.assertFalse(stop.is_set())

    def test_no_walls_seen_advances_when_gold_errors_and_elixir_scans_empty(self):
        import threading
        from macroribai.bot import flow

        stop = threading.Event()
        seen = [0]

        def fake_upgrade(_amt, _stop, show=None, resource="gold"):
            if resource == "gold":
                flow.walls.last_search["no_walls"] = False
                raise flow.walls.WallError("Recommended Upgrades did not open - stopping wall search")
            flow.walls.last_search["no_walls"] = True
            return 0

        with mock.patch.object(flow, "no_walls_seen", seen), \
             mock.patch.object(flow.points, "for_snip", return_value="pt"), \
             mock.patch.object(flow, "_wait_home_or_chest", return_value=(True, 0.98)), \
             mock.patch.object(flow, "wait_for", return_value=(True, 0.98)), \
             mock.patch.object(flow.detect, "find_snip", return_value=(True, 0.98)), \
             mock.patch.object(flow, "dismiss_popups", return_value=[]), \
             mock.patch.object(flow.verify, "click", return_value=True), \
             mock.patch.object(flow.walls, "upgrade_affordable", side_effect=fake_upgrade), \
             mock.patch.object(flow.walls, "close_panel", return_value=True), \
             mock.patch.object(flow.mouse, "zoom_out"), \
             mock.patch.object(flow.history, "village"), \
             mock.patch.object(flow.history, "flush_walls"), \
             mock.patch.object(flow, "sleep"), \
             mock.patch.object(flow.log, "log"):
            ok = flow.run_start_sequence(
                stop,
                read_home_loot=lambda: {"gold": 25_000_000, "elixir": 24_500_000, "dark": 440_000},
                wall_gold={"gold": 23_000_000, "elixir": 23_000_000, "mode": "any"},
                stop_no_walls=True,
            )

        self.assertTrue(ok)
        self.assertEqual(seen[0], 1)


class RecoveryAndStreamGrabberTests(unittest.TestCase):
    def test_recovery_errors_abort_loop_instead_of_looping_past_max_fails(self):
        import threading
        from macroribai.bot import flow

        stop = threading.Event()
        pause = threading.Event()
        attempts = [0]

        def fail_scan(*_a, **_kw):
            attempts[0] += 1
            if attempts[0] > 12:
                stop.set()
                raise flow.Stopped
            raise RuntimeError("screenshot timed out")

        with mock.patch.object(flow.licensing, "runtime_guard"), \
             mock.patch.object(flow, "_ensure_game_open"), \
             mock.patch.object(flow, "detect_stage", side_effect=fail_scan), \
             mock.patch.object(flow.device, "on", return_value=True), \
             mock.patch.object(flow.device, "reconnect"), \
             mock.patch.object(flow.device, "restart_game", side_effect=RuntimeError("am start timed out")), \
             mock.patch.object(flow.device, "restart_emulator", return_value=False) as emu_restart, \
             mock.patch.object(flow, "_back_to_home", side_effect=RuntimeError("screenshot timed out")), \
             mock.patch.object(flow, "sleep"), \
             mock.patch.object(flow.log, "log"):
            flow.run_loop(stop, pause, {"gold": 0, "elixir": 0, "dark": 0}, "any", None, None,
                          lambda *a, **kw: {}, lambda *a, **kw: None, lambda: None)

        # Must exit as an error once MAX_FAILS + GAME_RESTARTS + EMULATOR_RESTARTS are all exhausted
        self.assertFalse(stop.is_set())
        self.assertEqual(attempts[0], flow.MAX_FAILS + flow.GAME_RESTARTS + flow.EMULATOR_RESTARTS - 2)
        self.assertEqual(emu_restart.call_count, flow.EMULATOR_RESTARTS)

    def test_recovery_restarts_emulator_after_game_restarts_and_resumes(self):
        import threading
        from macroribai.bot import flow

        stop = threading.Event()
        pause = threading.Event()
        attempts = [0]

        def fail_until_emu_reboot(*_a, **_kw):
            attempts[0] += 1
            if attempts[0] <= flow.MAX_FAILS + flow.GAME_RESTARTS - 1:
                raise RuntimeError("screenshot timed out")
            stop.set()
            raise flow.Stopped

        with mock.patch.object(flow.licensing, "runtime_guard"), \
             mock.patch.object(flow, "_ensure_game_open"), \
             mock.patch.object(flow, "detect_stage", side_effect=fail_until_emu_reboot), \
             mock.patch.object(flow.device, "on", return_value=True), \
             mock.patch.object(flow.device, "reconnect"), \
             mock.patch.object(flow.device, "restart_game", side_effect=RuntimeError("am start timed out")), \
             mock.patch.object(flow.device, "restart_emulator", return_value=True) as emu_restart, \
             mock.patch.object(flow, "_wait_home", return_value=True), \
             mock.patch.object(flow, "_back_to_home", side_effect=RuntimeError("screenshot timed out")), \
             mock.patch.object(flow, "sleep"), \
             mock.patch.object(flow.log, "log"):
            flow.run_loop(stop, pause, {"gold": 0, "elixir": 0, "dark": 0}, "any", None, None,
                          lambda *a, **kw: {}, lambda *a, **kw: None, lambda: None)

        emu_restart.assert_called_once_with(stop)
        self.assertTrue(stop.is_set())
        self.assertEqual(attempts[0], flow.MAX_FAILS + flow.GAME_RESTARTS)

    def test_recover_calls_restart_emulator_when_game_restarts_exhausted(self):
        import threading
        from macroribai.bot import flow

        stop = threading.Event()
        pause = threading.Event()
        state = {"restarts": flow.GAME_RESTARTS, "emu_restarts": 0, "unknown": 0}
        with mock.patch.object(flow.device, "on", return_value=True), \
             mock.patch.object(flow.device, "restart_emulator", return_value=True) as emu_restart, \
             mock.patch.object(flow, "_wait_home", return_value=True), \
             mock.patch.object(flow.log, "log"):
            action = flow._recover(flow.MAX_FAILS, state, stop, pause)

        self.assertEqual(action, "reset")
        self.assertEqual(state["restarts"], 0)
        self.assertEqual(state["emu_restarts"], 1)
        emu_restart.assert_called_once_with(stop)

    def test_grabber_uses_live_stream_without_screencap_and_falls_back_on_crisp_failure(self):
        import numpy as np
        import time
        from macroribai import device

        g = device._Grabber()
        stream_img = np.full((720, 1280, 3), 42, dtype=np.uint8)
        g.feed_stream(stream_img, time.time())

        with mock.patch.object(device, "_last_touch", 0.0):
            with mock.patch.object(device, "_capture", side_effect=AssertionError("screencap must not be called")) as cap:
                frame, _snap = g.get(fresh=False, wait=True, timeout=2.0, crisp=False)
                self.assertIs(frame, stream_img)
                cap.assert_not_called()

            # When crisp=True fails on a wedged screencap while stream is live, fall back to the live stream frame
            with mock.patch.object(device, "_capture", side_effect=device.DeviceError("screencap timed out")), \
                 mock.patch.object(device, "RETRIES", 1):
                frame2, _snap2 = g.get(fresh=False, wait=True, timeout=2.0, crisp=True)
                self.assertIs(frame2, stream_img)

    def test_video_loop_sets_single_ffmpeg_decoder_thread(self):
        import io
        from macroribai import device

        fake_codec = mock.MagicMock()
        fake_codec.parse.return_value = []
        fake_av = mock.MagicMock()
        fake_av.CodecContext.create.return_value = fake_codec

        class FakeProc:
            def __init__(self):
                self.stdout = io.BytesIO(b"")
            def poll(self):
                return 0
            def wait(self, timeout=None):
                return 0
            def terminate(self):
                pass
            def kill(self):
                pass

        def stop_after_first(*_a, **_kw):
            device._stream["on"] = False
            return FakeProc()

        device._stream["on"] = True
        try:
            with mock.patch.dict(sys.modules, {"av": fake_av}), \
                 mock.patch.object(device.subprocess, "Popen", side_effect=stop_after_first), \
                 mock.patch.object(device.time, "sleep"):
                device._video_loop()
            self.assertEqual(fake_codec.thread_count, 1)
        finally:
            device._stream["on"] = False
            device._stream["proc"] = None

    def test_wait_home_survives_transient_device_error_and_reopens_game(self):
        import threading
        from macroribai import device
        from macroribai.bot import flow

        stop = threading.Event()
        calls = {"find": 0, "now": 100.0}

        def fake_time():
            calls["now"] += 11.0
            return calls["now"]

        def fake_find(_snip):
            calls["find"] += 1
            if calls["find"] == 1:
                raise device.DeviceError("screenshot timed out")
            if calls["find"] == 2:
                return False, 0.0
            return True, 0.98

        with mock.patch.object(flow.detect, "find_snip", side_effect=fake_find), \
             mock.patch.object(flow, "dismiss_popups"), \
             mock.patch.object(flow.device, "on", return_value=True), \
             mock.patch.object(flow.device, "reconnect", return_value=True) as recon, \
             mock.patch.object(flow.device, "start_stream") as stream_mock, \
             mock.patch.object(flow.device, "game_in_front", return_value=False), \
             mock.patch.object(flow.device, "open_game") as open_mock, \
             mock.patch.object(flow, "sleep"), \
             mock.patch.object(flow.time, "time", side_effect=fake_time):
            self.assertTrue(flow._wait_home(stop, None))

        recon.assert_called_once()
        stream_mock.assert_called_once()
        open_mock.assert_called_once()

    def test_unknown_screen_escalates_to_restart_emulator_after_game_restarts(self):
        import threading
        from macroribai.bot import flow

        stop = threading.Event()
        state = {"restarts": flow.GAME_RESTARTS, "emu_restarts": 0, "unknown": 1}
        with mock.patch.object(flow.device, "on", return_value=True), \
             mock.patch.object(flow.device, "restart_emulator", return_value=True) as emu_restart, \
             mock.patch.object(flow, "_wait_home", return_value=True), \
             mock.patch.object(flow.log, "log"):
            res = flow._unknown_screen(state, stop, None)

        self.assertEqual(res, "retry")
        self.assertEqual(state["unknown"], 0)
        self.assertEqual(state["emu_restarts"], 1)
        emu_restart.assert_called_once_with(stop)


if __name__ == "__main__":
    unittest.main()
