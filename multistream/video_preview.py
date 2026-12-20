import ctypes
import logging
import math
import os
import re
import subprocess
import sys
import threading
import time
import tkinter as tk
from tkinter import messagebox
from typing import Any, Callable

import customtkinter as ctk
import cv2
import numpy as np
from PIL import Image, ImageTk

from .utils import (
    THEME_BORDER,
    THEME_BORDER_STRONG,
    THEME_BTN_NEUTRAL,
    THEME_BTN_NEUTRAL_HOVER,
    THEME_PANEL,
    THEME_PANEL_ALT,
    THEME_SURFACE,
    THEME_TEXT_MUTED,
    THEME_TEXT_PRIMARY,
    THEME_TEXT_SECONDARY,
    PillToggleSwitch,
    create_speaker_icon,
    format_short_resolution,
    get_ffmpeg_path,
    is_dark_appearance,
    normalize_output_fps,
    normalize_output_resolution,
    parse_fps_value,
    parse_resolution_dimensions,
)

try:
    import sounddevice as sd
except Exception as exc:  # pragma: no cover - environment-dependent PortAudio import
    sd = None  # type: ignore[assignment]
    logging.getLogger(__name__).warning("sounddevice unavailable: %s", exc)

logger = logging.getLogger(__name__)

PREVIEW_WIDTH = 384
PREVIEW_HEIGHT = 216
MAX_PREVIEW_FPS = 15.0
FRAME_INTERVAL_MS = int(1000 / MAX_PREVIEW_FPS)

VU_HEIGHT = 154
VU_WIDTH = 106
VU_TOP_PAD = 8
VU_BOTTOM_PAD = 10
VU_UPDATE_MS = 50
MIN_DB = -60.0
MAX_DB = 0.0
GAIN_MIN_DB = -20.0
GAIN_MAX_DB = 20.0

AUDIO_SAMPLE_RATE = 44100
AUDIO_CHANNELS = 2
AUDIO_FRAME_BYTES = AUDIO_CHANNELS * 2  # s16le stereo = 4 bytes/frame
AUDIO_CHUNK_FRAMES = 2048
AUDIO_CHUNK_BYTES = AUDIO_CHUNK_FRAMES * AUDIO_FRAME_BYTES


def _db_to_meter_norm(db_val: float) -> float:
    """Map dB (-60..0) linearly to [0..1] for 0..-60 (6 dB step) meter scale."""
    db = max(MIN_DB, min(MAX_DB, float(db_val)))
    return (db - MIN_DB) / (MAX_DB - MIN_DB)


def _format_db(db_value: float) -> str:
    """Format a gain value in dB cleanly as ``0.0 dB`` / ``+6.0 dB``."""
    rounded = round(db_value, 1)
    if rounded == 0.0:
        return "0.0 dB"
    return f"{rounded:+.1f} dB"


class _OBSVerticalFader(tk.Canvas):
    """OBS-style vertical fader with tick marks, blue active track, and white pill thumb."""

    def __init__(
        self,
        master: Any,
        from_: float = GAIN_MIN_DB,
        to: float = GAIN_MAX_DB,
        height: int = VU_HEIGHT,
        width: int = 30,
        command: Callable[[float], None] | None = None,
    ) -> None:
        is_dark = is_dark_appearance()
        self._is_dark = is_dark
        super().__init__(
            master,
            width=width,
            height=height,
            bg="#0F131C" if is_dark else "#F8FAFC",
            highlightthickness=0,
            bd=0,
            cursor="hand2",
        )
        self._min_val = float(from_)
        self._max_val = float(to)
        self._value = 0.0
        self._command = command
        self._fader_w = width
        self._fader_h = height
        self._pad_y = 12
        self._track_cx = width // 2
        self._tick_items: list[int] = []

        self._draw_static_ticks()
        self._track_bg = self.create_rectangle(
            self._track_cx - 2,
            self._pad_y,
            self._track_cx + 2,
            self._fader_h - self._pad_y,
            fill="#2D364D" if self._is_dark else "#CBD5E1",
            width=0,
        )
        self._track_active = self.create_rectangle(
            self._track_cx - 2,
            self._fader_h // 2,
            self._track_cx + 2,
            self._fader_h - self._pad_y,
            fill="#2563EB",
            width=0,
        )
        self._thumb_items: list[int] = []
        self._redraw_thumb()

        self.bind("<Button-1>", self._on_press_or_drag)
        self.bind("<B1-Motion>", self._on_press_or_drag)
        self.bind("<Double-Button-1>", self._on_double_click)
        self.bind("<MouseWheel>", self._on_mouse_wheel)
        self.bind("<Configure>", self._on_configure)

    def _draw_static_ticks(self) -> None:
        for item_id in self._tick_items:
            self.delete(item_id)
        self._tick_items.clear()
        tick_color = "#3B455C" if self._is_dark else "#94A3B8"
        usable = self._fader_h - (2 * self._pad_y)
        for frac in (0.08, 0.20, 0.32, 0.44, 0.56, 0.68, 0.80, 0.92):
            y = self._pad_y + int(usable * frac)
            item_id = self.create_line(
                4, y, self._fader_w - 4, y, fill=tick_color, width=1
            )
            self._tick_items.append(item_id)
            self.tag_lower(item_id)

    def apply_theme(self, is_dark: bool) -> None:
        """Update canvas background, tick lines, track, and thumb for Light/Dark."""
        self._is_dark = bool(is_dark)
        try:
            self.configure(bg="#0F131C" if self._is_dark else "#F8FAFC")
            self.itemconfigure(
                self._track_bg,
                fill="#2D364D" if self._is_dark else "#CBD5E1",
            )
            self._draw_static_ticks()
            self._redraw_thumb()
        except tk.TclError:
            pass

    def _on_configure(self, event: tk.Event) -> None:
        new_h = int(getattr(event, "height", 0))
        if new_h < 60 or new_h == self._fader_h:
            return
        self._fader_h = new_h
        self._draw_static_ticks()
        self.coords(
            self._track_bg,
            self._track_cx - 2,
            self._pad_y,
            self._track_cx + 2,
            self._fader_h - self._pad_y,
        )
        self._redraw_thumb()

    def _value_to_y(self, val: float) -> float:
        norm = (val - self._min_val) / max(1e-6, self._max_val - self._min_val)
        norm = max(0.0, min(1.0, norm))
        usable = self._fader_h - (2 * self._pad_y)
        return (self._fader_h - self._pad_y) - (norm * usable)

    def _y_to_value(self, y: float) -> float:
        usable = self._fader_h - (2 * self._pad_y)
        norm = ((self._fader_h - self._pad_y) - y) / max(1, usable)
        norm = max(0.0, min(1.0, norm))
        raw = self._min_val + norm * (self._max_val - self._min_val)
        # Snap to 0.5 dB steps and clean 0.0 detent
        snapped = round(raw * 2.0) / 2.0
        return 0.0 if abs(snapped) < 0.3 else snapped

    def _redraw_thumb(self) -> None:
        y = self._value_to_y(self._value)
        self.coords(
            self._track_active,
            self._track_cx - 2,
            y,
            self._track_cx + 2,
            self._fader_h - self._pad_y,
        )
        for item_id in self._thumb_items:
            self.delete(item_id)
        self._thumb_items.clear()

        tw, th = 7, 10
        x0, y0 = self._track_cx - tw, y - th
        x1, y1 = self._track_cx + tw, y + th
        r = 3
        thumb_fill = "#CBD5E1" if self._is_dark else "#475569"
        grip_fill = "#0F172A" if self._is_dark else "#F8FAFC"
        self._thumb_items.append(
            self.create_rectangle(x0 + r, y0, x1 - r, y1, fill=thumb_fill, width=0)
        )
        self._thumb_items.append(
            self.create_rectangle(x0, y0 + r, x1, y1 - r, fill=thumb_fill, width=0)
        )
        for cx, cy in ((x0, y0), (x1 - 2 * r, y0), (x0, y1 - 2 * r), (x1 - 2 * r, y1 - 2 * r)):
            self._thumb_items.append(
                self.create_oval(cx, cy, cx + 2 * r, cy + 2 * r, fill=thumb_fill, width=0)
            )
        # Console fader center grip line
        self._thumb_items.append(
            self.create_line(x0 + 2, y, x1 - 2, y, fill=grip_fill, width=2)
        )

    def set(self, value: float) -> None:
        self._value = max(self._min_val, min(self._max_val, float(value)))
        self._redraw_thumb()

    def _apply_new_value(self, value: float) -> None:
        self.set(value)
        if self._command is not None:
            self._command(self._value)

    def _on_press_or_drag(self, event: tk.Event) -> None:
        self._apply_new_value(self._y_to_value(event.y))

    def _on_double_click(self, _event: tk.Event) -> None:
        self._apply_new_value(0.0)

    def _on_mouse_wheel(self, event: tk.Event) -> None:
        step = 0.5 if event.delta > 0 else -0.5
        self._apply_new_value(self._value + step)


