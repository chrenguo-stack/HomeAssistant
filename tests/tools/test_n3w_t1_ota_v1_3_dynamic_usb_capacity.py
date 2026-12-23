from __future__ import annotations

import io
import json
import os
import sys
from contextlib import contextmanager
from pathlib import Path
from types import SimpleNamespace

import pytest

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "tools"))

import n3w_t1_core_updater_ha_mounted_media as mounted_media
import n3w_t1_core_updater_ha_recovery_startup as startup
from n3w_t1_core_updater_ha_recovery import ImageRecoveryRecord
from n3w_t1_core_updater_ha_usb import request_prepare, record_existing_media_bound, start_target_preparation
from n3w_t1_core_updater_ha_usb_state import HaUsbStateStore, U7, new_transaction, record_usb_capacity_event
from n3w_t1_core_updater_ha_usb_media import (
    USB_PRODUCT_MIN_CAPACITY_GB,
    USB_MEASURED_USABLE_CAPACITY_MIN_BYTES,
    RemovableDeviceCandidate,
    UsbCapacityReport,
    classify_candidate,
)
from n3w_t1_core_updater_v2_common import UpdaterV2Error


@pytest.fixture
def admitted_legacy_capacity_fixture(monkeypatch):
    """Exercise legacy media behavior below the separately tested signed admission."""
    monkeypatch.setattr(startup.LocalHaPredecessorRuntime, "_verify_signed_prepare", lambda *_: {})


def test_v13_architecture_freezes_16gb_media_and_dynamic_per_operation_capacity() -> None:
    text = (
        REPO
        / "docs/development/N3W_T1_CORE_STACK_OTA_PRODUCT_ARCHITECTURE_V1.3_20261123.md"
    ).read_text(encoding="utf-8")
    assert "16GB 是产品最低介质规格" in text
    assert "运行时不信任营销标称容量" in text
    assert "每个实际写入动作" in text
    assert "前代镜像先测量，再备份" in text
    assert "受保护数据备份单独动态准入" in text
    assert "固定常量只能描述固定开销" in text


def test_16gb_product_minimum_is_separate_from_transaction_free_space() -> None:
    assert USB_PRODUCT_MIN_CAPACITY_GB == 16
    assert USB_MEASURED_USABLE_CAPACITY_MIN_BYTES == 14 * 1024**3
    candidate = RemovableDeviceCandidate(
        public_fingerprint="a" * 64,
        newly_inserted=True,
        removable=True,
        mass_storage=True,
        read_only=False,
        is_root_device=False,
        backs_production_mount=False,
        display_identity_matches=True,
    )
    assert classify_candidate(candidate) == ()


def test_v13_runtime_source_contains_no_legacy_static_usb_formula() -> None:
    source = (
        REPO / "tools/n3w_t1_core_updater_ha_usb_media.py"
    ).read_text(encoding="utf-8")
    for forbidden in (
        "UsbCapacityInputs",
        "assess_capacity",
        "predecessor_recovery_worst_case_bytes",
        "ha_data_backup_worst_case_bytes",
        "removable_media_reserve_bytes",
    ):
        assert forbidden not in source


def test_prepare_authority_v2_does_not_accept_static_predecessor_or_reserve_budget() -> None:
    document = {"transaction_id_sha256": "a" * 64}
    grant = {
        "schema": startup.PREPARE_AUTHORITY_SCHEMA,
        "transaction_id_sha256": document["transaction_id_sha256"],
        "usb_filesystem_uuid": "12345678-1234-5678-1234-567812345678",
        "target_source": "/var/lib/n3w-t1-core-updater/ha-target-test.tar",
        "launch_sha256": "b" * 64,
        "expires_at_unix": 0x7FFFFFFF,
    }
    assert startup._validate_prepare_authority(dict(grant), document) == grant

    with pytest.raises(UpdaterV2Error, match="ha_usb_prepare_authority_invalid"):
        startup._validate_prepare_authority(
            {**grant, "max_predecessor_bytes": 1},
            document,
        )
    with pytest.raises(UpdaterV2Error, match="ha_usb_prepare_authority_invalid"):
        startup._validate_prepare_authority(
            {**grant, "usb_reserve_bytes": 1},
            document,
        )


def test_predecessor_archive_measurement_counts_the_actual_export_stream(monkeypatch) -> None:
    payload = b"predecessor-export" * 4096
    runtime = object.__new__(startup.LocalHaPredecessorRuntime)

    @contextmanager
    def export(_reference: str):
        yield io.BytesIO(payload)

    monkeypatch.setattr(runtime, "_export_predecessor", export)
    assert runtime._measure_predecessor_archive(
        "local/n3w-homeassistant:test"
    ) == len(payload)


