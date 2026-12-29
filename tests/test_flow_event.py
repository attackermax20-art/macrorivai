import contextlib
import threading
import unittest
from unittest import mock

from macroribai.bot import flow


class EventSearchFlowTests(unittest.TestCase):
    def test_start_sequence_reports_active_battle_directly_after_home_attack(self):
        report = mock.Mock()
        with mock.patch.object(flow.points, "for_snip", return_value="attack"), \
             mock.patch.object(flow, "_wait_home_or_chest", return_value=(True, 0.98)), \
             mock.patch.object(flow, "dismiss_popups", return_value=[]), \
             mock.patch.object(flow, "checkpoint", return_value=False), \
             mock.patch.object(flow.treasure, "ready", return_value=False), \
             mock.patch.object(flow.verify, "click", return_value=True) as click, \
             mock.patch.object(flow.detect, "find_snip", side_effect=lambda snip: (snip == "surrender", 0.94)), \
             mock.patch.object(flow.device, "look", return_value=contextlib.nullcontext()) as look, \
             mock.patch.object(flow.mouse, "zoom_out"), mock.patch.object(flow, "sleep"), \
             mock.patch.object(flow.time, "sleep"), mock.patch.object(flow.log, "log"):
            self.assertFalse(flow.run_start_sequence(threading.Event(), on_problem=report))
        click.assert_called_once()
        self.assertEqual(look.call_args_list, [mock.call(fresh=True)] * 2)
        report.assert_called_once_with("unexpected_battle_transition",
                                       detail="Home village → Attack → In battle. Expected Find a Match.")

    def test_normal_matchmaking_ignores_one_bad_battle_frame_and_search_markers(self):
        report = mock.Mock()
        for observed in [("surrender",), ("surrender", flow.SEARCH_SNIP), ("end_battle",)]:
            with self.subTest(observed=observed):
                frames = iter([observed, ("Find_a_Match",), ("confirm_attack",)])
                current = ()

                @contextlib.contextmanager
                def frame(**_):
                    nonlocal current
                    current = next(frames)
                    yield

                with mock.patch.object(flow.points, "for_snip", return_value="pt"), \
                     mock.patch.object(flow, "_wait_home_or_chest", return_value=(True, 0.98)), \
                     mock.patch.object(flow, "dismiss_popups", return_value=[]), \
                     mock.patch.object(flow, "checkpoint", return_value=False), \
                     mock.patch.object(flow.treasure, "ready", return_value=False), \
                     mock.patch.object(flow.verify, "click", return_value=True) as click, \
                     mock.patch.object(flow.detect, "find_snip", side_effect=lambda snip: (snip in current, 0.95)), \
                     mock.patch.object(flow.device, "look", side_effect=frame), \
                     mock.patch.object(flow.mouse, "zoom_out"), mock.patch.object(flow, "sleep"), \
                     mock.patch.object(flow.time, "sleep"), mock.patch.object(flow.log, "log"):
                    self.assertTrue(flow.run_start_sequence(threading.Event(), on_problem=report))
                self.assertEqual(click.call_count, 3)
        report.assert_not_called()

    def test_battle_end_waits_for_leftover_deployment(self):
        with mock.patch.object(flow.leftovers, "is_deploying", side_effect=[True, True, False]), \
             mock.patch.object(flow, "sleep") as sleep, \
             mock.patch.object(flow.log, "log"):
            flow._wait_for_leftovers(threading.Event())

        self.assertEqual(sleep.call_count, 2)

    def test_run_search_skips_zoom_on_rejected_bases_and_zooms_once_on_target_found(self):
        low = {"gold": 50, "elixir": 50, "dark": 0}
        target = {"gold": 500, "elixir": 500, "dark": 10}
        # Two identical reads per base (stability check)
        reads = [low, low, target, target]
        events = []

        def find_snip(name):
            return (True, 1.0) if name == flow.SEARCH_SNIP else (False, 0.0)

        with mock.patch.object(flow.points, "for_snip", return_value="Next point"), \
             mock.patch.object(flow.detect, "find_snip", side_effect=find_snip), \
             mock.patch.object(flow.device, "look", side_effect=lambda *a, **k: contextlib.nullcontext()), \
             mock.patch.object(flow, "checkpoint", return_value=False), \
             mock.patch.object(flow, "sleep"), \
             mock.patch.object(flow.verify, "click", return_value=True) as click_next, \
             mock.patch.object(flow.mouse, "zoom_out", side_effect=lambda *_a, **_k: events.append("zoom")), \
             mock.patch.object(flow.history, "base_seen"), \
             mock.patch.object(flow.log, "log"):
            result = flow.run_search(
                threading.Event(),
                None,
                {"gold": 400, "elixir": 400, "dark": 0},
                "all",
                lambda **_k: reads.pop(0),
                mock.Mock(),
            )

        self.assertEqual(result, target)
        click_next.assert_called_once()
        self.assertEqual(events, ["zoom"])  # only zoomed once after Target found!

    def test_run_search_accepts_changed_confident_base_on_first_read_and_requires_two_for_ocr_fallback(self):
        from macroribai import loot as loot_mod

        reads = [
            ({"gold": 50, "elixir": 50, "dark": 0}, True, ()),
            ({"gold": 50, "elixir": 50, "dark": 0}, True, ()),
            ({"gold": 60, "elixir": 60, "dark": 10}, True, ()),
            ({"gold": 70, "elixir": 70, "dark": 20}, False, ("dark",)),
            ({"gold": 70, "elixir": 70, "dark": 20}, False, ("dark",)),
        ]
        idx = [0]

        def fake_read_loot(**_k):
            vals, confident, ocr_rows = reads[idx[0]]
            idx[0] += 1
            loot_mod.read_seq += 1
            loot_mod.last_meta = {"ocr_rows": ocr_rows, "all_confident": confident}
            return vals

        with mock.patch.object(flow.points, "for_snip", return_value="Next point"), \
             mock.patch.object(flow.detect, "find_snip", return_value=(True, 1.0)), \
             mock.patch.object(flow.device, "look", side_effect=lambda *a, **k: contextlib.nullcontext()), \
             mock.patch.object(flow, "checkpoint", return_value=False), \
             mock.patch.object(flow, "sleep"), \
             mock.patch.object(flow.verify, "click", return_value=True) as click_next, \
             mock.patch.object(flow.mouse, "zoom_out") as zoom_out, \
             mock.patch.object(flow.history, "base_seen"), \
             mock.patch.object(flow.log, "log") as log_fn:
            result = flow.run_search(
                threading.Event(),
                None,
                {"gold": 65, "elixir": 65, "dark": 0},
                "all",
                fake_read_loot,
                mock.Mock(),
            )

        self.assertEqual(result, {"gold": 70, "elixir": 70, "dark": 20})
        # Base 1 (last is None): 2 reads; Base 2 (changed + confident): 1 read; Base 3 (OCR fallback): 2 reads
        self.assertEqual(idx[0], 5)
        self.assertEqual(click_next.call_count, 2)
        zoom_out.assert_called_once()
        self.assertTrue(any("[OCR: dark]" in c.args[0] for c in log_fn.call_args_list))

    def test_end_battle_exits_immediately_when_return_home_appears_before_surrender(self):
        with mock.patch.object(flow, "wait_any", return_value=(flow.RETURN_SNIP, 0.96)) as wait_any, \
             mock.patch.object(flow, "_go_home", return_value=True) as go_home, \
             mock.patch.object(flow.verify, "click") as click_btn, \
             mock.patch.object(flow.log, "log"):
            ok = flow._end_battle_and_go_home(threading.Event(), None)

        self.assertTrue(ok)
        wait_any.assert_called_once()
        self.assertIn(flow.RETURN_SNIP, wait_any.call_args.args[0])
        click_btn.assert_not_called()
        go_home.assert_called_once()

    def test_run_search_filters_and_displays_only_nonzero_wanted_resources(self):
        captured_keys = []
        show_loot = mock.Mock()

        def dark_only_read(keys=None):
            captured_keys.append(keys)
            return {"dark": 6000}

        with mock.patch.object(flow.points, "for_snip", return_value="Next point"), \
             mock.patch.object(flow.detect, "find_snip", return_value=(True, 1.0)), \
             mock.patch.object(flow.device, "look", side_effect=lambda *a, **k: contextlib.nullcontext()), \
             mock.patch.object(flow, "checkpoint", return_value=False), \
             mock.patch.object(flow, "sleep"), \
             mock.patch.object(flow.mouse, "zoom_out"), \
             mock.patch.object(flow.history, "base_seen"), \
             mock.patch.object(flow.log, "log") as log_fn:
            result = flow.run_search(
                threading.Event(),
                None,
                {"gold": 0, "elixir": 0, "dark": 5000},
                "all",
                dark_only_read,
                show_loot,
            )

        self.assertEqual(result, {"dark": 6000})
        self.assertEqual(captured_keys, [("dark",), ("dark",)])
        show_loot.assert_called_once_with({"dark": 6000})
        base_logs = [c.args[0] for c in log_fn.call_args_list if c.args[0].startswith("Base 1:")]
        self.assertEqual(len(base_logs), 1)
        self.assertEqual(base_logs[0], "Base 1: D 6,000")

    def test_read_loot_skips_unwanted_resource_rows(self):
        import numpy as np
        from macroribai import loot as loot_mod

        bgr = np.zeros((90, 120, 3), dtype=np.uint8)
        calls = []
        with mock.patch.object(loot_mod, "_digit_mask", side_effect=lambda c: (calls.append(c), (c[:, :, 0], (15, 20)))[1]), \
             mock.patch.object(loot_mod, "_number_from_mask_with_source", return_value=(1234, False)):
            dark_only = loot_mod.read_loot(bgr, keys=("dark",))
            calls_ge = []
            with mock.patch.object(loot_mod, "_digit_mask", side_effect=lambda c: (calls_ge.append(c), (c[:, :, 0], (15, 20)))[1]):
                ge_only = loot_mod.read_loot(bgr, keys=("gold", "elixir"))

        self.assertEqual(dark_only, {"dark": 1234})
        self.assertEqual(len(calls), 1)
        self.assertEqual(ge_only, {"gold": 1234, "elixir": 1234})
        self.assertEqual(len(calls_ge), 2)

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

    def test_event_replay_deploys_bonus_troops_via_smart_deploy_after_recording(self):
        attack = {"events": [{"t": 0.0}], "name": "test", "duration": 1.0,
                  "recordings": ["one"], "active_recording": "one", "count": 1}
        order = []
        with mock.patch.object(flow.attacks, "choose"), \
             mock.patch.object(flow.attacks, "load", return_value=attack), \
             mock.patch.object(flow.replay, "play", side_effect=lambda *a, **k: order.append("replay")), \
             mock.patch.object(flow.smart_attack, "deploy_event_troops",
                               side_effect=lambda *a, **k: order.append("smart_event")), \
             mock.patch.object(flow.log, "log"):
            result = flow.run_attack(threading.Event(), None, "folder", event_extra_troops=True)

        self.assertTrue(result)
        self.assertEqual(order, ["replay", "smart_event"])

    def test_normal_replay_does_not_run_event_troop_deploy(self):
        attack = {"events": [{"t": 0.0}], "name": "test", "duration": 1.0,
                  "recordings": ["one"], "active_recording": "one", "count": 1}
        with mock.patch.object(flow.attacks, "choose"), \
             mock.patch.object(flow.attacks, "load", return_value=attack), \
             mock.patch.object(flow.replay, "play"), \
             mock.patch.object(flow.smart_attack, "deploy_event_troops") as deploy, \
             mock.patch.object(flow.log, "log"):
            result = flow.run_attack(threading.Event(), None, "folder", event_extra_troops=False)

        self.assertTrue(result)
        deploy.assert_not_called()

    def test_smart_deploy_event_troops_deploys_remaining_units_with_retry_only(self):
        from macroribai import smart_attack

        troop = {"slot": 1, "box": (180, 900, 80, 120), "center": (220, 960), "count": 12}
        hero = {"slot": 2, "box": (270, 900, 80, 120), "center": (310, 960), "count": 0}
        spell = {"slot": 6, "box": (600, 900, 80, 120), "center": (640, 960), "count": 4}
        bar_first = {"troops": [troop], "siege": None, "heroes": [hero], "spells": [spell], "raw": [troop, hero, spell]}
        bar_retry = {"troops": [{**troop, "count": 2}], "siege": None, "heroes": [hero], "spells": [spell],
                     "raw": [{**troop, "count": 2}, hero, spell]}
        bar_empty = {"troops": [], "siege": None, "heroes": [hero], "spells": [spell], "raw": [hero, spell]}

        calls = []
        with mock.patch.object(smart_attack, "classify_bar", side_effect=[bar_first, bar_retry, bar_empty]), \
             mock.patch.object(smart_attack, "perimeter_points", return_value=[(100, 200), (800, 200)]), \
             mock.patch.object(smart_attack, "safe_fallback_points", return_value=[(50, 50)]), \
             mock.patch.object(smart_attack, "filter_safe_points", return_value=[(100, 200), (800, 200)]), \
             mock.patch.object(smart_attack, "deploy_card_units", side_effect=lambda card, *a, **kw: calls.append((card["count"], kw))), \
             mock.patch.object(smart_attack.time, "sleep"), \
             mock.patch.object(smart_attack.log, "log"):
            deployed = smart_attack.deploy_event_troops()

        self.assertEqual(deployed, 12)
        self.assertEqual(len(calls), 2)
        self.assertEqual(calls[0][0], 12)
        self.assertEqual(calls[1][0], 2)
        self.assertIs(calls[1][1].get("use_multi_touch"), False)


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


