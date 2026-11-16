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


if __name__ == "__main__":
    unittest.main()
