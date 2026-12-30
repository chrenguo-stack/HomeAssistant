from __future__ import annotations

import json
import os
import socket
import stat
import subprocess
import sys
import tempfile
from contextlib import contextmanager
from pathlib import Path
from types import SimpleNamespace

import pytest

import n3w_t1_core_updater_slot_entry as slot_entry
import n3w_t1_core_updater_product_entry as product_callbacks
from n3w_t1_core_updater_broker_state import B2R, B3, PREPARE_REJECTED, BrokerStateStore, new_broker_transaction
from n3w_t1_core_updater_common import TX_SCHEMA
from n3w_t1_core_updater_ha_ipc import (
    APPROVED_MANIFEST,
    APPROVED_MANIFEST_SCHEMA,
    RELEASE_PIN,
    RELEASE_PIN_SCHEMA,
    REQUEST_SCHEMA,
    RESPONSE_SCHEMA,
    HaUsbIpcDispatcher,
    HaUsbIpcExecutor,
    HostOtaAdmission,
    LocalApprovedHaRelease,
    UnixSocketHaOtaServer,
)
from n3w_t1_core_updater_ha_recovery import ImageRecoveryRecord
from n3w_t1_core_updater_ha_usb import (
    record_media_bound,
    record_pre_cutover_failure_terminal,
    record_target_ready,
    start_target_preparation,
)
from n3w_t1_core_updater_ha_usb_media import (
    FormatAuthorization,
    UsbCapacityReport,
)
from n3w_t1_core_updater_ha_usb_state import (
    U1,
    U5,
    HaUsbStateStore,
)
from n3w_t1_core_updater_host import LocalHost
from n3w_t1_core_updater_product_status import (
    PRODUCT_STATUS_HISTORY_REQUEST_SCHEMA,
    PRODUCT_STATUS_HISTORY_SCHEMA,
    PRODUCT_STATUS_LATEST_SCHEMA,
    PRODUCT_STATUS_MEDIA_REQUEST_SCHEMA,
    PRODUCT_STATUS_MEDIA_SCHEMA,
    PRODUCT_STATUS_MOUNT_REQUEST_SCHEMA,
    PRODUCT_STATUS_MOUNT_SCHEMA,
    PRODUCT_STATUS_REQUEST_SCHEMA,
    PRODUCT_STATUS_SCHEMA,
    read_product_status,
)
from n3w_t1_core_updater_state import StateStore
from n3w_t1_core_updater_v2_common import TX_SCHEMA_V2, UpdaterV2Error, canonical, sha256_bytes
from n3w_t1_core_updater_v2_state import V2StateStore

RELEASE = "homeassistant-2026.10.4"
ARCHIVE_SHA = "a" * 64


class Resolver:
    def __init__(self) -> None:
        self.calls: list[str] = []

    def resolve_homeassistant_release(self, release_identity: str) -> HostOtaAdmission:
        self.calls.append(release_identity)
        return HostOtaAdmission(
            release_identity=RELEASE,
            current_image_ref="local/n3w-homeassistant:2026.10.0-0c73235a",
            current_image_identity={"digest": "old"},
            target_manifest_identity={
                "release_identity": RELEASE,
                "manifest_sha256": "b" * 64,
            },
            target_image_ref="local/n3w-homeassistant:2026.10.4-5881590f",
            target_archive_sha256=ARCHIVE_SHA,
            target_archive_size=835309535,
        )


def _executor(tmp_path: Path) -> tuple[HaUsbIpcExecutor, Resolver, HaUsbStateStore]:
    root = tmp_path / "state"
    root.mkdir(mode=0o700)
    resolver = Resolver()
    store = HaUsbStateStore(root)
    return (
        HaUsbIpcExecutor(store=store, admission_resolver=resolver),
        resolver,
        store,
    )


def test_prepare_creates_only_u1_transaction(tmp_path: Path, monkeypatch) -> None:
    # Exercise the frozen engine behind the first-release write policy.
    monkeypatch.setattr("n3w_t1_core_updater_ha_ipc.require_ha_writes", lambda: None)
    executor, resolver, store = _executor(tmp_path)
    resolve = resolver.resolve_homeassistant_release

    def resolve_while_locked(release_identity: str) -> HostOtaAdmission:
        with pytest.raises(UpdaterV2Error, match="upgrade_transaction_busy"):
            with store.lock():
                pytest.fail("candidate resolution must share the publication lock")
        return resolve(release_identity)

    monkeypatch.setattr(resolver, "resolve_homeassistant_release", resolve_while_locked)
    status = executor.submit("PREPARE", RELEASE)

    document = store.read()
    assert document is not None
    assert document["phase"] == U1
    assert document["authorization_claimed"] is False
    assert status["phase"] == "PREPARE_REQUESTED"
    assert resolver.calls == [RELEASE]
    with pytest.raises(UpdaterV2Error, match="ha_usb_transaction_active"):
        executor.submit("PREPARE", RELEASE)
    assert store.read() == document


def _bound_ha(executor, store):
    executor.submit("PREPARE", RELEASE)
    current = store.read()
    assert current is not None

    authorization = FormatAuthorization(
        public_fingerprint="c" * 64,
        confirmation_verified=True,
        filesystem="ext4",
        label="N3W-UPDATE",
    )
    capacity = UsbCapacityReport(
        measured_usable_bytes=16 * 1024 * 1024 * 1024,
        required_bytes=15 * 1024 * 1024 * 1024,
        measured_floor_bytes=14 * 1024 * 1024 * 1024,
        measured_floor_pass=True,
        transaction_formula_pass=True,
        capacity_pass=True,
    )
    return record_media_bound(
        current,
        format_authorization=authorization,
        filesystem_uuid="12345678-1234-1234-1234-123456789abc",
        measured_usable_bytes=capacity.measured_usable_bytes,
        capacity_report=capacity,
    )


def _ready_ha(executor, store):
    return record_target_ready(
        start_target_preparation(_bound_ha(executor, store)),
        target=ImageRecoveryRecord(
            kind="target",
            image_ref="local/n3w-homeassistant:2026.10.4-5881590f",
            archive_sha256=ARCHIVE_SHA,
            archive_size_bytes=835309535,
            portable_identity_sha256="d" * 64,
            platform="linux/arm64",
            verified=True,
            fsynced=True,
        ),
    )


def test_install_requires_exact_existing_u4_admission(tmp_path: Path, monkeypatch) -> None:
    # Exercise the frozen engine behind the first-release write policy.
    monkeypatch.setattr("n3w_t1_core_updater_ha_ipc.require_ha_writes", lambda: None)
    executor, _, store = _executor(tmp_path)
    store.write(_ready_ha(executor, store))

    status = executor.submit("INSTALL", RELEASE)
    installed = store.read()
    assert installed is not None
    assert installed["phase"] == U5
    assert status["phase"] == "INSTALL_REQUESTED_REVALIDATING"
    assert installed["authorization_claimed"] is False
    with pytest.raises(UpdaterV2Error, match="ha_usb_not_ready_to_install"):
        executor.submit("INSTALL", RELEASE)
    assert store.read() == installed


def _broker_record():
    return new_broker_transaction(
        predecessor_image="local/n3w-mosquitto:2.1.2-3184566d",
        predecessor_image_id="sha256:" + "a" * 64,
        predecessor_runtime_contract_sha256="b" * 64,
        predecessor_network_mode="default",
        pre_peer_runtime={"manager": {}, "homeassistant": {}},
        pre_docker_volumes=[],
        target_document={"target_image_ref": "local/n3w-mosquitto:2.1.4-abcdef01", "target_archive_sha256": "c" * 64},
        baseline_sha256="d" * 64,
    )


