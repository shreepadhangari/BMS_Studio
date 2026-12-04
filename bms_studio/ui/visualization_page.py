"""Step 4 — Real-Time Visualization Dashboard, Plot Toolbar, and Historical Replay."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Optional

from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import (
    QComboBox,
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QMessageBox,
    QPlainTextEdit,
    QSlider,
    QSplitter,
    QTableWidget,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from bms_studio.core.application_manager import ApplicationManager
from bms_studio.core.system_snapshot import SystemSnapshot
from bms_studio.storage.replay_manager import ReplayDataset, ReplayManager
from bms_studio.ui.components import (
    PageHeader,
    StatusBadge,
    configure_table,
    format_engineering,
    make_button,
    make_text_item,
)
from bms_studio.ui.plots.telemetry_plots import TelemetryPlotSuite
from bms_studio.ui.themes import apply_table_item_tone


class VisualizationPage(QWidget):
    """Dual-mode plotting and replay page sharing TelemetryPlotSuite."""

    def __init__(self, app_mgr: ApplicationManager, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self.app_mgr = app_mgr
        self._is_replay = False
        self._dataset: Optional[ReplayDataset] = None
        self._play_timer = QTimer(self)
        self._play_timer.timeout.connect(self._advance_replay)

        root = QVBoxLayout(self)
        root.setContentsMargins(16, 12, 16, 12)
        root.setSpacing(8)

        # Header + Dedicated Plot Control Toolbar
        header = PageHeader(
            "Visualization and Replay",
            "Live multi-channel telemetry charts and recorded CSV analysis.",
        )
        self.source_badge = StatusBadge("Live Stream", "ok")
        header.add_action(self.source_badge)
        root.addWidget(header)

        tool_bar = QFrame()
        tool_bar.setObjectName("Panel")
        tb_row = QHBoxLayout(tool_bar)
        tb_row.setContentsMargins(10, 6, 10, 6)
        tb_row.setSpacing(8)

        self.btn_mode_live = make_button("Live Stream")
        self.btn_mode_live.setCheckable(True)
        self.btn_mode_live.setChecked(True)
        self.btn_mode_live.clicked.connect(lambda: self.set_replay_mode(False))
        tb_row.addWidget(self.btn_mode_live)

        self.btn_mode_replay = make_button("Historical Replay", icon_name="history")
        self.btn_mode_replay.setCheckable(True)
        self.btn_mode_replay.clicked.connect(lambda: self.set_replay_mode(True))
        tb_row.addWidget(self.btn_mode_replay)

        tb_row.addWidget(QLabel("Window:"))
        self.cmb_window = QComboBox()
        self.cmb_window.addItem("1 min", 60.0)
        self.cmb_window.addItem("5 min", 300.0)
        self.cmb_window.addItem("30 min", 1800.0)
        self.cmb_window.addItem("All", None)
        self.cmb_window.setCurrentIndex(1)
        self.cmb_window.currentIndexChanged.connect(self._on_window_changed)
        tb_row.addWidget(self.cmb_window)

        tb_row.addStretch(1)

        self.btn_pause_plots = make_button("Pause Plots", icon_name="pause")
        self.btn_pause_plots.setCheckable(True)
        self.btn_pause_plots.setToolTip(
            "Pause GUI trace redraw without interrupting hardware polling or CSV recording"
        )
        self.btn_pause_plots.toggled.connect(self._on_pause_plots_toggled)
        tb_row.addWidget(self.btn_pause_plots)

        self.btn_reset_zoom = make_button("Auto-Range", icon_name="refresh")
        self.btn_reset_zoom.clicked.connect(lambda: self.plots.reset_zoom())
        tb_row.addWidget(self.btn_reset_zoom)

        self.btn_clear_live = make_button("Clear Trace")
        self.btn_clear_live.clicked.connect(self.reset_live_traces)
        tb_row.addWidget(self.btn_clear_live)

        self.btn_export_png = make_button("Export PNG", icon_name="camera")
        self.btn_export_png.clicked.connect(self._export_plot_image)
        tb_row.addWidget(self.btn_export_png)
        root.addWidget(tool_bar)

        # Historical Replay Bar (visible only in Replay mode)
        self.replay_bar = QFrame()
        self.replay_bar.setObjectName("Panel")
        rb_lay = QVBoxLayout(self.replay_bar)
        rb_lay.setContentsMargins(10, 8, 10, 8)
        rb_lay.setSpacing(6)

        rb_top = QHBoxLayout()
        rb_top.addWidget(QLabel("Recorded CSV:"))
        self.cmb_recent_tests = QComboBox()
        self.cmb_recent_tests.setMinimumWidth(260)
        rb_top.addWidget(self.cmb_recent_tests, 1)

        self.btn_refresh_tests = make_button("Refresh", icon_name="refresh")
        self.btn_refresh_tests.clicked.connect(self.refresh_saved_tests)
        rb_top.addWidget(self.btn_refresh_tests)

        self.btn_load_selected = make_button("Load Selected", variant="primary")
        self.btn_load_selected.clicked.connect(self._load_selected_recent)
        rb_top.addWidget(self.btn_load_selected)

        self.btn_browse_csv = make_button("Open CSV...")
        self.btn_browse_csv.clicked.connect(self._browse_and_load_csv)
        rb_top.addWidget(self.btn_browse_csv)

        self.btn_export_summary = make_button("Export JSON Summary", icon_name="export")
        self.btn_export_summary.clicked.connect(self._export_summary_json)
        self.btn_export_summary.setEnabled(False)
        rb_top.addWidget(self.btn_export_summary)
        rb_lay.addLayout(rb_top)

        rb_scrub = QHBoxLayout()
        self.btn_play = make_button("Play", icon_name="run")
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
        self.lbl_scrub_pos.setObjectName("Readout")
        rb_scrub.addWidget(self.lbl_scrub_pos)
        rb_lay.addLayout(rb_scrub)

        self.replay_bar.setVisible(False)
        root.addWidget(self.replay_bar)

        # Synchronized Readout Strip
        readout_bar = QFrame()
        readout_bar.setObjectName("PanelSubtle")
        ro_lay = QHBoxLayout(readout_bar)
        ro_lay.setContentsMargins(10, 5, 10, 5)
        self.lbl_cursor_readout = QLabel("Awaiting telemetry...")
        self.lbl_cursor_readout.setObjectName("Readout")
        ro_lay.addWidget(self.lbl_cursor_readout, 1)
        root.addWidget(readout_bar)

        # Main Splitter: Scientific Plot Suite + Replay Inspector Drawer
        splitter = QSplitter(Qt.Orientation.Vertical)
        root.addWidget(splitter, 1)

        self.plots = TelemetryPlotSuite()
        self.plots.set_thresholds(self.app_mgr.active_battery, self.app_mgr.active_protection)
        splitter.addWidget(self.plots)

        self.inspector_tabs = QTabWidget()
        self.inspector_tabs.setMaximumHeight(200)
        self.txt_meta = QPlainTextEdit()
        self.txt_meta.setReadOnly(True)
        self.inspector_tabs.addTab(self.txt_meta, "Metadata and Profile Summary")

        self.tbl_replay_events = QTableWidget(0, 4)
        self.tbl_replay_events.setHorizontalHeaderLabels(["UTC Time", "Severity", "Category", "Message"])
        configure_table(self.tbl_replay_events, sortable=True, row_height=24)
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
        self.btn_pause_plots.setEnabled(not self._is_replay)

        if self._is_replay:
            self.source_badge.set_status("Historical Replay", "info", icon_name="history")
            self.refresh_saved_tests()
        else:
            self.source_badge.set_status(
                "Simulation Stream" if self.app_mgr.devices.simulation_mode else "Live Hardware Stream",
                "warn" if self.app_mgr.devices.simulation_mode else "ok",
            )
            self._play_timer.stop()
            self.btn_play.setText("Play")
            self.plots.reset_live(self.app_mgr.active_battery, self.app_mgr.active_protection)

    def _on_pause_plots_toggled(self, paused: bool) -> None:
        self.plots.set_plot_paused(paused)
        self.btn_pause_plots.setText("Resume Plots" if paused else "Pause Plots")
        self.btn_pause_plots.set_icon_name("run" if paused else "pause")
        if paused and not self._is_replay:
            self.source_badge.set_status("Plot Paused (Acq Live)", "warn")
        elif not self._is_replay:
            self.source_badge.set_status(
                "Simulation Stream" if self.app_mgr.devices.simulation_mode else "Live Hardware Stream",
                "warn" if self.app_mgr.devices.simulation_mode else "ok",
            )

    def reset_live_traces(self) -> None:
        self.plots.reset_live(self.app_mgr.active_battery, self.app_mgr.active_protection)

    def _on_window_changed(self) -> None:
        self.plots.set_time_window_s(self.cmb_window.currentData())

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
        self.tbl_replay_events.setSortingEnabled(False)
        self.tbl_replay_events.setRowCount(len(events))
        for row, ev in enumerate(events):
            sev = str(ev.get("severity", ""))
            tone_kind = {"INFO": "idle", "WARNING": "warn", "SAFETY": "info", "FAULT": "err", "CRITICAL": "err"}.get(sev, "idle")
            self.tbl_replay_events.setItem(row, 0, make_text_item(str(ev.get("timestamp_utc", ""))))
            it_s = make_text_item(sev)
            apply_table_item_tone(it_s, tone_kind)
            self.tbl_replay_events.setItem(row, 1, it_s)
            self.tbl_replay_events.setItem(row, 2, make_text_item(str(ev.get("category", ""))))
            self.tbl_replay_events.setItem(row, 3, make_text_item(str(ev.get("message", ""))))
        self.tbl_replay_events.setSortingEnabled(True)

    def _toggle_play(self) -> None:
        if self._play_timer.isActive():
            self._play_timer.stop()
            self.btn_play.setText("Play")
            self.btn_play.set_icon_name("run")
        else:
            if self._dataset and self.slider_scrub.value() >= len(self._dataset.snapshots) - 1:
                self.slider_scrub.setValue(0)
            ms = int(self.cmb_speed.currentData() or 250)
            self._play_timer.start(ms)
            self.btn_play.setText("Pause")
            self.btn_play.set_icon_name("pause")

    def _update_timer_speed(self) -> None:
        if self._play_timer.isActive():
            self._play_timer.setInterval(int(self.cmb_speed.currentData() or 250))

    def _advance_replay(self) -> None:
        if self._dataset is None or not self._dataset.snapshots:
            self._play_timer.stop()
            self.btn_play.setText("Play")
            return
        cur = self.slider_scrub.value()
        if cur + 1 >= len(self._dataset.snapshots):
            self._play_timer.stop()
            self.btn_play.setText("Play")
            self.btn_play.set_icon_name("run")
            return
        self.slider_scrub.setValue(cur + 1)

    def _on_slider_moved(self, idx: int) -> None:
        if self._dataset is None or not self._dataset.snapshots:
            return
        self.plots.set_cursor_index(idx)
        self._update_cursor_readout(self._dataset.snapshots[idx], idx, len(self._dataset.snapshots))

    def _update_cursor_readout(
        self,
        snap: SystemSnapshot,
        idx: Optional[int] = None,
        total: Optional[int] = None,
    ) -> None:
        prefix = f"Historical {idx + 1}/{total} | " if idx is not None and total is not None else f"Seq {snap.sequence} | "
        if idx is not None and total is not None:
            self.lbl_scrub_pos.setText(f"{idx + 1} / {total} ({snap.elapsed_test_s:.1f} s)")
        self.lbl_cursor_readout.setText(
            f"{prefix}Phase={snap.active_phase}  |  "
            f"Stack {format_engineering(snap.stack_voltage_v, 3, ' V')}  |  "
            f"I {format_engineering(snap.pack_current_a, 3, ' A', signed=True)}  |  "
            f"P {format_engineering(snap.pack_power_w, 2, ' W')}  |  "
            f"Cells [{format_engineering(snap.min_cell_voltage_v, 3)}..{format_engineering(snap.max_cell_voltage_v, 3)}] V  |  "
            f"MaxT {format_engineering(snap.max_temp_c, 1, ' °C')}  |  "
            f"EKF {format_engineering(snap.soc_ekf_pct, 1, '%')} / CC {format_engineering(snap.soc_coulomb_pct, 1, '%')}"
        )

    def _export_plot_image(self) -> None:
        default_path = str(self.app_mgr.user_dirs["tests_dir"] / "bms_studio_plot.png")
        out_path, _ = QFileDialog.getSaveFileName(self, "Export Plot PNG", default_path, "PNG Image (*.png)")
        if not out_path:
            return
        ok = self.plots.export_current_image(Path(out_path))
        if ok:
            QMessageBox.information(self, "Plot Exported", f"Saved plot snapshot to:\n{out_path}")
        else:
            QMessageBox.warning(self, "Export Failed", "Unable to write PNG image.")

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
        if not self.btn_pause_plots.isChecked():
            self.source_badge.set_status(
                "Simulation Stream" if snap.simulation_mode else "Live Hardware Stream",
                "warn" if snap.simulation_mode else "ok",
            )
        self.plots.append_snapshot(snap)
        self._update_cursor_readout(snap)
