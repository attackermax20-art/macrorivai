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
  EstTotalKB = 350000;     // about what pip downloads in total (the wheels)
  cTeal = $B8B812;
  cGray = $808080;
  cDark = $37291F;
  cGreen = $509D2E;

var
  Running, Finished, UserCancelled: Boolean;
  StageTick: Integer;
  lblPct, lblStep, lblInfo: TNewStaticText;
  vDown, vSpeed, vLeft, vElapsed, vTotal, vDisk: TNewStaticText;
  StepLbl: array[0..3] of TNewStaticText;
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

function MakeStat(L, T: Integer; Head: String): TNewStaticText;
begin
  MakeLabel(L, T, Head, 8, False, cGray);
  Result := MakeLabel(L, T + ScaleY(14), '-', 10, True, cDark);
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
    Result := IntToStr(KB div 1024) + ' MB';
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
  W, i: Integer;
begin
  W := WizardForm.InstallingPage.ClientWidth;
  WizardForm.StatusLabel.Visible := False;
  WizardForm.FilenameLabel.Visible := False;
  WizardForm.ProgressGauge.Visible := False;
  WizardForm.PageNameLabel.Caption := 'Installing Macroribai';
  WizardForm.PageDescriptionLabel.Caption := 'Please keep this window open. You can cancel any time.';
  lblPct := MakeLabel(0, 0, '0%', 26, True, cTeal);
  lblStep := MakeLabel(ScaleX(110), ScaleY(14), 'Starting...', 10, True, cDark);
  Bar := TNewProgressBar.Create(WizardForm);
  Bar.Parent := WizardForm.InstallingPage;
  Bar.Left := 0;
  Bar.Top := ScaleY(52);
  Bar.Width := W;
  Bar.Height := ScaleY(18);
  Bar.Min := 0;
  Bar.Max := 100;
  for i := 0 to 3 do
    StepLbl[i] := MakeLabel(0, ScaleY(82) + i * ScaleY(20), '', 9, False, cGray);
  vDown := MakeStat(0, ScaleY(176), 'DOWNLOADED');
  vSpeed := MakeStat(W div 3, ScaleY(176), 'SPEED');
  vLeft := MakeStat((W div 3) * 2, ScaleY(176), 'TIME LEFT (download)');
  vElapsed := MakeStat(0, ScaleY(222), 'TIME ELAPSED');
  vTotal := MakeStat(W div 3, ScaleY(222), 'TOTAL DOWNLOAD');
  vDisk := MakeStat((W div 3) * 2, ScaleY(222), 'DISK SPACE');
  lblInfo := MakeLabel(0, ScaleY(272), '', 8, False, cGray);
end;

procedure ShowSteps(Cur: Integer; AllDone: Boolean);
var
  i: Integer;
  names: array[0..3] of String;
begin
  names[0] := 'Python';
  names[1] := 'App environment';
  names[2] := 'Download the libraries';
  names[3] := 'Install the libraries';
  for i := 0 to 3 do
  begin
    if AllDone or (i + 1 < Cur) then
    begin
      StepLbl[i].Caption := '[ OK ]   ' + names[i];
      StepLbl[i].Font.Color := cGreen;
      StepLbl[i].Font.Style := [];
    end
    else if i + 1 = Cur then
    begin
      StepLbl[i].Caption := '[  >>  ]   ' + names[i];
      StepLbl[i].Font.Color := cTeal;
      StepLbl[i].Font.Style := [fsBold];
    end
    else
    begin
      StepLbl[i].Caption := '[      ]   ' + names[i];
      StepLbl[i].Font.Color := cGray;
      StepLbl[i].Font.Style := [];
    end;
  end;
end;

procedure InstallLibraries;
var
  rc, pct, step, secs, i, t0, st3, p, doneKB, totalKB, cachedKB, dlDoneKB, lastDlKB, curKB, netKB, speedKB, leftSecs: Integer;
  app, log, done, last: String;
  L: TArrayOfString;
  prog: String;
  dn: Int64;
  inProgress: Boolean;
  FreeB, TotalB: Int64;
