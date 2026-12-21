from __future__ import annotations

import ast
import base64
import hashlib
import json
import py_compile
import re
import sqlite3
from datetime import UTC, datetime, timedelta
from pathlib import Path

from greenhouse_manager.runtime.config import Settings
from greenhouse_manager.runtime.ingest import TelemetryProcessor
from greenhouse_manager.runtime.n3l_ingress import N3lIngressCoordinator
from greenhouse_manager.runtime.n3l_router import (
    GatewayLease,
    LoraNodeRecord,
    N3lRouter,
)
from greenhouse_manager.runtime.n3l_store import N3lSqliteStore
from greenhouse_manager.runtime.n3l_wire import (
    ActionCode,
    CmdAckBody,
    CmdAckStatus,
    FrameHeader,
    FrameType,
    HandoverBody,
    HandoverReason,
    encode_frame,
)
from greenhouse_manager.runtime.n3w_canonical_ingress import N3wCanonicalIngressCoordinator
from greenhouse_manager.runtime.replay_registry import ReplayRegistry

REPO_ROOT = Path(__file__).resolve().parents[4]
RUNTIME_DIR = REPO_ROOT / "host/greenhouse-manager/src/greenhouse_manager/runtime"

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
BASE_TIME = datetime(2026, 12, 21, 0, 0, 0, tzinfo=UTC)


def _envelope(gateway_id: str, node_id: str, raw: bytes) -> bytes:
    return json.dumps(
        {
            "schema": "gh.lora.frame/1",
            "gateway_id": gateway_id,
            "node_id": node_id,
            "rx_ts_ms": 1766275200000,
            "rssi_dbm": -71,
            "channel": 23,
            "frame_b64": base64.b64encode(raw).decode("ascii"),
        }
    ).encode("utf-8")


def _status_payload(
    gateway_id: str, short_addr: int, *, uptime_s: int = 120, children: list[str] | None = None
) -> bytes:
    return json.dumps(
        {
            "schema": "gh.lora.gw-status/1",
            "gateway_id": gateway_id,
            "short_addr": short_addr,
            "uptime_s": uptime_s,
            "accepting_nodes": True,
            "mains_powered": True,
            "radio_healthy": True,
            "active_children": children or [],
            "tx_queue_depth": 0,
            "dropped_frames": 0,
            "fw_version": "n3l-m6-dev",
        }
    ).encode("utf-8")


