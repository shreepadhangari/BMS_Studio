"""Hardware Abstraction Layer exports for BMS Studio."""

from bms_studio.hal.backend_loader import (
    BMSBackend,
    BackendRoots,
    ChargerBackend,
    LoadBackend,
    discover_backend_roots,
    load_bms_backend,
    load_charger_backend,
    load_load_backend,
)
from bms_studio.hal.base_device import (
    BaseDeviceAdapter,
    ConnectionState,
    ConnectionStatus,
    DeviceDiagnosticsReport,
    DeviceIdentityInfo,
    DiagnosticCheck,
    HALError,
    UnsupportedCapabilityError,
)
from bms_studio.hal.bms_adapter import (
    BMSProtectionConfigSummary,
    BMSTelemetry,
    BQ76952Adapter,
    ConfigDiscrepancy,
    ConfigurationWriteReport,
)
from bms_studio.hal.charger_adapter import ChargerAdapter, ChargerTelemetry
from bms_studio.hal.load_adapter import ElectronicLoadAdapter, LoadTelemetry
from bms_studio.hal.mock_devices import SimulationRig, create_simulation_rig

__all__ = [
    "BackendRoots",
    "ChargerBackend",
    "LoadBackend",
    "BMSBackend",
    "discover_backend_roots",
    "load_charger_backend",
    "load_load_backend",
    "load_bms_backend",
    "BaseDeviceAdapter",
    "ConnectionState",
    "ConnectionStatus",
    "DeviceIdentityInfo",
    "DiagnosticCheck",
    "DeviceDiagnosticsReport",
    "HALError",
    "UnsupportedCapabilityError",
    "ChargerAdapter",
    "ChargerTelemetry",
    "ElectronicLoadAdapter",
    "LoadTelemetry",
    "BQ76952Adapter",
    "BMSTelemetry",
    "BMSProtectionConfigSummary",
    "ConfigDiscrepancy",
    "ConfigurationWriteReport",
    "SimulationRig",
    "create_simulation_rig",
]
