#!/usr/bin/env bash
# Build native Raspberry Pi 5 (aarch64 Linux) BMS Studio distribution via PyInstaller.
# Note: Must be executed natively on Linux ARM64 (Raspberry Pi 5) for ARM64 binaries.

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
APP_ROOT="$(cd "${SCRIPT_DIR}/.." && pwd)"
ARCH="$(uname -m)"
OS_NAME="$(uname -s)"

if [[ "${OS_NAME}" != "Linux" ]]; then
    echo "ERROR: This script builds a Linux binary and must run on Raspberry Pi OS / Linux (detected: ${OS_NAME})."
    exit 1
fi

if [[ "${ARCH}" != "aarch64" && "${1:-}" != "--force" ]]; then
    echo "WARNING: Target platform is Linux ARM64 (aarch64), detected '${ARCH}'."
    echo "Run directly on Raspberry Pi 5, or pass --force for local ${ARCH} Linux testing."
    exit 1
fi

cd "${APP_ROOT}"

echo "[1/4] Verifying preserved backend directories..."
for req in \
    "../Charge REA/python_controller/__init__.py" \
    "../Load REA/atorch/python_controller/__init__.py" \
    "../BQS REA/bms_backend/__init__.py" \
    "../BQS REA/docs/bq76952_spec_map.json"; do
    if [[ ! -f "${req}" ]]; then
        echo "ERROR: Required backend asset missing: ${req}"
        exit 1
    fi
done

echo "[2/4] Verifying PyInstaller & PySide6..."
python3 -c "import PySide6, pyqtgraph, serial, smbus2, yaml, PyInstaller" || {
    echo "ERROR: Missing runtime or PyInstaller dependencies. Install BMS_Studio/requirements.txt first."
    exit 1
}

echo "[3/4] Running PyInstaller (spec: packaging/BMS_Studio.spec)..."
pyinstaller --clean --noconfirm packaging/BMS_Studio.spec

DIST_DIR="${APP_ROOT}/dist/BMS_Studio"
if [[ ! -x "${DIST_DIR}/BMS_Studio" ]]; then
    echo "ERROR: Expected executable not found at ${DIST_DIR}/BMS_Studio"
    exit 1
fi

echo "[4/4] Packaging distributable archive..."
TAR_OUT="${APP_ROOT}/dist/BMS_Studio-linux-${ARCH}.tar.gz"
tar -C "${APP_ROOT}/dist" -czf "${TAR_OUT}" "BMS_Studio"

# Optional AppImage packaging if appimagetool is available
if command -v appimagetool >/dev/null 2>&1; then
    APPDIR="${APP_ROOT}/build/BMS_Studio.AppDir"
    rm -rf "${APPDIR}"
    mkdir -p "${APPDIR}/usr/bin" "${APPDIR}/usr/share/icons/hicolor/scalable/apps"
    cp -a "${DIST_DIR}/." "${APPDIR}/usr/bin/"
    cp "${APP_ROOT}/packaging/bms_studio.svg" "${APPDIR}/bms-studio.svg"
    cp "${APP_ROOT}/packaging/bms_studio.svg" "${APPDIR}/usr/share/icons/hicolor/scalable/apps/bms-studio.svg"
    cat > "${APPDIR}/bms-studio.desktop" <<'EOF'
[Desktop Entry]
Type=Application
Name=BMS Studio
Comment=Integrated Battery Management & Testing Platform
Exec=BMS_Studio
Icon=bms-studio
Categories=Science;Electronics;Engineering;
Terminal=false
EOF
    cat > "${APPDIR}/AppRun" <<'EOF'
#!/usr/bin/env bash
HERE="$(dirname "$(readlink -f "${0}")")"
exec "${HERE}/usr/bin/BMS_Studio" "$@"
EOF
    chmod +x "${APPDIR}/AppRun"
    appimagetool "${APPDIR}" "${APP_ROOT}/dist/BMS_Studio-${ARCH}.AppImage" || true
fi

echo ""
echo "Build complete!"
echo "  Executable folder: ${DIST_DIR}/BMS_Studio"
echo "  Tarball archive:   ${TAR_OUT}"
echo "Next step: run ./packaging/install_desktop_shortcut.sh to create desktop & app-menu icons."
