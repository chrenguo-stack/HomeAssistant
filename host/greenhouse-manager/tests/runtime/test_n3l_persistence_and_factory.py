from __future__ import annotations

import base64
import json
import sqlite3
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from typing import Any
from unittest.mock import Mock

import paho.mqtt.client as mqtt
import pytest

from greenhouse_manager.runtime.config import Settings
from greenhouse_manager.runtime.n3l_router import (
    GatewayLease,
    LoraNodeRecord,
    N3lRouter,
)
from greenhouse_manager.runtime.n3l_store import (
    MAX_UINT32,
    N3lSqliteStore,
    N3lStorageError,
)
from greenhouse_manager.runtime.n3l_wire import (
    ActionCode,
    CmdAckBody,
    CmdAckStatus,
    FrameHeader,
    FrameType,
    HandoverBody,
    HandoverReason,
    MetricQuality,
    TelemBody,
    TelemMetric,
    decode_frame,
    encode_frame,
    telem_to_canonical_payload,
)
from greenhouse_manager.runtime.n3w_manager_runtime_wiring import build_manager_mqtt_service

SYSTEM_ID = "gh_lab_01"
GW1_ID = "gw_lab_01"
GW2_ID = "gw_lab_02"
NODE_ID = "node_lab_02"
GW1_SHORT = 1
NODE_SHORT = 2
GW2_SHORT = 3
NODE_ROOT_KEY = bytes.fromhex(
    "000102030405060708090a0b0c0d0e0f101112131415161718191a1b1c1d1e1f"
)
CLUSTER_LINK_KEY = bytes.fromhex(
    "a0a1a2a3a4a5a6a7a8a9aaabacadaeafb0b1b2b3b4b5b6b7b8b9babbbcbdbebf"
)
BASE_TIME = datetime(2026, 12, 20, 12, 0, 0, tzinfo=UTC)


def _gw_status_bytes(gateway_id: str, short_addr: int, children: list[str]) -> bytes:
    return json.dumps(
        {
            "schema": "gh.lora.gw-status/1",
            "gateway_id": gateway_id,
            "short_addr": short_addr,
            "uptime_s": 120,
            "accepting_nodes": True,
            "mains_powered": True,
            "radio_healthy": True,
            "active_children": children,
            "tx_queue_depth": 0,
            "dropped_frames": 0,
            "fw_version": "n3l-m6-dev",
        }
    ).encode("utf-8")


def _frame_envelope_bytes(gateway_id: str, node_id: str, raw_frame: bytes) -> bytes:
    return json.dumps(
        {
            "schema": "gh.lora.frame/1",
            "gateway_id": gateway_id,
            "node_id": node_id,
            "rx_ts_ms": 1766232000123,
            "rssi_dbm": -72,
            "channel": 23,
            "frame_b64": base64.b64encode(raw_frame).decode("ascii"),
        }
    ).encode("utf-8")


def _seed_router_db(db_path: Path, *, now: datetime = BASE_TIME) -> None:
    router = N3lRouter(system_id=SYSTEM_ID, state_db_path=db_path, ts1_cooldown_s=1)
    try:
        router.register_gateway_lease(
            GatewayLease(
                gateway_id=GW1_ID,
                system_id=SYSTEM_ID,
                short_addr=GW1_SHORT,
                expires_at=now + timedelta(days=7),
            )
        )
        router.register_gateway_lease(
            GatewayLease(
                gateway_id=GW2_ID,
                system_id=SYSTEM_ID,
                short_addr=GW2_SHORT,
                expires_at=now + timedelta(days=7),
            )
        )
        router.register_node(
            LoraNodeRecord(
                node_id=NODE_ID,
                lora_short_addr=NODE_SHORT,
                lora_role="control_mains",
                lora_key_epoch=1,
                node_root_key=NODE_ROOT_KEY,
                last_boot_id=1,
            )
        )
        router.bind_node_path(
            node_id=NODE_ID,
            gateway_id=GW1_ID,
            path_version=1,
            now=now,
        )
    finally:
        router.close()


