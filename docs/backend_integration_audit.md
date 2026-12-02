# Backend Integration Audit — BMS Studio

This audit documents the static code inspection and baseline test execution across all three existing hardware backends prior to creating **BMS Studio**. All three original backend directories (`Charge REA/`, `Load REA/`, `BQS REA/`) are preserved unmodified.

---

## 1. Executive Summary Table

| Device | Existing Entry Point | Communication | Available Functions | Dependencies | Integration Status |
|---|---|---|---|---|---|
| **Charger** (`OWON SPE6103`) | `Charge REA/main.py`, `Charge REA/python_controller/power_supply.py` (`PowerSupply`) | USB Virtual COM Port (`CH340/CH341/CH343/CH9102`, `VID 0x1A86`), `115200 8N1`, ASCII/SCPI LF-terminated (`\n`), `100 ms` command pacing, `exclusive=True` (`fcntl.flock` on POSIX) | `connect()`, `disconnect(safe_shutdown=True)`, `identify()` (`*IDN?`), `set_voltage()`, `get_voltage()`, `set_current_limit()`, `get_current_limit()`, `configure(V, I)`, `set_ovp()` / `get_ovp()` (`VOLT:LIM`), `set_ocp()` / `get_ocp()` (`CURR:LIM`), `measure_all()` (`MEASure:ALL:INFO?`), `measure_voltage()`, `measure_current()`, `measure_power()`, `output_on()`, `output_off()`, `get_output_state()`, `is_output_on()`, `get_status()`, `set_remote_mode()`, `set_local_mode()`, `raw_command()`, `SerialTransport.list_ports()`, `Monitor` | `pyserial>=3.5` (Python `>=3.9`), `pytest>=7.0` (dev) | Audited — Ready for `ChargerAdapter` |
| **Electronic Load** (`Atorch DL24P`) | `Load REA/atorch/python_controller/main.py`, `Load REA/atorch/python_controller/electronic_load.py` (`ElectronicLoad`) | Custom USB HID (`VID 0x0483`, `PID 0x5750`), 64-byte packets (`0x55 0x05` TX, `0xAA 0x05` RX). Linux `/dev/hidraw*` (`LinuxHidrawTransport`), Windows `hid.dll` (`WindowsHIDTransport`), optional `hidapi` / `libusb-1.0`, plus `MockHIDTransport` | `connect(ensure_output_off=True)`, `disconnect(turn_off_load=True)`, `identify()`, `probe_address()`, `set_mode()` (`CC`, `CV`, `CR`, `CP`), `get_mode()`, `set_current()`, `set_voltage()`, `set_resistance()`, `set_power()`, `set_setpoint()`, `set_ovp()` / `get_ovp()`, `set_ocp()` / `get_ocp()`, `set_opp()` / `get_opp()`, `set_uvp()` / `get_uvp()`, `set_mos_otp()` / `get_mos_otp()`, `set_ext_otp()` / `get_ext_otp()`, `set_full_current_cutoff()`, `set_discharge_time_limit()`, `configure_protections()`, `output_on()`, `output_off()`, `emergency_stop()`, `get_measurements()`, `get_settings()`, `get_status()`, `clear_accumulated_data()`, `zero_no_load_current()`, `run_battery_capacity_test()`, `enumerate_all_devices()`, `MonitorThread`, `DataLogger` | Pure stdlib on Linux (`/dev/hidraw*`) & Windows (`hid.dll`); optional `hidapi>=0.14.0`, `pyusb>=1.2.1`; `pytest>=7.0.0` (dev) | Audited — Ready for `ElectronicLoadAdapter` |
| **BQ76952 EVM** (`TI BQ76952`) | `BQS REA/cli.py`, `BQS REA/main.py`, `BQS REA/bms_backend/device/bq76952.py` (`BQ76952`), `BQS REA/bms_backend/bms/*` | Native Linux I²C (`/dev/i2c-1` default, `smbus2.i2c_rdwr` Repeated Start), 7-bit address `0x08` (8-bit `0x10`/`0x11`), optional wire CRC-8 (`0x07` poly), plus `MockI2CTransport` | `BQ76952` (`connect()`, `close()`, `read_device_info()`, `read_state_snapshot()`, `read_da_user_units()`, `unseal()`, `full_access()`, `seal()`, `config_update()`, `enter_config_update()`, `exit_config_update()`, `reset_device()`, `enter_sleep()`, `exit_sleep()`, `enter_deepsleep()`, `shutdown()`, `check_otp_write_readiness()`, `write_otp()`), `VoltageMonitor` (Cells 1–16, Stack, PACK, LD, `DASTATUS1..5`), `CurrentMonitor` (`CC2`, `CC1/CC3`, `DASTATUS6`), `PowerMonitor` (derived), `TemperatureMonitor` (Internal, TS1–TS3, multifunction pins), `FETController`, `ProtectionMonitor` (Safety A/B/C, PF A/B/C/D, Alarms, Snapshots, latch recovery), `BalancingController`, `DataMemoryManager` (272 DM params), `ConfigurationManager` (`.gg.csv` import/export/diff/backup), `CalibrationManager`, `DiagnosticManager`, `MonitoringService`, `TelemetryDataLogger` | `smbus2>=0.4.3`, `PyYAML>=6.0.1`, `pydantic>=2.6.0` (plus `fastapi`, `uvicorn`, `websockets` for `BQS REA` standalone API, not used by BMS Studio GUI); `pytest>=8.0.0` (dev) | Audited — Ready for `BQ76952Adapter` |

