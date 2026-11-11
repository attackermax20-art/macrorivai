# Macroribai Android — product and implementation plan

Status: implementation started on 25 October 2026 and now lives in the separate top-level `Macroribai Android` folder. The first prototype covers capture, gesture authoring/playback, calibration and diagnostics. Later roadmap features remain planned; physical-phone testing is pending. This document describes the full roadmap, not completed feature parity.
Planning date: 22 October 2026. Target: recent Android phones, standalone use without a PC, ADB, or root.

## 1. Product goal

Build a native Android app that brings Macroribai's useful PC automation features to the phone: loot search, attack playback, battle completion, wall upgrades, event handling, and clear troubleshooting. The game stays visible and the display stays on during an active session. One game instance runs at a time; named profiles store different user settings and attacks.

Initial compatibility target: Android 14–17 on modern ARM64 phones. Android 17 is a released platform as of this plan's date. This is a development and testing target, not a claim that every manufacturer/model is already supported. Start with normal landscape phones, then validate tablets and foldables separately. A fold, rotation, or display-size change must pause automation until coordinate mapping is revalidated.

Use a separate Android project and release line. Reuse the PC behavior specifications, image examples, and recording format where appropriate; rebuild Windows-specific input, capture, and UI for Android. Do not bundle the Windows Python runtime.

## 2. User experience

### First run

1. Welcome and a short explanation of how a visible-screen macro works.
2. Setup checklist showing Accessibility access, capture permission, floating controls, notifications, and any device-specific battery restriction that actually applies.
3. User opens Clash of Clans; app measures the game viewport and shows a calibration preview.
4. Built-in touch test verifies a tap and a hold/drag on a test canvas before an actual attack is enabled.
5. User chooses or creates an attack and saves a preset.

Permissions use the normal Android settings and confirmation screens. The app cannot silently enable its service or permanently suppress screen-capture consent. Some sideloaded installations may show Android's Restricted settings flow; provide an accurate explanation and current system instructions rather than claiming permissions are automatic.

### Daily use

Open Macroribai → select profile/preset → choose loot and stop conditions → Start → approve screen capture when required → open game → floating status shows progress.

The app must differentiate Pause, Stop, and stopping screen capture. Pause keeps the current session only while Android permits it. Stop ends input immediately and releases session resources. A capture session ended by the OS requires the user to start a new authorized session.

### Screens and controls

- **Start:** Profile, Preset, Target loot, Attack, End battle, Upgrade walls, Stop conditions, and Start.
- **Attacks:** folders, recordings, gesture editor, preview, duplication, rename, import/export, and delete with confirmation.
- **History:** sessions, loot, searches, destruction, walls, resource spending, elapsed time, and stop reason.
- **Settings:** detection, battle/events, device power behavior, storage, appearance/language, and updates.
- **Advanced tools:** image templates, tap points, calibration, and diagnostics. Normal users get working defaults.
- **Floating chathead:** Play, Pause/Resume, Stop, Settings, Debug; one short status underneath. Expand details only when requested.
- **Ongoing notification:** session status and accessible Pause/Stop controls as an alternative if the chathead is obscured.

Labels must be explicit. Empty resource inputs show `-` and mean ignored; `Max` is a separate selection. Use English action/status wording consistently, with optional Filipino UI text later. Tutorial highlights attach to actual visible controls and update when the screen layout changes. Debug includes Tutorial test rather than adding a second permanent tutorial button.

## 3. PC feature parity

| PC feature | Planned Android behavior |
| --- | --- |
| Gold/Elixir/Dark target loot | All three resources; Any/All; blank means ignored; short forms such as 300K and 2M |
| Enemy search | Read loot, evaluate targets, Next when unsuitable, wait for a new stable base |
| Attack folders and recordings | Multiple variants per folder; fixed selection or random variation; show which variant played |
| Tap, hold, drag and timing | Android gesture playback with duration, waits, path preview, cancellation handling, and validated coordinates |
| Auto end by destruction | Configurable percentage; do not end early when configured high-loot conditions apply |
| Stalled battle | End when valid destruction readings stay unchanged for 20 seconds; unreadable scans do not start or complete the timer |
| Fast forward | Detect the available 1x button and verify the intended speed; no repeated blind tapping that cycles speed |
| Return Home and popups | Recognize normal results, surrender confirmation, rewards, reconnection and Buildings & Heroes; bounded recovery |
| Wall upgrades | Gold first, Elixir second, affordability calculation, dynamic controls, final verification; details below |
| Pick a Reward | Configurable loot/troop preferences, skip full resources, fallback preferences, troop-bar offset handling |
| Treasure chest | Four taps at about 0.8 seconds; wait 2 seconds after the fourth; look for Continue; bounded extra hits if needed |
| Leftover troops | Optional deployment after the recorded sequence, using the configured path and repeat limit |
| Zoom out | Tested two-finger pinch instead of Ctrl+wheel; home preparation and after closing the wall panel; no extra mini-zoom inserted before replay |
| Loot/wall overlays | Optional aligned, equal-size labels outside resource bars and concise selection/affordability feedback |
| Snips and click points | Multiple image variants per screen/button; scaled regions and editable points; add new variants without replacing old ones |
| Start presets | Save, rename, duplicate, choose and export presets; remember the last selection per profile |
| Stop rules | Resource amounts/Max with Any/All; elapsed time or clock time; add attack-count limit as an optional improvement |
| History and statistics | Session and all-time attacks, searches, loot, walls, resource spending and duration |
| Debug and evidence | Region preview, recognition scores, loot-read preview, green tap circles/drag lines, screenshots, exportable logs |
| Recent error video | Optional short rolling recording; phone storage/memory budget; configurable retention rather than an unbounded full-resolution buffer |
| Sound/status feedback | Optional sound/vibration and a specific stop/pause reason |

