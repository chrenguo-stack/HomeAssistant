from __future__ import annotations

import re

import esphome.codegen as cg
import esphome.config_validation as cv
from esphome.const import CONF_ID
from voluptuous import Invalid

DEPENDENCIES = ["esp32", "greenhouse_n3l_core", "mqtt"]
AUTO_LOAD = ["greenhouse_n3l_core"]

CONF_SYSTEM_ID = "system_id"
CONF_GATEWAY_ID = "gateway_id"
CONF_FW_VERSION = "fw_version"
CONF_UART_NUM = "uart_num"
CONF_TX_PIN = "tx_pin"
CONF_RX_PIN = "rx_pin"
CONF_M0_PIN = "m0_pin"
CONF_M1_PIN = "m1_pin"
CONF_AUX_PIN = "aux_pin"
CONF_LOCAL_SHORT_ADDR = "local_short_addr"
CONF_NET_ID = "net_id"
CONF_CHANNEL = "channel"
CONF_TX_POWER_DBM = "tx_power_dbm"
CONF_STANDBY_GATEWAY = "standby_gateway"
CONF_ACCEPTING_NODES = "accepting_nodes"
CONF_MAINS_POWERED = "mains_powered"
CONF_HEARTBEAT_INTERVAL_MS = "heartbeat_interval_ms"
CONF_MAX_CHILDREN = "max_children"
CONF_MAX_TX_QUEUE = "max_tx_queue"
CONF_MAX_TX_QUEUE_PER_CHILD = "max_tx_queue_per_child"
CONF_CLUSTER_LINK_KEY_HEX = "cluster_link_key_hex"

_IDENTIFIER_RE = re.compile(r"^[A-Za-z0-9_-]{3,64}$")
_HEX_KEY32_RE = re.compile(r"^[0-9a-fA-F]{64}$")

ns = cg.esphome_ns.namespace("greenhouse_n3l_gateway")
GreenhouseN3lGatewayComponent = ns.class_("GreenhouseN3lGatewayComponent", cg.Component)


def _validate_identifier(value: str) -> str:
    value = cv.string_strict(value)
    if not _IDENTIFIER_RE.match(value):
        raise Invalid("must match ^[A-Za-z0-9_-]{3,64}$")
    return value


def _validate_cluster_link_key_hex(value: str) -> str:
    value = cv.string(value).strip()
    if value and not _HEX_KEY32_RE.match(value):
        raise Invalid("cluster_link_key_hex must be empty (fail-closed) or 64 hex characters")
    return value


CONFIG_SCHEMA = cv.Schema(
    {
        cv.GenerateID(): cv.declare_id(GreenhouseN3lGatewayComponent),
        cv.Optional(CONF_SYSTEM_ID, default="gh_lab_01"): _validate_identifier,
        cv.Optional(CONF_GATEWAY_ID, default="gw_n3l_01"): _validate_identifier,
        cv.Optional(CONF_FW_VERSION, default="n3l-m6-dev"): cv.All(
            cv.string, cv.Length(min=0, max=64)
        ),
        cv.Optional(CONF_UART_NUM, default=1): cv.int_range(min=0, max=1),
        cv.Optional(CONF_TX_PIN, default=19): cv.int_range(min=0, max=30),
        cv.Optional(CONF_RX_PIN, default=18): cv.int_range(min=0, max=30),
        cv.Optional(CONF_M0_PIN, default=10): cv.int_range(min=0, max=30),
        cv.Optional(CONF_M1_PIN, default=11): cv.int_range(min=0, max=30),
        cv.Optional(CONF_AUX_PIN, default=20): cv.int_range(min=0, max=30),
        cv.Optional(CONF_LOCAL_SHORT_ADDR, default=0x0001): cv.int_range(min=0x0001, max=0xFFFE),
        cv.Optional(CONF_NET_ID, default=0x42): cv.int_range(min=0x00, max=0xFF),
        cv.Optional(CONF_CHANNEL, default=23): cv.int_range(min=0, max=83),
        cv.Optional(CONF_TX_POWER_DBM, default=10): cv.one_of(10, 13, 17, 22, int=True),
        cv.Optional(CONF_STANDBY_GATEWAY, default=False): cv.boolean,
        cv.Optional(CONF_ACCEPTING_NODES, default=True): cv.boolean,
        cv.Optional(CONF_MAINS_POWERED, default=True): cv.boolean,
        cv.Optional(CONF_HEARTBEAT_INTERVAL_MS, default=15000): cv.int_range(
            min=1000, max=60000
        ),
        cv.Optional(CONF_MAX_CHILDREN, default=20): cv.int_range(min=1, max=20),
        cv.Optional(CONF_MAX_TX_QUEUE, default=16): cv.int_range(min=1, max=64),
        cv.Optional(CONF_MAX_TX_QUEUE_PER_CHILD, default=4): cv.int_range(min=1, max=16),
        cv.Optional(CONF_CLUSTER_LINK_KEY_HEX, default=""): _validate_cluster_link_key_hex,
        cv.Optional("authorized_children", default=[]): cv.ensure_list(
            cv.Schema(
                {
                    cv.Required("short_addr"): cv.int_range(min=0x0001, max=0xFFFE),
                    cv.Required("node_id"): _validate_identifier,
                    cv.Optional("active", default=True): cv.boolean,
                    cv.Optional("path_version", default=1): cv.int_range(
                        min=1, max=4294967295
                    ),
                }
            )
        ),
    }
).extend(cv.COMPONENT_SCHEMA)


async def to_code(config: dict) -> None:
    var = cg.new_Pvariable(config[CONF_ID])
    await cg.register_component(var, config)
    cg.add(
        var.set_identity(
            config[CONF_SYSTEM_ID],
            config[CONF_GATEWAY_ID],
            config[CONF_FW_VERSION],
        )
    )
    cg.add(
        var.set_radio_pins(
            config[CONF_UART_NUM],
            config[CONF_TX_PIN],
            config[CONF_RX_PIN],
            config[CONF_M0_PIN],
            config[CONF_M1_PIN],
            config[CONF_AUX_PIN],
        )
    )
    cg.add(
        var.set_radio_params(
            config[CONF_LOCAL_SHORT_ADDR],
            config[CONF_NET_ID],
            config[CONF_CHANNEL],
            config[CONF_TX_POWER_DBM],
        )
    )
    cg.add(
        var.set_gateway_options(
            config[CONF_STANDBY_GATEWAY],
            config[CONF_ACCEPTING_NODES],
            config[CONF_MAINS_POWERED],
            config[CONF_HEARTBEAT_INTERVAL_MS],
            config[CONF_MAX_CHILDREN],
            config[CONF_MAX_TX_QUEUE],
            config[CONF_MAX_TX_QUEUE_PER_CHILD],
        )
    )
    if config[CONF_CLUSTER_LINK_KEY_HEX]:
        cg.add(var.set_cluster_link_key_hex(config[CONF_CLUSTER_LINK_KEY_HEX]))
    for child in config["authorized_children"]:
        cg.add(
            var.add_authorized_child(
                child["short_addr"],
                child["node_id"],
                child["active"],
                child["path_version"],
            )
        )
