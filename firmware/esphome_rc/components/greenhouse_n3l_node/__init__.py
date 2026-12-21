from __future__ import annotations

import re

import esphome.codegen as cg
import esphome.config_validation as cv
from esphome.components import binary_sensor, sensor, switch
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
CONF_NODE_ROOT_KEY_HEX = "node_root_key_hex"
CONF_CLUSTER_LINK_KEY_HEX = "cluster_link_key_hex"
CONF_TEST_RELAY_SWITCH_ID = "test_relay_switch_id"

ENV_SENSOR_BITS = (
    ("air_temperature_sensor_id", 0),
    ("air_humidity_sensor_id", 1),
    ("co2_sensor_id", 2),
    ("illuminance_sensor_id", 3),
    ("soil_temperature_sensor_id", 4),
    ("soil_moisture_sensor_id", 5),
    ("soil_ec_sensor_id", 6),
)

ROLE_CODES = {
    "sensor_battery": 1,
    "control_mains": 2,
    "mixed_mains": 3,
}

ALLOWED_TX_POWER_DBM = [10, 13, 17, 22]
_HEX_KEY32_RE = re.compile(r"^[0-9a-fA-F]{64}$")


def _validate_system_id(value: object) -> str:
    sid = cv.string_strict(value)
    if re.fullmatch(r"[A-Za-z0-9_-]{3,64}", sid) is None:
        raise cv.Invalid(
            "system_id must be 3..64 ASCII letters, digits, '_' or '-'"
        )
    return sid


def _validate_hex_key32(value: object) -> str:
    raw = cv.string(value).strip()
    if raw and not _HEX_KEY32_RE.match(raw):
        raise cv.Invalid("key hex must be empty (fail-closed) or 64 hex characters")
    return raw


greenhouse_n3l_node_ns = cg.esphome_ns.namespace("greenhouse_n3l_node")
GreenhouseN3lNodeComponent = greenhouse_n3l_node_ns.class_(
    "GreenhouseN3lNodeComponent", cg.Component
)

_SCHEMA_FIELDS: dict = {
    cv.GenerateID(): cv.declare_id(GreenhouseN3lNodeComponent),
    cv.Required(CONF_SYSTEM_ID): _validate_system_id,
    cv.Required(CONF_SHORT_ADDR): cv.int_range(min=1, max=65534),
    cv.Required(CONF_ROLE): cv.enum(ROLE_CODES, lower=True),
    cv.Optional(CONF_PRIMARY_GW_SHORT, default=0): cv.int_range(min=0, max=65534),
    cv.Optional(CONF_BACKUP_GW_SHORT, default=0): cv.int_range(min=0, max=65534),
    cv.Optional(CONF_KEY_EPOCH, default=1): cv.int_range(min=1, max=65535),
    cv.Optional(CONF_CHANNEL, default=23): cv.int_range(min=0, max=83),
    cv.Optional(CONF_NET_ID, default=0x42): cv.int_range(min=0, max=255),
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
    cv.Optional(CONF_NODE_ROOT_KEY_HEX, default=""): _validate_hex_key32,
    cv.Optional(CONF_CLUSTER_LINK_KEY_HEX, default=""): _validate_hex_key32,
    cv.Optional(CONF_PWR_ST_SENSOR_ID): cv.use_id(binary_sensor.BinarySensor),
    cv.Optional(CONF_VBAT_SENSOR_ID): cv.use_id(sensor.Sensor),
    cv.Optional(CONF_TEST_RELAY_SWITCH_ID): cv.use_id(switch.Switch),
}
for _conf_key, _bit in ENV_SENSOR_BITS:
    _SCHEMA_FIELDS[cv.Optional(_conf_key)] = cv.use_id(sensor.Sensor)

CONFIG_SCHEMA = cv.Schema(_SCHEMA_FIELDS).extend(cv.COMPONENT_SCHEMA)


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
    if config[CONF_NODE_ROOT_KEY_HEX]:
        cg.add(var.set_node_root_key_hex(config[CONF_NODE_ROOT_KEY_HEX]))
    if config[CONF_CLUSTER_LINK_KEY_HEX]:
        cg.add(var.set_cluster_link_key_hex(config[CONF_CLUSTER_LINK_KEY_HEX]))

    if CONF_PWR_ST_SENSOR_ID in config:
        pwr = await cg.get_variable(config[CONF_PWR_ST_SENSOR_ID])
        cg.add(var.set_pwr_st_sensor(pwr))
    if CONF_VBAT_SENSOR_ID in config:
        vbat = await cg.get_variable(config[CONF_VBAT_SENSOR_ID])
        cg.add(var.set_vbat_sensor(vbat))
    for conf_key, bit in ENV_SENSOR_BITS:
        if conf_key in config:
            env_sensor = await cg.get_variable(config[conf_key])
            cg.add(var.set_env_sensor(bit, env_sensor))
    if CONF_TEST_RELAY_SWITCH_ID in config:
        sw = await cg.get_variable(config[CONF_TEST_RELAY_SWITCH_ID])
        cg.add(var.set_test_relay_switch(sw))
