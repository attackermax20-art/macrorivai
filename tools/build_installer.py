"""Build the Windows installer:  python tools/build_installer.py   (needs Inno Setup 6: winget install JRSoftware.InnoSetup)
Puts Macroribai-Setup-vX.Y.Z.exe on the Desktop: Next / Install, a progress page (percent, steps, time, Cancel),
a Desktop + Start menu launcher and Uninstall."""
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
AppName=Macroribai
AppVersion=@VERSION@
AppPublisher=Macroribai
DefaultDirName={localappdata}\Programs\Macroribai
DisableProgramGroupPage=yes
DisableDirPage=no
UsePreviousAppDir=no
PrivilegesRequired=lowest
OutputDir=@OUT@
OutputBaseFilename=Macroribai-Setup-v@VERSION@
SetupIconFile=@STAGE@\Macroribai\macroribai\assets\macroribai.ico
UninstallDisplayIcon={app}\macroribai\assets\macroribai.ico
WizardImageFile=@STAGE@\wizard_large.bmp
WizardSmallImageFile=@STAGE@\wizard_small.bmp
Compression=lzma2
WizardStyle=modern

[Messages]
WelcomeLabel1=Welcome to Macroribai
WelcomeLabel2=This installs Macroribai, the Clash of Clans helper bot for LDPlayer.%n%nBefore you continue:%n  - LDPlayer 9 is installed%n  - You have internet (about 1 GB is downloaded)%n  - The install takes 10-20 minutes%n%nClick Next to continue.

[Files]
Source: "@STAGE@\Macroribai\*"; DestDir: "{app}"; Flags: recursesubdirs createallsubdirs ignoreversion

[Icons]
Name: "{autodesktop}\Macroribai"; Filename: "{app}\venv\Scripts\pythonw.exe"; Parameters: "main.py"; WorkingDir: "{app}"; IconFilename: "{app}\macroribai\assets\macroribai.ico"
Name: "{autoprograms}\Macroribai"; Filename: "{app}\venv\Scripts\pythonw.exe"; Parameters: "main.py"; WorkingDir: "{app}"; IconFilename: "{app}\macroribai\assets\macroribai.ico"
Name: "{autoprograms}\Macroribai - Guide"; Filename: "{app}\docs\GUIDE.md"

[UninstallDelete]
Type: filesandordirs; Name: "{app}\venv"
Type: filesandordirs; Name: "{app}\macroribai\__pycache__"
Type: filesandordirs; Name: "{app}\__pycache__"
Type: files; Name: "{app}\install.log"
Type: files; Name: "{app}\install.done"

[Code]
var
  Busy: TOutputProgressWizardPage;
  Running: Boolean;
  Finished: Boolean;
  StageTick: Integer;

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

function CountStarting(const L: TArrayOfString; const S: String): Integer;
var
  i: Integer;
begin
  Result := 0;
  for i := 0 to GetArrayLength(L) - 1 do
    if Pos(S, L[i]) = 1 then
      Result := Result + 1;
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

function MB(N: Int64): String;
begin
  Result := IntToStr(N div 1048576);
end;

procedure KillInstall;
var
  rc: Integer;
begin
  Exec('powershell.exe', '-NoProfile -WindowStyle Hidden -Command "Get-CimInstance Win32_Process | Where-Object { $_.CommandLine -like ''*' +
    ExpandConstant('{app}') + '*'' -and $_.ProcessId -ne $PID } | ForEach-Object { Stop-Process -Id $_.ProcessId -Force }"',
    '', SW_HIDE, ewWaitUntilTerminated, rc);
end;

procedure InstallLibraries;
var
  rc, pct, step, secs, collecting: Integer;
  app, log, done, stepText: String;
  L: TArrayOfString;
  t0, p, prevSecs: Integer;
  prog, dl, nm, prevName, info: String;
  dn, tot, prevDone, speed: Int64;
