"""Capture, persist and send optional bug reports without controlling the game."""
import base64
import hashlib
import io
import json
import os
import re
import threading
import time
import uuid
from pathlib import Path

from PIL import Image, ImageGrab, ImageOps

from . import app_update, config, device, launcher, licensing, log

CATEGORIES = (
    "Smart Deploy", "Recorded Attack", "Loot Search", "Battle / Auto End",
    "Wall Upgrade", "Stop / Shutdown", "ADB / LDPlayer", "Screen / Clicks",
    "Settings / Presets", "Install / Update", "Login / License", "Crash / Freeze", "Other",
)
MAX_OTHER_CATEGORY = 80
MAX_DESCRIPTION = 1000
MAX_DIAGNOSTICS = 32_000
MAX_DIAGNOSTIC_LINES = 150
DIAGNOSTIC_LOG_TAIL_BYTES = 512 * 1024
MAX_MANUAL_DRAFTS = 12
MAX_IMAGE_BYTES = 120_000
MAX_ATTACHMENTS = 4
REASONS = {
    "smart_no_cards": "Smart Deploy could not read the deployment bar.",
    "smart_remaining": "Smart Deploy detected units remaining after its retries.",
    "smart_error": "Smart Deploy stopped with an error.",
    "macro_stopped": "The macro stopped unexpectedly.",
    "ldplayer_popup": "An LDPlayer popup stayed open over the game.",
    "unknown_screen": "Macrorivai could not recognize the screen before recovery.",
    "step_failed": "A macro step encountered an error and entered recovery.",
    "wall_price_unreadable": "The wall upgrade was skipped because its price could not be read.",
    "unexpected_battle_transition": "An active battle appeared before matchmaking was complete.",
}
DETECTED_CATEGORIES = {
    "macro_stopped": "Crash / Freeze", "ldplayer_popup": "ADB / LDPlayer",
    "unknown_screen": "Screen / Clicks", "step_failed": "Crash / Freeze",
    "wall_price_unreadable": "Wall Upgrade", "unexpected_battle_transition": "Battle / Auto End",
}
_lock = threading.Lock()
_sending = set()
_auto_worker = threading.Lock()
_LOG_LINE_RE = re.compile(r"^\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}  \S")
_USER_PATH_RE = re.compile(r"(?i)([a-z]:\\users\\)[^\\\s/\"']+")
_SESSION_START_PREFIXES = ("Macrorivai ready", "Macroribai ready")
_STARTUP_CONTEXT_PREFIXES = ("Using open LDPlayer:", "LDPlayer found:", "Restarting Macrorivai")


def _directory():
    name = hashlib.sha256(config.INSTANCE.encode("utf-8")).hexdigest()[:16] if config.INSTANCE else "main"
    return Path(config.ROOT, "reports", "bug-reports", name)


def _path(report_id):
    if not isinstance(report_id, str) or uuid.UUID(report_id).hex != report_id:
        raise ValueError("Invalid report ID")
    return _directory() / (report_id + ".json")


def _read_drafts():
    found = []
    for path in _directory().glob("*.json"):
        try:
            with path.open(encoding="utf-8") as fh:
                draft = json.load(fh)
            if _path(draft["id"]) == path:
                found.append(draft)
        except (OSError, ValueError, KeyError, TypeError):
            continue
    return sorted(found, key=lambda item: item.get("created_at", 0), reverse=True)


def drafts():
    with _lock:
        return _read_drafts()


def _limit_utf16(value, limit):
    # The server also counts UTF-16 units. Never cut an emoji in half.
    return value.encode("utf-16-le", "replace")[:limit * 2].decode("utf-16-le", "ignore")


def _clean_diagnostic_line(line):
    if not _LOG_LINE_RE.match(line):
        return ""
    return _USER_PATH_RE.sub(r"\1<user>", line)[:240]


def _read_tail_lines(path):
    try:
        with open(path, "rb") as fh:
            start = max(0, fh.seek(0, io.SEEK_END) - DIAGNOSTIC_LOG_TAIL_BYTES)
            fh.seek(start)
            if start:
                fh.readline()  # Skip the potentially partial first line.
            return fh.read().decode("utf-8", "replace").splitlines()
    except OSError:
        return []


