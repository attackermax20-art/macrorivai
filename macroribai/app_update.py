"""Small, non-blocking application updater with redundant public feeds.

The first update from v1.0.0 is installed manually.  From that release onward,
the main chathead checks ``latest.json`` shortly after startup and only downloads
or launches an installer after the user explicitly agrees. GitHub is preferred,
with a Dropbox feed and installer mirror available when GitHub cannot be reached.
"""
from __future__ import annotations

import hashlib
import json
import os
import queue
import re
import subprocess
import threading
import time
import urllib.parse
import urllib.request
from dataclasses import dataclass
from tkinter import messagebox

import customtkinter as ctk

from macroribai import config, log, net


PRIMARY_MANIFEST_URL = "https://raw.githubusercontent.com/attackermax20-art/macrorivai/main/latest.json"
DROPBOX_MANIFEST_URL = (
    "https://www.dropbox.com/scl/fi/qzz0kgku610ga37rs0s5n/latest.json"
    "?rlkey=yuo4txs5lwemkt6iesdwlgw3k&st=5mmx25j6&raw=1"
)
MANIFEST_URLS = (PRIMARY_MANIFEST_URL, DROPBOX_MANIFEST_URL)
# Kept as a compatibility alias for callers/tests that supplied the original feed.
MANIFEST_URL = PRIMARY_MANIFEST_URL
CHECK_TIMEOUT = 5
DOWNLOAD_TIMEOUT = 30
_SHA256_RE = re.compile(r"[0-9a-fA-F]{64}\Z")
_VERSION_RE = re.compile(r"(?:v)?(\d+)\.(\d+)\.(\d+)\Z")
_CACHED_INSTALLER_RE = re.compile(r"(?:Macrorivai|Macroribai)-Update-v(\d+\.\d+\.\d+)\.exe\Z", re.IGNORECASE)


@dataclass(frozen=True)
class Release:
    version: str
    download_urls: tuple[str, ...]
    sha256: str
    size: int
    notes: str = ""
    changelog: tuple[tuple[str, str], ...] = ()

    @property
    def filename(self):
        return os.path.basename(urllib.parse.urlsplit(self.download_urls[0]).path)

    @property
    def download_url(self):
        """Return the preferred mirror for compatibility with older callers."""
        return self.download_urls[0]

    def notes_for(self, installed_version):
        """Return release notes covering all versions newer than `installed_version`."""
        if not self.changelog:
            return self.notes
        try:
            installed_t = version_tuple(str(installed_version or "").strip().lstrip("v"))
            latest_t = version_tuple(self.version)
        except ValueError:
            return self.notes
        entries = []
        seen = set()
        for ver, text in self.changelog:
            ver_t = version_tuple(ver)
            if installed_t < ver_t <= latest_t and ver not in seen:
                entries.append((ver_t, ver, text))
                seen.add(ver)
        if self.version not in seen and self.notes:
            entries.append((latest_t, self.version, self.notes))
        if not entries:
            return self.notes
        entries.sort(key=lambda item: item[0], reverse=True)
        if len(entries) == 1:
            return entries[0][2]
        sections = [f"v{ver}:\n{text}" for _ver_t, ver, text in entries]
        installed_label = ".".join(str(part) for part in installed_t)
        return f"What's new since v{installed_label}:\n\n" + "\n\n".join(sections)


def current_version():
    """Return the installed version; an unreadable VERSION never triggers an update."""
    try:
        with open(os.path.join(config.ROOT, "VERSION"), encoding="utf-8") as fh:
            return fh.read().strip()
    except OSError:
        # A damaged/missing local VERSION must fail closed, not offer an
        # arbitrary remote installer as though this were an ancient build.
        return "999999.0.0"


def version_tuple(value):
    match = _VERSION_RE.fullmatch(str(value).strip())
    if not match:
        raise ValueError("version must use major.minor.patch")
    return tuple(int(part) for part in match.groups())


