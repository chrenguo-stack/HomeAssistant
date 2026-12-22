from __future__ import annotations

import re
from dataclasses import dataclass

_ID = r"[A-Za-z0-9_-]{3,64}"
_NODE_TELEMETRY_RE = re.compile(
    rf"^gh/v1/(?P<system_id>{_ID})/ingress/node/(?P<node_id>{_ID})/telemetry$"
)
_CANONICAL_TELEMETRY_RE = re.compile(
    rf"^gh/v1/(?P<system_id>{_ID})/state/(?P<node_id>{_ID})/telemetry$"
)
_HISTORY_REPLAY_RE = re.compile(
    rf"^gh/v1/(?P<system_id>{_ID})/ingress/node/(?P<node_id>{_ID})/history$"
)


@dataclass(frozen=True, slots=True)
class NodeTelemetryTopic:
    system_id: str
    node_id: str


def parse_node_telemetry_topic(topic: str) -> NodeTelemetryTopic:
    match = _NODE_TELEMETRY_RE.fullmatch(topic)
    if match is None:
        raise ValueError(f"Unsupported telemetry topic: {topic}")
    return NodeTelemetryTopic(
        system_id=match.group("system_id"),
        node_id=match.group("node_id"),
    )


def parse_canonical_telemetry_topic(topic: str) -> NodeTelemetryTopic:
    match = _CANONICAL_TELEMETRY_RE.fullmatch(topic)
    if match is None:
        raise ValueError(f"Unsupported canonical telemetry topic: {topic}")
    return NodeTelemetryTopic(
        system_id=match.group("system_id"),
        node_id=match.group("node_id"),
    )


def parse_history_replay_topic(topic: str) -> NodeTelemetryTopic:
    match = _HISTORY_REPLAY_RE.fullmatch(topic)
    if match is None:
        raise ValueError(f"Unsupported history replay topic: {topic}")
    return NodeTelemetryTopic(
        system_id=match.group("system_id"),
        node_id=match.group("node_id"),
    )


def ingress_subscription(system_id: str) -> str:
    return f"gh/v1/{system_id}/ingress/node/+/telemetry"


def history_replay_subscription(system_id: str) -> str:
    return f"gh/v1/{system_id}/ingress/node/+/history"


def canonical_telemetry_subscription(system_id: str) -> str:
    return f"gh/v1/{system_id}/state/+/telemetry"


def canonical_telemetry_topic(system_id: str, node_id: str) -> str:
    return f"gh/v1/{system_id}/state/{node_id}/telemetry"


def history_replay_ack_topic(system_id: str, node_id: str) -> str:
    return f"gh/v1/{system_id}/out/node/{node_id}/history/ack"


def availability_topic(system_id: str, node_id: str) -> str:
    return f"gh/v1/{system_id}/state/{node_id}/availability"


def diagnostic_topic(system_id: str, node_id: str) -> str:
    return f"gh/v1/{system_id}/state/{node_id}/diagnostic"


_NODE_OTA_STATUS_RE = re.compile(
    rf"^gh/v1/(?P<system_id>{_ID})/ingress/node/(?P<node_id>{_ID})/ota/status$"
)


def parse_node_ota_status_topic(topic: str) -> NodeTelemetryTopic:
    match = _NODE_OTA_STATUS_RE.fullmatch(topic)
    if match is None:
        raise ValueError(f"Unsupported node OTA status topic: {topic}")
    return NodeTelemetryTopic(
        system_id=match.group("system_id"),
        node_id=match.group("node_id"),
    )


def node_ota_command_topic(system_id: str, node_id: str) -> str:
    return f"gh/v1/{system_id}/out/node/{node_id}/ota/command"


def node_ota_status_topic(system_id: str, node_id: str) -> str:
    return f"gh/v1/{system_id}/ingress/node/{node_id}/ota/status"


def node_ota_status_subscription(system_id: str) -> str:
    return f"gh/v1/{system_id}/ingress/node/+/ota/status"


_NODE_OTA_HA_CONTROL_RE = re.compile(
    rf"^gh/v1/(?P<system_id>{_ID})/control/node/(?P<node_id>{_ID})/ota$"
)


def parse_node_ota_ha_control_topic(topic: str) -> NodeTelemetryTopic:
    match = _NODE_OTA_HA_CONTROL_RE.fullmatch(topic)
    if match is None:
        raise ValueError(f"Unsupported node OTA HA control topic: {topic}")
    return NodeTelemetryTopic(
        system_id=match.group("system_id"),
        node_id=match.group("node_id"),
    )


