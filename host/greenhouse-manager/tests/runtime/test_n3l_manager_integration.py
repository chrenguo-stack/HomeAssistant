from __future__ import annotations

import base64
import json
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

import pytest

from greenhouse_manager.runtime.config import Settings
from greenhouse_manager.runtime.ingest import TelemetryProcessor
from greenhouse_manager.runtime.mqtt_service import ManagerMqttService
from greenhouse_manager.runtime.n3l_ingress import N3lIngressCoordinator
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
    HandoverBody,
    HandoverReason,
    MetricQuality,
    N3lAuthError,
    N3lPayloadError,
    NodeRoleCode,
    ProbePingBody,
    ProbePongBody,
    TelemBody,
    TelemMetric,
    TimeSyncBody,
    decode_frame,
    decode_frame_with_keys,
    encode_frame,
    telem_to_canonical_payload,
)
from greenhouse_manager.runtime.n3w_canonical_ingress import N3wCanonicalIngressCoordinator
from greenhouse_manager.runtime.replay_registry import ReplayRegistry
from greenhouse_manager.runtime.topics import (
    gateway_frame_subscription,
    gateway_status_subscription,
    gateway_tx_topic,
)

REPO_ROOT = Path(__file__).resolve().parents[4]
VECTORS_PATH = REPO_ROOT / "protocols" / "lora" / "n3l-v1-test-vectors.json"

SYSTEM_ID = "gh_lab_01"
GW_PRIMARY_ID = "gw_lab_01"
GW_BACKUP_ID = "gw_lab_02"
NODE_ID = "node_lab_02"
GW_PRIMARY_SHORT = 1
NODE_SHORT = 2
GW_BACKUP_SHORT = 3
NODE_ROOT_KEY = bytes.fromhex(
    "000102030405060708090a0b0c0d0e0f101112131415161718191a1b1c1d1e1f"
)
CLUSTER_LINK_KEY = bytes.fromhex(
    "a0a1a2a3a4a5a6a7a8a9aaabacadaeafb0b1b2b3b4b5b6b7b8b9babbbcbdbebf"
)
BASE_TIME = datetime(2025, 12, 17, 14, 0, 0, tzinfo=UTC)


def _frame_topic(gateway_id: str, node_id: str = NODE_ID, system_id: str = SYSTEM_ID) -> str:
    return f"gh/v1/{system_id}/ingress/gateway/{gateway_id}/{node_id}/frame"


def _status_topic(gateway_id: str, system_id: str = SYSTEM_ID) -> str:
    return f"gh/v1/{system_id}/ingress/gateway/{gateway_id}/status"


def _frame_envelope(
    *,
    gateway_id: str,
    node_id: str,
    raw_frame: bytes,
    rx_ts_ms: int = 1765980000123,
    rssi_dbm: int = -74,
    channel: int = 23,
) -> bytes:
    return json.dumps(
        {
            "schema": "gh.lora.frame/1",
            "gateway_id": gateway_id,
            "node_id": node_id,
            "rx_ts_ms": rx_ts_ms,
            "rssi_dbm": rssi_dbm,
            "channel": channel,
            "frame_b64": base64.b64encode(raw_frame).decode("ascii"),
        },
        separators=(",", ":"),
        sort_keys=True,
    ).encode("utf-8")


def _gw_status_payload(
    *,
    gateway_id: str,
    short_addr: int,
    uptime_s: int = 7200,
    accepting_nodes: bool = True,
    mains_powered: bool = True,
    radio_healthy: bool = True,
    active_children: list[str] | None = None,
) -> bytes:
    return json.dumps(
        {
            "schema": "gh.lora.gw-status/1",
            "gateway_id": gateway_id,
            "short_addr": short_addr,
            "uptime_s": uptime_s,
            "accepting_nodes": accepting_nodes,
            "mains_powered": mains_powered,
            "radio_healthy": radio_healthy,
            "active_children": active_children if active_children is not None else [NODE_ID],
            "tx_queue_depth": 0,
            "dropped_frames": 0,
            "fw_version": "n3l-m6-dev",
        },
        separators=(",", ":"),
        sort_keys=True,
    ).encode("utf-8")


def _build_coordinator(
    tmp_path: Path,
    *,
    ts1_cooldown_s: int = 15,
) -> tuple[N3lIngressCoordinator, ReplayRegistry]:
    replay = ReplayRegistry(tmp_path / "replay.sqlite3")
    canonical = N3wCanonicalIngressCoordinator(
        replay_registry=replay,
        ingress_allowed=lambda _node_id: True,
    )
    processor = TelemetryProcessor(system_id=SYSTEM_ID)
    router = N3lRouter(system_id=SYSTEM_ID, ts1_cooldown_s=ts1_cooldown_s)
    router.register_gateway_lease(
        GatewayLease(
            gateway_id=GW_PRIMARY_ID,
            system_id=SYSTEM_ID,
            short_addr=GW_PRIMARY_SHORT,
            expires_at=BASE_TIME + timedelta(hours=24),
        )
    )
    router.register_gateway_lease(
        GatewayLease(
            gateway_id=GW_BACKUP_ID,
            system_id=SYSTEM_ID,
            short_addr=GW_BACKUP_SHORT,
            expires_at=BASE_TIME + timedelta(hours=24),
        )
    )
    router.register_node(
        LoraNodeRecord(
            node_id=NODE_ID,
            lora_short_addr=NODE_SHORT,
            lora_role="mixed_mains",
            lora_key_epoch=1,
            node_root_key=NODE_ROOT_KEY,
            last_boot_id=7,
        )
    )
    coordinator = N3lIngressCoordinator(
        router=router,
        processor=processor,
        canonical=canonical,
        cluster_link_key=CLUSTER_LINK_KEY,
    )
    return coordinator, replay


