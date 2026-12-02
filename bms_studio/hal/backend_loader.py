"""Safe, collision-free loader for the three preserved hardware backend packages.

Notice that both `Charge REA/python_controller` and `Load REA/atorch/python_controller`
use the package name `python_controller`. `Charge REA` uses absolute imports
(`from python_controller...`), whereas `Load REA/atorch` uses relative imports
(`from .config...`). This loader keeps `Charge REA` under `python_controller` and
mounts `Load REA/atorch/python_controller` under an isolated alias package
`atorch_backend`, eliminating runtime import collisions without modifying any
original backend files.
"""

from __future__ import annotations

import importlib
import importlib.util
import os
import sys
from dataclasses import dataclass
from pathlib import Path
from types import ModuleType
from typing import Optional

from bms_studio.utilities.paths import get_bundle_root


@dataclass(frozen=True)
class BackendRoots:
    charge_root: Path
    load_root: Path
    bms_root: Path


@dataclass(frozen=True)
class ChargerBackend:
    root: Path
    pkg: ModuleType
    PowerSupply: type
    ConnectionConfig: type
    DeviceLimits: type
    SerialTransport: type
    ProtocolHandler: type
    OutputState: type
    OperatingMode: type
    OwonError: type
    CommunicationError: type
    ConnectionError: type
    SafetyError: type
    DeviceError: type
    TimeoutError: type


@dataclass(frozen=True)
class LoadBackend:
    root: Path
    pkg: ModuleType
    ElectronicLoad: type
    DL24PConfig: type
    HardwareLimits: type
    OperatingMode: type
    ProtectionConfig: type
    ProtectionManager: type
    MockHIDTransport: type
    LinuxHidrawTransport: type
    WindowsHIDTransport: type
    HidApiTransport: type
    LibUSBTransport: type
    enumerate_all_devices: object
    create_transport: object
    AtorchError: type
    DeviceNotFoundError: type
    DeviceConnectionError: type
    CommunicationError: type
    ResponseTimeoutError: type
    SafetyViolationError: type
    ProtectionTripError: type
    UnsupportedModeError: type


@dataclass(frozen=True)
class BMSBackend:
    root: Path
    BQ76952: type
    I2CTransport: type
    MockI2CTransport: type
    MockDeviceState: type
    MockFaultConfig: type
    RetryPolicy: type
    VoltageMonitor: type
    CurrentMonitor: type
    PowerMonitor: type
    TemperatureMonitor: type
    FETController: type
    ProtectionMonitor: type
    BalancingController: type
    DataMemoryManager: type
    ConfigurationManager: type
    DiagnosticManager: type
    CalibrationManager: type
    BMSTransportError: type
    I2CNackError: type
    I2CTimeoutError: type
    I2CCRCError: type
    SafetyLockError: type
    VerificationError: type
    ConfigUpdateError: type


def discover_backend_roots(
    charge_root: Optional[Path] = None,
    load_root: Optional[Path] = None,
    bms_root: Optional[Path] = None,
) -> BackendRoots:
    """Resolve roots for Charge REA, Load REA/atorch, and BQS REA."""
    bundle_root = get_bundle_root()
    workspace_parent = Path(__file__).resolve().parents[3]

    def _pick(explicit: Optional[Path], env_name: str, bundled_rel: str, sibling_rel: str) -> Path:
        candidates = []
        if explicit is not None:
            candidates.append(Path(explicit))
        env_val = os.environ.get(env_name)
        if env_val:
            candidates.append(Path(env_val))
        candidates.append(bundle_root / "backends" / bundled_rel)
        candidates.append(bundle_root / sibling_rel)
        candidates.append(workspace_parent / sibling_rel)
        for cand in candidates:
            if cand.exists():
                return cand.resolve()
        return (workspace_parent / sibling_rel).resolve()

    return BackendRoots(
        charge_root=_pick(charge_root, "BMS_STUDIO_CHARGE_BACKEND", "charge_rea", "Charge REA"),
        load_root=_pick(load_root, "BMS_STUDIO_LOAD_BACKEND", "load_rea", os.path.join("Load REA", "atorch")),
        bms_root=_pick(bms_root, "BMS_STUDIO_BMS_BACKEND", "bqs_rea", "BQS REA"),
    )


