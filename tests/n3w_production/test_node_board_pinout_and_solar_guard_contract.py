from __future__ import annotations

import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
FW_DIR = ROOT / "firmware/esphome_rc/f1_0_rc2"
HOST_TEST_SRC = ROOT / "tests/n3w_production/solar_charge_guard_host_test.cpp"


def text(path: Path) -> str:
    return path.read_text(encoding="utf-8")


def test_v411_pcb_pinout_and_hardware_model_isolation() -> None:
    target = text(FW_DIR / "greenhouse_c6_node.yml")
    base = text(FW_DIR / "f1_0_rc2.yml")
    buses = text(FW_DIR / "packages/buses.yml")
    display = text(FW_DIR / "packages/display.yml")
    control = text(FW_DIR / "packages/control.yml")
    sensors = text(FW_DIR / "packages/sensors.yml")
    core = text(FW_DIR / "packages/core.yml")
    uart_guard = text(FW_DIR / "soil_uart_guard.h")

    # Version, build sequence, hardware model isolation, 330k/120k divider, and 3.00V low-battery guard.
    assert 'project_version: "4.1.1"' in target
    assert 'n3w_hardware_model: "greenhouse-wifi-c6-v411"' in target
    assert 'n3w_fw_build_seq: "4"' in target
    assert 'battery_divider_ratio: "3.75"' in target
    assert 'battery_low_threshold: "3.00"' in target
    assert 'battery_low_threshold: "-1.00"' not in target
    assert 'battery_divider_ratio: "3.75"' in base
    assert 'n3w_hardware_model: "greenhouse-wifi-c6-v411"' in base

    # I2C moved to GPIO6/GPIO7 at 50kHz + 13ms timeout with internal pullups disabled;
    # RS-485 UART TX=GPIO21, RX=GPIO23.
    assert "sda: GPIO6" in buses
    assert "scl: GPIO7" in buses
    assert "frequency: 50kHz" in buses
    assert "timeout: 13ms" in buses
    assert "sda_pullup_enabled: false" in buses
    assert "scl_pullup_enabled: false" in buses
    assert "tx_pin: GPIO21" in buses
    assert "rx_pin: GPIO23" in buses
    assert "SOIL_UART_TX_PIN = GPIO_NUM_21" in uart_guard
    assert "SOIL_UART_RX_PIN = GPIO_NUM_23" in uart_guard

    # LCD12864 (ST7920) moved to CLK=GPIO17, MOSI=GPIO16, CS=GPIO4 (active-HIGH -> inverted: true).
    assert "clk_pin: GPIO17" in display
    assert "mosi_pin: GPIO16" in display
    assert "number: GPIO4" in display
    assert "inverted: true" in display
    assert "clk_pin: GPIO2" not in display
    assert "mosi_pin: GPIO3" not in display

    # RS-485 power/SHDN moved to GPIO20; status LED moved to GPIO22; main_power triggers on initial state.
    assert "number: GPIO20" in control
    assert "number: GPIO22" in control
    assert "number: GPIO15" not in control
    assert "number: GPIO6" not in control
    assert "trigger_on_initial_state: true" in control

    # RS-485 V4.1.1 polling sequence: prepare TX idle HIGH before GPIO20 ON; flush before GPIO20 OFF.
    power_up_section = control.split("- id: soil_power_up", 1)[1].split(
        "- id: soil_read_cycle", 1
    )[0]
    assert power_up_section.index("prepare_soil_uart_idle_high") < power_up_section.index(
        "switch.turn_on: sensor_pwr_switch"
    )
    power_down_section = control.split("- id: soil_power_down", 1)[1].split(
        "- id: soil_power_up", 1
    )[0]
    assert power_down_section.index("flush_soil_uart_before_shutdown") < power_down_section.index(
        "switch.turn_off: sensor_pwr_switch"
    )

    # Logger uses native USB_SERIAL_JTAG (UART0 reserved for RS-485).
    assert "hardware_uart: USB_SERIAL_JTAG" in core

    # Earliest boot initializes LCD CS LOW and latches GPIO3 before releasing pad hold.
    assert "solar_charge_guard.h" in core
    assert "priority: 1100" in core
    assert "init_v411_boot_pins_early(" in core

    # Solar NTC ADC on GPIO2 + GPIO3 inhibit wiring + deep-sleep hold.
    assert "pin: GPIO2" in sensors
    assert "id: battery_ntc_adc" in sensors
    assert "id: battery_ntc_temperature" in sensors
    assert "id: solar_charge_inhibited" in sensors
    assert "apply_solar_inhibit_gpio(" in sensors
    sleep_header = text(FW_DIR / "low_battery_sleep.h")
    assert "hold_solar_inhibit_for_deep_sleep(" in sleep_header
    assert "read_solar_ntc_voltage_early(" in sleep_header


def test_solar_charge_guard_cpp_host_unit_tests(tmp_path: Path) -> None:
    binary = tmp_path / "solar_charge_guard_host_test"
    subprocess.run(
        [
            "g++",
            "-std=c++17",
            "-O2",
            "-Wall",
            "-Wextra",
            "-Werror",
            f"-I{FW_DIR}",
            str(HOST_TEST_SRC),
            "-o",
            str(binary),
        ],
        check=True,
    )
    run = subprocess.run([str(binary)], check=True, capture_output=True, text=True)
    assert "SOLAR_CHARGE_GUARD_HOST_TEST_PASS" in run.stdout
