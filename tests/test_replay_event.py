import threading
import unittest
from unittest import mock

from macroribai import replay


BAR = {"troop_bar": {"images": [{"rel": [0.10, 0.80, 0.66, 0.18]}]}}


class EventReplayTests(unittest.TestCase):
    def test_event_keeps_slot_one_and_shifts_old_slot_two_siege_to_slot_three(self):
        step = 0.66 / 11
        events = [
            {"time": 0.0, "rx": 0.10 + step * 0.5, "ry": 0.85, "button": "left", "pressed": True},
            {"time": 0.1, "rx": 0.10 + step * 1.5, "ry": 0.85, "button": "left", "pressed": True},
            {"time": 0.2, "rx": 0.50, "ry": 0.40, "button": "left", "pressed": True},
        ]
        with mock.patch.object(replay.snips, "load_all", return_value=BAR):
            mapped = replay.map_event_troop_slots(events, enabled=True)
            selected = replay.recorded_troop_selections(events, event_slots=True)

        self.assertAlmostEqual(mapped[0]["rx"], events[0]["rx"])
        self.assertAlmostEqual(mapped[1]["rx"], events[1]["rx"] + step)
        self.assertAlmostEqual(mapped[2]["rx"], events[2]["rx"])
        self.assertEqual([(x["old_slot"], x["new_slot"]) for x in selected], [(1, 1), (2, 3)])

    def test_adb_replays_raw_down_and_up_without_generated_taps(self):
        step = 0.66 / 11
        events = [
            {"time": 0.0, "rx": 0.10 + step * 1.5, "ry": 0.85, "button": "left", "pressed": True},
            {"time": 0.0, "rx": 0.10 + step * 1.5, "ry": 0.85, "button": "left", "pressed": False},
        ]
        with mock.patch.object(replay.snips, "load_all", return_value=BAR), \
             mock.patch.object(replay.config, "get", return_value=[0, 0, 1000, 1000]), \
             mock.patch.object(replay.device, "on", return_value=True), \
             mock.patch.object(replay.device, "release_all"), \
             mock.patch.object(replay.device, "touch_down") as down, \
             mock.patch.object(replay.device, "touch_up") as up, \
             mock.patch.object(replay.device, "tap") as tap, \
             mock.patch.object(replay.device, "tap_path") as tap_path, \
             mock.patch.object(replay, "LEAD_IN", 0), \
             mock.patch.object(replay, "emergency_pressed", return_value=False), \
             mock.patch.object(replay.log, "log"):
            replay.play(events, threading.Event(), event_slots=True)

        down.assert_called_once()
        self.assertGreaterEqual(up.call_count, 1)
        tap.assert_not_called()
        tap_path.assert_not_called()
        self.assertEqual(down.call_args.args[0], int((events[0]["rx"] + step) * 1000))


if __name__ == "__main__":
    unittest.main()
