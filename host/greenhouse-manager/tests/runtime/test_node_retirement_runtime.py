from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path
from unittest.mock import Mock, patch

import pytest

from greenhouse_manager.runtime.config import Settings
from greenhouse_manager.runtime.mqtt_service import ManagerMqttService
from greenhouse_manager.runtime.registration import (
    NodeIdLeaseState,
    RegistrationRegistry,
    RetirementState,
)

HARDWARE_ID = "ghw-c6-98a316a9f2f8"
PAIRING_ID = "c83aeb0d-8f48-4a39-a34b-ea584a588475"
NODE_ID = "gh-n1-a9f2f8"
LOGICAL_LOCATION_ID = "greenhouse-bed-01"
NOW = datetime(2026, 7, 26, 8, 0, tzinfo=UTC)


def hello() -> dict[str, object]:
    return {
        "schema": "gh.pair.hello/1",
        "pairing_id": PAIRING_ID,
        "pairing_epoch": 1,
        "hardware_id": HARDWARE_ID,
        "model": "greenhouse-wifi-c6",
        "fw_version": "F1.0-RC2-N2.0",
        "node_nonce": "MDEyMzQ1Njc4OWFiY2RlZjAxMjM0NTY3ODlhYmNkZWY",
        "capabilities": ["mqtt-runtime-credentials"],
        "sent_at_ms": 1,
    }


def telemetry() -> dict[str, object]:
    return {
        "schema": "gh.telemetry/1",
        "node_id": NODE_ID,
        "boot_id": "boot_01J2A6Q9T8W4",
        "seq": 1,
        "uptime_ms": 1000,
        "sampled_at": "2026-07-26T08:00:00Z",
        "cap_hash": "sha256:3e19f73d5c27a84b",
        "fw_version": "F1.0-RC2-N2.0",
        "measurements": {"air_temperature_c": 25.0},
        "quality": {"air_temperature_c": "ok"},
        "power": {
            "source": "main",
            "battery_v": None,
            "battery_pct": None,
            "low": False,
        },
    }


def retired_database(tmp_path: Path) -> tuple[Path, int]:
    database = tmp_path / "registration.sqlite3"
    with RegistrationRegistry(database) as registry:
        registry.observe_hello(hello(), now=NOW)
        registry.approve(
            HARDWARE_ID,
            PAIRING_ID,
            node_id=NODE_ID,
            logical_location_id=LOGICAL_LOCATION_ID,
            now=NOW,
        )
        job = registry.retire(HARDWARE_ID, system_id="greenhouse", now=NOW)
    return database, job.retirement_id


@patch("greenhouse_manager.runtime.mqtt_service.mqtt.Client")
def test_manager_retries_durable_cleanup_after_credential_revocation(
    client_class: object,
    tmp_path: Path,
) -> None:
    database, retirement_id = retired_database(tmp_path)
    service = ManagerMqttService(
        Settings(
            system_id="greenhouse",
            pairing_intake_enabled=False,
            pairing_db_path=str(database),
        )
    )
    assert service.registration_registry is not None
    client = client_class.return_value
    publish_info = Mock(rc=0)
    publish_info.is_published.return_value = True
    client.publish.return_value = publish_info

    service._process_retirement_jobs()
    client.publish.assert_not_called()

    service.registration_registry.mark_credentials_revoked(
        retirement_id,
        evidence="test_revocation",
        now=NOW,
    )
    service._process_retirement_jobs()

    topics = [call.args[0] for call in client.publish.call_args_list]
    assert topics == [
        f"homeassistant/device/{NODE_ID}/config",
        f"homeassistant/binary_sensor/{NODE_ID}_connectivity/config",
        f"gh/v1/greenhouse/state/{NODE_ID}/telemetry",
        f"gh/v1/greenhouse/state/{NODE_ID}/availability",
        f"gh/v1/greenhouse/state/{NODE_ID}/diagnostic",
    ]
    assert all(call.kwargs["payload"] == b"" for call in client.publish.call_args_list)
    assert all(call.kwargs["retain"] is True for call in client.publish.call_args_list)

    completed = service.registration_registry.get_retirement_job(retirement_id)
    assert completed.state is RetirementState.COMPLETED
    assert service.registration_registry.node_id_lease_state(NODE_ID) is NodeIdLeaseState.RETIRED
    assert service.processor.stale_messages(now=NOW) == ()
    service.registration_registry.close()


@patch("greenhouse_manager.runtime.mqtt_service.mqtt.Client")
def test_retained_canonical_state_cannot_resurrect_retired_node(
    client_class: object,
    tmp_path: Path,
) -> None:
    database, _retirement_id = retired_database(tmp_path)
    service = ManagerMqttService(Settings(system_id="greenhouse", pairing_db_path=str(database)))
    canonical = telemetry()
    canonical["received_at"] = "2026-07-26T08:00:00.000Z"
    message = Mock(
        topic=f"gh/v1/greenhouse/state/{NODE_ID}/telemetry",
        payload=json.dumps(canonical).encode("utf-8"),
    )

    service._on_message(client_class.return_value, None, message)

    client_class.return_value.publish.assert_not_called()
    assert service.processor.stale_messages(now=NOW) == ()
    service.registration_registry.close()


@patch("greenhouse_manager.runtime.mqtt_service.mqtt.Client")
def test_kf192_inflight_accepted_callback_cannot_republish_after_retirement(
    client_class: object,
    tmp_path: Path,
) -> None:
    import threading

    from greenhouse_manager.runtime.mqtt_service import PublishMessage
    from greenhouse_manager.runtime.n3w_multi_ingress_router import MultiIngressResult
    from greenhouse_manager.runtime.n3w_simplified_isolated_mqtt_service import (
        N3wSimplifiedIsolatedMqttService,
    )

    database, retirement_id = retired_database(tmp_path)
    service = object.__new__(N3wSimplifiedIsolatedMqttService)
    service.settings = Settings(system_id="greenhouse", pairing_db_path=str(database))
    service._lifecycle_lock = threading.RLock()
    service._node_publish_locks = {}
    service.registration_registry = RegistrationRegistry(database)
    service.registration_registry.mark_credentials_revoked(
        retirement_id,
        evidence="test_revocation",
        now=NOW,
    )
    service.discovery = Mock()
    service.discovery.retirement_messages.return_value = (
        PublishMessage(f"homeassistant/device/{NODE_ID}/config", b"", qos=1, retain=True),
        PublishMessage(f"homeassistant/binary_sensor/{NODE_ID}_connectivity/config", b"", qos=1, retain=True),
    )
    service.discovery.messages_for_telemetry.return_value = (
        PublishMessage(f"homeassistant/device/{NODE_ID}/config", b'{"name":"ghost"}', qos=1, retain=True),
    )
    service.ha_node_ota = None
    service.node_ota_manager = None
    service.ha_n3l = None
    service.n3l_ingress = None
    service.processor = Mock()
    service.processor.retirement_messages.return_value = (
        PublishMessage(f"gh/v1/greenhouse/state/{NODE_ID}/telemetry", b"", qos=1, retain=True),
    )

    retained: dict[str, bytes] = {
        f"homeassistant/device/{NODE_ID}/config": b'{"name":"old"}',
    }
    first_tombstone_sent = threading.Event()
    release_cleanup = threading.Event()

    def fake_publish(message: PublishMessage, *, wait_for_ack: bool = False) -> bool:
        if message.payload == b"" and not first_tombstone_sent.is_set():
            first_tombstone_sent.set()
            assert release_cleanup.wait(timeout=3)
        if message.retain:
            if message.payload == b"":
                retained.pop(message.topic, None)
            else:
                retained[message.topic] = (
                    message.payload if isinstance(message.payload, bytes) else b"nonempty"
                )
        return True

    service._publish = fake_publish
    cleanup_thread = threading.Thread(target=service._process_retirement_jobs)
    cleanup_thread.start()
    assert first_tombstone_sent.wait(timeout=3)

    stale_result = MultiIngressResult(
        status="accepted",
        source="direct",
        node_id=NODE_ID,
        gateway_id=None,
        dedup_key="boot_0000000000000001:1",
        code=None,
        detail=None,
        messages=(
            PublishMessage(
                f"gh/v1/greenhouse/state/{NODE_ID}/telemetry",
                telemetry(),
                qos=1,
                retain=True,
            ),
        ),
    )
    callback_done = threading.Event()

    def run_callback() -> None:
        service._handle_simplified_result(stale_result)
        callback_done.set()

    cb_thread = threading.Thread(target=run_callback)
    cb_thread.start()
    try:
        # V3.1 KF-192: Callback MUST NOT stall behind retirement's ACK wait
        # (on a real MQTT client this callback runs on Paho's network thread
        # which delivers the PUBACK that retirement is waiting on).
        assert callback_done.wait(timeout=1.0)
    finally:
        release_cleanup.set()
        cleanup_thread.join(timeout=3)
        cb_thread.join(timeout=3)
    assert callback_done.is_set()
    assert retained == {}
    assert (
        service.registration_registry.get_retirement_job(retirement_id).state
        is RetirementState.COMPLETED
    )
    service.discovery.messages_for_telemetry.assert_not_called()
    service.registration_registry.close()


@patch("greenhouse_manager.runtime.mqtt_service.mqtt.Client")
def test_kf192_canonical_restore_overlap_re_sweeps_to_zero_retained(
    client_class: object,
    tmp_path: Path,
) -> None:
    import threading

    from greenhouse_manager.runtime import mqtt_service as mqtt_service_mod

    database = tmp_path / "registration.sqlite3"
    with RegistrationRegistry(database) as reg:
        reg.observe_hello(hello(), now=NOW)
        reg.approve(
            HARDWARE_ID,
            PAIRING_ID,
            node_id=NODE_ID,
            logical_location_id=LOGICAL_LOCATION_ID,
            now=NOW,
        )

    service = ManagerMqttService(
        Settings(system_id="greenhouse", pairing_db_path=str(database))
    )
    assert service.registration_registry is not None

    retained: dict[str, bytes] = {}
    publish_order: list[tuple[str, bool, bool]] = []
    discovery_paused = threading.Event()
    resume_discovery = threading.Event()
    stale_discovery_sent = threading.Event()

    def fake_client_publish(
        topic: str,
        *,
        payload: bytes,
        qos: int,
        retain: bool,
    ) -> Mock:
        info = Mock(rc=0)
        info.is_published.return_value = True
        if topic.startswith("homeassistant/device/") and payload:
            discovery_paused.set()
            assert resume_discovery.wait(timeout=4)
            publish_order.append((topic, bool(payload), retain))
            if retain:
                retained[topic] = payload
            stale_discovery_sent.set()
            return info
        publish_order.append((topic, bool(payload), retain))
        if retain:
            if payload:
                retained[topic] = payload
            else:
                retained.pop(topic, None)
        return info

    service.client.publish.side_effect = fake_client_publish

    canonical = telemetry()
    canonical["received_at"] = "2026-07-26T08:00:00.000Z"
    retained_msg = Mock(
        topic=f"gh/v1/greenhouse/state/{NODE_ID}/telemetry",
        payload=json.dumps(canonical).encode("utf-8"),
        retain=True,
    )
    retained[retained_msg.topic] = retained_msg.payload

    orig_acquire_timeout = mqtt_service_mod._RETIREMENT_GATE_ACQUIRE_TIMEOUT_S
    mqtt_service_mod._RETIREMENT_GATE_ACQUIRE_TIMEOUT_S = 0.05
    restore_thread = threading.Thread(
        target=service._on_message,
        args=(service.client, None, retained_msg),
    )
    restore_thread.start()
    try:
        assert discovery_paused.wait(timeout=4)
        with RegistrationRegistry(database) as operator:
            job = operator.retire(HARDWARE_ID, system_id="greenhouse", now=NOW)
            operator.mark_credentials_revoked(
                job.retirement_id, evidence="overlap_test", now=NOW
            )
        # While the pre-retirement publish holds gate.lock, retirement MUST NOT
        # emit any empty retain=True cleanup tombstone; job stays pending.
        service._process_retirement_jobs()
        assert (
            service.registration_registry.get_retirement_job(job.retirement_id).state
            is RetirementState.PENDING
        )
        assert not any(
            (not has_payload) and is_retain
            for _topic, has_payload, is_retain in publish_order
        ), f"premature cleanup emitted while old publish active: {publish_order}"

        # Release the paused pre-retirement publish via independent thread event.
        resume_discovery.set()
        assert stale_discovery_sent.wait(timeout=4)
        restore_thread.join(timeout=4)

        # Retry after old publish finishes: now cleanup runs strictly AFTER all
        # non-empty publishes and leaves zero retained entries.
        service._process_retirement_jobs()
    finally:
        mqtt_service_mod._RETIREMENT_GATE_ACQUIRE_TIMEOUT_S = orig_acquire_timeout
        resume_discovery.set()
        restore_thread.join(timeout=4)

    first_empty_retain = next(
        idx
        for idx, (_topic, has_payload, is_retain) in enumerate(publish_order)
        if (not has_payload) and is_retain
    )
    non_empty_indices = [
        idx for idx, (_topic, has_payload, _is_retain) in enumerate(publish_order) if has_payload
    ]
    assert non_empty_indices and max(non_empty_indices) < first_empty_retain
    assert (
        service.registration_registry.get_retirement_job(job.retirement_id).state
        is RetirementState.COMPLETED
    )
    assert retained == {}
    service.registration_registry.close()


