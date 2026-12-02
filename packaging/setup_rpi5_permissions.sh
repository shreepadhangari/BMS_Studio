#!/usr/bin/env bash
# Configure Raspberry Pi 5 OS permissions, I2C, Qt6 libs, and udev rules for BMS Studio.

set -euo pipefail

if [[ "$(uname -s)" != "Linux" ]]; then
    echo "ERROR: This script is intended for Raspberry Pi OS / Debian Linux."
    exit 1
fi

TARGET_USER="${SUDO_USER:-$USER}"
echo "Configuring Raspberry Pi 5 hardware permissions for user: ${TARGET_USER}"

echo "[1/5] Installing required system packages..."
sudo apt-get update
sudo apt-get install -y \
    i2c-tools \
    python3-smbus \
    libhidapi-hidraw0 \
    libusb-1.0-0 \
    libxcb-cursor0 \
    libegl1 \
    libgl1 \
    libxkbcommon-x11-0 \
    desktop-file-utils

echo "[2/5] Enabling I2C bus in Raspberry Pi firmware config..."
BOOT_CFG="/boot/firmware/config.txt"
[[ -f "${BOOT_CFG}" ]] || BOOT_CFG="/boot/config.txt"
if [[ -f "${BOOT_CFG}" ]]; then
    if ! grep -Eq '^\s*dtparam=i2c_arm=on' "${BOOT_CFG}"; then
        echo "dtparam=i2c_arm=on" | sudo tee -a "${BOOT_CFG}" >/dev/null
    fi
else
    echo "WARNING: Raspberry Pi boot config.txt not found; ensure i2c_arm=on manually."
fi

echo "i2c-dev" | sudo tee /etc/modules-load.d/bms-studio-i2c.conf >/dev/null
sudo modprobe i2c-dev 2>/dev/null || true

echo "[3/5] Adding ${TARGET_USER} to dialout, i2c, and plugdev groups..."
for grp in dialout i2c plugdev; do
    if getent group "${grp}" >/dev/null; then
        sudo usermod -aG "${grp}" "${TARGET_USER}"
    fi
done

echo "[4/5] Installing udev rules (/etc/udev/rules.d/99-bms-studio.rules)..."
sudo tee /etc/udev/rules.d/99-bms-studio.rules >/dev/null <<'EOF'
# Atorch DL24P Programmable Electronic Load (USB HID VID 0x0483, PID 0x5750)
SUBSYSTEM=="hidraw", ATTRS{idVendor}=="0483", ATTRS{idProduct}=="5750", MODE="0660", GROUP="plugdev", TAG+="uaccess"
SUBSYSTEM=="usb", ATTRS{idVendor}=="0483", ATTRS{idProduct}=="5750", MODE="0660", GROUP="plugdev", TAG+="uaccess"

# OWON SPE6103 Programmable DC Charger (CH340 / CH341 USB-Serial VID 0x1A86)
SUBSYSTEM=="tty", ATTRS{idVendor}=="1a86", ATTRS{idProduct}=="7523", MODE="0660", GROUP="dialout", TAG+="uaccess"
SUBSYSTEM=="tty", ATTRS{idVendor}=="1a86", ATTRS{idProduct}=="5523", MODE="0660", GROUP="dialout", TAG+="uaccess"
EOF

echo "[5/5] Reloading udev rules..."
sudo udevadm control --reload-rules
sudo udevadm trigger

echo ""
echo "Raspberry Pi 5 setup complete."
echo "Please REBOOT your Raspberry Pi 5 so group memberships and I2C firmware settings take effect:"
echo "  sudo reboot"
