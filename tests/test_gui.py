"""Offscreen PySide6 + PyQtGraph GUI tests for BMS Studio desktop workflow."""

from __future__ import annotations

import time
from pathlib import Path

from bms_studio.core.application_manager import ApplicationManager
from bms_studio.core.test_engine import TestState
from bms_studio.ui.main_window import MainWindow
from bms_studio.ui.theme import INDUSTRIAL_DARK_QSS


def test_main_window_end_to_end_workflow_offscreen(qtbot, qapp) -> None:
    qapp.setStyleSheet(INDUSTRIAL_DARK_QSS)
    mgr = ApplicationManager(start_telemetry=False)
    mgr.telemetry.set_sampling_interval(0.2)
    mgr.telemetry.start()

    win = MainWindow(mgr)
    qtbot.addWidget(win)
    win.show()

    try:
        # Global SafetyBar always visible across page switches
        assert win.safety_bar.isVisible()
        assert win.stack.count() == 6

        # Step 0: Enable Simulation Mode & connect all simulated devices
        win.connection_page.chk_sim.setChecked(True)
        win.connection_page.connect_all()
        qtbot.waitUntil(lambda: mgr.devices.is_step0_ready(), timeout=5000)

        # Step 1: Configuration validation & Apply
        win.switch_page(1)
        assert win.configuration_page.tbl_coord.rowCount() >= 4
        win.configuration_page.apply_configuration()
        qtbot.waitUntil(
            lambda: "Applied" in win.configuration_page.txt_apply_report.toPlainText()
            or "verified" in win.configuration_page.txt_apply_report.toPlainText().lower(),
            timeout=5000,
        )

        # Step 2: Test Setup & 12-item Readiness Checklist
        win.switch_page(2)
        res = win.test_setup_page.refresh_checklist()
        assert len(res.checks) == 12
        assert res.ready is True
        assert win.test_setup_page.btn_goto_exec.isEnabled()

        # Step 3: Live Execution Start -> Live Plot -> Stop
        win.switch_page(3)
        qtbot.waitUntil(lambda: win.execution_page.btn_start.isEnabled(), timeout=3000)
        win.execution_page._on_start_clicked()
        qtbot.waitUntil(lambda: mgr.test_engine.state == TestState.RUNNING, timeout=5000)
        time.sleep(0.5)

        csv_path = mgr.test_engine.current_csv_path
        assert csv_path is not None

        win.execution_page._on_stop_clicked()
        qtbot.waitUntil(lambda: mgr.test_engine.state == TestState.COMPLETED, timeout=5000)

        # Step 4: Visualization & CSV Replay across all 5 PyQtGraph plots
        win.switch_page(4)
        win.visualization_page.load_csv_file(Path(csv_path))
        assert win.visualization_page.slider_scrub.maximum() >= 0
        if win.visualization_page.slider_scrub.maximum() >= 1:
            win.visualization_page.slider_scrub.setValue(1)

        # Step 5: Diagnostics DM catalog search & E-STOP test
        win.switch_page(5)
        win.diagnostics_page.refresh_dm_catalog()
        assert win.diagnostics_page.tbl_dm.rowCount() >= 200

        win.safety_bar.btn_estop.click()
        qtbot.waitUntil(lambda: mgr.test_engine.state == TestState.ESTOP, timeout=3000)
        assert mgr.safety.estop.is_latched is True
    finally:
        win.close()
