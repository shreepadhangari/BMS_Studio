"""Scientific multi-tab PyQtGraph visualization suite (shared by Live and Replay)."""

from __future__ import annotations

from collections import deque
from pathlib import Path
from typing import Any, Deque, Dict, List, Optional, Tuple

import numpy as np
import pyqtgraph as pg
from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QCheckBox,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QSplitter,
    QTableWidget,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from bms_studio.core.profile_manager import BatteryProfile, ProtectionProfile
from bms_studio.core.system_snapshot import SystemSnapshot
from bms_studio.storage.replay_manager import ReplayDataset
from bms_studio.ui.components import (
    configure_table,
    format_engineering,
    make_button,
    make_numeric_item,
    make_text_item,
)
from bms_studio.ui.themes import ThemeTokens, active_tokens

pg.setConfigOptions(antialias=False, useOpenGL=False)


def _nan_or(val: Optional[float]) -> float:
    return float(val) if val is not None else float("nan")


def _therm(temps: object, key: str, idx: int) -> float:
    if isinstance(temps, dict):
        return _nan_or(temps.get(key))
    if isinstance(temps, (list, tuple)) and len(temps) > idx:
        return _nan_or(temps[idx])
    return float("nan")


class TelemetryPlotSuite(QWidget):
    """Theme-aware, bounded-memory oscilloscope-style PyQtGraph dashboard."""

    MAX_LIVE_POINTS = 20000

    def __init__(self, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self._time_window_s: Optional[float] = 300.0
        self._paused_redraw: bool = False
        self._cuv_v: float = 2.75
        self._cov_v: float = 4.25
        self._max_temp_c: float = 55.0
        self._warn_temp_c: float = 50.0
        self._active_cells: Tuple[int, ...] = (1, 2, 3, 4)
        self._live_origin_mono: Optional[float] = None
        self._in_running_test: bool = False

        # Bounded display history buffers
        self._t: Deque[float] = deque(maxlen=self.MAX_LIVE_POINTS)
        self._v_pack: Deque[float] = deque(maxlen=self.MAX_LIVE_POINTS)
        self._v_stack: Deque[float] = deque(maxlen=self.MAX_LIVE_POINTS)
        self._i_pack: Deque[float] = deque(maxlen=self.MAX_LIVE_POINTS)
        self._p_pack: Deque[float] = deque(maxlen=self.MAX_LIVE_POINTS)
        self._cells: List[Deque[float]] = [deque(maxlen=self.MAX_LIVE_POINTS) for _ in range(16)]
        self._cell_min: Deque[float] = deque(maxlen=self.MAX_LIVE_POINTS)
        self._cell_max: Deque[float] = deque(maxlen=self.MAX_LIVE_POINTS)
        self._t_ic: Deque[float] = deque(maxlen=self.MAX_LIVE_POINTS)
        self._t_t1: Deque[float] = deque(maxlen=self.MAX_LIVE_POINTS)
        self._t_t2: Deque[float] = deque(maxlen=self.MAX_LIVE_POINTS)
        self._t_t3: Deque[float] = deque(maxlen=self.MAX_LIVE_POINTS)
        self._t_mos: Deque[float] = deque(maxlen=self.MAX_LIVE_POINTS)
        self._t_ntc: Deque[float] = deque(maxlen=self.MAX_LIVE_POINTS)
        self._soc_cc: Deque[float] = deque(maxlen=self.MAX_LIVE_POINTS)
        self._soc_ocv: Deque[float] = deque(maxlen=self.MAX_LIVE_POINTS)
        self._soc_ekf: Deque[float] = deque(maxlen=self.MAX_LIVE_POINTS)
        self._soc_ukf: Deque[float] = deque(maxlen=self.MAX_LIVE_POINTS)
        self._soc_ml: Deque[float] = deque(maxlen=self.MAX_LIVE_POINTS)
        self._soh: Deque[float] = deque(maxlen=self.MAX_LIVE_POINTS)

        self._replay_dataset: Optional[ReplayDataset] = None
        self._latest_cell_bars: List[Optional[float]] = [None] * 16
        self._latest_bal_cells: Tuple[int, ...] = ()
        self._last_snapshot: Optional[SystemSnapshot] = None
        self._plot_widgets: List[pg.PlotWidget] = []
        self._cursors: List[pg.InfiniteLine] = []

        tok = active_tokens()
        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)

        self.tabs = QTabWidget()
        root.addWidget(self.tabs, 1)

        # ── Tab 0: Synchronized Pack V / I / P Subplots (One unit per Y-axis) ──
        tab_pack = QWidget()
        tp_lay = QVBoxLayout(tab_pack)
        tp_lay.setContentsMargins(6, 6, 6, 6)
        tp_lay.setSpacing(6)

        self.pw_pack_v = self._create_plot("Pack and Stack Voltage", "Voltage", "V", show_bottom=False)
        self.pw_pack_v.addLegend(offset=(10, 6))
        self.curve_v_stack = self._make_curve(self.pw_pack_v, "Stack Voltage (V)", tok.soc_colors[0], width=1.8)
        self.curve_v_pack = self._make_curve(self.pw_pack_v, "Pack Pin Voltage (V)", tok.soc_colors[2], width=1.4, style=Qt.PenStyle.DashLine)

        self.pw_pack_i = self._create_plot("Pack Current (+ Charging / - Discharging)", "Current", "A", show_bottom=False)
        self.pw_pack_i.addLegend(offset=(10, 6))
        self.curve_i_pack = self._make_curve(self.pw_pack_i, "Pack Current (A)", tok.soc_colors[2], width=1.8)
        self.line_i_zero = pg.InfiniteLine(pos=0.0, angle=0, pen=pg.mkPen(tok.chart_axis, width=1, style=Qt.PenStyle.DotLine))
        self.pw_pack_i.addItem(self.line_i_zero)

        self.pw_pack_p = self._create_plot("Pack Power (Host-Derived V x I)", "Power", "W", show_bottom=True)
        self.pw_pack_p.addLegend(offset=(10, 6))
        self.curve_p_pack = self._make_curve(self.pw_pack_p, "Pack Power (W)", tok.soc_colors[5], width=1.8)

        # Link X axes across synchronized pack plots
        self.pw_pack_i.setXLink(self.pw_pack_v)
        self.pw_pack_p.setXLink(self.pw_pack_v)

        tp_lay.addWidget(self.pw_pack_v, 1)
        tp_lay.addWidget(self.pw_pack_i, 1)
        tp_lay.addWidget(self.pw_pack_p, 1)
        self.tabs.addTab(tab_pack, "Pack V / I / P")

        # Keep backward-compatible alias expected by tests or zoom tools
        self.pw_pack = self.pw_pack_v

        # ── Tab 1: Individual Cell Voltages + Channel Table + Distribution Bar ──
        tab_cells = QWidget()
        tc_lay = QVBoxLayout(tab_cells)
        tc_lay.setContentsMargins(6, 6, 6, 6)
        tc_lay.setSpacing(8)

        cell_split = QSplitter(Qt.Orientation.Vertical)

        # Top half: Trace plot + synchronized right-side Channel Selector & Readout Table
        top_cells = QSplitter(Qt.Orientation.Horizontal)
        self.pw_cells = self._create_plot("Individual Cell Voltages", "Cell Voltage", "V", show_bottom=True)
        self.pw_cells.setXLink(self.pw_pack_v)
        self.cell_curves: List[pg.PlotDataItem] = [
            self._make_curve(self.pw_cells, f"C{i+1}", tok.cell_colors[i], width=1.5)
            for i in range(16)
        ]
        self.curve_cell_min = self._make_curve(self.pw_cells, "Min", tok.text_primary, width=1.1, style=Qt.PenStyle.DashLine)
        self.curve_cell_max = self._make_curve(self.pw_cells, "Max", tok.warn_fg, width=1.1, style=Qt.PenStyle.DashLine)
        self.line_trace_cov = pg.InfiniteLine(pos=self._cov_v, angle=0, pen=pg.mkPen(tok.err_fg, width=1, style=Qt.PenStyle.DashLine))
        self.line_trace_cuv = pg.InfiniteLine(pos=self._cuv_v, angle=0, pen=pg.mkPen(tok.warn_fg, width=1, style=Qt.PenStyle.DashLine))
        self.pw_cells.addItem(self.line_trace_cov)
        self.pw_cells.addItem(self.line_trace_cuv)
        top_cells.addWidget(self.pw_cells)

        side_cells = QWidget()
        sc_lay = QVBoxLayout(side_cells)
        sc_lay.setContentsMargins(6, 0, 0, 0)
        sc_lay.setSpacing(6)

        self.lbl_cell_summary = QLabel("Min: — V  |  Max: — V  |  Delta: — V")
        self.lbl_cell_summary.setObjectName("Readout")
        self.lbl_cell_summary.setWordWrap(True)
        sc_lay.addWidget(self.lbl_cell_summary)

        btn_bar = QHBoxLayout()
        btn_all = make_button("All Active")
        btn_all.clicked.connect(lambda: self._set_all_cell_toggles(True))
        btn_none = make_button("Clear")
        btn_none.clicked.connect(lambda: self._set_all_cell_toggles(False))
        btn_bar.addWidget(btn_all)
        btn_bar.addWidget(btn_none)
        btn_bar.addStretch(1)
        sc_lay.addLayout(btn_bar)

        self.tbl_cells = QTableWidget(16, 4)
        self.tbl_cells.setHorizontalHeaderLabels(["Plot", "Cell", "Voltage (V)", "Bal"])
        configure_table(self.tbl_cells, sortable=False, row_height=22)
        self.tbl_cells.setColumnWidth(0, 44)
        self.tbl_cells.setColumnWidth(1, 46)
        self.tbl_cells.setColumnWidth(2, 88)
        self.tbl_cells.setColumnWidth(3, 46)
        self.chk_cells: List[QCheckBox] = []
        for i in range(16):
            cb = QCheckBox()
            cb.setChecked(i < 4)
            cb.toggled.connect(self._on_cell_toggles_changed)
            self.chk_cells.append(cb)
            self.tbl_cells.setCellWidget(i, 0, cb)
            it_c = make_text_item(f"C{i+1}")
            it_c.setForeground(pg.mkColor(tok.cell_colors[i]))
            self.tbl_cells.setItem(i, 1, it_c)
            self.tbl_cells.setItem(i, 2, make_numeric_item("—"))
            self.tbl_cells.setItem(i, 3, make_text_item(""))
        sc_lay.addWidget(self.tbl_cells, 1)
        side_cells.setMinimumWidth(276)
        top_cells.addWidget(side_cells)
        top_cells.setStretchFactor(0, 3)
        top_cells.setStretchFactor(1, 1)
        cell_split.addWidget(top_cells)

        # Bottom half: Cell Distribution Bar Chart with explicit display scale & limits
        self.pw_bar = self._create_plot(
            "Cell Voltage Distribution (2.00 – 4.50 V fixed reference range)",
            "Voltage",
            "V",
            bottom_lbl="Cell Index",
            bottom_units="",
            show_bottom=True,
        )
        self.bar_item = pg.BarGraphItem(
            x=np.arange(1, 5, dtype=float),
            height=np.zeros(4, dtype=float),
            width=0.6,
            brushes=[pg.mkBrush(tok.cell_colors[i]) for i in range(4)],
            pen=pg.mkPen(tok.border_strong, width=0.8),
        )
        self.pw_bar.addItem(self.bar_item)
        self.line_cuv = pg.InfiniteLine(
            pos=self._cuv_v,
            angle=0,
            pen=pg.mkPen(tok.warn_fg, width=1.4, style=Qt.PenStyle.DashLine),
            label="CUV {value:.2f}V",
            labelOpts={"position": 0.08, "color": tok.warn_fg},
        )
        self.line_cov = pg.InfiniteLine(
            pos=self._cov_v,
            angle=0,
            pen=pg.mkPen(tok.err_fg, width=1.4, style=Qt.PenStyle.DashLine),
            label="COV {value:.2f}V",
            labelOpts={"position": 0.92, "color": tok.err_fg},
        )
        self.pw_bar.addItem(self.line_cuv)
        self.pw_bar.addItem(self.line_cov)
        cell_split.addWidget(self.pw_bar)
        cell_split.setStretchFactor(0, 3)
        cell_split.setStretchFactor(1, 2)
        tc_lay.addWidget(cell_split)
        self.tabs.addTab(tab_cells, "Cells and Imbalance")

        # ── Tab 2: Thermal Monitoring ────────────────────────────────
        tab_temp = QWidget()
        tt_lay = QVBoxLayout(tab_temp)
        tt_lay.setContentsMargins(6, 6, 6, 6)
        tt_lay.setSpacing(6)

        self.lbl_temp_readout = QLabel("IC: —  |  TS1: —  |  TS2: —  |  TS3: —  |  Load MOS: —  |  Load NTC: —")
        self.lbl_temp_readout.setObjectName("Readout")
        tt_lay.addWidget(self.lbl_temp_readout)

        self.pw_temp = self._create_plot("Thermal Channels", "Temperature", "°C", show_bottom=True)
        self.pw_temp.addLegend(offset=(10, 6))
        self.pw_temp.setXLink(self.pw_pack_v)
        self.curve_t_ic = self._make_curve(self.pw_temp, "BQ76952 IC", tok.thermal_colors[0], width=1.8)
        self.curve_t1 = self._make_curve(self.pw_temp, "Pack TS1", tok.thermal_colors[1], width=1.8)
        self.curve_t2 = self._make_curve(self.pw_temp, "Pack TS2", tok.thermal_colors[2], width=1.4, style=Qt.PenStyle.DashLine)
        self.curve_t3 = self._make_curve(self.pw_temp, "Pack TS3", tok.thermal_colors[3], width=1.4, style=Qt.PenStyle.DotLine)
        self.curve_t_mos = self._make_curve(self.pw_temp, "Load MOSFET", tok.thermal_colors[4], width=1.6)
        self.curve_t_ntc = self._make_curve(self.pw_temp, "Load Ext NTC", tok.thermal_colors[5], width=1.4)
        self.line_warn_temp = pg.InfiniteLine(
            pos=self._warn_temp_c,
            angle=0,
            pen=pg.mkPen(tok.warn_fg, width=1.2, style=Qt.PenStyle.DotLine),
            label="Warning {value:.1f}°C",
            labelOpts={"position": 0.12, "color": tok.warn_fg},
        )
        self.line_max_temp = pg.InfiniteLine(
            pos=self._max_temp_c,
            angle=0,
            pen=pg.mkPen(tok.err_fg, width=1.4, style=Qt.PenStyle.DashLine),
            label="SW Max {value:.1f}°C",
            labelOpts={"position": 0.88, "color": tok.err_fg},
        )
        self.pw_temp.addItem(self.line_warn_temp)
        self.pw_temp.addItem(self.line_max_temp)
        tt_lay.addWidget(self.pw_temp, 1)
        self.tabs.addTab(tab_temp, "Thermal Monitoring")

        # ── Tab 3: SOC / SOH Estimator Comparison ────────────────────
        tab_soc = QWidget()
        ts_lay = QVBoxLayout(tab_soc)
        ts_lay.setContentsMargins(6, 6, 6, 6)
        ts_lay.setSpacing(6)

        self.lbl_soc_readout = QLabel("CC: Unavailable  |  OCV: Unavailable  |  EKF: Unavailable  |  UKF: Unavailable  |  ML: Unavailable")
        self.lbl_soc_readout.setObjectName("Readout")
        ts_lay.addWidget(self.lbl_soc_readout)

        self.pw_soc = self._create_plot("State Estimation Comparison (0–100%)", "State", "%", show_bottom=True)
        self.pw_soc.addLegend(offset=(10, 6))
        self.pw_soc.setXLink(self.pw_pack_v)
        self.pw_soc.setYRange(-2, 105)
        self.curve_soc_cc = self._make_curve(self.pw_soc, "Coulomb Counting (%)", tok.soc_colors[0], width=1.8)
        self.curve_soc_ocv = self._make_curve(self.pw_soc, "OCV Lookup (%)", tok.soc_colors[1], width=1.5, style=Qt.PenStyle.DotLine)
        self.curve_soc_ekf = self._make_curve(self.pw_soc, "EKF (%)", tok.soc_colors[2], width=1.8)
        self.curve_soc_ukf = self._make_curve(self.pw_soc, "UKF (%)", tok.soc_colors[3], width=1.8)
        self.curve_soc_ml = self._make_curve(self.pw_soc, "ML Estimator (%)", tok.soc_colors[4], width=1.6, style=Qt.PenStyle.DashLine)
        self.curve_soh = self._make_curve(self.pw_soc, "SOH (%)", tok.soc_colors[5], width=1.5)
        ts_lay.addWidget(self.pw_soc, 1)
        self.tabs.addTab(tab_soc, "SOC and SOH")

        # Link cursors across all time-series PlotWidgets
        for pw in (self.pw_pack_v, self.pw_pack_i, self.pw_pack_p, self.pw_cells, self.pw_temp, self.pw_soc):
            cur = pg.InfiniteLine(pos=0.0, angle=90, pen=pg.mkPen(tok.chart_cursor, width=1.2, style=Qt.PenStyle.DashLine))
            cur.setVisible(False)
            pw.addItem(cur)
            self._cursors.append(cur)

        self.apply_theme(tok)
        self._on_cell_toggles_changed()
        self.tabs.currentChanged.connect(lambda _idx: self._render_current_view())

    def _create_plot(
        self,
        title: str,
        left_lbl: str,
        left_units: str,
        *,
        bottom_lbl: str = "Elapsed Time",
        bottom_units: str = "s",
        show_bottom: bool = True,
    ) -> pg.PlotWidget:
        tok = active_tokens()
        pw = pg.PlotWidget(background=tok.chart_bg)
        pw.setMinimumHeight(140)
        pw.setTitle(title, color=tok.chart_text, size="10.5pt")
        pw.showGrid(x=True, y=True, alpha=0.22)
        pw.setLabel("left", left_lbl, units=left_units)
        if show_bottom:
            pw.setLabel("bottom", bottom_lbl, units=bottom_units)
        else:
            pw.getAxis("bottom").setStyle(showValues=False)
        pw.setClipToView(True)
        self._plot_widgets.append(pw)
        return pw

    def _make_curve(
        self,
        pw: pg.PlotWidget,
        name: str,
        color: str,
        width: float = 1.6,
        style: Qt.PenStyle = Qt.PenStyle.SolidLine,
    ) -> pg.PlotDataItem:
        pen = pg.mkPen(color=color, width=width, style=style)
        item = pw.plot([], [], name=name, pen=pen, connect="finite")
        item.setDownsampling(auto=True, method="peak")
        item.setClipToView(True)
        return item

    def apply_theme(self, tokens: Optional[ThemeTokens] = None) -> None:
        """Retheme every PyQtGraph canvas, axis, grid, cursor, and trace seamlessly."""
        tok = tokens or active_tokens()
        for pw in self._plot_widgets:
            pw.setBackground(tok.chart_bg)
            pi = pw.getPlotItem()
            pi.titleLabel.setText(pi.titleLabel.text, color=tok.chart_text)
            for axis_name in ("left", "bottom"):
                ax = pi.getAxis(axis_name)
                ax.setPen(pg.mkPen(tok.chart_axis))
                ax.setTextPen(pg.mkPen(tok.chart_text))
            if pi.legend is not None:
                pi.legend.setBrush(pg.mkBrush(tok.bg_surface))
                pi.legend.setPen(pg.mkPen(tok.border))
                pi.legend.setLabelTextColor(tok.chart_text)
                for _sample, lbl in pi.legend.items:
                    lbl.setText(lbl.text, color=tok.chart_text)

        # Re-tint pack curves
        self.curve_v_stack.setPen(pg.mkPen(tok.soc_colors[0], width=1.8))
        self.curve_v_pack.setPen(pg.mkPen(tok.soc_colors[2], width=1.4, style=Qt.PenStyle.DashLine))
        self.curve_i_pack.setPen(pg.mkPen(tok.soc_colors[2], width=1.8))
        self.line_i_zero.setPen(pg.mkPen(tok.chart_axis, width=1, style=Qt.PenStyle.DotLine))
        self.curve_p_pack.setPen(pg.mkPen(tok.soc_colors[5], width=1.8))

        # Re-tint cell traces + cell table
        for i in range(16):
            self.cell_curves[i].setPen(pg.mkPen(tok.cell_colors[i], width=1.5))
            it_c = self.tbl_cells.item(i, 1)
            if it_c is not None:
                it_c.setForeground(pg.mkColor(tok.cell_colors[i]))
        self.curve_cell_min.setPen(pg.mkPen(tok.text_primary, width=1.1, style=Qt.PenStyle.DashLine))
        self.curve_cell_max.setPen(pg.mkPen(tok.warn_fg, width=1.1, style=Qt.PenStyle.DashLine))
        self.line_trace_cov.setPen(pg.mkPen(tok.err_fg, width=1, style=Qt.PenStyle.DashLine))
        self.line_trace_cuv.setPen(pg.mkPen(tok.warn_fg, width=1, style=Qt.PenStyle.DashLine))

        self.line_cuv.setPen(pg.mkPen(tok.warn_fg, width=1.4, style=Qt.PenStyle.DashLine))
        self.line_cuv.label.setColor(pg.mkColor(tok.warn_fg))
        self.line_cov.setPen(pg.mkPen(tok.err_fg, width=1.4, style=Qt.PenStyle.DashLine))
        self.line_cov.label.setColor(pg.mkColor(tok.err_fg))
        self._update_bar_chart(self._latest_cell_bars)

        # Thermal
        for curve, col, w, st in (
            (self.curve_t_ic, tok.thermal_colors[0], 1.8, Qt.PenStyle.SolidLine),
            (self.curve_t1, tok.thermal_colors[1], 1.8, Qt.PenStyle.SolidLine),
            (self.curve_t2, tok.thermal_colors[2], 1.4, Qt.PenStyle.DashLine),
            (self.curve_t3, tok.thermal_colors[3], 1.4, Qt.PenStyle.DotLine),
            (self.curve_t_mos, tok.thermal_colors[4], 1.6, Qt.PenStyle.SolidLine),
            (self.curve_t_ntc, tok.thermal_colors[5], 1.4, Qt.PenStyle.SolidLine),
        ):
            curve.setPen(pg.mkPen(col, width=w, style=st))
        self.line_warn_temp.setPen(pg.mkPen(tok.warn_fg, width=1.2, style=Qt.PenStyle.DotLine))
        self.line_warn_temp.label.setColor(pg.mkColor(tok.warn_fg))
        self.line_max_temp.setPen(pg.mkPen(tok.err_fg, width=1.4, style=Qt.PenStyle.DashLine))
        self.line_max_temp.label.setColor(pg.mkColor(tok.err_fg))

        # SOC/SOH
        for curve, col, w, st in (
            (self.curve_soc_cc, tok.soc_colors[0], 1.8, Qt.PenStyle.SolidLine),
            (self.curve_soc_ocv, tok.soc_colors[1], 1.5, Qt.PenStyle.DotLine),
            (self.curve_soc_ekf, tok.soc_colors[2], 1.8, Qt.PenStyle.SolidLine),
            (self.curve_soc_ukf, tok.soc_colors[3], 1.8, Qt.PenStyle.SolidLine),
            (self.curve_soc_ml, tok.soc_colors[4], 1.6, Qt.PenStyle.DashLine),
            (self.curve_soh, tok.soc_colors[5], 1.5, Qt.PenStyle.SolidLine),
        ):
            curve.setPen(pg.mkPen(col, width=w, style=st))

        for cur in self._cursors:
            cur.setPen(pg.mkPen(tok.chart_cursor, width=1.2, style=Qt.PenStyle.DashLine))

    def set_plot_paused(self, paused: bool) -> None:
        self._paused_redraw = bool(paused)
        if not self._paused_redraw:
            self._render_current_view()

    def set_thresholds(self, battery: BatteryProfile, protection: ProtectionProfile) -> None:
        self._cuv_v = protection.bms.cuv_threshold_v
        self._cov_v = protection.bms.cov_threshold_v
        self._max_temp_c = protection.software.max_temp_c
        self._warn_temp_c = max(20.0, protection.software.max_temp_c - 5.0)
        self._active_cells = tuple(range(1, battery.series_cells + 1))

        self.line_cuv.setPos(self._cuv_v)
        self.line_cov.setPos(self._cov_v)
        self.line_trace_cuv.setPos(self._cuv_v)
        self.line_trace_cov.setPos(self._cov_v)
        self.line_warn_temp.setPos(self._warn_temp_c)
        self.line_max_temp.setPos(self._max_temp_c)
        self._on_cell_toggles_changed()

    def set_time_window_s(self, seconds: Optional[float]) -> None:
        self._time_window_s = seconds
        self._render_current_view()

    def _set_all_cell_toggles(self, checked: bool) -> None:
        active_set = set(self._active_cells)
        for idx, cb in enumerate(self.chk_cells):
            cb.blockSignals(True)
            cb.setChecked(checked and ((idx + 1) in active_set))
            cb.blockSignals(False)
        self._on_cell_toggles_changed()

    def _on_cell_toggles_changed(self) -> None:
        active_set = set(self._active_cells)
        for idx, cb in enumerate(self.chk_cells):
            is_active = (idx + 1) in active_set
            self.tbl_cells.setRowHidden(idx, not is_active)
            self.cell_curves[idx].setVisible(is_active and cb.isChecked())

    def reset_live(self, battery: BatteryProfile, protection: ProtectionProfile) -> None:
        self._replay_dataset = None
        self._live_origin_mono = None
        self._in_running_test = False
        for cur in self._cursors:
            cur.setVisible(False)
        for dq in (
            self._t, self._v_pack, self._v_stack, self._i_pack, self._p_pack,
            self._cell_min, self._cell_max,
            self._t_ic, self._t_t1, self._t_t2, self._t_t3, self._t_mos, self._t_ntc,
            self._soc_cc, self._soc_ocv, self._soc_ekf, self._soc_ukf, self._soc_ml, self._soh,
        ):
            dq.clear()
        for cdq in self._cells:
            cdq.clear()
        self._latest_cell_bars = [None] * 16
        self._latest_bal_cells = ()
        self._last_snapshot = None
        self.set_thresholds(battery, protection)
        self._render_current_view()

    def append_snapshot(self, snap: SystemSnapshot) -> None:
        if self._replay_dataset is not None:
            return
        if snap.active_cell_indices and snap.active_cell_indices != self._active_cells:
            self._active_cells = snap.active_cell_indices
            self._on_cell_toggles_changed()

        running_now = snap.test_state in ("RUNNING", "PAUSED")
        if running_now:
            if not self._in_running_test:
                # Fresh test transition starts clean live plot x-axis at 0
                for dq in (
                    self._t, self._v_pack, self._v_stack, self._i_pack, self._p_pack,
                    self._cell_min, self._cell_max,
                    self._t_ic, self._t_t1, self._t_t2, self._t_t3, self._t_mos, self._t_ntc,
                    self._soc_cc, self._soc_ocv, self._soc_ekf, self._soc_ukf, self._soc_ml, self._soh,
                ):
                    dq.clear()
                for cdq in self._cells:
                    cdq.clear()
            self._in_running_test = True
            t_val = float(snap.elapsed_test_s)
        else:
            if self._live_origin_mono is None:
                self._live_origin_mono = snap.monotonic_s
            t_val = max(0.0, snap.monotonic_s - self._live_origin_mono)
            if self._t and t_val <= self._t[-1]:
                t_val = self._t[-1] + 0.05

        self._t.append(t_val)
        self._v_pack.append(_nan_or(snap.pack_voltage_v))
        self._v_stack.append(_nan_or(snap.stack_voltage_v))
        self._i_pack.append(_nan_or(snap.pack_current_a))
        self._p_pack.append(_nan_or(snap.pack_power_w))

        for i in range(16):
            val = snap.cell_voltages_v[i] if i < len(snap.cell_voltages_v) else None
            self._cells[i].append(_nan_or(val))
            self._latest_cell_bars[i] = val

        self._latest_bal_cells = snap.balancing_cells
        self._last_snapshot = snap

        self._cell_min.append(_nan_or(snap.min_cell_voltage_v))
        self._cell_max.append(_nan_or(snap.max_cell_voltage_v))
        self._t_ic.append(_nan_or(snap.internal_temp_c))
        temps = snap.thermistor_temps_c
        self._t_t1.append(_therm(temps, "ts1", 0))
        self._t_t2.append(_therm(temps, "ts2", 1))
        self._t_t3.append(_therm(temps, "ts3", 2))
        self._t_mos.append(_nan_or(snap.load_mos_temp_c))
        self._t_ntc.append(_nan_or(snap.load_ntc_temp_c))

        self._soc_cc.append(_nan_or(snap.soc_coulomb_pct))
        self._soc_ocv.append(_nan_or(snap.soc_ocv_pct))
        self._soc_ekf.append(_nan_or(snap.soc_ekf_pct))
        self._soc_ukf.append(_nan_or(snap.soc_ukf_pct))
        self._soc_ml.append(_nan_or(snap.soc_ml_pct))
        self._soh.append(_nan_or(snap.soh_pct))

        if not self._paused_redraw:
            self._render_current_view()

    def _render_current_view(self) -> None:
        """Render only the currently selected plot tab (saves Raspberry Pi CPU)."""
        if self._replay_dataset is not None:
            return
        if not self._t:
            for c in (
                self.curve_v_pack, self.curve_v_stack, self.curve_i_pack, self.curve_p_pack,
                self.curve_cell_min, self.curve_cell_max,
                self.curve_t_ic, self.curve_t1, self.curve_t2, self.curve_t3, self.curve_t_mos, self.curve_t_ntc,
                self.curve_soc_cc, self.curve_soc_ocv, self.curve_soc_ekf, self.curve_soc_ukf,
                self.curve_soc_ml, self.curve_soh, *self.cell_curves,
            ):
                c.setData([], [])
            self._update_bar_chart([None] * 16)
            return

        t_arr = np.asarray(self._t, dtype=float)
        if self._time_window_s is not None and len(t_arr) > 2:
            cutoff = t_arr[-1] - float(self._time_window_s)
            mask = t_arr >= cutoff
        else:
            mask = slice(None)
        tx = t_arr[mask]

        tab_idx = self.tabs.currentIndex()
        if tab_idx == 0:
            self.curve_v_stack.setData(tx, np.asarray(self._v_stack, dtype=float)[mask])
            self.curve_v_pack.setData(tx, np.asarray(self._v_pack, dtype=float)[mask])
            self.curve_i_pack.setData(tx, np.asarray(self._i_pack, dtype=float)[mask])
            self.curve_p_pack.setData(tx, np.asarray(self._p_pack, dtype=float)[mask])
        elif tab_idx == 1:
            for i in range(16):
                if (i + 1) in self._active_cells:
                    self.cell_curves[i].setData(tx, np.asarray(self._cells[i], dtype=float)[mask])
            self.curve_cell_min.setData(tx, np.asarray(self._cell_min, dtype=float)[mask])
            self.curve_cell_max.setData(tx, np.asarray(self._cell_max, dtype=float)[mask])
            self._update_bar_chart(self._latest_cell_bars, self._latest_bal_cells)
            if self._last_snapshot is not None:
                self._update_cell_readout_table(self._last_snapshot)
        elif tab_idx == 2:
            self.curve_t_ic.setData(tx, np.asarray(self._t_ic, dtype=float)[mask])
            self.curve_t1.setData(tx, np.asarray(self._t_t1, dtype=float)[mask])
            self.curve_t2.setData(tx, np.asarray(self._t_t2, dtype=float)[mask])
            self.curve_t3.setData(tx, np.asarray(self._t_t3, dtype=float)[mask])
            self.curve_t_mos.setData(tx, np.asarray(self._t_mos, dtype=float)[mask])
            self.curve_t_ntc.setData(tx, np.asarray(self._t_ntc, dtype=float)[mask])
            if self._last_snapshot is not None:
                self._update_temp_summary(self._last_snapshot)
        elif tab_idx == 3:
            self.curve_soc_cc.setData(tx, np.asarray(self._soc_cc, dtype=float)[mask])
            self.curve_soc_ocv.setData(tx, np.asarray(self._soc_ocv, dtype=float)[mask])
            self.curve_soc_ekf.setData(tx, np.asarray(self._soc_ekf, dtype=float)[mask])
            self.curve_soc_ukf.setData(tx, np.asarray(self._soc_ukf, dtype=float)[mask])
            self.curve_soc_ml.setData(tx, np.asarray(self._soc_ml, dtype=float)[mask])
            self.curve_soh.setData(tx, np.asarray(self._soh, dtype=float)[mask])
            if self._last_snapshot is not None:
                self._update_soc_summary(self._last_snapshot)

    def _update_cell_readout_table(self, snap: SystemSnapshot) -> None:
        self.lbl_cell_summary.setText(
            f"Min: {format_engineering(snap.min_cell_voltage_v, 4, ' V')}   |   "
            f"Max: {format_engineering(snap.max_cell_voltage_v, 4, ' V')}   |   "
            f"Delta: {format_engineering(snap.cell_delta_v, 4, ' V')}"
        )
        bal = set(snap.balancing_cells)
        for i in range(16):
            it_v = self.tbl_cells.item(i, 2)
            it_b = self.tbl_cells.item(i, 3)
            if it_v is not None:
                it_v.setText(format_engineering(snap.cell_voltages_v[i], 4))
            if it_b is not None:
                it_b.setText("BAL" if (i + 1) in bal else "")

    def _update_temp_summary(self, snap: SystemSnapshot) -> None:
        t_map = snap.thermistor_temps_c if isinstance(snap.thermistor_temps_c, dict) else {}
        self.lbl_temp_readout.setText(
            f"IC: {format_engineering(snap.internal_temp_c, 1, '°C')}  |  "
            f"TS1: {format_engineering(t_map.get('ts1'), 1, '°C')}  |  "
            f"TS2: {format_engineering(t_map.get('ts2'), 1, '°C')}  |  "
            f"TS3: {format_engineering(t_map.get('ts3'), 1, '°C')}  |  "
            f"Load MOS: {format_engineering(snap.load_mos_temp_c, 1, '°C')}  |  "
            f"Load NTC: {format_engineering(snap.load_ntc_temp_c, 1, '°C')}"
        )

    def _update_soc_summary(self, snap: SystemSnapshot) -> None:
        def _fmt(val: Optional[float]) -> str:
            return f"{val:.1f}%" if val is not None else "Unavailable"

        self.lbl_soc_readout.setText(
            f"CC: {_fmt(snap.soc_coulomb_pct)}  |  OCV: {_fmt(snap.soc_ocv_pct)}  |  "
            f"EKF: {_fmt(snap.soc_ekf_pct)}  |  UKF: {_fmt(snap.soc_ukf_pct)}  |  "
            f"ML: {_fmt(snap.soc_ml_pct)}  |  SOH: {_fmt(snap.soh_pct)}"
        )

    def _update_bar_chart(
        self,
        values_16: List[Optional[float]],
        balancing_cells: Tuple[int, ...] = (),
    ) -> None:
        tok = active_tokens()
        xs: List[float] = []
        ys: List[float] = []
        brushes: List[Any] = []
        bal_set = set(balancing_cells)
        for c in self._active_cells:
            v = values_16[c - 1]
            if v is not None:
                xs.append(float(c))
                ys.append(float(v))
                brushes.append(pg.mkBrush(tok.warn_fg if c in bal_set else tok.cell_colors[c - 1]))
        self.bar_item.setOpts(
            x=np.array(xs, dtype=float),
            height=np.array(ys, dtype=float),
            width=0.58,
            brushes=brushes,
            pen=pg.mkPen(tok.border_strong, width=0.8),
        )
        self.pw_bar.getAxis("bottom").setTicks([[(c, f"C{c}") for c in self._active_cells]])
        y_lo = min(2.0, round(self._cuv_v - 0.35, 2))
        y_hi = max(4.5, round(self._cov_v + 0.20, 2))
        self.pw_bar.setYRange(y_lo, y_hi)
        self.pw_bar.setTitle(
            f"Cell Voltage Distribution ({y_lo:.2f} – {y_hi:.2f} V fixed scale)",
            color=tok.chart_text,
            size="10.5pt",
        )

    def load_dataset(self, dataset: ReplayDataset) -> None:
        self._replay_dataset = dataset
        snaps = dataset.snapshots
        if not snaps:
            return

        prot_dict = dataset.metadata.get("protection_limits") or dataset.metadata.get("protection_profile") or {}
        prot_bms = prot_dict.get("bms", {})
        prot_sw = prot_dict.get("software", {})
        if "cuv_threshold_v" in prot_bms:
            self._cuv_v = float(prot_bms["cuv_threshold_v"])
            self.line_cuv.setPos(self._cuv_v)
            self.line_trace_cuv.setPos(self._cuv_v)
        if "cov_threshold_v" in prot_bms:
            self._cov_v = float(prot_bms["cov_threshold_v"])
            self.line_cov.setPos(self._cov_v)
            self.line_trace_cov.setPos(self._cov_v)
        if "max_temp_c" in prot_sw:
            self._max_temp_c = float(prot_sw["max_temp_c"])
            self._warn_temp_c = max(20.0, self._max_temp_c - 5.0)
            self.line_warn_temp.setPos(self._warn_temp_c)
            self.line_max_temp.setPos(self._max_temp_c)

        first_active = snaps[0].active_cell_indices or tuple(
            i + 1 for i, v in enumerate(snaps[0].cell_voltages_v) if v is not None
        )
        if first_active:
            self._active_cells = tuple(first_active)
            for idx, cb in enumerate(self.chk_cells):
                cb.blockSignals(True)
                cb.setChecked((idx + 1) in self._active_cells)
                cb.blockSignals(False)
            self._on_cell_toggles_changed()

        tx = np.array([s.elapsed_test_s for s in snaps], dtype=float)
        self.curve_v_stack.setData(tx, np.array([_nan_or(s.stack_voltage_v) for s in snaps], dtype=float))
        self.curve_v_pack.setData(tx, np.array([_nan_or(s.pack_voltage_v) for s in snaps], dtype=float))
        self.curve_i_pack.setData(tx, np.array([_nan_or(s.pack_current_a) for s in snaps], dtype=float))
        self.curve_p_pack.setData(tx, np.array([_nan_or(s.pack_power_w) for s in snaps], dtype=float))

        for i in range(16):
            if (i + 1) in self._active_cells:
                self.cell_curves[i].setData(tx, np.array([_nan_or(s.cell_voltages_v[i]) for s in snaps], dtype=float))
        self.curve_cell_min.setData(tx, np.array([_nan_or(s.min_cell_voltage_v) for s in snaps], dtype=float))
        self.curve_cell_max.setData(tx, np.array([_nan_or(s.max_cell_voltage_v) for s in snaps], dtype=float))

        self.curve_t_ic.setData(tx, np.array([_nan_or(s.internal_temp_c) for s in snaps], dtype=float))
        self.curve_t1.setData(tx, np.array([_therm(s.thermistor_temps_c, "ts1", 0) for s in snaps], dtype=float))
        self.curve_t2.setData(tx, np.array([_therm(s.thermistor_temps_c, "ts2", 1) for s in snaps], dtype=float))
        self.curve_t3.setData(tx, np.array([_therm(s.thermistor_temps_c, "ts3", 2) for s in snaps], dtype=float))
        self.curve_t_mos.setData(tx, np.array([_nan_or(s.load_mos_temp_c) for s in snaps], dtype=float))
        self.curve_t_ntc.setData(tx, np.array([_nan_or(s.load_ntc_temp_c) for s in snaps], dtype=float))

        self.curve_soc_cc.setData(tx, np.array([_nan_or(s.soc_coulomb_pct) for s in snaps], dtype=float))
        self.curve_soc_ocv.setData(tx, np.array([_nan_or(s.soc_ocv_pct) for s in snaps], dtype=float))
        self.curve_soc_ekf.setData(tx, np.array([_nan_or(s.soc_ekf_pct) for s in snaps], dtype=float))
        self.curve_soc_ukf.setData(tx, np.array([_nan_or(s.soc_ukf_pct) for s in snaps], dtype=float))
        self.curve_soc_ml.setData(tx, np.array([_nan_or(s.soc_ml_pct) for s in snaps], dtype=float))
        self.curve_soh.setData(tx, np.array([_nan_or(s.soh_pct) for s in snaps], dtype=float))

        self.set_cursor_index(0)
        self.reset_zoom()

    def set_cursor_index(self, idx: int) -> None:
        if self._replay_dataset is None or not self._replay_dataset.snapshots:
            return
        idx = max(0, min(len(self._replay_dataset.snapshots) - 1, idx))
        snap = self._replay_dataset.snapshots[idx]
        for cur in self._cursors:
            cur.setPos(snap.elapsed_test_s)
            cur.setVisible(True)
        self._update_bar_chart(list(snap.cell_voltages_v), snap.balancing_cells)
        self._update_cell_readout_table(snap)
        self._update_temp_summary(snap)
        self._update_soc_summary(snap)

    def reset_zoom(self) -> None:
        for pw in self._plot_widgets:
            if pw is not self.pw_bar:
                pw.autoRange()

    def export_current_image(self, out_path: Path) -> bool:
        """Render current visible chart view cleanly to a PNG image."""
        target = self.tabs.currentWidget() or self
        pix = target.grab()
        return bool(pix.save(str(out_path), "PNG"))
