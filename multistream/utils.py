import json
import logging
import os
import re
import sys
import tempfile
from typing import Any

logger = logging.getLogger(__name__)

CONFIG_FILENAME = "streams_config.json"
APP_SETTINGS_FILENAME = "app_settings.json"

STREAM_OUTPUT_RESOLUTIONS: list[str] = [
    "Original",
    "480p (854x480)",
    "720p (1280x720)",
    "1080p (1920x1080)",
    "2K (2560x1440)",
    "4K (3840x2160)",
]

STREAM_OUTPUT_FPS_OPTIONS: list[str] = [
    "Original",
    "24 fps",
    "30 fps",
    "50 fps",
    "60 fps",
]

DEFAULT_APP_SETTINGS: dict[str, Any] = {
    "watchdog_enabled": True,
    "restart_delay": 3.0,
    "confirm_before_stop": False,
    "confirm_on_exit": True,
    "launch_multiview_on_startup": False,
    "default_rtmp_url": "rtmp://a.rtmp.youtube.com/live2",
    "default_loop": True,
    "theme_mode": "Dark",
    "accent_color": "Blue",
    "default_card_state": "Expanded",
    "preview_fps": 15,
    "audio_sample_rate": 44100,
    "audio_bitrate": "128k",
    "monitor_device": "Default System Output",
    "output_resolution": "1920x1080 (1080p Full HD)",
    "preview_quality": "854x480 (480p)",
    "hardware_accel": "Auto",
    "streaming_mode": "Direct Stream Copy (Zero CPU - Recommended)",
    "video_bitrate": "6000k",
    "video_encoder": "libx264",
    "keyframe_interval": 2,
    "show_stats_bar": True,
    "show_video_previews": True,
}

# Dual-mode (light_hex, dark_hex) UI palette tuples so CustomTkinter themes
# switch dynamically between Light, Dark, and System modes while preserving
# the Deep Obsidian broadcast studio dark palette verbatim.
THEME_BG = ("#F3F5F9", "#0B0D12")
THEME_SURFACE = ("#FFFFFF", "#14171F")
THEME_PANEL = ("#F8F9FC", "#101319")
THEME_PANEL_ALT = ("#F2F4F8", "#12161E")
THEME_BORDER = ("#E3E7EE", "#232836")
THEME_BORDER_STRONG = ("#CDD3DD", "#30374A")
THEME_NAV_ACTIVE = ("#EEF2FF", "#1C2235")
THEME_BTN_NEUTRAL = ("#F1F3F7", "#1B1F2A")
THEME_BTN_NEUTRAL_HOVER = ("#E4E8EF", "#262C3B")
THEME_TEXT_PRIMARY = ("#111827", "#F3F4F6")
THEME_TEXT_SECONDARY = ("#374151", "#C9CED8")
THEME_TEXT_MUTED = ("#6B7280", "#8B93A4")
THEME_SCROLL_BG = ("#F3F5F9", "#0E1118")
THEME_SCROLL_BTN = ("#CDD3DD", "#30374A")
THEME_SCROLL_BTN_HOVER = ("#9CA3AF", "#475069")

# Semantic action colours: solid for the primary action, soft tints for
# secondary ones so the header never looks like a row of flat colour slabs.
THEME_SUCCESS = ("#16A34A", "#16A34A")
THEME_SUCCESS_HOVER = ("#15803D", "#15803D")
THEME_SUCCESS_SOFT = ("#E8F7EE", "#0F2A1C")
THEME_SUCCESS_SOFT_HOVER = ("#D3F0DE", "#153823")
THEME_SUCCESS_TEXT = ("#15803D", "#4ADE80")
THEME_DANGER = ("#DC2626", "#DC2626")
THEME_DANGER_HOVER = ("#B91C1C", "#B91C1C")
THEME_DANGER_SOFT = ("#FDECEC", "#2A1316")
THEME_DANGER_SOFT_HOVER = ("#FAD7D7", "#3A181C")
THEME_DANGER_TEXT = ("#DC2626", "#F87171")

UI_FONT = "Segoe UI"


def apply_native_titlebar(window: Any, force_dark: bool = False) -> None:
    """Match the Windows 10/11 title bar to the app theme (no system accent bar)."""
    if sys.platform != "win32":
        return
    try:
        import ctypes

        window.update_idletasks()
        hwnd = ctypes.windll.user32.GetParent(window.winfo_id()) or window.winfo_id()
        dark = force_dark or is_dark_appearance()
        caption_hex = ("#0E1016" if force_dark else THEME_PANEL[1]) if dark else THEME_PANEL[0]
        text_hex = THEME_TEXT_PRIMARY[1] if dark else THEME_TEXT_PRIMARY[0]

        def _colorref(hex_str: str) -> ctypes.c_uint:
            r, g, b = int(hex_str[1:3], 16), int(hex_str[3:5], 16), int(hex_str[5:7], 16)
            return ctypes.c_uint(r | (g << 8) | (b << 16))

        dwm = ctypes.windll.dwmapi
        dark_flag = ctypes.c_int(1 if dark else 0)
        for attr in (20, 19):  # DWMWA_USE_IMMERSIVE_DARK_MODE (new / pre-20H1)
            if dwm.DwmSetWindowAttribute(hwnd, attr, ctypes.byref(dark_flag), 4) == 0:
                break
        caption = _colorref(caption_hex)
        text = _colorref(text_hex)
        border = _colorref(caption_hex)
        dwm.DwmSetWindowAttribute(hwnd, 35, ctypes.byref(caption), 4)  # caption colour
        dwm.DwmSetWindowAttribute(hwnd, 36, ctypes.byref(text), 4)  # caption text
        dwm.DwmSetWindowAttribute(hwnd, 34, ctypes.byref(border), 4)  # window border
    except Exception:
        logger.debug("Native title bar theming unavailable", exc_info=True)


def is_dark_appearance() -> bool:
    """Return True when the active CustomTkinter appearance resolves to Dark."""
    try:
        import customtkinter as ctk

        return str(ctk.get_appearance_mode()).strip().lower() == "dark"
    except Exception:
        return True


def get_accent_colors(accent_name: str = "Blue") -> dict[str, Any]:
    """Return dual-mode primary/hover/indicator tokens for the chosen accent color."""
    key = str(accent_name or "Blue").strip().lower()
    if key == "green":
        return {
            "primary": ("#059669", "#10B981"),
            "primary_hover": ("#047857", "#059669"),
            "indicator": ("#059669", "#10B981"),
            "text_accent": ("#047857", "#34D399"),
        }
    if key in ("dark-blue", "dark_blue", "darkblue"):
        return {
            "primary": ("#1E40AF", "#1D4ED8"),
            "primary_hover": ("#1E3A8A", "#1E40AF"),
            "indicator": ("#1D4ED8", "#3B82F6"),
            "text_accent": ("#1D4ED8", "#60A5FA"),
        }
    return {
        "primary": ("#2563EB", "#3B82F6"),
        "primary_hover": ("#1D4ED8", "#2563EB"),
        "indicator": ("#2563EB", "#3B82F6"),
        "text_accent": ("#2563EB", "#60A5FA"),
    }


