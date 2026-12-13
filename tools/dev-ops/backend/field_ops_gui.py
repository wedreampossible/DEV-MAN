#!/usr/bin/env python3
"""DEV-OPS v2.1 — Clean, Plain-English Wayland Workbench (GTK3).

Designed for instant clarity on 1920x1080 displays and portable Kubuntu AppImages:
  - 5 simple, self-explanatory tabs (each inside a Gtk.ScrolledWindow — zero clipping)
  - Zero raw Markdown (`###`, `**`) or raw JSON dumps in main views (optional Technical Details expander)
  - Single-flight background polling (zero thread leaks, zero GTK assertion spam)
  - Live progress bar + plain-English step banner + Stop/Cancel button
  - Exclusive RTL-SDR Blog V4 handoff with live visual RMS signal meter & 1090 MHz Airplane Radar table
  - Persistent 915 MHz LoRa Meshtastic chat via dev-node-meshtastic-mux.service
"""

from __future__ import annotations

import html
import json
import os
import re
import subprocess
import sys
import threading
import time
from datetime import datetime
from pathlib import Path
from typing import Any, Callable

import gi

gi.require_version("Gtk", "3.0")
gi.require_version("Gdk", "3.0")
gi.require_version("Pango", "1.0")
from gi.repository import Gdk, Gio, GLib, Gtk, Pango  # noqa: E402

TOOLS_DIR = Path(__file__).resolve().parent
if str(TOOLS_DIR) not in sys.path:
    sys.path.insert(0, str(TOOLS_DIR))

import field_ops  # noqa: E402
import devops_config  # noqa: E402
import lora_setup  # noqa: E402
import remote_bridge  # noqa: E402
import sdr_ops  # noqa: E402

HOME = Path.home()
TELEMETRY_DIR = remote_bridge.resolve_telemetry_dir()
DIGESTS_DIR = TELEMETRY_DIR / "digests"
REPORTS_DIR = TELEMETRY_DIR / "reports"
MAPS_DIR = TELEMETRY_DIR / "maps"

CSS = b"""
window, .background {
    background-color: #0d131d;
    color: #e6eef8;
    font-family: "Inter", "Noto Sans", "DejaVu Sans", sans-serif;
    font-size: 13px;
}
.header-bar {
    background-color: #121b28;
    border-bottom: 1px solid #223247;
    padding: 10px 16px;
}
.app-title {
    font-size: 18px;
    font-weight: 700;
    color: #6df2d6;
}
.app-subtitle {
    font-size: 12px;
    color: #9bb1cb;
}
.guide-banner {
    background-color: #132131;
    border: 1px solid #243b55;
    border-left: 4px solid #3ec8ad;
    border-radius: 8px;
    padding: 9px 13px;
    color: #d6e6f8;
    font-size: 13px;
}
.card {
    background-color: #141e2c;
    border: 1px solid #25364c;
    border-radius: 10px;
    padding: 10px 13px;
}
.card-dim {
    background-color: #111824;
    border: 1px dashed #29384d;
    border-radius: 10px;
    padding: 10px 13px;
    opacity: 0.62;
}
.card-heading {
    font-size: 11px;
    font-weight: 700;
    color: #96b0ce;
    letter-spacing: 0.5px;
}
.card-title {
    font-size: 14px;
    font-weight: 700;
    color: #f0f6fc;
}
.card-value {
    font-size: 14.5px;
    font-weight: 700;
    color: #7df3da;
}
.muted-text {
    color: #aec2d8;
    font-size: 12px;
}
.body-text {
    color: #dce8f6;
    font-size: 13px;
}
.pill-safe {
    background-color: #123c31;
    color: #6df2c4;
    border: 1px solid #257a62;
    border-radius: 999px;
    padding: 2px 10px;
    font-size: 11px;
    font-weight: 700;
}
.pill-active {
    background-color: #143354;
    color: #79c4ff;
    border: 1px solid #2b68a3;
    border-radius: 999px;
    padding: 2px 10px;
    font-size: 11px;
    font-weight: 700;
}
.pill-warn {
    background-color: #463110;
    color: #ffd073;
    border: 1px solid #96681d;
    border-radius: 999px;
    padding: 2px 10px;
    font-size: 11px;
    font-weight: 700;
}
.pill-alert {
    background-color: #4b1820;
    color: #ff8e9e;
    border: 1px solid #a83244;
    border-radius: 999px;
    padding: 2px 10px;
    font-size: 11px;
    font-weight: 700;
}
.pill-dim {
    background-color: #1f2937;
    color: #8e9fb5;
    border: 1px solid #354459;
    border-radius: 999px;
    padding: 2px 10px;
    font-size: 11px;
    font-weight: 700;
}
button {
    background-image: none;
    background-color: #1d2d42;
    color: #e9f2fc;
    border: 1px solid #334c6b;
    border-radius: 8px;
    padding: 7px 13px;
    font-weight: 600;
    min-height: 30px;
}
button:hover {
    background-color: #273c57;
    border-color: #4d729c;
}
button:disabled {
    background-color: #141c28;
    color: #60738b;
    border-color: #233042;
}
button.btn-primary {
    background-color: #165e4c;
    color: #eafff9;
    border-color: #289b7e;
    font-weight: 700;
}
button.btn-primary:hover {
    background-color: #1d7861;
}
button.btn-accent {
    background-color: #1a4778;
    color: #edf6ff;
    border-color: #3477bf;
}
button.btn-accent:hover {
    background-color: #225c9a;
}
button.btn-danger {
    background-color: #7c1f2c;
    color: #fff0f2;
    border-color: #c23b4e;
    font-weight: 700;
}
button.btn-danger:hover {
    background-color: #9c2738;
}
button.btn-danger:disabled {
    background-color: #241921;
    color: #705860;
    border-color: #3a262e;
}
button.btn-chip {
    background-color: #172638;
    color: #c5dcf5;
    border-color: #2c4563;
    padding: 5px 10px;
    font-size: 12px;
}
button.btn-chip:hover {
    background-color: #213752;
    color: #ffffff;
}
notebook > header {
    background-color: #101824;
    border-bottom: 1px solid #24364d;
    padding: 4px 12px 0 12px;
}
notebook > header tab {
    background-color: #152131;
    color: #9cb4cf;
    border: 1px solid #22344b;
    border-bottom: none;
    border-top-left-radius: 8px;
    border-top-right-radius: 8px;
    padding: 8px 16px;
    margin-right: 4px;
    font-weight: 600;
}
notebook > header tab:checked {
    background-color: #173d39;
    color: #7bf5db;
    border-color: #2d8779;
}
entry, combobox button {
    background-color: #0e1621;
    color: #edf4fc;
    border: 1px solid #304764;
    border-radius: 7px;
    padding: 5px 9px;
}
progressbar trough {
    background-color: #131e2c;
    border: 1px solid #253850;
    border-radius: 6px;
    min-height: 10px;
}
progressbar progress {
    background-color: #34c9a8;
    border-radius: 6px;
    min-height: 10px;
}
treeview.view {
    background-color: #101824;
    color: #e1ecf8;
}
treeview.view:selected {
    background-color: #1e4b63;
    color: #ffffff;
}
treeview.view header button {
    background-color: #162334;
    color: #9cb6d4;
    border: none;
    border-bottom: 1px solid #273c56;
    border-radius: 0;
    font-size: 12px;
    font-weight: 700;
}
.progress-strip {
    background-color: #101a28;
    border-bottom: 1px solid #21334a;
    padding: 6px 16px;
}
.sdr-active-bar {
    background-color: #14273a;
    border: 1px solid #2a5378;
    border-radius: 10px;
    padding: 10px 14px;
}
.chat-box {
    background-color: #0e1622;
    border: 1px solid #24364d;
    border-radius: 8px;
    padding: 10px 12px;
}
"""


def md_to_pango(text: str, max_chars: int = 3800) -> str:
    """Convert raw Markdown / AI text into clean, readable Pango markup with ZERO raw `###`, `**`, or backticks."""
    if not text:
        return "<span foreground='#9cb2cc'>No summary yet.</span>"
    raw = text.strip()[:max_chars]
    out_lines: list[str] = []
    for line in raw.splitlines():
        s = line.strip()
        if not s:
            out_lines.append("")
            continue
        # Strip horizontal rule noise
        if re.match(r"^[-=*_]{3,}$", s):
            continue
        # Convert Markdown headings
        m_h = re.match(r"^#{1,6}\s+(.+)$", s)
        if m_h:
            hdr = html.escape(re.sub(r"[`*]+", "", m_h.group(1)).strip())
            out_lines.append(f"\n<span foreground='#6df2d6' weight='bold'>{hdr}</span>")
            continue
        # Convert bullets
        bullet = ""
        m_b = re.match(r"^[-*•]\s+(.+)$", s)
        if m_b:
            bullet = "<span foreground='#52d9be'>• </span>"
            s = m_b.group(1)
        # Escape XML first, then apply clean bold formatting and remove raw backticks
        s = s.replace("`", "")
        esc = html.escape(s)
        esc = re.sub(r"\*\*(.+?)\*\*", r"<b>\1</b>", esc)
        esc = esc.replace("**", "")
        out_lines.append(bullet + esc)
    result = "\n".join(out_lines).strip()
    return re.sub(r"\n{3,}", "\n\n", result)


def make_pill(text: str, kind: str = "safe") -> Gtk.Label:
    lbl = Gtk.Label(label=text)
    lbl.set_xalign(0.5)
    set_pill_style(lbl, text, kind)
    return lbl


def set_pill_style(lbl: Gtk.Label, text: str, kind: str) -> None:
    lbl.set_text(text)
    ctx = lbl.get_style_context()
    for cls in ("pill-safe", "pill-active", "pill-warn", "pill-alert", "pill-dim"):
        ctx.remove_class(cls)
    mapping = {
        "SAFE": "pill-safe",
        "safe": "pill-safe",
        "CONNECTED": "pill-safe",
        "LIVE ON DEV-NODE": "pill-safe",
        "ACTIVE": "pill-active",
        "active": "pill-active",
        "INFO": "pill-active",
        "HEADS UP": "pill-warn",
        "NOTICE": "pill-warn",
        "warn": "pill-warn",
        "CHECK THIS": "pill-alert",
        "ACTION NEEDED": "pill-alert",
        "alert": "pill-alert",
        "UNPLUGGED": "pill-dim",
        "dim": "pill-dim",
    }
    ctx.add_class(mapping.get(kind, "pill-active"))


def wrap_scrolled(child: Gtk.Widget) -> Gtk.ScrolledWindow:
    sc = Gtk.ScrolledWindow()
    sc.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
    sc.add(child)
    return sc


def make_guide_banner(text: str) -> Gtk.Box:
    box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
    box.get_style_context().add_class("guide-banner")
    lbl = Gtk.Label(label=text)
    lbl.set_xalign(0.0)
    lbl.set_line_wrap(True)
    lbl.set_line_wrap_mode(Pango.WrapMode.WORD_CHAR)
    box.pack_start(lbl, True, True, 0)
    return box