def test_product_status_shows_active_broker_and_independent_terminal_results(tmp_path, monkeypatch):
    # Exercise the frozen engine behind the first-release write policy.
    monkeypatch.setattr("n3w_t1_core_updater_ha_ipc.require_ha_writes", lambda: None)
    executor, resolver, ha = _executor(tmp_path)
    ha_ready = _ready_ha(executor, ha)
    ha.write(record_pre_cutover_failure_terminal({
        **ha_ready, "failure_code": "ha_usb_install_revalidation_failed",
    }))
    manager = V2StateStore(ha.root)
    manager.write({
        "schema": TX_SCHEMA_V2, "component": "manager", "phase": "COMMITTED", "status": "COMMITTED",
        "target": {"archive_path": "/private/not-public"},
    })
    broker = BrokerStateStore(ha.root)
    broker.write({**_broker_record(), "phase": B3})
    calls = []

    def list_running(argv, *, timeout):
        calls.append((argv, timeout))
        return SimpleNamespace(stdout=(
            b"manager\tTrue\tlocal/greenhouse-manager:fresh-oneoff\n"
            b"homeassistant\tFalse\tlocal/n3w-homeassistant:2026.10.0-0c73235a\n"
            b"broker\tFalse\tlocal/n3w-mosquitto:2.1.2-3184566d\n"
        ))

    monkeypatch.setattr(LocalHost, "_run", staticmethod(list_running))
    dispatcher = HaUsbIpcDispatcher(executor, product_handler=product_callbacks.handle_ipc)
    resolver.calls.clear()
    before = {p.name: p.read_bytes() for p in ha.root.iterdir()}
    with manager.lock():
        payload = dispatcher.handle(json.dumps({"schema": PRODUCT_STATUS_REQUEST_SCHEMA, "operation": "status"}).encode())
    projected = json.loads(payload)
    assert (projected["schema"], projected["transaction_state_available"], projected["active_component"]) == (
        PRODUCT_STATUS_SCHEMA, True, "broker",
    )
    assert projected["components"] == {
        "manager": {"transaction_status": "COMMITTED", "phase": "COMMITTED", "recovery_required": False,
                    "media_state": "NOT_APPLICABLE", "running": False, "running_image_tag": None},
        "homeassistant": {"transaction_status": "ROLLED_BACK", "phase": "U4_READY_TO_INSTALL", "recovery_required": False,
                          "media_state": "EJECT_NOT_VERIFIED", "running": True, "running_image_tag": "2026.10.0-0c73235a"},
        "broker": {"transaction_status": "ACTIVE", "phase": B3, "recovery_required": False,
                   "media_state": "NOT_APPLICABLE", "running": True, "running_image_tag": "2.1.2-3184566d"},
    }
    assert resolver.calls == []
    assert len(calls) == 1 and calls[0][0][:2] == ("docker", "ps") and calls[0][1] == 1
    assert {p.name: p.read_bytes() for p in ha.root.iterdir()} == before
    assert b"/private/" not in payload
    legacy_ha = json.loads(dispatcher.handle(json.dumps({"schema": REQUEST_SCHEMA, "operation": "status"}).encode()))
    assert legacy_ha["schema"] == RESPONSE_SCHEMA and legacy_ha["phase"] == "ROLLED_BACK"


def test_product_status_handles_legacy_manager_and_broker_prepare_rejection(tmp_path):
    root = tmp_path / "ledgers"
    manager = StateStore(root)
    manager.write({"schema": TX_SCHEMA, "phase": "ROLLBACK_AUTHORIZED", "status": "ROLLING_BACK"})
    broker = BrokerStateStore(root)
    broker.write({**_broker_record(), "phase": B2R, "status": PREPARE_REJECTED,
                  "failure_code": "broker_prepare_unavailable", "prepare_rejected_at_unix": 1})
    status = read_product_status(V2StateStore(root), lambda: {"manager": [], "broker": ["unexpected:tag", "duplicate"]})
    assert status["active_component"] == "manager"
    assert status["components"]["manager"]["recovery_required"] is True
    assert status["components"]["homeassistant"]["transaction_status"] == "IDLE"
    assert status["components"]["broker"]["transaction_status"] == PREPARE_REJECTED
    assert status["components"]["broker"]["running"] is None


@pytest.mark.parametrize(("failure_code", "media_state"), [
    (None, "BINDING_RECORDED"),
    ("ha_usb_target_space_insufficient", "CAPACITY_BLOCKED"),
])
def test_product_status_uses_ha_media_evidence_in_ledger(tmp_path, failure_code, media_state, monkeypatch):
    # Exercise the frozen engine behind the first-release write policy.
    monkeypatch.setattr("n3w_t1_core_updater_ha_ipc.require_ha_writes", lambda: None)
    executor, _, store = _executor(tmp_path)
    tx = start_target_preparation(_bound_ha(executor, store))
    store.write({**tx, "failure_code": failure_code})
    status = read_product_status(V2StateStore(store.root), lambda: {}, include_updater=False)
    assert status["active_component"] == "homeassistant"
    assert status["components"]["homeassistant"]["media_state"] == media_state
    assert status["components"]["homeassistant"]["running"] is None


def test_product_status_keeps_historical_generic_v2_component_identity(tmp_path):
    store = V2StateStore(tmp_path / "state")
    store.write({
        "schema": TX_SCHEMA_V2, "component": "homeassistant",
        "phase": "ROLLBACK_AUTHORIZED", "status": "ROLLING_BACK",
    })
    status = read_product_status(store, lambda: {}, include_updater=False)
    assert status["active_component"] == "homeassistant"
    assert status["components"]["manager"]["transaction_status"] == "IDLE"
    assert status["components"]["homeassistant"]["recovery_required"] is True
    assert status["components"]["homeassistant"]["media_state"] == "UNKNOWN"


def test_product_status_reads_archived_outcomes_without_promoting_them(tmp_path, monkeypatch):
    # Exercise the frozen engine behind the first-release write policy.
    monkeypatch.setattr("n3w_t1_core_updater_ha_ipc.require_ha_writes", lambda: None)
    executor, resolver, ha = _executor(tmp_path)
    old = StateStore(ha.root)
    manager = V2StateStore(ha.root)
    broker = BrokerStateStore(ha.root)
    monkeypatch.setattr("time.time", lambda: 1_800_000_001)
    old.write({"schema": TX_SCHEMA, "phase": "ROLLBACK_COMPLETE", "status": "ROLLED_BACK"})
    old.prepare_new()

    ready = _ready_ha(executor, ha)
    ha.write(record_pre_cutover_failure_terminal({**ready, "failure_code": "ha_usb_install_revalidation_failed"}))
    ha.prepare_new()
    blocked = {**start_target_preparation(_bound_ha(executor, ha)),
               "failure_code": "ha_usb_target_space_insufficient"}
    ha.path.unlink()

    monkeypatch.setattr("time.time", lambda: 1_800_000_002)
    old.write({"schema": TX_SCHEMA, "phase": "RECOVERY_ROLLBACK_COMPLETE", "status": "ROLLED_BACK"})
    manager.prepare_new()
    manager.write({
        "schema": TX_SCHEMA_V2, "component": "manager", "phase": "COMMITTED", "status": "COMMITTED",
        "target": {"archive_path": "/private/test-only"},
    })
    monkeypatch.setattr("time.time", lambda: 1_800_000_003)
    manager.prepare_new()
    rejected = {**_broker_record(), "phase": B2R, "status": PREPARE_REJECTED,
                "failure_code": "broker_prepare_unavailable", "prepare_rejected_at_unix": 1}
    broker.write(rejected)
    broker.prepare_new()
    broker.write(rejected)
    broker.prepare_new()  # Same-second collision uses the Broker suffix.
    broker.write({**_broker_record(), "phase": B3})

    # HA can archive an ACTIVE capacity-blocked preparation during replacement.
    name = "1800000004-homeassistant-usb-" + sha256_bytes(canonical(blocked))[:16] + ".json"
    archive = manager.history / name
    archive.write_bytes(canonical(blocked))
    archive.chmod(0o600)

    monkeypatch.setattr(LocalHost, "running_component_images", lambda self: {"manager": []})
    before = {path.relative_to(ha.root): path.read_bytes() for path in ha.root.rglob("*.json")}
    resolver.calls.clear()
    with manager.lock():
        payload = HaUsbIpcDispatcher(executor, product_handler=product_callbacks.handle_ipc).handle(json.dumps({
            "schema": PRODUCT_STATUS_HISTORY_REQUEST_SCHEMA, "operation": "status",
        }).encode("utf-8"))
    status = json.loads(payload)
    assert status["schema"] == PRODUCT_STATUS_HISTORY_SCHEMA and status["active_component"] == "broker"
    manager_state, ha_state, broker_state = (status["components"][key]
                                           for key in ("manager", "homeassistant", "broker"))
    assert manager_state["transaction_status"] == ha_state["transaction_status"] == "IDLE"
    assert manager_state["running"] is False and ha_state["media_state"] == "NOT_REQUESTED"
    assert broker_state["transaction_status"] == "ACTIVE"
    assert manager_state["archived_terminal"] == {"transaction_status": "COMMITTED", "phase": "COMMITTED"}
    assert ha_state["archived_terminal"] == {"transaction_status": "ROLLED_BACK", "phase": "U4_READY_TO_INSTALL"}
    assert broker_state["archived_terminal"] == {"transaction_status": PREPARE_REJECTED, "phase": B2R}
    assert all(state["archive_state_available"] for state in status["components"].values())
    assert b"/private/" not in payload and b"12345678-1234" not in payload
    assert {path.relative_to(ha.root): path.read_bytes() for path in ha.root.rglob("*.json")} == before
    assert resolver.calls == []


