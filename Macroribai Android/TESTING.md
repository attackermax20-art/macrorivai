# Phone test walkthrough — 0.1.1-prototype

This is a prototype for screen capture, coordinate calibration and touch playback. Automatic farming,
loot OCR, wall execution and event handling are later milestones.

1. Send `releases/Macroribai-Android-v0.1.1-prototype.apk` to the Android phone and install it through the
   normal Android installer. Open **Macroribai Android · Prototype**. Android 14+ is required.
2. Under **Setup**, choose **Enable gesture service**. Enable **Macroribai gestures** in Android's
   Accessibility settings. If Android restricts a sideloaded app's settings, review the app's information
   and use the normal system Restricted settings flow. No USB debugging/root is needed.
3. Allow notifications. Choose **Start screen capture** and approve the Android prompt.
4. Choose **Run touch accuracy test**, then **Run tap + hold + drag**. The canvas should receive the
   tap at 1, hold at 2, and drag from 3 to 4. It displays PASS only after actual MotionEvents arrive.
   Try Stop mid-drag too. Return to Setup afterward.
5. Choose **Open Clash of Clans + floating tools**. Set the game to the same landscape orientation and
   camera position you intend to use. The floating header can be dragged to move the tools.
6. Choose **Capture for editor**. Draw a rectangle around the exact playable game content using
   **Calibrate**. Then choose **Tap**, **Hold** or **Drag**, add points/paths and set durations/waits.
   **Steps** edits timing or deletes a selected step; **Undo** removes the last step. **Preview** shows
   the planned green path without sending touches to the game. Save with a meaningful attack name.
7. Open the game and floating tools again. Cycle **Attack** to choose the saved sequence. Prepare the
   game screen, then press **Play selected once** to execute it. The controls hide during replay.
   Pull down the capture notification for **Pause** or **Stop**. Pause does not resume mid-sequence.
8. Try the separate **Zoom out test** if needed. It is an explicit diagnostic pinch; it is never
   inserted automatically before a saved attack. A changed camera may need a new attack calibration.
9. On returning to Macroribai, use **Attacks** to reopen the saved preview, edit timing or export JSON.
   Use **Diagnostics → Share diagnostic text** to collect the result. Screenshot previews stay local.

Updates: the new **Updates** page reports that no source is configured until an HTTPS release feed
exists. See `UPDATES.md` for setup and the permission-based download/install flow. v0.1.0 must be
updated manually once. These instructions are for the user; no phone/update test was run for this build.

Report the phone model, Android version, whether the accuracy canvas said PASS, whether capture was
correctly aligned, and the first step that differed during replay. Do not describe this as fully tested
on other models until those devices have been checked.

If the game area/orientation changes, capture and calibrate again. If the screen locks or sharing stops,
approve a new capture session. If the phone shows no ready capture frame or Playback reports the wrong
foreground app, stop there and use the diagnostic log; repeated blind replay is not necessary.
