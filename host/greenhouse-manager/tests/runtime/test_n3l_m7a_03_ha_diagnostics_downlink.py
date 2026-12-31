from __future__ import annotations

import base64
import json
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

import paho.mqtt.client as mqtt
import pytest

from greenhouse_manager.runtime.config import Settings
from greenhouse_manager.runtime.ha_n3l import (
    HomeAssistantN3lSurface,
    N3lControlError,
    parse_n3l_ha_control_payload,
)
from greenhouse_manager.runtime.mqtt_service import ManagerMqttService
from greenhouse_manager.runtime.n3l_router import (
    GatewayLease,
    LoraNodeRecord,
    N3lRouter,
)
from greenhouse_manager.runtime.n3l_wire import (
    ActionCode,
    CmdAckBody,
    CmdAckStatus,
    CmdReqBody,
    FrameHeader,
    FrameType,
    decode_frame,
    encode_frame,
)
from greenhouse_manager.runtime.registration import RegistrationRegistry
from greenhouse_manager.runtime.service_identity_plan import build_service_identity_plan
from greenhouse_manager.runtime.topics import (
    n3l_gateway_diagnostics_topic,
    n3l_ha_control_subscription,
    n3l_ha_control_topic,
    n3l_node_command_result_topic,
    n3l_node_diagnostics_topic,
    n3l_summary_diagnostics_topic,
    parse_n3l_ha_control_topic,
)

SYSTEM_ID = "gh_m7a03_01"
GW_ID = "gw_n3l_01"
NODE_CTRL = "node_ctrl_01"
NODE_SENS = "node_sens_01"
GW_SHORT = 1
CTRL_SHORT = 2
SENS_SHORT = 3
CTRL_KEY = bytes.fromhex(
    "101112131415161718191a1b1c1d1e1f202122232425262728292a2b2c2d2e2f"
)
SENS_KEY = bytes.fromhex(
    "303132333435363738393a3b3c3d3e3f404142434445464748494a4b4c4d4e4f"
)
CLUSTER_KEY = bytes.fromhex(
    "505152535455565758595a5b5c5d5e5f606162636465666768696a6b6c6d6e6f"
)
NOW = datetime(2026, 12, 22, 12, 0, 0, tzinfo=UTC)


def _seed_n3l_db(db_path: Path, *, now: datetime = NOW) -> None:
    router = N3lRouter(system_id=SYSTEM_ID, state_db_path=db_path, ts1_cooldown_s=15)
    try:
        router.register_gateway_lease(
            GatewayLease(
                gateway_id=GW_ID,
                system_id=SYSTEM_ID,
                short_addr=GW_SHORT,
                expires_at=now + timedelta(days=7),
            )
        )
        router.register_node(
            LoraNodeRecord(
                node_id=NODE_CTRL,
                lora_short_addr=CTRL_SHORT,
                lora_role="control_mains",
                lora_key_epoch=1,
                node_root_key=CTRL_KEY,
                last_boot_id=5,
            )
        )
        router.register_node(
            LoraNodeRecord(
                node_id=NODE_SENS,
                lora_short_addr=SENS_SHORT,
                lora_role="sensor_battery",
                lora_key_epoch=1,
                node_root_key=SENS_KEY,
                last_boot_id=3,
            )
        )
        router.bind_node_path(node_id=NODE_CTRL, gateway_id=GW_ID, path_version=1, now=now)
        router.bind_node_path(node_id=NODE_SENS, gateway_id=GW_ID, path_version=1, now=now)
    finally:
        router.close()


def _heartbeat_msg(
    *,
    system_id: str = SYSTEM_ID,
    gateway_id: str = GW_ID,
    short_addr: int = GW_SHORT,
    children: list[str] | None = None,
) -> SimpleNamespace:
    return SimpleNamespace(
        topic=f"gh/v1/{system_id}/ingress/gateway/{gateway_id}/status",
        payload=json.dumps(
            {
                "schema": "gh.lora.gw-status/1",
                "gateway_id": gateway_id,
                "short_addr": short_addr,
                "uptime_s": 300,
                "accepting_nodes": True,
                "mains_powered": True,
                "radio_healthy": True,
                "active_children": children if children is not None else [NODE_CTRL, NODE_SENS],
                "tx_queue_depth": 1,
                "dropped_frames": 2,
                "fw_version": "n3l-gw-1.0.0",
            }
        ).encode("utf-8"),
        qos=1,
        retain=False,
    )


