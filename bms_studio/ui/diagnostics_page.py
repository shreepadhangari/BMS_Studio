"""Step 5 — Advanced Diagnostics, BQ76952 Data Memory Inspector, Latch Recovery & Plugins."""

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
    QHeaderView,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from bms_studio.core.application_manager import ApplicationManager
from bms_studio.ui.qt_bridge import AsyncTaskDispatcher


class DiagnosticsPage(QWidget):
    """Diagnostics, BQ76952 DM read-only inspector, latch clearance, and plugin/path tools."""

    def __init__(self, app_mgr: ApplicationManager, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.app_mgr = app_mgr
        self._dispatcher = AsyncTaskDispatcher(self)
        self._dispatcher.completed.connect(self._on_task_completed)
        self._dispatcher.failed.connect(self._on_task_failed)

        root = QVBoxLayout(self)
        root.setContentsMargins(16, 14, 16, 14)
        root.setSpacing(10)

        title = QLabel("STEP 5 — Advanced Diagnostics, Data Memory Inspector & Plugins")
        title.setObjectName("PageTitle")
        root.addWidget(title)

        tabs = QTabWidget()
        root.addWidget(tabs, 1)

        tabs.addTab(self._build_dm_tab(), "BQ76952 Data Memory Inspector")
        tabs.addTab(self._build_hardware_diag_tab(), "Device Diagnostics & Latch Recovery")
        tabs.addTab(self._build_env_plugins_tab(), "Paths, Runtime & Plugins")

    def _build_dm_tab(self) -> QWidget:
        w = QWidget()
        lay = QVBoxLayout(w)

        top = QHBoxLayout()
        top.addWidget(QLabel("Search (Name / Subclass / 0xAddr):"))
        self.ed_dm_query = QLineEdit()
        self.ed_dm_query.setPlaceholderText("e.g. CUV, COV, 0x9275, Protection...")
        self.ed_dm_query.returnPressed.connect(self.refresh_dm_catalog)
        top.addWidget(self.ed_dm_query, 1)

        self.btn_load_dm = QPushButton("Load / Filter DM Catalog")
        self.btn_load_dm.clicked.connect(self.refresh_dm_catalog)
        top.addWidget(self.btn_load_dm)

        self.btn_read_selected_dm = QPushButton("Read Selected Register from BQ76952")
        self.btn_read_selected_dm.setObjectName("PrimaryButton")
        self.btn_read_selected_dm.clicked.connect(self._read_selected_dm_param)
        top.addWidget(self.btn_read_selected_dm)
        lay.addLayout(top)

        self.tbl_dm = QTableWidget(0, 8)
        self.tbl_dm.setHorizontalHeaderLabels(
            ["Address", "Class", "Subclass", "Parameter", "Type", "Unit", "Default", "Live Value"]
        )
        self.tbl_dm.horizontalHeader().setSectionResizeMode(3, QHeaderView.ResizeMode.Stretch)
        self.tbl_dm.verticalHeader().setVisible(False)
        self.tbl_dm.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self.tbl_dm.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.tbl_dm.setAlternatingRowColors(True)
        lay.addWidget(self.tbl_dm, 1)

        note = QLabel(
            "Inspector is read-only to preserve IC safety configuration. Use Step 1 Apply Configuration "
            "or .gg.csv restore for audited Data Memory updates."
        )
        note.setStyleSheet("color: #94a3b8; font-size: 11px;")
        lay.addWidget(note)
        return w

    def _build_hardware_diag_tab(self) -> QWidget:
        w = QWidget()
        lay = QVBoxLayout(w)

        btn_row = QHBoxLayout()
        self.btn_diag_all = QPushButton("Run All 3 Instrument Self-Checks")
        self.btn_diag_all.setObjectName("PrimaryButton")
        self.btn_diag_all.clicked.connect(self._run_all_diagnostics)
        btn_row.addWidget(self.btn_diag_all)

        self.btn_bms_deep = QPushButton("BQ76952 DASTATUS / OTP Check")
        self.btn_bms_deep.clicked.connect(self._run_bms_deep_diag)
        btn_row.addWidget(self.btn_bms_deep)

        btn_row.addWidget(QLabel("Latch Recovery:"))
        self.cmb_latch = QComboBox()
        self.cmb_latch.addItems(["SCDL", "OCDL", "PF", "CLEAR_ALARMS"])
        btn_row.addWidget(self.cmb_latch)

        self.btn_recover_latch = QPushButton("Recover Selected Latch")
        self.btn_recover_latch.setObjectName("DangerButton")
        self.btn_recover_latch.clicked.connect(self._recover_latch)
        btn_row.addWidget(self.btn_recover_latch)
        btn_row.addStretch(1)
        lay.addLayout(btn_row)

        self.txt_diag_out = QPlainTextEdit()
        self.txt_diag_out.setReadOnly(True)
        self.txt_diag_out.setPlaceholderText("Diagnostic check results will appear here...")
        lay.addWidget(self.txt_diag_out, 1)
        return w

    def _build_env_plugins_tab(self) -> QWidget:
        w = QWidget()
        lay = QVBoxLayout(w)

        grp_env = QGroupBox("Runtime Environment & XDG Storage Paths")
        f_env = QFormLayout(grp_env)
        f_env.addRow("Platform / Arch:", QLabel(f"{platform.system()} {platform.machine()}"))
        f_env.addRow("Python:", QLabel(sys.version.split()[0]))
        f_env.addRow("Qt / PyQtGraph:", QLabel(f"Qt {QtCore.__version__} / PyQtGraph {pg.__version__}"))
        for key, p in sorted(self.app_mgr.user_dirs.items()):
            f_env.addRow(f"{key}:", QLabel(str(p)))
        lay.addWidget(grp_env)

        grp_plug = QGroupBox("Registered Controllers, Estimators & Plugins")
        p_lay = QVBoxLayout(grp_plug)
        p_top = QHBoxLayout()
        self.btn_reload_plugins = QPushButton("Discover Plugins in models/plugins")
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
            QMessageBox.information(self, "BQ76952 Not Connected", "Connect BQ76952 in Step 0 first.")
            return
        query = self.ed_dm_query.text().strip() or None
        specs = bms._dm.list_parameters(query=query)
        self.tbl_dm.setRowCount(len(specs))
        for row, sp in enumerate(specs):
            self.tbl_dm.setItem(row, 0, QTableWidgetItem(f"0x{sp.address:04X}"))
            self.tbl_dm.setItem(row, 1, QTableWidgetItem(sp.param_class))
            self.tbl_dm.setItem(row, 2, QTableWidgetItem(sp.subclass))
            self.tbl_dm.setItem(row, 3, QTableWidgetItem(sp.name))
            self.tbl_dm.setItem(row, 4, QTableWidgetItem(sp.data_type))
            self.tbl_dm.setItem(row, 5, QTableWidgetItem(sp.unit))
            self.tbl_dm.setItem(row, 6, QTableWidgetItem(str(sp.default)))
            self.tbl_dm.setItem(row, 7, QTableWidgetItem(""))

    def _read_selected_dm_param(self) -> None:
        bms = self.app_mgr.devices.bms
        if not bms.is_connected or bms._dm is None:
            return
        row = self.tbl_dm.currentRow()
        if row < 0:
            QMessageBox.information(self, "Select Row", "Select a Data Memory row to read.")
            return
        addr_hex = self.tbl_dm.item(row, 0).text()
        addr = int(addr_hex, 16)
        self._dispatcher.run(
            f"read_dm:{row}",
            lambda: bms._dm.read_parameter(addr),
        )

    def _run_all_diagnostics(self) -> None:
        self.txt_diag_out.setPlainText("Running diagnostics across Charger, Load, and BQ76952...")
        self._dispatcher.run("diag_all", self.app_mgr.devices.run_all_diagnostics)

    def _run_bms_deep_diag(self) -> None:
        bms = self.app_mgr.devices.bms
        if not bms.is_connected or bms._diag is None:
            QMessageBox.warning(self, "Not Connected", "Connect BQ76952 in Step 0 first.")
            return
        self._dispatcher.run(
            "bms_deep",
            lambda: (bms._diag.run_diagnostics(), bms._diag.check_otp_readiness()),
        )

    def _recover_latch(self) -> None:
        bms = self.app_mgr.devices.bms
        if not bms.is_connected:
            QMessageBox.warning(self, "Not Connected", "Connect BQ76952 in Step 0 first.")
            return
        action = self.cmb_latch.currentText()
        ans = QMessageBox.question(
            self,
            "Confirm Latch Recovery",
            f"Confirm hardware fault condition has been cleared and execute BQ76952 recovery '{action}'?",
        )
        if ans != QMessageBox.StandardButton.Yes:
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
            f"Plugin scan complete. Newly discovered: {found or 'none (using built-ins)'}",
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
            row = int(task_id.split(":")[1])
            val = getattr(result, "value", result)
            if 0 <= row < self.tbl_dm.rowCount():
                self.tbl_dm.setItem(row, 7, QTableWidgetItem(str(val)))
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
            self.txt_diag_out.setPlainText(f"Latch recovery completed:\n{result}")

    def _on_task_failed(self, task_id: str, err: str) -> None:
        QMessageBox.warning(self, f"Diagnostics Error ({task_id})", err)
