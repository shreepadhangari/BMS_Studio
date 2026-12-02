"""Step 2 — Test Profile Setup, Operation Mode Selection & 12-Point Pre-Test Checklist."""

from __future__ import annotations

import json
from dataclasses import replace
from pathlib import Path
from typing import Dict, List

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDoubleSpinBox,
    QFileDialog,
    QFormLayout,
    QGridLayout,
    QGroupBox,
    QHBoxLayout,
    QHeaderView,
    QInputDialog,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QScrollArea,
    QSpinBox,
    QSplitter,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from bms_studio.core.application_manager import ApplicationManager
from bms_studio.core.profile_manager import TestProfile
from bms_studio.core.test_engine import PreTestChecklistResult
from bms_studio.ui.theme import status_pill_style

_OPERATION_MODES: List[tuple[str, str]] = [
    ("CC_CHARGE", "CC Charge (Charger CC)"),
    ("CCCV_CHARGE", "CC-CV Charge (Charger CC + CV Taper)"),
    ("MULTI_STAGE_CHARGE", "Multi-Stage Charge (Stepped CC-CV)"),
    ("RL_CHARGE", "AI / Plugin Charge Controller"),
    ("CC_DISCHARGE", "CC Discharge (Electronic Load CC)"),
    ("CV_DISCHARGE", "CV Discharge (Electronic Load CV)"),
    ("CP_DISCHARGE", "CP Discharge (Electronic Load CP)"),
    ("CHARGE_REST_DISCHARGE", "Charge -> Rest -> Discharge"),
    ("CHARGE_REST_DISCHARGE_REST", "Charge -> Rest -> Discharge -> Rest"),
    ("CYCLE_TEST", "Multi-Cycle Charge / Discharge"),
]

_DEFAULT_CONTROLLER_FOR_MODE: Dict[str, str] = {
    "CC_CHARGE": "cc_charger",
    "CCCV_CHARGE": "cccv_charger",
    "MULTI_STAGE_CHARGE": "multistage_charger",
    "RL_CHARGE": "cccv_charger",
    "CC_DISCHARGE": "cc_discharge",
    "CV_DISCHARGE": "cv_discharge",
    "CP_DISCHARGE": "cp_discharge",
    "CHARGE_REST_DISCHARGE": "cccv_charger",
    "CHARGE_REST_DISCHARGE_REST": "cccv_charger",
    "CYCLE_TEST": "cccv_charger",
}


