from __future__ import annotations

import json
import os
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from threading import Barrier, Event

import pytest

from n3w_t1_core_updater_broker_backup import (
    BACKUP_MANIFEST_FILENAME,
    DYNSEC_FILENAME,
    create_broker_backup,
    measure_broker_data,
    parse_dynsec_summary,
    required_bytes_for_backup,
    required_bytes_for_target_load,
    restore_broker_backup,
    verify_broker_backup,
)
from n3w_t1_core_updater_broker_state import (
    B1,
    B2,
    B3,
    B4,
    B5,
    B6,
    B7,
    B8,
    B9,
    B10A,
    B10B,
    BrokerStateStore,
    new_broker_transaction,
    record_capacity_event,
    validate_broker_transaction,
)
from n3w_t1_core_updater_common import TX_SCHEMA, UpdaterError
from n3w_t1_core_updater_ha_usb_state import HaUsbStateStore
from n3w_t1_core_updater_state import StateStore
from n3w_t1_core_updater_v2 import MultiComponentCoreUpdater
from n3w_t1_core_updater_v2_common import (
    A1_CLASSIFICATION_SHA256,
    TARGET_SCHEMA_V2,
    UpdaterV2Error,
)
from n3w_t1_core_updater_v2_state import V2StateStore


def _sample_dynsec(extra_client: str | None = None) -> dict:
    clients = [
        {
            "username": "manager",
            "clientid": "n3w-manager",
            "password": "FAKE_PBKDF2_HASH_DO_NOT_LEAK",
            "roles": [{"rolename": "manager-role"}],
        },
        {
            "username": "homeassistant",
            "clientid": "n3w-ha",
            "password": "FAKE_PBKDF2_HASH_HA",
            "roles": [{"rolename": "ha-role"}],
        },
    ]
    if extra_client:
        clients.append(
            {
                "username": extra_client,
                "clientid": extra_client,
                "password": "FAKE_NODE_HASH",
                "roles": [{"rolename": "node-role"}],
            }
        )
    return {
        "clients": clients,
        "roles": [
            {
                "rolename": "manager-role",
                "acls": [{"acltype": "publishClientSend", "topic": "n3w/#", "allow": True}],
            },
            {
                "rolename": "ha-role",
                "acls": [{"acltype": "subscribePattern", "topic": "homeassistant/#", "allow": True}],
            },
        ],
        "groups": [],
        "defaultACLAccess": {
            "publishClientSend": False,
            "publishClientReceive": False,
            "subscribe": False,
            "unsubscribe": False,
        },
    }


def _make_broker_data_dir(root: Path, *, extra_client: str | None = None) -> Path:
    data_dir = root / "n3wfc4-broker"
    data_dir.mkdir(mode=0o700)
    dynsec = data_dir / DYNSEC_FILENAME
    dynsec.write_text(json.dumps(_sample_dynsec(extra_client=extra_client), indent=2), encoding="utf-8")
    os.chmod(dynsec, 0o600)
    db = data_dir / "mosquitto.db"
    db.write_bytes(b"MOSQDB\x00\x01retained-sensor-payload")
    os.chmod(db, 0o600)
    return data_dir


def _sample_target_doc() -> dict:
    return {
        "schema": TARGET_SCHEMA_V2,
        "component": "broker",
        "mutation_profile": "IMAGE_ONLY_V1",
        "target_image_ref": "local/n3w-mosquitto:2.1.4-abcdef01",
        "target_platform": "linux/arm64",
        "target_archive_sha256": "1" * 64,
        "artifact_identity": {
            "artifact_id": 101,
            "artifact_digest_sha256": "2" * 64,
            "artifact_name": "n3w-t1-broker-2.1.4-arm64",
        },
        "expected_predecessor_image_ref": "local/n3w-mosquitto:2.1.2-3184566d",
        "rollback_compatible": True,
        "compatibility_evidence": {
            "schema": "gh.n3w-t1-core-updater-compatibility/1",
            "mutation_profile": "IMAGE_ONLY_V1",
            "peer_contracts_compatible": True,
            "persistent_schema_compatible": True,
            "review_evidence_sha256": "3" * 64,
        },
        "a1_classification_sha256": A1_CLASSIFICATION_SHA256,
    }