def node_ota_ha_control_topic(system_id: str, node_id: str) -> str:
    return f"gh/v1/{system_id}/control/node/{node_id}/ota"


def node_ota_ha_control_subscription(system_id: str) -> str:
    return f"gh/v1/{system_id}/control/node/+/ota"


def node_ota_ha_state_topic(system_id: str, node_id: str) -> str:
    return f"gh/v1/{system_id}/state/node/{node_id}/ota"


def node_ota_ha_attributes_topic(system_id: str, node_id: str) -> str:
    return f"gh/v1/{system_id}/state/node/{node_id}/ota/attributes"


def t1_homeassistant_ota_control_topic(system_id: str) -> str:
    return f"gh/v1/{system_id}/control/t1/homeassistant/ota"


def t1_homeassistant_ota_state_topic(system_id: str) -> str:
    return f"gh/v1/{system_id}/state/t1/homeassistant/ota"


def t1_homeassistant_ota_attributes_topic(system_id: str) -> str:
    return f"gh/v1/{system_id}/state/t1/homeassistant/ota/attributes"


_GATEWAY_FRAME_RE = re.compile(
    rf"^gh/v1/(?P<system_id>{_ID})/ingress/gateway/(?P<gateway_id>{_ID})/(?P<node_id>{_ID})/frame$"
)
_GATEWAY_STATUS_RE = re.compile(
    rf"^gh/v1/(?P<system_id>{_ID})/ingress/gateway/(?P<gateway_id>{_ID})/status$"
)


@dataclass(frozen=True, slots=True)
class GatewayFrameTopic:
    system_id: str
    gateway_id: str
    node_id: str


@dataclass(frozen=True, slots=True)
class GatewayStatusTopic:
    system_id: str
    gateway_id: str


def gateway_frame_subscription(system_id: str) -> str:
    return f"gh/v1/{system_id}/ingress/gateway/+/+/frame"


def gateway_status_subscription(system_id: str) -> str:
    return f"gh/v1/{system_id}/ingress/gateway/+/status"


def parse_gateway_frame_topic(topic: str) -> GatewayFrameTopic:
    match = _GATEWAY_FRAME_RE.fullmatch(topic)
    if match is None:
        raise ValueError(f"Unsupported gateway frame topic: {topic}")
    return GatewayFrameTopic(
        system_id=match.group("system_id"),
        gateway_id=match.group("gateway_id"),
        node_id=match.group("node_id"),
    )


def parse_gateway_status_topic(topic: str) -> GatewayStatusTopic:
    match = _GATEWAY_STATUS_RE.fullmatch(topic)
    if match is None:
        raise ValueError(f"Unsupported gateway status topic: {topic}")
    return GatewayStatusTopic(
        system_id=match.group("system_id"),
        gateway_id=match.group("gateway_id"),
    )


def gateway_tx_topic(system_id: str, gateway_id: str) -> str:
    return f"gh/v1/{system_id}/out/gateway/{gateway_id}/tx"


_N3L_HA_CONTROL_RE = re.compile(
    rf"^gh/v1/(?P<system_id>{_ID})/control/n3l/node/(?P<node_id>{_ID})/command$"
)


def parse_n3l_ha_control_topic(topic: str) -> NodeTelemetryTopic:
    match = _N3L_HA_CONTROL_RE.fullmatch(topic)
    if match is None:
        raise ValueError(f"Unsupported N3-L HA control topic: {topic}")
    return NodeTelemetryTopic(
        system_id=match.group("system_id"),
        node_id=match.group("node_id"),
    )


def n3l_ha_control_topic(system_id: str, node_id: str) -> str:
    return f"gh/v1/{system_id}/control/n3l/node/{node_id}/command"


def n3l_ha_control_subscription(system_id: str) -> str:
    return f"gh/v1/{system_id}/control/n3l/node/+/command"


def n3l_summary_diagnostics_topic(system_id: str) -> str:
    return f"gh/v1/{system_id}/state/n3l/diagnostics"


def n3l_gateway_diagnostics_topic(system_id: str, gateway_id: str) -> str:
    return f"gh/v1/{system_id}/state/n3l/gateway/{gateway_id}/diagnostics"


def n3l_node_diagnostics_topic(system_id: str, node_id: str) -> str:
    return f"gh/v1/{system_id}/state/n3l/node/{node_id}/diagnostics"


def n3l_node_command_result_topic(system_id: str, node_id: str) -> str:
    return f"gh/v1/{system_id}/state/n3l/node/{node_id}/command_result"

