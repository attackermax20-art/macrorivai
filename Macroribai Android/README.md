# Macroribai Android

Standalone Android prototype in its own project directory. The existing PC app remains separate.

## Current build: 0.1.1-prototype

Requires Android 14 or newer (minimum API 34). Built with Android SDK 36; compatibility with individual
newer Android releases and OEM models must still be checked on actual phones. No PC, ADB or root is
needed to use the installed app. Development tools are only needed to rebuild it.

Implemented: Accessibility setup, authorized screen capture, floating tools, actual-input test canvas,
manual screenshot calibration, tap/hold/drag editor and visual preview, single-sequence playback,
explicit pinch test, local saved attacks, JSON import/export and diagnostic text sharing.

Added in 0.1.1: automatic metadata update checks, per-download consent, cancellable transfer/progress,
APK integrity/signing validation, and an explicit Android installer handoff. Hosting is not configured;
see [UPDATES.md](UPDATES.md) before distributing an online-enabled build. Install this build manually
once over v0.1.0 to get the updater.

Not yet implemented: automatic loot recognition/search, farming/battle loop, executable wall upgrades,
reward/chest handling, thermal/battery policies and passive global finger recording. The core contains
budget/loot rules for future phases; those rules do not yet automate the game.

See [TESTING.md](TESTING.md) for the phone walkthrough. The full roadmap is in the workspace's
`docs/ANDROID_PLAN.md`.

## Build

From this directory in PowerShell:

```powershell
.\build.ps1 -CoreTests
```

The project-local bootstrap obtains a portable JDK17, Android SDK36/build-tools36 and Gradle8.13 from
their official hosts. No system Java, registry or PATH setting is changed. First setup downloads several
hundred MB and creates an ignored `.tools` cache. The default build uses official Android command-line
resource/DEX/signing tools. Android Studio can open the Gradle project normally; `build.ps1 -Gradle`
additionally invokes its Gradle build and lint tasks where Java loopback communication works.

The development host for this first prototype cannot start a Gradle daemon because Java NIO fails to
connect to its loopback socket; Gradle/lint execution was not claimed as successful. The direct SDK
build avoids that dependency and compiles the complete app.

To package without running tests or artifact checks:

```powershell
.\tools\build-direct.ps1 -SkipVerification
```

Output: `releases/Macroribai-Android-v0.1.1-prototype.apk` (versioned from `VERSION`/`VERSION_CODE`).

The direct build keeps a generated prototype signing key in `.signing/prototype.jks`. Preserve that
folder for updates to this prototype installation; it is not part of the distributed APK or Git history.
It is a development signing identity, not the final production identity. Application ID:
`com.macroribai.android.prototype`. Install later prototype updates over the same app rather than
uninstalling if you want to retain attacks. A future production app will use a separately managed identity.

## Boundaries

- Playback controls one visible Clash of Clans instance. The display stays on and the game stays in front.
- Each capture session uses Android's confirmation prompt. Locking/stopping capture ends the session.
- This build requests full-display capture to keep screenshot and touch coordinates in the same space.
  Frames remain in process memory unless the user saves an attack preview. Network access fetches update
  metadata and user-approved APK downloads only; game frames/attacks are not uploaded.
- Manual calibration, unchanged game camera position, and matching reference display size are required.
  Rotation/resizing or app-window changes stop playback. Re-capture/recalibrate when the layout changes.
- Tools hide and become non-touchable during replay; notification Pause/Stop must be enabled first.
- Stop removes pending actions and lifts a held pointer at the next continuation boundary (up to about
  250ms plus Android scheduling). Pause stops the sequence; the next replay starts from the beginning.
- Screen-awake behavior is applied to the test activity only at this stage. Long unattended game sessions
  and device power policies have not yet been implemented/validated.
- Native Android Java UI/services keep this proof of concept small and dependency-free. The proposed
  Kotlin/Compose UI in the roadmap can be adopted when the phone input/capture prototype is validated.

No physical phone was controlled or tested during this task. The user requested to do phone testing.
