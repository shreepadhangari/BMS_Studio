"""Redesigned main workstation shell routing presentation state without altering backend logic."""

from __future__ import annotations

import time
from pathlib import Path
from typing import Dict, List, Optional

from PySide6.QtCore import QSize, Qt, QTimer
from PySide6.QtGui import QCloseEvent, QKeySequence, QShortcut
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

from bms_studio import __version__
from bms_studio.core.application_manager import ApplicationManager
from bms_studio.core.system_snapshot import SystemSnapshot
from bms_studio.core.test_engine import TestState
from bms_studio.ui.components import (
    AlertBanner,
    SafetyBar,
    SettingsDialog,
    StatusBadge,
    TestHistoryDialog,
    make_button,
    make_divider,
    standardize_forms_and_inputs,
)
from bms_studio.ui.configuration_page import ConfigurationPage
from bms_studio.ui.connection_page import ConnectionPage
from bms_studio.ui.diagnostics_page import DiagnosticsPage
from bms_studio.ui.execution_page import ExecutionPage
from bms_studio.ui.qt_bridge import TelemetryQtBridge
from bms_studio.ui.resources import get_icon
from bms_studio.ui.test_setup_page import TestSetupPage
from bms_studio.ui.themes import (
    HEADER_HEIGHT,
    ICON_MD,
    ThemeManager,
    ThemeTokens,
    refresh_table_tones,
)
from bms_studio.ui.visualization_page import VisualizationPage


