"""SVG icon registry and theme-aware icon rendering for BMS Studio."""

from __future__ import annotations

import re
from functools import lru_cache
from pathlib import Path
from typing import Dict

from PySide6.QtCore import QByteArray, Qt
from PySide6.QtGui import QIcon, QPainter, QPixmap
from PySide6.QtSvg import QSvgRenderer

_ICON_DIR = Path(__file__).resolve().parent / "icons"

# Coherent 24x24px line icons (1.75px uniform stroke, round caps/joins).
_SVG_PATHS: Dict[str, str] = {
    "studio": '<path d="M2 13h4.5l2.5-7 3.5 13 3-8 2 2H22"/><rect x="3" y="4" width="18" height="16" rx="2" opacity="0.35"/>',
    "connections": '<path d="M9 3v4m6-4v4M6 7h12v3a6 6 0 0 1-5 5.9V21h-2v-5.1A6 6 0 0 1 6 10z"/>',
    "battery": '<rect x="3" y="7" width="16" height="10" rx="1.5"/><path d="M21 10v4M7 10v4m4-4v4m4-4v4"/>',
    "setup": '<path d="M4 6h5m4 0h7M4 12h9m4 0h3M4 18h3m4 0h9"/><circle cx="11" cy="6" r="2"/><circle cx="15" cy="12" r="2"/><circle cx="9" cy="18" r="2"/>',
    "run": '<polygon points="6 4 20 12 6 20 6 4"/>',
    "pause": '<rect x="6" y="4" width="4" height="16" rx="1"/><rect x="14" y="4" width="4" height="16" rx="1"/>',
    "halt": '<rect x="5" y="5" width="14" height="14" rx="1.5"/>',
    "plot": '<path d="M3 3v18h18"/><path d="M7 15l4-5 3 2.5L20 6"/>',
    "diagnostics": '<rect x="4" y="4" width="16" height="16" rx="2"/><path d="M8 9l3 3-3 3m5 0h3"/>',
    "history": '<path d="M3 12a9 9 0 1 0 3-6.7L3 8"/><path d="M3 3v5h5"/><path d="M12 7v5l3 2"/>',
    "settings": '<circle cx="12" cy="12" r="3"/><path d="M19.4 15a1.65 1.65 0 0 0 .33 1.82l.06.06a2 2 0 1 1-2.83 2.83l-.06-.06a1.65 1.65 0 0 0-1.82-.33 1.65 1.65 0 0 0-1 1.51V21a2 2 0 1 1-4 0v-.09A1.65 1.65 0 0 0 9 19.4a1.65 1.65 0 0 0-1.82.33l-.06.06a2 2 0 1 1-2.83-2.83l.06-.06a1.65 1.65 0 0 0 .33-1.82 1.65 1.65 0 0 0-1.51-1H3a2 2 0 1 1 0-4h.09A1.65 1.65 0 0 0 4.6 9a1.65 1.65 0 0 0-.33-1.82l-.06-.06a2 2 0 1 1 2.83-2.83l.06.06a1.65 1.65 0 0 0 1.82.33H9a1.65 1.65 0 0 0 1-1.51V3a2 2 0 1 1 4 0v.09a1.65 1.65 0 0 0 1 1.51 1.65 1.65 0 0 0 1.82-.33l.06-.06a2 2 0 1 1 2.83 2.83l-.06.06a1.65 1.65 0 0 0-.33 1.82V9c.26.6.79 1 1.44 1H21a2 2 0 1 1 0 4h-.09a1.65 1.65 0 0 0-1.51 1z"/>',
    "theme_light": '<circle cx="12" cy="12" r="4"/><path d="M12 2v2m0 16v2M4.93 4.93l1.41 1.41m11.32 11.32 1.41 1.41M2 12h2m16 0h2M4.93 19.07l1.41-1.41m11.32-11.32 1.41-1.41"/>',
    "theme_dark": '<path d="M21 12.79A9 9 0 1 1 11.21 3 7 7 0 0 0 21 12.79z"/>',
    "theme_system": '<circle cx="12" cy="12" r="9"/><path d="M12 3v18"/>',
    "stop": '<polygon points="7.86 2 16.14 2 22 7.86 22 16.14 16.14 22 7.86 22 2 16.14 2 7.86 7.86 2"/><rect x="9" y="9" width="6" height="6"/>',
    "sidebar": '<rect x="3" y="4" width="18" height="16" rx="2"/><path d="M9 4v16"/>',
    "refresh": '<path d="M21 12a9 9 0 1 1-2.64-6.36"/><path d="M21 3v6h-6"/>',
    "check": '<circle cx="12" cy="12" r="9"/><path d="M8.5 12.5l2.5 2.5 4.5-5"/>',
    "warning": '<path d="M10.29 3.86L1.82 18a2 2 0 0 0 1.71 3h16.94a2 2 0 0 0 1.71-3L13.71 3.86a2 2 0 0 0-3.42 0z"/><path d="M12 9v4m0 4h.01"/>',
    "error": '<circle cx="12" cy="12" r="9"/><path d="M15 9l-6 6m0-6l6 6"/>',
    "info": '<circle cx="12" cy="12" r="9"/><path d="M12 16v-4m0-4h.01"/>',
    "export": '<path d="M21 15v4a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-4"/><path d="M17 8l-5-5-5 5m5-5v12"/>',
    "import": '<path d="M21 15v4a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-4"/><path d="M7 10l5 5 5-5m-5 5V3"/>',
    "search": '<circle cx="11" cy="11" r="7"/><path d="M21 21l-4.35-4.35"/>',
    "chevron_down": '<path d="M6 9l6 6 6-6"/>',
    "chevron_up": '<path d="M18 15l-6-6-6 6"/>',
    "reset": '<path d="M3 12a9 9 0 1 0 3-6.7L3 8"/><path d="M3 3v5h5"/>',
    "save": '<path d="M19 21H5a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2h11l5 5v11a2 2 0 0 1-2 2z"/><path d="M17 21v-8H7v8M7 3v5h8"/>',
    "camera": '<path d="M23 19a2 2 0 0 1-2 2H3a2 2 0 0 1-2-2V8a2 2 0 0 1 2-2h4l2-3h6l2 3h4a2 2 0 0 1 2 2z"/><circle cx="12" cy="13" r="4"/>',
}