def test_predecessor_write_is_rejected_before_source_read_when_current_free_space_is_short(
    tmp_path: Path, monkeypatch
) -> None:
    directory = tmp_path / "usb-transaction"
    directory.mkdir()
    fd = os.open(directory, os.O_RDONLY | os.O_DIRECTORY)
    source_opened = False

    @contextmanager
    def source():
        nonlocal source_opened
        source_opened = True
        yield io.BytesIO(b"1234")

    monkeypatch.setattr(
        mounted_media.os,
        "fstatvfs",
        lambda _fd: SimpleNamespace(f_frsize=1, f_bavail=3),
    )
    admissions = []
    try:
        with pytest.raises(UpdaterV2Error, match="ha_usb_predecessor_space_insufficient"):
            mounted_media._prepare_archive(
                fd,
                "predecessor",
                "local/n3w-homeassistant:test",
                source,
                expected_size=4,
                capacity_admit=lambda *args: admissions.append(args),
            )
    finally:
        os.close(fd)

    assert source_opened is False
    assert admissions == [("predecessor_archive", 5, 3, False)]


def test_capacity_events_persist_failed_retry_and_completed_write() -> None:
    tx = new_transaction(
        current_image_ref="local/n3w-homeassistant:2026.10.0-test",
        current_image_identity={"test": "predecessor"},
        target_manifest_identity={"release_identity": "homeassistant-test"},
        target_image_ref="local/n3w-homeassistant:2026.10.4-test",
        target_archive_sha256="a" * 64,
        target_archive_size=100,
    )
    tx = record_usb_capacity_event(
        tx,
        operation="target_archive",
        required_bytes=120,
        available_bytes_before=100,
        capacity_pass=False,
    )
    assert tx["usb_capacity_events"][-1]["capacity_pass"] is False

    tx = record_usb_capacity_event(
        tx,
        operation="target_archive",
        required_bytes=120,
        available_bytes_before=200,
        capacity_pass=True,
    )
    tx = record_usb_capacity_event(
        tx,
        operation="target_archive",
        required_bytes=120,
        available_bytes_before=200,
        capacity_pass=True,
        actual_written_bytes=100,
        available_bytes_after=90,
    )
    assert len(tx["usb_capacity_events"]) == 2
    completed = tx["usb_capacity_events"][-1]
    assert completed == {
        "operation": "target_archive",
        "required_bytes": 120,
        "available_bytes_before": 200,
        "capacity_pass": True,
        "actual_written_bytes": 100,
        "available_bytes_after": 90,
    }


def test_v13_takeover_reuses_verified_legacy_u3_archives_without_fabricating_capacity_events(
    tmp_path: Path, monkeypatch, admitted_legacy_capacity_fixture
) -> None:
    predecessor_identity = "b" * 64
    tx = new_transaction(
        current_image_ref="local/n3w-homeassistant:2026.10.4-test",
        current_image_identity={
            "runtime_image_id": "sha256:" + "e" * 64,
            "platform": "linux/arm64",
        },
        target_manifest_identity={"release_identity": "homeassistant-test"},
        target_image_ref="local/n3w-homeassistant:2026.10.0-test",
        target_archive_sha256="a" * 64,
        target_archive_size=100,
    )
    tx = request_prepare(tx)
    uuid = "12345678-1234-5678-1234-567812345678"
    tx = record_existing_media_bound(
        tx,
        filesystem_uuid=uuid,
        capacity_report=UsbCapacityReport(
            measured_usable_bytes=USB_MEASURED_USABLE_CAPACITY_MIN_BYTES,
            required_bytes=100,
            measured_floor_bytes=USB_MEASURED_USABLE_CAPACITY_MIN_BYTES,
            measured_floor_pass=True,
            transaction_formula_pass=True,
            capacity_pass=True,
        ),
    )
    tx = start_target_preparation(tx)
    assert tx.get("usb_capacity_events") in (None, [])

    class Store:
        root = tmp_path
        document = tx

        @classmethod
        def read(cls):
            return cls.document

        @classmethod
        def write(cls, document):
            cls.document = document

        @staticmethod
        @contextmanager
        def lock():
            yield

    grant = {
        "schema": startup.PREPARE_AUTHORITY_SCHEMA,
        "transaction_id_sha256": tx["transaction_id_sha256"],
        "usb_filesystem_uuid": uuid,
        "target_source": str(tmp_path / "already-retired-target-source.tar"),
        "launch_sha256": "d" * 64,
        "expires_at_unix": 0x7FFFFFFF,
    }
    binding = {
        "launch_sha256": grant["launch_sha256"],
        "images": {
            "homeassistant": {
                "reference": tx["current_image_ref"],
                "runtime_id": "sha256:" + "e" * 64,
            }
        },
    }
    target = ImageRecoveryRecord(
        "target", tx["target_image_ref"], tx["target_archive_sha256"],
        tx["target_archive_size"], "c" * 64, "linux/arm64", True, True,
    )
    predecessor = ImageRecoveryRecord(
        "predecessor", tx["current_image_ref"], "f" * 64, 200,
        predecessor_identity, "linux/arm64", True, True,
    )

    runtime = object.__new__(startup.LocalHaPredecessorRuntime)
    monkeypatch.setattr(startup, "_read_prepare_authority", lambda *_args: dict(grant))
    monkeypatch.setattr(runtime, "capture_start_binding", lambda _document: binding)
    monkeypatch.setattr(runtime, "_original_mountpoint", lambda _uuid: tmp_path)
    monkeypatch.setattr(startup, "_retire_owned_candidate_archive", lambda *_args: False)

    def reuse_existing(*_args, capacity_complete, **_kwargs):
        capacity_complete("target_archive", target.archive_size_bytes, 10_000)
        capacity_complete("predecessor_archive", predecessor.archive_size_bytes, 9_000)
        return target, predecessor

    monkeypatch.setattr(startup, "prepare_mounted_archives", reuse_existing)

    assert runtime.prepare_requested(Store()) == "READY_TO_INSTALL"
    assert Store.document["phase"] == "U4_READY_TO_INSTALL"
    assert Store.document.get("usb_capacity_events", []) == []
    assert Store.document["prepared_image_materials"]["target"]["archive_sha256"] == "a" * 64
    assert Store.document["prepared_image_materials"]["predecessor"]["archive_sha256"] == "f" * 64