# ----------------------------------------------------------------------
# 1. Wire codec byte-for-byte match against frozen test vectors
# ----------------------------------------------------------------------


def test_wire_codec_matches_all_frozen_valid_and_negative_vectors() -> None:
    vectors = json.loads(VECTORS_PATH.read_text(encoding="utf-8"))
    sid = vectors["system_id"]
    node_key = bytes.fromhex(vectors["node_root_key_hex"])
    link_key = bytes.fromhex(vectors["cluster_link_key_hex"])

    assert len(vectors["valid_frames"]) == 7
    for entry in vectors["valid_frames"]:
        hdr_json = entry["header"]
        body_json = entry["body"]
        ftype = FrameType(hdr_json["type"])
        header = FrameHeader(
            frame_type=ftype,
            flags=hdr_json["flags"],
            src_short=hdr_json["src_short"],
            dst_short=hdr_json["dst_short"],
            key_epoch=hdr_json["key_epoch"],
            boot_id=hdr_json["boot_id"],
            seq=hdr_json["seq"],
        )

        if ftype is FrameType.TELEM:
            body = TelemBody(
                uptime_s=body_json["uptime_s"],
                sampled_unix_s=body_json["sampled_unix_s"],
                vbat_mv=body_json["vbat_mv"],
                battery_pct=body_json["battery_pct"],
                metrics=tuple(
                    TelemMetric(
                        bit=m["bit"],
                        quality=MetricQuality(m["quality"]),
                        raw=m["raw"],
                    )
                    for m in body_json["metrics"]
                ),
            )
        elif ftype is FrameType.CMD_REQ:
            body = CmdReqBody(
                path_version=body_json["path_version"],
                issued_unix_s=body_json["issued_unix_s"],
                expires_unix_s=body_json["expires_unix_s"],
                action_code=body_json["action_code"],
                args=bytes.fromhex(body_json["args_hex"]),
            )
        elif ftype is FrameType.CMD_ACK:
            body = CmdAckBody(
                path_version=body_json["path_version"],
                status=CmdAckStatus(body_json["status"]),
                executed_unix_s=body_json["executed_unix_s"],
                cmd_high_water=body_json["cmd_high_water"],
                effect_count=body_json["effect_count"],
            )
        elif ftype is FrameType.TIME_SYNC:
            body = TimeSyncBody(
                path_version=body_json["path_version"],
                unix_s=body_json["unix_s"],
                error_s=body_json["error_s"],
                max_age_s=body_json["max_age_s"],
            )
        elif ftype is FrameType.PROBE_PING:
            body = ProbePingBody(
                path_version=body_json["path_version"],
                nonce_u32=body_json["nonce_u32"],
                role=NodeRoleCode(body_json["role"]),
            )
        elif ftype is FrameType.PROBE_PONG:
            body = ProbePongBody(
                path_version=body_json["path_version"],
                echo_nonce_u32=body_json["echo_nonce_u32"],
                gw_status_flags=body_json["gw_status_flags"],
                load_pct=body_json["load_pct"],
            )
        else:
            assert ftype is FrameType.HANDOVER
            body = HandoverBody(
                new_path_version=body_json["new_path_version"],
                prev_gw_short=body_json["prev_gw_short"],
                reason=HandoverReason(body_json["reason"]),
            )

        root_key = node_key if entry["key_domain"] == "node_root" else link_key
        encoded = encode_frame(header=header, body=body, system_id=sid, root_key=root_key)
        expected_raw = bytes.fromhex(entry["frame_hex"])
        assert len(encoded) == entry["frame_len"]
        assert encoded == expected_raw, f"Byte mismatch on vector {entry['name']}"
        assert base64.b64encode(encoded).decode("ascii") == entry["frame_b64"]

        decoded = decode_frame_with_keys(
            expected_raw,
            system_id=sid,
            node_root_key=node_key,
            cluster_link_key=link_key,
        )
        assert decoded.body == body
        assert decoded.header.frame_type is ftype
        assert decoded.header.src_short == hdr_json["src_short"]
        assert decoded.header.dst_short == hdr_json["dst_short"]
        assert decoded.header.boot_id == hdr_json["boot_id"]
        assert decoded.header.seq == hdr_json["seq"]

        if ftype is FrameType.TELEM:
            canonical_doc = telem_to_canonical_payload(
                node_id=NODE_ID,
                header=decoded.header,
                body=decoded.body,
            )
            assert canonical_doc["schema"] == "gh.telemetry/1"
            assert canonical_doc["boot_id"] == "boot_0000000000000007"
            assert canonical_doc["seq"] == 42
            assert canonical_doc["uptime_ms"] == 3600000
            assert canonical_doc["measurements"] == {
                "air_temperature_c": 23.45,
                "air_humidity_pct": 61.2,
                "co2_ppm": 820,
                "soil_temperature_c": None,
            }
            assert canonical_doc["quality"] == {
                "air_temperature_c": "ok",
                "air_humidity_pct": "ok",
                "co2_ppm": "ok",
                "soil_temperature_c": "warming",
            }
            assert canonical_doc["power"] == {
                "source": "main",
                "battery_v": 4.68,
                "battery_pct": 92,
                "low": False,
            }
            assert "sampled_at" in canonical_doc
            assert "received_at" not in canonical_doc

    assert len(vectors["negative_frames"]) == 4
    for neg in vectors["negative_frames"]:
        raw = bytes.fromhex(neg["frame_hex"])
        expected_exc = N3lAuthError if neg["expected_error"] == "auth" else N3lPayloadError
        with pytest.raises(expected_exc):
            decode_frame_with_keys(
                raw,
                system_id=sid,
                node_root_key=node_key,
                cluster_link_key=link_key,
            )