@patch("greenhouse_manager.runtime.mqtt_service.mqtt.Client")
def test_kf192_puback_loss_and_reconnect_retries_cleanly(
    client_class: object,
    tmp_path: Path,
) -> None:
    database, retirement_id = retired_database(tmp_path)
    service = ManagerMqttService(
        Settings(system_id="greenhouse", pairing_db_path=str(database))
    )
    assert service.registration_registry is not None
    service.registration_registry.mark_credentials_revoked(
        retirement_id, evidence="puback_loss_test", now=NOW
    )

    retained: dict[str, bytes] = {
        f"homeassistant/device/{NODE_ID}/config": b'{"old":true}',
        f"gh/v1/greenhouse/state/{NODE_ID}/telemetry": b'{"old":true}',
    }
    ack_mode = {"ok": False, "disconnect_once": False}

    def fake_publish(
        topic: str,
        *,
        payload: bytes,
        qos: int,
        retain: bool,
    ) -> Mock:
        info = Mock(rc=0)
        if not ack_mode["ok"]:
            info.is_published.return_value = False
            return info
        if ack_mode["disconnect_once"]:
            ack_mode["disconnect_once"] = False
            service._on_disconnect(
                service.client, None, Mock(), Mock(is_failure=True), None
            )
            service._on_connect(
                service.client, None, Mock(), Mock(is_failure=False), None
            )
        if retain:
            if payload:
                retained[topic] = payload
            else:
                retained.pop(topic, None)
        info.is_published.return_value = True
        return info

    service.client.subscribe.return_value = (0, 1)
    service.client.publish.side_effect = fake_publish

    # Attempt 1: PUBACK lost -> job MUST stay PENDING and record attempt.
    service._process_retirement_jobs()
    pending = service.registration_registry.get_retirement_job(retirement_id)
    assert pending.state is RetirementState.PENDING
    assert pending.attempts == 1
    assert pending.last_error == "mqtt_tombstone_publish_failed"

    # Attempt 2: Mid-sweep disconnect/reconnect forces a clean post-reconnect sweep
    # before marking COMPLETED, leaving 0 retained messages.
    ack_mode["ok"] = True
    ack_mode["disconnect_once"] = True
    service._process_retirement_jobs()
    completed = service.registration_registry.get_retirement_job(retirement_id)
    assert completed.state is RetirementState.COMPLETED
    assert retained == {}
    service.registration_registry.close()


@patch("greenhouse_manager.runtime.mqtt_service.mqtt.Client")
def test_kf192_process_restart_and_repairing_after_retirement(
    client_class: object,
    tmp_path: Path,
) -> None:
    database = tmp_path / "registration.sqlite3"
    with RegistrationRegistry(database) as reg:
        reg.observe_hello(hello(), now=NOW)
        reg.approve(
            HARDWARE_ID,
            PAIRING_ID,
            node_id=NODE_ID,
            logical_location_id=LOGICAL_LOCATION_ID,
            now=NOW,
        )
        job = reg.retire(HARDWARE_ID, system_id="greenhouse", now=NOW)
        reg.mark_credentials_revoked(job.retirement_id, evidence="restart_test", now=NOW)

    retained: dict[str, bytes] = {
        f"homeassistant/device/{NODE_ID}/config": b'{"old":true}',
        f"gh/v1/greenhouse/state/{NODE_ID}/telemetry": b'{"old":true}',
    }

    def attach_broker(svc: ManagerMqttService) -> None:
        def pub(topic: str, *, payload: bytes, qos: int, retain: bool) -> Mock:
            info = Mock(rc=0)
            info.is_published.return_value = True
            if retain:
                if payload:
                    retained[topic] = payload
                else:
                    retained.pop(topic, None)
            return info

        svc.client.subscribe.return_value = (0, 1)
        svc.client.publish.side_effect = pub

    # Process 1 completes retirement cleanup.
    svc1 = ManagerMqttService(
        Settings(system_id="greenhouse", pairing_db_path=str(database))
    )
    attach_broker(svc1)
    svc1._process_retirement_jobs()
    assert svc1.registration_registry is not None
    assert (
        svc1.registration_registry.get_retirement_job(job.retirement_id).state
        is RetirementState.COMPLETED
    )
    assert retained == {}
    svc1.registration_registry.close()

    # Process 2 restarts from persisted SQLite, re-pairs the same hardware with a
    # fresh pairing_id and fresh node_id, and verifies old retirement never deletes
    # the new binding's topics.
    svc2 = ManagerMqttService(
        Settings(system_id="greenhouse", pairing_db_path=str(database))
    )
    attach_broker(svc2)
    assert svc2.registration_registry is not None
    svc2._on_connect(svc2.client, None, Mock(), Mock(is_failure=False), None)
    svc2._process_retirement_jobs()
    assert retained == {}

    new_pairing_id = "d94bfc1e-9f59-4b4a-945c-fb695b699586"
    new_node_id = "gh-n1-b0c1d2"
    new_hello = dict(hello(), pairing_id=new_pairing_id, pairing_epoch=2)
    obs = svc2.registration_registry.observe_hello(new_hello, now=NOW)
    assert obs.status == "repaired_after_retirement"
    svc2.registration_registry.approve(
        HARDWARE_ID,
        new_pairing_id,
        node_id=new_node_id,
        logical_location_id=LOGICAL_LOCATION_ID,
        now=NOW,
    )

    new_doc = dict(telemetry(), node_id=new_node_id, seq=1)
    svc2._on_message(
        svc2.client,
        None,
        Mock(
            topic=f"gh/v1/greenhouse/ingress/node/{new_node_id}/telemetry",
            payload=json.dumps(new_doc).encode("utf-8"),
            retain=False,
        ),
    )
    assert f"homeassistant/device/{new_node_id}/config" in retained
    assert f"gh/v1/greenhouse/state/{new_node_id}/telemetry" in retained
    assert f"homeassistant/device/{NODE_ID}/config" not in retained

    # Old job is already completed; stale binding validity check also refuses
    # to touch any ACTIVE node lease.
    svc2._process_retirement_jobs()
    assert svc2._is_retirement_job_binding_active(job) is False
    assert f"homeassistant/device/{new_node_id}/config" in retained
    assert f"gh/v1/greenhouse/state/{new_node_id}/telemetry" in retained
    svc2.registration_registry.close()


@patch("greenhouse_manager.runtime.mqtt_service.mqtt.Client")
def test_kf192_concurrent_active_node_not_blocked_by_retiring_node(
    client_class: object,
    tmp_path: Path,
) -> None:
    import threading

    other_hw = "ghw-c6-112233445566"
    other_pair = "e15cfd2f-af6a-4c5b-856d-0c7a6c7aa697"
    other_node = "gh-n1-active2"

    database = tmp_path / "registration.sqlite3"
    with RegistrationRegistry(database) as reg:
        reg.observe_hello(hello(), now=NOW)
        reg.approve(HARDWARE_ID, PAIRING_ID, node_id=NODE_ID, now=NOW)
        reg.observe_hello(
            dict(hello(), hardware_id=other_hw, pairing_id=other_pair), now=NOW
        )
        reg.approve(other_hw, other_pair, node_id=other_node, now=NOW)
        job = reg.retire(HARDWARE_ID, system_id="greenhouse", now=NOW)
        reg.mark_credentials_revoked(
            job.retirement_id, evidence="concurrent_other_node", now=NOW
        )

    service = ManagerMqttService(
        Settings(system_id="greenhouse", pairing_db_path=str(database))
    )
    assert service.registration_registry is not None

    retained: dict[str, bytes] = {
        f"homeassistant/device/{NODE_ID}/config": b'{"old":true}',
    }
    retire_waiting_ack = threading.Event()
    release_retire_ack = threading.Event()

    def fake_publish(topic: str, *, payload: bytes, qos: int, retain: bool) -> Mock:
        info = Mock(rc=0)
        info.is_published.return_value = True
        if NODE_ID in topic and payload == b"" and not retire_waiting_ack.is_set():
            retire_waiting_ack.set()
            assert release_retire_ack.wait(timeout=4)
        if retain:
            if payload:
                retained[topic] = payload
            else:
                retained.pop(topic, None)
        return info

    service.client.publish.side_effect = fake_publish

    retire_thread = threading.Thread(target=service._process_retirement_jobs)
    retire_thread.start()
    try:
        assert retire_waiting_ack.wait(timeout=4)
        # While NODE_ID waits for tombstone ACK, another active node MUST
        # publish telemetry and discovery immediately without blocking.
        other_done = threading.Event()
        other_doc = dict(telemetry(), node_id=other_node, seq=1)

        def publish_other() -> None:
            service._on_message(
                service.client,
                None,
                Mock(
                    topic=f"gh/v1/greenhouse/ingress/node/{other_node}/telemetry",
                    payload=json.dumps(other_doc).encode("utf-8"),
                    retain=False,
                ),
            )
            other_done.set()

        other_thread = threading.Thread(target=publish_other)
        other_thread.start()
        assert other_done.wait(timeout=1.5)
        other_thread.join(timeout=2)
    finally:
        release_retire_ack.set()
        retire_thread.join(timeout=4)

    assert f"homeassistant/device/{NODE_ID}/config" not in retained
    assert f"homeassistant/device/{other_node}/config" in retained
    assert f"gh/v1/greenhouse/state/{other_node}/telemetry" in retained
    assert (
        service.registration_registry.get_retirement_job(job.retirement_id).state
        is RetirementState.COMPLETED
    )
    service.registration_registry.close()