def test_m6_08_diagnostics_snapshot_and_secret_redaction(tmp_path: Path) -> None:
    db_path = tmp_path / "n3l_diag.sqlite3"
    store = N3lSqliteStore(db_path)
    router = N3lRouter(system_id=SYSTEM_ID, store=store, ts1_cooldown_s=1)
    router.register_gateway_lease(
        GatewayLease(
            gateway_id=GW1_ID,
            system_id=SYSTEM_ID,
            short_addr=GW1_SHORT,
            expires_at=BASE_TIME + timedelta(days=1),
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
    router.bind_node_path(node_id=NODE_ID, gateway_id=GW1_ID, path_version=1, now=BASE_TIME)
    router.record_gateway_heartbeat(
        system_id=SYSTEM_ID,
        gateway_id=GW1_ID,
        short_addr=GW1_SHORT,
        uptime_s=240,
        accepting_nodes=True,
        mains_powered=True,
        radio_healthy=True,
        active_children=(NODE_ID,),
        fw_version="n3l-m6-dev",
        now=BASE_TIME,
    )

    replay = ReplayRegistry(tmp_path / "replay.sqlite3")
    try:
        ingress = N3lIngressCoordinator(
            router=router,
            processor=TelemetryProcessor(system_id=SYSTEM_ID),
            canonical=N3wCanonicalIngressCoordinator(
                replay_registry=replay,
                ingress_allowed=lambda _: True,
            ),
            cluster_link_key=CLUSTER_LINK_KEY,
        )
        disp = router.dispatch_command(
            node_id=NODE_ID, action_code=ActionCode.NOOP_PING, now=BASE_TIME
        )
        assert disp.status == "dispatched"

        snap = ingress.diagnostics_snapshot(now=BASE_TIME + timedelta(seconds=5))
        serialized = json.dumps(snap, sort_keys=True)
        # Strict secret redaction: neither root key nor cluster link key may ever appear.
        assert NODE_ROOT_KEY.hex() not in serialized.lower()
        assert CLUSTER_LINK_KEY.hex() not in serialized.lower()

        assert snap["schema"] == "gh.n3l.diagnostics/1"
        assert snap["profile"] == "Q-V1.2"
        assert snap["wire_version"] == 1
        assert snap["storage_backend"] == "sqlite"
        assert snap["cluster_link_key_configured"] is True
        assert snap["canonical_replay_enabled"] is True
        assert snap["counters"]["commands_dispatched"] == 1
        assert snap["counters"]["storage_errors"] == 0
        assert snap["gateways"][GW1_ID]["online"] is True
        assert snap["nodes"][NODE_ID]["active_gateway_id"] == GW1_ID
        assert snap["nodes"][NODE_ID]["cmd_high_water"] == 1
        assert snap["nodes"][NODE_ID]["in_flight_cmd_id"] == 1

        # Induce storage error and verify diagnostic counter reflects it.
        store.close()
        err_ts = router.issue_time_sync(node_id=NODE_ID, now=BASE_TIME + timedelta(seconds=5))
        assert err_ts.status == "rejected" and err_ts.code == "storage_error"
        snap_err = ingress.diagnostics_snapshot(now=BASE_TIME + timedelta(seconds=5))
        assert snap_err["counters"]["storage_errors"] == 1
    finally:
        replay.close()


def test_m6_08_adr0012_six_paths_and_a9_upgrade_rollback(tmp_path: Path) -> None:
    """Verify all 6 ADR-0012 review paths plus A9 upgrade/rollback high-water preservation."""
    db_path = tmp_path / "n3l_adr0012.sqlite3"
    replay_path = tmp_path / "replay_adr0012.sqlite3"

    def make_stack(now: datetime) -> tuple[N3lRouter, ReplayRegistry, N3lIngressCoordinator]:
        router = N3lRouter(system_id=SYSTEM_ID, state_db_path=db_path, ts1_cooldown_s=1)
        replay = ReplayRegistry(replay_path)
        ingress = N3lIngressCoordinator(
            router=router,
            processor=TelemetryProcessor(system_id=SYSTEM_ID),
            canonical=N3wCanonicalIngressCoordinator(
                replay_registry=replay,
                ingress_allowed=lambda nid: router.get_node(nid) is not None,
            ),
            cluster_link_key=CLUSTER_LINK_KEY,
        )
        return router, replay, ingress

    # --- Path 1: First deployment with NO active gateway -> initial_bind establishes single path ---
    r1, rep1, ing1 = make_stack(BASE_TIME)
    try:
        r1.register_gateway_lease(
            GatewayLease(
                gateway_id=GW1_ID,
                system_id=SYSTEM_ID,
                short_addr=GW1_SHORT,
                expires_at=BASE_TIME + timedelta(days=7),
            )
        )
        r1.register_gateway_lease(
            GatewayLease(
                gateway_id=GW2_ID,
                system_id=SYSTEM_ID,
                short_addr=GW2_SHORT,
                expires_at=BASE_TIME + timedelta(days=7),
            )
        )
        r1.register_node(
            LoraNodeRecord(
                node_id=NODE_ID,
                lora_short_addr=NODE_SHORT,
                lora_role="control_mains",
                lora_key_epoch=1,
                node_root_key=NODE_ROOT_KEY,
                last_boot_id=1,
            )
        )
        assert r1.get_route(NODE_ID) is None
        # Dispatch before any active route fails closed (no anonymous fallback).
        no_route = r1.dispatch_command(
            node_id=NODE_ID, action_code=ActionCode.NOOP_PING, now=BASE_TIME
        )
        assert no_route.status == "rejected" and no_route.code == "no_active_route"

        st1 = ing1.process_gateway_status(
            f"gh/v1/{SYSTEM_ID}/ingress/gateway/{GW1_ID}/status",
            _status_payload(GW1_ID, GW1_SHORT),
            received_at=BASE_TIME,
        )
        assert st1.status == "accepted"

        ho_init = encode_frame(
            system_id=SYSTEM_ID,
            root_key=CLUSTER_LINK_KEY,
            header=FrameHeader(
                frame_type=FrameType.HANDOVER,
                flags=0,
                src_short=NODE_SHORT,
                dst_short=GW1_SHORT,
                key_epoch=1,
                boot_id=1,
                seq=1,
            ),
            body=HandoverBody(
                new_path_version=1, prev_gw_short=0, reason=HandoverReason.INITIAL_BIND
            ),
        )
        res_init = ing1.process_gateway_frame(
            f"gh/v1/{SYSTEM_ID}/ingress/gateway/{GW1_ID}/{NODE_ID}/frame",
            _envelope(GW1_ID, NODE_ID, ho_init),
            received_at=BASE_TIME + timedelta(seconds=1),
        )
        assert res_init.status == "accepted"
        route1 = r1.get_route(NODE_ID)
        assert route1 is not None and route1.active_gateway_id == GW1_ID and route1.path_version == 1

        # Issue cmd_id=1 and ts1 sync_seq=1 on GW1 before failover.
        d1 = r1.dispatch_command(
            node_id=NODE_ID,
            action_code=ActionCode.NOOP_PING,
            now=BASE_TIME + timedelta(seconds=2),
        )
        assert d1.status == "dispatched" and d1.command is not None and d1.command.cmd_id == 1
        ts1 = r1.issue_time_sync(node_id=NODE_ID, now=BASE_TIME + timedelta(seconds=2))
        assert ts1.status == "issued" and ts1.sync_seq == 1

        # --- Path 2 & 3: Primary GW1 goes silent; candidate GW2 restarts and takes over ---
        t_gw2_reboot = BASE_TIME + timedelta(seconds=20)
        st2 = ing1.process_gateway_status(
            f"gh/v1/{SYSTEM_ID}/ingress/gateway/{GW2_ID}/status",
            _status_payload(GW2_ID, GW2_SHORT, uptime_s=10),
            received_at=t_gw2_reboot,
        )
        assert st2.status == "accepted"

        ho_failover = encode_frame(
            system_id=SYSTEM_ID,
            root_key=CLUSTER_LINK_KEY,
            header=FrameHeader(
                frame_type=FrameType.HANDOVER,
                flags=0,
                src_short=NODE_SHORT,
                dst_short=GW2_SHORT,
                key_epoch=1,
                boot_id=1,
                seq=2,
            ),
            body=HandoverBody(
                new_path_version=2,
                prev_gw_short=GW1_SHORT,
                reason=HandoverReason.CONTROL_FAILOVER,
            ),
        )
        res_ho = ing1.process_gateway_frame(
            f"gh/v1/{SYSTEM_ID}/ingress/gateway/{GW2_ID}/{NODE_ID}/frame",
            _envelope(GW2_ID, NODE_ID, ho_failover),
            received_at=t_gw2_reboot + timedelta(seconds=1),
        )
        assert res_ho.status == "accepted"
    finally:
        rep1.close()
        r1.close()

    # --- Path 4 & A9: Manager restarts mid-transition + simulated additive schema upgrade/rollback ---
    with sqlite3.connect(db_path) as conn:
        conn.execute("ALTER TABLE n3l_nodes ADD COLUMN future_a9_tag TEXT")
        conn.commit()

    r2, rep2, ing2 = make_stack(BASE_TIME + timedelta(seconds=25))
    try:
        route2 = r2.get_route(NODE_ID)
        assert route2 is not None and route2.active_gateway_id == GW2_ID and route2.path_version == 2

        # Candidate GW2 restarts again (uptime_s=5) and sends fresh heartbeat.
        t_after_restart = BASE_TIME + timedelta(seconds=25)
        st2_again = ing2.process_gateway_status(
            f"gh/v1/{SYSTEM_ID}/ingress/gateway/{GW2_ID}/status",
            _status_payload(GW2_ID, GW2_SHORT, uptime_s=5, children=[NODE_ID]),
            received_at=t_after_restart,
        )
        assert st2_again.status == "accepted"

        # --- Path 5: Late CMD_ACK from old GW1 on stale path_version=1 MUST be rejected ---
        stale_ack = encode_frame(
            system_id=SYSTEM_ID,
            root_key=NODE_ROOT_KEY,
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
                executed_unix_s=int(t_after_restart.timestamp()),
                cmd_high_water=1,
                effect_count=1,
            ),
        )
        res_stale = ing2.process_gateway_frame(
            f"gh/v1/{SYSTEM_ID}/ingress/gateway/{GW1_ID}/{NODE_ID}/frame",
            _envelope(GW1_ID, NODE_ID, stale_ack),
            received_at=t_after_restart,
        )
        assert res_stale.status == "rejected"

        # New command & TS1 on GW2 MUST continue monotonically (cmd_id=2, sync_seq=2; A9 preserved!).
        d2 = r2.dispatch_command(
            node_id=NODE_ID, action_code=ActionCode.NOOP_PING, now=t_after_restart
        )
        assert d2.status == "dispatched" and d2.command is not None
        assert d2.command.cmd_id == 2
        assert d2.command.gateway_id == GW2_ID
        assert d2.command.path_version == 2

        ts2 = r2.issue_time_sync(node_id=NODE_ID, now=t_after_restart)
        assert ts2.status == "issued" and ts2.sync_seq == 2

        # --- Path 6: Gateway retirement/revocation immediately blocks all further traffic ---
        r2.revoke_gateway_lease(GW2_ID)
        revoked_hb = ing2.process_gateway_status(
            f"gh/v1/{SYSTEM_ID}/ingress/gateway/{GW2_ID}/status",
            _status_payload(GW2_ID, GW2_SHORT, uptime_s=30, children=[NODE_ID]),
            received_at=t_after_restart + timedelta(seconds=5),
        )
        assert revoked_hb.status == "rejected" and revoked_hb.code == "gateway_lease_revoked"
        revoked_cmd = r2.dispatch_command(
            node_id=NODE_ID,
            action_code=ActionCode.NOOP_PING,
            now=t_after_restart + timedelta(seconds=15),
        )
        assert revoked_cmd.status == "rejected" and revoked_cmd.code == "gateway_lease_revoked"
    finally:
        rep2.close()
        r2.close()


def test_m6_08_module_lifecycle_reachability_and_boundaries() -> None:
    """Enforce docs/development/module-lifecycle-rules.md on all new N3-L modules."""

    def local_runtime_imports(module_name: str) -> set[str]:
        path = RUNTIME_DIR / f"{module_name}.py"
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        found: set[str] = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.ImportFrom):
                if node.level == 1 and node.module:
                    found.add(node.module.split(".")[0])
                elif node.module and node.module.startswith("greenhouse_manager.runtime."):
                    found.add(node.module.split(".")[2])
                elif node.module and (
                    node.module.startswith("greenhouse_manager.ops")
                    or node.module.startswith("greenhouse_manager.bootstrap")
                ):
                    raise AssertionError(
                        f"Forbidden dependency direction in runtime/{module_name}.py -> {node.module}"
                    )
            elif isinstance(node, ast.Import):
                for alias in node.names:
                    if alias.name.startswith(
                        ("greenhouse_manager.ops", "greenhouse_manager.bootstrap")
                    ):
                        raise AssertionError(
                            f"Forbidden dependency direction in runtime/{module_name}.py -> {alias.name}"
                        )
        return found

    # BFS from formal CLI entrypoint greenhouse_manager.runtime.app
    visited: set[str] = set()
    queue = ["app"]
    while queue:
        mod = queue.pop()
        if mod in visited or not (RUNTIME_DIR / f"{mod}.py").exists():
            continue
        visited.add(mod)
        for dep in local_runtime_imports(mod):
            if dep not in visited:
                queue.append(dep)

    for required_n3l in ("n3l_wire", "n3l_store", "n3l_router", "n3l_ingress"):
        assert required_n3l in visited, (
            f"Orphan module violation: {required_n3l}.py not reachable from runtime/app.py"
        )

    # protocols/lora/ must contain only frozen contract files (no handoffs/logs).
    lora_proto_dir = REPO_ROOT / "protocols/lora"
    allowed_names = {
        "core-pin.json",
        "gh-n3l-wire-v1.md",
        "gh-n3l-mqtt-v1.md",
        "n3l-v1-test-vectors.json",
        "gh.lora.frame-1.schema.json",
        "gh.lora.tx-1.schema.json",
        "gh.lora.gw-status-1.schema.json",
    }
    actual_names = {p.name for p in lora_proto_dir.rglob("*") if p.is_file()}
    assert actual_names == allowed_names


