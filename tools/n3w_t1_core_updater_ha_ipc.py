from __future__ import annotations

import json
import os
import re
import socket
import stat
import struct
import threading
import time
from collections.abc import Callable
from contextlib import suppress
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any, Protocol

from n3w_t1_core_updater_ha_usb import request_install, request_prepare
from n3w_t1_core_updater_ha_usb_state import (
    PRE_CUTOVER_RECOVERY_PHASES,
    U0,
    U1,
    U2,
    U3,
    U4,
    U5,
    U6,
    U7,
    U8,
    U9,
    U10,
    U11,
    U12,
    U13A,
    U13B,
    HaUsbStateStore,
    new_transaction,
    replaceable_capacity_blocked_preparation,
)
from n3w_t1_core_updater_ha_mounted_media import observe_bound_usb_mounts, observe_bound_usb_presence
from n3w_t1_core_updater_host import LocalHost
from n3w_t1_core_updater_product_status import (
    PRODUCT_STATUS_HISTORY_REQUEST_SCHEMA,
    PRODUCT_STATUS_LATEST_REQUEST_SCHEMA,
    PRODUCT_STATUS_MEDIA_REQUEST_SCHEMA,
    PRODUCT_STATUS_MOUNT_REQUEST_SCHEMA,
    PRODUCT_STATUS_REQUEST_SCHEMA,
    read_product_status,
)
from n3w_t1_core_updater_v2_common import ComponentTarget, UpdaterV2Error, sha256_bytes
from n3w_t1_core_updater_v2_state import V2StateStore

REQUEST_SCHEMA = "gh.n3w-t1-ha-ota-ipc-request/1"
RESPONSE_SCHEMA = "gh.n3w-t1-ha-ota-ipc-response/1"
VERSIONED_STATUS_SCHEMA = "gh.n3w-t1-ha-ota-ipc-response/2"
VERSIONED_STATUS_OPERATION = "status_with_version"
MAX_FRAME_BYTES = 8192
DEFAULT_SOCKET_MODE = 0o660
IPC_SOCKET = Path("/run/n3w/t1-ota/ha-ota.sock")
IPC_SOCKET_UNIT = "n3w-t1-ha-ota-ipc.socket"
IPC_SERVICE_UNIT = "n3w-t1-ha-ota-ipc.service"
MANAGER_PEER_UID = 999
APPROVED_MANIFEST = "approved-homeassistant.json"
RELEASE_PIN = "ha-release-pin.json"
RELEASE_PIN_SCHEMA = "gh.n3w-t1-ha-release-pin/1"
SIGNED_INDEX_STATE = "ha-signed-index.json"
APPROVED_MANIFEST_SCHEMA = "gh.n3w-t1-ota-approved-manifest/1"

_RELEASE_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{2,127}$")
_SHA256_RE = re.compile(r"^[0-9a-f]{64}$")
_PUBLIC_CODE_RE = re.compile(r"^[a-z0-9_]{3,96}$")
_HA_IMAGE_VERSION = re.compile(r"local/n3w-homeassistant:([0-9]{4}\.[0-9]{1,2}\.[0-9]{1,3})-[0-9a-f]{8,64}")


def ha_image_version(reference: object) -> str | None:
    match = _HA_IMAGE_VERSION.fullmatch(reference) if isinstance(reference, str) else None
    return match[1] if match else None

_PHASE_MAP = {
    U0: "DISCOVERED",
    U1: "PREPARE_REQUESTED",
    U2: "USB_QUALIFIED_FORMATTED_BOUND",
    U3: "TARGET_DOWNLOADING_VERIFYING",
    U4: "READY_TO_INSTALL",
    U5: "INSTALL_REQUESTED_REVALIDATING",
    U6: "PREDECESSOR_RECOVERY_PREPARING",
    U7: "HA_QUIESCED_DATA_BACKUP_PREPARING",
    U8: "RECOVERY_ADMISSION_COMPLETE",
    U9: "LIVE_AUTHORIZATION_CLAIMED",
    U10: "INTERNAL_PREDECESSOR_CAPACITY_RELEASED",
    U11: "TARGET_INSTALLED_STARTED",
    U12: "TARGET_ACCEPTANCE",
    U13A: "COMMITTED",
    U13B: "ROLLED_BACK",
}


