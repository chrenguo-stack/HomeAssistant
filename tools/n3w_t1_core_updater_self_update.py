"""Offline verification and immutable archiving of signed Updater releases."""

from __future__ import annotations

import fcntl
import io
import os
import re
import stat
import subprocess
import tempfile
import time
import zipfile
import zlib
from collections.abc import Callable, Mapping
from contextlib import contextmanager
from dataclasses import asdict, dataclass
from pathlib import Path
from types import MappingProxyType
from typing import Any

import n3w_t1_core_updater_bootstrap as launcher
import n3w_t1_core_updater_startup_contract as ledger
import n3w_t1_core_updater_systemd as systemd
from n3w_t1_core_stack_release import GIT_SHA, STACK_RELEASE_SCHEMA, StackReleaseError, parse_semver
from n3w_t1_core_updater_artifact_contract import (
    APPROVED_MANIFEST_SCHEMA,
    HA_CHECKER_CAPABILITIES,
    HA_USB_TX_SCHEMA,
    _distribution_policy,
    read_local_release_input,
)
from n3w_t1_core_updater_broker_state import BROKER_TX_SCHEMA
from n3w_t1_core_updater_common import TARGET_SCHEMA, TX_SCHEMA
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
from n3w_t1_core_updater_startup_contract import INSTALLED_RECORD, INSTALLED_SCHEMA
from n3w_t1_core_updater_v2_common import TARGET_SCHEMA_V2, TX_SCHEMA_V2, UpdaterV2Error, sha256_bytes

# Admission covers activation through commit, not post-revocation recovery.
DEFAULT_TRIAL_TTL_SECONDS = 300
# Before raising H, both the local grant and the effective trial window must
# have 265 seconds left. Internal callers requesting shorter TTLs are rejected.
MIN_REMAINING_TRIAL_SECONDS = 265
MAX_TRIAL_TTL_SECONDS = 300


class MaintenanceLockBusy(ledger.BootstrapError):
    """The maintenance lock (.maintenance.lock) is currently held."""


def new_idle_activation_record(accepted: ledger.Slot, *, consumed_authorizations: list[str] | None = None) -> dict:
    """Create a fresh Option C v2 idle record (logical state NORMAL, trial=None)."""
    return {
        "schema": ledger.ACTIVATION_SCHEMA_V2,
        "accepted": asdict(accepted),
        "consumed_authorizations": list(consumed_authorizations or []),
        "trial": None,
    }


def _validate_ttl(ttl_seconds: object) -> int:
    if type(ttl_seconds) is not int or not (1 <= ttl_seconds <= MAX_TRIAL_TTL_SECONDS):
        raise ledger.BootstrapError("updater_ttl_invalid")
    return ttl_seconds


