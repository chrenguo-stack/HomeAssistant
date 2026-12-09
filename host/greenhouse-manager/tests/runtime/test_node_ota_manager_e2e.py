from __future__ import annotations

import datetime
import ipaddress
import json
import ssl
import urllib.error
import urllib.request
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from cryptography.x509.oid import NameOID

from greenhouse_manager.ops.node_ota_release_cli import (
    build_signed_node_ota_channel,
    generate_signer_bundle,
)
from greenhouse_manager.runtime.config import Settings
from greenhouse_manager.runtime.ha_node_ota import (
    HomeAssistantNodeOtaSurface,
    build_node_ota_install_payload,
)
from greenhouse_manager.runtime.mqtt_service import ManagerMqttService
from greenhouse_manager.runtime.n3w_manager_runtime_wiring import build_manager_mqtt_service
from greenhouse_manager.runtime.node_ota_contract import (
    NodeOtaContractError,
    NodeUpgradeDecision,
    parse_trust_policy,
    verify_node_ota_release,
)
from greenhouse_manager.runtime.node_ota_http import NodeOtaDownloadServer
from greenhouse_manager.runtime.node_ota_manager import (
    NodeOtaDownloadForbidden,
    NodeOtaManager,
    sha256_file,
)
from greenhouse_manager.runtime.topics import (
    node_ota_command_topic,
    node_ota_ha_attributes_topic,
    node_ota_ha_control_topic,
    node_ota_ha_state_topic,
    node_ota_status_topic,
)


def _generate_loopback_tls(tmp_path: Path) -> tuple[Path, Path, Path]:
    ca_key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    ca_name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "Greenhouse Test CA")])
    now = datetime.datetime.now(datetime.UTC)
    ca_cert = (
        x509.CertificateBuilder()
        .subject_name(ca_name)
        .issuer_name(ca_name)
        .public_key(ca_key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - datetime.timedelta(days=1))
        .not_valid_after(now + datetime.timedelta(days=7))
        .add_extension(x509.BasicConstraints(ca=True, path_length=None), critical=True)
        .sign(ca_key, hashes.SHA256())
    )

    srv_key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    srv_name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "127.0.0.1")])
    srv_cert = (
        x509.CertificateBuilder()
        .subject_name(srv_name)
        .issuer_name(ca_name)
        .public_key(srv_key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - datetime.timedelta(days=1))
        .not_valid_after(now + datetime.timedelta(days=7))
        .add_extension(
            x509.SubjectAlternativeName(
                [
                    x509.IPAddress(ipaddress.IPv4Address("127.0.0.1")),
                    x509.DNSName("localhost"),
                ]
            ),
            critical=False,
        )
        .sign(ca_key, hashes.SHA256())
    )

    ca_pem = tmp_path / "ca.pem"
    srv_pem = tmp_path / "server.pem"
    srv_key_pem = tmp_path / "server.key"
    ca_pem.write_bytes(ca_cert.public_bytes(serialization.Encoding.PEM))
    srv_pem.write_bytes(srv_cert.public_bytes(serialization.Encoding.PEM))
    srv_key_pem.write_bytes(
        srv_key.private_bytes(
            serialization.Encoding.PEM,
            serialization.PrivateFormat.PKCS8,
            serialization.NoEncryption(),
        )
    )
    return ca_pem, srv_pem, srv_key_pem


def _build_signed_channel(
    tmp_path: Path,
    *,
    fw_version: str = "F1.0-RC2-N3W-TARGET-0.4",
    fw_build_seq: int = 4,
    minimum_from_seq: int = 2,
    sequence: int = 1,
    expires_at_unix: int = 1_900_000_000,
    key_dir: Path | None = None,
    channel_name: str = "channel",
) -> tuple[Path, Path, bytes]:
    if key_dir is None:
        key_dir = tmp_path / "keys"
        generate_signer_bundle(
            output_dir=key_dir,
            base_url="https://ota.hahub.top/node",
            minimum_index_sequence=1,
            passphrase=None,
        )
    fw_bytes = b"\xe9" + bytes([fw_build_seq & 0xFF]) * (70 * 1024 - 1)
    fw_file = tmp_path / f"fw_{fw_build_seq}.bin"
    fw_file.write_bytes(fw_bytes)
    channel_dir = tmp_path / channel_name
    build_signed_node_ota_channel(
        trust_path=key_dir / "trust.json",
        private_key_path=key_dir / "node-ota-signer.pem",
        firmware_bin_path=fw_file,
        output_dir=channel_dir,
        hardware_model="greenhouse-wifi-c6",
        fw_version=fw_version,
        fw_build_seq=fw_build_seq,
        minimum_from_seq=minimum_from_seq,
        source_commit_sha="0123456789abcdef0123456789abcdef01234567",
        release_notes=f"Release {fw_version}",
        sequence=sequence,
        expires_at_unix=expires_at_unix,
        passphrase=None,
    )
    return key_dir / "trust.json", channel_dir, fw_bytes


