@echo off
cd /d "%~dp0"
set "PYW=%~dp0venv\Scripts\pythonw.exe"
if not exist "%PYW%" set "PYW=%LOCALAPPDATA%\Programs\Python\Python310\pythonw.exe"
if not exist "%PYW%" set "PYW=pythonw.exe"
powershell -NoProfile -Command "Get-CimInstance Win32_Process | Where-Object { $_.CommandLine -like '*Full Macro*main.py*' } | ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }"
start "" "%PYW%" "%~dp0main.py" --autostart
timeout /t 2 /nobreak >nul
start "" "%PYW%" "%~dp0main.py" --instance "Onyx  Munchkin" --device emulator-5554 --slot 0 --label "Onyx | Munchkin" --input-mode adb --autostart
timeout /t 2 /nobreak >nul
start "" "%PYW%" "%~dp0main.py" --instance "Ashy  Mallow" --device emulator-5556 --slot 1 --label "Ashy | Mallow" --input-mode adb --autostart
