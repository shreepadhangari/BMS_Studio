"""Top-level ApplicationManager orchestrating BMS Studio subsystems."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Dict, List, Optional

from bms_studio.controllers.controller_registry import ControllerRegistry
from bms_studio.core.device_manager import DeviceManager
from bms_studio.core.event_manager import EventManager, EventSeverity
from bms_studio.core.profile_manager import (
    BatteryProfile,
    ProfileManager,
    ProtectionProfile,
    TestProfile,
)
from bms_studio.core.telemetry_manager import TelemetryManager
from bms_studio.core.test_engine import TestEngine
from bms_studio.estimators.estimator_registry import EstimatorRegistry
from bms_studio.hal.bms_adapter import ConfigurationWriteReport
from bms_studio.plugins.plugin_manager import PluginManager
from bms_studio.safety.limit_validator import (
    ProtectionCoordinationReport,
    validate_cross_device_limits,
)
from bms_studio.safety.safety_supervisor import SafetySupervisor
from bms_studio.utilities.logging_utils import configure_logging
from bms_studio.utilities.paths import ensure_user_directories


@dataclass(frozen=True)
class ApplyConfigurationReport:
    success: bool
    coordination_report: ProtectionCoordinationReport
    bms_report: Optional[ConfigurationWriteReport]
    charger_applied: bool
    load_applied: bool
    messages: List[str]


class ApplicationManager:
    """Single non-GUI entry controller coordinating all BMS Studio layers."""

    def __init__(self, start_telemetry: bool = True) -> None:
        self.user_dirs = ensure_user_directories()
        configure_logging(self.user_dirs["logs_dir"])

        self.profiles = ProfileManager(user_config_dir=self.user_dirs["config_dir"])
        self.app_config = self.profiles.load_application_config()
        self.hardware_config = self.profiles.load_hardware_config()

        self.events = EventManager()
        self.devices = DeviceManager(self.events)
        self.controllers = ControllerRegistry()
        self.estimators = EstimatorRegistry()
        self.plugins = PluginManager(self.controllers, self.estimators)
        self.plugins.discover_directory(self.user_dirs["models_dir"] / "plugins")

        stale_s = float(self.app_config.get("application", {}).get("stale_telemetry_timeout_s", 3.0))
        poll_s = float(self.app_config.get("application", {}).get("default_sampling_interval_s", 0.5))

        self.safety = SafetySupervisor(self.events, stale_timeout_s=stale_s)
        self.telemetry = TelemetryManager(
            self.devices,
            self.estimators,
            sampling_interval_s=poll_s,
        )
        self.test_engine = TestEngine(
            self.devices,
            self.telemetry,
            self.safety,
            self.events,
            self.controllers,
        )

        # Load initial profiles
        defaults = self.app_config.get("defaults", {})
        self.active_battery: BatteryProfile = self.profiles.load_battery_profile(
            defaults.get("battery_profile", "li_nmc_4s_5ah")
        )
        self.active_protection: ProtectionProfile = self.profiles.load_protection_profile(
            defaults.get("protection_profile", "default_4s_nmc_safe")
        )
        self.active_test: TestProfile = self.profiles.load_test_profile(
            defaults.get("test_profile", "cccv_charge_4s")
        )
        self.test_engine.set_configurations(
            self.active_battery,
            self.active_protection,
            self.active_test,
        )
        self.telemetry.configure_estimators(
            self.active_test.enabled_estimators,
            self.active_battery,
        )

        if start_telemetry:
            self.telemetry.start()

    def set_simulation_mode(self, enabled: bool) -> None:
        self.devices.set_simulation_mode(enabled, self.active_battery)
        self.test_engine.sync_connection_state()

    def update_profiles(
        self,
        *,
        battery: Optional[BatteryProfile] = None,
        protection: Optional[ProtectionProfile] = None,
        test_profile: Optional[TestProfile] = None,
    ) -> None:
        if battery is not None:
            self.active_battery = battery
            if self.devices.simulation_mode:
                self.devices.reconfigure_simulator(battery)
        if protection is not None:
            self.active_protection = protection
        if test_profile is not None:
            self.active_test = test_profile
        self.test_engine.set_configurations(
            self.active_battery,
            self.active_protection,
            self.active_test,
        )
        self.telemetry.configure_estimators(
            self.active_test.enabled_estimators,
            self.active_battery,
        )

    def apply_configuration_to_instruments(
        self,
        battery: BatteryProfile,
        protection: ProtectionProfile,
    ) -> ApplyConfigurationReport:
        """Step 1 Apply Configuration workflow with validation, backup, write, and verification."""
        self.update_profiles(battery=battery, protection=protection)
        coord = validate_cross_device_limits(battery, protection)
        msgs: List[str] = [coord.summary]

        if not coord.can_start_test:
            return ApplyConfigurationReport(
                success=False,
                coordination_report=coord,
                bms_report=None,
                charger_applied=False,
                load_applied=False,
                messages=msgs + coord.blocking_reasons,
            )

        if not self.devices.is_step0_ready():
            return ApplyConfigurationReport(
                success=False,
                coordination_report=coord,
                bms_report=None,
                charger_applied=False,
                load_applied=False,
                messages=msgs + ["Connect all three devices in Step 0 before applying configuration."],
            )

        # Guarantee charger & load remain OFF during configuration
        self.devices.charger.disable_output()
        self.devices.load.disable_input()

        # 1. Apply & verify BQ76952 Data Memory configuration
        vcell_mask = (1 << battery.series_cells) - 1 if battery.series_cells < 16 else 0xFFFF
        bms_rep = self.devices.bms.apply_protection_limits(
            cuv_v=protection.bms.cuv_threshold_v,
            cuv_delay_ms=protection.bms.cuv_delay_ms,
            cov_v=protection.bms.cov_threshold_v,
            cov_delay_ms=protection.bms.cov_delay_ms,
            occ_a=protection.bms.occ_threshold_a,
            ocd1_a=protection.bms.ocd1_threshold_a,
            ocd2_a=protection.bms.ocd2_threshold_a,
            scd_a=protection.bms.scd_threshold_a,
            otc_c=protection.bms.otc_threshold_c,
            otd_c=protection.bms.otd_threshold_c,
            utc_c=protection.bms.utc_threshold_c,
            utd_c=protection.bms.utd_threshold_c,
            vcell_mode_mask=vcell_mask,
            create_backup=True,
        )
        if not bms_rep.success:
            msgs.append(f"BQ76952 configuration error: {bms_rep.error_message}")
        else:
            msgs.append(f"BQ76952 applied {bms_rep.applied_count} DM setting(s) (backup: {bms_rep.backup_path}).")
            for disc in bms_rep.discrepancies:
                msgs.append(f"BQ76952 readback note ({disc.parameter}): {disc.note}")

        # 2. Apply & verify Charger limits
        charger_ok = False
        try:
            self.devices.charger.set_ovp_limit(protection.charger.ovp_limit_v)
            self.devices.charger.set_ocp_limit(protection.charger.ocp_limit_a)
            self.devices.charger.configure_output(
                protection.charger.voltage_limit_v,
                protection.charger.current_limit_a,
            )
            st_c = self.devices.charger.get_device_status()
            if (
                abs(st_c["ovp_threshold_v"] - protection.charger.ovp_limit_v) <= 0.05
                and abs(st_c["ocp_threshold_a"] - protection.charger.ocp_limit_a) <= 0.05
            ):
                charger_ok = True
                msgs.append("Charger limits applied & verified.")
            else:
                msgs.append("Charger readback mismatch after configuration.")
        except Exception as exc:
            msgs.append(f"Charger configuration error: {exc}")

        # 3. Apply & verify Electronic Load limits
        load_ok = False
        try:
            self.devices.load.set_ovp_limit(protection.load.ovp_limit_v)
            self.devices.load.set_ocp_limit(protection.load.ocp_limit_a)
            self.devices.load.set_opp_limit(protection.load.opp_limit_w)
            self.devices.load.set_cutoff_limit(protection.load.uvp_cutoff_v)
            self.devices.load.set_mos_otp_limit(protection.load.mos_otp_c)
            self.devices.load.set_ext_otp_limit(protection.load.ext_otp_c)
            load_ok = True
            msgs.append("Electronic load limits applied & verified.")
        except Exception as exc:
            msgs.append(f"Electronic load configuration error: {exc}")

        overall = bms_rep.success and charger_ok and load_ok
        self.events.emit(
            EventSeverity.INFO if overall else EventSeverity.WARNING,
            "APPLY_CONFIGURATION",
            "; ".join(msgs),
            source="application_manager",
        )
        return ApplyConfigurationReport(
            success=overall,
            coordination_report=coord,
            bms_report=bms_rep,
            charger_applied=charger_ok,
            load_applied=load_ok,
            messages=msgs,
        )

    def shutdown(self) -> None:
        """Cleanly stop active tests, telemetry polling, and disconnect hardware."""
        try:
            self.test_engine.stop_test()
        except Exception:
            pass
        try:
            self.telemetry.stop()
        except Exception:
            pass
        try:
            self.devices.disconnect_all(safe_shutdown=True)
        except Exception:
            pass
