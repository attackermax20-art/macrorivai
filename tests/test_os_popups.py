import ctypes
import unittest
from unittest import mock

from macroribai import os_popups


class OsPopupsTests(unittest.TestCase):
    def test_is_security_alert_matches_cert_revocation_dialog_only(self):
        controls = [
            (201, "Static", "Revocation information for the security certificate for this site is not available. Do you want to proceed?"),
            (202, "Button", "&Yes"),
            (203, "Button", "&No"),
        ]
        with mock.patch.object(os_popups, "_class_name", return_value="#32770"), \
             mock.patch.object(os_popups, "_window_text", return_value="Security Alert"), \
             mock.patch.object(os_popups, "_child_controls", return_value=controls):
            self.assertTrue(os_popups._is_security_alert(100))

        with mock.patch.object(os_popups, "_class_name", return_value="#32770"), \
             mock.patch.object(os_popups, "_window_text", return_value="Confirm"), \
             mock.patch.object(os_popups, "_child_controls", return_value=controls):
            self.assertFalse(os_popups._is_security_alert(100))

        with mock.patch.object(os_popups, "_class_name", return_value="Chrome_WidgetWin_1"), \
             mock.patch.object(os_popups, "_window_text", return_value="Security Alert"), \
             mock.patch.object(os_popups, "_child_controls", return_value=controls):
            self.assertFalse(os_popups._is_security_alert(100))

    def test_close_all_dismisses_security_alert_and_360_popups(self):
        rects = {
            10: (100, 100, 500, 300),    # small Security Alert
            20: (200, 200, 600, 500),    # small 360 popup
            30: (0, 0, 1920, 1080),      # full screen window (must be ignored)
        }
        visible = {10: True, 20: True, 30: True}

        def fake_enum(cb, lparam):
            for hwnd in (10, 20, 30):
                cb(hwnd, lparam)
            return True

        def fake_rect(hwnd, ref):
            l, t, r, b = rects[hwnd]
            rect_obj = ctypes.cast(ref, ctypes.POINTER(os_popups.W.RECT)).contents
            rect_obj.left, rect_obj.top, rect_obj.right, rect_obj.bottom = l, t, r, b
            return True

        def fake_is_visible(hwnd):
            return visible.get(hwnd, False)

        posted = []

        def fake_post(hwnd, msg, wp, lp):
            posted.append((hwnd, msg))
            if hwnd == 101 and msg == os_popups.BM_CLICK:
                visible[10] = False

        fake_u = mock.MagicMock()
        fake_u.EnumWindows.side_effect = fake_enum
        fake_u.GetWindowRect.side_effect = fake_rect
        fake_u.IsWindowVisible.side_effect = fake_is_visible
        fake_u.PostMessageW.side_effect = fake_post

        controls = {
            10: [
                (100, "Static", "Revocation information for the security certificate for this site is not available."),
                (101, "Button", "&No"),
            ]
        }

        with mock.patch.object(os_popups, "_u", fake_u), \
             mock.patch.object(os_popups, "_exe_path", side_effect=lambda h: "C:\\360\\360Tray.exe" if h == 20 else "C:\\LDPlayer\\dnplayer.exe"), \
             mock.patch.object(os_popups, "_class_name", side_effect=lambda h: "#32770" if h == 10 else "QWidget"), \
             mock.patch.object(os_popups, "_window_text", side_effect=lambda h: "Security Alert" if h == 10 else "360"), \
             mock.patch.object(os_popups, "_child_controls", side_effect=lambda h: controls.get(h, [])), \
             mock.patch.object(os_popups.time, "sleep"), \
             mock.patch.object(os_popups.log, "log") as mock_log:
            closed = os_popups.close_all()

        self.assertEqual(closed, 2)
        self.assertIn((101, os_popups.BM_CLICK), posted)
        self.assertIn((20, os_popups.WM_CLOSE), posted)
        fake_u.ShowWindow.assert_called_once_with(20, os_popups.SW_HIDE)
        logged = [call.args[0] for call in mock_log.call_args_list]
        self.assertIn("Closed 1 360 pop-up(s) covering the screen", logged)
        self.assertIn("Closed 1 Security Alert pop-up(s) covering the screen", logged)


if __name__ == "__main__":
    unittest.main()
