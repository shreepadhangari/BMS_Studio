# Raspberry Pi 5 Setup & Packaging Guide (`aarch64`)

BMS Studio is engineered for **Raspberry Pi 5** running **Raspberry Pi OS (64-bit `aarch64`)** with Python 3.11+.

## 1. Enable Hardware Permissions & Interfaces (Run Once on Raspberry Pi 5)

Execute the included setup script inside `BMS_Studio/packaging/`:

```bash
chmod +x packaging/setup_rpi5_permissions.sh
./packaging/setup_rpi5_permissions.sh
sudo reboot
```

This script performs:

1. Installs required apt system packages (`python3-pyqt6`/`libegl1`/`libxcb-cursor0`, `i2c-tools`, `libhidapi-hidraw0`, `libusb-1.0-0`, desktop integration utilities).
2. Enables ARM I2C in `/boot/firmware/config.txt` (`dtparam=i2c_arm=on`) and `i2c-dev` kernel module.
3. Adds `$USER` to `dialout`, `i2c`, and `plugdev` groups.
4. Installs `/etc/udev/rules.d/99-bms-studio.rules` granting non-root access to:
   - Atorch DL24P USB HID (`VID 0x0483`, `PID 0x5750`, `/dev/hidraw*`)
   - CH340/CH341 USB-serial (`/dev/ttyUSB*`, `VID 0x1A86`)

Verify hardware visibility after reboot:

```bash
i2cdetect -y 1          # Should show 0x08 (BQ76952 EVM)
ls -l /dev/ttyUSB*      # Should show CH34x for OWON SPE6103
ls -l /dev/hidraw*      # Should show HID raw node for Atorch DL24P
```

## 2. Install Python Environment & Dependencies

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install --upgrade pip
pip install -r BMS_Studio/requirements.txt
```

Note on Qt6 (`PySide6`) on Raspberry Pi OS 64-bit: `PySide6` official Linux `aarch64` wheels work directly on Bookworm/Trixie; ensure `libxcb-cursor0` and OpenGL/EGL libraries are installed (`setup_rpi5_permissions.sh` handles this).

## 3. Build Standalone Native Application (PyInstaller on Raspberry Pi 5)

**Important:** PyInstaller builds are architecture-specific. You MUST run the build script directly on a Raspberry Pi 5 (`aarch64` Linux) to produce a Raspberry Pi executable bundle:

```bash
cd BMS_Studio
chmod +x packaging/build_rpi5.sh packaging/install_desktop_shortcut.sh
./packaging/build_rpi5.sh
```

The bundle outputs to `BMS_Studio/dist/BMS_Studio/BMS_Studio`.

## 4. Install Double-Clickable Desktop Application Icon

```bash
./packaging/install_desktop_shortcut.sh
```

This creates:

- `~/.local/share/applications/bms-studio.desktop`
- `~/Desktop/BMS Studio.desktop` (marked trusted executable when Desktop exists)
- Icon registered in `~/.local/share/icons/hicolor/scalable/apps/bms-studio.svg`

You can then double-click **BMS Studio** directly from the Raspberry Pi OS desktop or application menu!

## 5. Persistent Data Directories (Preserved Across Rebuilds)

Following Linux XDG conventions, BMS Studio stores user data outside the application bundle:

- Config / Profiles: `~/.config/bms_studio/`
- Test CSV Logs / Metadata: `~/.local/share/bms_studio/tests/`
- Application Logs: `~/.local/share/bms_studio/logs/`
- `.gg.csv` Backups: `~/.local/share/bms_studio/backups/`
- ML Plugins: `~/.local/share/bms_studio/models/plugins/`
