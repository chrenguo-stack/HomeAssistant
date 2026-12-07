from __future__ import annotations

import json
import os
import socket
import ssl
import struct
import subprocess
import threading
from pathlib import Path

import pytest

from n3w_t1_core_updater_broker_acceptance import (
    MqttCredentials,
    MqttProbeResult,
    evaluate_broker_acceptance,
    is_loopback_only_endpoints,
    mqtt5_connect_probe,
)
from n3w_t1_core_updater_broker_backup import DYNSEC_FILENAME, parse_dynsec_summary
from n3w_t1_core_updater_host import EXPECTED_LISTENERS


def _generate_tls_materials(root: Path, *, san_dns: str = "armbian") -> tuple[Path, Path, Path]:
    ca_key = root / "ca.key"
    ca_cert = root / "ca.pem"
    srv_key = root / "server.key"
    srv_csr = root / "server.csr"
    srv_cert = root / "server.pem"
    ext_file = root / "san.ext"
    ext_file.write_text(f"subjectAltName=DNS:{san_dns}\n", encoding="utf-8")

    subprocess.run(
        [
            "openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes",
            "-keyout", str(ca_key), "-out", str(ca_cert),
            "-days", "7", "-subj", "/CN=n3w-test-ca",
        ],
        check=True,
        capture_output=True,
    )
    subprocess.run(
        [
            "openssl", "req", "-newkey", "rsa:2048", "-nodes",
            "-keyout", str(srv_key), "-out", str(srv_csr),
            "-subj", f"/CN={san_dns}",
        ],
        check=True,
        capture_output=True,
    )
    subprocess.run(
        [
            "openssl", "x509", "-req", "-in", str(srv_csr),
            "-CA", str(ca_cert), "-CAkey", str(ca_key), "-CAcreateserial",
            "-out", str(srv_cert), "-days", "7", "-extfile", str(ext_file),
        ],
        check=True,
        capture_output=True,
    )
    return ca_cert, srv_cert, srv_key


def _decode_mqtt5_connect(data: bytes) -> tuple[str, str | None, str | None]:
    # Fixed header: 0x10 + varint remaining length
    assert data[0] == 0x10
    idx = 1
    while data[idx] & 0x80:
        idx += 1
    idx += 1
    # Variable header: 00 04 M Q T T 05 <flags> <keepalive:2> <props_len:1>
    flags = data[idx + 7]
    props_len = data[idx + 10]
    pos = idx + 11 + props_len

    def read_str(offset: int) -> tuple[str, int]:
        length = struct.unpack("!H", data[offset : offset + 2])[0]
        end = offset + 2 + length
        return data[offset + 2 : end].decode("utf-8"), end

    client_id, pos = read_str(pos)
    username = None
    password = None
    if flags & 0x80:
        username, pos = read_str(pos)
    if flags & 0x40:
        password, pos = read_str(pos)
    return client_id, username, password


