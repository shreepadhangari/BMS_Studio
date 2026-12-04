"""Centralized runtime theme manager supporting Light, Dark, and System modes."""

from __future__ import annotations

from pathlib import Path
from string import Template
from typing import Dict

import pyqtgraph as pg
from PySide6.QtCore import QObject, QSettings, Qt, Signal
from PySide6.QtGui import QColor, QFont, QFontDatabase, QPalette
from PySide6.QtWidgets import QApplication, QLabel, QTableWidget, QTableWidgetItem, QWidget

from bms_studio.ui.resources import write_qss_indicator_svgs
from bms_studio.ui.themes.dark_theme import DARK_THEME
from bms_studio.ui.themes.design_tokens import ThemeTokens, UI_FONT_FAMILIES
from bms_studio.ui.themes.light_theme import LIGHT_THEME

_THEMES_DIR = Path(__file__).resolve().parent
THEMES: Dict[str, ThemeTokens] = {
    "Light": LIGHT_THEME,
    "Dark": DARK_THEME,
}
ITEM_TONE_ROLE = Qt.ItemDataRole.UserRole + 41


def active_tokens() -> ThemeTokens:
    """Return the active ThemeTokens from the current QApplication instance."""
    app = QApplication.instance()
    if app is not None:
        name = app.property("bmsTheme")
        if name in THEMES:
            return THEMES[name]
    return LIGHT_THEME


def apply_tone(widget: QWidget, kind: str) -> None:
    """Update a widget's dynamic `tone` property and force crisp Qt style repolish."""
    norm = {"muted": "idle", "accent": "info"}.get(kind, kind)
    if widget.property("tone") != norm:
        widget.setProperty("tone", norm)
        widget.style().unpolish(widget)
        widget.style().polish(widget)
        widget.update()


def apply_table_item_tone(item: QTableWidgetItem, kind: str, with_bg: bool = False) -> None:
    """Apply theme-aware semantic foreground (and optional soft fill) to a table cell."""
    tok = active_tokens()
    norm = {"muted": "idle", "accent": "info"}.get(kind, kind)
    fg_map = {
        "ok": tok.ok_fg,
        "warn": tok.warn_fg,
        "err": tok.err_fg,
        "info": tok.info_fg,
        "idle": tok.idle_fg,
    }
    bg_map = {
        "ok": tok.ok_bg,
        "warn": tok.warn_bg,
        "err": tok.err_bg,
        "info": tok.info_bg,
        "idle": tok.bg_surface,
    }
    item.setData(ITEM_TONE_ROLE, (norm, bool(with_bg)))
    item.setForeground(QColor(fg_map.get(norm, tok.text_primary)))
    if with_bg:
        item.setBackground(QColor(bg_map.get(norm, tok.bg_surface)))


def refresh_table_tones(root: QWidget) -> None:
    """Re-tint every semantic QTableWidget cell inside `root` after a live theme switch."""
    for table in root.findChildren(QTableWidget):
        for r in range(table.rowCount()):
            for c in range(table.columnCount()):
                item = table.item(r, c)
                if item is None:
                    continue
                meta = item.data(ITEM_TONE_ROLE)
                if meta:
                    if isinstance(meta, tuple):
                        apply_table_item_tone(item, meta[0], with_bg=bool(meta[1]))
                    else:
                        apply_table_item_tone(item, str(meta))


def load_qss_text(theme_name: str, indicator_paths: Dict[str, str]) -> str:
    """Load `light.qss` or `dark.qss` from disk and resolve arrow/check SVG paths."""
    filename = "dark.qss" if theme_name == "Dark" else "light.qss"
    qss_path = _THEMES_DIR / filename
    raw = qss_path.read_text(encoding="utf-8")
    return Template(raw).safe_substitute(indicator_paths)


