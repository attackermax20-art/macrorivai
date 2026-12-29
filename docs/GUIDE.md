# Macrorivai — Gabay sa Setup

Ang **Macrorivai** ay bot para sa Clash of Clans sa **LDPlayer 9**. Ang gabay na ito ay para sa unang beses mo.

> **Paalala:** labag sa Terms of Service ng Supercell ang paggamit ng bot. Sariling panganib mo ito, kasama ang posibilidad na ma-ban ang account. Gamitin ito sa account na kaya mong mawala.

## 1. Mga kailangan
- Windows 10 o 11 (64-bit), mga **3 GB** na bakanteng espasyo, at internet para sa Setup.
- **LDPlayer 9** (ldplayer.net) na may Clash of Clans na naka-login.
- Sa LDPlayer: **Settings > Display: 1920 × 1080, 280 dpi** (Tablet/1920x1080). Kung ibang laki, hindi makikilala ang mga button.
- Sa LDPlayer: **Settings > Other settings > ADB debugging > Open local connection** (kailangan para sa ADB mode).
- Sa laro: English ang wika.

## 2. Pag-install
**A. Installer (pinakamadali):** double-click ang **`Macrorivai-Update-vX.exe`**. Next > Install. Lalabas ang isang itim na window na nag-i-install ng Python at mga library (10–20 minuto, kailangan ng internet); huwag itong isara hanggang matapos. Pagkatapos, may **Macrorivai** na shortcut sa Desktop at Start menu. Para i-uninstall: Windows Settings > Apps > Macrorivai.
- Kapag may babala ang Windows o antivirus ("Windows protected your PC"), pindutin ang **More info > Run anyway**. False positive ito dahil hindi pirmado ang installer. Kung hinaharang ng 360/Defender ang pag-install o ang shortcut, pindutin ang **Allow**.

**B. Zip (kung ayaw ng installer):** i-extract ang `Macrorivai-vX.zip` sa folder na may maikling pangalan (halimbawa `C:\Macrorivai`), double-click ang `Setup.bat`, at pagkatapos ay buksan ang app gamit ang `Macrorivai.bat` (right-click > Send to > Desktop para sa shortcut).

## 3. Unang bukas
- Lalabas ang **bilog na logo** sa gilid ng screen. Pindutin ito para makita ang mga button: ▶ Start, ⏸ Pause, 🔍 Scan screen, ⚙ Settings, ⏻ Exit. I-drag ang logo para ilipat.
- Buksan ang LDPlayer **bago** mag-Start. Hinahanap ng app mismo ang LDPlayer sa PC mo. Kung hindi nito mahanap, makikita ito sa log; itakda ang path sa **Settings > ADB**.
- Kung ang laro mo ay wala sa **unang** LDPlayer: sa **Settings > ADB**, pindutin ang **Use for this bot** sa tamang LDPlayer (ang pangunahing bot ay gumagana sa LDPlayer na iyon pagkatapos). Awtomatiko itong pinipili sa unang bukas kung bukas ang LDPlayer na may Clash of Clans.
- Sa **Settings > ADB**, pindutin ang check; dapat nakasulat na "connected · 1920×1080".

## 4. Dalawang mode
**ADB mode (inirerekomenda, naka-ON sa simula).** Nakikita at napipindot ng bot ang laro sa pamamagitan ng ADB. Puwedeng natatakpan o naka-minimize ang LDPlayer, at hindi nito ginagalaw ang mouse mo. Hindi na kailangan ng "Detect".

**Screen mode (hindi ADB).** I-OFF ang background mode sa **Settings > ADB**. Ginagamit ng bot ang screen at mouse, kaya dapat **nakikita ang LDPlayer** at hindi gagalawin ang mouse. Kailangan ang isang hakbang: sa **Settings > Game Screen** pindutin ang **Detect** habang bukas ang laro sa home (ulitin kapag ginalaw o pinalitan mo ang laki ng LDPlayer window).