@patch("greenhouse_manager.runtime.mqtt_service.mqtt.Client")
def test_kf192_single_temperature_discovery_six_to_zero_cleared_and_persisted(
    client_class: object,
    tmp_path: Path,
) -> None:
    database = tmp_path / "registration.sqlite3"
    with RegistrationRegistry(database) as reg:
        reg.observe_hello(hello(), now=NOW)
        reg.approve(
            HARDWARE_ID,
            PAIRING_ID,
            node_id=NODE_ID,
            logical_location_id=LOGICAL_LOCATION_ID,
            now=NOW,
        )

    retained: dict[str, bytes] = {}

    def attach(svc: ManagerMqttService) -> None:
        def pub(topic: str, *, payload: bytes, qos: int, retain: bool) -> Mock:
            info = Mock(rc=0)
            info.is_published.return_value = True
            if retain:
                if payload:
                    retained[topic] = payload
                else:
                    retained.pop(topic, None)
            return info

        svc.client.publish.side_effect = pub

    svc = ManagerMqttService(
        Settings(system_id="greenhouse", pairing_db_path=str(database))
    )
    attach(svc)
    assert svc.registration_registry is not None

    # Publish single temperature telemetry sample -> 5 device components + 1 connectivity = 6 entities.
    svc._on_message(
        svc.client,
        None,
        Mock(
            topic=f"gh/v1/greenhouse/ingress/node/{NODE_ID}/telemetry",
            payload=json.dumps(telemetry()).encode("utf-8"),
            retain=False,
        ),
    )
    dev_topic = f"homeassistant/device/{NODE_ID}/config"
    conn_topic = f"homeassistant/binary_sensor/{NODE_ID}_connectivity/config"
    assert dev_topic in retained and conn_topic in retained
    dev_doc = json.loads(retained[dev_topic].decode("utf-8"))
    entity_count_before = len(dev_doc["components"]) + 1
    assert entity_count_before == 6

    job = svc.registration_registry.retire(HARDWARE_ID, system_id="greenhouse", now=NOW)
    svc.registration_registry.mark_credentials_revoked(
        job.retirement_id, evidence="six_to_zero", now=NOW
    )
    svc._process_retirement_jobs()
    assert (
        svc.registration_registry.get_retirement_job(job.retirement_id).state
        is RetirementState.COMPLETED
    )
    assert retained == {}
    svc.registration_registry.close()

    # Reopen registry & restart service -> stays 0 retained, diagnostic/discovery blocked.
    svc_restarted = ManagerMqttService(
        Settings(system_id="greenhouse", pairing_db_path=str(database))
    )
    attach(svc_restarted)
    assert svc_restarted.registration_registry is not None
    svc_restarted._process_retirement_jobs()
    svc_restarted._publish_diagnostic(NODE_ID, "stale_error")
    svc_restarted._publish_discovery(telemetry())
    assert retained == {}
    svc_restarted.registration_registry.close()


@patch("greenhouse_manager.runtime.mqtt_service.mqtt.Client")
def test_kf192_node_ota_n3l_and_stale_entrypoints_blocked_after_retirement(
    client_class: object,
    tmp_path: Path,
) -> None:
    from greenhouse_manager.runtime.ingest import PublishMessage

    database, retirement_id = retired_database(tmp_path)
    service = ManagerMqttService(
        Settings(
            system_id="greenhouse",
            pairing_db_path=str(database),
            n3l_enabled=True,
            n3l_state_db_path=str(tmp_path / "n3l.sqlite3"),
            n3l_ha_control_enabled=True,
        )
    )
    assert service.registration_registry is not None
    try:
        published: list[PublishMessage] = []
        service._publish = Mock(side_effect=lambda msg, **kw: published.append(msg) or True)  # type: ignore[method-assign]

        # Node OTA HA control and surface projection must reject retired node.
        service.node_ota_manager = Mock()
        service.ha_node_ota = Mock()
        service._on_node_ota_message(
            Mock(
                topic=f"gh/v1/greenhouse/control/node/{NODE_ID}/ota",
                payload=b"INSTALL",
                retain=False,
                qos=1,
            )
        )
        service._publish_node_ota_surface(NODE_ID)
        service.node_ota_manager.request_node_upgrade.assert_not_called()
        service.node_ota_manager.project_node.assert_not_called()

        # N3-L HA control must NOT publish retained command_result or TX for retired node.
        service._on_n3l_control_message(
            Mock(
                topic=f"gh/v1/greenhouse/control/n3l/node/{NODE_ID}/command",
                payload=json.dumps({"action": "noop_ping"}).encode("utf-8"),
                retain=False,
                qos=1,
            )
        )
        assert published == []

        # N3-L gateway frame for retired node must be rejected before processing.
        service._on_n3l_message(
            Mock(
                topic=f"gh/v1/greenhouse/ingress/gateway/gw-01/{NODE_ID}/frame",
                payload=json.dumps({"schema": "gh.lora.frame/1"}).encode("utf-8"),
                retain=False,
                qos=1,
            )
        )
        assert published == []

        # Direct _publish_for_node on stale unavailable / diagnostic drops cleanly.
        ok, allowed = service._publish_for_node(
            NODE_ID,
            PublishMessage(
                topic=f"gh/v1/greenhouse/state/{NODE_ID}/availability",
                payload={"node_id": NODE_ID, "state": "unavailable"},
                qos=1,
                retain=True,
            ),
        )
        assert (ok, allowed) == (False, False)
        assert published == []
    finally:
        service.registration_registry.close()
        if service._owned_n3l_replay_registry is not None:
            service._owned_n3l_replay_registry.close()  # type: ignore[attr-defined]
        if service._owned_n3l_router is not None:
            service._owned_n3l_router.close()


@patch("greenhouse_manager.runtime.mqtt_service.mqtt.Client")
def test_kf192_eligibility_and_enqueue_share_node_lock_while_ack_waits_unlocked(
    client_class: object,
    tmp_path: Path,
) -> None:
    import threading

    database = tmp_path / "registration.sqlite3"
    with RegistrationRegistry(database) as reg:
        reg.observe_hello(hello(), now=NOW)
        reg.approve(
            HARDWARE_ID,
            PAIRING_ID,
            node_id=NODE_ID,
            logical_location_id=LOGICAL_LOCATION_ID,
            now=NOW,
        )

    service = ManagerMqttService(
        Settings(system_id="greenhouse", pairing_db_path=str(database))
    )
    assert service.registration_registry is not None

    node_lock = service._node_lock(NODE_ID)
    enqueue_lock_states: list[bool] = []
    ack_probe_results: list[tuple[str, bool, bool]] = []

    class _TrackedInfo:
        def __init__(self, label: str, *, start_published: bool) -> None:
            self.rc = 0
            self._label = label
            self._published = start_published

        def is_published(self) -> bool:
            return self._published

        def wait_for_publish(self, timeout: float | None = None) -> None:
            # Verify from a separate thread that NEITHER the per-node lock
            # NOR the service lifecycle lock is held while waiting on PUBACK.
            result: dict[str, bool] = {}

            def probe() -> None:
                got_node = node_lock.acquire(blocking=False)
                if got_node:
                    node_lock.release()
                got_lifecycle = service._lifecycle_lock.acquire(blocking=False)
                if got_lifecycle:
                    service._lifecycle_lock.release()
                result["node_free"] = got_node
                result["lifecycle_free"] = got_lifecycle

            t = threading.Thread(target=probe)
            t.start()
            t.join(timeout=2)
            ack_probe_results.append(
                (self._label, result["node_free"], result["lifecycle_free"])
            )
            self._published = True

    def fake_publish(
        topic: str,
        *,
        payload: bytes,
        qos: int,
        retain: bool,
    ) -> _TrackedInfo:
        if payload:
            # Normal node publish MUST hold the per-node lock across BOTH
            # eligibility re-check and non-blocking client.publish enqueue.
            enqueue_lock_states.append(node_lock.locked())
            return _TrackedInfo(f"old:{topic}", start_published=False)
        return _TrackedInfo(f"tombstone:{topic}", start_published=False)

    service.client.publish.side_effect = fake_publish
    try:
        service._on_message(
            service.client,
            None,
            Mock(
                topic=f"gh/v1/greenhouse/ingress/node/{NODE_ID}/telemetry",
                payload=json.dumps(telemetry()).encode("utf-8"),
                retain=False,
            ),
        )
        assert enqueue_lock_states, "expected normal node publishes"
        assert all(enqueue_lock_states), "client.publish ran outside node critical section"

        job = service.registration_registry.retire(
            HARDWARE_ID, system_id="greenhouse", now=NOW
        )
        service.registration_registry.mark_credentials_revoked(
            job.retirement_id, evidence="lock_contract", now=NOW
        )
        service._process_retirement_jobs()

        assert (
            service.registration_registry.get_retirement_job(job.retirement_id).state
            is RetirementState.COMPLETED
        )
        old_probes = [p for p in ack_probe_results if p[0].startswith("old:")]
        tombstone_probes = [
            p for p in ack_probe_results if p[0].startswith("tombstone:")
        ]
        assert old_probes, "expected old-session backlog ACK wait"
        assert tombstone_probes, "expected tombstone ACK waits"
        assert all(node_free and life_free for _, node_free, life_free in ack_probe_results)
    finally:
        service.registration_registry.close()


@patch("greenhouse_manager.runtime.mqtt_service.mqtt.Client")
def test_kf192_old_session_backlog_drained_before_final_tombstones(
    client_class: object,
    tmp_path: Path,
) -> None:
    database = tmp_path / "registration.sqlite3"
    with RegistrationRegistry(database) as reg:
        reg.observe_hello(hello(), now=NOW)
        reg.approve(
            HARDWARE_ID,
            PAIRING_ID,
            node_id=NODE_ID,
            logical_location_id=LOGICAL_LOCATION_ID,
            now=NOW,
        )

    service = ManagerMqttService(
        Settings(system_id="greenhouse", pairing_db_path=str(database))
    )
    assert service.registration_registry is not None

    events: list[str] = []
    allow_old_ack = {"ready": False}

    class _OrderedInfo:
        def __init__(self, topic: str, *, is_old: bool) -> None:
            self.rc = 0
            self._topic = topic
            self._is_old = is_old
            self._published = not is_old

        def is_published(self) -> bool:
            return self._published

        def wait_for_publish(self, timeout: float | None = None) -> None:
            if self._is_old:
                if allow_old_ack["ready"]:
                    self._published = True
                    events.append(f"old_ack:{self._topic}")
            else:
                self._published = True
                events.append(f"tombstone_ack:{self._topic}")

    def fake_publish(
        topic: str,
        *,
        payload: bytes,
        qos: int,
        retain: bool,
    ) -> _OrderedInfo:
        if payload:
            events.append(f"old_enqueue:{topic}")
            return _OrderedInfo(topic, is_old=True)
        events.append(f"tombstone_enqueue:{topic}")
        return _OrderedInfo(topic, is_old=False)

    service.client.publish.side_effect = fake_publish
    try:
        service._on_message(
            service.client,
            None,
            Mock(
                topic=f"gh/v1/greenhouse/ingress/node/{NODE_ID}/telemetry",
                payload=json.dumps(telemetry()).encode("utf-8"),
                retain=False,
            ),
        )
        job = service.registration_registry.retire(
            HARDWARE_ID, system_id="greenhouse", now=NOW
        )
        service.registration_registry.mark_credentials_revoked(
            job.retirement_id, evidence="backlog_order", now=NOW
        )

        # Attempt 1: Old-session backlog is still unconfirmed (e.g. disconnected).
        # Final cleanup tombstones MUST NOT be sent and job MUST remain PENDING.
        service._process_retirement_jobs()
        pending = service.registration_registry.get_retirement_job(job.retirement_id)
        assert pending.state is RetirementState.PENDING
        assert pending.last_error == "old_session_backlog_unconfirmed"
        assert not any(ev.startswith("tombstone_") for ev in events)

        # Attempt 2: Connection restored; old-session backlog drains first, and
        # ONLY AFTER all old ACKs finish are final tombstones enqueued & ACKed.
        allow_old_ack["ready"] = True
        service._process_retirement_jobs()
        completed = service.registration_registry.get_retirement_job(job.retirement_id)
        assert completed.state is RetirementState.COMPLETED

        old_ack_indices = [
            idx for idx, ev in enumerate(events) if ev.startswith("old_ack:")
        ]
        tombstone_indices = [
            idx for idx, ev in enumerate(events) if ev.startswith("tombstone_enqueue:")
        ]
        assert old_ack_indices, "expected old-session backlog ACKs"
        assert tombstone_indices, "expected final cleanup tombstones"
        assert max(old_ack_indices) < min(tombstone_indices)
    finally:
        service.registration_registry.close()


