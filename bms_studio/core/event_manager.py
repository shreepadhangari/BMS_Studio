"""Thread-safe timestamped event and fault log manager."""

from __future__ import annotations

import threading
import time
from collections import deque
from dataclasses import dataclass
from datetime import datetime, timezone
from enum import Enum
from typing import Callable, Deque, List, Optional


class EventSeverity(str, Enum):
    INFO = "INFO"
    WARNING = "WARNING"
    FAULT = "FAULT"
    CRITICAL = "CRITICAL"
    SAFETY = "SAFETY"


@dataclass(frozen=True)
class SystemEvent:
    timestamp_utc: str
    monotonic_s: float
    severity: EventSeverity
    category: str
    message: str
    source: str = "system"


class EventManager:
    """Central event bus recording test transitions, safety interventions, and faults."""

    def __init__(self, maxlen: int = 2000) -> None:
        self._events: Deque[SystemEvent] = deque(maxlen=maxlen)
        self._lock = threading.RLock()
        self._subscribers: List[Callable[[SystemEvent], None]] = []

    def subscribe(self, callback: Callable[[SystemEvent], None]) -> None:
        with self._lock:
            if callback not in self._subscribers:
                self._subscribers.append(callback)

    def unsubscribe(self, callback: Callable[[SystemEvent], None]) -> None:
        with self._lock:
            if callback in self._subscribers:
                self._subscribers.remove(callback)

    def emit(
        self,
        severity: EventSeverity,
        category: str,
        message: str,
        source: str = "system",
    ) -> SystemEvent:
        evt = SystemEvent(
            timestamp_utc=datetime.now(timezone.utc).isoformat(timespec="milliseconds"),
            monotonic_s=time.monotonic(),
            severity=severity,
            category=category,
            message=message,
            source=source,
        )
        with self._lock:
            self._events.append(evt)
            subs = list(self._subscribers)
        for cb in subs:
            try:
                cb(evt)
            except Exception:
                pass
        return evt

    def get_events(self, limit: Optional[int] = None) -> List[SystemEvent]:
        with self._lock:
            items = list(self._events)
        if limit is not None:
            return items[-limit:]
        return items

    def clear(self) -> None:
        with self._lock:
            self._events.clear()
