"""Deterministic CC, CV, and CP discharging controllers."""

from __future__ import annotations

from typing import Any, Dict, Optional

from bms_studio.controllers.base_controller import BaseController
from bms_studio.core.system_snapshot import SystemSnapshot
from bms_studio.safety.safety_shield import ControlAction


class _BaseDischargeController(BaseController):
    def __init__(self) -> None:
        super().__init__()
        self._cutoff_pack_v: float = 11.2
        self._cutoff_cell_v: float = 2.80
        self._max_dur_s: float = 14400.0
        self._start_mono: Optional[float] = None

    def _common_reset(self, config: Dict[str, Any]) -> None:
        self._config = dict(config)
        self._cutoff_pack_v = float(config.get("cutoff_voltage_v", 11.2))
        self._cutoff_cell_v = float(config.get("min_cell_cutoff_v", 2.80))
        self._max_dur_s = float(config.get("max_duration_s", 14400.0))
        self._start_mono = None

    def _check_termination(self, snapshot: SystemSnapshot) -> Optional[ControlAction]:
        if self._start_mono is None:
            self._start_mono = snapshot.monotonic_s
        elapsed = snapshot.monotonic_s - self._start_mono
        if elapsed >= self._max_dur_s:
            self.active_phase = "COMPLETED"
            return ControlAction(
                mode="IDLE",
                voltage_v=0.0,
                current_a=0.0,
                power_w=0.0,
                done=True,
                reason=f"Maximum discharge duration ({self._max_dur_s:.0f} s) reached.",
                controller_name=self.name,
                controller_version=self.version,
            )

        if snapshot.min_cell_voltage_v is not None and snapshot.min_cell_voltage_v <= self._cutoff_cell_v:
            self.active_phase = "COMPLETED"
            return ControlAction(
                mode="IDLE",
                voltage_v=0.0,
                current_a=0.0,
                power_w=0.0,
                done=True,
                reason=f"Min cell voltage ({snapshot.min_cell_voltage_v:.3f} V) reached cutoff ({self._cutoff_cell_v:.3f} V).",
                controller_name=self.name,
                controller_version=self.version,
            )

        pack_v = snapshot.stack_voltage_v
        if pack_v is not None and pack_v <= self._cutoff_pack_v:
            self.active_phase = "COMPLETED"
            return ControlAction(
                mode="IDLE",
                voltage_v=0.0,
                current_a=0.0,
                power_w=0.0,
                done=True,
                reason=f"Pack voltage ({pack_v:.3f} V) reached cutoff ({self._cutoff_pack_v:.3f} V).",
                controller_name=self.name,
                controller_version=self.version,
            )
        return None


class CCDischargeController(_BaseDischargeController):
    """Constant-Current discharge controller."""

    name = "cc_discharge"
    version = "1.0.0"
    supported_modes = ("CC_DISCHARGE",)

    def __init__(self) -> None:
        super().__init__()
        self._target_i: float = 2.0

    def reset(self, config: Dict[str, Any]) -> None:
        self._common_reset(config)
        self._target_i = float(config.get("target_current_a", 2.0))
        self.active_phase = "CC_DISCHARGE"

    def compute_action(self, snapshot: SystemSnapshot) -> ControlAction:
        stop_act = self._check_termination(snapshot)
        if stop_act is not None:
            return stop_act
        self.active_phase = "CC_DISCHARGE"
        return ControlAction(
            mode="CC_DISCHARGE",
            current_a=self._target_i,
            done=False,
            controller_name=self.name,
            controller_version=self.version,
        )


class CVDischargeController(_BaseDischargeController):
    """Constant-Voltage discharge controller."""

    name = "cv_discharge"
    version = "1.0.0"
    supported_modes = ("CV_DISCHARGE",)

    def __init__(self) -> None:
        super().__init__()
        self._target_v: float = 12.0
        self._term_i: float = 0.1

    def reset(self, config: Dict[str, Any]) -> None:
        self._common_reset(config)
        self._target_v = float(config.get("target_voltage_v", 12.0))
        self._term_i = float(config.get("termination_current_a", 0.1))
        self.active_phase = "CV_DISCHARGE"

    def compute_action(self, snapshot: SystemSnapshot) -> ControlAction:
        stop_act = self._check_termination(snapshot)
        if stop_act is not None:
            return stop_act
        elapsed = snapshot.monotonic_s - (self._start_mono or snapshot.monotonic_s)
        if (
            elapsed >= 2.0
            and snapshot.load_current_a is not None
            and snapshot.load_current_a <= self._term_i
        ):
            self.active_phase = "COMPLETED"
            return ControlAction(
                mode="IDLE",
                voltage_v=0.0,
                current_a=0.0,
                done=True,
                reason=f"CV discharge current tapered below {self._term_i:.3f} A.",
                controller_name=self.name,
                controller_version=self.version,
            )
        self.active_phase = "CV_DISCHARGE"
        return ControlAction(
            mode="CV_DISCHARGE",
            voltage_v=self._target_v,
            done=False,
            controller_name=self.name,
            controller_version=self.version,
        )


class CPDischargeController(_BaseDischargeController):
    """Constant-Power discharge controller."""

    name = "cp_discharge"
    version = "1.0.0"
    supported_modes = ("CP_DISCHARGE",)

    def __init__(self) -> None:
        super().__init__()
        self._target_w: float = 25.0

    def reset(self, config: Dict[str, Any]) -> None:
        self._common_reset(config)
        self._target_w = float(config.get("target_power_w", 25.0))
        self.active_phase = "CP_DISCHARGE"

    def compute_action(self, snapshot: SystemSnapshot) -> ControlAction:
        stop_act = self._check_termination(snapshot)
        if stop_act is not None:
            return stop_act
        self.active_phase = "CP_DISCHARGE"
        return ControlAction(
            mode="CP_DISCHARGE",
            power_w=self._target_w,
            done=False,
            controller_name=self.name,
            controller_version=self.version,
        )