# ----------------------------------------------------------------------
# 2. Gateway lease enforcement (fail-closed)
# ----------------------------------------------------------------------


def test_gateway_lease_enforcement_rejects_unlicensed_expired_revoked_and_cross_system(
    tmp_path: Path,
) -> None:
    coordinator, replay = _build_coordinator(tmp_path)
    try:
        telem_raw = encode_frame(
            header=FrameHeader(
                frame_type=FrameType.TELEM,
                flags=3,
                src_short=NODE_SHORT,
                dst_short=GW_PRIMARY_SHORT,
                key_epoch=1,
                boot_id=7,
                seq=1,
            ),
            body=TelemBody(
                uptime_s=120,
                sampled_unix_s=1765980000,
                vbat_mv=4200,
                battery_pct=90,
                metrics=(TelemMetric(bit=0, quality=MetricQuality.OK, raw=2250),),
            ),
            system_id=SYSTEM_ID,
            root_key=NODE_ROOT_KEY,
        )

        # Unlicensed gateway rejected
        unlicensed = coordinator.process_gateway_frame(
            _frame_topic("gw_rogue_99"),
            _frame_envelope(gateway_id="gw_rogue_99", node_id=NODE_ID, raw_frame=telem_raw),
            received_at=BASE_TIME,
        )
        assert unlicensed.status == "rejected"
        assert unlicensed.code == "gateway_not_licensed"
        assert unlicensed.messages == ()

        # Expired gateway lease rejected
        coordinator.router.register_gateway_lease(
            GatewayLease(
                gateway_id="gw_expired_01",
                system_id=SYSTEM_ID,
                short_addr=10,
                expires_at=BASE_TIME - timedelta(seconds=1),
            )
        )
        expired = coordinator.process_gateway_frame(
            _frame_topic("gw_expired_01"),
            _frame_envelope(gateway_id="gw_expired_01", node_id=NODE_ID, raw_frame=telem_raw),
            received_at=BASE_TIME,
        )
        assert expired.status == "rejected"
        assert expired.code == "gateway_lease_expired"

        # Revoked gateway lease rejected
        coordinator.router.revoke_gateway_lease(GW_BACKUP_ID)
        revoked = coordinator.process_gateway_frame(
            _frame_topic(GW_BACKUP_ID),
            _frame_envelope(gateway_id=GW_BACKUP_ID, node_id=NODE_ID, raw_frame=telem_raw),
            received_at=BASE_TIME,
        )
        assert revoked.status == "rejected"
        assert revoked.code == "gateway_lease_revoked"

        # Cross-system lease rejected (both via lease binding and topic system_id)
        coordinator.router.register_gateway_lease(
            GatewayLease(
                gateway_id="gw_other_sys",
                system_id="gh_other_99",
                short_addr=11,
                expires_at=BASE_TIME + timedelta(hours=1),
            )
        )
        cross_lease = coordinator.process_gateway_frame(
            _frame_topic("gw_other_sys"),
            _frame_envelope(gateway_id="gw_other_sys", node_id=NODE_ID, raw_frame=telem_raw),
            received_at=BASE_TIME,
        )
        assert cross_lease.status == "rejected"
        assert cross_lease.code == "gateway_system_mismatch"

        cross_topic = coordinator.process_gateway_status(
            _status_topic(GW_PRIMARY_ID, system_id="gh_other_99"),
            _gw_status_payload(gateway_id=GW_PRIMARY_ID, short_addr=GW_PRIMARY_SHORT),
            received_at=BASE_TIME,
        )
        assert cross_topic.status == "rejected"
        assert cross_topic.code == "gateway_system_mismatch"

        assert coordinator.router.counters.gateway_lease_rejected >= 4
    finally:
        replay.close()


# ----------------------------------------------------------------------
# 3. TELEM -> gh.telemetry/1 -> N3wCanonicalIngressCoordinator dedup & latest-valid-wins
# ----------------------------------------------------------------------


