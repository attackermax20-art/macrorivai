"""One-time access code & subscription licensing with Ed25519 signature verification.

Security guarantees:
- Activation is atomic on the Cloudflare Workers + D1 backend (`unused -> active`) and
  permanently bound to this PC's hardware ID (`machine_hwid()`).
- Server responses are signed with Ed25519; only the public verifying key is shipped
  with the client (`PUBLIC_KEY_B64`), so fake tokens or altered expiries cannot pass.
- Random per-request nonces prevent response replay attacks, and a monotonic server-time
  floor defeats Windows clock-rewind tampering.
- Runtime guards (`runtime_guard()` and `start_heartbeat()`) re-verify the active
  license during farming so revoked or expired codes halt immediately.
"""
from __future__ import annotations

import base64
import ctypes
from dataclasses import dataclass
import hashlib
import json
import os
import secrets
import sys
import threading
import time
import urllib.error
import urllib.request
from typing import Callable

from nacl.exceptions import BadSignatureError
from nacl.signing import VerifyKey

from . import config, log, net

# Replace these two constants (or set via compile-time build configuration) after
# deploying `server/cloudflare-worker` and running `python tools/license_keys.py`.
LICENSE_SERVER_URL = "https://macroribai-license.attackermax23.workers.dev"
PUBLIC_KEY_B64 = "26LbUzWBcFEQmQaRAUe3MewQINbEkAp4aFX213jKqQo="

# Set to True in compiled distribution builds (`tools/compile_protected.py`) so
# plain-text `.py` drop-in spoofing of protected modules is rejected.
COMPILED_REQUIRED = False

OFFLINE_GRACE_SECONDS = 15 * 60      # short grace ONLY for mid-run Wi-Fi drops (startup requires internet)
HEARTBEAT_SECONDS = 20               # periodic online re-verify while bot runs (stops revoked bots fast)
HTTP_TIMEOUT = 7.0


class LicenseError(RuntimeError):
    """Raised when no valid, active, HWID-bound license is present."""


@dataclass(frozen=True)
class LicenseState:
    code: str
    code_hint: str
    plan: str
    hwid: str
    expires_at: int | None
    max_bots: int
    server_time: int
    checked_at_mono: float
    payload: dict
    signature: str

    def is_lifetime(self) -> bool:
        return self.expires_at is None

    def remaining_seconds(self, now_ts: int | None = None) -> int | None:
        if self.expires_at is None:
            return None
        ref = effective_server_now(self) if now_ts is None else now_ts
        return max(0, int(self.expires_at) - int(ref))

    def plan_summary(self) -> str:
        label = (self.plan or "standard").title()
        rem = self.remaining_seconds()
        if rem is None:
            return f"{label} (Lifetime)"
        if rem <= 0:
            return f"{label} (Expired)"
        days, rem_s = divmod(rem, 86400)
        hours, rem_s = divmod(rem_s, 3600)
        mins = rem_s // 60
        if days > 0:
            return f"{label} ({days}d {hours}h left)"
        if hours > 0:
            return f"{label} ({hours}h {mins}m left)"
        return f"{label} ({max(1, mins)}m left)"


_lock = threading.Lock()
_file_lock = threading.Lock()
_cached_hwid: list[str] = []
_active_state: list[LicenseState | None] = [None]
_floor_server_time: list[int] = [0]
_floor_mono: list[float] = [0.0]


def is_configured() -> bool:
    url = str(LICENSE_SERVER_URL or "").strip()
    pub = str(PUBLIC_KEY_B64 or "").strip()
    return bool(url.startswith("https://") and "REPLACE" not in url and pub and "REPLACE" not in pub)


def _canonical_json(payload: dict) -> bytes:
    return json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("utf-8")


def _license_file_path() -> str:
    base = os.environ.get("LOCALAPPDATA") or os.path.expanduser("~")
    folder = os.path.join(base, "Macroribai")
    os.makedirs(folder, exist_ok=True)
    return os.path.join(folder, "license.json")


def _read_machine_guid() -> str:
    try:
        import winreg
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\Microsoft\Cryptography") as key:
            val, _ = winreg.QueryValueEx(key, "MachineGuid")
            if val:
                return str(val).strip()
    except OSError:
        pass
    return ""


