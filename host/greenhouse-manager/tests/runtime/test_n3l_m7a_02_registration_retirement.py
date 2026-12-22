from __future__ import annotations

import base64
import json
from datetime import UTC, datetime, timedelta
from io import StringIO
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from greenhouse_manager.ops.node_retirement_cli import main as retirement_cli_main
from greenhouse_manager.runtime.config import Settings
from greenhouse_manager.runtime.credential_lifecycle import CredentialLifecycleStore
from greenhouse_manager.runtime.dynsec_plan import (
    GatewayCredentials,
    GatewayProvisioningPlan,
    NodeCredentials,
    NodeProvisioningPlan,
)
from greenhouse_manager.runtime.mqtt_service import ManagerMqttService
from greenhouse_manager.runtime.n3l_registration import (
    N3lRegistrationError,
    N3lRegistrationProvisioner,
    classify_lora_registration,
    derive_gateway_id,
)
from greenhouse_manager.runtime.n3l_router import N3lRouter
from greenhouse_manager.runtime.n3l_store import N3lSqliteStore
from greenhouse_manager.runtime.n3l_wire import (
    TELEM_FLAG_CLOCK_VALID,
    ActionCode,
    FrameHeader,
    FrameType,
    MetricQuality,
    TelemBody,
    TelemMetric,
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
from greenhouse_manager.runtime.pairing_service import PairingProvisioningError
from greenhouse_manager.runtime.registration import RegistrationRegistry

SYSTEM_ID = "gh_m7a02_01"
MANAGER_ID = "manager-m7a02-01"
NOW = datetime(2026, 12, 22, 10, 0, 0, tzinfo=UTC)
CLUSTER_LINK_KEY = bytes.fromhex(
    "b0b1b2b3b4b5b6b7b8b9babbbcbdbebfc0c1c2c3c4c5c6c7c8c9cacbcccdcecf"
)
CA_PEM = "-----BEGIN CERTIFICATE-----\nTESTCA\n-----END CERTIFICATE-----\n"


def _b64(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode("ascii")


def _unb64(text: str) -> bytes:
    return base64.urlsafe_b64decode(text + "=" * ((4 - len(text) % 4) % 4))


class RecordingIdentityProvisioner:
    """In-memory DynSec stand-in supporting both node and gateway plans."""

    def __init__(self, *, fail_on_gateway: bool = False) -> None:
        self.fail_on_gateway = fail_on_gateway
        self.provisioned: list[object] = []
        self.deprovisioned: list[object] = []
        self.active_plans: dict[str, object] = {}

    def provision(
        self,
        plan: NodeProvisioningPlan | GatewayProvisioningPlan,
        credentials: NodeCredentials | GatewayCredentials,
    ) -> None:
        if self.fail_on_gateway and isinstance(plan, GatewayProvisioningPlan):
            raise RuntimeError("injected gateway dynsec failure")
        self.provisioned.append((plan, credentials))
        self.active_plans[plan.username] = plan

    def deprovision(
        self, plan: NodeProvisioningPlan | GatewayProvisioningPlan
    ) -> None:
        self.deprovisioned.append(plan)
        self.active_plans.pop(plan.username, None)


class RecordingRetirementRevoker:
    def __init__(self) -> None:
        self.node_calls: list[tuple[str, int]] = []
        self.gateway_calls: list[tuple[str, str, int]] = []

    def revoke(self, job: object, generation: int) -> None:
        self.node_calls.append((job.node_id, generation))

    def revoke_gateway(
        self, job: object, gateway_id: str, generation: int
    ) -> None:
        self.gateway_calls.append((job.node_id, gateway_id, generation))


def _hello(
    *,
    hardware_id: str,
    pairing_id: str,
    model: str,
    capabilities: list[str],
) -> dict[str, object]:
    return {
        "schema": "gh.pair.hello/1",
        "pairing_id": pairing_id,
        "hardware_id": hardware_id,
        "model": model,
        "fw_version": "n3l-m7a02-test",
        "node_nonce": _b64(bytes(range(32))),
        "capabilities": capabilities,
        "sent_at_ms": 1766397600000,
    }


def _build_pairing_stack(
    tmp_path: Path,
    *,
    enable_n3l: bool = True,
    allow_gateway_auto_grant: bool = False,
    cluster_link_key: bytes | None = CLUSTER_LINK_KEY,
    fail_on_gateway_dynsec: bool = False,
) -> dict[str, object]:
    reg_db = tmp_path / "registration.sqlite3"
    lifecycle_db = tmp_path / "credential-lifecycle.sqlite3"
    peer_db = tmp_path / "peer-trust.sqlite3"
    auth_db = tmp_path / "relay-auth.sqlite3"
    key_dir = tmp_path / "relay-keys"
    n3l_db = tmp_path / "n3l-state.sqlite3"

    registry = RegistrationRegistry(reg_db)
    credential_store = CredentialLifecycleStore(lifecycle_db)
    peer_trust = SystemPeerTrustStore(peer_db)
    peer_trust.initialize_baseline(SYSTEM_ID, now=NOW)
    key_admin = SqliteNodeApplicationKeyAdmin(
        auth_db,
        key_dir,
        node_state=registry.node_id_lease_state,
    )
    identity = RecordingIdentityProvisioner(fail_on_gateway=fail_on_gateway_dynsec)

    product_issuer = ManagedProductCredentialIssuer(
        ManagedApplicationKeyLifecycle(key_admin),
        ManagedMqttCredentialLifecycle(credential_store),
    )
    simplified_issuer = SimplifiedCredentialBundleIssuer(peer_trust)

    n3l_provisioner: N3lRegistrationProvisioner | None = None
    if enable_n3l:
        n3l_provisioner = N3lRegistrationProvisioner(
            system_id=SYSTEM_ID,
            state_db_path=n3l_db,
            allow_gateway_auto_grant=allow_gateway_auto_grant,
            cluster_link_key=cluster_link_key,
        )

    stager = SimplifiedProvisioningStager(
        identity_provisioner=identity,
        product_issuer=product_issuer,
        simplified_issuer=simplified_issuer,
        system_id=SYSTEM_ID,
        broker_host="mqtt.greenhouse.local",
        broker_port=8883,
        broker_tls_server_name="mqtt.greenhouse.local",
        ca_pem=CA_PEM,
        registration_registry=registry,
        n3l_provisioner=n3l_provisioner,
    )
    coordinator = SimplifiedPairingCoordinator(
        registry,
        stager,
        manager_id=MANAGER_ID,
    )
    return {
        "registry": registry,
        "credential_store": credential_store,
        "peer_trust": peer_trust,
        "key_admin": key_admin,
        "identity": identity,
        "n3l_provisioner": n3l_provisioner,
        "stager": stager,
        "coordinator": coordinator,
        "reg_db": reg_db,
        "lifecycle_db": lifecycle_db,
        "n3l_db": n3l_db,
    }


def _complete_wifi_registration(
    stack: dict[str, object],
    *,
    hardware_id: str,
    pairing_id: str,
    model: str,
    capabilities: list[str],
    setup_secret: bytes,
    now: datetime = NOW,
) -> tuple[str, dict[str, object]]:
    registry: RegistrationRegistry = stack["registry"]  # type: ignore[assignment]
    coordinator: SimplifiedPairingCoordinator = stack["coordinator"]  # type: ignore[assignment]
    registry.observe_hello(
        _hello(
            hardware_id=hardware_id,
            pairing_id=pairing_id,
            model=model,
            capabilities=capabilities,
        ),
        now=now,
    )
    coordinator.import_setup_secret(
        hardware_id, pairing_id, setup_secret=setup_secret
    )
    node_nonce = b"\x11" * 16
    offer = coordinator.begin(
        hardware_id,
        pairing_id,
        node_nonce=_b64(node_nonce),
        now=now,
    )
    transcript = PairingTranscript(
        pairing_id=pairing_id,
        hardware_id=hardware_id,
        manager_id=MANAGER_ID,
        node_nonce=node_nonce,
        manager_nonce=_unb64(offer.manager_nonce),
    )
    node_proof = build_setup_proof(setup_secret, transcript, role="node")
    encrypted = coordinator.establish(
        offer.session_id,
        node_proof=_b64(node_proof),
        now=now,
    )
    plaintext = decrypt_credential_bundle(
        derive_bootstrap_key(setup_secret, transcript),
        transcript,
        nonce=_unb64(encrypted.nonce),
        ciphertext=_unb64(encrypted.ciphertext),
    )
    bundle_doc = json.loads(plaintext.decode("utf-8"))
    coordinator.acknowledge(
        offer.session_id,
        delivery_digest=encrypted.delivery_digest,
        now=now,
    )
    return encrypted.node_id, bundle_doc


def _close_stack(stack: dict[str, object]) -> None:
    if stack["n3l_provisioner"] is not None:
        stack["n3l_provisioner"].close()  # type: ignore[union-attr]
    for key in ("key_admin", "peer_trust", "credential_store", "registry"):
        stack[key].close()  # type: ignore[union-attr]


def test_classify_rejects_lora_proxy_and_unknown_model_gets_no_privileges() -> None:
    with pytest.raises(N3lRegistrationError, match="lora_proxy_registration_forbidden"):
        classify_lora_registration(
            model="greenhouse-lora-c6",
            capabilities=["mqtt-runtime-credentials", "lora-proxy-registration"],
        )

    assert (
        classify_lora_registration(
            model="greenhouse-wifi-c6",
            capabilities=["mqtt-runtime-credentials", "lcd-pairing-qr"],
        )
        is None
    )
    assert (
        classify_lora_registration(
            model="unknown-clone-c6",
            capabilities=["mqtt-runtime-credentials", "lora-gateway-mains"],
            allow_gateway_auto_grant=True,
        )
        is None
    )


def test_wifi_node_registration_remains_byte_compatible_with_n3l_enabled(
    tmp_path: Path,
) -> None:
    stack = _build_pairing_stack(tmp_path, enable_n3l=True, allow_gateway_auto_grant=True)
    try:
        node_id, doc = _complete_wifi_registration(
            stack,
            hardware_id="ghw-c6-111111111111",
            pairing_id="11111111-1111-4111-8111-111111111111",
            model="greenhouse-wifi-c6",
            capabilities=["mqtt-runtime-credentials", "lcd-pairing-qr"],
            setup_secret=b"\x21" * 32,
        )
        assert "lora" not in doc
        assert set(doc.keys()) == {
            "broker_host",
            "broker_port",
            "broker_tls_server_name",
            "ca_pem",
            "credential_generation",
            "mqtt_client_id",
            "mqtt_password",
            "mqtt_username",
            "n3w_application_key",
            "n3w_key_epoch",
            "node_id",
            "peer_trust_generation",
            "schema",
            "system_id",
            "system_peer_key",
        }
        record = stack["registry"].get("ghw-c6-111111111111")  # type: ignore[union-attr]
        assert record.transport == "wifi"
        assert record.lora_short_addr is None
        assert record.lora_role is None
        assert record.lora_key_epoch is None
        assert record.lora_gateway_id is None

        store = N3lSqliteStore(stack["n3l_db"])  # type: ignore[arg-type]
        try:
            assert store.load_nodes(SYSTEM_ID) == []
            assert store.load_gateway_leases(SYSTEM_ID) == []
        finally:
            store.close()
        assert node_id == doc["node_id"]
    finally:
        _close_stack(stack)


def test_empty_db_lora_nodes_and_gateway_auto_provision_and_survive_restart(
    tmp_path: Path,
) -> None:
    stack = _build_pairing_stack(tmp_path, enable_n3l=True, allow_gateway_auto_grant=True)
    try:
        gw_node_id, gw_doc = _complete_wifi_registration(
            stack,
            hardware_id="ghw-c6-aaaaaaaaaaaa",
            pairing_id="aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa",
            model="greenhouse-lora-c6",
            capabilities=["mqtt-runtime-credentials", "lora-gateway-mains"],
            setup_secret=b"\x31" * 32,
        )
        child1_id, child1_doc = _complete_wifi_registration(
            stack,
            hardware_id="ghw-c6-bbbbbbbbbbbb",
            pairing_id="bbbbbbbb-bbbb-4bbb-8bbb-bbbbbbbbbbbb",
            model="greenhouse-lora-c6",
            capabilities=["mqtt-runtime-credentials", "lora-control-mains"],
            setup_secret=b"\x32" * 32,
        )
        child2_id, child2_doc = _complete_wifi_registration(
            stack,
            hardware_id="ghw-c6-cccccccccccc",
            pairing_id="cccccccc-cccc-4ccc-8ccc-cccccccccccc",
            model="greenhouse-lora-c6",
            capabilities=["mqtt-runtime-credentials", "lora-sensor-battery"],
            setup_secret=b"\x33" * 32,
        )

        # Unique non-overlapping short addresses across gateway + child nodes.
        gw_lora = gw_doc["lora"]
        c1_lora = child1_doc["lora"]
        c2_lora = child2_doc["lora"]
        short_addrs = {
            gw_lora["lora_short_addr"],
            c1_lora["lora_short_addr"],
            c2_lora["lora_short_addr"],
        }
        assert len(short_addrs) == 3
        assert all(1 <= addr <= 65534 for addr in short_addrs)

        # Gateway received independent gw_n3l_* DynSec identity & lease.
        expected_gw_id = derive_gateway_id(gw_node_id)
        assert gw_lora["lora_role"] == "gateway_mains"
        assert gw_lora["gateway_id"] == expected_gw_id
        assert gw_lora["gateway_mqtt_username"].startswith("ghg_")
        assert gw_lora["gateway_mqtt_client_id"] == expected_gw_id
        assert gw_lora["gateway_mqtt_password"]
        assert gw_lora["cluster_link_key"] == _b64(CLUSTER_LINK_KEY)

        identity: RecordingIdentityProvisioner = stack["identity"]  # type: ignore[assignment]
        assert gw_lora["gateway_mqtt_username"] in identity.active_plans
        assert gw_doc["mqtt_username"] in identity.active_plans

        # Child nodes received distinct 32-byte non-zero root keys.
        key1 = _unb64(c1_lora["node_root_key"])
        key2 = _unb64(c2_lora["node_root_key"])
        assert len(key1) == 32 and any(key1)
        assert len(key2) == 32 and any(key2)
        assert key1 != key2
        assert c1_lora["lora_role"] == "control_mains"
        assert c2_lora["lora_role"] == "sensor_battery"
        assert c1_lora["lora_key_epoch"] == 1

        # Registration archive persisted backward-compatible LoRa fields.
        registry: RegistrationRegistry = stack["registry"]  # type: ignore[assignment]
        gw_rec = registry.get("ghw-c6-aaaaaaaaaaaa")
        assert gw_rec.transport == "lora"
        assert gw_rec.lora_role == "gateway_mains"
        assert gw_rec.lora_gateway_id == expected_gw_id
        assert gw_rec.lora_short_addr == gw_lora["lora_short_addr"]

        c1_rec = registry.get("ghw-c6-bbbbbbbbbbbb")
        assert c1_rec.transport == "lora"
        assert c1_rec.lora_role == "control_mains"
        assert c1_rec.lora_short_addr == c1_lora["lora_short_addr"]
        assert c1_rec.lora_key_epoch == 1
        assert c1_rec.lora_gateway_id is None

        # Cold-boot a brand new N3lRouter from the persisted SQLite DB (zero manual seeding!).
        router = N3lRouter(system_id=SYSTEM_ID, state_db_path=stack["n3l_db"])  # type: ignore[arg-type]
        try:
            lease = router.get_gateway_lease(expected_gw_id)
            assert lease is not None and not lease.revoked
            assert lease.short_addr == gw_lora["lora_short_addr"]
            node1 = router.get_node(child1_id)
            assert node1 is not None
            assert node1.lora_short_addr == c1_lora["lora_short_addr"]
            assert node1.node_root_key == key1
            node2 = router.get_node(child2_id)
            assert node2 is not None
            assert node2.lora_role == "sensor_battery"
        finally:
            router.close()
    finally:
        _close_stack(stack)


def test_gateway_auto_grant_denied_by_default_adr0012_3(tmp_path: Path) -> None:
    stack = _build_pairing_stack(tmp_path, enable_n3l=True, allow_gateway_auto_grant=False)
    try:
        _node_id, doc = _complete_wifi_registration(
            stack,
            hardware_id="ghw-c6-dddddddddddd",
            pairing_id="dddddddd-dddd-4ddd-8ddd-dddddddddddd",
            model="greenhouse-lora-c6",
            capabilities=["mqtt-runtime-credentials", "lora-gateway-mains"],
            setup_secret=b"\x41" * 32,
        )
        # Registered node keeps its own Wi-Fi MQTT identity, but MUST NOT obtain
        # gateway forwarding lease or gw_n3l_* DynSec credentials.
        assert "lora" not in doc
        identity: RecordingIdentityProvisioner = stack["identity"]  # type: ignore[assignment]
        assert not any(name.startswith("ghg_") for name in identity.active_plans)
        store = N3lSqliteStore(stack["n3l_db"])  # type: ignore[arg-type]
        try:
            assert store.load_gateway_leases(SYSTEM_ID) == []
        finally:
            store.close()
    finally:
        _close_stack(stack)


def test_lora_proxy_registration_rejected_before_mutation(tmp_path: Path) -> None:
    stack = _build_pairing_stack(tmp_path, enable_n3l=True, allow_gateway_auto_grant=True)
    try:
        with pytest.raises(PairingProvisioningError, match="lora_proxy_registration_forbidden"):
            _complete_wifi_registration(
                stack,
                hardware_id="ghw-c6-eeeeeeeeeeee",
                pairing_id="eeeeeeee-eeee-4eee-8eee-eeeeeeeeeeee",
                model="greenhouse-lora-c6",
                capabilities=[
                    "mqtt-runtime-credentials",
                    "lora-control-mains",
                    "lora-proxy-registration",
                ],
                setup_secret=b"\x51" * 32,
            )
        identity: RecordingIdentityProvisioner = stack["identity"]  # type: ignore[assignment]
        assert identity.active_plans == {}
        store = N3lSqliteStore(stack["n3l_db"])  # type: ignore[arg-type]
        try:
            assert store.load_nodes(SYSTEM_ID) == []
            assert store.load_gateway_leases(SYSTEM_ID) == []
        finally:
            store.close()
    finally:
        _close_stack(stack)


def test_abort_rolls_back_staged_lora_node_and_gateway_dynsec(tmp_path: Path) -> None:
    stack = _build_pairing_stack(tmp_path, enable_n3l=True, allow_gateway_auto_grant=True)
    try:
        registry: RegistrationRegistry = stack["registry"]  # type: ignore[assignment]
        coordinator: SimplifiedPairingCoordinator = stack["coordinator"]  # type: ignore[assignment]
        hw = "ghw-c6-ffffffffffff"
        pid = "ffffffff-ffff-4fff-8fff-ffffffffffff"
        secret = b"\x61" * 32
        registry.observe_hello(
            _hello(
                hardware_id=hw,
                pairing_id=pid,
                model="greenhouse-lora-c6",
                capabilities=["mqtt-runtime-credentials", "lora-gateway-mains"],
            ),
            now=NOW,
        )
        coordinator.import_setup_secret(hw, pid, setup_secret=secret)
        nonce = b"\x22" * 16
        offer = coordinator.begin(hw, pid, node_nonce=_b64(nonce), now=NOW)
        transcript = PairingTranscript(
            pairing_id=pid,
            hardware_id=hw,
            manager_id=MANAGER_ID,
            node_nonce=nonce,
            manager_nonce=_unb64(offer.manager_nonce),
        )
        coordinator.establish(
            offer.session_id,
            node_proof=_b64(build_setup_proof(secret, transcript, role="node")),
            now=NOW,
        )
        # Abort before acknowledge -> MUST roll back gw_n3l_* DynSec AND N3-L DB row.
        coordinator.abort(offer.session_id)

        identity: RecordingIdentityProvisioner = stack["identity"]  # type: ignore[assignment]
        assert identity.active_plans == {}
        store = N3lSqliteStore(stack["n3l_db"])  # type: ignore[arg-type]
        try:
            assert store.load_gateway_leases(SYSTEM_ID) == []
            assert store.load_nodes(SYSTEM_ID) == []
        finally:
            store.close()
    finally:
        _close_stack(stack)


def test_retirement_cleanup_clears_node_and_gateway_and_preserves_sequence_floor(
    tmp_path: Path,
) -> None:
    stack = _build_pairing_stack(tmp_path, enable_n3l=True, allow_gateway_auto_grant=True)
    try:
        gw_node_id, gw_doc = _complete_wifi_registration(
            stack,
            hardware_id="ghw-c6-121212121212",
            pairing_id="12121212-1212-4121-8121-121212121212",
            model="greenhouse-lora-c6",
            capabilities=["mqtt-runtime-credentials", "lora-gateway-mains"],
            setup_secret=b"\x71" * 32,
        )
        child_id, child_doc = _complete_wifi_registration(
            stack,
            hardware_id="ghw-c6-343434343434",
            pairing_id="34343434-3434-4343-8343-343434343434",
            model="greenhouse-lora-c6",
            capabilities=["mqtt-runtime-credentials", "lora-control-mains"],
            setup_secret=b"\x72" * 32,
        )
        gw_id = gw_doc["lora"]["gateway_id"]
        gw_short = gw_doc["lora"]["lora_short_addr"]
        child_short = child_doc["lora"]["lora_short_addr"]
        child_key = _unb64(child_doc["lora"]["node_root_key"])
    finally:
        _close_stack(stack)

    n3l_db: Path = stack["n3l_db"]  # type: ignore[assignment]
    reg_db: Path = stack["reg_db"]  # type: ignore[assignment]
    lifecycle_db: Path = stack["lifecycle_db"]  # type: ignore[assignment]
    # Copy credential lifecycle records into reg_db as node_retirement_cli uses one DB path
    # OR exercise CLI with matching lifecycle store in reg_db.
    with CredentialLifecycleStore(reg_db) as lc:
        lc.activate(
            hardware_id="ghw-c6-121212121212",
            node_id=gw_node_id,
            generation=1,
            now=NOW,
        )
        lc.activate(
            hardware_id="ghw-c6-343434343434",
            node_id=child_id,
            generation=1,
            now=NOW,
        )

    # Bind route and dispatch a pending command so retirement must clear both.
    router = N3lRouter(system_id=SYSTEM_ID, state_db_path=n3l_db)
    try:
        router.record_gateway_heartbeat(
            system_id=SYSTEM_ID,
            gateway_id=gw_id,
            short_addr=gw_short,
            uptime_s=10,
            accepting_nodes=True,
            mains_powered=True,
            radio_healthy=True,
            active_children=(child_id,),
            now=NOW,
        )
        router.bind_node_path(node_id=child_id, gateway_id=gw_id, path_version=1, now=NOW)
        router.update_node_boot_id(child_id, 5)
        disp = router.dispatch_command(
            node_id=child_id,
            action_code=ActionCode.RELAY_SET,
            args=b"\x01\x01",
            now=NOW,
        )
        assert disp.status == "dispatched" and disp.command is not None
        assert disp.command.cmd_id == 1
    finally:
        router.close()

    # Retire the child node through node_retirement_cli with --n3l-state-db.
    revoker = RecordingRetirementRevoker()
    stdout = StringIO()
    stderr = StringIO()
    rc = retirement_cli_main(
        [
            "--db",
            str(reg_db),
            "--n3l-state-db",
            str(n3l_db),
            "retire",
            "ghw-c6-343434343434",
            "--system-id",
            SYSTEM_ID,
        ],
        stdout=stdout,
        stderr=stderr,
        credential_revoker=revoker,
    )
    assert rc == 0, stderr.getvalue()
    assert revoker.node_calls == [(child_id, 1)]
    assert revoker.gateway_calls == []

    # Verify child node removed, route cleared, pending command superseded, sequence floor preserved!
    store = N3lSqliteStore(n3l_db)
    try:
        assert store.load_nodes(SYSTEM_ID) == []
        assert store.load_routes(SYSTEM_ID) == []
        cmds = store.load_commands(SYSTEM_ID)
        assert len(cmds) == 1 and cmds[0]["status"] == "superseded"
        seqs = store.load_sequences(SYSTEM_ID)
        assert seqs[(child_id, "cmd_id")] == 1
    finally:
        store.close()

    # Retire the gateway node through node_retirement_cli -> revokes BOTH node and gw_n3l_*!
    stdout = StringIO()
    stderr = StringIO()
    rc = retirement_cli_main(
        [
            "--db",
            str(reg_db),
            "--n3l-state-db",
            str(n3l_db),
            "retire",
            "ghw-c6-121212121212",
            "--system-id",
            SYSTEM_ID,
        ],
        stdout=stdout,
        stderr=stderr,
        credential_revoker=revoker,
    )
    assert rc == 0, stderr.getvalue()
    assert revoker.gateway_calls == [(gw_node_id, gw_id, 1)]

    # Reload N3lRouter -> retired gateway heartbeat & child frames MUST be rejected!
    router2 = N3lRouter(system_id=SYSTEM_ID, state_db_path=n3l_db)
    try:
        hb = router2.record_gateway_heartbeat(
            system_id=SYSTEM_ID,
            gateway_id=gw_id,
            short_addr=gw_short,
            uptime_s=20,
            accepting_nodes=True,
            mains_powered=True,
            radio_healthy=True,
            active_children=(),
            now=NOW + timedelta(seconds=15),
        )
        assert hb.status == "rejected"
        assert hb.code == "gateway_lease_revoked"
        assert router2.get_node(child_id) is None
        assert router2.get_node_by_short_addr(child_short) is None
    finally:
        router2.close()

    # Registration archive preserves retired identity & LoRa history.
    with RegistrationRegistry(reg_db) as reg:
        rec = reg.get("ghw-c6-121212121212")
        assert rec.lora_gateway_id == gw_id
        assert rec.transport == "lora"
        assert rec.retired_at is not None

    # Unused variable guard for child_key.
    assert len(child_key) == 32
    assert lifecycle_db.exists()


def test_manager_mqtt_service_retirement_job_cleans_live_n3l_router(
    tmp_path: Path,
) -> None:
    stack = _build_pairing_stack(tmp_path, enable_n3l=True, allow_gateway_auto_grant=True)
    try:
        gw_node_id, gw_doc = _complete_wifi_registration(
            stack,
            hardware_id="ghw-c6-565656565656",
            pairing_id="56565656-5656-4565-8565-565656565656",
            model="greenhouse-lora-c6",
            capabilities=["mqtt-runtime-credentials", "lora-gateway-mains"],
            setup_secret=b"\x81" * 32,
        )
        child_id, child_doc = _complete_wifi_registration(
            stack,
            hardware_id="ghw-c6-787878787878",
            pairing_id="78787878-7878-4787-8787-787878787878",
            model="greenhouse-lora-c6",
            capabilities=["mqtt-runtime-credentials", "lora-sensor-battery"],
            setup_secret=b"\x82" * 32,
        )
        gw_id = gw_doc["lora"]["gateway_id"]
        gw_short = gw_doc["lora"]["lora_short_addr"]
        child_short = child_doc["lora"]["lora_short_addr"]
        child_key = _unb64(child_doc["lora"]["node_root_key"])
    finally:
        _close_stack(stack)

    reg_db: Path = stack["reg_db"]  # type: ignore[assignment]
    n3l_db: Path = stack["n3l_db"]  # type: ignore[assignment]
    settings = Settings(
        system_id=SYSTEM_ID,
        pairing_intake_enabled=True,
        pairing_db_path=str(reg_db),
        n3l_enabled=True,
        n3l_state_db_path=str(n3l_db),
    )
    service = ManagerMqttService(settings)
    try:
        service._publish = Mock(return_value=True)  # type: ignore[method-assign]
        assert service.n3l_ingress is not None
        assert service.n3l_ingress.router.get_node(child_id) is not None
        assert service.n3l_ingress.router.get_gateway_lease(gw_id) is not None

        # Pre-retirement: heartbeat + TELEM frame succeed!
        hb = service.n3l_ingress.process_gateway_status(
            f"gh/v1/{SYSTEM_ID}/ingress/gateway/{gw_id}/status",
            json.dumps(
                {
                    "schema": "gh.lora.gw-status/1",
                    "gateway_id": gw_id,
                    "short_addr": gw_short,
                    "uptime_s": 50,
                    "accepting_nodes": True,
                    "mains_powered": True,
                    "radio_healthy": True,
                    "active_children": [child_id],
                }
            ).encode("utf-8"),
            received_at=NOW,
        )
        assert hb.status == "accepted"

        raw_frame = encode_frame(
            system_id=SYSTEM_ID,
            root_key=child_key,
            header=FrameHeader(
                frame_type=FrameType.TELEM,
                flags=TELEM_FLAG_CLOCK_VALID,
                src_short=child_short,
                dst_short=gw_short,
                boot_id=1,
                seq=1,
                key_epoch=1,
            ),
            body=TelemBody(
                uptime_s=10,
                sampled_unix_s=int(NOW.timestamp()),
                vbat_mv=3850,
                battery_pct=92,
                metrics=(TelemMetric(0, MetricQuality.OK, 2350),),
            ),
        )
        env = json.dumps(
            {
                "schema": "gh.lora.frame/1",
                "gateway_id": gw_id,
                "node_id": child_id,
                "rx_ts_ms": 1766397600123,
                "rssi_dbm": -70,
                "channel": 23,
                "frame_b64": base64.b64encode(raw_frame).decode("ascii"),
            }
        ).encode("utf-8")
        res = service.n3l_ingress.process_gateway_frame(
            f"gh/v1/{SYSTEM_ID}/ingress/gateway/{gw_id}/{child_id}/frame",
            env,
            received_at=NOW,
        )
        assert res.status == "accepted"

        # Queue retirement + credentials revoked in RegistrationRegistry, then run live cleanup.
        assert service.registration_registry is not None
        job = service.registration_registry.retire(
            "ghw-c6-787878787878", system_id=SYSTEM_ID, now=NOW
        )
        service.registration_registry.mark_credentials_revoked(
            job.retirement_id, evidence="test"
        )
        gw_job = service.registration_registry.retire(
            "ghw-c6-565656565656", system_id=SYSTEM_ID, now=NOW
        )
        service.registration_registry.mark_credentials_revoked(
            gw_job.retirement_id, evidence="test"
        )
        service._process_retirement_jobs()

        assert service.n3l_ingress.router.get_node(child_id) is None
        lease_after = service.n3l_ingress.router.get_gateway_lease(gw_id)
        assert lease_after is not None and lease_after.revoked is True

        # Post-retirement frame is immediately rejected!
        res_after = service.n3l_ingress.process_gateway_frame(
            f"gh/v1/{SYSTEM_ID}/ingress/gateway/{gw_id}/{child_id}/frame",
            env,
            received_at=NOW + timedelta(seconds=5),
        )
        assert res_after.status == "rejected"
        assert res_after.code == "gateway_lease_revoked"
        assert gw_node_id != child_id
    finally:
        if service._owned_n3l_replay_registry is not None:
            service._owned_n3l_replay_registry.close()  # type: ignore[attr-defined]
        if service._owned_n3l_router is not None:
            service._owned_n3l_router.close()
        if service.registration_registry is not None:
            service.registration_registry.close()


def test_lora_bundle_redacts_secrets_in_repr(tmp_path: Path) -> None:
    stack = _build_pairing_stack(tmp_path, enable_n3l=True, allow_gateway_auto_grant=True)
    try:
        registry: RegistrationRegistry = stack["registry"]  # type: ignore[assignment]
        stager: SimplifiedProvisioningStager = stack["stager"]  # type: ignore[assignment]
        hw = "ghw-c6-999999999999"
        pid = "99999999-9999-4999-8999-999999999999"
        registry.observe_hello(
            _hello(
                hardware_id=hw,
                pairing_id=pid,
                model="greenhouse-lora-c6",
                capabilities=["mqtt-runtime-credentials", "lora-gateway-mains"],
            ),
            now=NOW,
        )
        registry.approve(hw, pid, node_id="node_gw_redact", now=NOW)
        staged = stager.stage(
            hardware_id=hw,
            pairing_id=pid,
            node_id="node_gw_redact",
            credential_generation=1,
        )
        try:
            doc = staged.bundle.to_document()
            lora_doc = doc["lora"]
            assert isinstance(lora_doc, dict)
            bundle_repr = repr(staged.bundle)
            payload_repr = repr(staged.bundle.lora_config)
            assert lora_doc["gateway_mqtt_password"] not in bundle_repr
            assert lora_doc["gateway_mqtt_password"] not in payload_repr
            assert _b64(CLUSTER_LINK_KEY) not in bundle_repr
            assert _b64(CLUSTER_LINK_KEY) not in payload_repr
            assert "lora_config=<redacted>" in bundle_repr
        finally:
            staged.rollback()
    finally:
        _close_stack(stack)


def test_gateway_dynsec_failure_rolls_back_node_dynsec_and_n3l_store(
    tmp_path: Path,
) -> None:
    stack = _build_pairing_stack(
        tmp_path,
        enable_n3l=True,
        allow_gateway_auto_grant=True,
        fail_on_gateway_dynsec=True,
    )
    try:
        with pytest.raises(RuntimeError, match="injected gateway dynsec failure"):
            _complete_wifi_registration(
                stack,
                hardware_id="ghw-c6-abababababab",
                pairing_id="abababab-abab-4aba-8aba-abababababab",
                model="greenhouse-lora-c6",
                capabilities=["mqtt-runtime-credentials", "lora-gateway-mains"],
                setup_secret=b"\x91" * 32,
            )
        identity: RecordingIdentityProvisioner = stack["identity"]  # type: ignore[assignment]
        assert identity.active_plans == {}
        store = N3lSqliteStore(stack["n3l_db"])  # type: ignore[arg-type]
        try:
            assert store.load_gateway_leases(SYSTEM_ID) == []
            assert store.load_nodes(SYSTEM_ID) == []
        finally:
            store.close()
    finally:
        _close_stack(stack)


def test_retired_short_addr_reusable_while_preserving_registration_history(
    tmp_path: Path,
) -> None:
    stack = _build_pairing_stack(tmp_path, enable_n3l=True, allow_gateway_auto_grant=False)
    try:
        first_id, first_doc = _complete_wifi_registration(
            stack,
            hardware_id="ghw-c6-cdcdcdcdcdcd",
            pairing_id="cdcdcdcd-cdcd-4cdc-8cdc-cdcdcdcdcdcd",
            model="greenhouse-lora-c6",
            capabilities=["mqtt-runtime-credentials", "lora-sensor-battery"],
            setup_secret=b"\x92" * 32,
        )
        first_short = first_doc["lora"]["lora_short_addr"]
        assert first_short == 1

        # Retire first node in both registration archive and N3-L store.
        registry: RegistrationRegistry = stack["registry"]  # type: ignore[assignment]
        registry.retire("ghw-c6-cdcdcdcdcdcd", system_id=SYSTEM_ID, now=NOW)
        stack["n3l_provisioner"].store.retire_node(SYSTEM_ID, first_id)  # type: ignore[union-attr]

        # Next LoRa node cleanly reuses released short_addr=1 without conflict.
        second_id, second_doc = _complete_wifi_registration(
            stack,
            hardware_id="ghw-c6-efefefefefef",
            pairing_id="efefefef-efef-4efe-8efe-efefefefefef",
            model="greenhouse-lora-c6",
            capabilities=["mqtt-runtime-credentials", "lora-control-mains"],
            setup_secret=b"\x93" * 32,
        )
        assert second_id != first_id
        assert second_doc["lora"]["lora_short_addr"] == 1

        # Retired registration retains historical metadata.
        retired_rec = registry.get("ghw-c6-cdcdcdcdcdcd")
        assert retired_rec.retired_at is not None
        assert retired_rec.transport == "lora"
        assert retired_rec.lora_role == "sensor_battery"
    finally:
        _close_stack(stack)


def test_dual_stack_simplified_mqtt_service_routes_n3l_frames_without_breaking_n3w(
    tmp_path: Path,
) -> None:
    from greenhouse_manager.runtime.n3w_node_application_keys import (
        SqliteNodeApplicationKeyProvider,
    )
    from greenhouse_manager.runtime.n3w_simplified_isolated_mqtt_service import (
        N3wSimplifiedIsolatedMqttService,
    )
    from greenhouse_manager.runtime.replay_registry import ReplayRegistry

    stack = _build_pairing_stack(tmp_path, enable_n3l=True, allow_gateway_auto_grant=True)
    try:
        _gw_node_id, gw_doc = _complete_wifi_registration(
            stack,
            hardware_id="ghw-c6-135713571357",
            pairing_id="13571357-1357-4135-8135-135713571357",
            model="greenhouse-lora-c6",
            capabilities=["mqtt-runtime-credentials", "lora-gateway-mains"],
            setup_secret=b"\x94" * 32,
        )
        child_id, child_doc = _complete_wifi_registration(
            stack,
            hardware_id="ghw-c6-246824682468",
            pairing_id="24682468-2468-4246-8246-246824682468",
            model="greenhouse-lora-c6",
            capabilities=["mqtt-runtime-credentials", "lora-sensor-battery"],
            setup_secret=b"\x95" * 32,
        )
        gw_id = gw_doc["lora"]["gateway_id"]
        gw_short = gw_doc["lora"]["lora_short_addr"]
        child_short = child_doc["lora"]["lora_short_addr"]
        child_key = _unb64(child_doc["lora"]["node_root_key"])
    finally:
        _close_stack(stack)

    reg_db: Path = stack["reg_db"]  # type: ignore[assignment]
    n3l_db: Path = stack["n3l_db"]  # type: ignore[assignment]
    replay_db = tmp_path / "n3w-replay.sqlite3"
    auth_db = tmp_path / "relay-auth.sqlite3"
    key_dir = tmp_path / "relay-keys"

    settings = Settings(
        system_id=SYSTEM_ID,
        pairing_db_path=str(reg_db),
        n3w_runtime_enabled=True,
        n3w_replay_db_path=str(replay_db),
        n3w_relay_authorization_db_path=str(auth_db),
        n3w_relay_key_dir=str(key_dir),
        n3l_enabled=True,
        n3l_state_db_path=str(n3l_db),
    )
    reg = RegistrationRegistry(reg_db)
    replay = ReplayRegistry(replay_db)
    keys = SqliteNodeApplicationKeyProvider(auth_db, key_dir)
    service = N3wSimplifiedIsolatedMqttService(
        settings,
        registration=reg,
        replay=replay,
        keys=keys,
    )
    try:
        published: list[object] = []
        service._publish = Mock(side_effect=lambda msg, **kw: published.append(msg) or True)  # type: ignore[method-assign]
        service.phase4.process_relay = Mock()  # type: ignore[method-assign]

        raw_frame = encode_frame(
            system_id=SYSTEM_ID,
            root_key=child_key,
            header=FrameHeader(
                frame_type=FrameType.TELEM,
                flags=TELEM_FLAG_CLOCK_VALID,
                src_short=child_short,
                dst_short=gw_short,
                boot_id=1,
                seq=1,
                key_epoch=1,
            ),
            body=TelemBody(
                uptime_s=15,
                sampled_unix_s=int(datetime.now(UTC).timestamp()),
                vbat_mv=3900,
                battery_pct=94,
                metrics=(TelemMetric(0, MetricQuality.OK, 2410),),
            ),
        )
        msg = SimpleNamespace(
            topic=f"gh/v1/{SYSTEM_ID}/ingress/gateway/{gw_id}/{child_id}/frame",
            payload=json.dumps(
                {
                    "schema": "gh.lora.frame/1",
                    "gateway_id": gw_id,
                    "node_id": child_id,
                    "rx_ts_ms": 1766397600999,
                    "rssi_dbm": -68,
                    "channel": 23,
                    "frame_b64": base64.b64encode(raw_frame).decode("ascii"),
                }
            ).encode("utf-8"),
        )
        service._on_message(None, None, msg)  # type: ignore[arg-type]

        # N3-L handled the gh.lora.frame/1 message without calling N3-W process_relay!
        service.phase4.process_relay.assert_not_called()
        assert any(
            getattr(m, "topic", "").endswith(f"/state/{child_id}/telemetry")
            for m in published
        )
    finally:
        if service._owned_n3l_replay_registry is not None:
            service._owned_n3l_replay_registry.close()  # type: ignore[attr-defined]
        if service._owned_n3l_router is not None:
            service._owned_n3l_router.close()
        keys.close()
        replay.close()
        reg.close()


def test_cleanup_uncommitted_reconciles_crashed_gateway_stage(tmp_path: Path) -> None:
    stack = _build_pairing_stack(tmp_path, enable_n3l=True, allow_gateway_auto_grant=True)
    try:
        registry: RegistrationRegistry = stack["registry"]  # type: ignore[assignment]
        stager: SimplifiedProvisioningStager = stack["stager"]  # type: ignore[assignment]
        identity: RecordingIdentityProvisioner = stack["identity"]  # type: ignore[assignment]
        provisioner: N3lRegistrationProvisioner = stack["n3l_provisioner"]  # type: ignore[assignment]

        hw = "ghw-c6-010203040506"
        pid = "01020304-0506-4010-8020-030405060708"
        registry.observe_hello(
            _hello(
                hardware_id=hw,
                pairing_id=pid,
                model="greenhouse-lora-c6",
                capabilities=["mqtt-runtime-credentials", "lora-gateway-mains"],
            ),
            now=NOW,
        )
        registry.approve(hw, pid, node_id="node_crash_gw", now=NOW)
        staged = stager.stage(
            hardware_id=hw,
            pairing_id=pid,
            node_id="node_crash_gw",
            credential_generation=1,
        )
        # Simulate crash before commit (no rollback called on staged object).
        gw_username = staged.bundle.to_document()["lora"]["gateway_mqtt_username"]
        assert gw_username in identity.active_plans

        provisioner.cleanup_uncommitted(
            node_id="node_crash_gw",
            identity_provisioner=identity,
        )
        assert gw_username not in identity.active_plans
        store = N3lSqliteStore(stack["n3l_db"])  # type: ignore[arg-type]
        try:
            assert store.load_gateway_leases(SYSTEM_ID) == []
            assert store.load_nodes(SYSTEM_ID) == []
        finally:
            store.close()
    finally:
        _close_stack(stack)