def _control_msg(
    node_id: str,
    payload: dict[str, object] | bytes,
    *,
    system_id: str = SYSTEM_ID,
    qos: int = 1,
    retain: bool = False,
) -> SimpleNamespace:
    raw = (
        payload
        if isinstance(payload, bytes)
        else json.dumps(payload, separators=(",", ":")).encode("utf-8")
    )
    return SimpleNamespace(
        topic=n3l_ha_control_topic(system_id, node_id),
        payload=raw,
        qos=qos,
        retain=retain,
    )


def _close_service(service: ManagerMqttService) -> None:
    if service._owned_n3l_replay_registry is not None:
        service._owned_n3l_replay_registry.close()  # type: ignore[attr-defined]
    if service._owned_n3l_router is not None:
        service._owned_n3l_router.close()
    if service.registration_registry is not None:
        service.registration_registry.close()


def test_n3l_ha_topics_and_control_payload_parser_fail_closed() -> None:
    parsed = parse_n3l_ha_control_topic(n3l_ha_control_topic(SYSTEM_ID, NODE_CTRL))
    assert parsed.system_id == SYSTEM_ID
    assert parsed.node_id == NODE_CTRL
    assert n3l_ha_control_subscription(SYSTEM_ID) == f"gh/v1/{SYSTEM_ID}/control/n3l/node/+/command"

    req = parse_n3l_ha_control_payload(b'{"action":"noop_ping","request_id":"r-1","window_s":5}')
    assert req.action == "noop_ping"
    assert req.request_id == "r-1"
    assert req.window_s == 5

    ts_req = parse_n3l_ha_control_payload(b'{"action":"time_sync"}')
    assert ts_req.action == "time_sync"

    relay_req = parse_n3l_ha_control_payload(
        b'{"action":"relay_set","channel":2,"state":true,"window_s":10}'
    )
    assert relay_req.action == "relay_set"
    assert relay_req.channel == 2
    assert relay_req.state is True

    # Negative cases fail closed.
    for bad in (
        b"not-json",
        b"[]",
        b"{}",
        b'{"action":"reboot"}',
        b'{"action":"noop_ping","extra":"bad"}',
        b'{"action":"noop_ping","window_s":0}',
        b'{"action":"noop_ping","window_s":11}',
        b'{"action":"relay_set","channel":16,"state":true}',
        b'{"action":"relay_set","channel":0,"state":"on"}',
        b'{"action":"noop_ping","request_id":"' + (b"x" * 1025) + b'"}',
    ):
        with pytest.raises(N3lControlError):
            parse_n3l_ha_control_payload(bad)


def test_default_off_n3l_publishes_nothing_and_does_not_enable_ha_surface() -> None:
    service = ManagerMqttService(Settings(system_id=SYSTEM_ID))
    try:
        assert service.n3l_ingress is None
        assert service.ha_n3l is None
        client = Mock()
        client.subscribe.return_value = (mqtt.MQTT_ERR_SUCCESS, 1)
        service._on_connect(client, None, None, SimpleNamespace(is_failure=False), None)
        subscribed = [call.args[0] for call in client.subscribe.call_args_list]
        assert n3l_ha_control_subscription(SYSTEM_ID) not in subscribed
    finally:
        _close_service(service)

    # Even when n3l_enabled=True, HA N3-L diagnostics remains opt-in (M6 zero-new-entity default).
    service_n3l = ManagerMqttService(Settings(system_id=SYSTEM_ID, n3l_enabled=True))
    try:
        assert service_n3l.n3l_ingress is not None
        assert service_n3l.ha_n3l is None
    finally:
        _close_service(service_n3l)


