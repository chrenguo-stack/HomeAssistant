#!/usr/bin/env python3
from __future__ import annotations

import argparse
import copy
import fcntl
import hashlib
import json
import math
import os
import re
import shutil
import stat
import subprocess
import sys
import tempfile
import threading
import time
from collections.abc import Callable, Iterator, Sequence
from contextlib import ExitStack, contextmanager, suppress
from dataclasses import asdict, dataclass, replace
from pathlib import Path
from typing import Any, BinaryIO

from n3w_t1_core_updater_common import (
    BROKER_UNIT,
    IMAGE_ID,
    PROJECT,
    REGISTRATION_GUARD_UNIT,
    SERVICES_UNIT,
    UpdaterError,
    canonical,
    sha256_bytes,
)
from n3w_t1_core_updater_ha_acceptance import (
    NATURAL_MONITORING_METHOD, LocalHaAcceptanceObserver, monitoring_self_test_qualified,
)
from n3w_t1_core_updater_ha_backup import (
    DEFAULT_HA_DATA_ROOT,
    DEFAULT_MONITORING_HA_CONFIG,
    DEFAULT_MOUNTINFO_PATH,
    DEFAULT_PRODUCT_HA_CONFIG,
    DEFAULT_SYSTEM_ROOT_KEY,
    HA_DATABASE_NAME,
    ProtectedHaDataBackup,
)
from n3w_t1_core_updater_ha_data_evidence import MANAGER_PAIRING_DB, HaProtectedDataEvidence
from n3w_t1_core_updater_ha_ipc import (
    APPROVED_MANIFEST, APPROVED_MANIFEST_SCHEMA, IPC_SOCKET, RELEASE_PIN, HaUsbIpcExecutor,
    LocalApprovedHaRelease, read_local_release_input, reject_duplicate_fields, serve_activated_ha_ipc,
)
from n3w_t1_core_updater_ha_monitoring_evidence import (
    FACTORY_SELF_TEST_DEADLINE_NS, LocalHaMonitoringEvidence,
)
from n3w_t1_core_updater_ha_mounted_media import (
    HaMountedBackupProvider, HaMountedInstallMaterialVerifier, bound_usb_device,
    measure_preparation_capacity, observe_bound_usb_mounts, observe_bound_usb_presence, prepare_mounted_archives,
)
from n3w_t1_core_updater_ha_usb import (
    HaDataRestoreProvider, HaInstallMaterials, HaPredecessorRecovery, HaPredecessorRelease, destructive_cutover_allowed,
    ha_data_rollback_required, record_existing_media_bound, record_pre_cutover_failure_terminal,
    record_target_ready, resume_host_recovery, start_target_preparation,
)
from n3w_t1_core_updater_ha_usb_media import USB_FILESYSTEM, validate_filesystem_uuid
from n3w_t1_core_updater_ha_usb_state import (
    TARGET_BINDING, TARGET_WRITES_POSSIBLE, U1, U2, U3, U4, U5, U6, U9, U10, HaUsbStateStore,
    record_usb_capacity_event,
)
from n3w_t1_core_updater_host import (
    BROKER_INGRESS_GUARD_UNIT,
    DEFAULT_SERVICES_READINESS_TIMEOUT_SECONDS,
    LocalHost,
)
from n3w_t1_core_updater_release_contract import InstallAuthorization, LocalComponentInstall, require_unexpired
from n3w_t1_core_updater_v2_common import (
    AUTHORIZATION_ID, COMPONENTS, HA_OTA_INSTALLED_VERSION_KEY, SHA256, ComponentTarget, UpdaterV2Error,
    homeassistant_image_version,
)
from n3w_t1_portable_image_identity import (
    MAX_ARCHIVE_BYTES, PortableImageIdentity, identity_from_dict, observe_docker_image, verify_runtime_document,
)


PROTECTED_BINDS = {
    "homeassistant": {"/config"},
    "manager": {"/var/lib/greenhouse-manager/manager", "/var/lib/greenhouse-manager/n3w"},
}
RECOVERY_ARCHIVE = "/opt/n3w-t1-core-updater/ha-recovery.pyz"
RECOVERY_COMMAND = f"/usr/bin/python3 -I {RECOVERY_ARCHIVE}"
RECOVERY_STARTUP_UNIT = "n3w-t1-ha-recovery-startup.service"
RECOVERY_RETRY_UNIT = "n3w-t1-ha-recovery-retry.service"
RECOVERY_TIMER = "n3w-t1-ha-recovery-retry.timer"
BOOT_CONDITION = f"ExecCondition={RECOVERY_COMMAND} --check-application-start"
IMAGE_LOAD_TIMEOUT_SECONDS = 1800
PREPARE_AUTHORITY_FILE = "ha-prepare-authority.json"
PREPARE_AUTHORITY_SCHEMA = "gh.n3w-t1-ha-prepare-authority/2"
INSTALL_AUTHORITY_FILE = "ha-install-authority.json"
INSTALL_AUTHORITY_SCHEMA = "gh.n3w-t1-ha-install-authority/3"


def _exclusive_image_references(
    image: dict[str, Any], reference: str, *, allow_untagged: bool = False,
) -> bool:
    """Match Docker's single-repository ownership rule, not an empty digest list.

    RepoDigests are aliases reported for the inspected image; their manifest
    digests need not equal the host-local image ID. Keep all other ownership
    and non-forced deletion checks independent of this metadata predicate.
    """
    tags = image.get("RepoTags")
    if tags != [reference] and not (allow_untagged and tags in (None, [])):
        return False
    repository, separator, tag = reference.rpartition(":")
    if not separator or not repository or not tag or "@" in reference:
        return False
    digests = image.get("RepoDigests")
    if digests is None:
        return True
    if not isinstance(digests, list):
        return False
    for digest in digests:
        if not isinstance(digest, str):
            return False
        name, separator, value = digest.partition("@sha256:")
        if not separator or name != repository or SHA256.fullmatch(value) is None:
            return False
    return True


def requested_install_binding_sha256(document: dict[str, Any]) -> str:
    fields = ["transaction_id_sha256", "usb_filesystem_uuid", "usb_mount_authority", "prepared_image_materials"]
    if "signed_release" in document or "signed_prepare_sha256" in document:
        fields.extend(("signed_release", "signed_prepare_sha256"))
        if any(field not in document for field in fields):
            raise UpdaterV2Error("signed_release_ha_preparation_drift")
    return sha256_bytes(canonical({field: document[field] for field in fields}))


def _require_signed_predecessor(document: dict[str, Any], binding: dict[str, Any]) -> None:
    expected = document["target_manifest_identity"].get("predecessor_binding_sha256")
    if expected is not None and sha256_bytes(canonical(binding)) != expected:
        raise UpdaterV2Error("ha_usb_signed_predecessor_binding_drift")


def _read_authority_file(path: Path, reason: str) -> dict[str, Any]:
    if path.resolve() != path:
        raise UpdaterV2Error(reason)
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(fd, "rb") as stream:
        metadata = os.fstat(stream.fileno())
        if (
            not stat.S_ISREG(metadata.st_mode) or stat.S_IMODE(metadata.st_mode) != 0o600
            or metadata.st_uid != os.geteuid() or metadata.st_size > 4096
        ):
            raise UpdaterV2Error(reason)
        raw = stream.read(4097)
    if len(raw) > 4096:
        raise UpdaterV2Error(reason)
    grant = json.loads(raw, object_pairs_hook=reject_duplicate_fields)
    if not isinstance(grant, dict):
        raise UpdaterV2Error(reason)
    return grant


def _read_authority(path: Path, reason: str) -> dict[str, Any]:
    grant = _read_authority_file(path, reason)
    if (
        type(grant.get("expires_at_unix")) is not int
        or time.time() >= grant["expires_at_unix"]
        or not isinstance(grant.get("launch_sha256"), str) or not SHA256.fullmatch(grant["launch_sha256"])
    ):
        raise UpdaterV2Error(reason)
    return grant


def _publish_authority(path: Path, grant: dict[str, Any], binding_key: str) -> None:
    reason = "ha_usb_authority_destination_invalid"
    try:
        existing = _read_authority_file(path, reason)
    except FileNotFoundError:
        existing = None
    if existing is not None:
        if type(existing.get("expires_at_unix")) is not int or not isinstance(existing.get(binding_key), str):
            raise UpdaterV2Error(reason)
        if (
            existing[binding_key] == grant[binding_key] and existing["expires_at_unix"] > time.time()
            and existing != grant
        ):
            raise UpdaterV2Error("ha_usb_authority_already_issued")

    fd, raw = tempfile.mkstemp(prefix=f".{path.name}.", dir=path.parent)
    temporary = Path(raw)
    try:
        with os.fdopen(fd, "wb") as stream:
            stream.write(canonical(grant) + b"\n")
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, path)
        parent = os.open(path.parent, os.O_RDONLY | os.O_DIRECTORY)
        try:
            os.fsync(parent)
        finally:
            os.close(parent)
    finally:
        temporary.unlink(missing_ok=True)


def _read_prepare_authority(store: HaUsbStateStore, document: dict[str, Any]) -> dict[str, Any]:
    reason = "ha_usb_prepare_authority_invalid"
    return _validate_prepare_authority(_read_authority(store.root / PREPARE_AUTHORITY_FILE, reason), document)


def _validate_prepare_authority(grant: dict[str, Any], document: dict[str, Any]) -> dict[str, Any]:
    reason = "ha_usb_prepare_authority_invalid"
    if (
        set(grant) != {
            "schema", "transaction_id_sha256", "usb_filesystem_uuid", "target_source",
            "launch_sha256", "expires_at_unix",
        }
        or grant["schema"] != PREPARE_AUTHORITY_SCHEMA
        or grant["transaction_id_sha256"] != document["transaction_id_sha256"]
        or not isinstance(grant["target_source"], str) or not Path(grant["target_source"]).is_absolute()
    ):
        raise UpdaterV2Error(reason)
    grant["usb_filesystem_uuid"] = validate_filesystem_uuid(grant["usb_filesystem_uuid"])
    return grant


def _read_install_authority(store: HaUsbStateStore, document: dict[str, Any]) -> dict[str, Any]:
    reason = "ha_usb_install_authority_invalid"
    return _validate_install_authority(_read_authority(store.root / INSTALL_AUTHORITY_FILE, reason), document)


def _validate_install_authority(grant: dict[str, Any], document: dict[str, Any]) -> dict[str, Any]:
    reason = "ha_usb_install_authority_invalid"
    if (
        set(grant) != {"schema", "binding_sha256", "authorization_id", "launch_sha256", "expires_at_unix"}
        or grant["schema"] != INSTALL_AUTHORITY_SCHEMA
        or grant["binding_sha256"] != requested_install_binding_sha256(document)
        or not isinstance(grant["authorization_id"], str) or not AUTHORIZATION_ID.fullmatch(grant["authorization_id"])
    ):
        raise UpdaterV2Error(reason)
    return grant


def _retire_owned_candidate_archive(
    store: HaUsbStateStore,
    document: dict[str, Any],
    source: Path,
) -> bool:
    """Free only the updater-owned internal candidate after USB has exact durable copies."""
    expected = store.root / f"ha-target-{document['target_archive_sha256']}.tar"
    if source != expected:
        return False
    try:
        metadata = source.lstat()
    except FileNotFoundError:
        return True
    if (
        source.resolve(strict=True) != source
        or source.parent.resolve(strict=True) != store.root.resolve(strict=True)
        or not stat.S_ISREG(metadata.st_mode)
        or stat.S_IMODE(metadata.st_mode) != 0o600
        or metadata.st_uid != os.geteuid()
        or metadata.st_nlink != 1
        or metadata.st_size != document["target_archive_size"]
    ):
        raise UpdaterV2Error("ha_usb_owned_target_source_invalid")
    try:
        source.unlink()
        parent = os.open(store.root, os.O_RDONLY | os.O_DIRECTORY)
        try:
            os.fsync(parent)
        finally:
            os.close(parent)
    except OSError as error:
        raise UpdaterV2Error("ha_usb_owned_target_source_retirement_failed") from error
    return True


def _protected_data_evidence(origins: dict[str, dict[str, str]]) -> HaProtectedDataEvidence:
    history = Path(origins["homeassistant"]["/config"]) / HA_DATABASE_NAME
    manager = Path(origins["manager"][str(MANAGER_PAIRING_DB.parent)]) / MANAGER_PAIRING_DB.name
    return HaProtectedDataEvidence(history, manager)


class HaRecoveryMediaRequired(UpdaterError):
    pass


class HaRecoveryProtectedDataPending(UpdaterError):
    pass


class HaRecoveryMonitoringPending(UpdaterError):
    pass


class HaRecoveryPredecessorHealthPending(UpdaterError):
    pass


