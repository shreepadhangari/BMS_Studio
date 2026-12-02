"""Historical CSV & metadata loader and replay dataset provider."""

from __future__ import annotations

import csv
import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, List, Optional

from bms_studio.core.system_snapshot import SystemSnapshot


def _parse_opt_float(val: str) -> Optional[float]:
    s = (val or "").strip()
    if not s:
        return None
    f = float(s)
    return f


def _parse_opt_bool(val: str) -> Optional[bool]:
    s = (val or "").strip().lower()
    if not s:
        return None
    if s in ("1", "true", "on", "yes"):
        return True
    if s in ("0", "false", "off", "no"):
        return False
    return None


@dataclass(frozen=True)
class ReplayDataset:
    csv_path: Path
    metadata: Dict[str, Any]
    snapshots: List[SystemSnapshot]
    validation_warnings: List[str]

    @property
    def duration_s(self) -> float:
        if not self.snapshots:
            return 0.0
        return self.snapshots[-1].elapsed_test_s - self.snapshots[0].elapsed_test_s


class ReplayManager:
    """Validates and reconstructs historical BMS Studio test CSV + metadata files."""

    REQUIRED_COLUMNS = {"elapsed_s", "stack_voltage_v", "pack_current_a"}

    @classmethod
    def load_test(cls, csv_path: Path) -> ReplayDataset:
        path = Path(csv_path)
        if not path.exists():
            raise FileNotFoundError(f"CSV file not found: {path}")

        warnings: List[str] = []
        meta: Dict[str, Any] = {}
        meta_path = path.with_suffix(".meta.json")
        if not meta_path.exists():
            # Also check <stem>.meta.json if path ends in .csv
            alt_meta = path.parent / f"{path.stem}.meta.json"
            if alt_meta.exists():
                meta_path = alt_meta
        if meta_path.exists():
            try:
                meta = json.loads(meta_path.read_text(encoding="utf-8"))
                if meta.get("status") == "IN_PROGRESS":
                    warnings.append(
                        "Companion metadata indicates test was IN_PROGRESS (incomplete / interrupted shutdown)."
                    )
            except Exception as exc:
                warnings.append(f"Failed to parse metadata file {meta_path.name}: {exc}")
        else:
            warnings.append("No companion .meta.json file found; loaded CSV telemetry only.")

        snapshots: List[SystemSnapshot] = []
        with path.open("r", newline="", encoding="utf-8") as fh:
            reader = csv.DictReader(fh)
            if not reader.fieldnames:
                raise ValueError(f"CSV file {path.name} has no header row.")
            missing = cls.REQUIRED_COLUMNS - set(reader.fieldnames)
            if missing:
                raise ValueError(
                    f"CSV file {path.name} missing required BMS Studio columns: {sorted(missing)}"
                )

            for idx, row in enumerate(reader, start=1):
                try:
                    cells = tuple(_parse_opt_float(row.get(f"cell_{c}_v", "")) for c in range(1, 17))
                    active = tuple(c + 1 for c, v in enumerate(cells) if v is not None)
                    therms: Dict[str, Optional[float]] = {}
                    for k in ("ts1", "ts2", "ts3"):
                        val = _parse_opt_float(row.get(f"{k}_temp_c", ""))
                        if val is not None:
                            therms[k] = val

                    bal_raw = (row.get("balancing_mask_hex") or "").strip()
                    bal_mask = int(bal_raw, 16) if bal_raw.startswith("0x") else None
                    bal_cells_str = (row.get("balancing_cells") or "").strip()
                    bal_cells = (
                        tuple(int(x) for x in bal_cells_str.split("|") if x)
                        if bal_cells_str
                        else ()
                    )

                    snap = SystemSnapshot(
                        timestamp_utc=_parse_opt_float(row.get("timestamp_utc", "")) or 0.0,
                        timestamp_iso=row.get("timestamp_iso", ""),
                        monotonic_s=_parse_opt_float(row.get("monotonic_s", "")) or float(idx),
                        elapsed_test_s=_parse_opt_float(row.get("elapsed_s", "")) or 0.0,
                        sequence=int(row.get("sequence") or idx),
                        test_state=row.get("test_state", "REPLAY"),
                        operating_mode=row.get("operating_mode", "REPLAY"),
                        active_phase=row.get("active_phase", "REPLAY"),
                        charger_connection="Replay",
                        load_connection="Replay",
                        bms_connection="Replay",
                        simulation_mode=bool(meta.get("simulation_mode", False)),
                        cell_voltages_v=cells,
                        active_cell_indices=active,
                        stack_voltage_v=_parse_opt_float(row.get("stack_voltage_v", "")),
                        pack_voltage_v=_parse_opt_float(row.get("pack_voltage_v", "")),
                        ld_voltage_v=_parse_opt_float(row.get("ld_voltage_v", "")),
                        pack_current_a=_parse_opt_float(row.get("pack_current_a", "")),
                        pack_power_w=_parse_opt_float(row.get("pack_power_w", "")),
                        internal_temp_c=_parse_opt_float(row.get("internal_temp_c", "")),
                        thermistor_temps_c=therms,
                        min_cell_voltage_v=_parse_opt_float(row.get("min_cell_v", "")),
                        max_cell_voltage_v=_parse_opt_float(row.get("max_cell_v", "")),
                        avg_cell_voltage_v=_parse_opt_float(row.get("avg_cell_v", "")),
                        cell_delta_v=_parse_opt_float(row.get("cell_delta_v", "")),
                        max_temp_c=_parse_opt_float(row.get("max_temp_c", "")),
                        fet_en=_parse_opt_bool(row.get("fet_en", "")),
                        chg_fet_on=_parse_opt_bool(row.get("chg_fet", "")),
                        dsg_fet_on=_parse_opt_bool(row.get("dsg_fet", "")),
                        pchg_fet_on=_parse_opt_bool(row.get("pchg_fet", "")),
                        pdsg_fet_on=_parse_opt_bool(row.get("pdsg_fet", "")),
                        balancing_mask=bal_mask,
                        balancing_cells=bal_cells,
                        bms_safety_alerts=tuple(x for x in (row.get("bms_safety_alerts") or "").split("|") if x),
                        bms_safety_faults=tuple(x for x in (row.get("bms_safety_faults") or "").split("|") if x),
                        bms_pf_alerts=tuple(x for x in (row.get("bms_pf_alerts") or "").split("|") if x),
                        bms_pf_faults=tuple(x for x in (row.get("bms_pf_faults") or "").split("|") if x),
                        bms_alarm_flags=(),
                        bms_alarm_hex=row.get("bms_alarm_status", ""),
                        bms_mode=row.get("bms_mode", ""),
                        bms_security_state="REPLAY",
                        charger_output_enabled=_parse_opt_bool(row.get("charger_output_state", "")),
                        charger_voltage_v=_parse_opt_float(row.get("charger_voltage_v", "")),
                        charger_current_a=_parse_opt_float(row.get("charger_current_a", "")),
                        charger_power_w=_parse_opt_float(row.get("charger_power_w", "")),
                        charger_set_voltage_v=_parse_opt_float(row.get("charger_set_voltage_v", "")),
                        charger_set_current_a=_parse_opt_float(row.get("charger_set_current_a", "")),
                        charger_ovp_v=None,
                        charger_ocp_a=None,
                        charger_mode="Replay",
                        charger_fault_active=False,
                        charger_fault_summary="",
                        load_input_enabled=_parse_opt_bool(row.get("load_input_state", "")),
                        load_voltage_v=_parse_opt_float(row.get("load_voltage_v", "")),
                        load_current_a=_parse_opt_float(row.get("load_current_a", "")),
                        load_power_w=_parse_opt_float(row.get("load_power_w", "")),
                        load_resistance_ohm=None,
                        load_mode=row.get("load_mode", ""),
                        load_setpoint=_parse_opt_float(row.get("load_setpoint", "")),
                        load_ovp_v=None,
                        load_ocp_a=None,
                        load_opp_w=None,
                        load_uvp_v=None,
                        load_mos_temp_c=None,
                        load_ntc_temp_c=None,
                        load_fan_rpm=None,
                        load_fault_active=False,
                        load_fault_summary="",
                        accumulated_charge_ah=_parse_opt_float(row.get("accumulated_charge_ah", "")) or 0.0,
                        accumulated_energy_wh=_parse_opt_float(row.get("accumulated_energy_wh", "")) or 0.0,
                        controller_name=row.get("controller_name", ""),
                        controller_version=row.get("controller_version", ""),
                        requested_voltage_v=_parse_opt_float(row.get("requested_voltage_v", "")),
                        requested_current_a=_parse_opt_float(row.get("requested_current_a", "")),
                        requested_power_w=_parse_opt_float(row.get("requested_power_w", "")),
                        applied_voltage_v=_parse_opt_float(row.get("applied_voltage_v", "")),
                        applied_current_a=_parse_opt_float(row.get("applied_current_a", "")),
                        applied_power_w=_parse_opt_float(row.get("applied_power_w", "")),
                        safety_modified=row.get("safety_modified") == "1",
                        safety_intervention_reason=row.get("safety_intervention_reason", ""),
                        controller_exec_time_ms=_parse_opt_float(row.get("controller_exec_time_ms", "")),
                        soc_coulomb_pct=_parse_opt_float(row.get("soc_coulomb_pct", "")),
                        soc_ocv_pct=_parse_opt_float(row.get("soc_ocv_pct", "")),
                        soc_ekf_pct=_parse_opt_float(row.get("soc_ekf_pct", "")),
                        soc_ukf_pct=_parse_opt_float(row.get("soc_ukf_pct", "")),
                        soc_ml_pct=_parse_opt_float(row.get("soc_ml_pct", "")),
                        soh_pct=_parse_opt_float(row.get("soh_pct", "")),
                        estimator_confidence=_parse_opt_float(row.get("estimator_confidence", "")),
                        estimator_model_version=row.get("estimator_model_version", ""),
                        active_alarms=tuple(x for x in (row.get("active_alarms") or "").split("|") if x),
                        active_warnings=tuple(x for x in (row.get("active_warnings") or "").split("|") if x),
                    )
                    snapshots.append(snap)
                except Exception as exc:
                    warnings.append(f"Row {idx} parse error: {exc}")

        if not snapshots:
            warnings.append("CSV file contains zero valid telemetry rows.")

        return ReplayDataset(
            csv_path=path,
            metadata=meta,
            snapshots=snapshots,
            validation_warnings=warnings,
        )

    @staticmethod
    def export_summary_json(dataset: ReplayDataset, output_path: Path) -> Path:
        snaps = dataset.snapshots
        voltages = [s.stack_voltage_v for s in snaps if s.stack_voltage_v is not None]
        currents = [s.pack_current_a for s in snaps if s.pack_current_a is not None]
        temps = [s.max_temp_c for s in snaps if s.max_temp_c is not None]
        deltas = [s.cell_delta_v for s in snaps if s.cell_delta_v is not None]

        summary = {
            "source_csv": str(dataset.csv_path),
            "sample_count": len(snaps),
            "duration_s": round(dataset.duration_s, 3),
            "stack_voltage_min_v": min(voltages) if voltages else None,
            "stack_voltage_max_v": max(voltages) if voltages else None,
            "pack_current_min_a": min(currents) if currents else None,
            "pack_current_max_a": max(currents) if currents else None,
            "max_temp_c": max(temps) if temps else None,
            "max_cell_delta_v": max(deltas) if deltas else None,
            "final_accumulated_charge_ah": snaps[-1].accumulated_charge_ah if snaps else 0.0,
            "final_accumulated_energy_wh": snaps[-1].accumulated_energy_wh if snaps else 0.0,
            "metadata": dataset.metadata,
            "warnings": dataset.validation_warnings,
        }
        out = Path(output_path)
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(json.dumps(summary, indent=2, default=str), encoding="utf-8")
        return out
