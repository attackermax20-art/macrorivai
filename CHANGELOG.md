# Macroribai Change Log

This file records every meaningful change made after the first build shared with another user.
New entries are added under **Unreleased** as soon as the code is changed. When an update installer or
full package is released, those entries are moved under that version and release date.

## Unreleased

### 2026-12-29
- **Update GitHub primary manifest URL to `attackermax20-art/macrorivai` and harden `.gitignore`** (`macroribai/app_update.py`, `.gitignore`):
  - **User-visible result:** Points `PRIMARY_MANIFEST_URL` at `https://raw.githubusercontent.com/attackermax20-art/macrorivai/main/latest.json` while keeping `DROPBOX_MANIFEST_URL` as automatic fallback. Also ignores `.build-stage/`, `Macroribai Android/`, `.env`, `*.pem`, `*.key`, `*.jks`, and `*.keystore` so no signing keys or build artifacts are uploaded. Note: the already-built `Macrorivai-Update-v1.2.26.exe` predates this URL change; rebuild only if you want `v1.2.26` clients to check the new GitHub URL first (otherwise they fall back to Dropbox).
  - **Verification:** Verified `python -m unittest tests.test_app_update` (mocked/headless).

## Macrorivai v1.2.26 — 2026-12-29

- Release artifact: `Macrorivai-Update-v1.2.26.exe` (compiled zip `Macrorivai-v1.2.26.zip`)
- SHA-256: `0A19120E8170277AB8EE16115A05374C7FB259CCAFA8E21799CC64C3F83EBD51`
- Size: `98449420` bytes
- Build verification: Rebuilt via `python tools/build_installer.py --compile` with updated `PRIMARY_MANIFEST_URL` (`attackermax20-art/macrorivai`); `VERSION` and `VERSION_HISTORY` are `1.2.26`; `tests.test_app_update` (`23 tests OK`) and full `unittest discover` (`269 tests OK`, mocked/headless; no live emulator run after build). Updated both `latest.json` and `release/latest.json` to `v1.2.26` (`dl=1` Dropbox link, verified via `app_update.parse_manifest`).

### 2026-12-29
- **Verify Home HUD storage bar fill before treating round thousands (e.g. `3,000,000 / 29,000,000`) as full** (`macroribai/loot.py`, `main.py`, `macroribai/bot/flow.py`, `tests/test_treasure_update.py`):
  - **User-visible result:** Prevents false `"Gold full - auto stop"` / `"Loot is full"` triggers when a storage happens to sit on an exact round thousand (such as `3,000,000` Gold out of `29,000,000` in Report `665ab446`). `read_home_loot_once()` now inspects the left inner tip of the Gold, Elixir, and Dark Elixir storage bars from the same pinned Home screenshot (`loot.storage_bar_left_box()` / `loot.storage_bar_left_filled()`), and `flow._stop_reached()` / `flow._all_storages_full()` reject a `Max` full match whenever that resource's HUD bar left tip is visibly unfilled.
  - **Verification:** Verified on real Home Village report screenshots (`report_03_665ab446` `G 3,000,000` -> `{'gold': False, 'elixir': True, 'dark': True}`; `report_01_35c6f267` `G 8,168,064` -> `{'gold': False, 'elixir': True, 'dark': True}`) and full unit test suite (mocked/headless; no live emulator run).
- **Fix Smart Auto-Deploy missing selected/popped-up Troop & Spell cards (`x23`/`x5` troops, `x11` Earthquake)** (`macroribai/smart_attack.py`, `tests/test_treasure_update.py`):
  - **User-visible result:** Fixed Smart Auto-Deploy reading `0 troop type(s)` at battle start (when Slot 0 is auto-selected and popped upward) or missing remaining Spells right after casting (while the tapped Spell card is still raised): `classify_bar()` increases top padding (`0.25 -> 0.45 * bh`) and fixes the no-snip fallback height (`0.80..0.995 * gh`), `_refine_bar_counts()` scans the raised/selected card band when normal `card_top` returns `None`, and `classify_bar()` preserves counted Slot 1 troops ahead of a 4+ uncounted Siege/Hero block instead of wiping their count into `heroes`.
  - **Verification:** Verified directly against `report_01_75d670cd`, `report_02_ee2b3846`, and `report_04_eeb9b36b` screenshots (normal and simulated `+18px` popped-up cards: `report_01` -> `[(0, 23), (1, 5)]`, `report_02` -> `spells=[(7, 11)]`, `report_04` -> `(0, 0)`) plus full unit test suite (mocked/headless; no live emulator run).
- **Disable finished `"Pick a Reward!"` temporary event** (`macroribai/pick_reward_event.py`, `tests/test_treasure_update.py`):
  - **User-visible result:** Set `pick_reward_event.ENABLED = False` now that the Clash of Clans `"Pick a Reward!"` event has ended, turning all event checks in `flow.py` and `smart_attack.py` into instant no-ops with zero screen grabs or clicks.
  - **Verification:** Ran `python -m unittest discover -s tests -p "test_*.py"` (`269 tests OK`, mocked/headless; no live emulator run).

### 2026-12-25
- **Add Auto Donate `When full` mode (farm until loot is full, then watch Clan Chat & donate)** (`macroribai/config.py`, `macroribai/ui/start_dialog.py`, `macroribai/bot/flow.py`, `tests/test_donate.py`):
  - **User-visible result:** Added a third **Auto Donate** mode (`When full`) in the Play window (`StartDialog`) alongside `After attack` and `Watch only`. When enabled, the bot farms normally until storages are full (either all readable storages end in `000`, or the configured Auto-stop *At my loot* target is reached), then switches into Clan Chat standby (`_watch_clan_chat()`) to donate troops/spells continuously instead of stopping. Also fixed `_watch_clan_chat()` to inspect the `timer_stop` dict (`due.is_set()`) safely so `At timer` works cleanly in both `When full` and `Watch only` modes.
  - **Verification:** Ran `python -m unittest discover -s tests -p "test_*.py"` (`266 tests OK`, mocked/headless; no live emulator run).

### 2026-12-24
- **Fix low-TH `Upgrade More` dead-center snapping and prevent `11 -> 17` OCR misread from tapping `-1` in 2×2 mode** (`macroribai/walls.py`, `tests/test_walls_currency.py`):
  - **User-visible result:** `_locate_count("more")` now prefers the 2×2 tile center (`grid["add1"]`) over the 65px-low `upgrade_wall_count` snip and snaps confident 5-button template matches onto the nearest button tile; `_detect_wall_button_row()` checks full `max(y) - min(y)` spread; and 2×2 mode always starts from `have = 1` and ignores impossible header OCR reads (`actual > available`, such as `11` misread as `17` when only `11` walls exist) so `-1` is never pressed falsely.
  - **Verification:** Verified live across 4 consecutive wall upgrade sessions on `emulator-5554` (`nala`): Session 1 upgraded `19` walls (Gold `190,000`); Session 2 upgraded `25` walls (Gold `250,000`) + `7` walls (Elixir `140,000`); Session 3 upgraded `7` walls (Elixir `140,000`, revealing the `11 -> 17` OCR misread on Gold); Session 4 upgraded `11 + 7 + 2 = 20` walls (Gold `290,000`, rolling from Level 3 to Level 4 walls) + `7` walls (Elixir `140,000`) with zero errors; plus `python -m unittest discover -s tests -p "test_*.py"` (`265 tests OK`).
- **Skip Gold-only walls (`< 20,000`) during Elixir wall upgrades and keep 5-button Gold+Elixir bars separate from 2×2 detector** (`macroribai/walls.py`, `tests/test_walls_currency.py`):
  - **User-visible result:** `cheapest(found, resource="elixir")` now ignores Gold-only Level 1–3 walls (`price < 20,000`, e.g. `Wall x55 10,000`) and selects Elixir-eligible Level 4+ walls (`Wall x44 20,000`) instead; `_detect_2x2_wall_grid()` rejects 3-button top rows (5/6-button Gold+Elixir bars) and `_locate_count("more")` trusts confident template matches (`>= 0.66`) first.
  - **Verification:** Verified live on `emulator-5554` (`nala`, Elixir `150,000` -> skipped `Wall x55 10,000`, selected `Wall x44 20,000`, upgraded `7` walls for `140,000` Elixir with `Confirm price OK (140,000)` and `Confirm resource OK (Elixir)`) and ran `python -m unittest discover -s tests -p "test_*.py"` (`265 tests OK`).
- **Fix connected low-TH wall 2×2 `Upgrade More` detection (`[Info, Select Row / Upgrade More, Gold]`)** (`macroribai/walls.py`, `tests/test_walls_currency.py`):
  - **User-visible result:** Extended `_cream_wall_tiles()` ROI bottom to `0.97` and tile height cap to `0.18 * gh`, and updated `_locate_count("more")` to recognize the 2×2 connected-wall bar (`Upgrade More` at bottom-left) so clicking `Upgrade More` on connected low-TH walls no longer falls back to the 6-button point and clicks nearby traps/buildings.
  - **Verification:** Verified live on `emulator-5554` (`nala`, Gold `300,000` with `wall_min_gold=150,000` -> `keeping 5,000` -> cleanly upgraded `29` Level-3 walls for `290,000` Gold, `Wall x84 -> Wall x55`, `10,000` Gold remaining) and ran `python -m unittest discover -s tests -p "test_*.py"` (`264 tests OK`).
- **Scale wall-upgrade Gold reserve to `wall_min_gold` (5k reserve for low-TH thresholds like 150k)** (`macroribai/walls.py`, `tests/test_walls_currency.py`):
  - **User-visible result:** Added `gold_reserve()` so wall upgrades no longer hold back a fixed 100,000 Gold on low Town Hall accounts: `wall_min_gold <= 250k` keeps `5,000` Gold, `250k–499k` keeps `15,000`, `500k–999k` keeps `50,000`, and `>= 1M` (or unset) keeps `100,000` (Elixir stays `0`).
  - **Verification:** Ran `python -m unittest discover -s tests -p "test_*.py"` (`264 tests OK`, mocked/headless; no live emulator run).
- **Harden low-TH 2×2 wall selection: fresh/crisp grabs, stray-blob tolerance, locked 2×2 coords, `hold=0.05` taps, and `-1` over-selection repair** (`macroribai/walls.py`, `tests/test_walls_currency.py`):
  - **User-visible result:** `_cream_wall_tiles()`, `_tile_has_currency()`, and `_read_2x2_header_count()` now request `fresh=True, crisp=True` frames so stale cached frames right after pressing `Upgrade More` can no longer drop detection back to 6-button click points; `_detect_2x2_wall_grid()` and `_detect_wall_button_row()` tolerate extra bright snow/roof patches; `_read_displayed_wall_count()` never falls through into the 6-button blue-count crop on a 2×2 layout; and `_set_wall_selection_count()` locks onto the detected 2×2 grid using crisp `0.05s` taps (`input touchscreen tap`) with automatic `Remove Wall -1` repair if more than `target` walls are selected.
  - **Verification:** Ran `python -m unittest discover -s tests -p "test_*.py"` (`263 tests OK`, mocked/headless; no live emulator run after this edit).
- **Fix low-TH `Upgrade More` false grass match and 2×2 / 3-button `Upgrade Gold` detection** (`macroribai/walls.py`, `tests/test_walls_currency.py`):
  - **User-visible result:** Added `_detect_wall_button_row()` to locate the 3/4-button wall selection bar (`[Info, Upgrade More, Upgrade Gold(, Elixir)]`) so low-TH stone walls no longer false-match grass below the bar (`y=0.815`) when pressing `Upgrade More`, and fixed `_find_pay_button("gold")` + `_tile_has_currency()` so both single-wall 3-button bars and 2×2 Gold-only grids reliably locate and verify the Gold Upgrade button while keeping Elixir safely rejected.
  - **Verification:** Verified against the user's real `1920x1080` low-TH screenshots (`S2`: `more=(0.366, 0.735)`, `gold=(0.473, 0.736)`, `elixir=None`; `S3`: `add1=(0.312, 0.825)`, `add10=(0.419, 0.653)`, `gold=(0.420, 0.801)`, `elixir=None`) and ran `python -m unittest discover -s tests -p "test_*.py"` (`263 tests OK`, mocked/headless; no live emulator run).
- **Support low-TH 2×2 Gold-only `Upgrade More` wall layout** (`macroribai/walls.py`, `tests/test_walls_currency.py`):
  - **User-visible result:** Low Town Hall levels (before Elixir wall upgrades unlock) show a 4-button 2×2 grid (`-1`, `+10`, `+1`, `Upgrade Gold`) instead of the 6-button Gold+Elixir bar, and display the selected count in the `Wall (Level N)x K` header instead of a blue count button. Added `_detect_2x2_wall_grid()` and header OCR fallback in `_locate_count()`, `_find_pay_button("gold")`, and `_read_displayed_wall_count()`.
  - **Verification:** Ran `python -m unittest discover -s tests -p "test_*.py"` (`263 tests OK`, mocked/headless; no live emulator run).

### 2026-12-22
- **Auto Donate: re-check `Donation Resource` popup between multi-slot clicks and shift col-0 right** (`macroribai/donate.py`):
  - **User-visible result:** Prevents a closing `Donation Resource` popup mid-pass from letting the next slot click land on the Globe (Global Chat) tab (`x ~ 0.422, y ~ 0.675`) behind it. Also verified `is_global_chat_open()` on the live `09:59 AM` screenshot (`orange_tab = (0.5869, 0.4481)`).
  - **Verification:** Verified `donate._find_orange_tab()` / `is_global_chat_open()` on `media_1797904783683_59bbf984.jpg` and ran `python -m unittest discover -s tests -p "test_*.py"` (`262 tests OK`, mocked/headless).
- **Auto Donate: enforce strictly 1 tap per lit card per cycle** (`macroribai/donate.py`):
  - **User-visible result:** Removed the 2x burst on subsequent passes in `_fill_open_donation_popup()` so every cycle taps each lit card once and re-checks before tapping again, preventing stray clicks behind the modal when a request finishes and closes.
  - **Verification:** Ran `python -m unittest discover -s tests -p "test_*.py"` (`262 tests OK`, mocked/headless; no live emulator run).
- **Auto Donate: widen `_ORANGE_TAB_BOX` to `x <= 0.650` for Global/Group Chat** (`macroribai/donate.py`, `tests/test_donate.py`):
  - **User-visible result:** Fixed `open_clan_chat()` missing the orange `<` tab when Global/Group Chat shifts it to `x ~ 0.587`, which previously caused `_OPEN_TAB_POS` to click the left group-chat sidebar instead of switching back to Clan Chat.
  - **Verification:** Ran `python -m unittest discover -s tests -p "test_*.py"` (`262 tests OK`, mocked/headless; no live emulator run).
- **Auto Donate: tap every lit troop/spell slot per pass, then re-check until none remain** (`macroribai/donate.py`, `tests/test_donate.py`):
  - **User-visible result:** `_fill_open_donation_popup()` now taps every colored troop/spell card in each pass before re-checking, so a blocked card (e.g. *Not enough space in Clan Castle*) no longer blocks other lit cards (e.g. Valkyrie) below it, and re-checks stop cleanly once no lit cards remain or blocked cards stop changing.
  - **Verification:** Ran `python -m unittest discover -s tests -p "test_*.py"` (`262 tests OK`, mocked/headless; no live emulator run).

### 2026-12-21
- **Auto Donate: switch from Global/Group Chat to Clan Chat automatically** (`macroribai/donate.py`, `tests/test_donate.py`):
  - **User-visible result:** When the chat drawer is open on Global/Group Chat (where the left group sidebar shifts the orange `<` tab right), `open_clan_chat()` detects the shifted tab (`x >= 0.425`) and clicks the Clan Chat tab above `<` so donations still run cleanly.
  - **Verification:** Ran `python -m unittest discover -s tests -p "test_*.py"` (`261 tests OK`, mocked/headless; no live emulator run).
- **Hide attack/farming-only cards in Play window when `Watch chat only` is active** (`macroribai/ui/start_dialog.py`):
  - **User-visible result:** Selecting `Watch chat only` with Auto Donate enabled in the Start window hides *Target loot*, *Smart Auto Deploy*, *End battle at*, *Upgrade walls*, and *At my loot / When no walls left* so only *Background mode*, *Auto Donate*, and *Auto-stop > At timer / Turn off PC* remain visible. Switching Auto Donate off or back to `After attack` restores all cards.
  - **Verification:** Ran `python -m unittest discover -s tests -p "test_*.py"` (`261 tests OK`, mocked/headless; no live emulator run).
- **Auto Donate: click green `!` jump-to-request arrows, tap green scroll-to-bottom button, and relax modal header threshold** (`macroribai/donate.py`, `tests/test_donate.py`):
  - **User-visible result:** In Clan Chat, Auto Donate now taps the green `!` jump arrow when an unfilled request is scrolled out of view, clicks the green `Donate` button, and in `Watch chat only` mode taps the green scroll-to-bottom button when visible instead of dragging. Also lowered `dark_hdr` threshold (`0.22 -> 0.08`) so `Donation Resource` is reliably detected even with slight window offsets.
  - **Verification:** Verified against all 5 user screenshots (`img1..img3`, `live_waiting_with_!`, `live_justin_popup`) and ran `python -m unittest discover -s tests -p "test_*.py"` (`261 tests OK`, mocked/headless; no live emulator run).
- **Move Auto Donate controls to the Play window (`StartDialog`)** (`macroribai/ui/start_dialog.py`, `macroribai/ui/settings.py`):
  - **User-visible result:** Moved the **Auto Donate** switch and mode selector (`After attack` / `Watch chat only`) from Settings into the Play window (`StartDialog`) so users can toggle donate-only standby or post-attack donating directly before starting (also saved/restored with Play presets).
  - **Verification:** Ran `python -m unittest discover -s tests -p "test_*.py"` (`260 tests OK`, mocked/headless; no live emulator run).
- **Add per-code Usage Details modal with daily counts & exact timestamps in License Admin** (`server/cloudflare-worker/src/index.js`):
  - **User-visible result:** Added a `license_usage_events` table and `GET /api/admin/codes/<code>/usage` endpoint, plus a **Details** button/link on every access code row in the Admin dashboard that opens a modal showing total Used/Played counts, daily breakdown (`Used Xx · Played Yx` per date), and exact activity timestamps (`When`, `Used`/`Played`, device/version/IP).
  - **Verification:** Verified `node --check server/cloudflare-worker/src/index.js` and `wrangler deploy`.
- **Replace ChatHead Search icon with `ADB & Instances` shortcut and add `Open LDPlayer` / `Open LD + Bot` actions** (`main.py`, `macroribai/ui/chathead.py`, `macroribai/ui/settings.py`, `tests/test_autostart_shutdown.py`):
  - **User-visible result:** Replaced the magnifying-glass (`🔍`) button on the floating ChatHead bar with a device (`📱`) **ADB & Instances** button that opens Settings directly to the **ADB** page. Closed LDPlayer instances in **More LDPlayers at the same time** now show **Open LDPlayer** and **Open LD + Bot** (launches the LDPlayer instance, waits for ADB readiness, and starts its isolated bot automatically).
  - **Verification:** Ran `python -m unittest discover -s tests -p "test_*.py"` (`260 tests OK`, mocked/headless; no live emulator run).

### 2026-12-20
- **Add snip-free Clan Chat Auto Donate with `After attack` and `Watch chat only` modes** (`macroribai/donate.py`, `macroribai/config.py`, `macroribai/ui/settings.py`, `macroribai/bot/flow.py`, `tests/test_donate.py`):
  - **User-visible result:** Added **Auto Donate (Clan Chat)** in Settings with an enable toggle and mode selector (`After attack` to fill open requests between raids, or `Watch chat only` to stay on Home Village watching Clan Chat continuously without attacking). Uses Clash of Clans' Elixir / Dark Elixir `Donation Resource` popup (never clicks the gold `1`-Gem Quick Donate button) and keeps tapping remaining colored troop/spell cards to fill requests completely (`60/60`, `4/4`, `2/2`) with zero manual snips.
  - **Verification:** Verified `donate.py` detection on the 3 user screenshots (`media_1797777949600_98a01eb9.jpg`, `media_1797777967918_258b2bd7.jpg`, `media_1797777982563_50c55d94.jpg`) and ran `python -m unittest discover -s tests -p "test_*.py"` (`260 tests OK`, mocked/headless; no live emulator run).
- **Fix SystemMonitor `NameError: work`, post-reward `final recovery` / pre-end spell-troop recovery, and `Ice Golem x2 -> 21` border artifact** (`macroribai/ui/monitor.py`, `macroribai/smart_attack.py`, `macroribai/bot/flow.py`, `tests/test_treasure_update.py`):
  - **User-visible result:** (1) `SystemMonitor._place()` now queries `SystemParametersInfoW` for `work`, eliminating the recurring `Monitor error: NameError("name 'work' is not defined")` log spam. (2) When `Pick a Reward!` interrupts `Smart Auto-Deploy final recovery`, `smart_attack.run()` runs one more post-reward recovery sweep; and before `run_battle()` surrenders (`_check_remaining_before_end()`), `smart_attack.recover_remaining_units()` deploys/casts any remaining troops or spells in the bar first. (3) `_scan_card_x_count()` strips thin `<=4px` right-border white slivers so `x2` Ice Golem reads `2` instead of `21`.
  - **Verification:** Verified on `report_01_99ce8739/image_1.jpg` (`troops=[(0, 2), (1, 7)]` across `0.78..0.81`) and `python -m unittest discover -s tests -p "test_*.py"` (`256 tests OK`, mocked/headless; no live emulator run).

### 2026-12-17
- **Prevent LDPlayer promo pop-up watcher from closing the "Do you want to exit LDPlayer?" Prompt** (`macroribai/os_popups.py`, `tests/test_treasure_update.py`):
  - **User-visible result:** Clicking `X` to close LDPlayer no longer gets cancelled by Macrorivai's pop-up watcher (`Closed 1 LDPlayer promo pop-up(s)`): `closemessageboxpromo` was moved to `_LDPLAYER_SAFE_CLASSES` (so Qt exit prompts with blank Win32 title/children are never closed) and `_is_ldplayer_popup()` also excludes safe titles (`Prompt`, `Exit`, `Quit`, `Confirm`) or exit-prompt control text unless a promo title is present, while continuing to close actual Top-Up/promo overlays.
  - **Verification:** `python -m unittest tests.test_treasure_update` (`41 tests OK`); full `unittest discover` ran `255` tests (`254` passed prior to moving `closemessageboxpromo`; `test_select_open_device_follows_open_ldplayer_and_foreground_when_saved_closed` failed only due to a live foreground LDPlayer window on the desktop).

### 2026-12-12
- **Admin Dashboard: exact "Last online" timestamp, separate Archive tab, and Bug Report pop-up modal** (`server/cloudflare-worker/src/index.js`, `server/cloudflare-worker/test/bug-reports.test.mjs`):
  - **User-visible result:** (1) Access Codes now shows `Last online: <Full Date & Time> (<ago>)` directly under `Status & Activity` so you can see the exact clock time a PC was last online. (2) Bug Reports splits `Open (N)` and `Archive (M)` (Resolved, grouped by category) into separate sub-tabs instead of one long stacked table. (3) Clicking `View` opens the full Bug Report text, screenshots, `Copy Report`, `Resolved`/`Unresolve`, and `Delete Report` in a centered pop-up modal overlay (close via `Close`, clicking outside, or `Esc`) instead of scrolling to the bottom of the page.
  - **Verification:** `node --test server\cloudflare-worker\test\*.test.mjs` (`10/10 OK`) and deployed to `https://macroribai-license.attackermax23.workers.dev` (`Version ID: 89a9977b-51ac-4ba3-bd64-c3f93d4f5f9a`).