class LocalHaPredecessorRuntime(LocalHost):
    ha_data_root = DEFAULT_HA_DATA_ROOT
    ha_system_root_key = DEFAULT_SYSTEM_ROOT_KEY
    ha_product_config = DEFAULT_PRODUCT_HA_CONFIG
    ha_extra_configs = (DEFAULT_MONITORING_HA_CONFIG,)
    ha_mountinfo_path = DEFAULT_MOUNTINFO_PATH

    def _run(self, argv, *, timeout=60, check=True):
        # Bound docker exec and identity probes only during a factory attempt.
        deadline = FACTORY_SELF_TEST_DEADLINE_NS.get()
        if deadline is not None:
            remaining = (deadline - time.monotonic_ns()) / 10**9
            if remaining <= 0:
                raise subprocess.TimeoutExpired(argv, 0)
            timeout = min(timeout, remaining)
        return super()._run(argv, timeout=timeout, check=check)

    def candidate_manager_monitoring_self_test_available(self) -> bool:
        manager = self._runtime("manager")
        result = self._run((
            "docker", "exec", manager["container_id"], "python3", "-I", "-B", "-c",
            "from greenhouse_manager.runtime.mqtt_service import ManagerMqttService\n"
            "raise SystemExit(0 if callable(getattr(ManagerMqttService, "
            "'_publish_ota_monitoring_self_test', None)) else 42)",
        ), check=False, timeout=10)
        if result.returncode == 0:
            return True
        if result.returncode == 42:
            return False
        raise UpdaterError("ha_recovery_candidate_manager_monitoring_probe_failed")

    def acceptance_observer(self) -> LocalHaAcceptanceObserver:
        binding, origins = self._restart_binding()
        if not all(self._check_running_predecessor(binding, origins).values()):
            raise UpdaterError("ha_usb_predecessor_acceptance_runtime_unavailable")
        monitoring = self._monitoring_evidence(origins)
        self_test = (
            monitoring.run_self_test
            if self.candidate_manager_monitoring_self_test_available()
            else None
        )
        return LocalHaAcceptanceObserver(
            monitoring, _protected_data_evidence(origins), monitoring_method=NATURAL_MONITORING_METHOD,
            self_test=self_test,
        )

    def _monitoring_evidence(self, origins: dict[str, dict[str, str]]) -> LocalHaMonitoringEvidence:
        environment = self.render_compose()["services"]["manager"]["environment"]
        system_id = environment["GH_SYSTEM_ID"]
        replay_root = "/var/lib/greenhouse-manager/n3w"
        if (
            not isinstance(system_id, str) or not system_id
            or environment.get("GH_N3W_REPLAY_DB_PATH") != f"{replay_root}/replay.sqlite3"
        ):
            raise UpdaterError("ha_usb_natural_monitoring_binding_invalid")
        return LocalHaMonitoringEvidence(
            system_id, Path(origins["manager"][replay_root]) / "replay.sqlite3",
            self._runtime, self._read_ha_receipts, self._request_ha_monitoring_self_test,
        )

    @staticmethod
    @contextmanager
    def _open_target_source(path: Path, size: int) -> Iterator[BinaryIO]:
        if path.resolve(strict=True) != path:
            raise UpdaterV2Error("ha_usb_preparation_target_source_invalid")
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
        with os.fdopen(fd, "rb") as source:
            info = os.fstat(source.fileno())
            if (
                not stat.S_ISREG(info.st_mode) or info.st_uid != os.geteuid()
                or info.st_mode & 0o022 or info.st_size != size
            ):
                raise UpdaterV2Error("ha_usb_preparation_target_source_invalid")
            yield source

    @staticmethod
    @contextmanager
    def _export_predecessor(reference: str) -> Iterator[BinaryIO]:
        with subprocess.Popen(
            ("docker", "image", "save", "--", reference), stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
        ) as process:
            assert process.stdout is not None
            timeout = threading.Timer(IMAGE_LOAD_TIMEOUT_SECONDS, process.kill)
            timeout.start()
            try:
                with process.stdout as source:
                    yield source
                if process.wait() != 0:
                    raise UpdaterError("ha_usb_preparation_predecessor_export_failed")
            finally:
                timeout.cancel()
                if process.poll() is None:
                    process.kill()


    def _measure_predecessor_archive(self, reference: str) -> int:
        total = 0
        with self._export_predecessor(reference) as source:
            while block := source.read(1024 * 1024):
                total += len(block)
                if total > MAX_ARCHIVE_BYTES:
                    raise UpdaterV2Error("ha_usb_predecessor_archive_size_invalid")
        if total <= 0:
            raise UpdaterV2Error("ha_usb_predecessor_archive_size_invalid")
        return total

    def issue_candidate_authority(self, store: HaUsbStateStore, kind: str, request: dict[str, Any]) -> str:
        """Bind an explicit operator approval to the current private transaction."""
        with store.lock():
            document = store.read()
            if (
                document is None or document["status"] != "ACTIVE" or document["recovery_required"]
                or "predecessor_start" in document
            ):
                raise UpdaterV2Error("ha_usb_authority_request_not_admitted")
            expires = request.get("expires_at_unix")
            if (
                type(expires) is not int or expires <= time.time()
                or request.get("transaction_id_sha256") != document["transaction_id_sha256"]
            ):
                raise UpdaterV2Error("ha_usb_authority_request_binding_invalid")
            resolver = LocalApprovedHaRelease(
                store.root / RELEASE_PIN, IPC_SOCKET.with_name(APPROVED_MANIFEST),
                lambda: self._runtime("homeassistant"),
            )
            admission = resolver.resolve_homeassistant_release(document["target_manifest_identity"]["release_identity"])
            HaUsbIpcExecutor.require_same_admission(document, admission)
            predecessor_binding = self.capture_start_binding(document)
            _require_signed_predecessor(document, predecessor_binding)
            launch = predecessor_binding["launch_sha256"]
            common = {"expires_at_unix": expires, "launch_sha256": launch}
            binding_key = "transaction_id_sha256" if kind == "prepare" else "binding_sha256"
            request_fields = {"transaction_id_sha256", "expires_at_unix"}
            if kind == "prepare":
                fields = {"usb_filesystem_uuid", "target_source"}
                if document["phase"] not in {U1, U2, U3} or request.keys() != request_fields | fields:
                    raise UpdaterV2Error("ha_usb_authority_request_not_admitted")
                grant = _validate_prepare_authority({
                    **common, "schema": PREPARE_AUTHORITY_SCHEMA, binding_key: request[binding_key],
                    **{key: request[key] for key in fields},
                }, document)
                uuid = grant["usb_filesystem_uuid"]
                if document["phase"] != U1 and (
                    document.get("usb_binding_mode") != "existing_filesystem" or document["usb_filesystem_uuid"] != uuid
                ):
                    raise UpdaterV2Error("ha_usb_prepare_authority_drift")
                mountpoint = self._original_mountpoint(uuid)
                if document["phase"] == U1:
                    measure_preparation_capacity(
                        mountpoint, store.root, uuid, 0,
                    )
                with self._open_target_source(Path(grant["target_source"]), document["target_archive_size"]) as archive:
                    if hashlib.file_digest(archive, "sha256").hexdigest() != document["target_archive_sha256"]:
                        raise UpdaterV2Error("ha_usb_prepare_authority_target_digest_mismatch")
                destination = store.root / PREPARE_AUTHORITY_FILE
            elif kind == "install":
                fields = {"binding_sha256", "authorization_id"}
                if (
                    document["phase"] not in {U5, U6} or document.get("usb_binding_mode") != "existing_filesystem"
                    or request.keys() != request_fields | fields
                ):
                    raise UpdaterV2Error("ha_usb_authority_request_not_admitted")
                grant = _validate_install_authority({
                    **common, "schema": INSTALL_AUTHORITY_SCHEMA, **{key: request[key] for key in fields},
                }, document)
                auth_digest = sha256_bytes(grant["authorization_id"].encode())
                if document["authorization_consumed"] or store.was_authorization_consumed(auth_digest):
                    raise UpdaterV2Error("ha_usb_install_authority_already_consumed")
                self._original_mountpoint(document["usb_filesystem_uuid"])
                destination = store.root / INSTALL_AUTHORITY_FILE
            else:
                raise UpdaterV2Error("ha_usb_authority_request_kind_invalid")
            final_binding = self.capture_start_binding(document)
            _require_signed_predecessor(document, final_binding)
            if final_binding["launch_sha256"] != launch or expires <= time.time():
                raise UpdaterV2Error("ha_usb_authority_request_binding_changed")
            _publish_authority(destination, grant, binding_key)
        return f"{kind.upper()}_AUTHORITY_ISSUED"

    def _signed_release_inputs(
        self, store: HaUsbStateStore, document: dict[str, Any], *, snapshot: dict[str, Any] | None = None,
    ) -> tuple[ComponentTarget, LocalComponentInstall]:
        raw = read_local_release_input(IPC_SOCKET.with_name(APPROVED_MANIFEST), limit=32768, private=False)
        identity = document["target_manifest_identity"]
        if sha256_bytes(raw) != identity.get("manifest_sha256"):
            raise UpdaterV2Error("signed_release_ha_target_manifest_drift")
        try:
            envelope = json.loads(raw, object_pairs_hook=reject_duplicate_fields)
        except ValueError as error:
            raise UpdaterV2Error("signed_release_ha_target_manifest_invalid") from error
        if (
            not isinstance(envelope, dict) or envelope.get("schema") != APPROVED_MANIFEST_SCHEMA
            or envelope.get("release_identity") != identity.get("release_identity")
            or envelope.get("target_archive_size_bytes") != document["target_archive_size"]
        ):
            raise UpdaterV2Error("signed_release_ha_target_manifest_drift")
        target = ComponentTarget.from_document(envelope.get("target"))
        if (
            target.component != "homeassistant" or target.target_image_ref != document["target_image_ref"]
            or target.expected_predecessor_image_ref != document["current_image_ref"]
            or target.target_archive_sha256 != document["target_archive_sha256"]
        ):
            raise UpdaterV2Error("signed_release_ha_target_manifest_drift")
        baseline_sha = sha256_bytes(canonical(document["current_image_identity"]))
        snapshot = self.inspect_v2() if snapshot is None else snapshot
        return target, LocalComponentInstall.read(store.root, target, baseline_sha, snapshot)

    def _verify_signed_prepare(self, store: HaUsbStateStore, document: dict[str, Any]) -> dict[str, Any]:
        target, admission = self._signed_release_inputs(store, document)
        release = admission.verify_prepared_metadata(target)
        if (
            release.pin.release_id != document["target_manifest_identity"]["release_identity"]
            or release.archive_size != document["target_archive_size"]
        ):
            raise UpdaterV2Error("signed_release_ha_target_manifest_drift")
        return {"signed_release": asdict(release.pin), "signed_prepare_sha256": admission.transaction_id}

    def prepare_requested(self, store: HaUsbStateStore) -> str:
        with store.lock():
            document = store.read()
            if (
                document is None or document["status"] != "ACTIVE"
                or document["phase"] not in {U1, U2, U3} or document["recovery_required"]
                or (document["phase"] != U1 and document.get("usb_binding_mode") != "existing_filesystem")
            ):
                return "NO_ADMITTED_PREPARE_REQUEST"
            grant = _read_prepare_authority(store, document)
            uuid = grant["usb_filesystem_uuid"]
            if document["phase"] != U1 and document["usb_filesystem_uuid"] != uuid:
                raise UpdaterV2Error("ha_usb_prepare_authority_drift")
            binding = self.capture_start_binding(document)
            _require_signed_predecessor(document, binding)
            if binding["launch_sha256"] != grant["launch_sha256"]:
                raise UpdaterV2Error("ha_usb_prepare_authority_drift")
            signed_binding = self._verify_signed_prepare(store, document)
            mountpoint = self._original_mountpoint(uuid)
            if document["phase"] == U1:
                capacity = measure_preparation_capacity(
                    mountpoint, store.root, uuid, 0,
                )
                document = record_existing_media_bound(document, filesystem_uuid=uuid, capacity_report=capacity)
                store.write(document)
            if document["phase"] == U2:
                document = start_target_preparation(document)
                store.write(document)

            old = binding["images"]["homeassistant"]

            def capacity_admit(operation: str, required: int, available: int, passed: bool) -> None:
                latest = store.read()
                if (
                    latest is None or latest["status"] != "ACTIVE" or latest["phase"] != U3
                    or latest["transaction_id_sha256"] != document["transaction_id_sha256"]
                ):
                    raise UpdaterV2Error("ha_usb_capacity_event_transaction_drift")
                store.write(record_usb_capacity_event(
                    latest,
                    operation=operation,
                    required_bytes=required,
                    available_bytes_before=available,
                    capacity_pass=passed,
                ))

            def capacity_complete(operation: str, actual: int, available_after: int) -> None:
                latest = store.read()
                if (
                    latest is None or latest["status"] != "ACTIVE" or latest["phase"] != U3
                    or latest["transaction_id_sha256"] != document["transaction_id_sha256"]
                ):
                    raise UpdaterV2Error("ha_usb_capacity_event_transaction_drift")
                events = latest.get("usb_capacity_events", [])
                matching = [event for event in events if event["operation"] == operation]
                if not matching:
                    # A fully verified final archive may predate V1.3 (for example an
                    # in-place takeover of a pre-V1.3 U3). No V1.3 write happened in
                    # this call, so do not fabricate historical pre-write capacity
                    # evidence. New writes still require an admission event.
                    return
                if matching[-1]["actual_written_bytes"] is not None:
                    if matching[-1]["actual_written_bytes"] == actual:
                        return
                    raise UpdaterV2Error("ha_usb_capacity_event_completion_drift")
                if not events or events[-1]["operation"] != operation:
                    raise UpdaterV2Error("ha_usb_capacity_event_admission_missing")
                admission = events[-1]
                store.write(record_usb_capacity_event(
                    latest,
                    operation=operation,
                    required_bytes=admission["required_bytes"],
                    available_bytes_before=admission["available_bytes_before"],
                    capacity_pass=True,
                    actual_written_bytes=actual,
                    available_bytes_after=available_after,
                ))

            def verify_predecessor(identity: PortableImageIdentity) -> None:
                observed = self._release_image(old["reference"])
                if (
                    observed is None or observed.get("Id") != old["runtime_id"]
                    or verify_runtime_document(identity, observed).status != "VERIFIED"
                ):
                    raise UpdaterV2Error("ha_usb_preparation_predecessor_image_drift")
                expected = document["current_image_identity"].get("portable_identity_sha256")
                if expected is not None and expected != sha256_bytes(canonical(identity.to_dict())):
                    raise UpdaterV2Error("ha_usb_preparation_predecessor_archive_drift")

            try:
                target, predecessor = prepare_mounted_archives(
                    mountpoint, store.root, document,
                    target_source=lambda: self._open_target_source(Path(grant["target_source"]), document["target_archive_size"]),
                    predecessor_source=lambda: self._export_predecessor(old["reference"]),
                    measure_predecessor_size=lambda: self._measure_predecessor_archive(old["reference"]),
                    verify_predecessor=verify_predecessor,
                    capacity_admit=capacity_admit,
                    capacity_complete=capacity_complete,
                )
            except UpdaterV2Error as error:
                code = str(error)
                if code in {"ha_usb_target_space_insufficient", "ha_usb_predecessor_space_insufficient"}:
                    latest = store.read()
                    if latest is not None and latest["status"] == "ACTIVE" and latest["phase"] == U3:
                        store.write({**latest, "failure_code": code})
                raise
            latest = store.read()
            if (
                latest is None or latest["status"] != "ACTIVE" or latest["phase"] != U3
                or latest["transaction_id_sha256"] != document["transaction_id_sha256"]
                or _read_prepare_authority(store, latest) != grant
                or self.capture_start_binding(latest) != binding
            ):
                raise UpdaterV2Error("ha_usb_prepare_authority_drift")
            _retire_owned_candidate_archive(store, latest, Path(grant["target_source"]))
            ready = record_target_ready(latest, target=target, predecessor=predecessor)
            store.write({**ready, **signed_binding})
            return "READY_TO_INSTALL"

    def install_requested(self, store: HaUsbStateStore) -> str:
        document = store.read()
        if (
            document is None or document["status"] != "ACTIVE"
            or document["phase"] not in {U5, U6} or "predecessor_start" in document
            or document["recovery_required"] or document.get("usb_binding_mode") != "existing_filesystem"
        ):
            return "NO_ADMITTED_INSTALL_REQUEST"

        def configure(current: dict[str, Any]):
            if (
                current["transaction_id_sha256"] != document["transaction_id_sha256"]
                or current.get("usb_binding_mode") != "existing_filesystem"
            ):
                raise UpdaterV2Error("ha_usb_install_worker_not_admitted")
            return self._install_worker_inputs(store, current)

        result = HaPredecessorRecovery(store, self, self).install_requested(configure)
        if result["status"] == "COMMITTED":
            from n3w_t1_core_updater_product_intent import ProductIntents
            from n3w_t1_core_updater_v2_state import V2StateStore

            ProductIntents(V2StateStore(store.root)).reconcile_committed_ha(self)
        return result["status"]

    def _install_worker_inputs(
        self, store: HaUsbStateStore, document: dict[str, Any],
    ) -> tuple[HaMountedInstallMaterialVerifier, HaMountedBackupProvider, Callable[[dict[str, Any]], str]]:
        grant = _read_install_authority(store, document)
        authorization_sha256 = sha256_bytes(grant["authorization_id"].encode("utf-8"))
        media = self.mounted_recovery_provider(store, document, require_original=True)
        image_storage = Path(self._run(("docker", "info", "--format", "{{.DockerRootDir}}")).stdout.decode().strip())
        if not image_storage.is_absolute():
            raise UpdaterV2Error("ha_usb_install_image_storage_invalid")

        signed_snapshot: dict[str, Any] | None = None

        def authorize(current: dict[str, Any]) -> str:
            if (
                _read_install_authority(store, current) != grant or current["authorization_consumed"]
                or store.was_authorization_consumed(authorization_sha256)
                or ("predecessor_start" in current
                    and current["predecessor_start"]["launch_sha256"] != grant["launch_sha256"])
            ):
                raise UpdaterV2Error("ha_usb_install_authority_changed")
            if "predecessor_start" in current:
                _require_signed_predecessor(current, current["predecessor_start"])
                if signed_snapshot is None:
                    raise UpdaterV2Error("signed_release_ha_preparation_drift")
                # Archive and launch authority are rechecked by the locked worker.
                # Check signatures and expiry again even after the writers stop.
                target, admission = signed_inputs(current, snapshot=signed_snapshot)
                release = admission.verify_prepared_metadata(target)
                require_unexpired(release.expires_at_unix)
            return grant["authorization_id"]

        def signed_inputs(
            current: dict[str, Any], *, snapshot: dict[str, Any],
        ) -> tuple[ComponentTarget, LocalComponentInstall]:
            target, admission = self._signed_release_inputs(store, current, snapshot=snapshot)
            if (
                current.get("signed_release") != asdict(admission.prepared)
                or current.get("signed_prepare_sha256") != admission.transaction_id
                or admission.prepared.release_id != current["target_manifest_identity"]["release_identity"]
            ):
                raise UpdaterV2Error("signed_release_ha_preparation_drift")
            return target, admission

        def verify_pre_stop_release(
            current: dict[str, Any], proof: HaInstallMaterials, archive: BinaryIO,
        ) -> None:
            nonlocal signed_snapshot
            authorize(current)
            snapshot = self.inspect_v2()
            target, admission = signed_inputs(current, snapshot=snapshot)
            tx_id = current["transaction_id_sha256"]
            authority = InstallAuthorization(
                tx_id, admission.prepared, authorization_sha256, grant["expires_at_unix"], False,
            )
            admission.verify_install_stream(
                target, archive, transaction_id=tx_id, intent=authorization_sha256, authority=authority,
                recovery_ready=proof.production_prestate_exact, capacity_ready=proof.capacity.capacity_pass,
            )
            signed_snapshot = snapshot

        materials = HaMountedInstallMaterialVerifier(
            mountpoint=media.mountpoint, internal_storage=store.root, image_storage=image_storage,
            ha_data_root=self.ha_data_root,
            verify_prestate=lambda current: self._verify_install_prestate(current, grant["launch_sha256"]),
            verify_pre_stop_release=verify_pre_stop_release,
        )
        return materials, media, authorize

    def _verify_install_prestate(self, document: dict[str, Any], expected_launch: str) -> bool:
        binding, origins = self._restart_binding()
        _require_signed_predecessor(document, binding)
        if (
            binding["launch_sha256"] != expected_launch
            or binding["images"]["homeassistant"]["reference"] != document["current_image_ref"]
            or self.image_binding_modes_v2()["homeassistant"] != "dynamic"
            or origins["homeassistant"]["/config"] != str(self.ha_data_root.resolve(strict=True))
        ):
            return False
        counts = self._check_running_predecessor(binding, origins)
        if "predecessor_start" in document:
            return (
                binding == document["predecessor_start"] and counts["manager"] == counts["homeassistant"] == 0
                and self.rollback_writers_quiesced()
            )
        if not all(counts.values()) or self._systemctl("is-active", SERVICES_UNIT) != "active":
            return False
        old = binding["images"]["homeassistant"]
        image = self._release_image(old["runtime_id"])
        if image is None or not _exclusive_image_references(image, old["reference"]):
            raise UpdaterV2Error("ha_usb_release_predecessor_exclusive_reference_unverified")
        return True

    def verify_predecessor_health(self, document: dict[str, Any]) -> None:
        live, origins = self._restart_binding()
        if live != document["predecessor_start"]:
            raise UpdaterError("ha_usb_predecessor_launch_binding_drift")
        self._verify_rollback_health(live, origins, document)

    def _restart_binding(
        self, *, published: dict[str, Any] | None = None, replacement: tuple[str, str] | None = None,
        missing_predecessor: dict[str, str] | None = None,
    ) -> tuple[dict[str, Any], dict[str, dict[str, str]]]:
        self._activation_env()
        self._service_unit()
        if self._run(
            ("systemctl", "show", "--property=NeedDaemonReload", "--value", SERVICES_UNIT)
        ).stdout.strip() != b"no":
            raise UpdaterError("ha_usb_predecessor_service_configuration_unloaded")
        unit = self._run(("systemctl", "cat", SERVICES_UNIT)).stdout
        compose = self.render_compose()
        references, modes = self._image_binding_authority_v2(compose)
        if replacement is not None:
            expected, predecessor = replacement
            if references["homeassistant"] != expected or modes.get("homeassistant") != "dynamic":
                raise UpdaterError("ha_usb_rollback_compose_binding_drift")
            compose = copy.deepcopy(compose)
            compose["services"]["homeassistant"]["image"] = predecessor
            expected_version = homeassistant_image_version(expected)
            predecessor_version = homeassistant_image_version(predecessor)
            if expected_version is None or predecessor_version is None:
                raise UpdaterError("ha_usb_rollback_homeassistant_version_binding_invalid")
            for service in compose["services"].values():
                environment = service.get("environment")
                if (
                    isinstance(environment, dict)
                    and HA_OTA_INSTALLED_VERSION_KEY in environment
                ):
                    if environment[HA_OTA_INSTALLED_VERSION_KEY] != expected_version:
                        raise UpdaterError("ha_usb_rollback_ota_version_binding_drift")
                    environment[HA_OTA_INSTALLED_VERSION_KEY] = predecessor_version
            references = {**references, "homeassistant": predecessor}
        images = {}
        for name, reference in references.items():
            if compose["services"][name].get("pull_policy") != "never":
                raise UpdaterError("ha_usb_predecessor_image_pull_allowed")
            if name in PROTECTED_BINDS and compose["services"][name].get("restart", "no") != "no":
                raise UpdaterError("ha_usb_unguarded_container_restart_enabled")
            runtime_id = self.image_id(reference)
            if (
                runtime_id is None and name == "homeassistant" and missing_predecessor is not None
                and reference == missing_predecessor["reference"]
            ):
                runtime_id = missing_predecessor["runtime_id"]
            if runtime_id is None:
                raise UpdaterError("ha_usb_predecessor_local_image_missing")
            images[name] = {"reference": reference, "runtime_id": runtime_id}

        protected = {}
        origins = {}
        for name, targets in PROTECTED_BINDS.items():
            paths = {}
            for mount in compose["services"][name].get("volumes", []):
                target = mount.get("target")
                if target not in targets:
                    continue
                raw_source = mount.get("source")
                if mount.get("type") != "bind" or not isinstance(raw_source, str):
                    raise UpdaterError("ha_usb_predecessor_protected_bind_invalid")
                source = Path(raw_source)
                if target in paths or not source.is_absolute() or not source.is_dir():
                    raise UpdaterError("ha_usb_predecessor_protected_bind_invalid")
                real_source = source.resolve(strict=True)
                inode = real_source.stat().st_ino
                filesystem = os.statvfs(real_source).f_fsid
                if name == "homeassistant" and published is not None:
                    if (
                        real_source != self.ha_data_root.resolve(strict=True)
                        or filesystem != published["filesystem_id"]
                        or inode != published["staged_inode"]
                    ):
                        raise UpdaterError("ha_usb_rollback_published_data_binding_drift")
                    # Compare the complete frozen launch contract with only the proven inode exchange normalized.
                    inode = published["original_inode"]
                paths[target] = (str(real_source), inode, filesystem)
            if paths.keys() != targets:
                raise UpdaterError("ha_usb_predecessor_protected_bind_missing")
            protected[name] = paths
            origins[name] = {target: value[0] for target, value in paths.items()}

        launch = {
            "compose": compose,
            "unit_sha256": sha256_bytes(unit),
            "protected": protected,
        }
        binding = {"launch_sha256": sha256_bytes(canonical(launch)), "images": images}
        return binding, origins

    def _check_running_predecessor(
        self, binding: dict[str, Any], origins: dict[str, dict[str, str]],
        *, observed: dict[str, dict[str, Any]] | None = None,
    ) -> dict[str, int]:
        counts = {name: self._running_count(name) for name in COMPONENTS}
        if counts["broker"] != 1 or any(count > 1 for count in counts.values()):
            raise UpdaterError("ha_usb_predecessor_service_count_invalid")
        for name, count in counts.items():
            if count == 1:
                runtime = self._runtime(name)
                if binding["images"][name] != {
                    "reference": runtime["image_ref"],
                    "runtime_id": runtime["image_id"],
                }:
                    raise UpdaterError("ha_usb_predecessor_running_image_drift")
                if name in origins:
                    self._check_protected_mounts(runtime["container_id"], origins[name])
                if observed is not None:
                    observed[name] = runtime
        return counts

    def _check_protected_mounts(self, container_id: str, origins: dict[str, str]) -> None:
        raw = self._run(
            ("docker", "inspect", "--format", "{{json .Mounts}}", container_id)
        ).stdout
        mounts = json.loads(raw)
        if not isinstance(mounts, list) or not all(isinstance(m, dict) for m in mounts):
            raise UpdaterError("ha_usb_predecessor_running_mounts_invalid")
        for target, source in origins.items():
            matches = [m for m in mounts if m.get("Destination") == target]
            if len(matches) != 1:
                raise UpdaterError("ha_usb_predecessor_running_mount_drift")
            mount = matches[0]
            raw_source = mount.get("Source")
            if (
                mount.get("Type") != "bind"
                or mount.get("RW") is not True
                or not isinstance(raw_source, str)
                or str(Path(raw_source).resolve(strict=True)) != source
            ):
                raise UpdaterError("ha_usb_predecessor_running_mount_drift")

    def capture_start_binding(self, transaction: dict[str, Any]) -> dict[str, Any]:
        self.require_recovery_install()
        binding, origins = self._restart_binding()
        expected_runtime_id = transaction.get("current_image_identity", {}).get(
            "runtime_image_id", binding["images"]["homeassistant"]["runtime_id"],
        )
        if (
            binding["images"]["homeassistant"]["reference"]
            != transaction["current_image_ref"]
            or expected_runtime_id != binding["images"]["homeassistant"]["runtime_id"]
            or origins["homeassistant"]["/config"] != str(self.ha_data_root.resolve(strict=True))
            or self._systemctl("is-active", SERVICES_UNIT) != "active"
            or not all(self._check_running_predecessor(binding, origins).values())
        ):
            raise UpdaterError("ha_usb_predecessor_start_binding_unavailable")
        return binding

    def quiesce_for_backup(self) -> None:
        self.stop_services()

    def start_predecessor_if_needed(self, binding: dict[str, Any]) -> None:
        live_binding, origins = self._restart_binding()
        if live_binding != binding:
            raise UpdaterError("ha_usb_predecessor_launch_binding_drift")
        self._check_running_predecessor(binding, origins)
        owner = self._systemctl("is-active", SERVICES_UNIT)
        if owner in {"active", "activating"}:
            return
        if owner not in {"inactive", "failed"}:
            raise UpdaterError("ha_usb_predecessor_service_state_unresolved")
        self._run(("systemctl", "start", SERVICES_UNIT), timeout=180)

    def require_rollback_boot_guard(self) -> None:
        raw = self._run(("systemctl", "cat", SERVICES_UNIT)).stdout.decode()
        if BOOT_CONDITION not in raw.splitlines() or self._run(
            ("systemctl", "show", "--property=NeedDaemonReload", "--value", SERVICES_UNIT)
        ).stdout.strip() != b"no":
            raise UpdaterError("ha_usb_rollback_boot_guard_unavailable")

    def require_recovery_install(self) -> None:
        self.require_rollback_boot_guard()
        for unit, command in (
            (RECOVERY_STARTUP_UNIT, f"ExecStart={RECOVERY_COMMAND}"),
            (RECOVERY_RETRY_UNIT, f"ExecStart={RECOVERY_COMMAND} --resume-pending"),
        ):
            raw = self._run(("systemctl", "cat", unit)).stdout.decode()
            starts = [line.strip() for line in raw.splitlines() if line.strip().startswith("ExecStart=")]
            if (
                starts != [command]
                or "ConditionPathExists=|/var/lib/n3w-t1-core-updater/homeassistant-usb-upgrade.json"
                not in raw.splitlines()
                or self._run(
                    ("systemctl", "show", "--property=NeedDaemonReload", "--value", unit)
                ).stdout.strip() != b"no"
            ):
                raise UpdaterError("ha_usb_recovery_unit_unavailable")
        if (
            self._systemctl("is-enabled", RECOVERY_STARTUP_UNIT) != "enabled"
            or self._systemctl("is-enabled", RECOVERY_TIMER) != "enabled"
            or self._systemctl("is-active", RECOVERY_TIMER) != "active"
        ):
            raise UpdaterError("ha_usb_recovery_timer_not_armed")
        help_text = self._run(("/usr/bin/python3", "-I", RECOVERY_ARCHIVE, "--help"), timeout=10).stdout
        if not all(option in help_text for option in (b"--check-application-start", b"--resume-pending")):
            raise UpdaterError("ha_usb_recovery_program_unavailable")

    def rollback_writers_quiesced(self) -> bool:
        return (
            self._systemctl("is-active", SERVICES_UNIT) in {"inactive", "failed"}
            and self._running_count("manager") == 0
            and self._running_count("homeassistant") == 0
        )

    def image_document(self, image_id: str) -> dict[str, Any] | None:
        """Read by immutable local ID, never by a potentially retagged service reference."""
        return self._release_image(image_id)

    def _release_image(self, reference: str) -> dict[str, Any] | None:
        observation = observe_docker_image(reference, runner=lambda argv, **kwargs: self._run(
            argv, timeout=kwargs["timeout"], check=False,
        ))
        if observation.status == "AVAILABLE" and observation.document is not None:
            return observation.document
        if observation.status == "NOT_FOUND":
            return None
        raise UpdaterError("ha_usb_release_image_observation_unavailable")

    def observe_predecessor_released(self, document: dict[str, Any]) -> bool:
        old = document["predecessor_start"]["images"]["homeassistant"]
        target = self._release_image(document["target_image_ref"])
        if target is not None:
            proof = document.get("target_load_identity")
            if proof is None:
                raise UpdaterError("ha_usb_release_target_image_already_present")
            observed_id = self._verify_target_image(document, identity_from_dict(proof), target)
            if document.get("target_loaded_image_id", observed_id) != observed_id:
                raise UpdaterError("ha_usb_target_image_runtime_drift")
        tagged = self._release_image(old["reference"])
        by_id = self._release_image(old["runtime_id"])
        if tagged is None and by_id is None:
            listed = self._run(("docker", "image", "ls", "--all", "--no-trunc", "--quiet"), timeout=30).stdout
            counts = self._check_running_predecessor(document["predecessor_start"], {})
            if (
                old["runtime_id"] in listed.decode().split() or self.component_container_residue("homeassistant")
                or counts["homeassistant"] or counts["manager"]
            ):
                raise UpdaterError("ha_usb_release_image_absence_unconfirmed")
            return True
        if tagged is None or by_id is None or any(
            image.get("Id") != old["runtime_id"] for image in (tagged, by_id)
        ):
            raise UpdaterError("ha_usb_release_predecessor_image_binding_drift")
        return False

    def _verify_original_launch(
        self, document: dict[str, Any], *, allow_target_binding: bool,
    ) -> tuple[dict[str, Any], dict[str, dict[str, str]]]:
        expected = document["predecessor_start"]
        old = expected["images"]["homeassistant"]
        missing = old if self._release_image(old["reference"]) is None else None
        binding, origins = self._restart_binding(
            replacement=self._target_replacement(document) if allow_target_binding else None,
            missing_predecessor=missing,
        )
        if binding != expected:
            raise UpdaterError("ha_usb_predecessor_launch_binding_drift")
        return binding, origins

    def _target_replacement(self, document: dict[str, Any]) -> tuple[str, str] | None:
        target = document["target_image_ref"]
        if self.image_bindings_v2()["homeassistant"] == target:
            return target, document["current_image_ref"]
        return None

    def restore_untouched_launch_binding(self, document: dict[str, Any]) -> None:
        replacement = self._target_replacement(document)
        if replacement is not None:
            if not self.rollback_writers_quiesced():
                raise UpdaterError("ha_usb_rollback_application_not_quiesced")
            self.verify_untouched_release_launch(document)
            self.rewrite_component_image("homeassistant", *replacement)

    def check_cutover_target_start(
        self, document: dict[str, Any],
    ) -> tuple[dict[str, Any], dict[str, dict[str, str]]]:
        if self._target_replacement(document) is None:
            raise UpdaterError("ha_usb_target_launch_binding_missing")
        binding, origins = self._verify_original_launch(document, allow_target_binding=True)
        target = document["target_image_ref"]
        image_id = self._verify_target_image(
            document, identity_from_dict(document["target_load_identity"]), self._release_image(target),
        )
        if image_id != document["target_loaded_image_id"]:
            raise UpdaterError("ha_usb_target_image_runtime_drift")
        binding["images"]["homeassistant"] = {"reference": target, "runtime_id": image_id}
        return binding, origins

    def bind_cutover_target(self, document: dict[str, Any]) -> None:
        self.require_rollback_boot_guard()
        if (
            not self.rollback_writers_quiesced() or not self.observe_predecessor_released(document)
            or self.image_binding_modes_v2()["homeassistant"] != "dynamic"
        ):
            raise UpdaterError("ha_usb_target_activation_prestate_changed")
        self.verify_untouched_release_launch(document)
        self.rewrite_component_image("homeassistant", document["current_image_ref"], document["target_image_ref"])
        self.check_cutover_target_start(document)

    def start_cutover_target(self) -> None:
        self._run(("systemctl", "start", SERVICES_UNIT), timeout=180)

    def verify_cutover_target_started(self, document: dict[str, Any]) -> None:
        binding, origins = self.check_cutover_target_start(document)
        deadline = time.monotonic() + DEFAULT_SERVICES_READINESS_TIMEOUT_SECONDS
        while time.monotonic() < deadline:
            if self._systemctl("is-active", SERVICES_UNIT) == "active" and all(
                self._check_running_predecessor(binding, origins).values()
            ):
                self.check_cutover_target_start(document)
                return
            time.sleep(2)
        raise UpdaterError("ha_usb_target_start_not_observed")

    def target_acceptance_runtime(self, document: dict[str, Any]) -> str:
        binding, origins = self.check_cutover_target_start(document)
        observed: dict[str, dict[str, Any]] = {}
        if self._systemctl("is-active", SERVICES_UNIT) != "active" or not all(
            self._check_running_predecessor(binding, origins, observed=observed).values()
        ):
            raise UpdaterError("ha_usb_target_acceptance_runtime_unavailable")
        instances = {
            name: [runtime[key] for key in ("container_id", "started_at", "restart_count", "runtime_contract_sha256")]
            for name, runtime in observed.items()
        }
        return sha256_bytes(canonical({
            "boot_id": Path("/proc/sys/kernel/random/boot_id").read_text().strip(),
            "binding": binding,
            "instances": instances,
        }))

    def verify_untouched_release_launch(self, document: dict[str, Any]) -> None:
        binding, origins = self._verify_original_launch(
            document, allow_target_binding=document.get("target_activation") == TARGET_BINDING,
        )
        self._check_running_predecessor(binding, origins)

    def load_cutover_target(
        self, document: dict[str, Any], media: HaDataRestoreProvider,
        record_load_intent: Callable[[PortableImageIdentity], None],
    ) -> str:
        if (
            document["phase"] != U10 or document.get("predecessor_release_observed") is not True
            or "target_load_identity" in document or not destructive_cutover_allowed(document)
            or not self.rollback_writers_quiesced() or not self.observe_predecessor_released(document)
        ):
            raise UpdaterError("ha_usb_target_image_load_not_admitted")
        self.require_rollback_boot_guard()
        self.verify_untouched_release_launch(document)

        def load_with_intent(source: BinaryIO, identity: PortableImageIdentity) -> None:
            if not self.rollback_writers_quiesced() or not self.observe_predecessor_released(document):
                raise UpdaterError("ha_usb_target_image_load_prestate_changed")
            record_load_intent(identity)
            self._load_ha_image(source)

        identity = media.load_target_image(load_with_intent)
        return self._verify_target_image(document, identity, self._release_image(document["target_image_ref"]))

    @staticmethod
    def _verify_target_image(
        document: dict[str, Any], identity: PortableImageIdentity, image: dict[str, Any] | None,
    ) -> str:
        if image is None:
            raise UpdaterError("ha_usb_target_loaded_image_unconfirmed")
        verdict = verify_runtime_document(identity, image)
        image_id = verdict.runtime_image_id
        if (
            verdict.status != "VERIFIED" or image_id is None or IMAGE_ID.fullmatch(image_id) is None
            or image_id == document["predecessor_start"]["images"]["homeassistant"]["runtime_id"]
        ):
            raise UpdaterError("ha_usb_target_image_runtime_drift")
        return image_id

    def capture_predecessor_release(self, document: dict[str, Any]) -> HaPredecessorRelease:
        self.require_rollback_boot_guard()
        if self.image_binding_modes_v2()["homeassistant"] != "dynamic":
            raise UpdaterError("ha_usb_target_dynamic_binding_required")
        binding, origins = self._restart_binding()
        if binding != document["predecessor_start"] or not self.rollback_writers_quiesced():
            raise UpdaterError("ha_usb_release_predecessor_launch_drift")
        self._check_running_predecessor(binding, origins)
        old = binding["images"]["homeassistant"]
        image = self._release_image(old["runtime_id"])
        if (
            image is None or self.observe_predecessor_released(document)
            or not _exclusive_image_references(image, old["reference"])
        ):
            raise UpdaterError("ha_usb_release_predecessor_exclusive_reference_unverified")
        residue = self.component_container_residue("homeassistant")
        if len(residue) > 1:
            raise UpdaterError("ha_usb_release_predecessor_container_ambiguous")
        container_id = None
        if residue:
            container = residue[0]
            container_id = container["container_id"]
            if (
                SHA256.fullmatch(container_id) is None or container["status"] != "exited"
                or (container["image_ref"], container["image_id"]) != (old["reference"], old["runtime_id"])
            ):
                raise UpdaterError("ha_usb_release_predecessor_container_drift")
            self._check_protected_mounts(container_id, origins["homeassistant"])
        users = self._run((
            "docker", "ps", "--all", "--no-trunc", "--quiet", "--filter", f'ancestor={old["runtime_id"]}',
        ), timeout=30).stdout.decode().split()
        if users != ([container_id] if container_id is not None else []):
            raise UpdaterError("ha_usb_release_predecessor_has_other_users")
        return HaPredecessorRelease(container_id)

    def release_exact_predecessor(self, document: dict[str, Any]) -> None:
        if (
            document["phase"] != U9 or "predecessor_release_intent" not in document
            or not destructive_cutover_allowed(document)
        ):
            raise UpdaterError("ha_usb_release_action_not_admitted")
        candidate = self.capture_predecessor_release(document)
        if candidate.container_id != document["predecessor_release_intent"]["container_id"]:
            raise UpdaterError("ha_usb_release_predecessor_container_drift")
        if candidate.container_id is not None:
            self._run(("docker", "container", "rm", candidate.container_id), timeout=120)
        if self.capture_predecessor_release(document).container_id is not None:
            raise UpdaterError("ha_usb_release_predecessor_container_still_present")
        exact_id = document["predecessor_start"]["images"]["homeassistant"]["runtime_id"]
        self._run(("docker", "image", "rm", "--no-prune", exact_id), timeout=300)

    def quiesce_for_data_restore(self, document: dict[str, Any]) -> None:
        before = document["predecessor_start"]["images"]["broker"]
        if self._running_count("broker") != 1:
            raise UpdaterError("ha_usb_rollback_broker_unavailable")
        broker = self._runtime("broker")
        if (broker["image_ref"], broker["image_id"]) != (before["reference"], before["runtime_id"]):
            raise UpdaterError("ha_usb_rollback_broker_binding_drift")
        if not self.rollback_writers_quiesced():
            self.stop_services()
        if not self.rollback_writers_quiesced():
            raise UpdaterError("ha_usb_rollback_application_not_quiesced")
        if "predecessor_release_intent" in document and "ha_data_restore" not in document:
            self._verify_original_launch(document, allow_target_binding=True)

    def _rollback_target_image(self, document: dict[str, Any]) -> dict[str, Any] | None:
        reference = document["target_image_ref"]
        image = self._release_image(reference)
        proof = document.get("target_load_identity")
        recorded_id = document.get("target_release_image_id") or document.get("target_loaded_image_id")
        if image is None:
            if recorded_id is not None:
                return self._release_image(recorded_id)
            if proof is not None and self._release_image(identity_from_dict(proof).config_digest) is not None:
                raise UpdaterError("ha_usb_rollback_untagged_target_ownership_unverified")
        return image

    def capture_rollback_target(self, document: dict[str, Any]) -> str | None:
        image = self._rollback_target_image(document)
        if image is None:
            return None
        proof = document.get("target_load_identity")
        if proof is None:
            raise UpdaterError("ha_usb_rollback_target_ownership_unverified")
        reference = document["target_image_ref"]
        image_id = self._verify_target_image(document, identity_from_dict(proof), image)
        if (
            document.get("target_loaded_image_id", image_id) != image_id
            or not _exclusive_image_references(image, reference, allow_untagged=True)
        ):
            raise UpdaterError("ha_usb_rollback_target_exclusive_reference_unverified")
        return image_id

    def release_rollback_target(self, document: dict[str, Any]) -> None:
        if (
            document.get("target_release_step") != "INTENT" or document.get("recovery_required") is not True
            or document.get("predecessor_release_observed") is not True
            or not self.rollback_writers_quiesced()
        ):
            raise UpdaterError("ha_usb_rollback_target_release_not_admitted")
        image_id = self.capture_rollback_target(document)
        if image_id is None:
            return
        if image_id != document["target_release_image_id"]:
            raise UpdaterError("ha_usb_rollback_target_release_identity_drift")
        reference = document["target_image_ref"]
        residue = self.component_container_residue("homeassistant")
        if len(residue) > 1:
            raise UpdaterError("ha_usb_rollback_target_container_ambiguous")
        containers = []
        if residue:
            container = residue[0]
            container_id = container["container_id"]
            if (
                SHA256.fullmatch(container_id) is None or container["status"] not in {"created", "exited"}
                or (container["image_ref"], container["image_id"]) != (reference, image_id)
            ):
                raise UpdaterError("ha_usb_rollback_target_container_drift")
            self._check_protected_mounts(container_id, {"/config": str(self.ha_data_root)})
            containers.append(container_id)
        users = self._run((
            "docker", "ps", "--all", "--no-trunc", "--quiet", "--filter", f"ancestor={image_id}",
        ), timeout=30).stdout.decode().split()
        if users != containers or not self.rollback_writers_quiesced():
            raise UpdaterError("ha_usb_rollback_target_has_other_users")
        if containers:
            self._run(("docker", "container", "rm", containers[0]), timeout=120)
        if (
            not self.rollback_writers_quiesced()
            or self.capture_rollback_target(document) != image_id
        ):
            raise UpdaterError("ha_usb_rollback_target_release_prestate_changed")
        self._run(("docker", "image", "rm", "--no-prune", image_id), timeout=300)
        if self._rollback_target_image(document) is not None or self._release_image(image_id) is not None:
            raise UpdaterError("ha_usb_rollback_target_release_not_observed")

    def _verify_published_launch(
        self, document: dict[str, Any], *, replacement: tuple[str, str] | None = None,
    ) -> tuple[dict[str, Any], dict[str, dict[str, str]]]:
        journal = document["ha_data_restore"]
        if journal["step"] != "PUBLISHED":
            raise UpdaterError("ha_usb_rollback_data_not_published")
        binding, origins = self._restart_binding(published=journal, replacement=replacement)
        if binding != document["predecessor_start"]:
            raise UpdaterError("ha_usb_predecessor_launch_binding_drift")
        return binding, origins

    def check_rollback_application_start(self, document: dict[str, Any]) -> None:
        self._verify_published_launch(document)
        value = document["ha_data_restore"].get("predecessor_load_identity")
        if value is not None:
            self._verify_loaded_predecessor(document, identity_from_dict(value))

    def _predecessor_image_absent(self, reference: str) -> bool:
        return self._release_image(reference) is None

    @staticmethod
    def _load_ha_image(source: BinaryIO) -> None:
        with subprocess.Popen(
            ("docker", "image", "load", "--quiet"), stdin=subprocess.PIPE,
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
        ) as process:
            assert process.stdin is not None
            timeout = threading.Timer(IMAGE_LOAD_TIMEOUT_SECONDS, process.kill)
            timeout.start()
            try:
                with process.stdin as sink:
                    shutil.copyfileobj(source, sink, length=1024 * 1024)
                if process.wait() != 0:
                    raise UpdaterError("ha_usb_image_load_failed")
            finally:
                timeout.cancel()
                if process.poll() is None:
                    process.kill()

    def ensure_rollback_predecessor(
        self, document: dict[str, Any], original_media: Callable[[], HaDataRestoreProvider],
        record_load_intent: Callable[[PortableImageIdentity], None],
    ) -> None:
        binding = document["predecessor_start"]["images"]["homeassistant"]
        reference, expected_id = binding["reference"], binding["runtime_id"]
        local_id = self.image_id(reference)
        if "recovery_workspace_bytes" in document.get("predecessor_release_admission", {}) and (
            document.get("target_release_step") != "RELEASED" or self._rollback_target_image(document) is not None
        ):
            raise UpdaterError("ha_usb_rollback_target_release_not_observed")
        if local_id == expected_id:
            value = document.get("predecessor_reload_identity") or document.get("ha_data_restore", {}).get("predecessor_load_identity")
            if value is not None:
                self._verify_loaded_predecessor(document, identity_from_dict(value))
            return
        if local_id is not None:
            raise UpdaterError("ha_usb_rollback_predecessor_image_tag_drift")
        if not self._predecessor_image_absent(reference):
            raise UpdaterError("ha_usb_rollback_predecessor_image_lookup_unavailable")
        if not self.rollback_writers_quiesced():
            raise UpdaterError("ha_usb_rollback_image_load_writers_not_quiesced")
        def load_with_intent(source: BinaryIO, identity: PortableImageIdentity) -> None:
            record_load_intent(identity)
            self._load_ha_image(source)

        identity = original_media().load_predecessor_image(load_with_intent)
        self._verify_loaded_predecessor(document, identity)

    def _verify_loaded_predecessor(self, document: dict[str, Any], identity: PortableImageIdentity) -> None:
        binding = document["predecessor_start"]["images"]["homeassistant"]
        loaded = self._image_document(binding["reference"])
        if loaded is None:
            raise UpdaterError("ha_usb_rollback_predecessor_image_load_unconfirmed")
        verdict = verify_runtime_document(identity, loaded)
        if verdict.status != "VERIFIED" or verdict.runtime_image_id != binding["runtime_id"]:
            raise UpdaterError("ha_usb_rollback_predecessor_loaded_image_drift")

    def resume_published_predecessor(self, document: dict[str, Any]) -> None:
        observed = self.image_bindings_v2()["homeassistant"]
        predecessor, target = document["current_image_ref"], document["target_image_ref"]
        if observed == target:
            self._verify_published_launch(document, replacement=(target, predecessor))
            if not self.rollback_writers_quiesced():
                raise UpdaterError("ha_usb_rollback_published_data_may_have_target_writes")
            self.rewrite_component_image("homeassistant", target, predecessor)
        self.start_published_predecessor_if_needed(document)

    def start_published_predecessor_if_needed(self, document: dict[str, Any]) -> None:
        binding, origins = self._verify_published_launch(document)
        counts = self._check_running_predecessor(binding, origins)
        owner = self._systemctl("is-active", SERVICES_UNIT)
        if owner in {"active", "activating"}:
            return
        if owner not in {"inactive", "failed"} or counts["manager"] or counts["homeassistant"]:
            raise UpdaterError("ha_usb_predecessor_service_state_unresolved")
        self._run(("systemctl", "start", SERVICES_UNIT), timeout=180)

    def verify_published_predecessor_health(self, document: dict[str, Any]) -> None:
        binding, origins = self._verify_published_launch(document)
        self._verify_rollback_health(binding, origins, document)

    def verify_resident_predecessor_health(self, document: dict[str, Any]) -> None:
        binding, origins = self._restart_binding()
        if binding != document["predecessor_start"]:
            raise UpdaterError("ha_usb_predecessor_launch_binding_drift")
        self._verify_rollback_health(binding, origins, document)

    @staticmethod
    def _verify_restored_data(document: dict[str, Any], origins: dict[str, dict[str, str]]) -> None:
        sample = document.get("target_acceptance", {}).get("data_sample")
        if sample is None:
            return
        verdict = _protected_data_evidence(origins).compare(sample)
        if verdict == "PROVEN_FAIL":
            raise UpdaterError("ha_usb_rollback_protected_data_drift")
        if verdict != "PASS":
            raise HaRecoveryProtectedDataPending("ha_usb_rollback_protected_data_evidence_pending")

    def _verify_recovered_monitoring(self, document: dict[str, Any], origins: dict[str, dict[str, str]]) -> None:
        state = document.get("target_acceptance", {})
        if "monitoring_method" not in state:
            return
        monitoring = self._monitoring_evidence(origins)
        evidence = monitoring.observe(document, fallback=False)
        if evidence.verdict == "EVIDENCE_UNAVAILABLE" and monitoring_self_test_qualified(state):
            evidence = monitoring.run_self_test()
        if evidence.verdict != "PASS":
            # The recovery journal stays published. The retry worker checks
            # the running predecessor without applying the restore again.
            raise HaRecoveryMonitoringPending("ha_usb_rollback_monitoring_evidence_pending")

    def _verify_rollback_health(
        self, binding: dict[str, Any], origins: dict[str, dict[str, str]], document: dict[str, Any],
    ) -> None:
        # Existing records without a frozen monitoring method still use their original checks.
        legacy = "monitoring_method" not in document.get("target_acceptance", {})
        if (
            self._systemctl("is-active", SERVICES_UNIT) != "active"
            or not all(self._check_running_predecessor(binding, origins).values())
            or (legacy and (
                self._homeassistant_http_status(allow_unavailable=True) not in {200, 401}
                or not all(self._mqtt_authenticated(name) for name in ("manager", "homeassistant"))
            ))
        ):
            raise HaRecoveryPredecessorHealthPending("ha_usb_rollback_predecessor_health_pending")
        self._verify_restored_data(document, origins)
        self._verify_recovered_monitoring(document, origins)

    def _original_mountpoint(self, uuid: str) -> Path:
        result = self._run((
            "findmnt", "--list", "--json", "--source", f"UUID={uuid}", "--output", "TARGET",
        ), timeout=10, check=False)
        if result.returncode == 1:
            raise HaRecoveryMediaRequired("ha_usb_rollback_original_mount_required")
        if result.returncode:
            raise UpdaterError("ha_usb_rollback_mount_discovery_failed")
        result_document = json.loads(result.stdout)
        filesystems = result_document.get("filesystems") if isinstance(result_document, dict) else None
        if filesystems == []:
            raise HaRecoveryMediaRequired("ha_usb_rollback_original_mount_required")
        if not isinstance(filesystems, list) or len(filesystems) != 1:
            raise UpdaterError("ha_usb_rollback_mount_discovery_failed")
        filesystem = filesystems[0]
        target = filesystem.get("target") if isinstance(filesystem, dict) else None
        if not isinstance(target, str) or not Path(target).is_absolute():
            raise UpdaterError("ha_usb_rollback_mount_discovery_failed")
        return Path(target)

    def _homeassistant_container_mounts(self) -> list[dict[str, Any]]:
        result = self._run(
            (
                "docker",
                "ps",
                "-aq",
                "--no-trunc",
                "--filter",
                f"label=com.docker.compose.project={PROJECT}",
                "--filter",
                "label=com.docker.compose.service=homeassistant",
            ),
            check=False,
        )
        if result.returncode:
            raise UpdaterV2Error("ha_data_backup_mount_verification_unsupported")
        try:
            raw_ids = result.stdout.decode("utf-8")
        except UnicodeDecodeError as error:
            raise UpdaterV2Error("ha_data_backup_mount_verification_unsupported") from error
        container_ids = [line.strip() for line in raw_ids.splitlines() if line.strip()]
        if (
            len(container_ids) != 1
            or container_ids[0].startswith("-")
            or any(ch.isspace() for ch in container_ids[0])
        ):
            raise UpdaterV2Error("ha_data_backup_mount_verification_unsupported")
        raw = self._run(
            ("docker", "inspect", "--format", "{{json .Mounts}}", container_ids[0])
        ).stdout
        try:
            mounts = json.loads(raw)
        except (UnicodeError, ValueError) as error:
            raise UpdaterV2Error("ha_data_backup_mount_verification_unsupported") from error
        if not isinstance(mounts, list) or not all(isinstance(m, dict) for m in mounts):
            raise UpdaterV2Error("ha_data_backup_mount_verification_unsupported")
        return mounts

    def mounted_recovery_provider(
        self, store: HaUsbStateStore, document: dict[str, Any], *, require_original: bool = False,
    ) -> HaMountedBackupProvider:
        mountpoint = store.root
        if require_original or document.get("ha_data_restore", {}).get("step", "STAGING") == "STAGING":
            mountpoint = self._original_mountpoint(document["usb_filesystem_uuid"])
        return HaMountedBackupProvider(
            store=store, mountpoint=mountpoint, internal_storage=store.root,
            backup=ProtectedHaDataBackup(
                work_root=store.root,
                ha_data_root=self.ha_data_root,
                system_root_key=self.ha_system_root_key,
                product_config=self.ha_product_config,
                extra_configs=self.ha_extra_configs,
                mountinfo_path=self.ha_mountinfo_path,
                container_mounts_provider=self._homeassistant_container_mounts,
                require_container_mounts=True,
            ),
            verify_quiesced=self.rollback_writers_quiesced,
        )

    def _recovery_mount_table(self) -> list[dict[str, Any]]:
        try:
            result = self._run((
                "findmnt", "--kernel", "--list", "--json", "--output", "ID,TARGET,MAJ:MIN,FSTYPE,FSROOT,OPTIONS",
            ), timeout=2)
            document = json.loads(result.stdout)
        except (OSError, UpdaterError, ValueError, subprocess.SubprocessError) as error:
            raise UpdaterError("ha_usb_recovery_mount_observation_unavailable") from error
        rows = document.get("filesystems") if isinstance(document, dict) else None
        if not isinstance(rows, list) or not rows or any(
            not isinstance(row, dict) or not isinstance(row.get("target"), str)
            or not re.fullmatch(r"[1-9][0-9]*", str(row.get("id")))
            for row in rows
        ):
            raise UpdaterError("ha_usb_recovery_mount_observation_unavailable")
        return rows

    @staticmethod
    def _isolated_recovery_mount_namespace() -> bool:
        return not os.path.samestat(os.stat("/proc/self/ns/mnt"), os.stat("/proc/1/ns/mnt"))

    @contextmanager
    def mount_original_for_recovery(
        self, store: HaUsbStateStore, document: dict[str, Any],
    ) -> Iterator[None]:
        if not self._isolated_recovery_mount_namespace():
            raise HaRecoveryMediaRequired("ha_usb_rollback_isolated_mount_required")
        device = bound_usb_device(document["usb_filesystem_uuid"].lower(), store.root)
        if device is None:
            raise HaRecoveryMediaRequired("ha_usb_rollback_original_mount_required")
        name = device.get("name")
        if device.get("fstype") != USB_FILESYSTEM or not isinstance(name, str):
            raise UpdaterError("ha_usb_rollback_original_filesystem_invalid")
        path = Path(name)
        if path.parent != Path("/dev"):
            raise UpdaterError("ha_usb_rollback_original_device_path_invalid")
        metadata = path.lstat()
        if (
            not stat.S_ISBLK(metadata.st_mode)
            or f"{os.major(metadata.st_rdev)}:{os.minor(metadata.st_rdev)}" != device["maj:min"]
        ):
            raise UpdaterError("ha_usb_rollback_original_device_changed")

        # The retry unit isolates this mount from the host. Skip ext4 journal replay.
        mountpoint = Path(tempfile.mkdtemp(prefix="n3w-ha-recovery-", dir="/run"))
        try:
            self._run((
                "mount", "--internal-only", "-t", USB_FILESYSTEM,
                "-o", "ro,noload,nodev,nosuid,noexec", "--", str(path), str(mountpoint),
            ), timeout=10)
        except (OSError, UpdaterError, subprocess.SubprocessError):
            # A timed-out mount can still be present. Preserve the command failure.
            with suppress(OSError):
                mountpoint.rmdir()
            raise

        target = str(mountpoint)
        matching = [row for row in self._recovery_mount_table() if row["target"] == target]
        if len(matching) != 1:
            raise UpdaterError("ha_usb_recovery_mount_unverified")
        mounted = matching[0]
        options = mounted.get("options")
        if (
            mounted.get("maj:min") != device["maj:min"] or mounted.get("fstype") != USB_FILESYSTEM
            or mounted.get("fsroot") != "/" or not isinstance(options, str)
            or not {"ro", "nodev", "nosuid", "noexec"}.issubset(options.split(","))
        ):
            raise UpdaterError("ha_usb_recovery_mount_unverified")
        try:
            yield
        finally:
            current = [row for row in self._recovery_mount_table() if row["target"] == target]
            if current != [mounted]:
                raise UpdaterError("ha_usb_recovery_mount_changed")
            try:
                self._run(("umount", "--", str(mountpoint)), timeout=10)
            except (OSError, UpdaterError, subprocess.SubprocessError) as error:
                raise UpdaterError("ha_usb_recovery_unmount_failed") from error
            if any(
                row["target"] == target or str(row["id"]) == str(mounted["id"])
                for row in self._recovery_mount_table()
            ):
                raise UpdaterError("ha_usb_recovery_unmount_unverified")
            mountpoint.rmdir()


