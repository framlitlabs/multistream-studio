@echo off
setlocal
cd /d "%~dp0" || exit /b 1
set "PY=.venv\Scripts\python.exe"

if exist "%PY%" goto dependencies
echo Setting up an isolated Python environment in .venv ...
python -c "import sys, tkinter; sys.exit(sys.version_info < (3, 10))" >nul 2>&1
if errorlevel 1 goto trylauncher
python -m venv .venv
if errorlevel 1 goto failed
goto dependencies

:trylauncher
py -3 -c "import sys, tkinter; sys.exit(sys.version_info < (3, 10))" >nul 2>&1
if errorlevel 1 (
    echo Install 64-bit Python 3.12 or 3.14 with Tcl/Tk from https://www.python.org/downloads/windows/
    echo Enable Python on PATH and try again.
    goto failed
)
py -3 -m venv .venv
if errorlevel 1 goto failed

:dependencies
"%PY%" -c "import tkinter, customtkinter, cv2, PIL, psutil, numpy, sounddevice" >nul 2>&1
if not errorlevel 1 goto ready
echo Downloading the packages listed in requirements.txt into .venv ...
"%PY%" -m pip install -r requirements.txt
if errorlevel 1 goto failed

:ready
if not exist "bin\ffmpeg.exe" (
    echo Preview mode. To broadcast, place ffmpeg.exe in bin and restart.
    echo See README.md for the Windows FFmpeg download.
)
if /i "%~1"=="--check" goto check
"%PY%" main.py
if errorlevel 1 goto failed
exit /b 0

:check
"%PY%" -c "from multistream.app import APP_TITLE, APP_VERSION; print(APP_TITLE, APP_VERSION)"
exit /b %errorlevel%

:failed
echo Setup or startup failed. Review the message above and the Windows guide in README.md.
if /i not "%~1"=="--check" pause
exit /b 1