def test_explicit_predecessor_portable_identity_mismatch_still_fails_closed() -> None:
    from n3w_t1_core_updater_ha_usb_state import prepared_image_materials

    tx = new_transaction(
        current_image_ref="local/n3w-homeassistant:2026.10.4-test",
        current_image_identity={
            "portable_identity_sha256": "1" * 64,
            "platform": "linux/arm64",
        },
        target_manifest_identity={"release_identity": "homeassistant-test"},
        target_image_ref="local/n3w-homeassistant:2026.10.0-test",
        target_archive_sha256="a" * 64,
        target_archive_size=100,
    )
    tx = request_prepare(tx)
    tx = record_existing_media_bound(
        tx,
        filesystem_uuid="12345678-1234-5678-1234-567812345678",
        capacity_report=UsbCapacityReport(
            measured_usable_bytes=USB_MEASURED_USABLE_CAPACITY_MIN_BYTES,
            required_bytes=100,
            measured_floor_bytes=USB_MEASURED_USABLE_CAPACITY_MIN_BYTES,
            measured_floor_pass=True,
            transaction_formula_pass=True,
            capacity_pass=True,
        ),
    )
    tx = start_target_preparation(tx)
    target = ImageRecoveryRecord(
        "target", tx["target_image_ref"], tx["target_archive_sha256"],
        tx["target_archive_size"], "c" * 64, "linux/arm64", True, True,
    )
    predecessor = ImageRecoveryRecord(
        "predecessor", tx["current_image_ref"], "f" * 64, 200,
        "2" * 64, "linux/arm64", True, True,
    )
    from n3w_t1_core_updater_ha_usb import record_target_ready
    with pytest.raises(UpdaterV2Error, match="ha_usb_predecessor_archive_identity_drift"):
        prepared_image_materials(record_target_ready(tx, target=target, predecessor=predecessor))


