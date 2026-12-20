from datetime import datetime
import json
import logging
import os
import subprocess
import sys
import time
import tkinter as tk
from tkinter import filedialog, messagebox
from typing import Any, Callable

# In PyInstaller --windowed builds, sys.stdout and sys.stderr are None, which
# causes libraries such as customtkinter to crash on sys.stderr.write().
if sys.stdout is None:
    sys.stdout = open(os.devnull, "w", encoding="utf-8")
if sys.stderr is None:
    sys.stderr = open(os.devnull, "w", encoding="utf-8")


import customtkinter as ctk
import psutil

from .dashboard_tools import DashboardToolbar, StreamListView
from .multiview_window import MultiviewPanel, MultiviewWindow
from .settings_dialog import STREAMING_MODE_COPY, SettingsDialog, SettingsPanel
from .stream_card import CollapsibleStreamCard, DEFAULT_RTMP_URL
from .stream_engine import STATUS_LIVE, STATUS_OFFLINE, StreamManager
from .utils import (
    DEFAULT_APP_SETTINGS,
    THEME_BG,
    THEME_DANGER_SOFT,
    THEME_DANGER_SOFT_HOVER,
    THEME_DANGER_TEXT,
    THEME_SUCCESS_SOFT,
    THEME_SUCCESS_SOFT_HOVER,
    THEME_SUCCESS_TEXT,
    THEME_BORDER,
    THEME_BORDER_STRONG,
    THEME_BTN_NEUTRAL,
    THEME_BTN_NEUTRAL_HOVER,
    THEME_NAV_ACTIVE,
    THEME_PANEL,
    THEME_SCROLL_BG,
    THEME_SCROLL_BTN,
    THEME_SCROLL_BTN_HOVER,
    THEME_SURFACE,
    THEME_TEXT_MUTED,
    THEME_TEXT_PRIMARY,
    THEME_TEXT_SECONDARY,
    apply_native_titlebar,
    create_logo_icon,
    create_sidebar_icon,
    create_speaker_icon,
    create_stop_icon,
    get_accent_colors,
    get_app_data_dir,
    get_ffmpeg_path,
    is_dark_appearance,
    load_app_settings,
    load_streams_config,
    save_app_settings,
    save_streams_config,
)
from .version import APP_VERSION_NUMBER
from .video_preview import (
    GAIN_MAX_DB,
    GAIN_MIN_DB,
    MIN_DB,
    VU_BOTTOM_PAD,
    VU_TOP_PAD,
    _OBSVerticalFader,
    _db_to_meter_norm,
    _format_db,
)

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)
logger = logging.getLogger(__name__)

APP_TITLE = "MultiStream Studio Pro"
APP_SUBTITLE = "Enterprise Multi-RTMP Broadcast Station"

APP_VERSION = f"v{APP_VERSION_NUMBER} Pro"
MIN_WIDTH = 1220
MIN_HEIGHT = 720
SYSTEM_MONITOR_INTERVAL_MS = 1000
STATUS_POLL_INTERVAL_MS = 500
AUDIO_MIXER_REFRESH_MS = 60


def format_upload_speed(bytes_per_sec: float) -> str:
    """Format network upload rate dynamically in Mbps or KB/s using ASCII."""
    bps = max(0.0, bytes_per_sec) * 8.0
    if bps >= 1_000_000.0:
        return f"UP: {bps / 1_000_000.0:.1f} Mbps"
    return f"UP: {max(0.0, bytes_per_sec) / 1024.0:.1f} KB/s"


class _DarkDropdownMenu(ctk.CTkToplevel):
    """Frameless Deep Obsidian dropdown menu popup matching the studio theme."""

    def __init__(
        self,
        master: Any,
        x: int,
        y: int,
        items: list[dict[str, Any]],
        min_width: int = 260,
        on_close: Callable[[], None] | None = None,
    ) -> None:
        super().__init__(master)
        self.overrideredirect(True)
        self.configure(fg_color=THEME_SURFACE)
        self.transient(master)
        try:
            self.attributes("-topmost", True)
        except Exception:
            pass

        self._closed = False
        self._on_close = on_close

        card = ctk.CTkFrame(
            self,
            fg_color=THEME_SURFACE,
            corner_radius=8,
            border_width=1,
            border_color=THEME_BORDER_STRONG,
        )
        card.pack(fill="both", expand=True)

        inner = ctk.CTkFrame(card, fg_color="transparent")
        inner.pack(fill="both", expand=True, padx=6, pady=6)

        item_font = ctk.CTkFont(family="Segoe UI", size=13, weight="bold")
        header_font = ctk.CTkFont(family="Segoe UI", size=12, weight="bold")
        btn_width = max(160, int(min_width) - 12)
        sep_color = "#334155" if is_dark_appearance() else "#CBD5E1"

        for entry in items:
            etype = entry.get("type", "item")
            if etype == "separator":
                tk.Frame(
                    inner, height=1, bg=sep_color, bd=0, highlightthickness=0
                ).pack(fill="x", padx=6, pady=4)
            elif etype == "header":
                ctk.CTkLabel(
                    inner,
                    text=str(entry.get("label", "")),
                    font=header_font,
                    text_color=THEME_TEXT_MUTED,
                    anchor="w",
                    padx=8,
                ).pack(fill="x", pady=(2, 3))
            elif etype == "check":
                var: tk.BooleanVar = entry["variable"]
                prefix = "✓ " if var.get() else "   "
                cmd = entry.get("command")

                def _on_check(v: tk.BooleanVar = var, c: Any = cmd) -> None:
                    v.set(not v.get())
                    self.close()
                    if c is not None:
                        c()

                ctk.CTkButton(
                    inner,
                    text=f"{prefix}{entry.get('label', '')}",
                    width=btn_width,
                    height=30,
                    corner_radius=5,
                    anchor="w",
                    fg_color="transparent",
                    hover_color=("#DBEAFE", "#2563EB"),
                    text_color=THEME_TEXT_PRIMARY,
                    font=item_font,
                    command=_on_check,
                ).pack(fill="x", pady=1)
            else:
                cmd = entry.get("command")
                disabled = bool(entry.get("disabled", False))

                def _on_click(c: Any = cmd) -> None:
                    self.close()
                    if c is not None:
                        c()

                ctk.CTkButton(
                    inner,
                    text=str(entry.get("label", "")),
                    width=btn_width,
                    height=30,
                    corner_radius=5,
                    anchor="w",
                    fg_color="transparent",
                    hover_color=THEME_SURFACE if disabled else ("#DBEAFE", "#2563EB"),
                    text_color=THEME_TEXT_MUTED if disabled else THEME_TEXT_PRIMARY,
                    font=item_font,
                    state="disabled" if disabled else "normal",
                    command=_on_click,
                ).pack(fill="x", pady=1)

        self.update_idletasks()
        screen_w = self.winfo_screenwidth()
        req_w = max(min_width, self.winfo_reqwidth())
        pos_x = max(0, min(x, screen_w - req_w - 8))
        self.geometry(f"+{pos_x}+{y}")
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
        if self._on_close is not None:
            try:
                self._on_close()
            except Exception:
                pass
        try:
            if self.winfo_exists():
                self.destroy()
        except Exception:
            pass


