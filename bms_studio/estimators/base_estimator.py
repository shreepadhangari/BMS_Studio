"""Base state-estimation interface and OCV curve definitions."""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import Any, Dict, Optional, Tuple

from bms_studio.core.profile_manager import BatteryProfile
from bms_studio.core.system_snapshot import SystemSnapshot

_CHEMISTRY_OCV_POINTS: Dict[str, Tuple[Tuple[float, float], ...]] = {
    "NMC": (
        (3.00, 0.0),
        (3.30, 5.0),
        (3.48, 15.0),
        (3.60, 30.0),
        (3.72, 50.0),
        (3.88, 70.0),
        (4.02, 85.0),
        (4.14, 95.0),
        (4.20, 100.0),
    ),
    "LCO": (
        (3.00, 0.0),
        (3.55, 10.0),
        (3.72, 30.0),
        (3.82, 50.0),
        (3.95, 70.0),
        (4.10, 90.0),
        (4.20, 100.0),
    ),
    "LFP": (
        (2.50, 0.0),
        (3.05, 5.0),
        (3.22, 15.0),
        (3.28, 30.0),
        (3.31, 50.0),
        (3.34, 75.0),
        (3.37, 90.0),
        (3.45, 97.0),
        (3.65, 100.0),
    ),
}


def ocv_to_soc_pct(cell_v: float, chemistry: str = "NMC") -> float:
    pts = _CHEMISTRY_OCV_POINTS.get(chemistry.upper(), _CHEMISTRY_OCV_POINTS["NMC"])
    if cell_v <= pts[0][0]:
        return pts[0][1]
    if cell_v >= pts[-1][0]:
        return pts[-1][1]
    for (v0, s0), (v1, s1) in zip(pts, pts[1:]):
        if v0 <= cell_v <= v1:
            return s0 + ((cell_v - v0) / (v1 - v0)) * (s1 - s0)
    return pts[-1][1]


def soc_pct_to_ocv(soc_pct: float, chemistry: str = "NMC") -> float:
    pts = _CHEMISTRY_OCV_POINTS.get(chemistry.upper(), _CHEMISTRY_OCV_POINTS["NMC"])
    s = max(0.0, min(100.0, float(soc_pct)))
    if s <= pts[0][1]:
        return pts[0][0]
    if s >= pts[-1][1]:
        return pts[-1][0]
    for (v0, s0), (v1, s1) in zip(pts, pts[1:]):
        if s0 <= s <= s1:
            return v0 + ((s - s0) / (s1 - s0)) * (v1 - v0)
    return pts[-1][0]


def docv_dsoc(soc_pct: float, chemistry: str = "NMC") -> float:
    """Numerical derivative d(OCV)/d(SOC_frac) in V per unit SOC [0..1]."""
    eps = 0.5
    s_hi = min(100.0, soc_pct + eps)
    s_lo = max(0.0, soc_pct - eps)
    if abs(s_hi - s_lo) < 1e-6:
        return 0.5
    dv = soc_pct_to_ocv(s_hi, chemistry) - soc_pct_to_ocv(s_lo, chemistry)
    return max(0.05, dv / ((s_hi - s_lo) / 100.0))


@dataclass(frozen=True)
class EstimatorResult:
    """Standardized output returned by every SOC/SOH estimator plugin."""

    name: str
    version: str
    soc_pct: Optional[float]
    soh_pct: Optional[float] = None
    confidence: Optional[float] = None
    status: str = "OK"  # "OK", "WARMUP", "UNAVAILABLE", "ERROR"
    details: Dict[str, Any] = field(default_factory=dict)


class BaseStateEstimator(ABC):
    """Plugin interface for parallel SOC/SOH algorithms consuming SystemSnapshot."""

    name: str = "base_estimator"
    version: str = "1.0.0"

    def __init__(self) -> None:
        self._pack_config: BatteryProfile = BatteryProfile()

    @abstractmethod
    def reset(
        self,
        pack_config: BatteryProfile,
        initial_snapshot: Optional[SystemSnapshot] = None,
    ) -> None:
        """Reset estimator internal states for a new test/pack."""

    @abstractmethod
    def update(self, snapshot: SystemSnapshot) -> EstimatorResult:
        """Update estimate given the newest immutable SystemSnapshot."""
