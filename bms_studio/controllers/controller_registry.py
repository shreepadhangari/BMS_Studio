"""Controller registry with timeout monitoring and execution health checks."""

from __future__ import annotations

import concurrent.futures
import time
from typing import Callable, Dict, List, Optional

from bms_studio.controllers.base_controller import BaseController
from bms_studio.controllers.cccv_controller import (
    CCChargingController,
    CCCVChargingController,
    MultiStageChargingController,
)
from bms_studio.controllers.discharge_controller import (
    CCDischargeController,
    CPDischargeController,
    CVDischargeController,
)
from bms_studio.core.system_snapshot import SystemSnapshot
from bms_studio.safety.safety_shield import ControlAction


class ControllerRegistry:
    """Manages built-in and plugin controllers with isolated timed execution."""

    def __init__(self) -> None:
        self._factories: Dict[str, Callable[[], BaseController]] = {}
        self.register_defaults()

    def register_defaults(self) -> None:
        for cls in (
            CCCVChargingController,
            CCChargingController,
            MultiStageChargingController,
            CCDischargeController,
            CVDischargeController,
            CPDischargeController,
        ):
            self.register(cls.name, cls)

    def register(self, name: str, factory: Callable[[], BaseController]) -> None:
        self._factories[name] = factory

    def list_names(self) -> List[str]:
        return sorted(self._factories.keys())

    def create(self, name: str) -> BaseController:
        if name not in self._factories:
            raise KeyError(f"Unknown controller '{name}'. Available: {self.list_names()}")
        return self._factories[name]()

    @staticmethod
    def execute_with_timeout(
        controller: BaseController,
        snapshot: SystemSnapshot,
        timeout_s: float = 0.5,
    ) -> ControlAction:
        """Run `controller.compute_action(snapshot)` with strict timeout and timing capture."""
        t0 = time.perf_counter()
        with concurrent.futures.ThreadPoolExecutor(max_workers=1) as pool:
            fut = pool.submit(controller.compute_action, snapshot)
            try:
                action = fut.result(timeout=timeout_s)
            except concurrent.futures.TimeoutError as exc:
                raise TimeoutError(
                    f"Controller '{controller.name}' exceeded execution timeout ({timeout_s:.2f} s)."
                ) from exc
        elapsed_ms = (time.perf_counter() - t0) * 1000.0
        return ControlAction(
            mode=action.mode,
            voltage_v=action.voltage_v,
            current_a=action.current_a,
            power_w=action.power_w,
            done=action.done,
            reason=action.reason,
            controller_name=action.controller_name or controller.name,
            controller_version=action.controller_version or controller.version,
            exec_time_ms=round(elapsed_ms, 3),
            metadata=dict(action.metadata),
        )
