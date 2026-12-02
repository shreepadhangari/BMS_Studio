"""Deterministic Test Engine state machine orchestrating charge/discharge/cycle tests."""

from __future__ import annotations

import logging
import threading
import time
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import Enum
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional

from bms_studio.controllers.base_controller import BaseController
from bms_studio.controllers.controller_registry import ControllerRegistry
from bms_studio.core.device_manager import DeviceManager
from bms_studio.core.event_manager import EventManager, EventSeverity
from bms_studio.core.profile_manager import BatteryProfile, ProtectionProfile, TestProfile
from bms_studio.core.system_snapshot import SystemSnapshot
from bms_studio.core.telemetry_manager import TelemetryManager
from bms_studio.safety.limit_validator import validate_cross_device_limits
from bms_studio.safety.safety_shield import ControlAction
from bms_studio.safety.safety_supervisor import SafetySupervisor
from bms_studio.storage.csv_writer import BufferedCSVWriter
from bms_studio.storage.metadata_writer import MetadataWriter
from bms_studio.utilities.paths import ensure_user_directories
from bms_studio.utilities.validation import check_directory_writable

logger = logging.getLogger("bms_studio.test_engine")


class TestState(str, Enum):
    DISCONNECTED = "DISCONNECTED"
    IDLE = "IDLE"
    PRECHECK = "PRECHECK"
    ARMED = "ARMED"
    RUNNING = "RUNNING"
    PAUSING = "PAUSING"
    PAUSED = "PAUSED"
    COMPLETED = "COMPLETED"
    FAULT = "FAULT"
    ESTOP = "ESTOP"


_VALID_TRANSITIONS: Dict[TestState, set[TestState]] = {
    TestState.DISCONNECTED: {TestState.IDLE, TestState.ESTOP, TestState.FAULT},
    TestState.IDLE: {TestState.DISCONNECTED, TestState.PRECHECK, TestState.ESTOP, TestState.FAULT},
    TestState.PRECHECK: {TestState.IDLE, TestState.ARMED, TestState.FAULT, TestState.ESTOP},
    TestState.ARMED: {TestState.RUNNING, TestState.IDLE, TestState.FAULT, TestState.ESTOP},
    TestState.RUNNING: {TestState.PAUSING, TestState.COMPLETED, TestState.FAULT, TestState.ESTOP},
    TestState.PAUSING: {TestState.PAUSED, TestState.FAULT, TestState.ESTOP, TestState.COMPLETED},
    TestState.PAUSED: {TestState.RUNNING, TestState.COMPLETED, TestState.FAULT, TestState.ESTOP},
    TestState.COMPLETED: {TestState.IDLE, TestState.PRECHECK, TestState.DISCONNECTED, TestState.ESTOP},
    TestState.FAULT: {TestState.IDLE, TestState.DISCONNECTED, TestState.ESTOP},
    TestState.ESTOP: {TestState.IDLE, TestState.DISCONNECTED},
}


@dataclass(frozen=True)
class PreTestCheckItem:
    name: str
    passed: bool
    detail: str


@dataclass(frozen=True)
class PreTestChecklistResult:
    ready: bool
    checks: List[PreTestCheckItem]
    blocking_reasons: List[str] = field(default_factory=list)


