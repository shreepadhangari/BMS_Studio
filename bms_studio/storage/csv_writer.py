"""Buffered background CSV telemetry writer with integrity, fsync, and disk monitoring."""

from __future__ import annotations

import csv
import os
import queue
import threading
from pathlib import Path
from typing import Callable, List, Optional

from bms_studio.core.system_snapshot import SystemSnapshot
from bms_studio.utilities.validation import check_directory_writable

CSV_COLUMNS: List[str] = [
    "timestamp_utc",
    "timestamp_iso",
    "monotonic_s",
    "elapsed_s",
    "sequence",
    *[f"cell_{i}_v" for i in range(1, 17)],
    "stack_voltage_v",
    "pack_voltage_v",
    "ld_voltage_v",
    "pack_current_a",
    "pack_power_w",
    "internal_temp_c",
    "ts1_temp_c",
    "ts2_temp_c",
    "ts3_temp_c",
    "min_cell_v",
    "max_cell_v",
    "avg_cell_v",
    "cell_delta_v",
    "max_temp_c",
    "chg_fet",
    "dsg_fet",
    "pchg_fet",
    "pdsg_fet",
    "fet_en",
    "balancing_mask_hex",
    "balancing_cells",
    "bms_safety_alerts",
    "bms_safety_faults",
    "bms_pf_alerts",
    "bms_pf_faults",
    "bms_alarm_status",
    "bms_mode",
    "charger_voltage_v",
    "charger_current_a",
    "charger_power_w",
    "charger_output_state",
    "charger_set_voltage_v",
    "charger_set_current_a",
    "load_voltage_v",
    "load_current_a",
    "load_power_w",
    "load_mode",
    "load_input_state",
    "load_setpoint",
    "test_state",
    "operating_mode",
    "active_phase",
    "controller_name",
    "controller_version",
    "requested_voltage_v",
    "requested_current_a",
    "requested_power_w",
    "applied_voltage_v",
    "applied_current_a",
    "applied_power_w",
    "safety_modified",
    "safety_intervention_reason",
    "controller_exec_time_ms",
    "active_alarms",
    "active_warnings",
    "accumulated_charge_ah",
    "accumulated_energy_wh",
    "soc_coulomb_pct",
    "soc_ocv_pct",
    "soc_ekf_pct",
    "soc_ukf_pct",
    "soc_ml_pct",
    "soh_pct",
    "estimator_confidence",
    "estimator_model_version",
]


def _fmt_float(val: Optional[float], decimals: int = 4) -> str:
    if val is None:
        return ""
    return f"{float(val):.{decimals}f}"


def _fmt_bool(val: Optional[bool]) -> str:
    if val is None:
        return ""
    return "1" if val else "0"


def snapshot_to_csv_row(snap: SystemSnapshot) -> List[str]:
    cells = [_fmt_float(snap.cell_voltages_v[i], 4) for i in range(16)]
    t_map = snap.thermistor_temps_c
    return [
        f"{snap.timestamp_utc:.3f}",
        snap.timestamp_iso,
        f"{snap.monotonic_s:.4f}",
        f"{snap.elapsed_test_s:.3f}",
        str(snap.sequence),
        *cells,
        _fmt_float(snap.stack_voltage_v, 4),
        _fmt_float(snap.pack_voltage_v, 4),
        _fmt_float(snap.ld_voltage_v, 4),
        _fmt_float(snap.pack_current_a, 4),
        _fmt_float(snap.pack_power_w, 4),
        _fmt_float(snap.internal_temp_c, 2),
        _fmt_float(t_map.get("ts1"), 2),
        _fmt_float(t_map.get("ts2"), 2),
        _fmt_float(t_map.get("ts3"), 2),
        _fmt_float(snap.min_cell_voltage_v, 4),
        _fmt_float(snap.max_cell_voltage_v, 4),
        _fmt_float(snap.avg_cell_voltage_v, 4),
        _fmt_float(snap.cell_delta_v, 4),
        _fmt_float(snap.max_temp_c, 2),
        _fmt_bool(snap.chg_fet_on),
        _fmt_bool(snap.dsg_fet_on),
        _fmt_bool(snap.pchg_fet_on),
        _fmt_bool(snap.pdsg_fet_on),
        _fmt_bool(snap.fet_en),
        f"0x{snap.balancing_mask:04X}" if snap.balancing_mask is not None else "",
        "|".join(str(c) for c in snap.balancing_cells),
        "|".join(snap.bms_safety_alerts),
        "|".join(snap.bms_safety_faults),
        "|".join(snap.bms_pf_alerts),
        "|".join(snap.bms_pf_faults),
        snap.bms_alarm_hex,
        snap.bms_mode,
        _fmt_float(snap.charger_voltage_v, 4),
        _fmt_float(snap.charger_current_a, 4),
        _fmt_float(snap.charger_power_w, 4),
        _fmt_bool(snap.charger_output_enabled),
        _fmt_float(snap.charger_set_voltage_v, 3),
        _fmt_float(snap.charger_set_current_a, 3),
        _fmt_float(snap.load_voltage_v, 4),
        _fmt_float(snap.load_current_a, 4),
        _fmt_float(snap.load_power_w, 4),
        snap.load_mode,
        _fmt_bool(snap.load_input_enabled),
        _fmt_float(snap.load_setpoint, 3),
        snap.test_state,
        snap.operating_mode,
        snap.active_phase,
        snap.controller_name,
        snap.controller_version,
        _fmt_float(snap.requested_voltage_v, 4),
        _fmt_float(snap.requested_current_a, 4),
        _fmt_float(snap.requested_power_w, 4),
        _fmt_float(snap.applied_voltage_v, 4),
        _fmt_float(snap.applied_current_a, 4),
        _fmt_float(snap.applied_power_w, 4),
        "1" if snap.safety_modified else "0",
        snap.safety_intervention_reason,
        _fmt_float(snap.controller_exec_time_ms, 3),
        "|".join(snap.active_alarms),
        "|".join(snap.active_warnings),
        f"{snap.accumulated_charge_ah:.5f}",
        f"{snap.accumulated_energy_wh:.4f}",
        _fmt_float(snap.soc_coulomb_pct, 2),
        _fmt_float(snap.soc_ocv_pct, 2),
        _fmt_float(snap.soc_ekf_pct, 2),
        _fmt_float(snap.soc_ukf_pct, 2),
        _fmt_float(snap.soc_ml_pct, 2),
        _fmt_float(snap.soh_pct, 2),
        _fmt_float(snap.estimator_confidence, 3),
        snap.estimator_model_version,
    ]