@contextmanager
def registered_maintenance_idle(
    host_root: Path,
    *,
    maint_dir: Path | None = None,
    timeout_s: float = 0.0,
    trace: list[str] | None = None,
    allow_missing_on_blank_host: bool = False,
):
    """Acquire maintenance lock (Lock Class 1) and honor R10 maintenance registry.

    Strict lock order invariant: maintenance_lock MUST be acquired BEFORE state_dir_lock.
    PROD-FIX-05: Fail-closed when the maintenance directory is missing on any enrolled or
    self-update path (never silently yields unlocked, never auto-mkdirs at runtime).
    """
    if ledger.is_state_dir_lock_held():
        raise ledger.BootstrapError("updater_lock_order_violation")

    from n3w_t1_maintenance_transaction import ACTIVE_STATES, MaintenanceTransactionError, TransactionStore

    root = maint_dir if maint_dir is not None else host_root / "var/lib/n3w-t1-maintenance"
    require_root_owner = maint_dir is None and host_root == Path("/")
    try:
        directory = launcher._private_directory(root)
    except FileNotFoundError as error:
        if os.path.lexists(root):
            raise ledger.BootstrapError("updater_registered_maintenance_invalid") from None
        if allow_missing_on_blank_host:
            yield
            return
        raise ledger.BootstrapError("updater_registered_maintenance_missing") from error
    try:
        descriptor = os.open(
            ".maintenance.lock",
            os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC,
            0o600,
            dir_fd=directory,
        )
        try:
            entry = os.fstat(descriptor)
            expected_uid = 0 if require_root_owner else os.geteuid()
            expected_gid = 0 if require_root_owner else os.getegid()
            if (
                not stat.S_ISREG(entry.st_mode)
                or stat.S_IMODE(entry.st_mode) != 0o600
                or entry.st_uid != expected_uid
                or entry.st_gid != expected_gid
                or entry.st_nlink != 1
            ):
                raise ledger.BootstrapError("updater_registered_maintenance_invalid")
            deadline = time.monotonic() + max(0.0, timeout_s)
            while True:
                try:
                    fcntl.flock(descriptor, fcntl.LOCK_EX | fcntl.LOCK_NB)
                    break
                except BlockingIOError as error:
                    if timeout_s <= 0.0 or time.monotonic() >= deadline:
                        raise MaintenanceLockBusy("updater_registered_maintenance_busy") from error
                    time.sleep(0.01)
            if trace is not None:
                trace.append("acquire:maintenance_lock")
            transactions = root / "transactions"
            if os.path.lexists(transactions):
                os.close(launcher._private_directory(transactions))
                for path in sorted(transactions.glob("*.json")):
                    try:
                        transaction = TransactionStore(path).load()
                    except MaintenanceTransactionError as error:
                        raise ledger.BootstrapError("updater_registered_maintenance_invalid") from error
                    if path.stem != transaction["transaction_id"]:
                        raise ledger.BootstrapError("updater_registered_maintenance_invalid")
                    if transaction["state"] in ACTIVE_STATES | {"BLOCKED"}:
                        raise ledger.BootstrapError("updater_registered_maintenance_pending")
            from n3w_t1_core_updater_v2_state import maintenance_owner
            token = maintenance_owner.set(root)
            try:
                yield
            finally:
                maintenance_owner.reset(token)
                if trace is not None:
                    trace.append("release:maintenance_lock")
        finally:
            os.close(descriptor)
    finally:
        os.close(directory)


def query_systemd_switch_state(
    *,
    ipc_unit: str = launcher.IPC_SERVICE,
    recovery_unit: str = launcher.RECOVERY_SERVICE,
    activate_unit: str = launcher.ACTIVATE_SERVICE,
    allow_self_activate_unit: bool = False,
    timeout_s: float = 5.0,
    query_runner: Callable[[list[str], float], subprocess.CompletedProcess[str]] | None = None,
) -> dict[str, Any]:
    """Fail-closed systemd job-queue & unit-state check (MUST run outside state_dir_lock)."""
    try:
        jobs_proc = systemd.run_systemctl(
            ["list-jobs", "--no-legend", "--no-pager"],
            timeout_s=timeout_s,
            query_runner=query_runner,
        )
    except subprocess.TimeoutExpired as error:
        raise ledger.BootstrapError("updater_systemd_query_timeout", details={"query": "list-jobs"}) from error
    except OSError as error:
        raise ledger.BootstrapError("updater_systemd_query_failed", details={"query": "list-jobs"}) from error
    if jobs_proc.returncode != 0:
        raise ledger.BootstrapError(
            "updater_systemd_query_failed",
            details={"query": "list-jobs", "rc": jobs_proc.returncode},
        )
    all_jobs = systemd.parse_list_jobs_strict(jobs_proc.stdout)
    watched_units = {ipc_unit, recovery_unit}
    if not allow_self_activate_unit:
        watched_units.add(activate_unit)
    blocking_jobs = [job for job in all_jobs if job["unit"] in watched_units]

    try:
        ipc_proc = systemd.run_systemctl(
            ["show", "-p", "ActiveState", "-p", "SubState", "-p", "MainPID", ipc_unit],
            timeout_s=timeout_s,
            query_runner=query_runner,
        )
    except subprocess.TimeoutExpired as error:
        raise ledger.BootstrapError("updater_systemd_query_timeout", details={"query": "show-ipc"}) from error
    except OSError as error:
        raise ledger.BootstrapError("updater_systemd_query_failed", details={"query": "show-ipc"}) from error
    if ipc_proc.returncode != 0:
        raise ledger.BootstrapError(
            "updater_systemd_query_failed",
            details={"query": "show-ipc", "rc": ipc_proc.returncode},
        )
    ipc_props = systemd.parse_systemctl_show_strict(ipc_proc.stdout, ("ActiveState", "SubState", "MainPID"))
    ipc_status = systemd.validate_unit_state_strict(ipc_unit, ipc_props, role="ipc")

    extra_units = [recovery_unit] + ([] if allow_self_activate_unit else [activate_unit])
    unit_states: dict[str, dict[str, str]] = {ipc_unit: ipc_props}
    extra_busy = False
    for unit in extra_units:
        try:
            u_proc = systemd.run_systemctl(
                ["show", "-p", "ActiveState", "-p", "SubState", unit],
                timeout_s=timeout_s,
                query_runner=query_runner,
            )
        except subprocess.TimeoutExpired as error:
            raise ledger.BootstrapError("updater_systemd_query_timeout", details={"query": f"show-{unit}"}) from error
        except OSError as error:
            raise ledger.BootstrapError("updater_systemd_query_failed", details={"query": f"show-{unit}"}) from error
        if u_proc.returncode != 0:
            raise ledger.BootstrapError(
                "updater_systemd_query_failed",
                details={"query": f"show-{unit}", "rc": u_proc.returncode},
            )
        props = systemd.parse_systemctl_show_strict(u_proc.stdout, ("ActiveState", "SubState"))
        unit_states[unit] = props
        if systemd.validate_unit_state_strict(unit, props, role="oneshot") == "busy":
            extra_busy = True

    if blocking_jobs or ipc_status == "busy" or extra_busy:
        raise ledger.BootstrapError(
            "updater_service_switch_in_progress",
            details={"blocking_jobs": blocking_jobs, "unit_states": unit_states},
        )
    return {"blocking_jobs": blocking_jobs, "unit_states": unit_states}


