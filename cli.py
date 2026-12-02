"""Headless diagnostic, interface discovery, replay, and simulation CLI for BMS Studio."""

from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path
from typing import List, Optional

_APP_ROOT = Path(__file__).resolve().parent
if str(_APP_ROOT) not in sys.path:
    sys.path.insert(0, str(_APP_ROOT))

from bms_studio.core.application_manager import ApplicationManager
from bms_studio.core.profile_manager import ProfileManager
from bms_studio.storage.replay_manager import ReplayManager


def _cmd_discover() -> int:
    app_mgr = ApplicationManager(start_telemetry=False)
    try:
        out = {
            "charger_interfaces": app_mgr.devices.charger.list_available_interfaces(),
            "load_interfaces": app_mgr.devices.load.list_available_interfaces(),
            "bms_interfaces": app_mgr.devices.bms.list_available_interfaces(),
        }
        print(json.dumps(out, indent=2))
        return 0
    finally:
        app_mgr.shutdown()


def _cmd_diagnose(sim: bool) -> int:
    app_mgr = ApplicationManager(start_telemetry=False)
    try:
        if sim:
            app_mgr.set_simulation_mode(True)
            app_mgr.devices.connect_all()
        reports = app_mgr.devices.run_all_diagnostics()
        payload = {}
        all_ok = True
        for key, rep in reports.items():
            all_ok = all_ok and rep.overall_ok
            payload[key] = {
                "overall_ok": rep.overall_ok,
                "summary": rep.summary,
                "checks": [
                    {"name": c.name, "passed": c.passed, "severity": c.severity, "detail": c.detail}
                    for c in rep.checks
                ],
                "suggested_commands": rep.suggested_commands,
            }
        print(json.dumps(payload, indent=2))
        return 0 if (all_ok or not sim) else 1
    finally:
        app_mgr.shutdown()


def _cmd_replay(csv_path: Path, export_json: Optional[Path]) -> int:
    ds = ReplayManager.load_test(csv_path)
    summary = {
        "csv_path": str(ds.csv_path),
        "rows": len(ds.snapshots),
        "duration_s": round(ds.duration_s, 3),
        "status": ds.metadata.get("status", "UNKNOWN"),
        "warnings": ds.validation_warnings,
    }
    if export_json is not None:
        out_p = ReplayManager.export_summary_json(ds, export_json)
        summary["exported_summary_json"] = str(out_p)
    print(json.dumps(summary, indent=2))
    return 0


def _cmd_sim_smoke(mode: str, duration_s: float) -> int:
    app_mgr = ApplicationManager(start_telemetry=True)
    try:
        app_mgr.set_simulation_mode(True)
        conn = app_mgr.devices.connect_all()
        if not conn.step0_ready:
            print(f"ERROR: Simulation devices did not connect cleanly: {conn.errors}", file=sys.stderr)
            return 1
        app_mgr.apply_configuration_to_instruments(app_mgr.active_battery, app_mgr.active_protection)

        from dataclasses import replace

        tp = replace(app_mgr.active_test, operation_mode=mode)
        if mode in ("CC_DISCHARGE", "CV_DISCHARGE", "CP_DISCHARGE"):
            tp = replace(
                tp,
                controller_name={
                    "CC_DISCHARGE": "cc_discharge",
                    "CV_DISCHARGE": "cv_discharge",
                    "CP_DISCHARGE": "cp_discharge",
                }[mode],
            )
        app_mgr.update_profiles(test_profile=tp)
        time.sleep(0.6)
        csv_path = app_mgr.test_engine.start_test()
        time.sleep(max(0.5, duration_s))
        app_mgr.test_engine.stop_test()
        ds = ReplayManager.load_test(csv_path)
        print(
            json.dumps(
                {
                    "csv_path": str(csv_path),
                    "rows": len(ds.snapshots),
                    "status": ds.metadata.get("status"),
                    "warnings": ds.validation_warnings,
                },
                indent=2,
            )
        )
        return 0 if len(ds.snapshots) > 0 else 1
    finally:
        app_mgr.shutdown()


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="BMS Studio Headless CLI")
    sub = parser.add_subparsers(dest="command", required=True)

    sub.add_parser("discover", help="Enumerate available USB serial, HID, and I2C hardware interfaces")

    p_diag = sub.add_parser("diagnose", help="Run non-destructive diagnostics on all 3 instruments")
    p_diag.add_argument("--sim", action="store_true", help="Connect simulated instruments before diagnosing")

    p_rep = sub.add_parser("replay", help="Validate and inspect a recorded test CSV + metadata file")
    p_rep.add_argument("csv_path", type=Path, help="Path to bms_test_*.csv")
    p_rep.add_argument("--export-summary", type=Path, default=None, help="Optional output summary JSON path")

    p_smoke = sub.add_parser("sim-smoke", help="Run a short end-to-end simulation smoke test")
    p_smoke.add_argument("--mode", default="CCCV_CHARGE", help="TestProfile operation_mode")
    p_smoke.add_argument("--duration", type=float, default=1.5, help="Run duration in seconds")

    p_prof = sub.add_parser("profiles", help="List available battery, protection, and test profiles")

    args = parser.parse_args(argv)
    if args.command == "discover":
        return _cmd_discover()
    if args.command == "diagnose":
        return _cmd_diagnose(args.sim)
    if args.command == "replay":
        return _cmd_replay(args.csv_path, args.export_summary)
    if args.command == "sim-smoke":
        return _cmd_sim_smoke(args.mode, args.duration)
    if args.command == "profiles":
        pm = ProfileManager()
        print(
            json.dumps(
                {
                    "battery": pm.list_battery_profiles(),
                    "protection": pm.list_protection_profiles(),
                    "test": pm.list_test_profiles(),
                },
                indent=2,
            )
        )
        return 0
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
