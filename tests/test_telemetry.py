"""Tests for TelemetryManager snapshot construction, None preservation, and data age."""

from __future__ import annotations

import time

from bms_studio.core.system_snapshot import SystemSnapshot


def test_telemetry_builds_snapshot_preserving_masked_cells_and_derived_power(sim_app) -> None:
    sim_app.apply_configuration_to_instruments(sim_app.active_battery, sim_app.active_protection)

    deadline = time.monotonic() + 3.0
    snap = sim_app.telemetry.get_latest()
    while snap.sequence < 2 and time.monotonic() < deadline:
        time.sleep(0.05)
        snap = sim_app.telemetry.get_latest()

    assert isinstance(snap, SystemSnapshot)
    assert snap.sequence >= 2
    assert snap.simulation_mode is True
    # 4S NMC active battery: cells 1..4 populated, cells 5..16 MUST remain None
    assert all(snap.cell_voltages_v[i] is not None for i in range(4))
    assert all(snap.cell_voltages_v[i] is None for i in range(4, 16))
    assert snap.stack_voltage_v is not None and snap.stack_voltage_v > 10.0
    assert snap.pack_power_w is not None
    assert snap.bms_data_age_s is not None and snap.bms_data_age_s < 2.0


def test_telemetry_data_age_grows_when_bms_comms_drop(sim_app) -> None:
    time.sleep(0.3)
    rig = sim_app.devices.simulation_rig
    assert rig is not None
    rig.battery.faults.bms_comm_failure = True
    time.sleep(0.8)
    snap = sim_app.telemetry.get_latest()
    assert snap.bms_data_age_s is not None and snap.bms_data_age_s >= 0.4
    assert snap.cell_voltages_v[0] is None