def _heartbeat(router: N3lRouter, gw_id: str, short_addr: int, now: datetime) -> None:
    hb = router.record_gateway_heartbeat(
        system_id=SYSTEM_ID,
        gateway_id=gw_id,
        short_addr=short_addr,
        uptime_s=100,
        accepting_nodes=True,
        mains_powered=True,
        radio_healthy=True,
        active_children=(NODE_ID,),
        tx_queue_depth=0,
        dropped_frames=0,
        fw_version="n3l-m6-dev",
        now=now,
    )
    assert hb.status == "accepted"


def test_kf183_sqlite_persists_sequences_routes_and_inflight_across_restarts(
    tmp_path: Path,
) -> None:
    db_path = tmp_path / "n3l_state.sqlite3"
    _seed_router_db(db_path)

    # Zero-byte node_root_key MUST be rejected fail-closed.
    r0 = N3lRouter(system_id=SYSTEM_ID, state_db_path=db_path, ts1_cooldown_s=1)
    try:
        with pytest.raises(ValueError, match="all-zero"):
            r0.register_node(
                LoraNodeRecord(
                    node_id="node_zero",
                    lora_short_addr=9,
                    lora_role="control_mains",
                    lora_key_epoch=1,
                    node_root_key=b"\x00" * 32,
                )
            )

        _heartbeat(r0, GW1_ID, GW1_SHORT, BASE_TIME)

        # Issue cmd_id=1 + settle it, then issue cmd_id=2 and leave it in-flight.
        d1 = r0.dispatch_command(
            node_id=NODE_ID,
            action_code=ActionCode.NOOP_PING,
            args=b"",
            window_s=10,
            now=BASE_TIME,
        )
        assert d1.status == "dispatched" and d1.command is not None and d1.command.cmd_id == 1

        ack1 = r0.handle_cmd_ack(
            gateway_id=GW1_ID,
            node_id=NODE_ID,
            header=FrameHeader(
                frame_type=FrameType.CMD_ACK,
                flags=0,
                src_short=NODE_SHORT,
                dst_short=GW1_SHORT,
                key_epoch=1,
                boot_id=1,
                seq=1,
            ),
            body=CmdAckBody(
                path_version=1,
                status=CmdAckStatus.EXEC_OK,
                executed_unix_s=int(BASE_TIME.timestamp()) + 1,
                cmd_high_water=1,
                effect_count=1,
            ),
            now=BASE_TIME + timedelta(seconds=1),
        )
        assert ack1.status == "accepted"

        t2 = BASE_TIME + timedelta(seconds=2)
        d2 = r0.dispatch_command(
            node_id=NODE_ID,
            action_code=ActionCode.RELAY_SET,
            args=b"\x01",
            window_s=10,
            now=t2,
        )
        assert d2.status == "dispatched" and d2.command is not None and d2.command.cmd_id == 2
        orig_expires = d2.command.expires_unix_s

        ts1 = r0.issue_time_sync(node_id=NODE_ID, now=BASE_TIME)
        assert ts1.status == "issued" and ts1.sync_seq == 1
        ts2 = r0.issue_time_sync(node_id=NODE_ID, now=BASE_TIME + timedelta(seconds=2))
        assert ts2.status == "issued" and ts2.sync_seq == 2
    finally:
        r0.close()

    # Restart #1: rebuild N3lRouter strictly from SQLite DB.
    r1 = N3lRouter(system_id=SYSTEM_ID, state_db_path=db_path, ts1_cooldown_s=1)
    try:
        # Pending cmd_id=2 MUST survive restart with original expires_unix_s (not extended).
        pending = r1.get_in_flight_command(NODE_ID)
        assert pending is not None
        assert pending.cmd_id == 2
        assert pending.status == "pending"
        assert pending.expires_unix_s == orig_expires

        _heartbeat(r1, GW1_ID, GW1_SHORT, BASE_TIME + timedelta(seconds=5))

        # Cannot dispatch overlapping command while cmd_id=2 is still pending.
        blocked = r1.dispatch_command(
            node_id=NODE_ID,
            action_code=ActionCode.NOOP_PING,
            now=BASE_TIME + timedelta(seconds=5),
        )
        assert blocked.status == "rejected" and blocked.code == "command_in_flight"

        # Late ACK after restart settles persisted cmd_id=2 cleanly.
        ack2 = r1.handle_cmd_ack(
            gateway_id=GW1_ID,
            node_id=NODE_ID,
            header=FrameHeader(
                frame_type=FrameType.CMD_ACK,
                flags=0,
                src_short=NODE_SHORT,
                dst_short=GW1_SHORT,
                key_epoch=1,
                boot_id=1,
                seq=2,
            ),
            body=CmdAckBody(
                path_version=1,
                status=CmdAckStatus.EXEC_OK,
                executed_unix_s=int((BASE_TIME + timedelta(seconds=6)).timestamp()),
                cmd_high_water=2,
                effect_count=2,
            ),
            now=BASE_TIME + timedelta(seconds=6),
        )
        assert ack2.status == "accepted"
        assert r1.get_in_flight_command(NODE_ID) is None

        # Next cmd_id MUST be 3 and next sync_seq MUST be 3 (never reset to 1!).
        d3 = r1.dispatch_command(
            node_id=NODE_ID,
            action_code=ActionCode.NOOP_PING,
            now=BASE_TIME + timedelta(seconds=7),
        )
        assert d3.status == "dispatched" and d3.command is not None and d3.command.cmd_id == 3

        ts3 = r1.issue_time_sync(node_id=NODE_ID, now=BASE_TIME + timedelta(seconds=7))
        assert ts3.status == "issued" and ts3.sync_seq == 3
    finally:
        r1.close()

    # Restart #2: verify cmd_id=2 remained settled and MAX_UINT32 exhausts fail-closed.
    with sqlite3.connect(db_path) as conn:
        conn.execute(
            "UPDATE n3l_sequences SET high_water = ? WHERE system_id = ? AND node_id = ?",
            (MAX_UINT32, SYSTEM_ID, NODE_ID),
        )
        conn.commit()

    r2 = N3lRouter(system_id=SYSTEM_ID, state_db_path=db_path, ts1_cooldown_s=1)
    try:
        cmd2 = r2.get_command(NODE_ID, 2)
        assert cmd2 is not None and cmd2.status == "exec_ok"
        _heartbeat(r2, GW1_ID, GW1_SHORT, BASE_TIME + timedelta(seconds=25))

        # Expire cmd_id=3 naturally, then attempt cmd_id=MAX_UINT32+1 -> sequence_exhausted.
        exhausted_cmd = r2.dispatch_command(
            node_id=NODE_ID,
            action_code=ActionCode.NOOP_PING,
            now=BASE_TIME + timedelta(seconds=25),
        )
        assert exhausted_cmd.status == "rejected"
        assert exhausted_cmd.code == "sequence_exhausted"

        exhausted_ts = r2.issue_time_sync(
            node_id=NODE_ID, now=BASE_TIME + timedelta(seconds=25)
        )
        assert exhausted_ts.status == "rejected"
        assert exhausted_ts.code == "sequence_exhausted"
    finally:
        r2.close()


