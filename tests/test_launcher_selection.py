import unittest

from macroribai import launcher


class SoleRunningInstanceTests(unittest.TestCase):
    def test_selects_the_only_open_instance(self):
        rows = [
            {"serial": "emulator-5554", "name": "Onyx | Munchkin", "running": False},
            {"serial": "emulator-5556", "name": "Ashy | Mallow", "running": True},
        ]
        self.assertEqual(launcher.sole_running_instance(rows)["serial"], "emulator-5556")

    def test_does_not_guess_when_multiple_instances_are_open(self):
        rows = [
            {"serial": "emulator-5554", "name": "Onyx | Munchkin", "running": True},
            {"serial": "emulator-5556", "name": "Ashy | Mallow", "running": True},
        ]
        self.assertIsNone(launcher.sole_running_instance(rows))

    def test_returns_none_when_no_instance_is_open(self):
        rows = [{"serial": "emulator-5554", "name": "Onyx | Munchkin", "running": False}]
        self.assertIsNone(launcher.sole_running_instance(rows))


if __name__ == "__main__":
    unittest.main()
