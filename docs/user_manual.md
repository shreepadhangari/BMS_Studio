# BMS Studio User Manual

Welcome to **BMS Studio**, a unified desktop laboratory platform for programmable charging, discharging, TI BQ76952 monitoring, protection coordination, live visualization, and replay.

## Always-Visible Top Safety Bar

Pinned across all screens:
- **Mode Badge:** `HARDWARE MODE` vs `SIMULATION MODE`
- **Instrument Pills:** Real-time connection & energized state (`Charger`, `Load`, `BQ76952`)
- **Live Readouts:** Stack Voltage (`V`), Pack Current (`+` Charging / `-` Discharging), Max Temperature (`°C`)
- **Test Engine State Pill:** `DISCONNECTED`, `IDLE`, `PRECHECK`, `ARMED`, `RUNNING`, `PAUSED`, `COMPLETED`, `FAULT`, `ESTOP`
- **EMERGENCY STOP (`E-STOP`) Button:** Immediately cuts charger output, disables load input, opens BQ76952 FETs, and latches `ESTOP`. Requires explicit operator hardware inspection clearance before reset.

---

## Step-by-Step Operating Workflow

### Step 0 — Connect Instruments
1. For dry runs or bench demos without attached instruments, toggle **Simulation Mode** in the top banner.
2. Otherwise, click **Refresh Interfaces** and choose or auto-detect:
   - Charger Serial Port (CH34x `/dev/ttyUSB*`)
   - Electronic Load HID Device (`0x0483:0x5750` `/dev/hidraw*`)
   - BQ76952 I2C Bus (`1`) & Address (`0x08`), CRC checkbox
3. Click **Connect All Devices** (or connect individually). Both Charger output and Load input remain safely **OFF** upon connection.
4. Click **Diagnose** on any card for hardware self-checks and copyable Raspberry Pi CLI commands.

### Step 1 — Battery Profile, BQ76952 Protection & Cross-Device Limits
1. Select or customize a Battery Profile (`li_nmc_4s_5ah`, `lifepo4_16s_10ah`, or save custom).
2. Configure **BQ76952** thresholds (`CUV`, `COV`, `OCC`, `OCD1/2`, `SCD`, `OTC/OTD/UTC/UTD`), FET controls (`ALL_FETS_ON` with hazard confirmation, `ALL_FETS_OFF`, `CHG/PCHG OFF`, `DSG/PDSG OFF`), or backup/restore `.gg.csv`.
3. Configure **Charger** (`Voltage`, `Current`, `OVP`, `OCP`) and **Electronic Load** (`UVP`, `OVP`, `OCP`, `OPP`, `MOS OTP`, `EXT OTP`) and **Software Watchdog** limits.
4. Inspect the **Cross-Device Validation** tab (`FAIL` blocks test execution).
5. Click **Apply Configuration** — guarantees outputs OFF, creates automatic `.gg.csv` backup, programs BQ76952 Data Memory + Charger + Load, reads back registers, and notes BQ76952 quantization steps (e.g. `50.6 mV`).

### Step 2 — Test Setup & Pre-Test Readiness Gate
1. Choose an existing Test Profile or configure Operation Mode (`CC_CHARGE`, `CCCV_CHARGE`, `MULTI_STAGE_CHARGE`, `RL_CHARGE`, `CC_DISCHARGE`, `CV_DISCHARGE`, `CP_DISCHARGE`, `CHARGE_REST_DISCHARGE`, `CYCLE_TEST`), targets, cutoffs, sampling interval (`0.2–10.0 s`), controller, Shadow Mode, and active estimators (`CC`, `OCV`, `EKF`, `UKF`, `ML`).
2. Verify all **12 Pre-Test Checklist** items show **PASS** before clicking **Proceed to Step 3: Live Test Execution**.

### Step 3 — Live Test Execution
1. Click **Start Test** (locked unless all 12 checks pass).
2. Monitor live 4-card matrix (Pack/BQ76952, Charger, Load, Controller & SafetyShield intervention status).
3. Use **Pause**, **Resume**, or **Stop Test** at any time.
4. When in **Simulation Mode**, use the **Simulation Fault Injector** tab to inject OV, UV, OC, OT, comm drop, or stale telemetry and verify automatic Fault shutdown.

### Step 4 — Charts & Historical Replay
- **Live Stream Mode:** Displays 5 synchronized PyQtGraph plots (`Pack V/I/P`, `Cells 1..16` with per-cell checkboxes, `Cell Voltage Bar Chart` with `CUV`/`COV` lines, `Thermals`, and `SOC/SOH Comparison`).
- **Historical Replay Mode:** Load any saved `bms_test_*.csv`, scrub timeline slider or click **Play** (`1x–10x`), inspect event history/metadata, and export JSON summary reports.

### Step 5 — Advanced Diagnostics & Tools
- Browse and safely read any BQ76952 Data Memory register (`0x9000..0x9FFF`).
- Run OTP readiness check, cross-device self-checks, or explicit operator-confirmed latch recovery (`SCDL`, `OCDL`, `PF`).
- Inspect persistent XDG directories and reload controller/estimator plugins from `models/plugins/`.