class SmartAttackPerimeterAndRetryTests(unittest.TestCase):
    def test_perimeter_and_fallback_points_stay_outside_base_red_zone(self):
        from macroribai import smart_attack

        region = (0, 0, 1000, 1000)

        def is_outside_diamond(rx, ry):
            return smart_attack._is_in_outer_grass_ring(rx, ry)

        for style in ("surround", "two_sides", "one_side"):
            pts = smart_attack.perimeter_points(style=style, region=region)
            self.assertTrue(pts)
            for x, y in pts:
                rx, ry = x / 1000.0, y / 1000.0
                self.assertTrue(
                    is_outside_diamond(rx, ry),
                    f"{style} generated unsafe point inside red diamond ({rx:.3f}, {ry:.3f})",
                )

        surround_pts = smart_attack.perimeter_points(style="surround", region=region)
        rel_pts = [(x / 1000.0, y / 1000.0) for x, y in surround_pts]
        self.assertTrue(any(rx < 0.505 and ry < 0.495 for rx, ry in rel_pts), "missing top-left quadrant")
        self.assertTrue(any(rx > 0.505 and ry < 0.495 for rx, ry in rel_pts), "missing top-right quadrant")
        self.assertTrue(any(rx > 0.505 and ry > 0.495 for rx, ry in rel_pts), "missing bottom-right quadrant")
        self.assertTrue(any(rx < 0.505 and ry > 0.495 for rx, ry in rel_pts), "missing bottom-left quadrant")

        safe_pts = smart_attack.safe_fallback_points(region=region)
        self.assertTrue(safe_pts)
        for x, y in safe_pts:
            rx, ry = x / 1000.0, y / 1000.0
            self.assertTrue(
                is_outside_diamond(rx, ry),
                f"fallback generated unsafe point inside red diamond ({rx:.3f}, {ry:.3f})",
            )

        with mock.patch.object(smart_attack.leftovers, "path_screen", return_value=None):
            for retry in range(3):
                _label, retry_pts = smart_attack._retry_points_for_pass(retry, region=region)
                self.assertTrue(retry_pts)
                for x, y in retry_pts:
                    rx, ry = x / 1000.0, y / 1000.0
                    self.assertTrue(
                        is_outside_diamond(rx, ry),
                        f"retry {retry} generated unsafe point ({rx:.3f}, {ry:.3f})",
                    )

    def test_run_retries_remaining_troops_on_safe_fallback_points(self):
        from macroribai import smart_attack

        troop_initial = {"slot": 0, "box": (10, 800, 60, 80), "center": (40, 840), "count": 10}
        troop_leftover = {"slot": 0, "box": (10, 800, 60, 80), "center": (40, 840), "count": 4}
        hero_card = {"slot": 2, "box": (150, 800, 60, 80), "center": (180, 840), "count": None}

        initial = {"troops": [troop_initial], "siege": None, "heroes": [hero_card], "spells": [], "raw": []}
        remaining = {"troops": [troop_leftover], "siege": None, "heroes": [], "spells": [], "raw": []}
        empty = {"troops": [], "siege": None, "heroes": [], "spells": [], "raw": []}

        with mock.patch.object(smart_attack.config, "get", return_value=(0, 0, 1000, 1000)), \
             mock.patch.object(smart_attack, "classify_bar", side_effect=[initial, remaining, empty]) as classify, \
             mock.patch.object(smart_attack, "deploy_card_units") as deploy, \
             mock.patch.object(smart_attack, "_tap") as tap, \
             mock.patch.object(smart_attack.time, "sleep"), \
             mock.patch.object(smart_attack.log, "log"):
            ok = smart_attack.run(threading.Event(), None, preset_name=smart_attack.SMART_SURROUND)

        self.assertTrue(ok)
        self.assertEqual(classify.call_count, 3)
        self.assertEqual(deploy.call_count, 2)
        self.assertEqual(deploy.call_args_list[0].args[0]["count"], 10)
        self.assertEqual(deploy.call_args_list[1].args[0]["count"], 4)
        self.assertEqual(deploy.call_args_list[1].args[1], smart_attack.safe_fallback_points(region=(0, 0, 1000, 1000)))
        self.assertIs(deploy.call_args_list[1].kwargs.get("use_multi_touch"), False)
        hero_taps = [c.args[0] for c in tap.call_args_list if c.args[0] == hero_card["center"]]
        self.assertEqual(len(hero_taps), 2)

    def test_smart_presets_has_single_surround_option(self):
        from macroribai import smart_attack

        self.assertEqual(smart_attack.SMART_PRESETS, (smart_attack.SMART_SURROUND,))
        self.assertTrue(smart_attack.is_smart_attack(smart_attack.SMART_SURROUND))
        self.assertTrue(smart_attack.is_smart_attack(smart_attack.SMART_FUNNEL))

    def test_filter_safe_points_avoids_red_tint_and_nudges_outward(self):
        import numpy as np
        from macroribai import smart_attack

        img = np.full((1000, 1000, 3), (60, 160, 80), dtype=np.uint8)
        img[590:610, 190:210] = (30, 30, 220)

        res = smart_attack.filter_safe_points(
            [(200, 600), (100, 500)],
            region=(0, 0, 1000, 1000),
            frame_bgr=img,
        )

        self.assertIn((100, 500), res)
        self.assertNotIn((200, 600), res)
        self.assertEqual(len(res), 2)

    def test_deploy_card_units_uses_two_finger_bursts_and_random_spots(self):
        from macroribai import smart_attack

        card = {"center": (40, 840), "count": 7}
        pts = [(100, 100), (200, 200), (300, 300), (400, 400), (500, 500)]

        with mock.patch.object(smart_attack.device, "on", return_value=True), \
             mock.patch.object(smart_attack.device, "tap"), \
             mock.patch.object(smart_attack.device, "multi_tap") as multi_tap, \
             mock.patch.object(smart_attack.device, "tap_path") as tap_path, \
             mock.patch.object(smart_attack.time, "sleep"):
            smart_attack.deploy_card_units(card, pts, lambda: None, filter_red=False)

        self.assertEqual([len(c.args[0]) for c in multi_tap.call_args_list], [2, 2, 2])
        self.assertEqual([len(c.args[0]) for c in tap_path.call_args_list], [1])

        with mock.patch.object(smart_attack.device, "on", return_value=True), \
             mock.patch.object(smart_attack.device, "tap"), \
             mock.patch.object(smart_attack.device, "multi_tap") as multi_tap, \
             mock.patch.object(smart_attack.device, "tap_path") as tap_path, \
             mock.patch.object(smart_attack.time, "sleep"):
            smart_attack.deploy_card_units(card, pts, lambda: None, filter_red=False, use_multi_touch=False)

        multi_tap.assert_not_called()
        self.assertEqual([len(c.args[0]) for c in tap_path.call_args_list], [2, 2, 2, 1])

    def test_core_points_spreads_across_base_compartments(self):
        from macroribai import smart_attack

        pts = smart_attack.core_points(region=(0, 0, 1000, 1000))
        self.assertEqual(len(pts), 9)
        self.assertEqual(len(set(pts)), 9)
        cx, cy = pts[0]
        self.assertTrue(any(x < cx and y < cy for x, y in pts[1:]))
        self.assertTrue(any(x > cx and y < cy for x, y in pts[1:]))
        self.assertTrue(any(x > cx and y > cy for x, y in pts[1:]))
        self.assertTrue(any(x < cx and y > cy for x, y in pts[1:]))

    def test_classify_bar_places_card_center_above_bottom_toggle_arrows(self):
        import numpy as np
        from macroribai import smart_attack

        fake_bar = np.zeros((160, 800, 3), dtype=np.uint8)
        with mock.patch.object(smart_attack.leftovers, "card_boxes_from_image", return_value=[(100, 800, 120, 160)]), \
             mock.patch.object(smart_attack.leftovers, "counted_cards_from_image", return_value=[]):
            res = smart_attack.classify_bar(crop=fake_bar, screen_box=(0, 800, 800, 160))

        self.assertIsNotNone(res["siege"])
        cx, cy = res["siege"]["center"]
        self.assertEqual(cx, 100 + int(120 * 0.40))
        self.assertLessEqual(cy, 800 + int(160 * 0.40))
        self.assertLessEqual(cy, 960 - int(120 * 0.85))

    def test_classify_bar_skips_depleted_grey_troop_slot_before_remaining_troops(self):
        import numpy as np
        from macroribai import smart_attack

        fake_bar = np.full((160, 800, 3), 90, dtype=np.uint8)
        boxes = [
            (20, 800, 120, 160),
            (180, 800, 120, 160),
            (340, 800, 120, 160),
            (500, 800, 120, 160),
        ]
        # Slots 1, 2, 3 remain vibrant colored while slot 0 is exhausted greyscale (x0).
        for bx, _by, bw, bh in boxes[1:]:
            fake_bar[0:bh, bx:bx + bw] = (40, 180, 220)

        with mock.patch.object(smart_attack.leftovers, "card_boxes_from_image", return_value=boxes), \
             mock.patch.object(smart_attack.leftovers, "counted_cards_from_image", return_value=[]), \
             mock.patch.object(smart_attack.leftovers, "counts_for_boxes", return_value=[None, 5, None, 11]):
            res = smart_attack.classify_bar(crop=fake_bar, screen_box=(0, 800, 800, 160))

        self.assertEqual(len(res["troops"]), 1)
        self.assertEqual(res["troops"][0]["slot"], 1)
        self.assertEqual(res["troops"][0]["count"], 5)
        self.assertIsNotNone(res["siege"])
        self.assertEqual(res["siege"]["slot"], 2)
        self.assertEqual(len(res["spells"]), 1)
        self.assertEqual(res["spells"][0]["slot"], 3)
        self.assertEqual(res["spells"][0]["count"], 11)

    def test_run_retries_undeployed_uncounted_cards_in_phase_3b(self):
        from macroribai import smart_attack

        troop_initial = {"slot": 0, "box": (10, 800, 60, 80), "center": (40, 840), "count": 10}
        hero_card = {"slot": 2, "box": (200, 800, 60, 80), "center": (230, 840), "count": None, "undeployed": True}
        spell_card = {"slot": 4, "box": (500, 800, 60, 80), "center": (530, 840), "count": 4}

        initial = {
            "troops": [troop_initial],
            "siege": None,
            "heroes": [hero_card],
            "spells": [spell_card],
            "raw": [troop_initial, hero_card, spell_card],
        }
        remaining = {
            "troops": [],
            "siege": None,
            "heroes": [hero_card],
            "spells": [spell_card],
            "raw": [hero_card, spell_card],
        }
        empty_phase3b = {"troops": [], "siege": None, "heroes": [], "spells": [spell_card], "raw": [spell_card]}
        empty_post_spell = {"troops": [], "siege": None, "heroes": [], "spells": [], "raw": []}

        with mock.patch.object(smart_attack.config, "get", return_value=(0, 0, 1000, 1000)), \
             mock.patch.object(smart_attack, "classify_bar", side_effect=[initial, remaining, empty_phase3b, empty_post_spell]) as classify, \
             mock.patch.object(smart_attack, "filter_safe_points", side_effect=lambda pts, **kw: list(pts)), \
             mock.patch.object(smart_attack, "deploy_card_units") as deploy, \
             mock.patch.object(smart_attack, "_tap") as tap, \
             mock.patch.object(smart_attack.time, "sleep"), \
             mock.patch.object(smart_attack.log, "log") as log_fn:
            ok = smart_attack.run(threading.Event(), None, preset_name=smart_attack.SMART_SURROUND)

        self.assertTrue(ok)
        self.assertEqual(classify.call_count, 4)
        self.assertEqual(deploy.call_count, 1)
        hero_taps = [c.args[0] for c in tap.call_args_list if c.args[0] == hero_card["center"]]
        # Phase 3 deploy + Phase 3b undeployed retry + Phase 5 ability tap = 3 center taps
        self.assertEqual(len(hero_taps), 3)
        self.assertTrue(
            any("undeployed unit card(s) still active" in c.args[0] for c in log_fn.call_args_list),
            "expected Phase 3b undeployed uncounted retry log entry",
        )

    def test_deploy_card_units_extra_taps_adds_pass1_buffer(self):
        from macroribai import smart_attack

        pts = [(100, 100), (200, 200), (300, 300), (400, 400)]
        with mock.patch.object(smart_attack.device, "on", return_value=True), \
             mock.patch.object(smart_attack.device, "tap"), \
             mock.patch.object(smart_attack.device, "multi_tap") as multi_tap, \
             mock.patch.object(smart_attack.device, "tap_path") as tap_path, \
             mock.patch.object(smart_attack.time, "sleep"):
            smart_attack.deploy_card_units({"center": (40, 840), "count": 10}, pts, lambda: None, filter_red=False, extra_taps=2)
        total_sent = sum(len(c.args[0]) for c in multi_tap.call_args_list) + sum(len(c.args[0]) for c in tap_path.call_args_list)
        self.assertEqual(total_sent, 12)

        with mock.patch.object(smart_attack.device, "on", return_value=True), \
             mock.patch.object(smart_attack.device, "tap"), \
             mock.patch.object(smart_attack.device, "multi_tap") as multi_tap, \
             mock.patch.object(smart_attack.device, "tap_path") as tap_path, \
             mock.patch.object(smart_attack.time, "sleep"):
            smart_attack.deploy_card_units({"center": (40, 840), "count": 1}, pts, lambda: None, filter_red=False, extra_taps=2)
        total_one = sum(len(c.args[0]) for c in multi_tap.call_args_list) + sum(len(c.args[0]) for c in tap_path.call_args_list)
        self.assertEqual(total_one, 3)

    def test_card_visual_state_ignores_diffuse_grass_and_detects_neon_health_bar(self):
        import numpy as np
        from macroribai import smart_attack

        # Diffuse low-saturation green grass above card must not trigger has_health_bar
        grass_card = np.full((100, 70, 3), (70, 175, 110), dtype=np.uint8)
        grass_card[30:75, 10:60] = (50, 120, 220)
        is_colored, has_hb, _, _ = smart_attack._card_visual_state(grass_card)
        self.assertTrue(is_colored)
        self.assertFalse(has_hb)

        # Bright saturated neon-green HP bar across top rows must trigger has_health_bar
        grass_card[5:10, 10:60] = (20, 235, 30)
        is_colored2, has_hb2, _, _ = smart_attack._card_visual_state(grass_card)
        self.assertTrue(is_colored2)
        self.assertTrue(has_hb2)

    def test_retry_points_for_pass_zero_spreads_all_four_sides(self):
        from macroribai import smart_attack

        region = (0, 0, 1000, 1000)
        clustered = [(890, 540 + i * 3) for i in range(12)]
        with mock.patch.object(smart_attack.leftovers, "path_screen", return_value=clustered):
            label, pts = smart_attack._retry_points_for_pass(0, region=region)
        self.assertEqual(label, "all 4 safe outer sides")
        rel = [(x / 1000.0, y / 1000.0) for x, y in pts]
        self.assertTrue(any(rx < 0.500 and ry < 0.445 for rx, ry in rel))
        self.assertTrue(any(rx > 0.500 and ry < 0.445 for rx, ry in rel))
        self.assertTrue(any(rx > 0.500 and ry > 0.445 for rx, ry in rel))
        self.assertTrue(any(rx < 0.500 and ry > 0.445 for rx, ry in rel))

    def test_card_visual_state_detects_damaged_bar_and_siege_release_arrow(self):
        import numpy as np
        from macroribai import smart_attack

        # Damaged unit (<50% green HP bar inside dark track) must still count as deployed
        damaged = np.full((120, 80, 3), (40, 140, 210), dtype=np.uint8)
        damaged[6:14, 12:68] = (10, 10, 10)        # dark HP track border
        damaged[8:12, 14:26] = (20, 235, 30)       # ~21% remaining neon green HP
        is_col, has_hb, has_release, _ = smart_attack._card_visual_state(damaged)
        self.assertTrue(is_col)
        self.assertTrue(has_hb)
        self.assertFalse(has_release)

        # Deployed Siege card with green CC release arrow at bottom-right must count as deployed
        siege_deployed = np.full((120, 80, 3), (200, 160, 40), dtype=np.uint8)
        siege_deployed[72:102, 42:68] = (20, 235, 30)
        is_col2, has_hb2, has_release2, _ = smart_attack._card_visual_state(siege_deployed)
        self.assertTrue(is_col2)
        self.assertFalse(has_hb2)
        self.assertTrue(has_release2)

    def test_run_never_taps_deployed_siege_card_in_phase_3b_or_phase_5(self):
        from macroribai import smart_attack

        troop = {"slot": 0, "box": (10, 800, 60, 80), "center": (40, 840), "count": 10}
        siege = {"slot": 1, "box": (100, 800, 60, 80), "center": (130, 840), "count": None, "undeployed": True}
        hero = {"slot": 2, "box": (200, 800, 60, 80), "center": (230, 840), "count": None, "undeployed": True}

        initial = {"troops": [troop], "siege": siege, "heroes": [hero], "spells": [], "raw": [troop, siege, hero]}
        for shifted in (False, True):
            with self.subTest(shifted=shifted):
                # Even if both green signals are present, the release arrow
                # identifies Siege. A partial re-scan can also renumber cards.
                siege_done = dict(siege, slot=1 - shifted, undeployed=False, is_colored=True,
                                  has_health_bar=True, has_siege_release=True)
                hero_done = dict(hero, slot=2 - shifted, undeployed=False, is_colored=True,
                                 has_health_bar=True, has_siege_release=False)
                after = {"troops": [], "siege": siege_done, "heroes": [hero_done],
                         "spells": [], "raw": [siege_done, hero_done]}
                with mock.patch.object(smart_attack.config, "get", return_value=(0, 0, 1000, 1000)), \
                     mock.patch.object(smart_attack, "classify_bar", side_effect=[initial, after]), \
                     mock.patch.object(smart_attack, "filter_safe_points", side_effect=lambda pts, **kw: list(pts)), \
                     mock.patch.object(smart_attack, "deploy_card_units"), \
                     mock.patch.object(smart_attack, "_tap") as tap, \
                     mock.patch.object(smart_attack.time, "sleep"), \
                     mock.patch.object(smart_attack.log, "log"):
                    ok = smart_attack.run(threading.Event(), None, preset_name=smart_attack.SMART_SURROUND)

                self.assertTrue(ok)
                taps = [c.args[0] for c in tap.call_args_list]
                self.assertEqual(taps.count(siege["center"]), 1)
                self.assertEqual(taps.count(hero["center"]), 2)

    def test_phase_3b_never_drops_misclassified_spells_on_outer_perimeter(self):
        from macroribai import smart_attack

        troop = {"slot": 0, "box": (10, 800, 60, 80), "center": (40, 840), "count": 29}
        hero = {"slot": 2, "box": (200, 800, 60, 80), "center": (230, 840), "count": None, "undeployed": True}
        eq_spell = {"slot": 5, "box": (600, 800, 60, 80), "center": (630, 840), "count": 11}
        eq_misclassified = {"slot": 0, "box": (600, 800, 60, 80), "center": (630, 840), "count": 11}

        initial = {"troops": [troop], "siege": None, "heroes": [hero], "spells": [eq_spell], "raw": [troop, hero, eq_spell]}
        # Simulate Phase 3b where depleted grey troop/hero cards aren't detected so Earthquake lands in troops[]
        retry_misclassified = {"troops": [eq_misclassified], "siege": None, "heroes": [], "spells": [], "raw": [eq_misclassified]}
        empty_bar = {"troops": [], "siege": None, "heroes": [], "spells": [], "raw": []}

        deployed_cards = []
        cast_calls = []

        with mock.patch.object(smart_attack.config, "get", return_value=(0, 0, 1000, 1000)), \
             mock.patch.object(smart_attack, "classify_bar", side_effect=[initial, retry_misclassified, empty_bar]), \
             mock.patch.object(smart_attack, "filter_safe_points", side_effect=lambda pts, **kw: list(pts)), \
             mock.patch.object(smart_attack, "deploy_card_units", side_effect=lambda c, *_a, **_k: deployed_cards.append(c["center"])), \
             mock.patch.object(smart_attack, "_cast_spells", side_effect=lambda sp, pts, _chk: cast_calls.append((sp, pts))), \
             mock.patch.object(smart_attack, "_tap"), \
             mock.patch.object(smart_attack.time, "sleep"), \
             mock.patch.object(smart_attack.log, "log"):
            ok = smart_attack.run(threading.Event(), None, preset_name=smart_attack.SMART_SURROUND)

        self.assertTrue(ok)
        self.assertEqual(deployed_cards, [troop["center"]])
        self.assertEqual(len(cast_calls), 1)
        self.assertEqual(cast_calls[0][0], [eq_spell])

    def test_phase_3b_rejects_earthquake_spell_even_when_merged_with_adjacent_hero_box(self):
        from macroribai import smart_attack

        troop = {"slot": 0, "box": (20, 800, 100, 160), "center": (75, 857), "count": 40}
        siege = {"slot": 1, "box": (150, 800, 100, 160), "center": (205, 857), "count": None, "undeployed": True}
        heroes = [
            {"slot": 2 + i, "box": (280 + i * 120, 800, 100, 160), "center": (335 + i * 120, 857),
             "count": None, "undeployed": True}
            for i in range(4)
        ]
        eq_spell = {"slot": 6, "box": (790, 800, 100, 160), "center": (845, 857), "count": 11}
        eq_merged = {"slot": 1, "box": (680, 800, 190, 160), "center": (784, 857), "count": 11}

        initial = {
            "troops": [troop], "siege": siege, "heroes": heroes, "spells": [eq_spell],
            "raw": [troop, siege, *heroes, eq_spell],
        }
        retry_merged = {
            "troops": [eq_merged], "siege": None, "heroes": [], "spells": [],
            "raw": [eq_merged],
        }
        empty_bar = {"troops": [], "siege": None, "heroes": [], "spells": [], "raw": []}

        deployed_cards = []
        cast_calls = []

        with mock.patch.object(smart_attack.config, "get", return_value=(0, 0, 1920, 1080)), \
             mock.patch.object(smart_attack, "classify_bar", side_effect=[initial, retry_merged, empty_bar]), \
             mock.patch.object(smart_attack, "filter_safe_points", side_effect=lambda pts, **kw: list(pts)), \
             mock.patch.object(smart_attack, "deploy_card_units", side_effect=lambda c, *_a, **_k: deployed_cards.append(c["center"])), \
             mock.patch.object(smart_attack, "_cast_spells", side_effect=lambda sp, pts, _chk: cast_calls.append((sp, pts))), \
             mock.patch.object(smart_attack, "_tap"), \
             mock.patch.object(smart_attack.time, "sleep"), \
             mock.patch.object(smart_attack.log, "log"):
            ok = smart_attack.run(threading.Event(), None, preset_name=smart_attack.SMART_SURROUND)

        self.assertTrue(ok)
        self.assertEqual(deployed_cards, [troop["center"]])
        self.assertEqual(len(cast_calls), 1)
        self.assertEqual(cast_calls[0][0], [eq_spell])

    def test_classify_bar_does_not_keep_phase_zero_across_multi_slot_uncounted_hero_block(self):
        import numpy as np
        from macroribai import smart_attack

        fake_bar = np.zeros((160, 1200, 3), dtype=np.uint8)
        boxes = [(40 + i * 140, 800, 120, 160) for i in range(8)]
        counts = [None, None, None, None, None, None, 11, None]

        with mock.patch.object(smart_attack.leftovers, "card_boxes_from_image", return_value=boxes), \
             mock.patch.object(smart_attack.leftovers, "counted_cards_from_image", return_value=[]), \
             mock.patch.object(smart_attack.leftovers, "counts_for_boxes", return_value=counts):
            res = smart_attack.classify_bar(crop=fake_bar, screen_box=(0, 800, 1200, 160))

        self.assertEqual(res["troops"], [])
        self.assertEqual(len(res["spells"]), 1)
        self.assertEqual(res["spells"][0]["slot"], 6)
        self.assertEqual(res["spells"][0]["count"], 11)

    def test_filter_safe_points_falls_back_to_far_rim_on_max_red_zone_base(self):
        import numpy as np
        from macroribai import smart_attack

        # Simulate a full-map maxed-out red zone covering everything inside diamond <= 1.08
        img = np.full((1000, 1000, 3), (60, 160, 80), dtype=np.uint8)
        yy, xx = np.mgrid[0:1000, 0:1000]
        diamond = np.abs(xx / 1000.0 - 0.500) / 0.405 + np.abs(yy / 1000.0 - 0.445) / 0.490
        img[diamond <= 1.07] = (30, 30, 220)

        inner_pts = smart_attack.perimeter_points(region=(0, 0, 1000, 1000))
        res = smart_attack.filter_safe_points(inner_pts, region=(0, 0, 1000, 1000), frame_bgr=img)
        self.assertGreaterEqual(len(res), 8)
        # All returned points must land outside the simulated maxed red zone
        for px, py in res:
            self.assertFalse(
                smart_attack._has_red_tint(img[max(0, py - 6):py + 7, max(0, px - 6):px + 7]),
                f"point {(px, py)} landed inside red zone",
            )

    def test_filter_safe_points_excludes_hud_blind_spots_and_widens_red_margin(self):
        import numpy as np
        from macroribai import smart_attack

        img = np.full((1000, 1000, 3), (60, 160, 80), dtype=np.uint8)
        # Translucent/subtle red strip 8px from perimeter point (500, 680)
        img[669:674, 490:510] = (90, 95, 130)
        pts = smart_attack.perimeter_points(region=(0, 0, 1000, 1000))
        pts = list(pts) + [(200, 250), (850, 120), (500, 680)]

        res = smart_attack.filter_safe_points(pts, region=(0, 0, 1000, 1000), frame_bgr=img)
        self.assertNotIn((200, 250), res)
        self.assertNotIn((850, 120), res)
        self.assertNotIn((500, 680), res)
        for px, py in res:
            self.assertFalse(smart_attack._is_hud_occluded(px / 1000.0, py / 1000.0))

    def test_filter_safe_points_pushes_inside_green_point_past_shifted_red_border(self):
        import numpy as np
        from macroribai import smart_attack

        # Thin 4-px red border shifted +4% to the right, with green grass inside the ring.
        img = np.full((1000, 1000, 3), (60, 160, 80), dtype=np.uint8)
        yy, xx = np.mgrid[0:1000, 0:1000]
        shifted_d = np.abs(xx / 1000.0 - 0.540) / 0.405 + np.abs(yy / 1000.0 - 0.488) / 0.490
        img[(shifted_d >= 0.99) & (shifted_d <= 1.02)] = (35, 35, 225)

        pts = smart_attack.perimeter_points(region=(0, 0, 1000, 1000))
        res = smart_attack.filter_safe_points(pts, region=(0, 0, 1000, 1000), frame_bgr=img)
        # Right-side candidate near (913, 478) was inside shifted red diamond (d_shifted ≈ 0.94);
        # radial scan must project it strictly outside the shifted red border (x > 945).
        right_pts = [p for p in res if p[0] > 850 and 380 <= p[1] <= 560]
        self.assertTrue(right_pts)
        for px, py in right_pts:
            sd = abs(px / 1000.0 - 0.540) / 0.405 + abs(py / 1000.0 - 0.488) / 0.490
            self.assertGreater(sd, 1.02, f"trapped inside shifted red ring: {(px, py)} d={sd:.3f}")
        self.assertTrue(any(px > 955 for px, _py in right_pts), f"expected radial outward push past 955: {right_pts}")

    def test_deploy_numbered_troops_adds_buffer_for_31_unit_stack(self):
        from macroribai import smart_attack

        calls = []
        with mock.patch.object(smart_attack, "deploy_card_units", side_effect=lambda c, p, ch, **kw: (calls.append(kw["extra_taps"]), list(p))[1]), \
             mock.patch.object(smart_attack.time, "sleep"):
            smart_attack._deploy_numbered_troops([{"slot": 0, "count": 31}], [(100, 100)], None, lambda: None)

        self.assertEqual(calls, [7])

    def test_select_first_card_and_override_pts_for_calibration(self):
        from macroribai import smart_attack

        troop = {"slot": 0, "box": (10, 800, 60, 80), "center": (45, 840), "count": 10}
        with mock.patch.object(smart_attack, "classify_bar", return_value={"troops": [troop], "siege": None, "heroes": [], "spells": [], "raw": [troop]}), \
             mock.patch.object(smart_attack, "_tap") as tap, \
             mock.patch.object(smart_attack.time, "sleep"):
            ok = smart_attack.select_first_card_for_red_line(wait=0.2)
        self.assertTrue(ok)
        tap.assert_called_once_with((45, 840), hold=0.05)

        used = []
        with mock.patch.object(smart_attack.config, "get", return_value=(0, 0, 1000, 1000)), \
             mock.patch.object(smart_attack, "classify_bar", side_effect=[
                 {"troops": [troop], "siege": None, "heroes": [], "spells": [], "raw": [troop]},
                 {"troops": [], "siege": None, "heroes": [], "spells": [], "raw": []},
             ]), \
             mock.patch.object(smart_attack, "_deploy_numbered_troops", side_effect=lambda t, p, vp, c: (used.append((p, vp)), vp)[1]), \
             mock.patch.object(smart_attack.time, "sleep"), \
             mock.patch.object(smart_attack.log, "log"):
            ok = smart_attack.run(threading.Event(), None, override_pts=[(111, 222), (333, 444)])
        self.assertTrue(ok)
        self.assertEqual(used, [([(111, 222), (333, 444)], [(111, 222), (333, 444)])])

    def test_run_loop_calibration_hook_runs_before_attack_and_stops_at_max_rounds(self):
        stop = threading.Event()
        seen = []
        custom = [(120, 220), (880, 220)]

        def fake_before(idx):
            seen.append(idx)
            return custom

        with mock.patch.object(flow.licensing, "runtime_guard"), \
             mock.patch.object(flow, "_ensure_game_open"), \
             mock.patch.object(flow, "detect_stage", side_effect=["search", "search"]), \
             mock.patch.object(flow, "run_search", return_value={"gold": 900, "elixir": 900}), \
             mock.patch.object(flow, "run_attack", return_value=True) as atk_mock, \
             mock.patch.object(flow, "run_battle", return_value=True), \
             mock.patch.object(flow.history, "attack"), \
             mock.patch.object(flow.stats, "attack_done"), \
             mock.patch.object(flow.log, "log"):
            flow.run_loop(
                stop, None, {"gold": 800, "elixir": 800, "dark": 0}, "all",
                smart_attack_name := "⚡ Smart Auto Deploy (4-Sides Surround)", None,
                mock.Mock(), mock.Mock(), mock.Mock(),
                before_attack=fake_before, max_rounds=2,
            )

        self.assertEqual(seen, [1, 2])
        self.assertTrue(stop.is_set())
        self.assertEqual(atk_mock.call_count, 2)
        self.assertEqual(atk_mock.call_args_list[0].kwargs["override_pts"], custom)

    def test_run_loop_calibration_skip_attack_ends_battle_home_and_searches_next(self):
        stop = threading.Event()
        seen = []

        def fake_before(idx):
            seen.append(idx)
            return flow.SKIP_ATTACK

        with mock.patch.object(flow.licensing, "runtime_guard"), \
             mock.patch.object(flow, "_ensure_game_open"), \
             mock.patch.object(flow, "detect_stage", side_effect=["search", "home"]), \
             mock.patch.object(flow, "run_start_sequence", return_value=True) as start_mock, \
             mock.patch.object(flow, "run_search", return_value={"gold": 900, "elixir": 900}), \
             mock.patch.object(flow, "wait_any", return_value=("end_battle", 0.99)), \
             mock.patch.object(flow, "_click_detected", return_value=True) as click_mock, \
             mock.patch.object(flow.detect, "find_first", return_value=(flow.HOME_SNIP, 0.99)), \
             mock.patch.object(flow, "run_attack", side_effect=AssertionError("must not deploy troops")), \
             mock.patch.object(flow, "run_battle", side_effect=AssertionError("must not wait for battle")), \
             mock.patch.object(flow.history, "attack") as hist_mock, \
             mock.patch.object(flow.stats, "attack_done") as stats_mock, \
             mock.patch.object(flow.log, "log"):
            flow.run_loop(
                stop, None, {"gold": 800, "elixir": 800, "dark": 0}, "all",
                "⚡ Smart Auto Deploy (4-Sides Surround)", None,
                mock.Mock(), mock.Mock(), mock.Mock(),
                before_attack=fake_before, max_rounds=2,
            )

        self.assertEqual(seen, [1, 2])
        self.assertTrue(stop.is_set())
        self.assertEqual(click_mock.call_count, 2)
        self.assertEqual(click_mock.call_args_list[0].args[0], "end_battle")
        self.assertEqual(start_mock.call_count, 1)
        hist_mock.assert_not_called()
        stats_mock.assert_not_called()

    def test_calibration_overlay_save_delivers_points_before_on_close(self):
        import tkinter as tk
        from PIL import Image
        from macroribai.ui import snip

        root = tk.Tk()
        root.withdraw()
        desk = Image.new("RGB", (640, 480), (0, 0, 0))
        state = {"pts": None, "cancelled": False}

        def on_done(pts):
            state["pts"] = list(pts)

        def on_close():
            if state["pts"] is None:
                state["cancelled"] = True

        try:
            with mock.patch.object(snip.ImageGrab, "grab", return_value=desk):
                ov = snip.CalibrationOverlay(root, (10, 10, 300, 200), on_done, on_close=on_close)
                ov.points = [(50, 60), (200, 120)]
                ov._save()
        finally:
            root.destroy()

        self.assertFalse(state["cancelled"])
        self.assertEqual(state["pts"], [(50, 60), (200, 120)])

    def test_card_boxes_from_image_finds_cards_next_to_partial_dashed_slot(self):
        import numpy as np
        from macroribai import leftovers

        # Build a 1080p-width troop bar with a partial empty slot at x=10..150 and a solid-bottom card at x=156..296
        bar = np.zeros((160, 1650, 3), dtype=np.uint8)
        # Slot 0: dashed bottom (fails 0.68 solid check), strong side borders
        bar[10:150, 10:150] = (90, 90, 90)
        bar[145:159, 20:40] = (200, 200, 200)
        bar[10:150, 150:154] = (220, 220, 220)
        # Card 1: solid bottom + side borders at x=156..296
        bar[10:150, 156:296] = (180, 90, 200)
        bar[152:157, 156:296] = (230, 230, 230)
        bar[10:158, 156:160] = (230, 230, 230)
        bar[10:158, 293:297] = (230, 230, 230)

        boxes = leftovers.card_boxes_from_image(bar, (0, 0, 1650, 160))
        self.assertTrue(any(bx >= 145 and bx <= 165 for bx, _by, _bw, _bh in boxes))

    def test_has_x_prefix_rejects_hero_artifact_and_classify_bar_pads_top(self):
        import numpy as np
        from macroribai import smart_attack

        # Textured Hero card artwork with a bare white vertical stripe (no black-outlined 'x' prefix)
        rng = np.random.default_rng(7)
        patch = rng.integers(75, 165, size=(60, 120, 3), dtype=np.uint8)
        patch[12:36, 95:103] = (255, 255, 255)
        self.assertFalse(smart_attack._has_x_prefix(patch, 95, 12, 103, 36, 1, 1))

        # Add a dark-outlined white 'x' immediately to the left of the digit -> now accepted as x1
        patch[14:34, 70:90] = (15, 15, 15)
        patch[16:32, 74:86] = (255, 255, 255)
        self.assertTrue(smart_attack._has_x_prefix(patch, 95, 12, 103, 36, 1, 1))

        # Live capture in classify_bar grabs above box[1] so raised battle xN counts aren't top-clipped
        captured_rects = []
        full_frame = np.zeros((1080, 1920, 3), dtype=np.uint8)

        def fake_grab(rect, fresh=True):
            captured_rects.append(rect)
            return full_frame[rect[1]:rect[3], rect[0]:rect[2]]

        with mock.patch.object(smart_attack.leftovers, "bar_box", return_value=(100, 892, 1600, 175)), \
             mock.patch.object(smart_attack.device, "grab", side_effect=fake_grab), \
             mock.patch.object(smart_attack.leftovers, "card_boxes_from_image", return_value=[]):
            smart_attack.classify_bar()

        self.assertEqual(len(captured_rects), 1)
        self.assertLess(captured_rects[0][1], 892)
        self.assertEqual(captured_rects[0][3], 892 + 175)

    def test_run_deploys_troops_siege_heroes_then_hero_abilities_and_spells_immediately(self):
        from macroribai import smart_attack

        troop = {"slot": 0, "box": (10, 800, 60, 80), "center": (40, 840), "count": 10}
        siege = {"slot": 1, "box": (100, 800, 60, 80), "center": (130, 840), "count": None, "undeployed": True}
        hero1 = {"slot": 2, "box": (200, 800, 60, 80), "center": (230, 840), "count": None, "undeployed": True}
        hero2 = {"slot": 3, "box": (300, 800, 60, 80), "center": (330, 840), "count": None, "undeployed": True}
        spell = {"slot": 4, "box": (500, 800, 60, 80), "center": (530, 840), "count": 3}

        initial = {
            "troops": [troop],
            "siege": siege,
            "heroes": [hero1, hero2],
            "spells": [spell],
            "raw": [troop, siege, hero1, hero2, spell],
        }
        after = {
            "troops": [],
            "siege": dict(siege, undeployed=False),
            "heroes": [dict(hero1, undeployed=False), dict(hero2, undeployed=False)],
            "spells": [spell],
            "raw": [dict(siege, undeployed=False), dict(hero1, undeployed=False), dict(hero2, undeployed=False), spell],
        }
        empty_spells = {"troops": [], "siege": None, "heroes": [], "spells": [], "raw": []}
        events = []

        def fake_tap(pt, hold=0.04):
            for label, center in (("siege", siege["center"]), ("hero1", hero1["center"]),
                                  ("hero2", hero2["center"]), ("spell", spell["center"])):
                if pt == center:
                    events.append(label)
                    return
            events.append("map")

        with mock.patch.object(smart_attack.config, "get", return_value=(0, 0, 1920, 1080)), \
             mock.patch.object(smart_attack, "classify_bar", side_effect=[initial, after, empty_spells]), \
             mock.patch.object(smart_attack, "filter_safe_points", side_effect=lambda pts, **kw: list(pts)), \
             mock.patch.object(smart_attack, "deploy_card_units", side_effect=lambda card, pts, *_a, **_k: (events.append("troop"), list(pts))[1]), \
             mock.patch.object(smart_attack, "_tap", side_effect=fake_tap), \
             mock.patch.object(smart_attack.time, "sleep"), \
             mock.patch.object(smart_attack.log, "log"):
            ok = smart_attack.run(threading.Event(), None, preset_name=smart_attack.SMART_SURROUND)

        self.assertTrue(ok)
        # Strict phase order: troop -> siege -> hero1 & hero2 deploy -> hero1 & hero2 ability (1 click each) -> spell
        self.assertEqual(
            [e for e in events if e in ("troop", "siege", "hero1", "hero2", "spell")],
            ["troop", "siege", "hero1", "hero2", "hero1", "hero2", "spell"],
        )

    def test_random_spell_targets_stay_in_core_bounds_without_tight_stacking(self):
        import math
        from macroribai import smart_attack

        core = smart_attack.core_points(region=(0, 0, 1920, 1080))
        min_x, max_x = min(p[0] for p in core), max(p[0] for p in core)
        min_y, max_y = min(p[1] for p in core), max(p[1] for p in core)

        t1 = smart_attack._random_spell_targets(core, 11)
        t2 = smart_attack._random_spell_targets(core, 11)
        self.assertEqual(len(t1), 11)
        self.assertNotEqual(t1, t2)
        for idx, (px, py) in enumerate(t1):
            self.assertGreaterEqual(px, min_x)
            self.assertLessEqual(px, max_x)
            self.assertGreaterEqual(py, min_y)
            self.assertLessEqual(py, max_y)
            if idx > 0:
                qx, qy = t1[idx - 1]
                self.assertGreaterEqual(math.hypot(px - qx, py - qy), 32.0)

        # Verify tight inner core bounds and live horizontal camera-pan shift tracking
        shifted_perim = [(x + 60, y) for x, y in smart_attack.perimeter_points(region=(0, 0, 1920, 1080))]
        shifted_center = smart_attack._live_core_center(shifted_perim, (0, 0, 1920, 1080))
        self.assertIsNotNone(shifted_center)
        self.assertGreater(shifted_center[0], 954 + 40)
        self.assertLessEqual(max_x - min_x, int(1920 * 0.18) + 2)
        self.assertLessEqual(max_y - min_y, int(1080 * 0.145) + 2)

    def test_phase_3b_skips_deployed_hero_whose_card_changed_to_ability_icon(self):
        import numpy as np
        from macroribai import smart_attack

        rng = np.random.default_rng(11)
        pre_portrait = rng.integers(30, 210, size=(140, 100, 3), dtype=np.uint8)
        pre_portrait[96:124, 5:30] = (15, 15, 15)    # bottom-left Lv XX box
        pre_portrait[102:118, 10:25] = (255, 255, 255)
        # Same portrait with bottom-left Lv box gone after deploy (before any HP damage bar appears)
        deployed_portrait = pre_portrait.copy()
        deployed_portrait[96:124, 5:30] = rng.integers(50, 140, size=(28, 25, 3), dtype=np.uint8)

        troop = {"slot": 0, "box": (10, 800, 60, 80), "center": (40, 840), "count": 10}
        # Simulate a full-HP deployed Hero whose card removed its bottom-left Lv badge before damage occurs
        hero_pre = {"slot": 1, "box": (200, 800, 100, 140), "center": (250, 850), "count": None,
                    "undeployed": True, "card_img": pre_portrait}
        hero_post = {"slot": 1, "box": (200, 800, 100, 140), "center": (250, 850), "count": None,
                     "undeployed": True, "card_img": deployed_portrait}

        initial = {"troops": [troop], "siege": None, "heroes": [hero_pre], "spells": [], "raw": [troop, hero_pre]}
        after = {"troops": [], "siege": None, "heroes": [hero_post], "spells": [], "raw": [hero_post]}

        with mock.patch.object(smart_attack.config, "get", return_value=(0, 0, 1920, 1080)), \
             mock.patch.object(smart_attack, "classify_bar", side_effect=[initial, after]), \
             mock.patch.object(smart_attack, "filter_safe_points", side_effect=lambda pts, **kw: list(pts)), \
             mock.patch.object(smart_attack, "deploy_card_units", return_value=[(100, 100)]), \
             mock.patch.object(smart_attack, "_tap") as tap, \
             mock.patch.object(smart_attack.time, "sleep"), \
             mock.patch.object(smart_attack.log, "log") as log_fn:
            ok = smart_attack.run(threading.Event(), None, preset_name=smart_attack.SMART_SURROUND)

        self.assertTrue(ok)
        hero_center_taps = [c.args[0] for c in tap.call_args_list if c.args[0] == hero_pre["center"]]
        # Strictly 1 tap to deploy + 1 tap for ability (NO early extra tap in Phase 3b)
        self.assertEqual(len(hero_center_taps), 2)
        self.assertFalse(any("undeployed unit card(s)" in c.args[0] for c in log_fn.call_args_list))

    def test_classify_bar_assigns_distinct_card_img_to_each_slot(self):
        import numpy as np
        from macroribai import smart_attack

        crop = np.zeros((100, 500, 3), dtype=np.uint8)
        boxes = [(i * 100, 800, 90, 100) for i in range(5)]
        # Make each card slice visibly unique and high-contrast colored
        for idx, (bx, _by, bw, _bh) in enumerate(boxes):
            crop[:, bx + 5:bx + bw - 5, idx % 3] = 200
            crop[40:60, bx + 20:bx + 70, (idx + 1) % 3] = 180 + idx * 10

        with mock.patch.object(smart_attack.leftovers, "card_boxes_from_image", return_value=boxes), \
             mock.patch.object(smart_attack.leftovers, "counted_cards_from_image", return_value=[]), \
             mock.patch.object(smart_attack.leftovers, "counts_for_boxes", return_value=[10, None, None, None, 5]), \
             mock.patch.object(smart_attack, "_refine_bar_counts", side_effect=lambda *_a, **_k: [10, None, None, None, 5]):
            res = smart_attack.classify_bar(crop=crop, screen_box=(0, 800, 500, 100))

        self.assertEqual(len(res["heroes"]), 2)
        h1_img = res["heroes"][0]["card_img"]
        h2_img = res["heroes"][1]["card_img"]
        sp_img = res["spells"][0]["card_img"]
        self.assertFalse(np.array_equal(h1_img, sp_img))
        self.assertFalse(np.array_equal(h1_img, h2_img))
        self.assertFalse(np.array_equal(h2_img, sp_img))

    def test_cast_spells_uses_fast_multi_tap_bursts_like_troops(self):
        from macroribai import smart_attack

        spell = {"center": (700, 840), "count": 5}
        core = smart_attack.core_points(region=(0, 0, 1920, 1080))

        with mock.patch.object(smart_attack.device, "on", return_value=True), \
             mock.patch.object(smart_attack.device, "tap") as card_tap, \
             mock.patch.object(smart_attack.device, "multi_tap") as multi_tap, \
             mock.patch.object(smart_attack.device, "tap_path") as tap_path, \
             mock.patch.object(smart_attack.time, "sleep"):
            smart_attack._cast_spells([spell], core, lambda: None)

        card_tap.assert_called_once_with(700, 840)
        self.assertEqual([len(c.args[0]) for c in multi_tap.call_args_list], [2, 2, 2])
        self.assertEqual([len(c.args[0]) for c in tap_path.call_args_list], [1])

        with mock.patch.object(smart_attack.device, "on", return_value=True), \
             mock.patch.object(smart_attack.device, "tap") as card_tap, \
             mock.patch.object(smart_attack.device, "multi_tap") as multi_tap, \
             mock.patch.object(smart_attack.device, "tap_path") as tap_path, \
             mock.patch.object(smart_attack.time, "sleep"):
            smart_attack._cast_spells([spell], core, lambda: None, use_multi_touch=False)

        card_tap.assert_called_once_with(700, 840)
        multi_tap.assert_not_called()
        self.assertEqual([len(c.args[0]) for c in tap_path.call_args_list], [2, 2, 2, 1])

    def test_cast_single_spell_uses_sequential_tap_path_for_reliability(self):
        from macroribai import smart_attack

        spell = {"center": (740, 640), "count": 1}
        core = smart_attack.core_points(region=(0, 0, 1280, 720))
        with mock.patch.object(smart_attack.device, "on", return_value=True), \
             mock.patch.object(smart_attack.device, "tap") as card_tap, \
             mock.patch.object(smart_attack.device, "multi_tap") as multi_tap, \
             mock.patch.object(smart_attack.device, "tap_path") as tap_path, \
             mock.patch.object(smart_attack.time, "sleep"):
            smart_attack._cast_spells([spell], core, lambda: None)

        card_tap.assert_called_once_with(740, 640)
        multi_tap.assert_not_called()
        self.assertEqual([len(c.args[0]) for c in tap_path.call_args_list], [2])

    def test_classify_bar_keeps_false_hero_count_in_hero_block_when_heroes_follow(self):
        import numpy as np
        from macroribai import smart_attack

        # Simulated 8-card bar: Troop(x21), Siege, Hero1, Hero2(false 1), Hero3, Hero4, Spell1(x6), Spell2(x0 grey)
        crop = np.full((120, 820, 3), (30, 120, 220), dtype=np.uint8)
        crop[:, 700:800] = (90, 90, 90)  # exhausted grey x0 spell at the end
        boxes = [(10 + i * 100, 600, 85, 110) for i in range(8)]
        counts = [21, None, None, 1, None, None, 6, None]
        with mock.patch.object(smart_attack.leftovers, "card_boxes_from_image", return_value=boxes), \
             mock.patch.object(smart_attack.leftovers, "counted_cards_from_image", return_value=[]), \
             mock.patch.object(smart_attack.leftovers, "counts_for_boxes", return_value=counts), \
             mock.patch.object(smart_attack, "_refine_bar_counts", return_value=counts):
            res = smart_attack.classify_bar(crop=crop, screen_box=(0, 600, 820, 120))

        self.assertEqual([(c["slot"], c["count"]) for c in res["troops"]], [(0, 21)])
        self.assertEqual(res["siege"]["slot"], 1)
        self.assertEqual([c["slot"] for c in res["heroes"]], [2, 3, 4, 5])
        self.assertIsNone(res["heroes"][1]["count"])
        self.assertEqual([(c["slot"], c["count"]) for c in res["spells"]], [(6, 6)])

    def test_phase_4_activates_greyscale_hp_hero_skips_dead_and_undeployed_and_clears_reward(self):
        import numpy as np
        from macroribai import smart_attack

        rng = np.random.default_rng(7)
        warden_pre = rng.integers(40, 200, size=(140, 100, 3), dtype=np.uint8)
        hero_alive_grey = {"slot": 1, "box": (200, 800, 100, 140), "center": (240, 845), "count": None,
                           "is_colored": True, "has_health_bar": False, "undeployed": True}
        hero_dead = {"slot": 2, "box": (320, 800, 100, 140), "center": (360, 845), "count": None,
                     "is_colored": True, "has_health_bar": False, "undeployed": True}
        hero_undeployed = {"slot": 3, "box": (440, 800, 100, 140), "center": (480, 845), "count": None,
                           "is_colored": True, "has_health_bar": False, "undeployed": True, "card_img": warden_pre}

        initial = {
            "troops": [], "siege": None,
            "heroes": [hero_alive_grey, hero_dead, hero_undeployed],
            "spells": [],
            "raw": [hero_alive_grey, hero_dead, hero_undeployed],
        }
        after = {
            "troops": [], "siege": None, "heroes": [], "spells": [],
            "raw": [
                {**hero_alive_grey, "is_colored": False, "has_health_bar": True, "undeployed": False},
                {**hero_dead, "is_colored": False, "has_health_bar": False, "undeployed": False},
                {**hero_undeployed, "is_colored": True, "has_health_bar": False, "undeployed": True, "card_img": warden_pre.copy()},
            ],
        }

        reward_calls = [0]

        def fake_reward(_check=None, **_kw):
            reward_calls[0] += 1
            # Trigger a Pick-a-Reward modal right before Phase 4 (after Phase 3 + Phase 3b calls)
            return reward_calls[0] == 7

        with mock.patch.object(smart_attack.config, "get", return_value=(0, 0, 1920, 1080)), \
             mock.patch.object(smart_attack, "classify_bar", side_effect=[initial, initial, after, after, after, after, after]), \
             mock.patch.object(smart_attack, "filter_safe_points", side_effect=lambda pts, **kw: list(pts)), \
             mock.patch.object(smart_attack, "_deploy_uncounted_card", return_value=[(100, 100)]), \
             mock.patch.object(smart_attack.pick_reward_event, "pick_reward_if_visible", side_effect=fake_reward), \
             mock.patch.object(smart_attack, "_tap") as tap, \
             mock.patch.object(smart_attack.time, "sleep"):
            ok = smart_attack.run(threading.Event(), None, preset_name=smart_attack.SMART_SURROUND)

        self.assertTrue(ok)
        tapped_pts = [c.args[0] for c in tap.call_args_list]
        self.assertIn(hero_alive_grey["center"], tapped_pts)
        self.assertNotIn(hero_dead["center"], tapped_pts)
        self.assertNotIn(hero_undeployed["center"], tapped_pts)