---

## 2. Baseline Verification Results (Pre-Integration)

All existing unit test suites were executed directly in this workspace prior to creating BMS Studio:

| Backend | Command | Result | Hardware Attestation |
|---|---|---|---|
| `Charge REA` | `python -m pytest "Charge REA/tests" -q` | **56 passed, 0 failed** | Mocked `serial.Serial`; no physical OWON SPE6103 attached on Windows host |
| `Load REA/atorch` | `python -m pytest "Load REA/atorch/tests" -q` | **27 passed, 0 failed** | Uses `MockHIDTransport` physics/protocol simulator; live `0x05`/`0x03` USB HID framing previously verified on `ATORCH DL24 V1.1.0` |
| `BQS REA` | `python -m pytest "BQS REA/tests" -q` | **29 passed, 0 failed** | Uses `MockI2CTransport` and `_FakeSMBusMod` stub; no physical `/dev/i2c-1` or BQ76952 EVM attached on Windows host |

---

## 3. Existing Software Architectures & Public APIs

### 3.1 Charger (`Charge REA/`)
- **Layering**: `SerialTransport` (`transport.py`) -> `ProtocolHandler` (`protocol.py`) -> `PowerSupply` (`power_supply.py`) -> `Monitor` (`monitor.py`) & `cli.py`.
- **Connection Procedure**:
  1. `SerialTransport.connect()` opens explicit `port` or calls `_auto_detect_port()`, which prioritizes QinHeng CH34x VID/PIDs (`0x1A86:0x7523/5523/7522/55D3/55D4`), excludes Raspberry Pi onboard UARTs (`/dev/ttyAMA*`, `/dev/ttyS*`), and probes `*IDN?` for `"OWON"`.
  2. `PowerSupply.connect()` queries `*IDN?` (`verify_identity=True`), switches limits if model matches `KNOWN_MODELS`, and sends `SYSTem:REMote` (`enter_remote_mode=True`). **Output terminals remain OFF on connect.**
- **Safety & Protection**:
  - `DeviceLimits` enforces `0.0–60.0 V`, `0.0–10.0 A`, `<= 300.0 W` on setpoints (`set_voltage`, `set_current_limit`, `configure`) and before `output_on()`.
  - `configure(V, I)` queries current setpoints and orders writes so intermediate `V * I` never exceeds `300 W`.
  - OVP (`VOLT:LIM`, `0–61.0 V`) and OCP (`CURR:LIM`, `0–10.1 A`) are strictly separate from `VOLT` and `CURR`.
  - `disconnect(safe_shutdown=True)` sends `OUTP OFF` and `SYSTem:LOCal`.

