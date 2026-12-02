# Safety Architecture

BMS Studio enforces defense-in-depth safety across instrument firmware, deterministic HAL interlocks, pre-execution filtering, background telemetry supervision, and operator E-STOP.

## 1. Cross-Device Protection Coordination (`limit_validator.py`)

Before Step 1 applies limits or Step 2 unlocks `Start Test`, `validate_cross_device_limits(battery, protection)` enforces ordered electrical margins:

- **Charge Coordination:**
  - `charger.voltage_limit_v <= bms.cov_threshold_v * series_cells`
  - `charger.ovp_limit_v > charger.voltage_limit_v`
  - `bms.occ_threshold_a >= charger.current_limit_a` (hardware BMS protection backs up charger CV/CC regulation)
- **Discharge Coordination:**
  - `load.uvp_cutoff_v >= bms.cuv_threshold_v * series_cells` (electronic load stops gently before hard BMS FET trip)
  - `bms.ocd1_threshold_a >= load.ocp_limit_a`
- **Software Bounds:** Software pack/cell/current/temp watchdogs sit inside battery limits to stop tests before triggering hardware latches wherever possible.

## 2. Mutual Exclusion Interlock (`safety_interlocks.py`)

`MutualExclusionInterlock` ensures Charger and Electronic Load **cannot be energized simultaneously**:

- `can_enable_charger(snapshot)` blocks if load connection is unknown/unverified, load input is ON, load current `> 0.08 A`, residual negative pack current `< -0.08 A`, or BQ76952 CHG FET is OFF.
- `can_enable_load(snapshot)` blocks if charger connection is unknown/unverified, charger output is ON, charger current `> 0.08 A`, residual positive pack current `> 0.08 A`, or BQ76952 DSG FET is OFF.

## 3. Mandatory `SafetyShield` (`safety_shield.py`)

Every single `ControlAction` produced by any built-in deterministic controller OR future Reinforcement Learning / ML plugin controller passes through `SafetyShield.filter()`:

- Rejects `NaN`/`inf` or negative charger/load targets.
- Rejects stale telemetry snapshots (`data_age > 3.0 s` default).
- Rejects actions when active BMS safety/PF faults or device faults exist.
- Clamps voltage, current, and power to the minimum of battery profile bounds, software limits, and physical hardware limits (`OWON SPE6103: 60V/10A/300W`, `Atorch DL24P: 200V/20A/180W`).
- Enforces voltage/current ramp-rate limits (`max_voltage_ramp_v_per_s`, `max_current_ramp_a_per_s`).
- Marks `safety_modified = True` and logs exact intervention reason whenever an action is clamped or blocked.

## 4. Independent Background Watchdog & E-STOP (`safety_supervisor.py`, `emergency_stop.py`)

`SafetySupervisor.evaluate_snapshot()` executes directly on the `TelemetryManager` background thread at every sample (decoupled from GUI frame timing):

- Monitors cell OV/UV, pack OV/UV, OCC/OCD, thermal limits, stale instrument telemetry, E-STOP latch, and CSV logging health.
- On critical trip or operator **EMERGENCY STOP** click:
  1. Disables Charger output (`set_output(False)` / zero setpoints).
  2. Disables Electronic Load input (`set_input(False)`).
  3. On critical BMS faults (`open_bms_fets_on_critical_bms_fault=True`), opens BQ76952 FETs (`ALL_FETS_OFF`); on routine operator E-STOP, preserves BQ76952 autonomous IC hardware protections.
  4. Latches `TestState.ESTOP` or `TestState.FAULT`, preventing any test restart until hardware inspection note is entered by the operator (`reset_from_fault_or_estop`).
