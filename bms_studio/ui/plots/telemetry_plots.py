"""Synchronized 5-panel PyQtGraph visualization suite for BMS Studio (live & replay)."""

from __future__ import annotations

from collections import deque
from typing import Deque, Dict, List, Optional, Tuple

import numpy as np
import pyqtgraph as pg
from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QCheckBox,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from bms_studio.core.profile_manager import BatteryProfile, ProtectionProfile
from bms_studio.core.system_snapshot import SystemSnapshot
from bms_studio.storage.replay_manager import ReplayDataset

pg.setConfigOptions(antialias=False, useOpenGL=False)

_CELL_COLORS = [
    "#38bdf8", "#22c55e", "#f59e0b", "#f43f5e",
    "#a855f7", "#14b8a6", "#eab308", "#ec4899",
    "#60a5fa", "#4ade80", "#fb923c", "#fb7185",
    "#c084fc", "#2dd4bf", "#facc15", "#f472b6",
]


def _nan_or(val: Optional[float]) -> float:
    return float(val) if val is not None else float("nan")


def _therm(temps: object, key: str, idx: int) -> float:
    if isinstance(temps, dict):
        return _nan_or(temps.get(key))
    if isinstance(temps, (list, tuple)) and len(temps) > idx:
        return _nan_or(temps[idx])
    return float("nan")