begin
  app := ExpandConstant('{app}');
  log := app + '\install.log';
  done := app + '\install.done';
  DeleteFile(log);
  DeleteFile(done);
  DeleteFile(app + '\install.ok');
  BuildDashboard;
  if GetSpaceOnDisk64(ExtractFileDrive(app), FreeB, TotalB) then
    vDisk.Caption := 'needs 1.3 GB  (free: ' + IntToStr(FreeB div 1073741824) + ' GB)'
  else
    vDisk.Caption := 'needs 1.3 GB';
  vTotal.Caption := 'about ' + FmtMB(EstTotalKB);
  WizardForm.CancelButton.Visible := True;
  WizardForm.CancelButton.Enabled := True;
  Running := True;
  t0 := NowSecs;
  StageTick := -1;
  st3 := -1;
  Exec(ExpandConstant('{cmd}'), '/c ""' + app + '\Setup.bat" auto > "' + log + '" 2>&1 & echo x > "' + done + '""',
    app, SW_HIDE, ewNoWait, rc);
  try
    while (not FileExists(done)) and (not UserCancelled) do
    begin
      pct := 2;
      step := 1;
      last := '';
      if ReadLog(log, L) then
      begin
        last := LastLine(L);
        if CountContaining(L, 'Python: ') > 0 then
        begin
          pct := 6;
          step := 2;
        end;
        if CountContaining(L, 'Installing the libraries') > 0 then
        begin
          step := 3;
          if st3 < 0 then
            st3 := NowSecs;
          cachedKB := 0;
          dlDoneKB := 0;
          lastDlKB := 0;
          for i := 0 to GetArrayLength(L) - 1 do
            if (Pos('metadata', L[i]) = 0) and (Pos('(', L[i]) > 0) then
            begin
              if Pos('Using cached ', L[i]) = 1 then
                cachedKB := cachedKB + WheelKB(L[i])
              else if Pos('Downloading ', L[i]) = 1 then
              begin
                dlDoneKB := dlDoneKB + lastDlKB;
                lastDlKB := WheelKB(L[i]);
              end;
            end;
          inProgress := (Pos('Progress ', last) = 1) or (Pos('Downloading ', last) = 1);
          curKB := lastDlKB;
          prog := LastStarting(L, 'Progress ');
          if inProgress and (prog <> '') then
          begin
            Delete(prog, 1, 9);
            p := Pos(' of ', prog);
            dn := StrToInt64Def(Copy(prog, 1, p - 1), 0);
            curKB := dn div 1024;
          end;
          netKB := dlDoneKB + curKB;
          doneKB := cachedKB + netKB;
          totalKB := cachedKB + dlDoneKB + lastDlKB;
          if totalKB < EstTotalKB then
            totalKB := EstTotalKB;
          pct := 12 + (doneKB * 46) div totalKB;
          if pct > 58 then
            pct := 58;
          vDown.Caption := FmtMB(doneKB) + ' of ' + FmtMB(totalKB);
          vTotal.Caption := 'about ' + FmtMB(totalKB);
          if Since(st3) >= 3 then
          begin
            speedKB := netKB div Since(st3);
            vSpeed.Caption := IntToStr(speedKB div 1024) + '.' + IntToStr((speedKB mod 1024) * 10 div 1024) + ' MB/s';
            if speedKB > 0 then
            begin
              leftSecs := (totalKB - doneKB) div speedKB;
              if leftSecs < 60 then
                vLeft.Caption := 'less than a minute'
              else
                vLeft.Caption := 'about ' + IntToStr(leftSecs div 60 + 1) + ' min';
            end;
          end;
        end;
        if CountContaining(L, 'Installing collected packages: ') > 0 then
        begin
          if StageTick < 0 then
            StageTick := NowSecs;
          step := 4;
          pct := 58 + Since(StageTick) div 5;
          if pct > 96 then
            pct := 96;
          vDown.Caption := 'all downloaded';
          vLeft.Caption := 'installing (a few minutes)';
          vSpeed.Caption := '-';
        end;
      end;
      secs := Since(t0);
      ShowSteps(step, False);
      lblPct.Caption := IntToStr(pct) + '%';
      Bar.Position := pct;
      if step = 1 then
        lblStep.Caption := 'Step 1 of 4 - Looking for Python'
      else if step = 2 then
        lblStep.Caption := 'Step 2 of 4 - Preparing the app environment'
      else if step = 3 then
        lblStep.Caption := 'Step 3 of 4 - Downloading the libraries'
      else
        lblStep.Caption := 'Step 4 of 4 - Installing (it can look stuck, it is working)';
      vElapsed.Caption := TwoDigits(secs div 60) + ':' + TwoDigits(secs mod 60) + '   (usually 10-20 min)';
      lblInfo.Caption := Copy(last, 1, 80);
      Pause;
    end;
    if UserCancelled then
      KillInstall
    else if ReadLog(log, L) and (CountContaining(L, 'SETUP_OK') > 0) then
    begin
      Bar.Position := 100;
      lblPct.Caption := '100%';
      ShowSteps(4, True);
      lblStep.Caption := 'Installed and verified';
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
