"""Tests for namespace-isolated backend loading and HAL adapter contracts."""

from __future__ import annotations

from pathlib import Path

import pytest

from bms_studio.hal.backend_loader import (
    load_bms_backend,
    load_charger_backend,
    load_load_backend,
)
from bms_studio.hal.base_device import UnsupportedCapabilityError
from bms_studio.hal.mock_devices import create_simulation_rig
from simulation.battery_model import BatteryModelConfig


def test_simultaneous_backend_loading_no_namespace_collision() -> None:
    chg_b = load_charger_backend()
    load_b = load_load_backend()
    bms_b = load_bms_backend()

    assert chg_b.PowerSupply.__name__ == "PowerSupply"
    assert load_b.ElectronicLoad.__name__ == "ElectronicLoad"
    assert bms_b.BQ76952.__name__ == "BQ76952"
    assert chg_b.PowerSupply.__module__.startswith("python_controller")
    assert load_b.ElectronicLoad.__module__.startswith("atorch_backend")


def test_adapters_connect_with_outputs_off_and_canonical_current_signs() -> None:
    rig = create_simulation_rig(BatteryModelConfig(cell_count=4, nominal_capacity_ah=5.0))
    rig.charger_adapter.connect(simulate=True)
    rig.load_adapter.connect(simulate=True)
    rig.bms_adapter.connect(cell_count=4, simulate=True)

    # Outputs MUST remain disabled upon connect
    chg_t = rig.charger_adapter.poll_telemetry()
    load_t = rig.load_adapter.poll_telemetry()
    bms_t = rig.bms_adapter.poll_telemetry()

    assert chg_t.connected and chg_t.output_enabled is False
    assert load_t.connected and load_t.input_enabled is False
    assert bms_t.connected
    # Unmasked cells 1..4 populated; masked cells 5..16 must be None
    assert all(bms_t.cell_voltages_v[i] is not None for i in range(4))
    assert all(bms_t.cell_voltages_v[i] is None for i in range(4, 16))

    # Unsupported capabilities raise cleanly
    with pytest.raises(UnsupportedCapabilityError):
        rig.charger_adapter.set_otp_limit(60.0)
    with pytest.raises(UnsupportedCapabilityError):
        rig.load_adapter.set_mode("DYNAMIC_PULSE")

    # Positive charging current on BMS when charger enabled
    rig.charger_adapter.configure_output(16.8, 2.0)
    rig.charger_adapter.enable_output()
    bms_chg = rig.bms_adapter.poll_telemetry()
    assert bms_chg.current_a is not None and bms_chg.current_a > 1.0

    # Turn off charger cleanly before enabling load
    rig.charger_adapter.disable_output()
    rig.load_adapter.set_mode("CC")
    rig.load_adapter.set_current(3.0)
    rig.load_adapter.enable_input()
    bms_dsg = rig.bms_adapter.poll_telemetry()
    assert bms_dsg.current_a is not None and bms_dsg.current_a < -2.0

    rig.load_adapter.disable_input()
    rig.charger_adapter.disconnect()
    rig.load_adapter.disconnect()
    rig.bms_adapter.disconnect()


def test_bms_protection_quantization_note_and_gg_backup_restore(tmp_path: Path) -> None:
    rig = create_simulation_rig(BatteryModelConfig(cell_count=4))
    rig.bms_adapter.connect(cell_count=4, simulate=True)

    rep = rig.bms_adapter.apply_protection_limits(
        cov_v=4.20,
        cuv_v=2.80,
        occ_a=5.0,
        ocd1_a=10.0,
        create_backup=True,
    )
    assert rep.success
    assert rep.backup_path is not None and Path(rep.backup_path).exists()
    assert rep.readback_summary is not None
    # 2.80 V CUV is quantized to 50.6 mV step (raw 55 -> 2.783 V)
    assert any(d.within_quantization and "CUV" in d.parameter for d in rep.discrepancies)

    exported = rig.bms_adapter.backup_configuration(tmp_path / "manual_backup.gg.csv")
    assert Path(exported).exists()
    dry = rig.bms_adapter.restore_configuration(exported, dry_run=True)
    assert "changed_count" in dry
    rig.bms_adapter.disconnect()