def parse_manifest(data):
    """Validate untrusted update metadata before it can reach the downloader."""
    if not isinstance(data, dict):
        raise ValueError("update manifest is not an object")
    version = str(data.get("version", "")).strip().lstrip("v")
    version_tuple(version)
    raw_urls = []
    preferred_url = str(data.get("download_url", "")).strip()
    if preferred_url:
        raw_urls.append(preferred_url)
    mirrors = data.get("download_urls", [])
    if mirrors is None:
        mirrors = []
    if not isinstance(mirrors, (list, tuple)):
        raise ValueError("installer mirrors must be a list")
    raw_urls.extend(str(url).strip() for url in mirrors if str(url).strip())
    urls = tuple(dict.fromkeys(raw_urls))
    if not urls:
        raise ValueError("installer download URL is missing")
    expected_filenames = {f"Macrorivai-Update-v{version}.exe", f"Macroribai-Update-v{version}.exe"}
    for url in urls:
        parsed = urllib.parse.urlsplit(url)
        filename = os.path.basename(parsed.path)
        if parsed.scheme != "https" or not parsed.netloc:
            raise ValueError("download URL must use HTTPS")
        if "REPLACE_" in url.upper():
            raise ValueError("download URL contains an unpublished placeholder")
        if filename not in expected_filenames:
            raise ValueError("unexpected installer filename")
    digest = str(data.get("sha256", "")).strip().lower()
    if not _SHA256_RE.fullmatch(digest):
        raise ValueError("invalid installer SHA-256")
    size = int(data.get("size", 0))
    if size <= 0:
        raise ValueError("invalid installer size")
    notes = str(data.get("notes", "")).strip()
    if not notes:
        raise ValueError("update description is missing")
    raw_changelog = data.get("changelog")
    changelog = ()
    if raw_changelog is not None:
        if not isinstance(raw_changelog, dict):
            raise ValueError("update changelog must be an object")
        parsed_entries = []
        for raw_ver, raw_text in raw_changelog.items():
            ver = str(raw_ver).strip().lstrip("v")
            ver_t = version_tuple(ver)
            text = str(raw_text or "").strip()
            if not text:
                raise ValueError(f"changelog notes missing for v{ver}")
            parsed_entries.append((ver_t, ver, text))
        parsed_entries.sort(key=lambda item: item[0], reverse=True)
        changelog = tuple((ver, text) for _ver_t, ver, text in parsed_entries)
    return Release(version, urls, digest, size, notes, changelog)


def _fetch_release_url(url, timeout):
    request = urllib.request.Request(url, headers={"User-Agent": f"Macrorivai/{current_version()}"})
    with net.urlopen(request, timeout=timeout) as response:
        if response.geturl().split(":", 1)[0].lower() != "https":
            raise ValueError("update feed redirected away from HTTPS")
        payload = response.read(128 * 1024 + 1)
    if len(payload) > 128 * 1024:
        raise ValueError("update manifest is too large")
    return parse_manifest(json.loads(payload.decode("utf-8")))


_last_release: list[Release | None] = [None]