class BufferedCSVWriter:
    """Thread-safe buffered CSV logger running flush & fsync on a dedicated background thread."""

    def __init__(
        self,
        csv_path: Path,
        *,
        flush_interval_rows: int = 5,
        flush_interval_s: float = 2.0,
        fsync_every_n_flushes: int = 4,
        min_free_disk_mb: float = 20.0,
        on_error: Optional[Callable[[str], None]] = None,
    ) -> None:
        self.csv_path = Path(csv_path)
        self.flush_interval_rows = max(1, int(flush_interval_rows))
        self.flush_interval_s = max(0.2, float(flush_interval_s))
        self.fsync_every_n_flushes = max(1, int(fsync_every_n_flushes))
        self.min_free_disk_mb = float(min_free_disk_mb)
        self._on_error = on_error

        self._queue: queue.Queue[Optional[SystemSnapshot]] = queue.Queue(maxsize=4096)
        self._thread: Optional[threading.Thread] = None
        self._file = None
        self._writer = None
        self._row_count: int = 0
        self._open_flag: bool = False
        self._lock = threading.Lock()
        self._last_error: str = ""

    @property
    def is_open(self) -> bool:
        with self._lock:
            return self._open_flag

    @property
    def row_count(self) -> int:
        with self._lock:
            return self._row_count

    @property
    def last_error(self) -> str:
        with self._lock:
            return self._last_error

    def open(self) -> None:
        ok, msg = check_directory_writable(self.csv_path.parent, min_free_mb=self.min_free_disk_mb)
        if not ok:
            self._report_error(msg)
            raise OSError(msg)

        with self._lock:
            if self._open_flag:
                return
            self._file = open(self.csv_path, "w", newline="", encoding="utf-8")
            self._writer = csv.writer(self._file)
            self._writer.writerow(CSV_COLUMNS)
            self._file.flush()
            self._row_count = 0
            self._open_flag = True
            self._last_error = ""

        self._thread = threading.Thread(
            target=self._writer_loop,
            name="BMS-CSV-Writer",
            daemon=True,
        )
        self._thread.start()

    def enqueue(self, snapshot: SystemSnapshot) -> None:
        with self._lock:
            if not self._open_flag:
                raise RuntimeError("BufferedCSVWriter is not open.")
        try:
            self._queue.put_nowait(snapshot)
        except queue.Full as exc:
            err = "CSV logger queue overflow (disk I/O stalled); cannot silently drop telemetry."
            self._report_error(err)
            raise RuntimeError(err) from exc

    def close(self, timeout_s: float = 5.0) -> None:
        with self._lock:
            if not self._open_flag:
                return
            self._open_flag = False
        self._queue.put(None)
        if self._thread is not None and self._thread.is_alive():
            self._thread.join(timeout=timeout_s)
        self._thread = None

    def _report_error(self, message: str) -> None:
        with self._lock:
            self._last_error = message
        if self._on_error is not None:
            try:
                self._on_error(message)
            except Exception:
                pass

    def _writer_loop(self) -> None:
        rows_since_flush = 0
        flush_count = 0
        try:
            while True:
                try:
                    item = self._queue.get(timeout=self.flush_interval_s)
                except queue.Empty:
                    if rows_since_flush > 0:
                        flush_count = self._flush_handle(flush_count)
                        rows_since_flush = 0
                    continue

                if item is None:
                    # Drain any remaining queued snapshots cleanly
                    while not self._queue.empty():
                        rem = self._queue.get_nowait()
                        if rem is not None:
                            self._write_one(rem)
                            rows_since_flush += 1
                    self._flush_handle(flush_count, force_sync=True)
                    break

                self._write_one(item)
                rows_since_flush += 1
                if rows_since_flush >= self.flush_interval_rows:
                    flush_count = self._flush_handle(flush_count)
                    rows_since_flush = 0
        except Exception as exc:
            self._report_error(f"CSV write failure: {exc}")
        finally:
            with self._lock:
                if self._file is not None:
                    try:
                        self._file.flush()
                        os.fsync(self._file.fileno())
                    except Exception:
                        pass
                    try:
                        self._file.close()
                    except Exception:
                        pass
                    self._file = None
                    self._writer = None

    def _write_one(self, snap: SystemSnapshot) -> None:
        assert self._writer is not None and self._file is not None
        self._writer.writerow(snapshot_to_csv_row(snap))
        with self._lock:
            self._row_count += 1

    def _flush_handle(self, flush_count: int, force_sync: bool = False) -> int:
        if self._file is None:
            return flush_count
        self._file.flush()
        flush_count += 1
        if force_sync or (flush_count % self.fsync_every_n_flushes == 0):
            try:
                os.fsync(self._file.fileno())
            except OSError:
                pass
            ok, msg = check_directory_writable(self.csv_path.parent, min_free_mb=self.min_free_disk_mb)
            if not ok:
                self._report_error(msg)
        return flush_count
