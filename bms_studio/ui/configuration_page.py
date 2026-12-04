"""Step 1 — Battery Pack, BQ76952 Protections/FETs, Data Memory, and Cross-Device Validation."""

from __future__ import annotations

from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QComboBox,
    QDoubleSpinBox,
    QFileDialog,
    QFormLayout,
    QFrame,
    QGridLayout,
    QGroupBox,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPlainTextEdit,
    QScrollArea,
    QSpinBox,
    QTableWidget,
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
from bms_studio.ui.components import (
    AlertBanner,
    PageHeader,
    StatusBadge,
    bit,
    configure_table,
    confirm_hazardous_action,
    make_button,
    make_double_spin,
    make_int_spin,
    make_numeric_item,
    make_text_item,
)
from bms_studio.ui.qt_bridge import AsyncTaskDispatcher
from bms_studio.ui.themes import apply_table_item_tone, apply_tone


class ConfigurationPage(QWidget):
    """Step 1 configuration workspace comparing hardware readbacks against staged targets."""

    configuration_applied = Signal(bool)

    def __init__(self, app_mgr: ApplicationManager, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self.app_mgr = app_mgr
        self._dispatcher = AsyncTaskDispatcher(self)
        self._dispatcher.completed.connect(self._on_task_completed)
        self._dispatcher.failed.connect(self._on_task_failed)

        self._loading_ui = False
        self._dirty_pending = False
        self._last_bms_summary: Optional[BMSProtectionConfigSummary] = None
        self._last_fet_requested: str = "None"
        self._last_fet_commanded: str = "None"
        self._bms_status_badges: Dict[str, StatusBadge] = {}
        self._bms_hw_labels: Dict[str, QLabel] = {}
        self._bms_spinboxes: Dict[str, QDoubleSpinBox] = {}
        self._bms_quantized_notes: Dict[str, str] = {}

        root = QVBoxLayout(self)
        root.setContentsMargins(16, 12, 16, 12)
        root.setSpacing(10)

        # Header & primary action
        header = PageHeader(
            "BMS and Protection Setup",
            "Configure cell envelope, BQ76952 protections, FET controls, and charger/load margins.",
        )
        self.btn_apply_all = make_button(
            "Apply Configuration",
            variant="primary",
            icon_name="check",
            tooltip="Program BQ76952, Charger, and Load limits and verify hardware readbacks",
        )
        self.btn_apply_all.clicked.connect(self.apply_configuration)
        header.add_action(self.btn_apply_all)
        root.addWidget(header)

        # Dedicated profile toolbar prevents button crowding at narrow widths
        prof_bar = QFrame()
        prof_bar.setObjectName("PanelSubtle")
        pb_row = QHBoxLayout(prof_bar)
        pb_row.setContentsMargins(10, 6, 10, 6)
        pb_row.setSpacing(8)
        pb_row.addWidget(QLabel("Pack Profile:"))
        self.cmb_bat_profile = QComboBox()
        self.cmb_bat_profile.setMinimumWidth(190)
        self.cmb_bat_profile.addItems(self.app_mgr.profiles.list_battery_profiles())
        self.cmb_bat_profile.setCurrentText(self.app_mgr.active_battery.name)
        self.cmb_bat_profile.currentTextChanged.connect(self._on_select_battery_profile)
        pb_row.addWidget(self.cmb_bat_profile)

        self.btn_save_bat = make_button("Save Profile", icon_name="save")
        self.btn_save_bat.clicked.connect(self._save_battery_profile)
        pb_row.addWidget(self.btn_save_bat)

        self.btn_export_bundle = make_button("Export Setup", icon_name="export")
        self.btn_export_bundle.clicked.connect(self._export_bundle)
        pb_row.addWidget(self.btn_export_bundle)

        self.btn_import_bundle = make_button("Import Setup", icon_name="import")
        self.btn_import_bundle.clicked.connect(self._import_bundle)
        pb_row.addWidget(self.btn_import_bundle)
        pb_row.addStretch(1)
        root.addWidget(prof_bar)

        # Unapplied edits notice
        self.dirty_banner = AlertBanner()
        root.addWidget(self.dirty_banner)

        # Tabs
        self.tabs = QTabWidget()
        root.addWidget(self.tabs, 1)

        self._build_battery_tab()
        self._build_bms_tab()
        self._build_data_memory_tab()
        self._build_instruments_tab()
        self._build_validation_tab()

        self.load_from_profiles(self.app_mgr.active_battery, self.app_mgr.active_protection)
        self._set_dirty(False)
        self.refresh_validation_table()

    # ── Tab 0: Battery Pack ──────────────────────────────────────────

    def _build_battery_tab(self) -> None:
        tab = QWidget()
        layout = QGridLayout(tab)
        layout.setContentsMargins(12, 12, 12, 12)
        layout.setSpacing(12)

        grp_cells = QGroupBox("Pack Architecture and Voltage Envelope")
        f1 = QFormLayout(grp_cells)
        self.cmb_chem = QComboBox()
        self.cmb_chem.addItems(["NMC", "LFP", "LCO"])
        self.cmb_chem.currentTextChanged.connect(lambda _: self._on_draft_edited())
        self.spin_cells = make_int_spin(3, 16, value=4, description="Active series cell count (BQ76952 Vcell Mode mask)")
        self.spin_cells.valueChanged.connect(self._recompute_pack_voltages)

        self.spn_cell_nom = make_double_spin(1.0, 5.0, decimals=3, step=0.05, suffix=" V")
        self.spn_cell_max = make_double_spin(2.0, 5.0, decimals=3, step=0.05, suffix=" V")
        self.spn_cell_min = make_double_spin(1.0, 4.5, decimals=3, step=0.05, suffix=" V")
        for w in (self.spn_cell_nom, self.spn_cell_max, self.spn_cell_min):
            w.valueChanged.connect(self._recompute_pack_voltages)

        self.spn_pack_nom = make_double_spin(3.0, 80.0, decimals=2, step=0.5, suffix=" V")
        self.spn_pack_max = make_double_spin(3.0, 80.0, decimals=2, step=0.5, suffix=" V")
        self.spn_pack_min = make_double_spin(3.0, 80.0, decimals=2, step=0.5, suffix=" V")
        self.spn_cap_ah = make_double_spin(0.1, 500.0, decimals=2, step=0.5, suffix=" Ah")
        self.spn_r_sense = make_double_spin(0.1, 100.0, decimals=2, step=0.1, suffix=" mOhm")

        f1.addRow("Chemistry:", self.cmb_chem)
        f1.addRow("Series Cells:", self.spin_cells)
        f1.addRow("Nominal Cell Voltage:", self.spn_cell_nom)
        f1.addRow("Max Cell Voltage:", self.spn_cell_max)
        f1.addRow("Min Cell Voltage:", self.spn_cell_min)
        f1.addRow("Nominal Pack Voltage:", self.spn_pack_nom)
        f1.addRow("Max Pack Voltage:", self.spn_pack_max)
        f1.addRow("Min Pack Voltage:", self.spn_pack_min)
        f1.addRow("Nominal Capacity:", self.spn_cap_ah)
        f1.addRow("BMS Shunt Resistor:", self.spn_r_sense)

        grp_curr = QGroupBox("Current and Thermal Operating Envelope")
        f2 = QFormLayout(grp_curr)
        self.spn_max_chg_i = make_double_spin(0.1, 50.0, decimals=2, step=0.5, suffix=" A")
        self.spn_max_dsg_i = make_double_spin(0.1, 50.0, decimals=2, step=0.5, suffix=" A")
        self.spn_min_chg_t = make_double_spin(-40.0, 60.0, decimals=1, step=1.0, suffix=" °C")
        self.spn_max_chg_t = make_double_spin(0.0, 100.0, decimals=1, step=1.0, suffix=" °C")
        self.spn_min_dsg_t = make_double_spin(-40.0, 60.0, decimals=1, step=1.0, suffix=" °C")
        self.spn_max_dsg_t = make_double_spin(0.0, 100.0, decimals=1, step=1.0, suffix=" °C")

        f2.addRow("Max Charge Current:", self.spn_max_chg_i)
        f2.addRow("Max Discharge Current:", self.spn_max_dsg_i)
        f2.addRow("Min Charge Temp:", self.spn_min_chg_t)
        f2.addRow("Max Charge Temp:", self.spn_max_chg_t)
        f2.addRow("Min Discharge Temp:", self.spn_min_dsg_t)
        f2.addRow("Max Discharge Temp:", self.spn_max_dsg_t)

        for w in (
            self.spn_pack_nom,
            self.spn_pack_max,
            self.spn_pack_min,
            self.spn_cap_ah,
            self.spn_r_sense,
            self.spn_max_chg_i,
            self.spn_max_dsg_i,
            self.spn_min_chg_t,
            self.spn_max_chg_t,
            self.spn_min_dsg_t,
            self.spn_max_dsg_t,
        ):
            w.valueChanged.connect(self._on_draft_edited)

        layout.addWidget(grp_cells, 0, 0)
        layout.addWidget(grp_curr, 0, 1)
        layout.setRowStretch(1, 1)
        self.tabs.addTab(tab, "Battery Pack")

    # ── Tab 1: BQ76952 Protections & FET Matrix ──────────────────────

    def _build_bms_tab(self) -> None:
        tab = QWidget()
        layout = QVBoxLayout(tab)
        layout.setContentsMargins(12, 12, 12, 12)
        layout.setSpacing(10)

        # 1. FET Control Interface (Requested vs Commanded vs Actual Hardware State)
        grp_fet = QGroupBox("BQ76952 FET State Matrix and Subcommand Control")
        f_lay = QVBoxLayout(grp_fet)

        self.tbl_fets = QTableWidget(5, 4)
        self.tbl_fets.setHorizontalHeaderLabels(["FET Channel", "Requested Action", "Commanded", "Actual Hardware State"])
        configure_table(self.tbl_fets, sortable=False, row_height=26)
        self.tbl_fets.setFixedHeight(154)
        self.tbl_fets.setColumnWidth(0, 100)
        self.tbl_fets.setColumnWidth(1, 170)
        self.tbl_fets.setColumnWidth(2, 165)

        self._fet_badges: Dict[str, StatusBadge] = {}
        self._fet_req_labels: Dict[str, QLabel] = {}
        self._fet_cmd_labels: Dict[str, QLabel] = {}
        for row_idx, chan in enumerate(("FET_EN", "CHG_FET", "DSG_FET", "PCHG_FET", "PDSG_FET")):
            self.tbl_fets.setItem(row_idx, 0, make_text_item(chan))
            lbl_req = QLabel("Autonomous")
            lbl_req.setContentsMargins(6, 0, 6, 0)
            lbl_cmd = QLabel("None")
            lbl_cmd.setContentsMargins(6, 0, 6, 0)
            badge = StatusBadge("Unknown", "idle")
            cell_wrap = QWidget()
            cw_lay = QHBoxLayout(cell_wrap)
            cw_lay.setContentsMargins(6, 2, 6, 2)
            cw_lay.addWidget(badge)
            cw_lay.addStretch(1)
            self._fet_req_labels[chan] = lbl_req
            self._fet_cmd_labels[chan] = lbl_cmd
            self._fet_badges[chan] = badge
            self.tbl_fets.setCellWidget(row_idx, 1, lbl_req)
            self.tbl_fets.setCellWidget(row_idx, 2, lbl_cmd)
            self.tbl_fets.setCellWidget(row_idx, 3, cell_wrap)
        f_lay.addWidget(self.tbl_fets)

        fet_btns = QHBoxLayout()
        b_read_fet = make_button("Read Hardware State", icon_name="refresh")
        b_read_fet.clicked.connect(self._read_bms_config_and_fets)
        b_all_on = make_button("Enable All FETs (0x0096)", variant="warning")
        b_all_on.setToolTip("Requires operator confirmation; energizes CHG and DSG drivers")
        b_all_on.clicked.connect(lambda: self._fet_action("all_on"))
        b_all_off = make_button("Disable All FETs (0x0095)", variant="danger")
        b_all_off.clicked.connect(lambda: self._fet_action("all_off"))
        b_chg_off = make_button("Disable CHG / PCHG")
        b_chg_off.clicked.connect(lambda: self._fet_action("chg_off"))
        b_dsg_off = make_button("Disable DSG / PDSG")
        b_dsg_off.clicked.connect(lambda: self._fet_action("dsg_off"))
        b_clr_alm = make_button("Clear Alarms")
        b_clr_alm.clicked.connect(lambda: self._fet_action("clear_alarms"))
        for b in (b_read_fet, b_all_on, b_all_off, b_chg_off, b_dsg_off, b_clr_alm):
            fet_btns.addWidget(b)
        fet_btns.addStretch(1)
        f_lay.addLayout(fet_btns)
        layout.addWidget(grp_fet)

        # 2. Structured Voltage/Current/Temp Protection Editor (Current HW | New Value | Range | Status)
        grp_prot = QGroupBox("Protection Thresholds (Hardware Readback vs New Target)")
        p_lay = QVBoxLayout(grp_prot)
        p_lay.setSpacing(6)

        prot_hdr = QHBoxLayout()
        btn_read_bms = make_button("Read Existing BQ76952 Settings", icon_name="refresh")
        btn_read_bms.clicked.connect(self._read_bms_config_and_fets)
        prot_hdr.addWidget(btn_read_bms)
        prot_hdr.addStretch(1)
        lbl_quant_note = QLabel("Note: BQ76952 register quantization steps (e.g., 50.6 mV voltage, 3.3 ms delay) are reported on Apply.")
        lbl_quant_note.setObjectName("Caption")
        prot_hdr.addWidget(lbl_quant_note)
        p_lay.addLayout(prot_hdr)

        prot_scroll = QScrollArea()
        prot_scroll.setFrameShape(QFrame.Shape.NoFrame)
        prot_scroll.setWidgetResizable(True)
        prot_body = QWidget()
        grid = QGridLayout(prot_body)
        grid.setContentsMargins(0, 2, 6, 2)
        grid.setHorizontalSpacing(12)
        grid.setVerticalSpacing(6)
        for col_idx, col_title in enumerate(("Parameter", "Hardware Value", "New Value", "Permitted Range", "Change Status")):
            lbl = QLabel(col_title)
            lbl.setObjectName("Caption")
            grid.addWidget(lbl, 0, col_idx)

        self.spn_bms_cuv = make_double_spin(1.01, 4.05, decimals=3, step=0.05, suffix=" V")
        self.spn_bms_cuv_del = make_double_spin(3.3, 6755.0, decimals=1, step=100.0, suffix=" ms")
        self.spn_bms_cov = make_double_spin(1.01, 5.46, decimals=3, step=0.05, suffix=" V")
        self.spn_bms_cov_del = make_double_spin(3.3, 6755.0, decimals=1, step=100.0, suffix=" ms")
        self.spn_bms_occ = make_double_spin(1.0, 124.0, decimals=2, step=1.0, suffix=" A")
        self.spn_bms_ocd1 = make_double_spin(1.0, 200.0, decimals=2, step=1.0, suffix=" A")
        self.spn_bms_ocd2 = make_double_spin(1.0, 200.0, decimals=2, step=1.0, suffix=" A")
        self.spn_bms_scd = make_double_spin(10.0, 500.0, decimals=1, step=10.0, suffix=" A")
        self.spn_bms_otc = make_double_spin(-40.0, 120.0, decimals=1, step=1.0, suffix=" °C")
        self.spn_bms_otd = make_double_spin(-40.0, 120.0, decimals=1, step=1.0, suffix=" °C")
        self.spn_bms_utc = make_double_spin(-40.0, 120.0, decimals=1, step=1.0, suffix=" °C")
        self.spn_bms_utd = make_double_spin(-40.0, 120.0, decimals=1, step=1.0, suffix=" °C")

        param_rows: List[Tuple[str, str, QDoubleSpinBox, str]] = [
            ("cuv", "CUV Undervoltage (V/cell)", self.spn_bms_cuv, "1.01 – 4.05 V"),
            ("cuv_del", "CUV Delay", self.spn_bms_cuv_del, "3.3 – 6755 ms"),
            ("cov", "COV Overvoltage (V/cell)", self.spn_bms_cov, "1.01 – 5.46 V"),
            ("cov_del", "COV Delay", self.spn_bms_cov_del, "3.3 – 6755 ms"),
            ("occ", "OCC Charge Overcurrent", self.spn_bms_occ, "1 – 124 A"),
            ("ocd1", "OCD1 Discharge Tier 1", self.spn_bms_ocd1, "1 – 200 A"),
            ("ocd2", "OCD2 Discharge Tier 2", self.spn_bms_ocd2, "1 – 200 A"),
            ("scd", "SCD Short Circuit", self.spn_bms_scd, "10 – 500 A"),
            ("otc", "OTC Charge Overtemp", self.spn_bms_otc, "-40 – 120 °C"),
            ("otd", "OTD Discharge Overtemp", self.spn_bms_otd, "-40 – 120 °C"),
            ("utc", "UTC Charge Undertemp", self.spn_bms_utc, "-40 – 120 °C"),
            ("utd", "UTD Discharge Undertemp", self.spn_bms_utd, "-40 – 120 °C"),
        ]
        for r_idx, (key, title, spin, rng_txt) in enumerate(param_rows, start=1):
            spin.setMinimumHeight(26)
            lbl_hw = QLabel("Unread")
            lbl_hw.setObjectName("Readout")
            lbl_rng = QLabel(rng_txt)
            lbl_rng.setObjectName("Caption")
            badge = StatusBadge("Pending read", "idle")
            self._bms_hw_labels[key] = lbl_hw
            self._bms_spinboxes[key] = spin
            self._bms_status_badges[key] = badge

            spin.valueChanged.connect(lambda _v=0.0, k=key: self._on_bms_param_changed(k))
            grid.addWidget(QLabel(title), r_idx, 0)
            grid.addWidget(lbl_hw, r_idx, 1)
            grid.addWidget(spin, r_idx, 2)
            grid.addWidget(lbl_rng, r_idx, 3)
            grid.addWidget(badge, r_idx, 4)

        prot_scroll.setWidget(prot_body)
        p_lay.addWidget(prot_scroll, 1)
        layout.addWidget(grp_prot, 1)

        self.tabs.addTab(tab, "Protections")

    # ── Tab 2: Data Memory & .gg.csv Backups ─────────────────────────

    def _build_data_memory_tab(self) -> None:
        tab = QWidget()
        layout = QVBoxLayout(tab)
        layout.setContentsMargins(12, 12, 12, 12)
        layout.setSpacing(8)

        bar = QHBoxLayout()
        bar.addWidget(QLabel("Search Data Memory:"))
        self.ed_dm_filter = QLineEdit()
        self.ed_dm_filter.setPlaceholderText("Filter by parameter name, subclass, or 0xAddress...")
        self.ed_dm_filter.textChanged.connect(self._filter_dm_table)
        bar.addWidget(self.ed_dm_filter, 1)

        btn_load = make_button("Load Parameter Catalog", icon_name="search")
        btn_load.clicked.connect(self._populate_dm_table)
        bar.addWidget(btn_load)

        btn_read_sel = make_button("Read Selected", icon_name="refresh")
        btn_read_sel.clicked.connect(self._read_selected_dm_row)
        bar.addWidget(btn_read_sel)

        btn_export_gg = make_button("Backup .gg.csv", icon_name="export")
        btn_export_gg.clicked.connect(self._export_gg_csv)
        bar.addWidget(btn_export_gg)

        btn_import_gg = make_button("Restore .gg.csv", icon_name="import")
        btn_import_gg.clicked.connect(self._import_gg_csv)
        bar.addWidget(btn_import_gg)
        layout.addLayout(bar)

        self.tbl_cfg_dm = QTableWidget(0, 8)
        self.tbl_cfg_dm.setHorizontalHeaderLabels(
            ["Address", "Class", "Subclass", "Parameter", "Type", "Unit", "Default", "Live Hardware Value"]
        )
        configure_table(self.tbl_cfg_dm, sortable=True)
        layout.addWidget(self.tbl_cfg_dm, 1)
        self.tabs.addTab(tab, "Data Memory")

    # ── Tab 3: Charger & Electronic Load Limits ──────────────────────

    def _build_instruments_tab(self) -> None:
        tab = QWidget()
        layout = QGridLayout(tab)
        layout.setContentsMargins(12, 12, 12, 12)
        layout.setSpacing(12)

        grp_chg = QGroupBox("OWON SPE6103 Charger Limits (0–60 V, 0–10 A, 300 W)")
        fc = QFormLayout(grp_chg)
        self.spn_chg_v = make_double_spin(0.0, 60.0, decimals=3, step=0.5, suffix=" V")
        self.spn_chg_i = make_double_spin(0.0, 10.0, decimals=3, step=0.25, suffix=" A")
        self.spn_chg_ovp = make_double_spin(0.0, 61.0, decimals=3, step=0.5, suffix=" V")
        self.spn_chg_ocp = make_double_spin(0.0, 10.1, decimals=3, step=0.25, suffix=" A")
        lbl_chg_otp = QLabel("Unsupported by hardware SCPI (read-only trip flag only)")
        lbl_chg_otp.setObjectName("Caption")
        fc.addRow("Output Voltage Limit:", self.spn_chg_v)
        fc.addRow("Output Current Limit:", self.spn_chg_i)
        fc.addRow("OVP Trip Threshold:", self.spn_chg_ovp)
        fc.addRow("OCP Trip Threshold:", self.spn_chg_ocp)
        fc.addRow("Thermal OTP Threshold:", lbl_chg_otp)

        grp_ld = QGroupBox("Atorch DL24P Electronic Load Limits (200 V, 20 A, 180 W SOA)")
        fl = QFormLayout(grp_ld)
        self.spn_ld_uvp = make_double_spin(0.0, 200.0, decimals=2, step=0.2, suffix=" V")
        self.spn_ld_ovp = make_double_spin(0.0, 200.0, decimals=2, step=0.5, suffix=" V")
        self.spn_ld_ocp = make_double_spin(0.0, 20.0, decimals=2, step=0.5, suffix=" A")
        self.spn_ld_opp = make_double_spin(0.0, 180.0, decimals=1, step=5.0, suffix=" W")
        self.spn_ld_mos_otp = make_double_spin(25.0, 100.0, decimals=1, step=5.0, suffix=" °C")
        self.spn_ld_ext_otp = make_double_spin(0.0, 120.0, decimals=1, step=5.0, suffix=" °C")
        fl.addRow("Discharge UVP Cutoff:", self.spn_ld_uvp)
        fl.addRow("OVP Limit:", self.spn_ld_ovp)
        fl.addRow("OCP Limit:", self.spn_ld_ocp)
        fl.addRow("OPP Limit:", self.spn_ld_opp)
        fl.addRow("MOSFET OTP:", self.spn_ld_mos_otp)
        fl.addRow("External NTC OTP:", self.spn_ld_ext_otp)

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
            self.spn_ld_ext_otp,
        ):
            sp.valueChanged.connect(self._on_draft_edited)

        layout.addWidget(grp_chg, 0, 0)
        layout.addWidget(grp_ld, 0, 1)
        layout.setRowStretch(1, 1)
        self.tabs.addTab(tab, "Charger and Load")

    # ── Tab 4: Cross-Device Protection Validation ────────────────────

    def _build_validation_tab(self) -> None:
        tab = QWidget()
        layout = QVBoxLayout(tab)
        layout.setContentsMargins(12, 12, 12, 12)
        layout.setSpacing(8)

        hdr = QHBoxLayout()
        self.lbl_coord_summary = QLabel("Coordination Status: Pending")
        self.lbl_coord_summary.setObjectName("SectionTitle")
        self.coord_badge = StatusBadge("Validating", "info")
        hdr.addWidget(self.coord_badge)
        hdr.addWidget(self.lbl_coord_summary, 1)
        layout.addLayout(hdr)

        self.tbl_coord = QTableWidget(0, 6)
        self.tbl_coord.setHorizontalHeaderLabels(
            ["Parameter", "Battery Limit", "BQ76952 Limit", "Instrument Limit", "Status", "Explanation"]
        )
        configure_table(self.tbl_coord, sortable=False)
        layout.addWidget(self.tbl_coord, 2)

        lbl_rep = QLabel("Hardware Apply and Verification Report")
        lbl_rep.setObjectName("SectionTitle")
        layout.addWidget(lbl_rep)
        self.txt_apply_report = QPlainTextEdit()
        self.txt_apply_report.setReadOnly(True)
        self.txt_apply_report.setMaximumHeight(165)
        self.txt_apply_report.setPlaceholderText(
            "Click 'Apply Configuration' to program BQ76952, Charger, and Load and verify readbacks."
        )
        layout.addWidget(self.txt_apply_report, 1)
        self.tabs.addTab(tab, "Validation")

    # ── Profile Loading & Draft Management ───────────────────────────

    def _set_dirty(self, dirty: bool) -> None:
        self._dirty_pending = dirty
        if dirty:
            self.dirty_banner.update_conditions(
                ["Configuration modified in editor — click 'Apply Configuration' to write limits to instruments."],
                critical=False,
            )
        else:
            self.dirty_banner.update_conditions([], critical=False)

    def _on_draft_edited(self) -> None:
        if self._loading_ui:
            return
        self._set_dirty(True)
        self.refresh_validation_table()

    def _on_bms_param_changed(self, key: str) -> None:
        self._update_single_bms_badge(key)
        self._on_draft_edited()

    def _update_single_bms_badge(self, key: str) -> None:
        badge = self._bms_status_badges.get(key)
        lbl_hw = self._bms_hw_labels.get(key)
        spin = self._bms_spinboxes.get(key)
        if not badge or not lbl_hw or not spin:
            return
        hw_val = self._read_hw_summary_value(key)
        if hw_val is None:
            badge.set_status("Edited (HW unread)" if self._dirty_pending else "Pending read", "info" if self._dirty_pending else "idle")
            return
        if abs(hw_val - spin.value()) <= 0.002:
            badge.set_status("Synced", "ok")
        elif key in self._bms_quantized_notes:
            badge.set_status("Quantized", "warn", tooltip=self._bms_quantized_notes[key])
        else:
            badge.set_status("Modified", "warn")

    def _read_hw_summary_value(self, key: str) -> Optional[float]:
        s = self._last_bms_summary
        if s is None:
            return None
        return {
            "cuv": s.cuv_threshold_v,
            "cuv_del": s.cuv_delay_ms,
            "cov": s.cov_threshold_v,
            "cov_del": s.cov_delay_ms,
            "occ": s.occ_threshold_a,
            "ocd1": s.ocd1_threshold_a,
            "ocd2": s.ocd2_threshold_a,
            "scd": s.scd_threshold_a,
            "otc": s.otc_threshold_c,
            "otd": s.otd_threshold_c,
            "utc": s.utc_threshold_c,
            "utd": s.utd_threshold_c,
        }.get(key)

    def _recompute_pack_voltages(self) -> None:
        if self._loading_ui:
            return
        n = self.spin_cells.value()
        for sp in (self.spn_pack_nom, self.spn_pack_max, self.spn_pack_min):
            sp.blockSignals(True)
        self.spn_pack_nom.setValue(round(n * self.spn_cell_nom.value(), 2))
        self.spn_pack_max.setValue(round(n * self.spn_cell_max.value(), 2))
        self.spn_pack_min.setValue(round(n * self.spn_cell_min.value(), 2))
        for sp in (self.spn_pack_nom, self.spn_pack_max, self.spn_pack_min):
            sp.blockSignals(False)
        self._on_draft_edited()

    def load_from_profiles(self, bat: BatteryProfile, prot: ProtectionProfile) -> None:
        self._loading_ui = True
        try:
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
        finally:
            self._loading_ui = False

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
        """Purely validate staged parameters without side-effect writes to running engines."""
        bat, prot = self.build_profiles_from_ui()
        rep = validate_cross_device_limits(bat, prot)

        self.lbl_coord_summary.setText(rep.summary)
        tone_kind = "ok" if rep.overall_status == "Valid" else ("warn" if rep.overall_status == "Warning" else "err")
        self.coord_badge.set_status(rep.overall_status, tone_kind)
        apply_tone(self.lbl_coord_summary, tone_kind)

        self.tbl_coord.setRowCount(len(rep.rows))
        for r_idx, row in enumerate(rep.rows):
            vals = [row.parameter, row.battery_limit, row.bms_limit, row.instrument_limit, row.status, row.explanation]
            for c_idx, txt in enumerate(vals):
                it = make_text_item(txt)
                if c_idx == 4:
                    row_tone = "ok" if txt == "Valid" else ("warn" if txt == "Warning" else "err")
                    apply_table_item_tone(it, row_tone)
                self.tbl_coord.setItem(r_idx, c_idx, it)

    def _on_select_battery_profile(self, name: str) -> None:
        if not name:
            return
        try:
            bat = self.app_mgr.profiles.load_battery_profile(name)
            prot = ProtectionProfile(**{
                "name": self.app_mgr.active_protection.name,
                "display_name": self.app_mgr.active_protection.display_name,
                "bms": BMSProtectionProfile(**vars(self.app_mgr.active_protection.bms)),
                "charger": ChargerProtectionProfile(
                    voltage_limit_v=min(60.0, bat.max_pack_voltage_v),
                    ovp_limit_v=min(61.0, round(bat.max_pack_voltage_v + 0.7, 2)),
                    current_limit_a=min(10.0, bat.max_charge_current_a),
                    ocp_limit_a=min(10.1, round(min(10.0, bat.max_charge_current_a) + 0.5, 2)),
                ),
                "load": LoadProtectionProfile(
                    uvp_cutoff_v=bat.min_pack_voltage_v,
                    ovp_limit_v=min(200.0, round(bat.max_pack_voltage_v + 1.5, 2)),
                    ocp_limit_a=min(20.0, bat.max_discharge_current_a),
                    opp_limit_w=self.app_mgr.active_protection.load.opp_limit_w,
                    mos_otp_c=self.app_mgr.active_protection.load.mos_otp_c,
                    ext_otp_c=self.app_mgr.active_protection.load.ext_otp_c,
                ),
                "software": self.app_mgr.active_protection.software,
            })
            self.load_from_profiles(bat, prot)
            self._set_dirty(True)
            self.refresh_validation_table()
        except Exception as exc:
            QMessageBox.warning(self, "Profile Load Error", str(exc))

    def _save_battery_profile(self) -> None:
        bat, prot = self.build_profiles_from_ui()
        path = self.app_mgr.profiles.save_battery_profile(bat)
        self.app_mgr.update_profiles(battery=bat, protection=prot)
        self._set_dirty(False)
        QMessageBox.information(self, "Profile Saved", f"Battery profile saved to:\n{path}")

    def _export_bundle(self) -> None:
        bat, prot = self.build_profiles_from_ui()
        path_str, _ = QFileDialog.getSaveFileName(
            self,
            "Export Setup Profile",
            str(self.app_mgr.user_dirs["config_dir"] / f"{bat.name}_setup.yaml"),
            "YAML (*.yaml);;JSON (*.json)",
        )
        if not path_str:
            return
        self.app_mgr.profiles.save_setup_bundle(
            Path(path_str),
            SetupBundleProfile(name=Path(path_str).stem, battery=bat, protection=prot),
        )

    def _import_bundle(self) -> None:
        path_str, _ = QFileDialog.getOpenFileName(
            self,
            "Import Setup Profile",
            str(self.app_mgr.user_dirs["config_dir"]),
            "Setup Files (*.yaml *.yml *.json)",
        )
        if not path_str:
            return
        try:
            bundle = self.app_mgr.profiles.load_setup_bundle(Path(path_str))
            self.load_from_profiles(bundle.battery, bundle.protection)
            self._set_dirty(True)
            self.refresh_validation_table()
        except Exception as exc:
            QMessageBox.warning(self, "Import Error", str(exc))

    # ── Hardware Actions ─────────────────────────────────────────────

    def _read_bms_config_and_fets(self) -> None:
        if not self.app_mgr.devices.bms.is_connected:
            QMessageBox.warning(self, "Not Connected", "Connect BQ76952 EVM in Connections first.")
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
            QMessageBox.warning(self, "Not Connected", "Connect BQ76952 EVM in Connections first.")
            return
        if action == "all_on":
            if not confirm_hazardous_action(
                self,
                "Confirm Enable All FETs (0x0096)",
                "Enabling both CHG and DSG FETs closes battery pack power paths.\n"
                "Verify polarity and charger/load idle state before proceeding.",
            ):
                return

        req_map = {
            "all_on": ("Enable CHG/DSG/PCHG/PDSG", "ALL_FETS_ON (0x0096)"),
            "all_off": ("Disable All FETs", "ALL_FETS_OFF (0x0095)"),
            "chg_off": ("Disable CHG + PCHG", "CHG_PCHG_OFF (0x0094)"),
            "dsg_off": ("Disable DSG + PDSG", "DSG_PDSG_OFF (0x0093)"),
            "clear_alarms": ("Clear latched alarms", "CLEAR_ALARMS"),
        }
        req_txt, cmd_txt = req_map[action]
        for chan in self._fet_req_labels:
            self._fet_req_labels[chan].setText(req_txt)
            self._fet_cmd_labels[chan].setText(f"Sending {cmd_txt}...")

        bms = self.app_mgr.devices.bms
        fn_map = {
            "all_on": lambda: bms.all_fets_on(confirm=True),
            "all_off": bms.all_fets_off,
            "chg_off": bms.chg_pchg_off,
            "dsg_off": bms.dsg_pdsg_off,
            "clear_alarms": lambda: (bms.clear_alarms(), bms.get_fet_status())[1],
        }
        self._dispatcher.run(f"fet_{action}", fn_map[action])

    def _populate_dm_table(self) -> None:
        bms = self.app_mgr.devices.bms
        if not bms.is_connected or bms._dm is None:
            QMessageBox.information(self, "BQ76952 Not Connected", "Connect BQ76952 EVM first to inspect Data Memory.")
            return
        specs = bms._dm.list_parameters()
        self.tbl_cfg_dm.setSortingEnabled(False)
        self.tbl_cfg_dm.setRowCount(len(specs))
        for r_idx, sp in enumerate(specs):
            it_addr = make_text_item(f"0x{sp.address:04X}")
            it_addr.setData(Qt.ItemDataRole.UserRole, sp.address)
            self.tbl_cfg_dm.setItem(r_idx, 0, it_addr)
            self.tbl_cfg_dm.setItem(r_idx, 1, make_text_item(sp.param_class))
            self.tbl_cfg_dm.setItem(r_idx, 2, make_text_item(sp.subclass))
            self.tbl_cfg_dm.setItem(r_idx, 3, make_text_item(sp.name))
            self.tbl_cfg_dm.setItem(r_idx, 4, make_text_item(f"{sp.data_type} ({'RW' if sp.writable else 'RO'})"))
            self.tbl_cfg_dm.setItem(r_idx, 5, make_text_item(sp.unit))
            self.tbl_cfg_dm.setItem(r_idx, 6, make_numeric_item(str(sp.default), sort_value=float(sp.default) if isinstance(sp.default, (int, float)) else None))
            self.tbl_cfg_dm.setItem(r_idx, 7, make_text_item("—"))
        self.tbl_cfg_dm.setSortingEnabled(True)
        self._filter_dm_table(self.ed_dm_filter.text())

    def _filter_dm_table(self, query: str) -> None:
        q = query.strip().lower()
        for r in range(self.tbl_cfg_dm.rowCount()):
            txt = " ".join(
                self.tbl_cfg_dm.item(r, c).text().lower()
                for c in range(4)
                if self.tbl_cfg_dm.item(r, c)
            )
            self.tbl_cfg_dm.setRowHidden(r, bool(q) and q not in txt)

    def _read_selected_dm_row(self) -> None:
        bms = self.app_mgr.devices.bms
        if not bms.is_connected or bms._dm is None:
            return
        row = self.tbl_cfg_dm.currentRow()
        if row < 0:
            QMessageBox.information(self, "No Row Selected", "Select a Data Memory row to read.")
            return
        it_addr = self.tbl_cfg_dm.item(row, 0)
        if it_addr is None:
            return
        addr = int(it_addr.data(Qt.ItemDataRole.UserRole))
        self._dispatcher.run(f"cfg_read_dm:{addr}", lambda a=addr: bms._dm.read_parameter(a))

    def _export_gg_csv(self) -> None:
        if not self.app_mgr.devices.bms.is_connected:
            QMessageBox.warning(self, "Not Connected", "Connect BQ76952 EVM first.")
            return
        path_str, _ = QFileDialog.getSaveFileName(
            self,
            "Export BQ76952 .gg.csv Backup",
            str(self.app_mgr.user_dirs["backups_dir"] / "bq76952_backup.gg.csv"),
            "GG CSV (*.gg.csv *.csv)",
        )
        if not path_str:
            return
        self._dispatcher.run("export_gg", lambda: self.app_mgr.devices.bms.backup_configuration(path_str))

    def _import_gg_csv(self) -> None:
        if not self.app_mgr.devices.bms.is_connected:
            QMessageBox.warning(self, "Not Connected", "Connect BQ76952 EVM first.")
            return
        path_str, _ = QFileDialog.getOpenFileName(
            self,
            "Import BQ76952 .gg.csv",
            str(self.app_mgr.user_dirs["backups_dir"]),
            "GG CSV (*.gg.csv *.csv)",
        )
        if not path_str:
            return
        dry = self.app_mgr.devices.bms.restore_configuration(path_str, dry_run=True)
        n_chg = dry.get("changed_count", 0)
        if confirm_hazardous_action(
            self,
            "Confirm .gg.csv Restore",
            f"Dry-run detected {n_chg} changed Data Memory parameter(s).\n"
            "An automatic pre-write backup will be saved before writing.\n\nApply changes now?",
        ):
            self._dispatcher.run("import_gg", lambda: self.app_mgr.devices.bms.restore_configuration(path_str, dry_run=False))

    def apply_configuration(self) -> None:
        bat, prot = self.build_profiles_from_ui()
        self.btn_apply_all.setEnabled(False)
        self.txt_apply_report.setPlainText("Applying configuration and verifying hardware readbacks...")
        self._bms_quantized_notes.clear()
        self._dispatcher.run(
            "apply_config",
            lambda: self.app_mgr.apply_configuration_to_instruments(bat, prot),
        )

    def update_snapshot(self, snap: SystemSnapshot) -> None:
        if snap.bms_connection in ("Connected", "Communication Warning"):
            self._apply_fet_dict(
                {
                    "fet_en": snap.fet_en,
                    "chg_fet_on": snap.chg_fet_on,
                    "dsg_fet_on": snap.dsg_fet_on,
                    "pchg_fet_on": snap.pchg_fet_on,
                    "pdsg_fet_on": snap.pdsg_fet_on,
                }
            )
        else:
            self._apply_fet_dict({})

    def _on_task_completed(self, task_id: str, result: Any) -> None:
        self.btn_apply_all.setEnabled(True)
        if task_id == "read_bms_cfg":
            summary, fets = result
            self._apply_bms_summary(summary)
            self._apply_fet_dict(fets)
        elif task_id.startswith("fet_") and isinstance(result, dict):
            cmd_done = task_id.replace("fet_", "").upper()
            for chan in self._fet_cmd_labels:
                self._fet_cmd_labels[chan].setText(f"Sent {cmd_done}")
            self._apply_fet_dict(result)
        elif task_id.startswith("cfg_read_dm:"):
            addr = int(task_id.split(":")[1])
            val = getattr(result, "value", result)
            for r in range(self.tbl_cfg_dm.rowCount()):
                it = self.tbl_cfg_dm.item(r, 0)
                if it and int(it.data(Qt.ItemDataRole.UserRole)) == addr:
                    self.tbl_cfg_dm.setItem(r, 7, make_text_item(str(val)))
                    break
        elif task_id == "export_gg":
            QMessageBox.information(self, "Backup Saved", f"Exported .gg.csv backup to:\n{result}")
        elif task_id == "import_gg":
            QMessageBox.information(
                self,
                "Import Complete",
                f"Applied {result.get('applied_count', 0)} parameter(s).\nBackup saved: {result.get('backup_path')}",
            )
            self._read_bms_config_and_fets()
        elif task_id == "apply_config" and isinstance(result, ApplyConfigurationReport):
            self.txt_apply_report.setPlainText("\n".join(result.messages))
            if result.bms_report:
                for disc in result.bms_report.discrepancies:
                    for key_hint in ("cuv", "cov", "occ", "ocd1", "ocd2", "scd"):
                        if key_hint.upper() in disc.parameter.upper():
                            self._bms_quantized_notes[key_hint] = disc.note
                if result.bms_report.readback_summary:
                    self._apply_bms_summary(result.bms_report.readback_summary)
            if result.success:
                self._set_dirty(False)
            self.configuration_applied.emit(result.success)
            self.tabs.setCurrentIndex(4)

    def _on_task_failed(self, task_id: str, err: str) -> None:
        self.btn_apply_all.setEnabled(True)
        self.txt_apply_report.setPlainText(f"[{task_id}] Failed:\n{err}")
        QMessageBox.warning(self, "Configuration Operation Failed", err)

    def _apply_bms_summary(self, s: BMSProtectionConfigSummary) -> None:
        self._last_bms_summary = s
        pairs = {
            "cuv": f"{s.cuv_threshold_v:.3f} V",
            "cuv_del": f"{s.cuv_delay_ms:.1f} ms",
            "cov": f"{s.cov_threshold_v:.3f} V",
            "cov_del": f"{s.cov_delay_ms:.1f} ms",
            "occ": f"{s.occ_threshold_a:.2f} A",
            "ocd1": f"{s.ocd1_threshold_a:.2f} A",
            "ocd2": f"{s.ocd2_threshold_a:.2f} A",
            "scd": f"{s.scd_threshold_a:.1f} A",
            "otc": f"{s.otc_threshold_c:.1f} °C",
            "otd": f"{s.otd_threshold_c:.1f} °C",
            "utc": f"{s.utc_threshold_c:.1f} °C",
            "utd": f"{s.utd_threshold_c:.1f} °C",
        }
        for key, text in pairs.items():
            if key in self._bms_hw_labels:
                self._bms_hw_labels[key].setText(text)
            self._update_single_bms_badge(key)

    def _apply_fet_dict(self, fets: Dict[str, Any]) -> None:
        mapping = {
            "FET_EN": fets.get("fet_en"),
            "CHG_FET": fets.get("chg_fet_on"),
            "DSG_FET": fets.get("dsg_fet_on"),
            "PCHG_FET": fets.get("pchg_fet_on"),
            "PDSG_FET": fets.get("pdsg_fet_on"),
        }
        for chan, val in mapping.items():
            badge = self._fet_badges[chan]
            if val is None:
                badge.set_status("Unknown", "idle")
            elif val:
                badge.set_status("On", "ok")
            else:
                badge.set_status("Off", "warn" if chan in ("FET_EN", "CHG_FET", "DSG_FET") else "idle")