def get_resource_path(relative_path: str) -> str:
    """Resolve the absolute path to a bundled resource file.

    Uses ``sys._MEIPASS`` when running inside a PyInstaller executable,
    otherwise resolves relative to the project root, regardless of working directory.
    """
    base_path = getattr(sys, "_MEIPASS", os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    return os.path.normpath(os.path.join(base_path, relative_path))


def get_ffmpeg_path() -> str:
    """Return the path to the bundled ``bin/ffmpeg.exe`` binary.

    Verifies that the executable exists at the resolved resource location
    and never falls back to the Windows system ``PATH``.
    """
    ffmpeg_path = get_resource_path("bin/ffmpeg.exe")
    if not os.path.isfile(ffmpeg_path):
        raise FileNotFoundError(
            f"Bundled FFmpeg binary not found at '{ffmpeg_path}'. "
            "Place ffmpeg.exe in the 'bin' directory next to the application."
        )
    return ffmpeg_path


APP_DATA_FOLDER_NAME = "MultiStream Studio Pro"


def _installed_data_dir(exe_dir: str) -> str:
    r"""%APPDATA%\\MultiStream Studio Pro, created on first use.

    If the user ran the portable exe before, its config files sitting next to the
    exe are copied over once so nothing is lost when switching to the installer.
    """
    root = os.environ.get("APPDATA") or os.path.expanduser("~")
    data_dir = os.path.join(root, APP_DATA_FOLDER_NAME)
    try:
        os.makedirs(data_dir, exist_ok=True)
        for name in (CONFIG_FILENAME, APP_SETTINGS_FILENAME):
            src = os.path.join(exe_dir, name)
            dst = os.path.join(data_dir, name)
            if os.path.isfile(src) and not os.path.exists(dst):
                import shutil

                shutil.copy2(src, dst)
    except OSError:
        pass
    return data_dir


def get_app_data_dir() -> str:
    """Return the directory containing the executable (or ``main.py``).

    Ensures persistent files such as ``streams_config.json`` are stored
    alongside the compiled ``.exe`` or the entry-point script.
    """
    if getattr(sys, "frozen", False):
        exe_dir = os.path.dirname(os.path.abspath(sys.executable))
        if os.path.isfile(os.path.join(exe_dir, "unins000.exe")):
            # Installed copy (Program Files is not writable and is replaced on every
            # upgrade): keep the user's streams and settings in %APPDATA% instead.
            return _installed_data_dir(exe_dir)
        return exe_dir

    return os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _get_config_path() -> str:
    """Return the full path to ``streams_config.json``."""
    return os.path.join(get_app_data_dir(), CONFIG_FILENAME)


def _read_json_file(file_path: str) -> Any:
    """Safely read and parse a UTF-8 JSON file, returning ``None`` on error."""
    try:
        with open(file_path, "r", encoding="utf-8") as file:
            content = file.read().strip()
            if not content:
                return None
            return json.loads(content)
    except FileNotFoundError:
        return None
    except (json.JSONDecodeError, OSError) as exc:
        logger.warning("Failed to load JSON from '%s': %s", file_path, exc)
        return None


def _write_json_file(file_path: str, data: Any) -> bool:
    """Safely write UTF-8 JSON to disk using an atomic temp-file replacement."""
    target_dir = os.path.dirname(file_path)
    temp_path: str | None = None
    try:
        os.makedirs(target_dir, exist_ok=True)
        fd, temp_path = tempfile.mkstemp(
            prefix=".tmp_",
            suffix=".json",
            dir=target_dir,
        )
        with os.fdopen(fd, "w", encoding="utf-8") as temp_file:
            json.dump(data, temp_file, indent=4, ensure_ascii=False)
            temp_file.write("\n")
        os.replace(temp_path, file_path)
        return True
    except (OSError, TypeError, ValueError) as exc:
        logger.error("Failed to save JSON to '%s': %s", file_path, exc)
        if temp_path and os.path.exists(temp_path):
            try:
                os.remove(temp_path)
            except OSError:
                pass
        return False


def parse_resolution_dimensions(label: str | None) -> tuple[int, int] | None:
    """Extract ``(width, height)`` from a resolution label, or ``None`` for Original."""
    lowered = (label or "").strip().lower()
    if not lowered or "source" in lowered or "original" in lowered:
        return None
    match = re.search(r"(\d{3,4})\s*[xX]\s*(\d{3,4})", label or "")
    if match:
        return int(match.group(1)), int(match.group(2))
    return None


def parse_fps_value(label: str | None) -> int | None:
    """Extract numeric FPS from labels like ``'30'`` or ``'30 fps'``, else ``None``."""
    lowered = (label or "").strip().lower()
    if not lowered or "source" in lowered or "original" in lowered:
        return None
    match = re.search(r"(\d+)", lowered)
    if match:
        val = int(match.group(1))
        return val if val > 0 else None
    return None


def format_short_resolution(value: Any) -> str:
    """Return compact resolution label (e.g. '1080p (1920x1080)' -> '1080p')."""
    text = str(value or "").strip()
    if not text or "source" in text.lower() or text.lower() == "original":
        return "Original"
    return text.split("(", 1)[0].strip() or "Original"


def normalize_output_resolution(value: Any) -> str:
    """Normalize resolution strings cleanly (migrating short/legacy formats)."""
    text = str(value or "").strip()
    if not text or "source" in text.lower() or text.lower() == "original":
        return "Original"
    if text in STREAM_OUTPUT_RESOLUTIONS:
        return text
    short = format_short_resolution(text).lower()
    for option in STREAM_OUTPUT_RESOLUTIONS:
        if format_short_resolution(option).lower() == short:
            return option
    return "Original"


def normalize_output_fps(value: Any) -> str:
    """Normalize FPS strings cleanly (migrating legacy 'Source' and bare numbers)."""
    text = str(value or "").strip()
    if not text or "source" in text.lower() or text.lower() == "original":
        return "Original"
    fps_val = parse_fps_value(text)
    if fps_val is not None:
        candidate = f"{fps_val} fps"
        if candidate in STREAM_OUTPUT_FPS_OPTIONS:
            return candidate
    return "Original"


def normalize_stream_entry(entry: dict[str, Any]) -> dict[str, Any]:
    """Ensure a stream config dictionary includes per-stream output defaults."""
    normalized = dict(entry)
    normalized["output_resolution"] = normalize_output_resolution(
        normalized.get("output_resolution")
    )
    normalized["output_fps"] = normalize_output_fps(normalized.get("output_fps"))
    return normalized


def load_streams_config() -> dict[str, Any]:
    """Load stream configurations from ``streams_config.json`` in UTF-8.

    Returns an empty dictionary if the file does not exist yet, is empty,
    or cannot be parsed as valid JSON.
    """
    data = _read_json_file(_get_config_path())
    if data is None:
        return {}
    result = data if isinstance(data, dict) else {"streams": data}
    if isinstance(result.get("streams"), list):
        result["streams"] = [
            normalize_stream_entry(item)
            for item in result["streams"]
            if isinstance(item, dict)
        ]
    return result


def save_streams_config(data: Any) -> bool:
    """Safely write stream configurations to ``streams_config.json`` in UTF-8."""
    return _write_json_file(_get_config_path(), data)


def load_app_settings() -> dict[str, Any]:
    """Load global application settings from ``app_settings.json`` in UTF-8."""
    settings = dict(DEFAULT_APP_SETTINGS)
    settings_path = os.path.join(get_app_data_dir(), APP_SETTINGS_FILENAME)
    loaded = _read_json_file(settings_path)
    if isinstance(loaded, dict):
        settings.update(loaded)
    return settings


def save_app_settings(data: dict[str, Any]) -> bool:
    """Safely write global application settings to ``app_settings.json`` in UTF-8."""
    settings_path = os.path.join(get_app_data_dir(), APP_SETTINGS_FILENAME)
    return _write_json_file(settings_path, data)


def create_trash_icon(
    size: tuple[int, int] = (18, 18),
    color: str = "#E5E7EB",
    light_color: str = "#475569",
) -> Any:
    """Draw a clean, anti-aliased trash bin ``CTkImage`` icon using Pillow."""
    import customtkinter as ctk
    from PIL import Image, ImageDraw

    def _render(stroke_color: str) -> Image.Image:
        scale = 4
        w, h = size[0] * scale, size[1] * scale
        img = Image.new("RGBA", (w, h), (0, 0, 0, 0))
        draw = ImageDraw.Draw(img)
        stroke = max(4, scale + 1)

        draw.rounded_rectangle(
            [int(w * 0.36), int(h * 0.10), int(w * 0.64), int(h * 0.22)],
            radius=3,
            outline=stroke_color,
            width=stroke,
        )
        draw.line(
            [(int(w * 0.16), int(h * 0.22)), (int(w * 0.84), int(h * 0.22))],
            fill=stroke_color,
            width=stroke + 1,
        )
        body_pts = [
            (int(w * 0.24), int(h * 0.26)),
            (int(w * 0.76), int(h * 0.26)),
            (int(w * 0.70), int(h * 0.86)),
            (int(w * 0.30), int(h * 0.86)),
            (int(w * 0.24), int(h * 0.26)),
        ]
        draw.line(body_pts, fill=stroke_color, width=stroke, joint="curve")
        draw.line(
            [(int(w * 0.42), int(h * 0.39)), (int(w * 0.43), int(h * 0.74))],
            fill=stroke_color,
            width=stroke,
        )
        draw.line(
            [(int(w * 0.58), int(h * 0.39)), (int(w * 0.57), int(h * 0.74))],
            fill=stroke_color,
            width=stroke,
        )
        resample = getattr(Image, "Resampling", Image).LANCZOS
        return img.resize(size, resample=resample)

    return ctk.CTkImage(
        light_image=_render(light_color),
        dark_image=_render(color),
        size=size,
    )


def create_speaker_icon(
    muted: bool = True,
    size: tuple[int, int] = (20, 20),
    color: str = "#E5E7EB",
    light_color: str | None = None,
) -> Any:
    """Draw a clean, anti-aliased speaker (muted/active) ``CTkImage`` icon."""
    import customtkinter as ctk
    from PIL import Image, ImageDraw

    resolved_light = light_color if light_color is not None else (
        "#FFFFFF" if color.upper() == "#FFFFFF" else "#334155"
    )

    def _render(fg: str) -> Image.Image:
        scale = 4
        w, h = size[0] * scale, size[1] * scale
        img = Image.new("RGBA", (w, h), (0, 0, 0, 0))
        draw = ImageDraw.Draw(img)
        stroke = max(4, scale + 1)

        cone = [
            (int(w * 0.14), int(h * 0.38)),
            (int(w * 0.32), int(h * 0.38)),
            (int(w * 0.52), int(h * 0.20)),
            (int(w * 0.52), int(h * 0.80)),
            (int(w * 0.32), int(h * 0.62)),
            (int(w * 0.14), int(h * 0.62)),
        ]
        draw.polygon(cone, fill=fg)

        if muted:
            slash_color = "#EF4444"
            draw.line(
                [(int(w * 0.63), int(h * 0.34)), (int(w * 0.87), int(h * 0.66))],
                fill=slash_color,
                width=stroke + 1,
            )
            draw.line(
                [(int(w * 0.87), int(h * 0.34)), (int(w * 0.63), int(h * 0.66))],
                fill=slash_color,
                width=stroke + 1,
            )
        else:
            draw.arc(
                [int(w * 0.44), int(h * 0.30), int(w * 0.72), int(h * 0.70)],
                start=-55,
                end=55,
                fill=fg,
                width=stroke,
            )
            draw.arc(
                [int(w * 0.48), int(h * 0.16), int(w * 0.90), int(h * 0.84)],
                start=-55,
                end=55,
                fill=fg,
                width=stroke,
            )
        resample = getattr(Image, "Resampling", Image).LANCZOS
        return img.resize(size, resample=resample)

    return ctk.CTkImage(
        light_image=_render(resolved_light),
        dark_image=_render(color),
        size=size,
    )


def create_logo_icon(size: tuple[int, int] = (32, 32)) -> Any:
    """Draw a glowing broadcast cyan-blue node logo icon."""
    import customtkinter as ctk
    from PIL import Image, ImageDraw

    scale = 4
    w, h = size[0] * scale, size[1] * scale
    img = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)

    # Outer soft cyan halo ring
    draw.ellipse(
        [int(w * 0.08), int(h * 0.08), int(w * 0.92), int(h * 0.92)],
        fill="#10253A",
        outline="#1D4ED8",
        width=max(3, scale),
    )
    draw.ellipse(
        [int(w * 0.22), int(h * 0.22), int(w * 0.78), int(h * 0.78)],
        fill="#0EA5E9",
    )
    draw.ellipse(
        [int(w * 0.36), int(h * 0.36), int(w * 0.64), int(h * 0.64)],
        fill="#BAE6FD",
    )

    resample = getattr(Image, "Resampling", Image).LANCZOS
    resized = img.resize(size, resample=resample)
    return ctk.CTkImage(light_image=resized, dark_image=resized, size=size)


