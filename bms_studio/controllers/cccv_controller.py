"""Deterministic CC, CC-CV, and Multi-Stage charging controllers."""

from __future__ import annotations

from typing import Any, Dict, List, Optional

from bms_studio.controllers.base_controller import BaseController
from bms_studio.core.system_snapshot import SystemSnapshot
from bms_studio.safety.safety_shield import ControlAction


class CCChargingController(BaseController):
    """Constant-Current charging controller with pack & cell voltage stop criteria."""

    name = "cc_charger"
    version = "1.0.0"
    supported_modes = ("CC_CHARGE",)

    def __init__(self) -> None:
        super().__init__()
        self._target_v: float = 16.8
        self._target_i: float = 2.0
        self._max_cell_v: float = 4.20
        self._max_dur_s: float = 14400.0
        self._start_mono: Optional[float] = None

    def reset(self, config: Dict[str, Any]) -> None:
        self._config = dict(config)
        self._target_v = float(config.get("target_voltage_v", 16.8))
        self._target_i = float(config.get("target_current_a", 2.0))
        self._max_cell_v = float(config.get("max_cell_cutoff_v", 4.20))
        self._max_dur_s = float(config.get("max_duration_s", 14400.0))
        self._start_mono = None
        self.active_phase = "CC_CHARGE"

    def compute_action(self, snapshot: SystemSnapshot) -> ControlAction:
        if self._start_mono is None:
            self._start_mono = snapshot.monotonic_s
        elapsed = snapshot.monotonic_s - self._start_mono

        if elapsed >= self._max_dur_s:
            self.active_phase = "COMPLETED"
            return ControlAction(
                mode="IDLE",
                voltage_v=0.0,
                current_a=0.0,
                done=True,
                reason=f"Maximum charge duration ({self._max_dur_s:.0f} s) reached.",
                controller_name=self.name,
                controller_version=self.version,
            )

        if snapshot.max_cell_voltage_v is not None and snapshot.max_cell_voltage_v >= self._max_cell_v:
            self.active_phase = "COMPLETED"
            return ControlAction(
                mode="IDLE",
                voltage_v=0.0,
                current_a=0.0,
                done=True,
                reason=f"Cell max voltage ({snapshot.max_cell_voltage_v:.3f} V) reached cutoff ({self._max_cell_v:.3f} V).",
                controller_name=self.name,
                controller_version=self.version,
            )

        if snapshot.stack_voltage_v is not None and snapshot.stack_voltage_v >= self._target_v:
            self.active_phase = "COMPLETED"
            return ControlAction(
                mode="IDLE",
                voltage_v=0.0,
                current_a=0.0,
                done=True,
                reason=f"Pack voltage ({snapshot.stack_voltage_v:.3f} V) reached CC target ({self._target_v:.3f} V).",
                controller_name=self.name,
                controller_version=self.version,
            )

        self.active_phase = "CC_CHARGE"
        return ControlAction(
            mode="CC_CHARGE",
            voltage_v=self._target_v,
            current_a=self._target_i,
            done=False,
            controller_name=self.name,
            controller_version=self.version,
        )


class CCCVChargingController(BaseController):
    """Constant-Current Constant-Voltage (CC-CV) reference charging controller."""

    name = "cccv_charger"
    version = "1.0.0"
    supported_modes = ("CCCV_CHARGE", "CHARGE_REST_DISCHARGE", "CHARGE_REST_DISCHARGE_REST", "CYCLE_TEST")

    def __init__(self) -> None:
        super().__init__()
        self._target_v: float = 16.8
        self._target_i: float = 2.0
        self._term_i: float = 0.2
        self._max_cell_v: float = 4.20
        self._max_dur_s: float = 14400.0
        self._start_mono: Optional[float] = None
        self._cv_entered_mono: Optional[float] = None

    def reset(self, config: Dict[str, Any]) -> None:
        self._config = dict(config)
        self._target_v = float(config.get("target_voltage_v", 16.8))
        self._target_i = float(config.get("target_current_a", 2.0))
        self._term_i = float(config.get("termination_current_a", 0.2))
        self._max_cell_v = float(config.get("max_cell_cutoff_v", 4.20))
        self._max_dur_s = float(config.get("max_duration_s", 14400.0))
        self._start_mono = None
        self._cv_entered_mono = None
        self.active_phase = "CC_PHASE"

    def compute_action(self, snapshot: SystemSnapshot) -> ControlAction:
        if self._start_mono is None:
            self._start_mono = snapshot.monotonic_s
        elapsed = snapshot.monotonic_s - self._start_mono

        if elapsed >= self._max_dur_s:
            self.active_phase = "COMPLETED"
            return ControlAction(
                mode="IDLE",
                voltage_v=0.0,
                current_a=0.0,
                done=True,
                reason=f"Maximum CC-CV duration ({self._max_dur_s:.0f} s) reached.",
                controller_name=self.name,
                controller_version=self.version,
            )

        # Protect against individual cell overcharge above max_cell_cutoff_v
        if snapshot.max_cell_voltage_v is not None and snapshot.max_cell_voltage_v >= self._max_cell_v + 0.02:
            self.active_phase = "COMPLETED"
            return ControlAction(
                mode="IDLE",
                voltage_v=0.0,
                current_a=0.0,
                done=True,
                reason=f"Max cell voltage ({snapshot.max_cell_voltage_v:.3f} V) exceeded ceiling ({self._max_cell_v:.3f} V).",
                controller_name=self.name,
                controller_version=self.version,
            )

        # Detect CC -> CV transition
        if self._cv_entered_mono is None:
            in_cv = False
            if snapshot.charger_mode == "Constant Voltage" and snapshot.charger_output_enabled:
                if snapshot.stack_voltage_v is not None and snapshot.stack_voltage_v >= self._target_v - 0.15:
                    in_cv = True
            if snapshot.stack_voltage_v is not None and snapshot.stack_voltage_v >= self._target_v - 0.03:
                in_cv = True
            if snapshot.max_cell_voltage_v is not None and snapshot.max_cell_voltage_v >= self._max_cell_v - 0.005:
                in_cv = True
            if in_cv:
                self._cv_entered_mono = snapshot.monotonic_s
                self.active_phase = "CV_PHASE"

        if self._cv_entered_mono is not None:
            self.active_phase = "CV_PHASE"
            cv_dwell = snapshot.monotonic_s - self._cv_entered_mono
            meas_i = snapshot.pack_current_a
            if meas_i is None:
                meas_i = snapshot.charger_current_a

            if cv_dwell >= 1.5 and meas_i is not None and meas_i <= self._term_i:
                self.active_phase = "COMPLETED"
                return ControlAction(
                    mode="IDLE",
                    voltage_v=0.0,
                    current_a=0.0,
                    done=True,
                    reason=f"CV termination current reached ({meas_i:.3f} A <= {self._term_i:.3f} A).",
                    controller_name=self.name,
                    controller_version=self.version,
                )

            return ControlAction(
                mode="CV_CHARGE",
                voltage_v=self._target_v,
                current_a=self._target_i,
                done=False,
                controller_name=self.name,
                controller_version=self.version,
                metadata={"phase": "CV_PHASE"},
            )

        self.active_phase = "CC_PHASE"
        return ControlAction(
            mode="CC_CHARGE",
            voltage_v=self._target_v,
            current_a=self._target_i,
            done=False,
            controller_name=self.name,
            controller_version=self.version,
            metadata={"phase": "CC_PHASE"},
        )


