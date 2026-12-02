"""Estimator registry and failure-isolated parallel estimator runner."""

from __future__ import annotations

import logging
from typing import Callable, Dict, Iterable, List, Optional

from bms_studio.core.profile_manager import BatteryProfile
from bms_studio.core.system_snapshot import SystemSnapshot
from bms_studio.estimators.base_estimator import BaseStateEstimator, EstimatorResult
from bms_studio.estimators.coulomb_counting import CoulombCountingEstimator
from bms_studio.estimators.ekf_estimator import EKFStateEstimator
from bms_studio.estimators.ocv_estimator import OCVLookupEstimator
from bms_studio.estimators.ukf_estimator import UKFStateEstimator

logger = logging.getLogger("bms_studio.estimators")


class EstimatorRegistry:
    """Registry for deterministic and ML SOC/SOH estimator plugins."""

    def __init__(self) -> None:
        self._factories: Dict[str, Callable[[], BaseStateEstimator]] = {}
        self.register_defaults()

    def register_defaults(self) -> None:
        for cls in (
            CoulombCountingEstimator,
            OCVLookupEstimator,
            EKFStateEstimator,
            UKFStateEstimator,
        ):
            self.register(cls.name, cls)

    def register(self, name: str, factory: Callable[[], BaseStateEstimator]) -> None:
        self._factories[name] = factory

    def list_names(self) -> List[str]:
        return sorted(self._factories.keys())

    def create(self, name: str) -> BaseStateEstimator:
        if name not in self._factories:
            raise KeyError(f"Unknown estimator '{name}'. Available: {self.list_names()}")
        return self._factories[name]()


class EstimatorRunner:
    """Executes multiple estimators independently with complete fault isolation."""

    def __init__(self, registry: EstimatorRegistry) -> None:
        self._registry = registry
        self._active: Dict[str, BaseStateEstimator] = {}

    def configure(
        self,
        enabled_names: Iterable[str],
        pack_config: BatteryProfile,
        initial_snapshot: Optional[SystemSnapshot] = None,
    ) -> None:
        self._active.clear()
        for name in enabled_names:
            try:
                est = self._registry.create(name)
                est.reset(pack_config, initial_snapshot)
                self._active[name] = est
            except Exception as exc:
                logger.error("Failed to initialize estimator '%s': %s", name, exc)

    def update_all(self, snapshot: SystemSnapshot) -> Dict[str, EstimatorResult]:
        """Run every enabled estimator independently; one crash never affects others."""
        results: Dict[str, EstimatorResult] = {}
        for name, est in list(self._active.items()):
            try:
                results[name] = est.update(snapshot)
            except Exception as exc:
                logger.warning("Estimator '%s' raised exception (isolated): %s", name, exc)
                results[name] = EstimatorResult(
                    name=name,
                    version=getattr(est, "version", "unknown"),
                    soc_pct=None,
                    soh_pct=None,
                    confidence=0.0,
                    status="ERROR",
                    details={"error": str(exc)},
                )
        return results
