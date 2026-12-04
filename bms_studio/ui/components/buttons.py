"""Theme-aware action buttons with consistent stroke icons and contrast."""

from __future__ import annotations

from typing import Optional

from PySide6.QtCore import QEvent, QSize
from PySide6.QtWidgets import QPushButton, QWidget

from bms_studio.ui.resources import get_icon
from bms_studio.ui.themes.design_tokens import CONTROL_HEIGHT, ICON_MD
from bms_studio.ui.themes.theme_manager import active_tokens

_VARIANT_OBJECT_NAMES = {
    "default": "",
    "primary": "PrimaryButton",
    "success": "SuccessButton",
    "warning": "WarningButton",
    "danger": "DangerButton",
    "ghost": "GhostButton",
    "estop": "EStopButton",
}


class ThemedButton(QPushButton):
    """QPushButton that keeps its SVG icon recolored automatically on live theme changes."""

    def __init__(
        self,
        text: str = "",
        *,
        variant: str = "default",
        icon_name: Optional[str] = None,
        icon_size: int = ICON_MD,
        tooltip: str = "",
        parent: Optional[QWidget] = None,
    ) -> None:
        super().__init__(text, parent)
        self._variant = variant
        self._icon_name = icon_name
        self._icon_size = icon_size

        obj = _VARIANT_OBJECT_NAMES.get(variant, "")
        if obj:
            self.setObjectName(obj)
        self.setMinimumHeight(CONTROL_HEIGHT)
        self.setAutoDefault(False)
        if tooltip:
            self.setToolTip(tooltip)
        self._refresh_icon()

    def set_icon_name(self, icon_name: Optional[str]) -> None:
        self._icon_name = icon_name
        self._refresh_icon()

    def _icon_color(self) -> str:
        tok = active_tokens()
        if not self.isEnabled():
            return tok.text_disabled
        if self._variant in ("primary", "success", "estop"):
            return "#FFFFFF"
        if self._variant == "danger":
            return tok.err_fg
        if self._variant == "warning":
            return tok.warn_fg
        return tok.text_secondary

    def _refresh_icon(self) -> None:
        if not self._icon_name:
            return
        self.setIconSize(QSize(self._icon_size, self._icon_size))
        self.setIcon(get_icon(self._icon_name, self._icon_color(), self._icon_size))

    def changeEvent(self, event: QEvent) -> None:
        super().changeEvent(event)
        if event.type() in (
            QEvent.Type.PaletteChange,
            QEvent.Type.StyleChange,
            QEvent.Type.EnabledChange,
        ):
            self._refresh_icon()


def make_button(
    text: str,
    *,
    variant: str = "default",
    icon_name: Optional[str] = None,
    tooltip: str = "",
    parent: Optional[QWidget] = None,
) -> ThemedButton:
    """Convenience factory returning a uniformly sized ThemedButton."""
    return ThemedButton(
        text,
        variant=variant,
        icon_name=icon_name,
        tooltip=tooltip,
        parent=parent,
    )
