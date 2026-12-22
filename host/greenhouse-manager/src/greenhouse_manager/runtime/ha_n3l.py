from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any, Literal

from .ha_discovery import _manager_version
from .ingest import PublishMessage
from .n3l_wire import CMD_MAX_WINDOW_S
from .topics import (
    n3l_gateway_diagnostics_topic,
    n3l_ha_control_topic,
    n3l_node_command_result_topic,
    n3l_node_diagnostics_topic,
    n3l_summary_diagnostics_topic,
)

MAX_HA_CONTROL_PAYLOAD_BYTES = 1024
MAX_RELAY_CHANNEL = 15
ALLOWED_HA_CONTROL_ACTIONS = frozenset({"noop_ping", "time_sync", "relay_set"})
_ALLOWED_KEYS = frozenset({"action", "request_id", "window_s", "channel", "state"})


class N3lControlError(ValueError):
    """Fail-closed validation error for HA N3-L controlled downlink requests."""

    def __init__(self, code: str, detail: str | None = None) -> None:
        super().__init__(detail or code)
        self.code = code
        self.detail = detail


@dataclass(frozen=True, slots=True)
class N3lHaControlRequest:
    action: Literal["noop_ping", "time_sync", "relay_set"]
    request_id: str | None = None
    window_s: int = CMD_MAX_WINDOW_S
    channel: int | None = None
    state: bool | None = None


def parse_n3l_ha_control_payload(raw: bytes) -> N3lHaControlRequest:
    """Strictly parse a non-retained QoS 1 HA N3-L control command JSON payload."""
    if not isinstance(raw, (bytes, bytearray)) or len(raw) == 0:
        raise N3lControlError("empty_control_payload")
    if len(raw) > MAX_HA_CONTROL_PAYLOAD_BYTES:
        raise N3lControlError("control_payload_too_large")
    try:
        doc = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise N3lControlError("malformed_control_json", str(exc)) from exc
    if not isinstance(doc, dict):
        raise N3lControlError("control_payload_not_object")

    unknown = set(doc.keys()) - _ALLOWED_KEYS
    if unknown:
        raise N3lControlError("unknown_control_fields")

    action = doc.get("action")
    if not isinstance(action, str) or action not in ALLOWED_HA_CONTROL_ACTIONS:
        raise N3lControlError("unsupported_control_action")

    request_id = doc.get("request_id")
    if request_id is not None and (
        not isinstance(request_id, str)
        or not request_id.strip()
        or len(request_id) > 64
        or not request_id.isascii()
    ):
        raise N3lControlError("invalid_request_id")

    window_s = doc.get("window_s", CMD_MAX_WINDOW_S)
    if (
        not isinstance(window_s, int)
        or isinstance(window_s, bool)
        or not 1 <= window_s <= CMD_MAX_WINDOW_S
    ):
        raise N3lControlError("cmd_window_out_of_range")

    channel: int | None = None
    state: bool | None = None
    if action == "relay_set":
        raw_ch = doc.get("channel")
        raw_st = doc.get("state")
        if (
            not isinstance(raw_ch, int)
            or isinstance(raw_ch, bool)
            or not 0 <= raw_ch <= MAX_RELAY_CHANNEL
        ):
            raise N3lControlError("invalid_relay_channel")
        if not isinstance(raw_st, bool):
            raise N3lControlError("invalid_relay_state")
        channel = raw_ch
        state = raw_st
    elif "channel" in doc or "state" in doc:
        raise N3lControlError("unexpected_relay_fields")

    return N3lHaControlRequest(
        action=action,  # type: ignore[arg-type]
        request_id=request_id,
        window_s=window_s,
        channel=channel,
        state=state,
    )


def _payload_hash(payload: dict[str, Any]) -> str:
    encoded = json.dumps(
        payload, ensure_ascii=False, separators=(",", ":"), sort_keys=True
    ).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def _now_iso() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds").replace("+00:00", "Z")