@patch("greenhouse_manager.runtime.mqtt_service.mqtt.Client")
def test_kf192_n3l_primary_backup_routing_retirement_isolates_active_sibling(
    client_class: object,
    tmp_path: Path,
) -> None:
    from datetime import timedelta

    from greenhouse_manager.runtime.n3l_router import (
        GatewayLease,
        LoraNodeRecord,
    )

    sibling_hw = "ghw-c6-223344556677"
    sibling_pair = "f26dfe30-bf7b-4d6c-967e-1d8b7d8bb7a8"
    sibling_node = "gh-n1-lora-sib"
    gw_primary = "gw-primary-01"
    gw_backup = "gw-backup-02"

    database = tmp_path / "registration.sqlite3"
    with RegistrationRegistry(database) as reg:
        reg.observe_hello(hello(), now=NOW)
        reg.approve(HARDWARE_ID, PAIRING_ID, node_id=NODE_ID, now=NOW)
        reg.observe_hello(
            dict(hello(), hardware_id=sibling_hw, pairing_id=sibling_pair), now=NOW
        )
        reg.approve(sibling_hw, sibling_pair, node_id=sibling_node, now=NOW)

    service = ManagerMqttService(
        Settings(
            system_id="greenhouse",
            pairing_db_path=str(database),
            n3l_enabled=True,
            n3l_state_db_path=str(tmp_path / "n3l.sqlite3"),
            n3l_ha_diagnostics_enabled=True,
            n3l_ha_control_enabled=True,
        )
    )
    assert service.registration_registry is not None
    assert service.n3l_ingress is not None

    retained: dict[str, bytes] = {}

    def fake_publish(topic: str, *, payload: bytes, qos: int, retain: bool) -> Mock:
        info = Mock(rc=0)
        info.is_published.return_value = True
        if retain:
            if payload:
                retained[topic] = payload
            else:
                retained.pop(topic, None)
        return info

    service.client.publish.side_effect = fake_publish
    try:
        router = service.n3l_ingress.router
        lease_exp = NOW + timedelta(days=30)
        router.register_gateway_lease(
            GatewayLease(
                gateway_id=gw_primary,
                system_id="greenhouse",
                short_addr=10,
                expires_at=lease_exp,
                revoked=False,
            )
        )
        router.register_gateway_lease(
            GatewayLease(
                gateway_id=gw_backup,
                system_id="greenhouse",
                short_addr=11,
                expires_at=lease_exp,
                revoked=False,
            )
        )
        router.register_node(
            LoraNodeRecord(
                node_id=NODE_ID,
                lora_short_addr=21,
                lora_role="sensor_battery",
                lora_key_epoch=1,
                node_root_key=b"\x11" * 32,
            )
        )
        router.register_node(
            LoraNodeRecord(
                node_id=sibling_node,
                lora_short_addr=22,
                lora_role="sensor_battery",
                lora_key_epoch=1,
                node_root_key=b"\x22" * 32,
            )
        )

        # Observe both primary and backup gateways online via status heartbeats.
        for gw_id, short_addr in ((gw_primary, 10), (gw_backup, 11)):
            service._on_n3l_message(
                Mock(
                    topic=f"gh/v1/greenhouse/ingress/gateway/{gw_id}/status",
                    payload=json.dumps(
                        {
                            "schema": "gh.lora.gw-status/1",
                            "gateway_id": gw_id,
                            "short_addr": short_addr,
                            "uptime_s": 60,
                            "accepting_nodes": True,
                            "mains_powered": True,
                            "radio_healthy": True,
                            "active_children": [NODE_ID, sibling_node],
                        }
                    ).encode("utf-8"),
                    retain=False,
                    qos=1,
                )
            )
        service._publish_n3l_diagnostics()
        assert f"homeassistant/device/{NODE_ID}_n3l/config" in retained
        assert f"homeassistant/device/{sibling_node}_n3l/config" in retained
        assert f"homeassistant/device/n3l_gw_{gw_primary}/config" in retained
        assert f"homeassistant/device/n3l_gw_{gw_backup}/config" in retained

        job = service.registration_registry.retire(
            HARDWARE_ID, system_id="greenhouse", now=NOW
        )
        service.registration_registry.mark_credentials_revoked(
            job.retirement_id, evidence="n3l_primary_backup", now=NOW
        )
        service._process_retirement_jobs()

        assert (
            service.registration_registry.get_retirement_job(job.retirement_id).state
            is RetirementState.COMPLETED
        )
        assert router.get_node(NODE_ID) is None
        assert router.get_node(sibling_node) is not None
        assert not any(NODE_ID in topic for topic in retained)
        assert f"homeassistant/device/{sibling_node}_n3l/config" in retained
        assert f"homeassistant/device/n3l_gw_{gw_primary}/config" in retained
        assert f"homeassistant/device/n3l_gw_{gw_backup}/config" in retained

        # Subsequent N3-L diagnostics republish keeps retired node absent while
        # active sibling node & both primary/backup gateways stay healthy.
        service._publish_n3l_diagnostics()
        assert not any(NODE_ID in topic for topic in retained)
        assert f"homeassistant/device/{sibling_node}_n3l/config" in retained
    finally:
        service.registration_registry.close()
        if service._owned_n3l_replay_registry is not None:
            service._owned_n3l_replay_registry.close()  # type: ignore[attr-defined]
        if service._owned_n3l_router is not None:
            service._owned_n3l_router.close()


def test_kf192_real_mosquitto_wildcard_suback_and_zero_retained_after_reopen(
    tmp_path: Path,
) -> None:
    import secrets
    import shutil
    import socket
    import subprocess
    import threading
    import time

    import paho.mqtt.client as paho_mqtt
    import pytest

    image = "eclipse-mosquitto:2.1.2-alpine"
    if shutil.which("docker") is None:
        pytest.skip("docker CLI unavailable")
    probe = subprocess.run(
        ["docker", "image", "inspect", image],
        capture_output=True,
        check=False,
    )
    if probe.returncode != 0:
        pytest.skip(f"docker image {image} unavailable")

    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]

    container_name = "kf192-pytest-" + secrets.token_hex(6)
    secret = secrets.token_hex(24)
    setup = (
        "set -eu\n"
        "umask 077\n"
        "cat > /tmp/users\n"
        "mosquitto_passwd -U /tmp/users\n"
        "chown mosquitto:mosquitto /tmp/users\n"
        "printf 'listener 1883\\nallow_anonymous false\\n"
        "password_file /tmp/users\\npersistence false\\n' > /tmp/lab.conf\n"
        "chmod 644 /tmp/lab.conf\n"
        "exec mosquitto -c /tmp/lab.conf\n"
    )

    def _snapshot_wildcard(topic_filter: str) -> list[str]:
        obs_connected = threading.Event()
        suback = threading.Event()
        suback_ok = {"ok": False}
        seen: list[str] = []

        def on_connect(
            _c: object, _u: object, _f: object, rc: object, _p: object
        ) -> None:
            if not getattr(rc, "is_failure", False):
                obs_connected.set()

        def on_subscribe(
            _c: object, _u: object, _mid: object, codes: list[object], _p: object
        ) -> None:
            suback_ok["ok"] = bool(codes) and not any(
                getattr(code, "is_failure", False) for code in codes
            )
            suback.set()

        def on_message(_c: object, _u: object, msg: paho_mqtt.MQTTMessage) -> None:
            if msg.retain and msg.payload:
                seen.append(msg.topic)

        obs = paho_mqtt.Client(
            paho_mqtt.CallbackAPIVersion.VERSION2,
            protocol=paho_mqtt.MQTTv5,
        )
        obs.username_pw_set("lab", secret)
        obs.on_connect = on_connect
        obs.on_subscribe = on_subscribe
        obs.on_message = on_message
        obs.connect("127.0.0.1", port)
        obs.loop_start()
        try:
            assert obs_connected.wait(4), "observer connect timeout"
            obs.subscribe(topic_filter, qos=1)
            assert suback.wait(4), f"SUBACK timeout on {topic_filter}"
            assert suback_ok["ok"], f"SUBACK failure on {topic_filter}"
            time.sleep(0.3)
            return seen
        finally:
            obs.disconnect()
            obs.loop_stop()

    proc = subprocess.Popen(
        [
            "docker",
            "run",
            "--rm",
            "-i",
            "--name",
            container_name,
            "-p",
            f"127.0.0.1:{port}:1883",
            "--entrypoint",
            "sh",
            image,
            "-c",
            setup,
        ],
        stdin=subprocess.PIPE,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.PIPE,
    )
    try:
        assert proc.stdin is not None
        proc.stdin.write(f"lab:{secret}\n".encode())
        proc.stdin.close()
        for _ in range(60):
            time.sleep(0.2)
            if proc.poll() is not None:
                raise RuntimeError("disposable Mosquitto failed to start")
            try:
                with socket.create_connection(("127.0.0.1", port), timeout=1) as sock:
                    sock.sendall(b"\x10\x0f\x00\x04MQTT\x04\x02\x00\x0a\x00\x03lab")
                    if sock.recv(4) == b"\x20\x02\x00\x05":
                        break
            except OSError:
                pass
        else:
            raise RuntimeError("disposable Mosquitto did not refuse anonymous connect")

        database = tmp_path / "registration.sqlite3"
        with RegistrationRegistry(database) as reg:
            reg.observe_hello(hello(), now=NOW)
            reg.approve(
                HARDWARE_ID,
                PAIRING_ID,
                node_id=NODE_ID,
                logical_location_id=LOGICAL_LOCATION_ID,
                now=NOW,
            )

        svc = ManagerMqttService(
            Settings(
                system_id="greenhouse",
                pairing_db_path=str(database),
                mqtt_host="127.0.0.1",
                mqtt_port=port,
                mqtt_username="lab",
                mqtt_password=secret,
            )
        )
        assert svc.registration_registry is not None
        connected = threading.Event()
        orig_on_connect = svc.client.on_connect

        def _on_connect_wrap(
            c: paho_mqtt.Client,
            u: object,
            f: paho_mqtt.ConnectFlags,
            rc: paho_mqtt.ReasonCode,
            p: paho_mqtt.Properties | None,
        ) -> None:
            if orig_on_connect is not None:
                orig_on_connect(c, u, f, rc, p)
            if not rc.is_failure:
                connected.set()

        svc.client.on_connect = _on_connect_wrap
        svc.client.connect("127.0.0.1", port)
        svc.client.loop_start()
        try:
            assert connected.wait(4)
            svc._on_message(
                svc.client,
                None,
                Mock(
                    topic=f"gh/v1/greenhouse/ingress/node/{NODE_ID}/telemetry",
                    payload=json.dumps(telemetry()).encode("utf-8"),
                    retain=False,
                ),
            )
            gate = svc._node_publish_gate(NODE_ID)
            for entry in list(gate.pending_infos):
                entry.info.wait_for_publish(timeout=4)
            # Confirm retained discovery is live on the real Broker before retirement.
            before_ha = _snapshot_wildcard("homeassistant/#")
            assert f"homeassistant/device/{NODE_ID}/config" in before_ha
            assert (
                f"homeassistant/binary_sensor/{NODE_ID}_connectivity/config"
                in before_ha
            )

            job = svc.registration_registry.retire(
                HARDWARE_ID, system_id="greenhouse", now=NOW
            )
            svc.registration_registry.mark_credentials_revoked(
                job.retirement_id, evidence="real_broker_wildcard", now=NOW
            )
            svc._process_retirement_jobs()
            assert (
                svc.registration_registry.get_retirement_job(job.retirement_id).state
                is RetirementState.COMPLETED
            )
        finally:
            svc.client.disconnect()
            svc.client.loop_stop()
            svc.registration_registry.close()

        # Brand new wildcard subscribers MUST receive SUBACK and ZERO retained messages.
        assert _snapshot_wildcard("homeassistant/#") == []
        assert _snapshot_wildcard(f"gh/v1/greenhouse/state/{NODE_ID}/#") == []

        # Reopen registry in a fresh service instance -> stays COMPLETED and 0 retained.
        reopened = ManagerMqttService(
            Settings(
                system_id="greenhouse",
                pairing_db_path=str(database),
                mqtt_host="127.0.0.1",
                mqtt_port=port,
                mqtt_username="lab",
                mqtt_password=secret,
            )
        )
        assert reopened.registration_registry is not None
        reopened_conn = threading.Event()
        orig_reopen_connect = reopened.client.on_connect

        def _on_reopen_connect(
            c: paho_mqtt.Client,
            u: object,
            f: paho_mqtt.ConnectFlags,
            rc: paho_mqtt.ReasonCode,
            p: paho_mqtt.Properties | None,
        ) -> None:
            if orig_reopen_connect is not None:
                orig_reopen_connect(c, u, f, rc, p)
            if not rc.is_failure:
                reopened_conn.set()

        reopened.client.on_connect = _on_reopen_connect
        reopened.client.connect("127.0.0.1", port)
        reopened.client.loop_start()
        try:
            assert reopened_conn.wait(4)
            reopened._process_retirement_jobs()
            assert (
                reopened.registration_registry.get_retirement_job(
                    job.retirement_id
                ).state
                is RetirementState.COMPLETED
            )
        finally:
            reopened.client.disconnect()
            reopened.client.loop_stop()
            reopened.registration_registry.close()

        assert _snapshot_wildcard("homeassistant/#") == []
        assert _snapshot_wildcard(f"gh/v1/greenhouse/state/{NODE_ID}/#") == []
    finally:
        subprocess.run(["docker", "stop", "-t", "2", container_name], capture_output=True)
        proc.wait(timeout=10)


