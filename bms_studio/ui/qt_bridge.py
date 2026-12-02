"""Thread-safe Qt signal bridge and background task runner for non-blocking GUI."""

from __future__ import annotations

import threading
from typing import Any, Callable

from PySide6.QtCore import QObject, Signal

from bms_studio.core.event_manager import SystemEvent
from bms_studio.core.system_snapshot import SystemSnapshot
from bms_studio.core.test_engine import TestState


class TelemetryQtBridge(QObject):
    """Safely marshals background manager callbacks onto the Qt main thread via queued signals."""

    snapshot_received = Signal(object)
    event_received = Signal(object)
    state_changed = Signal(str)

    def __init__(self, parent: QObject | None = None) -> None:
        super().__init__(parent)

    def on_snapshot(self, snapshot: SystemSnapshot) -> None:
        self.snapshot_received.emit(snapshot)

    def on_event(self, event: SystemEvent) -> None:
        self.event_received.emit(event)

    def on_state(self, state: TestState) -> None:
        self.state_changed.emit(state.value)


class AsyncTaskDispatcher(QObject):
    """Runs blocking hardware/config operations in background threads and emits Qt signals."""

    completed = Signal(str, object)
    failed = Signal(str, str)

    def __init__(self, parent: QObject | None = None) -> None:
        super().__init__(parent)

    def run(self, task_id: str, fn: Callable[[], Any]) -> None:
        def _target() -> None:
            try:
                res = fn()
                self.completed.emit(task_id, res)
            except Exception as exc:
                self.failed.emit(task_id, str(exc))

        t = threading.Thread(target=_target, name=f"BMS-UI-Task-{task_id}", daemon=True)
        t.start()
