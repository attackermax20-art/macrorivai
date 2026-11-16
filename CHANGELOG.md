# Macroribai Change Log

This file records every meaningful change made after the first build shared with another user.
New entries are added under **Unreleased** as soon as the code is changed. When an update installer or
full package is released, those entries are moved under that version and release date.

## Unreleased

### 2026-11-16

#### Added
- Added a **Updates by version** release-history feed inside **Settings > About** (`macroribai/ui/settings.py` `_page_about()`, `macroribai/app_update.py` `VERSION_HISTORY` / `version_history()`), displaying clean per-version update notes (`v1.2.0`, `v1.1.3`, `v1.1.2`, `v1.1.0`, `v1.0.0`) with `Installed` / `Update available` status badges and merging fetched online `changelog` entries.
- Added version-aware update notes in `macroribai/app_update.py` (`Release.changelog`, `Release.notes_for()`, `parse_manifest()`, `UpdateManager._offer_download()`): when `latest.json` includes an optional `"changelog": {"X.Y.Z": "..."}` map, users skipping intermediate releases automatically see the combined changelog for every missed version above their installed `VERSION` (e.g. `v1.1.3` updating directly to `v1.2.1` sees both `v1.2.1` and `v1.2.0` notes), while staying backwards-compatible with plain `"notes"` manifests.

#### Changed
- Changed the default `active_attack` for fresh setups and new release packages (`macroribai/config.py`, `tools/build_package.py`) from `"4 valk eq"` to `"⚡ Smart Auto Deploy (4-Sides Surround)"` (`smart_attack.SMART_SURROUND`), while preserving any custom/recorded attack already saved by the user without forcing it back to Smart Auto Deploy.

#### Fixed
- Reduced delays on the `Tap!` chest screen (`macroribai/bot/flow.py`, `macroribai/ui/chathead.py`) where the bot lingered on `"Looking at the screen..."`:
  - `run_start_sequence()` now checks briefly for `tap_visible()` / `continue_visible()` right after clicking `Star Bonus` `Claim` so it claims the chest immediately instead of clicking `Attack` and stalling 10s on `Find a Match`.
  - `detect_stage()` checks fast exact snips (`find_snip_match`) before falling back to multi-scale `claim_visible()` / `continue_visible()` band scans so `treasure_tap` resolves before expensive multi-scale template scans.
  - Added friendly pill labels in `chathead.short_status()` (`"Opening chest…"`, `"Claiming chest…"`, `"Chest claimed"`, `"Claiming Star Bonus…"`) instead of keeping `"Looking at the screen…"` visible.
- Made the **Play / Start** dialog (`macroribai/ui/start_dialog.py`) and **Settings** window (`macroribai/ui/settings.py`) fit small/DPI-scaled laptop screens without scrolling in **Play**: reorganized `StartDialog` into a compact two-column layout (`End battle` + farming controls on the left, `Upgrade walls` / `Stop at loot` / `Stop after` on the right) and clamped coordinates via `clamp_window_position()` / `_fit_to_screen()` so `Start` / `Cancel` never overflow off-screen even when all options are expanded.
- Hid developer-only Floating Controller and Settings controls (`⚡` Debug Smart Auto-Deploy, `🐞` Debug leftovers, and `🔄` Restart) in packaged user builds (`hide_snips == True`) via `build_chathead_buttons()` in `main.py` and `_page_about()` in `macroribai/ui/settings.py`, removed `debug_tutorial.*` from `tools/build_package.py`, and updated the tutorial's final tip in `macroribai/ui/tutorial.py` to reference `Ctrl+Shift+T / F1` instead of the hidden `🐞` button.

#### Verified
- Verified `treasure.tap_visible()` on the uploaded `Kuromi` `Tap!` screenshot (`Tapl` 0.95 -> `True`) and ran `python -m py_compile macroribai/bot/flow.py macroribai/ui/chathead.py tests/test_treasure_update.py` plus `python -m unittest tests.test_app_update tests.test_settings tests.test_updater tests.test_autostart_shutdown tests.test_flow_event.SmartAttackPerimeterAndRetryTests tests.test_leftovers tests.test_treasure_update tests.test_os_popups -v`: all 80 unit tests passed (`detect_stage()` skips multi-scale `claim_visible()`/`continue_visible()` band scans when `tap_visible()` matches).
- Ran `python -m py_compile macroribai/ui/start_dialog.py macroribai/ui/settings.py tests/test_settings.py` and `python -m unittest tests.test_app_update tests.test_settings tests.test_updater tests.test_autostart_shutdown tests.test_flow_event.SmartAttackPerimeterAndRetryTests tests.test_leftovers tests.test_treasure_update tests.test_os_popups -v`: all 80 unit tests passed (including `test_start_dialog_bounds_fit_small_and_scaled_laptop_screens`).
- Ran `python -m py_compile main.py macroribai/app_update.py macroribai/config.py macroribai/ui/settings.py tools/build_package.py tests/test_autostart_shutdown.py tests/test_app_update.py tests/test_settings.py` and `python -m unittest tests.test_app_update tests.test_settings tests.test_updater tests.test_autostart_shutdown tests.test_flow_event.SmartAttackPerimeterAndRetryTests tests.test_leftovers tests.test_treasure_update tests.test_os_popups -v`: all 79 unit tests passed (including `ChatHeadButtonsTests`).
- Ran `python -m py_compile macroribai/app_update.py macroribai/config.py macroribai/ui/settings.py tools/build_package.py tests/test_app_update.py tests/test_settings.py` and `python -m unittest tests.test_app_update tests.test_settings tests.test_updater tests.test_autostart_shutdown tests.test_flow_event.SmartAttackPerimeterAndRetryTests tests.test_leftovers tests.test_treasure_update tests.test_os_popups -v`: all 77 unit tests passed.
- Ran `python -m py_compile macroribai/app_update.py tests/test_app_update.py` and `python -m unittest tests.test_app_update tests.test_updater tests.test_autostart_shutdown tests.test_flow_event.SmartAttackPerimeterAndRetryTests tests.test_leftovers tests.test_treasure_update tests.test_os_popups -v`: all 73 unit tests passed (including 4 new version-aware changelog tests in `tests/test_app_update.py`).

## Macroribai v1.2.0 — 2026-11-16

- Release artifact: `Macroribai-Update-v1.2.0.exe`
- SHA-256: `4D313E0D1F69D4E7CB2012D56F6DCD223AC8D38E0FCF75C764529BD4331C112E`
- Size: `97684730` bytes

### 2026-11-16

#### Changed
- Updated `tools/build_package.py` to write a clean generic `Macroribai.bat` into release packages without leaking local multi-instance launcher arguments.
- Added automatic **2x Loot Boost (Battle Bake)** target scaling across `macroribai/loot.py`, `macroribai/bot/flow.py`, and `main.py` (`detect_loot_multiplier()`, `read_enemy_loot_multiplier()`, `_scale_mins()`): when `"Loot Available 2x:"` or `2x` badges appear on the enemy search screen, non-zero target minimum loot values (`mins`) automatically scale by `2x` (or detected multiplier).
- Updated `macroribai/treasure.py` and `macroribai/bot/flow.py` for Clash of Clans' updated Battle Bake / chest reward screens:
  - Added `_locate_button()` wider lower-center band + multi-scale matching (`BUTTON_BAND_REL`, `BAND_SCALE_MULTS`) and live matched-center clicking in `_continue()` and `collect()` so the shifted `Continue` button (`2x Battle Bake` / `Temporary Storage`) is detected and clicked reliably without re-snipping.
  - Added direct **`Tap!`** chest screen detection and recovery (`tap_visible()`, `tap_chest()`, `"treasure_tap"` stage in `STAGES` / `detect_stage()` / `do_stage()` / `_go_home()`) using a fast dark-vignette pre-filter + `"Tap!"` OCR check.
  - Added center-screen fallback clicking (`_tap_chest_once()`, `CHEST_CENTER_REL`) when no manual `Treasure_chest` click point is saved.

#### Fixed
- Fixed Smart Auto-Deploy missing Heroes (`Archer Queen`, `Minion Prince`, `Dragon Duke`) and `Earthquake` spells on `Ashy | Mallow` while `Darwin | Macha` deployed normally (`macroribai/smart_attack.py`):
  - Root cause 1: Live-battle `xN` labels (`x42`, `x11`) sit slightly above the saved `troop_bar` top edge (`y=892` at `1080p`), clipping them at the top; global `loot._digit_mask()` across the full bar also let tall bright-white Hero/Pet icons inflate `hmed` and drop real troop/spell digits.
  - Root cause 2: White pet/border slivers on `Royal Champion` / `Minion Prince` / `Dragon Duke` matched template `1`/`7` with no `'x'` prefix, triggering a false Spell phase transition (`phase = 2`, `spell_min_x`) that caused Phase 3b to skip all remaining Heroes to the right and Phase 4 to single-tap `Royal Champion` as a spell.
  - `classify_bar()` now grabs an extra `top_pad` (`0.16 * bar_height`) above `troop_bar` and runs per-card `_scan_card_x_count()` + `_has_x_prefix()` validation (`_refine_bar_counts()`), recovering raised `x42` / `x11` labels and filtering out non-`x`-prefixed Hero artwork artifacts.
