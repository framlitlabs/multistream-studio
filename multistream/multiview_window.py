"""Broadcast-style Multiview for MultiStream Studio Pro.

Layout (inspired by hardware switcher multiviews, adapted to this app where every
stream is an independent RTMP output rather than a Preview/Program bus):

    +----------------------------------+-------------------+
    |                                  |  ON AIR status    |
    |        FOCUS monitor             |  upload / cpu     |
    |   (click any tile to focus it)   |  focused stream   |
    |                                  |  details          |
    +--------+--------+--------+-------+-------------------+
    | tile 1 | tile 2 | tile 3 | ...   |  audio levels     |
    +--------+--------+--------+-------+-------------------+

Everything visual is drawn on ``tk.Canvas`` items that are created once and only
moved/re-coloured on refresh, so tiles never change their requested size (no layout
jitter) and video frames are pasted into a reused ``PhotoImage`` (no flicker).
"""

import logging
import math
import os
import threading
import time
import tkinter as tk
from datetime import datetime
from typing import Any, Callable
from urllib.parse import urlparse

import customtkinter as ctk
import cv2
import psutil
from PIL import Image, ImageTk

from .stream_card import CollapsibleStreamCard
from .stream_engine import STATUS_LIVE, STATUS_OFFLINE, STATUS_RECONNECTING
from .video_preview import MAX_DB, MIN_DB

logger = logging.getLogger(__name__)

MULTIVIEW_REFRESH_MS = 66  # ~15 FPS video refresh
INFO_EVERY_N_TICKS = 4  # side panel / clock refresh at ~4 Hz
SIDE_COLUMN_WIDTH = 270

# Broadcast palette (Multiview is always dark, like a real monitor wall).
MV_BG = "#07080B"
MV_PANEL = "#0E1016"
MV_PANEL_2 = "#13161E"
MV_SCREEN = "#0A0C10"
MV_LINE = "#1E222C"
MV_TEXT = "#E7E9EE"
MV_MUTED = "#8A92A3"
MV_DIM = "#4E5565"
MV_RED = "#EF4444"
MV_RED_DEEP = "#DC2626"
MV_AMBER = "#F59E0B"
MV_BLUE = "#3B82F6"
MV_GREEN = "#22C55E"
MV_YELLOW = "#EAB308"
MV_CHIP = "#0B0D12"
MV_TROUGH = "#171A22"

FONT_UI = "Segoe UI"
FONT_UI_SEMI = "Segoe UI Semibold"
FONT_MONO = "Consolas"

FONT_SCALE = 1.0
LAYOUT_SCALE = 1.0  # pixel spacing = 96-dpi design value * LAYOUT_SCALE


def _fs(size: int) -> int:
    """Scale a point size so canvas text matches CustomTkinter's widget scaling."""
    return max(6, int(round(size * FONT_SCALE)))


_YELLOW_T = (-20.0 - MIN_DB) / (MAX_DB - MIN_DB)
_RED_T = (-9.0 - MIN_DB) / (MAX_DB - MIN_DB)


def _rr_points(x0: float, y0: float, x1: float, y1: float, r: float) -> list[float]:
    """Points for a smoothed polygon that renders as a rounded rectangle."""
    r = max(0.0, min(r, (x1 - x0) / 2, (y1 - y0) / 2))
    return [
        x0 + r, y0, x1 - r, y0, x1, y0, x1, y0 + r,
        x1, y1 - r, x1, y1, x1 - r, y1, x0 + r, y1,
        x0, y1, x0, y1 - r, x0, y0 + r, x0, y0,
    ]


def _norm_db(db_val: float) -> float:
    return max(0.0, min(1.0, (db_val - MIN_DB) / (MAX_DB - MIN_DB)))


def _destination_name(rtmp_url: str) -> str:
    """Friendly platform name from an RTMP ingest URL."""
    host = (urlparse(rtmp_url or "").hostname or "").lower()
    for key, name in (
        ("youtube", "YouTube"),
        ("facebook", "Facebook"),
        ("fbcdn", "Facebook"),
        ("twitch", "Twitch"),
        ("kick", "Kick"),
        ("instagram", "Instagram"),
        ("tiktok", "TikTok"),
        ("restream", "Restream"),
    ):
        if key in host:
            return name
    return host or "—"


def _truncate(text: str, max_chars: int) -> str:
    text = text or ""
    return text if len(text) <= max_chars else text[: max(1, max_chars - 1)] + "…"


class _TileVideoMixin:
    """Shared lightweight fallback capture when a card's own preview is disabled."""

    def _init_fallback_state(self, name_suffix: str) -> None:
        self._fb_suffix = name_suffix
        self._fb_lock = threading.Lock()
        self._fb_stop_event = threading.Event()
        self._fb_thread: threading.Thread | None = None
        self._fb_video_path: str = ""
        self._fb_image: Image.Image | None = None

    def _get_card_frame(self, card: CollapsibleStreamCard | None) -> Image.Image | None:
        if card is None:
            self._stop_fallback_reader()
            return None

        pil_frame = card.video_player.get_latest_pil_frame()
        if pil_frame is not None:
            self._stop_fallback_reader()
            return pil_frame

        if card.video_path and os.path.isfile(card.video_path):
            self._ensure_fallback_reader(card.video_path)
            with self._fb_lock:
                return self._fb_image

        self._stop_fallback_reader()
        return None

    def _ensure_fallback_reader(self, video_path: str) -> None:
        if self._fb_video_path == video_path and (
            self._fb_thread is not None and self._fb_thread.is_alive()
        ):
            return
        self._stop_fallback_reader()
        self._fb_video_path = video_path
        if not video_path or not os.path.isfile(video_path):
            return

        self._fb_stop_event.clear()
        self._fb_thread = threading.Thread(
            target=self._fallback_loop,
            args=(video_path,),
            name=f"MultiviewReader-{self._fb_suffix}",
            daemon=True,
        )
        self._fb_thread.start()

    def _stop_fallback_reader(self) -> None:
        self._fb_stop_event.set()
        thread = self._fb_thread
        self._fb_thread = None
        self._fb_video_path = ""
        if (
            thread is not None
            and thread.is_alive()
            and thread is not threading.current_thread()
        ):
            thread.join(timeout=0.35)
        with self._fb_lock:
            self._fb_image = None

    def _fallback_loop(self, video_path: str) -> None:
        cap = cv2.VideoCapture(video_path)
        if not cap.isOpened():
            cap.release()
            return
        try:
            interval = 1.0 / 10.0
            while not self._fb_stop_event.is_set():
                t0 = time.monotonic()
                ret, frame = cap.read()
                if not ret:
                    cap.set(cv2.CAP_PROP_POS_FRAMES, 0)
                    ret, frame = cap.read()
                    if not ret:
                        if self._fb_stop_event.wait(0.25):
                            break
                        continue
                resized = cv2.resize(frame, (640, 360), interpolation=cv2.INTER_AREA)
                rgb = cv2.cvtColor(resized, cv2.COLOR_BGR2RGB)
                pil = Image.fromarray(rgb)
                with self._fb_lock:
                    self._fb_image = pil
                sleep_s = max(0.01, interval - (time.monotonic() - t0))
                if self._fb_stop_event.wait(sleep_s):
                    break
        except Exception:
            logger.exception("Multiview fallback reader error for %s", video_path)
        finally:
            cap.release()


