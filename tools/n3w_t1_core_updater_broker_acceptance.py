from __future__ import annotations

import json
import os
import secrets
import socket
import ssl
import stat
import struct
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from n3w_t1_core_updater_broker_backup import (
    DEFAULT_BROKER_DATA_DIR,
    DEFAULT_BROKER_OWNER,
    DYNSEC_FILENAME,
    parse_dynsec_summary,
)
from n3w_t1_core_updater_host import EXPECTED_LISTENERS
from n3w_t1_core_updater_v2_common import SUPPORTED_PLATFORM, UpdaterV2Error


DEFAULT_HA_METADATA_FILE = Path("/opt/greenhouse-secrets/mqtt/homeassistant/mqtt-bootstrap.json")
DEFAULT_HA_PASSWORD_FILE = Path("/opt/greenhouse-secrets/mqtt/homeassistant/password")
DEFAULT_MANAGER_ENV_FILE = Path("/opt/greenhouse-secrets/mqtt/manager/runtime.env")
DEFAULT_MANAGER_PASSWORD_FILE = Path("/opt/greenhouse-secrets/mqtt/manager/password")
DEFAULT_BROKER_CA_FILE = Path("/etc/n3wfc4/tls/ca.pem")
DEFAULT_BROKER_TLS_SERVER_NAME = "armbian"
WRONG_SNI_PROBE_HOSTNAME = "wrong-host.invalid"
INVALID_PASSWORD_PROBE_VALUE = "n3w-ota-invalid-probe-credential-must-reject"
PASS = "PASS"
PROVEN_FAIL = "PROVEN_FAIL"
EVIDENCE_UNAVAILABLE = "EVIDENCE_UNAVAILABLE"


@dataclass(frozen=True, slots=True)
class MqttCredentials:
    username: str
    password: str
    client_id: str


@dataclass(frozen=True, slots=True)
class MqttProbeResult:
    connected: bool
    connack_reason_code: int | None = None
    tls_version: str | None = None
    error_code: str | None = None
    hostname_mismatch: bool = False

    def public(self) -> dict[str, Any]:
        return {
            "connected": self.connected,
            "connack_reason_code": self.connack_reason_code,
            "tls_version": self.tls_version,
            "error_code": self.error_code,
            "hostname_mismatch": self.hostname_mismatch,
        }


def _varint(value: int) -> bytes:
    if not 0 <= value <= 268435455:
        raise UpdaterV2Error("mqtt_remaining_length_invalid")
    encoded = bytearray()
    while True:
        digit = value % 128
        value //= 128
        if value:
            digit |= 0x80
        encoded.append(digit)
        if not value:
            return bytes(encoded)


def _utf8(value: str) -> bytes:
    payload = value.encode("utf-8")
    if not payload or len(payload) > 65535 or b"\x00" in payload:
        raise UpdaterV2Error("mqtt_utf8_invalid")
    return struct.pack("!H", len(payload)) + payload


def _binary(value: bytes) -> bytes:
    if not value or len(value) > 65535:
        raise UpdaterV2Error("mqtt_binary_invalid")
    return struct.pack("!H", len(value)) + value


def build_mqtt5_connect_packet(
    *,
    client_id: str,
    username: str | None = None,
    password: str | None = None,
    keepalive: int = 10,
) -> bytes:
    flags = 0x02  # Clean Start
    payload = _utf8(client_id)
    if username is not None:
        flags |= 0x80
        payload += _utf8(username)
    if password is not None:
        if username is None:
            raise UpdaterV2Error("mqtt_password_without_username")
        flags |= 0x40
        payload += _binary(password.encode("utf-8"))
    # Protocol Name "MQTT", Level 5, Connect Flags, Keep Alive, Properties Length=0
    variable = b"\x00\x04MQTT\x05" + bytes([flags]) + struct.pack("!H", keepalive) + b"\x00"
    body = variable + payload
    return b"\x10" + _varint(len(body)) + body


def _recv_exact(stream: socket.socket, size: int) -> bytes:
    blocks = bytearray()
    while len(blocks) < size:
        block = stream.recv(size - len(blocks))
        if not block:
            raise EOFError("mqtt_peer_closed")
        blocks.extend(block)
    return bytes(blocks)


