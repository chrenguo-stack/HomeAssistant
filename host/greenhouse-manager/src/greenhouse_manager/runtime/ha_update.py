from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

from .ha_discovery import _manager_version
from .ingest import PublishMessage
from .t1_ota_manager import (
    JOURNAL_LIMIT_UNAVAILABLE_REASON,
    PRODUCT_COMPONENT_NAMES,
    PRODUCT_INTENT_ACTIONS,
    PRODUCT_INTENT_COMPONENTS,
    PRODUCT_INTENT_REQUEST_SCHEMA,
    ApprovedManifest,
    OtaStatus,
    ProductIntentPanel,
    ProductOtaSnapshot,
    product_component_message,
)
from .topics import (
    t1_homeassistant_ota_attributes_topic,
    t1_homeassistant_ota_control_topic,
    t1_homeassistant_ota_state_topic,
)

_PENDING_MESSAGES = {
    "QUEUED": "已排队",
    "RUNNING": "正在处理",
    "REJECTED": "升级未开始",
    "NEEDS_RECOVERY": "正在恢复",
    "OUTCOME_UNKNOWN": "结果待核对",
}
_JOURNAL_LIMIT_MESSAGE = "升级记录已达上限，本次升级未开始"
_RECEIPT_PENDING_MESSAGE = "正在核对升级结果"
_HA_UPGRADE_NOTICE = (
    "升级前请准备 U 盘。安装期间 Home Assistant 可能暂时打不开，维护期曲线可能有缺口。"
    "请保持供电和 U 盘连接，直到系统确认可以安全拔除。"
    "升级只需点击一次。请等待服务恢复，再打开 T1 设备页的「系统更新状态」查看结果。"
)
_PRODUCT_STATE_LIMIT = 255 - len(" · USB 可安全拔除")
_COMPONENT_UPGRADE_NOTICE = {
    "manager": "监测页面和告警可能暂停",
    "broker": "收数和告警可能暂停",
}

_CAPACITY_STATUS_MESSAGES = {
    "ha_usb_target_space_insufficient": (
        "USB 剩余空间不足。请释放原 U 盘空间，或插入容量更大的 U 盘后重新点击“准备 Home Assistant 升级”。"
    ),
    "ha_usb_predecessor_space_insufficient": (
        "USB 剩余空间不足，当前镜像备份尚未开始。请释放原 U 盘空间，"
        "或插入容量更大的 U 盘后重新点击“准备 Home Assistant 升级”。"
    ),
    "ha_usb_backup_space_insufficient": (
        "USB 剩余空间不足，系统已恢复原版本。请释放 U 盘空间或更换容量更大的 U 盘后重新准备升级。"
    ),
}


def _status_message(error_code: str | None) -> str | None:
    return _CAPACITY_STATUS_MESSAGES.get(error_code)


def _intent_payload(action: str, release_identity: str) -> str:
    return json.dumps(
        {
            "action": action,
            "target_release_id": release_identity,
        },
        ensure_ascii=False,
        separators=(",", ":"),
        sort_keys=True,
    )


