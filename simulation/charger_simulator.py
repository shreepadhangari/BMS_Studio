"""Simulated OWON SPE6103 serial port coupled to BatteryPackSimulator."""

from __future__ import annotations

import threading
from collections import deque
from typing import Deque, Optional

from bms_studio.hal.backend_loader import load_charger_backend
from simulation.battery_model import BatteryPackSimulator


class SimulatedOwonSerial:
    """In-memory pyserial.Serial-compatible device speaking OWON SPE6103 SCPI."""

    def __init__(self, battery: BatteryPackSimulator, port: str = "SIM_OWON_CH340") -> None:
        self._battery = battery
        self.port = port
        self.is_open = True
        self._lock = threading.Lock()
        self._rx_lines: Deque[bytes] = deque()

        self.set_voltage: float = 0.0
        self.set_current: float = 0.0
        self.ovp_limit: float = 61.0
        self.ocp_limit: float = 10.1
        self.output_on: bool = False
        self.remote_mode: bool = False
        self.ovp_tripped: bool = False
        self.ocp_tripped: bool = False
        self.otp_tripped: bool = False

    @property
    def in_waiting(self) -> int:
        with self._lock:
            return sum(len(x) for x in self._rx_lines)

    def reset_input_buffer(self) -> None:
        with self._lock:
            self._rx_lines.clear()

    def reset_output_buffer(self) -> None:
        return

    def flush(self) -> None:
        return

    def close(self) -> None:
        with self._lock:
            self.is_open = False
            self.output_on = False
            self._battery.set_charger_state(False, 0.0, 0.0)

    def __enter__(self) -> "SimulatedOwonSerial":
        return self

    def __exit__(self, exc_type, exc_val, exc_tb) -> bool:
        self.close()
        return False

    def write(self, data: bytes) -> int:
        if self._battery.faults.charger_disconnected:
            raise OSError("Simulated charger USB serial disconnected")

        text = data.decode("ascii", errors="replace").strip()
        if not text:
            return len(data)

        with self._lock:
            resp = self._handle_scpi(text)
            if resp is not None:
                self._rx_lines.append((resp + "\n").encode("ascii"))
        return len(data)

    def readline(self, size: int = -1) -> bytes:
        if self._battery.faults.charger_disconnected:
            raise OSError("Simulated charger USB serial disconnected")
        with self._lock:
            if self._rx_lines:
                line = self._rx_lines.popleft()
                return line[:size] if size > 0 else line
            return b""

    def read(self, size: int = 1) -> bytes:
        return self.readline(size)

    def _sync_battery(self) -> None:
        self._battery.set_charger_state(self.output_on, self.set_voltage, self.set_current)

    def _handle_scpi(self, cmd: str) -> Optional[str]:
        upper = cmd.upper()
        if upper == "*IDN?":
            return "OWON,SPE6103,SIM0001,V1.6.0-SIM"
        if upper == "SYST:REM" or upper == "SYSTEM:REMOTE":
            self.remote_mode = True
            return None
        if upper == "SYST:LOC" or upper == "SYSTEM:LOCAL":
            self.remote_mode = False
            return None
        if upper == "OUTP ON":
            self.ovp_tripped = False
            self.ocp_tripped = False
            self.output_on = True
            self._sync_battery()
            return None
        if upper == "OUTP OFF":
            self.output_on = False
            self._sync_battery()
            return None
        if upper == "OUTP?":
            return "ON" if self.output_on else "OFF"
        if upper == "VOLT?":
            return f"{self.set_voltage:.3f}"
        if upper.startswith("VOLT:LIM?"):
            return f"{self.ovp_limit:.3f}"
        if upper.startswith("VOLT:LIM "):
            self.ovp_limit = float(cmd.split(None, 1)[1])
            return None
        if upper.startswith("VOLT "):
            self.set_voltage = float(cmd.split(None, 1)[1])
            self._sync_battery()
            return None
        if upper == "CURR?":
            return f"{self.set_current:.3f}"
        if upper.startswith("CURR:LIM?"):
            return f"{self.ocp_limit:.3f}"
        if upper.startswith("CURR:LIM "):
            self.ocp_limit = float(cmd.split(None, 1)[1])
            return None
        if upper.startswith("CURR "):
            self.set_current = float(cmd.split(None, 1)[1])
            self._sync_battery()
            return None
        if upper in ("MEASURE:ALL:INFO?", "MEAS:ALL:INFO?", "MEASURE:ALL?", "MEAS:ALL?"):
            snap = self._battery.step()
            v_pack = float(snap["stack_voltage_v"])  # type: ignore[arg-type]
            i_pack = float(snap["pack_current_a"])   # type: ignore[arg-type]

            if self.output_on:
                meas_v = min(self.set_voltage, max(v_pack, 0.0)) if self.set_voltage > 0 else v_pack
                meas_i = max(0.0, i_pack) if snap["charger_active"] else 0.0
                if meas_v > self.ovp_limit > 0:
                    self.ovp_tripped = True
                    self.output_on = False
                    self._sync_battery()
                    meas_i = 0.0
                if meas_i > self.ocp_limit > 0:
                    self.ocp_tripped = True
                    self.output_on = False
                    self._sync_battery()
                    meas_i = 0.0
            else:
                meas_v = v_pack
                meas_i = 0.0

            meas_p = meas_v * meas_i
            if self.ovp_tripped or self.ocp_tripped or self.otp_tripped:
                mode_code = "3"
            elif not self.output_on:
                mode_code = "0"
            elif self.set_current > 0 and abs(meas_i - self.set_current) <= 0.02 and meas_v < self.set_voltage - 0.02:
                mode_code = "2"  # CC
            else:
                mode_code = "1"  # CV

            fields = [
                f"{meas_v:.3f}",
                f"{meas_i:.3f}",
                f"{meas_p:.3f}",
                "ON" if self.ovp_tripped else "OFF",
                "ON" if self.ocp_tripped else "OFF",
                "ON" if self.otp_tripped else "OFF",
            ]
            if "INFO" in upper:
                fields.append(mode_code)
            return ",".join(fields)

        return "ERROR"


def create_simulated_charger_psu(
    battery: BatteryPackSimulator,
    port: str = "SIM_OWON_CH340",
):
    """Instantiate real Charge REA `PowerSupply` backed by `SimulatedOwonSerial`."""
    backend = load_charger_backend()
    cfg = backend.ConnectionConfig(
        port=port,
        inter_command_delay=0.0,
        verify_identity=True,
        enter_remote_mode=True,
    )
    psu = backend.PowerSupply(port=port, config=cfg)
    sim_serial = SimulatedOwonSerial(battery=battery, port=port)

    def _open_sim_serial(port_name: str, timeout: float, write_timeout: float):
        if battery.faults.charger_disconnected:
            raise OSError("Simulated charger USB serial disconnected")
        sim_serial.is_open = True
        sim_serial.port = port_name
        return sim_serial

    psu._transport._open_serial = _open_sim_serial  # type: ignore[attr-defined]
    return psu, sim_serial