def check_application_start(store: HaUsbStateStore, runtime: LocalHaPredecessorRuntime) -> int:
    # The recovery worker may hold the transaction lock while systemd evaluates this condition.
    document = store.read()
    if document and ha_data_rollback_required(document):
        if (
            document["phase"] == U10 and document.get("target_activation") == TARGET_WRITES_POSSIBLE
            and destructive_cutover_allowed(document)
            and store.take_target_start_permit(document["transaction_id_sha256"])
        ):
            runtime.check_cutover_target_start(document)
            return 0
        if document["status"] != "ACTIVE" or document.get("ha_data_restore", {}).get("step") != "PUBLISHED":
            return 1
        runtime.check_rollback_application_start(document)
    elif document and document["phase"] in {U9, U10} and "predecessor_release_intent" in document:
        if (
            document["status"] != "ACTIVE" or not document["recovery_required"]
        ):
            return 1
        binding, _ = runtime._restart_binding()
        if binding != document["predecessor_start"]:
            return 1
        if "predecessor_reload_identity" in document:
            runtime._verify_loaded_predecessor(document, identity_from_dict(document["predecessor_reload_identity"]))
    return 0


def _dispatch_pending_candidate(store: HaUsbStateStore, runtime: LocalHaPredecessorRuntime) -> str:
    document = store.read()
    if document is None or document["status"] != "ACTIVE" or document["recovery_required"]:
        return "NO_PENDING_RECOVERY"
    capacity_failures = {
        "ha_usb_target_space_insufficient": "target_archive",
        "ha_usb_predecessor_space_insufficient": "predecessor_archive",
    }
    failure = document.get("failure_code")
    if document["phase"] == U3 and failure in capacity_failures:
        operation = capacity_failures[failure]
        events = document.get("usb_capacity_events", [])
        matching = [
            event for event in events
            if event["operation"] == operation and event["capacity_pass"] is False
        ]
        if not matching:
            raise UpdaterV2Error("ha_usb_capacity_block_evidence_missing")
        blocked = matching[-1]
        with store.lock():
            if store.read() != document:
                raise UpdaterV2Error("ha_usb_capacity_block_transaction_drift")
            mountpoint = runtime._original_mountpoint(document["usb_filesystem_uuid"])
            report = measure_preparation_capacity(
                mountpoint, store.root, document["usb_filesystem_uuid"], blocked["required_bytes"],
            )
            if report.capacity_pass is not True:
                return "PREPARE_WAITING_FOR_USB_SPACE"
            document = {
                **document,
                "failure_code": None,
                "updated_at_unix": max(document["updated_at_unix"], int(time.time())),
            }
            store.write(document)
    prepare_authority = store.root / PREPARE_AUTHORITY_FILE
    if document["phase"] in {U1, U2, U3} and prepare_authority.exists():
        raw_authority = _read_authority_file(
            prepare_authority, "ha_usb_prepare_authority_invalid"
        )
        if raw_authority.get("transaction_id_sha256") != document["transaction_id_sha256"]:
            return "PREPARE_WAITING_FOR_AUTHORITY"
        return runtime.prepare_requested(store)
    if (
        document["phase"] in {U5, U6} and "predecessor_start" not in document
        and (store.root / INSTALL_AUTHORITY_FILE).exists()
    ):
        return runtime.install_requested(store)
    if (
        document["phase"] == "U11_TARGET_INSTALLED_STARTED"
        and document.get("target_activation") == TARGET_WRITES_POSSIBLE
        and "target_acceptance" in document
    ):
        state = document["target_acceptance"]
        retry_after = state.get("retry_after_unix")
        if type(retry_after) is int and time.time() < retry_after:
            return "TARGET_ACCEPTANCE_WAITING"
        result = HaPredecessorRecovery(store, runtime, runtime).resume_target_acceptance(
            document["transaction_id_sha256"],
            lambda current: runtime.mounted_recovery_provider(store, current, require_original=True),
        )
        if result["status"] == "COMMITTED":
            return "COMMITTED"
        if result["status"] == "ROLLED_BACK":
            return "ROLLED_BACK"
        return "TARGET_ACCEPTANCE_PENDING"
    return "NO_PENDING_RECOVERY"