def test_prepare_capacity_block_waits_without_repeating_write_until_space_recovers(
    tmp_path: Path, monkeypatch
) -> None:
    tx = new_transaction(
        current_image_ref="local/n3w-homeassistant:2026.10.0-test",
        current_image_identity={"test": "predecessor"},
        target_manifest_identity={"release_identity": "homeassistant-test"},
        target_image_ref="local/n3w-homeassistant:2026.10.4-test",
        target_archive_sha256="a" * 64,
        target_archive_size=100,
    )
    tx = request_prepare(tx)
    report = UsbCapacityReport(
        measured_usable_bytes=USB_MEASURED_USABLE_CAPACITY_MIN_BYTES,
        required_bytes=100,
        measured_floor_bytes=USB_MEASURED_USABLE_CAPACITY_MIN_BYTES,
        measured_floor_pass=True,
        transaction_formula_pass=True,
        capacity_pass=True,
    )
    tx = record_existing_media_bound(
        tx,
        filesystem_uuid="12345678-1234-5678-1234-567812345678",
        capacity_report=report,
    )
    tx = start_target_preparation(tx)
    tx = record_usb_capacity_event(
        tx,
        operation="target_archive",
        required_bytes=120,
        available_bytes_before=100,
        capacity_pass=False,
    )
    tx = {**tx, "failure_code": "ha_usb_target_space_insufficient"}

    class Store:
        root = tmp_path
        document = tx
        locked = False
        replace_on_lock = None

        @classmethod
        def read(cls):
            return cls.document

        @classmethod
        def write(cls, document):
            cls.document = document

        @classmethod
        @contextmanager
        def lock(cls):
            assert not cls.locked
            cls.locked = True
            if cls.replace_on_lock is not None:
                cls.document = cls.replace_on_lock
            try:
                yield
            finally:
                cls.locked = False

    class Runtime:
        prepare_calls = 0
        mount_calls = 0

        @classmethod
        def _original_mountpoint(cls, _uuid):
            assert Store.locked
            cls.mount_calls += 1
            return tmp_path

        @classmethod
        def prepare_requested(cls, _store):
            cls.prepare_calls += 1
            return "READY_TO_INSTALL"

    monkeypatch.setattr(
        startup,
        "measure_preparation_capacity",
        lambda *_args: UsbCapacityReport(
            measured_usable_bytes=USB_MEASURED_USABLE_CAPACITY_MIN_BYTES,
            required_bytes=120,
            measured_floor_bytes=USB_MEASURED_USABLE_CAPACITY_MIN_BYTES,
            measured_floor_pass=True,
            transaction_formula_pass=False,
            capacity_pass=False,
        ),
    )

    Store.replace_on_lock = {**tx, "transaction_id_sha256": "9" * 64}
    with pytest.raises(UpdaterV2Error, match="ha_usb_capacity_block_transaction_drift"):
        startup._dispatch_pending_candidate(Store(), Runtime())
    assert Runtime.mount_calls == 0 and Store.document == Store.replace_on_lock
    Store.replace_on_lock = None
    Store.document = tx

    assert startup._dispatch_pending_candidate(Store(), Runtime()) == "PREPARE_WAITING_FOR_USB_SPACE"
    assert Runtime.mount_calls == 1
    assert Runtime.prepare_calls == 0
    assert Store.document["failure_code"] == "ha_usb_target_space_insufficient"

    authority = tmp_path / startup.PREPARE_AUTHORITY_FILE
    authority.write_text(
        json.dumps({"transaction_id_sha256": "f" * 64}),
        encoding="utf-8",
    )
    authority.chmod(0o600)
    monkeypatch.setattr(
        startup,
        "measure_preparation_capacity",
        lambda *_args: UsbCapacityReport(
            measured_usable_bytes=USB_MEASURED_USABLE_CAPACITY_MIN_BYTES,
            required_bytes=120,
            measured_floor_bytes=USB_MEASURED_USABLE_CAPACITY_MIN_BYTES,
            measured_floor_pass=True,
            transaction_formula_pass=True,
            capacity_pass=True,
        ),
    )

    assert startup._dispatch_pending_candidate(Store(), Runtime()) == "PREPARE_WAITING_FOR_AUTHORITY"
    assert Runtime.prepare_calls == 0
    assert Store.document["failure_code"] is None

    authority.write_text(
        json.dumps({"transaction_id_sha256": Store.document["transaction_id_sha256"]}),
        encoding="utf-8",
    )
    authority.chmod(0o600)
    assert startup._dispatch_pending_candidate(Store(), Runtime()) == "READY_TO_INSTALL"
    assert Runtime.prepare_calls == 1