def test_telem_multi_gateway_dedup_and_latest_valid_wins_no_rollback(tmp_path: Path) -> None:
    coordinator, replay = _build_coordinator(tmp_path)
    try:
        coordinator.router.bind_node_path(
            node_id=NODE_ID,
            gateway_id=GW_PRIMARY_ID,
            path_version=1,
            now=BASE_TIME,
        )

        def _make_telem(boot_id: int, seq: int, temp_raw: int) -> bytes:
            return encode_frame(
                header=FrameHeader(
                    frame_type=FrameType.TELEM,
                    flags=3,
                    src_short=NODE_SHORT,
                    dst_short=GW_PRIMARY_SHORT,
                    key_epoch=1,
                    boot_id=boot_id,
                    seq=seq,
                ),
                body=TelemBody(
                    uptime_s=100 + seq,
                    sampled_unix_s=1765980000 + seq,
                    vbat_mv=4680,
                    battery_pct=92,
                    metrics=(TelemMetric(bit=0, quality=MetricQuality.OK, raw=temp_raw),),
                ),
                system_id=SYSTEM_ID,
                root_key=NODE_ROOT_KEY,
            )

        # 1) Primary gateway delivers (boot=7, seq=42) -> accepted & canonical messages published
        first = coordinator.process_gateway_frame(
            _frame_topic(GW_PRIMARY_ID),
            _frame_envelope(
                gateway_id=GW_PRIMARY_ID,
                node_id=NODE_ID,
                raw_frame=_make_telem(7, 42, 2345),
            ),
            received_at=BASE_TIME,
        )
        assert first.status == "accepted"
        assert first.frame_type == "telem"
        assert first.dedup_key == (NODE_ID, "boot_0000000000000007", 42)
        topics = [msg.topic for msg in first.messages]
        assert topics == [
            f"gh/v1/{SYSTEM_ID}/state/{NODE_ID}/telemetry",
            f"gh/v1/{SYSTEM_ID}/state/{NODE_ID}/availability",
        ]
        assert first.messages[0].payload["measurements"]["air_temperature_c"] == 23.45

        # 2) Backup gateway delivers duplicate (boot=7, seq=42) -> deduplicated, zero publish
        dup = coordinator.process_gateway_frame(
            _frame_topic(GW_BACKUP_ID),
            _frame_envelope(
                gateway_id=GW_BACKUP_ID,
                node_id=NODE_ID,
                raw_frame=_make_telem(7, 42, 2345),
            ),
            received_at=BASE_TIME + timedelta(seconds=1),
        )
        assert dup.status == "duplicate"
        assert dup.messages == ()

        # 3) Backup gateway delivers newer (boot=7, seq=43) -> accepted without changing active route
        newer = coordinator.process_gateway_frame(
            _frame_topic(GW_BACKUP_ID),
            _frame_envelope(
                gateway_id=GW_BACKUP_ID,
                node_id=NODE_ID,
                raw_frame=_make_telem(7, 43, 2410),
            ),
            received_at=BASE_TIME + timedelta(seconds=2),
        )
        assert newer.status == "accepted"
        assert newer.messages[0].payload["measurements"]["air_temperature_c"] == 24.1
        route = coordinator.router.get_route(NODE_ID)
        assert route is not None and route.active_gateway_id == GW_PRIMARY_ID

        # 4) Delayed older seq=41 from primary -> rejected stale_sequence (no rollback)
        stale_seq = coordinator.process_gateway_frame(
            _frame_topic(GW_PRIMARY_ID),
            _frame_envelope(
                gateway_id=GW_PRIMARY_ID,
                node_id=NODE_ID,
                raw_frame=_make_telem(7, 41, 2100),
            ),
            received_at=BASE_TIME + timedelta(seconds=3),
        )
        assert stale_seq.status == "rejected"
        assert stale_seq.code == "stale_sequence"
        assert stale_seq.messages == ()

        # 5) Older boot_id=6 -> rejected stale_boot_session
        stale_boot = coordinator.process_gateway_frame(
            _frame_topic(GW_PRIMARY_ID),
            _frame_envelope(
                gateway_id=GW_PRIMARY_ID,
                node_id=NODE_ID,
                raw_frame=_make_telem(6, 999, 1900),
            ),
            received_at=BASE_TIME + timedelta(seconds=4),
        )
        assert stale_boot.status == "rejected"
        assert stale_boot.code == "stale_boot_session"
        assert stale_boot.messages == ()

        assert coordinator.canonical is not None
        snap = coordinator.canonical.snapshot(NODE_ID)
        assert snap.boot_id == "boot_0000000000000007"
        assert snap.seq == 43
    finally:
        replay.close()


# ----------------------------------------------------------------------
# 4. CMD_REQ -> CMD_ACK(REJECT_CLOCK_UNSYNCED) -> auto TS1 (with cooldown) -> EXEC_OK
# ----------------------------------------------------------------------


