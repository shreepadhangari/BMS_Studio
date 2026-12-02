"""Hardware Abstraction Layer adapter for the Atorch DL24P Electronic Load (`Load REA`)."""

from __future__ import annotations

import os
import platform
import time
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

from bms_studio.hal.backend_loader import LoadBackend, load_load_backend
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
from bms_studio.utilities.validation import validate_range


@dataclass(frozen=True)
class LoadTelemetry:
    """Normalized electronic load telemetry frame in SI units."""

    timestamp_utc: float
    monotonic_s: float
    connected: bool
    input_enabled: Optional[bool]
    operating_mode: str
    measured_voltage_v: Optional[float]
    measured_current_a: Optional[float]  # positive sink magnitude
    measured_power_w: Optional[float]
    measured_resistance_ohm: Optional[float]
    accumulated_capacity_ah: Optional[float]
    accumulated_energy_wh: Optional[float]
    mos_temp_c: Optional[float]
    cpu_temp_c: Optional[float]
    external_ntc_temp_c: Optional[float]  # None when probe unplugged (<= -30 C)
    fan_speed_rpm: Optional[float]
    setpoint_value: Optional[float] = None
    ovp_limit_v: Optional[float] = None
    ocp_limit_a: Optional[float] = None
    opp_limit_w: Optional[float] = None
    uvp_cutoff_v: Optional[float] = None
    mos_otp_c: Optional[float] = None
    ext_otp_c: Optional[float] = None
    protection_tripped: bool = False
    protection_reason: str = ""
    raw: Dict[str, Any] = field(default_factory=dict)


