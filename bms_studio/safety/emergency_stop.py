"""Central latched Emergency Stop (E-STOP) manager."""

from __future__ import annotations

import threading
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any, Dict, Optional

from bms_studio.core.event_manager import EventManager, EventSeverity
from bms_studio.core.system_snapshot import SystemSnapshot


@dataclass(frozen=True)
class EStopRecord:
    latched: bool
    timestamp_utc: Optional[str]
    reason: str
    charger_disabled_verified: Optional[bool]
    load_disabled_verified: Optional[bool]
    bms_action_note: str
    final_snapshot: Optional[SystemSnapshot]


class EmergencyStopManager:
    """Central E-STOP latching controller across all screens and safety paths."""

    def __init__(self, event_manager: EventManager) -> None:
        self._events = event_manager
        self._lock = threading.RLock()
        self._latched: bool = False
        self._timestamp_utc: Optional[str] = None
        self._reason: str = ""
        self._charger_verified: Optional[bool] = None
        self._load_verified: Optional[bool] = None
        self._bms_note: str = ""
        self._final_snapshot: Optional[SystemSnapshot] = None

    @property
    def is_latched(self) -> bool:
        with self._lock:
            return self._latched

    def get_record(self) -> EStopRecord:
        with self._lock:
            return EStopRecord(
                latched=self._latched,
                timestamp_utc=self._timestamp_utc,
                reason=self._reason,
                charger_disabled_verified=self._charger_verified,
                load_disabled_verified=self._load_verified,
                bms_action_note=self._bms_note,
                final_snapshot=self._final_snapshot,
            )

    def trigger(
        self,
        reason: str,
        *,
        charger_adapter: Any = None,
        load_adapter: Any = None,
        bms_adapter: Any = None,
        last_snapshot: Optional[SystemSnapshot] = None,
        open_bms_fets_on_critical_bms_fault: bool = False,
    ) -> EStopRecord:
        """Immediately inhibit actuators, disable charger/load, verify state, and latch E-STOP."""
        with self._lock:
            self._latched = True
            self._timestamp_utc = datetime.now(timezone.utc).isoformat(timespec="seconds")
            self._reason = reason
            self._final_snapshot = last_snapshot

        charger_ok: Optional[bool] = None
        if charger_adapter is not None and charger_adapter.is_connected:
            try:
                charger_adapter.disable_output()
                charger_ok = not charger_adapter.is_output_enabled()
            except Exception as exc:
                charger_ok = False
                self._events.emit(
                    EventSeverity.CRITICAL,
                    "ESTOP",
                    f"Charger output disable/verify during E-STOP failed: {exc}",
                    source="emergency_stop",
                )

        load_ok: Optional[bool] = None
        if load_adapter is not None and load_adapter.is_connected:
            try:
                load_ok = bool(load_adapter.emergency_stop())
            except Exception as exc:
                load_ok = False
                self._events.emit(
                    EventSeverity.CRITICAL,
                    "ESTOP",
                    f"Electronic load E-STOP failed: {exc}",
                    source="emergency_stop",
                )

        # Do NOT unconditionally open BQ76952 FETs unless explicitly warranted by critical fault design
        bms_note = "BQ76952 autonomous IC protections remain active (FETs not unconditionally opened)."
        if open_bms_fets_on_critical_bms_fault and bms_adapter is not None and bms_adapter.is_connected:
            try:
                bms_adapter.all_fets_off()
                bms_note = "BQ76952 ALL_FETS_OFF issued due to critical BMS hardware fault."
            except Exception as exc:
                bms_note = f"Attempted BQ76952 ALL_FETS_OFF failed: {exc}"

        with self._lock:
            self._charger_verified = charger_ok
            self._load_verified = load_ok
            self._bms_note = bms_note

        self._events.emit(
            EventSeverity.CRITICAL,
            "ESTOP",
            f"E-STOP LATCHED: {reason} | charger_off_verified={charger_ok} | load_off_verified={load_ok} | {bms_note}",
            source="emergency_stop",
        )
        return self.get_record()

    def clear_latch(self, operator_note: str) -> Dict[str, Any]:
        """Require explicit operator acknowledgment before allowing test reset."""
        if not operator_note or not operator_note.strip():
            raise ValueError("Operator investigation note is required to clear E-STOP latch.")
        with self._lock:
            prev_reason = self._reason
            self._latched = False
            self._reason = ""
            self._events.emit(
                EventSeverity.SAFETY,
                "ESTOP_CLEARED",
                f"Operator cleared E-STOP latch (prior fault: '{prev_reason}'). Note: {operator_note.strip()}",
                source="emergency_stop",
            )
            return {"cleared": True, "prior_reason": prev_reason}
