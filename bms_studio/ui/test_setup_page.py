"""Step 2 — Task-Focused Test Profile Setup, Summary Panel, and 12-Point Readiness Gate."""

from __future__ import annotations

import json
from dataclasses import replace
from pathlib import Path
from typing import Dict, List, Optional

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QFileDialog,
    QFormLayout,
    QGridLayout,
    QGroupBox,
    QHBoxLayout,
    QInputDialog,
    QLabel,
    QLineEdit,
    QMessageBox,
    QScrollArea,
    QSplitter,
    QTableWidget,
    QVBoxLayout,
    QWidget,
)

from bms_studio.core.application_manager import ApplicationManager
from bms_studio.core.profile_manager import TestProfile
from bms_studio.core.test_engine import PreTestChecklistResult
from bms_studio.ui.components import (
    PageHeader,
    StatusBadge,
    configure_table,
    make_button,
    make_double_spin,
    make_int_spin,
    make_text_item,
)
from bms_studio.ui.themes import apply_table_item_tone, apply_tone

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
    """Step 2 page adapting shown parameters to the selected battery experiment mode."""

    checklist_ready_changed = Signal(bool)
    proceed_to_execution_requested = Signal()

    def __init__(self, app_mgr: ApplicationManager, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self.app_mgr = app_mgr
        self._loading_ui = False
        self._estimator_checks: Dict[str, QCheckBox] = {}
        self._last_checklist: Optional[PreTestChecklistResult] = None

        root = QVBoxLayout(self)
        root.setContentsMargins(16, 12, 16, 12)
        root.setSpacing(10)

        # Header & Profile bar
        header = PageHeader(
            "Test Configuration",
            "Select operating mode, active setpoints, logging interval, and verify pre-test safety checks.",
        )
        header.actions_layout.addWidget(QLabel("Test Profile:"))
        self.cmb_test_profile = QComboBox()
        self.cmb_test_profile.addItems(self.app_mgr.profiles.list_test_profiles())
        self.cmb_test_profile.setCurrentText(self.app_mgr.active_test.name)
        self.cmb_test_profile.currentTextChanged.connect(self._on_profile_selected)
        header.add_action(self.cmb_test_profile)

        self.btn_save_profile = make_button("Save Profile", icon_name="save")
        self.btn_save_profile.clicked.connect(self._save_test_profile)
        header.add_action(self.btn_save_profile)

        self.btn_apply_profile = make_button("Apply Setup", variant="primary", icon_name="check")
        self.btn_apply_profile.clicked.connect(self.apply_profile_to_engine)
        header.add_action(self.btn_apply_profile)
        root.addWidget(header)

        splitter = QSplitter(Qt.Orientation.Horizontal)
        root.addWidget(splitter, 1)

        # Left column: Mode-adaptive Configuration Editor
        left_scroll = QScrollArea()
        left_scroll.setFrameShape(QScrollArea.Shape.NoFrame)
        left_scroll.setWidgetResizable(True)
        left_container = QWidget()
        left_layout = QVBoxLayout(left_container)
        left_layout.setContentsMargins(2, 2, 8, 2)
        left_layout.setSpacing(10)

        # 1. Mode & Controller Group
        grp_mode = QGroupBox("1. Operating Mode and Controller")
        f_mode = QFormLayout(grp_mode)
        self.cmb_op_mode = QComboBox()
        self.cmb_op_mode.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self.cmb_op_mode.setMinimumContentsLength(22)
        for code, label in _OPERATION_MODES:
            self.cmb_op_mode.addItem(label, code)
        self.cmb_op_mode.currentIndexChanged.connect(self._on_mode_changed)
        f_mode.addRow("Operation Mode:", self.cmb_op_mode)

        lbl_cap = QLabel(
            "DL24P supports CC, CV, and CP discharge (dynamic/pulse waveforms unsupported)."
        )
        lbl_cap.setWordWrap(True)
        lbl_cap.setObjectName("Caption")
        f_mode.addRow("", lbl_cap)

        self.cmb_controller = QComboBox()
        self.cmb_controller.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self.cmb_controller.setMinimumContentsLength(18)
        self.refresh_controller_choices()
        self.cmb_controller.currentIndexChanged.connect(self._on_any_param_edited)
        f_mode.addRow("Control Policy:", self.cmb_controller)

        self.chk_shadow_mode = QCheckBox("Shadow Dry-Run Mode (log commands only)")
        self.chk_shadow_mode.setToolTip("Compute and record controller/SafetyShield outputs without energizing hardware")
        self.chk_shadow_mode.toggled.connect(self._on_any_param_edited)
        f_mode.addRow("", self.chk_shadow_mode)
        left_layout.addWidget(grp_mode)

        # 2. Mode-Filtered Electrical Setpoints & Termination Conditions
        grp_elec = QGroupBox("2. Electrical Setpoints and Termination Criteria")
        self.f_elec = QFormLayout(grp_elec)

        self.sp_target_v = make_double_spin(0.5, 65.0, decimals=3, step=0.1, suffix=" V")
        self.sp_target_i = make_double_spin(0.05, 25.0, decimals=3, step=0.1, suffix=" A")
        self.sp_target_p = make_double_spin(0.0, 200.0, decimals=1, step=1.0, suffix=" W")
        self.sp_term_i = make_double_spin(0.01, 10.0, decimals=3, step=0.05, suffix=" A")
        self.sp_cutoff_v = make_double_spin(1.0, 65.0, decimals=3, step=0.1, suffix=" V")
        self.sp_min_cell_v = make_double_spin(1.5, 4.5, decimals=3, step=0.02, suffix=" V")
        self.sp_max_cell_v = make_double_spin(2.5, 4.5, decimals=3, step=0.02, suffix=" V")
        self.sp_rest_dur_s = make_double_spin(0.0, 36000.0, decimals=0, step=10.0, suffix=" s")
        self.sp_max_dur_s = make_double_spin(10.0, 86400.0, decimals=0, step=60.0, suffix=" s")
        self.sp_cycles = make_int_spin(1, 500, value=1)

        for sp in (
            self.sp_target_v,
            self.sp_target_i,
            self.sp_target_p,
            self.sp_term_i,
            self.sp_cutoff_v,
            self.sp_min_cell_v,
            self.sp_max_cell_v,
            self.sp_rest_dur_s,
            self.sp_max_dur_s,
            self.sp_cycles,
        ):
            sp.valueChanged.connect(self._on_any_param_edited)

        self.f_elec.addRow("Target Charge / CV Voltage:", self.sp_target_v)
        self.f_elec.addRow("Target Charge / Load Current:", self.sp_target_i)
        self.f_elec.addRow("Target Constant Power (CP):", self.sp_target_p)
        self.f_elec.addRow("CV Taper Termination Current:", self.sp_term_i)
        self.f_elec.addRow("Max Cell Cutoff Voltage:", self.sp_max_cell_v)
        self.f_elec.addRow("Pack Discharge Cutoff Voltage:", self.sp_cutoff_v)
        self.f_elec.addRow("Min Cell Discharge Cutoff:", self.sp_min_cell_v)
        self.f_elec.addRow("Rest Phase Duration:", self.sp_rest_dur_s)
        self.f_elec.addRow("Maximum Phase Duration:", self.sp_max_dur_s)
        self.f_elec.addRow("Cycle Count:", self.sp_cycles)

        self.ed_multistage_json = QLineEdit()
        self.ed_multistage_json.setPlaceholderText(
            '[{"current_a": 2.5, "until_voltage_v": 16.0}, {"current_a": 1.2, "until_voltage_v": 16.8}]'
        )
        self.ed_multistage_json.textChanged.connect(self._on_any_param_edited)
        self.f_elec.addRow("Multi-Stage Steps (JSON):", self.ed_multistage_json)
        left_layout.addWidget(grp_elec)

        # 3. Sampling, Storage & Estimators
        grp_acq = QGroupBox("3. Acquisition, Logging, and State Estimators")
        f_acq = QFormLayout(grp_acq)
        self.sp_sampling_s = make_double_spin(0.2, 10.0, decimals=2, step=0.1, suffix=" s")
        self.sp_sampling_s.valueChanged.connect(self._on_any_param_edited)
        f_acq.addRow("Sampling Interval:", self.sp_sampling_s)

        out_row = QHBoxLayout()
        self.ed_output_dir = QLineEdit()
        self.ed_output_dir.setPlaceholderText("Default XDG tests directory")
        self.ed_output_dir.textChanged.connect(self._on_any_param_edited)
        btn_browse = make_button("Browse...")
        btn_browse.clicked.connect(self._browse_output_dir)
        out_row.addWidget(self.ed_output_dir, 1)
        out_row.addWidget(btn_browse)
        f_acq.addRow("Log Output Directory:", out_row)

        est_box = QWidget()
        self.est_grid = QGridLayout(est_box)
        self.est_grid.setContentsMargins(0, 2, 0, 2)
        self.refresh_estimator_choices()
        f_acq.addRow("Active Estimators:", est_box)
        left_layout.addWidget(grp_acq)

        left_layout.addStretch(1)
        left_scroll.setWidget(left_container)
        splitter.addWidget(left_scroll)

        # Right column: Concise Test Summary + 12-Point Readiness Checklist
        right_panel = QWidget()
        right_lay = QVBoxLayout(right_panel)
        right_lay.setContentsMargins(4, 2, 2, 2)
        right_lay.setSpacing(10)

        # Compact Summary Panel
        grp_sum = QGroupBox("Configured Experiment Summary")
        f_sum = QFormLayout(grp_sum)
        f_sum.setVerticalSpacing(4)
        self.lbl_sum_bat = QLabel("—")
        self.lbl_sum_mode = QLabel("—")
        self.lbl_sum_setpoint = QLabel("—")
        self.lbl_sum_limits = QLabel("—")
        self.lbl_sum_term = QLabel("—")
        self.lbl_sum_logging = QLabel("—")
        f_sum.addRow("Battery Profile:", self.lbl_sum_bat)
        f_sum.addRow("Mode / Policy:", self.lbl_sum_mode)
        f_sum.addRow("Target Setpoints:", self.lbl_sum_setpoint)
        f_sum.addRow("Active Limits:", self.lbl_sum_limits)
        f_sum.addRow("Termination:", self.lbl_sum_term)
        f_sum.addRow("Sampling / Dir:", self.lbl_sum_logging)
        right_lay.addWidget(grp_sum)

        # 12-item Readiness Checklist
        grp_gate = QGroupBox("Pre-Test Readiness Gate (12 Checks)")
        gate_lay = QVBoxLayout(grp_gate)

        gate_hdr = QHBoxLayout()
        self.gate_badge = StatusBadge("Checking...", "idle")
        gate_hdr.addWidget(self.gate_badge)
        gate_hdr.addStretch(1)

        self.btn_refresh_checks = make_button("Re-Evaluate", icon_name="refresh")
        self.btn_refresh_checks.clicked.connect(self.refresh_checklist)
        gate_hdr.addWidget(self.btn_refresh_checks)
        gate_lay.addLayout(gate_hdr)

        self.tbl_checks = QTableWidget(0, 3)
        self.tbl_checks.setHorizontalHeaderLabels(["Check Item", "Status", "Live Evaluation"])
        configure_table(self.tbl_checks, sortable=False, row_height=25)
        self.tbl_checks.setColumnWidth(0, 195)
        self.tbl_checks.setColumnWidth(1, 76)
        gate_lay.addWidget(self.tbl_checks, 1)

        self.lbl_blocking_summary = QLabel("")
        self.lbl_blocking_summary.setWordWrap(True)
        gate_lay.addWidget(self.lbl_blocking_summary)

        nav_row = QHBoxLayout()
        nav_row.addStretch(1)
        self.btn_goto_exec = make_button("Proceed to Execution", variant="success", icon_name="run")
        self.btn_goto_exec.setEnabled(False)
        self.btn_goto_exec.clicked.connect(self._on_proceed_clicked)
        nav_row.addWidget(self.btn_goto_exec)
        gate_lay.addLayout(nav_row)

        right_lay.addWidget(grp_gate, 1)
        left_scroll.setMinimumWidth(410)
        splitter.addWidget(right_panel)
        splitter.setStretchFactor(0, 1)
        splitter.setStretchFactor(1, 1)

        self.load_profile_into_form(self.app_mgr.active_test)
        self.refresh_checklist()

    @property
    def last_checklist(self) -> Optional[PreTestChecklistResult]:
        return self._last_checklist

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
            self._update_summary_card(tp)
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
        """Show only parameters applicable to the chosen operating mode."""
        mode = str(self.cmb_op_mode.currentData() or "CCCV_CHARGE")
        is_charge = mode in ("CC_CHARGE", "CCCV_CHARGE", "MULTI_STAGE_CHARGE", "RL_CHARGE")
        is_combined = mode in ("CHARGE_REST_DISCHARGE", "CHARGE_REST_DISCHARGE_REST", "CYCLE_TEST")
        is_dsg = mode in ("CC_DISCHARGE", "CV_DISCHARGE", "CP_DISCHARGE")

        show_v = mode in ("CC_CHARGE", "CCCV_CHARGE", "RL_CHARGE", "CV_DISCHARGE") or is_combined
        show_i = mode in ("CC_CHARGE", "CCCV_CHARGE", "RL_CHARGE", "CC_DISCHARGE") or is_combined
        show_p = mode == "CP_DISCHARGE"
        show_term_i = mode in ("CCCV_CHARGE", "MULTI_STAGE_CHARGE", "RL_CHARGE") or is_combined
        show_max_cell = is_charge or is_combined
        show_dsg_cutoff = is_dsg or is_combined
        show_rest = is_combined
        show_cycles = mode == "CYCLE_TEST"
        show_ms = mode == "MULTI_STAGE_CHARGE"

        visibility = [
            (self.sp_target_v, show_v),
            (self.sp_target_i, show_i),
            (self.sp_target_p, show_p),
            (self.sp_term_i, show_term_i),
            (self.sp_max_cell_v, show_max_cell),
            (self.sp_cutoff_v, show_dsg_cutoff),
            (self.sp_min_cell_v, show_dsg_cutoff),
            (self.sp_rest_dur_s, show_rest),
            (self.sp_max_dur_s, True),
            (self.sp_cycles, show_cycles),
            (self.ed_multistage_json, show_ms),
        ]
        for field_widget, visible in visibility:
            self.f_elec.setRowVisible(field_widget, visible)

    def _update_summary_card(self, tp: TestProfile) -> None:
        bat = self.app_mgr.active_battery
        prot = self.app_mgr.active_protection
        self.lbl_sum_bat.setText(f"{bat.display_name} ({bat.series_cells}S)")
        shadow_tag = " [Shadow Dry-Run]" if tp.shadow_mode else ""
        self.lbl_sum_mode.setText(f"{tp.operation_mode} via {tp.controller_name}{shadow_tag}")

        if tp.operation_mode == "CP_DISCHARGE":
            sp_txt = f"{tp.target_power_w:.1f} W constant power"
        elif tp.operation_mode == "CV_DISCHARGE":
            sp_txt = f"{tp.target_voltage_v:.2f} V constant voltage load"
        elif tp.operation_mode == "CC_DISCHARGE":
            sp_txt = f"{tp.target_current_a:.2f} A constant current load"
        elif tp.operation_mode == "MULTI_STAGE_CHARGE":
            sp_txt = f"{len(tp.multi_stage_steps)} stepped stage(s)"
        else:
            sp_txt = f"{tp.target_voltage_v:.2f} V / {tp.target_current_a:.2f} A"
        self.lbl_sum_setpoint.setText(sp_txt)

        self.lbl_sum_limits.setText(
            f"BMS COV {prot.bms.cov_threshold_v:.2f} V · CUV {prot.bms.cuv_threshold_v:.2f} V · "
            f"SW Max {prot.software.max_temp_c:.0f} °C"
        )
        self.lbl_sum_term.setText(
            f"Taper < {tp.termination_current_a:.2f} A · Pack >= {tp.cutoff_voltage_v:.2f} V · Max {tp.max_duration_s:.0f} s"
        )
        out_dir = tp.output_dir or str(self.app_mgr.user_dirs["tests_dir"])
        self.lbl_sum_logging.setText(f"{tp.sampling_interval_s:.2f} s  ->  {Path(out_dir).name}")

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
        self._update_summary_card(prof)
        self.refresh_checklist()

    def refresh_checklist(self) -> PreTestChecklistResult:
        res = self.app_mgr.test_engine.evaluate_pretest_checklist(
            self.app_mgr.active_battery,
            self.app_mgr.active_protection,
            self.app_mgr.active_test,
        )
        self._last_checklist = res
        self._update_summary_card(self.app_mgr.active_test)

        self.tbl_checks.setRowCount(len(res.checks))
        for row, item in enumerate(res.checks):
            self.tbl_checks.setItem(row, 0, make_text_item(item.name))
            it_stat = make_text_item("Pass" if item.passed else "Blocked")
            apply_table_item_tone(it_stat, "ok" if item.passed else "err")
            self.tbl_checks.setItem(row, 1, it_stat)
            self.tbl_checks.setItem(row, 2, make_text_item(item.detail))

        if res.ready:
            self.gate_badge.set_status(f"Ready ({len(res.checks)}/12 passed)", "ok")
            self.lbl_blocking_summary.setText("All hardware, safety, battery, and storage readiness checks passed.")
            apply_tone(self.lbl_blocking_summary, "ok")
        else:
            passed_cnt = sum(1 for c in res.checks if c.passed)
            self.gate_badge.set_status(f"Blocked ({passed_cnt}/{len(res.checks)})", "err")
            self.lbl_blocking_summary.setText("Cannot start until resolved: " + "  |  ".join(res.blocking_reasons[:3]))
            apply_tone(self.lbl_blocking_summary, "err")

        self.btn_goto_exec.setEnabled(res.ready)
        self.checklist_ready_changed.emit(res.ready)
        return res

    def _on_proceed_clicked(self) -> None:
        self.apply_profile_to_engine()
        self.proceed_to_execution_requested.emit()