def _new_tx() -> dict:
    return new_broker_transaction(
        predecessor_image="local/n3w-mosquitto:2.1.2-3184566d",
        predecessor_image_id="sha256:" + "a" * 64,
        predecessor_runtime_contract_sha256="b" * 64,
        predecessor_network_mode="default",
        pre_peer_runtime={"manager": {}, "homeassistant": {}},
        pre_docker_volumes=["vol_a"],
        target_document=_sample_target_doc(),
        baseline_sha256="c" * 64,
    )


def test_four_ledgers_share_one_lock_and_reject_duplicate_claims(tmp_path: Path) -> None:
    state_root = tmp_path / "state"
    broker = BrokerStateStore(state_root)
    stores = [broker, StateStore(state_root), V2StateStore(state_root), HaUsbStateStore(state_root)]
    ready = Barrier(len(stores))
    attempted = [Event() for _ in stores]

    def claim(index):
        store = stores[index]
        ready.wait(timeout=10)
        try:
            with store.lock():
                attempted[index].set()
                assert all(event.wait(timeout=10) for event in attempted)
                store.prepare_new()
                return True
        except (UpdaterV2Error, UpdaterError) as error:
            assert str(error) == "upgrade_transaction_busy"
            attempted[index].set()
            return False

    with ThreadPoolExecutor(max_workers=len(stores)) as executor:
        assert sum(executor.map(claim, range(len(stores)))) == 1

    with broker.lock():
        broker.prepare_new()
        broker.write(_new_tx())
    before = broker.path.read_bytes()
    for store in stores:
        with store.lock(), pytest.raises((UpdaterError, UpdaterV2Error), match="transaction_active"):
            store.prepare_new()
    assert broker.path.read_bytes() == before
    assert list(state_root.iterdir()) == [broker.path]


@pytest.mark.parametrize("defect,reason", [
    ("duplicate_field", "transaction_invalid"),
    ("unknown_schema", "transaction_schema_invalid"),
    ("unexpected_phase", "transaction_status_phase_invalid"),
    ("terminal_recovery", "terminal_transaction_recovery_required"),
    ("dangling_symlink", "transaction_invalid"),
    ("two_active", "multiple_active_transactions"),
])
def test_shared_claim_fails_closed_for_all_stores(tmp_path: Path, defect: str, reason: str) -> None:
    state_root = tmp_path / "state"
    state_root.mkdir(mode=0o700)
    legacy = StateStore(state_root)
    v2 = V2StateStore(state_root)
    broker = BrokerStateStore(state_root)
    document = {"schema": TX_SCHEMA, "status": "COMMITTED", "phase": "COMMITTED"}

    if defect == "dangling_symlink":
        legacy.path.symlink_to(state_root / "missing")
    elif defect == "duplicate_field":
        legacy.path.write_text(json.dumps(document)[:-1] + ',"status":"APPLYING"}', encoding="utf-8")
        legacy.path.chmod(0o600)
    else:
        if defect == "unknown_schema":
            document["schema"] = "unknown"
        elif defect == "unexpected_phase":
            document["phase"] = "AUTHORIZED"
        elif defect == "terminal_recovery":
            document["recovery_required"] = True
        elif defect == "two_active":
            document.update(status="APPLYING", phase="AUTHORIZED")
            broker.write(_new_tx())
        legacy.path.write_text(json.dumps(document), encoding="utf-8")
        legacy.path.chmod(0o600)

    original = {
        path.name: path.readlink() if path.is_symlink() else path.read_bytes()
        for path in state_root.iterdir()
    }
    for store in (legacy, v2, broker, HaUsbStateStore(state_root)):
        with pytest.raises((UpdaterError, UpdaterV2Error), match=reason), store.lock():
            pytest.fail("a damaged transaction directory admitted a mutation")
    assert {
        path.name: path.readlink() if path.is_symlink() else path.read_bytes()
        for path in state_root.iterdir()
    } == original