class ThemeManager(QObject):
    """Manages runtime Light/Dark/System theme switching and persistent preference."""

    changed = Signal(object)  # Emits active ThemeTokens

    def __init__(self, config_dir: Path, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self._config_dir = Path(config_dir)
        self._app = QApplication.instance()
        self._settings = QSettings(str(self._config_dir / "appearance.ini"), QSettings.Format.IniFormat)
        pref = str(self._settings.value("theme", "System"))
        self._preference = pref if pref in ("System", "Light", "Dark") else "System"

        if self._app is not None:
            self._app.setStyle("Fusion")
            available = set(QFontDatabase.families())
            if not available:
                # Offscreen Qt on Windows/minimal Linux containers may start without system fonts
                for candidate in (
                    Path("C:/Windows/Fonts/segoeui.ttf"),
                    Path("C:/Windows/Fonts/segoeuib.ttf"),
                    Path("C:/Windows/Fonts/consola.ttf"),
                    Path("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"),
                    Path("/usr/share/fonts/truetype/dejavu/DejaVuSansMono.ttf"),
                    Path("/usr/share/fonts/truetype/noto/NotoSans-Regular.ttf"),
                ):
                    if candidate.exists():
                        QFontDatabase.addApplicationFont(str(candidate))
                available = set(QFontDatabase.families())
            for family in UI_FONT_FAMILIES:
                if family in available:
                    self._app.setFont(QFont(family, 10))
                    break
            try:
                self._app.styleHints().colorSchemeChanged.connect(self._on_system_scheme_changed)
            except Exception:
                pass
        self.apply()

    @property
    def preference(self) -> str:
        return self._preference

    @property
    def tokens(self) -> ThemeTokens:
        return active_tokens()

    def resolved_theme_name(self) -> str:
        if self._preference == "System" and self._app is not None:
            try:
                if self._app.styleHints().colorScheme() == Qt.ColorScheme.Dark:
                    return "Dark"
            except Exception:
                pass
            return "Light"
        return self._preference if self._preference in THEMES else "Light"

    def _on_system_scheme_changed(self, _scheme: object = None) -> None:
        if self._preference == "System":
            self.apply()

    def choose(self, preference: str) -> None:
        """Persist and apply a new theme preference (`System`, `Light`, `Dark`)."""
        if preference not in ("System", "Light", "Dark"):
            return
        if preference == self._preference:
            return
        self._preference = preference
        self._settings.setValue("theme", preference)
        self._settings.sync()
        self.apply()

    def cycle_theme(self) -> str:
        """Toggle directly between Light and Dark based on resolved active appearance."""
        next_name = "Light" if self.resolved_theme_name() == "Dark" else "Dark"
        self.choose(next_name)
        return next_name

    def apply(self) -> ThemeTokens:
        """Apply QPalette, QSS, and PyQtGraph defaults cleanly without affecting hardware."""
        name = self.resolved_theme_name()
        tok = THEMES[name]
        ind_dir = self._config_dir / "_theme_cache" / name.lower()
        ind_paths = write_qss_indicator_svgs(ind_dir, tok.text_secondary, "#FFFFFF")
        qss = load_qss_text(name, ind_paths)

        pg.setConfigOptions(
            antialias=False,
            useOpenGL=False,
            background=tok.chart_bg,
            foreground=tok.chart_text,
        )

        if self._app is not None:
            self._app.setProperty("bmsTheme", name)
            pal = QPalette()
            pal_roles = {
                QPalette.ColorRole.Window: tok.bg_main,
                QPalette.ColorRole.WindowText: tok.text_primary,
                QPalette.ColorRole.Base: tok.bg_surface,
                QPalette.ColorRole.AlternateBase: tok.bg_surface_alt,
                QPalette.ColorRole.Text: tok.text_primary,
                QPalette.ColorRole.Button: tok.bg_surface,
                QPalette.ColorRole.ButtonText: tok.text_primary,
                QPalette.ColorRole.Highlight: tok.bg_selection,
                QPalette.ColorRole.HighlightedText: tok.text_primary,
                QPalette.ColorRole.ToolTipBase: tok.bg_elevated,
                QPalette.ColorRole.ToolTipText: tok.text_primary,
                QPalette.ColorRole.PlaceholderText: tok.text_muted,
                QPalette.ColorRole.Light: tok.bg_surface_alt,
                QPalette.ColorRole.Mid: tok.border,
                QPalette.ColorRole.Dark: tok.border_strong,
                QPalette.ColorRole.Link: tok.accent,
            }
            for role, color_hex in pal_roles.items():
                pal.setColor(role, QColor(color_hex))
            self._app.setPalette(pal)
            self._app.setStyleSheet(qss)

        self.changed.emit(tok)
        return tok