## Macrorivai v1.2.25 — 2026-12-16

- Detects the **Connection lost** dialog from Report 04, clicks **Try Again**, and resumes scanning when the dialog clears. The existing **Reload Game** dialog remains supported.
- Verified the reported screenshot at 960×540, 1280×720, and 1920×1080, with seven unrelated screenshots as negative checks. A simulated run tapped **Try Again** and resumed scanning. The Python suite passed all 254 tests.
- Release artifact `Macrorivai-Update-v1.2.25.exe` (98,393,894 bytes), with compiled package `Macrorivai-v1.2.25.zip`.
- Installer SHA-256 `77990AD842E0489A03B10109BA44971691A97BADEBC7A6ECCEC03FA1C0171B36`.
- On 2026-12-17, updated both local updater manifests to point to the v1.2.25 Dropbox installer. Verified the direct download matched the local installer byte count and SHA-256, and both manifests passed the updater's parser.

## Macrorivai v1.2.24 — 2026-12-14

- **Fix tall-crop `x1` / `x8` detection, cap Hero block at 4 Heroes (stops Spells from dropping at map edge), and add Destruction OCR spike guard** (`macroribai/smart_attack.py`, `macroribai/bot/flow.py`, `tests/test_treasure_update.py`):
  - **User-visible result:** (1) `_refine_bar_counts()` now anchors `card_top` to `est_card_top` on tall `0.725..0.78` bar crops (fixing missed `x1` Ice Wizard) and avoids false `val * 10 + 1` promotion (e.g. `8 -> 81`). (2) `classify_bar()` caps the Hero block at 4 Heroes (5 uncounted slots including Siege) and prevents empty grass slots on the far right from pulling Spells into `heroes` (fixing `"Deploying 6 Hero(es)... dropping EQ at edge"`). (3) `flow.run_battle()` re-checks `Pick a Reward!` pending bonus troops right before `target_pct` `check_remaining()`, and re-verifies any sudden `>= 45%` single-tick Destruction OCR spike (`6% -> 93%` when real damage was `13%`) before ending the battle early.
  - **Verification:** Verified on `report_01_0edfa7fe/image_1.jpg` (`r01_IceWiz_x1` -> `troops=[(0, 1)]` across all 5 bar heights `0.725..0.82`), `report_03_076ea46a/image_1.jpg` (`troops=[(0, 16)]`, `heroes=[2, 3, 4]`, `spells=[(5, 8)]`), and `python -m unittest discover -s tests -p "test_*.py"` (`254 tests OK`, mocked/headless; no live emulator run).
- Release artifact: `Macrorivai-Update-v1.2.24.exe` (compiled zip `Macrorivai-v1.2.24.zip`)
- SHA-256: `A023C5AE0B506C0CBA22ED88E1B321BB350238BBCC494335C6775203DFA65FCD`
- Size: `98354460` bytes
- Build verification: `python tools/build_installer.py --compile`; `VERSION` and `VERSION_HISTORY` bumped to `1.2.24`; `unittest discover` 254 tests OK (mocked/headless; no live emulator run). `latest.json` / `release/latest.json` remain on `v1.2.23` until `Macrorivai-Update-v1.2.24.exe` is uploaded to Dropbox.

## Macrorivai v1.2.23 — 2026-12-12

- **Fix Screen + Mouse ADB-fallback failing to recognize Home Village and stopping with `Screen unknown`** (`macroribai/device.py`, `macroribai/launcher.py`, `macroribai/bot/flow.py`, `tests/test_treasure_update.py`):
  - **User-visible result:** When Background mode (ADB) is unavailable and falls back to `Screen + Mouse`, `device.begin()` now calls `_enter_screen_mode()` to bind the active LDPlayer window, update desktop `game_region`, and bring LDPlayer to the front instead of scanning an unfocused or stale `[0, 0, 1280, 720]` desktop area for 30s and stopping (`unknown_screen` / `macro_stopped`); `launcher.focus_instance()` also preserves maximized windows, and `_unknown_screen()` refocuses LDPlayer + refreshes `game_region` to retry once in `Screen + Mouse` mode before stopping.
  - **Verification:** Confirmed `Home_screen` matches `report_01_35c6f267/image_1.jpg` at `0.940` once region/focus are bound, plus `python -m unittest discover -s tests -p "test_*.py"` (`253 tests OK`, mocked/headless; no live emulator run).
- **Barbarian King 3-charge Legendary Equipment ability support (10s cooldown rechecks)** (`macroribai/smart_attack.py`, `macroribai/bot/flow.py`, `macroribai/pick_reward_event.py`, `tests/test_treasure_update.py`):
  - **User-visible result:** After activating Barbarian King's 1st ability in Smart Auto-Deploy Phase 4, `run_battle()` waits 10s (excluding pause duration) and checks the live BK card for an active purple-glowing charge (`has_health_bar`, `is_colored`, `_border_purple_glow >= 0.08`): if inactive (not equipped or defeated), checking stops immediately for the rest of the battle; if active, it taps charge `2/3`, waits another 10s, and taps the final charge `3/3` before stopping.
  - **Verification:** Signal verified on `media_1796983714021_5ee153a7.jpg` (`BK` slot 2 -> `colored=True, hp=True, glow=0.159` vs spent Heroes `glow=0.0`) and `python -m unittest discover -s tests -p "test_*.py"` (`253 tests OK`, mocked/headless; no live emulator run).
- Release artifact: `Macrorivai-Update-v1.2.23.exe` (compiled zip `Macrorivai-v1.2.23.zip`)
- SHA-256: `6406810AD71FD3E9D0E182D694B6D6ACF93AA1C01BEB13F0D6E95DC76575192A`
- Size: `98352458` bytes
- Build verification: `python tools/build_installer.py --compile`; `VERSION` and `VERSION_HISTORY` bumped to `1.2.23`; `unittest discover` 253 tests OK (mocked/headless; no live emulator run). `latest.json` / `release/latest.json` now point at `v1.2.23` (live Dropbox `dl=1` link, SHA-256 and size above; manifests parse via `app_update.parse_manifest`).

## Macrorivai v1.2.22 — 2026-12-11

- **Reward-aware Troop/Spell fallback and Ice Minion (`x17`/`x18`) + tall-crop Valkyrie (`x40`) detection** (`macroribai/smart_attack.py`, `macroribai/pick_reward_event.py`, `tests/test_treasure_update.py`):
  - **User-visible result:** (1) `_card_visual_state()` now treats bright pale/icy Event Troop cards (`inner_s >= 28.0 and inner_v >= 115.0`, such as `Ice Minion`) as active instead of depleted, `_scan_white_banner_x_count()` accepts rounded digits up to `1.15 * h` (fixing `x18` being cut down to `1`), and `_refine_bar_counts()`/`classify_bar()` normalize `est_card_top` on tall `0.725*gh` crops so snow/grass above the bar doesn't drop `x40` Valkyrie on first check. (2) `Pick a Reward!` now remembers whether it picked **`Troops`** (`reward_kind="troop"`) or **`Spell`** (`reward_kind="spell"`, logged as `selected Spell`): if `xN` OCR still returns `None`, `_deploy_bonus_units_after_pick()` deploys uncounted Slot 0 onto the perimeter for Troops or casts uncounted post-Hero cards into the core for Spells, and extends `recheck_pending_bonus_units()` polling to 5 battle ticks.
  - **Verification:** Verified on `media_1796951908336_012086a3.jpg` (`Joker_Valk_x40` across 5/5 bar heights `0.725..0.82` -> `[(0, 40)]`), `media_1796952463366_314bb5b3.jpg` (`Ashy_x18` `0.81` -> `[(0, 18, True)]`), and `python -m unittest discover -s tests -p "test_*.py"` (`250 tests OK`, mocked/headless; no live emulator run).

- **Fix 1280×720 Spell/Troop `xN` labels (such as `x2` Spells) being missed in taller `troop_bar` crops** (`macroribai/smart_attack.py`, `macroribai/pick_reward_event.py`, `tests/test_treasure_update.py`):
  - **User-visible result:** Spells like `x2` Rage/Heal/Santa's Surprise on `1280×720` ADB screens are no longer skipped when the saved `troop_bar` snip or `0.725*gh` fallback includes extra grass above the cards: `_scan_card_x_count()` now uses an adaptive digit-height floor (`min_h = max(0.10, min(0.25, 9.0 / ch))`), isolates the right 64% of textured cards so left-side artwork cannot shift `loot._digit_mask()`'s median baseline, expands `_refine_bar_counts()`'s `card_top` window (`0.44 * cbh` / estimated card top), and keeps post-Hero spells in `spell_cards` during `Pick a Reward!` bonus sweeps.
  - **Verification:** Verified on `media_1796951721881_e8454559.jpg` (`Ashy` `x2` spell detected across all 5 `1280×720` bar heights `0.725..0.82`) while `Dragon Duke` stays `count=None, spells=[]` across all 5 heights, plus `python -m unittest discover -s tests -p "test_*.py"` (`248 tests OK`).

- **Prevent spell taps from accidentally clicking the middle "Pick a Reward!" card as it pops up** (`macroribai/pick_reward_event.py`, `macroribai/smart_attack.py`, `tests/test_treasure_update.py`):
  - **User-visible result:** `_cast_spells()` and Phase 4 spell checks now call `pick_reward_if_visible(..., fresh=True)` (every 2 batches) so they never rely on a stale cached screenshot before tapping the center of the screen, and `_detect_in_battle_ribbon()` catches the red `"Pick a Reward!"` title ribbon while the 3 cards are still animating in—pausing up to ~0.75s for the cards to settle and picking the right reward instead of tapping the middle card.
  - **Verification:** `python -m unittest discover -s tests -p "test_*.py"` (`247 tests OK`, mocked/headless; no live emulator run).

- **Speed up Siege, Hero, and Spell deployment while keeping Phase 3b/4 accuracy verification** (`macroribai/smart_attack.py`):
  - **User-visible result:** Hero, Siege, and Spell deployment runs faster without sacrificing accuracy: Hero taps trimmed from 5 to 3 safe spots with tighter select/settle delays (`0.10s`/`0.05s`) and popup checks every 2nd hero; Siege uses `0.10s` select wait and 2 safe spots; `_cast_spells()` uses faster select/inter-batch waits (`0.08s–0.11s`, `0.012s–0.014s`) and checks for `Pick a Reward!` every 3rd batch while preserving 2-finger `multi_tap` bursts and Phase 3b/4 retry verification.
  - **Verification:** `python -m unittest discover -s tests -p "test_*.py"` (`246 tests OK`, mocked/headless; no live emulator run).

- **Deploy "Pick a Reward!" bonus troops immediately instead of waiting until battle end** (`macroribai/pick_reward_event.py`, `macroribai/bot/flow.py`, `tests/test_treasure_update.py`):
  - **User-visible result:** When elements are `Full!` and `Pick a Reward!` selects `Troops`, `_deploy_bonus_units_after_pick()` now polls up to ~2.8s (checking both counted cards and uncounted Slot 0 cards) so slow fly-in animations are caught right away, and `flow.run_battle()` re-checks on the next tick via `recheck_pending_bonus_units()` if the card was still animating in, instead of leaving it undeployed until `target_pct`.
  - **Verification:** `python -m unittest discover -s tests -p "test_*.py"` (`246 tests OK`, mocked/headless; no live emulator run).

- **Prevent Hero Pet/Equipment square icons and artwork from creating false `xN` counts (Dragon Duke)** (`macroribai/smart_attack.py`, `tests/test_treasure_update.py`):
  - **User-visible result:** Undeployed Heroes with bright top-left Pet/Equipment square icons or artwork (such as `Dragon Duke`, whose top-left Phoenix icon at `gx1/cw = 0.43` previously matched `_scan_card_x_count() == 1` and caused him to be cast into the red core as a spell) no longer get false `x1`/`x7` counts; `_has_x_prefix()` and `_scan_white_banner_x_count()` now require real right-aligned `xN` labels (`gx1 >= 0.55 * cw`) and `_refine_bar_counts()` drops unverified fallbacks on textured live cards.
  - **Verification:** Verified on `media_1796951643667_12ef04ce.jpg` and `media_1796949462580_a2ac7848.jpg` across `1280×720` bar crops (`0.78..0.82`: `Dragon Duke` -> `count=None, undeployed=True`, placed in `heroes`, `spells=[]`), `C.O.O.K.I.E x27` -> `27`, `x1` troop -> `1`, and `python -m unittest discover -s tests -p "test_*.py"` (`247 tests OK`).
- Release artifact: `Macrorivai-Update-v1.2.22.exe` (compiled zip `Macrorivai-v1.2.22.zip`)
- SHA-256: `D372277880ADA110AC6E1572DC9C591B7B1BE5503B40B6EF9BEA6C7396E0ACB5`
- Size: `98336880` bytes
- Build verification: `python tools/build_installer.py --compile`; `VERSION` and `VERSION_HISTORY` bumped to `1.2.22`; `unittest discover` 250 tests OK (mocked/headless; no live emulator run). `latest.json` / `release/latest.json` now point at `v1.2.22` (live Dropbox `dl=1` link, SHA-256 and size above; manifests parse via `app_update.parse_manifest`).

## Macrorivai v1.2.21 — 2026-12-11

- **Fix Grand Warden Land/Air toggle being mistaken for Siege Machine release arrow (`undeployed=False`)** (`macroribai/smart_attack.py`, `tests/test_treasure_update.py`):
  - **User-visible result:** Undeployed Grand Warden is no longer skipped by Phase 3b retries or `_hero_pass()` when its green Land/Air toggle arrow appears in the bottom-right corner of the card; `_card_visual_state()` excludes purple Warden portrait cards from `has_siege_arrow` so `undeployed` stays `True`.
  - **Verification:** Verified on `media_1796948562146_7378b38a.jpg` (`1280×720` and `1920×1080`: `undeployed=True, siege_release=False`), `py_compile`, and `python -m unittest discover -s tests -p "test_*.py"`.
- Release artifact: `Macrorivai-Update-v1.2.21.exe` (compiled zip `Macrorivai-v1.2.21.zip`)
- SHA-256: `EECD482150D3129D99DA889C8BDD2155DBAC8CBDDDC226C6C0BF4689B4F54F78`
- Size: `98332122` bytes
- Build verification: `python tools/build_installer.py --compile`; zip contains `VERSION` 1.2.21, 8 `.pyd` modules and `pick_reward_event.py`; `VERSION` and `VERSION_HISTORY` bumped; `unittest discover` 244 tests OK (mocked/headless; no live emulator run). `latest.json` / `release/latest.json` point at v1.2.21 (live Dropbox `dl=1` link, SHA-256 and size above; manifests parse via `app_update.parse_manifest`).

### 2026-12-10
- **Dismiss Home-village NPC tutorial speech bubbles and check for "Pick a Reward!" mid-spell-cast** (`macroribai/bot/flow.py`, `macroribai/smart_attack.py`, `tests/test_treasure_update.py`):
  - **User-visible result:** (1) `dismiss_popups()` now detects and taps Clash of Clans NPC dialogue speech bubbles (e.g. `"Greetings Chief! ..."` covering the lower-left `Attack` button) before clicking Attack or triggering `Screen unknown` recovery. (2) `_cast_spells()` checks `pick_reward_if_visible(..., deploy_bonus=False)` every two batches during multi-cast spell drops so a 30%/70% `"Pick a Reward!"` modal appearing mid-cast picks the right card instead of having the next core tap hit the center card.
  - **Verification:** Verified `_find_npc_dialogue_button` on `report_05_37993ffa/image_1.jpg` (`(355, 302)` with `0` false positives across all uploaded images), `py_compile`, and `python -m unittest discover -s tests -p "test_*.py"` (mocked/headless unit suite; no live emulator run was executed).
- **Add "Download All (.zip)" button to `/admin` Bug Reports including screenshots and the 1-by-1 prompt** (`server/cloudflare-worker/src/index.js`):
  - **User-visible result:** Added a `Download All (.zip)` button in the Bug Reports panel that bundles `00_PROMPT_1_BY_1.txt` (the 1-by-1 fix prompt + all Open reports with image paths) and each report's `report.txt` + attached JPEG screenshots (`image_1.jpg`, …) into a single `.zip` download.
  - **Verification:** `node --test test/bug-reports.test.mjs` (`9/9` passed, including embedded JS syntax check) and deployed to Cloudflare Worker (`macroribai-license.attackermax23.workers.dev`).
- **Add "Mark All Resolved" button to `/admin` Bug Reports** (`server/cloudflare-worker/src/index.js`):
  - **User-visible result:** Added a `Mark All Resolved` button next to `Copy All Open Reports` that marks every Open report as resolved in one click (with confirmation) and moves them into the categorized `Resolved` section.
  - **Verification:** `node --test test/bug-reports.test.mjs` (`9/9` passed) and deployed to Cloudflare Worker (`macroribai-license.attackermax23.workers.dev`).
- **Add "Copy All Open Reports" button with 1-by-1 fix prompt to `/admin` Bug Reports** (`server/cloudflare-worker/src/index.js`):
  - **User-visible result:** Added a `Copy All Open Reports` button above the Bug Reports table that fetches all Open reports and copies them to the clipboard prefixed with a structured prompt instructing the AI to fix each report 1 by 1, report what happened after each one, and give a final summary at the end.
  - **Verification:** `node --test test/bug-reports.test.mjs` (`9/9` passed, including embedded dashboard JS syntax check) and deployed to Cloudflare Worker (`macroribai-license.attackermax23.workers.dev`).
- **Remove the 8-report-per-day limit on bug report submissions** (`server/cloudflare-worker/src/bug-reports.js`, `server/cloudflare-worker/test/bug-reports.test.mjs`):
  - **User-visible result:** Users with an active license can now submit bug reports without hitting a daily `429 rate_limited` cap.
  - **Verification:** `node --test test/bug-reports.test.mjs` (`9/9` passed) and deployed to Cloudflare Worker (`macroribai-license.attackermax23.workers.dev`).
- **Fix white/silver-banner Event Troop (`C.O.O.K.I.E x27`) count reading and popup-interrupted spell/troop deployment (`EQ x6`)** (`macroribai/smart_attack.py`, `macroribai/pick_reward_event.py`, `tests/test_treasure_update.py`):
  - **User-visible result:** (1) Bonus/Event troops with bright white/silver card headers (such as `C.O.O.K.I.E x27`) are now recognized with their exact `xN` count and fully deployed across all 4 outer sides instead of being mistaken for a 5-tap uncounted Hero card or misclassified as `Rune` when purple. (2) Spells or troops interrupted mid-cast when a `"Pick a Reward!"` modal pops up (such as `Earthquake x6` left selected in the bar) now wait for the dark modal veil to finish fading out before re-scanning, exclude spell slots from `_hero_pass()`, and execute an automatic Phase 6 final recovery sweep before battle monitoring begins.
  - **Root cause:** Live battle logs (`23:01:36` `farshad` and `23:07:12` `KING`) showed that (a) `loot._digit_mask` merged white `x27` glyphs into `C.O.O.K.I.E`'s bright silver card frame (`0` mask pixels), while `C.O.O.K.I.E`'s purple portrait + lower text triggered `kind = "rune"` in color fallback, and (b) `classify_bar()` ran immediately after `"Pick a Reward!"` closed while the dark fade-out veil still dimmed `EQ x6`, causing Phase 5 retries to exit early, `_hero_pass()` to tap the EQ card, and Phase 6 to log `6 spell(s) remaining` without casting them.
  - **Verification:** Verified with `py_compile`, offline multi-resolution (`946×532`, `1280×720`, `1920×1080`) validation on both reported live screenshots (`media_1796914947175_65a6531e.jpg` -> `C.O.O.K.I.E x27` and `media_1796915260851_27262210.jpg` -> `EQ x6`) plus all 10 `"Pick a Reward!"` screenshots (`10/10`), and `python -m unittest discover -s tests -p "test_*.py"` (mocked/headless unit suite; no new live emulator attack was executed after these edits).

## Macrorivai v1.2.20 — 2026-12-10

- Release artifact: `Macrorivai-Update-v1.2.20.exe` (compiled zip `Macrorivai-v1.2.20.zip`)
- SHA-256: `D8867AED716116F26BB10F632EF8BE75D89D35EAFA2064E7A1392ABB5F499F47`
- Size: `98313346` bytes
- Build verification: `python tools/build_installer.py --compile`; zip contains `VERSION` 1.2.20, 8 `.pyd` modules and `pick_reward_event.py`; `VERSION` and `VERSION_HISTORY` bumped; `unittest discover` 241 tests OK (mocked/headless; no live emulator run). `latest.json` / `release/latest.json` now point at v1.2.20 (live Dropbox `dl=1` link, SHA-256 and size above; manifests parse via `app_update.parse_manifest`). The manifest still has to be published to the GitHub `main` branch (or the Dropbox `latest.json`) for clients to see the update.

### 2026-12-10
- **Dismiss Home-village NPC tutorial speech bubbles and check for "Pick a Reward!" mid-spell-cast** (`macroribai/bot/flow.py`, `macroribai/smart_attack.py`, `tests/test_treasure_update.py`):
  - **User-visible result:** (1) `dismiss_popups()` now detects and taps Clash of Clans NPC dialogue speech bubbles (e.g. `"Greetings Chief! ..."` covering the lower-left `Attack` button) before clicking Attack or triggering `Screen unknown` recovery. (2) `_cast_spells()` checks `pick_reward_if_visible(..., deploy_bonus=False)` every two batches during multi-cast spell drops so a 30%/70% `"Pick a Reward!"` modal appearing mid-cast picks the right card instead of having the next core tap hit the center card.
  - **Verification:** Verified `_find_npc_dialogue_button` on `report_05_37993ffa/image_1.jpg` (`(355, 302)` with `0` false positives across all uploaded images), `py_compile`, and `python -m unittest discover -s tests -p "test_*.py"` (mocked/headless unit suite; no live emulator run was executed).
- **Add "Download All (.zip)" button to `/admin` Bug Reports including screenshots and the 1-by-1 prompt** (`server/cloudflare-worker/src/index.js`):
  - **User-visible result:** Added a `Download All (.zip)` button in the Bug Reports panel that bundles `00_PROMPT_1_BY_1.txt` (the 1-by-1 fix prompt + all Open reports with image paths) and each report's `report.txt` + attached JPEG screenshots (`image_1.jpg`, …) into a single `.zip` download.
  - **Verification:** `node --test test/bug-reports.test.mjs` (`9/9` passed, including embedded JS syntax check) and deployed to Cloudflare Worker (`macroribai-license.attackermax23.workers.dev`).
- **Add "Mark All Resolved" button to `/admin` Bug Reports** (`server/cloudflare-worker/src/index.js`):
  - **User-visible result:** Added a `Mark All Resolved` button next to `Copy All Open Reports` that marks every Open report as resolved in one click (with confirmation) and moves them into the categorized `Resolved` section.
  - **Verification:** `node --test test/bug-reports.test.mjs` (`9/9` passed) and deployed to Cloudflare Worker (`macroribai-license.attackermax23.workers.dev`).
