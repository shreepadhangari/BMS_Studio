"""Hardware Abstraction Layer adapter for the TI BQ76952 EVM (`BQS REA`)."""

from __future__ import annotations

import os
import platform
import time
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

from bms_studio.hal.backend_loader import BMSBackend, load_bms_backend
from bms_studio.hal.base_device import (
    BaseDeviceAdapter,
    ConnectionState,
    ConnectionStatus,
    DeviceDiagnosticsReport,
    DeviceIdentityInfo,
    DiagnosticCheck,
    HALError,
)
from bms_studio.utilities.paths import get_user_data_dir
from bms_studio.utilities.units import (
    amps_to_ocd_raw,
    amps_to_occ_raw,
    amps_to_scd_index,
    cuv_cov_raw_to_v,
    delay_3p3ms_raw_to_ms,
    ms_to_delay_3p3ms_raw,
    occ_ocd_raw_to_amps,
    scd_index_to_amps,
    v_to_cov_raw,
    v_to_cuv_raw,
)


@dataclass(frozen=True)
class BMSTelemetry:
    """Normalized BQ76952 telemetry snapshot in SI units (unavailable channels = None)."""

    timestamp_utc: float
    monotonic_s: float
    connected: bool
    cell_voltages_v: List[Optional[float]]  # 16 elements (Cell 1..16), None if masked/unavailable
    active_cell_indices: List[int]
    stack_voltage_v: Optional[float]
    pack_pin_voltage_v: Optional[float]
    ld_pin_voltage_v: Optional[float]
    current_a: Optional[float]  # + = charge, - = discharge
    derived_power_w: Optional[float]
    internal_temp_c: Optional[float]
    thermistor_temps_c: Dict[str, Optional[float]]  # ts1, ts2, ts3, etc.
    min_cell_voltage_v: Optional[float]
    max_cell_voltage_v: Optional[float]
    avg_cell_voltage_v: Optional[float]
    cell_delta_v: Optional[float]
    max_temp_c: Optional[float]
    fet_en: Optional[bool]
    chg_fet_on: Optional[bool]
    dsg_fet_on: Optional[bool]
    pchg_fet_on: Optional[bool]
    pdsg_fet_on: Optional[bool]
    balancing_active_mask: Optional[int]
    balancing_active_cells: List[int]
    safety_alerts: List[str]
    safety_faults: List[str]
    pf_alerts: List[str]
    pf_faults: List[str]
    alarm_flags: List[str]
    alarm_status_hex: str
    operating_mode: str
    security_state: str
    any_safety_fault: bool
    any_pf_fault: bool
    errors: List[str] = field(default_factory=list)


@dataclass(frozen=True)
class BMSProtectionConfigSummary:
    """Normalized BQ76952 Data Memory protection thresholds and FET settings."""

    sense_resistor_mohm: float
    vcell_mode_mask: int
    active_cell_count: int
    cuv_threshold_v: float
    cuv_delay_ms: float
    cov_threshold_v: float
    cov_delay_ms: float
    occ_threshold_a: float
    occ_delay_ms: float
    ocd1_threshold_a: float
    ocd1_delay_ms: float
    ocd2_threshold_a: float
    ocd2_delay_ms: float
    ocd3_threshold_a: float
    ocd3_delay_s: int
    scd_threshold_a: float
    scd_delay_us: float
    otc_threshold_c: float
    otd_threshold_c: float
    utc_threshold_c: float
    utd_threshold_c: float
    enabled_protections_a: int
    enabled_protections_b: int
    enabled_protections_c: int
    fet_options_raw: int
    raw_dm_values: Dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class ConfigDiscrepancy:
    parameter: str
    requested_value: Any
    readback_value: Any
    within_quantization: bool
    note: str = ""


@dataclass(frozen=True)
class ConfigurationWriteReport:
    success: bool
    applied_count: int
    backup_path: Optional[str]
    discrepancies: List[ConfigDiscrepancy]
    readback_summary: Optional[BMSProtectionConfigSummary] = None
    error_message: str = ""