VERSION_HISTORY = (
    (
        "1.2.26",
        "2026-12-29",
        "• Fixed false \"Gold full\" / \"Loot is full\" auto-stops (e.g. 3,000,000 / 29,000,000) by verifying the live HUD storage bar fill.\n"
        "• Fixed Smart Auto-Deploy missing selected/popped-up Troop & Spell cards (x23/x5 troops, x11 Earthquake) and preserving counted Slot 1 troops ahead of the Siege/Hero block.\n"
        "• Disabled the finished \"Pick a Reward!\" temporary event.\n"
        "• Added snip-free Clan Chat Auto Donate (After attack, When full, and Watch chat only modes) in the Play window.\n"
        "• Replaced the ChatHead Search icon with an ADB & Instances shortcut and added Open LDPlayer / Open LD + Bot actions.\n"
        "• Fixed low-TH 2x2 Gold-only & Elixir wall upgrades (dynamic Gold reserve, Upgrade More snapping, and OCR over-selection guard).\n"
        "• Fixed SystemMonitor NameError: work, pre-end spell/troop recovery, Ice Golem x2 border sliver misread, and LDPlayer exit-prompt protection.",
    ),
    (
        "1.2.25",
        "2026-12-16",
        "• Detects the Connection lost dialog with Try Again and retries the connection automatically.",
    ),
    (
        "1.2.24",
        "2026-12-14",
        "• Fixed tall-crop x1/x8 count reading (such as x1 Ice Wizard after Pick a Reward!) and prevented false 8 -> 81 promotion.\n"
        "• Capped the Hero deployment block at 4 Heroes so Spells (such as Earthquake) are never pulled into Heroes and dropped at the map edge.\n"
        "• Added a Destruction OCR spike guard (re-confirms sudden >=45% single-tick jumps like 6% -> 93%) and pre-end bonus troop recheck before surrendering.",
    ),
    (
        "1.2.23",
        "2026-12-12",
        "• Added Barbarian King 3-charge Legendary Equipment ability support: checks 10s after the 1st click, activates charges 2/3 and 3/3 on 10s cooldowns if active, and stops checking if not equipped.\n"
        "• Fixed ADB-to-Screen+Mouse fallback failing to recognize Home Village (`unknown_screen` / `macro_stopped`): now binds and focuses the active LDPlayer window automatically and refocuses once before stopping.",
    ),
    (
        "1.2.22",
        "2026-12-11",
        "• Fixed Dragon Duke and other Heroes with bright Pet/Equipment icons getting false xN counts and being skipped during initial deployment.\n"
        "• Fixed 720p Spell/Troop xN counts (x2 Spells, x40 Valkyrie in tall crops, and icy/silver Event Troops like Ice Minion x17/x18) being misread or skipped.\n"
        "• Fixed bonus Troops & Spells picked from \"Pick a Reward!\" deploying late or staying in the bar (reward-aware Troop/Spell fallback + longer poll/recheck).\n"
        "• Sped up Siege, Hero, and Spell deployment while preserving 2-finger multi-tap bursts and retry verification.\n"
        "• Prevented spell taps from clicking the middle \"Pick a Reward!\" card as it fades in (fresh frame checks + emerging ribbon detection).",
    ),
    (
        "1.2.21",
        "2026-12-11",
        "• Fixed Event Troops with white/silver headers (C.O.O.K.I.E, Ram Rider, Ice Minion) being skipped or misread.\n"
        "• Fixed spells/troops interrupted by Pick a Reward popups (added fade-out wait, mid-cast popup check, and Phase 6 recovery sweep).\n"
        "• Added automatic dismissal of Home-village NPC tutorial speech bubbles blocking the Attack button.",
    ),
    (
        "1.2.20",
        "2026-12-10",
        "• Added automatic \"Pick a Reward!\" event handling (30% / 70% / 100%): picks Rune > Clay > Rock > Wood, skips \"Full!\" cards in favor of Troops then Loot, and afterwards deploys any leftover or bonus troops/spells and unused Hero abilities.\n"
        "• Fixed Smart Auto-Deploy leaving troops/spells undeployed (false Hero counts, single-cast spells) and added a final remaining-unit check before ending the battle.\n"
        "• Fixed Grand Warden Land/Air toggle being tapped and improved Hero/ability detection.",
    ),
    (
        "1.2.19",
        "2026-12-09",
        "• Fixed live status logging stopping after OCR loads so View App Log and bug report diagnostics record current-session activity.\n"
        "• Bug report diagnostics now capture up to 150 recent lines of the active session (settings, loot search, attacks, walls, popups, recovery, and errors) without pulling unrelated old runs.",
    ),
    (
        "1.2.18",
        "2026-12-09",
        "• Added Settings → Report a Bug and automatic end-of-run abnormality detection (persistent popups, unrecognized screens, skipped matchmaking, leftover cards, unreadable wall prices) with batch Send All review.\n"
        "• Supports up to 4 images per bug report (LDPlayer capture, uploaded files, and drag-and-drop from File Explorer) plus 32,000-char timestamped diagnostic logs.\n"
        "• Added Admin Bug Reports inbox with screenshot viewer, Copy Report (rich-text + plain fallback), and Copy Image.\n"
        "• Improved Smart Auto-Deploy card detection across compact-to-large Deploy Bars (fixes portrait detail card splits) and improved Siege vs Hero HP ability detection across shifted slots.",
    ),
    (
        "1.2.17",
        "2026-12-07",
        "• Fixed Smart Auto-Deploy skipping the leftmost troop (x16) or rightmost spell (x1) on full 10–12+ card armies and filtered false hero/exhausted counts.\n"
        "• Fixed Macrorivai auto-launching old bots/LDPlayers on startup and made the ChatHead automatically show the currently open LDPlayer's name.\n"
        "• Auto-closes full-viewport LDPlayer Top-Up promo overlays (LDLDBroadScreenWndIE) even when maximized.\n"
        "• Removed the redundant Bonus event troops toggle from the Play window (all troops already deploy automatically).",
    ),
    (
        "1.2.16",
        "2026-12-06",
        "• Fixed Activate Macrorivai popping up on startup or mid-run (including \"No saved access code.\") when this PC already has an active license bound on the server (auto-recovers cleanly across startup, heartbeat, runtime guard, and multi-bot runs without needing to press Refresh).\n"
        "• Added automatic dismissal of Hoggy Bank / Season Bank Rewards (Continue) and improved Treasure Hunt wooden chest + 4-hammer detection.\n"
        "• Fixed Smart Auto-Deploy never clicking Next/End Battle on all-red screens, added non-root ldconsole zoomOut fallback, display-accurate Android tap coordinates, and automatic tap fallback when raw multi-touch is ignored.",
    ),
    (
        "1.2.15",
        "2026-12-05",
        "• Fixed Smart Auto-Deploy failing or restarting Clash of Clans after zoom-out on emulators with different DPI/resolutions or Clash Deployment Bar sizing by expanding troop-bar card detection and lower-HUD fallback scanning.\n"
        "• Fixed silent non-root ADB deployment failures by automatically falling back to Android touchscreen taps/swipes when LDPlayer Root permission is disabled, and fixed Android `toolbox` sleep compatibility in `tap_path()`.",
    ),
    (
        "1.2.14",
        "2026-11-28",
        "• Auto-update checks now also appear while the Activate Macrorivai screen is open.",
    ),
    (
        "1.2.13",
        "2026-11-28",
        "• Fixed SSL certificate errors on Windows PCs with outdated root certificates so license checks and updates connect reliably.\n"
        "• Redesigned the Windows installer in Obsidian Dark + Teal with Setup Options on the folder screen, What's New card, and unified 0–100% progress.",
    ),
    (
        "1.2.12",
        "2026-11-25",
        "• Rebranded to Macrorivai with the new Winged Shield Crest logo across the app, installer, and web admin dashboard, plus the M-A-C-R-O-R-I-V-A-I meaning card in Settings > About.",
    ),
    (
        "1.2.11",
        "2026-11-25",
        "• Reports PC user/name and app version during license checks so active devices and status are clearly visible in the admin dashboard.",
    ),
    (
        "1.2.10",
        "2026-11-25",
        "• Automatically starts the 3-Day Free Trial on first launch — new users go straight into Macrorivai without a manual activation prompt until the 3-day trial ends.",
    ),
    (
        "1.2.9",
        "2026-11-25",
        "• Hides the 3-Day Free Trial option automatically once already claimed or activated on this PC, and opens Enter / Switch Code with a clean empty code box.",
    ),
    (
        "1.2.8",
        "2026-11-25",
        "• Added a one-click 3-Day Free Trial on first launch (1 per PC, verified by the license server and locked to your machine).\n"
        "• Auto-closes LDPlayer Top-Up / promo / ad overlays and larger 360 pop-ups covering the game screen.",
    ),
    (
        "1.2.7",
        "2026-11-25",
        "• Fixed Access Code prompt and Settings > About crash on launch (integer font sizes) and moved Access Code & Plan directly below Version so remaining plan time shows without scrolling.",
    ),
    (
        "1.2.6",
        "2026-11-24",
        "• Tightened access code verification — requires live online check on startup, cuts mid-session offline grace to 15 minutes, and adds cross-module binary integrity checks.",
    ),
    (
        "1.2.5",
        "2026-11-24",
        "• Added one-time Access Code & Plan activation — activate with a license code on first launch and manage or switch your code anytime in Settings > About.\n"
        "• Added compiled core & licensing binaries in release builds with online verification and plan limits.",
    ),
    (
        "1.2.4",
        "2026-11-19",
        "• 2x faster Smart Auto-Deploy & spells — drops troops, siege, heroes, and spells cleanly with smarter red-line avoidance and no double Hero or spell glitches.\n"
        "• Overnight stability & auto-recovery — eliminates long-run slowdowns and automatically reopens LDPlayer or Clash of Clans if the game freezes or crashes.\n"
        "• New Auto-stop options — added \"When no walls left\", \"Wait until loot is full after timer\", and \"Turn off PC\" support across all bot windows.\n"
        "• Safer, more accurate wall upgrades — stops unnecessary scrolling and fixes double-digit counts and 2-row Upgrade button clicks.\n"
        "• Faster UI & chest handling — instant Play/Settings/History windows, always-visible bot names on pills, and smoother Tap! chest detection.",
    ),
    (
        "1.2.3",
        "2026-11-17",
        "• Faster farming & Smart Auto-Deploy — deploys Troops, Siege, Heroes, then Spells cleanly with no repeated Hero ability taps.\n"
        "• Cleaner loot search — skips and hides resources set to 0, while reading 7-digit loot accurately even during 2x–4x boosts.\n"
        "• Reliable centered zoom-out — fixes sideways camera pan and speeds up zoom before attacks.\n"
        "• Faster, safer wall upgrades — finds wrapped Gold/Elixir Upgrade & More buttons cleanly and prevents wrong single-wall popups.\n"
        "• Smoother controls & surrender — prevents UI freezes during raids and exits immediately once Return Home appears.",
    ),
    (
        "1.2.2",
        "2026-11-17",
        "• Play window now always starts with Smart Auto Deploy ON by default, with a toggle to switch to a recorded attack for that run.\n"
        "• Skipped Destination Location and Additional Tasks pages automatically during updates while keeping them for fresh installs.\n"
        "• In-app auto-updater now launches the installer targeting the active Macrorivai folder directly.\n"
        "• Enabled unbuffered setup output and improved live download speed/progress reporting in the installer dashboard.",
    ),
    (
        "1.2.1",
        "2026-11-17",
        "• Redesigned the Play / Start dialog into a cleaner, non-scrollable two-column layout with generated Clash-matched resource icons and section symbols that fit small and DPI-scaled laptop screens.\n"
        "• Fixed rare sideways camera dragging during ADB zoom-out with atomic two-finger pinch frames and base-entry settle.\n"
        "• Updated Bonus event troops to deploy extra event troops using Smart Auto-Deploy (perimeter surround, red-zone avoidance, and retries).\n"
        "• Reduced Tap! chest detection delays with friendly status pills and made Smart Auto Deploy the default attack for fresh setups.\n"
        "• Added Updates by version history in Settings > About, version-filtered update notes, and hid developer-only buttons in packaged builds.",
    ),
    (
        "1.2.0",
        "2026-11-16",
        "• Added Smart Auto-Deploy (4-Sides Surround) as the default attack — farm without recordings, with red-zone avoidance, retries, Siege/Hero handling, and core spells.\n"
        "• Added automatic 2x minimum loot scaling during Battle Bake boosts and fixed shifted loot scanning.\n"
        "• Updated reward handling for Tap!, Continue, and Star Bonus Claim screens.\n"
        "• Added automatic sole-LDPlayer detection, independent Multi-LDPlayer settings, and Windows Security Alert auto-dismissal.\n"
        "• Added 1-click Restart on the Floating Controller, 12s configurable stalled-battle surrender, and an interactive onboarding tutorial.\n"
        "• Improved wall-upgrade accuracy, recording/ADB stability, and redesigned the update installer UI.",
    ),
    (
        "1.1.3",
        "2026-11-09",
        "• Added Event troops / Deploy leftover troops mode with first-base skip and shifted recorded troop slots.\n"
        "• Automatic detection, fast 4-spot batch deployment, and verification for remaining troops before heroes.\n"
        "• Simultaneous loot scanning and enemy-base zoom-out, plus wall-upgrade and screen-detection fixes.",
    ),
    (
        "1.1.2",
        "2026-11-09",
        "• Added in-app auto-update checking, download verification, and safer settings/preset preservation during updates.",
    ),
    (
        "1.1.0",
        "2026-11-08",
        "• Added Multi-LDPlayer Floating Controllers, Start presets, smart wall upgrades, and background ADB streaming/recording.",
    ),
    (
        "1.0.0",
        "2026-10-18",
        "• Initial release with Clash of Clans base searching, ADB/screen modes, recorded attacks, and wall upgrading.",
    ),
)


