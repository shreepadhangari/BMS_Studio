"""Tests for ProfileManager YAML/JSON persistence and bundled defaults."""

from __future__ import annotations

from dataclasses import replace
from pathlib import Path

from bms_studio.core.profile_manager import (
    ProfileManager,
    SetupBundleProfile,
)


def test_loads_bundled_profiles_and_preserves_custom_writes(tmp_path: Path) -> None:
    pm = ProfileManager(user_config_dir=tmp_path / "cfg")
    assert "li_nmc_4s_5ah" in pm.list_battery_profiles()
    assert "lifepo4_16s_10ah" in pm.list_battery_profiles()
    assert "default_4s_nmc_safe" in pm.list_protection_profiles()
    assert "cccv_charge_4s" in pm.list_test_profiles()

    bat = pm.load_battery_profile("li_nmc_4s_5ah")
    assert bat.series_cells == 4
    assert bat.nominal_capacity_ah == 5.0

    custom_bat = replace(bat, name="custom_4s_lab", display_name="Custom 4S Lab")
    pm.save_battery_profile(custom_bat)

    # Re-initializing ProfileManager must not clobber custom user profiles
    pm2 = ProfileManager(user_config_dir=tmp_path / "cfg")
    assert "custom_4s_lab" in pm2.list_battery_profiles()
    reloaded = pm2.load_battery_profile("custom_4s_lab")
    assert reloaded.display_name == "Custom 4S Lab"


def test_setup_bundle_export_and_import(tmp_path: Path) -> None:
    pm = ProfileManager(user_config_dir=tmp_path / "cfg")
    bat = pm.load_battery_profile("lifepo4_16s_10ah")
    prot = pm.load_protection_profile("default_4s_nmc_safe")
    bundle = SetupBundleProfile(name="test_bundle", battery=bat, protection=prot)

    bundle_path = tmp_path / "exported_setup.yaml"
    pm.save_setup_bundle(bundle_path, bundle)
    restored = pm.load_setup_bundle(bundle_path)
    assert restored.name == "test_bundle"
    assert restored.battery.series_cells == 16
    assert restored.protection.bms.cov_threshold_v == prot.bms.cov_threshold_v