class _LocalMqtt5TestBroker:
    """Real TCP / TLSv1.2+ MQTT 5.0 wire-protocol broker for positive/negative acceptance tests."""

    def __init__(
        self,
        *,
        valid_users: dict[str, str],
        allow_anonymous: bool = False,
        accept_any_password: bool = False,
        tls_cert: Path | None = None,
        tls_key: Path | None = None,
    ) -> None:
        self.valid_users = valid_users
        self.client_ids: list[str] = []
        self.allow_anonymous = allow_anonymous
        self.accept_any_password = accept_any_password
        self._sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        self._sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        self._sock.bind(("127.0.0.1", 0))
        self.port = self._sock.getsockname()[1]
        self._sock.listen(16)
        self._sock.settimeout(0.2)
        self._ssl_ctx: ssl.SSLContext | None = None
        if tls_cert is not None and tls_key is not None:
            ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
            ctx.minimum_version = ssl.TLSVersion.TLSv1_2
            ctx.load_cert_chain(certfile=str(tls_cert), keyfile=str(tls_key))
            self._ssl_ctx = ctx
        self._stop = threading.Event()
        self._thread = threading.Thread(target=self._serve, daemon=True)

    def start(self) -> None:
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        self._thread.join(timeout=3)
        self._sock.close()

    def _serve(self) -> None:
        while not self._stop.is_set():
            try:
                conn, _ = self._sock.accept()
            except socket.timeout:
                continue
            except OSError:
                break
            threading.Thread(target=self._handle, args=(conn,), daemon=True).start()

    def _handle(self, raw_conn: socket.socket) -> None:
        conn = raw_conn
        try:
            conn.settimeout(3.0)
            if self._ssl_ctx is not None:
                try:
                    conn = self._ssl_ctx.wrap_socket(raw_conn, server_side=True)
                except ssl.SSLError:
                    return
            data = conn.recv(4096)
            if not data:
                return
            client_id, username, password = _decode_mqtt5_connect(data)
            self.client_ids.append(client_id)
            if username is None:
                code = 0x00 if self.allow_anonymous else 0x87  # Not Authorized
            elif self.accept_any_password or self.valid_users.get(username) == password:
                code = 0x00
            else:
                code = 0x86  # Bad User Name or Password
            # MQTT 5.0 CONNACK: 0x20, remaining=3, flags=0, reason=code, props=0
            conn.sendall(bytes([0x20, 0x03, 0x00, code, 0x00]))
        except OSError:
            pass
        finally:
            try:
                conn.close()
            except OSError:
                pass


def _make_broker_dir(root: Path, *, drop_client: bool = False) -> Path:
    data_dir = root / "broker-data"
    data_dir.mkdir(exist_ok=True, mode=0o700)
    clients = [
        {"username": "manager", "clientid": "mgr", "roles": [{"rolename": "mgr"}]},
    ]
    if not drop_client:
        clients.append(
            {"username": "homeassistant", "clientid": "ha", "roles": [{"rolename": "ha"}]}
        )
    dynsec = {
        "clients": clients,
        "roles": [
            {"rolename": "mgr", "acls": []},
            {"rolename": "ha", "acls": []},
        ],
        "groups": [],
        "defaultACLAccess": {"publishClientSend": False},
    }
    path = data_dir / DYNSEC_FILENAME
    path.write_text(json.dumps(dynsec), encoding="utf-8")
    os.chmod(path, 0o600)
    return data_dir


def _snapshot(image_ref: str = "local/n3w-mosquitto:2.1.4-abcdef01") -> tuple[dict, dict]:
    peers = {
        "manager": {
            "image_ref": "local/greenhouse-manager:fresh-5b32e1ae8210",
            "image_id": "sha256:" + "1" * 64,
            "network_mode": "host",
            "runtime_contract_sha256": "a" * 64,
        },
        "homeassistant": {
            "image_ref": "local/n3w-homeassistant:2026.10.4-5881590f",
            "image_id": "sha256:" + "2" * 64,
            "network_mode": "host",
            "runtime_contract_sha256": "b" * 64,
        },
    }
    snap = {
        "listeners": dict(EXPECTED_LISTENERS),
        "homeassistant_http_status": 401,
        "mqtt_authenticated": {"manager": True, "homeassistant": True},
        "runtime": {
            **peers,
            "broker": {
                "image_ref": image_ref,
                "image_id": "sha256:" + "3" * 64,
                "network_mode": "default",
                "platform": "linux/arm64",
                "runtime_contract_sha256": "c" * 64,
            },
        },
    }
    return snap, peers


