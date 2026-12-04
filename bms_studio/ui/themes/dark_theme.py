"""Restrained charcoal-slate Dark Theme tokens tuned for benchtop low-glare use."""

from bms_studio.ui.themes.design_tokens import ThemeTokens

DARK_THEME = ThemeTokens(
    name="Dark",
    is_dark=True,

    bg_main="#11151B",
    bg_surface="#191F27",
    bg_surface_alt="#222A34",
    bg_elevated="#252E39",
    bg_hover="#2A3442",
    bg_selection="#203752",

    border="#343D49",
    border_strong="#465263",
    border_focus="#60A5FA",

    text_primary="#E6EBF2",
    text_secondary="#BDC7D4",
    text_muted="#95A4B6",
    text_inverse="#FFFFFF",
    text_disabled="#627082",

    accent="#2563EB",
    accent_hover="#3B82F6",
    accent_pressed="#1D4ED8",
    accent_soft="#1B2E46",

    ok_fg="#4ADE80",
    ok_bg="#132A1F",
    ok_border="#226B46",

    warn_fg="#FBBF24",
    warn_bg="#2B2112",
    warn_border="#785116",

    err_fg="#F87171",
    err_bg="#32181B",
    err_border="#872930",

    info_fg="#60A5FA",
    info_bg="#182B42",
    info_border="#2F5985",

    idle_fg="#9AA8B8",
    idle_bg="#222A34",
    idle_border="#3A4554",

    estop_bg="#C81E2B",
    estop_hover="#DC2626",
    estop_pressed="#991B1B",
    estop_fg="#FFFFFF",

    chart_bg="#161C24",
    chart_grid="#2A3441",
    chart_axis="#8E9DAD",
    chart_text="#DCE4EE",
    chart_cursor="#E6EBF2",
    cell_colors=(
        "#60A5FA", "#34D399", "#FBBF24", "#FB7185",
        "#C084FC", "#2DD4BF", "#FACC15", "#F472B6",
        "#93C5FD", "#6EE7B7", "#FDBA74", "#FDA4AF",
        "#D8B4FE", "#5EEAD4", "#FDE047", "#94A3B8",
    ),
    thermal_colors=("#60A5FA", "#34D399", "#2DD4BF", "#A3E635", "#FB923C", "#FACC15"),
    soc_colors=("#60A5FA", "#94A3B8", "#4ADE80", "#C084FC", "#FB7185", "#FBBF24"),
)
