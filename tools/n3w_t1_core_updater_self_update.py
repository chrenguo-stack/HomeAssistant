"""Offline verification and immutable archiving of signed Updater releases."""

from __future__ import annotations

import fcntl
import io
import os
import re
import stat
import tempfile
import zipfile
import zlib
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from types import MappingProxyType

from n3w_t1_core_stack_release import GIT_SHA, STACK_RELEASE_SCHEMA, StackReleaseError, parse_semver
from n3w_t1_core_updater_broker_state import BROKER_TX_SCHEMA
from n3w_t1_core_updater_bootstrap import INSTALLED_RECORD, INSTALLED_SCHEMA, registered_maintenance_idle
from n3w_t1_core_updater_common import TARGET_SCHEMA, TX_SCHEMA
from n3w_t1_core_updater_ha_ipc import APPROVED_MANIFEST_SCHEMA, read_local_release_input
from n3w_t1_core_updater_ha_usb_state import HA_USB_TX_SCHEMA
from n3w_t1_core_updater_manager_data import MANAGER_RECOVERY_GUARD, MANAGER_TARGET_ACCEPTANCE_CAPABILITY
from n3w_t1_core_updater_release_contract import (
    CHECKER_CAPABILITIES,
    RELEASE_LIMIT,
    _read_local_file,
    object_fields,
    require_private_release_directory,
    require_sha256,
    require_unexpired,
    signed_object,
    trust_key,
    verify_signed_bytes,
)
from n3w_t1_core_updater_signed_release import (
    CHECKER_CAPABILITIES as HA_CHECKER_CAPABILITIES,
    _distribution_policy,
)
from n3w_t1_core_updater_v2_common import TARGET_SCHEMA_V2, TX_SCHEMA_V2, UpdaterV2Error, sha256_bytes

RELEASE_SCHEMA = "gh.n3w-t1-core-updater-release/1"
TRUST_SCHEMA = "gh.n3w-t1-core-updater-trust/1"
TRIAL_AUTHORIZATION_SCHEMA = "gh.n3w-t1-core-updater-trial-authorization/1"
RELEASE_MANIFEST = "manifest.json"
RELEASE_SIGNATURE = "manifest.sig"
RECOVERY_PACKAGE = "recovery.zip"
CHECKER_MEMBER = "n3w_t1_core_updater_release_contract.py"
MAX_ARCHIVE_BYTES = 16 * 1024 * 1024
MAX_PAYLOAD_BYTES = 32 * 1024 * 1024
_LOCAL_POLICY_LIMIT = 4096
_COMPRESSION = {zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED}
_ARTIFACT_NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,127}")
_SCHEMA_NAME = re.compile(r"gh\.[a-z0-9.-]{1,100}/[1-9][0-9]{0,5}")
_CAPABILITY_NAME = re.compile(r"[A-Z][A-Z0-9_]{0,63}")
REQUIRED_TARGET_SCHEMAS = frozenset({TARGET_SCHEMA, TARGET_SCHEMA_V2, APPROVED_MANIFEST_SCHEMA})
REQUIRED_TRANSACTION_SCHEMAS = frozenset({TX_SCHEMA, TX_SCHEMA_V2, HA_USB_TX_SCHEMA, BROKER_TX_SCHEMA})
REQUIRED_STACK_RELEASE_SCHEMAS = frozenset({STACK_RELEASE_SCHEMA})
REQUIRED_CAPABILITIES = CHECKER_CAPABILITIES | HA_CHECKER_CAPABILITIES | {
    MANAGER_RECOVERY_GUARD, MANAGER_TARGET_ACCEPTANCE_CAPABILITY,
}
_RELEASE_FIELDS = {
    "updater_version", "source_head", "updater_pyz_sha256", "checker_version", "checker_sha256",
    "artifact_id", "artifact_name", "artifact_digest_sha256", "artifact_size_bytes", "recovery_manifest_sha256",
    "supported_target_schemas", "supported_transaction_schemas", "supported_stack_release_schemas",
    "capabilities", "release_state", "expires_at_unix", "predecessor",
}