@dataclass(frozen=True, slots=True)
class HostOtaAdmission:
    release_identity: str
    current_image_ref: str
    current_image_identity: dict[str, Any]
    target_manifest_identity: dict[str, Any]
    target_image_ref: str
    target_archive_sha256: str
    target_archive_size: int

    def validate(self) -> HostOtaAdmission:
        if _RELEASE_RE.fullmatch(self.release_identity) is None:
            raise UpdaterV2Error("ha_ota_ipc_release_invalid")
        if (
            not self.current_image_ref.startswith("local/n3w-homeassistant:")
            or not self.target_image_ref.startswith("local/n3w-homeassistant:")
            or self.current_image_ref == self.target_image_ref
        ):
            raise UpdaterV2Error("ha_ota_ipc_image_identity_invalid")
        if not self.current_image_identity or not self.target_manifest_identity:
            raise UpdaterV2Error("ha_ota_ipc_admission_identity_invalid")
        if (
            self.target_manifest_identity.get("release_identity")
            != self.release_identity
        ):
            raise UpdaterV2Error("ha_ota_ipc_release_binding_invalid")
        if _SHA256_RE.fullmatch(self.target_archive_sha256) is None:
            raise UpdaterV2Error("ha_ota_ipc_archive_sha256_invalid")
        if (
            type(self.target_archive_size) is not int
            or self.target_archive_size <= 0
            or self.target_archive_size > 8 * 1024 * 1024 * 1024
        ):
            raise UpdaterV2Error("ha_ota_ipc_archive_size_invalid")
        return self


class HostOtaAdmissionResolver(Protocol):
    def resolve_homeassistant_release(
        self,
        release_identity: str,
    ) -> HostOtaAdmission:
        """Independently resolve approved target and current runtime authority."""


def read_local_release_input(path: Path, *, limit: int, private: bool) -> bytes:
    reason = "ha_ota_ipc_release_input_unavailable"
    try:
        if path.resolve(strict=True) != path:
            raise UpdaterV2Error(reason)
        parent = path.parent.stat()
        if parent.st_uid != os.geteuid() or parent.st_mode & 0o022:
            raise UpdaterV2Error(reason)
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
        with os.fdopen(fd, "rb") as stream:
            entry = os.fstat(stream.fileno())
            if (
                not stat.S_ISREG(entry.st_mode) or entry.st_uid != os.geteuid() or entry.st_mode & 0o022
                or (private and stat.S_IMODE(entry.st_mode) != 0o600) or entry.st_size > limit
            ):
                raise UpdaterV2Error(reason)
            value = stream.read(limit + 1)
    except OSError as error:
        raise UpdaterV2Error(reason) from error
    if not value or len(value) > limit:
        raise UpdaterV2Error(reason)
    return value


def valid_signed_index(value: object) -> bool:
    return (
        isinstance(value, dict) and value.keys() == {"sequence", "sha256"}
        and type(value["sequence"]) is int and value["sequence"] > 0
        and isinstance(value["sha256"], str) and _SHA256_RE.fullmatch(value["sha256"]) is not None
    )


def read_signed_index(path: Path) -> dict[str, Any]:
    try:
        value = json.loads(read_local_release_input(path, limit=4096, private=True),
                           object_pairs_hook=reject_duplicate_fields)
    except ValueError as error:
        raise UpdaterV2Error("ha_ota_signed_index_state_invalid") from error
    if not valid_signed_index(value):
        raise UpdaterV2Error("ha_ota_signed_index_state_invalid")
    return value


def candidate_admission(raw: bytes, current: dict[str, Any]) -> HostOtaAdmission:
    try:
        envelope = json.loads(raw, object_pairs_hook=reject_duplicate_fields)
    except ValueError as error:
        raise UpdaterV2Error("ha_ota_ipc_release_input_invalid") from error
    if (
        not isinstance(envelope, dict) or envelope.get("schema") != APPROVED_MANIFEST_SCHEMA
        or envelope.get("approval_status") != "APPROVED" or envelope.get("signature_status") != "VERIFIED"
        or envelope.get("validity_status") != "VALID" or envelope.get("verification_status") != "PASS"
    ):
        raise UpdaterV2Error("ha_ota_ipc_release_not_approved")
    release_identity = envelope.get("release_identity")
    if not isinstance(release_identity, str) or _RELEASE_RE.fullmatch(release_identity) is None:
        raise UpdaterV2Error("ha_ota_ipc_release_invalid")
    target = ComponentTarget.from_document(envelope.get("target"))
    if target.component != "homeassistant":
        raise UpdaterV2Error("ha_ota_ipc_release_component_invalid")
    version = ha_image_version(target.target_image_ref)
    if version is None or envelope.get("version") != version:
        raise UpdaterV2Error("ha_ota_ipc_release_version_invalid")
    image_id = current.get("image_id")
    if (
        current.get("image_ref") != target.expected_predecessor_image_ref
        or current.get("platform") != target.target_platform
        or not isinstance(image_id, str) or not image_id.startswith("sha256:")
        or _SHA256_RE.fullmatch(image_id[7:]) is None
    ):
        raise UpdaterV2Error("ha_ota_ipc_predecessor_identity_drift")
    return HostOtaAdmission(
        release_identity=release_identity,
        current_image_ref=target.expected_predecessor_image_ref,
        current_image_identity={"runtime_image_id": image_id, "platform": target.target_platform},
        target_manifest_identity={"release_identity": release_identity, "manifest_sha256": sha256_bytes(raw)},
        target_image_ref=target.target_image_ref,
        target_archive_sha256=target.target_archive_sha256,
        target_archive_size=envelope.get("target_archive_size_bytes"),
    ).validate()


