from __future__ import annotations

from unittest.mock import Mock, patch

from greenhouse_manager.runtime.config import Settings
from greenhouse_manager.runtime.mqtt_service import ManagerMqttService


@patch("greenhouse_manager.runtime.mqtt_service.mqtt.Client")
def test_configures_bounded_mqtt_reconnect_backoff(client_class: object) -> None:
    client = client_class.return_value
    ManagerMqttService(Settings(system_id="dev"))

    client.reconnect_delay_set.assert_called_once_with(min_delay=1, max_delay=15)


@patch("greenhouse_manager.runtime.mqtt_service.mqtt.Client")
def test_pairing_intake_remains_disabled_by_default(client_class: object) -> None:
    service = ManagerMqttService(Settings(system_id="dev"))

    assert service.pairing_processor is None
    assert service.registration_registry is None


@patch("greenhouse_manager.runtime.mqtt_service.mqtt.Client")
def test_subscribes_to_pairing_hello_only_when_enabled(
    client_class: object, tmp_path: object
) -> None:
    client = client_class.return_value
    client.subscribe.return_value = (0, 1)
    service = ManagerMqttService(
        Settings(
            system_id="dev",
            pairing_intake_enabled=True,
            pairing_db_path=f"{tmp_path}/registration.sqlite3",
        )
    )
    reason_code = Mock(is_failure=False)

    service._on_connect(client, None, Mock(), reason_code, None)

    topics = [call.args[0] for call in client.subscribe.call_args_list]
    assert "gh/bootstrap/v1/node/+/hello" in topics
    assert "gh/bootstrap/v1/node/+/challenge" not in topics
    assert "gh/v1/dev/ingress/gateway/+/+/frame" not in topics
    assert service.registration_registry is not None
    service.registration_registry.close()


@patch("greenhouse_manager.runtime.mqtt_service.mqtt.Client")
def test_pending_factory_withdraws_controls_and_never_queues(client_class, tmp_path, monkeypatch):
    from greenhouse_manager.runtime import mqtt_service
    from greenhouse_manager.runtime.service_identity_plan import T1_DISCOVERY
    from greenhouse_manager.runtime.topics import t1_homeassistant_ota_control_topic

    marker = tmp_path / "factory-pending"
    monkeypatch.setattr(mqtt_service, "_FACTORY_PENDING", marker)
    marker.touch()
    service = ManagerMqttService(Settings(system_id="dev"))
    service.ota_manager = Mock()
    service.ha_update = Mock()
    service._publish = Mock(return_value=True)
    service._publish_ota_surface()
    service._publish_ota_surface()
    assert [c.args[0].topic for c in service._publish.call_args_list] == list(T1_DISCOVERY)
    assert all(c.args[0].retain and c.args[0].payload == b"" for c in service._publish.call_args_list)
    message = Mock(topic=t1_homeassistant_ota_control_topic("dev"), qos=1, retain=False)
    assert service._on_ota_message(message)
    service.ota_manager.handle_control.assert_not_called()
    marker.unlink()
    service.ha_update.messages.return_value = []
    service._publish_ota_surface()
    service.ota_manager.project.assert_called_once()
