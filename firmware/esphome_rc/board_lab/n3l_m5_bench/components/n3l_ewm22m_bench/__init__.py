from __future__ import annotations

import esphome.codegen as cg
import esphome.config_validation as cv
from esphome.components.esp32 import include_builtin_idf_component
from esphome.const import CONF_ID
from voluptuous import Invalid

DEPENDENCIES = ["esp32"]

CONF_ROLE = "role"
CONF_TX_ENABLED = "tx_enabled"
CONF_ANTENNA_ATTACHED_50OHM = "antenna_attached_50ohm"
CONF_UART_NUM = "uart_num"
CONF_TX_PIN = "tx_pin"
CONF_RX_PIN = "rx_pin"
CONF_M0_PIN = "m0_pin"
CONF_M1_PIN = "m1_pin"
CONF_AUX_PIN = "aux_pin"
CONF_POWER_STATUS_PIN = "power_status_pin"
CONF_LOCAL_ADDRESS = "local_address"
CONF_PEER_ADDRESS = "peer_address"
CONF_NET_ID = "net_id"
CONF_CHANNEL = "channel"
CONF_TX_POWER_DBM = "tx_power_dbm"
CONF_SAMPLE_INTERVAL_MS = "sample_interval_ms"
CONF_CONTROL_INTERVAL_MS = "control_interval_ms"
CONF_BACKUP_PEER_ADDRESS = "backup_peer_address"
CONF_STANDBY_GATEWAY = "standby_gateway"
CONF_PROBE_INTERVAL_MS = "probe_interval_ms"
CONF_FAILOVER_TIMEOUT_MS = "failover_timeout_ms"

ns = cg.esphome_ns.namespace("n3l_ewm22m_bench")
N3lEwm22mBench = ns.class_("N3lEwm22mBench", cg.Component)


def _validate_rf_safety(config: dict) -> dict:
    role = config[CONF_ROLE]
    tx_enabled = config[CONF_TX_ENABLED]
    antenna = config[CONF_ANTENNA_ATTACHED_50OHM]
    if role == "no_tx_probe" and tx_enabled:
        raise Invalid("role 'no_tx_probe' forbids tx_enabled=true")
    if tx_enabled and not antenna:
        raise Invalid("tx_enabled=true requires antenna_attached_50ohm=true (B1 safety red line)")
    return config


CONFIG_SCHEMA = cv.All(
    cv.Schema(
        {
            cv.GenerateID(): cv.declare_id(N3lEwm22mBench),
            cv.Required(CONF_ROLE): cv.one_of(
                "no_tx_probe", "gateway", "node_control", "node_sensor", lower=True
            ),
            cv.Optional(CONF_TX_ENABLED, default=False): cv.boolean,
            cv.Optional(CONF_ANTENNA_ATTACHED_50OHM, default=False): cv.boolean,
            cv.Optional(CONF_UART_NUM, default=1): cv.int_range(min=0, max=1),
            cv.Optional(CONF_TX_PIN, default=19): cv.int_range(min=0, max=30),
            cv.Optional(CONF_RX_PIN, default=18): cv.int_range(min=0, max=30),
            cv.Optional(CONF_M0_PIN, default=10): cv.int_range(min=0, max=30),
            cv.Optional(CONF_M1_PIN, default=11): cv.int_range(min=0, max=30),
            cv.Optional(CONF_AUX_PIN, default=20): cv.int_range(min=0, max=30),
            cv.Optional(CONF_POWER_STATUS_PIN, default=0): cv.int_range(min=0, max=30),
            cv.Optional(CONF_LOCAL_ADDRESS, default=0x0001): cv.int_range(min=0, max=0xFFFF),
            cv.Optional(CONF_PEER_ADDRESS, default=0x0002): cv.int_range(min=0, max=0xFFFF),
            cv.Optional(CONF_BACKUP_PEER_ADDRESS, default=0x0000): cv.int_range(
                min=0, max=0xFFFF
            ),
            cv.Optional(CONF_STANDBY_GATEWAY, default=False): cv.boolean,
            cv.Optional(CONF_NET_ID, default=0x42): cv.int_range(min=0, max=0xFF),
            cv.Optional(CONF_CHANNEL, default=23): cv.int_range(min=0, max=83),
            cv.Optional(CONF_TX_POWER_DBM, default=10): cv.one_of(10, 13, 17, 22, int=True),
            cv.Optional(CONF_SAMPLE_INTERVAL_MS, default=10000): cv.int_range(
                min=2000, max=300000
            ),
            cv.Optional(CONF_CONTROL_INTERVAL_MS, default=15000): cv.int_range(
                min=5000, max=300000
            ),
            cv.Optional(CONF_PROBE_INTERVAL_MS, default=8000): cv.int_range(
                min=3000, max=120000
            ),
            cv.Optional(CONF_FAILOVER_TIMEOUT_MS, default=18000): cv.int_range(
                min=6000, max=180000
            ),
        }
    ).extend(cv.COMPONENT_SCHEMA),
    _validate_rf_safety,
)


async def to_code(config: dict) -> None:
    include_builtin_idf_component("nvs_flash")
    include_builtin_idf_component("mbedtls")
    cg.add_build_flag('-DMBEDTLS_CONFIG_FILE=\\"mbedtls/esp_config.h\\"')

    var = cg.new_Pvariable(config[CONF_ID])
    await cg.register_component(var, config)
    cg.add(var.set_role(config[CONF_ROLE]))
    cg.add(var.set_tx_enabled(config[CONF_TX_ENABLED]))
    cg.add(var.set_uart_num(config[CONF_UART_NUM]))
    cg.add(var.set_pins(
        config[CONF_TX_PIN],
        config[CONF_RX_PIN],
        config[CONF_M0_PIN],
        config[CONF_M1_PIN],
        config[CONF_AUX_PIN],
        config[CONF_POWER_STATUS_PIN],
    ))
    cg.add(var.set_radio_params(
        config[CONF_LOCAL_ADDRESS],
        config[CONF_PEER_ADDRESS],
        config[CONF_NET_ID],
        config[CONF_CHANNEL],
        config[CONF_TX_POWER_DBM],
    ))
    cg.add(var.set_intervals(
        config[CONF_SAMPLE_INTERVAL_MS],
        config[CONF_CONTROL_INTERVAL_MS],
    ))
    cg.add(var.set_failover_params(
        config[CONF_BACKUP_PEER_ADDRESS],
        config[CONF_STANDBY_GATEWAY],
        config[CONF_PROBE_INTERVAL_MS],
        config[CONF_FAILOVER_TIMEOUT_MS],
    ))