def _https_get(url: str, *, token: str, ca_pem: Path) -> tuple[int, bytes]:
    ctx = ssl.create_default_context(cafile=str(ca_pem))
    req = urllib.request.Request(
        url,
        headers={"Authorization": f"Bearer {token}"},
        method="GET",
    )
    try:
        with urllib.request.urlopen(req, timeout=5.0, context=ctx) as resp:
            return int(resp.status), resp.read()
    except urllib.error.HTTPError as exc:
        return int(exc.code), exc.read()


def _status_bytes(
    *,
    node_id: str,
    fw_version: str,
    fw_build_seq: int,
    state: str,
    progress_pct: int = 0,
    job_id: str | None = None,
    error_code: str | None = None,
    target_fw_version: str | None = None,
    target_fw_build_seq: int | None = None,
    hardware_model: str = "greenhouse-wifi-c6",
) -> bytes:
    return json.dumps(
        {
            "schema": "gh.node-ota.status/1",
            "node_id": node_id,
            "hardware_model": hardware_model,
            "current_fw_version": fw_version,
            "current_fw_build_seq": fw_build_seq,
            "job_id": job_id,
            "state": state,
            "progress_pct": progress_pct,
            "error_code": error_code,
            "target_fw_version": target_fw_version,
            "target_fw_build_seq": target_fw_build_seq,
        },
        separators=(",", ":"),
        sort_keys=True,
    ).encode("utf-8")


def test_remote_sync_rollback_protection_and_readonly_cache(tmp_path: Path) -> None:
    trust_path, chan_v1, fw_v1 = _build_signed_channel(
        tmp_path, fw_version="F1.0-RC2-N3W-TARGET-0.4", fw_build_seq=4, sequence=2, channel_name="ch2"
    )
    _, chan_old, _ = _build_signed_channel(
        tmp_path,
        fw_version="F1.0-RC2-N3W-TARGET-0.3",
        fw_build_seq=3,
        sequence=1,
        key_dir=trust_path.parent,
        channel_name="ch1",
    )

    now = [1_800_000_000]

    def fake_fetcher(url: str, max_bytes: int) -> bytes:
        rel = url.removeprefix("https://ota.hahub.top/node/")
        data = (chan_v1 / rel).read_bytes()
        assert len(data) <= max_bytes
        return data

    mgr = NodeOtaManager(
        system_id="sys01",
        trust_path=trust_path,
        cache_dir=tmp_path / "cache",
        db_path=tmp_path / "state.sqlite3",
        advertised_host="127.0.0.1",
        http_port=47115,
        clock=lambda: now[0],
        https_fetcher=fake_fetcher,
    )
    try:
        synced = mgr.sync_from_remote()
        assert "greenhouse-wifi-c6" in synced
        cached = synced["greenhouse-wifi-c6"]
        assert cached.release.fw_build_seq == 4
        assert (cached.firmware_bin_path.stat().st_mode & 0o777) == 0o444
        assert cached.firmware_bin_path.read_bytes() == fw_v1
        assert sha256_file(cached.firmware_bin_path) == cached.release.firmware.sha256

        # Sequence rollback (2 -> 1) must be rejected even with valid Ed25519 signature.
        with pytest.raises(NodeOtaContractError) as exc_info:
            mgr.sync_from_local_channel(chan_old)
        assert exc_info.value.code == "node_ota_index_sequence_rollback"
    finally:
        mgr.close()


