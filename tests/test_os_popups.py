import ctypes
import unittest
from unittest import mock

from macroribai import os_popups


class OsPopupsTests(unittest.TestCase):
    def test_blocking_popup_must_persist_and_is_reported_once_per_appearance(self):
        stop = mock.Mock()
        stop.wait.side_effect = [False] * 9 + [True]
        stop.is_set.return_value = False
        scans = [{8}, {8}, set(), {8, 9}, {8}, {8}, {8}, {8}, {8}]
        on_blocked = mock.Mock()
        with mock.patch("macroribai.launcher.own_top", return_value=1), \
             mock.patch("macroribai.launcher.visible_render_window", return_value=2), \
             mock.patch.object(os_popups, "_blocking_ldplayer_windows", side_effect=scans) as scan:
            os_popups.watch_blocking_ldplayer(stop, lambda: "emulator-5554", on_blocked)
        scan.assert_called_with(1, 2)
        on_blocked.assert_called_once_with(8)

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

    def test_is_app_error_and_close_all_dismiss_adb_application_error(self):
        controls = [
            (301, "Static", "The application was unable to start correctly (0xc0000142). Click OK to close the application."),
            (302, "Button", "OK"),
        ]
        with mock.patch.object(os_popups, "_class_name", return_value="#32770"), \
             mock.patch.object(os_popups, "_window_text", return_value="adb.exe - Application Error"), \
             mock.patch.object(os_popups, "_child_controls", return_value=controls):
            self.assertTrue(os_popups._is_app_error(300))

        visible = {300: True}
        posted = []

        def fake_enum(cb, lparam):
            cb(300, lparam)
            return True

        def fake_rect(hwnd, ref):
            rect_obj = ctypes.cast(ref, ctypes.POINTER(os_popups.W.RECT)).contents
            rect_obj.left, rect_obj.top, rect_obj.right, rect_obj.bottom = 100, 100, 480, 260
            return True

        def fake_post(hwnd, msg, wp, lp):
            posted.append((hwnd, msg, wp, lp))
            if hwnd == 302 and msg == os_popups.BM_CLICK:
                visible[300] = False

        fake_u = mock.MagicMock()
        fake_u.EnumWindows.side_effect = fake_enum
        fake_u.GetWindowRect.side_effect = fake_rect
        fake_u.IsWindowVisible.side_effect = lambda h: visible.get(h, False)
        fake_u.GetDlgCtrlID.return_value = 1
        fake_u.PostMessageW.side_effect = fake_post

        with mock.patch.object(os_popups, "_u", fake_u), \
             mock.patch.object(os_popups, "_exe_path", return_value="C:\\Windows\\System32\\csrss.exe"), \
             mock.patch.object(os_popups, "_class_name", return_value="#32770"), \
             mock.patch.object(os_popups, "_window_text", return_value="adb.exe - Application Error"), \
             mock.patch.object(os_popups, "_child_controls", return_value=controls), \
             mock.patch.object(os_popups.time, "sleep"), \
             mock.patch.object(os_popups.log, "log") as mock_log:
            closed = os_popups.close_all()

        self.assertEqual(closed, 1)
        self.assertIn((300, os_popups.WM_COMMAND, 1, 302), posted)
        self.assertIn((302, os_popups.BM_CLICK, 0, 0), posted)
        self.assertIn("Closed 1 adb.exe Application Error dialog(s)", [c.args[0] for c in mock_log.call_args_list])

    def test_close_all_dismisses_ldplayer_topup_and_promo_overlays_without_touching_main_or_settings(self):
        rects = {
            400: (0, 0, 1920, 1080),       # main LDPlayerMainFrame (must stay open!)
            401: (415, 155, 1430, 925),    # 1015x770 Top-Up via LDPlayer popup
            402: (0, 0, 1920, 1080),       # LDShadowBgFrame dimmed overlay
            403: (300, 200, 1000, 750),    # LDPlayerSettingFrame (must stay open!)
            404: (450, 200, 1250, 750),    # child CenterWebViewWindow inside LDPlayerMainFrame
            405: (5, 32, 1880, 1030),      # RenderWindow / TheRender inside LDPlayerMainFrame (must stay open!)
        }
        classes = {
            400: "LDPlayerMainFrame",
            401: "NewTopupDialog",
            402: "LDShadowBgFrame",
            403: "LDPlayerSettingFrame",
            404: "CenterWebViewWindow",
            405: "RenderWindow",
        }
        titles = {
            400: "Kuromi | Mochi",
            401: "Top-Up [ Clash of Clans ] via LDPlayer",
            402: "",
            403: "Settings",
            404: "",
            405: "TheRender",
        }
        visible = {k: True for k in rects}
        posted = []

        def fake_enum(cb, lparam):
            for hwnd in (400, 401, 402, 403):
                cb(hwnd, lparam)
            return True

        def fake_rect(hwnd, ref):
            l, t, r, b = rects[hwnd]
            rect_obj = ctypes.cast(ref, ctypes.POINTER(os_popups.W.RECT)).contents
            rect_obj.left, rect_obj.top, rect_obj.right, rect_obj.bottom = l, t, r, b
            return True

        def fake_post(hwnd, msg, wp, lp):
            posted.append((hwnd, msg))
            if hwnd == 401 and msg == os_popups.WM_CLOSE:
                visible[401] = False

        fake_u = mock.MagicMock()
        fake_u.EnumWindows.side_effect = fake_enum
        fake_u.GetWindowRect.side_effect = fake_rect
        fake_u.IsWindowVisible.side_effect = lambda h: visible.get(h, False)
        fake_u.PostMessageW.side_effect = fake_post

        children_400 = [
            (404, "CenterWebViewWindow", ""),
            (405, "RenderWindow", "TheRender"),
        ]
        with mock.patch.object(os_popups, "_u", fake_u), \
             mock.patch.object(os_popups, "_exe_path", return_value=r"C:\LDPlayer\LDPlayer9\dnplayer.exe"), \
             mock.patch.object(os_popups, "_class_name", side_effect=lambda h: classes[h]), \
             mock.patch.object(os_popups, "_window_text", side_effect=lambda h: titles[h]), \
             mock.patch.object(os_popups, "_child_controls", side_effect=lambda h: children_400 if h == 400 else []), \
             mock.patch.object(os_popups.time, "sleep"), \
             mock.patch.object(os_popups.log, "log") as mock_log:
            closed = os_popups.close_all()

        self.assertEqual(closed, 3)
        self.assertIn((401, os_popups.WM_CLOSE), posted)
        self.assertIn((402, os_popups.WM_CLOSE), posted)
        self.assertIn((404, os_popups.WM_CLOSE), posted)
        self.assertNotIn((400, os_popups.WM_CLOSE), posted)
        self.assertNotIn((403, os_popups.WM_CLOSE), posted)
        self.assertNotIn((405, os_popups.WM_CLOSE), posted)
        self.assertIn("Closed 3 LDPlayer promo pop-up(s) covering the screen", [c.args[0] for c in mock_log.call_args_list])

    def test_close_all_dismisses_maximized_ldplayer_broadscreen_topup_and_keeps_shadow_border(self):
        rects = {
            500: (0, 0, 1920, 1080),       # main LDPlayerMainFrame
            501: (0, 0, 1920, 1080),       # ldshadowwindow (frame shadow, must stay open!)
            502: (8, 36, 1890, 1020),      # full-viewport LDLDBroadScreenWndIE Top-Up overlay (> MAX_W/MAX_H!)
        }
        classes = {
            500: "LDPlayerMainFrame",
            501: "ldshadowwindow",
            502: "LDLDBroadScreenWndIE",
        }
        titles = {
            500: "Ashy | Mallow",
            501: "",
            502: "",
        }
        visible = {k: True for k in rects}
        posted = []

        def fake_enum(cb, lparam):
            for hwnd in (500, 501, 502):
                cb(hwnd, lparam)
            return True

        def fake_rect(hwnd, ref):
            l, t, r, b = rects[hwnd]
            rect_obj = ctypes.cast(ref, ctypes.POINTER(os_popups.W.RECT)).contents
            rect_obj.left, rect_obj.top, rect_obj.right, rect_obj.bottom = l, t, r, b
            return True

        def fake_post(hwnd, msg, wp, lp):
            posted.append((hwnd, msg))
            if hwnd == 502 and msg == os_popups.WM_CLOSE:
                visible[502] = False

        fake_u = mock.MagicMock()
        fake_u.EnumWindows.side_effect = fake_enum
        fake_u.GetWindowRect.side_effect = fake_rect
        fake_u.IsWindowVisible.side_effect = lambda h: visible.get(h, False)
        fake_u.PostMessageW.side_effect = fake_post

        with mock.patch.object(os_popups, "_u", fake_u), \
             mock.patch.object(os_popups, "_exe_path", return_value=r"C:\LDPlayer\LDPlayer9\dnplayer.exe"), \
             mock.patch.object(os_popups, "_class_name", side_effect=lambda h: classes[h]), \
             mock.patch.object(os_popups, "_window_text", side_effect=lambda h: titles[h]), \
             mock.patch.object(os_popups, "_child_controls", return_value=[]), \
             mock.patch.object(os_popups.time, "sleep"), \
             mock.patch.object(os_popups.log, "log"):
            closed = os_popups.close_all()

        self.assertEqual(closed, 1)
        self.assertIn((502, os_popups.WM_CLOSE), posted)
        self.assertNotIn((500, os_popups.WM_CLOSE), posted)
        self.assertNotIn((501, os_popups.WM_CLOSE), posted)


if __name__ == "__main__":
    unittest.main()