def test_m6_08_compatibility_pin_and_esphome_templates_precheck() -> None:
    """Verify core-pin SHA-256, component packaging, aligned templates, and safety defaults."""
    # 1. Default safety switch remains False.
    assert Settings(system_id=SYSTEM_ID).n3l_enabled is False

    # 2. core-pin.json SHA-256 matches both vendored Greenhouse-LoRa-Core files.
    pin = json.loads((REPO_ROOT / "protocols/lora/core-pin.json").read_text(encoding="utf-8"))
    assert pin["profile"] == "Q-V1.2"
    assert pin["isolation_boundary"]["main_merge_authorized"] is False
    for entry in pin["synced_files"]:
        target = REPO_ROOT / entry["local_path"]
        assert hashlib.sha256(target.read_bytes()).hexdigest() == entry["sha256"]

    # 3. All 3 ESPHome component __init__.py compile cleanly and bundle ewm22m.hpp.
    for comp in ("greenhouse_n3l_core", "greenhouse_n3l_node", "greenhouse_n3l_gateway"):
        init_py = REPO_ROOT / "firmware/esphome_rc/components" / comp / "__init__.py"
        py_compile.compile(str(init_py), doraise=True)
    core_init = (
        REPO_ROOT / "firmware/esphome_rc/components/greenhouse_n3l_core/__init__.py"
    ).read_text(encoding="utf-8")
    assert "add_extra_build_file" in core_init and "greenhouse_lora/ewm22m.hpp" in core_init

    # 4. All 3 ESPHome YAML templates share consistent RF params, 10 dBm default, and !secret keys.
    hex64_re = re.compile(r"\b[0-9a-fA-F]{64}\b")
    mac_re = re.compile(r"\b(?:[0-9A-Fa-f]{2}:){5}[0-9A-Fa-f]{2}\b")
    templates = {
        "gw": REPO_ROOT / "firmware/esphome_rc/n3l/gateway_mains.yml",
        "ctrl": REPO_ROOT / "firmware/esphome_rc/n3l/node_control_mains.yml",
        "bat": REPO_ROOT / "firmware/esphome_rc/n3l/node_sensor_battery.yml",
    }
    texts = {k: p.read_text(encoding="utf-8") for k, p in templates.items()}
    for name, txt in texts.items():
        assert "min_version: 2026.4.3" in txt, f"{name} missing min_version"
        assert "gh_lab_01" in txt, f"{name} system_id mismatch"
        assert "0x42" in txt, f"{name} net_id mismatch"
        assert '"23"' in txt, f"{name} channel mismatch"
        assert "!secret n3l_cluster_link_key_hex" in txt, f"{name} missing !secret link key"
        assert hex64_re.search(txt) is None, f"{name} must not hardcode 64-hex key"
        assert mac_re.search(txt) is None, f"{name} must not hardcode real MAC"

    # Gateway SNTP time source (P2-1).
    assert "platform: sntp" in texts["gw"]

    # Battery template probe_interval < (telem_period - telem_jitter) (KF-180 / P2-2).
    assert "telem_period: 45s" in texts["bat"]
    assert "telem_jitter: 5s" in texts["bat"]
    assert "probe_interval: 30s" in texts["bat"]