def _updater_trust_key(state_root: Path) -> bytes:
    policy = signed_object(
        read_local_release_input(state_root / "updater-trust.json", limit=_LOCAL_POLICY_LIMIT, private=True),
        TRUST_SCHEMA, {"public_key_der_base64"},
    )
    updater_key = trust_key(policy["public_key_der_base64"])
    business_path = state_root / "signed-releases" / "trust.json"
    try:
        business_path.lstat()
    except FileNotFoundError:
        return updater_key
    _, _, _, business_key = _distribution_policy(business_path, private=True)
    if business_key == updater_key:
        raise UpdaterV2Error("updater_release_shared_business_key")
    return updater_key


@dataclass(frozen=True)
class VerifiedUpdaterRelease:
    updater_version: str
    source_head: str
    updater_pyz_sha256: str
    checker_version: str
    artifact_id: int
    artifact_digest_sha256: str
    expires_at_unix: int
    predecessor_version: str
    predecessor_pyz_sha256: str
    manifest: bytes
    signature: bytes
    payload: Mapping[str, bytes]

    def public(self) -> dict:
        return {
            "status": "PASS",
            "updater_version": self.updater_version,
            "source_head": self.source_head,
            "updater_pyz_sha256": self.updater_pyz_sha256,
            "checker_version": self.checker_version,
            "artifact_id": self.artifact_id,
            "artifact_digest_sha256": self.artifact_digest_sha256,
            "manifest_sha256": sha256_bytes(self.manifest),
        }


def _version(value: object) -> tuple[int, int, int]:
    if not isinstance(value, str) or len(value) > 64:
        raise UpdaterV2Error("updater_release_version_invalid")
    try:
        return parse_semver(value)
    except StackReleaseError as error:
        raise UpdaterV2Error("updater_release_version_invalid") from error


def _require_compatibility(value: object, pattern: re.Pattern, required: frozenset[str]) -> None:
    if (
        not isinstance(value, list)
        or not all(isinstance(item, str) and pattern.fullmatch(item) for item in value)
        or len(value) != len(set(value))
        or not required.issubset(value)
    ):
        raise UpdaterV2Error("updater_release_compatibility_unsupported")


def _read_member(archive: zipfile.ZipFile, entry: zipfile.ZipInfo, limit: int) -> bytes:
    if (
        not 0 < entry.file_size <= limit or entry.flag_bits & 1
        or stat.S_IFMT(entry.external_attr >> 16) not in {0, stat.S_IFREG}
        or entry.compress_type not in _COMPRESSION
    ):
        raise UpdaterV2Error("updater_release_archive_member_invalid")
    with archive.open(entry) as stream:
        content = stream.read(entry.file_size + 1)
    if len(content) != entry.file_size:
        raise UpdaterV2Error("updater_release_archive_member_invalid")
    return content


