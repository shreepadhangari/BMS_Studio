"""Simulation wiring & coupled mock hardware adapter factory."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Optional

from bms_studio.hal.bms_adapter import BQ76952Adapter
from bms_studio.hal.charger_adapter import ChargerAdapter
from bms_studio.hal.load_adapter import ElectronicLoadAdapter
from simulation.battery_model import BatteryModelConfig, BatteryPackSimulator
from simulation.bms_simulator import create_simulated_bq76952_transport
from simulation.charger_simulator import create_simulated_charger_psu
from simulation.load_simulator import create_simulated_dl24p_transport


@dataclass
class SimulationRig:
    """Shared battery pack simulator bound to all three mock instrument adapters."""

    battery: BatteryPackSimulator
    charger_adapter: ChargerAdapter
    load_adapter: ElectronicLoadAdapter
    bms_adapter: BQ76952Adapter

    def reconfigure_battery(self, config: BatteryModelConfig) -> None:
        self.battery.reconfigure(config)


def create_simulation_rig(
    battery_config: Optional[BatteryModelConfig] = None,
    sense_resistor_mohm: float = 1.0,
) -> SimulationRig:
    """Build a coupled SimulationRig where charger, load, and BQ76952 share one pack model."""
    battery = BatteryPackSimulator(battery_config or BatteryModelConfig())

    charger = ChargerAdapter(
        simulated_psu_factory=lambda port="SIM_OWON_CH340": create_simulated_charger_psu(
            battery, port=port
        )
    )
    load = ElectronicLoadAdapter(
        simulated_transport_factory=lambda device_address=0x01: create_simulated_dl24p_transport(
            battery, device_address=device_address
        )
    )
    bms = BQ76952Adapter(
        simulated_transport_factory=lambda address=0x08, crc_enabled=False, sense_resistor_mohm=sense_resistor_mohm: create_simulated_bq76952_transport(
            battery,
            address=address,
            crc_enabled=crc_enabled,
            sense_resistor_mohm=sense_resistor_mohm,
        )
    )
    return SimulationRig(
        battery=battery,
        charger_adapter=charger,
        load_adapter=load,
        bms_adapter=bms,
    )