def retire_pre_cutover_failure(
    store: HaUsbStateStore,
    runtime: LocalHaPredecessorRuntime,
) -> dict[str, object]:
    """Close a proven no-mutation U4 failure so checker/runtime repair can proceed."""
    authority_path = store.root / INSTALL_AUTHORITY_FILE
    with store.lock():
        document = store.read()
        if document is None:
            raise UpdaterV2Error("ha_usb_pre_cutover_failure_transaction_missing")
        if (
            document["phase"] != U4
            or document.get("failure_code") not in {
                "ha_usb_predecessor_acceptance_baseline_unavailable",
                "ha_usb_install_revalidation_failed",
            }
            or document["recovery_required"]
            or document["authorization_claimed"]
            or document["authorization_consumed"]
            or document.get("authorization_id_sha256") is not None
            or "predecessor_start" in document
        ):
            raise UpdaterV2Error("ha_usb_pre_cutover_failure_retirement_not_admitted")
        if document["status"] not in {"ACTIVE", "ROLLED_BACK"}:
            raise UpdaterV2Error("ha_usb_pre_cutover_failure_retirement_not_admitted")

        binding = runtime.capture_start_binding(document)
        _require_signed_predecessor(document, binding)
        if runtime._release_image(document["target_image_ref"]) is not None:
            raise UpdaterV2Error("ha_usb_pre_cutover_failure_target_image_present")

        if authority_path.exists():
            grant = _read_authority_file(authority_path, "ha_usb_install_authority_invalid")
            _validate_install_authority(grant, document)
            if grant.get("launch_sha256") != binding["launch_sha256"]:
                raise UpdaterV2Error("ha_usb_install_authority_invalid")

        if document["status"] == "ACTIVE":
            document = record_pre_cutover_failure_terminal(document)
            store.write(document)

        if authority_path.exists():
            authority_path.unlink()
            parent = os.open(store.root, os.O_RDONLY | os.O_DIRECTORY)
            try:
                os.fsync(parent)
            finally:
                os.close(parent)

        return {
            "status": "PRE_CUTOVER_FAILURE_RETIRED",
            "transaction_status": document["status"],
            "transaction_phase": document["phase"],
            "failure_code": document["failure_code"],
            "install_authority_present": authority_path.exists(),
            "authorization_claimed": document["authorization_claimed"],
            "authorization_consumed": document["authorization_consumed"],
        }


