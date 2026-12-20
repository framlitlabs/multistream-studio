# FFmpeg for MultiStream Studio Pro v3.0.0

FFmpeg is a separate command-line program launched as a subprocess. It is copyright the FFmpeg developers. This Windows x64 build of FFmpeg 9.1 is distributed under the GNU GPL version 3 or later, without warranty. See COPYING.GPLv3 and LICENSE.md. It includes x264 (GPL v2 or later), Intel VPL dispatcher (MIT) and NVIDIA codec headers (per-header notices). This software is based in part on the work of the Independent JPEG Group.

The full corresponding source, including unchanged upstream archives, exact revisions, checksums, build script and build configuration, is in **FFmpeg-9.1-Windows-x64-Source.tar.gz** beside both binaries at https://github.com/framlitlabs/multistream-studio/releases/tag/v3.0.0 . No upstream source files were patched. The script supplies a cross-compilation pkg-config file for Intel VPL. The MIT license of the desktop app does not override these terms.

Extract the source bundle and change into the sources directory. On Ubuntu 24.04 install the build tools and run the script in a new output directory.

    sudo apt-get update
    sudo apt-get install build-essential nasm pkg-config cmake g++-mingw-w64-x86-64-posix
    bash build.sh ./out

The output is out/ffmpeg.exe. The bundled archives are sufficient for the build with these tools installed. With the repository script alone, the script downloads and verifies the same archives. To use a modified binary with the source app, place it at bin/ffmpeg.exe. With the installed app, the binary is in _internal/bin. For the portable app, rebuild the package with the replacement binary. Hardware acceleration requires a compatible GPU and driver.