def test_e2e_multi_batch_rollout_concurrency_one_tls_download_and_ha_surface(
    tmp_path: Path,
) -> None:
    trust_path, chan_dir, expected_fw = _build_signed_channel(
        tmp_path,
        fw_version="F1.0-RC2-N3W-TARGET-0.4",
        fw_build_seq=4,
        minimum_from_seq=2,
        sequence=1,
    )
    trust = parse_trust_policy(trust_path.read_bytes())
    ca_pem, srv_pem, srv_key = _generate_loopback_tls(tmp_path)

    now = [1_800_000_000]
    mgr = NodeOtaManager(
        system_id="sys01",
        trust_path=trust_path,
        cache_dir=tmp_path / "cache",
        db_path=tmp_path / "state.sqlite3",
        advertised_host="127.0.0.1",
        http_port=0,
        max_concurrent_jobs=1,
        job_timeout_s=300,
        download_token_ttl_s=180,
        clock=lambda: now[0],
    )
    server = NodeOtaDownloadServer(
        mgr,
        bind_host="127.0.0.1",
        port=0,
        cert_file=srv_pem,
        key_file=srv_key,
        allow_loopback=True,
    )
    mgr.http_port = server.server_port
    server.start()

    published: list[tuple[str, dict[str, Any] | bytes, int, bool]] = []
    settings = Settings(
        system_id="sys01",
        mqtt_host="127.0.0.1",
        mqtt_port=1883,
        ha_discovery_enabled=True,
    )
    service = ManagerMqttService(settings, node_ota_manager=mgr)
    service._publish = lambda msg, **_kw: (  # type: ignore[method-assign]
        published.append((msg.topic, msg.payload, msg.qos, msg.retain)) or True
    )

    try:
        mgr.sync_from_local_channel(chan_dir)

        # Two Wi-Fi direct nodes (Batch 1) report boot IDLE status at seq=3,
        # and one pure relay child node reports telemetry via relay.
        for nid in ("node_01", "node_02"):
            service._on_node_ota_message(
                SimpleNamespace(
                    topic=node_ota_status_topic("sys01", nid),
                    payload=_status_bytes(
                        node_id=nid,
                        fw_version="F1.0-RC2-N3W-TARGET-0.3",
                        fw_build_seq=3,
                        state="IDLE",
                    ),
                    qos=1,
                    retain=False,
                )
            )
        service._observe_node_ota_telemetry(
            "node_relay_04",
            fw_version="F1.0-RC2-N3W-TARGET-0.3",
            ingress_source="relay",
        )

        # Verify HA discovery for relay node omits command_topic and shows Chinese notice.
        relay_proj = mgr.project_node("node_relay_04")
        assert relay_proj is not None
        assert relay_proj.relay_only is True
        assert relay_proj.installable is False
        assert "直连 Wi-Fi" in (relay_proj.notice or "")

        surface = HomeAssistantNodeOtaSurface(system_id="sys01")
        relay_msgs = {m.topic: m.payload for m in surface.messages(relay_proj)}
        assert "command_topic" not in relay_msgs[surface.discovery_topic("node_relay_04")]
        assert relay_msgs[node_ota_ha_attributes_topic("sys01", "node_relay_04")][
            "direct_wifi_required"
        ] is True

        # Retained or QoS 0 HA install trigger must be rejected.
        published.clear()
        install_payload = build_node_ota_install_payload(
            fw_version="F1.0-RC2-N3W-TARGET-0.4",
            fw_build_seq=4,
        ).encode("utf-8")
        service._on_node_ota_message(
            SimpleNamespace(
                topic=node_ota_ha_control_topic("sys01", "node_01"),
                payload=install_payload,
                qos=1,
                retain=True,
            )
        )
        assert not any(t == node_ota_command_topic("sys01", "node_01") for t, *_ in published)

        # User clicks upgrade on BOTH node_01 and node_02 -> concurrency=1 dispatches
        # node_01 immediately and queues node_02!
        published.clear()
        service._on_node_ota_message(
            SimpleNamespace(
                topic=node_ota_ha_control_topic("sys01", "node_01"),
                payload=install_payload,
                qos=1,
                retain=False,
            )
        )
        service._on_node_ota_message(
            SimpleNamespace(
                topic=node_ota_ha_control_topic("sys01", "node_02"),
                payload=install_payload,
                qos=1,
                retain=False,
            )
        )

        cmd_msgs = [
            (t, p, q, r)
            for t, p, q, r in published
            if t.endswith("/ota/command")
        ]
        assert len(cmd_msgs) == 1
        cmd_topic, cmd_doc, cmd_qos, cmd_retain = cmd_msgs[0]
        assert cmd_topic == node_ota_command_topic("sys01", "node_01")
        assert cmd_qos == 1 and cmd_retain is False
        assert isinstance(cmd_doc, dict)
        job1_id = cmd_doc["job_id"]
        token1 = cmd_doc["download_token"]
        assert mgr.project_node("node_02").record.state == "QUEUED"  # type: ignore[union-attr]

        # Fake ESP32-C6 node_01 pulls release.json, release.json.sig, firmware.ota.bin over TLS.
        st_rel, rel_bytes = _https_get(cmd_doc["release_url"], token=token1, ca_pem=ca_pem)
        st_sig, sig_bytes = _https_get(cmd_doc["release_sig_url"], token=token1, ca_pem=ca_pem)
        st_fw, fw_bytes = _https_get(cmd_doc["firmware_url"], token=token1, ca_pem=ca_pem)
        assert (st_rel, st_sig, st_fw) == (200, 200, 200)
        assert fw_bytes == expected_fw
        verified_rel = verify_node_ota_release(
            trust, None, rel_bytes, sig_bytes, now_unix=now[0]
        )
        assert verified_rel.fw_build_seq == 4

        # Second download of firmware.ota.bin with same one-time token must fail 403!
        st_replay, _ = _https_get(cmd_doc["firmware_url"], token=token1, ca_pem=ca_pem)
        assert st_replay == 403

        # Wrong token rejected 403.
        st_bad, _ = _https_get(
            cmd_doc["release_url"], token="wrong_token_0123456789", ca_pem=ca_pem
        )
        assert st_bad == 403

        # Fake node_01 reports DOWNLOADING 50%, then post-boot SUCCEEDED at seq=4.
        published.clear()
        service._on_node_ota_message(
            SimpleNamespace(
                topic=node_ota_status_topic("sys01", "node_01"),
                payload=_status_bytes(
                    node_id="node_01",
                    fw_version="F1.0-RC2-N3W-TARGET-0.3",
                    fw_build_seq=3,
                    state="DOWNLOADING",
                    progress_pct=50,
                    job_id=job1_id,
                    target_fw_version="F1.0-RC2-N3W-TARGET-0.4",
                    target_fw_build_seq=4,
                ),
                qos=1,
                retain=False,
            )
        )
        state_updates = [
            p for t, p, *_ in published if t == node_ota_ha_state_topic("sys01", "node_01")
        ]
        assert state_updates[-1]["in_progress"] is True  # type: ignore[index]
        assert state_updates[-1]["update_percentage"] == 50  # type: ignore[index]

        published.clear()
        service._on_node_ota_message(
            SimpleNamespace(
                topic=node_ota_status_topic("sys01", "node_01"),
                payload=_status_bytes(
                    node_id="node_01",
                    fw_version="F1.0-RC2-N3W-TARGET-0.4",
                    fw_build_seq=4,
                    state="SUCCEEDED",
                    progress_pct=100,
                    job_id=job1_id,
                    target_fw_version="F1.0-RC2-N3W-TARGET-0.4",
                    target_fw_build_seq=4,
                ),
                qos=1,
                retain=False,
            )
        )

        # 1) node_01 is now ALREADY_UP_TO_DATE and refuses duplicate install!
        p1 = mgr.project_node("node_01")
        assert p1 is not None and p1.eligibility is not None
        assert p1.eligibility.decision is NodeUpgradeDecision.ALREADY_UP_TO_DATE
        dup_res = mgr.request_node_upgrade("node_01")
        assert dup_res.status == "already_installed"
        assert dup_res.messages == ()

        # 2) node_02 was automatically popped from QUEUED and DISPATCHED!
        cmd2 = [
            (t, p) for t, p, *_ in published if t == node_ota_command_topic("sys01", "node_02")
        ]
        assert len(cmd2) == 1
        job2_id = cmd2[0][1]["job_id"]  # type: ignore[index]
        assert mgr.project_node("node_02").record.state == "DISPATCHED"  # type: ignore[union-attr]

        # 3) node_02 rejects due to low_battery -> token revoked, notice surfaces cleanly!
        service._on_node_ota_message(
            SimpleNamespace(
                topic=node_ota_status_topic("sys01", "node_02"),
                payload=_status_bytes(
                    node_id="node_02",
                    fw_version="F1.0-RC2-N3W-TARGET-0.3",
                    fw_build_seq=3,
                    state="REJECTED",
                    progress_pct=0,
                    job_id=job2_id,
                    error_code="low_battery",
                    target_fw_version="F1.0-RC2-N3W-TARGET-0.4",
                    target_fw_build_seq=4,
                ),
                qos=1,
                retain=False,
            )
        )
        p2 = mgr.project_node("node_02")
        assert p2 is not None and "电量偏低" in (p2.notice or "")

        # 4) Batch 2: newly joined old-firmware node_03 immediately sees cached v0.4 and upgrades!
        service._on_node_ota_message(
            SimpleNamespace(
                topic=node_ota_status_topic("sys01", "node_03"),
                payload=_status_bytes(
                    node_id="node_03",
                    fw_version="F1.0-RC2-N3W-TARGET-0.3",
                    fw_build_seq=3,
                    state="IDLE",
                ),
                qos=1,
                retain=False,
            )
        )
        p3 = mgr.project_node("node_03")
        assert p3 is not None and p3.installable is True
        batch2 = mgr.request_node_upgrade("node_03")
        assert batch2.status == "dispatched"
        assert len(batch2.messages) == 1
        job3_id = batch2.job_id

        # Simulate bootloader rollback on node_03 -> ROLLED_BACK recorded & notice surfaced!
        mgr.handle_node_status(
            "node_03",
            _status_bytes(
                node_id="node_03",
                fw_version="F1.0-RC2-N3W-TARGET-0.3",
                fw_build_seq=3,
                state="ROLLED_BACK",
                progress_pct=0,
                job_id=job3_id,
                error_code="boot_rollback",
                target_fw_version="F1.0-RC2-N3W-TARGET-0.4",
                target_fw_build_seq=4,
            ),
        )
        p3_rb = mgr.project_node("node_03")
        assert p3_rb is not None
        assert p3_rb.record.state == "ROLLED_BACK"
        assert "自动回滚" in (p3_rb.notice or "")

        # 5) Stale job timeout unblocks concurrency=1 queue and revokes old token!
        res_n2 = mgr.request_node_upgrade("node_02")
        assert res_n2.status == "dispatched"
        old_token = res_n2.messages[0].payload["download_token"]  # type: ignore[index]
        res_n3_q = mgr.request_node_upgrade("node_03")
        assert res_n3_q.status == "queued"

        now[0] += 305
        expired = mgr.expire_stale_jobs()
        assert expired.status == "expired"
        assert mgr.project_node("node_02").record.error_code == "job_timeout"  # type: ignore[union-attr]
        assert mgr.project_node("node_03").record.state == "DISPATCHED"  # type: ignore[union-attr]
        assert len(expired.messages) == 1
        with pytest.raises(NodeOtaDownloadForbidden):
            mgr.authorize_download(
                bearer_token=old_token,
                release_sha256=mgr.cached_release_for_model("greenhouse-wifi-c6").release_sha256,  # type: ignore[union-attr]
                artifact_name="release.json",
            )
    finally:
        server.close()
        mgr.close()


