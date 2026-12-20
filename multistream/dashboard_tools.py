"""Dashboard toolbar (Grid / List switch + bulk actions) and the compact list view."""

from __future__ import annotations

import os
from typing import Any, Callable, Sequence

import customtkinter as ctk

from .multiview_window import _destination_name
from .stream_card import STATUS_STYLES
from .stream_engine import STATUS_LIVE, STATUS_OFFLINE, STATUS_RECONNECTING
from .utils import (
    THEME_BG,
    THEME_BORDER,
    THEME_BTN_NEUTRAL,
    THEME_BTN_NEUTRAL_HOVER,
    THEME_DANGER,
    THEME_DANGER_HOVER,
    THEME_DANGER_SOFT,
    THEME_DANGER_SOFT_HOVER,
    THEME_DANGER_TEXT,
    THEME_SCROLL_BG,
    THEME_SCROLL_BTN,
    THEME_SCROLL_BTN_HOVER,
    THEME_SUCCESS,
    THEME_SUCCESS_HOVER,
    THEME_SUCCESS_SOFT,
    THEME_SUCCESS_SOFT_HOVER,
    THEME_SUCCESS_TEXT,
    THEME_SURFACE,
    THEME_TEXT_MUTED,
    THEME_TEXT_PRIMARY,
    THEME_TEXT_SECONDARY,
    UI_FONT,
)

ACCENT = ("#2563EB", "#3B82F6")
ACCENT_HOVER = ("#1D4ED8", "#2563EB")
ROW_SELECTED = ("#EEF2FF", "#161C2B")

VIEW_GRID = "Grid"
VIEW_LIST = "List"


def _font(size: int, weight: str = "normal") -> ctk.CTkFont:
    return ctk.CTkFont(family=UI_FONT, size=size, weight=weight)


def make_select_checkbox(master: Any, variable: Any, command: Callable[[], None] | None) -> ctk.CTkCheckBox:
    """Small selection checkbox shared by the cards, the list rows and the toolbar."""
    return ctk.CTkCheckBox(
        master,
        text="",
        width=22,
        checkbox_width=18,
        checkbox_height=18,
        corner_radius=5,
        border_width=2,
        fg_color=ACCENT,
        hover_color=ACCENT_HOVER,
        border_color=("#C3CAD6", "#3A4256"),
        variable=variable,
        onvalue=True,
        offvalue=False,
        command=command,
    )


class _ViewSwitch(ctk.CTkFrame):
    """Two-button Grid / List switch (pill style)."""

    def __init__(self, master: Any, value: str, command: Callable[[str], None]) -> None:
        super().__init__(master, fg_color=THEME_BTN_NEUTRAL, corner_radius=9)
        self._command = command
        self._value = value if value in (VIEW_GRID, VIEW_LIST) else VIEW_GRID
        self._btns: dict[str, ctk.CTkButton] = {}
        for i, (name, icon) in enumerate(((VIEW_GRID, "▦"), (VIEW_LIST, "☰"))):
            btn = ctk.CTkButton(
                self, text=f"{icon}  {name}", width=78, height=28, corner_radius=7, border_width=0,
                font=_font(13, "bold"), command=lambda n=name: self._click(n),
            )
            btn.grid(row=0, column=i, padx=(3 if i == 0 else 0, 3), pady=3)
            self._btns[name] = btn
        self._paint()

    def _paint(self) -> None:
        for name, btn in self._btns.items():
            on = name == self._value
            btn.configure(
                fg_color=ACCENT if on else THEME_BTN_NEUTRAL,
                hover_color=ACCENT_HOVER if on else THEME_BTN_NEUTRAL_HOVER,
                text_color="#FFFFFF" if on else THEME_TEXT_SECONDARY,
            )

    def _click(self, name: str) -> None:
        if name != self._value:
            self.set(name)
            self._command(name)

    def get(self) -> str:
        return self._value

    def set(self, name: str) -> None:
        self._value = name
        self._paint()


