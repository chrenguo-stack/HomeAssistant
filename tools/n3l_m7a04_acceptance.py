#!/usr/bin/env python3
"""M7-A-04 N3-L whole-stack acceptance, live Mosquitto 2 E2E, and endurance monitor.

Subcommands:
  cloud-e2e          Run full M7-A-01 + M7-A-02 + M7-A-03 E2E against an isolated
                     ephemeral eclipse-mosquitto:2 Dynamic Security container.
  monitor-endurance  Subscribe read-only to gh/v1/<sid>/state/<node_id>/telemetry on
                     an isolated spare T1 broker and record CSV + summary JSON for
                     22 dBm droop or 48-72 h battery endurance runs.
  evaluate-endurance Evaluate a recorded summary JSON against M7-A-04 thresholds.
"""

from __future__ import annotations

import argparse
import base64
import csv
import json
import os
import queue
import secrets
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import time
from contextlib import suppress
from dataclasses import dataclass
from datetime import UTC, datetime
from io import StringIO
from pathlib import Path
from typing import Any

import paho.mqtt.client as mqtt
from greenhouse_manager.ops.node_retirement_cli import main as retirement_cli_main
from greenhouse_manager.runtime.config import Settings
from greenhouse_manager.runtime.credential_lifecycle import CredentialLifecycleStore
from greenhouse_manager.runtime.dynsec_api import DynsecProvisioner, PahoDynsecTransport
from greenhouse_manager.runtime.mqtt_service import ManagerMqttService
from greenhouse_manager.runtime.n3l_registration import N3lRegistrationProvisioner
from greenhouse_manager.runtime.n3l_store import N3lSqliteStore
from greenhouse_manager.runtime.n3l_wire import (
    TELEM_FLAG_CLOCK_VALID,
    ActionCode,
    CmdAckBody,
    CmdAckStatus,
    CmdReqBody,
    FrameHeader,
    FrameType,
    MetricQuality,
    TelemBody,
    TelemMetric,
    decode_frame,
    encode_frame,
)
from greenhouse_manager.runtime.n3w_node_application_keys import (
    SqliteNodeApplicationKeyAdmin,
)
from greenhouse_manager.runtime.n3w_node_credentials import (
    ManagedApplicationKeyLifecycle,
    ManagedMqttCredentialLifecycle,
    ManagedProductCredentialIssuer,
)
from greenhouse_manager.runtime.n3w_node_identity_provisioner import (
    PahoNodeIdentityProvisioner,
)
from greenhouse_manager.runtime.n3w_peer_trust_store import SystemPeerTrustStore
from greenhouse_manager.runtime.n3w_simple_pairing_crypto import (
    PairingTranscript,
    build_setup_proof,
    decrypt_credential_bundle,
    derive_bootstrap_key,
)
from greenhouse_manager.runtime.n3w_simplified_credentials import (
    SimplifiedCredentialBundleIssuer,
)
from greenhouse_manager.runtime.n3w_simplified_pairing import (
    SimplifiedPairingCoordinator,
)
from greenhouse_manager.runtime.n3w_simplified_provisioning import (
    SimplifiedProvisioningStager,
)
from greenhouse_manager.runtime.registration import RegistrationRegistry
from greenhouse_manager.runtime.service_identity_plan import (
    build_service_identity_plan,
    generate_service_credentials,
)
from greenhouse_manager.runtime.topics import (
    canonical_telemetry_topic,
    gateway_tx_topic,
    n3l_gateway_diagnostics_topic,
    n3l_ha_control_topic,
    n3l_node_command_result_topic,
    n3l_node_diagnostics_topic,
)

DEFAULT_MOSQUITTO_IMAGE = "eclipse-mosquitto:2"
_CA_PLACEHOLDER = "-----BEGIN CERTIFICATE-----\nM7A04LABCA\n-----END CERTIFICATE-----\n"


