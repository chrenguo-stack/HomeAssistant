from __future__ import annotations

import ipaddress
import json
import os
import re
import socket
import stat
from collections.abc import Mapping
from pathlib import Path
from typing import Any, cast
from urllib.parse import urlsplit

from .t1_ota_manager import (
    JOURNAL_LIMIT_UNAVAILABLE_REASON,
    PRODUCT_INTENT_ACTIONS,
    PRODUCT_INTENT_COMPONENTS,
    PRODUCT_INTENT_REASONS_OPERATION,
    PRODUCT_INTENT_REASONS_SCHEMA,
    PRODUCT_INTENT_REQUEST_SCHEMA,
    PRODUCT_INTENT_SCHEMA,
    OtaControlError,
    OtaControlIntent,
    OtaRuntimeSnapshot,
    ProductIntentPanel,
    ProductOtaStatus,
)

REQUEST_SCHEMA = "gh.n3w-t1-ha-ota-ipc-request/1"
RESPONSE_SCHEMA = "gh.n3w-t1-ha-ota-ipc-response/1"
VERSIONED_STATUS_SCHEMA = "gh.n3w-t1-ha-ota-ipc-response/2"
VERSIONED_STATUS_OPERATION = "status_with_version"
PRODUCT_STATUS_REQUEST_SCHEMA = "gh.n3w-t1-ota-status-request/1"
PRODUCT_STATUS_SCHEMA = "gh.n3w-t1-ota-status/1"
PRODUCT_STATUS_HISTORY_REQUEST_SCHEMA = "gh.n3w-t1-ota-status-request/2"
PRODUCT_STATUS_HISTORY_SCHEMA = "gh.n3w-t1-ota-status/2"
PRODUCT_STATUS_MEDIA_REQUEST_SCHEMA = "gh.n3w-t1-ota-status-request/3"
PRODUCT_STATUS_MEDIA_SCHEMA = "gh.n3w-t1-ota-status/3"
PRODUCT_STATUS_MOUNT_REQUEST_SCHEMA = "gh.n3w-t1-ota-status-request/4"
PRODUCT_STATUS_MOUNT_SCHEMA = "gh.n3w-t1-ota-status/4"
PRODUCT_STATUS_LATEST_REQUEST_SCHEMA = "gh.n3w-t1-ota-status-request/5"
PRODUCT_STATUS_LATEST_SCHEMA = "gh.n3w-t1-ota-status/5"
MAX_FRAME_BYTES = 8192
MAX_MANIFEST_BYTES = 65536
DEFAULT_TIMEOUT_S = 2.0

_CODE_RE = re.compile(r"^[a-z0-9_]{3,96}$")
_RELEASE_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{2,127}$")
_IMAGE_TAG_RE = re.compile(r"[a-zA-Z0-9_][a-zA-Z0-9_.-]{0,127}")
_PHASE_RE = re.compile(r"[A-Z][A-Z0-9_]{0,95}")
_COMPONENTS = {"manager", "homeassistant", "broker"}
_ACTIVE_STATUSES = {"ACTIVE", "APPLYING", "RECOVERING", "ROLLING_BACK", "FAILED_EMERGENCY"}
_INACTIVE_STATUSES = {"IDLE", "COMMITTED", "ROLLED_BACK", "PREPARE_REJECTED"}
_HA_MEDIA_STATES = {
    "NOT_REQUESTED", "AWAITING_BINDING", "BINDING_RECORDED",
    "CAPACITY_BLOCKED", "EJECT_NOT_VERIFIED", "UNKNOWN",
}


def _validate_archived_terminal(component: dict[str, Any], name: str) -> None:
    available, terminal = component["archive_state_available"], component["archived_terminal"]
    if type(available) is not bool:
        raise OtaControlError("ota_product_status_invalid")
    if terminal is None:
        return
    if not available or not isinstance(terminal, dict) or set(terminal) != {"transaction_status", "phase"}:
        raise OtaControlError("ota_product_status_invalid")
    status, phase = terminal["transaction_status"], terminal["phase"]
    if (
        not isinstance(status, str)
        or status not in _INACTIVE_STATUSES - {"IDLE"}
        or (status == "PREPARE_REJECTED" and name != "broker")
        or not isinstance(phase, str)
        or not _PHASE_RE.fullmatch(phase)
    ):
        raise OtaControlError("ota_product_status_invalid")