class LocalApprovedHaRelease:
    """Resolve a host-pinned HA candidate and independently inspect its predecessor."""

    def __init__(
        self, pin: Path, manifest: Path, read_current: Callable[[], dict[str, Any]],
        *, require_signed: bool = False,
    ) -> None:
        self.pin = pin
        self.manifest = manifest
        self.read_current = read_current
        self.require_signed = require_signed

    def resolve_homeassistant_release(self, release_identity: str) -> HostOtaAdmission:
        fields = {"schema", "manifest_sha256", "predecessor_image_id", "expires_at_unix"}
        signed_fields = {"signed_index", "predecessor_binding_sha256"}
        try:
            pin = json.loads(read_local_release_input(self.pin, limit=4096, private=True),
                             object_pairs_hook=reject_duplicate_fields)
            if (
                not isinstance(pin, dict)
                or (pin.keys() != fields and pin.keys() != fields | signed_fields)
                or pin["schema"] != RELEASE_PIN_SCHEMA
                or type(pin["expires_at_unix"]) is not int or time.time() >= pin["expires_at_unix"]
                or not isinstance(pin["predecessor_image_id"], str)
                or not pin["predecessor_image_id"].startswith("sha256:")
                or _SHA256_RE.fullmatch(pin["predecessor_image_id"][7:]) is None
            ):
                raise UpdaterV2Error("ha_ota_ipc_release_pin_invalid")
            if "signed_index" in pin and (
                not valid_signed_index(pin["signed_index"])
                or not isinstance(pin["predecessor_binding_sha256"], str)
                or _SHA256_RE.fullmatch(pin["predecessor_binding_sha256"]) is None
                or pin["signed_index"] != read_signed_index(self.pin.with_name(SIGNED_INDEX_STATE))
            ):
                raise UpdaterV2Error("ha_ota_ipc_signed_release_pin_invalid")
            if self.require_signed and "signed_index" not in pin:
                raise UpdaterV2Error("ha_ota_ipc_signed_release_pin_required")
            raw = read_local_release_input(self.manifest, limit=32768, private=False)
            if pin["manifest_sha256"] != sha256_bytes(raw):
                raise UpdaterV2Error("ha_ota_ipc_release_digest_mismatch")
        except ValueError as error:
            raise UpdaterV2Error("ha_ota_ipc_release_input_invalid") from error
        admission = candidate_admission(raw, self.read_current())
        if admission.release_identity != release_identity:
            raise UpdaterV2Error("ha_ota_ipc_release_not_approved")
        if admission.current_image_identity["runtime_image_id"] != pin["predecessor_image_id"]:
            raise UpdaterV2Error("ha_ota_ipc_predecessor_identity_drift")
        if "signed_index" in pin:
            admission = replace(admission, target_manifest_identity={
                **admission.target_manifest_identity, "predecessor_binding_sha256": pin["predecessor_binding_sha256"],
            })
        return admission


