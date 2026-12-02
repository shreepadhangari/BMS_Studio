"""Unified device manager coordinating Charger, Electronic Load, and BQ76952 adapters."""

from __future__ import annotations

import threading
from dataclasses import dataclass
from typing import Any, Dict, Optional

from bms_studio.core.event_manager import EventManager, EventSeverity
from bms_studio.core.profile_manager import BatteryProfile
from bms_studio.hal.base_device import ConnectionState, ConnectionStatus, DeviceDiagnosticsReport
from bms_studio.hal.bms_adapter import BQ76952Adapter
from bms_studio.hal.charger_adapter import ChargerAdapter
from bms_studio.hal.load_adapter import ElectronicLoadAdapter
from bms_studio.hal.mock_devices import SimulationRig, create_simulation_rig
from simulation.battery_model import BatteryModelConfig


@dataclass(frozen=True)
class ConnectAllResult:
    charger: Optional[ConnectionStatus]
    load: Optional[ConnectionStatus]
    bms: Optional[ConnectionStatus]
    errors: Dict[str, str]
    step0_ready: bool


class DeviceManager:
    """Coordinates independent connections, simulation switching, and diagnostics."""

    def __init__(
        self,
        event_manager: EventManager,
        *,
        charger: Optional[ChargerAdapter] = None,
        load: Optional[ElectronicLoadAdapter] = None,
        bms: Optional[BQ76952Adapter] = None,
    ) -> None:
        self.events = event_manager
        self._lock = threading.RLock()
        self._simulation_mode: bool = False
        self._sim_rig: Optional[SimulationRig] = None

        self.charger: ChargerAdapter = charger or ChargerAdapter()
        self.load: ElectronicLoadAdapter = load or ElectronicLoadAdapter()
        self.bms: BQ76952Adapter = bms or BQ76952Adapter()

        # Bind simulation factories immediately so simulation rig can be toggled cleanly
        self._ensure_sim_rig_bound(BatteryProfile())

    def _ensure_sim_rig_bound(self, battery_profile: BatteryProfile) -> SimulationRig:
        cfg = BatteryModelConfig(
            chemistry=battery_profile.chemistry,
            cell_count=battery_profile.series_cells,
            nominal_capacity_ah=battery_profile.nominal_capacity_ah,
            cell_internal_resistance_ohm=battery_profile.cell_internal_resistance_ohm,
        )
        if self._sim_rig is None:
            self._sim_rig = create_simulation_rig(
                battery_config=cfg,
                sense_resistor_mohm=battery_profile.sense_resistor_mohm,
            )
            # Wire shared battery simulator factories into our adapters
            self.charger.set_simulated_factory(self._sim_rig.charger_adapter._simulated_psu_factory)
            self.load.set_simulated_factory(self._sim_rig.load_adapter._simulated_transport_factory)
            self.bms.set_simulated_factory(self._sim_rig.bms_adapter._simulated_transport_factory)
        return self._sim_rig

    @property
    def simulation_mode(self) -> bool:
        with self._lock:
            return self._simulation_mode

    @property
    def simulation_rig(self) -> Optional[SimulationRig]:
        with self._lock:
            return self._sim_rig

    def set_simulation_mode(
        self,
        enabled: bool,
        battery_profile: Optional[BatteryProfile] = None,
    ) -> None:
        """Explicitly switch between real hardware mode and simulation mode."""
        with self._lock:
            enabled_b = bool(enabled)
            if enabled_b == self._simulation_mode and (not enabled_b or self._sim_rig is not None):
                return
            self.disconnect_all(safe_shutdown=True)
            self._simulation_mode = enabled_b
            if enabled_b:
                self._ensure_sim_rig_bound(battery_profile or BatteryProfile())
                self.events.emit(
                    EventSeverity.WARNING,
                    "SIMULATION_MODE",
                    "Simulation Mode ENABLED — using coupled mock charger, load, and BQ76952.",
                    source="device_manager",
                )
            else:
                self.events.emit(
                    EventSeverity.INFO,
                    "HARDWARE_MODE",
                    "Simulation Mode DISABLED — using real hardware interfaces.",
                    source="device_manager",
                )

    def reconfigure_simulator(self, battery_profile: BatteryProfile) -> None:
        with self._lock:
            rig = self._ensure_sim_rig_bound(battery_profile)
            rig.reconfigure_battery(
                BatteryModelConfig(
                    chemistry=battery_profile.chemistry,
                    cell_count=battery_profile.series_cells,
                    nominal_capacity_ah=battery_profile.nominal_capacity_ah,
                    cell_internal_resistance_ohm=battery_profile.cell_internal_resistance_ohm,
                )
            )
            self.bms.set_sense_resistor_mohm(battery_profile.sense_resistor_mohm)

    def connect_charger(
        self,
        *,
        port: Optional[str] = None,
        baudrate: int = 115200,
        timeout: float = 2.0,
    ) -> ConnectionStatus:
        status = self.charger.connect(
            port=port,
            baudrate=baudrate,
            timeout=timeout,
            simulate=self._simulation_mode,
        )
        self.events.emit(
            EventSeverity.INFO,
            "DEVICE_CONNECTED",
            f"Charger connected on {status.interface} (sim={status.simulated})",
            source="charger",
        )
        return status

    def connect_load(
        self,
        *,
        backend_name: str = "auto",
        device_address: int = 0x01,
        enforce_derating: bool = True,
    ) -> ConnectionStatus:
        status = self.load.connect(
            backend_name=backend_name,
            device_address=device_address,
            enforce_derating=enforce_derating,
            simulate=self._simulation_mode,
        )
        self.events.emit(
            EventSeverity.INFO,
            "DEVICE_CONNECTED",
            f"Electronic load connected on {status.interface} (sim={status.simulated})",
            source="load",
        )
        return status

    def connect_bms(
        self,
        *,
        bus: int = 1,
        address: int = 0x08,
        crc_enabled: bool = False,
        cell_count: int = 16,
        sense_resistor_mohm: float = 1.0,
    ) -> ConnectionStatus:
        status = self.bms.connect(
            bus=bus,
            address=address,
            crc_enabled=crc_enabled,
            cell_count=cell_count,
            sense_resistor_mohm=sense_resistor_mohm,
            simulate=self._simulation_mode,
        )
        self.events.emit(
            EventSeverity.INFO,
            "DEVICE_CONNECTED",
            f"BQ76952 EVM connected on {status.interface} (sim={status.simulated})",
            source="bms",
        )
        return status

    def connect_all(
        self,
        *,
        charger_kwargs: Optional[Dict[str, Any]] = None,
        load_kwargs: Optional[Dict[str, Any]] = None,
        bms_kwargs: Optional[Dict[str, Any]] = None,
    ) -> ConnectAllResult:
        """Independently attempt connection to all 3 devices and report per-device outcomes."""
        errors: Dict[str, str] = {}
        c_st: Optional[ConnectionStatus] = None
        l_st: Optional[ConnectionStatus] = None
        b_st: Optional[ConnectionStatus] = None

        try:
            c_st = self.connect_charger(**(charger_kwargs or {}))
        except Exception as exc:
            errors["charger"] = str(exc)
            c_st = self.charger.get_connection_status()
            self.events.emit(EventSeverity.WARNING, "CONNECT_FAILED", f"Charger: {exc}", source="charger")

        try:
            l_st = self.connect_load(**(load_kwargs or {}))
        except Exception as exc:
            errors["load"] = str(exc)
            l_st = self.load.get_connection_status()
            self.events.emit(EventSeverity.WARNING, "CONNECT_FAILED", f"Load: {exc}", source="load")

        try:
            b_st = self.connect_bms(**(bms_kwargs or {}))
        except Exception as exc:
            errors["bms"] = str(exc)
            b_st = self.bms.get_connection_status()
            self.events.emit(EventSeverity.WARNING, "CONNECT_FAILED", f"BMS: {exc}", source="bms")

        return ConnectAllResult(
            charger=c_st,
            load=l_st,
            bms=b_st,
            errors=errors,
            step0_ready=self.is_step0_ready(),
        )

    def disconnect_all(self, safe_shutdown: bool = True) -> None:
        for name, adapter in (("charger", self.charger), ("load", self.load), ("bms", self.bms)):
            try:
                adapter.disconnect(safe_shutdown=safe_shutdown)
            except Exception as exc:
                self.events.emit(
                    EventSeverity.WARNING,
                    "DISCONNECT_WARNING",
                    f"{name} disconnect warning: {exc}",
                    source=name,
                )

    def is_step0_ready(self) -> bool:
        statuses = (
            self.charger.get_connection_status(),
            self.load.get_connection_status(),
            self.bms.get_connection_status(),
        )
        all_conn = all(
            s.state in (ConnectionState.CONNECTED, ConnectionState.COMM_WARNING)
            for s in statuses
        )
        if not all_conn:
            return False
        if self._simulation_mode:
            return all(s.simulated for s in statuses)
        return all(not s.simulated for s in statuses)

    def get_all_statuses(self) -> Dict[str, ConnectionStatus]:
        return {
            "charger": self.charger.get_connection_status(),
            "load": self.load.get_connection_status(),
            "bms": self.bms.get_connection_status(),
        }

    def get_identities_dict(self) -> Dict[str, Any]:
        out: Dict[str, Any] = {}
        for key, adapter in (("charger", self.charger), ("load", self.load), ("bms", self.bms)):
            st = adapter.get_connection_status()
            out[key] = {
                "state": st.state.value,
                "interface": st.interface,
                "simulated": st.simulated,
                "identity": st.identity.display_text() if st.identity else None,
            }
        return out

    def run_all_diagnostics(self) -> Dict[str, DeviceDiagnosticsReport]:
        return {
            "charger": self.charger.run_diagnostics(),
            "load": self.load.run_diagnostics(),
            "bms": self.bms.run_diagnostics(),
        }
