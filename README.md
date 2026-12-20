# MultiStream Studio Pro

[![Windows tests](https://github.com/framlitlabs/multistream-studio/actions/workflows/windows.yml/badge.svg)](https://github.com/framlitlabs/multistream-studio/actions/workflows/windows.yml)
[![License: MIT](https://img.shields.io/badge/license-MIT-2563eb.svg)](LICENSE)

Broadcast local MP4 files to several RTMP destinations from one Windows desktop. Each stream has its own video, destination, loop setting, audio gain and output controls. You can play the same program on two channels or run a different playlist-length video on each.

[Run on Windows](#run-on-windows) · [Try a local preview](#try-a-local-preview) · [Build an installer](docs/build.md) · [Contribute](CONTRIBUTING.md)

## What you can do

| View | Controls |
| --- | --- |
| Dashboard | Add streams, switch between cards and a list, start or stop one stream or a group, and check uptime. |
| Multiview | Monitor multiple previews together or move them to a separate window. |
| Audio Mixer | Check stereo levels, adjust gain and listen to a selected channel. |
| Profiles | Save a setup for later or import an existing configuration. |
| Settings | Choose encoding defaults, preview quality and the delay before reconnecting a failed stream. |

Each active stream runs its own FFmpeg process. Your upload bandwidth must cover all destinations combined. The number of streams you can run depends on your source files, encoder and hardware.

## Run on Windows

### Windows 10 and 11 (x64)

Choose one download. Both include Python, the app dependencies and FFmpeg.

| Download | How to use it |
| --- | --- |
| [Setup EXE](https://github.com/framlitlabs/multistream-studio/releases/download/v3.0.0/MultiStreamStudioPro-Setup-3.0.0.exe) | Install once, then open MultiStream Studio Pro from the Start menu. |
| [Portable EXE](https://github.com/framlitlabs/multistream-studio/releases/download/v3.0.0/MultiStreamStudioPro-Portable-3.0.0.exe) | Save the file to a writable folder and double-click it. Profiles are saved beside the EXE. |

The executables are unsigned. Compare the SHA-256 hash of your download with `Windows-SHA256SUMS.txt` on the [release page](https://github.com/framlitlabs/multistream-studio/releases/tag/v3.0.0). Use an H.264 MP4 with AAC audio for the first preview. Local previews use Windows Media Foundation. GPU encoding requires a compatible GPU and driver.

The **Windows-Source.zip** download is for developers. It needs Python and a separate FFmpeg executable. Double-click `Start MultiStream.bat` in the extracted folder to set up a local Python environment.

### Develop from a Git checkout

Start with 64-bit Windows 10 or 11, Git and [Python](https://www.python.org/downloads/windows/) with Tcl/Tk. Python 3.12 or 3.14 is recommended. Open PowerShell in the folder where you keep projects.

```powershell
git clone https://github.com/framlitlabs/multistream-studio.git
cd multistream-studio
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
```

For broadcasting and audio metering, download a [Windows FFmpeg build](https://ffmpeg.org/download.html#build-windows). Extract the archive and copy the static `ffmpeg.exe` into this project's `bin` folder. The application looks there even when FFmpeg is on your system PATH.

```powershell
.\bin\ffmpeg.exe -version
.\.venv\Scripts\python.exe main.py
```

The dashboard opens with two blank stream cards. You can explore the interface without FFmpeg or an account.

## Try a local preview

Use an MP4 you own. If you're running from source, you can also create ten seconds of moving test patterns and a tone. Run this command once from the project root.

```powershell
.\bin\ffmpeg.exe -hide_banner -loglevel error -f lavfi -i "testsrc2=size=1280x720:rate=30" -f lavfi -i "sine=frequency=440:sample_rate=44100" -t 10 -c:v libx264 -pix_fmt yuv420p -c:a aac demo.mp4
```

Select **Browse Video (.mp4)** on the first card and choose your clip or `demo.mp4`. Open **Multiview** and **Audio Mixer** to inspect the picture and levels. Leave the key empty and the stream stopped for this check.

## Send your first stream

1. Create a private test broadcast on your streaming platform. Choose a clip you have permission to broadcast.
2. Paste the ingest address into **RTMP Server URL** and put the key in **Stream Key**. The app joins these fields for FFmpeg.
3. Turn off **Loop Video** for a single play. For a compatible H.264/AAC input, start with **Direct Stream Copy**, original resolution and FPS, unchanged bitrate and 0 dB gain.
4. Select **Start** on that card. Confirm the incoming picture and sound in the platform's own preview. The app's live indicator tracks the local process.
5. Use **Stop** to end the stream. Add another card with **+ Add Stream** when you are ready to test a second destination.

> [!WARNING]
> Stream keys are saved in plain text in `streams_config.json` and exported profiles. Keep these files private. Check logs and screenshots for keys, URLs and local paths before sharing them. A stream key can also appear in the running FFmpeg command line.

## Troubleshooting

| Symptom | What to check |
| --- | --- |
| FFmpeg missing | Check for `bin\ffmpeg.exe` directly under the project root. A nested archive folder will prevent detection. |
| Preview works but the destination rejects the stream | Verify the server address and key separately. If your source codecs are incompatible, try re-encoding with `libx264` and AAC. |
| CPU usage rises after an edit | Changing output size, FPS or bitrate triggers video encoding. Adjusting gain alone re-encodes audio. Pause previews to reduce display work. |
| Settings seem to have disappeared | Source and portable runs save beside the launcher. Installed copies normally use `%APPDATA%\MultiStream Studio Pro`. Check **About** for the active path. |

## Get involved

[Report a bug or suggest a feature](https://github.com/framlitlabs/multistream-studio/issues/new/choose). Good first contributions include testing a different display scaling setting, adding a profile migration test or improving the setup guide. The [contributor guide](CONTRIBUTING.md) maps the code and explains how to run the tests without broadcasting.

## License

Framlit Labs publishes the application under the [MIT License](LICENSE). The separate FFmpeg 9.1 executable is distributed under GPL v3 or later. Get its [corresponding source and build instructions](https://github.com/framlitlabs/multistream-studio/releases/download/v3.0.0/FFmpeg-9.1-Windows-x64-Source.tar.gz) and [third-party notices](https://github.com/framlitlabs/multistream-studio/releases/download/v3.0.0/Third-Party-Notices-3.0.0.zip) from the same release. See the [distribution notes](docs/build.md#before-distributing-a-build) before sharing packaged executables.
