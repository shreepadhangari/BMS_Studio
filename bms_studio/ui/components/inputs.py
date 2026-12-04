"""Standardized numeric inputs, range tooltips, and inline form styling helpers."""

from __future__ import annotations

from typing import Optional

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QAbstractSpinBox,
    QDoubleSpinBox,
    QFormLayout,
    QSpinBox,
    QWidget,
)


def make_double_spin(
    minimum: float,
    maximum: float,
    *,
    decimals: int = 3,
    step: float = 0.1,
    suffix: str = "",
    value: Optional[float] = None,
    description: str = "",
    parent: Optional[QWidget] = None,
) -> QDoubleSpinBox:
    """Create a keyboard-friendly QDoubleSpinBox with explicit permitted-range tooltip."""
    sb = QDoubleSpinBox(parent)
    sb.setRange(minimum, maximum)
    sb.setDecimals(decimals)
    sb.setSingleStep(step)
    if suffix:
        sb.setSuffix(suffix)
    sb.setKeyboardTracking(False)
    if value is not None:
        sb.setValue(value)
    tip = f"Permitted range: {minimum:g} to {maximum:g}{suffix}"
    if description:
        tip = f"{description}\n{tip}"
    sb.setToolTip(tip)
    return sb


def make_int_spin(
    minimum: int,
    maximum: int,
    *,
    step: int = 1,
    suffix: str = "",
    value: Optional[int] = None,
    description: str = "",
    parent: Optional[QWidget] = None,
) -> QSpinBox:
    """Create a keyboard-friendly QSpinBox with permitted-range tooltip."""
    sb = QSpinBox(parent)
    sb.setRange(minimum, maximum)
    sb.setSingleStep(step)
    if suffix:
        sb.setSuffix(suffix)
    sb.setKeyboardTracking(False)
    if value is not None:
        sb.setValue(value)
    tip = f"Permitted range: {minimum} to {maximum}{suffix}"
    if description:
        tip = f"{description}\n{tip}"
    sb.setToolTip(tip)
    return sb


def standardize_forms_and_inputs(root: QWidget) -> None:
    """Apply consistent left alignment, non-tracking spinboxes, and range hints cleanly."""
    for form in root.findChildren(QFormLayout):
        form.setLabelAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        form.setFieldGrowthPolicy(QFormLayout.FieldGrowthPolicy.AllNonFixedFieldsGrow)
        form.setHorizontalSpacing(12)
        form.setVerticalSpacing(6)
    for sb in root.findChildren(QAbstractSpinBox):
        if isinstance(sb, (QSpinBox, QDoubleSpinBox)):
            sb.setKeyboardTracking(False)
            if not sb.toolTip():
                sb.setToolTip(f"Permitted range: {sb.minimum():g} to {sb.maximum():g}{sb.suffix()}")
