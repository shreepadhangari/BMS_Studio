"""Simulated Atorch DL24P HID transport coupled to BatteryPackSimulator."""

from __future__ import annotations

from typing import Dict, Optional

from bms_studio.hal.backend_loader import load_load_backend
from simulation.battery_model import BatteryPackSimulator


def create_simulated_dl24p_transport(battery: BatteryPackSimulator, device_address: int = 0x01):
    """Build a MockHIDTransport subclass synchronized with BatteryPackSimulator."""
    backend = load_load_backend()
    base_cls = backend.MockHIDTransport
    comm_err_cls = backend.CommunicationError

    class _CoupledMockHIDTransport(base_cls):  # type: ignore[valid-type, misc]
        def __init__(self) -> None:
            super().__init__(
                device_address=device_address,
                source_voltage_v=battery.get_open_circuit_pack_voltage(),
                source_internal_ohm=battery.get_total_internal_resistance(),
            )
            self._battery = battery

        def write_packet(self, packet: bytes) -> int:
            if self._battery.faults.load_disconnected:
                raise comm_err_cls("Simulated Atorch DL24P USB HID disconnected")
            res = super().write_packet(packet)
            self._battery.set_load_state(self.output_enabled, self.mode.name, self.setpoint)
            return res

        def read_packet(self, timeout_s: float = 1.0) -> Optional[bytes]:
            if self._battery.faults.load_disconnected:
                raise comm_err_cls("Simulated Atorch DL24P USB HID disconnected")
            return super().read_packet(timeout_s=timeout_s)

        def step_physics(self, dt_s: Optional[float] = None) -> Dict[str, float]:
            self._battery.set_load_state(self.output_enabled, self.mode.name, self.setpoint)
            snap = self._battery.step(dt_s=dt_s)
            self.source_voltage_v = float(snap["stack_voltage_v"])  # type: ignore[arg-type]
            self.source_internal_ohm = self._battery.get_total_internal_resistance()
            res = super().step_physics(dt_s=dt_s)
            # Propagate simulated firmware UVP/OCP/OPP/OTP back to battery simulator
            if not self.output_enabled:
                self._battery.set_load_state(False, self.mode.name, self.setpoint)
            if snap["load_active"]:
                res["current_a"] = abs(float(snap["pack_current_a"]))  # type: ignore[arg-type]
                res["voltage_v"] = float(snap["stack_voltage_v"])  # type: ignore[arg-type]
                res["power_w"] = res["voltage_v"] * res["current_a"]
            return res

    return _CoupledMockHIDTransport()


class SimulatedDL24PTransport:
    """Factory wrapper preserving a clean class import for simulation package."""

    def __new__(cls, battery: BatteryPackSimulator, device_address: int = 0x01):
        return create_simulated_dl24p_transport(battery, device_address=device_address)