### 3.2 Electronic Load (`Load REA/atorch/`)
- **Layering**: `HIDTransport` implementations (`transport.py`: `LinuxHidrawTransport`, `WindowsHIDTransport`, `HidApiTransport`, `LibUSBTransport`, `MockHIDTransport`) -> binary `protocol.py` (`<10I` LE telemetry, `>11f` BE settings) -> `ElectronicLoad` (`electronic_load.py`) + `ProtectionManager` (`protection.py`) + `MonitorThread` (`monitor.py`) + `DataLogger` (`data_logger.py`).
- **Connection Procedure**:
  1. `create_transport(backend="auto")` on Linux prefers `LinuxHidrawTransport` (`/sys/class/hidraw` + `/dev/hidraw*`, zero external dependencies) for `VID=0x0483`, `PID=0x5750`, falling back to `hidapi` or `libusb`. On Windows uses `WindowsHIDTransport` (`hid.dll`).
  2. `ElectronicLoad.connect(ensure_output_off=True)` flushes RX, polls `0x05` telemetry (`get_measurements()`) and `0x03` settings (`get_settings()`), and forces `output_off(verify=True)` if load was active.
- **Safety & Protection**:
  - Rated limits: `2.0–200.0 V` (`start_voltage_v = 2.0`), `0.2–20.0 A` (validation allows `0.0–20.0 A`), `180 W` max (`0–36 V`), derated to `60 W` (`36–80 V`) and `45 W` (`80–200 V`).
  - `set_mode()` forces `output_off` before mode switch (`0x47` CC, `0x48` CV, `0x49` CR, `0x4A` CP). Extended modes (`0x4B–0x50`) are blocked unless `allow_extended_modes=True`. Dynamic/Pulse/LED modes raise `UnsupportedModeError`.
  - Protection thresholds (`0x29` UVP, `0x2A` OVP, `0x2B` Full-I cutoff, `0x2C` OCP, `0x2D` OPP, `0x2E` Ext OTP, `0x2F` MOS OTP, `0x31` discharge timer) are written as BE `float32` and read back via `0x03` when `verify_state_changes=True`.

### 3.3 BQ76952 EVM (`BQS REA/`)
- **Layering**: `BaseI2CTransport` (`I2CTransport` / `MockI2CTransport`) -> `protocol/` (`CommandEngine`, `SubcommandEngine`, `RegisterEngine`, `DataMemoryEngine`, `crc.py`, `checksum.py`, `codecs.py`) -> `BQ76952` device facade -> `bms/` domain services (`VoltageMonitor`, `CurrentMonitor`, `PowerMonitor`, `TemperatureMonitor`, `FETController`, `ProtectionMonitor`, `BalancingController`, `DataMemoryManager`, `ConfigurationManager`, `CalibrationManager`, `DiagnosticManager`, `MonitoringService`, `TelemetryDataLogger`) -> `api/` (FastAPI/WebSocket) & `cli.py`.
- **Connection & Safety Model**:
  - `I2CTransport` opens `/dev/i2c-<bus>` via `smbus2.SMBus` and uses `smbus2.i2c_rdwr` Repeated Start for all reads/writes (supporting 36-byte MAC blocks and CRC-8 byte interleaving).
  - Starts in `READ_ONLY_MODE` (`write_mode_enabled=False`); mutating actions require `enable_write_mode(True)`.
  - Every DM edit runs inside `BQ76952.config_update()` (`0x009A SLEEP_DISABLE` + `0x0090 SET_CFGUPDATE`, `try ... finally` `0x0092 EXIT_CFGUPDATE`), validates min/max bounds against `bq76952_spec_map.json`, and performs readback verification.
  - `.gg.csv` imports automatically create a pre-write backup snapshot before applying diffs.

---

## 4. Unit Conventions & Current Sign Conventions