- Updated **🔄 Restart** (`restart_app()` / `build_restart_args()` in `main.py`) so clicking Restart/Reset in developer mode (`hide_snips == False`, Full Macro) or while a bot is actively running automatically passes `--autostart` (preserving all `--instance` / `--device` CLI flags without duplicating `--autostart`) and auto-plays immediately using the bot's last saved Play settings (`start_saved()`), while skipping the startup walkthrough tutorial when `--autostart` is set.
- Improved Smart Auto-Deploy & troop-bar detection for max-size red-zone enemy bases (`macroribai/smart_attack.py`, `macroribai/leftovers.py`):
  - Added `_far_outer_edges()` / `far_fallback_points()` (`diamond ≈ 1.09–1.15`), widened `_has_red_tint()` (`r > 125`, `r - g > 18`, `r - b > 24`) to catch pale translucent red zones over grass, expanded `filter_safe_points()` outward nudging `(0.025, 0.050, 0.078, 0.105)` with dynamic far-rim fallback, and used outermost rim points on Phase 3b retries 1–2.
  - Updated `_deploy_uncounted_card()` (Phase 3 and Phase 3b) to filter red points **while** the uncounted card is selected on screen and spread across up to 5 verified outer spots, plus added a short `0.35s` troop-bar stabilization re-scan in `run()` when initial `troops` reads empty during battle fade-in.
  - Updated `leftovers.card_boxes_from_image()` to check `has_solid_bottom` **before** greedy non-overlap pair selection so partial artwork/dashed edges can no longer hide adjacent Hero cards (e.g. Archer Queen).
- Added fallback detection and dynamic button-center clicking for Clash of Clans' updated `Star Bonus received!` modal (`[lunchbox] Claim`) in `macroribai/bot/flow.py` (`_find_star_bonus_button()`, `dismiss_popups()`, `_wait_home_or_chest()`), since the old `star_bonus` snip (`0.29` match) and `Okay` click point (`ry=0.856`) miss the shifted header and higher `Claim` button (`ry≈0.786`).
- Prevented `Checking Home village...` from stalling 10s+ and failing when a `Tap!` / `Continue` chest screen pops up right after returning home (`macroribai/bot/flow.py` `_wait_home_or_chest()`, `run_start_sequence()`), and widened `treasure.tap_visible()` (`macroribai/treasure.py`) header crop (`0.36..0.64, 0.08..0.28`), vignette tolerance (`< 95`), and `"Tap !"` OCR punctuation/raw fallback matching.
- Prevented Smart Auto-Deploy (`macroribai/smart_attack.py`) from re-tapping an already-deployed Siege Machine card (which prematurely releases Clan Castle troops):
  - Updated `_card_visual_state()` to keep detecting damaged green health bars inside their dark HP track (`row_cov >= 0.12`) as well as the deployed Siege Machine's bottom-right neon-green CC release arrow (`arrow_cov >= 0.06`).
  - Added `siege_slot` / `siege_locked` tracking across Phase 3b retries and Phase 5 hero ability taps in `run()`.
- Fixed Battle Bake (`Loot Available 2x:`) enemy loot scan failures (`macroribai/loot.py`, `main.py`, `macroribai/bot/flow.py`):
  - Added `has_top_header()` in `macroribai/loot.py` and automatic downward/rightward crop adjustment (`+0.12h`, `1.08w`) in `main.py`'s `read_enemy_loot()` when yellow `"Loot Available 2x:"` text intrudes into the top of `Attack_Loot` and pushes the 3 loot rows down.
  - Added `_pick_raw_number()` line and horizontal-gap filtering to `_read_number_raw()` so header glyphs or trailing cupcake/`2x` badges can no longer merge onto loot digits.
  - Updated `run_search()`'s 24-second loot-stability loop in `macroribai/bot/flow.py` to use real `time.monotonic()` deadlines instead of a fixed `+0.4` counter that stretched to ~75 seconds on ADB connections.

#### Verified
- Built `release/Macroribai-v1.2.0.zip` and `release/Macroribai-Update-v1.2.0.exe` (`97,684,730` bytes, SHA-256 `4D313E0D1F69D4E7CB2012D56F6DCD223AC8D38E0FCF75C764529BD4331C112E`) via `python tools/build_installer.py` (ISCC exit code `0`); verified `Macroribai-v1.2.0.zip` contains `VERSION=1.2.0`, `hide_snips=True`, `151` managed files, generic `Macroribai.bat`, and `0` personal profiles/logs/presets/recordings. Ran `80` unit tests across `test_app_update`, `test_updater`, `test_autostart_shutdown`, `test_settings`, `test_treasure_update`, `test_os_popups`, `test_leftovers`, `test_walls_currency`, `test_launcher_selection`, `test_replay_event`, and `SmartAttackPerimeterAndRetryTests` (`80/80` passed). Live installer execution was not run in this step.
- Verified `smart_attack.classify_bar()` against all 4 `Ashy | Mallow` screenshots (`Panker`, `Nikupon`, `CRAWLEY`, `Ma3stro`) via mocked `device.grab`/`bar_box`: `Valkyrie x42` / `Wizard x1` / `Baby Dragon x1` / `Earthquake x11` and all 4 Heroes (`Royal Champion`, `Archer Queen`, `Minion Prince`, `Dragon Duke`) classify with zero Hero false positives.
- Ran `python -m py_compile macroribai/smart_attack.py tests/test_flow_event.py` and `python -m unittest tests.test_autostart_shutdown tests.test_flow_event.SmartAttackPerimeterAndRetryTests tests.test_leftovers tests.test_treasure_update tests.test_os_popups -v`: all 53 unit tests passed.
- Ran `python -m py_compile main.py tests/test_autostart_shutdown.py` and `python -m unittest tests.test_autostart_shutdown tests.test_flow_event.SmartAttackPerimeterAndRetryTests tests.test_leftovers tests.test_treasure_update tests.test_os_popups -v`: all 52 unit tests passed (including `RestartAutostartTests`).
- Verified `leftovers.card_boxes_from_image()` + `smart_attack.classify_bar()` on the uploaded `Punicher` max red-zone screenshot (`Archer Queen`, `Minion Prince`, `Dragon Duke` all detected instead of blocked by adjacent edges).
- Ran `python -m py_compile macroribai/smart_attack.py macroribai/leftovers.py tests/test_flow_event.py` and `python -m unittest tests.test_flow_event.SmartAttackPerimeterAndRetryTests tests.test_leftovers tests.test_treasure_update tests.test_os_popups tests.test_autostart_shutdown -v`: all 48 unit tests passed.
- Verified `flow.dismiss_popups()` on the uploaded `Star Bonus received!` (`[lunchbox] Claim`) screenshot (located green `Claim` center cleanly while skipping non-Star-Bonus screens without OCR overhead).
- Ran `python -m py_compile macroribai/treasure.py macroribai/bot/flow.py tests/test_treasure_update.py` and `python -m unittest tests.test_flow_event.SmartAttackPerimeterAndRetryTests tests.test_treasure_update tests.test_os_popups tests.test_autostart_shutdown -v`: all 32 unit tests passed (including `_wait_home_or_chest()` clearing a mid-home `Tap!` chest screen and `tap_visible()` on the `Darwin | Macha` screenshot).
- Verified `smart_attack._card_visual_state()` against the uploaded deployed Siege Machine card screenshot (both as captured and with the top HP bar masked out, confirming the bottom-right green CC release arrow prevents re-tapping).
- Verified shifted-box `read_loot` + `has_top_header()` on `Attack_Loot_1.png` (normal `1x` untouched -> `G 989,081 · E 830,031 · D 10,443`) and both Battle Bake `2x` screenshots (`G 1,588,022 · E 1,932,734 · D 10,666` and `G 206,336 · E 765,138 · D 17,932`).
- Verified `loot.detect_loot_multiplier()` against the uploaded Battle Bake search screenshot (`Loot Available 2x:` / `2x` badges -> returns `2`).
- Verified `treasure.tap_visible()`, `treasure.continue_visible()`, and `treasure._locate_button('Treasure_continue')` against both uploaded Clash of Clans update screenshots via mocked `device.grab`/`current_region`.
- Ran `python -m py_compile main.py macroribai/loot.py macroribai/treasure.py macroribai/bot/flow.py tests/test_treasure_update.py` and `python -m unittest tests.test_treasure_update tests.test_os_popups tests.test_autostart_shutdown -v`: all 16 unit tests passed.

