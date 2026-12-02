"""Core orchestration exports for BMS Studio (lazy-loaded to avoid submodule cycles)."""

from __future__ import annotations

import importlib
from typing import Any

_EXPORT_MAP = {
    "ApplicationManager": ("bms_studio.core.application_manager", "ApplicationManager"),
    "ApplyConfigurationReport": ("bms_studio.core.application_manager", "ApplyConfigurationReport"),
    "ConnectAllResult": ("bms_studio.core.device_manager", "ConnectAllResult"),
    "DeviceManager": ("bms_studio.core.device_manager", "DeviceManager"),
    "EventManager": ("bms_studio.core.event_manager", "EventManager"),
    "EventSeverity": ("bms_studio.core.event_manager", "EventSeverity"),
    "SystemEvent": ("bms_studio.core.event_manager", "SystemEvent"),
    "BatteryProfile": ("bms_studio.core.profile_manager", "BatteryProfile"),
    "BMSProtectionProfile": ("bms_studio.core.profile_manager", "BMSProtectionProfile"),
    "ChargerProtectionProfile": ("bms_studio.core.profile_manager", "ChargerProtectionProfile"),
    "LoadProtectionProfile": ("bms_studio.core.profile_manager", "LoadProtectionProfile"),
    "SoftwareProtectionLimits": ("bms_studio.core.profile_manager", "SoftwareProtectionLimits"),
    "ProtectionProfile": ("bms_studio.core.profile_manager", "ProtectionProfile"),
    "TestProfile": ("bms_studio.core.profile_manager", "TestProfile"),
    "SetupBundleProfile": ("bms_studio.core.profile_manager", "SetupBundleProfile"),
    "ProfileManager": ("bms_studio.core.profile_manager", "ProfileManager"),
    "SystemSnapshot": ("bms_studio.core.system_snapshot", "SystemSnapshot"),
    "TelemetryManager": ("bms_studio.core.telemetry_manager", "TelemetryManager"),
    "TestEngine": ("bms_studio.core.test_engine", "TestEngine"),
    "TestState": ("bms_studio.core.test_engine", "TestState"),
    "PreTestCheckItem": ("bms_studio.core.test_engine", "PreTestCheckItem"),
    "PreTestChecklistResult": ("bms_studio.core.test_engine", "PreTestChecklistResult"),
}

__all__ = list(_EXPORT_MAP.keys())


def __getattr__(name: str) -> Any:
    if name in _EXPORT_MAP:
        mod_name, attr_name = _EXPORT_MAP[name]
        mod = importlib.import_module(mod_name)
        return getattr(mod, attr_name)
    raise AttributeError(f"module 'bms_studio.core' has no attribute '{name}'")
