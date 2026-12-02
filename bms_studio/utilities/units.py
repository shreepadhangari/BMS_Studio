"""Canonical unit conversion and sign-convention helpers for BMS Studio."""

from __future__ import annotations

import math
from typing import Iterable, Optional

# TI BQ76952 Data Memory raw quantization constants
BQ_CUV_COV_STEP_MV = 50.6
BQ_DELAY_3P3_STEP_MS = 3.3
BQ_OCC_OCD_SENSE_STEP_MV = 2.0
BQ_SCD_DELAY_STEP_US = 15.0
BQ_SCD_THRESHOLD_MV_LUT: tuple[int, ...] = (
    10, 20, 40, 60, 80, 100, 125, 150, 175, 200, 250, 300, 350, 400, 450, 500
)


def is_finite_number(value: object) -> bool:
    """Return True if value is a finite real number (excluding bool)."""
    if isinstance(value, bool):
        return False
    if not isinstance(value, (int, float)):
        return False
    return math.isfinite(float(value))


def mv_to_v(millivolts: float) -> float:
    return float(millivolts) / 1000.0


def v_to_mv(volts: float) -> float:
    return float(volts) * 1000.0


def ma_to_a(milliamps: float) -> float:
    return float(milliamps) / 1000.0


def a_to_ma(amps: float) -> float:
    return float(amps) * 1000.0


def cuv_cov_raw_to_v(raw_step: int) -> float:
    """Convert BQ76952 CUV/COV threshold register (50.6 mV/LSB) to Volts."""
    return round((int(raw_step) * BQ_CUV_COV_STEP_MV) / 1000.0, 4)


def v_to_cuv_raw(volts: float) -> int:
    """Convert Volts to nearest quantized BQ76952 CUV threshold register (20..80)."""
    raw = int(round((float(volts) * 1000.0) / BQ_CUV_COV_STEP_MV))
    return max(20, min(80, raw))


def v_to_cov_raw(volts: float) -> int:
    """Convert Volts to nearest quantized BQ76952 COV threshold register (20..108)."""
    raw = int(round((float(volts) * 1000.0) / BQ_CUV_COV_STEP_MV))
    return max(20, min(108, raw))


def delay_3p3ms_raw_to_ms(raw_step: int) -> float:
    return round(int(raw_step) * BQ_DELAY_3P3_STEP_MS, 2)


def ms_to_delay_3p3ms_raw(ms: float, max_raw: int = 2047) -> int:
    raw = int(round(float(ms) / BQ_DELAY_3P3_STEP_MS))
    return max(1, min(max_raw, raw))


def occ_ocd_raw_to_amps(raw_step: int, sense_resistor_mohm: float = 1.0) -> float:
    """Convert BQ76952 OCC/OCD1/OCD2 threshold (2 mV sense step) to Amps."""
    if sense_resistor_mohm <= 0:
        raise ValueError("sense_resistor_mohm must be > 0")
    sense_mv = int(raw_step) * BQ_OCC_OCD_SENSE_STEP_MV
    return round(sense_mv / sense_resistor_mohm, 3)


def amps_to_occ_raw(amps: float, sense_resistor_mohm: float = 1.0) -> int:
    """Convert Amps to quantized BQ76952 OCC threshold register (2..62)."""
    if sense_resistor_mohm <= 0:
        raise ValueError("sense_resistor_mohm must be > 0")
    sense_mv = abs(float(amps)) * sense_resistor_mohm
    raw = int(round(sense_mv / BQ_OCC_OCD_SENSE_STEP_MV))
    return max(2, min(62, raw))


def amps_to_ocd_raw(amps: float, sense_resistor_mohm: float = 1.0) -> int:
    """Convert Amps to quantized BQ76952 OCD1/OCD2 threshold register (2..100)."""
    if sense_resistor_mohm <= 0:
        raise ValueError("sense_resistor_mohm must be > 0")
    sense_mv = abs(float(amps)) * sense_resistor_mohm
    raw = int(round(sense_mv / BQ_OCC_OCD_SENSE_STEP_MV))
    return max(2, min(100, raw))


def scd_index_to_amps(index: int, sense_resistor_mohm: float = 1.0) -> float:
    """Convert BQ76952 SCD threshold index (0..15) to Amps."""
    if sense_resistor_mohm <= 0:
        raise ValueError("sense_resistor_mohm must be > 0")
    clamped = max(0, min(len(BQ_SCD_THRESHOLD_MV_LUT) - 1, int(index)))
    return round(BQ_SCD_THRESHOLD_MV_LUT[clamped] / sense_resistor_mohm, 3)


def amps_to_scd_index(amps: float, sense_resistor_mohm: float = 1.0) -> int:
    """Select nearest BQ76952 SCD threshold LUT index (0..15) for target Amps."""
    if sense_resistor_mohm <= 0:
        raise ValueError("sense_resistor_mohm must be > 0")
    target_mv = abs(float(amps)) * sense_resistor_mohm
    best_idx = 0
    best_diff = float("inf")
    for idx, lut_mv in enumerate(BQ_SCD_THRESHOLD_MV_LUT):
        diff = abs(lut_mv - target_mv)
        if diff < best_diff:
            best_diff = diff
            best_idx = idx
    return best_idx


def normalize_pack_current_from_load(load_current_a: Optional[float]) -> Optional[float]:
    """Convert positive load sink current magnitude (A) to canonical pack sign (-A = discharge)."""
    if load_current_a is None or not is_finite_number(load_current_a):
        return None
    return -abs(float(load_current_a))


def safe_min(values: Iterable[Optional[float]]) -> Optional[float]:
    valid = [float(v) for v in values if v is not None and is_finite_number(v)]
    return min(valid) if valid else None


def safe_max(values: Iterable[Optional[float]]) -> Optional[float]:
    valid = [float(v) for v in values if v is not None and is_finite_number(v)]
    return max(valid) if valid else None


def safe_mean(values: Iterable[Optional[float]]) -> Optional[float]:
    valid = [float(v) for v in values if v is not None and is_finite_number(v)]
    return (sum(valid) / len(valid)) if valid else None
