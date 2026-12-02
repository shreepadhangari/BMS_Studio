"""Top always-visible safety bar with live critical readouts and global E-STOP."""

from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QInputDialog,
    QLabel,
    QMessageBox,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from bms_studio.core.application_manager import ApplicationManager
from bms_studio.core.system_snapshot import SystemSnapshot
from bms_studio.ui.theme import status_pill_style


class SafetyBar(QFrame):
    """Global top safety bar visible across every BMS Studio workflow screen."""

    estop_triggered = Signal()

    def __init__(self, app_mgr: ApplicationManager, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.app_mgr = app_mgr
        self.setObjectName("SafetyBar")
        self.setMinimumHeight(66)

        layout = QHBoxLayout(self)
        layout.setContentsMargins(14, 8, 14, 8)
        layout.setSpacing(14)

        # App branding + Simulation indicator
        brand_box = QVBoxLayout()
        brand_box.setSpacing(2)
        title = QLabel("BMS STUDIO")
        title.setStyleSheet("font-size: 16px; font-weight: 800; color: #38bdf8; letter-spacing: 1px;")
        self.sim_badge = QLabel("HARDWARE MODE")
        self.sim_badge.setStyleSheet(status_pill_style("idle"))
        brand_box.addWidget(title)
        brand_box.addWidget(self.sim_badge)
        layout.addLayout(brand_box)

        # Device state pills
        self.charger_pill = self._make_pill_block(layout, "CHARGER", "Disconnected")
        self.load_pill = self._make_pill_block(layout, "LOAD", "Disconnected")
        self.bms_pill = self._make_pill_block(layout, "BQ76952", "Disconnected")

        layout.addStretch(1)

        # Critical numerical metrics
        self.lbl_pack_v = self._make_metric_block(layout, "PACK VOLTAGE", "--- V")
        self.lbl_pack_i = self._make_metric_block(layout, "PACK CURRENT", "--- A")
        self.lbl_max_t = self._make_metric_block(layout, "MAX TEMP", "--- °C")
        self.test_state_pill = self._make_pill_block(layout, "TEST STATE", "DISCONNECTED")

        layout.addStretch(1)

        self.btn_reset_fault = QPushButton("Clear Fault / Reset")
        self.btn_reset_fault.setObjectName("WarningButton")
        self.btn_reset_fault.setVisible(False)
        self.btn_reset_fault.clicked.connect(self._on_reset_clicked)
        layout.addWidget(self.btn_reset_fault)

        self.btn_estop = QPushButton("EMERGENCY STOP")
        self.btn_estop.setObjectName("EStopButton")
        self.btn_estop.setMinimumHeight(44)
        self.btn_estop.clicked.connect(self._on_estop_clicked)
        layout.addWidget(self.btn_estop)

    @staticmethod
    def _make_pill_block(parent_layout: QHBoxLayout, caption: str, initial: str) -> QLabel:
        box = QVBoxLayout()
        box.setSpacing(2)
        lbl_cap = QLabel(caption)
        lbl_cap.setObjectName("MetricLabel")
        lbl_cap.setAlignment(Qt.AlignmentFlag.AlignCenter)
        pill = QLabel(initial)
        pill.setAlignment(Qt.AlignmentFlag.AlignCenter)
        pill.setStyleSheet(status_pill_style("idle"))
        box.addWidget(lbl_cap)
        box.addWidget(pill)
        parent_layout.addLayout(box)
        return pill

    @staticmethod
    def _make_metric_block(parent_layout: QHBoxLayout, caption: str, initial: str) -> QLabel:
        box = QVBoxLayout()
        box.setSpacing(1)
        lbl_cap = QLabel(caption)
        lbl_cap.setObjectName("MetricLabel")
        lbl_val = QLabel(initial)
        lbl_val.setObjectName("MetricValue")
        box.addWidget(lbl_cap)
        box.addWidget(lbl_val)
        parent_layout.addLayout(box)
        return lbl_val

    def update_snapshot(self, snap: SystemSnapshot) -> None:
        if snap.simulation_mode:
            self.sim_badge.setText("SIMULATION MODE")
            self.sim_badge.setStyleSheet(status_pill_style("warn"))
        else:
            self.sim_badge.setText("HARDWARE MODE")
            self.sim_badge.setStyleSheet(status_pill_style("info"))

        self._set_dev_pill(
            self.charger_pill,
            snap.charger_connection,
            "OUT ON" if snap.charger_output_enabled else ("OUT OFF" if snap.charger_output_enabled is False else ""),
            active_on=bool(snap.charger_output_enabled),
        )
        self._set_dev_pill(
            self.load_pill,
            snap.load_connection,
            "IN ON" if snap.load_input_enabled else ("IN OFF" if snap.load_input_enabled is False else ""),
            active_on=bool(snap.load_input_enabled),
        )
        fet_txt = ""
        if snap.chg_fet_on is not None and snap.dsg_fet_on is not None:
            fet_txt = f"C:{int(snap.chg_fet_on)} D:{int(snap.dsg_fet_on)}"
        self._set_dev_pill(
            self.bms_pill,
            snap.bms_connection,
            fet_txt,
            fault=bool(snap.bms_safety_faults or snap.bms_pf_faults),
        )

        self.lbl_pack_v.setText(f"{snap.stack_voltage_v:.3f} V" if snap.stack_voltage_v is not None else "--- V")
        self.lbl_pack_i.setText(f"{snap.pack_current_a:+.3f} A" if snap.pack_current_a is not None else "--- A")
        self.lbl_max_t.setText(f"{snap.max_temp_c:.1f} °C" if snap.max_temp_c is not None else "--- °C")

        st = snap.test_state
        self.test_state_pill.setText(st)
        if st in ("ESTOP", "FAULT"):
            self.test_state_pill.setStyleSheet(status_pill_style("err"))
        elif st == "RUNNING":
            self.test_state_pill.setStyleSheet(status_pill_style("ok"))
        elif st in ("PAUSED", "PAUSING", "PRECHECK", "ARMED"):
            self.test_state_pill.setStyleSheet(status_pill_style("warn"))
        else:
            self.test_state_pill.setStyleSheet(status_pill_style("idle"))

        self.btn_reset_fault.setVisible(st in ("FAULT", "ESTOP") or self.app_mgr.safety.estop.is_latched)

    @staticmethod
    def _set_dev_pill(
        pill: QLabel,
        conn_state: str,
        suffix: str = "",
        *,
        active_on: bool = False,
        fault: bool = False,
    ) -> None:
        text = f"{conn_state}" + (f" ({suffix})" if suffix and conn_state != "Disconnected" else "")
        pill.setText(text)
        if fault or conn_state == "Communication Error":
            pill.setStyleSheet(status_pill_style("err"))
        elif active_on:
            pill.setStyleSheet(status_pill_style("warn"))
        elif conn_state == "Connected":
            pill.setStyleSheet(status_pill_style("ok"))
        elif conn_state in ("Connecting", "Communication Warning"):
            pill.setStyleSheet(status_pill_style("warn"))
        else:
            pill.setStyleSheet(status_pill_style("idle"))

    def _on_estop_clicked(self) -> None:
        self.app_mgr.test_engine.emergency_stop("Operator clicked global EMERGENCY STOP")
        self.estop_triggered.emit()

    def _on_reset_clicked(self) -> None:
        note, ok = QInputDialog.getText(
            self,
            "Acknowledge Fault / Clear E-STOP",
            "Enter operator inspection & clearance note before resetting:",
            text="Hardware inspected; safe to clear latch.",
        )
        if not ok or not note.strip():
            return
        try:
            self.app_mgr.test_engine.reset_from_fault_or_estop(note.strip())
        except Exception as exc:
            QMessageBox.warning(self, "Reset Failed", str(exc))