### Wall behavior to preserve

1. Read own loot before deciding whether the wall trigger is met.
2. Open Build; for each post-attack wall cycle, open filters and leave **Cost Min as the only selected/yellow option**. Clear other selected resource/type filters.
3. Stop scrolling once the first valid affordable wall row is found in the verified ascending-cost list. Read row price, count, resource availability and screen position.
4. Calculate Gold count using `floor((gold - 100000) / unitPrice)`, capped by available walls and **170 per batch**. Elixir has no 100k reserve. Ignore negative/zero affordability.
5. Show, for example, `Can upgrade 12 walls with Gold` before selection.
6. Detect the current action layout: Upgrade More, +1, +10, remove, Gold upgrade, Elixir upgrade and single-wall confirmation can move or disappear.
7. Account for the initial selected wall when entering Upgrade More. Build ones before tens: for 36 total, initial 1 + five additional +1 actions + three +10 actions. Never tap a saved +10 location when that button is absent. The counter increments on dispatched actions, without OCR after every add.
8. Let the UI settle and use the authoritative total price/resource in the confirmation to verify the expected count and spend. A delivered gesture is not proof the game accepted it. On mismatch, cancel, re-evaluate and perform only bounded correction; never approve an uncertain spend.
9. After Gold, **search the wall list again for Elixir**, because row position, price and count can change.
10. Handle 1–9 walls, no +10, a final single wall, and different five-/six-button layouts.
11. Close the Buildings & Heroes panel with X, then zoom out as part of home preparation before searching for another attack.

Do not port an old bug just to match existing code. The behavior above is the acceptance contract, including the user's later corrections.

## 4. Recording and playback — feasibility gate

Native tap/drag injection is supported through Accessibility gestures. However, recording every natural finger movement over another app while simultaneously passing that same touch through unchanged is not equivalent to Windows mouse recording. A touchable overlay intercepts touches; a pass-through overlay does not receive the complete touch path. Android's motion-event listening API also consumes requested input sources rather than transparently delivering the same stream to the game.

Ship a dependable **gesture editor** as the baseline: use a current game screenshot to place taps, draw deployment paths, set hold/drag durations and waits, preview the numbered timeline, then test the sequence. Add a guided record-and-replay mode only after a physical-device prototype proves its behavior. It may capture one gesture and play it after release; that is a different experience from seamless live recording and must be labeled accurately. Do not promise invisible global recording, unsupported privileged input, or root-based workarounds.

Requirements for all authoring modes:

- Store normalized positions inside the measured **game viewport**, not raw display pixels.
- Store reference aspect ratio, viewport/calibration metadata, gesture timestamps and format version.
- Recompute capture-to-screen mapping for camera cutouts, navigation/status bars, edge-to-edge layout, letterboxing and orientation.
- Validate alignment with stable game UI anchors. Normalized coordinates alone do not compensate for different game camera positions or troop-bar layouts.
- Preserve pointer order, holds, paths, variable movement timing where supported, and gaps. Use continuation segments when needed; do not blindly dispatch every sample as a separate new gesture.
- Serialize gesture work and use completion/cancellation callbacks. Pause/Stop cancels safely; interrupted drags do not blindly resume halfway through a changed battle.
- Use one consistent camera setup at recording and replay. Keep pinch zoom separate from deployment.
- Show green tap circles and drag paths in test preview. Debug preview is visual only by default; actual input tests require the user to select that test.
- PC recording import is optional compatibility work: validate geometry/timing and troop-bar alignment before enabling playback. Existing corrupted/clamped recordings cannot be reconstructed automatically.