def _pack_lines(line_groups):
    recent = []
    remaining = MAX_DIAGNOSTICS
    settings_line = ""
    has_settings_in_window = False
    after_session_start = 0
    for lines in line_groups:
        for raw_line in reversed(lines):
            line = _clean_diagnostic_line(raw_line)
            if not line:
                continue
            body = line[21:]
            if after_session_start:
                # Include at most 2 immediate pre-ready launch lines (e.g. "Using open LDPlayer:"), then stop before older runs.
                if after_session_start <= 2 and body.startswith(_STARTUP_CONTEXT_PREFIXES) and len(recent) < MAX_DIAGNOSTIC_LINES:
                    units = len(line.encode("utf-16-le")) // 2 + bool(recent)
                    if units <= remaining:
                        recent.append(line)
                        remaining -= units
                        after_session_start += 1
                        continue
                break
            if len(recent) < MAX_DIAGNOSTIC_LINES:
                units = len(line.encode("utf-16-le")) // 2 + bool(recent)
                if units > remaining:
                    return "\n".join(reversed(recent))
                recent.append(line)
                remaining -= units
                if body.startswith("Looking for "):
                    has_settings_in_window = True
            elif not settings_line and body.startswith("Looking for "):
                settings_line = line
            if body.startswith(_SESSION_START_PREFIXES):
                after_session_start = 1
        if after_session_start:
            break
    if settings_line and not has_settings_in_window:
        units = len(settings_line.encode("utf-16-le")) // 2 + bool(recent)
        if units <= remaining:
            recent.append(settings_line)
    return "\n".join(reversed(recent))


def _recent_diagnostics():
    default_log = os.path.join(log._DEFAULT_LOG_DIR, "macroribai.log")
    packed = _pack_lines((_read_tail_lines(log.LOG_FILE), _read_tail_lines(f"{log.LOG_FILE}.old")))
    if not packed and os.path.abspath(log.LOG_FILE) == os.path.abspath(default_log):
        packed = _pack_lines((log.recent_lines(),))
    return packed


def _encode_screenshot(image):
    image = image.convert("RGB")
    image.thumbnail((960, 540), Image.Resampling.LANCZOS)
    for quality in (75, 60, 45, 30):
        buffer = io.BytesIO()
        image.save(buffer, format="JPEG", quality=quality)
        raw = buffer.getvalue()
        if len(raw) <= MAX_IMAGE_BYTES:
            return base64.b64encode(raw).decode("ascii")
    return ""


def load_screenshot(path):
    """Resize a user-selected image to the report attachment limits."""
    try:
        with Image.open(path, formats=("PNG", "JPEG", "WEBP", "BMP")) as image:
            # Shrink large JPEGs during decoding when Pillow supports it.
            image.draft("RGB", (960, 960))
            screenshot = _encode_screenshot(ImageOps.exif_transpose(image))
    except (OSError, ValueError, Image.DecompressionBombError) as exc:
        raise ValueError("Could not open this image. Choose a valid PNG, JPG, WebP, or BMP.") from exc
    if not screenshot:
        raise ValueError("This image could not be compressed. Choose a smaller image.")
    return screenshot


def attachments(draft):
    first = draft.get("screenshot")
    return ([first] if first else []) + draft.get("extra_screenshots", [])


def capture_game(*, window=None):
    """Capture the device frame or the specific LDPlayer window, never a desktop crop."""
    try:
        if window is not None:
            image = ImageGrab.grab(window=int(window))
        elif device.on():
            region = config.get("game_region")
            if not region:
                return ""
            x, y, w, h = region
            image = device.grab((x, y, x + w, y + h), wait=False)
        else:
            hwnd = launcher.visible_render_window(device.active_serial())
            if not hwnd:
                return ""
            image = ImageGrab.grab(window=int(hwnd))
        if image is not None:
            return _encode_screenshot(image)
    except Exception:
        pass  # The description and diagnostics can still be sent without an image.
    return ""


