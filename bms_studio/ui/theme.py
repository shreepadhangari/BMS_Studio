"""Industrial dark HMI theme and reusable styling helpers for BMS Studio."""

from __future__ import annotations

INDUSTRIAL_DARK_QSS = """
QMainWindow, QWidget {
    background-color: #0e131a;
    color: #e2e8f0;
    font-family: "Inter", "Segoe UI", "Noto Sans", sans-serif;
    font-size: 13px;
}

QFrame#SafetyBar {
    background-color: #151c26;
    border-bottom: 2px solid #263244;
}

QFrame#Sidebar {
    background-color: #121821;
    border-right: 1px solid #253041;
}

QPushButton#NavButton {
    text-align: left;
    padding: 11px 14px;
    border: none;
    border-radius: 6px;
    color: #94a3b8;
    background-color: transparent;
    font-weight: 600;
}

QPushButton#NavButton:hover {
    background-color: #1c2636;
    color: #f8fafc;
}

QPushButton#NavButton:checked {
    background-color: #1e3a5f;
    color: #38bdf8;
    border-left: 3px solid #38bdf8;
}

QFrame#Card, QGroupBox {
    background-color: #161e29;
    border: 1px solid #263244;
    border-radius: 8px;
}

QGroupBox {
    margin-top: 12px;
    padding-top: 14px;
    font-weight: 600;
    color: #cbd5e1;
}

QGroupBox::title {
    subcontrol-origin: margin;
    subcontrol-position: top left;
    left: 10px;
    padding: 0 6px;
    color: #7dd3fc;
}

QLabel#MetricValue {
    font-family: "JetBrains Mono", "Consolas", "DejaVu Sans Mono", monospace;
    font-size: 17px;
    font-weight: 700;
    color: #f8fafc;
}

QLabel#MetricLabel {
    font-size: 11px;
    color: #94a3b8;
    font-weight: 600;
}

QLabel#PageTitle {
    font-size: 19px;
    font-weight: 700;
    color: #f1f5f9;
}

QPushButton {
    background-color: #233044;
    color: #e2e8f0;
    border: 1px solid #334155;
    border-radius: 5px;
    padding: 6px 12px;
    font-weight: 600;
}

QPushButton:hover {
    background-color: #2d3f59;
    border-color: #475569;
}

QPushButton:disabled {
    background-color: #18202c;
    color: #64748b;
    border-color: #222c3c;
}

QPushButton#PrimaryButton {
    background-color: #0284c7;
    border-color: #0ea5e9;
    color: #ffffff;
}

QPushButton#PrimaryButton:hover {
    background-color: #0369a1;
}

QPushButton#SuccessButton {
    background-color: #15803d;
    border-color: #22c55e;
    color: #ffffff;
}

QPushButton#SuccessButton:hover {
    background-color: #166534;
}

QPushButton#WarningButton {
    background-color: #b45309;
    border-color: #f59e0b;
    color: #ffffff;
}

QPushButton#DangerButton, QPushButton#EStopButton {
    background-color: #b91c1c;
    border: 2px solid #f87171;
    color: #ffffff;
    font-weight: 800;
}

QPushButton#EStopButton {
    font-size: 14px;
    padding: 8px 18px;
    border-radius: 6px;
}

QPushButton#DangerButton:hover, QPushButton#EStopButton:hover {
    background-color: #dc2626;
}

QLineEdit, QSpinBox, QDoubleSpinBox, QComboBox, QPlainTextEdit, QTextEdit {
    background-color: #0b1017;
    color: #f8fafc;
    border: 1px solid #334155;
    border-radius: 4px;
    padding: 4px 8px;
    selection-background-color: #0284c7;
}

QTableWidget, QTableView {
    background-color: #0f151e;
    alternate-background-color: #141c27;
    gridline-color: #243041;
    border: 1px solid #263244;
    border-radius: 4px;
}

QHeaderView::section {
    background-color: #1a2433;
    color: #cbd5e1;
    padding: 5px 8px;
    border: none;
    border-right: 1px solid #263244;
    border-bottom: 1px solid #263244;
    font-weight: 600;
}

QTabWidget::pane {
    border: 1px solid #263244;
    background-color: #131a24;
    border-radius: 6px;
}

QTabBar::tab {
    background-color: #18212e;
    color: #94a3b8;
    padding: 8px 14px;
    margin-right: 2px;
    border-top-left-radius: 5px;
    border-top-right-radius: 5px;
    font-weight: 600;
}

QTabBar::tab:selected {
    background-color: #1f2d40;
    color: #38bdf8;
    border-bottom: 2px solid #38bdf8;
}

QScrollBar:vertical {
    background: #0e131a;
    width: 10px;
}

QScrollBar::handle:vertical {
    background: #334155;
    border-radius: 5px;
    min-height: 20px;
}
"""


def status_pill_style(kind: str) -> str:
    """Return consistent badge stylesheet for ok / warn / err / sim / idle states."""
    palette = {
        "ok": ("#052e16", "#22c55e", "#4ade80"),
        "warn": ("#451a03", "#f59e0b", "#fbbf24"),
        "err": ("#450a0a", "#ef4444", "#fca5a5"),
        "info": ("#082f49", "#0ea5e9", "#7dd3fc"),
        "idle": ("#1e293b", "#475569", "#cbd5e1"),
    }
    bg, border, fg = palette.get(kind, palette["idle"])
    return (
        f"background-color: {bg}; border: 1px solid {border}; color: {fg}; "
        "border-radius: 10px; padding: 2px 9px; font-weight: 700; font-size: 11px;"
    )
