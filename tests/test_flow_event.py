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


class SmartAttackPerimeterAndRetryTests(unittest.TestCase):
    def test_perimeter_and_fallback_points_stay_outside_base_red_zone(self):
        from macroribai import smart_attack

        region = (0, 0, 1000, 1000)

        def is_outside_diamond(rx, ry):
            diamond = abs(rx - 0.500) / 0.405 + abs(ry - 0.445) / 0.490
            return 0.98 <= diamond <= 1.16 and ry <= 0.67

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
        self.assertEqual(cx, 100 + int(120 * 0.55))
        self.assertLessEqual(cy, 800 + int(160 * 0.40))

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
        is_colored, has_hb, _ = smart_attack._card_visual_state(grass_card)
        self.assertTrue(is_colored)
        self.assertFalse(has_hb)

        # Bright saturated neon-green HP bar across top rows must trigger has_health_bar
        grass_card[5:10, 10:60] = (20, 235, 30)
        is_colored2, has_hb2, _ = smart_attack._card_visual_state(grass_card)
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
        is_col, has_hb, _ = smart_attack._card_visual_state(damaged)
        self.assertTrue(is_col)
        self.assertTrue(has_hb)

        # Deployed Siege card with green CC release arrow at bottom-right must count as deployed
        siege_deployed = np.full((120, 80, 3), (200, 160, 40), dtype=np.uint8)
        siege_deployed[72:102, 42:68] = (20, 235, 30)
        is_col2, has_hb2, _ = smart_attack._card_visual_state(siege_deployed)
        self.assertTrue(is_col2)
        self.assertTrue(has_hb2)

    def test_run_never_taps_deployed_siege_card_in_phase_3b_or_phase_5(self):
        from macroribai import smart_attack

        troop = {"slot": 0, "box": (10, 800, 60, 80), "center": (40, 840), "count": 10}
        siege = {"slot": 1, "box": (100, 800, 60, 80), "center": (130, 840), "count": None, "undeployed": True}
        hero = {"slot": 2, "box": (200, 800, 60, 80), "center": (230, 840), "count": None, "undeployed": True}

        siege_done = dict(siege, undeployed=False)
        hero_done = dict(hero, undeployed=False)
        initial = {"troops": [troop], "siege": siege, "heroes": [hero], "spells": [], "raw": [troop, siege, hero]}
        after = {"troops": [], "siege": siege_done, "heroes": [hero_done], "spells": [], "raw": [siege_done, hero_done]}

        with mock.patch.object(smart_attack.config, "get", return_value=(0, 0, 1000, 1000)), \
             mock.patch.object(smart_attack, "classify_bar", side_effect=[initial, after]), \
             mock.patch.object(smart_attack, "filter_safe_points", side_effect=lambda pts, **kw: list(pts)), \
             mock.patch.object(smart_attack, "deploy_card_units"), \
             mock.patch.object(smart_attack, "_tap") as tap, \
             mock.patch.object(smart_attack.time, "sleep"), \
             mock.patch.object(smart_attack.log, "log"):
            ok = smart_attack.run(threading.Event(), None, preset_name=smart_attack.SMART_SURROUND)

        self.assertTrue(ok)
        siege_taps = [c.args[0] for c in tap.call_args_list if c.args[0] == siege["center"]]
        hero_taps = [c.args[0] for c in tap.call_args_list if c.args[0] == hero["center"]]
        # Siege card selected exactly once in Phase 1 (never tapped again in Phase 3b or Phase 5)
        self.assertEqual(len(siege_taps), 1)
        # Hero selected once in Phase 3 + once for ability in Phase 5
        self.assertEqual(len(hero_taps), 2)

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


if __name__ == "__main__":
    unittest.main()