def _strip_whats_new_prefix(text: str) -> str:
    text = str(text or "").strip()
    if text.lower().startswith("what's new:"):
        text = text.split(":", 1)[1].lstrip()
    return text


def version_history(extra_release: Release | None = None, installed_version: str | None = None) -> list[dict]:
    """Return user-facing update notes grouped per version, newest first."""
    installed = str(installed_version or current_version()).strip().lstrip("v")
    try:
        installed_t = version_tuple(installed)
    except ValueError:
        installed_t = None

    by_ver: dict[str, dict] = {}
    for ver, date, notes in VERSION_HISTORY:
        by_ver[ver] = {"version": ver, "date": date, "notes": notes.strip()}

    rel = extra_release or _last_release[0]
    if rel is not None:
        for ver, text in rel.changelog:
            existing = by_ver.get(ver, {"version": ver, "date": ""})
            by_ver[ver] = {"version": ver, "date": existing.get("date", ""), "notes": _strip_whats_new_prefix(text)}
        if rel.version not in by_ver and rel.notes:
            by_ver[rel.version] = {"version": rel.version, "date": "", "notes": _strip_whats_new_prefix(rel.notes)}

    out = []
    for ver, item in by_ver.items():
        try:
            ver_t = version_tuple(ver)
        except ValueError:
            continue
        status = ""
        if installed_t is not None:
            if ver_t == installed_t:
                status = "installed"
            elif ver_t > installed_t:
                status = "available"
        out.append((ver_t, {**item, "status": status}))
    out.sort(key=lambda pair: pair[0], reverse=True)
    return [item for _ver_t, item in out]