def _load_package_under_alias(alias: str, package_dir: Path) -> ModuleType:
    """Load a relative-import-based Python package under an isolated alias name."""
    if alias in sys.modules:
        existing = sys.modules[alias]
        existing_file = getattr(existing, "__file__", "") or ""
        if str(package_dir.resolve()) in str(Path(existing_file).resolve()):
            return existing

    init_py = package_dir / "__init__.py"
    if not init_py.exists():
        raise FileNotFoundError(f"Package __init__.py not found at {init_py}")

    spec = importlib.util.spec_from_file_location(
        alias,
        str(init_py),
        submodule_search_locations=[str(package_dir)],
    )
    if spec is None or spec.loader is None:
        raise ImportError(f"Failed to create module spec for {alias} from {package_dir}")

    module = importlib.util.module_from_spec(spec)
    sys.modules[alias] = module
    try:
        spec.loader.exec_module(module)
    except Exception:
        sys.modules.pop(alias, None)
        raise
    return module


def load_charger_backend(charge_root: Optional[Path] = None) -> ChargerBackend:
    """Load the OWON SPE6103 backend from Charge REA."""
    roots = discover_backend_roots(charge_root=charge_root)
    c_root = roots.charge_root
    pkg_dir = c_root / "python_controller"
    if not pkg_dir.exists():
        raise FileNotFoundError(f"Charge REA backend not found at {pkg_dir}")

    # Ensure python_controller in sys.modules comes from Charge REA, not Load REA
    existing = sys.modules.get("python_controller")
    if existing is not None:
        existing_file = Path(getattr(existing, "__file__", "")).resolve()
        if pkg_dir.resolve() not in existing_file.parents:
            for key in list(sys.modules.keys()):
                if key == "python_controller" or key.startswith("python_controller."):
                    del sys.modules[key]

    root_str = str(c_root)
    if root_str not in sys.path:
        sys.path.insert(0, root_str)

    pkg = importlib.import_module("python_controller")
    transport_mod = importlib.import_module("python_controller.transport")
    exceptions_mod = importlib.import_module("python_controller.exceptions")
    protocol_mod = importlib.import_module("python_controller.protocol")
    config_mod = importlib.import_module("python_controller.config")
    psu_mod = importlib.import_module("python_controller.power_supply")

    return ChargerBackend(
        root=c_root,
        pkg=pkg,
        PowerSupply=psu_mod.PowerSupply,
        ConnectionConfig=config_mod.ConnectionConfig,
        DeviceLimits=config_mod.DeviceLimits,
        SerialTransport=transport_mod.SerialTransport,
        ProtocolHandler=protocol_mod.ProtocolHandler,
        OutputState=protocol_mod.OutputState,
        OperatingMode=protocol_mod.OperatingMode,
        OwonError=exceptions_mod.OwonError,
        CommunicationError=exceptions_mod.CommunicationError,
        ConnectionError=exceptions_mod.ConnectionError,
        SafetyError=exceptions_mod.SafetyError,
        DeviceError=exceptions_mod.DeviceError,
        TimeoutError=exceptions_mod.TimeoutError,
    )


