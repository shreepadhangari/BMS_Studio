"""Step 0 — Instrument Connections, Interface Discovery, and Structured Troubleshooting."""

from __future__ import annotations

from typing import Any, Dict, List

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QApplication,
    QCheckBox,
    QComboBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPlainTextEdit,
    QSpinBox,
    QSplitter,
    QTableWidget,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from bms_studio.core.application_manager import ApplicationManager
from bms_studio.hal.base_device import DeviceDiagnosticsReport
from bms_studio.ui.components import (
    AlertBanner,
    CollapsibleSection,
    InstrumentPanel,
    PageHeader,
    configure_table,
    make_button,
    make_text_item,
)
from bms_studio.ui.qt_bridge import AsyncTaskDispatcher
from bms_studio.ui.themes import apply_table_item_tone


class ConnectionPage(QWidget):
    """Step 0 workspace for discovering, connecting, and troubleshooting all three devices."""

    step0_readiness_changed = Signal(bool)

    def __init__(self, app_mgr: ApplicationManager, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.app_mgr = app_mgr
        self._dispatcher = AsyncTaskDispatcher(self)
        self._dispatcher.completed.connect(self._on_task_completed)
        self._dispatcher.failed.connect(self._on_task_failed)
        self._last_commands: List[str] = []

        root = QVBoxLayout(self)
        root.setContentsMargins(16, 12, 16, 12)
        root.setSpacing(10)

        # Header + toolbar
        header = PageHeader(
            "Instrument Connections",
            "Verify serial, HID, and I2C communication links before configuring protection limits.",
        )
        self.chk_sim = QCheckBox("Simulation Mode")
        self.chk_sim.setToolTip("Use coupled ECM battery and virtual instruments instead of physical USB/I2C hardware")
        self.chk_sim.setChecked(self.app_mgr.devices.simulation_mode)
        self.chk_sim.toggled.connect(self._on_sim_toggled)
        header.add_action(self.chk_sim)

        self.btn_refresh = make_button("Discover", icon_name="refresh", tooltip="Scan serial ports and I2C buses")
        self.btn_refresh.clicked.connect(self.refresh_interfaces)
        header.add_action(self.btn_refresh)

        self.btn_connect_all = make_button(
            "Connect All",
            variant="primary",
            icon_name="connections",
            tooltip="Connect Charger, Electronic Load, and BQ76952 safely with outputs disabled",
        )
        self.btn_connect_all.clicked.connect(self.connect_all)
        header.add_action(self.btn_connect_all)

        self.btn_disconnect_all = make_button("Disconnect All")
        self.btn_disconnect_all.clicked.connect(self.disconnect_all)
        header.add_action(self.btn_disconnect_all)
        root.addWidget(header)

        # Compact status banner
        self.status_banner = AlertBanner()
        root.addWidget(self.status_banner)

        # Three aligned Instrument Panels
        cards_row = QHBoxLayout()
        cards_row.setSpacing(12)

        # 1. Programmable Charger
        self.charger_card = InstrumentPanel("Programmable Charger", "OWON SPE6103 (USB Serial SCPI)")
        self.cmb_charger_port = QComboBox()
        self.cmb_charger_port.setEditable(True)
        self.cmb_charger_port.addItem("Auto-detect (CH34x)")
        self.spin_charger_baud = QSpinBox()
        self.spin_charger_baud.setRange(9600, 921600)
        self.spin_charger_baud.setValue(115200)
        self.charger_card.config_form.addRow("Serial Port:", self.cmb_charger_port)
        self.charger_card.config_form.addRow("Baudrate:", self.spin_charger_baud)
        self.charger_card.btn_connect.clicked.connect(self.connect_charger)
        self.charger_card.btn_disconnect.clicked.connect(lambda: self._disconnect_one("charger"))
        self.charger_card.btn_diagnose.clicked.connect(lambda: self.run_diagnostics("charger"))
        cards_row.addWidget(self.charger_card, 1)

        # 2. Electronic Load
        self.load_card = InstrumentPanel("Electronic Load", "Atorch DL24P (USB HID 0x0483:0x5750)")
        self.cmb_load_backend = QComboBox()
        self.cmb_load_backend.addItems(["auto", "linux_hidraw", "windows_hid", "hidapi", "libusb"])
        self.spin_load_addr = QSpinBox()
        self.spin_load_addr.setRange(0, 255)
        self.spin_load_addr.setValue(1)
        self.load_card.config_form.addRow("HID Backend:", self.cmb_load_backend)
        self.load_card.config_form.addRow("Device Addr:", self.spin_load_addr)
        self.load_card.btn_connect.clicked.connect(self.connect_load)
        self.load_card.btn_disconnect.clicked.connect(lambda: self._disconnect_one("load"))
        self.load_card.btn_diagnose.clicked.connect(lambda: self.run_diagnostics("load"))
        cards_row.addWidget(self.load_card, 1)

        # 3. TI BQ76952 EVM
        self.bms_card = InstrumentPanel("TI BQ76952 EVM", "Battery Monitor and Protector (I2C)")
        self.cmb_bms_bus = QComboBox()
        self.cmb_bms_bus.setEditable(True)
        self.cmb_bms_bus.addItems(["1", "0", "2", "10"])
        self.edit_bms_addr = QLineEdit("0x08")
        self.chk_bms_crc = QCheckBox("Wire CRC-8 (0x07)")
        self.bms_card.config_form.addRow("I2C Bus (/dev/i2c-*):", self.cmb_bms_bus)
        self.bms_card.config_form.addRow("7-bit Address:", self.edit_bms_addr)
        self.bms_card.config_form.addRow("Framing:", self.chk_bms_crc)
        self.bms_card.btn_connect.clicked.connect(self.connect_bms)
        self.bms_card.btn_disconnect.clicked.connect(lambda: self._disconnect_one("bms"))
        self.bms_card.btn_diagnose.clicked.connect(lambda: self.run_diagnostics("bms"))
        cards_row.addWidget(self.bms_card, 1)

        root.addLayout(cards_row)

        # Collapsible Diagnostics & Communication Log Drawer
        self.diag_drawer = CollapsibleSection(
            "Troubleshooting Diagnostics and Communication Trace",
            expanded=False,
        )
        self.cmb_log_filter = QComboBox()
        self.cmb_log_filter.addItems(["All Devices", "charger", "load", "bms"])
        self.cmb_log_filter.currentTextChanged.connect(lambda _: self.refresh_comm_logs())
        self.btn_refresh_logs = make_button("Refresh Trace", icon_name="refresh")
        self.btn_refresh_logs.clicked.connect(self.refresh_comm_logs)
        self.btn_copy_cmds = make_button("Copy CLI Commands")
        self.btn_copy_cmds.setEnabled(False)
        self.btn_copy_cmds.clicked.connect(self._copy_commands)

        self.diag_drawer.header_right.addWidget(QLabel("Trace Filter:"))
        self.diag_drawer.header_right.addWidget(self.cmb_log_filter)
        self.diag_drawer.header_right.addWidget(self.btn_refresh_logs)
        self.diag_drawer.header_right.addWidget(self.btn_copy_cmds)

        diag_tabs = QTabWidget()

        # Tab A: Structured troubleshooting checks + expandable raw detail
        tab_struct = QWidget()
        ts_lay = QVBoxLayout(tab_struct)
        ts_lay.setContentsMargins(6, 6, 6, 6)
        splitter = QSplitter(Qt.Orientation.Horizontal)
        self.tbl_diag = QTableWidget(0, 5)
        self.tbl_diag.setHorizontalHeaderLabels(["Device", "Check", "Severity", "Finding", "Suggested Action"])
        configure_table(self.tbl_diag, sortable=True)
        splitter.addWidget(self.tbl_diag)

        self.txt_diag = QPlainTextEdit()
        self.txt_diag.setReadOnly(True)
        self.txt_diag.setPlaceholderText("Technical diagnostics summary and Linux recovery commands appear here.")
        splitter.addWidget(self.txt_diag)
        splitter.setStretchFactor(0, 3)
        splitter.setStretchFactor(1, 2)
        ts_lay.addWidget(splitter)
        diag_tabs.addTab(tab_struct, "Structured Diagnostics")

        # Tab B: Raw TX/RX communication log
        tab_raw = QWidget()
        tr_lay = QVBoxLayout(tab_raw)
        tr_lay.setContentsMargins(6, 6, 6, 6)
        self.txt_comm_log = QPlainTextEdit()
        self.txt_comm_log.setReadOnly(True)
        self.txt_comm_log.setPlaceholderText("Raw TX / RX / Error communication frames appear here.")
        tr_lay.addWidget(self.txt_comm_log)
        diag_tabs.addTab(tab_raw, "Raw Communication Trace")

        self.diag_drawer.content_layout.addWidget(diag_tabs)
        self.diag_drawer.setMaximumHeight(310)
        root.addWidget(self.diag_drawer, 1)

        self.refresh_interfaces()
        self.refresh_cards()

    def _on_sim_toggled(self, checked: bool) -> None:
        self.app_mgr.set_simulation_mode(checked)
        self.refresh_cards()
        self.refresh_comm_logs()

    def _charger_kwargs(self) -> Dict[str, Any]:
        port_txt = self.cmb_charger_port.currentText().strip()
        port = None if (not port_txt or port_txt.startswith("Auto")) else port_txt.split(" ")[0]
        return {
            "port": port,
            "baudrate": self.spin_charger_baud.value(),
        }

    def _load_kwargs(self) -> Dict[str, Any]:
        return {
            "backend_name": self.cmb_load_backend.currentText(),
            "device_address": self.spin_load_addr.value(),
            "enforce_derating": True,
        }

    def _bms_kwargs(self) -> Dict[str, Any]:
        try:
            bus = int(self.cmb_bms_bus.currentText().strip())
        except ValueError:
            bus = 1
        try:
            addr = int(self.edit_bms_addr.text().strip(), 0)
        except ValueError:
            addr = 0x08
        return {
            "bus": bus,
            "address": addr,
            "crc_enabled": self.chk_bms_crc.isChecked(),
            "cell_count": self.app_mgr.active_battery.series_cells,
            "sense_resistor_mohm": self.app_mgr.active_battery.sense_resistor_mohm,
        }

    def refresh_interfaces(self) -> None:
        self.cmb_charger_port.clear()
        self.cmb_charger_port.addItem("Auto-detect (CH34x)")
        for p in self.app_mgr.devices.charger.list_available_interfaces():
            tag = " [CH34x]" if p.get("likely_owon_ch34x") else ""
            self.cmb_charger_port.addItem(f"{p['interface']} ({p['description']}){tag}")

        i2c_nodes = self.app_mgr.devices.bms.list_available_interfaces()
        if i2c_nodes:
            self.cmb_bms_bus.clear()
            for n in i2c_nodes:
                if n["bus"] >= 0:
                    self.cmb_bms_bus.addItem(str(n["bus"]))

    def connect_charger(self) -> None:
        kw = self._charger_kwargs()
        self.charger_card.set_busy(True)
        self._dispatcher.run("connect_charger", lambda: self.app_mgr.devices.connect_charger(**kw))

    def connect_load(self) -> None:
        kw = self._load_kwargs()
        self.load_card.set_busy(True)
        self._dispatcher.run("connect_load", lambda: self.app_mgr.devices.connect_load(**kw))

    def connect_bms(self) -> None:
        kw = self._bms_kwargs()
        self.bms_card.set_busy(True)
        self._dispatcher.run("connect_bms", lambda: self.app_mgr.devices.connect_bms(**kw))

    def connect_all(self) -> None:
        c_kw = self._charger_kwargs()
        l_kw = self._load_kwargs()
        b_kw = self._bms_kwargs()
        self.btn_connect_all.setEnabled(False)
        for card in (self.charger_card, self.load_card, self.bms_card):
            card.set_busy(True)
        self._dispatcher.run(
            "connect_all",
            lambda: self.app_mgr.devices.connect_all(
                charger_kwargs=c_kw,
                load_kwargs=l_kw,
                bms_kwargs=b_kw,
            ),
        )

    def disconnect_all(self) -> None:
        self._dispatcher.run("disconnect_all", lambda: self.app_mgr.devices.disconnect_all(safe_shutdown=True))

    def _disconnect_one(self, which: str) -> None:
        adapter = getattr(self.app_mgr.devices, which)
        self._dispatcher.run(f"disconnect_{which}", lambda: adapter.disconnect(safe_shutdown=True))

    def run_diagnostics(self, which: str) -> None:
        adapter = getattr(self.app_mgr.devices, which)
        self.diag_drawer.set_expanded(True)
        self._dispatcher.run(f"diag_{which}", adapter.run_diagnostics)

    def _on_task_completed(self, task_id: str, result: Any) -> None:
        self.btn_connect_all.setEnabled(True)
        self.app_mgr.test_engine.sync_connection_state()
        self.refresh_cards()
        self.refresh_comm_logs()

        if task_id == "connect_all" and hasattr(result, "errors") and result.errors:
            err_lines = "\n".join(f"- {k}: {v}" for k, v in result.errors.items())
            self.txt_diag.setPlainText(f"Connect All reported device errors:\n{err_lines}")
            self.status_banner.update_conditions(
                [f"Connection failed ({k}): {v}" for k, v in result.errors.items()],
                critical=True,
            )
            self.diag_drawer.set_expanded(True)
        elif task_id.startswith("diag_") and isinstance(result, DeviceDiagnosticsReport):
            self._display_diagnostics(result)

    def _on_task_failed(self, task_id: str, err: str) -> None:
        self.btn_connect_all.setEnabled(True)
        self.app_mgr.test_engine.sync_connection_state()
        self.refresh_cards()
        self.refresh_comm_logs()
        self.txt_diag.setPlainText(
            f"[{task_id}] Error:\n{err}\n\nRun Diagnose on the affected instrument card for causes and fixes."
        )
        self.status_banner.update_conditions([f"{task_id}: {err}"], critical=True)
        self.diag_drawer.set_expanded(True)

    def _display_diagnostics(self, rep: DeviceDiagnosticsReport) -> None:
        self.tbl_diag.setSortingEnabled(False)
        self.tbl_diag.setRowCount(len(rep.checks))
        lines = [
            f"Device: {rep.device_name} ({rep.timestamp_utc})",
            f"Summary: {rep.summary}",
            "",
        ]
        for r_idx, chk in enumerate(rep.checks):
            sev = chk.severity
            tone_kind = "ok" if sev in ("OK", "INFO") and chk.passed else ("warn" if sev == "WARNING" else "err")
            self.tbl_diag.setItem(r_idx, 0, make_text_item(rep.device_name))
            self.tbl_diag.setItem(r_idx, 1, make_text_item(chk.name))
            it_sev = make_text_item(sev)
            apply_table_item_tone(it_sev, tone_kind)
            self.tbl_diag.setItem(r_idx, 2, it_sev)
            self.tbl_diag.setItem(r_idx, 3, make_text_item(chk.detail))
            self.tbl_diag.setItem(r_idx, 4, make_text_item(chk.remediation or "No action needed"))

            lines.append(f"[{sev}] {chk.name}: {chk.detail}")
            if chk.remediation:
                lines.append(f"  Suggested action: {chk.remediation}")

        self.tbl_diag.setSortingEnabled(True)
        if rep.suggested_commands:
            lines.append("\nLinux Diagnostic Commands:")
            lines.extend(f"  $ {cmd}" for cmd in rep.suggested_commands)
            self._last_commands = list(rep.suggested_commands)
            self.btn_copy_cmds.setEnabled(True)
        self.txt_diag.setPlainText("\n".join(lines))
        self.diag_drawer.set_expanded(True)

    def _copy_commands(self) -> None:
        if not self._last_commands:
            return
        cb = QApplication.clipboard()
        if cb is not None:
            cb.setText("\n".join(self._last_commands))

    def refresh_cards(self) -> None:
        statuses = self.app_mgr.devices.get_all_statuses()
        self.charger_card.apply_status(statuses["charger"])
        self.load_card.apply_status(statuses["load"])
        self.bms_card.apply_status(statuses["bms"])

        ready = self.app_mgr.devices.is_step0_ready()
        if ready:
            self.status_banner.update_conditions([], critical=False)
        else:
            missing = [name for name, st in statuses.items() if st.state.value not in ("Connected", "Communication Warning")]
            if missing and not self.app_mgr.devices.simulation_mode:
                self.status_banner.update_conditions([], critical=False)
        self.step0_readiness_changed.emit(ready)

    def refresh_comm_logs(self) -> None:
        filt = self.cmb_log_filter.currentText()
        entries = []
        targets = ("charger", "load", "bms") if filt == "All Devices" else (filt,)
        for key in targets:
            adapter = getattr(self.app_mgr.devices, key)
            entries.extend(adapter.get_comm_logs(limit=80))
        entries.sort(key=lambda e: e.timestamp_utc)
        lines = [f"[{e.timestamp_utc}] [{e.device.upper()}] {e.direction}: {e.message}" for e in entries[-120:]]
        self.txt_comm_log.setPlainText("\n".join(lines))