def maintenance_submit_approved_release(
    store: HaUsbStateStore,
    runtime: LocalHaPredecessorRuntime,
    *,
    action: str,
    release_identity: str,
) -> dict[str, object]:
    """Submit an operator-maintenance intent through the durable HA transaction executor.

    This intentionally bypasses the Manager's user-facing version ordering only.
    Candidate admission, release pinning, transaction persistence, recovery ownership,
    and every destructive install boundary remain unchanged.
    """
    resolver = LocalApprovedHaRelease(
        store.root / RELEASE_PIN,
        IPC_SOCKET.with_name(APPROVED_MANIFEST),
        lambda: runtime._runtime("homeassistant"),
    )
    return HaUsbIpcExecutor(store=store, admission_resolver=resolver).submit(
        action, release_identity,
    )


_GUARD_STOPPED_SERVICES_MARKER = Path("/run/n3wfc4-guard-stopped-services")
_GUARD_BOOT_ID_PATH = Path("/proc/sys/kernel/random/boot_id")
_GUARD_DEFAULT_MAINT_DIR = Path("/var/lib/n3w-t1-maintenance")
_GUARD_DEFAULT_MIN_RETRY_INTERVAL_SECONDS = 20.0
_GUARD_MARKER_MAX_BYTES = 4096
_GUARD_VALID_TARGETS = frozenset({"services", "broker"})
_GUARD_BROKER_AUTH_PROBE = (
    "/usr/local/sbin/n3w-t1-broker-authenticated-readiness",
    "--metadata-file",
    "/opt/greenhouse-secrets/mqtt/homeassistant/mqtt-bootstrap.json",
    "--password-file",
    "/opt/greenhouse-secrets/mqtt/homeassistant/password",
    "--timeout-seconds",
    "5",
    "--retry-seconds",
    "1",
    "--socket-timeout-seconds",
    "3",
)


