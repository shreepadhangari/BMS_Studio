# BMS Studio — Design System and UI Architecture

## 1. Visual Philosophy & Engineering Constraints

BMS Studio is designed as a daytime-usable, industrial battery-testing desktop workstation built natively on **PySide6 (Qt 6)** and **PyQtGraph** for Raspberry Pi 5 (ARM64 / Linux desktop) as well as developer Linux/Windows environments.

- **Restraint and clarity**: Neutral architectural grays and clean hairline borders keep focus on electrical measurements, hardware limits, protection readbacks, and active test progress.
- **No decorative chrome**: Zero glassmorphism, glow effects, gradient cards, or redundant badges.
- **Reserved safety red**: Saturated crimson (`estop_bg`: `#DC2626` Light / `#C81E2B` Dark) is reserved exclusively for **EMERGENCY STOP**; no decorative card or banner shares that visual urgency.
- **Dual calibrated themes**:
  - **Light Theme** (`LIGHT_THEME`): High-legibility daytime laboratory palette (`#F5F7FA` canvas, `#FFFFFF` instrument panels, `#182230` primary ink).
  - **Dark Theme** (`DARK_THEME`): Charcoal-slate low-glare benchtop palette (`#11151B` canvas, `#191F27` panels, `#E6EBF2` ink).
  - **System Default**: Queries Qt desktop color scheme (`Qt.ColorScheme.Dark` / `Light`) and switches automatically or manually at runtime via `ThemeManager` (`System`, `Light`, `Dark`) persisted in `QSettings`, with zero interruption to running tests, polling threads, controllers, or CSV recording.

---

## 2. Layout Grid, Spacing, and Dimensions

Defined in `bms_studio/ui/themes/design_tokens.py`:

| Constant | Value | Usage |
|---|---|---|
| `SP_2` .. `SP_32` | `2, 4, 8, 12, 16, 24, 32 px` | 4px/8px structural rhythm |
| `RADIUS_SM / MD / LG` | `3 / 4 / 6 px` | Inputs, buttons, panels, cards |
| `ICON_SM / MD / LG` | `15 / 18 / 22 px` | Inline, toolbar, and header icons |
| `CONTROL_HEIGHT` | `28 px` | Standard form controls, combos, spinboxes |
| `HEADER_HEIGHT` | `40 px` | Global workstation titlebar |
| `SAFETY_BAR_HEIGHT` | `54 px` | Persistent telemetry and E-STOP bar |
| `STATUS_BAR_HEIGHT` | `26 px` | Bottom heartbeat and CSV status footer |

Target responsive envelope: tested across **1920x1080**, **1380x860**, and compact **1280x720** desktop resolutions with collapsible left navigation (`204 px` expanded / `52 px` icon-only collapsed) and scrollable dense forms.

---

## 3. Typography Hierarchy

- **Sans-serif UI family**: `UI_FONT_FAMILIES` (`Inter`, `Noto Sans`, `IBM Plex Sans`, `Segoe UI`, `DejaVu Sans`) loaded with tabular alignment for labels, titles, and buttons.
- **Monospace numeric family**: `MONO_FONT_FAMILIES` (`"JetBrains Mono", "Consolas", "DejaVu Sans Mono", monospace`) applied via QSS object roles (`MetricValue`, `MetricValueCompact`, `Readout`, and numeric table items) to prevent digit jitter at 1–5 Hz telemetry refresh rates.

---

## 4. Semantic Color Roles (`ThemeTokens`)

All status badges, banner alerts, safety indicators, and plot series draw strictly from `ThemeTokens`:

| Role | Light (`fg / bg / border`) | Dark (`fg / bg / border`) | Meaning |
|---|---|---|---|
| `ok` | `#15803D / #ECFDF5 / #86EFAC` | `#4ADE80 / #132A1F / #226B46` | Connected, Passed, Safe, Recording |
| `warn` | `#B45309 / #FFFBEB / #FCD34D` | `#FBBF24 / #2B2112 / #785116` | Warning, Paused, SafetyShield Clamped, Quantized |
| `err` | `#B91C1C / #FEF2F2 / #FCA5A5` | `#F87171 / #32181B / #872930` | Fault, Protection Trip, Latched E-STOP, Blocked |
| `info` | `#1D4ED8 / #EFF6FF / #93C5FD` | `#60A5FA / #182B42 / #2F5985` | Simulation Mode, Active Progress, Info |
| `idle` | `#475569 / #F1F5F9 / #CBD5E1` | `#9AA8B8 / #222A34 / #3A4554` | Disconnected, Unconfigured, Offline |
| `accent` | `#2563EB` | `#2563EB` (focus `#60A5FA`) | Primary action & active navigation border |

