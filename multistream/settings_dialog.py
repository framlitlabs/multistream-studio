import re
from tkinter import messagebox
from typing import Any, Callable

import customtkinter as ctk

from .utils import (
    DEFAULT_APP_SETTINGS,
    THEME_BG,
    THEME_BORDER,
    THEME_BORDER_STRONG,
    THEME_BTN_NEUTRAL,
    THEME_BTN_NEUTRAL_HOVER,
    THEME_NAV_ACTIVE,
    THEME_PANEL,
    THEME_SCROLL_BTN,
    THEME_SCROLL_BTN_HOVER,
    THEME_SURFACE,
    THEME_TEXT_MUTED,
    THEME_TEXT_PRIMARY,
    THEME_TEXT_SECONDARY,
    DisplayMappedOptionMenu,
    PillToggleSwitch,
    get_accent_colors,
)
from .video_preview import list_audio_output_devices

RESOLUTION_OPTIONS = [
    "854x480 (480p)",
    "1280x720 (720p HD)",
    "1920x1080 (1080p Full HD)",
    "2560x1440 (2K QHD)",
    "3840x2160 (4K UHD)",
]

PREVIEW_QUALITY_OPTIONS = [
    "854x480 (480p)",
    "1280x720 (720p HD)",
    "1920x1080 (1080p Full HD)",
]


def _normalize_preview_quality(raw_val: Any) -> str:
    """Normalize preview quality preset (migrating legacy 240p/320p/640p presets)."""
    text = str(raw_val or "").strip()
    if text in PREVIEW_QUALITY_OPTIONS:
        return text
    lowered = text.lower()
    if "1080" in lowered:
        return PREVIEW_QUALITY_OPTIONS[2]
    if "720" in lowered or "high" in lowered or "640x360" in lowered:
        return PREVIEW_QUALITY_OPTIONS[1]
    return PREVIEW_QUALITY_OPTIONS[0]

HARDWARE_ACCEL_OPTIONS = [
    "Auto",
    "NVIDIA NVENC",
    "Intel QSV",
    "CPU Only",
]

STREAMING_MODE_COPY = "Direct Stream Copy (Zero CPU - Recommended)"
STREAMING_MODE_REENCODE = "Custom Re-Encode (Applies Video Resolution & Bitrate)"
STREAMING_MODE_OPTIONS = [STREAMING_MODE_COPY, STREAMING_MODE_REENCODE]

VIDEO_BITRATE_PRESETS = [
    "2500k",
    "4500k",
    "6000k",
    "9000k",
    "12000k",
    "18000k",
    "25000k",
]

ENCODER_OPTIONS = ["libx264", "h264_nvenc", "h264_qsv"]
KEYFRAME_OPTIONS = ["1s", "2s", "3s", "4s"]

THEME_OPTIONS = ["Dark", "Light", "System"]
ACCENT_OPTIONS = ["Blue", "Green", "Dark-Blue"]
CARD_STATE_OPTIONS = ["Expanded", "Collapsed"]
FPS_OPTIONS = ["10 FPS", "15 FPS", "24 FPS", "30 FPS"]
SAMPLE_RATE_OPTIONS = ["44.1 kHz", "48 kHz"]
AUDIO_BITRATE_OPTIONS = ["128 kbps", "160 kbps", "192 kbps", "320 kbps"]

NAV_TABS = [
    ("General", "General"),
    ("Appearance", "Appearance"),
    ("Audio", "Audio"),
    ("Video", "Video"),
    ("Output", "Output"),
]