- **Add "Copy All Open Reports" button with 1-by-1 fix prompt to `/admin` Bug Reports** (`server/cloudflare-worker/src/index.js`):
  - **User-visible result:** Added a `Copy All Open Reports` button above the Bug Reports table that fetches all Open reports and copies them to the clipboard prefixed with a structured prompt instructing the AI to fix each report 1 by 1, report what happened after each one, and give a final summary at the end.
  - **Verification:** `node --test test/bug-reports.test.mjs` (`9/9` passed, including embedded dashboard JS syntax check) and deployed to Cloudflare Worker (`macroribai-license.attackermax23.workers.dev`).
- **Remove the 8-report-per-day limit on bug report submissions** (`server/cloudflare-worker/src/bug-reports.js`, `server/cloudflare-worker/test/bug-reports.test.mjs`):
  - **User-visible result:** Users with an active license can now submit bug reports without hitting a daily `429 rate_limited` cap.
  - **Verification:** `node --test test/bug-reports.test.mjs` (`9/9` passed) and deployed to Cloudflare Worker (`macroribai-license.attackermax23.workers.dev`).
- **Group Bug Reports into Open and Resolved sections, with Resolved sorted by category** (`server/cloudflare-worker/src/index.js`):
  - **User-visible result:** The `/admin` Bug Reports tab now lists `Open (n)` reports first, then a `Resolved (n)` section with sub-headings per category (e.g. `Smart Deploy (2)`); `Other · …` labels group under `Other`.
  - **Verification:** `node --test test/bug-reports.test.mjs` (9/9, includes the embedded dashboard script syntax check). Not clicked through in a browser.
- **Add a "Resolved" button to `/admin` Bug Reports so reports are kept past the 30-day cleanup** (`server/cloudflare-worker/src/bug-reports.js`, `server/cloudflare-worker/src/index.js`, `server/cloudflare-worker/schema.sql`, `server/cloudflare-worker/test/bug-reports.test.mjs`):
  - **User-visible result:** Each report row has a `Resolved` button (becomes `Unresolve`). Resolved reports show a `✓ Resolved` tag, are dimmed, and are skipped by the scheduled 30-day delete; unresolved reports still expire after 30 days. Existing databases get the new `resolved` column automatically on first use.
  - **Verification:** `node --test test/bug-reports.test.mjs` (9/9, including a new test for resolve/unresolve and cleanup). The Worker is not deployed yet; run `deploy.ps1` (or `wrangler deploy`) to publish.
- **After every in-battle "Pick a Reward!" pick, also deploy undeployed Heroes and tap unused Hero abilities** (`macroribai/pick_reward_event.py`, `tests/test_treasure_update.py`):
  - **User-visible result:** Besides leftover troops/spells, the post-pick troop-bar check now deploys any Hero/Siege card still undeployed and taps the ability of deployed Heroes whose violet ability-ready aura is still showing (center tap, away from the Grand Warden Land/Air toggle). Not run on the 100% Victory screen.
  - **Verification:** Verified with `py_compile` and `python -m unittest discover -s tests -p "test_*.py"` (mocked/headless; no live emulator run). The aura threshold (0.10) is untested against live screens.
- **Prefer Troops then Loot when Event Currency is "Full!" and check/deploy remaining or added troops after every battle pick** (`macroribai/pick_reward_event.py`, `macroribai/smart_attack.py`, `macroribai/bot/flow.py`, `macroribai/ui/chathead.py`, `tests/test_treasure_update.py`, `tests/test_flow_event.py`):
  - **User-visible result:** When an Event Currency reward card is `Full!` (capped at max capacity) during battle, `"Pick a Reward!"` never picks the capped card when Troops or Loot are available—prioritizing **Troops** (or event **Spell**) first and **Loot** (`Gold` / `Elixir`) second. After **every** mid-battle `"Pick a Reward!"` selection (including Currency, Loot, or Troop/Spell rewards), the bot scans the troop bar and immediately deploys any remaining or newly added troops to the perimeter and spells to the core with retry verification (or defers cleanly until after Phase 5 if the modal popped mid-deployment), while leaving `100%` Victory screens untouched.
  - **Verification:** Verified with `py_compile`, offline validation across all 10 user-uploaded `"Pick a Reward!"` screenshots (`10/10`, including `media_1796909729082_530f592c.jpg` where `Full!` Rock + Elixir + `C.O.O.K.I.E (x6)` picks `C.O.O.K.I.E`), and `python -m unittest discover -s tests -p "test_*.py"` (mocked/headless unit suite; no live emulator run was executed).
- **Isolate temporary "Pick a Reward!" event code into a dedicated single-toggle module** (`macroribai/pick_reward_event.py`, `macroribai/treasure.py`, `macroribai/smart_attack.py`, `macroribai/bot/flow.py`, `tests/test_treasure_update.py`, `tests/test_flow_event.py`):
  - **User-visible result:** All temporary `"Pick a Reward!"` event logic (layout detection, card classification, rarity ranking, and dismissal) now lives in `macroribai/pick_reward_event.py` instead of `macroribai/treasure.py`, controlled by a single top-of-file `ENABLED = True` line. When the Clash of Clans event ends, commenting out `# ENABLED = True` (or setting `ENABLED = False`) disables every event check across `flow.py` and `smart_attack.py` as an instant no-op without errors or overhead.
  - **Verification:** Verified with `py_compile`, offline 9-screenshot validation against `macroribai.pick_reward_event` (`9/9`), and `python -m unittest discover -s tests -p "test_*.py"` including a regression test covering both `ENABLED = False` and commented-out `ENABLED` (mocked/headless unit suite; no live emulator run was executed for this refactor).
- **Fix 100% Victory "Pick a Reward!" freeze on "Full!" cards, Hero/ability clicking, and Grand Warden Land/Air toggle** (`macroribai/treasure.py`, `macroribai/smart_attack.py`, `tests/test_treasure_update.py`, `tests/test_flow_event.py`):
  - **User-visible result:** (1) 100% Victory (and in-battle) `"Pick a Reward!"` screens no longer stall when 1 or 2 Event Currencies are at max capacity (`Full!`, shrunk/dimmed card with red top-left ribbon); capped cards are detected visually even without OCR and skipped in favor of the rarest uncapped currency (`Rune > Clay > Rock > Wood`). (2) Card selection taps moved to upper-left-center (`0.40 * bw`, anchored at least `0.85 * bw` above card bottom) so Grand Warden's bottom-right Land/Air toggle is never clicked; raised `1080p` `xN` troop counts and green Hero HP bars above tight `troop_bar` snips are now captured (`pad = 0.25 * bh`); undamaged 100%-HP deployed Heroes are recognized by their purple ability border aura so Phase 3b does not double-tap them; `"Pick a Reward!"` is also checked during Hero drops and right before Phase 4 Hero abilities; and Phase 4 now activates alive greyscale-portrait Heroes (`has_health_bar=True`) while skipping genuinely undeployed Heroes.
  - **Verification:** Verified with `py_compile`, offline validation across all 9 user-uploaded `"Pick a Reward!"` screenshots (`9/9` including `media_1796898600904_8979d5a3.jpg` with `Full!` Rock -> selects `Rune`), and `python -m unittest discover -s tests -p "test_*.py"` (mocked/headless unit suite; no live emulator run was executed for this update).
- **Automate "Pick a Reward!" event popups at 30%, 70%, and 100% Victory** (`macroribai/treasure.py`, `macroribai/bot/flow.py`, `macroribai/smart_attack.py`, `macroribai/ui/chathead.py`, `tests/test_treasure_update.py`):
  - **User-visible result:** Automatically detects and dismisses the 3-card **"Pick a Reward!"** modal whenever it appears mid-battle (30% / 70%), during Smart Auto-Deploy phases/spell casting, before auto-surrender (`end at N%`), before `Return Home` (100% Victory), or as a standalone detected stage—without requiring legacy Treasure Hunt snips. Always picks the rarest uncapped Event Currency in order **`Rune` (Violet) > `Clay` (Yellow) > `Rock` > `Wood`**, resolves dual thumbs-up badges by rarity, avoids full storage caps (`You have: X/Y`), and updates the ChatHead status pill (`Reward: Rune`).
  - **Implementation details:** Added pure-OpenCV normalized two-layout detection (`detect_reward_layout()` for `"in_battle"` and `"victory"`), OCR + OpenCV icon/border/thumbs-up classification (`classify_reward_card()`, guarding violet Elixir cards against false `Rune` matches), rarity ranking (`choose_best_reward_card()`), and automated click + dismissal polling (`pick_reward_if_visible()`).
  - **Verification:** Verified with `py_compile`, offline validation across all 8 user-uploaded `"Pick a Reward!"` screenshots (`8/8` layout detection and expected `Rock`/`Wood`/`Clay`/`Rune` picks) plus 102 non-event screenshots (`0` false positives), and `python -m unittest discover -s tests -p "test_*.py"` (mocked/headless unit suite; no live emulator run was executed).