def test_broker_state_store_transitions_secret_guard_and_mutual_exclusion(tmp_path: Path) -> None:
    state_root = tmp_path / "state"
    broker_store = BrokerStateStore(state_root)
    v2_store = V2StateStore(state_root)

    tx = _new_tx()
    record_capacity_event(
        tx,
        operation="target_image_load",
        required_bytes=required_bytes_for_target_load(20_000_000),
        available_bytes_before=2_000_000_000,
        capacity_pass=True,
        actual_written_bytes=20_000_000,
        available_bytes_after=1_980_000_000,
    )
    with broker_store.lock():
        broker_store.prepare_new()
        broker_store.write(tx)

    # Active Broker tx blocks V2StateStore.prepare_new()
    with v2_store.lock():
        with pytest.raises(UpdaterV2Error, match="broker_transaction_active"):
            v2_store.prepare_new()

    # Forbidden secret keys fail closed
    bad_tx = dict(tx, leaked_password="oops")
    with pytest.raises(UpdaterV2Error, match="broker_tx_forbidden_key"):
        validate_broker_transaction(bad_tx)

    # Illegal transition B1 -> B8 fails closed
    illegal = dict(tx, phase=B8)
    with pytest.raises(UpdaterV2Error, match="broker_tx_transition_invalid"):
        broker_store.write(illegal)

    # Valid path to terminal B10A_COMMITTED unlocks archival & next tx
    for phase in (B2, B3, B4, B5, B6, B7, B8):
        tx["phase"] = phase
        broker_store.write(tx)
    tx["phase"] = B10A
    tx["status"] = "COMMITTED"
    tx["recovery_required"] = False
    broker_store.write(tx)

    # Terminal tx cannot transition further
    tx_replay = dict(tx, phase=B9, status="RECOVERING", recovery_required=True)
    with pytest.raises(UpdaterV2Error, match="broker_tx_transition_invalid"):
        broker_store.write(tx_replay)

    # New tx archives previous terminal broker tx into history/
    with broker_store.lock():
        broker_store.prepare_new()
        assert list((state_root / "history").glob("*-broker-*.json"))


def test_broker_backup_and_idempotent_atomic_restore_eliminates_canary(tmp_path: Path) -> None:
    data_dir = _make_broker_data_dir(tmp_path)
    backup_dir = tmp_path / "backups" / ("d" * 64)
    backup_dir.parent.mkdir(mode=0o700)

    measured = measure_broker_data(data_dir, expected_owner=None)
    assert measured["dynsec_summary"]["client_count"] == 2
    assert "FAKE_PBKDF2_HASH" not in json.dumps(measured)

    # Dynamic capacity gate fails closed when available_bytes < required
    with pytest.raises(UpdaterV2Error, match="broker_internal_backup_space_insufficient"):
        create_broker_backup(
            data_dir,
            backup_dir,
            expected_owner=None,
            available_bytes=required_bytes_for_backup(measured["total_bytes"]) - 1,
        )
    assert not backup_dir.exists()

    # Normal backup succeeds and verifies cleanly
    meta = create_broker_backup(data_dir, backup_dir, expected_owner=None)
    assert meta["file_count"] == 2
    assert meta["capacity_event"]["capacity_pass"] is True
    verified = verify_broker_backup(backup_dir)
    assert verified["dynsec_summary"] == measured["dynsec_summary"]

    # Simulate target Broker mutating /var/lib/n3wfc4-broker with canary + modified dynsec
    canary = data_dir / "target-era-canary.txt"
    canary.write_text("target-wrote-this", encoding="utf-8")
    (data_dir / DYNSEC_FILENAME).write_text(
        json.dumps(_sample_dynsec(extra_client="corrupted_target_client")),
        encoding="utf-8",
    )
    orig_inode = data_dir.stat().st_ino

    steps: list[dict] = []
    restore_result = restore_broker_backup(
        backup_dir,
        data_dir,
        tx_id="d" * 64,
        expected_owner=None,
        on_step=lambda state: steps.append(dict(state)),
    )
    assert [s["step"] for s in steps] == ["STAGING", "PUBLISHED", "CLEANED"]
    assert restore_result["step"] == "CLEANED"
    assert restore_result["published_inode"] != orig_inode
    assert data_dir.stat().st_ino == restore_result["published_inode"]
    assert not canary.exists()
    restored_summary = parse_dynsec_summary(data_dir / DYNSEC_FILENAME)
    assert restored_summary == measured["dynsec_summary"]

    # Simulate secondary SIGKILL after PUBLISHED: resume MUST NOT overwrite live dir a second time
    post_publish_marker = data_dir / "post-publish-marker.txt"
    post_publish_marker.write_text("must-survive-idempotent-resume", encoding="utf-8")
    published_snapshot = steps[1]
    assert published_snapshot["step"] == "PUBLISHED"
    resumed = restore_broker_backup(
        backup_dir,
        data_dir,
        tx_id="d" * 64,
        expected_owner=None,
        existing_restore_state=published_snapshot,
    )
    assert resumed["duplicate_overwrite_skipped"] is True
    assert data_dir.stat().st_ino == published_snapshot["published_inode"]
    assert post_publish_marker.exists()


