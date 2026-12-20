# Building the Windows app

The build creates a per-user installer and a standalone executable. It bundles the local FFmpeg executable and generates Windows version resources, the app icon and setup artwork.

## Prerequisites

- Complete the [Windows setup](../README.md#run-on-windows), including `bin\ffmpeg.exe`.
- Install [Inno Setup](https://jrsoftware.org/isdl.php) 6.7 or newer in its standard Inno Setup 6 folder. The script checks the user and system program directories.
- Use a separate virtual environment for builds to avoid collecting unrelated Python packages.

## Build from PowerShell

Run these commands from the repository root. The PATH change applies to the current PowerShell session.

```powershell
$env:Path = "$(Resolve-Path .\.venv\Scripts);$env:Path"
python -m pip install -r requirements-build.txt
python -m unittest discover -s tests -v
.\build_exe.bat nopause
```

Both filenames use `APP_VERSION_NUMBER` in [version.py](../multistream/version.py).

| Output in `release\` | Behavior |
| --- | --- |
| `MultiStreamStudioPro-Setup-<version>.exe` | Installs the application and creates shortcuts. User settings normally live in `%APPDATA%\MultiStream Studio Pro`. |
| `MultiStreamStudioPro-Portable-<version>.exe` | Runs without installation. Use a writable location because settings are saved beside the executable. |

PyInstaller working files and generated artwork stay in `installer\build\`. These and `release\` are ignored by Git. For a clean rebuild, use a fresh checkout. Preserve the Inno Setup `AppId` so upgrades recognize previous installs.

## Before distributing a build

1. Verify the version and run both builds with a disposable profile on a clean Windows machine. Check video preview, audio levels, saving, reopening and shutdown.
2. Review the exact FFmpeg build with `bin\ffmpeg.exe -version` and `bin\ffmpeg.exe -L`. Its distribution terms depend on its build options. Consult [FFmpeg's licensing information](https://ffmpeg.org/legal.html) and include all applicable notices and corresponding source as required.
3. Check third-party Python package and native library licenses too. Keep the project's [MIT notice](../LICENSE) with the distribution. The packaging script alone does not assemble all third-party compliance materials.
4. Keep media, logs, local settings and exported profiles out of release archives. Publish reviewed binaries through GitHub Releases separately from source commits.
