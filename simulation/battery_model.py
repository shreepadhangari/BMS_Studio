"""Simplified equivalent-circuit battery pack simulator for BMS Studio integration tests.

Disclaimer:
    This simplified ECM + thermal RC model is designed for testing BMS Studio
    workflows, control loops, safety interlocks, fault injection, and visualization.
    It does NOT claim to reproduce full electrochemical diffusion/aging physics.
"""

from __future__ import annotations

import math
import threading
import time
from dataclasses import dataclass, field
from typing import Dict, List, Optional


_CHEMISTRY_OCV_TABLES: Dict[str, tuple[tuple[float, float], ...]] = {
    "NMC": (
        (0.00, 3.00),
        (0.05, 3.30),
        (0.15, 3.48),
        (0.30, 3.60),
        (0.50, 3.72),
        (0.70, 3.88),
        (0.85, 4.02),
        (0.95, 4.14),
        (1.00, 4.20),
    ),
    "LCO": (
        (0.00, 3.00),
        (0.10, 3.55),
        (0.30, 3.72),
        (0.50, 3.82),
        (0.70, 3.95),
        (0.90, 4.10),
        (1.00, 4.20),
    ),
    "LFP": (
        (0.00, 2.50),
        (0.05, 3.05),
        (0.15, 3.22),
        (0.30, 3.28),
        (0.50, 3.31),
        (0.75, 3.34),
        (0.90, 3.37),
        (0.97, 3.45),
        (1.00, 3.65),
    ),
}


def interpolate_ocv(soc: float, chemistry: str = "NMC") -> float:
    table = _CHEMISTRY_OCV_TABLES.get(chemistry.upper(), _CHEMISTRY_OCV_TABLES["NMC"])
    s = max(0.0, min(1.0, float(soc)))
    if s <= table[0][0]:
        return table[0][1]
    if s >= table[-1][0]:
        return table[-1][1]
    for (s0, v0), (s1, v1) in zip(table, table[1:]):
        if s0 <= s <= s1:
            frac = (s - s0) / (s1 - s0)
            return v0 + frac * (v1 - v0)
    return table[-1][1]


@dataclass
class BatteryModelConfig:
    chemistry: str = "NMC"
    cell_count: int = 4
    nominal_capacity_ah: float = 5.0
    initial_soc: float = 0.50
    cell_internal_resistance_ohm: float = 0.025
    ambient_temp_c: float = 25.0
    thermal_capacitance_j_per_k: float = 450.0
    thermal_resistance_k_per_w: float = 3.5
    cell_soc_offsets: Optional[List[float]] = None
    cell_r_scales: Optional[List[float]] = None


@dataclass
class FaultInjectionState:
    charger_disconnected: bool = False
    load_disconnected: bool = False
    bms_comm_failure: bool = False
    force_cell_overvoltage_v: Optional[float] = None
    force_cell_undervoltage_v: Optional[float] = None
    force_overcurrent_a: Optional[float] = None
    force_overtemp_c: Optional[float] = None
    force_fet_fault: bool = False
    force_invalid_measurement: bool = False
    freeze_telemetry: bool = False