def probe_video_metadata(video_path: str) -> tuple[int, int, float]:
    """Read native ``(width, height, fps)`` of a video file using OpenCV."""
    if not video_path or not os.path.isfile(video_path):
        return 0, 0, 0.0
    cap = cv2.VideoCapture(video_path)
    try:
        if not cap.isOpened():
            return 0, 0, 0.0
        width = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH) or 0)
        height = int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT) or 0)
        fps = float(cap.get(cv2.CAP_PROP_FPS) or 0.0)
        return width, height, fps
    finally:
        cap.release()


def format_base_video_info(width: int, height: int, fps: float) -> str:
    """Format native video metadata as ``Base: 1920x1080 @ 60fps``."""
    if width <= 0 or height <= 0:
        return "Base: -- x -- @ --fps"
    if fps <= 0:
        fps_str = "--fps"
    elif abs(fps - round(fps)) < 0.15:
        fps_str = f"{int(round(fps))}fps"
    else:
        fps_str = f"{fps:.1f}fps"
    return f"Base: {width}x{height} @ {fps_str}"


def parse_preview_scale(quality_label: str) -> tuple[int, int]:
    """Parse decode dimensions from preview quality presets."""
    match = re.search(r"(\d{3,4})\s*[xX]\s*(\d{3,4})", quality_label or "")
    if match:
        return int(match.group(1)), int(match.group(2))
    return PREVIEW_WIDTH, PREVIEW_HEIGHT


def list_audio_output_devices() -> list[str]:
    """Return available audio output device names for Settings dropdown."""
    devices = ["Default System Output"]
    if sd is None:
        return devices
    try:
        seen: set[str] = set()
        for dev in sd.query_devices():
            if int(dev.get("max_output_channels", 0)) > 0:
                name = str(dev.get("name", "")).strip()
                if name and name not in seen:
                    seen.add(name)
                    devices.append(name)
    except Exception as exc:
        logger.warning("Could not query audio output devices: %s", exc)
    return devices


def _resolve_output_device_index(device_name: str) -> int | None:
    """Resolve a human-readable output device name to a sounddevice index."""
    if sd is None or not device_name or device_name == "Default System Output":
        return None
    try:
        for idx, dev in enumerate(sd.query_devices()):
            if (
                int(dev.get("max_output_channels", 0)) > 0
                and str(dev.get("name", "")).strip() == device_name
            ):
                return idx
    except Exception:
        pass
    return None


class _WinMMRawOutputStream:
    """Zero-dependency Windows ``winmm.dll`` fallback for raw s16le PCM playback."""

    _WAVE_FORMAT_PCM = 1
    _WAVE_MAPPER = 0xFFFFFFFF
    _WHDR_DONE = 0x00000001
    _WHDR_PREPARED = 0x00000002

    class _WAVEFORMATEX(ctypes.Structure):
        _fields_ = [
            ("wFormatTag", ctypes.c_uint16),
            ("nChannels", ctypes.c_uint16),
            ("nSamplesPerSec", ctypes.c_uint32),
            ("nAvgBytesPerSec", ctypes.c_uint32),
            ("nBlockAlign", ctypes.c_uint16),
            ("wBitsPerSample", ctypes.c_uint16),
            ("cbSize", ctypes.c_uint16),
        ]

    class _WAVEHDR(ctypes.Structure):
        _fields_ = [
            ("lpData", ctypes.c_void_p),
            ("dwBufferLength", ctypes.c_uint32),
            ("dwBytesRecorded", ctypes.c_uint32),
            ("dwUser", ctypes.c_size_t),
            ("dwFlags", ctypes.c_uint32),
            ("dwLoops", ctypes.c_uint32),
            ("lpNext", ctypes.c_void_p),
            ("reserved", ctypes.c_size_t),
        ]

    def __init__(self, samplerate: int = 44100, channels: int = 2) -> None:
        if sys.platform != "win32":
            raise RuntimeError("winmm fallback is only supported on Windows")
        self._winmm = ctypes.windll.winmm  # type: ignore[attr-defined]
        self._configure_prototypes()

        self._handle = ctypes.c_void_p()
        fmt = self._WAVEFORMATEX(
            wFormatTag=self._WAVE_FORMAT_PCM,
            nChannels=channels,
            nSamplesPerSec=samplerate,
            nAvgBytesPerSec=samplerate * channels * 2,
            nBlockAlign=channels * 2,
            wBitsPerSample=16,
            cbSize=0,
        )
        res = self._winmm.waveOutOpen(
            ctypes.byref(self._handle),
            self._WAVE_MAPPER,
            ctypes.byref(fmt),
            0,
            0,
            0,
        )
        if res != 0:
            raise OSError(f"waveOutOpen failed with code {res}")

        self._slots: list[tuple[Any, Any] | None] = [None] * 6
        self._slot_idx = 0
        self._closed = False

    def _configure_prototypes(self) -> None:
        w = self._winmm
        w.waveOutOpen.argtypes = [
            ctypes.POINTER(ctypes.c_void_p),
            ctypes.c_uint32,
            ctypes.POINTER(self._WAVEFORMATEX),
            ctypes.c_size_t,
            ctypes.c_size_t,
            ctypes.c_uint32,
        ]
        w.waveOutOpen.restype = ctypes.c_uint32
        hdr_p = ctypes.POINTER(self._WAVEHDR)
        w.waveOutPrepareHeader.argtypes = [ctypes.c_void_p, hdr_p, ctypes.c_uint32]
        w.waveOutPrepareHeader.restype = ctypes.c_uint32
        w.waveOutWrite.argtypes = [ctypes.c_void_p, hdr_p, ctypes.c_uint32]
        w.waveOutWrite.restype = ctypes.c_uint32
        w.waveOutUnprepareHeader.argtypes = [ctypes.c_void_p, hdr_p, ctypes.c_uint32]
        w.waveOutUnprepareHeader.restype = ctypes.c_uint32
        w.waveOutReset.argtypes = [ctypes.c_void_p]
        w.waveOutReset.restype = ctypes.c_uint32
        w.waveOutClose.argtypes = [ctypes.c_void_p]
        w.waveOutClose.restype = ctypes.c_uint32

    def start(self) -> None:
        pass

    def write(self, data: bytes) -> None:
        if self._closed or not data:
            return
        slot = self._slots[self._slot_idx]
        if slot is not None:
            old_hdr, _old_buf = slot
            while not (old_hdr.dwFlags & self._WHDR_DONE):
                if self._closed:
                    return
                time.sleep(0.004)
            if old_hdr.dwFlags & self._WHDR_PREPARED:
                self._winmm.waveOutUnprepareHeader(
                    self._handle, ctypes.byref(old_hdr), ctypes.sizeof(old_hdr)
                )

        buf = ctypes.create_string_buffer(data, len(data))
        hdr = self._WAVEHDR(
            lpData=ctypes.cast(buf, ctypes.c_void_p).value,
            dwBufferLength=len(data),
        )
        res = self._winmm.waveOutPrepareHeader(
            self._handle, ctypes.byref(hdr), ctypes.sizeof(hdr)
        )
        if res != 0:
            raise OSError(f"waveOutPrepareHeader failed with code {res}")
        res = self._winmm.waveOutWrite(
            self._handle, ctypes.byref(hdr), ctypes.sizeof(hdr)
        )
        if res != 0:
            raise OSError(f"waveOutWrite failed with code {res}")
        self._slots[self._slot_idx] = (hdr, buf)
        self._slot_idx = (self._slot_idx + 1) % len(self._slots)

    def stop(self) -> None:
        if not self._closed and self._handle.value:
            self._winmm.waveOutReset(self._handle)

    def close(self) -> None:
        if self._closed:
            return
        self._closed = True
        if self._handle.value:
            self._winmm.waveOutReset(self._handle)
            for i, slot in enumerate(self._slots):
                if slot is not None:
                    hdr, _buf = slot
                    if hdr.dwFlags & self._WHDR_PREPARED:
                        self._winmm.waveOutUnprepareHeader(
                            self._handle, ctypes.byref(hdr), ctypes.sizeof(hdr)
                        )
                    self._slots[i] = None
            self._winmm.waveOutClose(self._handle)
            self._handle = ctypes.c_void_p()


