# BMS Studio Software Architecture

BMS Studio integrates three independent hardware backends into a native Linux desktop testing platform while preserving strict layer isolation and keeping original backend code untouched.

## Architectural Layers

```mermaid
flowchart TD
    UI["PySide6 + PyQtGraph Desktop UI"] --> Bridge["TelemetryQtBridge & AsyncTaskDispatcher"]
    Bridge --> AppMgr["ApplicationManager"]
    AppMgr --> Engine["TestEngine State Machine"]
    AppMgr --> Telemetry["TelemetryManager Polling Thread"]
    AppMgr --> Safety["SafetySupervisor (Interlocks, Shield, Watchdog, E-STOP)"]
    AppMgr --> DevMgr["DeviceManager"]
    Engine --> Ctrl["ControllerRegistry (Deterministic & RL Plugins)"]
    Ctrl --> Shield["SafetyShield.filter()"]
    Shield --> DevMgr
    Telemetry --> Est["EstimatorRegistry (CC, OCV, EKF, UKF, ML Plugins)"]
    Engine --> Storage["BufferedCSVWriter + MetadataWriter + ReplayManager"]
    DevMgr --> HAL["HAL Adapters (ChargerAdapter, ElectronicLoadAdapter, BQ76952Adapter)"]
    HAL --> Loader["backend_loader.py (Namespace Isolation)"]
    Loader --> Backends["Charge REA | Load REA/atorch (atorch_backend) | BQS REA"]
    HAL -. Simulation Mode .-> Sim["SimulationRig (BatteryPackSimulator ECM)"]
```

## Key Design Decisions

1. **Zero Backend Rewrite & Namespace Isolation (`bms_studio/hal/backend_loader.py`)**
   Both `Charge REA/python_controller` and `Load REA/atorch/python_controller` use the top-level package name `python_controller`. Because `Load REA` uses relative imports internally (apart from `cli`/`main`), `backend_loader.py` binds `Charge REA` to `python_controller` and isolates `Load REA/atorch/python_controller` under the module namespace `atorch_backend` via `importlib.util.spec_from_file_location`.

2. **Immutable Snapshot & Thread-Safe UI Boundary**
   - `TelemetryManager` polls all three instruments in a background thread at configurable intervals (`0.2–10.0 s`) and emits an immutable `SystemSnapshot`.
   - `TestEngine` and `SafetySupervisor` run independently of the GUI event loop: safety checks and `SafetyShield` execute even if GUI rendering lags.
   - `TelemetryQtBridge` marshals snapshots, `SystemEvent`s, and `TestState` updates across thread boundaries via queued Qt signals (`PySide6.QtCore.Signal`).

3. **Canonical Engineering Conventions**
   - Pack Current (`pack_current_a`): **Positive (`+`) = Charging**, **Negative (`-`) = Discharging**.
   - Unavailable/unconnected channels remain `None` (never synthesized as `0.0`).
   - BQ76952 `pack_power_w` is explicitly marked **Host-Derived (`stack_voltage_v * pack_current_a`)**; SOC/SOH are likewise host-estimated.

4. **Plugin Extensibility (`bms_studio/plugins/`)**
   - Controllers implement `BaseController` (`reset`, `compute_action`) and always pass through `SafetyShield.filter()`.
   - Estimators implement `BaseStateEstimator` (`reset`, `update`) and execute inside fault-isolated `EstimatorRunner`.
