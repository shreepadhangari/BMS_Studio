"""Step 0 — Device Connection, Interface Discovery, and Troubleshooting Dashboard."""

from __future__ import annotations

from typing import Any, Dict, Optional

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QApplication,
    QCheckBox,
    QComboBox,
    QFormLayout,
    QFrame,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPlainTextEdit,
    QPushButton,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from bms_studio.core.application_manager import ApplicationManager
from bms_studio.hal.base_device import ConnectionState, ConnectionStatus, DeviceDiagnosticsReport
from bms_studio.ui.qt_bridge import AsyncTaskDispatcher
from bms_studio.ui.theme import status_pill_style


class _DeviceCard(QFrame):
    """Individual connection and diagnostics card for one instrument."""

    def __init__(self, title: str, subtitle: str, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("Card")
        self._layout = QVBoxLayout(self)
        self._layout.setContentsMargins(12, 12, 12, 12)
        self._layout.setSpacing(8)

        hdr = QHBoxLayout()
        title_box = QVBoxLayout()
        lbl_t = QLabel(title)
        lbl_t.setStyleSheet("font-size: 15px; font-weight: 700; color: #f8fafc;")
        lbl_sub = QLabel(subtitle)
        lbl_sub.setStyleSheet("font-size: 11px; color: #94a3b8;")
        title_box.addWidget(lbl_t)
        title_box.addWidget(lbl_sub)
        hdr.addLayout(title_box)
        hdr.addStretch(1)

        self.state_pill = QLabel("Disconnected")
        self.state_pill.setStyleSheet(status_pill_style("idle"))
        hdr.addWidget(self.state_pill)
        self._layout.addLayout(hdr)

        self.config_form = QFormLayout()
        self.config_form.setSpacing(6)
        self._layout.addLayout(self.config_form)

        self.lbl_iface = QLabel("Interface: —")
        self.lbl_iface.setWordWrap(True)
        self.lbl_ident = QLabel("Identification: —")
        self.lbl_ident.setWordWrap(True)
        self.lbl_health = QLabel("Health: Not connected")
        self.lbl_health.setWordWrap(True)
        self.lbl_last_ok = QLabel("Last Communication: —")
        self.lbl_last_ok.setStyleSheet("font-size: 11px; color: #94a3b8;")

        for lbl in (self.lbl_iface, self.lbl_ident, self.lbl_health, self.lbl_last_ok):
            self._layout.addWidget(lbl)

        self._layout.addStretch(1)

        btn_row = QHBoxLayout()
        self.btn_connect = QPushButton("Connect")
        self.btn_connect.setObjectName("PrimaryButton")
        self.btn_disconnect = QPushButton("Disconnect")
        self.btn_disconnect.setEnabled(False)
        self.btn_diagnose = QPushButton("Diagnose")
        btn_row.addWidget(self.btn_connect)
        btn_row.addWidget(self.btn_disconnect)
        btn_row.addWidget(self.btn_diagnose)
        self._layout.addLayout(btn_row)

    def apply_status(self, st: ConnectionStatus) -> None:
        self.state_pill.setText(st.state.value)
        if st.state == ConnectionState.CONNECTED:
            self.state_pill.setStyleSheet(status_pill_style("ok"))
        elif st.state in (ConnectionState.CONNECTING, ConnectionState.COMM_WARNING):
            self.state_pill.setStyleSheet(status_pill_style("warn"))
        elif st.state == ConnectionState.COMM_ERROR:
            self.state_pill.setStyleSheet(status_pill_style("err"))
        else:
            self.state_pill.setStyleSheet(status_pill_style("idle"))

        sim_note = " [SIM]" if st.simulated else ""
        self.lbl_iface.setText(f"Interface: {st.interface or 'Auto'}{sim_note}")
        self.lbl_ident.setText(
            f"ID: {st.identity.display_text()}" if st.identity else "ID: —"
        )
        self.lbl_health.setText(f"Health: {st.health_summary}")
        self.lbl_last_ok.setText(f"Last OK: {st.last_success_utc or '—'}")
        connected = st.state in (ConnectionState.CONNECTED, ConnectionState.COMM_WARNING)
        self.btn_connect.setEnabled(not connected)
        self.btn_disconnect.setEnabled(connected)


class ConnectionPage(QWidget):
    """Step 0 dashboard: hardware/simulation connections, interface discovery, and diagnostics."""

    step0_readiness_changed = Signal(bool)

    def __init__(self, app_mgr: ApplicationManager, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.app_mgr = app_mgr
        self._dispatcher = AsyncTaskDispatcher(self)
        self._dispatcher.completed.connect(self._on_task_completed)
        self._dispatcher.failed.connect(self._on_task_failed)
        self._last_commands: list[str] = []

        root = QVBoxLayout(self)
        root.setContentsMargins(16, 14, 16, 14)
        root.setSpacing(12)

        # Header + toolbar
        top = QHBoxLayout()
        title = QLabel("STEP 0 — Instrument Connections & Diagnostics")
        title.setObjectName("PageTitle")
        top.addWidget(title)
        top.addStretch(1)

        self.chk_sim = QCheckBox("Simulation Mode (Coupled Mock Hardware)")
        self.chk_sim.setChecked(self.app_mgr.devices.simulation_mode)
        self.chk_sim.toggled.connect(self._on_sim_toggled)
        top.addWidget(self.chk_sim)

        self.btn_refresh = QPushButton("Discover Interfaces")
        self.btn_refresh.clicked.connect(self.refresh_interfaces)
        top.addWidget(self.btn_refresh)

        self.btn_connect_all = QPushButton("Connect All")
        self.btn_connect_all.setObjectName("SuccessButton")
        self.btn_connect_all.clicked.connect(self.connect_all)
        top.addWidget(self.btn_connect_all)

        self.btn_disconnect_all = QPushButton("Disconnect All")
        self.btn_disconnect_all.clicked.connect(self.disconnect_all)
        top.addWidget(self.btn_disconnect_all)
        root.addLayout(top)

        # Readiness / Simulation banner
        self.banner = QLabel("Connect all three instruments (or enable Simulation Mode) to proceed to Step 1.")
        self.banner.setStyleSheet(
            "background-color: #16202e; border: 1px solid #334155; border-radius: 6px; padding: 8px 12px; font-weight: 600;"
        )
        root.addWidget(self.banner)

        # Three Device Cards
        cards_row = QHBoxLayout()
        cards_row.setSpacing(12)

        # Charger card
        self.charger_card = _DeviceCard("Programmable Charger", "OWON SPE6103 (USB Serial SCPI)")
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
        cards_row.addWidget(self.charger_card)

        # Electronic load card
        self.load_card = _DeviceCard("Electronic Load", "Atorch DL24P (USB HID 0x0483:0x5750)")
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
        cards_row.addWidget(self.load_card)

        # BQ76952 card
        self.bms_card = _DeviceCard("TI BQ76952 EVM", "Battery Monitor & Protector (Linux I²C)")
        self.cmb_bms_bus = QComboBox()
        self.cmb_bms_bus.setEditable(True)
        self.cmb_bms_bus.addItems(["1", "0", "2", "10"])
        self.edit_bms_addr = QLineEdit("0x08")
        self.chk_bms_crc = QCheckBox("Wire CRC-8 (0x07)")
        self.bms_card.config_form.addRow("I²C Bus (/dev/i2c-*):", self.cmb_bms_bus)
        self.bms_card.config_form.addRow("7-bit I²C Addr:", self.edit_bms_addr)
        self.bms_card.config_form.addRow("Framing:", self.chk_bms_crc)
        self.bms_card.btn_connect.clicked.connect(self.connect_bms)
        self.bms_card.btn_disconnect.clicked.connect(lambda: self._disconnect_one("bms"))
        self.bms_card.btn_diagnose.clicked.connect(lambda: self.run_diagnostics("bms"))
        cards_row.addWidget(self.bms_card)

        root.addLayout(cards_row)

        # Expandable Diagnostics & Raw Communication Drawer
        diag_box = QGroupBox("Troubleshooting & Raw Communication Diagnostics")
        diag_layout = QVBoxLayout(diag_box)

        diag_bar = QHBoxLayout()
        self.chk_expand_diag = QCheckBox("Show Diagnostics Details & Raw Comms Log")
        self.chk_expand_diag.setChecked(True)
        self.chk_expand_diag.toggled.connect(self._toggle_diag_panel)
        diag_bar.addWidget(self.chk_expand_diag)
        diag_bar.addStretch(1)

        self.cmb_log_filter = QComboBox()
        self.cmb_log_filter.addItems(["All Devices", "charger", "load", "bms"])
        self.cmb_log_filter.currentTextChanged.connect(lambda _: self.refresh_comm_logs())
        diag_bar.addWidget(QLabel("Trace Filter:"))
        diag_bar.addWidget(self.cmb_log_filter)

        self.btn_refresh_logs = QPushButton("Refresh Trace")
        self.btn_refresh_logs.clicked.connect(self.refresh_comm_logs)
        diag_bar.addWidget(self.btn_refresh_logs)

        self.btn_copy_cmds = QPushButton("Copy Linux Diagnostic Commands")
        self.btn_copy_cmds.clicked.connect(self._copy_commands)
        diag_bar.addWidget(self.btn_copy_cmds)
        diag_layout.addLayout(diag_bar)

        self.diag_split = QWidget()
        split_layout = QHBoxLayout(self.diag_split)
        split_layout.setContentsMargins(0, 4, 0, 0)

        self.txt_diag = QPlainTextEdit()
        self.txt_diag.setReadOnly(True)
        self.txt_diag.setMaximumHeight(200)
        self.txt_diag.setPlaceholderText("Click 'Diagnose' on any instrument card to inspect hardware, permissions, and commands.")

        self.txt_comm_log = QPlainTextEdit()
        self.txt_comm_log.setReadOnly(True)
        self.txt_comm_log.setMaximumHeight(200)
        self.txt_comm_log.setPlaceholderText("Raw device communication logs (TX/RX/Errors) appear here.")

        split_layout.addWidget(self.txt_diag, 1)
        split_layout.addWidget(self.txt_comm_log, 1)
        diag_layout.addWidget(self.diag_split)
        root.addWidget(diag_box)

        self.refresh_interfaces()
        self.refresh_cards()

    def _toggle_diag_panel(self, visible: bool) -> None:
        self.diag_split.setVisible(visible)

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
        self.charger_card.btn_connect.setEnabled(False)
        self._dispatcher.run("connect_charger", lambda: self.app_mgr.devices.connect_charger(**kw))

    def connect_load(self) -> None:
        kw = self._load_kwargs()
        self.load_card.btn_connect.setEnabled(False)
        self._dispatcher.run("connect_load", lambda: self.app_mgr.devices.connect_load(**kw))

    def connect_bms(self) -> None:
        kw = self._bms_kwargs()
        self.bms_card.btn_connect.setEnabled(False)
        self._dispatcher.run("connect_bms", lambda: self.app_mgr.devices.connect_bms(**kw))

    def connect_all(self) -> None:
        c_kw = self._charger_kwargs()
        l_kw = self._load_kwargs()
        b_kw = self._bms_kwargs()
        self.btn_connect_all.setEnabled(False)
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
        self._dispatcher.run(f"diag_{which}", adapter.run_diagnostics)

    def _on_task_completed(self, task_id: str, result: Any) -> None:
        self.btn_connect_all.setEnabled(True)
        self.app_mgr.test_engine.sync_connection_state()
        self.refresh_cards()
        self.refresh_comm_logs()

        if task_id == "connect_all" and hasattr(result, "errors") and result.errors:
            err_lines = "\n".join(f"- {k}: {v}" for k, v in result.errors.items())
            self.txt_diag.setPlainText(f"Connect All completed with device errors:\n{err_lines}")
        elif task_id.startswith("diag_") and isinstance(result, DeviceDiagnosticsReport):
            self._display_diagnostics(result)

    def _on_task_failed(self, task_id: str, err: str) -> None:
        self.btn_connect_all.setEnabled(True)
        self.app_mgr.test_engine.sync_connection_state()
        self.refresh_cards()
        self.refresh_comm_logs()
        self.txt_diag.setPlainText(f"[{task_id}] Error:\n{err}\n\nClick 'Diagnose' on the instrument card for troubleshooting steps.")

    def _display_diagnostics(self, rep: DeviceDiagnosticsReport) -> None:
        lines = [
            f"=== {rep.device_name} Diagnostics ({rep.timestamp_utc}) ===",
            f"Summary: {rep.summary}",
            "",
        ]
        for chk in rep.checks:
            lines.append(f"[{chk.severity}] {chk.name}: {chk.detail}")
            if chk.remediation:
                lines.append(f"    -> Fix: {chk.remediation}")
        if rep.suggested_commands:
            lines.append("\nLinux Diagnostic Commands:")
            lines.extend(f"  $ {cmd}" for cmd in rep.suggested_commands)
            self._last_commands = list(rep.suggested_commands)
        self.txt_diag.setPlainText("\n".join(lines))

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
            mode_str = "SIMULATION" if self.app_mgr.devices.simulation_mode else "HARDWARE"
            self.banner.setText(f"READY ({mode_str} MODE): All three instruments connected and verified. Proceed to Step 1.")
            self.banner.setStyleSheet(
                "background-color: #052e16; border: 1px solid #22c55e; color: #bbf7d0; border-radius: 6px; padding: 8px 12px; font-weight: 700;"
            )
        else:
            sim_prefix = "[SIMULATION MODE] " if self.app_mgr.devices.simulation_mode else ""
            self.banner.setText(f"{sim_prefix}Connect Charger, Electronic Load, and BQ76952 EVM to satisfy Step 0 readiness.")
            self.banner.setStyleSheet(
                "background-color: #1e293b; border: 1px solid #475569; color: #e2e8f0; border-radius: 6px; padding: 8px 12px; font-weight: 600;"
            )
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