def test_only_capacity_blocked_pre_stop_transaction_can_be_replaced(tmp_path: Path) -> None:
    store = HaUsbStateStore(tmp_path / "state")
    original = new_transaction(
        current_image_ref="local/n3w-homeassistant:2026.10.0-test",
        current_image_identity={"test": "predecessor"},
        target_manifest_identity={"release_identity": "homeassistant-test"},
        target_image_ref="local/n3w-homeassistant:2026.10.4-test",
        target_archive_sha256="a" * 64,
        target_archive_size=100,
        created_at_unix=100,
    )
    original = start_target_preparation(
        record_existing_media_bound(
            request_prepare(original),
            filesystem_uuid="12345678-1234-5678-1234-567812345678",
            capacity_report=UsbCapacityReport(
                measured_usable_bytes=USB_MEASURED_USABLE_CAPACITY_MIN_BYTES,
                required_bytes=100,
                measured_floor_bytes=USB_MEASURED_USABLE_CAPACITY_MIN_BYTES,
                measured_floor_pass=True,
                transaction_formula_pass=True,
                capacity_pass=True,
            ),
        )
    )
    store.write(original)

    replacement = request_prepare(new_transaction(
        current_image_ref=original["current_image_ref"],
        current_image_identity=original["current_image_identity"],
        target_manifest_identity=original["target_manifest_identity"],
        target_image_ref=original["target_image_ref"],
        target_archive_sha256=original["target_archive_sha256"],
        target_archive_size=original["target_archive_size"],
        created_at_unix=101,
    ))

    with pytest.raises(UpdaterV2Error, match="ha_usb_transaction_active"):
        store.prepare_new(replacement=replacement)

    blocked = record_usb_capacity_event(
        original,
        operation="target_archive",
        required_bytes=120,
        available_bytes_before=100,
        capacity_pass=False,
    )
    blocked = {**blocked, "failure_code": "ha_usb_target_space_insufficient"}
    store.write(blocked)
    store.prepare_new(replacement=replacement)

    current = store.read()
    assert current is not None
    assert current["phase"] == "U1_PREPARE_REQUESTED"
    assert current["transaction_id_sha256"] == replacement["transaction_id_sha256"]
    history = list(store.history.glob("*-homeassistant-usb-*.json"))
    assert len(history) == 1
    archived = store._read_record(history[0])
    assert archived["transaction_id_sha256"] == blocked["transaction_id_sha256"]
    assert archived["failure_code"] == "ha_usb_target_space_insufficient"


def test_quiesced_ha_backup_checks_current_usb_free_space_before_real_backup_write(
    tmp_path: Path, monkeypatch
) -> None:
    internal = tmp_path / "internal"
    internal.mkdir()
    work = internal / "work"
    work.mkdir(mode=0o700)
    usb = tmp_path / "usb"
    usb.mkdir()
    txid = "c" * 64

    class Store:
        root = internal
        document = {
            "transaction_id_sha256": txid,
            "usb_binding_mode": "existing_filesystem",
            "predecessor_start": {"launch_sha256": "d" * 64},
            "phase": U7,
            "status": "ACTIVE",
            "recovery_required": False,
        }

        @classmethod
        def read(cls):
            return cls.document

        @classmethod
        def write(cls, document):
            cls.document = document

    class Backup:
        work_root = work
        create_called = False

        @staticmethod
        def measure_archive_size(_transaction_id: str) -> int:
            return 1_000_000

        @classmethod
        def create(cls, _directory: int, _transaction_id: str):
            cls.create_called = True
            raise AssertionError("real backup write must not start")

    @contextmanager
    def transaction_directory(*_args, **_kwargs):
        fd = os.open(usb, os.O_RDONLY | os.O_DIRECTORY)
        try:
            yield None, fd
        finally:
            os.close(fd)

    monkeypatch.setattr(mounted_media, "_open_transaction_directory", transaction_directory)

    def fake_record(document, **event):
        event = {
            **event,
            "actual_written_bytes": event.get("actual_written_bytes"),
            "available_bytes_after": event.get("available_bytes_after"),
        }
        return {**document, "usb_capacity_events": [event]}

    monkeypatch.setattr(mounted_media, "record_usb_capacity_event", fake_record)
    monkeypatch.setattr(
        mounted_media.os,
        "fstatvfs",
        lambda _fd: SimpleNamespace(f_frsize=4096, f_bavail=1),
    )

    provider = mounted_media.HaMountedBackupProvider(
        store=Store(),
        mountpoint=usb,
        internal_storage=internal,
        backup=Backup(),
        verify_quiesced=lambda: True,
    )

    with pytest.raises(UpdaterV2Error, match="ha_data_backup_usb_space_insufficient"):
        provider.create_consistent_backup(transaction_id_sha256=txid)
    assert Backup.create_called is False
    event = Store.document["usb_capacity_events"][-1]
    assert event["operation"] == "protected_data_backup"
    assert event["capacity_pass"] is False
    assert event["actual_written_bytes"] is None


