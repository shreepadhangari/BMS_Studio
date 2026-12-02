"""Cross-device protection coordination and configuration validation (Step 1)."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import List, Optional

from bms_studio.core.profile_manager import BatteryProfile, ProtectionProfile


@dataclass(frozen=True)
class CoordinationRow:
    parameter: str
    battery_limit: str
    bms_limit: str
    instrument_limit: str
    status: str  # "Valid", "Warning", "Invalid"
    explanation: str


@dataclass(frozen=True)
class ProtectionCoordinationReport:
    rows: List[CoordinationRow]
    overall_status: str  # "Valid", "Warning", "Invalid"
    can_start_test: bool
    summary: str
    blocking_reasons: List[str] = field(default_factory=list)


def validate_cross_device_limits(
    battery: BatteryProfile,
    protection: ProtectionProfile,
    *,
    charger_max_v: float = 60.0,
    charger_max_a: float = 10.0,
    charger_max_w: float = 300.0,
    charger_max_ovp_v: float = 61.0,
    charger_max_ocp_a: float = 10.1,
    load_max_v: float = 200.0,
    load_max_a: float = 20.0,
    load_max_w: float = 180.0,
    load_max_mos_temp_c: float = 100.0,
) -> ProtectionCoordinationReport:
    """Validate protection settings across Battery, BQ76952, Charger, and Electronic Load."""
    rows: List[CoordinationRow] = []
    blocking: List[str] = []
    has_warning = False

    n_cells = max(3, min(16, int(battery.series_cells)))
    bms = protection.bms
    chg = protection.charger
    ld = protection.load

    # 1. Cell voltage vs pack voltage consistency
    implied_max_pack = n_cells * battery.max_cell_voltage_v
    implied_min_pack = n_cells * battery.min_cell_voltage_v

    # Maximum Charging Voltage check
    bms_pack_cov = n_cells * bms.cov_threshold_v
    v_reasons: List[str] = []
    v_status = "Valid"
    if chg.voltage_limit_v > battery.max_pack_voltage_v + 1e-4 or chg.voltage_limit_v > implied_max_pack + 1e-4:
        v_status = "Invalid"
        v_reasons.append(
            f"Charger voltage limit ({chg.voltage_limit_v:.2f} V) exceeds battery max ({min(battery.max_pack_voltage_v, implied_max_pack):.2f} V)."
        )
    if chg.voltage_limit_v > charger_max_v:
        v_status = "Invalid"
        v_reasons.append(f"Charger voltage limit ({chg.voltage_limit_v:.2f} V) exceeds SPE6103 rating ({charger_max_v:.1f} V).")
    if chg.ovp_limit_v > charger_max_ovp_v or chg.ovp_limit_v < chg.voltage_limit_v:
        v_status = "Invalid"
        v_reasons.append(
            f"Charger OVP ({chg.ovp_limit_v:.2f} V) must be >= voltage setpoint ({chg.voltage_limit_v:.2f} V) and <= {charger_max_ovp_v:.1f} V."
        )
    if bms.cov_threshold_v < battery.max_cell_voltage_v - 0.02:
        if v_status != "Invalid":
            v_status = "Warning"
        v_reasons.append(
            f"BMS COV ({bms.cov_threshold_v:.3f} V/cell) is below target cell max ({battery.max_cell_voltage_v:.3f} V/cell) and may trip prematurely."
        )
    elif bms.cov_threshold_v > battery.max_cell_voltage_v + 0.15:
        if v_status != "Invalid":
            v_status = "Warning"
        v_reasons.append(
            f"BMS COV ({bms.cov_threshold_v:.3f} V/cell) has >150 mV margin above cell max ({battery.max_cell_voltage_v:.3f} V)."
        )
    if v_status == "Invalid":
        blocking.extend(v_reasons)
    elif v_status == "Warning":
        has_warning = True
    rows.append(
        CoordinationRow(
            parameter="Maximum charging voltage",
            battery_limit=f"{min(battery.max_pack_voltage_v, implied_max_pack):.2f} V ({battery.max_cell_voltage_v:.2f} V/cell)",
            bms_limit=f"{bms_pack_cov:.2f} V ({bms.cov_threshold_v:.3f} V/cell COV)",
            instrument_limit=f"Chg {chg.voltage_limit_v:.2f} V (OVP {chg.ovp_limit_v:.2f} V)",
            status=v_status,
            explanation="; ".join(v_reasons) if v_reasons else "Charger setpoint, OVP, and BMS COV coordinated.",
        )
    )

    # 2. Maximum Charging Current
    i_chg_reasons: List[str] = []
    i_chg_status = "Valid"
    if chg.current_limit_a > battery.max_charge_current_a + 1e-4:
        i_chg_status = "Invalid"
        i_chg_reasons.append(
            f"Charger current ({chg.current_limit_a:.2f} A) exceeds battery max charge current ({battery.max_charge_current_a:.2f} A)."
        )
    if chg.current_limit_a > charger_max_a:
        i_chg_status = "Invalid"
        i_chg_reasons.append(f"Charger current ({chg.current_limit_a:.2f} A) exceeds SPE6103 max ({charger_max_a:.1f} A).")
    if chg.voltage_limit_v * chg.current_limit_a > charger_max_w + 1e-3:
        i_chg_status = "Invalid"
        i_chg_reasons.append(
            f"Charger V*I ({chg.voltage_limit_v * chg.current_limit_a:.1f} W) exceeds SPE6103 {charger_max_w:.0f} W limit."
        )
    if chg.ocp_limit_a > charger_max_ocp_a or chg.ocp_limit_a < chg.current_limit_a:
        i_chg_status = "Invalid"
        i_chg_reasons.append(
            f"Charger OCP ({chg.ocp_limit_a:.2f} A) must be >= current setpoint and <= {charger_max_ocp_a:.1f} A."
        )
    if bms.occ_threshold_a < chg.current_limit_a:
        if i_chg_status != "Invalid":
            i_chg_status = "Warning"
        i_chg_reasons.append(
            f"BMS OCC ({bms.occ_threshold_a:.2f} A) is below charger current limit ({chg.current_limit_a:.2f} A); BMS will trip during CC."
        )
    if i_chg_status == "Invalid":
        blocking.extend(i_chg_reasons)
    elif i_chg_status == "Warning":
        has_warning = True
    rows.append(
        CoordinationRow(
            parameter="Maximum charging current",
            battery_limit=f"{battery.max_charge_current_a:.2f} A",
            bms_limit=f"{bms.occ_threshold_a:.2f} A (OCC)",
            instrument_limit=f"Chg {chg.current_limit_a:.2f} A (OCP {chg.ocp_limit_a:.2f} A)",
            status=i_chg_status,
            explanation="; ".join(i_chg_reasons) if i_chg_reasons else "Charging current & power within battery, BMS, and charger limits.",
        )
    )

    # 3. Minimum Discharge Voltage (accounting for series cell imbalance!)
    bms_pack_cuv = n_cells * bms.cuv_threshold_v
    v_dis_reasons: List[str] = []
    v_dis_status = "Valid"
    if ld.uvp_cutoff_v < max(battery.min_pack_voltage_v, implied_min_pack) - 1e-4:
        v_dis_status = "Invalid"
        v_dis_reasons.append(
            f"Load UVP cutoff ({ld.uvp_cutoff_v:.2f} V) is below battery safe minimum ({max(battery.min_pack_voltage_v, implied_min_pack):.2f} V)."
        )
    if bms.cuv_threshold_v < battery.min_cell_voltage_v - 0.10:
        if v_dis_status != "Invalid":
            v_dis_status = "Warning"
        v_dis_reasons.append(
            f"BMS CUV ({bms.cuv_threshold_v:.3f} V/cell) is >100 mV below cell minimum ({battery.min_cell_voltage_v:.3f} V)."
        )
    if ld.uvp_cutoff_v <= bms_pack_cuv + 0.05 * n_cells and v_dis_status == "Valid":
        v_dis_status = "Warning"
        v_dis_reasons.append(
            "Pack-level UVP cutoff alone cannot protect against cell imbalance; software cell-level cutoff remains mandatory."
        )
    if ld.ovp_limit_v > load_max_v or ld.ovp_limit_v < battery.max_pack_voltage_v:
        v_dis_status = "Invalid"
        v_dis_reasons.append(
            f"Load OVP ({ld.ovp_limit_v:.2f} V) must be >= battery max voltage ({battery.max_pack_voltage_v:.2f} V) and <= {load_max_v:.0f} V."
        )
    if v_dis_status == "Invalid":
        blocking.extend(v_dis_reasons)
    elif v_dis_status == "Warning":
        has_warning = True
    rows.append(
        CoordinationRow(
            parameter="Minimum discharge voltage",
            battery_limit=f"{max(battery.min_pack_voltage_v, implied_min_pack):.2f} V ({battery.min_cell_voltage_v:.2f} V/cell)",
            bms_limit=f"{bms_pack_cuv:.2f} V ({bms.cuv_threshold_v:.3f} V/cell CUV)",
            instrument_limit=f"Load UVP {ld.uvp_cutoff_v:.2f} V (OVP {ld.ovp_limit_v:.2f} V)",
            status=v_dis_status,
            explanation="; ".join(v_dis_reasons) if v_dis_reasons else "Discharge cutoffs protect pack and cells.",
        )
    )

    # 4. Maximum Discharge Current & DL24P Derated Power Envelope
    i_dis_reasons: List[str] = []
    i_dis_status = "Valid"
    # DL24P voltage-dependent SOA derating
    if battery.max_pack_voltage_v > 80.0:
        soa_max_w = 45.0
    elif battery.max_pack_voltage_v > 36.0:
        soa_max_w = 60.0
    else:
        soa_max_w = load_max_w

    if ld.ocp_limit_a > load_max_a:
        i_dis_status = "Invalid"
        i_dis_reasons.append(f"Load OCP ({ld.ocp_limit_a:.2f} A) exceeds DL24P max ({load_max_a:.1f} A).")
    if ld.opp_limit_w > soa_max_w:
        i_dis_status = "Invalid"
        i_dis_reasons.append(
            f"Load OPP ({ld.opp_limit_w:.1f} W) exceeds DL24P SOA derating ({soa_max_w:.0f} W at {battery.max_pack_voltage_v:.1f} V)."
        )
    if ld.ocp_limit_a > battery.max_discharge_current_a + 1.0:
        if i_dis_status != "Invalid":
            i_dis_status = "Warning"
        i_dis_reasons.append(
            f"Load OCP ({ld.ocp_limit_a:.2f} A) is higher than battery max discharge ({battery.max_discharge_current_a:.2f} A); software shield enforces battery limit."
        )
    if bms.ocd1_threshold_a < battery.max_discharge_current_a:
        if i_dis_status != "Invalid":
            i_dis_status = "Warning"
        i_dis_reasons.append(
            f"BMS OCD1 ({bms.ocd1_threshold_a:.2f} A) is lower than battery max discharge ({battery.max_discharge_current_a:.2f} A)."
        )
    if i_dis_status == "Invalid":
        blocking.extend(i_dis_reasons)
    elif i_dis_status == "Warning":
        has_warning = True
    rows.append(
        CoordinationRow(
            parameter="Maximum discharge current",
            battery_limit=f"{battery.max_discharge_current_a:.2f} A",
            bms_limit=f"OCD1 {bms.ocd1_threshold_a:.2f} A / SCD {bms.scd_threshold_a:.1f} A",
            instrument_limit=f"Load OCP {ld.ocp_limit_a:.2f} A / OPP {ld.opp_limit_w:.1f} W (SOA {soa_max_w:.0f} W)",
            status=i_dis_status,
            explanation="; ".join(i_dis_reasons) if i_dis_reasons else "Discharge current & SOA derating coordinated.",
        )
    )

    # 5. Maximum & Minimum Temperature Limits
    t_reasons: List[str] = []
    t_status = "Valid"
    if bms.otc_threshold_c > battery.max_charge_temp_c + 10.0:
        t_status = "Invalid"
        t_reasons.append(
            f"BMS OTC ({bms.otc_threshold_c:.1f} °C) is >10 °C above battery max charge temp ({battery.max_charge_temp_c:.1f} °C)."
        )
    elif bms.otc_threshold_c > battery.max_charge_temp_c:
        t_status = "Warning"
        t_reasons.append(
            f"BMS OTC ({bms.otc_threshold_c:.1f} °C) exceeds battery charge rating ({battery.max_charge_temp_c:.1f} °C); software limit enforces {battery.max_charge_temp_c:.1f} °C."
        )
    if bms.otd_threshold_c > battery.max_discharge_temp_c + 10.0:
        t_status = "Invalid"
        t_reasons.append(
            f"BMS OTD ({bms.otd_threshold_c:.1f} °C) is >10 °C above battery max discharge temp ({battery.max_discharge_temp_c:.1f} °C)."
        )
    if bms.utc_threshold_c < battery.min_charge_temp_c - 2.0:
        if t_status != "Invalid":
            t_status = "Warning"
        t_reasons.append(
            f"BMS UTC ({bms.utc_threshold_c:.1f} °C) is below battery min charge temp ({battery.min_charge_temp_c:.1f} °C)."
        )
    if ld.mos_otp_c > load_max_mos_temp_c or ld.mos_otp_c < 25.0:
        t_status = "Invalid"
        t_reasons.append(f"Load MOS OTP ({ld.mos_otp_c:.1f} °C) outside [25, {load_max_mos_temp_c:.0f}] °C.")

    if t_status == "Invalid":
        blocking.extend(t_reasons)
    elif t_status == "Warning":
        has_warning = True
    rows.append(
        CoordinationRow(
            parameter="Maximum temperature",
            battery_limit=f"Chg [{battery.min_charge_temp_c:.0f}, {battery.max_charge_temp_c:.0f}] °C / Dsg [{battery.min_discharge_temp_c:.0f}, {battery.max_discharge_temp_c:.0f}] °C",
            bms_limit=f"OTC {bms.otc_threshold_c:.0f} °C / OTD {bms.otd_threshold_c:.0f} °C / UTC {bms.utc_threshold_c:.0f} °C",
            instrument_limit=f"Load MOS {ld.mos_otp_c:.0f} °C / Ext {ld.ext_otp_c:.0f} °C",
            status=t_status,
            explanation="; ".join(t_reasons) if t_reasons else "Thermal limits coordinated across battery, BMS, and load.",
        )
    )

    if blocking:
        overall = "Invalid"
        can_start = False
        summary = f"Invalid configuration ({len(blocking)} blocking safety error(s))."
    elif has_warning:
        overall = "Warning"
        can_start = True
        summary = "Configuration valid with warnings; verify margins before testing."
    else:
        overall = "Valid"
        can_start = True
        summary = "All cross-device protection checks passed."

    return ProtectionCoordinationReport(
        rows=rows,
        overall_status=overall,
        can_start_test=can_start,
        summary=summary,
        blocking_reasons=blocking,
    )
