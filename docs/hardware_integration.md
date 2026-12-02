# Hardware Integration Reference

BMS Studio connects to three benchtop instruments via dedicated HAL adapters. Hardware verification status is tracked per operation in [device_capability_matrix.md](device_capability_matrix.md).

## 1. Programmable DC Charger — OWON SPE6103 (`Charge REA`)

- **Adapter:** `bms_studio.hal.charger_adapter.ChargerAdapter`
- **Transport:** USB-serial CH34x (`VID 0x1A86`) at `115200 baud`, `8N1`, LF terminator, `100 ms` minimum command delay, exclusive port lock.
- **Discovery Rule:** Scans serial ports prioritizing CH34x adapters and excludes Raspberry Pi onboard UART `/dev/ttyAMA*`.
- **Capabilities:**
  - Output voltage `0–60 V`, current `0–10 A`, power `300 W` (`61 V` max OVP, `10.1 A` max OCP).
  - SCPI `MEASure:ALL:INFO?` single-transaction readback (voltage, current, power, mode, OVP/OCP status).
  - Remote lock / local key unlock cleanly released on disconnect.
- **Limitation:** OWON SPE6103 firmware exposes no SCPI over-temperature setpoint register; OTP is internal-only.

## 2. Programmable Electronic Load — Atorch DL24P (`Load REA/atorch`)

- **Adapter:** `bms_studio.hal.load_adapter.ElectronicLoadAdapter`
- **Transport:** 64-byte USB HID (`VID 0x0483`, `PID 0x5750`), Linux primary `/dev/hidraw*` (`LinuxHidrawTransport`), with Windows/hidapi/libusb backends selectable.
- **Protocol Quirks Handled by Underlying Backend:**
  - Telemetry queries unpack little-endian `<10I`; setting reads unpack big-endian `>11f`.
  - Input defaults OFF on connect and reset.
- **Capabilities:**
  - Operating ranges: `2.0–200.0 V`, `0.2–20.0 A`, SOA-derated power (`180 W` / `60 W` / `45 W`).
  - Operating modes supported: `CC`, `CV`, `CR`, `CP` (Execution engine automates `CC`, `CV`, `CP`).
  - Protection thresholds: OVP, OCP, OPP, UVP cutoff, MOSFET OTP, External NTC OTP.
- **Limitations:** Dynamic/pulse load waveforms and direct fan RPM override are NOT supported by hardware.

## 3. Battery Management System — TI BQ76952 EVM (`BQS REA`)

- **Adapter:** `bms_studio.hal.bms_adapter.BQ76952Adapter`
- **Transport:** Linux SMBus/I2C `/dev/i2c-1` via `smbus2.i2c_rdwr` Repeated Start at default 7-bit address `0x08` (optional CRC-8 `x^8 + x^2 + x + 1`).
- **Capabilities:**
  - Direct telemetry: 16 cell voltages, Stack, Pack pin, LD pin, CC2 current, IC & TS1/TS2/TS3 thermistors.
  - FET status & control (`ALL_FETS_OFF 0x0095`, `ALL_FETS_ON 0x0096`, `CHG_PCHG_OFF 0x0094`, `DSG_PDSG_OFF 0x0093`). Note bit order `[PDSG][PCHG][DSG][CHG]` handled safely in HAL.
  - Data Memory (`0x9000..0x9FFF`) backup/restore via TI `.gg.csv` with pre-write backup and quantization discrepancy reporting (e.g. `50.6 mV` CUV/COV steps, `3.3 ms` delay steps, `2 mV` sense steps).
  - Non-destructive safety & PF fault diagnostics and explicit operator-confirmed latch clearance.
- **Wiring on Raspberry Pi 5:**
  - GPIO 2 (`SDA1`, Pin 3) -> EVM SDA
  - GPIO 3 (`SCL1`, Pin 5) -> EVM SCL
  - GND (Pin 6 or 9) -> EVM GND
  - Common ground reference; press EVM `WAKE` switch if IC is in SHUTDOWN.