def test_readonly_ha_diagnostics_publishes_secret_free_discovery_and_deduplicates(
    tmp_path: Path,
) -> None:
    db_path = tmp_path / "n3l-state.sqlite3"
    key_file = tmp_path / "cluster.key"
    key_file.write_bytes(CLUSTER_KEY)
    _seed_n3l_db(db_path, now=datetime.now(UTC))

    service = ManagerMqttService(
        Settings(
            system_id=SYSTEM_ID,
            n3l_enabled=True,
            n3l_state_db_path=str(db_path),
            n3l_cluster_link_key_file=str(key_file),
            n3l_ha_diagnostics_enabled=True,
            n3l_ha_control_enabled=False,
        )
    )
    try:
        published: list[object] = []
        service._publish = Mock(side_effect=lambda msg, **kw: published.append(msg) or True)  # type: ignore[method-assign]
        client = Mock()
        client.subscribe.return_value = (mqtt.MQTT_ERR_SUCCESS, 1)

        # On connect: read-only diagnostics published, NO control subscription!
        service._on_connect(client, None, None, SimpleNamespace(is_failure=False), None)
        subscribed = [call.args[0] for call in client.subscribe.call_args_list]
        assert n3l_ha_control_subscription(SYSTEM_ID) not in subscribed

        # Gateway heartbeat refreshes diagnostics online state.
        service._on_message(client, None, _heartbeat_msg())

        by_topic = {m.topic: m.payload for m in published}
        assert f"homeassistant/device/n3l_gw_{GW_ID}/config" in by_topic
        assert n3l_gateway_diagnostics_topic(SYSTEM_ID, GW_ID) in by_topic
        assert f"homeassistant/device/{NODE_CTRL}_n3l/config" in by_topic
        assert n3l_node_diagnostics_topic(SYSTEM_ID, NODE_CTRL) in by_topic
        assert n3l_summary_diagnostics_topic(SYSTEM_ID) in by_topic

        # Strictly read-only: NO command_topic or button components anywhere!
        node_disc = by_topic[f"homeassistant/device/{NODE_CTRL}_n3l/config"]
        assert node_disc["device"]["identifiers"] == [f"gh_{SYSTEM_ID}_{NODE_CTRL}"]
        assert "command_topic" not in json.dumps(node_disc)
        assert not any(c.get("p") == "button" for c in node_disc["components"].values())

        # Strictly secret-free!
        all_text = json.dumps(by_topic)
        assert CTRL_KEY.hex() not in all_text
        assert SENS_KEY.hex() not in all_text
        assert CLUSTER_KEY.hex() not in all_text
        assert "frame_b64" not in all_text

        gw_state = by_topic[n3l_gateway_diagnostics_topic(SYSTEM_ID, GW_ID)]
        assert gw_state["online"] is True
        assert gw_state["radio_healthy"] is True
        assert gw_state["lease_state"] == "active"
        assert gw_state["tx_queue_depth"] == 1
        assert gw_state["dropped_frames"] == 2

        node_state = by_topic[n3l_node_diagnostics_topic(SYSTEM_ID, NODE_CTRL)]
        assert node_state["active_gateway_id"] == GW_ID
        assert node_state["path_version"] == 1
        assert node_state["lora_role"] == "control_mains"

        # Hash deduplication: calling publish again with unchanged state emits 0 messages.
        published.clear()
        service._publish_n3l_diagnostics()
        assert published == []

        # Control message while n3l_ha_control_enabled=False MUST be rejected with zero TX!
        service._on_message(client, None, _control_msg(NODE_CTRL, {"action": "noop_ping"}))
        assert not any(m.topic.endswith("/tx") for m in published)
    finally:
        _close_service(service)