@pytest.mark.parametrize("peer_drift", [False, True])
def test_broker_503_preserves_uncertainty_without_masking_peer_drift(tmp_path, monkeypatch, peer_drift):
    import n3w_t1_core_updater_broker_acceptance as broker_acceptance

    data = _make_broker_dir(tmp_path)
    snapshot, peers = _snapshot()
    snapshot["homeassistant_http_status"] = 503
    if peer_drift:
        snapshot["runtime"]["manager"] = {**peers["manager"], "image_id": "sha256:" + "f" * 64}
    hostname_mismatch = MqttProbeResult(False, error_code="tls_cert_verification_failed", hostname_mismatch=True)
    tls_rejected = MqttProbeResult(False, 135, "TLSv1.3", "mqtt_connack_rejected:135")
    plain_rejected = MqttProbeResult(False, 135, None, "mqtt_connack_rejected:135")
    monkeypatch.setattr(
        broker_acceptance, "collect_broker_boundary_probes",
        lambda **_: (hostname_mismatch, tls_rejected, plain_rejected, plain_rejected),
    )
    report = evaluate_broker_acceptance(
        snapshot=snapshot,
        expected_image_ref=snapshot["runtime"]["broker"]["image_ref"],
        expected_image_id=snapshot["runtime"]["broker"]["image_id"],
        expected_runtime_contract_sha256="c" * 64,
        expected_network_mode="default",
        expected_peer_runtime=peers,
        expected_docker_volumes=[],
        observed_docker_volumes=[],
        broker_residue_containers=[],
        port_1883_endpoints=["127.0.0.1:1883"],
        ingress_guard_active=True,
        expected_dynsec_summary=parse_dynsec_summary(data / DYNSEC_FILENAME),
        broker_data_dir=data,
        expected_owner=None,
        ha_credentials=MqttCredentials("ha", "fixture", "formal-ha"),
        manager_credentials=MqttCredentials("manager", "fixture", "formal-manager"),
    )
    assert report["verdict"] == ("PROVEN_FAIL" if peer_drift else "EVIDENCE_UNAVAILABLE")
    assert report["failed_checks"] == ["application_and_peer_continuity"]


def test_broker_acceptance_passes_all_8_core_gates_and_leaks_zero_secrets(tmp_path: Path) -> None:
    ca_cert, srv_cert, srv_key = _generate_tls_materials(tmp_path, san_dns="armbian")
    data_dir = _make_broker_dir(tmp_path)
    expected_dynsec = parse_dynsec_summary(data_dir / DYNSEC_FILENAME)

    ha_secret = "SUPER_SECRET_HA_PW_999"
    mgr_secret = "SUPER_SECRET_MGR_PW_888"
    users = {"homeassistant": ha_secret, "manager": mgr_secret}

    plain_broker = _LocalMqtt5TestBroker(valid_users=users, allow_anonymous=False)
    tls_broker = _LocalMqtt5TestBroker(
        valid_users=users, allow_anonymous=False, tls_cert=srv_cert, tls_key=srv_key
    )
    plain_broker.start()
    tls_broker.start()
    try:
        snap, peers = _snapshot()
        report = evaluate_broker_acceptance(
            snapshot=snap,
            expected_image_ref="local/n3w-mosquitto:2.1.4-abcdef01",
            expected_image_id="sha256:" + "3" * 64,
            expected_runtime_contract_sha256="c" * 64,
            expected_network_mode="default",
            expected_peer_runtime=peers,
            expected_docker_volumes=["vol_a", "vol_b"],
            observed_docker_volumes=["vol_a", "vol_b"],
            broker_residue_containers=[],
            port_1883_endpoints=[f"127.0.0.1:{plain_broker.port}"],
            ingress_guard_active=True,
            expected_dynsec_summary=expected_dynsec,
            broker_data_dir=data_dir,
            expected_owner=None,
            ha_credentials=MqttCredentials("homeassistant", ha_secret, "probe-ha"),
            manager_credentials=MqttCredentials("manager", mgr_secret, "probe-mgr"),
            ca_file=ca_cert,
            tls_server_name="armbian",
            plaintext_port=plain_broker.port,
            tls_port=tls_broker.port,
        )
        assert report["verdict"] == "PASS", report
        assert report["failed_checks"] == []
        serialized = json.dumps(report)
        assert ha_secret not in serialized
        assert mgr_secret not in serialized
        # KF-160 guard: real acceptance report keys must pass BrokerStateStore secret-key check
        from n3w_t1_core_updater_broker_state import _check_no_secrets
        _check_no_secrets({"last_acceptance_report": report})
        assert "invalid_auth_1883" in report["checks"]["negative_anonymous_and_bad_auth"]
        probe_ids = [*plain_broker.client_ids, *tls_broker.client_ids]
        assert len(probe_ids) == len(set(probe_ids)) == 3
        assert all(value.startswith("n3w-ota-broker-probe-") for value in probe_ids)
        assert {"probe-ha", "probe-mgr"}.isdisjoint(probe_ids)
    finally:
        plain_broker.stop()
        tls_broker.stop()