class SpectrumBarWidget(Gtk.Box):
    """Clean, pure-GTK3 visual band-activity bars for SDR spectrum sweeps (zero gi-cairo dependency)."""

    BLOCKS = "▁▂▃▄▅▆▇█"

    def __init__(self) -> None:
        super().__init__(orientation=Gtk.Orientation.VERTICAL, spacing=4)
        self.get_style_context().add_class("sub-panel")
        self.set_size_request(-1, 92)
        self.title = "Radio Band Activity (Click 'Sweep FM Band' or 'Sweep Airband' above)"
        self.bins: list[dict[str, float]] = []
        self.noise_floor = -30.0

        self.lbl_title = Gtk.Label(xalign=0.0)
        self.lbl_title.set_ellipsize(Pango.EllipsizeMode.END)
        self.pack_start(self.lbl_title, False, False, 0)

        self.lbl_bars = Gtk.Label(xalign=0.0)
        self.lbl_bars.set_selectable(False)
        self.pack_start(self.lbl_bars, True, True, 0)

        axis = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        self.lbl_f0 = Gtk.Label(label="", xalign=0.0)
        self.lbl_f0.get_style_context().add_class("card-sub")
        self.lbl_f1 = Gtk.Label(label="", xalign=1.0)
        self.lbl_f1.get_style_context().add_class("card-sub")
        axis.pack_start(self.lbl_f0, True, True, 0)
        axis.pack_end(self.lbl_f1, True, True, 0)
        self.pack_start(axis, False, False, 0)
        self._render()

    def update_sweep(self, title: str, bins: list[dict[str, float]], noise_floor: float) -> None:
        self.title = title
        self.bins = bins
        self.noise_floor = noise_floor
        self._render()

    def _render(self) -> None:
        self.lbl_title.set_markup(
            f"<span foreground='#a8c7e8' weight='bold' size='small'>{html.escape(self.title)}</span>"
        )
        if not self.bins:
            self.lbl_bars.set_markup(
                "<span foreground='#7d93ad'>Press 'Sweep FM Band' or 'Sweep Airband' to display live signal strength bars here.</span>"
            )
            self.lbl_f0.set_text("")
            self.lbl_f1.set_text("")
            return

        vals = [float(b.get("power_db", -40.0)) for b in self.bins]
        lo = min(vals)
        hi = max(max(vals), lo + 6.0)
        bucket_n = min(44, len(self.bins))
        step = max(1, len(self.bins) // bucket_n)
        bars: list[float] = []
        for i in range(0, len(self.bins), step):
            chunk = vals[i : i + step]
            if chunk:
                bars.append(max(chunk))

        pieces: list[str] = []
        for db in bars[:44]:
            frac = max(0.0, min(1.0, (db - lo) / (hi - lo)))
            b_idx = min(7, int(round(frac * 7)))
            ch = self.BLOCKS[b_idx]
            if frac > 0.72:
                color = "#52e5bd"
            elif frac > 0.42:
                color = "#49aef2"
            else:
                color = "#3a5c85"
            pieces.append(f"<span foreground='{color}'>{ch}</span>")
        self.lbl_bars.set_markup(f"<span font_family='monospace' size='15500'>{''.join(pieces)}</span>")
        f0 = float(self.bins[0].get("freq_mhz", 0))
        f1 = float(self.bins[-1].get("freq_mhz", 0))
        self.lbl_f0.set_text(f"{f0:.1f} MHz")
        self.lbl_f1.set_text(f"{f1:.1f} MHz")


class FieldOpsWindow(Gtk.ApplicationWindow):
    def __init__(self, app: Gtk.Application) -> None:
        super().__init__(application=app, title="DEV-OPS v2.3")
        self.set_default_size(1440, 860)
        self.set_position(Gtk.WindowPosition.CENTER)

        self.backend = remote_bridge.OpsBackend()
        self._sdr_present = False
        self._lora_present = False
        self._sdr_cards: list[Gtk.Widget] = []
        self._refresh_busy = False
        self._cancel_event = threading.Event()
        self._car_running = False
        self._car_stop_evt = threading.Event()
        self._latest_digest_data: dict[str, Any] = {}
        self._latest_briefing_text: str = ""
        self._chat_history: list[tuple[str, str]] = []
        self._sdr_widgets: list[Gtk.Widget] = []
        self._lora_widgets: list[Gtk.Widget] = []
        self._gear_cards: dict[str, dict[str, Any]] = {}
        self._pulse_timer_id: int | None = None
        self._updating_car_switch = False
        self._updating_biast_switch = False

        root = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=0)
        self.add(root)

        # 1. Clean Top Header Bar
        root.pack_start(self._build_header(), False, False, 0)

        # 2. Live Progress Bar + Plain-English Step Banner + Stop/Cancel
        root.pack_start(self._build_progress_strip(), False, False, 0)

        # 3. 5 Simple, Self-Explanatory Tabs
        self.notebook = Gtk.Notebook()
        self.notebook.set_scrollable(True)
        self.notebook.append_page(wrap_scrolled(self._build_tab1_home()), Gtk.Label(label="1 · Home & Quick Scan"))
        self.notebook.append_page(wrap_scrolled(self._build_tab2_gear()), Gtk.Label(label="2 · My Plugged-In Gear"))
        self.notebook.append_page(wrap_scrolled(self._build_tab3_sdr()), Gtk.Label(label="3 · Radio, Planes & Weather (SDR)"))
        self.notebook.append_page(wrap_scrolled(self._build_tab4_lora()), Gtk.Label(label="4 · LoRa Off-Grid Chat (915 MHz)"))
        self.notebook.append_page(wrap_scrolled(self._build_tab5_car_maps()), Gtk.Label(label="5 · Car & Mobile Mode"))
        root.pack_start(self.notebook, True, True, 0)

        # 4. Collapsed Optional Technical Details Expander (never clutters main view)
        root.pack_start(self._build_tech_expander(), False, False, 0)

        # Initial populate (non-blocking) + Safe single-flight periodic timers
        self._load_latest_saved_data()
        self._load_cached_spectrum()
        self.refresh_dashboard_async()
        self.refresh_lora_views_from_cache()
        GLib.timeout_add_seconds(5, self._on_periodic_dashboard_tick)
        GLib.timeout_add(650, self._on_fast_sdr_ui_tick)

    # ------------------------------------------------------------------
    # Header, Progress Strip & Optional Technical Expander
    # ------------------------------------------------------------------

    def _build_header(self) -> Gtk.Box:
        bar = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=12)
        bar.get_style_context().add_class("header-bar")

        title_col = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
        t = Gtk.Label(label="DEV-OPS v2.3")
        t.set_xalign(0.0)
        t.get_style_context().add_class("app-title")
        s = Gtk.Label(label="Home Wi-Fi & GL-AXT1800 Router · 24/7 Watchdog · 8 Live Radios · FM/Planes/Weather · Off-Grid LoRa · Live Web UI (:18443/ui)")
        s.set_xalign(0.0)
        s.get_style_context().add_class("app-subtitle")
        title_col.pack_start(t, False, False, 0)
        title_col.pack_start(s, False, False, 0)
        bar.pack_start(title_col, True, True, 0)

        btn_ref = Gtk.Button(label="Refresh Status")
        btn_ref.connect("clicked", lambda *_: self.refresh_dashboard_async(announce=True))
        bar.pack_end(btn_ref, False, False, 0)

        btn_web = Gtk.Button(label="Web UI (:18443/ui)")
        btn_web.get_style_context().add_class("btn-chip")
        btn_web.set_tooltip_text("Open zero-install HTML5 + WebAudio Live Command at http://127.0.0.1:18443/ui")
        btn_web.connect("clicked", self._on_open_web_ui_clicked)
        bar.pack_end(btn_web, False, False, 0)

        self.lbl_bridge_pill = make_pill("CHECKING RADIOS...", "active")
        self.lbl_bridge_pill.set_valign(Gtk.Align.CENTER)
        bar.pack_end(self.lbl_bridge_pill, False, False, 4)
        return bar

    def _build_progress_strip(self) -> Gtk.Box:
        strip = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=12)
        strip.get_style_context().add_class("progress-strip")

        self.lbl_progress = Gtk.Label(label="Ready — Pick any quick action below to get started.")
        self.lbl_progress.set_xalign(0.0)
        self.lbl_progress.set_ellipsize(Pango.EllipsizeMode.END)
        self.lbl_progress.get_style_context().add_class("body-text")
        strip.pack_start(self.lbl_progress, True, True, 0)

        self.progress_bar = Gtk.ProgressBar()
        self.progress_bar.set_size_request(200, 12)
        self.progress_bar.set_fraction(0.0)
        strip.pack_start(self.progress_bar, False, False, 0)

        self.btn_cancel = Gtk.Button(label="Stop / Cancel")
        self.btn_cancel.get_style_context().add_class("btn-danger")
        self.btn_cancel.set_sensitive(False)
        self.btn_cancel.connect("clicked", self._on_cancel_clicked)
        strip.pack_start(self.btn_cancel, False, False, 0)
        return strip

    def _build_tech_expander(self) -> Gtk.Box:
        outer = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=0)
        outer.set_margin_start(12)
        outer.set_margin_end(12)
        outer.set_margin_top(4)
        outer.set_margin_bottom(8)

        self.tech_expander = Gtk.Expander(label="Show Technical Details (Raw JSON / Command Output)")
        self.tech_expander.set_expanded(False)

        sc = Gtk.ScrolledWindow()
        sc.set_size_request(-1, 140)
        self.tech_buf = Gtk.TextBuffer()
        self.tech_buf.set_text("Technical logs appear here if you want to inspect raw sensor output.")
        tv = Gtk.TextView(buffer=self.tech_buf)
        tv.set_editable(False)
        tv.set_monospace(True)
        tv.set_wrap_mode(Gtk.WrapMode.WORD_CHAR)
        sc.add(tv)
        self.tech_expander.add(sc)
        outer.pack_start(self.tech_expander, False, False, 0)
        return outer

    def set_tech_log(self, text: str) -> None:
        self.tech_buf.set_text(text)

    def start_busy(self, message: str, fraction: float | None = None) -> None:
        self._cancel_event.clear()
        self.lbl_progress.set_text(message)
        self.btn_cancel.set_sensitive(True)
        if fraction is not None:
            self._stop_pulse()
            self.progress_bar.set_fraction(max(0.0, min(1.0, fraction)))
        else:
            self._start_pulse()

    def update_busy(self, message: str, fraction: float | None = None) -> None:
        self.lbl_progress.set_text(message)
        if fraction is not None:
            self._stop_pulse()
            self.progress_bar.set_fraction(max(0.0, min(1.0, fraction)))

    def finish_busy(self, message: str) -> None:
        self._stop_pulse()
        self.progress_bar.set_fraction(0.0)
        self.btn_cancel.set_sensitive(False)
        self.lbl_progress.set_text(message)

    def _start_pulse(self) -> None:
        if self._pulse_timer_id is None:
            self._pulse_timer_id = GLib.timeout_add(140, self._pulse_step)

    def _pulse_step(self) -> bool:
        self.progress_bar.pulse()
        return True

    def _stop_pulse(self) -> None:
        if self._pulse_timer_id is not None:
            GLib.source_remove(self._pulse_timer_id)
            self._pulse_timer_id = None

    def _on_cancel_clicked(self, *_args: object) -> None:
        self._cancel_event.set()
        self._car_stop_evt.set()
        self._car_running = False
        self.finish_busy("Stopped active operation and released radio hardware.")
        threading.Thread(target=lambda: self.backend.release_sdr(reset_biast_if_unused=True), daemon=True).start()

    # ------------------------------------------------------------------
    # TAB 1 — Home & Quick Scan (Default Screen)
    # ------------------------------------------------------------------

    def _build_tab1_home(self) -> Gtk.Box:
        page = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        page.set_margin_start(14)
        page.set_margin_end(14)
        page.set_margin_top(6)
        page.set_margin_bottom(6)

        page.pack_start(
            make_guide_banner(
                "Start here: Click 'Scan Everything Around Me' to check your home Wi-Fi safety, see nearby wireless devices, "
                "and read a plain-English summary from your DEV-BRAIN RTX 5080 AI coach."
            ),
            False,
            False,
            0,
        )

        # 5 Summary Cards Row (includes Paired GL.iNet GL-AXT1800 Router)
        top_grid = Gtk.Grid(column_spacing=10, row_spacing=8)
        top_grid.set_column_homogeneous(True)

        self.sum_wifi_pill = make_pill("SAFE", "safe")
        self.sum_wifi_val = Gtk.Label(label="Home Wi-Fi: Safe & Verified", xalign=0.0)
        self.sum_wifi_sub = Gtk.Label(label="Checking latest scan...", xalign=0.0)
        top_grid.attach(self._make_summary_card("HOME WI-FI", self.sum_wifi_pill, self.sum_wifi_val, self.sum_wifi_sub), 0, 0, 1, 1)

        self.sum_router_pill = make_pill("CHECKING", "active")
        self.sum_router_val = Gtk.Label(label="GL.iNet GL-AXT1800", xalign=0.0)
        self.sum_router_sub = Gtk.Label(label="Checking SmartWAN uplink...", xalign=0.0)
        top_grid.attach(self._make_summary_card("HOME ROUTER", self.sum_router_pill, self.sum_router_val, self.sum_router_sub), 1, 0, 1, 1)

        self.sum_gear_pill = make_pill("ACTIVE", "active")
        self.sum_gear_val = Gtk.Label(label="Checking USB gear...", xalign=0.0)
        self.sum_gear_sub = Gtk.Label(label="Radios, scanners & displays", xalign=0.0)
        top_grid.attach(self._make_summary_card("PLUGGED-IN GEAR", self.sum_gear_pill, self.sum_gear_val, self.sum_gear_sub), 2, 0, 1, 1)

        self.sum_ai_pill = make_pill("ACTIVE", "active")
        self.sum_ai_val = Gtk.Label(label="Connecting to DEV-BRAIN...", xalign=0.0)
        self.sum_ai_sub = Gtk.Label(label="RTX 5080 AI Coach", xalign=0.0)
        top_grid.attach(self._make_summary_card("DEV-BRAIN RTX 5080 AI", self.sum_ai_pill, self.sum_ai_val, self.sum_ai_sub), 3, 0, 1, 1)

        self.sum_pi_pill = make_pill("SAFE", "safe")
        self.sum_pi_val = Gtk.Label(label="Cool & Full Power", xalign=0.0)
        self.sum_pi_sub = Gtk.Label(label="Pi 5 temperature & storage", xalign=0.0)
        top_grid.attach(self._make_summary_card("PI 5 HEALTH", self.sum_pi_pill, self.sum_pi_val, self.sum_pi_sub), 4, 0, 1, 1)

        page.pack_start(top_grid, False, False, 0)

        # Big Primary Action Row
        act_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
        self.btn_scan_all = Gtk.Button(label="Scan Everything Around Me + Get AI Summary")
        self.btn_scan_all.get_style_context().add_class("btn-primary")
        self.btn_scan_all.set_size_request(-1, 35)
        self.btn_scan_all.connect("clicked", self._on_scan_everything_clicked)
        act_row.pack_start(self.btn_scan_all, True, True, 0)

        self.btn_quick_check = Gtk.Button(label="10-Second Wi-Fi & Bluetooth Check")
        self.btn_quick_check.get_style_context().add_class("btn-accent")
        self.btn_quick_check.set_size_request(-1, 35)
        self.btn_quick_check.connect("clicked", self._on_quick_wifi_bt_clicked)
        act_row.pack_start(self.btn_quick_check, False, False, 0)

        self.btn_watchdog_now = Gtk.Button(label="Run Watchdog Check")
        self.btn_watchdog_now.get_style_context().add_class("btn-chip")
        self.btn_watchdog_now.set_size_request(-1, 35)
        self.btn_watchdog_now.set_tooltip_text("Run silent Home Guardian + LoRa peer + GL-AXT1800 check (zero SDR interruption)")
        self.btn_watchdog_now.connect("clicked", self._on_run_watchdog_clicked)
        act_row.pack_start(self.btn_watchdog_now, False, False, 0)
        page.pack_start(act_row, False, False, 0)

        # Main Two-Column Split: Left = Plain-English "What We Found" Cards, Right = Ask DEV-BRAIN AI Chat
        split = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=14)
        split.set_homogeneous(False)

        left_col = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        left_col.set_size_request(760, -1)

        # 3 Compact Finding Cards
        self.find_home_pill, self.find_home_lbl = self._add_finding_card(
            left_col,
            "Home Wi-Fi Protection",
            "SAFE",
            "Run a scan to verify your trusted home Wi-Fi router and check for unrecognized copies.",
        )
        self.find_wifi_pill, self.find_wifi_lbl = self._add_finding_card(
            left_col,
            "Nearby Wi-Fi & Channel Crowding",
            "ACTIVE",
            "Shows how many nearby Wi-Fi networks are active and which channels are least crowded.",
        )
        self.find_bt_pill, self.find_bt_lbl = self._add_finding_card(
            left_col,
            "Bluetooth & Smart-Home Zigbee / Thread",
            "ACTIVE",
            "Summarizes nearby Bluetooth devices and smart-home Zigbee/Thread sensors heard by your ESP32-C5 scouts.",
        )
        self.find_wd_pill, self.find_wd_lbl = self._add_finding_card(
            left_col,
            "Recent 24/7 Security & LoRa Watchdog Events",
            "SAFE",
            "Background 10-minute watchdog monitors home Wi-Fi, 915 MHz LoRa peers, GL-AXT1800 router & Pi power without interrupting SDR.",
        )

        # AI Security Coach Summary Card (scrollable inside so full Tab 1 fits above the fold)
        ai_card = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        ai_card.get_style_context().add_class("card")
        hdr = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        t_ai = Gtk.Label(label="AI Security Coach Summary", xalign=0.0)
        t_ai.get_style_context().add_class("card-title")
        self.find_ai_pill = make_pill("READY", "active")
        hdr.pack_start(t_ai, True, True, 0)
        hdr.pack_end(self.find_ai_pill, False, False, 0)
        ai_card.pack_start(hdr, False, False, 0)

        ai_sc = Gtk.ScrolledWindow()
        ai_sc.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        ai_sc.set_size_request(-1, 68)
        self.lbl_ai_summary = Gtk.Label(xalign=0.0, yalign=0.0)
        self.lbl_ai_summary.set_line_wrap(True)
        self.lbl_ai_summary.set_line_wrap_mode(Pango.WrapMode.WORD_CHAR)
        self.lbl_ai_summary.set_selectable(True)
        self.lbl_ai_summary.set_markup("<span foreground='#9cb2cc'>Your latest RTX 5080 plain-English summary will appear here.</span>")
        ai_sc.add(self.lbl_ai_summary)
        ai_card.pack_start(ai_sc, True, True, 0)
        left_col.pack_start(ai_card, True, True, 0)

        split.pack_start(left_col, True, True, 0)

        # Right Column: Ask DEV-BRAIN RTX 5080 AI Chat Panel
        right_col = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=7)
        right_col.get_style_context().add_class("card")
        right_col.set_size_request(470, -1)

        r_hdr = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        rt = Gtk.Label(label="Ask DEV-BRAIN RTX 5080 AI", xalign=0.0)
        rt.get_style_context().add_class("card-title")
        r_hdr.pack_start(rt, True, True, 0)

        self.combo_ai_model = Gtk.ComboBoxText()
        for m in ("qwen3.5:9b", "gpt-oss:20b", "gemma4:12b"):
            self.combo_ai_model.append(m, m)
        self.combo_ai_model.set_active_id("qwen3.5:9b")
        r_hdr.pack_end(self.combo_ai_model, False, False, 0)
        right_col.pack_start(r_hdr, False, False, 0)

        sub_hint = Gtk.Label(label="Tap a starter question or type anything in plain English:", xalign=0.0)
        sub_hint.get_style_context().add_class("muted-text")
        right_col.pack_start(sub_hint, False, False, 0)

        # 3 One-Click Starter Question Buttons
        starters = [
            "Is my home Wi-Fi safe right now?",
            "Explain what all 8 of my plugged-in radios see",
            "Which Wi-Fi channels have the least interference?",
        ]
        for q in starters:
            b = Gtk.Button(label=f"Ask: \"{q}\"")
            b.get_style_context().add_class("btn-chip")
            ch = b.get_child()
            if isinstance(ch, Gtk.Label):
                ch.set_xalign(0.0)
            b.connect("clicked", lambda _btn, question=q: self.send_ai_question(question))
            right_col.pack_start(b, False, False, 0)

        # Formatted AI Answer Display (Scrollable Pango Label — zero raw Markdown!)
        chat_sc = Gtk.ScrolledWindow()
        chat_sc.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        chat_sc.set_size_request(-1, 68)
        chat_inner = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        chat_inner.get_style_context().add_class("chat-box")
        self.lbl_chat_feed = Gtk.Label(xalign=0.0, yalign=0.0)
        self.lbl_chat_feed.set_line_wrap(True)
        self.lbl_chat_feed.set_line_wrap_mode(Pango.WrapMode.WORD_CHAR)
        self.lbl_chat_feed.set_selectable(True)
        self.lbl_chat_feed.set_markup(
            "<span foreground='#6df2d6' weight='bold'>AI Coach Ready</span>\n"
            "<span foreground='#b5c7dc'>Click any starter question above or ask your own question below. "
            "Answers come straight from your DEV-BRAIN RTX 5080 in clear everyday English.</span>"
        )
        chat_inner.pack_start(self.lbl_chat_feed, True, True, 0)
        chat_sc.add(chat_inner)
        right_col.pack_start(chat_sc, True, True, 0)

        ask_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        self.entry_ai = Gtk.Entry()
        self.entry_ai.set_placeholder_text("Ask about your Wi-Fi, radios, airplanes, or LoRa...")
        self.entry_ai.connect("activate", lambda *_: self._on_ask_ai_entry())
        ask_row.pack_start(self.entry_ai, True, True, 0)

        self.btn_ask_ai = Gtk.Button(label="Ask AI")
        self.btn_ask_ai.get_style_context().add_class("btn-primary")
        self.btn_ask_ai.connect("clicked", lambda *_: self._on_ask_ai_entry())
        ask_row.pack_start(self.btn_ask_ai, False, False, 0)
        right_col.pack_start(ask_row, False, False, 0)

        split.pack_start(right_col, False, True, 0)
        page.pack_start(split, True, True, 0)
        return page

    def _make_summary_card(self, heading: str, pill: Gtk.Label, val: Gtk.Label, sub: Gtk.Label) -> Gtk.Box:
        card = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=5)
        card.get_style_context().add_class("card")
        top = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        h = Gtk.Label(label=heading, xalign=0.0)
        h.get_style_context().add_class("card-heading")
        top.pack_start(h, True, True, 0)
        top.pack_end(pill, False, False, 0)
        val.get_style_context().add_class("card-value")
        val.set_ellipsize(Pango.EllipsizeMode.END)
        sub.get_style_context().add_class("muted-text")
        sub.set_ellipsize(Pango.EllipsizeMode.END)
        card.pack_start(top, False, False, 0)
        card.pack_start(val, False, False, 0)
        card.pack_start(sub, False, False, 0)
        return card

    def _add_finding_card(self, parent: Gtk.Box, title: str, pill_kind: str, default_text: str) -> tuple[Gtk.Label, Gtk.Label]:
        card = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=5)
        card.get_style_context().add_class("card")
        top = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        t = Gtk.Label(label=title, xalign=0.0)
        t.get_style_context().add_class("card-title")
        pill = make_pill(pill_kind, pill_kind)
        top.pack_start(t, True, True, 0)
        top.pack_end(pill, False, False, 0)
        lbl = Gtk.Label(label=default_text, xalign=0.0)
        lbl.set_line_wrap(True)
        lbl.set_line_wrap_mode(Pango.WrapMode.WORD_CHAR)
        lbl.get_style_context().add_class("body-text")
        card.pack_start(top, False, False, 0)
        card.pack_start(lbl, False, False, 0)
        parent.pack_start(card, False, False, 0)
        return pill, lbl

    # ------------------------------------------------------------------
    # TAB 2 — My Plugged-In Gear (Live Auto-Detect + 1-Click Test)
    # ------------------------------------------------------------------

    def _build_tab2_gear(self) -> Gtk.Box:
        page = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12)
        page.set_margin_start(16)
        page.set_margin_end(16)
        page.set_margin_top(12)
        page.set_margin_bottom(14)

        page.pack_start(
            make_guide_banner(
                "Every radio, sensor, and screen plugged in locally or bridged from DEV-NODE appears below in plain English. "
                "Click 'Test Device' on any card for an instant live health check."
            ),
            False,
            False,
            0,
        )

        bar = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
        b_ref = Gtk.Button(label="Refresh Plugged-In Devices")
        b_ref.get_style_context().add_class("btn-primary")
        b_ref.connect("clicked", lambda *_: self.refresh_dashboard_async(announce=True))
        bar.pack_start(b_ref, False, False, 0)

        b_all = Gtk.Button(label="Test All Connected Devices")
        b_all.get_style_context().add_class("btn-accent")
        b_all.connect("clicked", self._on_test_all_devices_clicked)
        bar.pack_start(b_all, False, False, 0)

        self.lbl_gear_summary = Gtk.Label(label="Detecting plugged-in gear...", xalign=1.0)
        self.lbl_gear_summary.get_style_context().add_class("muted-text")
        bar.pack_end(self.lbl_gear_summary, True, True, 0)
        page.pack_start(bar, False, False, 0)

        gear_defs = [
            ("openwrt_router", "Home Router (GL.iNet GL-AXT1800)", "Paired OpenWrt 25.12.6 home router showing live uptime, CPU load, free RAM, SmartWAN uplink & traffic.", None),
            ("home_wifi", "Home Wi-Fi Baseline", "Protects your primary home Wi-Fi name and watches for unrecognized router copies.", None),
            ("rtlsdr_v4", "Radio, Airplane & Satellite Receiver (RTL-SDR Blog V4)", "Receives FM radio, NOAA weather, overhead 1090 MHz airplanes, weather satellites, and home sensors.", None),
            ("heltec_lora_v4", "Off-Grid LoRa Radio (Heltec WiFi LoRa 32 V4)", "Sends and receives long-range 915 MHz Meshtastic text messages without internet or cell towers.", None),
            ("ar9271", "Dedicated Wi-Fi Listener (Atheros AR9271)", "Passively listens to 2.4 GHz Wi-Fi activity without interrupting your home internet connection.", None),
            ("tplink_bt53", "Long-Range Bluetooth 5.3 Adapter (TP-Link)", "Finds nearby and extended-range Bluetooth speakers, wearables, beacons, and smart trackers.", None),
            ("esp32_c5_wifi6_kit", "Dual-Band Wi-Fi 6 Scout (Waveshare ESP32-C5 Kit)", "Continuously scans both 2.4 GHz and 5 GHz Wi-Fi 6 networks plus Bluetooth 5 with external antenna.", None),
            ("esp32_c5_zero", "Smart-Home Zigbee & Thread Sensor (Waveshare ESP32-C5 Zero)", "Dedicated full-time listener across all 16 Zigbee/Thread smart-home channels with zero blind spots.", None),
            ("lilygo_tdongle_s3", "Pocket Color Screen Dongle (LILYGO T-Dongle-S3)", "Shows live Wi-Fi & Bluetooth counts on its built-in color screen and plugs directly into your OnePlus phone.", "cycle_hud"),
            ("esp32_cyd", "Touchscreen Recon Display (ESP32 CYD 2.8\")", "Standalone 2.8-inch touchscreen scanner for passive Wi-Fi, Bluetooth, and FAA Drone RemoteID checks.", None),
            ("usb_gps", "USB GPS Receiver (GT-U7)", "Hot-plug USB GPS that adds exact map coordinates and driving speed to your car wardrive logs.", None),
        ]

        grid = Gtk.Grid(column_spacing=12, row_spacing=12)
        grid.set_column_homogeneous(True)
        for idx, (dev_id, title, desc, extra) in enumerate(gear_defs):
            card = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
            card.get_style_context().add_class("card")

            hdr = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
            tl = Gtk.Label(label=title, xalign=0.0)
            tl.get_style_context().add_class("card-title")
            tl.set_line_wrap(True)
            pill = make_pill("CHECKING", "active")
            hdr.pack_start(tl, True, True, 0)
            hdr.pack_end(pill, False, False, 0)
            card.pack_start(hdr, False, False, 0)

            dl = Gtk.Label(label=desc, xalign=0.0)
            dl.set_line_wrap(True)
            dl.get_style_context().add_class("muted-text")
            card.pack_start(dl, False, False, 0)

            reading = Gtk.Label(label="Ready to check...", xalign=0.0)
            reading.set_line_wrap(True)
            reading.get_style_context().add_class("body-text")
            card.pack_start(reading, True, True, 0)

            btn_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
            btn_test = Gtk.Button(label="Test This Device")
            btn_test.connect("clicked", lambda _b, did=dev_id: self.run_single_device_test(did))
            btn_row.pack_start(btn_test, False, False, 0)

            btn_extra = None
            if extra == "cycle_hud":
                btn_extra = Gtk.Button(label="Cycle Screen Page")
                btn_extra.get_style_context().add_class("btn-chip")
                btn_extra.connect("clicked", self._on_cycle_tdongle_hud)
                btn_row.pack_start(btn_extra, False, False, 0)

            card.pack_end(btn_row, False, False, 0)
            grid.attach(card, idx % 2, idx // 2, 1, 1)
            self._gear_cards[dev_id] = {
                "card": card,
                "pill": pill,
                "reading": reading,
                "btn_test": btn_test,
                "btn_extra": btn_extra,
            }

        page.pack_start(grid, False, False, 0)
        return page

    # ------------------------------------------------------------------
    # TAB 3 — Radio, Airplanes & Satellites (RTL-SDR Blog V4)
    # ------------------------------------------------------------------

    def _build_tab3_sdr(self) -> Gtk.Box:
        page = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12)
        page.set_margin_start(16)
        page.set_margin_end(16)
        page.set_margin_top(12)
        page.set_margin_bottom(14)

        page.pack_start(
            make_guide_banner(
                "Listen to local FM radio, NOAA weather broadcasts, airport towers, overhead 1090 MHz airplanes, or wireless home sensors. "
                "Switching between modes automatically hands off the RTL-SDR Blog V4 so it never says 'device busy'."
            ),
            False,
            False,
            0,
        )

        # Prominent Active SDR Bar + Live Signal Meter + Red Stop SDR Button
        active_bar = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=12)
        active_bar.get_style_context().add_class("sdr-active-bar")

        st_col = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=3)
        self.lbl_sdr_now = Gtk.Label(label="Currently Playing / Scanning: Idle (Ready)", xalign=0.0)
        self.lbl_sdr_now.get_style_context().add_class("card-title")
        self.lbl_sdr_audio_hint = Gtk.Label(label="Checking audio output...", xalign=0.0)
        self.lbl_sdr_audio_hint.get_style_context().add_class("muted-text")
        st_col.pack_start(self.lbl_sdr_now, False, False, 0)
        st_col.pack_start(self.lbl_sdr_audio_hint, False, False, 0)
        active_bar.pack_start(st_col, True, True, 0)

        meter_col = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=3)
        meter_col.set_size_request(210, -1)
        self.lbl_sdr_meter = Gtk.Label(label="Live Signal Meter: 0%", xalign=0.0)
        self.lbl_sdr_meter.get_style_context().add_class("muted-text")
        self.sdr_level_bar = Gtk.ProgressBar()
        self.sdr_level_bar.set_fraction(0.0)
        meter_col.pack_start(self.lbl_sdr_meter, False, False, 0)
        meter_col.pack_start(self.sdr_level_bar, False, False, 0)
        active_bar.pack_start(meter_col, False, False, 0)

        bt_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        bt_lbl = Gtk.Label(label="4.5V Antenna Power:")
        bt_lbl.get_style_context().add_class("muted-text")
        self.sw_biast = Gtk.Switch()
        self.sw_biast.set_valign(Gtk.Align.CENTER)
        self.sw_biast.connect("state-set", self._on_biast_toggled)
        self._sdr_widgets.append(self.sw_biast)
        bt_box.pack_start(bt_lbl, False, False, 0)
        bt_box.pack_start(self.sw_biast, False, False, 0)
        active_bar.pack_start(bt_box, False, False, 0)

        self.btn_stop_sdr = Gtk.Button(label="Stop SDR")
        self.btn_stop_sdr.get_style_context().add_class("btn-danger")
        self.btn_stop_sdr.connect("clicked", self._on_stop_sdr_clicked)
        active_bar.pack_end(self.btn_stop_sdr, False, False, 0)

        page.pack_start(active_bar, False, False, 0)

        # 4 Crystal-Clear SDR Cards (2x2 Grid)
        sdr_grid = Gtk.Grid(column_spacing=12, row_spacing=12)
        sdr_grid.set_column_homogeneous(True)

        # Card 1: FM Radio Player
        c_fm = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        c_fm.get_style_context().add_class("card")
        t1 = Gtk.Label(label="1 · FM Radio Player (88 – 108 MHz)", xalign=0.0)
        t1.get_style_context().add_class("card-title")
        c_fm.pack_start(t1, False, False, 0)
        c_fm.pack_start(Gtk.Label(label="Click any local FM preset or slide to your favorite station:", xalign=0.0), False, False, 0)

        fm_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        for freq in (92.5, 93.3, 96.5, 99.9, 101.5):
            b = Gtk.Button(label=f"{freq:.1f}")
            b.get_style_context().add_class("btn-chip")
            b.connect("clicked", lambda _btn, f=freq: self.tune_sdr_audio(f, "wbfm", 0, f"FM Radio {f:.1f} MHz"))
            self._sdr_widgets.append(b)
            fm_row.pack_start(b, True, True, 0)
        c_fm.pack_start(fm_row, False, False, 0)

        slider_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        self.fm_scale = Gtk.Scale.new_with_range(Gtk.Orientation.HORIZONTAL, 88.1, 107.9, 0.2)
        self.fm_scale.set_value(101.5)
        self.fm_scale.set_digits(1)
        self.fm_scale.set_value_pos(Gtk.PositionType.RIGHT)
        self._sdr_widgets.append(self.fm_scale)
        slider_row.pack_start(self.fm_scale, True, True, 0)

        b_tune_fm = Gtk.Button(label="Play Tuned FM")
        b_tune_fm.get_style_context().add_class("btn-primary")
        b_tune_fm.connect(
            "clicked",
            lambda *_: self.tune_sdr_audio(round(self.fm_scale.get_value(), 1), "wbfm", 0, f"FM Radio {self.fm_scale.get_value():.1f} MHz"),
        )
        self._sdr_widgets.append(b_tune_fm)
        slider_row.pack_start(b_tune_fm, False, False, 0)
        c_fm.pack_start(slider_row, False, False, 0)
        sdr_grid.attach(c_fm, 0, 0, 1, 1)

        # Card 2: NOAA Weather & Airport Tower (ATC)
        c_wx = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        c_wx.get_style_context().add_class("card")
        t2 = Gtk.Label(label="2 · NOAA Weather & Airport Tower (ATC)", xalign=0.0)
        t2.get_style_context().add_class("card-title")
        c_wx.pack_start(t2, False, False, 0)
        c_wx.pack_start(Gtk.Label(label="Auto-find the strongest local weather broadcast or listen to overhead pilots:", xalign=0.0), False, False, 0)

        wx_r1 = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        b_noaa_auto = Gtk.Button(label="Auto-Find Strongest NOAA Weather")
        b_noaa_auto.get_style_context().add_class("btn-primary")
        b_noaa_auto.connect("clicked", self._on_noaa_auto_clicked)
        self._sdr_widgets.append(b_noaa_auto)
        wx_r1.pack_start(b_noaa_auto, True, True, 0)

        b_noaa_55 = Gtk.Button(label="NOAA 162.550 MHz")
        b_noaa_55.connect("clicked", lambda *_: self.tune_sdr_audio(162.550, "nfm", 0, "NOAA Weather 162.550 MHz"))
        self._sdr_widgets.append(b_noaa_55)
        wx_r1.pack_start(b_noaa_55, False, False, 0)
        c_wx.pack_start(wx_r1, False, False, 0)

        wx_r2 = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        for lbl_txt, freq, mode, sq in (
            ("Airport Tower (119.1 AM)", 119.100, "am", 15),
            ("Local Airport UNICOM (122.8 AM)", 122.800, "am", 15),
            ("Aviation Guard (121.5 AM)", 121.500, "am", 15),
        ):
            b = Gtk.Button(label=lbl_txt)
            b.get_style_context().add_class("btn-chip")
            b.connect("clicked", lambda _btn, f=freq, m=mode, q=sq, t=lbl_txt: self.tune_sdr_audio(f, m, q, t))
            self._sdr_widgets.append(b)
            wx_r2.pack_start(b, True, True, 0)
        c_wx.pack_start(wx_r2, False, False, 0)
        sdr_grid.attach(c_wx, 1, 0, 1, 1)

        # Card 3: Live Airplane Radar (1090 MHz ADS-B)
        c_air = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        c_air.get_style_context().add_class("card")
        air_hdr = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        t3 = Gtk.Label(label="3 · Live Airplane Radar (1090 MHz ADS-B)", xalign=0.0)
        t3.get_style_context().add_class("card-title")
        self.lbl_adsb_stats = make_pill("IDLE", "dim")
        air_hdr.pack_start(t3, True, True, 0)
        air_hdr.pack_end(self.lbl_adsb_stats, False, False, 0)
        c_air.pack_start(air_hdr, False, False, 0)

        air_btns = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        self.btn_adsb_start = Gtk.Button(label="Start Live Airplane Radar")
        self.btn_adsb_start.get_style_context().add_class("btn-primary")
        self.btn_adsb_start.connect("clicked", self._on_start_adsb_clicked)
        self._sdr_widgets.append(self.btn_adsb_start)
        air_btns.pack_start(self.btn_adsb_start, False, False, 0)

        self.lbl_adsb_note = Gtk.Label(label="Click Start to track commercial and private planes flying overhead.", xalign=0.0)
        self.lbl_adsb_note.get_style_context().add_class("muted-text")
        self.lbl_adsb_note.set_ellipsize(Pango.EllipsizeMode.END)
        air_btns.pack_start(self.lbl_adsb_note, True, True, 0)
        c_air.pack_start(air_btns, False, False, 0)

        self.adsb_store = Gtk.ListStore(str, str, str, str, str, str)
        adsb_tv = Gtk.TreeView(model=self.adsb_store)
        for col_i, col_name in enumerate(("Aircraft ID", "Flight / Callsign", "Altitude", "Speed", "Messages", "Signal")):
            r = Gtk.CellRendererText()
            col = Gtk.TreeViewColumn(col_name, r, text=col_i)
            col.set_resizable(True)
            adsb_tv.append_column(col)
        adsb_sc = Gtk.ScrolledWindow()
        adsb_sc.set_size_request(-1, 148)
        adsb_sc.add(adsb_tv)
        c_air.pack_start(adsb_sc, True, True, 0)
        sdr_grid.attach(c_air, 0, 1, 1, 1)

        # Card 4: Weather Sensors (433/915 MHz) + Band Chart + Pro SDR Apps
        c_sens = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        c_sens.get_style_context().add_class("card")
        t4 = Gtk.Label(label="4 · Weather & Tire-Pressure Sensors + Pro Apps", xalign=0.0)
        t4.get_style_context().add_class("card-title")
        c_sens.pack_start(t4, False, False, 0)

        s_btns = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        b_sens_live = Gtk.Button(label="Listen to 433/915 MHz Sensors")
        b_sens_live.get_style_context().add_class("btn-primary")
        b_sens_live.connect("clicked", self._on_start_sensors_clicked)
        self._sdr_widgets.append(b_sens_live)
        s_btns.pack_start(b_sens_live, False, False, 0)

        b_sw_fm = Gtk.Button(label="Sweep FM Band")
        b_sw_fm.get_style_context().add_class("btn-chip")
        b_sw_fm.connect("clicked", lambda *_: self.run_sdr_spectrum_sweep(88.0, 108.0, "FM Broadcast (88 – 108 MHz)"))
        self._sdr_widgets.append(b_sw_fm)
        s_btns.pack_start(b_sw_fm, False, False, 0)

        b_sw_air = Gtk.Button(label="Sweep Airband")
        b_sw_air.get_style_context().add_class("btn-chip")
        b_sw_air.connect("clicked", lambda *_: self.run_sdr_spectrum_sweep(118.0, 136.0, "Airport Airband (118 – 136 MHz)"))
        self._sdr_widgets.append(b_sw_air)
        s_btns.pack_start(b_sw_air, False, False, 0)
        c_sens.pack_start(s_btns, False, False, 0)

        self.lbl_sensors_feed = Gtk.Label(
            label="Wireless outdoor thermometers, rain gauges, and car tire-pressure sensors will list here when heard.",
            xalign=0.0,
        )
        self.lbl_sensors_feed.set_line_wrap(True)
        self.lbl_sensors_feed.get_style_context().add_class("muted-text")
        c_sens.pack_start(self.lbl_sensors_feed, False, False, 0)

        self.spectrum_chart = SpectrumBarWidget()
        c_sens.pack_start(self.spectrum_chart, False, False, 0)

        pro_lbl = Gtk.Label(label="Open Pro SDR Apps (automatically releases RTL-SDR first):", xalign=0.0)
        pro_lbl.get_style_context().add_class("muted-text")
        c_sens.pack_start(pro_lbl, False, False, 0)

        pro_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        b_iq = Gtk.Button(label="Stream IQ (:1234)")
        b_iq.get_style_context().add_class("btn-chip")
        b_iq.set_tooltip_text("Start live rtl_tcp://127.0.0.1:1234 raw IQ stream for SDR++ / GQRX / SatDump")
        b_iq.connect("clicked", self._on_start_rtltcp_clicked)
        self._sdr_widgets.append(b_iq)
        pro_row.pack_start(b_iq, True, True, 0)
        for key, title in (
            ("sdrpp", "SDR++"),
            ("gqrx", "GQRX"),
            ("satdump", "SatDump"),
            ("cubicsdr", "CubicSDR"),
        ):
            b = Gtk.Button(label=title)
            b.get_style_context().add_class("btn-chip")
            b.connect("clicked", lambda _btn, k=key, nm=title: self._on_launch_pro_sdr(k, nm))
            self._sdr_widgets.append(b)
            pro_row.pack_start(b, True, True, 0)
        c_sens.pack_start(pro_row, False, False, 0)
        sdr_grid.attach(c_sens, 1, 1, 1, 1)
        self._sdr_cards = [c_fm, c_wx, c_air, c_sens]

        page.pack_start(sdr_grid, True, True, 0)
        return page

    # ------------------------------------------------------------------
    # TAB 4 — LoRa Off-Grid Chat (915 MHz Meshtastic)
    # ------------------------------------------------------------------

    def _build_tab4_lora(self) -> Gtk.Box:
        page = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12)
        page.set_margin_start(16)
        page.set_margin_end(16)
        page.set_margin_top(12)
        page.set_margin_bottom(14)

        page.pack_start(
            make_guide_banner(
                "Send long-range off-grid text messages over 915 MHz LoRa without Wi-Fi or cell service. "
                "Your Heltec V4 radio listens 24/7 in the background—always keep its 915 MHz antenna attached."
            ),
            False,
            False,
            0,
        )

        # 4 Status Pills Row
        top = Gtk.Grid(column_spacing=12, row_spacing=8)
        top.set_column_homogeneous(True)

        self.lora_id_pill = make_pill("ONLINE", "safe")
        self.lora_id_val = Gtk.Label(label="DEV-NODE Lab (915 MHz LoRa)", xalign=0.0)
        self.lora_id_sub = Gtk.Label(label="Heltec WiFi LoRa 32 V4", xalign=0.0)
        top.attach(self._make_summary_card("YOUR RADIO", self.lora_id_pill, self.lora_id_val, self.lora_id_sub), 0, 0, 1, 1)

        p_f = make_pill("US 915 MHz", "active")
        top.attach(self._make_summary_card("FREQUENCY & CHANNEL", p_f, Gtk.Label(label="906.875 MHz · LongFast", xalign=0.0), Gtk.Label(label="Channel 0 (Public Mesh)", xalign=0.0)), 1, 0, 1, 1)

        p_a = make_pill("SAFETY", "warn")
        top.attach(self._make_summary_card("ANTENNA CHECK", p_a, Gtk.Label(label="915 MHz Antenna Required", xalign=0.0), Gtk.Label(label="Keep screwed on before sending", xalign=0.0)), 2, 0, 1, 1)

        self.lora_peers_pill = make_pill("LISTENING", "active")
        self.lora_peers_val = Gtk.Label(label="0 Nearby Radios Heard", xalign=0.0)
        self.lora_peers_sub = Gtk.Label(label="Auto-updates when neighbors transmit", xalign=0.0)
        top.attach(self._make_summary_card("NEARBY RADIOS", self.lora_peers_pill, self.lora_peers_val, self.lora_peers_sub), 3, 0, 1, 1)
        page.pack_start(top, False, False, 0)

        # Two-column body: Left = Nearby Radios Table, Right = Off-Grid Chat
        split = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=14)

        left = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        left.get_style_context().add_class("card")
        left.set_size_request(540, -1)

        lh = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        lt = Gtk.Label(label="Nearby LoRa Radios Heard", xalign=0.0)
        lt.get_style_context().add_class("card-title")
        lh.pack_start(lt, True, True, 0)

        btn_scan_lora = Gtk.Button(label="Scan for Nearby LoRa Radios")
        btn_scan_lora.get_style_context().add_class("btn-primary")
        btn_scan_lora.connect("clicked", self._on_scan_lora_clicked)
        self._lora_widgets.append(btn_scan_lora)
        lh.pack_end(btn_scan_lora, False, False, 0)
        left.pack_start(lh, False, False, 0)

        self.lbl_lora_status_note = Gtk.Label(
            label="Listening 24/7 on 906.875 MHz LongFast. When another Meshtastic radio comes within range, it appears here automatically.",
            xalign=0.0,
        )
        self.lbl_lora_status_note.set_line_wrap(True)
        self.lbl_lora_status_note.get_style_context().add_class("muted-text")
        left.pack_start(self.lbl_lora_status_note, False, False, 0)

        self.lora_nodes_store = Gtk.ListStore(str, str, str, str, str)
        ntv = Gtk.TreeView(model=self.lora_nodes_store)
        for ci, cn in enumerate(("Radio Name", "Node ID", "Status", "Signal (SNR)", "Last Heard")):
            col = Gtk.TreeViewColumn(cn, Gtk.CellRendererText(), text=ci)
            col.set_resizable(True)
            ntv.append_column(col)
        nsc = Gtk.ScrolledWindow()
        nsc.set_size_request(-1, 225)
        nsc.add(ntv)
        left.pack_start(nsc, True, True, 0)

        self.lbl_lora_watchdog = Gtk.Label(
            label="24/7 Watchdog: Checking background 915 MHz LoRa peer alerts every 10 minutes.",
            xalign=0.0,
        )
        self.lbl_lora_watchdog.set_line_wrap(True)
        self.lbl_lora_watchdog.get_style_context().add_class("muted-text")
        left.pack_start(self.lbl_lora_watchdog, False, False, 0)
        split.pack_start(left, False, True, 0)

        right = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        right.get_style_context().add_class("card")

        rt = Gtk.Label(label="Off-Grid Message Feed", xalign=0.0)
        rt.get_style_context().add_class("card-title")
        right.pack_start(rt, False, False, 0)

        self.lbl_lora_receipt = Gtk.Label(
            label="Type a message below and press Send to broadcast over 906.875 MHz LoRa.",
            xalign=0.0,
        )
        self.lbl_lora_receipt.set_line_wrap(True)
        self.lbl_lora_receipt.get_style_context().add_class("muted-text")
        right.pack_start(self.lbl_lora_receipt, False, False, 0)

        chat_sc = Gtk.ScrolledWindow()
        chat_sc.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        chat_sc.set_size_request(-1, 240)
        chat_inner = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
        chat_inner.get_style_context().add_class("chat-box")
        self.lbl_lora_feed = Gtk.Label(xalign=0.0, yalign=0.0)
        self.lbl_lora_feed.set_line_wrap(True)
        self.lbl_lora_feed.set_selectable(True)
        chat_inner.pack_start(self.lbl_lora_feed, True, True, 0)
        chat_sc.add(chat_inner)
        right.pack_start(chat_sc, True, True, 0)

        dest_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        dest_row.pack_start(Gtk.Label(label="Send To:"), False, False, 0)
        self.combo_lora_dest = Gtk.ComboBoxText()
        self.combo_lora_dest.append("^all", "Everyone Nearby (Channel 0 · LongFast)")
        self.combo_lora_dest.set_active_id("^all")
        self._lora_widgets.append(self.combo_lora_dest)
        dest_row.pack_start(self.combo_lora_dest, True, True, 0)
        right.pack_start(dest_row, False, False, 0)

        tx_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        self.entry_lora_msg = Gtk.Entry()
        self.entry_lora_msg.set_placeholder_text("Write an off-grid LoRa message (e.g. Hello from DEV-NODE Lab!)...")
        self.entry_lora_msg.connect("activate", self._on_send_lora_clicked)
        self._lora_widgets.append(self.entry_lora_msg)
        tx_row.pack_start(self.entry_lora_msg, True, True, 0)

        self.btn_send_lora = Gtk.Button(label="Send 915 MHz LoRa Message")
        self.btn_send_lora.get_style_context().add_class("btn-primary")
        self.btn_send_lora.connect("clicked", self._on_send_lora_clicked)
        self._lora_widgets.append(self.btn_send_lora)
        tx_row.pack_start(self.btn_send_lora, False, False, 0)
        right.pack_start(tx_row, False, False, 0)

        split.pack_start(right, True, True, 0)
        page.pack_start(split, True, True, 0)
        return page

    # ------------------------------------------------------------------
    # TAB 5 — Car Mode & Saved Maps
    # ------------------------------------------------------------------

    def _build_tab5_car_maps(self) -> Gtk.Box:
        page = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12)
        page.set_margin_start(16)
        page.set_margin_end(16)
        page.set_margin_top(12)
        page.set_margin_bottom(14)

        page.pack_start(
            make_guide_banner(
                "Take DEV-NODE on the road: check your USB GPS and Tailscale AI link, turn on Headless Car Boot Mode "
                "before unplugging your monitor, or open your saved offline maps and AI briefings."
            ),
            False,
            False,
            0,
        )

        # 3-Step Mobile Checklist
        step_grid = Gtk.Grid(column_spacing=12, row_spacing=10)
        step_grid.set_column_homogeneous(True)

        self.car_gps_pill = make_pill("UNPLUGGED", "dim")
        self.car_gps_val = Gtk.Label(label="USB GPS Not Plugged In", xalign=0.0)
        self.car_gps_sub = Gtk.Label(label="Plug GT-U7 USB GPS anytime — auto-detected", xalign=0.0)
        step_grid.attach(self._make_summary_card("STEP 1 · USB GPS MAP TAGGER", self.car_gps_pill, self.car_gps_val, self.car_gps_sub), 0, 0, 1, 1)

        self.car_ts_pill = make_pill("SAFE", "safe")
        self.car_ts_val = Gtk.Label(label="Auto LAN → Tailscale Ready", xalign=0.0)
        self.car_ts_sub = Gtk.Label(label="Syncs automatically when back in range or on hotspot", xalign=0.0)
        step_grid.attach(self._make_summary_card("STEP 2 · DEV-BRAIN RTX 5080 LINK", self.car_ts_pill, self.car_ts_val, self.car_ts_sub), 1, 0, 1, 1)

        # Step 3 Card with Switch
        c_boot = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        c_boot.get_style_context().add_class("card")
        bh = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        bl = Gtk.Label(label="STEP 3 · HEADLESS CAR BOOT MODE", xalign=0.0)
        bl.get_style_context().add_class("card-heading")
        self.sw_car_boot = Gtk.Switch()
        self.sw_car_boot.connect("state-set", self._on_car_boot_toggled)
        bh.pack_start(bl, True, True, 0)
        bh.pack_end(self.sw_car_boot, False, False, 0)
        c_boot.pack_start(bh, False, False, 0)
        self.lbl_car_boot_val = Gtk.Label(label="OFF (Desk Mode)", xalign=0.0)
        self.lbl_car_boot_val.get_style_context().add_class("card-value")
        c_boot.pack_start(self.lbl_car_boot_val, False, False, 0)
        bsub = Gtk.Label(label="Turn ON before unplugging monitor to auto-scan on USB-C battery", xalign=0.0)
        bsub.set_line_wrap(True)
        bsub.get_style_context().add_class("muted-text")
        c_boot.pack_start(bsub, False, False, 0)
        step_grid.attach(c_boot, 2, 0, 1, 1)
        page.pack_start(step_grid, False, False, 0)

        # Mobile Controls Row
        ctrl = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
        self.btn_car_live = Gtk.Button(label="Start Live Car Wardrive (60s Rolling)")
        self.btn_car_live.get_style_context().add_class("btn-primary")
        self.btn_car_live.connect("clicked", self._on_toggle_car_wardrive)
        ctrl.pack_start(self.btn_car_live, False, False, 0)

        b_voice = Gtk.Button(label="Test Voice Co-Pilot")
        b_voice.get_style_context().add_class("btn-accent")
        b_voice.connect("clicked", self._on_test_voice_clicked)
        ctrl.pack_start(b_voice, False, False, 0)

        b_sync = Gtk.Button(label="Sync Captures to DEV-BRAIN Now")
        b_sync.connect("clicked", self._on_sync_now_clicked)
        ctrl.pack_start(b_sync, False, False, 0)

        b_kit = Gtk.Button(label="Build / Refresh Off-Grid Master Kit")
        b_kit.get_style_context().add_class("btn-chip")
        b_kit.connect("clicked", self._on_build_offgrid_kit_clicked)
        ctrl.pack_start(b_kit, False, False, 0)

        b_open = Gtk.Button(label="Open Saved Maps & Briefings")
        b_open.connect("clicked", self._on_open_maps_folder)
        ctrl.pack_end(b_open, False, False, 0)
        page.pack_start(ctrl, False, False, 0)

        # Bootloader & Safe Reboot Status Card (Pi 5 2712 EEPROM + dev-node-postboot-verify.service)
        ee_card = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=12)
        ee_card.get_style_context().add_class("card")
        ee_left = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
        ee_hdr = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        ee_t = Gtk.Label(label="Bootloader & Safe Reboot Status (Pi 5 2712 EEPROM)", xalign=0.0)
        ee_t.get_style_context().add_class("card-title")
        self.ee_pill = make_pill("CHECKING", "active")
        ee_hdr.pack_start(ee_t, True, True, 0)
        ee_hdr.pack_end(self.ee_pill, False, False, 0)
        ee_left.pack_start(ee_hdr, False, False, 0)
        self.lbl_ee_summary = Gtk.Label(label="Checking Pi 5 2712 EEPROM bootloader & post-boot self-verifier...", xalign=0.0)
        self.lbl_ee_summary.set_line_wrap(True)
        self.lbl_ee_summary.get_style_context().add_class("body-text")
        ee_left.pack_start(self.lbl_ee_summary, False, False, 0)
        self.lbl_ee_sub = Gtk.Label(label="Post-boot self-verifier automatically checks EEPROM, 8 USB radios, :18443 & RTX 5080 20s after reboot.", xalign=0.0)
        self.lbl_ee_sub.set_line_wrap(True)
        self.lbl_ee_sub.get_style_context().add_class("muted-text")
        ee_left.pack_start(self.lbl_ee_sub, False, False, 0)
        ee_card.pack_start(ee_left, True, True, 0)

        self.btn_reboot_eeprom = Gtk.Button(label="Reboot DEV-NODE to Apply EEPROM")
        self.btn_reboot_eeprom.get_style_context().add_class("btn-danger")
        self.btn_reboot_eeprom.set_valign(Gtk.Align.CENTER)
        self.btn_reboot_eeprom.connect("clicked", self._on_reboot_eeprom_clicked)
        ee_card.pack_end(self.btn_reboot_eeprom, False, False, 0)
        page.pack_start(ee_card, False, False, 0)

        # Saved Scans & Briefings Table
        hist_card = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        hist_card.get_style_context().add_class("card")
        ht = Gtk.Label(label="Saved Scans, Offline GeoJSON Maps & AI Briefings (Click any row to view on Home tab)", xalign=0.0)
        ht.get_style_context().add_class("card-title")
        hist_card.pack_start(ht, False, False, 0)

        self.sessions_store = Gtk.ListStore(str, str, str, str, str, str)
        stv = Gtk.TreeView(model=self.sessions_store)
        for ci, cn in enumerate(("Session ID", "Scan Label", "Mode", "Wi-Fi Found", "Bluetooth Found", "Home Wi-Fi Status")):
            col = Gtk.TreeViewColumn(cn, Gtk.CellRendererText(), text=ci)
            col.set_resizable(True)
            stv.append_column(col)
        stv.connect("row-activated", self._on_session_row_activated)
        ssc = Gtk.ScrolledWindow()
        ssc.set_size_request(-1, 210)
        ssc.add(stv)
        hist_card.pack_start(ssc, True, True, 0)
        page.pack_start(hist_card, True, True, 0)
        return page

    # ------------------------------------------------------------------
    # Safe Single-Flight Background Status & Fast Live SDR UI Tick
    # ------------------------------------------------------------------

    def _on_periodic_dashboard_tick(self) -> bool:
        self.refresh_dashboard_async(announce=False)
        return True

    def refresh_dashboard_async(self, announce: bool = False) -> None:
        if self._refresh_busy:
            return
        self._refresh_busy = True
        if announce:
            self.start_busy("Checking plugged-in gear, DEV-BRAIN AI link, and Pi 5 health...", None)

        def worker() -> None:
            try:
                dash, sdr_st = self.backend.get_dashboard_and_sdr_status()
            except Exception as exc:
                dash = {"error": str(exc)}
                sdr_st = {}

            def apply() -> bool:
                self._refresh_busy = False
                if "error" not in dash:
                    self._apply_dashboard(dash, sdr_st)
                if announce:
                    self.finish_busy("Status refreshed — all connected & DEV-NODE bridged gear is up to date.")
                return False

            GLib.idle_add(apply)

        threading.Thread(target=worker, daemon=True).start()

    def _apply_dashboard(self, dash: dict[str, Any], sdr_st: dict[str, Any]) -> None:
        bridge_on = bool(dash.get("bridge_active"))
        loc_cnt = int(dash.get("local_gear_count", 0))
        rem_cnt = int(dash.get("remote_gear_count", 0))
        gear_cnt = int(dash.get("connected_gear_count", 0))

        if bridge_on and rem_cnt > 0:
            mode_tag = "LIVE STREAM · DEV-NODE" if dash.get("bridge_mode") == "http-18443" else "DEV-NODE BRIDGE"
            set_pill_style(
                self.lbl_bridge_pill,
                f"{mode_tag} ({rem_cnt} RADIOS)" + (f" +{loc_cnt} LOCAL" if loc_cnt else ""),
                "safe",
            )
        elif self.backend.native_devnode:
            set_pill_style(self.lbl_bridge_pill, f"LOCAL USB DIRECT · {gear_cnt} RADIOS", "safe" if gear_cnt else "active")
        else:
            set_pill_style(self.lbl_bridge_pill, f"LOCAL USB · {gear_cnt} CONNECTED", "active" if gear_cnt else "dim")

        # 1. Home Wi-Fi Card
        hw_st = dash.get("home_wifi_status", "Safe & Verified")
        set_pill_style(self.sum_wifi_pill, "SAFE" if "Safe" in hw_st else "ACTION NEEDED", "safe" if "Safe" in hw_st else "alert")
        self.sum_wifi_val.set_text(hw_st)
        self.sum_wifi_sub.set_text(dash.get("home_wifi_detail", "Trusted home baseline verified"))

        # 1b. Home Router (GL.iNet GL-AXT1800) Card
        rt = dash.get("router") or {}
        if rt.get("reachable"):
            up_ok = bool(rt.get("uplink_ok"))
            set_pill_style(self.sum_router_pill, "ONLINE" if up_ok else "NO WAN", "safe" if up_ok else "warn")
            self.sum_router_val.set_text(str(rt.get("active_uplink") or "Online"))
            self.sum_router_sub.set_text(
                f"Up {rt.get('uptime_human', '?')} · {rt.get('mem_avail_mb', 0)}/{rt.get('mem_total_mb', 0)} MiB · "
                f"↓{float(rt.get('rx_gb', 0)):.1f}G ↑{float(rt.get('tx_gb', 0)):.1f}G"
            )
        else:
            set_pill_style(self.sum_router_pill, "AWAY MODE", "dim")
            self.sum_router_val.set_text("Away / Mobile Mode")
            self.sum_router_sub.set_text("Paired OpenWrt router off current LAN")

        # 1c. Recent 24/7 Watchdog & LoRa Events Strip (Tab 1 & Tab 4)
        evs = dash.get("guardian_events") or []
        if evs:
            ev0 = evs[0]
            sev0 = str(ev0.get("severity") or "safe")
            pill_lbl = "ALERT" if sev0 == "alert" else ("HEADS UP" if sev0 == "warn" else "ALL CLEAR")
            set_pill_style(self.find_wd_pill, pill_lbl, "alert" if sev0 == "alert" else ("warn" if sev0 == "warn" else "safe"))
            ts_short = str(ev0.get("timestamp", ""))[11:19]
            self.find_wd_lbl.set_text(f"[{ts_short} UTC] {ev0.get('summary', ev0.get('title', 'Check OK'))}")
            lora_evs = [e for e in evs if e.get("kind") == "lora_new_peer"]
            if lora_evs:
                self.lbl_lora_watchdog.set_text(f"24/7 Watchdog Alert: {lora_evs[0].get('summary', '')}")
            else:
                ts0 = str(ev0.get("timestamp", ""))[11:19]
                lcnt = ((ev0.get("lora") or {}).get("remote_peers_count", 0))
                self.lbl_lora_watchdog.set_text(
                    f"24/7 Watchdog ({ts0} UTC): {lcnt} external 915 MHz peer(s) heard · auto-checks every 10 min with zero SDR interruption."
                )

        # 1d. Bootloader & Safe Reboot Status (Tab 5)
        ee = dash.get("eeprom") or {}
        if ee.get("supported"):
            staged = bool(ee.get("update_staged"))
            up_to_date = bool(ee.get("up_to_date"))
            if staged:
                set_pill_style(self.ee_pill, "UPDATE STAGED", "warn")
                self.btn_reboot_eeprom.set_label(f"Reboot DEV-NODE ({ee.get('staged_date', '2026-12-02')} EEPROM)")
            elif up_to_date:
                set_pill_style(self.ee_pill, "UP TO DATE", "safe")
                self.btn_reboot_eeprom.set_label("Reboot DEV-NODE")
            else:
                set_pill_style(self.ee_pill, "READY", "active")
            self.lbl_ee_summary.set_text(str(ee.get("summary") or "Pi 5 2712 EEPROM status available."))
            pb_on = "Enabled" if ee.get("postboot_verifier_enabled") else "Disabled"
            pb_at = ee.get("last_postboot_at") or "Awaiting next reboot"
            self.lbl_ee_sub.set_text(f"Post-boot self-verifier: {pb_on} (runs 20s after cold boot) · Last report: {pb_at}")
        else:
            set_pill_style(self.ee_pill, "PI 5 ONLY", "dim")
            self.lbl_ee_summary.set_text("Connect to DEV-NODE live bridge to view Pi 5 2712 EEPROM bootloader status.")

        # 2. Plugged-In Gear Card
        if bridge_on and rem_cnt > 0 and loc_cnt == 0:
            set_pill_style(self.sum_gear_pill, f"{gear_cnt} VIA DEV-NODE", "safe")
            self.sum_gear_val.set_text(f"{gear_cnt} Radios Ready")
            self.sum_gear_sub.set_text(f"Bridged live to {dash.get('bridge_host', 'DEV-NODE')}")
            self.lbl_gear_summary.set_text(f"{gear_cnt} live radio/sensor devices bridged from {dash.get('bridge_host', 'DEV-NODE')} (local USB hot-plug ready)")
        else:
            set_pill_style(self.sum_gear_pill, f"{gear_cnt} ONLINE" if gear_cnt else "0 PLUGGED IN", "safe" if gear_cnt >= 6 else ("active" if gear_cnt else "dim"))
            self.sum_gear_val.set_text(f"{gear_cnt} Connected")
            self.sum_gear_sub.set_text("All USB radios & scouts ready" if gear_cnt >= 8 else "Plug in any USB radio anytime to activate")
            self.lbl_gear_summary.set_text(f"{gear_cnt} USB radio/sensor device(s) connected right now")

        # 3. DEV-BRAIN RTX 5080 AI Card
        ai_on = bool(dash.get("tunnel_online"))
        models = dash.get("ollama_models") or []
        path = str(dash.get("tunnel_path", "lan")).upper()
        if ai_on:
            set_pill_style(self.sum_ai_pill, "CONNECTED", "safe")
            self.sum_ai_val.set_text("Local RTX 5080 Direct" if not self.backend.native_devnode else f"Online · Fast {path}")
            self.sum_ai_sub.set_text(f"RTX 5080 ready ({len(models)} AI models loaded)")
            set_pill_style(self.car_ts_pill, "READY", "safe")
            self.car_ts_val.set_text(f"Connected via {path} (Auto-Failover Ready)")
        else:
            set_pill_style(self.sum_ai_pill, "OFFLINE", "warn")
            self.sum_ai_val.set_text("Waiting for DEV-BRAIN")
            self.sum_ai_sub.set_text("Captures still save safely offline")
            set_pill_style(self.car_ts_pill, "OFFLINE", "warn")
            self.car_ts_val.set_text("Offline — Saves Locally Until Reconnected")

        # 4. System / Pi 5 Health Card (Plain English — no raw hex, handles Kubuntu x86_64 cleanly!)
        h = dash.get("remote_pi_health") or dash.get("health") or {}
        temp_c = h.get("cpu_temp_c")
        thr_ok = str(h.get("throttled_hex", "0x0")) in ("0x0", "0x00000", "n/a", "", "None")
        free_gb = h.get("nvme_free_gb") or h.get("disk_free_gb") or 0
        if thr_ok and (temp_c is None or float(temp_c) < 75.0):
            set_pill_style(self.sum_pi_pill, "SAFE", "safe")
            self.sum_pi_val.set_text("Cool & Full Power")
        else:
            set_pill_style(self.sum_pi_pill, "NOTICE", "warn")
            self.sum_pi_val.set_text("Check Cooling / Power")
        t_txt = f"{float(temp_c):.0f}°C" if temp_c is not None else "Normal"
        host_tag = "Pi 5 " if dash.get("remote_pi_health") else ""
        self.sum_pi_sub.set_text(f"{host_tag}{t_txt} · {float(free_gb):.0f} GB storage free")

        # Update Tab 2 Gear Cards (Presence, Source Badge & Unplugged Button Grey-Out)
        presence = dash.get("presence") or {}
        gps_on = bool((dash.get("usb_gps") or {}).get("connected"))

        def _dev_meta(k: str) -> tuple[bool, str]:
            if k == "openwrt_router":
                return bool((dash.get("router") or {}).get("reachable")), ("dev-node" if bridge_on else "local")
            if k == "home_wifi":
                return True, ("dev-node" if bridge_on else "local")
            if k == "usb_gps":
                return gps_on, ("dev-node" if (bridge_on and not bool(((self.backend._local_presence.get("usb_gps") or {}) if isinstance(self.backend._local_presence, dict) else {}).get("present"))) else "local")
            v = presence.get(k)
            if isinstance(v, dict):
                return bool(v.get("present")), str(v.get("source") or "local")
            return bool(v), "local"

        for dev_id, refs in self._gear_cards.items():
            on, src = _dev_meta(dev_id)
            ctx = refs["card"].get_style_context()
            if on:
                ctx.remove_class("card-dim")
                ctx.add_class("card")
                refs["btn_test"].set_sensitive(True)
                refs["btn_test"].set_label("Test Device")
                refs["btn_test"].set_tooltip_text("Run a live hardware self-test on this device")
                badge_lbl = "LIVE ON DEV-NODE" if (src == "dev-node" and not self.backend.native_devnode) else "CONNECTED"
                if refs["pill"].get_text() in ("CHECKING", "UNPLUGGED", "CONNECTED", "LIVE ON DEV-NODE", "AWAY MODE"):
                    set_pill_style(refs["pill"], badge_lbl, "safe")
                if dev_id == "openwrt_router" and rt.get("summary"):
                    refs["reading"].set_text(str(rt["summary"]))
                elif "Unplugged" in refs["reading"].get_text() or "Ready to check" in refs["reading"].get_text():
                    where = "via DEV-NODE bridge" if (src == "dev-node" and not self.backend.native_devnode) else "on local USB"
                    refs["reading"].set_text(f"Connected {where} — click 'Test Device' for live stats.")
            else:
                ctx.remove_class("card")
                ctx.add_class("card-dim")
                if dev_id == "openwrt_router":
                    set_pill_style(refs["pill"], "AWAY MODE", "dim")
                    refs["reading"].set_text(str(rt.get("summary") or "Away / Mobile Mode — paired home router is off this network."))
                    refs["btn_test"].set_sensitive(True)
                    refs["btn_test"].set_label("Retry Router")
                else:
                    set_pill_style(refs["pill"], "UNPLUGGED", "dim")
                    refs["reading"].set_text("Unplugged — Plug into USB anytime to activate.")
                    refs["btn_test"].set_sensitive(False)
                    refs["btn_test"].set_label("Plug into USB to use")
                    refs["btn_test"].set_tooltip_text("Plug this device into USB and click 'Refresh Plugged-In Devices'")
            if refs["btn_extra"] is not None:
                refs["btn_extra"].set_sensitive(on)

        # Update Tab 3 SDR Sensitivity, Card Dimming & Audio Sink Status
        sdr_present, sdr_src = _dev_meta("rtlsdr_v4")
        self._sdr_present = sdr_present
        for w in self._sdr_widgets:
            w.set_sensitive(sdr_present)
        self.btn_stop_sdr.set_sensitive(sdr_present or bool(self.backend.read_fast_sdr_tick().get("job")))
        for c_widget in self._sdr_cards:
            cctx = c_widget.get_style_context()
            if sdr_present:
                cctx.remove_class("card-dim")
                cctx.add_class("card")
            else:
                cctx.remove_class("card")
                cctx.add_class("card-dim")
        aud_out = (sdr_st.get("audio_output") or {}).get("summary") or "System audio ready"
        src_note = " (Streaming from DEV-NODE RTL-SDR Blog V4)" if (sdr_present and sdr_src == "dev-node" and not self.backend.native_devnode) else ""
        self.lbl_sdr_audio_hint.set_text(f"Audio: {aud_out}{src_note}" if sdr_present else "Plug RTL-SDR Blog V4 into USB to enable FM Radio, Weather & Airplane Radar.")

        self._updating_biast_switch = True
        self.sw_biast.set_active(bool(sdr_st.get("bias_tee_enabled")))
        self._updating_biast_switch = False

        # Update Tab 4 LoRa Sensitivity
        lora_present, _lora_src = _dev_meta("heltec_lora_v4")
        self._lora_present = lora_present
        for w in self._lora_widgets:
            w.set_sensitive(lora_present)
        if not lora_present:
            set_pill_style(self.lora_id_pill, "UNPLUGGED", "dim")
            self.lora_id_val.set_text("Heltec LoRa 32 V4 Unplugged")
            self.lbl_lora_status_note.set_text("Plug Heltec WiFi LoRa 32 V4 (with 915 MHz antenna attached) into USB to chat off-grid.")
        self.refresh_lora_views_from_cache(dash.get("lora_cached"))

        # Update Tab 5 Car Mode GPS & Boot Switch
        if gps_on:
            set_pill_style(self.car_gps_pill, "CONNECTED", "safe")
            self.car_gps_val.set_text("USB GPS Connected")
            self.car_gps_sub.set_text("Ready to tag driving maps automatically")
        else:
            set_pill_style(self.car_gps_pill, "UNPLUGGED", "dim")
            self.car_gps_val.set_text("USB GPS Not Plugged In")
            self.car_gps_sub.set_text("Plug GT-U7 USB GPS anytime — auto-detected")

        car_boot = bool(dash.get("car_boot_enabled"))
        self._updating_car_switch = True
        self.sw_car_boot.set_active(car_boot)
        self._updating_car_switch = False
        self.lbl_car_boot_val.set_text("ON (Auto-Scans on Battery Boot)" if car_boot else "OFF (Desk Mode)")

    def _on_fast_sdr_ui_tick(self) -> bool:
        """Pure non-blocking tick (<1ms, zero subprocesses) keeping live SDR meter, ADS-B table & sensors fluid."""
        snap = self.backend.read_fast_sdr_tick()
        job = snap.get("job")
        if job:
            self.lbl_sdr_now.set_text(f"Now Active on SDR: {job.get('label', 'Active')}")
            kind = job.get("kind")
            if kind in (None, "audio"):
                lvl = snap.get("audio_level") or {}
                pct = int(lvl.get("level_pct", 0))
                db = float(lvl.get("rms_db", -60.0))
                self.sdr_level_bar.set_fraction(max(0.0, min(1.0, pct / 100.0)))
                self.lbl_sdr_meter.set_text(f"Live Signal Meter: {pct}% ({db:.1f} dB)")
            elif kind == "adsb":
                ad = snap.get("adsb") or {}
                cnt = ad.get("aircraft_count", 0)
                frames = ad.get("frames_total", 0)
                fps = ad.get("frames_per_sec", 0.0)
                set_pill_style(self.lbl_adsb_stats, f"LIVE · {cnt} PLANES", "safe" if cnt > 0 else "active")
                self.lbl_adsb_note.set_text(
                    f"1090 MHz active ({frames:,} radio packets, {fps:.1f}/sec). "
                    + (f"Tracking {cnt} flight(s) overhead!" if cnt else "Listening for overhead flights — placing antenna near a window increases range.")
                )
                self.sdr_level_bar.set_fraction(min(1.0, max(0.12, fps / 60.0)))
                self.lbl_sdr_meter.set_text(f"ADS-B Packet Rate: {fps:.1f} / sec")
                self.adsb_store.clear()
                for a in ad.get("aircraft") or []:
                    self.adsb_store.append([a["hex"], a["flight"], a["alt_ft"], a["speed_kt"], str(a["messages"]), a["rssi"]])
            elif kind == "sensors":
                sn = snap.get("sensors") or {}
                ev = sn.get("events") or []
                if ev:
                    lines = []
                    for e in ev[:4]:
                        model = e.get("model", "Wireless Sensor")
                        temp = f" · {e['temperature_C']}°C" if "temperature_C" in e else ""
                        hum = f" · {e['humidity']}% RH" if "humidity" in e else ""
                        lines.append(f"• {model}{temp}{hum}")
                    self.lbl_sensors_feed.set_text(f"Heard {len(ev)} sensor broadcast(s):\n" + "\n".join(lines))
                else:
                    self.lbl_sensors_feed.set_text("Listening on 315 / 433.92 / 915 MHz for outdoor weather stations & tire-pressure sensors...")
                self.sdr_level_bar.pulse()
                self.lbl_sdr_meter.set_text(f"Sensors Decoded: {len(ev)}")
        else:
            if self._sdr_present:
                self.lbl_sdr_now.set_text("Now Active on SDR: Idle (Ready — pick any FM, Weather, or Airplane mode below)")
            else:
                self.lbl_sdr_now.set_text("RTL-SDR Blog V4 Unplugged — Connect via USB to unlock FM Radio, Weather & Planes")
            self.sdr_level_bar.set_fraction(0.0)
            self.lbl_sdr_meter.set_text("Live Signal Meter: Idle" if self._sdr_present else "Live Signal Meter: Unplugged")
            set_pill_style(self.lbl_adsb_stats, "IDLE" if self._sdr_present else "UNPLUGGED", "dim")
        return True

    # ------------------------------------------------------------------
    # Load & Render Latest Saved Captures / Briefings (Zero Raw Markdown)
    # ------------------------------------------------------------------

    def _load_latest_saved_data(self, session_id: str | None = None) -> None:
        digests = sorted(DIGESTS_DIR.glob("*.json"), reverse=True)
        self.sessions_store.clear()
        for dp in digests[:30]:
            try:
                d = json.loads(dp.read_text(encoding="utf-8"))
                sid = d.get("session_id", dp.stem)
                label = d.get("label", "scan")
                mode = "Car Mobile" if d.get("mode") == "car-mobile" else "Home Check"
                w_cnt = str((d.get("wifi") or {}).get("total_aps", 0))
                b_cnt = str((d.get("ble") or {}).get("total_devices", 0))
                gst = str((d.get("guardian") or {}).get("status", "verified-trusted"))
                g_txt = "Safe & Verified" if "verified" in gst else "Check This"
                self.sessions_store.append([sid, label, mode, w_cnt, b_cnt, g_txt])
            except Exception:
                continue

        target_path: Path | None = None
        if session_id:
            cand = DIGESTS_DIR / f"{session_id}.json"
            if cand.is_file():
                target_path = cand
        if target_path is None and digests:
            target_path = digests[0]

        if target_path and target_path.is_file():
            try:
                d = json.loads(target_path.read_text(encoding="utf-8"))
                self._render_digest_cards(d)
            except Exception:
                pass

    def _load_cached_spectrum(self) -> None:
        if sdr_ops.SPECTRUM_CACHE.is_file():
            try:
                res = json.loads(sdr_ops.SPECTRUM_CACHE.read_text(encoding="utf-8"))
                if res.get("ok") and res.get("bins"):
                    peaks = res.get("top_peaks") or []
                    pk_str = ", ".join(f"{p['freq_mhz']:.1f} MHz" for p in peaks[:4])
                    self.spectrum_chart.update_sweep(
                        f"Last Sweep ({res.get('start_mhz', 88):.0f}–{res.get('stop_mhz', 108):.0f} MHz) — Peaks: {pk_str}",
                        res.get("bins") or [],
                        float(res.get("noise_floor_db", -30.0)),
                    )
            except Exception:
                pass

    def _render_digest_cards(self, d: dict[str, Any]) -> None:
        self._latest_digest_data = d
        sid = d.get("session_id", "")
        wifi = d.get("wifi") or {}
        ble = d.get("ble") or {}
        guard = ((wifi.get("home_ssid_check") or {}).get("guardian")) or d.get("guardian") or {}
        hw = d.get("attached_hardware") or {}

        # Card 1: Home Wi-Fi Protection
        g_status = str(guard.get("status", "verified-trusted"))
        if "rogue" in g_status or "alert" in g_status:
            set_pill_style(self.find_home_pill, "CHECK THIS", "alert")
            self.find_home_lbl.set_text("Alert: An unrecognized router is broadcasting your home Wi-Fi name. Check your network right away.")
        else:
            set_pill_style(self.find_home_pill, "SAFE", "safe")
            ver = (guard.get("verified_bssids") or [{}])[0]
            band_info = f" on {ver.get('band', '5GHz')} Ch {ver.get('channel', 44)} ({ver.get('signal_pct', 95)}% signal)" if ver.get("channel") else ""
            self.find_home_lbl.set_text(
                f"Your primary home Wi-Fi ({devops_config.primary_home_ssid()}{band_info}) matches your trusted router with zero fake or rogue copies detected."
            )

        # Card 2: Nearby Wi-Fi & Channel Crowding
        tot_ap = int(wifi.get("total_aps") or 0)
        enc = wifi.get("encryption_breakdown") or wifi.get("security_breakdown") or {}
        wep = int(enc.get("WEP", 0))
        open_ap = int(enc.get("Open", 0))
        wpa3 = int(enc.get("WPA3", 0))
        wpa2 = int(enc.get("WPA2", 0))
        top_chs = wifi.get("top_channels") or []
        if top_chs:
            ch_str = ", ".join(
                f"{str(c.get('channel', '')).replace(':ch', ' Ch ')} ({c.get('ap_count', 0)})" for c in top_chs[:3]
            )
        else:
            ch_str = "spread evenly"
        if wep > 0 or open_ap > 0:
            set_pill_style(self.find_wifi_pill, "HEADS UP", "warn")
        else:
            set_pill_style(self.find_wifi_pill, "SAFE", "safe")
        self.find_wifi_lbl.set_text(
            f"Found {tot_ap} nearby Wi-Fi networks ({wpa3} modern WPA3, {wpa2} WPA2, {open_ap} open, {wep} outdated WEP neighbors). "
            f"Busiest channels: {ch_str}."
        )

        # Card 3: Bluetooth & Smart-Home Zigbee / Thread
        bt_cnt = int(ble.get("total_devices") or 0)
        zgb_note = "Dedicated ESP32-C5 Zero listening across smart-home channels 11–26"
        for m in hw.get("mcus") or []:
            live = m.get("live_telemetry") or {}
            if isinstance(live.get("ieee802154"), dict):
                pkts = live["ieee802154"].get("total_frames", 0)
                zgb_note = f"Smart-home sensor heard {pkts} Zigbee/Thread packet(s) across channels 11–26"
        set_pill_style(self.find_bt_pill, f"{bt_cnt} BT NEARBY", "active")
        self.find_bt_lbl.set_text(f"Discovered {bt_cnt} nearby Bluetooth devices. {zgb_note}.")

        # Card 4: AI Security Coach Summary (Clean Pango — ZERO raw Markdown)
        brief_file = REPORTS_DIR / f"{sid}-briefing.md"
        if not brief_file.is_file():
            all_b = sorted(REPORTS_DIR.glob("*-briefing.md"), reverse=True)
            brief_file = all_b[0] if all_b else brief_file
        if brief_file.is_file():
            txt = brief_file.read_text(encoding="utf-8", errors="replace")
            self._latest_briefing_text = txt
            set_pill_style(self.find_ai_pill, "UPDATED", "safe")
            self.lbl_ai_summary.set_markup(md_to_pango(txt, max_chars=2400))
        else:
            set_pill_style(self.find_ai_pill, "READY", "active")
            self.lbl_ai_summary.set_markup("<span foreground='#9cb2cc'>Click 'Scan Everything Around Me' to generate a fresh RTX 5080 AI summary.</span>")

        self.set_tech_log(json.dumps(d, indent=2)[:12000])

    # ------------------------------------------------------------------
    # Tab 1 Actions: Full Scan, Quick Check & Ask DEV-BRAIN RTX 5080 AI
    # ------------------------------------------------------------------

    def _on_scan_everything_clicked(self, *_args: object) -> None:
        self.start_busy("Step 1 of 4: Checking home Wi-Fi safety and nearby channels...", 0.18)

        def worker() -> None:
            try:
                GLib.idle_add(self.update_busy, "Step 2 of 4: Scanning Wi-Fi 6, Bluetooth 5.3, Zigbee & all 8 connected radios...", 0.45)
                sid, res_all = self.backend.capture_everything(with_briefing=True)
                if self._cancel_event.is_set():
                    return
                GLib.idle_add(self.update_busy, "Step 3 of 4: Finalizing plain-English RTX 5080 AI Security Coach summary...", 0.85)
                GLib.idle_add(self._on_scan_done, sid, res_all)
            except Exception as exc:
                GLib.idle_add(self.finish_busy, f"Scan paused: {exc}")

        threading.Thread(target=worker, daemon=True).start()

    def _on_scan_done(self, sid: str | None, sync_res: dict[str, Any]) -> bool:
        self._load_latest_saved_data(session_id=sid)
        self.refresh_dashboard_async(announce=False)
        self.finish_busy("Step 4 of 4 complete! Your home Wi-Fi check and RTX 5080 AI summary are ready.")
        self.set_tech_log(json.dumps({"session_id": sid, "sync": sync_res}, indent=2))
        return False

    def _on_quick_wifi_bt_clicked(self, *_args: object) -> None:
        self.start_busy("Running 10-second Wi-Fi & Bluetooth check...", 0.35)

        def worker() -> None:
            try:
                cap = self.backend.capture_quick_wifi_bt()
                sid = cap.get("session_id")

                def done() -> bool:
                    self._load_latest_saved_data(session_id=sid)
                    self.finish_busy(
                        f"Quick check complete: {cap.get('wifi_aps', 0)} Wi-Fi networks and {cap.get('ble_devices', 0)} Bluetooth devices found."
                    )
                    return False

                GLib.idle_add(done)
            except Exception as exc:
                GLib.idle_add(self.finish_busy, f"Quick check failed: {exc}")

        threading.Thread(target=worker, daemon=True).start()

    def _on_ask_ai_entry(self) -> None:
        q = self.entry_ai.get_text().strip()
        if q:
            self.entry_ai.set_text("")
            self.send_ai_question(q)

    def send_ai_question(self, question: str) -> None:
        model = self.combo_ai_model.get_active_id() or "qwen3.5:9b"
        self.start_busy(f"Asking DEV-BRAIN RTX 5080 ({model}): {question}", None)
        self.lbl_chat_feed.set_markup(
            f"<span foreground='#79c4ff' weight='bold'>You asked:</span> {html.escape(question)}\n\n"
            f"<span foreground='#9cb2cc'>Thinking on DEV-BRAIN RTX 5080 ({html.escape(model)})...</span>"
        )

        def worker() -> None:
            ctx_parts = [
                f"Home Wi-Fi card: {self.find_home_lbl.get_text()}",
                f"Nearby Wi-Fi card: {self.find_wifi_lbl.get_text()}",
                f"Bluetooth & Zigbee card: {self.find_bt_lbl.get_text()}",
            ]
            if self._latest_briefing_text:
                ctx_parts.append(self._latest_briefing_text[:1600])
            res = field_ops.ask_rtx_5080_chat(question, "\n".join(ctx_parts), model=model)

            def done() -> bool:
                if res.get("ok"):
                    ans_markup = md_to_pango(res.get("answer", ""), max_chars=3200)
                    self.lbl_chat_feed.set_markup(
                        f"<span foreground='#79c4ff' weight='bold'>You asked:</span> {html.escape(question)}\n\n"
                        f"<span foreground='#6df2d6' weight='bold'>DEV-BRAIN RTX 5080 Coach ({html.escape(res.get('model', model))}):</span>\n"
                        f"{ans_markup}"
                    )
                    self.finish_busy("AI Coach answered your question.")
                else:
                    self.lbl_chat_feed.set_markup(
                        f"<span foreground='#ff8e9e' weight='bold'>Could not reach AI Coach:</span> {html.escape(str(res.get('error')))}"
                    )
                    self.finish_busy("AI Coach unreachable right now.")
                return False

            GLib.idle_add(done)

        threading.Thread(target=worker, daemon=True).start()

    # ------------------------------------------------------------------
    # Tab 2 Actions: Per-Device Fast Test & T-Dongle Screen Cycle
    # ------------------------------------------------------------------

    def run_single_device_test(self, dev_id: str) -> None:
        self.start_busy(f"Testing {dev_id.replace('_', ' ')}...", None)

        def worker() -> None:
            res = self.backend.test_device(dev_id)

            def done() -> bool:
                refs = self._gear_cards.get(dev_id)
                if refs:
                    set_pill_style(refs["pill"], res.get("badge", "SAFE"), res.get("badge", "SAFE"))
                    refs["reading"].set_text(res.get("summary", ""))
                self.set_tech_log(json.dumps(res, indent=2))
                self.finish_busy(f"{res.get('title', dev_id)}: {res.get('summary', 'Done')}")
                return False

            GLib.idle_add(done)

        threading.Thread(target=worker, daemon=True).start()

    def _on_test_all_devices_clicked(self, *_args: object) -> None:
        ids = [did for did, refs in self._gear_cards.items() if refs["btn_test"].get_sensitive()]
        if not ids:
            self.finish_busy("No active devices to test right now.")
            return
        self.start_busy(f"Testing all {len(ids)} connected gear slots...", 0.05)

        def worker() -> None:
            results = []
            for idx, did in enumerate(ids):
                if self._cancel_event.is_set():
                    break
                GLib.idle_add(self.update_busy, f"Testing device {idx + 1} of {len(ids)}: {did.replace('_', ' ')}...", (idx + 1) / len(ids))
                r = self.backend.test_device(did)
                results.append(r)

                def upd(d_id: str = did, res: dict[str, Any] = r) -> bool:
                    refs = self._gear_cards.get(d_id)
                    if refs:
                        set_pill_style(refs["pill"], res.get("badge", "SAFE"), res.get("badge", "SAFE"))
                        refs["reading"].set_text(res.get("summary", ""))
                    return False

                GLib.idle_add(upd)

            GLib.idle_add(self.set_tech_log, json.dumps(results, indent=2))
            GLib.idle_add(self.finish_busy, f"Finished testing all {len(results)} active devices.")

        threading.Thread(target=worker, daemon=True).start()

    def _on_cycle_tdongle_hud(self, *_args: object) -> None:
        self.start_busy("Switching Pocket Color Screen (T-Dongle-S3) to next page...", None)

        def worker() -> None:
            res = self.backend.cycle_tdongle_hud()

            def done() -> bool:
                refs = self._gear_cards.get("lilygo_tdongle_s3")
                if refs:
                    refs["reading"].set_text(res.get("summary", ""))
                self.finish_busy(res.get("summary", "Updated T-Dongle-S3 screen."))
                return False

            GLib.idle_add(done)

        threading.Thread(target=worker, daemon=True).start()

    # ------------------------------------------------------------------
    # Tab 3 Actions: Exclusive SDR Handoff (FM, NOAA, ATC, ADS-B, Sensors, Pro Apps)
    # ------------------------------------------------------------------

    def tune_sdr_audio(self, freq_mhz: float, mode: str, squelch: int, label: str) -> None:
        self.start_busy(f"Tuning RTL-SDR Blog V4 to {label}...", None)

        def worker() -> None:
            res = self.backend.start_live_audio(freq_mhz=freq_mhz, mode=mode, squelch=squelch, label=label)

            def done() -> bool:
                self.set_tech_log(json.dumps(res, indent=2))
                if res.get("ok"):
                    self.finish_busy(f"Now playing {res.get('label', label)} — watch the Live Signal Meter!")
                else:
                    self.finish_busy(f"Could not tune radio: {res.get('error')}")
                return False

            GLib.idle_add(done)

        threading.Thread(target=worker, daemon=True).start()

    def _on_noaa_auto_clicked(self, *_args: object) -> None:
        self.start_busy("Scanning all 7 NOAA Weather Radio channels to find your strongest local broadcast...", None)

        def worker() -> None:
            res = self.backend.scan_best_noaa_and_play()

            def done() -> bool:
                self.set_tech_log(json.dumps(res, indent=2))
                if res.get("ok"):
                    bf = res.get("best_freq_mhz", 162.550)
                    self.finish_busy(f"Tuned strongest NOAA Weather Radio channel ({bf:.3f} MHz).")
                else:
                    self.finish_busy(f"NOAA scan error: {res.get('error')}")
                return False

            GLib.idle_add(done)

        threading.Thread(target=worker, daemon=True).start()

    def _on_start_adsb_clicked(self, *_args: object) -> None:
        self.start_busy("Starting 1090 MHz Live Airplane Radar (handing off RTL-SDR cleanly)...", None)

        def worker() -> None:
            res = self.backend.start_live_adsb()

            def done() -> bool:
                self.set_tech_log(json.dumps(res, indent=2))
                if res.get("ok"):
                    self.finish_busy("Live 1090 MHz Airplane Radar is active! Overhead flights appear automatically in the table.")
                else:
                    self.finish_busy(f"Airplane Radar could not start: {res.get('error')}")
                return False

            GLib.idle_add(done)

        threading.Thread(target=worker, daemon=True).start()

    def _on_start_sensors_clicked(self, *_args: object) -> None:
        self.start_busy("Starting live 315 / 433.92 / 915 MHz weather & tire-pressure sensor listener...", None)

        def worker() -> None:
            res = self.backend.start_live_sensors(band_profile="us")

            def done() -> bool:
                self.set_tech_log(json.dumps(res, indent=2))
                if res.get("ok"):
                    self.finish_busy("Listening live for nearby outdoor thermometers, weather stations & tire-pressure sensors.")
                else:
                    self.finish_busy(f"Sensor listener error: {res.get('error')}")
                return False

            GLib.idle_add(done)

        threading.Thread(target=worker, daemon=True).start()

    def run_sdr_spectrum_sweep(self, f0: float, f1: float, title: str) -> None:
        self.start_busy(f"Sweeping {title}...", None)

        def worker() -> None:
            res = self.backend.run_spectrum_sweep(start_mhz=f0, stop_mhz=f1, bin_hz="200k")

            def done() -> bool:
                self.set_tech_log(json.dumps(res, indent=2)[:8000])
                if res.get("ok"):
                    peaks = res.get("top_peaks") or []
                    pk_str = ", ".join(f"{p['freq_mhz']:.1f} MHz" for p in peaks[:4])
                    self.spectrum_chart.update_sweep(
                        f"{title} — Strongest Signals: {pk_str or 'Quiet'}",
                        res.get("bins") or [],
                        float(res.get("noise_floor_db", -30.0)),
                    )
                    self.finish_busy(f"{title} sweep done! Strongest peaks: {pk_str or 'quiet band'}.")
                else:
                    self.finish_busy(f"Sweep failed: {res.get('error')}")
                return False

            GLib.idle_add(done)

        threading.Thread(target=worker, daemon=True).start()

    def _on_stop_sdr_clicked(self, *_args: object) -> None:
        self.start_busy("Stopping SDR and releasing RTL-SDR Blog V4 cleanly...", None)

        def worker() -> None:
            res = self.backend.release_sdr(reset_biast_if_unused=True)

            def done() -> bool:
                self.set_tech_log(json.dumps(res, indent=2))
                self.finish_busy("SDR stopped — RTL-SDR Blog V4 is completely free and ready.")
                return False

            GLib.idle_add(done)

        threading.Thread(target=worker, daemon=True).start()

    def _on_biast_toggled(self, _switch: Gtk.Switch, state: bool) -> bool:
        if self._updating_biast_switch:
            return False
        self.start_busy(f"Turning 4.5V Antenna Power {'ON' if state else 'OFF'}...", None)

        def worker() -> None:
            res = self.backend.set_biast(state)
            GLib.idle_add(self.finish_busy, f"4.5V Antenna Power is now {'ON' if res.get('bias_tee_enabled') else 'OFF'}.")

        threading.Thread(target=worker, daemon=True).start()
        return False

    def _on_start_rtltcp_clicked(self, *_args: object) -> None:
        self.start_busy("Starting live RTL-SDR Blog V4 raw IQ stream (rtl_tcp://127.0.0.1:1234)...", None)

        def worker() -> None:
            res = self.backend.start_rtltcp(port=1234)

            def done() -> bool:
                self.set_tech_log(json.dumps(res, indent=2))
                if res.get("ok"):
                    self.finish_busy("Live raw IQ stream active on rtl_tcp://127.0.0.1:1234 — connect SDR++, GQRX, or SatDump now!")
                else:
                    self.finish_busy(f"Could not start rtl_tcp stream: {res.get('error')}")
                return False

            GLib.idle_add(done)

        threading.Thread(target=worker, daemon=True).start()

    def _on_launch_pro_sdr(self, app_key: str, title: str) -> None:
        self.start_busy(f"Releasing RTL-SDR and opening {title}...", None)

        def worker() -> None:
            res = self.backend.launch_pro_sdr(app_key)
            note = f" ({res['note']})" if res.get("note") else ""
            GLib.idle_add(
                self.finish_busy,
                f"Opened {title}{note}!" if res.get("ok") else f"Could not open {title}: {res.get('error')}",
            )

        threading.Thread(target=worker, daemon=True).start()

    # ------------------------------------------------------------------
    # Tab 4 Actions: LoRa 915 MHz Meshtastic Scan & Two-Way Chat
    # ------------------------------------------------------------------

    def refresh_lora_views_from_cache(self, cached_override: dict[str, Any] | None = None) -> None:
        st = self.backend.get_cached_lora_state()
        mesh = cached_override if isinstance(cached_override, dict) and cached_override else (st.get("cached_mesh") or {})
        ln = mesh.get("local_node") or {}
        if ln and self._lora_present:
            via = " · via DEV-NODE" if (not self.backend.native_devnode and self.backend.is_device_remote("heltec_lora_v4")) else ""
            set_pill_style(self.lora_id_pill, "ONLINE", "safe")
            self.lora_id_val.set_text(f"{ln.get('long_name', 'DEV-NODE Lab')} ({ln.get('node_id', 'local')}){via}")

        nodes = mesh.get("nodes") or []
        rem_cnt = int(mesh.get("remote_nodes_count") or 0)
        if self._lora_present:
            set_pill_style(self.lora_peers_pill, f"{rem_cnt} HEARD" if rem_cnt else "LISTENING", "safe" if rem_cnt else "active")
            self.lora_peers_val.set_text(f"{rem_cnt} Nearby Radio(s) Heard")
        else:
            set_pill_style(self.lora_peers_pill, "UNPLUGGED", "dim")
            self.lora_peers_val.set_text("Connect LoRa Radio to Scan")

        self.lora_nodes_store.clear()
        cur_dest = self.combo_lora_dest.get_active_id() or "^all"
        self.combo_lora_dest.remove_all()
        self.combo_lora_dest.append("^all", "Everyone Nearby (Channel 0 · LongFast)")

        for n in nodes:
            is_loc = bool(n.get("is_local"))
            nid = str(n.get("node_id", ""))
            nm = str(n.get("long_name") or nid)
            status = "Your Radio (DEV-NODE)" if is_loc else "Neighbor Radio"
            snr = "Direct USB" if is_loc else (f"{n.get('snr')} dB" if n.get("snr") is not None else "Heard")
            heard = str(n.get("last_heard_utc") or "Now")
            self.lora_nodes_store.append([nm, nid, status, snr, heard])
            if not is_loc and nid:
                self.combo_lora_dest.append(nid, f"{nm} ({nid})")

        if rem_cnt == 0:
            self.lora_nodes_store.append(
                ["(No neighbor radios in range yet)", "—", "Listening 24/7" if self._lora_present else "Unplugged", "—", "Ready for peers"]
            )
        if not self.combo_lora_dest.set_active_id(cur_dest):
            self.combo_lora_dest.set_active_id("^all")

        # Render friendly chat log
        msgs = st.get("messages") or []
        if not msgs:
            self.lbl_lora_feed.set_markup(
                "<span foreground='#9cb2cc'>No LoRa messages sent or received yet. Send a test message below to verify RF transmit!</span>"
            )
        else:
            chunks = []
            for m in msgs[-15:]:
                ts = str(m.get("timestamp", ""))[-9:-1]
                d = m.get("direction", "TX")
                txt = html.escape(str(m.get("text", "")))
                if d == "TX":
                    pkt = m.get("packet_id", "")
                    chunks.append(f"<span foreground='#6df2d6' weight='bold'>[{ts}] You sent</span> (Pkt #{pkt}): {txt}")
                else:
                    frm = html.escape(str(m.get("from_id", "Peer")))
                    chunks.append(f"<span foreground='#79c4ff' weight='bold'>[{ts}] {frm}:</span> {txt}")
            self.lbl_lora_feed.set_markup("\n".join(chunks))

    def _on_scan_lora_clicked(self, *_args: object) -> None:
        self.start_busy("Listening on 906.875 MHz LoRa for nearby Meshtastic radios (6s)...", None)

        def worker() -> None:
            res = self.backend.scan_lora_mesh(listen_secs=6.0)

            def done() -> bool:
                self.refresh_lora_views_from_cache(res if res.get("ok") else None)
                summary = res.get("human_summary") or res.get("error") or "Scan finished."
                self.lbl_lora_status_note.set_text(summary)
                self.set_tech_log(json.dumps(res, indent=2))
                self.finish_busy(summary)
                return False

            GLib.idle_add(done)

        threading.Thread(target=worker, daemon=True).start()

    def _on_send_lora_clicked(self, *_args: object) -> None:
        text = self.entry_lora_msg.get_text().strip()
        if not text:
            self.lbl_lora_receipt.set_text("Please type a short message first before pressing Send.")
            return
        dest = self.combo_lora_dest.get_active_id() or "^all"
        self.start_busy("Transmitting over 906.875 MHz LoRa & listening for replies...", None)

        def worker() -> None:
            res = self.backend.send_lora_text(text=text, destination=dest, listen_secs=4.0)

            def done() -> bool:
                if res.get("ok"):
                    self.entry_lora_msg.set_text("")
                self.refresh_lora_views_from_cache(res if res.get("ok") else None)
                summary = res.get("human_summary") or res.get("error") or "Done."
                self.lbl_lora_receipt.set_text(summary)
                self.set_tech_log(json.dumps(res, indent=2))
                self.finish_busy(summary)
                return False

            GLib.idle_add(done)

        threading.Thread(target=worker, daemon=True).start()

    # ------------------------------------------------------------------
    # Tab 5 Actions: Car Boot Toggle, Live Wardrive, Voice Test & Saved Maps
    # ------------------------------------------------------------------

    def _on_car_boot_toggled(self, _switch: Gtk.Switch, state: bool) -> bool:
        if self._updating_car_switch:
            return False
        self.start_busy(f"{'Enabling' if state else 'Disabling'} Headless Car Boot Mode...", None)

        def worker() -> None:
            res = self.backend.set_car_boot_enabled(state)
            ok = bool(res.get("ok"))

            def done() -> bool:
                if ok:
                    self.lbl_car_boot_val.set_text("ON (Auto-Scans on Battery Boot)" if state else "OFF (Desk Mode)")
                    self.finish_busy(
                        "Headless Car Boot Mode is ON — DEV-NODE will auto-scan when powered on battery."
                        if state
                        else "Headless Car Boot Mode is OFF (Desk Mode)."
                    )
                else:
                    self.finish_busy(f"Could not update Car Boot Mode: {res.get('error')}")
                return False

            GLib.idle_add(done)

        threading.Thread(target=worker, daemon=True).start()
        return False

    def _on_toggle_car_wardrive(self, *_args: object) -> None:
        if self._car_running:
            self._car_stop_evt.set()
            self._car_running = False
            self.btn_car_live.set_label("Start Live Car Wardrive (60s Rolling)")
            self.finish_busy("Stopped Live Car Wardrive.")
            return

        self._car_running = True
        self._car_stop_evt.clear()
        self.btn_car_live.set_label("Stop Live Car Wardrive")
        self.start_busy("Live Car Wardrive active (60-second rolling scans + voice cues)...", None)

        def loop_worker() -> None:
            while not self._car_stop_evt.is_set():
                cap = field_ops.capture_once(label="car-wardrive", mode="car-mobile", ble_secs=4, sdr_secs=4, voice=True)
                field_ops.sync_outbox(with_briefing=True, voice=False)
                GLib.idle_add(self._load_latest_saved_data, cap.get("session_id"))
                for _ in range(60):
                    if self._car_stop_evt.is_set():
                        break
                    time.sleep(1.0)
            GLib.idle_add(self.finish_busy, "Live Car Wardrive stopped cleanly.")

        threading.Thread(target=loop_worker, daemon=True).start()

    def _on_test_voice_clicked(self, *_args: object) -> None:
        self.start_busy("Testing Voice Co-Pilot speech announcement...", None)

        def worker() -> None:
            res = field_ops.test_voice_copilot()
            GLib.idle_add(self.finish_busy, res.get("summary", "Voice test done."))

        threading.Thread(target=worker, daemon=True).start()

    def _on_sync_now_clicked(self, *_args: object) -> None:
        self.start_busy("Syncing saved captures, maps & briefings with DEV-NODE...", None)

        def worker() -> None:
            res = self.backend.pull_synced_telemetry_from_devnode()
            GLib.idle_add(self._load_latest_saved_data, None)
            msg = (
                f"Synced cleanly ({res.get('path', 'bridge').upper()})!"
                if res.get("ok")
                else f"Sync note: {res.get('error', 'DEV-NODE offline')}"
            )
            GLib.idle_add(self.finish_busy, msg)

        threading.Thread(target=worker, daemon=True).start()

    def _on_open_maps_folder(self, *_args: object) -> None:
        TELEMETRY_DIR.mkdir(parents=True, exist_ok=True)
        try:
            Gio.AppInfo.launch_default_for_uri(TELEMETRY_DIR.as_uri(), None)
        except Exception:
            subprocess.Popen(["xdg-open", str(TELEMETRY_DIR)])
        self.finish_busy(f"Opened {TELEMETRY_DIR}")

    def _on_build_offgrid_kit_clicked(self, *_args: object) -> None:
        self.start_busy("Building & dual-SHA-256 verifying DEV-MAN + DEV-OPS Off-Grid Master Kit...", None)

        def worker() -> None:
            res = self.backend.build_offgrid_kit()

            def done() -> bool:
                self.set_tech_log(json.dumps(res, indent=2))
                if res.get("ok"):
                    self.finish_busy(f"Off-Grid Master Kit ready: {res.get('summary', 'Verified 100% OK')}")
                else:
                    self.finish_busy(f"Off-Grid Kit notice: {res.get('error') or res.get('summary')}")
                return False

            GLib.idle_add(done)

        threading.Thread(target=worker, daemon=True).start()

    def _on_open_web_ui_clicked(self, *_args: object) -> None:
        url = "http://127.0.0.1:18443/ui"
        try:
            Gio.AppInfo.launch_default_for_uri(url, None)
        except Exception:
            subprocess.Popen(["xdg-open", url])
        self.finish_busy(f"Opened Live Web Command in default browser ({url}).")

    def _on_run_watchdog_clicked(self, *_args: object) -> None:
        self.start_busy("Running silent 24/7 Guardian & LoRa Watchdog check (zero SDR interruption)...", None)

        def worker() -> None:
            res = self.backend.run_watchdog_tick()

            def done() -> bool:
                ev = (res or {}).get("event") or {}
                self.set_tech_log(json.dumps(res, indent=2))
                self.refresh_dashboard_async(announce=False)
                self.finish_busy(f"Watchdog check complete: {ev.get('summary', 'All checks OK')}")
                return False

            GLib.idle_add(done)

        threading.Thread(target=worker, daemon=True).start()

    def _on_reboot_eeprom_clicked(self, *_args: object) -> None:
        dlg = Gtk.MessageDialog(
            transient_for=self,
            modal=True,
            message_type=Gtk.MessageType.WARNING,
            buttons=Gtk.ButtonsType.YES_NO,
            text="Reboot DEV-NODE to Apply Pi 5 2712 EEPROM Update?",
        )
        dlg.format_secondary_text(
            "This will cleanly reboot DEV-NODE (Raspberry Pi 5) to install the staged 2026-12-02 bootloader.\n\n"
            "After rebooting, dev-node-postboot-verify.service will automatically verify the new EEPROM version, "
            "all 8 USB radios, :18443 bridge, RTX 5080 tunnel, and 915 MHz LoRa mux and sync the report to DEV-BRAIN."
        )
        resp = dlg.run()
        dlg.destroy()
        if resp != Gtk.ResponseType.YES:
            self.finish_busy("Reboot cancelled — DEV-NODE stays running.")
            return
        if not self.backend.native_devnode:
            self.finish_busy("Please click Reboot on DEV-NODE directly (or run 'systemctl reboot' on DEV-NODE) when ready.")
            return
        self.finish_busy("Initiating clean DEV-NODE reboot for Pi 5 EEPROM update...")
        subprocess.Popen(["/bin/bash", "-c", "sleep 2 && (systemctl reboot || pkexec systemctl reboot)"])

    def _on_session_row_activated(self, tv: Gtk.TreeView, path: Gtk.TreePath, _col: Gtk.TreeViewColumn) -> None:
        model = tv.get_model()
        if model is None:
            return
        sid = model[path][0]
        self._load_latest_saved_data(session_id=sid)
        self.notebook.set_current_page(0)
        self.finish_busy(f"Loaded scan '{sid}' on Home & Quick Scan tab.")


