from __future__ import annotations

import json
import time
from datetime import UTC, datetime
from pathlib import Path
from unittest.mock import Mock, patch

from greenhouse_manager.runtime.config import Settings
from greenhouse_manager.runtime.mqtt_service import ManagerMqttService
from greenhouse_manager.runtime.t1_ota_manager import (
    OtaControlError,
    OtaRuntimeSnapshot,
    T1OtaManager,
)


def approved_manifest() -> dict:
    target_path = (
        Path(__file__).resolve().parents[4]
        / "infra/n3w-t1/upgrades/homeassistant-2026.10.4.json"
    )
    return {
        "schema": "gh.n3w-t1-ota-approved-manifest/1",
        "approval_status": "APPROVED",
        "signature_status": "VERIFIED",
        "validity_status": "VALID",
        "verification_status": "PASS",
        "version": "2026.10.4",
        "release_identity": "homeassistant-2026.10.4",
        "target_archive_size_bytes": 835309535,
        "target": json.loads(target_path.read_text(encoding="utf-8")),
    }


class Provider:
    def get_approved_homeassistant_manifest(self):
        return approved_manifest()


class Runtime:
    def __init__(self) -> None:
        self.phase = "DISCOVERED"

    def get_homeassistant_ota_runtime_state(self) -> OtaRuntimeSnapshot:
        return OtaRuntimeSnapshot(phase=self.phase)


class Sink:
    def __init__(self) -> None:
        self.intents = []

    def submit_homeassistant_ota_intent(self, intent) -> None:
        self.intents.append(intent)


def mqtt_message(
    payload: dict,
    *,
    retain: bool = False,
    qos: int = 1,
) -> Mock:
    message = Mock()
    message.topic = "gh/v1/system-001/control/t1/homeassistant/ota"
    message.payload = json.dumps(payload).encode()
    message.retain = retain
    message.qos = qos
    return message


@patch("greenhouse_manager.runtime.mqtt_service.mqtt.Client")
def test_ota_control_plane_reuses_existing_manager_mqtt_client(client_class) -> None:
    client = client_class.return_value
    client.subscribe.return_value = (0, 1)
    client.publish.return_value = Mock(rc=0)
    runtime = Runtime()
    sink = Sink()
    ota = T1OtaManager(
        installed_version="2026.10.0",
        manifest_provider=Provider(),
        intent_sink=sink,
        runtime_state_provider=runtime,
    )
    service = ManagerMqttService(
        Settings(system_id="system-001"),
        ota_manager=ota,
    )

    assert client_class.call_count == 1

    service._on_connect(
        client,
        None,
        Mock(),
        Mock(is_failure=False),
        None,
    )

    subscriptions = [call.args[0] for call in client.subscribe.call_args_list]
    assert "gh/v1/system-001/ingress/node/+/telemetry" in subscriptions
    assert "gh/v1/system-001/state/+/telemetry" in subscriptions
    assert "gh/v1/system-001/control/t1/homeassistant/ota" in subscriptions
    assert "gh/v1/system-001/control/t1/homeassistant/#" not in subscriptions

    published_topics = [call.args[0] for call in client.publish.call_args_list]
    assert "homeassistant/update/n3w_t1_homeassistant/config" in published_topics
    assert "homeassistant/button/n3w_t1_homeassistant_prepare/config" in published_topics
    assert "gh/v1/system-001/state/t1/homeassistant/ota" in published_topics


@patch("greenhouse_manager.runtime.mqtt_service.mqtt.Client")
def test_product_status_updates_ha_attributes_and_clears_unavailable_snapshot(client_class):
    client = client_class.return_value
    client.publish.return_value = Mock(rc=0)
    runtime = Runtime()
    runtime.phase = "READY_TO_INSTALL"
    sink = Sink()
    snapshot = {
        "schema": "gh.n3w-t1-ota-status/4",
        "transaction_state_available": True,
        "active_component": "broker",
        "components": {
            "manager": {
                "transaction_status": "COMMITTED", "phase": "COMMITTED", "running": False,
                "recovery_required": False, "media_state": "NOT_APPLICABLE", "running_image_tag": None,
                "archive_state_available": True,
                "bound_media_presence": "NOT_APPLICABLE",
                "bound_media_mounts": "NOT_APPLICABLE",
                "archived_terminal": {"transaction_status": "ROLLED_BACK", "phase": "ROLLBACK_COMPLETE"},
            },
            "homeassistant": {
                "transaction_status": "ROLLED_BACK", "phase": "U13B_ROLLED_BACK", "running": True,
                "recovery_required": False, "media_state": "EJECT_NOT_VERIFIED",
                "running_image_tag": "2026.10.0-0c73235a",
                "archive_state_available": False, "archived_terminal": None,
                "bound_media_presence": "OBSERVED",
                "bound_media_mounts": "MOUNT_SEEN",
            },
            "broker": {
                "transaction_status": "RECOVERING", "phase": "B9_ROLLING_BACK", "running": True,
                "recovery_required": True, "media_state": "NOT_APPLICABLE",
                "running_image_tag": "2.1.2-3184566d",
                "archive_state_available": True,
                "bound_media_presence": "NOT_APPLICABLE",
                "bound_media_mounts": "NOT_APPLICABLE",
                "archived_terminal": {
                    "transaction_status": "PREPARE_REJECTED", "phase": "B2R_PREPARE_REJECTED",
                },
            },
        },
    }
    provider = Mock()
    provider.get_product_ota_status.side_effect = [snapshot, OtaControlError("ota_ipc_unavailable")]
    ota = T1OtaManager(
        installed_version="2026.10.0", manifest_provider=Provider(), intent_sink=sink,
        runtime_state_provider=runtime, product_status_provider=provider,
    )
    service = ManagerMqttService(Settings(system_id="system-001"), ota_manager=ota)

    def published_ota():
        client.publish.reset_mock()
        service._publish_ota_surface()
        return {
            call.args[0]: json.loads(call.kwargs["payload"])
            for call in client.publish.call_args_list if call.kwargs["payload"]
        }

    attributes = "gh/v1/system-001/state/t1/homeassistant/ota/attributes"
    state = "gh/v1/system-001/state/t1/homeassistant/ota"
    discovery = "homeassistant/update/n3w_t1_homeassistant/config"
    first = published_ota()
    projected = first[attributes].pop("product_ota_status")
    assert datetime.fromisoformat(projected.pop("observed_at")).tzinfo == UTC
    assert projected == snapshot
    assert first[attributes].pop("product_ota_message") == "Broker 正在恢复"
    assert first[attributes]["ota_phase"] == "READY_TO_INSTALL"

    second = published_ota()
    assert second[attributes].pop("product_ota_status") is None
    assert second[attributes] == first[attributes]
    assert second[state] == first[state]
    assert second[discovery] == first[discovery]
    assert sink.intents == []