def _b64url(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode("ascii")


def _unb64url(text: str) -> bytes:
    return base64.urlsafe_b64decode(text + "=" * ((4 - len(text) % 4) % 4))


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def _read_secret_file(path_text: str) -> str:
    path = Path(path_text).expanduser()
    if not path.is_file() or path.is_symlink():
        raise ValueError(f"Secret file must be a regular non-symlink file: {path}")
    if path.stat().st_mode & 0o077:
        raise ValueError(f"Secret file must not be group/other readable: {path}")
    value = path.read_text(encoding="utf-8").rstrip("\r\n")
    if not value or "\n" in value or "\r" in value:
        raise ValueError("Secret file must contain one non-empty line")
    return value


@dataclass
class EnduranceSample:
    ts_unix_s: float
    boot_id: str
    seq: int
    vbat_mv: int | None
    battery_pct: float | None


class EnduranceAccumulator:
    """Compute objective endurance and rail-droop metrics from canonical telemetry."""

    def __init__(self, *, expected_period_s: float = 45.0) -> None:
        if expected_period_s <= 0:
            raise ValueError("expected_period_s must be positive")
        self.expected_period_s = expected_period_s
        self.samples: list[EnduranceSample] = []

    def add_document(
        self,
        document: dict[str, Any],
        *,
        received_unix_s: float,
    ) -> EnduranceSample | None:
        boot_id = document.get("boot_id")
        seq = document.get("seq")
        if not isinstance(boot_id, str) or not boot_id or not isinstance(seq, int):
            return None
        power = document.get("power")
        measurements = document.get("measurements")
        vbat_mv: int | None = None
        battery_pct: float | None = None
        for container in (power, measurements):
            if not isinstance(container, dict):
                continue
            if vbat_mv is None:
                bv = container.get("battery_v")
                if isinstance(bv, (int, float)) and not isinstance(bv, bool):
                    vbat_mv = round(float(bv) * 1000.0)
            if battery_pct is None:
                bp = container.get("battery_pct")
                if isinstance(bp, (int, float)) and not isinstance(bp, bool):
                    battery_pct = float(bp)
        sample = EnduranceSample(
            ts_unix_s=float(received_unix_s),
            boot_id=boot_id,
            seq=seq,
            vbat_mv=vbat_mv,
            battery_pct=battery_pct,
        )
        self.samples.append(sample)
        return sample

    def summary(self) -> dict[str, Any]:
        if not self.samples:
            return {
                "schema": "gh.n3l.m7a04-endurance-summary/1",
                "samples": 0,
                "duration_h": 0.0,
                "unique_boot_ids": [],
                "boot_id_changes": 0,
                "max_gap_s": 0.0,
                "expected_samples": 0,
                "pdr": 0.0,
                "vbat_start_mv": None,
                "vbat_min_mv": None,
                "vbat_end_mv": None,
                "mv_per_24h": None,
            }

        ordered = sorted(self.samples, key=lambda s: s.ts_unix_s)
        duration_s = max(0.0, ordered[-1].ts_unix_s - ordered[0].ts_unix_s)
        duration_h = round(duration_s / 3600.0, 4)

        unique_boots: list[str] = []
        boot_changes = 0
        max_gap_s = 0.0
        prev: EnduranceSample | None = None
        for sample in ordered:
            if sample.boot_id not in unique_boots:
                unique_boots.append(sample.boot_id)
            if prev is not None:
                if sample.boot_id != prev.boot_id:
                    boot_changes += 1
                gap = max(0.0, sample.ts_unix_s - prev.ts_unix_s)
                if gap > max_gap_s:
                    max_gap_s = gap
            prev = sample

        # Deduplicate by (boot_id, seq) for PDR calculation.
        unique_keys = {(s.boot_id, s.seq) for s in ordered}
        expected_samples = max(1, int(round(duration_s / self.expected_period_s)) + 1)
        pdr = min(1.0, round(len(unique_keys) / expected_samples, 4))

        vbats = [s.vbat_mv for s in ordered if s.vbat_mv is not None]
        vbat_start = vbats[0] if vbats else None
        vbat_min = min(vbats) if vbats else None
        vbat_end = vbats[-1] if vbats else None
        mv_per_24h: float | None = None
        if vbat_start is not None and vbat_end is not None and duration_s >= 300.0:
            mv_per_24h = round((vbat_start - vbat_end) / (duration_s / 86400.0), 2)

        return {
            "schema": "gh.n3l.m7a04-endurance-summary/1",
            "samples": len(ordered),
            "unique_samples": len(unique_keys),
            "duration_h": duration_h,
            "unique_boot_ids": unique_boots,
            "boot_id_changes": boot_changes,
            "max_gap_s": round(max_gap_s, 2),
            "expected_samples": expected_samples,
            "pdr": pdr,
            "vbat_start_mv": vbat_start,
            "vbat_min_mv": vbat_min,
            "vbat_end_mv": vbat_end,
            "mv_per_24h": mv_per_24h,
        }


def evaluate_endurance_summary(
    summary: dict[str, Any],
    *,
    min_duration_h: float = 48.0,
    min_vbat_mv: int = 3300,
    min_pdr: float = 0.98,
    max_boot_changes: int = 0,
    max_gap_s: float = 300.0,
) -> tuple[bool, list[str]]:
    """Evaluate endurance/droop summary against objective M7-A-04 pass criteria."""
    failures: list[str] = []
    if int(summary.get("samples", 0)) < 1:
        failures.append("no_samples_recorded")
    duration_h = float(summary.get("duration_h", 0.0))
    if duration_h < min_duration_h:
        failures.append(f"duration_below_threshold:{duration_h:.2f}h<{min_duration_h:.2f}h")
    boot_changes = int(summary.get("boot_id_changes", 0))
    if boot_changes > max_boot_changes:
        failures.append(f"unexpected_boot_id_changes:{boot_changes}>{max_boot_changes}")
    pdr = float(summary.get("pdr", 0.0))
    if pdr < min_pdr:
        failures.append(f"pdr_below_threshold:{pdr:.4f}<{min_pdr:.4f}")
    vbat_min = summary.get("vbat_min_mv")
    if vbat_min is None:
        failures.append("vbat_mv_missing")
    elif int(vbat_min) < min_vbat_mv:
        failures.append(f"vbat_droop_below_threshold:{vbat_min}mV<{min_vbat_mv}mV")
    gap = float(summary.get("max_gap_s", 0.0))
    if gap > max_gap_s:
        failures.append(f"max_gap_exceeded:{gap:.1f}s>{max_gap_s:.1f}s")
    return (len(failures) == 0, failures)


# ---------------------------------------------------------------------------
# Ephemeral live Mosquitto 2 Dynamic Security E2E (M7-A-01 + 02 + 03)
# ---------------------------------------------------------------------------


class _MqttTestClient:
    def __init__(
        self,
        *,
        host: str,
        port: int,
        client_id: str,
        username: str,
        password: str,
    ) -> None:
        self.host = host
        self.port = port
        self.client_id = client_id
        self.connected = threading.Event()
        self.reason_code: str | None = None
        self.messages: queue.Queue[tuple[str, bytes, bool]] = queue.Queue()
        self.client = mqtt.Client(
            callback_api_version=mqtt.CallbackAPIVersion.VERSION2,
            client_id=client_id,
            protocol=mqtt.MQTTv5,
        )
        self.client.username_pw_set(username, password)
        self.client.on_connect = self._on_connect
        self.client.on_message = self._on_message

    def _on_connect(
        self,
        _client: mqtt.Client,
        _userdata: Any,
        _flags: Any,
        reason_code: Any,
        _properties: Any,
    ) -> None:
        self.reason_code = str(reason_code)
        self.connected.set()

    def _on_message(
        self,
        _client: mqtt.Client,
        _userdata: Any,
        message: mqtt.MQTTMessage,
    ) -> None:
        self.messages.put((message.topic, bytes(message.payload), bool(message.retain)))

    def connect(self, timeout_s: float = 8.0) -> bool:
        self.client.connect(self.host, self.port, keepalive=30)
        self.client.loop_start()
        if not self.connected.wait(timeout_s):
            self.close()
            return False
        return self.reason_code == "Success"

    def subscribe(self, topic: str) -> None:
        res, _mid = self.client.subscribe(topic, qos=1)
        if res != mqtt.MQTT_ERR_SUCCESS:
            raise RuntimeError(f"subscribe failed topic={topic} rc={res}")
        time.sleep(0.15)

    def publish(self, topic: str, payload: dict[str, Any] | bytes, *, retain: bool = False) -> None:
        raw = payload if isinstance(payload, bytes) else json.dumps(payload).encode("utf-8")
        info = self.client.publish(topic, raw, qos=1, retain=retain)
        info.wait_for_publish(timeout=5.0)
        if info.rc != mqtt.MQTT_ERR_SUCCESS:
            raise RuntimeError(f"publish failed topic={topic} rc={info.rc}")

    def wait_for(
        self,
        predicate: Any,
        *,
        timeout_s: float = 8.0,
    ) -> tuple[str, bytes, bool]:
        deadline = time.monotonic() + timeout_s
        seen: list[tuple[str, bytes, bool]] = []
        while time.monotonic() < deadline:
            remaining = max(0.05, deadline - time.monotonic())
            try:
                item = self.messages.get(timeout=min(0.25, remaining))
            except queue.Empty:
                continue
            if predicate(item):
                for other in seen:
                    self.messages.put(other)
                return item
            seen.append(item)
        raise TimeoutError(f"Timed out waiting for expected MQTT message (saw {len(seen)} others)")

    def close(self) -> None:
        with suppress(Exception):
            self.client.disconnect()
        with suppress(Exception):
            self.client.loop_stop()


def _wait_tcp(host: str, port: int, timeout_s: float = 10.0) -> None:
    deadline = time.monotonic() + timeout_s
    while time.monotonic() < deadline:
        try:
            with socket.create_connection((host, port), timeout=0.5):
                return
        except OSError:
            time.sleep(0.15)
    raise RuntimeError(f"Mosquitto failed to listen on {host}:{port}")


def run_cloud_e2e(*, image: str = DEFAULT_MOSQUITTO_IMAGE) -> dict[str, Any]:
    """Run integrated M7-A-01 + M7-A-02 + M7-A-03 live-broker E2E in ephemeral Docker."""
    system_id = "gh_m7a04_lab"
    manager_id = "manager-m7a04-lab"
    port = _free_port()
    container_name = f"n3l-m7a04-e2e-{secrets.token_hex(4)}"
    admin_user = "dynsec_admin"
    admin_pass = secrets.token_urlsafe(24)
    tmp_dir = Path(tempfile.mkdtemp(prefix="n3l-m7a04-e2e-"))
    mosq_data = tmp_dir / "mosq-data"
    mosq_conf = tmp_dir / "mosquitto.conf"
    mosq_data.mkdir(mode=0o777)
    os.chmod(tmp_dir, 0o755)
    os.chmod(mosq_data, 0o777)

    mosq_conf.write_text(
        "\n".join(
            [
                "per_listener_settings false",
                "listener 1883 0.0.0.0",
                "allow_anonymous false",
                "persistence true",
                "persistence_location /mosquitto/data/",
                "plugin /usr/lib/mosquitto_dynamic_security.so",
                "plugin_opt_config_file /mosquitto/data/dynamic-security.json",
                "log_dest stdout",
                "log_type error",
                "log_type warning",
            ]
        )
        + "\n",
        encoding="utf-8",
    )

    clients_to_close: list[_MqttTestClient] = []
    service: ManagerMqttService | None = None
    try:
        # 1. Initialize Dynamic Security config inside ephemeral container.
        subprocess.run(
            [
                "docker",
                "run",
                "--rm",
                "-v",
                f"{mosq_data}:/mosquitto/data",
                image,
                "mosquitto_ctrl",
                "dynsec",
                "init",
                "/mosquitto/data/dynamic-security.json",
                admin_user,
                admin_pass,
            ],
            check=True,
            capture_output=True,
            text=True,
        )
        subprocess.run(
            [
                "docker",
                "run",
                "-d",
                "--rm",
                "--name",
                container_name,
                "-p",
                f"127.0.0.1:{port}:1883",
                "-v",
                f"{mosq_conf}:/mosquitto/config/mosquitto.conf:ro",
                "-v",
                f"{mosq_data}:/mosquitto/data",
                image,
            ],
            check=True,
            capture_output=True,
            text=True,
        )
        _wait_tcp("127.0.0.1", port)

        # 2. Provision service identities (provisioning, manager with N3-L gateway+control ACLs,
        #    and homeassistant with N3-L control ACLs).
        prov_plan = build_service_identity_plan(
            system_id=system_id, service="provisioning", generation=1
        )
        prov_creds = generate_service_credentials(prov_plan)
        mgr_plan = build_service_identity_plan(
            system_id=system_id,
            service="manager",
            generation=1,
            include_n3l_gateway_acls=True,
            include_n3l_control_acls=True,
        )
        mgr_creds = generate_service_credentials(mgr_plan)
        ha_plan = build_service_identity_plan(
            system_id=system_id,
            service="homeassistant",
            generation=1,
            include_n3l_control_acls=True,
        )
        ha_creds = generate_service_credentials(ha_plan)

        admin_client = _MqttTestClient(
            host="127.0.0.1",
            port=port,
            client_id="m7a04-bootstrap-admin",
            username=admin_user,
            password=admin_pass,
        )
        clients_to_close.append(admin_client)
        assert admin_client.connect(), "admin connect failed"
        transport = PahoDynsecTransport(admin_client.client, timeout_s=8.0)
        admin_client.client.on_message = transport.on_message
        dynsec = DynsecProvisioner(transport)
        for plan, creds in (
            (prov_plan, prov_creds),
            (mgr_plan, mgr_creds),
            (ha_plan, ha_creds),
        ):
            dynsec.provision(plan, creds)  # type: ignore[arg-type]
        admin_client.close()

        # 3. Stage M7-A-02 Wi-Fi first registration from empty SQLite databases!
        mgr_dir = tmp_dir / "manager"
        mgr_dir.mkdir(mode=0o700)
        os.chmod(mgr_dir, 0o700)
        reg_db = mgr_dir / "registration.sqlite3"
        peer_db = mgr_dir / "peer-trust.sqlite3"
        auth_db = mgr_dir / "relay-auth.sqlite3"
        key_dir = mgr_dir / "relay-keys"
        n3l_db = mgr_dir / "n3l-state.sqlite3"
        cluster_key = secrets.token_bytes(32)
        cluster_key_file = mgr_dir / "cluster.key"
        cluster_key_file.write_bytes(cluster_key)
        os.chmod(cluster_key_file, 0o600)

        now = datetime.now(UTC)
        reg = RegistrationRegistry(reg_db)
        lc = CredentialLifecycleStore(reg_db)
        peer = SystemPeerTrustStore(peer_db)
        peer.initialize_baseline(system_id, now=now)
        key_admin = SqliteNodeApplicationKeyAdmin(
            auth_db, key_dir, node_state=reg.node_id_lease_state
        )
        identity_prov = PahoNodeIdentityProvisioner(
            host="127.0.0.1",
            port=port,
            username=prov_creds.username,
            password=prov_creds.password,
            client_id=prov_creds.client_id,
        )
        n3l_prov = N3lRegistrationProvisioner(
            system_id=system_id,
            state_db_path=n3l_db,
            allow_gateway_auto_grant=True,
            cluster_link_key=cluster_key,
        )
        stager = SimplifiedProvisioningStager(
            identity_provisioner=identity_prov,
            product_issuer=ManagedProductCredentialIssuer(
                ManagedApplicationKeyLifecycle(key_admin),
                ManagedMqttCredentialLifecycle(lc),
            ),
            simplified_issuer=SimplifiedCredentialBundleIssuer(peer),
            system_id=system_id,
            broker_host="127.0.0.1",
            broker_port=port,
            broker_tls_server_name="localhost",
            ca_pem=_CA_PLACEHOLDER,
            registration_registry=reg,
            n3l_provisioner=n3l_prov,
        )
        coordinator = SimplifiedPairingCoordinator(reg, stager, manager_id=manager_id)

        def _register_device(hw: str, pid: str, caps: list[str]) -> tuple[str, dict[str, Any]]:
            secret = secrets.token_bytes(32)
            reg.observe_hello(
                {
                    "schema": "gh.pair.hello/1",
                    "pairing_id": pid,
                    "hardware_id": hw,
                    "model": "greenhouse-lora-c6",
                    "fw_version": "n3l-m7a04",
                    "node_nonce": _b64url(secrets.token_bytes(32)),
                    "capabilities": caps,
                    "sent_at_ms": int(time.time() * 1000),
                },
                now=now,
            )
            coordinator.import_setup_secret(hw, pid, setup_secret=secret)
            n_nonce = secrets.token_bytes(16)
            offer = coordinator.begin(hw, pid, node_nonce=_b64url(n_nonce), now=now)
            tx = PairingTranscript(
                pairing_id=pid,
                hardware_id=hw,
                manager_id=manager_id,
                node_nonce=n_nonce,
                manager_nonce=_unb64url(offer.manager_nonce),
            )
            enc = coordinator.establish(
                offer.session_id,
                node_proof=_b64url(build_setup_proof(secret, tx, role="node")),
                now=now,
            )
            doc = json.loads(
                decrypt_credential_bundle(
                    derive_bootstrap_key(secret, tx),
                    tx,
                    nonce=_unb64url(enc.nonce),
                    ciphertext=_unb64url(enc.ciphertext),
                ).decode("utf-8")
            )
            coordinator.acknowledge(offer.session_id, delivery_digest=enc.delivery_digest, now=now)
            return enc.node_id, doc

        gw_hw = "ghw-c6-aa0000000001"
        ctrl_hw = "ghw-c6-bb0000000002"
        gw_node_id, gw_doc = _register_device(
            gw_hw,
            "11111111-1111-4111-8111-000000000001",
            ["mqtt-runtime-credentials", "lora-gateway-mains"],
        )
        ctrl_node_id, ctrl_doc = _register_device(
            ctrl_hw,
            "22222222-2222-4222-8222-000000000002",
            ["mqtt-runtime-credentials", "lora-control-mains"],
        )
        n3l_prov.close()
        key_admin.close()
        peer.close()
        lc.close()
        reg.close()

        gw_lora = gw_doc["lora"]
        ctrl_lora = ctrl_doc["lora"]
        gw_id = str(gw_lora["gateway_id"])
        gw_short = int(gw_lora["lora_short_addr"])
        ctrl_short = int(ctrl_lora["lora_short_addr"])
        ctrl_key = _unb64url(str(ctrl_lora["node_root_key"]))

        # 4. Boot real ManagerMqttService from persisted empty-origin SQLite DB!
        service = ManagerMqttService(
            Settings(
                system_id=system_id,
                mqtt_host="127.0.0.1",
                mqtt_port=port,
                mqtt_username=mgr_creds.username,
                mqtt_password=mgr_creds.password,
                mqtt_client_id=mgr_creds.client_id,
                pairing_db_path=str(reg_db),
                n3l_enabled=True,
                n3l_state_db_path=str(n3l_db),
                n3l_cluster_link_key_file=str(cluster_key_file),
                n3l_ha_diagnostics_enabled=True,
                n3l_ha_control_enabled=True,
                n3l_ha_relay_control_enabled=False,
            )
        )
        assert service.n3l_ingress is not None
        service.n3l_ingress.router.bind_node_path(
            node_id=ctrl_node_id, gateway_id=gw_id, path_version=1, now=datetime.now(UTC)
        )
        service.client.connect("127.0.0.1", port, keepalive=30)
        service.client.loop_start()
        time.sleep(0.5)

        # 5. Connect real Home Assistant & real Gateway MQTT clients with least-privilege DynSec!
        ha_client = _MqttTestClient(
            host="127.0.0.1",
            port=port,
            client_id=ha_creds.client_id,
            username=ha_creds.username,
            password=ha_creds.password,
        )
        gw_client = _MqttTestClient(
            host="127.0.0.1",
            port=port,
            client_id=str(gw_lora["gateway_mqtt_client_id"]),
            username=str(gw_lora["gateway_mqtt_username"]),
            password=str(gw_lora["gateway_mqtt_password"]),
        )
        clients_to_close.extend((ha_client, gw_client))
        assert ha_client.connect(), f"HA connect failed: {ha_client.reason_code}"
        assert gw_client.connect(), f"GW connect failed: {gw_client.reason_code}"

        ha_client.subscribe("homeassistant/#")
        ha_client.subscribe(f"gh/v1/{system_id}/state/#")
        gw_client.subscribe(gateway_tx_topic(system_id, gw_id))

        # 6. Gateway sends heartbeat + encrypted TELEM -> HA receives canonical telemetry + diagnostics!
        gw_client.publish(
            f"gh/v1/{system_id}/ingress/gateway/{gw_id}/status",
            {
                "schema": "gh.lora.gw-status/1",
                "gateway_id": gw_id,
                "short_addr": gw_short,
                "uptime_s": 60,
                "accepting_nodes": True,
                "mains_powered": True,
                "radio_healthy": True,
                "active_children": [ctrl_node_id],
                "tx_queue_depth": 0,
                "dropped_frames": 0,
                "fw_version": "n3l-m7a04",
            },
        )
        telem_wire = encode_frame(
            system_id=system_id,
            root_key=ctrl_key,
            header=FrameHeader(
                frame_type=FrameType.TELEM,
                flags=TELEM_FLAG_CLOCK_VALID,
                src_short=ctrl_short,
                dst_short=gw_short,
                boot_id=1,
                seq=1,
                key_epoch=1,
            ),
            body=TelemBody(
                uptime_s=20,
                sampled_unix_s=int(time.time()),
                vbat_mv=4120,
                battery_pct=96,
                metrics=(TelemMetric(0, MetricQuality.OK, 2380),),
            ),
        )
        gw_client.publish(
            f"gh/v1/{system_id}/ingress/gateway/{gw_id}/{ctrl_node_id}/frame",
            {
                "schema": "gh.lora.frame/1",
                "gateway_id": gw_id,
                "node_id": ctrl_node_id,
                "rx_ts_ms": int(time.time() * 1000),
                "rssi_dbm": -69,
                "channel": 23,
                "frame_b64": base64.b64encode(telem_wire).decode("ascii"),
            },
        )
        ha_client.wait_for(
            lambda m: m[0] == canonical_telemetry_topic(system_id, ctrl_node_id)
        )
        ha_client.wait_for(
            lambda m: m[0] == n3l_gateway_diagnostics_topic(system_id, gw_id)
            and json.loads(m[1]).get("online") is True
        )

        # 7. HA controlled downlink: relay_set blocked (level 2), noop_ping dispatched -> CMD_ACK!
        ha_client.publish(
            n3l_ha_control_topic(system_id, ctrl_node_id),
            {"action": "relay_set", "channel": 0, "state": True, "request_id": "e2e-rel-1"},
        )
        _, rel_payload, _ = ha_client.wait_for(
            lambda m: m[0] == n3l_node_command_result_topic(system_id, ctrl_node_id)
            and json.loads(m[1]).get("request_id") == "e2e-rel-1"
        )
        assert json.loads(rel_payload)["code"] == "relay_control_disabled"

        ha_client.publish(
            n3l_ha_control_topic(system_id, ctrl_node_id),
            {"action": "noop_ping", "request_id": "e2e-ping-1"},
        )
        _, tx_payload, _ = gw_client.wait_for(
            lambda m: m[0] == gateway_tx_topic(system_id, gw_id)
            and json.loads(m[1]).get("kind") == "cmd_req"
        )
        tx_doc = json.loads(tx_payload)
        decoded_cmd = decode_frame(
            base64.b64decode(tx_doc["frame_b64"]),
            system_id=system_id,
            root_key=ctrl_key,
        )
        assert isinstance(decoded_cmd.body, CmdReqBody)
        assert decoded_cmd.body.action_code == int(ActionCode.NOOP_PING)

        ack_wire = encode_frame(
            system_id=system_id,
            root_key=ctrl_key,
            header=FrameHeader(
                frame_type=FrameType.CMD_ACK,
                flags=0,
                src_short=ctrl_short,
                dst_short=gw_short,
                boot_id=1,
                seq=decoded_cmd.header.seq,
                key_epoch=1,
            ),
            body=CmdAckBody(
                path_version=1,
                status=CmdAckStatus.EXEC_OK,
                executed_unix_s=int(time.time()),
                cmd_high_water=decoded_cmd.header.seq,
                effect_count=1,
            ),
        )
        gw_client.publish(
            f"gh/v1/{system_id}/ingress/gateway/{gw_id}/{ctrl_node_id}/frame",
            {
                "schema": "gh.lora.frame/1",
                "gateway_id": gw_id,
                "node_id": ctrl_node_id,
                "rx_ts_ms": int(time.time() * 1000),
                "rssi_dbm": -70,
                "channel": 23,
                "frame_b64": base64.b64encode(ack_wire).decode("ascii"),
            },
        )
        ha_client.wait_for(
            lambda m: m[0] == n3l_node_diagnostics_topic(system_id, ctrl_node_id)
            and json.loads(m[1]).get("last_cmd_status") == "exec_ok"
        )

        # 8. Live retirement via node_retirement_cli + real Mosquitto DynSec + HA tombstones!
        prov_pw_file = tmp_dir / "prov.pass"
        prov_pw_file.write_text(prov_creds.password + "\n", encoding="utf-8")
        os.chmod(prov_pw_file, 0o600)
        old_env = dict(os.environ)
        try:
            os.environ.update(
                {
                    "GH_MQTT_HOST": "127.0.0.1",
                    "GH_MQTT_PORT": str(port),
                    "GH_PROVISIONING_MQTT_USERNAME": prov_creds.username,
                    "GH_PROVISIONING_MQTT_PASSWORD_FILE": str(prov_pw_file),
                    "GH_PROVISIONING_MQTT_CLIENT_ID": prov_creds.client_id,
                    "GH_MQTT_TLS": "false",
                }
            )
            for hw in (ctrl_hw, gw_hw):
                out, err = StringIO(), StringIO()
                rc = retirement_cli_main(
                    [
                        "--db",
                        str(reg_db),
                        "--n3l-state-db",
                        str(n3l_db),
                        "retire",
                        hw,
                        "--system-id",
                        system_id,
                    ],
                    stdout=out,
                    stderr=err,
                )
                if rc != 0:
                    raise RuntimeError(f"retire failed hw={hw}: {err.getvalue()}")
        finally:
            os.environ.clear()
            os.environ.update(old_env)

        service._process_retirement_jobs()
        ha_client.wait_for(
            lambda m: m[0] == f"homeassistant/device/{ctrl_node_id}_n3l/config"
            and m[1] == b""
        )
        ha_client.wait_for(
            lambda m: m[0] == f"homeassistant/device/n3l_gw_{gw_id}/config"
            and m[1] == b""
        )

        # Confirm retired gw_n3l_* DynSec credentials are rejected by Mosquitto 2!
        gw_client.close()
        gw_retry = _MqttTestClient(
            host="127.0.0.1",
            port=port,
            client_id=str(gw_lora["gateway_mqtt_client_id"]),
            username=str(gw_lora["gateway_mqtt_username"]),
            password=str(gw_lora["gateway_mqtt_password"]),
        )
        clients_to_close.append(gw_retry)
        assert not gw_retry.connect(timeout_s=4.0), "revoked gateway MUST be rejected"

        # Confirm N3-L sequence floor preserved in SQLite!
        store = N3lSqliteStore(n3l_db)
        try:
            seqs = store.load_sequences(system_id)
            assert seqs[(ctrl_node_id, "cmd_id")] == 1
        finally:
            store.close()

        return {
            "schema": "gh.n3l.m7a04-cloud-e2e/1",
            "status": "PASS",
            "stages": [
                "dynsec_service_bootstrap",
                "wifi_first_registration_lora_auto_provision",
                "gateway_heartbeat_and_telem_canonical",
                "ha_readonly_diagnostics_and_controlled_downlink",
                "relay_set_default_rejected",
                "noop_ping_cmd_ack_exec_ok",
                "live_retirement_dynsec_and_ha_tombstones",
            ],
            "gw_node_id": gw_node_id,
            "gateway_id": gw_id,
            "ctrl_node_id": ctrl_node_id,
        }
    finally:
        for client in clients_to_close:
            client.close()
        if service is not None:
            try:
                service.client.disconnect()
                service.client.loop_stop()
            except Exception:
                pass
            if service._owned_n3l_replay_registry is not None:
                service._owned_n3l_replay_registry.close()  # type: ignore[attr-defined]
            if service._owned_n3l_router is not None:
                service._owned_n3l_router.close()
            if service.registration_registry is not None:
                service.registration_registry.close()
        subprocess.run(
            ["docker", "rm", "-f", container_name],
            check=False,
            capture_output=True,
        )
        shutil.rmtree(tmp_dir, ignore_errors=True)


def run_monitor_endurance(args: argparse.Namespace) -> int:
    password = _read_secret_file(args.password_file) if args.password_file else None
    acc = EnduranceAccumulator(expected_period_s=args.expected_period_s)
    topic = canonical_telemetry_topic(args.system_id, args.node_id)
    csv_path = Path(args.output_csv)
    json_path = Path(args.output_json)
    csv_path.parent.mkdir(parents=True, exist_ok=True)
    json_path.parent.mkdir(parents=True, exist_ok=True)

    stop_event = threading.Event()
    client_id = args.client_id or f"gh-m7a04-mon-{secrets.token_hex(3)}"
    client = mqtt.Client(
        callback_api_version=mqtt.CallbackAPIVersion.VERSION2,
        client_id=client_id,
        protocol=mqtt.MQTTv5,
    )
    if args.username:
        client.username_pw_set(args.username, password)
    if args.tls:
        client.tls_set(ca_certs=args.ca_file)

    with csv_path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.writer(handle)
        writer.writerow(["ts_utc", "boot_id", "seq", "vbat_mv", "battery_pct"])
        handle.flush()

        def on_connect(
            _c: mqtt.Client,
            _u: Any,
            _f: Any,
            reason_code: Any,
            _p: Any,
        ) -> None:
            if getattr(reason_code, "is_failure", False):
                print(f"MQTT connect rejected: {reason_code}", file=sys.stderr)
                stop_event.set()
                return
            _c.subscribe(topic, qos=1)

        def on_message(_c: mqtt.Client, _u: Any, msg: mqtt.MQTTMessage) -> None:
            if msg.retain:
                return
            try:
                doc = json.loads(msg.payload.decode("utf-8"))
            except (UnicodeDecodeError, json.JSONDecodeError):
                return
            if not isinstance(doc, dict):
                return
            now_s = time.time()
            sample = acc.add_document(doc, received_unix_s=now_s)
            if sample is not None:
                ts_iso = (
                    datetime.fromtimestamp(now_s, tz=UTC)
                    .isoformat(timespec="seconds")
                    .replace("+00:00", "Z")
                )
                writer.writerow(
                    [ts_iso, sample.boot_id, sample.seq, sample.vbat_mv, sample.battery_pct]
                )
                handle.flush()
                json_path.write_text(
                    json.dumps(acc.summary(), indent=2, sort_keys=True) + "\n",
                    encoding="utf-8",
                )

        client.on_connect = on_connect
        client.on_message = on_message
        client.connect(args.host, args.port, keepalive=60)
        client.loop_start()
        try:
            stop_event.wait(timeout=args.duration_s)
        except KeyboardInterrupt:
            pass
        finally:
            client.disconnect()
            client.loop_stop()

    summary = acc.summary()
    json_path.write_text(
        json.dumps(summary, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    print(json.dumps(summary, separators=(",", ":"), sort_keys=True))
    return 0


def build_arg_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="M7-A-04 N3-L whole-stack E2E and endurance verification tool"
    )
    sub = parser.add_subparsers(dest="command", required=True)

    e2e = sub.add_parser("cloud-e2e", help="Run live Mosquitto 2 full M7-A-01+02+03 E2E")
    e2e.add_argument("--image", default=DEFAULT_MOSQUITTO_IMAGE)

    mon = sub.add_parser("monitor-endurance", help="Record read-only telemetry CSV + JSON")
    mon.add_argument("--host", required=True)
    mon.add_argument("--port", type=int, default=11883)
    mon.add_argument("--username", default=None)
    mon.add_argument("--password-file", default=None)
    mon.add_argument("--client-id", default=None)
    mon.add_argument("--tls", action="store_true")
    mon.add_argument("--ca-file", default=None)
    mon.add_argument("--system-id", required=True)
    mon.add_argument("--node-id", required=True)
    mon.add_argument("--duration-s", type=float, default=172800.0)
    mon.add_argument("--expected-period-s", type=float, default=45.0)
    mon.add_argument("--output-csv", required=True)
    mon.add_argument("--output-json", required=True)

    ev = sub.add_parser("evaluate-endurance", help="Evaluate recorded endurance/droop JSON")
    ev.add_argument("summary_json")
    ev.add_argument("--min-duration-h", type=float, default=48.0)
    ev.add_argument("--min-vbat-mv", type=int, default=3300)
    ev.add_argument("--min-pdr", type=float, default=0.98)
    ev.add_argument("--max-boot-changes", type=int, default=0)
    ev.add_argument("--max-gap-s", type=float, default=300.0)
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_arg_parser()
    args = parser.parse_args(argv)
    if args.command == "cloud-e2e":
        result = run_cloud_e2e(image=args.image)
        print(json.dumps(result, separators=(",", ":"), sort_keys=True))
        return 0
    if args.command == "monitor-endurance":
        return run_monitor_endurance(args)
    if args.command == "evaluate-endurance":
        summary = json.loads(Path(args.summary_json).read_text(encoding="utf-8"))
        ok, failures = evaluate_endurance_summary(
            summary,
            min_duration_h=args.min_duration_h,
            min_vbat_mv=args.min_vbat_mv,
            min_pdr=args.min_pdr,
            max_boot_changes=args.max_boot_changes,
            max_gap_s=args.max_gap_s,
        )
        print(
            json.dumps(
                {"status": "PASS" if ok else "FAIL", "failures": failures},
                separators=(",", ":"),
                sort_keys=True,
            )
        )
        return 0 if ok else 1
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