def _read_volume_serial() -> str:
    try:
        serial = ctypes.c_uint32(0)
        root = os.environ.get("SystemDrive", "C:") + "\\"
        ok = ctypes.windll.kernel32.GetVolumeInformationW(
            ctypes.c_wchar_p(root), None, 0, ctypes.byref(serial), None, None, None, 0
        )
        if ok:
            return f"{serial.value:08x}"
    except Exception:
        pass
    return ""


def machine_hwid() -> str:
    """Return a stable, per-PC hardware fingerprint without spawning slow subprocesses."""
    with _lock:
        if _cached_hwid:
            return _cached_hwid[0]
        parts = [
            _read_machine_guid(),
            _read_volume_serial(),
            os.environ.get("COMPUTERNAME", ""),
            os.environ.get("PROCESSOR_IDENTIFIER", ""),
        ]
        raw = "|".join(p.strip() for p in parts if p and p.strip())
        if not raw:
            raw = f"fallback-{os.path.expanduser('~')}"
        digest = hashlib.sha256(("macroribai-hwid-v1:" + raw).encode("utf-8")).hexdigest()[:40]
        hwid = f"mr1-{digest}"
        _cached_hwid.append(hwid)
        return hwid


def binary_integrity_ok() -> bool:
    """When COMPILED_REQUIRED is enabled, ensure core & protected modules are native `.pyd` extensions."""
    if not COMPILED_REQUIRED:
        return True
    if not str(__file__).lower().endswith(".pyd"):
        return False
    protected_mods = (
        "macroribai.bot.flow",
        "macroribai.smart_attack",
        "macroribai.walls",
        "macroribai.loot",
        "macroribai.leftovers",
        "macroribai.treasure",
        "macroribai.device",
    )
    for mod_name in protected_mods:
        mod = sys.modules.get(mod_name)
        if mod is not None and not str(getattr(mod, "__file__", "")).lower().endswith(".pyd"):
            return False
    return True


def saved_code() -> str:
    """Return the currently saved access code if present on disk."""
    saved = _load_saved_license()
    return saved[0] if saved else ""


def _verify_key(pub_b64: str | None = None) -> VerifyKey:
    raw = base64.b64decode(str(pub_b64 or PUBLIC_KEY_B64).strip())
    return VerifyKey(raw)


def verify_envelope(
    envelope: dict,
    expected_hwid: str,
    expected_nonce: str | None = None,
    pub_b64: str | None = None,
) -> dict:
    """Validate an Ed25519-signed license payload and return its payload dict."""
    if not isinstance(envelope, dict):
        raise LicenseError("Malformed license envelope.")
    payload = envelope.get("payload")
    signature_b64 = envelope.get("signature")
    if not isinstance(payload, dict) or not isinstance(signature_b64, str):
        raise LicenseError("License signature missing.")
    try:
        sig = base64.b64decode(signature_b64.strip())
        _verify_key(pub_b64).verify(_canonical_json(payload), sig)
    except (BadSignatureError, ValueError, TypeError) as exc:
        raise LicenseError("Invalid license signature.") from exc
    if payload.get("hwid") != expected_hwid:
        raise LicenseError("Access code is bound to another PC.")
    if expected_nonce is not None and payload.get("nonce") != expected_nonce:
        raise LicenseError("Server verification nonce mismatch.")
    return payload


def _record_server_time(server_ts: int) -> None:
    now_mono = time.monotonic()
    with _lock:
        if server_ts > _floor_server_time[0]:
            _floor_server_time[0] = int(server_ts)
            _floor_mono[0] = now_mono
        elif _floor_mono[0] <= 0.0:
            _floor_server_time[0] = int(server_ts)
            _floor_mono[0] = now_mono