Distinct chart palettes (`cell_colors` [16 cells], `thermal_colors` [6 channels], `soc_colors` [6 estimators]) are contrast-tuned per theme.

---

## 5. Vector Iconography & Component Library

### 5.1 Monochrome Stroke SVG Icons (`bms_studio/ui/resources/`)
`get_icon(name, color, size)` renders cached `QIcon` pixmaps colored to the active theme's ink token (`text_primary`, `text_secondary`, `text_inverse`). All asset files (`*.svg` and `*.qss`) are declared in `packaging/BMS_Studio.spec` for PyInstaller ARM64 builds.

### 5.2 Shared Reusable Components (`bms_studio/ui/components/`)

| Component | Module | Responsibility |
|---|---|---|
| `ThemedButton`, `make_button` | `buttons.py` | Standardized button hierarchy (`default`, `primary`, `warning`, `danger`, `estop`, `ghost`) with theme-tinted icons |
| `StatusBadge` | `status_indicator.py` | Semantic tone indicator pill with dynamic `tone` QSS property |
| `MeasurementDisplay`, `MeasurementStrip` | `measurement_display.py` | Monospace engineering telemetry readout cell & multi-cell bar; `format_engineering()` handles unit formatting and `-0.000` sign cleanup |
| `PageHeader`, `SectionHeader`, `CollapsibleSection` | `section_header.py` | Consistent page header with title/subtitle/actions, section header dividers, and animated-free collapsible panels |
| `make_double_spin`, `make_int_spin`, `standardize_forms_and_inputs` | `inputs.py` | Uniform `QDoubleSpinBox` / `QSpinBox` sizing, right-aligned monospace values, clear `::up-arrow`/`::down-arrow`, and accessible form spacing |
| `configure_table`, `make_text_item`, `make_numeric_item` | `data_table.py` | Monospace right-aligned numbers, alternating row tinting, crisp grid headers |
| `InstrumentPanel` | `device_panel.py` | Unified card for Charger (`OWON SPE6103`), Load (`Atorch DL24P`), and BMS (`BQ76952 EVM`) connection & key readouts |
| `AlertBanner` | `notification.py` | Dismissible severity banner without popup spam |
| `SafetyBar` | `safety_bar.py` | Global instrumentation & safety strip (State, Stack V, Current, Max Cell, Min Cell, Temp, FETs, Fault Count, immediate un-modal E-STOP) |
| `SettingsDialog`, `TestHistoryDialog`, `confirm_hazardous_action` | `dialogs.py` | Runtime Theme selector (`System`/`Light`/`Dark`), artifact directory preferences, plugin manager, past run replay picker |

---

## 6. Plot Suite Architecture (`bms_studio/ui/plots/telemetry_plots.py`)

Telemetry plots eliminate mixed-unit Y axes and maintain responsive frame rates even over long sessions:
1. **Pack Overview**: Dedicated stacked charts for **Pack Voltage (V)**, **Pack Current (A)**, **Pack Power (W)** (separate Y axes), plus an event-timeline lane (`EV_CH` / `EV_TH` markers).
2. **Per-Cell Voltages**: 16-channel color-coded curve selector + active-cell distribution bar chart with dashed CUV/COV threshold reference lines.
3. **Thermal Monitor**: BMS Die, TS1/TS2/TS3 thermistors, Charger Temp, and Load MOSFET Temp + dashed OTC/OTD reference lines.
4. **SOC, Ah, Wh & Estimators**: State-of-charge estimators alongside **Charge (Ah)** and **Energy (Wh)** curves.
5. **Live Display Pause**: `Pause Display` decouples screen redraws cleanly while `TestEngine` and CSV recording continue uninterrupted at full acquisition rate.