def test_install_recovery_point_preserves_protected_data_backup_usb_capacity_event(
    tmp_path: Path,
) -> None:
    from n3w_t1_core_updater_ha_backup import HaDataBackupRecord
    from n3w_t1_core_updater_ha_usb import (
        HaInstallMaterials,
        HaPredecessorRecovery,
        record_target_ready,
        request_install,
    )

    store = HaUsbStateStore(tmp_path / "state")
    uuid = "12345678-1234-5678-1234-567812345678"
    target = ImageRecoveryRecord(
        kind="target",
        image_ref="local/n3w-homeassistant:2026.10.4-test",
        archive_sha256="a" * 64,
        archive_size_bytes=100,
        portable_identity_sha256="b" * 64,
        platform="linux/arm64",
        verified=True,
        fsynced=True,
    )
    predecessor = ImageRecoveryRecord(
        kind="predecessor",
        image_ref="local/n3w-homeassistant:2026.10.0-test",
        archive_sha256="c" * 64,
        archive_size_bytes=200,
        portable_identity_sha256="d" * 64,
        platform="linux/arm64",
        verified=True,
        fsynced=True,
    )
    report = UsbCapacityReport(
        measured_usable_bytes=USB_MEASURED_USABLE_CAPACITY_MIN_BYTES,
        required_bytes=100,
        measured_floor_bytes=USB_MEASURED_USABLE_CAPACITY_MIN_BYTES,
        measured_floor_pass=True,
        transaction_formula_pass=True,
        capacity_pass=True,
    )
    tx = new_transaction(
        current_image_ref=predecessor.image_ref,
        current_image_identity={
            "runtime_image_id": "sha256:" + "e" * 64,
            "portable_identity_sha256": predecessor.portable_identity_sha256,
        },
        target_manifest_identity={"release_identity": "homeassistant-test"},
        target_image_ref=target.image_ref,
        target_archive_sha256=target.archive_sha256,
        target_archive_size=target.archive_size_bytes,
    )
    tx = request_prepare(tx)
    tx = record_existing_media_bound(tx, filesystem_uuid=uuid, capacity_report=report)
    tx = start_target_preparation(tx)
    tx = record_usb_capacity_event(
        tx,
        operation="target_archive",
        required_bytes=104,
        available_bytes_before=2000,
        capacity_pass=True,
    )
    tx = record_usb_capacity_event(
        tx,
        operation="target_archive",
        required_bytes=104,
        available_bytes_before=2000,
        capacity_pass=True,
        actual_written_bytes=100,
        available_bytes_after=1900,
    )
    tx = record_usb_capacity_event(
        tx,
        operation="predecessor_archive",
        required_bytes=204,
        available_bytes_before=1900,
        capacity_pass=True,
    )
    tx = record_usb_capacity_event(
        tx,
        operation="predecessor_archive",
        required_bytes=204,
        available_bytes_before=1900,
        capacity_pass=True,
        actual_written_bytes=200,
        available_bytes_after=1700,
    )
    tx = record_target_ready(tx, target=target, predecessor=predecessor)
    tx = request_install(tx)
    store.write(tx)

    backup_record = HaDataBackupRecord(
        archive_sha256="f" * 64,
        archive_size_bytes=50,
        manifest_sha256="1" * 64,
        verified=True,
        fsynced=True,
        consistent_preupgrade_point=True,
        complete_production_config=True,
        storage_integrity_verified=True,
        ownership_metadata_present=True,
        confidentiality_protected=True,
        authenticity_protected=True,
        unsupported_external_state=False,
    )

    class Runtime:
        @staticmethod
        def capture_start_binding(_doc):
            return {
                "launch_sha256": "2" * 64,
                "images": {
                    "homeassistant": {
                        "reference": predecessor.image_ref,
                        "runtime_id": "sha256:" + "e" * 64,
                    },
                    "manager": {
                        "reference": "local/greenhouse-manager:test",
                        "runtime_id": "sha256:" + "3" * 64,
                    },
                    "broker": {
                        "reference": "local/n3w-mosquitto:test",
                        "runtime_id": "sha256:" + "4" * 64,
                    },
                },
            }

        @staticmethod
        def quiesce_for_backup() -> None:
            return None

        @staticmethod
        def start_predecessor_if_needed(_binding) -> None:
            return None

        @staticmethod
        def verify_predecessor_health(_doc) -> None:
            return None

    class Materials:
        @staticmethod
        def verify_install_materials(_doc):
            return HaInstallMaterials(
                filesystem_uuid=uuid,
                target=target,
                predecessor=predecessor,
                capacity=report,
                production_prestate_exact=True,
            )

    class Backups:
        @staticmethod
        def create_consistent_backup(*, transaction_id_sha256: str) -> HaDataBackupRecord:
            latest = store.read()
            assert latest is not None
            assert latest["transaction_id_sha256"] == transaction_id_sha256
            admitted = record_usb_capacity_event(
                latest,
                operation="protected_data_backup",
                required_bytes=64,
                available_bytes_before=1700,
                capacity_pass=True,
            )
            store.write(admitted)
            completed = record_usb_capacity_event(
                admitted,
                operation="protected_data_backup",
                required_bytes=64,
                available_bytes_before=1700,
                capacity_pass=True,
                actual_written_bytes=56,
                available_bytes_after=1644,
            )
            store.write(completed)
            return backup_record

        @staticmethod
        def verify_backup(record: HaDataBackupRecord) -> HaDataBackupRecord:
            return record

    class Acceptance:
        @staticmethod
        def capture_baseline(_doc):
            return {"protected_data": "5" * 64, "monitoring_path": "6" * 64}

    recovery = HaPredecessorRecovery(store, Runtime(), Runtime())
    with (
        pytest.raises(UpdaterV2Error, match="ha_usb_install_cutover_not_consumed"),
        recovery.install_recovery_point(Materials(), Backups(), acceptance=Acceptance()) as ready,
    ):
        assert ready["phase"] == "U8_RECOVERY_ADMISSION_COMPLETE"
        events = ready["usb_capacity_events"]
        assert [event["operation"] for event in events] == [
            "target_archive",
            "predecessor_archive",
            "protected_data_backup",
        ]
        assert events[-1]["actual_written_bytes"] == 56
        assert events[-1]["available_bytes_after"] == 1644
        persisted = store.read()
        assert persisted is not None
        assert [event["operation"] for event in persisted["usb_capacity_events"]] == [
            "target_archive",
            "predecessor_archive",
            "protected_data_backup",
        ]


