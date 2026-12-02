#!/usr/bin/env bash
# Install double-clickable .desktop shortcut for BMS Studio on Raspberry Pi OS / Linux.

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
APP_ROOT="$(cd "${SCRIPT_DIR}/.." && pwd)"

ICON_SRC="${APP_ROOT}/packaging/bms_studio.svg"
ICON_DST_DIR="${HOME}/.local/share/icons/hicolor/scalable/apps"
APP_MENU_DIR="${HOME}/.local/share/applications"

mkdir -p "${ICON_DST_DIR}" "${APP_MENU_DIR}"
cp "${ICON_SRC}" "${ICON_DST_DIR}/bms-studio.svg"

DIST_BIN="${APP_ROOT}/dist/BMS_Studio/BMS_Studio"
if [[ -x "${DIST_BIN}" ]]; then
    EXEC_CMD="\"${DIST_BIN}\""
    WORK_DIR="${APP_ROOT}/dist/BMS_Studio"
else
    PYTHON_BIN="$(command -v python3)"
    EXEC_CMD="${PYTHON_BIN} \"${APP_ROOT}/main.py\""
    WORK_DIR="${APP_ROOT}"
    echo "NOTE: Bundled binary not built yet; pointing launcher to source entrypoint (${APP_ROOT}/main.py)."
fi

DESKTOP_FILE="${APP_MENU_DIR}/bms-studio.desktop"
cat > "${DESKTOP_FILE}" <<EOF
[Desktop Entry]
Version=1.0
Type=Application
Name=BMS Studio
GenericName=Battery Management & Testing Platform
Comment=Control and monitor OWON Charger, Atorch Load, and TI BQ76952 EVM
Exec=${EXEC_CMD}
Path=${WORK_DIR}
Icon=bms-studio
Terminal=false
Categories=Science;Electronics;Engineering;Utility;
StartupNotify=true
EOF

chmod +x "${DESKTOP_FILE}"

if [[ -d "${HOME}/Desktop" ]]; then
    cp "${DESKTOP_FILE}" "${HOME}/Desktop/BMS Studio.desktop"
    chmod +x "${HOME}/Desktop/BMS Studio.desktop"
    if command -v gio >/dev/null 2>&1; then
        gio set "${HOME}/Desktop/BMS Studio.desktop" metadata::trusted true 2>/dev/null || true
    fi
    echo "Desktop shortcut installed at: ${HOME}/Desktop/BMS Studio.desktop"
fi

if command -v update-desktop-database >/dev/null 2>&1; then
    update-desktop-database "${APP_MENU_DIR}" 2>/dev/null || true
fi

echo "Application launcher registered at: ${DESKTOP_FILE}"