def _recv_varint(stream: socket.socket) -> int:
    multiplier = 1
    value = 0
    for _ in range(4):
        digit = _recv_exact(stream, 1)[0]
        value += (digit & 0x7F) * multiplier
        if not digit & 0x80:
            return value
        multiplier *= 128
    raise ValueError("mqtt_remaining_length_invalid")


def mqtt5_connect_probe(
    *,
    host: str,
    port: int,
    client_id: str,
    username: str | None = None,
    password: str | None = None,
    use_tls: bool = False,
    ca_file: Path | None = None,
    server_hostname: str | None = None,
    timeout: float = 5.0,
) -> MqttProbeResult:
    packet = build_mqtt5_connect_packet(
        client_id=client_id,
        username=username,
        password=password,
    )
    tls_version: str | None = None
    try:
        raw_sock = socket.create_connection((host, port), timeout=timeout)
    except OSError:
        return MqttProbeResult(connected=False, error_code="connection_unavailable")

    stream: socket.socket = raw_sock
    connack_started = False
    try:
        raw_sock.settimeout(timeout)
        if use_tls:
            if ca_file is None or ca_file.is_symlink() or not ca_file.is_file():
                return MqttProbeResult(connected=False, error_code="tls_ca_file_invalid")
            if not server_hostname:
                return MqttProbeResult(connected=False, error_code="tls_server_hostname_missing")
            context = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
            context.minimum_version = ssl.TLSVersion.TLSv1_2
            context.verify_mode = ssl.CERT_REQUIRED
            context.check_hostname = True
            try:
                context.load_verify_locations(cafile=str(ca_file))
            except (OSError, ssl.SSLError):
                return MqttProbeResult(connected=False, error_code="tls_ca_file_invalid")
            try:
                tls_sock = context.wrap_socket(raw_sock, server_hostname=server_hostname)
            except ssl.SSLCertVerificationError as error:
                return MqttProbeResult(
                    connected=False,
                    error_code="tls_cert_verification_failed",
                    hostname_mismatch=error.verify_code in {62, 64},
                )
            except ssl.SSLError:
                return MqttProbeResult(connected=False, error_code="tls_handshake_failed")
            stream = tls_sock
            tls_version = tls_sock.version()

        stream.sendall(packet)
        packet_type = _recv_exact(stream, 1)[0]
        connack_started = True
        if packet_type != 0x20:
            return MqttProbeResult(
                connected=False,
                tls_version=tls_version,
                error_code="mqtt_connack_type_invalid",
            )
        remaining = _recv_varint(stream)
        body = _recv_exact(stream, remaining)
        if len(body) < 2:
            return MqttProbeResult(
                connected=False,
                tls_version=tls_version,
                error_code="mqtt_connack_invalid",
            )
        reason_code = int(body[1])
        if reason_code == 0:
            try:
                stream.sendall(b"\xe0\x00")
            except OSError:
                pass
            return MqttProbeResult(
                connected=True,
                connack_reason_code=0,
                tls_version=tls_version,
            )
        return MqttProbeResult(
            connected=False,
            connack_reason_code=reason_code,
            tls_version=tls_version,
            error_code=f"mqtt_connack_rejected:{reason_code}",
        )
    except EOFError:
        return MqttProbeResult(
            connected=False,
            tls_version=tls_version,
            error_code="mqtt_connack_incomplete" if connack_started else "mqtt_peer_closed",
        )
    except (OSError, ValueError):
        return MqttProbeResult(
            connected=False,
            tls_version=tls_version,
            error_code="mqtt_io_error",
        )
    finally:
        try:
            stream.close()
        except OSError:
            pass


def _read_private_secret(path: Path, *, enforce_mode_600: bool = True) -> str:
    if path.is_symlink() or not path.is_file():
        raise UpdaterV2Error("mqtt_password_file_invalid")
    info = path.stat()
    if enforce_mode_600 and stat.S_IMODE(info.st_mode) != 0o600:
        raise UpdaterV2Error("mqtt_password_file_mode_invalid")
    value = path.read_text(encoding="utf-8").rstrip("\r\n")
    if not value:
        raise UpdaterV2Error("mqtt_password_file_empty")
    return value