| Quantity | Charge REA Native | Load REA Native | BQS REA Native | BMS Studio Standardized |
|---|---|---|---|---|
| Voltage | `V` (`float`) | `V` (`float`) | Cell: `mV` (`int`), Stack/PACK/LD: `userV` (`1 mV` or `10 mV` -> `mV` & `V` in `VoltageTelemetry`) | **`V`** (with `mV` preserved in diagnostics/cell displays) |
| Current | `A` (`float >= 0`, sourcing into pack) | `A` (`float >= 0` normally, `sign_flags & 0x80` supported) | `mA` & `A` (`CC2`: `+` = charging, `-` = discharging) | **`A`**; **Pack/BMS sign: `+` = Charging, `-` = Discharging**. Instrument local current: Charger `>= 0 A`, Load `>= 0 A` sinking magnitude (pack-signed equivalent `-load.current_a`). |
| Power | `W` (`float`) | `W` (`float`) | Application-derived `W` (`stack_v * current_a`; signed) | **`W`** (`+` charging, `-` discharging at pack; instrument magnitude on charger/load) |
| Resistance | N/A | `Ω` (`float`, open circuit `~9999.991 Ω`) | Interconnect `mΩ` (DM config) | **`Ω`** |
| Temperature | Boolean `otp_tripped` only | `°C` (`cpu_temp_c`, `mos_temp_c`, `ntc_temp_c` = `None` when `<= -30.0 °C`) | `0.1 K` -> `°C` (`raw * 0.1 - 273.15` or `-273.2` compatible; `None` when pin is ADCIN/disabled) | **`°C`** (`None` when sensor disconnected or disabled) |
| Capacity / Energy | N/A | `mAh` (`capacity_ah` property), `Wh` | `DASTATUS6` (`userAh`), app `SOCEstimator` (`mAh`, `%`) | **`Ah`** / **`Wh`** |
| Time | `datetime` | `datetime` (UTC) | `timestamp_utc` (`float`), `monotonic_s` (`float`) | **UTC ISO/epoch** for logs, **monotonic `s`** for intervals |

---

## 5. Communication Latency & Polling Budget

1. **OWON SPE6103 (`Charge REA`)**:
   - Hardcoded `100 ms` inter-command pacing (`ComAgent.WriteDelay`/`ReadDelay`).
   - Single `MEASure:ALL:INFO?` poll takes `~105–130 ms`. Polling `MEASure:ALL:INFO?` + `OUTP?` takes `~210–250 ms`.
   - `set_voltage()` / `set_current_limit()` executes 2 serial commands (`~220 ms`); `configure(V, I)` executes 4 commands (`~430 ms`); `get_status()` executes 6 commands (`~650 ms`).
   - **Design implication**: Fast telemetry loop should poll `MEASure:ALL:INFO?` (and `OUTP?`) at `1–2 Hz` (`0.5–1.0 s`), refreshing setpoints/OVP/OCP less frequently or immediately after writes.
2. **Atorch DL24P (`Load REA`)**:
   - Observed USB HID response latency is `2–3 ms` when writes are spaced by `write_delay_s = 0.06 s` (`60 ms`).
   - Vendor app polls `0x05` and `0x03` alternately every `500 ms` (`1 Hz` each).
   - **Design implication**: `0x05` telemetry + periodic `0x03` settings readback sustains `2–5 Hz` comfortably, and `emergency_stop()` sends `0x25 [0]` with `20 ms` retries.
3. **BQ76952 EVM (`BQS REA`)**:
   - Burst read `0x14..0x39` (38 bytes) + `0x3A` (2 bytes) + `0x7F` (1 byte) + Safety/PF/Alarm registers at `100 kHz` I²C takes `< 15 ms` total.
   - Temperature registers `0x68..0x7B` (20 bytes burst) take `< 5 ms`.
   - MAC subcommands (`0x0083..0x0087` balancing, `0x0057` MfgStatus) require `2–10 ms` polling each; `SET_CFGUPDATE` takes up to `250 ms`; `EXIT_CFGUPDATE` takes up to `1200 ms`!
   - **Design implication**: Keep fast BMS poll (`voltages`, `current`, `FET status`, `protections`) at `2–5 Hz`, medium poll (`temperatures`, `balancing`) at `1 Hz`, slow/DM reads on demand or `0.2 Hz`. Never run `CONFIG_UPDATE` during an active charge/discharge test!

---

## 6. Known Limitations, Discrepancies & Refactoring / Adapter Notes

1. **Package Name Collision (`python_controller`)**:
   - Both `Charge REA/python_controller` and `Load REA/atorch/python_controller` share the top-level Python package name `python_controller`.
   - `Charge REA/python_controller/*.py` uses absolute imports (`from python_controller...`), whereas `Load REA/atorch/python_controller/*.py` uses exclusively relative imports (`from .xyz...`) except `main.py`.
   - **Adapter Strategy**: Do **not** modify either backend. Load `Charge REA/python_controller` normally (or under controlled import lock) and load `Load REA/atorch/python_controller` under a dedicated alias package name (`atorch_backend`) via `importlib.util.spec_from_file_location`. This completely eliminates namespace collisions in both source execution and PyInstaller bundles.