@dataclass(frozen=True)
class _GuardRecoveryMarker:
    services: bool
    broker: bool
    boot_id: str | None = None
    last_broker_attempt_mono: float | None = None
    last_services_attempt_mono: float | None = None
    generation: int = 0
    pending: frozenset[str] = frozenset()


def _current_boot_id(boot_id_path: Path = _GUARD_BOOT_ID_PATH) -> str | None:
    try:
        value = boot_id_path.read_text(encoding="utf-8").strip()
    except OSError:
        return None
    return value or None


def _parse_nonnegative_float(raw: Any) -> float:
    if isinstance(raw, bool):
        raise TypeError("guard_marker_timestamp_invalid")
    value = float(raw)
    if not math.isfinite(value) or value < 0.0:
        raise ValueError("guard_marker_timestamp_invalid")
    return value


def _parse_guard_marker(marker: Path) -> _GuardRecoveryMarker | None:
    try:
        fd = os.open(marker, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    except FileNotFoundError:
        return None
    except OSError as error:
        raise ValueError("guard_marker_invalid") from error
    with os.fdopen(fd, "rb") as stream:
        metadata = os.fstat(stream.fileno())
        if not stat.S_ISREG(metadata.st_mode) or metadata.st_size > _GUARD_MARKER_MAX_BYTES:
            raise ValueError("guard_marker_invalid")
        raw = stream.read(_GUARD_MARKER_MAX_BYTES + 1)
    if len(raw) > _GUARD_MARKER_MAX_BYTES:
        raise ValueError("guard_marker_invalid")
    try:
        text = raw.decode("utf-8").strip()
    except UnicodeDecodeError as error:
        raise ValueError("guard_marker_invalid") from error
    if not text:
        # Legacy empty marker (e.g. touch) represents services + broker recovery intent.
        return _GuardRecoveryMarker(services=True, broker=True)
    values: dict[str, str] = {}
    allowed_keys = {
        "generation", "pending",
        "version", "boot_id", "services", "broker",
        "last_broker_attempt_mono", "last_services_attempt_mono",
    }
    for line in text.splitlines():
        entry = line.strip()
        if not entry:
            continue
        if "=" not in entry:
            raise ValueError("guard_marker_invalid")
        key, value = entry.split("=", 1)
        key = key.strip()
        value = value.strip()
        if key not in allowed_keys or key in values:
            raise ValueError("guard_marker_invalid")
        values[key] = value
    if "services" not in values and "broker" not in values:
        raise ValueError("guard_marker_invalid")
    bool_map = {"0": False, "1": True}
    if "services" in values and values["services"] not in bool_map:
        raise ValueError("guard_marker_invalid")
    if "broker" in values and values["broker"] not in bool_map:
        raise ValueError("guard_marker_invalid")
    services = bool_map.get(values.get("services", "0"), False)
    broker = bool_map.get(values.get("broker", "0"), False)
    boot_id = values.get("boot_id") or None
    try:
        last_broker = (
            _parse_nonnegative_float(values["last_broker_attempt_mono"])
            if values.get("last_broker_attempt_mono")
            else None
        )
        last_services = (
            _parse_nonnegative_float(values["last_services_attempt_mono"])
            if values.get("last_services_attempt_mono")
            else None
        )
    except (TypeError, ValueError) as error:
        raise ValueError("guard_marker_invalid") from error
    pending = frozenset(filter(None, values.get("pending", "").split(",")))
    if not pending.issubset(_GUARD_VALID_TARGETS):
        raise ValueError("guard_marker_invalid")
    return _GuardRecoveryMarker(
        generation=int(values.get("generation", "0")),
        pending=pending,
        services=services,
        broker=broker,
        boot_id=boot_id,
        last_broker_attempt_mono=last_broker,
        last_services_attempt_mono=last_services,
    )


def _write_guard_marker(marker: Path, state: _GuardRecoveryMarker) -> None:
    if marker.is_symlink():
        raise ValueError("guard_marker_symlink")
    lines = [
        "version=1",
        f"generation={max(time.monotonic_ns(), state.generation + 1)}",
        f"pending={','.join(sorted(state.pending))}",
        f"boot_id={state.boot_id or ''}",
        f"services={1 if state.services else 0}",
        f"broker={1 if state.broker else 0}",
    ]
    if state.last_broker_attempt_mono is not None:
        lines.append(f"last_broker_attempt_mono={state.last_broker_attempt_mono:.6f}")
    if state.last_services_attempt_mono is not None:
        lines.append(f"last_services_attempt_mono={state.last_services_attempt_mono:.6f}")
    payload = ("\n".join(lines) + "\n").encode("utf-8")
    fd, raw_path = tempfile.mkstemp(prefix=f".{marker.name}.", dir=marker.parent)
    temp = Path(raw_path)
    try:
        with os.fdopen(fd, "wb") as stream:
            os.fchmod(stream.fileno(), 0o600)
            stream.write(payload)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temp, marker)
    finally:
        temp.unlink(missing_ok=True)


