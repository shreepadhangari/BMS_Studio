"""Centralized design tokens (4px/8px grid, typography, semantic and chart palettes)."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Tuple

# 4px / 8px layout rhythm
SP_2 = 2
SP_4 = 4
SP_8 = 8
SP_12 = 12
SP_16 = 16
SP_24 = 24
SP_32 = 32

RADIUS_SM = 3
RADIUS_MD = 4
RADIUS_LG = 6

ICON_SM = 15
ICON_MD = 18
ICON_LG = 22

CONTROL_HEIGHT = 28
HEADER_HEIGHT = 40
SAFETY_BAR_HEIGHT = 54
STATUS_BAR_HEIGHT = 26

UI_FONT_FAMILIES: Tuple[str, ...] = (
    "Inter",
    "Noto Sans",
    "IBM Plex Sans",
    "Segoe UI",
    "DejaVu Sans",
)

MONO_FONT_FAMILIES: str = '"JetBrains Mono", "Consolas", "DejaVu Sans Mono", monospace'


@dataclass(frozen=True)
class ThemeTokens:
    """Complete immutable visual token set for a BMS Studio theme."""

    name: str
    is_dark: bool

    # Surfaces & Backgrounds
    bg_main: str
    bg_surface: str
    bg_surface_alt: str
    bg_elevated: str
    bg_hover: str
    bg_selection: str

    # Borders
    border: str
    border_strong: str
    border_focus: str

    # Typography
    text_primary: str
    text_secondary: str
    text_muted: str
    text_inverse: str
    text_disabled: str

    # Primary Accent
    accent: str
    accent_hover: str
    accent_pressed: str
    accent_soft: str

    # Semantic States (FG + Soft Fill + Subtle Border)
    ok_fg: str
    ok_bg: str
    ok_border: str

    warn_fg: str
    warn_bg: str
    warn_border: str

    err_fg: str
    err_bg: str
    err_border: str

    info_fg: str
    info_bg: str
    info_border: str

    idle_fg: str
    idle_bg: str
    idle_border: str

    # Reserved Safety Action
    estop_bg: str
    estop_hover: str
    estop_pressed: str
    estop_fg: str

    # Scientific Chart Tokens
    chart_bg: str
    chart_grid: str
    chart_axis: str
    chart_text: str
    chart_cursor: str
    cell_colors: Tuple[str, ...]
    thermal_colors: Tuple[str, ...]
    soc_colors: Tuple[str, ...]
