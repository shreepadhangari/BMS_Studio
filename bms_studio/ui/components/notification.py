"""Non-modal notification banner grouping repeated non-critical alerts safely."""

from __future__ import annotations

from typing import Dict, List, Optional

from PySide6.QtCore import QEvent, Qt
from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel, QWidget

from bms_studio.ui.components.buttons import make_button
from bms_studio.ui.resources import get_icon
from bms_studio.ui.themes.design_tokens import ICON_SM
from bms_studio.ui.themes.theme_manager import active_tokens, apply_tone


class AlertBanner(QFrame):
    """Unobtrusive dismissible banner aggregating repeated warnings without blocking workflow."""

    def __init__(self, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self.setObjectName("NotificationBanner")
        self._tone = "info"
        self._dismissed_key: str = ""
        self._counts: Dict[str, int] = {}

        row = QHBoxLayout(self)
        row.setContentsMargins(12, 5, 10, 5)
        row.setSpacing(8)

        self._icon = QLabel()
        row.addWidget(self._icon)

        self._text = QLabel("")
        self._text.setWordWrap(True)
        self._text.setTextFormat(Qt.TextFormat.PlainText)
        row.addWidget(self._text, 1)

        self.btn_dismiss = make_button("Dismiss", variant="ghost")
        self.btn_dismiss.setMinimumHeight(22)
        self.btn_dismiss.clicked.connect(self._on_dismiss)
        row.addWidget(self.btn_dismiss)
        self.hide()

    def update_conditions(self, messages: List[str], critical: bool) -> None:
        """Display grouped alerts cleanly; critical faults cannot stay suppressed."""
        if not messages:
            self._counts.clear()
            self._dismissed_key = ""
            self.hide()
            return

        grouped: List[str] = []
        seen: set[str] = set()
        for msg in messages:
            if msg in seen:
                continue
            seen.add(msg)
            self._counts[msg] = self._counts.get(msg, 0) + 1
            count = self._counts[msg]
            grouped.append(f"{msg} (x{count})" if not critical and count > 3 else msg)

        key = "|".join(seen)
        if not critical and key == self._dismissed_key:
            return

        self._tone = "err" if critical else "warn"
        self._text.setText("   ·   ".join(grouped))
        apply_tone(self, self._tone)
        self.btn_dismiss.setVisible(not critical)
        self._refresh_icon()
        self.show()

    def _on_dismiss(self) -> None:
        self._dismissed_key = "|".join(sorted(self._counts.keys()))
        self.hide()

    def _refresh_icon(self) -> None:
        tok = active_tokens()
        icon_name = "error" if self._tone == "err" else "warning"
        fg = tok.err_fg if self._tone == "err" else tok.warn_fg
        self._icon.setPixmap(get_icon(icon_name, fg, ICON_SM).pixmap(ICON_SM, ICON_SM))

    def changeEvent(self, event: QEvent) -> None:
        super().changeEvent(event)
        if event.type() in (QEvent.Type.PaletteChange, QEvent.Type.StyleChange):
            self._refresh_icon()
