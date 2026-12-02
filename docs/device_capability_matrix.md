# Device Capability Matrix — BMS Studio

This matrix documents actual capabilities discovered in the three existing backends and classifies every feature using strict verification criteria. **BMS Studio never exposes a GUI control as functional unless supported by the underlying backend.**

## Verification Status Legend

- **Implemented & Verified**: Implemented in backend, verified by unit tests and/or live hardware capture (`[1]`/`[2]`/`[3]`).
- **Implemented (Not Hardware-Verified)**: Implemented in backend and tested against mocks/static RE, awaiting live physical device verification on target Raspberry Pi 5 / bench setup.
- **Partially Implemented**: Underlying mechanism exists (e.g., raw register/DM access or partial readback) but requires adapter-level unit conversion, coordination, or software synthesis.
- **Not Supported by Hardware**: Confirmed absent from physical device / vendor protocol; never fabricated in UI.
- **Not Implemented in Backend**: Hardware may possess capability or concept, but existing Python backend does not implement it.

---

## 1. Programmable DC Charger — OWON SPE6103 (`Charge REA/`)

| Capability / Operation | Backend Support | Classification | Notes & Limits |
|---|---|---|---|
| Serial port discovery (`/dev/ttyUSB*`, `/dev/ttyACM*`, skip `/dev/ttyAMA*`) | `SerialTransport.list_ports()`, `_auto_detect_port()` | Implemented (Not Hardware-Verified) | Prioritizes CH34x (`0x1A86`) and probes `*IDN?`; unit-tested across Linux & Windows paths |
| Connect / Disconnect (`SYSTem:REMote` / `SYSTem:LOCal`) | `PowerSupply.connect()`, `disconnect(safe_shutdown=True)` | Implemented (Not Hardware-Verified) | Output stays OFF on connect; `OUTP OFF` sent on safe disconnect |
| Device Identification (`*IDN?`) | `PowerSupply.identify()` | Implemented (Not Hardware-Verified) | Returns manufacturer, model, serial, firmware |
| Voltage Setpoint (`VOLT`) & Readback (`VOLT?`) | `set_voltage()`, `get_voltage()` | Implemented (Not Hardware-Verified) | `0.000 – 60.000 V` (`0.001 V` step), enforces `<= 300 W` |
| Current Limit (`CURR`, CC ceiling) & Readback (`CURR?`) | `set_current_limit()`, `get_current_limit()` | Implemented (Not Hardware-Verified) | `0.000 – 10.000 A` (`0.001 A` step), enforces `<= 300 W` |
| Combined Safe Setpoint (`configure`) | `PowerSupply.configure(V, I)` | Implemented (Not Hardware-Verified) | Orders V/I writes so intermediate `V*I <= 300 W` |
| Output Enable / Disable / Query (`OUTP ON/OFF/?`) | `output_on()`, `output_off()`, `get_output_state()` | Implemented (Not Hardware-Verified) | Validates 300 W budget prior to `OUTP ON` |
| Independent OVP Limit (`VOLT:LIM` / `?`) | `set_ovp()`, `get_ovp()` | Implemented (Not Hardware-Verified) | `0.000 – 61.000 V` |
| Independent OCP Limit (`CURR:LIM` / `?`) | `set_ocp()`, `get_ocp()` | Implemented (Not Hardware-Verified) | `0.000 – 10.100 A` |
| Live V / I / P / Mode / Trip Readback (`MEASure:ALL:INFO?`) | `measure_all()`, `get_status()` | Implemented (Not Hardware-Verified) | Returns V, I, P, OVP/OCP/OTP tripped flags, Mode (`Standby`/`CV`/`CC`/`Fault`) |
| Constant Current–Constant Voltage (CC-CV) Charging | Native CV/CC compliance + software termination | Partially Implemented | Charger enters CC automatically at `CURR` and regulates CV at `VOLT`; software monitors termination current & timers |
| OTP Threshold Configuration | — | Not Supported by Hardware | `MEASure:ALL:INFO?` exposes `otp_tripped` flag only; no SCPI command sets OTP threshold |
| Hardware Slew-Rate / Ramp Control | — | Not Supported by Hardware | Absent from `winApp.jar`; software SafetyShield enforces ramp limits via stepped updates |
| Built-in SCPI Error Queue (`SYST:ERR?`) | — | Not Supported by Hardware | Absent from `winApp.jar`; faults read via `MEASure:ALL:INFO?` |
| Multi-channel Output | — | Not Supported by Hardware | Single-channel (`channels = 1`) |

