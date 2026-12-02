"""Validation helpers for setpoints, limits, and filesystem health."""

from __future__ import annotations

import math
import os
import shutil
from pathlib import Path
from typing import Tuple


def require_finite(name: str, value: float) -> float:
    """Validate that value is a finite real float."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError(f"{name} must be a numeric value, got {type(value).__name__}")
    val = float(value)
    if not math.isfinite(val):
        raise ValueError(f"{name} must be finite, got {value!r}")
    return val


def validate_range(name: str, value: float, minimum: float, maximum: float, unit: str = "") -> float:
    """Validate that numeric value is finite and lies within [minimum, maximum]."""
    val = require_finite(name, value)
    if val < minimum or val > maximum:
        suffix = f" {unit}" if unit else ""
        raise ValueError(
            f"{name} ({val:.4g}{suffix}) outside allowed range [{minimum:.4g}, {maximum:.4g}]{suffix}"
        )
    return val


def check_directory_writable(directory: Path, min_free_mb: float = 20.0) -> Tuple[bool, str]:
    """Ensure directory exists (or can be created), is writable, and has sufficient disk space."""
    try:
        directory.mkdir(parents=True, exist_ok=True)
        probe = directory / f".bms_studio_write_probe_{os.getpid()}"
        probe.write_text("ok", encoding="utf-8")
        probe.unlink(missing_ok=True)
        usage = shutil.disk_usage(directory)
        free_mb = usage.free / (1024.0 * 1024.0)
        if free_mb < min_free_mb:
            return False, f"Low disk space in {directory}: {free_mb:.1f} MB free (< {min_free_mb:.0f} MB)"
        return True, f"Writable ({free_mb:.0f} MB free)"
    except OSError as exc:
        return False, f"Output directory not writable ({directory}): {exc}"