class MiniVideoPlayer(ctk.CTkFrame):
    """Reusable 320x180 video preview widget with OBS-style audio mixer & speaker monitor."""

    _active_monitor_lock = threading.Lock()
    _active_monitor_instance: "MiniVideoPlayer | None" = None

    def __init__(
        self,
        master: Any,
        video_path: str = "",
        initial_gain_db: float = 0.0,
        initial_output_resolution: str = "Original",
        initial_output_fps: str = "Original",
        output_res_var: ctk.StringVar | None = None,
        output_fps_var: ctk.StringVar | None = None,
        switch_parent: Any = None,
        on_gain_change: Callable[[float], None] | None = None,
        on_output_change: Callable[[str, str], None] | None = None,
        **kwargs: Any,
    ) -> None:
        super().__init__(master, fg_color="transparent", **kwargs)

        self._video_path: str = ""
        self.preview_enabled: bool = True
        self._destroyed: bool = False
        self._switch_parent = switch_parent
        self._on_gain_change = on_gain_change
        self._on_output_change = on_output_change
        self._probe_gen: int = 0
        self._pending_probe: tuple[int, str, Any] | None = None

        res_default = normalize_output_resolution(initial_output_resolution)
        fps_default = normalize_output_fps(initial_output_fps)
        self._output_res_var = output_res_var if output_res_var is not None else ctk.StringVar(value=res_default)
        self._output_fps_var = output_fps_var if output_fps_var is not None else ctk.StringVar(value=fps_default)
        if not self._output_res_var.get():
            self._output_res_var.set(res_default)
        if not self._output_fps_var.get():
            self._output_fps_var.set(fps_default)
        self._res_trace_id = self._output_res_var.trace_add(
            "write", lambda *_: self._update_output_summary()
        )
        self._fps_trace_id = self._output_fps_var.trace_add(
            "write", lambda *_: self._update_output_summary()
        )

        # Dynamic performance & audio configuration
        self._max_preview_fps: float = MAX_PREVIEW_FPS
        self._frame_interval_ms: int = FRAME_INTERVAL_MS
        self._decode_size: tuple[int, int] = (PREVIEW_WIDTH, PREVIEW_HEIGHT)
        self._audio_sample_rate: int = AUDIO_SAMPLE_RATE
        self._monitor_device: str = "Default System Output"

        # Video playback state
        self.cap: cv2.VideoCapture | None = None
        self._video_lock = threading.Lock()
        self._video_stop_event = threading.Event()
        self._preview_active_event = threading.Event()
        self._preview_active_event.set()
        self._video_thread: threading.Thread | None = None
        self._video_gen: int = 0
        self._last_frame_pos: float = 0.0

        self._frame_lock = threading.Lock()
        self._latest_image: Image.Image | None = None
        self._last_shared_image: Image.Image | None = None
        self._current_photo: ImageTk.PhotoImage | None = None
        self._render_after_id: str | None = None

        # VU meter FFmpeg pipe state
        self._vu_lock = threading.Lock()
        self._vu_stop_event = threading.Event()
        self._vu_thread: threading.Thread | None = None
        self._vu_proc: subprocess.Popen[bytes] | None = None
        self._vu_gen: int = 0
        self._latest_vu_l_db: float = MIN_DB
        self._latest_vu_r_db: float = MIN_DB
        self._latest_vu_db: float = MIN_DB
        self._peak_vu_l_db: float = MIN_DB
        self._peak_vu_r_db: float = MIN_DB
        self._peak_vu_db: float = MIN_DB
        self._vu_after_id: str | None = None
        self._vu_h: int = VU_HEIGHT
        self._last_box_logical_h: int = PREVIEW_HEIGHT + 8

        # Dedicated Speaker Monitor FFmpeg -> sounddevice.RawOutputStream state
        self._speaker_lock = threading.Lock()
        self._speaker_stop_event = threading.Event()
        self._speaker_thread: threading.Thread | None = None
        self._speaker_proc: subprocess.Popen[bytes] | None = None
        self._speaker_gen: int = 0

        self._gain_db: float = max(GAIN_MIN_DB, min(GAIN_MAX_DB, float(initial_gain_db)))
        self._monitor_enabled: bool = False

        self._build_ui()

        if video_path:
            self.load_video(video_path)

    def _build_ui(self) -> None:
        """Build the unified 16:9 viewfinder preview box and vertical OBS audio strip."""
        self.content_row = ctk.CTkFrame(self, fg_color="transparent")
        self.content_row.pack(fill="both", expand=True)
        self.content_row.grid_rowconfigure(0, weight=1)
        self.content_row.grid_columnconfigure(0, weight=1)
        self.content_row.grid_columnconfigure(1, weight=0)

        # Left side: Unified Metadata Header + 16:9 Rounded Viewfinder Frame
        self.video_col = ctk.CTkFrame(
            self.content_row,
            fg_color=THEME_PANEL,
            corner_radius=12,
            border_width=1,
            border_color=THEME_BORDER,
        )
        self.video_col.grid(row=0, column=0, padx=(0, 8), pady=0, sticky="nsew")

        self.info_bar = ctk.CTkFrame(
            self.video_col,
            width=PREVIEW_WIDTH + 12,
            height=30,
            fg_color=THEME_PANEL_ALT,
            corner_radius=8,
        )
        self.info_bar.pack(fill="x", padx=5, pady=(5, 0))
        self.info_bar.grid_propagate(False)
        self.info_bar.grid_columnconfigure(0, weight=1)
        self.info_bar.grid_columnconfigure(1, weight=0)

        # Row 0: Base input info (left) + Live stream output summary (right)
        self.base_info_label = ctk.CTkLabel(
            self.info_bar,
            text="Base: -- x -- @ --fps",
            text_color=THEME_TEXT_SECONDARY,
            font=ctk.CTkFont(family="Segoe UI", size=12, weight="bold"),
            anchor="w",
        )
        self.base_info_label.grid(row=0, column=0, padx=(8, 4), pady=4, sticky="w")

        self.output_summary_label = ctk.CTkLabel(
            self.info_bar,
            text="",
            text_color=("#0284C7", "#38BDF8"),
            font=ctk.CTkFont(family="Segoe UI", size=12, weight="bold"),
            anchor="e",
        )
        self.output_summary_label.grid(row=0, column=1, padx=(4, 8), pady=4, sticky="e")
        self._update_output_summary()

        # Thin horizontal separator under metadata bar
        ctk.CTkFrame(
            self.video_col, height=1, fg_color=THEME_BORDER, corner_radius=0
        ).pack(fill="x", padx=5, pady=0)

        self.preview_box = ctk.CTkFrame(
            self.video_col,
            width=PREVIEW_WIDTH + 12,
            height=PREVIEW_HEIGHT + 8,
            fg_color="#0F131C",
            corner_radius=8,
        )
        self.preview_box.pack(fill="x", expand=False, padx=5, pady=(3, 5))
        self.preview_box.pack_propagate(False)

        self.video_canvas = tk.Canvas(
            self.preview_box,
            width=PREVIEW_WIDTH,
            height=PREVIEW_HEIGHT,
            bg="#0F131C",
            highlightthickness=0,
            bd=0,
        )
        self.video_canvas.pack(fill="both", expand=True, padx=6, pady=4)
        self._frame_image_id = self.video_canvas.create_image(
            PREVIEW_WIDTH // 2,
            PREVIEW_HEIGHT // 2,
            anchor="center",
        )
        self.video_canvas.bind("<Configure>", self._on_video_canvas_configure)
        self._draw_viewfinder_brackets()
        self._draw_canvas_placeholder("No Video Selected")

        if self._switch_parent is not None:
            self.preview_switch = PillToggleSwitch(
                self._switch_parent,
                text="Preview",
                onvalue=1,
                offvalue=0,
                command=self.toggle_preview,
                on_color="#2563EB",
                off_color="#EF4444",
                text_color=THEME_TEXT_PRIMARY,
                font=ctk.CTkFont(family="Segoe UI", size=13, weight="bold"),
            )
            self.preview_switch.select()
            self.preview_switch.pack(side="right")
        else:
            self.controls_frame = ctk.CTkFrame(self.video_col, fg_color="transparent")
            self.controls_frame.pack(fill="x", padx=8, pady=(2, 8))

            self.preview_switch = PillToggleSwitch(
                self.controls_frame,
                text="Preview",
                onvalue=1,
                offvalue=0,
                command=self.toggle_preview,
                on_color="#2563EB",
                off_color="#EF4444",
                text_color=THEME_TEXT_PRIMARY,
                font=ctk.CTkFont(family="Segoe UI", size=13, weight="bold"),
            )
            self.preview_switch.select()
            self.preview_switch.pack(side="left")

        # Right side: 0.0 dB Header + OBS Vertical Fader + Compact Stereo VU Meter + Listen
        try:
            ui_scale = max(0.75, float(self.content_row._get_widget_scaling()))
        except Exception:
            ui_scale = 1.0

        ctrl_logical_w = 84
        target_row_px = max(84, int(round(ctrl_logical_w * ui_scale)))
        fader_px = max(20, min(28, int(round(16 * ui_scale))))
        gap_px = 3
        vu_px = max(60, target_row_px - fader_px - gap_px)

        self._vu_scale_w = max(26, int(round(20 * ui_scale)))
        bars_avail = max(26, vu_px - self._vu_scale_w - 4)
        bar_gap = max(3, int(round(3 * ui_scale)))
        bar_w = max(11, (bars_avail - bar_gap) // 2)
        self._l_x0 = 2
        self._l_x1 = 2 + bar_w
        self._r_x0 = self._l_x1 + bar_gap
        self._r_x1 = self._r_x0 + bar_w
        self._vu_w = vu_px

        self.mixer_frame = ctk.CTkFrame(
            self.content_row,
            fg_color=THEME_PANEL,
            corner_radius=12,
            border_width=1,
            border_color=THEME_BORDER,
        )
        self.mixer_frame.grid(row=0, column=1, padx=0, pady=0, sticky="ns")
        self.mixer_frame.grid_rowconfigure(0, weight=0)
        self.mixer_frame.grid_rowconfigure(1, weight=1)
        self.mixer_frame.grid_rowconfigure(2, weight=0)
        self.mixer_frame.grid_columnconfigure(0, weight=1)

        # Top: Compact clickable dB readout pill
        self.gain_pill = ctk.CTkButton(
            self.mixer_frame,
            text=_format_db(self._gain_db),
            width=ctrl_logical_w,
            height=26,
            corner_radius=8,
            fg_color=THEME_SURFACE,
            hover_color=THEME_BTN_NEUTRAL_HOVER,
            border_width=1,
            border_color=THEME_BORDER,
            text_color=THEME_TEXT_PRIMARY,
            font=ctk.CTkFont(family="Segoe UI", size=13, weight="bold"),
            command=lambda: self._reset_gain_zero(),
        )
        self.gain_pill.grid(row=0, column=0, padx=6, pady=(8, 4), sticky="ew")

        meter_slider_row = ctk.CTkFrame(self.mixer_frame, fg_color="transparent")
        meter_slider_row.grid(row=1, column=0, padx=6, pady=2, sticky="ns")

        # Left: OBS-style Vertical Fader with ticks, blue fill & console cap
        self.gain_slider = _OBSVerticalFader(
            meter_slider_row,
            from_=GAIN_MIN_DB,
            to=GAIN_MAX_DB,
            height=VU_HEIGHT,
            width=fader_px,
            command=self._on_gain_slider_move,
        )
        self.gain_slider.set(self._gain_db)
        self.gain_slider.pack(side="left", fill="y", expand=True, padx=(0, gap_px))

        # Right: Slim Smooth Solid Stereo L/R VU Meter + 0..-60 (6 dB step) Scale
        self.vu_canvas = tk.Canvas(
            meter_slider_row,
            width=vu_px,
            height=VU_HEIGHT,
            bg="#0F131C" if is_dark_appearance() else "#F8FAFC",
            highlightthickness=0,
            bd=0,
        )
        self.vu_canvas.pack(side="left", fill="y", expand=True, padx=0)
        self.vu_canvas.bind("<Configure>", self._on_vu_configure)

        y_bottom = self._vu_h - VU_BOTTOM_PAD

        # Dynamic bright overlays + 3px peak blocks for L & R channels
        self._vu_l_green = self.vu_canvas.create_rectangle(
            self._l_x0, y_bottom, self._l_x1, y_bottom, fill="#22C55E", width=0
        )
        self._vu_l_yellow = self.vu_canvas.create_rectangle(
            self._l_x0, y_bottom, self._l_x1, y_bottom, fill="#EAB308", width=0
        )
        self._vu_l_red = self.vu_canvas.create_rectangle(
            self._l_x0, y_bottom, self._l_x1, y_bottom, fill="#EF4444", width=0
        )
        self._vu_l_peak = self.vu_canvas.create_rectangle(
            self._l_x0, y_bottom + 4, self._l_x1, y_bottom + 4, fill="#4ADE80", width=0
        )

        self._vu_r_green = self.vu_canvas.create_rectangle(
            self._r_x0, y_bottom, self._r_x1, y_bottom, fill="#22C55E", width=0
        )
        self._vu_r_yellow = self.vu_canvas.create_rectangle(
            self._r_x0, y_bottom, self._r_x1, y_bottom, fill="#EAB308", width=0
        )
        self._vu_r_red = self.vu_canvas.create_rectangle(
            self._r_x0, y_bottom, self._r_x1, y_bottom, fill="#EF4444", width=0
        )
        self._vu_r_peak = self.vu_canvas.create_rectangle(
            self._r_x0, y_bottom + 4, self._r_x1, y_bottom + 4, fill="#4ADE80", width=0
        )

        self._relayout_vu_canvas(self._vu_h)

        self._speaker_off_icon = create_speaker_icon(
            muted=False, size=(15, 15), color="#38BDF8", light_color="#0284C7"
        )
        self._speaker_on_icon = create_speaker_icon(
            muted=False, size=(15, 15), color="#FFFFFF", light_color="#FFFFFF"
        )
        self.speaker_btn = ctk.CTkButton(
            self.mixer_frame,
            text="Listen",
            image=self._speaker_off_icon,
            compound="left",
            width=ctrl_logical_w,
            height=34,
            corner_radius=8,
            fg_color=("#E0F2FE", "#0F2436"),
            hover_color=("#BAE6FD", "#15354F"),
            border_width=1,
            border_color=("#0284C7", "#0EA5E9"),
            text_color=("#0369A1", "#E0F2FE"),
            font=ctk.CTkFont(family="Segoe UI", size=13, weight="bold"),
            command=self._on_toggle_speaker,
        )
        self.speaker_btn.grid(row=2, column=0, padx=6, pady=(4, 10), sticky="sew")

    @property
    def video_path(self) -> str:
        return self._video_path

    @property
    def gain_db(self) -> float:
        return round(self._gain_db, 1)

    @property
    def monitor_enabled(self) -> bool:
        return self._monitor_enabled

    @property
    def output_resolution(self) -> str:
        return self._output_res_var.get()

    @property
    def output_fps(self) -> str:
        return self._output_fps_var.get()

    def _update_output_summary(self) -> None:
        dims = parse_resolution_dimensions(self._output_res_var.get())
        fps_val = parse_fps_value(self._output_fps_var.get())
        if dims is None and fps_val is None:
            txt = "Out: Original"
        else:
            res_part = (
                format_short_resolution(self._output_res_var.get())
                if dims is not None
                else "Original"
            )
            fps_part = f"{fps_val} fps" if fps_val is not None else "Original FPS"
            txt = f"Out: {res_part} @ {fps_part}"
        if hasattr(self, "output_summary_label"):
            try:
                self.output_summary_label.configure(text=txt)
            except tk.TclError:
                pass

    def set_output_settings(self, output_resolution: str, output_fps: str) -> None:
        """Programmatically set per-stream output resolution and FPS dropdowns."""
        self._output_res_var.set(normalize_output_resolution(output_resolution))
        self._output_fps_var.set(normalize_output_fps(output_fps))
        self._update_output_summary()

    def _notify_output_change(self) -> None:
        self._update_output_summary()
        if self._on_output_change is not None:
            self._on_output_change(self.output_resolution, self.output_fps)

    def _reset_gain_zero(self) -> None:
        """Reset audio gain to 0 dB when clicking the gain pill."""
        self.set_gain(0.0)
        if self._on_gain_change is not None:
            self._on_gain_change(self.gain_db)

    def set_gain(self, gain_db: float) -> None:
        """Programmatically set the audio gain slider in dB (-20 to +20)."""
        clamped = max(GAIN_MIN_DB, min(GAIN_MAX_DB, float(gain_db)))
        self._gain_db = clamped
        self.gain_slider.set(clamped)
        self.gain_pill.configure(text=_format_db(clamped))

    def set_preview_enabled(self, enabled: bool) -> None:
        """Programmatically toggle video preview rendering ON or OFF."""
        target = bool(enabled)
        if target == self.preview_enabled:
            return
        if target:
            self.preview_switch.select()
        else:
            self.preview_switch.deselect()
        self.toggle_preview()

    def set_preview_fps(self, fps: int | float) -> None:
        """Update the preview frame rate limit dynamically (10-30 FPS)."""
        clamped = max(5.0, min(60.0, float(fps)))
        self._max_preview_fps = clamped
        self._frame_interval_ms = max(16, int(1000.0 / clamped))

    def set_preview_scale(self, quality_label: str) -> None:
        """Update OpenCV decode resize target from Preview Quality Scale setting."""
        self._decode_size = parse_preview_scale(quality_label)

    def set_audio_settings(self, sample_rate: int, monitor_device: str) -> None:
        """Update audio sample rate and monitoring output device dynamically."""
        new_rate = int(sample_rate) if int(sample_rate) in (44100, 48000) else 44100
        new_device = monitor_device or "Default System Output"
        changed = (
            new_rate != self._audio_sample_rate
            or new_device != self._monitor_device
        )
        self._audio_sample_rate = new_rate
        self._monitor_device = new_device
        if changed and self._video_path and os.path.isfile(self._video_path):
            self._start_vu_capture()
            if self._monitor_enabled:
                self._start_speaker_playback()

    def get_audio_levels(self) -> tuple[float, float]:
        """Return ``(current_db, peak_db)`` for external Multiview VU mirroring."""
        return self._latest_vu_db, self._peak_vu_db

    def get_stereo_audio_levels(self) -> tuple[float, float, float, float]:
        """Return ``(left_db, right_db, peak_l_db, peak_r_db)``."""
        return (
            self._latest_vu_l_db,
            self._latest_vu_r_db,
            self._peak_vu_l_db,
            self._peak_vu_r_db,
        )

    def get_latest_pil_frame(self) -> Image.Image | None:
        """Return the most recent decoded RGB PIL image if preview is active."""
        if not self.preview_enabled:
            return None
        with self._frame_lock:
            return self._last_shared_image

    def _on_gain_slider_move(self, value: float) -> None:
        self._gain_db = max(GAIN_MIN_DB, min(GAIN_MAX_DB, float(value)))
        self.gain_pill.configure(text=_format_db(self._gain_db))
        if self._on_gain_change is not None:
            self._on_gain_change(self.gain_db)

    def _apply_pending_probe(self) -> None:
        """Apply probed Base resolution/FPS text cleanly on the Tkinter main thread."""
        pending = self._pending_probe
        if pending is None or self._destroyed:
            return
        gen_id, info_text, color = pending
        self._pending_probe = None
        if gen_id != self._probe_gen:
            return
        try:
            self.base_info_label.configure(text=info_text, text_color=color)
        except tk.TclError:
            pass

    def _probe_video_async(self, video_path: str) -> None:
        """Read native video resolution & FPS asynchronously and update the Base bar."""
        self._probe_gen += 1
        gen_id = self._probe_gen
        self._pending_probe = None

        if not video_path or not os.path.isfile(video_path):
            self.base_info_label.configure(
                text="Base: -- x -- @ --fps",
                text_color=THEME_TEXT_MUTED,
            )
            return

        def _worker() -> None:
            width, height, fps = probe_video_metadata(video_path)
            info_text = format_base_video_info(width, height, fps)
            color = ("#0284C7", "#93C5FD") if width > 0 and height > 0 else THEME_TEXT_MUTED
            self._pending_probe = (gen_id, info_text, color)

            if not self._destroyed:
                try:
                    self.after(0, self._apply_pending_probe)
                except (tk.TclError, RuntimeError):
                    # Mainloop may not be running yet during startup; _update_vu_meter picks it up.
                    pass

        threading.Thread(
            target=_worker,
            name="MiniVideoPlayerProbe",
            daemon=True,
        ).start()

    def load_video(self, video_path: str) -> None:
        """Load a video file for looping preview, VU metering, and audio monitoring."""
        cleaned_path = (video_path or "").strip()
        was_monitoring = self._monitor_enabled

        self._stop_video_capture()
        self._stop_vu_capture()
        self._stop_speaker_playback()
        self._last_frame_pos = 0.0
        self._video_path = cleaned_path
        self._probe_video_async(cleaned_path)

        if not cleaned_path:
            self.mute_monitor()
            self._show_placeholder("No Video Selected")
            self._draw_vu_level(MIN_DB, MIN_DB, MIN_DB, MIN_DB)
            return

        if not os.path.isfile(cleaned_path):
            self.mute_monitor()
            self._show_placeholder("Video File Not Found")
            self._draw_vu_level(MIN_DB, MIN_DB, MIN_DB, MIN_DB)
            return

        if self.preview_enabled:
            self._preview_active_event.set()
            self._show_placeholder("")
            self._start_video_capture()
        else:
            self._preview_active_event.clear()
            self._show_placeholder("Preview: OFF")

        self._start_vu_capture()
        if was_monitoring:
            self._start_speaker_playback()

    def set_video(self, video_path: str) -> None:
        """Alias for ``load_video``."""
        self.load_video(video_path)

    def clear(self) -> None:
        """Clear the loaded video and release video/audio resources cleanly."""
        self.load_video("")

    def toggle_preview(self) -> None:
        """Toggle video preview playback ON or OFF cleanly without breaking frames."""
        self.preview_enabled = bool(self.preview_switch.get())

        if self.preview_enabled:
            self._preview_active_event.set()

            if self._video_path and os.path.isfile(self._video_path):
                # Clear "Preview: OFF" immediately and reopen VideoCapture cleanly.
                self._show_placeholder("Loading Preview...")
                self._start_video_capture(resume_pos=self._last_frame_pos)
            elif self._video_path:
                self._show_placeholder("Video File Not Found")
            else:
                self._show_placeholder("No Video Selected")
        else:
            self._preview_active_event.clear()
            self._stop_video_capture()
            self._show_placeholder(
                "Preview: OFF" if self._video_path else "No Video Selected"
            )

    def _on_toggle_preview(self) -> None:
        """Backwards-compatible alias for ``toggle_preview``."""
        self.toggle_preview()

    def _on_toggle_speaker(self) -> None:
        """Toggle speaker monitoring while ensuring only one stream plays locally."""
        if self._monitor_enabled:
            self.mute_monitor()
            return

        if not self._video_path or not os.path.isfile(self._video_path):
            return

        if sd is None and sys.platform != "win32":
            messagebox.showwarning(
                "Audio Monitor Unavailable",
                "The 'sounddevice' audio library is not available.\n"
                "Install dependencies with: pip install -r requirements.txt",
                parent=self.winfo_toplevel(),
            )
            return

        try:
            get_ffmpeg_path()
        except FileNotFoundError as exc:
            messagebox.showerror("FFmpeg Binary Missing", str(exc), parent=self.winfo_toplevel())
            return

        previous: MiniVideoPlayer | None = None
        with MiniVideoPlayer._active_monitor_lock:
            if (
                MiniVideoPlayer._active_monitor_instance is not None
                and MiniVideoPlayer._active_monitor_instance is not self
            ):
                previous = MiniVideoPlayer._active_monitor_instance
            MiniVideoPlayer._active_monitor_instance = self

        if previous is not None:
            previous.mute_monitor(clear_global=False)

        self._monitor_enabled = True
        self.speaker_btn.configure(
            text="Active",
            image=self._speaker_on_icon,
            fg_color="#0284C7",
            hover_color="#0369A1",
            border_color="#38BDF8",
            text_color="#FFFFFF",
        )
        self._start_speaker_playback()

    def mute_monitor(self, clear_global: bool = True) -> None:
        """Mute and stop speaker playback for this stream."""
        self._monitor_enabled = False
        if clear_global:
            with MiniVideoPlayer._active_monitor_lock:
                if MiniVideoPlayer._active_monitor_instance is self:
                    MiniVideoPlayer._active_monitor_instance = None

        self._stop_speaker_playback()

        if not self._destroyed and self.winfo_exists():
            try:
                self.speaker_btn.configure(
                    text="Listen",
                    image=self._speaker_off_icon,
                    fg_color=("#E0F2FE", "#0F2436"),
                    hover_color=("#BAE6FD", "#15354F"),
                    border_color=("#0284C7", "#0EA5E9"),
                    text_color=("#0369A1", "#E0F2FE"),
                )
            except tk.TclError:
                pass

    def _on_video_canvas_configure(self, event: tk.Event) -> None:
        w = int(getattr(event, "width", PREVIEW_WIDTH))
        h = int(getattr(event, "height", PREVIEW_HEIGHT))
        if w < 120 or h < 40:
            return

        # Lock exact 16:9 canvas aspect ratio regardless of horizontal card width
        target_h = max(140, int(round(w * 9.0 / 16.0)))
        try:
            scale = float(self.preview_box._get_widget_scaling())
        except Exception:
            scale = 1.0
        logical_box_h = max(140, int(round((target_h + 8) / max(0.5, scale))))
        if abs(logical_box_h - self._last_box_logical_h) >= 2:
            self._last_box_logical_h = logical_box_h
            self.preview_box.configure(height=logical_box_h)

        self.video_canvas.coords(self._frame_image_id, w // 2, h // 2)
        self._draw_viewfinder_brackets()
        if self._current_photo is None:
            current_text = getattr(self, "_placeholder_text", "No Video Selected")
            self._draw_canvas_placeholder(current_text)

    def _draw_viewfinder_brackets(self) -> None:
        """Draw crisp L-shaped viewfinder corner brackets over the preview canvas."""
        self.video_canvas.delete("vf_overlay")
        w = self.video_canvas.winfo_width()
        h = self.video_canvas.winfo_height()
        if w <= 20 or h <= 20:
            w, h = PREVIEW_WIDTH, PREVIEW_HEIGHT
        pad = 12
        arm = 16
        c = "#64748B"
        # Top-left
        self.video_canvas.create_line(pad, pad + arm, pad, pad, pad + arm, pad, fill=c, width=2, tags="vf_overlay")
        # Top-right
        self.video_canvas.create_line(w - pad - arm, pad, w - pad, pad, w - pad, pad + arm, fill=c, width=2, tags="vf_overlay")
        # Bottom-left
        self.video_canvas.create_line(pad, h - pad - arm, pad, h - pad, pad + arm, h - pad, fill=c, width=2, tags="vf_overlay")
        # Bottom-right
        self.video_canvas.create_line(w - pad - arm, h - pad, w - pad, h - pad, w - pad, h - pad - arm, fill=c, width=2, tags="vf_overlay")
        self.video_canvas.tag_raise("vf_overlay")

    def _draw_canvas_placeholder(self, text: str) -> None:
        """Draw clean dark empty-state icon and text inside video_canvas."""
        self._placeholder_text = text
        self.video_canvas.delete("vf_placeholder")
        if not text:
            return
        w = self.video_canvas.winfo_width()
        h = self.video_canvas.winfo_height()
        if w <= 20 or h <= 20:
            w, h = PREVIEW_WIDTH, PREVIEW_HEIGHT
        cx, cy = w // 2, h // 2
        if text == "No Video Selected":
            # Subtle film/reticle glyph above text
            self.video_canvas.create_rectangle(
                cx - 16, cy - 28, cx + 16, cy - 6, outline="#475569", width=2, tags="vf_placeholder"
            )
            self.video_canvas.create_polygon(
                cx - 4, cy - 22, cx - 4, cy - 12, cx + 6, cy - 17, fill="#64748B", tags="vf_placeholder"
            )
            text_y = cy + 12
        else:
            text_y = cy
        self.video_canvas.create_text(
            cx,
            text_y,
            text=text,
            fill="#64748B",
            font=("Segoe UI", 14, "normal"),
            tags="vf_placeholder",
        )
        self.video_canvas.tag_raise("vf_overlay")

    def _show_placeholder(self, text: str) -> None:
        """Reset the preview canvas frame and placeholder safely."""
        with self._frame_lock:
            self._latest_image = None
            self._last_shared_image = None
        if not self._destroyed and self.winfo_exists():
            try:
                self.video_canvas.itemconfigure(self._frame_image_id, image="")
                self._draw_canvas_placeholder(text)
            except tk.TclError:
                pass
        self._current_photo = None

    def _start_video_capture(self, resume_pos: float = 0.0) -> None:
        """Start background OpenCV frame decoding and UI render scheduling."""
        self._stop_video_capture()
        if self._destroyed or not self._video_path or not self.preview_enabled:
            return

        with self._video_lock:
            self._video_gen += 1
            gen_id = self._video_gen
            self._video_stop_event.clear()
            self._preview_active_event.set()
            self._video_thread = threading.Thread(
                target=self._video_capture_loop,
                args=(self._video_path, gen_id, resume_pos),
                name="MiniVideoPlayerReader",
                daemon=True,
            )
            self._video_thread.start()

        self._schedule_render(initial=True)

    def _stop_video_capture(self) -> None:
        """Stop background OpenCV frame decoding and release ``self.cap``."""
        self._cancel_render()

        with self._video_lock:
            self._video_gen += 1
            self._video_stop_event.set()
            self._preview_active_event.set()
            thread = self._video_thread
            self._video_thread = None

        if (
            thread is not None
            and thread.is_alive()
            and thread is not threading.current_thread()
        ):
            thread.join(timeout=0.8)

        with self._frame_lock:
            self._latest_image = None
            self._last_shared_image = None

    def _video_capture_loop(
        self, video_path: str, gen_id: int, resume_pos: float = 0.0
    ) -> None:
        """Read, resize, and convert video frames cleanly for preview."""
        cap = cv2.VideoCapture(video_path)
        self.cap = cap
        if not cap.isOpened():
            logger.warning("Failed to open video for preview: %s", video_path)
            cap.release()
            if self.cap is cap:
                self.cap = None
            with self._video_lock:
                is_current = gen_id == self._video_gen
            if is_current and not self._video_stop_event.is_set() and not self._destroyed:
                self._schedule_placeholder("Unable to Load Video", gen_id)
            return

        try:
            if resume_pos > 1.0:
                cap.set(cv2.CAP_PROP_POS_FRAMES, resume_pos)

            source_fps = cap.get(cv2.CAP_PROP_FPS)

            while not self._video_stop_event.is_set():
                with self._video_lock:
                    if gen_id != self._video_gen:
                        break

                if not self._preview_active_event.is_set():
                    if self._video_stop_event.wait(0.05):
                        break
                    continue

                loop_start = time.monotonic()
                max_fps = self._max_preview_fps
                effective_fps = (
                    min(max_fps, source_fps)
                    if source_fps and source_fps > 0
                    else max_fps
                )
                frame_interval = 1.0 / max(1.0, effective_fps)

                ret, frame = cap.read()
                if not ret:
                    cap.set(cv2.CAP_PROP_POS_FRAMES, 0)
                    self._last_frame_pos = 0.0
                    ret, frame = cap.read()
                    if not ret:
                        if self._video_stop_event.wait(0.25):
                            break
                        continue

                self._last_frame_pos = float(cap.get(cv2.CAP_PROP_POS_FRAMES) or 0.0)

                if not self._preview_active_event.is_set():
                    continue

                target_size = self._decode_size
                resized = cv2.resize(
                    frame,
                    target_size,
                    interpolation=cv2.INTER_AREA,
                )
                rgb_frame = cv2.cvtColor(resized, cv2.COLOR_BGR2RGB)
                pil_image = Image.fromarray(rgb_frame)

                with self._video_lock:
                    if gen_id != self._video_gen:
                        break
                if self._preview_active_event.is_set():
                    with self._frame_lock:
                        self._latest_image = pil_image
                        self._last_shared_image = pil_image

                elapsed = time.monotonic() - loop_start
                sleep_time = max(0.005, frame_interval - elapsed)
                if self._video_stop_event.wait(sleep_time):
                    break
        except Exception:
            logger.exception("Error during video preview playback: %s", video_path)
        finally:
            cap.release()
            if self.cap is cap:
                self.cap = None

    def _schedule_placeholder(self, text: str, gen_id: int) -> None:
        """Safely schedule a placeholder update only if generation still matches."""

        def _apply() -> None:
            with self._video_lock:
                if gen_id != self._video_gen:
                    return
            self._show_placeholder(text)

        if not self._destroyed:
            try:
                self.after(0, _apply)
            except (tk.TclError, RuntimeError):
                pass

    def _schedule_render(self, initial: bool = False) -> None:
        """Schedule the next UI thread frame update."""
        self._cancel_render()
        if (
            not self._destroyed
            and self.preview_enabled
            and not self._video_stop_event.is_set()
        ):
            delay = 10 if initial else self._frame_interval_ms
            try:
                self._render_after_id = self.after(delay, self._render_latest_frame)
            except tk.TclError:
                self._render_after_id = None

    def _cancel_render(self) -> None:
        if self._render_after_id is not None:
            try:
                self.after_cancel(self._render_after_id)
            except tk.TclError:
                pass
            self._render_after_id = None

    def _render_latest_frame(self) -> None:
        """Update the CTkLabel on the main thread with the newest decoded frame."""
        self._render_after_id = None
        if (
            self._destroyed
            or not self.preview_enabled
            or self._video_stop_event.is_set()
        ):
            return

        with self._frame_lock:
            pil_image = self._latest_image
            self._latest_image = None

        if pil_image is not None:
            try:
                box_w = self.video_canvas.winfo_width()
                box_h = self.video_canvas.winfo_height()
                display_pil = pil_image
                if box_w > 16 and box_h > 16:
                    scale_ratio = min(box_w / pil_image.width, box_h / pil_image.height)
                    fit_w = max(2, int(pil_image.width * scale_ratio))
                    fit_h = max(2, int(pil_image.height * scale_ratio))
                    if (fit_w, fit_h) != pil_image.size:
                        resample = getattr(Image, "Resampling", Image).BILINEAR
                        display_pil = pil_image.resize((fit_w, fit_h), resample=resample)
                    self.video_canvas.coords(self._frame_image_id, box_w // 2, box_h // 2)
                photo = ImageTk.PhotoImage(display_pil)
                self.video_canvas.delete("vf_placeholder")
                self.video_canvas.itemconfigure(self._frame_image_id, image=photo)
                self.video_canvas.tag_raise("vf_overlay")
                self._current_photo = photo
            except tk.TclError:
                return

        if (
            not self._destroyed
            and self.preview_enabled
            and not self._video_stop_event.is_set()
        ):
            try:
                self._render_after_id = self.after(
                    self._frame_interval_ms, self._render_latest_frame
                )
            except tk.TclError:
                self._render_after_id = None

    # ------------------------------------------------------------------
    # Real-Time VU Metering Pipe
    # ------------------------------------------------------------------

    def _start_vu_capture(self) -> None:
        """Start FFmpeg PCM audio pipe for real-time RMS VU metering."""
        self._stop_vu_capture()
        if self._destroyed or not self._video_path:
            return

        try:
            ffmpeg_path = get_ffmpeg_path()
        except FileNotFoundError:
            logger.warning("Audio meter disabled: bundled bin/ffmpeg.exe not found.")
            return

        with self._vu_lock:
            self._vu_gen += 1
            gen_id = self._vu_gen
            self._vu_stop_event.clear()
            self._latest_vu_l_db = MIN_DB
            self._latest_vu_r_db = MIN_DB
            self._latest_vu_db = MIN_DB
            self._peak_vu_l_db = MIN_DB
            self._peak_vu_r_db = MIN_DB
            self._peak_vu_db = MIN_DB
            self._vu_thread = threading.Thread(
                target=self._vu_capture_loop,
                args=(ffmpeg_path, self._video_path, gen_id),
                name="MiniVideoPlayerVU",
                daemon=True,
            )
            self._vu_thread.start()

        self._schedule_vu_update()

    def _stop_vu_capture(self) -> None:
        """Terminate FFmpeg VU metering pipe cleanly."""
        self._cancel_vu_update()

        with self._vu_lock:
            self._vu_gen += 1
            self._vu_stop_event.set()
            proc = self._vu_proc
            self._vu_proc = None
            thread = self._vu_thread
            self._vu_thread = None

        if proc is not None and proc.poll() is None:
            try:
                proc.kill()
            except OSError:
                pass
            try:
                proc.wait(timeout=1.0)
            except subprocess.TimeoutExpired:
                pass

        if (
            thread is not None
            and thread.is_alive()
            and thread is not threading.current_thread()
        ):
            thread.join(timeout=0.8)

        self._latest_vu_l_db = MIN_DB
        self._latest_vu_r_db = MIN_DB
        self._latest_vu_db = MIN_DB
        self._peak_vu_l_db = MIN_DB
        self._peak_vu_r_db = MIN_DB
        self._peak_vu_db = MIN_DB

    def _vu_capture_loop(
        self, ffmpeg_path: str, video_path: str, gen_id: int
    ) -> None:
        """Read real-time PCM audio from FFmpeg and compute RMS dB for the VU bar."""
        sample_rate = self._audio_sample_rate
        cmd = [
            ffmpeg_path,
            "-re",
            "-stream_loop",
            "-1",
            "-i",
            video_path,
            "-vn",
            "-ac",
            str(AUDIO_CHANNELS),
            "-ar",
            str(sample_rate),
            "-f",
            "s16le",
            "pipe:1",
        ]
        creationflags = (
            subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0
        )

        proc: subprocess.Popen[bytes] | None = None
        try:
            with self._vu_lock:
                if self._vu_stop_event.is_set() or gen_id != self._vu_gen:
                    return
                proc = subprocess.Popen(
                    cmd,
                    stdin=subprocess.DEVNULL,
                    stdout=subprocess.PIPE,
                    stderr=subprocess.DEVNULL,
                    creationflags=creationflags,
                )
                self._vu_proc = proc

            if proc.stdout is None:
                return

            prev_l = MIN_DB
            prev_r = MIN_DB
            while not self._vu_stop_event.is_set():
                with self._vu_lock:
                    if gen_id != self._vu_gen:
                        break

                raw = proc.stdout.read(AUDIO_CHUNK_BYTES)
                if not raw:
                    break

                usable_len = len(raw) - (len(raw) % AUDIO_FRAME_BYTES)
                if usable_len <= 0:
                    continue

                pcm = (
                    np.frombuffer(raw[:usable_len], dtype=np.int16)
                    .astype(np.float32)
                    .reshape(-1, AUDIO_CHANNELS)
                    / 32768.0
                )
                gained = pcm * (10.0 ** (self._gain_db / 20.0))

                rms_l = float(np.sqrt(np.mean(np.square(gained[:, 0]))))
                rms_r = float(np.sqrt(np.mean(np.square(gained[:, 1]))))
                db_l = max(MIN_DB, min(MAX_DB, 20.0 * math.log10(max(rms_l, 1e-6))))
                db_r = max(MIN_DB, min(MAX_DB, 20.0 * math.log10(max(rms_r, 1e-6))))

                prev_l = db_l if db_l >= prev_l else max(db_l, prev_l - 2.5)
                prev_r = db_r if db_r >= prev_r else max(db_r, prev_r - 2.5)

                self._latest_vu_l_db = prev_l
                self._latest_vu_r_db = prev_r
                self._latest_vu_db = max(prev_l, prev_r)
        except Exception:
            logger.exception("Error in VU metering thread for: %s", video_path)
        finally:
            if proc is not None:
                if proc.stdout is not None:
                    try:
                        proc.stdout.close()
                    except OSError:
                        pass
                if proc.poll() is None:
                    try:
                        proc.kill()
                    except OSError:
                        pass
                    try:
                        proc.wait(timeout=1.0)
                    except subprocess.TimeoutExpired:
                        pass
            with self._vu_lock:
                if self._vu_proc is proc:
                    self._vu_proc = None
            self._latest_vu_l_db = MIN_DB
            self._latest_vu_r_db = MIN_DB
            self._latest_vu_db = MIN_DB

    # ------------------------------------------------------------------
    # Dedicated Speaker Playback (FFmpeg s16le -> sounddevice.RawOutputStream)
    # ------------------------------------------------------------------

    def _start_speaker_playback(self) -> None:
        """Start FFmpeg audio decode piped directly to sounddevice.RawOutputStream."""
        self._stop_speaker_playback()
        if self._destroyed or not self._monitor_enabled or not self._video_path:
            return

        try:
            ffmpeg_path = get_ffmpeg_path()
        except FileNotFoundError:
            self.mute_monitor()
            return

        with self._speaker_lock:
            self._speaker_gen += 1
            gen_id = self._speaker_gen
            self._speaker_stop_event.clear()
            self._speaker_thread = threading.Thread(
                target=self._speaker_playback_loop,
                args=(ffmpeg_path, self._video_path, gen_id),
                name="MiniVideoPlayerSpeaker",
                daemon=True,
            )
            self._speaker_thread.start()

    def _stop_speaker_playback(self) -> None:
        """Forcefully stop the active speaker FFmpeg subprocess and thread."""
        with self._speaker_lock:
            self._speaker_gen += 1
            self._speaker_stop_event.set()
            proc = self._speaker_proc
            self._speaker_proc = None
            thread = self._speaker_thread
            self._speaker_thread = None

        if proc is not None and proc.poll() is None:
            try:
                proc.kill()
            except OSError:
                pass
            try:
                proc.wait(timeout=1.0)
            except subprocess.TimeoutExpired:
                pass

        if (
            thread is not None
            and thread.is_alive()
            and thread is not threading.current_thread()
        ):
            thread.join(timeout=0.8)

    def _resolve_playable_audio_config(
        self, preferred_device_idx: int | None, preferred_rate: int
    ) -> tuple[int | None, int]:
        """Find a working ``(device_index, sample_rate)`` supported by PortAudio."""
        assert sd is not None
        candidates: list[tuple[int | None, int]] = [
            (preferred_device_idx, preferred_rate),
        ]
        try:
            dev_info = sd.query_devices(preferred_device_idx, kind="output")
            candidates.append(
                (preferred_device_idx, int(dev_info.get("default_samplerate", 44100)))
            )
        except Exception:
            pass
        if preferred_device_idx is not None:
            candidates.append((None, preferred_rate))
        try:
            sys_info = sd.query_devices(kind="output")
            candidates.append((None, int(sys_info.get("default_samplerate", 44100))))
        except Exception:
            candidates.append((None, 44100))

        for dev_idx, rate in candidates:
            try:
                sd.check_output_settings(
                    device=dev_idx,
                    samplerate=rate,
                    channels=AUDIO_CHANNELS,
                    dtype="int16",
                )
                return dev_idx, rate
            except Exception:
                continue
        return None, 44100

    def _speaker_playback_loop(
        self, ffmpeg_path: str, video_path: str, gen_id: int
    ) -> None:
        """Decode audio with FFmpeg and stream raw 16-bit PCM to PC speakers."""
        use_sounddevice = sd is not None
        if not use_sounddevice and sys.platform != "win32":
            return

        if use_sounddevice:
            preferred_idx = _resolve_output_device_index(self._monitor_device)
            device_idx, active_rate = self._resolve_playable_audio_config(
                preferred_idx, self._audio_sample_rate
            )
        else:
            device_idx = None
            active_rate = self._audio_sample_rate
        base_gain_db = round(self._gain_db, 1)

        cmd = [
            ffmpeg_path,
            "-re",
            "-stream_loop",
            "-1",
            "-i",
            video_path,
            "-vn",
            "-ac",
            str(AUDIO_CHANNELS),
            "-ar",
            str(active_rate),
            "-af",
            f"volume={base_gain_db:g}dB",
            "-f",
            "s16le",
            "pipe:1",
        ]
        creationflags = (
            subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0
        )

        output_stream: Any = None
        proc: subprocess.Popen[bytes] | None = None

        try:
            with self._speaker_lock:
                if self._speaker_stop_event.is_set() or gen_id != self._speaker_gen:
                    return
                proc = subprocess.Popen(
                    cmd,
                    stdin=subprocess.DEVNULL,
                    stdout=subprocess.PIPE,
                    stderr=subprocess.DEVNULL,
                    bufsize=0,
                    creationflags=creationflags,
                )
                self._speaker_proc = proc

            if proc.stdout is None:
                return

            while not self._speaker_stop_event.is_set() and self._monitor_enabled:
                with self._speaker_lock:
                    if gen_id != self._speaker_gen:
                        break

                raw = proc.stdout.read(AUDIO_CHUNK_BYTES)
                if not raw:
                    break

                usable_len = len(raw) - (len(raw) % AUDIO_FRAME_BYTES)
                if usable_len <= 0:
                    continue

                if output_stream is None:
                    if use_sounddevice and sd is not None:
                        try:
                            output_stream = sd.RawOutputStream(
                                samplerate=active_rate,
                                channels=AUDIO_CHANNELS,
                                dtype="int16",
                                device=device_idx,
                                blocksize=0,
                            )
                            output_stream.start()
                        except Exception as sd_exc:
                            if sys.platform == "win32":
                                logger.warning(
                                    "sounddevice RawOutputStream failed (%s); falling back to winmm.",
                                    sd_exc,
                                )
                                output_stream = _WinMMRawOutputStream(
                                    samplerate=active_rate, channels=AUDIO_CHANNELS
                                )
                            else:
                                raise
                    else:
                        output_stream = _WinMMRawOutputStream(
                            samplerate=active_rate, channels=AUDIO_CHANNELS
                        )

                chunk = raw[:usable_len]
                # Apply live delta gain immediately when user moves the Gain slider
                delta_db = self._gain_db - base_gain_db
                if abs(delta_db) >= 0.05:
                    delta_linear = 10.0 ** (delta_db / 20.0)
                    samples = np.frombuffer(chunk, dtype=np.int16).astype(np.float32)
                    scaled = np.clip(samples * delta_linear, -32768.0, 32767.0)
                    chunk = scaled.astype(np.int16).tobytes()

                output_stream.write(chunk)
        except Exception as exc:
            if not self._speaker_stop_event.is_set():
                logger.warning("Speaker playback failed: %s", exc)
                if not self._destroyed:
                    try:
                        self.after(0, self.mute_monitor)
                    except (tk.TclError, RuntimeError):
                        pass
        finally:
            if output_stream is not None:
                try:
                    output_stream.stop()
                    output_stream.close()
                except Exception:
                    pass
            if proc is not None:
                if proc.stdout is not None:
                    try:
                        proc.stdout.close()
                    except OSError:
                        pass
                if proc.poll() is None:
                    try:
                        proc.kill()
                    except OSError:
                        pass
                    try:
                        proc.wait(timeout=1.0)
                    except subprocess.TimeoutExpired:
                        pass
            with self._speaker_lock:
                if self._speaker_proc is proc:
                    self._speaker_proc = None

    def _schedule_vu_update(self) -> None:
        self._cancel_vu_update()
        if not self._destroyed and not self._vu_stop_event.is_set():
            try:
                self._vu_after_id = self.after(VU_UPDATE_MS, self._update_vu_meter)
            except tk.TclError:
                self._vu_after_id = None

    def _cancel_vu_update(self) -> None:
        if self._vu_after_id is not None:
            try:
                self.after_cancel(self._vu_after_id)
            except tk.TclError:
                pass
            self._vu_after_id = None

    def _update_vu_meter(self) -> None:
        """Refresh the stereo L/R green-yellow-red VU meter on the UI thread."""
        self._vu_after_id = None
        if self._destroyed or self._vu_stop_event.is_set():
            return

        if self._pending_probe is not None:
            self._apply_pending_probe()

        l_db = self._latest_vu_l_db
        r_db = self._latest_vu_r_db
        self._peak_vu_l_db = (
            l_db if l_db >= self._peak_vu_l_db else max(MIN_DB, self._peak_vu_l_db - 0.8)
        )
        self._peak_vu_r_db = (
            r_db if r_db >= self._peak_vu_r_db else max(MIN_DB, self._peak_vu_r_db - 0.8)
        )
        self._peak_vu_db = max(self._peak_vu_l_db, self._peak_vu_r_db)

        self._draw_vu_level(l_db, r_db, self._peak_vu_l_db, self._peak_vu_r_db)

        if not self._destroyed and not self._vu_stop_event.is_set():
            try:
                self._vu_after_id = self.after(VU_UPDATE_MS, self._update_vu_meter)
            except tk.TclError:
                self._vu_after_id = None

    def apply_theme(self, is_dark: bool | None = None) -> None:
        """Refresh non-CTk Canvas surfaces inside MiniVideoPlayer for Light/Dark."""
        dark = is_dark_appearance() if is_dark is None else bool(is_dark)
        if self._destroyed or not self.winfo_exists():
            return
        try:
            self.gain_slider.apply_theme(dark)
            self.vu_canvas.configure(bg="#0F131C" if dark else "#F8FAFC")
            self._relayout_vu_canvas(self._vu_h, is_dark=dark)
        except tk.TclError:
            pass

    def _relayout_vu_canvas(self, vu_h: int, is_dark: bool | None = None) -> None:
        """Redraw smooth solid dimmed zones and 0..-60 (6 dB step) markers to match vu_h."""
        dark = is_dark_appearance() if is_dark is None else bool(is_dark)
        self._vu_h = max(80, int(vu_h))
        self.vu_canvas.delete("vu_static")
        self.vu_canvas.delete("vu_seg")
        usable_h = self._vu_h - VU_TOP_PAD - VU_BOTTOM_PAD
        y_bottom = self._vu_h - VU_BOTTOM_PAD

        yellow_thresh = _db_to_meter_norm(-20.0)
        red_thresh = _db_to_meter_norm(-9.0)
        y_yellow = y_bottom - (yellow_thresh * usable_h)
        y_red = y_bottom - (red_thresh * usable_h)

        dim_green = "#165226" if dark else "#BBF7D0"
        dim_yellow = "#6B4D0E" if dark else "#FDE68A"
        dim_red = "#6B141D" if dark else "#FECACA"
        tick_fill = "#9CA3AF" if dark else "#64748B"
        label_fill = "#D1D5DB" if dark else "#334155"

        for bx0, bx1 in ((self._l_x0, self._l_x1), (self._r_x0, self._r_x1)):
            self.vu_canvas.create_rectangle(
                bx0, y_yellow, bx1, y_bottom, fill=dim_green, width=0, tags="vu_static"
            )
            self.vu_canvas.create_rectangle(
                bx0, y_red, bx1, y_yellow, fill=dim_yellow, width=0, tags="vu_static"
            )
            self.vu_canvas.create_rectangle(
                bx0, VU_TOP_PAD, bx1, y_red, fill=dim_red, width=0, tags="vu_static"
            )

        tick_x0 = self._r_x1 + 3
        tick_x1 = tick_x0 + 4
        label_x = tick_x1 + max(11, (self._vu_w - tick_x1) // 2)
        for db_mark in range(0, -61, -6):
            norm_m = _db_to_meter_norm(db_mark)
            y_m = y_bottom - (norm_m * usable_h)
            self.vu_canvas.create_line(
                tick_x0, y_m, tick_x1, y_m, fill=tick_fill, width=1, tags="vu_static"
            )
            self.vu_canvas.create_text(
                label_x,
                y_m,
                text=str(db_mark),
                fill=label_fill,
                font=("Segoe UI", 9, "bold"),
                tags="vu_static",
            )

        self.vu_canvas.tag_lower("vu_static")
        self._draw_vu_level(
            self._latest_vu_l_db,
            self._latest_vu_r_db,
            self._peak_vu_l_db,
            self._peak_vu_r_db,
        )

    def _on_vu_configure(self, event: tk.Event) -> None:
        new_h = int(getattr(event, "height", 0))
        if new_h < 80 or new_h == self._vu_h:
            return
        self._relayout_vu_canvas(new_h)

    def _draw_channel_bar(
        self,
        x0: int,
        x1: int,
        level_db: float,
        peak_db: float,
        green_id: int,
        yellow_id: int,
        red_id: int,
        peak_id: int,
    ) -> None:
        usable_h = self._vu_h - VU_TOP_PAD - VU_BOTTOM_PAD
        y_bottom = self._vu_h - VU_BOTTOM_PAD
        norm = _db_to_meter_norm(level_db)
        peak_norm = _db_to_meter_norm(peak_db)

        yellow_thresh = _db_to_meter_norm(-20.0)
        red_thresh = _db_to_meter_norm(-9.0)

        def _y(n: float) -> float:
            return y_bottom - (n * usable_h)

        self.vu_canvas.coords(
            green_id,
            x0,
            _y(min(norm, yellow_thresh)) if norm > 0.0 else y_bottom,
            x1,
            y_bottom,
        )
        if norm > yellow_thresh:
            self.vu_canvas.coords(
                yellow_id, x0, _y(min(norm, red_thresh)), x1, _y(yellow_thresh)
            )
        else:
            self.vu_canvas.coords(yellow_id, x0, y_bottom, x1, y_bottom)

        if norm > red_thresh:
            self.vu_canvas.coords(red_id, x0, _y(norm), x1, _y(red_thresh))
        else:
            self.vu_canvas.coords(red_id, x0, y_bottom, x1, y_bottom)

        peak_y = _y(peak_norm)
        if peak_norm > 0.01:
            if peak_norm > red_thresh:
                peak_color = "#F87171"
            elif peak_norm > yellow_thresh:
                peak_color = "#FACC15"
            else:
                peak_color = "#4ADE80"
            self.vu_canvas.coords(peak_id, x0, max(VU_TOP_PAD, peak_y - 3), x1, peak_y)
            self.vu_canvas.itemconfigure(peak_id, fill=peak_color)
        else:
            self.vu_canvas.coords(peak_id, x0, y_bottom + 4, x1, y_bottom + 4)

    def _draw_vu_level(
        self,
        l_db: float,
        r_db: float,
        peak_l_db: float,
        peak_r_db: float,
    ) -> None:
        """Draw stereo L and R green (-60..-20), yellow (-20..-9), red (-9..0 dB) bars."""
        if self._destroyed or not self.winfo_exists():
            return
        try:
            self._draw_channel_bar(
                self._l_x0,
                self._l_x1,
                l_db,
                peak_l_db,
                self._vu_l_green,
                self._vu_l_yellow,
                self._vu_l_red,
                self._vu_l_peak,
            )
            self._draw_channel_bar(
                self._r_x0,
                self._r_x1,
                r_db,
                peak_r_db,
                self._vu_r_green,
                self._vu_r_yellow,
                self._vu_r_red,
                self._vu_r_peak,
            )
        except tk.TclError:
            pass

    def destroy(self) -> None:
        """Release OpenCV capture, FFmpeg audio pipes, and sounddevice resources."""
        self._destroyed = True
        for var, trace_attr in (
            (self._output_res_var, "_res_trace_id"),
            (self._output_fps_var, "_fps_trace_id"),
        ):
            tid = getattr(self, trace_attr, None)
            if tid is not None:
                try:
                    var.trace_remove("write", tid)
                except Exception:
                    pass
                setattr(self, trace_attr, None)
        self.mute_monitor()
        self._stop_video_capture()
        self._stop_vu_capture()
        self._stop_speaker_playback()
        self._current_photo = None
        super().destroy()
