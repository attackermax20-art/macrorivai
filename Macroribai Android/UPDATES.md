# Android updates — v0.1.1-prototype

Online hosting is not configured yet. This build contains the updater, but no release can be discovered
until the publisher supplies a working HTTPS JSON feed. The installed v0.1.0 does not have an updater:
install v0.1.1 over it manually once, without uninstalling. Saved attacks stay in the same app-private
storage because the application ID and prototype signing identity are retained.

## User flow

- Opening the app, validated internet reconnection, and the 30-minute timer trigger a small metadata
  check while the app or a user-started capture session is active. Checks are throttled and never start
  a download. There is no always-running update daemon while Macroribai is closed.
- A newer compatible version offers **Download / Later**, showing version, download size, notes and
  download host. Mobile data may be used only after the user presses Download.
- Download shows bytes/progress and **Cancel**. Failure or cancellation never silently resumes or retries
  the APK transfer. A later retry asks for Download approval again.
- **Later** postpones an automatic offer for 24 hours; manual Check/Review remains available. A background
  discovery can notify the user without opening a dialog over the game or interrupting playback.
- A verified download remains available after reopening the app. **Install** is a separate user action.
  It stops capture/playback, re-verifies the APK and opens Android's installer. If Android first needs
  permission to install updates from this source, the user returns and presses Install again.
- Installer cancellation is not reported as success. Settings and attacks are not cleared by the updater.

## Publisher setup

1. Choose an HTTPS host that can serve a small JSON file and a direct APK download. Nothing has been
   published from this workspace. Normal authenticated cloud-sharing HTML pages are not APK/feed URLs.
2. Set the JSON feed URL in `app/src/main/res/values/updates.xml` (`default_update_feed`) **before building**
   the APK shared with users. For local configuration, the app's Updates page also accepts that URL.
3. Increase `VERSION_CODE` for each newer build and update `VERSION`. Keep `.signing/prototype.jks`
   secure and preserved. A different signer/package is rejected rather than replacing the installed app.
4. Build the APK, then prepare its feed locally:

```powershell
.\tools\prepare-update-feed.ps1 -ApkUrl 'https://your-host/releases/Macroribai-Android-v0.1.1-prototype.apk' -Notes 'Describe the changes here.'
```

5. Upload the built APK first. Publish the generated `releases/android-update.json` last at the configured
   feed URL. The generator uses the exact version, file size and SHA-256 of the APK already built.
6. Do not edit version/hash/size fields independently of the artifact. A broken/truncated/wrongly signed
   download is rejected. When changing hosting, keep the original feed URL available for existing installs.

Feed shape (illustrative only; do not publish these placeholder values):

```json
{
  "schemaVersion": 1,
  "applicationId": "com.macroribai.android.prototype",
  "versionCode": 2,
  "versionName": "0.1.1-prototype",
  "minSdk": 34,
  "apkUrl": "https://your-host/releases/Macroribai-Android-v0.1.1-prototype.apk",
  "sha256": "<exact APK SHA-256, 64 hexadecimal characters>",
  "sizeBytes": 0,
  "notes": "Release notes"
}
```

The app accepts HTTPS only, follows a bounded number of HTTPS redirects, limits metadata/download size,
and verifies actual file size, SHA-256, APK package, newer version, minimum Android level and installed
signing certificate before offering installation. A hash in the HTTPS feed is a transport integrity check;
the installed-app signing identity is the authenticity check. The endpoint receives an ordinary update
request; captured game frames, saved attacks and diagnostics are not uploaded by this feature.

No live update/download/install test was performed. At the user's request this task packages the code
without running tests; the publisher must configure hosting before the user can exercise the online flow.