class BQ76952Adapter(BaseDeviceAdapter):
    """Unified thread-safe adapter wrapping `BQS REA` `BQ76952` and BMS services."""

    SUPPORTED_CAPABILITIES: Dict[str, bool] = {
        "cell_voltages_16": True,
        "stack_pack_ld_voltage": True,
        "cc2_current": True,
        "internal_and_thermistor_temps": True,
        "fet_status_and_control": True,
        "safety_and_pf_decoding": True,
        "cell_balancing_status_and_control": True,
        "data_memory_read_write": True,
        "gg_csv_backup_restore": True,
        "calibration": True,
        "onchip_soc_gauge": False,  # Application-derived only
        "hardware_power_register": False,  # Application-derived from V_stack * I_cc2
    }

    def __init__(
        self,
        backend: Optional[BMSBackend] = None,
        simulated_transport_factory: Optional[Any] = None,
    ) -> None:
        super().__init__("TI BQ76952 EVM", "bms")
        self._backend = backend or load_bms_backend()
        self._simulated_transport_factory = simulated_transport_factory

        self._transport: Optional[Any] = None
        self._device: Optional[Any] = None
        self._v_mon: Optional[Any] = None
        self._i_mon: Optional[Any] = None
        self._p_mon: Optional[Any] = None
        self._t_mon: Optional[Any] = None
        self._fets: Optional[Any] = None
        self._prot: Optional[Any] = None
        self._bal: Optional[Any] = None
        self._dm: Optional[Any] = None
        self._cfg: Optional[Any] = None
        self._diag: Optional[Any] = None

        self._bus: int = 1
        self._address: int = 0x08
        self._crc_enabled: bool = False
        self._cell_count: int = 16
        self._sense_resistor_mohm: float = 1.0
        self._cached_units: Optional[Any] = None
        self._cached_temps: Optional[Any] = None
        self._cached_bal: Optional[Any] = None
        self._cached_state: Optional[Any] = None
        self._last_medium_t: float = 0.0
        self._last_slow_t: float = 0.0

    def get_capabilities(self) -> Dict[str, bool]:
        return dict(self.SUPPORTED_CAPABILITIES)

    def set_simulated_factory(self, factory: Optional[Any]) -> None:
        with self._lock:
            self._simulated_transport_factory = factory

    def set_sense_resistor_mohm(self, mohm: float) -> None:
        if mohm <= 0:
            raise ValueError("sense_resistor_mohm must be positive")
        with self._lock:
            self._sense_resistor_mohm = float(mohm)

    def list_available_interfaces(self) -> List[Dict[str, Any]]:
        nodes: List[Dict[str, Any]] = []
        dev_dir = Path("/dev")
        if platform.system() == "Linux" and dev_dir.exists():
            for p in sorted(dev_dir.glob("i2c-*")):
                try:
                    bus_num = int(p.name.split("-", 1)[1])
                except (IndexError, ValueError):
                    bus_num = -1
                nodes.append(
                    {
                        "interface": str(p),
                        "bus": bus_num,
                        "readable": os.access(p, os.R_OK),
                        "writable": os.access(p, os.W_OK),
                    }
                )
        return nodes

    def connect(
        self,
        bus: int = 1,
        address: int = 0x08,
        crc_enabled: bool = False,
        cell_count: int = 16,
        sense_resistor_mohm: float = 1.0,
        allow_writes: bool = False,
        simulate: bool = False,
        **_: Any,
    ) -> ConnectionStatus:
        with self._lock:
            if self.is_connected and self._device is not None:
                return self.get_connection_status()

            self._state = ConnectionState.CONNECTING
            self._simulated = bool(simulate)
            self._bus = int(bus)
            self._address = int(address)
            self._crc_enabled = bool(crc_enabled)
            self._cell_count = max(3, min(16, int(cell_count)))
            self._sense_resistor_mohm = float(sense_resistor_mohm)

            try:
                if simulate:
                    if self._simulated_transport_factory is not None:
                        transport = self._simulated_transport_factory(
                            address=self._address,
                            crc_enabled=self._crc_enabled,
                            sense_resistor_mohm=self._sense_resistor_mohm,
                        )
                    else:
                        transport = self._backend.MockI2CTransport(
                            address=self._address, crc_enabled=self._crc_enabled
                        )
                    self._interface = f"SIM_I2C (bus={self._bus}, addr=0x{self._address:02X})"
                    self.record_trace("INFO", f"Connecting to simulated BQ76952 @ 0x{self._address:02X}")
                else:
                    transport = self._backend.I2CTransport(
                        bus=self._bus,
                        address=self._address,
                        crc_enabled=self._crc_enabled,
                        retry_policy=self._backend.RetryPolicy(max_read_retries=2, base_delay_s=0.005),
                    )
                    self._interface = f"/dev/i2c-{self._bus} @ 0x{self._address:02X}"
                    self.record_trace("INFO", f"Connecting to BQ76952 on {self._interface} crc={self._crc_enabled}")

                device = self._backend.BQ76952(
                    transport,
                    write_mode_enabled=bool(allow_writes),
                    enforce_bounds=True,
                )
                info = device.connect()

                backup_dir = get_user_data_dir() / "backups"
                self._transport = transport
                self._device = device
                self._v_mon = self._backend.VoltageMonitor(device, cell_count=self._cell_count)
                self._i_mon = self._backend.CurrentMonitor(device)
                self._p_mon = self._backend.PowerMonitor()
                self._t_mon = self._backend.TemperatureMonitor(device)
                self._fets = self._backend.FETController(device)
                self._prot = self._backend.ProtectionMonitor(device)
                self._bal = self._backend.BalancingController(device)
                self._dm = self._backend.DataMemoryManager(device)
                self._cfg = self._backend.ConfigurationManager(device, backup_dir=backup_dir)
                self._diag = self._backend.DiagnosticManager(device)

                self._cached_units = device.read_da_user_units(refresh=True)
                self._cached_temps = None
                self._cached_bal = None
                self._cached_state = None
                self._last_medium_t = 0.0
                self._last_slow_t = 0.0

                self._identity = DeviceIdentityInfo(
                    device_type="bms",
                    manufacturer="Texas Instruments",
                    model=f"BQ76952 ({info.device_number_hex})",
                    serial_or_id=f"HW {info.hw_version_hex}, SEC={info.security_state}",
                    firmware_version=f"{info.fw_version} (build {info.build_bcd})",
                    interface=self._interface,
                    simulated=self._simulated,
                    raw={"security_state": info.security_state, "device_number_hex": info.device_number_hex},
                )
                self._mark_success(f"Connected: {self._identity.display_text()}")
                return self.get_connection_status()
            except Exception as exc:
                self._cleanup_handles()
                self._mark_error(str(exc))
                raise HALError(f"BQ76952 connection failed: {exc}") from exc

    def _cleanup_handles(self) -> None:
        if self._device is not None:
            try:
                self._device.close()
            except Exception:
                pass
        self._transport = None
        self._device = None
        self._v_mon = None
        self._i_mon = None
        self._p_mon = None
        self._t_mon = None
        self._fets = None
        self._prot = None
        self._bal = None
        self._dm = None
        self._cfg = None
        self._diag = None
        self._cached_units = None

    def disconnect(self, safe_shutdown: bool = True) -> None:
        _ = safe_shutdown  # Do not alter BQ76952 FETs/configuration on disconnect!
        with self._lock:
            self.record_trace("INFO", "Disconnecting BQ76952 (leaving IC configuration untouched)")
            self._cleanup_handles()
            self._state = ConnectionState.DISCONNECTED
            self._identity = None

    def _require_device(self) -> Any:
        if self._device is None or self._transport is None or not self._transport.is_open:
            raise HALError("BQ76952 is not connected.")
        return self._device

    def identify(self) -> DeviceIdentityInfo:
        with self._lock:
            dev = self._require_device()
            info = dev.read_device_info()
            ident = DeviceIdentityInfo(
                device_type="bms",
                manufacturer="Texas Instruments",
                model=f"BQ76952 ({info.device_number_hex})",
                serial_or_id=f"HW {info.hw_version_hex}, SEC={info.security_state}",
                firmware_version=f"{info.fw_version} (build {info.build_bcd})",
                interface=self._interface,
                simulated=self._simulated,
                raw={"security_state": info.security_state, "in_config_update": info.in_config_update},
            )
            self._identity = ident
            self._mark_success()
            return ident

    def get_cell_voltages(self) -> Dict[int, Optional[float]]:
        with self._lock:
            self._require_device()
            assert self._v_mon is not None
            v_snap = self._v_mon.read(units=self._cached_units)
            active = set(v_snap.active_cell_indices)
            result: Dict[int, Optional[float]] = {}
            for idx in range(1, 17):
                if idx in active:
                    result[idx] = round(v_snap.cells_mv[idx - 1] / 1000.0, 4)
                else:
                    result[idx] = None
            self._mark_success()
            return result

    def get_stack_voltage(self) -> float:
        with self._lock:
            self._require_device()
            assert self._v_mon is not None
            v_snap = self._v_mon.read(units=self._cached_units)
            self._mark_success()
            return float(v_snap.stack_v)

    def get_pack_voltage(self) -> float:
        with self._lock:
            self._require_device()
            assert self._v_mon is not None
            v_snap = self._v_mon.read(units=self._cached_units)
            self._mark_success()
            return float(v_snap.pack_pin_v)

    def get_ld_voltage(self) -> float:
        with self._lock:
            self._require_device()
            assert self._v_mon is not None
            v_snap = self._v_mon.read(units=self._cached_units)
            self._mark_success()
            return float(v_snap.ld_pin_v)

    def get_current(self) -> float:
        with self._lock:
            self._require_device()
            assert self._i_mon is not None
            c_snap = self._i_mon.read(units=self._cached_units)
            self._mark_success()
            return float(c_snap.cc2_a)

    def get_temperatures(self) -> Dict[str, Optional[float]]:
        with self._lock:
            self._require_device()
            assert self._t_mon is not None
            t_snap = self._t_mon.read()
            self._mark_success()
            return {name: ch.temp_c for name, ch in t_snap.channels.items()}

    def get_fet_status(self) -> Dict[str, Any]:
        with self._lock:
            self._require_device()
            assert self._fets is not None
            snap = self._fets.read_status()
            self._mark_success()
            return {
                "fet_en": snap.fet_en,
                "chg_fet_on": snap.chg_fet_on,
                "dsg_fet_on": snap.dsg_fet_on,
                "pchg_fet_on": snap.pchg_fet_on,
                "pdsg_fet_on": snap.pdsg_fet_on,
                "fet_status_raw": snap.fet_status_raw,
                "manufacturing_status_raw": snap.manufacturing_status_raw,
                "fet_override_raw": snap.fet_override_raw,
                "dchg_pin": snap.dchg_pin_asserted,
                "ddsg_pin": snap.ddsg_pin_asserted,
                "alrt_pin": snap.alrt_pin_asserted,
            }

    def set_fet_enable(self, enabled: bool, confirm: bool = True) -> Dict[str, Any]:
        with self._lock:
            dev = self._require_device()
            assert self._fets is not None
            prev = dev.write_mode_enabled
            dev.enable_write_mode(True, reason="BMS_Studio_FET_EN")
            try:
                self.record_trace("TX", f"set_fet_enable({enabled})")
                self._fets.set_fet_enable(enabled, confirm=confirm)
                return self.get_fet_status()
            finally:
                dev.enable_write_mode(prev, reason="restore")

    def all_fets_off(self) -> Dict[str, Any]:
        with self._lock:
            dev = self._require_device()
            assert self._fets is not None
            prev = dev.write_mode_enabled
            dev.enable_write_mode(True, reason="BMS_Studio_ALL_FETS_OFF")
            try:
                self.record_trace("TX", "ALL_FETS_OFF (0x0095)")
                self._fets.all_fets_off()
                return self.get_fet_status()
            finally:
                dev.enable_write_mode(prev, reason="restore")

    def all_fets_on(self, confirm: bool = True) -> Dict[str, Any]:
        with self._lock:
            dev = self._require_device()
            assert self._fets is not None
            prev = dev.write_mode_enabled
            dev.enable_write_mode(True, reason="BMS_Studio_ALL_FETS_ON")
            try:
                self.record_trace("TX", "ALL_FETS_ON (0x0096)")
                self._fets.all_fets_on(confirm_hazardous=confirm)
                return self.get_fet_status()
            finally:
                dev.enable_write_mode(prev, reason="restore")

    def chg_pchg_off(self) -> Dict[str, Any]:
        with self._lock:
            dev = self._require_device()
            assert self._fets is not None
            prev = dev.write_mode_enabled
            dev.enable_write_mode(True, reason="BMS_Studio_CHG_PCHG_OFF")
            try:
                self.record_trace("TX", "CHG_PCHG_OFF (0x0094)")
                self._fets.chg_pchg_off()
                return self.get_fet_status()
            finally:
                dev.enable_write_mode(prev, reason="restore")

    def dsg_pdsg_off(self) -> Dict[str, Any]:
        with self._lock:
            dev = self._require_device()
            assert self._fets is not None
            prev = dev.write_mode_enabled
            dev.enable_write_mode(True, reason="BMS_Studio_DSG_PDSG_OFF")
            try:
                self.record_trace("TX", "DSG_PDSG_OFF (0x0093)")
                self._fets.dsg_pdsg_off()
                return self.get_fet_status()
            finally:
                dev.enable_write_mode(prev, reason="restore")

    def get_balancing_status(self) -> Dict[str, Any]:
        with self._lock:
            self._require_device()
            assert self._bal is not None
            snap = self._bal.read_status()
            self._mark_success()
            return {
                "active_cell_mask": snap.active_cell_mask,
                "active_cells": list(snap.active_cells),
                "active_count": snap.active_count,
                "cb_set_lvl_mv": snap.cb_set_lvl_mv,
                "cell_balance_times_s": list(snap.cell_balance_times_s),
                "balancing_config_raw": snap.balancing_config_raw,
            }

    def set_balancing_cells(self, cell_mask: int, confirm: bool = True) -> Dict[str, Any]:
        with self._lock:
            dev = self._require_device()
            assert self._bal is not None
            prev = dev.write_mode_enabled
            dev.enable_write_mode(True, reason="BMS_Studio_BALANCING")
            try:
                self._bal.set_active_cells(cell_mask, confirm=confirm)
                return self.get_balancing_status()
            finally:
                dev.enable_write_mode(prev, reason="restore")

    def stop_balancing(self) -> Dict[str, Any]:
        with self._lock:
            dev = self._require_device()
            assert self._bal is not None
            prev = dev.write_mode_enabled
            dev.enable_write_mode(True, reason="BMS_Studio_STOP_BALANCING")
            try:
                self._bal.stop_balancing()
                return self.get_balancing_status()
            finally:
                dev.enable_write_mode(prev, reason="restore")

    def get_protection_status(self) -> Dict[str, Any]:
        with self._lock:
            self._require_device()
            assert self._prot is not None
            snap = self._prot.read_status()
            self._mark_success()
            return {
                "any_safety_alert": snap.any_safety_alert,
                "any_safety_fault": snap.any_safety_fault,
                "any_pf_alert": snap.any_pf_alert,
                "any_pf_fault": snap.any_pf_fault,
                "safety_alerts": (
                    snap.safety_alert_a.active_flags
                    + snap.safety_alert_b.active_flags
                    + snap.safety_alert_c.active_flags
                ),
                "safety_faults": list(snap.active_safety_faults),
                "pf_alerts": (
                    snap.pf_alert_a.active_flags
                    + snap.pf_alert_b.active_flags
                    + snap.pf_alert_c.active_flags
                    + snap.pf_alert_d.active_flags
                ),
                "pf_faults": list(snap.active_pf_faults),
                "alarm_flags": list(snap.alarm_status.active_flags),
                "alarm_status_hex": snap.alarm_status.hex_value,
            }

    def get_safety_status(self) -> Dict[str, Any]:
        p = self.get_protection_status()
        return {
            "any_safety_alert": p["any_safety_alert"],
            "any_safety_fault": p["any_safety_fault"],
            "safety_alerts": p["safety_alerts"],
            "safety_faults": p["safety_faults"],
        }

    def get_pf_status(self) -> Dict[str, Any]:
        p = self.get_protection_status()
        return {
            "any_pf_alert": p["any_pf_alert"],
            "any_pf_fault": p["any_pf_fault"],
            "pf_alerts": p["pf_alerts"],
            "pf_faults": p["pf_faults"],
        }

    def clear_alarms(self) -> None:
        with self._lock:
            dev = self._require_device()
            assert self._prot is not None
            prev = dev.write_mode_enabled
            dev.enable_write_mode(True, reason="BMS_Studio_CLEAR_ALARMS")
            try:
                self._prot.clear_alarms()
                self._mark_success()
            finally:
                dev.enable_write_mode(prev, reason="restore")

    def recover_latch(self, latch: str, confirm: bool = True) -> Dict[str, Any]:
        with self._lock:
            dev = self._require_device()
            assert self._prot is not None
            prev = dev.write_mode_enabled
            dev.enable_write_mode(True, reason=f"BMS_Studio_RECOVER_{latch}")
            try:
                self._prot.recover_latch(latch, confirm=confirm)
                return self.get_protection_status()
            finally:
                dev.enable_write_mode(prev, reason="restore")

    def read_configuration(self) -> BMSProtectionConfigSummary:
        """Read current BQ76952 protection, Vcell Mode, and FET configuration."""
        with self._lock:
            self._require_device()
            assert self._dm is not None
            r = self._sense_resistor_mohm

            def _rd(addr: int) -> Any:
                return self._dm.read_parameter(addr).value

            vcell_mask = int(_rd(0x9304)) & 0xFFFF
            active_cells = bin(vcell_mask).count("1") if vcell_mask > 0 else self._cell_count

            cuv_raw = int(_rd(0x9275))
            cuv_del = int(_rd(0x9276))
            cov_raw = int(_rd(0x9278))
            cov_del = int(_rd(0x9279))
            occ_raw = int(_rd(0x9280))
            occ_del = int(_rd(0x9281))
            ocd1_raw = int(_rd(0x9282))
            ocd1_del = int(_rd(0x9283))
            ocd2_raw = int(_rd(0x9284))
            ocd2_del = int(_rd(0x9285))
            ocd3_raw = int(_rd(0x928A))
            ocd3_del = int(_rd(0x928C))
            scd_idx = int(_rd(0x9286))
            scd_del = int(_rd(0x9287))
            otc_c = float(_rd(0x929A))
            otd_c = float(_rd(0x929D))
            utc_c = float(_rd(0x92A6))
            utd_c = float(_rd(0x92A9))
            en_a = int(_rd(0x9261))
            en_b = int(_rd(0x9262))
            en_c = int(_rd(0x9263))
            fet_opts = int(_rd(0x9308))

            units = self._cached_units or self._device.read_da_user_units()  # type: ignore[union-attr]
            ocd3_a = abs(ocd3_raw * units.user_amps_ma_per_lsb) / 1000.0

            self._mark_success()
            return BMSProtectionConfigSummary(
                sense_resistor_mohm=r,
                vcell_mode_mask=vcell_mask,
                active_cell_count=active_cells,
                cuv_threshold_v=cuv_cov_raw_to_v(cuv_raw),
                cuv_delay_ms=delay_3p3ms_raw_to_ms(cuv_del),
                cov_threshold_v=cuv_cov_raw_to_v(cov_raw),
                cov_delay_ms=delay_3p3ms_raw_to_ms(cov_del),
                occ_threshold_a=occ_ocd_raw_to_amps(occ_raw, r),
                occ_delay_ms=delay_3p3ms_raw_to_ms(occ_del),
                ocd1_threshold_a=occ_ocd_raw_to_amps(ocd1_raw, r),
                ocd1_delay_ms=delay_3p3ms_raw_to_ms(ocd1_del),
                ocd2_threshold_a=occ_ocd_raw_to_amps(ocd2_raw, r),
                ocd2_delay_ms=delay_3p3ms_raw_to_ms(ocd2_del),
                ocd3_threshold_a=round(ocd3_a, 3),
                ocd3_delay_s=ocd3_del,
                scd_threshold_a=scd_index_to_amps(scd_idx, r),
                scd_delay_us=float(scd_del) * 15.0,
                otc_threshold_c=otc_c,
                otd_threshold_c=otd_c,
                utc_threshold_c=utc_c,
                utd_threshold_c=utd_c,
                enabled_protections_a=en_a,
                enabled_protections_b=en_b,
                enabled_protections_c=en_c,
                fet_options_raw=fet_opts,
                raw_dm_values={
                    "0x9275_cuv": cuv_raw,
                    "0x9278_cov": cov_raw,
                    "0x9280_occ": occ_raw,
                    "0x9282_ocd1": ocd1_raw,
                    "0x9284_ocd2": ocd2_raw,
                    "0x9286_scd": scd_idx,
                    "0x9304_vcell_mode": vcell_mask,
                },
            )

    def write_configuration(
        self,
        updates: Dict[str | int, int | float],
        create_backup: bool = True,
        verify: bool = True,
    ) -> ConfigurationWriteReport:
        """Backup Data Memory, apply updates inside CONFIG_UPDATE, and verify readback."""
        with self._lock:
            dev = self._require_device()
            assert self._dm is not None and self._cfg is not None

            backup_path: Optional[str] = None
            if create_backup and updates:
                try:
                    backup_path = str(self._cfg.create_backup(label="pre_apply"))
                except Exception as exc:
                    return ConfigurationWriteReport(
                        success=False,
                        applied_count=0,
                        backup_path=None,
                        discrepancies=[],
                        error_message=f"Pre-write backup failed: {exc}",
                    )

            prev = dev.write_mode_enabled
            dev.enable_write_mode(True, reason="BMS_Studio_WRITE_CONFIG")
            try:
                changes = self._dm.write_parameters(updates, dry_run=False, verify=verify)
                discrepancies: List[ConfigDiscrepancy] = []
                for ident, req in updates.items():
                    readback = self._dm.read_parameter(ident)
                    if isinstance(req, float) or isinstance(readback.value, float):
                        ok = abs(float(readback.value) - float(req)) < 1e-3
                    else:
                        ok = int(readback.value) == int(req)
                    if not ok:
                        discrepancies.append(
                            ConfigDiscrepancy(
                                parameter=readback.name,
                                requested_value=req,
                                readback_value=readback.value,
                                within_quantization=False,
                                note="Readback mismatch after write",
                            )
                        )
                if 0x9304 in updates or "Vcell Mode" in updates:
                    self._v_mon.read_vcell_mode(refresh=True)  # type: ignore[union-attr]
                summary = self.read_configuration()
                self._mark_success(f"Applied {len(changes)} BQ76952 DM parameter(s)")
                return ConfigurationWriteReport(
                    success=len(discrepancies) == 0,
                    applied_count=len(changes),
                    backup_path=backup_path,
                    discrepancies=discrepancies,
                    readback_summary=summary,
                )
            except Exception as exc:
                self._mark_error(str(exc))
                return ConfigurationWriteReport(
                    success=False,
                    applied_count=0,
                    backup_path=backup_path,
                    discrepancies=[],
                    error_message=str(exc),
                )
            finally:
                dev.enable_write_mode(prev, reason="restore")

    def apply_protection_limits(
        self,
        *,
        cuv_v: Optional[float] = None,
        cov_v: Optional[float] = None,
        occ_a: Optional[float] = None,
        ocd1_a: Optional[float] = None,
        ocd2_a: Optional[float] = None,
        scd_a: Optional[float] = None,
        otc_c: Optional[float] = None,
        otd_c: Optional[float] = None,
        utc_c: Optional[float] = None,
        utd_c: Optional[float] = None,
        cuv_delay_ms: Optional[float] = None,
        cov_delay_ms: Optional[float] = None,
        vcell_mode_mask: Optional[int] = None,
        enabled_protections_a: Optional[int] = None,
        enabled_protections_b: Optional[int] = None,
        create_backup: bool = True,
    ) -> ConfigurationWriteReport:
        """Convert engineering protection thresholds to BQ76952 DM values, apply, and verify."""
        r = self._sense_resistor_mohm
        updates: Dict[str | int, int | float] = {}
        requested_eng: Dict[str, tuple[float, int]] = {}

        if cuv_v is not None:
            raw = v_to_cuv_raw(cuv_v)
            updates[0x9275] = raw
            requested_eng["CUV Threshold (V)"] = (cuv_v, raw)
        if cov_v is not None:
            raw = v_to_cov_raw(cov_v)
            updates[0x9278] = raw
            requested_eng["COV Threshold (V)"] = (cov_v, raw)
        if cuv_delay_ms is not None:
            updates[0x9276] = ms_to_delay_3p3ms_raw(cuv_delay_ms, max_raw=2047)
        if cov_delay_ms is not None:
            updates[0x9279] = ms_to_delay_3p3ms_raw(cov_delay_ms, max_raw=2047)
        if occ_a is not None:
            raw = amps_to_occ_raw(occ_a, r)
            updates[0x9280] = raw
            requested_eng["OCC Threshold (A)"] = (occ_a, raw)
        if ocd1_a is not None:
            raw = amps_to_ocd_raw(ocd1_a, r)
            updates[0x9282] = raw
            requested_eng["OCD1 Threshold (A)"] = (ocd1_a, raw)
        if ocd2_a is not None:
            raw = amps_to_ocd_raw(ocd2_a, r)
            updates[0x9284] = raw
            requested_eng["OCD2 Threshold (A)"] = (ocd2_a, raw)
        if scd_a is not None:
            idx = amps_to_scd_index(scd_a, r)
            updates[0x9286] = idx
            requested_eng["SCD Threshold (A)"] = (scd_a, idx)
        if otc_c is not None:
            updates[0x929A] = int(round(otc_c))
        if otd_c is not None:
            updates[0x929D] = int(round(otd_c))
        if utc_c is not None:
            updates[0x92A6] = int(round(utc_c))
        if utd_c is not None:
            updates[0x92A9] = int(round(utd_c))
        if vcell_mode_mask is not None:
            updates[0x9304] = int(vcell_mode_mask) & 0xFFFF
        if enabled_protections_a is not None:
            updates[0x9261] = int(enabled_protections_a) & 0xFC
        if enabled_protections_b is not None:
            updates[0x9262] = int(enabled_protections_b) & 0xF7

        report = self.write_configuration(updates, create_backup=create_backup, verify=True)
        if not report.success or report.readback_summary is None:
            return report

        # Add quantization note if BQ76952 step size shifted requested value
        summary = report.readback_summary
        discrepancies = list(report.discrepancies)
        quant_checks = {
            "CUV Threshold (V)": summary.cuv_threshold_v,
            "COV Threshold (V)": summary.cov_threshold_v,
            "OCC Threshold (A)": summary.occ_threshold_a,
            "OCD1 Threshold (A)": summary.ocd1_threshold_a,
            "OCD2 Threshold (A)": summary.ocd2_threshold_a,
            "SCD Threshold (A)": summary.scd_threshold_a,
        }
        for label, (req_val, _) in requested_eng.items():
            actual_val = quant_checks[label]
            if abs(actual_val - req_val) > 1e-3:
                discrepancies.append(
                    ConfigDiscrepancy(
                        parameter=label,
                        requested_value=req_val,
                        readback_value=actual_val,
                        within_quantization=True,
                        note=f"Quantized by BQ76952 register step ({req_val:.3f} -> {actual_val:.3f})",
                    )
                )

        return ConfigurationWriteReport(
            success=report.success,
            applied_count=report.applied_count,
            backup_path=report.backup_path,
            discrepancies=discrepancies,
            readback_summary=summary,
            error_message=report.error_message,
        )

    def backup_configuration(self, output_path: Optional[str | Path] = None) -> Path:
        with self._lock:
            self._require_device()
            assert self._cfg is not None
            if output_path is None:
                path = self._cfg.create_backup(label="manual")
            else:
                path = self._cfg.export_gg_csv(output_path)
            self._mark_success(f"Exported .gg.csv backup to {path}")
            return Path(path)

    def restore_configuration(self, source_path: str | Path, dry_run: bool = False) -> Dict[str, Any]:
        with self._lock:
            dev = self._require_device()
            assert self._cfg is not None
            if dry_run:
                res = self._cfg.import_gg_csv(source_path, dry_run=True)
                self._mark_success()
                return res
            prev = dev.write_mode_enabled
            dev.enable_write_mode(True, reason="BMS_Studio_RESTORE_GG_CSV")
            try:
                res = self._cfg.import_gg_csv(source_path, dry_run=False, create_backup=True, verify=True)
                self._v_mon.read_vcell_mode(refresh=True)  # type: ignore[union-attr]
                self._mark_success(f"Restored .gg.csv from {source_path}")
                return res
            finally:
                dev.enable_write_mode(prev, reason="restore")

    def poll_telemetry(self, include_medium: bool = True, include_slow: bool = True) -> BMSTelemetry:
        now_utc = time.time()
        now_mono = time.monotonic()
        errors: List[str] = []

        with self._lock:
            if not self.is_connected or self._device is None:
                return BMSTelemetry(
                    timestamp_utc=now_utc,
                    monotonic_s=now_mono,
                    connected=False,
                    cell_voltages_v=[None] * 16,
                    active_cell_indices=[],
                    stack_voltage_v=None,
                    pack_pin_voltage_v=None,
                    ld_pin_voltage_v=None,
                    current_a=None,
                    derived_power_w=None,
                    internal_temp_c=None,
                    thermistor_temps_c={},
                    min_cell_voltage_v=None,
                    max_cell_voltage_v=None,
                    avg_cell_voltage_v=None,
                    cell_delta_v=None,
                    max_temp_c=None,
                    fet_en=None,
                    chg_fet_on=None,
                    dsg_fet_on=None,
                    pchg_fet_on=None,
                    pdsg_fet_on=None,
                    balancing_active_mask=None,
                    balancing_active_cells=[],
                    safety_alerts=[],
                    safety_faults=[],
                    pf_alerts=[],
                    pf_faults=[],
                    alarm_flags=[],
                    alarm_status_hex="",
                    operating_mode="Disconnected",
                    security_state="UNKNOWN",
                    any_safety_fault=False,
                    any_pf_fault=False,
                )

            try:
                assert (
                    self._v_mon is not None
                    and self._i_mon is not None
                    and self._p_mon is not None
                    and self._t_mon is not None
                    and self._fets is not None
                    and self._prot is not None
                    and self._bal is not None
                )

                v_snap = self._v_mon.read(units=self._cached_units)
                i_snap = self._i_mon.read(units=self._cached_units)
                p_snap = self._p_mon.compute(stack_mv=v_snap.stack_mv, current_ma=i_snap.cc2_ma)
                fet_snap = self._fets.read_status()
                prot_snap = self._prot.read_status()

                if include_medium or self._cached_temps is None or (now_mono - self._last_medium_t >= 1.0):
                    self._cached_temps = self._t_mon.read()
                    self._cached_bal = self._bal.read_status()
                    self._last_medium_t = now_mono

                if include_slow or self._cached_state is None or (now_mono - self._last_slow_t >= 2.0):
                    self._cached_state = self._device.read_state_snapshot()
                    self._last_slow_t = now_mono

                t_snap = self._cached_temps
                bal_snap = self._cached_bal
                st_snap = self._cached_state

                active = set(v_snap.active_cell_indices)
                cells_v: List[Optional[float]] = [
                    round(v_snap.cells_mv[idx - 1] / 1000.0, 4) if idx in active else None
                    for idx in range(1, 17)
                ]

                therm_dict = (
                    {
                        name: ch.temp_c
                        for name, ch in t_snap.channels.items()
                        if name != "internal" and ch.temp_c is not None
                    }
                    if t_snap is not None
                    else {}
                )

                self._mark_success()
                return BMSTelemetry(
                    timestamp_utc=now_utc,
                    monotonic_s=now_mono,
                    connected=True,
                    cell_voltages_v=cells_v,
                    active_cell_indices=list(v_snap.active_cell_indices),
                    stack_voltage_v=round(float(v_snap.stack_v), 4),
                    pack_pin_voltage_v=round(float(v_snap.pack_pin_v), 4),
                    ld_pin_voltage_v=round(float(v_snap.ld_pin_v), 4),
                    current_a=round(float(i_snap.cc2_a), 4),
                    derived_power_w=round(float(p_snap.power_w), 4),
                    internal_temp_c=float(t_snap.internal_c) if t_snap is not None else None,
                    thermistor_temps_c=therm_dict,
                    min_cell_voltage_v=round(v_snap.min_cell_mv / 1000.0, 4),
                    max_cell_voltage_v=round(v_snap.max_cell_mv / 1000.0, 4),
                    avg_cell_voltage_v=round(v_snap.avg_cell_mv / 1000.0, 4),
                    cell_delta_v=round(v_snap.delta_cell_mv / 1000.0, 4),
                    max_temp_c=float(t_snap.max_temp_c) if t_snap is not None else None,
                    fet_en=fet_snap.fet_en,
                    chg_fet_on=fet_snap.chg_fet_on,
                    dsg_fet_on=fet_snap.dsg_fet_on,
                    pchg_fet_on=fet_snap.pchg_fet_on,
                    pdsg_fet_on=fet_snap.pdsg_fet_on,
                    balancing_active_mask=bal_snap.active_cell_mask if bal_snap is not None else None,
                    balancing_active_cells=list(bal_snap.active_cells) if bal_snap is not None else [],
                    safety_alerts=(
                        prot_snap.safety_alert_a.active_flags
                        + prot_snap.safety_alert_b.active_flags
                        + prot_snap.safety_alert_c.active_flags
                    ),
                    safety_faults=list(prot_snap.active_safety_faults),
                    pf_alerts=(
                        prot_snap.pf_alert_a.active_flags
                        + prot_snap.pf_alert_b.active_flags
                        + prot_snap.pf_alert_c.active_flags
                        + prot_snap.pf_alert_d.active_flags
                    ),
                    pf_faults=list(prot_snap.active_pf_faults),
                    alarm_flags=list(prot_snap.alarm_status.active_flags),
                    alarm_status_hex=prot_snap.alarm_status.hex_value,
                    operating_mode=st_snap.operating_mode.value if st_snap is not None else "UNKNOWN",
                    security_state=st_snap.security_state.value if st_snap is not None else "UNKNOWN",
                    any_safety_fault=bool(prot_snap.any_safety_fault),
                    any_pf_fault=bool(prot_snap.any_pf_fault),
                    errors=errors,
                )
            except Exception as exc:
                self._mark_warning(str(exc))
                errors.append(str(exc))
                return BMSTelemetry(
                    timestamp_utc=now_utc,
                    monotonic_s=now_mono,
                    connected=False,
                    cell_voltages_v=[None] * 16,
                    active_cell_indices=[],
                    stack_voltage_v=None,
                    pack_pin_voltage_v=None,
                    ld_pin_voltage_v=None,
                    current_a=None,
                    derived_power_w=None,
                    internal_temp_c=None,
                    thermistor_temps_c={},
                    min_cell_voltage_v=None,
                    max_cell_voltage_v=None,
                    avg_cell_voltage_v=None,
                    cell_delta_v=None,
                    max_temp_c=None,
                    fet_en=None,
                    chg_fet_on=None,
                    dsg_fet_on=None,
                    pchg_fet_on=None,
                    pdsg_fet_on=None,
                    balancing_active_mask=None,
                    balancing_active_cells=[],
                    safety_alerts=[],
                    safety_faults=[],
                    pf_alerts=[],
                    pf_faults=[],
                    alarm_flags=[],
                    alarm_status_hex="",
                    operating_mode="Comm Error",
                    security_state="UNKNOWN",
                    any_safety_fault=False,
                    any_pf_fault=False,
                    errors=errors,
                )

    def run_diagnostics(self, **_: Any) -> DeviceDiagnosticsReport:
        checks: List[DiagnosticCheck] = []
        cmds = [
            f"ls -l /dev/i2c-{self._bus} /dev/i2c-*",
            f"i2cdetect -y {self._bus}  # expect 0x{self._address:02X}",
            "groups $USER  # verify 'i2c' membership",
            "sudo usermod -aG i2c $USER  # add user to i2c group if permission denied",
            "grep -i i2c /boot/firmware/config.txt /boot/config.txt 2>/dev/null",
        ]

        if self._simulated:
            checks.append(
                DiagnosticCheck(
                    name="Simulation Mode",
                    passed=True,
                    severity="INFO",
                    detail="BQ76952 adapter is explicitly running in Simulation Mode.",
                )
            )
        else:
            nodes = self.list_available_interfaces()
            target_node = Path(f"/dev/i2c-{self._bus}")
            if platform.system() != "Linux":
                checks.append(
                    DiagnosticCheck(
                        name="Linux I²C Kernel Bus",
                        passed=False,
                        severity="ERROR",
                        detail=f"Hardware /dev/i2c-{self._bus} is only available on Linux / Raspberry Pi OS (host is {platform.system()}).",
                        remediation="Deploy on Raspberry Pi 5 or enable Simulation Mode on non-Linux hosts.",
                    )
                )
            else:
                exists = target_node.exists()
                checks.append(
                    DiagnosticCheck(
                        name=f"I²C Bus Node ({target_node})",
                        passed=exists,
                        severity="OK" if exists else "ERROR",
                        detail=(
                            f"Found {target_node} (all nodes: {', '.join(n['interface'] for n in nodes)})"
                            if exists
                            else f"{target_node} missing. Enable dtparam=i2c_arm=on and load i2c-dev."
                        ),
                        remediation="Run setup_rpi5_permissions.sh and reboot Raspberry Pi." if not exists else "",
                    )
                )
                if exists:
                    rw_ok = os.access(target_node, os.R_OK | os.W_OK)
                    checks.append(
                        DiagnosticCheck(
                            name=f"I²C Permissions ({target_node})",
                            passed=rw_ok,
                            severity="OK" if rw_ok else "ERROR",
                            detail="Read/write access granted" if rw_ok else f"Permission denied on {target_node}",
                            remediation="Add user to 'i2c' group: sudo usermod -aG i2c $USER" if not rw_ok else "",
                        )
                    )

        checks.append(
            DiagnosticCheck(
                name="I²C Address & CRC Config",
                passed=True,
                severity="INFO",
                detail=f"Bus={self._bus}, 7-bit Address=0x{self._address:02X}, CRC-8={'Enabled' if self._crc_enabled else 'Disabled'}",
            )
        )

        if self.is_connected and self._device is not None:
            try:
                ident = self.identify()
                checks.append(
                    DiagnosticCheck(
                        name="BQ76952 Identity (0x0001..0x0009)",
                        passed=True,
                        severity="OK",
                        detail=ident.display_text(),
                    )
                )
                telem = self.poll_telemetry(include_medium=True, include_slow=True)
                checks.append(
                    DiagnosticCheck(
                        name="Live Telemetry & FET Readout",
                        passed=telem.stack_voltage_v is not None,
                        severity="OK" if telem.stack_voltage_v is not None else "ERROR",
                        detail=(
                            f"Stack={telem.stack_voltage_v:.3f} V, Current={telem.current_a:.3f} A, "
                            f"CHG={'ON' if telem.chg_fet_on else 'OFF'}, DSG={'ON' if telem.dsg_fet_on else 'OFF'}, "
                            f"Mode={telem.operating_mode}, Sec={telem.security_state}"
                            if telem.stack_voltage_v is not None
                            else f"Telemetry errors: {', '.join(telem.errors)}"
                        ),
                    )
                )
            except Exception as exc:
                checks.append(
                    DiagnosticCheck(
                        name="Active I²C Communication",
                        passed=False,
                        severity="ERROR",
                        detail=str(exc),
                        remediation="Check 3.3V SDA/SCL/GND wiring, EVM WAKE button, and CRC setting.",
                    )
                )
        else:
            checks.append(
                DiagnosticCheck(
                    name="Backend Connection",
                    passed=False,
                    severity="WARNING",
                    detail=f"Not connected ({self._last_error or 'click Connect to probe 0x08'})",
                )
            )

        overall_ok = all(c.passed or c.severity == "INFO" for c in checks)
        return DeviceDiagnosticsReport(
            device_name=self.device_name,
            timestamp_utc=datetime.now(timezone.utc).isoformat(timespec="seconds"),
            overall_ok=overall_ok,
            summary="All BQ76952 diagnostics passed" if overall_ok else "BQ76952 diagnostics found issues",
            checks=checks,
            suggested_commands=cmds,
            raw_details={"capabilities": self.get_capabilities(), "interface": self._interface},
        )
