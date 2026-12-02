"""Hardware Abstraction Layer adapter for the OWON SPE6103 charger (`Charge REA`)."""

from __future__ import annotations

import os
import platform
import time
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

from bms_studio.hal.backend_loader import ChargerBackend, load_charger_backend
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
class ChargerTelemetry:
    """Normalized charger measurement & status frame in SI units."""

    timestamp_utc: float
    monotonic_s: float
    connected: bool
    output_enabled: Optional[bool]
    measured_voltage_v: Optional[float]
    measured_current_a: Optional[float]
    measured_power_w: Optional[float]
    set_voltage_v: Optional[float] = None
    set_current_a: Optional[float] = None
    ovp_limit_v: Optional[float] = None
    ocp_limit_a: Optional[float] = None
    operating_mode: str = "Unknown"
    ovp_tripped: bool = False
    ocp_tripped: bool = False
    otp_tripped: bool = False
    fault_active: bool = False
    fault_summary: str = ""
    raw: Dict[str, Any] = field(default_factory=dict)


class ChargerAdapter(BaseDeviceAdapter):
    """Unified thread-safe adapter wrapping `Charge REA` `PowerSupply`."""

    SUPPORTED_CAPABILITIES: Dict[str, bool] = {
        "cc_cv_source": True,
        "voltage_setpoint": True,
        "current_limit": True,
        "ovp_limit": True,
        "ocp_limit": True,
        "otp_limit_config": False,  # Read-only trip flag only
        "output_enable": True,
        "measure_v_i_p": True,
        "operating_mode_readback": True,
        "slew_rate_control": False,
    }

    def __init__(
        self,
        backend: Optional[ChargerBackend] = None,
        simulated_psu_factory: Optional[Any] = None,
    ) -> None:
        super().__init__("OWON SPE6103 Charger", "charger")
        self._backend = backend or load_charger_backend()
        self._simulated_psu_factory = simulated_psu_factory
        self._psu: Optional[Any] = None
        self._sim_serial: Optional[Any] = None
        self._port_hint: Optional[str] = None
        self._baudrate: int = 115200
        self._timeout: float = 2.0
        self._last_set_v: Optional[float] = None
        self._last_set_i: Optional[float] = None
        self._last_ovp_v: Optional[float] = None
        self._last_ocp_a: Optional[float] = None

    def get_capabilities(self) -> Dict[str, bool]:
        return dict(self.SUPPORTED_CAPABILITIES)

    @property
    def limits(self) -> Any:
        if self._psu is not None:
            return self._psu.limits
        return self._backend.DeviceLimits()

    def set_simulated_factory(self, factory: Optional[Any]) -> None:
        with self._lock:
            self._simulated_psu_factory = factory

    def list_available_interfaces(self) -> List[Dict[str, Any]]:
        interfaces: List[Dict[str, Any]] = []
        try:
            for dev, desc, hwid in self._backend.SerialTransport.list_ports():
                interfaces.append(
                    {
                        "interface": dev,
                        "description": desc,
                        "hwid": hwid,
                        "likely_owon_ch34x": "1A86" in (hwid or "").upper()
                        or "CH34" in (desc or "").upper(),
                        "is_usb": dev.startswith(("/dev/ttyUSB", "/dev/ttyACM"))
                        or "USB" in (hwid or "").upper(),
                    }
                )
        except Exception as exc:
            self.record_trace("ERROR", f"Port enumeration failed: {exc}")
        return interfaces

    def connect(
        self,
        port: Optional[str] = None,
        baudrate: int = 115200,
        timeout: float = 2.0,
        simulate: bool = False,
        **_: Any,
    ) -> ConnectionStatus:
        with self._lock:
            if self.is_connected and self._psu is not None:
                return self.get_connection_status()

            self._state = ConnectionState.CONNECTING
            self._port_hint = port
            self._baudrate = int(baudrate)
            self._timeout = float(timeout)
            self._simulated = bool(simulate)

            try:
                if simulate:
                    if self._simulated_psu_factory is None:
                        raise HALError("Simulation requested for charger, but no simulator factory was provided.")
                    psu, sim_serial = self._simulated_psu_factory(port or "SIM_OWON_CH340")
                    self._psu = psu
                    self._sim_serial = sim_serial
                    self.record_trace("INFO", "Connecting to simulated OWON SPE6103")
                else:
                    cfg = self._backend.ConnectionConfig(
                        port=port,
                        baudrate=self._baudrate,
                        timeout=self._timeout,
                        verify_identity=True,
                        enter_remote_mode=True,
                    )
                    self._psu = self._backend.PowerSupply(port=port, config=cfg)
                    self._sim_serial = None
                    self.record_trace(
                        "INFO",
                        f"Connecting to OWON SPE6103 (port={port or 'auto'}, baud={self._baudrate})",
                    )

                opened_port = self._psu.connect()
                self._interface = str(opened_port)
                # Ensure output stays OFF on connect (read state without enabling!)
                out_on = self._psu.is_output_on()
                if out_on:
                    self._psu.output_off()
                    self.record_trace("TX", "OUTP OFF (enforced safe OFF state on connect)")

                ident = self.identify()
                self._identity = ident
                self._refresh_cached_config_locked()
                self._mark_success(f"Connected on {opened_port}: {ident.display_text()}")
                return self.get_connection_status()
            except Exception as exc:
                self._psu = None
                self._sim_serial = None
                self._mark_error(str(exc))
                raise HALError(f"Charger connection failed: {exc}") from exc

    def disconnect(self, safe_shutdown: bool = True) -> None:
        with self._lock:
            if self._psu is not None:
                try:
                    self.record_trace("TX", f"disconnect(safe_shutdown={safe_shutdown})")
                    self._psu.disconnect(safe_shutdown=safe_shutdown)
                except Exception as exc:
                    self.record_trace("ERROR", f"Disconnect error: {exc}")
                finally:
                    self._psu = None
                    self._sim_serial = None
            self._state = ConnectionState.DISCONNECTED
            self._identity = None

    def _require_psu(self) -> Any:
        if self._psu is None or not self._psu.is_connected:
            raise HALError("Charger is not connected.")
        return self._psu

    def _refresh_cached_config_locked(self) -> None:
        psu = self._require_psu()
        self._last_set_v = float(psu.get_voltage())
        self._last_set_i = float(psu.get_current_limit())
        self._last_ovp_v = float(psu.get_ovp())
        self._last_ocp_a = float(psu.get_ocp())

    def identify(self) -> DeviceIdentityInfo:
        with self._lock:
            psu = self._require_psu()
            self.record_trace("TX", "*IDN?")
            raw_id = psu.identify()
            self.record_trace("RX", raw_id.raw_response)
            ident = DeviceIdentityInfo(
                device_type="charger",
                manufacturer=raw_id.manufacturer,
                model=raw_id.model,
                serial_or_id=raw_id.serial_number,
                firmware_version=raw_id.firmware_version,
                interface=self._interface,
                simulated=self._simulated,
                raw={"raw_idn": raw_id.raw_response},
            )
            self._identity = ident
            self._mark_success()
            return ident

    def set_voltage_limit(self, voltage_v: float) -> float:
        with self._lock:
            psu = self._require_psu()
            lim = psu.limits
            val = validate_range("Charger voltage", voltage_v, lim.min_voltage, lim.max_voltage, "V")
            self.record_trace("TX", f"VOLT {val:.3f}")
            try:
                psu.set_voltage(val)
                self._last_set_v = val
                self._mark_success()
                return val
            except Exception as exc:
                self._mark_error(str(exc))
                raise HALError(f"Failed to set charger voltage: {exc}") from exc

    def set_current_limit(self, current_a: float) -> float:
        with self._lock:
            psu = self._require_psu()
            lim = psu.limits
            val = validate_range("Charger current", current_a, lim.min_current, lim.max_current, "A")
            self.record_trace("TX", f"CURR {val:.3f}")
            try:
                psu.set_current_limit(val)
                self._last_set_i = val
                self._mark_success()
                return val
            except Exception as exc:
                self._mark_error(str(exc))
                raise HALError(f"Failed to set charger current limit: {exc}") from exc

    def configure_output(self, voltage_v: float, current_a: float) -> tuple[float, float]:
        with self._lock:
            psu = self._require_psu()
            lim = psu.limits
            v = validate_range("Charger voltage", voltage_v, lim.min_voltage, lim.max_voltage, "V")
            i = validate_range("Charger current", current_a, lim.min_current, lim.max_current, "A")
            self.record_trace("TX", f"configure(VOLT={v:.3f}, CURR={i:.3f})")
            try:
                psu.configure(v, i)
                self._last_set_v = v
                self._last_set_i = i
                self._mark_success()
                return v, i
            except Exception as exc:
                self._mark_error(str(exc))
                raise HALError(f"Failed to configure charger output: {exc}") from exc

    def set_ovp_limit(self, voltage_v: float) -> float:
        with self._lock:
            psu = self._require_psu()
            lim = psu.limits
            val = validate_range("Charger OVP", voltage_v, lim.min_ovp, lim.max_ovp, "V")
            self.record_trace("TX", f"VOLT:LIM {val:.3f}")
            try:
                psu.set_ovp(val)
                self._last_ovp_v = val
                self._mark_success()
                return val
            except Exception as exc:
                self._mark_error(str(exc))
                raise HALError(f"Failed to set charger OVP: {exc}") from exc

    def set_ocp_limit(self, current_a: float) -> float:
        with self._lock:
            psu = self._require_psu()
            lim = psu.limits
            val = validate_range("Charger OCP", current_a, lim.min_ocp, lim.max_ocp, "A")
            self.record_trace("TX", f"CURR:LIM {val:.3f}")
            try:
                psu.set_ocp(val)
                self._last_ocp_a = val
                self._mark_success()
                return val
            except Exception as exc:
                self._mark_error(str(exc))
                raise HALError(f"Failed to set charger OCP: {exc}") from exc

    def set_otp_limit(self, temp_c: float) -> None:
        raise UnsupportedCapabilityError(
            "OWON SPE6103 does not support configuring OTP threshold via SCPI (trip flag read-only)."
        )

    def enable_output(self) -> None:
        with self._lock:
            psu = self._require_psu()
            self.record_trace("TX", "OUTP ON")
            try:
                psu.output_on()
                self._mark_success()
            except Exception as exc:
                self._mark_error(str(exc))
                raise HALError(f"Failed to enable charger output: {exc}") from exc

    def disable_output(self) -> None:
        with self._lock:
            psu = self._require_psu()
            self.record_trace("TX", "OUTP OFF")
            try:
                psu.output_off()
                self._mark_success()
            except Exception as exc:
                self._mark_error(str(exc))
                raise HALError(f"Failed to disable charger output: {exc}") from exc

    def is_output_enabled(self) -> bool:
        with self._lock:
            psu = self._require_psu()
            state = bool(psu.is_output_on())
            self._mark_success()
            return state

    def get_voltage(self) -> float:
        with self._lock:
            psu = self._require_psu()
            val = float(psu.measure_voltage())
            self._mark_success()
            return val

    def get_current(self) -> float:
        with self._lock:
            psu = self._require_psu()
            val = float(psu.measure_current())
            self._mark_success()
            return val

    def get_power(self) -> float:
        with self._lock:
            psu = self._require_psu()
            val = float(psu.measure_power())
            self._mark_success()
            return val

    def get_device_status(self) -> Dict[str, Any]:
        with self._lock:
            psu = self._require_psu()
            st = psu.get_status()
            self._last_set_v = float(st.set_voltage)
            self._last_set_i = float(st.set_current)
            self._last_ovp_v = st.ovp_threshold
            self._last_ocp_a = st.ocp_threshold
            self._mark_success()
            return {
                "output_enabled": st.is_output_on,
                "operating_mode": st.operating_mode.value,
                "set_voltage_v": st.set_voltage,
                "set_current_a": st.set_current,
                "measured_voltage_v": st.measured_voltage,
                "measured_current_a": st.measured_current,
                "measured_power_w": st.measured_power,
                "ovp_threshold_v": st.ovp_threshold,
                "ocp_threshold_a": st.ocp_threshold,
                "ovp_tripped": st.ovp_tripped,
                "ocp_tripped": st.ocp_tripped,
                "otp_tripped": st.otp_tripped,
                "fault_active": st.fault_active,
                "fault_summary": st.fault_summary,
            }

    def get_protection_status(self) -> Dict[str, Any]:
        with self._lock:
            psu = self._require_psu()
            ovp_lim = float(psu.get_ovp())
            ocp_lim = float(psu.get_ocp())
            meas = psu.measure_all()
            self._last_ovp_v = ovp_lim
            self._last_ocp_a = ocp_lim
            self._mark_success()
            return {
                "ovp_limit_v": ovp_lim,
                "ocp_limit_a": ocp_lim,
                "ovp_tripped": meas.ovp_tripped,
                "ocp_tripped": meas.ocp_tripped,
                "otp_tripped": meas.otp_tripped,
                "fault_active": meas.fault_active,
                "fault_summary": meas.fault_summary,
            }

    def poll_telemetry(self, include_settings: bool = False, include_protection: bool = False) -> ChargerTelemetry:
        now_utc = time.time()
        now_mono = time.monotonic()
        with self._lock:
            if not self.is_connected or self._psu is None:
                return ChargerTelemetry(
                    timestamp_utc=now_utc,
                    monotonic_s=now_mono,
                    connected=False,
                    output_enabled=None,
                    measured_voltage_v=None,
                    measured_current_a=None,
                    measured_power_w=None,
                )
            try:
                meas = self._psu.measure_all()
                out_on = self._psu.is_output_on()
                if include_settings:
                    self._last_set_v = float(self._psu.get_voltage())
                    self._last_set_i = float(self._psu.get_current_limit())
                if include_protection:
                    self._last_ovp_v = float(self._psu.get_ovp())
                    self._last_ocp_a = float(self._psu.get_ocp())

                self._mark_success()
                return ChargerTelemetry(
                    timestamp_utc=now_utc,
                    monotonic_s=now_mono,
                    connected=True,
                    output_enabled=bool(out_on),
                    measured_voltage_v=float(meas.measured_voltage),
                    measured_current_a=float(meas.measured_current),
                    measured_power_w=float(meas.measured_power),
                    set_voltage_v=self._last_set_v,
                    set_current_a=self._last_set_i,
                    ovp_limit_v=self._last_ovp_v,
                    ocp_limit_a=self._last_ocp_a,
                    operating_mode=meas.operating_mode.value,
                    ovp_tripped=bool(meas.ovp_tripped),
                    ocp_tripped=bool(meas.ocp_tripped),
                    otp_tripped=bool(meas.otp_tripped),
                    fault_active=bool(meas.fault_active),
                    fault_summary=meas.fault_summary,
                    raw={"raw_measure_all": meas.raw_response},
                )
            except Exception as exc:
                self._mark_warning(str(exc))
                return ChargerTelemetry(
                    timestamp_utc=now_utc,
                    monotonic_s=now_mono,
                    connected=False,
                    output_enabled=None,
                    measured_voltage_v=None,
                    measured_current_a=None,
                    measured_power_w=None,
                    set_voltage_v=self._last_set_v,
                    set_current_a=self._last_set_i,
                    ovp_limit_v=self._last_ovp_v,
                    ocp_limit_a=self._last_ocp_a,
                    operating_mode="Comm Error",
                    fault_active=True,
                    fault_summary=str(exc),
                )

    def run_diagnostics(self, **_: Any) -> DeviceDiagnosticsReport:
        checks: List[DiagnosticCheck] = []
        cmds = [
            "ls -l /dev/ttyUSB* /dev/ttyACM* /dev/serial/by-id/* 2>/dev/null",
            "groups $USER  # verify 'dialout' membership",
            "sudo usermod -aG dialout $USER  # run once if permission denied, then re-login",
            "dmesg | grep -iE 'ch34|ttyUSB|usb-serial' | tail -n 20",
        ]

        if self._simulated:
            checks.append(
                DiagnosticCheck(
                    name="Simulation Mode",
                    passed=True,
                    severity="INFO",
                    detail="Charger adapter is explicitly running in Simulation Mode.",
                )
            )
        else:
            ports = self.list_available_interfaces()
            usb_ports = [p for p in ports if p.get("is_usb")]
            ch34x_ports = [p for p in ports if p.get("likely_owon_ch34x")]
            checks.append(
                DiagnosticCheck(
                    name="USB Serial Enumeration",
                    passed=bool(usb_ports),
                    severity="OK" if usb_ports else "ERROR",
                    detail=(
                        f"Found {len(usb_ports)} USB serial port(s) ({len(ch34x_ports)} CH34x): "
                        + ", ".join(p["interface"] for p in usb_ports)
                        if usb_ports
                        else "No USB serial ports detected (/dev/ttyUSB* or COM*)."
                    ),
                    remediation="Connect OWON SPE6103 USB cable and power on the supply."
                    if not usb_ports
                    else "",
                )
            )

            if platform.system() == "Linux":
                for p in usb_ports:
                    dev_path = Path(p["interface"])
                    rw_ok = os.access(dev_path, os.R_OK | os.W_OK)
                    checks.append(
                        DiagnosticCheck(
                            name=f"Port Permissions ({dev_path})",
                            passed=rw_ok,
                            severity="OK" if rw_ok else "ERROR",
                            detail="Read/write access granted" if rw_ok else f"No RW permission on {dev_path}",
                            remediation="Add user to 'dialout' group: sudo usermod -aG dialout $USER"
                            if not rw_ok
                            else "",
                        )
                    )

        checks.append(
            DiagnosticCheck(
                name="Serial Framing Config",
                passed=True,
                severity="INFO",
                detail=f"Baud={self._baudrate} 8N1 LF-terminated, 100 ms pacing, timeout={self._timeout:.1f} s",
            )
        )

        if self.is_connected and self._psu is not None:
            try:
                ident = self.identify()
                checks.append(
                    DiagnosticCheck(
                        name="Device Response (*IDN?)",
                        passed=True,
                        severity="OK",
                        detail=ident.display_text(),
                    )
                )
                telem = self.poll_telemetry(include_settings=True, include_protection=True)
                checks.append(
                    DiagnosticCheck(
                        name="Measurement Readout (MEASure:ALL:INFO?)",
                        passed=telem.measured_voltage_v is not None,
                        severity="OK" if telem.measured_voltage_v is not None else "ERROR",
                        detail=(
                            f"V={telem.measured_voltage_v:.3f} V, I={telem.measured_current_a:.3f} A, "
                            f"Out={'ON' if telem.output_enabled else 'OFF'}, Mode={telem.operating_mode}"
                            if telem.measured_voltage_v is not None
                            else f"Readout failed: {telem.fault_summary}"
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
                        remediation="Disconnect, power-cycle charger USB interface, and reconnect.",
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
            summary="All charger diagnostics passed" if overall_ok else "Charger diagnostics found issues",
            checks=checks,
            suggested_commands=cmds,
            raw_details={"capabilities": self.get_capabilities(), "interface": self._interface},
        )