def test_broker_acceptance_blocks_anonymous_access_and_security_regressions(tmp_path: Path) -> None:
    ca_cert, srv_cert, srv_key = _generate_tls_materials(tmp_path, san_dns="armbian")
    data_dir = _make_broker_dir(tmp_path)
    expected_dynsec = parse_dynsec_summary(data_dir / DYNSEC_FILENAME)

    users = {"homeassistant": "ha-pw", "manager": "mgr-pw"}
    # Regressed broker allows anonymous on 1883!
    plain_broker = _LocalMqtt5TestBroker(valid_users=users, allow_anonymous=True)
    tls_broker = _LocalMqtt5TestBroker(
        valid_users=users, allow_anonymous=False, tls_cert=srv_cert, tls_key=srv_key
    )
    plain_broker.start()
    tls_broker.start()
    try:
        snap, peers = _snapshot()
        # Also inject KF-103 orphan volume + 0.0.0.0:1883 exposure + DynSec client loss
        _make_broker_dir(tmp_path, drop_client=True)
        report = evaluate_broker_acceptance(
            snapshot=snap,
            expected_image_ref="local/n3w-mosquitto:2.1.4-abcdef01",
            expected_image_id="sha256:" + "3" * 64,
            expected_runtime_contract_sha256="c" * 64,
            expected_network_mode="default",
            expected_peer_runtime=peers,
            expected_docker_volumes=["vol_a"],
            observed_docker_volumes=["vol_a", "orphan_mosquitto_log_vol"],
            broker_residue_containers=[],
            port_1883_endpoints=[f"0.0.0.0:{plain_broker.port}"],
            ingress_guard_active=False,
            expected_dynsec_summary=expected_dynsec,
            broker_data_dir=data_dir,
            expected_owner=None,
            ha_credentials=MqttCredentials("homeassistant", "ha-pw", "probe-ha"),
            manager_credentials=MqttCredentials("manager", "mgr-pw", "probe-mgr"),
            ca_file=ca_cert,
            tls_server_name="armbian",
            plaintext_port=plain_broker.port,
            tls_port=tls_broker.port,
        )
        assert report["verdict"] == "PROVEN_FAIL"
        assert set(report["failed_checks"]) == {
            "docker_volume_invariant",
            "dynsec_semantic_continuity",
            "listener_and_ingress_guard",
            "negative_anonymous_and_bad_auth",
        }
    finally:
        plain_broker.stop()
        tls_broker.stop()


def test_broker_acceptance_rejects_wrong_server_cert_hostname(tmp_path: Path) -> None:
    ca_cert, srv_cert, srv_key = _generate_tls_materials(tmp_path, san_dns="wrong-cert-name")
    tls_broker = _LocalMqtt5TestBroker(
        valid_users={"manager": "mgr-pw"},
        allow_anonymous=False,
        tls_cert=srv_cert,
        tls_key=srv_key,
    )
    tls_broker.start()
    try:
        probe = mqtt5_connect_probe(
            host="127.0.0.1",
            port=tls_broker.port,
            client_id="probe-mgr",
            username="manager",
            password="mgr-pw",
            use_tls=True,
            ca_file=ca_cert,
            server_hostname="armbian",
        )
        assert probe.connected is False
        assert probe.error_code == "tls_cert_verification_failed"
        assert probe.hostname_mismatch is True
    finally:
        tls_broker.stop()


def test_loopback_endpoint_validator() -> None:
    assert is_loopback_only_endpoints(["127.0.0.1:1883"], 1883) is True
    assert is_loopback_only_endpoints(["127.0.0.1:1883", "[::1]:1883"], 1883) is True
    assert is_loopback_only_endpoints(["0.0.0.0:1883"], 1883) is False
    assert is_loopback_only_endpoints(["*:1883"], 1883) is False
    assert is_loopback_only_endpoints([], 1883) is False


