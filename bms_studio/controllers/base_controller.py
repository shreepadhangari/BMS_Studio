"""Base controller interface and standardized RL observation builder."""

from __future__ import annotations

from abc import ABC, abstractmethod
from typing import Any, Dict, List

from bms_studio.core.system_snapshot import SystemSnapshot
from bms_studio.safety.safety_shield import ControlAction


def build_observation_vector(snapshot: SystemSnapshot) -> Dict[str, float]:
    """Build standardized, finite numerical observation dictionary from SystemSnapshot.

    Suitable for Gymnasium, ONNX Runtime, PyTorch, or Stable-Baselines3 policies.
    """
    return {
        "stack_voltage_v": float(snapshot.stack_voltage_v or 0.0),
        "pack_current_a": float(snapshot.pack_current_a or 0.0),
        "min_cell_voltage_v": float(snapshot.min_cell_voltage_v or 0.0),
        "max_cell_voltage_v": float(snapshot.max_cell_voltage_v or 0.0),
        "cell_delta_v": float(snapshot.cell_delta_v or 0.0),
        "max_temp_c": float(snapshot.max_temp_c or 25.0),
        "internal_temp_c": float(snapshot.internal_temp_c or 25.0),
        "soc_coulomb_pct": float(
            snapshot.soc_coulomb_pct
            if snapshot.soc_coulomb_pct is not None
            else (snapshot.soc_ekf_pct if snapshot.soc_ekf_pct is not None else 50.0)
        ),
        "soc_ekf_pct": float(snapshot.soc_ekf_pct if snapshot.soc_ekf_pct is not None else 50.0),
        "elapsed_test_s": float(snapshot.elapsed_test_s),
        "chg_fet_on": 1.0 if snapshot.chg_fet_on else 0.0,
        "dsg_fet_on": 1.0 if snapshot.dsg_fet_on else 0.0,
    }


def observation_as_array(snapshot: SystemSnapshot) -> List[float]:
    """Fixed-order float list corresponding to `OBSERVATION_KEYS`."""
    obs = build_observation_vector(snapshot)
    return [obs[k] for k in OBSERVATION_KEYS]


OBSERVATION_KEYS: tuple[str, ...] = (
    "stack_voltage_v",
    "pack_current_a",
    "min_cell_voltage_v",
    "max_cell_voltage_v",
    "cell_delta_v",
    "max_temp_c",
    "internal_temp_c",
    "soc_coulomb_pct",
    "soc_ekf_pct",
    "elapsed_test_s",
    "chg_fet_on",
    "dsg_fet_on",
)


class BaseController(ABC):
    """Plugin-compatible controller contract for deterministic and RL algorithms."""

    name: str = "base_controller"
    version: str = "1.0.0"
    supported_modes: tuple[str, ...] = ()
    requires_explicit_hardware_opt_in: bool = False

    def __init__(self) -> None:
        self._config: Dict[str, Any] = {}
        self.active_phase: str = "IDLE"

    @abstractmethod
    def reset(self, config: Dict[str, Any]) -> None:
        """Initialize controller state prior to executing a test phase."""

    @abstractmethod
    def compute_action(self, snapshot: SystemSnapshot) -> ControlAction:
        """Compute desired ControlAction from synchronized SystemSnapshot."""