def test_build_manager_mqtt_service_wires_opt_in_node_ota_runtime(tmp_path: Path) -> None:
    trust_path, _, _ = _build_signed_channel(tmp_path)
    _, srv_pem, srv_key = _generate_loopback_tls(tmp_path)

    settings = Settings(
        system_id="sys01",
        mqtt_host="127.0.0.1",
        mqtt_port=1883,
        node_ota_enabled=True,
        node_ota_trust_path=str(trust_path),
        node_ota_cache_dir=str(tmp_path / "cache"),
        node_ota_db_path=str(tmp_path / "node_ota.sqlite3"),
        node_ota_advertised_host="127.0.0.1",
        node_ota_bind_host="127.0.0.1",
        node_ota_http_port=0,
        node_ota_tls_cert_file=str(srv_pem),
        node_ota_tls_key_file=str(srv_key),
    )
    # Override port validation for ephemeral test port via direct wiring check with valid port
    settings = Settings(
        system_id="sys01",
        mqtt_host="127.0.0.1",
        mqtt_port=1883,
        node_ota_enabled=True,
        node_ota_trust_path=str(trust_path),
        node_ota_cache_dir=str(tmp_path / "cache"),
        node_ota_db_path=str(tmp_path / "node_ota.sqlite3"),
        node_ota_advertised_host="127.0.0.1",
        node_ota_bind_host="127.0.0.1",
        node_ota_http_port=47195,
        node_ota_tls_cert_file=str(srv_pem),
        node_ota_tls_key_file=str(srv_key),
    )
    service = build_manager_mqtt_service(settings)
    try:
        assert service.node_ota_manager is not None
        assert service.node_ota_server is not None
        assert service.ha_node_ota is not None
    finally:
        if service.node_ota_server is not None:
            service.node_ota_server.close()
        if service.node_ota_manager is not None:
            service.node_ota_manager.close()