def effective_server_now(state: LicenseState | None = None) -> int:
    """Monotonic server clock estimate that ignores Windows wall-clock rollbacks."""
    now_wall = int(time.time())
    now_mono = time.monotonic()
    with _lock:
        floor_ts = _floor_server_time[0]
        floor_mono = _floor_mono[0]
    floor_est = floor_ts + (max(0, int(now_mono - floor_mono)) if floor_mono > 0 else 0)
    state_est = 0
    if state is not None:
        state_mono = max(0, int(now_mono - state.checked_at_mono)) if state.checked_at_mono > 0 else 0
        state_est = state.server_time + state_mono
    return max(now_wall, floor_est, state_est)


def _load_saved_license() -> tuple[str, dict, int] | None:
    path = _license_file_path()
    with _file_lock:
        for attempt in range(4):
            if not os.path.exists(path):
                return None
            try:
                with open(path, "r", encoding="utf-8") as fh:
                    data = json.load(fh)
                code = str(data.get("code") or "").strip().upper()
                envelope = data.get("envelope")
                floor_ts = int(data.get("floor_ts") or 0)
                if not code or not isinstance(envelope, dict):
                    return None
                return code, envelope, floor_ts
            except (PermissionError, OSError, ValueError):
                if attempt < 3:
                    time.sleep(0.02)
                    continue
                return None
            except Exception:
                return None
    return None


def _save_license(code: str, envelope: dict, server_time: int) -> None:
    path = _license_file_path()
    floor_ts = max(server_time, _floor_server_time[0])
    payload = {"code": code.strip().upper(), "envelope": envelope, "floor_ts": int(floor_ts)}
    with _file_lock:
        tmp = f"{path}.{os.getpid()}.{threading.get_ident()}.tmp"
        try:
            with open(tmp, "w", encoding="utf-8") as fh:
                json.dump(payload, fh, indent=2)
            for attempt in range(6):
                try:
                    os.replace(tmp, path)
                    return
                except PermissionError:
                    if attempt < 5:
                        time.sleep(0.025)
                        continue
                    raise
        finally:
            try:
                if os.path.exists(tmp):
                    os.remove(tmp)
            except OSError:
                pass


def clear_saved_license() -> None:
    with _lock:
        _active_state[0] = None
    path = _license_file_path()
    with _file_lock:
        for attempt in range(4):
            try:
                if os.path.exists(path):
                    os.remove(path)
                return
            except PermissionError:
                if attempt < 3:
                    time.sleep(0.02)
                    continue
                return
            except OSError:
                return


def _post_json(endpoint: str, body: dict, server_url: str | None = None, timeout: float = HTTP_TIMEOUT) -> tuple[int, dict]:
    base = str(server_url or LICENSE_SERVER_URL).rstrip("/")
    url = f"{base}{endpoint}"
    raw = json.dumps(body).encode("utf-8")
    req = urllib.request.Request(
        url,
        data=raw,
        method="POST",
        headers={
            "Content-Type": "application/json",
            "User-Agent": "Macrorivai-Client/1.2",
        },
    )
    last_err: Exception | None = None
    for attempt in range(2):
        try:
            with net.urlopen(req, timeout=timeout) as resp:
                return int(resp.status), json.loads(resp.read().decode("utf-8"))
        except urllib.error.HTTPError as err:
            try:
                data = json.loads(err.read().decode("utf-8"))
            except Exception:
                data = {"ok": False, "error": f"http_{err.code}", "message": f"Server returned HTTP {err.code}."}
            if int(err.code) in (502, 503, 504) and attempt == 0:
                time.sleep(0.2)
                continue
            return int(err.code), data
        except (urllib.error.URLError, TimeoutError, OSError) as exc:
            last_err = exc
            if attempt == 0:
                time.sleep(0.2)
                continue
            raise
    assert last_err is not None
    raise last_err


def _state_from_payload(code: str, envelope: dict, payload: dict) -> LicenseState:
    server_time = int(payload.get("server_time") or int(time.time()))
    _record_server_time(server_time)
    return LicenseState(
        code=code,
        code_hint=str(payload.get("code_hint") or ""),
        plan=str(payload.get("plan") or "standard"),
        hwid=str(payload.get("hwid") or ""),
        expires_at=(None if payload.get("expires_at") is None else int(payload["expires_at"])),
        max_bots=int(payload.get("max_bots") or 0),
        server_time=server_time,
        checked_at_mono=time.monotonic(),
        payload=payload,
        signature=str(envelope.get("signature") or ""),
    )