# ---------------------------------------------------------------------------
# FIX-01 / FIX-02 / FIX-03: Single locked ticket-issuing core (NO duplication)
# ---------------------------------------------------------------------------

def _issue_trial_locked(
    root: Path,
    directory: int,
    releases: Path,
    *,
    accepted: ledger.Slot,
    target: ledger.Slot,
    transaction_id: str,
    authorization_sha256: str,
    manifest_sha256: str,
    ttl_seconds: int = DEFAULT_TRIAL_TTL_SECONDS,
    expires_at_unix: int | None = None,
    boot_sha256: str | None = None,
    now_monotonic: int | None = None,
    check_business_idle: Callable[[], None] | None = None,
    trace: list[str] | None = None,
) -> dict:
    """Single authoritative locked ticket-issuing core shared by ALL issuing entrypoints.

    Preconditions:
    - Caller holds maintenance_lock (if applicable) and state_dir_lock (directory fd).
    - Any systemd pre-checks have ALREADY completed OUTSIDE state_dir_lock.

    No second write after a persistence error. Only a fully synced ticket
    can be handed off to the fixed launcher under this same lock.
    """
    ledger._validate_tx_id(transaction_id)
    validated_ttl = _validate_ttl(ttl_seconds)
    auth_digest = ledger._digest(authorization_sha256, "updater_authorization_digest_invalid")
    manifest_digest = ledger._digest(manifest_sha256, "updater_manifest_digest_invalid")
    ledger.Slot.read(asdict(accepted))
    ledger.Slot.read(asdict(target))

    # PROD-FIX-04: Anchor wall & monotonic clocks immediately on authorization validation
    # so subsequent file checks or watermark fsync NEVER shift the deadline forward.
    anchor_wall = ledger._trusted_wall()
    anchor_mono = time.monotonic() if now_monotonic is None else float(now_monotonic)

    effective_ttl = validated_ttl
    if expires_at_unix is not None:
        if type(expires_at_unix) is not int or not 0 < expires_at_unix < 253402300800:
            raise ledger.BootstrapError("updater_trial_authorization_expired")
        remaining_auth = int(expires_at_unix - anchor_wall)
        if remaining_auth < 1:
            raise ledger.BootstrapError("updater_trial_authorization_expired")
        effective_ttl = min(validated_ttl, remaining_auth)

    deadline_monotonic = int(anchor_mono) + effective_ttl
    if deadline_monotonic <= 0:
        raise ledger.BootstrapError("updater_trial_authorization_expired")

    record = ledger._read_activation(directory)
    if record is None:
        raise ledger.BootstrapError("updater_accepted_slot_unavailable")
    if record["trial"] is not None:
        raise ledger.BootstrapError("updater_trial_already_active")
    ledger.require_settled(root)
    consumed = list(record["consumed_authorizations"])

    if ledger.Slot.read(record["accepted"]) != accepted:
        raise ledger.BootstrapError("updater_accepted_slot_unavailable")

    installed = launcher._validated_installation(directory, record)
    if ledger._version(target.version) <= ledger._version(installed["highest_accepted_version"]):
        raise ledger.BootstrapError("updater_release_replay_or_downgrade")
    if auth_digest in consumed:
        raise ledger.BootstrapError("updater_authorization_replayed")
    if len(consumed) >= ledger.MAX_CONSUMED_AUTHORIZATIONS:
        raise ledger.BootstrapError("updater_consumed_authorizations_limit_reached")

    if check_business_idle is not None:
        check_business_idle()

    launcher._verified_pyz(releases, accepted)
    launcher._verified_pyz(releases, target)

    with ledger.writing(transaction_id):
        effective_expiry = ledger._bound_grant_expiry(directory, accepted, auth_digest, manifest_digest, sync=True)
    if expires_at_unix is not None:
        effective_expiry = min(effective_expiry, expires_at_unix)
    deadline_monotonic = min(deadline_monotonic, int(anchor_mono) + int(effective_expiry - anchor_wall))

    # Reject an already inadequate grant before consuming the high-water mark.
    current_mono = time.monotonic() if now_monotonic is None else float(now_monotonic)
    current_wall = ledger._trusted_wall()
    remaining = min(deadline_monotonic - current_mono, effective_expiry - current_wall)
    if current_wall < anchor_wall or remaining < MIN_REMAINING_TRIAL_SECONDS:
        raise ledger.BootstrapError("updater_trial_authorization_expired")

    # Watermark MUST be persisted before exposing a ticket.
    with ledger.writing(transaction_id):
        launcher._raise_watermark(root, directory, installed, target)

    boot = launcher._boot_sha256() if boot_sha256 is None else ledger._digest(boot_sha256)
    new_record = {
        "schema": ledger.ACTIVATION_SCHEMA_V2,
        "accepted": asdict(accepted),
        "consumed_authorizations": [*consumed, auth_digest],
        "trial": {
            "transaction_id": transaction_id,
            "candidate": asdict(target),
            "authorization_sha256": auth_digest,
            "manifest_sha256": manifest_digest,
            "boot_sha256": boot,
            "deadline_monotonic": deadline_monotonic,
            "remaining_attempts": 1,
        },
    }
    ledger._validate_activation_v2(new_record)

    def check_before_issue() -> None:
        # Recheck after both watermark and temporary ticket fsync, before publishing.
        ledger._verify_trial_authorization_binding_locked(directory, new_record, accepted)
        post_wall = ledger._trusted_wall()
        post_mono = time.monotonic() if now_monotonic is None else float(now_monotonic)
        if post_mono >= deadline_monotonic or not current_wall <= post_wall < effective_expiry:
            raise ledger.BootstrapError("updater_trial_authorization_expired")

    with ledger.writing(transaction_id):
        ledger._write_record_staged(root, directory, ledger.ACTIVATION_RECORD, new_record, pre_replace_check=check_before_issue)
        ledger.publish_volatile(root, "handoff", ledger.credential(new_record))

    if trace is not None:
        trace.append("write_ticket:ok")
    return new_record


