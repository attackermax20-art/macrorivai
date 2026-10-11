"""Build the UPDATE installer:  python tools/build_update.py   (needs Inno Setup 6)
Puts Macroribai-Update-vX.Y.Z.exe on the Desktop. It goes over an existing install: new program files, new snips and
click points are added; the user's settings, presets, attacks, recordings, logs and libraries are kept."""
import os
import shutil
import subprocess
import sys
import tempfile
import zipfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "tools"))
import build_installer as bi  # noqa: E402
import build_package  # noqa: E402

ISS = r'''[Setup]
AppId={{6F1D2B5A-7C3E-4E0B-9B8A-3A9D5C2E1F10}
AppName=Macroribai
AppVersion=@VERSION@
AppPublisher=Macroribai
AppMutex=Macroribai_FullMacro_SingleInstance
DefaultDirName={localappdata}\Programs\Macroribai
UsePreviousAppDir=yes
DisableDirPage=no
DisableProgramGroupPage=yes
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

[Messages]
WelcomeLabel1=Update Macroribai
WelcomeLabel2=This updates Macroribai to version @VERSION@.%n%nYour settings, presets, attacks, recordings and logs are kept. New snips and click points are added to yours.%n%nPlease close Macroribai first. Click Next to continue.
SelectDirLabel3=Choose the folder where Macroribai is already installed.

[Files]
Source: "@STAGE@\Macroribai\*"; DestDir: "{app}"; Excludes: "macroribai_settings.json,models\*,attacks\*,docs\*.pdf"; Flags: recursesubdirs createallsubdirs ignoreversion

[Run]
Filename: "{app}\venv\Scripts\pythonw.exe"; Parameters: "main.py"; WorkingDir: "{app}"; Description: "Start Macroribai now"; Flags: postinstall nowait skipifsilent

[Code]
function NextButtonClick(CurPageID: Integer): Boolean;
begin
  Result := True;
  if CurPageID = wpSelectDir then
    if not FileExists(WizardDirValue + '\venv\Scripts\pythonw.exe') then
    begin
      MsgBox('Macroribai is not installed in this folder.' + #13#10 + #13#10 +
        'Choose the folder where it is installed, or use the full installer (Macroribai-Setup).', mbError, MB_OK);
      Result := False;
    end;
end;

procedure CurStepChanged(CurStep: TSetupStep);
var
  rc: Integer;
  app: String;
begin
  if CurStep = ssPostInstall then
  begin
    app := ExpandConstant('{app}');
    WizardForm.StatusLabel.Caption := 'Updating the libraries (only what changed)...';
    Exec(app + '\venv\Scripts\python.exe', '-m pip install -r requirements.txt --progress-bar off', app, SW_HIDE,
      ewWaitUntilTerminated, rc);
    WizardForm.StatusLabel.Caption := 'Adding the new snips and click points...';
    Exec(app + '\venv\Scripts\python.exe', '-c "from macroribai import updater; updater.merge()"', app, SW_HIDE,
      ewWaitUntilTerminated, rc);
  end;
end;
'''


def main():
    if not bi.ISCC:
        raise SystemExit("Inno Setup 6 not found. Install it:  winget install JRSoftware.InnoSetup")
    build_package.main()
    stage = tempfile.mkdtemp(prefix="mr_upd_")
    try:
        with zipfile.ZipFile(build_package.OUT) as z:
            z.extractall(stage)
        bi.make_images(stage)
        out = os.path.join(os.path.expanduser("~"), "Desktop")
        iss = os.path.join(stage, "update.iss")
        text = ISS.replace("@VERSION@", build_package.VERSION).replace("@STAGE@", stage).replace("@OUT@", out)
        with open(iss, "w", encoding="utf-8-sig") as f:
            f.write(text)
        r = subprocess.run([bi.ISCC, "/Q", iss], capture_output=True, text=True)
        if r.returncode:
            raise SystemExit((r.stdout + r.stderr)[-1500:])
        print(os.path.join(out, f"Macroribai-Update-v{build_package.VERSION}.exe"))
    finally:
        shutil.rmtree(stage, ignore_errors=True)


if __name__ == "__main__":
    main()
