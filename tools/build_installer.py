"""Build the one-file Windows installer/update: python tools/build_installer.py.

The resulting Macroribai-Update-vX.Y.Z.exe handles both a clean install and an
update, preserves user data, retries transient setup failures, validates the
finished environment, and creates the normal shortcuts/uninstaller.
"""
import os
import shutil
import subprocess
import sys
import tempfile
import zipfile

from PIL import Image, ImageDraw, ImageFont

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "tools"))
import build_package  # noqa: E402

ISCC = next((p for p in (os.path.expandvars(r"%LOCALAPPDATA%\Programs\Inno Setup 6\ISCC.exe"),
                         r"C:\Program Files (x86)\Inno Setup 6\ISCC.exe", r"C:\Program Files\Inno Setup 6\ISCC.exe")
             if os.path.exists(p)), None)
TEAL, TEAL_DARK = (18, 184, 184), (9, 110, 112)

ISS = r'''[Setup]
AppId={{6F1D2B5A-7C3E-4E0B-9B8A-3A9D5C2E1F10}
AppName=Macroribai
AppVersion=@VERSION@
AppPublisher=Macroribai
DefaultDirName={localappdata}\Programs\Macroribai
DisableProgramGroupPage=yes
DisableDirPage=no
UsePreviousAppDir=yes
DirExistsWarning=no
PrivilegesRequired=lowest
OutputDir=@OUT@
OutputBaseFilename=Macroribai-Update-v@VERSION@
SetupIconFile=@STAGE@\Macroribai\macroribai\assets\macroribai.ico
UninstallDisplayIcon={app}\macroribai\assets\macroribai.ico
WizardImageFile=@STAGE@\wizard_large.bmp
WizardSmallImageFile=@STAGE@\wizard_small.bmp
Compression=lzma2
WizardStyle=modern
ExtraDiskSpaceRequired=1400000000
CreateUninstallRegKey=not IsTestMode
Uninstallable=not IsTestMode

[Messages]
WelcomeLabel1=Install or update Macroribai
WelcomeLabel2=This single file installs Macroribai on a new PC or safely updates an existing copy.%n%nYour settings, presets, attacks, recordings and logs are kept.%n%nBefore you continue:%n  - LDPlayer 9 is installed%n  - You have internet (up to about 1 GB on a new PC)%n  - A new install can take 10-20 minutes%n%nTemporary download/setup errors are retried automatically.

[Tasks]
Name: "desktopicon"; Description: "Create a &Desktop shortcut"; GroupDescription: "Shortcuts:"
Name: "startmenu"; Description: "Create a &Start menu shortcut"; GroupDescription: "Shortcuts:"

[Files]
Source: "@STAGE@\Macroribai\*"; DestDir: "{app}"; Excludes: "macroribai_settings.json,attacks\*"; Flags: recursesubdirs createallsubdirs ignoreversion
; the settings are written once: an update over an old install never replaces what the user set
Source: "@STAGE@\Macroribai\macroribai_settings.json"; DestDir: "{app}"; Flags: onlyifdoesntexist
; recorded attacks are personal data; provide defaults only when the corresponding files do not exist
Source: "@STAGE@\Macroribai\attacks\*"; DestDir: "{app}\attacks"; Flags: recursesubdirs createallsubdirs onlyifdoesntexist

[Icons]
Name: "{autodesktop}\Macroribai"; Tasks: desktopicon; Filename: "{app}\venv\Scripts\pythonw.exe"; Parameters: "main.py"; WorkingDir: "{app}"; IconFilename: "{app}\macroribai\assets\macroribai.ico"; Check: not IsTestMode
Name: "{autoprograms}\Macroribai"; Tasks: startmenu; Filename: "{app}\venv\Scripts\pythonw.exe"; Parameters: "main.py"; WorkingDir: "{app}"; IconFilename: "{app}\macroribai\assets\macroribai.ico"; Check: not IsTestMode
Name: "{autoprograms}\Macroribai - Guide"; Tasks: startmenu; Filename: "{app}\docs\GUIDE.md"; Check: not IsTestMode

[Run]
Filename: "{app}\venv\Scripts\pythonw.exe"; Parameters: "main.py"; WorkingDir: "{app}"; Description: "Start Macroribai now"; Flags: postinstall nowait skipifsilent; Check: AppReady

[UninstallDelete]
Type: filesandordirs; Name: "{app}\venv"
Type: filesandordirs; Name: "{app}\macroribai\__pycache__"
Type: filesandordirs; Name: "{app}\__pycache__"
Type: files; Name: "{app}\install.log"
Type: files; Name: "{app}\install.done"
Type: files; Name: "{app}\install.ok"

[Code]
const
  cTeal = $B8B812;
  cGray = $606060;
  cDark = $202020;
  cGreen = $509D2E;

var
  Running, Finished, UserCancelled: Boolean;
  StageTick: Integer;
  lblStatus, lblFile, lblPct: TNewStaticText;
  lblDownVal, lblSpeedVal, lblLeftVal, lblElapsedVal: TNewStaticText;
  Bar: TNewProgressBar;

function IsTestMode: Boolean;
begin
  Result := ExpandConstant('{param:TESTMODE|0}') = '1';
end;

function MakeLabel(L, T: Integer; Cap: String; Size: Integer; Bold: Boolean; Col: TColor): TNewStaticText;
begin
  Result := TNewStaticText.Create(WizardForm);
  Result.Parent := WizardForm.InstallingPage;
  Result.Left := L;
  Result.Top := T;
  Result.Caption := Cap;
  Result.Font.Size := Size;
  if Bold then
    Result.Font.Style := [fsBold];
  Result.Font.Color := Col;
end;

function AppReady: Boolean;
begin
  Result := FileExists(ExpandConstant('{app}\venv\Scripts\pythonw.exe')) and
    FileExists(ExpandConstant('{app}\install.ok'));
end;

function InitializeSetup: Boolean;
begin
  Result := True;
  if not (FileExists('C:\LDPlayer\LDPlayer9\adb.exe') or FileExists('C:\Program Files\LDPlayer\LDPlayer9\adb.exe') or
          FileExists('C:\Program Files (x86)\LDPlayer\LDPlayer9\adb.exe') or FileExists('D:\LDPlayer\LDPlayer9\adb.exe') or
          FileExists('E:\LDPlayer\LDPlayer9\adb.exe')) then
    Result := MsgBox('LDPlayer 9 was not found on this PC.' + #13#10 + #13#10 +
      'Macroribai needs LDPlayer 9 with Clash of Clans. You can install LDPlayer later (ldplayer.net), ' +
      'or it may be in another folder.' + #13#10 + #13#10 + 'Continue installing Macroribai?', mbConfirmation, MB_YESNO) = IDYES;
end;

function ReadLog(const F: String; var L: TArrayOfString): Boolean;
begin
  Result := LoadStringsFromFile(F, L);
end;

function LastLine(const L: TArrayOfString): String;
var
  i: Integer;
begin
  Result := '';
  for i := GetArrayLength(L) - 1 downto 0 do
    if Trim(L[i]) <> '' then
    begin
      Result := Trim(L[i]);
      Exit;
    end;
end;

function LastStarting(const L: TArrayOfString; const S: String): String;
var
  i: Integer;
begin
  Result := '';
  for i := GetArrayLength(L) - 1 downto 0 do
    if Pos(S, L[i]) = 1 then
    begin
      Result := L[i];
      Exit;
    end;
end;

function CountContaining(const L: TArrayOfString; const S: String): Integer;
var
  i: Integer;
begin
  Result := 0;
  for i := 0 to GetArrayLength(L) - 1 do
    if Pos(S, L[i]) > 0 then
      Result := Result + 1;
end;

function NowSecs: Integer;
var
  T: String;
begin
  T := GetDateTimeString('hh:nn:ss', #0, ':');
  Result := StrToIntDef(Copy(T, 1, 2), 0) * 3600 + StrToIntDef(Copy(T, 4, 2), 0) * 60 + StrToIntDef(Copy(T, 7, 2), 0);
end;

function Since(T0: Integer): Integer;
begin
  Result := NowSecs - T0;
  if Result < 0 then
    Result := Result + 86400;
end;

function TwoDigits(N: Integer): String;
begin
  Result := IntToStr(N);
  if N < 10 then
    Result := '0' + Result;
end;

function ParseKB(S: String): Integer;
var
  sp, dot, fp: Integer;
  num, un: String;
begin
  Result := 0;
  sp := Pos(' ', S);
  if sp = 0 then
    Exit;
  num := Copy(S, 1, sp - 1);
  un := Lowercase(Trim(Copy(S, sp + 1, 10)));
  fp := 0;
  dot := Pos('.', num);
  if dot > 0 then
  begin
    fp := StrToIntDef(Copy(num, dot + 1, 1), 0);
    num := Copy(num, 1, dot - 1);
  end;
  if un = 'mb' then
    Result := StrToIntDef(num, 0) * 1024 + fp * 102
  else if un = 'gb' then
    Result := StrToIntDef(num, 0) * 1048576 + fp * 104858
  else
    Result := StrToIntDef(num, 0);
end;

function WheelKB(Line: String): Integer;
var
  i, a, b: Integer;
begin
  Result := 0;
  a := 0;
  b := 0;
  for i := Length(Line) downto 1 do
  begin
    if (b = 0) and (Line[i] = ')') then
      b := i;
    if (b > 0) and (Line[i] = '(') then
    begin
      a := i;
      Break;
    end;
  end;
  if (a > 0) and (b > a) then
    Result := ParseKB(Copy(Line, a + 1, b - a - 1));
end;

function FmtMB(KB: Integer): String;
begin
  if KB >= 1048576 then
    Result := IntToStr(KB div 1048576) + '.' + IntToStr((KB mod 1048576) * 10 div 1048576) + ' GB'
  else
    Result := IntToStr(KB div 1024) + '.' + IntToStr((KB mod 1024) * 10 div 1024) + ' MB';
end;

function FormatSpeed(KB: Integer): String;
begin
  if KB <= 0 then
    Result := '-'
  else if KB >= 1024 then
    Result := IntToStr(KB div 1024) + '.' + IntToStr((KB mod 1024) * 10 div 1024) + ' MB/s'
  else
    Result := IntToStr(KB) + ' KB/s';
end;

function FormatTime(Secs: Integer): String;
begin
  if Secs <= 0 then
    Result := '-'
  else if Secs < 5 then
    Result := 'a few seconds'
  else if Secs < 60 then
    Result := IntToStr(Secs) + ' seconds'
  else if Secs < 3600 then
    Result := IntToStr(Secs div 60) + ' min ' + IntToStr(Secs mod 60) + ' sec'
  else
    Result := IntToStr(Secs div 3600) + ' hr ' + IntToStr((Secs mod 3600) div 60) + ' min';
end;

function FormatElapsed(Secs: Integer): String;
begin
  Result := TwoDigits(Secs div 60) + ':' + TwoDigits(Secs mod 60);
end;

procedure KillInstall;
var
  rc: Integer;
begin
  Exec('powershell.exe', '-NoProfile -WindowStyle Hidden -Command "Get-CimInstance Win32_Process | Where-Object { ' +
    '$_.Name -in @(''python.exe'',''pythonw.exe'') -and $_.CommandLine -like ''*' + ExpandConstant('{app}') +
    '*'' -and $_.ProcessId -ne $PID } | ForEach-Object { Stop-Process -Id $_.ProcessId -Force }"',
    '', SW_HIDE, ewWaitUntilTerminated, rc);
end;

function PrepareToInstall(var NeedsRestart: Boolean): String;
begin
  { Close only a Macroribai process launched from the selected install folder.
    Other source checkouts and other Python applications are left alone. }
  KillInstall;
  Result := '';
end;

procedure Pause;
var
  rc: Integer;
begin
  // a short hidden wait that keeps the window alive (Exec processes the window messages while it waits)
  Exec(ExpandConstant('{cmd}'), '/c ping -n 1 -w 300 192.0.2.1 >nul', '', SW_HIDE, ewWaitUntilTerminated, rc);
end;

procedure BuildDashboard;
var
  W, Col1, Col2, RowY, SpacingY: Integer;
  isUp: Boolean;
begin
  W := WizardForm.InstallingPage.ClientWidth;
  WizardForm.StatusLabel.Visible := False;
  WizardForm.FilenameLabel.Visible := False;
  WizardForm.ProgressGauge.Visible := False;

  isUp := FileExists(ExpandConstant('{app}\VERSION')) or
          FileExists(ExpandConstant('{app}\venv\Scripts\python.exe'));
  if isUp then
  begin
    WizardForm.PageNameLabel.Caption := 'Updating Macroribai';
    WizardForm.PageDescriptionLabel.Caption := 'Please wait while Setup updates Macroribai on your computer.';
  end
  else
  begin
    WizardForm.PageNameLabel.Caption := 'Installing Macroribai';
    WizardForm.PageDescriptionLabel.Caption := 'Please wait while Setup installs Macroribai on your computer.';
  end;

  lblStatus := MakeLabel(0, ScaleY(8), 'Preparing...', 9, True, cDark);
  lblFile := MakeLabel(0, ScaleY(30), 'Starting background setup...', 8, False, cGray);

  Bar := TNewProgressBar.Create(WizardForm);
  Bar.Parent := WizardForm.InstallingPage;
  Bar.Left := 0;
  Bar.Top := ScaleY(54);
  Bar.Width := W - ScaleX(52);
  Bar.Height := ScaleY(20);
  Bar.Min := 0;
  Bar.Max := 100;
  Bar.Position := 0;

  lblPct := MakeLabel(W - ScaleX(46), ScaleY(56), '0%', 9, True, cTeal);

  Col1 := 0;
  Col2 := ScaleX(150);
  RowY := ScaleY(92);
  SpacingY := ScaleY(22);

  MakeLabel(Col1, RowY, 'Downloaded:', 8, False, cGray);
  lblDownVal := MakeLabel(Col2, RowY, '-', 8, True, cDark);

  MakeLabel(Col1, RowY + SpacingY, 'Transfer speed:', 8, False, cGray);
  lblSpeedVal := MakeLabel(Col2, RowY + SpacingY, '-', 8, True, cDark);

  MakeLabel(Col1, RowY + SpacingY * 2, 'Estimated time left:', 8, False, cGray);
  lblLeftVal := MakeLabel(Col2, RowY + SpacingY * 2, '-', 8, True, cDark);

  MakeLabel(Col1, RowY + SpacingY * 3, 'Time elapsed:', 8, False, cGray);
  lblElapsedVal := MakeLabel(Col2, RowY + SpacingY * 3, '00:00', 8, False, cDark);
end;

procedure InstallLibraries;
var
  rc, pct, secs, i, t0, sampleT, elapsed: Integer;
  curKB: Integer;
  sampleBytes, curTotalBytes, curFileDoneBytes, curFileTotalBytes, diffBytes: Int64;
  liveSpeedKB, leftSecs: Integer;
  app, log, done, last, curWheel, prog: String;
  L: TArrayOfString;
  p, p2: Integer;
  dn, tot: Int64;
  isUp: Boolean;
begin
  app := ExpandConstant('{app}');
  log := app + '\install.log';
  done := app + '\install.done';
  DeleteFile(log);
  DeleteFile(done);
  DeleteFile(app + '\install.ok');
  BuildDashboard;

  isUp := FileExists(app + '\VERSION') or FileExists(app + '\venv\Scripts\python.exe');

  WizardForm.CancelButton.Visible := True;
  WizardForm.CancelButton.Enabled := True;
  Running := True;
  t0 := NowSecs;
  sampleT := t0;
  sampleBytes := 0;
  liveSpeedKB := 0;
  StageTick := -1;

  Exec(ExpandConstant('{cmd}'), '/c ""' + app + '\Setup.bat" auto > "' + log + '" 2>&1 & echo x > "' + done + '""',
    app, SW_HIDE, ewNoWait, rc);
  try
    while (not FileExists(done)) and (not UserCancelled) do
    begin
      pct := 2;
      last := '';
      curWheel := '';
      curFileDoneBytes := 0;
      curFileTotalBytes := 0;

      if ReadLog(log, L) then
      begin
        last := LastLine(L);

        // Stage 1: Python detection
        if isUp then
          lblStatus.Caption := 'Updating Macroribai...'
        else
          lblStatus.Caption := 'Locating Python 3.10...';
        lblFile.Caption := 'Checking Python runtime';
        pct := 5;

        // Stage 2: Environment setup
        if CountContaining(L, 'Python: ') > 0 then
        begin
          if isUp then
            lblStatus.Caption := 'Checking application environment...'
          else
            lblStatus.Caption := 'Setting up application environment...';
          lblFile.Caption := 'Preparing virtual environment';
          pct := 15;
        end;

        // Stage 3: Libraries / Pip
        if (CountContaining(L, 'Installing the libraries') > 0) or
           (CountContaining(L, 'Installing from the bundled offline') > 0) then
        begin
          curKB := 0;
          for i := GetArrayLength(L) - 1 downto 0 do
          begin
            if (Pos('metadata', L[i]) = 0) and (Pos('Downloading ', L[i]) = 1) and (Pos('(', L[i]) > 0) then
            begin
              p2 := Pos(' (', L[i]);
              if p2 > 13 then
                curWheel := Copy(L[i], 13, p2 - 13)
              else
                curWheel := Copy(L[i], 13, Length(L[i]));
              curKB := WheelKB(L[i]);
              curFileTotalBytes := Int64(curKB) * 1024;
              Break;
            end;
          end;

          prog := LastStarting(L, 'Progress ');
          if prog <> '' then
          begin
            Delete(prog, 1, 9);
            p := Pos(' of ', prog);
            if p > 0 then
            begin
              dn := StrToInt64Def(Copy(prog, 1, p - 1), 0);
              tot := StrToInt64Def(Copy(prog, p + 4, Length(prog)), 0);
              curFileDoneBytes := dn;
              if tot > 0 then
                curFileTotalBytes := tot;
            end;
          end;

          curTotalBytes := curFileDoneBytes;

          // Rolling live speed calculation
          elapsed := NowSecs - sampleT;
          if elapsed < 0 then
            elapsed := elapsed + 86400;
          if elapsed >= 1 then
          begin
            diffBytes := curTotalBytes - sampleBytes;
            if diffBytes > 0 then
              liveSpeedKB := (diffBytes div elapsed) div 1024
            else if diffBytes = 0 then
              liveSpeedKB := 0;
            sampleBytes := curTotalBytes;
            sampleT := NowSecs;
          end;

          // Labels & Progress
          if CountContaining(L, 'Requirement already satisfied') > 3 then
          begin
            lblStatus.Caption := 'Checking dependencies (up to date)...';
            lblFile.Caption := 'Components already verified';
            lblDownVal.Caption := 'No download needed';
            lblSpeedVal.Caption := '-';
            lblLeftVal.Caption := 'Finishing update';
            pct := 70;
          end
          else if curWheel <> '' then
          begin
            lblStatus.Caption := 'Downloading libraries...';
            lblFile.Caption := curWheel;
            if curFileTotalBytes > 0 then
              lblDownVal.Caption := FmtMB(curFileDoneBytes div 1024) + ' of ' + FmtMB(curFileTotalBytes div 1024)
            else
              lblDownVal.Caption := 'Connecting...';

            lblSpeedVal.Caption := FormatSpeed(liveSpeedKB);

            if (liveSpeedKB > 0) and (curFileTotalBytes > curFileDoneBytes) then
            begin
              leftSecs := ((curFileTotalBytes - curFileDoneBytes) div 1024) div liveSpeedKB;
              lblLeftVal.Caption := FormatTime(leftSecs);
            end
            else if (curFileTotalBytes > 0) and (curFileDoneBytes >= curFileTotalBytes) then
              lblLeftVal.Caption := 'Finishing download...'
            else if liveSpeedKB > 0 then
              lblLeftVal.Caption := 'Calculating...'
            else
              lblLeftVal.Caption := '-';

            if curFileTotalBytes > 0 then
            begin
              pct := 20 + Integer((curFileDoneBytes * 55) div curFileTotalBytes);
              if pct > 75 then
                pct := 75;
            end
            else
              pct := 25;
          end
          else
          begin
            lblStatus.Caption := 'Checking libraries...';
            lblFile.Caption := 'Resolving dependencies';
            lblDownVal.Caption := '-';
            lblSpeedVal.Caption := '-';
            lblLeftVal.Caption := '-';
            pct := 25;
          end;
        end;

        // Stage 4: Installing packages
        if CountContaining(L, 'Installing collected packages: ') > 0 then
        begin
          if StageTick < 0 then
            StageTick := NowSecs;
          lblStatus.Caption := 'Installing libraries into application...';
          lblFile.Caption := 'Configuring packages (this may take 1-2 minutes)';
          lblDownVal.Caption := 'All downloaded';
          lblSpeedVal.Caption := '-';
          lblLeftVal.Caption := 'Installing...';
          pct := 78 + (Since(StageTick) mod 16);
          if pct > 94 then
            pct := 94;
        end;

        // Stage 5: Validation
        if CountContaining(L, 'Checking the install ...') > 0 then
        begin
          lblStatus.Caption := 'Validating installation...';
          lblFile.Caption := 'Checking OpenCV, PyTorch, and UI modules';
          lblDownVal.Caption := 'Completed';
          lblSpeedVal.Caption := '-';
          lblLeftVal.Caption := 'Almost done';
          pct := 96;
        end;
      end;

      secs := Since(t0);
      lblPct.Caption := IntToStr(pct) + '%';
      Bar.Position := pct;
      lblElapsedVal.Caption := FormatElapsed(secs);
      Pause;
    end;

    if UserCancelled then
      KillInstall
    else if ReadLog(log, L) and (CountContaining(L, 'SETUP_OK') > 0) then
    begin
      Bar.Position := 100;
      lblPct.Caption := '100%';
      lblStatus.Caption := 'Installation completed and verified!';
      lblFile.Caption := 'Ready to use';
      lblDownVal.Caption := 'Completed';
      lblSpeedVal.Caption := '-';
      lblLeftVal.Caption := '0 seconds';
      SaveStringToFile(app + '\install.ok', 'Macroribai @VERSION@ verified', False);
      Finished := True;
    end;
  finally
    Running := False;
  end;
  if (not UserCancelled) and (not Finished) then
  begin
    if MsgBox('Macroribai tried the installation three times, but validation still failed.' + #13#10 + #13#10 +
      'Last message: ' + LastLine(L) + #13#10 + #13#10 +
      'Check the internet connection or temporarily allow Macroribai in antivirus, then click Retry.' + #13#10 +
      'The same installer will continue using files already downloaded.', mbError, MB_RETRYCANCEL) = IDRETRY then
      InstallLibraries
    else
    begin
      UserCancelled := True;
      RaiseException('Installation was not completed or verified. No working shortcut was created.');
    end;
  end;
end;

procedure CancelButtonClick(CurPageID: Integer; var Cancel, Confirm: Boolean);
begin
  if Running then
  begin
    Confirm := False;
    Cancel := False;
    if MsgBox('Cancel the installation? What was installed so far will be removed.', mbConfirmation, MB_YESNO) = IDYES then
    begin
      UserCancelled := True;
      Cancel := True;
    end;
  end;
end;

procedure CurStepChanged(CurStep: TSetupStep);
begin
  if CurStep = ssPostInstall then
    InstallLibraries;
end;

procedure DeinitializeSetup;
begin
  if Running and not Finished then
    KillInstall;
end;
'''


