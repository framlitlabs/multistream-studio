"""Generate the app icon, themed installer artwork and the exe version resource.

Run by build_exe.bat:  python installer\\make_assets.py <version>
Outputs (all regenerated every build):
  assets\\app.ico                      app / exe / shortcut icon
  installer\\build\\wizard_*.bmp        side banner (welcome / finish pages)
  installer\\build\\small_*.bmp         top-right logo on inner pages
  installer\\build\\version_info.txt    PyInstaller --version-file
"""

from __future__ import annotations

import os
import sys

from PIL import Image, ImageDraw, ImageFilter, ImageFont

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT = os.path.join(ROOT, "installer", "build")
ASSETS = os.path.join(ROOT, "assets")

# App palette (utils.py): dark BG / surface, light BG, blue accent.
DARK_BG = (11, 13, 18)
DARK_SURFACE = (20, 23, 31)
LIGHT_BG = (243, 245, 249)
LIGHT_SURFACE = (255, 255, 255)
ACCENT = (59, 130, 246)
ACCENT_DEEP = (37, 99, 235)


def _logo(size: int) -> Image.Image:
    """Same broadcast-node mark as utils.create_logo_icon, drawn at any size."""
    s = 4
    w = size * s
    img = Image.new("RGBA", (w, w), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    d.ellipse([w * 0.06, w * 0.06, w * 0.94, w * 0.94], fill="#10253A", outline="#1D4ED8",
              width=max(3, int(w * 0.035)))
    d.ellipse([w * 0.22, w * 0.22, w * 0.78, w * 0.78], fill="#0EA5E9")
    d.ellipse([w * 0.36, w * 0.36, w * 0.64, w * 0.64], fill="#BAE6FD")
    return img.resize((size, size), Image.LANCZOS)


def _font(size: int, bold: bool = True) -> ImageFont.FreeTypeFont:
    name = "segoeuib.ttf" if bold else "segoeui.ttf"
    try:
        return ImageFont.truetype(os.path.join(os.environ.get("WINDIR", r"C:\Windows"), "Fonts", name), size)
    except OSError:
        return ImageFont.load_default()


def make_icon() -> str:
    os.makedirs(ASSETS, exist_ok=True)
    path = os.path.join(ASSETS, "app.ico")
    sizes = [16, 20, 24, 32, 40, 48, 64, 128, 256]
    _logo(256).save(path, sizes=[(s, s) for s in sizes])
    return path


def _banner(w: int, h: int, dark: bool, version: str) -> Image.Image:
    bg = DARK_BG if dark else LIGHT_BG
    img = Image.new("RGB", (w, h), bg)
    # soft blue glow behind the logo
    glow = Image.new("RGB", (w, h), bg)
    gd = ImageDraw.Draw(glow)
    r = int(w * 0.62)
    cx, cy = w // 2, int(h * 0.34)
    gd.ellipse([cx - r, cy - r, cx + r, cy + r], fill=ACCENT_DEEP if dark else (191, 219, 254))
    glow = glow.filter(ImageFilter.GaussianBlur(w * 0.28))
    img = Image.blend(img, glow, 0.45 if dark else 0.55)
    d = ImageDraw.Draw(img)
    logo = _logo(int(w * 0.46))
    img.paste(logo, (cx - logo.width // 2, cy - logo.height // 2), logo)
    fg = (243, 244, 246) if dark else (17, 24, 39)
    muted = (139, 147, 164) if dark else (107, 114, 128)
    y = int(h * 0.56)
    for text, size, col in (("MultiStream", 0.135, fg), ("Studio Pro", 0.135, fg)):
        f = _font(int(w * size))
        tw = d.textlength(text, font=f)
        d.text(((w - tw) / 2, y), text, font=f, fill=col)
        y += int(w * size * 1.25)
    f = _font(int(w * 0.068), bold=False)
    for line in ("Multi-RTMP", "Broadcast Station"):
        tw = d.textlength(line, font=f)
        d.text(((w - tw) / 2, y + int(w * 0.03)), line, font=f, fill=muted)
        y += int(w * 0.09)
    # version pill
    f = _font(int(w * 0.07))
    label = f"v{version}"
    tw = d.textlength(label, font=f)
    ph, pw = int(w * 0.12), int(tw + w * 0.12)
    px, py = (w - pw) // 2, int(h * 0.9)
    d.rounded_rectangle([px, py, px + pw, py + ph], radius=ph // 2, fill=ACCENT_DEEP)
    d.text((px + (pw - tw) / 2, py + ph * 0.1), label, font=f, fill=(255, 255, 255))
    return img


def _small(size: int, dark: bool) -> Image.Image:
    img = Image.new("RGB", (size, size), DARK_SURFACE if dark else LIGHT_SURFACE)
    logo = _logo(int(size * 0.86))
    off = (size - logo.width) // 2
    img.paste(logo, (off, off), logo)
    return img


def make_wizard_images(version: str) -> None:
    os.makedirs(OUT, exist_ok=True)
    # Inno Setup picks the best match for the user's DPI (100/125/150/175/200%).
    for pct in (100, 125, 150, 175, 200):
        bw, bh = round(164 * pct / 100), round(314 * pct / 100)
        sw = round(55 * pct / 100)
        for dark in (True, False):
            tag = "dark" if dark else "light"
            _banner(bw, bh, dark, version).save(os.path.join(OUT, f"wizard_{tag}_{pct}.bmp"))
            _small(sw, dark).save(os.path.join(OUT, f"small_{tag}_{pct}.bmp"))


def make_version_info(version: str) -> None:
    parts = [int(p) for p in (version.split(".") + ["0", "0", "0"])[:4]]
    t = tuple(parts)
    text = f"""VSVersionInfo(
  ffi=FixedFileInfo(filevers={t}, prodvers={t}, mask=0x3f, flags=0x0, OS=0x40004,
                    fileType=0x1, subtype=0x0, date=(0, 0)),
  kids=[
    StringFileInfo([StringTable('040904B0', [
      StringStruct('CompanyName', 'MultiStream Studio'),
      StringStruct('FileDescription', 'MultiStream Studio Pro'),
      StringStruct('FileVersion', '{version}'),
      StringStruct('InternalName', 'MultiStreamStudioPro'),
      StringStruct('OriginalFilename', 'MultiStreamStudioPro.exe'),
      StringStruct('ProductName', 'MultiStream Studio Pro'),
      StringStruct('ProductVersion', '{version}')])]),
    VarFileInfo([VarStruct('Translation', [1033, 1200])])
  ]
)
"""
    with open(os.path.join(OUT, "version_info.txt"), "w", encoding="utf-8") as fh:
        fh.write(text)


if __name__ == "__main__":
    ver = sys.argv[1] if len(sys.argv) > 1 else "0.0.0"
    print("icon:", make_icon())
    make_wizard_images(ver)
    make_version_info(ver)
    print("wizard images + version info ->", OUT)