@pytest.mark.parametrize("fault", ["corrupt", "ambiguous", "symlink", "changed"])
def test_product_status_marks_uncertain_history_without_hiding_active_state(tmp_path, monkeypatch, fault):
    store = V2StateStore(tmp_path / "state")
    legacy = StateStore(store.root)
    committed = {"schema": TX_SCHEMA, "phase": "COMMITTED", "status": "COMMITTED"}
    legacy.write(committed)
    monkeypatch.setattr("time.time", lambda: 1_800_000_001)
    legacy.prepare_new()
    previous = next(store.history.iterdir())
    other = {"schema": TX_SCHEMA, "phase": "ROLLBACK_COMPLETE", "status": "ROLLED_BACK"}
    legacy.write(other)
    legacy.prepare_new()
    if fault == "symlink":
        previous.unlink()
        previous.symlink_to(legacy.path)
    elif fault == "corrupt":
        previous.write_text("{}", encoding="utf-8")
    elif fault == "changed":
        read = store._terminal_history

        def read_then_change(directory):
            result = read(directory)
            previous.rename(previous.with_suffix(".tmp"))
            return result

        monkeypatch.setattr(store, "_terminal_history", read_then_change)
    legacy.write({"schema": TX_SCHEMA, "phase": "ROLLBACK_AUTHORIZED", "status": "ROLLING_BACK"})
    status = read_product_status(store, lambda: {}, include_history=True)
    manager = status["components"]["manager"]
    assert status["transaction_state_available"] is True and status["active_component"] == "manager"
    assert manager["transaction_status"] == "ROLLING_BACK"
    assert manager["archive_state_available"] is False and manager["archived_terminal"] is None
    assert status["components"]["broker"]["archive_state_available"] == (fault != "changed")


@pytest.mark.parametrize("fault", ["corrupt", "concurrent_change"])
def test_product_status_does_not_infer_terminals_from_unstable_ledgers(tmp_path, fault):
    store = V2StateStore(tmp_path / "state")
    record = {"schema": TX_SCHEMA_V2, "component": "manager", "phase": "COMMITTED", "status": "COMMITTED"}
    store.write(record)
    if fault == "corrupt":
        store.path.write_text('{"malformed":', encoding="utf-8")

    def read_runtime():
        if fault == "concurrent_change":
            store.write({**record, "phase": "AUTHORIZED", "status": "APPLYING"})
        return {"broker": ["unexpected:tag"]}

    status = read_product_status(store, read_runtime, include_updater=False)
    assert status["transaction_state_available"] is False
    assert status["active_component"] is None
    assert all(component["transaction_status"] == "UNKNOWN" for component in status["components"].values())
    assert status["components"]["broker"]["running"] is True
    assert status["components"]["broker"]["running_image_tag"] is None


@pytest.mark.parametrize(
    ("fault", "presence"),
    [
        ("none", "OBSERVED"),
        ("mismatch", "NOT_OBSERVED"),
        ("duplicate", "UNKNOWN"),
        ("cache_uninitialized", "UNKNOWN"),
        ("timeout", "UNKNOWN"),
        ("protected", "UNKNOWN"),
        ("replaced", "UNKNOWN"),
    ],
)
def test_product_media_presence_uses_cached_inventory_only(tmp_path, monkeypatch, fault, presence):
    # Exercise the frozen engine behind the first-release write policy.
    monkeypatch.setattr("n3w_t1_core_updater_ha_ipc.require_ha_writes", lambda: None)
    import n3w_t1_core_updater_ha_mounted_media as media

    executor, resolver, store = _executor(tmp_path)
    ready = _ready_ha(executor, store)
    terminal = record_pre_cutover_failure_terminal({**ready, "failure_code": "ha_usb_install_revalidation_failed"})
    store.write(terminal)
    before = store.path.read_bytes()
    uuid = terminal["usb_filesystem_uuid"]
    disk_name = "/dev/fixture"
    partition_name = "/dev/fixture1"
    disk = {"name": disk_name, "type": "disk", "tran": "usb", "maj:min": "8:0",
            "children": [{"name": partition_name, "type": "part", "tran": None, "maj:min": "8:1"}]}
    if fault == "duplicate":
        disk["children"].append({"name": "/dev/fixture2", "type": "part", "tran": None, "maj:min": "8:2"})
    commands = []

    def query(argv, *, capture_output, check, timeout):
        commands.append(argv)
        assert capture_output and check and 0 < timeout <= 0.25
        if argv[0] == "lsblk":
            assert argv == ("lsblk", "--json", "--paths", "--output", "NAME,TYPE,TRAN,MAJ:MIN")
            return SimpleNamespace(stdout=json.dumps({"blockdevices": [disk]}).encode())
        assert argv[:3] == ("udevadm", "info", "--query=property")
        minor = argv[3].removeprefix("--path=/sys/dev/block/8:")
        assert minor in ("0", "1", "2")
        if fault == "timeout":
            raise subprocess.TimeoutExpired(argv, timeout)
        name = disk_name if minor == "0" else f"{disk_name}{minor}"
        rows = [f"MAJOR=8\nMINOR={minor}\nDEVNAME={name}", "DEVTYPE=disk" if minor == "0" else "DEVTYPE=partition"]
        if fault != "cache_uninitialized":
            rows.append("USEC_INITIALIZED=201592")
        if minor != "0" and fault != "mismatch":
            rows.extend([f"ID_FS_UUID={uuid}", "ID_FS_TYPE=ext4"])
        return SimpleNamespace(stdout="\n".join(rows).encode())

    original_stat = os.stat

    def stat_fixture(path, *args, **kwargs):
        if path == partition_name:
            assert kwargs == {"follow_symlinks": False}
            return SimpleNamespace(st_mode=stat.S_IFBLK, st_rdev=os.makedev(8, 2 if fault == "replaced" else 1))
        return original_stat(path, *args, **kwargs)

    monkeypatch.setattr(media.subprocess, "run", query)
    monkeypatch.setattr(media.os, "stat", stat_fixture)
    monkeypatch.setattr(media, "_protected_devices", lambda root: {"8:0"} if fault == "protected" else {"253:1"})
    monkeypatch.setattr(LocalHost, "running_component_images", lambda self: {"homeassistant": []})
    resolver.calls.clear()
    dispatcher = HaUsbIpcDispatcher(executor, product_handler=product_callbacks.handle_ipc)
    for schema in (PRODUCT_STATUS_REQUEST_SCHEMA, PRODUCT_STATUS_HISTORY_REQUEST_SCHEMA):
        old = json.loads(dispatcher.handle(json.dumps({"schema": schema, "operation": "status"}).encode()))
        assert "bound_media_presence" not in old["components"]["homeassistant"]
    assert commands == []

    with store.lock():
        payload = dispatcher.handle(json.dumps({"schema": PRODUCT_STATUS_MEDIA_REQUEST_SCHEMA, "operation": "status"}).encode())
    report = json.loads(payload)
    assert report["schema"] == PRODUCT_STATUS_MEDIA_SCHEMA
    assert report["transaction_state_available"] is True
    assert report["components"]["homeassistant"]["transaction_status"] == "ROLLED_BACK"
    assert report["components"]["homeassistant"]["bound_media_presence"] == presence
    assert report["components"]["homeassistant"]["media_state"] == "EJECT_NOT_VERIFIED"
    assert report["components"]["homeassistant"]["running"] is False
    assert report["components"]["broker"]["bound_media_presence"] == "NOT_APPLICABLE"
    assert report["components"]["manager"]["bound_media_presence"] == "NOT_APPLICABLE"
    assert uuid.encode() not in payload and b"/dev/" not in payload and b"ID_FS_UUID" not in payload
    assert store.path.read_bytes() == before
    assert resolver.calls == []