def test_broker_backup_verify_detects_single_byte_tampering(tmp_path: Path) -> None:
    data_dir = _make_broker_data_dir(tmp_path)
    backup_dir = tmp_path / "backups" / ("e" * 64)
    backup_dir.parent.mkdir(mode=0o700)
    create_broker_backup(data_dir, backup_dir, expected_owner=None)

    db_backup = backup_dir / "mosquitto.db"
    raw = bytearray(db_backup.read_bytes())
    raw[0] ^= 0xFF
    db_backup.write_bytes(bytes(raw))

    with pytest.raises(UpdaterV2Error, match="broker_backup_file_sha256_mismatch"):
        verify_broker_backup(backup_dir)


def test_v2_classify_handles_broker_and_services_stopped() -> None:
    updater = MultiComponentCoreUpdater(host=None, store=None)  # type: ignore[arg-type]
    tx = {
        "component": "broker",
        "predecessor_image": "local/n3w-mosquitto:2.1.2-3184566d",
        "predecessor_binding_mode": "dynamic",
        "target": {"target_image_ref": "local/n3w-mosquitto:2.1.4-abcdef01"},
    }
    observed_pred = {
        "application_state": "broker_and_services_stopped",
        "health_state": "NOT_RUNNING",
        "image_bindings": {"broker": "local/n3w-mosquitto:2.1.2-3184566d"},
        "image_binding_modes": {"broker": "dynamic"},
    }
    assert updater._classify_transaction_state(tx, observed_pred) == (
        "APPLICATION_STOPPED_PREDECESSOR",
        "NOT_RUNNING",
    )

    observed_target = {
        "application_state": "broker_and_services_stopped",
        "health_state": "NOT_RUNNING",
        "image_bindings": {"broker": "local/n3w-mosquitto:2.1.4-abcdef01"},
        "image_binding_modes": {"broker": "dynamic"},
    }
    assert updater._classify_transaction_state(tx, observed_target) == (
        "APPLICATION_STOPPED_TARGET",
        "NOT_RUNNING",
    )


def test_ha_usb_prepare_and_deploy_require_idle_reject_active_broker_tx(tmp_path: Path) -> None:
    from n3w_t1_core_updater_common import UpdaterError
    import n3w_t1_core_updater_ha_recovery_deploy as deploy
    from n3w_t1_core_updater_ha_usb_state import HaUsbStateStore

    bstore = BrokerStateStore(tmp_path)
    tx = _new_tx()
    with bstore.lock():
        bstore.prepare_new()
        bstore.write(tx)
        tx["phase"] = B2
        bstore.write(tx)
        tx["phase"] = B3
        bstore.write(tx)

    # While Broker is in B3 waiting for install, HA prepare and deploy _require_idle MUST fail closed
    ha_store = HaUsbStateStore(tmp_path)
    with pytest.raises(UpdaterV2Error, match="broker_transaction_active"):
        ha_store.prepare_new()

    v2_store = V2StateStore(tmp_path)
    with pytest.raises(UpdaterError, match="ha_recovery_install_transaction_active"):
        deploy._require_idle(v2_store)

    # Once Broker transaction reaches terminal ROLLED_BACK, both allow proceeding
    tx["phase"] = B10B
    tx["status"] = "ROLLED_BACK"
    with bstore.lock():
        bstore.write(tx)
    ha_store.prepare_new()
    deploy._require_idle(v2_store)