def create_gear_icon(
    size: tuple[int, int] = (16, 16),
    color: str = "#9CA3AF",
    light_color: str = "#475569",
) -> Any:
    """Draw a clean crisp settings gear ``CTkImage`` icon."""
    import math
    import customtkinter as ctk
    from PIL import Image, ImageDraw

    def _render(fg: str) -> Image.Image:
        scale = 4
        w, h = size[0] * scale, size[1] * scale
        img = Image.new("RGBA", (w, h), (0, 0, 0, 0))
        draw = ImageDraw.Draw(img)
        cx, cy = w / 2.0, h / 2.0
        r_outer = w * 0.40
        r_inner = w * 0.28
        stroke = max(3, scale)

        for i in range(8):
            angle = (math.pi / 4.0) * i
            x0 = cx + math.cos(angle) * (r_inner - 1)
            y0 = cy + math.sin(angle) * (r_inner - 1)
            x1 = cx + math.cos(angle) * r_outer
            y1 = cy + math.sin(angle) * r_outer
            draw.line([(x0, y0), (x1, y1)], fill=fg, width=stroke + 2)

        draw.ellipse(
            [cx - r_inner, cy - r_inner, cx + r_inner, cy + r_inner],
            outline=fg,
            width=stroke,
        )
        r_hole = w * 0.11
        draw.ellipse(
            [cx - r_hole, cy - r_hole, cx + r_hole, cy + r_hole],
            outline=fg,
            width=max(2, stroke - 1),
        )
        resample = getattr(Image, "Resampling", Image).LANCZOS
        return img.resize(size, resample=resample)

    return ctk.CTkImage(
        light_image=_render(light_color),
        dark_image=_render(color),
        size=size,
    )


def create_folder_icon(
    size: tuple[int, int] = (16, 16),
    color: str = "#E5E7EB",
    light_color: str = "#334155",
) -> Any:
    """Draw a crisp media folder ``CTkImage`` icon."""
    import customtkinter as ctk
    from PIL import Image, ImageDraw

    def _render(fg: str, crease: str) -> Image.Image:
        scale = 4
        w, h = size[0] * scale, size[1] * scale
        img = Image.new("RGBA", (w, h), (0, 0, 0, 0))
        draw = ImageDraw.Draw(img)

        tab_pts = [
            (int(w * 0.10), int(h * 0.22)),
            (int(w * 0.42), int(h * 0.22)),
            (int(w * 0.50), int(h * 0.34)),
            (int(w * 0.90), int(h * 0.34)),
            (int(w * 0.90), int(h * 0.80)),
            (int(w * 0.10), int(h * 0.80)),
        ]
        draw.polygon(tab_pts, fill=fg)
        draw.line(
            [(int(w * 0.14), int(h * 0.42)), (int(w * 0.86), int(h * 0.42))],
            fill=crease,
            width=max(3, scale),
        )
        resample = getattr(Image, "Resampling", Image).LANCZOS
        return img.resize(size, resample=resample)

    return ctk.CTkImage(
        light_image=_render(light_color, "#CBD5E1"),
        dark_image=_render(color, "#1F2536"),
        size=size,
    )


