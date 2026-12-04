"""Application Settings dialog, Test History picker dialog, and confirmation helpers."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Optional

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from bms_studio.core.application_manager import ApplicationManager
from bms_studio.ui.components.data_table import configure_table, make_numeric_item, make_text_item
from bms_studio.ui.themes.theme_manager import ThemeManager, apply_table_item_tone


class SettingsDialog(QDialog):
    """Persistent application appearance, directories, and plugin overview dialog."""

    def __init__(
        self,
        app_mgr: ApplicationManager,
        theme_mgr: ThemeManager,
        parent: Optional[QWidget] = None,
    ) -> None:
        super().__init__(parent)
        self.app_mgr = app_mgr
        self.theme_mgr = theme_mgr
        self.setWindowTitle("BMS Studio Settings")
        self.resize(540, 320)

        layout = QVBoxLayout(self)
        form = QFormLayout()
        form.setLabelAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        form.setFieldGrowthPolicy(QFormLayout.FieldGrowthPolicy.AllNonFixedFieldsGrow)

        self.cmb_theme = QComboBox()
        self.cmb_theme.addItems(["System", "Light", "Dark"])
        self.cmb_theme.setCurrentText(self.theme_mgr.preference)
        self.cmb_theme.currentTextChanged.connect(self.theme_mgr.choose)
        self.theme_mgr.changed.connect(self._sync_theme_combo)
        form.addRow("Appearance Theme:", self.cmb_theme)

        for label_txt, key in (
            ("Config Directory:", "config_dir"),
            ("Tests Output Directory:", "tests_dir"),
            ("Logs Directory:", "logs_dir"),
            ("Backups Directory:", "backups_dir"),
            ("Plugins Directory:", "models_dir"),
        ):
            lbl = QLabel(str(self.app_mgr.user_dirs[key]))
            lbl.setObjectName("Readout")
            lbl.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
            form.addRow(label_txt, lbl)

        ctrls = ", ".join(self.app_mgr.controllers.list_names())
        ests = ", ".join(self.app_mgr.estimators.list_names())
        form.addRow("Controllers:", QLabel(ctrls))
        form.addRow("Estimators:", QLabel(ests))

        layout.addLayout(form)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
        buttons.rejected.connect(self.close)
        layout.addWidget(buttons)

    def _sync_theme_combo(self, _tokens: object = None) -> None:
        if self.cmb_theme.currentText() != self.theme_mgr.preference:
            self.cmb_theme.blockSignals(True)
            self.cmb_theme.setCurrentText(self.theme_mgr.preference)
            self.cmb_theme.blockSignals(False)


class TestHistoryDialog(QDialog):
    """Searchable browser of recorded CSV tests opening directly into Visualization Replay."""

    csv_selected = Signal(Path)

    def __init__(self, tests_dir: Path, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self.tests_dir = Path(tests_dir)
        self.setWindowTitle("Recorded Test History")
        self.resize(780, 440)

        layout = QVBoxLayout(self)
        top = QHBoxLayout()
        self.ed_filter = QLineEdit()
        self.ed_filter.setPlaceholderText("Filter by test name, mode, status, or filename...")
        self.ed_filter.textChanged.connect(self._filter_rows)
        top.addWidget(self.ed_filter, 1)

        btn_refresh = QPushButton("Refresh")
        btn_refresh.clicked.connect(self.populate)
        top.addWidget(btn_refresh)
        layout.addLayout(top)

        self.tbl_history = QTableWidget(0, 6)
        self.tbl_history.setHorizontalHeaderLabels(
            ["Timestamp (UTC)", "Test Name", "Mode", "Status", "Rows", "File"]
        )
        configure_table(self.tbl_history, sortable=True)
        self.tbl_history.cellDoubleClicked.connect(lambda _r, _c: self._open_selected())
        layout.addWidget(self.tbl_history, 1)

        btns = QHBoxLayout()
        btns.addStretch(1)
        self.btn_open = QPushButton("Open in Replay")
        self.btn_open.setObjectName("PrimaryButton")
        self.btn_open.clicked.connect(self._open_selected)
        btn_close = QPushButton("Close")
        btn_close.clicked.connect(self.close)
        btns.addWidget(self.btn_open)
        btns.addWidget(btn_close)
        layout.addLayout(btns)

        self.populate()

    def populate(self) -> None:
        self.tbl_history.setSortingEnabled(False)
        self.tbl_history.setRowCount(0)
        csvs = sorted(self.tests_dir.glob("*.csv"), key=lambda p: p.stat().st_mtime, reverse=True)
        for p in csvs:
            meta_p = p.with_suffix(".meta.json")
            meta = {}
            if meta_p.exists():
                try:
                    meta = json.loads(meta_p.read_text(encoding="utf-8"))
                except Exception:
                    meta = {}
            row = self.tbl_history.rowCount()
            self.tbl_history.insertRow(row)
            status = str(meta.get("status", "UNKNOWN"))
            st_tone = "ok" if status == "COMPLETED" else ("warn" if status == "ABORTED" else ("err" if status in ("FAULT", "ESTOP") else "idle"))

            self.tbl_history.setItem(row, 0, make_text_item(str(meta.get("start_timestamp_utc", "—"))))
            self.tbl_history.setItem(row, 1, make_text_item(str(meta.get("test_name", p.stem))))
            self.tbl_history.setItem(row, 2, make_text_item(str(meta.get("test_mode", "—"))))
            it_st = make_text_item(status)
            apply_table_item_tone(it_st, st_tone)
            self.tbl_history.setItem(row, 3, it_st)
            rows_val = meta.get("row_count")
            self.tbl_history.setItem(
                row, 4, make_numeric_item(str(rows_val if rows_val is not None else "—"), sort_value=float(rows_val or 0))
            )
            it_file = make_text_item(p.name)
            it_file.setData(Qt.ItemDataRole.UserRole, str(p))
            self.tbl_history.setItem(row, 5, it_file)
        self.tbl_history.setSortingEnabled(True)
        self._filter_rows(self.ed_filter.text())

    def _filter_rows(self, text: str) -> None:
        q = text.strip().lower()
        for r in range(self.tbl_history.rowCount()):
            row_txt = " ".join(
                self.tbl_history.item(r, c).text().lower()
                for c in range(self.tbl_history.columnCount())
                if self.tbl_history.item(r, c)
            )
            self.tbl_history.setRowHidden(r, bool(q) and q not in row_txt)

    def _open_selected(self) -> None:
        r = self.tbl_history.currentRow()
        if r < 0:
            return
        it = self.tbl_history.item(r, 5)
        if it is None:
            return
        path_str = it.data(Qt.ItemDataRole.UserRole)
        if path_str:
            self.csv_selected.emit(Path(str(path_str)))
            self.accept()


def confirm_hazardous_action(parent: QWidget, title: str, message: str) -> bool:
    """Uniform safety confirmation prompt for hazardous hardware commands."""
    ans = QMessageBox.question(
        parent,
        title,
        message,
        QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
        QMessageBox.StandardButton.No,
    )
    return ans == QMessageBox.StandardButton.Yes
