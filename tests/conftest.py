"""Shared pytest configuration and isolated temporary XDG storage fixtures."""

from __future__ import annotations

import os
import sys
from pathlib import Path

import pytest

# Force offscreen Qt rendering for headless Linux/Windows CI environments
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

BMS_STUDIO_ROOT = Path(__file__).resolve().parents[1]
if str(BMS_STUDIO_ROOT) not in sys.path:
    sys.path.insert(0, str(BMS_STUDIO_ROOT))


@pytest.fixture(autouse=True)
def isolated_user_dirs(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Ensure every test uses clean temporary data/config dirs rather than user home or repo."""
    data_dir = tmp_path / "bms_data"
    cfg_dir = tmp_path / "bms_config"
    data_dir.mkdir(parents=True, exist_ok=True)
    cfg_dir.mkdir(parents=True, exist_ok=True)
    monkeypatch.setenv("BMS_STUDIO_DATA_DIR", str(data_dir))
    monkeypatch.setenv("BMS_STUDIO_CONFIG_DIR", str(cfg_dir))
    return data_dir


@pytest.fixture()
def sim_app():
    """Provide an ApplicationManager running coupled simulated hardware with fast telemetry."""
    from bms_studio.core.application_manager import ApplicationManager

    mgr = ApplicationManager(start_telemetry=False)
    mgr.set_simulation_mode(True)
    mgr.devices.connect_all()
    mgr.telemetry.set_sampling_interval(0.2)
    mgr.telemetry.start()
    try:
        yield mgr
    finally:
        mgr.shutdown()
