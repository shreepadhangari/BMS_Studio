"""Coulomb counting SOC estimator with OCV initial anchor."""

from __future__ import annotations

from typing import Optional

from bms_studio.core.profile_manager import BatteryProfile
from bms_studio.core.system_snapshot import SystemSnapshot
from bms_studio.estimators.base_estimator import BaseStateEstimator, EstimatorResult, ocv_to_soc_pct


class CoulombCountingEstimator(BaseStateEstimator):
    """Integrates pack current over monotonic time with resting-OCV initialization."""

    name = "coulomb_counting"
    version = "1.0.0"

    def __init__(self) -> None:
        super().__init__()
        self._soc_pct: Optional[float] = None
        self._last_mono: Optional[float] = None

    def reset(
        self,
        pack_config: BatteryProfile,
        initial_snapshot: Optional[SystemSnapshot] = None,
    ) -> None:
        self._pack_config = pack_config
        self._soc_pct = None
        self._last_mono = None
        if initial_snapshot is not None:
            self.update(initial_snapshot)

    def update(self, snapshot: SystemSnapshot) -> EstimatorResult:
        v_cell = snapshot.avg_cell_voltage_v
        if v_cell is None and snapshot.stack_voltage_v is not None:
            v_cell = snapshot.stack_voltage_v / max(1, self._pack_config.series_cells)

        if self._soc_pct is None:
            if v_cell is None:
                return EstimatorResult(
                    name=self.name,
                    version=self.version,
                    soc_pct=None,
                    status="WARMUP",
                    details={"reason": "Waiting for cell voltage to anchor initial SOC"},
                )
            self._soc_pct = round(ocv_to_soc_pct(v_cell, self._pack_config.chemistry), 3)
            self._last_mono = snapshot.monotonic_s
            return EstimatorResult(
                name=self.name,
                version=self.version,
                soc_pct=round(self._soc_pct, 2),
                soh_pct=100.0,
                confidence=0.75,
                status="OK",
                details={"method": "ocv_anchor"},
            )

        if snapshot.pack_current_a is not None and self._last_mono is not None:
            dt_s = max(0.0, snapshot.monotonic_s - self._last_mono)
            cap_ah = max(1e-4, self._pack_config.nominal_capacity_ah)
            delta_pct = (snapshot.pack_current_a * (dt_s / 3600.0) / cap_ah) * 100.0
            self._soc_pct = max(0.0, min(100.0, self._soc_pct + delta_pct))
        self._last_mono = snapshot.monotonic_s

        return EstimatorResult(
            name=self.name,
            version=self.version,
            soc_pct=round(self._soc_pct, 2),
            soh_pct=100.0,
            confidence=0.80,
            status="OK",
            details={"method": "coulomb_integration"},
        )