@patch("greenhouse_manager.runtime.mqtt_service.mqtt.Client")
def test_kf192_p1c_257_pending_publishes_never_drops_earliest_unconfirmed(
    client_class: object,
    tmp_path: Path,
) -> None:
    from greenhouse_manager.runtime import mqtt_service as mqtt_service_mod

    PublishMessage = mqtt_service_mod.PublishMessage

    database = tmp_path / "registration.sqlite3"
    with RegistrationRegistry(database) as reg:
        reg.observe_hello(hello(), now=NOW)
        reg.approve(
            HARDWARE_ID,
            PAIRING_ID,
            node_id=NODE_ID,
            logical_location_id=LOGICAL_LOCATION_ID,
            now=NOW,
        )

    service = ManagerMqttService(
        Settings(system_id="greenhouse", pairing_db_path=str(database))
    )
    assert service.registration_registry is not None

    class _TrackedInfo:
        def __init__(self) -> None:
            self.rc = 0
            self._done = False

        def is_published(self) -> bool:
            return self._done

        def wait_for_publish(self, timeout: float | None = None) -> None:
            _ = timeout

    queued_infos: list[_TrackedInfo] = []
    empty_tombstones: list[str] = []

    def fake_publish(
        topic: str, *, payload: bytes, qos: int, retain: bool
    ) -> _TrackedInfo:
        info = _TrackedInfo()
        if payload:
            queued_infos.append(info)
        else:
            info._done = True
            if retain:
                empty_tombstones.append(topic)
        return info

    service.client.publish.side_effect = fake_publish

    for idx in range(257):
        published, allowed = service._publish_for_node(
            NODE_ID,
            PublishMessage(
                topic=f"homeassistant/sensor/{NODE_ID}_s{idx}/config",
                payload=f'{{"idx":{idx}}}',
                qos=1,
                retain=True,
            ),
        )
        assert published and allowed

    assert len(queued_infos) == 257
    # Complete the later 256 publishes while leaving the earliest (#0) unconfirmed.
    for info in queued_infos[1:]:
        info._done = True

    with RegistrationRegistry(database) as operator:
        job = operator.retire(HARDWARE_ID, system_id="greenhouse", now=NOW)
        operator.mark_credentials_revoked(
            job.retirement_id, evidence="p1c_257_backlog", now=NOW
        )

    orig_drain_timeout = mqtt_service_mod._RETIREMENT_INFLIGHT_DRAIN_TIMEOUT_S
    mqtt_service_mod._RETIREMENT_INFLIGHT_DRAIN_TIMEOUT_S = 0.05
    try:
        gate = service._node_publish_gate(NODE_ID)
        ok, _epoch, reason = service._drain_gate_backlog(gate, job=job)
        assert ok is False
        assert reason == "old_session_backlog_unconfirmed"

        service._process_retirement_jobs()
        assert empty_tombstones == []
        assert (
            service.registration_registry.get_retirement_job(job.retirement_id).state
            is RetirementState.PENDING
        )

        # Confirm the earliest (#0) publish -> drain now succeeds and cleanup completes.
        queued_infos[0]._done = True
        service._process_retirement_jobs()
    finally:
        mqtt_service_mod._RETIREMENT_INFLIGHT_DRAIN_TIMEOUT_S = orig_drain_timeout

    assert empty_tombstones
    assert (
        service.registration_registry.get_retirement_job(job.retirement_id).state
        is RetirementState.COMPLETED
    )
    service.registration_registry.close()


def _start_disposable_mosquitto():
    import secrets
    import shutil
    import socket
    import subprocess
    import threading
    import time

    import paho.mqtt.client as paho_mqtt
    import pytest

    image = "eclipse-mosquitto:2.1.2-alpine"
    if shutil.which("docker") is None:
        pytest.skip("docker CLI unavailable")
    probe = subprocess.run(
        ["docker", "image", "inspect", image],
        capture_output=True,
        check=False,
    )
    if probe.returncode != 0:
        pytest.skip(f"docker image {image} unavailable")

    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]

    container_name = "kf192-w12-" + secrets.token_hex(6)
    secret = secrets.token_hex(24)
    setup = (
        "set -eu\n"
        "umask 077\n"
        "cat > /tmp/users\n"
        "mosquitto_passwd -U /tmp/users\n"
        "chown mosquitto:mosquitto /tmp/users\n"
        "printf 'listener 1883\\nallow_anonymous false\\n"
        "password_file /tmp/users\\npersistence false\\n' > /tmp/lab.conf\n"
        "chmod 644 /tmp/lab.conf\n"
        "exec mosquitto -c /tmp/lab.conf\n"
    )
    proc = subprocess.Popen(
        [
            "docker",
            "run",
            "--rm",
            "-i",
            "--name",
            container_name,
            "-p",
            f"127.0.0.1:{port}:1883",
            "--entrypoint",
            "sh",
            image,
            "-c",
            setup,
        ],
        stdin=subprocess.PIPE,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.PIPE,
    )
    assert proc.stdin is not None
    proc.stdin.write(f"lab:{secret}\n".encode())
    proc.stdin.close()
    for _ in range(60):
        time.sleep(0.2)
        if proc.poll() is not None:
            raise RuntimeError("disposable Mosquitto failed to start")
        try:
            with socket.create_connection(("127.0.0.1", port), timeout=1) as sock:
                sock.sendall(b"\x10\x0f\x00\x04MQTT\x04\x02\x00\x0a\x00\x03lab")
                if sock.recv(4) == b"\x20\x02\x00\x05":
                    break
        except OSError:
            pass
    else:
        subprocess.run(["docker", "stop", "-t", "2", container_name], capture_output=True)
        raise RuntimeError("disposable Mosquitto did not refuse anonymous connect")

    def snapshot_wildcard(topic_filter: str) -> list[str]:
        obs_connected = threading.Event()
        suback = threading.Event()
        suback_ok = {"ok": False}
        seen: list[str] = []

        def on_connect(
            _c: object, _u: object, _f: object, rc: object, _p: object
        ) -> None:
            if not getattr(rc, "is_failure", False):
                obs_connected.set()

        def on_subscribe(
            _c: object, _u: object, _mid: object, codes: list[object], _p: object
        ) -> None:
            suback_ok["ok"] = bool(codes) and not any(
                getattr(code, "is_failure", False) for code in codes
            )
            suback.set()

        def on_message(_c: object, _u: object, msg: paho_mqtt.MQTTMessage) -> None:
            if msg.retain and msg.payload:
                seen.append(msg.topic)

        obs = paho_mqtt.Client(
            paho_mqtt.CallbackAPIVersion.VERSION2,
            protocol=paho_mqtt.MQTTv5,
        )
        obs.username_pw_set("lab", secret)
        obs.on_connect = on_connect
        obs.on_subscribe = on_subscribe
        obs.on_message = on_message
        obs.connect("127.0.0.1", port)
        obs.loop_start()
        try:
            assert obs_connected.wait(4), "observer connect timeout"
            obs.subscribe(topic_filter, qos=1)
            assert suback.wait(4), f"SUBACK timeout on {topic_filter}"
            assert suback_ok["ok"], f"SUBACK failure on {topic_filter}"
            time.sleep(0.3)
            return seen
        finally:
            obs.disconnect()
            obs.loop_stop()

    def stop() -> None:
        subprocess.run(["docker", "stop", "-t", "2", container_name], capture_output=True)
        proc.wait(timeout=10)

    return port, secret, snapshot_wildcard, stop


