"""Offscreen PySide6 + PyQtGraph GUI tests for BMS Studio desktop workflow and UI/UX."""

from __future__ import annotations

import time
from pathlib import Path

from bms_studio.core.application_manager import ApplicationManager
from bms_studio.core.test_engine import TestState
from bms_studio.ui.main_window import MainWindow
from bms_studio.ui.theme import INDUSTRIAL_DARK_QSS


def _isolated_mgr(monkeypatch, tmp_path: Path, poll_s: float = 0.2) -> ApplicationManager:
    data_dir = tmp_path / "data"
    cfg_dir = tmp_path / "config"
    monkeypatch.setenv("BMS_STUDIO_DATA_DIR", str(data_dir))
    monkeypatch.setenv("BMS_STUDIO_CONFIG_DIR", str(cfg_dir))
    mgr = ApplicationManager(start_telemetry=False)
    mgr.telemetry.set_sampling_interval(poll_s)
    mgr.telemetry.start()
    return mgr


def test_main_window_end_to_end_workflow_offscreen(qtbot, qapp, monkeypatch, tmp_path: Path) -> None:
    qapp.setStyleSheet(INDUSTRIAL_DARK_QSS)
    mgr = _isolated_mgr(monkeypatch, tmp_path)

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

        # Step 4: Visualization & CSV Replay across all telemetry charts
        win.switch_page(4)
        win.visualization_page.load_csv_file(Path(csv_path))
        assert win.visualization_page.slider_scrub.maximum() >= 0
        if win.visualization_page.slider_scrub.maximum() >= 1:
            win.visualization_page.slider_scrub.setValue(1)

        # Step 5: Diagnostics DM catalog search & immediate un-modal E-STOP
        win.switch_page(5)
        win.diagnostics_page.refresh_dm_catalog()
        assert win.diagnostics_page.tbl_dm.rowCount() >= 200

        win.safety_bar.btn_estop.click()
        qtbot.waitUntil(lambda: mgr.test_engine.state == TestState.ESTOP, timeout=3000)
        assert mgr.safety.estop.is_latched is True
    finally:
        win.close()


def test_theme_persistence_and_non_disruptive_mid_test_switch(qtbot, qapp, monkeypatch, tmp_path: Path) -> None:
    mgr = _isolated_mgr(monkeypatch, tmp_path)
    win = MainWindow(mgr)
    qtbot.addWidget(win)
    win.show()

    try:
        # Verify explicit Light & Dark switching + QSettings persistence
        win.theme.choose("Dark")
        assert qapp.property("bmsTheme") == "Dark"
        assert win.theme.tokens.is_dark is True
        assert win.btn_theme.text() == "Light"

        win.theme.choose("Light")
        assert qapp.property("bmsTheme") == "Light"
        assert win.theme.tokens.is_dark is False
        assert win.btn_theme.text() == "Dark"

        # Prepare active running test and switch themes mid-test
        win.connection_page.chk_sim.setChecked(True)
        win.connection_page.connect_all()
        qtbot.waitUntil(lambda: mgr.devices.is_step0_ready(), timeout=5000)

        win.switch_page(1)
        win.configuration_page.apply_configuration()
        qtbot.waitUntil(
            lambda: "Applied" in win.configuration_page.txt_apply_report.toPlainText()
            or "verified" in win.configuration_page.txt_apply_report.toPlainText().lower(),
            timeout=5000,
        )

        win.switch_page(3)
        win.test_setup_page.refresh_checklist()
        qtbot.waitUntil(lambda: win.execution_page.btn_start.isEnabled(), timeout=3000)
        win.execution_page._on_start_clicked()
        qtbot.waitUntil(lambda: mgr.test_engine.state == TestState.RUNNING, timeout=5000)

        writer = mgr.test_engine._csv_writer
        csv_before = mgr.test_engine.current_csv_path
        poll_before = mgr.telemetry.sampling_interval_s
        assert writer is not None and csv_before is not None

        # Pause live plot rendering while confirming CSV recording continues uninterrupted
        win.switch_page(4)
        rows_before = writer.row_count
        win.visualization_page.btn_pause_plots.click()
        assert win.visualization_page.plots.is_paused is True

        # Switch theme Light -> Dark -> Light via header toggle during active test
        win.btn_theme.click()
        assert qapp.property("bmsTheme") == "Dark"
        win.btn_theme.click()
        assert qapp.property("bmsTheme") == "Light"

        time.sleep(0.55)
        assert mgr.test_engine.state == TestState.RUNNING
        assert mgr.test_engine.current_csv_path == csv_before
        assert mgr.telemetry.sampling_interval_s == poll_before
        assert writer.row_count > rows_before

        win.execution_page._on_stop_clicked()
        qtbot.waitUntil(lambda: mgr.test_engine.state == TestState.COMPLETED, timeout=5000)
    finally:
        win.close()

    # Re-create window using same persisted config directory & verify saved Dark choice reloads
    mgr2 = ApplicationManager(start_telemetry=False)
    mgr2.telemetry.set_sampling_interval(0.2)
    win2 = MainWindow(mgr2)
    qtbot.addWidget(win2)
    try:
        win2.theme.choose("Dark")
    finally:
        win2.close()

    mgr3 = ApplicationManager(start_telemetry=False)
    win3 = MainWindow(mgr3)
    qtbot.addWidget(win3)
    try:
        assert win3.theme.preference == "Dark"
        assert qapp.property("bmsTheme") == "Dark"
    finally:
        win3.close()


def test_sidebar_collapse_mode_visibility_responsive_and_dialogs(qtbot, monkeypatch, tmp_path: Path) -> None:
    mgr = _isolated_mgr(monkeypatch, tmp_path)
    win = MainWindow(mgr)
    qtbot.addWidget(win)
    win.show()

    try:
        # Sidebar collapse / expand toggle
        assert win.sidebar.width() == 196
        win.btn_collapse.click()
        assert win.sidebar.width() == 52
        assert win.nav_buttons[0].text() == ""
        win.btn_collapse.click()
        assert win.sidebar.width() == 196
        assert "Connections" in win.nav_buttons[0].text()

        # Mode-filtered field visibility on Test Setup page
        win.switch_page(2)
        idx_cp = win.test_setup_page.cmb_op_mode.findData("CP_DISCHARGE")
        assert idx_cp >= 0
        win.test_setup_page.cmb_op_mode.setCurrentIndex(idx_cp)
        assert not win.test_setup_page.sp_target_p.isHidden()
        assert win.test_setup_page.sp_term_i.isHidden()

        idx_cccv = win.test_setup_page.cmb_op_mode.findData("CCCV_CHARGE")
        assert idx_cccv >= 0
        win.test_setup_page.cmb_op_mode.setCurrentIndex(idx_cccv)
        assert win.test_setup_page.sp_target_p.isHidden()
        assert not win.test_setup_page.sp_term_i.isHidden()

        # Modeless Settings & History dialogs
        win.open_settings()
        assert win._settings_dlg is not None and win._settings_dlg.isVisible()
        assert win._settings_dlg.cmb_theme.count() == 3
        win._settings_dlg.close()

        win.open_history()
        assert win._history_dlg is not None and win._history_dlg.isVisible()
        win._history_dlg.close()

        # Responsive sizing check across 1280x720 and 1920x1080
        for w_px, h_px in ((1280, 720), (1920, 1080)):
            win.resize(w_px, h_px)
            for page_idx in range(6):
                win.switch_page(page_idx)
                assert win.safety_bar.isVisible()
                assert win.stack.currentIndex() == page_idx
    finally:
        win.close()