def fetch_release(url=None, timeout=CHECK_TIMEOUT):
    """Read the preferred feed, falling back to Dropbox when it is unavailable."""
    if url:
        rel = _fetch_release_url(url, timeout)
        _last_release[0] = rel
        return rel
    failures = []
    for manifest_url in MANIFEST_URLS:
        try:
            rel = _fetch_release_url(manifest_url, timeout)
            _last_release[0] = rel
            return rel
        except Exception as exc:
            host = urllib.parse.urlsplit(manifest_url).netloc or "unknown feed"
            failures.append(f"{host}: {exc}")
    raise OSError("all update feeds failed (" + "; ".join(failures) + ")")


def updates_dir():
    base = os.environ.get("LOCALAPPDATA") or os.path.expanduser("~")
    return os.path.join(base, "Macroribai", "updates")


def installer_path(release):
    return os.path.join(updates_dir(), release.filename)


def cleanup_update_cache():
    """Remove partial downloads and installers no newer than the installed app."""
    folder = updates_dir()
    try:
        names = os.listdir(folder)
        installed = version_tuple(current_version())
    except (OSError, ValueError):
        return 0
    removed = 0
    for name in names:
        remove = name.lower().endswith(".part")
        match = _CACHED_INSTALLER_RE.fullmatch(name)
        if match:
            try:
                remove = version_tuple(match.group(1)) <= installed
            except ValueError:
                remove = False
        if not remove:
            continue
        try:
            os.remove(os.path.join(folder, name))
            removed += 1
        except OSError:
            pass
    return removed


def verify_installer(path, release):
    try:
        if os.path.getsize(path) != release.size:
            return False
        digest = hashlib.sha256()
        with open(path, "rb") as fh:
            for chunk in iter(lambda: fh.read(1024 * 1024), b""):
                digest.update(chunk)
        return digest.hexdigest() == release.sha256
    except OSError:
        return False


