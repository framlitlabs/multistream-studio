# Building the Windows app

The local build creates a per-user installer and a standalone executable. It bundles the local FFmpeg executable and generates Windows version resources, the app icon and setup artwork.

## Public v3.0.0 packages

The published builds use the [tagged desktop application](https://github.com/framlitlabs/multistream-studio/tree/v3.0.0) and separate packaging tools. Their FFmpeg executable is built from the [pinned upstream archives](../packaging/ffmpeg/sources.txt). The [media workflow](../.github/workflows/media.yml) keeps a copy of those archives together with the build script, configure results, notices and executable hash.

1. Download the [FFmpeg source bundle](https://github.com/framlitlabs/multistream-studio/releases/download/v3.0.0/FFmpeg-9.1-Windows-x64-Source.tar.gz). Extract it and follow its README on Ubuntu 24.04. The script uses the included archives when they are present.
2. The [Windows packaging workflow](../.github/workflows/windows-binaries.yml) uses the media job's artifact as its input. To repeat the build after that artifact expires, run the media workflow again and use the new successful run ID. The packaging job checks the FFmpeg binary and all four source archive hashes.
3. The [PyInstaller spec](../packaging/windows/windows.spec) builds both variants with the same app code, licenses and FFmpeg executable. It excludes the optional OpenCV FFmpeg plugin and ASIO libraries. Video previews use Windows Media Foundation.
4. The package job tests the installer and portable app on a disposable runner. The publish job requires a push to main with the explicit v3.0.0 publish marker. It checks the existing tag and release ID and uploads source and notices first. It does not overwrite existing assets.

The public [release](https://github.com/framlitlabs/multistream-studio/releases/tag/v3.0.0) has two checksum files. Use `Windows-SHA256SUMS.txt` for the Windows executables, the FFmpeg source bundle and the notices. Use `SHA256SUMS.txt` for the original application source ZIP.

```powershell
Get-FileHash -Algorithm SHA256 .\MultiStreamStudioPro-Portable-3.0.0.exe
```

The following steps are for local development builds. A local FFmpeg binary can differ from the one in the public release.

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
