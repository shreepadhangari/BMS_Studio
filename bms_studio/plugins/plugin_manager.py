"""Plugin discovery and registration manager for external controllers and estimators."""

from __future__ import annotations

import importlib.util
import inspect
import logging
from pathlib import Path
from typing import List

from bms_studio.controllers.base_controller import BaseController
from bms_studio.controllers.controller_registry import ControllerRegistry
from bms_studio.estimators.base_estimator import BaseStateEstimator
from bms_studio.estimators.estimator_registry import EstimatorRegistry
from bms_studio.plugins.ml_controller_template import RLPolicyControllerTemplate
from bms_studio.plugins.ml_estimator_template import MLStateEstimatorTemplate

logger = logging.getLogger("bms_studio.plugins")


class PluginManager:
    """Safely discovers and registers controller and estimator plugins."""

    def __init__(
        self,
        controller_registry: ControllerRegistry,
        estimator_registry: EstimatorRegistry,
    ) -> None:
        self.controllers = controller_registry
        self.estimators = estimator_registry
        self.loaded_plugins: List[str] = []

        # Register built-in templates so users can inspect/test plugin lifecycle cleanly
        self.controllers.register(RLPolicyControllerTemplate.name, RLPolicyControllerTemplate)
        self.estimators.register(MLStateEstimatorTemplate.name, MLStateEstimatorTemplate)

    def discover_directory(self, plugin_dir: Path) -> List[str]:
        """Load `.py` plugin files containing BaseController or BaseStateEstimator subclasses."""
        discovered: List[str] = []
        directory = Path(plugin_dir)
        if not directory.exists():
            return discovered

        for py_file in sorted(directory.glob("*.py")):
            if py_file.name.startswith("_"):
                continue
            try:
                spec = importlib.util.spec_from_file_location(f"bms_plugin_{py_file.stem}", str(py_file))
                if spec is None or spec.loader is None:
                    continue
                mod = importlib.util.module_from_spec(spec)
                spec.loader.exec_module(mod)
                for _, obj in inspect.getmembers(mod, inspect.isclass):
                    if obj.__module__ != mod.__name__:
                        continue
                    if issubclass(obj, BaseController) and obj is not BaseController:
                        self.controllers.register(obj.name, obj)
                        discovered.append(f"controller:{obj.name}")
                    elif issubclass(obj, BaseStateEstimator) and obj is not BaseStateEstimator:
                        self.estimators.register(obj.name, obj)
                        discovered.append(f"estimator:{obj.name}")
            except Exception as exc:
                logger.warning("Failed to load plugin '%s': %s", py_file.name, exc)

        self.loaded_plugins.extend(discovered)
        return discovered