class MonitorCanvas(tk.Canvas, _TileVideoMixin):
    """One 16:9 monitor: video, tally border, status/time/title chips and a stereo VU."""

    def __init__(
        self,
        master: Any,
        *,
        big: bool = False,
        on_click: Callable[[], None] | None = None,
    ) -> None:
        super().__init__(
            master,
            bg=MV_BG,
            width=1,
            height=1,
            highlightthickness=0,
            bd=0,
            cursor="hand2" if on_click is not None else "",
        )
        self._init_fallback_state("focus" if big else "tile")
        self._big = big
        self._cw = 1
        self._ch = 1
        self._photo: ImageTk.PhotoImage | None = None
        self._photo_size: tuple[int, int] | None = None
        self._last_frame: Image.Image | None = None
        self._destroyed = False

        self._screen_id = self.create_rectangle(0, 0, 0, 0, fill=MV_SCREEN, width=0)
        self._img_id = self.create_image(0, 0, anchor="nw", state="hidden")
        self._msg_id = self.create_text(
            0, 0, text="NO SIGNAL", fill=MV_DIM, font=(FONT_UI_SEMI, _fs(14 if big else 10))
        )
        self._border_id = self.create_rectangle(0, 0, 0, 0, outline=MV_LINE, width=1)

        pts = _rr_points(0, 0, 1, 1, 1)
        self._status_bg = self.create_polygon(pts, smooth=True, fill=MV_CHIP, outline="")
        self._status_txt = self.create_text(0, 0, text="", anchor="nw", fill=MV_TEXT)
        self._time_bg = self.create_polygon(pts, smooth=True, fill=MV_CHIP, outline="")
        self._time_txt = self.create_text(0, 0, text="", anchor="ne", fill=MV_TEXT)
        self._title_bg = self.create_polygon(pts, smooth=True, fill=MV_CHIP, outline="")
        self._title_txt = self.create_text(0, 0, text="", anchor="sw", fill=MV_TEXT)
        self._idx_bg = self.create_polygon(pts, smooth=True, fill=MV_PANEL_2, outline="")
        self._idx_txt = self.create_text(0, 0, text="", anchor="sw", fill=MV_TEXT)

        self._vu_items: list[int] = []
        for _ in range(2):
            self._vu_items.append(self.create_rectangle(0, 0, 0, 0, fill=MV_TROUGH, width=0))
        for color in (MV_GREEN, MV_YELLOW, MV_RED) * 2:
            self._vu_items.append(self.create_rectangle(0, 0, 0, 0, fill=color, width=0))

        self.bind("<Configure>", self._on_configure)
        if on_click is not None:
            self.bind("<Button-1>", lambda _e: on_click())

    def _on_configure(self, event: tk.Event) -> None:
        self._cw = max(1, int(event.width))
        self._ch = max(1, int(event.height))
        self._last_frame = None  # force a re-scale on next refresh

    def _chip(
        self,
        bg_id: int,
        txt_id: int,
        x: float,
        y: float,
        anchor: str,
        text: str,
        fg: str,
        bg: str,
        font: tuple[Any, ...],
        padx: int,
        pady: int,
    ) -> tuple[float, float, float, float]:
        dx = padx if "w" in anchor else -padx
        dy = pady if "n" in anchor else -pady
        self.itemconfigure(txt_id, text=text, fill=fg, font=font, anchor=anchor, state="normal")
        self.coords(txt_id, x + dx, y + dy)
        bx0, by0, bx1, by1 = self.bbox(txt_id) or (x, y, x, y)
        box = (bx0 - padx, by0 - pady, bx1 + padx, by1 + pady)
        self.coords(bg_id, *_rr_points(*box, 6))
        self.itemconfigure(bg_id, fill=bg, state="normal")
        self.tag_raise(bg_id)
        self.tag_raise(txt_id)
        return box

    def _hide(self, *item_ids: int) -> None:
        for item_id in item_ids:
            self.itemconfigure(item_id, state="hidden")

    def refresh(
        self,
        card: CollapsibleStreamCard | None,
        *,
        index: int | None = None,
        focused: bool = False,
        empty_text: str = "NO SIGNAL",
    ) -> None:
        if self._destroyed:
            return
        w, h = self._cw, self._ch
        if w < 20 or h < 20:
            return

        inset = 2
        aw, ah = w - 2 * inset, h - 2 * inset
        vw = int(min(aw, ah * 16 / 9))
        vh = int(vw * 9 / 16)
        x0 = (w - vw) // 2
        y0 = (h - vh) // 2
        x1, y1 = x0 + vw, y0 + vh
        compact = vh < 150 * LAYOUT_SCALE

        self.coords(self._screen_id, x0, y0, x1, y1)

        # --- Video -------------------------------------------------------
        frame = self._get_card_frame(card)
        if frame is not None and vw > 8 and vh > 8:
            if frame is not self._last_frame or self._photo_size != (vw, vh):
                resample = getattr(Image, "Resampling", Image).BILINEAR
                display = frame if frame.size == (vw, vh) else frame.resize((vw, vh), resample)
                if self._photo is not None and self._photo_size == (vw, vh):
                    self._photo.paste(display)
                else:
                    self._photo = ImageTk.PhotoImage(display)
                    self._photo_size = (vw, vh)
                    self.itemconfigure(self._img_id, image=self._photo)
                self._last_frame = frame
            self.coords(self._img_id, x0, y0)
            self.itemconfigure(self._img_id, state="normal")
            self.itemconfigure(self._msg_id, state="hidden")
        else:
            self._last_frame = None
            self.itemconfigure(self._img_id, state="hidden")
            if card is None:
                msg = empty_text
            elif not card.video_path:
                msg = "NO VIDEO SELECTED"
            else:
                msg = "LOADING…"
            self.itemconfigure(
                self._msg_id,
                text=msg,
                state="normal",
                font=(FONT_UI_SEMI, _fs(14 if self._big else (9 if compact else 10))),
            )
            self.coords(self._msg_id, (x0 + x1) / 2, (y0 + y1) / 2)

        # --- Tally border --------------------------------------------------
        status = card.current_status if card is not None else STATUS_OFFLINE
        if card is not None and status == STATUS_LIVE:
            border, bw = MV_RED, 3
        elif card is not None and status == STATUS_RECONNECTING:
            border, bw = MV_AMBER, 3
        elif focused:
            border, bw = MV_BLUE, 2
        else:
            border, bw = MV_LINE, 1
        half = bw / 2
        self.coords(self._border_id, x0 - half, y0 - half, x1 + half, y1 + half)
        self.itemconfigure(self._border_id, outline=border, width=bw)

        if card is None:
            self._hide(
                self._status_bg, self._status_txt, self._time_bg, self._time_txt,
                self._title_bg, self._title_txt, self._idx_bg, self._idx_txt,
                *self._vu_items,
            )
            return

        chip_font = (FONT_UI_SEMI, _fs(11 if self._big else (8 if compact else 9)))
        mono_font = (FONT_MONO, _fs(12 if self._big else (8 if compact else 9)))
        title_font = (FONT_UI_SEMI, _fs(13 if self._big else (8 if compact else 10)))
        ls = LAYOUT_SCALE
        pad = int((12 if self._big else (5 if compact else 7)) * ls)
        cpx, cpy = (10, 4) if self._big else ((5, 1) if compact else (7, 2))
        cpx, cpy = int(cpx * ls), int(cpy * ls)

        # Status chip (top-left)
        if status == STATUS_LIVE:
            s_text, s_fg, s_bg = "● LIVE", "#FFFFFF", MV_RED_DEEP
        elif status == STATUS_RECONNECTING:
            s_text, s_fg, s_bg = "● RECONNECTING", "#111111", MV_AMBER
        else:
            s_text, s_fg, s_bg = "● OFFLINE", MV_MUTED, MV_CHIP
        self._chip(self._status_bg, self._status_txt, x0 + pad, y0 + pad, "nw",
                   s_text, s_fg, s_bg, chip_font, cpx, cpy)

        # Uptime chip (top-right)
        uptime = card.get_uptime_str()
        t_fg = "#FFFFFF" if status == STATUS_LIVE else MV_MUTED
        self._chip(self._time_bg, self._time_txt, x1 - pad, y0 + pad, "ne",
                   uptime, t_fg, MV_CHIP, mono_font, cpx, cpy)

        # Index badge + title (bottom-left)
        title = card.title_var.get().strip() or "Untitled Stream"
        max_chars = max(8, int(vw / ((9 if self._big else 6.5) * LAYOUT_SCALE)))
        if index is not None:
            ibox = self._chip(self._idx_bg, self._idx_txt, x0 + pad, y1 - pad, "sw",
                              str(index), "#FFFFFF" if focused else MV_TEXT,
                              MV_BLUE if focused else MV_PANEL_2, chip_font, cpx, cpy)
            tx = ibox[2] + 4
        else:
            self._hide(self._idx_bg, self._idx_txt)
            tx = x0 + pad
        self._chip(self._title_bg, self._title_txt, tx, y1 - pad, "sw",
                   _truncate(title, max_chars), MV_TEXT, MV_CHIP, title_font, cpx, cpy)

        # Stereo VU (right edge, inside the picture)
        if vh >= 90:
            l_db, r_db, _, _ = card.video_player.get_stereo_audio_levels()
            bar_w = int((11 if self._big else 7) * LAYOUT_SCALE)
            gap = int(3 * LAYOUT_SCALE)
            top = y0 + pad + int((34 if self._big else 22) * LAYOUT_SCALE)
            bot = y1 - pad - int((34 if self._big else 22) * LAYOUT_SCALE)
            usable = max(10, bot - top)
            right = x1 - pad
            for ch, db_val in enumerate((l_db, r_db)):
                bx1 = right - (1 - ch) * (bar_w + gap)
                bx0 = bx1 - bar_w
                trough = self._vu_items[ch]
                self.coords(trough, bx0, top, bx1, bot)
                self.itemconfigure(trough, state="normal")
                n = _norm_db(db_val)
                g, yl, rd = self._vu_items[2 + ch * 3: 5 + ch * 3]
                yv = lambda t: bot - t * usable  # noqa: E731
                self.coords(g, bx0, yv(min(n, _YELLOW_T)), bx1, bot)
                self.coords(yl, bx0, yv(min(n, _RED_T)), bx1, yv(_YELLOW_T))
                self.coords(rd, bx0, yv(n), bx1, yv(_RED_T))
                self.itemconfigure(g, state="normal" if n > 0 else "hidden")
                self.itemconfigure(yl, state="normal" if n > _YELLOW_T else "hidden")
                self.itemconfigure(rd, state="normal" if n > _RED_T else "hidden")
            for item_id in self._vu_items:
                self.tag_raise(item_id)
        else:
            self._hide(*self._vu_items)

    def destroy(self) -> None:
        self._destroyed = True
        self._stop_fallback_reader()
        self._photo = None
        super().destroy()