class ElectronicLoadAdapter(BaseDeviceAdapter):
    """Unified thread-safe adapter wrapping `Load REA` `ElectronicLoad`."""

    CORE_MODES = ("CC", "CV", "CR", "CP")

    SUPPORTED_CAPABILITIES: Dict[str, bool] = {
        "mode_cc": True,
        "mode_cv": True,
        "mode_cr": True,
        "mode_cp": True,
        "mode_dynamic_pulse": False,
        "mode_extended_unverified": False,
        "ovp_limit": True,
        "ocp_limit": True,
        "opp_limit": True,
        "uvp_cutoff": True,
        "mos_otp_limit": True,
        "ext_otp_limit": True,
        "full_current_cutoff": True,
        "discharge_timer": True,
        "input_enable": True,
        "emergency_stop": True,
        "voltage_derating_soa": True,
    }

    def __init__(
        self,
        backend: Optional[LoadBackend] = None,
        simulated_transport_factory: Optional[Any] = None,
    ) -> None:
        super().__init__("Atorch DL24P Electronic Load", "load")
        self._backend = backend or load_load_backend()
        self._simulated_transport_factory = simulated_transport_factory
        self._load: Optional[Any] = None
        self._backend_choice: str = "auto"
        self._device_address: int = 0x01
        self._enforce_derating: bool = True
        self._last_settings: Optional[Any] = None
        self._was_input_enabled: bool = False

    def get_capabilities(self) -> Dict[str, bool]:
        return dict(self.SUPPORTED_CAPABILITIES)

    @property
    def limits(self) -> Any:
        if self._load is not None:
            return self._load.config.limits
        return self._backend.HardwareLimits()

    def set_simulated_factory(self, factory: Optional[Any]) -> None:
        with self._lock:
            self._simulated_transport_factory = factory

    def list_available_interfaces(self) -> List[Dict[str, Any]]:
        interfaces: List[Dict[str, Any]] = []
        try:
            for dev in self._backend.enumerate_all_devices():
                interfaces.append(
                    {
                        "interface": dev.path,
                        "backend": dev.backend,
                        "vid": f"0x{dev.vid:04X}",
                        "pid": f"0x{dev.pid:04X}",
                        "manufacturer": dev.manufacturer,
                        "product": dev.product,
                        "serial_number": dev.serial_number,
                    }
                )
        except Exception as exc:
            self.record_trace("ERROR", f"HID enumeration failed: {exc}")
        return interfaces

    def connect(
        self,
        backend_name: str = "auto",
        device_address: int = 0x01,
        enforce_derating: bool = True,
        libusb_path: Optional[str] = None,
        simulate: bool = False,
        **_: Any,
    ) -> ConnectionStatus:
        with self._lock:
            if self.is_connected and self._load is not None:
                return self.get_connection_status()

            self._state = ConnectionState.CONNECTING
            self._simulated = bool(simulate)
            self._device_address = int(device_address)
            self._enforce_derating = bool(enforce_derating)
            self._backend_choice = "mock" if simulate else backend_name

            try:
                cfg = self._backend.DL24PConfig(
                    device_address=self._device_address,
                    backend=self._backend_choice,
                    enforce_derating=self._enforce_derating,
                )
                if simulate:
                    if self._simulated_transport_factory is not None:
                        transport = self._simulated_transport_factory(self._device_address)
                    else:
                        transport = self._backend.MockHIDTransport(device_address=self._device_address)
                    self._load = self._backend.ElectronicLoad(config=cfg, transport=transport)
                    self._interface = f"SIM_DL24P_HID (addr=0x{self._device_address:02X})"
                    self.record_trace("INFO", "Connecting to simulated Atorch DL24P HID")
                else:
                    self._load = self._backend.ElectronicLoad(config=cfg, libusb_path=libusb_path)
                    devs = self.list_available_interfaces()
                    self._interface = (
                        devs[0]["interface"]
                        if devs
                        else f"USB HID VID=0x0483 PID=0x5750 (addr=0x{self._device_address:02X})"
                    )
                    self.record_trace("INFO", f"Connecting to Atorch DL24P ({self._backend_choice})")

                # Never activate load input on connect
                self._load.connect(ensure_output_off=True)
                self._last_settings = self._load.get_settings()
                self._was_input_enabled = False
                ident = self.identify()
                self._identity = ident
                self._mark_success(f"Connected: {ident.display_text()}")
                return self.get_connection_status()
            except Exception as exc:
                self._load = None
                self._mark_error(str(exc))
                raise HALError(f"Electronic load connection failed: {exc}") from exc

    def disconnect(self, safe_shutdown: bool = True) -> None:
        with self._lock:
            if self._load is not None:
                try:
                    self.record_trace("TX", f"disconnect(turn_off_load={safe_shutdown})")
                    self._load.disconnect(turn_off_load=safe_shutdown)
                except Exception as exc:
                    self.record_trace("ERROR", f"Disconnect error: {exc}")
                finally:
                    self._load = None
            self._was_input_enabled = False
            self._state = ConnectionState.DISCONNECTED
            self._identity = None

    def _require_load(self) -> Any:
        if self._load is None or not self._load.is_connected:
            raise HALError("Electronic load is not connected.")
        return self._load

    def identify(self) -> DeviceIdentityInfo:
        with self._lock:
            load = self._require_load()
            info = load.identify()
            ident = DeviceIdentityInfo(
                device_type="load",
                manufacturer="Atorch",
                model="DL24P",
                serial_or_id=f"addr=0x{info['device_address']:02X}, hw={info['hw_model_id']}",
                firmware_version=str(info["firmware_version"]),
                interface=self._interface,
                simulated=self._simulated,
                raw={
                    k: v
                    for k, v in info.items()
                    if k != "protection_classification"
                },
            )
            self._identity = ident
            self._mark_success()
            return ident

    def set_mode(self, mode: str) -> str:
        mode_norm = str(mode).strip().upper()
        if mode_norm not in self.CORE_MODES:
            raise UnsupportedCapabilityError(
                f"Mode '{mode}' is not supported. Atorch DL24P supports only {', '.join(self.CORE_MODES)}."
            )
        with self._lock:
            load = self._require_load()
            self.record_trace("TX", f"set_mode({mode_norm})")
            try:
                res = load.set_mode(mode_norm)
                self._last_settings = load.get_settings()
                self._was_input_enabled = False
                self._mark_success()
                return res.name
            except Exception as exc:
                self._mark_error(str(exc))
                raise HALError(f"Failed to set load mode {mode_norm}: {exc}") from exc

    def set_current(self, current_a: float, ensure_mode: bool = True) -> float:
        with self._lock:
            load = self._require_load()
            lim = load.config.limits
            val = validate_range("Load current", current_a, lim.min_current_a, lim.max_current_a, "A")
            self.record_trace("TX", f"set_current({val:.3f} A)")
            try:
                res = float(load.set_current(val, ensure_cc_mode=ensure_mode))
                self._last_settings = load.get_settings()
                self._mark_success()
                return res
            except Exception as exc:
                self._mark_error(str(exc))
                raise HALError(f"Failed to set load current: {exc}") from exc

    def set_voltage(self, voltage_v: float, ensure_mode: bool = True) -> float:
        with self._lock:
            load = self._require_load()
            lim = load.config.limits
            val = validate_range("Load voltage", voltage_v, lim.min_voltage_v, lim.max_voltage_v, "V")
            self.record_trace("TX", f"set_voltage({val:.3f} V)")
            try:
                res = float(load.set_voltage(val, ensure_cv_mode=ensure_mode))
                self._last_settings = load.get_settings()
                self._mark_success()
                return res
            except Exception as exc:
                self._mark_error(str(exc))
                raise HALError(f"Failed to set load voltage: {exc}") from exc

    def set_power(self, power_w: float, ensure_mode: bool = True) -> float:
        with self._lock:
            load = self._require_load()
            lim = load.config.limits
            val = validate_range("Load power", power_w, 0.0, lim.max_power_w, "W")
            self.record_trace("TX", f"set_power({val:.2f} W)")
            try:
                res = float(load.set_power(val, ensure_cp_mode=ensure_mode))
                self._last_settings = load.get_settings()
                self._mark_success()
                return res
            except Exception as exc:
                self._mark_error(str(exc))
                raise HALError(f"Failed to set load power: {exc}") from exc

    def set_resistance(self, resistance_ohm: float, ensure_mode: bool = True) -> float:
        with self._lock:
            load = self._require_load()
            lim = load.config.limits
            val = validate_range(
                "Load resistance",
                resistance_ohm,
                lim.min_resistance_ohm,
                lim.max_resistance_ohm,
                "Ohm",
            )
            self.record_trace("TX", f"set_resistance({val:.3f} Ohm)")
            try:
                res = float(load.set_resistance(val, ensure_cr_mode=ensure_mode))
                self._last_settings = load.get_settings()
                self._mark_success()
                return res
            except Exception as exc:
                self._mark_error(str(exc))
                raise HALError(f"Failed to set load resistance: {exc}") from exc

    def set_ovp_limit(self, voltage_v: float) -> float:
        with self._lock:
            load = self._require_load()
            lim = load.config.limits
            val = validate_range("Load OVP", voltage_v, 0.0, lim.max_voltage_v, "V")
            self.record_trace("TX", f"set_ovp({val:.2f} V)")
            try:
                res = float(load.set_ovp(val))
                self._last_settings = load.get_settings()
                self._mark_success()
                return res
            except Exception as exc:
                self._mark_error(str(exc))
                raise HALError(f"Failed to set load OVP: {exc}") from exc

    def set_ocp_limit(self, current_a: float) -> float:
        with self._lock:
            load = self._require_load()
            lim = load.config.limits
            val = validate_range("Load OCP", current_a, 0.0, lim.max_current_a, "A")
            self.record_trace("TX", f"set_ocp({val:.2f} A)")
            try:
                res = float(load.set_ocp(val))
                self._last_settings = load.get_settings()
                self._mark_success()
                return res
            except Exception as exc:
                self._mark_error(str(exc))
                raise HALError(f"Failed to set load OCP: {exc}") from exc

    def set_opp_limit(self, power_w: float) -> float:
        with self._lock:
            load = self._require_load()
            lim = load.config.limits
            val = validate_range("Load OPP", power_w, 0.0, lim.max_power_w, "W")
            self.record_trace("TX", f"set_opp({val:.2f} W)")
            try:
                res = float(load.set_opp(val))
                self._last_settings = load.get_settings()
                self._mark_success()
                return res
            except Exception as exc:
                self._mark_error(str(exc))
                raise HALError(f"Failed to set load OPP: {exc}") from exc

    def set_cutoff_limit(self, voltage_v: float) -> float:
        with self._lock:
            load = self._require_load()
            lim = load.config.limits
            val = validate_range("Load UVP cutoff", voltage_v, 0.0, lim.max_voltage_v, "V")
            self.record_trace("TX", f"set_uvp({val:.2f} V)")
            try:
                res = float(load.set_uvp(val))
                self._last_settings = load.get_settings()
                self._mark_success()
                return res
            except Exception as exc:
                self._mark_error(str(exc))
                raise HALError(f"Failed to set load cutoff voltage: {exc}") from exc

    def set_mos_otp_limit(self, temp_c: float) -> float:
        with self._lock:
            load = self._require_load()
            lim = load.config.limits
            val = validate_range("Load MOS OTP", temp_c, 25.0, lim.max_mos_temp_c, "C")
            self.record_trace("TX", f"set_mos_otp({val:.1f} C)")
            res = float(load.set_mos_otp(val))
            self._last_settings = load.get_settings()
            self._mark_success()
            return res

    def set_ext_otp_limit(self, temp_c: float) -> float:
        with self._lock:
            load = self._require_load()
            lim = load.config.limits
            val = validate_range("Load Ext OTP", temp_c, 0.0, lim.max_ext_temp_c, "C")
            self.record_trace("TX", f"set_ext_otp({val:.1f} C)")
            res = float(load.set_ext_otp(val))
            self._last_settings = load.get_settings()
            self._mark_success()
            return res

    def enable_input(self) -> bool:
        with self._lock:
            load = self._require_load()
            self.record_trace("TX", "output_on(verify=True)")
            try:
                ok = bool(load.output_on(verify=True))
                self._was_input_enabled = ok
                self._mark_success()
                return ok
            except Exception as exc:
                self._mark_error(str(exc))
                raise HALError(f"Failed to enable electronic load input: {exc}") from exc

    def disable_input(self) -> bool:
        with self._lock:
            load = self._require_load()
            self.record_trace("TX", "output_off(verify=True)")
            try:
                ok = bool(load.output_off(verify=True))
                self._was_input_enabled = False
                self._mark_success()
                return ok
            except Exception as exc:
                self._mark_error(str(exc))
                raise HALError(f"Failed to disable electronic load input: {exc}") from exc

    def emergency_stop(self) -> bool:
        with self._lock:
            if self._load is None:
                return False
            self.record_trace("TX", "EMERGENCY_STOP")
            ok = bool(self._load.emergency_stop())
            self._was_input_enabled = False
            return ok

    def clear_counters(self) -> None:
        with self._lock:
            load = self._require_load()
            load.clear_accumulated_data()
            self._mark_success()

    def is_input_enabled(self) -> bool:
        with self._lock:
            load = self._require_load()
            res = bool(load.is_output_enabled())
            self._mark_success()
            return res

    def get_voltage(self) -> float:
        with self._lock:
            load = self._require_load()
            val = float(load.measure_voltage())
            self._mark_success()
            return val

    def get_current(self) -> float:
        with self._lock:
            load = self._require_load()
            val = abs(float(load.measure_current()))
            self._mark_success()
            return val

    def get_power(self) -> float:
        with self._lock:
            load = self._require_load()
            val = float(load.measure_power())
            self._mark_success()
            return val

    def get_device_status(self) -> Dict[str, Any]:
        with self._lock:
            load = self._require_load()
            st = load.get_status()
            self._mark_success()
            return dict(st)

    def get_protection_status(self) -> Dict[str, Any]:
        with self._lock:
            load = self._require_load()
            prot = load.get_protections()
            telem = load.get_measurements()
            tripped = False
            reason = ""
            try:
                load.protection_manager.check_measurements(telem, prot)
            except self._backend.ProtectionTripError as exc:
                tripped = True
                reason = exc.reason or str(exc)
            self._mark_success()
            return {
                "ovp_limit_v": prot.ovp_v,
                "ocp_limit_a": prot.ocp_a,
                "opp_limit_w": prot.opp_w,
                "uvp_cutoff_v": prot.uvp_v,
                "mos_otp_c": prot.mos_otp_c,
                "ext_otp_c": prot.ext_otp_c,
                "full_current_cutoff_a": prot.full_current_a,
                "tripped": tripped,
                "trip_reason": reason,
            }

    def poll_telemetry(self, include_settings: bool = True) -> LoadTelemetry:
        now_utc = time.time()
        now_mono = time.monotonic()
        with self._lock:
            if not self.is_connected or self._load is None:
                return LoadTelemetry(
                    timestamp_utc=now_utc,
                    monotonic_s=now_mono,
                    connected=False,
                    input_enabled=None,
                    operating_mode="Disconnected",
                    measured_voltage_v=None,
                    measured_current_a=None,
                    measured_power_w=None,
                    measured_resistance_ohm=None,
                    accumulated_capacity_ah=None,
                    accumulated_energy_wh=None,
                    mos_temp_c=None,
                    cpu_temp_c=None,
                    external_ntc_temp_c=None,
                    fan_speed_rpm=None,
                )
            try:
                m = self._load.get_measurements()
                if include_settings or self._last_settings is None:
                    self._last_settings = self._load.get_settings()
                s = self._last_settings

                tripped = False
                trip_reason = ""
                try:
                    self._load.protection_manager.check_measurements(
                        m, self._load.cached_protections
                    )
                except self._backend.ProtectionTripError as exc:
                    tripped = True
                    trip_reason = exc.reason or str(exc)

                if self._was_input_enabled and not m.output_enabled and not tripped:
                    # Could be firmware UVP/OCP/OPP/OTP trip
                    if s is not None and s.uvp_v > 0 and m.voltage_v <= s.uvp_v + 0.05:
                        tripped = True
                        trip_reason = "FIRMWARE_UVP_CUTOFF"
                self._was_input_enabled = bool(m.output_enabled)

                self._mark_success()
                return LoadTelemetry(
                    timestamp_utc=now_utc,
                    monotonic_s=now_mono,
                    connected=True,
                    input_enabled=bool(m.output_enabled),
                    operating_mode=s.mode.name if s is not None else "UNKNOWN",
                    measured_voltage_v=float(m.voltage_v),
                    measured_current_a=abs(float(m.current_a)),
                    measured_power_w=float(m.power_w),
                    measured_resistance_ohm=float(m.resistance_ohm),
                    accumulated_capacity_ah=float(m.capacity_ah),
                    accumulated_energy_wh=float(m.energy_wh),
                    mos_temp_c=float(m.mos_temp_c),
                    cpu_temp_c=float(m.cpu_temp_c),
                    external_ntc_temp_c=float(m.ntc_temp_c) if m.ntc_temp_c is not None else None,
                    fan_speed_rpm=float(m.fan_speed_rpm),
                    setpoint_value=float(s.setpoint) if s is not None else None,
                    ovp_limit_v=float(s.ovp_v) if s is not None else None,
                    ocp_limit_a=float(s.ocp_a) if s is not None else None,
                    opp_limit_w=float(s.opp_w) if s is not None else None,
                    uvp_cutoff_v=float(s.uvp_v) if s is not None else None,
                    mos_otp_c=float(s.mos_otp_c) if s is not None else None,
                    ext_otp_c=float(s.ext_otp_c) if s is not None else None,
                    protection_tripped=tripped,
                    protection_reason=trip_reason,
                )
            except Exception as exc:
                self._mark_warning(str(exc))
                return LoadTelemetry(
                    timestamp_utc=now_utc,
                    monotonic_s=now_mono,
                    connected=False,
                    input_enabled=None,
                    operating_mode="Comm Error",
                    measured_voltage_v=None,
                    measured_current_a=None,
                    measured_power_w=None,
                    measured_resistance_ohm=None,
                    accumulated_capacity_ah=None,
                    accumulated_energy_wh=None,
                    mos_temp_c=None,
                    cpu_temp_c=None,
                    external_ntc_temp_c=None,
                    fan_speed_rpm=None,
                    protection_tripped=True,
                    protection_reason=str(exc),
                )

    def run_diagnostics(self, **_: Any) -> DeviceDiagnosticsReport:
        checks: List[DiagnosticCheck] = []
        cmds = [
            "lsusb | grep -i 0483:5750",
            "ls -l /dev/hidraw*",
            'echo \'SUBSYSTEM=="hidraw", ATTRS{idVendor}=="0483", ATTRS{idProduct}=="5750", MODE="0666"\' | sudo tee /etc/udev/rules.d/99-atorch-dl24.rules',
            "sudo udevadm control --reload-rules && sudo udevadm trigger",
        ]

        if self._simulated:
            checks.append(
                DiagnosticCheck(
                    name="Simulation Mode",
                    passed=True,
                    severity="INFO",
                    detail="Electronic load adapter is explicitly running in Simulation Mode.",
                )
            )
        else:
            devs = self.list_available_interfaces()
            checks.append(
                DiagnosticCheck(
                    name="USB HID Enumeration (VID 0x0483 / PID 0x5750)",
                    passed=bool(devs),
                    severity="OK" if devs else "ERROR",
                    detail=(
                        f"Detected {len(devs)} Atorch DL24P HID interface(s): "
                        + ", ".join(f"{d['backend']}:{d['interface']}" for d in devs)
                        if devs
                        else "No Atorch DL24P HID device detected (VID 0x0483, PID 0x5750)."
                    ),
                    remediation="Verify DL24P USB cable is plugged into a data USB port and powered."
                    if not devs
                    else "",
                )
            )
            if platform.system() == "Linux":
                for d in devs:
                    p = Path(d["interface"])
                    if p.exists():
                        rw_ok = os.access(p, os.R_OK | os.W_OK)
                        checks.append(
                            DiagnosticCheck(
                                name=f"HID Permissions ({p})",
                                passed=rw_ok,
                                severity="OK" if rw_ok else "ERROR",
                                detail="Read/write access granted" if rw_ok else f"Permission denied on {p}",
                                remediation="Install udev rule 99-atorch-dl24.rules and reload udev."
                                if not rw_ok
                                else "",
                            )
                        )

        checks.append(
            DiagnosticCheck(
                name="HID Transport Availability",
                passed=True,
                severity="INFO",
                detail=(
                    f"linux_hidraw={self._backend.LinuxHidrawTransport.is_available()}, "
                    f"windows_hid={self._backend.WindowsHIDTransport.is_available()}, "
                    f"hidapi={self._backend.HidApiTransport.is_available()}, "
                    f"libusb={self._backend.LibUSBTransport.is_available()}"
                ),
            )
        )

        if self.is_connected and self._load is not None:
            try:
                telem = self.poll_telemetry(include_settings=True)
                checks.append(
                    DiagnosticCheck(
                        name="Telemetry & Settings Readout (0x05 / 0x03)",
                        passed=telem.measured_voltage_v is not None,
                        severity="OK" if telem.measured_voltage_v is not None else "ERROR",
                        detail=(
                            f"Mode={telem.operating_mode}, Input={'ON' if telem.input_enabled else 'OFF'}, "
                            f"V={telem.measured_voltage_v:.3f} V, MOS={telem.mos_temp_c:.1f} °C"
                            if telem.measured_voltage_v is not None
                            else f"Readout failed: {telem.protection_reason}"
                        ),
                    )
                )
            except Exception as exc:
                checks.append(
                    DiagnosticCheck(
                        name="Active Session Query",
                        passed=False,
                        severity="ERROR",
                        detail=str(exc),
                    )
                )
        else:
            checks.append(
                DiagnosticCheck(
                    name="Backend Connection",
                    passed=False,
                    severity="WARNING",
                    detail=f"Not connected ({self._last_error or 'click Connect to test communication'})",
                )
            )

        overall_ok = all(c.passed or c.severity == "INFO" for c in checks)
        return DeviceDiagnosticsReport(
            device_name=self.device_name,
            timestamp_utc=datetime.now(timezone.utc).isoformat(timespec="seconds"),
            overall_ok=overall_ok,
            summary="All electronic load diagnostics passed"
            if overall_ok
            else "Electronic load diagnostics found issues",
            checks=checks,
            suggested_commands=cmds,
            raw_details={"capabilities": self.get_capabilities(), "interface": self._interface},
        )