def test_controlled_downlink_level2_allows_ping_and_ts1_but_blocks_relay(
    tmp_path: Path,
) -> None:
    db_path = tmp_path / "n3l-state.sqlite3"
    _seed_n3l_db(db_path, now=datetime.now(UTC))

    service = ManagerMqttService(
        Settings(
            system_id=SYSTEM_ID,
            n3l_enabled=True,
            n3l_state_db_path=str(db_path),
            n3l_ha_control_enabled=True,
            n3l_ha_relay_control_enabled=False,
        )
    )
    try:
        published: list[object] = []
        service._publish = Mock(side_effect=lambda msg, **kw: published.append(msg) or True)  # type: ignore[method-assign]
        client = Mock()
        client.subscribe.return_value = (mqtt.MQTT_ERR_SUCCESS, 1)

        service._on_connect(client, None, None, SimpleNamespace(is_failure=False), None)
        subscribed = [call.args[0] for call in client.subscribe.call_args_list]
        assert n3l_ha_control_subscription(SYSTEM_ID) in subscribed

        # Node discovery exposes diagnostic buttons when control is enabled.
        node_disc = next(
            m.payload
            for m in published
            if m.topic == f"homeassistant/device/{NODE_CTRL}_n3l/config"
        )
        assert node_disc["components"]["lora_noop_ping"]["p"] == "button"
        assert node_disc["components"]["lora_time_sync"]["p"] == "button"
        assert node_disc["components"]["lora_noop_ping"]["retain"] is False

        service._on_message(client, None, _heartbeat_msg())
        published.clear()

        # 1. Retained control message -> REJECTED!
        service._on_message(
            client, None, _control_msg(NODE_CTRL, {"action": "noop_ping"}, retain=True)
        )
        assert not any(m.topic.endswith("/tx") for m in published)
        res_retained = next(
            m.payload
            for m in published
            if m.topic == n3l_node_command_result_topic(SYSTEM_ID, NODE_CTRL)
        )
        assert res_retained["status"] == "rejected"
        assert res_retained["code"] == "n3l_control_retained_rejected"
        published.clear()

        # 2. Non-QoS1 control message -> REJECTED!
        service._on_message(
            client, None, _control_msg(NODE_CTRL, {"action": "noop_ping"}, qos=0)
        )
        assert not any(m.topic.endswith("/tx") for m in published)
        published.clear()

        # 3. relay_set while n3l_ha_relay_control_enabled=False -> REJECTED!
        service._on_message(
            client,
            None,
            _control_msg(NODE_CTRL, {"action": "relay_set", "channel": 0, "state": True}),
        )
        assert not any(m.topic.endswith("/tx") for m in published)
        res_relay = next(
            m.payload
            for m in published
            if m.topic == n3l_node_command_result_topic(SYSTEM_ID, NODE_CTRL)
        )
        assert res_relay["status"] == "rejected"
        assert res_relay["code"] == "relay_control_disabled"
        published.clear()

        # 4. Valid noop_ping -> dispatches signed CMD_REQ to out/gateway/{gw}/tx!
        service._on_message(
            client,
            None,
            _control_msg(NODE_CTRL, {"action": "noop_ping", "request_id": "ping-1"}),
        )
        tx_msgs = [m for m in published if m.topic == f"gh/v1/{SYSTEM_ID}/out/gateway/{GW_ID}/tx"]
        assert len(tx_msgs) == 1
        assert tx_msgs[0].retain is False
        assert tx_msgs[0].payload["kind"] == "cmd_req"
        decoded = decode_frame(
            base64.b64decode(tx_msgs[0].payload["frame_b64"]),
            system_id=SYSTEM_ID,
            root_key=CTRL_KEY,
        )
        assert isinstance(decoded.body, CmdReqBody)
        assert decoded.body.action_code == int(ActionCode.NOOP_PING)

        res_ping = next(
            m.payload
            for m in published
            if m.topic == n3l_node_command_result_topic(SYSTEM_ID, NODE_CTRL)
        )
        assert res_ping["status"] == "dispatched"
        assert res_ping["request_id"] == "ping-1"
        assert res_ping["cmd_id"] == 1
        published.clear()

        # 5. Second concurrent noop_ping while cmd_id=1 is pending -> command_in_flight!
        service._on_message(
            client,
            None,
            _control_msg(NODE_CTRL, {"action": "noop_ping", "request_id": "ping-2"}),
        )
        assert not any(m.topic.endswith("/tx") for m in published)
        res_busy = next(
            m.payload
            for m in published
            if m.topic == n3l_node_command_result_topic(SYSTEM_ID, NODE_CTRL)
        )
        assert res_busy["status"] == "rejected"
        assert res_busy["code"] == "command_in_flight"
        published.clear()

        # 6. Valid time_sync -> dispatches signed TS1; immediate repeat suppressed by cooldown!
        service._on_message(
            client,
            None,
            _control_msg(NODE_CTRL, {"action": "time_sync", "request_id": "ts-1"}),
        )
        tx_ts = [m for m in published if m.topic == f"gh/v1/{SYSTEM_ID}/out/gateway/{GW_ID}/tx"]
        assert len(tx_ts) == 1
        assert tx_ts[0].payload["kind"] == "time_sync"
        published.clear()

        service._on_message(
            client,
            None,
            _control_msg(NODE_CTRL, {"action": "time_sync", "request_id": "ts-2"}),
        )
        assert not any(m.topic.endswith("/tx") for m in published)
        res_cd = next(
            m.payload
            for m in published
            if m.topic == n3l_node_command_result_topic(SYSTEM_ID, NODE_CTRL)
        )
        assert res_cd["status"] == "cooldown_suppressed"
    finally:
        _close_service(service)


