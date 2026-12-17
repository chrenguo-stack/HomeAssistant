from __future__ import annotations

import json
import subprocess
from datetime import UTC, datetime, timedelta
from pathlib import Path

from greenhouse_manager.runtime.ingest import TelemetryProcessor
from greenhouse_manager.runtime.n3l_ingress import N3lIngressCoordinator
from greenhouse_manager.runtime.n3l_router import GatewayLease, LoraNodeRecord, N3lRouter
from greenhouse_manager.runtime.n3w_canonical_ingress import N3wCanonicalIngressCoordinator
from greenhouse_manager.runtime.replay_registry import ReplayRegistry

REPO_ROOT = Path(__file__).resolve().parents[4]
SYSTEM_ID = "gh_lab_01"
NODE_ROOT_KEY = bytes(range(0x00, 0x20))
CLUSTER_LINK_KEY = bytes(range(0xA0, 0xC0))


def _compile_bridge(tmp_path: Path) -> Path:
    binary = tmp_path / "n3l_cross_lang_bridge"
    core = REPO_ROOT / "firmware/esphome_rc/components/greenhouse_n3l_core"
    node = REPO_ROOT / "firmware/esphome_rc/components/greenhouse_n3l_node"
    gw = REPO_ROOT / "firmware/esphome_rc/components/greenhouse_n3l_gateway"
    harness = REPO_ROOT / "firmware/esphome_rc/tests/n3l_cross_lang_bridge.cpp"
    cmd = [
        "g++",
        "-std=c++17",
        "-O2",
        "-g",
        "-Wall",
        "-Wextra",
        "-Werror",
        "-fsanitize=address,undefined",
        "-DN3L_USE_OPENSSL",
        f"-I{core}",
        f"-I{node}",
        f"-I{gw}",
        str(core / "ewm22m.cpp"),
        str(core / "n3l_crypto.cpp"),
        str(core / "n3l_wire.cpp"),
        str(core / "n3l_clock.cpp"),
        str(core / "n3l_state_store.cpp"),
        str(node / "n3l_node.cpp"),
        str(gw / "n3l_gateway.cpp"),
        str(harness),
        "-lcrypto",
        "-o",
        str(binary),
    ]
    proc = subprocess.run(cmd, capture_output=True, text=True, check=False)
    assert proc.returncode == 0, f"C++ bridge compile failed:\n{proc.stderr}"
    return binary


def _send_cmd(proc: subprocess.Popen[str], line: str) -> list[str]:
    assert proc.stdin is not None and proc.stdout is not None
    proc.stdin.write(line + "\n")
    proc.stdin.flush()
    lines: list[str] = []
    while True:
        out = proc.stdout.readline()
        assert out != "", "C++ bridge terminated unexpectedly"
        stripped = out.strip()
        if stripped in ("OK", "END"):
            return lines
        lines.append(stripped)


def _parse_status(lines: list[str]) -> dict[str, int]:
    for line in lines:
        if line.startswith("NODE_STATUS "):
            result: dict[str, int] = {}
            for item in line.split()[1:]:
                k, v = item.split("=", 1)
                result[k] = int(v)
            return result
    raise AssertionError(f"NODE_STATUS missing in {lines}")


