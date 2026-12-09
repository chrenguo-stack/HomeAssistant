"""Signed Node OTA release contract, Ed25519 verification, and eligibility rules."""

from __future__ import annotations

import base64
import hashlib
import json
import re
import time
from dataclasses import dataclass
from enum import StrEnum
from pathlib import Path
from typing import Any

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
from cryptography.hazmat.primitives.serialization import load_der_public_key

TRUST_SCHEMA = "gh.node-ota.trust/1"
INDEX_SCHEMA = "gh.node-ota.index/1"
RELEASE_SCHEMA = "gh.node-ota.release/1"
COMMAND_SCHEMA = "gh.node-ota.command/1"
STATUS_SCHEMA = "gh.node-ota.status/1"

INDEX_MAX_BYTES = 16 * 1024
RELEASE_MAX_BYTES = 32 * 1024
FIRMWARE_MIN_BYTES = 64 * 1024
FIRMWARE_MAX_BYTES = 4 * 1024 * 1024
FIRMWARE_FORMAT_ESP32C6_APP = "esp32c6-app"
ESP_IMAGE_MAGIC_BYTE = 0xE9
ED25519_SPKI_PREFIX = bytes.fromhex("302a300506032b6570032100")
ED25519_SIGNATURE_BYTES = 64

_HARDWARE_MODEL_RE = re.compile(r"^[a-z0-9][a-z0-9-]{2,63}$")
_ID_RE = re.compile(r"^[A-Za-z0-9_-]{3,64}$")
_JOB_ID_RE = re.compile(r"^[A-Za-z0-9_-]{8,64}$")
_TOKEN_RE = re.compile(r"^[A-Za-z0-9_-]{16,128}$")
_SHA256_RE = re.compile(r"^[0-9a-f]{64}$")
_GIT_SHA_RE = re.compile(r"^[0-9a-f]{40}$")
_ERROR_CODE_RE = re.compile(r"^[a-z0-9_]{1,64}$")
_PATH_SEGMENT_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,127}$")
_HTTPS_ORIGIN_RE = re.compile(r"^https://[^\s?#]+$")
_HTTPS_URL_RE = re.compile(r"^https://[^\s#]+$")

ALLOWED_STATUS_STATES = frozenset(
    {
        "IDLE",
        "ACCEPTED",
        "DOWNLOADING",
        "VERIFYING",
        "FLASHING",
        "REBOOTING",
        "SUCCEEDED",
        "ALREADY_INSTALLED",
        "REJECTED",
        "FAILED",
        "ROLLED_BACK",
    }
)


class NodeOtaContractError(ValueError):
    """Fail-closed validation error carrying a stable machine-readable reason code."""

    def __init__(self, code: str, detail: str | None = None) -> None:
        self.code = code
        self.detail = detail or code
        super().__init__(f"{code}: {self.detail}" if detail else code)


class NodeUpgradeDecision(StrEnum):
    UPGRADE_AVAILABLE = "UPGRADE_AVAILABLE"
    ALREADY_UP_TO_DATE = "ALREADY_UP_TO_DATE"
    HARDWARE_MODEL_MISMATCH = "HARDWARE_MODEL_MISMATCH"
    DOWNGRADE_REJECTED = "DOWNGRADE_REJECTED"
    INCOMPATIBLE_SOURCE_SEQ = "INCOMPATIBLE_SOURCE_SEQ"


@dataclass(frozen=True, slots=True)
class NodeOtaTrustPolicy:
    base_url: str
    minimum_index_sequence: int
    public_key_der: bytes

    @property
    def raw_public_key(self) -> bytes:
        return self.public_key_der[len(ED25519_SPKI_PREFIX) :]

    @property
    def public_key_sha256(self) -> str:
        return hashlib.sha256(self.public_key_der).hexdigest()