def test_controlled_downlink_level3_relay_set_enforces_role_and_tracks_ack(
    tmp_path: Path,
) -> None:
    db_path = tmp_path / "n3l-state.sqlite3"
    _seed_n3l_db(db_path, now=datetime.now(UTC))

    service = ManagerMqttService(
        Settings(
            system_id=SYSTEM_ID,
            n3l_enabled=True,
            n3l_state_db_path=str(db_path),
            n3l_ha_control_enabled=True,
            n3l_ha_relay_control_enabled=True,
        )
    )
    try:
        published: list[object] = []
        service._publish = Mock(side_effect=lambda msg, **kw: published.append(msg) or True)  # type: ignore[method-assign]
        client = Mock()
        service._on_message(client, None, _heartbeat_msg())
        published.clear()

        # Battery sensor node MUST reject relay_set!
        service._on_message(
            client,
            None,
            _control_msg(NODE_SENS, {"action": "relay_set", "channel": 0, "state": True}),
        )
        assert not any(m.topic.endswith("/tx") for m in published)
        res_sens = next(
            m.payload
            for m in published
            if m.topic == n3l_node_command_result_topic(SYSTEM_ID, NODE_SENS)
        )
        assert res_sens["status"] == "rejected"
        assert res_sens["code"] == "node_role_not_control_capable"
        published.clear()

        # Mains control node accepts relay_set and dispatches exact 2-byte args!
        service._on_message(
            client,
            None,
            _control_msg(
                NODE_CTRL,
                {"action": "relay_set", "channel": 1, "state": True, "request_id": "rel-1"},
            ),
        )
        tx = next(m for m in published if m.topic == f"gh/v1/{SYSTEM_ID}/out/gateway/{GW_ID}/tx")
        decoded = decode_frame(
            base64.b64decode(tx.payload["frame_b64"]),
            system_id=SYSTEM_ID,
            root_key=CTRL_KEY,
        )
        assert isinstance(decoded.body, CmdReqBody)
        assert decoded.body.action_code == int(ActionCode.RELAY_SET)
        assert decoded.body.args == b"\x01\x01"
        published.clear()

        # Simulate node returning CMD_ACK(EXEC_OK) -> node diagnostics updates last_cmd_status!
        ack_frame = encode_frame(
            system_id=SYSTEM_ID,
            root_key=CTRL_KEY,
            header=FrameHeader(
                frame_type=FrameType.CMD_ACK,
                flags=0,
                src_short=CTRL_SHORT,
                dst_short=GW_SHORT,
                key_epoch=1,
                boot_id=5,
                seq=1,
            ),
            body=CmdAckBody(
                path_version=1,
                status=CmdAckStatus.EXEC_OK,
                executed_unix_s=int(datetime.now(UTC).timestamp()),
                cmd_high_water=1,
                effect_count=1,
            ),
        )
        ack_msg = SimpleNamespace(
            topic=f"gh/v1/{SYSTEM_ID}/ingress/gateway/{GW_ID}/{NODE_CTRL}/frame",
            payload=json.dumps(
                {
                    "schema": "gh.lora.frame/1",
                    "gateway_id": GW_ID,
                    "node_id": NODE_CTRL,
                    "rx_ts_ms": 1766397600500,
                    "rssi_dbm": -71,
                    "channel": 23,
                    "frame_b64": base64.b64encode(ack_frame).decode("ascii"),
                }
            ).encode("utf-8"),
            qos=1,
            retain=False,
        )
        service._on_message(client, None, ack_msg)
        node_diag = next(
            m.payload
            for m in published
            if m.topic == n3l_node_diagnostics_topic(SYSTEM_ID, NODE_CTRL)
        )
        assert node_diag["in_flight_cmd_id"] is None
        assert node_diag["last_cmd_status"] == "exec_ok"
    finally:
        _close_service(service)