def make_images(stage):
    """Wizard pictures in the app's colours: a tall teal panel with the logo, and the small logo."""
    logo = Image.open(os.path.join(ROOT, "macroribai", "assets", "logo_round.png")).convert("RGBA")
    w, h = 164, 314
    big = Image.new("RGB", (w, h), TEAL)
    px = big.load()
    for y in range(h):
        k = y / (h - 1)
        c = tuple(int(TEAL[i] + (TEAL_DARK[i] - TEAL[i]) * k) for i in range(3))
        for x in range(w):
            px[x, y] = c
    big.paste(logo.resize((112, 112), Image.LANCZOS), ((w - 112) // 2, 70), logo.resize((112, 112), Image.LANCZOS))
    d = ImageDraw.Draw(big)
    f = ImageFont.truetype(r"C:\Windows\Fonts\segoeuib.ttf", 22)
    f2 = ImageFont.truetype(r"C:\Windows\Fonts\segoeui.ttf", 12)
    d.text((w / 2, 208), "Macroribai", font=f, fill="white", anchor="mm")
    d.text((w / 2, 234), "Clash of Clans helper", font=f2, fill=(220, 245, 245), anchor="mm")
    big.save(os.path.join(stage, "wizard_large.bmp"))
    small = Image.new("RGB", (55, 55), "white")
    s = logo.resize((50, 50), Image.LANCZOS)
    small.paste(s, (2, 2), s)
    small.save(os.path.join(stage, "wizard_small.bmp"))


def main():
    if not ISCC:
        raise SystemExit("Inno Setup 6 not found. Install it:  winget install JRSoftware.InnoSetup")
    build_package.main()
    stage = tempfile.mkdtemp(prefix="mr_stage_")
    try:
        with zipfile.ZipFile(build_package.OUT) as z:
            z.extractall(stage)
        make_images(stage)
        out = build_package.RELEASE
        iss = os.path.join(stage, "macroribai.iss")
        text = ISS.replace("@VERSION@", build_package.VERSION).replace("@STAGE@", stage).replace("@OUT@", out)
        with open(iss, "w", encoding="utf-8-sig") as f:
            f.write(text)
        r = subprocess.run([ISCC, "/Q", iss], capture_output=True, text=True)
        if r.returncode:
            raise SystemExit((r.stdout + r.stderr)[-1500:])
        print(os.path.join(out, f"Macroribai-Update-v{build_package.VERSION}.exe"))
        shutil.copy(os.path.join(stage, "wizard_large.bmp"), os.path.join(tempfile.gettempdir(), "mr_wizard_large.bmp"))
    finally:
        shutil.rmtree(stage, ignore_errors=True)


if __name__ == "__main__":
    main()
