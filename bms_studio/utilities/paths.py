"""Application path and Linux XDG persistent data directory helpers."""

from __future__ import annotations

import os
import platform
import sys
import tempfile
from pathlib import Path
from typing import Dict


def _is_dir_creatable_and_writable(candidate: Path) -> bool:
    try:
        candidate.mkdir(parents=True, exist_ok=True)
        probe = candidate / f".write_probe_{os.getpid()}"
        probe.write_text("ok", encoding="utf-8")
        probe.unlink(missing_ok=True)
        return True
    except OSError:
        return False


def get_bundle_root() -> Path:
    """Return root directory containing bundled BMS_Studio assets (source or PyInstaller)."""
    if getattr(sys, "frozen", False) and hasattr(sys, "_MEIPASS"):
        return Path(getattr(sys, "_MEIPASS"))
    return Path(__file__).resolve().parents[2]


def get_app_root() -> Path:
    """Return BMS_Studio project root in source mode, or bundle root when frozen."""
    return get_bundle_root()


def get_user_data_dir() -> Path:
    """Return persistent user data directory (preserved across application updates)."""
    override = os.environ.get("BMS_STUDIO_DATA_DIR")
    if override:
        return Path(override).expanduser()

    if platform.system() == "Linux":
        xdg_data = os.environ.get("XDG_DATA_HOME")
        base = Path(xdg_data).expanduser() if xdg_data else Path.home() / ".local" / "share"
        primary = base / "bms_studio"
    else:
        primary = Path.home() / "BMS_Studio_Data"

    if _is_dir_creatable_and_writable(primary):
        return primary

    fallback = get_app_root() / "user_data"
    if _is_dir_creatable_and_writable(fallback):
        return fallback
    return Path(tempfile.gettempdir()) / "bms_studio_data"


def get_user_config_dir() -> Path:
    """Return persistent user configuration/profiles directory."""
    override = os.environ.get("BMS_STUDIO_CONFIG_DIR")
    if override:
        return Path(override).expanduser()

    if platform.system() == "Linux":
        xdg_cfg = os.environ.get("XDG_CONFIG_HOME")
        base = Path(xdg_cfg).expanduser() if xdg_cfg else Path.home() / ".config"
        primary = base / "bms_studio"
        if _is_dir_creatable_and_writable(primary):
            return primary

    return get_user_data_dir() / "config"


def ensure_user_directories() -> Dict[str, Path]:
    """Create persistent user directories for profiles, test logs, backups, and models."""
    data_dir = get_user_data_dir()
    cfg_dir = get_user_config_dir()
    dirs = {
        "data_dir": data_dir,
        "config_dir": cfg_dir,
        "tests_dir": data_dir / "tests",
        "logs_dir": data_dir / "logs",
        "backups_dir": data_dir / "backups",
        "models_dir": data_dir / "models",
        "battery_profiles_dir": cfg_dir / "battery_profiles",
        "protection_profiles_dir": cfg_dir / "protection_profiles",
        "test_profiles_dir": cfg_dir / "test_profiles",
    }
    for path in dirs.values():
        path.mkdir(parents=True, exist_ok=True)
    return dirs


def get_bundled_config_dir() -> Path:
    return get_bundle_root() / "config"
