"""Extended Kalman Filter (EKF) 2-state 1-RC ECM SOC/SOH estimator."""

from __future__ import annotations

import math
from typing import Optional

import numpy as np

from bms_studio.core.profile_manager import BatteryProfile
from bms_studio.core.system_snapshot import SystemSnapshot
from bms_studio.estimators.base_estimator import (
    BaseStateEstimator,
    EstimatorResult,
    docv_dsoc,
    ocv_to_soc_pct,
    soc_pct_to_ocv,
)


class EKFStateEstimator(BaseStateEstimator):
    """2-state Thevenin 1-RC ECM EKF tracking [SOC_frac, V_rc1]."""

    name = "ekf"
    version = "1.0.0"

    def __init__(self, r1_ohm: float = 0.015, c1_farad: float = 1800.0) -> None:
        super().__init__()
        self._r1 = float(r1_ohm)
        self._c1 = float(c1_farad)
        self._x = np.array([0.5, 0.0], dtype=float)  # [soc_frac, v_rc]
        self._P = np.diag([1e-2, 1e-3])
        self._Q = np.diag([1e-6, 1e-5])
        self._R = np.array([[4e-4]], dtype=float)  # (20 mV)^2 measurement variance
        self._initialized = False
        self._last_mono: Optional[float] = None

    def reset(
        self,
        pack_config: BatteryProfile,
        initial_snapshot: Optional[SystemSnapshot] = None,
    ) -> None:
        self._pack_config = pack_config
        self._x = np.array([0.5, 0.0], dtype=float)
        self._P = np.diag([1e-2, 1e-3])
        self._initialized = False
        self._last_mono = None
        if initial_snapshot is not None:
            self.update(initial_snapshot)

    def update(self, snapshot: SystemSnapshot) -> EstimatorResult:
        v_cell = snapshot.avg_cell_voltage_v
        if v_cell is None and snapshot.stack_voltage_v is not None:
            v_cell = snapshot.stack_voltage_v / max(1, self._pack_config.series_cells)

        if v_cell is None:
            return EstimatorResult(
                name=self.name,
                version=self.version,
                soc_pct=round(float(self._x[0] * 100.0), 2) if self._initialized else None,
                status="UNAVAILABLE",
            )

        i_pack = float(snapshot.pack_current_a or 0.0)
        if not self._initialized:
            v_ocv_est = float(v_cell) - i_pack * self._pack_config.cell_internal_resistance_ohm
            init_soc = ocv_to_soc_pct(v_ocv_est, self._pack_config.chemistry) / 100.0
            self._x = np.array([max(0.0, min(1.0, init_soc)), 0.0], dtype=float)
            self._initialized = True
            self._last_mono = snapshot.monotonic_s
            return EstimatorResult(
                name=self.name,
                version=self.version,
                soc_pct=round(float(self._x[0] * 100.0), 2),
                soh_pct=100.0,
                confidence=0.80,
                status="OK",
                details={"v_rc_v": 0.0, "innovation_v": 0.0},
            )

        dt = max(1e-3, snapshot.monotonic_s - (self._last_mono or snapshot.monotonic_s))
        self._last_mono = snapshot.monotonic_s

        cap_as = max(1.0, self._pack_config.nominal_capacity_ah * 3600.0)
        tau = max(0.1, self._r1 * self._c1)
        alpha = math.exp(-dt / tau)

        # State prediction
        soc_pred = max(0.0, min(1.0, float(self._x[0] + (i_pack * dt) / cap_as)))
        vrc_pred = float(alpha * self._x[1] + self._r1 * (1.0 - alpha) * i_pack)
        x_pred = np.array([soc_pred, vrc_pred], dtype=float)

        F = np.array([[1.0, 0.0], [0.0, alpha]], dtype=float)
        P_pred = F @ self._P @ F.T + self._Q

        # Measurement model: V_cell = OCV(soc) + V_rc + I * R0
        r0 = self._pack_config.cell_internal_resistance_ohm
        ocv = soc_pct_to_ocv(soc_pred * 100.0, self._pack_config.chemistry)
        v_pred = ocv + vrc_pred + i_pack * r0
        innov = float(v_cell) - v_pred

        slope = docv_dsoc(soc_pred * 100.0, self._pack_config.chemistry)
        H = np.array([[slope, 1.0]], dtype=float)
        S = H @ P_pred @ H.T + self._R
        K = (P_pred @ H.T) / float(S[0, 0])

        x_upd = x_pred + (K.flatten() * innov)
        x_upd[0] = max(0.0, min(1.0, float(x_upd[0])))
        I_mat = np.eye(2)
        self._x = x_upd
        self._P = (I_mat - K @ H) @ P_pred

        std_soc = math.sqrt(max(0.0, float(self._P[0, 0])))
        conf = max(0.4, min(0.99, 1.0 - 2.5 * std_soc))
        return EstimatorResult(
            name=self.name,
            version=self.version,
            soc_pct=round(float(self._x[0] * 100.0), 2),
            soh_pct=100.0,
            confidence=round(conf, 3),
            status="OK",
            details={
                "v_rc_v": round(float(self._x[1]), 4),
                "innovation_v": round(innov, 4),
                "soc_std_pct": round(std_soc * 100.0, 3),
            },
        )
