"""Structured application logging and per-device communication ring buffers."""

from __future__ import annotations

import logging
from collections import deque
from dataclasses import dataclass
from datetime import datetime, timezone
from logging.handlers import RotatingFileHandler
from pathlib import Path
from threading import Lock
from typing import Deque, List, Optional


@dataclass(frozen=True)
class CommLogEntry:
    """Single timestamped communication trace event for diagnostics inspection."""

    timestamp_utc: str
    device: str
    direction: str  # "TX", "RX", "INFO", "ERROR"
    message: str


class CommLogBuffer:
    """Thread-safe bounded communication trace buffer per instrument."""

    def __init__(self, maxlen: int = 400) -> None:
        self._entries: Deque[CommLogEntry] = deque(maxlen=maxlen)
        self._lock = Lock()

    def record(self, device: str, direction: str, message: str) -> CommLogEntry:
        entry = CommLogEntry(
            timestamp_utc=datetime.now(timezone.utc).isoformat(timespec="milliseconds"),
            device=device,
            direction=direction,
            message=message,
        )
        with self._lock:
            self._entries.append(entry)
        return entry

    def snapshot(self, device: Optional[str] = None, limit: int = 200) -> List[CommLogEntry]:
        with self._lock:
            items = list(self._entries)
        if device:
            items = [e for e in items if e.device == device]
        return items[-limit:]

    def clear(self, device: Optional[str] = None) -> None:
        with self._lock:
            if device is None:
                self._entries.clear()
            else:
                kept = [e for e in self._entries if e.device != device]
                self._entries.clear()
                self._entries.extend(kept)


def configure_logging(
    log_dir: Optional[Path] = None,
    level: str = "INFO",
    console: bool = True,
) -> logging.Logger:
    """Configure root BMS Studio logger with rotating file handler."""
    root = logging.getLogger("bms_studio")
    root.setLevel(getattr(logging, level.upper(), logging.INFO))
    fmt = logging.Formatter("%(asctime)s [%(levelname)s] %(name)s: %(message)s")

    if not root.handlers:
        if console:
            sh = logging.StreamHandler()
            sh.setFormatter(fmt)
            root.addHandler(sh)
        if log_dir is not None:
            log_dir.mkdir(parents=True, exist_ok=True)
            fh = RotatingFileHandler(
                log_dir / "bms_studio.log",
                maxBytes=5_000_000,
                backupCount=5,
                encoding="utf-8",
            )
            fh.setFormatter(fmt)
            root.addHandler(fh)
    return root