class HaUsbIpcExecutor:
    """Bind narrow IPC intent to the durable HA-USB transaction boundary only."""

    def __init__(
        self,
        *,
        store: HaUsbStateStore,
        admission_resolver: HostOtaAdmissionResolver,
        install_ready: threading.Event | None = None,
    ) -> None:
        self.store = store
        self.admission_resolver = admission_resolver
        self.install_ready = install_ready

    def check_release(self, release_identity: str) -> HostOtaAdmission:
        if _RELEASE_RE.fullmatch(release_identity) is None:
            raise UpdaterV2Error("ha_ota_ipc_release_invalid")
        admission = self.admission_resolver.resolve_homeassistant_release(
            release_identity
        )
        if not isinstance(admission, HostOtaAdmission):
            raise UpdaterV2Error("ha_ota_ipc_admission_invalid")
        admission.validate()
        if admission.release_identity != release_identity:
            raise UpdaterV2Error("ha_ota_ipc_release_binding_invalid")
        return admission

    def status(self, *, include_version: bool = False) -> dict[str, object]:
        document = self.store.read()
        status = self._project_status(document)
        if include_version:
            version = None
            if document is not None:
                key = "target_image_ref" if document["phase"] == U13A else "current_image_ref"
                version = ha_image_version(document[key])
            status["installed_version"] = version
        return status

    @staticmethod
    def _project_status(document: dict[str, Any] | None) -> dict[str, object]:
        if document is None:
            return {
                "phase": "DISCOVERED",
                "progress_percent": None,
                "error_code": None,
            }
        if (
            document.get("pre_cutover_predecessor_restored") is True
            or (document.get("status") == "ROLLED_BACK" and document.get("phase") == U4)
        ):
            failure = document.get("failure_code")
            code = (
                failure
                if isinstance(failure, str) and _PUBLIC_CODE_RE.fullmatch(failure) is not None
                else None
            )
            return {"phase": "ROLLED_BACK", "progress_percent": None, "error_code": code}
        if document["recovery_required"] and (
            "ha_data_restore" in document
            or "predecessor_release_intent" in document
            or (
                document["phase"] in PRE_CUTOVER_RECOVERY_PHASES
                and "predecessor_start" in document
            )
        ):
            return {"phase": "RECOVERING", "progress_percent": None, "error_code": None}
        if document["status"] == "FAILED_EMERGENCY":
            failure = document.get("failure_code")
            code = (
                failure
                if isinstance(failure, str)
                and _PUBLIC_CODE_RE.fullmatch(failure) is not None
                else "ota_host_failure"
            )
            return {
                "phase": "ERROR",
                "progress_percent": None,
                "error_code": code,
            }
        phase = _PHASE_MAP.get(document["phase"])
        if document["phase"] == U2 and document.get("usb_binding_mode") == "existing_filesystem":
            phase = "USB_QUALIFIED_BOUND"
        if phase is None:
            raise UpdaterV2Error("ha_ota_ipc_phase_invalid")
        failure = document.get("failure_code")
        public_failures = {
            U3: ("ha_usb_target_space_insufficient", "ha_usb_predecessor_space_insufficient"),
            U4: ("ha_usb_install_revalidation_failed", "ha_usb_predecessor_acceptance_baseline_unavailable"),
            U13B: ("ha_usb_target_acceptance_proven_failure", "ha_usb_target_acceptance_evidence_unavailable"),
        }
        return {
            "phase": phase,
            "progress_percent": None,
            "error_code": failure if failure in public_failures.get(document["phase"], ()) else None,
        }

    @staticmethod
    def require_same_admission(
        document: dict[str, Any],
        admission: HostOtaAdmission,
    ) -> None:
        expected = {
            "current_image_ref": admission.current_image_ref,
            "current_image_identity": admission.current_image_identity,
            "target_manifest_identity": admission.target_manifest_identity,
            "target_image_ref": admission.target_image_ref,
            "target_archive_sha256": admission.target_archive_sha256,
            "target_archive_size": admission.target_archive_size,
        }
        for key, value in expected.items():
            if document.get(key) != value:
                raise UpdaterV2Error("ha_ota_ipc_admission_drift")

    def submit(self, action: str, release_identity: str) -> dict[str, object]:
        if action not in {"PREPARE", "INSTALL"}:
            raise UpdaterV2Error("ha_ota_ipc_action_invalid")
        from n3w_t1_core_updater_bootstrap import (
            ACTIVATION_RECORD,
            BootstrapError,
            reverify_official_ipc_instance_local,
            verify_official_ipc_instance_outside_lock,
        )
        from n3w_t1_core_updater_product_intent import ProductIntents

        socket_activated = (
            os.environ.get("LISTEN_PID") == str(os.getpid())
            and os.environ.get("LISTEN_FDS") == "1"
            and (
                bool(os.environ.get("INVOCATION_ID"))
                or os.path.lexists(self.store.root / ACTIVATION_RECORD)
            )
        )
        official_identity: tuple[int, bytes, str] | None = None
        if socket_activated:
            try:
                official_identity = verify_official_ipc_instance_outside_lock(
                    ipc_unit=IPC_SERVICE_UNIT,
                    ipc_socket=IPC_SOCKET,
                    require_cgroup=True,
                )
            except BootstrapError as error:
                raise UpdaterV2Error(str(error)) from error

        with self.store.lock():
            if official_identity is not None:
                try:
                    reverify_official_ipc_instance_local(
                        *official_identity,
                        ipc_unit=IPC_SERVICE_UNIT,
                        require_cgroup=True,
                    )
                except BootstrapError as error:
                    raise UpdaterV2Error(str(error)) from error
            shared_store = V2StateStore(self.store.root)
            shared_store.require_updater_idle()
            if ProductIntents(shared_store).pending():
                raise UpdaterV2Error("product_intent_pending")
            admission = self.check_release(release_identity)
            if action == "PREPARE":
                from n3w_t1_core_updater_release_contract import unprojected_ha_commit

                current = self.store.read()
                if unprojected_ha_commit(self.store.root / "signed-releases", current) is not None:
                    raise UpdaterV2Error("ha_ota_committed_release_projection_pending")
                created_at = None
                if current is not None and replaceable_capacity_blocked_preparation(current):
                    created_at = max(int(time.time()), current["created_at_unix"] + 1)
                document = new_transaction(
                    current_image_ref=admission.current_image_ref,
                    current_image_identity=dict(admission.current_image_identity),
                    target_manifest_identity=dict(admission.target_manifest_identity),
                    target_image_ref=admission.target_image_ref,
                    target_archive_sha256=admission.target_archive_sha256,
                    target_archive_size=admission.target_archive_size,
                    created_at_unix=created_at,
                )
                self.store.prepare_new(replacement=request_prepare(document))
            else:
                document = self.store.read()
                if document is None:
                    raise UpdaterV2Error("ha_ota_ipc_transaction_missing")
                self.require_same_admission(document, admission)
                self.store.write(request_install(document))
        if action == "INSTALL" and self.install_ready is not None:
            self.install_ready.set()
        return self.status()