def load_ha_mqtt_credentials(
    metadata_file: Path = DEFAULT_HA_METADATA_FILE,
    password_file: Path = DEFAULT_HA_PASSWORD_FILE,
    *,
    enforce_mode_600: bool = True,
) -> MqttCredentials:
    if metadata_file.is_symlink() or not metadata_file.is_file():
        raise UpdaterV2Error("ha_mqtt_metadata_invalid")
    doc = json.loads(metadata_file.read_text(encoding="utf-8"))
    if not isinstance(doc, dict):
        raise UpdaterV2Error("ha_mqtt_metadata_invalid")
    username = doc.get("username")
    if not isinstance(username, str) or not username:
        raise UpdaterV2Error("ha_mqtt_username_invalid")
    client_id = doc.get("client_id")
    if not isinstance(client_id, str) or not client_id.strip():
        client_id = "n3w-ota-broker-probe-ha"
    password = _read_private_secret(password_file, enforce_mode_600=enforce_mode_600)
    return MqttCredentials(
        username=username,
        password=password,
        client_id=client_id.strip(),
    )


def load_manager_mqtt_credentials(
    runtime_env_file: Path = DEFAULT_MANAGER_ENV_FILE,
    password_file: Path = DEFAULT_MANAGER_PASSWORD_FILE,
    *,
    enforce_mode_600: bool = True,
) -> MqttCredentials:
    if runtime_env_file.is_symlink() or not runtime_env_file.is_file():
        raise UpdaterV2Error("manager_mqtt_env_invalid")
    values: dict[str, str] = {}
    for line in runtime_env_file.read_text(encoding="utf-8").splitlines():
        if "=" not in line:
            continue
        key, val = line.split("=", 1)
        if key in {"GH_MQTT_USERNAME", "GH_MQTT_CLIENT_ID"}:
            values[key] = val.strip().strip("'\"")
    username = values.get("GH_MQTT_USERNAME")
    if not username:
        raise UpdaterV2Error("manager_mqtt_username_invalid")
    client_id = values.get("GH_MQTT_CLIENT_ID") or "n3w-ota-broker-probe-manager"
    password = _read_private_secret(password_file, enforce_mode_600=enforce_mode_600)
    return MqttCredentials(
        username=username,
        password=password,
        client_id=client_id,
    )


def is_loopback_only_endpoints(endpoints: Sequence[str], port: int) -> bool:
    if not endpoints:
        return False
    allowed = {f"127.0.0.1:{port}", f"[::1]:{port}", f"::1:{port}"}
    return all(ep in allowed for ep in endpoints)


def _observed_drift(observed: Any, expected: dict[str, Any]) -> bool:
    return isinstance(observed, dict) and any(
        observed.get(key) is not None and observed[key] != value
        for key, value in expected.items()
    )


def _matches(observed: Any, expected: dict[str, Any]) -> bool:
    return isinstance(observed, dict) and all(
        key in observed and observed[key] == value for key, value in expected.items()
    )


def _mqtt_rejected(probe: MqttProbeResult, *, require_tls: bool = False) -> bool:
    if probe.connected or (require_tls and not probe.tls_version):
        return False
    return (
        probe.connack_reason_code in {134, 135}  # Bad credentials / Not authorized
        and probe.error_code == f"mqtt_connack_rejected:{probe.connack_reason_code}"
    ) or probe.error_code == "mqtt_peer_closed"


