"""Build the Windows installer:  python tools/build_installer.py   (needs Inno Setup 6: winget install JRSoftware.InnoSetup)
Puts Macroribai-Setup-vX.Y.Z.exe on the Desktop: Next / Install / Finish, a Desktop + Start menu launcher, Uninstall."""
import os
import shutil
import subprocess
import sys
import tempfile
import zipfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "tools"))
import build_package  # noqa: E402

ISCC = next((p for p in (os.path.expandvars(r"%LOCALAPPDATA%\Programs\Inno Setup 6\ISCC.exe"),
                         r"C:\Program Files (x86)\Inno Setup 6\ISCC.exe", r"C:\Program Files\Inno Setup 6\ISCC.exe")
             if os.path.exists(p)), None)

ISS = r'''[Setup]
AppName=Macroribai
AppVersion={version}
AppPublisher=Macroribai
DefaultDirName={{localappdata}}\Programs\Macroribai
DisableProgramGroupPage=yes
PrivilegesRequired=lowest
OutputDir={out}
OutputBaseFilename=Macroribai-Setup-v{version}
SetupIconFile={stage}\Macroribai\macroribai\assets\macroribai.ico
UninstallDisplayIcon={{app}}\macroribai\assets\macroribai.ico
Compression=lzma2
WizardStyle=modern
DisableWelcomePage=no

[Files]
Source: "{stage}\Macroribai\*"; DestDir: "{{app}}"; Flags: recursesubdirs createallsubdirs ignoreversion

[Icons]
Name: "{{autodesktop}}\Macroribai"; Filename: "{{app}}\venv\Scripts\pythonw.exe"; Parameters: "main.py"; WorkingDir: "{{app}}"; IconFilename: "{{app}}\macroribai\assets\macroribai.ico"
Name: "{{autoprograms}}\Macroribai"; Filename: "{{app}}\venv\Scripts\pythonw.exe"; Parameters: "main.py"; WorkingDir: "{{app}}"; IconFilename: "{{app}}\macroribai\assets\macroribai.ico"
Name: "{{autoprograms}}\Macroribai - Guide"; Filename: "{{app}}\docs\GUIDE.md"

[UninstallDelete]
Type: filesandordirs; Name: "{{app}}\venv"
Type: filesandordirs; Name: "{{app}}\macroribai\__pycache__"
Type: filesandordirs; Name: "{{app}}\__pycache__"
Type: files; Name: "{{app}}\install.log"
Type: files; Name: "{{app}}\install.done"

[Code]
var
  Busy: TOutputMarqueeProgressWizardPage;

function LastLine(const F: String): String;
var
  L: TArrayOfString;
  i: Integer;
begin
  Result := '';
  if LoadStringsFromFile(F, L) then
    for i := GetArrayLength(L) - 1 downto 0 do
      if Trim(L[i]) <> '' then
      begin
        Result := Trim(L[i]);
        Exit;
      end;
end;

function SetupFinished(const F: String): Boolean;
var
  L: TArrayOfString;
  i: Integer;
begin
  Result := False;
  if LoadStringsFromFile(F, L) then
    for i := 0 to GetArrayLength(L) - 1 do
      if Pos('Done!', L[i]) > 0 then
        Result := True;
end;

procedure InstallLibraries;
var
  rc: Integer;
  app, log, done: String;
begin
  app := ExpandConstant('{{app}}');
  log := app + '\install.log';
  done := app + '\install.done';
  DeleteFile(log);
  DeleteFile(done);
  Busy := CreateOutputMarqueeProgressPage('Installing Macroribai',
    'Installing Python and the libraries. This takes 10-20 minutes and needs internet. Please wait...');
  Busy.Show;
  try
    Exec(ExpandConstant('{{cmd}}'), '/c ""' + app + '\Setup.bat" auto > "' + log + '" 2>&1 & echo x > "' + done + '""',
      app, SW_HIDE, ewNoWait, rc);
    while not FileExists(done) do
    begin
      Busy.SetText('Installing Python and the libraries (10-20 minutes, needs internet).', Copy(LastLine(log), 1, 100));
      Busy.Animate;
      Sleep(300);
    end;
  finally
    Busy.Hide;
  end;
  if not SetupFinished(log) then
    MsgBox('The installation did not finish.' + #13#10 + #13#10 + 'Last message: ' + LastLine(log) + #13#10 + #13#10 +
      'Check your internet, then run Setup.bat in the Macroribai folder again. Details: ' + log, mbError, MB_OK);
end;

procedure CurStepChanged(CurStep: TSetupStep);
begin
  if CurStep = ssPostInstall then
    InstallLibraries;
end;
'''


def main():
    if not ISCC:
        raise SystemExit("Inno Setup 6 not found. Install it:  winget install JRSoftware.InnoSetup")
    build_package.main()
    stage = tempfile.mkdtemp(prefix="mr_stage_")
    try:
        with zipfile.ZipFile(build_package.OUT) as z:
            z.extractall(stage)
        out = os.path.join(os.path.expanduser("~"), "Desktop")
        iss = os.path.join(stage, "macroribai.iss")
        with open(iss, "w", encoding="utf-8-sig") as f:
            f.write(ISS.format(version=build_package.VERSION, stage=stage, out=out))
        subprocess.run([ISCC, "/Q", iss], check=True)
        print(os.path.join(out, f"Macroribai-Setup-v{build_package.VERSION}.exe"))
    finally:
        shutil.rmtree(stage, ignore_errors=True)


if __name__ == "__main__":
    main()
