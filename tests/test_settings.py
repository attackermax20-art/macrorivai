import unittest

from macroribai.ui.settings import SettingsWindow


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


if __name__ == "__main__":
    unittest.main()