def collect_broker_boundary_probes(
    *,
    ha_credentials: MqttCredentials,
    manager_credentials: MqttCredentials,
    ca_file: Path = DEFAULT_BROKER_CA_FILE,
    tls_server_name: str = DEFAULT_BROKER_TLS_SERVER_NAME,
    plaintext_host: str = "127.0.0.1",
    plaintext_port: int = 1883,
    tls_host: str = "127.0.0.1",
    tls_port: int = 8883,
    probe_timeout: float = 5.0,
) -> tuple[MqttProbeResult, MqttProbeResult, MqttProbeResult, MqttProbeResult]:
    """Check TLS and authentication boundaries with fresh, CONNECT-only identities."""
    formal_ids = {ha_credentials.client_id, manager_credentials.client_id}
    probe_prefix = f"n3w-ota-broker-probe-{secrets.token_hex(8)}"
    probe_ids = {name: f"{probe_prefix}-{name}" for name in ("sni", "plain", "tls", "auth")}
    if not formal_ids.isdisjoint(probe_ids.values()):
        raise UpdaterV2Error("broker_probe_identity_collision")

    tls_options = {
        "host": tls_host, "port": tls_port, "use_tls": True, "ca_file": ca_file, "timeout": probe_timeout,
    }
    plain_options = {
        "host": plaintext_host, "port": plaintext_port, "use_tls": False, "timeout": probe_timeout,
    }
    wrong_sni = mqtt5_connect_probe(
        **tls_options, client_id=probe_ids["sni"], server_hostname=WRONG_SNI_PROBE_HOSTNAME,
    )
    anon_8883 = mqtt5_connect_probe(
        **tls_options, client_id=probe_ids["tls"], server_hostname=tls_server_name,
    )
    anon_1883 = mqtt5_connect_probe(**plain_options, client_id=probe_ids["plain"])
    bad_pw_1883 = mqtt5_connect_probe(
        **plain_options, client_id=probe_ids["auth"], username=ha_credentials.username,
        password=INVALID_PASSWORD_PROBE_VALUE,
    )
    return wrong_sni, anon_8883, anon_1883, bad_pw_1883