def test_credential_loaders_bind_exact_client_ids(tmp_path: Path) -> None:
    from n3w_t1_core_updater_broker_acceptance import (
        load_ha_mqtt_credentials,
        load_manager_mqtt_credentials,
    )

    ha_meta = tmp_path / "mqtt-bootstrap.json"
    ha_pw = tmp_path / "ha-password"
    ha_meta.write_text(
        json.dumps({"username": "ghs_sys_homeassistant", "client_id": "ghs-sys-ha-cid"}),
        encoding="utf-8",
    )
    ha_pw.write_text("ha-secret\n", encoding="utf-8")
    ha_pw.chmod(0o600)
    ha_creds = load_ha_mqtt_credentials(ha_meta, ha_pw)
    assert ha_creds.username == "ghs_sys_homeassistant"
    assert ha_creds.client_id == "ghs-sys-ha-cid"
    assert ha_creds.password == "ha-secret"

    mgr_env = tmp_path / "runtime.env"
    mgr_pw = tmp_path / "mgr-password"
    mgr_env.write_text(
        'GH_MQTT_USERNAME="ghs_sys_manager"\nGH_MQTT_CLIENT_ID="ghs-sys-mgr-cid"\n',
        encoding="utf-8",
    )
    mgr_pw.write_text("mgr-secret\n", encoding="utf-8")
    mgr_pw.chmod(0o600)
    mgr_creds = load_manager_mqtt_credentials(mgr_env, mgr_pw)
    assert mgr_creds.username == "ghs_sys_manager"
    assert mgr_creds.client_id == "ghs-sys-mgr-cid"
    assert mgr_creds.password == "mgr-secret"


@pytest.mark.parametrize(
    "bad_probe",
    [
        MqttProbeResult(connected=False, error_code="mqtt_io_error"),
        MqttProbeResult(connected=False, error_code="mqtt_connack_type_invalid"),
        MqttProbeResult(connected=False, error_code="mqtt_connack_invalid"),
        MqttProbeResult(connected=False, error_code="connection_unavailable"),
    ],
)
def test_negative_probes_reject_io_errors_and_malformed_responses(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, bad_probe: MqttProbeResult
) -> None:
    import n3w_t1_core_updater_broker_acceptance as acc

    data_dir = _make_broker_dir(tmp_path)
    expected_dynsec = parse_dynsec_summary(data_dir / DYNSEC_FILENAME)
    snap, peers = _snapshot()

    def _fake_probe(**kwargs):
        cid = kwargs["client_id"]
        if cid.endswith("-sni"):
            return MqttProbeResult(
                connected=False, error_code="tls_cert_verification_failed", hostname_mismatch=True,
            )
        if cid.endswith("-plain"):
            return bad_probe
        if cid.endswith("-tls"):
            return MqttProbeResult(
                connected=False,
                connack_reason_code=135,
                tls_version="TLSv1.3",
                error_code="mqtt_connack_rejected:135",
            )
        return MqttProbeResult(
            connected=False,
            connack_reason_code=135,
            error_code="mqtt_connack_rejected:135",
        )

    monkeypatch.setattr(acc, "mqtt5_connect_probe", _fake_probe)
    report = evaluate_broker_acceptance(
        snapshot=snap,
        expected_image_ref="local/n3w-mosquitto:2.1.4-abcdef01",
        expected_image_id="sha256:" + "3" * 64,
        expected_runtime_contract_sha256="c" * 64,
        expected_network_mode="default",
        expected_peer_runtime=peers,
        expected_docker_volumes=["vol_a"],
        observed_docker_volumes=["vol_a"],
        broker_residue_containers=[],
        port_1883_endpoints=["127.0.0.1:1883"],
        ingress_guard_active=True,
        expected_dynsec_summary=expected_dynsec,
        broker_data_dir=data_dir,
        expected_owner=None,
        ha_credentials=MqttCredentials("homeassistant", "ha-pw", "probe-ha"),
        manager_credentials=MqttCredentials("manager", "mgr-pw", "probe-mgr"),
        ca_file=tmp_path / "ca.crt",
        tls_server_name="armbian",
    )
    assert report["verdict"] == "EVIDENCE_UNAVAILABLE"
    assert "negative_anonymous_and_bad_auth" in report["failed_checks"]


