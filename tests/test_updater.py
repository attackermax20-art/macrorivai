import json
import os
import tempfile
import unittest
from unittest import mock

from macroribai import updater


def write_json(path, value):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as fh:
        json.dump(value, fh)


class UpdateCleanupTests(unittest.TestCase):
    def test_cleanup_removes_only_stale_managed_files(self):
        with tempfile.TemporaryDirectory() as root, mock.patch.object(updater.config, "ROOT", root):
            stale = os.path.join(root, "macroribai", "old_module.py")
            kept = os.path.join(root, "macroribai", "keep_module.py")
            user_log = os.path.join(root, "logs", "history.txt")
            for path in (stale, kept, user_log):
                os.makedirs(os.path.dirname(path), exist_ok=True)
                with open(path, "w", encoding="utf-8") as fh:
                    fh.write("data")
            write_json(os.path.join(root, "managed_files.json"), {"files": [
                "macroribai/old_module.py", "macroribai/keep_module.py", "logs/history.txt",
                "../outside.txt",
            ]})
            write_json(os.path.join(root, "managed_files.next.json"), {"files": [
                "macroribai/keep_module.py",
            ]})

            self.assertEqual(1, updater.cleanup_obsolete())
            self.assertFalse(os.path.exists(stale))
            self.assertTrue(os.path.exists(kept))
            self.assertTrue(os.path.exists(user_log))
            self.assertFalse(os.path.exists(os.path.join(root, "managed_files.next.json")))

    def test_first_managed_manifest_does_not_delete_unknown_files(self):
        with tempfile.TemporaryDirectory() as root, mock.patch.object(updater.config, "ROOT", root):
            unknown = os.path.join(root, "unknown-user-file.txt")
            with open(unknown, "w", encoding="utf-8") as fh:
                fh.write("keep")
            write_json(os.path.join(root, "managed_files.next.json"), {"files": ["main.py"]})

            self.assertEqual(0, updater.cleanup_obsolete())
            self.assertTrue(os.path.exists(unknown))
            with open(os.path.join(root, "managed_files.json"), encoding="utf-8") as fh:
                self.assertEqual(["main.py"], json.load(fh)["files"])


if __name__ == "__main__":
    unittest.main()