class DashboardToolbar(ctk.CTkFrame):
    """Grid/List switch, selection summary and bulk Start / Stop / Delete."""

    def __init__(
        self,
        master: Any,
        *,
        view_mode: str,
        on_view_change: Callable[[str], None],
        on_select_all: Callable[[bool], None],
        on_bulk_start: Callable[[], None],
        on_bulk_stop: Callable[[], None],
        on_bulk_delete: Callable[[], None],
        on_clear_selection: Callable[[], None],
    ) -> None:
        super().__init__(master, fg_color=THEME_SURFACE, corner_radius=12, height=56)
        self._on_select_all = on_select_all
        self.grid_columnconfigure(2, weight=1)

        self.view_switch = _ViewSwitch(self, view_mode, on_view_change)
        self.view_switch.grid(row=0, column=0, padx=(12, 14), pady=10)

        sel_box = ctk.CTkFrame(self, fg_color="transparent")
        sel_box.grid(row=0, column=1, sticky="w")
        self.select_all_var = ctk.BooleanVar(value=False)
        self.select_all_chk = make_select_checkbox(sel_box, self.select_all_var, self._toggle_all)
        self.select_all_chk.pack(side="left", padx=(0, 6))
        self.select_label = ctk.CTkLabel(
            sel_box, text="Select all", font=_font(13), text_color=THEME_TEXT_SECONDARY
        )
        self.select_label.pack(side="left")
        self.select_label.bind("<Button-1>", lambda _e: self._click_label())
        self.clear_btn = ctk.CTkButton(
            sel_box,
            text="Clear",
            width=52,
            height=26,
            corner_radius=6,
            fg_color="transparent",
            hover_color=THEME_BTN_NEUTRAL_HOVER,
            text_color=ACCENT,
            font=_font(12, "bold"),
            command=on_clear_selection,
        )

        actions = ctk.CTkFrame(self, fg_color="transparent")
        actions.grid(row=0, column=3, padx=(8, 12), sticky="e")
        common = dict(height=32, corner_radius=8, border_width=0, font=_font(13, "bold"))
        self.start_btn = ctk.CTkButton(
            actions, text="▶  Start", width=92,
            fg_color=THEME_SUCCESS_SOFT, hover_color=THEME_SUCCESS_SOFT_HOVER,
            text_color=THEME_SUCCESS_TEXT, command=on_bulk_start, **common,
        )
        self.stop_btn = ctk.CTkButton(
            actions, text="■  Stop", width=88,
            fg_color=THEME_BTN_NEUTRAL, hover_color=THEME_BTN_NEUTRAL_HOVER,
            text_color=THEME_TEXT_PRIMARY, command=on_bulk_stop, **common,
        )
        self.delete_btn = ctk.CTkButton(
            actions, text="Delete", width=84,
            fg_color=THEME_DANGER_SOFT, hover_color=THEME_DANGER_SOFT_HOVER,
            text_color=THEME_DANGER_TEXT, command=on_bulk_delete, **common,
        )
        for b in (self.start_btn, self.stop_btn, self.delete_btn):
            b.pack(side="left", padx=4)
        self._enabled: bool | None = None
        self.update_selection(0, 0)

    def _click_label(self) -> None:
        self.select_all_var.set(not self.select_all_var.get())
        self._toggle_all()

    def _toggle_all(self) -> None:
        self._on_select_all(bool(self.select_all_var.get()))

    def update_selection(self, selected: int, total: int) -> None:
        self.select_all_var.set(total > 0 and selected == total)
        if selected:
            self.select_label.configure(text=f"{selected} of {total} selected", text_color=THEME_TEXT_PRIMARY)
            if not self.clear_btn.winfo_manager():
                self.clear_btn.pack(side="left", padx=(6, 0))
        else:
            self.select_label.configure(
                text="Select all" if total else "No streams", text_color=THEME_TEXT_SECONDARY
            )
            if self.clear_btn.winfo_manager():
                self.clear_btn.pack_forget()
        enabled = selected > 0
        if enabled != self._enabled:
            self._enabled = enabled
            state = "normal" if enabled else "disabled"
            for b in (self.start_btn, self.stop_btn, self.delete_btn):
                b.configure(state=state)
            self.start_btn.configure(text_color=THEME_SUCCESS_TEXT if enabled else THEME_TEXT_MUTED,
                                     fg_color=THEME_SUCCESS_SOFT if enabled else THEME_BTN_NEUTRAL)
            self.stop_btn.configure(text_color=THEME_TEXT_PRIMARY if enabled else THEME_TEXT_MUTED)
            self.delete_btn.configure(text_color=THEME_DANGER_TEXT if enabled else THEME_TEXT_MUTED,
                                      fg_color=THEME_DANGER_SOFT if enabled else THEME_BTN_NEUTRAL)


# Column layout of the list: (header, min width px, weight)
_COLUMNS: list[tuple[str, int, int]] = [
    ("", 30, 0),          # select
    ("#", 34, 0),
    ("STREAM", 180, 3),
    ("STATUS", 128, 0),
    ("UPTIME", 82, 0),
    ("DESTINATION", 110, 0),
    ("VIDEO", 140, 2),
    ("OUTPUT", 124, 0),
    ("", 176, 0),         # actions
]