def _validate_product_status(response: object, schema: str) -> ProductOtaStatus:
    error = "ota_product_status_invalid"
    with_latest = schema == PRODUCT_STATUS_LATEST_SCHEMA
    expected_top_keys = {"schema", "transaction_state_available", "active_component", "components"}
    if with_latest:
        expected_top_keys.add("latest_component")
    if (
        not isinstance(response, dict)
        or set(response) != expected_top_keys
        or response["schema"] != schema
        or type(response["transaction_state_available"]) is not bool
    ):
        raise OtaControlError(error)
    components = response["components"]
    if not isinstance(components, dict) or set(components) != _COMPONENTS:
        raise OtaControlError(error)
    available = response["transaction_state_available"]
    statuses = _ACTIVE_STATUSES | _INACTIVE_STATUSES if available else {"UNKNOWN"}
    fields = {
        "transaction_status", "phase", "recovery_required", "media_state", "running", "running_image_tag",
    }
    with_mounts = with_latest or schema == PRODUCT_STATUS_MOUNT_SCHEMA
    with_media = with_mounts or schema == PRODUCT_STATUS_MEDIA_SCHEMA
    with_history = with_media or schema == PRODUCT_STATUS_HISTORY_SCHEMA
    if with_history:
        fields.update({"archive_state_available", "archived_terminal"})
    if with_media:
        fields.add("bound_media_presence")
    if with_mounts:
        fields.add("bound_media_mounts")
    active = []
    for name, component in components.items():
        if not isinstance(component, dict) or set(component) != fields:
            raise OtaControlError(error)
        if with_history:
            _validate_archived_terminal(component, name)
        status, phase = component["transaction_status"], component["phase"]
        recovery, media = component["recovery_required"], component["media_state"]
        running, tag = component["running"], component["running_image_tag"]
        if not isinstance(status, str) or status not in statuses:
            raise OtaControlError(error)
        media_states = _HA_MEDIA_STATES if name == "homeassistant" and available else {"UNKNOWN"}
        if name != "homeassistant":
            media_states = {"NOT_APPLICABLE"}
        phase_valid = isinstance(phase, str) and _PHASE_RE.fullmatch(phase) is not None
        if status in {"IDLE", "UNKNOWN"}:
            phase_valid = phase is None
        if (
            (status == "PREPARE_REJECTED" and name != "broker")
            or (type(recovery) is not bool if available else recovery is not None)
            or (status in _INACTIVE_STATUSES and recovery is not False)
            or not phase_valid
            or not isinstance(media, str) or media not in media_states
            or (running is not None and type(running) is not bool)
            or (tag is not None and (
                running is not True or not isinstance(tag, str) or _IMAGE_TAG_RE.fullmatch(tag) is None
            ))
        ):
            raise OtaControlError(error)
        if status in _ACTIVE_STATUSES:
            active.append(name)
        if with_media:
            presence = component["bound_media_presence"]
            if name != "homeassistant":
                observed_states = ("NOT_APPLICABLE",)
            elif not available or media == "UNKNOWN":
                observed_states = ("UNKNOWN",)
            elif media in ("NOT_REQUESTED", "AWAITING_BINDING"):
                observed_states = ("NOT_BOUND",)
            else:
                observed_states = ("OBSERVED", "NOT_OBSERVED", "NOT_BOUND", "UNKNOWN")
            if presence not in observed_states:
                raise OtaControlError(error)
            if with_mounts:
                mount_states = {
                    "OBSERVED": ("MOUNT_SEEN", "NO_MOUNT_SEEN", "UNKNOWN"),
                    "NOT_APPLICABLE": ("NOT_APPLICABLE",),
                    "NOT_BOUND": ("NOT_BOUND",),
                }.get(presence, ("UNKNOWN",))
                if component["bound_media_mounts"] not in mount_states:
                    raise OtaControlError(error)
    active_component = next(iter(active), None)
    if len(active) > 1 or response["active_component"] != active_component:
        raise OtaControlError(error)
    if with_latest:
        latest = response["latest_component"]
        if latest is not None and (not isinstance(latest, str) or latest not in _COMPONENTS):
            raise OtaControlError(error)
        if not available and latest is not None:
            raise OtaControlError(error)
        if active_component is not None and latest != active_component:
            raise OtaControlError(error)
    return cast(ProductOtaStatus, response)


