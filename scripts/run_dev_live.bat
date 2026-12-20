@echo off
setlocal
cd /d "%~dp0.."

echo ==================================================
echo   MultiStream Studio Pro - Local Live Preview
echo ==================================================
echo.

python --version >nul 2>&1
if errorlevel 1 (
    echo [ERROR] Python is not installed or not in PATH.
    pause
    exit /b 1
)

python -c "import customtkinter, cv2, PIL, psutil, numpy, sounddevice" >nul 2>&1
if errorlevel 1 (
    echo [INFO] Installing missing dependencies from requirements.txt...
    python -m pip install -r requirements.txt
    if errorlevel 1 (
        echo [ERROR] Could not install dependencies.
        pause
        exit /b 1
    )
)

if not exist "bin\ffmpeg.exe" (
    echo [WARN] bin\ffmpeg.exe not found yet. UI preview will work,
    echo        place ffmpeg.exe inside bin\ before going live or building EXE.
    echo.
)

python scripts\dev_runner.py
if errorlevel 1 pause
exit /b 0
