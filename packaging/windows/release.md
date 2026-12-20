## Windows 10 and 11 (x64)

Choose **one** of the following downloads from Assets. Both include Python and FFmpeg. No separate runtime installation is required.

- **[Setup EXE](https://github.com/framlitlabs/multistream-studio/releases/download/v3.0.0/MultiStreamStudioPro-Setup-3.0.0.exe)** installs the app and adds a Start menu shortcut. Settings are stored in your Windows profile.
- **[Portable EXE](https://github.com/framlitlabs/multistream-studio/releases/download/v3.0.0/MultiStreamStudioPro-Portable-3.0.0.exe)** runs directly. Save it in a writable folder. It keeps settings beside the executable.

These builds are unsigned. Verify the download against **Windows-SHA256SUMS.txt**. For local previews, use an H.264 MP4 with AAC audio. Previews use Windows Media Foundation. GPU encoding requires compatible hardware and drivers.

## What's included

Broadcast local videos to multiple RTMP destinations. Configure looping, resolution, frame rate, bitrate and gain per stream. Monitor video and audio together, save profiles and automatically reconnect failed streams.

**Keep profiles private.** Stream keys appear in saved and exported profiles in plain text. Never upload these files to issues.

## Source, licenses and verification

The app is [MIT licensed](https://github.com/framlitlabs/multistream-studio/blob/v3.0.0/LICENSE). The separate FFmpeg 9.1 executable is distributed under GPL v3 or later. Its exact [corresponding source and build scripts](https://github.com/framlitlabs/multistream-studio/releases/download/v3.0.0/FFmpeg-9.1-Windows-x64-Source.tar.gz) and [third-party notices](https://github.com/framlitlabs/multistream-studio/releases/download/v3.0.0/Third-Party-Notices-3.0.0.zip) are provided alongside both downloads.

Developers can use the original **Windows-Source.zip** and its **SHA256SUMS.txt**. Only that source distribution requires a separate Python and FFmpeg setup. The Windows executables package the same tagged application. See the [Windows build workflow](https://github.com/framlitlabs/multistream-studio/actions/workflows/windows-binaries.yml).

The release checks cover Windows startup, local media processing and the Python test suite. The source app was also tested with two simultaneous local RTMP receivers. External streaming services and hardware encoders were not tested.

[Report a problem](https://github.com/framlitlabs/multistream-studio/issues/new/choose) · [Contribute](https://github.com/framlitlabs/multistream-studio/blob/v3.0.0/CONTRIBUTING.md)
