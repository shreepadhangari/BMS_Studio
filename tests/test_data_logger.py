"""Tests for BufferedCSVWriter, MetadataWriter, and ReplayManager."""

from __future__ import annotations

import csv
import json
from dataclasses import replace
from pathlib import Path

import pytest

from bms_studio.core.event_manager import EventSeverity, SystemEvent
from bms_studio.core.profile_manager import BatteryProfile, ProtectionProfile, TestProfile
from bms_studio.core.system_snapshot import SystemSnapshot
from bms_studio.storage.csv_writer import BufferedCSVWriter, CSV_COLUMNS
from bms_studio.storage.metadata_writer import MetadataWriter
from bms_studio.storage.replay_manager import ReplayManager


def test_csv_metadata_roundtrip_and_missing_values_stay_blank(tmp_path: Path) -> None:
    csv_path = tmp_path / "bms_test_unit_001.csv"
    meta_path = csv_path.with_suffix(".meta.json")

    writer = BufferedCSVWriter(csv_path)
    writer.open()
    meta = MetadataWriter(meta_path)
    meta.initialize(
        test_id="uuid-1234",
        test_name="unit_test",
        csv_filename=csv_path.name,
        battery_profile=BatteryProfile(),
        protection_profile=ProtectionProfile(),
        test_profile=TestProfile(),
        device_identities={"bms": {"model": "BQ76952"}},
        active_estimators=["coulomb_counting", "ekf"],
        simulation_mode=True,
    )

    s1 = replace(
        SystemSnapshot.empty(),
        timestamp_utc=1700000000.0,
        timestamp_iso="2023-11-14T22:13:20+00:00",
        monotonic_s=10.0,
        elapsed_test_s=0.0,
        sequence=1,
        cell_voltages_v=(3.71, 3.72, 3.70, 3.71) + (None,) * 12,
        stack_voltage_v=14.84,
        pack_current_a=2.5,
        pack_power_w=37.1,
        soc_coulomb_pct=50.0,
        soc_ekf_pct=50.1,
    )
    s2 = replace(s1, elapsed_test_s=0.5, sequence=2, pack_current_a=2.45, soc_coulomb_pct=50.02, soc_ekf_pct=50.12)
    writer.enqueue(s1)
    writer.enqueue(s2)
    writer.close()

    events = [
        SystemEvent(
            timestamp_utc="2023-11-14T22:13:20+00:00",
            monotonic_s=10.0,
            severity=EventSeverity.INFO,
            category="TEST_START",
            message="Started",
        )
    ]
    meta.finalize(status="COMPLETED", row_count=writer.row_count, events=events, notes="Clean finish")

    with csv_path.open("r", encoding="utf-8") as f:
        rows = list(csv.reader(f))
    assert rows[0] == CSV_COLUMNS
    assert len(rows) == 3
    # Cell 5 index in CSV_COLUMNS must remain empty string rather than "0.0"
    c5_idx = CSV_COLUMNS.index("cell_5_v")
    assert rows[1][c5_idx] == ""

    dataset = ReplayManager.load_test(csv_path)
    assert len(dataset.snapshots) == 2
    assert dataset.duration_s == pytest.approx(0.5)
    assert dataset.snapshots[0].cell_voltages_v[0] == pytest.approx(3.71)
    assert dataset.snapshots[0].cell_voltages_v[4] is None
    assert dataset.snapshots[-1].soc_coulomb_pct == pytest.approx(50.02)
    assert dataset.metadata["status"] == "COMPLETED"

    summary_out = ReplayManager.export_summary_json(dataset, tmp_path / "summary.json")
    summary_data = json.loads(summary_out.read_text(encoding="utf-8"))
    assert summary_data["sample_count"] == 2
    assert summary_data["stack_voltage_max_v"] == pytest.approx(14.84)
    assert summary_data["pack_current_max_a"] == pytest.approx(2.5)
