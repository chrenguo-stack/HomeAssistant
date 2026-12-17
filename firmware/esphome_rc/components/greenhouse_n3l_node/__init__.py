from __future__ import annotations

import re

import esphome.codegen as cg
import esphome.config_validation as cv
from esphome.components import binary_sensor, sensor
from esphome.const import CONF_ID

DEPENDENCIES = ["esp32", "greenhouse_n3l_core"]
AUTO_LOAD = ["greenhouse_n3l_core"]

CONF_SYSTEM_ID = "system_id"
CONF_SHORT_ADDR = "short_addr"
CONF_ROLE = "role"
CONF_PRIMARY_GW_SHORT = "primary_gw_short"
CONF_BACKUP_GW_SHORT = "backup_gw_short"
CONF_KEY_EPOCH = "key_epoch"
CONF_CHANNEL = "channel"
CONF_NET_ID = "net_id"
CONF_TX_POWER_DBM = "tx_power_dbm"
CONF_TELEM_PERIOD = "telem_period"
CONF_TELEM_JITTER = "telem_jitter"
CONF_PROBE_INTERVAL = "probe_interval"
CONF_UART_PORT = "uart_port"
CONF_TX_PIN = "tx_pin"
CONF_RX_PIN = "rx_pin"
CONF_M0_PIN = "m0_pin"
CONF_M1_PIN = "m1_pin"
CONF_AUX_PIN = "aux_pin"
CONF_PWR_ST_SENSOR_ID = "pwr_st_sensor_id"
CONF_VBAT_SENSOR_ID = "vbat_sensor_id"

ROLE_CODES = {
    "sensor_battery": 1,
    "control_mains": 2,
    "mixed_mains": 3,
}

ALLOWED_TX_POWER_DBM = [10, 13, 17, 22]


def _validate_system_id(value: object) -> str:
    sid = cv.string_strict(value)
    if re.fullmatch(r"[A-Za-z0-9_-]{3,64}", sid) is None:
        raise cv.Invalid(
            "system_id must be 3..64 ASCII letters, digits, '_' or '-'"
        )
    return sid


greenhouse_n3l_node_ns = cg.esphome_ns.namespace("greenhouse_n3l_node")
GreenhouseN3lNodeComponent = greenhouse_n3l_node_ns.class_(
    "GreenhouseN3lNodeComponent", cg.Component
)

CONFIG_SCHEMA = cv.Schema(
    {
        cv.GenerateID(): cv.declare_id(GreenhouseN3lNodeComponent),
        cv.Required(CONF_SYSTEM_ID): _validate_system_id,
        cv.Required(CONF_SHORT_ADDR): cv.int_range(min=1, max=65534),
        cv.Required(CONF_ROLE): cv.enum(ROLE_CODES, lower=True),
        cv.Optional(CONF_PRIMARY_GW_SHORT, default=0): cv.int_range(
            min=0, max=65534
        ),
        cv.Optional(CONF_BACKUP_GW_SHORT, default=0): cv.int_range(
            min=0, max=65534
        ),
        cv.Optional(CONF_KEY_EPOCH, default=1): cv.int_range(min=1, max=65535),
        cv.Optional(CONF_CHANNEL, default=23): cv.int_range(min=0, max=83),
        cv.Optional(CONF_NET_ID, default=0): cv.int_range(min=0, max=255),
        # M5 iron rule: default 10 dBm until M7 rail-droop validation.
        cv.Optional(CONF_TX_POWER_DBM, default=10): cv.one_of(
            *ALLOWED_TX_POWER_DBM, int=True
        ),
        cv.Optional(CONF_TELEM_PERIOD, default="30s"): cv.positive_time_period_milliseconds,
        cv.Optional(CONF_TELEM_JITTER, default="4s"): cv.positive_time_period_milliseconds,
        cv.Optional(CONF_PROBE_INTERVAL, default="8s"): cv.positive_time_period_milliseconds,
        # Confirmed ESP32-C6 board pinout defaults.
        cv.Optional(CONF_UART_PORT, default=1): cv.int_range(min=0, max=2),
        cv.Optional(CONF_TX_PIN, default=19): cv.int_range(min=0, max=30),
        cv.Optional(CONF_RX_PIN, default=18): cv.int_range(min=0, max=30),
        cv.Optional(CONF_M0_PIN, default=10): cv.int_range(min=0, max=30),
        cv.Optional(CONF_M1_PIN, default=11): cv.int_range(min=0, max=30),
        cv.Optional(CONF_AUX_PIN, default=20): cv.int_range(min=0, max=30),
        cv.Optional(CONF_PWR_ST_SENSOR_ID): cv.use_id(binary_sensor.BinarySensor),
        cv.Optional(CONF_VBAT_SENSOR_ID): cv.use_id(sensor.Sensor),
    }
).extend(cv.COMPONENT_SCHEMA)


async def to_code(config: dict) -> None:
    var = cg.new_Pvariable(config[CONF_ID])
    await cg.register_component(var, config)

    cg.add(var.set_system_id(config[CONF_SYSTEM_ID]))
    cg.add(var.set_short_addr(config[CONF_SHORT_ADDR]))
    cg.add(var.set_role(config[CONF_ROLE]))
    cg.add(var.set_primary_gw_short(config[CONF_PRIMARY_GW_SHORT]))
    cg.add(var.set_backup_gw_short(config[CONF_BACKUP_GW_SHORT]))
    cg.add(var.set_key_epoch(config[CONF_KEY_EPOCH]))
    cg.add(var.set_channel(config[CONF_CHANNEL]))
    cg.add(var.set_net_id(config[CONF_NET_ID]))
    cg.add(var.set_tx_power_dbm(config[CONF_TX_POWER_DBM]))
    cg.add(var.set_telem_period_ms(config[CONF_TELEM_PERIOD]))
    cg.add(var.set_telem_jitter_ms(config[CONF_TELEM_JITTER]))
    cg.add(var.set_probe_interval_ms(config[CONF_PROBE_INTERVAL]))
    cg.add(
        var.set_pins(
            config[CONF_UART_PORT],
            config[CONF_TX_PIN],
            config[CONF_RX_PIN],
            config[CONF_M0_PIN],
            config[CONF_M1_PIN],
            config[CONF_AUX_PIN],
        )
    )

    if CONF_PWR_ST_SENSOR_ID in config:
        pwr = await cg.get_variable(config[CONF_PWR_ST_SENSOR_ID])
        cg.add(var.set_pwr_st_sensor(pwr))
    if CONF_VBAT_SENSOR_ID in config:
        vbat = await cg.get_variable(config[CONF_VBAT_SENSOR_ID])
        cg.add(var.set_vbat_sensor(vbat))