@contextmanager
def _guard_lock(marker: Path) -> Iterator[None]:
    # Lock a stable sibling: the marker itself is replaced atomically.
    fd = os.open(marker.with_name(marker.name + ".lock"), os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW, 0o600)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX)
        yield
    finally:
        os.close(fd)


def _discard_stale_boot_guard_marker(
    marker: Path | None = None, *, boot_id: str | None = None,
) -> bool:
    target = _GUARD_STOPPED_SERVICES_MARKER if marker is None else marker
    try:
        os.lstat(target)
    except FileNotFoundError:
        return False
    current = _current_boot_id() if boot_id is None else boot_id
    with _guard_lock(target):
        try:
            state = _parse_guard_marker(target)
        except ValueError:
            return False
        if state and state.boot_id and current and state.boot_id != current:
            target.unlink(missing_ok=True)
            return True
    return False


def _save_guard(marker: Path, state: _GuardRecoveryMarker) -> None:
    if state.services or state.broker or state.pending:
        _write_guard_marker(marker, state)
    else:
        marker.unlink(missing_ok=True)


def _finish_guard_stop(marker: Path, state: _GuardRecoveryMarker, systemctl: Callable) -> bool:
    with _guard_lock(marker):
        if _parse_guard_marker(marker) != state:
            return False
    # A pending stop fences both recovery paths, even after interruption.
    failed = set()
    for name, unit in (("services", SERVICES_UNIT), ("broker", BROKER_UNIT)):
        if name not in state.pending:
            continue
        try:
            stopped = systemctl(
                ("/usr/bin/systemctl", "stop", unit), check=False, timeout=30,
                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            )
            active = systemctl(
                ("/usr/bin/systemctl", "--quiet", "is-active", unit), check=False, timeout=5,
                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            )
            if stopped.returncode == 0 and active.returncode == 3:
                continue
        except (OSError, subprocess.SubprocessError):
            pass
        failed.add(name)
        print(f"GUARD_STOP_UNCONFIRMED unit={unit}", file=sys.stderr)
    with _guard_lock(marker):
        if _parse_guard_marker(marker) != state:
            return False
        _save_guard(marker, replace(state, pending=frozenset(failed)))
    return not failed


def _protect_guard(
    marker: Path, systemctl: Callable, *, broker: bool = False,
    services: bool = False, boot_id: str | None = None,
) -> str:
    with _guard_lock(marker):
        current = boot_id or _current_boot_id()
        try:
            old = _parse_guard_marker(marker)
        except ValueError:
            old = None
        if old is None or (old.boot_id and current and old.boot_id != current):
            old = _GuardRecoveryMarker(False, False, current)
        # Never convert a failed manual stop into new permission to resume.
        state = replace(
            old, pending=frozenset(("broker", "services")),
            broker=old.broker or (broker and "broker" not in old.pending),
            services=old.services or (services and "services" not in old.pending),
        )
        _write_guard_marker(marker, state)
        saved = _parse_guard_marker(marker)
    if saved and _finish_guard_stop(marker, saved, systemctl):
        return "GUARD_FAILED_STOPPED"
    return "GUARD_STOP_UNCONFIRMED"


def cancel_guard_recovery_intent(
    marker: Path | None = None, *, targets: Sequence[str] = ("services", "broker"),
    stop_units: bool = False, systemctl: Callable = subprocess.run,
) -> dict[str, Any]:
    target = _GUARD_STOPPED_SERVICES_MARKER if marker is None else marker
    names = frozenset(targets)
    if not names or not names.issubset(_GUARD_VALID_TARGETS):
        raise ValueError("guard_recovery_cancel_targets_invalid")
    with _guard_lock(target):
        if target.is_symlink():
            raise ValueError("guard_marker_symlink")
        try:
            old = _parse_guard_marker(target)
        except ValueError:
            old = _GuardRecoveryMarker(False, False)
        state = old or _GuardRecoveryMarker(False, False, _current_boot_id())
        state = replace(
            state, services=state.services and "services" not in names,
            broker=state.broker and "broker" not in names,
            pending=state.pending | names if stop_units else state.pending,
        )
        remaining = [n for n in ("broker", "services") if getattr(state, n)]
        status = "CANCELED_PARTIAL" if remaining else "CANCELED_ALL" if old else "NO_MARKER"
        _save_guard(target, state)
        saved = _parse_guard_marker(target)
    if stop_units and saved and not _finish_guard_stop(target, saved, systemctl):
        status = "GUARD_STOP_UNCONFIRMED"
    return {
        "status": status, "canceled": sorted(names), "remaining_intents": remaining,
        "marker_present": target.exists(),
    }