class MultiStageChargingController(BaseController):
    """Multi-stage stepped constant-current/constant-voltage charging profile."""

    name = "multistage_charger"
    version = "1.0.0"
    supported_modes = ("MULTI_STAGE_CHARGE",)

    def __init__(self) -> None:
        super().__init__()
        self._stages: List[Dict[str, float]] = []
        self._stage_idx: int = 0
        self._stage_start_mono: Optional[float] = None
        self._max_cell_v: float = 4.20

    def reset(self, config: Dict[str, Any]) -> None:
        self._config = dict(config)
        self._max_cell_v = float(config.get("max_cell_cutoff_v", 4.20))
        stages = config.get("multi_stage_steps") or []
        if not stages:
            v_tgt = float(config.get("target_voltage_v", 16.8))
            i_tgt = float(config.get("target_current_a", 2.0))
            stages = [
                {"voltage_v": v_tgt, "current_a": i_tgt, "duration_s": 600.0},
                {"voltage_v": v_tgt, "current_a": max(0.2, i_tgt * 0.5), "duration_s": 600.0},
            ]
        self._stages = list(stages)
        self._stage_idx = 0
        self._stage_start_mono = None
        self.active_phase = "STAGE_1"

    def compute_action(self, snapshot: SystemSnapshot) -> ControlAction:
        if not self._stages or self._stage_idx >= len(self._stages):
            self.active_phase = "COMPLETED"
            return ControlAction(
                mode="IDLE",
                voltage_v=0.0,
                current_a=0.0,
                done=True,
                reason="All multi-stage charging steps completed.",
                controller_name=self.name,
                controller_version=self.version,
            )

        if self._stage_start_mono is None:
            self._stage_start_mono = snapshot.monotonic_s

        if snapshot.max_cell_voltage_v is not None and snapshot.max_cell_voltage_v >= self._max_cell_v + 0.01:
            self.active_phase = "COMPLETED"
            return ControlAction(
                mode="IDLE",
                voltage_v=0.0,
                current_a=0.0,
                done=True,
                reason=f"Max cell voltage ({snapshot.max_cell_voltage_v:.3f} V) reached ceiling.",
                controller_name=self.name,
                controller_version=self.version,
            )

        stage = self._stages[self._stage_idx]
        elapsed_stage = snapshot.monotonic_s - self._stage_start_mono
        stage_dur = float(stage.get("duration_s", 300.0))
        if elapsed_stage >= stage_dur:
            self._stage_idx += 1
            self._stage_start_mono = snapshot.monotonic_s
            if self._stage_idx >= len(self._stages):
                self.active_phase = "COMPLETED"
                return ControlAction(
                    mode="IDLE",
                    voltage_v=0.0,
                    current_a=0.0,
                    done=True,
                    reason="Multi-stage charge completed.",
                    controller_name=self.name,
                    controller_version=self.version,
                )
            stage = self._stages[self._stage_idx]

        self.active_phase = f"STAGE_{self._stage_idx + 1}"
        return ControlAction(
            mode="CC_CHARGE",
            voltage_v=float(stage["voltage_v"]),
            current_a=float(stage["current_a"]),
            done=False,
            controller_name=self.name,
            controller_version=self.version,
        )