def test_command_clock_unsynced_auto_ts1_with_cooldown_then_exec_ok(tmp_path: Path) -> None:
    coordinator, replay = _build_coordinator(tmp_path, ts1_cooldown_s=15)
    try:
        hb = coordinator.process_gateway_status(
            _status_topic(GW_PRIMARY_ID),
            _gw_status_payload(gateway_id=GW_PRIMARY_ID, short_addr=GW_PRIMARY_SHORT),
            received_at=BASE_TIME,
        )
        assert hb.status == "accepted"
        coordinator.router.bind_node_path(
            node_id=NODE_ID,
            gateway_id=GW_PRIMARY_ID,
            path_version=1,
            now=BASE_TIME,
        )

        # Dispatch cmd_id=1
        disp1, tx1 = coordinator.build_command_publish(
            node_id=NODE_ID,
            action_code=int(ActionCode.RELAY_SET),
            args=b"\x01\x01",
            window_s=10,
            now=BASE_TIME,
        )
        assert disp1.status == "dispatched"
        assert disp1.command is not None and disp1.command.cmd_id == 1
        assert tx1 is not None
        assert tx1.topic == gateway_tx_topic(SYSTEM_ID, GW_PRIMARY_ID)
        assert tx1.retain is False
        assert tx1.payload["kind"] == "cmd_req"
        assert tx1.payload["path_version"] == 1

        # Concurrent command rejected while cmd_id=1 is in flight
        blocked, blocked_tx = coordinator.build_command_publish(
            node_id=NODE_ID,
            action_code=int(ActionCode.NOOP_PING),
            now=BASE_TIME + timedelta(seconds=1),
        )
        assert blocked.status == "rejected"
        assert blocked.code == "command_in_flight"
        assert blocked_tx is None

        # Node rejects cmd_id=1 with REJECT_CLOCK_UNSYNCED -> automatic TS1 emitted
        ack1_raw = encode_frame(
            header=FrameHeader(
                frame_type=FrameType.CMD_ACK,
                flags=0,
                src_short=NODE_SHORT,
                dst_short=GW_PRIMARY_SHORT,
                key_epoch=1,
                boot_id=7,
                seq=1,
            ),
            body=CmdAckBody(
                path_version=1,
                status=CmdAckStatus.REJECT_CLOCK_UNSYNCED,
                executed_unix_s=0,
                cmd_high_water=0,
                effect_count=0,
            ),
            system_id=SYSTEM_ID,
            root_key=NODE_ROOT_KEY,
        )
        ack1_res = coordinator.process_gateway_frame(
            _frame_topic(GW_PRIMARY_ID),
            _frame_envelope(gateway_id=GW_PRIMARY_ID, node_id=NODE_ID, raw_frame=ack1_raw),
            received_at=BASE_TIME + timedelta(seconds=2),
        )
        assert ack1_res.status == "accepted"
        assert ack1_res.ack_result is not None
        assert ack1_res.ack_result.ts1_suppressed_by_cooldown is False
        assert len(ack1_res.messages) == 1
        ts1_msg = ack1_res.messages[0]
        assert ts1_msg.topic == gateway_tx_topic(SYSTEM_ID, GW_PRIMARY_ID)
        assert ts1_msg.payload["kind"] == "time_sync"
        assert ts1_msg.payload["path_version"] == 1
        ts1_decoded = decode_frame(
            base64.b64decode(ts1_msg.payload["frame_b64"]),
            system_id=SYSTEM_ID,
            root_key=NODE_ROOT_KEY,
        )
        assert ts1_decoded.header.frame_type is FrameType.TIME_SYNC
        assert ts1_decoded.header.seq == 1
        assert isinstance(ts1_decoded.body, TimeSyncBody)
        assert ts1_decoded.body.path_version == 1

        # Second REJECT_CLOCK_UNSYNCED within 15s cooldown suppresses TS1 storm
        disp2, tx2 = coordinator.build_command_publish(
            node_id=NODE_ID,
            action_code=int(ActionCode.RELAY_SET),
            args=b"\x01\x01",
            now=BASE_TIME + timedelta(seconds=4),
        )
        assert disp2.status == "dispatched" and disp2.command is not None
        assert disp2.command.cmd_id == 2
        assert tx2 is not None

        ack2_raw = encode_frame(
            header=FrameHeader(
                frame_type=FrameType.CMD_ACK,
                flags=0,
                src_short=NODE_SHORT,
                dst_short=GW_PRIMARY_SHORT,
                key_epoch=1,
                boot_id=7,
                seq=2,
            ),
            body=CmdAckBody(
                path_version=1,
                status=CmdAckStatus.REJECT_CLOCK_UNSYNCED,
                executed_unix_s=0,
                cmd_high_water=0,
                effect_count=0,
            ),
            system_id=SYSTEM_ID,
            root_key=NODE_ROOT_KEY,
        )
        ack2_res = coordinator.process_gateway_frame(
            _frame_topic(GW_PRIMARY_ID),
            _frame_envelope(gateway_id=GW_PRIMARY_ID, node_id=NODE_ID, raw_frame=ack2_raw),
            received_at=BASE_TIME + timedelta(seconds=5),
        )
        assert ack2_res.status == "accepted"
        assert ack2_res.ack_result is not None
        assert ack2_res.ack_result.ts1_suppressed_by_cooldown is True
        assert ack2_res.messages == ()
        assert coordinator.router.counters.ts1_cooldown_suppressed == 1

        # After node applies TS1, cmd_id=3 executes cleanly (EXEC_OK)
        disp3, tx3 = coordinator.build_command_publish(
            node_id=NODE_ID,
            action_code=int(ActionCode.RELAY_SET),
            args=b"\x01\x01",
            now=BASE_TIME + timedelta(seconds=8),
        )
        assert disp3.status == "dispatched" and disp3.command is not None
        assert disp3.command.cmd_id == 3
        assert tx3 is not None

        exec_ts = int((BASE_TIME + timedelta(seconds=9)).timestamp())
        ack3_raw = encode_frame(
            header=FrameHeader(
                frame_type=FrameType.CMD_ACK,
                flags=0,
                src_short=NODE_SHORT,
                dst_short=GW_PRIMARY_SHORT,
                key_epoch=1,
                boot_id=7,
                seq=3,
            ),
            body=CmdAckBody(
                path_version=1,
                status=CmdAckStatus.EXEC_OK,
                executed_unix_s=exec_ts,
                cmd_high_water=3,
                effect_count=1,
            ),
            system_id=SYSTEM_ID,
            root_key=NODE_ROOT_KEY,
        )
        ack3_res = coordinator.process_gateway_frame(
            _frame_topic(GW_PRIMARY_ID),
            _frame_envelope(gateway_id=GW_PRIMARY_ID, node_id=NODE_ID, raw_frame=ack3_raw),
            received_at=BASE_TIME + timedelta(seconds=9),
        )
        assert ack3_res.status == "accepted"
        assert ack3_res.messages == ()
        cmd3 = coordinator.router.get_command(NODE_ID, 3)
        assert cmd3 is not None
        assert cmd3.ack_status is CmdAckStatus.EXEC_OK
        assert cmd3.cmd_high_water == 3
        assert cmd3.effect_count == 1
        assert coordinator.router.get_in_flight_command(NODE_ID) is None

        # Duplicate and unknown CMD_ACK are tracked cleanly
        dup_ack = coordinator.process_gateway_frame(
            _frame_topic(GW_PRIMARY_ID),
            _frame_envelope(gateway_id=GW_PRIMARY_ID, node_id=NODE_ID, raw_frame=ack3_raw),
            received_at=BASE_TIME + timedelta(seconds=10),
        )
        assert dup_ack.status == "duplicate"
        assert coordinator.router.counters.cmd_ack_duplicate == 1

        unknown_ack_raw = encode_frame(
            header=FrameHeader(
                frame_type=FrameType.CMD_ACK,
                flags=0,
                src_short=NODE_SHORT,
                dst_short=GW_PRIMARY_SHORT,
                key_epoch=1,
                boot_id=7,
                seq=999,
            ),
            body=CmdAckBody(
                path_version=1,
                status=CmdAckStatus.EXEC_OK,
                executed_unix_s=exec_ts,
                cmd_high_water=999,
                effect_count=2,
            ),
            system_id=SYSTEM_ID,
            root_key=NODE_ROOT_KEY,
        )
        unk_ack = coordinator.process_gateway_frame(
            _frame_topic(GW_PRIMARY_ID),
            _frame_envelope(gateway_id=GW_PRIMARY_ID, node_id=NODE_ID, raw_frame=unknown_ack_raw),
            received_at=BASE_TIME + timedelta(seconds=11),
        )
        assert unk_ack.status == "rejected"
        assert unk_ack.code == "unknown_cmd_id"
        assert coordinator.router.counters.cmd_ack_unknown == 1
    finally:
        replay.close()


