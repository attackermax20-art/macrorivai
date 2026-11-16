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
import re
import subprocess
import threading
import urllib.parse
import urllib.request
from dataclasses import dataclass
from tkinter import messagebox

from macroribai import config, log


PRIMARY_MANIFEST_URL = "https://raw.githubusercontent.com/s2023102048-ux/macroribai/main/latest.json"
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
_CACHED_INSTALLER_RE = re.compile(r"Macroribai-Update-v(\d+\.\d+\.\d+)\.exe\Z", re.IGNORECASE)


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
    expected_filename = f"Macroribai-Update-v{version}.exe"
    for url in urls:
        parsed = urllib.parse.urlsplit(url)
        filename = os.path.basename(parsed.path)
        if parsed.scheme != "https" or not parsed.netloc:
            raise ValueError("download URL must use HTTPS")
        if filename != expected_filename:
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
    request = urllib.request.Request(url, headers={"User-Agent": f"Macroribai/{current_version()}"})
    with urllib.request.urlopen(request, timeout=timeout) as response:
        if response.geturl().split(":", 1)[0].lower() != "https":
            raise ValueError("update feed redirected away from HTTPS")
        payload = response.read(128 * 1024 + 1)
    if len(payload) > 128 * 1024:
        raise ValueError("update manifest is too large")
    return parse_manifest(json.loads(payload.decode("utf-8")))


_last_release: list[Release | None] = [None]

VERSION_HISTORY = (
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


def download_installer(release, progress=None):
    """Try each mirror and expose the installer only after size/hash validation."""
    folder = updates_dir()
    os.makedirs(folder, exist_ok=True)
    final = installer_path(release)
    if verify_installer(final, release):
        return final
    partial = final + ".part"
    failures = []
    for download_url in release.download_urls:
        request = urllib.request.Request(
            download_url, headers={"User-Agent": f"Macroribai/{current_version()}"})
        digest = hashlib.sha256()
        total = 0
        try:
            with urllib.request.urlopen(request, timeout=DOWNLOAD_TIMEOUT) as response, \
                    open(partial, "wb") as fh:
                if response.geturl().split(":", 1)[0].lower() != "https":
                    raise ValueError("installer redirected away from HTTPS")
                while True:
                    chunk = response.read(1024 * 1024)
                    if not chunk:
                        break
                    total += len(chunk)
                    if total > release.size:
                        raise ValueError("installer is larger than the manifest")
                    fh.write(chunk)
                    digest.update(chunk)
                    if progress:
                        progress(total, release.size)
            if total != release.size or digest.hexdigest() != release.sha256:
                raise ValueError("downloaded installer did not pass verification")
            os.replace(partial, final)
            return final
        except Exception as exc:
            host = urllib.parse.urlsplit(download_url).netloc or "unknown mirror"
            failures.append(f"{host}: {exc}")
            try:
                os.remove(partial)
            except OSError:
                pass
    raise OSError("all installer mirrors failed (" + "; ".join(failures) + ")")


class UpdateManager:
    """Owns the one startup check for the main Macroribai process."""

    def __init__(self, root, is_running=None):
        self.root = root
        self.is_running = is_running or (lambda: False)
        self._checking = False
        self._offered = set()
        self._deferred = None
        self._idle_polling = False

    def schedule(self, delay_ms=2500):
        self.root.after(delay_ms, self.check_async)

    def _ui(self, callback):
        try:
            self.root.after(0, callback)
        except Exception:
            pass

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
                messagebox.showinfo("Macroribai update", "An update check is already running.", parent=self.root)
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
                        "Macroribai update",
                        f"Macroribai v{version} is up to date.", parent=self.root))
            except Exception as exc:
                # Startup must never be delayed or covered by a network-error popup.
                if manual:
                    error = str(exc)
                    self._ui(lambda: messagebox.showerror(
                        "Macroribai update",
                        "The update feed could not be checked.\n\n"
                        f"Check your internet connection and try again.\n\n{error}", parent=self.root))
            finally:
                self._checking = False

        threading.Thread(target=worker, name="update-check", daemon=True).start()

    def _offer_download(self, release, force=False):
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
                "Macroribai update",
                f"Macroribai {release.version} is available.{notes}\n\nDownload it now?\n"
                "You can keep using the app while it downloads.", parent=self.root):
            return
        log.log(f"Downloading Macroribai {release.version} update in the background...")

        def progress(done, total):
            # Avoid flooding the chathead; completion and errors are reported separately.
            if done == total:
                log.log("Update download: 100%")

        def worker():
            try:
                path = download_installer(release, progress)
            except Exception as exc:
                log.log(f"Update download failed: {exc}")
                self._ui(lambda: messagebox.showerror(
                    "Macroribai update",
                    "The update could not be downloaded or verified.\n\n"
                    "Macroribai is unchanged. Try again the next time you open it.", parent=self.root))
                return
            log.log(f"Macroribai {release.version} update is ready")
            self._ui(lambda: self._offer_install(release, path))

        threading.Thread(target=worker, name="update-download", daemon=True).start()

    def _offer_install(self, release, path):
        if self._defer_if_running(lambda: self._offer_install(release, path)):
            return
        if not messagebox.askyesno(
                "Macroribai update ready",
                f"Macroribai {release.version} is downloaded and verified.\n\n"
                "Install it now? Macroribai will close while the installer runs.", parent=self.root):
            return
        try:
            subprocess.Popen([path], cwd=os.path.dirname(path))
        except OSError as exc:
            messagebox.showerror("Macroribai update", f"The installer could not be opened.\n\n{exc}", parent=self.root)
            return
        self.root.after(250, self.root.destroy)


def schedule_startup_check(root, is_running=None):
    """Schedule and retain the updater for the lifetime of the main window."""
    cleanup_update_cache()
    manager = UpdateManager(root, is_running=is_running)
    root._update_manager = manager
    manager.schedule()
    return manager
