from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
FW_DIR = ROOT / "firmware/esphome_rc/f1_0_rc2"
NODE_TARGET = FW_DIR / "greenhouse_c6_node.yml"
LEGACY_TARGET = FW_DIR / "f1_0_rc2_n3w_target.yml"
BASE = FW_DIR / "f1_0_rc2.yml"
CHANGELOG = FW_DIR / "CHANGELOG.md"
CORE = FW_DIR / "packages/core.yml"
CONTROL = FW_DIR / "packages/control.yml"
DISPLAY = FW_DIR / "packages/display.yml"
SENSORS = FW_DIR / "packages/sensors.yml"
TRANSPORT = FW_DIR / "packages/n3w_product_transport.yml"
SLEEP_HEADER = FW_DIR / "low_battery_sleep.h"


def text(path: Path) -> str:
    return path.read_text(encoding="utf-8")


def test_intuitive_entry_filename_version_bump_and_changelog() -> None:
    assert NODE_TARGET.is_file()
    assert not LEGACY_TARGET.exists()
    assert CHANGELOG.is_file()

    target = text(NODE_TARGET)
    changelog = text(CHANGELOG)
    assert 'project_version: "4.1.1"' in target
    assert 'battery_low_threshold: "-1.00"' in target
    assert "## `4.1.1`" in changelog
    assert "F1.0-RC2-N3W-TARGET-0.3" in changelog
    assert "F1.0-RC2-N3W-TARGET-0.2" in changelog
    assert "greenhouse_c6_node.yml" in changelog


def test_cpu_80mhz_wifi_always_on_and_info_logging() -> None:
    core = text(CORE)
    assert "cpu_frequency: 80MHz" in core
    assert "power_save_mode: NONE" in core
    assert "level: INFO" in core
    assert "echo_filtered_modbus: DEBUG" not in core


def test_lcd_stops_1hz_polling_and_renders_hhmm() -> None:
    display = text(DISPLAY)
    control = text(CONTROL)
    assert "update_interval: never" in display
    assert "update_interval: 1s" not in display
    assert "blink_state" not in display
    assert '"%H:%M"' in display
    assert '"%H:%M:%S"' not in display
    assert "component.update: lcd" in control


def test_sensors_aligned_to_60s_and_derived_sensors_event_driven() -> None:
    base = text(BASE)
    target = text(NODE_TARGET)
    sensors = text(SENSORS)
    control = text(CONTROL)
    assert "scd30_update_interval: 30s" in base
    assert "scd30_update_interval: 60s" in target
    assert "update_interval: 30s" not in sensors
    assert "id: scd30_sensor" in sensors
    assert "id(vpd).publish_state(" in sensors
    assert "id(dew_point).publish_state(" in sensors
    assert "id(absolute_humidity).publish_state(" in sensors
    assert "id(ppfd).publish_state(" in sensors
    # RS485 retry window remains intact.
    assert "delay: 8s" in control
    # Battery-aware status LED turns off on battery power.
    assert "on_release:" in control
    assert "switch.turn_off: status_led_switch" in control


def test_transport_interval_avoids_1s_polling_when_provisioned() -> None:
    transport = text(TRANSPORT)
    assert "interval: 1s" not in transport
    assert "interval: 4s" in transport
    assert "provisioned_synced" in transport


def test_low_battery_deep_sleep_has_main_power_safety_guard() -> None:
    core = text(CORE)
    control = text(CONTROL)
    sensors = text(SENSORS)
    header = text(SLEEP_HEADER)

    assert "low_battery_sleep.h" in core
    assert "handle_low_battery_deep_sleep_wakeup(" in core
    assert "!on_main_power && vbat <= ${battery_low_threshold}f && !grace" in sensors
    assert "binary_sensor.is_on: main_power" in control
    assert "enter_low_battery_deep_sleep(" in control
    assert "stop_scd30_continuous_measurement(" in header
    assert "shutdown_wireless_for_low_battery(" in header
    assert "esp_sleep_enable_ext1_wakeup(" in header
    assert "esp_sleep_enable_timer_wakeup(" in header
    assert "esp_deep_sleep_start()" in header
