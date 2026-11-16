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
        self.assertEqual(icons, ["▶", "⏸", "🔍", "⚙", "⏻"])

    def test_developer_mode_keeps_lightning_bug_and_restart_buttons(self):
        icons = [icon for icon, _tip, _cb in self._build(hide_snips=False)]
        self.assertEqual(icons, ["▶", "⏸", "⚡", "🔍", "🐞", "⚙", "🔄", "⏻"])


if __name__ == "__main__":
    unittest.main()
