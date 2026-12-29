import sys
import tempfile
import threading
import types
import unittest
from base64 import b64decode
from io import BytesIO
from pathlib import Path
from unittest.mock import Mock, patch

from PIL import Image

from macroribai import bug_reports, log as bot_log, smart_attack


class BugReportTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.patch_diagnostics = patch.object(bug_reports, "_recent_diagnostics", return_value="diagnostic")
        for patcher in (patch.object(bug_reports, "_directory", return_value=Path(self.temp.name)),
                        self.patch_diagnostics):
            patcher.start()
            self.addCleanup(patcher.stop)

    def test_blank_manual_report_is_persisted_until_matching_acknowledgment(self):
        draft = bug_reports.new_draft("Wall Upgrade", screenshot="")
        bug_reports.save(draft)
        with patch.object(bug_reports.licensing, "saved_code", return_value="test credential"), \
             patch.object(bug_reports.licensing, "machine_hwid", return_value="test identity"), \
             patch.object(bug_reports.licensing, "_post_json", side_effect=[
                 (200, {"ok": True, "id": "wrong"}), (201, {"ok": True, "id": draft["id"]})
             ]) as post:
            with self.assertRaisesRegex(ValueError, "draft is saved"):
                bug_reports.send(draft["id"])
            self.assertEqual(bug_reports.drafts(), [draft])
            self.assertEqual(bug_reports.send(draft["id"]), draft["id"])
        self.assertEqual(post.call_args.args[1]["description"], "")
        self.assertNotIn("code", draft)
        self.assertEqual(bug_reports.drafts(), [])

    def test_other_category_survives_retry_and_is_separate_from_explanation(self):
        draft = bug_reports.new_draft(screenshot="")
        draft.update(other_category="  Clan   Castle tab  ", description="Missing button")
        bug_reports.save(draft)
        with patch.object(bug_reports.licensing, "saved_code", return_value="test credential"), \
             patch.object(bug_reports.licensing, "machine_hwid", return_value="test identity"), \
             patch.object(bug_reports.licensing, "_post_json", return_value=(503, {})) as post:
            with self.assertRaises(ValueError):
                bug_reports.send(draft["id"])
        payload = post.call_args.args[1]
        self.assertEqual((payload["category"], payload["other_category"], payload["description"]),
                         ("Other", "Clan Castle tab", "Missing button"))
        self.assertEqual(bug_reports.drafts()[0]["other_category"], "Clan Castle tab")

        draft["category"] = "Stop / Shutdown"
        bug_reports.save(draft)
        self.assertEqual(bug_reports.drafts()[0]["other_category"], "")

    def test_detected_report_waits_for_stop_and_auto_send_suppresses_review(self):
        with patch.object(bug_reports, "capture_game", return_value=""), \
             patch.object(bug_reports, "send") as send, \
             patch.object(bug_reports.config, "get", return_value=False) as opt_in, \
             patch.object(bug_reports.threading, "Thread", side_effect=lambda target, **_: Mock(start=target)):
            manual = bug_reports.new_draft(screenshot="")
            bug_reports.save(manual)
            report_id = bug_reports.record_detected("smart_remaining", {"troops": 39, "spells": 0})
            self.assertIsNotNone(report_id)
            send.assert_not_called()
            pending = bug_reports.reports_after_stop({report_id, manual["id"]})
            self.assertEqual([report["id"] for report in pending], [report_id])
            self.assertEqual(pending[0]["counts"], {"troops": 39, "spells": 0})
            self.assertEqual(bug_reports.reports_after_stop(set()), [])
            send.assert_not_called()
            opt_in.return_value = True
            self.assertEqual(bug_reports.reports_after_stop({report_id}), [])
            send.assert_called_once_with(report_id)

    def test_new_stop_shows_the_new_report_for_a_previously_detected_issue(self):
        with patch.object(bug_reports.config, "get", return_value=False), \
             patch.object(bug_reports, "capture_game", side_effect=["before", "after"]):
            first = bug_reports.record_detected("smart_no_cards")
            second = bug_reports.record_detected("smart_no_cards")
        with patch.object(bug_reports.config, "get", return_value=False):
            self.assertNotEqual(first, second)
            self.assertEqual([draft["screenshot"] for draft in bug_reports.reports_after_stop({second})], ["after"])

    def test_each_abnormality_keeps_its_own_screenshot_and_complete_log_lines(self):
        path = Path(self.temp.name, "run.log")
        prefix = "2026-12-09 18:00:00  "
        self.patch_diagnostics.stop()
        with patch.object(bug_reports.log, "LOG_FILE", str(path)), \
             patch.object(bug_reports.config, "get", return_value=False), \
             patch.object(bug_reports, "capture_game", side_effect=["popup capture", "wall capture"]) as capture:
            path.write_text((prefix + "Deploying troop slot 📷\n") * 180, encoding="utf-8")
            first = bug_reports.record_detected("ldplayer_popup", window=123)
            self.assertEqual(bug_reports.drafts()[0]["screenshot"], "popup capture")
            path.write_text(prefix + "No wall with a readable price - no upgrade\n", encoding="utf-8")
            second = bug_reports.record_detected("wall_price_unreadable", detail="Resource: gold")
            reports = bug_reports.reports_after_stop([first, second])
        capture.assert_any_call(window=123)
        self.assertTrue(reports[0]["diagnostics"].startswith(prefix))
        self.assertTrue(all(line.startswith(prefix) for line in reports[0]["diagnostics"].splitlines()))
        self.assertIn("No wall with a readable price", reports[1]["diagnostics"])
        self.assertEqual([item["screenshot"] for item in reports], ["popup capture", "wall capture"])
        self.assertEqual(reports[1]["description"], "Resource: gold")

    def test_long_diagnostics_include_recent_rotated_log_and_keep_latest_intact(self):
        path = Path(self.temp.name, "run.log")
        previous = path.with_suffix(".log.old")
        prefix = "2026-12-09 18:00:00  "
        oldest = prefix + "Deploying troop slot old first\n"
        line = prefix + "Deploying troop slot " + "📷" * 82 + "\n"
        workflow = (
            prefix + "Looking for G 500,000 · E 500,000 (all)\n"
            + prefix + "Base 1: G 700,000 · E 650,000\n"
            + prefix + "Target found!\n"
            + prefix + "Attack started\n"
        )
        recent = prefix + "Abnormality detected: active battle before matchmaking\n"
        previous.write_text(oldest + line * 260, encoding="utf-8")
        path.write_text("Malformed unprefixed line\n" + workflow + recent, encoding="utf-8")
        self.patch_diagnostics.stop()
        with patch.object(bug_reports.log, "LOG_FILE", str(path)):
            diagnostics = bug_reports._recent_diagnostics()
        length = len(diagnostics.encode("utf-16-le")) // 2
        self.assertGreater(length, 25_000)
        self.assertLessEqual(length, bug_reports.MAX_DIAGNOSTICS)
        self.assertEqual(len(diagnostics.splitlines()), bug_reports.MAX_DIAGNOSTIC_LINES)
        self.assertNotIn("old first", diagnostics)
        self.assertNotIn("Malformed unprefixed line", diagnostics)
        for expected in ("Looking for", "Base 1:", "Target found!", "Attack started"):
            self.assertIn(expected, diagnostics)
        self.assertTrue(diagnostics.endswith(recent.rstrip()))
        self.assertTrue(all(text.startswith(prefix) for text in diagnostics.splitlines()))

    def test_diagnostics_scope_to_current_session_and_keep_settings_header(self):
        path = Path(self.temp.name, "run.log")
        prefix = "2026-12-09 18:00:00  "
        self.patch_diagnostics.stop()
        with patch.object(bug_reports.log, "LOG_FILE", str(path)):
            path.write_text(
                prefix + "Previous launch line\n"
                + prefix + "Using open LDPlayer: Ashy (emulator-5554)\n"
                + prefix + "Macrorivai ready · Shift+Esc = stop\n"
                + prefix + "Scanning screen...\n",
                encoding="utf-8",
            )
            short = bug_reports._recent_diagnostics()
            self.assertNotIn("Previous launch line", short)
            self.assertIn("Using open LDPlayer: Ashy", short)
            self.assertIn("Macrorivai ready", short)
            self.assertIn("Scanning screen...", short)

            many = "".join(f"{prefix}Base {idx}: G 100,000 · E 100,000\n" for idx in range(220))
            path.write_text(
                prefix + "Previous launch line\n"
                + prefix + "Macrorivai ready · Shift+Esc = stop\n"
                + prefix + "Looking for G 500,000 · E 500,000 (all)\n"
                + many
                + prefix + "Abnormality detected: screen unknown\n",
                encoding="utf-8",
            )
            trimmed = bug_reports._recent_diagnostics()
        lines = trimmed.splitlines()
        self.assertEqual(len(lines), bug_reports.MAX_DIAGNOSTIC_LINES + 1)
        self.assertIn("Looking for G 500,000", lines[0])
        self.assertNotIn("Previous launch line", trimmed)
        self.assertNotIn("Base 0:", trimmed)
        self.assertIn("Base 219:", trimmed)
        self.assertTrue(lines[-1].endswith("Abnormality detected: screen unknown"))

    def test_live_logging_writes_default_file_even_when_unittest_module_is_loaded(self):
        log_dir = Path(self.temp.name, "logs")
        log_file = log_dir / "macroribai.log"
        fake_main = types.SimpleNamespace(__package__=None, __file__=r"C:\Macrorivai\main.py")
        with patch.dict(sys.modules, {"__main__": fake_main}), \
             patch.object(bot_log, "_DEFAULT_LOG_DIR", str(log_dir)), \
             patch.object(bot_log, "LOG_DIR", str(log_dir)), \
             patch.object(bot_log, "LOG_FILE", str(log_file)):
            self.assertIn("unittest", sys.modules)
            self.assertFalse(bot_log._running_under_tests())
            bot_log._write("Base 1: G 500,000")
        written = log_file.read_text(encoding="utf-8")
        self.assertIn("Base 1: G 500,000", written)

    def test_diagnostics_redact_user_paths_and_fallback_to_in_memory_log(self):
        log_dir = Path(self.temp.name, "missing_logs")
        log_file = log_dir / "macroribai.log"
        self.patch_diagnostics.stop()
        lines = [
            "2026-12-09 19:50:00  Looking for G 500,000",
            r"2026-12-09 19:50:05  Recording saved: C:\Users\Alice\Desktop\clip.mp4",
        ]
        with patch.object(bot_log, "_DEFAULT_LOG_DIR", str(log_dir)), \
             patch.object(bot_log, "LOG_FILE", str(log_file)), \
             patch.object(bot_log, "recent_lines", return_value=lines):
            diagnostics = bug_reports._recent_diagnostics()
        self.assertIn("Looking for G 500,000", diagnostics)
        self.assertIn(r"C:\Users\<user>\Desktop\clip.mp4", diagnostics)
        self.assertNotIn("Alice", diagnostics)

    def test_failed_auto_send_stays_saved_without_a_popup(self):
        draft = bug_reports.new_draft("Smart Deploy", reason="smart_error", screenshot="")
        bug_reports.save(draft)
        with patch.object(bug_reports.config, "get", return_value=True), \
             patch.object(bug_reports, "send", side_effect=ValueError("Unavailable")) as send, \
             patch.object(bug_reports.threading, "Thread", side_effect=lambda target, **_: Mock(start=target)):
            self.assertEqual(bug_reports.reports_after_stop({draft["id"]}), [])
            self.assertEqual(bug_reports.drafts(), [draft])
            self.assertEqual(bug_reports.reports_after_stop(set()), [])
            self.assertEqual(send.call_count, 2)

    def test_no_desktop_capture_when_game_window_is_missing(self):
        with patch.object(bug_reports.device, "on", return_value=False), \
             patch.object(bug_reports.launcher, "visible_render_window", return_value=None), \
             patch.object(bug_reports.ImageGrab, "grab") as grab:
            self.assertEqual(bug_reports.capture_game(), "")
        grab.assert_not_called()

    def test_visible_game_capture_is_bounded_and_uses_the_renderer_handle(self):
        with patch.object(bug_reports.device, "on", return_value=False), \
             patch.object(bug_reports.launcher, "visible_render_window", return_value=123), \
             patch.object(bug_reports.ImageGrab, "grab", return_value=Image.new("RGB", (1920, 1080))) as grab:
            raw = b64decode(bug_reports.capture_game())
        grab.assert_called_once_with(window=123)
        self.assertLessEqual(len(raw), bug_reports.MAX_IMAGE_BYTES)
        with Image.open(BytesIO(raw)) as shot:
            self.assertEqual((shot.format, shot.size), ("JPEG", (960, 540)))

    def test_selected_image_uses_report_attachment_format_and_limits(self):
        path = Path(self.temp.name, "selected.png")
        Image.new("RGBA", (1920, 1080), (40, 60, 80, 190)).save(path)
        raw = b64decode(bug_reports.load_screenshot(path))
        self.assertLessEqual(len(raw), bug_reports.MAX_IMAGE_BYTES)
        with Image.open(BytesIO(raw)) as shot:
            self.assertEqual((shot.format, shot.size, shot.mode), ("JPEG", (960, 540), "RGB"))

        path.write_text("not an image", encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "Could not open this image"):
            bug_reports.load_screenshot(path)

    def test_final_smart_scan_reports_troops_after_retries(self):
        troop = {"box": (100, 800, 100, 150), "slot": 0, "center": (150, 850), "count": 39}
        bar = {"troops": [troop], "heroes": [], "siege": None, "spells": [], "raw": [troop]}
        detected = Mock()
        with patch.object(smart_attack.config, "get", return_value=(0, 0, 1000, 1000)), \
             patch.object(smart_attack, "classify_bar", return_value=bar), \
             patch.object(smart_attack, "deploy_card_units"), \
             patch.object(smart_attack.device, "on", return_value=False), \
             patch.object(smart_attack.time, "sleep"):
            self.assertTrue(smart_attack.run(threading.Event(), None, on_problem=detected))
        detected.assert_called_once_with("smart_remaining", {"troops": 39, "spells": 0})

    def test_final_smart_scan_reports_troops_and_spells_missed_at_start(self):
        siege = {"box": (300, 800, 80, 150), "slot": 2, "center": (340, 850), "count": None,
                 "undeployed": True, "is_colored": True, "has_health_bar": False, "has_siege_release": False}
        valk = {"box": (100, 800, 80, 150), "slot": 0, "center": (140, 850), "count": 44}
        wb = {"box": (190, 800, 80, 150), "slot": 1, "center": (230, 850), "count": 1}
        eq = {"box": (700, 800, 80, 150), "slot": 7, "center": (740, 850), "count": 11}
        initial_bar = {"troops": [], "heroes": [], "siege": siege, "spells": [], "raw": [siege]}
        late_bar = {"troops": [valk, wb], "heroes": [], "siege": None, "spells": [eq], "raw": [valk, wb, eq]}
        detected = Mock()
        with patch.object(smart_attack.config, "get", return_value=(0, 0, 1000, 1000)), \
             patch.object(smart_attack, "classify_bar", side_effect=[initial_bar, initial_bar] + [late_bar] * 10), \
             patch.object(smart_attack, "filter_safe_points", return_value=[(500, 500)]), \
             patch.object(smart_attack, "deploy_card_units"), \
             patch.object(smart_attack, "_tap"), \
             patch.object(smart_attack, "_drop_spread_spots"), \
             patch.object(smart_attack, "_cast_spells"), \
             patch.object(smart_attack.device, "on", return_value=False), \
             patch.object(smart_attack.time, "sleep"):
            self.assertTrue(smart_attack.run(threading.Event(), None, on_problem=detected))
        detected.assert_called_once_with("smart_remaining", {"troops": 45, "spells": 11})

    def test_run_battle_checks_remaining_before_surrender(self):
        from macroribai.bot import flow

        stop = threading.Event()
        reported = []

        def fake_check():
            troops, spells = smart_attack.remaining_units_snapshot()
            if troops or spells:
                reported.append((troops, spells))

        valk = {"box": (100, 800, 80, 150), "slot": 0, "center": (140, 850), "count": 44}
        eq = {"box": (700, 800, 80, 150), "slot": 7, "center": (740, 850), "count": 11}
        final_bar = {"troops": [valk], "heroes": [], "siege": None, "spells": [eq], "raw": [valk, eq]}
        with patch.object(flow.config, "get", return_value=False), \
             patch.object(flow.detect, "find_snip", return_value=(False, 0.0)), \
             patch.object(flow.treasure, "claim_visible", return_value=False), \
             patch.object(flow, "_wait_for_leftovers"), \
             patch.object(flow, "_end_battle_and_go_home", return_value=True), \
             patch.object(flow.history, "battle_end"), \
             patch.object(smart_attack, "classify_bar", return_value=final_bar):
            self.assertTrue(flow.run_battle(stop, None, 50, lambda: 50, check_remaining=fake_check))
        self.assertEqual(reported, [(44, 11)])
