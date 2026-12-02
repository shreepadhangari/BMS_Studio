"""RL/ML Charging Controller plugin template (PPO/SAC/TD3/DDPG via ONNX/PyTorch/SB3).

All RL/ML controller outputs are strictly advisory `ControlAction` objects that
MUST pass through `TestEngine` -> `SafetySupervisor` -> `SafetyShield.filter()`
before any hardware command is sent.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, Optional

from bms_studio.controllers.base_controller import (
    BaseController,
    OBSERVATION_KEYS,
    observation_as_array,
)
from bms_studio.core.system_snapshot import SystemSnapshot
from bms_studio.safety.safety_shield import ControlAction


@dataclass
class RLModelConfig:
    model_path: Optional[Path] = None
    backend: str = "onnx"  # "onnx" | "torch" | "sb3" | "stub"
    model_version: str = "0.1.0-template"
    action_min_current_a: float = 0.0
    action_max_current_a: float = 5.0
    target_voltage_v: float = 16.8
    max_cell_cutoff_v: float = 4.20
    termination_current_a: float = 0.25
    shadow_mode: bool = True  # Recommend shadow/simulation mode until validated


class RLPolicyControllerTemplate(BaseController):
    """Extensible Reinforcement Learning charging policy template.

    Supports loading optional ONNX Runtime, PyTorch, or Stable-Baselines3 models
    when those packages are installed, without forcing them as core dependencies.
    """

    name = "rl_policy_template"
    version = "0.1.0-template"
    supported_modes = ("RL_CHARGE", "CCCV_CHARGE")
    requires_explicit_hardware_opt_in = True

    def __init__(self, model_config: Optional[RLModelConfig] = None) -> None:
        super().__init__()
        self.model_config = model_config or RLModelConfig()
        self.version = self.model_config.model_version
        self._session: Any = None
        self._input_name: Optional[str] = None
        self._backend_loaded: str = "stub"

    def load_model(self, model_path: Path, backend: str = "onnx") -> None:
        path = Path(model_path)
        if not path.exists():
            raise FileNotFoundError(f"RL policy model not found: {path}")

        b = backend.lower().strip()
        if b == "onnx":
            try:
                import onnxruntime as ort  # type: ignore
            except ImportError as exc:
                raise ImportError(
                    "Optional 'onnxruntime' package is not installed; install it to run ONNX RL models."
                ) from exc
            self._session = ort.InferenceSession(str(path), providers=["CPUExecutionProvider"])
            self._input_name = self._session.get_inputs()[0].name
            self._backend_loaded = "onnx"
        elif b == "torch":
            try:
                import torch  # type: ignore
            except ImportError as exc:
                raise ImportError("Optional 'torch' package is not installed.") from exc
            self._session = torch.jit.load(str(path), map_location="cpu")
            self._session.eval()
            self._backend_loaded = "torch"
        elif b == "sb3":
            try:
                from stable_baselines3 import PPO  # type: ignore
            except ImportError as exc:
                raise ImportError("Optional 'stable-baselines3' package is not installed.") from exc
            self._session = PPO.load(str(path), device="cpu")
            self._backend_loaded = "sb3"
        else:
            raise ValueError(f"Unsupported RL inference backend: {backend}")

    def reset(self, config: Dict[str, Any]) -> None:
        self._config = dict(config)
        self.model_config.target_voltage_v = float(
            config.get("target_voltage_v", self.model_config.target_voltage_v)
        )
        self.model_config.max_cell_cutoff_v = float(
            config.get("max_cell_cutoff_v", self.model_config.max_cell_cutoff_v)
        )
        self.model_config.termination_current_a = float(
            config.get("termination_current_a", self.model_config.termination_current_a)
        )
        self.active_phase = "RL_POLICY"

    def _infer_normalized_action(self, obs_vec: list[float]) -> float:
        """Run inference and return normalized action in [-1.0, +1.0]."""
        if self._session is None:
            # Safe deterministic fallback policy when running template without model weights
            return 0.5
        if self._backend_loaded == "onnx":
            import numpy as np

            arr = np.array([obs_vec], dtype=np.float32)
            out = self._session.run(None, {self._input_name: arr})[0]
            return float(out[0][0])
        if self._backend_loaded == "torch":
            import torch  # type: ignore

            with torch.no_grad():
                t = torch.tensor([obs_vec], dtype=torch.float32)
                return float(self._session(t)[0][0].item())
        if self._backend_loaded == "sb3":
            import numpy as np

            act, _ = self._session.predict(np.array(obs_vec, dtype=np.float32), deterministic=True)
            return float(act[0])
        return 0.0

    def compute_action(self, snapshot: SystemSnapshot) -> ControlAction:
        obs_vec = observation_as_array(snapshot)
        if snapshot.max_cell_voltage_v is not None and snapshot.max_cell_voltage_v >= self.model_config.max_cell_cutoff_v:
            return ControlAction(
                mode="IDLE",
                voltage_v=0.0,
                current_a=0.0,
                done=True,
                reason="Cell voltage cutoff reached during RL charging.",
                controller_name=self.name,
                controller_version=self.version,
                metadata={"observation_keys": list(OBSERVATION_KEYS)},
            )

        raw_act = max(-1.0, min(1.0, self._infer_normalized_action(obs_vec)))
        frac = (raw_act + 1.0) * 0.5
        i_min = self.model_config.action_min_current_a
        i_max = self.model_config.action_max_current_a
        req_current = round(i_min + frac * (i_max - i_min), 3)

        return ControlAction(
            mode="CC_CHARGE",
            voltage_v=self.model_config.target_voltage_v,
            current_a=req_current,
            done=False,
            controller_name=self.name,
            controller_version=self.version,
            metadata={
                "backend": self._backend_loaded,
                "raw_policy_output": raw_act,
                "shadow_mode": self.model_config.shadow_mode,
                "observation": obs_vec,
            },
        )
