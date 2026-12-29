"""Build the one-file Windows installer/update: python tools/build_installer.py.

The resulting Macroribai-Update-vX.Y.Z.exe handles both a clean install and an
update, preserves user data, retries transient setup failures, validates the
finished environment, and creates the normal shortcuts/uninstaller.
"""
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import textwrap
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
AppName=Macrorivai
AppVersion=@VERSION@
AppPublisher=Macrorivai
DefaultDirName={localappdata}\Programs\Macrorivai
DisableProgramGroupPage=yes
DisableDirPage=no
UsePreviousAppDir=yes
DirExistsWarning=no
PrivilegesRequired=lowest
OutputDir=@OUT@
OutputBaseFilename=Macrorivai-Update-v@VERSION@
SetupIconFile=@STAGE@\Macrorivai\macroribai\assets\macrorivai.ico
UninstallDisplayIcon={app}\macroribai\assets\macrorivai.ico
WizardImageFile=@STAGE@\wizard_large.bmp
WizardSmallImageFile=@STAGE@\wizard_small.bmp
Compression=lzma2
WizardStyle=modern dark hidebevels
WizardBackColor=#0E1118
WizardImageBackColor=#0E1118
WizardSmallImageBackColor=#0E1118
ExtraDiskSpaceRequired=1400000000
CreateUninstallRegKey=not IsTestMode
Uninstallable=not IsTestMode

[Messages]
WelcomeLabel1=Install or update Macrorivai
WelcomeLabel2=This single file installs Macrorivai on a new PC or safely updates an existing copy.%n%nYour settings, presets, attacks, recordings and logs are kept.%n%nBefore you continue:%n  - LDPlayer 9 is installed%n  - You have internet (up to about 1 GB on a new PC)%n  - A new install can take 10-20 minutes%n%nTemporary download/setup errors are retried automatically.

[Files]
Source: "@STAGE@\folder_icon.bmp"; Flags: dontcopy
Source: "@STAGE@\Macrorivai\*"; DestDir: "{app}"; Excludes: "macroribai_settings.json,attacks\*"; Flags: recursesubdirs createallsubdirs ignoreversion
; the settings are written once: an update over an old install never replaces what the user set
Source: "@STAGE@\Macrorivai\macroribai_settings.json"; DestDir: "{app}"; Flags: onlyifdoesntexist
; recorded attacks are personal data; provide defaults only when the corresponding files do not exist
Source: "@STAGE@\Macrorivai\attacks\*"; DestDir: "{app}\attacks"; Flags: recursesubdirs createallsubdirs onlyifdoesntexist

[Icons]
Name: "{autodesktop}\Macrorivai"; Filename: "{app}\venv\Scripts\pythonw.exe"; Parameters: "main.py"; WorkingDir: "{app}"; IconFilename: "{app}\macroribai\assets\macrorivai.ico"; Check: WantDesktopIcon
Name: "{autoprograms}\Macrorivai"; Filename: "{app}\venv\Scripts\pythonw.exe"; Parameters: "main.py"; WorkingDir: "{app}"; IconFilename: "{app}\macroribai\assets\macrorivai.ico"; Check: WantStartMenu
Name: "{autoprograms}\Macrorivai - Guide"; Filename: "{app}\docs\GUIDE.md"; Check: WantStartMenu

[Run]
Filename: "{app}\venv\Scripts\pythonw.exe"; Parameters: "main.py"; WorkingDir: "{app}"; Description: "Start Macrorivai now"; Flags: postinstall nowait skipifsilent; Check: AppReady

[InstallDelete]
Type: files; Name: "{autodesktop}\Macroribai.lnk"; Check: not IsTestMode
Type: files; Name: "{autoprograms}\Macroribai.lnk"; Check: not IsTestMode
Type: files; Name: "{autoprograms}\Macroribai - Guide.lnk"; Check: not IsTestMode

[UninstallDelete]
Type: filesandordirs; Name: "{app}\venv"
Type: filesandordirs; Name: "{app}\macroribai\__pycache__"
Type: filesandordirs; Name: "{app}\__pycache__"
Type: files; Name: "{app}\install.log"
Type: files; Name: "{app}\install.done"
Type: files; Name: "{app}\install.ok"