def _verify_payload(package: Path, release: dict) -> dict[str, bytes]:
    from n3w_t1_core_updater_ha_recovery_deploy import ARCHIVE, DESTINATIONS, MANIFEST, SCHEMA

    raw = _read_local_file(package / RECOVERY_PACKAGE, MAX_ARCHIVE_BYTES)
    if len(raw) != release["artifact_size_bytes"] or sha256_bytes(raw) != release["artifact_digest_sha256"]:
        raise UpdaterV2Error("updater_release_archive_binding_mismatch")
    try:
        with zipfile.ZipFile(io.BytesIO(raw)) as archive:
            entries = archive.infolist()
            if (
                len(entries) != len(DESTINATIONS) + 1
                or {entry.filename for entry in entries} != {*DESTINATIONS, MANIFEST}
                or any(entry.filename != entry.orig_filename for entry in entries)
                or sum(entry.file_size for entry in entries) > MAX_PAYLOAD_BYTES
            ):
                raise UpdaterV2Error("updater_release_archive_members_mismatch")
            manifest = _read_member(archive, archive.getinfo(MANIFEST), RELEASE_LIMIT)
            if sha256_bytes(manifest) != release["recovery_manifest_sha256"]:
                raise UpdaterV2Error("updater_release_recovery_manifest_mismatch")
            binding = signed_object(manifest, SCHEMA, {"source_head", "files"})
            if binding["source_head"] != release["source_head"]:
                raise UpdaterV2Error("updater_release_source_head_mismatch")
            payload = {
                name: _read_member(archive, archive.getinfo(name), MAX_PAYLOAD_BYTES)
                for name in DESTINATIONS
            }
        file_digests = {name: sha256_bytes(content) for name, content in payload.items()}
        if binding["files"] != file_digests or file_digests[ARCHIVE] != release["updater_pyz_sha256"]:
            raise UpdaterV2Error("updater_release_payload_digest_mismatch")
        with zipfile.ZipFile(io.BytesIO(payload[ARCHIVE])) as pyz:
            checker = [entry for entry in pyz.infolist() if entry.filename == CHECKER_MEMBER]
            if len(checker) != 1 or checker[0].orig_filename != CHECKER_MEMBER:
                raise UpdaterV2Error("updater_release_checker_member_invalid")
            if sha256_bytes(_read_member(pyz, checker[0], RELEASE_LIMIT)) != release["checker_sha256"]:
                raise UpdaterV2Error("updater_release_checker_digest_mismatch")
    except UpdaterV2Error:
        raise
    except (OSError, EOFError, RuntimeError, ValueError, zipfile.BadZipFile, KeyError, zlib.error) as error:
        raise UpdaterV2Error("updater_release_archive_invalid") from error
    return payload


def verify_local_updater_release(
    package: Path, *, state_root: Path, installed_pyz: Path,
) -> VerifiedUpdaterRelease:
    """Verify a local offer against protected host policy, without executing candidate bytes."""
    require_private_release_directory(state_root)
    key = _updater_trust_key(state_root)
    installed = signed_object(
        read_local_release_input(state_root / INSTALLED_RECORD, limit=_LOCAL_POLICY_LIMIT, private=True),
        INSTALLED_SCHEMA, {"updater_version", "updater_pyz_sha256", "highest_accepted_version"},
    )
    installed_version = _version(installed["updater_version"])
    high_water = _version(installed["highest_accepted_version"])
    installed_digest = require_sha256(installed["updater_pyz_sha256"])
    if high_water < installed_version:
        raise UpdaterV2Error("updater_release_high_water_invalid")
    if sha256_bytes(read_local_release_input(installed_pyz, limit=MAX_PAYLOAD_BYTES, private=False)) != installed_digest:
        raise UpdaterV2Error("updater_release_installed_pyz_mismatch")

    raw = _read_local_file(package / RELEASE_MANIFEST, RELEASE_LIMIT)
    signature = _read_local_file(package / RELEASE_SIGNATURE, 64)
    verify_signed_bytes(key, raw, signature, RELEASE_LIMIT)
    release = signed_object(raw, RELEASE_SCHEMA, _RELEASE_FIELDS)
    require_unexpired(release["expires_at_unix"])
    if _version(release["updater_version"]) <= high_water:
        raise UpdaterV2Error("updater_release_replay_or_downgrade")
    _version(release["checker_version"])
    predecessor = object_fields(
        release["predecessor"], {"updater_version", "updater_pyz_sha256"}, "updater_release_predecessor_invalid",
    )
    if _version(predecessor["updater_version"]) != installed_version or predecessor["updater_pyz_sha256"] != installed_digest:
        raise UpdaterV2Error("updater_release_predecessor_mismatch")
    for field in ("updater_pyz_sha256", "checker_sha256", "artifact_digest_sha256", "recovery_manifest_sha256"):
        require_sha256(release[field])
    if (
        not isinstance(release["source_head"], str) or GIT_SHA.fullmatch(release["source_head"]) is None
        or not isinstance(release["artifact_name"], str) or _ARTIFACT_NAME.fullmatch(release["artifact_name"]) is None
        or type(release["artifact_id"]) is not int or release["artifact_id"] < 1
        or type(release["artifact_size_bytes"]) is not int
        or not 0 < release["artifact_size_bytes"] <= MAX_ARCHIVE_BYTES
        or release["release_state"] != "APPROVED"
    ):
        raise UpdaterV2Error("updater_release_identity_invalid")
    _require_compatibility(release["supported_target_schemas"], _SCHEMA_NAME, REQUIRED_TARGET_SCHEMAS)
    _require_compatibility(release["supported_transaction_schemas"], _SCHEMA_NAME, REQUIRED_TRANSACTION_SCHEMAS)
    _require_compatibility(release["supported_stack_release_schemas"], _SCHEMA_NAME, REQUIRED_STACK_RELEASE_SCHEMAS)
    _require_compatibility(release["capabilities"], _CAPABILITY_NAME, REQUIRED_CAPABILITIES)

    payload = _verify_payload(package, release)
    return VerifiedUpdaterRelease(
        updater_version=release["updater_version"], source_head=release["source_head"],
        updater_pyz_sha256=release["updater_pyz_sha256"], checker_version=release["checker_version"],
        artifact_id=release["artifact_id"], artifact_digest_sha256=release["artifact_digest_sha256"],
        expires_at_unix=release["expires_at_unix"], predecessor_version=installed["updater_version"],
        predecessor_pyz_sha256=installed_digest, manifest=raw, signature=signature,
        payload=MappingProxyType(payload),
    )


