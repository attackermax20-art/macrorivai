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

[Run]
Filename: "{{app}}\Setup.bat"; Parameters: "auto"; WorkingDir: "{{app}}"; StatusMsg: "Installing Python and the libraries (10-20 minutes, needs internet)..."; Flags: waituntilterminated

[UninstallDelete]
Type: filesandordirs; Name: "{{app}}\venv"
Type: filesandordirs; Name: "{{app}}\macroribai\__pycache__"
Type: filesandordirs; Name: "{{app}}\__pycache__"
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