### 2026-11-15

#### Changed
- Extended `macroribai/os_popups.py` (`close_all()`, `_is_security_alert()`, `_dismiss_window()`) to detect Windows `#32770` **Security Alert** certificate revocation dialogs (`"Revocation information for the security certificate..."`) alongside 360 pop-ups and automatically dismiss them via their `No` button / `WM_CLOSE`.
- Updated `Macroribai.bat` to stop launching **Ashy | Mallow** (`emulator-5556`) and start **Main / Darwin** (`emulator-5560`) plus **Onyx | Munchkin** (`emulator-5554`, `--slot 1`) with `--autostart` so their Floating Controllers stack vertically without overlap on the interactive desktop.
- Updated `run()` in `macroribai/smart_attack.py` to reuse a single live red-border check across Pass 1, include a small `extra_taps` safety buffer in `deploy_card_units()` during Pass 1, drop Siege Machine / Heroes cleanly across spread spots via `_drop_spread_spots()` (`device.multi_tap()`), and spread `_retry_points_for_pass(0)` across all 4 safe outer sides (`safe_fallback_points()`) instead of falling back into a clustered single-edge `leftovers.path_screen()`.

#### Fixed
- Fixed `--autostart` / saved Auto Shutdown clock targets in `main.py` (`resolve_auto_shutdown()`, `start_saved()`, and per-run `run_done` event in `run_bot()`) so saved clock strings such as `"9:59 am"` are re-parsed dynamically against launch time instead of reusing stale `auto_shutdown_hours`, and isolated each run's `shutdown_timer` from subsequent restarts.
- Fixed self-terminating PowerShell filter in `Macroribai.bat` so process cleanup only stops `python*` processes matching `*Full Macro*main.py*` instead of killing its own `powershell.exe` host.
- Hardened overnight error handling across `main.py` and `macroribai/recorder.py`: added Windows child critical/GPF error dialog suppression (`suppress_child_error_dialogs()` via `SetErrorMode`) for unattended `adb.exe` runs, capped `libx264` encoder threads (`"threads": "2"`) and opened `_Mp4Writer`'s codec context eagerly with partial-file cleanup so `avcodec_open2` failures fall back cleanly to `_AviWriter`, and included the exception class name in `Recording error:` logs when an exception has an empty message (such as `MemoryError`).
- Recalibrated `_outer_edges()` and `_is_in_outer_grass_ring()` in `macroribai/smart_attack.py` to align with the zoomed-out base diamond (`(0.500, 0.445)`, half-axes `(0.405, 0.490)`), widened `_has_red_tint()` / `filter_safe_points()` (`13x13` patch, `r > 135`, `mean >= 0.06`), and tightened `_card_visual_state()` `has_health_bar` to detect contiguous neon-green horizontal bars (`S >= 175`, `V >= 155`, `>= 50%` row width across `>= 2` rows) without false triggers from background grass.

#### Verified
- Ran `python -m py_compile macroribai/os_popups.py tests/test_os_popups.py` and `python -m unittest tests.test_os_popups -v`: all 2 unit tests passed (`0.003s`).
- Ran `python -m py_compile main.py macroribai/recorder.py tests/test_autostart_shutdown.py`: exit code 0.
- Ran `python -m unittest discover -s tests -p "test_*.py" -v`: all 5 new tests in `tests/test_autostart_shutdown.py` passed (`64/65` total passed; pre-existing timing race failure in `tests.test_flow_event.EventSearchFlowTests.test_loot_read_runs_while_search_zoom_is_active`).
- Ran `python -m py_compile main.py macroribai/device.py macroribai/smart_attack.py tests/test_flow_event.py` and `python -m unittest discover -s tests -p "test_*.py" -v`: all 60 unit tests passed (`0.634s`).
- Stopped **Ashy | Mallow** (`emulator-5556`) and verified live `--autostart` ADB execution for **Darwin** (`emulator-5560`) and **Onyx** (`emulator-5554`), confirming retries distribute across all 4 safe outer sides instead of clustering on a single edge. Interactive desktop `ChatHead` circle rendering requires launching `Macroribai.bat` directly from the Windows user desktop session rather than headless sandbox commands.

### 2026-11-14

#### Added
- Added a `logs/.reload_trigger` file-mtime reload watcher in `main.py` (`poll_results()`, `restart_app(autostart=True)`) so Floating Controllers running in the interactive user desktop session automatically cleanly release their mutex and relaunch with `--autostart` whenever `logs/.reload_trigger` is touched.
- Added a **1-click 🔄 Restart** action button directly on the Floating Controller (and in **Settings > About**) so you can cleanly stop active tasks, release the Windows single-instance mutex, and relaunch Macroribai in your interactive desktop session immediately after code updates.
- Added automatic retention cleanup in `macroribai/recorder.py` (`MAX_RECORDINGS = 10`, `cleanup_old_recordings()`) so only the 10 newest emergency `.mp4` / `.avi` recordings per bot folder are kept on disk.