def load_load_backend(load_root: Optional[Path] = None) -> LoadBackend:
    """Load the Atorch DL24P backend under isolated namespace `atorch_backend`."""
    roots = discover_backend_roots(load_root=load_root)
    l_root = roots.load_root
    pkg_dir = l_root / "python_controller"
    if not pkg_dir.exists():
        raise FileNotFoundError(f"Load REA backend not found at {pkg_dir}")

    pkg = _load_package_under_alias("atorch_backend", pkg_dir)
    return LoadBackend(
        root=l_root,
        pkg=pkg,
        ElectronicLoad=pkg.ElectronicLoad,
        DL24PConfig=pkg.DL24PConfig,
        HardwareLimits=pkg.HardwareLimits,
        OperatingMode=pkg.OperatingMode,
        ProtectionConfig=pkg.ProtectionConfig,
        ProtectionManager=pkg.ProtectionManager,
        MockHIDTransport=pkg.MockHIDTransport,
        LinuxHidrawTransport=pkg.LinuxHidrawTransport,
        WindowsHIDTransport=pkg.WindowsHIDTransport,
        HidApiTransport=pkg.HidApiTransport,
        LibUSBTransport=pkg.LibUSBTransport,
        enumerate_all_devices=pkg.enumerate_all_devices,
        create_transport=pkg.create_transport,
        AtorchError=pkg.AtorchError,
        DeviceNotFoundError=pkg.DeviceNotFoundError,
        DeviceConnectionError=pkg.DeviceConnectionError,
        CommunicationError=pkg.CommunicationError,
        ResponseTimeoutError=pkg.ResponseTimeoutError,
        SafetyViolationError=pkg.SafetyViolationError,
        ProtectionTripError=pkg.ProtectionTripError,
        UnsupportedModeError=pkg.UnsupportedModeError,
    )


def load_bms_backend(bms_root: Optional[Path] = None) -> BMSBackend:
    """Load the TI BQ76952 backend from BQS REA."""
    roots = discover_backend_roots(bms_root=bms_root)
    b_root = roots.bms_root
    pkg_dir = b_root / "bms_backend"
    if not pkg_dir.exists():
        raise FileNotFoundError(f"BQS REA backend not found at {pkg_dir}")

    spec_path = b_root / "docs" / "bq76952_spec_map.json"
    if spec_path.exists() and not os.environ.get("BMS_SPEC_PATH"):
        os.environ["BMS_SPEC_PATH"] = str(spec_path)

    b_str = str(b_root)
    if b_str not in sys.path:
        sys.path.insert(0, b_str)

    dev_mod = importlib.import_module("bms_backend.device")
    tr_mod = importlib.import_module("bms_backend.transport")
    bms_mod = importlib.import_module("bms_backend.bms")
    exc_mod = importlib.import_module("bms_backend.exceptions")

    return BMSBackend(
        root=b_root,
        BQ76952=dev_mod.BQ76952,
        I2CTransport=tr_mod.I2CTransport,
        MockI2CTransport=tr_mod.MockI2CTransport,
        MockDeviceState=tr_mod.MockDeviceState,
        MockFaultConfig=tr_mod.MockFaultConfig,
        RetryPolicy=tr_mod.RetryPolicy,
        VoltageMonitor=bms_mod.VoltageMonitor,
        CurrentMonitor=bms_mod.CurrentMonitor,
        PowerMonitor=bms_mod.PowerMonitor,
        TemperatureMonitor=bms_mod.TemperatureMonitor,
        FETController=bms_mod.FETController,
        ProtectionMonitor=bms_mod.ProtectionMonitor,
        BalancingController=bms_mod.BalancingController,
        DataMemoryManager=bms_mod.DataMemoryManager,
        ConfigurationManager=bms_mod.ConfigurationManager,
        DiagnosticManager=bms_mod.DiagnosticManager,
        CalibrationManager=bms_mod.CalibrationManager,
        BMSTransportError=exc_mod.BMSTransportError,
        I2CNackError=exc_mod.I2CNackError,
        I2CTimeoutError=exc_mod.I2CTimeoutError,
        I2CCRCError=exc_mod.I2CCRCError,
        SafetyLockError=exc_mod.SafetyLockError,
        VerificationError=exc_mod.VerificationError,
        ConfigUpdateError=exc_mod.ConfigUpdateError,
    )