def _configure_columns(frame: Any) -> None:
    # grid minsize is raw pixels while CTk widgets are DPI-scaled, so scale it too;
    # header and every row then get identical column widths.
    try:
        scale = float(frame._get_widget_scaling())
    except Exception:
        scale = 1.0
    for i, (_h, minsize, weight) in enumerate(_COLUMNS):
        frame.grid_columnconfigure(i, minsize=int(minsize * scale), weight=weight, uniform=f"c{i}" if weight else "")


class _StreamRow(ctk.CTkFrame):
    """One stream in the list view; updates in place every status poll."""

    def __init__(self, master: Any, card: Any, view: "StreamListView") -> None:
        super().__init__(master, fg_color=THEME_SURFACE, corner_radius=10, height=50)
        self.card = card
        self._view = view
        self._state: dict[str, Any] = {}
        _configure_columns(self)

        self.chk = make_select_checkbox(self, card.select_var, view.on_selection_changed)
        self.chk.grid(row=0, column=0, padx=(12, 0), pady=10)
        self.idx_lbl = ctk.CTkLabel(self, text="", font=_font(13, "bold"), text_color=THEME_TEXT_MUTED, anchor="w")
        self.idx_lbl.grid(row=0, column=1, sticky="w", padx=(6, 0))
        self.title_lbl = ctk.CTkLabel(self, text="", font=_font(14, "bold"), text_color=THEME_TEXT_PRIMARY, anchor="w")
        self.title_lbl.grid(row=0, column=2, sticky="ew", padx=(0, 8))
        self.status_pill = ctk.CTkButton(
            self, text="", width=96, height=24, corner_radius=12, border_width=0, hover=False,
            font=_font(11, "bold"),
        )
        self.status_pill.grid(row=0, column=3, sticky="w")
        self.uptime_lbl = ctk.CTkLabel(self, text="", font=ctk.CTkFont(family="Consolas", size=13),
                                       text_color=THEME_TEXT_SECONDARY, anchor="w")
        self.uptime_lbl.grid(row=0, column=4, sticky="w")
        self.dest_lbl = ctk.CTkLabel(self, text="", font=_font(13), text_color=THEME_TEXT_SECONDARY, anchor="w")
        self.dest_lbl.grid(row=0, column=5, sticky="w")
        self.video_lbl = ctk.CTkLabel(self, text="", font=_font(13), text_color=THEME_TEXT_SECONDARY, anchor="w")
        self.video_lbl.grid(row=0, column=6, sticky="ew", padx=(0, 8))
        self.output_lbl = ctk.CTkLabel(self, text="", font=_font(13), text_color=THEME_TEXT_SECONDARY, anchor="w")
        self.output_lbl.grid(row=0, column=7, sticky="w")

        act = ctk.CTkFrame(self, fg_color="transparent")
        act.grid(row=0, column=8, sticky="e", padx=(0, 10))
        self.toggle_btn = ctk.CTkButton(
            act, text="", width=84, height=30, corner_radius=8, border_width=0, font=_font(12, "bold"),
            command=self._toggle_stream,
        )
        self.toggle_btn.pack(side="left", padx=(0, 6))
        self.open_btn = ctk.CTkButton(
            act, text="Open", width=70, height=30, corner_radius=8, border_width=0,
            fg_color=THEME_BTN_NEUTRAL, hover_color=THEME_BTN_NEUTRAL_HOVER,
            text_color=THEME_TEXT_PRIMARY, font=_font(12, "bold"),
            command=lambda: view.on_open(card),
        )
        self.open_btn.pack(side="left")

        for w in (self, self.title_lbl, self.idx_lbl, self.dest_lbl, self.video_lbl,
                  self.output_lbl, self.uptime_lbl):
            w.bind("<Button-1>", self._row_click, add="+")
            w.bind("<Double-Button-1>", lambda _e: view.on_open(card), add="+")

    def _row_click(self, _event: Any) -> None:
        self.card.select_var.set(not self.card.select_var.get())
        self._view.on_selection_changed()

    def _toggle_stream(self) -> None:
        if self.card.current_status == STATUS_OFFLINE:
            self._view.on_start(self.card)
        else:
            self._view.on_stop(self.card)

    def _set(self, key: str, value: Any) -> bool:
        if self._state.get(key) == value:
            return False
        self._state[key] = value
        return True

    def refresh(self, index: int) -> None:
        card = self.card
        data = card.to_dict()
        status = card.current_status
        if self._set("idx", index):
            self.idx_lbl.configure(text=f"{index:02d}")
        title = data.get("title") or "Untitled Stream"
        if self._set("title", title):
            self.title_lbl.configure(text=title if len(title) <= 42 else title[:41] + "…")
        if self._set("status", status):
            text, fg, bg = STATUS_STYLES.get(status, STATUS_STYLES[STATUS_OFFLINE])
            self.status_pill.configure(
                text=text, text_color=fg, fg_color=bg,
                width=124 if status == STATUS_RECONNECTING else 96,
            )
            if status == STATUS_OFFLINE:
                self.toggle_btn.configure(text="▶  Start", fg_color=THEME_SUCCESS,
                                          hover_color=THEME_SUCCESS_HOVER, text_color="#FFFFFF")
            else:
                self.toggle_btn.configure(text="■  Stop", fg_color=THEME_DANGER,
                                          hover_color=THEME_DANGER_HOVER, text_color="#FFFFFF")
        uptime = card.get_uptime_str()
        if self._set("uptime", uptime):
            self.uptime_lbl.configure(
                text=uptime,
                text_color=THEME_TEXT_PRIMARY if status != STATUS_OFFLINE else THEME_TEXT_MUTED,
            )
        if self._set("dest", data.get("rtmp_url")):
            self.dest_lbl.configure(text=_destination_name(data.get("rtmp_url", "")))
        video = os.path.basename(data.get("video_path") or "")
        if self._set("video", video):
            shown = video if len(video) <= 34 else video[:33] + "…"
            self.video_lbl.configure(
                text=shown or "No video selected",
                text_color=THEME_TEXT_SECONDARY if video else THEME_TEXT_MUTED,
            )
        res = str(data.get("output_resolution") or "Original").split("(", 1)[0].strip()
        fps = str(data.get("output_fps") or "Original").replace("fps", "").strip()
        if res.lower() in ("source", "original", ""):
            res = "Original"
        if fps.lower() in ("source", "original", ""):
            out = res
        else:
            out = f"{res} · {fps}fps"
        if self._set("out", out):
            self.output_lbl.configure(text=out or "Source")
        selected = bool(card.select_var.get())
        if self._set("sel", selected):
            self.configure(fg_color=ROW_SELECTED if selected else THEME_SURFACE)
        live = status == STATUS_LIVE
        if self._set("live", live):
            self.configure(border_width=1 if live else 0, border_color=("#FCA5A5", "#5B1F24"))


