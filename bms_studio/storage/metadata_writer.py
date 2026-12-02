"""Companion JSON metadata writer for BMS Studio battery tests."""

from __future__ import annotations

import json
from dataclasses import asdict
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

from bms_studio import __version__
from bms_studio.core.event_manager import SystemEvent
from bms_studio.core.profile_manager import BatteryProfile, ProtectionProfile, TestProfile


class MetadataWriter:
    """Writes and updates companion `.meta.json` test metadata files."""

    def __init__(self, json_path: Path) -> None:
        self.json_path = Path(json_path)
        self._data: Dict[str, Any] = {}

    def initialize(
        self,
        *,
        test_id: str,
        test_name: str,
        csv_filename: str,
        battery_profile: BatteryProfile,
        protection_profile: ProtectionProfile,
        test_profile: TestProfile,
        device_identities: Dict[str, Any],
        active_estimators: List[str],
        simulation_mode: bool,
    ) -> Path:
        self.json_path.parent.mkdir(parents=True, exist_ok=True)
        self._data = {
            "test_id": test_id,
            "test_name": test_name,
            "csv_file": csv_filename,
            "status": "IN_PROGRESS",
            "start_timestamp_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "end_timestamp_utc": None,
            "software_version": __version__,
            "simulation_mode": bool(simulation_mode),
            "battery_profile": asdict(battery_profile),
            "protection_limits": asdict(protection_profile),
            "test_mode": test_profile.operation_mode,
            "test_profile": asdict(test_profile),
            "sampling_config": {
                "sampling_interval_s": test_profile.sampling_interval_s,
            },
            "device_identification": device_identities,
            "active_controller": test_profile.controller_name,
            "active_estimators": list(active_estimators),
            "row_count": 0,
            "event_summary": [],
        }
        self._flush_file()
        return self.json_path

    def finalize(
        self,
        *,
        status: str,
        row_count: int,
        events: List[SystemEvent],
        notes: str = "",
    ) -> Path:
        self._data["status"] = status
        self._data["end_timestamp_utc"] = datetime.now(timezone.utc).isoformat(timespec="seconds")
        self._data["row_count"] = int(row_count)
        self._data["notes"] = notes
        self._data["event_summary"] = [
            {
                "timestamp_utc": e.timestamp_utc,
                "severity": e.severity.value,
                "category": e.category,
                "message": e.message,
                "source": e.source,
            }
            for e in events[-200:]
        ]
        self._flush_file()
        return self.json_path

    def _flush_file(self) -> None:
        tmp = self.json_path.with_suffix(".tmp")
        tmp.write_text(json.dumps(self._data, indent=2, default=str), encoding="utf-8")
        tmp.replace(self.json_path)