begin
  app := ExpandConstant('{app}');
  log := app + '\install.log';
  done := app + '\install.done';
  DeleteFile(log);
  DeleteFile(done);
  Busy := CreateOutputProgressPage('Installing Macroribai', 'Please keep this window open. You can cancel any time.');
  Busy.Show;
  WizardForm.CancelButton.Visible := True;
  WizardForm.CancelButton.Enabled := True;
  Running := True;
  t0 := NowSecs;
  StageTick := -1;
  prevName := '';
  prevDone := 0;
  prevSecs := 0;
  speed := 0;
  Exec(ExpandConstant('{cmd}'), '/c ""' + app + '\Setup.bat" auto > "' + log + '" 2>&1 & echo x > "' + done + '""',
    app, SW_HIDE, ewNoWait, rc);
  try
    while not FileExists(done) do
    begin
      pct := 2;
      step := 1;
      stepText := 'Step 1 of 4 - Looking for Python';
      if ReadLog(log, L) then
      begin
        if CountContaining(L, 'Downloading it from python.org') > 0 then
          stepText := 'Step 1 of 4 - Downloading and installing Python';
        if CountContaining(L, 'Python: ') > 0 then
        begin
          pct := 6;
          step := 2;
          stepText := 'Step 2 of 4 - Preparing the app environment';
        end;
        if CountContaining(L, 'Installing the libraries') > 0 then
        begin
          pct := 12;
          step := 3;
          stepText := 'Step 3 of 4 - Downloading the libraries (about 1 GB)';
          collecting := CountStarting(L, 'Collecting ');
          if collecting > 42 then
            collecting := 42;
          pct := 12 + collecting;
        end;
        if CountContaining(L, 'Installing collected packages: ') > 0 then
        begin
          if StageTick < 0 then
            StageTick := NowSecs;
          step := 4;
          stepText := 'Step 4 of 4 - Installing the libraries (this can look stuck, it is working)';
          pct := 58 + Since(StageTick) div 6;
          if pct > 96 then
            pct := 96;
        end;
      end;
      secs := Since(t0);
      info := Copy(LastLine(L), 1, 90);
      prog := LastStarting(L, 'Progress ');
      dl := LastStarting(L, 'Downloading ');
      if (step = 3) and (prog <> '') and (dl <> '') and ((Pos('Progress ', LastLine(L)) = 1) or (Pos('Downloading ', LastLine(L)) = 1)) then
      begin
        Delete(prog, 1, 9);
        p := Pos(' of ', prog);
        dn := StrToInt64Def(Copy(prog, 1, p - 1), 0);
        tot := StrToInt64Def(Copy(prog, p + 4, 30), 0);
        nm := Copy(dl, 13, 200);
        p := Pos(' (', nm);
        if p > 0 then
          nm := Copy(nm, 1, p - 1);
        if nm <> prevName then
        begin
          prevName := nm;
          prevDone := dn;
          prevSecs := secs;
          speed := 0;
        end
        else if secs - prevSecs >= 2 then
        begin
          if dn >= prevDone then
            speed := (dn - prevDone) div (secs - prevSecs);
          prevDone := dn;
          prevSecs := secs;
        end;
        info := 'Downloading ' + Copy(nm, 1, 40) + ':  ' + MB(dn) + ' of ' + MB(tot) + ' MB';
        if speed > 0 then
          info := info + '   -   ' + IntToStr(speed * 10 div 1048576 div 10) + '.' + IntToStr(speed * 10 div 1048576 mod 10) + ' MB/s';
      end;
      Busy.SetText(stepText + '   (' + IntToStr(pct) + '%)',
        'Time: ' + TwoDigits(secs div 60) + ':' + TwoDigits(secs mod 60) + '   -   usually 10 to 20 minutes' + #13#10 +
        info);
      Busy.SetProgress(pct, 100);
      Sleep(300);
    end;
    Busy.SetProgress(100, 100);
    Finished := True;
  finally
    Running := False;
    Busy.Hide;
  end;
  if ReadLog(log, L) and (CountContaining(L, 'SETUP_OK') = 0) then
    MsgBox('The installation did not finish.' + #13#10 + #13#10 + 'Last message: ' + LastLine(L) + #13#10 + #13#10 +
      'Check your internet, then run Setup.bat in the Macroribai folder again. Details: ' + log, mbError, MB_OK);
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
        out = os.path.join(os.path.expanduser("~"), "Desktop")
        iss = os.path.join(stage, "macroribai.iss")
        text = ISS.replace("@VERSION@", build_package.VERSION).replace("@STAGE@", stage).replace("@OUT@", out)
        with open(iss, "w", encoding="utf-8-sig") as f:
            f.write(text)
        r = subprocess.run([ISCC, "/Q", iss], capture_output=True, text=True)
        if r.returncode:
            raise SystemExit((r.stdout + r.stderr)[-1500:])
        print(os.path.join(out, f"Macroribai-Setup-v{build_package.VERSION}.exe"))
        shutil.copy(os.path.join(stage, "wizard_large.bmp"), os.path.join(tempfile.gettempdir(), "mr_wizard_large.bmp"))
    finally:
        shutil.rmtree(stage, ignore_errors=True)


if __name__ == "__main__":
    main()
