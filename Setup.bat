@echo off
setlocal EnableExtensions
cd /d "%~dp0"
title Macrorivai - Setup

rem The installer calls this wrapper once. A failed attempt is automatically
rem retried from the same cached downloads/environment, so transient network
rem or antivirus locks do not force the user to find and run another file.
if /i "%~1"=="_once" goto :setup_once
set "SETUPTRIES=0"
:setup_retry
set /a SETUPTRIES+=1
echo SETUP_ATTEMPT %SETUPTRIES% OF 3
call "%~f0" _once
if not errorlevel 1 exit /b 0
if %SETUPTRIES% GEQ 3 exit /b 1
echo Setup attempt %SETUPTRIES% failed. Retrying automatically in 5 seconds ...
ping -n 6 127.0.0.1 >nul
goto :setup_retry

:setup_once
rem A full/offline package places Python and every wheel in offline\.  The
rem ordinary small installer has no such folder and keeps the online behavior.
set "OFFLINE_SETUP=0"
if exist "offline\wheels\*.whl" set "OFFLINE_SETUP=1"
echo ==============================================
if "%OFFLINE_SETUP%"=="1" (
  echo   Macrorivai - Full Offline Setup
) else (
  echo   Macrorivai - Setup  ^(about 10-20 minutes, needs internet^)
)
echo ==============================================
echo.
if "%OFFLINE_SETUP%"=="1" echo OFFLINE_PACKAGE Ready - no library download is needed.

rem ---- 1. Python 3.10 (64-bit) -----------------------------------------------
set "PY="
py -3.10 -c "import sys, struct; assert sys.version_info[:2] == (3, 10) and struct.calcsize('P') * 8 == 64" >nul 2>nul && set "PY=py -3.10"
if not defined PY (
  python -c "import sys, struct; assert sys.version_info[:2] == (3, 10) and struct.calcsize('P') * 8 == 64" >nul 2>nul && set "PY=python"
)
if not defined PY (
  for %%P in ("%LocalAppData%\Programs\Python\Python310\python.exe" "C:\Python310\python.exe" "C:\Program Files\Python310\python.exe") do (
    if exist %%P (
      %%P -c "import sys, struct; assert sys.version_info[:2] == (3, 10) and struct.calcsize('P') * 8 == 64" >nul 2>nul && set "PY=%%~P"
    )
  )
)
if not defined PY (
  if "%OFFLINE_SETUP%"=="1" (
    if not exist "offline\python310.exe" goto :offline_missing
    echo Python 3.10 was not found. Installing the bundled copy ...
    copy /Y "offline\python310.exe" "%TEMP%\macroribai-python310.exe" >nul
  ) else (
    echo Python 3.10 was not found. Downloading it from python.org ...
    call :download_python
    if errorlevel 1 goto :nonet
  )
  echo Installing Python 3.10 - just for you, no admin needed ...
  if "%OFFLINE_SETUP%"=="1" (
    start /wait "" "%TEMP%\macroribai-python310.exe" /quiet InstallAllUsers=0 PrependPath=0 Include_launcher=0 Include_test=0
    del /F /Q "%TEMP%\macroribai-python310.exe" >nul 2>nul
  ) else (
    start /wait "" "%TEMP%\py310.exe" /quiet InstallAllUsers=0 PrependPath=0 Include_launcher=0 Include_test=0
    del /F /Q "%TEMP%\py310.exe" >nul 2>nul
  )
  for %%P in ("%LocalAppData%\Programs\Python\Python310\python.exe" "C:\Python310\python.exe" "C:\Program Files\Python310\python.exe") do (
    if exist %%P (
      %%P -c "import sys, struct; assert sys.version_info[:2] == (3, 10) and struct.calcsize('P') * 8 == 64" >nul 2>nul && set "PY=%%~P"
    )
  )
)
if not defined PY goto :nopython
echo Python: %PY%