def test_negative_8883_probe_requires_established_tls(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import n3w_t1_core_updater_broker_acceptance as acc

    data_dir = _make_broker_dir(tmp_path)
    expected_dynsec = parse_dynsec_summary(data_dir / DYNSEC_FILENAME)
    snap, peers = _snapshot()

    def _fake_probe(**kwargs):
        cid = kwargs["client_id"]
        if cid.endswith("-sni"):
            return MqttProbeResult(
                connected=False, error_code="tls_cert_verification_failed", hostname_mismatch=True,
            )
        if cid.endswith("-tls"):
            # Missing TLS version on 8883 must NOT pass as valid MQTT-layer rejection
            return MqttProbeResult(connected=False, tls_version=None, error_code="mqtt_peer_closed")
        return MqttProbeResult(
            connected=False,
            connack_reason_code=135,
            error_code="mqtt_connack_rejected:135",
        )

    monkeypatch.setattr(acc, "mqtt5_connect_probe", _fake_probe)
    report = evaluate_broker_acceptance(
        snapshot=snap,
        expected_image_ref="local/n3w-mosquitto:2.1.4-abcdef01",
        expected_image_id="sha256:" + "3" * 64,
        expected_runtime_contract_sha256="c" * 64,
        expected_network_mode="default",
        expected_peer_runtime=peers,
        expected_docker_volumes=["vol_a"],
        observed_docker_volumes=["vol_a"],
        broker_residue_containers=[],
        port_1883_endpoints=["127.0.0.1:1883"],
        ingress_guard_active=True,
        expected_dynsec_summary=expected_dynsec,
        broker_data_dir=data_dir,
        expected_owner=None,
        ha_credentials=MqttCredentials("homeassistant", "ha-pw", "probe-ha"),
        manager_credentials=MqttCredentials("manager", "mgr-pw", "probe-mgr"),
        ca_file=tmp_path / "ca.crt",
        tls_server_name="armbian",
    )
    assert report["verdict"] == "EVIDENCE_UNAVAILABLE"
    assert "negative_anonymous_and_bad_auth" in report["failed_checks"]




@pytest.mark.parametrize("peer_drift", [False, True])
def test_missing_formal_connection_and_proven_peer_drift_remain_distinct(tmp_path, monkeypatch, peer_drift):
    import n3w_t1_core_updater_broker_acceptance as acc

    data_dir = _make_broker_dir(tmp_path)
    snap, peers = _snapshot()
    snap["mqtt_authenticated"]["homeassistant"] = False
    if peer_drift:
        snap["runtime"]["manager"] = {**peers["manager"], "image_id": "sha256:" + "0" * 64}

    def probe(**kwargs):
        return MqttProbeResult(connected=False, error_code="connection_unavailable")

    monkeypatch.setattr(acc, "mqtt5_connect_probe", probe)
    report = evaluate_broker_acceptance(
        snapshot=snap,
        expected_image_ref=snap["runtime"]["broker"]["image_ref"],
        expected_image_id=snap["runtime"]["broker"]["image_id"],
        expected_runtime_contract_sha256="c" * 64,
        expected_network_mode="default",
        expected_peer_runtime=peers,
        expected_docker_volumes=[],
        observed_docker_volumes=[],
        broker_residue_containers=[],
        port_1883_endpoints=["127.0.0.1:1883"],
        ingress_guard_active=True,
        expected_dynsec_summary=parse_dynsec_summary(data_dir / DYNSEC_FILENAME),
        broker_data_dir=data_dir,
        expected_owner=None,
        ha_credentials=MqttCredentials("homeassistant", "ha-pw", "formal-ha"),
        manager_credentials=MqttCredentials("manager", "mgr-pw", "formal-manager"),
    )
    expected = "PROVEN_FAIL" if peer_drift else "EVIDENCE_UNAVAILABLE"
    assert report["verdict"] == expected
    assert report["checks"]["plaintext_1883_authenticated"]["verdict"] == "EVIDENCE_UNAVAILABLE"
