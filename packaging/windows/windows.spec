# Run from the checked-out v3.0.0 application root.
from pathlib import Path
from PyInstaller.utils.hooks import collect_data_files

root = Path.cwd()
name = "MultiStreamStudioPro"
assets = root / "installer" / "build"
a = Analysis(
    [str(root / "main.py")],
    pathex=[str(root)],
    binaries=[(str(root / "bin" / "ffmpeg.exe"), "bin")],
    datas=[(str(root / "assets" / "app.ico"), "assets"),
           (str(root / "notices"), "licenses"),
           (str(root / "LICENSE"), ".")] + collect_data_files("customtkinter"),
    hiddenimports=["sounddevice", "_sounddevice_data", "PIL._tkinter_finder"],
)

def include(item):
    path = Path(item[0]).name.lower()
    if path.startswith("opencv_videoio_ffmpeg"):
        return False
    if path.startswith("libportaudio"):
        return path == "libportaudio64bit.dll"
    return True

a.binaries = [t for t in a.binaries if include(t)]
a.datas = [t for t in a.datas if include(t)]
files = {Path(t[0]).name.lower() for t in a.binaries + a.datas}
assert "libportaudio64bit.dll" in files
assert "ffmpeg.exe" in files and "copying.gplv3" in files
pyz = PYZ(a.pure)
options = dict(console=False, upx=False, strip=False, icon=str(root / "assets" / "app.ico"),
               version=str(assets / "version_info.txt"))
desktop = EXE(pyz, a.scripts, [], exclude_binaries=True, name=name, **options)
bundle = COLLECT(desktop, a.binaries, a.datas, name=name, strip=False, upx=False)
portable = EXE(pyz, a.scripts, a.binaries, a.datas, [],
               name=name + "-Portable-3.0.0", **options)
