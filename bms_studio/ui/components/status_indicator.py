"""Semantic status badge coupling icon + text label + accessible theme contrast."""

from __future__ import annotations

from typing import Optional

from PySide6.QtCore import QEvent, Qt
from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel, QSizePolicy, QWidget

from bms_studio.ui.resources import get_icon
from bms_studio.ui.themes.design_tokens import ICON_SM
from bms_studio.ui.themes.theme_manager import active_tokens, apply_tone

_TONE_DEFAULT_ICON = {
    "ok": "check",
    "warn": "warning",
    "err": "error",
    "info": "info",
    "idle": "info",
}


class StatusBadge(QFrame):
    """Compact semantic indicator pairing an SVG status glyph with a plain text label."""

    def __init__(
        self,
        text: str = "Disconnected",
        tone_kind: str = "idle",
        *,
        icon_name: Optional[str] = None,
        show_icon: bool = True,
        parent: Optional[QWidget] = None,
    ) -> None:
        super().__init__(parent)
        self._tone = tone_kind
        self.setSizePolicy(QSizePolicy.Policy.Maximum, QSizePolicy.Policy.Fixed)
        self._icon_name = icon_name or _TONE_DEFAULT_ICON.get(tone_kind, "info")
        self._explicit_icon = icon_name is not None
        self._show_icon = show_icon

        row = QHBoxLayout(self)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(4)

        self._lbl_icon = QLabel()
        self._lbl_icon.setVisible(show_icon)
        row.addWidget(self._lbl_icon)

        self._lbl_text = QLabel(text)
        self._lbl_text.setObjectName("StatusBadge")
        self._lbl_text.setTextFormat(Qt.TextFormat.PlainText)
        row.addWidget(self._lbl_text)

        self.set_status(text, tone_kind, icon_name=icon_name)

    def set_status(
        self,
        text: str,
        tone_kind: str = "idle",
        *,
        icon_name: Optional[str] = None,
        tooltip: str = "",
    ) -> None:
        self._tone = tone_kind
        if icon_name is not None:
            self._icon_name = icon_name
            self._explicit_icon = True
        elif not self._explicit_icon:
            self._icon_name = _TONE_DEFAULT_ICON.get(tone_kind, "info")

        self._lbl_text.setText(text)
        apply_tone(self._lbl_text, tone_kind)
        if tooltip:
            self.setToolTip(tooltip)
        self._refresh_icon()

    def text(self) -> str:
        return self._lbl_text.text()

    def _refresh_icon(self) -> None:
        if not self._show_icon:
            return
        tok = active_tokens()
        fg = getattr(tok, f"{self._tone}_fg", tok.idle_fg)
        self._lbl_icon.setPixmap(get_icon(self._icon_name, fg, ICON_SM).pixmap(ICON_SM, ICON_SM))

    def changeEvent(self, event: QEvent) -> None:
        super().changeEvent(event)
        if event.type() in (QEvent.Type.PaletteChange, QEvent.Type.StyleChange):
            self._refresh_icon()