---

## 2. Programmable Electronic Load — Atorch DL24P (`Load REA/`)

| Capability / Operation | Backend Support | Classification | Notes & Limits |
|---|---|---|---|
| USB HID Discovery (`/dev/hidraw*`, `hid.dll`, `hidapi`, `libusb`) | `enumerate_all_devices()`, `create_transport()` | Implemented & Verified | Observed USB HID (`VID 0x0483`, `PID 0x5750`, 64B reports) on `ATORCH DL24 V1.1.0` |
| Connect / Disconnect (Enforce OFF on connect/exit) | `ElectronicLoad.connect()`, `disconnect()` | Implemented (Not Hardware-Verified) | Uses `0x05` + `0x03` polls (note `0x04` probe returned no reply on live DL24) |
| Device Identification | `ElectronicLoad.identify()` | Implemented & Verified | Reads `device_address`, `hw_model_id`, `firmware_version`, mode, protections |
| Constant Current (`CC`, `0x47`) | `set_mode("CC")`, `set_current()` | Implemented & Verified | `0.2 – 20.0 A` rated (`0.0 – 20.0 A` validation), enforces SOA power derating |
| Constant Voltage (`CV`, `0x48`) | `set_mode("CV")`, `set_voltage()` | Implemented (Not Hardware-Verified) | `2.0 – 200.0 V` (`0.0 – 200.0 V` validation) |
| Constant Resistance (`CR`, `0x49`) | `set_mode("CR")`, `set_resistance()` | Implemented (Not Hardware-Verified) | `0.05 – 9999.0 Ω`, enforces current & derated power |
| Constant Power (`CP`, `0x4A`) | `set_mode("CP")`, `set_power()` | Implemented (Not Hardware-Verified) | `0 – 180 W` (`<=36 V`), `60 W` (`36–80 V`), `45 W` (`80–200 V`) |
| Input Enable / Disable / E-STOP (`0x25`) | `output_on()`, `output_off()`, `emergency_stop()` | Implemented (Not Hardware-Verified) | Pre-checks OVP, UVP, and voltage-derated SOA before `output_on()` |
| Live Telemetry (`0x05`: V, I, P, R, Wh, mAh, CPU/NTC/MOS Temp, Fan RPM) | `get_measurements()` | Implemented & Verified | `<10I` LE / 1000; NTC returns `None` if `<= -30.0 °C` |
| Protection Thresholds (`OVP`, `OCP`, `OPP`, `UVP` Cutoff, `MOS_OTP`, `Ext_OTP`, `Full_I`, Timer) | `set_ovp()`, `set_ocp()`, `set_opp()`, `set_uvp()`, `set_mos_otp()`, `set_ext_otp()`, `set_full_current_cutoff()`, `set_discharge_time_limit()`, `get_settings()` | Implemented & Verified | BE `float32` writes + `0x03` readback verification |
| Hardware Protection Trip Bitmask Readback | — | Not Supported by Hardware | `0x05` reports `output_enabled` only; `ProtectionManager` compares live telemetry against thresholds to diagnose trips |
| Clear Counters (`0x34`) & Zero-Current Cal (`0x32`) | `clear_accumulated_data()`, `zero_no_load_current()` | Implemented (Not Hardware-Verified) | Supported in `ElectronicLoad` |
| Extended Modes (`0x4B–0x50`: IR, Cable, Power, CDC/CDCDC/CDxn) | `OperatingMode` (gated behind `allow_extended_modes`) | Partially Implemented | Present in multi-device `BW150_Application.exe`, unverified on DL24P; **kept hidden/disabled by default in BMS Studio** |
| Dynamic / Pulse / Transient / LED Test Modes | Raises `UnsupportedModeError` | Not Supported by Hardware | Confirmed absent in DL24P & vendor binary (`0x51` placeholder) |
| Manual Fan PWM Override | — | Not Supported by Hardware | Fan PWM is autonomous firmware thermal control; RPM is read-only |

---

## 3. Battery Monitor & Protector — TI BQ76952 EVM (`BQS REA/`)