class BatteryPackSimulator:
    """Thread-safe coupled ECM + thermal pack simulator shared across mock devices."""

    def __init__(self, config: Optional[BatteryModelConfig] = None) -> None:
        self.config = config or BatteryModelConfig()
        self._lock = threading.RLock()
        self.faults = FaultInjectionState()

        n = max(3, min(16, int(self.config.cell_count)))
        self.cell_count = n
        self.chemistry = self.config.chemistry.upper()
        self.nominal_capacity_ah = float(self.config.nominal_capacity_ah)

        # Create slight realistic imbalance unless explicitly overridden
        offsets = self.config.cell_soc_offsets
        if offsets is None:
            offsets = [((i - (n - 1) / 2.0) * 0.004) for i in range(n)]
        r_scales = self.config.cell_r_scales
        if r_scales is None:
            r_scales = [1.0 + (i % 3) * 0.05 for i in range(n)]

        self.cell_socs: List[float] = [
            max(0.0, min(1.0, self.config.initial_soc + offsets[i]))
            for i in range(n)
        ]
        self.cell_r_ohms: List[float] = [
            max(0.002, self.config.cell_internal_resistance_ohm * r_scales[i])
            for i in range(n)
        ]
        self.cell_temp_c: float = float(self.config.ambient_temp_c)
        self.ic_temp_c: float = float(self.config.ambient_temp_c) + 1.0

        # Active electrical contributions (+ charging into battery, - discharging out)
        self._charger_active: bool = False
        self._charger_v_target: float = 0.0
        self._charger_i_limit: float = 0.0

        self._load_active: bool = False
        self._load_mode: str = "CC"
        self._load_setpoint: float = 0.0

        self._chg_fet_closed: bool = True
        self._dsg_fet_closed: bool = True

        self._pack_current_a: float = 0.0
        self._last_step_t: float = time.monotonic()
        self._frozen_snapshot: Optional[Dict[str, object]] = None

    def reconfigure(self, config: BatteryModelConfig) -> None:
        with self._lock:
            self.__init__(config)

    def set_fet_path(self, chg_closed: bool, dsg_closed: bool) -> None:
        with self._lock:
            self._chg_fet_closed = bool(chg_closed)
            self._dsg_fet_closed = bool(dsg_closed)

    def set_charger_state(self, enabled: bool, v_target: float, i_limit: float) -> None:
        with self._lock:
            self._charger_active = bool(enabled)
            self._charger_v_target = max(0.0, float(v_target))
            self._charger_i_limit = max(0.0, float(i_limit))

    def set_load_state(self, enabled: bool, mode: str, setpoint: float) -> None:
        with self._lock:
            self._load_active = bool(enabled)
            self._load_mode = mode.upper()
            self._load_setpoint = max(0.0, float(setpoint))

    def get_open_circuit_pack_voltage(self) -> float:
        with self._lock:
            return sum(interpolate_ocv(s, self.chemistry) for s in self.cell_socs)

    def get_total_internal_resistance(self) -> float:
        with self._lock:
            return sum(self.cell_r_ohms)

    def step(self, dt_s: Optional[float] = None) -> Dict[str, object]:
        """Advance pack electro-thermal state and return synchronized simulated readings."""
        with self._lock:
            now = time.monotonic()
            if dt_s is None:
                dt = max(0.0, min(5.0, now - self._last_step_t))
            else:
                dt = max(0.0, float(dt_s))
            self._last_step_t = now

            if self.faults.freeze_telemetry and self._frozen_snapshot is not None:
                return dict(self._frozen_snapshot)

            ocvs = [interpolate_ocv(s, self.chemistry) for s in self.cell_socs]
            v_ocv = sum(ocvs)
            r_tot = max(1e-4, sum(self.cell_r_ohms))

            # Determine net pack current (+ charge, - discharge)
            i_pack = 0.0
            if self._charger_active and self._chg_fet_closed:
                if self._charger_v_target > v_ocv:
                    i_cv = (self._charger_v_target - v_ocv) / r_tot
                    i_pack = min(self._charger_i_limit, max(0.0, i_cv))
                else:
                    i_pack = 0.0
            elif self._load_active and self._dsg_fet_closed:
                if self._load_mode == "CC":
                    i_dis = self._load_setpoint
                elif self._load_mode == "CV":
                    v_tgt = self._load_setpoint
                    i_dis = max(0.0, (v_ocv - v_tgt) / r_tot)
                elif self._load_mode == "CR":
                    r_load = max(0.05, self._load_setpoint)
                    i_dis = v_ocv / (r_load + r_tot)
                elif self._load_mode == "CP":
                    p_tgt = self._load_setpoint
                    disc = v_ocv * v_ocv - 4.0 * r_tot * p_tgt
                    if disc >= 0.0:
                        i_dis = (v_ocv - math.sqrt(disc)) / (2.0 * r_tot)
                    else:
                        i_dis = v_ocv / (2.0 * r_tot)
                else:
                    i_dis = 0.0
                i_pack = -max(0.0, i_dis)

            if self.faults.force_overcurrent_a is not None:
                i_pack = float(self.faults.force_overcurrent_a)

            self._pack_current_a = i_pack

            # Integrate SOC per cell
            if dt > 0.0 and self.nominal_capacity_ah > 0.0:
                delta_soc = (i_pack * (dt / 3600.0)) / self.nominal_capacity_ah
                self.cell_socs = [
                    max(0.0, min(1.0, s + delta_soc)) for s in self.cell_socs
                ]

            # Update cell terminal voltages after SOC update
            cell_vs: List[float] = []
            for idx in range(self.cell_count):
                ocv_i = interpolate_ocv(self.cell_socs[idx], self.chemistry)
                v_term = ocv_i + i_pack * self.cell_r_ohms[idx]
                cell_vs.append(max(0.1, round(v_term, 4)))

            if self.faults.force_cell_overvoltage_v is not None and cell_vs:
                cell_vs[0] = float(self.faults.force_cell_overvoltage_v)
            if self.faults.force_cell_undervoltage_v is not None and cell_vs:
                cell_vs[-1] = float(self.faults.force_cell_undervoltage_v)

            stack_v = sum(cell_vs)

            # Thermal RC model
            p_loss = (i_pack * i_pack) * r_tot
            amb = self.config.ambient_temp_c
            c_th = self.config.thermal_capacitance_j_per_k
            r_th = self.config.thermal_resistance_k_per_w
            if dt > 0.0:
                d_temp = ((p_loss - (self.cell_temp_c - amb) / r_th) / c_th) * dt
                self.cell_temp_c = max(-40.0, self.cell_temp_c + d_temp)
                self.ic_temp_c = self.cell_temp_c + 1.0 + 0.08 * abs(i_pack)

            cell_t = (
                float(self.faults.force_overtemp_c)
                if self.faults.force_overtemp_c is not None
                else round(self.cell_temp_c, 2)
            )
            ic_t = (
                float(self.faults.force_overtemp_c) + 0.5
                if self.faults.force_overtemp_c is not None
                else round(self.ic_temp_c, 2)
            )

            snap = {
                "cell_voltages_v": cell_vs,
                "stack_voltage_v": round(stack_v, 4),
                "pack_current_a": round(i_pack, 4),
                "cell_temp_c": cell_t,
                "ic_temp_c": ic_t,
                "mean_soc_pct": round((sum(self.cell_socs) / len(self.cell_socs)) * 100.0, 3),
                "charger_active": self._charger_active and self._chg_fet_closed,
                "load_active": self._load_active and self._dsg_fet_closed,
            }
            self._frozen_snapshot = dict(snap)
            return snap
