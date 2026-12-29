import base64
import json
import os
import subprocess
import tempfile
import unittest
from unittest import mock

from macroribai import licensing
from tools import license_keys


def _sign_with_node_webcrypto(payload: dict, pkcs8_b64: str) -> dict:
    """Sign `payload` using the same canonical JSON + WebCrypto Ed25519 logic as Cloudflare Worker."""
    canonical = json.dumps(payload, sort_keys=True, separators=(",", ":"))
    js = (
        "const pkcs8=Uint8Array.from(atob(process.env.K),c=>c.charCodeAt(0));"
        "const key=await crypto.subtle.importKey('pkcs8',pkcs8,{name:'Ed25519'},false,['sign']);"
        "const sig=await crypto.subtle.sign('Ed25519',key,new TextEncoder().encode(process.env.M));"
        "console.log(Buffer.from(sig).toString('base64'));"
    )
    env = dict(os.environ, K=pkcs8_b64, M=canonical)
    res = subprocess.run(["node", "--input-type=module", "-e", js], env=env, capture_output=True, text=True, check=True)
    return {"payload": payload, "signature": res.stdout.strip()}


class LicensingSecurityTests(unittest.TestCase):
    def setUp(self):
        self.priv_b64, self.pub_b64 = license_keys.generate_keypair_b64()
        self.hwid = "mr1-" + ("a1b2c3d4" * 5)

    def _with_temp_env(self):
        return tempfile.TemporaryDirectory()

    def test_cross_runtime_ed25519_activation_and_tamper_rejection(self):
        with self._with_temp_env() as tmp, \
             mock.patch.object(licensing, "LICENSE_SERVER_URL", "https://lic.example.workers.dev"), \
             mock.patch.object(licensing, "PUBLIC_KEY_B64", self.pub_b64), \
             mock.patch.object(licensing, "machine_hwid", return_value=self.hwid), \
             mock.patch.object(licensing, "_license_file_path", return_value=os.path.join(tmp, "license.json")), \
             mock.patch.object(licensing, "_active_state", [None]), \
             mock.patch.object(licensing, "_floor_server_time", [0]), \
             mock.patch.object(licensing, "_floor_mono", [0.0]):
            def fake_post(endpoint, body, **_kw):
                self.assertEqual(endpoint, "/api/activate")
                payload = {
                    "v": 1,
                    "code_hint": "MR-BETA...9Q4P",
                    "hwid": body["hwid"],
                    "plan": "weekly",
                    "expires_at": 2_000_000_000 + 7 * 86400,
                    "max_bots": 0,
                    "issued_at": 2_000_000_000,
                    "server_time": 2_000_000_000,
                    "nonce": body["nonce"],
                }
                env = _sign_with_node_webcrypto(payload, self.priv_b64)
                return 200, {"ok": True, **env}

            with mock.patch.object(licensing, "_post_json", side_effect=fake_post), \
                 mock.patch.object(licensing.time, "time", return_value=2_000_000_010.0):
                ok, msg, state = licensing.activate("mr-beta-1111-9q4p")

            self.assertTrue(ok, msg)
            self.assertIsNotNone(state)
            self.assertEqual(state.plan, "weekly")
            self.assertIn("Weekly", state.plan_summary())

            # Tampering expires_at must fail Ed25519 verification
            tampered_env = {"payload": dict(state.payload, expires_at=2_099_999_999), "signature": state.signature}
            with self.assertRaises(licensing.LicenseError):
                licensing.verify_envelope(tampered_env, expected_hwid=self.hwid, pub_b64=self.pub_b64)

            # Copying the license file to a different PC HWID must fail
            with self.assertRaises(licensing.LicenseError):
                licensing.verify_envelope({"payload": state.payload, "signature": state.signature},
                                          expected_hwid="mr1-other-pc", pub_b64=self.pub_b64)

            # Replay attack (different nonce) must fail
            with self.assertRaises(licensing.LicenseError):
                licensing.verify_envelope({"payload": state.payload, "signature": state.signature},
                                          expected_hwid=self.hwid, expected_nonce="wrong-nonce", pub_b64=self.pub_b64)

    def test_startup_requires_online_even_after_offline_reboot_and_clock_rewind(self):
        with self._with_temp_env() as tmp, \
             mock.patch.object(licensing, "LICENSE_SERVER_URL", "https://lic.example.workers.dev"), \
             mock.patch.object(licensing, "PUBLIC_KEY_B64", self.pub_b64), \
             mock.patch.object(licensing, "machine_hwid", return_value=self.hwid), \
             mock.patch.object(licensing, "_license_file_path", return_value=os.path.join(tmp, "license.json")), \
             mock.patch.object(licensing, "_active_state", [None]), \
             mock.patch.object(licensing, "_floor_server_time", [0]), \
             mock.patch.object(licensing, "_floor_mono", [0.0]):
            now = 2_000_000_000
            payload = {
                "v": 1, "code_hint": "MR-1DAY...AAAA", "hwid": self.hwid, "plan": "1d",
                "expires_at": now + 86400, "max_bots": 0, "issued_at": now,
                "server_time": now + 60, "nonce": "nonce12345",
            }
            env = _sign_with_node_webcrypto(payload, self.priv_b64)
            licensing._save_license("MR-1DAY-TEST-AAAA", env, payload["server_time"])

            # Attacker unplugs internet, rewinds Windows clock, and reboots PC
            with mock.patch.object(licensing.time, "time", return_value=float(now - 864000)), \
                 mock.patch.object(licensing.time, "monotonic", return_value=12.0), \
                 mock.patch.object(licensing, "_post_json", side_effect=OSError("offline")):
                ok, msg, _ = licensing.startup_verify()

            self.assertFalse(ok)
            self.assertIn("internet", msg.lower())
            # Valid saved code is preserved on transient offline errors (not deleted)
            self.assertEqual(licensing.saved_code(), "MR-1DAY-TEST-AAAA")

    def test_clock_rollback_and_midrun_offline_grace_enforced_in_runtime_guard(self):
        with self._with_temp_env() as tmp, \
             mock.patch.object(licensing, "LICENSE_SERVER_URL", "https://lic.example.workers.dev"), \
             mock.patch.object(licensing, "PUBLIC_KEY_B64", self.pub_b64), \
             mock.patch.object(licensing, "machine_hwid", return_value=self.hwid), \
             mock.patch.object(licensing, "_license_file_path", return_value=os.path.join(tmp, "license.json")), \
             mock.patch.object(licensing, "_floor_server_time", [0]), \
             mock.patch.object(licensing, "_floor_mono", [0.0]):
            server_t = 2_000_000_000
            payload = {
                "v": 1, "code_hint": "MR-1DAY...BBBB", "hwid": self.hwid, "plan": "1d",
                "expires_at": server_t + 3600, "max_bots": 2, "issued_at": server_t,
                "server_time": server_t, "nonce": "nonce99999",
            }
            env = _sign_with_node_webcrypto(payload, self.priv_b64)
            licensing._save_license("MR-1DAY-TEST-BBBB", env, server_t)
            st = licensing.LicenseState("MR-1DAY-TEST-BBBB", "MR-1DAY...BBBB", "1d", self.hwid, server_t + 3600, 2, server_t, 100.0, payload, env["signature"])

            with mock.patch.object(licensing, "_active_state", [st]), \
                 mock.patch.object(licensing, "_running_bot_count", return_value=1), \
                 mock.patch.object(licensing, "_post_json", side_effect=OSError("offline")):
                # Rewinding Windows clock mid-run while still inside 15m monotonic grace works
                with mock.patch.object(licensing.time, "monotonic", return_value=160.0), \
                     mock.patch.object(licensing.time, "time", return_value=float(server_t - 50000)):
                    licensing.runtime_guard()

                # Once monotonic elapsed > OFFLINE_GRACE_SECONDS (15m), even rewound clock triggers online re-verify & fails closed
                with mock.patch.object(licensing.time, "monotonic", return_value=float(100.0 + licensing.OFFLINE_GRACE_SECONDS + 30)), \
                     mock.patch.object(licensing.time, "time", return_value=float(server_t - 50000)):
                    with self.assertRaises(licensing.LicenseError) as ctx:
                        licensing.runtime_guard()
                    self.assertIn("internet", str(ctx.exception).lower())

                # Once monotonic elapsed passes expires_at, rewound clock is rejected as expired
                with mock.patch.object(licensing.time, "monotonic", return_value=float(100.0 + 3700)), \
                     mock.patch.object(licensing.time, "time", return_value=float(server_t - 50000)):
                    with self.assertRaises(licensing.LicenseError) as ctx2:
                        licensing.runtime_guard()
                    self.assertIn("expired", str(ctx2.exception).lower())

    def test_flow_assert_licensing_integrity_blocks_spoofed_licensing_module(self):
        from macroribai.bot import flow

        with mock.patch.object(flow, "__file__", r"C:\App\macroribai\bot\flow.cp310-win_amd64.pyd"):
            # Drop-in spoofed licensing.py fails even if it pretends COMPILED_REQUIRED=True
            with mock.patch.object(licensing, "__file__", r"C:\App\macroribai\licensing.py"), \
                 mock.patch.object(licensing, "COMPILED_REQUIRED", True), \
                 mock.patch.object(licensing, "LICENSE_SERVER_URL", flow._EXPECTED_LIC_URL), \
                 mock.patch.object(licensing, "PUBLIC_KEY_B64", flow._EXPECTED_LIC_PUBKEY):
                with self.assertRaises(licensing.LicenseError):
                    flow._assert_licensing_integrity()

            # Valid .pyd licensing with altered PUBLIC_KEY_B64 also fails
            with mock.patch.object(licensing, "__file__", r"C:\App\macroribai\licensing.cp310-win_amd64.pyd"), \
                 mock.patch.object(licensing, "COMPILED_REQUIRED", True), \
                 mock.patch.object(licensing, "LICENSE_SERVER_URL", flow._EXPECTED_LIC_URL), \
                 mock.patch.object(licensing, "PUBLIC_KEY_B64", "ZmFrZS1rZXk="):
                with self.assertRaises(licensing.LicenseError):
                    flow._assert_licensing_integrity()

            # Genuine .pyd licensing + matching server/key passes
            with mock.patch.object(licensing, "__file__", r"C:\App\macroribai\licensing.cp310-win_amd64.pyd"), \
                 mock.patch.object(licensing, "COMPILED_REQUIRED", True), \
                 mock.patch.object(licensing, "LICENSE_SERVER_URL", flow._EXPECTED_LIC_URL), \
                 mock.patch.object(licensing, "PUBLIC_KEY_B64", flow._EXPECTED_LIC_PUBKEY), \
                 mock.patch.object(licensing, "binary_integrity_ok", return_value=True):
                flow._assert_licensing_integrity()

    def test_packaged_build_fails_closed_when_unconfigured_and_enforces_max_bots(self):
        with mock.patch.object(licensing, "LICENSE_SERVER_URL", ""), \
             mock.patch.object(licensing, "PUBLIC_KEY_B64", ""):
            with mock.patch.object(licensing.config, "get", return_value=True):
                ok, _msg, _ = licensing.startup_verify()
                self.assertFalse(ok)
            with mock.patch.object(licensing.config, "get", return_value=False):
                ok_dev, _msg_dev, _ = licensing.startup_verify()
                self.assertTrue(ok_dev)

        # Max simultaneous bots check inside runtime_guard()
        payload = {"v": 1, "hwid": self.hwid, "plan": "1d", "expires_at": None, "max_bots": 1, "server_time": 2_000_000_000, "nonce": "abc12345"}
        env = _sign_with_node_webcrypto(payload, self.priv_b64)
        st = licensing.LicenseState("MR-TEST", "MR-TEST", "1d", self.hwid, None, 1, 2_000_000_000, 100.0, payload, env["signature"])
        with mock.patch.object(licensing, "LICENSE_SERVER_URL", "https://lic.example.workers.dev"), \
             mock.patch.object(licensing, "PUBLIC_KEY_B64", self.pub_b64), \
             mock.patch.object(licensing, "machine_hwid", return_value=self.hwid), \
             mock.patch.object(licensing, "_active_state", [st]), \
             mock.patch.object(licensing, "_floor_server_time", [2_000_000_000]), \
             mock.patch.object(licensing, "_floor_mono", [100.0]), \
             mock.patch.object(licensing.time, "monotonic", return_value=110.0), \
             mock.patch.object(licensing.time, "time", return_value=2_000_000_010.0), \
             mock.patch.object(licensing, "_running_bot_count", return_value=2):
            with self.assertRaises(licensing.LicenseError):
                licensing.runtime_guard()

    def test_license_dialog_and_settings_about_render_with_integer_fonts(self):
        import customtkinter as ctk
        from macroribai.ui.license_dialog import LicenseDialog
        from macroribai.ui.settings import SettingsWindow

        root = ctk.CTk()
        root.withdraw()
        try:
            with mock.patch.object(licensing, "current_state", return_value=None), \
                 mock.patch.object(licensing, "saved_code", return_value=""), \
                 mock.patch.object(licensing, "is_trial_available", return_value=True):
                dlg = LicenseDialog(root, status_message="Test status", allow_cancel=False)
                dlg.update_idletasks()
                self.assertIsNotNone(dlg.trial_btn)
                dlg._hide_trial_option()
                self.assertIsNone(dlg.trial_btn)
                dlg.destroy()

            fake_state = licensing.LicenseState("MR-TEST", "MR-TEST", "lifetime", self.hwid, None, 0, 2_000_000_000, 100.0, {}, "sig")
            with mock.patch.object(licensing, "current_state", return_value=fake_state), \
                 mock.patch.object(licensing, "saved_code", return_value="MR-TEST"):
                dlg2 = LicenseDialog(root, status_message="", allow_cancel=True)
                dlg2.update_idletasks()
                self.assertIsNone(dlg2.trial_btn)
                self.assertEqual(dlg2.entry.get(), "")
                dlg2.destroy()

            with mock.patch.object(licensing, "current_state", return_value=None), \
                 mock.patch.object(licensing, "saved_code", return_value=""):
                win = SettingsWindow(root)
                win.show_page("About")
                win.update_idletasks()
                win.destroy()
        finally:
            root.destroy()

    def test_license_dialog_allows_close_while_busy_and_recovers_from_thread_error(self):
        import threading
        import time
        import customtkinter as ctk
        from macroribai.ui.license_dialog import LicenseDialog

        root = ctk.CTk()
        root.withdraw()
        try:
            gate = threading.Event()

            def slow_trial():
                gate.wait(timeout=2.0)
                return False, "Cancelled", None

            with mock.patch.object(licensing, "current_state", return_value=None), \
                 mock.patch.object(licensing, "saved_code", return_value=""), \
                 mock.patch.object(licensing, "is_trial_available", return_value=True), \
                 mock.patch.object(licensing, "activate_trial", side_effect=slow_trial):
                dlg = LicenseDialog(root, allow_cancel=False)
                dlg._start_trial()
                self.assertTrue(dlg._busy)
                # Exit / close must work immediately even while a verification call is in flight
                dlg._on_close()
                self.assertTrue(dlg._closed)
                self.assertIsNone(dlg.activated_state)
                self.assertFalse(dlg.winfo_exists())
                gate.set()

            def boom_trial():
                raise RuntimeError("boom")

            with mock.patch.object(licensing, "current_state", return_value=None), \
                 mock.patch.object(licensing, "saved_code", return_value=""), \
                 mock.patch.object(licensing, "is_trial_available", return_value=True), \
                 mock.patch.object(licensing, "activate_trial", side_effect=boom_trial):
                dlg2 = LicenseDialog(root, allow_cancel=False)
                dlg2._start_trial()
                for _ in range(40):
                    root.update()
                    if not dlg2._busy:
                        break
                    time.sleep(0.02)
                self.assertFalse(dlg2._busy)
                self.assertIn("boom", dlg2.status_lbl.cget("text"))
                self.assertEqual(dlg2.activate_btn.cget("state"), "normal")
                dlg2._on_close()
        finally:
            root.destroy()

    def test_is_trial_available_checks_local_state_and_server_status(self):
        fake_state = licensing.LicenseState("MR-TEST", "MR-TEST", "1d", self.hwid, None, 0, 2_000_000_000, 100.0, {}, "sig")
        with mock.patch.object(licensing, "current_state", return_value=fake_state):
            self.assertFalse(licensing.is_trial_available())
        with mock.patch.object(licensing, "current_state", return_value=None), \
             mock.patch.object(licensing, "saved_code", return_value="MR-TRY-XXXX-YYYY"):
            self.assertFalse(licensing.is_trial_available())
        with mock.patch.object(licensing, "current_state", return_value=None), \
             mock.patch.object(licensing, "saved_code", return_value=""), \
             mock.patch.object(licensing, "LICENSE_SERVER_URL", "https://lic.example.workers.dev"), \
             mock.patch.object(licensing, "PUBLIC_KEY_B64", self.pub_b64), \
             mock.patch.object(licensing, "_post_json", return_value=(200, {"ok": True, "available": False})):
            self.assertFalse(licensing.is_trial_available())
        with mock.patch.object(licensing, "current_state", return_value=None), \
             mock.patch.object(licensing, "saved_code", return_value=""), \
             mock.patch.object(licensing, "LICENSE_SERVER_URL", "https://lic.example.workers.dev"), \
             mock.patch.object(licensing, "PUBLIC_KEY_B64", self.pub_b64), \
             mock.patch.object(licensing, "_post_json", return_value=(200, {"ok": True, "available": True})):
            self.assertTrue(licensing.is_trial_available())

    def test_activate_trial_claims_and_handles_already_used(self):
        with self._with_temp_env() as tmp, \
             mock.patch.object(licensing, "LICENSE_SERVER_URL", "https://lic.example.workers.dev"), \
             mock.patch.object(licensing, "PUBLIC_KEY_B64", self.pub_b64), \
             mock.patch.object(licensing, "machine_hwid", return_value=self.hwid), \
             mock.patch.object(licensing, "_license_file_path", return_value=os.path.join(tmp, "license.json")), \
             mock.patch.object(licensing, "_active_state", [None]), \
             mock.patch.object(licensing, "_floor_server_time", [0]), \
             mock.patch.object(licensing, "_floor_mono", [0.0]):
            now = 2_000_000_000

            def fake_post(endpoint, body, server_url=None, timeout=7.0):
                self.assertEqual(endpoint, "/api/trial")
                self.assertEqual(body["hwid"], self.hwid)
                payload = {
                    "v": 1, "code_hint": "MR-TRY-...ABCD", "hwid": self.hwid, "plan": "trial",
                    "expires_at": now + 3 * 86400, "max_bots": 0, "issued_at": now,
                    "server_time": now, "nonce": body["nonce"],
                }
                env = _sign_with_node_webcrypto(payload, self.priv_b64)
                return 200, {"ok": True, "code": "MR-TRY-1234-ABCD", **env}

            with mock.patch.object(licensing, "_post_json", side_effect=fake_post), \
                 mock.patch.object(licensing.time, "time", return_value=float(now)):
                ok, msg, state = licensing.activate_trial()

            self.assertTrue(ok, msg)
            self.assertEqual(state.plan, "trial")
            self.assertEqual(licensing.saved_code(), "MR-TRY-1234-ABCD")

            # Subsequent claim rejected as trial_used
            with mock.patch.object(licensing, "_post_json", return_value=(403, {"ok": False, "error": "trial_used", "message": "3-Day Free Trial has already been used on this PC."})):
                ok2, msg2, st2 = licensing.activate_trial()
            self.assertFalse(ok2)
            self.assertIsNone(st2)
            self.assertIn("already been used", msg2.lower())

    def test_startup_verify_auto_starts_trial_on_first_launch_and_blocks_after_used(self):
        with self._with_temp_env() as tmp, \
             mock.patch.object(licensing, "LICENSE_SERVER_URL", "https://lic.example.workers.dev"), \
             mock.patch.object(licensing, "PUBLIC_KEY_B64", self.pub_b64), \
             mock.patch.object(licensing, "machine_hwid", return_value=self.hwid), \
             mock.patch.object(licensing, "_license_file_path", return_value=os.path.join(tmp, "license.json")), \
             mock.patch.object(licensing, "_active_state", [None]), \
             mock.patch.object(licensing, "_floor_server_time", [0]), \
             mock.patch.object(licensing, "_floor_mono", [0.0]):
            now = 2_000_000_000

            def fake_trial(endpoint, body, server_url=None, timeout=7.0):
                self.assertEqual(endpoint, "/api/trial")
                self.assertIn("device_label", body)
                self.assertIn("app_version", body)
                payload = {
                    "v": 1, "code_hint": "MR-TRY-...AUTO", "hwid": self.hwid, "plan": "trial",
                    "expires_at": now + 3 * 86400, "max_bots": 0, "issued_at": now,
                    "server_time": now, "nonce": body["nonce"],
                }
                env = _sign_with_node_webcrypto(payload, self.priv_b64)
                return 200, {"ok": True, "code": "MR-TRY-AUTO-1234", **env}

            with mock.patch.object(licensing, "_post_json", side_effect=fake_trial), \
                 mock.patch.object(licensing.time, "time", return_value=float(now)):
                ok, msg, st = licensing.startup_verify()
            self.assertTrue(ok, msg)
            self.assertEqual(st.plan, "trial")
            self.assertEqual(licensing.saved_code(), "MR-TRY-AUTO-1234")

            # Simulate expired/deleted license.json when trial was already used on this PC
            licensing.clear_saved_license()
            with mock.patch.object(licensing, "_post_json", return_value=(403, {"ok": False, "error": "trial_used", "message": "3-Day Free Trial has already been used on this PC."})):
                ok2, msg2, st2 = licensing.startup_verify()
            self.assertFalse(ok2)
            self.assertIsNone(st2)
            self.assertIn("already been used", msg2.lower())

    def test_start_heartbeat_checks_immediately_refreshes_time_and_stops_on_revoke(self):
        import threading
        import time

        with self._with_temp_env() as tmp, \
             mock.patch.object(licensing, "LICENSE_SERVER_URL", "https://lic.example.workers.dev"), \
             mock.patch.object(licensing, "PUBLIC_KEY_B64", self.pub_b64), \
             mock.patch.object(licensing, "machine_hwid", return_value=self.hwid), \
             mock.patch.object(licensing, "_license_file_path", return_value=os.path.join(tmp, "license.json")), \
             mock.patch.object(licensing, "_floor_server_time", [0]), \
             mock.patch.object(licensing, "_floor_mono", [0.0]):
            now = 2_000_000_000
            old_payload = {
                "v": 1, "code_hint": "MR-WEEK...1111", "hwid": self.hwid, "plan": "weekly",
                "expires_at": now + 3600, "max_bots": 0, "issued_at": now,
                "server_time": now, "nonce": "nonce_old",
            }
            old_env = _sign_with_node_webcrypto(old_payload, self.priv_b64)
            licensing._save_license("MR-WEEK-TEST-1111", old_env, now)
            old_state = licensing.LicenseState(
                "MR-WEEK-TEST-1111", "MR-WEEK...1111", "weekly", self.hwid,
                now + 3600, 0, now, 100.0, old_payload, old_env["signature"],
            )

            # 1) Server extended expiry (e.g. edited on /admin): immediate background check updates cached state
            extended_exp = now + 7 * 86400
            checked = threading.Event()
            orig_verify = licensing.verify_online

            def fake_extended(endpoint, body, server_url=None, timeout=7.0):
                self.assertEqual(endpoint, "/api/verify")
                payload = {
                    "v": 1, "code_hint": "MR-WEEK...1111", "hwid": self.hwid, "plan": "weekly",
                    "expires_at": extended_exp, "max_bots": 0, "issued_at": now,
                    "server_time": now + 5, "nonce": body["nonce"],
                }
                return 200, {"ok": True, **_sign_with_node_webcrypto(payload, self.priv_b64)}

            def wrapped_verify(*args, **kwargs):
                try:
                    return orig_verify(*args, **kwargs)
                finally:
                    checked.set()

            stop1 = threading.Event()
            revoked1 = []
            with mock.patch.object(licensing, "_active_state", [old_state]), \
                 mock.patch.object(licensing, "_post_json", side_effect=fake_extended), \
                 mock.patch.object(licensing, "verify_online", side_effect=wrapped_verify), \
                 mock.patch.object(licensing.time, "time", return_value=float(now + 5)):
                licensing.start_heartbeat(stop1, on_revoked=revoked1.append, check_immediately=True)
                self.assertTrue(checked.wait(timeout=3.0))
                self.assertFalse(stop1.is_set())
                self.assertEqual(revoked1, [])
                self.assertEqual(licensing.current_state().expires_at, extended_exp)
                stop1.set()

            # 2) Server revoked or expired the code on /admin: stops immediately on Play
            licensing._save_license("MR-WEEK-TEST-1111", old_env, now)
            stop2 = threading.Event()
            revoked2 = []
            revoked_done = threading.Event()

            def on_rev(reason):
                revoked2.append(reason)
                revoked_done.set()

            with mock.patch.object(licensing, "_active_state", [old_state]), \
                 mock.patch.object(licensing, "_post_json", return_value=(403, {"ok": False, "error": "expired", "message": "Access code has expired."})):
                licensing.start_heartbeat(stop2, on_revoked=on_rev, check_immediately=True)
                self.assertTrue(revoked_done.wait(timeout=2.0))
                self.assertTrue(stop2.is_set())
                self.assertEqual(revoked2, ["Access code has expired."])

    def test_refresh_status_recovers_bound_license_and_dialog_refresh_button(self):
        import time
        import customtkinter as ctk
        from macroribai.ui.license_dialog import LicenseDialog

        now = int(time.time())
        seen_endpoints = []

        def fake_post(endpoint, body, server_url=None, timeout=7.0):
            seen_endpoints.append(endpoint)
            self.assertEqual(endpoint, "/api/refresh")
            payload = {
                "v": 1, "code_hint": "MR-MVL7...JQUC", "hwid": self.hwid, "plan": "1d",
                "expires_at": now + 86400, "max_bots": 0, "issued_at": now,
                "server_time": now, "nonce": body["nonce"],
            }
            return 200, {"ok": True, "code": "MR-MVL7-8WF2-JQUC", **_sign_with_node_webcrypto(payload, self.priv_b64)}

        with mock.patch.object(licensing, "LICENSE_SERVER_URL", "https://lic.example.workers.dev"), \
             mock.patch.object(licensing, "PUBLIC_KEY_B64", self.pub_b64), \
             mock.patch.object(licensing, "machine_hwid", return_value=self.hwid), \
             mock.patch.object(licensing, "_active_state", [None]), \
             mock.patch.object(licensing, "_floor_server_time", [0]), \
             mock.patch.object(licensing, "_floor_mono", [0.0]), \
             mock.patch.object(licensing, "_post_json", side_effect=fake_post), \
             mock.patch.object(licensing.time, "time", return_value=float(now)):
            ok, msg, st = licensing.refresh_status("")
            self.assertTrue(ok, msg)
            self.assertEqual(seen_endpoints, ["/api/refresh"])
            self.assertIsNotNone(st)
            self.assertEqual(st.code, "MR-MVL7-8WF2-JQUC")

        # UI test: Refresh reveals 3-Day Free Trial when server reports trial_available,
        # and activates/closes cleanly when server returns an active state.
        root = ctk.CTk()
        root.withdraw()
        try:
            responses = [
                (False, "3-Day Free Trial is available on this PC.", None),
                (True, "Activated: 1D (23h 59m left)", st),
            ]

            def next_refresh(_code=""):
                return responses.pop(0)

            with mock.patch.object(licensing, "current_state", return_value=None), \
                 mock.patch.object(licensing, "saved_code", return_value=""), \
                 mock.patch.object(licensing, "is_trial_available", return_value=False), \
                 mock.patch.object(licensing, "refresh_status", side_effect=next_refresh):
                dlg = LicenseDialog(root, status_message="Expired.", allow_cancel=False)
                dlg.update_idletasks()
                self.assertIsNotNone(dlg.refresh_btn)
                deadline = time.monotonic() + 2.0
                while dlg.trial_btn is not None and time.monotonic() < deadline:
                    root.update()
                    time.sleep(0.02)
                self.assertIsNone(dlg.trial_btn)

                dlg._refresh()
                deadline = time.monotonic() + 2.0
                while dlg.trial_btn is None and time.monotonic() < deadline:
                    root.update()
                    time.sleep(0.02)
                self.assertIsNotNone(dlg.trial_btn)

                dlg._refresh()
                deadline = time.monotonic() + 2.0
                while dlg.activated_state is None and time.monotonic() < deadline:
                    root.update()
                    time.sleep(0.02)
                self.assertEqual(dlg.activated_state.code, "MR-MVL7-8WF2-JQUC")
        finally:
            root.destroy()

    def test_startup_verify_auto_recovers_bound_license_without_manual_refresh(self):
        now = 2_000_000_000

        def fake_endpoints(endpoint, body, server_url=None, timeout=7.0):
            if endpoint == "/api/trial":
                return 409, {"ok": False, "error": "trial_used", "message": "3-Day Free Trial has already been used on this PC."}
            if endpoint == "/api/verify":
                return 403, {"ok": False, "error": "revoked", "message": "Access code revoked."}
            if endpoint == "/api/refresh":
                payload = {
                    "v": 1, "code_hint": "MR-LIFE...1234", "hwid": self.hwid, "plan": "lifetime",
                    "expires_at": None, "max_bots": 0, "issued_at": now,
                    "server_time": now, "nonce": body["nonce"],
                }
                return 200, {"ok": True, "code": "MR-LIFE-AUTO-1234", **_sign_with_node_webcrypto(payload, self.priv_b64)}
            raise AssertionError(f"Unexpected endpoint {endpoint}")

        with self._with_temp_env() as tmp, \
             mock.patch.object(licensing, "LICENSE_SERVER_URL", "https://lic.example.workers.dev"), \
             mock.patch.object(licensing, "PUBLIC_KEY_B64", self.pub_b64), \
             mock.patch.object(licensing, "machine_hwid", return_value=self.hwid), \
             mock.patch.object(licensing, "_license_file_path", return_value=os.path.join(tmp, "license.json")), \
             mock.patch.object(licensing, "_active_state", [None]), \
             mock.patch.object(licensing, "_floor_server_time", [0]), \
             mock.patch.object(licensing, "_floor_mono", [0.0]), \
             mock.patch.object(licensing, "_post_json", side_effect=fake_endpoints), \
             mock.patch.object(licensing.time, "time", return_value=float(now)):
            # 1) Missing license.json when trial already used, but server has active Lifetime license
            ok, msg, st = licensing.startup_verify()
            self.assertTrue(ok, msg)
            self.assertIsNotNone(st)
            self.assertEqual(st.code, "MR-LIFE-AUTO-1234")
            self.assertEqual(licensing.saved_code(), "MR-LIFE-AUTO-1234")

            # 2) Stale/revoked saved code replaced by another active bound code on the server
            old_payload = {
                "v": 1, "code_hint": "MR-OLD...0000", "hwid": self.hwid, "plan": "trial",
                "expires_at": now + 3600, "max_bots": 0, "issued_at": now,
                "server_time": now, "nonce": "nonce_old",
            }
            licensing._save_license("MR-OLD-0000-0000", _sign_with_node_webcrypto(old_payload, self.priv_b64), now)
            licensing._active_state[0] = None
            ok2, msg2, st2 = licensing.startup_verify()
            self.assertTrue(ok2, msg2)
            self.assertIsNotNone(st2)
            self.assertEqual(st2.code, "MR-LIFE-AUTO-1234")

    def test_verify_before_start_rejects_revoked_even_within_offline_grace(self):
        import time

        self.assertLessEqual(licensing.HEARTBEAT_SECONDS, 30)
        now = int(time.time())
        payload = {
            "v": 1, "code_hint": "MR-REV...1111", "hwid": self.hwid, "plan": "weekly",
            "expires_at": now + 86400, "max_bots": 0, "issued_at": now,
            "server_time": now, "nonce": "revtestnonce1234",
        }
        env = _sign_with_node_webcrypto(payload, self.priv_b64)
        st = licensing._state_from_payload("MR-REV-TEST-1111", env, payload)
        licensing._save_license("MR-REV-TEST-1111", env, now)

        with mock.patch.object(licensing, "LICENSE_SERVER_URL", "https://lic.example.workers.dev"), \
             mock.patch.object(licensing, "PUBLIC_KEY_B64", self.pub_b64), \
             mock.patch.object(licensing, "machine_hwid", return_value=self.hwid), \
             mock.patch.object(licensing, "_active_state", [st]), \
             mock.patch.object(licensing, "_floor_server_time", [now]), \
             mock.patch.object(licensing, "_floor_mono", [100.0]), \
             mock.patch.object(licensing.time, "monotonic", return_value=105.0), \
             mock.patch.object(licensing.time, "time", return_value=float(now + 5)), \
             mock.patch.object(
                 licensing,
                 "_post_json",
                 return_value=(403, {"ok": False, "error": "revoked", "message": "Access code has been revoked."}),
             ):
            with self.assertRaises(licensing.LicenseError) as ctx:
                licensing.verify_before_start()
            self.assertIn("revoked", str(ctx.exception).lower())
            self.assertIsNone(licensing.current_state())

    def test_net_urlopen_falls_back_to_certifi_only_on_cert_verify_failure(self):
        import io
        import ssl
        import urllib.error
        from macroribai import net

        class _Resp(io.BytesIO):
            status = 200
            def __enter__(self):
                return self
            def __exit__(self, *_a):
                self.close()

        cert_err = urllib.error.URLError(ssl.SSLCertVerificationError("certificate has expired"))
        fake_ctx = ssl.create_default_context()
        calls = []

        def fake_urlopen(req, timeout=7.0, context=None):
            calls.append((timeout, context))
            if context is None:
                raise cert_err
            return _Resp(b'{"ok": true}')

        with mock.patch.object(net.urllib.request, "urlopen", side_effect=fake_urlopen), \
             mock.patch.object(net, "_certifi_context", return_value=fake_ctx):
            status, data = licensing._post_json("/api/refresh", {"hwid": "x" * 20}, server_url="https://lic.example.workers.dev")
        self.assertEqual(status, 200)
        self.assertTrue(data["ok"])
        self.assertEqual(len(calls), 2)
        self.assertIsNone(calls[0][1])
        self.assertIs(calls[1][1], fake_ctx)

        # Non-certificate network errors must NOT trigger a second retry
        with mock.patch.object(net.urllib.request, "urlopen", side_effect=OSError("network down")) as mocked:
            with self.assertRaises(OSError):
                net.urlopen("https://lic.example.workers.dev", timeout=3.0)
        self.assertEqual(mocked.call_count, 1)

    def test_heartbeat_and_runtime_guard_recover_when_license_file_is_missing(self):
        import threading
        import time

        now = int(time.time())
        with self._with_temp_env() as tmp, \
             mock.patch.object(licensing, "LICENSE_SERVER_URL", "https://lic.example.workers.dev"), \
             mock.patch.object(licensing, "PUBLIC_KEY_B64", self.pub_b64), \
             mock.patch.object(licensing, "machine_hwid", return_value=self.hwid), \
             mock.patch.object(licensing, "_license_file_path", return_value=os.path.join(tmp, "license.json")), \
             mock.patch.object(licensing, "_active_state", [None]), \
             mock.patch.object(licensing, "_floor_server_time", [now]), \
             mock.patch.object(licensing, "_floor_mono", [100.0]):
            def fake_post(endpoint, body, server_url=None, timeout=7.0):
                payload = {
                    "v": 1, "code_hint": "MR-LIFE...5678", "hwid": self.hwid, "plan": "lifetime",
                    "expires_at": None, "max_bots": 0, "issued_at": now,
                    "server_time": now + 10, "nonce": body["nonce"],
                }
                env = _sign_with_node_webcrypto(payload, self.priv_b64)
                return 200, {"ok": True, "code": "MR-LIFE-RECV-5678", **env}

            # 1) Missing license.json + current_state() None -> heartbeat recovers silently via /api/refresh
            revoked = []
            stop_ev = threading.Event()
            done_ev = threading.Event()

            def tracked_post(endpoint, body, server_url=None, timeout=7.0):
                try:
                    return fake_post(endpoint, body, server_url=server_url, timeout=timeout)
                finally:
                    done_ev.set()

            with mock.patch.object(licensing, "_post_json", side_effect=tracked_post), \
                 mock.patch.object(licensing, "_running_bot_count", return_value=1), \
                 mock.patch.object(licensing.time, "monotonic", return_value=100.0):
                licensing.start_heartbeat(stop_ev, on_revoked=revoked.append, check_immediately=True)
                self.assertTrue(done_ev.wait(timeout=5.0), "heartbeat initial check did not finish")
                deadline = time.time() + 2.0
                while licensing.saved_code() != "MR-LIFE-RECV-5678" and time.time() < deadline:
                    time.sleep(0.02)
                stop_ev.set()
            self.assertEqual(revoked, [])
            self.assertEqual(licensing.saved_code(), "MR-LIFE-RECV-5678")

            # 2) Deleted license.json while in-memory state exists -> runtime_guard past offline grace recovers cleanly
            os.remove(os.path.join(tmp, "license.json"))
            self.assertEqual(licensing.saved_code(), "")
            with mock.patch.object(licensing, "_post_json", side_effect=fake_post), \
                 mock.patch.object(licensing, "_running_bot_count", return_value=1), \
                 mock.patch.object(licensing.time, "monotonic", return_value=float(100.0 + licensing.OFFLINE_GRACE_SECONDS + 30)):
                licensing.runtime_guard()
            self.assertEqual(licensing.saved_code(), "MR-LIFE-RECV-5678")

            # 3) Missing license.json AND no active server license -> reports server message, never "No saved access code."
            os.remove(os.path.join(tmp, "license.json"))
            licensing._active_state[0] = None
            with mock.patch.object(
                licensing, "_post_json",
                return_value=(404, {"ok": False, "error": "no_active_license", "message": "No active access code found for this PC yet."}),
            ):
                ok_r, msg_r, _ = licensing._verify_online_or_refresh()
            self.assertFalse(ok_r)
            self.assertNotIn("no saved access code", msg_r.lower())
            self.assertIn("no active access code", msg_r.lower())

    def test_concurrent_save_and_load_license_never_drops_state(self):
        import concurrent.futures
        import time

        now = int(time.time())
        payload = {
            "v": 1, "code_hint": "MR-RACE...9999", "hwid": self.hwid, "plan": "lifetime",
            "expires_at": None, "max_bots": 0, "issued_at": now,
            "server_time": now, "nonce": "racenonce1234",
        }
        env = _sign_with_node_webcrypto(payload, self.priv_b64)

        with self._with_temp_env() as tmp, \
             mock.patch.object(licensing, "_license_file_path", return_value=os.path.join(tmp, "license.json")):
            licensing._save_license("MR-RACE-TEST-9999", env, now)

            def writer(idx: int) -> None:
                for step in range(15):
                    licensing._save_license("MR-RACE-TEST-9999", env, now + idx + step)

            def reader() -> list[str]:
                codes = []
                for _ in range(30):
                    saved = licensing._load_saved_license()
                    codes.append(saved[0] if saved else "")
                return codes

            with concurrent.futures.ThreadPoolExecutor(max_workers=6) as pool:
                futs = [pool.submit(writer, i) for i in range(3)] + [pool.submit(reader) for _ in range(3)]
                results = [f.result() for f in futs]

            for codes in results[3:]:
                self.assertTrue(all(c == "MR-RACE-TEST-9999" for c in codes), f"Dropped read in race: {codes}")


if __name__ == "__main__":
    unittest.main()
