"""IR-compensated OCV lookup SOC estimator."""

from __future__ import annotations

from typing import Optional

from bms_studio.core.profile_manager import BatteryProfile
from bms_studio.core.system_snapshot import SystemSnapshot
from bms_studio.estimators.base_estimator import BaseStateEstimator, EstimatorResult, ocv_to_soc_pct


class OCVLookupEstimator(BaseStateEstimator):
    """Estimates SOC directly from IR-compensated mean cell voltage."""

    name = "ocv_lookup"
    version = "1.0.0"

    def reset(
        self,
        pack_config: BatteryProfile,
        initial_snapshot: Optional[SystemSnapshot] = None,
    ) -> None:
        self._pack_config = pack_config

    def update(self, snapshot: SystemSnapshot) -> EstimatorResult:
        v_cell = snapshot.avg_cell_voltage_v
        if v_cell is None and snapshot.stack_voltage_v is not None:
            v_cell = snapshot.stack_voltage_v / max(1, self._pack_config.series_cells)
        if v_cell is None:
            return EstimatorResult(
                name=self.name,
                version=self.version,
                soc_pct=None,
                status="UNAVAILABLE",
            )

        i_pack = float(snapshot.pack_current_a or 0.0)
        # V_cell = OCV + I * R_int  =>  OCV = V_cell - I * R_int
        v_ocv_est = float(v_cell) - i_pack * self._pack_config.cell_internal_resistance_ohm
        soc = ocv_to_soc_pct(v_ocv_est, self._pack_config.chemistry)
        # Lower confidence under high C-rate load
        c_rate = abs(i_pack) / max(0.1, self._pack_config.nominal_capacity_ah)
        conf = max(0.35, min(0.95, 0.95 - 0.35 * c_rate))
        return EstimatorResult(
            name=self.name,
            version=self.version,
            soc_pct=round(soc, 2),
            confidence=round(conf, 3),
            status="OK",
            details={"ir_compensated_ocv_v": round(v_ocv_est, 4)},
        )
