"""Main PySide6 desktop window orchestrating BMS Studio's 5-step operational workflow."""

from __future__ import annotations

from pathlib import Path
from typing import List

from PySide6.QtCore import Qt
from PySide6.QtGui import QCloseEvent
from PySide6.QtWidgets import (
    QButtonGroup,
    QFrame,
    QHBoxLayout,
    QLabel,
    QMainWindow,
    QMessageBox,
    QPushButton,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from bms_studio.core.application_manager import ApplicationManager
from bms_studio.core.system_snapshot import SystemSnapshot
from bms_studio.core.test_engine import TestState
from bms_studio.ui.configuration_page import ConfigurationPage
from bms_studio.ui.connection_page import ConnectionPage
from bms_studio.ui.diagnostics_page import DiagnosticsPage
from bms_studio.ui.execution_page import ExecutionPage
from bms_studio.ui.qt_bridge import TelemetryQtBridge
from bms_studio.ui.safety_bar import SafetyBar
from bms_studio.ui.test_setup_page import TestSetupPage
from bms_studio.ui.visualization_page import VisualizationPage


class MainWindow(QMainWindow):
    """Primary native Linux/desktop GUI shell for BMS Studio."""

    def __init__(self, app_mgr: ApplicationManager, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.app_mgr = app_mgr
        self.setWindowTitle("BMS Studio — Integrated Battery Management & Testing Platform")
        self.resize(1380, 860)
        self.setMinimumSize(1100, 700)

        central = QWidget()
        self.setCentralWidget(central)
        outer = QVBoxLayout(central)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)

        # Always-visible Global Safety Bar pinned across top
        self.safety_bar = SafetyBar(self.app_mgr)
        outer.addWidget(self.safety_bar)

        body = QHBoxLayout()
        body.setContentsMargins(0, 0, 0, 0)
        body.setSpacing(0)
        outer.addLayout(body, 1)

        # Left workflow sidebar
        sidebar = QFrame()
        sidebar.setObjectName("Sidebar")
        sidebar.setFixedWidth(225)
        sb_lay = QVBoxLayout(sidebar)
        sb_lay.setContentsMargins(10, 14, 10, 14)
        sb_lay.setSpacing(6)

        lbl_wf = QLabel("TEST WORKFLOW")
        lbl_wf.setStyleSheet("font-size: 11px; font-weight: 700; color: #64748b; padding: 0 6px;")
        sb_lay.addWidget(lbl_wf)

        self.nav_group = QButtonGroup(self)
        self.nav_group.setExclusive(True)
        self.nav_buttons: List[QPushButton] = []

        nav_labels = [
            "0. Connect Instruments",
            "1. Battery & Protection",
            "2. Test Setup & Gate",
            "3. Live Test Execution",
            "4. Charts & Replay",
            "5. Diagnostics & Tools",
        ]
        for idx, text in enumerate(nav_labels):
            btn = QPushButton(text)
            btn.setObjectName("NavButton")
            btn.setCheckable(True)
            btn.clicked.connect(lambda _chk=False, i=idx: self.switch_page(i))
            self.nav_group.addButton(btn, idx)
            self.nav_buttons.append(btn)
            sb_lay.addWidget(btn)

        sb_lay.addStretch(1)

        self.lbl_sidebar_note = QLabel(
            "Target: Raspberry Pi 5 (aarch64)\nSafety Shield: ARMED\nMutual Exclusion: ACTIVE"
        )
        self.lbl_sidebar_note.setStyleSheet(
            "color: #64748b; font-size: 11px; background-color: #0e131a; border: 1px solid #1e293b; border-radius: 6px; padding: 8px;"
        )
        sb_lay.addWidget(self.lbl_sidebar_note)
        body.addWidget(sidebar)

        # Central multi-page workflow stack
        self.stack = QStackedWidget()
        body.addWidget(self.stack, 1)

        self.connection_page = ConnectionPage(self.app_mgr)
        self.configuration_page = ConfigurationPage(self.app_mgr)
        self.test_setup_page = TestSetupPage(self.app_mgr)
        self.execution_page = ExecutionPage(self.app_mgr)
        self.visualization_page = VisualizationPage(self.app_mgr)
        self.diagnostics_page = DiagnosticsPage(self.app_mgr)

        self.stack.addWidget(self.connection_page)
        self.stack.addWidget(self.configuration_page)
        self.stack.addWidget(self.test_setup_page)
        self.stack.addWidget(self.execution_page)
        self.stack.addWidget(self.visualization_page)
        self.stack.addWidget(self.diagnostics_page)

        # Thread-safe signal bridge from background managers -> Qt main thread
        self.qt_bridge = TelemetryQtBridge(self)
        self.qt_bridge.snapshot_received.connect(self._on_snapshot)
        self.qt_bridge.event_received.connect(self.execution_page.append_event)
        self.qt_bridge.state_changed.connect(self._on_state_changed)

        self.app_mgr.telemetry.subscribe(self.qt_bridge.on_snapshot)
        self.app_mgr.events.subscribe(self.qt_bridge.on_event)
        self.app_mgr.test_engine.subscribe_state(self.qt_bridge.on_state)

        # Cross-page workflow triggers
        self.connection_page.step0_readiness_changed.connect(self._on_step0_changed)
        self.configuration_page.configuration_applied.connect(self._on_config_applied)
        self.test_setup_page.proceed_to_execution_requested.connect(lambda: self.switch_page(3))
        self.execution_page.open_visualization_requested.connect(self._on_open_visualization)
        self.safety_bar.estop_triggered.connect(lambda: self.switch_page(3))

        self.switch_page(0)
        self._on_snapshot(self.app_mgr.telemetry.get_latest())

    def switch_page(self, index: int) -> None:
        if 0 <= index < self.stack.count():
            self.stack.setCurrentIndex(index)
            self.nav_buttons[index].setChecked(True)
            if index == 2:
                self.test_setup_page.refresh_checklist()
            elif index == 4:
                self.visualization_page.refresh_saved_tests()

    def _on_step0_changed(self, ready: bool) -> None:
        self.test_setup_page.refresh_checklist()
        if ready:
            self.configuration_page.refresh_validation_table()

    def _on_config_applied(self, success: bool) -> None:
        self.visualization_page.plots.set_thresholds(
            self.app_mgr.active_battery,
            self.app_mgr.active_protection,
        )
        self.test_setup_page.refresh_checklist()

    def _on_open_visualization(self, csv_path_str: str) -> None:
        self.switch_page(4)
        st = self.app_mgr.test_engine.state
        if st in (TestState.RUNNING, TestState.PAUSING, TestState.PAUSED):
            self.visualization_page.set_replay_mode(False)
        elif csv_path_str and Path(csv_path_str).exists():
            self.visualization_page.load_csv_file(Path(csv_path_str))

    def _on_state_changed(self, state_str: str) -> None:
        self.execution_page.update_state(state_str)
        self.test_setup_page.refresh_checklist()

    def _on_snapshot(self, snap: SystemSnapshot) -> None:
        self.safety_bar.update_snapshot(snap)
        self.configuration_page.update_snapshot(snap)
        self.execution_page.update_snapshot(snap)
        self.visualization_page.update_snapshot(snap)

    def closeEvent(self, event: QCloseEvent) -> None:
        st = self.app_mgr.test_engine.state
        if st in (TestState.RUNNING, TestState.PAUSING, TestState.PAUSED):
            ans = QMessageBox.question(
                self,
                "Test In Progress",
                "A battery test is currently running. Stop test cleanly and safely de-energize all instruments before closing?",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            )
            if ans != QMessageBox.StandardButton.Yes:
                event.ignore()
                return
        self.app_mgr.telemetry.unsubscribe(self.qt_bridge.on_snapshot)
        self.app_mgr.events.unsubscribe(self.qt_bridge.on_event)
        self.app_mgr.shutdown()
        event.accept()
