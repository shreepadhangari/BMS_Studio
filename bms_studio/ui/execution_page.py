"""Step 3 — Live Test Execution Control, Multi-Instrument Matrix, Fault Injection & Event Log."""

from __future__ import annotations

from typing import Optional

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (
    QCheckBox,
    QDoubleSpinBox,
    QFormLayout,
    QGridLayout,
    QGroupBox,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QMessageBox,
    QPushButton,
    QSplitter,
    QTableWidget,
    QTableWidgetItem,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from bms_studio.core.application_manager import ApplicationManager
from bms_studio.core.event_manager import EventSeverity, SystemEvent
from bms_studio.core.system_snapshot import SystemSnapshot
from bms_studio.core.test_engine import TestState
from bms_studio.ui.qt_bridge import AsyncTaskDispatcher
from bms_studio.ui.theme import status_pill_style


def _fmt(val: Optional[float], decimals: int = 3, unit: str = "") -> str:
    if val is None:
        return "---"
    return f"{val:.{decimals}f}{unit}"


class ExecutionPage(QWidget):
    """Step 3 HMI page for orchestrating tests, monitoring live status, and injecting sim faults."""

    open_visualization_requested = Signal(str)

    def __init__(self, app_mgr: ApplicationManager, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.app_mgr = app_mgr
        self._dispatcher = AsyncTaskDispatcher(self)
        self._dispatcher.completed.connect(self._on_task_completed)
        self._dispatcher.failed.connect(self._on_task_failed)
        self._last_csv_path: str = ""

        root = QVBoxLayout(self)
        root.setContentsMargins(16, 14, 16, 14)
        root.setSpacing(10)

        # Header & Control Bar
        hdr = QHBoxLayout()
        title = QLabel("STEP 3 — Live Test Execution & Safety Shield Supervision")
        title.setObjectName("PageTitle")
        hdr.addWidget(title)
        hdr.addStretch(1)

        self.btn_start = QPushButton("Start Test")
        self.btn_start.setObjectName("SuccessButton")
        self.btn_start.clicked.connect(self._on_start_clicked)
        hdr.addWidget(self.btn_start)

        self.btn_pause = QPushButton("Pause")
        self.btn_pause.clicked.connect(self._on_pause_clicked)
        hdr.addWidget(self.btn_pause)

        self.btn_resume = QPushButton("Resume")
        self.btn_resume.setObjectName("PrimaryButton")
        self.btn_resume.clicked.connect(self._on_resume_clicked)
        hdr.addWidget(self.btn_resume)

        self.btn_stop = QPushButton("Stop Test")
        self.btn_stop.setObjectName("DangerButton")
        self.btn_stop.clicked.connect(self._on_stop_clicked)
        hdr.addWidget(self.btn_stop)

        self.btn_clear_fault = QPushButton("Clear Fault / Reset")
        self.btn_clear_fault.clicked.connect(self._on_clear_fault_clicked)
        hdr.addWidget(self.btn_clear_fault)

        self.btn_view_charts = QPushButton("View Plots (Step 4)")
        self.btn_view_charts.clicked.connect(
            lambda: self.open_visualization_requested.emit(self._last_csv_path)
        )
        hdr.addWidget(self.btn_view_charts)
        root.addLayout(hdr)

        # Active profile / CSV summary strip
        strip = QHBoxLayout()
        self.lbl_exec_summary = QLabel("Profile: --- | Phase: IDLE | Log File: ---")
        self.lbl_exec_summary.setStyleSheet("color: #cbd5e1; font-weight: 600;")
        strip.addWidget(self.lbl_exec_summary, 1)

        self.lbl_state_pill = QLabel("DISCONNECTED")
        self.lbl_state_pill.setStyleSheet(status_pill_style("idle"))
        strip.addWidget(self.lbl_state_pill)
        root.addLayout(strip)

        # 4-Column Instrument + Safety Shield Live Matrix
        matrix = QGridLayout()
        matrix.setSpacing(10)

        # Card 1: BQ76952 Pack
        grp_bms = QGroupBox("Pack & BQ76952 BMS")
        f_bms = QFormLayout(grp_bms)
        self.lbl_bms_stack = QLabel("---")
        self.lbl_bms_pack = QLabel("---")
        self.lbl_bms_curr = QLabel("---")
        self.lbl_bms_pwr = QLabel("--- (Host-Derived)")
        self.lbl_bms_cells = QLabel("---")
        self.lbl_bms_temp = QLabel("---")
        self.lbl_bms_fets = QLabel("---")
        self.lbl_bms_bal = QLabel("---")
        self.lbl_bms_faults = QLabel("None")
        f_bms.addRow("Stack Voltage:", self.lbl_bms_stack)
        f_bms.addRow("Pack Voltage:", self.lbl_bms_pack)
        f_bms.addRow("Pack Current (+CHG/-DSG):", self.lbl_bms_curr)
        f_bms.addRow("Pack Power (Derived):", self.lbl_bms_pwr)
        f_bms.addRow("Min / Max / Delta Cell:", self.lbl_bms_cells)
        f_bms.addRow("Max / IC Temp:", self.lbl_bms_temp)
        f_bms.addRow("FET Status:", self.lbl_bms_fets)
        f_bms.addRow("Balancing Cells:", self.lbl_bms_bal)
        f_bms.addRow("BMS Alerts / Faults:", self.lbl_bms_faults)
        matrix.addWidget(grp_bms, 0, 0)

        # Card 2: Charger (OWON SPE6103)
        grp_chg = QGroupBox("Charger (OWON SPE6103)")
        f_chg = QFormLayout(grp_chg)
        self.lbl_chg_conn = QLabel("---")
        self.lbl_chg_out = QLabel("---")
        self.lbl_chg_meas = QLabel("---")
        self.lbl_chg_set = QLabel("---")
        self.lbl_chg_prot = QLabel("---")
        self.lbl_chg_fault = QLabel("None")
        f_chg.addRow("Connection / Age:", self.lbl_chg_conn)
        f_chg.addRow("Output / Mode:", self.lbl_chg_out)
        f_chg.addRow("Measured V / I / P:", self.lbl_chg_meas)
        f_chg.addRow("Setpoints (V / I):", self.lbl_chg_set)
        f_chg.addRow("OVP / OCP Limits:", self.lbl_chg_prot)
        f_chg.addRow("Charger Faults:", self.lbl_chg_fault)
        matrix.addWidget(grp_chg, 0, 1)

        # Card 3: Electronic Load (Atorch DL24P)
        grp_load = QGroupBox("Electronic Load (Atorch DL24P)")
        f_load = QFormLayout(grp_load)
        self.lbl_load_conn = QLabel("---")
        self.lbl_load_in = QLabel("---")
        self.lbl_load_meas = QLabel("---")
        self.lbl_load_set = QLabel("---")
        self.lbl_load_prot = QLabel("---")
        self.lbl_load_therm = QLabel("---")
        self.lbl_load_fault = QLabel("None")
        f_load.addRow("Connection / Age:", self.lbl_load_conn)
        f_load.addRow("Input / Mode:", self.lbl_load_in)
        f_load.addRow("Measured V / I / P / R:", self.lbl_load_meas)
        f_load.addRow("Setpoint:", self.lbl_load_set)
        f_load.addRow("OVP / OCP / OPP / UVP:", self.lbl_load_prot)
        f_load.addRow("MOS / NTC / Fan RPM:", self.lbl_load_therm)
        f_load.addRow("Load Faults:", self.lbl_load_fault)
        matrix.addWidget(grp_load, 1, 0)

        # Card 4: Controller, Safety Shield & Estimators
        grp_ctrl = QGroupBox("Controller, Safety Shield & State Estimators")
        f_ctrl = QFormLayout(grp_ctrl)
        self.lbl_ctrl_name = QLabel("---")
        self.lbl_ctrl_req = QLabel("---")
        self.lbl_ctrl_app = QLabel("---")
        self.lbl_shield_stat = QLabel("CLEAN")
        self.lbl_ah_wh = QLabel("0.000 Ah / 0.000 Wh")
        self.lbl_soc_est = QLabel("CC: --- | OCV: --- | EKF: --- | UKF: ---")
        self.lbl_soh_conf = QLabel("SOH: --- | Conf: ---")
        f_ctrl.addRow("Active Controller:", self.lbl_ctrl_name)
        f_ctrl.addRow("Requested Command:", self.lbl_ctrl_req)
        f_ctrl.addRow("Applied (Shielded):", self.lbl_ctrl_app)
        f_ctrl.addRow("Safety Intervention:", self.lbl_shield_stat)
        f_ctrl.addRow("Accumulated Ah / Wh:", self.lbl_ah_wh)
        f_ctrl.addRow("SOC Estimators (%):", self.lbl_soc_est)
        f_ctrl.addRow("SOH / Confidence:", self.lbl_soh_conf)
        matrix.addWidget(grp_ctrl, 1, 1)

        root.addLayout(matrix)

        # Bottom Tabs: Event Log & Simulation Fault Injector
        bottom_tabs = QTabWidget()
        root.addWidget(bottom_tabs, 1)

        # Tab 1: Live Event & Fault Log
        tab_events = QWidget()
        ev_lay = QVBoxLayout(tab_events)
        ev_hdr = QHBoxLayout()
        ev_hdr.addWidget(QLabel("Timestamped safety interventions, state transitions, and faults:"))
        ev_hdr.addStretch(1)
        btn_refresh_ev = QPushButton("Sync History")
        btn_refresh_ev.clicked.connect(self.reload_event_history)
        ev_hdr.addWidget(btn_refresh_ev)
        ev_lay.addLayout(ev_hdr)

        self.tbl_events = QTableWidget(0, 5)
        self.tbl_events.setHorizontalHeaderLabels(["UTC Time", "Severity", "Category", "Source", "Message"])
        self.tbl_events.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        self.tbl_events.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        self.tbl_events.horizontalHeader().setSectionResizeMode(2, QHeaderView.ResizeMode.ResizeToContents)
        self.tbl_events.horizontalHeader().setSectionResizeMode(3, QHeaderView.ResizeMode.ResizeToContents)
        self.tbl_events.horizontalHeader().setSectionResizeMode(4, QHeaderView.ResizeMode.Stretch)
        self.tbl_events.verticalHeader().setVisible(False)
        self.tbl_events.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.tbl_events.setAlternatingRowColors(True)
        ev_lay.addWidget(self.tbl_events)
        bottom_tabs.addTab(tab_events, "Event & Safety Fault Log")

        # Tab 2: Simulation Fault Injector
        self.tab_fault_inj = self._build_fault_injector_tab()
        bottom_tabs.addTab(self.tab_fault_inj, "Simulation Fault Injector")

        self.reload_event_history()
        self.update_state(self.app_mgr.test_engine.state.value)

    def _build_fault_injector_tab(self) -> QWidget:
        w = QWidget()
        lay = QVBoxLayout(w)

        self.lbl_inj_notice = QLabel(
            "Simulation Mode must be enabled in Step 0 to inject simulated faults."
        )
        self.lbl_inj_notice.setStyleSheet("color: #fbbf24; font-weight: 600;")
        lay.addWidget(self.lbl_inj_notice)

        grid = QGridLayout()
        self.chk_inj_chg_disc = QCheckBox("Disconnect Charger")
        self.chk_inj_load_disc = QCheckBox("Disconnect Electronic Load")
        self.chk_inj_bms_fail = QCheckBox("BQ76952 I2C Comm Failure")
        self.chk_inj_fet_fault = QCheckBox("Force FET / Hardware Fault")
        self.chk_inj_invalid = QCheckBox("Force Invalid / NaN Measurement")
        self.chk_inj_freeze = QCheckBox("Freeze Telemetry (Stale Watchdog Test)")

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

        self.chk_inj_ot = QCheckBox("Force Overtemperature (C):")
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
        self.btn_apply_faults = QPushButton("Apply Injected Faults")
        self.btn_apply_faults.setObjectName("DangerButton")
        self.btn_apply_faults.clicked.connect(self._apply_fault_injection)
        btn_row.addWidget(self.btn_apply_faults)

        self.btn_reset_faults = QPushButton("Reset All Simulated Faults")
        self.btn_reset_faults.clicked.connect(self._reset_fault_injection)
        btn_row.addWidget(self.btn_reset_faults)
        btn_row.addStretch(1)
        lay.addLayout(btn_row)
        lay.addStretch(1)
        return w

    def _sync_fault_injector_enabled(self) -> None:
        sim = self.app_mgr.devices.simulation_mode and self.app_mgr.devices.simulation_rig is not None
        for w in (
            self.chk_inj_chg_disc,
            self.chk_inj_load_disc,
            self.chk_inj_bms_fail,
            self.chk_inj_fet_fault,
            self.chk_inj_invalid,
            self.chk_inj_freeze,
            self.chk_inj_ov,
            self.sp_inj_ov,
            self.chk_inj_uv,
            self.sp_inj_uv,
            self.chk_inj_oc,
            self.sp_inj_oc,
            self.chk_inj_ot,
            self.sp_inj_ot,
            self.btn_apply_faults,
            self.btn_reset_faults,
        ):
            w.setEnabled(sim)
        self.lbl_inj_notice.setText(
            "Simulation Mode ACTIVE — faults below act directly on the coupled simulated battery/instruments."
            if sim
            else "Real Hardware Mode active — Fault Injection is disabled for hardware safety."
        )
        self.lbl_inj_notice.setStyleSheet(
            "color: #38bdf8; font-weight: 600;" if sim else "color: #94a3b8; font-weight: 600;"
        )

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
            self.chk_inj_chg_disc,
            self.chk_inj_load_disc,
            self.chk_inj_bms_fail,
            self.chk_inj_fet_fault,
            self.chk_inj_invalid,
            self.chk_inj_freeze,
            self.chk_inj_ov,
            self.chk_inj_uv,
            self.chk_inj_oc,
            self.chk_inj_ot,
        ):
            cb.setChecked(False)
        self.app_mgr.events.emit(
            EventSeverity.INFO,
            "FAULT_INJ_RESET",
            "Cleared all simulated fault injections.",
            source="ui.execution",
        )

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
        ans = QMessageBox.question(
            self,
            "Clear Fault / Reset E-STOP",
            "Confirm that instruments are physically safe and acknowledge fault/E-STOP reset?",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
        )
        if ans == QMessageBox.StandardButton.Yes:
            self.app_mgr.test_engine.reset_from_fault_or_estop("Cleared from Step 3 Execution Page")

    def _on_task_completed(self, task_name: str, result: object) -> None:
        if task_name == "start_test" and result is not None:
            self._last_csv_path = str(result)
        self.update_state(self.app_mgr.test_engine.state.value)

    def _on_task_failed(self, task_name: str, msg: str) -> None:
        QMessageBox.critical(self, f"Execution Action Failed ({task_name})", msg)
        self.update_state(self.app_mgr.test_engine.state.value)

    def update_state(self, state_str: str) -> None:
        self.lbl_state_pill.setText(state_str)
        kind = "idle"
        if state_str in (TestState.RUNNING.value, TestState.COMPLETED.value):
            kind = "ok"
        elif state_str in (TestState.PAUSING.value, TestState.PAUSED.value, TestState.PRECHECK.value, TestState.ARMED.value):
            kind = "warn"
        elif state_str in (TestState.FAULT.value, TestState.ESTOP.value):
            kind = "err"
        self.lbl_state_pill.setStyleSheet(status_pill_style(kind))

        can_start = state_str in (TestState.IDLE.value, TestState.COMPLETED.value)
        is_running = state_str == TestState.RUNNING.value
        is_paused = state_str == TestState.PAUSED.value
        can_stop = state_str in (TestState.RUNNING.value, TestState.PAUSING.value, TestState.PAUSED.value)
        can_clear = state_str in (TestState.FAULT.value, TestState.ESTOP.value)

        self.btn_start.setEnabled(can_start)
        self.btn_pause.setEnabled(is_running)
        self.btn_resume.setEnabled(is_paused)
        self.btn_stop.setEnabled(can_stop)
        self.btn_clear_fault.setEnabled(can_clear)
        self._sync_fault_injector_enabled()

    def update_snapshot(self, snap: SystemSnapshot) -> None:
        tp = self.app_mgr.active_test
        csv_p = self.app_mgr.test_engine.current_csv_path
        if csv_p is not None:
            self._last_csv_path = str(csv_p)
        csv_name = csv_p.name if csv_p is not None else "Not recording"
        self.lbl_exec_summary.setText(
            f"Profile: {tp.display_name} ({tp.operation_mode}) | Phase: {snap.active_phase} | "
            f"Elapsed: {snap.elapsed_test_s:.1f} s | Log: {csv_name}"
        )

        # BMS
        self.lbl_bms_stack.setText(_fmt(snap.stack_voltage_v, 3, " V"))
        self.lbl_bms_pack.setText(_fmt(snap.pack_voltage_v, 3, " V"))
        self.lbl_bms_curr.setText(_fmt(snap.pack_current_a, 3, " A"))
        self.lbl_bms_pwr.setText(
            f"{snap.pack_power_w:.2f} W (Host-Derived)" if snap.pack_power_w is not None else "---"
        )
        self.lbl_bms_cells.setText(
            f"{_fmt(snap.min_cell_voltage_v, 4)} / {_fmt(snap.max_cell_voltage_v, 4)} / "
            f"{_fmt(snap.cell_delta_v, 4, ' V')}"
        )
        self.lbl_bms_temp.setText(
            f"{_fmt(snap.max_temp_c, 1, ' °C')} (IC: {_fmt(snap.internal_temp_c, 1, ' °C')})"
        )
        self.lbl_bms_fets.setText(
            f"EN={snap.fet_en} CHG={snap.chg_fet_on} DSG={snap.dsg_fet_on} "
            f"PCHG={snap.pchg_fet_on} PDSG={snap.pdsg_fet_on}"
        )
        self.lbl_bms_bal.setText(
            ", ".join(f"C{c}" for c in snap.balancing_cells) if snap.balancing_cells else "None"
        )
        faults = list(snap.bms_safety_faults) + list(snap.bms_pf_faults)
        self.lbl_bms_faults.setText(", ".join(faults) if faults else (
            f"Alerts: {', '.join(snap.bms_safety_alerts)}" if snap.bms_safety_alerts else "Clear"
        ))
        self.lbl_bms_faults.setStyleSheet("color: #fca5a5; font-weight: 700;" if faults else "color: #4ade80;")

        # Charger
        self.lbl_chg_conn.setText(f"{snap.charger_connection} ({_fmt(snap.charger_data_age_s, 1, ' s')})")
        self.lbl_chg_out.setText(
            f"{'ON' if snap.charger_output_enabled else 'OFF'} | {snap.charger_mode or '---'}"
        )
        self.lbl_chg_meas.setText(
            f"{_fmt(snap.charger_voltage_v, 3, 'V')} / {_fmt(snap.charger_current_a, 3, 'A')} / {_fmt(snap.charger_power_w, 2, 'W')}"
        )
        self.lbl_chg_set.setText(
            f"{_fmt(snap.charger_set_voltage_v, 3, 'V')} / {_fmt(snap.charger_set_current_a, 3, 'A')}"
        )
        self.lbl_chg_prot.setText(
            f"OVP={_fmt(snap.charger_ovp_v, 2, 'V')} OCP={_fmt(snap.charger_ocp_a, 2, 'A')}"
        )
        self.lbl_chg_fault.setText(snap.charger_fault_summary or ("FAULT" if snap.charger_fault_active else "Clear"))
        self.lbl_chg_fault.setStyleSheet("color: #fca5a5;" if snap.charger_fault_active else "color: #4ade80;")

        # Load
        self.lbl_load_conn.setText(f"{snap.load_connection} ({_fmt(snap.load_data_age_s, 1, ' s')})")
        self.lbl_load_in.setText(
            f"{'ON' if snap.load_input_enabled else 'OFF'} | {snap.load_mode or '---'}"
        )
        self.lbl_load_meas.setText(
            f"{_fmt(snap.load_voltage_v, 3, 'V')} / {_fmt(snap.load_current_a, 3, 'A')} / "
            f"{_fmt(snap.load_power_w, 2, 'W')} / {_fmt(snap.load_resistance_ohm, 2, 'Ω')}"
        )
        self.lbl_load_set.setText(_fmt(snap.load_setpoint, 3))
        self.lbl_load_prot.setText(
            f"{_fmt(snap.load_ovp_v, 1, 'V')} / {_fmt(snap.load_ocp_a, 1, 'A')} / "
            f"{_fmt(snap.load_opp_w, 1, 'W')} / UVP={_fmt(snap.load_uvp_v, 2, 'V')}"
        )
        self.lbl_load_therm.setText(
            f"{_fmt(snap.load_mos_temp_c, 1, '°C')} / {_fmt(snap.load_ntc_temp_c, 1, '°C')} / "
            f"{snap.load_fan_rpm if snap.load_fan_rpm is not None else '---'} RPM"
        )
        self.lbl_load_fault.setText(snap.load_fault_summary or ("FAULT" if snap.load_fault_active else "Clear"))
        self.lbl_load_fault.setStyleSheet("color: #fca5a5;" if snap.load_fault_active else "color: #4ade80;")

        # Controller, Shield & Estimators
        c_str = snap.controller_name or "---"
        if snap.controller_version:
            c_str += f" v{snap.controller_version}"
        if snap.controller_exec_time_ms is not None:
            c_str += f" ({snap.controller_exec_time_ms:.2f} ms)"
        self.lbl_ctrl_name.setText(c_str)
        self.lbl_ctrl_req.setText(
            f"{snap.requested_mode or '---'} V={_fmt(snap.requested_voltage_v, 3)} I={_fmt(snap.requested_current_a, 3)} P={_fmt(snap.requested_power_w, 1)}"
        )
        self.lbl_ctrl_app.setText(
            f"V={_fmt(snap.applied_voltage_v, 3)} I={_fmt(snap.applied_current_a, 3)} P={_fmt(snap.applied_power_w, 1)}"
        )
        if snap.safety_modified:
            self.lbl_shield_stat.setText(f"INTERVENED: {snap.safety_intervention_reason}")
            self.lbl_shield_stat.setStyleSheet("color: #fbbf24; font-weight: 700;")
        else:
            self.lbl_shield_stat.setText("CLEAN (Unmodified)")
            self.lbl_shield_stat.setStyleSheet("color: #4ade80; font-weight: 700;")

        self.lbl_ah_wh.setText(
            f"{snap.accumulated_charge_ah:.4f} Ah / {snap.accumulated_energy_wh:.3f} Wh"
        )
        self.lbl_soc_est.setText(
            f"CC:{_fmt(snap.soc_coulomb_pct, 1, '%')} OCV:{_fmt(snap.soc_ocv_pct, 1, '%')} "
            f"EKF:{_fmt(snap.soc_ekf_pct, 1, '%')} UKF:{_fmt(snap.soc_ukf_pct, 1, '%')} "
            f"ML:{_fmt(snap.soc_ml_pct, 1, '%')}"
        )
        self.lbl_soh_conf.setText(
            f"SOH: {_fmt(snap.soh_pct, 1, '%')} | Conf: {_fmt(snap.estimator_confidence, 2)} | {snap.estimator_model_version}"
        )

    def reload_event_history(self) -> None:
        self.tbl_events.setRowCount(0)
        for evt in self.app_mgr.events.get_events(limit=250):
            self.append_event(evt)

    def append_event(self, evt: object) -> None:
        if not isinstance(evt, SystemEvent):
            return
        row = self.tbl_events.rowCount()
        if row >= 300:
            self.tbl_events.removeRow(0)
            row = self.tbl_events.rowCount()
        self.tbl_events.insertRow(row)

        sev = evt.severity.value
        color_map = {
            "INFO": "#cbd5e1",
            "WARNING": "#fbbf24",
            "SAFETY": "#38bdf8",
            "FAULT": "#f87171",
            "CRITICAL": "#ef4444",
        }
        fg = QColor(color_map.get(sev, "#cbd5e1"))
        vals = (evt.timestamp_utc, sev, evt.category, evt.source, evt.message)
        for col, text in enumerate(vals):
            item = QTableWidgetItem(str(text))
            item.setForeground(fg)
            self.tbl_events.setItem(row, col, item)
        self.tbl_events.scrollToBottom()
