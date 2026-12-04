"""Tabular monospace measurement readouts with zero layout shift."""

from __future__ import annotations

import math
from typing import Optional

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel, QSizePolicy, QVBoxLayout, QWidget

from bms_studio.ui.themes.theme_manager import apply_tone


def format_engineering(value: Optional[float], decimals: int = 3, unit: str = "", signed: bool = False) -> str:
    """Format numeric reading safely with fallback em-dash when unavailable or non-finite."""
    if value is None or not math.isfinite(float(value)):
        return "—"
    fmt = f"{float(value):+.{decimals}f}" if signed else f"{float(value):.{decimals}f}"
    return f"{fmt}{unit}"


class MeasurementDisplay(QWidget):
    """Compact labeled numeric or status readout anchored for stable horizontal alignment."""

    def __init__(
        self,
        caption: str,
        initial: str = "—",
        *,
        compact: bool = False,
        min_width: int = 84,
        parent: Optional[QWidget] = None,
    ) -> None:
        super().__init__(parent)
        self.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Fixed)
        if min_width > 0:
            self.setMinimumWidth(min_width)

        col = QVBoxLayout(self)
        col.setContentsMargins(2, 2, 2, 2)
        col.setSpacing(1)

        self.lbl_caption = QLabel(caption)
        self.lbl_caption.setObjectName("MetricLabel")
        self.lbl_caption.setTextFormat(Qt.TextFormat.PlainText)
        col.addWidget(self.lbl_caption)

        self.lbl_value = QLabel(initial)
        self.lbl_value.setObjectName("MetricValueSmall" if compact else "MetricValue")
        self.lbl_value.setTextFormat(Qt.TextFormat.PlainText)
        self.lbl_value.setAccessibleName(caption)
        col.addWidget(self.lbl_value)

    def set_value(self, text: str, tone_kind: str = "", tooltip: str = "") -> None:
        self.lbl_value.setText(text)
        if tone_kind:
            apply_tone(self.lbl_value, tone_kind)
        if tooltip:
            self.setToolTip(tooltip)


def make_divider(vertical: bool = True) -> QFrame:
    """Crisp 1px structural divider between functional groups."""
    line = QFrame()
    line.setFrameShape(QFrame.Shape.VLine if vertical else QFrame.Shape.HLine)
    line.setFrameShadow(QFrame.Shadow.Plain)
    line.setStyleSheet("color: palette(mid);")
    return line


class MeasurementStrip(QFrame):
    """Horizontal hairline container dividing related engineering telemetry metrics."""

    def __init__(self, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self.setObjectName("Readings")
        self._row = QHBoxLayout(self)
        self._row.setContentsMargins(12, 8, 12, 8)
        self._row.setSpacing(12)
        self._has_items = False

    def add_metric(
        self,
        caption: str,
        initial: str = "—",
        *,
        compact: bool = False,
        min_width: int = 86,
        stretch: int = 1,
    ) -> MeasurementDisplay:
        if self._has_items:
            self._row.addWidget(make_divider(vertical=True))
        cell = MeasurementDisplay(caption, initial, compact=compact, min_width=min_width)
        self._row.addWidget(cell, stretch)
        self._has_items = True
        return cell
