"""Simulated BQ76952 I2C transport coupled to BatteryPackSimulator."""

from __future__ import annotations

from typing import Optional

from bms_studio.hal.backend_loader import load_bms_backend
from bms_studio.utilities.units import (
    cuv_cov_raw_to_v,
    occ_ocd_raw_to_amps,
)
from simulation.battery_model import BatteryPackSimulator


def create_simulated_bq76952_transport(
    battery: BatteryPackSimulator,
    address: int = 0x08,
    crc_enabled: bool = False,
    sense_resistor_mohm: float = 1.0,
):
    """Create a MockI2CTransport synchronized dynamically with BatteryPackSimulator."""
    backend = load_bms_backend()
    base_cls = backend.MockI2CTransport
    nack_cls = backend.I2CNackError

    class _CoupledMockI2CTransport(base_cls):  # type: ignore[valid-type, misc]
        def __init__(self) -> None:
            super().__init__(address=address, crc_enabled=crc_enabled)
            self._battery = battery
            self._sense_mohm = sense_resistor_mohm
            # Default Vcell Mode to active cell mask when <16 cells
            if battery.cell_count < 16:
                mask = (1 << battery.cell_count) - 1
                self.data_memory[0x9304] = mask & 0xFF
                self.data_memory[0x9305] = (mask >> 8) & 0xFF
            self.sync_from_battery()

        def _check_protection_physics(self, cell_vs: list[float], pack_i: float, cell_t: float) -> None:
            s = self.state
            cuv_v = cuv_cov_raw_to_v(self.data_memory.get(0x9275, 49))
            cov_v = cuv_cov_raw_to_v(self.data_memory.get(0x9278, 84))
            occ_a = occ_ocd_raw_to_amps(self.data_memory.get(0x9280, 2), self._sense_mohm)
            ocd1_a = occ_ocd_raw_to_amps(self.data_memory.get(0x9282, 4), self._sense_mohm)
            otc_c = float(int.from_bytes(bytes([self.data_memory.get(0x929A, 60)]), "little", signed=True))
            otd_c = float(int.from_bytes(bytes([self.data_memory.get(0x929D, 60)]), "little", signed=True))

            sa = 0
            sb = 0
            if any(v >= cov_v for v in cell_vs):
                sa |= 0x08  # COV
            if any(v <= cuv_v for v in cell_vs):
                sa |= 0x04  # CUV
            if pack_i > occ_a:
                sa |= 0x10  # OCC
            if pack_i < -ocd1_a:
                sa |= 0x20  # OCD1
            if pack_i > 0.05 and cell_t >= otc_c:
                sb |= 0x10  # OTC
            if pack_i < -0.05 and cell_t >= otd_c:
                sb |= 0x20  # OTD

            s.safety_status_a = sa
            s.safety_status_b = sb
            if sa or sb:
                s.battery_status |= 0x0800  # SS bit
            else:
                s.battery_status &= ~0x0800

            # Enforce FET state based on safety faults + host overrides
            self._refresh_fet_status()
            if sa & 0x18 or sb & 0x10:  # COV / OCC / OTC blocks CHG
                s.fet_status &= ~0x01
            if sa & 0x24 or sb & 0x20:  # CUV / OCD1 / OTD blocks DSG
                s.fet_status &= ~0x04
            if self._battery.faults.force_fet_fault:
                s.fet_status &= ~0x05

            self._battery.set_fet_path(
                chg_closed=bool(s.fet_status & 0x01),
                dsg_closed=bool(s.fet_status & 0x04),
            )

        def sync_from_battery(self) -> None:
            snap = self._battery.step()
            cell_vs = list(snap["cell_voltages_v"])  # type: ignore[arg-type]
            pack_i = float(snap["pack_current_a"])   # type: ignore[arg-type]
            cell_t = float(snap["cell_temp_c"])      # type: ignore[arg-type]
            ic_t = float(snap["ic_temp_c"])          # type: ignore[arg-type]

            self._check_protection_physics(cell_vs, pack_i, cell_t)

            # Re-read after potential FET trip updated current
            snap = self._battery.step(dt_s=0.0)
            cell_vs = list(snap["cell_voltages_v"])  # type: ignore[arg-type]
            pack_i = float(snap["pack_current_a"])   # type: ignore[arg-type]

            s = self.state
            for i in range(16):
                if i < len(cell_vs):
                    s.cell_mv[i] = int(round(cell_vs[i] * 1000.0))
                else:
                    s.cell_mv[i] = 0

            stack_10mv = int(round(sum(cell_vs) * 100.0))
            s.pack_pin_10mv = stack_10mv if (s.fet_status & 0x05) else max(0, stack_10mv - 20)
            s.ld_pin_10mv = s.pack_pin_10mv

            cc_ma = int(round(pack_i * 1000.0))
            s.cc2_current_ma = cc_ma
            s.cc1_current_ma = cc_ma
            s.cc3_current_ma = cc_ma

            s.int_temp_0p1k = int(round((ic_t + 273.15) * 10.0))
            s.ts1_temp_0p1k = int(round((cell_t + 273.15) * 10.0))
            s.ts2_temp_0p1k = int(round((cell_t + 273.15) * 10.0))
            s.ts3_temp_0p1k = int(round((cell_t + 273.15) * 10.0))

        def read_register(self, reg: int, length: int, *, idempotent: bool = True) -> bytes:
            if self._battery.faults.bms_comm_failure:
                raise nack_cls("Simulated BQ76952 I2C NACK / bus disconnected", address=self.address, register=reg)
            if reg in (0x14, 0x3A, 0x02, 0x7F, 0x68):
                self.sync_from_battery()
            return super().read_register(reg, length, idempotent=idempotent)

        def write_register(self, reg: int, data: bytes, *, idempotent: bool = False) -> None:
            if self._battery.faults.bms_comm_failure:
                raise nack_cls("Simulated BQ76952 I2C write NACK", address=self.address, register=reg)
            super().write_register(reg, data, idempotent=idempotent)
            if reg == 0x3E:
                self._battery.set_fet_path(
                    chg_closed=bool(self.state.fet_status & 0x01),
                    dsg_closed=bool(self.state.fet_status & 0x04),
                )

    return _CoupledMockI2CTransport()


class SimulatedBQ76952Transport:
    def __new__(
        cls,
        battery: BatteryPackSimulator,
        address: int = 0x08,
        crc_enabled: bool = False,
        sense_resistor_mohm: float = 1.0,
    ):
        return create_simulated_bq76952_transport(
            battery=battery,
            address=address,
            crc_enabled=crc_enabled,
            sense_resistor_mohm=sense_resistor_mohm,
        )
