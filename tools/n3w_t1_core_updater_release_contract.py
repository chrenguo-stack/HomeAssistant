"""Signed single-component release data and local admission checks."""

from __future__ import annotations

import base64
import hashlib
import json
import os
import re
import stat
import subprocess
import tempfile
import time
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Any, BinaryIO, Callable, Iterator

from n3w_t1_core_stack_release import (
    COMPONENTS, StackReleaseError, build_upgrade_plan, canonical_sha256, parse_semver, validate_release,
)
from n3w_t1_core_updater_common import BROKER_UNIT, COMPOSE, SERVICES_UNIT
from n3w_t1_core_updater_v2_common import (
    MUTATION_PROFILE_IMAGE_ONLY, SHA256, ComponentTarget, UpdaterV2Error, sha256_bytes,
)
from n3w_t1_portable_image_identity import (
    MAX_ARCHIVE_BYTES, PortableImageIdentityError, parse_verified_load_archive,
)

TRUST_SCHEMA = "gh.n3w-t1-ota-release-trust/1"
INDEX_SCHEMA = "gh.n3w-t1-ota-single-component-index/1"
PREPARED_SCHEMA = "gh.n3w-t1-ota-prepared-component-release/1"
AUTHORIZATION_SCHEMA = "gh.n3w-t1-ota-install-authorization/1"
RELEASE_SCHEMA = "gh.n3w-t1-ota-single-component-release/1"
INDEX_LIMIT = 16 * 1024
RELEASE_LIMIT = 128 * 1024
ED25519_SPKI_PREFIX = bytes.fromhex("302a300506032b6570032100")
_PATH_SEGMENT = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,127}")
_CAPABILITY = re.compile(r"[A-Z][A-Z0-9_]{0,63}")
CHECKER_VERSION = "0.1.0"
CHECKER_CAPABILITIES = frozenset({"STACK_RELEASE_V1", "SINGLE_COMPONENT_RELEASE_V1"})
_IMAGE_ID = re.compile(r"sha256:[0-9a-f]{64}")


