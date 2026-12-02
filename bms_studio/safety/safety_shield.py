"""SafetyShield filtering deterministic and future RL ControlActions before actuation."""

from __future__ import annotations

import math
from dataclasses import dataclass, field, replace
from typing import Any, Dict, List, Optional

from bms_studio.core.profile_manager import BatteryProfile, ProtectionProfile
from bms_studio.core.system_snapshot import SystemSnapshot


@dataclass(frozen=True)
class ControlAction:
    """Unified control output produced by built-in or RL controllers."""

    mode: str  # "IDLE", "REST", "CC_CHARGE", "CV_CHARGE", "CC_DISCHARGE", "CV_DISCHARGE", "CP_DISCHARGE"
    voltage_v: Optional[float] = None
    current_a: Optional[float] = None
    power_w: Optional[float] = None
    done: bool = False
    reason: str = ""
    controller_name: str = "unknown"
    controller_version: str = "1.0"
    exec_time_ms: Optional[float] = None
    metadata: Dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class ShieldResult:
    """Outcome of passing a ControlAction through SafetyShield.filter()."""

    allowed: bool
    requested_action: ControlAction
    safe_action: ControlAction
    modified: bool
    interventions: List[str] = field(default_factory=list)
    rejection_reason: str = ""


class SafetyShield:
    """Mandatory validation and clamping gate for ALL control actions (deterministic and RL)."""

    def __init__(
        self,
        *,
        max_snapshot_age_s: float = 3.0,
        charger_max_v: float = 60.0,
        charger_max_a: float = 10.0,
        charger_max_w: float = 300.0,
        load_max_v: float = 200.0,
        load_max_a: float = 20.0,
        load_max_w: float = 180.0,
    ) -> None:
        self.max_snapshot_age_s = float(max_snapshot_age_s)
        self.charger_max_v = float(charger_max_v)
        self.charger_max_a = float(charger_max_a)
        self.charger_max_w = float(charger_max_w)
        self.load_max_v = float(load_max_v)
        self.load_max_a = float(load_max_a)
        self.load_max_w = float(load_max_w)
        self._last_applied_v: Optional[float] = None
        self._last_applied_i: Optional[float] = None
        self._last_filter_mono: Optional[float] = None

    def reset(self) -> None:
        self._last_applied_v = None
        self._last_applied_i = None
        self._last_filter_mono = None

    def filter(
        self,
        action: ControlAction,
        snapshot: SystemSnapshot,
        battery: Optional[BatteryProfile] = None,
        protection: Optional[ProtectionProfile] = None,
    ) -> ShieldResult:
        """Validate, clamp, and ramp-limit `action` against `snapshot` and safety limits."""
        bat = battery or BatteryProfile()
        prot = protection or ProtectionProfile()
        sw = prot.software
        interventions: List[str] = []

        # 1. Reject actions in faulted / halted states
        if snapshot.test_state in ("FAULT", "ESTOP", "DISCONNECTED"):
            return self._reject(action, f"System is in {snapshot.test_state} state.")

        if action.mode in ("IDLE", "REST"):
            self._last_applied_v = 0.0
            self._last_applied_i = 0.0
            self._last_filter_mono = snapshot.monotonic_s
            return ShieldResult(
                allowed=True,
                requested_action=action,
                safe_action=action,
                modified=False,
            )

        # 2. Check measurement freshness and sensor plausibility
        if snapshot.bms_connection not in ("Connected", "Communication Warning"):
            return self._reject(action, "BQ76952 BMS is not connected.")
        if snapshot.bms_data_age_s is not None and snapshot.bms_data_age_s > self.max_snapshot_age_s:
            return self._reject(
                action, f"Stale BMS telemetry ({snapshot.bms_data_age_s:.2f} s > {self.max_snapshot_age_s:.2f} s)."
            )
        if snapshot.bms_safety_faults or snapshot.bms_pf_faults:
            faults = ", ".join(snapshot.bms_safety_faults + snapshot.bms_pf_faults)
            return self._reject(action, f"Active BQ76952 protection/PF fault: {faults}.")
        if snapshot.charger_fault_active or snapshot.load_fault_active:
            return self._reject(action, "Active instrument hardware fault.")

        # 3. Validate non-finite inputs
        for label, val in (
            ("voltage_v", action.voltage_v),
            ("current_a", action.current_a),
            ("power_w", action.power_w),
        ):
            if val is not None and (not isinstance(val, (int, float)) or isinstance(val, bool) or not math.isfinite(float(val))):
                return self._reject(action, f"Non-finite setpoint '{label}': {val!r}")

        # 4. Cell voltage & temperature limits
        is_charge = action.mode in ("CC_CHARGE", "CV_CHARGE")
        is_discharge = action.mode in ("CC_DISCHARGE", "CV_DISCHARGE", "CP_DISCHARGE")
        if not (is_charge or is_discharge):
            return self._reject(action, f"Unsupported control mode: {action.mode}")

        max_cell_lim = min(bat.max_cell_voltage_v, sw.max_cell_voltage_v)
        min_cell_lim = max(bat.min_cell_voltage_v, sw.min_cell_voltage_v)
        if is_charge and snapshot.max_cell_voltage_v is not None and snapshot.max_cell_voltage_v >= max_cell_lim + 0.01:
            return self._reject(
                action,
                f"Max cell voltage ({snapshot.max_cell_voltage_v:.3f} V) exceeded charge ceiling ({max_cell_lim:.3f} V).",
            )
        if is_discharge and snapshot.min_cell_voltage_v is not None and snapshot.min_cell_voltage_v <= min_cell_lim - 0.01:
            return self._reject(
                action,
                f"Min cell voltage ({snapshot.min_cell_voltage_v:.3f} V) fell below discharge floor ({min_cell_lim:.3f} V).",
            )

        if snapshot.max_temp_c is not None:
            t_max = min(
                bat.max_charge_temp_c if is_charge else bat.max_discharge_temp_c,
                sw.max_temp_c,
            )
            t_min = max(
                bat.min_charge_temp_c if is_charge else bat.min_discharge_temp_c,
                sw.min_temp_c,
            )
            if snapshot.max_temp_c > t_max or snapshot.max_temp_c < t_min:
                return self._reject(
                    action,
                    f"Battery temperature ({snapshot.max_temp_c:.1f} °C) outside safe range [{t_min:.1f}, {t_max:.1f}] °C.",
                )

        # 5. Clamp setpoints to safe envelope
        dt_s = (
            max(0.05, snapshot.monotonic_s - self._last_filter_mono)
            if self._last_filter_mono is not None and snapshot.monotonic_s > self._last_filter_mono
            else 1.0
        )

        safe_v = action.voltage_v
        safe_i = action.current_a
        safe_p = action.power_w

        if is_charge:
            if snapshot.chg_fet_on is False:
                return self._reject(action, "BQ76952 CHG FET is OFF; cannot command charge.")
            max_v = min(
                bat.max_pack_voltage_v,
                bat.series_cells * bat.max_cell_voltage_v,
                prot.charger.voltage_limit_v,
                sw.max_pack_voltage_v,
                self.charger_max_v,
            )
            max_i = min(
                bat.max_charge_current_a,
                prot.charger.current_limit_a,
                sw.max_charge_current_a,
                self.charger_max_a,
            )
            if safe_v is not None:
                v_clamped = max(0.0, min(float(safe_v), max_v))
                if abs(v_clamped - float(safe_v)) > 1e-6:
                    interventions.append(f"Clamped charge voltage {safe_v:.3f} -> {v_clamped:.3f} V")
                safe_v = v_clamped
            if safe_i is not None:
                i_clamped = max(0.0, min(float(safe_i), max_i))
                if abs(i_clamped - float(safe_i)) > 1e-6:
                    interventions.append(f"Clamped charge current {safe_i:.3f} -> {i_clamped:.3f} A")
                safe_i = i_clamped

            # Enforce 300 W SPE6103 power budget
            if safe_v is not None and safe_i is not None and safe_v * safe_i > self.charger_max_w:
                new_i = math.floor((self.charger_max_w / max(safe_v, 0.1)) * 1000.0) / 1000.0
                interventions.append(
                    f"Reduced charge current {safe_i:.3f} -> {new_i:.3f} A to respect {self.charger_max_w:.0f} W budget"
                )
                safe_i = new_i

            # Ramp rate limiting
            if safe_i is not None and self._last_applied_i is not None:
                max_step_i = sw.max_current_ramp_a_per_s * dt_s
                if safe_i - self._last_applied_i > max_step_i:
                    ramped_i = round(self._last_applied_i + max_step_i, 3)
                    interventions.append(f"Ramp-limited charge current {safe_i:.3f} -> {ramped_i:.3f} A")
                    safe_i = ramped_i

        else:  # Discharge
            if snapshot.dsg_fet_on is False:
                return self._reject(action, "BQ76952 DSG FET is OFF; cannot command discharge.")
            bus_v = snapshot.stack_voltage_v or bat.nominal_pack_voltage_v
            if bus_v > 80.0:
                soa_max_w = 45.0
            elif bus_v > 36.0:
                soa_max_w = 60.0
            else:
                soa_max_w = self.load_max_w

            max_i = min(
                bat.max_discharge_current_a,
                prot.load.ocp_limit_a,
                sw.max_discharge_current_a,
                self.load_max_a,
            )
            max_p = min(soa_max_w, prot.load.opp_limit_w)
            min_v = max(bat.min_pack_voltage_v, prot.load.uvp_cutoff_v, sw.min_pack_voltage_v)

            if safe_i is not None:
                i_clamped = max(0.0, min(float(safe_i), max_i))
                if bus_v > 0.5 and i_clamped * bus_v > max_p:
                    i_clamped = math.floor((max_p / bus_v) * 1000.0) / 1000.0
                    interventions.append(
                        f"Derated discharge current to {i_clamped:.3f} A for {max_p:.1f} W SOA limit"
                    )
                elif abs(i_clamped - float(safe_i)) > 1e-6:
                    interventions.append(f"Clamped discharge current {safe_i:.3f} -> {i_clamped:.3f} A")
                safe_i = i_clamped

                if self._last_applied_i is not None:
                    max_step_i = sw.max_current_ramp_a_per_s * dt_s
                    if safe_i - self._last_applied_i > max_step_i:
                        ramped_i = round(self._last_applied_i + max_step_i, 3)
                        interventions.append(f"Ramp-limited discharge current {safe_i:.3f} -> {ramped_i:.3f} A")
                        safe_i = ramped_i

            if safe_v is not None:
                v_clamped = max(min_v, min(float(safe_v), self.load_max_v))
                if abs(v_clamped - float(safe_v)) > 1e-6:
                    interventions.append(f"Clamped discharge CV voltage {safe_v:.3f} -> {v_clamped:.3f} V")
                safe_v = v_clamped

            if safe_p is not None:
                p_clamped = max(0.0, min(float(safe_p), max_p))
                if abs(p_clamped - float(safe_p)) > 1e-6:
                    interventions.append(f"Clamped discharge power {safe_p:.2f} -> {p_clamped:.2f} W")
                safe_p = p_clamped

        self._last_applied_v = safe_v
        self._last_applied_i = safe_i
        self._last_filter_mono = snapshot.monotonic_s

        safe_action = replace(
            action,
            voltage_v=safe_v,
            current_a=safe_i,
            power_w=safe_p,
        )
        return ShieldResult(
            allowed=True,
            requested_action=action,
            safe_action=safe_action,
            modified=len(interventions) > 0,
            interventions=interventions,
        )

    @staticmethod
    def _reject(action: ControlAction, reason: str) -> ShieldResult:
        halted = replace(action, mode="IDLE", voltage_v=0.0, current_a=0.0, power_w=0.0, done=True)
        return ShieldResult(
            allowed=False,
            requested_action=action,
            safe_action=halted,
            modified=True,
            interventions=[reason],
            rejection_reason=reason,
        )