def test_u1_prepare_with_qualified_16gb_usb_and_low_free_space_reaches_u3_target_capacity_block(
    tmp_path: Path, monkeypatch, admitted_legacy_capacity_fixture
) -> None:
    """KF-158: U1->U2 must enforce Layer-1 14GiB media qualification only so U3 records target_archive capacity block."""
    from n3w_t1_core_updater_ha_usb_state import replaceable_capacity_blocked_preparation

    uuid = "12345678-1234-5678-1234-567812345678"
    tx = request_prepare(new_transaction(
        current_image_ref="local/n3w-homeassistant:2026.10.4-test",
        current_image_identity={
            "runtime_image_id": "sha256:" + "e" * 64,
            "platform": "linux/arm64",
        },
        target_manifest_identity={"release_identity": "homeassistant-test"},
        target_image_ref="local/n3w-homeassistant:2026.10.0-test",
        target_archive_sha256="a" * 64,
        target_archive_size=10_000,
    ))
    store = HaUsbStateStore(tmp_path / "state")
    store.write(tx)

    grant = {
        "schema": startup.PREPARE_AUTHORITY_SCHEMA,
        "transaction_id_sha256": tx["transaction_id_sha256"],
        "usb_filesystem_uuid": uuid,
        "target_source": str(tmp_path / "target.tar"),
        "launch_sha256": "d" * 64,
        "expires_at_unix": 0x7FFFFFFF,
    }
    binding = {
        "launch_sha256": grant["launch_sha256"],
        "images": {
            "homeassistant": {
                "reference": tx["current_image_ref"],
                "runtime_id": "sha256:" + "e" * 64,
            }
        },
    }

    runtime = object.__new__(startup.LocalHaPredecessorRuntime)
    monkeypatch.setattr(startup, "_read_prepare_authority", lambda *_args: dict(grant))
    monkeypatch.setattr(runtime, "capture_start_binding", lambda _document: binding)
    monkeypatch.setattr(runtime, "_original_mountpoint", lambda _uuid: tmp_path / "usb")

    def fake_measure(_mount, _internal, _uuid, required: int) -> UsbCapacityReport:
        available = 4096  # < target_archive_size (10_000), on a qualified 16GB+ USB
        usable = USB_MEASURED_USABLE_CAPACITY_MIN_BYTES + 1024**3
        enough = available >= required
        return UsbCapacityReport(
            measured_usable_bytes=usable,
            required_bytes=required,
            measured_floor_bytes=USB_MEASURED_USABLE_CAPACITY_MIN_BYTES,
            measured_floor_pass=True,
            transaction_formula_pass=enough,
            capacity_pass=enough,
        )

    monkeypatch.setattr(startup, "measure_preparation_capacity", fake_measure)

    def fake_prepare_archives(
        _mount, _internal, _doc, *, capacity_admit, **_kwargs
    ):
        capacity_admit("target_archive", 16384, 4096, False)
        raise UpdaterV2Error("ha_usb_target_space_insufficient")

    monkeypatch.setattr(startup, "prepare_mounted_archives", fake_prepare_archives)

    with pytest.raises(UpdaterV2Error, match="ha_usb_target_space_insufficient"):
        runtime.prepare_requested(store)

    persisted = store.read()
    assert persisted is not None
    assert persisted["status"] == "ACTIVE"
    assert persisted["phase"] == "U3_TARGET_DOWNLOADING_VERIFYING"
    assert persisted["failure_code"] == "ha_usb_target_space_insufficient"
    assert persisted["usb_capacity_events"] == [{
        "operation": "target_archive",
        "required_bytes": 16384,
        "available_bytes_before": 4096,
        "capacity_pass": False,
        "actual_written_bytes": None,
        "available_bytes_after": None,
    }]
    assert replaceable_capacity_blocked_preparation(persisted) is True
    assert startup._dispatch_pending_candidate(store, runtime) == "PREPARE_WAITING_FOR_USB_SPACE"