class MultiStreamApp(ctk.CTk):
    """Main desktop window for MultiStream Studio Pro."""

    def __init__(self) -> None:
        self.app_settings: dict[str, Any] = load_app_settings()
        ctk.set_appearance_mode(
            str(self.app_settings.get("theme_mode", "Dark")).lower()
        )
        ctk.set_default_color_theme(
            str(self.app_settings.get("accent_color", "Blue")).lower()
        )

        super().__init__()

        # Auto-adjust CustomTkinter DPI/widget scaling and open centered at ~85% screen size
        screen_w = self.winfo_screenwidth()
        screen_h = self.winfo_screenheight()
        if screen_w >= 3200 or screen_h >= 2000:
            scale = 1.15
        elif screen_w >= 2400 or screen_h >= 1400:
            scale = 1.08
        elif screen_w < 1400 or screen_h < 800:
            scale = 0.92
        else:
            scale = 1.0
        ctk.set_widget_scaling(scale)
        ctk.set_window_scaling(scale)

        target_w = max(MIN_WIDTH, int((screen_w * 0.88) / scale))
        target_h = max(MIN_HEIGHT, int((screen_h * 0.85) / scale))
        pos_x = max(0, (screen_w - int(target_w * scale)) // 2)
        pos_y = max(0, (screen_h - int(target_h * scale)) // 2)

        self.title(APP_TITLE)
        try:
            from .utils import get_resource_path

            icon_path = get_resource_path("assets/app.ico")
            if not os.path.isfile(icon_path):
                icon_path = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "assets", "app.ico")
            if os.path.isfile(icon_path):
                self.iconbitmap(icon_path)
        except Exception:
            pass
        self.geometry(f"{target_w}x{target_h}+{pos_x}+{pos_y}")
        self.minsize(MIN_WIDTH, MIN_HEIGHT)
        self.configure(fg_color=THEME_BG)

        self._is_closing: bool = False
        self._loading_initial: bool = True
        self._monitor_after_id: str | None = None
        self._status_after_id: str | None = None
        self._mixer_after_id: str | None = None
        self._active_nav: str = "dashboard"
        self._current_grid_cols: int = 2
        self._relayout_after_id: str | None = None
        self._sidebar_items: dict[str, tuple[ctk.CTkFrame, ctk.CTkButton]] = {}
        self._mixer_strips: list[dict[str, Any]] = []
        self._active_popup: _DarkDropdownMenu | None = None
        self._active_popup_key: str | None = None
        self._menu_buttons: dict[str, ctk.CTkButton] = {}

        self.cards: list[CollapsibleStreamCard] = []
        self.multiview_window: MultiviewWindow | None = None
        self.stream_manager = StreamManager(global_settings=self.app_settings)

        self.show_stats_var = tk.BooleanVar(
            value=bool(self.app_settings.get("show_stats_bar", True))
        )
        self.show_previews_var = tk.BooleanVar(
            value=bool(self.app_settings.get("show_video_previews", True))
        )

        # Prime psutil CPU and network baselines so the first update reports accurately.
        psutil.cpu_percent(interval=None)
        net_io = psutil.net_io_counters()
        self._prev_bytes_sent: int = net_io.bytes_sent if net_io is not None else 0
        self._prev_net_time: float = time.monotonic()

        self.grid_rowconfigure(0, weight=0)
        self.grid_rowconfigure(1, weight=0)
        self.grid_rowconfigure(2, weight=1)
        self.grid_rowconfigure(3, weight=0)
        self.grid_columnconfigure(0, weight=1)

        self._build_menu_bar()
        self._build_top_bar()
        self._build_workspace()
        self._build_footer_bar()
        self.bind("<Button-1>", lambda _e: self._close_active_popup(), add="+")
        self.bind("<Configure>", lambda _e: self._close_active_popup(), add="+")
        self._load_initial_streams()
        self._apply_global_settings(self.app_settings, save=False)
        self._apply_view_preferences()
        self._set_active_nav("dashboard")
        self._show_dashboard_mode()
        self._refresh_ffmpeg_status_pill()
        self._update_footer_status()

        self.protocol("WM_DELETE_WINDOW", self.on_close)
        self.after(30, lambda: apply_native_titlebar(self))

        self._loading_initial = False
        self._update_system_monitor()
        self._poll_stream_statuses()

        if self.app_settings.get("launch_multiview_on_startup", False):
            self.after(200, lambda: self._switch_main_view("multiview"))

    def _build_top_bar(self) -> None:
        """Build the broadcast master control header with brand, actions, and telemetry."""
        self.top_bar = ctk.CTkFrame(
            self,
            fg_color=THEME_SURFACE,
            corner_radius=14,
            border_width=1,
            border_color=THEME_BORDER,
            height=64,
        )
        self.top_bar.grid(row=1, column=0, padx=12, pady=(8, 8), sticky="ew")
        self.top_bar.grid_columnconfigure(1, weight=1)

        # Left: App Glow Node Logo & Title
        brand_frame = ctk.CTkFrame(self.top_bar, fg_color="transparent")
        brand_frame.grid(row=0, column=0, padx=(14, 12), pady=10, sticky="w")

        self._logo_icon = create_logo_icon(size=(34, 34))
        logo_badge = ctk.CTkLabel(
            brand_frame,
            text="",
            image=self._logo_icon,
            width=36,
            height=36,
        )
        logo_badge.pack(side="left", padx=(0, 10))

        title_stack = ctk.CTkFrame(brand_frame, fg_color="transparent")
        title_stack.pack(side="left")

        app_title_label = ctk.CTkLabel(
            title_stack,
            text=APP_TITLE,
            font=ctk.CTkFont(family="Segoe UI", size=20, weight="bold"),
            text_color=THEME_TEXT_PRIMARY,
            anchor="w",
        )
        app_title_label.pack(anchor="w")

        subtitle_label = ctk.CTkLabel(
            title_stack,
            text=APP_SUBTITLE,
            font=ctk.CTkFont(family="Segoe UI", size=13, weight="normal"),
            text_color=THEME_TEXT_MUTED,
            anchor="w",
        )
        subtitle_label.pack(anchor="w")

        # Center: Master Controls (+ Add Stream | ▶ Start All | ■ Stop All | Streams: X | Live: Y)
        controls_frame = ctk.CTkFrame(self.top_bar, fg_color="transparent")
        controls_frame.grid(row=0, column=1, padx=8, pady=10)

        accent = get_accent_colors(self.app_settings.get("accent_color", "Blue"))
        self.add_stream_btn = ctk.CTkButton(
            controls_frame,
            text="+ Add Stream",
            width=132,
            height=38,
            corner_radius=8,
            fg_color=accent["primary"],
            hover_color=accent["primary_hover"],
            text_color="#FFFFFF",
            font=ctk.CTkFont(family="Segoe UI", size=14, weight="bold"),
            command=self.add_new_stream,
        )
        self.add_stream_btn.pack(side="left", padx=(0, 6))

        self.start_all_btn = ctk.CTkButton(
            controls_frame,
            text="▶  Start All",
            width=116,
            height=38,
            corner_radius=8,
            fg_color=THEME_SUCCESS_SOFT,
            hover_color=THEME_SUCCESS_SOFT_HOVER,
            text_color=THEME_SUCCESS_TEXT,
            font=ctk.CTkFont(family="Segoe UI", size=14, weight="bold"),
            command=self.start_all_streams,
        )
        self.start_all_btn.pack(side="left", padx=(0, 6))

        self._stop_all_icon = create_stop_icon(
            size=(11, 11), color="#F87171", light_color="#DC2626"
        )
        self.stop_all_btn = ctk.CTkButton(
            controls_frame,
            text="Stop All",
            image=self._stop_all_icon,
            compound="left",
            width=110,
            height=38,
            corner_radius=8,
            fg_color=THEME_DANGER_SOFT,
            hover_color=THEME_DANGER_SOFT_HOVER,
            text_color=THEME_DANGER_TEXT,
            font=ctk.CTkFont(family="Segoe UI", size=14, weight="bold"),
            command=self.stop_all_streams,
        )
        self.stop_all_btn.pack(side="left", padx=(0, 8))

        self.stream_count_btn = ctk.CTkButton(
            controls_frame,
            text="Streams: 0 | Live: 0",
            width=174,
            height=38,
            corner_radius=8,
            fg_color=THEME_BTN_NEUTRAL,
            hover_color=THEME_BTN_NEUTRAL_HOVER,
            border_width=0,
            text_color=THEME_TEXT_SECONDARY,
            font=ctk.CTkFont(family="Segoe UI", size=14, weight="bold"),
            command=self._open_streams_quick_menu,
        )
        self.stream_count_btn.pack(side="left")

        # Right: Fixed-Height (38px) & Fixed-Width Single-Line Telemetry Pill
        self.monitor_frame = ctk.CTkFrame(
            self.top_bar,
            width=554,
            height=38,
            fg_color=THEME_PANEL,
            corner_radius=10,
            border_width=1,
            border_color=THEME_BORDER,
        )
        self.monitor_frame.grid(row=0, column=2, padx=(8, 12), pady=10, sticky="e")
        self.monitor_frame.grid_propagate(False)
        self.monitor_frame.grid_rowconfigure(0, weight=1)

        stat_font = ctk.CTkFont(family="Segoe UI", size=13, weight="bold")
        sep_font = ctk.CTkFont(family="Segoe UI", size=14, weight="normal")

        self.cpu_stat_label = ctk.CTkLabel(
            self.monitor_frame,
            text="CPU: 0%",
            width=76,
            font=stat_font,
            text_color=THEME_TEXT_SECONDARY,
            anchor="center",
        )
        self.cpu_stat_label.grid(row=0, column=0, padx=(6, 0), pady=4)

        ctk.CTkLabel(
            self.monitor_frame, text="|", width=6, font=sep_font, text_color=THEME_BORDER
        ).grid(row=0, column=1, pady=4)

        self.ram_stat_label = ctk.CTkLabel(
            self.monitor_frame,
            text="RAM: 0%",
            width=82,
            font=stat_font,
            text_color=THEME_TEXT_SECONDARY,
            anchor="center",
        )
        self.ram_stat_label.grid(row=0, column=2, pady=4)

        ctk.CTkLabel(
            self.monitor_frame, text="|", width=6, font=sep_font, text_color=THEME_BORDER
        ).grid(row=0, column=3, pady=4)

        self.up_stat_label = ctk.CTkLabel(
            self.monitor_frame,
            text="UP: 0.0 KB/s",
            width=118,
            font=stat_font,
            text_color=("#047857", "#34D399"),
            anchor="center",
        )
        self.up_stat_label.grid(row=0, column=4, pady=4)

        ctk.CTkLabel(
            self.monitor_frame, text="|", width=6, font=sep_font, text_color=THEME_BORDER
        ).grid(row=0, column=5, pady=4)

        self.clock_stat_label = ctk.CTkLabel(
            self.monitor_frame,
            text="--",
            width=240,
            font=stat_font,
            text_color=THEME_TEXT_PRIMARY,
            anchor="center",
        )
        self.clock_stat_label.grid(row=0, column=6, padx=(0, 6), pady=4)

    def _close_active_popup(self) -> None:
        popup = self._active_popup
        self._active_popup = None
        prev_key = self._active_popup_key
        self._active_popup_key = None
        if prev_key and prev_key in self._menu_buttons:
            try:
                self._menu_buttons[prev_key].configure(
                    fg_color="transparent", text_color=THEME_TEXT_SECONDARY
                )
            except tk.TclError:
                pass
        if popup is not None:
            popup.close()

    def _toggle_top_menu(self, key: str) -> None:
        was_same = self._active_popup_key == key and self._active_popup is not None
        self._close_active_popup()
        if was_same:
            return

        btn = self._menu_buttons.get(key)
        if btn is None:
            return
        btn.configure(fg_color=THEME_NAV_ACTIVE, text_color=THEME_TEXT_PRIMARY)

        if key == "file":
            items = [
                {"type": "item", "label": "New Profile", "command": self.reset_profile},
                {"type": "separator"},
                {"type": "item", "label": "Export Config", "command": self.export_config},
                {"type": "item", "label": "Import Config", "command": self.import_config},
                {"type": "item", "label": "Config Folder", "command": self.open_config_folder},
                {"type": "separator"},
                {"type": "item", "label": "Settings", "command": lambda: self._switch_main_view("settings")},
                {"type": "separator"},
                {"type": "item", "label": "Exit", "command": self.on_close},
            ]
        elif key == "edit":
            items = [
                {"type": "item", "label": "Start All", "command": self.start_all_streams},
                {"type": "item", "label": "Stop All", "command": self.stop_all_streams},
                {"type": "separator"},
                {"type": "item", "label": "Enable Previews", "command": lambda: self.set_all_previews_enabled(True)},
                {"type": "item", "label": "Disable Previews", "command": lambda: self.set_all_previews_enabled(False)},
                {"type": "separator"},
                {"type": "item", "label": "Mute Monitors", "command": self.mute_all_audio_monitors},
            ]
        elif key == "view":
            items = [
                {"type": "item", "label": "Dashboard", "command": lambda: self._switch_main_view("dashboard")},
                {"type": "item", "label": "Multiview Grid", "command": lambda: self._switch_main_view("multiview")},
                {"type": "item", "label": "Popout Multiview", "command": self.open_multiview_window},
                {"type": "item", "label": "Audio Mixer", "command": lambda: self._switch_main_view("audio_mixer")},
                {"type": "separator"},
                {"type": "check", "label": "System Stats", "variable": self.show_stats_var, "command": self.toggle_stats_bar},
                {"type": "check", "label": "Video Previews", "variable": self.show_previews_var, "command": self.toggle_video_previews},
                {"type": "separator"},
                {"type": "item", "label": "Collapse All", "command": lambda: self.set_all_cards_expanded(False)},
                {"type": "item", "label": "Expand All", "command": lambda: self.set_all_cards_expanded(True)},
            ]
        elif key == "tools":
            items = [
                {"type": "item", "label": "RTMP Profiles", "command": lambda: self._switch_main_view("profiles")},
                {"type": "item", "label": "Mute Monitors", "command": self.mute_all_audio_monitors},
                {"type": "item", "label": "Check FFmpeg", "command": self.check_ffmpeg_status_popup},
                {"type": "separator"},
                {"type": "item", "label": "Settings", "command": lambda: self._switch_main_view("settings")},
            ]
        else:
            items = [
                {"type": "item", "label": "User Guide", "command": self.show_quick_guide},
                {"type": "item", "label": "Check Updates", "command": self.check_for_updates},
                {"type": "separator"},
                {"type": "item", "label": "About", "command": self.show_about_dialog},
            ]

        self._active_popup_key = key
        x = btn.winfo_rootx()
        y = btn.winfo_rooty() + btn.winfo_height() + 2
        self._active_popup = _DarkDropdownMenu(
            self,
            x=x,
            y=y,
            items=items,
            min_width=190,
            on_close=lambda k=key: self._on_popup_closed(k),
        )

    def _on_popup_closed(self, key: str) -> None:
        if self._active_popup_key == key:
            self._active_popup = None
            self._active_popup_key = None
            btn = self._menu_buttons.get(key)
            if btn is not None and btn.winfo_exists():
                btn.configure(fg_color="transparent", text_color=THEME_TEXT_SECONDARY)

    def _build_menu_bar(self) -> None:
        """Build a theme-aware top Menu Bar styled to match the studio UI."""
        self.custom_menubar = ctk.CTkFrame(
            self,
            fg_color=THEME_PANEL,
            corner_radius=0,
            border_width=0,
            height=38,
        )
        self.custom_menubar.grid(row=0, column=0, padx=0, pady=0, sticky="ew")
        self.custom_menubar.grid_propagate(False)

        bar_inner = ctk.CTkFrame(self.custom_menubar, fg_color="transparent")
        bar_inner.pack(side="left", fill="y", padx=8, pady=3)

        ctk.CTkFrame(
            self.custom_menubar, height=1, fg_color=THEME_BORDER, corner_radius=0
        ).pack(side="bottom", fill="x")

        menu_font = ctk.CTkFont(family="Segoe UI", size=13, weight="normal")
        for key, label in (
            ("file", "File"),
            ("edit", "Edit"),
            ("view", "View"),
            ("tools", "Tools"),
            ("help", "Help"),
        ):
            btn = ctk.CTkButton(
                bar_inner,
                text=label,
                width=max(40, len(label) * 8 + 14),
                height=30,
                corner_radius=5,
                fg_color="transparent",
                hover_color=THEME_NAV_ACTIVE,
                text_color=THEME_TEXT_SECONDARY,
                font=menu_font,
                command=lambda k=key: self._toggle_top_menu(k),
            )
            btn.pack(side="left", padx=(0, 1))
            self._menu_buttons[key] = btn

    def _build_workspace(self) -> None:
        """Build 196px left navigation sidebar and right responsive content area."""
        self.workspace_frame = ctk.CTkFrame(self, fg_color="transparent")
        self.workspace_frame.grid(row=2, column=0, padx=12, pady=(0, 8), sticky="nsew")
        self.workspace_frame.grid_rowconfigure(0, weight=1)
        self.workspace_frame.grid_columnconfigure(0, weight=0)
        self.workspace_frame.grid_columnconfigure(1, weight=1)

        # Left Navigation Sidebar (196px fixed width)
        self.sidebar = ctk.CTkFrame(
            self.workspace_frame,
            width=196,
            fg_color=THEME_SURFACE,
            corner_radius=12,
            border_width=1,
            border_color=THEME_BORDER,
        )
        self.sidebar.grid(row=0, column=0, padx=(0, 10), pady=0, sticky="ns")
        self.sidebar.pack_propagate(False)

        nav_top = ctk.CTkFrame(self.sidebar, fg_color="transparent")
        nav_top.pack(fill="x", padx=8, pady=(12, 8))

        nav_defs = [
            ("dashboard", "Dashboard", "dashboard", lambda: self._switch_main_view("dashboard")),
            ("multiview", "Multiview Grid", "multiview", lambda: self._switch_main_view("multiview")),
            ("audio_mixer", "Audio Mixer", "audio", lambda: self._switch_main_view("audio_mixer")),
            ("profiles", "RTMP Profiles", "profiles", lambda: self._switch_main_view("profiles")),
            ("settings", "Settings", "settings", lambda: self._switch_main_view("settings")),
        ]
        self._nav_icons_active: dict[str, Any] = {}
        self._nav_icons_idle: dict[str, Any] = {}

        for key, label, icon_kind, cmd in nav_defs:
            self._nav_icons_active[key] = create_sidebar_icon(
                icon_kind, size=(18, 18), color="#60A5FA", light_color="#2563EB"
            )
            self._nav_icons_idle[key] = create_sidebar_icon(
                icon_kind, size=(18, 18), color="#8B93A4", light_color="#6B7280"
            )
            row_frame = ctk.CTkFrame(
                nav_top, fg_color="transparent", corner_radius=8, height=44
            )
            row_frame.pack(fill="x", pady=3)
            row_frame.pack_propagate(False)

            accent_bar = ctk.CTkFrame(
                row_frame,
                width=4,
                height=28,
                corner_radius=2,
                fg_color="transparent",
            )
            accent_bar.pack(side="left", padx=(2, 4), pady=8)

            btn = ctk.CTkButton(
                row_frame,
                text=label,
                image=self._nav_icons_idle[key],
                compound="left",
                anchor="w",
                height=40,
                corner_radius=8,
                fg_color="transparent",
                hover_color=THEME_NAV_ACTIVE,
                text_color=THEME_TEXT_MUTED,
                font=ctk.CTkFont(family="Segoe UI", size=14, weight="normal"),
                command=cmd,
            )
            btn.pack(side="left", fill="both", expand=True, padx=(0, 4))
            self._sidebar_items[key] = (accent_bar, btn)

        # Bottom Exit Button (pinned at bottom of left sidebar)
        self.sidebar_exit_btn = ctk.CTkButton(
            self.sidebar,
            text="Exit",
            height=38,
            corner_radius=8,
            fg_color="transparent",
            hover_color=THEME_DANGER_SOFT,
            border_width=1,
            border_color=THEME_BORDER,
            text_color=THEME_DANGER_TEXT,
            font=ctk.CTkFont(family="Segoe UI", size=14, weight="bold"),
            command=self.on_close,
        )
        self.sidebar_exit_btn.pack(side="bottom", fill="x", padx=12, pady=(0, 12))

        # Reset the whole app (streams + settings) back to a fresh install.
        self.sidebar_reset_btn = ctk.CTkButton(
            self.sidebar,
            text="↺  Reset App",
            height=38,
            corner_radius=8,
            fg_color="transparent",
            hover_color=THEME_BTN_NEUTRAL_HOVER,
            border_width=1,
            border_color=THEME_BORDER,
            text_color=THEME_TEXT_SECONDARY,
            font=ctk.CTkFont(family="Segoe UI", size=14, weight="bold"),
            command=self.reset_entire_app,
        )
        self.sidebar_reset_btn.pack(side="bottom", fill="x", padx=12, pady=(0, 8))

        # Bottom Status Pill: ● FFmpeg: READY (CTkButton avoids inner-label corner border clipping)
        self.ffmpeg_pill = ctk.CTkButton(
            self.sidebar,
            text="● FFmpeg: READY",
            height=38,
            corner_radius=8,
            fg_color=THEME_SUCCESS_SOFT,
            hover_color=THEME_SUCCESS_SOFT_HOVER,
            border_width=1,
            border_color=THEME_SUCCESS_SOFT,
            text_color=THEME_SUCCESS_TEXT,
            font=ctk.CTkFont(family="Segoe UI", size=13, weight="bold"),
            command=self.check_ffmpeg_status_popup,
        )
        self.ffmpeg_pill.pack(side="bottom", fill="x", padx=12, pady=(8, 8))

        # Main Content Host (Right Column)
        self.content_host = ctk.CTkFrame(self.workspace_frame, fg_color="transparent")
        self.content_host.grid(row=0, column=1, padx=0, pady=0, sticky="nsew")
        self.content_host.grid_rowconfigure(0, weight=1)
        self.content_host.grid_columnconfigure(0, weight=1)

        # Dashboard = toolbar (Grid/List + bulk actions) above either the card grid or the list.
        self.dashboard_view = ctk.CTkFrame(self.content_host, fg_color="transparent", corner_radius=0)
        self.dashboard_view.grid_columnconfigure(0, weight=1)
        self.dashboard_view.grid_rowconfigure(1, weight=1)
        self.dashboard_view.grid(row=0, column=0, sticky="nsew")
        self._dashboard_mode = (
            "List" if self.app_settings.get("dashboard_view_mode") == "List" else "Grid"
        )
        self.dashboard_toolbar = DashboardToolbar(
            self.dashboard_view,
            view_mode=self._dashboard_mode,
            on_view_change=self._set_dashboard_mode,
            on_select_all=self._select_all_cards,
            on_bulk_start=self._bulk_start_selected,
            on_bulk_stop=self._bulk_stop_selected,
            on_bulk_delete=self._bulk_delete_selected,
            on_clear_selection=lambda: self._select_all_cards(False),
        )
        self.dashboard_toolbar.grid(row=0, column=0, sticky="ew", padx=8, pady=(0, 6))
        self.stream_list_view = StreamListView(
            self.dashboard_view,
            on_start=self._on_start_card,
            on_stop=self._on_stop_card,
            on_open=self._open_card_from_list,
            on_selection_changed=self._on_selection_changed,
        )
        self.stream_list_view.grid(row=1, column=0, sticky="nsew")

        # Dashboard Scrollable 2-Column Grid (bind Configure on content_host so CTkScrollableFrame's scrollregion handler stays intact)
        self.stream_scroll_frame = ctk.CTkScrollableFrame(
            self.dashboard_view,
            fg_color=THEME_BG,
            corner_radius=12,
            border_width=0,
            border_color=THEME_BORDER,
            scrollbar_fg_color=THEME_SCROLL_BG,
            scrollbar_button_color=THEME_SCROLL_BTN,
            scrollbar_button_hover_color=THEME_SCROLL_BTN_HOVER,
        )
        self.stream_scroll_frame.grid(row=1, column=0, sticky="nsew")
        self.dashboard_view.bind("<Configure>", self._schedule_toolbar_align, add="+")
        self.stream_scroll_frame._parent_canvas.bind("<Configure>", self._schedule_toolbar_align, add="+")
        self.stream_list_view._parent_canvas.bind("<Configure>", self._schedule_toolbar_align, add="+")
        self.content_host.bind("<Configure>", self._on_dashboard_configure, add="+")

        # Docked Multiview View (right-side content panel with Dock Out button)
        self.multiview_dock_container = ctk.CTkFrame(
            self.content_host,
            fg_color="#07080B",
            corner_radius=12,
            border_width=0,
        )
        self.docked_multiview = MultiviewPanel(
            self.multiview_dock_container,
            cards=self.cards,
            app_settings=self.app_settings,
            on_dock_out=self.dock_out_multiview,
            status_provider=self.stream_manager.get_stream_status,
        )
        self.docked_multiview.pause_loop()
        self.docked_multiview.pack(fill="both", expand=True, padx=6, pady=6)

        self.multiview_popped_notice = ctk.CTkFrame(
            self.multiview_dock_container,
            fg_color=THEME_SURFACE,
            corner_radius=8,
        )
        ctk.CTkLabel(
            self.multiview_popped_notice,
            text="Multiview Monitor is currently popped out in a separate window.",
            font=ctk.CTkFont(family="Segoe UI", size=16, weight="bold"),
            text_color=THEME_TEXT_PRIMARY,
        ).pack(pady=(90, 14))
        pop_btns = ctk.CTkFrame(self.multiview_popped_notice, fg_color="transparent")
        pop_btns.pack()
        ctk.CTkButton(
            pop_btns,
            text="↙ Dock Back In",
            width=150,
            height=38,
            fg_color="#2563EB",
            hover_color="#1D4ED8",
            text_color="#FFFFFF",
            font=ctk.CTkFont(family="Segoe UI", size=14, weight="bold"),
            command=self.dock_in_multiview,
        ).pack(side="left", padx=6)
        ctk.CTkButton(
            pop_btns,
            text="Focus Floating Window",
            width=180,
            height=38,
            fg_color=THEME_BTN_NEUTRAL,
            hover_color=THEME_BTN_NEUTRAL_HOVER,
            border_width=1,
            border_color=THEME_BORDER_STRONG,
            text_color=THEME_TEXT_PRIMARY,
            font=ctk.CTkFont(family="Segoe UI", size=14, weight="bold"),
            command=self.open_multiview_window,
        ).pack(side="left", padx=6)

        # Audio Mixer Console View (toggled via left sidebar 'Audio Mixer')
        self.audio_mixer_view = ctk.CTkFrame(
            self.content_host,
            fg_color=THEME_SURFACE,
            corner_radius=12,
            border_width=1,
            border_color=THEME_BORDER,
        )
        self._build_audio_mixer_view()

        # Docked RTMP Profiles Manager View (toggled via left sidebar 'RTMP Profiles')
        self.profiles_view = ctk.CTkFrame(
            self.content_host,
            fg_color=THEME_SURFACE,
            corner_radius=12,
            border_width=1,
            border_color=THEME_BORDER,
        )
        self._build_profiles_view()

        # Docked 5-Tab Settings Panel (toggled via left sidebar 'Settings' or gear icon)
        self.settings_view = SettingsPanel(
            self.content_host,
            current_settings=self.app_settings,
            on_apply=lambda updated: self._apply_global_settings(updated, save=True),
            on_open_multiview=lambda: self._switch_main_view("multiview"),
            on_back_to_dashboard=lambda: self._switch_main_view("dashboard"),
        )

    def _build_footer_bar(self) -> None:
        """Build the full-width bottom status footer bar."""
        self.footer_bar = ctk.CTkFrame(
            self,
            fg_color=THEME_PANEL,
            corner_radius=0,
            border_width=0,
            height=34,
        )
        self.footer_bar.grid(row=3, column=0, padx=0, pady=0, sticky="ew")
        self.footer_bar.grid_propagate(False)
        self.footer_bar.grid_columnconfigure(0, weight=1)
        self.footer_bar.grid_rowconfigure(1, weight=1)

        ctk.CTkFrame(
            self.footer_bar, height=1, fg_color=THEME_BORDER, corner_radius=0
        ).grid(row=0, column=0, columnspan=2, sticky="ew")

        self.footer_left_label = ctk.CTkLabel(
            self.footer_bar,
            text="Connected: 0/2 Streams  |  Network: Optimal  |  Encoding: Auto/NVENC",
            text_color=THEME_TEXT_MUTED,
            font=ctk.CTkFont(family="Segoe UI", size=12, weight="normal"),
            anchor="w",
        )
        self.footer_left_label.grid(row=1, column=0, padx=14, sticky="w")

        self.footer_right_label = ctk.CTkLabel(
            self.footer_bar,
            text=f"{APP_VERSION}  |  Resolution: Responsive",
            text_color=THEME_TEXT_MUTED,
            font=ctk.CTkFont(family="Segoe UI", size=12, weight="normal"),
            anchor="e",
        )
        self.footer_right_label.grid(row=1, column=1, padx=14, sticky="e")

    def _set_active_nav(self, active_key: str) -> None:
        self._active_nav = active_key
        accent = get_accent_colors(self.app_settings.get("accent_color", "Blue"))
        for key, (accent_bar, btn) in self._sidebar_items.items():
            if key == active_key:
                accent_bar.configure(fg_color=accent["indicator"])
                btn.configure(
                    fg_color=THEME_NAV_ACTIVE,
                    text_color=THEME_TEXT_PRIMARY,
                    image=self._nav_icons_active[key],
                )
            else:
                accent_bar.configure(fg_color="transparent")
                btn.configure(
                    fg_color="transparent",
                    text_color=THEME_TEXT_MUTED,
                    image=self._nav_icons_idle[key],
                )

    def _refresh_ffmpeg_status_pill(self) -> None:
        try:
            get_ffmpeg_path()
            self.ffmpeg_pill.configure(
                text="● FFmpeg: READY",
                fg_color=THEME_SUCCESS_SOFT,
                hover_color=THEME_SUCCESS_SOFT_HOVER,
                border_color=THEME_SUCCESS_SOFT,
                text_color=THEME_SUCCESS_TEXT,
            )
        except FileNotFoundError:
            self.ffmpeg_pill.configure(
                text="● FFmpeg: MISSING",
                fg_color=("#FEE2E2", "#231216"),
                hover_color=("#FECACA", "#3B1820"),
                border_color=("#EF4444", "#5B1F26"),
                text_color=("#DC2626", "#EF4444"),
            )

    def _build_audio_mixer_view(self) -> None:
        """Build master Audio Mixer console view synced with each stream's MiniVideoPlayer."""
        self.audio_mixer_view.grid_rowconfigure(1, weight=1)
        self.audio_mixer_view.grid_columnconfigure(0, weight=1)

        header = ctk.CTkFrame(self.audio_mixer_view, fg_color="transparent")
        header.grid(row=0, column=0, padx=16, pady=(14, 10), sticky="ew")
        header.grid_columnconfigure(0, weight=1)

        ctk.CTkLabel(
            header,
            text="Master Audio Mixer Console",
            font=ctk.CTkFont(family="Segoe UI", size=18, weight="bold"),
            text_color=THEME_TEXT_PRIMARY,
            anchor="w",
        ).grid(row=0, column=0, sticky="w")

        btn_row = ctk.CTkFrame(header, fg_color="transparent")
        btn_row.grid(row=0, column=1, sticky="e")

        ctk.CTkButton(
            btn_row,
            text="Mute All Monitors",
            width=142,
            height=34,
            fg_color="#EF4444",
            hover_color="#DC2626",
            text_color="#FFFFFF",
            font=ctk.CTkFont(family="Segoe UI", size=13, weight="bold"),
            command=self.mute_all_audio_monitors,
        ).pack(side="left", padx=(0, 8))

        ctk.CTkButton(
            btn_row,
            text="Reset All Gains (0 dB)",
            width=158,
            height=34,
            fg_color=THEME_BTN_NEUTRAL,
            hover_color=THEME_BTN_NEUTRAL_HOVER,
            border_width=1,
            border_color=THEME_BORDER_STRONG,
            text_color=THEME_TEXT_PRIMARY,
            font=ctk.CTkFont(family="Segoe UI", size=13, weight="bold"),
            command=self._reset_all_audio_gains,
        ).pack(side="left", padx=(0, 8))

        ctk.CTkButton(
            btn_row,
            text="Back to Dashboard",
            width=142,
            height=34,
            fg_color="#2563EB",
            hover_color="#1D4ED8",
            text_color="#FFFFFF",
            font=ctk.CTkFont(family="Segoe UI", size=13, weight="bold"),
            command=lambda: self._switch_main_view("dashboard"),
        ).pack(side="left")

        self.mixer_scroll = ctk.CTkScrollableFrame(
            self.audio_mixer_view,
            orientation="horizontal",
            fg_color=THEME_PANEL,
            corner_radius=8,
            border_width=1,
            border_color=THEME_BORDER,
            scrollbar_button_color=THEME_SCROLL_BTN,
            scrollbar_button_hover_color=THEME_SCROLL_BTN_HOVER,
        )
        self.mixer_scroll.grid(row=1, column=0, padx=16, pady=(0, 16), sticky="nsew")

    def _reset_all_audio_gains(self) -> None:
        for card in self.cards:
            card.video_player.set_gain(0.0)
        self._save_config()

    def _build_profiles_view(self) -> None:
        """Build the docked RTMP Profiles manager right inside the main right panel."""
        self.profiles_view.grid_rowconfigure(3, weight=1)
        self.profiles_view.grid_columnconfigure(0, weight=1)

        header = ctk.CTkFrame(self.profiles_view, fg_color="transparent")
        header.grid(row=0, column=0, padx=18, pady=(16, 10), sticky="ew")
        header.grid_columnconfigure(0, weight=1)

        ctk.CTkLabel(
            header,
            text="RTMP Stream Profiles Manager",
            font=ctk.CTkFont(family="Segoe UI", size=20, weight="bold"),
            text_color=THEME_TEXT_PRIMARY,
            anchor="w",
        ).grid(row=0, column=0, sticky="w")

        ctk.CTkButton(
            header,
            text="Back to Dashboard",
            width=154,
            height=36,
            fg_color="#2563EB",
            hover_color="#1D4ED8",
            text_color="#FFFFFF",
            font=ctk.CTkFont(family="Segoe UI", size=13, weight="bold"),
            command=lambda: self._switch_main_view("dashboard"),
        ).grid(row=0, column=1, sticky="e")

        # Active Config Path Card
        path_card = ctk.CTkFrame(
            self.profiles_view,
            fg_color=THEME_PANEL,
            corner_radius=8,
            border_width=1,
            border_color=THEME_BORDER,
        )
        path_card.grid(row=1, column=0, padx=18, pady=(0, 12), sticky="ew")
        path_card.grid_columnconfigure(0, weight=1)

        ctk.CTkLabel(
            path_card,
            text="Active Profile Storage Directory",
            font=ctk.CTkFont(family="Segoe UI", size=14, weight="bold"),
            text_color=("#1D4ED8", "#93C5FD"),
            anchor="w",
        ).grid(row=0, column=0, padx=14, pady=(10, 2), sticky="w")

        self.profiles_dir_label = ctk.CTkLabel(
            path_card,
            text=get_app_data_dir(),
            font=ctk.CTkFont(family="Segoe UI", size=13, weight="normal"),
            text_color=THEME_TEXT_SECONDARY,
            anchor="w",
        )
        self.profiles_dir_label.grid(row=1, column=0, padx=14, pady=(0, 10), sticky="w")

        ctk.CTkButton(
            path_card,
            text="Open Config Folder",
            width=168,
            height=34,
            fg_color=THEME_BTN_NEUTRAL,
            hover_color=THEME_BTN_NEUTRAL_HOVER,
            border_width=1,
            border_color=THEME_BORDER_STRONG,
            text_color=THEME_TEXT_PRIMARY,
            font=ctk.CTkFont(family="Segoe UI", size=13, weight="bold"),
            command=self.open_config_folder,
        ).grid(row=0, column=1, rowspan=2, padx=14, pady=10, sticky="e")

        # 2x2 Action Cards Grid (Export | Import | Reset | New Stream)
        actions_grid = ctk.CTkFrame(self.profiles_view, fg_color="transparent")
        actions_grid.grid(row=2, column=0, padx=18, pady=(0, 12), sticky="ew")
        actions_grid.grid_columnconfigure(0, weight=1, uniform="prof_cols")
        actions_grid.grid_columnconfigure(1, weight=1, uniform="prof_cols")

        action_specs = [
            (
                0,
                0,
                "Export Profile (.json)",
                "Save all configured RTMP channels, stream keys, gain, and app settings to a portable JSON backup.",
                "Export Config...",
                "#2563EB",
                "#1D4ED8",
                "#FFFFFF",
                False,
                self.export_config,
            ),
            (
                0,
                1,
                "Import Profile (.json)",
                "Load a saved JSON profile to restore streams, RTMP endpoints, and custom encoder settings.",
                "Import Config...",
                "#10B981",
                "#059669",
                "#FFFFFF",
                False,
                lambda: (self.import_config(), self._refresh_profiles_view()),
            ),
            (
                1,
                0,
                "Add Blank Stream Channel",
                "Quickly append a new RTMP broadcast slot to the active profile and open it in Dashboard.",
                "+ Add Stream",
                THEME_BTN_NEUTRAL,
                THEME_BTN_NEUTRAL_HOVER,
                THEME_TEXT_PRIMARY,
                True,
                self.add_new_stream,
            ),
            (
                1,
                1,
                "Reset Active Profile",
                "Stop all running broadcasts and reset the active profile back to the clean 2-card default setup.",
                "Reset to Defaults",
                "#EF4444",
                "#DC2626",
                "#FFFFFF",
                False,
                lambda: (self.reset_profile(), self._refresh_profiles_view()),
            ),
        ]

        for r, c, heading, desc, btn_text, fg, hov, txt_col, has_border, cmd in action_specs:
            box = ctk.CTkFrame(
                actions_grid,
                fg_color=THEME_PANEL,
                corner_radius=8,
                border_width=1,
                border_color=THEME_BORDER,
            )
            pad_l = 0 if c == 0 else 6
            pad_r = 6 if c == 0 else 0
            box.grid(row=r, column=c, padx=(pad_l, pad_r), pady=(0, 10), sticky="nsew")
            box.grid_columnconfigure(0, weight=1)

            ctk.CTkLabel(
                box,
                text=heading,
                font=ctk.CTkFont(family="Segoe UI", size=15, weight="bold"),
                text_color=THEME_TEXT_PRIMARY,
                anchor="w",
            ).grid(row=0, column=0, padx=14, pady=(12, 4), sticky="w")

            ctk.CTkLabel(
                box,
                text=desc,
                font=ctk.CTkFont(family="Segoe UI", size=12, weight="normal"),
                text_color=THEME_TEXT_MUTED,
                wraplength=420,
                justify="left",
                anchor="w",
            ).grid(row=1, column=0, padx=14, pady=(0, 10), sticky="w")

            ctk.CTkButton(
                box,
                text=btn_text,
                width=168,
                height=34,
                corner_radius=8,
                fg_color=fg,
                hover_color=hov,
                text_color=txt_col,
                border_width=1 if has_border else 0,
                border_color=THEME_BORDER_STRONG,
                font=ctk.CTkFont(family="Segoe UI", size=13, weight="bold"),
                command=cmd,
            ).grid(row=2, column=0, padx=14, pady=(0, 12), sticky="w")

        # Bottom Profile Streams Overview List
        list_shell = ctk.CTkFrame(
            self.profiles_view,
            fg_color=THEME_PANEL,
            corner_radius=8,
            border_width=1,
            border_color=THEME_BORDER,
        )
        list_shell.grid(row=3, column=0, padx=18, pady=(0, 16), sticky="nsew")
        list_shell.grid_rowconfigure(1, weight=1)
        list_shell.grid_columnconfigure(0, weight=1)

        self.profiles_list_header = ctk.CTkLabel(
            list_shell,
            text="Configured Channels in Active Profile",
            font=ctk.CTkFont(family="Segoe UI", size=15, weight="bold"),
            text_color=THEME_TEXT_PRIMARY,
            anchor="w",
        )
        self.profiles_list_header.grid(row=0, column=0, padx=14, pady=(12, 6), sticky="w")

        self.profiles_scroll = ctk.CTkScrollableFrame(
            list_shell,
            fg_color=THEME_BG,
            corner_radius=8,
            border_width=1,
            border_color=THEME_BORDER,
            scrollbar_button_color=THEME_SCROLL_BTN,
            scrollbar_button_hover_color=THEME_SCROLL_BTN_HOVER,
        )
        self.profiles_scroll.grid(row=1, column=0, padx=12, pady=(0, 12), sticky="nsew")

    def _refresh_profiles_view(self) -> None:
        """Populate the docked RTMP Profiles channel list from current stream cards."""
        if not hasattr(self, "profiles_scroll"):
            return
        self.profiles_dir_label.configure(text=get_app_data_dir())
        total = len(self.cards)
        live_n = sum(1 for c in self.cards if c.current_status != STATUS_OFFLINE)
        self.profiles_list_header.configure(
            text=f"Configured Channels in Active Profile ({total} Total  |  {live_n} Live)"
        )
        for child in self.profiles_scroll.winfo_children():
            child.destroy()

        if not self.cards:
            ctk.CTkLabel(
                self.profiles_scroll,
                text="No stream channels configured.",
                font=ctk.CTkFont(family="Segoe UI", size=13, weight="normal"),
                text_color=THEME_TEXT_MUTED,
            ).pack(pady=20)
            return

        for idx, card in enumerate(self.cards, start=1):
            cfg = card.to_dict()
            row = ctk.CTkFrame(
                self.profiles_scroll,
                fg_color=THEME_SURFACE,
                corner_radius=8,
                border_width=1,
                border_color=THEME_BORDER,
            )
            row.pack(fill="x", padx=6, pady=4)
            row.grid_columnconfigure(1, weight=1)

            status = card.current_status
            badge_color = ("#047857", "#10B981") if status == STATUS_LIVE else THEME_TEXT_MUTED
            ctk.CTkLabel(
                row,
                text=f"#{idx:02d}  {cfg['title']}",
                font=ctk.CTkFont(family="Segoe UI", size=13, weight="bold"),
                text_color=THEME_TEXT_PRIMARY,
                width=220,
                anchor="w",
            ).grid(row=0, column=0, padx=(12, 8), pady=10, sticky="w")

            res_disp = str(cfg["output_resolution"]).split("(", 1)[0].strip()
            fps_raw = str(cfg["output_fps"]).strip()
            fps_disp = (
                fps_raw
                if "fps" in fps_raw.lower() or "original" in fps_raw.lower()
                else f"{fps_raw} fps"
            )
            meta_txt = (
                f"{cfg['rtmp_url']}   |   {res_disp} @ {fps_disp}"
                f"   |   {cfg.get('video_bitrate', '6000k')}bps   |   Loop: {'ON' if cfg['loop'] else 'OFF'}"
            )
            ctk.CTkLabel(
                row,
                text=meta_txt,
                font=ctk.CTkFont(family="Segoe UI", size=12, weight="normal"),
                text_color=THEME_TEXT_MUTED,
                anchor="w",
            ).grid(row=0, column=1, padx=8, pady=10, sticky="ew")

            ctk.CTkLabel(
                row,
                text=f"● {status}",
                font=ctk.CTkFont(family="Segoe UI", size=12, weight="bold"),
                text_color=badge_color,
                width=96,
                anchor="e",
            ).grid(row=0, column=2, padx=8, pady=10)

            ctk.CTkButton(
                row,
                text="Open Card",
                width=96,
                height=30,
                fg_color=THEME_BTN_NEUTRAL,
                hover_color=("#2563EB", "#2563EB"),
                border_width=1,
                border_color=THEME_BORDER_STRONG,
                text_color=THEME_TEXT_PRIMARY,
                font=ctk.CTkFont(family="Segoe UI", size=12, weight="bold"),
                command=lambda c=card: self._scroll_to_card(c),
            ).grid(row=0, column=3, padx=(4, 10), pady=8)

    def _stack_views_once(self) -> None:
        """Grid every main view into the same cell once; switching then only raises one.

        Re-gridding views on every switch forced Tk to re-measure and repaint the whole
        right panel (visible as a flicker / size jump). Stacked views keep their size and
        a switch is a single ``lift`` that paints in one pass.
        """
        if getattr(self, "_views_stacked", False):
            return
        for view in (
            self.multiview_dock_container,
            self.audio_mixer_view,
            self.profiles_view,
            self.settings_view,
            self.dashboard_view,
        ):
            view.grid(row=0, column=0, sticky="nsew")
        self._views_stacked = True

    def _mixer_signature(self) -> tuple[Any, ...]:
        return tuple(
            (card.stream_id, card.title_var.get()) for card in self.cards
        )

    def _switch_main_view(self, view_name: str) -> None:
        """Switch main right content between Dashboard, Multiview, Audio Mixer, Profiles, and Settings."""
        self._stack_views_once()
        self._cancel_mixer_refresh()
        if view_name != "multiview":
            self.docked_multiview.pause_loop()

        if view_name == "multiview":
            self._set_active_nav("multiview")
            is_popped = False
            if self.multiview_window is not None:
                try:
                    is_popped = bool(self.multiview_window.winfo_exists())
                except tk.TclError:
                    is_popped = False
            if is_popped:
                self.docked_multiview.pause_loop()
                self.docked_multiview.pack_forget()
                self.multiview_popped_notice.pack(fill="both", expand=True, padx=16, pady=16)
            else:
                self.multiview_popped_notice.pack_forget()
                if not self.docked_multiview.winfo_manager():
                    self.docked_multiview.pack(fill="both", expand=True, padx=6, pady=6)
                self.docked_multiview.sync_cards(self.cards)
                self.docked_multiview.start_loop()
            self.multiview_dock_container.lift()
        elif view_name == "audio_mixer":
            self._set_active_nav("audio_mixer")
            sig = self._mixer_signature()
            if sig != getattr(self, "_mixer_strips_sig", None):
                self._rebuild_audio_mixer_strips()
                self._mixer_strips_sig = sig
            self.audio_mixer_view.lift()
            self._schedule_mixer_refresh()
        elif view_name == "profiles":
            self._set_active_nav("profiles")
            self._refresh_profiles_view()
            self.profiles_view.lift()
        elif view_name == "settings":
            self._set_active_nav("settings")
            self.settings_view.reload_settings(self.app_settings)
            self.settings_view.lift()
        else:
            self._set_active_nav("dashboard")
            self.dashboard_view.lift()
            self._show_dashboard_mode()

    def _relayout_mixer_strip_canvas(
        self, entry: dict[str, Any], vu_h: int, is_dark: bool | None = None
    ) -> None:
        """Draw full-height OBS dimmed zones & 0..-60 dB markers on mixer strip canvas."""
        dark = is_dark_appearance() if is_dark is None else bool(is_dark)
        cv: tk.Canvas = entry["canvas"]
        vu_h = max(120, int(vu_h))
        entry["vu_h"] = vu_h
        cv.delete("mix_static")

        usable_h = vu_h - VU_TOP_PAD - VU_BOTTOM_PAD
        y_bottom = vu_h - VU_BOTTOM_PAD
        l_x0, l_x1 = 4, 42
        r_x0, r_x1 = 46, 84

        yellow_thresh = _db_to_meter_norm(-20.0)
        red_thresh = _db_to_meter_norm(-9.0)
        y_yellow = y_bottom - (yellow_thresh * usable_h)
        y_red = y_bottom - (red_thresh * usable_h)

        dim_green = "#165226" if dark else "#BBF7D0"
        dim_yellow = "#6B4D0E" if dark else "#FDE68A"
        dim_red = "#6B141D" if dark else "#FECACA"
        tick_fill = "#9CA3AF" if dark else "#64748B"
        label_fill = "#D1D5DB" if dark else "#334155"

        for bx0, bx1 in ((l_x0, l_x1), (r_x0, r_x1)):
            cv.create_rectangle(
                bx0, y_yellow, bx1, y_bottom, fill=dim_green, width=0, tags="mix_static"
            )
            cv.create_rectangle(
                bx0, y_red, bx1, y_yellow, fill=dim_yellow, width=0, tags="mix_static"
            )
            cv.create_rectangle(
                bx0, VU_TOP_PAD, bx1, y_red, fill=dim_red, width=0, tags="mix_static"
            )

        for db_mark in range(0, -61, -6):
            norm_m = _db_to_meter_norm(db_mark)
            y_m = y_bottom - (norm_m * usable_h)
            cv.create_line(
                86, y_m, 91, y_m, fill=tick_fill, width=1, tags="mix_static"
            )
            cv.create_text(
                106,
                y_m,
                text=str(db_mark),
                fill=label_fill,
                font=("Segoe UI", 9, "bold"),
                tags="mix_static",
            )

        cv.tag_lower("mix_static")

    def _refresh_mixer_theme(self, is_dark: bool | None = None) -> None:
        dark = is_dark_appearance() if is_dark is None else bool(is_dark)
        canvas_bg = "#0F131C" if dark else "#F8FAFC"
        for entry in self._mixer_strips:
            fader: _OBSVerticalFader = entry["fader"]
            cv: tk.Canvas = entry["canvas"]
            try:
                fader.apply_theme(dark)
                cv.configure(bg=canvas_bg)
                self._relayout_mixer_strip_canvas(entry, int(entry["vu_h"]), is_dark=dark)
            except tk.TclError:
                pass

    def _rebuild_audio_mixer_strips(self) -> None:
        self._mixer_strips_sig = self._mixer_signature()
        for child in self.mixer_scroll.winfo_children():
            child.destroy()
        self._mixer_strips.clear()
        dark = is_dark_appearance()

        for card in self.cards:
            strip = ctk.CTkFrame(
                self.mixer_scroll,
                width=208,
                fg_color=THEME_SURFACE,
                corner_radius=8,
                border_width=1,
                border_color=THEME_BORDER,
            )
            strip.pack(side="left", fill="y", padx=8, pady=8)
            strip.grid_propagate(False)
            strip.grid_rowconfigure(2, weight=1)
            strip.grid_columnconfigure(0, weight=1)

            # Row 0: Stream Title + Live/Offline Status
            head_box = ctk.CTkFrame(strip, fg_color="transparent")
            head_box.grid(row=0, column=0, padx=10, pady=(10, 4), sticky="ew")

            title_lbl = ctk.CTkLabel(
                head_box,
                text=card.title_var.get().strip() or "Stream",
                font=ctk.CTkFont(family="Segoe UI", size=14, weight="bold"),
                text_color=THEME_TEXT_PRIMARY,
                wraplength=184,
            )
            title_lbl.pack()

            status_lbl = ctk.CTkLabel(
                head_box,
                text=f"● {card.current_status}",
                font=ctk.CTkFont(family="Segoe UI", size=11, weight="bold"),
                text_color=("#047857", "#10B981")
                if card.current_status == STATUS_LIVE
                else THEME_TEXT_MUTED,
            )
            status_lbl.pack(pady=(2, 0))

            # Row 1: Top clickable Gain dB Pill (flush edge-to-edge width=184)
            init_gain = card.video_player.gain_db
            db_pill = ctk.CTkButton(
                strip,
                text=_format_db(init_gain),
                width=184,
                height=26,
                corner_radius=8,
                fg_color=THEME_PANEL,
                hover_color=THEME_BTN_NEUTRAL_HOVER,
                border_width=1,
                border_color=THEME_BORDER,
                text_color=THEME_TEXT_PRIMARY,
                font=ctk.CTkFont(family="Segoe UI", size=13, weight="bold"),
                command=lambda c=card: self._on_master_mixer_gain(c, 0.0),
            )
            db_pill.grid(row=1, column=0, padx=12, pady=(2, 6))

            # Row 2: Full-Height Vertical Fader (Left) + 38px L/R Smooth Stereo VU Meter (Right)
            meter_row = ctk.CTkFrame(strip, fg_color=THEME_PANEL, corner_radius=8)
            meter_row.grid(row=2, column=0, padx=12, pady=(0, 8), sticky="ns")

            fader = _OBSVerticalFader(
                meter_row,
                from_=GAIN_MIN_DB,
                to=GAIN_MAX_DB,
                height=300,
                width=36,
                command=lambda val, c=card: self._on_master_mixer_gain(c, val),
            )
            fader.set(init_gain)
            fader.pack(side="left", fill="y", expand=True, padx=(8, 6), pady=6)

            vu_cv = tk.Canvas(
                meter_row,
                width=122,
                height=300,
                bg="#0F131C" if dark else "#F8FAFC",
                highlightthickness=0,
                bd=0,
            )
            vu_cv.pack(side="left", fill="y", expand=True, padx=(0, 8), pady=6)

            l_x0, l_x1 = 4, 42
            r_x0, r_x1 = 46, 84
            y_bot = 300 - VU_BOTTOM_PAD
            l_green = vu_cv.create_rectangle(l_x0, y_bot, l_x1, y_bot, fill="#22C55E", width=0)
            l_yellow = vu_cv.create_rectangle(l_x0, y_bot, l_x1, y_bot, fill="#EAB308", width=0)
            l_red = vu_cv.create_rectangle(l_x0, y_bot, l_x1, y_bot, fill="#EF4444", width=0)
            l_peak = vu_cv.create_rectangle(l_x0, y_bot + 4, l_x1, y_bot + 4, fill="#4ADE80", width=0)

            r_green = vu_cv.create_rectangle(r_x0, y_bot, r_x1, y_bot, fill="#22C55E", width=0)
            r_yellow = vu_cv.create_rectangle(r_x0, y_bot, r_x1, y_bot, fill="#EAB308", width=0)
            r_red = vu_cv.create_rectangle(r_x0, y_bot, r_x1, y_bot, fill="#EF4444", width=0)
            r_peak = vu_cv.create_rectangle(r_x0, y_bot + 4, r_x1, y_bot + 4, fill="#4ADE80", width=0)

            # Row 3: Speaker Monitor CTA pinned at bottom (flush edge-to-edge width=184)
            spk_icon = create_speaker_icon(
                muted=False, size=(16, 16), color="#38BDF8", light_color="#0284C7"
            )
            spk_on_icon = create_speaker_icon(
                muted=False, size=(16, 16), color="#FFFFFF", light_color="#FFFFFF"
            )
            listen_btn = ctk.CTkButton(
                strip,
                text="Listen",
                image=spk_icon,
                compound="left",
                width=184,
                height=34,
                corner_radius=8,
                fg_color=("#E0F2FE", "#0F2436"),
                hover_color=("#BAE6FD", "#15354F"),
                border_width=1,
                border_color=("#0284C7", "#0EA5E9"),
                text_color=("#0369A1", "#E0F2FE"),
                font=ctk.CTkFont(family="Segoe UI", size=13, weight="bold"),
                command=card.video_player._on_toggle_speaker,
            )
            listen_btn.grid(row=3, column=0, padx=12, pady=(0, 10), sticky="s")

            strip_entry: dict[str, Any] = {
                "card": card,
                "title": title_lbl,
                "status_lbl": status_lbl,
                "canvas": vu_cv,
                "vu_h": 300,
                "l_items": (l_green, l_yellow, l_red, l_peak, l_x0, l_x1),
                "r_items": (r_green, r_yellow, r_red, r_peak, r_x0, r_x1),
                "db_pill": db_pill,
                "fader": fader,
                "listen_btn": listen_btn,
                "spk_icon": spk_icon,
                "spk_on_icon": spk_on_icon,
            }
            self._relayout_mixer_strip_canvas(strip_entry, 300, is_dark=dark)

            def _on_strip_vu_cfg(event: tk.Event, ent: dict[str, Any] = strip_entry) -> None:
                nh = int(getattr(event, "height", 0))
                if nh >= 120 and nh != ent["vu_h"]:
                    self._relayout_mixer_strip_canvas(ent, nh)

            vu_cv.bind("<Configure>", _on_strip_vu_cfg)
            self._mixer_strips.append(strip_entry)

    def _on_master_mixer_gain(self, card: CollapsibleStreamCard, value: float) -> None:
        snapped = round(float(value) * 2.0) / 2.0
        card.video_player.set_gain(snapped)
        self._on_card_changed(card)

    def _cancel_mixer_refresh(self) -> None:
        if self._mixer_after_id is not None:
            try:
                self.after_cancel(self._mixer_after_id)
            except tk.TclError:
                pass
            self._mixer_after_id = None

    def _schedule_mixer_refresh(self) -> None:
        self._cancel_mixer_refresh()
        if not self._is_closing and self._active_nav == "audio_mixer":
            self._mixer_after_id = self.after(
                AUDIO_MIXER_REFRESH_MS, self._refresh_audio_mixer_strips
            )

    def _draw_strip_channel(
        self,
        cv: tk.Canvas,
        vu_h: int,
        items: tuple[int, int, int, int, int, int],
        level_db: float,
        peak_db: float,
    ) -> None:
        green_id, yellow_id, red_id, peak_id, x0, x1 = items
        usable_h = vu_h - VU_TOP_PAD - VU_BOTTOM_PAD
        y_bottom = vu_h - VU_BOTTOM_PAD
        norm = _db_to_meter_norm(level_db)
        peak_norm = _db_to_meter_norm(peak_db)
        yellow_thresh = _db_to_meter_norm(-20.0)
        red_thresh = _db_to_meter_norm(-9.0)

        def _y(n: float) -> float:
            return y_bottom - (n * usable_h)

        cv.coords(
            green_id, x0, _y(min(norm, yellow_thresh)) if norm > 0.0 else y_bottom, x1, y_bottom
        )
        if norm > yellow_thresh:
            cv.coords(yellow_id, x0, _y(min(norm, red_thresh)), x1, _y(yellow_thresh))
        else:
            cv.coords(yellow_id, x0, y_bottom, x1, y_bottom)

        if norm > red_thresh:
            cv.coords(red_id, x0, _y(norm), x1, _y(red_thresh))
        else:
            cv.coords(red_id, x0, y_bottom, x1, y_bottom)

        peak_y = _y(peak_norm)
        if peak_norm > 0.01:
            pcol = "#F87171" if peak_norm > red_thresh else ("#FACC15" if peak_norm > yellow_thresh else "#4ADE80")
            cv.coords(peak_id, x0, max(VU_TOP_PAD, peak_y - 3), x1, peak_y)
            cv.itemconfigure(peak_id, fill=pcol)
        else:
            cv.coords(peak_id, x0, y_bottom + 4, x1, y_bottom + 4)

    def _refresh_audio_mixer_strips(self) -> None:
        self._mixer_after_id = None
        if self._is_closing or self._active_nav != "audio_mixer":
            return
        for entry in self._mixer_strips:
            card: CollapsibleStreamCard = entry["card"]
            if not card.winfo_exists():
                continue
            l_db, r_db, p_l, p_r = card.video_player.get_stereo_audio_levels()
            cv: tk.Canvas = entry["canvas"]
            vu_h = int(entry["vu_h"])
            self._draw_strip_channel(cv, vu_h, entry["l_items"], l_db, p_l)
            self._draw_strip_channel(cv, vu_h, entry["r_items"], r_db, p_r)

            entry["title"].configure(text=card.title_var.get().strip() or "Stream")
            entry["status_lbl"].configure(
                text=f"● {card.current_status}",
                text_color=("#047857", "#10B981")
                if card.current_status == STATUS_LIVE
                else THEME_TEXT_MUTED,
            )

            gain = card.video_player.gain_db
            entry["db_pill"].configure(text=_format_db(gain))
            fader: _OBSVerticalFader = entry["fader"]
            if abs(fader._value - gain) > 0.3:
                fader.set(gain)
            if card.video_player.monitor_enabled:
                entry["listen_btn"].configure(
                    text="Listening",
                    image=entry["spk_on_icon"],
                    fg_color="#0284C7",
                    hover_color="#0369A1",
                    border_color="#38BDF8",
                    text_color="#FFFFFF",
                )
            else:
                entry["listen_btn"].configure(
                    text="Listen",
                    image=entry["spk_icon"],
                    fg_color=("#E0F2FE", "#0F2436"),
                    hover_color=("#BAE6FD", "#15354F"),
                    border_color=("#0284C7", "#0EA5E9"),
                    text_color=("#0369A1", "#E0F2FE"),
                )
        self._schedule_mixer_refresh()

    def _on_dashboard_configure(self, event: tk.Event) -> None:
        """Respond cleanly to window resizes by updating 1/2-column card layout."""
        width = int(getattr(event, "width", 0))
        if width < 200:
            return
        target_cols = 2 if width >= 1120 else 1
        if target_cols != self._current_grid_cols:
            if self._relayout_after_id is not None:
                try:
                    self.after_cancel(self._relayout_after_id)
                except tk.TclError:
                    pass
            self._relayout_after_id = self.after(
                40, lambda cols=target_cols: self._relayout_cards(cols)
            )

    def _relayout_cards(self, cols: int | None = None) -> None:
        """Arrange all stream cards in a crisp responsive 2-column grid."""
        self._relayout_after_id = None
        if cols is not None:
            self._current_grid_cols = cols
        num_cols = max(1, self._current_grid_cols)

        for c in range(2):
            if c < num_cols:
                self.stream_scroll_frame.grid_columnconfigure(
                    c, weight=1, uniform="stream_cards"
                )
            else:
                self.stream_scroll_frame.grid_columnconfigure(c, weight=0, uniform="")

        for idx, card in enumerate(self.cards):
            row_i = idx // num_cols
            col_i = idx % num_cols
            pad_l = 8 if col_i == 0 else 6
            pad_r = 8 if (col_i == num_cols - 1 or num_cols == 1) else 6
            card.grid(
                row=row_i,
                column=col_i,
                padx=(pad_l, pad_r),
                pady=(8, 4),
                sticky="new",
            )
        self.after_idle(self._refresh_dashboard_scrollregion)
        self._schedule_toolbar_align()

    def _refresh_dashboard_scrollregion(self) -> None:
        """Ensure CTkScrollableFrame canvas scrollregion covers all open stream panels."""
        if self._is_closing:
            return
        try:
            canvas = self.stream_scroll_frame._parent_canvas
            canvas.update_idletasks()
            bbox = canvas.bbox("all")
            if bbox is not None:
                canvas.configure(scrollregion=bbox)
        except Exception:
            pass

    def _scroll_to_card(self, card: CollapsibleStreamCard) -> None:
        """Switch to Dashboard, expand if collapsed, and scroll right to the stream panel."""
        if self._active_nav != "dashboard":
            self._switch_main_view("dashboard")
        if self._dashboard_mode != "Grid":
            self._set_dashboard_mode("Grid")
        if not card.winfo_exists():
            return
        try:
            if not card._expanded:
                card.set_expanded(True, notify=False)
            self._refresh_dashboard_scrollregion()
            canvas = self.stream_scroll_frame._parent_canvas
            total_h = max(1, self.stream_scroll_frame.winfo_height())
            target_y = max(0, card.winfo_y() - 8)
            frac = max(0.0, min(1.0, target_y / total_h))
            canvas.yview_moveto(frac)
        except Exception:
            pass

    def _open_streams_quick_menu(self) -> None:
        """Show all open stream panels & statuses in a dark Obsidian jump popup."""
        was_same = self._active_popup_key == "streams_jump" and self._active_popup is not None
        self._close_active_popup()
        if was_same:
            return

        total = len(self.cards)
        live_count = sum(1 for c in self.cards if c.current_status != STATUS_OFFLINE)
        items: list[dict[str, Any]] = [
            {
                "type": "header",
                "label": f"Open Stream Panels: {total} Total  ({live_count} Live)",
            },
            {"type": "separator"},
        ]
        if not self.cards:
            items.append({"type": "item", "label": "No streams configured", "disabled": True})
        else:
            for idx, card in enumerate(self.cards, start=1):
                title = card.title_var.get().strip() or f"Stream {idx:02d}"
                status = card.current_status
                dot = "●" if status != STATUS_OFFLINE else "○"
                items.append(
                    {
                        "type": "item",
                        "label": f"{dot}  {title}   [{status}]",
                        "command": lambda c=card: self._scroll_to_card(c),
                    }
                )

        self._active_popup_key = "streams_jump"
        x = self.stream_count_btn.winfo_rootx()
        y = self.stream_count_btn.winfo_rooty() + self.stream_count_btn.winfo_height() + 4
        self._active_popup = _DarkDropdownMenu(
            self,
            x=x,
            y=y,
            items=items,
            min_width=310,
            on_close=lambda: self._on_popup_closed("streams_jump"),
        )

    def _update_footer_status(self) -> None:
        """Update bottom status bar and top header stream counter button."""
        if self._is_closing:
            return
        total = len(self.cards)
        live_count = sum(
            1 for c in self.cards if c.current_status != STATUS_OFFLINE
        )
        if live_count > 0:
            self.stream_count_btn.configure(
                text=f"Streams: {total} | Live: {live_count}",
                fg_color=("#D1FAE5", "#0D2820"),
                hover_color=("#A7F3D0", "#13382D"),
                border_color="#10B981",
                text_color=("#047857", "#34D399"),
            )
        else:
            self.stream_count_btn.configure(
                text=f"Streams: {total} | Live: 0",
                fg_color=("#E2E8F0", "#1A2233"),
                hover_color=("#CBD5E1", "#253149"),
                border_color=THEME_BORDER_STRONG,
                text_color=("#1D4ED8", "#93C5FD"),
            )

        net_state = "Active" if live_count > 0 else "Optimal"
        mode = str(self.app_settings.get("streaming_mode", STREAMING_MODE_COPY))
        if mode == STREAMING_MODE_COPY:
            hw = str(self.app_settings.get("hardware_accel", "Auto"))
            enc_summary = f"Direct Copy ({hw})"
        else:
            enc_summary = str(self.app_settings.get("video_encoder", "libx264"))
        self.footer_left_label.configure(
            text=f"Connected: {live_count}/{total} Streams  |  Network: {net_state}  |  Encoding: {enc_summary}"
        )

    def _load_initial_streams(self) -> None:
        """Load saved streams from streams_config.json or create 2 default cards."""
        config = load_streams_config()
        saved_streams: list[dict[str, Any]] = []

        if isinstance(config, dict):
            # Migrate legacy embedded settings if app_settings.json wasn't created yet
            if isinstance(config.get("settings"), dict):
                for key, val in config["settings"].items():
                    if key in self.app_settings:
                        self.app_settings.setdefault(key, val)
            if isinstance(config.get("streams"), list):
                saved_streams = [
                    item for item in config["streams"] if isinstance(item, dict)
                ]

        self.show_stats_var.set(bool(self.app_settings.get("show_stats_bar", True)))
        self.show_previews_var.set(
            bool(self.app_settings.get("show_video_previews", True))
        )

        if not saved_streams:
            self._populate_default_cards()
            self._save_config()
        else:
            default_expanded = (
                self.app_settings.get("default_card_state", "Expanded") == "Expanded"
            )
            for stream_data in saved_streams:
                item = dict(stream_data)
                if "expanded" not in item:
                    item["expanded"] = default_expanded
                self._create_card(item, save=False)

    def _populate_default_cards(self) -> None:
        """Create 2 default blank stream cards using current default settings."""
        default_url = self.app_settings.get("default_rtmp_url", DEFAULT_RTMP_URL)
        default_loop = bool(self.app_settings.get("default_loop", True))
        default_expanded = (
            self.app_settings.get("default_card_state", "Expanded") == "Expanded"
        )
        defaults = [
            {
                "title": "Stream 01",
                "video_path": "",
                "rtmp_url": default_url,
                "stream_key": "",
                "loop": default_loop,
                "expanded": default_expanded,
            },
            {
                "title": "Stream 02",
                "video_path": "",
                "rtmp_url": default_url,
                "stream_key": "",
                "loop": default_loop,
                "expanded": default_expanded,
            },
        ]
        for stream_data in defaults:
            self._create_card(stream_data, save=False)

    def _create_card(
        self,
        stream_data: dict[str, Any] | None = None,
        save: bool = True,
    ) -> CollapsibleStreamCard:
        """Instantiate and place a CollapsibleStreamCard inside the 2-column grid."""
        card = CollapsibleStreamCard(
            self.stream_scroll_frame,
            stream_data=stream_data,
            on_start=self._on_start_card,
            on_stop=self._on_stop_card,
            on_delete=self._on_delete_card,
            on_change=self._on_card_changed,
            on_open_settings=self.open_settings_dialog,
        )
        self._apply_player_settings_to_card(card)
        card.set_preview_visible(bool(self.show_previews_var.get()))
        card.on_select_change = self._on_selection_changed
        self.cards.append(card)
        self._relayout_cards()
        self._update_footer_status()
        self._sync_multiview()
        if save:
            self._save_config()
        return card

    def add_new_stream(self) -> None:
        """Add a new blank stream card and auto-save configuration."""
        next_index = len(self.cards) + 1
        default_expanded = (
            self.app_settings.get("default_card_state", "Expanded") == "Expanded"
        )
        stream_data = {
            "title": f"Stream {next_index:02d}",
            "video_path": "",
            "rtmp_url": self.app_settings.get("default_rtmp_url", DEFAULT_RTMP_URL),
            "stream_key": "",
            "loop": bool(self.app_settings.get("default_loop", True)),
            "video_bitrate": self.app_settings.get("video_bitrate", "6000k"),
            "expanded": default_expanded,
        }
        card = self._create_card(stream_data, save=True)
        if self._active_nav != "dashboard":
            self._switch_main_view("dashboard")
        if self._dashboard_mode == "List":
            self.after(60, lambda: self.stream_list_view._parent_canvas.yview_moveto(1.0))
        else:
            self.after(60, lambda c=card: self._scroll_to_card(c))

    def _validate_card_for_streaming(
        self, card: CollapsibleStreamCard
    ) -> tuple[bool, str]:
        """Validate that a card has an existing video file, RTMP URL, and stream key."""
        cfg = card.to_dict()
        video_path = cfg["video_path"]
        rtmp_url = cfg["rtmp_url"]
        stream_key = cfg["stream_key"]

        if not video_path or not os.path.isfile(video_path):
            return False, f"'{cfg['title']}' does not have a valid video file selected."
        if not rtmp_url:
            return False, f"'{cfg['title']}' is missing an RTMP Server URL."
        if not stream_key:
            return False, f"'{cfg['title']}' is missing a Stream Key."
        return True, ""

    def _ensure_ffmpeg_available(self) -> bool:
        """Check that bin/ffmpeg.exe exists before launching any stream."""
        try:
            get_ffmpeg_path()
            return True
        except FileNotFoundError as exc:
            messagebox.showerror("FFmpeg Binary Missing", str(exc), parent=self)
            return False

    def _start_worker_for_card(self, card: CollapsibleStreamCard) -> None:
        """Register or update the StreamWorker and start streaming."""
        card._normalize_bitrate(notify=False)
        cfg = card.to_dict()
        self.stream_manager.add_stream(
            stream_id=cfg["stream_id"],
            video_path=cfg["video_path"],
            rtmp_url=cfg["rtmp_url"],
            stream_key=cfg["stream_key"],
            loop=cfg["loop"],
            name=cfg["title"],
            audio_gain_db=cfg.get("audio_gain_db", 0.0),
            stream_output_resolution=cfg.get("output_resolution", "Source (Original)"),
            stream_output_fps=cfg.get("output_fps", "Source"),
            video_bitrate=cfg.get("video_bitrate"),
            bitrate_customized=bool(cfg.get("bitrate_customized", False)),
            restart_delay=float(self.app_settings.get("restart_delay", 3.0)),
        )
        self.stream_manager.start_stream(cfg["stream_id"])
        card.start_live_timer()
        card.update_status(STATUS_LIVE)

    def _on_start_card(self, card: CollapsibleStreamCard) -> None:
        """Handle Start button click on an individual stream card."""
        valid, reason = self._validate_card_for_streaming(card)
        if not valid:
            messagebox.showwarning("Cannot Start Stream", reason, parent=self)
            return

        if not self._ensure_ffmpeg_available():
            return

        self._save_config()
        try:
            self._start_worker_for_card(card)
        except Exception as exc:
            logger.exception("Failed to start stream '%s'", card.stream_id)
            messagebox.showerror("Stream Error", str(exc), parent=self)

    def _on_stop_card(self, card: CollapsibleStreamCard) -> None:
        """Handle Stop button click on an individual stream card."""
        if self.app_settings.get("confirm_before_stop", False):
            title = card.title_var.get().strip() or "this stream"
            if not messagebox.askyesno(
                "Stop Stream",
                f"Stop active stream '{title}'?",
                parent=self,
            ):
                return
        self.stream_manager.stop_stream(card.stream_id)
        card.update_status(STATUS_OFFLINE, "00:00:00")

    def _on_delete_card(self, card: CollapsibleStreamCard) -> None:
        """Stop stream, release video preview, remove card, reflow grid, and save."""
        self.stream_manager.remove_stream(card.stream_id)
        if card in self.cards:
            self.cards.remove(card)
        card.destroy()
        self._relayout_cards()
        if self._active_nav == "audio_mixer":
            self._rebuild_audio_mixer_strips()
        self._update_footer_status()
        self._sync_multiview()
        self._save_config()

    def _on_card_changed(self, _card: CollapsibleStreamCard) -> None:
        """Auto-save whenever any stream card setting changes."""
        if not self._loading_initial and not self._is_closing:
            self._save_config()

    def start_all_streams(self) -> None:
        """Start all configured streams with valid video paths and stream keys."""
        if not self.cards:
            return

        if not self._ensure_ffmpeg_available():
            return

        self._save_config()
        started = 0
        skipped: list[str] = []

        for card in self.cards:
            snapshot = self.stream_manager.get_stream_status(card.stream_id)
            if snapshot and snapshot["status"] != STATUS_OFFLINE:
                continue

            valid, _ = self._validate_card_for_streaming(card)
            if not valid:
                skipped.append(card.to_dict()["title"])
                continue

            try:
                self._start_worker_for_card(card)
                started += 1
            except Exception:
                logger.exception("Failed to start stream '%s'", card.stream_id)

        if started == 0 and skipped:
            messagebox.showinfo(
                "No Streams Started",
                "No streams were started because none have both a valid video file and stream key.",
                parent=self,
            )

    def stop_all_streams(self) -> None:
        """Stop all active streams immediately."""
        if self.app_settings.get("confirm_before_stop", False):
            active = self.stream_manager.active_count()
            if active > 0 and not messagebox.askyesno(
                "Stop All Streams",
                f"Stop all {active} active stream(s)?",
                parent=self,
            ):
                return
        self.stream_manager.stop_all_streams()
        for card in self.cards:
            card.update_status(STATUS_OFFLINE, "00:00:00")

    def _save_config(self) -> None:
        """Persist stream cards to streams_config.json and settings to app_settings.json."""
        save_streams_config({"streams": [card.to_dict() for card in self.cards]})
        save_app_settings(self.app_settings)

    # ------------------------------------------------------------------
    # Menu Bar Actions (File / Edit / Docks & View / Help)
    # ------------------------------------------------------------------

    def _replace_all_cards(self, stream_list: list[dict[str, Any]]) -> None:
        """Stop active streams, clear current cards, and rebuild from stream_list."""
        self.stream_manager.stop_all_streams()
        for card in list(self.cards):
            self.stream_manager.remove_stream(card.stream_id)
            card.destroy()
        self.cards.clear()

        if stream_list:
            for item in stream_list:
                self._create_card(item, save=False)
        else:
            self._populate_default_cards()
        self._save_config()

    def reset_profile(self) -> None:
        """Reset all streams back to a fresh 2-card profile."""
        confirmed = messagebox.askyesno(
            "Reset Profile",
            "Stop all active streams and reset all stream cards to default?",
            parent=self,
        )
        if not confirmed:
            return
        self._replace_all_cards([])

    def reset_entire_app(self) -> None:
        """Factory reset: stop everything, restore default settings and 2 fresh streams."""
        live = self.stream_manager.active_count()
        live_note = f"\n\n{live} live stream(s) will be stopped." if live else ""
        if not messagebox.askyesno(
            "Reset App",
            "Reset the whole app to its first-run state?\n\n"
            "• All streams are removed and replaced by 2 blank streams\n"
            "  (output Original, no video, no stream key)\n"
            "• All settings go back to their defaults\n\n"
            "This cannot be undone. Use File > Export first if you want a backup."
            + live_note,
            icon="warning",
            parent=self,
        ):
            return
        self._close_active_popup()
        self.app_settings.clear()
        self._apply_global_settings(dict(DEFAULT_APP_SETTINGS), save=False)
        self._replace_all_cards([])
        self._set_dashboard_mode("Grid")
        self.show_stats_var.set(bool(self.app_settings.get("show_stats_bar", True)))
        self.show_previews_var.set(bool(self.app_settings.get("show_video_previews", True)))
        self._apply_view_preferences()
        self._switch_main_view("dashboard")
        self._save_config()

    def export_config(self) -> None:
        """Export current streams and settings to a chosen JSON file."""
        target = filedialog.asksaveasfilename(
            title="Export Streams Config",
            defaultextension=".json",
            initialfile="streams_config_backup.json",
            filetypes=[("JSON Files", "*.json"), ("All Files", "*.*")],
            parent=self,
        )
        if not target:
            return

        payload = {
            "settings": dict(self.app_settings),
            "streams": [card.to_dict() for card in self.cards],
        }
        try:
            with open(target, "w", encoding="utf-8") as file:
                json.dump(payload, file, indent=4, ensure_ascii=False)
                file.write("\n")
            messagebox.showinfo(
                "Export Complete",
                f"Configuration exported to:\n{target}",
                parent=self,
            )
        except OSError as exc:
            messagebox.showerror(
                "Export Failed", f"Could not write file:\n{exc}", parent=self
            )

    def import_config(self) -> None:
        """Import streams and settings from a JSON file."""
        source = filedialog.askopenfilename(
            title="Import Streams Config",
            filetypes=[("JSON Files", "*.json"), ("All Files", "*.*")],
            parent=self,
        )
        if not source:
            return

        try:
            with open(source, "r", encoding="utf-8") as file:
                loaded = json.load(file)
        except (OSError, json.JSONDecodeError) as exc:
            messagebox.showerror(
                "Import Failed", f"Could not read JSON file:\n{exc}", parent=self
            )
            return

        if isinstance(loaded, dict) and isinstance(loaded.get("streams"), list):
            imported_streams = [
                item for item in loaded["streams"] if isinstance(item, dict)
            ]
            if isinstance(loaded.get("settings"), dict):
                self.app_settings.update(loaded["settings"])
        elif isinstance(loaded, list):
            imported_streams = [item for item in loaded if isinstance(item, dict)]
        else:
            messagebox.showerror(
                "Invalid Format",
                "Selected JSON file does not contain a valid 'streams' list.",
                parent=self,
            )
            return

        if not imported_streams:
            messagebox.showwarning(
                "Empty Profile",
                "The selected config file contains no stream entries.",
                parent=self,
            )
            return

        if self.stream_manager.active_count() > 0:
            proceed = messagebox.askyesno(
                "Import Config",
                "Importing will stop currently active streams and replace your cards. Continue?",
                parent=self,
            )
            if not proceed:
                return

        self._replace_all_cards(imported_streams)
        self._apply_view_preferences()
        messagebox.showinfo(
            "Import Complete",
            f"Loaded {len(imported_streams)} stream(s) from configuration.",
            parent=self,
        )

    def open_config_folder(self) -> None:
        """Open the folder containing streams_config.json in Windows Explorer."""
        config_dir = get_app_data_dir()
        try:
            if sys.platform == "win32":
                os.startfile(config_dir)  # type: ignore[attr-defined]
            else:
                subprocess.Popen(["xdg-open", config_dir])
        except Exception as exc:
            messagebox.showerror(
                "Open Folder Failed",
                f"Could not open '{config_dir}':\n{exc}",
                parent=self,
            )

    def set_all_previews_enabled(self, enabled: bool) -> None:
        """Turn video preview rendering ON or OFF across all stream cards."""
        for card in self.cards:
            card.video_player.set_preview_enabled(enabled)

    def mute_all_audio_monitors(self) -> None:
        """Mute speaker monitoring across all stream cards."""
        for card in self.cards:
            card.video_player.mute_monitor()

    def _apply_view_preferences(self) -> None:
        self.toggle_stats_bar(save=False)
        self.toggle_video_previews(save=False)

    def toggle_stats_bar(self, save: bool = True) -> None:
        """Show or hide the System Stats Bar in the top header."""
        visible = bool(self.show_stats_var.get())
        self.app_settings["show_stats_bar"] = visible
        if visible:
            self.monitor_frame.grid(row=0, column=2, padx=(8, 12), pady=10, sticky="e")
        else:
            self.monitor_frame.grid_remove()
        if save and not self._loading_initial:
            self._save_config()

    def toggle_video_previews(self, save: bool = True) -> None:
        """Show or hide the video preview & audio mixer dock on all cards."""
        visible = bool(self.show_previews_var.get())
        self.app_settings["show_video_previews"] = visible
        for card in self.cards:
            card.set_preview_visible(visible)
        if save and not self._loading_initial:
            self._save_config()

    def set_all_cards_expanded(self, expanded: bool) -> None:
        """Collapse or expand all stream cards cleanly."""
        for card in self.cards:
            card.set_expanded(expanded, notify=False)
        self._save_config()

    def _apply_player_settings_to_card(self, card: CollapsibleStreamCard) -> None:
        """Apply preview FPS, preview quality scale, and audio device settings to a card."""
        card.video_player.set_preview_fps(int(self.app_settings.get("preview_fps", 15)))
        card.video_player.set_preview_scale(
            str(self.app_settings.get("preview_quality", "Standard - 320x180"))
        )
        card.video_player.set_audio_settings(
            sample_rate=int(self.app_settings.get("audio_sample_rate", 44100)),
            monitor_device=str(
                self.app_settings.get("monitor_device", "Default System Output")
            ),
        )

    def _apply_global_settings(
        self, new_settings: dict[str, Any], save: bool = True
    ) -> None:
        """Apply settings from SettingsDialog across UI, video players, and StreamManager."""
        self.app_settings.update(new_settings)
        theme_mode = str(self.app_settings.get("theme_mode", "Dark")).lower()
        if theme_mode not in ("dark", "light", "system"):
            theme_mode = "dark"
        ctk.set_appearance_mode(theme_mode)
        apply_native_titlebar(self)
        accent_name = str(self.app_settings.get("accent_color", "Blue"))
        accent = get_accent_colors(accent_name)
        is_dark = is_dark_appearance()

        if hasattr(self, "add_stream_btn"):
            self.add_stream_btn.configure(
                fg_color=accent["primary"],
                hover_color=accent["primary_hover"],
            )
        self._set_active_nav(self._active_nav)
        self._refresh_ffmpeg_status_pill()
        self._refresh_mixer_theme(is_dark)
        if hasattr(self, "settings_view"):
            self.settings_view.apply_accent(accent_name)

        self.stream_manager.update_global_settings(self.app_settings)
        for card in self.cards:
            self._apply_player_settings_to_card(card)
            card.video_player.apply_theme(is_dark)
        self._update_footer_status()
        if save:
            save_app_settings(self.app_settings)

    def open_profiles_dialog(self) -> None:
        """Switch to the docked RTMP Profiles manager inside the main right panel."""
        self._switch_main_view("profiles")

    def check_ffmpeg_status_popup(self) -> None:
        """Verify and display bundled FFmpeg binary status."""
        self._refresh_ffmpeg_status_pill()
        try:
            path = get_ffmpeg_path()
            messagebox.showinfo(
                "FFmpeg Engine Status",
                f"Status: READY\n\nBundled binary found at:\n{path}",
                parent=self,
            )
        except FileNotFoundError as exc:
            messagebox.showwarning("FFmpeg Engine Status", str(exc), parent=self)

    # ------------------------------------------------------------------
    # Dashboard view mode + bulk actions
    # ------------------------------------------------------------------
    def _set_dashboard_mode(self, mode: str) -> None:
        mode = "List" if mode == "List" else "Grid"
        self._dashboard_mode = mode
        if self.dashboard_toolbar.view_switch.get() != mode:
            self.dashboard_toolbar.view_switch.set(mode)
        if self.app_settings.get("dashboard_view_mode") != mode:
            self.app_settings["dashboard_view_mode"] = mode
            save_app_settings(self.app_settings)
        self._show_dashboard_mode()

    def _show_dashboard_mode(self) -> None:
        if self._dashboard_mode == "List":
            self.stream_list_view.sync_cards(self.cards)
            self.stream_list_view._parent_frame.lift()
        else:
            self.stream_scroll_frame._parent_frame.lift()
            self.after_idle(self._refresh_dashboard_scrollregion)
        self._on_selection_changed()
        self._schedule_toolbar_align()

    def _align_dashboard_toolbar(self, attempt: int = 0) -> None:
        """Line the toolbar's left/right edges up with the cards (or list rows) below it."""
        self._toolbar_align_id = None
        if self._is_closing:
            return
        if not self._align_dashboard_toolbar_now() and attempt < 25:
            # Cards are not laid out yet (startup / just switched): measure again shortly.
            self._toolbar_align_id = self.after(
                200, lambda a=attempt + 1: self._align_dashboard_toolbar(a)
            )

    def _align_dashboard_toolbar_now(self) -> bool:
        try:
            if self._dashboard_mode == "List":
                items = list(self.stream_list_view._rows)
            else:
                items = [c for c in self.cards if c.winfo_ismapped()]
            if not items:
                return not self.cards
            self.update_idletasks()
            if any(w.winfo_width() <= 1 for w in items):
                return False
            base_l = self.dashboard_view.winfo_rootx()
            base_r = base_l + self.dashboard_view.winfo_width()
            left = min(w.winfo_rootx() for w in items) - base_l
            right = base_r - max(w.winfo_rootx() + w.winfo_width() for w in items)
            if left < 0 or right < 0 or left > 200 or right > 200:
                return False
            pad = (int(left), int(right))
            if getattr(self, "_toolbar_pad", None) != pad:
                self._toolbar_pad = pad
                # grid_configure is plain Tk (not DPI-scaled), so raw pixels are right here.
                self.dashboard_toolbar.grid_configure(padx=pad)
            return True
        except Exception:
            return False

    def _schedule_toolbar_align(self, _event: Any = None) -> None:
        if getattr(self, "_toolbar_align_id", None):
            try:
                self.after_cancel(self._toolbar_align_id)
            except tk.TclError:
                pass
        self._toolbar_align_id = self.after(60, self._align_dashboard_toolbar)

    def _open_card_from_list(self, card: CollapsibleStreamCard) -> None:
        self._scroll_to_card(card)

    def _selected_cards(self) -> list[CollapsibleStreamCard]:
        return [c for c in self.cards if bool(c.select_var.get())]

    def _on_selection_changed(self) -> None:
        if getattr(self, "dashboard_toolbar", None) is None:
            return
        self.dashboard_toolbar.update_selection(len(self._selected_cards()), len(self.cards))
        if self._dashboard_mode == "List":
            self.stream_list_view.refresh()

    def _select_all_cards(self, selected: bool) -> None:
        for card in self.cards:
            card.select_var.set(bool(selected))
        self._on_selection_changed()

    def _bulk_start_selected(self) -> None:
        cards = self._selected_cards()
        if not cards or not self._ensure_ffmpeg_available():
            return
        self._save_config()
        started = 0
        skipped: list[str] = []
        for card in cards:
            snapshot = self.stream_manager.get_stream_status(card.stream_id)
            if snapshot and snapshot["status"] != STATUS_OFFLINE:
                continue
            valid, reason = self._validate_card_for_streaming(card)
            if not valid:
                skipped.append(f"• {card.to_dict()['title']}: {reason}")
                continue
            try:
                self._start_worker_for_card(card)
                started += 1
            except Exception as exc:
                logger.exception("Failed to start stream '%s'", card.stream_id)
                skipped.append(f"• {card.to_dict()['title']}: {exc}")
        if skipped:
            messagebox.showwarning(
                "Some Streams Not Started",
                f"Started {started} stream(s). These were skipped:\n\n" + "\n".join(skipped[:12]),
                parent=self,
            )

    def _bulk_stop_selected(self) -> None:
        cards = [
            c for c in self._selected_cards()
            if (self.stream_manager.get_stream_status(c.stream_id) or {}).get("status", STATUS_OFFLINE)
            != STATUS_OFFLINE
        ]
        if not cards:
            return
        if self.app_settings.get("confirm_before_stop", False) and not messagebox.askyesno(
            "Stop Selected Streams", f"Stop {len(cards)} active stream(s)?", parent=self
        ):
            return
        for card in cards:
            self.stream_manager.stop_stream(card.stream_id)
            card.update_status(STATUS_OFFLINE, "00:00:00")
        self._update_footer_status()

    def _bulk_delete_selected(self) -> None:
        cards = self._selected_cards()
        if not cards:
            return
        names = "\n".join(f"• {c.to_dict()['title']}" for c in cards[:10])
        more = f"\n…and {len(cards) - 10} more" if len(cards) > 10 else ""
        if not messagebox.askyesno(
            "Delete Selected Streams",
            f"Delete {len(cards)} stream(s)? Live ones will be stopped.\n\n{names}{more}",
            parent=self,
        ):
            return
        for card in cards:
            self.stream_manager.remove_stream(card.stream_id)
            if card in self.cards:
                self.cards.remove(card)
            card.destroy()
        self._relayout_cards()
        if self._active_nav == "audio_mixer":
            self._rebuild_audio_mixer_strips()
        self._update_footer_status()
        self._sync_multiview()
        self._save_config()

    def _sync_multiview(self) -> None:
        if getattr(self, "stream_list_view", None) is not None:
            self.stream_list_view.sync_cards(self.cards)
            self._on_selection_changed()
        if hasattr(self, "docked_multiview") and self.docked_multiview.winfo_exists():
            self.docked_multiview.sync_cards(self.cards)
        if self.multiview_window is not None:
            try:
                if self.multiview_window.winfo_exists():
                    self.multiview_window.sync_cards(self.cards)
                    return
            except tk.TclError:
                pass
            self.multiview_window = None

    def _on_floating_multiview_closed(self) -> None:
        self.multiview_window = None
        if self._is_closing:
            return
        if self._active_nav == "multiview":
            self._switch_main_view("multiview")

    def dock_out_multiview(self) -> None:
        """Pop out the docked Multiview panel into its own floating window."""
        self.open_multiview_window()
        if self._active_nav == "multiview":
            self._switch_main_view("multiview")

    def dock_in_multiview(self) -> None:
        """Close the floating Multiview window and dock Multiview back inside main UI."""
        if self.multiview_window is not None:
            try:
                if self.multiview_window.winfo_exists():
                    self.multiview_window.close_window()
            except tk.TclError:
                pass
            self.multiview_window = None
        self._switch_main_view("multiview")

    def open_multiview_window(self) -> None:
        """Open or focus the floating popped-out broadcast Multiview window."""
        if self.multiview_window is not None:
            try:
                if self.multiview_window.winfo_exists():
                    self.multiview_window.sync_cards(self.cards)
                    self.multiview_window.lift()
                    self.multiview_window.focus_force()
                    return
            except tk.TclError:
                pass
            self.multiview_window = None

        self.multiview_window = MultiviewWindow(
            self,
            cards=self.cards,
            app_settings=self.app_settings,
            on_close_callback=self._on_floating_multiview_closed,
            on_dock_in_callback=self.dock_in_multiview,
            status_provider=self.stream_manager.get_stream_status,
        )

    def open_settings_dialog(self) -> None:
        """Switch to the docked 5-tab Settings panel inside the main right panel."""
        self._switch_main_view("settings")

    def show_quick_guide(self) -> None:
        """Show a popup guide explaining YouTube RTMP URLs, Stream Keys, and usage."""
        guide = ctk.CTkToplevel(self)
        guide.title("Quick User Guide - MultiStream Studio Pro")
        guide.geometry("560x430")
        guide.resizable(False, False)
        guide.configure(fg_color=THEME_BG)
        guide.transient(self)
        guide.grab_set()

        box = ctk.CTkTextbox(
            guide,
            fg_color=THEME_SURFACE,
            text_color=THEME_TEXT_PRIMARY,
            font=ctk.CTkFont(family="Segoe UI", size=13, weight="normal"),
            corner_radius=8,
            wrap="word",
        )
        box.pack(fill="both", expand=True, padx=16, pady=(16, 10))
        box.insert(
            "1.0",
            "MULTI-STREAM STUDIO PRO — QUICK USER GUIDE\n"
            "==========================================\n\n"
            "1. Finding Your YouTube RTMP URL & Stream Key:\n"
            "   • Open YouTube Studio (studio.youtube.com) and click Create -> Go Live.\n"
            "   • Under 'Stream settings', copy the Stream URL:\n"
            "     Default: rtmp://a.rtmp.youtube.com/live2\n"
            "   • Copy your unique Stream Key and paste it into the card's Stream Key box.\n"
            "   • Never share your Stream Key publicly.\n\n"
            "2. Adding & Configuring Streams:\n"
            "   • Click '+ Add Stream' to add up to 12+ simultaneous channels.\n"
            "   • Click 'Browse Video (.mp4)' to pick your video file.\n"
            "   • Set per-stream Output Resolution, FPS, and Bitrate (Min 2500 kbps).\n"
            "   • Use the 'Loop Video' toggle (Blue = ON, Red = OFF) for 24/7 streams.\n\n"
            "3. Audio Meter, Gain & Speaker Monitor:\n"
            "   • Watch the stereo L/R green-yellow-red VU bar to verify audio levels.\n"
            "   • Adjust the vertical Gain slider (-20 dB to +20 dB) per stream.\n"
            "     (0 dB uses zero-CPU stream copy; non-zero applies AAC audio gain.)\n"
            "   • Click 'Listen' to monitor one stream at a time through your speakers.\n\n"
            "4. Saving CPU for Many Streams:\n"
            "   • Use Edit -> Disable All Previews (or the Preview toggle) to pause\n"
            "     video preview rendering without interrupting live FFmpeg broadcasts.\n",
        )
        box.configure(state="disabled")

        ctk.CTkButton(
            guide,
            text="Close",
            width=110,
            font=ctk.CTkFont(family="Segoe UI", size=14, weight="bold"),
            fg_color="#2563EB",
            hover_color="#1D4ED8",
            command=guide.destroy,
        ).pack(pady=(0, 14))

    def check_for_updates(self) -> None:
        """Display the current app version and update status."""
        messagebox.showinfo(
            "Check for Updates",
            f"MultiStream Studio Pro ({APP_VERSION})\n\n"
            "Find updates at github.com/framlitlabs/multistream-studio/releases",
            parent=self,
        )

    def show_about_dialog(self) -> None:
        """Show application details and bundled engine overview."""
        messagebox.showinfo(
            "About MultiStream Studio Pro",
            f"{APP_TITLE} {APP_VERSION}\n\n"
            "Portable Windows multi-RTMP live broadcast manager.\n"
            "Built with CustomTkinter, bundled FFmpeg, OpenCV, psutil, and sounddevice.\n\n"
            f"Config Location:\n{get_app_data_dir()}",
            parent=self,
        )

    def _update_system_monitor(self) -> None:
        """Refresh single-line CPU, RAM, upload bandwidth, and clock every second."""
        if self._is_closing:
            return

        try:
            cpu_pct = psutil.cpu_percent(interval=None)
            ram_pct = psutil.virtual_memory().percent

            now_mono = time.monotonic()
            net_io = psutil.net_io_counters()
            if net_io is not None:
                elapsed = max(0.001, now_mono - self._prev_net_time)
                bytes_delta = max(0, net_io.bytes_sent - self._prev_bytes_sent)
                upload_str = format_upload_speed(bytes_delta / elapsed)
                self._prev_bytes_sent = net_io.bytes_sent
                self._prev_net_time = now_mono
            else:
                upload_str = "UP: 0.0 KB/s"

            now_str = datetime.now().strftime("%a, %b %d, %Y  %I:%M:%S %p")
            self.cpu_stat_label.configure(text=f"CPU: {cpu_pct:.0f}%")
            self.ram_stat_label.configure(text=f"RAM: {ram_pct:.0f}%")
            self.up_stat_label.configure(text=upload_str)
            self.clock_stat_label.configure(text=now_str)
        except Exception:
            logger.exception("Failed to read system metrics")

        if not self._is_closing:
            try:
                self._monitor_after_id = self.after(
                    SYSTEM_MONITOR_INTERVAL_MS, self._update_system_monitor
                )
            except tk.TclError:
                self._monitor_after_id = None

    def _poll_stream_statuses(self) -> None:
        """Sync each card's status badge and live timer on the UI thread."""
        if self._is_closing:
            return

        snapshots = self.stream_manager.get_all_statuses()
        for card in self.cards:
            snap = snapshots.get(card.stream_id)
            if snap is not None:
                card.update_status(snap["status"])
            else:
                card.update_status(STATUS_OFFLINE)
        self._update_footer_status()
        if self._active_nav == "dashboard" and self._dashboard_mode == "List":
            self.stream_list_view.refresh()

        if not self._is_closing:
            try:
                self._status_after_id = self.after(
                    STATUS_POLL_INTERVAL_MS, self._poll_stream_statuses
                )
            except tk.TclError:
                self._status_after_id = None

    def on_close(self) -> None:
        """Stop all previews and FFmpeg streams, save config, and exit cleanly."""
        if self._is_closing:
            return

        active_workers = self.stream_manager.active_count()
        live_cards = sum(
            1 for c in self.cards if c.current_status != STATUS_OFFLINE
        )
        live_total = max(active_workers, live_cards)
        if live_total > 0:
            proceed = messagebox.askyesno(
                "Live Stream Running — Confirm Exit",
                f"{live_total} stream(s) are currently LIVE.\n\n"
                "Do you want to stop all live streams and close MultiStream Studio Pro?",
                icon="warning",
                parent=self,
            )
            if not proceed:
                return

        self._is_closing = True
        self._cancel_mixer_refresh()
        self._close_active_popup()

        for after_id in (self._monitor_after_id, self._status_after_id, self._relayout_after_id):
            if after_id is not None:
                try:
                    self.after_cancel(after_id)
                except tk.TclError:
                    pass
        self._monitor_after_id = None
        self._status_after_id = None

        # Destroy docked Multiview panel + close floating Multiview window if open
        if hasattr(self, "docked_multiview"):
            try:
                self.docked_multiview.destroy()
            except Exception:
                logger.exception("Error stopping docked Multiview panel")

        if self.multiview_window is not None:
            try:
                self.multiview_window.close_window()
            except Exception:
                logger.exception("Error closing Multiview window")
            self.multiview_window = None

        # Stop all MiniVideoPlayer threads and release OpenCV captures.
        for card in list(self.cards):
            try:
                card.video_player.destroy()
            except Exception:
                logger.exception("Error stopping video preview for '%s'", card.stream_id)

        # Force-kill all FFmpeg child processes so no orphans remain.
        try:
            self.stream_manager.stop_all_streams()
        except Exception:
            logger.exception("Error stopping streams during shutdown")

        # Save latest configuration before closing.
        self._save_config()
        self.destroy()


def main() -> None:
    app = MultiStreamApp()
    app.mainloop()


if __name__ == "__main__":
    main()