@patch("greenhouse_manager.runtime.mqtt_service.mqtt.Client")
def test_mqtt_prepare_install_status_preserve_two_step_contract(client_class) -> None:
    client = client_class.return_value
    client.publish.return_value = Mock(rc=0)
    runtime = Runtime()
    sink = Sink()
    ota = T1OtaManager(
        installed_version="2026.10.0",
        manifest_provider=Provider(),
        intent_sink=sink,
        runtime_state_provider=runtime,
    )
    service = ManagerMqttService(
        Settings(system_id="system-001"),
        ota_manager=ota,
    )

    base = {"target_release_id": "homeassistant-2026.10.4"}
    service._on_message(
        client,
        None,
        mqtt_message({**base, "action": "PREPARE"}),
    )
    assert [intent.action for intent in sink.intents] == ["PREPARE"]

    service._on_message(
        client,
        None,
        mqtt_message({**base, "action": "INSTALL"}),
    )
    assert [intent.action for intent in sink.intents] == ["PREPARE"]

    service._on_message(
        client,
        None,
        mqtt_message({**base, "action": "STATUS"}),
    )
    assert [intent.action for intent in sink.intents] == ["PREPARE"]

    runtime.phase = "READY_TO_INSTALL"
    service._on_message(
        client,
        None,
        mqtt_message({**base, "action": "INSTALL"}),
    )
    assert [intent.action for intent in sink.intents] == ["PREPARE", "INSTALL"]


@patch("greenhouse_manager.runtime.mqtt_service.mqtt.Client")
def test_mqtt_control_rejects_privileged_field_injection(client_class) -> None:
    client = client_class.return_value
    client.publish.return_value = Mock(rc=0)
    sink = Sink()
    ota = T1OtaManager(
        installed_version="2026.10.0",
        manifest_provider=Provider(),
        intent_sink=sink,
    )
    service = ManagerMqttService(
        Settings(system_id="system-001"),
        ota_manager=ota,
    )

    service._on_message(
        client,
        None,
        mqtt_message(
            {
                "action": "PREPARE",
                "target_release_id": "homeassistant-2026.10.4",
                "shell": "docker rm -f homeassistant",
            }
        ),
    )
    assert sink.intents == []


@patch("greenhouse_manager.runtime.mqtt_service.mqtt.Client")
def test_mqtt_control_rejects_retained_or_wrong_qos_command(client_class) -> None:
    client = client_class.return_value
    client.publish.return_value = Mock(rc=0)
    sink = Sink()
    ota = T1OtaManager(
        installed_version="2026.10.0",
        manifest_provider=Provider(),
        intent_sink=sink,
    )
    service = ManagerMqttService(
        Settings(system_id="system-001"),
        ota_manager=ota,
    )
    command = {
        "action": "PREPARE",
        "target_release_id": "homeassistant-2026.10.4",
    }

    service._on_message(
        client,
        None,
        mqtt_message(command, retain=True),
    )
    service._on_message(
        client,
        None,
        mqtt_message(command, qos=0),
    )

    assert sink.intents == []


@patch("greenhouse_manager.runtime.mqtt_service.mqtt.Client")
def test_ota_monitoring_self_test_uses_manager_client_once(client_class, monkeypatch, tmp_path) -> None:
    path = tmp_path / "request.json"
    monkeypatch.setattr("greenhouse_manager.runtime.mqtt_service._OTA_SELF_TEST_REQUEST", path)
    client = client_class.return_value
    client.is_connected.return_value = True
    client.publish.return_value = Mock(rc=0)
    service = ManagerMqttService(Settings(system_id="system-001"), ota_manager=Mock())

    def write(requested_ns, *, private=True):
        path.write_text(json.dumps({"challenge": "a" * 32, "requested_ns": requested_ns}))
        path.chmod(0o600 if private else 0o644)

    write(time.monotonic_ns(), private=False)
    service._publish_ota_monitoring_self_test()
    write(time.monotonic_ns() - 13_000_000_000)
    service._publish_ota_monitoring_self_test()
    assert not client.publish.called

    write(time.monotonic_ns())
    service._publish_ota_monitoring_self_test()
    service._publish_ota_monitoring_self_test()
    client.publish.assert_called_once_with(
        "gh/v1/system-001/state/ota-monitoring/self-test",
        payload=b'{"challenge":"aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa","schema":"gh.ota-monitoring-self-test/1"}',
        qos=0,
        retain=False,
    )
    assert not path.exists()
    assert list(tmp_path.iterdir()) == []
