"""Synchronized background telemetry acquisition building immutable SystemSnapshots."""

from __future__ import annotations

import concurrent.futures
import logging
import threading
import time
from datetime import datetime, timezone
from typing import Callable, List, Optional

from bms_studio.core.device_manager import DeviceManager
from bms_studio.core.profile_manager import BatteryProfile
from bms_studio.core.system_snapshot import SystemSnapshot
from bms_studio.estimators.estimator_registry import EstimatorRegistry, EstimatorRunner
from bms_studio.hal.bms_adapter import BMSTelemetry
from bms_studio.hal.charger_adapter import ChargerTelemetry
from bms_studio.hal.load_adapter import LoadTelemetry

logger = logging.getLogger("bms_studio.telemetry")


class TelemetryManager:
    """Acquires synchronized instrument readings and publishes immutable SystemSnapshots."""

    def __init__(
        self,
        device_manager: DeviceManager,
        estimator_registry: EstimatorRegistry,
        *,
        sampling_interval_s: float = 0.5,
    ) -> None:
        self._dm = device_manager
        self._estimator_runner = EstimatorRunner(estimator_registry)
        self._interval_s = max(0.2, float(sampling_interval_s))

        self._lock = threading.RLock()
        self._est_lock = threading.Lock()
        self._stop_event = threading.Event()
        self._thread: Optional[threading.Thread] = None
        self._latest: SystemSnapshot = SystemSnapshot.empty()
        self._subscribers: List[Callable[[SystemSnapshot], None]] = []

        self._sequence: int = 0
        self._battery_profile: BatteryProfile = BatteryProfile()
        self._test_state_provider: Optional[Callable[[], dict]] = None

        self._test_start_mono: Optional[float] = None
        self._accum_ah: float = 0.0
        self._accum_wh: float = 0.0
        self._last_integ_mono: Optional[float] = None

        self._last_bms_mono: Optional[float] = None
        self._last_chg_mono: Optional[float] = None
        self._last_load_mono: Optional[float] = None

    @property
    def sampling_interval_s(self) -> float:
        with self._lock:
            return self._interval_s

    def set_sampling_interval(self, interval_s: float) -> None:
        with self._lock:
            self._interval_s = max(0.2, min(10.0, float(interval_s)))

    def set_test_state_provider(self, provider: Callable[[], dict]) -> None:
        with self._lock:
            self._test_state_provider = provider

    def configure_estimators(
        self,
        enabled_names: List[str],
        battery_profile: BatteryProfile,
    ) -> None:
        with self._lock:
            self._battery_profile = battery_profile
            latest = self._latest
        with self._est_lock:
            self._estimator_runner.configure(enabled_names, battery_profile, latest)

    def reset_test_accumulators(self, battery_profile: Optional[BatteryProfile] = None) -> None:
        with self._lock:
            if battery_profile is not None:
                self._battery_profile = battery_profile
            self._test_start_mono = time.monotonic()
            self._accum_ah = 0.0
            self._accum_wh = 0.0
            self._last_integ_mono = None

    def clear_test_timer(self) -> None:
        with self._lock:
            self._test_start_mono = None
            self._last_integ_mono = None

    def subscribe(self, callback: Callable[[SystemSnapshot], None]) -> None:
        with self._lock:
            if callback not in self._subscribers:
                self._subscribers.append(callback)

    def unsubscribe(self, callback: Callable[[SystemSnapshot], None]) -> None:
        with self._lock:
            if callback in self._subscribers:
                self._subscribers.remove(callback)

    def get_latest(self) -> SystemSnapshot:
        with self._lock:
            return self._latest

    @property
    def is_running(self) -> bool:
        return self._thread is not None and self._thread.is_alive()

    def start(self) -> None:
        with self._lock:
            if self.is_running:
                return
            self._stop_event.clear()
            self._thread = threading.Thread(
                target=self._poll_loop,
                name="BMS-Telemetry-Poller",
                daemon=True,
            )
            self._thread.start()

    def stop(self, timeout_s: float = 3.0) -> None:
        self._stop_event.set()
        if self._thread is not None and self._thread.is_alive():
            self._thread.join(timeout=timeout_s)
        self._thread = None

    def poll_once(self) -> SystemSnapshot:
        """Poll all three independent buses concurrently and synthesize a SystemSnapshot."""
        now_dt = datetime.now(timezone.utc)
        now_utc = now_dt.timestamp()
        now_mono = time.monotonic()

        with concurrent.futures.ThreadPoolExecutor(max_workers=3) as pool:
            f_bms = pool.submit(self._dm.bms.poll_telemetry, True, True)
            f_chg = pool.submit(self._dm.charger.poll_telemetry, False, False)
            f_ld = pool.submit(self._dm.load.poll_telemetry, True)
            bms_t: BMSTelemetry = f_bms.result()
            chg_t: ChargerTelemetry = f_chg.result()
            ld_t: LoadTelemetry = f_ld.result()

        statuses = self._dm.get_all_statuses()
        if bms_t.connected:
            self._last_bms_mono = bms_t.monotonic_s
        if chg_t.connected:
            self._last_chg_mono = chg_t.monotonic_s
        if ld_t.connected:
            self._last_load_mono = ld_t.monotonic_s

        bms_age = (now_mono - self._last_bms_mono) if self._last_bms_mono is not None else None
        chg_age = (now_mono - self._last_chg_mono) if self._last_chg_mono is not None else None
        ld_age = (now_mono - self._last_load_mono) if self._last_load_mono is not None else None

        provider = self._test_state_provider
        ctx = provider() if provider is not None else {}
        step0_ready = self._dm.is_step0_ready()

        with self._lock:
            self._sequence += 1
            seq = self._sequence
            test_state = ctx.get("test_state", "IDLE" if step0_ready else "DISCONNECTED")
            op_mode = ctx.get("operating_mode", "NONE")
            active_phase = ctx.get("active_phase", "IDLE")

            elapsed_test = (
                max(0.0, now_mono - self._test_start_mono)
                if self._test_start_mono is not None
                else 0.0
            )
            if (
                self._test_start_mono is not None
                and test_state == "RUNNING"
                and bms_t.current_a is not None
                and bms_t.stack_voltage_v is not None
            ):
                if self._last_integ_mono is not None:
                    dt_h = max(0.0, (now_mono - self._last_integ_mono) / 3600.0)
                    self._accum_ah += bms_t.current_a * dt_h
                    p_w = bms_t.derived_power_w or (bms_t.stack_voltage_v * bms_t.current_a)
                    self._accum_wh += p_w * dt_h
                self._last_integ_mono = now_mono
            elif test_state != "RUNNING":
                self._last_integ_mono = None
            accum_ah = self._accum_ah
            accum_wh = self._accum_wh

        alarms: List[str] = []
        warnings: List[str] = []
        if bms_t.safety_faults:
            alarms.extend(f"BMS:{x}" for x in bms_t.safety_faults)
        if bms_t.pf_faults:
            alarms.extend(f"BMS_PF:{x}" for x in bms_t.pf_faults)
        if chg_t.fault_active:
            alarms.append(f"CHARGER:{chg_t.fault_summary}")
        if ld_t.protection_tripped:
            alarms.append(f"LOAD:{ld_t.protection_reason}")
        if bms_t.safety_alerts:
            warnings.extend(f"BMS_ALERT:{x}" for x in bms_t.safety_alerts)

        # Construct base snapshot before running estimators
        base_snap = SystemSnapshot(
            timestamp_utc=now_utc,
            timestamp_iso=now_dt.isoformat(timespec="milliseconds"),
            monotonic_s=now_mono,
            elapsed_test_s=round(elapsed_test, 3),
            sequence=seq,
            test_state=test_state,
            operating_mode=op_mode,
            active_phase=active_phase,
            charger_connection=statuses["charger"].state.value,
            load_connection=statuses["load"].state.value,
            bms_connection=statuses["bms"].state.value,
            simulation_mode=self._dm.simulation_mode,
            cell_voltages_v=tuple(bms_t.cell_voltages_v),
            active_cell_indices=tuple(bms_t.active_cell_indices),
            stack_voltage_v=bms_t.stack_voltage_v,
            pack_voltage_v=bms_t.pack_pin_voltage_v,
            ld_voltage_v=bms_t.ld_pin_voltage_v,
            pack_current_a=bms_t.current_a,
            pack_power_w=bms_t.derived_power_w,
            internal_temp_c=bms_t.internal_temp_c,
            thermistor_temps_c=dict(bms_t.thermistor_temps_c),
            min_cell_voltage_v=bms_t.min_cell_voltage_v,
            max_cell_voltage_v=bms_t.max_cell_voltage_v,
            avg_cell_voltage_v=bms_t.avg_cell_voltage_v,
            cell_delta_v=bms_t.cell_delta_v,
            max_temp_c=bms_t.max_temp_c,
            fet_en=bms_t.fet_en,
            chg_fet_on=bms_t.chg_fet_on,
            dsg_fet_on=bms_t.dsg_fet_on,
            pchg_fet_on=bms_t.pchg_fet_on,
            pdsg_fet_on=bms_t.pdsg_fet_on,
            balancing_mask=bms_t.balancing_active_mask,
            balancing_cells=tuple(bms_t.balancing_active_cells),
            bms_safety_alerts=tuple(bms_t.safety_alerts),
            bms_safety_faults=tuple(bms_t.safety_faults),
            bms_pf_alerts=tuple(bms_t.pf_alerts),
            bms_pf_faults=tuple(bms_t.pf_faults),
            bms_alarm_flags=tuple(bms_t.alarm_flags),
            bms_alarm_hex=bms_t.alarm_status_hex,
            bms_mode=bms_t.operating_mode,
            bms_security_state=bms_t.security_state,
            charger_output_enabled=chg_t.output_enabled,
            charger_voltage_v=chg_t.measured_voltage_v,
            charger_current_a=chg_t.measured_current_a,
            charger_power_w=chg_t.measured_power_w,
            charger_set_voltage_v=chg_t.set_voltage_v,
            charger_set_current_a=chg_t.set_current_a,
            charger_ovp_v=chg_t.ovp_limit_v,
            charger_ocp_a=chg_t.ocp_limit_a,
            charger_mode=chg_t.operating_mode,
            charger_fault_active=chg_t.fault_active,
            charger_fault_summary=chg_t.fault_summary,
            load_input_enabled=ld_t.input_enabled,
            load_voltage_v=ld_t.measured_voltage_v,
            load_current_a=ld_t.measured_current_a,
            load_power_w=ld_t.measured_power_w,
            load_resistance_ohm=ld_t.measured_resistance_ohm,
            load_mode=ld_t.operating_mode,
            load_setpoint=ld_t.setpoint_value,
            load_ovp_v=ld_t.ovp_limit_v,
            load_ocp_a=ld_t.ocp_limit_a,
            load_opp_w=ld_t.opp_limit_w,
            load_uvp_v=ld_t.uvp_cutoff_v,
            load_mos_temp_c=ld_t.mos_temp_c,
            load_ntc_temp_c=ld_t.external_ntc_temp_c,
            load_fan_rpm=ld_t.fan_speed_rpm,
            load_fault_active=ld_t.protection_tripped,
            load_fault_summary=ld_t.protection_reason,
            accumulated_charge_ah=round(accum_ah, 5),
            accumulated_energy_wh=round(accum_wh, 4),
            controller_name=ctx.get("controller_name", "None"),
            controller_version=ctx.get("controller_version", ""),
            requested_mode=ctx.get("requested_mode", "IDLE"),
            requested_voltage_v=ctx.get("requested_voltage_v"),
            requested_current_a=ctx.get("requested_current_a"),
            requested_power_w=ctx.get("requested_power_w"),
            applied_voltage_v=ctx.get("applied_voltage_v"),
            applied_current_a=ctx.get("applied_current_a"),
            applied_power_w=ctx.get("applied_power_w"),
            safety_modified=bool(ctx.get("safety_modified", False)),
            safety_intervention_reason=ctx.get("safety_intervention_reason", ""),
            controller_exec_time_ms=ctx.get("controller_exec_time_ms"),
            active_alarms=tuple(alarms),
            active_warnings=tuple(warnings),
            bms_data_age_s=round(bms_age, 3) if bms_age is not None else None,
            charger_data_age_s=round(chg_age, 3) if chg_age is not None else None,
            load_data_age_s=round(ld_age, 3) if ld_age is not None else None,
        )

        # Run parallel estimators independently outside telemetry lock
        with self._est_lock:
            est_res = self._estimator_runner.update_all(base_snap)
        cc_r = est_res.get("coulomb_counting")
        ocv_r = est_res.get("ocv_lookup")
        ekf_r = est_res.get("ekf")
        ukf_r = est_res.get("ukf")
        ml_r = est_res.get("ml_estimator")
        soh_vals = [r.soh_pct for r in est_res.values() if r.soh_pct is not None]
        conf_vals = [r.confidence for r in est_res.values() if r.confidence is not None]

        final_snap = SystemSnapshot(
            **{
                **base_snap.__dict__,
                "thermistor_temps_c": dict(base_snap.thermistor_temps_c),
                "soc_coulomb_pct": cc_r.soc_pct if cc_r else None,
                "soc_ocv_pct": ocv_r.soc_pct if ocv_r else None,
                "soc_ekf_pct": ekf_r.soc_pct if ekf_r else None,
                "soc_ukf_pct": ukf_r.soc_pct if ukf_r else None,
                "soc_ml_pct": ml_r.soc_pct if ml_r else None,
                "soh_pct": round(sum(soh_vals) / len(soh_vals), 2) if soh_vals else None,
                "estimator_confidence": round(sum(conf_vals) / len(conf_vals), 3) if conf_vals else None,
                "estimator_model_version": ml_r.version if ml_r else "1.0.0",
                "estimator_details": {k: v.details for k, v in est_res.items()},
            }
        )
        with self._lock:
            self._latest = final_snap
            subs = list(self._subscribers)

        for cb in subs:
            try:
                cb(final_snap)
            except Exception as exc:
                logger.warning("Telemetry subscriber error: %s", exc)
        return final_snap

    def _poll_loop(self) -> None:
        while not self._stop_event.is_set():
            t0 = time.monotonic()
            try:
                self.poll_once()
            except Exception as exc:
                logger.error("Telemetry loop exception: %s", exc)
            elapsed = time.monotonic() - t0
            wait_s = max(0.02, self.sampling_interval_s - elapsed)
            self._stop_event.wait(timeout=wait_s)
