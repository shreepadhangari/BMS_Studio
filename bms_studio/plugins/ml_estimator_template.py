"""Template for ML/DL SOC/SOH state estimators (ONNX Runtime / scikit-learn / PyTorch)."""

from __future__ import annotations

from collections import deque
from pathlib import Path
from typing import Any, Deque, List, Optional

from bms_studio.controllers.base_controller import observation_as_array
from bms_studio.core.profile_manager import BatteryProfile
from bms_studio.core.system_snapshot import SystemSnapshot
from bms_studio.estimators.base_estimator import BaseStateEstimator, EstimatorResult


class MLStateEstimatorTemplate(BaseStateEstimator):
    """Sequence/tabular ML estimator interface with optional ONNX Runtime execution."""

    name = "ml_estimator"
    version = "0.1.0-template"

    def __init__(self, window_len: int = 10, model_path: Optional[Path] = None) -> None:
        super().__init__()
        self._window_len = max(1, int(window_len))
        self._history: Deque[List[float]] = deque(maxlen=self._window_len)
        self._model_path = model_path
        self._session: Any = None
        self._input_name: Optional[str] = None

    def load_onnx(self, model_path: Path) -> None:
        path = Path(model_path)
        if not path.exists():
            raise FileNotFoundError(f"ONNX estimator model not found: {path}")
        import onnxruntime as ort  # type: ignore

        self._session = ort.InferenceSession(str(path), providers=["CPUExecutionProvider"])
        self._input_name = self._session.get_inputs()[0].name
        self._model_path = path

    def reset(
        self,
        pack_config: BatteryProfile,
        initial_snapshot: Optional[SystemSnapshot] = None,
    ) -> None:
        self._pack_config = pack_config
        self._history.clear()
        if initial_snapshot is not None:
            self.update(initial_snapshot)

    def update(self, snapshot: SystemSnapshot) -> EstimatorResult:
        feat = observation_as_array(snapshot)
        self._history.append(feat)
        if self._session is None:
            return EstimatorResult(
                name=self.name,
                version=self.version,
                soc_pct=None,
                soh_pct=None,
                confidence=None,
                status="UNAVAILABLE",
                details={"note": "No ML model loaded (template ready for ONNX/LSTM/GBDT)."},
            )

        import numpy as np

        if len(self._history) < self._window_len:
            return EstimatorResult(
                name=self.name,
                version=self.version,
                soc_pct=None,
                status="WARMUP",
                details={"samples": len(self._history), "required": self._window_len},
            )

        arr = np.array([list(self._history)], dtype=np.float32)
        out = self._session.run(None, {self._input_name: arr})[0]
        soc = max(0.0, min(100.0, float(out[0][0])))
        soh = max(0.0, min(100.0, float(out[0][1]))) if len(out[0]) > 1 else None
        return EstimatorResult(
            name=self.name,
            version=self.version,
            soc_pct=round(soc, 2),
            soh_pct=round(soh, 2) if soh is not None else None,
            confidence=0.85,
            status="OK",
            details={"model_path": str(self._model_path)},
        )
