"""Unscented Kalman Filter (UKF) 2-state 1-RC ECM SOC/SOH estimator."""

from __future__ import annotations

import math
from typing import Optional

import numpy as np

from bms_studio.core.profile_manager import BatteryProfile
from bms_studio.core.system_snapshot import SystemSnapshot
from bms_studio.estimators.base_estimator import (
    BaseStateEstimator,
    EstimatorResult,
    ocv_to_soc_pct,
    soc_pct_to_ocv,
)


class UKFStateEstimator(BaseStateEstimator):
    """2-state Thevenin 1-RC ECM UKF using Merwe scaled sigma points."""

    name = "ukf"
    version = "1.0.0"

    def __init__(self, r1_ohm: float = 0.015, c1_farad: float = 1800.0) -> None:
        super().__init__()
        self._r1 = float(r1_ohm)
        self._c1 = float(c1_farad)
        self._n = 2
        self._alpha = 0.1
        self._beta = 2.0
        self._kappa = 0.0
        self._lambda = (self._alpha ** 2) * (self._n + self._kappa) - self._n
        self._x = np.array([0.5, 0.0], dtype=float)
        self._P = np.diag([1e-2, 1e-3])
        self._Q = np.diag([1e-6, 1e-5])
        self._R = 4e-4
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

    def _weights(self) -> tuple[np.ndarray, np.ndarray]:
        n = self._n
        lam = self._lambda
        wm = np.full(2 * n + 1, 0.5 / (n + lam))
        wc = np.full(2 * n + 1, 0.5 / (n + lam))
        wm[0] = lam / (n + lam)
        wc[0] = wm[0] + (1.0 - self._alpha ** 2 + self._beta)
        return wm, wc

    def _sigma_points(self, x: np.ndarray, P: np.ndarray) -> np.ndarray:
        n = self._n
        scale = math.sqrt(max(1e-9, n + self._lambda))
        P_sym = 0.5 * (P + P.T) + np.eye(n) * 1e-9
        try:
            L = np.linalg.cholesky(P_sym)
        except np.linalg.LinAlgError:
            vals, vecs = np.linalg.eigh(P_sym)
            L = vecs @ np.diag(np.sqrt(np.maximum(vals, 1e-9)))
        pts = np.zeros((2 * n + 1, n), dtype=float)
        pts[0] = x
        for i in range(n):
            pts[i + 1] = x + scale * L[:, i]
            pts[n + i + 1] = x - scale * L[:, i]
        return pts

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
            )

        dt = max(1e-3, snapshot.monotonic_s - (self._last_mono or snapshot.monotonic_s))
        self._last_mono = snapshot.monotonic_s
        cap_as = max(1.0, self._pack_config.nominal_capacity_ah * 3600.0)
        tau = max(0.1, self._r1 * self._c1)
        alpha = math.exp(-dt / tau)
        r0 = self._pack_config.cell_internal_resistance_ohm

        wm, wc = self._weights()
        sigmas = self._sigma_points(self._x, self._P)

        # Propagate sigma points
        sigmas_f = np.zeros_like(sigmas)
        for k in range(sigmas.shape[0]):
            s_k = max(0.0, min(1.0, float(sigmas[k, 0] + (i_pack * dt) / cap_as)))
            v_k = float(alpha * sigmas[k, 1] + self._r1 * (1.0 - alpha) * i_pack)
            sigmas_f[k] = [s_k, v_k]

        x_pred = np.sum(wm[:, None] * sigmas_f, axis=0)
        P_pred = np.array(self._Q, dtype=float)
        for k in range(sigmas_f.shape[0]):
            dx = sigmas_f[k] - x_pred
            P_pred += wc[k] * np.outer(dx, dx)

        # Measurement transform
        z_pts = np.array(
            [
                soc_pct_to_ocv(float(sigmas_f[k, 0]) * 100.0, self._pack_config.chemistry)
                + float(sigmas_f[k, 1])
                + i_pack * r0
                for k in range(sigmas_f.shape[0])
            ],
            dtype=float,
        )
        z_pred = float(np.sum(wm * z_pts))
        S_z = self._R
        P_xz = np.zeros(self._n, dtype=float)
        for k in range(sigmas_f.shape[0]):
            dz = float(z_pts[k] - z_pred)
            dx = sigmas_f[k] - x_pred
            S_z += wc[k] * dz * dz
            P_xz += wc[k] * dx * dz

        K = P_xz / max(1e-9, S_z)
        innov = float(v_cell) - z_pred
        x_upd = x_pred + K * innov
        x_upd[0] = max(0.0, min(1.0, float(x_upd[0])))

        self._x = x_upd
        self._P = P_pred - np.outer(K, K) * S_z
        std_soc = math.sqrt(max(0.0, float(self._P[0, 0])))
        conf = max(0.4, min(0.99, 1.0 - 2.5 * std_soc))
        return EstimatorResult(
            name=self.name,
            version=self.version,
            soc_pct=round(float(self._x[0] * 100.0), 2),
            soh_pct=100.0,
            confidence=round(conf, 3),
            status="OK",
            details={"v_rc_v": round(float(self._x[1]), 4), "innovation_v": round(innov, 4)},
        )