| Capability / Operation | Backend Support | Classification | Notes & Limits |
|---|---|---|---|
| Linux `/dev/i2c-*` Repeated-Start I²C (`0x08`) | `I2CTransport` (`smbus2.i2c_rdwr`), `MockI2CTransport` | Implemented (Not Hardware-Verified) | Compatible with baseline `i2c.py` (`SMBus(1)`, `0x08`); tested with `_FakeSMBusMod` & `MockI2CTransport` |
| Optional Wire CRC-8 (`0x07` poly) | `I2CTransport(crc_enabled=...)`, `crc.py` | Implemented (Not Hardware-Verified) | Disabled by default (`Comm Type = 0x00`), toggleable in connection config |
| Device Identity (`0x0001..0x0009`) & Security State (`0x12`) | `BQ76952.read_device_info()`, `read_state_snapshot()`, `unseal()`, `full_access()`, `seal()` | Implemented (Not Hardware-Verified) | Detects `UNINITIALIZED` / `FULLACCESS` / `UNSEALED` / `SEALED` |
| Cell 1–16 Voltages (`0x14..0x32`), Stack (`0x34`), PACK (`0x36`), LD (`0x38`) | `VoltageMonitor.read()` | Implemented (Not Hardware-Verified) | Burst 38B read, respects `0x9304 Vcell Mode` & `0x9303 DA Configuration` userV scaling |
| Current (`0x3A CC2`) & Coulomb Counter (`DASTATUS5/6`, `RESET_PASSQ`) | `CurrentMonitor.read()`, `reset_coulomb_counter()` | Implemented (Not Hardware-Verified) | Respects `DA Configuration` userA scaling; `+` = charge, `-` = discharge |
| Temperatures (Internal `0x68`, TS1–TS3 `0x70..0x74`, multifunction pins) | `TemperatureMonitor.read()` | Implemented (Not Hardware-Verified) | Reads `0x92FA..0x9302` pin configs; returns `None` for ADCIN/disabled pins |
| FET Status (`0x7F`, `0x0057`) & Control (`FET_EN`, `ALL_FETS_OFF/ON`, `CHG/DSG_OFF`) | `FETController` | Implemented (Not Hardware-Verified) | Prefer `all_fets_off`, `all_fets_on`, `chg_pchg_off`, `dsg_pdsg_off`, `set_fet_enable`; note `0x0097` bit-order discrepancy flagged in audit |
| Protection Flags (Safety A/B/C, PF A/B/C/D, Alarm Status, CUV/COV Snapshots, Latch Recovery) | `ProtectionMonitor` | Implemented (Not Hardware-Verified) | Full bitfield decoding + `clear_alarms()`, `recover_latch()`, `reset_permanent_fail()` |
| Protection Threshold Configuration (CUV, COV, OCC, OCD1/2/3, SCD, OTC/OTD/UTC/UTD, Enables) | `DataMemoryManager` (`0x9261..0x92B0`) inside `config_update()` | Partially Implemented | Backend reads/writes raw step registers; **BMS Studio `BQ76952Adapter` adds engineering-unit conversion (`V`/`A`/`ms`) + readback quantization check** |
| Cell Balancing Status & Control (`0x0083..0x0087`) | `BalancingController` | Implemented (Not Hardware-Verified) | Active mask, target `CB_SET_LVL`, per-cell cumulative balancing timers |
| Full Data Memory Inspector & `.gg.csv` Backup/Import/Export | `DataMemoryManager`, `ConfigurationManager` | Implemented (Not Hardware-Verified) | Automatic pre-write `.gg.csv` backup, diff preview, `CONFIG_UPDATE` + verify |
| Calibration (`DASTATUS1..4`, `READ_CAL1`, Temp/V/I) & Diagnostics | `CalibrationManager`, `DiagnosticManager` | Implemented (Not Hardware-Verified) | Available in diagnostics/advanced tools |
| OTP Programming (`0x00A0` / `0x00A1`) | `check_otp_write_readiness()`, `write_otp()` | Implemented (Not Hardware-Verified) | Irreversible! **Readiness check exposed in diagnostics; OTP burn intentionally NOT exposed as casual GUI button** |
| Pack Power Measurement | `PowerMonitor` | Partially Implemented (App-Derived) | IC has no hardware power register; computed from `Stack_V * CC2_I` |
| State-of-Charge (SOC) / State-of-Health (SOH) | `SOCEstimator` | Not Supported by Hardware (App-Derived) | BQ76952 is a monitor/protector (no Impedance Track gauge); BMS Studio provides independent host estimator plugins |