2. **`Load REA` Mode Switching & Safety Side Effects**:
   - Calling `ElectronicLoad.set_current()` without being in `CC` mode raises `SafetyViolationError`; calling `set_mode()` turns load output OFF. `LoadAdapter` will manage mode transitions cleanly and enforce `output_off` prior to mode switches.
   - `Load REA` `get_measurements()` does not expose explicit latched trip flags from the DL24P packet (when a hardware trip occurs, `output_enabled` becomes `False`). `LoadAdapter.get_protection_status()` must combine settings thresholds with `ProtectionManager` / `output_enabled` transition diagnostics cleanly.
3. **`Charge REA` Lack of Built-In Mock Transport**:
   - Unlike `Load REA` (`MockHIDTransport`) and `BQS REA` (`MockI2CTransport`), `Charge REA` has no built-in simulator class (its tests mock `serial.Serial`).
   - **Adapter Strategy**: Implement a stateful `MockSerialPort` / `MockCharger` in `bms_studio/hal/mock_devices.py` and `simulation/charger_simulator.py` that speaks exact OWON SPE6103 SCPI (`*IDN?`, `OUTP`, `VOLT`, `CURR`, `VOLT:LIM`, `CURR:LIM`, `MEASure:ALL:INFO?`, `SYSTem:REMote/LOCal`) so the real `PowerSupply` + `ProtocolHandler` code paths can even be exercised against simulated serial if desired, alongside clean simulation mode!
4. **`BQS REA` Data Memory Raw Step Units & `0x0097` Bit Order Discrepancy**:
   - In `BQS REA/docs/bq76952_spec_map.json`, DM protection parameters store `scale = 1.0` with raw step units (`50.6 mV` for CUV/COV, `3.3 ms` for CUV/COV/OCC/OCD1/OCD2 delays, `2 mV` across sense resistor for OCC/OCD1/OCD2, LUT index `0..15` for SCD, `15 us` for SCD delay). `BQ76952Adapter` will convert cleanly between engineering units (`V`, `A`, `ms`, `°C`) and BQ76952 step units (explicitly noting configured `sense_resistor_mohm`, default `1.0 mΩ`), and read back actual quantized values after write!
   - **Audit Finding (`0x0097 FET_CONTROL` bit order)**: `BQS REA/bms_backend/bms/fet_controller.py` and `mock_transport.py` map `Bit 0=DSG_OFF, Bit 1=PDSG_OFF, Bit 2=CHG_OFF, Bit 3=PCHG_OFF`, whereas `BQS REA/docs/register_map.md` & `bq76952_spec_map.json` document `bit3=PDSG_OFF, bit2=DSG_OFF, bit1=PCHG_OFF, bit0=CHG_OFF` (matching TI `SLUUBY2B`). **Mitigation**: For routine FET control in `BQ76952Adapter`, prefer unambiguous MAC subcommands `0x0095 ALL_FETS_OFF`, `0x0096 ALL_FETS_ON`, `0x0094 CHG_PCHG_OFF`, `0x0093 DSG_PDSG_OFF`, and `0x0022 FET_ENABLE`, and clearly flag individual `0x0097` host override bit masking for hardware verification against the target EVM silicon.
5. **FastAPI Dependencies in `BQS REA`**:
   - `BQS REA/pyproject.toml` lists `fastapi`, `uvicorn`, `websockets` (for `bms_backend/api/`). Importing `bms_backend.device`, `bms_backend.bms`, `bms_backend.protocol`, and `bms_backend.transport` directly does **not** trigger FastAPI imports unless `bms_backend.api` is imported. BMS Studio imports only the device/bms/transport/utilities packages and does not start any web server.
6. **Dependency Compatibility (Python 3.11+ ARM64)**:
   - Core runtime dependencies required across all 3 backends + BMS Studio GUI: `pyserial>=3.5`, `smbus2>=0.4.3`, `PyYAML>=6.0.1`, `pydantic>=2.6.0`, `PySide6>=6.6`, `pyqtgraph>=0.13.3`, `numpy>=1.26`. No conflicting version constraints exist across the three `requirements.txt` files.
