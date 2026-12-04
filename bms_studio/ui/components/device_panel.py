"""Compact workstation panel representing a connected/configurable lab instrument."""

from __future__ import annotations

from typing import Optional

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QFormLayout,
    QFrame,
    QHBoxLayout,
    QLabel,
    QProgressBar,
    QVBoxLayout,
    QWidget,
)

from bms_studio.hal.base_device import ConnectionState, ConnectionStatus
from bms_studio.ui.components.buttons import make_button
from bms_studio.ui.components.status_indicator import StatusBadge


class InstrumentPanel(QFrame):
    """Consistent compact instrument card with status badge, non-blocking busy bar, and actions."""

    def __init__(
        self,
        title: str,
        subtitle: str,
        parent: Optional[QWidget] = None,
    ) -> None:
        super().__init__(parent)
        self.setObjectName("Panel")
        root = QVBoxLayout(self)
        root.setContentsMargins(12, 10, 12, 10)
        root.setSpacing(8)

        # Header: Name + subtitle + Semantic status badge
        hdr = QHBoxLayout()
        hdr.setSpacing(8)
        t_col = QVBoxLayout()
        t_col.setSpacing(1)
        self.lbl_title = QLabel(title)
        self.lbl_title.setObjectName("SectionTitle")
        self.lbl_title.setTextFormat(Qt.TextFormat.PlainText)
        self.lbl_sub = QLabel(subtitle)
        self.lbl_sub.setObjectName("Caption")
        self.lbl_sub.setTextFormat(Qt.TextFormat.PlainText)
        t_col.addWidget(self.lbl_title)
        t_col.addWidget(self.lbl_sub)
        hdr.addLayout(t_col, 1)

        self.badge = StatusBadge("Disconnected", "idle")
        hdr.addWidget(self.badge)
        root.addLayout(hdr)

        # Non-blocking connection activity bar (hidden unless busy)
        self.progress = QProgressBar()
        self.progress.setRange(0, 0)
        self.progress.setFixedHeight(4)
        self.progress.setTextVisible(False)
        self.progress.setVisible(False)
        root.addWidget(self.progress)

        # Structured interface fields
        self.config_form = QFormLayout()
        self.config_form.setLabelAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        self.config_form.setFieldGrowthPolicy(QFormLayout.FieldGrowthPolicy.AllNonFixedFieldsGrow)
        self.config_form.setHorizontalSpacing(10)
        self.config_form.setVerticalSpacing(5)
        root.addLayout(self.config_form)

        # Structured read-only telemetry / identification summary
        meta = QFrame()
        meta.setObjectName("PanelSubtle")
        m_form = QFormLayout(meta)
        m_form.setContentsMargins(8, 6, 8, 6)
        m_form.setSpacing(3)
        self.lbl_iface = QLabel("—")
        self.lbl_iface.setObjectName("Readout")
        self.lbl_iface.setWordWrap(True)
        self.lbl_ident = QLabel("—")
        self.lbl_ident.setWordWrap(True)
        self.lbl_health = QLabel("Not connected")
        self.lbl_health.setWordWrap(True)
        self.lbl_last_ok = QLabel("—")
        self.lbl_last_ok.setObjectName("Readout")
        m_form.addRow("Interface:", self.lbl_iface)
        m_form.addRow("Device ID:", self.lbl_ident)
        m_form.addRow("Health:", self.lbl_health)
        m_form.addRow("Last OK:", self.lbl_last_ok)
        root.addWidget(meta)

        root.addStretch(1)

        # Clean button bar
        btn_row = QHBoxLayout()
        btn_row.setSpacing(6)
        self.btn_connect = make_button("Connect", variant="primary", icon_name="connections")
        self.btn_disconnect = make_button("Disconnect")
        self.btn_disconnect.setEnabled(False)
        self.btn_diagnose = make_button("Diagnose", icon_name="diagnostics")
        btn_row.addWidget(self.btn_connect)
        btn_row.addWidget(self.btn_disconnect)
        btn_row.addWidget(self.btn_diagnose)
        root.addLayout(btn_row)

    def set_busy(self, busy: bool) -> None:
        self.progress.setVisible(busy)
        if busy:
            self.badge.set_status("Connecting...", "info")
            self.btn_connect.setEnabled(False)

    def apply_status(self, st: ConnectionStatus) -> None:
        self.progress.setVisible(st.state == ConnectionState.CONNECTING)
        if st.state == ConnectionState.CONNECTED:
            label = "Simulated" if st.simulated else "Connected"
            tone_kind = "info" if st.simulated else "ok"
            self.badge.set_status(label, tone_kind)
        elif st.state == ConnectionState.CONNECTING:
            self.badge.set_status("Connecting", "info")
        elif st.state == ConnectionState.COMM_WARNING:
            self.badge.set_status("Warning", "warn")
        elif st.state == ConnectionState.COMM_ERROR:
            self.badge.set_status("Comm failure", "err")
        else:
            self.badge.set_status("Disconnected", "idle")

        sim_note = " (Simulation)" if st.simulated else ""
        self.lbl_iface.setText(f"{st.interface or 'Auto'}{sim_note}")
        self.lbl_ident.setText(st.identity.display_text() if st.identity else "—")
        self.lbl_health.setText(st.health_summary or "—")
        self.lbl_last_ok.setText(st.last_success_utc or "—")

        connected = st.state in (ConnectionState.CONNECTED, ConnectionState.COMM_WARNING)
        self.btn_connect.setEnabled(not connected and st.state != ConnectionState.CONNECTING)
        self.btn_disconnect.setEnabled(connected)