# ----------------------------------------------------------------------
# 5. Gateway 45s offline timeout + HANDOVER failover + non-preemption
# ----------------------------------------------------------------------


def test_gateway_failure_45s_timeout_handover_failover_and_non_preemption(
    tmp_path: Path,
) -> None:
    coordinator, replay = _build_coordinator(tmp_path)
    try:
        # Both gateways start healthy at t0
        assert (
            coordinator.process_gateway_status(
                _status_topic(GW_PRIMARY_ID),
                _gw_status_payload(gateway_id=GW_PRIMARY_ID, short_addr=GW_PRIMARY_SHORT),
                received_at=BASE_TIME,
            ).status
            == "accepted"
        )
        assert (
            coordinator.process_gateway_status(
                _status_topic(GW_BACKUP_ID),
                _gw_status_payload(
                    gateway_id=GW_BACKUP_ID, short_addr=GW_BACKUP_SHORT, active_children=[]
                ),
                received_at=BASE_TIME,
            ).status
            == "accepted"
        )
        coordinator.router.bind_node_path(
            node_id=NODE_ID,
            gateway_id=GW_PRIMARY_ID,
            path_version=1,
            now=BASE_TIME,
        )

        # Backup keeps sending 15s heartbeats while primary goes silent past 45s
        t_fail = BASE_TIME + timedelta(seconds=46)
        assert (
            coordinator.process_gateway_status(
                _status_topic(GW_BACKUP_ID),
                _gw_status_payload(
                    gateway_id=GW_BACKUP_ID, short_addr=GW_BACKUP_SHORT, active_children=[]
                ),
                received_at=t_fail - timedelta(seconds=5),
            ).status
            == "accepted"
        )
        assert coordinator.router.is_gateway_online(GW_PRIMARY_ID, now=t_fail) is False
        assert coordinator.router.is_gateway_online(GW_BACKUP_ID, now=t_fail) is True
        assert coordinator.router.detect_offline_gateways(now=t_fail) == (GW_PRIMARY_ID,)

        # Downlink command fails closed while active gateway is offline
        offline_cmd, offline_tx = coordinator.build_command_publish(
            node_id=NODE_ID,
            action_code=int(ActionCode.NOOP_PING),
            now=t_fail,
        )
        assert offline_cmd.status == "rejected"
        assert offline_cmd.code == "active_gateway_offline"
        assert offline_tx is None

        # Forged HANDOVER with wrong cluster_link_key is rejected
        forged_ho = encode_frame(
            header=FrameHeader(
                frame_type=FrameType.HANDOVER,
                flags=0,
                src_short=NODE_SHORT,
                dst_short=GW_BACKUP_SHORT,
                key_epoch=1,
                boot_id=7,
                seq=20,
            ),
            body=HandoverBody(
                new_path_version=2,
                prev_gw_short=GW_PRIMARY_SHORT,
                reason=HandoverReason.CONTROL_FAILOVER,
            ),
            system_id=SYSTEM_ID,
            root_key=NODE_ROOT_KEY,  # wrong domain key
        )
        forged_res = coordinator.process_gateway_frame(
            _frame_topic(GW_BACKUP_ID),
            _frame_envelope(gateway_id=GW_BACKUP_ID, node_id=NODE_ID, raw_frame=forged_ho),
            received_at=t_fail,
        )
        assert forged_res.status == "rejected"
        assert forged_res.code == "frame_auth_failed"

        # Valid HANDOVER through backup gateway advances path_version to 2
        valid_ho = encode_frame(
            header=FrameHeader(
                frame_type=FrameType.HANDOVER,
                flags=0,
                src_short=NODE_SHORT,
                dst_short=GW_BACKUP_SHORT,
                key_epoch=1,
                boot_id=7,
                seq=21,
            ),
            body=HandoverBody(
                new_path_version=2,
                prev_gw_short=GW_PRIMARY_SHORT,
                reason=HandoverReason.CONTROL_FAILOVER,
            ),
            system_id=SYSTEM_ID,
            root_key=CLUSTER_LINK_KEY,
        )
        ho_res = coordinator.process_gateway_frame(
            _frame_topic(GW_BACKUP_ID),
            _frame_envelope(gateway_id=GW_BACKUP_ID, node_id=NODE_ID, raw_frame=valid_ho),
            received_at=t_fail + timedelta(seconds=1),
        )
        assert ho_res.status == "accepted"
        route = coordinator.router.get_route(NODE_ID)
        assert route is not None
        assert route.active_gateway_id == GW_BACKUP_ID
        assert route.path_version == 2

        # Old primary comes back online and tries stale/conflicting handover -> rejected, no preemption
        t_recover = t_fail + timedelta(seconds=5)
        assert (
            coordinator.process_gateway_status(
                _status_topic(GW_PRIMARY_ID),
                _gw_status_payload(gateway_id=GW_PRIMARY_ID, short_addr=GW_PRIMARY_SHORT),
                received_at=t_recover,
            ).status
            == "accepted"
        )
        stale_ho = encode_frame(
            header=FrameHeader(
                frame_type=FrameType.HANDOVER,
                flags=0,
                src_short=NODE_SHORT,
                dst_short=GW_PRIMARY_SHORT,
                key_epoch=1,
                boot_id=7,
                seq=22,
            ),
            body=HandoverBody(
                new_path_version=1,
                prev_gw_short=0,
                reason=HandoverReason.INITIAL_BIND,
            ),
            system_id=SYSTEM_ID,
            root_key=CLUSTER_LINK_KEY,
        )
        stale_res = coordinator.process_gateway_frame(
            _frame_topic(GW_PRIMARY_ID),
            _frame_envelope(gateway_id=GW_PRIMARY_ID, node_id=NODE_ID, raw_frame=stale_ho),
            received_at=t_recover,
        )
        assert stale_res.status == "rejected"
        assert stale_res.code == "stale_path_version"

        conflict_ho = encode_frame(
            header=FrameHeader(
                frame_type=FrameType.HANDOVER,
                flags=0,
                src_short=NODE_SHORT,
                dst_short=GW_PRIMARY_SHORT,
                key_epoch=1,
                boot_id=7,
                seq=23,
            ),
            body=HandoverBody(
                new_path_version=2,
                prev_gw_short=GW_BACKUP_SHORT,
                reason=HandoverReason.PRIMARY_TIMEOUT,
            ),
            system_id=SYSTEM_ID,
            root_key=CLUSTER_LINK_KEY,
        )
        conflict_res = coordinator.process_gateway_frame(
            _frame_topic(GW_PRIMARY_ID),
            _frame_envelope(gateway_id=GW_PRIMARY_ID, node_id=NODE_ID, raw_frame=conflict_ho),
            received_at=t_recover,
        )
        assert conflict_res.status == "rejected"
        assert conflict_res.code == "path_version_conflict"

        # Active route remains on backup gateway with path_version=2
        route_after = coordinator.router.get_route(NODE_ID)
        assert route_after is not None
        assert route_after.active_gateway_id == GW_BACKUP_ID
        assert route_after.path_version == 2

        # Stale CMD_ACK with path_version=1 from old gateway is rejected
        stale_ack = encode_frame(
            header=FrameHeader(
                frame_type=FrameType.CMD_ACK,
                flags=0,
                src_short=NODE_SHORT,
                dst_short=GW_PRIMARY_SHORT,
                key_epoch=1,
                boot_id=7,
                seq=1,
            ),
            body=CmdAckBody(
                path_version=1,
                status=CmdAckStatus.EXEC_OK,
                executed_unix_s=int(t_recover.timestamp()),
                cmd_high_water=1,
                effect_count=1,
            ),
            system_id=SYSTEM_ID,
            root_key=NODE_ROOT_KEY,
        )
        stale_ack_res = coordinator.process_gateway_frame(
            _frame_topic(GW_PRIMARY_ID),
            _frame_envelope(gateway_id=GW_PRIMARY_ID, node_id=NODE_ID, raw_frame=stale_ack),
            received_at=t_recover,
        )
        assert stale_ack_res.status == "rejected"
        assert stale_ack_res.code == "stale_path_version"

        # Command now routes over backup gateway with path_version=2
        cmd_res, tx_msg = coordinator.build_command_publish(
            node_id=NODE_ID,
            action_code=int(ActionCode.RELAY_SET),
            args=b"\x01\x00",
            now=t_recover,
        )
        assert cmd_res.status == "dispatched"
        assert tx_msg is not None
        assert tx_msg.topic == gateway_tx_topic(SYSTEM_ID, GW_BACKUP_ID)
        assert tx_msg.payload["path_version"] == 2
    finally:
        replay.close()