def ensure_svg_files() -> None:
    """Materialize individual `.svg` files under `resources/icons/` if writable."""
    try:
        _ICON_DIR.mkdir(parents=True, exist_ok=True)
        for name, body in _SVG_PATHS.items():
            path = _ICON_DIR / f"{name}.svg"
            svg_text = (
                '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" '
                'fill="none" stroke="currentColor" stroke-width="1.75" '
                'stroke-linecap="round" stroke-linejoin="round">'
                f"{body}</svg>\n"
            )
            if not path.exists() or path.read_text(encoding="utf-8") != svg_text:
                path.write_text(svg_text, encoding="utf-8")
    except OSError:
        pass


@lru_cache(maxsize=256)
def get_icon(name: str, color: str = "#526174", size: int = 18) -> QIcon:
    """Render an SVG icon from `resources/icons/` recolored for the active theme."""
    svg_file = _ICON_DIR / f"{name}.svg"
    if svg_file.exists():
        raw = svg_file.read_text(encoding="utf-8")
        svg = re.sub(r'stroke="currentColor"', f'stroke="{color}"', raw)
    else:
        body = _SVG_PATHS.get(name, _SVG_PATHS["info"])
        svg = (
            '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" '
            f'fill="none" stroke="{color}" stroke-width="1.75" '
            'stroke-linecap="round" stroke-linejoin="round">'
            f"{body}</svg>"
        )
    pix = QPixmap(size * 2, size * 2)
    pix.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pix)
    QSvgRenderer(QByteArray(svg.encode("utf-8"))).render(painter)
    painter.end()
    pix.setDevicePixelRatio(2.0)
    return QIcon(pix)


def write_qss_indicator_svgs(target_dir: Path, arrow_color: str, check_color: str) -> Dict[str, str]:
    """Generate crisp theme-matched indicator SVGs for Qt stylesheet `url(...)` rules."""
    target_dir.mkdir(parents=True, exist_ok=True)
    specs = {
        "arrow_down": (
            f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 12 12">'
            f'<path d="M2.5 4.2L6 7.8L9.5 4.2" fill="none" stroke="{arrow_color}" '
            'stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round"/></svg>'
        ),
        "arrow_up": (
            f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 12 12">'
            f'<path d="M2.5 7.8L6 4.2L9.5 7.8" fill="none" stroke="{arrow_color}" '
            'stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round"/></svg>'
        ),
        "check_mark": (
            f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 14 14">'
            f'<path d="M3 7.2L5.8 10L11 4.2" fill="none" stroke="{check_color}" '
            'stroke-width="2.0" stroke-linecap="round" stroke-linejoin="round"/></svg>'
        ),
    }
    paths: Dict[str, str] = {}
    for key, content in specs.items():
        p = target_dir / f"{key}.svg"
        p.write_text(content, encoding="utf-8")
        paths[key] = p.as_posix()
    return paths


ensure_svg_files()