def test_full_stack_cpp_node_dual_gateway_to_python_t1_e2e(tmp_path: Path) -> None:
    binary = _compile_bridge(tmp_path)
    t0 = datetime(2026, 12, 17, 12, 0, 0, tzinfo=UTC)

    router = N3lRouter(system_id=SYSTEM_ID, ts1_cooldown_s=1)
    router.register_gateway_lease(
        GatewayLease(
            gateway_id="gw_lab_01",
            system_id=SYSTEM_ID,
            short_addr=1,
            expires_at=t0 + timedelta(hours=24),
        )
    )
    router.register_gateway_lease(
        GatewayLease(
            gateway_id="gw_lab_02",
            system_id=SYSTEM_ID,
            short_addr=3,
            expires_at=t0 + timedelta(hours=24),
        )
    )
    router.register_node(
        LoraNodeRecord(
            node_id="node_lab_02",
            lora_short_addr=2,
            lora_role="control_mains",
            lora_key_epoch=1,
            node_root_key=NODE_ROOT_KEY,
            last_boot_id=1,
        )
    )
    router.bind_node_path(
        node_id="node_lab_02",
        gateway_id="gw_lab_01",
        path_version=1,
        now=t0,
    )

    registry = ReplayRegistry(tmp_path / "replay.sqlite3")
    processor = TelemetryProcessor(system_id=SYSTEM_ID)
    canonical = N3wCanonicalIngressCoordinator(
        replay_registry=registry,
        ingress_allowed=lambda _node_id: True,
    )
    ingress = N3lIngressCoordinator(
        router=router,
        processor=processor,
        canonical=canonical,
        cluster_link_key=CLUSTER_LINK_KEY,
    )

    proc = subprocess.Popen(
        [str(binary)],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )
    try:
        def feed_mqtt_events(
            events: list[str], now_dt: datetime
        ) -> tuple[list[tuple[str, str, dict]], list[tuple[str, str]]]:
            auto_txs: list[tuple[str, str, dict]] = []
            canonical_topics: list[tuple[str, str]] = []
            for ev in events:
                if ev.startswith("MQTT_STATUS "):
                    _, _gw, topic, payload = ev.split(" ", 3)
                    st = ingress.process_gateway_status(topic, payload, received_at=now_dt)
                    assert st.status == "accepted", f"GW status rejected: {st}"
                elif ev.startswith("MQTT_FRAME "):
                    _, _gw, topic, payload = ev.split(" ", 3)
                    res = ingress.process_gateway_frame(topic, payload, received_at=now_dt)
                    assert res.status in ("accepted", "duplicate"), f"Frame rejected: {res}"
                    for msg in res.messages:
                        if "/out/gateway/" in msg.topic and msg.topic.endswith("/tx"):
                            gw_id = msg.topic.split("/")[5]
                            auto_txs.append((gw_id, msg.topic, msg.payload))
                        elif "/state/" in msg.topic:
                            canonical_topics.append((msg.topic, res.frame_type or ""))
            return auto_txs, canonical_topics

        # 1. Cold-boot TELEM via primary GW -> Python canonical telemetry; standby GW2 strictly silent.
        unix0 = int(t0.timestamp())
        events = _send_cmd(proc, f"TELEM 2000 {unix0} 2345")
        auto_txs, state_msgs = feed_mqtt_events(events, t0)
        assert not auto_txs
        assert any(t.endswith("/state/node_lab_02/telemetry") for t, _ in state_msgs)
        st = _parse_status(_send_cmd(proc, "STATUS"))
        assert st["boot_id"] == 1
        assert st["gw1_up"] == 1
        assert st["gw2_up"] == 0
        assert st["gw2_standby_ignored"] >= 1

        # 2. Pre-TS1 cmd -> C++ node rejects CLOCK_UNSYNCED -> Python auto-issues TS1 -> node locks clock.
        t1 = t0 + timedelta(seconds=5)
        disp1, tx_msg1 = ingress.build_command_publish(
            node_id="node_lab_02", action_code=0x0010, args=b"\x01\x01", now=t1
        )
        assert disp1.status == "dispatched" and tx_msg1 is not None
        events = _send_cmd(
            proc, f"MQTT_TX gw_lab_01 7000 {int(t1.timestamp())} {json.dumps(tx_msg1.payload)}"
        )
        auto_txs, _ = feed_mqtt_events(events, t1)
        # Python T1 must auto-emit TS1 in response to REJECT_CLOCK_UNSYNCED.
        assert len(auto_txs) == 1
        ts1_gw, _ts1_topic, ts1_payload = auto_txs[0]
        assert ts1_gw == "gw_lab_01" and ts1_payload["kind"] == "time_sync"
        st = _parse_status(_send_cmd(proc, "STATUS"))
        assert st["effects"] == 0 and st["cmd_hw"] == 0

        # Deliver TS1 to C++ node via GW1.
        t2 = t1 + timedelta(seconds=1)
        _send_cmd(proc, f"MQTT_TX gw_lab_01 8000 {int(t2.timestamp())} {json.dumps(ts1_payload)}")

        # 3. Issue authorized command after TS1 -> C++ node executes ONCE and returns EXEC_OK.
        t3 = t2 + timedelta(seconds=1)
        disp2, tx_msg2 = ingress.build_command_publish(
            node_id="node_lab_02", action_code=0x0010, args=b"\x01\x01", now=t3
        )
        assert disp2.status == "dispatched" and disp2.command is not None and tx_msg2 is not None
        events = _send_cmd(
            proc, f"MQTT_TX gw_lab_01 9000 {int(t3.timestamp())} {json.dumps(tx_msg2.payload)}"
        )
        auto_txs, _ = feed_mqtt_events(events, t3)
        assert not auto_txs
        st = _parse_status(_send_cmd(proc, "STATUS"))
        assert st["effects"] == 1 and st["cmd_hw"] == disp2.command.cmd_id

        # 4. Primary GW1 outage -> C++ node probes, times out, sends HANDOVER to GW2 -> T1 switches route.
        _send_cmd(proc, "SET_GW_ONLINE gw_lab_01 0")
        handover_seen = False
        now_ms = 9000
        now_dt = t3
        for _ in range(16):
            now_ms += 2000
            now_dt += timedelta(seconds=2)
            events = _send_cmd(proc, f"POLL {now_ms} {int(now_dt.timestamp())}")
            for ev in events:
                if ev.startswith("MQTT_FRAME gw_lab_02 "):
                    _, _gw, topic, payload = ev.split(" ", 3)
                    res = ingress.process_gateway_frame(topic, payload, received_at=now_dt)
                    assert res.status == "accepted", f"Handover rejected: {res}"
                    if res.frame_type == "handover":
                        handover_seen = True
                elif ev.startswith("MQTT_STATUS "):
                    _, _gw, topic, payload = ev.split(" ", 3)
                    ingress.process_gateway_status(topic, payload, received_at=now_dt)
            if handover_seen:
                break
        assert handover_seen, "C++ node failed to complete HANDOVER to backup GW2 within 32s"
        route = router.get_route("node_lab_02")
        assert route is not None
        assert route.active_gateway_id == "gw_lab_02"
        assert route.path_version == 2

        # 5. Post-failover command via backup GW2 -> executes ONCE (effects=2), cross-GW replay rejected.
        now_ms += 1000
        now_dt += timedelta(seconds=1)
        disp3, tx_msg3 = ingress.build_command_publish(
            node_id="node_lab_02", action_code=0x0010, args=b"\x01\x00", now=now_dt
        )
        assert disp3.status == "dispatched" and disp3.command is not None and tx_msg3 is not None
        assert "/out/gateway/gw_lab_02/tx" in tx_msg3.topic
        events = _send_cmd(
            proc, f"MQTT_TX gw_lab_02 {now_ms} {int(now_dt.timestamp())} {json.dumps(tx_msg3.payload)}"
        )
        feed_mqtt_events(events, now_dt)
        st = _parse_status(_send_cmd(proc, "STATUS"))
        assert st["effects"] == 2 and st["cmd_hw"] == disp3.command.cmd_id and st["active_gw"] == 3

        # Replaying old tx_msg2 (stale path_version=1, old cmd_id) on GW2 must be rejected at GW2 & node.
        replay_out = _send_cmd(
            proc, f"MQTT_TX gw_lab_02 {now_ms + 500} {int(now_dt.timestamp())} {json.dumps(tx_msg2.payload)}"
        )
        assert any(line.startswith("TX_RESULT ") and line != "TX_RESULT 0" for line in replay_out)
        st = _parse_status(_send_cmd(proc, "STATUS"))
        assert st["effects"] == 2

        # 6. Cold reboot C++ node -> boot_id 1->2, cmd_hw & backup GW preserved, clock resets unsynced.
        now_ms += 2000
        now_dt += timedelta(seconds=2)
        _send_cmd(proc, f"REBOOT_NODE {now_ms}")
        events = _send_cmd(proc, f"TELEM {now_ms + 500} {int(now_dt.timestamp())} 2410")
        feed_mqtt_events(events, now_dt)
        st = _parse_status(_send_cmd(proc, "STATUS"))
        assert st["boot_id"] == 2 and st["cmd_hw"] == disp3.command.cmd_id and st["active_gw"] == 3

        # Command after reboot must first trigger CLOCK_UNSYNCED -> automatic TS1 for boot_id=2 -> EXEC_OK.
        now_ms += 1000
        now_dt += timedelta(seconds=1)
        disp4, tx_msg4 = ingress.build_command_publish(
            node_id="node_lab_02", action_code=0x0001, now=now_dt
        )
        assert disp4.status == "dispatched" and tx_msg4 is not None
        events = _send_cmd(
            proc, f"MQTT_TX gw_lab_02 {now_ms} {int(now_dt.timestamp())} {json.dumps(tx_msg4.payload)}"
        )
        auto_txs, _ = feed_mqtt_events(events, now_dt)
        assert len(auto_txs) == 1 and auto_txs[0][0] == "gw_lab_02"
        assert auto_txs[0][2]["kind"] == "time_sync"
        st = _parse_status(_send_cmd(proc, "STATUS"))
        assert st["effects"] == 2

        # Deliver fresh TS1 for boot_id=2, then issue cmd_id=5 -> EXEC_OK (effects=3).
        now_ms += 500
        now_dt += timedelta(seconds=1)
        _send_cmd(proc, f"MQTT_TX gw_lab_02 {now_ms} {int(now_dt.timestamp())} {json.dumps(auto_txs[0][2])}")
        now_ms += 500
        now_dt += timedelta(seconds=1)
        disp5, tx_msg5 = ingress.build_command_publish(
            node_id="node_lab_02", action_code=0x0001, now=now_dt
        )
        assert disp5.status == "dispatched" and disp5.command is not None and tx_msg5 is not None
        events = _send_cmd(
            proc, f"MQTT_TX gw_lab_02 {now_ms} {int(now_dt.timestamp())} {json.dumps(tx_msg5.payload)}"
        )
        feed_mqtt_events(events, now_dt)
        st = _parse_status(_send_cmd(proc, "STATUS"))
        assert st["effects"] == 3 and st["cmd_hw"] == disp5.command.cmd_id

        _send_cmd(proc, "QUIT")
    finally:
        if proc.stdin and not proc.stdin.closed:
            proc.stdin.close()
        proc.wait(timeout=5)
        stderr_out = proc.stderr.read() if proc.stderr else ""
        assert proc.returncode == 0, f"C++ bridge exited {proc.returncode}:\n{stderr_out}"