def test_restore_broker_backup_staging_crash_after_rename_exchange_claims_swap_idempotently(
    tmp_path: Path,
) -> None:
    data_dir = _make_broker_data_dir(tmp_path)
    backup_dir = tmp_path / "backups" / ("f" * 64)
    backup_dir.parent.mkdir(mode=0o700)
    create_broker_backup(data_dir, backup_dir, expected_owner=None)

    canary = data_dir / "pre-crash-canary.txt"
    canary.write_text("must-be-swapped-away", encoding="utf-8")
    orig_inode = data_dir.stat().st_ino

    staging_recorded: list[dict] = []

    def _crash_before_published_write(state: dict) -> None:
        if state["step"] == "STAGING":
            staging_recorded.append(dict(state))
        elif state["step"] == "PUBLISHED":
            # RENAME_EXCHANGE already happened, simulate SIGKILL before PUBLISHED is persisted!
            raise RuntimeError("simulated_crash_before_published_persist")

    with pytest.raises(RuntimeError, match="simulated_crash_before_published_persist"):
        restore_broker_backup(
            backup_dir,
            data_dir,
            tx_id="f" * 64,
            expected_owner=None,
            on_step=_crash_before_published_write,
        )

    assert len(staging_recorded) == 1
    staging_state = staging_recorded[0]
    swapped_inode = data_dir.stat().st_ino
    assert swapped_inode == staging_state["staged_inode"]
    assert swapped_inode != orig_inode
    assert not canary.exists()
    staged_dir = data_dir.parent / f".{data_dir.name}.restore.{'f' * 16}"
    assert staged_dir.is_dir()

    # Add post-exchange marker to prove resume does NOT overwrite or swap a second time
    post_swap_marker = data_dir / "post-swap-marker.txt"
    post_swap_marker.write_text("must-survive-staging-resume", encoding="utf-8")

    resume_steps: list[dict] = []
    resumed = restore_broker_backup(
        backup_dir,
        data_dir,
        tx_id="f" * 64,
        expected_owner=None,
        existing_restore_state=staging_state,
        on_step=lambda state: resume_steps.append(dict(state)),
    )
    assert [s["step"] for s in resume_steps] == ["PUBLISHED", "CLEANED"]
    assert resumed["step"] == "CLEANED"
    assert resumed["duplicate_overwrite_skipped"] is True
    assert resumed["live_inode"] == swapped_inode
    assert data_dir.stat().st_ino == swapped_inode
    assert post_swap_marker.exists()
    assert not staged_dir.exists()


def test_parse_dynsec_summary_captures_group_membership_priorities_and_anonymous_group(
    tmp_path: Path,
) -> None:
    def _write(doc: dict) -> dict:
        path = tmp_path / "dynamic-security.json"
        path.write_text(json.dumps(doc), encoding="utf-8")
        return parse_dynsec_summary(path)

    base_doc = {
        "clients": [
            {
                "username": "manager",
                "clientid": "cid-mgr",
                "password": "hashed-password-v1",
                "salt": "salt-v1",
                "textdescription": "desc-v1",
                "roles": [{"rolename": "mgr-role", "priority": 10}],
                "groups": [{"groupname": "ops", "priority": 5}],
            }
        ],
        "roles": [
            {
                "rolename": "mgr-role",
                "acls": [
                    {
                        "acltype": "publishClientSend",
                        "topic": "gh/#",
                        "allow": True,
                        "priority": 1,
                    }
                ],
            }
        ],
        "groups": [
            {
                "groupname": "ops",
                "roles": [{"rolename": "mgr-role", "priority": 2}],
                "clients": [{"username": "manager", "priority": 5}],
            }
        ],
        "defaultACLAccess": {"publishClientSend": False},
        "anonymousGroup": "unauthenticated",
    }
    base_sum = _write(base_doc)

    # Credential / description rotation does NOT change semantic_sha256
    cred_changed = json.loads(json.dumps(base_doc))
    cred_changed["clients"][0]["password"] = "hashed-password-v2"
    cred_changed["clients"][0]["salt"] = "salt-v2"
    cred_changed["clients"][0]["textdescription"] = "desc-v2"
    assert _write(cred_changed)["semantic_sha256"] == base_sum["semantic_sha256"]

    # Removing client group membership MUST change semantic_sha256
    no_client_group = json.loads(json.dumps(base_doc))
    no_client_group["clients"][0]["groups"] = []
    assert _write(no_client_group)["semantic_sha256"] != base_sum["semantic_sha256"]

    no_group_client = json.loads(json.dumps(base_doc))
    no_group_client["groups"][0]["clients"] = []
    assert _write(no_group_client)["semantic_sha256"] != base_sum["semantic_sha256"]

    # Changing role / ACL / group priority or anonymousGroup MUST change semantic_sha256
    role_prio = json.loads(json.dumps(base_doc))
    role_prio["clients"][0]["roles"][0]["priority"] = 99
    assert _write(role_prio)["semantic_sha256"] != base_sum["semantic_sha256"]

    acl_prio = json.loads(json.dumps(base_doc))
    acl_prio["roles"][0]["acls"][0]["priority"] = 99
    assert _write(acl_prio)["semantic_sha256"] != base_sum["semantic_sha256"]

    anon_changed = json.loads(json.dumps(base_doc))
    anon_changed["anonymousGroup"] = "other-anon"
    assert _write(anon_changed)["semantic_sha256"] != base_sum["semantic_sha256"]