def evaluate_broker_acceptance(
    *,
    snapshot: dict[str, Any],
    expected_image_ref: str,
    expected_image_id: str,
    expected_runtime_contract_sha256: str,
    expected_network_mode: str,
    expected_peer_runtime: dict[str, Any],
    expected_docker_volumes: Sequence[str],
    observed_docker_volumes: Sequence[str],
    broker_residue_containers: Sequence[dict[str, Any]],
    port_1883_endpoints: Sequence[str],
    ingress_guard_active: bool,
    expected_dynsec_summary: dict[str, Any],
    broker_data_dir: Path = DEFAULT_BROKER_DATA_DIR,
    expected_owner: tuple[int, int] | None = DEFAULT_BROKER_OWNER,
    ha_credentials: MqttCredentials,
    manager_credentials: MqttCredentials,
    ca_file: Path = DEFAULT_BROKER_CA_FILE,
    tls_server_name: str = DEFAULT_BROKER_TLS_SERVER_NAME,
    plaintext_host: str = "127.0.0.1",
    plaintext_port: int = 1883,
    tls_host: str = "127.0.0.1",
    tls_port: int = 8883,
    probe_timeout: float = 5.0,
) -> dict[str, Any]:
    """Use current formal connections and isolated CONNECT-only boundary probes."""
    checks: dict[str, dict[str, Any]] = {}

    def check(name: str, passed: bool, disproven: bool = False, **evidence: Any) -> None:
        verdict = PROVEN_FAIL if disproven else PASS if passed else EVIDENCE_UNAVAILABLE
        checks[name] = {"pass": verdict == PASS, "verdict": verdict, **evidence}

    runtime = snapshot.get("runtime")
    if not isinstance(runtime, dict):
        runtime = {}
    broker_rt = runtime.get("broker")
    expected_broker = {
        "image_ref": expected_image_ref,
        "image_id": expected_image_id,
        "runtime_contract_sha256": expected_runtime_contract_sha256,
        "network_mode": expected_network_mode,
        "platform": SUPPORTED_PLATFORM,
    }
    check(
        "container_identity",
        _matches(broker_rt, expected_broker) and not broker_residue_containers,
        bool(broker_residue_containers) or _observed_drift(broker_rt, expected_broker),
        observed_image_ref=broker_rt.get("image_ref") if isinstance(broker_rt, dict) else None,
        residue_count=len(broker_residue_containers),
    )

    exp_vols = sorted(expected_docker_volumes)
    obs_vols = sorted(observed_docker_volumes)
    check(
        "docker_volume_invariant", exp_vols == obs_vols, exp_vols != obs_vols,
        extra_volumes=sorted(set(obs_vols) - set(exp_vols)),
        missing_volumes=sorted(set(exp_vols) - set(obs_vols)),
    )

    listeners = snapshot.get("listeners")
    loopback_1883 = is_loopback_only_endpoints(port_1883_endpoints, plaintext_port)
    check(
        "listener_and_ingress_guard",
        listeners == EXPECTED_LISTENERS and loopback_1883 and ingress_guard_active is True,
        (isinstance(listeners, dict)
         and any(count > EXPECTED_LISTENERS.get(name, 0) for name, count in listeners.items()))
        or (bool(port_1883_endpoints) and not loopback_1883)
        or ingress_guard_active is False,
        listeners_match=listeners == EXPECTED_LISTENERS,
        loopback_1883_only=loopback_1883,
        ingress_guard_active=ingress_guard_active,
    )

    formal_auth = snapshot.get("mqtt_authenticated")
    if not isinstance(formal_auth, dict):
        formal_auth = {}
    manager_connected = formal_auth.get("manager") is True
    ha_connected = formal_auth.get("homeassistant") is True
    wrong_sni, anon_8883, anon_1883, bad_pw_1883 = collect_broker_boundary_probes(
        ha_credentials=ha_credentials, manager_credentials=manager_credentials,
        ca_file=ca_file, tls_server_name=tls_server_name, plaintext_host=plaintext_host,
        plaintext_port=plaintext_port, tls_host=tls_host, tls_port=tls_port, probe_timeout=probe_timeout,
    )
    check(
        "tls_8883_authenticated_and_sni",
        manager_connected and anon_8883.tls_version in {"TLSv1.2", "TLSv1.3"}
        and wrong_sni.hostname_mismatch,
        wrong_sni.tls_version is not None
        or anon_8883.error_code == "tls_cert_verification_failed",
        formal_manager_connected=manager_connected,
        expected_hostname_probe=anon_8883.public(),
        wrong_sni_rejected=wrong_sni.public(),
    )
    check("plaintext_1883_authenticated", ha_connected, formal_homeassistant_connected=ha_connected)

    check(
        "negative_anonymous_and_bad_auth",
        ha_connected and _mqtt_rejected(anon_1883)
        and _mqtt_rejected(anon_8883, require_tls=True) and _mqtt_rejected(bad_pw_1883),
        any(probe.connected for probe in (anon_1883, anon_8883, bad_pw_1883)),
        anonymous_1883=anon_1883.public(),
        anonymous_8883=anon_8883.public(),
        invalid_auth_1883=bad_pw_1883.public(),
    )

    dynsec_path = broker_data_dir / DYNSEC_FILENAME
    dynsec_error: str | None = None
    dynsec_drift = False
    observed_summary: dict[str, Any] | None = None
    try:
        info = dynsec_path.stat()
        if stat.S_IMODE(info.st_mode) != 0o600:
            dynsec_error = "dynsec_mode_invalid"
        elif expected_owner is not None and (info.st_uid, info.st_gid) != expected_owner:
            dynsec_error = "dynsec_owner_invalid"
        else:
            observed_summary = parse_dynsec_summary(dynsec_path)
            if observed_summary != expected_dynsec_summary:
                dynsec_error = "dynsec_semantic_drift"
        dynsec_drift = dynsec_error is not None
    except (OSError, UpdaterV2Error):
        dynsec_error = "dynsec_sample_unavailable"
    check(
        "dynsec_semantic_continuity", dynsec_error is None, dynsec_drift,
        error=dynsec_error,
        observed_semantic_sha256=observed_summary.get("semantic_sha256") if observed_summary else None,
    )

    peers_match = all(_matches(runtime.get(peer), expected) for peer, expected in expected_peer_runtime.items())
    peer_drift = any(_observed_drift(runtime.get(peer), expected) for peer, expected in expected_peer_runtime.items())
    ha_http = snapshot.get("homeassistant_http_status")
    ha_http_ok = ha_http in {200, 401}
    check(
        "application_and_peer_continuity",
        peers_match and ha_http_ok,
        peer_drift or (isinstance(ha_http, int) and not ha_http_ok and ha_http != 503),
        peer_runtime_ok=peers_match,
        homeassistant_http_status=ha_http,
    )

    verdicts = {result["verdict"] for result in checks.values()}
    verdict = PASS
    if PROVEN_FAIL in verdicts:
        verdict = PROVEN_FAIL
    elif EVIDENCE_UNAVAILABLE in verdicts:
        verdict = EVIDENCE_UNAVAILABLE
    return {
        "verdict": verdict,
        "failed_checks": sorted(name for name, result in checks.items() if not result["pass"]),
        "checks": checks,
    }