def test_product_discards_media_observation_if_binding_snapshot_changes(tmp_path, monkeypatch):
    # Exercise the frozen engine behind the first-release write policy.
    monkeypatch.setattr("n3w_t1_core_updater_ha_ipc.require_ha_writes", lambda: None)
    executor, _, store = _executor(tmp_path)
    bound = _bound_ha(executor, store)
    store.write(bound)

    def observe(uuid, state_root):
        assert uuid == bound["usb_filesystem_uuid"] and state_root == store.root
        store.write(start_target_preparation(bound))
        return "OBSERVED"

    report = read_product_status(V2StateStore(store.root), lambda: {}, observe_bound_media=observe)
    assert report["transaction_state_available"] is False
    assert report["components"]["homeassistant"]["bound_media_presence"] == "UNKNOWN"


@pytest.mark.parametrize(
    ("fixture", "expected"),
    [
        ("sibling_mounted", "MOUNT_SEEN"), ("unrelated", "NO_MOUNT_SEEN"),
        ("missing_table", "UNKNOWN"), ("malformed", "UNKNOWN"),
        ("namespace_changed", "UNKNOWN"), ("deadline", "UNKNOWN"),
    ],
)
def test_product_status_samples_other_mount_namespaces_without_eject_claim(tmp_path, monkeypatch, fixture, expected):
    # Exercise the frozen engine behind the first-release write policy.
    monkeypatch.setattr("n3w_t1_core_updater_ha_ipc.require_ha_writes", lambda: None)
    import n3w_t1_core_updater_ha_mounted_media as media

    executor, resolver, store = _executor(tmp_path)
    ready = _ready_ha(executor, store)
    terminal = record_pre_cutover_failure_terminal({**ready, "failure_code": "ha_usb_install_revalidation_failed"})
    store.write(terminal)
    before = store.path.read_bytes()
    proc = tmp_path / "proc"
    for pid in ("11", "22"):
        namespace = proc / pid / "ns" / "mnt"
        namespace.parent.mkdir(parents=True)
        namespace.touch()
        source = "8:2" if fixture in ("sibling_mounted", "namespace_changed") and pid == "22" else "9:0"
        mountinfo = proc / pid / "mountinfo"
        mountinfo.write_text(f"21 19 {source} / /fixture-secret rw - ext4 /dev/fixture rw\n", encoding="utf-8")
    other_mountinfo = proc / "22" / "mountinfo"
    if fixture == "missing_table":
        other_mountinfo.unlink()
    elif fixture == "malformed":
        other_mountinfo.write_text("21 19 8:2 / /fixture-secret rw invalid\n", encoding="utf-8")
    elif fixture == "namespace_changed":
        original_open = Path.open

        def open_after_namespace_change(path, *args, **kwargs):
            if path == other_mountinfo:
                namespace = proc / "22" / "ns" / "mnt"
                namespace.replace(namespace.with_name("old"))
                namespace.touch()
            return original_open(path, *args, **kwargs)

        monkeypatch.setattr(Path, "open", open_after_namespace_change)
    elif fixture == "deadline":
        moments = iter((0.0, 1.0))
        monkeypatch.setattr(media.time, "monotonic", lambda: next(moments, 1.0))

    target = {"maj:min": "8:1"}
    disk = {"maj:min": "8:0"}
    sibling = {"maj:min": "8:2"}
    unrelated = {"maj:min": "9:0"}

    def cached(uuid, root):
        assert uuid == terminal["usb_filesystem_uuid"] and root == store.root
        return target, [(row, True, "8:0") for row in (disk, target, sibling)] + [(unrelated, False, "9:0")]

    visible = media._visible_disk_mounts
    monkeypatch.setattr(media, "_visible_disk_mounts", lambda nodes: visible(nodes, proc=proc))
    monkeypatch.setattr(media, "_cached_bound_usb_inventory", cached)
    monkeypatch.setattr(LocalHost, "running_component_images", lambda self: {})
    resolver.calls.clear()
    with store.lock():
        payload = HaUsbIpcDispatcher(executor, product_handler=product_callbacks.handle_ipc).handle(json.dumps({
            "schema": PRODUCT_STATUS_MOUNT_REQUEST_SCHEMA, "operation": "status",
        }).encode())
    report = json.loads(payload)
    assert report["schema"] == PRODUCT_STATUS_MOUNT_SCHEMA
    ha = report["components"]["homeassistant"]
    assert ha["bound_media_presence"] == "OBSERVED" and ha["bound_media_mounts"] == expected
    assert ha["media_state"] == "EJECT_NOT_VERIFIED"
    assert report["components"]["broker"]["bound_media_mounts"] == "NOT_APPLICABLE"
    assert b"/fixture-secret" not in payload and b"8:2" not in payload
    assert store.path.read_bytes() == before and resolver.calls == []