def reject_duplicate_fields(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    result: dict[str, Any] = {}
    for key, value in pairs:
        if key in result:
            raise UpdaterV2Error("ha_ota_ipc_duplicate_field")
        result[key] = value
    return result


def _read_frame(connection: socket.socket) -> bytes:
    payload = bytearray()
    frame_end: int | None = None
    deadline = time.monotonic() + 2.0
    while len(payload) <= MAX_FRAME_BYTES:
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise UpdaterV2Error("ha_ota_ipc_request_timeout")
        connection.settimeout(remaining)
        block = connection.recv(min(1024, MAX_FRAME_BYTES + 1 - len(payload)))
        if not block:
            break
        payload.extend(block)
        if len(payload) > MAX_FRAME_BYTES:
            raise UpdaterV2Error("ha_ota_ipc_request_too_large")
        if frame_end is None:
            newline = payload.find(b"\n")
            if newline >= 0:
                frame_end = newline
        if frame_end is not None and bytes(payload[frame_end + 1 :]).strip():
            raise UpdaterV2Error("ha_ota_ipc_request_invalid")
    if not payload:
        raise UpdaterV2Error("ha_ota_ipc_request_invalid")
    if frame_end is not None:
        del payload[frame_end:]
    if not payload:
        raise UpdaterV2Error("ha_ota_ipc_request_invalid")
    return bytes(payload)


def _public_code(error: Exception) -> str:
    code = str(error)
    if _PUBLIC_CODE_RE.fullmatch(code) is None:
        return "ota_host_rejected"
    return code


class HaUsbIpcDispatcher:
    def __init__(self, executor: HaUsbIpcExecutor) -> None:
        self.executor = executor

    def _response(
        self,
        *,
        accepted: bool,
        code: str,
        status: dict[str, object] | None = None,
    ) -> bytes:
        if status is None:
            try:
                status = self.executor.status()
            except Exception:
                status = {
                    "phase": "ERROR",
                    "progress_percent": None,
                    "error_code": "ota_host_status_unavailable",
                }
        document = {
            "schema": RESPONSE_SCHEMA,
            "accepted": accepted,
            "code": code,
            "phase": status["phase"],
            "progress_percent": status["progress_percent"],
            "error_code": status["error_code"],
        }
        if "installed_version" in status:
            document["schema"] = VERSIONED_STATUS_SCHEMA
            document["installed_version"] = status["installed_version"]
        return (
            json.dumps(document, sort_keys=True, separators=(",", ":")).encode("utf-8")
            + b"\n"
        )

    def handle(self, payload: bytes) -> bytes:
        try:
            try:
                document = json.loads(
                    payload.decode("utf-8"),
                    object_pairs_hook=reject_duplicate_fields,
                )
            except UpdaterV2Error:
                raise
            except (UnicodeDecodeError, json.JSONDecodeError) as error:
                raise UpdaterV2Error("ha_ota_ipc_request_invalid") from error
            if not isinstance(document, dict):
                raise UpdaterV2Error("ha_ota_ipc_request_invalid")
            schema = document.get("schema")
            from n3w_t1_core_updater_product_intent import REQUEST_SCHEMA as PRODUCT_INTENT_REQUEST_SCHEMA, ProductIntents
            if schema == PRODUCT_INTENT_REQUEST_SCHEMA:
                from n3w_t1_core_updater_bootstrap import (
                    ACTIVATION_RECORD,
                    BootstrapError,
                    verify_official_ipc_instance_outside_lock,
                )

                if (
                    document.get("operation") != "status"
                    and os.environ.get("LISTEN_PID") == str(os.getpid())
                    and os.environ.get("LISTEN_FDS") == "1"
                    and (
                        bool(os.environ.get("INVOCATION_ID"))
                        or os.path.lexists(self.executor.store.root / ACTIVATION_RECORD)
                    )
                ):
                    try:
                        verify_official_ipc_instance_outside_lock(
                            ipc_unit=IPC_SERVICE_UNIT,
                            ipc_socket=IPC_SOCKET,
                            require_cgroup=True,
                        )
                    except BootstrapError as error:
                        raise UpdaterV2Error(str(error)) from error
                result = ProductIntents(V2StateStore(self.executor.store.root)).handle(document)
                return json.dumps(result, sort_keys=True, separators=(",", ":")).encode("utf-8") + b"\n"
            if schema in (
                PRODUCT_STATUS_REQUEST_SCHEMA, PRODUCT_STATUS_HISTORY_REQUEST_SCHEMA,
                PRODUCT_STATUS_MEDIA_REQUEST_SCHEMA, PRODUCT_STATUS_MOUNT_REQUEST_SCHEMA,
                PRODUCT_STATUS_LATEST_REQUEST_SCHEMA,
            ):
                if document != {"schema": schema, "operation": "status"}:
                    raise UpdaterV2Error("ha_ota_ipc_request_fields_invalid")
                with_latest = schema == PRODUCT_STATUS_LATEST_REQUEST_SCHEMA
                status = read_product_status(
                    V2StateStore(self.executor.store.root), LocalHost().running_component_images,
                    include_history=schema == PRODUCT_STATUS_HISTORY_REQUEST_SCHEMA,
                    observe_bound_media=observe_bound_usb_presence if schema == PRODUCT_STATUS_MEDIA_REQUEST_SCHEMA else None,
                    observe_bound_mounts=(
                        observe_bound_usb_mounts
                        if schema in (PRODUCT_STATUS_MOUNT_REQUEST_SCHEMA, PRODUCT_STATUS_LATEST_REQUEST_SCHEMA)
                        else None
                    ),
                    include_latest=with_latest,
                )
                return json.dumps(status, sort_keys=True, separators=(",", ":")).encode("utf-8") + b"\n"
            if document.get("schema") != REQUEST_SCHEMA:
                raise UpdaterV2Error("ha_ota_ipc_request_invalid")
            operation = document.get("operation")
            if operation in ("status", VERSIONED_STATUS_OPERATION):
                if set(document) != {"schema", "operation"}:
                    raise UpdaterV2Error("ha_ota_ipc_request_fields_invalid")
                return self._response(
                    accepted=True,
                    code="status",
                    status=self.executor.status(include_version=operation == VERSIONED_STATUS_OPERATION),
                )
            if operation == "submit":
                if set(document) != {
                    "schema",
                    "operation",
                    "action",
                    "target_release_id",
                }:
                    raise UpdaterV2Error("ha_ota_ipc_request_fields_invalid")
                action = document.get("action")
                release = document.get("target_release_id")
                if not isinstance(action, str) or not isinstance(release, str):
                    raise UpdaterV2Error("ha_ota_ipc_request_invalid")
                return self._response(
                    accepted=True,
                    code="accepted",
                    status=self.executor.submit(action, release),
                )
            raise UpdaterV2Error("ha_ota_ipc_operation_invalid")
        except UpdaterV2Error as error:
            return self._response(
                accepted=False,
                code=_public_code(error),
            )
        except Exception:
            return self._response(
                accepted=False,
                code="ota_host_rejected",
            )


TRIAL_TIMEOUT_EXIT_CODE = 75


def _sd_notify(message: str, *, notify_socket: str | None = None) -> bool:
    """Send a systemd sd_notify datagram (stdlib only; clean no-op when NOTIFY_SOCKET is unset)."""
    target = os.environ.get("NOTIFY_SOCKET") if notify_socket is None else notify_socket
    if not target:
        return False
    address: str | bytes = ("\0" + target[1:]).encode("utf-8") if target.startswith("@") else target
    try:
        with socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM) as sock:
            sock.sendto(message.encode("utf-8"), address)
        return True
    except OSError:
        return False