def test_kf183_storage_error_fails_closed_without_tx(tmp_path: Path) -> None:
    db_path = tmp_path / "broken_n3l.sqlite3"
    _seed_router_db(db_path)
    store = N3lSqliteStore(db_path)
    router = N3lRouter(system_id=SYSTEM_ID, store=store, ts1_cooldown_s=0)
    _heartbeat(router, GW1_ID, GW1_SHORT, BASE_TIME)

    # Close underlying SQLite connection to simulate durable storage failure.
    store.close()
    res_cmd = router.dispatch_command(
        node_id=NODE_ID,
        action_code=ActionCode.NOOP_PING,
        now=BASE_TIME,
    )
    assert res_cmd.status == "rejected"
    assert res_cmd.code == "storage_error"
    assert res_cmd.tx is None

    res_ts = router.issue_time_sync(node_id=NODE_ID, now=BASE_TIME)
    assert res_ts.status == "rejected"
    assert res_ts.code == "storage_error"
    assert res_ts.tx is None


def test_kf181_formal_factory_bootstrap_end_to_end_and_restart(tmp_path: Path) -> None:
    db_path = tmp_path / "n3l_state.sqlite3"
    replay_path = tmp_path / "n3l_replay.sqlite3"
    key_file = tmp_path / "cluster_link.key"
    _seed_router_db(db_path, now=datetime.now(UTC))

    # 1. All-zero cluster link key file MUST fail closed during factory boot.
    bad_key_file = tmp_path / "zero.key"
    bad_key_file.write_text("00" * 32 + "\n", encoding="utf-8")
    with pytest.raises(ValueError, match="all-zero"):
        build_manager_mqtt_service(
            Settings(
                system_id=SYSTEM_ID,
                n3l_enabled=True,
                n3l_state_db_path=str(db_path),
                n3l_replay_db_path=str(replay_path),
                n3l_cluster_link_key_file=str(bad_key_file),
            )
        )

    # 2. Boot formal Manager service via build_manager_mqtt_service with ZERO manual injection.
    key_file.write_text(CLUSTER_LINK_KEY.hex() + "\n", encoding="utf-8")
    service = build_manager_mqtt_service(
        Settings(
            system_id=SYSTEM_ID,
            n3l_enabled=True,
            n3l_state_db_path=str(db_path),
            n3l_replay_db_path=str(replay_path),
            n3l_cluster_link_key_file=str(key_file),
        )
    )
    published: list[tuple[str, bytes]] = []

    def _fake_publish(topic: str, payload: bytes, qos: int = 1, retain: bool = False):
        published.append((topic, payload))
        return SimpleNamespace(rc=mqtt.MQTT_ERR_SUCCESS, is_published=lambda: True)

    service.client.publish = Mock(side_effect=_fake_publish)
    assert service.n3l_ingress is not None

    try:
        # Unlicensed gateway status MUST be rejected.
        unlicensed_msg = SimpleNamespace(
            topic=f"gh/v1/{SYSTEM_ID}/ingress/gateway/gw_rogue/status",
            payload=_gw_status_bytes("gw_rogue", 99, []),
            qos=1,
            retain=False,
        )
        service._on_message(service.client, None, unlicensed_msg)
        assert service.n3l_ingress.router.get_gateway_status("gw_rogue") is None

        # Licensed GW1 heartbeat accepted.
        gw1_status = SimpleNamespace(
            topic=f"gh/v1/{SYSTEM_ID}/ingress/gateway/{GW1_ID}/status",
            payload=_gw_status_bytes(GW1_ID, GW1_SHORT, [NODE_ID]),
            qos=1,
            retain=False,
        )
        service._on_message(service.client, None, gw1_status)
        assert service.n3l_ingress.router.get_gateway_status(GW1_ID) is not None

        # Valid TELEM from node_lab_02 via GW1 -> canonical state published ONCE; duplicate deduped.
        telem_wire = encode_frame(
            system_id=SYSTEM_ID,
            root_key=NODE_ROOT_KEY,
            header=FrameHeader(
                frame_type=FrameType.TELEM,
                flags=0x03,
                src_short=NODE_SHORT,
                dst_short=GW1_SHORT,
                key_epoch=1,
                boot_id=1,
                seq=11,
            ),
            body=TelemBody(
                uptime_s=100,
                sampled_unix_s=int(datetime.now(UTC).timestamp()),
                vbat_mv=4680,
                battery_pct=96,
                metrics=(TelemMetric(0, MetricQuality.OK, -250),),
            ),
        )
        frame_msg = SimpleNamespace(
            topic=f"gh/v1/{SYSTEM_ID}/ingress/gateway/{GW1_ID}/{NODE_ID}/frame",
            payload=_frame_envelope_bytes(GW1_ID, NODE_ID, telem_wire),
            qos=1,
            retain=False,
        )
        service._on_message(service.client, None, frame_msg)
        state_topic = f"gh/v1/{SYSTEM_ID}/state/{NODE_ID}/telemetry"
        state_publishes_1 = [
            (t, json.loads(p.decode("utf-8")))
            for t, p in published
            if t == state_topic
        ]
        assert len(state_publishes_1) == 1
        assert state_publishes_1[0][1]["measurements"]["air_temperature_c"] == -2.5

        # Re-deliver exact same TELEM -> deduplicated (no second canonical publish).
        service._on_message(service.client, None, frame_msg)
        state_publishes_2 = [t for t, _ in published if t == state_topic]
        assert len(state_publishes_2) == 1

        # Licensed GW2 heartbeat + signed HANDOVER(path_ver=2) -> single active path switches to GW2.
        gw2_status = SimpleNamespace(
            topic=f"gh/v1/{SYSTEM_ID}/ingress/gateway/{GW2_ID}/status",
            payload=_gw_status_bytes(GW2_ID, GW2_SHORT, []),
            qos=1,
            retain=False,
        )
        service._on_message(service.client, None, gw2_status)

        ho_wire = encode_frame(
            system_id=SYSTEM_ID,
            root_key=CLUSTER_LINK_KEY,
            header=FrameHeader(
                frame_type=FrameType.HANDOVER,
                flags=0,
                src_short=NODE_SHORT,
                dst_short=GW2_SHORT,
                key_epoch=1,
                boot_id=1,
                seq=12,
            ),
            body=HandoverBody(
                new_path_version=2,
                prev_gw_short=GW1_SHORT,
                reason=HandoverReason.CONTROL_FAILOVER,
            ),
        )
        ho_msg = SimpleNamespace(
            topic=f"gh/v1/{SYSTEM_ID}/ingress/gateway/{GW2_ID}/{NODE_ID}/frame",
            payload=_frame_envelope_bytes(GW2_ID, NODE_ID, ho_wire),
            qos=1,
            retain=False,
        )
        service._on_message(service.client, None, ho_msg)
        route = service.n3l_ingress.router.get_route(NODE_ID)
        assert route is not None
        assert route.active_gateway_id == GW2_ID
        assert route.path_version == 2
    finally:
        if service._owned_n3l_replay_registry is not None:
            service._owned_n3l_replay_registry.close()  # type: ignore[attr-defined]
        if service._owned_n3l_router is not None:
            service._owned_n3l_router.close()

    # 3. Restart formal Manager service on same DB -> route stays on GW2 (path_version=2)
    #    and revoking GW2 immediately blocks subsequent heartbeats.
    restarted = build_manager_mqtt_service(
        Settings(
            system_id=SYSTEM_ID,
            n3l_enabled=True,
            n3l_state_db_path=str(db_path),
            n3l_replay_db_path=str(replay_path),
            n3l_cluster_link_key_file=str(key_file),
        )
    )
    try:
        assert restarted.n3l_ingress is not None
        restored_route = restarted.n3l_ingress.router.get_route(NODE_ID)
        assert restored_route is not None
        assert restored_route.active_gateway_id == GW2_ID
        assert restored_route.path_version == 2

        restarted.n3l_ingress.router.revoke_gateway_lease(GW2_ID)
        revoked_res = restarted.n3l_ingress.process_gateway_status(
            f"gh/v1/{SYSTEM_ID}/ingress/gateway/{GW2_ID}/status",
            _gw_status_bytes(GW2_ID, GW2_SHORT, [NODE_ID]),
            received_at=datetime.now(UTC),
        )
        assert revoked_res.status == "rejected"
        assert revoked_res.code == "gateway_lease_revoked"
    finally:
        if restarted._owned_n3l_replay_registry is not None:
            restarted._owned_n3l_replay_registry.close()  # type: ignore[attr-defined]
        if restarted._owned_n3l_router is not None:
            restarted._owned_n3l_router.close()


