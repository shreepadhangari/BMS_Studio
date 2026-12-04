"""Reusable BMS Studio instrumentation UI component exports and compatibility helpers."""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtGui import QIcon
from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel, QScrollArea, QWidget

from bms_studio.ui.components.buttons import ThemedButton, make_button
from bms_studio.ui.components.data_table import configure_table, make_numeric_item, make_text_item
from bms_studio.ui.components.device_panel import InstrumentPanel
from bms_studio.ui.components.dialogs import SettingsDialog, TestHistoryDialog, confirm_hazardous_action
from bms_studio.ui.components.inputs import (
    make_double_spin,
    make_int_spin,
    standardize_forms_and_inputs,
)
from bms_studio.ui.components.measurement_display import (
    MeasurementDisplay,
    MeasurementStrip,
    format_engineering,
    make_divider,
)
from bms_studio.ui.components.notification import AlertBanner
from bms_studio.ui.components.safety_bar import SafetyBar
from bms_studio.ui.components.section_header import CollapsibleSection, PageHeader, SectionHeader
from bms_studio.ui.components.status_indicator import StatusBadge
from bms_studio.ui.resources import get_icon
from bms_studio.ui.themes.design_tokens import ICON_MD
from bms_studio.ui.themes.theme_manager import active_tokens


def icon(name: str, color: str | None = None, size: int = ICON_MD) -> QIcon:
    return get_icon(name, color or active_tokens().text_secondary, size)


def label(text: str, role: str = "Muted") -> QLabel:
    widget = QLabel(text)
    widget.setObjectName(role)
    widget.setTextFormat(Qt.TextFormat.PlainText)
    return widget


def scrollable(widget: QWidget) -> QScrollArea:
    scroll = QScrollArea()
    scroll.setFrameShape(QFrame.Shape.NoFrame)
    scroll.setWidgetResizable(True)
    scroll.setWidget(widget)
    return scroll


def bit(value: bool | None) -> str:
    return "Unknown" if value is None else ("On" if value else "Off")


def reading(layout: QHBoxLayout, caption: str, initial: str = "—", role: str = "MetricValue") -> QLabel:
    cell = MeasurementDisplay(caption, initial, compact=(role != "MetricValue"))
    layout.addWidget(cell, 1)
    return cell.lbl_value


format_number = format_engineering
prepare_controls = standardize_forms_and_inputs

__all__ = [
    "AlertBanner",
    "CollapsibleSection",
    "InstrumentPanel",
    "MeasurementDisplay",
    "MeasurementStrip",
    "PageHeader",
    "SafetyBar",
    "SectionHeader",
    "SettingsDialog",
    "StatusBadge",
    "TestHistoryDialog",
    "ThemedButton",
    "bit",
    "configure_table",
    "confirm_hazardous_action",
    "format_engineering",
    "format_number",
    "icon",
    "label",
    "make_button",
    "make_divider",
    "make_double_spin",
    "make_int_spin",
    "make_numeric_item",
    "make_text_item",
    "prepare_controls",
    "reading",
    "scrollable",
    "standardize_forms_and_inputs",
]