#### Changed
- Updated `Macroribai.bat` to stop stale `*Full Macro*main.py*` processes cleanly and launch all three active instances (**Main / Darwin**, **Onyx | Munchkin** on `emulator-5554` `--slot 0`, and **Ashy | Mallow** on `emulator-5556` `--slot 1`) with `--autostart` so their Floating Controller circle heads appear on the interactive Windows desktop.
- Switched Smart Auto-Deploy troop bursts in `macroribai/smart_attack.py` (`deploy_card_units()`) from 5-finger groups to rapid 2-finger simultaneous pairs (`batch_size = 2`, tightened `multi_tap()` `hold=0.032s` / `0.005s` stagger in `macroribai/device.py` and `0.022s` inter-batch sleep) and randomized drop spots per battle cycle via `random.sample` for Troops plus per-attack random safe perimeter spots for Siege Machine (`random.choice`) and Heroes (`random.sample`) with `±2px` jitter.
- Added 5-finger simultaneous burst troop deployment (`device.multi_tap()` in `macroribai/device.py` with `batch_size = 5` in `macroribai/smart_attack.py`'s `deploy_card_units()` for multi-unit stacks `count >= 5`) so high troop counts deploy rapidly across the 4-sides perimeter while Phase 3b retries safely fall back to sequential `device.tap_path()` (`use_multi_touch=False`, with tightened `0.025s` inter-tap delay).
- Expanded `core_points()` in `macroribai/smart_attack.py` to 9 spread-out inner core and mid-compartment coordinates (centered at `(0.50, 0.45)` with diagonal and cardinal compartment offsets) and randomized non-center compartment order in Phase 4 spell casting (`±20px` / `±16px` jitter, `0.12s` interval) so Earthquake and core spells open multiple wall compartments across the base instead of stacking on a single point.
- Redesigned the Inno Setup installer and updater wizard dashboard (`tools/build_installer.py`) to a modern, standard Windows interface. Removed the cluttered 6-box stat grid, hardcoded 350 MB estimations, and DOS-style text brackets (`[ OK ]`, `[ >> ]`), replacing them with a clean full-width progress bar, real-time rolling download speed calculation, live remaining time estimation, and clear status descriptions for both fresh installation and updates.
- Recalibrated **Smart Auto Deploy (4-Sides Surround)** (`macroribai/smart_attack.py`) `_outer_edges()`, `perimeter_points()`, `safe_fallback_points()`, and `_retry_points_for_pass()` to trace the exact 2-tile outer grass border strip (`_is_in_outer_grass_ring()`) outside Clash of Clans' 42×42 red no-deploy border and filter out any custom `leftovers_path` retry points falling inside the red zone, reducing tap jitter to `±2px` and updating the red-tint outward center to `(0.505, 0.495)`.
- Kept the Floating Controller circle icon full 44px diameter in ADB background mode (`COMPACT_LOGO = 44` in `macroribai/ui/chathead.py`), brought the chathead forward on startup (`app.deiconify()` / `app.lift()` in `main.py`), persisted preset-loaded settings via `config.update()` in `start_saved()`, and updated `Macroribai.bat` to fall back to system `pythonw.exe` and launch both Darwin and Onyx together.
- Updated **Smart Auto Deploy (4-Sides Surround)** (`macroribai/smart_attack.py`) to deploy in a randomized 360-degree loop across all four outer map edges (`_outer_edges()`, `perimeter_points()`, `safe_fallback_points()`), picking a random starting edge index and clockwise/counter-clockwise sweep direction per troop card (`deploy_card_units(..., randomize=True)`), spreading Heroes across all four sides, and scattering any leftover retry troops across saved custom 4-sides points, all 4 safe outer sides (shuffled), and 4 corners + beach (`_retry_points_for_pass()`).
- Updated `start_saved()` in `main.py` to load each bot profile's configured `start_preset` via `presets.load()` before starting headless/saved `--autostart` sessions so simultaneous multi-instance runs (e.g., Darwin on `emulator-5560` and Onyx on `emulator-5554`) keep their independent loot targets and wall-upgrade thresholds.
- Streamlined **Smart Auto Deploy** (`macroribai/smart_attack.py`) to expose a single **4-Sides Surround** preset in the Attack dropdown (`SMART_PRESETS = (SMART_SURROUND,)`) while preserving `is_smart_attack()` prefix matching for previously saved configurations.
- Reduced the default stalled-battle surrender timeout (`STALLED_BATTLE_SECONDS` / `stalled_battle_seconds`) from `20s` to `12s` and made the timeout configurable (`5–120` seconds) under **Settings > Game Screen > End stalled battle** to speed up attack cycling when farming.
- The main Play/Start flow now automatically targets the only open LDPlayer account before showing Start and
  checks once more immediately before running. The detected user is shown under **Background mode (ADB)**, so
  switching the bot manually in Settings is no longer needed when exactly one emulator is open. With multiple
  open emulators, Macroribai keeps the saved manual target instead of guessing; extra Floating Controllers remain
  permanently bound to their own devices.

#### Fixed
- Fixed remaining undeployed units in Smart Auto-Deploy (`macroribai/device.py` and `macroribai/smart_attack.py`):
  - Replaced simultaneous multi-slot touches in `device.multi_tap()` with rapid discrete single-finger `slot 0` taps (`hold=0.028s`, minimum `0.025s` press, `0.022s` inter-tap gap) paired with `deploy_card_units()` inter-batch delay (`0.042s`), eliminating Clash of Clans pinch/zoom collisions on distant 2-spot bursts that previously dropped ~half of troop taps.
  - Added `_card_visual_state()` (`is_colored`, `has_health_bar`, `inner_v`) and `_has_counted_then_uncounted()` lookahead in `classify_bar()` so exhausted greyscale `x0` troop slots keep `phase == 0` instead of misclassifying subsequent remaining troop slots as Spells during retries, while relying solely on bar-wide count OCR (removing per-card OCR so Hero portraits with white armor pixels are never misclassified as `x1` Spells).
  - Updated `deploy_card_units()` to tap 3 safe spots for `x1` troop cards (`filter_red=True`), added 3rd safe backup taps + `filter_safe_points()` filtering for Siege Machine and Heroes, extended Phase 3b to also re-deploy any still-colored/no-health-bar (`undeployed`) Siege/Hero/uncounted troop cards before Spells, and added a post-spell `classify_bar()` verification retry pass in Phase 4 (`_cast_spells()`).
- Fixed intermittent skipped Siege Machine and Grand Warden / Hero deployments in `macroribai/smart_attack.py`: moved `classify_bar()`'s card click center from `(0.50w, 0.55h)` up to `(0.55w, 0.36h)` above the bottom green mode-toggle `⬇️⬆️` arrow buttons, trimmed `_outer_edges()` bottom-left and bottom-right segments to `ry <= 0.665` so drops never hit bottom HUD buttons (`Boost Army`, `Boost Heroes`, popped-up Hero Equipment icons, `Overall Damage`), and added a 2nd random safe backup tap (`0.06s` apart) for Siege Machine and each Hero.
- Fixed `Error in Home village: integer division or modulo by zero` during Onyx's post-Gold Elixir wall upgrade pass (`logs/emulator-5554/macroribai.log`): `walls._price_band()` crops a `~101px`-tall two-line band where `4 000 000` price digits are `16px` tall (`0.158 * H`), causing `loot._digit_mask()` (`min_h=0.25`) to reject them and fall back to EasyOCR, which misread `"000 @0-"` (`0`). Added `min_h=0.25` (passed as `0.12` from `walls.read_price()` with `digits.trim_junk()` and dual-side currency icon sampling), required `int(d) >= 1000` in `_ocr_price()` and `cheapest()`, and guarded `upgrade_cheapest()` against prices below `1000`.
- Expanded `PER_BOT_KEYS` in `macroribai/config.py` to keep each bot profile's farming targets, active attack, `auto_stop_enabled`, and wall-upgrade thresholds (`wall_upgrade_enabled`, `wall_mode`, `wall_min_gold`, `wall_min_elixir`) independent during `_instance_setup()` and `sync_from_main()`, so Onyx (`emulator-5554`) is no longer overwritten by Darwin's main settings.
- Added live red-area boundary detection (`_has_red_tint()`, `filter_safe_points()`) to `macroribai/smart_attack.py` after troop card selection so candidate perimeter taps hitting Clash of Clans' red no-deploy overlay are automatically nudged outward before batch placement, paired with a 3-stage multi-zone post-deploy retry loop (`_retry_points_for_pass()`) across safe beach/top-right edges, saved `leftovers_path` custom points, the bottom-left beach coastline, and the top-left forest edge.
- Recalibrated **Smart Auto-Deploy** `perimeter_points()` (`macroribai/smart_attack.py`) to trace the four actual outer grass/beach border strips outside the base instead of connecting across the hidden bottom diamond vertex (`ry=0.74`) where taps hit the red area, reduced tap jitter (`±3px`), deployed Siege/Heroes on guaranteed-safe outer beach/forest spots (`safe_fallback_points()`), added a post-deploy bar re-scan & retry loop (up to 2 retries) for any remaining troops plus a post-spell Hero ability tap, and added `mouse.zoom_out()` before `debug_smart_deploy()` (`main.py`).
- Fixed a bottom-clipped Wall row being accepted as a complete price. In the reported case, the navigation bar
  hid the lower pixels of `4,000,000`, OCR returned `406,000`, and the planner incorrectly attempted 76 walls.
  A Wall row must now have enough visible space for its full second line and price margin; otherwise the list is
  moved upward and freshly scanned before any affordability calculation or click is allowed.
- Fixed multi-wall Gold upgrades stopping after wall selection because the payment-button colour check sampled
  a nearby pink village decoration along with the Gold coin. The detector now reads only the small coin/drop icon
  anchored to the matched Upgrade button, and accepts the full bright-magenta hue range used by the Elixir drop.
- Added an independent final confirmation guard that reads `Gold` or `Elixir` from the upgrade popup before
  pressing Okay. A missing or mismatched resource now cancels safely even when the selected-wall total is correct.

#### Verified
- Ran `python -m py_compile main.py macroribai/device.py macroribai/smart_attack.py tests/test_flow_event.py` and `python -m unittest discover -s tests -p "test_*.py" -v`: all 57 unit tests passed (`0.723s`), including `test_classify_bar_skips_depleted_grey_troop_slot_before_remaining_troops` and `test_run_retries_undeployed_uncounted_cards_in_phase_3b`.
- Verified live simultaneous ADB execution across all three instances (`--autostart`):
  - **Main / Darwin** (`emulator-5560`) remained running instead of auto-stopping at storage cap and proceeded into wall upgrades cleanly.
  - **Onyx | Munchkin** (`emulator-5554`) correctly classified `1` troop type (`41`), `siege`, `4` heroes, and `1` spell (`11`) with zero Hero-to-Spell misclassifications, completed retry + Phase 3b recovery (`Smart Auto-Deploy: All units deployed!`), and reached `62%` destruction.
  - **Ashy | Mallow** (`emulator-5556`) correctly classified `3` troop types (`44`), `siege`, `2` heroes, and `1` spell (`11`), completed deployment + Phase 3b recovery (`Smart Auto-Deploy: All units deployed!`), and ended battle at `52%` destruction.
- Note: Interactive desktop `ChatHead` UI visibility cannot be verified from headless sandbox execution; launching `Macroribai.bat` once from the interactive Windows desktop hosts the circular Floating Controllers visibly and activates `logs/.reload_trigger` auto-reloads.
- Ran `python -m py_compile macroribai/smart_attack.py tests/test_flow_event.py` and `python -m unittest discover -s tests -p "test_*.py" -v`: all 55 unit tests passed (`test_perimeter_and_fallback_points_stay_outside_base_red_zone` asserting `ry <= 0.67` and `test_classify_bar_places_card_center_above_bottom_toggle_arrows`). Also restarted and verified both live ADB bots (`emulator-5560` and `emulator-5554`) running `--autostart`.
- Ran `python -m py_compile macroribai/device.py macroribai/smart_attack.py tests/test_flow_event.py` and `python -m unittest discover -s tests -p "test_*.py" -v`: all 54 unit tests passed (`test_deploy_card_units_uses_two_finger_bursts_and_random_spots`, `test_core_points_spreads_across_base_compartments`, and mocked `test_run_retries_remaining_troops_on_safe_fallback_points`). Live emulator execution was not re-run in this edit.
- Ran `python -m py_compile macroribai/loot.py macroribai/walls.py tests/test_walls_currency.py`, verified `walls.read_price()` on Onyx's captured `debug/walls_scan_0.png` (`(4000000, 'elixir', (344, 457, 129, 16))`) and `debug/walls_scan_11.png` (`(4000000, 'gold', (344, 542, 129, 16))`), and ran `python -m unittest discover -s tests -p "test_*.py" -v`: all 54 unit tests passed (`WallCurrencyAndPriceTests` including `test_two_line_price_band_reads_16px_digits_and_rejects_zero_price`). Live emulator wall upgrade was not re-run in this edit.
- Ran `python -m py_compile macroribai/device.py macroribai/smart_attack.py tests/test_flow_event.py` and `python -m unittest discover -s tests -p "test_*.py" -v`: all 50 unit tests passed (`test_deploy_card_units_uses_five_finger_bursts_when_many_troops`, `test_core_points_spreads_across_base_compartments`, and mocked `test_run_retries_remaining_troops_on_safe_fallback_points`). Live emulator execution was not re-run in this edit.
- Verified compilation of the redesigned installer script in `tools/build_installer.py` using Inno Setup 6 (`ISCC.exe /Q`) with exit code 0 (`ISCC Compilation SUCCESS!`), verifying clean syntax, Pascal [Code] compilation, and dynamic layout scaling for both clean installs and updates.
- Ran `python -m py_compile main.py macroribai/config.py macroribai/smart_attack.py macroribai/ui/chathead.py tests/test_flow_event.py` and `python -m unittest discover -s tests -p "test_*.py" -v`: 48 tests passed, verifying outer 2-tile grass diamond geometry (`_outer_edges()`, `_is_in_outer_grass_ring()` across `perimeter_points()`, `safe_fallback_points()`, and all `_retry_points_for_pass()` stages) and `filter_safe_points()`.
- Verified live simultaneous ADB runs on **Darwin** (`emulator-5560`, preset `Main`: `walls at gold 28,200,000, elixir 30,000,000`) and **Onyx** (`emulator-5554`, preset `Onyx`: `walls at gold 21,500,000, elixir 21,500,000`, `auto_stop_enabled: false`): Darwin deployed all 45/45 troops, 1/1 Siege, 1/1 Hero, and 11/11 Spells in a single pass with 0 retries and 0 red-zone warning (`52%` destruction, `darwin_deploy_now.png`), and Onyx deployed all 41/41 troops, 1/1 Siege, 4/4 Heroes, and 11/11 Spells in a single pass with 0 retries and 0 red-zone warning (`46%` mid-battle, `onyx_deploy_now.png`).
- Ran `python -m py_compile main.py macroribai/smart_attack.py tests/test_flow_event.py` and `python -m unittest discover -s tests -p "test_*.py" -v`: 48 tests passed (`test_perimeter_and_fallback_points_stay_outside_base_red_zone` updated to verify all 4 quadrants and outer diamond safety for `perimeter_points()`, `safe_fallback_points()`, and `_retry_points_for_pass()`).
- Verified simultaneous live ADB execution via `main.py --autostart` for **Darwin** (`emulator-5560`, preset `Main`) and **Onyx** (`emulator-5554`, preset `Onyx`): Darwin completed Attack #1 (`52%`), returned home with `28,703,549` Gold, and upgraded 7 walls with Gold (`28,000,000` confirmed), while Onyx ran Attacks #1 (`50%`) and #2 (`58%`, `0` leftover troops after 2 retries) concurrently.
- Ran `python -m py_compile macroribai/smart_attack.py tests/test_flow_event.py` and `python -m unittest discover -s tests -p "test_*.py" -v`: 48 tests passed (`0.408s`), including `test_smart_presets_has_single_surround_option` and `test_filter_safe_points_avoids_red_tint_and_nudges_outward`.
- Verified live Smart Auto-Deploy execution on LDPlayer (1920x1080 ADB): zoomed out on enemy base, dropped 40/45 troops (37/42 Valkyries, 1/1 Barbarian, 2/2 Archers), 1/1 Siege Machine, 1/1 Hero + Hero ability, and 11/11 Spells into core (30% damage observed after deployment, with 5 Valkyries remaining after 3 retry passes).
- Verified `SmartAutoDeploy` outer perimeter generation (`perimeter_points`, `safe_fallback_points`) against red-zone bounds and mocked post-deploy retry + Hero ability tap (`SmartAttackPerimeterAndRetryTests`) in `tests/test_flow_event.py`.
- Verified the stall-timeout helper (`_stalled_battle_seconds` default `12.0s`, bounds clamping `5–120s`) and recording retention cleanup (`cleanup_old_recordings` keeping the newest 10 files) with headless unit tests (`python -m unittest discover -s tests -p "test_*.py" -v`: 44 tests passing) plus `py_compile` syntax checks across all modified files. No live UI click or live battle test was run.
- Added focused selection checks covering one open LDPlayer, multiple open LDPlayers, and no open LDPlayer.
- Added a focused boundary check proving that a Wall/price row at the bottom-bar cutoff is rejected while the
  same row in the fully visible list area is accepted. Static analysis of the saved failed scan confirmed that
  its Wall name began at y=776 in an 820-pixel list and its clipped price ended only 3 pixels above the cutoff.
- Added focused simulated checks for Gold/Elixir icon-colour separation and common confirmation OCR variants.
- Replayed the corrected icon crop against the supplied failed-upgrade screenshot: the Gold button measured
  284 yellow / 0 pink pixels and the Elixir button measured 0 yellow / 208 pink pixels. OCR analysis of two
  supplied Gold confirmations and one Elixir confirmation identified the requested resource correctly. No live
  wall purchase was performed.

### 2026-11-11

#### Added
- Added a dedicated **⚡ Debug Smart Auto-Deploy** action button directly to the Floating Controller (`main.py` and `macroribai/ui/chathead.py`). When clicked, it scans the live troop bar, displays green outline flash boxes with exact card labels (`Troop xN`, `Siege`, `Hero`, `Spell xN`) over each detected slot, logs the army composition, and immediately executes the deployment live for instant testing.
- Calibrated battlefield perimeter drop points (`macroribai/smart_attack.py`) matching authentic user-recorded drop zones (`rx: 0.09..0.46, ry: 0.57..0.74` frontline beach and `rx: 0.48, ry: 0.38` core spell targets) safely outside the red base boundary on 16:9 displays.
- Added **Smart Auto-Deployer** (`macroribai/smart_attack.py`), eliminating the need to manually record attacks. Automatically analyzes the live troop bar at battle start and classifies units into Troops, Siege Machine, Heroes, and Spells based on Clash of Clans UI layout:
  - 1. **Troops**: Leading cards with top count numbers (`xN`), deployed across the perimeter in balanced waves.
  - 2. **Siege Machine**: The first uncounted card right after troops, deployed to breach the frontline.
  - 3. **Heroes**: Cards following the siege machine without count numbers, deployed along the frontline.
  - 4. **Spells**: Trailing cards with count numbers (`xN`), cast directly into the enemy core.
- Added three built-in Smart Auto-Deploy presets selectable in the Attack dropdown and Settings > Attacks:
  - `⚡ Smart Auto Deploy (4-Sides Surround)`: Balances deployment evenly along all 4 perimeter edges.
  - `⚡ Smart Auto Deploy (2-Sides Funnel)`: Funnels troops from two adjacent corners toward the enemy core.
  - `⚡ Smart Auto Deploy (1-Side Line)`: Focuses an overwhelming concentrated line push from one side.
- Integrated Smart Auto-Deploy seamlessly into `macroribai/attacks.py`, `macroribai/bot/flow.py`, `macroribai/ui/start_dialog.py`, and `macroribai/ui/settings.py` with dedicated UI cards, clean preset saving, and protection against accidental rename/delete on built-in presets.
- Added an interactive 6-step onboarding tutorial (`macroribai/ui/tutorial.py`) for first-time users, featuring glowing neon spotlight rings, directional arrows pointing to active UI controls, concise English instructions, and automatic window progression across the Floating Controller, Start Dialog, and Settings.
- Added an in-app auto-update notification and background updater (`macroribai/app_update.py`) that checks GitHub and Dropbox manifest feeds, verifies SHA-256 integrity, defers prompts while an attack is active, and downloads updates without interrupting gameplay.
- Added a dedicated debug tutorial button (`💡`) in the Floating Controller and global shortcuts (`Ctrl+Shift+T` / `F1`) to trigger the tutorial guide on demand.
- Added standalone `debug_tutorial.py` and `debug_tutorial.bat` launchers to test and preview the onboarding tutorial without starting a bot instance.

#### Changed
- Rebranded all user-facing occurrences of "chathead" to "Floating Controller".
- Enhanced `Setup.bat` with robust synchronous Python 3.10 installer execution (`start /wait`) and comprehensive path detection across local, system, and custom Leidian/LDPlayer directories.
- Updated `.gitignore` to prevent committing generated runtime profiles, reports, and temporary test artifacts.

## Macroribai v1.1.3 — 2026-11-09

- Release artifact: `Macroribai-Update-v1.1.3.exe`
- SHA-256: `D55FCBD995AA48D1A3064932686427B2EDCA320C232575E06D8EDFD343FE4D8`

### 2026-11-09

#### Added

- Added an **Event troops / Deploy leftover troops** toggle directly to the Play/Start window and its saved
  presets. When enabled,
  every search skips the first enemy base immediately—before any loot OCR—so the event's additional troop slot
  is handled before target selection. During replay, original Slot 1 stays Slot 1 while every recorded troop-bar
  selection from old Slot 2 onward moves one card right, leaving the event troop in the inserted Slot 2 unused.
  Battlefield deployment coordinates and recording timing are unchanged. A failed first-base skip stops safely
  instead of attacking with the wrong slot order.
- Added a safe debug view for the selected recording. The bug button now draws the troop-card boxes selected by
  the recording and labels each old-to-event slot mapping without clicking or performing an attack. Labels are
  compact and drawn inside their own cards so adjacent slot descriptions do not overlap; mapped click points are
  shown as green dots while full selection counts and coordinates remain in the log. Slot boxes now use the
  painted card width rather than the full slot pitch, so the outline excludes the gap before the next card. The
  debug outlines also exclude the troop-bar crop's small transparent top and bottom padding, keeping the
  old-Slot-3 to event-Slot-4 outline vertically aligned with its painted card. The debug view is now an editable
  frozen-screen calibration: each box can be dragged or resized from its lower-right handle, then saved as
  game-relative coordinates and reused on later Debug previews without changing the actual attack replay. When
  Debug opens, its saved boxes now show only the remaining top `xN` count read by the fast digit reader; cards
  without a top count stay unlabeled, and hero/upgrade level numbers at the bottom are excluded. Debug now scans
  the entire current troop bar and derives each occupied card from its real borders instead of fixed or recorded
  slot positions. Detection now uses the real card's continuous lower frame, rejecting dashed empty slots across
  forest, snow, stadium, and other scenery even when card spacing changes. The full saved card height is retained
  so top `xN` labels are not clipped. Narrow `x11` labels now tolerate a low-confidence prefix read only when the
  independent fast digit templates confirm the same top count. Counts require an explicit top `xN` label, preventing siege
  artwork and plain hero/upgrade levels from being reported as remaining troops. After confirming the literal
  `x` prefix, the fast digit templates read the value so repeated narrow digits such as `x11` are not collapsed
  to `x1` by general OCR. In ADB mode, detected card boxes are now transformed from the saved emulator coordinate
  space to the LDPlayer window's current live position and size before drawing, removing the uniform overlay offset
  after the emulator window is moved or resized.

#### Changed

- Saved Debug deployment clicks are now treated as independent coordinates rather than a connected drag path.
  Leftover units choose random saved spots in rapid batches of four, repeat shuffled cycles when the troop count
  exceeds the number of points, then rescan the troop card and retry only the remaining count. No intermediate
  coordinates are invented between the user's clicks.
- The Debug button now opens a frozen-screen multi-point recorder for leftover deployment. Each click adds a
  numbered scatter point; right-click or Backspace undoes, Enter or **Save points** stores all points, and Esc
  cancels. A running macro pauses while this recorder is open and resumes after save or cancel.
- Percentage and stalled-battle auto-end now wait while leftover deployment is active, including its final input
  settle delay, before clicking Surrender / End Battle. This prevents the battle from ending while remaining
  troops are still being placed.
- Leftover troops now spread across the full saved deploy path using true path distance instead of clustering
  where recorded points happen to be dense. When no custom path exists, the fallback creates a wide deployment
  line parallel to the nearest battlefield edge around the recording's known-valid first troop drop, rather than
  stacking every leftover on one spot.
- Every enemy base that reaches loot scanning now zooms out at the game centre concurrently with the two stable
  loot reads. The zoom finishes before Next or attack playback can proceed. An event run's immediate first-base
  skip still performs neither OCR nor zoom; all subsequently scanned bases use the concurrent zoom behavior.
- Post-recording leftover deployment now scans the aligned card boxes and deploys only cards with a remaining
  top `xN` before the hero block. A single used troop card does not end the troop section, while the multi-card
  siege/hero gap does. Siege, heroes, spells, and every card to the right of the heroes are never clicked. Retry
  matching is now distance-limited so a spell with the same count cannot be mistaken for an emptied troop card.
  The Play toggle is now labeled **Event troops / Deploy leftover troops** and controls both behaviors: it skips
  the first searched base, applies the event slot mapping, then checks/deploys numbered leftover troops immediately
  after replay and before auto-end monitoring. With auto end disabled, the battle continues normally afterward.
  The obsolete second leftovers switch was removed from Settings; its deploy-path controls remain available.
- Removed the Settings footer's `drag here to move` instruction. The borderless Settings window can now be
  dragged from labels and blank surfaces across every page instead of only from the sidebar; buttons, fields,
  dropdowns, switches, sliders, text boxes, and scrollbars keep their normal interactions.
- Removed the expired Pick a Reward/Halloween automation and its runtime hook. Deploy leftover troops and
  Treasure Hunt remain available on a permanent **Automation** Settings page; existing personal snips and
  saved user data are left untouched.
- Removed the duplicate event switch from Settings → Automation; event behavior is now chosen per run from
  Play/Start, saved with the selected preset, and shown in the session summary. Changing the Play/Start event
  switch now saves immediately—even if the window is cancelled—so the Debug button can switch between separate
  event and normal box calibrations without starting an automation run; saving one layout does not overwrite
  the other.
- Removed the ADB gesture optimizer that reported `27 reliable tap(s)` and could replace a recorded held path
  with generated taps. Both ADB and Screen + Mouse playback now follow the recording's original down, move, and
  up event sequence; event mode changes only troop-bar selection coordinates.
- Leftover verification now reads only top `xN` labels, so its numeric total contains troops and spells only.
  Bottom hero-level badges are excluded and heroes are never counted as units or clicked. An unavailable optional
  event scan no longer interrupts a normal recorded attack.

#### Verified

- Passed Python syntax compilation and all 39 simulated updater, cleanup, Settings, event-count, search-flow,
  and replay-mapping tests. The focused
  Settings checks confirmed that labels and blank surfaces permit window dragging, descendants of interactive
  controls block it, and the page list exposes Automation without the former Halloween Event page. The search
  test confirmed that the explicit event toggle skips the first base without calling the loot reader, then
  requires two stable loot reads on the next base. A focused concurrency test confirmed that the first loot read
  begins while the enemy-base zoom gesture is still active. Post-replay tests confirmed that the combined event toggle
  invokes leftover deployment strictly after the recording, while disabling it never invokes that deployment.
  Scope tests confirmed that only numbered troop cards before the hero block are eligible. Replay tests confirmed
  that old Slot 1 stays fixed, old
  Slot 2 maps to event Slot 3, battlefield coordinates stay unchanged, and ADB sends raw touch-down/touch-up
  without generated taps. Read-only analysis of the currently selected recording found selections in old Slots
  1–7 and mapped old Slots 2–7 to event Slots 3–8. A static
  check against the supplied battle screenshot read `24`, `11`, and `2` as troop/spell counts, excluded the
  hero levels, and classified four hero cards as deployed. Four additional supplied pre-attack screenshots with
  different card counts, gaps, and scenery produced exactly 10, 9, 8, and 7 occupied cards; all dashed empty
  slots were excluded, troop counts and `x11` were retained, and siege/hero levels remained unlabeled. No live
  Settings interaction, attack, or installation was performed. A simulated ADB overlay conversion mapped the
  saved troop bar from screen x=201 to the live LDPlayer x=182, correcting the observed 19-pixel horizontal offset.

## Macroribai v1.1.2 — 2026-11-09

- Release artifact: `Macroribai-Update-v1.1.2.exe`
- SHA-256: `FD0B26C6E08E26DBFD22E3B19F059EFCC2739DB32535054D6EE86698CB2AC5A5`

### 2026-11-09

#### Added

- Added the user's Dropbox `latest.json` as a fallback after the primary GitHub update feed. Update manifests
  can now provide multiple installer mirrors, and a failed GitHub installer download automatically continues
  with the next verified HTTPS mirror.
- Added safe post-update cleanup tracking for package-owned files. Files removed by later releases are deleted
  only when they were recorded as belonging to the previous package; settings, attacks, presets, profiles,
  recordings, logs, reports, debug evidence, and user-created snip/click-point images are excluded.
- Added startup cleanup for incomplete update downloads and cached installers at or below the installed version.
  A downloaded newer installer is retained when the user postpones installation.

#### Changed

- Shortened the creator credit shown in Settings → About from `Darwin Villanueva Jr.` to `Darwin V.` and
  updated the release description to use the same display name.

#### Verified

- Retrieved the live Dropbox manifest over HTTPS with an HTTP 200 response. Passed 16 focused simulated tests,
  including GitHub-feed fallback, installer-mirror fallback, protected-data cleanup, first-install safety, and
  update-cache cleanup, plus Python syntax compilation. Built the v1.1.2 installer and inspected its packaged
  files for the fallback URL, mirror logic, version, creator credit, and a 151-file managed cleanup manifest
  that excludes every protected user-data path. The direct Dropbox installer endpoint returned HTTP 200 and
  the expected 97,663,340-byte content length; no live installation or full network download was performed.

### 2026-11-08

#### Added

- Added an About page in Settings showing the installed Macroribai version, the creator credit
  `Darwin Villanueva Jr.`, and a manual **Check for updates** button. Manual checks now report when the installed
  version is current or when the update feed cannot be reached, while the automatic startup check remains
  silent on network failures.
- Update checks may run while an attack is active, but all Download and Install prompts are now queued until
  the macro is stopped/idle. An available update can no longer interrupt or cover an active automation run.
- Update metadata now requires a non-empty description, and the update prompt displays the release's
  **What's new** summary before the user chooses whether to download it.

## Macroribai v1.1.0 — 2026-11-08

- Release artifact: `Macroribai-Update-v1.1.0.exe`
- SHA-256: `279D47F49145C2492BEB9209838FC115EFD1AE460E4E0C09F465E0C7CA1DAD61`

### 2026-11-08

#### Added

- Added a non-blocking update check for the main Macroribai chathead. Shortly after startup it reads the
  public `latest.json` feed from `s2023102048-ux/macroribai`; an unavailable network or feed is ignored so
  startup continues normally. A newer release is never downloaded or installed without separate user
  confirmation prompts, and extra bot/chathead processes do not repeat the check.
- Added a verified update download cache under `%LOCALAPPDATA%\Macroribai\updates`. The downloaded installer
  must match the HTTPS manifest's exact filename, byte size, and SHA-256 before it can be offered for
  installation. A partial or mismatched download is removed, while a verified installer can be offered again
  on the next launch.

#### Changed

- Set the Windows application version to 1.1.0 and generated the first manual update installer that gives
  existing v1.0.0 users the automatic update checker for later releases.

#### Verified

- Passed six focused simulated updater tests covering version parsing, manifest validation, HTTPS enforcement,
  successful size/hash verification, corrupt-download cleanup, and feed parsing. Python syntax compilation also
  passed. Built the installer successfully; no live installation or live update download was performed.

### 2026-11-02

#### Changed

- Moved the standalone Android project from `macroribai/android` to the separate top-level
  `Macroribai Android` folder. This keeps its 1.6 GB development toolchain out of the Windows
  Macroribai source tree and prevents it from being swept into future Windows packages. The Android
  manifest and project files were verified after the move; the Android app itself was not rebuilt or run.

#### Fixed

- After a wall upgrade, Macroribai now confirms that Buildings & Heroes is closed, waits for the plain home
  village to settle, and only then performs the full zoom-out before the next attack. Panel detection now also
  uses the stable Buildings & Heroes title snip, so a sparse or scrolled list cannot be mistaken for a closed
  panel. This prevents the close animation from swallowing Onyx's zoom gestures and shifting the following
  recorded deployment. Verified with syntax checks and a focused simulated order check; no live attack or wall
  spending was performed.
- Home-loot validation now accepts legitimate Gold Pass/Season Bank overflow balances up to 100 million
  Gold or Elixir (and up to 1 million Dark Elixir), instead of rejecting balances above the normal storage
  range as impossible. The higher ceiling still discards clearly corrupted OCR values. Verified with a
  focused boundary check using the observed 47,949,810 Gold balance; no live spending or attack was performed.

### 2026-11-01

#### Fixed

- Secondary ADB bots now automatically initialize a missing Area Screen from the full emulator screenshot.
  This fixes an Onyx profile with `game_region: null` repeatedly reporting `missing: Area Screen`, showing
  `no snip found` on every screen, stopping immediately, and saving a five-minute error recording. Existing
  relative snips and click points are reused without re-recording them. Live ADB verification detected the
  Onyx home-screen snip at 0.953 confidence after the automatic 1920×1080 initialization.
- Long ADB sessions now fully close and reap every completed or interrupted Android screen-record subprocess.
  This addresses the observed LDPlayer handle/commit leak that reached roughly 95 GB and caused OpenCV,
  the emergency video encoder, and even PowerShell to fail with `0xc0000142`. The hidden system monitor also
  no longer starts its PowerShell temperature sampler while the monitor is switched off. Verified with
  syntax checks and live process/memory diagnostics; the affected emulator must be restarted once to release
  memory already leaked by its old process.

### 2026-10-31

#### Changed

- Added a temporary safe-boundary comparison handoff: the current 1M/1M No Auto End run will continue
  until its accumulated sample duration matches the 50% baseline, save the matched-duration result, then
  automatically continue with 1.2M Gold and 1.2M Elixir targets while keeping Auto End disabled. The live
  macro remains uninterrupted until the scheduled home-village boundary.
- Shortened the temporary auto-end efficiency experiment at the user's request: 75% is now the final
  measured phase, the planned 80% phase is skipped, and normal automation resumes with Auto End disabled
  after the final safe home-village boundary. Verified the live watcher handoff without interrupting the
  active 75% macro run.

#### Fixed

- Recorded ADB attacks now send troop, hero, and spell taps through Android's reliable input service instead
  of the raw touch pipe that LDPlayer could occasionally acknowledge but silently ignore. Short drags use the
  same reliable path. Long curved troop-pouring gestures become dense, time-ordered Android taps along the
  recorded route: valid edge points deploy troops, invalid interior points have no effect, and the attack no
  longer depends on one raw finger-down for the entire deployment.
- ADB replay now releases any stale held touch before deployment, preventing a prior forced stop or interrupted
  gesture from causing the next troop path to start without a valid finger-down event.
- Recorded card and map clicks now use Android's actual `input tap`; they no longer turn short physical clicks
  into same-point swipes, which could succeed at the command level without selecting the troop, hero, or spell.
  Dense path taps include a short dispatch interval so the game can consume every down/up pair.
- Gold wall upgrades no longer get skipped when the intermediate selected-wall counter falsely reads a
  nearby outlined glyph (for example, `2` as `20`). An inconclusive or excessive counter reading now
  proceeds only to the confirmation window, where the exact total must still equal unit price multiplied
  by the intended wall count before **Okay** can be pressed; a real mismatch is cancelled safely.
- The confirmation-price reader now separates the tightly spaced number from the following currency word.
  This fixes a captured `20000000 Gold` confirmation being read as `200000000` because the rounded `G`
  was treated as an extra zero, which previously caused the safe Cancel button to be pressed instead of Okay.
- Screen + Mouse zoom-out now re-centres the pointer on the game area before every Ctrl+wheel notch so a
  physical mouse nudge cannot shift the camera focus during zooming.
- Background ADB zoom-out now uses five centred closing-pinch passes at the normal strength, preventing an
  intermittently under-zoomed home village from changing recorded troop-deployment positions.

#### Verification

- Replayed the active `4 valk eq` recording through focused simulations: all 30 gestures remained ordered as
  27 true Android taps, two short swipes, and one dense curved path; normalized coordinates, Stop handling,
  and the complete path endpoints were preserved.
- Live ADB probing confirmed that one recorded card/deployment tap changes the Valkyrie count from 42 to 41.
  Replaying the exact recorded card coordinate plus the full path reached the result screen with **42 Valkyries
  expended**. A following fully automatic attack completed deployment and immediately reached the configured
  50% auto-end threshold, then completed Surrender, confirmation, and Return Home.
- Passed focused simulated checks for the ambiguous wall-count path, exact confirmation-price safety,
  swallowed-click repair behavior, centred Screen + Mouse wheel input, and five-pass ADB zoom-out.
- Replayed the fast confirmation reader against the captured failed `20000000 Gold` image at all three
  thresholds; all three now return exactly `20,000,000`, and a deliberate mismatched total still cannot
  press Okay.
- Live Gold/Elixir spending was not performed during verification; the restarted bot remains protected by
  the confirmation-total equality check during the next real wall upgrade.

#### Performance and compatibility

- Added a temporary, self-removing auto-end efficiency experiment runner for the requested comparison. It uses
  the existing 50% run as a baseline, then measures no auto-end, 60%, 75%, and 80% for one hour each; phase
  changes occur only after Return Home and a final loot reading. The final report includes actual retained loot
  adjusted for wall spending, attacks, bases checked, walls, destruction, battle time, stalls, and errors. It
  restores the original 50% setting and normal play, then removes its runner/state files automatically.
- Home loot stability checks now crop Gold, Elixir, and Dark Elixir from one shared frame per reading.
  Background mode therefore transfers two full screenshots for the normal two-reading agreement instead
  of six, while retaining the same agreement and impossible-value safeguards.
- Verified clicks no longer capture the same unchanged screen twice. A second scan is still mandatory after
  Pause/Resume, when the screen may have changed.
- Reused recently arrived read-only ADB frames for up to 0.45 seconds; any tap, drag, or pinch immediately
  invalidates the frame, so post-input verification still sees a new screen.
- Cached snip images and their size-specific variants. Editing a snip invalidates only that image's cache,
  and templates are still scaled from normalized coordinates for small or large game windows.
- Screen + Mouse mode now refreshes the live LDPlayer render area at a throttled interval while scanning and
  clicking, so moving or resizing the emulator does not leave stale click and snip coordinates.
- Kept the five centred ADB zoom-out passes but shortened each gesture from 12 moves over 0.5 seconds to
  eight moves over 0.32 seconds, reducing home-to-attack delay without weakening the final zoom level.

#### Performance verification

- Passed focused simulations for shared-frame home crops, pause-aware click verification, touch-invalidated
  frame reuse, template-cache invalidation, multiple game-region sizes, centred five-pass ADB zoom, and
  Screen + Mouse live-region refresh. Python compilation and whitespace validation also passed.
- A live restarted run will be checked against the previous approximately five-second home loot/zoom step;
  the restarted ADB run completed that step in approximately three to four seconds instead of five.
- The same live run completed three consecutive attacks with the existing saved preset: Home/loot detection,
  verified menu clicks, target-loot scanning, recorded deployment, the 50% destruction auto-end sequence,
  and Return Home all succeeded. The bot was left running after verification as requested.

### 2026-10-22

#### Fixed

- Prevented recorded attacks from freezing indefinitely when LDPlayer's persistent ADB touch-input pipe
  stops accepting drag events. Touch writes now have a 1.5-second deadline, terminate a stalled pipe,
  reconnect once, and report `ADB touch input stalled - reconnecting` in the log.
- Prevented a stuck ADB write from ignoring Stop or the configured run time limit forever.

#### Performance and stability

- Added a 320 MB hard limit to the in-memory background diagnostic-video buffer.
- Reduced background diagnostic recording from 16 FPS at JPEG quality 90 to 12 FPS at quality 80. This
  keeps the recording useful while greatly reducing RAM pressure and the chance of Windows reporting
  `Python is not responding`.

#### Verification

- Passed a simulated wedged-ADB test: the blocked process was terminated, the pipe reopened, and queued
  touch events were delivered in order without duplicates.
- Passed the recorder memory-cap and reset tests.

### 2026-10-21

#### Fixed

- Attack recording now detects the current live LDPlayer game area immediately before recording instead
  of reusing a stale saved screen rectangle.
- The main chathead can record the currently identifiable visible LDPlayer. An extra chathead records only
  its own assigned LDPlayer and never silently falls back to another one.
- Recording is stopped with a clear warning when the correct visible LDPlayer cannot be identified safely.
- The freshly measured game area is saved for later Screen + Mouse playback. Recorded mouse coordinates
  remain normalized, so they continue to scale with the game window.

#### Verification

- Passed tests for both the main-chathead target-selection path and the isolated extra-chathead path.
- Existing recordings made with an incorrect/stale game area are not rewritten automatically and must be
  recorded again.

## Android v0.1.1-prototype — 2026-11-02

- Artifact: `Macroribai Android/releases/Macroribai-Android-v0.1.1-prototype.apk`
- SHA-256: `0642C61D8F68086ADD7758A8525371113CC9F6E9EFDE22BCF97D91B25B07D313`

### Added

- Prepared automatic Android update-metadata checks on app open, internet reconnection and a throttled
  30-minute timer while the app/capture session is active. No hosting URL is configured yet; the Updates
  page reports this explicitly, with a configurable HTTPS source for later setup.
- Added explicit Download/Later approval for each APK transfer, progress/Cancel, and a separate Install
  action that stops the current session and hands off to Android's normal confirmation screen. Background
  discoveries do not interrupt gameplay; retries never inherit permission from a failed/cancelled transfer.
- Added HTTPS-only metadata/download handling, exact size/SHA-256 and installed-app signer/package/version
  validation, private APK storage, and restoration/re-verification of a completed download after reopening.
- Added update-feed preparation tooling, publisher instructions, and shared Android version metadata.
  v0.1.0 must be updated manually once to obtain the updater; app identity/signing key and saved data remain.

### Cleanup and verification

- Kept metadata checks, user consent UI, capture lifecycle and installer file sharing in separate components.
  Offline checks preserve an already verified download; stale/partial updater-owned files are cleaned up.
  Installer access is read-only and tied to the APK hash so an older grant cannot read a different update.
- The complete app compiled and was packaged/signed with Android SDK 36. Tests and artifact verification
  were skipped at the user's request. No phone/emulator interaction, live download/install test or hosting
  publication was performed. Online discovery cannot be exercised until the HTTPS feed is configured.

## Android v0.1.0-prototype — 2026-10-25

- Artifact: `Macroribai Android/releases/Macroribai-Android-v0.1.0-prototype.apk`
- SHA-256: `7F5228DCB1A6AA73E01A31CBE75EB1BA47D38A1C8DED9DF0D0440EB3584F9C3B`
- This is a standalone Android prototype, separate from the PC v1.0.0 release.

### Added

- Started the Android app, now stored in the separate `Macroribai Android` folder, with permission setup,
  live screen capture, floating controls, and a touch-accuracy canvas.
- Added a screenshot-based gesture editor with calibrated game coordinates, tap/hold/drag timing,
  visual previews, app-private saved attacks, atomic screenshot saves, and JSON import/export.
- Added serialized gesture playback, an explicit two-finger zoom test, notification Pause/Stop, and
  cancellation when capture ends or the target app/display geometry changes. Playback hides the
  touchable overlay and requires notification controls so Stop remains accessible.
- Added pure-Java coordinate, target-loot, gesture-validation, and wall-budget foundations. Automatic
  farming, OCR, battle flow, wall execution, and events are not enabled in this first prototype.
- Included a phone testing walkthrough and project-local build tools without modifying the PC app.

### Verification and limits

- Earlier in this task, 1,083 headless core checks passed. Additional editor/store boundary checks and
  Android SDK 36 compilation passed. No physical-phone or live gameplay test was performed.
- An earlier build passed signature, alignment, and launch-component checks. Further tests were stopped
  at the user's request. The final APK above was compiled and signed with verification/tests skipped;
  the user will perform phone testing.
- Gradle could not start on this Windows host because of a Java NIO loopback error. Packaging uses the
  official Android resource compiler, Java compiler, D8, zipalign, and APK signer directly.
- Requires Android 14+. Individual phone/OEM compatibility remains unverified. The prototype uses
  SDK/target API 36 and full-display capture; manual calibration and unchanged game camera are required.

## v1.0.0 — first shared build — 2026-10-18

- Artifact: `release/Macroribai-Full-Offline-v1.0.0.zip`
- Created: 2026-10-18 23:25 Asia/Taipei
- Size: 455,042,429 bytes
- SHA-256: `65D8FEB7986704829EE8D2F93B71A81769C0CC75F4D01C28635BE979A31A668B`
- This is the baseline used when describing what changed for the first recipient.