def _watchdog_interval_seconds() -> float | None:
    """Parse systemd WATCHDOG_USEC (honoring WATCHDOG_PID); returns half-interval in seconds."""
    raw = os.environ.get("WATCHDOG_USEC")
    if not raw or not raw.isdigit():
        return None
    watchdog_pid = os.environ.get("WATCHDOG_PID")
    if watchdog_pid and watchdog_pid != str(os.getpid()):
        return None
    usec = int(raw)
    if usec <= 0:
        return None
    return max(0.05, (usec / 1_000_000.0) / 2.0)


def _trial_deadline_from_env() -> tuple[str | None, float | None, str | None]:
    from n3w_t1_core_updater_bootstrap import (
        ENV_SLOT_SHA256,
        ENV_TRIAL_DEADLINE_MONOTONIC,
        ENV_TRIAL_TX_ID,
    )

    tx_id = os.environ.get(ENV_TRIAL_TX_ID)
    raw_deadline = os.environ.get(ENV_TRIAL_DEADLINE_MONOTONIC)
    slot_sha = os.environ.get(ENV_SLOT_SHA256)
    if not tx_id or not raw_deadline:
        return None, None, slot_sha
    try:
        return tx_id, float(raw_deadline), slot_sha
    except ValueError:
        return tx_id, 0.0, slot_sha


