import os
import time
import tkinter as tk
from tkinter import filedialog, messagebox
from typing import Any, Callable
import uuid

import customtkinter as ctk

from .stream_engine import STATUS_LIVE, STATUS_OFFLINE, STATUS_RECONNECTING
from .utils import (
    STREAM_OUTPUT_FPS_OPTIONS,
    STREAM_OUTPUT_RESOLUTIONS,
    THEME_BORDER,
    THEME_BORDER_STRONG,
    THEME_BTN_NEUTRAL,
    THEME_BTN_NEUTRAL_HOVER,
    THEME_PANEL,
    THEME_SURFACE,
    THEME_DANGER,
    THEME_DANGER_HOVER,
    THEME_DANGER_SOFT_HOVER,
    THEME_SUCCESS,
    THEME_SUCCESS_HOVER,
    THEME_TEXT_MUTED,
    THEME_TEXT_PRIMARY,
    THEME_TEXT_SECONDARY,
    DisplayMappedOptionMenu,
    PillToggleSwitch,
    create_chevron_icon,
    create_folder_icon,
    create_gear_icon,
    create_stop_icon,
    create_trash_icon,
    format_short_resolution,
    normalize_output_fps,
    normalize_output_resolution,
)
from .video_preview import MiniVideoPlayer

DEFAULT_RTMP_URL = "rtmp://a.rtmp.youtube.com/live2"
MIN_VIDEO_BITRATE_KBPS = 2500
DEFAULT_VIDEO_BITRATE_KBPS = 6000


def parse_bitrate_kbps(
    raw_value: Any,
    default: int = DEFAULT_VIDEO_BITRATE_KBPS,
) -> int:
    """Parse a bitrate like ``'6000k'`` or ``6000`` into integer kbps (min 2500)."""
    text = str(raw_value or "").strip().lower()
    if text.endswith("k"):
        text = text[:-1].strip()
    if not text or not text.isdigit():
        return max(MIN_VIDEO_BITRATE_KBPS, int(default))
    return max(MIN_VIDEO_BITRATE_KBPS, int(text))

STATUS_STYLES: dict[str, tuple[str, Any, Any]] = {
    STATUS_LIVE: ("● LIVE", ("#B91C1C", "#F87171"), ("#FDECEC", "#2A1316")),
    STATUS_RECONNECTING: ("● RECONNECTING", ("#B45309", "#FBBF24"), ("#FEF3C7", "#2D2110")),
    STATUS_OFFLINE: ("● OFFLINE", ("#6B7280", "#8B93A4"), ("#F1F3F7", "#1B1F2A")),
}


def truncate_path(path: str, max_len: int = 38) -> str:
    """Shorten a file path cleanly, preferring filename for compact cards."""
    if not path:
        return "No file selected"
    filename = os.path.basename(path)
    if len(filename) <= max_len:
        return filename
    return "..." + filename[-(max_len - 3):]


