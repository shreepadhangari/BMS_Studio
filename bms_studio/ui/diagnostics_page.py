"""Step 5 — Advanced Diagnostics, Address-Keyed BQ76952 DM Inspector, Latch Recovery, and Plugins."""

from __future__ import annotations

import platform
import sys
from typing import List

import pyqtgraph as pg
from PySide6 import QtCore
from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QComboBox,
    QFormLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPlainTextEdit,
    QTableWidget,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from bms_studio.core.application_manager import ApplicationManager
from bms_studio.ui.components import (
    PageHeader,
    configure_table,
    confirm_hazardous_action,
    make_button,
    make_numeric_item,
    make_text_item,
)
from bms_studio.ui.qt_bridge import AsyncTaskDispatcher


class DiagnosticsPage(QWidget):
    """Task-organized secondary workspace for Data Memory lookup, self-checks, latch reset, and plugins."""

    def __init__(self, app_mgr: ApplicationManager, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.app_mgr = app_mgr
        self._dispatcher = AsyncTaskDispatcher(self)
        self._dispatcher.completed.connect(self._on_task_completed)
        self._dispatcher.failed.connect(self._on_task_failed)

        root = QVBoxLayout(self)
        root.setContentsMargins(16, 12, 16, 12)
        root.setSpacing(10)

        header = PageHeader(
            "Diagnostics and System Tools",
            "Read-only BQ76952 Data Memory inspection, self-checks, latch recovery, and plugin inventory.",
        )
        root.addWidget(header)

        tabs = QTabWidget()
        root.addWidget(tabs, 1)

        tabs.addTab(self._build_dm_tab(), "Data Memory Inspector")
        tabs.addTab(self._build_hardware_diag_tab(), "Device Self-Checks and Latch Recovery")
        tabs.addTab(self._build_env_plugins_tab(), "Runtime Paths and Plugins")

    def _build_dm_tab(self) -> QWidget:
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.setContentsMargins(12, 12, 12, 12)
        lay.setSpacing(8)

        top = QHBoxLayout()
        top.addWidget(QLabel("Filter:"))
        self.ed_dm_query = QLineEdit()
        self.ed_dm_query.setPlaceholderText("Search by name, subclass, or hex address (e.g. CUV, 0x9275)...")
        self.ed_dm_query.returnPressed.connect(self.refresh_dm_catalog)
        self.ed_dm_query.textChanged.connect(self._filter_dm_local)
        top.addWidget(self.ed_dm_query, 1)

        self.btn_load_dm = make_button("Load DM Catalog", icon_name="search")
        self.btn_load_dm.clicked.connect(self.refresh_dm_catalog)
        top.addWidget(self.btn_load_dm)

        self.btn_read_selected_dm = make_button("Read Selected Register", variant="primary", icon_name="refresh")
        self.btn_read_selected_dm.clicked.connect(self._read_selected_dm_param)
        top.addWidget(self.btn_read_selected_dm)
        lay.addLayout(top)

        self.tbl_dm = QTableWidget(0, 8)
        self.tbl_dm.setHorizontalHeaderLabels(
            ["Address", "Class", "Subclass", "Parameter", "Access", "Unit", "Default", "Live Value"]
        )
        configure_table(self.tbl_dm, sortable=True, row_height=25)
        self.tbl_dm.setColumnWidth(0, 80)
        self.tbl_dm.setColumnWidth(3, 240)
        lay.addWidget(self.tbl_dm, 1)

        note = QLabel(
            "Inspector is read-only to prevent accidental Data Memory mutation. "
            "Use BMS Setup to apply validated thresholds or restore .gg.csv backups."
        )
        note.setObjectName("Caption")
        lay.addWidget(note)
        return w

    def _build_hardware_diag_tab(self) -> QWidget:
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.setContentsMargins(12, 12, 12, 12)
        lay.setSpacing(10)

        grp_tests = QGroupBox("Non-Destructive Device Diagnostics")
        t_row = QHBoxLayout(grp_tests)
        self.btn_diag_all = make_button("Run All 3 Instrument Self-Checks", variant="primary", icon_name="diagnostics")
        self.btn_diag_all.clicked.connect(self._run_all_diagnostics)
        t_row.addWidget(self.btn_diag_all)

        self.btn_bms_deep = make_button("BQ76952 DASTATUS / CAL1 / OTP Check")
        self.btn_bms_deep.clicked.connect(self._run_bms_deep_diag)
        t_row.addWidget(self.btn_bms_deep)
        t_row.addStretch(1)
        lay.addWidget(grp_tests)

        grp_latch = QGroupBox("BQ76952 Latch Recovery (Requires Physical Inspection)")
        l_row = QHBoxLayout(grp_latch)
        l_row.addWidget(QLabel("Target Latch:"))
        self.cmb_latch = QComboBox()
        self.cmb_latch.addItems(["SCDL", "OCDL", "PF", "CLEAR_ALARMS"])
        l_row.addWidget(self.cmb_latch)

        self.btn_recover_latch = make_button("Recover Selected Latch", variant="danger", icon_name="reset")
        self.btn_recover_latch.clicked.connect(self._recover_latch)
        l_row.addWidget(self.btn_recover_latch)
        l_row.addStretch(1)
        lay.addWidget(grp_latch)

        self.txt_diag_out = QPlainTextEdit()
        self.txt_diag_out.setReadOnly(True)
        self.txt_diag_out.setPlaceholderText("Diagnostic outputs, DASTATUS frames, and recovery reports appear here.")
        lay.addWidget(self.txt_diag_out, 1)
        return w

    def _build_env_plugins_tab(self) -> QWidget:
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.setContentsMargins(12, 12, 12, 12)
        lay.setSpacing(10)

        grp_env = QGroupBox("Runtime Environment and XDG Directories")
        f_env = QFormLayout(grp_env)
        f_env.addRow("Platform / Arch:", QLabel(f"{platform.system()} {platform.machine()}"))
        f_env.addRow("Python:", QLabel(sys.version.split()[0]))
        f_env.addRow("Qt / PyQtGraph:", QLabel(f"Qt {QtCore.__version__} / PyQtGraph {pg.__version__}"))
        for key, p in sorted(self.app_mgr.user_dirs.items()):
            lbl = QLabel(str(p))
            lbl.setObjectName("Readout")
            lbl.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
            f_env.addRow(f"{key}:", lbl)
        lay.addWidget(grp_env)

        grp_plug = QGroupBox("Registered Controllers, State Estimators, and Plugins")
        p_lay = QVBoxLayout(grp_plug)
        p_top = QHBoxLayout()
        self.btn_reload_plugins = make_button("Rescan models/plugins", icon_name="refresh")
        self.btn_reload_plugins.clicked.connect(self._reload_plugins)
        p_top.addWidget(self.btn_reload_plugins)
        p_top.addStretch(1)
        p_lay.addLayout(p_top)

        self.txt_plugins = QPlainTextEdit()
        self.txt_plugins.setReadOnly(True)
        p_lay.addWidget(self.txt_plugins)
        lay.addWidget(grp_plug, 1)

        self._refresh_plugin_summary()
        return w

    def refresh_dm_catalog(self) -> None:
        bms = self.app_mgr.devices.bms
        if not bms.is_connected or bms._dm is None:
            QMessageBox.information(self, "BQ76952 Not Connected", "Connect BQ76952 EVM in Connections first.")
            return
        query = self.ed_dm_query.text().strip() or None
        specs = bms._dm.list_parameters(query=query)
        self.tbl_dm.setSortingEnabled(False)
        self.tbl_dm.setRowCount(len(specs))
        for row, sp in enumerate(specs):
            it_addr = make_text_item(f"0x{sp.address:04X}")
            it_addr.setData(Qt.ItemDataRole.UserRole, sp.address)
            self.tbl_dm.setItem(row, 0, it_addr)
            self.tbl_dm.setItem(row, 1, make_text_item(sp.param_class))
            self.tbl_dm.setItem(row, 2, make_text_item(sp.subclass))
            self.tbl_dm.setItem(row, 3, make_text_item(sp.name))
            self.tbl_dm.setItem(row, 4, make_text_item(f"{sp.data_type} ({'RW' if sp.writable else 'RO'})"))
            self.tbl_dm.setItem(row, 5, make_text_item(sp.unit))
            self.tbl_dm.setItem(
                row,
                6,
                make_numeric_item(
                    str(sp.default),
                    sort_value=float(sp.default) if isinstance(sp.default, (int, float)) else None,
                ),
            )
            self.tbl_dm.setItem(row, 7, make_text_item("—"))
        self.tbl_dm.setSortingEnabled(True)

    def _filter_dm_local(self, query: str) -> None:
        if self.tbl_dm.rowCount() == 0:
            return
        q = query.strip().lower()
        for r in range(self.tbl_dm.rowCount()):
            txt = " ".join(
                self.tbl_dm.item(r, c).text().lower()
                for c in range(4)
                if self.tbl_dm.item(r, c)
            )
            self.tbl_dm.setRowHidden(r, bool(q) and q not in txt)

    def _read_selected_dm_param(self) -> None:
        bms = self.app_mgr.devices.bms
        if not bms.is_connected or bms._dm is None:
            return
        row = self.tbl_dm.currentRow()
        if row < 0:
            QMessageBox.information(self, "Select Row", "Select a Data Memory row to read.")
            return
        it_addr = self.tbl_dm.item(row, 0)
        if it_addr is None:
            return
        addr = int(it_addr.data(Qt.ItemDataRole.UserRole))
        # Key result by immutable register address so sorting never mis-updates rows
        self._dispatcher.run(f"read_dm:{addr}", lambda a=addr: bms._dm.read_parameter(a))

    def _run_all_diagnostics(self) -> None:
        self.txt_diag_out.setPlainText("Running diagnostics across Charger, Electronic Load, and BQ76952...")
        self._dispatcher.run("diag_all", self.app_mgr.devices.run_all_diagnostics)

    def _run_bms_deep_diag(self) -> None:
        bms = self.app_mgr.devices.bms
        if not bms.is_connected or bms._diag is None:
            QMessageBox.warning(self, "Not Connected", "Connect BQ76952 EVM first.")
            return
        self._dispatcher.run(
            "bms_deep",
            lambda: (bms._diag.run_diagnostics(), bms._diag.check_otp_readiness()),
        )

    def _recover_latch(self) -> None:
        bms = self.app_mgr.devices.bms
        if not bms.is_connected:
            QMessageBox.warning(self, "Not Connected", "Connect BQ76952 EVM first.")
            return
        action = self.cmb_latch.currentText()
        if not confirm_hazardous_action(
            self,
            "Confirm Latch Recovery",
            f"Confirm hardware fault condition has cleared and issue BQ76952 recovery '{action}'?",
        ):
            return
        if action == "CLEAR_ALARMS":
            self._dispatcher.run("latch_rec", bms.clear_alarms)
        else:
            self._dispatcher.run("latch_rec", lambda: bms.recover_latch(action, confirm=True))

    def _reload_plugins(self) -> None:
        found = self.app_mgr.plugins.discover_directory(self.app_mgr.user_dirs["models_dir"] / "plugins")
        self._refresh_plugin_summary()
        QMessageBox.information(
            self,
            "Plugin Discovery",
            f"Scan complete. Newly discovered: {found or 'none'}",
        )

    def _refresh_plugin_summary(self) -> None:
        lines = [
            "Registered Controllers:",
            "  " + ", ".join(self.app_mgr.controllers.list_names()),
            "",
            "Registered State Estimators:",
            "  " + ", ".join(self.app_mgr.estimators.list_names()),
            "",
            "Discovered External Plugins:",
            "  " + (", ".join(self.app_mgr.plugins.loaded_plugins) or "None"),
        ]
        self.txt_plugins.setPlainText("\n".join(lines))

    def _on_task_completed(self, task_id: str, result: object) -> None:
        if task_id.startswith("read_dm:"):
            addr = int(task_id.split(":")[1])
            val = getattr(result, "value", result)
            for row in range(self.tbl_dm.rowCount()):
                it = self.tbl_dm.item(row, 0)
                if it and int(it.data(Qt.ItemDataRole.UserRole)) == addr:
                    self.tbl_dm.setItem(row, 7, make_text_item(str(val)))
                    break
        elif task_id == "diag_all" and isinstance(result, dict):
            lines: List[str] = []
            for key, rep in result.items():
                lines.append(f"=== {key.upper()}: {rep.summary} ===")
                for chk in rep.checks:
                    lines.append(f"  [{chk.severity}] {chk.name}: {chk.detail}")
                lines.append("")
            self.txt_diag_out.setPlainText("\n".join(lines))
        elif task_id == "bms_deep":
            diag_rep, otp = result  # type: ignore[misc]
            lines = [
                f"Device: {diag_rep.device_info.device_number_hex}, FW={diag_rep.device_info.fw_version}",
                f"Address={diag_rep.address_hex}, CRC={diag_rep.crc_enabled}",
                f"CAL1 ADC={diag_rep.read_cal1}",
                f"DASTATUS5={diag_rep.dastatus5_raw_hex}",
                f"OTP Readiness={otp}",
            ]
            self.txt_diag_out.setPlainText("\n".join(lines))
        elif task_id == "latch_rec":
            self.txt_diag_out.setPlainText(f"Latch recovery result:\n{result}")

    def _on_task_failed(self, task_id: str, err: str) -> None:
        QMessageBox.warning(self, f"Diagnostics Error ({task_id})", err)