## 5. Phone-specific improvements

### Reliable sessions

- Provide a tested keep-display-awake option for an active visible session; release any session setting on Stop. This is a prototype gate while Clash is foreground: setting `FLAG_KEEP_SCREEN_ON` on Macroribai's background activity/service is not sufficient. If a device needs a user-configured screen-timeout setting, show that accurately rather than silently claiming the screen will stay on. A CPU wake lock does not keep the display lit.
- Detect game visibility and pause when the user opens another app, an incoming-call/system screen obscures it, or capture becomes unavailable.
- Revalidate screen state before resuming. Never tap a different app or the lock screen.
- Capture stopped by lock/system action/process death ends the run cleanly. Ask for fresh capture consent on the next Start; never claim an automatic locked-phone restart.
- Show separate statuses for game connection, Accessibility service, screen capture and recognition readiness.
- Bounded retries with a clear reason: `Game not visible`, `Capture permission ended`, `Cannot read wall total`, etc. Unknown screens save evidence and stop/pause rather than repeatedly pressing Back.

### Battery, heat and storage

- Configurable low-battery stop, pause on high thermal status, optional stop when charger disconnects, and a charging status display.
- Device-specific power-management instructions only when needed; detect revoked access and service termination.
- Optional lower brightness while running only after testing that the method does not corrupt captured frames or block touches; restore the previous setting at Stop.
- Battery temperature is identified as battery temperature, not reported as CPU temperature.
- Error capture off or lightweight by default: bounded compressed clips/screenshots, retention limit, storage usage and Clear debug files action.
- Recovery after a heat or low-power interruption requires a recognized state; do not resume a partially deployed recording automatically.

### Easier setup and support

- Bundled common screen/template variants plus an Add variant tool for changed skins/animations.
- Calibration preview and `Test detection` before starting a long run.
- Share a diagnostic package containing app/device versions, state log and optional game-only screenshots; preview before sharing.
- Local processing for OCR and image matching, with required recognition assets bundled. Macroribai needs no backend subscription or internet for its own detection; the game still needs its connection.
- Export/import profiles, presets, attacks and custom templates. Separate device calibration from shareable attack settings.
- Updates preserve data through versioned migrations and automatic pre-migration backup. Do not reset templates or attacks during ordinary upgrades.

## 6. Android architecture

Proposed stack: Kotlin, Jetpack Compose, coroutines, MediaProjection capture service, Accessibility gesture service, OpenCV/native image matching where useful, and bundled local OCR plus a fast digit reader. Room/DataStore or equivalent stores history/settings. Use the platform file picker for explicit import/export.

Keep the implementation separated into these responsibilities:

1. Capture: latest timestamped frame, resize/visibility callbacks, capture lifecycle.
2. Viewport mapper: canonical game coordinates ↔ captured pixels ↔ physical touch coordinates.
3. Recognition: small resource/button/list regions, template alternatives, confidence and fresh-frame validation.
4. Gesture executor: a single serialized input owner, pointer continuation and cancellation.
5. Automation state machine: Home → preparation/walls → Find Match → Search → Deploy → Battle → Results/Events → Home.
6. Session controller: permissions, Stop/Pause, battery/thermal conditions and game visibility.
7. Repository/UI: presets, attacks, history, diagnostics and backups.

Speed comes from reusing a recent frame within a detection pass, cropping to relevant regions, reading digits before expensive OCR, adaptive scan rates and waiting for actual screen transitions. Invalidate cached frames/row positions after input changes the screen. Do not run full-screen OCR continuously or overlap two automation loops. Measure capture, recognition, gesture and wait latency separately.

## 7. Desktop-only features and replacements

| Desktop feature | Android decision |
| --- | --- |
| ADB devices, ports and connection menu | Omitted; normal app permissions and readiness indicators |
| Multiple LDPlayers/chatheads running concurrently | Omitted; one visible game session, multiple saved profiles |
| Screen + Mouse input mode | Replaced by Accessibility gesture input |
| Ctrl+mouse-wheel zoom | Replaced by validated two-finger pinch |
| Windows shortcuts/hotkeys | Launcher icon, floating controls, ongoing notification; optional Quick Settings shortcut later |
| Shut down PC / close LDPlayer | Replaced by stopping macro/capture and releasing screen-awake behavior |
| Raw emulator /dev/input access | Omitted; no dependency on root or shell privileges |
| Windows system monitor | Phone battery, charging, thermal status and session statistics only |
| Windows installer/Python dependencies | Signed Android APK with required runtime/assets bundled |