[Code]
const
  // Inno Setup TColor uses $BBGGRR byte order
  cTeal = $C2C414;
  cMuted = $B09D8B;
  cText = $F4F0E8;
  cSuccess = $9CE75E;
  cCardBg = $1D1510;
  cBorder = $3B2D22;

var
  Running, Finished, UserCancelled, DashBuilt, IsUpFlow: Boolean;
  StageTick, StartSecs, BestPct: Integer;
  lblStatus, lblFile, lblPct: TNewStaticText;
  lblDownKey, lblDownVal, lblSpeedKey, lblSpeedVal, lblLeftKey, lblLeftVal, lblElapsedKey, lblElapsedVal: TNewStaticText;
  lblNotesTitle, lblNotesBody, lblPreserveNote: TNewStaticText;
  imgCardBg, imgCardAccent: TBitmapImage;
  chkDesktop, chkStartMenu, chkLaunch: TNewCheckBox;
  lblDirOptsTitle: TNewStaticText;
  Bar: TNewProgressBar;

function IsTestMode: Boolean;
begin
  Result := ExpandConstant('{param:TESTMODE|0}') = '1';
end;

function WantDesktopIcon: Boolean;
begin
  Result := (not IsTestMode) and ((chkDesktop = nil) or chkDesktop.Checked);
end;

function WantStartMenu: Boolean;
begin
  Result := (not IsTestMode) and ((chkStartMenu = nil) or chkStartMenu.Checked);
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

function IsExistingInstall: Boolean;
var
  Dir: String;
begin
  Dir := WizardDirValue;
  Result := FileExists(Dir + '\VERSION') or FileExists(Dir + '\venv\Scripts\python.exe');
end;

function IsUpdateMode: Boolean;
begin
  Result := (ExpandConstant('{param:UPDATE|0}') = '1') or IsExistingInstall;
end;

function ShouldSkipPage(PageID: Integer): Boolean;
begin
  Result := False;
  if IsUpdateMode and ((PageID = wpSelectDir) or (PageID = wpSelectTasks)) then
    Result := True;
end;