- **Prevent false Hero counts from prematurely switching `classify_bar()` into Spells and retry impossible `>4` Hero scans** (`macroribai/smart_attack.py`, `tests/test_flow_event.py`):
  - **User-visible result:** A spurious count on a Hero card (such as Archer Queen reading `1` in `Jhett`'s `v1.2.19` report `2133527514b94924a4bfcaf673d7901c`) no longer ends the Hero block early, drops the remaining Heroes, or shifts `spell_min_x` onto the Hero block; initial scans that misread `>4` Heroes (caused by a missed troop/spell count) now also retry once after `0.35s`.
  - **Root cause:** In `classify_bar()`, any non-`None` count during `phase == 1` immediately transitioned to `phase = 2` (Spells), silently ignoring subsequent uncounted Heroes and corrupting `spell_min_x`. Added a lookahead for active colored/HP-bar uncounted cards ahead in `phase == 1` to keep the Hero block intact, and retried initial scans when `len(heroes) > 4`.
  - **Verification:** Verified with `py_compile`, `tests.test_flow_event` (`test_classify_bar_keeps_false_hero_count_in_hero_block_when_heroes_follow`), and full `unittest discover` (mocked/headless unit suite; no live emulator run was executed).
- **Improve single-cast (`x1`) spell reliability and 2-pass spell retry in Smart Auto-Deploy** (`macroribai/smart_attack.py`, `tests/test_flow_event.py`):
  - **User-visible result:** Single-count (`x1`) spells (such as Totem Spell in `Jhett`'s `v1.2.19` report) now cast using sequential single-finger taps (`tap_path`) with a slightly longer card-selection settle (`0.16s`) instead of 2-finger `multi_tap`, and Phase 5 now runs up to 2 spell-retry verification passes (`_collect_remaining_spell_cards` handles shifted card X edges as well as Phase-2 `spells`).
  - **Root cause:** In `v1.2.19`, `_cast_spells` sent a 2-finger `multi_tap` after `0.12s` for `x1` spells right after Hero ability taps, and Phase 5 only checked `c["box"][0] >= spell_min_x` once (`0.20s`), missing a shifted or mid-animation `x1` spell that `final = classify_bar()` then caught `0.18s` later.
  - **Verification:** Verified `classify_bar()` on the reported `1280×720` screenshot (detected slot 5 `x1` spell cleanly), compiled with `py_compile`, and ran `tests.test_flow_event`, `tests.test_bug_reports`, and full `unittest discover` (mocked/headless unit suite; no live emulator run was executed).

### 2026-12-09
- **Catch undeployed troops/spells even when missed at attack start or still left before auto-end** (`macroribai/smart_attack.py`, `macroribai/bot/flow.py`, `tests/test_bug_reports.py`):
  - **User-visible result:** Smart Auto-Deploy verification and bug reporting (`smart_remaining`) now still retry and report leftover troops/spells (e.g., `x44`, `x1`, `x11`) even if initial bar scanning at attack start missed troops or spells, or if units remain in the bar right when `end at N%` triggers surrender.
  - **Root cause:** `smart_attack.run()` gated `remaining_troops` on `if troops` and `remaining_spells` on `if spells`, returning `0` whenever initial scan missed cards while Siege/Heroes deployed; Phase 6 also gave up after one empty read, and `flow.run_battle()` had no pre-surrender remaining check while the bar is still undimmed. Added `_count_remaining_units()` / `remaining_units_snapshot()`, included `remaining["troops"]` and late `spells` in retries/final checks, retried one empty `final` scan, and wired `check_remaining` before `_end_battle_and_go_home()`.
  - **Verification:** Verified with `py_compile`, `tests.test_bug_reports`, `tests.test_flow_event`, and full `unittest discover` (mocked/headless unit tests; no live emulator run was executed for this change).
- **Format `/admin` timestamps with full month names & wire live `v1.2.18` Dropbox link** (`server/cloudflare-worker/src/index.js`, `server/cloudflare-worker/test/bug-reports.test.mjs`, `latest.json`, `release/latest.json`):
  - **User-visible result:** Updated `/admin` Bug Reports (`RECEIVED` column and `Copy Report`) and Licenses expiration sub-dates to display word-month timestamps (e.g. `December 9, 2026, 7:15:36 PM` via `fmtWordDateTime()`), and updated `latest.json` / `release/latest.json` with the live `dl=1` Dropbox download URL for `Macrorivai-Update-v1.2.18.exe`.

## Macrorivai v1.2.19 — 2026-12-09

- Release artifact: `Macrorivai-Update-v1.2.19.exe` (compiled zip `Macrorivai-v1.2.19.zip`)
- SHA-256: `39F4BD2E4AA03A1D36FAE8CE8CF16E2C165929A9541D46C25C7C0EBE8EE3BFFF`
- Size: `98279357` bytes

### 2026-12-09
- **Fix live status logging suppression and scope bug report diagnostics to a bounded current-session window** (`VERSION`, `macroribai/log.py`, `macroribai/bug_reports.py`, `macroribai/app_update.py`, `latest.json`, `release/latest.json`, `tests/test_bug_reports.py`):
  - **User-visible result:** Live `logs/<instance>/macroribai.log` recording stays active after OCR/`torch` loads, and bug report `Diagnostics` now captures up to `150` recent lines (`MAX_DIAGNOSTIC_LINES`, capped at `32,000` UTF-16 code units) scoped to the active app launch (`Macrorivai ready` / `Macroribai ready`), while keeping the session's active `Looking for ...` settings header at the top when a long session is trimmed—providing wide pre-error context (loot search, enemy bases, attacks, destruction, wall upgrades, popups, recovery, and errors) without dumping an entire multi-hour run or mixing in old sessions.
  - **Root cause:** (1) `macroribai/log.py` suppressed writes whenever `"unittest" in sys.modules`, which `torch` imports transitively during runtime OCR loading; replaced with `_running_under_tests()` and a bounded in-memory buffer (`recent_lines()`). (2) `macroribai/bug_reports.py` filtered diagnostics through a narrow 34-entry `_LOG_PREFIXES` allowlist; replaced with timestamped line validation (`_LOG_LINE_RE`), `C:\Users\<name>` redaction (`_USER_PATH_RE`), session-boundary scoping, rotated `.log.old` reading, and `log.recent_lines()` fallback.
  - **Verification:** Rebuilt `release/Macrorivai-v1.2.19.zip` (`PYD_COUNT: 8`, `ZIP_VERSION: 1.2.19`) and `release/Macrorivai-Update-v1.2.19.exe` via `python tools/build_installer.py --compile`, wired the live `dl=1` Dropbox URL into `latest.json` and `release/latest.json`, verified `py_compile`, and ran `python -m unittest discover -s tests -p "test_*.py"` cleanly (mocked/headless unit suite; no live emulator run was executed).

## Macrorivai v1.2.18 — 2026-12-09

- Release artifact: `Macrorivai-Update-v1.2.18.exe` (compiled zip `Macrorivai-v1.2.18.zip`)
- SHA-256: `40D46277E42EE487FD8AD7F38D4955F29D3CF830BF31F9C587BB4F76942DDA19`
- Size: `98278773` bytes

### 2026-12-09
- **Release & verification (`VERSION`, `macroribai/app_update.py`, `release/latest.json`, `latest.json`, `tests/test_licensing.py`):** Bumped `VERSION` to `1.2.18`, added `1.2.18` to `VERSION_HISTORY`, isolated `SettingsWindow._page_about()` inside `test_license_dialog_and_settings_about_render_with_integer_fonts` so destroyed test windows never spawn unmocked background license refreshes, rebuilt `release/Macrorivai-v1.2.18.zip` and `release/Macrorivai-Update-v1.2.18.exe` (`python tools/build_installer.py --compile`), verified `ZIP_1_2_18_INTEGRITY_OK 8` across all 8 `.pyd` modules plus `bug_reports` / `bug_report_dialog` / `file_drop`, and verified `py_compile`, `node --check`, `node --test server/cloudflare-worker/test/bug-reports.test.mjs`, and `python -m unittest discover -s tests -p "test_*.py"` cleanly (mocked/headless tests only; no live emulator run was executed for this release build).

- Accept image files dropped from File Explorer onto the bug report preview. Uploaded, dropped, and captured images are included when the report is sent until removed individually. Verified native Windows drop-message routing with two sample images, ignored drops outside the preview, and checked that both attachments were included in a simulated send.
- Moved Send All to the top of the detected-bugs dialog and kept Send at the bottom for the selected report. After a successful send, the next remaining bug opens automatically. Verified button placement, single sends, next-report selection, and retry after a partial batch failure using simulated uploads.
- Added Copy Image beneath each bug report attachment in the admin dashboard. It copies the selected image as PNG for pasting into other apps. Verified individual selection and permission errors with simulated clipboard tests, and confirmed the updated control is served by the live Worker.
- Added Upload images to bug reports. Users can combine up to four local images or LDPlayer captures, preview each, and remove individual images before sending. The admin inbox displays every attachment and Copy Report includes them when pasting into a rich-text app. Verified image conversion, desktop preview and removal, and uploads with four images and long diagnostics in local tests. Deployed the Worker and verified request validation without creating a live report.
- Expanded bug report diagnostics from 4,000 to 32,000 UTF-16 units of recent relevant, timestamped logs, including the previous log file when it has just rotated. Verified complete lines, upload alongside a maximum-size screenshot, admin retrieval and Copy Report with simulated data, and validation on the deployed Worker.
- Show the total number of detected bugs and a numbered list of reasons when several reports are ready. Selecting a row shows its screenshot and diagnostics, and Send All stays available. Verified the desktop list, report selection, Ignore, and sending with simulated reports.
- Report a verified screen sequence that skips matchmaking, such as Home → Attack → active battle. The report records the expected screen, the observed sequence, and a screenshot from detection. Tests simulated a direct jump, normal matchmaking, a transient match, and a loading screen.
- Save a separate screenshot and timestamped diagnostics at each detected abnormality, including persistent LDPlayer popups, unrecognized screens, step failures, and unreadable wall prices. At session end, users can review each report and use Send All when multiple reports are pending. A failed upload keeps its report for retry. Verified capture and persistence in automated tests, exercised the desktop review with simulated uploads, and deployed the Worker with validation checks that created no live reports.
- Expanded the Report a Bug categories to cover recorded attacks, battle automation, shutdown, screen input, settings, updates, and licenses. Added a text box beside Other for an optional category name that appears in the admin inbox and copied report. Checked the form at three window sizes, verified that the name survives a failed upload, and deployed the Worker after local inbox tests. The live Worker accepted the new fields at validation using synthetic requests that created no reports.
- Show detected bug reports after the macro stops, with the LDPlayer screenshot, the reason, and Send, Close, and Ignore actions. Close keeps the report available in Settings and Ignore discards it. With Auto-send enabled, reports send in the background at stop and failed uploads stay saved. Verified with focused Python tests and a desktop dialog check using a simulated report and upload.
- Removed the Saved drafts list from Settings → Report a Bug. A pending report can still open directly in the form, with retry and discard actions available there. Verified the simplified form, detected-report review, and recovery after a simulated failed upload. The 15 report and Settings tests passed.
- Show all six bug report categories as single-select choices. Moved saved drafts into a separate list that appears only when drafts exist, and renamed the toggle to View Diagnostics. Checked the desktop form at three window sizes, including category selection, opening and hiding diagnostics, and reopening a detected draft.
- Added Copy Report to the admin inbox and report details. It copies the full report with diagnostic lines and includes the screenshot for rich-text paste. Expanded report details can be collapsed from the row or the header. Automated dashboard tests covered clipboard payloads, plain-text fallback, and collapsing and reopening a report while it loads.
- Deployed the Bug Reports inbox to the live Cloudflare admin dashboard and applied the D1 report schema. Verified that the live page serves both tabs, the upload endpoint validates requests from the desktop client, and the existing license rows are still present.
- Redesigned Settings → Report a Bug with an opaque background, separate detail and attachment cards, and a fixed Send Report button. The cards stack in narrow windows. Verified the rendered desktop layout at three window sizes and exercised diagnostics, screenshot preview, and draft recovery after a simulated upload failure.
- Added Settings → Report a Bug with manual categories, an optional explanation and LDPlayer screenshot preview. Smart Deploy now checks for remaining numbered cards after retries and saves a detected draft with selected diagnostic lines. The chathead offers review after the raid, and users can opt in to sending detected reports after completed raids. Drafts stay local until delivery is acknowledged, including across shutdown. The license admin now has a Bug Reports inbox with authenticated image access and 30-day retention. Verified with desktop initialization, automated Python tests and local Worker/SQLite integration tests. Live Cloudflare delivery was not tested.
- Fixed a normal-size Deploy Bar regression where portrait details split cards into smaller false boxes and hid their counts. The multi-size scan now requires both side edges to continue through the upper part of each card. Verified against the reported normal and minimum-size screenshots, including 1080p and 720p copies, and with a synthetic normal-size bar containing misleading artwork edges. No live raid was run.
- Smart Auto-Deploy activates Hero abilities without tapping the Siege Machine's Clan Castle release arrow. The first unnumbered card after the troops stays reserved for Siege unless its own deployed card shows Hero HP with no release arrow. Post-deploy checks match the card by position so a shifted slot index cannot borrow a neighbor's HP bar. Verified with 69 focused automated tests, including Siege release, shifted slots, and armies with no Siege. No live raid was run.
- Smart Auto-Deploy now checks several card sizes and locates the card row from its borders. This recovers small Deploy Bar cards even when the first scan returns partial matches, while keeping dashed empty slots out. Verified on the reported screenshot at its original size and at 1920×1080 and 1280×720, with regression tests covering compact through large cards and the existing full-width bar case. Screenshot and automated checks only.

## Macrorivai v1.2.17 — 2026-12-08

- Release artifact: `Macrorivai-Update-v1.2.17.exe` (compiled zip `Macrorivai-v1.2.17.zip`)
- SHA-256: `511E3E7B811856F4BD153C695A72A658854F851F301502DF36BA6AA890332BCF`
- Size: `98239118` bytes

### 2026-12-08
- **Packaging, dependency pinning, & installer hardening** (`requirements.txt`, `Setup.bat`, `tools/compile_protected.py`, `tools/build_package.py`, `tools/build_offline_installer.py`, `tools/build_installer.py`, `macroribai/log.py`):
  - **User-visible result:** Pinned `opencv-python-headless==4.13.0.92`, `PyNaCl==1.6.2`, and `certifi==2026.5.20`; removed unused `pillow_heif`; enforced 64-bit Python 3.10 in `compile_protected.py`, `Setup.bat`, and SHA-256 verification (`D8DEDE5005564B408BA50317108B765ED9C3C510342A598F9FD42681CBE0648B`) for downloaded Python installers; cleared stale `game_region`/`zoom_out_steps` defaults from packaged zips; fixed `build_installer.py` Inno `KillInstall` string quoting and `Program Files` check under non-admin installs; and isolated `unittest` runs from polluting `logs/macroribai.log`.
- **Atomic storage, Unicode image I/O, & core automation stability** (`macroribai/config.py`, `macroribai/history.py`, `macroribai/presets.py`, `macroribai/attacks.py`, `macroribai/snips.py`, `macroribai/points.py`, `macroribai/detect.py`, `macroribai/digits.py`, `macroribai/walls.py`, `macroribai/leftovers.py`, `macroribai/recorder.py`):
  - **User-visible result:** Added `config.atomic_write_json()` and `config.safe_child_path()` traversal guards across settings/history/presets/attacks/snips/points; kept corrupt-only `.broken` renaming in `_load_locked()`; added Unicode-safe `detect.imread_unicode()` / `imwrite_unicode()`; guarded all `device.grab()` & `imdecode()` `None` returns; closed the Wall Sort popup on `WallError` and capped empty `reveal_more()` retries; restricted `leftovers._deploy()` retries to `scan_troop_counts()`; and updated `Recorder` to capture virtual multi-monitor bounds (`sct.monitors[0]`), validate `VideoWriter.isOpened()`, and join its capture thread cleanly on `stop()`.
- **Core engine, ADB/touch pipe, watchdog, Hero-without-Siege, & lifecycle** (`macroribai/bot/flow.py`, `macroribai/device.py`, `macroribai/adb.py`, `macroribai/launcher.py`, `macroribai/smart_attack.py`, `macroribai/os_popups.py`, `main.py`):
  - **User-visible result:** Guarded optional snips (`_find_snip_optional`) in `flow.py`, removed stale `device.look(fresh=False)` around `verify.click()`, fixed `flow.sleep()` pause accounting, and cleared `_mine_seen` per run; fixed `device._Grabber.get(fresh=True)` stream staleness, `_stream_lock`, `_TouchPipe` locks/shutdown wait, `multi_tap()` / `zoom_wheel()` non-root guards, `_probe_display_size()` ordering in `check()`, and runtime `game_region` clear when LDPlayer minimizes; fixed `adb.py` `close()` reaping; kept `.watch.json["at"]` fresh in `launcher.publish_status()`, made `pop_command()` atomic, excluded active extra bots in `select_open_device()`, locked `check_crashed_bots()`, and removed the duplicate crash poller from `main.py`; activated Hero #1's ability when Heroes are deployed without a Siege Machine (`has_health_bar` check after final Phase 3b retry); made `os_popups` DPI-aware and self-PID safe; and unified `exit_app`/`restart_app` while holding `bot_running` until cleanup completes.
- **Licensing & Cloudflare Worker hardening** (`macroribai/licensing.py`, `macroribai/net.py`, `server/cloudflare-worker/src/index.js`, `tools/license_admin.py`, `main.py`):
  - **User-visible result:** Cached certifi SSLContext in `net.py`; added transient HTTP 502/503/504 & `URLError` retries in `licensing._post_json()`, `_file_lock` in `clear_saved_license()`, `LicenseError` handling in `verify_online()`, and a dedicated `heartbeat_stop` event in `main.py`; enforced HTTPS in `license_admin.py`; fixed `NaN -> NULL` lifetime conversion in Worker admin duration/extend parsing; added SHA-256 constant-time secret comparison, IP rate limiting on `/api/admin/*` and `/api/trial`, CSP/security headers on `/admin`, and atomic `env.DB.batch` in `handleTrial`.
- **Desktop UI responsiveness & multi-monitor UX** (`macroribai/app_update.py`, `macroribai/ui/settings.py`, `macroribai/ui/start_dialog.py`, `macroribai/ui/calibrator.py`, `macroribai/ui/monitor.py`, `macroribai/ui/record_bar.py`, `macroribai/ui/snip.py`, `macroribai/ui/chathead.py`, `main.py`):
  - **User-visible result:** Marshaled `UpdateManager` & hotkey callbacks cleanly through UI queues (with 10 Hz throttled progress and focused-only `F1` shortcut); moved Settings `ldconsole` refresh and Calibrator ADB screenshots off the Tk thread; added incremental log tailing and an `App log` (`macroribai.log`) view in History plus dynamic page refresh on Settings reopen; added `K`/`M`/`B` number suffix parsing, overflow vertical scrolling, and non-clobbering preset behavior to `StartDialog`; added hover tooltips to `ChatHead`; added virtual-desktop multi-monitor bounds to `snip.py`, `AreaConfirmOverlay`, `RecordedSlotsOverlay`, `Monitor`, and `ChatHead`; and cleaned up `after()` widget lifecycle guards and stale copy.
- **Release & verification:** Added `tests/test_hardening.py`; updated `tests/test_licensing.py`, `tests/test_app_update.py`, and `tests/test_autostart_shutdown.py`; rebuilt `release/Macrorivai-v1.2.17.zip` and `release/Macrorivai-Update-v1.2.17.exe` (`python tools/build_installer.py --compile`); and verified `py_compile`, `node --check`, `ZIP_COMPILED_INTEGRITY_OK 8`, and the full unit suite cleanly after all edits (`python -m unittest discover -s tests -p "test_*.py"`: mocked/headless unit tests only; no live emulator attack run was executed after these edits).

### 2026-12-07
- **Remove redundant `Bonus event troops` toggle from the Play window** (`macroribai/ui/start_dialog.py`, `main.py`, `tests/test_settings.py`):
  - **User-visible result:** Removed the `Bonus event troops` toggle row from `StartDialog` (Smart Auto-Deploy already deploys all troops including event troops automatically, so no separate toggle is needed) and disabled stale `event_extra_troops_enabled` flags on Play / saved start.
- **Auto-follow the open LDPlayer name on startup/idle and prevent stale watchdogs from reopening other bots** (`macroribai/launcher.py`, `main.py`, `tests/test_launcher_selection.py`):
  - **Cause:** On manual startup, `main.py` only checked `firstrun.choose_device()` (which skipped once `device_chosen=True`), leaving the pill showing the previously saved LDPlayer name instead of the currently open LDPlayer until Play was pressed. At the same time, `launcher.check_crashed_bots()` had no maximum staleness window and `main.py` did not disarm old `.watch.json` files on manual launch, causing stale watchdog records from prior sessions (e.g. `Onyx | Munchkin`, `Darwin | Macha`) to auto-relaunch with `--autostart` and reopen closed LDPlayers.
  - **User-visible result:** Opening Macrorivai manually now disarms stale watchdogs (`launcher.disarm_stale_watchdogs()`, plus `CRASH_STALE_SEC = 120.0` in `check_crashed_bots()`) so other bots/LDPlayers never auto-open unexpectedly, and automatically switches `device` + pill label (`launcher.select_open_device()`) to the currently open LDPlayer both on startup and while idle.
- **Widen `smart_attack.classify_bar()` horizontally (`0.015..0.985`) & filter grey/hero false counts on 12+ card armies** (`macroribai/smart_attack.py`, `tests/test_flow_event.py`):
  - **Cause:** On full 12-card deployment bars (multiple troop slots + siege + 4 heroes + 4 spells), Slot 0 starts around `0.0296*W` and Slot 11 ends near `0.967*W` — beyond both the saved `troop_bar` snip (`0.07167..0.9266`) and our earlier `0.042..0.958` widening, leaving both the leftmost troop (`x16`) and rightmost spell (`x1`) undeployed. Exhausted grey slots or deployed hero portraits with HP bars could also report false `1` counts in top-band scans.
  - **User-visible result:** `classify_bar()` (and `smart_attack.run()`'s wider fallback) now widen horizontally across `[0.015..0.985]` of `game_region`, and textured grey/health-bar slots ignore false positive `xN` counts, capturing all 12 slots cleanly from Slot 0 through Slot 11.
- **Dismiss maximized LDPlayer `LDLDBroadScreenWndIE` Top-Up overlays** (`macroribai/os_popups.py`, `tests/test_os_popups.py`):
  - **Cause:** LDPlayer 9 renders its full-viewport `"Top-Up [ Clash of Clans ] via LDPlayer"` IE/ActiveX modal in `LDLDBroadScreenWndIE` (and `adframe` / `welfare` / `updatecheck` windows), which exceeds `MAX_W, MAX_H` (`1280×920`) when LDPlayer is maximized and wasn't matched by `_LDPLAYER_POPUP_CLASSES` or the fullscreen fallback branch.
  - **User-visible result:** `os_popups.close_all()` now recognizes `broadscreen` (`LDLDBroadScreenWndIE`), `adframe`, `welfare`, and `updatecheck` across all LDPlayer window sizes while explicitly preserving `ldshadowwindow` (the main window's drop-shadow border).
- **Release bump & packaging (`VERSION`, `macroribai/app_update.py`, `release/latest.json`, `latest.json`):** Bumped `VERSION` to `1.2.17`, added `1.2.17` to `VERSION_HISTORY`, built `release/Macrorivai-v1.2.17.zip` and `release/Macrorivai-Update-v1.2.17.exe` (`python tools/build_installer.py --compile`), verified `ZIP_COMPILED_INTEGRITY_OK 8` (all 8 `.pyd` modules + `flow._assert_licensing_integrity()`), validated `parse_manifest()` + SHA-256/size on `release/latest.json` & `latest.json`, tested `classify_bar()` directly on the captured `12`-card (`Kuromi`) and `10`-card (`Onyx`) screenshots, and ran `python -m unittest discover -s tests -p "test_*.py"` (`202` mocked/headless unit tests; no live on-device emulator run after these edits).

## Macrorivai v1.2.16 — 2026-12-06

- Release artifact: `Macrorivai-Update-v1.2.16.exe` (compiled zip `Macrorivai-v1.2.16.zip`)
- SHA-256: `3696E3EF2019C8EEEFE18E09BB43CBDB2CDAEAFC83F9A036E0FAC4CFB8E5A774`
- Size: `98221851` bytes

### 2026-12-06
- **Eliminate false `"No saved access code."` license prompts during heartbeat, runtime guard, & multi-bot writes** (`macroribai/licensing.py`, `macroribai/ui/settings.py`, `tests/test_licensing.py`):
  - **Cause:** `start_heartbeat()` (`_check_once()`), `runtime_guard()`, and Settings' background check still called `verify_online()` directly rather than `_verify_online_or_refresh()`, and `verify_online()` returned `"No saved access code."` immediately without checking `current_state().code` when `%LOCALAPPDATA%\Macrorivai\license.json` was missing or temporarily locked/overwritten by concurrent bot instances sharing `license.json.tmp`. Because `"No saved access code."` is not classified as an offline message, `start_heartbeat()` treated it as revocation and popped up `Activate Macrorivai`.
  - **User-visible result:** `_save_license()` and `_load_saved_license()` now synchronize via `_file_lock`, PID/TID-unique temp filenames, and brief Windows lock/JSON retries; `verify_online()` falls back to `current_state().code` when present; `_verify_online_or_refresh()` replaces `No saved access code.` with `/api/refresh` recovery/status; `start_heartbeat()`, `runtime_guard()`, `startup_verify()` (corrupt/other-PC envelope cleanup), and Settings status checks all auto-recover active HWID-bound licenses silently without popping up `Activate Macrorivai`.
- **Prevent accidental HUD/`Next` taps, add non-root `ldconsole zoomOut`, separate Android display coords, & auto-fallback ignored raw evdev** (`macroribai/smart_attack.py`, `macroribai/device.py`, `tests/test_device_touch_fallback.py`):
  - **Cause:** On unzoomed or red-bordered bases where non-HUD perimeter candidates all showed red, `filter_safe_points()` appended `hud_blocked` (points over `Next` / `End Battle`) back into `safe`, causing Smart Auto-Deploy to drop 0 troops and click `Next` onto another base. Non-root emulators also skipped zoom-out before attack, leaving red borders across the whole screen; `device.tap()`/`tap_path()` mapped against evdev `max_x`/`max_y` instead of Android display dimensions (`wm size`); `_find_touch()` could pick a secondary non-touch `ABS_MT_POSITION_X` device; and silent evdev pipe ignores in Phase 1 left Phase 5 spells on `multi_tap()`.
  - **User-visible result:** `filter_safe_points()` never returns HUD-occluded points, `wide_lower_hud_box` stays strictly below `Next` (`0.070..0.930, 0.725..0.998`), `device.zoom_out()` falls back to `ldconsole.exe zoomOut --index <idx>` when Root/evdev is unavailable, `device.tap`/`tap_path`/`drag` map cleanly to `wm size` (`_display_xy`), `_find_touch()` ranks real touchscreens highest, and Phase 3b switches Phase 5 spells to `tap_path` (`use_multi_touch=False`) whenever Phase 1 dropped 0 units.
- **Post-audit refinements** (`macroribai/bot/flow.py`, `macroribai/leftovers.py`, `macroribai/device.py`, `tests/test_treasure_update.py`):
  - `_find_bank_rewards_button()` now checks `treasure.find_continue_button()` first so white clouds / bright home villages skip OCR completely; `leftovers.card_boxes_from_image()` restores `expected * 1.75` right-edge refinement on the final card and lowers shifted-bar edge minimum (`min_row_edges`) for single-card armies; `device._find_touch()` avoids matching `"/dev/input/"` as `"input"`; and `device._ldconsole_zoom_out()` checks stdout/stderr error text since `ldconsole.exe` exits `0` on `"player don't exist!"`.
- **Release bump & verification (`VERSION`, `macroribai/app_update.py`, `release/latest.json`, `latest.json`):** Bumped `VERSION` to `1.2.16`, added `1.2.16` to `VERSION_HISTORY`, built `release/Macrorivai-v1.2.16.zip` and `release/Macrorivai-Update-v1.2.16.exe` (`python tools/build_installer.py --compile`), verified `ZIP_COMPILED_INTEGRITY_OK` (all 8 `.pyd` modules + `flow._assert_licensing_integrity()`), verified live Smart Auto-Deploy on Ashy (`emulator-5556`, 2 attacks completed cleanly at 71% and 70% prior to version bump and licensing patch), validated `parse_manifest()` on `release/latest.json` & `latest.json`, and ran `python -m unittest discover -s tests -p "test_*.py"` (`199` mocked/headless unit tests).

### 2026-12-05
- **Hoggy Bank Rewards `Continue` & Treasure Chest 4-hammers detection** (`macroribai/treasure.py`, `macroribai/bot/flow.py`, `tests/test_treasure_update.py`):
  - **Cause:** On the new **Hoggy Bank Rewards** summary modal, `Treasure_continue_1.png` scored below `0.80` (`0.616`) so neither `treasure.continue_visible()` nor `dismiss_popups()` clicked `Continue`. Meanwhile, `_chest_table_visible()` only recognized the red Battle Bake lunchbox + yellow rolling pins, missing wooden/iron Treasure Hunt chests with 4 silver hammers whenever `"Tap!"` faded or blinked.
  - **User-visible result:** Added green-button HSV + OCR fallback (`treasure.find_continue_button()`), wired `_find_bank_rewards_button()` into `dismiss_popups()` for Hoggy/Season Bank modals, and extended `_chest_table_visible()` to recognize the dark 4-hammer tray + wooden chest fallback.
- **Auto-recover active HWID-bound licenses without showing the activation dialog** (`macroribai/licensing.py`, `tests/test_licensing.py`):
  - **Cause:** When `%LOCALAPPDATA%\Macroribai\license.json` was missing (or cleared because a previous code was revoked/replaced), `startup_verify()` only called `activate_trial()`, received `"3-Day Free Trial has already been used on this PC"`, and immediately popped up `Activate Macrorivai` — forcing users who already had an active Lifetime/paid license bound to their PC on the server to click **Refresh** manually.
  - **User-visible result:** `startup_verify()` and `verify_before_start()` now automatically call `/api/refresh` (`_verify_online_or_refresh`) whenever auto-trial fails (non-offline) or a stale saved code was cleared on the server, opening straight into Macrorivai when an active bound license exists without needing to click Refresh.
  - **Verification:** `python -m py_compile macroribai/licensing.py tests/test_licensing.py` and `python -m unittest discover -s tests -p "test_*.py"` passed (**192** mocked/headless unit tests; includes `test_startup_verify_auto_recovers_bound_license_without_manual_refresh`).

## Macrorivai v1.2.15 — 2026-12-05

- Release artifact: `Macrorivai-Update-v1.2.15.exe` (compiled zip `Macrorivai-v1.2.15.zip`)
- SHA-256: `42D286BAFF96043A31A3F82AEB9E12FB866C22AC60EAC9554D29E08EB5BCC431`
- Size: `98190390` bytes

### 2026-12-05
- **Shifted/resized troop-bar detection & universal Android shell delay in Smart Auto-Deploy** (`macroribai/leftovers.py`, `macroribai/smart_attack.py`, `macroribai/device.py`, `tests/test_device_touch_fallback.py`):
  - **Cause:** On emulators using a different DPI/resolution (e.g., LDPlayer default 240 DPI / 1280×720) or changed Clash of Clans Deployment Bar sizing, `leftovers.card_boxes_from_image()` only checked the bottom 15 px row and a narrow 11-slot card-width range (`expected * 0.72..1.23`), returning `[]` and causing `smart_attack.run()` to return `False` immediately after zoom-out (`"No troops, heroes or siege found"` → retry → CoC restart loop). Additionally, `device.tap_path()` appended `; sleep 0.025` after the last tap, which fails with exit code `1` on older Android `toolbox` shells where `sleep` only accepts integers.
  - **User-visible result:** `card_boxes_from_image()` keeps the standard pass first and automatically falls back across shifted horizontal card-bottom peaks, estimated card tops (`_estimate_card_top`), and wider card-width limits (while still rejecting dashed empty slots). `classify_bar()` re-checks the already-grabbed padded crop (`top_pad`) at zero extra capture cost, and `smart_attack.run()` performs one wider lower-HUD scan (`72%..99.8%`) if `bar_box()` found nothing before failing. `device.tap_path()` now places `(sleep 0.025 2>/dev/null || usleep 25000 2>/dev/null || true)` only between taps.
- **Release bump & packaging (`VERSION`, `macroribai/app_update.py`, `release/latest.json`, `latest.json`):** Bumped `VERSION` to `1.2.15`, added `1.2.15` to `VERSION_HISTORY`, built `release/Macrorivai-v1.2.15.zip` and `release/Macrorivai-Update-v1.2.15.exe` (`python tools/build_installer.py --compile`), verified `parse_manifest()` on `release/latest.json` & `latest.json`, verified `ZIP_COMPILED_INTEGRITY_OK` (all 8 `.pyd` modules imported + `flow._assert_licensing_integrity()` passed), and ran `python -m unittest discover -s tests -p "test_*.py"` (`191` mocked/headless unit tests; no live LDPlayer device run was executed).

### 2026-12-04
- **Non-root ADB touch fallback for troop deployment & recorded attacks** (`macroribai/device.py`, `macroribai/smart_attack.py`, `tests/test_device_touch_fallback.py`):
  - **Cause:** On emulators where LDPlayer **Root permission** is disabled (or `/dev/input/eventN` rejects writes), `device.tap()` still worked for menu buttons and troop cards, while `_TouchPipe` (`cat > /dev/input/eventN`, `stderr=DEVNULL`) failed silently — causing `multi_tap()`, `touch_down/move/up()`, and `pinch()` to drop zero troops/spells without logging or falling back. Phase 3b uncounted hero/siege retries in `_drop_spread_spots()` also did not pass `use_multi_touch=False`.
  - **User-visible result:** `device.begin()` now probes `/dev/input/eventN` writability (`_probe_touch_writable`, attempting `su -c chmod 666` once if needed). When `/dev/input/eventN` is not writable, it logs `"Root off - using Android tap fallback"`, automatically routes `multi_tap()` to `tap_path()` (`adb shell input touchscreen tap`), routes `touch_down/move/up()` to `adb shell input touchscreen swipe/tap`, raises `DeviceError` cleanly on `pinch()` (caught safely by search zoom), and retries remaining Phase 3b uncounted hero/siege slots with `use_multi_touch=False`.
  - **Verification:** `python -m py_compile macroribai/device.py macroribai/smart_attack.py tests/test_device_touch_fallback.py` and `python -m unittest discover -s tests -p "test_*.py"` passed (188 mocked/headless unit tests in 6.879s, including 3 new tests in `NonRootAdbTouchFallbackTests`). No live LDPlayer device test was run.

### 2026-11-27

- Separated live **heartbeat** status from **session usage count** (`use_count`) and **Play count** (`play_count`) on the Cloudflare Worker and Admin dashboard (`server/cloudflare-worker/src/index.js`, `server/cloudflare-worker/schema.sql`) without requiring any client or Dropbox update:
  - Added `use_count` (auto-migrated and backfilled to `1` for previously verified rows via `ensureSchemaColumns()`) and `play_count` / `last_play_at`, handled by `touchLicenseActivity()`: `use_count` increments on initial activation/trial or after a `>= 120s` gap (`SESSION_GAP_SECONDS`), while `play_count` increments on each Play start via `v1.2.12`'s back-to-back `verify_before_start()` + immediate `start_heartbeat()` burst (`<= 4s`, deduped by `5s` cooldown) or explicit `body.event === "play"`. Routine 20s heartbeats update only `last_seen_at` and `verify_count`.
  - Updated the Admin table to show `Heartbeat <Xs/Xm ago> · Used <N>x · Played <M>x` (with exact seconds for `< 60s`, raw heartbeat total + last play time in the hover tooltip, `2m` live heartbeat window for the `Online` badge/filter, and `15s` auto-refresh).
- Shortened Worker auto-generated license codes in `server/cloudflare-worker/src/index.js` to 6 characters (`XXXXXX`, no `MR-` prefix) from the unambiguous 32-character alphabet (over 1.07 billion `32^6` combinations) without needing any client or Dropbox update, and updated `#customCode` placeholder to `Auto XXXXXX` plus `maskCode()` (`XX...XX` for 5–7 char codes).
- Added D1-backed anti-brute-force rate limiting (`activate_limits` in `server/cloudflare-worker/schema.sql` & `server/cloudflare-worker/src/index.js`) blocking `/api/activate` with HTTP `429` after 10 invalid code attempts per IP/HWID within a 15-minute window (`ACTIVATE_LIMIT_WINDOW = 900`, `ACTIVATE_LIMIT_MAX_FAILS = 10`).
- Verification: `node --check server/cloudflare-worker/src/index.js`, inline admin `<script>` `vm.Script`, simulated `generateAccessCode()` / `maskCode()` / `isActivateRateLimited()` (`SHORT_CODE_AND_RATELIMIT_OK`), and `PLAY_COUNT_CHECK_OK` assertions passed; deployed `macroribai-license` Worker (`4c584a78-5e1b-4675-a4fb-1418859dc8fd`) via `npx wrangler deploy` and confirmed live `/admin` returned HTTP 200 with `placeholder="Auto XXXXXX"`.

### 2026-11-26

- Built the static **Macrorivai** product website (`website/index.html`, `website/styles.css`, `website/app.js`, `website/assets/logo.svg`, `website/assets/logo.png`) and wired `website/` into the Cloudflare Worker (`server/cloudflare-worker/wrangler.toml` `[assets]` + `env.ASSETS.fetch(request)`).
- Refined responsive mobile header layout (`<=760px` / `<=480px`), `aria-expanded` menu toggle state, and 4-column desktop Floating Controller HUD alignment in `website/styles.css`, `website/app.js`, and `website/index.html`.
- Verified: validated `website/app.js` and `server/cloudflare-worker/src/index.js` with `node --check`, deployed `macroribai-license` (`3de48e66-cc20-47aa-bf54-b47c7666eec1`), verified `200 OK` across web routes and `401` on `/api/admin/codes`, and inspected desktop (`1440x900`) and mobile (`527x914`, `375x812`) renders in a live browser.

## Macrorivai v1.2.14 — 2026-11-28

- Release artifact: `Macrorivai-Update-v1.2.14.exe` (and legacy auto-update mirror `Macroribai-Update-v1.2.14.exe`; compiled zip `Macrorivai-v1.2.14.zip`)
- SHA-256: `63AC6907E86430FC3823CED0A58C2894E1ACBA799C17320B3E31D13CBB6FF1F2`
- Size: `98166964` bytes

### 2026-11-28

- Updated `prompt_activation()` (`macroribai/ui/license_dialog.py`) and `UpdateManager` (`macroribai/app_update.py`) so startup auto-update checks (`app_update.schedule_startup_check(dlg, delay_ms=800)`) also run while the `Activate Macrorivai` dialog is open, with `_root_alive()` guards so closing or completing activation cancels pending update UI callbacks cleanly.
- Bumped `VERSION` to `1.2.14` and added `1.2.14` release history (`macroribai/app_update.py`, `release/latest.json` changelog entry).
- Verification: added `test_prompt_activation_schedules_update_check_and_ignores_closed_dialog` (`tests/test_app_update.py`), built compiled release (`python tools/build_installer.py --compile` -> `BUILD_V14_OK`), and ran `python -m unittest discover -s tests -p "test_*.py"` (`185` tests passed in `8.011s`).

## Macrorivai v1.2.13 — 2026-11-28

- Release artifact: `Macrorivai-Update-v1.2.13.exe` (and legacy auto-update mirror `Macroribai-Update-v1.2.13.exe`; compiled zip `Macrorivai-v1.2.13.zip`)
- SHA-256: `CE9D56CC05A01A9C400A45B0FA586D599F8E0C5D141FF5BA3F925A773D3B2509`
- Size: `98166757` bytes

### 2026-11-28

- Added automatic `certifi` Mozilla CA bundle fallback (`macroribai/net.py`, used by `macroribai/licensing.py` `_post_json()` and `macroribai/app_update.py` `_fetch_release_url()` / `download_installer()`) and pinned `certifi>=2026.5.20` in `requirements.txt` so Windows PCs with stale or expired root/intermediate certificates in the Windows Certificate Store (`[SSL: CERTIFICATE_VERIFY_FAILED] certificate has expired`) connect reliably without disabling TLS verification.
- Bumped `VERSION` to `1.2.13` and added `1.2.13` release history (`macroribai/app_update.py`, `release/latest.json` changelog entry).
- Verification: built compiled release (`python tools/build_installer.py --compile`), confirmed `ZIP_CONTENTS_VERIFIED_OK` on `release/Macrorivai-v1.2.13.zip`, ran `python -m py_compile` on changed network/update modules, and ran `python -m unittest discover -s tests -p "test_*.py"` (`184` tests passed in `6.686s`).

### 2026-11-27

- Redesigned the Windows installer UI and progress flow (`tools/build_installer.py`, `tools/build_offline_installer.py`) using Inno Setup 6.7.3 built-in dark styling:
  - Applied `WizardStyle=modern dark hidebevels` with obsidian `#0E1118` background/header surfaces (`WizardBackColor`, `WizardImageBackColor`, `WizardSmallImageBackColor`) and matched dark `wizard_small.bmp` + accented `wizard_large.bmp`.
  - Unified file extraction and Python setup into a single monotonic `0% -> 100%` progress dashboard via `CurPageChanged`, `CurInstallProgressChanged` (`1%–25%`), and `InstallLibraries` (`26%–100%`), eliminating the `2%` reset/stall and auto-hiding download stats during fast local updates.
  - Added a dark **"WHAT'S NEW IN v<VERSION>"** card populated from `release/latest.json` (`load_whats_new()` / `format_iss()`, without website links) while keeping `UsePreviousAppDir=yes` and `DefaultDirName={localappdata}\Programs\Macrorivai`.
  - Replaced the legacy yellow Win98/XP folder icon with monochrome cyan/obsidian `folder_icon.bmp` (`make_images()` + `InitializeWizard`), removed `[Tasks]`, and placed **Setup Options** checkboxes cleanly inside `SelectDirPage`.

### 2026-11-26

- Fixed `LicenseDialog` (`macroribai/ui/license_dialog.py`) getting stuck on `Activating 3-Day Free Trial…` / `Verifying…` and blocking **Exit** / close (`queue.Queue` main-thread polling, 20s timeout watchdog, clean `_on_close()`), and updated `start_heartbeat()` (`macroribai/licensing.py`, `main.py`, `macroribai/ui/settings.py`) with `check_immediately=True` and live refresh in **Settings > About**.

## Macrorivai v1.2.12 — 2026-11-26

- Release artifact: `Macrorivai-Update-v1.2.12.exe` (and legacy auto-update mirror `Macroribai-Update-v1.2.12.exe` for existing pre-rebrand installs)
- SHA-256: `D6B5D35070E6573EE49F54918D1E5AB5115EFB95BAAEBDFA566F903369DD2AF3`
- Size: `97932477` bytes

### 2026-11-26

#### Added
- **Refresh button in Access Code dialog (`macroribai/ui/license_dialog.py`, `macroribai/licensing.py`, `server/cloudflare-worker/src/index.js`)**:
  - Added a `Refresh` button (`_refresh()`, `licensing.refresh_status()`) alongside `Exit` and `Activate` so a user blocked at activation can re-check their PC's status in one click after an admin extends (`+7d`), re-activates, binds a code, or resets the trial on `/admin` without restarting the app.
  - Added `POST /api/refresh` on the Cloudflare Worker to return a freshly signed Ed25519 envelope for any active non-expired license bound to the PC's HWID (`404 trial_available` restores the `3-Day Free Trial` button when unlocked).
- **Immediate Revoke & Expiry Enforcement (`macroribai/licensing.py`, `main.py`)**:
  - Added `licensing.verify_before_start()` to check live license validity against the server whenever **Play** is clicked (even if within the 15-minute mid-run offline grace window).
  - Updated `_on_license_revoked()` and `handle_license_revoked()` in `main.py` so a revoked/expired license immediately aborts the active battle/loop, closes open dialogs, opens `LicenseDialog` modally, and exits cleanly if the user cancels/closes without activating a valid code.

#### Changed
- Reduced active-run license heartbeat interval (`HEARTBEAT_SECONDS` in `macroribai/licensing.py`) from **5 minutes** (`300s`) to **20 seconds** so revoking, deleting, or expiring an active code in `/admin` stops the running bot promptly.

#### Verified
- Verified Worker + inline Admin `<script>` syntax (`node --check` and `vm.Script`), deployed `macroribai-license` (version `f0515aeb-802a-4d86-98b6-20155f16b372`), and confirmed live `POST /api/refresh` returns `trial_available` JSON (`404`) for an unclaimed HWID.
- Added `test_refresh_status_recovers_bound_license_and_dialog_refresh_button` and `test_verify_before_start_rejects_revoked_even_within_offline_grace` (`tests/test_licensing.py`) and ran `python -m unittest discover -s tests -p "test_*.py"`: all **183** tests passed (`9.875s`).
- Rebuilt compiled `release/Macrorivai-v1.2.12.zip`, `release/Macrorivai-Update-v1.2.12.exe`, and `release/Macroribai-Update-v1.2.12.exe` (`python tools/build_installer.py --compile`), updated `release/latest.json` with the new SHA-256 and size, and silently upgraded the local `User POV` installation (`USER_POV_UPDATE_EXIT=0`).

### 2026-11-25

#### Added
- Added `[InstallDelete]` rules in `tools/build_installer.py` to remove legacy Desktop/Start Menu `Macroribai` shortcuts cleanly when upgrading to `Macrorivai`.
- Updated `macroribai/updater.py` (`cleanup_obsolete()`) to delete stale uncompiled `.py` modules superseded by bundled `.pyd` binaries even when upgrading from pre-manifest builds lacking `managed_files.json`.
- Designed and integrated the flat monochrome **Macrorivai Winged Shield Crest** logo across all app and web assets (`macroribai/assets/logo.png` at `1024x1024` RGBA, `macroribai/assets/logo_round.png` at `256x256` RGBA, multi-size `macroribai/assets/macrorivai.ico` and `macroribai/assets/macroribai.ico` covering `16x16` through `256x256`, `apply_window_icon()` for native Windows dialogs + `LicenseDialog` header crest, Inno Setup `wizard_large.bmp`/`wizard_small.bmp`, and an inline SVG `<link rel="icon">` on `/admin`).
- Added a dedicated **"What M-A-C-R-O-R-I-V-A-I stands for"** 10-letter meaning card to **Settings > About** (`macroribai/ui/settings.py`):
  - **M** — Macro (`Precision PC automation engine`)
  - **A** — Automation (`Hands-free loot farming & wall upgrades`)
  - **C** — Control (`ADB background & multi-LDPlayer support`)
  - **R** — Recovery (`Auto-restarts frozen games or emulators`)
  - **O** — Overnight (`Smart auto-stop triggers & PC shutdown`)
  - **R** — Real-time (`Live resource HUD & screen status`)
  - **I** — Intelligence (`Adaptive base skip & upgrade decisions`)
  - **V** — Vision (`OpenCV detection & OCR loot reading`)
  - **A** — Auto-Deploy (`4-sides smart surround deployment`)
  - **I** — Insights (`Detailed session history & analytics`)

#### Changed
- Completed full **Macrorivai** user-facing rebrand across UI dialogs/titles, auto-updater prompts & `User-Agent`, first-run LDPlayer message, launcher (`Macrorivai.bat`), package/installer outputs (`Macrorivai-v<VERSION>.zip`, `Macrorivai-Update-v<VERSION>.exe`, `DefaultDirName={localappdata}\Programs\Macrorivai`, `AppPublisher=Macrorivai`, `Install Macrorivai Full`, `Macrorivai-Full-Offline`), setup scripts, guide (`docs/GUIDE.md`), and debug launcher (`debug_tutorial.bat` / `debug_tutorial.py`), while accepting both `Macrorivai-Update-v<version>.exe` and legacy `Macroribai-Update-v<version>.exe` in `parse_manifest()` and preserving internal Python package paths, `%LOCALAPPDATA%\Macroribai`, `AppId={{6F1D2B5A-7C3E-4E0B-9B8A-3A9D5C2E1F10}}`, and `Macroribai.bat` test compatibility.
- Updated `macroribai/ui/chathead.py` (`LOGO_CROP = None`, `r"^Macrori[bv]ai ready"`) so the circular floating head displays the full new emblem cleanly without face-box cropping.
- Redesigned `/admin` web dashboard (`server/cloudflare-worker/src/index.js`) for cleaner layout and faster monitoring:
  - Added clickable KPI summary cards (`Total Codes`, `Online Now`, `Active`, `Free Trials`, `Unused`) that filter the table, plus an `Auto-refresh (30s)` toggle and `Sign Out` button in the header.
  - Formatted table rows with `white-space: nowrap` inline `Code` + `Copy` (`Copied!` feedback), compact `Plan` pills, inline `Online` pulsing status + activity subline, cleanly split remaining time / timestamp cells, single-line `User / PC` info, and single-row `Actions` buttons.
- Bumped `VERSION` to `1.2.12`, added `1.2.12` release notes, and updated remaining `Macroribai` references in `VERSION_HISTORY` (`macroribai/app_update.py`).

#### Verified
- Verified Cloudflare Worker + inline Admin `<script>` syntax (`node --check` and `vm.Script`), redeployed `macroribai-license` (version `a0de19f6-a7c8-46f6-a577-db29ab000ef4`), and confirmed `GET /admin` (`200 OK`, inline SVG favicon present, `Macrorivai Access Code Admin` title and heading).
- Ran `python -m py_compile` on edited Python modules and `python -m unittest discover -s tests -p "test_*.py"`: all **179** tests passed (`7.524s`).
- Verified `ChatHead([])._logo` loads cleanly (`44x44` on `Macrorivai head`), inspected `wizard_large_preview.png` banner render, ran a simulated upgrade test over a mock `v1.2.4` folder (`updater.merge()` preserved settings/presets/attacks/logs, removed stale uncompiled `.py` files, and imported `licensing.cp310-win_amd64.pyd`), ran a live silent upgrade (`Macrorivai-Update-v1.2.12.exe /VERYSILENT /UPDATE=1`) on the local `v1.2.4` User POV installation (`EXIT=0`, `SETUP_OK`, `PyNaCl-1.6.2` installed, old `Macroribai.lnk` replaced with `Macrorivai.lnk`, stale `.py` modules removed, `installed_ver=1.2.12`, Windows Uninstall entry shows `Macrorivai version 1.2.12`, and existing license state verified intact from `licensing.cp310-win_amd64.pyd`), verified manifest compatibility for both `Macroribai-Update-v1.2.12.exe` and `Macrorivai-Update-v1.2.12.exe`, and rebuilt compiled `release/Macrorivai-v1.2.12.zip`, `release/Macrorivai-Update-v1.2.12.exe`, and `release/Macroribai-Update-v1.2.12.exe` via `python tools/build_installer.py --compile`.

## Macroribai v1.2.11 — 2026-11-25

- Release artifact: `Macroribai-Update-v1.2.11.exe`
- SHA-256: `63247B6D6F62D68F0DBD2DA2A7C921DA6C8E7FC84EAA3404C2D5FDEEB0DC9CF3`
- Size: `98786963` bytes

### 2026-11-25

#### Added
- **Active User / PC & Live Activity visibility in `/admin`** (`server/cloudflare-worker/schema.sql`, `server/cloudflare-worker/src/index.js`, `macroribai/licensing.py`):
  - Client activation, trial claim, and periodic verification requests (`_client_meta()`) now report Windows user/PC name (`device_label`) and `app_version`, while the Cloudflare Worker captures connecting IP + country (`CF-Connecting-IP` / `request.cf.country`), adding D1 columns `device_label`, `client_ip`, and `app_version` (non-destructively via `ensureSchemaColumns()` and cleared on `reset_hwid`).
  - Replaced the bare HWID column in `/admin` with **User / PC**, added **Status & Activity** (`Online` badge when seen within 15 minutes + relative last-seen time + check count), live summary counts (`Online now`, `Active`, `Free Trials`, `Unused`, `Total`), and a search filter bar.
- Mocked `flow.licensing.runtime_guard` in `RecoveryAndStreamGrabberTests` (`tests/test_autostart_shutdown.py`) so emulator-restart unit tests never hit live license servers over the network.

#### Changed
- Bumped `VERSION` to `1.2.11` and added `1.2.11` notes to `VERSION_HISTORY` (`macroribai/app_update.py`).

#### Verified
- Verified Worker + Admin `<script>` syntax with `node --check`, deployed `macroribai-license` (version `40042f3e-5d09-405f-8ada-be15bd9c1cc5`), and ran non-destructive schema migration (`device_label`, `client_ip`, `app_version`).
- Ran `python -m unittest discover -s tests -p "test_*.py"`: all **179** unit tests passed (`5.531s`).
- Built compiled `release/Macroribai-v1.2.11.zip` and `release/Macroribai-Update-v1.2.11.exe` (`python tools/build_installer.py --compile`), and verified live from extracted `licensing.cp310-win_amd64.pyd` (using a simulated HWID cleaned up via `reset_trial`) that `device_label`, `client_ip`, and `app_version` (`1.2.11`) are recorded and returned in `GET /api/admin/codes`.

## Macroribai v1.2.10 — 2026-11-25

- Release artifact: `Macroribai-Update-v1.2.10.exe`
- SHA-256: `C99285330288D66B0B67D729689982EA2986F1B1CDE0413D07D7AE23145F60A8`
- Size: `98782862` bytes

### 2026-11-25

#### Changed
- Auto-started the **3-Day Free Trial** automatically inside `licensing.startup_verify()` (`macroribai/licensing.py`) whenever no saved license file exists on a newly installed PC:
  - First launch silently claims the 1-per-PC server-enforced 3-Day Free Trial via `/api/trial` and opens straight into Macroribai (`Activated: Trial (3d 0h left)`).
  - Once the 3 days expire or the trial was already claimed/revoked (`403 trial_used`), `startup_verify()` returns `False` so `LicenseDialog` prompts for a paid access code (with the trial button hidden).
- Bumped `VERSION` to `1.2.10` and added `1.2.10` notes to `VERSION_HISTORY` (`macroribai/app_update.py`).

#### Verified
- Added `test_startup_verify_auto_starts_trial_on_first_launch_and_blocks_after_used` (`tests/test_licensing.py`) and ran `python -m unittest discover -s tests -p "test_*.py"`: all **179** unit tests passed (`7.651s`).
- Built compiled `release/Macroribai-v1.2.10.zip` and `release/Macroribai-Update-v1.2.10.exe` (`python tools/build_installer.py --compile`, `8` `.pyd` binaries, `0` leaked protected `.py` files).
- Ran live end-to-end verification against `https://macroribai-license.attackermax23.workers.dev` from the extracted compiled `licensing.cp310-win_amd64.pyd`: confirmed `startup_verify()` on a fresh HWID automatically starts `MR-TRY-` (`Activated: Trial (3d 0h left)`), and after server revoke + clearing `license.json`, `startup_verify()` rejects re-claim with `3-Day Free Trial has already been used on this PC. Please enter an access code.`.

## Macroribai v1.2.9 — 2026-11-25

- Release artifact: `Macroribai-Update-v1.2.9.exe`
- SHA-256: `A12246A2377E84A7C2C61D4DA32052FC1EC7EB4B1C42C830C396A3B3CB5A5525`
- Size: `98781631` bytes

### 2026-11-25

#### Changed
- Automatically hide the **3-Day Free Trial** button and update the dialog subtitle in `LicenseDialog` (`macroribai/ui/license_dialog.py`) whenever a license is already active on this PC, a saved `MR-TRY-` code exists, or `POST /api/trial/status` (`server/cloudflare-worker/src/index.js`, `licensing.is_trial_available()`) reports that this PC's HWID has already claimed its trial or is active in D1.
- Updated **Enter / Switch Code** (`allow_cancel=True`) in `LicenseDialog` to open with an empty code entry field instead of pre-filling the previous code, while keeping saved-code pre-fill on startup connection retries (`allow_cancel=False`).
- Bumped `VERSION` to `1.2.9` and added `1.2.9` notes to `VERSION_HISTORY` (`macroribai/app_update.py`).

#### Verified
- Verified Worker syntax with `node --check server/cloudflare-worker/src/index.js` and deployed `macroribai-license` (version `970b76d1-0306-455b-ad64-eed3dba86447`) with `POST /api/trial/status`.
- Added `test_is_trial_available_checks_local_state_and_server_status` and expanded `test_license_dialog_and_settings_about_render_with_integer_fonts` (`tests/test_licensing.py`), then ran `python -m unittest discover -s tests -p "test_*.py"`: all **178** unit tests passed (`7.183s`).
- Built compiled `release/Macroribai-v1.2.9.zip` and `release/Macroribai-Update-v1.2.9.exe` (`python tools/build_installer.py --compile`), verified live `POST /api/trial/status` (`True` -> `activate_trial()` -> `False` after clearing local `license.json`) and `LicenseDialog` trial-button hiding against the extracted compiled `licensing.cp310-win_amd64.pyd` using a simulated HWID, and restored this PC's `Lifetime` owner license.

## Macroribai v1.2.8 — 2026-11-25

- Release artifact: `Macroribai-Update-v1.2.8.exe`
- SHA-256: `F499BBEC8C6A71189D24C16A446768FB47C6FF9C63FA489EA0A736BF7FFC19CE`
- Size: `98778695` bytes

### 2026-11-25

#### Added
- **3-Day Free Trial (1 per PC, server-enforced)** (`server/cloudflare-worker/schema.sql`, `server/cloudflare-worker/src/index.js`, `macroribai/licensing.py`, `macroribai/ui/license_dialog.py`, `tests/test_licensing.py`):
  - Added the `trials` D1 table and `POST /api/trial` Worker endpoint issuing an Ed25519-signed `3-day` (`259200s`) `MR-TRY-XXXX-XXXX` license bound atomically to the PC's HWID (`INSERT OR IGNORE INTO trials`), resuming only the original remaining window if reinstalled mid-trial and rejecting expired/revoked re-claims with HTTP `403 trial_used`.
  - Added `licensing.activate_trial()` (sharing `_redeem()` with `activate()`) and a **3-Day Free Trial** button inside `LicenseDialog` so new users can start a 3-day trial directly on first launch.
  - Updated the `/admin` dashboard `Expires` column (`fmtLeft()`) to show remaining countdown text (`<N>d <M>h left`) alongside the expiration date/time, and added `action: "reset_trial"` for admin testing cleanup.
- Auto-dismissal for LDPlayer 9 promo / Top-Up / ad overlays and larger `360` pop-ups (`macroribai/os_popups.py`):
  - Raised `MAX_W, MAX_H` from `800x600` to `1280x920` (skipping the full-screen `360 Total Security` main frame) so large promo banners like LDPlayer's ~`1015x770` `"Top-Up [ Clash of Clans ] via LDPlayer"` dialog are no longer ignored.
  - Added `_is_ldplayer_popup()` matching LDPlayer promo/ad/webview window classes (`NewTopupDialog`, `AskTopupDialog`, `PromotionWindow`, `CloseMessageBoxPromotionWindow`, `ADFullScreenFrame`, `FloatAd`, `LaunchAd`, `CenterWebViewWindow`, `LDShadowBgFrame`, etc.) and promo titles (`top-up`, `via ldplayer`, `% off`, `special offer`) across both top-level windows and `LDPlayerMainFrame` child windows, while explicitly excluding `LDPlayerMainFrame`, settings/multiplayer/record/exit dialogs, and `RenderWindow` / `TheRender`.
  - `_dismiss_window()` for `"ldplayer"` sends `WM_CLOSE`, falls back to `VK_ESCAPE`, and hides stubborn overlays with `SW_HIDE`.

#### Changed
- Bumped `VERSION` to `1.2.8` and added `1.2.8` release notes to `VERSION_HISTORY` (`macroribai/app_update.py`).

#### Verified
- Migrated remote Cloudflare D1 `macroribai-licenses` (`schema.sql`, `num_tables: 2`, `success: true`), verified Worker + inline Admin `<script>` syntax with `node --check`, and deployed `macroribai-license` (version `730fd711-7daa-45b7-bceb-32278bc03c9d`).
- Ran `python -m unittest discover -s tests -p "test_*.py"`: all **177** headless/unit tests passed (`6.586s`, including `test_activate_trial_claims_and_handles_already_used` and `test_close_all_dismisses_ldplayer_topup_and_promo_overlays_without_touching_main_or_settings`). *(LDPlayer popup dismissal was verified in mocked unit tests; live desktop dismissal on active LDPlayer remains to be observed when running the updated app.)*
- Built compiled `release/Macroribai-v1.2.8.zip` and `release/Macroribai-Update-v1.2.8.exe` via `python tools/build_installer.py --compile` (`8` `.pyd` binaries, `0` leaked protected `.py` files).
- Ran live end-to-end verification of `POST /api/trial` from the extracted compiled `licensing.cp310-win_amd64.pyd` + `LicenseDialog` (`3-Day Free Trial` button present and renders cleanly) using a simulated HWID: verified `MR-TRY-` issuance (`259200s`), live `startup_verify()`, server `revoke` -> `403 trial_used` (`3-Day Free Trial has already been used on this PC.`), and cleaned up via `reset_trial`.

## Macroribai v1.2.7 — 2026-11-25

- Release artifact: `Macroribai-Update-v1.2.7.exe`
- SHA-256: `FC4518F82EBA7C7DDD11A19E760E254CD951C4856CEBF659265BCB2152799976`
- Size: `98775282` bytes

### 2026-11-25

#### Fixed
- Fixed `_tkinter.TclError: expected integer` crash caused by fractional `CTkFont` sizes (`11.5` / `10.5` -> `12` / `11`) in **Settings > About** (`macroribai/ui/settings.py`) and **LicenseDialog** (`macroribai/ui/license_dialog.py`), which previously left the `Updates are optional` card blank and cut off `Access Code & Plan` details/buttons.
- Fixed `SettingsWindow._open_license_dialog()` refreshing `"About"` case-sensitively (`self.show_page("About")`) after entering or switching an access code.

#### Changed
- Moved the **Access Code & Plan** card directly under the header card in **Settings > About** (`macroribai/ui/settings.py`) so remaining plan time and the **Enter / Switch Code** button are immediately visible without scrolling.
- Bumped `VERSION` to `1.2.7` and added `1.2.7` notes to `VERSION_HISTORY` (`macroribai/app_update.py`).

#### Verified
- Added headless UI render test `test_license_dialog_and_settings_about_render_with_integer_fonts` (`tests/test_licensing.py`) and ran `python -m unittest discover -s tests -p "test_*.py"`: all **175** unit tests passed (`7.068s`).
- Built compiled `release/Macroribai-v1.2.7.zip` and `release/Macroribai-Update-v1.2.7.exe` via `python tools/build_installer.py --compile`, then extracted `release/Macroribai-v1.2.7.zip` and verified `licensing.cp310-win_amd64.pyd`, `SettingsWindow.show_page("About")`, and `LicenseDialog` render without error (`8` `.pyd` binaries, `0` leaked protected `.py` files).

## Macroribai v1.2.6 — 2026-11-24

- Release artifact: `Macroribai-Update-v1.2.6.exe`
- SHA-256: `8A7174E260719D241695B4C1BEDA7620C0E90104EFEE6C0E7DE397B48A853FA1`
- Size: `98775198` bytes

### 2026-11-24

#### Changed
- Hardened offline/clock-tamper & drop-in module bypass protections (`macroribai/licensing.py`, `macroribai/bot/flow.py`, `macroribai/ui/license_dialog.py`, `tests/test_licensing.py`, `VERSION`, `macroribai/app_update.py`):
  - Removed offline startup grace in `startup_verify()` (now validates saved envelopes and requires live online server time on launch, closing the offline + Windows-clock-rewind + PC-reboot bypass) and preserved valid saved codes across transient network drops while pre-filling `LicenseDialog` with `licensing.saved_code()`.
  - Reduced mid-session `OFFLINE_GRACE_SECONDS` from `2 hours` to `15 minutes` (`900s`) and `HEARTBEAT_SECONDS` from `20 minutes` to `10 minutes` (`600s`), caught offline exceptions cleanly in `verify_online()`, and fixed `effective_server_now()` to take `max(now_wall, floor_est, state_est)` so late `_record_server_time()` calls can never rewind a running session's monotonic clock floor.
  - Hardened `binary_integrity_ok()` across all loaded protected modules and added `_assert_licensing_integrity()` inside compiled `macroribai/bot/flow.py` (`run_loop()`) to verify that `licensing` itself is a `.pyd` with `COMPILED_REQUIRED is True` and the expected server URL / Ed25519 public key.
  - Expanded `_running_bot_count()` to track `--device` and `--instance` flags as well as `main.py`, and bumped `VERSION` / `VERSION_HISTORY` to `1.2.6`.

#### Verified
- Ran `python -m unittest discover -s tests -p "test_*.py"`: all **174** unit tests passed (`6.227s`).
- Ran `python tools/build_installer.py --compile` producing `release/Macroribai-v1.2.6.zip` and `release/Macroribai-Update-v1.2.6.exe`.
- Ran live penetration/tamper checks against the extracted compiled `.cp310-win_amd64.pyd` binaries from `release/Macroribai-v1.2.6.zip` (`8` `.pyd` binaries, `0` leaked protected `.py` files): confirmed edited/forged `license.json` rejected (`Invalid license signature.`), live `1d` activation + live server `revoke` immediately enforced, offline + rewound-clock + reboot startup blocked (`Internet connection required`), and dropping in a spoofed `licensing.py` after removing `licensing.pyd` rejected inside `flow.cp310-win_amd64.pyd` (`Application integrity check failed.`). *(Full Inno Setup GUI install on a separate clean PC was not run interactively in this session.)*

## Macroribai v1.2.5 — 2026-11-24

- Release artifact: `Macroribai-Update-v1.2.5.exe`
- SHA-256: `6AC29485608DC42C88EE252A7DB4E1CA9A19DC5D1ED48FFE1CF4F16C470E94D1`
- Size: `98773295` bytes

### 2026-11-24

#### Changed
- Bumped `VERSION` to `1.2.5` and added `1.2.5` release notes to `VERSION_HISTORY` in `macroribai/app_update.py`.

#### Verified
- Ran `python -m unittest discover -s tests -p "test_*.py"`: all **173** tests passed (`6.247s`).
- Ran `python tools/build_installer.py --compile` (with Visual Studio 2022 C++ Build Tools + Inno Setup 6) producing `release/Macroribai-v1.2.5.zip` and `release/Macroribai-Update-v1.2.5.exe`.
- Verified `release/Macroribai-v1.2.5.zip`: confirmed all 8 `PROTECTED_MODULES` shipped solely as `.cp310-win_amd64.pyd` binaries (`0` leaked plain `.py` protected files, `0` secret/server files, `hide_snips: true`), and verified live import of extracted `licensing.cp310-win_amd64.pyd` + `flow.cp310-win_amd64.pyd` with `COMPILED_REQUIRED is True` and `binary_integrity_ok() is True`. *(Full Inno Setup GUI install on a separate clean PC was not run interactively in this session.)*

### 2026-11-23

#### Added
- Editable Access Codes & improved `/admin` dashboard (`server/cloudflare-worker/src/index.js`):
  - Added `action: "edit"` (`POST /api/admin/action`) and an **Edit Access Code** modal in `/admin` so admins can rename an existing access code (checked for uniqueness), change its `plan` / duration (`Days`, `Lifetime`, or recalculating expiry starting from now when already activated), update `max_bots`, and edit `note`.
  - Added optional `Custom Code` support (`custom_code` on `POST /api/admin/codes` when `Qty = 1`), clear field labels (`Plan`, `Days`, `Qty`, `Max Bots`, `Custom Code`, `Customer / Note`), HTML-escaped table rendering, and a **Delete** button (`action: "delete"` with confirmation) in `/admin`.

#### Fixed
- Fixed unredeemed non-lifetime access codes (such as `unused` or `revoked` before activation) showing `Never (Lifetime)` in `/admin` (`Expires` now shows `<N>d (not activated)` when `duration_seconds` is set and `expires_at` is `null`).

#### Changed
- Wired `LICENSE_SERVER_URL` (`macroribai/licensing.py`) and `server/cloudflare-worker/wrangler.toml` (`macroribai-licenses` D1 binding) to the deployed Cloudflare Worker (`https://macroribai-license.attackermax23.workers.dev`).
- Pinned `time.monotonic()` in `tests/test_licensing.py` (`test_packaged_build_fails_closed_when_unconfigured_and_enforces_max_bots`) so the `OFFLINE_GRACE_SECONDS` floor calculation stays deterministic regardless of host uptime.

#### Verified
- **Live Cloudflare Worker + D1 verification:** Deployed `macroribai-license` (versions `19ee6735-5393-4a5f-8672-2ee855c3c489` and `0215fb32-c774-435f-824e-f9fe620d0369`), verified `GET /admin` (`200 OK`, including the Edit modal UI), `GET /api/admin/codes` + `POST /api/admin/codes` (random & `custom_code`), `POST /api/admin/action` (`edit` renaming code/plan/days/`max_bots`/`note` and `delete`), live `licensing.activate()`, `licensing.startup_verify()`, `licensing.verify_online()`, and `licensing.runtime_guard()`, and confirmed `POST /api/activate` rejects a second simulated HWID with HTTP `403 already_used`.
- Ran `node --check server/cloudflare-worker/src/index.js` + extracted inline Admin `<script>` syntax check, and `python -m unittest discover -s tests -p "test_*.py"`: all **173** tests passed (`6.160s`). *(Optional Cython `.pyd` compilation via `--compile` still requires Visual Studio C++ Build Tools `cl.exe` on the build machine.)*

### 2026-11-21

#### Added
- One-time-use HWID-locked Access Code & Subscription Licensing system (`server/cloudflare-worker/`, `macroribai/licensing.py`, `macroribai/ui/license_dialog.py`, `tools/license_keys.py`, `tools/license_admin.py`, `tools/compile_protected.py`):
  - Added a serverless **Cloudflare Workers + D1** license backend (`schema.sql`, `src/index.js`, `wrangler.toml`, `deploy.ps1`, `DEPLOY.md`) supporting atomic single-use redemption (`WHERE code = ? AND status = 'unused'`), machine HWID binding, multiple plan durations (`1d`, `3d`, `weekly`, `monthly`, custom days/hours, `lifetime`), optional per-PC `max_bots` caps, Ed25519 response signing, and a protected web `/admin` dashboard + `tools/license_admin.py` CLI for generating, revoking, extending, or resetting PC bindings.
  - Added `macroribai/licensing.py` (with generated Ed25519 `PUBLIC_KEY_B64` pre-configured) with `PyNaCl` Ed25519 signature verification (`requirements.txt`, `Setup.bat`), per-request nonces, Windows `MachineGuid` + volume-serial HWID locking, monotonic server-time floor anti-clock-rollback checks, runtime/heartbeat enforcement (`main.py`, `macroribai/bot/flow.py`), `LicenseDialog` activation modal, and license status/switching UI in **Settings > About** (`macroribai/ui/settings.py`).
  - Added `tools/compile_protected.py` and `--compile` / license-configuration guards in `tools/build_package.py` and `tools/build_installer.py` so release builds can compile core & licensing modules to `.pyd` native C binaries via Cython and ship without their `.py` source files (`COMPILED_REQUIRED = True`).

#### Verified
- Ran `node --check server/cloudflare-worker/src/index.js`, `python -m py_compile` across all modified/new modules, and `python -m unittest discover -s tests -p "test_*.py"`: all **173** headless/unit tests passed (`3.702s`, including cross-runtime Node WebCrypto Ed25519 signing -> PyNaCl verification, tamper/HWID/nonce/clock-rollback/offline-grace/`max_bots` tests in `tests/test_licensing.py`). *(Cloudflare Worker live deploy and Cython `.pyd` compilation await `wrangler login` + Visual C++ Build Tools / `cython` setup.)*

### 2026-11-19

#### Changed
- Sped up Treasure Hunt & Battle Bake chest opening (`macroribai/treasure.py`, `macroribai/bot/flow.py`):
  - `_open_chest_and_collect()` now taps rapidly (`TAP_EVERY = 0.16s`, `LAST_TAP_WAIT = 0.45s`, `EXTRA_TAP_WAIT = 0.22s`, `EXTRA_TAPS = 18`, down from `0.8s`/`2.0s` waits) until the `Continue` button appears, and `_continue()` polls at `0.15s` with `0.5s` settle instead of `1.2s`.
  - `flow.run_start_sequence()` (`did_walls`) now waits with `_wait_home_or_chest()` after closing `Buildings & Heroes` and after zooming out so a chest popping up over `Wall upgrade` clears immediately instead of timing out `10s` on `Home village not detected after walls`.

#### Verified
- Ran `python -m py_compile macroribai/treasure.py macroribai/bot/flow.py tests/test_treasure_update.py` and `python -m unittest discover -s tests -p "test_*.py"`: all **169** headless/unit tests passed (`4.417s`, including `test_tap_chest_bursts_rapidly_until_continue_appears`).

## Macroribai v1.2.4 — 2026-11-19

- Release artifact: `Macroribai-Update-v1.2.4.exe`
- SHA-256: `68DCDB646F8A5555648B4592949DAD8FF3E30A386E1A3FB3697B374FB1A62AF9`
- Size: `97710565` bytes

### 2026-11-21

#### Added
- One-time-use HWID-locked Access Code & Subscription Licensing system (`server/cloudflare-worker/`, `macroribai/licensing.py`, `macroribai/ui/license_dialog.py`, `tools/license_keys.py`, `tools/license_admin.py`, `tools/compile_protected.py`):
  - Added a serverless **Cloudflare Workers + D1** license backend (`schema.sql`, `src/index.js`, `wrangler.toml`, `deploy.ps1`, `DEPLOY.md`) supporting atomic single-use redemption (`WHERE code = ? AND status = 'unused'`), machine HWID binding, multiple plan durations (`1d`, `3d`, `weekly`, `monthly`, custom days/hours, `lifetime`), optional per-PC `max_bots` caps, Ed25519 response signing, and a protected web `/admin` dashboard + `tools/license_admin.py` CLI for generating, revoking, extending, or resetting PC bindings.
  - Added `macroribai/licensing.py` (with generated Ed25519 `PUBLIC_KEY_B64` pre-configured) with `PyNaCl` Ed25519 signature verification (`requirements.txt`, `Setup.bat`), per-request nonces, Windows `MachineGuid` + volume-serial HWID locking, monotonic server-time floor anti-clock-rollback checks, runtime/heartbeat enforcement (`main.py`, `macroribai/bot/flow.py`), `LicenseDialog` activation modal, and license status/switching UI in **Settings > About** (`macroribai/ui/settings.py`).
  - Added `tools/compile_protected.py` and `--compile` / license-configuration guards in `tools/build_package.py` and `tools/build_installer.py` so release builds can compile core & licensing modules to `.pyd` native C binaries via Cython and ship without their `.py` source files (`COMPILED_REQUIRED = True`).

#### Verified
- Ran `node --check server/cloudflare-worker/src/index.js`, `python -m py_compile` across all modified/new modules, and `python -m unittest discover -s tests -p "test_*.py"`: all **173** headless/unit tests passed (`3.702s`, including cross-runtime Node WebCrypto Ed25519 signing -> PyNaCl verification, tamper/HWID/nonce/clock-rollback/offline-grace/`max_bots` tests in `tests/test_licensing.py`). *(Cloudflare Worker live deploy and Cython `.pyd` compilation await `wrangler login` + Visual C++ Build Tools / `cython` setup.)*

### 2026-11-19

#### Added
- Auto-restart LDPlayer recovery, crash auto-reopen watchdog, faster startup pop-up dismissal, and always-visible bot names on Floating Controllers (`macroribai/launcher.py`, `macroribai/watchdog.py`, `macroribai/device.py`, `macroribai/bot/flow.py`, `macroribai/os_popups.py`, `macroribai/ui/chathead.py`, `main.py`):
  - **Auto-restart LDPlayer (`device.restart_emulator()`, `launcher.restart_instance()`, `flow.EMULATOR_RESTARTS = 2`):** When `GAME_RESTARTS` (3) fail or ADB recovery errors persist, the bot automatically closes and relaunches its own LDPlayer instance (cleaning up any lingering `dnplayer.exe` / `Ld9BoxHeadless.exe` processes), sweeps startup pop-ups every `0.4s`, waits for `adb_ready()` and Android `sys.boot_completed == 1`, re-binds ADB, reopens Clash of Clans, and resumes farming before ever giving up to `Turn off PC: On error`.
  - **Crash auto-reopen watchdog (`macroribai/watchdog.py`, `launcher.register_watchdog()`, `launcher.check_crashed_bots()`):** Active runs register `%TEMP%\Macroribai-runtime\<serial>.watch.json` and spawn a lightweight mutex-guarded watchdog (`Macroribai_FullMacro_CrashWatchdog`) plus peer checks in `main.poll_results()`. Unexpected process deaths automatically relaunch that bot with `--autostart` (capped at `3` relaunches/hour), while clean stops, restarts, and exits disarm it.
  - **Always-visible bot name on Floating Controllers (`ChatHead._compact_view()`, `launcher.device_label()`, `main.py`):** Every Floating Controller (including the main bot, reading `statusSettings.playerName` from LDPlayer's `leidian{idx}.config` when needed) now keeps its short name (`Onyx`, `Kuromi`, `Darwin`) visible on both the collapsed pill (in ADB and Screen + Mouse modes) and the expanded status bar.
  - **Faster cascading startup pop-up dismissal (`macroribai/os_popups.py`):** `_dismiss_window()` now sends both `WM_COMMAND` (`IDNO`/`IDOK`) and `BM_CLICK` on `#32770` `Security Alert` / `adb.exe - Application Error` dialogs, and `watcher()` polls at `0.8s` with `0.2s` burst re-checks when dialogs close.
- Unified `Auto-stop` card in the Start window and added **"Wait until loot is full after timer"** + **"When no walls left"** (`macroribai/ui/start_dialog.py`, `macroribai/config.py`, `macroribai/bot/flow.py`, `main.py`):
  - Combined the separate `Stop at my loot` and `Auto-stop timer` panels into one compact `Auto-stop` card (`At my loot`, `At timer`, `When no walls left`, and shared `Turn off PC: When done / On error` checkboxes so PC shutdown now works with any enabled `Auto-stop` condition and automatically clears its checkmarks when all `Auto-stop` triggers are OFF).
  - Added `auto_stop_no_walls` (**"When no walls left"** in the `Auto-stop` header, active whenever `Upgrade walls` is ON): once wall scanning detects no walls remaining for two consecutive checks, the bot stops cleanly (`No walls left to upgrade`, honoring `Turn off PC: When done` if checked) instead of farming indefinitely.
  - Added the `auto_shutdown_full_loot` option (`Wait until loot is full after timer`): when the timer reaches its target time while enabled, the bot pauses wall upgrades and keeps farming until all readable Home storages (`Gold`, `Elixir`, and `Dark`) read full before stopping cleanly and shutting down the PC if selected.

#### Fixed
- Fixed intermittent wall upgrade misreads, mid-scroll misclicks, unnecessary `"scrolling a bit"` scrolls, and wrapped 6-button deselects (`macroribai/walls.py`, `macroribai/device.py`, `macroribai/bot/flow.py`):
  - `walls.find_walls()` now returns complete priced wall rows (`_wall_row_fully_visible(wall, box) and price >= 1000`) immediately instead of scrolling via `reveal_more()` when a cheaper wall row is already fully visible above a bottom-clipped row (`Ashy`).
  - `walls.grab_list()` now requests `fresh=True, crisp=True`, `scroll_down()` increases `hold_end` (`0.18s -> 0.28s`), and `find_walls()` settles `0.55s` after drags so list scroll inertia cannot shift a row onto a nearby trap (`Spring Trap`) before `click_wall()`.
  - `walls.read_count()` now adds `digits.read()` template-digit voting alongside EasyOCR and prefers 2-digit repeated counts (`77` over collapsed `7`), while `_has_plus10_control()`, `_set_wall_selection_count()`, `upgrade_cheapest()`, and `_locate_count("add1", compact=True)` detect the 6-button / 2-row wrapped layout (`+10`/`+1` visible or `Gold Upgrade` at `rel_x < 0.31` / `rel_y > 0.83`) so misreading `Wall x 77` as `Wall x7` never subtracts `COMPACT_ADD1_FROM_GOLD_X` onto empty grass (`Darwin`).
  - `device._Grabber` updated `STREAM_SNAP_LAG = 0.25`, `STREAM_FRESH_WAIT = 0.55`, and the `stream_deadline` check to require `self.stream_snap >= floor` (preventing pre-tap frames right after opening `Build`), and `flow.run_start_sequence()` advances `no_walls_seen` whenever any pass reaches `End of list - no walls` without upgrading walls so a transient `WallError` on the Gold pass no longer resets the maxed-wall counter (`Onyx`).
- Prevented bots from stopping during LDPlayer boot/reopen or transient startup ADB hangs (`macroribai/bot/flow.py`, `macroribai/device.py`, `main.py`):
  - `flow._wait_home()` now catches transient `device.DeviceError` screenshot timeouts (`09:16:52`–`09:17:03` on `emulator-5558`), calls `device.reconnect()` + `device.start_stream()`, checks every `20s` whether Clash of Clans dropped back to the Android home screen (`device.game_in_front() is False` -> `device.open_game()`), and forces `device.restart_game()` after `55s` if Clash of Clans freezes on the loading bar (`_unknown_screen()` also escalates through all `GAME_RESTARTS` and `_try_emulator_restart()` before giving up).
  - Protected multi-unit troop/spell counts (`>= 2`) in `smart_attack._refine_bar_counts()` so a missed single-card re-read falls back to the bar's `counted_cards_from_image()` count instead of reclassifying `slot 0` as a Hero (`09:51:15` on `emulator-5558`).
  - `device.check()` now retries `_capture()` once after `reconnect()` if the initial handshake screenshot times out while ADB and touch input are already up (`09:39:31` on `emulator-5558`).
  - `main.run_bot()` now automatically calls `device.restart_emulator(bot_stop)` and continues playing if `device.begin()` raises `device.DeviceError` in background ADB mode, and `test_emulator_restart()` keeps any exception in `_wait_home()` from blocking auto-resume when the bot was previously running.
- Fixed the 4th Hero card being tapped twice in Smart Auto-Deploy Phase 3b (`Smart Auto-Deploy retry 1/3: 1 undeployed unit card(s) still active`) (`macroribai/device.py`, `macroribai/smart_attack.py`):
  - `_Grabber.feed_stream()` previously stamped incoming H.264 frames with host decode time `now` instead of subtracting `STREAM_SNAP_LAG` (`0.35s`), causing Phase 3b's `fresh=True` bar scan to inspect a pre-Hero-4 frame where the 4th Hero (`slot 5`, `max_val = 0.971`) had not yet switched to its deployed state (`0.707`). Added `STREAM_SNAP_LAG = 0.35`, static-stream return after `STREAM_FRESH_WAIT = 0.90s`, and a `0.28s` settle pause after the final Hero in Phase 3.
  - Updated `device.multi_tap(..., single_finger=False)` and `_drop_spread_spots()` to use sequential `slot 0` taps for single-unit Hero/Siege drops (`single_finger=True`) and close-together core/hero pairs (`< 260 px`) so Clash of Clans never misreads them as 2-finger pinch gestures, added 3-channel BGR portrait matching in `_card_portrait_unchanged()`, and skipped Phase 4 ability activation on already greyed-out Hero cards (`is_colored=False`).
- Prevented Earthquake (`x11`) / spell slots from intermittently deploying around the outer perimeter as troops during Smart Auto-Deploy Phase 3b retries (`macroribai/leftovers.py`, `macroribai/smart_attack.py`):
  - Capped `leftovers.card_boxes_from_image()`'s final card width to `max_width` (`expected * 1.23`) instead of `expected * 1.75` so the adjacent Hero card (`slot 5`) can never merge across the Earthquake spell card (`slot 6`) and inherit its `x11` count (`Smart Auto-Deploy retry: 11 troop(s) still in bar` at `07:34:50`, `07:36:55`, `07:45:34`).
  - Added `_troop_zone_max_x()`, hardened `_remaining_numbered_troops()` and Phase 3b `rem_uncounted` filtering against initial Siege/Hero/Spell bounds and `spell_boxes` overlap, and prevented `_has_counted_then_uncounted()` from staying in `phase = 0` across multi-slot Hero blocks.
- Eliminated overnight `Ld9BoxHeadless.exe` virtual-memory exhaustion (`~105 GB` commit -> `adb.exe` `0xc0000142`), `pythonw.exe` FFmpeg thread accumulation, infinite recovery loops (`Something didn't work (128/3)`), and blocked extra-instance PC shutdown (`macroribai/device.py`, `macroribai/recorder.py`, `macroribai/walls.py`, `macroribai/bot/flow.py`, `macroribai/os_popups.py`, `main.py`):
  - Live process benchmarks on LDPlayer 9 proved each `adb exec-out screencap` leaks `+1` handle and `~3.5–8.0 MB` of committed memory in `Ld9BoxHeadless.exe` (`~65 GB` + `~40.5 GB` over 6–10 h, exhausting Windows' `128 GB` virtual memory commit limit and causing `adb.exe` `0xc0000409`/`0xc0000142`), whereas `adb exec-out screenrecord` leaks `0 MB`. `_video_loop()` now streams `1280x720` (`6 Mbps`) directly into `_Grabber.feed_stream()` so normal bot scanning, loot reading, and battle checks reuse live stream frames with zero `screencap` calls (keeping `crisp=True` lossless fallback only for rare `walls.grab_list()` scans, with stream fallback if `screencap` stalls).
  - Capped `_video_loop()`'s `av.CodecContext.create("h264", "r")` to `codec.thread_count = 1` (preventing ~15 FFmpeg decoder threads per 170 s restart from growing `pythonw.exe` to ~150 threads), downscaled `recorder._keep()` frames to `640x360` with a `180 MB` buffer cap, and updated `device.reconnect()` to reset stalled stream pipes and clear wedged `screencap` processes.
  - Fixed `_handle_step_failure()` in `macroribai/bot/flow.py` so recovery exceptions (`Recovery error: screenshot/adb timed out`) stop the bot once `MAX_FAILS` and `GAME_RESTARTS` are exhausted instead of resetting `action = "scan"` and looping indefinitely (`128/3`).
  - Removed the `not config.INSTANCE` block in `main.py` (`should_turn_off_pc()`) so extra bot instances (whose `pc_off_on_stop`, `pc_off_on_error`, and `auto_shutdown_pc` flags are already per-bot) honor their explicit **Turn off PC** checkboxes when finishing or stopping on error.
  - Extended `macroribai/os_popups.py` (`_is_app_error()`, `close_all()`) to automatically click `OK` on `#32770` `adb.exe - Application Error` (`0xc0000142`) dialogs spawned by LDPlayer itself, and added a failover popup watcher on extra bot instances when the main controller is not running.
- Fixed wall upgrades misclicking when exactly `10` walls (`Wall x10`) remained (`macroribai/walls.py`):
  - `_set_wall_selection_count()` and `upgrade_cheapest()` previously enabled the 5-button `compact` layout at `available <= 10` (`Wall x10`), even though Clash of Clans only removes `+10` when fewer than 10 walls remain (`available < 10`, e.g. `Wall x9`). At `Wall x10` (`00:57:31`, `00:59:11` on `emulator-5560`), that caused `+1` clicks to miss and fail with `Not pressing Upgrade: elixir icon not found`; changed the threshold to `< 10` and widened `_find_pay_button()` horizontal ROI (`0.55 -> 0.64`) so unpanelled Elixir buttons are never clipped.

#### Changed
- Sped up Smart Auto-Deploy spell casting (`macroribai/smart_attack.py`, `_cast_spells()`) to match troop deployment speed: instead of spawning a sequential `adb shell input touchscreen tap` subprocess plus `0.12s` sleep for every individual spell cast (~`450–500 ms` per spell), `_cast_spells()` now dispatches randomized core targets in 2-finger `device.multi_tap()` bursts over the persistent raw touch pipe (with `device.tap_path()` fallback / retry pass and `0.024s`/`0.018s` inter-batch spacing).
- Rewired the Floating Controller `🐞` debug button (`main.py`) from 20-base perimeter calibration to **Debug: Reopen LDPlayer & Clash of Clans** (`test_emulator_restart()`): clicking `🐞` now stops any active run on that bot if running, closes and relaunches its LDPlayer instance, dismisses Windows startup pop-ups, launches Clash of Clans to `Home village`, and automatically resumes farming if the bot was running beforehand (also allowing IPC `restart_emulator` commands to stop/resume cleanly).
- Eliminated UI-thread subprocess stalls and lowered UI polling latency across the controller, Play dialog, and Settings (`main.py`, `macroribai/launcher.py`, `macroribai/ui/start_dialog.py`, `macroribai/ui/chathead.py`, `macroribai/ui/settings.py`):
  - Added `launcher.cached_instances()` (backed by `_win_cache` + background `_schedule_rows_refresh()`) and pre-warmed it shortly after startup (`main.py`), removing synchronous `ldconsole.exe list2` subprocess calls from ▶ Play (`auto_select_open_device`), `StartDialog._input_mode_changed()`, and `Settings -> ADB`.
  - Cached PIL icon surfaces in `start_dialog._cached_symbol_pil()` so opening ▶ Play no longer re-renders 14 supersampled PIL/NumPy icons each time, and shortened center delay (`50ms -> 10ms`).
  - Sped up `ChatHead._poll_log` (`100ms -> 50ms -> 33ms`) and `main.poll_results` (`100ms -> 60ms -> 33ms`), added instant `<ButtonPress-1>` visual highlight in `ChatHead`, precompiled module-level `_ENUM_PROC`, skipped redundant `canvas.config`/`geometry` calls in `ChatHead._render()`, and reduced `EnumWindows` head-overlap scans to `2.5s` intervals.
  - Pre-warmed reusable hidden `StartDialog` and `SettingsWindow` instances (`reusable=True` / `dismiss()` / `reopen()` / `present()`), expanded `SettingsWindow.KEEP_PAGES` to cache all 8 tabs cleanly (pausing `History` refresh timers when hidden and chunking `About` version cards via `_rows_in_chunks()`), cutting headless dialog reopen (`383ms -> 61ms`, Settings `312ms -> 61ms`) and Settings tab switching (`History 612ms -> 7ms`, `About 428ms -> 4ms`, others `~6–8ms`).

#### Verified
- Verified live wall upgrade recovery on **Darwin** (`emulator-5560`, `logs/emulator-5560/macroribai.log`) immediately after hot-reloading at `10:11:16`: read `Found 1 wall row(s): Wall x77 8,000,000` cleanly at `10:11:49` without collapsing `77 -> 7` or triggering extra `"scrolling a bit"` drags, selected `3/3` walls cleanly (`Wall selection verified: 3`, `Confirm price OK (24,000,000)`), and completed `Upgraded 3 wall(s) with gold` (`10:11:59`), followed by `Found 1 wall row(s): Wall x74 8,000,000` (`10:12:02`).
- Ran `python -m py_compile macroribai/device.py macroribai/walls.py macroribai/bot/flow.py tests/test_walls_currency.py tests/test_autostart_shutdown.py` and `python -m unittest discover -s tests -p "test_*.py"`: all **168** headless/unit tests passed (`4.520s`, including new regression tests `test_set_wall_selection_count_overrides_compact_when_two_row_6_button_layout_detected`, `test_find_walls_returns_immediately_when_cheapest_wall_is_visible_above_clipped_row`, and `test_no_walls_seen_advances_when_gold_errors_and_elixir_scans_empty`).
- Verified live startup LDPlayer auto-reopen recovery on **Kuromi** (`emulator-5558`, `logs/emulator-5558/macroribai.log`): after reloading at `09:48:01` while `emulator-5558` ADB was stalled, `run_bot()` automatically triggered `ADB/LDPlayer not responding at start - reopening this bot's LDPlayer...` (`09:48:12`), waited cleanly until `LDPlayer ready` (`09:48:42`), recovered through a transient `adb` timeout at `09:49:11`, detected `Home village` (`09:49:43`), and entered `Attack started` (`09:49:52`) without stopping the run.
- Verified live Smart Auto-Deploy behavior after reloading desktop bots at `09:39:20` (`logs/macroribai.log` `09:40:02` on `emulator-5554`, `logs/emulator-5560/macroribai.log` `09:39:59` and `09:40:46` on `emulator-5560`): all 3 observed live 4-Hero attacks completed cleanly without triggering `Smart Auto-Deploy retry 1/3: 1 undeployed unit card(s) still active`, and Earthquake spell casting dropped all 11 spells cleanly (`0`–`2` remaining on retry in `~2s`, vs `5`–`11` remaining prior to the close-point single-finger fix).
- Ran `python -m py_compile macroribai/bot/flow.py macroribai/smart_attack.py tests/test_autostart_shutdown.py` and `python -m unittest discover -s tests -p "test_*.py"`: all **165** headless/unit tests passed (`13.518s`, including `test_unknown_screen_escalates_to_restart_emulator_after_game_restarts`, `test_wait_home_survives_transient_device_error_and_reopens_game`, plus regression tests `test_multi_tap_uses_sequential_slot_zero_for_close_or_single_finger_taps`, `test_card_portrait_unchanged_detects_color_shift_between_same_luma_portraits`, `test_grabber_feed_stream_subtracts_stream_snap_lag`, `test_cast_spells_uses_fast_multi_tap_bursts_like_troops`, `ChatHeadButtonsTests`, `flow.EMULATOR_RESTARTS`, `launcher` crash watchdog & `device_label()`, `ChatHead._compact_view()`, `os_popups` `WM_COMMAND`/`BM_CLICK`, and `StartDialog`).
- Verified live crash watchdog on running desktop bot **Kuromi** (`emulator-5558`): force-killed `PID 129736` and confirmed automatic `--autostart` relaunch under `PID 127020` within `2s`, reconnecting ADB and resuming home/attack scanning cleanly.
- Verified live LDPlayer restart recovery on interactive desktop bot **Kuromi** (`emulator-5558`, `index=2`): triggered `restart_emulator` at `07:43:38`, observed clean quit/relaunch (`LDPlayer ready` at `07:44:03`), ADB stream reconnect, Clash of Clans launch to `Home village` (`LDPlayer & Clash of Clans ready - Home village detected!` at `07:44:43`), and seamless resume of automated farming (`07:44:45`).

### 2026-11-18

#### Fixed
- Prevented `Settings -> History` UI freezes (`Python is not responding` / old widgets bleeding through) and reduced cross-thread config copy overhead (`macroribai/ui/settings.py`, `macroribai/history.py`, `macroribai/config.py`):
  - Switching to `History` previously destroyed `CTkScrollableFrame` widgets, rebuilt the page, and ran `_refresh_summary()` twice synchronously (plus `_refresh_stats()` / `_refresh_log()`) before returning to Tkinter's event loop. `SettingsWindow.show_page()` now flushes `update_idletasks()` after clearing old widgets and `_page_history()` schedules the initial stats/log population via `after_idle()` without duplicate synchronous refreshes.
  - Added `history.tail_lines()` (binary seek from EOF) for `history.recent_events()` and Settings' Full Log viewer instead of loading entire multi-MB `history_log.txt` files via `f.readlines()` on the UI thread every second.
  - Updated `config.get(key)` to deepcopy only the requested key under `_lock` instead of calling `copy.deepcopy()` across the entire ~32 KB settings tree on every 100 ms UI poll and snip check.
- Prevented false Home Elixir/Gold wall-upgrade triggers from phantom leading digits (`macroribai/loot.py`):
  - `loot.read_number_area()` previously only cross-checked 7+ digit reads starting with `"1"` against `_read_number_raw()`, allowing a storage-bar highlight/background roof in front of `6,034,865` to be read as `26,034,865` (`19:38:57`) and falsely kick off wall upgrades. It now cross-checks all `>= 8` digit reads and `>= 1M` OCR-fallback reads against unmasked color OCR (`_read_number_raw()`), keeping the raw suffix whenever 1–2 leading junk digits appeared.
- Fixed Battle Bake / Treasure Hunt chest screens stalling for 10–36s under `Clicking attack button` and `Scanning screen...` (`macroribai/bot/flow.py`, `macroribai/treasure.py`):
  - `flow.run_start_sequence()` previously ran only `1` chest check when Battle Bake popped up over Home without a `star_bonus` popup (missing `"Tap!"` during its fade-in) and did not check `treasure.claim_visible()` or exit early once `Home_screen` returned; it now polls up to `10` checks (`0.35s` spacing) whenever `Home_screen` is obscured or Star Bonus just closed, checking `tap_visible()`, `continue_visible()`, and `claim_visible()` while breaking immediately if Home becomes visible again.
  - `treasure.tap_visible()` previously relied exclusively on OCR reading `"Tap!"`, causing it to miss Battle Bake's wooden chest table whenever `"Tap!"` faded/blinked (such as the 5-star chest reveal observed in logs at `19:08:37`–`19:09:05`). Added `_chest_table_visible()` fallback verifying the darkened upper vignette, center crimson chest, absence of green/blue `Claim`/`Continue` buttons, and golden rolling-pin blobs in the bottom tray; verified with `py_compile` and unit tests (`tests/test_treasure_update.py`).
- Fixed overnight `Error: screenshot timed out` session crash (`macroribai/device.py`, `macroribai/bot/flow.py`):
  - `flow.run_loop()` previously only caught `Stopped` around `detect_stage()` / `_ensure_game_open()`, so a transient `DeviceError("screenshot timed out")` right after a failed step (such as `02:27:41` on `emulator-5560`) killed the bot immediately instead of triggering recovery. Now `detect_stage()` errors enter `_handle_step_failure()`, reconnect ADB, and retry cleanly via `_recover()`.
  - Reduced per-capture ADB timeout (`15s -> 8s`) and added `device.reconnect()` (`adb -s <serial> reconnect` + pipe reset), automatically invoked by `_Grabber._loop()` on consecutive capture failures before timing out (`timeout=28.0`).

### 2026-11-17

#### Added
- Interactive 20-base outside-red-zone calibration loop on the `🐞` Debug button (`main.py`, `macroribai/ui/snip.py`, `macroribai/smart_attack.py`, `macroribai/bot/flow.py`):
  - `🐞` runs normal saved Play search & zoom-out, selects the first deployable card via `smart_attack.select_first_card_for_red_line()` so Clash draws the live red border, opens `CalibrationOverlay` (`banner`, `Save & End Battle` button, connected drop lines, live device backdrop) so the user can click safe outside-red spots, saves normalized points per base to `reports/perimeter_calibration.json`, clicks `End Battle` via `flow._end_battle_to_home()` without deploying troops, waits until back at `Home_screen`, and loops back to `Attack` -> `Find a Match` up to `20/20` bases.
  - Fixed `MultiPointOverlay._save()` callback ordering (`macroribai/ui/snip.py`) to deliver points via `on_done` before `destroy()`/`on_close()`, preventing Save from being misread as a cancellation.

#### Changed
- Doubled+ deployment speed on large armies (`macroribai/device.py`, `macroribai/smart_attack.py`):
  - Upgraded `device.multi_tap()` to send stationary 2-finger simultaneous Protocol B pairs (`slot 0` + `slot 1` down, `max(0.038, hold)` s hold, `slot 1` then `slot 0` up) instead of sequential single-finger taps, cutting `x352` troop drop time from `~42.9s` down to `~12–13s` without triggering camera pinch/zoom.
  - Raised `_deploy_numbered_troops()` Phase 1 buffer cap for huge swarms (`extra_taps = min(16, max(3, cnt // 4))` vs `min(9, ...)`) with `0.024s` inter-pair release gap in `deploy_card_units()`, `0.28s` red-border render settle before `filter_safe_points()`, and `22 px` outward radial margin (`pad_px`) so fast drops clear wide-base red borders reliably (`0` remaining on live `x352` tests).
- Trained outer deploy perimeter & added live red-border radial alignment (`macroribai/smart_attack.py`):
  - Fitted consensus 4-side outer grass coordinates (`_MAP_CENTER = (0.497, 0.488)`, `_outer_edges()` with `(0.405, 0.032)` / `(0.583, 0.032)` top clearance, `_far_outer_edges()`, split Bottom-Right clearance around `Next`, `60`-point surround spacing `16+16+14+14`, and tightened `_is_hud_occluded()`) from the 9 live calibrated bases in `reports/perimeter_calibration.json`, fixing the previous `-4.3%` vertical offset and Bottom-Left/Bottom-Right early cutoffs.
  - Tightened `core_points()` (`±0.088 × ±0.070`, down from `±0.135 × ±0.105`) and `_random_spell_targets()` radius/pocket drift, plus aligned spell center to `_live_core_center(verified_pts)` so Earthquake spells stay inside enemy core compartments instead of hitting outer walls/grass on compact or camera-shifted bases.
  - Added `_outermost_red_along_ray()` + `_within_playable_shore()` inside `filter_safe_points()` to scan radially outward along each candidate ray and project points past shifted or expanded red borders without ever pushing taps into ocean water or off-map scenery, while tightening `_has_red_tint()` / `red_map` (`(r - g) > 1.18 * max(0, g - b)` for warm tones) so orange beach sand and brown rocks no longer trigger false outward nudges.
- Reduced Phase 1 leftover undeployed troops (`troop(s) still in bar`) in `macroribai/smart_attack.py`:
  - Widened `filter_safe_points()` red-border check margin (`±6 px -> ±10 px`), lowered `_has_red_tint()` threshold (`r > 115`, `mean >= 0.045`) for pale red borders, excluded top-left `Available Loot` and top-right resource HUD blind spots when filtering full perimeters (`_is_hud_occluded()`), and widened outward nudges (`0.032..0.120`).
  - Increased `_deploy_numbered_troops()` Phase 1 buffer (`extra_taps = min(9, max(3, cnt // 4))` for `cnt >= 4`, giving `38` taps for `x31` Valkyries) so minor blocked taps finish cleanly on the first pass instead of triggering 2.5–4 s Phase 3b retries.

## Macroribai v1.2.3 — 2026-11-17

- Release artifact: `Macroribai-Update-v1.2.3.exe`
- SHA-256: `BCE3BDC906F4A1188D78D8979F0492A967F71D8AE18E3018B1267BC9C23C2F98`
- Size: `97696353` bytes

### 2026-11-17

#### Added
- Added a live **Update Download Dialog** (`macroribai/app_update.py` - `UpdateDownloadDialog`) featuring a modern progress bar, real-time rolling download speed (e.g., `6.4 MB/s`), live remaining time countdown (e.g., `16 seconds`), transferred size tracker (`MB of MB`), and clean cancellation support. Resolves the issue where update downloads previously ran silently in the background without visible speed or time remaining.

#### Changed
- Fixed `Upgrade More` and wrapped `Upgrade Gold` wall button detection (`macroribai/walls.py`):
  - `_locate_count("more")` now locates `upgrade_wall_count` visually first (matching `Upgrade More` even when the open `Buildings & Heroes` panel wraps `Upgrade More` left to `(0.36, 0.74)` and puts `Upgrade Gold` at `add1`'s slot `(0.47, 0.70)`), instead of blindly clicking `wall_upgrade_plus_1` on `Upgrade Gold` and falsely opening `wall_confirm_single`.
  - Widened `_find_pay_button()` search band to `(0.16, 0.60, 0.55, 0.99)` for all counts so `Upgrade Gold` is also found when wrapped onto the upper row (`n = 1` without `+10`).
- Skipped scanning and displaying unsearched (`0`) enemy resources (`macroribai/loot.py`, `macroribai/bot/flow.py`, `main.py`, `macroribai/ui/loot_hud.py`, `macroribai/history.py`):
  - Added `keys` filtering to `loot.read_loot()` and `flow.wanted_loot_keys(mins, no_end)` so search skips digit/OCR work for any resource set to `0` (such as Dark Elixir when searching Gold/Elixir only, or Gold/Elixir when searching Dark Elixir only).
  - Updated `flow.fmt_loot()`, `run_search()` HUD/logs, `LootHud.show()`, `Looking for ...`, and `history._loot()` to omit unsearched `0` resources instead of displaying them.
- Fixed isolated single-wall upgrade modal leak (`macroribai/walls.py`):
  - `_set_wall_selection_count()` now checks `_single_confirm_visible()` (`wall_confirm_single`) right after tapping `more` (and when `+1`/`+10` cannot be located) and closes the accidental `Upgrade Wall to Level N?` dialog via `_dismiss_single_confirm()` before returning cleanly.
- Eliminated Surrender / `Return Home` timeout race (`macroribai/bot/flow.py`):
  - Extracted shared `_end_battle_and_go_home()` for both `Reached XX%` and `Destruction stayed at XX%` so waiting for `Surrender / End Battle` or `Surrender confirm` exits straight to `_go_home()` immediately when `Return Home` appears instead of waiting out the `10 s` `STEP_TIMEOUT`.
- Fixed `Smart Auto-Deploy` per-card portrait bug and deploy tap reliability (`macroribai/smart_attack.py`, `macroribai/device.py`):
  - Fixed loop-variable overwrite in `classify_bar()` (`card_crops[idx]`) that previously stored the final card crop on every card, causing `_hero_already_deployed_after_drop()` to compare Spell-vs-Spell and miss deployed full-HP Heroes (`4 undeployed unit card(s) still active` false retries).
  - Increased `device.multi_tap()` default hold to `45 ms` (`max(0.036, hold)` with `24 ms` gap, and `18 ms` between batches in `deploy_card_units()`) so discrete taps reliably span a 30 fps CoC frame instead of leaving troops un-deployed.
- Faster confident loot scanning during Search (`macroribai/loot.py`, `macroribai/bot/flow.py`):
  - Tracked per-row template confidence vs EasyOCR fallback in `loot.read_loot()` (`read_seq` / `last_meta`) so `run_search()` accepts changed bases whose Gold/Elixir/Dark all matched digit templates (`all_confident=True`) on the first fresh frame, logs `[OCR: ...]` only when EasyOCR ran, and reuses the just-verified `Next` detection frame for `verify.click()`.
- Fixed ADB multi-touch `pinch()` / `zoom_out()` reliability and speed (`macroribai/device.py`):
  - Replaced simultaneous single-`SYN_REPORT` two-finger touch down/up (`_pinch_down`/`_pinch_up`) with staggered Android Protocol B touch sequences (`_finger_down(0)` -> `30 ms` -> `_finger_down(1)` -> `30 ms` -> atomic `_pinch_move` steps -> `100 ms` inertia settle -> `_finger_up(1)` -> `30 ms` -> `_finger_up(0)`), plus a pre-pinch `release_all()` guard when any finger slot is still marked active, preventing Android/Clash of Clans from missing `ACTION_POINTER_DOWN` and turning pinch passes into 1-finger sideways pans ("nagilid").
  - Updated `zoom_out()` to use `3` wider passes (`r_from=0.32*max_x` to `0.06*max_x`, `seconds=0.40`, `steps=12`) instead of `5`, verified live on `emulator-5554` (`2.06 s` total from max zoom-in to centered max zoom-out) and via updated `PinchTouchTests` unit tests.
- Fixed occasional sideways camera pan ("nagilid") during `Zooming out before attack` (`macroribai/device.py`): centered `pinch()` on the playable village diamond (`cy = int(my * 0.445)` above the troop bar), added a `25 ms` two-finger settle hold after `_pinch_down()` before sliding so Android InputReader never turns pass 1 into a 1-finger pan, and tuned `zoom_out()` (`r_from=0.28`, `steps=10`, `seconds=0.36`).
- Tightened `_card_portrait_unchanged()` in `macroribai/smart_attack.py` to also compare the bottom-left Hero `Lv` square (`x=4..32%`, `y=68..90%`, `badge_score < 0.72`), catching deployed full-HP Heroes whose face portrait did not swap.
- Sped up Home & Enemy Search without sacrificing accuracy:
  - Updated `flow.run_search()` (`macroribai/bot/flow.py`) to skip `mouse.zoom_out()` on rejected `Next` bases and zoom out once only after `Target found!`, lowered the search stability wait between the two fresh base frames (`0.40 s -> 0.15 s`), and removed the redundant pre-click `SEARCH_SNIP` grab right before `verify.click(..., snip=SEARCH_SNIP)`.
  - Updated `flow.run_start_sequence()` (`macroribai/bot/flow.py`) to read Home loot without running an unnecessary Home `mouse.zoom_out()` when no wall upgrades are performed (walls still zoom out cleanly after upgrading).
- Fixed `Python is not responding` (`AppHangB1`) UI freeze right after `Target found!` in `macroribai/launcher.py`:
  - `own_top(serial)` (polled every `200 ms` on the Tkinter UI thread by `GameOnly._refresh()` while `LootHud` / `HomeLootHud` / `FlashBox` are visible) now caches valid LDPlayer `HWND` values via `user32.IsWindow()` and triggers `ldconsole.exe list2` asynchronously via `_schedule_rows_refresh()` instead of blocking the UI thread synchronously every `0.6 s`.
- Fixed `Smart Auto Deploy` double-tapping Hero abilities (`Phase 3b` firing before `Phase 4`) in `macroribai/smart_attack.py`:
  - Added `_card_portrait_unchanged()` / `_hero_already_deployed_after_drop()` using `cv2.matchTemplate` (`TM_CCOEFF_NORMED`, threshold `0.82`) between each Hero's pre-deploy `classify_bar()` crop and post-deploy `Phase 3b` crop. When a deployed Hero is still at 100% full HP (no green HP bar yet) and Clash of Clans switches its card from the `Lv` portrait to the ability UI, `Phase 3b` no longer mistakes it for an undeployed Hero and `Phase 4` activates each Hero's ability strictly once before `Phase 5` spells.
- Updated `Smart Auto Deploy` order and spell randomization in `macroribai/smart_attack.py`:
  - Changed deployment sequence in `smart_attack.run()` to **Troops first -> Siege Machine -> Heroes -> leftover retries -> Hero abilities (strictly 1 click per Hero) -> Spells immediately after**, reusing the live red-line safe perimeter scan from the first troop across subsequent drops.
  - Lowered `_card_visual_state()` green HP bar row threshold to `>= 1` row (`S >= 170`, `V >= 150` over `0.01..0.24` height) so thin full-HP Hero bars on `1080p` cards aren't misclassified as undeployed during `Phase 3b` retries (which previously triggered extra early clicks on Hero cards).
  - Replaced `_cast_spells()`'s fixed `core_points()[0]`-first grid loop with `_random_spell_targets()`, picking randomized spell clusters inside a slightly wider `core_points()` footprint (`±0.135` width, `±0.105` height) with wider minimum separation (`min_sep >= 0.52 * min(rx, ry)`) so spells vary per raid without bunching too tightly.
- Sped up Wall Upgrade scanning and confirmation in `macroribai/walls.py` and `macroribai/bot/flow.py` without removing any safety checks:
  - Added `walls.read_name_rows()` (`width_ratio=0.56`) so `find_walls()` scrolls OCR only the left name column (~2× faster per scroll) and reads counts/prices only once a `Wall` row is found, while saving `debug/walls_scan_*.png` only when a search fails or closes unexpectedly.
  - Updated `find_walls()` to use `PANEL_OPEN_SNIP` first instead of full-panel OCR before opening Recommended Upgrades, and updated `_ensure_cost_min()` to sample all `FILTER_POINTS` from single-screen captures (`2` grabs total instead of 20+ separate grabs).
  - Updated `upgrade_cheapest()` to call `click_wall(best, rescan=False)` directly from the freshly scanned `find_walls()` row (eliminating duplicate full-list EasyOCR + `read_count()`), and tightened `scroll_down()` / `_press_count()` settle pauses.
  - Updated `read_confirm_price()` and `read_confirm_resource()` so a `scale=1.5` confirmation-sentence OCR read that matches both `expected` and `Gold`/`Elixir` completes in one pass and lets `read_confirm_resource()` reuse that sentence result instead of running 4 separate EasyOCR passes, while still gating `Okay` on exact `total == price * n` and explicit resource text.
  - Updated `flow.run_start_sequence()` to skip scanning the second wall resource in the same home visit when the first pass already confirmed `walls.last_search["no_walls"]` after scrolling to the end of the list.
- Removed automatic `2x` / `3x` / `4x` minimum loot multiplier OCR checks and target scaling from enemy base searching (`main.py`, `macroribai/bot/flow.py` `run_search()`, `macroribai/loot.py`), eliminating the ~3–4 s post-scan EasyOCR pause after every base while preserving `has_top_header()` shifting and `_pick_raw_number()` / `digits._fit_groups()` filtering so loot reading still works normally when boost banners (`2x`, `3x`, `4x`) or badges appear on screen.

#### Fixed
- Prevented `2,400,000` (and other 7-digit wall prices / loot readings) from collapsing to `2,400`:
  - Updated `walls._ocr_price()` in `macroribai/walls.py` to join horizontally aligned OCR pieces (`"2 400"` + `"000"`) left-to-right across thousands spacing instead of inspecting each box separately (which previously picked `"2 400"` and ignored `"000"` as `< 4` digits), and added horizontal padding in `walls.price_box()` so 7–8 digit prices above the Upgrade button do not clip.
  - Updated `digits._fit_groups()` in `macroribai/digits.py` not to erase `2`-digit tails (`gl[-2:]`) when both removed blobs match real digit templates (which previously stripped `"00"` from truncated `"2 400 00"` and marked `2400` as confident).
  - Updated `loot._pick_raw_number()` in `macroribai/loot.py` to keep 3-digit `"000"` thousands groups across wider EasyOCR gaps (up to `1.15x` digit height) while still rejecting detached single-digit boost badges (`"2x"`).
  - Raised `loot.S_MAX` from `70` to `85` so pale cream-yellow Gold digits (already reaching `S = 69` in `Attack_Loot_3.png`) are less likely to break under warm display profiles or compression.
- Fixed two remaining wall-upgrade reliability edge cases in `macroribai/walls.py`:
  - Removed stale `_wall_cache` coordinate clicking in `upgrade_cheapest()` so multi-pass Elixir upgrades (`> 170` walls in a tier) always rescan `find_walls()` and click verified rows instead of clicking old coordinates after the panel closes.
  - Tightened `_fast_confirm_price()` intra-number gap limit (`max(4, round(item[3] * 0.18))`) so high-resolution (`1440p+`) confirmation popups do not absorb the `"G"` of `"Gold"` into the total price.
- Fixed a ~10 s `"Starting an attack..."` stall in `run_start_sequence()` (`macroribai/bot/flow.py`) when the Battle Bake `Tap!` chest popped up *while* zooming out at Home: `run_start_sequence()` now checks `treasure.tap_visible()` / `treasure.continue_visible()` before `verify.click()` whenever `HOME_SNIP` disappeared after zoom/loot reading, claiming the chest immediately instead of waiting for `verify.click()` to time out.
- Fixed `_read_number_raw()` / `_pick_raw_number()` in `macroribai/loot.py` (`allowlist="0123456789 xX"`) so closely placed `"2x"`, `"3x"`, or `"4x"` boost badges inside the right margin of `Attack_Loot` are stripped cleanly instead of coercing `"x"` into an extra trailing digit during EasyOCR fallback.
- Fixed Earthquake/spell deployment landing on the outside rim during `Smart Auto Deploy` (`macroribai/smart_attack.py`):
  - Filtered `remaining["troops"]` in `_remaining_numbered_troops()` by `box[0] < spell_min_x` (and matched post-spell retries by `box[0] >= spell_min_x`) so when depleted troop/hero cards drop out of `classify_bar()` in `Phase 3b`, remaining Spells (`11` Earthquakes) are never misclassified as `troops` and dumped onto the outermost forest/beach edges.
  - Tightened `core_points()` (`±0.085`–`0.110` width, `±0.065`–`0.090` height) and `_cast_spells()` jitter (`±12`/`±10` px) so spells land reliably inside base core compartments.

#### Verified
- Verified `test_download_installer_handles_cancellation` and `test_update_download_dialog_updates_labels` in `tests/test_app_update.py` (22/22 unit tests passing) and ran the full suite via `python -m unittest discover -s tests -p "test_*.py" -v`: all 124 tests passed (`OK`), verifying clean dialog lifecycle, rolling live transfer speed calculation, ETA countdown, and clean download cancellation.
- Tested `loot.has_top_header()`, `loot.read_loot()`, and `loot._read_number_raw()` on rendered `Attack_Loot_3.png` and `Attack_Loot_1.png` crops with synthetic `"Loot Available 2x:/3x:/4x:"` headers and both distant and close `"2x"`/`"3x"`/`"4x"` badges: all read exact values (`1954097` and `989081`) without appending badge digits. *(Simulated banner/badge renders on real game crops; not captured from a live 2x/3x/4x in-game event.)*
- Added a crash/desktop guard in `walls.find_walls()` (`macroribai/walls.py`): before blind-clicking `Build` (when `Buildings_Heroes_open` is absent), it checks that `Home_screen` is visible, and after clicking `Build` it checks that `Buildings_Heroes_open` actually opened before calling `_ensure_cost_min()`. If Clash of Clans crashes to the emulator home screen between wall batches, the scan stops cleanly instead of tapping LDPlayer desktop icons (`LDStore`) so main-loop recovery can relaunch Clash of Clans.
- Tested `walls.read_name_rows()` and `walls.walls_in()` on saved `debug/walls_scan_0.png` and `debug/walls_scan_10.png` captures: detected `Wall x25` (`10,000` gold) and `Wall x203` (`6,400,000` gold) cleanly (~2× faster than full-width OCR on warm runs).
- Benchmarked ADB `screencap | gzip -1` (`0.350 s` avg, `2.11 MB`) vs uncompressed `screencap` (`0.560 s` avg, `8.29 MB`) on `emulator-5554`: retained the faster `gzip -1` capture pipeline in `device.py`.
- Ran `python -m py_compile macroribai/walls.py macroribai/bot/flow.py macroribai/smart_attack.py macroribai/launcher.py macroribai/loot.py macroribai/device.py tests/test_walls_currency.py tests/test_treasure_update.py tests/test_flow_event.py tests/test_launcher_selection.py` and `python -m unittest discover -s tests -p "test_*.py" -v`: all 118 unit tests passed (`OK`, with `loot.read_percent()` restored to original EasyOCR-first behavior). Live emulator testing is pending user run.

## Macroribai v1.2.2 — 2026-11-17

- Release artifact: `Macroribai-Update-v1.2.2.exe`
- SHA-256: `5E16A7994B0DA2D69F3FB84F4778885819BEA119D7B4A5BE14C413B646A6B2DC`
- Size: `97690932` bytes

### 2026-11-17

#### Added
- Added a live **Update Download Dialog** (`macroribai/app_update.py` - `UpdateDownloadDialog`) featuring a modern progress bar, real-time rolling download speed (e.g., `6.4 MB/s`), live remaining time countdown (e.g., `16 seconds`), transferred size tracker (`MB of MB`), and clean cancellation support. Resolves the issue where update downloads previously ran silently in the background without visible speed or time remaining.

#### Changed
- Updated the **Play / Start** dialog (`macroribai/ui/start_dialog.py`) so **Smart Auto Deploy** is a dedicated switch that always resets to **ON** whenever Play opens (even if a previous run or saved preset used a recording), while turning it **OFF** reveals a **Recorded attack** dropdown for that run.
- Updated the installer and in-app updater (`tools/build_installer.py`, `macroribai/app_update.py`):
  - Added `UsePreviousTasks=yes` and `ShouldSkipPage()` (`IsUpdateMode` checking `/UPDATE=1` or existing `VERSION` / `venv\Scripts\python.exe` in `WizardDirValue`) so **Select Destination Location** (`wpSelectDir`) and **Select Additional Tasks** (`wpSelectTasks`) are skipped automatically during updates while remaining shown for clean installs.
  - Updated `UpdateManager._offer_install()` to launch installers with `/DIR=<config.ROOT>` and `/UPDATE=1` so updates target the running Macroribai folder directly.
- Bumped `VERSION` to `1.2.2` and added `1.2.2` notes to `VERSION_HISTORY` in `macroribai/app_update.py`.

#### Fixed
- Fixed `Downloaded`, `Transfer speed`, and `Estimated time left` showing `-` in the installer dashboard (`Setup.bat`, `tools/build_installer.py`):
  - Added `PYTHONUNBUFFERED=1` in `Setup.bat` so `pip install --progress-bar raw` flushes `Progress` lines to `install.log` continuously instead of buffering.
  - Fixed rolling speed calculation in `tools/build_installer.py` to reset `sampleBytes` cleanly when switching wheels and avoid zeroing speed back to `0` (`-`) between short chunk pauses, replacing static `'-'` placeholders with clear status labels (`Preparing...`, `Waiting...`, `Measuring...`, `Checking installed packages`, `Local check`, `Installing locally`, `Up to date`, `Done`).

#### Verified
- Ran `python -m unittest discover -s tests -p "test_*.py" -v`: all 101 unit tests passed (`OK`, including `test_start_dialog_always_opens_with_smart_deploy_on_and_allows_switching_to_recording`, `test_offer_install_targets_current_root_and_update_mode`, and updated `test_version_history_lists_per_version_updates_and_statuses`).
- Built `release/Macroribai-v1.2.2.zip` (`96 MB`) and `release/Macroribai-Update-v1.2.2.exe` (`97,690,932` bytes, SHA-256 `5E16A7994B0DA2D69F3FB84F4778885819BEA119D7B4A5BE14C413B646A6B2DC`) via `python tools/build_installer.py` (exit code `0`); verified `Macroribai-v1.2.2.zip` contains `VERSION=1.2.2`, `hide_snips=True`, `149` managed files, and `0` personal profiles/logs/presets/recordings. Live installer UI execution was not run in this step.

## Macroribai v1.2.1 — 2026-11-17

- Release artifact: `Macroribai-Update-v1.2.1.exe`
- SHA-256: `F803DE13815BA2EB512F5FE05B1B0D275FD82D6F93AF1EDDFE7711CDACD70CBD`
- Size: `97690015` bytes

### 2026-11-17

#### Added
- Bumped `VERSION` to `1.2.1` and added `1.2.1` release notes to `VERSION_HISTORY` in `macroribai/app_update.py`.
- Generated crisp 6×-supersampled PIL icons (`_draw_gold_coin`, `_draw_loot_droplet`, `_draw_symbol_pil`, `_loot_icons`, and `_symbol_icons` in `macroribai/ui/start_dialog.py`) directly in Python for both section symbols (`monitor`, `target`, `sword`, `gift`, `flag`, `wall`, `stop`, `timer`) and Clash-matched resource icons (`gold` coin with 3D rim and `/` shine, plus tilted glossy `elixir` and `dark` droplets with black outlines), replacing cropped snip squares and monochrome Tkinter emoji glyphs without needing extra image assets in updates.

#### Changed
- Updated the **Bonus event troops** toggle (`macroribai/ui/start_dialog.py`, `main.py`) to remove `"drop leftovers"` wording (`"Turn on only during an extra troop event"`), and routed post-recording bonus troop deployment (`macroribai/bot/flow.py` `run_attack()`, `macroribai/smart_attack.py` `deploy_event_troops()`) through Smart Auto-Deploy's perimeter surround, red-zone filtering, multi-tap bursts, and retry checks instead of legacy static leftover paths.
- Simplified the **Play / Start** dialog (`macroribai/ui/start_dialog.py`) to reduce visual noise and eye strain:
  - Replaced nested bordered cards, uppercase section captions, and redundant resource text headers with calm borderless `#f4f6f9` panels on a clean white card and the crisp generated section symbols (`Background mode`, `Target loot`, `Attack`, `Bonus event troops`, `End battle at`, `Upgrade walls`, `Stop at my loot`, `Auto-stop timer`).
  - Fixed `Attack` dropdown spacing and centered the resource icons cleanly beside their input boxes in `Keep fighting` / `Stop at my loot`, keeping columns closely balanced (`805×441` default with column heights `321`/`300`, and `805×593` with all switches expanded).

#### Fixed
- Fixed rare sideways camera panning during ADB `zoom_out` (`macroribai/device.py`, `macroribai/bot/flow.py`):
  - Sent both pinch fingers together inside a single atomic `SYN_REPORT` packet for down, move, and up (`_pinch_down()`, `_pinch_move()`, `_pinch_up()` under `_touch_lock`) along with `ABS_MT_PRESSURE` and `BTN_TOOL_FINGER`, preventing any delay or scheduling jitter between slot `0` and slot `1` from being read as a 1-finger right drag.
  - Updated `pinch()` span (`0.30` -> `0.06`), kept `release_all()` releasing slots in descending order (`1` then `0`) while clearing `BTN_TOOL_FINGER`, and added a `0.30 s` base-entry camera settle inside `zoom_enemy_base()` so the first pinch isn't swallowed during the cloud fade-in.

#### Verified
- Ran `python -m unittest discover -s tests -p "test_*.py" -v`: all 99 unit tests passed (`OK`) across all test modules after bumping `VERSION` to `1.2.1` and updating `VERSION_HISTORY`.
- Built `release/Macroribai-v1.2.1.zip` (`96 MB`) and `release/Macroribai-Update-v1.2.1.exe` (`97,690,015` bytes, SHA-256 `F803DE13815BA2EB512F5FE05B1B0D275FD82D6F93AF1EDDFE7711CDACD70CBD`) via `python tools/build_installer.py` (exit code `0`); verified `Macroribai-v1.2.1.zip` contains `VERSION=1.2.1`, `hide_snips=True`, `active_attack="⚡ Smart Auto Deploy (4-Sides Surround)"`, `149` managed files, and `0` personal profiles/logs/presets/recordings. Live installer execution was not run in this step.
- Ran `python -m py_compile main.py macroribai/device.py macroribai/smart_attack.py macroribai/bot/flow.py macroribai/ui/start_dialog.py tests/test_flow_event.py tests/test_settings.py` and `python -m unittest tests.test_app_update tests.test_settings tests.test_updater tests.test_autostart_shutdown tests.test_flow_event tests.test_leftovers tests.test_treasure_update tests.test_os_popups -v`: all 90 unit tests passed (including `PinchTouchTests` and `deploy_event_troops` Smart Auto-Deploy event verification).

### 2026-11-16

#### Added
- Added a **Updates by version** release-history feed inside **Settings > About** (`macroribai/ui/settings.py` `_page_about()`, `macroribai/app_update.py` `VERSION_HISTORY` / `version_history()`), displaying clean per-version update notes (`v1.2.0`, `v1.1.3`, `v1.1.2`, `v1.1.0`, `v1.0.0`) with `Installed` / `Update available` status badges and merging fetched online `changelog` entries.
- Added version-aware update notes in `macroribai/app_update.py` (`Release.changelog`, `Release.notes_for()`, `parse_manifest()`, `UpdateManager._offer_download()`): when `latest.json` includes an optional `"changelog": {"X.Y.Z": "..."}` map, users skipping intermediate releases automatically see the combined changelog for every missed version above their installed `VERSION` (e.g. `v1.1.3` updating directly to `v1.2.1` sees both `v1.2.1` and `v1.2.0` notes), while staying backwards-compatible with plain `"notes"` manifests.

#### Changed
- Redesigned the **Play / Start** dialog (`macroribai/ui/start_dialog.py`) for comfort, visual balance, and beginner clarity:
  - Organized left and right columns cleanly (`SEARCH & ATTACK` + `BETWEEN ATTACKS` on the left with `Background mode (ADB)`, `Target loot` + `Attack if [Any | All]`, `Attack` + `Event / extra troops`, and `Upgrade walls`; `BATTLE & AUTO-STOP` on the right with `End battle at`, `Stop when my loot reaches`, and `Auto-stop timer`), removing the empty bottom-right gap while staying non-scrollable (`775×500` default, `775×603` with all switches expanded).
  - Replaced cramped 3-column loot strips with individual white resource mini-tiles (`icon + label` above each entry and `Max` toggle in the footer), added click/focus auto-selection on number inputs so typing overwrites `"-"` cleanly, dimmed disabled inputs (`#f1f5f9`), and clarified labels/hints (`Attack if`, `Event / extra troops`, `Auto-stop timer`, plain-language background status and wall/loot hints).
- Changed the default `active_attack` for fresh setups and new release packages (`macroribai/config.py`, `tools/build_package.py`) from `"4 valk eq"` to `"⚡ Smart Auto Deploy (4-Sides Surround)"` (`smart_attack.SMART_SURROUND`), while preserving any custom/recorded attack already saved by the user without forcing it back to Smart Auto Deploy.

#### Fixed
- Reduced delays on the `Tap!` chest screen (`macroribai/bot/flow.py`, `macroribai/ui/chathead.py`) where the bot lingered on `"Looking at the screen..."`:
  - `run_start_sequence()` now checks briefly for `tap_visible()` / `continue_visible()` right after clicking `Star Bonus` `Claim` so it claims the chest immediately instead of clicking `Attack` and stalling 10s on `Find a Match`.
  - `detect_stage()` checks fast exact snips (`find_snip_match`) before falling back to multi-scale `claim_visible()` / `continue_visible()` band scans so `treasure_tap` resolves before expensive multi-scale template scans.
  - Added friendly pill labels in `chathead.short_status()` (`"Opening chest…"`, `"Claiming chest…"`, `"Chest claimed"`, `"Claiming Star Bonus…"`) instead of keeping `"Looking at the screen…"` visible.
- Made the **Play / Start** dialog (`macroribai/ui/start_dialog.py`) and **Settings** window (`macroribai/ui/settings.py`) fit small/DPI-scaled laptop screens without scrolling in **Play**: reorganized `StartDialog` into a compact two-column layout (`End battle` + farming controls on the left, `Upgrade walls` / `Stop at loot` / `Stop after` on the right) and clamped coordinates via `clamp_window_position()` / `_fit_to_screen()` so `Start` / `Cancel` never overflow off-screen even when all options are expanded.
- Hid developer-only Floating Controller and Settings controls (`⚡` Debug Smart Auto-Deploy, `🐞` Debug leftovers, and `🔄` Restart) in packaged user builds (`hide_snips == True`) via `build_chathead_buttons()` in `main.py` and `_page_about()` in `macroribai/ui/settings.py`, removed `debug_tutorial.*` from `tools/build_package.py`, and updated the tutorial's final tip in `macroribai/ui/tutorial.py` to reference `Ctrl+Shift+T / F1` instead of the hidden `🐞` button.

#### Verified
- Ran `python -m py_compile macroribai/ui/start_dialog.py tests/test_settings.py` and `python -m unittest tests.test_app_update tests.test_settings tests.test_updater tests.test_autostart_shutdown tests.test_flow_event.SmartAttackPerimeterAndRetryTests tests.test_leftovers tests.test_treasure_update tests.test_os_popups -v`: all 80 unit tests passed and `StartDialog` measured `775×500` (normal, col heights `371`/`299`) and `775×603` (all options expanded, col heights `474`/`392`).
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