def new_draft(category="Other", *, reason="", screenshot=None, counts=None):
    if category not in CATEGORIES or (reason and reason not in REASONS):
        raise ValueError("Choose a valid report category.")
    return {
        "id": uuid.uuid4().hex,
        "created_at": int(time.time()),
        "category": category,
        "other_category": "",
        "source": "Detected" if reason else "Manual",
        "reason": reason,
        "description": "",
        "app_version": app_update.current_version(),
        "input_mode": "ADB" if device.on() else "Screen + Mouse",
        "counts": counts or {},
        "diagnostics": _recent_diagnostics(),
        "screenshot": capture_game() if screenshot is None else screenshot,
    }


def save(draft):
    path = _path(draft["id"])
    with _lock:
        if (draft["source"] == "Manual" and not path.exists()
                and sum(item.get("source") == "Manual" for item in _read_drafts()) >= MAX_MANUAL_DRAFTS):
            raise ValueError("Drafts are full. Send or discard one before saving another report.")
        other = " ".join(draft.get("other_category", "").split()) if draft["category"] == "Other" else ""
        clean = {**draft, "other_category": _limit_utf16(other, MAX_OTHER_CATEGORY),
                 "description": _limit_utf16(draft["description"], MAX_DESCRIPTION)}
        config.atomic_write_json(str(path), clean, indent=None, ensure_ascii=False)
    return clean


def discard(report_id):
    with _lock:
        if report_id in _sending:
            raise ValueError("This report is being sent.")
        _path(report_id).unlink(missing_ok=True)


def record_detected(reason, counts=None, *, window=None, detail=""):
    if reason not in REASONS:
        return None
    try:
        log.log(f"Abnormality detected: {REASONS[reason]}" + (f" {detail}" if detail else ""))
        screenshot = capture_game(window=window) if window else capture_game()
        draft = new_draft(DETECTED_CATEGORIES.get(reason, "Smart Deploy"), reason=reason, counts=counts,
                          screenshot=screenshot)
        draft["description"] = detail
        save(draft)
        return draft["id"]
    except Exception:
        log.log("Could not save the detected bug report")
        return None


def send(report_id):
    """Send one saved report. Keep it on disk until the server acknowledges its ID."""
    path = _path(report_id)
    with _lock:
        if report_id in _sending:
            raise ValueError("This report is already being sent.")
        with path.open(encoding="utf-8") as fh:
            draft = json.load(fh)
        _sending.add(report_id)
    try:
        code = licensing.saved_code()
        if not code:
            raise ValueError("Activate Macrorivai before sending. Your draft is saved.")
        payload = {**draft, "code": code, "hwid": licensing.machine_hwid()}
        status, response = licensing._post_json("/api/bug-reports", payload, timeout=8)
        if status == 429:
            raise ValueError("Report limit reached. Try again later. Your draft is saved.")
        if status in (401, 403):
            raise ValueError("An active license is needed to send this report. Your draft is saved.")
        if status not in (200, 201) or response.get("id") != report_id or not response.get("ok"):
            raise ValueError("The report server didn't accept this report. Your draft is saved.")
        with _lock:
            path.unlink(missing_ok=True)
        return report_id
    finally:
        with _lock:
            _sending.discard(report_id)


def reports_after_stop(report_ids):
    """Return reports for the stop dialog, or send silently when the user opted in."""
    auto_send = config.get("bug_report_auto_send")
    pending = {item["id"]: item for item in drafts() if item.get("source") == "Detected"}
    if not auto_send:
        return [pending[report_id] for report_id in report_ids if report_id in pending]
    if not pending or not _auto_worker.acquire(blocking=False):
        return []

    def upload():
        try:
            for report_id in reversed(pending):
                if not config.get("bug_report_auto_send"):
                    break
                try:
                    send(report_id)
                except (ValueError, OSError):
                    log.log("Bug report saved · open Settings to retry sending")
                    break
                log.log("Detected bug report sent")
        finally:
            _auto_worker.release()

    thread = threading.Thread(target=upload, name="bug-report-upload", daemon=True)
    try:
        thread.start()
    except RuntimeError:
        _auto_worker.release()
    return []