def test_recovery_cleanup_failure_preserves_persisted_terminal(tmp_path, monkeypatch, capsys):
    # Exercise the frozen engine behind the first-release write policy.
    monkeypatch.setattr("n3w_t1_core_updater_ha_ipc.require_ha_writes", lambda: None)
    import n3w_t1_core_updater_ha_recovery_startup as startup
    import n3w_t1_core_updater_ha_usb as recovery

    executor, _, store = _executor(tmp_path)
    ready = _ready_ha(executor, store)
    store.write(ready)
    terminal = record_pre_cutover_failure_terminal({**ready, "failure_code": "ha_usb_install_revalidation_failed"})
    attached = False
    cleanups = []
    runtime = startup.LocalHaPredecessorRuntime()

    def mounted(*_args, **_kwargs):
        if not attached:
            raise startup.HaRecoveryMediaRequired("synthetic media requires temporary attachment")
        return object()

    @contextmanager
    def temporary_mount(*_args):
        nonlocal attached
        attached = True
        try:
            yield
        finally:
            with pytest.raises(UpdaterV2Error, match="upgrade_transaction_busy"):
                with store.lock():
                    pytest.fail("cleanup must be inside the transaction lock")
            cleanups.append(store.read()["status"])
            raise startup.UpdaterError("ha_usb_recovery_unmount_failed")

    def rollback(active_store, _runtime, provider, _image_provider):
        provider(active_store.read())
        active_store.write(terminal)
        return True

    monkeypatch.setattr(startup, "HaUsbStateStore", lambda: store)
    monkeypatch.setattr(startup, "LocalHaPredecessorRuntime", lambda: runtime)
    monkeypatch.setattr(runtime, "mounted_recovery_provider", mounted)
    monkeypatch.setattr(runtime, "mount_original_for_recovery", temporary_mount)
    monkeypatch.setattr(runtime, "require_rollback_boot_guard", lambda: None)
    monkeypatch.setattr(recovery, "_resume_ha_data_rollback", rollback)
    monkeypatch.setattr(recovery, "ha_data_rollback_required", lambda tx: tx["status"] == "ACTIVE")

    assert startup.main(products=product_callbacks, pending_only=True) == 1
    warning = capsys.readouterr()
    assert json.loads(warning.out) == {"status": "RECOVERY_STARTUP_NEEDS_REVIEW"}
    assert json.loads(warning.err) == {"failure_reason": "ha_usb_recovery_unmount_failed"}
    assert store.read() == terminal and cleanups == ["ROLLED_BACK"]
    assert startup.main(products=product_callbacks, pending_only=True) == 0
    assert capsys.readouterr().out == ""
    assert store.read() == terminal and cleanups == ["ROLLED_BACK"]


@pytest.mark.parametrize(
    "request_schema", [
        PRODUCT_STATUS_REQUEST_SCHEMA, PRODUCT_STATUS_HISTORY_REQUEST_SCHEMA,
        PRODUCT_STATUS_MEDIA_REQUEST_SCHEMA, PRODUCT_STATUS_MOUNT_REQUEST_SCHEMA,
    ],
)
def test_product_status_ipc_cannot_submit_actions(tmp_path, request_schema):
    executor, resolver, store = _executor(tmp_path)
    reply = json.loads(HaUsbIpcDispatcher(executor, product_handler=product_callbacks.handle_ipc).handle(json.dumps({
        "schema": request_schema, "operation": "submit", "action": "INSTALL",
    }).encode()))
    assert reply["accepted"] is False
    assert resolver.calls == []
    assert list(store.root.iterdir()) == []


def test_product_status_cli_reads_without_creating_ledger(tmp_path, monkeypatch, capsys):
    import n3w_t1_core_updater_ha_recovery_startup as startup
    import n3w_t1_core_updater_v2_state as ledger_module

    store = V2StateStore(tmp_path / "missing")
    monkeypatch.setattr(ledger_module, "V2StateStore", lambda: store)
    monkeypatch.setattr(startup.os, "geteuid", lambda: 0)

    def missing_daemon():
        raise OSError("synthetic unavailable runtime")

    monkeypatch.setattr(startup, "LocalHost", lambda: SimpleNamespace(running_component_images=missing_daemon))
    assert slot_entry.recovery_cli(["--product-status"]) == 0
    status = json.loads(capsys.readouterr().out)
    assert status["schema"] == PRODUCT_STATUS_SCHEMA
    assert status["transaction_state_available"] is True
    assert status["active_component"] is None
    assert status["components"]["manager"]["running"] is None
    assert slot_entry.recovery_cli(["--product-status-with-history"]) == 0
    status = json.loads(capsys.readouterr().out)
    assert status["schema"] == PRODUCT_STATUS_HISTORY_SCHEMA
    assert status["components"]["manager"]["archive_state_available"] is True
    assert status["components"]["manager"]["archived_terminal"] is None
    monkeypatch.setattr(startup, "observe_bound_usb_presence", lambda *_: pytest.fail("no media binding to observe"))
    assert slot_entry.recovery_cli(["--product-status-with-media"]) == 0
    status = json.loads(capsys.readouterr().out)
    assert status["schema"] == PRODUCT_STATUS_MEDIA_SCHEMA
    assert status["components"]["homeassistant"]["bound_media_presence"] == "NOT_BOUND"
    monkeypatch.setattr(startup, "observe_bound_usb_mounts", lambda *_: pytest.fail("no media binding to observe"))
    assert slot_entry.recovery_cli(["--product-status-with-mounts"]) == 0
    status = json.loads(capsys.readouterr().out)
    assert status["schema"] == PRODUCT_STATUS_MOUNT_SCHEMA
    assert status["components"]["homeassistant"]["bound_media_mounts"] == "NOT_BOUND"
    assert not store.root.exists()


def test_dispatcher_rejects_path_injection_without_executor_call(tmp_path: Path) -> None:
    executor, resolver, _ = _executor(tmp_path)
    dispatcher = HaUsbIpcDispatcher(executor, product_handler=product_callbacks.handle_ipc)
    response = json.loads(
        dispatcher.handle(
            json.dumps(
                {
                    "schema": REQUEST_SCHEMA,
                    "operation": "submit",
                    "action": "PREPARE",
                    "target_release_id": RELEASE,
                    "device_path": "/dev/sda",
                }
            ).encode("utf-8")
        )
    )
    assert response["schema"] == RESPONSE_SCHEMA
    assert response["accepted"] is False
    assert response["code"] == "ha_ota_ipc_request_fields_invalid"
    assert resolver.calls == []


def test_dispatcher_rejects_unknown_action(tmp_path: Path) -> None:
    executor, resolver, _ = _executor(tmp_path)
    dispatcher = HaUsbIpcDispatcher(executor, product_handler=product_callbacks.handle_ipc)
    response = json.loads(
        dispatcher.handle(
            json.dumps(
                {
                    "schema": REQUEST_SCHEMA,
                    "operation": "submit",
                    "action": "SHELL",
                    "target_release_id": RELEASE,
                }
            ).encode("utf-8")
        )
    )
    assert response["accepted"] is False
    assert response["code"] == "ha_ota_ipc_action_invalid"
    assert resolver.calls == []


def test_unix_server_enforces_peer_uid_and_round_trip(tmp_path: Path) -> None:
    executor, _, _ = _executor(tmp_path)
    path = tmp_path / "ha-ota.sock"
    server = UnixSocketHaOtaServer(
        dispatcher=HaUsbIpcDispatcher(executor, product_handler=product_callbacks.handle_ipc),
        path=path,
        expected_peer_uid=os.getuid(),
    )
    server.start()
    try:
        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as client:
            client.settimeout(2)
            client.connect(str(path))
            client.sendall(
                json.dumps(
                    {
                        "schema": REQUEST_SCHEMA,
                        "operation": "status",
                    },
                    separators=(",", ":"),
                ).encode("utf-8")
                + b"\n"
            )
            client.shutdown(socket.SHUT_WR)
            payload = client.recv(8192)
        response = json.loads(payload.decode("utf-8"))
        assert response["accepted"] is True
        assert response["phase"] == "DISCOVERED"
        assert response["code"] == "status"
    finally:
        server.stop()


def test_server_rejects_existing_socket_path(tmp_path: Path) -> None:
    path = tmp_path / "ha-ota.sock"
    path.write_text("not a socket", encoding="utf-8")
    other = tmp_path / "other"
    other.mkdir()
    executor, _, _ = _executor(other)
    server = UnixSocketHaOtaServer(
        dispatcher=HaUsbIpcDispatcher(executor, product_handler=product_callbacks.handle_ipc),
        path=path,
        expected_peer_uid=os.getuid(),
    )
    with pytest.raises(UpdaterV2Error, match="ha_ota_ipc_socket_path_exists"):
        server.start()


