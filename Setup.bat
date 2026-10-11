@echo off
setlocal
cd /d "%~dp0"
title Macroribai - Setup
echo ==============================================
echo   Macroribai - Setup  (about 10-20 minutes, needs internet)
echo ==============================================
echo.

rem ---- 1. Python 3.10 -------------------------------------------------------
set "PY="
py -3.10 -c "import sys" >nul 2>nul && set "PY=py -3.10"
if not defined PY (
  for %%P in ("%LocalAppData%\Programs\Python\Python310\python.exe" "C:\Python310\python.exe") do (
    if exist %%P set "PY=%%~P"
  )
)
if not defined PY (
  echo Python 3.10 was not found. Downloading it from python.org ...
  powershell -NoProfile -Command "try { Invoke-WebRequest -Uri https://www.python.org/ftp/python/3.10.11/python-3.10.11-amd64.exe -OutFile '%TEMP%\py310.exe' -UseBasicParsing } catch { exit 1 }"
  if errorlevel 1 goto :nonet
  echo Installing Python 3.10 - just for you, no admin needed ...
  "%TEMP%\py310.exe" /quiet InstallAllUsers=0 PrependPath=0 Include_launcher=0 Include_test=0
  if exist "%LocalAppData%\Programs\Python\Python310\python.exe" set "PY=%LocalAppData%\Programs\Python\Python310\python.exe"
)
if not defined PY goto :nopython
echo Python: %PY%

rem ---- 2. The app's own environment ------------------------------------------
if not exist "venv\Scripts\python.exe" (
  echo Creating the environment ...
  %PY% -m venv venv
  if errorlevel 1 goto :fail
)
echo Installing the libraries - the big download, about 1 GB ...
set "PYTHONUTF8=1"
set "PYTHONIOENCODING=utf-8"
"venv\Scripts\python.exe" -m pip install --upgrade pip --progress-bar off
set "TRIES=0"
:pipretry
"venv\Scripts\python.exe" -m pip install -r requirements.txt --progress-bar raw
if not errorlevel 1 goto :pipdone
set /a TRIES+=1
if %TRIES% GEQ 4 goto :nolib
echo Retrying (%TRIES% of 3) - an antivirus can lock a file for a moment ...
ping -n 8 127.0.0.1 >nul
goto :pipretry
:pipdone

rem ---- 2b. Check that everything the app needs really loads -------------------------
echo Checking the install ...
"venv\Scripts\python.exe" -c "import cv2, numpy, PIL, customtkinter, av, psutil, mss, easyocr, torch, macroribai.recorder, macroribai.ui.settings"
if errorlevel 1 goto :fail

rem ---- 3. Text-reading models (shipped in this folder) -------------------------
if exist "models\*.pth" (
  if not exist "%USERPROFILE%\.EasyOCR\model" mkdir "%USERPROFILE%\.EasyOCR\model"
  xcopy /Y /D /Q "models\*.pth" "%USERPROFILE%\.EasyOCR\model\" >nul
)

echo.
echo ==============================================
echo   Done! Start Macroribai from its shortcut, or with Macroribai.bat.
echo   Then read docs\GUIDE.md (first steps).
echo ==============================================
echo SETUP_OK
if /i not "%~1"=="auto" pause
exit /b 0

:nonet
echo.
echo Could not download. Check your internet and run Setup.bat again.
if /i not "%~1"=="auto" pause
exit /b 1
:nolib
echo.
echo The libraries could not be installed. Check your internet. If you use an antivirus (360...), pause it for a few minutes
echo and run Setup.bat again - it continues where it stopped.
if /i not "%~1"=="auto" pause
exit /b 1
:nopython
echo.
echo Python 3.10 could not be installed. Install it yourself from python.org (3.10, 64-bit), then run Setup.bat again.
if /i not "%~1"=="auto" pause
exit /b 1
:fail
echo.
echo Something went wrong. Take a screenshot of this window and send it.
if /i not "%~1"=="auto" pause
exit /b 1
