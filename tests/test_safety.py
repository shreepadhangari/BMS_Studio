"""Tests for safety validation, mutual exclusion interlocks, SafetyShield, and E-STOP."""

from __future__ import annotations

import math
from dataclasses import replace

from bms_studio.core.event_manager import EventManager
from bms_studio.core.profile_manager import BatteryProfile, ProtectionProfile
from bms_studio.core.system_snapshot import SystemSnapshot
from bms_studio.hal.mock_devices import create_simulation_rig
from bms_studio.safety.limit_validator import validate_cross_device_limits
from bms_studio.safety.safety_interlocks import MutualExclusionInterlock
from bms_studio.safety.safety_shield import ControlAction, SafetyShield
from bms_studio.safety.safety_supervisor import SafetySupervisor
from simulation.battery_model import BatteryModelConfig


def test_cross_device_validation_blocks_unsafe_limits() -> None:
    bat = BatteryProfile(series_cells=4, max_cell_voltage_v=4.20, max_pack_voltage_v=16.8)
    prot = ProtectionProfile()
    rep_ok = validate_cross_device_limits(bat, prot)
    assert rep_ok.can_start_test

    # Unsafe: charger voltage limit far above battery max + OVP
    bad_prot = replace(
        prot,
        charger=replace(prot.charger, voltage_limit_v=24.0, ovp_limit_v=25.0),
    )
    rep_bad = validate_cross_device_limits(bat, bad_prot)
    assert not rep_bad.can_start_test
    assert rep_bad.overall_status == "Invalid"
    assert len(rep_bad.blocking_reasons) > 0


def test_mutual_exclusion_interlock_never_allows_simultaneous_operation() -> None:
    interlock = MutualExclusionInterlock(current_decay_threshold_a=0.08)
    safe_idle = SystemSnapshot.empty()
    # Disconnected devices cannot enable either charger or load
    assert not interlock.can_enable_charger(safe_idle).allowed
    assert not interlock.can_enable_load(safe_idle).allowed

    # Both connected & OFF, FETs ON
    ready_snap = replace(
        safe_idle,
        charger_connection="Connected",
        load_connection="Connected",
        bms_connection="Connected",
        charger_output_enabled=False,
        load_input_enabled=False,
        charger_current_a=0.0,
        load_current_a=0.0,
        pack_current_a=0.0,
        chg_fet_on=True,
        dsg_fet_on=True,
    )
    assert interlock.can_enable_charger(ready_snap).allowed
    assert interlock.can_enable_load(ready_snap).allowed

    # If load is ON, charger enable MUST be blocked
    load_on = replace(ready_snap, load_input_enabled=True, load_current_a=2.0, pack_current_a=-2.0)
    assert not interlock.can_enable_charger(load_on).allowed

    # If charger is ON, load enable MUST be blocked
    chg_on = replace(ready_snap, charger_output_enabled=True, charger_current_a=2.0, pack_current_a=2.0)
    assert not interlock.can_enable_load(chg_on).allowed


def test_safety_shield_clamps_unsafe_rl_actions_and_rejects_nan_or_stale() -> None:
    bat = BatteryProfile(series_cells=4, max_pack_voltage_v=16.8, max_charge_current_a=5.0)
    prot = ProtectionProfile()
    shield = SafetyShield(max_snapshot_age_s=2.0)

    healthy = replace(
        SystemSnapshot.empty(),
        monotonic_s=100.0,
        test_state="RUNNING",
        charger_connection="Connected",
        load_connection="Connected",
        bms_connection="Connected",
        bms_data_age_s=0.1,
        charger_data_age_s=0.1,
        load_data_age_s=0.1,
        stack_voltage_v=14.8,
        min_cell_voltage_v=3.65,
        max_cell_voltage_v=3.70,
        max_temp_c=26.0,
        chg_fet_on=True,
        dsg_fet_on=True,
    )

    # Excessive current from an unconstrained RL action is clamped safely
    wild_action = ControlAction(mode="CC_CHARGE", voltage_v=25.0, current_a=15.0, controller_name="rl_test")
    res = shield.filter(wild_action, healthy, bat, prot)
    assert res.allowed
    assert res.modified
    assert res.safe_action.voltage_v is not None and res.safe_action.voltage_v <= bat.max_pack_voltage_v
    assert res.safe_action.current_a is not None and res.safe_action.current_a <= prot.charger.current_limit_a

    # NaN action is blocked outright
    nan_action = ControlAction(mode="CC_CHARGE", voltage_v=math.nan, current_a=2.0)
    res_nan = shield.filter(nan_action, healthy, bat, prot)
    assert not res_nan.allowed
    assert res_nan.safe_action.mode == "IDLE"

    # Stale telemetry is rejected
    stale = replace(healthy, bms_data_age_s=10.0)
    res_stale = shield.filter(ControlAction(mode="CC_CHARGE", voltage_v=16.8, current_a=1.0), stale, bat, prot)
    assert not res_stale.allowed


def test_estop_deenergizes_all_instruments_and_latches() -> None:
    events = EventManager()
    sup = SafetySupervisor(events)
    rig = create_simulation_rig(BatteryModelConfig(cell_count=4))
    rig.charger_adapter.connect(simulate=True)
    rig.load_adapter.connect(simulate=True)
    rig.bms_adapter.connect(cell_count=4, simulate=True)

    rig.charger_adapter.configure_output(16.8, 2.0)
    rig.charger_adapter.enable_output()
    assert rig.charger_adapter.poll_telemetry().output_enabled is True

    rec = sup.trigger_estop(
        "Unit test E-STOP",
        charger_adapter=rig.charger_adapter,
        load_adapter=rig.load_adapter,
        bms_adapter=rig.bms_adapter,
    )
    assert sup.estop.is_latched
    assert rec.charger_disabled_verified is True
    assert rec.load_disabled_verified is True
    assert rig.charger_adapter.poll_telemetry().output_enabled is False
    assert rig.load_adapter.poll_telemetry().input_enabled is False

    # Critical BMS fault path also opens BQ76952 FETs explicitly
    sup.estop.clear_latch("Inspected for critical FET open check")
    sup.trigger_estop(
        "Critical BMS fault E-STOP",
        charger_adapter=rig.charger_adapter,
        load_adapter=rig.load_adapter,
        bms_adapter=rig.bms_adapter,
        open_bms_fets_on_critical_bms_fault=True,
    )
    bms_fets = rig.bms_adapter.get_fet_status()
    assert not bms_fets["chg_fet_on"] and not bms_fets["dsg_fet_on"]
