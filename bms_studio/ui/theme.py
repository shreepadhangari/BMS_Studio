"""Compatibility facade re-exporting BMS Studio's modular design system."""

from __future__ import annotations

from pathlib import Path

from bms_studio.ui.themes import (
    DARK_THEME as DARK,
    ITEM_TONE_ROLE as ITEM_TONE,
    LIGHT_THEME as LIGHT,
    THEMES,
    ThemeManager,
    active_tokens as colors,
    apply_table_item_tone as item_tone,
    apply_tone as tone,
    load_qss_text,
)

INDUSTRIAL_DARK_QSS = load_qss_text("Dark", {"arrow_down": "", "arrow_up": "", "check_mark": ""})


def status_pill_style(kind: str) -> str:
    """Return theme-coherent inline badge style for legacy callers."""
    tok = colors()
    norm = {"muted": "idle", "accent": "info"}.get(kind, kind)
    fg = getattr(tok, f"{norm}_fg", tok.idle_fg)
    bg = getattr(tok, f"{norm}_bg", tok.idle_bg)
    border = getattr(tok, f"{norm}_border", tok.idle_border)
    return (
        f"background-color: {bg}; border: 1px solid {border}; color: {fg}; "
        "border-radius: 3px; padding: 2px 8px; font-weight: 600; font-size: 11px;"
    )


__all__ = [
    "DARK",
    "LIGHT",
    "THEMES",
    "ITEM_TONE",
    "INDUSTRIAL_DARK_QSS",
    "ThemeManager",
    "colors",
    "tone",
    "item_tone",
    "status_pill_style",
]
