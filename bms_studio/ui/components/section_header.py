"""Structured page headers, section titles, and collapsible technical panels."""

from __future__ import annotations

from typing import Optional

from PySide6.QtCore import QEvent, QSize, Qt
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from bms_studio.ui.resources import get_icon
from bms_studio.ui.themes.design_tokens import ICON_SM
from bms_studio.ui.themes.theme_manager import active_tokens


class PageHeader(QWidget):
    """Clean top header bar for workflow pages avoiding title clipping on 1280px screens."""

    def __init__(
        self,
        title: str,
        subtitle: str = "",
        parent: Optional[QWidget] = None,
    ) -> None:
        super().__init__(parent)
        row = QHBoxLayout(self)
        row.setContentsMargins(0, 0, 0, 4)
        row.setSpacing(12)

        text_col = QVBoxLayout()
        text_col.setSpacing(2)
        self.lbl_title = QLabel(title)
        self.lbl_title.setObjectName("PageTitle")
        self.lbl_title.setTextFormat(Qt.TextFormat.PlainText)
        text_col.addWidget(self.lbl_title)

        self.lbl_subtitle = QLabel(subtitle)
        self.lbl_subtitle.setObjectName("Muted")
        self.lbl_subtitle.setTextFormat(Qt.TextFormat.PlainText)
        self.lbl_subtitle.setVisible(bool(subtitle))
        text_col.addWidget(self.lbl_subtitle)
        row.addLayout(text_col, 1)

        self.actions_layout = QHBoxLayout()
        self.actions_layout.setSpacing(8)
        row.addLayout(self.actions_layout)

    def add_action(self, widget: QWidget) -> None:
        self.actions_layout.addWidget(widget)


class SectionHeader(QWidget):
    """Consistent compact section title with optional right-aligned toolbar controls."""

    def __init__(self, title: str, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        row = QHBoxLayout(self)
        row.setContentsMargins(0, 2, 0, 2)
        row.setSpacing(8)

        self.lbl_title = QLabel(title)
        self.lbl_title.setObjectName("SectionTitle")
        self.lbl_title.setTextFormat(Qt.TextFormat.PlainText)
        row.addWidget(self.lbl_title)
        row.addStretch(1)

        self.right_layout = QHBoxLayout()
        self.right_layout.setSpacing(6)
        row.addLayout(self.right_layout)

    def add_control(self, widget: QWidget) -> None:
        self.right_layout.addWidget(widget)


class CollapsibleSection(QFrame):
    """Native bordered disclosure drawer for optional logs, fault injection, or advanced tools."""

    def __init__(
        self,
        title: str,
        *,
        expanded: bool = False,
        parent: Optional[QWidget] = None,
    ) -> None:
        super().__init__(parent)
        self.setObjectName("Panel")
        outer = QVBoxLayout(self)
        outer.setContentsMargins(10, 6, 10, 8)
        outer.setSpacing(6)

        hdr = QHBoxLayout()
        hdr.setSpacing(8)
        self.btn_toggle = QToolButton()
        self.btn_toggle.setObjectName("GhostButton")
        self.btn_toggle.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        self.btn_toggle.setText(title)
        self.btn_toggle.setCheckable(True)
        self.btn_toggle.setChecked(expanded)
        self.btn_toggle.toggled.connect(self._on_toggled)
        hdr.addWidget(self.btn_toggle)
        hdr.addStretch(1)

        self.header_right = QHBoxLayout()
        self.header_right.setSpacing(6)
        hdr.addLayout(self.header_right)
        outer.addLayout(hdr)

        self.content = QWidget()
        self.content_layout = QVBoxLayout(self.content)
        self.content_layout.setContentsMargins(0, 4, 0, 0)
        self.content_layout.setSpacing(6)
        self.content.setVisible(expanded)
        outer.addWidget(self.content)
        self._sync_chevron(expanded)

    def _on_toggled(self, checked: bool) -> None:
        self.content.setVisible(checked)
        self._sync_chevron(checked)

    def _sync_chevron(self, expanded: bool) -> None:
        tok = active_tokens()
        icon_name = "chevron_up" if expanded else "chevron_down"
        self.btn_toggle.setIconSize(QSize(ICON_SM, ICON_SM))
        self.btn_toggle.setIcon(get_icon(icon_name, tok.text_secondary, ICON_SM))

    def set_expanded(self, expanded: bool) -> None:
        self.btn_toggle.setChecked(expanded)

    def changeEvent(self, event: QEvent) -> None:
        super().changeEvent(event)
        if event.type() in (QEvent.Type.PaletteChange, QEvent.Type.StyleChange):
            self._sync_chevron(self.btn_toggle.isChecked())
