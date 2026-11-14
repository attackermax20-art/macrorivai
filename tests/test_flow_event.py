import contextlib
import threading
import unittest
from unittest import mock

from macroribai.bot import flow


class EventSearchFlowTests(unittest.TestCase):
    def test_battle_end_waits_for_leftover_deployment(self):
        with mock.patch.object(flow.leftovers, "is_deploying", side_effect=[True, True, False]), \
             mock.patch.object(flow, "sleep") as sleep, \
             mock.patch.object(flow.log, "log"):
            flow._wait_for_leftovers(threading.Event())

        self.assertEqual(sleep.call_count, 2)

    def test_loot_read_runs_while_search_zoom_is_active(self):
        values = {"gold": 100, "elixir": 200, "dark": 3}
        zoom_started = threading.Event()
        allow_zoom_finish = threading.Event()
        read_during_zoom = []

        def find_snip(name):
            return (True, 1.0) if name == flow.SEARCH_SNIP else (False, 0.0)

        def zoom_out(*_args, **_kwargs):
            zoom_started.set()
            allow_zoom_finish.wait(1.0)

        def read_loot(*_args, **_kwargs):
            read_during_zoom.append(zoom_started.is_set() and not allow_zoom_finish.is_set())
            allow_zoom_finish.set()
            return values

        with mock.patch.object(flow.points, "for_snip", return_value="Next point"), \
             mock.patch.object(flow.detect, "find_snip", side_effect=find_snip), \
             mock.patch.object(flow.device, "look", side_effect=lambda *a, **k: contextlib.nullcontext()), \
             mock.patch.object(flow, "checkpoint", return_value=False), \
             mock.patch.object(flow, "sleep"), \
             mock.patch.object(flow.mouse, "zoom_out", side_effect=zoom_out), \
             mock.patch.object(flow.history, "base_seen"), \
             mock.patch.object(flow.log, "log"):
            result = flow.run_search(threading.Event(), None, {"gold": 1, "elixir": 0, "dark": 0},
                                     "any", read_loot, mock.Mock())

        self.assertEqual(result, values)
        self.assertTrue(read_during_zoom[0])

    def test_explicit_event_toggle_skips_first_base_without_reading_loot(self):
        values = {"gold": 100, "elixir": 200, "dark": 3}
        read_loot = mock.Mock(return_value=values)
        show_loot = mock.Mock()

        def find_snip(name):
            return (True, 1.0) if name == flow.SEARCH_SNIP else (False, 0.0)

        with mock.patch.object(flow.points, "for_snip", return_value="Next point"), \
             mock.patch.object(flow.detect, "find_snip", side_effect=find_snip), \
             mock.patch.object(flow.device, "look", side_effect=lambda *a, **k: contextlib.nullcontext()), \
             mock.patch.object(flow, "checkpoint", return_value=False), \
             mock.patch.object(flow, "sleep"), \
             mock.patch.object(flow.mouse, "zoom_out") as zoom_out, \
             mock.patch.object(flow.verify, "click", return_value=True) as click_next, \
             mock.patch.object(flow.history, "base_seen") as base_seen, \
             mock.patch.object(flow.log, "log"):
            result = flow.run_search(threading.Event(), None, {"gold": 1, "elixir": 0, "dark": 0},
                                     "any", read_loot, show_loot, skip_first_base=True)

        self.assertEqual(result, values)
        click_next.assert_called_once()
        self.assertEqual(base_seen.call_count, 2)  # skipped base + accepted base
        self.assertEqual(read_loot.call_count, 2)  # two stable frames on the accepted base
        zoom_out.assert_called_once()              # skipped base is not scanned or zoomed

    def test_event_replay_deploys_leftovers_after_recording(self):
        attack = {"events": [{"t": 0.0}], "name": "test", "duration": 1.0,
                  "recordings": ["one"], "active_recording": "one", "count": 1}
        order = []
        with mock.patch.object(flow.attacks, "choose"), \
             mock.patch.object(flow.attacks, "load", return_value=attack), \
             mock.patch.object(flow.replay, "play", side_effect=lambda *a, **k: order.append("replay")), \
             mock.patch.object(flow.leftovers, "deploy", side_effect=lambda *a, **k: order.append("leftovers")), \
             mock.patch.object(flow.log, "log"):
            result = flow.run_attack(threading.Event(), None, "folder", event_extra_troops=True)

        self.assertTrue(result)
        self.assertEqual(order, ["replay", "leftovers"])

    def test_normal_replay_does_not_run_event_leftovers(self):
        attack = {"events": [{"t": 0.0}], "name": "test", "duration": 1.0,
                  "recordings": ["one"], "active_recording": "one", "count": 1}
        with mock.patch.object(flow.attacks, "choose"), \
             mock.patch.object(flow.attacks, "load", return_value=attack), \
             mock.patch.object(flow.replay, "play"), \
             mock.patch.object(flow.leftovers, "deploy") as deploy, \
             mock.patch.object(flow.log, "log"):
            result = flow.run_attack(threading.Event(), None, "folder", event_extra_troops=False)

        self.assertTrue(result)
        deploy.assert_not_called()


class StallTimeoutAndRecorderCleanupTests(unittest.TestCase):
    def test_stalled_battle_seconds_default_and_clamping(self):
        with mock.patch.object(flow.config, "get", return_value=None):
            self.assertEqual(flow._stalled_battle_seconds(), 12.0)
        with mock.patch.object(flow.config, "get", return_value=15):
            self.assertEqual(flow._stalled_battle_seconds(), 15.0)
        with mock.patch.object(flow.config, "get", return_value=2):
            self.assertEqual(flow._stalled_battle_seconds(), 5.0)
        with mock.patch.object(flow.config, "get", return_value=300):
            self.assertEqual(flow._stalled_battle_seconds(), 120.0)
        with mock.patch.object(flow.config, "get", return_value="bad"):
            self.assertEqual(flow._stalled_battle_seconds(), 12.0)

    def test_cleanup_old_recordings_keeps_only_newest_files(self):
        import os
        import tempfile
        from macroribai import recorder

        with tempfile.TemporaryDirectory() as tmp:
            created = []
            for idx in range(14):
                ext = ".mp4" if idx % 2 else ".avi"
                path = os.path.join(tmp, f"macroribai_20261114_{idx:06d}{ext}")
                with open(path, "wb") as fh:
                    fh.write(b"x")
                os.utime(path, (1_700_000_000 + idx, 1_700_000_000 + idx))
                created.append(os.path.basename(path))
            unrelated = os.path.join(tmp, "keep_me.txt")
            with open(unrelated, "w", encoding="utf-8") as fh:
                fh.write("ok")

            removed = recorder.cleanup_old_recordings(folder=tmp, keep=10)

            self.assertEqual(removed, 4)
            remaining = sorted(os.listdir(tmp))
            self.assertEqual(remaining, sorted(created[-10:] + ["keep_me.txt"]))


if __name__ == "__main__":
    unittest.main()