def test_kf192_p1a_disconnected_qos1_queued_publish_blocks_drain_until_reconnect_delivery(
    tmp_path: Path,
) -> None:
    import threading

    import paho.mqtt.client as paho_mqtt

    from greenhouse_manager.runtime import mqtt_service as mqtt_service_mod

    port, secret, snapshot_wildcard, stop_broker = _start_disposable_mosquitto()
    orig_drain_timeout = mqtt_service_mod._RETIREMENT_INFLIGHT_DRAIN_TIMEOUT_S
    try:
        database = tmp_path / "registration.sqlite3"
        with RegistrationRegistry(database) as reg:
            reg.observe_hello(hello(), now=NOW)
            reg.approve(
                HARDWARE_ID,
                PAIRING_ID,
                node_id=NODE_ID,
                logical_location_id=LOGICAL_LOCATION_ID,
                now=NOW,
            )

        svc = ManagerMqttService(
            Settings(
                system_id="greenhouse",
                pairing_db_path=str(database),
                mqtt_host="127.0.0.1",
                mqtt_port=port,
                mqtt_username="lab",
                mqtt_password=secret,
            )
        )
        assert svc.registration_registry is not None

        # Publish QoS 1 discovery & telemetry while client is NOT connected
        # (Paho returns MQTT_ERR_NO_CONN=4 yet queues messages in _out_messages).
        svc._on_message(
            svc.client,
            None,
            Mock(
                topic=f"gh/v1/greenhouse/ingress/node/{NODE_ID}/telemetry",
                payload=json.dumps(telemetry()).encode("utf-8"),
                retain=False,
            ),
        )
        gate = svc._node_publish_gate(NODE_ID)
        assert len(gate.pending_infos) > 0
        assert all(
            entry.info.rc == paho_mqtt.MQTT_ERR_NO_CONN for entry in gate.pending_infos
        )

        # Retire while still disconnected: drain MUST refuse to return True.
        job = svc.registration_registry.retire(
            HARDWARE_ID, system_id="greenhouse", now=NOW
        )
        svc.registration_registry.mark_credentials_revoked(
            job.retirement_id, evidence="p1a_disconnected_qos1", now=NOW
        )
        mqtt_service_mod._RETIREMENT_INFLIGHT_DRAIN_TIMEOUT_S = 0.1
        ok, _epoch, reason = svc._drain_gate_backlog(gate, job=job)
        assert ok is False
        assert reason == "old_session_backlog_unconfirmed"

        svc._process_retirement_jobs()
        assert (
            svc.registration_registry.get_retirement_job(job.retirement_id).state
            is RetirementState.PENDING
        )

        # Now connect to real Mosquitto: Paho delivers the queued QoS 1 backlog,
        # after which drain succeeds, tombstones clear them, and broker has 0 retained.
        mqtt_service_mod._RETIREMENT_INFLIGHT_DRAIN_TIMEOUT_S = orig_drain_timeout
        connected = threading.Event()
        orig_on_connect = svc.client.on_connect

        def _on_connect(
            c: paho_mqtt.Client,
            u: object,
            f: paho_mqtt.ConnectFlags,
            rc: paho_mqtt.ReasonCode,
            p: paho_mqtt.Properties | None,
        ) -> None:
            if orig_on_connect is not None:
                orig_on_connect(c, u, f, rc, p)
            if not rc.is_failure:
                connected.set()

        svc.client.on_connect = _on_connect
        svc.client.connect("127.0.0.1", port)
        svc.client.loop_start()
        try:
            assert connected.wait(4)
            svc._process_retirement_jobs()
            assert (
                svc.registration_registry.get_retirement_job(job.retirement_id).state
                is RetirementState.COMPLETED
            )
            assert gate.pending_infos == []
        finally:
            svc.client.disconnect()
            svc.client.loop_stop()
            svc.registration_registry.close()

        assert snapshot_wildcard("homeassistant/#") == []
        assert snapshot_wildcard(f"gh/v1/greenhouse/state/{NODE_ID}/#") == []
    finally:
        mqtt_service_mod._RETIREMENT_INFLIGHT_DRAIN_TIMEOUT_S = orig_drain_timeout
        stop_broker()


@pytest.mark.parametrize("overlap", [False, True])
def test_kf192_p1b_real_broker_no_cleanup_before_old_publishes_confirmed(
    tmp_path: Path,
    overlap: bool,
) -> None:
    import threading
    import time

    import paho.mqtt.client as paho_mqtt
    from paho.mqtt import publish as paho_publish

    from greenhouse_manager.runtime import mqtt_service as mqtt_service_mod
    from greenhouse_manager.runtime.topics import canonical_telemetry_subscription

    port, secret, snapshot_wildcard, stop_broker = _start_disposable_mosquitto()
    orig_acquire_timeout = mqtt_service_mod._RETIREMENT_GATE_ACQUIRE_TIMEOUT_S
    try:
        database = tmp_path / "registration.sqlite3"
        with RegistrationRegistry(database) as reg:
            reg.observe_hello(hello(), now=NOW)
            reg.approve(
                HARDWARE_ID,
                PAIRING_ID,
                node_id=NODE_ID,
                logical_location_id=LOGICAL_LOCATION_ID,
                now=NOW,
            )

        # Seed retained canonical telemetry on the real Mosquitto broker.
        canonical = telemetry()
        canonical["received_at"] = "2026-07-26T08:00:00.000Z"
        canonical_topic = f"gh/v1/greenhouse/state/{NODE_ID}/telemetry"
        paho_publish.single(
            canonical_topic,
            json.dumps(canonical).encode("utf-8"),
            qos=1,
            retain=True,
            auth={"username": "lab", "password": secret},
            hostname="127.0.0.1",
            port=port,
        )

        svc = ManagerMqttService(
            Settings(
                system_id="greenhouse",
                pairing_db_path=str(database),
                mqtt_host="127.0.0.1",
                mqtt_port=port,
                mqtt_username="lab",
                mqtt_password=secret,
            )
        )
        assert svc.registration_registry is not None

        events_lock = threading.Lock()
        events: list[tuple[str, str, bool, bool, int, int]] = []
        paused_in_old_publish = threading.Event()
        release_old_publish = threading.Event()
        old_publish_enqueued = threading.Event()
        connected = threading.Event()
        subscribed = threading.Event()

        orig_publish = svc.client.publish
        orig_on_connect = svc.client.on_connect
        paused_once = {"done": False}

        def wrapped_publish(
            topic: str,
            payload: object = None,
            qos: int = 0,
            retain: bool = False,
            *args: object,
            **kwargs: object,
        ) -> paho_mqtt.MQTTMessageInfo:
            has_payload = bool(payload)
            if (
                topic.startswith("homeassistant/device/")
                and has_payload
                and not paused_once["done"]
            ):
                paused_once["done"] = True
                paused_in_old_publish.set()
                assert release_old_publish.wait(timeout=6)
                info = orig_publish(topic, payload, qos, retain, *args, **kwargs)
                with events_lock:
                    events.append(("enqueue", topic, True, retain, info.mid, 0))
                old_publish_enqueued.set()
                return info
            info = orig_publish(topic, payload, qos, retain, *args, **kwargs)
            with events_lock:
                events.append(("enqueue", topic, has_payload, retain, info.mid, 0))
            return info

        def _on_connect(
            c: paho_mqtt.Client,
            u: object,
            f: paho_mqtt.ConnectFlags,
            rc: paho_mqtt.ReasonCode,
            p: paho_mqtt.Properties | None,
        ) -> None:
            if orig_on_connect is not None:
                orig_on_connect(c, u, f, rc, p)
            if not rc.is_failure:
                connected.set()

        def _on_publish(
            _c: object, _u: object, mid: int, rc: object, _p: object
        ) -> None:
            code = getattr(rc, "value", -1)
            with events_lock:
                events.append(("puback", "", False, False, mid, int(code)))

        svc.client.publish = wrapped_publish  # type: ignore[method-assign]
        svc.client.on_connect = _on_connect
        svc.client.on_subscribe = lambda *_a: subscribed.set()
        svc.client.on_publish = _on_publish
        svc.client.connect("127.0.0.1", port)
        svc.client.loop_start()
        try:
            assert connected.wait(4)
            svc.client.subscribe(canonical_telemetry_subscription("greenhouse"), qos=1)
            assert subscribed.wait(4)
            assert paused_in_old_publish.wait(5), "canonical restore discovery did not fire"

            if not overlap:
                release_old_publish.set()
                assert old_publish_enqueued.wait(4)

            with RegistrationRegistry(database) as operator:
                job = operator.retire(HARDWARE_ID, system_id="greenhouse", now=NOW)
                operator.mark_credentials_revoked(
                    job.retirement_id, evidence=f"p1b_real_broker_overlap_{overlap}", now=NOW
                )

            if overlap:
                # Pass 1 while old publish holds gate.lock: MUST emit ZERO empty
                # retain=True cleanup tombstones and keep job PENDING.
                mqtt_service_mod._RETIREMENT_GATE_ACQUIRE_TIMEOUT_S = 0.08
                svc._process_retirement_jobs()
                assert (
                    svc.registration_registry.get_retirement_job(job.retirement_id).state
                    is RetirementState.PENDING
                )
                with events_lock:
                    assert not any(
                        kind == "enqueue" and (not has_payload) and is_retain
                        for kind, _t, has_payload, is_retain, _mid, _code in events
                    ), f"premature cleanup emitted before drain: {events}"

                # Pass 2: release old publish from an independent thread while
                # retirement runs concurrently with normal acquire timeout.
                mqtt_service_mod._RETIREMENT_GATE_ACQUIRE_TIMEOUT_S = orig_acquire_timeout

                def _release_later() -> None:
                    time.sleep(0.15)
                    release_old_publish.set()

                releaser = threading.Thread(target=_release_later)
                releaser.start()
                try:
                    svc._process_retirement_jobs()
                    assert old_publish_enqueued.wait(4)
                finally:
                    release_old_publish.set()
                    releaser.join(timeout=4)
            else:
                svc._process_retirement_jobs()

            assert (
                svc.registration_registry.get_retirement_job(job.retirement_id).state
                is RetirementState.COMPLETED
            )
        finally:
            release_old_publish.set()
            svc.client.disconnect()
            svc.client.loop_stop()
            svc.registration_registry.close()

        # Verify strict wire ordering: first empty retain=True cleanup publish
        # MUST appear strictly after every non-empty publish enqueue AND successful PUBACK!
        with events_lock:
            recorded = list(events)
        first_empty_retain_idx = next(
            idx
            for idx, (kind, _t, has_payload, is_retain, _mid, _code) in enumerate(
                recorded
            )
            if kind == "enqueue" and (not has_payload) and is_retain
        )
        non_empty_enqueues = [
            (idx, mid)
            for idx, (kind, _t, has_payload, _is_retain, mid, _code) in enumerate(
                recorded
            )
            if kind == "enqueue" and has_payload
        ]
        assert non_empty_enqueues
        assert max(idx for idx, _mid in non_empty_enqueues) < first_empty_retain_idx, (
            f"out-of-order cleanup before old publish enqueue: {recorded}"
        )
        puback_by_mid = {
            mid: (idx, code)
            for idx, (kind, _t, _p, _r, mid, code) in enumerate(recorded)
            if kind == "puback"
        }
        for _enq_idx, mid in non_empty_enqueues:
            assert mid in puback_by_mid, f"missing PUBACK for mid={mid}: {recorded}"
            puback_idx, puback_code = puback_by_mid[mid]
            assert puback_code in (0x00, 0x10), (
                f"unexpected old publish PUBACK code={puback_code} mid={mid}"
            )
            assert puback_idx < first_empty_retain_idx, (
                f"cleanup emitted before old publish mid={mid} PUBACK: {recorded}"
            )

        # Wildcard SUBACK verification on real Mosquitto: 0 retained messages.
        assert snapshot_wildcard("homeassistant/#") == []
        assert snapshot_wildcard(f"gh/v1/greenhouse/state/{NODE_ID}/#") == []

        # Reopen registry DB in a fresh service instance: stays COMPLETED and 0 retained.
        reopened = ManagerMqttService(
            Settings(
                system_id="greenhouse",
                pairing_db_path=str(database),
                mqtt_host="127.0.0.1",
                mqtt_port=port,
                mqtt_username="lab",
                mqtt_password=secret,
            )
        )
        assert reopened.registration_registry is not None
        reopened_conn = threading.Event()
        orig_reopen_connect = reopened.client.on_connect

        def _on_reopen_connect(
            c: paho_mqtt.Client,
            u: object,
            f: paho_mqtt.ConnectFlags,
            rc: paho_mqtt.ReasonCode,
            p: paho_mqtt.Properties | None,
        ) -> None:
            if orig_reopen_connect is not None:
                orig_reopen_connect(c, u, f, rc, p)
            if not rc.is_failure:
                reopened_conn.set()

        reopened.client.on_connect = _on_reopen_connect
        reopened.client.connect("127.0.0.1", port)
        reopened.client.loop_start()
        try:
            assert reopened_conn.wait(4)
            reopened._process_retirement_jobs()
            assert (
                reopened.registration_registry.get_retirement_job(
                    job.retirement_id
                ).state
                is RetirementState.COMPLETED
            )
        finally:
            reopened.client.disconnect()
            reopened.client.loop_stop()
            reopened.registration_registry.close()

        assert snapshot_wildcard("homeassistant/#") == []
        assert snapshot_wildcard(f"gh/v1/greenhouse/state/{NODE_ID}/#") == []
    finally:
        mqtt_service_mod._RETIREMENT_GATE_ACQUIRE_TIMEOUT_S = orig_acquire_timeout
        stop_broker()