def download_installer(release, progress=None, cancel_event=None):
    """Try each mirror and expose the installer only after size/hash validation."""
    folder = updates_dir()
    os.makedirs(folder, exist_ok=True)
    final = installer_path(release)
    if verify_installer(final, release):
        return final
    partial = final + ".part"
    failures = []
    for download_url in release.download_urls:
        if cancel_event and cancel_event.is_set():
            raise TimeoutError("Download cancelled by user")
        request = urllib.request.Request(
            download_url, headers={"User-Agent": f"Macrorivai/{current_version()}"})
        digest = hashlib.sha256()
        total = 0
        try:
            with net.urlopen(request, timeout=DOWNLOAD_TIMEOUT) as response, \
                    open(partial, "wb") as fh:
                if response.geturl().split(":", 1)[0].lower() != "https":
                    raise ValueError("installer redirected away from HTTPS")
                while True:
                    if cancel_event and cancel_event.is_set():
                        raise TimeoutError("Download cancelled by user")
                    chunk = response.read(256 * 1024)
                    if not chunk:
                        break
                    total += len(chunk)
                    if total > release.size:
                        raise ValueError("installer is larger than the manifest")
                    fh.write(chunk)
                    digest.update(chunk)
                    if progress:
                        progress(total, release.size)
            if cancel_event and cancel_event.is_set():
                raise TimeoutError("Download cancelled by user")
            if total != release.size or digest.hexdigest() != release.sha256:
                raise ValueError("downloaded installer did not pass verification")
            os.replace(partial, final)
            return final
        except Exception as exc:
            if cancel_event and cancel_event.is_set():
                try:
                    os.remove(partial)
                except OSError:
                    pass
                raise TimeoutError("Download cancelled by user") from exc
            host = urllib.parse.urlsplit(download_url).netloc or "unknown mirror"
            failures.append(f"{host}: {exc}")
            try:
                os.remove(partial)
            except OSError:
                pass
    if cancel_event and cancel_event.is_set():
        raise TimeoutError("Download cancelled by user")
    raise OSError("all installer mirrors failed (" + "; ".join(failures) + ")")


class UpdateDownloadDialog(ctk.CTkToplevel):
    """Clean live download progress window showing speed, time remaining, and bytes."""

    def __init__(self, master, release, cancel_event):
        super().__init__(master)
        self.release = release
        self.cancel_event = cancel_event
        self.title(f"Macrorivai v{release.version} Update")
        try:
            from .ui.settings import apply_window_icon
            apply_window_icon(self)
        except Exception:
            pass
        self.resizable(False, False)
        self.attributes("-topmost", True)
        self.configure(fg_color="#f4f6f8")

        self._last_time = time.time()
        self._last_bytes = 0
        self._live_speed = 0.0

        card = ctk.CTkFrame(self, width=440, fg_color="white", corner_radius=12)
        card.pack(fill="both", expand=True, padx=12, pady=12)

        ctk.CTkLabel(
            card, text=f"Downloading Macrorivai v{release.version}",
            text_color="#111827", anchor="w",
            font=ctk.CTkFont("Segoe UI", 15, "bold")
        ).pack(fill="x", padx=16, pady=(14, 2))

        self.lbl_subtitle = ctk.CTkLabel(
            card, text="Connecting to update server...",
            text_color="#667085", anchor="w", font=ctk.CTkFont("Segoe UI", 11)
        )
        self.lbl_subtitle.pack(fill="x", padx=16, pady=(0, 10))

        bar_frame = ctk.CTkFrame(card, fg_color="transparent")
        bar_frame.pack(fill="x", padx=16, pady=(0, 12))

        self.progress_bar = ctk.CTkProgressBar(
            bar_frame, height=14, corner_radius=7,
            progress_color="#12b8b8", fg_color="#e5e7eb"
        )
        self.progress_bar.pack(side="left", fill="x", expand=True, padx=(0, 10))
        self.progress_bar.set(0.0)

        self.lbl_pct = ctk.CTkLabel(
            bar_frame, text="0%", text_color="#12b8b8",
            font=ctk.CTkFont("Segoe UI", 12, "bold"), width=45, anchor="e"
        )
        self.lbl_pct.pack(side="right")

        stats_frame = ctk.CTkFrame(card, fg_color="#f9fafb", corner_radius=8)
        stats_frame.pack(fill="x", padx=16, pady=(0, 14))

        r1 = ctk.CTkFrame(stats_frame, fg_color="transparent")
        r1.pack(fill="x", padx=12, pady=(8, 4))
        ctk.CTkLabel(r1, text="Downloaded:", text_color="#667085", font=ctk.CTkFont("Segoe UI", 11), width=130, anchor="w").pack(side="left")
        self.lbl_down = ctk.CTkLabel(r1, text=f"0.0 MB of {release.size / (1024 * 1024):.1f} MB", text_color="#111827", font=ctk.CTkFont("Segoe UI", 11, "bold"), anchor="w")
        self.lbl_down.pack(side="left", fill="x", expand=True)

        r2 = ctk.CTkFrame(stats_frame, fg_color="transparent")
        r2.pack(fill="x", padx=12, pady=4)
        ctk.CTkLabel(r2, text="Transfer speed:", text_color="#667085", font=ctk.CTkFont("Segoe UI", 11), width=130, anchor="w").pack(side="left")
        self.lbl_speed = ctk.CTkLabel(r2, text="-- MB/s", text_color="#111827", font=ctk.CTkFont("Segoe UI", 11, "bold"), anchor="w")
        self.lbl_speed.pack(side="left", fill="x", expand=True)

        r3 = ctk.CTkFrame(stats_frame, fg_color="transparent")
        r3.pack(fill="x", padx=12, pady=(4, 8))
        ctk.CTkLabel(r3, text="Estimated time left:", text_color="#667085", font=ctk.CTkFont("Segoe UI", 11), width=130, anchor="w").pack(side="left")
        self.lbl_time = ctk.CTkLabel(r3, text="Calculating...", text_color="#111827", font=ctk.CTkFont("Segoe UI", 11, "bold"), anchor="w")
        self.lbl_time.pack(side="left", fill="x", expand=True)

        btn_frame = ctk.CTkFrame(card, fg_color="transparent")
        btn_frame.pack(fill="x", padx=16, pady=(0, 14))
        ctk.CTkButton(
            btn_frame, text="Cancel", width=92, height=30, fg_color="transparent",
            border_width=1, border_color="#d6dbe1", text_color="#111827",
            hover_color="#eef2f5", font=ctk.CTkFont("Segoe UI", 11),
            command=self._cancel
        ).pack(side="right")

        self.protocol("WM_DELETE_WINDOW", self._cancel)
        self.bind("<Escape>", lambda _e: self._cancel())
        self.after(50, self._center)

    def _center(self):
        try:
            self.update_idletasks()
            w, h = self.winfo_width(), self.winfo_height()
            if self.master and hasattr(self.master, "winfo_exists") and self.master.winfo_exists():
                x = self.master.winfo_x() + (self.master.winfo_width() - w) // 2
                y = self.master.winfo_y() + (self.master.winfo_height() - h) // 2
            else:
                x = (self.winfo_screenwidth() - w) // 2
                y = (self.winfo_screenheight() - h) // 2
            self.geometry(f"+{max(0, x)}+{max(0, y)}")
        except Exception:
            pass

    def _cancel(self):
        self.cancel_event.set()
        try:
            self.destroy()
        except Exception:
            pass

    def update_progress(self, done, total):
        try:
            now = time.time()
            elapsed = now - self._last_time
            if elapsed >= 0.4:
                diff = done - self._last_bytes
                if diff >= 0 and elapsed > 0:
                    current_speed = diff / elapsed
                    if self._live_speed == 0.0:
                        self._live_speed = current_speed
                    else:
                        self._live_speed = 0.7 * current_speed + 0.3 * self._live_speed
                self._last_time = now
                self._last_bytes = done

            total_mb = total / (1024 * 1024)
            done_mb = done / (1024 * 1024)
            fraction = min(1.0, max(0.0, done / total)) if total > 0 else 0.0
            pct = int(fraction * 100)

            self.progress_bar.set(fraction)
            self.lbl_pct.configure(text=f"{pct}%")
            self.lbl_down.configure(text=f"{done_mb:.1f} MB of {total_mb:.1f} MB")
            self.lbl_subtitle.configure(text=f"Downloading update installer ({pct}%)...")

            if self._live_speed > 0:
                if self._live_speed >= 1024 * 1024:
                    speed_str = f"{self._live_speed / (1024 * 1024):.1f} MB/s"
                else:
                    speed_str = f"{self._live_speed / 1024:.0f} KB/s"
                self.lbl_speed.configure(text=speed_str)

                rem_bytes = max(0, total - done)
                rem_secs = int(rem_bytes / self._live_speed)
                if rem_secs < 4:
                    time_str = "A few seconds"
                elif rem_secs < 60:
                    time_str = f"{rem_secs} seconds"
                elif rem_secs < 3600:
                    time_str = f"{rem_secs // 60}m {rem_secs % 60}s"
                else:
                    time_str = f"{rem_secs // 3600}h {(rem_secs % 3600) // 60}m"
                self.lbl_time.configure(text=time_str)
            else:
                self.lbl_speed.configure(text="--")
                self.lbl_time.configure(text="Calculating...")
        except Exception:
            pass