def _client_meta() -> dict[str, str]:
    pc = str(os.environ.get("COMPUTERNAME") or "").strip()
    user = str(os.environ.get("USERNAME") or os.environ.get("USER") or "").strip()
    label = f"{user} @ {pc}" if (user and pc) else (pc or user)
    ver = ""
    try:
        with open(os.path.join(config.ROOT, "VERSION"), encoding="utf-8") as fh:
            ver = fh.read().strip()
    except OSError:
        pass
    return {"device_label": label[:80], "app_version": ver[:24]}


def _redeem(
    endpoint: str,
    body: dict,
    *,
    fallback_code: str = "",
    server_url: str | None = None,
    pub_b64: str | None = None,
) -> tuple[bool, str, LicenseState | None]:
    """Send an activation or free-trial request, verify the Ed25519 envelope, and save locally."""
    if not is_configured() and not server_url:
        return False, "License server URL/key is not configured.", None
    if not binary_integrity_ok():
        return False, "Integrity check failed.", None
    hwid = machine_hwid()
    nonce = secrets.token_urlsafe(16)
    req_body = dict(body, hwid=hwid, nonce=nonce, **_client_meta())
    try:
        status, data = _post_json(endpoint, req_body, server_url=server_url)
    except Exception as exc:
        return False, f"Cannot reach license server: {exc}", None

    if status != 200 or not data.get("ok"):
        return False, str(data.get("message") or data.get("error") or "Activation failed."), None

    envelope = {"payload": data.get("payload"), "signature": data.get("signature")}
    try:
        payload = verify_envelope(envelope, expected_hwid=hwid, expected_nonce=nonce, pub_b64=pub_b64)
    except LicenseError as exc:
        return False, str(exc), None

    resolved_code = str(data.get("code") or fallback_code or payload.get("code_hint") or "").strip().upper()
    state = _state_from_payload(resolved_code, envelope, payload)
    if state.expires_at is not None and effective_server_now(state) >= state.expires_at:
        return False, "This access code has expired.", None
    _save_license(resolved_code, envelope, state.server_time)
    with _lock:
        _active_state[0] = state
    return True, f"Activated: {state.plan_summary()}", state


def activate(code: str, server_url: str | None = None, pub_b64: str | None = None) -> tuple[bool, str, LicenseState | None]:
    """Redeem a one-time access code online and bind it to this PC."""
    clean = str(code or "").strip().upper()
    if not clean:
        return False, "Please enter an access code.", None
    return _redeem("/api/activate", {"code": clean}, fallback_code=clean, server_url=server_url, pub_b64=pub_b64)


def activate_trial(server_url: str | None = None, pub_b64: str | None = None) -> tuple[bool, str, LicenseState | None]:
    """Claim the one-time 3-Day Free Trial bound to this PC's HWID."""
    return _redeem("/api/trial", {}, server_url=server_url, pub_b64=pub_b64)


def refresh_status(
    code: str = "",
    server_url: str | None = None,
    pub_b64: str | None = None,
) -> tuple[bool, str, LicenseState | None]:
    """Re-check the entered/saved code or query the server for any active license on this PC."""
    clean = str(code or "").strip().upper()
    if clean:
        ok, msg, state = activate(clean, server_url=server_url, pub_b64=pub_b64)
        if ok or _is_offline_message(msg):
            return ok, msg, state
    return _redeem("/api/refresh", {}, server_url=server_url, pub_b64=pub_b64)


def is_trial_available(server_url: str | None = None) -> bool:
    """Return False when this PC is already activated or has already claimed its 3-day trial."""
    if current_state() is not None:
        return False
    code = saved_code()
    if code.startswith("MR-TRY-"):
        return False
    if not is_configured() and not server_url:
        return False
    try:
        status, data = _post_json(
            "/api/trial/status",
            {"hwid": machine_hwid()},
            server_url=server_url,
            timeout=4.0,
        )
        if status == 200 and data.get("ok") and "available" in data:
            return bool(data["available"])
    except Exception:
        pass
    return True


