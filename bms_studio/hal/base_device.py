"""Base abstractions, connection state, and diagnostics models for HAL adapters."""

from __future__ import annotations

import threading
import time
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import Enum
from typing import Any, Dict, List, Optional

from bms_studio.utilities.logging_utils import CommLogBuffer, CommLogEntry


class ConnectionState(str, Enum):
    DISCONNECTED = "Disconnected"
    CONNECTING = "Connecting"
    CONNECTED = "Connected"
    COMM_WARNING = "Communication Warning"
    COMM_ERROR = "Communication Error"


class HALError(Exception):
    """Base exception raised by BMS Studio HAL adapters."""


class UnsupportedCapabilityError(HALError, NotImplementedError):
    """Raised when an operation is not supported by the target instrument or backend."""


@dataclass(frozen=True)
class DeviceIdentityInfo:
    device_type: str  # "charger", "load", "bms"
    manufacturer: str
    model: str
    serial_or_id: str
    firmware_version: str
    interface: str
    simulated: bool = False
    raw: Dict[str, Any] = field(default_factory=dict)

    def display_text(self) -> str:
        sim_tag = " [SIM]" if self.simulated else ""
        return f"{self.manufacturer} {self.model} (FW {self.firmware_version}, ID {self.serial_or_id}){sim_tag}"


@dataclass(frozen=True)
class ConnectionStatus:
    device_name: str
    state: ConnectionState
    interface: str = ""
    identity: Optional[DeviceIdentityInfo] = None
    last_success_utc: Optional[str] = None
    last_success_monotonic: Optional[float] = None
    error_count: int = 0
    consecutive_errors: int = 0
    last_error: str = ""
    simulated: bool = False
    health_summary: str = "Not connected"


@dataclass(frozen=True)
class DiagnosticCheck:
    name: str
    passed: bool
    severity: str  # "OK", "WARNING", "ERROR", "INFO"
    detail: str
    remediation: str = ""


@dataclass(frozen=True)
class DeviceDiagnosticsReport:
    device_name: str
    timestamp_utc: str
    overall_ok: bool
    summary: str
    checks: List[DiagnosticCheck]
    suggested_commands: List[str]
    raw_details: Dict[str, Any] = field(default_factory=dict)


class BaseDeviceAdapter(ABC):
    """Thread-safe base class for instrument HAL adapters."""

    def __init__(self, device_name: str, device_key: str) -> None:
        self.device_name = device_name
        self.device_key = device_key
        self._lock = threading.RLock()
        self._state = ConnectionState.DISCONNECTED
        self._interface: str = ""
        self._identity: Optional[DeviceIdentityInfo] = None
        self._last_success_utc: Optional[str] = None
        self._last_success_mono: Optional[float] = None
        self._error_count: int = 0
        self._consecutive_errors: int = 0
        self._last_error: str = ""
        self._simulated: bool = False
        self._comm_log = CommLogBuffer(maxlen=500)

    def _mark_success(self, detail: str = "") -> None:
        now_utc = datetime.now(timezone.utc).isoformat(timespec="seconds")
        now_mono = time.monotonic()
        with self._lock:
            self._state = ConnectionState.CONNECTED
            self._last_success_utc = now_utc
            self._last_success_mono = now_mono
            self._consecutive_errors = 0
            if detail:
                self._comm_log.record(self.device_key, "INFO", detail)

    def _mark_warning(self, message: str) -> None:
        with self._lock:
            self._error_count += 1
            self._consecutive_errors += 1
            self._last_error = message
            if self._state == ConnectionState.CONNECTED:
                self._state = ConnectionState.COMM_WARNING
            self._comm_log.record(self.device_key, "ERROR", message)

    def _mark_error(self, message: str) -> None:
        with self._lock:
            self._error_count += 1
            self._consecutive_errors += 1
            self._last_error = message
            self._state = ConnectionState.COMM_ERROR
            self._comm_log.record(self.device_key, "ERROR", message)

    def record_trace(self, direction: str, message: str) -> None:
        self._comm_log.record(self.device_key, direction, message)

    def get_comm_logs(self, limit: int = 200) -> List[CommLogEntry]:
        return self._comm_log.snapshot(self.device_key, limit=limit)

    def clear_comm_logs(self) -> None:
        self._comm_log.clear(self.device_key)

    def get_connection_status(self) -> ConnectionStatus:
        with self._lock:
            if self._state == ConnectionState.CONNECTED:
                health = "Healthy"
            elif self._state == ConnectionState.COMM_WARNING:
                health = f"Warning ({self._consecutive_errors} transient errors)"
            elif self._state == ConnectionState.COMM_ERROR:
                health = f"Error: {self._last_error or 'Communication failure'}"
            elif self._state == ConnectionState.CONNECTING:
                health = "Connecting..."
            else:
                health = "Disconnected"

            return ConnectionStatus(
                device_name=self.device_name,
                state=self._state,
                interface=self._interface,
                identity=self._identity,
                last_success_utc=self._last_success_utc,
                last_success_monotonic=self._last_success_mono,
                error_count=self._error_count,
                consecutive_errors=self._consecutive_errors,
                last_error=self._last_error,
                simulated=self._simulated,
                health_summary=health,
            )

    @property
    def is_connected(self) -> bool:
        with self._lock:
            return self._state in (ConnectionState.CONNECTED, ConnectionState.COMM_WARNING)

    @property
    def is_simulated(self) -> bool:
        with self._lock:
            return self._simulated

    @abstractmethod
    def connect(self, **kwargs: Any) -> ConnectionStatus:
        ...

    @abstractmethod
    def disconnect(self, safe_shutdown: bool = True) -> None:
        ...

    @abstractmethod
    def identify(self) -> DeviceIdentityInfo:
        ...

    @abstractmethod
    def list_available_interfaces(self) -> List[Dict[str, Any]]:
        ...

    @abstractmethod
    def run_diagnostics(self, **kwargs: Any) -> DeviceDiagnosticsReport:
        ...