class TelemetryPlotSuite(QWidget):
    """Unified 5-plot PyQtGraph dashboard shared between live telemetry and CSV replay."""

    MAX_LIVE_POINTS = 20000

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._time_window_s: Optional[float] = 300.0
        self._cuv_v: float = 2.75
        self._cov_v: float = 4.25
        self._max_temp_c: float = 55.0
        self._active_cells: Tuple[int, ...] = (1, 2, 3, 4)

        # Streaming buffers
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
        self._latest_cell_bars: List[float] = [0.0] * 16

        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        root.addWidget(scroll)

        canvas = QWidget()
        grid = QGridLayout(canvas)
        grid.setContentsMargins(6, 6, 6, 6)
        grid.setSpacing(10)
        scroll.setWidget(canvas)

        # 1. Pack Overview Plot (Dual Y-Axis: V left, I/P right)
        self.pw_pack = self._make_plot_widget(
            "1. Pack Overview — Voltage (V), Current (+CHG/-DSG A) & Derived Power (W)",
            "Elapsed Time",
            "s",
            "Voltage",
            "V",
        )
        self.pw_pack.addLegend(offset=(8, 8))
        self.vb_pack_right = pg.ViewBox()
        self.pw_pack.showAxis("right")
        self.pw_pack.scene().addItem(self.vb_pack_right)
        self.pw_pack.getAxis("right").linkToView(self.vb_pack_right)
        self.vb_pack_right.setXLink(self.pw_pack)
        self.pw_pack.getAxis("right").setLabel("Current (A) / Power (W)")
        self.pw_pack.getViewBox().sigResized.connect(self._sync_pack_right_view)

        self.curve_v_pack = self._make_curve(self.pw_pack, "Pack V", "#38bdf8", width=2)
        self.curve_v_stack = self._make_curve(self.pw_pack, "Stack V", "#818cf8", width=1, style=Qt.PenStyle.DashLine)

        self.curve_i_pack = pg.PlotCurveItem(pen=pg.mkPen("#22c55e", width=2), name="Current (A)")
        self.curve_p_pack = pg.PlotCurveItem(
            pen=pg.mkPen("#f59e0b", width=1.5, style=Qt.PenStyle.DotLine),
            name="Power (W)",
        )
        self.vb_pack_right.addItem(self.curve_i_pack)
        self.vb_pack_right.addItem(self.curve_p_pack)
        self.pw_pack.plotItem.legend.addItem(self.curve_i_pack, "Pack Current (A)")
        self.pw_pack.plotItem.legend.addItem(self.curve_p_pack, "Pack Power (W)")

        # 2. Individual Cell Voltages (1..16 + toggles + min/max envelope)
        cell_panel = QFrame()
        cell_panel.setObjectName("Card")
        cell_lay = QVBoxLayout(cell_panel)
        cell_lay.setContentsMargins(6, 6, 6, 6)
        cell_lay.setSpacing(4)

        self.pw_cells = self._make_plot_widget(
            "2. Individual Cell Voltages (1..16) & Min/Max Envelope",
            "Elapsed Time",
            "s",
            "Cell Voltage",
            "V",
        )
        self.pw_cells.addLegend(offset=(8, 8))
        self.cell_curves: List[pg.PlotDataItem] = [
            self._make_curve(self.pw_cells, f"C{i+1}", _CELL_COLORS[i], width=1.5)
            for i in range(16)
        ]
        self.curve_cell_min = self._make_curve(
            self.pw_cells, "Min Cell", "#ffffff", width=1.2, style=Qt.PenStyle.DashLine
        )
        self.curve_cell_max = self._make_curve(
            self.pw_cells, "Max Cell", "#f97316", width=1.2, style=Qt.PenStyle.DashLine
        )
        cell_lay.addWidget(self.pw_cells, 1)

        toggle_row = QHBoxLayout()
        toggle_row.setSpacing(4)
        self.chk_cells: List[QCheckBox] = []
        for i in range(16):
            cb = QCheckBox(f"C{i+1}")
            cb.setChecked(i < 4)
            cb.toggled.connect(self._on_cell_toggles_changed)
            self.chk_cells.append(cb)
            toggle_row.addWidget(cb)
        btn_all = QPushButton("All")
        btn_all.clicked.connect(lambda: self._set_all_cell_toggles(True))
        btn_none = QPushButton("None")
        btn_none.clicked.connect(lambda: self._set_all_cell_toggles(False))
        toggle_row.addWidget(btn_all)
        toggle_row.addWidget(btn_none)
        cell_lay.addLayout(toggle_row)

        # 3. Cell Voltage Distribution Bar Chart
        self.pw_bar = self._make_plot_widget(
            "3. Instantaneous / Cursor Cell Voltage Bar Chart",
            "Cell Index",
            "",
            "Voltage",
            "V",
        )
        self.bar_item = pg.BarGraphItem(
            x=np.arange(1, 5, dtype=float),
            height=np.zeros(4, dtype=float),
            width=0.65,
            brush="#38bdf8",
            pen="#0284c7",
        )
        self.pw_bar.addItem(self.bar_item)
        self.line_cuv = pg.InfiniteLine(
            pos=self._cuv_v,
            angle=0,
            pen=pg.mkPen("#ef4444", width=1.5, style=Qt.PenStyle.DashLine),
            label="CUV={value:.2f}V",
            labelOpts={"position": 0.92, "color": "#fca5a5"},
        )
        self.line_cov = pg.InfiniteLine(
            pos=self._cov_v,
            angle=0,
            pen=pg.mkPen("#f59e0b", width=1.5, style=Qt.PenStyle.DashLine),
            label="COV={value:.2f}V",
            labelOpts={"position": 0.92, "color": "#fcd34d"},
        )
        self.pw_bar.addItem(self.line_cuv)
        self.pw_bar.addItem(self.line_cov)
        self.pw_bar.setYRange(2.0, 4.5)

        # 4. Thermal Monitoring Plot
        self.pw_temp = self._make_plot_widget(
            "4. Thermal Monitoring (BQ76952 IC/Thermistors & DL24P Load Temps)",
            "Elapsed Time",
            "s",
            "Temperature",
            "°C",
        )
        self.pw_temp.addLegend(offset=(8, 8))
        self.curve_t_ic = self._make_curve(self.pw_temp, "BMS IC Temp", "#38bdf8", width=2)
        self.curve_t1 = self._make_curve(self.pw_temp, "Pack T1", "#22c55e", width=1.8)
        self.curve_t2 = self._make_curve(self.pw_temp, "Pack T2", "#4ade80", width=1.4, style=Qt.PenStyle.DashLine)
        self.curve_t3 = self._make_curve(self.pw_temp, "Pack T3", "#86efac", width=1.4, style=Qt.PenStyle.DotLine)
        self.curve_t_mos = self._make_curve(self.pw_temp, "Load MOS", "#f97316", width=1.6)
        self.curve_t_ntc = self._make_curve(self.pw_temp, "Load NTC", "#facc15", width=1.4)
        self.line_max_temp = pg.InfiniteLine(
            pos=self._max_temp_c,
            angle=0,
            pen=pg.mkPen("#ef4444", width=1.2, style=Qt.PenStyle.DashLine),
            label="SW Max Temp={value:.1f}°C",
            labelOpts={"position": 0.9, "color": "#fca5a5"},
        )
        self.pw_temp.addItem(self.line_max_temp)

        # 5. SOC / SOH Estimator Comparison Plot
        self.pw_soc = self._make_plot_widget(
            "5. State Estimation Comparison — SOC (CC, OCV, EKF, UKF, ML) & SOH",
            "Elapsed Time",
            "s",
            "Percentage",
            "%",
        )
        self.pw_soc.addLegend(offset=(8, 8))
        self.curve_soc_cc = self._make_curve(self.pw_soc, "Coulomb Counting", "#38bdf8", width=2)
        self.curve_soc_ocv = self._make_curve(self.pw_soc, "OCV Lookup", "#94a3b8", width=1.5, style=Qt.PenStyle.DotLine)
        self.curve_soc_ekf = self._make_curve(self.pw_soc, "EKF", "#22c55e", width=2)
        self.curve_soc_ukf = self._make_curve(self.pw_soc, "UKF", "#a855f7", width=2)
        self.curve_soc_ml = self._make_curve(self.pw_soc, "ML Estimator", "#f43f5e", width=1.8, style=Qt.PenStyle.DashLine)
        self.curve_soh = self._make_curve(self.pw_soc, "SOH (%)", "#facc15", width=1.5)
        self.pw_soc.setYRange(-2, 105)

        # Link time axes across time-series plots for smooth coordinated pan/zoom
        self.pw_cells.setXLink(self.pw_pack)
        self.pw_temp.setXLink(self.pw_pack)
        self.pw_soc.setXLink(self.pw_pack)

        # Replay vertical timeline cursors
        self._cursors: List[pg.InfiniteLine] = []
        for pw in (self.pw_pack, self.pw_cells, self.pw_temp, self.pw_soc):
            cur = pg.InfiniteLine(pos=0.0, angle=90, pen=pg.mkPen("#f8fafc", width=1.2, style=Qt.PenStyle.DashLine))
            cur.setVisible(False)
            pw.addItem(cur)
            self._cursors.append(cur)

        # Arrange cleanly in 3-row responsive grid
        grid.addWidget(self.pw_pack, 0, 0)
        grid.addWidget(cell_panel, 0, 1)
        grid.addWidget(self.pw_bar, 1, 0)
        grid.addWidget(self.pw_temp, 1, 1)
        grid.addWidget(self.pw_soc, 2, 0, 1, 2)

        self._on_cell_toggles_changed()

    def _make_plot_widget(
        self, title: str, bottom_lbl: str, bottom_units: str, left_lbl: str, left_units: str
    ) -> pg.PlotWidget:
        pw = pg.PlotWidget(background="#0f151e")
        pw.setMinimumHeight(235)
        pw.setTitle(title, color="#e2e8f0", size="11pt")
        pw.showGrid(x=True, y=True, alpha=0.22)
        pw.setLabel("bottom", bottom_lbl, units=bottom_units)
        pw.setLabel("left", left_lbl, units=left_units)
        pw.setClipToView(True)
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

    def _sync_pack_right_view(self) -> None:
        self.vb_pack_right.setGeometry(self.pw_pack.getViewBox().sceneBoundingRect())
        self.vb_pack_right.linkedViewChanged(self.pw_pack.getViewBox(), self.vb_pack_right.XAxis)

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
            cb.setVisible(is_active)
            self.cell_curves[idx].setVisible(is_active and cb.isChecked())

    def set_thresholds(self, battery: BatteryProfile, protection: ProtectionProfile) -> None:
        self._cuv_v = protection.bms.cuv_threshold_v
        self._cov_v = protection.bms.cov_threshold_v
        self._max_temp_c = protection.software.max_temp_c
        self._active_cells = tuple(range(1, battery.series_cells + 1))

        self.line_cuv.setPos(self._cuv_v)
        self.line_cov.setPos(self._cov_v)
        self.line_max_temp.setPos(self._max_temp_c)
        self._on_cell_toggles_changed()

    def set_time_window_s(self, seconds: Optional[float]) -> None:
        self._time_window_s = seconds
        self._redraw_live()

    def reset_live(self, battery: BatteryProfile, protection: ProtectionProfile) -> None:
        self._replay_dataset = None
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
        self.set_thresholds(battery, protection)
        self._redraw_live()

    def append_snapshot(self, snap: SystemSnapshot) -> None:
        if self._replay_dataset is not None:
            return
        if snap.active_cell_indices and snap.active_cell_indices != self._active_cells:
            self._active_cells = snap.active_cell_indices
            self._on_cell_toggles_changed()

        t_val = float(snap.elapsed_test_s) if snap.elapsed_test_s > 0 or len(self._t) == 0 else (self._t[-1] + 0.5)
        if self._t and t_val <= self._t[-1] and snap.test_state not in ("RUNNING", "PAUSED"):
            t_val = self._t[-1] + 0.5

        self._t.append(t_val)
        self._v_pack.append(_nan_or(snap.pack_voltage_v))
        self._v_stack.append(_nan_or(snap.stack_voltage_v))
        self._i_pack.append(_nan_or(snap.pack_current_a))
        self._p_pack.append(_nan_or(snap.pack_power_w))

        for i in range(16):
            val = snap.cell_voltages_v[i] if i < len(snap.cell_voltages_v) else None
            self._cells[i].append(_nan_or(val))
            self._latest_cell_bars[i] = float(val) if val is not None else 0.0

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

        self._redraw_live()

    def _redraw_live(self) -> None:
        if not self._t:
            for c in (
                self.curve_v_pack, self.curve_v_stack, self.curve_cell_min, self.curve_cell_max,
                self.curve_t_ic, self.curve_t1, self.curve_t2, self.curve_t3, self.curve_t_mos, self.curve_t_ntc,
                self.curve_soc_cc, self.curve_soc_ocv, self.curve_soc_ekf, self.curve_soc_ukf,
                self.curve_soc_ml, self.curve_soh, *self.cell_curves,
            ):
                c.setData([], [])
            self.curve_i_pack.setData([], [])
            self.curve_p_pack.setData([], [])
            return

        t_arr = np.asarray(self._t, dtype=float)
        if self._time_window_s is not None and len(t_arr) > 2:
            cutoff = t_arr[-1] - float(self._time_window_s)
            mask = t_arr >= cutoff
        else:
            mask = slice(None)

        tx = t_arr[mask]
        self.curve_v_pack.setData(tx, np.asarray(self._v_pack, dtype=float)[mask])
        self.curve_v_stack.setData(tx, np.asarray(self._v_stack, dtype=float)[mask])
        self.curve_i_pack.setData(tx, np.asarray(self._i_pack, dtype=float)[mask])
        self.curve_p_pack.setData(tx, np.asarray(self._p_pack, dtype=float)[mask])

        for i in range(16):
            if (i + 1) in self._active_cells:
                self.cell_curves[i].setData(tx, np.asarray(self._cells[i], dtype=float)[mask])
        self.curve_cell_min.setData(tx, np.asarray(self._cell_min, dtype=float)[mask])
        self.curve_cell_max.setData(tx, np.asarray(self._cell_max, dtype=float)[mask])

        self.curve_t_ic.setData(tx, np.asarray(self._t_ic, dtype=float)[mask])
        self.curve_t1.setData(tx, np.asarray(self._t_t1, dtype=float)[mask])
        self.curve_t2.setData(tx, np.asarray(self._t_t2, dtype=float)[mask])
        self.curve_t3.setData(tx, np.asarray(self._t_t3, dtype=float)[mask])
        self.curve_t_mos.setData(tx, np.asarray(self._t_mos, dtype=float)[mask])
        self.curve_t_ntc.setData(tx, np.asarray(self._t_ntc, dtype=float)[mask])

        self.curve_soc_cc.setData(tx, np.asarray(self._soc_cc, dtype=float)[mask])
        self.curve_soc_ocv.setData(tx, np.asarray(self._soc_ocv, dtype=float)[mask])
        self.curve_soc_ekf.setData(tx, np.asarray(self._soc_ekf, dtype=float)[mask])
        self.curve_soc_ukf.setData(tx, np.asarray(self._soc_ukf, dtype=float)[mask])
        self.curve_soc_ml.setData(tx, np.asarray(self._soc_ml, dtype=float)[mask])
        self.curve_soh.setData(tx, np.asarray(self._soh, dtype=float)[mask])

        self._update_bar_chart(self._latest_cell_bars)
        self._sync_pack_right_view()

    def _update_bar_chart(self, values_16: List[float]) -> None:
        xs = np.array(self._active_cells, dtype=float)
        ys = np.array([values_16[c - 1] for c in self._active_cells], dtype=float)
        self.bar_item.setOpts(x=xs, height=ys, width=0.65)
        y_lo = min(2.0, self._cuv_v - 0.3)
        y_hi = max(4.5, self._cov_v + 0.2)
        self.pw_bar.setYRange(y_lo, y_hi)

    def load_dataset(self, dataset: ReplayDataset) -> None:
        self._replay_dataset = dataset
        snaps = dataset.snapshots
        if not snaps:
            return

        # Recover CUV/COV/active cells from metadata if present
        prot_dict = dataset.metadata.get("protection_limits") or dataset.metadata.get("protection_profile") or {}
        prot_bms = prot_dict.get("bms", {})
        prot_sw = prot_dict.get("software", {})
        if "cuv_threshold_v" in prot_bms:
            self._cuv_v = float(prot_bms["cuv_threshold_v"])
            self.line_cuv.setPos(self._cuv_v)
        if "cov_threshold_v" in prot_bms:
            self._cov_v = float(prot_bms["cov_threshold_v"])
            self.line_cov.setPos(self._cov_v)
        if "max_temp_c" in prot_sw:
            self._max_temp_c = float(prot_sw["max_temp_c"])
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
        self.curve_v_pack.setData(tx, np.array([_nan_or(s.pack_voltage_v) for s in snaps], dtype=float))
        self.curve_v_stack.setData(tx, np.array([_nan_or(s.stack_voltage_v) for s in snaps], dtype=float))
        self.curve_i_pack.setData(tx, np.array([_nan_or(s.pack_current_a) for s in snaps], dtype=float))
        self.curve_p_pack.setData(tx, np.array([_nan_or(s.pack_power_w) for s in snaps], dtype=float))

        for i in range(16):
            if (i + 1) in self._active_cells:
                self.cell_curves[i].setData(
                    tx, np.array([_nan_or(s.cell_voltages_v[i]) for s in snaps], dtype=float)
                )
        self.curve_cell_min.setData(tx, np.array([_nan_or(s.min_cell_voltage_v) for s in snaps], dtype=float))
        self.curve_cell_max.setData(tx, np.array([_nan_or(s.max_cell_voltage_v) for s in snaps], dtype=float))

        self.curve_t_ic.setData(tx, np.array([_nan_or(s.internal_temp_c) for s in snaps], dtype=float))
        self.curve_t1.setData(
            tx, np.array([_therm(s.thermistor_temps_c, "ts1", 0) for s in snaps], dtype=float)
        )
        self.curve_t2.setData(
            tx, np.array([_therm(s.thermistor_temps_c, "ts2", 1) for s in snaps], dtype=float)
        )
        self.curve_t3.setData(
            tx, np.array([_therm(s.thermistor_temps_c, "ts3", 2) for s in snaps], dtype=float)
        )
        self.curve_t_mos.setData(tx, np.array([_nan_or(s.load_mos_temp_c) for s in snaps], dtype=float))
        self.curve_t_ntc.setData(tx, np.array([_nan_or(s.load_ntc_temp_c) for s in snaps], dtype=float))

        self.curve_soc_cc.setData(tx, np.array([_nan_or(s.soc_coulomb_pct) for s in snaps], dtype=float))
        self.curve_soc_ocv.setData(tx, np.array([_nan_or(s.soc_ocv_pct) for s in snaps], dtype=float))
        self.curve_soc_ekf.setData(tx, np.array([_nan_or(s.soc_ekf_pct) for s in snaps], dtype=float))
        self.curve_soc_ukf.setData(tx, np.array([_nan_or(s.soc_ukf_pct) for s in snaps], dtype=float))
        self.curve_soc_ml.setData(tx, np.array([_nan_or(s.soc_ml_pct) for s in snaps], dtype=float))
        self.curve_soh.setData(tx, np.array([_nan_or(s.soh_pct) for s in snaps], dtype=float))

        self.set_cursor_index(0)
        self.pw_pack.autoRange()
        self._sync_pack_right_view()

    def set_cursor_index(self, idx: int) -> None:
        if self._replay_dataset is None or not self._replay_dataset.snapshots:
            return
        idx = max(0, min(len(self._replay_dataset.snapshots) - 1, idx))
        snap = self._replay_dataset.snapshots[idx]
        for cur in self._cursors:
            cur.setPos(snap.elapsed_test_s)
            cur.setVisible(True)
        vals = [float(v) if v is not None else 0.0 for v in snap.cell_voltages_v]
        self._update_bar_chart(vals)

    def reset_zoom(self) -> None:
        for pw in (self.pw_pack, self.pw_cells, self.pw_temp, self.pw_soc):
            pw.autoRange()
        self._sync_pack_right_view()