@patch("greenhouse_manager.runtime.mqtt_service.mqtt.Client")
def test_kf192_p1d_puback_callback_race_and_attribution_fail_closed(
    client_class: object,
    tmp_path: Path,
) -> None:
    import threading

    import paho.mqtt.client as paho_mqtt
    from paho.mqtt.packettypes import PacketTypes
    from paho.mqtt.reasoncodes import ReasonCode

    from greenhouse_manager.runtime import mqtt_service as mqtt_service_mod

    PublishMessage = mqtt_service_mod.PublishMessage
    database, retirement_id = retired_database(tmp_path)
    service = ManagerMqttService(
        Settings(system_id="greenhouse", pairing_db_path=str(database))
    )
    assert service.registration_registry is not None

    msg = PublishMessage(
        topic=f"homeassistant/device/{NODE_ID}/config",
        payload="",
        qos=1,
        retain=True,
    )

    def _make_published_info(mid: int) -> paho_mqtt.MQTTMessageInfo:
        info = paho_mqtt.MQTTMessageInfo(mid)
        info.rc = paho_mqtt.MQTT_ERR_SUCCESS
        info._set_as_published()
        return info

    # 1. Callback fires BEFORE client.publish() returns: 0x00 and 0x10 succeed.
    for mid, code in ((11, 0x00), (12, 0x10)):
        rc = ReasonCode(PacketTypes.PUBACK, identifier=code)

        def _publish_with_early_cb(
            _topic: str,
            *,
            payload: bytes,
            qos: int,
            retain: bool,
            _mid: int = mid,
            _rc: ReasonCode = rc,
        ) -> paho_mqtt.MQTTMessageInfo:
            service._on_publish(service.client, None, _mid, _rc, None)
            return _make_published_info(_mid)

        service.client.publish.side_effect = _publish_with_early_cb
        assert service._publish(msg, wait_for_ack=True) is True

    # 2. Callback fires BEFORE client.publish() returns with 0x87 (135 Not Authorized):
    #    MUST fail closed and retirement job MUST stay PENDING.
    def _publish_with_early_135(
        _topic: str, *, payload: bytes, qos: int, retain: bool
    ) -> paho_mqtt.MQTTMessageInfo:
        service._on_publish(
            service.client,
            None,
            13,
            ReasonCode(PacketTypes.PUBACK, identifier=0x87),
            None,
        )
        return _make_published_info(13)

    service.client.publish.side_effect = _publish_with_early_135
    assert service._publish(msg, wait_for_ack=True) is False
    service._process_retirement_jobs()
    assert (
        service.registration_registry.get_retirement_job(retirement_id).state
        is RetirementState.PENDING
    )

    # 3. Missing PUBACK receipt on strict MQTTMessageInfo -> MUST fail closed.
    service.client.publish.side_effect = (
        lambda _t, *, payload, qos, retain: _make_published_info(14)
    )
    assert service._publish(msg, wait_for_ack=True) is False

    # 4. Cross-session mismatch: session bumps after callback recorded -> MUST fail closed.
    def _publish_with_session_bump(
        _topic: str, *, payload: bytes, qos: int, retain: bool
    ) -> paho_mqtt.MQTTMessageInfo:
        service._on_publish(
            service.client,
            None,
            15,
            ReasonCode(PacketTypes.PUBACK, identifier=0x00),
            None,
        )
        service._bump_mqtt_session_epoch()
        return _make_published_info(15)

    service.client.publish.side_effect = _publish_with_session_bump
    assert service._publish(msg, wait_for_ack=True) is False

    # 5. Wrong client identity recorded in callback -> MUST fail closed.
    other_client = object()

    def _publish_wrong_client(
        _topic: str, *, payload: bytes, qos: int, retain: bool
    ) -> paho_mqtt.MQTTMessageInfo:
        service._on_publish(
            other_client,  # type: ignore[arg-type]
            None,
            16,
            ReasonCode(PacketTypes.PUBACK, identifier=0x00),
            None,
        )
        return _make_published_info(16)

    service.client.publish.side_effect = _publish_wrong_client
    assert service._publish(msg, wait_for_ack=True) is False

    # 6. Leaf-lock check: _on_publish MUST NOT deadlock even if gate.lock and
    #    _lifecycle_lock are both held by another thread.
    gate = service._node_publish_gate(NODE_ID)
    done = threading.Event()
    with service._lifecycle_lock, gate.lock:
        worker = threading.Thread(
            target=lambda: (
                service._on_publish(
                    service.client,
                    None,
                    17,
                    ReasonCode(PacketTypes.PUBACK, identifier=0x10),
                    None,
                ),
                done.set(),
            )
        )
        worker.start()
        assert done.wait(2), "_on_publish blocked on _lifecycle_lock or gate.lock"
        worker.join(timeout=2)

    service.registration_registry.close()


