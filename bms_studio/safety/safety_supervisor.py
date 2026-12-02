"""Independent SafetySupervisor coordinating watchdog, interlocks, shield, and E-STOP."""

from __future__ import annotations

import threading
import time
from dataclasses import dataclass
from typing import Any, List, Optional

from bms_studio.core.event_manager import EventManager, EventSeverity
from bms_studio.core.profile_manager import BatteryProfile, ProtectionProfile
from bms_studio.core.system_snapshot import SystemSnapshot
from bms_studio.safety.emergency_stop import EmergencyStopManager
from bms_studio.safety.safety_interlocks import InterlockDecision, MutualExclusionInterlock
from bms_studio.safety.safety_shield import ControlAction, SafetyShield, ShieldResult


@dataclass(frozen=True)
class WatchdogEvaluation:
    healthy: bool
    critical_fault: bool
    fault_reasons: List[str]
    warnings: List[str]
    require_estop: bool = False


class SafetySupervisor:
    """Central independent safety authority decoupled from the GUI refresh loop."""

    def __init__(
        self,
        event_manager: EventManager,
        *,
        stale_timeout_s: float = 3.0,
    ) -> None:
        self.events = event_manager
        self.stale_timeout_s = float(stale_timeout_s)
        self.interlocks = MutualExclusionInterlock()
        self.shield = SafetyShield(max_snapshot_age_s=self.stale_timeout_s)
        self.estop = EmergencyStopManager(event_manager)

        self._lock = threading.RLock()
        self._last_heartbeat_mono: float = time.monotonic()
        self._logging_healthy: bool = True
        self._logging_error: str = ""
        self._battery: BatteryProfile = BatteryProfile()
        self._protection: ProtectionProfile = ProtectionProfile()

    def set_profiles(self, battery: BatteryProfile, protection: ProtectionProfile) -> None:
        with self._lock:
            self._battery = battery
            self._protection = protection

    def record_engine_heartbeat(self) -> None:
        with self._lock:
            self._last_heartbeat_mono = time.monotonic()

    def report_logging_health(self, healthy: bool, error_message: str = "") -> None:
        with self._lock:
            self._logging_healthy = bool(healthy)
            self._logging_error = error_message
        if not healthy:
            self.events.emit(
                EventSeverity.FAULT,
                "LOGGING_ERROR",
                f"Data logging fault: {error_message}",
                source="safety_supervisor",
            )

    def check_enable_charger(self, snapshot: SystemSnapshot) -> InterlockDecision:
        if self.estop.is_latched:
            return InterlockDecision(False, "E-STOP is latched.")
        return self.interlocks.can_enable_charger(snapshot)

    def check_enable_load(self, snapshot: SystemSnapshot) -> InterlockDecision:
        if self.estop.is_latched:
            return InterlockDecision(False, "E-STOP is latched.")
        return self.interlocks.can_enable_load(snapshot)

    def filter_action(self, action: ControlAction, snapshot: SystemSnapshot) -> ShieldResult:
        with self._lock:
            bat = self._battery
            prot = self._protection
        res = self.shield.filter(action, snapshot, battery=bat, protection=prot)
        if res.modified:
            for note in res.interventions:
                self.events.emit(
                    EventSeverity.SAFETY,
                    "SHIELD_INTERVENTION",
                    note,
                    source="safety_shield",
                )
        return res

    def evaluate_snapshot(self, snapshot: SystemSnapshot, *, test_running: bool) -> WatchdogEvaluation:
        """Evaluate all safety and health conditions on a SystemSnapshot."""
        with self._lock:
            bat = self._battery
            prot = self._protection
            sw = prot.software
            log_ok = self._logging_healthy
            log_err = self._logging_error

        faults: List[str] = []
        warnings: List[str] = []

        if self.estop.is_latched:
            faults.append(f"E-STOP latched: {self.estop.get_record().reason}")

        # Simultaneous energization hardware hazard check
        if snapshot.charger_output_enabled and snapshot.load_input_enabled:
            faults.append("CRITICAL VIOLATION: Charger output AND electronic load input active simultaneously!")

        if test_running:
            if not log_ok:
                faults.append(f"Logging subsystem failed during active test: {log_err}")

            if snapshot.bms_connection not in ("Connected", "Communication Warning"):
                faults.append("BQ76952 communication lost during active test.")
            elif snapshot.bms_data_age_s is not None and snapshot.bms_data_age_s > self.stale_timeout_s:
                faults.append(f"Stale BQ76952 measurements ({snapshot.bms_data_age_s:.2f} s).")

            if snapshot.operating_mode in ("CC_CHARGE", "CV_CHARGE", "CHARGE"):
                if snapshot.charger_connection not in ("Connected", "Communication Warning"):
                    faults.append("Charger communication lost during charging.")
                elif snapshot.charger_data_age_s is not None and snapshot.charger_data_age_s > self.stale_timeout_s:
                    faults.append(f"Stale charger measurements ({snapshot.charger_data_age_s:.2f} s).")
                if snapshot.chg_fet_on is False:
                    faults.append("BQ76952 CHG FET unexpectedly OFF during active charging.")

            if snapshot.operating_mode in ("CC_DISCHARGE", "CV_DISCHARGE", "CP_DISCHARGE", "DISCHARGE"):
                if snapshot.load_connection not in ("Connected", "Communication Warning"):
                    faults.append("Electronic load communication lost during discharging.")
                elif snapshot.load_data_age_s is not None and snapshot.load_data_age_s > self.stale_timeout_s:
                    faults.append(f"Stale electronic load measurements ({snapshot.load_data_age_s:.2f} s).")
                if snapshot.dsg_fet_on is False:
                    faults.append("BQ76952 DSG FET unexpectedly OFF during active discharging.")

        # Hardware & software threshold monitoring whenever BMS connected
        if snapshot.bms_connection in ("Connected", "Communication Warning"):
            if snapshot.bms_safety_faults:
                faults.append(f"BQ76952 Safety Fault: {', '.join(snapshot.bms_safety_faults)}")
            if snapshot.bms_pf_faults:
                faults.append(f"BQ76952 Permanent Failure: {', '.join(snapshot.bms_pf_faults)}")
            if snapshot.bms_safety_alerts:
                warnings.append(f"BQ76952 Safety Alert: {', '.join(snapshot.bms_safety_alerts)}")

            max_cell_lim = min(bat.max_cell_voltage_v, sw.max_cell_voltage_v)
            min_cell_lim = max(bat.min_cell_voltage_v, sw.min_cell_voltage_v)
            if snapshot.max_cell_voltage_v is not None:
                if snapshot.max_cell_voltage_v > max_cell_lim + 0.03:
                    faults.append(
                        f"Cell overvoltage: {snapshot.max_cell_voltage_v:.3f} V > {max_cell_lim:.3f} V"
                    )
                elif snapshot.max_cell_voltage_v > max_cell_lim - 0.03:
                    warnings.append(f"Max cell approaching ceiling: {snapshot.max_cell_voltage_v:.3f} V")

            if snapshot.min_cell_voltage_v is not None and test_running:
                if snapshot.min_cell_voltage_v < min_cell_lim - 0.03:
                    faults.append(
                        f"Cell undervoltage: {snapshot.min_cell_voltage_v:.3f} V < {min_cell_lim:.3f} V"
                    )
                elif snapshot.min_cell_voltage_v < min_cell_lim + 0.05:
                    warnings.append(f"Min cell approaching floor: {snapshot.min_cell_voltage_v:.3f} V")

            if snapshot.pack_current_a is not None:
                if snapshot.pack_current_a > min(bat.max_charge_current_a, sw.max_charge_current_a) + 0.5:
                    faults.append(f"Overcurrent (charge): {snapshot.pack_current_a:.3f} A")
                if snapshot.pack_current_a < -(min(bat.max_discharge_current_a, sw.max_discharge_current_a) + 0.5):
                    faults.append(f"Overcurrent (discharge): {snapshot.pack_current_a:.3f} A")

            if snapshot.max_temp_c is not None:
                if snapshot.max_temp_c > sw.max_temp_c:
                    faults.append(f"Overtemperature: {snapshot.max_temp_c:.1f} °C > {sw.max_temp_c:.1f} °C")
                elif snapshot.max_temp_c > sw.max_temp_c - 5.0:
                    warnings.append(f"High temperature warning: {snapshot.max_temp_c:.1f} °C")

        if snapshot.charger_fault_active:
            faults.append(f"Charger hardware fault: {snapshot.charger_fault_summary}")
        if snapshot.load_fault_active:
            faults.append(f"Electronic load fault: {snapshot.load_fault_summary}")

        critical = len(faults) > 0
        return WatchdogEvaluation(
            healthy=(not critical and not warnings),
            critical_fault=critical,
            fault_reasons=faults,
            warnings=warnings,
            require_estop=critical and test_running,
        )

    def trigger_estop(
        self,
        reason: str,
        *,
        charger_adapter: Any = None,
        load_adapter: Any = None,
        bms_adapter: Any = None,
        last_snapshot: Optional[SystemSnapshot] = None,
        open_bms_fets_on_critical_bms_fault: bool = False,
    ):
        return self.estop.trigger(
            reason,
            charger_adapter=charger_adapter,
            load_adapter=load_adapter,
            bms_adapter=bms_adapter,
            last_snapshot=last_snapshot,
            open_bms_fets_on_critical_bms_fault=open_bms_fets_on_critical_bms_fault,
        )
