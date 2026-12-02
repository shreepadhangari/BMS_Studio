"""Hardware-independent mutual exclusion interlock between Charger and Electronic Load."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Optional

from bms_studio.core.system_snapshot import SystemSnapshot


@dataclass(frozen=True)
class InterlockDecision:
    allowed: bool
    reason: str = ""


class MutualExclusionInterlock:
    """Enforces that Charger output and Electronic Load input are never active simultaneously."""

    def __init__(self, current_decay_threshold_a: float = 0.08) -> None:
        self.current_decay_threshold_a = float(current_decay_threshold_a)

    def can_enable_charger(self, snapshot: SystemSnapshot) -> InterlockDecision:
        if snapshot.charger_connection not in ("Connected", "Communication Warning"):
            return InterlockDecision(False, "Charger is not connected.")
        if snapshot.load_connection not in ("Connected", "Communication Warning"):
            return InterlockDecision(False, "Electronic load state unknown/disconnected; cannot verify load is OFF.")
        if snapshot.load_input_enabled is None:
            return InterlockDecision(False, "Electronic load input state is unknown (treated as unsafe).")
        if snapshot.load_input_enabled:
            return InterlockDecision(False, "Interlock blocked: Electronic load input is currently ON.")
        if snapshot.load_current_a is not None and snapshot.load_current_a > self.current_decay_threshold_a:
            return InterlockDecision(
                False,
                f"Interlock blocked: Load current ({snapshot.load_current_a:.3f} A) has not decayed below {self.current_decay_threshold_a:.3f} A.",
            )
        if snapshot.pack_current_a is not None and snapshot.pack_current_a < -self.current_decay_threshold_a:
            return InterlockDecision(
                False,
                f"Interlock blocked: Residual discharge current ({snapshot.pack_current_a:.3f} A) detected.",
            )
        if snapshot.chg_fet_on is False:
            return InterlockDecision(False, "Interlock blocked: BQ76952 CHG FET is OFF.")
        return InterlockDecision(True, "Load verified OFF and current decayed.")

    def can_enable_load(self, snapshot: SystemSnapshot) -> InterlockDecision:
        if snapshot.load_connection not in ("Connected", "Communication Warning"):
            return InterlockDecision(False, "Electronic load is not connected.")
        if snapshot.charger_connection not in ("Connected", "Communication Warning"):
            return InterlockDecision(False, "Charger state unknown/disconnected; cannot verify charger is OFF.")
        if snapshot.charger_output_enabled is None:
            return InterlockDecision(False, "Charger output state is unknown (treated as unsafe).")
        if snapshot.charger_output_enabled:
            return InterlockDecision(False, "Interlock blocked: Charger output is currently ON.")
        if snapshot.charger_current_a is not None and snapshot.charger_current_a > self.current_decay_threshold_a:
            return InterlockDecision(
                False,
                f"Interlock blocked: Charger current ({snapshot.charger_current_a:.3f} A) has not decayed below {self.current_decay_threshold_a:.3f} A.",
            )
        if snapshot.pack_current_a is not None and snapshot.pack_current_a > self.current_decay_threshold_a:
            return InterlockDecision(
                False,
                f"Interlock blocked: Residual charge current ({snapshot.pack_current_a:.3f} A) detected.",
            )
        if snapshot.dsg_fet_on is False:
            return InterlockDecision(False, "Interlock blocked: BQ76952 DSG FET is OFF.")
        return InterlockDecision(True, "Charger verified OFF and current decayed.")