def _approved_release(directory: Path, store: HaUsbStateStore):
    target_path = Path(__file__).resolve().parents[2] / "infra/n3w-t1/upgrades/homeassistant-2026.10.4.json"
    target = json.loads(target_path.read_bytes())
    manifest = directory / APPROVED_MANIFEST
    manifest.write_text(json.dumps({
        "schema": APPROVED_MANIFEST_SCHEMA, "release_identity": RELEASE, "version": "2026.10.4",
        "approval_status": "APPROVED", "signature_status": "VERIFIED", "validity_status": "VALID",
        "verification_status": "PASS", "target_archive_size_bytes": 835309535, "target": target,
    }))
    manifest.chmod(0o644)
    current = {
        "image_ref": target["expected_predecessor_image_ref"], "image_id": "sha256:" + "3" * 64,
        "platform": "linux/arm64",
    }
    pin = store.root / RELEASE_PIN
    pin.write_text(json.dumps({
        "schema": RELEASE_PIN_SCHEMA, "manifest_sha256": sha256_bytes(manifest.read_bytes()),
        "predecessor_image_id": current["image_id"], "expires_at_unix": 0x7FFFFFFF,
    }))
    pin.chmod(0o600)
    return manifest, pin, current


@pytest.mark.parametrize("fault", ["digest", "predecessor", "expired", "pin_mode"])
def test_local_release_admission_rejects_drift(tmp_path, fault):
    _, _, store = _executor(tmp_path)
    manifest, pin, current = _approved_release(tmp_path, store)
    resolver = LocalApprovedHaRelease(pin, manifest, lambda: current)
    admission = resolver.resolve_homeassistant_release(RELEASE)
    assert admission.target_manifest_identity["manifest_sha256"] == sha256_bytes(manifest.read_bytes())
    assert admission.current_image_identity["runtime_image_id"] == current["image_id"]
    if fault == "digest":
        manifest.write_bytes(manifest.read_bytes() + b"\n")
        expected = "ha_ota_ipc_release_digest_mismatch"
    elif fault == "predecessor":
        current["image_id"] = "sha256:" + "4" * 64
        expected = "ha_ota_ipc_predecessor_identity_drift"
    elif fault == "expired":
        pin.write_text(json.dumps({**json.loads(pin.read_bytes()), "expires_at_unix": 1}))
        expected = "ha_ota_ipc_release_pin_invalid"
    else:
        pin.chmod(0o644)
        expected = "ha_ota_ipc_release_input_unavailable"
    with pytest.raises(UpdaterV2Error, match=expected):
        resolver.resolve_homeassistant_release(RELEASE)
    assert store.read() is None


@pytest.mark.parametrize("wrong_uid", [False, True])
def test_activated_ipc_uses_manager_client_and_pinned_release(tmp_path, monkeypatch, wrong_uid):
    # Exercise the frozen engine behind the first-release write policy.
    monkeypatch.setattr("n3w_t1_core_updater_ha_ipc.require_ha_writes", lambda: None)
    repo = Path(__file__).resolve().parents[2]
    monkeypatch.syspath_prepend(str(repo / "host/greenhouse-manager/src"))
    from greenhouse_manager.runtime.t1_ota_ipc import UnixSocketOtaBridge
    from greenhouse_manager.runtime.t1_ota_manager import OtaControlError, OtaControlIntent

    _, _, store = _executor(tmp_path)
    # Keep the Unix socket path below the OS limit even with a long pytest work directory.
    with tempfile.TemporaryDirectory(prefix="n3w-ipc-") as work:
        directory = Path(work).resolve()
        manifest, _, current = _approved_release(directory, store)
        path = directory / "ha-ota.sock"
        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as listener:
            listener.bind(str(path))
            listener.listen()
            descriptor = listener.fileno()
            child_env = {
                key: value
                for key, value in os.environ.items()
                if key not in {
                    "INVOCATION_ID",
                    "JOURNAL_STREAM",
                    "NOTIFY_SOCKET",
                    "WATCHDOG_PID",
                    "WATCHDOG_USEC",
                    "LISTEN_FDNAMES",
                }
            }
            child_env["PYTHONPATH"] = str(repo / "tools")
            process = subprocess.Popen(
                (sys.executable, "-c", """
import json
import os
import sys
from pathlib import Path
from types import SimpleNamespace

import n3w_t1_core_updater_ha_ipc as ipc
import n3w_t1_core_updater_ha_recovery_startup as startup

descriptor = int(sys.argv[1])
if descriptor != 3:
    os.dup2(descriptor, 3)
    os.close(descriptor)
os.environ["LISTEN_PID"] = str(os.getpid())
os.environ["LISTEN_FDS"] = "1"
ipc.require_ha_writes = lambda: None  # Frozen engine in this child only.
ipc.IPC_SOCKET = Path(sys.argv[2])
ipc.MANAGER_PEER_UID = int(sys.argv[3])
startup.HaUsbStateStore = lambda: ipc.HaUsbStateStore(Path(sys.argv[4]))
startup.LocalHaPredecessorRuntime = lambda: SimpleNamespace(_runtime=lambda _: json.loads(sys.argv[5]))
ipc.LocalHost = lambda: SimpleNamespace(running_component_images=lambda: {"manager": [], "homeassistant": [], "broker": []})
import n3w_t1_core_updater_slot_entry as slot_entry
raise SystemExit(slot_entry.recovery_cli(["--serve-ipc"]))
""", str(descriptor), str(path), str(os.getuid() + int(wrong_uid)), str(store.root), json.dumps(current)),
                env=child_env, pass_fds=(descriptor,),
            )
            try:
                client = UnixSocketOtaBridge(path)
                if wrong_uid:
                    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as rejected:
                        rejected.settimeout(2)
                        rejected.connect(str(path))
                        reply = json.loads(rejected.recv(8192))
                    assert reply["code"] == "ha_ota_ipc_peer_uid_rejected"
                    assert reply["phase"] == "ERROR" and reply["accepted"] is False
                    assert store.read() is None
                    return
                assert client.get_homeassistant_ota_runtime_state().phase == "DISCOVERED"
                original = manifest.read_bytes()
                manifest.write_bytes(original + b"\n")
                with pytest.raises(OtaControlError, match="ha_ota_ipc_release_digest_mismatch"):
                    client.submit_homeassistant_ota_intent(OtaControlIntent("PREPARE", RELEASE))
                assert store.read() is None
                manifest.write_bytes(original)
                client.submit_homeassistant_ota_intent(OtaControlIntent("PREPARE", RELEASE))
                status = client.get_homeassistant_ota_runtime_state()
                assert status.phase == "PREPARE_REQUESTED"
                assert status.installed_version == "2026.10.0"
                queued = store.read()
                product = client.get_product_ota_status()
                assert product["schema"] == PRODUCT_STATUS_LATEST_SCHEMA
                assert product["active_component"] == "homeassistant"
                assert product["latest_component"] == "homeassistant"
                assert product["components"]["homeassistant"]["media_state"] == "AWAITING_BINDING"
                assert product["components"]["homeassistant"]["bound_media_presence"] == "NOT_BOUND"
                assert product["components"]["homeassistant"]["bound_media_mounts"] == "NOT_BOUND"
                assert store.read() == queued
                assert queued["phase"] == U1 and queued["authorization_consumed"] is False
                assert not (store.root / "ha-install-authority.json").exists()
            finally:
                process.terminate()
                process.wait(timeout=5)