def arm_prepared_trial(
    root: Path,
    releases: Path,
    accepted: ledger.Slot,
    target: ledger.Slot,
    *,
    authorization_sha256: str,
    manifest_sha256: str,
    expires_at_unix: int,
    transaction_id: str | None = None,
    ttl_seconds: int = DEFAULT_TRIAL_TTL_SECONDS,
    boot_sha256: str | None = None,
    now_monotonic: int | None = None,
) -> dict:
    """Persist watermark & one-time trial ticket while caller holds maintenance -> state_dir_lock.

    Requires an external grant bound to the manifest and predecessor.
    """
    tx_id = transaction_id or f"tx-{authorization_sha256[:16]}"
    directory = launcher._private_directory(root)
    try:
        with ledger.state_dir_lock_guard():
            return _issue_trial_locked(
                root,
                directory,
                releases,
                accepted=accepted,
                target=target,
                transaction_id=tx_id,
                authorization_sha256=authorization_sha256,
                manifest_sha256=manifest_sha256,
                ttl_seconds=ttl_seconds,
                expires_at_unix=expires_at_unix,
                boot_sha256=boot_sha256,
                now_monotonic=now_monotonic,
            )
    finally:
        os.close(directory)


def issue_trial(
    state_root: Path,
    releases: Path,
    *,
    transaction_id: str,
    candidate_version: str,
    candidate_expected_sha256: str,
    manifest_sha256: str,
    authorization_sha256: str,
    ttl_seconds: int = DEFAULT_TRIAL_TTL_SECONDS,
    expires_at_unix: int | None = None,
    host_root: Path = Path("/"),
    maint_dir: Path | None = None,
    check_systemd: bool = False,
    ipc_unit: str = launcher.IPC_SERVICE,
    recovery_unit: str = launcher.RECOVERY_SERVICE,
    activate_unit: str = launcher.ACTIVATE_SERVICE,
    allow_self_activate_unit: bool = False,
    query_runner: Callable[[list[str], float], subprocess.CompletedProcess[str]] | None = None,
    check_business_idle: Callable[[], None] | None = None,
    boot_sha256: str | None = None,
    now_monotonic: int | None = None,
    lock_timeout_s: float = 2.0,
    lock_trace: list[str] | None = None,
) -> dict:
    """Unified product ticket-issuing entrypoint (FIX-01 / FIX-03 / FIX-04 / R2-03).

    Acquires maintenance_lock ONCE continuously across optional systemd switch-state query
    and state_dir_lock ticket write (zero self-deadlock, zero check-to-write gap, zero
    systemctl calls inside state_dir_lock), delegating ticket creation to _issue_trial_locked.
    """
    ledger._validate_tx_id(transaction_id)
    _validate_ttl(ttl_seconds)
    target = ledger.Slot.read({"version": candidate_version, "pyz_sha256": candidate_expected_sha256})
    ledger._digest(manifest_sha256, "updater_manifest_digest_invalid")
    ledger._digest(authorization_sha256, "updater_authorization_digest_invalid")
    # Pre-check candidate slot outside locks.
    launcher._verified_pyz(releases, target)

    with registered_maintenance_idle(
        host_root, maint_dir=maint_dir, timeout_s=lock_timeout_s, trace=lock_trace,
    ):
        if check_systemd:
            if lock_trace is not None:
                lock_trace.append("systemd_check:start")
            query_systemd_switch_state(
                ipc_unit=ipc_unit,
                recovery_unit=recovery_unit,
                activate_unit=activate_unit,
                allow_self_activate_unit=allow_self_activate_unit,
                query_runner=query_runner,
            )
            if lock_trace is not None:
                lock_trace.append("systemd_check:ok")

        with launcher._locked_state(state_root, timeout_s=lock_timeout_s, trace=lock_trace) as directory:
            current = launcher._required_activation(directory)
            accepted = ledger.Slot.read(current["accepted"])
            return _issue_trial_locked(
                state_root,
                directory,
                releases,
                accepted=accepted,
                target=target,
                transaction_id=transaction_id,
                authorization_sha256=authorization_sha256,
                manifest_sha256=manifest_sha256,
                ttl_seconds=ttl_seconds,
                expires_at_unix=expires_at_unix,
                boot_sha256=boot_sha256,
                now_monotonic=now_monotonic,
                check_business_idle=check_business_idle,
                trace=lock_trace,
            )