def check_updater_release(
    package: Path, *, state_root: Path, installed_pyz: Path, require_idle: bool = False,
) -> dict:
    if not require_idle:
        return verify_local_updater_release(package, state_root=state_root, installed_pyz=installed_pyz).public()

    from n3w_t1_core_updater_v2_state import V2StateStore

    require_private_release_directory(state_root)
    store = V2StateStore(state_root)
    with store.lock():
        store.require_idle_for_updater()
        release = verify_local_updater_release(package, state_root=state_root, installed_pyz=installed_pyz)
    return {**release.public(), "maintenance_idle": True}


def _verify_bootstrap_enrollment(state_root: Path, host_root: Path) -> None:
    from n3w_t1_core_updater_ha_recovery_deploy import ARCHIVE, BOOTSTRAP_INSTALL_SCHEMA, BOOTSTRAP_UNITS, DESTINATIONS

    manifest = signed_object(
        read_local_release_input(state_root / "updater-bootstrap.json", limit=_LOCAL_POLICY_LIMIT, private=True),
        BOOTSTRAP_INSTALL_SCHEMA, {"source_head", "files"},
    )
    if not isinstance(manifest["source_head"], str) or GIT_SHA.fullmatch(manifest["source_head"]) is None:
        raise UpdaterV2Error("updater_bootstrap_binding_invalid")
    destinations = {ARCHIVE: DESTINATIONS[ARCHIVE], **{name: f"etc/systemd/system/{name}" for name in BOOTSTRAP_UNITS}}
    files = object_fields(manifest["files"], set(destinations), "updater_bootstrap_binding_invalid")
    for name, path in destinations.items():
        raw = read_local_release_input(host_root / path, limit=MAX_PAYLOAD_BYTES, private=False)
        if sha256_bytes(raw) != require_sha256(files[name]):
            raise UpdaterV2Error("updater_bootstrap_binding_mismatch")


