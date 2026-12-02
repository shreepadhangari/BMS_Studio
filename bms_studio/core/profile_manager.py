"""Battery, Protection, Test, and Setup profile persistence in YAML/JSON."""

from __future__ import annotations

import json
import shutil
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional

import yaml

from bms_studio.utilities.paths import (
    ensure_user_directories,
    get_bundled_config_dir,
)


@dataclass
class BatteryProfile:
    name: str = "li_nmc_4s_5ah"
    display_name: str = "4S Li-ion NMC (5.0 Ah)"
    chemistry: str = "NMC"
    series_cells: int = 4
    nominal_cell_voltage_v: float = 3.70
    max_cell_voltage_v: float = 4.20
    min_cell_voltage_v: float = 2.80
    nominal_pack_voltage_v: float = 14.80
    max_pack_voltage_v: float = 16.80
    min_pack_voltage_v: float = 11.20
    nominal_capacity_ah: float = 5.0
    max_charge_current_a: float = 5.0
    max_discharge_current_a: float = 10.0
    min_charge_temp_c: float = 0.0
    max_charge_temp_c: float = 45.0
    min_discharge_temp_c: float = -10.0
    max_discharge_temp_c: float = 60.0
    sense_resistor_mohm: float = 1.0
    cell_internal_resistance_ohm: float = 0.025


@dataclass
class BMSProtectionProfile:
    cuv_threshold_v: float = 2.75
    cuv_delay_ms: float = 1000.0
    cov_threshold_v: float = 4.25
    cov_delay_ms: float = 500.0
    occ_threshold_a: float = 6.0
    ocd1_threshold_a: float = 12.0
    ocd2_threshold_a: float = 16.0
    scd_threshold_a: float = 40.0
    otc_threshold_c: float = 50.0
    otd_threshold_c: float = 60.0
    utc_threshold_c: float = 0.0
    utd_threshold_c: float = -10.0


@dataclass
class ChargerProtectionProfile:
    voltage_limit_v: float = 16.80
    current_limit_a: float = 2.50
    ovp_limit_v: float = 17.50
    ocp_limit_a: float = 3.00


@dataclass
class LoadProtectionProfile:
    uvp_cutoff_v: float = 11.40
    ovp_limit_v: float = 18.00
    ocp_limit_a: float = 10.50
    opp_limit_w: float = 160.0
    mos_otp_c: float = 90.0
    ext_otp_c: float = 65.0


@dataclass
class SoftwareProtectionLimits:
    max_pack_voltage_v: float = 17.0
    min_pack_voltage_v: float = 11.2
    max_cell_voltage_v: float = 4.22
    min_cell_voltage_v: float = 2.78
    max_charge_current_a: float = 5.0
    max_discharge_current_a: float = 10.0
    max_temp_c: float = 55.0
    min_temp_c: float = -10.0
    max_voltage_ramp_v_per_s: float = 5.0
    max_current_ramp_a_per_s: float = 5.0


@dataclass
class ProtectionProfile:
    name: str = "default_4s_nmc_safe"
    display_name: str = "Default 4S NMC Safe Protection Profile"
    bms: BMSProtectionProfile = field(default_factory=BMSProtectionProfile)
    charger: ChargerProtectionProfile = field(default_factory=ChargerProtectionProfile)
    load: LoadProtectionProfile = field(default_factory=LoadProtectionProfile)
    software: SoftwareProtectionLimits = field(default_factory=SoftwareProtectionLimits)


@dataclass
class TestProfile:
    name: str = "cccv_charge_4s"
    display_name: str = "4S NMC CC-CV Charge"
    battery_profile: str = "li_nmc_4s_5ah"
    operation_mode: str = "CCCV_CHARGE"  # CC_CHARGE, CCCV_CHARGE, MULTI_STAGE_CHARGE, RL_CHARGE, CC_DISCHARGE, CV_DISCHARGE, CP_DISCHARGE, CHARGE_REST_DISCHARGE, CHARGE_REST_DISCHARGE_REST, CYCLE_TEST
    target_voltage_v: float = 16.80
    target_current_a: float = 2.50
    target_power_w: float = 0.0
    termination_current_a: float = 0.25
    cutoff_voltage_v: float = 11.40
    min_cell_cutoff_v: float = 2.80
    max_cell_cutoff_v: float = 4.20
    max_duration_s: float = 14400.0
    rest_duration_s: float = 30.0
    cycle_count: int = 1
    sampling_interval_s: float = 0.5
    output_dir: str = ""
    controller_name: str = "cccv_charger"
    enabled_estimators: List[str] = field(
        default_factory=lambda: ["coulomb_counting", "ocv_lookup", "ekf", "ukf"]
    )
    shadow_mode: bool = False
    multi_stage_steps: List[Dict[str, float]] = field(default_factory=list)


@dataclass
class SetupBundleProfile:
    name: str
    battery: BatteryProfile
    protection: ProtectionProfile


