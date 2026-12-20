"""Collect the licenses from the exact installed wheels and media artifact."""
import hashlib
from importlib.metadata import distribution
from pathlib import Path
import re
import shutil
import ssl
import sys
from urllib.request import urlopen

out = Path("notices")
out.mkdir()
shutil.copy("LICENSE", out / "MultiStream-Studio-Pro-MIT.txt")
shutil.copytree("media/licenses", out / "FFmpeg")
shutil.copy(Path(sys.base_prefix) / "LICENSE.txt", out / "Python.txt")
shutil.copy("compiler/license.txt", out / "Inno-Setup.txt")
versions = [sys.version, ssl.OPENSSL_VERSION]
for name in ("customtkinter", "darkdetect", "packaging", "opencv-python", "Pillow",
             "psutil", "numpy", "sounddevice", "cffi", "pycparser"):
    dist = distribution(name)
    versions.append(f"{name} {dist.version}")
    matches = [p for p in dist.files if ".dist-info/" in p.as_posix()
               and re.search(r"license|copying|notice", p.as_posix(), re.I)]
    if not matches:
        raise RuntimeError(f"Missing license for {name}")
    for path in matches:
        destination = out / name / Path(*path.parts[1:])
        destination.parent.mkdir(exist_ok=True, parents=True)
        shutil.copy(dist.locate_file(path), destination)

for name, url, digest in [
    ("PortAudio", "PortAudio/portaudio/v19.7.0/LICENSE.txt", "ec52a1952d701f94e5135719a47376da4ee0b4a0201f1cafb49f61db6480ac3d"),
    ("Roboto", "googlefonts/roboto/main/LICENSE", "c71d239df91726fc519c6eb72d318ec65820627232b2f796219e87dcf35d0ab4"),
    ("Tcl", "tcltk/tcl/core-8-6-branch/license.terms", "c0a69a2bfd757361ec7e6143973b103c90409316b49e9c88db26ad6388e79f16"),
    ("Tk", "tcltk/tk/core-8-6-branch/license.terms", "2cde822b93ca16ae535c954b7dfe658b4ad10df2a193628d1b358f1765e8b198"),
]:
    with urlopen("https://raw.githubusercontent.com/" + url, timeout=40) as response:
        data = response.read()
    if hashlib.sha256(data).hexdigest() != digest:
        raise RuntimeError(f"Unexpected {name} license digest")
    (out / f"{name}.txt").write_bytes(data)
shutil.copy(out / "Roboto.txt", out / "OpenSSL-Apache-2.0.txt")
(out / "NOTICE.txt").write_text("""MultiStream Studio Pro 3.0.0 for Windows x64
Copyright (c) 2026 Framlit Labs. The desktop application is MIT licensed.
This distribution includes third-party software under separate terms.

FFmpeg 9.1 is a separate GPL v3 or later executable. See FFmpeg/FFmpeg.txt
and FFmpeg/COPYING.GPLv3. Download the exact corresponding sources and build
instructions at no charge from the same release as the installer and portable app:
https://github.com/framlitlabs/multistream-studio/releases/tag/v3.0.0
File: FFmpeg-9.1-Windows-x64-Source.tar.gz

The optional OpenCV FFmpeg plugin is excluded. OpenCV uses Windows Media
Foundation for local H.264 MP4 previews. The package includes PortAudio
without ASIO, Roboto (Copyright Google Inc., Apache 2.0), and OpenSSL
(Copyright The OpenSSL Project Authors, Apache 2.0). This software is
based in part on the work of the Independent JPEG Group.
Packaged with PyInstaller and Inno Setup by Jordan Russell and Martijn Laan.
Microsoft runtime components are provided under their respective terms.

""" + "\n".join(versions) + "\n", encoding="utf-8")
shutil.make_archive("Third-Party-Notices-3.0.0", "zip", ".", "notices")
