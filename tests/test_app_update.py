import hashlib
import io
import json
import os
import tempfile
import unittest
from unittest import mock

from macroribai import app_update


def manifest_for(payload=b"installer", version="1.2.3"):
    return {
        "version": version,
        "download_url": f"https://github.com/example/releases/download/v{version}/Macroribai-Update-v{version}.exe",
        "sha256": hashlib.sha256(payload).hexdigest(),
        "size": len(payload),
        "notes": "Test update",
    }


class FakeResponse(io.BytesIO):
    def __init__(self, data, url):
        super().__init__(data)
        self._url = url

    def geturl(self):
        return self._url

    def __enter__(self):
        return self

    def __exit__(self, *_args):
        self.close()


class ImmediateThread:
    def __init__(self, target, **_kwargs):
        self.target = target

    def start(self):
        self.target()


class FakeRoot:
    def after(self, _delay, callback):
        callback()

    def destroy(self):
        pass


class QueueRoot:
    def __init__(self):
        self.callbacks = []

    def after(self, _delay, callback):
        self.callbacks.append(callback)

    def run_next(self):
        self.callbacks.pop(0)()


class AppUpdateTests(unittest.TestCase):
    def test_version_parser(self):
        self.assertEqual((1, 12, 3), app_update.version_tuple("v1.12.3"))
        with self.assertRaises(ValueError):
            app_update.version_tuple("1.2")

    def test_manifest_validation(self):
        release = app_update.parse_manifest(manifest_for())
        self.assertEqual("1.2.3", release.version)
        self.assertEqual("Macroribai-Update-v1.2.3.exe", release.filename)

    def test_manifest_accepts_and_deduplicates_installer_mirrors(self):
        data = manifest_for()
        data["download_urls"] = [
            data["download_url"],
            "https://www.dropbox.com/s/example/Macroribai-Update-v1.2.3.exe?dl=1",
        ]
        release = app_update.parse_manifest(data)
        self.assertEqual(2, len(release.download_urls))
        self.assertEqual(data["download_url"], release.download_url)

    def test_manifest_rejects_insecure_or_wrong_installer(self):
        data = manifest_for()
        data["download_url"] = data["download_url"].replace("https://", "http://")
        with self.assertRaises(ValueError):
            app_update.parse_manifest(data)
        placeholder = manifest_for(version="1.2.17")
        placeholder["download_url"] = "https://www.dropbox.com/scl/fi/REPLACE_WITH_V1_2_17_LINK/Macrorivai-Update-v1.2.17.exe?dl=1"
        with self.assertRaises(ValueError):
            app_update.parse_manifest(placeholder)

    def test_manifest_requires_update_description(self):
        data = manifest_for()
        data["notes"] = ""
        with self.assertRaises(ValueError):
            app_update.parse_manifest(data)
        data = manifest_for()
        data["download_url"] = "https://example.com/not-macroribai.exe"
        with self.assertRaises(ValueError):
            app_update.parse_manifest(data)

    def test_download_is_published_only_after_hash_and_size_match(self):
        payload = b"signed-installer-test" * 100
        release = app_update.parse_manifest(manifest_for(payload))
        response = FakeResponse(payload, release.download_url)
        with tempfile.TemporaryDirectory() as temp, \
                mock.patch.dict(os.environ, {"LOCALAPPDATA": temp}), \
                mock.patch.object(app_update.urllib.request, "urlopen", return_value=response):
            path = app_update.download_installer(release)
            self.assertTrue(app_update.verify_installer(path, release))
            self.assertFalse(os.path.exists(path + ".part"))

    def test_bad_download_is_removed(self):
        expected = b"expected-installer"
        release = app_update.parse_manifest(manifest_for(expected))
        response = FakeResponse(b"wrong-installer!", release.download_url)
        with tempfile.TemporaryDirectory() as temp, \
                mock.patch.dict(os.environ, {"LOCALAPPDATA": temp}), \
                mock.patch.object(app_update.urllib.request, "urlopen", return_value=response):
            with self.assertRaises(OSError):
                app_update.download_installer(release)
            path = app_update.installer_path(release)
            self.assertFalse(os.path.exists(path))
            self.assertFalse(os.path.exists(path + ".part"))

    def test_download_uses_second_mirror_when_primary_fails(self):
        payload = b"mirrored-installer" * 100
        data = manifest_for(payload)
        data["download_urls"] = [
            "https://www.dropbox.com/s/example/Macroribai-Update-v1.2.3.exe?dl=1",
        ]
        release = app_update.parse_manifest(data)
        response = FakeResponse(payload, release.download_urls[1])
        with tempfile.TemporaryDirectory() as temp, \
                mock.patch.dict(os.environ, {"LOCALAPPDATA": temp}), \
                mock.patch.object(app_update.urllib.request, "urlopen",
                                  side_effect=[OSError("GitHub unavailable"), response]):
            path = app_update.download_installer(release)
            self.assertTrue(app_update.verify_installer(path, release))

    def test_cache_cleanup_removes_installed_versions_and_partial_files(self):
        with tempfile.TemporaryDirectory() as temp, \
                mock.patch.dict(os.environ, {"LOCALAPPDATA": temp}), \
                mock.patch.object(app_update, "current_version", return_value="1.1.2"):
            folder = app_update.updates_dir()
            os.makedirs(folder)
            old = os.path.join(folder, "Macroribai-Update-v1.1.1.exe")
            current = os.path.join(folder, "Macroribai-Update-v1.1.2.exe")
            future = os.path.join(folder, "Macroribai-Update-v1.1.3.exe")
            partial = os.path.join(folder, "Macroribai-Update-v1.1.3.exe.part")
            unrelated = os.path.join(folder, "keep.txt")
            for path in (old, current, future, partial, unrelated):
                with open(path, "wb") as fh:
                    fh.write(b"x")
            self.assertEqual(3, app_update.cleanup_update_cache())
            self.assertFalse(os.path.exists(old))
            self.assertFalse(os.path.exists(current))
            self.assertFalse(os.path.exists(partial))
            self.assertTrue(os.path.exists(future))
            self.assertTrue(os.path.exists(unrelated))

    def test_feed_is_parsed_with_a_size_limit(self):
        data = json.dumps(manifest_for()).encode("utf-8")
        response = FakeResponse(data, app_update.MANIFEST_URL)
        with mock.patch.object(app_update.urllib.request, "urlopen", return_value=response):
            self.assertEqual("1.2.3", app_update.fetch_release().version)

    def test_feed_falls_back_to_dropbox_when_github_is_unavailable(self):
        data = json.dumps(manifest_for()).encode("utf-8")
        response = FakeResponse(data, app_update.DROPBOX_MANIFEST_URL)
        with mock.patch.object(app_update.urllib.request, "urlopen",
                               side_effect=[OSError("GitHub unavailable"), response]) as opened:
            self.assertEqual("1.2.3", app_update.fetch_release().version)
        self.assertEqual(2, opened.call_count)

    def test_manual_check_reports_current_version(self):
        release = app_update.parse_manifest(manifest_for(version="1.1.1"))
        manager = app_update.UpdateManager(FakeRoot())
        with mock.patch.object(app_update, "fetch_release", return_value=release), \
                mock.patch.object(app_update, "current_version", return_value="1.1.1"), \
                mock.patch.object(app_update.threading, "Thread", ImmediateThread), \
                mock.patch.object(app_update.messagebox, "showinfo") as shown:
            manager.check_async(manual=True)
        shown.assert_called_once()
        self.assertIn("v1.1.1 is up to date", shown.call_args.args[1])

    def test_automatic_network_failure_stays_silent(self):
        manager = app_update.UpdateManager(FakeRoot())
        with mock.patch.object(app_update, "fetch_release", side_effect=OSError("offline")), \
                mock.patch.object(app_update.threading, "Thread", ImmediateThread), \
                mock.patch.object(app_update.messagebox, "showerror") as shown:
            manager.check_async(manual=False)
        shown.assert_not_called()

    def test_update_prompt_waits_until_macro_is_idle(self):
        root = QueueRoot()
        running = {"value": True}
        manager = app_update.UpdateManager(root, is_running=lambda: running["value"])
        release = app_update.parse_manifest(manifest_for(version="1.1.2"))
        with mock.patch.object(app_update.messagebox, "askyesno", return_value=False) as asked:
            manager._offer_download(release)
            asked.assert_not_called()
            self.assertEqual(1, len(root.callbacks))
            running["value"] = False
            root.run_next()
            asked.assert_called_once()

    def test_notes_for_shows_all_missed_versions_since_installed_version(self):
        data = manifest_for(version="1.2.1")
        data["notes"] = "• Fixed rare troop deploy bug."
        data["changelog"] = {
            "1.1.3": "• Event troops mode.",
            "1.2.0": "• Added Smart Auto-Deploy and 2x Battle Bake.",
            "1.2.1": "• Fixed rare troop deploy bug.",
        }
        release = app_update.parse_manifest(data)

        from_113 = release.notes_for("1.1.3")
        self.assertIn("What's new since v1.1.3:", from_113)
        self.assertIn("v1.2.1:\n• Fixed rare troop deploy bug.", from_113)
        self.assertIn("v1.2.0:\n• Added Smart Auto-Deploy and 2x Battle Bake.", from_113)
        self.assertNotIn("Event troops mode.", from_113)
        self.assertLess(from_113.index("v1.2.1:"), from_113.index("v1.2.0:"))

        from_120 = release.notes_for("1.2.0")
        self.assertEqual("• Fixed rare troop deploy bug.", from_120)

    def test_notes_for_includes_latest_notes_when_omitted_from_changelog_map(self):
        data = manifest_for(version="1.2.1")
        data["notes"] = "• Latest patch."
        data["changelog"] = {"1.2.0": "• Earlier feature release."}
        release = app_update.parse_manifest(data)

        combined = release.notes_for("1.1.3")
        self.assertIn("v1.2.1:\n• Latest patch.", combined)
        self.assertIn("v1.2.0:\n• Earlier feature release.", combined)

    def test_offer_download_uses_version_filtered_notes_in_prompt(self):
        data = manifest_for(version="1.2.1")
        data["notes"] = "• v1.2.1 hotfix"
        data["changelog"] = {
            "1.2.0": "• v1.2.0 big update",
            "1.2.1": "• v1.2.1 hotfix",
        }
        release = app_update.parse_manifest(data)
        manager = app_update.UpdateManager(FakeRoot())

        with mock.patch.object(app_update, "current_version", return_value="1.1.3"), \
             mock.patch.object(app_update, "verify_installer", return_value=False), \
             mock.patch.object(app_update.messagebox, "askyesno", return_value=False) as asked:
            manager._offer_download(release)

        asked.assert_called_once()
        prompt_text = asked.call_args.args[1]
        self.assertIn("v1.2.1:", prompt_text)
        self.assertIn("v1.2.0:", prompt_text)

    def test_manifest_rejects_invalid_changelog_entries(self):
        data = manifest_for(version="1.2.1")
        data["changelog"] = ["not-a-dict"]
        with self.assertRaises(ValueError):
            app_update.parse_manifest(data)

        data["changelog"] = {"1.2": "• missing patch"}
        with self.assertRaises(ValueError):
            app_update.parse_manifest(data)

        data["changelog"] = {"1.2.0": "   "}
        with self.assertRaises(ValueError):
            app_update.parse_manifest(data)

    def test_version_history_lists_per_version_updates_and_statuses(self):
        data = manifest_for(version="9.9.9")
        data["notes"] = "• Latest patch note."
        data["changelog"] = {"9.9.9": "• Latest patch note."}
        rel = app_update.parse_manifest(data)

        items = app_update.version_history(extra_release=rel, installed_version="1.2.0")
        by_ver = {item["version"]: item for item in items}
        self.assertEqual("9.9.9", items[0]["version"])
        self.assertEqual("available", by_ver["9.9.9"]["status"])
        self.assertEqual("installed", by_ver["1.2.0"]["status"])
        self.assertEqual("", by_ver["1.1.3"]["status"])
        self.assertIn("Smart Auto-Deploy", by_ver["1.2.0"]["notes"])

    def test_offer_install_targets_current_root_and_update_mode(self):
        release = app_update.parse_manifest(manifest_for(version="1.2.1"))
        manager = app_update.UpdateManager(FakeRoot())
        with tempfile.TemporaryDirectory() as root_dir, \
                mock.patch.object(app_update.config, "ROOT", root_dir), \
                mock.patch.object(app_update.messagebox, "askyesno", return_value=True), \
                mock.patch.object(app_update.subprocess, "Popen") as popen:
            manager._offer_install(release, r"C:\Temp\Macroribai-Update-v1.2.1.exe")
        popen.assert_called_once_with(
            [r"C:\Temp\Macroribai-Update-v1.2.1.exe", f"/DIR={os.path.abspath(root_dir)}", "/UPDATE=1"],
            cwd=r"C:\Temp",
        )

    def test_download_installer_handles_cancellation(self):
        payload = b"cancelled-installer-test" * 50
        release = app_update.parse_manifest(manifest_for(payload))
        response = FakeResponse(payload, release.download_url)
        cancel = app_update.threading.Event()
        cancel.set()
        with tempfile.TemporaryDirectory() as temp, \
                mock.patch.dict(os.environ, {"LOCALAPPDATA": temp}), \
                mock.patch.object(app_update.urllib.request, "urlopen", return_value=response):
            with self.assertRaises(TimeoutError):
                app_update.download_installer(release, cancel_event=cancel)
            path = app_update.installer_path(release)
            self.assertFalse(os.path.exists(path))
            self.assertFalse(os.path.exists(path + ".part"))

    def test_update_download_dialog_updates_labels(self):
        release = app_update.parse_manifest(manifest_for(payload=b"x" * (10 * 1024 * 1024), version="1.3.0"))
        cancel = app_update.threading.Event()
        root = FakeRoot()
        with mock.patch("customtkinter.CTkToplevel.__init__", return_value=None):
            dialog = app_update.UpdateDownloadDialog.__new__(app_update.UpdateDownloadDialog)
            dialog.master = root
            dialog.release = release
            dialog.cancel_event = cancel
            dialog._last_time = app_update.time.time() - 1.0
            dialog._last_bytes = 0
            dialog._live_speed = 0.0
            dialog.progress_bar = mock.MagicMock()
            dialog.lbl_pct = mock.MagicMock()
            dialog.lbl_down = mock.MagicMock()
            dialog.lbl_speed = mock.MagicMock()
            dialog.lbl_time = mock.MagicMock()
            dialog.lbl_subtitle = mock.MagicMock()

            dialog.update_progress(5 * 1024 * 1024, release.size)
            dialog.progress_bar.set.assert_called_with(0.5)
            dialog.lbl_pct.configure.assert_called_with(text="50%")
            dialog.lbl_down.configure.assert_called_with(text="5.0 MB of 10.0 MB")
            self.assertGreater(dialog._live_speed, 0.0)

    def test_prompt_activation_schedules_update_check_and_ignores_closed_dialog(self):
        from macroribai.ui import license_dialog

        class FakeDialogRoot:
            _closed = False

            def __init__(self):
                self.scheduled = []

            def after(self, delay, callback):
                self.scheduled.append((delay, callback))

            def winfo_exists(self):
                return not self._closed

        fake_dlg = FakeDialogRoot()
        with mock.patch.object(license_dialog.ctk, "CTk") as mock_ctk, \
             mock.patch.object(license_dialog, "LicenseDialog", return_value=fake_dlg), \
             mock.patch.object(app_update, "cleanup_update_cache"):
            fake_dlg.activated_state = None
            license_dialog.prompt_activation("Activation needed")

        mock_ctk.return_value.wait_window.assert_called_once_with(fake_dlg)
        self.assertEqual(len(fake_dlg.scheduled), 1)
        self.assertEqual(fake_dlg.scheduled[0][0], 800)

        # UpdateManager must skip UI callbacks once the activation dialog is closed
        fake_dlg._closed = True
        mgr = fake_dlg._update_manager
        release = app_update.parse_manifest(manifest_for(version="1.2.14"))
        with mock.patch.object(app_update.messagebox, "askyesno") as asked:
            mgr._offer_download(release)
        asked.assert_not_called()


if __name__ == "__main__":
    unittest.main()