class ProfileManager:
    """Loads bundled defaults and persists user profiles without overwriting user customizations."""

    def __init__(self, user_config_dir: Optional[Path] = None, bundled_config_dir: Optional[Path] = None) -> None:
        self._bundled_dir = bundled_config_dir or get_bundled_config_dir()
        if user_config_dir is not None:
            self._user_dir = Path(user_config_dir)
            for sub in ("battery_profiles", "protection_profiles", "test_profiles"):
                (self._user_dir / sub).mkdir(parents=True, exist_ok=True)
        else:
            dirs = ensure_user_directories()
            self._user_dir = dirs["config_dir"]
        self._seed_defaults()

    def _seed_defaults(self) -> None:
        for sub in ("battery_profiles", "protection_profiles", "test_profiles"):
            src_dir = self._bundled_dir / sub
            dst_dir = self._user_dir / sub
            dst_dir.mkdir(parents=True, exist_ok=True)
            if src_dir.exists():
                for src_file in src_dir.glob("*.yaml"):
                    dst_file = dst_dir / src_file.name
                    if not dst_file.exists():
                        shutil.copy2(src_file, dst_file)

    @property
    def user_config_dir(self) -> Path:
        return self._user_dir

    def load_application_config(self) -> Dict[str, Any]:
        app_yaml = self._bundled_dir / "application_config.yaml"
        if app_yaml.exists():
            return yaml.safe_load(app_yaml.read_text(encoding="utf-8")) or {}
        return {}

    def load_hardware_config(self) -> Dict[str, Any]:
        hw_yaml = self._bundled_dir / "hardware_config.yaml"
        if hw_yaml.exists():
            return yaml.safe_load(hw_yaml.read_text(encoding="utf-8")) or {}
        return {}

    @staticmethod
    def _read_structured_file(path: Path) -> Dict[str, Any]:
        text = path.read_text(encoding="utf-8")
        if path.suffix.lower() == ".json":
            return json.loads(text)
        return yaml.safe_load(text) or {}

    @staticmethod
    def _write_structured_file(path: Path, data: Dict[str, Any]) -> Path:
        path.parent.mkdir(parents=True, exist_ok=True)
        if path.suffix.lower() == ".json":
            path.write_text(json.dumps(data, indent=2), encoding="utf-8")
        else:
            path.write_text(yaml.safe_dump(data, sort_keys=False), encoding="utf-8")
        return path

    def _list_names(self, subfolder: str) -> List[str]:
        folder = self._user_dir / subfolder
        names = {p.stem for p in folder.glob("*.yaml")}
        names.update(p.stem for p in folder.glob("*.json"))
        return sorted(names)

    def _find_profile_file(self, subfolder: str, name: str) -> Path:
        folder = self._user_dir / subfolder
        for ext in (".yaml", ".yml", ".json"):
            cand = folder / f"{name}{ext}"
            if cand.exists():
                return cand
        raise FileNotFoundError(f"Profile '{name}' not found in {folder}")

    def list_battery_profiles(self) -> List[str]:
        return self._list_names("battery_profiles")

    def load_battery_profile(self, name: str) -> BatteryProfile:
        data = self._read_structured_file(self._find_profile_file("battery_profiles", name))
        return BatteryProfile(**data)

    def save_battery_profile(self, profile: BatteryProfile, as_json: bool = False) -> Path:
        ext = ".json" if as_json else ".yaml"
        target = self._user_dir / "battery_profiles" / f"{profile.name}{ext}"
        return self._write_structured_file(target, asdict(profile))

    def list_protection_profiles(self) -> List[str]:
        return self._list_names("protection_profiles")

    def load_protection_profile(self, name: str) -> ProtectionProfile:
        data = self._read_structured_file(self._find_profile_file("protection_profiles", name))
        return ProtectionProfile(
            name=data.get("name", name),
            display_name=data.get("display_name", name),
            bms=BMSProtectionProfile(**data.get("bms", {})),
            charger=ChargerProtectionProfile(**data.get("charger", {})),
            load=LoadProtectionProfile(**data.get("load", {})),
            software=SoftwareProtectionLimits(**data.get("software", {})),
        )

    def save_protection_profile(self, profile: ProtectionProfile, as_json: bool = False) -> Path:
        ext = ".json" if as_json else ".yaml"
        target = self._user_dir / "protection_profiles" / f"{profile.name}{ext}"
        return self._write_structured_file(target, asdict(profile))

    def list_test_profiles(self) -> List[str]:
        return self._list_names("test_profiles")

    def load_test_profile(self, name: str) -> TestProfile:
        data = self._read_structured_file(self._find_profile_file("test_profiles", name))
        return TestProfile(**data)

    def save_test_profile(self, profile: TestProfile, as_json: bool = False) -> Path:
        ext = ".json" if as_json else ".yaml"
        target = self._user_dir / "test_profiles" / f"{profile.name}{ext}"
        return self._write_structured_file(target, asdict(profile))

    def save_setup_bundle(self, path: Path, bundle: SetupBundleProfile) -> Path:
        data = {
            "name": bundle.name,
            "battery": asdict(bundle.battery),
            "protection": asdict(bundle.protection),
        }
        return self._write_structured_file(path, data)

    def load_setup_bundle(self, path: Path) -> SetupBundleProfile:
        data = self._read_structured_file(path)
        prot_d = data.get("protection", {})
        return SetupBundleProfile(
            name=data.get("name", path.stem),
            battery=BatteryProfile(**data["battery"]),
            protection=ProtectionProfile(
                name=prot_d.get("name", path.stem),
                display_name=prot_d.get("display_name", path.stem),
                bms=BMSProtectionProfile(**prot_d.get("bms", {})),
                charger=ChargerProtectionProfile(**prot_d.get("charger", {})),
                load=LoadProtectionProfile(**prot_d.get("load", {})),
                software=SoftwareProtectionLimits(**prot_d.get("software", {})),
            ),
        )