class MainWindow(QMainWindow):
    """Primary native Linux desktop workstation window for BMS Studio."""

    def __init__(self, app_mgr: ApplicationManager, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self.app_mgr = app_mgr
        self.theme = ThemeManager(app_mgr.user_dirs["config_dir"], self)
        self.theme_mgr = self.theme  # Explicit alias
        self._latest: SystemSnapshot = app_mgr.telemetry.get_latest()
        self._settings_dlg: Optional[SettingsDialog] = None
        self._history_dlg: Optional[TestHistoryDialog] = None
        self._sidebar_collapsed: bool = False

        self.setWindowTitle("BMS Studio")
        self.resize(1380, 860)
        self.setMinimumSize(1040, 640)

        central = QWidget()
        self.setCentralWidget(central)
        outer = QVBoxLayout(central)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)

        # ── 1. Compact Application Header ──────────────────────────────
        header = QFrame()
        header.setObjectName("Header")
        header.setMinimumHeight(HEADER_HEIGHT)
        h_row = QHBoxLayout(header)
        h_row.setContentsMargins(14, 5, 14, 5)
        h_row.setSpacing(10)

        self.lbl_brand_icon = QLabel()
        h_row.addWidget(self.lbl_brand_icon)

        lbl_brand = QLabel("BMS Studio")
        lbl_brand.setObjectName("Brand")
        lbl_brand.setTextFormat(Qt.TextFormat.PlainText)
        h_row.addWidget(lbl_brand)

        h_row.addWidget(make_divider(vertical=True))

        self.lbl_session = QLabel("")
        self.lbl_session.setObjectName("Muted")
        self.lbl_session.setTextFormat(Qt.TextFormat.PlainText)
        h_row.addWidget(self.lbl_session, 1)

        self.mode_badge = StatusBadge("Hardware Mode", "info", show_icon=True)
        h_row.addWidget(self.mode_badge)

        self.btn_theme = make_button("Theme", variant="default", icon_name="theme_light")
        self.btn_theme.setToolTip("Toggle between Light and Dark theme (non-disruptive)")
        self.btn_theme.clicked.connect(self._toggle_theme)
        h_row.addWidget(self.btn_theme)

        self.btn_settings = make_button("Settings", variant="default", icon_name="settings")
        self.btn_settings.setToolTip("Appearance theme, file paths, and plugins (Ctrl+,)")
        self.btn_settings.clicked.connect(self.open_settings)
        h_row.addWidget(self.btn_settings)
        outer.addWidget(header)

        # ── 2. Persistent Safety and Telemetry Bar ─────────────────────
        self.safety_bar = SafetyBar(self.app_mgr)
        outer.addWidget(self.safety_bar)

        # ── 3. Unobtrusive Notification Banner ─────────────────────────
        self.alert_banner = AlertBanner()
        outer.addWidget(self.alert_banner)

        # ── 4. Collapsible Left Rail + Page Stack ──────────────────────
        body = QHBoxLayout()
        body.setContentsMargins(0, 0, 0, 0)
        body.setSpacing(0)
        outer.addLayout(body, 1)

        self.sidebar = QFrame()
        self.sidebar.setObjectName("Sidebar")
        self.sidebar.setFixedWidth(196)
        sb_lay = QVBoxLayout(self.sidebar)
        sb_lay.setContentsMargins(8, 10, 8, 8)
        sb_lay.setSpacing(3)

        self.lbl_wf = QLabel("WORKFLOW")
        self.lbl_wf.setObjectName("Caption")
        self.lbl_wf.setContentsMargins(6, 0, 0, 2)
        sb_lay.addWidget(self.lbl_wf)

        self.nav_group = QButtonGroup(self)
        self.nav_group.setExclusive(True)
        self.nav_buttons: List[QPushButton] = []
        self._nav_specs = [
            ("Connections", "connections"),
            ("BMS Setup", "battery"),
            ("Test Setup", "setup"),
            ("Execution", "run"),
            ("Visualization", "plot"),
            ("Diagnostics", "diagnostics"),
        ]
        self._nav_stage_states: Dict[int, str] = {i: "" for i in range(6)}

        for idx, (label_txt, icon_key) in enumerate(self._nav_specs):
            if idx == 5:
                sb_lay.addSpacing(8)
                sb_lay.addWidget(make_divider(vertical=False))
                sb_lay.addSpacing(6)
                self.lbl_tools = QLabel("TOOLS")
                self.lbl_tools.setObjectName("Caption")
                self.lbl_tools.setContentsMargins(6, 0, 0, 2)
                sb_lay.addWidget(self.lbl_tools)

            btn = QPushButton(label_txt)
            btn.setObjectName("NavButton")
            btn.setCheckable(True)
            btn.setIconSize(QSize(ICON_MD, ICON_MD))
            btn.setAccessibleName(label_txt)
            btn.clicked.connect(lambda _checked=False, i=idx: self.switch_page(i))
            self.nav_group.addButton(btn, idx)
            self.nav_buttons.append(btn)
            sb_lay.addWidget(btn)
            QShortcut(QKeySequence(f"Alt+{idx + 1}"), self, activated=lambda i=idx: self.switch_page(i))

        self.btn_history = QPushButton("Test History")
        self.btn_history.setObjectName("NavButton")
        self.btn_history.setIconSize(QSize(ICON_MD, ICON_MD))
        self.btn_history.setToolTip("Browse recorded CSV test logs (Ctrl+H)")
        self.btn_history.clicked.connect(self.open_history)
        sb_lay.addWidget(self.btn_history)
        QShortcut(QKeySequence("Ctrl+H"), self, activated=self.open_history)

        self.btn_side_settings = QPushButton("Settings")
        self.btn_side_settings.setObjectName("NavButton")
        self.btn_side_settings.setIconSize(QSize(ICON_MD, ICON_MD))
        self.btn_side_settings.clicked.connect(self.open_settings)
        sb_lay.addWidget(self.btn_side_settings)
        QShortcut(QKeySequence("Ctrl+,"), self, activated=self.open_settings)

        sb_lay.addStretch(1)
        sb_lay.addWidget(make_divider(vertical=False))
        self.btn_collapse = make_button("Collapse", variant="ghost", icon_name="sidebar")
        self.btn_collapse.setCheckable(True)
        self.btn_collapse.setToolTip("Collapse or expand navigation sidebar (Ctrl+B)")
        self.btn_collapse.toggled.connect(self._set_sidebar_collapsed)
        QShortcut(
            QKeySequence("Ctrl+B"),
            self,
            activated=lambda: self.btn_collapse.toggle(),
        )
        sb_lay.addWidget(self.btn_collapse)
        body.addWidget(self.sidebar)

        # Page workspace container
        self.stack = QStackedWidget()
        body.addWidget(self.stack, 1)

        self.connection_page = ConnectionPage(self.app_mgr)
        self.configuration_page = ConfigurationPage(self.app_mgr)
        self.test_setup_page = TestSetupPage(self.app_mgr)
        self.execution_page = ExecutionPage(self.app_mgr)
        self.visualization_page = VisualizationPage(self.app_mgr)
        self.diagnostics_page = DiagnosticsPage(self.app_mgr)

        for page in (
            self.connection_page,
            self.configuration_page,
            self.test_setup_page,
            self.execution_page,
            self.visualization_page,
            self.diagnostics_page,
        ):
            page.setObjectName("Workspace")
            self.stack.addWidget(page)
            standardize_forms_and_inputs(page)

        # ── 5. Bottom Status Bar ───────────────────────────────────────
        foot = self.statusBar()
        self.lbl_status_engine = QLabel("State: Disconnected")
        self.lbl_status_fresh = QLabel("Waiting for telemetry")
        self.lbl_status_rate = QLabel("Rate: — Hz")
        self.lbl_status_log = QLabel("CSV: Idle")
        for w in (self.lbl_status_engine, self.lbl_status_fresh, self.lbl_status_rate, self.lbl_status_log):
            foot.addWidget(w)
        foot.addPermanentWidget(QLabel(f"BMS Studio {__version__}"))

        # ── 6. Signal Wiring & Background Bridge ───────────────────────
        self.qt_bridge = TelemetryQtBridge(self)
        self.qt_bridge.snapshot_received.connect(self._on_snapshot)
        self.qt_bridge.event_received.connect(self.execution_page.append_event)
        self.qt_bridge.state_changed.connect(self._on_state_changed)

        self.app_mgr.telemetry.subscribe(self.qt_bridge.on_snapshot)
        self.app_mgr.events.subscribe(self.qt_bridge.on_event)
        self.app_mgr.test_engine.subscribe_state(self.qt_bridge.on_state)

        self.connection_page.step0_readiness_changed.connect(self._on_step0_changed)
        self.configuration_page.configuration_applied.connect(self._on_config_applied)
        self.test_setup_page.checklist_ready_changed.connect(self._on_readiness_changed)
        self.test_setup_page.proceed_to_execution_requested.connect(lambda: self.switch_page(3))
        self.execution_page.open_visualization_requested.connect(self._on_open_visualization)
        self.safety_bar.estop_triggered.connect(lambda: self.switch_page(3))

        self.heartbeat = QTimer(self)
        self.heartbeat.setInterval(750)
        self.heartbeat.timeout.connect(self._refresh_shell_status)
        self.heartbeat.start()

        self.theme.changed.connect(self._on_theme_changed)
        self._on_theme_changed(self.theme.tokens)
        self.switch_page(0)
        self._on_snapshot(self._latest)
        self.stack.setFocus()

    def _toggle_theme(self) -> None:
        self.theme.cycle_theme()

    def _on_theme_changed(self, tok: ThemeTokens) -> None:
        self.lbl_brand_icon.setPixmap(get_icon("studio", tok.accent, 22).pixmap(22, 22))
        resolved = self.theme.resolved_theme_name()
        self.btn_theme.setText("Dark" if resolved == "Light" else "Light")
        self.btn_theme.set_icon_name("theme_dark" if resolved == "Light" else "theme_light")

        for idx, (btn, (_name, icon_key)) in enumerate(zip(self.nav_buttons, self._nav_specs)):
            col = tok.accent if idx == self.stack.currentIndex() else tok.text_secondary
            btn.setIcon(get_icon(icon_key, col, ICON_MD))
        self.btn_history.setIcon(get_icon("history", tok.text_secondary, ICON_MD))
        self.btn_side_settings.setIcon(get_icon("settings", tok.text_secondary, ICON_MD))

        refresh_table_tones(self)
        self.visualization_page.plots.apply_theme(tok)

    def _set_sidebar_collapsed(self, collapsed: bool) -> None:
        self._sidebar_collapsed = bool(collapsed)
        self.sidebar.setFixedWidth(52 if collapsed else 196)
        self.lbl_wf.setVisible(not collapsed)
        self.lbl_tools.setVisible(not collapsed)
        for btn, (base_name, _ic) in zip(self.nav_buttons, self._nav_specs):
            btn.setText("" if collapsed else self._formatted_nav_label(btn, base_name))
        self.btn_history.setText("" if collapsed else "Test History")
        self.btn_side_settings.setText("" if collapsed else "Settings")
        self.btn_collapse.setText("" if collapsed else "Collapse")
        self.btn_collapse.setToolTip("Expand sidebar (Ctrl+B)" if collapsed else "Collapse sidebar (Ctrl+B)")

    def _formatted_nav_label(self, btn: QPushButton, base_name: str) -> str:
        idx = self.nav_buttons.index(btn)
        suffix = self._nav_stage_states.get(idx, "")
        return f"{base_name}  {suffix}" if suffix else base_name

    def _update_nav_marker(self, idx: int, marker: str, tip: str) -> None:
        self._nav_stage_states[idx] = marker
        base_name = self._nav_specs[idx][0]
        btn = self.nav_buttons[idx]
        if not self._sidebar_collapsed:
            btn.setText(self._formatted_nav_label(btn, base_name))
        btn.setToolTip(f"{base_name} — {tip} (Alt+{idx + 1})")

    def switch_page(self, index: int) -> None:
        if 0 <= index < self.stack.count():
            self.stack.setCurrentIndex(index)
            self.nav_buttons[index].setChecked(True)
            tok = self.theme.tokens
            for i, (btn, (_name, icon_key)) in enumerate(zip(self.nav_buttons, self._nav_specs)):
                btn.setIcon(get_icon(icon_key, tok.accent if i == index else tok.text_secondary, ICON_MD))
            if index == 2:
                self.test_setup_page.refresh_checklist()
            elif index == 4:
                self.visualization_page.refresh_saved_tests()

    def open_settings(self) -> None:
        if self._settings_dlg is None:
            self._settings_dlg = SettingsDialog(self.app_mgr, self.theme, self)
        self._settings_dlg.show()
        self._settings_dlg.raise_()
        self._settings_dlg.activateWindow()

    def open_history(self) -> None:
        if self._history_dlg is None:
            self._history_dlg = TestHistoryDialog(self.app_mgr.user_dirs["tests_dir"], self)
            self._history_dlg.csv_selected.connect(self._load_history_csv)
        else:
            self._history_dlg.populate()
        self._history_dlg.show()
        self._history_dlg.raise_()
        self._history_dlg.activateWindow()

    def _load_history_csv(self, csv_path: Path) -> None:
        self.switch_page(4)
        self.visualization_page.load_csv_file(csv_path)

    def _on_step0_changed(self, ready: bool) -> None:
        self._update_nav_marker(0, "[OK]" if ready else "", "All 3 devices ready" if ready else "Connect devices")
        self.test_setup_page.refresh_checklist()
        if ready:
            self.configuration_page.refresh_validation_table()

    def _on_config_applied(self, success: bool) -> None:
        self._update_nav_marker(
            1,
            "[OK]" if success else "[!]",
            "Configuration applied & verified" if success else "Configuration check/write requires attention",
        )
        self.visualization_page.plots.set_thresholds(
            self.app_mgr.active_battery,
            self.app_mgr.active_protection,
        )
        self.test_setup_page.refresh_checklist()

    def _on_readiness_changed(self, ready: bool) -> None:
        self._update_nav_marker(
            2,
            "[OK]" if ready else "[!]",
            "All 12 pre-test checks passed" if ready else "Review blocked pre-test items",
        )
        self.execution_page.set_readiness(self.test_setup_page.last_checklist)

    def _on_open_visualization(self, csv_path_str: str) -> None:
        self.switch_page(4)
        st = self.app_mgr.test_engine.state
        if st in (TestState.RUNNING, TestState.PAUSING, TestState.PAUSED):
            self.visualization_page.set_replay_mode(False)
        elif csv_path_str and Path(csv_path_str).exists():
            self.visualization_page.load_csv_file(Path(csv_path_str))

    def _on_state_changed(self, state_str: str) -> None:
        self.safety_bar.update_snapshot(self._latest)
        self._update_nav_marker(
            3,
            f"[{state_str.title()}]" if state_str in ("RUNNING", "PAUSED", "FAULT", "ESTOP") else "",
            f"Test engine: {state_str}",
        )
        self.execution_page.update_state(state_str)
        self.test_setup_page.refresh_checklist()
        self._refresh_shell_status()

    def _on_snapshot(self, snap: SystemSnapshot) -> None:
        prev = self._latest
        self._latest = snap
        if prev.sequence and snap.sequence > prev.sequence and snap.monotonic_s > prev.monotonic_s:
            hz = (snap.sequence - prev.sequence) / (snap.monotonic_s - prev.monotonic_s)
            self.lbl_status_rate.setText(f"Acquisition: {hz:.2f} Hz")
        self._refresh_shell_status()
        self.safety_bar.update_snapshot(snap)
        self.configuration_page.update_snapshot(snap)
        self.execution_page.update_snapshot(snap)
        self.visualization_page.update_snapshot(snap)

    def _refresh_shell_status(self) -> None:
        snap = self._latest
        sim = self.app_mgr.devices.simulation_mode
        self.mode_badge.set_status(
            "Simulation Mode" if sim else "Hardware Mode",
            "warn" if sim else "info",
            tooltip="Coupled ECM/hardware simulator active" if sim else "Physical serial, HID, and I2C instruments",
        )

        bat = self.app_mgr.active_battery
        tp = self.app_mgr.active_test
        self.lbl_session.setText(f"{bat.display_name}   |   {tp.display_name} ({tp.operation_mode})")

        st = self.app_mgr.test_engine.state.value
        self.lbl_status_engine.setText(f"Engine: {st.title()}")

        stale = snap.sequence > 0 and (time.monotonic() - snap.monotonic_s) > self.app_mgr.safety.stale_timeout_s
        if snap.sequence > 0:
            utc_hms = snap.timestamp_iso[11:19] if len(snap.timestamp_iso) >= 19 else "—"
            self.lbl_status_fresh.setText(
                f"{'STALE' if stale else 'Last sample'}: {utc_hms} UTC"
            )
            if stale:
                self.lbl_status_rate.setText("Acquisition: — Hz")
        else:
            self.lbl_status_fresh.setText("Waiting for telemetry")

        self.lbl_status_log.setText(self.execution_page.logging_status())

        fault_reason = (
            self.app_mgr.test_engine.fault_reason
            if self.app_mgr.test_engine.state in (TestState.FAULT, TestState.ESTOP)
            else ""
        )
        alerts = list(snap.active_alarms)
        warnings = list(snap.active_warnings)
        if fault_reason:
            alerts.insert(0, fault_reason)
        if stale:
            warnings.append("Telemetry stale; displayed instrument readings held")
        msgs = alerts + warnings
        self.alert_banner.update_conditions(msgs, critical=bool(alerts))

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
        self.heartbeat.stop()
        self.app_mgr.telemetry.unsubscribe(self.qt_bridge.on_snapshot)
        self.app_mgr.events.unsubscribe(self.qt_bridge.on_event)
        self.app_mgr.shutdown()
        event.accept()