@dataclass(frozen=True, slots=True)
class HomeAssistantUpdateSurface:
    system_id: str
    prefix: str = "homeassistant"

    @property
    def update_discovery_topic(self) -> str:
        return f"{self.prefix}/update/n3w_t1_homeassistant/config"

    @property
    def prepare_discovery_topic(self) -> str:
        return f"{self.prefix}/button/n3w_t1_homeassistant_prepare/config"

    @property
    def product_discovery_topic(self) -> str:
        return f"{self.prefix}/sensor/n3w_t1_system_ota/config"

    def _device_info(self, status_url: str | None) -> dict[str, Any]:
        device = {
            "identifiers": [f"gh_{self.system_id}_t1"],
            "name": "N3-W T1",
            "manufacturer": "Greenhouse Monitoring System",
            "model": "N3-W T1 Edge Host",
        }
        if status_url is not None:
            device["configuration_url"] = status_url
        return device

    @staticmethod
    def _origin() -> dict[str, str]:
        return {
            "name": "greenhouse-manager",
            "sw_version": _manager_version(),
        }

    def _update_discovery(
        self,
        *,
        manifest: ApprovedManifest | None,
        status: OtaStatus,
        status_url: str | None,
    ) -> dict[str, Any]:
        payload: dict[str, Any] = {
            "name": "Home Assistant",
            "unique_id": f"n3w_{self.system_id}_t1_homeassistant_update",
            "device": self._device_info(status_url),
            "origin": self._origin(),
            "state_topic": t1_homeassistant_ota_state_topic(self.system_id),
            "json_attributes_topic": t1_homeassistant_ota_attributes_topic(
                self.system_id
            ),
            "qos": 1,
            "retain": False,
        }
        if manifest is not None and status.ready_to_install and status.update_available:
            payload["command_topic"] = t1_homeassistant_ota_control_topic(
                self.system_id
            )
            payload["payload_install"] = _intent_payload(
                "INSTALL",
                manifest.release_identity,
            )
        return payload

    def _prepare_discovery(
        self,
        *,
        manifest: ApprovedManifest,
        status_url: str | None,
    ) -> dict[str, Any]:
        return {
            "name": "准备 Home Assistant 升级",
            "unique_id": f"n3w_{self.system_id}_t1_homeassistant_prepare",
            "device": self._device_info(status_url),
            "origin": self._origin(),
            "entity_category": "config",
            "command_topic": t1_homeassistant_ota_control_topic(self.system_id),
            "payload_press": _intent_payload(
                "PREPARE",
                manifest.release_identity,
            ),
            "qos": 1,
            "retain": False,
        }

    def _product_discovery(self, status_url: str | None) -> dict[str, Any]:
        topic = t1_homeassistant_ota_attributes_topic(self.system_id)
        return {
            "name": "系统更新状态",
            "unique_id": f"n3w_{self.system_id}_t1_system_ota",
            "device": self._device_info(status_url),
            "origin": self._origin(),
            "state_topic": topic,
            "value_template": (
                "{% set status = value_json.product_ota_status %}"
                "{% set panel = value_json.product_ota_intents | default({}, true) %}"
                "{% set age = as_timestamp(now()) - as_timestamp(panel.observed_at | default(none), 0) %}"
                "{% set status_age = as_timestamp(now())"
                " - as_timestamp(status.observed_at | default(none), 0) %}"
                "{% set message = value_json.product_ota_message | default(none) %}"
                "{% set available = panel.offers | default({}, true) | dictsort"
                " | selectattr('1.next_action', 'eq', 'UPGRADE') | list %}"
                "{% set eject = status and not status.active_component"
                " and message and message[:15] == 'Home Assistant '"
                " and panel.usb_eject_state == 'SAFE_TO_REMOVE' and 0 <= age <= 30 %}"
                "{% set pending = value_json.receipt_pending_at | default(none) %}"
                "{% if pending and 0 <= as_timestamp(now()) - as_timestamp(pending, 0) < 30 %}{{ message }}"
                "{% elif not status or not status.transaction_state_available"
                " or not 0 <= status_age <= 30 %}状态不可用"
                "{% elif eject %}{{ message ~ ' · USB 可安全拔除' }}"
                "{% elif message %}{{ message }}"
                "{% elif value_json.update_available or (available and 0 <= age <= 30) %}有可用更新"
                "{% elif 0 <= age <= 30 %}暂无可安装的更新"
                "{% else %}当前没有更新任务{% endif %}"
            ),
            "json_attributes_topic": topic,
            "expire_after": 30,
            "json_attributes_template": (
                "{{ dict(value_json.product_ota_status or {},"
                " product_ota_intents=(value_json.product_ota_intents | default(none))) | tojson }}"
            ),
            "qos": 1,
        }

    @staticmethod
    def _state_payload(status: OtaStatus, status_url: str | None) -> dict[str, Any]:
        summary = _HA_UPGRADE_NOTICE if status.update_available else ""
        if summary and status_url is not None:
            summary += f"\n\n[查看独立更新状态]({status_url})"
        return {
            "installed_version": status.installed_version,
            "latest_version": status.latest_approved_version,
            "title": "Home Assistant",
            "in_progress": status.in_progress,
            "update_percentage": status.progress_percent_or_null,
            "release_summary": summary,
        }

    @staticmethod
    def _attributes_payload(status: OtaStatus, product_status: ProductOtaSnapshot | None) -> dict[str, Any]:
        return {
            "installed_version": status.installed_version,
            "latest_approved_version": status.latest_approved_version,
            "update_available": status.update_available,
            "ota_phase": status.ota_phase,
            "progress_percent_or_null": status.progress_percent_or_null,
            "ready_to_install": status.ready_to_install,
            "in_progress": status.in_progress,
            "error_code_or_null": status.error_code_or_null,
            "status_message_or_null": _status_message(status.error_code_or_null),
            "product_ota_status": None if product_status is None else {
                **product_status.status,
                "observed_at": product_status.observed_at.isoformat(timespec="seconds"),
            },
        }

    def _product_actions(
        self, panel: ProductIntentPanel | None, status_url: str | None,
    ) -> list[PublishMessage]:
        messages = []
        for component in PRODUCT_INTENT_COMPONENTS:
            offer = panel["offers"].get(component) if panel else None
            label = PRODUCT_COMPONENT_NAMES[component]
            for action in PRODUCT_INTENT_ACTIONS:
                key = f"n3w_t1_{component}_{action.lower()}"
                payload: dict[str, Any] | bytes = b""
                if action == "UPGRADE" and offer is not None and offer["next_action"] == action:
                    target = offer["target_tag"]
                    notice = _COMPONENT_UPGRADE_NOTICE[component]
                    payload = {
                        "name": (
                            f"升级 {label} {target}（{notice}。请保持供电，"
                            "服务恢复后查看「系统更新状态」）"
                        ),
                        "unique_id": f"n3w_{self.system_id}_t1_{component}_{action.lower()}",
                        "device": self._device_info(status_url),
                        "origin": self._origin(),
                        "command_topic": t1_homeassistant_ota_control_topic(self.system_id),
                        "payload_press": json.dumps({
                            "schema": PRODUCT_INTENT_REQUEST_SCHEMA,
                            "component": component, "offer_id": offer["offer_id"], "action": action,
                        }, separators=(",", ":")),
                        "qos": 1,
                        "retain": False,
                    }
                messages.append(PublishMessage(f"{self.prefix}/button/{key}/config", payload, 1, True))
        return messages

    @staticmethod
    def _focus_component(
        snapshot: ProductOtaSnapshot, panel: ProductIntentPanel | None,
    ) -> str | None:
        status = snapshot.status
        active = status["active_component"]
        if active is not None:
            return active

        components = status["components"]
        latest = status.get("latest_component")
        offers = panel["offers"] if panel else {}

        in_flight = [
            component
            for component in PRODUCT_COMPONENT_NAMES
            if (offer := offers.get(component)) is not None
            and offer["last_result"] in {"QUEUED", "RUNNING", "NEEDS_RECOVERY", "OUTCOME_UNKNOWN"}
        ]
        if len(in_flight) == 1:
            return in_flight[0]
        if len(in_flight) > 1:
            return None

        recorded = [
            component
            for component in PRODUCT_COMPONENT_NAMES
            if (offer := offers.get(component)) is not None and offer["last_result"] is not None
        ]
        if len(recorded) == 1:
            return recorded[0]
        if len(recorded) > 1 and latest in recorded:
            return latest

        if latest in PRODUCT_COMPONENT_NAMES:
            if product_component_message(components[latest], active=False):
                return latest
            return None

        with_message = [
            component
            for component in PRODUCT_COMPONENT_NAMES
            if product_component_message(components[component], active=False)
        ]
        return with_message[0] if len(with_message) == 1 else None

    @classmethod
    def _product_message(
        cls,
        snapshot: ProductOtaSnapshot | None,
        panel: ProductIntentPanel | None,
        *,
        receipt_pending_component: str | None = None,
    ) -> str | None:
        if receipt_pending_component in PRODUCT_COMPONENT_NAMES and not (
            snapshot and snapshot.status["transaction_state_available"]
            and snapshot.status["active_component"]
        ):
            return f"{PRODUCT_COMPONENT_NAMES[receipt_pending_component]} {_RECEIPT_PENDING_MESSAGE}"

        if snapshot is None or not snapshot.status["transaction_state_available"]:
            return None

        if snapshot.status["active_component"] is None and panel is not None:
            in_flight = any(
                offer["last_result"] in {"QUEUED", "RUNNING", "NEEDS_RECOVERY", "OUTCOME_UNKNOWN"}
                for offer in panel["offers"].values()
            )
            if not in_flight:
                capped = [
                    component
                    for component in PRODUCT_INTENT_COMPONENTS
                    if (offer := panel["offers"].get(component)) is not None
                    and offer["next_action"] is None
                    and offer["last_result"] is None
                    and offer.get("unavailable_reason") == JOURNAL_LIMIT_UNAVAILABLE_REASON
                ]
                if len(capped) == 1:
                    return f"{PRODUCT_COMPONENT_NAMES[capped[0]]} {_JOURNAL_LIMIT_MESSAGE}"
                if len(capped) > 1:
                    return _JOURNAL_LIMIT_MESSAGE

        focus = cls._focus_component(snapshot, panel)
        if focus is None:
            return None

        components = snapshot.status["components"]
        name = PRODUCT_COMPONENT_NAMES[focus]
        record = components[focus]
        if snapshot.status["active_component"] == focus:
            message = product_component_message(record, active=True)
            return f"{name} {message}" if message else None

        offer = panel["offers"].get(focus) if panel else None
        pending = _PENDING_MESSAGES.get(offer["last_result"]) if offer and offer["last_result"] else None
        message = pending or product_component_message(record, active=False)
        if not message:
            return None
        result = f"{name} {message}"
        tag = record.get("running_image_tag")
        if pending is None and record.get("running") is True and tag:
            detailed = f"{result}（当前运行 {tag}）"
            if len(detailed) <= _PRODUCT_STATE_LIMIT:
                return detailed
        return result

    def messages(
        self,
        *,
        manifest: ApprovedManifest | None,
        status: OtaStatus,
        product_status: ProductOtaSnapshot | None = None,
        product_intents: ProductIntentPanel | None = None,
        status_url: str | None = None,
        receipt_pending_component: str | None = None,
    ) -> tuple[PublishMessage, ...]:
        messages: list[PublishMessage] = [
            PublishMessage(
                topic=self.update_discovery_topic,
                payload=self._update_discovery(
                    manifest=manifest,
                    status=status,
                    status_url=status_url,
                ),
                qos=1,
                retain=True,
            ),
            PublishMessage(
                topic=self.product_discovery_topic,
                payload=self._product_discovery(status_url),
                qos=1,
                retain=True,
            ),
        ]

        prepare_visible = (
            manifest is not None
            and status.update_available
            and not status.ready_to_install
            and not status.in_progress
        )
        if prepare_visible:
            assert manifest is not None
            messages.append(
                PublishMessage(
                    topic=self.prepare_discovery_topic,
                    payload=self._prepare_discovery(manifest=manifest, status_url=status_url),
                    qos=1,
                    retain=True,
                )
            )
        else:
            messages.append(
                PublishMessage(
                    topic=self.prepare_discovery_topic,
                    payload=b"",
                    qos=1,
                    retain=True,
                )
            )

        messages.extend(self._product_actions(product_intents, status_url))
        attributes = self._attributes_payload(status, product_status)
        product_message = self._product_message(
            product_status,
            product_intents,
            receipt_pending_component=receipt_pending_component,
        )
        if product_message is not None:
            attributes["product_ota_message"] = product_message
            if receipt_pending_component and product_message.endswith(_RECEIPT_PENDING_MESSAGE):
                attributes["receipt_pending_at"] = datetime.now(UTC).isoformat(timespec="seconds")
        if product_intents is not None:
            attributes["product_ota_intents"] = {
                **product_intents, "observed_at": datetime.now(UTC).isoformat(timespec="seconds"),
            }
        messages.extend(
            (
                PublishMessage(
                    topic=t1_homeassistant_ota_state_topic(self.system_id),
                    payload=self._state_payload(status, status_url),
                    qos=1,
                    retain=True,
                ),
                PublishMessage(
                    topic=t1_homeassistant_ota_attributes_topic(self.system_id),
                    payload=attributes,
                    qos=1,
                    retain=True,
                ),
            )
        )
        return tuple(messages)