function InitializeSetup: Boolean;
begin
  Result := True;
  if not (FileExists('C:\LDPlayer\LDPlayer9\adb.exe') or FileExists('C:\Program Files\LDPlayer\LDPlayer9\adb.exe') or
          FileExists('C:\Program Files (x86)\LDPlayer\LDPlayer9\adb.exe') or FileExists('D:\LDPlayer\LDPlayer9\adb.exe') or
          FileExists('E:\LDPlayer\LDPlayer9\adb.exe')) then
    Result := MsgBox('LDPlayer 9 was not found on this PC.' + #13#10 + #13#10 +
      'Macrorivai needs LDPlayer 9 with Clash of Clans. You can install LDPlayer later (ldplayer.net), ' +
      'or it may be in another folder.' + #13#10 + #13#10 + 'Continue installing Macrorivai?', mbConfirmation, MB_YESNO) = IDYES;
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
  appEsc: String;
begin
  appEsc := ExpandConstant('{app}');
  StringChangeEx(appEsc, #39, #39 + #39, True);
  Exec('powershell.exe', '-NoProfile -WindowStyle Hidden -Command "$app = ' + #39 + appEsc + #39 + '; ' +
    'Get-CimInstance Win32_Process | Where-Object { ' +
    '$_.Name -in @(''python.exe'',''pythonw.exe'') -and $_.ProcessId -ne $PID -and ' +
    '(($_.ExecutablePath -and $_.ExecutablePath.StartsWith($app, [System.StringComparison]::OrdinalIgnoreCase)) -or ' +
    '($_.CommandLine -and $_.CommandLine.IndexOf($app, [System.StringComparison]::OrdinalIgnoreCase) -ge 0)) ' +
    '} | ForEach-Object { Stop-Process -Id $_.ProcessId -Force }"',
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

procedure PaintBox(Img: TBitmapImage; FillCol, BorderCol: TColor);
var
  R: TRect;
begin
  Img.Bitmap.Width := Img.Width;
  Img.Bitmap.Height := Img.Height;
  R.Left := 0;
  R.Top := 0;
  R.Right := Img.Width;
  R.Bottom := Img.Height;
  with Img.Bitmap.Canvas do
  begin
    Brush.Color := FillCol;
    FillRect(R);
    if BorderCol <> FillCol then
    begin
      Pen.Color := BorderCol;
      Brush.Style := bsClear;
      Rectangle(0, 0, Img.Width, Img.Height);
      Brush.Style := bsSolid;
    end;
  end;
end;

procedure SetProgress(Pct: Integer);
begin
  if Pct < BestPct then
    Pct := BestPct;
  if Pct > 100 then
    Pct := 100;
  BestPct := Pct;
  if Bar <> nil then
    Bar.Position := Pct;
  if lblPct <> nil then
    lblPct.Caption := IntToStr(Pct) + '%';
end;

procedure SetDownloadStatsVisible(ShowStats: Boolean);
begin
  if lblDownKey <> nil then lblDownKey.Visible := ShowStats;
  if lblDownVal <> nil then lblDownVal.Visible := ShowStats;
  if lblSpeedKey <> nil then lblSpeedKey.Visible := ShowStats;
  if lblSpeedVal <> nil then lblSpeedVal.Visible := ShowStats;
  if lblLeftKey <> nil then lblLeftKey.Visible := ShowStats;
  if lblLeftVal <> nil then lblLeftVal.Visible := ShowStats;
end;

procedure BuildDashboard;
var
  W, Col1, Col2, RowY, SpacingY, CardTop, CardH: Integer;
begin
  W := WizardForm.InstallingPage.ClientWidth;
  WizardForm.StatusLabel.Visible := False;
  WizardForm.FilenameLabel.Visible := False;
  WizardForm.ProgressGauge.Visible := False;

  IsUpFlow := IsUpdateMode;
  if IsUpFlow then
  begin
    WizardForm.PageNameLabel.Caption := 'Updating Macrorivai';
    WizardForm.PageDescriptionLabel.Caption := 'Applying update v@VERSION@ and verifying your installation.';
  end
  else
  begin
    WizardForm.PageNameLabel.Caption := 'Installing Macrorivai';
    WizardForm.PageDescriptionLabel.Caption := 'Installing Macrorivai v@VERSION@ and preparing dependencies.';
  end;

  if DashBuilt then
  begin
    lblStatus.Caption := 'Checking environment...';
    lblFile.Caption := 'Starting setup verification...';
    lblPct.Font.Color := cTeal;
    SetDownloadStatsVisible(False);
    Exit;
  end;

  lblStatus := MakeLabel(0, ScaleY(4), 'Preparing files...', 9, True, cText);
  lblStatus.Width := W - ScaleX(56);
  lblFile := MakeLabel(0, ScaleY(24), 'Extracting application package...', 8, False, cMuted);
  lblFile.Width := W - ScaleX(56);

  Bar := TNewProgressBar.Create(WizardForm);
  Bar.Parent := WizardForm.InstallingPage;
  Bar.Left := 0;
  Bar.Top := ScaleY(46);
  Bar.Width := W - ScaleX(54);
  Bar.Height := ScaleY(16);
  Bar.Min := 0;
  Bar.Max := 100;
  Bar.Position := 0;

  lblPct := MakeLabel(W - ScaleX(46), ScaleY(45), '0%', 9, True, cTeal);

  Col1 := 0;
  Col2 := ScaleX(132);
  RowY := ScaleY(72);
  SpacingY := ScaleY(18);

  lblElapsedKey := MakeLabel(Col1, RowY, 'Time elapsed:', 8, False, cMuted);
  lblElapsedVal := MakeLabel(Col2, RowY, '00:00', 8, True, cText);

  lblDownKey := MakeLabel(Col1, RowY + SpacingY, 'Downloaded:', 8, False, cMuted);
  lblDownVal := MakeLabel(Col2, RowY + SpacingY, 'Preparing...', 8, True, cText);

  lblSpeedKey := MakeLabel(Col1, RowY + SpacingY * 2, 'Speed / ETA:', 8, False, cMuted);
  lblSpeedVal := MakeLabel(Col2, RowY + SpacingY * 2, 'Waiting...', 8, True, cText);

  lblLeftKey := MakeLabel(Col1, RowY + SpacingY * 3, 'Details:', 8, False, cMuted);
  lblLeftVal := MakeLabel(Col2, RowY + SpacingY * 3, 'Preparing...', 8, False, cMuted);
  SetDownloadStatsVisible(False);

  CardTop := ScaleY(144);
  CardH := WizardForm.InstallingPage.ClientHeight - CardTop - ScaleY(4);
  if CardH < ScaleY(86) then
    CardH := ScaleY(86);

  imgCardBg := TBitmapImage.Create(WizardForm);
  imgCardBg.Parent := WizardForm.InstallingPage;
  imgCardBg.Left := 0;
  imgCardBg.Top := CardTop;
  imgCardBg.Width := W;
  imgCardBg.Height := CardH;
  PaintBox(imgCardBg, cCardBg, cBorder);

  imgCardAccent := TBitmapImage.Create(WizardForm);
  imgCardAccent.Parent := WizardForm.InstallingPage;
  imgCardAccent.Left := 1;
  imgCardAccent.Top := CardTop + 1;
  imgCardAccent.Width := W - 2;
  imgCardAccent.Height := ScaleY(3);
  PaintBox(imgCardAccent, cTeal, cTeal);

  lblNotesTitle := MakeLabel(ScaleX(12), CardTop + ScaleY(11), 'WHAT''S NEW IN v@VERSION@', 8, True, cTeal);
  lblNotesBody := MakeLabel(ScaleX(12), CardTop + ScaleY(30), '@WHATS_NEW@', 8, False, cText);
  lblNotesBody.AutoSize := False;
  lblNotesBody.WordWrap := True;
  lblNotesBody.Width := W - ScaleX(24);
  lblNotesBody.Height := CardH - ScaleY(52);

  lblPreserveNote := MakeLabel(ScaleX(12), CardTop + CardH - ScaleY(20), 'Settings, presets, attacks, and access code are automatically preserved.', 7, False, cMuted);
  lblPreserveNote.Width := W - ScaleX(24);

  DashBuilt := True;
end;

procedure InstallLibraries;
var
  rc, pct, secs, i, waitTick, sampleT, elapsed: Integer;
  curKB, spinPct: Integer;
  sampleBytes, curTotalBytes, curFileDoneBytes, curFileTotalBytes, diffBytes: Int64;
  liveSpeedKB, leftSecs: Integer;
  app, log, done, last, curWheel, prog, etaTxt: String;
  L: TArrayOfString;
  p, p2: Integer;
  dn, tot: Int64;
begin
  app := ExpandConstant('{app}');
  log := app + '\install.log';
  done := app + '\install.done';
  DeleteFile(log);
  DeleteFile(done);
  DeleteFile(app + '\install.ok');
  BuildDashboard;

  WizardForm.CancelButton.Visible := True;
  WizardForm.CancelButton.Enabled := True;
  Running := True;
  if StartSecs <= 0 then
    StartSecs := NowSecs;
  waitTick := NowSecs;
  sampleT := waitTick;
  sampleBytes := 0;
  liveSpeedKB := 0;
  StageTick := -1;
  SetProgress(26);

  Exec(ExpandConstant('{cmd}'), '/c ""' + app + '\Setup.bat" auto > "' + log + '" 2>&1 & echo x > "' + done + '""',
    app, SW_HIDE, ewNoWait, rc);
  try
    while (not FileExists(done)) and (not UserCancelled) do
    begin
      spinPct := Since(waitTick);
      if spinPct > 6 then
        spinPct := 6;
      pct := 26 + spinPct;
      last := '';
      curWheel := '';
      curFileDoneBytes := 0;
      curFileTotalBytes := 0;

      if ReadLog(log, L) then
      begin
        last := LastLine(L);

        // Stage 1: Python detection
        lblStatus.Caption := 'Checking Python 3.10 runtime...';
        lblFile.Caption := 'Locating Python environment';
        pct := 34 + (Since(waitTick) mod 5);
        if pct > 38 then
          pct := 38;

        // Stage 2: Environment setup
        if CountContaining(L, 'Python: ') > 0 then
        begin
          if IsUpFlow then
            lblStatus.Caption := 'Checking application environment...'
          else
            lblStatus.Caption := 'Preparing virtual environment...';
          lblFile.Caption := 'Validating isolated Python workspace';
          pct := 44;
        end;

        // Stage 3: Libraries / Pip
        if (CountContaining(L, 'Installing the libraries') > 0) or
           (CountContaining(L, 'Installing from the bundled offline') > 0) then
        begin
          if StageTick < 0 then
            StageTick := NowSecs;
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
          if curTotalBytes < sampleBytes then
          begin
            sampleBytes := curTotalBytes;
            sampleT := NowSecs;
          end
          else if elapsed >= 1 then
          begin
            diffBytes := curTotalBytes - sampleBytes;
            if diffBytes > 0 then
            begin
              liveSpeedKB := (diffBytes div elapsed) div 1024;
              sampleBytes := curTotalBytes;
              sampleT := NowSecs;
            end
            else if elapsed >= 4 then
            begin
              liveSpeedKB := 0;
              sampleT := NowSecs;
            end;
          end;

          if curWheel <> '' then
          begin
            SetDownloadStatsVisible(True);
            lblStatus.Caption := 'Downloading packages...';
            lblFile.Caption := curWheel;
            if curFileTotalBytes > 0 then
              lblDownVal.Caption := FmtMB(curFileDoneBytes div 1024) + ' of ' + FmtMB(curFileTotalBytes div 1024)
            else
              lblDownVal.Caption := 'Connecting...';

            if (liveSpeedKB > 0) and (curFileTotalBytes > curFileDoneBytes) then
            begin
              leftSecs := ((curFileTotalBytes - curFileDoneBytes) div 1024) div liveSpeedKB;
              etaTxt := FormatTime(leftSecs) + ' left';
            end
            else if (curFileTotalBytes > 0) and (curFileDoneBytes >= curFileTotalBytes) then
              etaTxt := 'Finishing package'
            else
              etaTxt := 'Calculating ETA';

            if liveSpeedKB > 0 then
              lblSpeedVal.Caption := FormatSpeed(liveSpeedKB) + ' · ' + etaTxt
            else
              lblSpeedVal.Caption := etaTxt;

            lblLeftVal.Caption := 'First-time runtime download';

            if curFileTotalBytes > 0 then
            begin
              pct := 48 + Integer((curFileDoneBytes * 34) div curFileTotalBytes);
              if pct > 82 then
                pct := 82;
            end
            else
              pct := 50;
          end
          else if CountContaining(L, 'Requirement already satisfied') > 3 then
          begin
            SetDownloadStatsVisible(False);
            lblStatus.Caption := 'Verifying installed components...';
            lblFile.Caption := 'Checking updated libraries';
            pct := 74 + (Since(StageTick) * 2);
            if pct > 88 then
              pct := 88;
          end
          else
          begin
            SetDownloadStatsVisible(False);
            if IsUpFlow then
            begin
              lblStatus.Caption := 'Checking installed modules...';
              lblFile.Caption := 'Verifying local dependencies (fast check)';
            end
            else
            begin
              lblStatus.Caption := 'Checking dependencies...';
              lblFile.Caption := 'Resolving required packages';
            end;
            pct := 48 + (Since(StageTick) * 2);
            if pct > 68 then
              pct := 68;
          end;
        end;

        // Stage 4: Installing packages
        if CountContaining(L, 'Installing collected packages: ') > 0 then
        begin
          SetDownloadStatsVisible(False);
          if StageTick < 0 then
            StageTick := NowSecs;
          lblStatus.Caption := 'Installing packages into Macrorivai...';
          lblFile.Caption := 'Configuring runtime modules (may take 1-2 minutes)';
          pct := 84 + (Since(StageTick) mod 10);
          if pct > 94 then
            pct := 94;
        end;

        // Stage 5: Validation
        if CountContaining(L, 'Checking the install ...') > 0 then
        begin
          SetDownloadStatsVisible(False);
          lblStatus.Caption := 'Finalizing & verifying Macrorivai...';
          lblFile.Caption := 'Checking OpenCV, PyTorch, and UI modules';
          pct := 96;
        end;
      end;

      secs := Since(StartSecs);
      SetProgress(pct);
      lblElapsedVal.Caption := FormatElapsed(secs);
      Pause;
    end;

    if UserCancelled then
      KillInstall
    else if ReadLog(log, L) and (CountContaining(L, 'SETUP_OK') > 0) then
    begin
      SetDownloadStatsVisible(False);
      SetProgress(100);
      lblPct.Font.Color := cSuccess;
      if IsUpFlow then
        lblStatus.Caption := 'Update completed and verified!'
      else
        lblStatus.Caption := 'Installation completed and verified!';
      lblFile.Caption := 'Macrorivai v@VERSION@ is ready to launch';
      SaveStringToFile(app + '\install.ok', 'Macrorivai @VERSION@ verified', False);
      Finished := True;
    end;
  finally
    Running := False;
  end;
  if (not UserCancelled) and (not Finished) then
  begin
    if MsgBox('Macrorivai tried the setup three times, but validation still failed.' + #13#10 + #13#10 +
      'Last message: ' + LastLine(L) + #13#10 + #13#10 +
      'Check your internet connection or temporarily allow Macrorivai in antivirus, then click Retry.' + #13#10 +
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
    if MsgBox('Stop library setup now? You can re-run this installer later to finish.', mbConfirmation, MB_YESNO) = IDYES then
    begin
      UserCancelled := True;
      Cancel := True;
    end;
  end;
end;

function NextButtonClick(CurPageID: Integer): Boolean;
var
  selDir, pf32, pf64: String;
begin
  Result := True;
  if CurPageID = wpSelectDir then
  begin
    selDir := Lowercase(WizardDirValue);
    pf32 := Lowercase(ExpandConstant('{pf32}'));
    pf64 := Lowercase(ExpandConstant('{pf64}'));
    if ((pf32 <> '') and (Pos(pf32, selDir) = 1)) or ((pf64 <> '') and (Pos(pf64, selDir) = 1)) then
    begin
      MsgBox('Macrorivai stores settings, profiles, and logs in its install folder, so it cannot run cleanly inside Program Files without Admin permissions.' + #13#10 + #13#10 +
        'Please choose a writable folder such as ' + ExpandConstant('{localappdata}\Programs\Macrorivai') + '.', mbError, MB_OK);
      Result := False;
    end;
  end;
end;

procedure InitializeWizard;
var
  TopY, LeftX, W: Integer;
begin
  ExtractTemporaryFile('folder_icon.bmp');
  WizardForm.SelectDirBitmapImage.Stretch := True;
  WizardForm.SelectDirBitmapImage.Bitmap.LoadFromFile(ExpandConstant('{tmp}\folder_icon.bmp'));

  LeftX := WizardForm.DirEdit.Left;
  W := WizardForm.SelectDirPage.ClientWidth - LeftX;
  TopY := WizardForm.DirEdit.Top + WizardForm.DirEdit.Height + ScaleY(22);

  lblDirOptsTitle := TNewStaticText.Create(WizardForm);
  lblDirOptsTitle.Parent := WizardForm.SelectDirPage;
  lblDirOptsTitle.Left := LeftX;
  lblDirOptsTitle.Top := TopY;
  lblDirOptsTitle.Caption := 'Setup Options';
  lblDirOptsTitle.Font.Size := 8;
  lblDirOptsTitle.Font.Style := [fsBold];
  lblDirOptsTitle.Font.Color := cTeal;

  chkDesktop := TNewCheckBox.Create(WizardForm);
  chkDesktop.Parent := WizardForm.SelectDirPage;
  chkDesktop.Left := LeftX;
  chkDesktop.Top := TopY + ScaleY(22);
  chkDesktop.Width := W;
  chkDesktop.Height := ScaleY(20);
  chkDesktop.Caption := 'Create a Desktop shortcut';
  chkDesktop.Checked := True;

  chkStartMenu := TNewCheckBox.Create(WizardForm);
  chkStartMenu.Parent := WizardForm.SelectDirPage;
  chkStartMenu.Left := LeftX;
  chkStartMenu.Top := TopY + ScaleY(46);
  chkStartMenu.Width := W;
  chkStartMenu.Height := ScaleY(20);
  chkStartMenu.Caption := 'Create a Start menu shortcut';
  chkStartMenu.Checked := True;

  chkLaunch := TNewCheckBox.Create(WizardForm);
  chkLaunch.Parent := WizardForm.SelectDirPage;
  chkLaunch.Left := LeftX;
  chkLaunch.Top := TopY + ScaleY(70);
  chkLaunch.Width := W;
  chkLaunch.Height := ScaleY(20);
  chkLaunch.Caption := 'Launch Macrorivai after install';
  chkLaunch.Checked := True;
end;

procedure CurPageChanged(CurPageID: Integer);
begin
  if CurPageID = wpInstalling then
  begin
    StartSecs := NowSecs;
    BestPct := 1;
    BuildDashboard;
    SetProgress(1);
  end
  else if CurPageID = wpFinished then
  begin
    if (WizardForm.RunList.Items.Count > 0) and (chkLaunch <> nil) then
      WizardForm.RunList.Checked[0] := chkLaunch.Checked;
  end;
end;

procedure CurInstallProgressChanged(CurProgress, MaxProgress: Integer);
var
  pct: Integer;
begin
  if not DashBuilt then
    BuildDashboard;
  if MaxProgress > 0 then
    pct := 1 + Integer((Int64(CurProgress) * 24) div Int64(MaxProgress))
  else
    pct := 12;
  if pct > 25 then
    pct := 25;
  SetProgress(pct);
  lblStatus.Caption := 'Extracting Macrorivai files...';
  if WizardForm.FilenameLabel.Caption <> '' then
    lblFile.Caption := ExtractFileName(WizardForm.FilenameLabel.Caption);
  lblElapsedVal.Caption := FormatElapsed(Since(StartSecs));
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


def load_whats_new(version: str) -> str:
    """Return concise release notes for the What's New card, safe for Pascal string literals."""
    from macroribai.app_update import VERSION_HISTORY

    raw = next((notes for ver, _date, notes in VERSION_HISTORY if ver == version), "")
    latest_path = os.path.join(ROOT, "release", "latest.json")
    if os.path.exists(latest_path):
        try:
            with open(latest_path, encoding="utf-8") as f:
                data = json.load(f)
            raw = str((data.get("changelog") or {}).get(version) or raw or data.get("notes") or "")
        except (OSError, ValueError, TypeError):
            pass
    if not raw.strip():
        raw = "• Smart Auto-Deploy, fast Loot OCR & Wall Upgrades, and dark obsidian Winged Shield UI.\n• Improved reliability, auto-recovery, and seamless updates."
    lines = []
    for item in raw.replace("\r\n", "\n").split("\n"):
        cleaned = re.sub(r"^\s*[•\-*]\s*", "", item).strip()
        if cleaned:
            wrapped = textwrap.wrap(cleaned, width=64, break_on_hyphens=False)
            if wrapped:
                lines.append("- " + wrapped[0])
                lines.extend("  " + w for w in wrapped[1:])
    text = "\n".join(lines[:4]) if lines else "- Updated Macrorivai runtime and improvements."
    # Escape single quotes for Pascal literals and ampersands for Win32 static text mnemonics
    escaped = text.replace("'", "''").replace("&", "&&")
    return "' + #13#10 + '".join(escaped.split("\n"))


def make_images(stage):
    """Wizard pictures: dark obsidian-slate side panel & matching dark header crest."""
    logo = Image.open(os.path.join(ROOT, "macroribai", "assets", "logo_round.png")).convert("RGBA")
    w, h = 164, 314
    top_col, bot_col = (14, 17, 24), (24, 31, 44)
    big = Image.new("RGB", (w, h), top_col)
    px = big.load()
    for y in range(h):
        k = y / (h - 1)
        c = tuple(int(top_col[i] + (bot_col[i] - top_col[i]) * k) for i in range(3))
        for x in range(w):
            px[x, y] = c
    emblem = logo.resize((112, 112), Image.LANCZOS)
    big.paste(emblem, ((w - 112) // 2, 62), emblem)
    d = ImageDraw.Draw(big)
    f = ImageFont.truetype(r"C:\Windows\Fonts\segoeuib.ttf", 22)
    f2 = ImageFont.truetype(r"C:\Windows\Fonts\segoeui.ttf", 12)
    d.text((w / 2, 200), "Macrorivai", font=f, fill="white", anchor="mm")
    d.text((w / 2, 226), "Auto Farm · Smart Deploy", font=f2, fill=(148, 163, 184), anchor="mm")
    d.rectangle([(34, 248), (w - 34, 250)], fill=(20, 196, 194))
    big.save(os.path.join(stage, "wizard_large.bmp"))
    small = Image.new("RGB", (55, 55), top_col)
    s = logo.resize((48, 48), Image.LANCZOS)
    small.paste(s, (3, 3), s)
    small.save(os.path.join(stage, "wizard_small.bmp"))

    # Monochrome cyan/teal folder icon (4x supersampled -> 32x32) replacing Win98 yellow icon
    f_size = 128
    fld = Image.new("RGB", (f_size, f_size), top_col)
    fd = ImageDraw.Draw(fld)
    # Back tab & upper body
    fd.rounded_rectangle([(12, 26), (56, 54)], radius=8, fill=(20, 184, 184))
    fd.rounded_rectangle([(12, 36), (116, 102)], radius=12, fill=(18, 148, 152))
    # Front slate folder flap with crisp cyan border and top highlight
    fd.rounded_rectangle([(12, 46), (116, 104)], radius=12, fill=(26, 35, 50), outline=(34, 211, 211), width=5)
    fd.line([(26, 62), (102, 62)], fill=(226, 232, 240), width=4)
    fld_small = fld.resize((32, 32), Image.LANCZOS)
    fld_small.save(os.path.join(stage, "folder_icon.bmp"))


def format_iss(template: str, *, version: str, stage: str, out_dir: str) -> str:
    """Substitute installer template placeholders including What's New notes."""
    return (
        template
        .replace("@VERSION@", version)
        .replace("@STAGE@", stage)
        .replace("@OUT@", out_dir)
        .replace("@WHATS_NEW@", load_whats_new(version))
    )


def main():
    if not ISCC:
        raise SystemExit("Inno Setup 6 not found. Install it:  winget install JRSoftware.InnoSetup")
    build_package.main(sys.argv[1:])
    stage = tempfile.mkdtemp(prefix="mr_stage_")
    try:
        with zipfile.ZipFile(build_package.OUT) as z:
            z.extractall(stage)
        make_images(stage)
        out = build_package.RELEASE
        iss = os.path.join(stage, "macrorivai.iss")
        text = format_iss(ISS, version=build_package.VERSION, stage=stage, out_dir=out)
        with open(iss, "w", encoding="utf-8-sig") as f:
            f.write(text)
        r = subprocess.run([ISCC, "/Q", iss], capture_output=True, text=True)
        if r.returncode:
            raise SystemExit((r.stdout + r.stderr)[-1500:])
        print(os.path.join(out, f"Macrorivai-Update-v{build_package.VERSION}.exe"))
        shutil.copy(os.path.join(stage, "wizard_large.bmp"), os.path.join(tempfile.gettempdir(), "mr_wizard_large.bmp"))
    finally:
        shutil.rmtree(stage, ignore_errors=True)


if __name__ == "__main__":
    main()
