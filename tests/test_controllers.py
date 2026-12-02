"""Tests for deterministic charge/discharge controllers, RL template, and timeouts."""

from __future__ import annotations

import time
from dataclasses import replace

import pytest

from bms_studio.controllers.base_controller import BaseController
from bms_studio.controllers.controller_registry import ControllerRegistry
from bms_studio.core.system_snapshot import SystemSnapshot
from bms_studio.plugins.ml_controller_template import RLPolicyControllerTemplate
from bms_studio.safety.safety_shield import ControlAction


def test_cccv_controller_transitions_cc_to_cv_and_terminates() -> None:
    reg = ControllerRegistry()
    ctrl = reg.create("cccv_charger")
    ctrl.reset(
        {
            "target_voltage_v": 16.8,
            "target_current_a": 2.5,
            "termination_current_a": 0.25,
            "max_cell_cutoff_v": 4.22,
            "max_duration_s": 3600.0,
        }
    )

    s_cc = replace(SystemSnapshot.empty(), monotonic_s=1.0, stack_voltage_v=15.0, max_cell_voltage_v=3.75, pack_current_a=2.5)
    a1 = ctrl.compute_action(s_cc)
    assert a1.mode == "CC_CHARGE" and not a1.done and a1.current_a == pytest.approx(2.5)

    # Reach CV plateau above termination current
    s_cv = replace(SystemSnapshot.empty(), monotonic_s=5.0, stack_voltage_v=16.79, max_cell_voltage_v=4.19, pack_current_a=1.2)
    a2 = ctrl.compute_action(s_cv)
    assert a2.mode == "CV_CHARGE" and not a2.done

    # Taper current below 0.25 A triggers clean termination
    s_done = replace(SystemSnapshot.empty(), monotonic_s=10.0, stack_voltage_v=16.80, max_cell_voltage_v=4.20, pack_current_a=0.18)
    a3 = ctrl.compute_action(s_done)
    assert a3.done and a3.mode == "IDLE"


def test_discharge_controllers_stop_at_pack_or_cell_cutoff() -> None:
    reg = ControllerRegistry()
    cc_d = reg.create("cc_discharge")
    cc_d.reset({"target_current_a": 3.0, "cutoff_voltage_v": 11.4, "min_cell_cutoff_v": 2.85})

    s_run = replace(SystemSnapshot.empty(), monotonic_s=1.0, stack_voltage_v=14.5, min_cell_voltage_v=3.60)
    a1 = cc_d.compute_action(s_run)
    assert a1.mode == "CC_DISCHARGE" and not a1.done

    s_low_cell = replace(SystemSnapshot.empty(), monotonic_s=2.0, stack_voltage_v=11.6, min_cell_voltage_v=2.84)
    a2 = cc_d.compute_action(s_low_cell)
    assert a2.done and a2.mode == "IDLE"

    cp_d = reg.create("cp_discharge")
    cp_d.reset({"target_power_w": 50.0, "cutoff_voltage_v": 11.4, "min_cell_cutoff_v": 2.85})
    a_cp = cp_d.compute_action(s_run)
    assert a_cp.mode == "CP_DISCHARGE" and a_cp.power_w == pytest.approx(50.0)


class _SlowController(BaseController):
    name = "slow_faulty"
    version = "0.1"

    def reset(self, config) -> None:
        self._config = dict(config)

    def compute_action(self, snapshot: SystemSnapshot) -> ControlAction:
        time.sleep(0.4)
        return ControlAction(mode="IDLE")


def test_controller_timeout_enforcement_and_rl_template() -> None:
    reg = ControllerRegistry()
    slow = _SlowController()
    with pytest.raises(TimeoutError):
        reg.execute_with_timeout(slow, SystemSnapshot.empty(), timeout_s=0.05)

    rl = RLPolicyControllerTemplate()
    rl.reset({"target_voltage_v": 16.8, "target_current_a": 2.0})
    act = rl.compute_action(replace(SystemSnapshot.empty(), monotonic_s=1.0, stack_voltage_v=15.0, max_temp_c=25.0))
    assert act.mode in ("CC_CHARGE", "CV_CHARGE", "IDLE")