class UnixSocketHaOtaServer:
    """Host-side local-only server with explicit Linux peer-UID admission.

    Supports systemd Type=notify + WatchdogSec strictly from the main accept loop
    (no independent heartbeat thread) while remaining 100% compatible with Type=exec
    when NOTIFY_SOCKET is unset.
    """

    def __init__(
        self,
        *,
        dispatcher: HaUsbIpcDispatcher,
        path: str | Path,
        expected_peer_uid: int,
        mode: int = DEFAULT_SOCKET_MODE,
        state_root: Path | None = None,
        trial_tx_id: str | None = None,
        trial_deadline_monotonic: float | None = None,
        self_slot_sha256: str | None = None,
        notify_fn: Callable[[str], bool] | None = None,
    ) -> None:
        self.dispatcher = dispatcher
        self.path = Path(path).expanduser()
        self.expected_peer_uid = expected_peer_uid
        self.mode = mode
        self.state_root = (
            state_root
            if state_root is not None
            else getattr(getattr(getattr(dispatcher, "executor", None), "store", None), "root", None)
        )
        self.trial_tx_id = trial_tx_id
        self.trial_deadline_monotonic = trial_deadline_monotonic
        self.self_slot_sha256 = self_slot_sha256
        self._notify = _sd_notify if notify_fn is None else notify_fn
        self.exit_code = 0
        self._socket: socket.socket | None = None
        self._thread: threading.Thread | None = None
        self._stop = threading.Event()
        if not self.path.is_absolute() or expected_peer_uid < 0:
            raise UpdaterV2Error("ha_ota_ipc_server_config_invalid")
        if mode not in {0o600, 0o660}:
            raise UpdaterV2Error("ha_ota_ipc_socket_mode_invalid")

    def _validate_parent(self) -> None:
        parent = self.path.parent
        if parent.is_symlink() or not parent.is_dir():
            raise UpdaterV2Error("ha_ota_ipc_socket_parent_invalid")
        metadata = parent.stat()
        if metadata.st_uid != os.getuid():
            raise UpdaterV2Error("ha_ota_ipc_socket_parent_owner_invalid")
        if stat.S_IMODE(metadata.st_mode) & 0o002:
            raise UpdaterV2Error("ha_ota_ipc_socket_parent_world_writable")
        if self.path.exists() or self.path.is_symlink():
            raise UpdaterV2Error("ha_ota_ipc_socket_path_exists")

    @property
    def is_alive(self) -> bool:
        return bool(self._thread and self._thread.is_alive())

    def start(self) -> None:
        if self.is_alive:
            return
        self._validate_parent()
        listener = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        try:
            listener.bind(str(self.path))
            os.chmod(self.path, self.mode)
            listener.listen(4)
            listener.settimeout(0.25)
        except Exception:
            listener.close()
            self.path.unlink(missing_ok=True)
            raise
        self._socket = listener
        self._stop.clear()
        self._thread = threading.Thread(
            target=self._serve,
            name="n3w-t1-ha-ota-ipc",
            daemon=True,
        )
        self._thread.start()

    def stop(self, timeout_s: float = 5.0) -> None:
        self._stop.set()
        listener = self._socket
        if listener is not None:
            listener.close()
        thread = self._thread
        if thread is not None and thread.is_alive():
            thread.join(timeout_s)
        if thread is not None and thread.is_alive():
            raise UpdaterV2Error("ha_ota_ipc_server_stop_timeout")
        self._socket = None
        self.path.unlink(missing_ok=True)

    def serve_activated(self, listener: socket.socket) -> int:
        if (
            listener.family != socket.AF_UNIX or listener.type != socket.SOCK_STREAM
            or listener.getsockname() != str(self.path)
            or listener.getsockopt(socket.SOL_SOCKET, socket.SO_ACCEPTCONN) != 1
        ):
            raise UpdaterV2Error("ha_ota_ipc_activated_socket_invalid")
        watchdog_interval = _watchdog_interval_seconds()
        poll_timeout = 0.25 if watchdog_interval is None else min(0.25, max(0.05, watchdog_interval / 2.0))
        listener.settimeout(poll_timeout)
        self._socket = listener
        self.exit_code = 0
        try:
            self._serve(watchdog_interval=watchdog_interval, send_ready=True)
        finally:
            self._socket = None
        return self.exit_code

    def _peer_uid(self, connection: socket.socket) -> int:
        if not hasattr(socket, "SO_PEERCRED"):
            raise UpdaterV2Error("ha_ota_ipc_peer_credentials_unavailable")
        raw = connection.getsockopt(
            socket.SOL_SOCKET,
            socket.SO_PEERCRED,
            struct.calcsize("3i"),
        )
        _pid, uid, _gid = struct.unpack("3i", raw)
        return uid

    def _trial_expired_without_commit(self) -> bool:
        """Check whether an active trial candidate exceeded its deadline without legal commit."""
        if self.trial_deadline_monotonic is None:
            return False
        if time.monotonic() < self.trial_deadline_monotonic:
            return False
        # Re-read durable disk state: if legally committed as accepted, stay running!
        try:
            from n3w_t1_core_updater_bootstrap import readonly_inspect_state

            snap = readonly_inspect_state(self.state_root)
            if self.self_slot_sha256 is None or snap["accepted"]["pyz_sha256"] != self.self_slot_sha256:
                return True
            # A later trial can already be armed after this process was accepted.
            trial = snap["trial"]
            if trial is not None and (
                self.trial_tx_id is None or trial["transaction_id"] == self.trial_tx_id
            ):
                return True
            self.trial_tx_id = None
            self.trial_deadline_monotonic = None
            return False
        except Exception:
            pass
        return True

    def _serve(self, *, watchdog_interval: float | None = None, send_ready: bool = False) -> None:
        # R2-04: Reject already-expired uncommitted trial BEFORE emitting READY=1 / WATCHDOG=1
        # or accepting/dispatching any request.
        if self._trial_expired_without_commit():
            self.exit_code = TRIAL_TIMEOUT_EXIT_CODE
            self._notify("STATUS=Updater trial deadline expired without commit")
            return
        # Send READY=1 strictly from the main business loop right before accepting requests.
        last_watchdog = time.monotonic()
        if send_ready:
            self._notify("READY=1")
            if watchdog_interval is not None:
                self._notify("WATCHDOG=1")
                last_watchdog = time.monotonic()

        while not self._stop.is_set():
            if self._trial_expired_without_commit():
                self.exit_code = TRIAL_TIMEOUT_EXIT_CODE
                self._notify("STATUS=Updater trial deadline expired without commit")
                return
            if watchdog_interval is not None:
                now = time.monotonic()
                if now - last_watchdog >= watchdog_interval:
                    # Heartbeat sent strictly by the main business loop (zero helper thread).
                    self._notify("WATCHDOG=1")
                    last_watchdog = now
            listener = self._socket
            if listener is None:
                return
            try:
                connection, _ = listener.accept()
            except TimeoutError:
                continue
            except OSError:
                if self._stop.is_set():
                    return
                raise
            with connection:
                connection.settimeout(2.0)
                try:
                    if self._peer_uid(connection) != self.expected_peer_uid:
                        response = self.dispatcher._response(
                            accepted=False,
                            code="ha_ota_ipc_peer_uid_rejected",
                            status={"phase": "ERROR", "progress_percent": None, "error_code": None},
                        )
                    else:
                        response = self.dispatcher.handle(_read_frame(connection))
                except (UpdaterV2Error, OSError, TimeoutError) as error:
                    response = self.dispatcher._response(
                        accepted=False,
                        code=_public_code(error),
                    )
                with suppress(OSError):
                    connection.sendall(response)


def serve_activated_ha_ipc(store: HaUsbStateStore, read_current: Callable[[], dict[str, Any]]) -> None:
    if os.environ.get("LISTEN_PID") != str(os.getpid()) or os.environ.get("LISTEN_FDS") != "1":
        raise UpdaterV2Error("ha_ota_ipc_socket_activation_required")
    trial_tx_id, trial_deadline, slot_sha = _trial_deadline_from_env()
    resolver = LocalApprovedHaRelease(store.root / RELEASE_PIN, IPC_SOCKET.with_name(APPROVED_MANIFEST), read_current)
    server = UnixSocketHaOtaServer(
        dispatcher=HaUsbIpcDispatcher(HaUsbIpcExecutor(store=store, admission_resolver=resolver)),
        path=IPC_SOCKET,
        expected_peer_uid=MANAGER_PEER_UID,
        state_root=store.root,
        trial_tx_id=trial_tx_id,
        trial_deadline_monotonic=trial_deadline,
        self_slot_sha256=slot_sha,
    )
    with socket.socket(fileno=3) as listener:
        exit_code = server.serve_activated(listener)
    if exit_code != 0:
        raise SystemExit(exit_code)