class MultiviewPanel(ctk.CTkFrame):
    """Reusable broadcast Multiview panel (docked inside the main UI or popped out)."""

    def __init__(
        self,
        master: Any,
        cards: list[CollapsibleStreamCard],
        app_settings: dict[str, Any] | None = None,
        on_dock_out: Callable[[], None] | None = None,
        on_dock_in: Callable[[], None] | None = None,
        on_toggle_fullscreen: Callable[[], None] | None = None,
        status_provider: Callable[[str], dict[str, Any] | None] | None = None,
    ) -> None:
        super().__init__(master, fg_color=MV_BG, corner_radius=0)
        global FONT_SCALE, LAYOUT_SCALE
        # Tk canvas fonts already follow the monitor DPI; match CustomTkinter's extra
        # user scaling and keep spacing proportional to the text size.
        try:
            user_scale = float(ctk.ScalingTracker.get_widget_scaling(self))
        except Exception:
            user_scale = 1.0
        FONT_SCALE = 1.15 * user_scale
        LAYOUT_SCALE = FONT_SCALE * 1.05

        self._cards: list[CollapsibleStreamCard] = list(cards)
        self._app_settings: dict[str, Any] = app_settings if app_settings is not None else {}
        self._tiles: list[MonitorCanvas] = []
        self._tile_cards: list[CollapsibleStreamCard] = []
        self._on_dock_out = on_dock_out
        self._on_dock_in = on_dock_in
        self._on_toggle_fullscreen = on_toggle_fullscreen
        self._status_provider = status_provider
        self._is_paused = False
        self._is_closing = False
        self._refresh_after_id: str | None = None
        self._tick = 0
        self._focus_card: CollapsibleStreamCard | None = self._cards[0] if self._cards else None
        self._user_focused = False

        net_io = psutil.net_io_counters()
        self._prev_bytes_sent = net_io.bytes_sent if net_io is not None else 0
        self._prev_net_time = time.monotonic()
        self._cached_mbps = 0.0
        psutil.cpu_percent(interval=None)
        self._cached_cpu = 0.0

        self._build_header()
        self._build_body()
        self.sync_cards(self._cards)
        self._schedule_refresh()

    # ------------------------------------------------------------------ build
    def _build_header(self) -> None:
        self.header = tk.Frame(self, bg=MV_PANEL, height=int(50 * LAYOUT_SCALE), bd=0, highlightthickness=0)
        self.header.pack(fill="x", side="top")
        self.header.pack_propagate(False)
        tk.Frame(self, bg=MV_LINE, height=1).pack(fill="x", side="top")

        left = tk.Frame(self.header, bg=MV_PANEL)
        left.pack(side="left", padx=(16, 8), fill="y")
        self.header_dot = tk.Label(left, text="●", bg=MV_PANEL, fg=MV_DIM, font=(FONT_UI, _fs(12)))
        self.header_dot.pack(side="left", padx=(0, 6))
        tk.Label(
            left, text="MULTIVIEW", bg=MV_PANEL, fg=MV_TEXT, font=(FONT_UI_SEMI, _fs(12))
        ).pack(side="left")
        tk.Label(
            left,
            text="   Click a tile to focus it",
            bg=MV_PANEL,
            fg=MV_MUTED,
            font=(FONT_UI, _fs(10)),
        ).pack(side="left")

        right = tk.Frame(self.header, bg=MV_PANEL)
        right.pack(side="right", padx=(8, 12))

        btn_kw = dict(
            height=30,
            corner_radius=8,
            fg_color="#1A1D26",
            hover_color="#262B37",
            text_color=MV_TEXT,
            border_width=0,
            bg_color=MV_PANEL,
            font=ctk.CTkFont(family=FONT_UI, size=12, weight="bold"),
        )
        if self._on_dock_out is not None:
            self.dock_out_btn = ctk.CTkButton(
                right, text="⤢  Pop Out", width=104, command=self._on_dock_out, **btn_kw
            )
            self.dock_out_btn.pack(side="right")
        if self._on_toggle_fullscreen is not None:
            self.fullscreen_btn = ctk.CTkButton(
                right, text="Fullscreen (F11)", width=136,
                command=self._on_toggle_fullscreen, **btn_kw
            )
            self.fullscreen_btn.pack(side="right", padx=(8, 0))
        if self._on_dock_in is not None:
            self.dock_in_btn = ctk.CTkButton(
                right, text="↙  Dock Back In", width=130, command=self._on_dock_in, **btn_kw
            )
            self.dock_in_btn.pack(side="right", padx=(8, 0))

        self.clock_label = tk.Label(
            right, text="--:--:--", bg=MV_PANEL, fg=MV_TEXT, font=(FONT_MONO, _fs(13))
        )
        self.clock_label.pack(side="right", padx=(0, 16))

    def _build_body(self) -> None:
        self.body = tk.Frame(self, bg=MV_BG)
        self.body.pack(fill="both", expand=True, padx=8, pady=8)
        self.body.grid_columnconfigure(0, weight=1)
        side_w = int(SIDE_COLUMN_WIDTH * LAYOUT_SCALE)
        self.body.grid_columnconfigure(1, weight=0, minsize=side_w)
        # Row 1 (tiles) takes exactly the height of two 16:9 tile rows; the focus
        # monitor gets everything else.
        self.body.grid_rowconfigure(0, weight=1)
        self.body.grid_rowconfigure(1, weight=0)

        self.focus_monitor = MonitorCanvas(self.body, big=True)
        self.focus_monitor.grid(row=0, column=0, sticky="nsew", padx=(0, 8), pady=(0, 8))

        self.side_canvas = tk.Canvas(
            self.body, bg=MV_PANEL, width=side_w, height=1,
            highlightthickness=1, highlightbackground=MV_LINE, bd=0,
        )
        self.side_canvas.grid(row=0, column=1, sticky="nsew", pady=(0, 8))

        sb_kw = dict(
            fg_color=MV_BG,
            button_color="#2A2F3B",
            button_hover_color="#3B4252",
            corner_radius=6,
        )

        # Tiles: at most two rows are visible; more rows scroll vertically.
        self.tiles_area = tk.Frame(self.body, bg=MV_BG)
        self.tiles_area.grid(row=1, column=0, sticky="nsew", padx=(0, 8))
        self.tiles_area.grid_rowconfigure(0, weight=1)
        self.tiles_area.grid_columnconfigure(0, weight=1)
        self.tiles_canvas = tk.Canvas(
            self.tiles_area, bg=MV_BG, width=1, height=1, highlightthickness=0, bd=0
        )
        self.tiles_canvas.grid(row=0, column=0, sticky="nsew")
        self.tiles_scroll = ctk.CTkScrollbar(
            self.tiles_area, orientation="vertical", command=self.tiles_canvas.yview,
            width=int(8 * LAYOUT_SCALE), **sb_kw,
        )
        self.tiles_canvas.configure(yscrollcommand=self.tiles_scroll.set)
        self.tiles_canvas.bind("<Configure>", lambda _e: self._layout_tiles())
        self.body.bind("<Configure>", lambda _e: self._layout_tiles(), add="+")
        self._bind_wheel(self.tiles_canvas, self._on_tiles_wheel)
        self._tile_windows: list[int] = []
        self._tile_cols = 1
        self._tile_rows = 0
        self._tile_row_h = 1.0
        self._empty_label: tk.Label | None = None

        # Audio: columns beyond the panel width scroll horizontally.
        self.audio_frame = tk.Frame(
            self.body, bg=MV_PANEL, highlightthickness=1, highlightbackground=MV_LINE, bd=0
        )
        self.audio_frame.grid(row=1, column=1, sticky="nsew")
        self.audio_canvas = tk.Canvas(
            self.audio_frame, bg=MV_PANEL, width=side_w, height=1, highlightthickness=0, bd=0
        )
        self.audio_canvas.pack(side="top", fill="both", expand=True)
        self.audio_scroll = ctk.CTkScrollbar(
            self.audio_frame, orientation="horizontal", command=self._on_audio_scroll,
            height=int(8 * LAYOUT_SCALE), **{**sb_kw, "fg_color": MV_PANEL},
        )
        self._audio_offset = 0
        self._audio_visible = 1
        self._audio_scroll_shown = False
        self._bind_wheel(self.audio_canvas, self._on_audio_wheel)

    # ------------------------------------------------------------ scrolling
    @staticmethod
    def _bind_wheel(widget: tk.Misc, handler: Callable[[int], None]) -> None:
        def _on_wheel(event: tk.Event) -> str:
            step = -1 if getattr(event, "delta", 0) > 0 else 1
            handler(step)
            return "break"

        widget.bind("<MouseWheel>", _on_wheel, add="+")

    def _on_tiles_wheel(self, step: int) -> None:
        if self._tile_rows > 2:
            self.tiles_canvas.yview_scroll(step, "units")

    def _layout_tiles(self) -> None:
        """Size every tile to 1/cols of the width and 1/2 of the visible height."""
        c = self.tiles_canvas
        if self._is_closing or not c.winfo_exists():
            return
        count = len(self._tiles)
        rows = self._tile_rows
        need_scroll = rows > 2
        if need_scroll and not self.tiles_scroll.winfo_ismapped():
            self.tiles_scroll.grid(row=0, column=1, sticky="ns", padx=(6, 0))
        elif not need_scroll and self.tiles_scroll.winfo_ismapped():
            self.tiles_scroll.grid_remove()

        w = max(1, c.winfo_width())
        h = max(1, c.winfo_height())
        if self._empty_label is not None:
            c.coords(self._empty_label, w / 2, h / 2)
        if count == 0:
            if int(c.cget("height")) != int(120 * LAYOUT_SCALE):
                c.configure(height=int(120 * LAYOUT_SCALE))
            c.configure(scrollregion=(0, 0, w, h))
            return

        gap = int(6 * LAYOUT_SCALE)
        cols = self._tile_cols
        visible_rows = max(1, min(rows, 2))
        # Every tile is exactly 16:9: take the largest 16:9 box that fits both the
        # column width and 1/visible_rows of the height, then centre the grid.
        max_w = (w - gap * (cols - 1)) / cols
        body_h = max(200, self.body.winfo_height())
        max_h = (body_h * 0.42 - gap * (visible_rows - 1)) / visible_rows
        tile_w = max(32.0, min(max_w, max_h * 16 / 9))
        tile_h = tile_w * 9 / 16
        wanted_h = int(round(visible_rows * tile_h + gap * (visible_rows - 1)))
        if abs(int(c.cget("height")) - wanted_h) > 1:
            c.configure(height=wanted_h)
        grid_w = cols * tile_w + (cols - 1) * gap
        x_off = max(0.0, (w - grid_w) / 2)
        self._tile_row_h = tile_h + gap
        row_h = tile_h
        for idx, item in enumerate(self._tile_windows):
            r, col = divmod(idx, cols)
            c.coords(item, x_off + col * (tile_w + gap), r * (tile_h + gap))
            c.itemconfigure(item, width=int(tile_w), height=int(tile_h))
        total_h = rows * row_h + (rows - 1) * gap
        c.configure(
            scrollregion=(0, 0, w, max(wanted_h, total_h)),
            yscrollincrement=int(row_h + gap),
        )

    def _visible_tile_range(self) -> range:
        if self._tile_rows <= 2:
            return range(len(self._tiles))
        top = self.tiles_canvas.canvasy(0)
        bottom = top + self.tiles_canvas.winfo_height()
        first_row = max(0, int(top // self._tile_row_h))
        last_row = int(bottom // self._tile_row_h)
        cols = self._tile_cols
        return range(first_row * cols, min(len(self._tiles), (last_row + 1) * cols))

    def _on_audio_wheel(self, step: int) -> None:
        self._set_audio_offset(self._audio_offset + step)

    def _on_audio_scroll(self, action: str, *args: Any) -> None:
        total = len(self._cards)
        if action == "moveto" and args:
            self._set_audio_offset(int(round(float(args[0]) * total)))
        elif action == "scroll" and args:
            amount = int(args[0])
            if len(args) > 1 and args[1] == "pages":
                amount *= self._audio_visible
            self._set_audio_offset(self._audio_offset + amount)

    def _set_audio_offset(self, offset: int) -> None:
        max_offset = max(0, len(self._cards) - self._audio_visible)
        offset = max(0, min(max_offset, offset))
        if offset != self._audio_offset:
            self._audio_offset = offset
            self._draw_mixer_bank()

    # ------------------------------------------------------------------ cards
    def _set_focus(self, card: CollapsibleStreamCard) -> None:
        self._focus_card = card
        self._user_focused = True
        self._draw_side_panel()

    def focus_index(self, idx: int) -> None:
        if 0 <= idx < len(self._cards):
            self._set_focus(self._cards[idx])

    def sync_cards(self, cards: list[CollapsibleStreamCard]) -> None:
        """Rebuild the tile grid only when the set of streams actually changed."""
        self._cards = list(cards)
        if self._focus_card not in self._cards:
            self._focus_card = self._cards[0] if self._cards else None
            self._user_focused = False
        if [id(c) for c in self._cards] != [id(c) for c in self._tile_cards]:
            self._rebuild_tiles()

    def _rebuild_tiles(self) -> None:
        for tile in self._tiles:
            tile.destroy()
        self._tiles.clear()
        self.tiles_canvas.delete("all")
        self._tile_windows.clear()
        self._empty_label = None
        self._tile_cards = list(self._cards)

        count = len(self._cards)
        if count == 0:
            self._tile_rows = 0
            self._empty_label = self.tiles_canvas.create_text(
                0, 0,
                text="No streams yet — add one from the Dashboard.",
                fill=MV_MUTED,
                font=(FONT_UI, _fs(12)),
            )
            self._layout_tiles()
            return

        cols = min(4, count) if count <= 8 else 5
        self._tile_cols = cols
        self._tile_rows = math.ceil(count / cols)

        # Tiles live in canvas windows with explicit pixel sizes, so they never depend
        # on grid weights (which could leave new tiles at 1x1 px while hidden).
        for card in self._cards:
            tile = MonitorCanvas(
                self.tiles_canvas, on_click=lambda c=card: self._set_focus(c)
            )
            self._bind_wheel(tile, self._on_tiles_wheel)
            self._tiles.append(tile)
            self._tile_windows.append(
                self.tiles_canvas.create_window(0, 0, window=tile, anchor="nw", width=1, height=1)
            )
        self.tiles_canvas.yview_moveto(0)
        self._layout_tiles()

    # ------------------------------------------------------------- telemetry
    def _sample_system(self) -> None:
        now_mono = time.monotonic()
        elapsed = now_mono - self._prev_net_time
        if elapsed >= 0.5:
            net_io = psutil.net_io_counters()
            if net_io is not None:
                delta = max(0, net_io.bytes_sent - self._prev_bytes_sent)
                self._cached_mbps = (delta * 8.0) / (elapsed * 1_000_000.0)
                self._prev_bytes_sent = net_io.bytes_sent
                self._prev_net_time = now_mono
            self._cached_cpu = psutil.cpu_percent(interval=None)

    def _snapshot(self, card: CollapsibleStreamCard) -> dict[str, Any] | None:
        if self._status_provider is None:
            return None
        try:
            return self._status_provider(card.stream_id)
        except Exception:
            return None

    def _draw_side_panel(self) -> None:
        c = self.side_canvas
        if self._is_closing or not c.winfo_exists():
            return
        sig = self._side_panel_signature()
        if sig == getattr(self, "_side_sig", None):
            return
        self._side_sig = sig
        c.delete("all")
        w = max(200, c.winfo_width())
        h = max(200, c.winfo_height())
        px = int(18 * LAYOUT_SCALE)
        k = LAYOUT_SCALE

        live = [k for k in self._cards if k.current_status == STATUS_LIVE]
        reconn = [k for k in self._cards if k.current_status == STATUS_RECONNECTING]
        total = len(self._cards)

        if live:
            word, color = "ON AIR", MV_RED
        elif reconn:
            word, color = "RECONNECTING", MV_AMBER
        else:
            word, color = "OFF AIR", MV_DIM
        self.header_dot.configure(fg=color)

        longest = "00:00:00"
        if live:
            longest = max((k.get_uptime_str() for k in live), default="00:00:00")

        y = int(18 * k)
        c.create_text(px, y, text="BROADCAST", anchor="nw", fill=MV_MUTED, font=(FONT_UI_SEMI, _fs(9)))
        y += int(18 * k)
        big_size = 26 if h > 300 else 20
        c.create_text(px - 2, y, text=word, anchor="nw", fill=color, font=(FONT_UI, _fs(big_size), "bold"))
        y += int((big_size + 22) * k)
        c.create_text(
            px, y, text=f"{len(live)} of {total} stream{'s' if total != 1 else ''} live",
            anchor="nw", fill=MV_TEXT, font=(FONT_UI, _fs(11)),
        )
        c.create_text(w - px, y, text=longest, anchor="ne", fill=MV_TEXT if live else MV_MUTED,
                      font=(FONT_MONO, _fs(13)))
        y += int(30 * k)
        c.create_line(px, y, w - px, y, fill=MV_LINE)
        y += int(14 * k)

        # Metrics row
        mode_raw = str(self._app_settings.get("streaming_mode", "Direct Stream Copy"))
        mode_short = "Re-encode" if "re-encode" in mode_raw.lower() else "Copy"
        metrics = (
            ("UPLOAD Mb/s", f"{self._cached_mbps:.2f}"),
            ("CPU", f"{self._cached_cpu:.0f}%"),
            ("MODE", mode_short),
        )
        col_w = (w - 2 * px) / 3
        for i, (label, value) in enumerate(metrics):
            mx = px + i * col_w
            c.create_text(mx, y, text=label, anchor="nw", fill=MV_MUTED, font=(FONT_UI_SEMI, _fs(8)))
            c.create_text(mx, y + int(16 * k), text=value, anchor="nw", fill=MV_TEXT, font=(FONT_UI_SEMI, _fs(16)))
        y += int(54 * k)
        c.create_line(px, y, w - px, y, fill=MV_LINE)
        y += int(14 * k)

        # Focused stream details
        c.create_text(px, y, text="FOCUSED STREAM", anchor="nw", fill=MV_MUTED, font=(FONT_UI_SEMI, _fs(8)))
        y += int(18 * k)
        card = self._focus_card
        if card is None:
            c.create_text(px, y, text="No stream selected", anchor="nw", fill=MV_DIM, font=(FONT_UI, _fs(11)))
            return

        cfg = card.to_dict()
        c.create_text(
            px, y, text=_truncate(cfg["title"], 30), anchor="nw", fill=MV_TEXT,
            font=(FONT_UI_SEMI, _fs(13)),
        )
        y += int(28 * k)

        status = card.current_status
        status_txt, status_col = {
            STATUS_LIVE: ("Live", MV_RED),
            STATUS_RECONNECTING: ("Reconnecting", MV_AMBER),
        }.get(status, ("Offline", MV_MUTED))

        res = str(cfg.get("output_resolution") or "Original")
        fps = str(cfg.get("output_fps") or "Original")
        output = "Source" if res.startswith("Original") and fps.startswith("Original") else (
            f"{res.split(' ')[0]} · {fps}"
        )
        snap = self._snapshot(card)
        restarts = str(snap.get("restart_count", 0)) if snap else "0"
        rows = [
            ("Status", status_txt, status_col),
            ("Uptime", card.get_uptime_str(), MV_TEXT),
            ("Destination", _destination_name(cfg.get("rtmp_url", "")), MV_TEXT),
            ("Output", output, MV_TEXT),
            ("Bitrate", f"{cfg.get('video_bitrate', '—')}bps".replace("kbps", " kbps"), MV_TEXT),
            ("Restarts", restarts, MV_AMBER if restarts not in ("0", "") else MV_TEXT),
        ]
        row_h = int((22 if h > 420 else 19) * k)
        for label, value, col in rows:
            if y + row_h > h - 8:
                break
            c.create_text(px, y, text=label, anchor="nw", fill=MV_MUTED, font=(FONT_UI, _fs(10)))
            c.create_text(w - px, y, text=value, anchor="ne", fill=col, font=(FONT_UI_SEMI, _fs(10)))
            y += row_h

        err = snap.get("last_error") if snap else None
        if err and status != STATUS_LIVE and y + 30 < h:
            y += 4
            c.create_text(
                px, y, text=_truncate(str(err), 140), anchor="nw", fill=MV_AMBER,
                font=(FONT_UI, _fs(9)), width=w - 2 * px,
            )

    def _side_panel_signature(self) -> tuple[Any, ...]:
        card = self._focus_card
        snap = self._snapshot(card) if card is not None else None
        return (
            self.side_canvas.winfo_width(),
            self.side_canvas.winfo_height(),
            tuple((k.current_status, k.get_uptime_str()) for k in self._cards),
            f"{self._cached_mbps:.2f}",
            f"{self._cached_cpu:.0f}",
            str(self._app_settings.get("streaming_mode", "")),
            id(card),
            tuple(sorted(card.to_dict().items())) if card is not None else None,
            (snap or {}).get("restart_count"),
            (snap or {}).get("last_error"),
        )

    def _draw_mixer_bank(self) -> None:
        """Draw the audio meters without flicker.

        The static layer (scale, labels, troughs) is rebuilt only when the layout,
        scroll position, focus or a stream's status changes; every frame just moves
        the existing level rectangles and updates the dB text.
        """
        c = self.audio_canvas
        if self._is_closing or not c.winfo_exists():
            return
        w = max(160, c.winfo_width())
        h = max(100, c.winfo_height())
        px = 16

        total = len(self._cards)
        scale_w = int(26 * LAYOUT_SCALE)
        top_y = int(58 * LAYOUT_SCALE)
        bot_y = h - int(26 * LAYOUT_SCALE)
        usable = max(20, bot_y - top_y)
        area_w = w - 2 * px - scale_w
        max_cols = max(1, int(area_w // (44 * LAYOUT_SCALE)))
        self._audio_visible = max_cols
        self._audio_offset = max(0, min(self._audio_offset, total - max_cols))
        start = self._audio_offset
        cards = self._cards[start:start + max_cols]
        col_w = area_w / max(1, min(max_cols, total))

        need_scroll = total > max_cols
        if need_scroll != self._audio_scroll_shown:
            self._audio_scroll_shown = need_scroll
            if need_scroll:
                self.audio_scroll.pack(side="bottom", fill="x", padx=8, pady=(0, 6))
            else:
                self.audio_scroll.pack_forget()
        if need_scroll and total:
            self.audio_scroll.set(start / total, (start + len(cards)) / total)

        def _y(norm: float) -> float:
            return bot_y - norm * usable

        static_sig = (
            w, h, start, max_cols,
            tuple(id(k) for k in cards),
            tuple(k.current_status for k in cards),
            id(self._focus_card),
        )
        if static_sig != getattr(self, "_audio_static_sig", None):
            self._audio_static_sig = static_sig
            c.delete("all")
            self._audio_dyn: list[tuple[tuple[int, int, int], tuple[int, int, int], int, float, float, int]] = []
            c.create_text(px, int(14 * LAYOUT_SCALE), text="AUDIO LEVELS", anchor="nw",
                          fill=MV_MUTED, font=(FONT_UI_SEMI, _fs(8)))
            if not cards:
                c.create_text(w / 2, h / 2, text="No audio sources", fill=MV_DIM,
                              font=(FONT_UI, _fs(10)))
                return
            for db_m in (0, -9, -20, -40, -60):
                ym = _y(_norm_db(db_m))
                c.create_line(px + scale_w - 6, ym, w - px, ym, fill="#151820")
                c.create_text(px + scale_w - 9, ym, text=str(db_m), anchor="e", fill=MV_DIM,
                              font=(FONT_UI, _fs(7)))
            bw = max(int(6 * LAYOUT_SCALE), min(int(16 * LAYOUT_SCALE), int(col_w / 3.6)))
            for i, card in enumerate(cards):
                cx = px + scale_w + (i + 0.5) * col_w
                status = card.current_status
                lab_col = MV_RED if status == STATUS_LIVE else (
                    MV_AMBER if status == STATUS_RECONNECTING else MV_TEXT
                )
                focused = card is self._focus_card
                if focused:
                    c.create_polygon(
                        _rr_points(cx - 12 * LAYOUT_SCALE, 31 * LAYOUT_SCALE,
                                   cx + 12 * LAYOUT_SCALE, 48 * LAYOUT_SCALE, 5),
                        smooth=True, fill=MV_BLUE, outline="",
                    )
                c.create_text(cx, 39.5 * LAYOUT_SCALE, text=str(start + i + 1),
                              fill="#FFFFFF" if focused else lab_col, font=(FONT_UI_SEMI, _fs(9)))
                chans = []
                for ch in range(2):
                    x0 = cx - bw - 2 if ch == 0 else cx + 2
                    x1 = x0 + bw
                    c.create_rectangle(x0, top_y, x1, bot_y, fill=MV_TROUGH, width=0)
                    segs = tuple(
                        c.create_rectangle(x0, bot_y, x1, bot_y, fill=col, width=0, state="hidden")
                        for col in (MV_GREEN, MV_YELLOW, MV_RED)
                    )
                    chans.append((segs, x0, x1))
                peak_id = c.create_text(cx, h - 12 * LAYOUT_SCALE, text="-∞", fill=MV_MUTED,
                                        font=(FONT_MONO, _fs(8)))
                self._audio_dyn.append((chans, peak_id))

        # Dynamic layer: move existing rectangles only.
        for (chans, peak_id), card in zip(getattr(self, "_audio_dyn", []), cards):
            l_db, r_db, _, _ = card.video_player.get_stereo_audio_levels()
            for ((g, yl, rd), x0, x1), db_val in zip(chans, (l_db, r_db)):
                n = _norm_db(db_val)
                c.coords(g, x0, _y(min(n, _YELLOW_T)), x1, bot_y)
                c.coords(yl, x0, _y(min(n, _RED_T)), x1, _y(_YELLOW_T))
                c.coords(rd, x0, _y(n), x1, _y(_RED_T))
                c.itemconfigure(g, state="normal" if n > 0 else "hidden")
                c.itemconfigure(yl, state="normal" if n > _YELLOW_T else "hidden")
                c.itemconfigure(rd, state="normal" if n > _RED_T else "hidden")
            peak = max(l_db, r_db)
            txt = f"{peak:.0f}" if peak > MIN_DB + 0.5 else "-∞"
            if c.itemcget(peak_id, "text") != txt:
                c.itemconfigure(peak_id, text=txt)

    # ---------------------------------------------------------------- loop
    def start_loop(self) -> None:
        """Resume live refresh when the panel becomes visible."""
        self._is_paused = False
        if not self._is_closing and self._refresh_after_id is None:
            self._schedule_refresh()

    def pause_loop(self) -> None:
        """Pause refresh while the docked panel is hidden."""
        self._is_paused = True
        if self._refresh_after_id is not None:
            try:
                self.after_cancel(self._refresh_after_id)
            except tk.TclError:
                pass
            self._refresh_after_id = None

    def _schedule_refresh(self) -> None:
        if self._is_closing or self._is_paused:
            return
        try:
            self._refresh_after_id = self.after(MULTIVIEW_REFRESH_MS, self._refresh_all)
        except tk.TclError:
            self._refresh_after_id = None

    def _refresh_all(self) -> None:
        self._refresh_after_id = None
        if self._is_closing or self._is_paused or not self.winfo_exists():
            return
        try:
            # Follow the first live stream until the user picks one themselves.
            if not self._user_focused:
                live = [c for c in self._cards if c.current_status == STATUS_LIVE]
                if live and (self._focus_card is None or self._focus_card.current_status != STATUS_LIVE):
                    self._focus_card = live[0]

            focus_idx = (
                self._cards.index(self._focus_card) + 1
                if self._focus_card in self._cards
                else None
            )
            self.focus_monitor.refresh(
                self._focus_card, index=focus_idx, empty_text="NO STREAMS"
            )
            for i in self._visible_tile_range():
                card = self._tile_cards[i]
                self._tiles[i].refresh(card, index=i + 1, focused=card is self._focus_card)

            self._draw_mixer_bank()
            if self._tick % INFO_EVERY_N_TICKS == 0:
                self._sample_system()
                self._draw_side_panel()
                self.clock_label.configure(text=datetime.now().strftime("%H:%M:%S"))
            self._tick += 1
        except tk.TclError:
            pass
        except Exception:
            logger.exception("Multiview refresh failed")
        self._schedule_refresh()

    def destroy(self) -> None:
        self._is_closing = True
        self.pause_loop()
        for mon in [getattr(self, "focus_monitor", None), *self._tiles]:
            if mon is not None:
                try:
                    mon.destroy()
                except Exception:
                    pass
        self._tiles.clear()
        super().destroy()


class MultiviewWindow(ctk.CTkToplevel):
    """Floating popped-out Multiview window with Dock-In and Fullscreen controls."""

    def __init__(
        self,
        master: Any,
        cards: list[CollapsibleStreamCard],
        app_settings: dict[str, Any] | None = None,
        on_close_callback: Callable[[], None] | None = None,
        on_dock_in_callback: Callable[[], None] | None = None,
        status_provider: Callable[[str], dict[str, Any] | None] | None = None,
    ) -> None:
        super().__init__(master)

        self.title("MultiStream Studio Pro — Multiview")
        self.geometry("1360x800")
        self.minsize(960, 580)
        self.configure(fg_color=MV_BG)

        self._on_close_callback = on_close_callback
        self._on_dock_in_callback = on_dock_in_callback
        self._is_fullscreen = False
        self._is_closing = False

        self.panel = MultiviewPanel(
            self,
            cards=cards,
            app_settings=app_settings,
            on_dock_in=self.dock_in,
            on_toggle_fullscreen=self.toggle_fullscreen,
            status_provider=status_provider,
        )
        self.panel.pack(fill="both", expand=True)

        self.bind("<F11>", lambda _e: self.toggle_fullscreen())
        self.bind("<Escape>", lambda _e: self.exit_fullscreen())
        for n in range(1, 10):
            self.bind(str(n), lambda _e, i=n - 1: self.panel.focus_index(i))
        self.protocol("WM_DELETE_WINDOW", self.close_window)

        try:
            from .utils import apply_native_titlebar

            self.after(60, lambda: apply_native_titlebar(self, force_dark=True))
        except Exception:
            pass

    def sync_cards(self, cards: list[CollapsibleStreamCard]) -> None:
        if not self._is_closing and self.panel.winfo_exists():
            self.panel.sync_cards(cards)

    def _draw_mixer_bank(self) -> None:
        if not self._is_closing and self.panel.winfo_exists():
            self.panel._draw_mixer_bank()

    def dock_in(self) -> None:
        """Close the floating window and dock Multiview back inside the main window."""
        cb = self._on_dock_in_callback
        self.close_window()
        if cb is not None:
            cb()

    def toggle_fullscreen(self) -> None:
        self._is_fullscreen = not self._is_fullscreen
        self.attributes("-fullscreen", self._is_fullscreen)
        if hasattr(self.panel, "fullscreen_btn"):
            self.panel.fullscreen_btn.configure(
                text="Exit Fullscreen (Esc)" if self._is_fullscreen else "Fullscreen (F11)"
            )

    def exit_fullscreen(self) -> None:
        if self._is_fullscreen:
            self._is_fullscreen = False
            self.attributes("-fullscreen", False)
            if hasattr(self.panel, "fullscreen_btn"):
                self.panel.fullscreen_btn.configure(text="Fullscreen (F11)")

    def close_window(self) -> None:
        if self._is_closing:
            return
        self._is_closing = True
        try:
            self.panel.destroy()
        except Exception:
            pass

        if self._on_close_callback is not None:
            try:
                self._on_close_callback()
            except Exception:
                pass
        self.destroy()