def issue_trial_systemd_guarded(
    state_root: Path,
    releases: Path,
    *,
    transaction_id: str,
    candidate_version: str,
    candidate_expected_sha256: str,
    manifest_sha256: str,
    authorization_sha256: str,
    ttl_seconds: int = DEFAULT_TRIAL_TTL_SECONDS,
    expires_at_unix: int | None = None,
    host_root: Path = Path("/"),
    maint_dir: Path | None = None,
    ipc_unit: str = launcher.IPC_SERVICE,
    recovery_unit: str = launcher.RECOVERY_SERVICE,
    activate_unit: str = launcher.ACTIVATE_SERVICE,
    allow_self_activate_unit: bool = False,
    query_runner: Callable[[list[str], float], subprocess.CompletedProcess[str]] | None = None,
    check_business_idle: Callable[[], None] | None = None,
    boot_sha256: str | None = None,
    now_monotonic: int | None = None,
    lock_timeout_s: float = 2.0,
    lock_trace: list[str] | None = None,
) -> dict:
    """Systemd-guarded ticket issuance sharing the exact single core (_issue_trial_locked)."""
    return issue_trial(
        state_root,
        releases,
        transaction_id=transaction_id,
        candidate_version=candidate_version,
        candidate_expected_sha256=candidate_expected_sha256,
        manifest_sha256=manifest_sha256,
        authorization_sha256=authorization_sha256,
        ttl_seconds=ttl_seconds,
        expires_at_unix=expires_at_unix,
        host_root=host_root,
        maint_dir=maint_dir,
        check_systemd=True,
        ipc_unit=ipc_unit,
        recovery_unit=recovery_unit,
        activate_unit=activate_unit,
        allow_self_activate_unit=allow_self_activate_unit,
        query_runner=query_runner,
        check_business_idle=check_business_idle,
        boot_sha256=boot_sha256,
        now_monotonic=now_monotonic,
        lock_timeout_s=lock_timeout_s,
        lock_trace=lock_trace,
    )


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
    from n3w_t1_core_updater_artifact_contract import ARCHIVE, DESTINATIONS, MANIFEST, SCHEMA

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
    from n3w_t1_core_updater_artifact_contract import (
        ARCHIVE,
        BOOTSTRAP_INSTALL_SCHEMA,
        BOOTSTRAP_UNITS,
        DESTINATIONS,
    )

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
    from n3w_t1_core_updater_artifact_contract import (
        ARCHIVE, RECOVERY_ARCHIVE, _chmod_directory, _publish, _sync_directory, _validate_directory, _validate_path,
    )
    from n3w_t1_core_updater_common import UpdaterError

    destination = releases / version
    try:
        if releases.parent.name == Path(RECOVERY_ARCHIVE).parent.name:
            _validate_directory(releases.parent, public=True)
        _validate_directory(releases, public=True)
        if os.path.lexists(destination):
            _validate_directory(destination, public=True)
            if not _validate_path(releases, destination / ARCHIVE, payload):
                raise UpdaterV2Error("updater_trial_slot_incomplete")
            # The previous publication may have renamed the slot before syncing its parent.
            _sync_directory(releases)
            return
        with tempfile.TemporaryDirectory(prefix=".updater-trial-", dir=releases) as temporary:
            staged = Path(temporary) / version
            staged.mkdir(mode=0o755)
            _chmod_directory(staged, 0o755)
            _publish(staged / ARCHIVE, payload, [], public=True)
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
    from n3w_t1_core_updater_artifact_contract import ARCHIVE, DESTINATIONS, _validate_path
    from n3w_t1_core_updater_common import UpdaterError
    from n3w_t1_core_updater_startup_contract import TRIAL_AUTHORIZATION_RECORD, BootstrapError, Slot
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
            accepted, installed_pyz = launcher.read_accepted_slot(state_root, releases)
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
                current_accepted, _ = launcher.read_accepted_slot(state_root, releases)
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
    from n3w_t1_core_updater_artifact_contract import _publish, _sync_directory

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
                or {entry.name for entry in destination.iterdir()} != {RELEASE_MANIFEST, RELEASE_SIGNATURE}
                or _read_local_file(destination / RELEASE_MANIFEST, RELEASE_LIMIT) != release.manifest
                or _read_local_file(destination / RELEASE_SIGNATURE, 64) != release.signature
            ):
                raise UpdaterV2Error("updater_release_archive_version_conflict")
            os.fsync(directory)
            return destination
        with tempfile.TemporaryDirectory(prefix=".updater-release-", dir=archive_root) as scratch:
            staged = Path(scratch) / release.updater_version
            staged.mkdir(mode=0o700)
            created: list[Path] = []
            _publish(staged / RELEASE_MANIFEST, release.manifest, created)
            _publish(staged / RELEASE_SIGNATURE, release.signature, created)
            staged.rename(destination)
            _sync_directory(Path(scratch))
            os.fsync(directory)
        return destination
    finally:
        os.close(directory)
