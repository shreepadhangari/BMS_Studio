"""Tests for deterministic SOC/SOH estimators and fault isolation."""

from __future__ import annotations

from dataclasses import replace

from bms_studio.core.profile_manager import BatteryProfile
from bms_studio.core.system_snapshot import SystemSnapshot
from bms_studio.estimators.base_estimator import BaseStateEstimator, EstimatorResult
from bms_studio.estimators.estimator_registry import EstimatorRegistry, EstimatorRunner


class _CrashEstimator(BaseStateEstimator):
    name = "crashy_plugin"
    version = "0.0.1"

    def reset(self, pack_config: BatteryProfile, initial_snapshot=None) -> None:
        self._pack_config = pack_config

    def update(self, snapshot: SystemSnapshot) -> EstimatorResult:
        raise RuntimeError("Simulated estimator NaN failure")


def test_coulomb_ocv_ekf_ukf_estimators_track_charge_increase() -> None:
    reg = EstimatorRegistry()
    runner = EstimatorRunner(reg)
    bat = BatteryProfile(chemistry="NMC", series_cells=4, nominal_capacity_ah=5.0)
    init_snap = replace(
        SystemSnapshot.empty(),
        monotonic_s=0.0,
        stack_voltage_v=14.88,
        avg_cell_voltage_v=3.72,
        pack_current_a=0.0,
    )
    runner.configure(["coulomb_counting", "ocv_lookup", "ekf", "ukf"], bat, init_snap)

    # Simulate 600s of 5A charging (+0.833 Ah on 5 Ah -> +16.67% SOC) with realistic IR rise
    res_1 = None
    for step in range(1, 7):
        v_cell = 3.72 + (step * 0.022) + (5.0 * 0.032)
        snap = replace(
            SystemSnapshot.empty(),
            monotonic_s=float(step * 100),
            stack_voltage_v=v_cell * 4.0,
            avg_cell_voltage_v=v_cell,
            pack_current_a=5.0,
        )
        res_1 = runner.update_all(snap)

    assert res_1 is not None
    assert res_1["coulomb_counting"].soc_pct is not None and res_1["coulomb_counting"].soc_pct > 62.0
    assert res_1["ekf"].soc_pct is not None and 50.0 < res_1["ekf"].soc_pct < 90.0
    assert res_1["ukf"].soc_pct is not None and 50.0 < res_1["ukf"].soc_pct < 90.0
    assert res_1["ocv_lookup"].soc_pct is not None


def test_estimator_runner_isolates_crashing_plugin() -> None:
    reg = EstimatorRegistry()
    reg.register("crashy_plugin", _CrashEstimator)
    runner = EstimatorRunner(reg)
    bat = BatteryProfile(series_cells=4)
    snap0 = replace(SystemSnapshot.empty(), monotonic_s=1.0, stack_voltage_v=14.88, avg_cell_voltage_v=3.72)
    runner.configure(["coulomb_counting", "crashy_plugin"], bat, snap0)
    res = runner.update_all(snap0)

    assert res["coulomb_counting"].status == "OK"
    assert res["crashy_plugin"].status == "ERROR"
    assert res["crashy_plugin"].soc_pct is None