def _unique_fields(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    result: dict[str, Any] = {}
    for name, value in pairs:
        if name in result:
            raise ValueError("duplicate field")
        result[name] = value
    return result


def object_fields(value: Any, fields: set[str], reason: str) -> dict[str, Any]:
    if not isinstance(value, dict) or value.keys() != fields:
        raise UpdaterV2Error(reason)
    return value


def signed_object(raw: bytes, schema: str, fields: set[str]) -> dict[str, Any]:
    try:
        document = json.loads(raw, object_pairs_hook=_unique_fields)
    except ValueError as error:
        raise UpdaterV2Error("signed_release_json_invalid") from error
    document = object_fields(document, fields | {"schema"}, "signed_release_document_invalid")
    if document["schema"] != schema:
        raise UpdaterV2Error("signed_release_document_invalid")
    return document


def relative_path(value: Any) -> str:
    if not isinstance(value, str) or len(value) > 512 or not all(
        _PATH_SEGMENT.fullmatch(segment) for segment in value.split("/")
    ):
        raise UpdaterV2Error("signed_release_path_invalid")
    return value


def require_sha256(value: Any) -> str:
    if not isinstance(value, str) or SHA256.fullmatch(value) is None:
        raise UpdaterV2Error("signed_release_digest_invalid")
    return value


def require_unexpired(value: Any) -> int:
    if type(value) is not int or value <= time.time():
        raise UpdaterV2Error("signed_release_expired")
    return value


def trust_key(value: Any) -> bytes:
    try:
        key = base64.b64decode(value, validate=True)
    except (TypeError, ValueError) as error:
        raise UpdaterV2Error("signed_release_trust_key_invalid") from error
    return _require_ed25519_key(key)


def _require_ed25519_key(key: bytes) -> bytes:
    if (
        not isinstance(key, bytes) or len(key) != len(ED25519_SPKI_PREFIX) + 32
        or not key.startswith(ED25519_SPKI_PREFIX)
    ):
        raise UpdaterV2Error("signed_release_trust_key_invalid")
    return key


def verify_signature(key: bytes, raw: bytes, signature: bytes) -> None:
    _require_ed25519_key(key)
    if not isinstance(signature, bytes) or len(signature) != 64:
        raise UpdaterV2Error("signed_release_signature_invalid")
    try:
        with tempfile.TemporaryDirectory(prefix="n3w-release-verify-") as folder:
            directory = Path(folder)
            public, payload, signed = (directory / name for name in ("key.der", "payload", "signature"))
            for path, value in ((public, key), (payload, raw), (signed, signature)):
                path.write_bytes(value)
            result = subprocess.run(
                ("/usr/bin/openssl", "pkeyutl", "-verify", "-pubin", "-keyform", "DER",
                 "-inkey", str(public), "-rawin", "-in", str(payload), "-sigfile", str(signed)),
                env={"PATH": os.defpath}, capture_output=True, timeout=10,
            )
    except (OSError, subprocess.SubprocessError) as error:
        raise UpdaterV2Error("signed_release_verifier_unavailable") from error
    if result.returncode != 0:
        raise UpdaterV2Error("signed_release_signature_invalid")


def verify_signed_bytes(key: bytes, raw: bytes, signature: bytes, limit: int) -> None:
    if not isinstance(raw, bytes) or not raw or len(raw) > limit:
        raise UpdaterV2Error("signed_release_metadata_size_invalid")
    verify_signature(key, raw, signature)


def single_component_plan(before: Any, after: Any, component: str, release_id: str) -> dict[str, Any]:
    try:
        plan = build_upgrade_plan(before, after)
    except (StackReleaseError, ValueError, TypeError) as error:
        raise UpdaterV2Error("signed_release_stack_contract_invalid") from error
    changed = [name for name, action in plan["component_actions"].items() if action == "UPGRADE"]
    if changed != [component] or plan["to_release_id"] != release_id or plan["runtime_contract_action"] != "KEEP":
        raise UpdaterV2Error("signed_release_stack_scope_mismatch")
    if before["components"][component]["image"] == after["components"][component]["image"]:
        raise UpdaterV2Error("signed_release_target_reference_conflict")
    return plan


def predecessor_images(release: dict[str, Any], runtime_ids: Any) -> dict[str, dict[str, str]]:
    components = release["components"]
    reason = "signed_release_predecessor_image_ids_invalid"
    ids = object_fields(runtime_ids, set(components), reason)
    result = {}
    for name, component in components.items():
        identity = ids[name]
        if not isinstance(identity, str) or _IMAGE_ID.fullmatch(identity) is None:
            raise UpdaterV2Error(reason)
        result[name] = {"reference": component["image"], "runtime_id": identity}
    return result


@dataclass(frozen=True, slots=True)
class SignedMetadata:
    index: bytes
    index_signature: bytes
    manifest: bytes
    manifest_signature: bytes


@dataclass(frozen=True, slots=True)
class ReleasePin:
    index_sequence: int
    index_sha256: str
    release_id: str
    manifest_sha256: str


@dataclass(frozen=True, slots=True)
class ComponentRelease:
    pin: ReleasePin
    component: str
    predecessor_id: str
    predecessor_runtime_sha256: str
    expires_at_unix: int
    target_image: str
    platform: str
    archive_path: str
    archive_size: int
    archive_sha256: str
    compatibility_sha256: str

    def verify_archive(self, archive: BinaryIO) -> int:
        """Verify from the beginning of the same local stream the caller will use."""
        archive.seek(0)
        digest = hashlib.sha256()
        remaining = self.archive_size
        while remaining:
            block = archive.read(min(remaining, 1024 * 1024))
            if not block:
                raise UpdaterV2Error("signed_release_archive_length_mismatch")
            remaining -= len(block)
            digest.update(block)
        if archive.read(1):
            raise UpdaterV2Error("signed_release_archive_length_mismatch")
        if digest.hexdigest() != self.archive_sha256:
            raise UpdaterV2Error("signed_release_archive_digest_mismatch")
        archive.seek(0)
        unpacked_sizes: list[int] = []
        try:
            parse_verified_load_archive(
                archive, archive_sha256=self.archive_sha256, archive_size_bytes=self.archive_size,
                expected_tag=self.target_image, unpacked_sizes=unpacked_sizes,
            )
        except PortableImageIdentityError as error:
            raise UpdaterV2Error("signed_release_archive_identity_invalid") from error
        archive.seek(0)
        return max(self.archive_size, sum(unpacked_sizes))


def component_index_entries(index: dict[str, Any]) -> dict[str, dict[str, Any]]:
    if not isinstance(index["entries"], list) or not index["entries"]:
        raise UpdaterV2Error("signed_release_index_entries_invalid")
    by_digest = {}
    paths = set()
    for value in index["entries"]:
        entry = object_fields(value, {"component", "release_id", "release_sha256", "release_path"},
                              "signed_release_index_entries_invalid")
        digest = require_sha256(entry["release_sha256"])
        path = relative_path(entry["release_path"])
        require_sha256(entry["release_id"])
        if entry["component"] not in COMPONENTS or digest in by_digest or path in paths:
            raise UpdaterV2Error("signed_release_index_entries_invalid")
        by_digest[digest] = entry
        paths.add(path)
    return by_digest


def verify_component_index(raw: bytes, signature: bytes, key: bytes, minimum_sequence: int) -> dict[str, Any]:
    verify_signed_bytes(key, raw, signature, INDEX_LIMIT)
    index = signed_object(raw, INDEX_SCHEMA, {"sequence", "expires_at_unix", "entries"})
    require_unexpired(index["expires_at_unix"])
    if type(minimum_sequence) is not int or minimum_sequence < 1:
        raise UpdaterV2Error("signed_release_sequence_policy_invalid")
    sequence = index["sequence"]
    if type(sequence) is not int or sequence < minimum_sequence:
        raise UpdaterV2Error("signed_release_index_sequence_too_old")
    return index


def verify_component_release(
    metadata: SignedMetadata, *, key: bytes, minimum_sequence: int,
    updater_version: str, updater_capabilities: frozenset[str],
) -> ComponentRelease:
    """Revalidate cached signed bytes with the current host trust and updater policy."""
    index = verify_component_index(metadata.index, metadata.index_signature, key, minimum_sequence)
    verify_signed_bytes(key, metadata.manifest, metadata.manifest_signature, RELEASE_LIMIT)
    entry = component_index_entries(index).get(sha256_bytes(metadata.manifest))
    if entry is None:
        raise UpdaterV2Error("signed_release_index_manifest_binding_mismatch")
    manifest = signed_object(metadata.manifest, RELEASE_SCHEMA, {
        "component", "expires_at_unix", "predecessor", "predecessor_runtime_image_ids", "target",
        "archive", "compatibility_sha256", "minimum_updater_version", "required_updater_capabilities",
    })
    manifest_expiry = require_unexpired(manifest["expires_at_unix"])
    component = entry["component"]
    if manifest["component"] != component:
        raise UpdaterV2Error("signed_release_stack_scope_mismatch")
    before, after = manifest["predecessor"], manifest["target"]
    plan = single_component_plan(before, after, component, entry["release_id"])
    try:
        if parse_semver(updater_version) < parse_semver(manifest["minimum_updater_version"]):
            raise UpdaterV2Error("signed_release_updater_version_insufficient")
    except (StackReleaseError, ValueError) as error:
        raise UpdaterV2Error("signed_release_updater_version_invalid") from error
    capabilities = manifest["required_updater_capabilities"]
    if (
        not isinstance(capabilities, list) or not capabilities
        or not all(isinstance(value, str) and _CAPABILITY.fullmatch(value) for value in capabilities)
        or len(capabilities) != len(set(capabilities))
        or not updater_capabilities.issuperset(capabilities)
    ):
        raise UpdaterV2Error("signed_release_updater_capabilities_unsupported")
    archive = object_fields(manifest["archive"], {"path", "size_bytes", "sha256", "platform"},
                            "signed_release_archive_invalid")
    size, digest = archive["size_bytes"], require_sha256(archive["sha256"])
    target = after["components"][component]
    if (
        type(size) is not int or not 0 < size <= MAX_ARCHIVE_BYTES or archive["platform"] != target["platform"]
        or target["identity"] != {"kind": "tar_sha256", "sha256": digest}
    ):
        raise UpdaterV2Error("signed_release_archive_binding_mismatch")
    images = predecessor_images(before, manifest["predecessor_runtime_image_ids"])
    observation = {
        "release_id": plan["from_release_id"], "runtime_contract": before["runtime_contract"],
        "components": {
            name: {**images[name], "platform": before["components"][name]["platform"]}
            for name in COMPONENTS
        },
    }
    return ComponentRelease(
        pin=ReleasePin(index["sequence"], sha256_bytes(metadata.index), entry["release_id"], entry["release_sha256"]),
        component=component, predecessor_id=plan["from_release_id"],
        predecessor_runtime_sha256=canonical_sha256(observation),
        expires_at_unix=min(index["expires_at_unix"], manifest_expiry), target_image=target["image"],
        platform=target["platform"], archive_path=relative_path(archive["path"]), archive_size=size,
        archive_sha256=digest, compatibility_sha256=require_sha256(manifest["compatibility_sha256"]),
    )


@dataclass(frozen=True, slots=True)
class InstallAuthorization:
    """Locally validated intent record from the locked transaction owner."""

    transaction_id: str
    release: ReleasePin
    intent_sha256: str
    expires_at_unix: int
    consumed: bool


@dataclass(frozen=True, slots=True)
class InstallFacts:
    """Fresh host observations. Never load these fields from release or client data."""

    transaction_id: str
    intent_sha256: str
    prepared_release: ReleasePin
    predecessor_runtime_sha256: str
    compatibility_sha256: str
    authorization: InstallAuthorization | None
    recovery_ready: bool
    capacity_ready: bool


def recheck_component_install(
    metadata: SignedMetadata, facts: InstallFacts, archive: BinaryIO, *,
    key: bytes, minimum_sequence: int, updater_version: str, updater_capabilities: frozenset[str],
    archive_capacity: Callable[[int], bool] | None = None,
) -> ComponentRelease:
    """Reverify offline with fresh host facts under the lock, before consuming intent."""
    release = verify_component_release(
        metadata, key=key, minimum_sequence=minimum_sequence,
        updater_version=updater_version, updater_capabilities=updater_capabilities,
    )
    if facts.prepared_release != release.pin:
        raise UpdaterV2Error("signed_release_prepared_pin_mismatch")
    if facts.predecessor_runtime_sha256 != release.predecessor_runtime_sha256:
        raise UpdaterV2Error("signed_release_predecessor_drift")
    if facts.compatibility_sha256 != release.compatibility_sha256:
        raise UpdaterV2Error("signed_release_compatibility_unverified")
    if facts.recovery_ready is not True:
        raise UpdaterV2Error("signed_release_recovery_unverified")
    if facts.capacity_ready is not True:
        raise UpdaterV2Error("signed_release_capacity_insufficient")
    required_bytes = release.verify_archive(archive)
    if archive_capacity is not None and archive_capacity(required_bytes) is not True:
        raise UpdaterV2Error("signed_release_capacity_insufficient")
    require_unexpired(release.expires_at_unix)
    authority = facts.authorization
    if (
        not isinstance(authority, InstallAuthorization) or not facts.transaction_id
        or authority.transaction_id != facts.transaction_id
        or authority.release != release.pin or authority.consumed is not False
        or not isinstance(facts.intent_sha256, str) or SHA256.fullmatch(facts.intent_sha256) is None
        or authority.intent_sha256 != facts.intent_sha256
        or type(authority.expires_at_unix) is not int or authority.expires_at_unix <= time.time()
    ):
        raise UpdaterV2Error("signed_release_install_authorization_invalid")
    return release


@contextmanager
def _open_local_file(path: Path, *, protected: bool = False) -> Iterator[BinaryIO]:
    reason = "signed_release_local_input_unavailable"
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
        with os.fdopen(fd, "rb") as stream:
            entry = os.fstat(stream.fileno())
            if not stat.S_ISREG(entry.st_mode) or (
                protected and (entry.st_uid != os.geteuid() or entry.st_mode & 0o077 or entry.st_nlink != 1)
            ):
                raise UpdaterV2Error(reason)
            yield stream
    except OSError as error:
        raise UpdaterV2Error(reason) from error


def _read_local_file(path: Path, limit: int, *, protected: bool = False) -> bytes:
    with _open_local_file(path, protected=protected) as stream:
        raw = stream.read(limit + 1)
    if not raw or len(raw) > limit:
        raise UpdaterV2Error("signed_release_metadata_size_invalid")
    return raw


def check_cached_component_release(
    trust_policy: Path, directory: Path, archive_path: Path,
) -> dict[str, Any]:
    """Engineering check of cached files against the explicitly selected trust policy."""
    policy = signed_object(_read_local_file(trust_policy, 4096), TRUST_SCHEMA, {
        "base_url", "minimum_index_sequence", "public_key_der_base64",
    })
    metadata = _read_signed_metadata(directory, protected=False)
    release = verify_component_release(
        metadata, key=trust_key(policy["public_key_der_base64"]),
        minimum_sequence=policy["minimum_index_sequence"],
        updater_version=CHECKER_VERSION, updater_capabilities=CHECKER_CAPABILITIES,
    )
    with _open_local_file(archive_path) as archive:
        release.verify_archive(archive)
    require_unexpired(release.expires_at_unix)
    return {
        "status": "CACHED_COMPONENT_RELEASE_VERIFIED", "component": release.component,
        "release_id": release.pin.release_id, "manifest_sha256": release.pin.manifest_sha256,
        "archive_sha256": release.archive_sha256, "archive_size_bytes": release.archive_size,
    }


def _read_signed_metadata(directory: Path, *, protected: bool) -> SignedMetadata:
    return SignedMetadata(
        index=_read_local_file(directory / "index.json", INDEX_LIMIT, protected=protected),
        index_signature=_read_local_file(directory / "index.json.sig", 64, protected=protected),
        manifest=_read_local_file(directory / "release.json", RELEASE_LIMIT, protected=protected),
        manifest_signature=_read_local_file(directory / "release.json.sig", 64, protected=protected),
    )


def verified_local_component_offer(root: Path, target: ComponentTarget, baseline_sha256: str) -> ComponentRelease:
    """Read the signed identity of an operator-prepared candidate without touching its archive."""
    directory = root / "signed-releases" / target.component
    for path in (root, directory.parent, directory):
        require_private_release_directory(path)
    policy = signed_object(_read_local_file(directory.parent / "trust.json", 4096, protected=True), TRUST_SCHEMA, {
        "base_url", "minimum_index_sequence", "public_key_der_base64",
    })
    prepared = signed_object(_read_local_file(directory / "prepared.json", 4096, protected=True), PREPARED_SCHEMA, {
        "release", "target_sha256", "baseline_sha256",
    })
    release = verify_component_release(
        _read_signed_metadata(directory, protected=True), key=trust_key(policy["public_key_der_base64"]),
        minimum_sequence=policy["minimum_index_sequence"], updater_version=CHECKER_VERSION,
        updater_capabilities=CHECKER_CAPABILITIES,
    )
    if (
        release.pin != _release_pin(prepared["release"])
        or prepared["target_sha256"] != canonical_sha256(target.public())
        or prepared["baseline_sha256"] != baseline_sha256
        or release.component != target.component or release.target_image != target.target_image_ref
        or release.archive_sha256 != target.target_archive_sha256 or release.platform != target.target_platform
    ):
        raise UpdaterV2Error("signed_release_frontend_offer_drift")
    require_unexpired(release.expires_at_unix)
    return release


def require_private_release_directory(path: Path) -> None:
    try:
        entry = path.lstat()
        if (
            path.resolve(strict=True) != path or not stat.S_ISDIR(entry.st_mode)
            or entry.st_uid != os.geteuid() or entry.st_mode & 0o077
        ):
            raise UpdaterV2Error("signed_release_protected_directory_invalid")
    except OSError as error:
        raise UpdaterV2Error("signed_release_protected_directory_invalid") from error


def _release_pin(document: Any) -> ReleasePin:
    pin = object_fields(document, {"index_sequence", "index_sha256", "release_id", "manifest_sha256"},
                        "signed_release_prepared_pin_invalid")
    sequence = pin["index_sequence"]
    if type(sequence) is not int or sequence < 1:
        raise UpdaterV2Error("signed_release_prepared_pin_invalid")
    return ReleasePin(sequence, require_sha256(pin["index_sha256"]), require_sha256(pin["release_id"]),
                      require_sha256(pin["manifest_sha256"]))


def frontend_install_authority(
    directory: Path, pin: ReleasePin, authorization_id: str, transaction_id: str | None,
) -> None:
    """Check the protected install grant without opening or mutating the archive."""
    if transaction_id is None:
        prepared = signed_object(
            _read_local_file(directory / "prepared.json", 4096, protected=True), PREPARED_SCHEMA,
            {"release", "target_sha256", "baseline_sha256"},
        )
        if _release_pin(prepared["release"]) != pin:
            raise UpdaterV2Error("signed_release_frontend_install_drift")
        transaction_id = canonical_sha256(prepared)
    grant = signed_object(
        _read_local_file(directory / "install-authorization.json", 4096, protected=True),
        AUTHORIZATION_SCHEMA, {"transaction_id", "release", "intent_sha256", "expires_at_unix"},
    )
    if (
        grant["transaction_id"] != transaction_id or _release_pin(grant["release"]) != pin
        or grant["intent_sha256"] != sha256_bytes(authorization_id.encode("utf-8"))
    ):
        raise UpdaterV2Error("signed_release_frontend_install_drift")
    require_unexpired(grant["expires_at_unix"])


def read_accepted_release(directory: Path) -> dict[str, Any]:
    raw = _read_local_file(directory / "accepted-release.json", RELEASE_LIMIT, protected=True)
    try:
        return validate_release(json.loads(raw, object_pairs_hook=_unique_fields))
    except (StackReleaseError, ValueError, TypeError) as error:
        raise UpdaterV2Error("signed_release_accepted_predecessor_invalid") from error


def installed_runtime_sha256(directory: Path, snapshot: dict[str, Any]) -> str:
    return release_runtime_sha256(read_accepted_release(directory), snapshot)


def release_runtime_sha256(installed: dict[str, Any], snapshot: dict[str, Any]) -> str:
    observed_components = {}
    for name in COMPONENTS:
        runtime = snapshot["runtime"][name]
        reference = snapshot["image_bindings"][name]
        runtime_id = runtime["image_id"]
        platform = runtime["platform"]
        accepted = installed["components"][name]
        if (
            runtime["image_ref"] != reference or reference != accepted["image"]
            or platform != accepted["platform"] or not isinstance(runtime_id, str)
            or _IMAGE_ID.fullmatch(runtime_id) is None
        ):
            raise UpdaterV2Error("signed_release_accepted_predecessor_drift")
        observed_components[name] = {"reference": reference, "runtime_id": runtime_id, "platform": platform}
    runtime_contract = {
        "live_compose_path": str(COMPOSE),
        "image_binding_modes": snapshot["image_binding_modes"],
        "service_owners": {"manager": SERVICES_UNIT, "homeassistant": SERVICES_UNIT, "broker": BROKER_UNIT},
    }
    if installed["runtime_contract"] != runtime_contract:
        raise UpdaterV2Error("signed_release_accepted_predecessor_drift")
    return canonical_sha256({
        "release_id": installed["release_id"], "runtime_contract": runtime_contract,
        "components": observed_components,
    })


def unprojected_ha_commit(directory: Path, record: dict[str, Any] | None) -> dict[str, Any] | None:
    """Return the predecessor projection when a signed HA terminal still owns the update."""
    if record is None or record["status"] != "COMMITTED" or "signed_release" not in record:
        return None
    require_private_release_directory(directory)
    accepted = read_accepted_release(directory)
    accepted_ha = accepted["components"]["homeassistant"]["image"]
    if accepted_ha == record["target_image_ref"]:
        return None
    if accepted_ha != record["current_image_ref"]:
        raise UpdaterV2Error("signed_release_committed_predecessor_drift")
    return accepted


def committed_component_release(
    directory: Path, record: dict[str, Any], snapshot: dict[str, Any], *, predecessor_release_id: str | None = None,
) -> dict[str, Any]:
    """Project a committed engine ledger onto the accepted release used for the next migration."""
    pin = _release_pin(record["signed_release"])
    raw = _read_local_file(directory / "release.json", RELEASE_LIMIT, protected=True)
    if sha256_bytes(raw) != pin.manifest_sha256:
        raise UpdaterV2Error("signed_release_committed_manifest_drift")
    manifest = signed_object(raw, RELEASE_SCHEMA, {
        "component", "expires_at_unix", "predecessor", "predecessor_runtime_image_ids", "target",
        "archive", "compatibility_sha256", "minimum_updater_version", "required_updater_capabilities",
    })
    component = record["component"]
    target = manifest["target"]
    if predecessor_release_id is not None and manifest["predecessor"]["release_id"] != predecessor_release_id:
        raise UpdaterV2Error("signed_release_committed_predecessor_drift")
    if (record["status"] != "COMMITTED" or manifest["component"] != component
            or target["release_id"] != pin.release_id or not record["authorization_consumed"]):
        raise UpdaterV2Error("signed_release_committed_transaction_drift")
    release_runtime_sha256(target, snapshot)
    identities = {**manifest["predecessor_runtime_image_ids"], component: record["target_runtime_image_id"]}
    if any(snapshot["runtime"][name]["image_id"] != identities[name] for name in COMPONENTS):
        raise UpdaterV2Error("signed_release_committed_runtime_drift")
    return target


def local_compatibility_sha256(directory: Path, target: ComponentTarget) -> str:
    reason = "signed_release_compatibility_unverified"
    raw = _read_local_file(directory / "compatibility.json", RELEASE_LIMIT, protected=True)
    try:
        document = json.loads(raw, object_pairs_hook=_unique_fields)
    except ValueError as error:
        raise UpdaterV2Error(reason) from error
    review = object_fields(document, {"canonical_payload_sha256", "canonicalization", "payload"}, reason)
    payload = review["payload"]
    if not isinstance(payload, dict):
        raise UpdaterV2Error(reason)
    digest = canonical_sha256(payload)
    if (
        review["canonical_payload_sha256"] != digest
        or target.compatibility_evidence["review_evidence_sha256"] != digest
        or payload.get("schema") != "gh.n3w-t1-core-updater-compatibility/1"
        or payload.get("component") != target.component
        or payload.get("mutation_profile") != MUTATION_PROFILE_IMAGE_ONLY
        or any(payload.get(field) is not True for field in (
            "peer_contracts_compatible", "persistent_schema_compatible", "rollback_compatible",
        ))
        or any(payload.get(field) is not False for field in (
            "database_migration_required", "config_migration_required", "runtime_template_change_required",
        ))
    ):
        raise UpdaterV2Error(reason)
    return digest


@dataclass(frozen=True, slots=True)
class LocalComponentInstall:
    directory: Path
    metadata: SignedMetadata
    prepared: ReleasePin
    transaction_id: str
    predecessor_runtime_sha256: str
    compatibility_sha256: str
    key: bytes
    minimum_sequence: int

    @classmethod
    def read(
        cls, state_root: Path, target: ComponentTarget, baseline_sha256: str, snapshot: dict[str, Any],
    ) -> "LocalComponentInstall":
        root = state_root / "signed-releases"
        directory = root / target.component
        for path in (state_root, root, directory):
            require_private_release_directory(path)
        policy = signed_object(_read_local_file(root / "trust.json", 4096, protected=True), TRUST_SCHEMA, {
            "base_url", "minimum_index_sequence", "public_key_der_base64",
        })
        prepared = signed_object(
            _read_local_file(directory / "prepared.json", 4096, protected=True), PREPARED_SCHEMA,
            {"release", "target_sha256", "baseline_sha256"},
        )
        if (
            require_sha256(prepared["target_sha256"]) != canonical_sha256(target.public())
            or require_sha256(prepared["baseline_sha256"]) != baseline_sha256
        ):
            raise UpdaterV2Error("signed_release_prepared_target_drift")
        return cls(
            directory, _read_signed_metadata(directory, protected=True), _release_pin(prepared["release"]),
            canonical_sha256(prepared), installed_runtime_sha256(root, snapshot),
            local_compatibility_sha256(directory, target), trust_key(policy["public_key_der_base64"]),
            policy["minimum_index_sequence"],
        )

    def _require_target(self, release: ComponentRelease, target: ComponentTarget) -> None:
        if (
            release.component != target.component or release.target_image != target.target_image_ref
            or release.platform != target.target_platform or release.archive_sha256 != target.target_archive_sha256
        ):
            raise UpdaterV2Error("signed_release_install_target_drift")

    def archive_path(self) -> Path:
        return self.directory / "archive.tar"

    def verify_prepared_metadata(self, target: ComponentTarget) -> ComponentRelease:
        release = verify_component_release(
            self.metadata, key=self.key, minimum_sequence=self.minimum_sequence,
            updater_version=CHECKER_VERSION, updater_capabilities=CHECKER_CAPABILITIES,
        )
        self._require_target(release, target)
        if release.pin != self.prepared:
            raise UpdaterV2Error("signed_release_prepared_pin_mismatch")
        if release.predecessor_runtime_sha256 != self.predecessor_runtime_sha256:
            raise UpdaterV2Error("signed_release_predecessor_drift")
        if release.compatibility_sha256 != self.compatibility_sha256:
            raise UpdaterV2Error("signed_release_compatibility_unverified")
        return release

    def verify_prepare(
        self, target: ComponentTarget, archive_path: Path, archive_capacity: Callable[[int], bool],
    ) -> ComponentRelease:
        if archive_path != self.archive_path():
            raise UpdaterV2Error("signed_release_unprotected_install_archive")
        release = self.verify_prepared_metadata(target)
        with _open_local_file(archive_path, protected=True) as archive:
            if archive_capacity(release.verify_archive(archive)) is not True:
                raise UpdaterV2Error("signed_release_capacity_insufficient")
        require_unexpired(release.expires_at_unix)
        return release

    def verify_install(
        self, target: ComponentTarget, archive_path: Path, *, authorization_id: str, consumed: bool,
        recovery_ready: bool, archive_capacity: Callable[[int], bool], transaction_id: str | None = None,
    ) -> ComponentRelease:
        if archive_path != self.archive_path():
            raise UpdaterV2Error("signed_release_unprotected_install_archive")
        intent = sha256_bytes(authorization_id.encode("utf-8"))
        grant = signed_object(
            _read_local_file(self.directory / "install-authorization.json", 4096, protected=True),
            AUTHORIZATION_SCHEMA, {"transaction_id", "release", "intent_sha256", "expires_at_unix"},
        )
        transaction_id = self.transaction_id if transaction_id is None else transaction_id
        authority = InstallAuthorization(
            grant["transaction_id"], _release_pin(grant["release"]), grant["intent_sha256"],
            grant["expires_at_unix"], consumed,
        )
        with _open_local_file(archive_path, protected=True) as archive:
            return self.verify_install_stream(
                target, archive, transaction_id=transaction_id, intent=intent, authority=authority,
                recovery_ready=recovery_ready, capacity_ready=True, archive_capacity=archive_capacity,
            )

    def verify_install_stream(
        self, target: ComponentTarget, archive: BinaryIO, *, transaction_id: str, intent: str,
        authority: InstallAuthorization, recovery_ready: bool, capacity_ready: bool,
        archive_capacity: Callable[[int], bool] | None = None,
    ) -> ComponentRelease:
        facts = InstallFacts(
            transaction_id, intent, self.prepared, self.predecessor_runtime_sha256,
            self.compatibility_sha256, authority, recovery_ready, capacity_ready,
        )
        release = recheck_component_install(
            self.metadata, facts, archive, key=self.key, minimum_sequence=self.minimum_sequence,
            updater_version=CHECKER_VERSION, updater_capabilities=CHECKER_CAPABILITIES,
            archive_capacity=archive_capacity,
        )
        self._require_target(release, target)
        return release
