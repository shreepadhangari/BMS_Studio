"""Step 1 — Battery Configuration, BQ76952 Setup, Instrument Limits & Cross-Validation."""

from __future__ import annotations

from pathlib import Path
from typing import Any, Dict

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (
    QComboBox,
    QDoubleSpinBox,
    QFileDialog,
    QFormLayout,
    QGridLayout,
    QGroupBox,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QSpinBox,
    QTableWidget,
    QTableWidgetItem,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from bms_studio.core.application_manager import ApplicationManager, ApplyConfigurationReport
from bms_studio.core.profile_manager import (
    BMSProtectionProfile,
    BatteryProfile,
    ChargerProtectionProfile,
    LoadProtectionProfile,
    ProtectionProfile,
    SetupBundleProfile,
    SoftwareProtectionLimits,
)
from bms_studio.core.system_snapshot import SystemSnapshot
from bms_studio.hal.bms_adapter import BMSProtectionConfigSummary
from bms_studio.safety.limit_validator import validate_cross_device_limits
from bms_studio.ui.qt_bridge import AsyncTaskDispatcher


class ConfigurationPage(QWidget):
    """Step 1 configuration, FET setup, .gg.csv backup, and cross-device validation."""

    configuration_applied = Signal(bool)

    def __init__(self, app_mgr: ApplicationManager, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.app_mgr = app_mgr
        self._dispatcher = AsyncTaskDispatcher(self)
        self._dispatcher.completed.connect(self._on_task_completed)
        self._dispatcher.failed.connect(self._on_task_failed)

        root = QVBoxLayout(self)
        root.setContentsMargins(16, 14, 16, 14)
        root.setSpacing(10)

        # Header & Profile bar
        hdr = QHBoxLayout()
        title = QLabel("STEP 1 — Battery, BQ76952 FET/Protection & Cross-Device Limits")
        title.setObjectName("PageTitle")
        hdr.addWidget(title)
        hdr.addStretch(1)

        self.cmb_bat_profile = QComboBox()
        self.cmb_bat_profile.addItems(self.app_mgr.profiles.list_battery_profiles())
        self.cmb_bat_profile.setCurrentText(self.app_mgr.active_battery.name)
        self.cmb_bat_profile.currentTextChanged.connect(self._on_select_battery_profile)
        hdr.addWidget(QLabel("Battery Profile:"))
        hdr.addWidget(self.cmb_bat_profile)

        self.btn_save_bat = QPushButton("Save Battery Profile")
        self.btn_save_bat.clicked.connect(self._save_battery_profile)
        hdr.addWidget(self.btn_save_bat)

        self.btn_export_bundle = QPushButton("Export Setup")
        self.btn_export_bundle.clicked.connect(self._export_bundle)
        self.btn_import_bundle = QPushButton("Import Setup")
        self.btn_import_bundle.clicked.connect(self._import_bundle)
        hdr.addWidget(self.btn_export_bundle)
        hdr.addWidget(self.btn_import_bundle)

        self.btn_apply_all = QPushButton("Apply Configuration")
        self.btn_apply_all.setObjectName("SuccessButton")
        self.btn_apply_all.clicked.connect(self.apply_configuration)
        hdr.addWidget(self.btn_apply_all)
        root.addLayout(hdr)

        # Tabs inside Step 1
        self.tabs = QTabWidget()
        root.addWidget(self.tabs, 1)

        self._build_battery_tab()
        self._build_bms_tab()
        self._build_instruments_tab()
        self._build_validation_tab()

        self.load_from_profiles(self.app_mgr.active_battery, self.app_mgr.active_protection)
        self.refresh_validation_table()

    # ── Tab 1: Battery Pack ──────────────────────────────────────────

    def _build_battery_tab(self) -> None:
        tab = QWidget()
        layout = QGridLayout(tab)
        layout.setSpacing(12)

        grp_cells = QGroupBox("Pack Architecture & Cell Voltage Envelope")
        f1 = QFormLayout(grp_cells)
        self.cmb_chem = QComboBox()
        self.cmb_chem.addItems(["NMC", "LFP", "LCO"])
        self.spin_cells = QSpinBox()
        self.spin_cells.setRange(3, 16)
        self.spin_cells.valueChanged.connect(self._recompute_pack_voltages)
        self.spn_cell_nom = self._dspin(1.0, 5.0, 3, 0.05)
        self.spn_cell_max = self._dspin(2.0, 5.0, 3, 0.05)
        self.spn_cell_min = self._dspin(1.0, 4.5, 3, 0.05)
        self.spn_cell_max.valueChanged.connect(self._recompute_pack_voltages)
        self.spn_cell_min.valueChanged.connect(self._recompute_pack_voltages)
        self.spn_cell_nom.valueChanged.connect(self._recompute_pack_voltages)
        self.spn_pack_nom = self._dspin(3.0, 80.0, 2, 0.5)
        self.spn_pack_max = self._dspin(3.0, 80.0, 2, 0.5)
        self.spn_pack_min = self._dspin(3.0, 80.0, 2, 0.5)
        self.spn_cap_ah = self._dspin(0.1, 500.0, 2, 0.5)
        self.spn_r_sense = self._dspin(0.1, 100.0, 2, 0.1)

        f1.addRow("Chemistry:", self.cmb_chem)
        f1.addRow("Series Cells (3..16):", self.spin_cells)
        f1.addRow("Nominal Cell V:", self.spn_cell_nom)
        f1.addRow("Max Cell V:", self.spn_cell_max)
        f1.addRow("Min Cell V:", self.spn_cell_min)
        f1.addRow("Nominal Pack V:", self.spn_pack_nom)
        f1.addRow("Max Pack V:", self.spn_pack_max)
        f1.addRow("Min Pack V:", self.spn_pack_min)
        f1.addRow("Nominal Capacity (Ah):", self.spn_cap_ah)
        f1.addRow("BMS Shunt Sense (mΩ):", self.spn_r_sense)

        grp_curr = QGroupBox("Current & Operating Temperature Limits")
        f2 = QFormLayout(grp_curr)
        self.spn_max_chg_i = self._dspin(0.1, 50.0, 2, 0.5)
        self.spn_max_dsg_i = self._dspin(0.1, 50.0, 2, 0.5)
        self.spn_min_chg_t = self._dspin(-40.0, 60.0, 1, 1.0)
        self.spn_max_chg_t = self._dspin(0.0, 100.0, 1, 1.0)
        self.spn_min_dsg_t = self._dspin(-40.0, 60.0, 1, 1.0)
        self.spn_max_dsg_t = self._dspin(0.0, 100.0, 1, 1.0)
        f2.addRow("Max Charge Current (A):", self.spn_max_chg_i)
        f2.addRow("Max Discharge Current (A):", self.spn_max_dsg_i)
        f2.addRow("Min Charge Temp (°C):", self.spn_min_chg_t)
        f2.addRow("Max Charge Temp (°C):", self.spn_max_chg_t)
        f2.addRow("Min Discharge Temp (°C):", self.spn_min_dsg_t)
        f2.addRow("Max Discharge Temp (°C):", self.spn_max_dsg_t)

        for w in (
            self.spn_pack_max,
            self.spn_pack_min,
            self.spn_max_chg_i,
            self.spn_max_dsg_i,
            self.spn_max_chg_t,
            self.spn_max_dsg_t,
            self.spn_min_chg_t,
        ):
            w.valueChanged.connect(self.refresh_validation_table)

        layout.addWidget(grp_cells, 0, 0)
        layout.addWidget(grp_curr, 0, 1)
        self.tabs.addTab(tab, "Battery Pack")

    # ── Tab 2: BQ76952 FETs, Protections, .gg.csv ────────────────────

    def _build_bms_tab(self) -> None:
        tab = QWidget()
        layout = QVBoxLayout(tab)
        layout.setSpacing(10)

        # FET status & control
        grp_fet = QGroupBox("BQ76952 FET State & Control (Desired vs Commanded vs Actual)")
        fet_grid = QGridLayout(grp_fet)

        self.lbl_fet_en_actual = QLabel("Actual FET_EN: —")
        self.lbl_chg_actual = QLabel("Actual CHG_FET: —")
        self.lbl_dsg_actual = QLabel("Actual DSG_FET: —")
        self.lbl_pchg_actual = QLabel("Actual PCHG/PDSG: —")
        self.lbl_fet_cmd = QLabel("Commanded: None")
        self.lbl_fet_desired = QLabel("Desired: Autonomous FET_EN")

        fet_grid.addWidget(self.lbl_fet_desired, 0, 0)
        fet_grid.addWidget(self.lbl_fet_cmd, 0, 1)
        fet_grid.addWidget(self.lbl_fet_en_actual, 0, 2)
        fet_grid.addWidget(self.lbl_chg_actual, 1, 0)
        fet_grid.addWidget(self.lbl_dsg_actual, 1, 1)
        fet_grid.addWidget(self.lbl_pchg_actual, 1, 2)

        fet_btns = QHBoxLayout()
        b_read_fet = QPushButton("Read FET Status")
        b_read_fet.clicked.connect(self._read_bms_config_and_fets)
        b_all_on = QPushButton("ALL_FETS_ON (0x0096)")
        b_all_on.clicked.connect(lambda: self._fet_action("all_on"))
        b_all_off = QPushButton("ALL_FETS_OFF (0x0095)")
        b_all_off.setObjectName("WarningButton")
        b_all_off.clicked.connect(lambda: self._fet_action("all_off"))
        b_chg_off = QPushButton("CHG_PCHG_OFF")
        b_chg_off.clicked.connect(lambda: self._fet_action("chg_off"))
        b_dsg_off = QPushButton("DSG_PDSG_OFF")
        b_dsg_off.clicked.connect(lambda: self._fet_action("dsg_off"))
        b_clr_alm = QPushButton("Clear Alarms")
        b_clr_alm.clicked.connect(lambda: self._fet_action("clear_alarms"))
        for b in (b_read_fet, b_all_on, b_all_off, b_chg_off, b_dsg_off, b_clr_alm):
            fet_btns.addWidget(b)
        fet_grid.addLayout(fet_btns, 2, 0, 1, 3)
        layout.addWidget(grp_fet)

        # Protection thresholds & existing values
        grp_prot = QGroupBox("BQ76952 Protection Parameters (Current Device Value -> Target Value)")
        prot_lay = QVBoxLayout(grp_prot)

        prot_grid = QGridLayout()
        self.lbl_cur_cuv = QLabel("Current: —")
        self.lbl_cur_cov = QLabel("Current: —")
        self.lbl_cur_occ = QLabel("Current: —")
        self.lbl_cur_ocd1 = QLabel("Current: —")
        self.lbl_cur_ocd2 = QLabel("Current: —")
        self.lbl_cur_scd = QLabel("Current: —")
        self.lbl_cur_otc = QLabel("Current: —")
        self.lbl_cur_otd = QLabel("Current: —")
        self.lbl_cur_utc = QLabel("Current: —")
        self.lbl_cur_utd = QLabel("Current: —")

        self.spn_bms_cuv = self._dspin(1.01, 4.05, 3, 0.05)
        self.spn_bms_cuv_del = self._dspin(3.3, 6755.0, 1, 100.0)
        self.spn_bms_cov = self._dspin(1.01, 5.46, 3, 0.05)
        self.spn_bms_cov_del = self._dspin(3.3, 6755.0, 1, 100.0)
        self.spn_bms_occ = self._dspin(1.0, 124.0, 2, 1.0)
        self.spn_bms_ocd1 = self._dspin(1.0, 200.0, 2, 1.0)
        self.spn_bms_ocd2 = self._dspin(1.0, 200.0, 2, 1.0)
        self.spn_bms_scd = self._dspin(10.0, 500.0, 1, 10.0)
        self.spn_bms_otc = self._dspin(-40.0, 120.0, 1, 1.0)
        self.spn_bms_otd = self._dspin(-40.0, 120.0, 1, 1.0)
        self.spn_bms_utc = self._dspin(-40.0, 120.0, 1, 1.0)
        self.spn_bms_utd = self._dspin(-40.0, 120.0, 1, 1.0)

        rows = [
            ("CUV Threshold (V/cell):", self.lbl_cur_cuv, self.spn_bms_cuv, "CUV Delay (ms):", self.spn_bms_cuv_del),
            ("COV Threshold (V/cell):", self.lbl_cur_cov, self.spn_bms_cov, "COV Delay (ms):", self.spn_bms_cov_del),
            ("OCC Charge OC (A):", self.lbl_cur_occ, self.spn_bms_occ, "OCD1 Discharge (A):", self.spn_bms_ocd1),
            ("OCD2 Discharge (A):", self.lbl_cur_ocd2, self.spn_bms_ocd2, "SCD Short Circuit (A):", self.spn_bms_scd),
            ("OTC Charge OT (°C):", self.lbl_cur_otc, self.spn_bms_otc, "OTD Discharge OT (°C):", self.spn_bms_otd),
            ("UTC Charge UT (°C):", self.lbl_cur_utc, self.spn_bms_utc, "UTD Discharge UT (°C):", self.spn_bms_utd),
        ]
        for r_idx, (l1, cur_lbl, w1, l2, w2) in enumerate(rows):
            prot_grid.addWidget(QLabel(l1), r_idx, 0)
            prot_grid.addWidget(cur_lbl, r_idx, 1)
            prot_grid.addWidget(w1, r_idx, 2)
            prot_grid.addWidget(QLabel(l2), r_idx, 3)
            prot_grid.addWidget(w2, r_idx, 4)

        for sp in (self.spn_bms_cuv, self.spn_bms_cov, self.spn_bms_occ, self.spn_bms_ocd1, self.spn_bms_otc, self.spn_bms_otd, self.spn_bms_utc):
            sp.valueChanged.connect(self.refresh_validation_table)

        prot_lay.addLayout(prot_grid)

        gg_bar = QHBoxLayout()
        btn_read_bms = QPushButton("Read Existing BQ76952 Settings")
        btn_read_bms.clicked.connect(self._read_bms_config_and_fets)
        btn_export_gg = QPushButton("Backup / Export .gg.csv")
        btn_export_gg.clicked.connect(self._export_gg_csv)
        btn_import_gg = QPushButton("Restore / Import .gg.csv")
        btn_import_gg.clicked.connect(self._import_gg_csv)
        gg_bar.addWidget(btn_read_bms)
        gg_bar.addStretch(1)
        gg_bar.addWidget(btn_export_gg)
        gg_bar.addWidget(btn_import_gg)
        prot_lay.addLayout(gg_bar)
        layout.addWidget(grp_prot)

        self.tabs.addTab(tab, "BQ76952 Setup")

    # ── Tab 3: Charger & Electronic Load Protection ──────────────────

    def _build_instruments_tab(self) -> None:
        tab = QWidget()
        layout = QGridLayout(tab)
        layout.setSpacing(12)

        grp_chg = QGroupBox("OWON SPE6103 Charger Protection (0..60 V / 0..10 A / 300 W)")
        fc = QFormLayout(grp_chg)
        self.spn_chg_v = self._dspin(0.0, 60.0, 3, 0.5)
        self.spn_chg_i = self._dspin(0.0, 10.0, 3, 0.25)
        self.spn_chg_ovp = self._dspin(0.0, 61.0, 3, 0.5)
        self.spn_chg_ocp = self._dspin(0.0, 10.1, 3, 0.25)
        lbl_chg_otp = QLabel("Hardware trip flag read-only in MEASure:ALL:INFO? (no SCPI threshold write)")
        lbl_chg_otp.setStyleSheet("color: #94a3b8; font-style: italic;")
        fc.addRow("Output Voltage Limit (V):", self.spn_chg_v)
        fc.addRow("Output Current Limit (A):", self.spn_chg_i)
        fc.addRow("OVP Trip Threshold (V):", self.spn_chg_ovp)
        fc.addRow("OCP Trip Threshold (A):", self.spn_chg_ocp)
        fc.addRow("Thermal OTP Config:", lbl_chg_otp)

        grp_ld = QGroupBox("Atorch DL24P Electronic Load Protection (180 W / 60 W / 45 W SOA)")
        fl = QFormLayout(grp_ld)
        self.spn_ld_uvp = self._dspin(0.0, 200.0, 2, 0.2)
        self.spn_ld_ovp = self._dspin(0.0, 200.0, 2, 0.5)
        self.spn_ld_ocp = self._dspin(0.0, 20.0, 2, 0.5)
        self.spn_ld_opp = self._dspin(0.0, 180.0, 1, 5.0)
        self.spn_ld_mos_otp = self._dspin(25.0, 100.0, 1, 5.0)
        self.spn_ld_ext_otp = self._dspin(0.0, 120.0, 1, 5.0)
        fl.addRow("Discharge UVP Cutoff (V):", self.spn_ld_uvp)
        fl.addRow("OVP Limit (V):", self.spn_ld_ovp)
        fl.addRow("OCP Limit (A):", self.spn_ld_ocp)
        fl.addRow("OPP Limit (W):", self.spn_ld_opp)
        fl.addRow("MOSFET OTP (°C):", self.spn_ld_mos_otp)
        fl.addRow("External NTC OTP (°C):", self.spn_ld_ext_otp)

        for sp in (
            self.spn_chg_v,
            self.spn_chg_i,
            self.spn_chg_ovp,
            self.spn_chg_ocp,
            self.spn_ld_uvp,
            self.spn_ld_ovp,
            self.spn_ld_ocp,
            self.spn_ld_opp,
            self.spn_ld_mos_otp,
        ):
            sp.valueChanged.connect(self.refresh_validation_table)

        layout.addWidget(grp_chg, 0, 0)
        layout.addWidget(grp_ld, 0, 1)
        self.tabs.addTab(tab, "Charger & Load Limits")

    # ── Tab 4: Cross-Device Protection Validation & Apply Report ─────

    def _build_validation_tab(self) -> None:
        tab = QWidget()
        layout = QVBoxLayout(tab)
        layout.setSpacing(10)

        self.lbl_coord_summary = QLabel("Coordination Status: Pending")
        self.lbl_coord_summary.setStyleSheet("font-weight: 700; font-size: 14px; padding: 6px;")
        layout.addWidget(self.lbl_coord_summary)

        self.tbl_coord = QTableWidget(0, 6)
        self.tbl_coord.setHorizontalHeaderLabels(
            ["Parameter", "Battery Limit", "BQ76952 Limit", "Charger / Load Limit", "Validation", "Notes"]
        )
        self.tbl_coord.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        self.tbl_coord.setAlternatingRowColors(True)
        layout.addWidget(self.tbl_coord, 2)

        self.txt_apply_report = QPlainTextEdit()
        self.txt_apply_report.setReadOnly(True)
        self.txt_apply_report.setMaximumHeight(160)
        self.txt_apply_report.setPlaceholderText("Click 'Apply Configuration' to program BQ76952, Charger, and Load and verify readbacks.")
        layout.addWidget(self.txt_apply_report, 1)

        self.tabs.addTab(tab, "Cross-Device Validation & Apply")

    @staticmethod
    def _dspin(mn: float, mx: float, dec: int, step: float) -> QDoubleSpinBox:
        sp = QDoubleSpinBox()
        sp.setRange(mn, mx)
        sp.setDecimals(dec)
        sp.setSingleStep(step)
        return sp

    def _recompute_pack_voltages(self) -> None:
        n = self.spin_cells.value()
        self.spn_pack_nom.blockSignals(True)
        self.spn_pack_max.blockSignals(True)
        self.spn_pack_min.blockSignals(True)
        self.spn_pack_nom.setValue(round(n * self.spn_cell_nom.value(), 2))
        self.spn_pack_max.setValue(round(n * self.spn_cell_max.value(), 2))
        self.spn_pack_min.setValue(round(n * self.spn_cell_min.value(), 2))
        self.spn_pack_nom.blockSignals(False)
        self.spn_pack_max.blockSignals(False)
        self.spn_pack_min.blockSignals(False)
        self.refresh_validation_table()

    def load_from_profiles(self, bat: BatteryProfile, prot: ProtectionProfile) -> None:
        for w in (self.spin_cells, self.spn_cell_nom, self.spn_cell_max, self.spn_cell_min):
            w.blockSignals(True)
        self.cmb_chem.setCurrentText(bat.chemistry)
        self.spin_cells.setValue(bat.series_cells)
        self.spn_cell_nom.setValue(bat.nominal_cell_voltage_v)
        self.spn_cell_max.setValue(bat.max_cell_voltage_v)
        self.spn_cell_min.setValue(bat.min_cell_voltage_v)
        self.spn_pack_nom.setValue(bat.nominal_pack_voltage_v)
        self.spn_pack_max.setValue(bat.max_pack_voltage_v)
        self.spn_pack_min.setValue(bat.min_pack_voltage_v)
        self.spn_cap_ah.setValue(bat.nominal_capacity_ah)
        self.spn_r_sense.setValue(bat.sense_resistor_mohm)
        self.spn_max_chg_i.setValue(bat.max_charge_current_a)
        self.spn_max_dsg_i.setValue(bat.max_discharge_current_a)
        self.spn_min_chg_t.setValue(bat.min_charge_temp_c)
        self.spn_max_chg_t.setValue(bat.max_charge_temp_c)
        self.spn_min_dsg_t.setValue(bat.min_discharge_temp_c)
        self.spn_max_dsg_t.setValue(bat.max_discharge_temp_c)
        for w in (self.spin_cells, self.spn_cell_nom, self.spn_cell_max, self.spn_cell_min):
            w.blockSignals(False)

        b = prot.bms
        self.spn_bms_cuv.setValue(b.cuv_threshold_v)
        self.spn_bms_cuv_del.setValue(b.cuv_delay_ms)
        self.spn_bms_cov.setValue(b.cov_threshold_v)
        self.spn_bms_cov_del.setValue(b.cov_delay_ms)
        self.spn_bms_occ.setValue(b.occ_threshold_a)
        self.spn_bms_ocd1.setValue(b.ocd1_threshold_a)
        self.spn_bms_ocd2.setValue(b.ocd2_threshold_a)
        self.spn_bms_scd.setValue(b.scd_threshold_a)
        self.spn_bms_otc.setValue(b.otc_threshold_c)
        self.spn_bms_otd.setValue(b.otd_threshold_c)
        self.spn_bms_utc.setValue(b.utc_threshold_c)
        self.spn_bms_utd.setValue(b.utd_threshold_c)

        c = prot.charger
        self.spn_chg_v.setValue(c.voltage_limit_v)
        self.spn_chg_i.setValue(c.current_limit_a)
        self.spn_chg_ovp.setValue(c.ovp_limit_v)
        self.spn_chg_ocp.setValue(c.ocp_limit_a)

        ld = prot.load
        self.spn_ld_uvp.setValue(ld.uvp_cutoff_v)
        self.spn_ld_ovp.setValue(ld.ovp_limit_v)
        self.spn_ld_ocp.setValue(ld.ocp_limit_a)
        self.spn_ld_opp.setValue(ld.opp_limit_w)
        self.spn_ld_mos_otp.setValue(ld.mos_otp_c)
        self.spn_ld_ext_otp.setValue(ld.ext_otp_c)

    def build_profiles_from_ui(self) -> tuple[BatteryProfile, ProtectionProfile]:
        bat = BatteryProfile(
            name=self.cmb_bat_profile.currentText() or "custom_pack",
            display_name=f"{self.spin_cells.value()}S {self.cmb_chem.currentText()} ({self.spn_cap_ah.value():.1f} Ah)",
            chemistry=self.cmb_chem.currentText(),
            series_cells=self.spin_cells.value(),
            nominal_cell_voltage_v=self.spn_cell_nom.value(),
            max_cell_voltage_v=self.spn_cell_max.value(),
            min_cell_voltage_v=self.spn_cell_min.value(),
            nominal_pack_voltage_v=self.spn_pack_nom.value(),
            max_pack_voltage_v=self.spn_pack_max.value(),
            min_pack_voltage_v=self.spn_pack_min.value(),
            nominal_capacity_ah=self.spn_cap_ah.value(),
            max_charge_current_a=self.spn_max_chg_i.value(),
            max_discharge_current_a=self.spn_max_dsg_i.value(),
            min_charge_temp_c=self.spn_min_chg_t.value(),
            max_charge_temp_c=self.spn_max_chg_t.value(),
            min_discharge_temp_c=self.spn_min_dsg_t.value(),
            max_discharge_temp_c=self.spn_max_dsg_t.value(),
            sense_resistor_mohm=self.spn_r_sense.value(),
        )
        prot = ProtectionProfile(
            name=self.app_mgr.active_protection.name,
            display_name=self.app_mgr.active_protection.display_name,
            bms=BMSProtectionProfile(
                cuv_threshold_v=self.spn_bms_cuv.value(),
                cuv_delay_ms=self.spn_bms_cuv_del.value(),
                cov_threshold_v=self.spn_bms_cov.value(),
                cov_delay_ms=self.spn_bms_cov_del.value(),
                occ_threshold_a=self.spn_bms_occ.value(),
                ocd1_threshold_a=self.spn_bms_ocd1.value(),
                ocd2_threshold_a=self.spn_bms_ocd2.value(),
                scd_threshold_a=self.spn_bms_scd.value(),
                otc_threshold_c=self.spn_bms_otc.value(),
                otd_threshold_c=self.spn_bms_otd.value(),
                utc_threshold_c=self.spn_bms_utc.value(),
                utd_threshold_c=self.spn_bms_utd.value(),
            ),
            charger=ChargerProtectionProfile(
                voltage_limit_v=self.spn_chg_v.value(),
                current_limit_a=self.spn_chg_i.value(),
                ovp_limit_v=self.spn_chg_ovp.value(),
                ocp_limit_a=self.spn_chg_ocp.value(),
            ),
            load=LoadProtectionProfile(
                uvp_cutoff_v=self.spn_ld_uvp.value(),
                ovp_limit_v=self.spn_ld_ovp.value(),
                ocp_limit_a=self.spn_ld_ocp.value(),
                opp_limit_w=self.spn_ld_opp.value(),
                mos_otp_c=self.spn_ld_mos_otp.value(),
                ext_otp_c=self.spn_ld_ext_otp.value(),
            ),
            software=SoftwareProtectionLimits(
                max_pack_voltage_v=round(bat.max_pack_voltage_v + 0.2, 2),
                min_pack_voltage_v=bat.min_pack_voltage_v,
                max_cell_voltage_v=round(bat.max_cell_voltage_v + 0.02, 3),
                min_cell_voltage_v=round(bat.min_cell_voltage_v - 0.02, 3),
                max_charge_current_a=bat.max_charge_current_a,
                max_discharge_current_a=bat.max_discharge_current_a,
                max_temp_c=max(bat.max_charge_temp_c, bat.max_discharge_temp_c),
                min_temp_c=min(bat.min_charge_temp_c, bat.min_discharge_temp_c),
            ),
        )
        return bat, prot

    def refresh_validation_table(self) -> None:
        bat, prot = self.build_profiles_from_ui()
        self.app_mgr.update_profiles(battery=bat, protection=prot)
        rep = validate_cross_device_limits(bat, prot)

        self.lbl_coord_summary.setText(f"Coordination Status: {rep.overall_status} — {rep.summary}")
        color = "#4ade80" if rep.overall_status == "Valid" else ("#fbbf24" if rep.overall_status == "Warning" else "#f87171")
        self.lbl_coord_summary.setStyleSheet(f"font-weight: 700; font-size: 14px; color: {color}; padding: 4px;")

        self.tbl_coord.setRowCount(len(rep.rows))
        for r_idx, row in enumerate(rep.rows):
            vals = [row.parameter, row.battery_limit, row.bms_limit, row.instrument_limit, row.status, row.explanation]
            for c_idx, txt in enumerate(vals):
                item = QTableWidgetItem(txt)
                item.setFlags(item.flags() & ~Qt.ItemFlag.ItemIsEditable)
                if c_idx == 4:
                    if txt == "Valid":
                        item.setForeground(QColor("#4ade80"))
                    elif txt == "Warning":
                        item.setForeground(QColor("#fbbf24"))
                    else:
                        item.setForeground(QColor("#f87171"))
                self.tbl_coord.setItem(r_idx, c_idx, item)

    def _on_select_battery_profile(self, name: str) -> None:
        if not name:
            return
        try:
            bat = self.app_mgr.profiles.load_battery_profile(name)
            # Adjust charger/load targets safely to match selected pack
            prot = self.app_mgr.active_protection
            prot.charger.voltage_limit_v = min(60.0, bat.max_pack_voltage_v)
            prot.charger.ovp_limit_v = min(61.0, round(bat.max_pack_voltage_v + 0.7, 2))
            prot.charger.current_limit_a = min(10.0, bat.max_charge_current_a)
            prot.charger.ocp_limit_a = min(10.1, round(prot.charger.current_limit_a + 0.5, 2))
            prot.load.uvp_cutoff_v = bat.min_pack_voltage_v
            prot.load.ovp_limit_v = min(200.0, round(bat.max_pack_voltage_v + 1.5, 2))
            prot.load.ocp_limit_a = min(20.0, bat.max_discharge_current_a)
            self.load_from_profiles(bat, prot)
            self.refresh_validation_table()
        except Exception as exc:
            QMessageBox.warning(self, "Profile Load Error", str(exc))

    def _save_battery_profile(self) -> None:
        bat, _ = self.build_profiles_from_ui()
        path = self.app_mgr.profiles.save_battery_profile(bat)
        QMessageBox.information(self, "Saved", f"Battery profile saved to:\n{path}")

    def _export_bundle(self) -> None:
        bat, prot = self.build_profiles_from_ui()
        path_str, _ = QFileDialog.getSaveFileName(
            self, "Export Setup Profile", str(self.app_mgr.user_dirs["config_dir"] / f"{bat.name}_setup.yaml"), "YAML (*.yaml);;JSON (*.json)"
        )
        if not path_str:
            return
        self.app_mgr.profiles.save_setup_bundle(
            Path(path_str),
            SetupBundleProfile(name=Path(path_str).stem, battery=bat, protection=prot),
        )

    def _import_bundle(self) -> None:
        path_str, _ = QFileDialog.getOpenFileName(
            self, "Import Setup Profile", str(self.app_mgr.user_dirs["config_dir"]), "Setup Files (*.yaml *.yml *.json)"
        )
        if not path_str:
            return
        try:
            bundle = self.app_mgr.profiles.load_setup_bundle(Path(path_str))
            self.load_from_profiles(bundle.battery, bundle.protection)
            self.refresh_validation_table()
        except Exception as exc:
            QMessageBox.warning(self, "Import Error", str(exc))

    def _read_bms_config_and_fets(self) -> None:
        if not self.app_mgr.devices.bms.is_connected:
            QMessageBox.warning(self, "Not Connected", "Connect BQ76952 EVM in Step 0 first.")
            return
        self._dispatcher.run(
            "read_bms_cfg",
            lambda: (
                self.app_mgr.devices.bms.read_configuration(),
                self.app_mgr.devices.bms.get_fet_status(),
            ),
        )

    def _fet_action(self, action: str) -> None:
        if not self.app_mgr.devices.bms.is_connected:
            QMessageBox.warning(self, "Not Connected", "Connect BQ76952 EVM in Step 0 first.")
            return
        self.lbl_fet_cmd.setText(f"Commanded: {action.upper()}")
        bms = self.app_mgr.devices.bms
        fn_map = {
            "all_on": lambda: bms.all_fets_on(confirm=True),
            "all_off": bms.all_fets_off,
            "chg_off": bms.chg_pchg_off,
            "dsg_off": bms.dsg_pdsg_off,
            "clear_alarms": lambda: (bms.clear_alarms(), bms.get_fet_status())[1],
        }
        self._dispatcher.run(f"fet_{action}", fn_map[action])

    def _export_gg_csv(self) -> None:
        if not self.app_mgr.devices.bms.is_connected:
            QMessageBox.warning(self, "Not Connected", "Connect BQ76952 EVM first.")
            return
        path_str, _ = QFileDialog.getSaveFileName(
            self, "Export BQ76952 .gg.csv Backup", str(self.app_mgr.user_dirs["backups_dir"] / "bq76952_backup.gg.csv"), "GG CSV (*.gg.csv *.csv)"
        )
        if not path_str:
            return
        self._dispatcher.run("export_gg", lambda: self.app_mgr.devices.bms.backup_configuration(path_str))

    def _import_gg_csv(self) -> None:
        if not self.app_mgr.devices.bms.is_connected:
            QMessageBox.warning(self, "Not Connected", "Connect BQ76952 EVM first.")
            return
        path_str, _ = QFileDialog.getOpenFileName(
            self, "Import BQ76952 .gg.csv", str(self.app_mgr.user_dirs["backups_dir"]), "GG CSV (*.gg.csv *.csv)"
        )
        if not path_str:
            return
        dry = self.app_mgr.devices.bms.restore_configuration(path_str, dry_run=True)
        n_chg = dry.get("changed_count", 0)
        reply = QMessageBox.question(
            self,
            "Confirm .gg.csv Import",
            f"Dry-run found {n_chg} changed Data Memory parameter(s).\nAn automatic pre-write backup will be saved before writing.\n\nApply changes now?",
        )
        if reply == QMessageBox.StandardButton.Yes:
            self._dispatcher.run("import_gg", lambda: self.app_mgr.devices.bms.restore_configuration(path_str, dry_run=False))

    def apply_configuration(self) -> None:
        bat, prot = self.build_profiles_from_ui()
        self.btn_apply_all.setEnabled(False)
        self.txt_apply_report.setPlainText("Applying configuration & verifying readbacks...")
        self._dispatcher.run(
            "apply_config",
            lambda: self.app_mgr.apply_configuration_to_instruments(bat, prot),
        )

    def update_snapshot(self, snap: SystemSnapshot) -> None:
        if snap.bms_connection in ("Connected", "Communication Warning"):
            self.lbl_fet_en_actual.setText(f"Actual FET_EN: {snap.fet_en}")
            self.lbl_chg_actual.setText(f"Actual CHG_FET: {'ON' if snap.chg_fet_on else 'OFF'}")
            self.lbl_dsg_actual.setText(f"Actual DSG_FET: {'ON' if snap.dsg_fet_on else 'OFF'}")
            self.lbl_pchg_actual.setText(f"PCHG/PDSG: {snap.pchg_fet_on}/{snap.pdsg_fet_on}")

    def _on_task_completed(self, task_id: str, result: Any) -> None:
        self.btn_apply_all.setEnabled(True)
        if task_id == "read_bms_cfg":
            summary, fets = result
            self._apply_bms_summary(summary)
            self._apply_fet_dict(fets)
        elif task_id.startswith("fet_") and isinstance(result, dict):
            self._apply_fet_dict(result)
        elif task_id == "export_gg":
            QMessageBox.information(self, "Backup Saved", f"Exported .gg.csv to:\n{result}")
        elif task_id == "import_gg":
            QMessageBox.information(
                self,
                "Import Complete",
                f"Applied {result.get('applied_count', 0)} parameter(s).\nBackup: {result.get('backup_path')}",
            )
            self._read_bms_config_and_fets()
        elif task_id == "apply_config" and isinstance(result, ApplyConfigurationReport):
            self.txt_apply_report.setPlainText("\n".join(result.messages))
            if result.bms_report and result.bms_report.readback_summary:
                self._apply_bms_summary(result.bms_report.readback_summary)
            self.configuration_applied.emit(result.success)
            self.tabs.setCurrentIndex(3)

    def _on_task_failed(self, task_id: str, err: str) -> None:
        self.btn_apply_all.setEnabled(True)
        self.txt_apply_report.setPlainText(f"[{task_id}] Failed:\n{err}")
        QMessageBox.warning(self, "Configuration Operation Failed", err)

    def _apply_bms_summary(self, s: BMSProtectionConfigSummary) -> None:
        self.lbl_cur_cuv.setText(f"Now: {s.cuv_threshold_v:.3f} V")
        self.lbl_cur_cov.setText(f"Now: {s.cov_threshold_v:.3f} V")
        self.lbl_cur_occ.setText(f"Now: {s.occ_threshold_a:.2f} A")
        self.lbl_cur_ocd1.setText(f"Now: {s.ocd1_threshold_a:.2f} A")
        self.lbl_cur_ocd2.setText(f"Now: {s.ocd2_threshold_a:.2f} A")
        self.lbl_cur_scd.setText(f"Now: {s.scd_threshold_a:.1f} A")
        self.lbl_cur_otc.setText(f"Now: {s.otc_threshold_c:.1f} °C")
        self.lbl_cur_otd.setText(f"Now: {s.otd_threshold_c:.1f} °C")
        self.lbl_cur_utc.setText(f"Now: {s.utc_threshold_c:.1f} °C")
        self.lbl_cur_utd.setText(f"Now: {s.utd_threshold_c:.1f} °C")

    def _apply_fet_dict(self, fets: Dict[str, Any]) -> None:
        self.lbl_fet_en_actual.setText(f"Actual FET_EN: {fets.get('fet_en')}")
        self.lbl_chg_actual.setText(f"Actual CHG_FET: {'ON' if fets.get('chg_fet_on') else 'OFF'}")
        self.lbl_dsg_actual.setText(f"Actual DSG_FET: {'ON' if fets.get('dsg_fet_on') else 'OFF'}")
        self.lbl_pchg_actual.setText(f"PCHG/PDSG: {fets.get('pchg_fet_on')}/{fets.get('pdsg_fet_on')}")