def verify_online(server_url: str | None = None, pub_b64: str | None = None) -> tuple[bool, str, LicenseState | None]:
    """Re-verify the saved access code against the server and refresh the signed lease."""
    saved = _load_saved_license()
    if saved:
        code, _envelope, saved_floor = saved
        _record_server_time(saved_floor)
    else:
        cur = current_state()
        if cur is not None and cur.code:
            code = cur.code
        else:
            return False, "No saved access code.", None
    hwid = machine_hwid()
    nonce = secrets.token_urlsafe(16)
    try:
        status, data = _post_json(
            "/api/verify",
            {"code": code, "hwid": hwid, "nonce": nonce, **_client_meta()},
            server_url=server_url,
        )
    except Exception as exc:
        return False, f"Internet connection required to verify your access code: {exc}", None
    if status != 200 or not data.get("ok"):
        err_code = str(data.get("error") or "")
        if err_code in ("invalid_code", "revoked", "expired", "hwid_mismatch"):
            clear_saved_license()
        return False, str(data.get("message") or err_code or "Verification failed."), None

    envelope = {"payload": data.get("payload"), "signature": data.get("signature")}
    try:
        payload = verify_envelope(envelope, expected_hwid=hwid, expected_nonce=nonce, pub_b64=pub_b64)
    except LicenseError as exc:
        clear_saved_license()
        return False, str(exc), None
    state = _state_from_payload(code, envelope, payload)
    if state.expires_at is not None and effective_server_now(state) >= state.expires_at:
        clear_saved_license()
        return False, "Access code has expired.", None
    _save_license(code, envelope, state.server_time)
    with _lock:
        _active_state[0] = state
    return True, state.plan_summary(), state


def _verify_online_or_refresh(server_url: str | None = None, pub_b64: str | None = None) -> tuple[bool, str, LicenseState | None]:
    """Verify the saved code online, auto-recovering via /api/refresh if missing or replaced on the server."""
    ok_v, msg_v, st_v = verify_online(server_url=server_url, pub_b64=pub_b64)
    if ok_v and st_v is not None:
        return True, msg_v, st_v
    if not _is_offline_message(msg_v) and _load_saved_license() is None:
        ok_r, msg_r, st_r = _redeem("/api/refresh", {}, server_url=server_url, pub_b64=pub_b64)
        if ok_r and st_r is not None:
            return True, msg_r, st_r
        if msg_v == "No saved access code." or _is_offline_message(msg_r):
            return False, msg_r, None
    return False, msg_v, None


def startup_verify(server_url: str | None = None, pub_b64: str | None = None) -> tuple[bool, str, LicenseState | None]:
    """Validate license on startup against live server time (0s offline startup bypass)."""
    if not is_configured() and not server_url:
        if config.get("hide_snips"):
            return False, "License server is not configured in this release build.", None
        return True, "Development mode (license server not configured yet)", None
    if not binary_integrity_ok():
        return False, "Application integrity check failed.", None

    saved = _load_saved_license()
    if not saved:
        ok_t, msg_t, st_t = activate_trial(server_url=server_url, pub_b64=pub_b64)
        if ok_t and st_t is not None:
            log.log(f"Started 3-Day Free Trial automatically ({st_t.plan_summary()})")
            return True, msg_t, st_t
        if "cannot reach" in msg_t.lower():
            return False, "Internet connection required to start your 3-Day Free Trial or verify an access code.", None
        # Auto-recover any existing active license already bound to this PC (no manual Refresh click needed).
        ok_r, msg_r, st_r = _redeem("/api/refresh", {}, server_url=server_url, pub_b64=pub_b64)
        if ok_r and st_r is not None:
            return True, msg_r, st_r
        return False, msg_t, None
    code, envelope, saved_floor = saved
    _record_server_time(saved_floor)

    try:
        # Validate saved envelope first so tampered files clear immediately even offline
        verify_envelope(envelope, expected_hwid=machine_hwid(), expected_nonce=None, pub_b64=pub_b64)
        return _verify_online_or_refresh(server_url=server_url, pub_b64=pub_b64)
    except LicenseError as exc:
        clear_saved_license()
        ok_r, msg_r, st_r = _redeem("/api/refresh", {}, server_url=server_url, pub_b64=pub_b64)
        if ok_r and st_r is not None:
            return True, msg_r, st_r
        return False, str(exc), None
    except Exception as exc:
        return False, f"Internet connection required to verify your access code: {exc}", None