class FieldOpsApp(Gtk.Application):
    def __init__(self, smoke: bool = False, tour_dir: str | None = None) -> None:
        flags = Gio.ApplicationFlags.NON_UNIQUE if (smoke or tour_dir) else Gio.ApplicationFlags.HANDLES_COMMAND_LINE
        super().__init__(application_id="org.devman.DevNodeFieldOps", flags=flags)
        self.smoke = smoke
        self.tour_dir = Path(tour_dir) if tour_dir else None
        self.win: FieldOpsWindow | None = None
        self.pending_session: str | None = None
        self.pending_tab: int | None = None

    def do_command_line(self, command_line: Gio.ApplicationCommandLine) -> int:
        argv = command_line.get_arguments()
        for i, arg in enumerate(argv):
            if arg == "--show-session" and i + 1 < len(argv):
                self.pending_session = argv[i + 1]
            elif arg == "--tab" and i + 1 < len(argv):
                try:
                    self.pending_tab = max(0, min(4, int(argv[i + 1])))
                except ValueError:
                    pass
        self.activate()
        return 0

    def _run_screenshot_tour(self) -> None:
        assert self.win is not None and self.tour_dir is not None
        self.tour_dir.mkdir(parents=True, exist_ok=True)
        state = {"tab": 0}

        def capture_step() -> bool:
            assert self.win is not None and self.tour_dir is not None
            idx = state["tab"]
            out_png = self.tour_dir / f"tab{idx + 1}.png"
            gdk_win = self.win.get_window()
            if gdk_win is not None:
                pb = Gdk.pixbuf_get_from_window(gdk_win, 0, 0, gdk_win.get_width(), gdk_win.get_height())
                if pb is not None:
                    pb.savev(str(out_png), "png", [], [])
            state["tab"] += 1
            if state["tab"] >= 5:
                self.quit()
                return False
            self.win.notebook.set_current_page(state["tab"])
            GLib.timeout_add(750, capture_step)
            return False

        # Wait 2.8s initially so async DEV-NODE 8-radio bridge finishes populating all cards
        GLib.timeout_add(2800, capture_step)

    def do_activate(self) -> None:
        provider = Gtk.CssProvider()
        provider.load_from_data(CSS)
        screen = Gdk.Screen.get_default()
        if screen is not None:
            Gtk.StyleContext.add_provider_for_screen(screen, provider, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)
        if self.win is None:
            self.win = FieldOpsWindow(self)
        if self.pending_session:
            self.win._load_latest_saved_data(session_id=self.pending_session)
            self.pending_session = None
        if self.pending_tab is not None:
            self.win.notebook.set_current_page(self.pending_tab)
            self.pending_tab = None
        self.win.show_all()
        self.win.present()
        if self.tour_dir is not None:
            self._run_screenshot_tour()
        elif self.smoke:
            GLib.timeout_add(900, lambda: (self.quit(), False)[1])


def main() -> int:
    smoke = "--smoke-test" in sys.argv
    tour_dir: str | None = None
    for idx, arg in enumerate(sys.argv):
        if arg == "--screenshot-tour" and idx + 1 < len(sys.argv):
            tour_dir = sys.argv[idx + 1]
    app = FieldOpsApp(smoke=smoke, tour_dir=tour_dir)
    args = [sys.argv[0]] if (smoke or tour_dir) else sys.argv
    return app.run(args)


if __name__ == "__main__":
    raise SystemExit(main())
