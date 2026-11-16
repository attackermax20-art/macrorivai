import unittest

from macroribai import config, smart_attack
from macroribai.ui.settings import SettingsWindow
from macroribai.ui.start_dialog import clamp_window_position, fit_dialog_bounds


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
        # 1366x768 laptop at 1.0x with tall expanded Start content (~820px body + 170px header/buttons)
        w, h = fit_dialog_bounds(1366, 768, 420, 820, chrome_h=170, scale=1.0)
        self.assertLessEqual(h + 170, 768 - 64)
        self.assertGreaterEqual(h, 400)
        self.assertEqual(420, w)

        # 1920x1080 laptop at 1.5x Windows DPI scaling (effective pixel ceiling divided by 1.5)
        w_dpi, h_dpi = fit_dialog_bounds(1920, 1080, 560, 1100, chrome_h=240, scale=1.5)
        self.assertLessEqual(round(h_dpi * 1.5) + 240, 1080 - 60)

        # Spacious desktop fits entire content cleanly without clamping
        w_big, h_big = fit_dialog_bounds(1920, 1080, 420, 620, chrome_h=170, scale=1.0)
        self.assertEqual((420, 620), (w_big, h_big))

        # Window coordinates stay clamped above taskbar and inside left/top borders
        self.assertEqual((8, 8), clamp_window_position(-40, -120, 500, 700, 1366, 768))
        x, y = clamp_window_position(1200, 500, 440, 600, 1366, 768)
        self.assertLessEqual(x + 440, 1366 - 8)
        self.assertLessEqual(y + 600, 768 - 48)


if __name__ == "__main__":
    unittest.main()