Do not add parallel background accounts, automatic account credential handling, screen-off automation, or silent installation as promised features.

## 8. Delivery phases and exit criteria

### Phase 0 — platform prototype

Prove capture, tap/hold/drag, two-finger pinch, overlay behavior, Stop and viewport mapping on a physical modern Android phone. Investigate guided recording and decide its supported experience. Verify capture consent and lock behavior on current Android. Use a test canvas before game integration.

Exit: mixed gestures land on the intended test targets, drag duration/order is measured, cancellation is handled, overlays do not swallow playback, the screen remains awake during the tested foreground-game session, and capture/touch coordinates remain aligned across supported navigation/cutout settings. If live recording cannot meet this gate, ship the editor and keep live recording experimental.

### Phase 1 — usable attack version

Setup checklist, Start, floating controls, profiles/presets, gesture authoring/preview, ROI loot reader, template variants, search/attack/battle/results loop, percentage/20-second-stall end, fast forward, stop rules, logs and a signed test APK.

Exit: repeated end-to-end sessions complete without positional drift or duplicate deployment. Test interruptions, wrong game visibility, blank loot targets, unreadable OCR and fresh capture after locking.

### Phase 2 — feature parity

Wall upgrades, Gold→fresh Elixir search, rewards/treasure, leftover troops, advanced template/tap-point editing, HUD, detailed history, tutorial/Debug tools and optional recent-error video.

Exit: wall counts 1, 2, 5, 7, 9, 10, 11, 36, 97 and 170 are covered by repeatable image/selection tests; representative physical-device cases prove absent +10 and changed layouts. Wrong totals/resources never reach Okay. Event screens terminate correctly with bounded retries.

### Phase 3 — release hardening

Battery/thermal/storage controls, backup/import/export, data-preserving updates, support package, localization polish and multi-brand testing. Confirm native-library compatibility on current phones as part of packaging checks.

Exit: record an actual tested compatibility matrix across available Pixel/Samsung and at least one additional major OEM, Android 14–17 where devices are available, common landscape ratios, gesture/three-button navigation and cutouts. Run multi-hour sessions while measuring battery/heat/memory; test interrupted sessions and APK upgrades with saved data. Untested devices remain explicitly unverified.

All phases are part of the roadmap. A prototype APK is not described as the complete phone version. Schedule and APK-size commitments follow Phase 0 measurements rather than being guessed now.

## 9. Distribution and updates

Use a signed release APK and a stable application ID/signing identity. A later APK updates the existing installation after the normal Android confirmation and must preserve presets, attacks, custom templates and history. Back up the signing key securely; losing it can prevent ordinary updates. Initial delivery may be direct APK sharing; verify current Android installation/developer-verification requirements and the actual install flow before distribution. Do not promise automatic Play Store approval or silent APK updates.

Include version number, changelog, installed-version display, backup instructions, first-run guide and a compatibility report. Keep beta and stable artifacts clearly labeled. Importing old PC content is an optional guided conversion, not a reason to overwrite existing Android data.

## 10. Evidence and reference sources

PC inventory: `macroribai/config.py`, `ui/start_dialog.py`, `ui/settings.py`, `bot/flow.py`, `walls.py`, `treasure.py`, `reward.py`, `leftovers.py`, `mouse_recorder.py`, `replay.py`, `history.py`, and `recorder.py` in this workspace. These identify existing behavior; Android implementations still need independent verification.

Official platform references checked during planning:

- Android 17 release/status: https://developer.android.com/blog/posts/android-17-is-here and https://developer.android.com/about/versions/17
- Capture consent, foreground-service declaration, dimensions, resize callbacks and lock termination: https://developer.android.com/media/grow/media-projection
- Gesture dispatch, cancellation, motion-event restrictions and overlay APIs: https://developer.android.com/reference/android/accessibilityservice/AccessibilityService
- Gesture continuation: https://developer.android.com/reference/android/accessibilityservice/GestureDescription.StrokeDescription
- Visible-window keep-screen-on flag: https://developer.android.com/reference/android/view/WindowManager.LayoutParams#FLAG_KEEP_SCREEN_ON
- Keep-screen-on activity/background restrictions: https://developer.android.com/develop/background-work/background-tasks/awake/screen-on
- Restricted settings and user control: https://support.google.com/android/answer/12623953
- APK update identity/signing: https://developer.android.com/google/play/app-updates and https://developer.android.com/studio/publish/app-signing
- Current distribution verification: https://developer.android.com/developer-verification

The architecture, phased scope, UX choices and acceptance gates above are proposed engineering decisions. Documentation confirms platform capabilities and restrictions; it does not establish that Macroribai has already passed physical-device tests.