# ----------------------------------------------------------------------
# 6. Feature flag n3l_enabled default OFF vs ON end-to-end in ManagerMqttService
# ----------------------------------------------------------------------


def test_n3l_enabled_config_defaults_off_and_reads_env(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("GREENHOUSE_N3L_ENABLED", raising=False)
    default_settings = Settings.from_env()
    assert default_settings.n3l_enabled is False

    monkeypatch.setenv("GREENHOUSE_N3L_ENABLED", "true")
    enabled_settings = Settings.from_env()
    assert enabled_settings.n3l_enabled is True


@patch("greenhouse_manager.runtime.mqtt_service.mqtt.Client")
def test_mqtt_service_n3l_disabled_keeps_subscriptions_and_n3w_behavior_unchanged(
    client_class: object,
) -> None:
    client = client_class.return_value
    client.subscribe.return_value = (0, 1)
    client.publish.return_value = Mock(rc=0)

    service = ManagerMqttService(Settings(system_id=SYSTEM_ID))
    assert service.n3l_ingress is None

    service._on_connect(client, None, Mock(), Mock(is_failure=False), None)
    subscribed = [call.args[0] for call in client.subscribe.call_args_list]
    assert gateway_frame_subscription(SYSTEM_ID) not in subscribed
    assert gateway_status_subscription(SYSTEM_ID) not in subscribed

    # Direct N3-W telemetry still works unchanged
    direct_payload = json.dumps(
        {
            "schema": "gh.telemetry/1",
            "node_id": NODE_ID,
            "boot_id": "boot_0000000000000001",
            "seq": 1,
            "uptime_ms": 1000,
            "cap_hash": "cap_hash_n3w",
            "measurements": {"air_temperature_c": 22.0},
            "quality": {"air_temperature_c": "ok"},
            "power": {"source": "main", "low": False},
        }
    ).encode("utf-8")
    msg = SimpleNamespace(
        topic=f"gh/v1/{SYSTEM_ID}/ingress/node/{NODE_ID}/telemetry",
        payload=direct_payload,
        qos=1,
        retain=False,
    )
    service._on_message(client, None, msg)
    published_topics = [call.args[0] for call in client.publish.call_args_list]
    assert f"gh/v1/{SYSTEM_ID}/state/{NODE_ID}/telemetry" in published_topics
    assert f"gh/v1/{SYSTEM_ID}/state/{NODE_ID}/availability" in published_topics


@patch("greenhouse_manager.runtime.mqtt_service.mqtt.Client")
def test_mqtt_service_n3l_enabled_wires_end_to_end(
    client_class: object,
    tmp_path: Path,
) -> None:
    client = client_class.return_value
    client.subscribe.return_value = (0, 1)
    client.publish.return_value = Mock(rc=0)

    coordinator, replay = _build_coordinator(tmp_path)
    try:
        # Set lease far in the future so datetime.now(UTC) inside mqtt_service passes
        far_future = datetime.now(UTC) + timedelta(days=30)
        coordinator.router.register_gateway_lease(
            GatewayLease(
                gateway_id=GW_PRIMARY_ID,
                system_id=SYSTEM_ID,
                short_addr=GW_PRIMARY_SHORT,
                expires_at=far_future,
            )
        )
        coordinator.router.bind_node_path(
            node_id=NODE_ID,
            gateway_id=GW_PRIMARY_ID,
            path_version=1,
        )

        service = ManagerMqttService(
            Settings(system_id=SYSTEM_ID, n3l_enabled=True, ha_discovery_enabled=True),
            n3l_ingress=coordinator,
        )
        assert service.n3l_ingress is coordinator

        service._on_connect(client, None, Mock(), Mock(is_failure=False), None)
        subscribed = [call.args[0] for call in client.subscribe.call_args_list]
        assert gateway_frame_subscription(SYSTEM_ID) in subscribed
        assert gateway_status_subscription(SYSTEM_ID) in subscribed

        # 1) Gateway status heartbeat via MQTT
        hb_msg = SimpleNamespace(
            topic=_status_topic(GW_PRIMARY_ID),
            payload=_gw_status_payload(gateway_id=GW_PRIMARY_ID, short_addr=GW_PRIMARY_SHORT),
            qos=1,
            retain=False,
        )
        service._on_message(client, None, hb_msg)
        assert coordinator.router.is_gateway_online(GW_PRIMARY_ID) is True

        # 2) TELEM frame via MQTT -> publishes canonical state + HA discovery
        telem_raw = encode_frame(
            header=FrameHeader(
                frame_type=FrameType.TELEM,
                flags=3,
                src_short=NODE_SHORT,
                dst_short=GW_PRIMARY_SHORT,
                key_epoch=1,
                boot_id=7,
                seq=55,
            ),
            body=TelemBody(
                uptime_s=500,
                sampled_unix_s=int(datetime.now(UTC).timestamp()),
                vbat_mv=4680,
                battery_pct=95,
                metrics=(TelemMetric(bit=0, quality=MetricQuality.OK, raw=2510),),
            ),
            system_id=SYSTEM_ID,
            root_key=NODE_ROOT_KEY,
        )
        frame_msg = SimpleNamespace(
            topic=_frame_topic(GW_PRIMARY_ID),
            payload=_frame_envelope(
                gateway_id=GW_PRIMARY_ID,
                node_id=NODE_ID,
                raw_frame=telem_raw,
            ),
            qos=1,
            retain=False,
        )
        service._on_message(client, None, frame_msg)
        published_topics = [call.args[0] for call in client.publish.call_args_list]
        assert f"gh/v1/{SYSTEM_ID}/state/{NODE_ID}/telemetry" in published_topics
        assert f"gh/v1/{SYSTEM_ID}/state/{NODE_ID}/availability" in published_topics
        assert f"homeassistant/device/{NODE_ID}/config" in published_topics

        # 3) CMD_REQ + CMD_ACK(REJECT_CLOCK_UNSYNCED) via MQTT -> publishes TS1 on out/gateway/<gw>/tx
        client.publish.reset_mock()
        disp, _tx = coordinator.build_command_publish(
            node_id=NODE_ID,
            action_code=int(ActionCode.RELAY_SET),
            args=b"\x01\x01",
        )
        assert disp.status == "dispatched" and disp.command is not None

        ack_raw = encode_frame(
            header=FrameHeader(
                frame_type=FrameType.CMD_ACK,
                flags=0,
                src_short=NODE_SHORT,
                dst_short=GW_PRIMARY_SHORT,
                key_epoch=1,
                boot_id=7,
                seq=disp.command.cmd_id,
            ),
            body=CmdAckBody(
                path_version=1,
                status=CmdAckStatus.REJECT_CLOCK_UNSYNCED,
                executed_unix_s=0,
                cmd_high_water=0,
                effect_count=0,
            ),
            system_id=SYSTEM_ID,
            root_key=NODE_ROOT_KEY,
        )
        ack_msg = SimpleNamespace(
            topic=_frame_topic(GW_PRIMARY_ID),
            payload=_frame_envelope(
                gateway_id=GW_PRIMARY_ID,
                node_id=NODE_ID,
                raw_frame=ack_raw,
            ),
            qos=1,
            retain=False,
        )
        service._on_message(client, None, ack_msg)
        assert client.publish.call_count == 1
        tx_topic, *_ = client.publish.call_args.args
        tx_payload = json.loads(client.publish.call_args.kwargs["payload"].decode("utf-8"))
        assert tx_topic == gateway_tx_topic(SYSTEM_ID, GW_PRIMARY_ID)
        assert tx_payload["schema"] == "gh.lora.tx/1"
        assert tx_payload["kind"] == "time_sync"

        # 4) N3-W gh.relay/2 envelope on the same gateway frame topic is NOT hijacked by N3-L
        n3w_relay_msg = SimpleNamespace(
            topic=_frame_topic(GW_PRIMARY_ID),
            payload=json.dumps({"schema": "gh.relay/2", "frame_b64": "AAAA"}).encode("utf-8"),
            qos=1,
            retain=False,
        )
        assert service._on_n3l_message(n3w_relay_msg) is False
    finally:
        replay.close()