def _stage_trial_pyz(releases: Path, version: str, payload: bytes) -> None:
    from n3w_t1_core_updater_common import UpdaterError
    from n3w_t1_core_updater_ha_recovery_deploy import (
        ARCHIVE, _chmod_directory, _ensure_public_directory, _publish, _sync_directory, _validate_path,
    )

    destination = releases / version
    try:
        _ensure_public_directory(releases)
        if os.path.lexists(destination):
            if not _validate_path(releases, destination / ARCHIVE, payload, public_root=releases):
                raise UpdaterV2Error("updater_trial_slot_incomplete")
            # The previous publication may have renamed the slot before syncing its parent.
            _sync_directory(releases)
            return
        with tempfile.TemporaryDirectory(prefix=".updater-trial-", dir=releases) as temporary:
            staged = Path(temporary) / version
            staged.mkdir(mode=0o755)
            _chmod_directory(staged, 0o755)
            _publish(staged / ARCHIVE, payload, [])
            staged.rename(destination)
            _sync_directory(Path(temporary))
            _sync_directory(releases)
    except UpdaterError as error:
        raise UpdaterV2Error("updater_trial_slot_conflict") from error


def arm_local_updater_trial(
    package: Path,
    *,
    state_root: Path,
    releases: Path,
    host_root: Path = Path("/"),
    transaction_id: str | None = None,
    ttl_seconds: int | None = None,
    check_systemd: bool = False,
    allow_self_activate_unit: bool = False,
    query_runner=None,
) -> dict:
    """Stage the signed executable and arm a bound one-time trial without executing the candidate.

    PROD-FIX-06 lock discipline:
    - Holds maintenance_lock ONCE continuously across the entire preparation & issuance flow
      (strict lock order: maintenance_lock -> state_dir_lock).
    - Runs systemd switch-state query, OpenSSL signature verification, archive verification,
      authorization parsing, non-pyz validation, and candidate staging strictly OUTSIDE
      state_dir_lock so independent recovery is never blocked by slow I/O or OpenSSL.
    - Acquires state_dir_lock ONLY at the end for millisecond-short re-verification of idle
      state, accepted slot, authorization bytes, anchored deadline, and atomic ticket publish.
    """
    from n3w_t1_core_updater_bootstrap import (
        DEFAULT_TRIAL_TTL_SECONDS,
        TRIAL_AUTHORIZATION_RECORD,
        BootstrapError,
        Slot,
        arm_prepared_trial,
        query_systemd_switch_state,
        read_accepted_slot,
    )
    from n3w_t1_core_updater_common import UpdaterError
    from n3w_t1_core_updater_ha_recovery_deploy import ARCHIVE, DESTINATIONS, _validate_path
    from n3w_t1_core_updater_v2_state import V2StateStore

    requested_ttl = DEFAULT_TRIAL_TTL_SECONDS if ttl_seconds is None else ttl_seconds
    require_private_release_directory(state_root)
    store = V2StateStore(state_root)

    with registered_maintenance_idle(host_root):
        if check_systemd or query_runner is not None:
            try:
                query_systemd_switch_state(
                    allow_self_activate_unit=allow_self_activate_unit,
                    query_runner=query_runner,
                )
            except BootstrapError as error:
                raise UpdaterV2Error(str(error)) from error

        # Heavy preflight, OpenSSL verification, and candidate staging OUTSIDE state_dir_lock.
        try:
            accepted, installed_pyz = read_accepted_slot(state_root, releases)
        except BootstrapError as error:
            raise UpdaterV2Error(str(error)) from error

        release = verify_local_updater_release(package, state_root=state_root, installed_pyz=installed_pyz)
        _verify_bootstrap_enrollment(state_root, host_root)

        grant_path = state_root / TRIAL_AUTHORIZATION_RECORD
        raw = read_local_release_input(grant_path, limit=_LOCAL_POLICY_LIMIT, private=True)
        authority = signed_object(
            raw, TRIAL_AUTHORIZATION_SCHEMA, {"manifest_sha256", "predecessor_pyz_sha256", "expires_at_unix"},
        )
        manifest_sha = sha256_bytes(release.manifest)
        auth_sha = sha256_bytes(raw)
        if (
            authority["manifest_sha256"] != manifest_sha
            or authority["predecessor_pyz_sha256"] != accepted.pyz_sha256
        ):
            raise UpdaterV2Error("updater_trial_authorization_mismatch")
        expiry = min(require_unexpired(authority["expires_at_unix"]), release.expires_at_unix)

        try:
            for name, path in DESTINATIONS.items():
                if name != ARCHIVE and not _validate_path(host_root, host_root / path, release.payload[name]):
                    raise UpdaterV2Error("updater_trial_non_pyz_payload_drift")
        except UpdaterError as error:
            raise UpdaterV2Error("updater_trial_non_pyz_payload_drift") from error

        # Verify business idle briefly before staging candidate files to avoid staging on active tx.
        with store.lock():
            store.require_idle_for_updater()

        _stage_trial_pyz(releases, release.updater_version, release.payload[ARCHIVE])

        # Millisecond-short state_dir_lock: re-verify bindings, state, grant immutability, & issue.
        with store.lock():
            store.require_idle_for_updater()
            try:
                current_accepted, _ = read_accepted_slot(state_root, releases)
            except BootstrapError as error:
                raise UpdaterV2Error(str(error)) from error
            if current_accepted != accepted:
                raise UpdaterV2Error("updater_accepted_slot_unavailable")
            current_raw = read_local_release_input(grant_path, limit=_LOCAL_POLICY_LIMIT, private=True)
            if sha256_bytes(current_raw) != auth_sha:
                raise UpdaterV2Error("updater_trial_authorization_mismatch")
            try:
                record = arm_prepared_trial(
                    state_root,
                    releases,
                    accepted,
                    Slot(release.updater_version, release.updater_pyz_sha256),
                    authorization_sha256=auth_sha,
                    manifest_sha256=manifest_sha,
                    expires_at_unix=expiry,
                    transaction_id=transaction_id,
                    ttl_seconds=requested_ttl,
                )
            except BootstrapError as error:
                raise UpdaterV2Error(str(error)) from error

    return {
        "status": "TRIAL_ARMED",
        "updater_version": release.updater_version,
        "transaction_id": record["trial"]["transaction_id"],
    }


