"""Always-visible global safety monitoring bar with live freshness checks and E-STOP."""

from __future__ import annotations

import time
from typing import Optional

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QInputDialog,
    QLabel,
    QMessageBox,
    QVBoxLayout,
    QWidget,
)

from bms_studio.core.application_manager import ApplicationManager
from bms_studio.core.system_snapshot import SystemSnapshot
from bms_studio.ui.components.buttons import make_button
from bms_studio.ui.components.measurement_display import (
    MeasurementDisplay,
    format_engineering,
    make_divider,
)
from bms_studio.ui.components.status_indicator import StatusBadge


class SafetyBar(QFrame):
    """Permanent safety header visible across every screen with direct no-delay E-STOP."""

    estop_triggered = Signal()

    def __init__(self, app_mgr: ApplicationManager, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self.app_mgr = app_mgr
        self.setObjectName("SafetyBar")

        row = QHBoxLayout(self)
        row.setContentsMargins(12, 6, 12, 6)
        row.setSpacing(10)

        def _make_dev_slot(caption: str) -> tuple[StatusBadge, QWidget]:
            box = QWidget()
            col = QVBoxLayout(box)
            col.setContentsMargins(0, 0, 0, 0)
            col.setSpacing(2)
            lbl = QLabel(caption)
            lbl.setObjectName("MetricLabel")
            lbl.setTextFormat(Qt.TextFormat.PlainText)
            badge = StatusBadge("Disconnected", "idle")
            col.addWidget(lbl)
            col.addWidget(badge)
            return badge, box

        self.charger_pill, w_chg = _make_dev_slot("DC Charger")
        self.load_pill, w_load = _make_dev_slot("Electronic Load")
        self.bms_pill, w_bms = _make_dev_slot("BQ76952 BMS")
        row.addWidget(w_chg)
        row.addWidget(w_load)
        row.addWidget(w_bms)

        row.addWidget(make_divider(vertical=True))

        self.metric_pack_v = MeasurementDisplay("Pack Voltage", "—", compact=True, min_width=92)
        self.metric_pack_i = MeasurementDisplay("Current (+CHG/-DSG)", "—", compact=True, min_width=110)
        self.metric_max_t = MeasurementDisplay("Max Temp", "—", compact=True, min_width=80)
        row.addWidget(self.metric_pack_v)
        row.addWidget(self.metric_pack_i)
        row.addWidget(self.metric_max_t)

        # Compatibility label aliases for callers/tests
        self.lbl_pack_v = self.metric_pack_v.lbl_value
        self.lbl_pack_i = self.metric_pack_i.lbl_value
        self.lbl_max_t = self.metric_max_t.lbl_value

        row.addWidget(make_divider(vertical=True))

        self.test_state_pill, w_state = _make_dev_slot("Test Engine")
        row.addWidget(w_state)
        row.addStretch(1)

        self.btn_reset_fault = make_button("Clear Fault / Reset", variant="warning", icon_name="reset")
        self.btn_reset_fault.setVisible(False)
        self.btn_reset_fault.clicked.connect(self._on_reset_clicked)
        row.addWidget(self.btn_reset_fault)

        self.btn_estop = make_button(
            "Emergency Stop",
            variant="estop",
            icon_name="stop",
            tooltip="Immediately disable Charger & Electronic Load and latch E-STOP (no confirmation delay)",
        )
        self.btn_estop.setMinimumHeight(34)
        self.btn_estop.clicked.connect(self._on_estop_clicked)
        row.addWidget(self.btn_estop)

    def update_snapshot(self, snap: SystemSnapshot) -> None:
        lag = max(0.0, time.monotonic() - snap.monotonic_s) if snap.monotonic_s > 0 else 0.0
        stale_lim = self.app_mgr.safety.stale_timeout_s

        # 1. Charger indicator
        self._apply_dev_badge(
            self.charger_pill,
            conn=snap.charger_connection,
            age=snap.charger_data_age_s,
            lag=lag,
            stale_lim=stale_lim,
            fault=snap.charger_fault_active,
            live_text=(
                "OUT ON"
                if snap.charger_output_enabled is True
                else ("OUT OFF" if snap.charger_output_enabled is False else "Unknown")
            ),
            live_tone=(
                "warn"
                if snap.charger_output_enabled is True
                else ("ok" if snap.charger_output_enabled is False else "warn")
            ),
            sim=snap.simulation_mode,
        )

        # 2. Load indicator
        self._apply_dev_badge(
            self.load_pill,
            conn=snap.load_connection,
            age=snap.load_data_age_s,
            lag=lag,
            stale_lim=stale_lim,
            fault=snap.load_fault_active,
            live_text=(
                "IN ON"
                if snap.load_input_enabled is True
                else ("IN OFF" if snap.load_input_enabled is False else "Unknown")
            ),
            live_tone=(
                "warn"
                if snap.load_input_enabled is True
                else ("ok" if snap.load_input_enabled is False else "warn")
            ),
            sim=snap.simulation_mode,
        )

        # 3. BMS indicator
        bms_fault = bool(snap.bms_safety_faults or snap.bms_pf_faults)
        fet_note = ""
        if snap.chg_fet_on is not None and snap.dsg_fet_on is not None:
            fet_note = f"C:{int(snap.chg_fet_on)} D:{int(snap.dsg_fet_on)}"
        self._apply_dev_badge(
            self.bms_pill,
            conn=snap.bms_connection,
            age=snap.bms_data_age_s,
            lag=lag,
            stale_lim=stale_lim,
            fault=bms_fault,
            live_text=fet_note or "Healthy",
            live_tone="warn" if snap.bms_safety_alerts else "ok",
            sim=snap.simulation_mode,
        )

        # Primary pack KPIs (show stale clearly rather than masquerading old data as fresh)
        bms_reliable = (
            snap.bms_connection in ("Connected", "Communication Warning")
            and snap.bms_data_age_s is not None
            and (snap.bms_data_age_s + lag) <= stale_lim
        )
        v_str = format_engineering(snap.stack_voltage_v, 3, " V") if bms_reliable else "—"
        i_str = format_engineering(snap.pack_current_a, 3, " A", signed=True) if bms_reliable else "—"
        t_str = format_engineering(snap.max_temp_c, 1, " °C") if bms_reliable else "—"

        stale_flag = snap.bms_connection == "Connected" and not bms_reliable and snap.sequence > 0
        self.metric_pack_v.set_value(
            v_str,
            "warn" if stale_flag else "info" if bms_reliable else "idle",
            "Stale telemetry" if stale_flag else "",
        )
        self.metric_pack_i.set_value(
            i_str,
            "warn" if stale_flag else ("ok" if bms_reliable else "idle"),
            "Stale telemetry" if stale_flag else "",
        )
        self.metric_max_t.set_value(
            t_str,
            "warn" if stale_flag else "idle",
            "Stale telemetry" if stale_flag else "",
        )

        # Engine state indicator
        st = self.app_mgr.test_engine.state.value
        st_tone = (
            "err"
            if st in ("FAULT", "ESTOP")
            else ("ok" if st == "RUNNING" else ("warn" if st in ("PAUSED", "PAUSING", "PRECHECK", "ARMED") else "idle"))
        )
        self.test_state_pill.set_status(st.title(), st_tone)
        self.btn_reset_fault.setVisible(st in ("FAULT", "ESTOP") or self.app_mgr.safety.estop.is_latched)

    @staticmethod
    def _apply_dev_badge(
        badge: StatusBadge,
        *,
        conn: str,
        age: Optional[float],
        lag: float,
        stale_lim: float,
        fault: bool,
        live_text: str,
        live_tone: str,
        sim: bool,
    ) -> None:
        known = conn in ("Connected", "Communication Warning") and age is not None
        stale = known and (age + lag) > stale_lim
        if fault:
            msg, t = "Fault", "err"
        elif stale:
            msg, t = "Stale", "warn"
        elif conn == "Connected":
            msg = live_text if known else "Awaiting sample"
            t = live_tone if known else "info"
        elif conn == "Communication Warning":
            msg, t = "Comm warning", "warn"
        elif conn == "Communication Error":
            msg, t = "Comm failure", "err"
        elif conn == "Connecting":
            msg, t = "Connecting", "info"
        else:
            msg, t = "Disconnected", "idle"
        tip = f"{conn}" + (" · Simulation" if sim else "") + (f" · Age {age + lag:.1f} s" if age is not None else "")
        badge.set_status(msg, t, tooltip=tip)

    def _on_estop_clicked(self) -> None:
        # Execute directly without any confirmation modal that could delay safety cut-off
        self.app_mgr.test_engine.emergency_stop("Operator clicked global EMERGENCY STOP")
        self.estop_triggered.emit()

    def _on_reset_clicked(self) -> None:
        note, ok = QInputDialog.getText(
            self,
            "Acknowledge Fault and Clear E-STOP",
            "Enter operator inspection note confirming hardware is safe before clearing latch:",
            text="Hardware inspected; safe to clear latch.",
        )
        if not ok or not note.strip():
            return
        try:
            self.app_mgr.test_engine.reset_from_fault_or_estop(note.strip())
        except Exception as exc:
            QMessageBox.warning(self, "Reset Failed", str(exc))