def _running_bot_count() -> int:
    try:
        import psutil
        count = 0
        for proc in psutil.process_iter(["cmdline"]):
            cmd = " ".join(proc.info.get("cmdline") or ()).lower()
            if "watchdog" in cmd:
                continue
            if "main.py" in cmd or "--device" in cmd or "--instance" in cmd:
                count += 1
        return max(1, count)
    except Exception:
        return 1


def verify_before_start() -> None:
    """Verify the active license online before starting a run (tolerates brief offline within grace)."""
    if not is_configured() and not config.get("hide_snips"):
        return
    if not binary_integrity_ok():
        raise LicenseError("Application integrity check failed.")
    if current_state() is None:
        ok, msg, _ = startup_verify()
        if not ok:
            raise LicenseError(msg)
        return
    ok, msg, _ = _verify_online_or_refresh()
    if not ok:
        if _is_offline_message(msg):
            runtime_guard()
            return
        raise LicenseError(msg)


def runtime_guard() -> None:
    """Enforce active license state inside core bot loops. Raises LicenseError if invalid."""
    if not is_configured() and not config.get("hide_snips"):
        return
    if not binary_integrity_ok():
        raise LicenseError("Application integrity check failed.")
    with _lock:
        state = _active_state[0]
    if state is None:
        ok, msg, state = startup_verify()
        if not ok or state is None:
            raise LicenseError(msg)
    verify_envelope({"payload": state.payload, "signature": state.signature}, expected_hwid=machine_hwid())
    now_est = effective_server_now(state)
    if state.expires_at is not None and now_est >= state.expires_at:
        clear_saved_license()
        raise LicenseError("Access code has expired.")
    if now_est - state.server_time > OFFLINE_GRACE_SECONDS:
        ok, msg, _ = _verify_online_or_refresh()
        if not ok:
            raise LicenseError(msg)
    if state.max_bots > 0 and _running_bot_count() > state.max_bots:
        raise LicenseError(f"Plan allows up to {state.max_bots} simultaneous bot(s) on this PC.")


def current_state() -> LicenseState | None:
    with _lock:
        return _active_state[0]


def _is_offline_message(msg: str) -> bool:
    low = str(msg or "").lower()
    return "internet connection required" in low or "cannot reach" in low


def start_heartbeat(
    stop_event: threading.Event,
    on_revoked: Callable[[str], None] | None = None,
    *,
    check_immediately: bool = True,
) -> None:
    """Silently re-verify the active license at run start and periodically while the bot runs."""
    if not is_configured():
        return

    def _fail(reason: str) -> bool:
        log.log(f"License check failed: {reason}")
        stop_event.set()
        if callable(on_revoked):
            on_revoked(reason)
        return False

    def _check_once() -> bool:
        try:
            ok, msg, state = _verify_online_or_refresh()
            if ok and state is not None:
                if state.max_bots > 0 and _running_bot_count() > state.max_bots:
                    return _fail(f"Plan allows up to {state.max_bots} simultaneous bot(s) on this PC.")
                return True
            if not _is_offline_message(msg):
                return _fail(msg)
            cur = current_state()
            if cur is None:
                return _fail(msg)
            now_est = effective_server_now(cur)
            if (cur.expires_at is not None and now_est >= cur.expires_at) or (
                now_est - cur.server_time > OFFLINE_GRACE_SECONDS
            ):
                return _fail(msg)
        except Exception:
            # Transient network blip falls back to OFFLINE_GRACE_SECONDS in runtime_guard()
            pass
        return True

    def loop():
        if check_immediately and not stop_event.is_set():
            if not _check_once():
                return
        while not stop_event.wait(HEARTBEAT_SECONDS):
            if not _check_once():
                return

    threading.Thread(target=loop, daemon=True).start()
