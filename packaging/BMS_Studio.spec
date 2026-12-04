# -*- mode: python ; coding: utf-8 -*-
"""PyInstaller spec for native Linux / Raspberry Pi 5 ARM64 (aarch64) distribution."""

from pathlib import Path
from PyInstaller.utils.hooks import collect_submodules

spec_dir = Path(SPECPATH).resolve()
app_root = spec_dir.parent
ws_root = app_root.parent

datas = [
    (str(app_root / "config"), "config"),
    (str(app_root / "docs"), "docs"),
    (str(app_root / "packaging" / "bms_studio.svg"), "packaging"),
    (str(app_root / "bms_studio" / "ui" / "themes" / "*.qss"), "bms_studio/ui/themes"),
    (str(app_root / "bms_studio" / "ui" / "resources" / "icons" / "*.svg"), "bms_studio/ui/resources/icons"),
    # Preserve original backends inside bundled backends/ root (matching backend_loader.py)
    (str(ws_root / "Charge REA" / "python_controller"), "backends/charge_rea/python_controller"),
    (str(ws_root / "Load REA" / "atorch" / "python_controller"), "backends/load_rea/python_controller"),
    (str(ws_root / "BQS REA" / "bms_backend"), "backends/bqs_rea/bms_backend"),
    (str(ws_root / "BQS REA" / "docs" / "bq76952_spec_map.json"), "backends/bqs_rea/docs"),
]

hiddenimports = (
    [
        "PySide6.QtSvg",
        "serial",
        "serial.tools",
        "serial.tools.list_ports",
        "smbus2",
        "yaml",
        "pydantic",
        "numpy",
        "pyqtgraph",
        "simulation",
        "simulation.battery_model",
        "simulation.charger_simulator",
        "simulation.load_simulator",
        "simulation.bms_simulator",
    ]
    + collect_submodules("bms_studio")
    + collect_submodules("simulation")
)

a = Analysis(
    [str(app_root / "main.py")],
    pathex=[str(app_root)],
    binaries=[],
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=["tkinter", "matplotlib", "fastapi", "streamlit", "uvicorn"],
    noarchive=False,
)

pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="BMS_Studio",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=False,
    disable_windowed_traceback=False,
    icon=str(app_root / "packaging" / "bms_studio.svg"),
)

coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=False,
    upx_exclude=[],
    name="BMS_Studio",
)