@dataclass(frozen=True, slots=True)
class NodeOtaIndexEntry:
    hardware_model: str
    fw_version: str
    fw_build_seq: int
    release_path: str
    release_sha256: str


@dataclass(frozen=True, slots=True)
class NodeOtaIndex:
    sequence: int
    expires_at_unix: int
    entries: tuple[NodeOtaIndexEntry, ...]
    raw_sha256: str

    def entry_for_model(self, hardware_model: str) -> NodeOtaIndexEntry | None:
        for entry in self.entries:
            if entry.hardware_model == hardware_model:
                return entry
        return None


@dataclass(frozen=True, slots=True)
class NodeOtaFirmwareSpec:
    path: str
    format: str
    size_bytes: int
    sha256: str


@dataclass(frozen=True, slots=True)
class NodeOtaRelease:
    hardware_model: str
    fw_version: str
    fw_build_seq: int
    minimum_from_seq: int
    expires_at_unix: int
    source_commit_sha: str
    release_notes: str
    firmware: NodeOtaFirmwareSpec
    raw_sha256: str


@dataclass(frozen=True, slots=True)
class NodeOtaEligibility:
    decision: NodeUpgradeDecision
    eligible: bool
    reason: str


@dataclass(frozen=True, slots=True)
class VerifiedNodeOtaChannel:
    index: NodeOtaIndex
    entry: NodeOtaIndexEntry
    release: NodeOtaRelease
    firmware_path: Path


def canonical_json_bytes(document: dict[str, Any]) -> bytes:
    return (
        json.dumps(
            document,
            ensure_ascii=False,
            separators=(",", ":"),
            sort_keys=True,
        ).encode("utf-8")
        + b"\n"
    )