def test_kf182_negative_temperature_and_fault_quality_canonical_mapping() -> None:
    raw = encode_frame(
        system_id=SYSTEM_ID,
        root_key=NODE_ROOT_KEY,
        header=FrameHeader(
            frame_type=FrameType.TELEM,
            flags=0x03,
            src_short=NODE_SHORT,
            dst_short=GW1_SHORT,
            key_epoch=1,
            boot_id=1,
            seq=1,
        ),
        body=TelemBody(
            uptime_s=60,
            sampled_unix_s=int(BASE_TIME.timestamp()),
            vbat_mv=4120,
            battery_pct=88,
            metrics=(
                TelemMetric(0, MetricQuality.OK, -250),
                TelemMetric(1, MetricQuality.OK, 6125),
                TelemMetric(2, MetricQuality.WARMING, 0),
                TelemMetric(4, MetricQuality.FAULT, 0),
            ),
        ),
    )
    decoded = decode_frame(raw, system_id=SYSTEM_ID, root_key=NODE_ROOT_KEY)
    assert isinstance(decoded.body, TelemBody)
    canonical = telem_to_canonical_payload(
        node_id=NODE_ID,
        header=decoded.header,
        body=decoded.body,
    )
    assert canonical["measurements"]["air_temperature_c"] == -2.5
    assert canonical["measurements"]["air_humidity_pct"] == 61.25
    assert canonical["measurements"]["co2_ppm"] is None
    assert canonical["measurements"]["soil_temperature_c"] is None
    assert canonical["quality"]["co2_ppm"] == "warming"
    assert canonical["quality"]["soil_temperature_c"] == "fault"