@pytest.mark.parametrize(
    ("reuse_mid", "replace_callback"),
    [(False, False), (False, True), (True, False), (True, True)],
    ids=["matrix00", "matrix01", "matrix10", "matrix11"],
)
def test_kf192_p1d_real_broker_acl_reject_135_keeps_pending_until_restored(
    tmp_path: Path, reuse_mid: bool, replace_callback: bool,
) -> None:
    import secrets
    import shutil
    import socket
    import subprocess
    import threading
    import time

    import paho.mqtt.client as paho_mqtt
    import pytest

    image = "eclipse-mosquitto:2.1.2-alpine"
    if shutil.which("docker") is None:
        pytest.skip("docker CLI unavailable")
    probe = subprocess.run(
        ["docker", "image", "inspect", image],
        capture_output=True,
        check=False,
    )
    if probe.returncode != 0:
        pytest.skip(f"docker image {image} unavailable")

    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]

    container_name = "kf192-p1d-" + secrets.token_hex(6)
    admin_secret = secrets.token_hex(24)
    restricted_secret = secrets.token_hex(24)
    setup = (
        "set -eu\n"
        "umask 077\n"
        "cat > /tmp/users\n"
        "mosquitto_passwd -U /tmp/users\n"
        "chown mosquitto:mosquitto /tmp/users\n"
        "cat > /tmp/acl.conf <<'ACL'\n"
        "user lab_admin\n"
        "topic readwrite #\n"
        "\n"
        "user lab_restricted\n"
        "topic readwrite gh/#\n"
        "topic write homeassistant/sensor/#\n"
        "topic write homeassistant/number/#\n"
        "topic write homeassistant/switch/#\n"
        "topic write homeassistant/button/#\n"
        "topic write homeassistant/update/#\n"
        "ACL\n"
        "chmod 644 /tmp/acl.conf\n"
        "printf 'listener 1883\\nallow_anonymous false\\n"
        "password_file /tmp/users\\nacl_file /tmp/acl.conf\\n"
        "persistence false\\n' > /tmp/lab.conf\n"
        "chmod 644 /tmp/lab.conf\n"
        "exec mosquitto -c /tmp/lab.conf\n"
    )
    proc = subprocess.Popen(
        [
            "docker",
            "run",
            "--rm",
            "-i",
            "--name",
            container_name,
            "-p",
            f"127.0.0.1:{port}:1883",
            "--entrypoint",
            "sh",
            image,
            "-c",
            setup,
        ],
        stdin=subprocess.PIPE,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.PIPE,
    )
    try:
        assert proc.stdin is not None
        proc.stdin.write(
            f"lab_admin:{admin_secret}\nlab_restricted:{restricted_secret}\n".encode()
        )
        proc.stdin.close()
        for _ in range(60):
            time.sleep(0.2)
            if proc.poll() is not None:
                raise RuntimeError("disposable ACL Mosquitto failed to start")
            try:
                with socket.create_connection(("127.0.0.1", port), timeout=1) as sock:
                    sock.sendall(b"\x10\x0f\x00\x04MQTT\x04\x02\x00\x0a\x00\x03lab")
                    if sock.recv(4) == b"\x20\x02\x00\x05":
                        break
            except OSError:
                pass
        else:
            raise RuntimeError("disposable ACL Mosquitto did not refuse anonymous connect")

        def snapshot_wildcard(topic_filter: str) -> list[str]:
            obs_connected = threading.Event()
            suback = threading.Event()
            suback_ok = {"ok": False}
            seen: list[str] = []

            def on_connect(
                _c: object, _u: object, _f: object, rc: object, _p: object
            ) -> None:
                if not getattr(rc, "is_failure", False):
                    obs_connected.set()

            def on_subscribe(
                _c: object, _u: object, _mid: object, codes: list[object], _p: object
            ) -> None:
                suback_ok["ok"] = bool(codes) and not any(
                    getattr(code, "is_failure", False) for code in codes
                )
                suback.set()

            def on_message(_c: object, _u: object, msg: paho_mqtt.MQTTMessage) -> None:
                if msg.retain and msg.payload:
                    seen.append(msg.topic)

            obs = paho_mqtt.Client(
                paho_mqtt.CallbackAPIVersion.VERSION2,
                protocol=paho_mqtt.MQTTv5,
            )
            obs.username_pw_set("lab_admin", admin_secret)
            obs.on_connect = on_connect
            obs.on_subscribe = on_subscribe
            obs.on_message = on_message
            obs.connect("127.0.0.1", port)
            obs.loop_start()
            try:
                assert obs_connected.wait(4)
                obs.subscribe(topic_filter, qos=1)
                assert suback.wait(4)
                assert suback_ok["ok"]
                time.sleep(0.3)
                return seen
            finally:
                obs.disconnect()
                obs.loop_stop()

        def connect_service(
            db_path: Path, *, username: str, password: str
        ) -> tuple[ManagerMqttService, list[int]]:
            svc = ManagerMqttService(
                Settings(
                    system_id="greenhouse",
                    pairing_db_path=str(db_path),
                    mqtt_host="127.0.0.1",
                    mqtt_port=port,
                    mqtt_username=username,
                    mqtt_password=password,
                )
            )
            assert svc.registration_registry is not None
            connected = threading.Event()
            observed_codes: list[int] = []
            orig_connect = svc.client.on_connect

            def _on_connect(
                c: paho_mqtt.Client,
                u: object,
                f: paho_mqtt.ConnectFlags,
                rc: paho_mqtt.ReasonCode,
                p: paho_mqtt.Properties | None,
            ) -> None:
                if orig_connect is not None:
                    orig_connect(c, u, f, rc, p)
                if not rc.is_failure:
                    connected.set()

            def _observe_puback(
                _c: object, _u: object, _mid: int, rc: object, _p: object
            ) -> None:
                val = getattr(rc, "value", None)
                if isinstance(val, int):
                    observed_codes.append(val)

            svc.client.on_connect = _on_connect
            svc.client.on_publish = _observe_puback
            svc.client.connect("127.0.0.1", port)
            svc.client.loop_start()
            assert connected.wait(4)
            return svc, observed_codes

        # --- (a) Normal control: cleanup PUBACK 0x10 / 0x00 -> COMPLETED & 0 retained ---
        db_control = tmp_path / "control.sqlite3"
        with RegistrationRegistry(db_control) as reg:
            reg.observe_hello(hello(), now=NOW)
            reg.approve(
                HARDWARE_ID,
                PAIRING_ID,
                node_id=NODE_ID,
                logical_location_id=LOGICAL_LOCATION_ID,
                now=NOW,
            )
        ctrl_svc, ctrl_codes = connect_service(
            db_control, username="lab_admin", password=admin_secret
        )
        try:
            ctrl_svc._on_message(
                ctrl_svc.client,
                None,
                Mock(
                    topic=f"gh/v1/greenhouse/ingress/node/{NODE_ID}/telemetry",
                    payload=json.dumps(telemetry()).encode("utf-8"),
                    retain=False,
                ),
            )
            gate = ctrl_svc._node_publish_gate(NODE_ID)
            for entry in list(gate.pending_infos):
                entry.info.wait_for_publish(timeout=4)
            assert snapshot_wildcard("homeassistant/#")
            ctrl_codes.clear()
            job_ctrl = ctrl_svc.registration_registry.retire(
                HARDWARE_ID, system_id="greenhouse", now=NOW
            )
            ctrl_svc.registration_registry.mark_credentials_revoked(
                job_ctrl.retirement_id, evidence="p1d_control", now=NOW
            )
            ctrl_svc._process_retirement_jobs()
            assert (
                ctrl_svc.registration_registry.get_retirement_job(
                    job_ctrl.retirement_id
                ).state
                is RetirementState.COMPLETED
            )
            assert ctrl_codes and all(code in (0x00, 0x10) for code in ctrl_codes)
        finally:
            ctrl_svc.client.disconnect()
            ctrl_svc.client.loop_stop()
            ctrl_svc.registration_registry.close()
        assert snapshot_wildcard("homeassistant/#") == []

        # --- (b) Partial rejection (P1-D): broker returns 0x87 (135) on two discovery
        #     topics and 0x10 (16) on allowed topics -> job MUST stay PENDING! ---
        db_p1d = tmp_path / "p1d.sqlite3"
        with RegistrationRegistry(db_p1d) as reg:
            reg.observe_hello(hello(), now=NOW)
            reg.approve(
                HARDWARE_ID,
                PAIRING_ID,
                node_id=NODE_ID,
                logical_location_id=LOGICAL_LOCATION_ID,
                now=NOW,
            )

        # Seed retained discovery & telemetry using full-privilege admin account.
        seeder, _ = connect_service(
            db_p1d, username="lab_admin", password=admin_secret
        )
        try:
            seeder._on_message(
                seeder.client,
                None,
                Mock(
                    topic=f"gh/v1/greenhouse/ingress/node/{NODE_ID}/telemetry",
                    payload=json.dumps(telemetry()).encode("utf-8"),
                    retain=False,
                ),
            )
            for entry in list(seeder._node_publish_gate(NODE_ID).pending_infos):
                entry.info.wait_for_publish(timeout=4)
        finally:
            seeder.client.disconnect()
            seeder.client.loop_stop()
            seeder.registration_registry.close()

        seeded_ha = snapshot_wildcard("homeassistant/#")
        assert f"homeassistant/device/{NODE_ID}/config" in seeded_ha
        assert f"homeassistant/binary_sensor/{NODE_ID}_connectivity/config" in seeded_ha

        with RegistrationRegistry(db_p1d) as op:
            job_p1d = op.retire(HARDWARE_ID, system_id="greenhouse", now=NOW)
            op.mark_credentials_revoked(
                job_p1d.retirement_id, evidence="p1d_acl_deny", now=NOW
            )

        denied_svc, denied_codes = connect_service(
            db_p1d, username="lab_restricted", password=restricted_secret
        )
        try:
            from greenhouse_manager.runtime.mqtt_service import PublishMessage

            client = denied_svc.client
            observer = client.on_publish
            original_publish = client.publish
            for _ in range(2):
                assert denied_svc._publish(
                    PublishMessage("gh/test/receipt", b"fixture", qos=1, retain=False)
                )
                denied_svc._publish_thread_local().last_info.wait_for_publish(timeout=4)
            assert denied_codes == [16, 16]
            denied_codes.clear()
            if reuse_mid:
                # Advance only the local MID counter, without network traffic.
                for _ in range(65535 - 2):
                    client._mid_generate()

            def observed_publish(topic, **kwargs):
                if replace_callback and topic.startswith("homeassistant/") and not kwargs["payload"]:
                    client.on_publish = observer
                return original_publish(topic, **kwargs)

            with patch.object(client, "publish", observed_publish):
                denied_svc._process_retirement_jobs()
            assert denied_codes[0] == 135
            assert (
                denied_svc.registration_registry.get_retirement_job(
                    job_p1d.retirement_id
                ).state
                is RetirementState.PENDING
            )
            # Confirm both discovery topics return 0x87 (135) while allowed gh/#
            # topic returns 0x10 (16) on the real Mosquitto 2.1.2 broker.
            assert (
                denied_svc._publish(
                    PublishMessage(
                        topic=f"homeassistant/device/{NODE_ID}/config",
                        payload="",
                        qos=1,
                        retain=True,
                    ),
                    wait_for_ack=True,
                )
                is False
            )
            assert (
                denied_svc._publish(
                    PublishMessage(
                        topic=f"homeassistant/binary_sensor/{NODE_ID}_connectivity/config",
                        payload="",
                        qos=1,
                        retain=True,
                    ),
                    wait_for_ack=True,
                )
                is False
            )
            assert (
                denied_svc._publish(
                    PublishMessage(
                        topic=f"gh/v1/greenhouse/state/{NODE_ID}/availability",
                        payload="",
                        qos=1,
                        retain=True,
                    ),
                    wait_for_ack=True,
                )
                is True
            )
            assert (
                denied_svc._publish(
                    PublishMessage(
                        topic=f"gh/v1/greenhouse/state/{NODE_ID}/telemetry",
                        payload="",
                        qos=1,
                        retain=True,
                    ),
                    wait_for_ack=True,
                )
                is True
            )
            assert denied_codes.count(135) >= 2, f"expected >=2 0x87 codes, got {denied_codes}"
            assert 16 in denied_codes, f"expected 0x10 (16) on allowed unsubscribed topic, got {denied_codes}"
        finally:
            denied_svc.client.disconnect()
            denied_svc.client.loop_stop()
            denied_svc.registration_registry.close()

        # Reopen registry DB -> MUST still be PENDING, and retained discovery STILL visible!
        with RegistrationRegistry(db_p1d) as reopened_check:
            assert (
                reopened_check.get_retirement_job(job_p1d.retirement_id).state
                is RetirementState.PENDING
            )
        remaining_after_deny = snapshot_wildcard("homeassistant/#")
        assert f"homeassistant/device/{NODE_ID}/config" in remaining_after_deny
        assert (
            f"homeassistant/binary_sensor/{NODE_ID}_connectivity/config"
            in remaining_after_deny
        )

        # --- (c) Recovery retry closure: grant cleanup ACL on live broker -> retry
        #     succeeds -> COMPLETED, reopened COMPLETED, wildcard SUBACK == 0 retained ---
        reload_acl = subprocess.run(
            [
                "docker",
                "exec",
                container_name,
                "sh",
                "-c",
                "printf 'user lab_admin\\ntopic readwrite #\\n\\n"
                "user lab_restricted\\ntopic readwrite #\\n' > /tmp/acl.conf && kill -HUP 1",
            ],
            capture_output=True,
            text=True,
            check=True,
        )
        assert reload_acl.returncode == 0
        time.sleep(0.3)

        recovered_svc, recovered_codes = connect_service(
            db_p1d, username="lab_restricted", password=restricted_secret
        )
        try:
            recovered_svc._process_retirement_jobs()
            assert (
                recovered_svc.registration_registry.get_retirement_job(
                    job_p1d.retirement_id
                ).state
                is RetirementState.COMPLETED
            )
            assert recovered_codes and all(
                code in (0x00, 0x10) for code in recovered_codes
            )
        finally:
            recovered_svc.client.disconnect()
            recovered_svc.client.loop_stop()
            recovered_svc.registration_registry.close()

        with RegistrationRegistry(db_p1d) as reopened_done:
            assert (
                reopened_done.get_retirement_job(job_p1d.retirement_id).state
                is RetirementState.COMPLETED
            )
        assert snapshot_wildcard("homeassistant/#") == []
        assert snapshot_wildcard(f"gh/v1/greenhouse/state/{NODE_ID}/#") == []
    finally:
        subprocess.run(["docker", "stop", "-t", "2", container_name], capture_output=True)
        proc.wait(timeout=10)


def test_kf192_puback_owner_transfer_and_single_registration(tmp_path: Path) -> None:
    first, second = [
        ManagerMqttService(Settings(system_id="greenhouse", pairing_db_path=str(tmp_path / name)))
        for name in ("first.db", "second.db")
    ]
    try:
        client = first.client
        for mid in range(1, 11):
            first._ensure_publish_callback_bound(client)
            client.on_publish(client, None, mid, 16, None)
        assert first._puback_sequence == 10

        observed = []
        client.on_publish = lambda *args: observed.append(args[2])
        first._ensure_publish_callback_bound(client)
        second.client = client
        for _ in range(3):
            second._ensure_publish_callback_bound(client)
        client.on_publish(client, None, 11, 0, None)
        assert observed == [11]
        assert first._puback_sequence == 10
        assert second._puback_sequence == 1
    finally:
        if first.registration_registry is not None:
            first.registration_registry.close()
        if second.registration_registry is not None:
            second.registration_registry.close()


@pytest.mark.parametrize("event", ["swap", "swap_back", "duplicate", "wrong_info"])
def test_kf192_ambiguous_puback_defers_cleanup(tmp_path: Path, event: str) -> None:
    import paho.mqtt.client as mqtt

    database, retirement_id = retired_database(tmp_path)
    svc = ManagerMqttService(Settings(system_id="greenhouse", pairing_db_path=str(database)))
    client = svc.client
    svc.registration_registry.mark_credentials_revoked(retirement_id, evidence="test", now=NOW)

    def publish(*args, **kwargs):
        info = mqtt.MQTTMessageInfo(7)
        if event.startswith("swap"):
            svc.client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, protocol=mqtt.MQTTv5)
            if event == "swap_back":
                svc.client = client
        if event == "duplicate":
            client.on_publish(client, None, 7, 135, None)
        if event == "wrong_info":
            client._out_messages[7] = mqtt.MQTTMessage(7)
        client.on_publish(client, None, 7, 16, None)
        info._set_as_published()
        return info

    try:
        with patch.object(client, "publish", side_effect=publish) as send:
            svc._process_retirement_jobs()
        send.assert_called_once()
        assert svc._puback_sequence == {"swap": 0, "duplicate": 2}.get(event, 1)
        assert svc.registration_registry.get_retirement_job(retirement_id).state is RetirementState.PENDING
    finally:
        svc.registration_registry.close()