def _unique_object_pairs(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for key, value in pairs:
        if key in out:
            raise ValueError(f"duplicate JSON field: {key}")
        out[key] = value
    return out


def _parse_strict_object(
    raw: bytes, *, max_bytes: int, schema: str, required_fields: set[str]
) -> dict[str, Any]:
    if not isinstance(raw, bytes) or len(raw) == 0 or len(raw) > max_bytes:
        raise NodeOtaContractError("node_ota_document_size_invalid")
    try:
        parsed = json.loads(raw.decode("utf-8"), object_pairs_hook=_unique_object_pairs)
    except (UnicodeDecodeError, ValueError) as exc:
        raise NodeOtaContractError("node_ota_json_invalid", str(exc)) from exc
    if not isinstance(parsed, dict):
        raise NodeOtaContractError("node_ota_document_not_object")
    expected_keys = required_fields | {"schema"}
    if set(parsed.keys()) != expected_keys:
        raise NodeOtaContractError("node_ota_fields_invalid")
    if parsed["schema"] != schema:
        raise NodeOtaContractError("node_ota_schema_invalid")
    return parsed


def _require_int(value: Any, *, minimum: int, maximum: int, code: str) -> int:
    if type(value) is not int or not (minimum <= value <= maximum):
        raise NodeOtaContractError(code)
    return value


def _require_str(value: Any, *, min_len: int, max_len: int, code: str) -> str:
    if not isinstance(value, str) or not (min_len <= len(value) <= max_len):
        raise NodeOtaContractError(code)
    return value


def _require_regex(value: Any, pattern: re.Pattern[str], code: str) -> str:
    if not isinstance(value, str) or pattern.fullmatch(value) is None:
        raise NodeOtaContractError(code)
    return value


def validate_relative_path(value: Any) -> str:
    if not isinstance(value, str) or not (1 <= len(value) <= 512):
        raise NodeOtaContractError("node_ota_path_invalid")
    if value.startswith("/") or "\\" in value:
        raise NodeOtaContractError("node_ota_path_invalid")
    segments = value.split("/")
    if not segments or any(
        seg in {"", ".", ".."} or _PATH_SEGMENT_RE.fullmatch(seg) is None for seg in segments
    ):
        raise NodeOtaContractError("node_ota_path_invalid")
    return value


def validate_ed25519_spki_der(key_der: bytes) -> Ed25519PublicKey:
    if (
        not isinstance(key_der, bytes)
        or len(key_der) != len(ED25519_SPKI_PREFIX) + 32
        or not key_der.startswith(ED25519_SPKI_PREFIX)
    ):
        raise NodeOtaContractError("node_ota_trust_key_invalid")
    try:
        loaded = load_der_public_key(key_der)
    except ValueError as exc:
        raise NodeOtaContractError("node_ota_trust_key_invalid", str(exc)) from exc
    if not isinstance(loaded, Ed25519PublicKey):
        raise NodeOtaContractError("node_ota_trust_key_invalid")
    return loaded


def verify_ed25519_signature(public_key_der: bytes, payload: bytes, signature: bytes) -> None:
    key = validate_ed25519_spki_der(public_key_der)
    if not isinstance(signature, bytes) or len(signature) != ED25519_SIGNATURE_BYTES:
        raise NodeOtaContractError("node_ota_signature_invalid")
    try:
        key.verify(signature, payload)
    except InvalidSignature as exc:
        raise NodeOtaContractError("node_ota_signature_invalid") from exc


def parse_trust_policy(raw: bytes) -> NodeOtaTrustPolicy:
    doc = _parse_strict_object(
        raw,
        max_bytes=INDEX_MAX_BYTES,
        schema=TRUST_SCHEMA,
        required_fields={"base_url", "minimum_index_sequence", "public_key_der_base64"},
    )
    base_url = _require_regex(doc["base_url"], _HTTPS_ORIGIN_RE, "node_ota_base_url_invalid")
    if not (10 <= len(base_url) <= 256):
        raise NodeOtaContractError("node_ota_base_url_invalid")
    minimum_seq = _require_int(
        doc["minimum_index_sequence"],
        minimum=1,
        maximum=4294967295,
        code="node_ota_sequence_invalid",
    )
    key_b64 = _require_str(
        doc["public_key_der_base64"],
        min_len=56,
        max_len=64,
        code="node_ota_trust_key_invalid",
    )
    try:
        key_der = base64.b64decode(key_b64, validate=True)
    except (TypeError, ValueError) as exc:
        raise NodeOtaContractError("node_ota_trust_key_invalid") from exc
    validate_ed25519_spki_der(key_der)
    return NodeOtaTrustPolicy(
        base_url=base_url.rstrip("/"),
        minimum_index_sequence=minimum_seq,
        public_key_der=key_der,
    )


def verify_node_ota_index(
    trust: NodeOtaTrustPolicy,
    index_raw: bytes,
    index_sig: bytes,
    *,
    now_unix: int | None = None,
    highest_observed_sequence: int = 0,
) -> NodeOtaIndex:
    verify_ed25519_signature(trust.public_key_der, index_raw, index_sig)
    doc = _parse_strict_object(
        index_raw,
        max_bytes=INDEX_MAX_BYTES,
        schema=INDEX_SCHEMA,
        required_fields={"sequence", "expires_at_unix", "entries"},
    )
    now = int(time.time()) if now_unix is None else now_unix
    sequence = _require_int(doc["sequence"], minimum=1, maximum=4294967295, code="node_ota_sequence_invalid")
    if sequence < trust.minimum_index_sequence:
        raise NodeOtaContractError("node_ota_index_sequence_below_minimum")
    if sequence < highest_observed_sequence:
        raise NodeOtaContractError("node_ota_index_sequence_rollback")
    expires_at = _require_int(
        doc["expires_at_unix"], minimum=1, maximum=1 << 62, code="node_ota_expiry_invalid"
    )
    if expires_at <= now:
        raise NodeOtaContractError("node_ota_index_expired")

    raw_entries = doc["entries"]
    if not isinstance(raw_entries, list) or not (1 <= len(raw_entries) <= 32):
        raise NodeOtaContractError("node_ota_entries_invalid")

    seen_models: set[str] = set()
    seen_paths: set[str] = set()
    seen_digests: set[str] = set()
    parsed_entries: list[NodeOtaIndexEntry] = []
    for item in raw_entries:
        if not isinstance(item, dict) or set(item.keys()) != {
            "hardware_model",
            "fw_version",
            "fw_build_seq",
            "release_path",
            "release_sha256",
        }:
            raise NodeOtaContractError("node_ota_entry_fields_invalid")
        model = _require_regex(item["hardware_model"], _HARDWARE_MODEL_RE, "node_ota_hardware_model_invalid")
        fw_version = _require_str(
            item["fw_version"], min_len=1, max_len=64, code="node_ota_fw_version_invalid"
        )
        fw_build_seq = _require_int(
            item["fw_build_seq"],
            minimum=1,
            maximum=4294967295,
            code="node_ota_fw_build_seq_invalid",
        )
        release_path = validate_relative_path(item["release_path"])
        release_sha256 = _require_regex(item["release_sha256"], _SHA256_RE, "node_ota_digest_invalid")
        if model in seen_models:
            raise NodeOtaContractError("node_ota_duplicate_hardware_model")
        if release_path in seen_paths or release_sha256 in seen_digests:
            raise NodeOtaContractError("node_ota_duplicate_release_reference")
        seen_models.add(model)
        seen_paths.add(release_path)
        seen_digests.add(release_sha256)
        parsed_entries.append(
            NodeOtaIndexEntry(
                hardware_model=model,
                fw_version=fw_version,
                fw_build_seq=fw_build_seq,
                release_path=release_path,
                release_sha256=release_sha256,
            )
        )

    return NodeOtaIndex(
        sequence=sequence,
        expires_at_unix=expires_at,
        entries=tuple(parsed_entries),
        raw_sha256=hashlib.sha256(index_raw).hexdigest(),
    )


def verify_node_ota_release(
    trust: NodeOtaTrustPolicy,
    index_entry: NodeOtaIndexEntry | None,
    release_raw: bytes,
    release_sig: bytes,
    *,
    now_unix: int | None = None,
) -> NodeOtaRelease:
    verify_ed25519_signature(trust.public_key_der, release_raw, release_sig)
    raw_sha256 = hashlib.sha256(release_raw).hexdigest()
    if index_entry is not None and raw_sha256 != index_entry.release_sha256:
        raise NodeOtaContractError("node_ota_release_digest_mismatch")

    doc = _parse_strict_object(
        release_raw,
        max_bytes=RELEASE_MAX_BYTES,
        schema=RELEASE_SCHEMA,
        required_fields={
            "hardware_model",
            "fw_version",
            "fw_build_seq",
            "minimum_from_seq",
            "expires_at_unix",
            "source_commit_sha",
            "release_notes",
            "firmware",
        },
    )
    now = int(time.time()) if now_unix is None else now_unix
    model = _require_regex(doc["hardware_model"], _HARDWARE_MODEL_RE, "node_ota_hardware_model_invalid")
    fw_version = _require_str(doc["fw_version"], min_len=1, max_len=64, code="node_ota_fw_version_invalid")
    fw_build_seq = _require_int(
        doc["fw_build_seq"],
        minimum=1,
        maximum=4294967295,
        code="node_ota_fw_build_seq_invalid",
    )
    minimum_from_seq = _require_int(
        doc["minimum_from_seq"],
        minimum=0,
        maximum=4294967295,
        code="node_ota_minimum_from_seq_invalid",
    )
    if minimum_from_seq >= fw_build_seq:
        raise NodeOtaContractError("node_ota_minimum_from_seq_invalid")
    expires_at = _require_int(
        doc["expires_at_unix"], minimum=1, maximum=1 << 62, code="node_ota_expiry_invalid"
    )
    if expires_at <= now:
        raise NodeOtaContractError("node_ota_release_expired")
    source_commit_sha = _require_regex(doc["source_commit_sha"], _GIT_SHA_RE, "node_ota_commit_sha_invalid")
    release_notes = _require_str(
        doc["release_notes"], min_len=1, max_len=512, code="node_ota_release_notes_invalid"
    )

    fw_obj = doc["firmware"]
    if not isinstance(fw_obj, dict) or set(fw_obj.keys()) != {"path", "format", "size_bytes", "sha256"}:
        raise NodeOtaContractError("node_ota_firmware_fields_invalid")
    fw_path = validate_relative_path(fw_obj["path"])
    fw_format = fw_obj["format"]
    if fw_format != FIRMWARE_FORMAT_ESP32C6_APP:
        raise NodeOtaContractError("node_ota_firmware_format_invalid")
    fw_size = _require_int(
        fw_obj["size_bytes"],
        minimum=FIRMWARE_MIN_BYTES,
        maximum=FIRMWARE_MAX_BYTES,
        code="node_ota_firmware_size_invalid",
    )
    fw_sha256 = _require_regex(fw_obj["sha256"], _SHA256_RE, "node_ota_digest_invalid")

    if index_entry is not None:
        if model != index_entry.hardware_model:
            raise NodeOtaContractError("node_ota_index_release_model_mismatch")
        if fw_version != index_entry.fw_version or fw_build_seq != index_entry.fw_build_seq:
            raise NodeOtaContractError("node_ota_index_release_version_mismatch")

    return NodeOtaRelease(
        hardware_model=model,
        fw_version=fw_version,
        fw_build_seq=fw_build_seq,
        minimum_from_seq=minimum_from_seq,
        expires_at_unix=expires_at,
        source_commit_sha=source_commit_sha,
        release_notes=release_notes,
        firmware=NodeOtaFirmwareSpec(
            path=fw_path,
            format=fw_format,
            size_bytes=fw_size,
            sha256=fw_sha256,
        ),
        raw_sha256=raw_sha256,
    )


def verify_node_ota_firmware_file(release: NodeOtaRelease, firmware_path: Path) -> None:
    if not firmware_path.is_file():
        raise NodeOtaContractError("node_ota_firmware_missing")
    hasher = hashlib.sha256()
    total = 0
    first_byte: int | None = None
    with firmware_path.open("rb") as handle:
        while True:
            chunk = handle.read(65536)
            if not chunk:
                break
            if first_byte is None:
                first_byte = chunk[0]
            total += len(chunk)
            if total > FIRMWARE_MAX_BYTES:
                raise NodeOtaContractError("node_ota_firmware_size_mismatch")
            hasher.update(chunk)
    if total != release.firmware.size_bytes:
        raise NodeOtaContractError("node_ota_firmware_size_mismatch")
    if first_byte != ESP_IMAGE_MAGIC_BYTE:
        raise NodeOtaContractError("node_ota_firmware_magic_invalid")
    if hasher.hexdigest() != release.firmware.sha256:
        raise NodeOtaContractError("node_ota_firmware_digest_mismatch")


def _resolve_contained_path(base_dir: Path, relative: str) -> Path:
    validated = validate_relative_path(relative)
    root = base_dir.resolve()
    resolved = (root / validated).resolve()
    try:
        resolved.relative_to(root)
    except ValueError as exc:
        raise NodeOtaContractError("node_ota_path_escape") from exc
    return resolved


def verify_node_ota_channel_dir(
    trust: NodeOtaTrustPolicy,
    channel_dir: Path,
    *,
    hardware_model: str,
    now_unix: int | None = None,
    highest_observed_sequence: int = 0,
) -> VerifiedNodeOtaChannel:
    _require_regex(hardware_model, _HARDWARE_MODEL_RE, "node_ota_hardware_model_invalid")
    index_path = _resolve_contained_path(channel_dir, "index.json")
    index_sig_path = _resolve_contained_path(channel_dir, "index.json.sig")
    if not index_path.is_file() or not index_sig_path.is_file():
        raise NodeOtaContractError("node_ota_index_missing")
    index = verify_node_ota_index(
        trust,
        index_path.read_bytes(),
        index_sig_path.read_bytes(),
        now_unix=now_unix,
        highest_observed_sequence=highest_observed_sequence,
    )
    entry = index.entry_for_model(hardware_model)
    if entry is None:
        raise NodeOtaContractError("node_ota_hardware_model_not_in_index")
    release_path = _resolve_contained_path(channel_dir, entry.release_path)
    release_sig_path = _resolve_contained_path(channel_dir, f"{entry.release_path}.sig")
    if not release_path.is_file() or not release_sig_path.is_file():
        raise NodeOtaContractError("node_ota_release_missing")
    release = verify_node_ota_release(
        trust,
        entry,
        release_path.read_bytes(),
        release_sig_path.read_bytes(),
        now_unix=now_unix,
    )
    firmware_path = _resolve_contained_path(channel_dir, release.firmware.path)
    verify_node_ota_firmware_file(release, firmware_path)
    return VerifiedNodeOtaChannel(
        index=index,
        entry=entry,
        release=release,
        firmware_path=firmware_path,
    )


def evaluate_node_upgrade_eligibility(
    release: NodeOtaRelease,
    *,
    node_hardware_model: str,
    node_fw_version: str,
    node_fw_build_seq: int,
) -> NodeOtaEligibility:
    _require_regex(node_hardware_model, _HARDWARE_MODEL_RE, "node_ota_hardware_model_invalid")
    _require_str(node_fw_version, min_len=1, max_len=64, code="node_ota_fw_version_invalid")
    _require_int(node_fw_build_seq, minimum=0, maximum=4294967295, code="node_ota_fw_build_seq_invalid")

    if node_hardware_model != release.hardware_model:
        return NodeOtaEligibility(
            decision=NodeUpgradeDecision.HARDWARE_MODEL_MISMATCH,
            eligible=False,
            reason=f"node model {node_hardware_model} != release model {release.hardware_model}",
        )
    if node_fw_build_seq < release.minimum_from_seq:
        return NodeOtaEligibility(
            decision=NodeUpgradeDecision.INCOMPATIBLE_SOURCE_SEQ,
            eligible=False,
            reason=(
                f"node build_seq {node_fw_build_seq} < release minimum_from_seq {release.minimum_from_seq}"
            ),
        )
    if node_fw_build_seq > release.fw_build_seq:
        return NodeOtaEligibility(
            decision=NodeUpgradeDecision.DOWNGRADE_REJECTED,
            eligible=False,
            reason=f"node build_seq {node_fw_build_seq} > target build_seq {release.fw_build_seq}",
        )
    if node_fw_build_seq == release.fw_build_seq:
        if node_fw_version == release.fw_version:
            return NodeOtaEligibility(
                decision=NodeUpgradeDecision.ALREADY_UP_TO_DATE,
                eligible=False,
                reason="node is already running target fw_version and fw_build_seq",
            )
        return NodeOtaEligibility(
            decision=NodeUpgradeDecision.DOWNGRADE_REJECTED,
            eligible=False,
            reason=(
                f"same build_seq {node_fw_build_seq} with different fw_version "
                f"({node_fw_version} vs {release.fw_version}); increment fw_build_seq"
            ),
        )
    return NodeOtaEligibility(
        decision=NodeUpgradeDecision.UPGRADE_AVAILABLE,
        eligible=True,
        reason=(
            f"upgrade {node_fw_version} (seq={node_fw_build_seq}) -> "
            f"{release.fw_version} (seq={release.fw_build_seq})"
        ),
    )


def validate_node_ota_command(raw: bytes, *, now_unix: int | None = None) -> dict[str, Any]:
    doc = _parse_strict_object(
        raw,
        max_bytes=4096,
        schema=COMMAND_SCHEMA,
        required_fields={
            "job_id",
            "node_id",
            "hardware_model",
            "fw_version",
            "fw_build_seq",
            "expires_at_unix",
            "release_url",
            "release_sig_url",
            "firmware_url",
            "firmware_sha256",
            "firmware_size_bytes",
            "download_token",
        },
    )
    _require_regex(doc["job_id"], _JOB_ID_RE, "node_ota_job_id_invalid")
    _require_regex(doc["node_id"], _ID_RE, "node_ota_node_id_invalid")
    _require_regex(doc["hardware_model"], _HARDWARE_MODEL_RE, "node_ota_hardware_model_invalid")
    _require_str(doc["fw_version"], min_len=1, max_len=64, code="node_ota_fw_version_invalid")
    _require_int(doc["fw_build_seq"], minimum=1, maximum=4294967295, code="node_ota_fw_build_seq_invalid")
    expires_at = _require_int(
        doc["expires_at_unix"], minimum=1, maximum=1 << 62, code="node_ota_expiry_invalid"
    )
    now = int(time.time()) if now_unix is None else now_unix
    if expires_at <= now:
        raise NodeOtaContractError("node_ota_command_expired")
    for key in ("release_url", "release_sig_url", "firmware_url"):
        url = _require_regex(doc[key], _HTTPS_URL_RE, "node_ota_url_invalid")
        if not (12 <= len(url) <= 512):
            raise NodeOtaContractError("node_ota_url_invalid")
    _require_regex(doc["firmware_sha256"], _SHA256_RE, "node_ota_digest_invalid")
    _require_int(
        doc["firmware_size_bytes"],
        minimum=FIRMWARE_MIN_BYTES,
        maximum=FIRMWARE_MAX_BYTES,
        code="node_ota_firmware_size_invalid",
    )
    _require_regex(doc["download_token"], _TOKEN_RE, "node_ota_download_token_invalid")
    return doc


def validate_node_ota_status(raw: bytes) -> dict[str, Any]:
    doc = _parse_strict_object(
        raw,
        max_bytes=4096,
        schema=STATUS_SCHEMA,
        required_fields={
            "node_id",
            "hardware_model",
            "current_fw_version",
            "current_fw_build_seq",
            "job_id",
            "state",
            "progress_pct",
            "error_code",
            "target_fw_version",
            "target_fw_build_seq",
        },
    )
    _require_regex(doc["node_id"], _ID_RE, "node_ota_node_id_invalid")
    _require_regex(doc["hardware_model"], _HARDWARE_MODEL_RE, "node_ota_hardware_model_invalid")
    _require_str(doc["current_fw_version"], min_len=1, max_len=64, code="node_ota_fw_version_invalid")
    _require_int(
        doc["current_fw_build_seq"], minimum=0, maximum=4294967295, code="node_ota_fw_build_seq_invalid"
    )
    if doc["job_id"] is not None:
        _require_regex(doc["job_id"], _JOB_ID_RE, "node_ota_job_id_invalid")
    if doc["state"] not in ALLOWED_STATUS_STATES:
        raise NodeOtaContractError("node_ota_status_state_invalid")
    _require_int(doc["progress_pct"], minimum=0, maximum=100, code="node_ota_progress_invalid")
    if doc["error_code"] is not None:
        _require_regex(doc["error_code"], _ERROR_CODE_RE, "node_ota_error_code_invalid")
    if doc["target_fw_version"] is not None:
        _require_str(doc["target_fw_version"], min_len=1, max_len=64, code="node_ota_fw_version_invalid")
    if doc["target_fw_build_seq"] is not None:
        _require_int(
            doc["target_fw_build_seq"], minimum=1, maximum=4294967295, code="node_ota_fw_build_seq_invalid"
        )
    return doc