class StreamListView(ctk.CTkScrollableFrame):
    """Compact table of all streams, sharing selection with the grid cards."""

    def __init__(
        self,
        master: Any,
        *,
        on_start: Callable[[Any], None],
        on_stop: Callable[[Any], None],
        on_open: Callable[[Any], None],
        on_selection_changed: Callable[[], None],
    ) -> None:
        super().__init__(
            master,
            fg_color=THEME_BG,
            corner_radius=12,
            border_width=0,
            scrollbar_fg_color=THEME_SCROLL_BG,
            scrollbar_button_color=THEME_SCROLL_BTN,
            scrollbar_button_hover_color=THEME_SCROLL_BTN_HOVER,
        )
        self.on_start = on_start
        self.on_stop = on_stop
        self.on_open = on_open
        self.on_selection_changed = on_selection_changed
        self.grid_columnconfigure(0, weight=1)
        self._rows: list[_StreamRow] = []
        self._card_ids: tuple[int, ...] = ()

        header = ctk.CTkFrame(self, fg_color="transparent", height=30)
        header.grid(row=0, column=0, sticky="ew", padx=8, pady=(6, 2))
        _configure_columns(header)
        for i, (title, _m, _w) in enumerate(_COLUMNS):
            if title:
                ctk.CTkLabel(header, text=title, font=_font(11, "bold"), text_color=THEME_TEXT_MUTED,
                             anchor="w").grid(row=0, column=i, sticky="w", padx=(6 if i == 1 else 0, 0))
        self._empty = ctk.CTkLabel(
            self, text="No streams yet. Use + Add Stream to create one.",
            font=_font(14), text_color=THEME_TEXT_MUTED,
        )

    def sync_cards(self, cards: Sequence[Any]) -> None:
        ids = tuple(id(c) for c in cards)
        if ids != self._card_ids:
            self._card_ids = ids
            for row in self._rows:
                row.destroy()
            self._rows = []
            for i, card in enumerate(cards):
                row = _StreamRow(self, card, self)
                row.grid(row=i + 1, column=0, sticky="ew", padx=8, pady=3)
                self._rows.append(row)
            if cards:
                self._empty.grid_forget()
            else:
                self._empty.grid(row=1, column=0, pady=60)
        self.refresh()

    def refresh(self) -> None:
        for i, row in enumerate(self._rows, start=1):
            try:
                row.refresh(i)
            except Exception:
                pass