## 5. Ang attack mo (mahalaga)
May kasamang attack na `4 valk eq`, pero **gawa ito sa army at base ng gumawa**. Malamang hindi ito babagay sa iyo.
1. Sa **Settings > Attacks**, gumawa ng bagong folder at pindutin ang **Record**.
2. Gawin ang attack nang normal sa laro (mga pindot at hold sa troop bar at sa mapa). Tapusin ang recording.
3. Piliin ito sa Start window sa **Attack**. Puwedeng maraming recording sa isang folder; random ang pipiliin.

## 6. Start window
Pindutin ang ▶ at lalabas ang Start window:
- **Gold / Elixir / Dark Elixir** — pinakamababang loot para umatake. **Attack when: Any/All** (isa o lahat ng minimum).
- **End battle at** — porsyento ng pagsira kung kailan susuko. May "Keep fighting if the base has" kung gusto mong ipagpatuloy ang mayamang base.
- **Upgrade walls** — kapag sapat ang loot mo, ia-upgrade ang walls.
- **Stop when my loot reaches** — titigil kapag naabot ang halaga. Lagyan ng check ang **Max** para sa "puno na ang storage"; magiging `-` ang kahon.
- **Stop after … hours** — time limit. May dalawang opsyon sa loob: patayin ang PC kapag tapos na (hindi kapag error), o patayin ang PC kapag may error (ise-save muna ang video).
- **Presets** (itaas na kanan) — mag-save ng set ng mga setting para sa bawat account (halimbawa "Main", "Account 2") at piliin ulit mamaya. Ang **Start ay nagse-save** din ng binago mo sa napiling preset.

## 7. Mas maraming LDPlayer
Buksan ang LDPlayer, tapos **Settings > ADB > More LDPlayers at the same time > Open bot**. Bawat LDPlayer ay may sariling bot, setting, log, at video.

## 8. Mga video at log
- Kapag nag-error ang bot, ise-save ang **huling 5 minuto** na video sa `recordings\emulator-XXXX\` (ang pangalan ng folder ay ang ADB ng LDPlayer). Ctrl+Shift+R = i-save ang huling 5 minuto anumang oras.
- **Settings > History**: kasaysayan ng bawat takbo at ang dahilan ng paghinto. Ang teknikal na log ay `logs\macroribai.log`.
- Hotkey: **Shift+Esc** = pilitin ang pag-stop.

## 9. Mga karaniwang problema
| Problema | Gagawin |
|---|---|
| "Screen unknown - stopped" | May screen na hindi kilala ng bot (event, popup). Buksan ang video/log; ipadala sa gumawa. Subukan ang 🔍 Scan screen. |
| "LDPlayer not connected over ADB" | I-ON ang ADB debugging sa LDPlayer (tingnan ang #1) at i-restart ang LDPlayer. |
| "Unable to attack Village" o nag-freeze ang laro | Problema sa server/connection ng laro. Pindutin ang RELOAD GAME at i-Start ulit. |
| Tumigil dahil nag-restart ang PC (Windows Update) | I-pause ang Windows Update o itakda ang Active hours. |
| Hindi nakikilala ang mga button | Siguraduhing 1920×1080 / 280 dpi at English ang laro. |
| Hinarang ng antivirus ang Setup | Idagdag ang folder sa exceptions, o pindutin ang "Run anyway". |
| Hindi mahanap ang LDPlayer | Itakda ang path sa **Settings > ADB** (ang `adb.exe` sa folder ng LDPlayer 9). |

## 10. Mga folder
`attacks\` mga attack mo · `recordings\` mga video · `logs\` mga log · `profiles\` setting ng bawat LDPlayer · `start_presets.json` ang mga preset mo.
Para mag-update: palitan ang folder na `macroribai\` at `main.py` ng galing sa bagong zip; **huwag galawin** ang iba pang folder at ang `macroribai_settings.json`.