class TestEngine:
    """Thread-safe deterministic state machine and experiment execution engine."""

    def __init__(
        self,
        device_manager: DeviceManager,
        telemetry_manager: TelemetryManager,
        safety: SafetySupervisor,
        events: EventManager,
        controller_registry: ControllerRegistry,
    ) -> None:
        self._dm = device_manager
        self._tm = telemetry_manager
        self._safety = safety
        self._events = events
        self._controllers = controller_registry

        self._lock = threading.RLock()
        self._state: TestState = TestState.DISCONNECTED
        self._state_callbacks: List[Callable[[TestState], None]] = []

        self._battery: BatteryProfile = BatteryProfile()
        self._protection: ProtectionProfile = ProtectionProfile()
        self._test_profile: TestProfile = TestProfile()

        self._active_mode: str = "IDLE"
        self._active_phase: str = "IDLE"
        self._active_controller: Optional[BaseController] = None
        self._shadow_mode: bool = False
        self._last_ctrl_info: Dict[str, Any] = {}

        self._worker: Optional[threading.Thread] = None
        self._stop_requested = threading.Event()
        self._pause_requested = threading.Event()
        self._resume_event = threading.Event()

        self._csv_writer: Optional[BufferedCSVWriter] = None
        self._meta_writer: Optional[MetadataWriter] = None
        self._current_csv_path: Optional[Path] = None
        self._fault_reason: str = ""

        self._tm.set_test_state_provider(self.get_telemetry_context)
        self._tm.subscribe(self._on_telemetry_snapshot)

    @property
    def state(self) -> TestState:
        with self._lock:
            return self._state

    @property
    def current_csv_path(self) -> Optional[Path]:
        with self._lock:
            return self._current_csv_path

    @property
    def fault_reason(self) -> str:
        with self._lock:
            return self._fault_reason

    def subscribe_state(self, cb: Callable[[TestState], None]) -> None:
        with self._lock:
            if cb not in self._state_callbacks:
                self._state_callbacks.append(cb)

    def _transition(self, target: TestState, reason: str = "") -> None:
        with self._lock:
            if target == self._state:
                return
            allowed = _VALID_TRANSITIONS.get(self._state, set())
            if target not in allowed:
                raise RuntimeError(
                    f"Invalid TestEngine state transition {self._state.value} -> {target.value}"
                )
            prev = self._state
            self._state = target
            cbs = list(self._state_callbacks)
        self._events.emit(
            EventSeverity.INFO if target not in (TestState.FAULT, TestState.ESTOP) else EventSeverity.FAULT,
            "STATE_CHANGE",
            f"TestEngine {prev.value} -> {target.value}" + (f" ({reason})" if reason else ""),
            source="test_engine",
        )
        for cb in cbs:
            try:
                cb(target)
            except Exception:
                pass

    def sync_connection_state(self) -> None:
        """Update DISCONNECTED <-> IDLE cleanly when connections change while not running."""
        with self._lock:
            if self._state in (TestState.RUNNING, TestState.PAUSED, TestState.PAUSING, TestState.ARMED, TestState.PRECHECK):
                return
            if self._state in (TestState.FAULT, TestState.ESTOP):
                return
            if self._dm.is_step0_ready() and self._state == TestState.DISCONNECTED:
                self._transition(TestState.IDLE, "All required instruments connected")
            elif not self._dm.is_step0_ready() and self._state in (TestState.IDLE, TestState.COMPLETED):
                self._transition(TestState.DISCONNECTED, "Instruments disconnected")

    def set_configurations(
        self,
        battery: BatteryProfile,
        protection: ProtectionProfile,
        test_profile: TestProfile,
    ) -> None:
        with self._lock:
            self._battery = battery
            self._protection = protection
            self._test_profile = test_profile
            self._safety.set_profiles(battery, protection)

    def get_telemetry_context(self) -> dict:
        with self._lock:
            ctx = {
                "test_state": self._state.value,
                "operating_mode": self._active_mode,
                "active_phase": self._active_phase,
            }
            ctx.update(self._last_ctrl_info)
            return ctx

    def evaluate_pretest_checklist(
        self,
        battery: Optional[BatteryProfile] = None,
        protection: Optional[ProtectionProfile] = None,
        test_profile: Optional[TestProfile] = None,
    ) -> PreTestChecklistResult:
        """Evaluate all 12 mandatory readiness checks before enabling Start."""
        bat = battery or self._battery
        prot = protection or self._protection
        tp = test_profile or self._test_profile

        checks: List[PreTestCheckItem] = []
        snap = self._tm.get_latest()

        # 1. Devices connected
        step0_ok = self._dm.is_step0_ready()
        checks.append(
            PreTestCheckItem(
                "Devices Connected",
                step0_ok,
                "Charger, Electronic Load, and BQ76952 connected" if step0_ok else "One or more instruments disconnected",
            )
        )

        # 2. Battery configuration valid
        bat_ok = (
            3 <= bat.series_cells <= 16
            and bat.min_cell_voltage_v < bat.nominal_cell_voltage_v < bat.max_cell_voltage_v
            and bat.nominal_capacity_ah > 0
            and bat.max_charge_current_a > 0
            and bat.max_discharge_current_a > 0
        )
        checks.append(
            PreTestCheckItem(
                "Battery Configuration Valid",
                bat_ok,
                f"{bat.series_cells}S {bat.chemistry}, {bat.nominal_capacity_ah:.2f} Ah"
                if bat_ok
                else "Invalid series count, cell voltage bounds, or capacity",
            )
        )

        # 3. Cross-device protection validation
        coord = validate_cross_device_limits(bat, prot)
        checks.append(
            PreTestCheckItem(
                "Cross-Device Protection Coordination",
                coord.can_start_test,
                coord.summary,
            )
        )

        # 4. BQ76952 communication healthy
        bms_healthy = (
            snap.bms_connection in ("Connected", "Communication Warning")
            and snap.stack_voltage_v is not None
        )
        checks.append(
            PreTestCheckItem(
                "BQ76952 Telemetry Healthy",
                bms_healthy,
                f"Stack={snap.stack_voltage_v:.3f} V" if bms_healthy and snap.stack_voltage_v is not None else "No live BMS telemetry",
            )
        )

        # 5. No active protection / PF fault
        no_faults = not snap.bms_safety_faults and not snap.bms_pf_faults and not snap.charger_fault_active and not snap.load_fault_active
        checks.append(
            PreTestCheckItem(
                "No Active Critical Faults",
                no_faults,
                "Clear" if no_faults else f"Faults: {', '.join(snap.active_alarms)}",
            )
        )

        # 6. Cell voltages plausible
        cells_ok = (
            snap.min_cell_voltage_v is not None
            and snap.max_cell_voltage_v is not None
            and 0.5 <= snap.min_cell_voltage_v <= snap.max_cell_voltage_v <= 5.0
        )
        checks.append(
            PreTestCheckItem(
                "Cell Voltages Plausible",
                cells_ok,
                f"Min={snap.min_cell_voltage_v:.3f} V, Max={snap.max_cell_voltage_v:.3f} V"
                if cells_ok and snap.min_cell_voltage_v is not None
                else "Cell voltage missing or implausible",
            )
        )

        # 7. Temperatures valid
        temps_ok = (
            snap.max_temp_c is not None
            and prot.software.min_temp_c <= snap.max_temp_c <= prot.software.max_temp_c
        )
        checks.append(
            PreTestCheckItem(
                "Temperatures Within Safe Bounds",
                temps_ok,
                f"Max={snap.max_temp_c:.1f} °C" if temps_ok and snap.max_temp_c is not None else "Temperature invalid or out of range",
            )
        )

        # 8. Appropriate FET states
        mode = tp.operation_mode
        needs_chg = "CHARGE" in mode or "CYCLE" in mode
        needs_dsg = "DISCHARGE" in mode or "CYCLE" in mode
        fet_ok = True
        fet_msg = f"CHG={'ON' if snap.chg_fet_on else 'OFF'}, DSG={'ON' if snap.dsg_fet_on else 'OFF'}"
        if needs_chg and snap.chg_fet_on is not True:
            fet_ok = False
            fet_msg += " (CHG FET required ON)"
        if needs_dsg and snap.dsg_fet_on is not True:
            fet_ok = False
            fet_msg += " (DSG FET required ON)"
        checks.append(PreTestCheckItem("BMS FET States Appropriate", fet_ok, fet_msg))

        # 9. Charger & Load quiescent
        quiescent_ok = (snap.charger_output_enabled is False) and (snap.load_input_enabled is False)
        checks.append(
            PreTestCheckItem(
                "Charger & Load Initially Disabled",
                quiescent_ok,
                "Both OFF" if quiescent_ok else "Charger or Load still energized / unknown",
            )
        )

        # 10. Test setpoints valid
        sp_ok = tp.sampling_interval_s >= 0.2 and tp.max_duration_s > 0
        if needs_chg and tp.target_voltage_v > min(bat.max_pack_voltage_v, 60.0):
            sp_ok = False
        if "DISCHARGE" in mode and tp.cutoff_voltage_v < bat.min_pack_voltage_v:
            sp_ok = False
        checks.append(
            PreTestCheckItem(
                "Test Setpoints Valid",
                sp_ok,
                f"Mode={tp.operation_mode}, V_chg={tp.target_voltage_v:.2f} V, I={tp.target_current_a:.2f} A"
                if sp_ok
                else "Test setpoint outside battery/instrument limits",
            )
        )

        # 11. Output directory writable & disk space OK
        out_dir = Path(tp.output_dir) if tp.output_dir else ensure_user_directories()["tests_dir"]
        dir_ok, dir_msg = check_directory_writable(out_dir)
        checks.append(PreTestCheckItem("Output Directory & Disk Space", dir_ok, dir_msg))

        # 12. Safety interlocks & E-STOP unlatched
        estop_clear = not self._safety.estop.is_latched
        checks.append(
            PreTestCheckItem(
                "Safety Interlocks & E-STOP Operational",
                estop_clear,
                "E-STOP clear, mutual exclusion armed" if estop_clear else "E-STOP LATCHED (clear required)",
            )
        )

        blocking = [f"{c.name}: {c.detail}" for c in checks if not c.passed]
        return PreTestChecklistResult(
            ready=len(blocking) == 0,
            checks=checks,
            blocking_reasons=blocking,
        )

    def start_test(
        self,
        battery: Optional[BatteryProfile] = None,
        protection: Optional[ProtectionProfile] = None,
        test_profile: Optional[TestProfile] = None,
    ) -> Path:
        """Validate pre-checks, initialize logger, and start deterministic execution thread."""
        with self._lock:
            self.sync_connection_state()
            if self._state in (TestState.RUNNING, TestState.PAUSED, TestState.PAUSING):
                raise RuntimeError("A test is already in progress.")
            if self._safety.estop.is_latched or self._state == TestState.ESTOP:
                raise RuntimeError("Cannot start test while E-STOP is latched.")
            if self._state == TestState.FAULT:
                raise RuntimeError("Clear active FAULT state before starting a new test.")

            if battery is not None:
                self._battery = battery
            if protection is not None:
                self._protection = protection
            if test_profile is not None:
                self._test_profile = test_profile
            self._safety.set_profiles(self._battery, self._protection)

            if self._state == TestState.DISCONNECTED:
                checklist = self.evaluate_pretest_checklist()
                raise ValueError(
                    "Pre-test checks failed:\n  - " + "\n  - ".join(checklist.blocking_reasons)
                )

            self._transition(TestState.PRECHECK, "Running pre-test readiness checklist")
            checklist = self.evaluate_pretest_checklist()
            if not checklist.ready:
                self._transition(TestState.IDLE, "Pre-test check blocked start")
                raise ValueError("Pre-test checks failed:\n  - " + "\n  - ".join(checklist.blocking_reasons))

            # Prepare output CSV & companion metadata
            out_dir = (
                Path(self._test_profile.output_dir)
                if self._test_profile.output_dir
                else ensure_user_directories()["tests_dir"]
            )
            stamp = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")
            safe_name = "".join(
                ch if ch.isalnum() or ch in ("-", "_") else "_" for ch in self._test_profile.name
            )
            csv_path = out_dir / f"bms_test_{safe_name}_{stamp}.csv"
            meta_path = csv_path.with_suffix(".meta.json")

            self._csv_writer = BufferedCSVWriter(
                csv_path,
                on_error=self._on_csv_logging_error,
            )
            self._csv_writer.open()
            self._safety.report_logging_health(True)

            self._meta_writer = MetadataWriter(meta_path)
            self._meta_writer.initialize(
                test_id=str(uuid.uuid4()),
                test_name=self._test_profile.name,
                csv_filename=csv_path.name,
                battery_profile=self._battery,
                protection_profile=self._protection,
                test_profile=self._test_profile,
                device_identities=self._dm.get_identities_dict(),
                active_estimators=self._test_profile.enabled_estimators,
                simulation_mode=self._dm.simulation_mode,
            )
            self._current_csv_path = csv_path

            # Configure telemetry & estimators
            self._tm.set_sampling_interval(self._test_profile.sampling_interval_s)
            self._tm.configure_estimators(self._test_profile.enabled_estimators, self._battery)
            self._tm.reset_test_accumulators(self._battery)
            self._safety.shield.reset()

            self._stop_requested.clear()
            self._pause_requested.clear()
            self._resume_event.set()
            self._fault_reason = ""
            self._shadow_mode = bool(self._test_profile.shadow_mode)

            self._transition(TestState.ARMED, f"Test armed ({self._test_profile.operation_mode})")
            self._transition(TestState.RUNNING, f"Started test {csv_path.name}")

            self._worker = threading.Thread(
                target=self._run_test_loop,
                name="BMS-Test-Engine",
                daemon=True,
            )
            self._worker.start()
            return csv_path

    def pause_test(self) -> None:
        with self._lock:
            if self._state != TestState.RUNNING:
                return
            self._transition(TestState.PAUSING, "Operator requested pause")
            self._pause_requested.set()
            self._resume_event.clear()

    def resume_test(self) -> None:
        with self._lock:
            if self._state != TestState.PAUSED:
                return
            self._pause_requested.clear()
            self._transition(TestState.RUNNING, "Operator resumed test")
            self._resume_event.set()

    def stop_test(self) -> None:
        with self._lock:
            if self._state not in (TestState.RUNNING, TestState.PAUSING, TestState.PAUSED):
                return
            self._stop_requested.set()
            self._resume_event.set()
        if self._worker is not None and self._worker.is_alive():
            self._worker.join(timeout=5.0)

    def emergency_stop(self, reason: str = "Operator E-STOP pressed") -> None:
        self._stop_requested.set()
        self._resume_event.set()
        snap = self._tm.get_latest()
        self._safety.trigger_estop(
            reason,
            charger_adapter=self._dm.charger,
            load_adapter=self._dm.load,
            bms_adapter=self._dm.bms,
            last_snapshot=snap,
        )
        with self._lock:
            self._fault_reason = reason
            self._active_mode = "ESTOP"
            self._active_phase = "ESTOP"
            if self._state != TestState.ESTOP:
                self._transition(TestState.ESTOP, reason)
        self._finalize_logging("ESTOP", notes=reason)

    def reset_from_fault_or_estop(self, operator_note: str = "") -> None:
        with self._lock:
            if self._state == TestState.ESTOP or self._safety.estop.is_latched:
                self._safety.estop.clear_latch(operator_note or "Operator acknowledged E-STOP")
            if self._state in (TestState.FAULT, TestState.ESTOP, TestState.COMPLETED):
                self._fault_reason = ""
                self._active_mode = "IDLE"
                self._active_phase = "IDLE"
                self._last_ctrl_info = {}
                target = TestState.IDLE if self._dm.is_step0_ready() else TestState.DISCONNECTED
                self._transition(target, "Operator cleared state")

    def _on_csv_logging_error(self, msg: str) -> None:
        self._safety.report_logging_health(False, msg)

    def _on_telemetry_snapshot(self, snap: SystemSnapshot) -> None:
        # Watchdog evaluation happens directly on telemetry thread, independent of GUI
        with self._lock:
            running = self._state in (TestState.RUNNING, TestState.PAUSING, TestState.PAUSED)
            writer = self._csv_writer

        if writer is not None and writer.is_open and self._state in (TestState.RUNNING, TestState.PAUSED):
            try:
                writer.enqueue(snap)
            except Exception as exc:
                self._safety.report_logging_health(False, str(exc))

        eval_res = self._safety.evaluate_snapshot(snap, test_running=running)
        if eval_res.require_estop:
            reason = "; ".join(eval_res.fault_reasons)
            self._trigger_fault_shutdown(reason, snap)

    def _trigger_fault_shutdown(self, reason: str, snap: Optional[SystemSnapshot] = None) -> None:
        with self._lock:
            if self._state in (TestState.FAULT, TestState.ESTOP):
                return
            self._fault_reason = reason
            self._stop_requested.set()
            self._resume_event.set()

        self._events.emit(EventSeverity.FAULT, "TEST_FAULT", reason, source="test_engine")
        self._safe_deenergize_all()
        with self._lock:
            if self._state not in (TestState.FAULT, TestState.ESTOP):
                self._transition(TestState.FAULT, reason)
        self._finalize_logging("FAULT", notes=reason)

    def _safe_deenergize_all(self) -> None:
        """Best-effort shutdown of both charger and electronic load with state verification."""
        if self._dm.charger.is_connected:
            try:
                self._dm.charger.disable_output()
            except Exception as exc:
                self._events.emit(
                    EventSeverity.WARNING,
                    "DEENERGIZE_FAIL",
                    f"Charger disable error: {exc} (physical output state unverified)",
                    source="test_engine",
                )
        if self._dm.load.is_connected:
            try:
                self._dm.load.disable_input()
            except Exception as exc:
                self._events.emit(
                    EventSeverity.WARNING,
                    "DEENERGIZE_FAIL",
                    f"Load disable error: {exc} (physical input state unverified)",
                    source="test_engine",
                )

    def _wait_current_decay(self, timeout_s: float = 3.0) -> None:
        deadline = time.monotonic() + timeout_s
        while time.monotonic() < deadline and not self._stop_requested.is_set():
            snap = self._tm.poll_once()
            cur = abs(snap.pack_current_a or 0.0)
            if cur <= 0.08:
                return
            time.sleep(0.15)

    def _finalize_logging(self, status: str, notes: str = "") -> None:
        self._tm.clear_test_timer()
        with self._lock:
            writer = self._csv_writer
            meta = self._meta_writer
            self._csv_writer = None
            self._meta_writer = None

        row_count = 0
        if writer is not None:
            try:
                writer.close()
                row_count = writer.row_count
            except Exception as exc:
                self._events.emit(EventSeverity.FAULT, "LOGGING_CLOSE_ERR", str(exc))
        if meta is not None:
            try:
                meta.finalize(
                    status=status,
                    row_count=row_count,
                    events=self._events.get_events(),
                    notes=notes,
                )
            except Exception as exc:
                self._events.emit(EventSeverity.FAULT, "META_CLOSE_ERR", str(exc))

    def _run_test_loop(self) -> None:
        tp = self._test_profile
        mode = tp.operation_mode
        final_status = "COMPLETED"
        final_notes = "Test completed successfully."

        try:
            self._safe_deenergize_all()
            self._wait_current_decay(timeout_s=2.0)

            cycles = max(1, int(tp.cycle_count)) if mode == "CYCLE_TEST" else 1
            for cycle_idx in range(1, cycles + 1):
                if self._stop_requested.is_set():
                    break

                if mode in ("CC_CHARGE", "CCCV_CHARGE", "MULTI_STAGE_CHARGE", "RL_CHARGE"):
                    ctrl_name = tp.controller_name
                    if mode == "CC_CHARGE" and ctrl_name == "cccv_charger":
                        ctrl_name = "cc_charger"
                    elif mode == "MULTI_STAGE_CHARGE":
                        ctrl_name = "multistage_charger"
                    self._execute_charge_phase(ctrl_name, phase_label=f"CHARGE_{cycle_idx}")

                elif mode in ("CC_DISCHARGE", "CV_DISCHARGE", "CP_DISCHARGE"):
                    ctrl_name = {
                        "CC_DISCHARGE": "cc_discharge",
                        "CV_DISCHARGE": "cv_discharge",
                        "CP_DISCHARGE": "cp_discharge",
                    }[mode]
                    self._execute_discharge_phase(ctrl_name, phase_label=f"DISCHARGE_{cycle_idx}")

                elif mode in ("CHARGE_REST_DISCHARGE", "CHARGE_REST_DISCHARGE_REST", "CYCLE_TEST"):
                    chg_ctrl = tp.controller_name if "discharge" not in tp.controller_name else "cccv_charger"
                    self._execute_charge_phase(chg_ctrl, phase_label=f"CYCLE_{cycle_idx}_CHARGE")
                    if self._stop_requested.is_set() or self._state in (TestState.FAULT, TestState.ESTOP):
                        break
                    self._execute_rest_phase(tp.rest_duration_s, phase_label=f"CYCLE_{cycle_idx}_REST1")
                    if self._stop_requested.is_set() or self._state in (TestState.FAULT, TestState.ESTOP):
                        break
                    self._execute_discharge_phase("cc_discharge", phase_label=f"CYCLE_{cycle_idx}_DISCHARGE")
                    if self._stop_requested.is_set() or self._state in (TestState.FAULT, TestState.ESTOP):
                        break
                    if mode in ("CHARGE_REST_DISCHARGE_REST", "CYCLE_TEST"):
                        self._execute_rest_phase(tp.rest_duration_s, phase_label=f"CYCLE_{cycle_idx}_REST2")
                else:
                    raise ValueError(f"Unsupported test operation mode: {mode}")

            if self._stop_requested.is_set() and self._state not in (TestState.FAULT, TestState.ESTOP):
                final_status = "ABORTED"
                final_notes = "Stopped by operator."
        except Exception as exc:
            logger.exception("Test engine runtime failure")
            final_status = "FAULT"
            final_notes = str(exc)
            self._trigger_fault_shutdown(str(exc))
            return
        finally:
            self._safe_deenergize_all()
            self._wait_current_decay(timeout_s=2.0)

        completed_cleanly = False
        with self._lock:
            if self._state not in (TestState.FAULT, TestState.ESTOP):
                self._active_mode = "IDLE"
                self._active_phase = "COMPLETED"
                self._last_ctrl_info = {}
                self._transition(TestState.COMPLETED, final_notes)
                completed_cleanly = True
        if completed_cleanly:
            self._finalize_logging(final_status, notes=final_notes)

    def _handle_pause_if_requested(self) -> None:
        if not self._pause_requested.is_set():
            return
        self._safe_deenergize_all()
        with self._lock:
            if self._state == TestState.PAUSING:
                self._active_phase = "PAUSED"
                self._transition(TestState.PAUSED, "Equipment transitioned to safe idle")
        self._resume_event.wait()

    def _execute_rest_phase(self, duration_s: float, phase_label: str) -> None:
        self._safe_deenergize_all()
        self._wait_current_decay(timeout_s=2.0)
        with self._lock:
            self._active_mode = "REST"
            self._active_phase = phase_label
            self._last_ctrl_info = {"controller_name": "rest_timer", "requested_mode": "REST"}

        end_mono = time.monotonic() + max(0.0, duration_s)
        while time.monotonic() < end_mono and not self._stop_requested.is_set():
            self._handle_pause_if_requested()
            if self._state in (TestState.FAULT, TestState.ESTOP):
                return
            self._safety.record_engine_heartbeat()
            time.sleep(min(0.25, self._tm.sampling_interval_s))

    def _execute_charge_phase(self, controller_name: str, phase_label: str) -> None:
        ctrl = self._controllers.create(controller_name)
        ctrl.reset(
            {
                "target_voltage_v": self._test_profile.target_voltage_v,
                "target_current_a": self._test_profile.target_current_a,
                "termination_current_a": self._test_profile.termination_current_a,
                "max_cell_cutoff_v": self._test_profile.max_cell_cutoff_v,
                "max_duration_s": self._test_profile.max_duration_s,
                "multi_stage_steps": self._test_profile.multi_stage_steps,
            }
        )
        self._active_controller = ctrl

        # Step 1: Verify load is disabled and mutual exclusion allows charging
        if self._dm.load.is_connected:
            self._dm.load.disable_input()
        snap = self._tm.poll_once()
        interlock = self._safety.check_enable_charger(snap)
        if not interlock.allowed:
            raise RuntimeError(interlock.reason)

        # Configure charger protection limits & initial safe setpoint
        self._dm.charger.set_ovp_limit(self._protection.charger.ovp_limit_v)
        self._dm.charger.set_ocp_limit(self._protection.charger.ocp_limit_a)
        init_act = self._controllers.execute_with_timeout(ctrl, snap)
        init_shield = self._safety.filter_action(init_act, snap)
        if not init_shield.allowed:
            raise RuntimeError(f"SafetyShield rejected initial charge action: {init_shield.rejection_reason}")

        v_init = float(init_shield.safe_action.voltage_v or self._test_profile.target_voltage_v)
        i_init = float(init_shield.safe_action.current_a or self._test_profile.target_current_a)
        self._dm.charger.configure_output(v_init, i_init)

        if not self._shadow_mode:
            self._dm.charger.enable_output()

        last_v, last_i = v_init, i_init
        last_phase = ""
        try:
            while not self._stop_requested.is_set():
                self._handle_pause_if_requested()
                if self._state in (TestState.FAULT, TestState.ESTOP):
                    break
                self._safety.record_engine_heartbeat()

                snap = self._tm.get_latest()
                # Re-ensure charger output active if resumed from pause
                if not self._shadow_mode and snap.charger_output_enabled is False:
                    interlock = self._safety.check_enable_charger(snap)
                    if not interlock.allowed:
                        raise RuntimeError(interlock.reason)
                    self._dm.charger.enable_output()

                req_act = self._controllers.execute_with_timeout(ctrl, snap)
                shield_res = self._safety.filter_action(req_act, snap)
                safe_act = shield_res.safe_action

                if ctrl.active_phase != last_phase and last_phase:
                    self._events.emit(
                        EventSeverity.INFO,
                        "PHASE_TRANSITION",
                        f"Charging transitioned {last_phase} -> {ctrl.active_phase}",
                        source="test_engine",
                    )
                last_phase = ctrl.active_phase

                with self._lock:
                    self._active_mode = safe_act.mode
                    self._active_phase = f"{phase_label}:{ctrl.active_phase}"
                    self._last_ctrl_info = {
                        "controller_name": ctrl.name,
                        "controller_version": ctrl.version,
                        "requested_mode": req_act.mode,
                        "requested_voltage_v": req_act.voltage_v,
                        "requested_current_a": req_act.current_a,
                        "requested_power_w": req_act.power_w,
                        "applied_voltage_v": safe_act.voltage_v,
                        "applied_current_a": safe_act.current_a,
                        "applied_power_w": safe_act.power_w,
                        "safety_modified": shield_res.modified,
                        "safety_intervention_reason": "; ".join(shield_res.interventions),
                        "controller_exec_time_ms": req_act.exec_time_ms,
                    }

                if not shield_res.allowed:
                    raise RuntimeError(f"SafetyShield rejected charge action: {shield_res.rejection_reason}")
                if safe_act.done or req_act.done:
                    self._events.emit(
                        EventSeverity.INFO,
                        "PHASE_COMPLETED",
                        req_act.reason or "Charging phase finished.",
                        source="test_engine",
                    )
                    break

                if not self._shadow_mode:
                    new_v = float(safe_act.voltage_v or last_v)
                    new_i = float(safe_act.current_a or last_i)
                    if abs(new_v - last_v) > 0.005 or abs(new_i - last_i) > 0.005:
                        self._dm.charger.configure_output(new_v, new_i)
                        last_v, last_i = new_v, new_i

                time.sleep(self._tm.sampling_interval_s)
        finally:
            if self._dm.charger.is_connected:
                self._dm.charger.disable_output()
            self._wait_current_decay(timeout_s=2.0)

    def _execute_discharge_phase(self, controller_name: str, phase_label: str) -> None:
        ctrl = self._controllers.create(controller_name)
        ctrl.reset(
            {
                "target_voltage_v": self._test_profile.target_voltage_v,
                "target_current_a": self._test_profile.target_current_a,
                "target_power_w": self._test_profile.target_power_w,
                "termination_current_a": self._test_profile.termination_current_a,
                "cutoff_voltage_v": self._test_profile.cutoff_voltage_v,
                "min_cell_cutoff_v": self._test_profile.min_cell_cutoff_v,
                "max_duration_s": self._test_profile.max_duration_s,
            }
        )
        self._active_controller = ctrl

        # Step 1: Verify charger is OFF and mutual exclusion permits load
        if self._dm.charger.is_connected:
            self._dm.charger.disable_output()
        snap = self._tm.poll_once()
        interlock = self._safety.check_enable_load(snap)
        if not interlock.allowed:
            raise RuntimeError(interlock.reason)

        # Configure load protections
        self._dm.load.set_ovp_limit(self._protection.load.ovp_limit_v)
        self._dm.load.set_ocp_limit(self._protection.load.ocp_limit_a)
        self._dm.load.set_opp_limit(self._protection.load.opp_limit_w)
        self._dm.load.set_cutoff_limit(self._test_profile.cutoff_voltage_v)
        self._dm.load.set_mos_otp_limit(self._protection.load.mos_otp_c)
        self._dm.load.set_ext_otp_limit(self._protection.load.ext_otp_c)

        init_act = self._controllers.execute_with_timeout(ctrl, snap)
        init_shield = self._safety.filter_action(init_act, snap)
        if not init_shield.allowed:
            raise RuntimeError(f"SafetyShield rejected initial discharge action: {init_shield.rejection_reason}")

        safe_act = init_shield.safe_action
        hw_mode = self._apply_load_setpoint(safe_act)
        if not self._shadow_mode:
            self._dm.load.enable_input()

        last_sp = safe_act.current_a or safe_act.voltage_v or safe_act.power_w or 0.0
        try:
            while not self._stop_requested.is_set():
                self._handle_pause_if_requested()
                if self._state in (TestState.FAULT, TestState.ESTOP):
                    break
                self._safety.record_engine_heartbeat()

                snap = self._tm.get_latest()
                if not self._shadow_mode and snap.load_input_enabled is False:
                    # Could be resumed from pause OR hardware UVP cutoff
                    if snap.stack_voltage_v is not None and snap.stack_voltage_v <= self._test_profile.cutoff_voltage_v + 0.05:
                        self._events.emit(
                            EventSeverity.INFO,
                            "LOAD_UVP_STOP",
                            f"Electronic load hardware UVP stopped discharge at {snap.stack_voltage_v:.3f} V.",
                            source="load",
                        )
                        break
                    interlock = self._safety.check_enable_load(snap)
                    if not interlock.allowed:
                        raise RuntimeError(interlock.reason)
                    self._dm.load.enable_input()

                req_act = self._controllers.execute_with_timeout(ctrl, snap)
                shield_res = self._safety.filter_action(req_act, snap)
                safe_act = shield_res.safe_action

                with self._lock:
                    self._active_mode = safe_act.mode
                    self._active_phase = f"{phase_label}:{ctrl.active_phase}"
                    self._last_ctrl_info = {
                        "controller_name": ctrl.name,
                        "controller_version": ctrl.version,
                        "requested_mode": req_act.mode,
                        "requested_voltage_v": req_act.voltage_v,
                        "requested_current_a": req_act.current_a,
                        "requested_power_w": req_act.power_w,
                        "applied_voltage_v": safe_act.voltage_v,
                        "applied_current_a": safe_act.current_a,
                        "applied_power_w": safe_act.power_w,
                        "safety_modified": shield_res.modified,
                        "safety_intervention_reason": "; ".join(shield_res.interventions),
                        "controller_exec_time_ms": req_act.exec_time_ms,
                    }

                if not shield_res.allowed:
                    raise RuntimeError(f"SafetyShield rejected discharge action: {shield_res.rejection_reason}")
                if safe_act.done or req_act.done:
                    self._events.emit(
                        EventSeverity.INFO,
                        "PHASE_COMPLETED",
                        req_act.reason or "Discharge phase finished.",
                        source="test_engine",
                    )
                    break

                if not self._shadow_mode:
                    cur_sp = float(safe_act.current_a or safe_act.voltage_v or safe_act.power_w or last_sp)
                    if abs(cur_sp - last_sp) > 0.005:
                        if hw_mode == "CC" and safe_act.current_a is not None:
                            self._dm.load.set_current(safe_act.current_a, ensure_mode=False)
                        elif hw_mode == "CV" and safe_act.voltage_v is not None:
                            self._dm.load.set_voltage(safe_act.voltage_v, ensure_mode=False)
                        elif hw_mode == "CP" and safe_act.power_w is not None:
                            self._dm.load.set_power(safe_act.power_w, ensure_mode=False)
                        last_sp = cur_sp

                time.sleep(self._tm.sampling_interval_s)
        finally:
            if self._dm.load.is_connected:
                self._dm.load.disable_input()
            self._wait_current_decay(timeout_s=2.0)

    def _apply_load_setpoint(self, act: ControlAction) -> str:
        if act.mode == "CC_DISCHARGE":
            self._dm.load.set_mode("CC")
            self._dm.load.set_current(float(act.current_a or 0.0), ensure_mode=False)
            return "CC"
        if act.mode == "CV_DISCHARGE":
            self._dm.load.set_mode("CV")
            self._dm.load.set_voltage(float(act.voltage_v or 0.0), ensure_mode=False)
            return "CV"
        if act.mode == "CP_DISCHARGE":
            self._dm.load.set_mode("CP")
            self._dm.load.set_power(float(act.power_w or 0.0), ensure_mode=False)
            return "CP"
        raise ValueError(f"Unsupported discharge action mode: {act.mode}")