def test_ipc_cli_requires_passed_listener(monkeypatch, capsys):

    monkeypatch.delenv("LISTEN_PID", raising=False)
    monkeypatch.delenv("LISTEN_FDS", raising=False)
    assert slot_entry.recovery_cli(["--serve-ipc"]) == 1
    assert json.loads(capsys.readouterr().out) == {"status": "IPC_STARTUP_NEEDS_REVIEW"}


@pytest.mark.parametrize("fault", [None, "wrong_transaction", "busy", "backend", "still_present", "domain_present", "wrong_generation"])
def test_ha_eject_requires_physical_release_and_binds_a_private_receipt(tmp_path, monkeypatch, fault):
    # Exercise the frozen engine behind the first-release write policy.
    monkeypatch.setattr("n3w_t1_core_updater_ha_ipc.require_ha_writes", lambda: None)
    import n3w_t1_core_updater_ha_eject as eject
    from n3w_t1_core_updater_product_intent import REQUEST_SCHEMA as PANEL_REQUEST_SCHEMA

    executor, _, store = _executor(tmp_path)
    ready = _ready_ha(executor, store)
    terminal = record_pre_cutover_failure_terminal({**ready, "failure_code": "ha_usb_install_revalidation_failed"})
    store.write(terminal)
    tx_id = terminal["transaction_id_sha256"]
    filesystem = terminal["usb_filesystem_uuid"]
    sys_block = tmp_path / "sys"
    block = sys_block / "8:16"
    block.mkdir(parents=True)
    domain = tmp_path / "devices" / "usb"
    domain.mkdir(parents=True)
    boot = "11111111-2222-3333-4444-555555555555"
    events = []
    attachment = eject.Attachment("/dev/sdb", "8:16", 123, block, domain, "/dev/sdb1", "8:17")

    def observed(uuid, root):
        assert (uuid, root) == (filesystem, store.root)
        return "OBSERVED" if block.exists() else "NOT_OBSERVED"

    def exclusive_release(disk, uuid, root):
        assert (disk, uuid, root) == (attachment, filesystem, store.root)
        with pytest.raises(UpdaterV2Error, match="upgrade_transaction_busy"):
            with store.lock():
                pytest.fail("release must exclude other OTA writers")
        events.append("remove")
        if fault == "busy":
            raise OSError("disk in use")
        if fault == "wrong_generation":
            raise UpdaterV2Error("ha_usb_eject_disk_generation_changed")
        if fault != "still_present":
            block.rmdir()
        if fault != "domain_present":
            domain.rmdir()
        if fault == "backend":
            raise OSError("synthetic ambiguous response after removal")

    monkeypatch.setattr(eject, "_boot_id", lambda: boot)
    monkeypatch.setattr(eject, "_SYS_BLOCK", sys_block)
    monkeypatch.setattr(eject, "_SYS_DEVICES", domain.parent)
    monkeypatch.setattr(eject, "_bound_attachment", lambda *_: attachment)
    monkeypatch.setattr(eject, "_release_attachment", exclusive_release)
    monkeypatch.setattr(eject, "observe_bound_usb_presence", observed)
    monkeypatch.setattr(eject.time, "sleep", lambda _: None)

    dispatch = HaUsbIpcDispatcher(executor, product_handler=product_callbacks.handle_ipc)

    def panel():
        raw = canonical({"schema": PANEL_REQUEST_SCHEMA, "operation": "offers"})
        view = json.loads(dispatch.handle(raw))
        assert view["usb_eject_state"] == "NOT_BOUND"
        return view

    v2 = V2StateStore(store.root)
    assert eject.read_eject_state(v2) == "EJECT_NOT_VERIFIED"
    if fault is not None:
        with pytest.raises(UpdaterV2Error, match="ha_usb_eject_"):
            eject.eject_bound_disk(v2, "0" * 64 if fault == "wrong_transaction" else tx_id, eject.EJECT_CONFIRMATION)
        assert store.read() == terminal
        assert eject.read_eject_state(v2) == "EJECT_NOT_VERIFIED"
        assert events == ([] if fault == "wrong_transaction" else ["remove"])
        return

    assert eject.eject_bound_disk(v2, tx_id, eject.EJECT_CONFIRMATION) == "SAFE_TO_REMOVE"
    result = store.read()
    receipt = result.pop("usb_safe_eject_receipt")
    assert result == terminal
    assert receipt["disk_sequence"] == 123 and receipt["transaction_id_sha256"] == tx_id
    before = store.path.read_bytes()
    assert eject.read_eject_state(v2) == "SAFE_TO_REMOVE"
    assert filesystem not in json.dumps(panel())
    assert eject.eject_bound_disk(v2, tx_id, eject.EJECT_CONFIRMATION) == "SAFE_TO_REMOVE"
    assert events == ["remove"] and store.path.read_bytes() == before
    with pytest.raises(UpdaterV2Error, match="ha_usb_safe_eject_receipt_invalid"):
        store.write({**terminal, "usb_safe_eject_receipt": {**receipt, "usb_filesystem_uuid": "unrelated"}})
    block.mkdir()
    assert eject.read_eject_state(v2) == "EJECT_NOT_VERIFIED"
    block.rmdir()
    boot = "aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee"
    assert eject.read_eject_state(v2) == "EJECT_NOT_VERIFIED"


@pytest.mark.parametrize("fault", [None, "busy", "generation", "rebound", "flush", "remove"])
def test_whole_disk_eject_keeps_kernel_claim_across_flush_and_removal(tmp_path, monkeypatch, fault):
    import n3w_t1_core_updater_ha_eject as eject

    domain = tmp_path / "usb"
    domain.mkdir()
    removal = domain / "remove"
    removal.write_bytes(b"")
    disk_stream = (tmp_path / "synthetic-disk").open("wb")
    disk = disk_stream.fileno()
    events = []
    attachment = eject.Attachment("/dev/sdb", "8:16", 123, tmp_path, domain, "/dev/sdb1", "8:17")
    actual_open, actual_fstat, actual_close = os.open, os.fstat, os.close

    def fake_open(path, flags):
        if path != attachment.name:
            assert flags == os.O_WRONLY | os.O_NOFOLLOW
            return actual_open(path, flags)
        assert flags == os.O_RDONLY | os.O_EXCL | os.O_NONBLOCK | os.O_NOFOLLOW
        if fault == "busy":
            raise OSError("busy")
        events.append("claimed")
        return disk

    def fake_fstat(descriptor):
        if descriptor != disk:
            return actual_fstat(descriptor)
        return SimpleNamespace(st_mode=stat.S_IFBLK, st_rdev=os.makedev(8, 16))

    def fake_ioctl(descriptor, command, generation):
        assert descriptor == disk and command == eject._BLKGETDISKSEQ
        generation[0] = 12 if fault == "generation" else 123

    def fake_fsync(descriptor):
        assert descriptor == disk and events == ["claimed"]
        if fault == "flush":
            raise OSError("flush failed")
        events.append("flushed")
        assert removal.read_bytes() == b""

    def fake_close(descriptor):
        if descriptor != disk:
            return actual_close(descriptor)
        if fault is None:
            assert removal.read_bytes() == b"1"
        elif fault != "remove":
            assert removal.read_bytes() == b""
        events.append("closed")

    monkeypatch.setattr(eject, "os", SimpleNamespace(
        **{flag: getattr(os, flag) for flag in ("O_RDONLY", "O_EXCL", "O_NONBLOCK", "O_NOFOLLOW", "O_WRONLY")},
        open=fake_open, fstat=fake_fstat, fsync=fake_fsync, close=fake_close, major=os.major, minor=os.minor,
        fdopen=os.fdopen, path=os.path, stat=os.stat,
    ))
    monkeypatch.setattr(eject.fcntl, "ioctl", fake_ioctl)
    monkeypatch.setattr(eject, "_verify_bound_filesystem", lambda *_: None)
    monkeypatch.setattr(eject, "_bound_attachment", lambda *_: None if fault == "rebound" else attachment)
    monkeypatch.setattr(eject, "_sequence", lambda _: 123)
    if fault == "remove":
        removal.unlink()
    with disk_stream:
        if fault is None:
            eject._release_attachment(attachment, "synthetic-uuid", tmp_path)
            assert events == ["claimed", "flushed", "closed"]
        else:
            with pytest.raises((OSError, UpdaterV2Error)):
                eject._release_attachment(attachment, "synthetic-uuid", tmp_path)
            assert events == ([] if fault == "busy" else ["claimed", "closed"])