def test_u1_prepare_with_sub_14gib_usb_still_fails_closed_at_u1_media_qualification(
    tmp_path: Path, monkeypatch, admitted_legacy_capacity_fixture
) -> None:
    """Layer-1 14GiB floor must still reject under-sized USB media in U1 before binding."""
    uuid = "12345678-1234-5678-1234-567812345678"
    tx = request_prepare(new_transaction(
        current_image_ref="local/n3w-homeassistant:2026.10.4-test",
        current_image_identity={
            "runtime_image_id": "sha256:" + "e" * 64,
            "platform": "linux/arm64",
        },
        target_manifest_identity={"release_identity": "homeassistant-test"},
        target_image_ref="local/n3w-homeassistant:2026.10.0-test",
        target_archive_sha256="a" * 64,
        target_archive_size=10_000,
    ))
    store = HaUsbStateStore(tmp_path / "state")
    store.write(tx)

    grant = {
        "schema": startup.PREPARE_AUTHORITY_SCHEMA,
        "transaction_id_sha256": tx["transaction_id_sha256"],
        "usb_filesystem_uuid": uuid,
        "target_source": str(tmp_path / "target.tar"),
        "launch_sha256": "d" * 64,
        "expires_at_unix": 0x7FFFFFFF,
    }
    binding = {
        "launch_sha256": grant["launch_sha256"],
        "images": {
            "homeassistant": {
                "reference": tx["current_image_ref"],
                "runtime_id": "sha256:" + "e" * 64,
            }
        },
    }

    runtime = object.__new__(startup.LocalHaPredecessorRuntime)
    monkeypatch.setattr(startup, "_read_prepare_authority", lambda *_args: dict(grant))
    monkeypatch.setattr(runtime, "capture_start_binding", lambda _document: binding)
    monkeypatch.setattr(runtime, "_original_mountpoint", lambda _uuid: tmp_path / "usb")
    monkeypatch.setattr(
        startup,
        "measure_preparation_capacity",
        lambda _m, _i, _u, required: UsbCapacityReport(
            measured_usable_bytes=USB_MEASURED_USABLE_CAPACITY_MIN_BYTES - 4096,
            required_bytes=required,
            measured_floor_bytes=USB_MEASURED_USABLE_CAPACITY_MIN_BYTES,
            measured_floor_pass=False,
            transaction_formula_pass=True,
            capacity_pass=False,
        ),
    )

    with pytest.raises(UpdaterV2Error, match="ha_usb_capacity_not_verified"):
        runtime.prepare_requested(store)

    persisted = store.read()
    assert persisted is not None
    assert persisted["phase"] == "U1_PREPARE_REQUESTED"
    assert persisted["usb_filesystem_uuid"] is None


def test_kf198_capacity_event_completes_32nd_and_rejects_33rd() -> None:
    tx = new_transaction(
        current_image_ref="local/n3w-homeassistant:2026.10.0-test",
        current_image_identity={"test": "predecessor"},
        target_manifest_identity={"release_identity": "homeassistant-test"},
        target_image_ref="local/n3w-homeassistant:2026.10.4-test",
        target_archive_sha256="a" * 64,
        target_archive_size=100,
    )
    for _ in range(31):
        tx = record_usb_capacity_event(
            tx,
            operation="target_archive",
            required_bytes=4096,
            available_bytes_before=2048,
            capacity_pass=False,
        )
    assert len(tx["usb_capacity_events"]) == 31

    admitted = record_usb_capacity_event(
        tx,
        operation="target_archive",
        required_bytes=4096,
        available_bytes_before=8192,
        capacity_pass=True,
    )
    assert len(admitted["usb_capacity_events"]) == 32

    completed = record_usb_capacity_event(
        admitted,
        operation="target_archive",
        required_bytes=4096,
        available_bytes_before=8192,
        capacity_pass=True,
        actual_written_bytes=4096,
        available_bytes_after=4096,
    )
    assert len(completed["usb_capacity_events"]) == 32
    assert completed["usb_capacity_events"][-1]["actual_written_bytes"] == 4096

    snapshot = dict(completed)
    with pytest.raises(UpdaterV2Error, match="ha_usb_capacity_event_invalid"):
        record_usb_capacity_event(
            completed,
            operation="target_archive",
            required_bytes=4096,
            available_bytes_before=8192,
            capacity_pass=True,
        )
    assert completed == snapshot