def archive_verified_updater_release(release: VerifiedUpdaterRelease, archive_root: Path) -> Path:
    """Publish the signed metadata once, or confirm a byte-identical retry."""
    from n3w_t1_core_updater_ha_recovery_deploy import _publish, _sync_directory

    _version(release.updater_version)
    destination = archive_root / release.updater_version
    directory = os.open(archive_root, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        fcntl.flock(directory, fcntl.LOCK_EX)
        entry = os.fstat(directory)
        if (
            not os.path.samestat(entry, archive_root.lstat())
            or entry.st_uid != os.geteuid() or entry.st_mode & 0o022
        ):
            raise UpdaterV2Error("updater_release_archive_root_invalid")
        require_unexpired(release.expires_at_unix)
        if os.path.lexists(destination):
            if (
                destination.is_symlink() or not destination.is_dir()
                or stat.S_IMODE(destination.lstat().st_mode) != 0o700
                or {entry.name for entry in destination.iterdir()} != {RELEASE_MANIFEST, RELEASE_SIGNATURE}
                or _read_local_file(destination / RELEASE_MANIFEST, RELEASE_LIMIT, protected=True) != release.manifest
                or _read_local_file(destination / RELEASE_SIGNATURE, 64, protected=True) != release.signature
            ):
                raise UpdaterV2Error("updater_release_archive_version_conflict")
            os.fsync(directory)
            return destination
        with tempfile.TemporaryDirectory(prefix=".updater-release-", dir=archive_root) as scratch:
            staged = Path(scratch) / release.updater_version
            staged.mkdir(mode=0o700)
            created: list[Path] = []
            _publish(staged / RELEASE_MANIFEST, release.manifest, created, mode=0o600)
            _publish(staged / RELEASE_SIGNATURE, release.signature, created, mode=0o600)
            staged.rename(destination)
            _sync_directory(Path(scratch))
            os.fsync(directory)
        return destination
    finally:
        os.close(directory)