class UpdateManager:
    """Owns the one startup check for the main Macroribai process."""

    def __init__(self, root, is_running=None):
        self.root = root
        self.is_running = is_running or (lambda: False)
        self._checking = False
        self._downloading = False
        self._offered = set()
        self._deferred = None
        self._idle_polling = False
        self._ui_queue = queue.Queue()
        self._ui_polling = False
        self._in_drain = False

    def _root_alive(self):
        if getattr(self.root, "_closed", False):
            return False
        winfo = getattr(self.root, "winfo_exists", None)
        if callable(winfo):
            try:
                return bool(winfo())
            except Exception:
                return False
        return True

    def schedule(self, delay_ms=2500):
        self.root.after(delay_ms, self.check_async)

    def _start_ui_poll(self):
        if self._ui_polling or not self._root_alive():
            return
        self._ui_polling = True
        try:
            self.root.after(60, self._drain_ui_queue)
        except Exception:
            self._ui_polling = False

    def _drain_ui_queue(self):
        if self._in_drain:
            return
        self._in_drain = True
        try:
            if not self._root_alive():
                self._ui_polling = False
                return
            while True:
                try:
                    cb = self._ui_queue.get_nowait()
                except queue.Empty:
                    break
                try:
                    cb()
                except Exception:
                    pass
        finally:
            self._in_drain = False
        if (self._checking or self._downloading or not self._ui_queue.empty()) and self._root_alive():
            try:
                self.root.after(60, self._drain_ui_queue)
                return
            except Exception:
                pass
        self._ui_polling = False

    def _ui(self, callback):
        """Queue a UI callback safely from any worker thread without touching Tk from that thread."""
        if not self._root_alive():
            return
        self._ui_queue.put(callback)

    def _defer_if_running(self, callback):
        """Queue the newest update prompt until the macro reaches an idle boundary."""
        if not self.is_running():
            return False
        self._deferred = callback
        if not self._idle_polling:
            self._idle_polling = True
            try:
                self.root.after(1000, self._poll_until_idle)
            except Exception:
                self._idle_polling = False
        return True

    def _poll_until_idle(self):
        try:
            if self.is_running():
                self.root.after(1000, self._poll_until_idle)
                return
            self._idle_polling = False
            callback, self._deferred = self._deferred, None
            if callback:
                callback()
        except Exception:
            self._idle_polling = False

    def check_async(self, manual=False):
        if self._checking:
            if manual:
                messagebox.showinfo("Macrorivai update", "An update check is already running.", parent=self.root)
            return
        self._checking = True

        def worker():
            try:
                release = fetch_release()
                if version_tuple(release.version) > version_tuple(current_version()):
                    self._ui(lambda: self._offer_download(release, force=manual))
                elif manual:
                    version = current_version()
                    self._ui(lambda: messagebox.showinfo(
                        "Macrorivai update",
                        f"Macrorivai v{version} is up to date.", parent=self.root))
            except Exception as exc:
                # Startup must never be delayed or covered by a network-error popup.
                if manual:
                    error = str(exc)
                    self._ui(lambda: messagebox.showerror(
                        "Macrorivai update",
                        "The update feed could not be checked.\n\n"
                        f"Check your internet connection and try again.\n\n{error}", parent=self.root))
            finally:
                self._checking = False

        threading.Thread(target=worker, name="update-check", daemon=True).start()
        self._start_ui_poll()

    def _offer_download(self, release, force=False):
        if not self._root_alive():
            return
        if self._defer_if_running(lambda: self._offer_download(release, force=force)):
            return
        if release.version in self._offered and not force:
            return
        self._offered.add(release.version)
        cached = installer_path(release)
        if verify_installer(cached, release):
            self._offer_install(release, cached)
            return
        notes_text = release.notes_for(current_version())
        notes = f"\n\n{notes_text}" if notes_text else ""
        if not messagebox.askyesno(
                "Macrorivai update",
                f"Macrorivai {release.version} is available.{notes}\n\nDownload it now?\n"
                "You can keep using the app while it downloads.", parent=self.root):
            return
        log.log(f"Downloading Macrorivai {release.version} update...")

        cancel_event = threading.Event()
        dialog = None
        try:
            dialog = UpdateDownloadDialog(self.root, release, cancel_event)
        except Exception:
            dialog = None

        self._downloading = True
        last_progress_at = [0.0]

        def progress(done, total):
            now = time.monotonic()
            if dialog and (done >= total or now - last_progress_at[0] >= 0.1):
                last_progress_at[0] = now
                self._ui(lambda d=done, t=total: dialog.update_progress(d, t))
            if done == total:
                log.log("Update download: 100%")

        def worker():
            try:
                try:
                    path = download_installer(release, progress, cancel_event=cancel_event)
                except TimeoutError:
                    log.log("Update download was cancelled")
                    if dialog:
                        self._ui(dialog.destroy)
                    return
                except Exception as exc:
                    if cancel_event.is_set():
                        log.log("Update download was cancelled")
                        if dialog:
                            self._ui(dialog.destroy)
                        return
                    log.log(f"Update download failed: {exc}")
                    if dialog:
                        self._ui(dialog.destroy)
                    self._ui(lambda: messagebox.showerror(
                        "Macrorivai update",
                        "The update could not be downloaded or verified.\n\n"
                        "Macrorivai is unchanged. Try again the next time you open it.", parent=self.root))
                    return

                if dialog:
                    self._ui(dialog.destroy)
                log.log(f"Macrorivai {release.version} update is ready")
                self._ui(lambda: self._offer_install(release, path))
            finally:
                self._downloading = False

        threading.Thread(target=worker, name="update-download", daemon=True).start()
        self._start_ui_poll()

    def _offer_install(self, release, path):
        if not self._root_alive():
            return
        if self._defer_if_running(lambda: self._offer_install(release, path)):
            return
        if not messagebox.askyesno(
                "Macrorivai update ready",
                f"Macrorivai {release.version} is downloaded and verified.\n\n"
                "Install it now? Macrorivai will close while the installer runs.", parent=self.root):
            return
        try:
            subprocess.Popen(
                [path, f"/DIR={os.path.abspath(config.ROOT)}", "/UPDATE=1"],
                cwd=os.path.dirname(path),
            )
        except OSError as exc:
            messagebox.showerror("Macrorivai update", f"The installer could not be opened.\n\n{exc}", parent=self.root)
            return
        if hasattr(self.root, "_closed"):
            self.root._closed = True
        self.root.after(250, self.root.destroy)


def schedule_startup_check(root, is_running=None, delay_ms=2500):
    """Schedule and retain the updater for the lifetime of the main window."""
    cleanup_update_cache()
    manager = UpdateManager(root, is_running=is_running)
    root._update_manager = manager
    manager.schedule(delay_ms=delay_ms)
    return manager
