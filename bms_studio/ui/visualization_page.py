"""Step 4 — Real-Time Visualization & Historical CSV Test Replay Page."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Optional

from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import (
    QComboBox,
    QFileDialog,
    QGroupBox,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QSlider,
    QSplitter,
    QTableWidget,
    QTableWidgetItem,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from bms_studio.core.application_manager import ApplicationManager
from bms_studio.core.system_snapshot import SystemSnapshot
from bms_studio.storage.replay_manager import ReplayDataset, ReplayManager
from bms_studio.ui.plots.telemetry_plots import TelemetryPlotSuite
from bms_studio.ui.theme import status_pill_style


def _fmt(val: Optional[float], dec: int = 3, unit: str = "") -> str:
    return "---" if val is None else f"{val:.{dec}f}{unit}"


class VisualizationPage(QWidget):
    """Dual-mode plotting and replay page sharing TelemetryPlotSuite."""

    def __init__(self, app_mgr: ApplicationManager, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.app_mgr = app_mgr
        self._is_replay = False
        self._dataset: Optional[ReplayDataset] = None
        self._play_timer = QTimer(self)
        self._play_timer.timeout.connect(self._advance_replay)

        root = QVBoxLayout(self)
        root.setContentsMargins(16, 14, 16, 14)
        root.setSpacing(8)

        # Header & Mode Switcher
        hdr = QHBoxLayout()
        title = QLabel("STEP 4 — Real-Time Visualization & Historical Test Replay")
        title.setObjectName("PageTitle")
        hdr.addWidget(title)
        hdr.addStretch(1)

        self.btn_mode_live = QPushButton("Live Stream")
        self.btn_mode_live.setCheckable(True)
        self.btn_mode_live.setChecked(True)
        self.btn_mode_live.clicked.connect(lambda: self.set_replay_mode(False))
        hdr.addWidget(self.btn_mode_live)

        self.btn_mode_replay = QPushButton("Historical Replay")
        self.btn_mode_replay.setCheckable(True)
        self.btn_mode_replay.clicked.connect(lambda: self.set_replay_mode(True))
        hdr.addWidget(self.btn_mode_replay)

        hdr.addWidget(QLabel("Live Window:"))
        self.cmb_window = QComboBox()
        self.cmb_window.addItem("1 min", 60.0)
        self.cmb_window.addItem("5 min", 300.0)
        self.cmb_window.addItem("30 min", 1800.0)
        self.cmb_window.addItem("All", None)
        self.cmb_window.setCurrentIndex(1)
        self.cmb_window.currentIndexChanged.connect(self._on_window_changed)
        hdr.addWidget(self.cmb_window)

        self.btn_reset_zoom = QPushButton("Reset Zoom")
        self.btn_reset_zoom.clicked.connect(lambda: self.plots.reset_zoom())
        hdr.addWidget(self.btn_reset_zoom)

        self.btn_clear_live = QPushButton("Clear Live Trace")
        self.btn_clear_live.clicked.connect(self.reset_live_traces)
        hdr.addWidget(self.btn_clear_live)
        root.addLayout(hdr)

        # Replay Toolbar (visible only in Replay mode)
        self.replay_bar = QGroupBox("Historical CSV Replay Controls")
        rb_lay = QVBoxLayout(self.replay_bar)
        rb_top = QHBoxLayout()

        rb_top.addWidget(QLabel("Recorded Test:"))
        self.cmb_recent_tests = QComboBox()
        self.cmb_recent_tests.setMinimumWidth(260)
        rb_top.addWidget(self.cmb_recent_tests)

        self.btn_refresh_tests = QPushButton("Refresh List")
        self.btn_refresh_tests.clicked.connect(self.refresh_saved_tests)
        rb_top.addWidget(self.btn_refresh_tests)

        self.btn_load_selected = QPushButton("Load Selected")
        self.btn_load_selected.setObjectName("PrimaryButton")
        self.btn_load_selected.clicked.connect(self._load_selected_recent)
        rb_top.addWidget(self.btn_load_selected)

        self.btn_browse_csv = QPushButton("Open CSV...")
        self.btn_browse_csv.clicked.connect(self._browse_and_load_csv)
        rb_top.addWidget(self.btn_browse_csv)

        self.btn_export_summary = QPushButton("Export JSON Summary")
        self.btn_export_summary.clicked.connect(self._export_summary_json)
        self.btn_export_summary.setEnabled(False)
        rb_top.addWidget(self.btn_export_summary)
        rb_top.addStretch(1)
        rb_lay.addLayout(rb_top)

        rb_scrub = QHBoxLayout()
        self.btn_play = QPushButton("Play")
        self.btn_play.clicked.connect(self._toggle_play)
        self.btn_play.setEnabled(False)
        rb_scrub.addWidget(self.btn_play)

        self.cmb_speed = QComboBox()
        self.cmb_speed.addItem("1x", 250)
        self.cmb_speed.addItem("2x", 125)
        self.cmb_speed.addItem("5x", 50)
        self.cmb_speed.addItem("10x", 25)
        self.cmb_speed.currentIndexChanged.connect(self._update_timer_speed)
        rb_scrub.addWidget(self.cmb_speed)

        self.slider_scrub = QSlider(Qt.Orientation.Horizontal)
        self.slider_scrub.setRange(0, 0)
        self.slider_scrub.valueChanged.connect(self._on_slider_moved)
        rb_scrub.addWidget(self.slider_scrub, 1)

        self.lbl_scrub_pos = QLabel("0 / 0 (0.0 s)")
        rb_scrub.addWidget(self.lbl_scrub_pos)
        rb_lay.addLayout(rb_scrub)

        self.replay_bar.setVisible(False)
        root.addWidget(self.replay_bar)

        # Synchronized Readout Strip
        self.lbl_cursor_readout = QLabel("Pack: --- V | --- A | --- W | Min/Max Cell: --- | Temp: --- | SOC: ---")
        self.lbl_cursor_readout.setStyleSheet(
            "background-color: #161e29; border: 1px solid #263244; border-radius: 5px; padding: 6px 10px; font-weight: 600;"
        )
        root.addWidget(self.lbl_cursor_readout)

        # Main Splitter: 5-Plot PyQtGraph Canvas + Inspector Drawer (Metadata / Events)
        splitter = QSplitter(Qt.Orientation.Vertical)
        root.addWidget(splitter, 1)

        self.plots = TelemetryPlotSuite()
        self.plots.set_thresholds(self.app_mgr.active_battery, self.app_mgr.active_protection)
        splitter.addWidget(self.plots)

        self.inspector_tabs = QTabWidget()
        self.inspector_tabs.setMaximumHeight(210)
        self.txt_meta = QPlainTextEdit()
        self.txt_meta.setReadOnly(True)
        self.inspector_tabs.addTab(self.txt_meta, "Metadata & Profile Summary")

        self.tbl_replay_events = QTableWidget(0, 4)
        self.tbl_replay_events.setHorizontalHeaderLabels(["UTC Time", "Severity", "Category", "Message"])
        self.tbl_replay_events.horizontalHeader().setSectionResizeMode(3, QHeaderView.ResizeMode.Stretch)
        self.tbl_replay_events.verticalHeader().setVisible(False)
        self.tbl_replay_events.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.inspector_tabs.addTab(self.tbl_replay_events, "Recorded Events")
        self.inspector_tabs.setVisible(False)
        splitter.addWidget(self.inspector_tabs)

        self.refresh_saved_tests()

    def set_replay_mode(self, enabled: bool) -> None:
        self._is_replay = bool(enabled)
        self.btn_mode_live.setChecked(not self._is_replay)
        self.btn_mode_replay.setChecked(self._is_replay)
        self.replay_bar.setVisible(self._is_replay)
        self.inspector_tabs.setVisible(self._is_replay)
        self.cmb_window.setEnabled(not self._is_replay)
        self.btn_clear_live.setEnabled(not self._is_replay)
        if not self._is_replay:
            self._play_timer.stop()
            self.btn_play.setText("Play")
            self.plots.reset_live(self.app_mgr.active_battery, self.app_mgr.active_protection)
        else:
            self.refresh_saved_tests()

    def reset_live_traces(self) -> None:
        self.plots.reset_live(self.app_mgr.active_battery, self.app_mgr.active_protection)

    def _on_window_changed(self) -> None:
        val = self.cmb_window.currentData()
        self.plots.set_time_window_s(val)

    def refresh_saved_tests(self) -> None:
        self.cmb_recent_tests.clear()
        tests_dir = self.app_mgr.user_dirs["tests_dir"]
        csvs = sorted(tests_dir.glob("*.csv"), key=lambda p: p.stat().st_mtime, reverse=True)
        for p in csvs:
            self.cmb_recent_tests.addItem(p.name, str(p))

    def _load_selected_recent(self) -> None:
        path_str = self.cmb_recent_tests.currentData()
        if path_str:
            self.load_csv_file(Path(path_str))

    def _browse_and_load_csv(self) -> None:
        start_dir = str(self.app_mgr.user_dirs["tests_dir"])
        file_path, _ = QFileDialog.getOpenFileName(
            self, "Open Test CSV", start_dir, "CSV Files (*.csv);;All Files (*)"
        )
        if file_path:
            self.load_csv_file(Path(file_path))

    def load_csv_file(self, csv_path: Path) -> None:
        self.set_replay_mode(True)
        try:
            dataset = ReplayManager.load_test(csv_path)
        except Exception as exc:
            QMessageBox.critical(self, "Replay Load Error", str(exc))
            return

        self._dataset = dataset
        self.plots.load_dataset(dataset)
        count = len(dataset.snapshots)
        self.slider_scrub.blockSignals(True)
        self.slider_scrub.setRange(0, max(0, count - 1))
        self.slider_scrub.setValue(0)
        self.slider_scrub.blockSignals(False)

        self.btn_play.setEnabled(count > 1)
        self.btn_export_summary.setEnabled(count > 0)
        if dataset.snapshots:
            self._update_cursor_readout(dataset.snapshots[0], 0, count)

        meta_display = dict(dataset.metadata)
        if dataset.validation_warnings:
            meta_display["validation_warnings"] = dataset.validation_warnings
        self.txt_meta.setPlainText(json.dumps(meta_display, indent=2))

        events = dataset.metadata.get("event_summary") or dataset.metadata.get("events") or []
        self.tbl_replay_events.setRowCount(len(events))
        for row, ev in enumerate(events):
            self.tbl_replay_events.setItem(row, 0, QTableWidgetItem(str(ev.get("timestamp_utc", ""))))
            self.tbl_replay_events.setItem(row, 1, QTableWidgetItem(str(ev.get("severity", ""))))
            self.tbl_replay_events.setItem(row, 2, QTableWidgetItem(str(ev.get("category", ""))))
            self.tbl_replay_events.setItem(row, 3, QTableWidgetItem(str(ev.get("message", ""))))

    def _toggle_play(self) -> None:
        if self._play_timer.isActive():
            self._play_timer.stop()
            self.btn_play.setText("Play")
        else:
            if self._dataset and self.slider_scrub.value() >= len(self._dataset.snapshots) - 1:
                self.slider_scrub.setValue(0)
            ms = int(self.cmb_speed.currentData() or 250)
            self._play_timer.start(ms)
            self.btn_play.setText("Pause")

    def _update_timer_speed(self) -> None:
        if self._play_timer.isActive():
            ms = int(self.cmb_speed.currentData() or 250)
            self._play_timer.setInterval(ms)

    def _advance_replay(self) -> None:
        if self._dataset is None or not self._dataset.snapshots:
            self._play_timer.stop()
            self.btn_play.setText("Play")
            return
        cur = self.slider_scrub.value()
        if cur + 1 >= len(self._dataset.snapshots):
            self._play_timer.stop()
            self.btn_play.setText("Play")
            return
        self.slider_scrub.setValue(cur + 1)

    def _on_slider_moved(self, idx: int) -> None:
        if self._dataset is None or not self._dataset.snapshots:
            return
        self.plots.set_cursor_index(idx)
        self._update_cursor_readout(self._dataset.snapshots[idx], idx, len(self._dataset.snapshots))

    def _update_cursor_readout(self, snap: SystemSnapshot, idx: int | None = None, total: int | None = None) -> None:
        prefix = f"Sample {idx + 1}/{total} | " if idx is not None and total is not None else f"Seq {snap.sequence} | "
        if idx is not None and total is not None:
            self.lbl_scrub_pos.setText(f"{idx + 1} / {total} ({snap.elapsed_test_s:.1f} s)")
        self.lbl_cursor_readout.setText(
            f"{prefix}Phase={snap.active_phase} | Pack={_fmt(snap.pack_voltage_v, 3, 'V')} "
            f"I={_fmt(snap.pack_current_a, 3, 'A')} P={_fmt(snap.pack_power_w, 2, 'W')} | "
            f"Cells=[{_fmt(snap.min_cell_voltage_v, 3)}..{_fmt(snap.max_cell_voltage_v, 3)}]V | "
            f"MaxT={_fmt(snap.max_temp_c, 1, '°C')} | "
            f"SOC(EKF/CC)={_fmt(snap.soc_ekf_pct, 1, '%')}/{_fmt(snap.soc_coulomb_pct, 1, '%')}"
        )

    def _export_summary_json(self) -> None:
        if self._dataset is None:
            return
        default_path = str(self._dataset.csv_path.with_suffix(".summary.json"))
        out_path, _ = QFileDialog.getSaveFileName(
            self, "Export Test Summary JSON", default_path, "JSON Files (*.json)"
        )
        if not out_path:
            return
        written = ReplayManager.export_summary_json(self._dataset, Path(out_path))
        QMessageBox.information(self, "Summary Exported", f"Saved summary to:\n{written}")

    def update_snapshot(self, snap: SystemSnapshot) -> None:
        if self._is_replay:
            return
        self.plots.append_snapshot(snap)
        self._update_cursor_readout(snap)