class PinchTouchTests(unittest.TestCase):
    @staticmethod
    def _decode_events(raw):
        import struct
        fmt = "<qqHHi"
        step = struct.calcsize(fmt)
        return [struct.unpack(fmt, raw[i:i + step])[2:] for i in range(0, len(raw), step)]

    def test_pinch_staggers_down_and_up_while_moving_both_slots_per_syn(self):
        from macroribai import device

        packets = []
        fake_input = type("FakeInput", (), {"max_x": 1919, "max_y": 1079})()
        with mock.patch.object(device, "_input", fake_input), \
             mock.patch.object(device, "_send", side_effect=packets.append), \
             mock.patch.object(device.time, "sleep"):
            device._fingers.clear()
            device.pinch(600, 120, seconds=0.1, steps=3)

        # Expect 2 staggered downs (slot 0, slot 1) + 3 atomic moves + 2 staggered ups (slot 1, slot 0) = 7 packets
        self.assertEqual(len(packets), 7)

        down0 = self._decode_events(packets[0])
        self.assertEqual(down0.count((device._EV_SYN, 0, 0)), 1)
        self.assertEqual([val for kind, code, val in down0 if kind == device._EV_ABS and code == device._SLOT], [0])
        self.assertIn((device._EV_KEY, device._BTN_TOUCH, 1), down0)
        self.assertIn((device._EV_KEY, device._BTN_TOOL_FINGER, 1), down0)

        down1 = self._decode_events(packets[1])
        self.assertEqual(down1.count((device._EV_SYN, 0, 0)), 1)
        self.assertEqual([val for kind, code, val in down1 if kind == device._EV_ABS and code == device._SLOT], [1])
        self.assertNotIn((device._EV_KEY, device._BTN_TOUCH, 1), down1)

        for move_pkt in packets[2:5]:
            ev = self._decode_events(move_pkt)
            self.assertEqual(ev.count((device._EV_SYN, 0, 0)), 1)
            slots = [val for kind, code, val in ev if kind == device._EV_ABS and code == device._SLOT]
            self.assertEqual(slots, [0, 1])

        up1 = self._decode_events(packets[5])
        self.assertEqual(up1.count((device._EV_SYN, 0, 0)), 1)
        self.assertEqual([val for kind, code, val in up1 if kind == device._EV_ABS and code == device._SLOT], [1])
        self.assertNotIn((device._EV_KEY, device._BTN_TOUCH, 0), up1)

        up0 = self._decode_events(packets[6])
        self.assertEqual(up0.count((device._EV_SYN, 0, 0)), 1)
        self.assertEqual([val for kind, code, val in up0 if kind == device._EV_ABS and code == device._SLOT], [0])
        self.assertIn((device._EV_KEY, device._BTN_TOUCH, 0), up0)
        self.assertIn((device._EV_KEY, device._BTN_TOOL_FINGER, 0), up0)
        self.assertEqual(device._fingers, {})

    def test_release_all_finishes_on_slot_zero_and_clears_tool_keys(self):
        from macroribai import device

        packets = []
        fake_input = type("FakeInput", (), {"max_x": 1919, "max_y": 1079})()
        with mock.patch.object(device, "_input", fake_input), \
             mock.patch.object(device, "_send", side_effect=packets.append):
            device._fingers.clear()
            device._fingers.update({0: 101, 1: 102})
            device.release_all()

        events = [ev for pkt in packets for ev in self._decode_events(pkt)]
        slots = [val for kind, code, val in events if kind == device._EV_ABS and code == device._SLOT]
        self.assertEqual(slots, [1, 0])
        self.assertIn((device._EV_KEY, device._BTN_TOUCH, 0), events)
        self.assertIn((device._EV_KEY, device._BTN_TOOL_FINGER, 0), events)
        self.assertEqual(device._fingers, {})

    def test_multi_tap_sends_two_finger_simultaneous_protocol_b_bursts(self):
        from macroribai import device

        packets = []
        fake_input = type("FakeInput", (), {"max_x": 1919, "max_y": 1079})()
        with mock.patch.object(device, "_input", fake_input), \
             mock.patch.object(device.config, "get", return_value=(0, 0, 1920, 1080)), \
             mock.patch.object(device, "_send", side_effect=packets.append), \
             mock.patch.object(device.time, "sleep"):
            device._fingers.clear()
            device.multi_tap([(200, 300), (1600, 400)], hold=0.045)

        self.assertEqual(len(packets), 4)
        down0, down1, up1, up0 = [self._decode_events(p) for p in packets]
        self.assertEqual([v for k, c, v in down0 if k == device._EV_ABS and c == device._SLOT], [0])
        self.assertEqual([v for k, c, v in down1 if k == device._EV_ABS and c == device._SLOT], [1])
        self.assertEqual([v for k, c, v in up1 if k == device._EV_ABS and c == device._SLOT], [1])
        self.assertEqual([v for k, c, v in up0 if k == device._EV_ABS and c == device._SLOT], [0])
        self.assertIn((device._EV_KEY, device._BTN_TOUCH, 0), up0)
        self.assertEqual(device._fingers, {})

    def test_multi_tap_uses_sequential_slot_zero_for_close_or_single_finger_taps(self):
        from macroribai import device

        packets = []
        fake_input = type("FakeInput", (), {"max_x": 1919, "max_y": 1079})()
        with mock.patch.object(device, "_input", fake_input), \
             mock.patch.object(device.config, "get", return_value=(0, 0, 1920, 1080)), \
             mock.patch.object(device, "_send", side_effect=packets.append), \
             mock.patch.object(device.time, "sleep"):
            device._fingers.clear()
            device.multi_tap([(900, 500), (960, 540)], hold=0.045)

        self.assertEqual(len(packets), 4)
        for pkt in packets:
            slots = [v for k, c, v in self._decode_events(pkt) if k == device._EV_ABS and c == device._SLOT]
            self.assertEqual(slots, [0])

        packets.clear()
        with mock.patch.object(device, "_input", fake_input), \
             mock.patch.object(device.config, "get", return_value=(0, 0, 1920, 1080)), \
             mock.patch.object(device, "_send", side_effect=packets.append), \
             mock.patch.object(device.time, "sleep"):
            device._fingers.clear()
            device.multi_tap([(200, 300), (1600, 400)], hold=0.045, single_finger=True)

        self.assertEqual(len(packets), 4)
        for pkt in packets:
            slots = [v for k, c, v in self._decode_events(pkt) if k == device._EV_ABS and c == device._SLOT]
            self.assertEqual(slots, [0])

    def test_card_portrait_unchanged_detects_color_shift_between_same_luma_portraits(self):
        import numpy as np
        from macroribai import smart_attack

        rng = np.random.default_rng(7)
        # Same luminance pattern across swapped B vs R channels (identical grayscale, distinct BGR colors)
        base_gray = rng.integers(50, 190, size=(140, 100), dtype=np.uint8)
        pre_bgr = np.stack([base_gray, base_gray // 2, np.full_like(base_gray, 20)], axis=2)
        post_bgr = np.stack([np.full_like(base_gray, 20), base_gray // 2, base_gray], axis=2)
        self.assertTrue(smart_attack._card_portrait_unchanged(pre_bgr, pre_bgr.copy()))
        self.assertFalse(smart_attack._card_portrait_unchanged(pre_bgr, post_bgr))

    def test_grabber_feed_stream_subtracts_stream_snap_lag(self):
        import numpy as np
        from macroribai import device

        g = device._Grabber()
        frame = np.zeros((360, 640, 3), dtype=np.uint8)
        g.feed_stream(frame, 1000.0)
        self.assertAlmostEqual(g.snap, 1000.0 - device.STREAM_SNAP_LAG, places=4)
        self.assertAlmostEqual(g.stream_snap, 1000.0 - device.STREAM_SNAP_LAG, places=4)
        self.assertAlmostEqual(g.stream_frame_at, 1000.0, places=4)

    def test_run_loop_recovers_from_screenshot_timeout_during_detect_stage(self):
        from macroribai import device

        stop = threading.Event()
        calls = {"detect": 0}

        def fake_detect(_stop, _pause=None, timeout=flow.DETECT_TIMEOUT):
            calls["detect"] += 1
            if calls["detect"] == 1:
                raise device.DeviceError("screenshot timed out")
            stop.set()
            return "home"

        with mock.patch.object(flow.licensing, "runtime_guard"), \
             mock.patch.object(flow, "_ensure_game_open"), \
             mock.patch.object(flow, "detect_stage", side_effect=fake_detect), \
             mock.patch.object(flow.device, "on", return_value=True), \
             mock.patch.object(flow.device, "reconnect", return_value=True) as recon_mock, \
             mock.patch.object(flow, "sleep"), \
             mock.patch.object(flow.log, "log"):
            flow.run_loop(
                stop, None, {"gold": 500000, "elixir": 0, "dark": 0}, "any",
                "⚡ Smart Auto Deploy (4-Sides Surround)", None,
                mock.Mock(), mock.Mock(), mock.Mock(),
            )

        self.assertGreaterEqual(calls["detect"], 2)
        recon_mock.assert_called_once()

    def test_classify_bar_widens_horizontally_when_troop_bar_snip_clips_slot_zero(self):
        import cv2
        import numpy as np
        from macroribai import smart_attack

        # Build a 1920x1080 12-card battlefield bar spanning x=56..1860 (0.029..0.969*W),
        # so both Slot 0 and Slot 11 extend outside the saved troop_bar snip (x=138..1779).
        frame = np.full((1080, 1920, 3), (35, 90, 35), dtype=np.uint8)
        card_xs = [56 + idx * 151 for idx in range(12)]
        for idx, cx in enumerate(card_xs):
            color = (220, 150, 70) if idx in (0, 1, 11) else (90, 90, 90)
            cv2.rectangle(frame, (cx, 892), (cx + 132, 1065), color, -1)
            cv2.rectangle(frame, (cx, 892), (cx + 132, 1065), (245, 245, 245), 3)

        captured_rects = []

        def fake_grab(rect, fresh=True):
            captured_rects.append(rect)
            return frame[rect[1]:rect[3], rect[0]:rect[2]]

        def fake_counted(_bgr, box=(0, 0, 1, 1)):
            return [
                {"count": 16, "centre": (card_xs[0] + 66, box[1] + 40), "rel_x": 0.05},
                {"count": 7, "centre": (card_xs[1] + 66, box[1] + 40), "rel_x": 0.14},
                {"count": 1, "centre": (card_xs[11] + 66, box[1] + 40), "rel_x": 0.94},
            ]

        with mock.patch.object(smart_attack.config, "get", side_effect=lambda k, d=None: [0, 0, 1920, 1080] if k == "game_region" else d), \
             mock.patch.object(smart_attack.leftovers, "bar_box", return_value=(138, 892, 1641, 174)), \
             mock.patch.object(smart_attack.device, "grab", side_effect=fake_grab), \
             mock.patch.object(smart_attack.leftovers, "counted_cards_from_image", side_effect=fake_counted), \
             mock.patch.object(smart_attack, "_scan_card_x_count", side_effect=[16, 7, 1]):
            res = smart_attack.classify_bar()

        self.assertEqual(len(captured_rects), 1)
        self.assertLessEqual(captured_rects[0][0], card_xs[0])
        self.assertGreaterEqual(captured_rects[0][2], card_xs[11] + 132)
        self.assertEqual([t["count"] for t in res["troops"]], [16, 7])
        self.assertEqual([t["slot"] for t in res["troops"]], [0, 1])
        self.assertEqual([s["count"] for s in res["spells"]], [1])
        self.assertEqual([s["slot"] for s in res["spells"]], [11])


if __name__ == "__main__":
    unittest.main()
