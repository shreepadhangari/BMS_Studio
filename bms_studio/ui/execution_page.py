"""Step 3 — Live Experiment Control, Telemetry KPI Strip, Setpoint Monitor, and Event Log."""

from __future__ import annotations

from typing import List, Optional

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDoubleSpinBox,
    QFormLayout,
    QFrame,
    QGridLayout,
    QGroupBox,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QMessageBox,
    QScrollArea,
    QTableWidget,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from bms_studio.core.application_manager import ApplicationManager
from bms_studio.core.event_manager import EventSeverity, SystemEvent
from bms_studio.core.system_snapshot import SystemSnapshot
from bms_studio.core.test_engine import PreTestChecklistResult, TestState
from bms_studio.ui.components import (
    MeasurementStrip,
    PageHeader,
    StatusBadge,
    configure_table,
    confirm_hazardous_action,
    format_engineering,
    make_button,
    make_text_item,
)
from bms_studio.ui.qt_bridge import AsyncTaskDispatcher
from bms_studio.ui.themes import apply_table_item_tone, apply_tone


class ExecutionPage(QWidget):
    """Step 3 workstation interface for test lifecycle, setpoint verification, and logging status."""

    open_visualization_requested = Signal(str)

    def __init__(self, app_mgr: ApplicationManager, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self.app_mgr = app_mgr
        self._dispatcher = AsyncTaskDispatcher(self)
        self._dispatcher.completed.connect(self._on_task_completed)
        self._dispatcher.failed.connect(self._on_task_failed)

        self._last_csv_path: str = ""
        self._last_readiness: Optional[PreTestChecklistResult] = None
        self._event_cache: List[SystemEvent] = []

        root = QVBoxLayout(self)
        root.setContentsMargins(16, 12, 16, 12)
        root.setSpacing(10)

        # Header + Dedicated Execution Action Toolbar
        header = PageHeader(
            "Test Execution",
            "Monitor live measurements, controller vs SafetyShield commands, and data logging.",
        )
        self.state_badge = StatusBadge("Disconnected", "idle")
        header.add_action(self.state_badge)
        root.addWidget(header)

        cmd_bar = QFrame()
        cmd_bar.setObjectName("Panel")
        cmd_row = QHBoxLayout(cmd_bar)
        cmd_row.setContentsMargins(10, 6, 10, 6)
        cmd_row.setSpacing(8)

        self.btn_start = make_button("Start Test", variant="primary", icon_name="run")
        self.btn_start.clicked.connect(self._on_start_clicked)
        cmd_row.addWidget(self.btn_start)

        self.btn_pause = make_button("Pause", icon_name="pause")
        self.btn_pause.clicked.connect(self._on_pause_clicked)
        cmd_row.addWidget(self.btn_pause)

        self.btn_resume = make_button("Resume", variant="primary", icon_name="run")
        self.btn_resume.clicked.connect(self._on_resume_clicked)
        cmd_row.addWidget(self.btn_resume)

        self.btn_stop = make_button("Stop Test", variant="danger", icon_name="halt")
        self.btn_stop.clicked.connect(self._on_stop_clicked)
        cmd_row.addWidget(self.btn_stop)

        self.btn_clear_fault = make_button("Clear Fault", variant="warning", icon_name="reset")
        self.btn_clear_fault.clicked.connect(self._on_clear_fault_clicked)
        cmd_row.addWidget(self.btn_clear_fault)

        cmd_row.addStretch(1)
        self.btn_view_charts = make_button("Open Live Plots", icon_name="plot")
        self.btn_view_charts.clicked.connect(
            lambda: self.open_visualization_requested.emit(self._last_csv_path)
        )
        cmd_row.addWidget(self.btn_view_charts)
        root.addWidget(cmd_bar)

        # Primary Engineering Readout Strip
        strip = MeasurementStrip()
        self.kpi_pack_v = strip.add_metric("Pack Voltage", "—", min_width=105)
        self.kpi_curr = strip.add_metric("Current (+CHG/-DSG)", "—", min_width=118)
        self.kpi_power = strip.add_metric("Power (Host-Derived)", "—", min_width=110)
        self.kpi_temp = strip.add_metric("Max Temperature", "—", min_width=95)
        self.kpi_elapsed = strip.add_metric("Elapsed Time", "0.0 s", min_width=90)
        self.kpi_energy = strip.add_metric("Charge / Energy", "0.000 Ah / 0.00 Wh", compact=True, min_width=145, stretch=2)
        self.kpi_phase = strip.add_metric("Phase", "IDLE", compact=True, min_width=138, stretch=2)
        root.addWidget(strip)

        # Data Logging Status & Readiness Strip
        log_bar = QFrame()
        log_bar.setObjectName("PanelSubtle")
        lb_row = QHBoxLayout(log_bar)
        lb_row.setContentsMargins(10, 5, 10, 5)
        lb_row.setSpacing(10)
        self.log_badge = StatusBadge("CSV Idle", "idle")
        self.lbl_log_detail = QLabel("No active recording session")
        self.lbl_log_detail.setObjectName("Readout")
        self.lbl_gate_hint = QLabel("")
        self.lbl_gate_hint.setObjectName("Caption")
        lb_row.addWidget(self.log_badge)
        lb_row.addWidget(self.lbl_log_detail, 1)
        lb_row.addWidget(self.lbl_gate_hint)
        root.addWidget(log_bar)

        # Requested vs Shielded vs Measured Setpoint Comparison + Instrument Overview Tabs
        self.tabs = QTabWidget()
        root.addWidget(self.tabs, 1)

        # Tab 1: Setpoint Monitor & Compact Instrument Summary (scrollable at 1280x720)
        mon_scroll = QScrollArea()
        mon_scroll.setFrameShape(QFrame.Shape.NoFrame)
        mon_scroll.setWidgetResizable(True)
        mon_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        tab_monitor = QWidget()
        tm_lay = QVBoxLayout(tab_monitor)
        tm_lay.setContentsMargins(10, 10, 10, 10)
        tm_lay.setSpacing(10)

        grp_sp = QGroupBox("Controller Command vs SafetyShield vs Hardware Measurement")
        sp_lay = QVBoxLayout(grp_sp)
        self.lbl_ctrl_meta = QLabel("Controller: None | SafetyShield: Clean")
        self.lbl_ctrl_meta.setObjectName("Readout")
        sp_lay.addWidget(self.lbl_ctrl_meta)

        self.tbl_setpoints = QTableWidget(4, 5)
        self.tbl_setpoints.setHorizontalHeaderLabels(
            ["Parameter", "Requested", "SafetyShield", "Measured", "Shield Note"]
        )
        configure_table(self.tbl_setpoints, sortable=False, row_height=25)
        self.tbl_setpoints.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.tbl_setpoints.setFixedHeight(130)
        hdr = self.tbl_setpoints.horizontalHeader()
        for col_idx in range(5):
            hdr.setSectionResizeMode(col_idx, QHeaderView.ResizeMode.Stretch)
        for r_idx, title in enumerate(("Operating Mode", "Voltage (V)", "Current (A)", "Power (W)")):
            self.tbl_setpoints.setItem(r_idx, 0, make_text_item(title))
            for c_idx in range(1, 5):
                self.tbl_setpoints.setItem(r_idx, c_idx, make_text_item("—"))
        sp_lay.addWidget(self.tbl_setpoints)
        tm_lay.addWidget(grp_sp)

        # Compact 3-Column Instrument Detail Forms
        inst_row = QHBoxLayout()
        inst_row.setSpacing(10)

        grp_bms = QGroupBox("BQ76952 Pack and Estimators")
        f_bms = QFormLayout(grp_bms)
        self.lbl_bms_cells = QLabel("—")
        self.lbl_bms_fets = QLabel("—")
        self.lbl_bms_bal = QLabel("None")
        self.lbl_bms_faults = QLabel("Clear")
        self.lbl_soc_est = QLabel("—")
        self.lbl_soh_conf = QLabel("—")
        for w in (self.lbl_bms_cells, self.lbl_bms_fets, self.lbl_bms_bal, self.lbl_bms_faults, self.lbl_soc_est, self.lbl_soh_conf):
            w.setObjectName("Readout")
            w.setWordWrap(True)
        f_bms.addRow("Min / Max / Delta Cell:", self.lbl_bms_cells)
        f_bms.addRow("Hardware FETs:", self.lbl_bms_fets)
        f_bms.addRow("Balancing Cells:", self.lbl_bms_bal)
        f_bms.addRow("Alerts / Faults:", self.lbl_bms_faults)
        f_bms.addRow("SOC Estimators:", self.lbl_soc_est)
        f_bms.addRow("SOH / Confidence:", self.lbl_soh_conf)
        inst_row.addWidget(grp_bms, 1)

        grp_chg = QGroupBox("Charger (OWON SPE6103)")
        f_chg = QFormLayout(grp_chg)
        self.lbl_chg_state = QLabel("—")
        self.lbl_chg_meas = QLabel("—")
        self.lbl_chg_set = QLabel("—")
        self.lbl_chg_lim = QLabel("—")
        self.lbl_chg_fault = QLabel("Clear")
        for w in (self.lbl_chg_state, self.lbl_chg_meas, self.lbl_chg_set, self.lbl_chg_lim, self.lbl_chg_fault):
            w.setObjectName("Readout")
            w.setWordWrap(True)
        f_chg.addRow("Output / Mode:", self.lbl_chg_state)
        f_chg.addRow("Measured V / I / P:", self.lbl_chg_meas)
        f_chg.addRow("Setpoints (V / I):", self.lbl_chg_set)
        f_chg.addRow("OVP / OCP:", self.lbl_chg_lim)
        f_chg.addRow("Charger Fault:", self.lbl_chg_fault)
        inst_row.addWidget(grp_chg, 1)

        grp_ld = QGroupBox("Electronic Load (Atorch DL24P)")
        f_ld = QFormLayout(grp_ld)
        self.lbl_ld_state = QLabel("—")
        self.lbl_ld_meas = QLabel("—")
        self.lbl_ld_lim = QLabel("—")
        self.lbl_ld_therm = QLabel("—")
        self.lbl_ld_fault = QLabel("Clear")
        for w in (self.lbl_ld_state, self.lbl_ld_meas, self.lbl_ld_lim, self.lbl_ld_therm, self.lbl_ld_fault):
            w.setObjectName("Readout")
            w.setWordWrap(True)
        f_ld.addRow("Input / Mode:", self.lbl_ld_state)
        f_ld.addRow("Measured V / I / P / R:", self.lbl_ld_meas)
        f_ld.addRow("OVP / OCP / OPP / UVP:", self.lbl_ld_lim)
        f_ld.addRow("MOS / NTC / Fan:", self.lbl_ld_therm)
        f_ld.addRow("Load Fault:", self.lbl_ld_fault)
        inst_row.addWidget(grp_ld, 1)

        tm_lay.addLayout(inst_row, 1)
        mon_scroll.setWidget(tab_monitor)
        self.tabs.addTab(mon_scroll, "Live Setpoint and Instrument Monitor")

        # Tab 2: Filterable / Searchable Event Log
        tab_events = QWidget()
        ev_lay = QVBoxLayout(tab_events)
        ev_lay.setContentsMargins(10, 10, 10, 10)
        ev_bar = QHBoxLayout()
        ev_bar.addWidget(QLabel("Filter Severity:"))
        self.cmb_ev_sev = QComboBox()
        self.cmb_ev_sev.addItems(["All", "INFO", "WARNING", "SAFETY", "FAULT", "CRITICAL"])
        self.cmb_ev_sev.currentTextChanged.connect(lambda _: self._apply_event_filter())
        ev_bar.addWidget(self.cmb_ev_sev)

        ev_bar.addWidget(QLabel("Search:"))
        self.ed_ev_search = QLineEdit()
        self.ed_ev_search.setPlaceholderText("Filter by category, source, or message...")
        self.ed_ev_search.textChanged.connect(lambda _: self._apply_event_filter())
        ev_bar.addWidget(self.ed_ev_search, 1)

        btn_sync_ev = make_button("Sync History", icon_name="refresh")
        btn_sync_ev.clicked.connect(self.reload_event_history)
        ev_bar.addWidget(btn_sync_ev)
        ev_lay.addLayout(ev_bar)

        self.tbl_events = QTableWidget(0, 5)
        self.tbl_events.setHorizontalHeaderLabels(["UTC Timestamp", "Severity", "Category", "Source", "Message"])
        configure_table(self.tbl_events, sortable=False, row_height=25)
        ev_lay.addWidget(self.tbl_events, 1)
        self.tabs.addTab(tab_events, "Event and Safety Fault Log")

        # Tab 3: Simulation Fault Injector
        self.tab_fault_inj = self._build_fault_injector_tab()
        self.tabs.addTab(self.tab_fault_inj, "Simulation Fault Injector")

        self.reload_event_history()
        self.update_state(self.app_mgr.test_engine.state.value)

    def _build_fault_injector_tab(self) -> QWidget:
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.setContentsMargins(12, 12, 12, 12)
        lay.setSpacing(10)

        self.lbl_inj_notice = QLabel("Enable Simulation Mode in Connections to inject simulated hardware faults.")
        lay.addWidget(self.lbl_inj_notice)

        grid = QGridLayout()
        self.chk_inj_chg_disc = QCheckBox("Disconnect Charger")
        self.chk_inj_load_disc = QCheckBox("Disconnect Electronic Load")
        self.chk_inj_bms_fail = QCheckBox("BQ76952 I2C Comm Failure")
        self.chk_inj_fet_fault = QCheckBox("Force FET Hardware Fault")
        self.chk_inj_invalid = QCheckBox("Force Invalid / NaN Measurement")
        self.chk_inj_freeze = QCheckBox("Freeze Telemetry (Stale Watchdog)")

        grid.addWidget(self.chk_inj_chg_disc, 0, 0)
        grid.addWidget(self.chk_inj_load_disc, 0, 1)
        grid.addWidget(self.chk_inj_bms_fail, 0, 2)
        grid.addWidget(self.chk_inj_fet_fault, 1, 0)
        grid.addWidget(self.chk_inj_invalid, 1, 1)
        grid.addWidget(self.chk_inj_freeze, 1, 2)

        self.chk_inj_ov = QCheckBox("Force Cell Overvoltage (V):")
        self.sp_inj_ov = QDoubleSpinBox()
        self.sp_inj_ov.setRange(3.0, 5.0)
        self.sp_inj_ov.setValue(4.40)
        self.sp_inj_ov.setSingleStep(0.05)

        self.chk_inj_uv = QCheckBox("Force Cell Undervoltage (V):")
        self.sp_inj_uv = QDoubleSpinBox()
        self.sp_inj_uv.setRange(1.0, 3.5)
        self.sp_inj_uv.setValue(2.40)
        self.sp_inj_uv.setSingleStep(0.05)

        self.chk_inj_oc = QCheckBox("Force Overcurrent (A):")
        self.sp_inj_oc = QDoubleSpinBox()
        self.sp_inj_oc.setRange(-30.0, 30.0)
        self.sp_inj_oc.setValue(18.0)

        self.chk_inj_ot = QCheckBox("Force Overtemperature (°C):")
        self.sp_inj_ot = QDoubleSpinBox()
        self.sp_inj_ot.setRange(20.0, 120.0)
        self.sp_inj_ot.setValue(72.0)

        grid.addWidget(self.chk_inj_ov, 2, 0)
        grid.addWidget(self.sp_inj_ov, 2, 1)
        grid.addWidget(self.chk_inj_uv, 2, 2)
        grid.addWidget(self.sp_inj_uv, 2, 3)
        grid.addWidget(self.chk_inj_oc, 3, 0)
        grid.addWidget(self.sp_inj_oc, 3, 1)
        grid.addWidget(self.chk_inj_ot, 3, 2)
        grid.addWidget(self.sp_inj_ot, 3, 3)
        lay.addLayout(grid)

        btn_row = QHBoxLayout()
        self.btn_apply_faults = make_button("Apply Injected Faults", variant="danger", icon_name="warning")
        self.btn_apply_faults.clicked.connect(self._apply_fault_injection)
        btn_row.addWidget(self.btn_apply_faults)

        self.btn_reset_faults = make_button("Reset Simulated Faults", icon_name="reset")
        self.btn_reset_faults.clicked.connect(self._reset_fault_injection)
        btn_row.addWidget(self.btn_reset_faults)
        btn_row.addStretch(1)
        lay.addLayout(btn_row)
        lay.addStretch(1)
        return w

    def _sync_fault_injector_enabled(self) -> None:
        sim = self.app_mgr.devices.simulation_mode and self.app_mgr.devices.simulation_rig is not None
        for w in (
            self.chk_inj_chg_disc, self.chk_inj_load_disc, self.chk_inj_bms_fail,
            self.chk_inj_fet_fault, self.chk_inj_invalid, self.chk_inj_freeze,
            self.chk_inj_ov, self.sp_inj_ov, self.chk_inj_uv, self.sp_inj_uv,
            self.chk_inj_oc, self.sp_inj_oc, self.chk_inj_ot, self.sp_inj_ot,
            self.btn_apply_faults, self.btn_reset_faults,
        ):
            w.setEnabled(sim)
        self.lbl_inj_notice.setText(
            "Simulation Mode Active — injected faults drive the coupled mock battery and instruments."
            if sim
            else "Real Hardware Mode Active — simulated fault injection is locked out for equipment safety."
        )
        apply_tone(self.lbl_inj_notice, "info" if sim else "idle")

    def _apply_fault_injection(self) -> None:
        rig = self.app_mgr.devices.simulation_rig
        if not self.app_mgr.devices.simulation_mode or rig is None:
            return
        f = rig.battery.faults
        f.charger_disconnected = self.chk_inj_chg_disc.isChecked()
        f.load_disconnected = self.chk_inj_load_disc.isChecked()
        f.bms_comm_failure = self.chk_inj_bms_fail.isChecked()
        f.force_fet_fault = self.chk_inj_fet_fault.isChecked()
        f.force_invalid_measurement = self.chk_inj_invalid.isChecked()
        f.freeze_telemetry = self.chk_inj_freeze.isChecked()
        f.force_cell_overvoltage_v = self.sp_inj_ov.value() if self.chk_inj_ov.isChecked() else None
        f.force_cell_undervoltage_v = self.sp_inj_uv.value() if self.chk_inj_uv.isChecked() else None
        f.force_overcurrent_a = self.sp_inj_oc.value() if self.chk_inj_oc.isChecked() else None
        f.force_overtemp_c = self.sp_inj_ot.value() if self.chk_inj_ot.isChecked() else None
        self.app_mgr.events.emit(
            EventSeverity.WARNING,
            "FAULT_INJECTED",
            "Operator applied simulated fault conditions.",
            source="ui.execution",
        )

    def _reset_fault_injection(self) -> None:
        rig = self.app_mgr.devices.simulation_rig
        if rig is None:
            return
        rig.reset_faults()
        for cb in (
            self.chk_inj_chg_disc, self.chk_inj_load_disc, self.chk_inj_bms_fail,
            self.chk_inj_fet_fault, self.chk_inj_invalid, self.chk_inj_freeze,
            self.chk_inj_ov, self.chk_inj_uv, self.chk_inj_oc, self.chk_inj_ot,
        ):
            cb.setChecked(False)
        self.app_mgr.events.emit(
            EventSeverity.INFO,
            "FAULT_INJ_RESET",
            "Cleared all simulated fault injections.",
            source="ui.execution",
        )

    def set_readiness(self, checklist: Optional[PreTestChecklistResult]) -> None:
        self._last_readiness = checklist
        self.update_state(self.app_mgr.test_engine.state.value)

    def _refresh_gate_hint(self, state_str: str) -> None:
        """Display start-gate readiness only when idle/completed; show execution status while running."""
        if state_str in (TestState.RUNNING.value, TestState.PAUSING.value, TestState.PAUSED.value, TestState.ARMED.value):
            self.lbl_gate_hint.setText("Execution active — hardware and software interlocks armed")
            apply_tone(self.lbl_gate_hint, "ok")
            return
        if state_str in (TestState.FAULT.value, TestState.ESTOP.value):
            self.lbl_gate_hint.setText("Outputs de-energized — inspect fault and clear when safe")
            apply_tone(self.lbl_gate_hint, "err")
            return
        checklist = self._last_readiness
        if checklist is None:
            self.lbl_gate_hint.setText("")
        elif checklist.ready:
            self.lbl_gate_hint.setText("Preflight 12/12 passed")
            apply_tone(self.lbl_gate_hint, "ok")
        else:
            self.lbl_gate_hint.setText(f"Start blocked: {checklist.blocking_reasons[0]}")
            apply_tone(self.lbl_gate_hint, "err")

    def logging_status(self) -> str:
        """Concise bottom-statusbar string derived from live CSV writer state."""
        eng = self.app_mgr.test_engine
        writer = eng._csv_writer
        if writer is not None and writer.is_open:
            err = writer.last_error
            if err:
                return f"CSV Error: {err}"
            return f"Recording: {writer.csv_path.name} ({writer.row_count} rows)"
        if self._last_csv_path:
            return f"CSV Idle (Last: {self._last_csv_path.split('/')[-1].split(chr(92))[-1]})"
        return "CSV Idle"

    def _on_start_clicked(self) -> None:
        checklist = self.app_mgr.test_engine.evaluate_pretest_checklist(
            self.app_mgr.active_battery,
            self.app_mgr.active_protection,
            self.app_mgr.active_test,
        )
        if not checklist.ready:
            QMessageBox.warning(
                self,
                "Pre-Test Gate Blocked",
                "Cannot start test until all 12 checks pass:\n\n- " + "\n- ".join(checklist.blocking_reasons),
            )
            return
        self._dispatcher.run(
            "start_test",
            lambda: self.app_mgr.test_engine.start_test(
                self.app_mgr.active_battery,
                self.app_mgr.active_protection,
                self.app_mgr.active_test,
            ),
        )

    def _on_pause_clicked(self) -> None:
        self.app_mgr.test_engine.pause_test()

    def _on_resume_clicked(self) -> None:
        self.app_mgr.test_engine.resume_test()

    def _on_stop_clicked(self) -> None:
        self._dispatcher.run("stop_test", self.app_mgr.test_engine.stop_test)

    def _on_clear_fault_clicked(self) -> None:
        if confirm_hazardous_action(
            self,
            "Clear Fault and Reset E-STOP",
            "Confirm hardware has been physically inspected and is safe to reset latched state?",
        ):
            self.app_mgr.test_engine.reset_from_fault_or_estop("Cleared from Execution workspace")

    def _on_task_completed(self, task_name: str, result: object) -> None:
        if task_name == "start_test" and result is not None:
            self._last_csv_path = str(result)
        self.update_state(self.app_mgr.test_engine.state.value)

    def _on_task_failed(self, task_name: str, msg: str) -> None:
        QMessageBox.critical(self, f"Execution Action Failed ({task_name})", msg)
        self.update_state(self.app_mgr.test_engine.state.value)

    def update_state(self, state_str: str) -> None:
        tone_kind = (
            "ok"
            if state_str in (TestState.RUNNING.value, TestState.COMPLETED.value)
            else ("warn" if state_str in (TestState.PAUSING.value, TestState.PAUSED.value, TestState.PRECHECK.value, TestState.ARMED.value)
                  else ("err" if state_str in (TestState.FAULT.value, TestState.ESTOP.value) else "idle"))
        )
        self.state_badge.set_status(state_str.title(), tone_kind)

        gate_ok = True if self._last_readiness is None else self._last_readiness.ready
        can_start = state_str in (TestState.IDLE.value, TestState.COMPLETED.value) and gate_ok
        self.btn_start.setEnabled(can_start)
        if not gate_ok and self._last_readiness:
            self.btn_start.setToolTip("Blocked: " + self._last_readiness.blocking_reasons[0])
        else:
            self.btn_start.setToolTip("Start configured test profile")

        self.btn_pause.setEnabled(state_str == TestState.RUNNING.value)
        self.btn_resume.setEnabled(state_str == TestState.PAUSED.value)
        self.btn_stop.setEnabled(state_str in (TestState.RUNNING.value, TestState.PAUSING.value, TestState.PAUSED.value))
        self.btn_clear_fault.setEnabled(state_str in (TestState.FAULT.value, TestState.ESTOP.value))
        self._refresh_gate_hint(state_str)
        self._sync_fault_injector_enabled()

    def update_snapshot(self, snap: SystemSnapshot) -> None:
        tp = self.app_mgr.active_test
        writer = self.app_mgr.test_engine._csv_writer
        csv_p = self.app_mgr.test_engine.current_csv_path
        if csv_p is not None:
            self._last_csv_path = str(csv_p)

        # Logging status derived accurately from writer state (never confuses idle with active recording)
        if writer is not None and writer.is_open:
            if writer.last_error:
                self.log_badge.set_status("CSV Error", "err")
                self.lbl_log_detail.setText(writer.last_error)
            else:
                self.log_badge.set_status("Recording", "ok")
                self.lbl_log_detail.setText(
                    f"{writer.csv_path.name}  |  {writer.row_count} sample(s)  |  Interval {tp.sampling_interval_s:.2f} s"
                )
        else:
            self.log_badge.set_status("CSV Idle", "idle")
            if self._last_csv_path:
                from pathlib import Path

                self.lbl_log_detail.setText(f"Completed file: {Path(self._last_csv_path).name}")
            else:
                self.lbl_log_detail.setText("Waiting to start test recording")

        # KPI Strip
        self.kpi_pack_v.set_value(format_engineering(snap.stack_voltage_v, 3, " V"), "info" if snap.stack_voltage_v is not None else "idle")
        self.kpi_curr.set_value(
            format_engineering(snap.pack_current_a, 3, " A", signed=True),
            "ok" if snap.pack_current_a is not None else "idle",
        )
        self.kpi_power.set_value(format_engineering(snap.pack_power_w, 2, " W"))
        self.kpi_temp.set_value(format_engineering(snap.max_temp_c, 1, " °C"))
        self.kpi_elapsed.set_value(f"{snap.elapsed_test_s:.1f} s")
        self.kpi_energy.set_value(f"{snap.accumulated_charge_ah:.4f} Ah / {snap.accumulated_energy_wh:.2f} Wh")
        self.kpi_phase.set_value(snap.active_phase or "IDLE")

        # Setpoint Monitor Table (Requested vs SafetyShield vs Measured)
        c_str = f"{snap.controller_name or 'None'}"
        if snap.controller_version:
            c_str += f" v{snap.controller_version}"
        if snap.controller_exec_time_ms is not None:
            c_str += f" ({snap.controller_exec_time_ms:.2f} ms)"
        shield_str = f"INTERVENED: {snap.safety_intervention_reason}" if snap.safety_modified else "CLEAN"
        self.lbl_ctrl_meta.setText(f"Controller: {c_str}   |   SafetyShield: {shield_str}")
        apply_tone(self.lbl_ctrl_meta, "warn" if snap.safety_modified else "idle")

        is_chg = snap.operating_mode in ("CC_CHARGE", "CV_CHARGE", "CHARGE")
        is_dsg = snap.operating_mode in ("CC_DISCHARGE", "CV_DISCHARGE", "CP_DISCHARGE", "DISCHARGE")
        meas_v = snap.charger_voltage_v if is_chg else (snap.load_voltage_v if is_dsg else snap.stack_voltage_v)
        meas_i = snap.charger_current_a if is_chg else (snap.load_current_a if is_dsg else snap.pack_current_a)
        meas_p = snap.charger_power_w if is_chg else (snap.load_power_w if is_dsg else snap.pack_power_w)

        sp_rows = [
            (snap.requested_mode or "IDLE", snap.operating_mode or "IDLE",
             snap.charger_mode if is_chg else (snap.load_mode if is_dsg else "Idle"),
             snap.safety_intervention_reason if snap.safety_modified else "Match"),
            (format_engineering(snap.requested_voltage_v, 3, " V"),
             format_engineering(snap.applied_voltage_v, 3, " V"),
             format_engineering(meas_v, 3, " V"),
             "Clamped" if snap.safety_modified else "Nominal"),
            (format_engineering(snap.requested_current_a, 3, " A"),
             format_engineering(snap.applied_current_a, 3, " A"),
             format_engineering(meas_i, 3, " A"),
             "Clamped" if snap.safety_modified else "Nominal"),
            (format_engineering(snap.requested_power_w, 2, " W"),
             format_engineering(snap.applied_power_w, 2, " W"),
             format_engineering(meas_p, 2, " W"),
             "Nominal"),
        ]
        for r_idx, cols in enumerate(sp_rows):
            for c_idx, txt in enumerate(cols):
                it = self.tbl_setpoints.item(r_idx, c_idx + 1)
                if it is not None:
                    it.setText(txt)

        # Instrument Detail Tabs
        self.lbl_bms_cells.setText(
            f"{format_engineering(snap.min_cell_voltage_v, 4)} / "
            f"{format_engineering(snap.max_cell_voltage_v, 4)} / "
            f"{format_engineering(snap.cell_delta_v, 4, ' V')}"
        )
        self.lbl_bms_fets.setText(
            f"EN={snap.fet_en} CHG={snap.chg_fet_on} DSG={snap.dsg_fet_on} "
            f"PCHG={snap.pchg_fet_on} PDSG={snap.pdsg_fet_on}"
        )
        self.lbl_bms_bal.setText(", ".join(f"C{c}" for c in snap.balancing_cells) if snap.balancing_cells else "None")
        faults = list(snap.bms_safety_faults) + list(snap.bms_pf_faults)
        self.lbl_bms_faults.setText(
            ", ".join(faults) if faults else (f"Alerts: {', '.join(snap.bms_safety_alerts)}" if snap.bms_safety_alerts else "Clear")
        )
        apply_tone(self.lbl_bms_faults, "err" if faults else ("warn" if snap.bms_safety_alerts else "ok"))
        self.lbl_soc_est.setText(
            f"CC {format_engineering(snap.soc_coulomb_pct, 1, '%')} · "
            f"OCV {format_engineering(snap.soc_ocv_pct, 1, '%')} · "
            f"EKF {format_engineering(snap.soc_ekf_pct, 1, '%')} · "
            f"UKF {format_engineering(snap.soc_ukf_pct, 1, '%')} · "
            f"ML {format_engineering(snap.soc_ml_pct, 1, '%')}"
        )
        self.lbl_soh_conf.setText(
            f"SOH {format_engineering(snap.soh_pct, 1, '%')} · Conf {format_engineering(snap.estimator_confidence, 2)}"
        )

        self.lbl_chg_state.setText(f"{'ON' if snap.charger_output_enabled else 'OFF'} | {snap.charger_mode or '—'}")
        self.lbl_chg_meas.setText(
            f"{format_engineering(snap.charger_voltage_v, 3, 'V')} / "
            f"{format_engineering(snap.charger_current_a, 3, 'A')} / "
            f"{format_engineering(snap.charger_power_w, 2, 'W')}"
        )
        self.lbl_chg_set.setText(
            f"{format_engineering(snap.charger_set_voltage_v, 3, 'V')} / {format_engineering(snap.charger_set_current_a, 3, 'A')}"
        )
        self.lbl_chg_lim.setText(
            f"OVP {format_engineering(snap.charger_ovp_v, 2, 'V')} · OCP {format_engineering(snap.charger_ocp_a, 2, 'A')}"
        )
        self.lbl_chg_fault.setText(snap.charger_fault_summary or ("Fault" if snap.charger_fault_active else "Clear"))
        apply_tone(self.lbl_chg_fault, "err" if snap.charger_fault_active else "ok")

        self.lbl_ld_state.setText(f"{'ON' if snap.load_input_enabled else 'OFF'} | {snap.load_mode or '—'}")
        self.lbl_ld_meas.setText(
            f"{format_engineering(snap.load_voltage_v, 3, 'V')} / "
            f"{format_engineering(snap.load_current_a, 3, 'A')} / "
            f"{format_engineering(snap.load_power_w, 2, 'W')} / "
            f"{format_engineering(snap.load_resistance_ohm, 2, 'Ω')}"
        )
        self.lbl_ld_lim.setText(
            f"{format_engineering(snap.load_ovp_v, 1, 'V')} / {format_engineering(snap.load_ocp_a, 1, 'A')} / "
            f"{format_engineering(snap.load_opp_w, 1, 'W')} / UVP {format_engineering(snap.load_uvp_v, 2, 'V')}"
        )
        self.lbl_ld_therm.setText(
            f"MOS {format_engineering(snap.load_mos_temp_c, 1, '°C')} · NTC {format_engineering(snap.load_ntc_temp_c, 1, '°C')} · "
            f"{snap.load_fan_rpm if snap.load_fan_rpm is not None else '—'} RPM"
        )
        self.lbl_ld_fault.setText(snap.load_fault_summary or ("Fault" if snap.load_fault_active else "Clear"))
        apply_tone(self.lbl_ld_fault, "err" if snap.load_fault_active else "ok")

    def reload_event_history(self) -> None:
        self._event_cache = list(self.app_mgr.events.get_events(limit=300))
        self.tbl_events.setRowCount(0)
        for evt in self._event_cache:
            self._insert_event_row(evt)
        self._apply_event_filter()

    def append_event(self, evt: object) -> None:
        if not isinstance(evt, SystemEvent):
            return
        self._event_cache.append(evt)
        if len(self._event_cache) > 350:
            self._event_cache = self._event_cache[-350:]
        if self.tbl_events.rowCount() >= 350:
            self.tbl_events.removeRow(0)
        self._insert_event_row(evt)

    def _insert_event_row(self, evt: SystemEvent) -> None:
        row = self.tbl_events.rowCount()
        self.tbl_events.insertRow(row)
        sev = evt.severity.value
        tone_kind = {"INFO": "idle", "WARNING": "warn", "SAFETY": "info", "FAULT": "err", "CRITICAL": "err"}.get(sev, "idle")
        vals = (evt.timestamp_utc, sev, evt.category, evt.source, evt.message)
        for col, text in enumerate(vals):
            it = make_text_item(str(text))
            if col in (1, 2):
                apply_table_item_tone(it, tone_kind)
            self.tbl_events.setItem(row, col, it)
        self.tbl_events.setRowHidden(row, not self._event_matches_filter(evt))
        if not self.tbl_events.isRowHidden(row):
            self.tbl_events.scrollToBottom()

    def _event_matches_filter(self, evt: SystemEvent) -> bool:
        sev_f = self.cmb_ev_sev.currentText()
        if sev_f != "All" and evt.severity.value != sev_f:
            return False
        q = self.ed_ev_search.text().strip().lower()
        if q:
            hay = f"{evt.category} {evt.source} {evt.message}".lower()
            return q in hay
        return True

    def _apply_event_filter(self) -> None:
        for r in range(self.tbl_events.rowCount()):
            sev = self.tbl_events.item(r, 1).text() if self.tbl_events.item(r, 1) else ""
            cat = self.tbl_events.item(r, 2).text() if self.tbl_events.item(r, 2) else ""
            src = self.tbl_events.item(r, 3).text() if self.tbl_events.item(r, 3) else ""
            msg = self.tbl_events.item(r, 4).text() if self.tbl_events.item(r, 4) else ""

            sev_f = self.cmb_ev_sev.currentText()
            q = self.ed_ev_search.text().strip().lower()
            visible = (sev_f == "All" or sev == sev_f) and (not q or q in f"{cat} {src} {msg}".lower())
            self.tbl_events.setRowHidden(r, not visible)
