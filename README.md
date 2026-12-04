# BMS Studio

Integrated native desktop application (**PySide6 / Qt 6 + PyQtGraph**) for automated battery testing, charging, discharging, monitoring, safety supervision, state estimation, and replay.

## Integrated Hardware Backends (Preserved Untouched)

1. **Programmable DC Charger (`Charge REA/`)** — OWON SPE6103 (`0–60 V`, `0–10 A`, `300 W`, CH340 USB-serial SCPI at `115200 8N1`).
2. **Programmable Electronic Load (`Load REA/atorch/`)** — Atorch DL24P (`2–200 V`, `0.2–20 A`, `180 W / 60 W / 45 W` SOA-derated, USB HID `/dev/hidraw*`).
3. **Battery Management System (`BQS REA/`)** — Texas Instruments BQ76952 EVM (`/dev/i2c-1`, address `0x08`, Repeated-Start SMBus/I2C with optional CRC-8).

## Target Runtime

- **Hardware:** Raspberry Pi 5 (64-bit `aarch64`)
- **OS:** Raspberry Pi OS (64-bit, Debian Bookworm/Trixie)
- **Python:** 3.11+
- **UI Stack:** Native Linux Desktop (**PySide6** + **PyQtGraph**) — double-click launchable via desktop shortcut / PyInstaller bundle (`packaging/BMS_Studio.spec`).

## Quick Start (Development / Simulation)

```bash
cd BMS_Studio
python main.py --sim
```

Headless CLI utilities:

```bash
python cli.py discover
python cli.py diagnose --sim
python cli.py sim-smoke --mode CCCV_CHARGE --duration 1.5
```

Run tests:

```bash
QT_QPA_PLATFORM=offscreen pytest tests -v
```

## Documentation

- [Backend Integration Audit](docs/backend_integration_audit.md)
- [UI/UX Audit](docs/ui_ux_audit.md)
- [Design System & Themes](docs/design_system.md)
- [Device Capability Matrix](docs/device_capability_matrix.md)
- [Software Architecture](docs/software_architecture.md)
- [Hardware Integration](docs/hardware_integration.md)
- [Safety Architecture](docs/safety_architecture.md)
- [Telemetry Schema](docs/telemetry_schema.md)
- [Raspberry Pi 5 Setup](docs/raspberry_pi_setup.md)
- [User Manual](docs/user_manual.md)
