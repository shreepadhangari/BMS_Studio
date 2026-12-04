"""Standardized scientific table configuration, numeric formatting, and empty state helpers."""

from __future__ import annotations

from typing import Optional

from PySide6.QtCore import Qt
from PySide6.QtGui import QFont
from PySide6.QtWidgets import QHeaderView, QTableWidget, QTableWidgetItem

from bms_studio.ui.themes.design_tokens import MONO_FONT_FAMILIES


def configure_table(
    table: QTableWidget,
    *,
    sortable: bool = True,
    row_height: int = 28,
    stretch_last: bool = True,
) -> QTableWidget:
    """Apply uniform precision-instrumentation formatting to a QTableWidget."""
    table.setAlternatingRowColors(True)
    table.setShowGrid(False)
    table.setSortingEnabled(sortable)
    table.verticalHeader().setVisible(False)
    table.verticalHeader().setDefaultSectionSize(row_height)
    table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
    table.setSelectionMode(QTableWidget.SelectionMode.SingleSelection)
    table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
    hdr = table.horizontalHeader()
    hdr.setHighlightSections(False)
    if stretch_last:
        hdr.setStretchLastSection(True)
    return table


def make_text_item(text: str, *, tooltip: str = "") -> QTableWidgetItem:
    item = QTableWidgetItem(text)
    if tooltip:
        item.setToolTip(tooltip)
    return item


def make_numeric_item(
    text: str,
    *,
    sort_value: Optional[float] = None,
    align_right: bool = True,
) -> QTableWidgetItem:
    """Return a monospace tabular-numeral QTableWidgetItem."""
    item = _NumericTableItem(text, sort_value=sort_value)
    item.setFont(QFont("Consolas", 10))
    if align_right:
        item.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
    return item


class _NumericTableItem(QTableWidgetItem):
    """QTableWidgetItem sorting numerically when `sort_value` is given."""

    def __init__(self, text: str, sort_value: Optional[float] = None) -> None:
        super().__init__(text)
        self._sort_val = sort_value

    def __lt__(self, other: QTableWidgetItem) -> bool:
        if isinstance(other, _NumericTableItem):
            if self._sort_val is not None and other._sort_val is not None:
                return self._sort_val < other._sort_val
        return super().__lt__(other)