@pytest.mark.parametrize("fault", [None, "shared_interface", "shared_disk", "observed_mount", "unknown_mounts"])
def test_eject_checks_physical_domain_and_every_partition(tmp_path, monkeypatch, fault):
    import n3w_t1_core_updater_ha_eject as eject

    sys_block = tmp_path / "block"
    sys_block.mkdir()
    domain = tmp_path / "usb"
    disk = domain / "interface" / "block" / "sdb"
    partition = disk / "sdb1"
    partition.mkdir(parents=True)
    (domain / "interface" / "bInterfaceClass").write_text("08\n")
    (disk / "diskseq").write_text("123\n")
    (sys_block / "8:16").symlink_to(disk)
    (sys_block / "8:17").symlink_to(partition)
    if fault == "shared_interface":
        (domain / "second").mkdir()
        (domain / "second" / "bInterfaceClass").write_text("03\n")
    if fault == "shared_disk":
        sibling = domain / "another-lun"
        sibling.mkdir()
        (sys_block / "8:32").symlink_to(sibling)

    bound = {"name": "/dev/sdb1", "type": "part", "maj:min": "8:17"}
    inventory = [
        ({"name": "/dev/sdb", "type": "disk", "maj:min": "8:16"}, True, "8:16"),
        (bound, True, "8:16"),
    ]
    monkeypatch.setattr(eject, "_SYS_BLOCK", sys_block)
    monkeypatch.setattr(eject, "_usb_domain", lambda path: domain if path == disk else None)
    monkeypatch.setattr(eject, "_cached_bound_usb_inventory", lambda *_: (bound, inventory))
    monkeypatch.setattr(eject, "os", SimpleNamespace(
        stat=lambda name, **_: SimpleNamespace(st_mode=stat.S_IFBLK, st_rdev=os.makedev(8, 16)),
        major=os.major, minor=os.minor,
    ))

    def visible_mounts(devices):
        assert devices == {b"8:16", b"8:17"}
        return {"observed_mount": "MOUNT_SEEN", "unknown_mounts": "UNKNOWN"}.get(fault, "NO_MOUNT_SEEN")

    monkeypatch.setattr(eject, "_visible_disk_mounts", visible_mounts)
    if fault is None:
        assert eject._bound_attachment("fixture", tmp_path) == eject.Attachment(
            "/dev/sdb", "8:16", 123, disk, domain, "/dev/sdb1", "8:17",
        )
    else:
        reason = "shared_power_domain" if fault.startswith("shared") else "mounts_not_excluded"
        with pytest.raises(UpdaterV2Error, match=reason):
            eject._bound_attachment("fixture", tmp_path)


@pytest.mark.parametrize("observed_uuid", ["bound", "other"])
def test_eject_fresh_filesystem_probe_uses_generation_checked_partition(tmp_path, monkeypatch, observed_uuid):
    import n3w_t1_core_updater_ha_eject as eject

    attachment = eject.Attachment("/dev/sdb", "8:16", 123, tmp_path, tmp_path, "/dev/sdb1", "8:17")
    events = []

    def acquire(path, flags):
        assert path == attachment.filesystem_name
        assert flags == os.O_RDONLY | os.O_NONBLOCK | os.O_NOFOLLOW
        events.append("open")
        return 27

    def generation(descriptor, device, sequence):
        assert (descriptor, device, sequence) == (27, "8:17", 123)
        events.append("generation")

    def probe(command, **kwargs):
        assert command[-1] == "/proc/self/fd/27" and kwargs["pass_fds"] == (27,)
        assert "--probe" in command and events == ["open", "generation"]
        events.append("probe")
        return SimpleNamespace(stdout=f"UUID={observed_uuid}\nTYPE=ext4\n".encode())

    monkeypatch.setattr(eject, "os", SimpleNamespace(
        O_RDONLY=os.O_RDONLY, O_NONBLOCK=os.O_NONBLOCK, O_NOFOLLOW=os.O_NOFOLLOW,
        open=acquire, close=lambda descriptor: events.append(descriptor),
    ))
    monkeypatch.setattr(eject, "_require_generation", generation)
    monkeypatch.setattr(eject, "subprocess", SimpleNamespace(run=probe))
    if observed_uuid == "bound":
        eject._verify_bound_filesystem(attachment, 26, "bound")
    else:
        with pytest.raises(UpdaterV2Error, match="ha_usb_eject_filesystem_identity_changed"):
            eject._verify_bound_filesystem(attachment, 26, "bound")
    assert events == ["open", "generation", "probe", 27]


def test_product_status_v5_identifies_latest_component_and_fails_closed_on_ties(tmp_path):
    from n3w_t1_core_updater_product_status import read_product_status

    class FakeStore:
        def __init__(self, records, active_owner=None):
            self.root = tmp_path
            self._snapshot = (records, active_owner)

        def read_transaction_snapshot(self):
            return self._snapshot

        def read_terminal_history(self):
            return {"manager": None, "homeassistant": None, "broker": None}

    images = lambda: {"manager": [], "homeassistant": [], "broker": []}
    records = {
        "legacy": None,
        "v2": {"component": "manager", "status": "COMMITTED", "phase": "COMMITTED", "started_at_unix": 3000},
        "ha": {
            "status": "ROLLED_BACK", "phase": "U13B_ROLLED_BACK",
            "recovery_required": False, "usb_capacity_verified": True, "updated_at_unix": 2000,
        },
        "broker": {"status": "COMMITTED", "phase": "B10A_COMMITTED", "recovery_required": False, "updated_at_unix": 1000},
    }
    v5 = read_product_status(
        FakeStore(records), images,
        observe_bound_mounts=lambda *_: ("NOT_OBSERVED", "UNKNOWN"),
        include_latest=True,
    )
    assert v5["schema"] == PRODUCT_STATUS_LATEST_SCHEMA
    assert v5["latest_component"] == "manager"

    # Legacy v4 response must not include latest_component.
    v4 = read_product_status(
        FakeStore(records), images,
        observe_bound_mounts=lambda *_: ("NOT_OBSERVED", "UNKNOWN"),
    )
    assert v4["schema"] == PRODUCT_STATUS_MOUNT_SCHEMA
    assert "latest_component" not in v4

    # Exact timestamp tie fails closed to None instead of guessing.
    tied = {**records, "ha": {**records["ha"], "updated_at_unix": 3000}}
    v5_tied = read_product_status(
        FakeStore(tied), images,
        observe_bound_mounts=lambda *_: ("NOT_OBSERVED", "UNKNOWN"),
        include_latest=True,
    )
    assert v5_tied["latest_component"] is None



def test_fresh_watchdog_uses_half_interval_only_in_main_process(monkeypatch):
    from n3w_t1_core_updater_ha_ipc import _watchdog_interval_seconds

    monkeypatch.setenv("WATCHDOG_USEC", "30000000")
    monkeypatch.setenv("WATCHDOG_PID", str(os.getpid()))
    assert _watchdog_interval_seconds() == 15.0
    monkeypatch.setenv("WATCHDOG_PID", str(os.getpid() + 1))
    assert _watchdog_interval_seconds() is None
