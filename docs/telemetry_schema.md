# Telemetry & Data Logging Schema

Every executed test writes two synchronized files to the persistent output directory (`tests_dir`):

1. **`bms_test_<profile>_<timestamp>.csv`** (`BufferedCSVWriter`)
2. **`bms_test_<profile>_<timestamp>.meta.json`** (`MetadataWriter`)

## CSV Schema (`CSV_COLUMNS` in `bms_studio/storage/csv_writer.py`)

Total **85 columns** in fixed deterministic order:

| Column Group | Column Names | Units / Convention |
|---|---|---|
| Timing & Sequence | `timestamp_utc`, `timestamp_iso`, `monotonic_s`, `elapsed_s`, `sequence` | UNIX `s`, ISO-8601 UTC, monotonic `s`, test elapsed `s`, integer |
| Cell Voltages | `cell_1_v` .. `cell_16_v` | Volts (`V`), blank when cell masked |
| Pack Totals | `stack_voltage_v`, `pack_voltage_v`, `ld_voltage_v`, `pack_current_a`, `pack_power_w` | `V`, `A` (`+CHG / -DSG`), `W` (host-derived) |
| Temperatures | `internal_temp_c`, `ts1_temp_c`, `ts2_temp_c`, `ts3_temp_c` | `°C` |
| Cell Statistics | `min_cell_v`, `max_cell_v`, `avg_cell_v`, `cell_delta_v`, `max_temp_c` | `V`, `°C` |
| BQ76952 FET & Balancing | `chg_fet`, `dsg_fet`, `pchg_fet`, `pdsg_fet`, `fet_en`, `balancing_mask_hex`, `balancing_cells` | `1`/`0`/blank, hex mask, pipe/semicolon cell list |
| BQ76952 Faults & Mode | `bms_safety_alerts`, `bms_safety_faults`, `bms_pf_alerts`, `bms_pf_faults`, `bms_alarm_status`, `bms_mode` | Semicolon-delimited flag names, hex status |
| Charger Telemetry | `charger_voltage_v`, `charger_current_a`, `charger_power_w`, `charger_output_state`, `charger_set_voltage_v`, `charger_set_current_a` | `V`, `A`, `W`, `1`/`0` |
| Electronic Load Telemetry | `load_voltage_v`, `load_current_a`, `load_power_w`, `load_mode`, `load_input_state`, `load_setpoint` | `V`, `A`, `W`, `CC`/`CV`/`CR`/`CP`, `1`/`0` |
| Engine & Safety Shield | `test_state`, `operating_mode`, `active_phase`, `controller_name`, `controller_version`, `requested_voltage_v`, `requested_current_a`, `requested_power_w`, `applied_voltage_v`, `applied_current_a`, `applied_power_w`, `safety_modified`, `safety_intervention_reason`, `controller_exec_time_ms` | Controller vs SafetyShield audit trail |
| Alarms & Energy | `active_alarms`, `active_warnings`, `accumulated_charge_ah`, `accumulated_energy_wh` | `Ah`, `Wh` |
| State Estimators | `soc_coulomb_pct`, `soc_ocv_pct`, `soc_ekf_pct`, `soc_ukf_pct`, `soc_ml_pct`, `soh_pct`, `estimator_confidence`, `estimator_model_version` | `%` (`0–100`), confidence (`0–1`), version string |

Missing/unavailable telemetry values are serialized as **empty strings**, never coerced to `0.0`.

## Companion Metadata JSON (`MetadataWriter`)

Recorded at test start (`status = "IN_PROGRESS"`) and updated cleanly upon completion, abort, fault, or E-STOP (`status = "COMPLETED" | "ABORTED" | "FAULT" | "ESTOP"`):

- `test_id`, `test_name`, `csv_file`, `status`, `start_timestamp_utc`, `end_timestamp_utc`, `software_version`, `simulation_mode`
- Full `battery_profile`, `protection_limits`, `test_profile`, `sampling_config`
- `device_identification` (model, firmware, interface per instrument)
- `active_controller`, `active_estimators`, `row_count`, `notes`
- `event_summary`: Timestamped list of `INFO`, `WARNING`, `SAFETY`, `FAULT`, `CRITICAL` events
