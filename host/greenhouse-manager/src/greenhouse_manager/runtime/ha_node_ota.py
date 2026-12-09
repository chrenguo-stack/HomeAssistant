from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass, field
from typing import Any

from .ha_discovery import _manager_version
from .ingest import PublishMessage
from .node_ota_manager import NodeOtaProjection
from .topics import (
    node_ota_ha_attributes_topic,
    node_ota_ha_control_topic,
    node_ota_ha_state_topic,
)


def _payload_hash(payload: dict[str, Any]) -> str:
    encoded = json.dumps(
        payload, ensure_ascii=False, separators=(",", ":"), sort_keys=True
    ).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def build_node_ota_install_payload(
    *,
    fw_version: str,
    fw_build_seq: int,
) -> str:
    return json.dumps(
        {
            "action": "INSTALL",
            "fw_version": fw_version,
            "fw_build_seq": fw_build_seq,
        },
        ensure_ascii=False,
        separators=(",", ":"),
        sort_keys=True,
    )


def parse_node_ota_install_payload(raw: bytes) -> tuple[str | None, int | None]:
    """Parse HA update entity install trigger (JSON or default INSTALL string)."""
    text = raw.decode("utf-8").strip()
    if text == "INSTALL":
        return None, None
    doc = json.loads(text)
    if not isinstance(doc, dict) or doc.get("action") != "INSTALL":
        raise ValueError("invalid_node_ota_control_payload")
    fw_ver = doc.get("fw_version")
    fw_seq = doc.get("fw_build_seq")
    if fw_ver is not None and (not isinstance(fw_ver, str) or not fw_ver):
        raise ValueError("invalid_fw_version")
    if fw_seq is not None and (type(fw_seq) is not int or fw_seq < 1):
        raise ValueError("invalid_fw_build_seq")
    return fw_ver, fw_seq


@dataclass(slots=True)
class HomeAssistantNodeOtaSurface:
    """Publishes one Home Assistant MQTT `update` entity per ESP32-C6 node."""

    system_id: str
    prefix: str = "homeassistant"
    device_name_prefix: str = "温室监测节点"
    enabled: bool = True
    _published_hashes: dict[str, str] = field(default_factory=dict, init=False)

    def discovery_topic(self, node_id: str) -> str:
        return f"{self.prefix}/update/{node_id}_firmware/config"

    def _device_info(self, node_id: str, firmware_version: str) -> dict[str, Any]:
        suffix = node_id.rsplit("-", 1)[-1]
        return {
            "identifiers": [f"gh_{self.system_id}_{node_id}"],
            "name": f"{self.device_name_prefix} {suffix}",
            "manufacturer": "Greenhouse Monitoring System",
            "model": "ESP32-C6-WROOM-1 Monitoring Node",
            "serial_number": node_id,
            "sw_version": firmware_version,
        }

    @staticmethod
    def _origin() -> dict[str, str]:
        return {
            "name": "greenhouse-manager",
            "sw_version": _manager_version(),
        }

    def _discovery_payload(self, projection: NodeOtaProjection) -> dict[str, Any]:
        rec = projection.record
        payload: dict[str, Any] = {
            "name": "节点固件",
            "unique_id": f"n3w_{self.system_id}_{rec.node_id}_firmware_update",
            "device": self._device_info(rec.node_id, rec.current_fw_version),
            "origin": self._origin(),
            "device_class": "firmware",
            "entity_category": "config",
            "state_topic": node_ota_ha_state_topic(self.system_id, rec.node_id),
            "json_attributes_topic": node_ota_ha_attributes_topic(
                self.system_id, rec.node_id
            ),
            "qos": 1,
            "retain": False,
        }
        if projection.installable and projection.cached_release is not None:
            payload["command_topic"] = node_ota_ha_control_topic(
                self.system_id, rec.node_id
            )
            payload["payload_install"] = build_node_ota_install_payload(
                fw_version=projection.cached_release.release.fw_version,
                fw_build_seq=projection.cached_release.release.fw_build_seq,
            )
        return payload

    def _state_payload(self, projection: NodeOtaProjection) -> dict[str, Any]:
        rec = projection.record
        latest_version = rec.current_fw_version
        release_summary = projection.notice
        if (
            projection.cached_release is not None
            and projection.eligibility is not None
            and projection.eligibility.eligible
        ):
            latest_version = projection.cached_release.release.fw_version
            if projection.relay_only:
                release_summary = projection.notice
            elif release_summary is None:
                release_summary = projection.cached_release.release.release_notes

        state_doc: dict[str, Any] = {
            "installed_version": rec.current_fw_version,
            "latest_version": latest_version,
            "title": f"{rec.hardware_model} 节点固件",
            "in_progress": projection.in_progress,
        }
        if projection.in_progress:
            state_doc["update_percentage"] = rec.progress_pct
        if release_summary:
            state_doc["release_summary"] = release_summary[:255]
        return state_doc

    def _attributes_payload(self, projection: NodeOtaProjection) -> dict[str, Any]:
        rec = projection.record
        return {
            "node_id": rec.node_id,
            "hardware_model": rec.hardware_model,
            "current_fw_version": rec.current_fw_version,
            "current_fw_build_seq": rec.current_fw_build_seq,
            "ota_state": rec.state,
            "progress_pct": rec.progress_pct,
            "error_code": rec.error_code,
            "active_job_id": rec.active_job_id,
            "target_fw_version": (
                projection.cached_release.release.fw_version
                if projection.cached_release is not None
                else rec.target_fw_version
            ),
            "target_fw_build_seq": (
                projection.cached_release.release.fw_build_seq
                if projection.cached_release is not None
                else rec.target_fw_build_seq
            ),
            "eligibility": (
                str(projection.eligibility.decision)
                if projection.eligibility is not None
                else None
            ),
            "ingress_source": rec.last_ingress_source,
            "direct_wifi_required": projection.relay_only,
            "installable": projection.installable,
            "notice": projection.notice,
        }

    def messages(self, projection: NodeOtaProjection) -> tuple[PublishMessage, ...]:
        if not self.enabled:
            return ()
        node_id = projection.record.node_id
        candidates = (
            (self.discovery_topic(node_id), self._discovery_payload(projection)),
            (
                node_ota_ha_state_topic(self.system_id, node_id),
                self._state_payload(projection),
            ),
            (
                node_ota_ha_attributes_topic(self.system_id, node_id),
                self._attributes_payload(projection),
            ),
        )
        out: list[PublishMessage] = []
        for topic, payload in candidates:
            digest = _payload_hash(payload)
            if self._published_hashes.get(topic) == digest:
                continue
            self._published_hashes[topic] = digest
            out.append(PublishMessage(topic=topic, payload=payload, qos=1, retain=True))
        return tuple(out)

    def clear_node_cache(self, node_id: str) -> None:
        self._published_hashes.pop(self.discovery_topic(node_id), None)
        self._published_hashes.pop(node_ota_ha_state_topic(self.system_id, node_id), None)
        self._published_hashes.pop(
            node_ota_ha_attributes_topic(self.system_id, node_id), None
        )

    def retirement_messages(self, node_id: str) -> tuple[PublishMessage, ...]:
        return (
            PublishMessage(
                topic=self.discovery_topic(node_id),
                payload=b"",
                qos=1,
                retain=True,
            ),
            PublishMessage(
                topic=node_ota_ha_state_topic(self.system_id, node_id),
                payload=b"",
                qos=1,
                retain=True,
            ),
            PublishMessage(
                topic=node_ota_ha_attributes_topic(self.system_id, node_id),
                payload=b"",
                qos=1,
                retain=True,
            ),
        )
