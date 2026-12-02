"""Tests for deterministic TestEngine state machine, pause/resume, and fault trip."""

from __future__ import annotations

import time
from dataclasses import replace

import pytest

from bms_studio.core.application_manager import ApplicationManager
from bms_studio.core.test_engine import TestState
from bms_studio.storage.replay_manager import ReplayManager


def test_pretest_gate_blocks_when_disconnected() -> None:
    mgr = ApplicationManager(start_telemetry=False)
    try:
        checklist = mgr.test_engine.evaluate_pretest_checklist()
        assert not checklist.ready
        assert len(checklist.checks) == 12
        with pytest.raises(ValueError, match="Pre-test checks failed"):
            mgr.test_engine.start_test()
    finally:
        mgr.shutdown()


def test_full_cccv_pause_resume_stop_and_replay(sim_app) -> None:
    rep = sim_app.apply_configuration_to_instruments(sim_app.active_battery, sim_app.active_protection)
    assert rep.success
    time.sleep(0.4)

    csv_path = sim_app.test_engine.start_test()
    assert sim_app.test_engine.state == TestState.RUNNING
    time.sleep(0.7)

    sim_app.test_engine.pause_test()
    deadline = time.monotonic() + 3.0
    while sim_app.test_engine.state != TestState.PAUSED and time.monotonic() < deadline:
        time.sleep(0.05)
    assert sim_app.test_engine.state == TestState.PAUSED
    # Mutual exclusion safety: both outputs must be OFF while PAUSED
    assert sim_app.devices.charger.poll_telemetry().output_enabled is False
    assert sim_app.devices.load.poll_telemetry().input_enabled is False

    sim_app.test_engine.resume_test()
    assert sim_app.test_engine.state == TestState.RUNNING
    time.sleep(0.6)

    sim_app.test_engine.stop_test()
    assert sim_app.test_engine.state == TestState.COMPLETED
    assert csv_path.exists()

    ds = ReplayManager.load_test(csv_path)
    assert len(ds.snapshots) >= 2
    assert ds.metadata["status"] == "ABORTED"


def test_discharge_mode_and_fault_injection_auto_shutdown(sim_app) -> None:
    sim_app.apply_configuration_to_instruments(sim_app.active_battery, sim_app.active_protection)
    tp_dsg = replace(
        sim_app.active_test,
        operation_mode="CC_DISCHARGE",
        controller_name="cc_discharge",
        target_current_a=2.5,
        cutoff_voltage_v=11.4,
        min_cell_cutoff_v=2.85,
        sampling_interval_s=0.2,
    )
    sim_app.update_profiles(test_profile=tp_dsg)
    time.sleep(0.4)

    csv_path = sim_app.test_engine.start_test()
    time.sleep(0.6)

    # Inject cell overvoltage fault while running -> watchdog must trip FAULT & shut off load/charger
    assert sim_app.devices.simulation_rig is not None
    sim_app.devices.simulation_rig.battery.faults.force_cell_overvoltage_v = 4.45

    deadline = time.monotonic() + 3.0
    while sim_app.test_engine.state != TestState.FAULT and time.monotonic() < deadline:
        time.sleep(0.05)
    assert sim_app.test_engine.state == TestState.FAULT
    assert sim_app.devices.load.poll_telemetry().input_enabled is False
    assert sim_app.devices.charger.poll_telemetry().output_enabled is False

    ds = ReplayManager.load_test(csv_path)
    assert ds.metadata["status"] == "FAULT"
