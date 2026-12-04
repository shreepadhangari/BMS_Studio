"""Daytime laboratory Light Theme tokens calibrated for crisp legibility."""

from bms_studio.ui.themes.design_tokens import ThemeTokens

LIGHT_THEME = ThemeTokens(
    name="Light",
    is_dark=False,

    bg_main="#F5F7FA",
    bg_surface="#FFFFFF",
    bg_surface_alt="#EDF1F5",
    bg_elevated="#FFFFFF",
    bg_hover="#E5ECF3",
    bg_selection="#DCEBFA",

    border="#D5DDE6",
    border_strong="#B8C4D1",
    border_focus="#2563EB",

    text_primary="#182230",
    text_secondary="#415164",
    text_muted="#526174",
    text_inverse="#FFFFFF",
    text_disabled="#8A96A6",

    accent="#2563EB",
    accent_hover="#1D4ED8",
    accent_pressed="#1E40AF",
    accent_soft="#EFF6FF",

    ok_fg="#15803D",
    ok_bg="#ECFDF5",
    ok_border="#86EFAC",

    warn_fg="#B45309",
    warn_bg="#FFFBEB",
    warn_border="#FCD34D",

    err_fg="#B91C1C",
    err_bg="#FEF2F2",
    err_border="#FCA5A5",

    info_fg="#1D4ED8",
    info_bg="#EFF6FF",
    info_border="#93C5FD",

    idle_fg="#475569",
    idle_bg="#F1F5F9",
    idle_border="#CBD5E1",

    estop_bg="#DC2626",
    estop_hover="#B91C1C",
    estop_pressed="#991B1B",
    estop_fg="#FFFFFF",

    chart_bg="#FFFFFF",
    chart_grid="#DDE4EC",
    chart_axis="#64748B",
    chart_text="#1E293B",
    chart_cursor="#0F172A",
    cell_colors=(
        "#1D4ED8", "#B45309", "#047857", "#BE123C",
        "#6D28D9", "#0F766E", "#A16207", "#9D174D",
        "#2563EB", "#15803D", "#C2410C", "#E11D48",
        "#7C3AED", "#0D9488", "#CA8A04", "#475569",
    ),
    thermal_colors=("#1D4ED8", "#15803D", "#0F766E", "#65A30D", "#C2410C", "#B45309"),
    soc_colors=("#1D4ED8", "#64748B", "#15803D", "#7C3AED", "#BE123C", "#B45309"),
)
