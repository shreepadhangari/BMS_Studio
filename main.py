"""Native desktop entry point for BMS Studio (PySide6 + PyQtGraph)."""

from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path
from typing import List, Optional

# Ensure BMS_Studio root is importable when executed directly or double-clicked
_APP_ROOT = Path(__file__).resolve().parent
if str(_APP_ROOT) not in sys.path:
    sys.path.insert(0, str(_APP_ROOT))


def _resolve_icon_path() -> Optional[Path]:
    from bms_studio.utilities.paths import get_bundle_root

    root = get_bundle_root()
    for rel in ("packaging/bms_studio.png", "packaging/bms_studio.svg"):
        cand = root / rel
        if cand.exists():
            return cand
    return None


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="BMS Studio — Native Battery Management & Testing Platform")
    parser.add_argument("--sim", action="store_true", help="Start in Simulation Mode (mock devices)")
    parser.add_argument("--data-dir", default="", help="Override persistent BMS_STUDIO_DATA_DIR path")
    parser.add_argument("--version", action="store_true", help="Print BMS Studio version and exit")
    args, qt_args = parser.parse_known_args(argv)

    if args.version:
        from bms_studio import __version__

        print(f"BMS Studio {__version__}")
        return 0

    if args.data_dir:
        os.environ["BMS_STUDIO_DATA_DIR"] = args.data_dir

    from PySide6.QtGui import QIcon
    from PySide6.QtWidgets import QApplication

    from bms_studio.core.application_manager import ApplicationManager
    from bms_studio.ui.main_window import MainWindow
    from bms_studio.ui.theme import INDUSTRIAL_DARK_QSS

    app = QApplication([sys.argv[0], *qt_args])
    app.setApplicationName("BMS Studio")
    app.setOrganizationName("BMS Studio")
    app.setStyle("Fusion")
    app.setStyleSheet(INDUSTRIAL_DARK_QSS)

    icon_path = _resolve_icon_path()
    if icon_path is not None:
        app.setWindowIcon(QIcon(str(icon_path)))

    app_mgr = ApplicationManager(start_telemetry=True)
    if args.sim:
        app_mgr.set_simulation_mode(True)

    window = MainWindow(app_mgr)
    window.show()
    exit_code = app.exec()
    app_mgr.shutdown()
    return int(exit_code)


if __name__ == "__main__":
    raise SystemExit(main())