class TestSetupPage(QWidget):
    """Step 2 page for configuring test execution profiles and verifying pre-test readiness."""

    checklist_ready_changed = Signal(bool)
    proceed_to_execution_requested = Signal()

    def __init__(self, app_mgr: ApplicationManager, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.app_mgr = app_mgr
        self._loading_ui = False
        self._estimator_checks: Dict[str, QCheckBox] = {}
        self._last_checklist: PreTestChecklistResult | None = None

        root = QVBoxLayout(self)
        root.setContentsMargins(16, 14, 16, 14)
        root.setSpacing(10)

        # Header & Profile toolbar
        hdr = QHBoxLayout()
        title = QLabel("STEP 2 — Test Profile Setup & Pre-Test Readiness Gate")
        title.setObjectName("PageTitle")
        hdr.addWidget(title)
        hdr.addStretch(1)

        hdr.addWidget(QLabel("Test Profile:"))
        self.cmb_test_profile = QComboBox()
        self.cmb_test_profile.addItems(self.app_mgr.profiles.list_test_profiles())
        self.cmb_test_profile.setCurrentText(self.app_mgr.active_test.name)
        self.cmb_test_profile.currentTextChanged.connect(self._on_profile_selected)
        hdr.addWidget(self.cmb_test_profile)

        self.btn_save_profile = QPushButton("Save Test Profile")
        self.btn_save_profile.clicked.connect(self._save_test_profile)
        hdr.addWidget(self.btn_save_profile)

        self.btn_apply_profile = QPushButton("Apply Test Setup")
        self.btn_apply_profile.setObjectName("PrimaryButton")
        self.btn_apply_profile.clicked.connect(self.apply_profile_to_engine)
        hdr.addWidget(self.btn_apply_profile)
        root.addLayout(hdr)

        splitter = QSplitter(Qt.Orientation.Horizontal)
        root.addWidget(splitter, 1)

        # Left column: Scrollable parameter editor
        left_scroll = QScrollArea()
        left_scroll.setWidgetResizable(True)
        left_container = QWidget()
        left_layout = QVBoxLayout(left_container)
        left_layout.setContentsMargins(4, 4, 8, 4)
        left_layout.setSpacing(10)

        # 1. Mode & Controller Group
        grp_mode = QGroupBox("Test Operation Mode & Control Policy")
        f_mode = QFormLayout(grp_mode)

        self.cmb_op_mode = QComboBox()
        for code, label in _OPERATION_MODES:
            self.cmb_op_mode.addItem(label, code)
        self.cmb_op_mode.currentIndexChanged.connect(self._on_mode_changed)
        f_mode.addRow("Operation Mode:", self.cmb_op_mode)

        self.lbl_cap_note = QLabel(
            "Capability note: Electronic Load DL24P supports CC, CV, and CP execution modes "
            "(CR supported manually in HAL; Dynamic/Pulse modes are NOT hardware-supported)."
        )
        self.lbl_cap_note.setWordWrap(True)
        self.lbl_cap_note.setStyleSheet("color: #94a3b8; font-size: 11px;")
        f_mode.addRow("", self.lbl_cap_note)

        self.cmb_controller = QComboBox()
        self.refresh_controller_choices()
        self.cmb_controller.currentIndexChanged.connect(self._on_any_param_edited)
        f_mode.addRow("Controller:", self.cmb_controller)

        self.chk_shadow_mode = QCheckBox(
            "Shadow / Dry-Run AI Comparison Mode (observes controller proposals without energizing)"
        )
        self.chk_shadow_mode.toggled.connect(self._on_any_param_edited)
        f_mode.addRow("", self.chk_shadow_mode)

        left_layout.addWidget(grp_mode)

        # 2. Electrical & Termination Parameters
        grp_params = QGroupBox("Electrical Setpoints, Cutoffs & Timing")
        g_params = QGridLayout(grp_params)

        def make_spin(mn: float, mx: float, step: float, dec: int, suffix: str) -> QDoubleSpinBox:
            sb = QDoubleSpinBox()
            sb.setRange(mn, mx)
            sb.setSingleStep(step)
            sb.setDecimals(dec)
            sb.setSuffix(suffix)
            sb.valueChanged.connect(self._on_any_param_edited)
            return sb

        self.sp_target_v = make_spin(0.5, 65.0, 0.1, 3, " V")
        self.sp_target_i = make_spin(0.05, 25.0, 0.1, 3, " A")
        self.sp_target_p = make_spin(0.0, 200.0, 1.0, 1, " W")
        self.sp_term_i = make_spin(0.01, 10.0, 0.05, 3, " A")
        self.sp_cutoff_v = make_spin(1.0, 65.0, 0.1, 3, " V")
        self.sp_min_cell_v = make_spin(1.5, 4.5, 0.02, 3, " V")
        self.sp_max_cell_v = make_spin(2.5, 4.5, 0.02, 3, " V")
        self.sp_max_dur_s = make_spin(10.0, 86400.0, 60.0, 0, " s")
        self.sp_rest_dur_s = make_spin(0.0, 36000.0, 10.0, 0, " s")
        self.sp_sampling_s = make_spin(0.2, 10.0, 0.1, 2, " s")

        self.sp_cycles = QSpinBox()
        self.sp_cycles.setRange(1, 500)
        self.sp_cycles.valueChanged.connect(self._on_any_param_edited)

        fields = [
            ("Target Charge / CV Voltage:", self.sp_target_v, "Target / Initial Current:", self.sp_target_i),
            ("Target Constant Power (CP):", self.sp_target_p, "CV Taper Termination Current:", self.sp_term_i),
            ("Pack Cutoff Voltage:", self.sp_cutoff_v, "Min Cell Cutoff Voltage:", self.sp_min_cell_v),
            ("Max Cell Cutoff Voltage:", self.sp_max_cell_v, "Rest Phase Duration:", self.sp_rest_dur_s),
            ("Max Phase Duration:", self.sp_max_dur_s, "Cycle Count (Cycle Mode):", self.sp_cycles),
        ]
        for row_idx, (l1, w1, l2, w2) in enumerate(fields):
            g_params.addWidget(QLabel(l1), row_idx, 0)
            g_params.addWidget(w1, row_idx, 1)
            g_params.addWidget(QLabel(l2), row_idx, 2)
            g_params.addWidget(w2, row_idx, 3)

        g_params.addWidget(QLabel("Telemetry Sampling Interval:"), 5, 0)
        g_params.addWidget(self.sp_sampling_s, 5, 1)

        out_row = QHBoxLayout()
        self.ed_output_dir = QLineEdit()
        self.ed_output_dir.setPlaceholderText("Default XDG tests directory")
        self.ed_output_dir.textChanged.connect(self._on_any_param_edited)
        btn_browse = QPushButton("Browse...")
        btn_browse.clicked.connect(self._browse_output_dir)
        out_row.addWidget(self.ed_output_dir, 1)
        out_row.addWidget(btn_browse)
        g_params.addWidget(QLabel("Data Output Directory:"), 6, 0)
        g_params.addLayout(out_row, 6, 1, 1, 3)

        left_layout.addWidget(grp_params)

        # 3. Multi-Stage Charging Steps
        self.grp_multistage = QGroupBox("Multi-Stage Charge Stages (used in MULTI_STAGE_CHARGE)")
        ms_lay = QVBoxLayout(self.grp_multistage)
        self.ed_multistage_json = QLineEdit()
        self.ed_multistage_json.setPlaceholderText(
            '[{"current_a": 2.5, "until_voltage_v": 16.0}, {"current_a": 1.2, "until_voltage_v": 16.8}]'
        )
        self.ed_multistage_json.textChanged.connect(self._on_any_param_edited)
        ms_lay.addWidget(self.ed_multistage_json)
        left_layout.addWidget(self.grp_multistage)

        # 4. State Estimators Selection
        grp_est = QGroupBox("Active SOC / SOH Estimators (Isolated Multi-Estimator Evaluation)")
        self.est_grid = QGridLayout(grp_est)
        self.refresh_estimator_choices()
        left_layout.addWidget(grp_est)

        left_layout.addStretch(1)
        left_scroll.setWidget(left_container)
        splitter.addWidget(left_scroll)

        # Right column: Live 12-item Pre-Test Readiness Checklist
        right_panel = QGroupBox("Pre-Test Readiness Gate (All 12 Checks Must Pass Before Start)")
        right_lay = QVBoxLayout(right_panel)

        gate_hdr = QHBoxLayout()
        self.lbl_gate_badge = QLabel("NOT CHECKED")
        self.lbl_gate_badge.setStyleSheet(status_pill_style("idle"))
        gate_hdr.addWidget(self.lbl_gate_badge)
        gate_hdr.addStretch(1)

        self.btn_refresh_checks = QPushButton("Re-Evaluate Checklist")
        self.btn_refresh_checks.clicked.connect(self.refresh_checklist)
        gate_hdr.addWidget(self.btn_refresh_checks)
        right_lay.addLayout(gate_hdr)

        self.tbl_checks = QTableWidget(0, 3)
        self.tbl_checks.setHorizontalHeaderLabels(["Check Item", "Status", "Live Evaluation Detail"])
        self.tbl_checks.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        self.tbl_checks.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        self.tbl_checks.horizontalHeader().setSectionResizeMode(2, QHeaderView.ResizeMode.Stretch)
        self.tbl_checks.verticalHeader().setVisible(False)
        self.tbl_checks.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.tbl_checks.setAlternatingRowColors(True)
        right_lay.addWidget(self.tbl_checks, 1)

        self.lbl_blocking_summary = QLabel("")
        self.lbl_blocking_summary.setWordWrap(True)
        self.lbl_blocking_summary.setStyleSheet("color: #fca5a5; font-size: 12px;")
        right_lay.addWidget(self.lbl_blocking_summary)

        nav_row = QHBoxLayout()
        nav_row.addStretch(1)
        self.btn_goto_exec = QPushButton("Proceed to Step 3: Live Test Execution ->")
        self.btn_goto_exec.setObjectName("SuccessButton")
        self.btn_goto_exec.setEnabled(False)
        self.btn_goto_exec.clicked.connect(self._on_proceed_clicked)
        nav_row.addWidget(self.btn_goto_exec)
        right_lay.addLayout(nav_row)

        splitter.addWidget(right_panel)
        splitter.setStretchFactor(0, 3)
        splitter.setStretchFactor(1, 2)

        self.load_profile_into_form(self.app_mgr.active_test)
        self.refresh_checklist()

    def refresh_controller_choices(self) -> None:
        current = self.cmb_controller.currentText()
        self.cmb_controller.blockSignals(True)
        self.cmb_controller.clear()
        for name in self.app_mgr.controllers.list_names():
            self.cmb_controller.addItem(name)
        if current and self.cmb_controller.findText(current) >= 0:
            self.cmb_controller.setCurrentText(current)
        self.cmb_controller.blockSignals(False)

    def refresh_estimator_choices(self) -> None:
        while self.est_grid.count():
            item = self.est_grid.takeAt(0)
            if item.widget():
                item.widget().deleteLater()
        self._estimator_checks.clear()
        names = self.app_mgr.estimators.list_names()
        active_set = set(self.app_mgr.active_test.enabled_estimators)
        for idx, name in enumerate(names):
            cb = QCheckBox(name)
            cb.setChecked(name in active_set)
            cb.toggled.connect(self._on_any_param_edited)
            self._estimator_checks[name] = cb
            self.est_grid.addWidget(cb, idx // 2, idx % 2)

    def _on_profile_selected(self, name: str) -> None:
        if self._loading_ui or not name:
            return
        try:
            tp = self.app_mgr.profiles.load_test_profile(name)
            self.load_profile_into_form(tp)
            self.apply_profile_to_engine()
        except Exception as exc:
            QMessageBox.warning(self, "Profile Load Error", str(exc))

    def load_profile_into_form(self, tp: TestProfile) -> None:
        self._loading_ui = True
        try:
            idx = self.cmb_op_mode.findData(tp.operation_mode)
            self.cmb_op_mode.setCurrentIndex(idx if idx >= 0 else 0)
            self.refresh_controller_choices()
            if self.cmb_controller.findText(tp.controller_name) >= 0:
                self.cmb_controller.setCurrentText(tp.controller_name)
            self.chk_shadow_mode.setChecked(bool(tp.shadow_mode))
            self.sp_target_v.setValue(float(tp.target_voltage_v))
            self.sp_target_i.setValue(float(tp.target_current_a))
            self.sp_target_p.setValue(float(tp.target_power_w))
            self.sp_term_i.setValue(float(tp.termination_current_a))
            self.sp_cutoff_v.setValue(float(tp.cutoff_voltage_v))
            self.sp_min_cell_v.setValue(float(tp.min_cell_cutoff_v))
            self.sp_max_cell_v.setValue(float(tp.max_cell_cutoff_v))
            self.sp_max_dur_s.setValue(float(tp.max_duration_s))
            self.sp_rest_dur_s.setValue(float(tp.rest_duration_s))
            self.sp_cycles.setValue(int(tp.cycle_count))
            self.sp_sampling_s.setValue(float(tp.sampling_interval_s))
            self.ed_output_dir.setText(tp.output_dir or "")
            self.ed_multistage_json.setText(json.dumps(tp.multi_stage_steps or []))
            enabled = set(tp.enabled_estimators)
            for name, cb in self._estimator_checks.items():
                cb.setChecked(name in enabled)
            self._update_mode_dependent_widgets()
        finally:
            self._loading_ui = False

    def build_profile_from_form(self) -> TestProfile:
        op_mode = str(self.cmb_op_mode.currentData() or "CCCV_CHARGE")
        ctrl_name = self.cmb_controller.currentText() or _DEFAULT_CONTROLLER_FOR_MODE.get(op_mode, "cccv_charger")
        estimators = [n for n, cb in self._estimator_checks.items() if cb.isChecked()]
        if not estimators:
            estimators = ["coulomb_counting"]

        steps_raw = self.ed_multistage_json.text().strip()
        steps: List[Dict[str, float]] = []
        if steps_raw:
            try:
                parsed = json.loads(steps_raw)
                if isinstance(parsed, list):
                    steps = [dict(x) for x in parsed if isinstance(x, dict)]
            except Exception:
                steps = list(self.app_mgr.active_test.multi_stage_steps)

        base = self.app_mgr.active_test
        return replace(
            base,
            battery_profile=self.app_mgr.active_battery.name,
            operation_mode=op_mode,
            target_voltage_v=self.sp_target_v.value(),
            target_current_a=self.sp_target_i.value(),
            target_power_w=self.sp_target_p.value(),
            termination_current_a=self.sp_term_i.value(),
            cutoff_voltage_v=self.sp_cutoff_v.value(),
            min_cell_cutoff_v=self.sp_min_cell_v.value(),
            max_cell_cutoff_v=self.sp_max_cell_v.value(),
            max_duration_s=self.sp_max_dur_s.value(),
            rest_duration_s=self.sp_rest_dur_s.value(),
            cycle_count=self.sp_cycles.value(),
            sampling_interval_s=self.sp_sampling_s.value(),
            output_dir=self.ed_output_dir.text().strip(),
            controller_name=ctrl_name,
            enabled_estimators=estimators,
            shadow_mode=self.chk_shadow_mode.isChecked(),
            multi_stage_steps=steps,
        )

    def _on_mode_changed(self) -> None:
        if self._loading_ui:
            return
        op_mode = str(self.cmb_op_mode.currentData() or "CCCV_CHARGE")
        default_ctrl = _DEFAULT_CONTROLLER_FOR_MODE.get(op_mode)
        if default_ctrl and self.cmb_controller.findText(default_ctrl) >= 0:
            self.cmb_controller.blockSignals(True)
            self.cmb_controller.setCurrentText(default_ctrl)
            self.cmb_controller.blockSignals(False)
        self._update_mode_dependent_widgets()
        self.apply_profile_to_engine()

    def _update_mode_dependent_widgets(self) -> None:
        op_mode = str(self.cmb_op_mode.currentData() or "")
        is_cp = op_mode == "CP_DISCHARGE"
        is_ms = op_mode == "MULTI_STAGE_CHARGE"
        is_cycle = op_mode in ("CHARGE_REST_DISCHARGE", "CHARGE_REST_DISCHARGE_REST", "CYCLE_TEST")
        self.sp_target_p.setEnabled(is_cp)
        self.grp_multistage.setVisible(is_ms)
        self.sp_rest_dur_s.setEnabled(is_cycle)
        self.sp_cycles.setEnabled(op_mode == "CYCLE_TEST")

    def _on_any_param_edited(self) -> None:
        if self._loading_ui:
            return
        self.apply_profile_to_engine()

    def _browse_output_dir(self) -> None:
        start_dir = self.ed_output_dir.text().strip() or str(self.app_mgr.user_dirs["tests_dir"])
        chosen = QFileDialog.getExistingDirectory(self, "Select Test Log Directory", start_dir)
        if chosen:
            self.ed_output_dir.setText(chosen)

    def _save_test_profile(self) -> None:
        prof = self.build_profile_from_form()
        name, ok = QInputDialog.getText(
            self,
            "Save Test Profile",
            "Profile identifier (letters/numbers/underscore):",
            text=prof.name,
        )
        if not ok or not name.strip():
            return
        clean = "".join(ch if ch.isalnum() or ch in ("_", "-") else "_" for ch in name.strip())
        saved_prof = replace(prof, name=clean, display_name=clean.replace("_", " ").title())
        path = self.app_mgr.profiles.save_test_profile(saved_prof)
        self.app_mgr.update_profiles(test_profile=saved_prof)
        self.cmb_test_profile.blockSignals(True)
        self.cmb_test_profile.clear()
        self.cmb_test_profile.addItems(self.app_mgr.profiles.list_test_profiles())
        self.cmb_test_profile.setCurrentText(clean)
        self.cmb_test_profile.blockSignals(False)
        self.refresh_checklist()
        QMessageBox.information(self, "Profile Saved", f"Saved test profile to {Path(path).name}.")

    def apply_profile_to_engine(self) -> None:
        prof = self.build_profile_from_form()
        self.app_mgr.update_profiles(test_profile=prof)
        self.refresh_checklist()

    def refresh_checklist(self) -> PreTestChecklistResult:
        res = self.app_mgr.test_engine.evaluate_pretest_checklist(
            self.app_mgr.active_battery,
            self.app_mgr.active_protection,
            self.app_mgr.active_test,
        )
        self._last_checklist = res
        self.tbl_checks.setRowCount(len(res.checks))
        for row, item in enumerate(res.checks):
            it_name = QTableWidgetItem(item.name)
            it_stat = QTableWidgetItem("PASS" if item.passed else "BLOCKED")
            it_stat.setForeground(QColor("#4ade80" if item.passed else "#fca5a5"))
            it_det = QTableWidgetItem(item.detail)
            self.tbl_checks.setItem(row, 0, it_name)
            self.tbl_checks.setItem(row, 1, it_stat)
            self.tbl_checks.setItem(row, 2, it_det)

        if res.ready:
            self.lbl_gate_badge.setText(f"READY ({len(res.checks)}/{len(res.checks)} PASSED)")
            self.lbl_gate_badge.setStyleSheet(status_pill_style("ok"))
            self.lbl_blocking_summary.setText("All hardware, safety, battery, and storage readiness gates satisfied.")
            self.lbl_blocking_summary.setStyleSheet("color: #86efac; font-size: 12px;")
        else:
            passed_cnt = sum(1 for c in res.checks if c.passed)
            self.lbl_gate_badge.setText(f"BLOCKED ({passed_cnt}/{len(res.checks)})")
            self.lbl_gate_badge.setStyleSheet(status_pill_style("err"))
            self.lbl_blocking_summary.setText("Blocking reasons: " + " | ".join(res.blocking_reasons[:4]))
            self.lbl_blocking_summary.setStyleSheet("color: #fca5a5; font-size: 12px;")

        self.btn_goto_exec.setEnabled(res.ready)
        self.checklist_ready_changed.emit(res.ready)
        return res

    def _on_proceed_clicked(self) -> None:
        self.apply_profile_to_engine()
        self.proceed_to_execution_requested.emit()