def _guard_recovery_maintenance_active(
    *,
    state_root: Path | None = None,
    maint_dir: Path | None = _GUARD_DEFAULT_MAINT_DIR,
    leases: ExitStack | None = None,
) -> bool:
    """Return True when maintenance or any core component OTA transaction is active."""
    if maint_dir is not None and os.path.lexists(maint_dir):
        if maint_dir.is_symlink() or not maint_dir.is_dir():
            return True
        lock_path = maint_dir / ".maintenance.lock"
        if os.path.lexists(lock_path):
            try:
                fd = os.open(lock_path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
            except OSError:
                return True
            try:
                if not stat.S_ISREG(os.fstat(fd).st_mode):
                    return True
                try:
                    fcntl.flock(fd, fcntl.LOCK_SH | fcntl.LOCK_NB)
                except BlockingIOError:
                    return True
                if leases is not None:
                    leases.callback(os.close, os.dup(fd))
            finally:
                os.close(fd)
        tx_dir = maint_dir / "transactions"
        if os.path.lexists(tx_dir):
            if tx_dir.is_symlink() or not tx_dir.is_dir():
                return True
            from n3w_t1_maintenance_transaction import (
                ACTIVE_STATES,
                MaintenanceTransactionError,
                TransactionStore,
            )

            for path in sorted(tx_dir.glob("*.json")):
                try:
                    tx = TransactionStore(path).load()
                except (OSError, MaintenanceTransactionError):
                    return True
                if path.stem != tx["transaction_id"] or tx["state"] in ACTIVE_STATES | {"BLOCKED"}:
                    return True

    root = Path("/var/lib/n3w-t1-core-updater") if state_root is None else state_root
    if os.path.lexists(root):
        if root.is_symlink() or not root.is_dir():
            return True
        try:
            dir_fd = os.open(root, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
        except OSError:
            return True
        try:
            try:
                fcntl.flock(dir_fd, fcntl.LOCK_SH | fcntl.LOCK_NB)
            except BlockingIOError:
                return True
            if leases is not None:
                leases.callback(os.close, os.dup(dir_fd))
        finally:
            os.close(dir_fd)
        from n3w_t1_core_updater_v2_state import V2StateStore

        try:
            V2StateStore(root).require_idle()
        except (OSError, UpdaterV2Error):
            return True
    return False


def _default_broker_auth_ready() -> bool:
    try:
        result = subprocess.run(
            _GUARD_BROKER_AUTH_PROBE,
            check=False,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            timeout=15,
        )
    except (OSError, subprocess.SubprocessError):
        return False
    return result.returncode == 0


def _default_services_health_ready() -> bool:
    try:
        host = LocalHost(
            allow_boot_starting=True,
            allow_pre_reboot_deferred_units=True,
        )
        snapshot = host.observe_v2()
        return LocalHost._converged_health_v2(snapshot)
    except (OSError, RuntimeError, ValueError, subprocess.SubprocessError):
        return False


def _resume_guard_stopped_services(
    marker: Path | None = None,
    *,
    systemctl: Callable[..., subprocess.CompletedProcess[bytes]] = subprocess.run,
    maintenance_active: Callable[[], bool] | None = None,
    broker_auth_ready: Callable[[], bool] | None = None,
    services_health_ready: Callable[[], bool] | None = None,
    broker_start_allowed: Callable[[], bool] | None = None,
    application_start_allowed: Callable[[], bool] | None = None,
    state_root: Path | None = None,
    maint_dir: Path | None = _GUARD_DEFAULT_MAINT_DIR,
    boot_id: str | None = None,
    clock: Callable[[], float] = time.monotonic,
    min_retry_interval_seconds: float = _GUARD_DEFAULT_MIN_RETRY_INTERVAL_SECONDS,
) -> str:
    """Resume guard-stopped services only after guards, auth, and Manager/HA health pass."""
    target_marker = _GUARD_STOPPED_SERVICES_MARKER if marker is None else marker
    try:
        os.lstat(target_marker)
    except FileNotFoundError:
        return "NO_MARKER"
    current_boot = _current_boot_id() if boot_id is None else boot_id
    with _guard_lock(target_marker):
        try:
            state = _parse_guard_marker(target_marker)
        except ValueError:
            return "INVALID_MARKER"
        if state is None:
            return "NO_MARKER"
        if state.boot_id and current_boot and state.boot_id != current_boot:
            target_marker.unlink(missing_ok=True)
            return "STALE_BOOT_CLEARED"
        if not state.pending and not state.services and not state.broker:
            target_marker.unlink(missing_ok=True)
            return "NO_INTENT"
    if state.pending:
        if _finish_guard_stop(target_marker, state, systemctl):
            return "STOP_CONFIRMED"
        return "GUARD_STOP_UNCONFIRMED"

    maint_check = (
        maintenance_active
        if maintenance_active is not None
        else (lambda: _guard_recovery_maintenance_active(state_root=state_root, maint_dir=maint_dir))
    )
    if maint_check():
        return "PAUSED_MAINTENANCE"

    def _is_active(unit: str) -> bool:
        result = systemctl(
            ("/usr/bin/systemctl", "--quiet", "is-active", unit),
            check=False,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            timeout=15,
        )
        return result.returncode == 0

    def _guards_active() -> bool:
        return _is_active(BROKER_INGRESS_GUARD_UNIT) and _is_active(REGISTRATION_GUARD_UNIT)

    def commit(unit: str | None) -> str:
        nonlocal state
        # No guard lock across authentication, health probes or a blocking start.
        if not _is_active(BROKER_UNIT) and unit != BROKER_UNIT:
            return "WAITING_BROKER"
        if unit is None and state.services and not _is_active(SERVICES_UNIT):
            return "WAITING_SERVICES_READY"
        if unit is not None and _is_active(unit):
            return "ALREADY_ACTIVE"
        if not _guards_active():
            return _protect_guard(target_marker, systemctl, boot_id=current_boot)
        with ExitStack() as leases, _guard_lock(target_marker):
            if _parse_guard_marker(target_marker) != state:
                return "INTENT_CHANGED"
            # Keep shared locks only through the marker commit.
            if maintenance_active is None:
                paused = _guard_recovery_maintenance_active(
                    state_root=state_root, maint_dir=maint_dir, leases=leases,
                )
            else:
                paused = maintenance_active()
            if paused:
                return "PAUSED_MAINTENANCE"
            if unit is None:
                target_marker.unlink()
                return "CLEARED_READY"
            broker = unit == BROKER_UNIT
            last = state.last_broker_attempt_mono if broker else state.last_services_attempt_mono
            now = float(clock())
            if last is not None and 0 <= now - last < min_retry_interval_seconds:
                return "RATE_LIMITED"
            attempt = (replace(state, last_broker_attempt_mono=now) if broker
                       else replace(state, last_services_attempt_mono=now))
            _write_guard_marker(target_marker, replace(attempt, boot_id=state.boot_id or current_boot))
            state = _parse_guard_marker(target_marker)
        started = systemctl(
            ("/usr/bin/systemctl", "start", "--no-block", unit),
            check=False, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=5,
        )
        if not _guards_active():
            return _protect_guard(target_marker, systemctl, boot_id=current_boot)
        if started.returncode:
            return "WAITING_BROKER" if broker else "START_FAILED"
        return "START_REQUESTED"

    broker_active = _is_active(BROKER_UNIT)
    if not _guards_active():
        if broker_active or _is_active(SERVICES_UNIT):
            return _protect_guard(target_marker, systemctl, boot_id=current_boot)
        return "WAITING_BROKER"
    if not broker_active:
        if not state.broker:
            return "WAITING_BROKER"
        if broker_start_allowed is not None and not broker_start_allowed():
            return "PAUSED_MAINTENANCE"
        result = commit(BROKER_UNIT)
        if result not in {"ALREADY_ACTIVE", "START_REQUESTED"}:
            return result
        if not _is_active(BROKER_UNIT):
            return "WAITING_BROKER"

    services_active = _is_active(SERVICES_UNIT)
    # The default active probe would displace HA's MQTT session.
    if broker_auth_ready is not None or not services_active:
        try:
            ready = (broker_auth_ready or _default_broker_auth_ready)()
        except (OSError, RuntimeError, ValueError, subprocess.SubprocessError):
            ready = False
        if not _guards_active():
            return _protect_guard(target_marker, systemctl, boot_id=current_boot)
        if not ready:
            return "WAITING_BROKER_AUTH"
    if state.services and not services_active:
        if application_start_allowed is not None and not application_start_allowed():
            return "PAUSED_MAINTENANCE"
        return commit(SERVICES_UNIT)
    if services_active and (state.services or broker_auth_ready is None):
        try:
            healthy = (services_health_ready or _default_services_health_ready)()
        except (OSError, RuntimeError, ValueError, subprocess.SubprocessError):
            healthy = False
        if not _guards_active():
            return _protect_guard(target_marker, systemctl, boot_id=current_boot)
        if not healthy:
            return "WAITING_SERVICES_READY" if state.services else "WAITING_BROKER_AUTH"
    return commit(None)


def main(
    *, application_condition: bool = False, pending_only: bool = False,
    install_requested: bool = False, serve_ipc: bool = False,
    broker_condition: bool = False, broker_cert_condition: bool = False,
) -> int:
    store = HaUsbStateStore()
    runtime = LocalHaPredecessorRuntime()
    manager_recovery = False
    try:
        if broker_condition or broker_cert_condition:
            from n3w_t1_core_updater_broker import BrokerOtaEngine
            from n3w_t1_core_updater_broker_state import BrokerStateStore
            broker_engine = BrokerOtaEngine(host=runtime, store=BrokerStateStore(store.root))
            if broker_condition:
                return 0 if broker_engine.check_broker_start() else 1
            return 0 if broker_engine.check_cert_lifecycle_allowed() else 1
        if application_condition:
            from n3w_t1_core_updater_manager_data import check_manager_start
            from n3w_t1_core_updater_v2_state import V2StateStore

            if not check_manager_start(store.root, V2StateStore(store.root).read(), runtime):
                return 1
            rc = check_application_start(store, runtime)
            if rc != 0:
                return rc
            from n3w_t1_core_updater_broker import BrokerOtaEngine
            from n3w_t1_core_updater_broker_state import BrokerStateStore
            engine = BrokerOtaEngine(host=runtime, store=BrokerStateStore(store.root))
            return 0 if engine.check_broker_start(application=True) else 1
        if serve_ipc:
            serve_activated_ha_ipc(store, lambda: runtime._runtime("homeassistant"))
            return 0
        if install_requested:
            status = runtime.install_requested(store)
            print(json.dumps({"status": status}))
            return 0
        from n3w_t1_core_updater_v2 import MultiComponentCoreUpdater
        from n3w_t1_core_updater_v2_state import V2StateStore

        manager_store = V2StateStore(store.root)
        manager_recovery = MultiComponentCoreUpdater.manager_recovery_active(manager_store.read())
        if manager_recovery:
            recovery = MultiComponentCoreUpdater(
                LocalHost(allow_boot_starting=True), manager_store,
            ).resume_manager_recovery()
            if recovery is not None:
                transaction_status = recovery["transaction_status"]
                outcome = transaction_status if transaction_status in {"COMMITTED", "ROLLED_BACK"} else recovery["status"]
                print(json.dumps({
                    "status": f"MANAGER_{outcome}",
                    "phase": recovery["phase"],
                    "transaction_status": transaction_status,
                    **{key: recovery[key] for key in ("predecessor_health", "target_acceptance") if key in recovery},
                    "recovery_required": recovery["recovery_required"],
                }))
                return 0
        mounts = ExitStack()

        def provider(document: dict[str, Any], *, require_original: bool = False) -> HaDataRestoreProvider:
            kwargs = {"require_original": True} if require_original else {}
            try:
                return runtime.mounted_recovery_provider(store, document, **kwargs)
            except HaRecoveryMediaRequired:
                if not pending_only:
                    raise
            mounts.enter_context(runtime.mount_original_for_recovery(store, document))
            return runtime.mounted_recovery_provider(store, document, **kwargs)

        status = resume_host_recovery(
            store, runtime, provider, lambda document: provider(document, require_original=True),
            pending_only=pending_only, health=runtime, media_mounts=mounts,
        )
        if pending_only and status == "NO_PENDING_RECOVERY":
            status = _dispatch_pending_candidate(store, runtime)
        if pending_only and status in ("COMMITTED", "NO_PENDING_RECOVERY"):
            from n3w_t1_core_updater_product_intent import ProductIntents

            ProductIntents(manager_store).reconcile_committed_ha(runtime)
        startup_broker_idle = False
        if not pending_only and status == "NO_PRE_CUTOVER_RECOVERY":
            # The default boot entrypoint uses a different HA no-work status.
            # Only dispatch Broker when HA has no nonterminal transaction.
            current = store.read()
            startup_broker_idle = current is None or current["status"] in {"COMMITTED", "ROLLED_BACK"}
        if status == "NO_PENDING_RECOVERY" or startup_broker_idle:
            from n3w_t1_core_updater_broker import BrokerOtaEngine
            from n3w_t1_core_updater_broker_state import BrokerStateStore
            broker_result = BrokerOtaEngine(
                host=LocalHost(allow_boot_starting=True), store=BrokerStateStore(store.root)
            ).advance_or_recover(pending_only=pending_only)
            if broker_result.get("status") != "NO_PENDING_RECOVERY":
                status = f"BROKER_{broker_result.get('status')}"
        if not pending_only:
            _discard_stale_boot_guard_marker()
        if pending_only and status == "NO_PENDING_RECOVERY":
            from n3w_t1_core_updater_product_intent import ProductIntents
            status = ProductIntents(manager_store).dispatch(LocalHost())
            if status == "NO_PENDING_RECOVERY":
                _resume_guard_stopped_services(state_root=store.root)
    except HaRecoveryMediaRequired:
        print(json.dumps({"status": "RECOVERY_MEDIA_REQUIRED"}))
        return 0
    except HaRecoveryProtectedDataPending:
        print(json.dumps({"status": "RECOVERY_PROTECTED_DATA_EVIDENCE_PENDING"}))
        return 0
    except HaRecoveryPredecessorHealthPending:
        print(json.dumps({"status": "RECOVERY_PREDECESSOR_HEALTH_PENDING"}))
        return 0
    except HaRecoveryMonitoringPending:
        print(json.dumps({"status": "RECOVERY_MONITORING_EVIDENCE_PENDING"}))
        return 0
    except (OSError, RuntimeError, ValueError, subprocess.SubprocessError) as error:
        if (pending_only or manager_recovery) and isinstance(error, UpdaterV2Error) and str(error) == "upgrade_transaction_busy":
            return 0
        if not application_condition:
            status = "RECOVERY_STARTUP_NEEDS_REVIEW"
            if install_requested:
                status = "INSTALL_NEEDS_REVIEW"
            elif serve_ipc:
                status = "IPC_STARTUP_NEEDS_REVIEW"
            print(json.dumps({"status": status}))
            # Never expose subprocess output, paths, or arbitrary exception text.
            code = str(error) if isinstance(error, (UpdaterError, UpdaterV2Error)) else ""
            if (
                code != "system_state_not_acceptable"
                and re.fullmatch(r"(?:ha|broker|manager)_[a-z0-9_]{1,190}", code) is None
            ):
                code = type(error).__name__
            print(json.dumps({"failure_reason": code}), file=sys.stderr)
        return 1
    if not pending_only or status != "NO_PENDING_RECOVERY":
        print(json.dumps({"status": status}))
    return 0


def cli(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser()
    action = parser.add_mutually_exclusive_group()
    action.add_argument("--check-application-start", action="store_true")
    action.add_argument("--manager-recovery-capability", action="store_true")
    action.add_argument("--manager-n3l-capability", action="store_true")
    action.add_argument("--manager-target-acceptance-capability", action="store_true")
    action.add_argument("--check-broker-start", action="store_true")
    action.add_argument("--check-broker-cert-lifecycle", action="store_true")
    action.add_argument("--guard-recover", action="store_true")
    action.add_argument("--guard-stop", nargs=2, choices=("0", "1"), metavar=("BROKER", "SERVICES"))
    action.add_argument("--resume-pending", action="store_true")
    action.add_argument("--install-requested", action="store_true")
    action.add_argument("--serve-ipc", action="store_true")
    action.add_argument("--product-status", action="store_true", help="read the local product OTA status")
    action.add_argument("--product-status-with-history", action="store_true", help="include archived OTA outcomes")
    action.add_argument("--product-status-with-media", action="store_true", help="include OTA history and media inventory")
    action.add_argument("--product-status-with-mounts", action="store_true", help="include visible mounts of the OTA disk")
    action.add_argument("--issue-prepare-authority", type=Path, metavar="PRIVATE_REQUEST")
    action.add_argument("--issue-install-authority", type=Path, metavar="PRIVATE_REQUEST")
    action.add_argument("--retire-precutover-failure", action="store_true")
    action.add_argument(
        "--cancel-guard-recovery",
        choices=("all", "services", "broker"),
        nargs="?",
        const="all",
        default=None,
        metavar="TARGET",
    )
    action.add_argument(
        "--maintenance-submit-approved-release",
        choices=("PREPARE", "INSTALL"),
        metavar="ACTION",
    )
    parser.add_argument("--release-identity")
    parser.add_argument("--stop-units", action="store_true")
    args = parser.parse_args(argv)
    if args.manager_recovery_capability:
        from n3w_t1_core_updater_manager_data import report_recovery_capability

        return report_recovery_capability()
    if args.manager_n3l_capability:
        from n3w_t1_core_updater_manager_data import N3L_CAPABILITY

        print(N3L_CAPABILITY)
        return 0
    if args.manager_target_acceptance_capability:
        from n3w_t1_core_updater_manager_data import report_target_capability

        return report_target_capability()
    if args.guard_recover or args.guard_stop:
        if os.geteuid() != 0:
            parser.error("guard event requires root")
        if args.guard_stop:
            broker, services = args.guard_stop
            result = _protect_guard(
                _GUARD_STOPPED_SERVICES_MARKER, subprocess.run,
                broker=broker == "1", services=services == "1",
            )
        else:
            result = _resume_guard_stopped_services()
        print(json.dumps({"status": result}))
        return int(result in {"GUARD_STOP_UNCONFIRMED", "INVALID_MARKER", "START_FAILED"})
    if args.cancel_guard_recovery is not None:
        if os.geteuid() != 0:
            parser.error("guard recovery cancellation requires root")
        targets = (
            ("services", "broker")
            if args.cancel_guard_recovery == "all"
            else (args.cancel_guard_recovery,)
        )
        try:
            result = cancel_guard_recovery_intent(
                targets=targets,
                stop_units=args.stop_units,
            )
        except (OSError, RuntimeError, ValueError, subprocess.SubprocessError) as error:
            print(json.dumps({
                "status": "GUARD_RECOVERY_CANCEL_FAILED",
                "reason": type(error).__name__,
            }, sort_keys=True))
            return 1
        print(json.dumps(result, sort_keys=True))
        return int(result["status"] == "GUARD_STOP_UNCONFIRMED")
    if args.stop_units:
        parser.error("--stop-units requires --cancel-guard-recovery")
    if args.retire_precutover_failure:
        if os.geteuid() != 0:
            parser.error("pre-cutover failure retirement requires root")
        try:
            status = retire_pre_cutover_failure(HaUsbStateStore(), LocalHaPredecessorRuntime())
        except (OSError, RuntimeError, ValueError, subprocess.SubprocessError) as error:
            response = {"status": "PRE_CUTOVER_FAILURE_NOT_RETIRED"}
            if isinstance(error, UpdaterV2Error):
                response["reason"] = str(error)
            print(json.dumps(response, sort_keys=True))
            return 1
        print(json.dumps(status, sort_keys=True))
        return 0
    if args.maintenance_submit_approved_release is not None:
        if os.geteuid() != 0:
            parser.error("maintenance release submission requires root")
        if not args.release_identity:
            parser.error("--release-identity is required for maintenance release submission")
        try:
            status = maintenance_submit_approved_release(
                HaUsbStateStore(),
                LocalHaPredecessorRuntime(),
                action=args.maintenance_submit_approved_release,
                release_identity=args.release_identity,
            )
        except (OSError, RuntimeError, ValueError, subprocess.SubprocessError) as error:
            response = {"status": "MAINTENANCE_INTENT_NOT_SUBMITTED"}
            if isinstance(error, UpdaterV2Error):
                response["reason"] = str(error)
            print(json.dumps(response, sort_keys=True))
            return 1
        print(json.dumps({
            "status": "MAINTENANCE_INTENT_SUBMITTED",
            "action": args.maintenance_submit_approved_release,
            "release_identity": args.release_identity,
            "transaction": status,
        }, sort_keys=True))
        return 0
    if args.release_identity is not None:
        parser.error("--release-identity requires --maintenance-submit-approved-release")
    if args.product_status or args.product_status_with_history or args.product_status_with_media or args.product_status_with_mounts:
        from n3w_t1_core_updater_product_status import read_product_status
        from n3w_t1_core_updater_v2_state import V2StateStore

        if os.geteuid() != 0:
            parser.error("local product status requires root")
        status = read_product_status(
            V2StateStore(), LocalHost().running_component_images,
            include_history=args.product_status_with_history,
            observe_bound_media=observe_bound_usb_presence if args.product_status_with_media else None,
            observe_bound_mounts=observe_bound_usb_mounts if args.product_status_with_mounts else None,
        )
        print(json.dumps(status, sort_keys=True))
        return 0

    request_path = args.issue_prepare_authority or args.issue_install_authority
    if request_path is not None:
        if os.geteuid() != 0:
            parser.error("authority issuance requires root")
        kind = "prepare" if args.issue_prepare_authority else "install"
        try:
            request = _read_authority_file(request_path, "ha_usb_authority_request_invalid")
            status = LocalHaPredecessorRuntime().issue_candidate_authority(HaUsbStateStore(), kind, request)
        except (OSError, RuntimeError, ValueError, subprocess.SubprocessError) as error:
            response = {"status": "AUTHORITY_NOT_ISSUED"}
            if isinstance(error, UpdaterV2Error):
                response["reason"] = str(error)
            print(json.dumps(response))
            return 1
        print(json.dumps({"status": status}))
        return 0
    return main(
        application_condition=args.check_application_start,
        pending_only=args.resume_pending,
        install_requested=args.install_requested,
        serve_ipc=args.serve_ipc,
        broker_condition=args.check_broker_start,
        broker_cert_condition=args.check_broker_cert_lifecycle,
    )


if __name__ == "__main__":
    raise SystemExit(cli())