@dataclass(slots=True)
class HomeAssistantN3lSurface:
    """Publishes read-only N3-L HA diagnostics and optional controlled downlink buttons."""

    system_id: str
    prefix: str = "homeassistant"
    device_name_prefix: str = "温室监测节点"
    enabled: bool = True
    control_enabled: bool = False
    _published_hashes: dict[str, str] = field(default_factory=dict, init=False)

    def gateway_discovery_topic(self, gateway_id: str) -> str:
        return f"{self.prefix}/device/n3l_gw_{gateway_id}/config"

    def node_discovery_topic(self, node_id: str) -> str:
        return f"{self.prefix}/device/{node_id}_n3l/config"

    @staticmethod
    def _origin() -> dict[str, str]:
        return {
            "name": "greenhouse-manager",
            "sw_version": _manager_version(),
        }

    def _gateway_discovery_payload(
        self, gateway_id: str, gw: dict[str, Any]
    ) -> dict[str, Any]:
        state_topic = n3l_gateway_diagnostics_topic(self.system_id, gateway_id)
        return {
            "device": {
                "identifiers": [f"gh_{self.system_id}_n3l_gw_{gateway_id}"],
                "name": f"LoRa 网关 {gateway_id}",
                "manufacturer": "Greenhouse Monitoring System",
                "model": "ESP32-C6 LoRa Gateway (N3-L)",
                "serial_number": gateway_id,
                "sw_version": str(gw.get("fw_version") or "unknown"),
            },
            "origin": self._origin(),
            "state_topic": state_topic,
            "qos": 1,
            "components": {
                "gateway_online": {
                    "p": "binary_sensor",
                    "name": "网关在线状态",
                    "unique_id": f"{self.system_id}_{gateway_id}_online",
                    "device_class": "connectivity",
                    "entity_category": "diagnostic",
                    "value_template": "{{ 'ON' if value_json.online else 'OFF' }}",
                    "payload_on": "ON",
                    "payload_off": "OFF",
                },
                "radio_healthy": {
                    "p": "binary_sensor",
                    "name": "射频模块健康",
                    "unique_id": f"{self.system_id}_{gateway_id}_radio_healthy",
                    "device_class": "running",
                    "entity_category": "diagnostic",
                    "value_template": "{{ 'ON' if value_json.radio_healthy else 'OFF' }}",
                    "payload_on": "ON",
                    "payload_off": "OFF",
                },
                "lease_state": {
                    "p": "sensor",
                    "name": "网关租约状态",
                    "unique_id": f"{self.system_id}_{gateway_id}_lease_state",
                    "entity_category": "diagnostic",
                    "icon": "mdi:key-chain",
                    "value_template": "{{ value_json.lease_state }}",
                },
                "active_children_count": {
                    "p": "sensor",
                    "name": "服务子节点数",
                    "unique_id": f"{self.system_id}_{gateway_id}_active_children_count",
                    "entity_category": "diagnostic",
                    "state_class": "measurement",
                    "value_template": "{{ value_json.active_children_count }}",
                },
                "tx_queue_depth": {
                    "p": "sensor",
                    "name": "下行队列深度",
                    "unique_id": f"{self.system_id}_{gateway_id}_tx_queue_depth",
                    "entity_category": "diagnostic",
                    "state_class": "measurement",
                    "value_template": "{{ value_json.tx_queue_depth }}",
                },
                "dropped_frames": {
                    "p": "sensor",
                    "name": "丢帧计数",
                    "unique_id": f"{self.system_id}_{gateway_id}_dropped_frames",
                    "entity_category": "diagnostic",
                    "state_class": "total_increasing",
                    "value_template": "{{ value_json.dropped_frames }}",
                },
            },
        }

    def _node_discovery_payload(self, node_id: str) -> dict[str, Any]:
        suffix = node_id.rsplit("-", 1)[-1]
        state_topic = n3l_node_diagnostics_topic(self.system_id, node_id)
        components: dict[str, dict[str, Any]] = {
            "lora_active_gateway": {
                "p": "sensor",
                "name": "LoRa 活动网关",
                "unique_id": f"{node_id}_lora_active_gateway",
                "entity_category": "diagnostic",
                "icon": "mdi:access-point-network",
                "value_template": "{{ value_json.active_gateway_id or 'none' }}",
            },
            "lora_path_version": {
                "p": "sensor",
                "name": "LoRa 路径代次",
                "unique_id": f"{node_id}_lora_path_version",
                "entity_category": "diagnostic",
                "value_template": "{{ value_json.path_version }}",
            },
            "lora_role": {
                "p": "sensor",
                "name": "LoRa 节点角色",
                "unique_id": f"{node_id}_lora_role",
                "entity_category": "diagnostic",
                "value_template": "{{ value_json.lora_role }}",
            },
            "lora_short_addr": {
                "p": "sensor",
                "name": "LoRa 短地址",
                "unique_id": f"{node_id}_lora_short_addr",
                "entity_category": "diagnostic",
                "value_template": "{{ value_json.lora_short_addr }}",
            },
            "lora_last_cmd_status": {
                "p": "sensor",
                "name": "LoRa 最近命令状态",
                "unique_id": f"{node_id}_lora_last_cmd_status",
                "entity_category": "diagnostic",
                "value_template": "{{ value_json.last_cmd_status }}",
            },
        }
        if self.control_enabled:
            cmd_topic = n3l_ha_control_topic(self.system_id, node_id)
            components["lora_noop_ping"] = {
                "p": "button",
                "name": "LoRa 链路诊断探测",
                "unique_id": f"{node_id}_lora_noop_ping",
                "entity_category": "diagnostic",
                "command_topic": cmd_topic,
                "payload_press": '{"action":"noop_ping"}',
                "qos": 1,
                "retain": False,
            }
            components["lora_time_sync"] = {
                "p": "button",
                "name": "LoRa 校时同步 (TS1)",
                "unique_id": f"{node_id}_lora_time_sync",
                "entity_category": "diagnostic",
                "command_topic": cmd_topic,
                "payload_press": '{"action":"time_sync"}',
                "qos": 1,
                "retain": False,
            }
        return {
            "device": {
                "identifiers": [f"gh_{self.system_id}_{node_id}"],
                "name": f"{self.device_name_prefix} {suffix}",
                "manufacturer": "Greenhouse Monitoring System",
                "model": "ESP32-C6-WROOM-1 Monitoring Node",
                "serial_number": node_id,
            },
            "origin": self._origin(),
            "state_topic": state_topic,
            "qos": 1,
            "components": components,
        }

    @staticmethod
    def _gateway_state_payload(gateway_id: str, gw: dict[str, Any]) -> dict[str, Any]:
        if gw.get("revoked"):
            lease_state = "revoked"
        elif gw.get("lease_expired"):
            lease_state = "expired"
        else:
            lease_state = "active"
        return {
            "schema": "gh.n3l.gateway-diagnostics/1",
            "gateway_id": gateway_id,
            "short_addr": gw.get("short_addr"),
            "channel": gw.get("channel"),
            "online": bool(gw.get("online", False)),
            "radio_healthy": gw.get("radio_healthy"),
            "accepting_nodes": gw.get("accepting_nodes"),
            "lease_state": lease_state,
            "active_children_count": int(gw.get("active_children_count", 0)),
            "tx_queue_depth": int(gw.get("tx_queue_depth", 0)),
            "dropped_frames": int(gw.get("dropped_frames", 0)),
            "fw_version": gw.get("fw_version"),
        }

    @staticmethod
    def _node_state_payload(node_id: str, node: dict[str, Any]) -> dict[str, Any]:
        return {
            "schema": "gh.n3l.node-diagnostics/1",
            "node_id": node_id,
            "lora_short_addr": node.get("lora_short_addr"),
            "lora_role": node.get("lora_role"),
            "lora_key_epoch": node.get("lora_key_epoch"),
            "last_boot_id": node.get("last_boot_id"),
            "active_gateway_id": node.get("active_gateway_id"),
            "path_version": int(node.get("path_version", 0)),
            "cmd_high_water": int(node.get("cmd_high_water", 0)),
            "sync_seq_high_water": int(node.get("sync_seq_high_water", 0)),
            "in_flight_cmd_id": node.get("in_flight_cmd_id"),
            "last_cmd_status": str(node.get("last_cmd_status") or "idle"),
        }

    def messages_for_snapshot(
        self, snapshot: dict[str, Any]
    ) -> tuple[PublishMessage, ...]:
        if not self.enabled:
            return ()

        candidates: list[tuple[str, dict[str, Any]]] = [
            (n3l_summary_diagnostics_topic(self.system_id), snapshot)
        ]

        gateways = snapshot.get("gateways")
        if isinstance(gateways, dict):
            for gw_id, gw_info in sorted(gateways.items()):
                if not isinstance(gw_info, dict):
                    continue
                if gw_info.get("revoked"):
                    continue
                candidates.append(
                    (
                        self.gateway_discovery_topic(gw_id),
                        self._gateway_discovery_payload(gw_id, gw_info),
                    )
                )
                candidates.append(
                    (
                        n3l_gateway_diagnostics_topic(self.system_id, gw_id),
                        self._gateway_state_payload(gw_id, gw_info),
                    )
                )

        nodes = snapshot.get("nodes")
        if isinstance(nodes, dict):
            for node_id, node_info in sorted(nodes.items()):
                if not isinstance(node_info, dict):
                    continue
                candidates.append(
                    (
                        self.node_discovery_topic(node_id),
                        self._node_discovery_payload(node_id),
                    )
                )
                candidates.append(
                    (
                        n3l_node_diagnostics_topic(self.system_id, node_id),
                        self._node_state_payload(node_id, node_info),
                    )
                )

        messages: list[PublishMessage] = []
        for topic, payload in candidates:
            digest = _payload_hash(payload)
            if self._published_hashes.get(topic) == digest:
                continue
            self._published_hashes[topic] = digest
            messages.append(PublishMessage(topic=topic, payload=payload, qos=1, retain=True))
        return tuple(messages)

    def command_result_message(
        self,
        *,
        node_id: str,
        action: str,
        status: str,
        code: str | None = None,
        request_id: str | None = None,
        cmd_id: int | None = None,
        sync_seq: int | None = None,
        tx_id: str | None = None,
    ) -> PublishMessage:
        return PublishMessage(
            topic=n3l_node_command_result_topic(self.system_id, node_id),
            payload={
                "schema": "gh.n3l.command-result/1",
                "node_id": node_id,
                "action": action,
                "status": status,
                "code": code,
                "request_id": request_id,
                "cmd_id": cmd_id,
                "sync_seq": sync_seq,
                "tx_id": tx_id,
                "updated_at": _now_iso(),
            },
            qos=1,
            retain=True,
        )

    def retirement_messages_for_node(self, node_id: str) -> tuple[PublishMessage, ...]:
        return (
            PublishMessage(
                topic=self.node_discovery_topic(node_id),
                payload=b"",
                qos=1,
                retain=True,
            ),
            PublishMessage(
                topic=n3l_node_diagnostics_topic(self.system_id, node_id),
                payload=b"",
                qos=1,
                retain=True,
            ),
            PublishMessage(
                topic=n3l_node_command_result_topic(self.system_id, node_id),
                payload=b"",
                qos=1,
                retain=True,
            ),
        )

    def retirement_messages_for_gateway(self, gateway_id: str) -> tuple[PublishMessage, ...]:
        return (
            PublishMessage(
                topic=self.gateway_discovery_topic(gateway_id),
                payload=b"",
                qos=1,
                retain=True,
            ),
            PublishMessage(
                topic=n3l_gateway_diagnostics_topic(self.system_id, gateway_id),
                payload=b"",
                qos=1,
                retain=True,
            ),
        )

    def clear_node_cache(self, node_id: str) -> None:
        self._published_hashes.pop(self.node_discovery_topic(node_id), None)
        self._published_hashes.pop(n3l_node_diagnostics_topic(self.system_id, node_id), None)

    def clear_gateway_cache(self, gateway_id: str) -> None:
        self._published_hashes.pop(self.gateway_discovery_topic(gateway_id), None)
        self._published_hashes.pop(
            n3l_gateway_diagnostics_topic(self.system_id, gateway_id), None
        )