def test_kf187_handover_commits_route_and_superseded_command_atomically(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    db_path = tmp_path / "n3l_kf187.sqlite3"
    _seed_router_db(db_path)

    router = N3lRouter(system_id=SYSTEM_ID, state_db_path=db_path)
    try:
        _heartbeat(router, GW1_ID, GW1_SHORT, BASE_TIME)
        _heartbeat(router, GW2_ID, GW2_SHORT, BASE_TIME)

        # Issue pending NOOP_PING on v1 / GW1
        dispatched = router.dispatch_command(
            node_id=NODE_ID,
            action_code=ActionCode.NOOP_PING,
            args=b"",
            window_s=10,
            now=BASE_TIME + timedelta(seconds=1),
        )
        assert dispatched.status == "dispatched" and dispatched.tx is not None
        assert dispatched.tx.gateway_id == GW1_ID
        in_flight = router.get_in_flight_command(NODE_ID)
        assert in_flight is not None
        assert in_flight.cmd_id == 1
        assert in_flight.path_version == 1

        # Inject SQLite failure during command upsert inside handover commit
        assert router._store is not None

        def fail_command_upsert(conn: Any, system_id: str, cmd: Any) -> None:
            raise sqlite3.OperationalError("injected mid-handover command write failure")

        monkeypatch.setattr(router._store, "_upsert_command", fail_command_upsert)

        ho_header = FrameHeader(
            frame_type=FrameType.HANDOVER,
            flags=0,
            src_short=NODE_SHORT,
            dst_short=GW2_SHORT,
            key_epoch=1,
            boot_id=1,
            seq=2,
        )
        ho_body = HandoverBody(
            new_path_version=2,
            prev_gw_short=GW1_SHORT,
            reason=HandoverReason.CONTROL_FAILOVER,
        )
        with pytest.raises(N3lStorageError):
            router.accept_handover(
                gateway_id=GW2_ID,
                node_id=NODE_ID,
                header=ho_header,
                body=ho_body,
                now=BASE_TIME + timedelta(seconds=2),
            )
    finally:
        router.close()

    # After simulated crash/restart, SQLite must NOT be split (route stays v1, cmd 1 still pending)
    reopened = N3lRouter(system_id=SYSTEM_ID, state_db_path=db_path)
    try:
        route_after_abort = reopened.get_route(NODE_ID)
        assert route_after_abort is not None
        assert route_after_abort.active_gateway_id == GW1_ID
        assert route_after_abort.path_version == 1
        pending_after_abort = reopened.get_in_flight_command(NODE_ID)
        assert pending_after_abort is not None
        assert pending_after_abort.cmd_id == 1

        # Re-establish heartbeats and retry handover cleanly -> atomic v2 + superseded
        _heartbeat(reopened, GW2_ID, GW2_SHORT, BASE_TIME + timedelta(seconds=3))
        res = reopened.accept_handover(
            gateway_id=GW2_ID,
            node_id=NODE_ID,
            header=ho_header,
            body=ho_body,
            now=BASE_TIME + timedelta(seconds=3),
        )
        assert res.status == "accepted"
        assert reopened.get_in_flight_command(NODE_ID) is None
        next_dispatch = reopened.dispatch_command(
            node_id=NODE_ID,
            action_code=ActionCode.NOOP_PING,
            args=b"",
            window_s=10,
            now=BASE_TIME + timedelta(seconds=4),
        )
        assert next_dispatch.status == "dispatched" and next_dispatch.tx is not None
        assert next_dispatch.tx.gateway_id == GW2_ID
    finally:
        reopened.close()


def test_kf187_restart_recovery_supersedes_legacy_split_pending_command(
    tmp_path: Path,
) -> None:
    db_path = tmp_path / "n3l_kf187_legacy.sqlite3"
    _seed_router_db(db_path)

    # Seed an active pending command on v1, then simulate a legacy split where SQLite
    # advanced n3l_routes to v2 / GW2 while leaving cmd_id=1 pending on v1 / GW1.
    router = N3lRouter(system_id=SYSTEM_ID, state_db_path=db_path)
    try:
        _heartbeat(router, GW1_ID, GW1_SHORT, BASE_TIME)
        d1 = router.dispatch_command(
            node_id=NODE_ID,
            action_code=ActionCode.NOOP_PING,
            args=b"",
            window_s=10,
            now=BASE_TIME + timedelta(seconds=1),
        )
        assert d1.status == "dispatched"
    finally:
        router.close()

    with sqlite3.connect(str(db_path)) as conn:
        conn.execute(
            """
            UPDATE n3l_routes
               SET active_gateway_id = ?, path_version = 2
             WHERE system_id = ? AND node_id = ?
            """,
            (GW2_ID, SYSTEM_ID, NODE_ID),
        )
        conn.commit()

    healed = N3lRouter(system_id=SYSTEM_ID, state_db_path=db_path)
    try:
        route = healed.get_route(NODE_ID)
        assert route is not None
        assert route.path_version == 2
        assert healed.get_in_flight_command(NODE_ID) is None

        _heartbeat(healed, GW2_ID, GW2_SHORT, BASE_TIME + timedelta(seconds=2))
        d2 = healed.dispatch_command(
            node_id=NODE_ID,
            action_code=ActionCode.NOOP_PING,
            args=b"",
            window_s=10,
            now=BASE_TIME + timedelta(seconds=2),
        )
        assert d2.status == "dispatched" and d2.tx is not None
        assert d2.tx.gateway_id == GW2_ID
        new_cmd = healed.get_in_flight_command(NODE_ID)
        assert new_cmd is not None
        assert new_cmd.cmd_id == 2
        assert new_cmd.path_version == 2
    finally:
        healed.close()
