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
def test_ota_control_subscription_preserves_retain_flag(client_class):
    import paho.mqtt.client as mqtt

    from greenhouse_manager.runtime.topics import t1_homeassistant_ota_control_topic

    client = client_class.return_value
    client.subscribe.return_value = (mqtt.MQTT_ERR_SUCCESS, 1)
    service = ManagerMqttService(Settings(system_id="dev"))
    service.ota_manager = Mock()
    service._publish_ota_surface = Mock()
    service._publish_node_ota_surface = Mock()
    service._publish_n3l_diagnostics = Mock()
    service._on_connect(client, None, {}, Mock(is_failure=False), None)

    control_topic = t1_homeassistant_ota_control_topic("dev")
    matching = [c for c in client.subscribe.call_args_list if c.args == (control_topic,)]
    assert len(matching) == 1
    options = matching[0].kwargs["options"]
    assert options.QoS == 1
    assert options.retainAsPublished is True