def _no_duplicate_object(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    result: dict[str, Any] = {}
    for key, value in pairs:
        if key in result:
            raise OtaControlError("ota_ipc_duplicate_field")
        result[key] = value
    return result


def _path_contains_symlink(path: Path) -> bool:
    current = path
    while True:
        if current.is_symlink():
            return True
        if current == current.parent:
            return False
        current = current.parent


def _read_frame(connection: socket.socket) -> bytes:
    payload = bytearray()
    frame_end: int | None = None
    while len(payload) <= MAX_FRAME_BYTES:
        block = connection.recv(min(1024, MAX_FRAME_BYTES + 1 - len(payload)))
        if not block:
            break
        payload.extend(block)
        if len(payload) > MAX_FRAME_BYTES:
            raise OtaControlError("ota_ipc_response_too_large")
        if frame_end is None:
            newline = payload.find(b"\n")
            if newline >= 0:
                frame_end = newline
        if frame_end is not None and bytes(payload[frame_end + 1 :]).strip():
            raise OtaControlError("ota_ipc_response_invalid")
    if not payload:
        raise OtaControlError("ota_ipc_response_invalid")
    if frame_end is not None:
        del payload[frame_end:]
    if not payload:
        raise OtaControlError("ota_ipc_response_invalid")
    return bytes(payload)


STATUS_URL_FILENAME = "status-url"
_HTTPS_ORIGIN = re.compile(r"https://[A-Za-z0-9][A-Za-z0-9.-]*(?::[0-9]{1,5})?/?")
_DNS_LABEL = re.compile(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?")


def read_public_status_url(path: Path) -> str | None:
    """Read an optional HTTPS origin published by the host, never from MQTT."""
    try:
        descriptor = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
        with os.fdopen(descriptor, "rb") as source:
            metadata = os.fstat(source.fileno())
            if not stat.S_ISREG(metadata.st_mode) or metadata.st_uid != 0 or metadata.st_mode & 0o022:
                return None
            raw = source.read(322)
            if len(raw) > 321:
                return None
            url = raw.decode("ascii").removesuffix("\n")
    except (OSError, UnicodeDecodeError):
        return None
    if len(url) > 320 or _HTTPS_ORIGIN.fullmatch(url) is None:
        return None
    try:
        origin = urlsplit(url)
        host = origin.hostname
        if host is None or origin.port == 0 or host == "localhost" or host.endswith(".localhost"):
            return None
    except ValueError:
        return None
    try:
        address = ipaddress.ip_address(host)
    except ValueError:
        if host.replace(".", "").isdigit() or not all(
            _DNS_LABEL.fullmatch(label) for label in host.split(".")
        ):
            return None
    else:
        if address.is_loopback or address.is_unspecified or address.is_multicast:
            return None
    return f"https://{origin.netloc}/"


class ApprovedManifestFileProvider:
    """Read one host-published, read-only approved manifest envelope."""

    def __init__(self, path: str | Path) -> None:
        self.path = Path(path).expanduser()
        if not self.path.is_absolute():
            raise OtaControlError("approved_manifest_path_invalid")

    def get_approved_homeassistant_manifest(self) -> Mapping[str, Any] | None:
        path = self.path
        if _path_contains_symlink(path):
            raise OtaControlError("approved_manifest_path_invalid")
        try:
            metadata = path.stat()
        except OSError as error:
            raise OtaControlError("approved_manifest_unavailable") from error
        if not path.is_file() or metadata.st_size <= 0 or metadata.st_size > MAX_MANIFEST_BYTES:
            raise OtaControlError("approved_manifest_file_invalid")
        try:
            raw = path.read_bytes()
            document = json.loads(
                raw.decode("utf-8"),
                object_pairs_hook=_no_duplicate_object,
            )
        except OtaControlError:
            raise
        except (OSError, UnicodeDecodeError, json.JSONDecodeError) as error:
            raise OtaControlError("approved_manifest_file_invalid") from error
        if not isinstance(document, dict):
            raise OtaControlError("approved_manifest_file_invalid")
        return document


class UnixSocketOtaBridge:
    """Narrow Manager-side IPC client; no host path is accepted from MQTT."""

    def __init__(
        self,
        path: str | Path,
        *,
        timeout_s: float = DEFAULT_TIMEOUT_S,
    ) -> None:
        self.path = Path(path).expanduser()
        self.timeout_s = timeout_s
        if not self.path.is_absolute() or "\x00" in str(self.path):
            raise OtaControlError("ota_ipc_socket_path_invalid")
        if timeout_s <= 0 or timeout_s > 10:
            raise OtaControlError("ota_ipc_timeout_invalid")

    def _exchange(self, document: dict[str, object]) -> object:
        request = (
            json.dumps(
                document,
                sort_keys=True,
                separators=(",", ":"),
            ).encode("utf-8")
            + b"\n"
        )
        if len(request) > MAX_FRAME_BYTES:
            raise OtaControlError("ota_ipc_request_too_large")
        if self.path.is_symlink():
            raise OtaControlError("ota_ipc_socket_path_invalid")
        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as client:
            client.settimeout(self.timeout_s)
            try:
                client.connect(str(self.path))
                client.sendall(request)
                client.shutdown(socket.SHUT_WR)
                payload = _read_frame(client)
            except OtaControlError:
                raise
            except (OSError, TimeoutError) as error:
                raise OtaControlError("ota_ipc_unavailable") from error
        try:
            return json.loads(
                payload.decode("utf-8"),
                object_pairs_hook=_no_duplicate_object,
            )
        except OtaControlError:
            raise
        except (UnicodeDecodeError, json.JSONDecodeError, RecursionError) as error:
            raise OtaControlError("ota_ipc_response_invalid") from error

    def get_product_intent_panel(self) -> ProductIntentPanel:
        response = self._exchange(
            {"schema": PRODUCT_INTENT_REQUEST_SCHEMA, "operation": PRODUCT_INTENT_REASONS_OPERATION}
        )
        with_reasons = True
        if (
            isinstance(response, dict)
            and response.get("schema") == RESPONSE_SCHEMA
            and response.get("accepted") is False
            and response.get("code") in {
                "product_intent_fields_invalid",
                "ha_ota_ipc_request_invalid",
                "ha_ota_ipc_operation_invalid",
            }
        ):
            response = self._exchange({"schema": PRODUCT_INTENT_REQUEST_SCHEMA, "operation": "offers"})
            with_reasons = False
        error = "ota_product_intent_panel_invalid"
        expected_schema = PRODUCT_INTENT_REASONS_SCHEMA if with_reasons else PRODUCT_INTENT_SCHEMA
        expected_offer_keys = {"offer_id", "release_id", "target_tag", "next_action", "last_result"}
        if with_reasons:
            expected_offer_keys.add("unavailable_reason")
        if (
            not isinstance(response, dict) or set(response) != {"schema", "offers", "usb_eject_state"}
            or response["schema"] != expected_schema
            or response["usb_eject_state"] not in (
                "NOT_BOUND", "UNKNOWN", "EJECT_NOT_VERIFIED", "SAFE_TO_REMOVE",
            )
            or not isinstance(response["offers"], dict)
        ):
            raise OtaControlError(error)
        for component, offer in response["offers"].items():
            if (
                component not in PRODUCT_INTENT_COMPONENTS or not isinstance(offer, dict)
                or set(offer) != expected_offer_keys
                or any(not isinstance(offer[key], str) or re.fullmatch(r"[0-9a-f]{64}", offer[key]) is None
                       for key in ("offer_id", "release_id"))
                or not isinstance(offer["target_tag"], str)
                or _IMAGE_TAG_RE.fullmatch(offer["target_tag"]) is None
                or offer["next_action"] not in (*PRODUCT_INTENT_ACTIONS, None)
                or offer["last_result"] not in (
                    None, "QUEUED", "RUNNING", "CHECKED", "PREPARED", "COMMITTED", "ROLLED_BACK",
                    "NEEDS_RECOVERY", "REJECTED", "OUTCOME_UNKNOWN",
                )
                or (
                    with_reasons
                    and offer["unavailable_reason"] not in (None, JOURNAL_LIMIT_UNAVAILABLE_REASON)
                )
            ):
                raise OtaControlError(error)
        return cast(ProductIntentPanel, response)

    def submit_product_intent(self, component: str, offer_id: str, action: str) -> None:
        response = self._exchange({
            "schema": PRODUCT_INTENT_REQUEST_SCHEMA, "operation": "submit",
            "component": component, "offer_id": offer_id, "action": action,
        })
        if (
            not isinstance(response, dict) or set(response) != {"schema", "accepted"}
            or response["schema"] != PRODUCT_INTENT_SCHEMA or response["accepted"] is not True
        ):
            raise OtaControlError("ota_product_intent_rejected")

    def _request(self, document: dict[str, object]) -> OtaRuntimeSnapshot:
        response = self._exchange(document)
        expected = {
            "schema",
            "accepted",
            "code",
            "phase",
            "progress_percent",
            "error_code",
        }
        if not isinstance(response, dict) or type(response.get("accepted")) is not bool:
            raise OtaControlError("ota_ipc_response_invalid")
        versioned = document["operation"] == VERSIONED_STATUS_OPERATION and response["accepted"]
        schema = VERSIONED_STATUS_SCHEMA if versioned else RESPONSE_SCHEMA
        if versioned:
            expected.add("installed_version")
        if set(response) != expected or response["schema"] != schema:
            raise OtaControlError("ota_ipc_response_invalid")
        code = response["code"]
        if not isinstance(code, str) or _CODE_RE.fullmatch(code) is None:
            raise OtaControlError("ota_ipc_response_invalid")
        snapshot = OtaRuntimeSnapshot(
            phase=response["phase"],
            progress_percent=response["progress_percent"],
            error_code=response["error_code"],
            installed_version=response.get("installed_version"),
        ).validate()
        if response["accepted"] is not True:
            raise OtaControlError(code)
        return snapshot

    def submit_homeassistant_ota_intent(self, intent: OtaControlIntent) -> None:
        if intent.action not in {"PREPARE", "INSTALL"}:
            raise OtaControlError("ota_ipc_action_invalid")
        if _RELEASE_RE.fullmatch(intent.target_release_id) is None:
            raise OtaControlError("ota_ipc_release_invalid")
        self._request(
            {
                "schema": REQUEST_SCHEMA,
                "operation": "submit",
                "action": intent.action,
                "target_release_id": intent.target_release_id,
            }
        )

    def get_homeassistant_ota_runtime_state(self) -> OtaRuntimeSnapshot:
        try:
            return self._request({"schema": REQUEST_SCHEMA, "operation": VERSIONED_STATUS_OPERATION})
        except OtaControlError as error:
            if error.code != "ha_ota_ipc_operation_invalid":
                raise
        return self._request({"schema": REQUEST_SCHEMA, "operation": "status"})

    def get_product_ota_status(self) -> ProductOtaStatus:
        for request_schema, response_schema in (
            (PRODUCT_STATUS_LATEST_REQUEST_SCHEMA, PRODUCT_STATUS_LATEST_SCHEMA),
            (PRODUCT_STATUS_MOUNT_REQUEST_SCHEMA, PRODUCT_STATUS_MOUNT_SCHEMA),
            (PRODUCT_STATUS_MEDIA_REQUEST_SCHEMA, PRODUCT_STATUS_MEDIA_SCHEMA),
            (PRODUCT_STATUS_HISTORY_REQUEST_SCHEMA, PRODUCT_STATUS_HISTORY_SCHEMA),
            (PRODUCT_STATUS_REQUEST_SCHEMA, PRODUCT_STATUS_SCHEMA),
        ):
            response = self._exchange({"schema": request_schema, "operation": "status"})
            if (
                isinstance(response, dict)
                and response.get("schema") == RESPONSE_SCHEMA
                and response.get("accepted") is False
                and response.get("code") == "ha_ota_ipc_request_invalid"
            ):
                continue
            return _validate_product_status(response, response_schema)
        raise OtaControlError("ota_product_status_invalid")