class CollapsibleStreamCard(ctk.CTkFrame):
    """Broadcast-grade dark collapsible card for configuring, previewing, and controlling a stream."""

    def __init__(
        self,
        master: Any,
        stream_data: dict[str, Any] | None = None,
        on_start: Callable[["CollapsibleStreamCard"], None] | None = None,
        on_stop: Callable[["CollapsibleStreamCard"], None] | None = None,
        on_delete: Callable[["CollapsibleStreamCard"], None] | None = None,
        on_change: Callable[["CollapsibleStreamCard"], None] | None = None,
        on_open_settings: Callable[[], None] | None = None,
        **kwargs: Any,
    ) -> None:
        super().__init__(
            master,
            fg_color=THEME_SURFACE,
            corner_radius=12,
            border_width=1,
            border_color=THEME_BORDER,
            **kwargs,
        )

        data = stream_data or {}
        self.stream_id: str = data.get("stream_id") or str(uuid.uuid4())
        self.video_path: str = (data.get("video_path") or "").strip()
        self._initial_gain_db: float = float(data.get("audio_gain_db", 0.0))
        self._initial_output_resolution: str = normalize_output_resolution(
            data.get("output_resolution")
        )
        self._initial_output_fps: str = normalize_output_fps(data.get("output_fps"))
        self.output_res_var = ctk.StringVar(value=self._initial_output_resolution)
        self.output_fps_var = ctk.StringVar(value=self._initial_output_fps)
        self._expanded: bool = bool(data.get("expanded", True))
        self._current_status: str = STATUS_OFFLINE
        self._key_visible: bool = False
        self._save_after_id: str | None = None
        self._timer_running: bool = False
        self._timer_start_time: float | None = None
        self._timer_after_id: str | None = None

        self._on_start = on_start
        self._on_stop = on_stop
        self._on_delete = on_delete
        self._on_change = on_change
        self._on_open_settings = on_open_settings
        # Bulk-selection state, shared with the dashboard list view.
        self.select_var = ctk.BooleanVar(value=False)
        self.on_select_change: Callable[[], None] | None = None

        self.title_var = ctk.StringVar(value=data.get("title") or "Stream 01")
        self.rtmp_url_var = ctk.StringVar(
            value=data.get("rtmp_url") or DEFAULT_RTMP_URL
        )
        self.stream_key_var = ctk.StringVar(value=data.get("stream_key") or "")
        init_bitrate = parse_bitrate_kbps(
            data.get("video_bitrate"), default=DEFAULT_VIDEO_BITRATE_KBPS
        )
        self._init_bitrate_str: str = str(init_bitrate)
        self._bitrate_customized: bool = bool(data.get("bitrate_customized", False))
        self.bitrate_var = ctk.StringVar(value=self._init_bitrate_str)
        self.loop_var = ctk.BooleanVar(value=bool(data.get("loop", True)))

        self._build_header()
        self._build_body()
        self._apply_collapse_state(notify=False)
        self.update_status(STATUS_OFFLINE, "00:00:00")
        self._bind_change_events()

    def _build_header(self) -> None:
        """Build the broadcast card top header with title, status pill, timer, and actions."""
        self.header_frame = ctk.CTkFrame(
            self,
            fg_color="transparent",
            corner_radius=0,
        )
        self.header_frame.pack(fill="x", padx=18, pady=(14, 8))
        self.header_frame.grid_columnconfigure(0, weight=1)

        # Title + Sub-row (Rounded Status Pill + Timer + Collapsed Summary)
        title_stack = ctk.CTkFrame(self.header_frame, fg_color="transparent")
        title_stack.grid(row=0, column=0, padx=(0, 10), pady=0, sticky="ew")
        title_stack.grid_columnconfigure(0, weight=1)

        self.title_entry = ctk.CTkEntry(
            title_stack,
            textvariable=self.title_var,
            height=30,
            corner_radius=0,
            fg_color=THEME_SURFACE,
            border_color=THEME_SURFACE,
            border_width=0,
            text_color=THEME_TEXT_PRIMARY,
            font=ctk.CTkFont(family="Segoe UI", size=16, weight="bold"),
            placeholder_text="Stream Title (e.g. Stream 01)",
        )
        self.title_entry.grid(row=0, column=0, sticky="ew")
        try:
            self.title_entry._entry.grid_configure(padx=0)
        except Exception:
            pass

        status_row = ctk.CTkFrame(title_stack, fg_color="transparent")
        status_row.grid(row=1, column=0, pady=(4, 0), sticky="ew")

        # Single CTkButton capsule pill so corners are smoothly rounded (no inner label clipping)
        self.status_pill = ctk.CTkButton(
            status_row,
            text="● OFFLINE",
            width=94,
            height=24,
            corner_radius=12,
            border_width=0,
            hover=False,
            fg_color=("#E2E8F0", "#1E2534"),
            text_color=THEME_TEXT_MUTED,
            font=ctk.CTkFont(family="Segoe UI", size=12, weight="bold"),
            command=self.toggle_collapse,
        )
        from .dashboard_tools import make_select_checkbox

        self.select_chk = make_select_checkbox(
            status_row,
            self.select_var,
            lambda: self.on_select_change() if self.on_select_change else None,
        )
        self.select_chk.pack(side="left", padx=(0, 8))
        self.status_pill.pack(side="left", padx=(0, 8))
        self.status_badge = self.status_pill

        self.uptime_label = ctk.CTkLabel(
            status_row,
            text="00:00:00",
            text_color=THEME_TEXT_SECONDARY,
            font=ctk.CTkFont(family="Segoe UI", size=13, weight="bold"),
            width=68,
            anchor="w",
        )
        self.uptime_label.pack(side="left")

        self.collapsed_summary_label = ctk.CTkLabel(
            status_row,
            text="",
            text_color=THEME_TEXT_MUTED,
            font=ctk.CTkFont(family="Segoe UI", size=12, weight="normal"),
            anchor="w",
        )

        # Right Action Buttons: ▶ Start | Stop | 🗑 | ⚙ | Expand/Collapse Chevron
        actions_frame = ctk.CTkFrame(self.header_frame, fg_color="transparent")
        actions_frame.grid(row=0, column=1, padx=0, pady=2, sticky="e")

        self.start_btn = ctk.CTkButton(
            actions_frame,
            text="▶ Start",
            width=84,
            height=36,
            corner_radius=8,
            fg_color=THEME_SUCCESS,
            hover_color=THEME_SUCCESS_HOVER,
            text_color="#FFFFFF",
            font=ctk.CTkFont(family="Segoe UI", size=14, weight="bold"),
            command=self._handle_start,
        )
        self.start_btn.pack(side="left", padx=(0, 6))

        self._stop_icon_disabled = create_stop_icon(
            size=(11, 11), color="#94A3B8", light_color="#64748B"
        )
        self._stop_icon_active = create_stop_icon(size=(11, 11), color="#FFFFFF")
        self.stop_btn = ctk.CTkButton(
            actions_frame,
            text="Stop",
            image=self._stop_icon_disabled,
            compound="left",
            width=82,
            height=36,
            corner_radius=8,
            fg_color=THEME_BTN_NEUTRAL,
            hover_color=THEME_DANGER_HOVER,
            border_width=0,
            border_color=THEME_BORDER_STRONG,
            text_color=THEME_TEXT_MUTED,
            font=ctk.CTkFont(family="Segoe UI", size=14, weight="bold"),
            state="disabled",
            command=self._handle_stop,
        )
        self.stop_btn.pack(side="left", padx=(0, 6))

        self._trash_icon = create_trash_icon(size=(16, 16), color="#94A3B8")
        self.delete_btn = ctk.CTkButton(
            actions_frame,
            text="",
            image=self._trash_icon,
            width=34,
            height=34,
            corner_radius=8,
            fg_color=THEME_BTN_NEUTRAL,
            hover_color=THEME_DANGER_SOFT_HOVER,
            border_width=0,
            border_color=THEME_BORDER,
            command=self._handle_delete,
        )
        self.delete_btn.pack(side="left", padx=(0, 6))

        self._gear_icon = create_gear_icon(size=(16, 16), color="#94A3B8")
        self.card_settings_btn = ctk.CTkButton(
            actions_frame,
            text="",
            image=self._gear_icon,
            width=34,
            height=34,
            corner_radius=8,
            fg_color=THEME_BTN_NEUTRAL,
            hover_color=THEME_BTN_NEUTRAL_HOVER,
            border_width=0,
            border_color=THEME_BORDER,
            command=self._handle_open_settings,
        )
        self.card_settings_btn.pack(side="left", padx=(0, 6))

        self._chevron_up_icon = create_chevron_icon(direction="up", size=(15, 15))
        self._chevron_down_icon = create_chevron_icon(direction="down", size=(15, 15))
        self.toggle_btn = ctk.CTkButton(
            actions_frame,
            text="",
            image=self._chevron_up_icon if self._expanded else self._chevron_down_icon,
            width=34,
            height=34,
            corner_radius=8,
            fg_color=THEME_BTN_NEUTRAL,
            hover_color=THEME_BTN_NEUTRAL_HOVER,
            border_width=0,
            border_color=THEME_BORDER,
            command=self.toggle_collapse,
        )
        self.toggle_btn.pack(side="left")

        for clickable in (self.header_frame, status_row, self.uptime_label, self.collapsed_summary_label):
            clickable.bind("<Button-1>", lambda _e: self.toggle_collapse())

        # Thin header separator
        self.header_divider = ctk.CTkFrame(
            self, height=1, fg_color=THEME_BORDER, corner_radius=0
        )
        self.header_divider.pack(fill="x", padx=18, pady=(0, 6))

    def _build_body(self) -> None:
        """Build vertical card body: Middle Video+Audio side-by-side, Bottom stacked controls."""
        self.body_frame = ctk.CTkFrame(self, fg_color="transparent")
        self.body_frame.grid_columnconfigure(0, weight=1)

        # Bottom Controls Frame created before video_player so toggles_row exists for switch_parent
        self.settings_frame = ctk.CTkFrame(self.body_frame, fg_color="transparent")
        self.settings_frame.grid(
            row=1, column=0, padx=12, pady=(6, 10), sticky="ew"
        )
        self.settings_frame.grid_columnconfigure(1, weight=1)

        # Row 0: Browse Video (.mp4) + selected filename
        self._folder_icon = create_folder_icon(size=(15, 15), color="#C9CED8")
        self.browse_btn = ctk.CTkButton(
            self.settings_frame,
            text="Browse Video (.mp4)",
            image=self._folder_icon,
            compound="left",
            width=186,
            height=36,
            corner_radius=8,
            fg_color=THEME_BTN_NEUTRAL,
            hover_color=THEME_BTN_NEUTRAL_HOVER,
            border_width=0,
            border_color=THEME_BORDER_STRONG,
            text_color=THEME_TEXT_PRIMARY,
            font=ctk.CTkFont(family="Segoe UI", size=13, weight="bold"),
            command=self._browse_video,
        )
        self.browse_btn.grid(row=0, column=0, padx=(0, 12), pady=(2, 8), sticky="w")

        self.video_path_label = ctk.CTkLabel(
            self.settings_frame,
            text=truncate_path(self.video_path),
            text_color=THEME_TEXT_MUTED if not self.video_path else THEME_TEXT_PRIMARY,
            font=ctk.CTkFont(family="Segoe UI", size=13, weight="normal"),
            anchor="w",
        )
        self.video_path_label.grid(row=0, column=1, pady=(2, 8), sticky="ew")

        # Row 1: Inline RTMP Server URL
        ctk.CTkLabel(
            self.settings_frame,
            text="RTMP Server URL",
            text_color=THEME_TEXT_MUTED,
            font=ctk.CTkFont(family="Segoe UI", size=13, weight="normal"),
            width=142,
            anchor="w",
        ).grid(row=1, column=0, padx=(0, 10), pady=(0, 8), sticky="w")

        self.rtmp_entry = ctk.CTkEntry(
            self.settings_frame,
            textvariable=self.rtmp_url_var,
            height=34,
            corner_radius=8,
            fg_color=THEME_PANEL,
            border_color=THEME_BORDER,
            border_width=1,
            text_color=THEME_TEXT_PRIMARY,
            font=ctk.CTkFont(family="Segoe UI", size=13, weight="normal"),
            placeholder_text=DEFAULT_RTMP_URL,
        )
        self.rtmp_entry.grid(row=1, column=1, pady=(0, 8), sticky="ew")

        # Row 2: Inline Stream Key + Show Button
        ctk.CTkLabel(
            self.settings_frame,
            text="Stream Key",
            text_color=THEME_TEXT_MUTED,
            font=ctk.CTkFont(family="Segoe UI", size=13, weight="normal"),
            width=142,
            anchor="w",
        ).grid(row=2, column=0, padx=(0, 10), pady=(0, 8), sticky="w")

        key_row = ctk.CTkFrame(self.settings_frame, fg_color="transparent")
        key_row.grid(row=2, column=1, pady=(0, 8), sticky="ew")
        key_row.grid_columnconfigure(0, weight=1)

        self.stream_key_entry = ctk.CTkEntry(
            key_row,
            textvariable=self.stream_key_var,
            height=34,
            corner_radius=8,
            show="•",
            fg_color=THEME_PANEL,
            border_color=THEME_BORDER,
            border_width=1,
            text_color=THEME_TEXT_PRIMARY,
            font=ctk.CTkFont(family="Segoe UI", size=13, weight="normal"),
            placeholder_text="xxxx-xxxx-xxxx-xxxx-xxxx",
        )
        self.stream_key_entry.grid(row=0, column=0, padx=(0, 8), sticky="ew")

        self.toggle_key_btn = ctk.CTkButton(
            key_row,
            text="Show",
            width=72,
            height=34,
            corner_radius=8,
            fg_color=THEME_BTN_NEUTRAL,
            hover_color=THEME_BTN_NEUTRAL_HOVER,
            border_width=0,
            border_color=THEME_BORDER_STRONG,
            text_color=THEME_TEXT_PRIMARY,
            font=ctk.CTkFont(family="Segoe UI", size=13, weight="bold"),
            command=self._toggle_stream_key_visibility,
        )
        self.toggle_key_btn.grid(row=0, column=1, sticky="e")

        # Row 3: Per-Stream Custom Video Bitrate (kbps, Min 2500, no upper cap)
        ctk.CTkLabel(
            self.settings_frame,
            text="Bitrate (kbps)",
            text_color=THEME_TEXT_MUTED,
            font=ctk.CTkFont(family="Segoe UI", size=13, weight="normal"),
            width=142,
            anchor="w",
        ).grid(row=3, column=0, padx=(0, 10), pady=(0, 8), sticky="w")

        bitrate_row = ctk.CTkFrame(self.settings_frame, fg_color="transparent")
        bitrate_row.grid(row=3, column=1, pady=(0, 8), sticky="ew")

        self.bitrate_entry = ctk.CTkEntry(
            bitrate_row,
            textvariable=self.bitrate_var,
            width=140,
            height=34,
            corner_radius=8,
            fg_color=THEME_PANEL,
            border_color=THEME_BORDER,
            border_width=1,
            text_color=THEME_TEXT_PRIMARY,
            font=ctk.CTkFont(family="Segoe UI", size=13, weight="bold"),
            placeholder_text="6000",
        )
        self.bitrate_entry.pack(side="left", padx=(0, 10))
        try:
            vcmd = (self.register(self._validate_bitrate_key), "%P")
            self.bitrate_entry._entry.configure(
                validate="key", validatecommand=vcmd
            )
        except Exception:
            pass

        ctk.CTkLabel(
            bitrate_row,
            text="kbps  (Min 2500)",
            text_color=THEME_TEXT_MUTED,
            font=ctk.CTkFont(family="Segoe UI", size=12, weight="normal"),
            anchor="w",
        ).pack(side="left")

        # Row 4: Custom Output Resolution & Frame Rate (left label + 2 compact centered pickers)
        ctk.CTkLabel(
            self.settings_frame,
            text="Resolution & Frame Rate",
            text_color=THEME_TEXT_MUTED,
            font=ctk.CTkFont(family="Segoe UI", size=13, weight="normal"),
            width=186,
            anchor="w",
        ).grid(row=4, column=0, padx=(0, 12), pady=(0, 8), sticky="w")

        output_row = ctk.CTkFrame(self.settings_frame, fg_color="transparent")
        output_row.grid(row=4, column=1, pady=(0, 8), sticky="ew")

        self.output_res_menu = DisplayMappedOptionMenu(
            output_row,
            values=STREAM_OUTPUT_RESOLUTIONS,
            variable=self.output_res_var,
            display_formatter=format_short_resolution,
            width=114,
            height=34,
            corner_radius=8,
            fg_color=THEME_PANEL,
            border_color=THEME_BORDER,
            hover_border_color=THEME_BORDER_STRONG,
            text_color=THEME_TEXT_PRIMARY,
            font=ctk.CTkFont(family="Segoe UI", size=13, weight="bold"),
            dropdown_font=ctk.CTkFont(family="Segoe UI", size=13, weight="normal"),
            popup_min_width=184,
            command=lambda _v: self._notify_change_now(),
        )
        self.output_res_menu.pack(side="left", padx=(0, 10))

        self.output_fps_menu = DisplayMappedOptionMenu(
            output_row,
            values=STREAM_OUTPUT_FPS_OPTIONS,
            variable=self.output_fps_var,
            width=114,
            height=34,
            corner_radius=8,
            fg_color=THEME_PANEL,
            border_color=THEME_BORDER,
            hover_border_color=THEME_BORDER_STRONG,
            text_color=THEME_TEXT_PRIMARY,
            font=ctk.CTkFont(family="Segoe UI", size=13, weight="bold"),
            dropdown_font=ctk.CTkFont(family="Segoe UI", size=13, weight="normal"),
            popup_min_width=128,
            command=lambda _v: self._notify_change_now(),
        )
        self.output_fps_menu.pack(side="left")

        # Row 5: Bottom Toggles (Loop Left + Preview ON/OFF Right — matched slider style)
        self.toggles_row = ctk.CTkFrame(self.settings_frame, fg_color="transparent")
        self.toggles_row.grid(
            row=5, column=0, columnspan=2, pady=(2, 0), sticky="ew"
        )

        self.loop_switch = PillToggleSwitch(
            self.toggles_row,
            text="Loop Video",
            variable=self.loop_var,
            onvalue=True,
            offvalue=False,
            on_color="#2563EB",
            off_color="#EF4444",
            font=ctk.CTkFont(family="Segoe UI", size=13, weight="bold"),
            text_color=THEME_TEXT_PRIMARY,
            command=self._on_toggle_loop,
        )
        self.loop_switch.pack(side="left")

        # Middle Section: Side-by-Side 16:9 Video Preview + OBS Audio Strip
        self.preview_container = ctk.CTkFrame(self.body_frame, fg_color="transparent")
        self.preview_container.grid(
            row=0, column=0, padx=12, pady=(6, 4), sticky="ew"
        )

        self.video_player = MiniVideoPlayer(
            self.preview_container,
            video_path=self.video_path,
            initial_gain_db=self._initial_gain_db,
            initial_output_resolution=self._initial_output_resolution,
            initial_output_fps=self._initial_output_fps,
            output_res_var=self.output_res_var,
            output_fps_var=self.output_fps_var,
            switch_parent=self.toggles_row,
            on_gain_change=lambda _val: self._schedule_change(),
            on_output_change=lambda _res, _fps: self._notify_change_now(),
        )
        self.video_player.pack(fill="both", expand=True)

    def _bind_change_events(self) -> None:
        """Bind auto-save triggers after initial values are populated."""
        self.title_var.trace_add("write", lambda *_: self._schedule_change())
        self.rtmp_url_var.trace_add("write", lambda *_: self._schedule_change())
        self.stream_key_var.trace_add("write", lambda *_: self._schedule_change())
        self.bitrate_var.trace_add("write", lambda *_: self._on_bitrate_edit())

        for entry in (self.title_entry, self.rtmp_entry, self.stream_key_entry):
            entry.bind("<FocusOut>", lambda _e: self._notify_change_now())
            entry.bind("<Return>", lambda _e: self._notify_change_now())

        self.bitrate_entry.bind(
            "<FocusOut>", lambda _e: self._normalize_bitrate(notify=True)
        )
        self.bitrate_entry.bind(
            "<Return>", lambda _e: self._normalize_bitrate(notify=True)
        )

    def _validate_bitrate_key(self, proposed: str) -> bool:
        """Allow empty string (while clearing) or digits only; no upper cap."""
        return proposed == "" or proposed.isdigit()

    def _on_bitrate_edit(self) -> None:
        """Visual red border if temporarily below 2500 kbps while typing; schedule save."""
        raw = self.bitrate_var.get().strip()
        if raw != self._init_bitrate_str:
            self._bitrate_customized = True
        is_valid = raw.isdigit() and int(raw) >= MIN_VIDEO_BITRATE_KBPS
        try:
            self.bitrate_entry.configure(
                border_color=THEME_BORDER if is_valid else "#EF4444"
            )
        except tk.TclError:
            pass
        if is_valid:
            self._schedule_change()

    def _normalize_bitrate(self, notify: bool = True) -> int:
        """Enforce minimum 2500 kbps on FocusOut, Return, or Start."""
        raw = self.bitrate_var.get().strip()
        if not raw or not raw.isdigit():
            val = MIN_VIDEO_BITRATE_KBPS
        else:
            val = max(MIN_VIDEO_BITRATE_KBPS, int(raw))
        target_str = str(val)
        if target_str != self._init_bitrate_str:
            self._bitrate_customized = True
        if self.bitrate_var.get() != target_str:
            self.bitrate_var.set(target_str)
        try:
            self.bitrate_entry.configure(border_color=THEME_BORDER)
        except tk.TclError:
            pass
        if notify:
            self._notify_change_now()
        return val

    def _on_toggle_loop(self) -> None:
        """Persist Loop toggle change immediately."""
        self._notify_change_now()

    def _schedule_change(self, delay_ms: int = 350) -> None:
        """Debounce text-field auto-save callbacks."""
        self._cancel_pending_save()
        try:
            self._save_after_id = self.after(delay_ms, self._notify_change_now)
        except tk.TclError:
            self._save_after_id = None

    def _cancel_pending_save(self) -> None:
        if self._save_after_id is not None:
            try:
                self.after_cancel(self._save_after_id)
            except tk.TclError:
                pass
            self._save_after_id = None

    def _notify_change_now(self) -> None:
        """Immediately invoke the auto-save callback if configured."""
        self._cancel_pending_save()
        if self._on_change is not None:
            self._on_change(self)

    def toggle_collapse(self) -> None:
        """Toggle visibility of the collapsible body section."""
        self._expanded = not self._expanded
        self._apply_collapse_state(notify=True)

    def set_expanded(self, expanded: bool, notify: bool = True) -> None:
        """Programmatically expand or collapse this stream card."""
        target = bool(expanded)
        if target == self._expanded:
            return
        self._expanded = target
        self._apply_collapse_state(notify=notify)

    def set_preview_visible(self, visible: bool) -> None:
        """Show or hide the middle video preview & audio mixer dock on this card."""
        if visible:
            self.preview_container.grid(
                row=0, column=0, padx=12, pady=(6, 4), sticky="ew"
            )
        else:
            self.preview_container.grid_remove()

    def _format_collapsed_summary(self) -> str:
        """Build a concise summary shown next to timer when card is collapsed."""
        vid = os.path.basename(self.video_path) if self.video_path else "No video"
        if len(vid) > 22:
            vid = "..." + vid[-19:]
        res = self.video_player.output_resolution.split()[0]
        fps = self.video_player.output_fps
        kbps = self.bitrate_var.get().strip() or "6000"
        return f"•  {vid}  |  {res} @ {fps}  |  {kbps}k"

    def _apply_collapse_state(self, notify: bool = True) -> None:
        if self._expanded:
            self.toggle_btn.configure(image=self._chevron_up_icon)
            self.collapsed_summary_label.pack_forget()
            self.header_divider.pack(fill="x", padx=16, pady=(0, 4))
            self.body_frame.pack(fill="x", padx=4, pady=(0, 6))
        else:
            self.toggle_btn.configure(image=self._chevron_down_icon)
            self.collapsed_summary_label.configure(text=self._format_collapsed_summary())
            self.collapsed_summary_label.pack(side="left", padx=(6, 0), fill="x", expand=True)
            self.header_divider.pack_forget()
            self.body_frame.pack_forget()
        if notify:
            self._notify_change_now()

    def _browse_video(self) -> None:
        """Open file picker for .mp4 video selection and update preview + config."""
        initial_dir = (
            os.path.dirname(self.video_path)
            if self.video_path and os.path.isdir(os.path.dirname(self.video_path))
            else os.getcwd()
        )
        selected_path = filedialog.askopenfilename(
            title="Select Video File",
            initialdir=initial_dir,
            filetypes=[
                ("MP4 Video Files", "*.mp4"),
                ("All Video Files", "*.mp4 *.mkv *.mov *.flv *.avi"),
                ("All Files", "*.*"),
            ],
        )
        if not selected_path:
            return

        self.video_path = os.path.normpath(selected_path)
        self.video_path_label.configure(
            text=truncate_path(self.video_path),
            text_color=THEME_TEXT_PRIMARY,
        )
        self.video_player.load_video(self.video_path)
        self._notify_change_now()

    def _toggle_stream_key_visibility(self) -> None:
        """Toggle masking on the Stream Key input."""
        self._key_visible = not self._key_visible
        if self._key_visible:
            self.stream_key_entry.configure(show="")
            self.toggle_key_btn.configure(text="Hide")
        else:
            self.stream_key_entry.configure(show="•")
            self.toggle_key_btn.configure(text="Show")

    def _handle_start(self) -> None:
        self._normalize_bitrate(notify=False)
        if self._current_status == STATUS_OFFLINE and self._on_start is not None:
            self._on_start(self)

    def _handle_stop(self) -> None:
        if self._current_status != STATUS_OFFLINE and self._on_stop is not None:
            self._on_stop(self)

    def _handle_open_settings(self) -> None:
        if self._on_open_settings is not None:
            self._on_open_settings()

    def _handle_delete(self) -> None:
        stream_title = self.title_var.get().strip() or "this stream"
        confirmed = messagebox.askyesno(
            "Delete Stream",
            f"Are you sure you want to delete '{stream_title}'?",
            parent=self.winfo_toplevel(),
        )
        if confirmed and self._on_delete is not None:
            self._on_delete(self)

    @property
    def current_status(self) -> str:
        return self._current_status

    def get_uptime_str(self) -> str:
        """Return the card's current live duration timer string (``HH:MM:SS``)."""
        if not self._timer_running or self._timer_start_time is None:
            return "00:00:00"
        elapsed = max(0, int(time.monotonic() - self._timer_start_time))
        hours, remainder = divmod(elapsed, 3600)
        minutes, secs = divmod(remainder, 60)
        return f"{hours:02d}:{minutes:02d}:{secs:02d}"

    def start_live_timer(self) -> None:
        """Start the dedicated per-stream HH:MM:SS session duration timer."""
        if not self._timer_running:
            self._timer_running = True
            self._timer_start_time = time.monotonic()
            self.uptime_label.configure(text="00:00:00")
            self._schedule_timer_tick()

    def stop_live_timer(self) -> None:
        """Stop the live duration timer and reset display to 00:00:00."""
        self._timer_running = False
        self._timer_start_time = None
        self._cancel_timer_tick()
        if self.winfo_exists():
            try:
                self.uptime_label.configure(text="00:00:00")
            except tk.TclError:
                pass

    def _schedule_timer_tick(self) -> None:
        self._cancel_timer_tick()
        if self._timer_running and self.winfo_exists():
            try:
                self._timer_after_id = self.after(500, self._tick_live_timer)
            except tk.TclError:
                self._timer_after_id = None

    def _cancel_timer_tick(self) -> None:
        if self._timer_after_id is not None:
            try:
                self.after_cancel(self._timer_after_id)
            except tk.TclError:
                pass
            self._timer_after_id = None

    def _tick_live_timer(self) -> None:
        """Update the HH:MM:SS live duration counter cleanly without drift."""
        self._timer_after_id = None
        if not self._timer_running or self._timer_start_time is None:
            return

        elapsed = max(0, int(time.monotonic() - self._timer_start_time))
        hours, remainder = divmod(elapsed, 3600)
        minutes, secs = divmod(remainder, 60)
        try:
            self.uptime_label.configure(text=f"{hours:02d}:{minutes:02d}:{secs:02d}")
        except tk.TclError:
            return

        self._schedule_timer_tick()

    def update_status(self, status: str, uptime: str | None = None) -> None:
        """Update the status badge pill, live timer state, and Start/Stop buttons."""
        self._current_status = status
        badge_text, badge_fg, badge_bg = STATUS_STYLES.get(
            status, STATUS_STYLES[STATUS_OFFLINE]
        )
        pill_width = 132 if status == STATUS_RECONNECTING else (78 if status == STATUS_LIVE else 94)
        self.status_pill.configure(
            width=pill_width,
            fg_color=badge_bg,
            text=badge_text,
            text_color=badge_fg,
        )

        if status == STATUS_OFFLINE:
            self.stop_live_timer()
            self.start_btn.configure(
                state="normal",
                fg_color=THEME_SUCCESS,
                hover_color=THEME_SUCCESS_HOVER,
                text_color="#FFFFFF",
            )
            self.stop_btn.configure(
                state="disabled",
                image=self._stop_icon_disabled,
                fg_color=THEME_BTN_NEUTRAL,
                border_width=0,
                border_color=THEME_BORDER_STRONG,
                text_color=THEME_TEXT_MUTED,
            )
        else:
            if not self._timer_running:
                self.start_live_timer()
            elif uptime is not None and self._timer_start_time is None:
                self.uptime_label.configure(text=uptime)

            self.start_btn.configure(
                state="disabled",
                fg_color=THEME_BTN_NEUTRAL,
                text_color=THEME_TEXT_MUTED,
            )
            self.stop_btn.configure(
                state="normal",
                image=self._stop_icon_active,
                fg_color=THEME_DANGER,
                hover_color=THEME_DANGER_HOVER,
                border_width=0,
                text_color="#FFFFFF",
            )

    def to_dict(self) -> dict[str, Any]:
        """Serialize the card's configuration to a JSON-friendly dictionary."""
        bitrate_kbps = parse_bitrate_kbps(
            self.bitrate_var.get(), default=MIN_VIDEO_BITRATE_KBPS
        )
        return {
            "stream_id": self.stream_id,
            "title": self.title_var.get().strip() or "Untitled Stream",
            "video_path": self.video_path,
            "rtmp_url": self.rtmp_url_var.get().strip() or DEFAULT_RTMP_URL,
            "stream_key": self.stream_key_var.get().strip(),
            "loop": bool(self.loop_var.get()),
            "video_bitrate": f"{bitrate_kbps}k",
            "bitrate_customized": self._bitrate_customized,
            "audio_gain_db": self.video_player.gain_db,
            "output_resolution": self.video_player.output_resolution,
            "output_fps": self.video_player.output_fps,
            "expanded": self._expanded,
        }

    def get_config(self) -> dict[str, Any]:
        """Alias for ``to_dict``."""
        return self.to_dict()

    def destroy(self) -> None:
        """Cancel pending auto-save and timer callbacks before destroying card."""
        self._cancel_pending_save()
        self._timer_running = False
        self._cancel_timer_tick()
        super().destroy()