class SettingsPanel(ctk.CTkFrame):
    """OBS Studio-inspired multi-tab Settings panel (dockable inside main UI or modal)."""

    def __init__(
        self,
        master: Any,
        current_settings: dict[str, Any],
        on_apply: Callable[[dict[str, Any]], None],
        on_open_multiview: Callable[[], None] | None = None,
        on_ok_close: Callable[[], None] | None = None,
        on_cancel: Callable[[], None] | None = None,
        on_back_to_dashboard: Callable[[], None] | None = None,
    ) -> None:
        is_docked = on_back_to_dashboard is not None
        super().__init__(
            master,
            fg_color=THEME_SURFACE if is_docked else THEME_BG,
            corner_radius=10 if is_docked else 0,
            border_width=1 if is_docked else 0,
            border_color=THEME_BORDER,
        )

        self._settings = dict(DEFAULT_APP_SETTINGS)
        self._settings.update(current_settings or {})
        self._on_apply = on_apply
        self._on_open_multiview = on_open_multiview
        self._on_ok_close = on_ok_close
        self._on_cancel = on_cancel
        self._on_back_to_dashboard = on_back_to_dashboard

        self._active_tab = "General"
        self._nav_buttons: dict[str, ctk.CTkButton] = {}
        self._tab_frames: dict[str, ctk.CTkScrollableFrame] = {}

        self._init_variables()
        self._build_layout()
        self._select_tab("General")
        self._update_output_mode_state()

    def reload_settings(self, current_settings: dict[str, Any]) -> None:
        """Refresh form controls from latest persisted app_settings."""
        s = dict(DEFAULT_APP_SETTINGS)
        s.update(current_settings or {})
        self._settings = s
        self.watchdog_var.set(bool(s.get("watchdog_enabled", True)))
        self.restart_delay_var.set(str(s.get("restart_delay", 3.0)))
        self.confirm_stop_var.set(bool(s.get("confirm_before_stop", False)))
        self.confirm_exit_var.set(bool(s.get("confirm_on_exit", True)))
        self.launch_multiview_var.set(bool(s.get("launch_multiview_on_startup", False)))
        self.theme_var.set(str(s.get("theme_mode", "Dark")))
        self.accent_var.set(str(s.get("accent_color", "Blue")))
        self.card_state_var.set(str(s.get("default_card_state", "Expanded")))
        fps_label = f"{int(s.get('preview_fps', 15))} FPS"
        self.preview_fps_var.set(fps_label if fps_label in FPS_OPTIONS else "15 FPS")
        sr = int(s.get("audio_sample_rate", 44100))
        self.sample_rate_var.set("48 kHz" if sr == 48000 else "44.1 kHz")
        ab_raw = str(s.get("audio_bitrate", "128k")).replace("k", "").strip()
        ab_label = f"{ab_raw} kbps"
        self.audio_bitrate_var.set(
            ab_label if ab_label in AUDIO_BITRATE_OPTIONS else "128 kbps"
        )
        saved_dev = str(s.get("monitor_device", "Default System Output"))
        self.monitor_device_var.set(
            saved_dev if saved_dev in self._audio_devices else "Default System Output"
        )
        res_val = str(s.get("output_resolution", RESOLUTION_OPTIONS[2]))
        self.output_res_var.set(
            res_val if res_val in RESOLUTION_OPTIONS else RESOLUTION_OPTIONS[2]
        )
        self.preview_quality_var.set(_normalize_preview_quality(s.get("preview_quality")))
        hw_val = str(s.get("hardware_accel", "Auto"))
        self.hardware_accel_var.set(hw_val if hw_val in HARDWARE_ACCEL_OPTIONS else "Auto")
        mode_val = str(s.get("streaming_mode", STREAMING_MODE_COPY))
        self.streaming_mode_var.set(
            mode_val if mode_val in STREAMING_MODE_OPTIONS else STREAMING_MODE_COPY
        )
        self.video_bitrate_var.set(str(s.get("video_bitrate", "6000k")))
        enc_val = str(s.get("video_encoder", "libx264"))
        self.video_encoder_var.set(enc_val if enc_val in ENCODER_OPTIONS else "libx264")
        kf_val = f"{int(s.get('keyframe_interval', 2))}s"
        self.keyframe_var.set(kf_val if kf_val in KEYFRAME_OPTIONS else "2s")
        self._update_output_mode_state()
        if hasattr(self, "saved_feedback_label"):
            self.saved_feedback_label.configure(text="")

    def _init_variables(self) -> None:
        s = self._settings

        # Tab 1: General
        self.watchdog_var = ctk.BooleanVar(value=bool(s.get("watchdog_enabled", True)))
        self.restart_delay_var = ctk.StringVar(value=str(s.get("restart_delay", 3.0)))
        self.confirm_stop_var = ctk.BooleanVar(
            value=bool(s.get("confirm_before_stop", False))
        )
        self.confirm_exit_var = ctk.BooleanVar(
            value=bool(s.get("confirm_on_exit", True))
        )
        self.launch_multiview_var = ctk.BooleanVar(
            value=bool(s.get("launch_multiview_on_startup", False))
        )

        # Tab 2: Appearance
        self.theme_var = ctk.StringVar(value=str(s.get("theme_mode", "Dark")))
        self.accent_var = ctk.StringVar(value=str(s.get("accent_color", "Blue")))
        self.card_state_var = ctk.StringVar(
            value=str(s.get("default_card_state", "Expanded"))
        )
        fps_val = int(s.get("preview_fps", 15))
        fps_label = f"{fps_val} FPS"
        self.preview_fps_var = ctk.StringVar(
            value=fps_label if fps_label in FPS_OPTIONS else "15 FPS"
        )

        # Tab 3: Audio
        sr = int(s.get("audio_sample_rate", 44100))
        self.sample_rate_var = ctk.StringVar(
            value="48 kHz" if sr == 48000 else "44.1 kHz"
        )
        ab_raw = str(s.get("audio_bitrate", "128k")).replace("k", "").strip()
        ab_label = f"{ab_raw} kbps"
        self.audio_bitrate_var = ctk.StringVar(
            value=ab_label if ab_label in AUDIO_BITRATE_OPTIONS else "128 kbps"
        )
        self._audio_devices = list_audio_output_devices()
        saved_dev = str(s.get("monitor_device", "Default System Output"))
        if saved_dev not in self._audio_devices:
            saved_dev = "Default System Output"
        self.monitor_device_var = ctk.StringVar(value=saved_dev)

        # Tab 4: Video
        res_val = str(s.get("output_resolution", RESOLUTION_OPTIONS[2]))
        self.output_res_var = ctk.StringVar(
            value=res_val if res_val in RESOLUTION_OPTIONS else RESOLUTION_OPTIONS[2]
        )
        self.preview_quality_var = ctk.StringVar(
            value=_normalize_preview_quality(s.get("preview_quality"))
        )
        hw_val = str(s.get("hardware_accel", "Auto"))
        self.hardware_accel_var = ctk.StringVar(
            value=hw_val if hw_val in HARDWARE_ACCEL_OPTIONS else "Auto"
        )

        # Tab 5: Output
        mode_val = str(s.get("streaming_mode", STREAMING_MODE_COPY))
        self.streaming_mode_var = ctk.StringVar(
            value=mode_val if mode_val in STREAMING_MODE_OPTIONS else STREAMING_MODE_COPY
        )
        self.video_bitrate_var = ctk.StringVar(
            value=str(s.get("video_bitrate", "6000k"))
        )
        enc_val = str(s.get("video_encoder", "libx264"))
        self.video_encoder_var = ctk.StringVar(
            value=enc_val if enc_val in ENCODER_OPTIONS else "libx264"
        )
        kf_val = f"{int(s.get('keyframe_interval', 2))}s"
        self.keyframe_var = ctk.StringVar(
            value=kf_val if kf_val in KEYFRAME_OPTIONS else "2s"
        )

    def _build_layout(self) -> None:
        is_docked = self._on_back_to_dashboard is not None
        inner_surface = THEME_PANEL if is_docked else THEME_SURFACE
        outer_pad_x = 14 if is_docked else 12
        outer_pad_top = 14 if is_docked else 12
        accent = get_accent_colors(self._settings.get("accent_color", "Blue"))

        self.grid_rowconfigure(0, weight=1)
        self.grid_rowconfigure(1, weight=0)
        self.grid_columnconfigure(0, weight=0)
        self.grid_columnconfigure(1, weight=1)

        # Left Navigation Sidebar inside Settings
        self.sidebar = ctk.CTkFrame(
            self,
            width=186,
            fg_color=inner_surface,
            corner_radius=8 if is_docked else 10,
            border_width=1,
            border_color=THEME_BORDER,
        )
        self.sidebar.grid(
            row=0,
            column=0,
            padx=(outer_pad_x, 10),
            pady=(outer_pad_top, 8),
            sticky="ns",
        )
        self.sidebar.pack_propagate(False)

        ctk.CTkLabel(
            self.sidebar,
            text="SETTINGS",
            font=ctk.CTkFont(family="Segoe UI", size=13, weight="bold"),
            text_color=THEME_TEXT_MUTED,
        ).pack(anchor="w", padx=14, pady=(14, 10))

        for key, label in NAV_TABS:
            btn = ctk.CTkButton(
                self.sidebar,
                text=label,
                height=42,
                anchor="w",
                corner_radius=8,
                fg_color="transparent",
                hover_color=THEME_NAV_ACTIVE,
                text_color=THEME_TEXT_SECONDARY,
                font=ctk.CTkFont(family="Segoe UI", size=14, weight="bold"),
                command=lambda k=key: self._select_tab(k),
            )
            btn.pack(fill="x", padx=10, pady=3)
            self._nav_buttons[key] = btn

        # Right Content Container
        self.content_shell = ctk.CTkFrame(
            self,
            fg_color=inner_surface,
            corner_radius=8 if is_docked else 10,
            border_width=1,
            border_color=THEME_BORDER,
        )
        self.content_shell.grid(
            row=0,
            column=1,
            padx=(0, outer_pad_x),
            pady=(outer_pad_top, 8),
            sticky="nsew",
        )
        self.content_shell.grid_rowconfigure(1, weight=1)
        self.content_shell.grid_columnconfigure(0, weight=1)

        self.tab_header_label = ctk.CTkLabel(
            self.content_shell,
            text="General",
            font=ctk.CTkFont(family="Segoe UI", size=20, weight="bold"),
            text_color=THEME_TEXT_PRIMARY,
            anchor="w",
        )
        self.tab_header_label.grid(row=0, column=0, padx=18, pady=(14, 8), sticky="ew")

        self._build_general_tab()
        self._build_appearance_tab()
        self._build_audio_tab()
        self._build_video_tab()
        self._build_output_tab()

        # Bottom Action Bar
        footer = ctk.CTkFrame(self, fg_color="transparent")
        footer.grid(
            row=1,
            column=0,
            columnspan=2,
            padx=outer_pad_x,
            pady=(4, 14 if is_docked else 12),
            sticky="ew",
        )

        self.saved_feedback_label = ctk.CTkLabel(
            footer,
            text="",
            font=ctk.CTkFont(family="Segoe UI", size=13, weight="bold"),
            text_color="#10B981",
            anchor="w",
        )
        self.saved_feedback_label.pack(side="left", padx=(6, 0))

        if self._on_back_to_dashboard is not None:
            ctk.CTkButton(
                footer,
                text="Back to Dashboard",
                width=156,
                height=36,
                fg_color=THEME_BTN_NEUTRAL,
                hover_color=THEME_BTN_NEUTRAL_HOVER,
                border_width=1,
                border_color=THEME_BORDER_STRONG,
                text_color=THEME_TEXT_PRIMARY,
                font=ctk.CTkFont(family="Segoe UI", size=13, weight="bold"),
                command=self._on_back_to_dashboard,
            ).pack(side="right", padx=(8, 0))

            ctk.CTkButton(
                footer,
                text="Apply Settings",
                width=140,
                height=36,
                fg_color="#10B981",
                hover_color="#059669",
                text_color="#FFFFFF",
                font=ctk.CTkFont(family="Segoe UI", size=13, weight="bold"),
                command=self._handle_apply,
            ).pack(side="right", padx=(8, 0))

            self._primary_save_btn = ctk.CTkButton(
                footer,
                text="Save & Dashboard",
                width=156,
                height=36,
                fg_color=accent["primary"],
                hover_color=accent["primary_hover"],
                text_color="#FFFFFF",
                font=ctk.CTkFont(family="Segoe UI", size=13, weight="bold"),
                command=self._handle_save_and_back,
            )
            self._primary_save_btn.pack(side="right")
        else:
            ctk.CTkButton(
                footer,
                text="Apply",
                width=100,
                height=36,
                fg_color=THEME_BTN_NEUTRAL,
                hover_color=THEME_BTN_NEUTRAL_HOVER,
                border_width=1,
                border_color=THEME_BORDER_STRONG,
                text_color=THEME_TEXT_PRIMARY,
                font=ctk.CTkFont(family="Segoe UI", size=13, weight="bold"),
                command=self._handle_apply,
            ).pack(side="right", padx=(8, 0))

            ctk.CTkButton(
                footer,
                text="Cancel",
                width=100,
                height=36,
                fg_color=THEME_BTN_NEUTRAL,
                hover_color=THEME_BTN_NEUTRAL_HOVER,
                border_width=1,
                border_color=THEME_BORDER_STRONG,
                text_color=THEME_TEXT_PRIMARY,
                font=ctk.CTkFont(family="Segoe UI", size=13, weight="bold"),
                command=self._on_cancel if self._on_cancel is not None else lambda: None,
            ).pack(side="right", padx=(8, 0))

            self._primary_save_btn = ctk.CTkButton(
                footer,
                text="OK",
                width=100,
                height=36,
                fg_color=accent["primary"],
                hover_color=accent["primary_hover"],
                text_color="#FFFFFF",
                font=ctk.CTkFont(family="Segoe UI", size=13, weight="bold"),
                command=self._handle_ok,
            )
            self._primary_save_btn.pack(side="right")

    def _create_tab_panel(self, key: str) -> ctk.CTkScrollableFrame:
        panel = ctk.CTkScrollableFrame(
            self.content_shell,
            fg_color=THEME_PANEL,
            corner_radius=8,
            border_width=1,
            border_color=THEME_BORDER,
            scrollbar_button_color=THEME_SCROLL_BTN,
            scrollbar_button_hover_color=THEME_SCROLL_BTN_HOVER,
        )
        self._tab_frames[key] = panel
        return panel

    def _section_card(self, parent: Any, title: str) -> ctk.CTkFrame:
        card = ctk.CTkFrame(
            parent,
            fg_color=THEME_SURFACE,
            corner_radius=8,
            border_width=1,
            border_color=THEME_BORDER,
        )
        card.pack(fill="x", padx=10, pady=(8, 10))
        ctk.CTkLabel(
            card,
            text=title,
            font=ctk.CTkFont(family="Segoe UI", size=15, weight="bold"),
            text_color=("#0284C7", "#38BDF8"),
        ).pack(anchor="w", padx=16, pady=(12, 8))
        return card

    def _labeled_row(
        self,
        parent: Any,
        label: str,
        widget_factory: Callable[[Any], Any],
        bottom_pad: int = 8,
    ) -> Any:
        row = ctk.CTkFrame(parent, fg_color="transparent")
        row.pack(fill="x", padx=16, pady=(8, bottom_pad))
        row.grid_columnconfigure(0, weight=1)
        ctk.CTkLabel(
            row,
            text=label,
            font=ctk.CTkFont(family="Segoe UI", size=13, weight="bold"),
            text_color=THEME_TEXT_PRIMARY,
            anchor="w",
        ).grid(row=0, column=0, sticky="w", padx=(0, 14))
        widget = widget_factory(row)
        widget.grid(row=0, column=1, sticky="e")
        return widget

    def _build_general_tab(self) -> None:
        panel = self._create_tab_panel("General")

        sec1 = self._section_card(panel, "Stream Reliability & Confirmations")
        self._labeled_row(
            sec1,
            "Auto-Reconnect Watchdog",
            lambda p: PillToggleSwitch(
                p,
                text="",
                variable=self.watchdog_var,
                onvalue=True,
                offvalue=False,
                on_color="#2563EB",
                off_color="#EF4444",
            ),
        )
        self._labeled_row(
            sec1,
            "Reconnect Delay (seconds)",
            lambda p: ctk.CTkEntry(
                p,
                textvariable=self.restart_delay_var,
                width=104,
                height=34,
                border_width=1,
                font=ctk.CTkFont(family="Segoe UI", size=13, weight="normal"),
                fg_color=THEME_PANEL,
                border_color=THEME_BORDER,
                text_color=THEME_TEXT_PRIMARY,
            ),
        )
        ctk.CTkCheckBox(
            sec1,
            text="Confirm before stopping active streams",
            variable=self.confirm_stop_var,
            font=ctk.CTkFont(family="Segoe UI", size=13, weight="bold"),
            text_color=THEME_TEXT_PRIMARY,
        ).pack(anchor="w", padx=16, pady=(8, 6))

        ctk.CTkCheckBox(
            sec1,
            text="Confirm before closing app while streams are live",
            variable=self.confirm_exit_var,
            font=ctk.CTkFont(family="Segoe UI", size=13, weight="bold"),
            text_color=THEME_TEXT_PRIMARY,
        ).pack(anchor="w", padx=16, pady=(4, 14))

        sec2 = self._section_card(panel, "Multiview Monitor")
        ctk.CTkLabel(
            sec2,
            text="Monitor all streams simultaneously in a dedicated resizable / fullscreen broadcast grid\n"
            "with live looping feeds, tally borders (ON AIR / LIVE), VU bars, and uptime timers.",
            font=ctk.CTkFont(family="Segoe UI", size=13, weight="normal"),
            text_color=THEME_TEXT_MUTED,
            justify="left",
        ).pack(anchor="w", padx=16, pady=(0, 12))

        mv_btn = ctk.CTkButton(
            sec2,
            text="Open Multiview Window",
            height=38,
            fg_color="#EF4444",
            hover_color="#DC2626",
            text_color="#FFFFFF",
            font=ctk.CTkFont(family="Segoe UI", size=14, weight="bold"),
            command=self._handle_open_multiview,
        )
        mv_btn.pack(anchor="w", padx=16, pady=(0, 12))

        ctk.CTkCheckBox(
            sec2,
            text="Launch Multiview on Startup",
            variable=self.launch_multiview_var,
            font=ctk.CTkFont(family="Segoe UI", size=13, weight="bold"),
            text_color=THEME_TEXT_PRIMARY,
        ).pack(anchor="w", padx=16, pady=(0, 14))

    def _build_appearance_tab(self) -> None:
        panel = self._create_tab_panel("Appearance")
        sec = self._section_card(panel, "Interface Theme & Card Behavior")
        opt_font = ctk.CTkFont(family="Segoe UI", size=13, weight="normal")

        self._labeled_row(
            sec,
            "Theme Mode",
            lambda p: DisplayMappedOptionMenu(
                p,
                values=THEME_OPTIONS,
                variable=self.theme_var,
                width=190,
                height=34,
                font=opt_font,
                dropdown_font=opt_font,
                command=lambda _v: self._handle_apply(),
            ),
        )
        self._labeled_row(
            sec,
            "Accent Color",
            lambda p: DisplayMappedOptionMenu(
                p,
                values=ACCENT_OPTIONS,
                variable=self.accent_var,
                width=190,
                height=34,
                font=opt_font,
                dropdown_font=opt_font,
                command=lambda _v: self._handle_apply(),
            ),
        )
        self._labeled_row(
            sec,
            "Default Card State on Startup",
            lambda p: DisplayMappedOptionMenu(
                p, values=CARD_STATE_OPTIONS, variable=self.card_state_var, width=190, height=34, font=opt_font, dropdown_font=opt_font
            ),
        )
        self._labeled_row(
            sec,
            "Preview Frame Rate Limit",
            lambda p: DisplayMappedOptionMenu(
                p, values=FPS_OPTIONS, variable=self.preview_fps_var, width=190, height=34, font=opt_font, dropdown_font=opt_font
            ),
            bottom_pad=14,
        )

    def _build_audio_tab(self) -> None:
        panel = self._create_tab_panel("Audio")
        sec = self._section_card(panel, "Audio Encoding & Local Monitoring")
        opt_font = ctk.CTkFont(family="Segoe UI", size=13, weight="normal")

        self._labeled_row(
            sec,
            "Audio Sample Rate",
            lambda p: DisplayMappedOptionMenu(
                p,
                values=SAMPLE_RATE_OPTIONS,
                variable=self.sample_rate_var,
                width=230,
                height=34,
                font=opt_font,
                dropdown_font=opt_font,
            ),
        )
        self._labeled_row(
            sec,
            "Audio Bitrate",
            lambda p: DisplayMappedOptionMenu(
                p,
                values=AUDIO_BITRATE_OPTIONS,
                variable=self.audio_bitrate_var,
                width=230,
                height=34,
                font=opt_font,
                dropdown_font=opt_font,
            ),
        )
        self._labeled_row(
            sec,
            "Monitoring Output Device",
            lambda p: DisplayMappedOptionMenu(
                p,
                values=self._audio_devices,
                variable=self.monitor_device_var,
                width=230,
                height=34,
                font=opt_font,
                dropdown_font=opt_font,
            ),
            bottom_pad=14,
        )

    def _build_video_tab(self) -> None:
        panel = self._create_tab_panel("Video")
        sec = self._section_card(panel, "Resolution Scaling & Hardware Acceleration")
        opt_font = ctk.CTkFont(family="Segoe UI", size=13, weight="normal")

        self._labeled_row(
            sec,
            "Output / Canvas Resolution Scale",
            lambda p: DisplayMappedOptionMenu(
                p, values=RESOLUTION_OPTIONS, variable=self.output_res_var, width=240, height=34, font=opt_font, dropdown_font=opt_font
            ),
        )
        self._labeled_row(
            sec,
            "Preview Quality Scale",
            lambda p: DisplayMappedOptionMenu(
                p, values=PREVIEW_QUALITY_OPTIONS, variable=self.preview_quality_var, width=240, height=34, font=opt_font, dropdown_font=opt_font
            ),
        )
        self._labeled_row(
            sec,
            "Hardware Acceleration",
            lambda p: DisplayMappedOptionMenu(
                p, values=HARDWARE_ACCEL_OPTIONS, variable=self.hardware_accel_var, width=240, height=34, font=opt_font, dropdown_font=opt_font
            ),
            bottom_pad=14,
        )

    def _build_output_tab(self) -> None:
        panel = self._create_tab_panel("Output")
        sec = self._section_card(panel, "Streaming Engine Output Mode")
        opt_font = ctk.CTkFont(family="Segoe UI", size=13, weight="normal")

        ctk.CTkLabel(
            sec,
            text="Streaming Mode",
            font=ctk.CTkFont(family="Segoe UI", size=14, weight="bold"),
            text_color=THEME_TEXT_PRIMARY,
        ).pack(anchor="w", padx=16, pady=(6, 6))

        self.streaming_mode_menu = DisplayMappedOptionMenu(
            sec,
            values=STREAMING_MODE_OPTIONS,
            variable=self.streaming_mode_var,
            height=34,
            font=opt_font,
            dropdown_font=opt_font,
            command=lambda _v: self._update_output_mode_state(),
        )
        self.streaming_mode_menu.pack(fill="x", padx=16, pady=(0, 10))

        self.mode_hint_label = ctk.CTkLabel(
            sec,
            text="",
            font=ctk.CTkFont(family="Segoe UI", size=13, weight="normal"),
            text_color=THEME_TEXT_MUTED,
            justify="left",
        )
        self.mode_hint_label.pack(anchor="w", padx=16, pady=(0, 10))

        self.bitrate_combo = self._labeled_row(
            sec,
            "Default Video Bitrate (Min 2500k)",
            lambda p: DisplayMappedOptionMenu(
                p,
                values=VIDEO_BITRATE_PRESETS,
                variable=self.video_bitrate_var,
                width=190,
                height=34,
                font=opt_font,
                dropdown_font=opt_font,
            ),
        )
        self.encoder_menu = self._labeled_row(
            sec,
            "Video Encoder",
            lambda p: DisplayMappedOptionMenu(
                p,
                values=ENCODER_OPTIONS,
                variable=self.video_encoder_var,
                width=190,
                height=34,
                font=opt_font,
                dropdown_font=opt_font,
            ),
        )
        self.keyframe_menu = self._labeled_row(
            sec,
            "Keyframe Interval",
            lambda p: DisplayMappedOptionMenu(
                p,
                values=KEYFRAME_OPTIONS,
                variable=self.keyframe_var,
                width=190,
                height=34,
                font=opt_font,
                dropdown_font=opt_font,
            ),
            bottom_pad=14,
        )

    def _update_output_mode_state(self) -> None:
        is_reencode = self.streaming_mode_var.get() == STREAMING_MODE_REENCODE
        self.bitrate_combo.configure(state="normal")
        self.encoder_menu.configure(state="normal")
        self.keyframe_menu.configure(state="normal")

        if is_reencode:
            self.mode_hint_label.configure(
                text="Custom Re-Encode active: scales all streams to the resolution selected in Video tab "
                "(-vf scale=WxH) using the bitrate and encoder below."
            )
        else:
            self.mode_hint_label.configure(
                text="Direct Stream Copy active: uses zero-CPU '-c copy' for Original streams "
                "(settings below apply when per-stream scaling/FPS is enabled)."
            )

    def _select_tab(self, key: str) -> None:
        self._active_tab = key
        self.tab_header_label.configure(text=key)

        for tab_key, frame in self._tab_frames.items():
            if tab_key == key:
                frame.grid(row=1, column=0, padx=14, pady=(4, 14), sticky="nsew")
            else:
                frame.grid_forget()

        accent = get_accent_colors(self.accent_var.get())
        for tab_key, btn in self._nav_buttons.items():
            if tab_key == key:
                btn.configure(fg_color=THEME_NAV_ACTIVE, text_color=accent["text_accent"])
            else:
                btn.configure(fg_color="transparent", text_color=THEME_TEXT_SECONDARY)

    def _handle_open_multiview(self) -> None:
        if self._on_open_multiview is not None:
            self._on_open_multiview()

    def _collect_validated_settings(self) -> dict[str, Any] | None:
        """Validate inputs across all tabs and return normalized settings dict."""
        try:
            delay_val = float(self.restart_delay_var.get().strip())
            if delay_val < 1.0:
                raise ValueError
        except ValueError:
            messagebox.showwarning(
                "Invalid Reconnect Delay",
                "Watchdog Reconnect Delay must be a number >= 1.0 seconds.",
                parent=self.winfo_toplevel(),
            )
            self._select_tab("General")
            return None

        raw_bitrate = self.video_bitrate_var.get().strip().lower()
        match = re.match(r"^(\d+)k?$", raw_bitrate)
        if not match or int(match.group(1)) < 2500:
            messagebox.showwarning(
                "Invalid Video Bitrate",
                "Video Bitrate must be at least 2500k (e.g. 6000k).",
                parent=self.winfo_toplevel(),
            )
            self._select_tab("Output")
            return None
        normalized_bitrate = f"{int(match.group(1))}k"

        fps_int = int(self.preview_fps_var.get().split()[0])
        sample_rate_int = 48000 if self.sample_rate_var.get().startswith("48") else 44100
        audio_bitrate_str = f"{self.audio_bitrate_var.get().split()[0]}k"
        keyframe_int = int(self.keyframe_var.get().replace("s", "").strip())

        updated = dict(self._settings)
        updated.update(
            {
                "watchdog_enabled": bool(self.watchdog_var.get()),
                "restart_delay": delay_val,
                "confirm_before_stop": bool(self.confirm_stop_var.get()),
                "confirm_on_exit": bool(self.confirm_exit_var.get()),
                "launch_multiview_on_startup": bool(self.launch_multiview_var.get()),
                "theme_mode": self.theme_var.get(),
                "accent_color": self.accent_var.get(),
                "default_card_state": self.card_state_var.get(),
                "preview_fps": fps_int,
                "audio_sample_rate": sample_rate_int,
                "audio_bitrate": audio_bitrate_str,
                "monitor_device": self.monitor_device_var.get(),
                "output_resolution": self.output_res_var.get(),
                "preview_quality": self.preview_quality_var.get(),
                "hardware_accel": self.hardware_accel_var.get(),
                "streaming_mode": self.streaming_mode_var.get(),
                "video_bitrate": normalized_bitrate,
                "video_encoder": self.video_encoder_var.get(),
                "keyframe_interval": keyframe_int,
            }
        )
        return updated

    def apply_accent(self, accent_name: str) -> None:
        """Update active nav tab and primary CTA button accent colors dynamically."""
        accent = get_accent_colors(accent_name)
        if hasattr(self, "_primary_save_btn"):
            self._primary_save_btn.configure(
                fg_color=accent["primary"],
                hover_color=accent["primary_hover"],
            )
        self._select_tab(self._active_tab)

    def _handle_apply(self) -> bool:
        validated = self._collect_validated_settings()
        if validated is None:
            return False
        self._settings = validated
        self._on_apply(validated)
        self.apply_accent(str(validated.get("accent_color", "Blue")))
        if hasattr(self, "saved_feedback_label"):
            self.saved_feedback_label.configure(text="✓ Settings saved & applied")
        return True

    def _handle_save_and_back(self) -> None:
        if self._handle_apply() and self._on_back_to_dashboard is not None:
            self._on_back_to_dashboard()

    def _handle_ok(self) -> None:
        if self._handle_apply() and self._on_ok_close is not None:
            self._on_ok_close()


class SettingsDialog(ctk.CTkToplevel):
    """Floating modal wrapper for SettingsPanel (when opened as a popup dialog)."""

    def __init__(
        self,
        master: Any,
        current_settings: dict[str, Any],
        on_apply: Callable[[dict[str, Any]], None],
        on_open_multiview: Callable[[], None] | None = None,
    ) -> None:
        super().__init__(master)

        self.title("Settings — MultiStream Studio Pro")
        self.geometry("860x580")
        self.minsize(780, 520)
        self.configure(fg_color=THEME_BG)
        self.transient(master)
        self.grab_set()

        self.panel = SettingsPanel(
            self,
            current_settings=current_settings,
            on_apply=on_apply,
            on_open_multiview=on_open_multiview,
            on_ok_close=self.destroy,
            on_cancel=self.destroy,
        )
        self.panel.pack(fill="both", expand=True)
