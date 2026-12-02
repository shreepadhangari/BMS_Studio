"""Canonical immutable SystemSnapshot shared across GUI, Safety, Logging, Controllers, and Estimators."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from types import MappingProxyType
from typing import Any, Mapping, Optional, Tuple


@dataclass(frozen=True)
class SystemSnapshot:
    """Immutable synchronized snapshot of all instruments, safety, control, and estimation."""

    # Timing & sequence
    timestamp_utc: float
    timestamp_iso: str
    monotonic_s: float
    elapsed_test_s: float
    sequence: int

    # Execution & connection state
    test_state: str
    operating_mode: str
    active_phase: str
    charger_connection: str
    load_connection: str
    bms_connection: str
    simulation_mode: bool

    # BQ76952 BMS measurements (SI units; unavailable = None)
    cell_voltages_v: Tuple[Optional[float], ...]
    active_cell_indices: Tuple[int, ...]
    stack_voltage_v: Optional[float]
    pack_voltage_v: Optional[float]
    ld_voltage_v: Optional[float]
    pack_current_a: Optional[float]  # + = Charging, - = Discharging
    pack_power_w: Optional[float]    # Application-derived from stack_V * CC2_I
    internal_temp_c: Optional[float]
    thermistor_temps_c: Mapping[str, Optional[float]]
    min_cell_voltage_v: Optional[float]
    max_cell_voltage_v: Optional[float]
    avg_cell_voltage_v: Optional[float]
    cell_delta_v: Optional[float]
    max_temp_c: Optional[float]

    # BQ76952 FET, balancing & protection status
    fet_en: Optional[bool]
    chg_fet_on: Optional[bool]
    dsg_fet_on: Optional[bool]
    pchg_fet_on: Optional[bool]
    pdsg_fet_on: Optional[bool]
    balancing_mask: Optional[int]
    balancing_cells: Tuple[int, ...]
    bms_safety_alerts: Tuple[str, ...]
    bms_safety_faults: Tuple[str, ...]
    bms_pf_alerts: Tuple[str, ...]
    bms_pf_faults: Tuple[str, ...]
    bms_alarm_flags: Tuple[str, ...]
    bms_alarm_hex: str
    bms_mode: str
    bms_security_state: str

    # OWON SPE6103 Charger measurements
    charger_output_enabled: Optional[bool]
    charger_voltage_v: Optional[float]
    charger_current_a: Optional[float]
    charger_power_w: Optional[float]
    charger_set_voltage_v: Optional[float]
    charger_set_current_a: Optional[float]
    charger_ovp_v: Optional[float]
    charger_ocp_a: Optional[float]
    charger_mode: str
    charger_fault_active: bool
    charger_fault_summary: str

    # Atorch DL24P Electronic Load measurements
    load_input_enabled: Optional[bool]
    load_voltage_v: Optional[float]
    load_current_a: Optional[float]  # positive sink magnitude
    load_power_w: Optional[float]
    load_resistance_ohm: Optional[float]
    load_mode: str
    load_setpoint: Optional[float]
    load_ovp_v: Optional[float]
    load_ocp_a: Optional[float]
    load_opp_w: Optional[float]
    load_uvp_v: Optional[float]
    load_mos_temp_c: Optional[float]
    load_ntc_temp_c: Optional[float]
    load_fan_rpm: Optional[float]
    load_fault_active: bool
    load_fault_summary: str

    # Calculated test integration
    accumulated_charge_ah: float = 0.0
    accumulated_energy_wh: float = 0.0

    # Controller & SafetyShield state
    controller_name: str = "None"
    controller_version: str = "1.0"
    requested_mode: str = "IDLE"
    requested_voltage_v: Optional[float] = None
    requested_current_a: Optional[float] = None
    requested_power_w: Optional[float] = None
    applied_voltage_v: Optional[float] = None
    applied_current_a: Optional[float] = None
    applied_power_w: Optional[float] = None
    safety_modified: bool = False
    safety_intervention_reason: str = ""
    controller_exec_time_ms: Optional[float] = None

    # SOC / SOH estimator outputs
    soc_coulomb_pct: Optional[float] = None
    soc_ocv_pct: Optional[float] = None
    soc_ekf_pct: Optional[float] = None
    soc_ukf_pct: Optional[float] = None
    soc_ml_pct: Optional[float] = None
    soh_pct: Optional[float] = None
    estimator_confidence: Optional[float] = None
    estimator_model_version: str = ""
    estimator_details: Mapping[str, Any] = field(default_factory=lambda: MappingProxyType({}))

    # Active alarms, warnings & freshness ages
    active_alarms: Tuple[str, ...] = ()
    active_warnings: Tuple[str, ...] = ()
    bms_data_age_s: Optional[float] = None
    charger_data_age_s: Optional[float] = None
    load_data_age_s: Optional[float] = None

    def __post_init__(self) -> None:
        if not isinstance(self.thermistor_temps_c, MappingProxyType):
            object.__setattr__(self, "thermistor_temps_c", MappingProxyType(dict(self.thermistor_temps_c)))
        if not isinstance(self.estimator_details, MappingProxyType):
            object.__setattr__(self, "estimator_details", MappingProxyType(dict(self.estimator_details)))

    @classmethod
    def empty(cls) -> "SystemSnapshot":
        now_utc = datetime.now(timezone.utc)
        return cls(
            timestamp_utc=now_utc.timestamp(),
            timestamp_iso=now_utc.isoformat(timespec="milliseconds"),
            monotonic_s=0.0,
            elapsed_test_s=0.0,
            sequence=0,
            test_state="DISCONNECTED",
            operating_mode="NONE",
            active_phase="IDLE",
            charger_connection="Disconnected",
            load_connection="Disconnected",
            bms_connection="Disconnected",
            simulation_mode=False,
            cell_voltages_v=(None,) * 16,
            active_cell_indices=(),
            stack_voltage_v=None,
            pack_voltage_v=None,
            ld_voltage_v=None,
            pack_current_a=None,
            pack_power_w=None,
            internal_temp_c=None,
            thermistor_temps_c={},
            min_cell_voltage_v=None,
            max_cell_voltage_v=None,
            avg_cell_voltage_v=None,
            cell_delta_v=None,
            max_temp_c=None,
            fet_en=None,
            chg_fet_on=None,
            dsg_fet_on=None,
            pchg_fet_on=None,
            pdsg_fet_on=None,
            balancing_mask=None,
            balancing_cells=(),
            bms_safety_alerts=(),
            bms_safety_faults=(),
            bms_pf_alerts=(),
            bms_pf_faults=(),
            bms_alarm_flags=(),
            bms_alarm_hex="",
            bms_mode="Disconnected",
            bms_security_state="UNKNOWN",
            charger_output_enabled=None,
            charger_voltage_v=None,
            charger_current_a=None,
            charger_power_w=None,
            charger_set_voltage_v=None,
            charger_set_current_a=None,
            charger_ovp_v=None,
            charger_ocp_a=None,
            charger_mode="Disconnected",
            charger_fault_active=False,
            charger_fault_summary="",
            load_input_enabled=None,
            load_voltage_v=None,
            load_current_a=None,
            load_power_w=None,
            load_resistance_ohm=None,
            load_mode="Disconnected",
            load_setpoint=None,
            load_ovp_v=None,
            load_ocp_a=None,
            load_opp_w=None,
            load_uvp_v=None,
            load_mos_temp_c=None,
            load_ntc_temp_c=None,
            load_fan_rpm=None,
            load_fault_active=False,
            load_fault_summary="",
        )
