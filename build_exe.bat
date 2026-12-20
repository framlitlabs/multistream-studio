@echo off
setlocal
cd /d "%~dp0"

echo ==================================================
echo   MultiStream Studio Pro - Release Builder
echo   (Installer Setup.exe + Portable EXE)
echo ==================================================
echo.

REM 1. Python
python --version >nul 2>&1
if errorlevel 1 (
    echo [ERROR] Python is not installed or not in your system PATH.
    echo Please install Python 3.10+ and check "Add Python to PATH".
    if not "%1"=="nopause" pause
    exit /b 1
)

REM 2. Version comes from multistream/version.py (bump it there before a new release)
set "APP_VER="
for /f "delims=" %%v in ('python -c "from multistream.version import APP_VERSION_NUMBER as v; print(v)"') do set "APP_VER=%%v"
if "%APP_VER%"=="" (
    echo [ERROR] Could not read APP_VERSION_NUMBER from multistream/version.py
    if not "%1"=="nopause" pause
    exit /b 1
)
echo [OK] Version: %APP_VER%

REM 3. Bundled FFmpeg
if not exist "bin\ffmpeg.exe" (
    echo [ERROR] FFmpeg binary not found at "%~dp0bin\ffmpeg.exe"
    echo Place a Windows static build of ffmpeg.exe in the "bin" folder.
    if not "%1"=="nopause" pause
    exit /b 1
)
echo [OK] Found bin\ffmpeg.exe

REM 4. Python packages
python -c "import customtkinter, cv2, PIL, psutil, PyInstaller, numpy, sounddevice" >nul 2>&1
if errorlevel 1 (
    echo [INFO] Installing missing dependencies from requirements-build.txt...
    python -m pip install -r requirements-build.txt
    if errorlevel 1 ( echo [ERROR] pip install failed. & exit /b 1 )
)
echo [OK] Python packages installed.

REM 5. Inno Setup compiler
call :find_iscc
if not defined ISCC (
    echo [ERROR] Install Inno Setup 6.7 or newer. See docs/build.md.
    exit /b 1
)
echo [OK] Inno Setup: %ISCC%

REM 6. Icon, themed wizard images, exe version resource
echo.
echo [1/3] Generating icon and installer artwork...
python installer\make_assets.py %APP_VER%
if errorlevel 1 ( echo [ERROR] Asset generation failed. & exit /b 1 )

REM 7. App build for the installer (folder mode: starts fast)
echo.
echo [2/3] Building app for the installer...
python -m PyInstaller --noconfirm --clean --onedir --windowed ^
    --name "MultiStreamStudioPro" ^
    --icon "%~dp0assets\app.ico" ^
    --version-file "%~dp0installer\build\version_info.txt" ^
    --distpath "%~dp0installer\build\app" ^
    --workpath "%~dp0installer\build\work" ^
    --specpath "%~dp0installer\build" ^
    --paths "%CD%" ^
    --add-data "%CD%\LICENSE;." ^
    --collect-all customtkinter ^
    --hidden-import=sounddevice --collect-all _sounddevice_data ^
    --hidden-import=PIL._tkinter_finder ^
    --add-binary "%~dp0bin\ffmpeg.exe;bin" ^
    --add-data "%~dp0assets\app.ico;assets" ^
    main.py
if errorlevel 1 ( echo [ERROR] PyInstaller build failed. & exit /b 1 )

echo.
echo [INFO] Compiling Setup.exe...
"%ISCC%" /Q /DAppVersion=%APP_VER% "installer\MultiStreamStudioPro.iss"
if errorlevel 1 ( echo [ERROR] Inno Setup compile failed. & exit /b 1 )

REM 8. Portable single-file exe (no install needed, settings next to the exe)
echo.
echo [3/3] Building portable EXE...
python -m PyInstaller --noconfirm --clean --onefile --windowed ^
    --name "MultiStreamStudioPro" ^
    --icon "%~dp0assets\app.ico" ^
    --version-file "%~dp0installer\build\version_info.txt" ^
    --distpath "%~dp0installer\build\portable" ^
    --workpath "%~dp0installer\build\work_portable" ^
    --specpath "%~dp0installer\build" ^
    --paths "%CD%" ^
    --add-data "%CD%\LICENSE;." ^
    --collect-all customtkinter ^
    --hidden-import=sounddevice --collect-all _sounddevice_data ^
    --hidden-import=PIL._tkinter_finder ^
    --add-binary "%~dp0bin\ffmpeg.exe;bin" ^
    --add-data "%~dp0assets\app.ico;assets" ^
    main.py
if errorlevel 1 ( echo [ERROR] Portable build failed. & exit /b 1 )
move /y "installer\build\portable\MultiStreamStudioPro.exe" "release\MultiStreamStudioPro-Portable-%APP_VER%.exe" >nul

if errorlevel 1 exit /b 1

echo.
echo ==================================================
echo   BUILD SUCCESSFUL  -  v%APP_VER%
echo ==================================================
echo   Installer (send this to users):
echo     release\MultiStreamStudioPro-Setup-%APP_VER%.exe
echo   Portable (no install):
echo     release\MultiStreamStudioPro-Portable-%APP_VER%.exe
echo.
echo   Next version: change APP_VERSION_NUMBER in multistream/version.py
echo   and run this file again. The new Setup updates the
echo   installed app in place and keeps all streams/settings.
echo.
if not "%1"=="nopause" pause
exit /b 0

:find_iscc
set "ISCC="
for %%p in (
    "%LOCALAPPDATA%\Programs\Inno Setup 6\ISCC.exe"
    "%ProgramFiles(x86)%\Inno Setup 6\ISCC.exe"
    "%ProgramFiles%\Inno Setup 6\ISCC.exe"
) do if not defined ISCC if exist %%p set "ISCC=%%~p"
exit /b 0