def create_sidebar_icon(
    kind: str,
    size: tuple[int, int] = (18, 18),
    color: str = "#94A3B8",
    light_color: str = "#475569",
) -> Any:
    """Draw a crisp sidebar navigation ``CTkImage`` icon."""
    import customtkinter as ctk
    from PIL import Image, ImageDraw

    if kind == "settings":
        return create_gear_icon(size=size, color=color, light_color=light_color)

    def _render(fg: str) -> Image.Image:
        scale = 4
        w, h = size[0] * scale, size[1] * scale
        img = Image.new("RGBA", (w, h), (0, 0, 0, 0))
        draw = ImageDraw.Draw(img)
        stroke = max(3, scale)

        if kind == "dashboard":
            roof = [
                (int(w * 0.14), int(h * 0.48)),
                (int(w * 0.50), int(h * 0.16)),
                (int(w * 0.86), int(h * 0.48)),
            ]
            draw.line(roof, fill=fg, width=stroke + 1, joint="curve")
            draw.line(
                [
                    (int(w * 0.24), int(h * 0.42)),
                    (int(w * 0.24), int(h * 0.84)),
                    (int(w * 0.76), int(h * 0.84)),
                    (int(w * 0.76), int(h * 0.42)),
                ],
                fill=fg,
                width=stroke,
                joint="curve",
            )
        elif kind == "multiview":
            pad = int(w * 0.14)
            gap = int(w * 0.08)
            mid = w // 2
            boxes = [
                (pad, pad, mid - gap // 2, mid - gap // 2),
                (mid + gap // 2, pad, w - pad, mid - gap // 2),
                (pad, mid + gap // 2, mid - gap // 2, h - pad),
                (mid + gap // 2, mid + gap // 2, w - pad, h - pad),
            ]
            for bx0, by0, bx1, by1 in boxes:
                draw.rounded_rectangle(
                    [bx0, by0, bx1, by1], radius=3, outline=fg, width=stroke
                )
        elif kind == "audio":
            for x_frac, knob_y in ((0.24, 0.36), (0.50, 0.64), (0.76, 0.44)):
                cx = int(w * x_frac)
                draw.line(
                    [(cx, int(h * 0.16)), (cx, int(h * 0.84))],
                    fill=fg,
                    width=stroke,
                )
                ky = int(h * knob_y)
                draw.line(
                    [(cx - int(w * 0.09), ky), (cx + int(w * 0.09), ky)],
                    fill=fg,
                    width=stroke + 2,
                )
        elif kind == "profiles":
            for y0_f, y1_f in ((0.18, 0.44), (0.56, 0.82)):
                draw.rounded_rectangle(
                    [int(w * 0.14), int(h * y0_f), int(w * 0.86), int(h * y1_f)],
                    radius=4,
                    outline=fg,
                    width=stroke,
                )
                cy = int(h * (y0_f + y1_f) / 2.0)
                draw.ellipse(
                    [int(w * 0.24), cy - 3, int(w * 0.24) + 6, cy + 3],
                    fill=fg,
                )

        resample = getattr(Image, "Resampling", Image).LANCZOS
        return img.resize(size, resample=resample)

    return ctk.CTkImage(
        light_image=_render(light_color),
        dark_image=_render(color),
        size=size,
    )


def create_stop_icon(
    size: tuple[int, int] = (11, 11),
    color: str = "#FFFFFF",
    light_color: str | None = None,
) -> Any:
    """Draw a centered crisp square stop ``CTkImage`` icon aligned to text cap-height."""
    import customtkinter as ctk
    from PIL import Image, ImageDraw

    resolved_light = light_color if light_color is not None else color

    def _render(fg: str) -> Image.Image:
        scale = 4
        w, h = size[0] * scale, size[1] * scale
        img = Image.new("RGBA", (w, h), (0, 0, 0, 0))
        draw = ImageDraw.Draw(img)
        draw.rounded_rectangle(
            [int(w * 0.14), int(h * 0.12), int(w * 0.86), int(h * 0.84)],
            radius=max(2, scale),
            fill=fg,
        )
        resample = getattr(Image, "Resampling", Image).LANCZOS
        return img.resize(size, resample=resample)

    return ctk.CTkImage(
        light_image=_render(resolved_light),
        dark_image=_render(color),
        size=size,
    )


def create_chevron_icon(
    direction: str = "down",
    size: tuple[int, int] = (14, 14),
    color: str = "#94A3B8",
    light_color: str = "#475569",
) -> Any:
    """Draw a smooth anti-aliased chevron ('up', 'down', 'right') ``CTkImage``."""
    import customtkinter as ctk
    from PIL import Image, ImageDraw

    def _render(fg: str) -> Image.Image:
        scale = 4
        w, h = size[0] * scale, size[1] * scale
        img = Image.new("RGBA", (w, h), (0, 0, 0, 0))
        draw = ImageDraw.Draw(img)
        stroke = max(5, scale + 2)
        if direction == "up":
            pts = [
                (int(w * 0.22), int(h * 0.62)),
                (int(w * 0.50), int(h * 0.34)),
                (int(w * 0.78), int(h * 0.62)),
            ]
        elif direction == "right":
            pts = [
                (int(w * 0.36), int(h * 0.22)),
                (int(w * 0.66), int(h * 0.50)),
                (int(w * 0.36), int(h * 0.78)),
            ]
        else:
            pts = [
                (int(w * 0.22), int(h * 0.36)),
                (int(w * 0.50), int(h * 0.64)),
                (int(w * 0.78), int(h * 0.36)),
            ]
        draw.line(pts, fill=fg, width=stroke, joint="curve")
        resample = getattr(Image, "Resampling", Image).LANCZOS
        return img.resize(size, resample=resample)

    return ctk.CTkImage(
        light_image=_render(light_color),
        dark_image=_render(color),
        size=size,
    )


_PILL_IMAGE_CACHE: dict[tuple[int, int, str, str], tuple[Any, Any]] = {}


def _get_pill_toggle_images(
    pill_size: tuple[int, int] = (62, 26),
    on_color: str = "#2563EB",
    off_color: str = "#EF4444",
) -> tuple[Any, Any]:
    """Build or return cached 4x anti-aliased ON/OFF pill ``CTkImage`` pair."""
    import customtkinter as ctk
    from PIL import Image, ImageDraw, ImageFont

    key = (pill_size[0], pill_size[1], on_color, off_color)
    cached = _PILL_IMAGE_CACHE.get(key)
    if cached is not None:
        return cached

    scale = 4
    pw, ph = pill_size[0] * scale, pill_size[1] * scale
    pad = 3 * scale
    radius = ph // 2
    knob_d = ph - (2 * pad)
    resample = getattr(Image, "Resampling", Image).LANCZOS

    try:
        font = ImageFont.truetype("segoeuib.ttf", int(ph * 0.41))
    except Exception:
        font = ImageFont.load_default()

    def _render_state(is_on: bool) -> Any:
        img = Image.new("RGBA", (pw, ph), (0, 0, 0, 0))
        draw = ImageDraw.Draw(img)
        bg = on_color if is_on else off_color
        draw.rounded_rectangle([0, 0, pw - 1, ph - 1], radius=radius, fill=bg)

        if is_on:
            kx0 = pw - pad - knob_d
            ky0 = pad
            draw.ellipse([kx0, ky0, kx0 + knob_d, ky0 + knob_d], fill="#FFFFFF")
            label_cx = (pad + kx0) / 2.0 + scale
            label_cy = ph / 2.0
            draw.text((label_cx, label_cy), "ON", fill="#FFFFFF", font=font, anchor="mm")
        else:
            kx0 = pad
            ky0 = pad
            draw.ellipse([kx0, ky0, kx0 + knob_d, ky0 + knob_d], fill="#FFFFFF")
            label_cx = (kx0 + knob_d + pw - pad) / 2.0 - scale
            label_cy = ph / 2.0
            draw.text((label_cx, label_cy), "OFF", fill="#FFFFFF", font=font, anchor="mm")

        resized = img.resize(pill_size, resample=resample)
        return ctk.CTkImage(light_image=resized, dark_image=resized, size=pill_size)

    pair = (_render_state(True), _render_state(False))
    _PILL_IMAGE_CACHE[key] = pair
    return pair


def create_pill_toggle_switch_class() -> type:
    """Return a clean capsule PillToggleSwitch class built on CustomTkinter."""
    import tkinter as tk
    import customtkinter as ctk

    class PillToggleSwitch(ctk.CTkFrame):
        """Capsule pill toggle switch with white circular knob and ON/OFF label inside."""

        def __init__(
            self,
            master: Any,
            text: str = "",
            variable: Any = None,
            onvalue: Any = True,
            offvalue: Any = False,
            command: Any = None,
            on_color: str = "#2563EB",
            off_color: str = "#EF4444",
            pill_size: tuple[int, int] = (62, 26),
            text_color: Any = THEME_TEXT_PRIMARY,
            font: Any = None,
            **_ignored: Any,
        ) -> None:
            super().__init__(master, fg_color="transparent", corner_radius=0, border_width=0)
            self._variable = variable
            self._onvalue = onvalue
            self._offvalue = offvalue
            self._command = command
            self._on_color = on_color
            self._off_color = off_color
            self._enabled = True
            self._trace_id: str | None = None
            self._syncing_var = False

            if variable is not None:
                self._state = variable.get() == onvalue
            else:
                self._state = False

            self._img_on, self._img_off = _get_pill_toggle_images(
                pill_size=pill_size, on_color=on_color, off_color=off_color
            )

            self._pill_label = ctk.CTkLabel(
                self,
                text="",
                image=self._img_on if self._state else self._img_off,
                width=pill_size[0],
                height=pill_size[1],
                cursor="hand2",
            )
            self._pill_label.pack(side="left")
            self._pill_label.bind("<Button-1>", self._on_click)

            self._text_str = text
            self._text_label: Any = None
            if text:
                lbl_font = font or ctk.CTkFont(family="Segoe UI", size=13, weight="bold")
                self._text_label = ctk.CTkLabel(
                    self,
                    text=text,
                    text_color=text_color,
                    font=lbl_font,
                    cursor="hand2",
                )
                self._text_label.pack(side="left", padx=(8, 0))
                self._text_label.bind("<Button-1>", self._on_click)

            if self._variable is not None:
                try:
                    self._trace_id = self._variable.trace_add("write", self._on_var_write)
                except Exception:
                    self._trace_id = None

        def _on_var_write(self, *_args: Any) -> None:
            if self._syncing_var or self._variable is None:
                return
            try:
                new_state = self._variable.get() == self._onvalue
                if new_state != self._state:
                    self._state = new_state
                    self._refresh_visual()
            except Exception:
                pass

        def _refresh_visual(self) -> None:
            try:
                if self.winfo_exists():
                    self._pill_label.configure(
                        image=self._img_on if self._state else self._img_off
                    )
            except tk.TclError:
                pass

        def _sync_variable(self) -> None:
            if self._variable is not None:
                self._syncing_var = True
                try:
                    self._variable.set(self._onvalue if self._state else self._offvalue)
                finally:
                    self._syncing_var = False

        def _on_click(self, _event: Any = None) -> None:
            if not self._enabled:
                return
            self._state = not self._state
            self._sync_variable()
            self._refresh_visual()
            if self._command is not None:
                self._command()

        def get(self) -> Any:
            return self._onvalue if self._state else self._offvalue

        def select(self) -> None:
            self._state = True
            self._sync_variable()
            self._refresh_visual()

        def deselect(self) -> None:
            self._state = False
            self._sync_variable()
            self._refresh_visual()

        def configure(self, require_redraw: bool = False, **kwargs: Any) -> None:
            if "text" in kwargs:
                self._text_str = str(kwargs.pop("text"))
                if self._text_label is not None:
                    self._text_label.configure(text=self._text_str)
            if "text_color" in kwargs:
                tc = kwargs.pop("text_color")
                if self._text_label is not None:
                    self._text_label.configure(text_color=tc)
            if "state" in kwargs:
                self._enabled = str(kwargs.pop("state")) != "disabled"
            if "command" in kwargs:
                self._command = kwargs.pop("command")
            if kwargs:
                super().configure(require_redraw=require_redraw, **kwargs)

        def cget(self, attribute_name: str) -> Any:
            if attribute_name == "text":
                return self._text_str
            if attribute_name == "on_color":
                return self._on_color
            if attribute_name == "off_color":
                return self._off_color
            return super().cget(attribute_name)

        def destroy(self) -> None:
            if self._variable is not None and self._trace_id is not None:
                try:
                    self._variable.trace_remove("write", self._trace_id)
                except Exception:
                    pass
                self._trace_id = None
            super().destroy()

    return PillToggleSwitch


PillToggleSwitch = create_pill_toggle_switch_class()


def create_display_mapped_option_menu_class() -> type:
    """Create a sleek themed selector widget with crisp small chevron & themed popup."""
    import tkinter as tk
    import customtkinter as ctk

    class _ThemedSelectPopup(ctk.CTkToplevel):
        """Modern theme-matched rounded dropdown popup for DisplayMappedOptionMenu."""

        def __init__(
            self,
            anchor_widget: "DisplayMappedOptionMenu",
            values: list[str],
            current_value: str,
            on_select: Any,
            on_close: Any,
            dropdown_font: Any = None,
            min_width: int = 140,
        ) -> None:
            master_top = anchor_widget.winfo_toplevel()
            super().__init__(master_top)
            self.withdraw()
            self.overrideredirect(True)
            self.configure(fg_color=THEME_SURFACE)
            self.transient(master_top)
            try:
                self.attributes("-topmost", True)
            except Exception:
                pass

            self._closed = False
            self._on_close = on_close

            card = ctk.CTkFrame(
                self,
                fg_color=THEME_SURFACE,
                corner_radius=6,
                border_width=1,
                border_color=THEME_BORDER_STRONG,
            )
            card.pack(fill="both", expand=True)

            inner = ctk.CTkFrame(card, fg_color="transparent")
            inner.pack(fill="both", expand=True, padx=5, pady=5)

            item_font = dropdown_font or ctk.CTkFont(family="Segoe UI", size=13, weight="normal")
            active_font = ctk.CTkFont(family="Segoe UI", size=13, weight="bold")
            btn_w = max(120, int(min_width) - 10)

            for val in values:
                is_selected = val == current_value
                prefix = "✓  " if is_selected else "     "

                def _pick(v: str = val) -> None:
                    self.close()
                    if on_select is not None:
                        on_select(v)

                ctk.CTkButton(
                    inner,
                    text=f"{prefix}{val}",
                    width=btn_w,
                    height=28,
                    corner_radius=5,
                    anchor="w",
                    fg_color=("#EFF6FF", "#1E293B") if is_selected else "transparent",
                    hover_color=("#DBEAFE", "#2563EB"),
                    text_color=("#1D4ED8", "#60A5FA") if is_selected else THEME_TEXT_PRIMARY,
                    font=active_font if is_selected else item_font,
                    command=_pick,
                ).pack(fill="x", pady=1)

            self.update_idletasks()
            anchor_x = anchor_widget.winfo_rootx()
            anchor_y = anchor_widget.winfo_rooty()
            anchor_w = anchor_widget.winfo_width()
            anchor_h = anchor_widget.winfo_height()
            req_w = self.winfo_reqwidth()
            req_h = self.winfo_reqheight()

            work_left, work_top = 0, 0
            work_right = self.winfo_screenwidth()
            work_bottom = self.winfo_screenheight()
            if sys.platform == "win32":
                try:
                    import ctypes
                    from ctypes import wintypes

                    class _MONITORINFO(ctypes.Structure):
                        _fields_ = [
                            ("cbSize", wintypes.DWORD),
                            ("rcMonitor", wintypes.RECT),
                            ("rcWork", wintypes.RECT),
                            ("dwFlags", wintypes.DWORD),
                        ]

                    pt = wintypes.POINT(anchor_x + max(1, anchor_w // 2), anchor_y + max(1, anchor_h // 2))
                    hmon = ctypes.windll.user32.MonitorFromPoint(pt, 2)
                    mi = _MONITORINFO()
                    mi.cbSize = ctypes.sizeof(_MONITORINFO)
                    if ctypes.windll.user32.GetMonitorInfoW(hmon, ctypes.byref(mi)):
                        work_left = int(mi.rcWork.left)
                        work_top = int(mi.rcWork.top)
                        work_right = int(mi.rcWork.right)
                        work_bottom = int(mi.rcWork.bottom)
                except Exception:
                    pass

            if anchor_x + req_w <= work_right - 6:
                x_pos = anchor_x
            else:
                x_pos = anchor_x + anchor_w - req_w
            x_pos = max(work_left + 6, min(x_pos, work_right - req_w - 6))

            y_below = anchor_y + anchor_h + 4
            if y_below + req_h <= work_bottom - 6:
                y_pos = y_below
            elif anchor_y - req_h - 4 >= work_top + 6:
                y_pos = anchor_y - req_h - 4
            else:
                y_pos = max(work_top + 6, work_bottom - req_h - 6)

            tk.Toplevel.wm_geometry(self, f"+{x_pos}+{y_pos}")
            self.deiconify()

            self.bind("<Escape>", lambda _e: self.close())
            self.bind("<FocusOut>", lambda _e: self.after(60, self._check_focus_close))
            self.after(20, self._focus_popup)

        def _focus_popup(self) -> None:
            if not self._closed and self.winfo_exists():
                try:
                    self.focus_force()
                except Exception:
                    pass

        def _check_focus_close(self) -> None:
            if self._closed or not self.winfo_exists():
                return
            try:
                focused = self.focus_get()
                if focused is None or focused.winfo_toplevel() is not self:
                    self.close()
            except Exception:
                self.close()

        def close(self) -> None:
            if self._closed:
                return
            self._closed = True
            try:
                self.destroy()
            except tk.TclError:
                pass
            if self._on_close is not None:
                self._on_close()

    class DisplayMappedOptionMenu(ctk.CTkFrame):
        """Themed dropdown pill: compact centered text, crisp 11px chevron, themed popup."""

        def __init__(
            self,
            master: Any,
            values: list[str] | None = None,
            variable: Any = None,
            display_formatter: Any = None,
            tooltip_formatter: Any = None,
            width: int = 114,
            height: int = 34,
            corner_radius: int = 6,
            fg_color: Any = THEME_PANEL,
            hover_fg_color: Any = ("#F1F5F9", "#161D2B"),
            border_color: Any = THEME_BORDER,
            hover_border_color: Any = THEME_BORDER_STRONG,
            text_color: Any = THEME_TEXT_PRIMARY,
            font: Any = None,
            dropdown_font: Any = None,
            popup_min_width: int = 0,
            command: Any = None,
            **_ignored: Any,
        ) -> None:
            super().__init__(
                master,
                width=width,
                height=height,
                corner_radius=corner_radius,
                border_width=1,
                border_color=border_color,
                fg_color=fg_color,
                cursor="hand2",
            )
            self.grid_propagate(False)
            self.grid_rowconfigure(0, weight=1)
            self.grid_columnconfigure(0, weight=1)
            self.grid_columnconfigure(1, weight=0)

            self._values: list[str] = list(values or [])
            self._variable = variable
            self._display_formatter = display_formatter or (lambda v: str(v))
            self._command = command
            self._dropdown_font = dropdown_font
            self._popup_min_width = int(popup_min_width) if popup_min_width else 0
            self._fg_normal = fg_color
            self._fg_hover = hover_fg_color
            self._border_normal = border_color
            self._border_hover = hover_border_color
            self._variable_callback_blocked = False
            self._enabled = True
            self._trace_id: str | None = None
            self._popup: _ThemedSelectPopup | None = None

            if self._variable is not None and str(self._variable.get() or "").strip():
                self._current_value = str(self._variable.get())
            elif self._values:
                self._current_value = self._values[0]
            else:
                self._current_value = ""

            self._text_label = ctk.CTkLabel(
                self,
                text=self._display_formatter(self._current_value),
                font=font or ctk.CTkFont(family="Segoe UI", size=13, weight="bold"),
                text_color=text_color,
                height=22,
                anchor="w",
                fg_color="transparent",
                cursor="hand2",
            )
            self._text_label.grid(row=0, column=0, padx=(12, 0), pady=4, sticky="ew")

            self._chevron_icon = create_chevron_icon(
                direction="down",
                size=(11, 11),
                color="#94A3B8",
                light_color="#475569",
            )
            self._arrow_label = ctk.CTkLabel(
                self,
                text="",
                image=self._chevron_icon,
                width=14,
                height=22,
                fg_color="transparent",
                cursor="hand2",
            )
            self._arrow_label.grid(row=0, column=1, padx=(2, 9), pady=4, sticky="e")

            if self._variable is not None:
                self._trace_id = self._variable.trace_add("write", self._variable_callback)

            for widget in (self, self._text_label, self._arrow_label):
                widget.bind("<Enter>", self._on_enter, add="+")
                widget.bind("<Leave>", self._on_leave, add="+")
                widget.bind("<Button-1>", self._on_toggle_popup, add="+")

        def _refresh_display_text(self) -> None:
            try:
                self._text_label.configure(
                    text=self._display_formatter(self._current_value),
                    anchor="w",
                )
            except tk.TclError:
                pass

        def _on_enter(self, _event: Any = None) -> None:
            try:
                super().configure(
                    fg_color=self._fg_hover,
                    border_color=self._border_hover,
                )
            except tk.TclError:
                pass

        def _on_leave(self, _event: Any = None) -> None:
            try:
                x, y = self.winfo_pointerxy()
                w = self.winfo_containing(x, y)
                if w is self or w is self._text_label or w is self._arrow_label:
                    return
            except Exception:
                pass
            if self._popup is None or not self._popup.winfo_exists():
                try:
                    super().configure(
                        fg_color=self._fg_normal,
                        border_color=self._border_normal,
                    )
                except tk.TclError:
                    pass

        def _on_toggle_popup(self, _event: Any = None) -> None:
            if not self._enabled:
                return
            if self._popup is not None and self._popup.winfo_exists():
                self._popup.close()
                self._popup = None
                return

            has_paren = any("(" in v for v in self._values)
            try:
                scale = max(0.75, float(self._get_widget_scaling()))
            except Exception:
                scale = 1.0
            anchor_logical_w = int(round(self.winfo_width() / scale))
            min_w = max(
                self._popup_min_width or (184 if has_paren else 128),
                anchor_logical_w,
            )
            self._popup = _ThemedSelectPopup(
                anchor_widget=self,
                values=self._values,
                current_value=self._current_value,
                on_select=self._dropdown_callback,
                on_close=self._on_popup_closed,
                dropdown_font=self._dropdown_font,
                min_width=min_w,
            )

        def _on_popup_closed(self) -> None:
            self._popup = None
            try:
                super().configure(
                    fg_color=self._fg_normal,
                    border_color=self._border_normal,
                )
            except tk.TclError:
                pass

        def get(self) -> str:
            return self._current_value

        def set(self, value: str) -> None:
            self._current_value = str(value)
            self._refresh_display_text()
            if self._variable is not None:
                self._variable_callback_blocked = True
                try:
                    self._variable.set(self._current_value)
                finally:
                    self._variable_callback_blocked = False

        def _dropdown_callback(self, value: str) -> None:
            self.set(value)
            if self._command is not None:
                self._command(self._current_value)

        def _variable_callback(self, _var_name: Any, _index: Any, _mode: Any) -> None:
            if not self._variable_callback_blocked and self._variable is not None:
                self._current_value = str(self._variable.get())
                self._refresh_display_text()

        def cget(self, attribute_name: str) -> Any:
            if attribute_name == "values":
                return list(self._values)
            return super().cget(attribute_name)

        def configure(self, require_redraw: bool = False, **kwargs: Any) -> None:
            if "values" in kwargs:
                self._values = list(kwargs.pop("values") or [])
            if "command" in kwargs:
                self._command = kwargs.pop("command")
            if "state" in kwargs:
                self._enabled = str(kwargs.pop("state")) != "disabled"
            if kwargs:
                super().configure(require_redraw=require_redraw, **kwargs)

        def destroy(self) -> None:
            if self._popup is not None:
                try:
                    self._popup.close()
                except Exception:
                    pass
                self._popup = None
            if self._variable is not None and self._trace_id is not None:
                try:
                    self._variable.trace_remove("write", self._trace_id)
                except Exception:
                    pass
                self._trace_id = None
            super().destroy()

    return DisplayMappedOptionMenu


DisplayMappedOptionMenu = create_display_mapped_option_menu_class()


_CRISP_BORDERS_INSTALLED = False


def install_crisp_borders() -> None:
    """Patch CustomTkinter's DrawEngine globally for pixel-exact strokes & smooth AA corners.

    Replaces CustomTkinter's default ``font_shapes`` rounded-rect drawing (which floors
    dimensions to even numbers and relies on TrueType font glyphs that clip or thicken
    unevenly on Windows DPI scaling) with a 9-slice renderer:
    - Straight edges & center fill: exact integer-pixel Canvas rectangles (top == bottom == left == right)
    - Rounded corners: 4x supersampled Pillow ``BOX``-downsampled RGBA corner sprites
    - Actual canvas pixel dimensions (``winfo_width() x winfo_height()``) when mapped
    """
    global _CRISP_BORDERS_INSTALLED
    if _CRISP_BORDERS_INSTALLED:
        return

    import functools
    import tkinter as tk
    import customtkinter as ctk
    from PIL import Image, ImageDraw, ImageTk

    @functools.lru_cache(maxsize=512)
    def _render_pil_corners(
        s: int,
        r: int,
        bw: int,
        fg_rgb: tuple[int, int, int],
        bd_rgb: tuple[int, int, int] | None,
    ) -> tuple[Image.Image, Image.Image, Image.Image, Image.Image]:
        scale = 4
        dim = 2 * s * scale
        img = Image.new("RGBA", (dim, dim), (0, 0, 0, 0))
        draw = ImageDraw.Draw(img)
        fill_rgba = (*fg_rgb, 255)
        if bw > 0 and bd_rgb is not None:
            outline_rgba: tuple[int, int, int, int] | None = (*bd_rgb, 255)
            stroke_w = bw * scale
        else:
            outline_rgba = None
            stroke_w = 0
        draw.rounded_rectangle(
            [0, 0, dim - 1, dim - 1],
            radius=r * scale,
            fill=fill_rgba,
            outline=outline_rgba,
            width=stroke_w,
        )
        small = img.resize((2 * s, 2 * s), Image.Resampling.BOX)
        return (
            small.crop((0, 0, s, s)),
            small.crop((s, 0, 2 * s, s)),
            small.crop((s, s, 2 * s, 2 * s)),
            small.crop((0, s, s, 2 * s)),
        )

    def _color_to_rgb(canvas: tk.Canvas, color_val: str) -> tuple[int, int, int] | None:
        if not color_val or color_val == "transparent":
            return None
        s = str(color_val).strip()
        if len(s) == 7 and s.startswith("#"):
            try:
                return int(s[1:3], 16), int(s[3:5], 16), int(s[5:7], 16)
            except ValueError:
                pass
        try:
            r16, g16, b16 = canvas.winfo_rgb(s)
            return r16 >> 8, g16 >> 8, b16 >> 8
        except tk.TclError:
            return None

    def _get_tk_corners(
        canvas: tk.Canvas,
        s: int,
        r: int,
        bw: int,
        fg_rgb: tuple[int, int, int],
        bd_rgb: tuple[int, int, int] | None,
    ) -> tuple[Any, Any, Any, Any]:
        root = canvas._root()
        cache = getattr(root, "_crisp_tk_cache", None)
        if cache is None:
            cache = {}
            setattr(root, "_crisp_tk_cache", cache)
        key = (s, r, bw, fg_rgb, bd_rgb)
        cached = cache.get(key)
        if cached is not None:
            return cached
        pil_tl, pil_tr, pil_br, pil_bl = _render_pil_corners(s, r, bw, fg_rgb, bd_rgb)
        tk_quad = (
            ImageTk.PhotoImage(pil_tl, master=root),
            ImageTk.PhotoImage(pil_tr, master=root),
            ImageTk.PhotoImage(pil_br, master=root),
            ImageTk.PhotoImage(pil_bl, master=root),
        )
        if len(cache) > 1024:
            cache.clear()
        cache[key] = tk_quad
        return tk_quad

    def _sync_crisp_items(canvas: tk.Canvas) -> None:
        state = getattr(canvas, "_crisp_state", None)
        if not state or not canvas.winfo_exists():
            return

        w = state["w"]
        h = state["h"]
        r = min(state["r"], w // 2, h // 2)
        bw = min(state["bw"], w // 2, h // 2)
        s = min(max(r, bw), w // 2, h // 2) if r > 0 else 0

        fg_str = state.get("fg") or ""
        bd_str = state.get("bd") or ""

        # Apply straight border & inner rectangles
        if bw > 0 and bd_str:
            if w - 2 * s > 0:
                canvas.coords(state["b_top"], s, 0, w - s, bw)
                canvas.coords(state["b_bot"], s, h - bw, w - s, h)
            else:
                canvas.coords(state["b_top"], 0, 0, 0, 0)
                canvas.coords(state["b_bot"], 0, 0, 0, 0)
            if h - 2 * s > 0:
                canvas.coords(state["b_left"], 0, s, bw, h - s)
                canvas.coords(state["b_right"], w - bw, s, w, h - s)
            else:
                canvas.coords(state["b_left"], 0, 0, 0, 0)
                canvas.coords(state["b_right"], 0, 0, 0, 0)
            for bid in (state["b_top"], state["b_bot"], state["b_left"], state["b_right"]):
                canvas.itemconfigure(bid, fill=bd_str, state="normal")
        else:
            for bid in (state["b_top"], state["b_bot"], state["b_left"], state["b_right"]):
                canvas.coords(bid, 0, 0, 0, 0)
                canvas.itemconfigure(bid, state="hidden")

        if fg_str:
            if w - 2 * s > 0 and h - 2 * bw > 0:
                canvas.coords(state["i_h"], s, bw, w - s, h - bw)
                canvas.itemconfigure(state["i_h"], fill=fg_str, state="normal")
            else:
                canvas.coords(state["i_h"], 0, 0, 0, 0)
                canvas.itemconfigure(state["i_h"], state="hidden")
            if h - 2 * s > 0 and w - 2 * bw > 0:
                canvas.coords(state["i_v"], bw, s, w - bw, h - s)
                canvas.itemconfigure(state["i_v"], fill=fg_str, state="normal")
            else:
                canvas.coords(state["i_v"], 0, 0, 0, 0)
                canvas.itemconfigure(state["i_v"], state="hidden")
        else:
            canvas.itemconfigure(state["i_h"], state="hidden")
            canvas.itemconfigure(state["i_v"], state="hidden")

        # Apply 4 anti-aliased corner sprites
        fg_rgb = _color_to_rgb(canvas, fg_str)
        bd_rgb = _color_to_rgb(canvas, bd_str) if bw > 0 else None
        if s > 0 and fg_rgb is not None and (bw == 0 or bd_rgb is not None):
            tk_tl, tk_tr, tk_br, tk_bl = _get_tk_corners(canvas, s, r, bw, fg_rgb, bd_rgb)
            state["corner_refs"] = (tk_tl, tk_tr, tk_br, tk_bl)
            positions = (
                (state["c_tl"], 0, 0, tk_tl),
                (state["c_tr"], w - s, 0, tk_tr),
                (state["c_br"], w - s, h - s, tk_br),
                (state["c_bl"], 0, h - s, tk_bl),
            )
            for cid, cx, cy, photo in positions:
                canvas.coords(cid, cx, cy)
                canvas.itemconfigure(cid, image=photo, state="normal")
        else:
            for cid in (state["c_tl"], state["c_tr"], state["c_br"], state["c_bl"]):
                canvas.itemconfigure(cid, state="hidden")

    def _on_canvas_configure_crisp(event: tk.Event) -> None:
        canvas = event.widget
        state = getattr(canvas, "_crisp_state", None)
        if not state or not state.get("full_canvas"):
            return
        nw = int(getattr(event, "width", 0))
        nh = int(getattr(event, "height", 0))
        if nw > 1 and nh > 1 and (nw != state["w"] or nh != state["h"]):
            state["w"] = nw
            state["h"] = nh
            _sync_crisp_items(canvas)

    orig_draw_rounded_rect = ctk.DrawEngine.draw_rounded_rect_with_border
    orig_itemconfig = ctk.CTkCanvas.itemconfig

    def _crisp_draw_rounded_rect_with_border(
        self: Any,
        width: float | int,
        height: float | int,
        corner_radius: float | int,
        border_width: float | int,
        overwrite_preferred_drawing_method: str | None = None,
    ) -> bool:
        canvas = self._canvas
        if width < 6 or height < 6:
            return orig_draw_rounded_rect(
                self,
                width,
                height,
                corner_radius,
                border_width,
                overwrite_preferred_drawing_method=overwrite_preferred_drawing_method,
            )

        try:
            real_w = canvas.winfo_width()
            real_h = canvas.winfo_height()
        except tk.TclError:
            real_w, real_h = 1, 1

        is_checkbox = hasattr(getattr(canvas, "master", None), "_checkbox_width")
        if is_checkbox:
            w = max(2, int(round(width)))
            h = max(2, int(round(height)))
            full_canvas = False
        elif real_w > 1 and real_h > 1 and abs(real_w - width) <= 12 and abs(real_h - height) <= 12:
            w, h, full_canvas = real_w, real_h, True
        else:
            w = max(2, int(round(width)))
            h = max(2, int(round(height)))
            full_canvas = True

        r = max(0, int(round(corner_radius)))
        bw = max(0, int(round(border_width)))
        if border_width > 0 and bw == 0:
            bw = 1

        state = getattr(canvas, "_crisp_state", None)
        requires_recoloring = False
        if state is None:
            # Remove any legacy CTk vector shapes if present
            canvas.delete("border_parts")
            canvas.delete("inner_parts")
            state = {
                "w": w,
                "h": h,
                "r": r,
                "bw": bw,
                "full_canvas": full_canvas,
                "fg": None,
                "bd": None,
                "corner_refs": (),
                "b_top": canvas.create_rectangle(0, 0, 0, 0, width=0, tags=("_crisp_part", "_crisp_border")),
                "b_bot": canvas.create_rectangle(0, 0, 0, 0, width=0, tags=("_crisp_part", "_crisp_border")),
                "b_left": canvas.create_rectangle(0, 0, 0, 0, width=0, tags=("_crisp_part", "_crisp_border")),
                "b_right": canvas.create_rectangle(0, 0, 0, 0, width=0, tags=("_crisp_part", "_crisp_border")),
                "i_h": canvas.create_rectangle(0, 0, 0, 0, width=0, tags=("_crisp_part", "_crisp_inner")),
                "i_v": canvas.create_rectangle(0, 0, 0, 0, width=0, tags=("_crisp_part", "_crisp_inner")),
                "c_tl": canvas.create_image(0, 0, anchor="nw", tags=("_crisp_part", "_crisp_corner")),
                "c_tr": canvas.create_image(0, 0, anchor="nw", tags=("_crisp_part", "_crisp_corner")),
                "c_br": canvas.create_image(0, 0, anchor="nw", tags=("_crisp_part", "_crisp_corner")),
                "c_bl": canvas.create_image(0, 0, anchor="nw", tags=("_crisp_part", "_crisp_corner")),
            }
            setattr(canvas, "_crisp_state", state)
            canvas.tag_lower("_crisp_part")
            if not getattr(canvas, "_crisp_configure_bound", False):
                canvas.bind("<Configure>", _on_canvas_configure_crisp, add="+")
                setattr(canvas, "_crisp_configure_bound", True)
            requires_recoloring = True
        else:
            if state["r"] != r or state["bw"] != bw:
                requires_recoloring = True
            state["w"] = w
            state["h"] = h
            state["r"] = r
            state["bw"] = bw
            state["full_canvas"] = full_canvas

        _sync_crisp_items(canvas)
        return requires_recoloring

    def _crisp_itemconfig(self: Any, tagOrId: Any, *args: Any, **kwargs: Any) -> Any:
        state = getattr(self, "_crisp_state", None)
        if state is not None and tagOrId in ("inner_parts", "border_parts"):
            color = kwargs.get("fill") or kwargs.get("outline")
            if color is not None:
                if tagOrId == "inner_parts":
                    if state.get("fg") != color:
                        state["fg"] = color
                        _sync_crisp_items(self)
                else:
                    if state.get("bd") != color:
                        state["bd"] = color
                        _sync_crisp_items(self)
            return None
        return orig_itemconfig(self, tagOrId, *args, **kwargs)

    ctk.DrawEngine.draw_rounded_rect_with_border = _crisp_draw_rounded_rect_with_border
    ctk.CTkCanvas.itemconfig = _crisp_itemconfig
    _CRISP_BORDERS_INSTALLED = True


install_crisp_borders()
