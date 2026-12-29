import unittest

from macroribai import config, smart_attack
from macroribai.ui.settings import SettingsWindow
from macroribai.ui.start_dialog import StartDialog, clamp_window_position


def fake_widget(class_name, master=None):
    widget = type(class_name, (), {})()
    widget.master = master
    return widget


class SettingsWindowTests(unittest.TestCase):
    def test_drag_accepts_surfaces_but_not_children_of_controls(self):
        root = fake_widget("CTkFrame")
        label = fake_widget("CTkLabel", root)
        button = fake_widget("CTkButton", root)
        button_canvas = fake_widget("Canvas", button)

        self.assertTrue(SettingsWindow._can_drag_from(label))
        self.assertFalse(SettingsWindow._can_drag_from(button_canvas))

    def test_automation_replaces_halloween_page(self):
        self.assertIn("Automation", SettingsWindow.PAGES)
        self.assertNotIn("Halloween Event", SettingsWindow.PAGES)

    def test_default_attack_is_smart_deploy_while_saved_custom_attack_stays_preserved(self):
        self.assertEqual(smart_attack.SMART_SURROUND, config.DEFAULTS["active_attack"])
        merged = config._merge(config.DEFAULTS, {"active_attack": "4 valk eq"})
        self.assertEqual("4 valk eq", merged["active_attack"])

    def test_start_dialog_bounds_fit_small_and_scaled_laptop_screens(self):
        # Verify the non-scrollable 2-column StartDialog fits compactly on small laptop heights (<= 620px)
        import customtkinter as ctk
        from unittest import mock

        root = ctk.CTk()
        root.withdraw()
        cfg = {
            "adb_path": r"C:\LDPlayer\LDPlayer9\adb.exe",
            "adb_mode": True,
            "min_gold": 1000000, "min_elixir": 1000000, "min_dark": 0,
            "loot_mode": "any", "active_attack": "",
            "auto_end_enabled": True, "auto_end_percent": 50,
            "no_end_gold": 0, "no_end_elixir": 0, "no_end_dark": 0,
            "wall_upgrade_enabled": True, "wall_mode": "any", "wall_min_gold": 0, "wall_min_elixir": 0,
            "auto_stop_enabled": True, "auto_stop_mode": "all", "auto_stop_gold": 0, "auto_stop_elixir": 0,
            "auto_stop_dark": 0, "auto_stop_full_gold": True, "auto_stop_full_elixir": False,
            "auto_stop_full_dark": True, "auto_shutdown_enabled": True, "auto_shutdown_hours": 5.0,
            "auto_shutdown_text": "", "pc_off_on_stop": True, "pc_off_on_error": False,
            "auto_shutdown_pc": False, "start_preset": "", "event_extra_troops_enabled": False,
        }
        try:
            with mock.patch("macroribai.ui.start_dialog.config.get", side_effect=lambda k: cfg.get(k)), \
                 mock.patch("macroribai.ui.start_dialog.presets.load", return_value={}), \
                 mock.patch("macroribai.ui.start_dialog.launcher.list_instances", return_value=[]):
                dlg = StartDialog(root, lambda *a: None)
                dlg.withdraw()
                dlg.update_idletasks()
                self.assertTrue(dlg.smart_on.get())
                self.assertFalse(hasattr(dlg, "event_troops"))
                self.assertEqual(smart_attack.SMART_SURROUND, dlg._chosen_attack())
                self.assertLessEqual(dlg.winfo_reqheight(), 620)
                self.assertLessEqual(dlg.winfo_reqwidth(), 820)
                dlg.destroy()
        finally:
            root.destroy()

        # Window coordinates stay clamped above taskbar and inside left/top borders
        self.assertEqual((8, 8), clamp_window_position(-40, -120, 500, 700, 1366, 768))
        x, y = clamp_window_position(1200, 500, 764, 600, 1366, 768)
        self.assertLessEqual(x + 764, 1366 - 8)
        self.assertLessEqual(y + 600, 768 - 48)

    def test_start_dialog_always_opens_with_smart_deploy_on_and_allows_switching_to_recording(self):
        import customtkinter as ctk
        from unittest import mock

        root = ctk.CTk()
        root.withdraw()
        cfg = {
            "adb_path": r"C:\LDPlayer\LDPlayer9\adb.exe",
            "adb_mode": True,
            "min_gold": 1000000, "min_elixir": 1000000, "min_dark": 0,
            "loot_mode": "any", "active_attack": "4 valk eq",
            "auto_end_enabled": False, "auto_end_percent": 50,
            "no_end_gold": 0, "no_end_elixir": 0, "no_end_dark": 0,
            "wall_upgrade_enabled": False, "wall_mode": "any", "wall_min_gold": 0, "wall_min_elixir": 0,
            "auto_stop_enabled": False, "auto_stop_mode": "all", "auto_stop_gold": 0, "auto_stop_elixir": 0,
            "auto_stop_dark": 0, "auto_stop_full_gold": False, "auto_stop_full_elixir": False,
            "auto_stop_full_dark": False, "auto_shutdown_enabled": False, "auto_shutdown_hours": 5.0,
            "auto_shutdown_text": "", "pc_off_on_stop": False, "pc_off_on_error": False,
            "auto_shutdown_pc": False, "start_preset": "Main", "event_extra_troops_enabled": False,
        }
        fake_attacks = [
            {"folder": smart_attack.SMART_SURROUND, "name": smart_attack.SMART_SURROUND, "count": 1, "is_smart": True},
            {"folder": "4 valk eq", "name": "4 valk eq", "count": 2, "is_smart": False},
        ]
        try:
            with mock.patch("macroribai.ui.start_dialog.config.get", side_effect=lambda k: cfg.get(k)), \
                 mock.patch("macroribai.ui.start_dialog.presets.load", return_value={"Main": {"active_attack": "4 valk eq"}}), \
                 mock.patch("macroribai.ui.start_dialog.attacks.list_all", return_value=fake_attacks), \
                 mock.patch("macroribai.ui.start_dialog.launcher.list_instances", return_value=[]):
                dlg = StartDialog(root, lambda *a: None)
                dlg.withdraw()
                dlg.update_idletasks()
                self.assertTrue(dlg.smart_on.get())
                self.assertFalse(hasattr(dlg, "event_troops"))
                self.assertEqual(smart_attack.SMART_SURROUND, dlg._chosen_attack())

                dlg.smart_on.set(False)
                dlg._smart_changed()
                dlg.update_idletasks()
                self.assertEqual("4 valk eq", dlg._chosen_attack())
                self.assertLessEqual(dlg.winfo_reqheight(), 620)
                dlg.destroy()
        finally:
            root.destroy()

    def test_history_tail_lines_reads_only_file_tail_without_splitting_first_partial_line(self):
        import os
        import tempfile
        from macroribai import history

        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "history_log.txt")
            with open(path, "w", encoding="utf-8") as f:
                for i in range(600):
                    f.write(f"11:0{i % 10}:00 PM  ⚔  Attack #{i:04d} done\n")

            tail = history.tail_lines(path, max_lines=5, max_bytes=256)
            self.assertEqual(len(tail), 5)
            self.assertTrue(tail[0].startswith("11:0"))
            self.assertIn("Attack #0599", tail[-1])

    def test_config_get_returns_isolated_copy_without_deepcopying_all_keys(self):
        from unittest import mock

        class Uncopyable:
            def __deepcopy__(self, _memo):
                raise AssertionError("unrelated large key should not be deepcopied by config.get")

        fake_data = {"monitor_on": True, "snips": Uncopyable(), "game_region": [1, 2, 3, 4]}
        with mock.patch.object(config, "_data", fake_data):
            self.assertTrue(config.get("monitor_on"))
            region = config.get("game_region")
            region[0] = 999
            self.assertEqual(fake_data["game_region"], [1, 2, 3, 4])

    def test_cached_instances_returns_warm_cache_without_blocking_ui_thread(self):
        import time
        from unittest import mock
        from macroribai import launcher

        sample = [{"index": 0, "name": "LD0", "running": True, "serial": "emulator-5554", "main": True}]
        with mock.patch.dict(launcher._win_cache, {"at": time.time() - 10.0, "rows": sample}), \
             mock.patch.object(launcher, "list_instances") as sync_list, \
             mock.patch.object(launcher, "_schedule_rows_refresh") as bg_refresh:
            rows = launcher.cached_instances(max_age=3.0)

        self.assertEqual(rows, sample)
        sync_list.assert_not_called()
        bg_refresh.assert_called_once()

        with mock.patch.dict(launcher._win_cache, {"at": time.time(), "rows": sample}), \
             mock.patch.object(launcher, "_schedule_rows_refresh") as bg_refresh:
            sole = launcher.sole_running_instance(cached=True)

        self.assertEqual(sole["serial"], "emulator-5554")
        bg_refresh.assert_not_called()

    def test_reusable_start_dialog_and_settings_window_hide_and_reopen_cleanly(self):
        import customtkinter as ctk
        from unittest import mock

        root = ctk.CTk()
        root.withdraw()
        try:
            with mock.patch("macroribai.ui.start_dialog.launcher.cached_instances", return_value=[]):
                dlg = StartDialog(root, lambda *a: None, hidden=True, reusable=True)
                self.assertEqual(dlg.state(), "withdrawn")
                dlg.reopen()
                dlg.update_idletasks()
                self.assertTrue(dlg.winfo_exists())
                dlg.dismiss()
                self.assertTrue(dlg.winfo_exists())
                self.assertEqual(dlg.state(), "withdrawn")
                dlg.destroy()

            sw = SettingsWindow(root, hidden=True, reusable=True)
            self.assertEqual(sw.state(), "withdrawn")
            self.assertEqual(set(SettingsWindow.KEEP_PAGES), set(SettingsWindow.PAGES))
            sw.show_page("History", cached=True)
            sw.show_page("Game Screen", cached=True)
            self.assertIn("History", sw._kept)
            self.assertIn("Game Screen", sw._kept)
            sw.dismiss()
            self.assertTrue(sw.winfo_exists())
            self.assertEqual(sw.state(), "withdrawn")
            sw.present()
            self.assertTrue(sw.winfo_exists())
            sw.destroy()
        finally:
            root.destroy()

    def test_unified_autostop_card_enables_pc_off_for_loot_only_and_stores_full_loot_flag(self):
        import customtkinter as ctk
        from unittest import mock

        root = ctk.CTk()
        root.withdraw()
        cfg = {
            "adb_path": r"C:\LDPlayer\LDPlayer9\adb.exe",
            "adb_mode": True,
            "min_gold": 1_000_000, "min_elixir": 1_000_000, "min_dark": 0,
            "loot_mode": "any", "active_attack": "",
            "auto_end_enabled": False, "auto_end_percent": 50,
            "no_end_gold": 0, "no_end_elixir": 0, "no_end_dark": 0,
            "wall_upgrade_enabled": False, "wall_mode": "any", "wall_min_gold": 0, "wall_min_elixir": 0,
            "auto_stop_enabled": True, "auto_stop_mode": "all",
            "auto_stop_gold": 0, "auto_stop_elixir": 0, "auto_stop_dark": 0,
            "auto_stop_full_gold": True, "auto_stop_full_elixir": True, "auto_stop_full_dark": True,
            "auto_stop_no_walls": False,
            "auto_shutdown_enabled": False, "auto_shutdown_hours": 5.0,
            "auto_shutdown_text": "", "auto_shutdown_full_loot": True,
            "pc_off_on_stop": True, "pc_off_on_error": False,
            "auto_shutdown_pc": True, "start_preset": "", "event_extra_troops_enabled": False,
        }
        try:
            with mock.patch("macroribai.ui.start_dialog.config.get", side_effect=lambda k: cfg.get(k)), \
                 mock.patch("macroribai.ui.start_dialog.presets.load", return_value={}), \
                 mock.patch("macroribai.ui.start_dialog.launcher.cached_instances", return_value=[]):
                dlg = StartDialog(root, lambda *a: None, hidden=True)
                dlg.update_idletasks()
                # Shared PC shutdown checkboxes stay enabled when At my loot is ON even with At timer OFF
                self.assertEqual(str(dlg.sd_pc_box.cget("state")), "normal")
                self.assertEqual(str(dlg.sd_full_box.cget("state")), "disabled")
                self.assertTrue(dlg._snapshot()["auto_shutdown_full_loot"])
                dlg.sd_on.set(True)
                dlg._sd_changed()
                self.assertEqual(str(dlg.sd_full_box.cget("state")), "normal")
                # Turning both At my loot & At timer OFF clears PC shutdown checkmarks so none stay ticked
                dlg.auto_stop.set(False)
                dlg.sd_on.set(False)
                dlg._auto_stop_changed()
                dlg._sd_changed()
                self.assertFalse(dlg.sd_pc.get())
                self.assertFalse(dlg.sd_err.get())
                self.assertEqual(str(dlg.sd_pc_box.cget("state")), "disabled")
                # Re-enabling either switch restores the user's prior choice
                dlg.auto_stop.set(True)
                dlg._auto_stop_changed()
                self.assertTrue(dlg.sd_pc.get())
                self.assertEqual(str(dlg.sd_pc_box.cget("state")), "normal")
                # 'When no walls left' stays disabled while Upgrade walls is off, and unlocks PC shutdown alone once enabled
                self.assertEqual(str(dlg.sd_no_walls_box.cget("state")), "disabled")
                self.assertFalse(dlg.stop_no_walls.get())
                dlg.auto_stop.set(False)
                dlg._auto_stop_changed()
                dlg.wall_on.set(True)
                dlg._wall_changed()
                self.assertEqual(str(dlg.sd_no_walls_box.cget("state")), "normal")
                dlg.stop_no_walls.set(True)
                dlg._no_walls_changed()
                self.assertTrue(dlg.sd_pc.get())
                self.assertEqual(str(dlg.sd_pc_box.cget("state")), "normal")
                dlg.wall_on.set(False)
                dlg._wall_changed()
                self.assertFalse(dlg.stop_no_walls.get())
                self.assertFalse(dlg.sd_pc.get())
                self.assertEqual(str(dlg.sd_pc_box.cget("state")), "disabled")
                dlg.destroy()
        finally:
            root.destroy()


if __name__ == "__main__":
    unittest.main()