rem ---- 2. The app's own environment ------------------------------------------
if exist "venv\Scripts\python.exe" (
  "venv\Scripts\python.exe" -c "import sys" >nul 2>nul
  if errorlevel 1 (
    echo The existing environment is damaged. Rebuilding it ...
    rmdir /S /Q "venv"
  )
)
if not exist "venv\Scripts\python.exe" (
  echo Creating the environment ...
  %PY% -m venv venv
  if errorlevel 1 goto :fail
)
echo Installing the libraries - the big download, about 1 GB ...
set "PYTHONUTF8=1"
set "PYTHONIOENCODING=utf-8"
set "PYTHONUNBUFFERED=1"
if not "%OFFLINE_SETUP%"=="1" (
  "venv\Scripts\python.exe" -m pip install --upgrade pip --progress-bar off
  if errorlevel 1 echo Pip upgrade was skipped; continuing with the installed pip.
)
set "TRIES=0"
:pipretry
if "%OFFLINE_SETUP%"=="1" (
  echo Installing from the bundled offline libraries ...
  "venv\Scripts\python.exe" -m pip install --no-index --no-cache-dir --find-links "offline\wheels" -r "offline\requirements-offline.txt" --progress-bar off
) else (
  "venv\Scripts\python.exe" -m pip install -r requirements.txt --progress-bar raw
)
if not errorlevel 1 goto :pipdone
set /a TRIES+=1
if %TRIES% GEQ 4 goto :nolib
echo Retrying (%TRIES% of 3) - an antivirus can lock a file for a moment ...
ping -n 8 127.0.0.1 >nul
goto :pipretry
:pipdone

rem ---- 2b. Check that everything the app needs really loads -------------------------
echo Checking the install ...
"venv\Scripts\python.exe" -c "import cv2, numpy, PIL, customtkinter, av, psutil, mss, easyocr, torch, nacl.signing, certifi, macroribai.recorder, macroribai.licensing, macroribai.bot.flow, macroribai.smart_attack, macroribai.walls, macroribai.loot, macroribai.leftovers, macroribai.treasure, macroribai.device, macroribai.ui.settings"
if errorlevel 1 goto :fail

rem Merge newly shipped snips/click points without replacing the user's versions.
"venv\Scripts\python.exe" -c "from macroribai import updater; updater.merge()"
if errorlevel 1 goto :fail

rem ---- 3. Text-reading models (shipped in this folder) -------------------------
if exist "models\*.pth" (
  if not exist "%USERPROFILE%\.EasyOCR\model" mkdir "%USERPROFILE%\.EasyOCR\model"
  xcopy /Y /D /Q "models\*.pth" "%USERPROFILE%\.EasyOCR\model\" >nul
)

rem The wheels are installation media, not part of the running app. Removing
rem them after validation keeps the installed application small.
if "%OFFLINE_SETUP%"=="1" rmdir /S /Q "offline"

echo.
echo ==============================================
echo   Done! Start Macrorivai from its shortcut, or with Macrorivai.bat.
echo   Then read docs\GUIDE.md (first steps).
echo ==============================================
echo SETUP_OK
if /i "%~1"=="" pause
exit /b 0

:download_python
for /L %%A in (1,1,3) do (
  powershell -NoProfile -Command "$ProgressPreference='SilentlyContinue'; try { $dst = Join-Path $env:TEMP 'py310.exe'; Invoke-WebRequest -Uri https://www.python.org/ftp/python/3.10.11/python-3.10.11-amd64.exe -OutFile $dst -UseBasicParsing; if ((Get-FileHash $dst -Algorithm SHA256).Hash -ne 'D8DEDE5005564B408BA50317108B765ED9C3C510342A598F9FD42681CBE0648B') { Remove-Item $dst -Force -ErrorAction SilentlyContinue; exit 1 }; exit 0 } catch { exit 1 }"
  if not errorlevel 1 exit /b 0
  if %%A LSS 3 (
    echo Python download failed. Retrying (%%A of 3) ...
    ping -n 4 127.0.0.1 >nul
  )
)
exit /b 1

:nonet
echo.
echo Could not download. Check your internet and run Setup.bat again.
if /i "%~1"=="" pause
exit /b 1
:offline_missing
echo.
echo The full package is incomplete: offline Python or library wheels are missing.
echo Extract the whole ZIP first, then run the installer again.
if /i "%~1"=="" pause
exit /b 1
:nolib
echo.
echo The libraries could not be installed. Check your internet. If you use an antivirus (360...), pause it for a few minutes
echo and run Setup.bat again - it continues where it stopped.
if /i "%~1"=="" pause
exit /b 1
:nopython
echo.
echo Python 3.10 could not be installed. Install it yourself from python.org (3.10, 64-bit), then run Setup.bat again.
if /i "%~1"=="" pause
exit /b 1
:fail
echo.
echo Something went wrong. Take a screenshot of this window and send it.
if /i "%~1"=="" pause
exit /b 1