def test_retirement_publishes_ha_n3l_tombstones_and_blocks_downlink(tmp_path: Path) -> None:
    reg_db = tmp_path / "registration.sqlite3"
    n3l_db = tmp_path / "n3l-state.sqlite3"
    now = datetime.now(UTC)
    _seed_n3l_db(n3l_db, now=now)

    with RegistrationRegistry(reg_db) as reg:
        reg.observe_hello(
            {
                "schema": "gh.pair.hello/1",
                "pairing_id": "11111111-1111-4111-8111-111111111111",
                "hardware_id": "ghw-c6-111111111111",
                "model": "greenhouse-lora-c6",
                "fw_version": "n3l-1.0",
                "node_nonce": "MDEyMzQ1Njc4OWFiY2RlZjAxMjM0NTY3ODlhYmNkZWY",
                "capabilities": ["mqtt-runtime-credentials", "lora-control-mains"],
                "sent_at_ms": 1000,
            },
            now=now,
        )
        reg.approve(
            "ghw-c6-111111111111",
            "11111111-1111-4111-8111-111111111111",
            node_id=NODE_CTRL,
            now=now,
        )
        reg.set_lora_profile(
            "ghw-c6-111111111111",
            lora_short_addr=CTRL_SHORT,
            lora_role="control_mains",
            lora_key_epoch=1,
            lora_gateway_id=GW_ID,
        )
        job = reg.retire("ghw-c6-111111111111", system_id=SYSTEM_ID, now=now)
        reg.mark_credentials_revoked(job.retirement_id, evidence="test")

    service = ManagerMqttService(
        Settings(
            system_id=SYSTEM_ID,
            pairing_intake_enabled=True,
            pairing_db_path=str(reg_db),
            n3l_enabled=True,
            n3l_state_db_path=str(n3l_db),
            n3l_ha_control_enabled=True,
        )
    )
    try:
        published: list[object] = []
        service._publish = Mock(side_effect=lambda msg, **kw: published.append(msg) or True)  # type: ignore[method-assign]
        service._process_retirement_jobs()

        tombstone_topics = {
            m.topic for m in published if m.payload == b"" and m.retain is True
        }
        assert f"homeassistant/device/{NODE_CTRL}_n3l/config" in tombstone_topics
        assert n3l_node_diagnostics_topic(SYSTEM_ID, NODE_CTRL) in tombstone_topics
        assert n3l_node_command_result_topic(SYSTEM_ID, NODE_CTRL) in tombstone_topics
        assert f"homeassistant/device/n3l_gw_{GW_ID}/config" in tombstone_topics
        assert n3l_gateway_diagnostics_topic(SYSTEM_ID, GW_ID) in tombstone_topics

        # Post-retirement control attempt MUST fail closed with zero TX!
        published.clear()
        service._on_message(Mock(), None, _control_msg(NODE_CTRL, {"action": "noop_ping"}))
        assert not any(m.topic.endswith("/tx") for m in published)
    finally:
        _close_service(service)


def test_service_identity_plan_opt_in_n3l_control_acls_preserve_s20_defaults() -> None:
    default_mgr = build_service_identity_plan(
        system_id=SYSTEM_ID, service="manager", generation=1
    )
    default_ha = build_service_identity_plan(
        system_id=SYSTEM_ID, service="homeassistant", generation=1
    )
    assert len(default_mgr.acls) == 31
    assert len(default_ha.acls) == 10

    opt_mgr = build_service_identity_plan(
        system_id=SYSTEM_ID,
        service="manager",
        generation=1,
        include_n3l_gateway_acls=True,
        include_n3l_control_acls=True,
    )
    opt_ha = build_service_identity_plan(
        system_id=SYSTEM_ID,
        service="homeassistant",
        generation=1,
        include_n3l_control_acls=True,
    )
    control_pattern = n3l_ha_control_subscription(SYSTEM_ID)
    assert any(
        acl.acl_type == "subscribePattern" and acl.topic == control_pattern and acl.allow
        for acl in opt_mgr.acls
    )
    assert any(
        acl.acl_type == "publishClientSend" and acl.topic == control_pattern and acl.allow
        for acl in opt_ha.acls
    )


def test_gateway_offline_transition_emits_updated_ha_diagnostics() -> None:
    router = N3lRouter(system_id=SYSTEM_ID)
    router.register_gateway_lease(
        GatewayLease(
            gateway_id=GW_ID,
            system_id=SYSTEM_ID,
            short_addr=GW_SHORT,
            expires_at=NOW + timedelta(days=1),
        )
    )
    router.record_gateway_heartbeat(
        system_id=SYSTEM_ID,
        gateway_id=GW_ID,
        short_addr=GW_SHORT,
        uptime_s=100,
        accepting_nodes=True,
        mains_powered=True,
        radio_healthy=True,
        active_children=(NODE_CTRL,),
        now=NOW,
    )
    surface = HomeAssistantN3lSurface(system_id=SYSTEM_ID)
    msgs_online = surface.messages_for_snapshot(router.diagnostics_snapshot(now=NOW))
    gw_online = next(
        m.payload
        for m in msgs_online
        if m.topic == n3l_gateway_diagnostics_topic(SYSTEM_ID, GW_ID)
    )
    assert gw_online["online"] is True

    # 50s later (>45s timeout) -> surface emits updated offline diagnostic state!
    msgs_offline = surface.messages_for_snapshot(
        router.diagnostics_snapshot(now=NOW + timedelta(seconds=50))
    )
    gw_offline = next(
        m.payload
        for m in msgs_offline
        if m.topic == n3l_gateway_diagnostics_topic(SYSTEM_ID, GW_ID)
    )
    assert gw_offline["online"] is False
