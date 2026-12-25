#!/usr/bin/env python3
"""Minimal isolated prototype for KF-199 V3.1 Option C (FEASIBILITY_ONLY).

Strictly adheres to REMEDIATION_V3_1.md Section 2 anti-expansion rules:
- Exactly 3 derived logical states (no persisted phase/state string):
  * trial is None                        -> NORMAL
  * trial is not None, remaining == 1    -> PENDING_TRIAL
  * trial is not None, remaining == 0    -> TRIAL_AWAITING_DECISION
- Exactly 2 lock classes (no Switch lock, no long-lived Controller lock, no 3rd lock):
  * Maintenance lock (.maintenance.lock)
  * State directory lock (fcntl.flock on state directory fd)
- Strict lock order whenever both are needed: maintenance lock -> state dir lock.
- State directory lock is held ONLY for short local file/metadata operations.
- Atomic persistence: temp file in same dir -> fsync(file) -> os.replace -> fsync(dir).
- Real Linux subprocesses, real fcntl.flock, real AF_UNIX IPC sockets, real /proc checks.

WARNING: Isolated feasibility prototype only. Not product code and not production authority.
"""

from __future__ import annotations

import errno
import fcntl
import hashlib
import json
import os
import re
import signal
import socket
import stat
import subprocess
import sys
import tempfile
import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Any

STATE_FILE = "updater-state.json"
STATE_SCHEMA = "gh.n3w-t1-core-updater-option-c-prototype/1"
MAINTENANCE_LOCK_FILE = ".maintenance.lock"
OFFICIAL_IPC_SOCKET_NAME = "ha-ota.sock"
OFFICIAL_SERVICE_META_NAME = "official-service.json"
BUSINESS_TX_FILE = "business-upgrade.json"
BUSINESS_DATA_FILE = "business-data.json"
BUSINESS_AUTH_FILE = "business-authorizations.json"

_SHA256_RE = re.compile(r"^[0-9a-f]{64}$")
_VERSION_RE = re.compile(r"^(?:0|[1-9][0-9]*)(?:\.(?:0|[1-9][0-9]*)){2}$")
_TX_ID_RE = re.compile(r"^[a-zA-Z0-9][a-zA-Z0-9._-]{3,127}$")
_RECORD_LIMIT = 65536
_SLOT_LIMIT = 8 * 1024 * 1024

# Logical states derived strictly from persisted fields (never stored in JSON).
STATE_NORMAL = "NORMAL"
STATE_PENDING_TRIAL = "PENDING_TRIAL"
STATE_TRIAL_AWAITING_DECISION = "TRIAL_AWAITING_DECISION"

# Read-only IPC whitelist allowed during trial (and normal) operation.
READONLY_IPC_OPERATIONS = frozenset(
    {
        "status",
        "status_with_version",
        "health",
        "product_status",
    }
)

# Explicit write operations (allowed ONLY when real-time admission passes).
WRITE_IPC_OPERATIONS = frozenset(
    {
        "submit_manager_upgrade",
        "submit_broker_upgrade",
        "submit_ha_upgrade",
        "delete_backup",
    }
)


class OptionCError(RuntimeError):
    """Fail-closed error carrying a machine-checkable error code."""

    def __init__(self, code: str, *, details: dict[str, Any] | None = None) -> None:
        super().__init__(code)
        self.code = code
        self.details = details or {}


class LockBusyError(OptionCError):
    """Lock could not be acquired within the bounded wait budget."""


@dataclass(frozen=True)
class ProcessIdentity:
    pid: int
    start_time_ticks: str
    slot_path: str
    slot_sha256: str
    socket_inode: str | None = None
    trial_tx_id: str | None = None


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def sha256_file(path: Path) -> str:
    return sha256_bytes(path.read_bytes())


def parse_version(value: object) -> tuple[int, int, int]:
    if not isinstance(value, str) or len(value) > 64 or _VERSION_RE.fullmatch(value) is None:
        raise OptionCError("updater_version_invalid")
    a, b, c = value.split(".")
    return (int(a), int(b), int(c))


def _check_sha256(value: object, code: str = "updater_digest_invalid") -> str:
    if not isinstance(value, str) or _SHA256_RE.fullmatch(value) is None:
        raise OptionCError(code)
    return value


def _unique_pairs(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for key, value in pairs:
        if key in out:
            raise OptionCError("updater_record_duplicate_field")
        out[key] = value
    return out


def current_boot_sha256() -> str:
    raw = Path("/proc/sys/kernel/random/boot_id").read_bytes().strip()
    if not raw:
        raise OptionCError("updater_boot_id_unavailable")
    return sha256_bytes(raw)


def _validate_private_dir(root: Path) -> int:
    try:
        fd = os.open(root, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    except OSError as exc:
        raise OptionCError("updater_state_dir_unavailable") from exc
    try:
        st = os.fstat(fd)
        if (
            root.resolve(strict=True) != root
            or not os.path.samestat(st, root.lstat())
            or st.st_uid != os.geteuid()
            or (st.st_mode & 0o077) != 0
        ):
            raise OptionCError("updater_state_dir_invalid")
    except BaseException:
        os.close(fd)
        raise
    return fd


def _flock_with_timeout(fd: int, *, timeout_s: float, busy_code: str) -> None:
    deadline = time.monotonic() + max(0.0, timeout_s)
    sleep_s = 0.005
    while True:
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            return
        except BlockingIOError:
            if time.monotonic() >= deadline:
                raise LockBusyError(busy_code) from None
            time.sleep(min(sleep_s, max(0.001, deadline - time.monotonic())))
            sleep_s = min(0.025, sleep_s * 1.5)


@contextmanager
def maintenance_lock(
    maint_root: Path,
    *,
    timeout_s: float = 2.0,
    trace: list[str] | None = None,
) -> Iterator[None]:
    """Class 1 lock: .maintenance.lock (never unlinked, short-lived for check+register)."""
    dir_fd = _validate_private_dir(maint_root)
    try:
        fd = os.open(
            MAINTENANCE_LOCK_FILE,
            os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC,
            0o600,
            dir_fd=dir_fd,
        )
        try:
            st = os.fstat(fd)
            if (
                not stat.S_ISREG(st.st_mode)
                or stat.S_IMODE(st.st_mode) != 0o600
                or st.st_uid != os.geteuid()
                or st.st_nlink != 1
            ):
                raise OptionCError("updater_maintenance_lock_invalid")
            _flock_with_timeout(fd, timeout_s=timeout_s, busy_code="maintenance_lock_busy")
            if trace is not None:
                trace.append("acquire:maintenance_lock")
            try:
                yield
            finally:
                if trace is not None:
                    trace.append("release:maintenance_lock")
        finally:
            os.close(fd)
    finally:
        os.close(dir_fd)


@contextmanager
def state_dir_lock(
    state_root: Path,
    *,
    timeout_s: float = 2.0,
    trace: list[str] | None = None,
) -> Iterator[int]:
    """Class 2 lock: fcntl.flock on the state directory fd (short critical section only)."""
    dir_fd = _validate_private_dir(state_root)
    try:
        _flock_with_timeout(dir_fd, timeout_s=timeout_s, busy_code="state_dir_lock_busy")
        if not os.path.samestat(os.fstat(dir_fd), state_root.lstat()):
            raise OptionCError("updater_state_dir_changed")
        if trace is not None:
            trace.append("acquire:state_dir_lock")
        try:
            yield dir_fd
        finally:
            if trace is not None:
                trace.append("release:state_dir_lock")
    finally:
        os.close(dir_fd)


@contextmanager
def ordered_locks(
    maint_root: Path,
    state_root: Path,
    *,
    timeout_s: float = 2.0,
    trace: list[str] | None = None,
) -> Iterator[int]:
    """Enforce the strict V3.1 lock order: maintenance lock FIRST, state dir lock SECOND."""
    with maintenance_lock(maint_root, timeout_s=timeout_s, trace=trace):
        with state_dir_lock(state_root, timeout_s=timeout_s, trace=trace) as dir_fd:
            yield dir_fd


def _validate_slot_obj(obj: object) -> dict[str, str]:
    if not isinstance(obj, dict) or set(obj.keys()) != {"version", "slot", "pyz_sha256"}:
        raise OptionCError("updater_slot_invalid")
    parse_version(obj["version"])
    if obj["slot"] != obj["version"]:
        raise OptionCError("updater_slot_invalid")
    _check_sha256(obj["pyz_sha256"], "updater_slot_digest_invalid")
    return {"version": obj["version"], "slot": obj["slot"], "pyz_sha256": obj["pyz_sha256"]}


def validate_state_record(record: object) -> dict[str, Any]:
    """Validate authoritative record strictly (fail-closed; no persisted phase/state field)."""
    if not isinstance(record, dict):
        raise OptionCError("updater_state_invalid")
    expected_keys = {
        "schema",
        "accepted",
        "highest_accepted_version",
        "consumed_authorizations",
        "trial",
    }
    if set(record.keys()) != expected_keys:
        raise OptionCError("updater_state_schema_invalid")
    if record["schema"] != STATE_SCHEMA:
        raise OptionCError("updater_state_schema_invalid")

    accepted = _validate_slot_obj(record["accepted"])
    highest_v = parse_version(record["highest_accepted_version"])
    accepted_v = parse_version(accepted["version"])
    if highest_v < accepted_v:
        raise OptionCError("updater_watermark_invalid")

    consumed_auths = record["consumed_authorizations"]
    if not isinstance(consumed_auths, list) or len(consumed_auths) > 1024:
        raise OptionCError("updater_consumed_authorizations_invalid")
    for item in consumed_auths:
        _check_sha256(item, "updater_consumed_authorizations_invalid")

    trial = record["trial"]
    if trial is not None:
        if not isinstance(trial, dict):
            raise OptionCError("updater_trial_invalid")
        expected_trial_keys = {
            "transaction_id",
            "candidate",
            "manifest_sha256",
            "authorization_sha256",
            "boot_sha256",
            "deadline_monotonic",
            "remaining_attempts",
        }
        if set(trial.keys()) != expected_trial_keys:
            raise OptionCError("updater_trial_schema_invalid")
        tx_id = trial["transaction_id"]
        if not isinstance(tx_id, str) or _TX_ID_RE.fullmatch(tx_id) is None:
            raise OptionCError("updater_trial_tx_id_invalid")
        candidate = _validate_slot_obj(trial["candidate"])
        cand_v = parse_version(candidate["version"])
        if cand_v <= accepted_v:
            raise OptionCError("updater_trial_not_upgrade")
        if highest_v < cand_v:
            raise OptionCError("updater_watermark_not_durable")
        auth_sha = _check_sha256(trial["authorization_sha256"], "updater_trial_auth_invalid")
        if auth_sha not in consumed_auths:
            raise OptionCError("updater_trial_auth_not_consumed")
        _check_sha256(trial["manifest_sha256"], "updater_trial_manifest_invalid")
        _check_sha256(trial["boot_sha256"], "updater_trial_boot_invalid")
        deadline = trial["deadline_monotonic"]
        if type(deadline) is not int or deadline <= 0:
            raise OptionCError("updater_trial_deadline_invalid")
        rem = trial["remaining_attempts"]
        if type(rem) is not int or rem not in (0, 1):
            raise OptionCError("updater_trial_remaining_invalid")

    return record


def derive_state(record: dict[str, Any]) -> str:
    """Derive one of the exact 3 logical states from persisted fields only."""
    validate_state_record(record)
    trial = record["trial"]
    if trial is None:
        return STATE_NORMAL
    if trial["remaining_attempts"] == 1:
        return STATE_PENDING_TRIAL
    return STATE_TRIAL_AWAITING_DECISION


def read_state_record(dir_fd: int) -> dict[str, Any]:
    """Read and strictly validate updater-state.json (missing/corrupt is fail-closed)."""
    try:
        fd = os.open(STATE_FILE, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=dir_fd)
    except FileNotFoundError as exc:
        raise OptionCError("updater_state_missing") from exc
    except OSError as exc:
        raise OptionCError("updater_state_unreadable") from exc
    with os.fdopen(fd, "rb") as stream:
        st = os.fstat(stream.fileno())
        if (
            not stat.S_ISREG(st.st_mode)
            or stat.S_IMODE(st.st_mode) != 0o600
            or st.st_uid != os.geteuid()
            or st.st_nlink != 1
            or not (0 < st.st_size <= _RECORD_LIMIT)
        ):
            raise OptionCError("updater_state_file_invalid")
        raw = stream.read(_RECORD_LIMIT + 1)
    if not (0 < len(raw) <= _RECORD_LIMIT):
        raise OptionCError("updater_state_file_invalid")
    try:
        parsed = json.loads(raw.decode("utf-8"), object_pairs_hook=_unique_pairs)
    except (UnicodeDecodeError, ValueError, RecursionError) as exc:
        raise OptionCError("updater_state_corrupt") from exc
    return validate_state_record(parsed)


def atomic_write_json(
    root: Path,
    dir_fd: int,
    filename: str,
    payload: dict[str, Any],
    *,
    fail_stage: str | None = None,
) -> None:
    """Atomic temp file -> fsync(file) -> os.replace -> fsync(dir) with optional fault injection."""
    if not os.path.samestat(os.fstat(dir_fd), root.lstat()):
        raise OptionCError("updater_state_dir_changed")
    encoded = (json.dumps(payload, sort_keys=True, separators=(",", ":")) + "\n").encode("utf-8")
    fd, tmp_path = tempfile.mkstemp(prefix=f".{filename}.", dir=root)
    tmp_name = Path(tmp_path).name
    replaced = False
    stage = "write"
    try:
        with os.fdopen(fd, "wb") as stream:
            os.fchmod(stream.fileno(), 0o600)
            if fail_stage == "write":
                raise OSError(errno.EIO, "injected write failure")
            stream.write(encoded)
            stream.flush()
            stage = "file_fsync"
            if fail_stage == "file_fsync":
                raise OSError(errno.EIO, "injected file fsync failure")
            os.fsync(stream.fileno())
        stage = "replace"
        if fail_stage == "replace":
            raise OSError(errno.EIO, "injected os.replace failure")
        os.replace(tmp_name, filename, src_dir_fd=dir_fd, dst_dir_fd=dir_fd)
        replaced = True
        stage = "dir_fsync"
        if fail_stage == "dir_fsync":
            raise OSError(errno.EIO, "injected dir fsync failure")
        os.fsync(dir_fd)
    except OSError as exc:
        raise OptionCError(
            f"updater_persist_failed_{stage}",
            details={"stage": stage, "errno": exc.errno, "strerror": exc.strerror},
        ) from exc
    finally:
        if not replaced:
            Path(tmp_path).unlink(missing_ok=True)


def verify_slot_file(releases_root: Path, slot: dict[str, str]) -> Path:
    """Verify slot file ownership, permissions, regular file, and SHA256 digest."""
    slot_path = releases_root / slot["slot"] / "updater_slot.py"
    try:
        if slot_path.resolve(strict=True) != slot_path:
            raise OptionCError("updater_slot_path_invalid")
        for directory in (releases_root, slot_path.parent):
            st = directory.lstat()
            if not stat.S_ISDIR(st.st_mode) or st.st_uid != os.geteuid() or (st.st_mode & 0o022):
                raise OptionCError("updater_slot_dir_invalid")
        fd = os.open(slot_path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
        with os.fdopen(fd, "rb") as stream:
            st = os.fstat(stream.fileno())
            if (
                not stat.S_ISREG(st.st_mode)
                or st.st_uid != os.geteuid()
                or (st.st_mode & 0o022)
                or not (0 < st.st_size <= _SLOT_LIMIT)
            ):
                raise OptionCError("updater_slot_file_invalid")
            raw = stream.read(_SLOT_LIMIT + 1)
    except FileNotFoundError as exc:
        raise OptionCError("updater_slot_missing") from exc
    except OSError as exc:
        raise OptionCError("updater_slot_unreadable") from exc
    if len(raw) != st.st_size or sha256_bytes(raw) != slot["pyz_sha256"]:
        raise OptionCError("updater_slot_digest_mismatch")
    return slot_path


def _read_business_tx(dir_fd: int) -> dict[str, Any] | None:
    try:
        fd = os.open(BUSINESS_TX_FILE, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=dir_fd)
    except FileNotFoundError:
        return None
    except OSError as exc:
        raise OptionCError("business_tx_unreadable") from exc
    with os.fdopen(fd, "rb") as stream:
        raw = stream.read(_RECORD_LIMIT + 1)
    try:
        doc = json.loads(raw.decode("utf-8"), object_pairs_hook=_unique_pairs)
    except (UnicodeDecodeError, ValueError) as exc:
        raise OptionCError("business_tx_corrupt") from exc
    if not isinstance(doc, dict) or "status" not in doc:
        raise OptionCError("business_tx_invalid")
    return doc


def _has_active_business_tx(dir_fd: int) -> bool:
    doc = _read_business_tx(dir_fd)
    if doc is None:
        return False
    return doc.get("status") not in ("COMMITTED", "ROLLED_BACK", "IDLE")


def init_accepted_state(
    state_root: Path,
    releases_root: Path,
    *,
    version: str,
) -> dict[str, Any]:
    """Initialize baseline accepted state in isolated temp directory."""
    slot_path = releases_root / version / "updater_slot.py"
    digest = sha256_file(slot_path)
    slot = {"version": version, "slot": version, "pyz_sha256": digest}
    verify_slot_file(releases_root, slot)
    record = {
        "schema": STATE_SCHEMA,
        "accepted": slot,
        "highest_accepted_version": version,
        "consumed_authorizations": [],
        "trial": None,
    }
    with state_dir_lock(state_root) as dir_fd:
        atomic_write_json(state_root, dir_fd, STATE_FILE, record)
    return record


def issue_trial(
    maint_root: Path,
    state_root: Path,
    releases_root: Path,
    *,
    transaction_id: str,
    candidate_version: str,
    candidate_expected_sha256: str,
    manifest_sha256: str,
    authorization_sha256: str,
    ttl_seconds: int = 60,
    boot_sha256: str | None = None,
    now_monotonic: int | None = None,
    fail_stage: str | None = None,
    fallback_fail_stage: str | None = None,
    hold_after_lock_s: float = 0.0,
    lock_trace: list[str] | None = None,
) -> dict[str, Any]:
    """V3.1 §2.3 Step 1: Issue a one-time trial ticket under maintenance -> state dir lock.

    R-04 deterministic persistence semantics: if os.replace succeeds but dir_fsync fails,
    state durability is uncertain -> immediately revoke in-place (remaining_attempts=0,
    deadline <= now - 1, keeping watermark raised and authorization consumed) while still
    holding state_dir_lock, then re-raise the persistence error so an errored ticket can
    never silently activate a candidate.
    """
    _check_sha256(candidate_expected_sha256, "updater_candidate_digest_invalid")
    _check_sha256(manifest_sha256, "updater_manifest_digest_invalid")
    _check_sha256(authorization_sha256, "updater_authorization_digest_invalid")
    if not isinstance(transaction_id, str) or _TX_ID_RE.fullmatch(transaction_id) is None:
        raise OptionCError("updater_tx_id_invalid")
    if type(ttl_seconds) is not int or ttl_seconds < 1 or ttl_seconds > 300:
        raise OptionCError("updater_ttl_invalid")

    cand_slot = {
        "version": candidate_version,
        "slot": candidate_version,
        "pyz_sha256": candidate_expected_sha256,
    }
    # Pre-check candidate file & digest outside locks
    verify_slot_file(releases_root, cand_slot)

    with ordered_locks(maint_root, state_root, trace=lock_trace) as dir_fd:
        if hold_after_lock_s > 0:
            time.sleep(hold_after_lock_s)
        record = read_state_record(dir_fd)
        if derive_state(record) != STATE_NORMAL:
            raise OptionCError("updater_trial_already_active")
        if _has_active_business_tx(dir_fd):
            raise OptionCError("business_upgrade_active")
        if parse_version(candidate_version) <= parse_version(record["highest_accepted_version"]):
            raise OptionCError("updater_release_replay_or_downgrade")
        if authorization_sha256 in record["consumed_authorizations"]:
            raise OptionCError("updater_authorization_replayed")

        # Re-verify accepted and candidate slots inside lock before publishing ticket
        verify_slot_file(releases_root, record["accepted"])
        verify_slot_file(releases_root, cand_slot)

        now = int(time.monotonic()) if now_monotonic is None else int(now_monotonic)
        boot = current_boot_sha256() if boot_sha256 is None else boot_sha256
        new_record = {
            "schema": STATE_SCHEMA,
            "accepted": record["accepted"],
            "highest_accepted_version": candidate_version,
            "consumed_authorizations": [*record["consumed_authorizations"], authorization_sha256],
            "trial": {
                "transaction_id": transaction_id,
                "candidate": cand_slot,
                "manifest_sha256": manifest_sha256,
                "authorization_sha256": authorization_sha256,
                "boot_sha256": boot,
                "deadline_monotonic": now + ttl_seconds,
                "remaining_attempts": 1,
            },
        }
        validate_state_record(new_record)
        try:
            atomic_write_json(state_root, dir_fd, STATE_FILE, new_record, fail_stage=fail_stage)
        except OptionCError as err:
            if err.code == "updater_persist_failed_dir_fsync":
                # Deterministic safety fallback: revoke uncertain visible ticket in-place while
                # still holding state_dir_lock, preserving watermark and consumed authorization.
                revoked_now = int(time.monotonic()) if now_monotonic is None else int(now_monotonic)
                revoked_record = {
                    **new_record,
                    "trial": {
                        **new_record["trial"],
                        "remaining_attempts": 0,
                        "deadline_monotonic": max(1, revoked_now - 1),
                    },
                }
                validate_state_record(revoked_record)
                try:
                    atomic_write_json(
                        state_root,
                        dir_fd,
                        STATE_FILE,
                        revoked_record,
                        fail_stage=fallback_fail_stage,
                    )
                except OptionCError as comp_err:
                    raise OptionCError(
                        "updater_persist_uncertain_dir_fsync_and_revoke_failed",
                        details={
                            "primary_error": err.code,
                            "primary_details": err.details,
                            "compensating_error": comp_err.code,
                            "compensating_details": comp_err.details,
                            "allow_service_restart": False,
                        },
                    ) from comp_err
            raise
        return new_record


def consume_for_ipc_launch(
    state_root: Path,
    releases_root: Path,
    *,
    boot_sha256: str | None = None,
    now_monotonic: int | None = None,
    fail_stage: str | None = None,
    require_revoked_trial_tx_id: str | None = None,
    lock_timeout_s: float = 2.0,
) -> dict[str, Any]:
    """V3.1 §2.3 Step 2: ONLY formal IPC launch entry may consume remaining_attempts 1 -> 0.

    R-02 fix: monotonic clock and boot identity are read strictly INSIDE state_dir_lock
    after reading the persisted record, preventing stale pre-lock timestamps from admitting
    tickets that expired while waiting for the lock.
    Persists consumption BEFORE returning candidate slot to execute.
    """
    with state_dir_lock(state_root, timeout_s=lock_timeout_s) as dir_fd:
        record = read_state_record(dir_fd)
        now = int(time.monotonic()) if now_monotonic is None else int(now_monotonic)
        boot = current_boot_sha256() if boot_sha256 is None else boot_sha256
        logical_state = derive_state(record)
        accepted = record["accepted"]
        accepted_path = verify_slot_file(releases_root, accepted)

        if require_revoked_trial_tx_id is not None:
            trial_req = record["trial"]
            if (
                trial_req is None
                or trial_req["transaction_id"] != require_revoked_trial_tx_id
                or trial_req["remaining_attempts"] != 0
            ):
                raise OptionCError("updater_recovery_stale_tx_before_launch")

        if logical_state == STATE_NORMAL:
            # Ensure dir is synced if a previous terminal replace happened right before a crash
            os.fsync(dir_fd)
            return {
                "selected_role": "accepted",
                "slot": accepted,
                "slot_path": str(accepted_path),
                "trial_tx_id": None,
                "consumed_ticket": False,
                "logical_state_after": STATE_NORMAL,
            }

        trial = record["trial"]
        assert trial is not None
        live_boot = trial["boot_sha256"] == boot
        live_time = now < trial["deadline_monotonic"]

        if logical_state == STATE_PENDING_TRIAL:
            if not live_boot or not live_time:
                # Expired or cross-boot: revoke attempt to 0, keep trial for recovery, run accepted
                revoked = {
                    **record,
                    "trial": {
                        **trial,
                        "remaining_attempts": 0,
                        "deadline_monotonic": min(trial["deadline_monotonic"], max(1, now - 1)),
                    },
                }
                atomic_write_json(state_root, dir_fd, STATE_FILE, revoked)
                return {
                    "selected_role": "accepted",
                    "slot": accepted,
                    "slot_path": str(accepted_path),
                    "trial_tx_id": trial["transaction_id"],
                    "consumed_ticket": False,
                    "revoked_stale_ticket": True,
                    "logical_state_after": STATE_TRIAL_AWAITING_DECISION,
                }

            # Valid one-time ticket: sync dir first, verify candidate, then persist 1 -> 0 BEFORE executing!
            os.fsync(dir_fd)
            candidate = trial["candidate"]
            candidate_path = verify_slot_file(releases_root, candidate)
            consumed = {
                **record,
                "trial": {
                    **trial,
                    "remaining_attempts": 0,
                },
            }
            atomic_write_json(state_root, dir_fd, STATE_FILE, consumed, fail_stage=fail_stage)
            return {
                "selected_role": "candidate",
                "slot": candidate,
                "slot_path": str(candidate_path),
                "trial_tx_id": trial["transaction_id"],
                "consumed_ticket": True,
                "logical_state_after": STATE_TRIAL_AWAITING_DECISION,
            }

        # STATE_TRIAL_AWAITING_DECISION (remaining_attempts == 0): never re-launch candidate!
        os.fsync(dir_fd)
        return {
            "selected_role": "accepted",
            "slot": accepted,
            "slot_path": str(accepted_path),
            "trial_tx_id": trial["transaction_id"],
            "consumed_ticket": False,
            "logical_state_after": STATE_TRIAL_AWAITING_DECISION,
        }


def readonly_inspect_state(state_root: Path) -> dict[str, Any]:
    """Read-only probe/self-check helper: NEVER consumes a trial ticket."""
    with state_dir_lock(state_root) as dir_fd:
        record = read_state_record(dir_fd)
        return {
            "logical_state": derive_state(record),
            "accepted": record["accepted"],
            "highest_accepted_version": record["highest_accepted_version"],
            "trial": record["trial"],
        }


def _read_proc_stat_and_cmdline(pid: int) -> tuple[str, list[bytes]]:
    proc = Path("/proc") / str(pid)
    try:
        stat_raw = (proc / "stat").read_bytes()
        after_comm = stat_raw.rpartition(b") ")[2].split()
        if len(after_comm) <= 19:
            raise OptionCError("updater_proc_stat_invalid")
        if after_comm[0] == b"Z":
            raise OptionCError("updater_proc_zombie")
        start_time_ticks = after_comm[19].decode("ascii")
        if not start_time_ticks.isdigit():
            raise OptionCError("updater_proc_stat_invalid")
        cmdline = (proc / "cmdline").read_bytes().split(b"\0")
    except OSError as exc:
        raise OptionCError("updater_proc_missing") from exc
    return start_time_ticks, cmdline


def _extract_cmdline_flag(cmdline: list[bytes], flag: bytes) -> str | None:
    for idx, token in enumerate(cmdline):
        if token == flag and idx + 1 < len(cmdline) and cmdline[idx + 1]:
            return cmdline[idx + 1].decode("utf-8", "replace")
    return None


def inspect_process_identity(
    pid: int,
    *,
    expected_slot_path: Path,
    expected_slot_sha256: str,
    expected_socket_path: Path | None = None,
) -> ProcessIdentity:
    """Fast local /proc inspection verifying real PID, start_time, script path, digest, and listener."""
    start_time_ticks, cmdline = _read_proc_stat_and_cmdline(pid)
    proc = Path("/proc") / str(pid)

    resolved_slot = str(expected_slot_path.resolve(strict=True))
    expected_bytes = os.fsencode(resolved_slot)
    if expected_bytes not in cmdline:
        raise OptionCError("updater_proc_slot_mismatch")

    actual_sha = sha256_file(Path(resolved_slot))
    if actual_sha != expected_slot_sha256:
        raise OptionCError("updater_proc_digest_mismatch")

    socket_inode: str | None = None
    if expected_socket_path is not None:
        sock_inodes: set[str] = set()
        fd_dir = proc / "fd"
        try:
            for entry in fd_dir.iterdir():
                try:
                    target = os.readlink(entry)
                except OSError:
                    continue
                if target.startswith("socket:[") and target.endswith("]"):
                    sock_inodes.add(target[len("socket:[") : -1])
        except OSError as exc:
            raise OptionCError("updater_proc_fd_unavailable") from exc

        expected_sock_str = str(expected_socket_path)
        matched_inode: str | None = None
        with Path("/proc/net/unix").open(encoding="utf-8") as handle:
            for line in handle:
                parts = line.split()
                if (
                    len(parts) >= 8
                    and parts[3] == "00010000"
                    and parts[4] == "0001"
                    and parts[5] == "01"
                    and parts[7] == expected_sock_str
                    and parts[6] in sock_inodes
                ):
                    matched_inode = parts[6]
                    break
        if matched_inode is None:
            raise OptionCError("updater_proc_listener_mismatch")
        socket_inode = matched_inode

    trial_tx_id = _extract_cmdline_flag(cmdline, b"--trial-tx-id")
    return ProcessIdentity(
        pid=pid,
        start_time_ticks=start_time_ticks,
        slot_path=resolved_slot,
        slot_sha256=actual_sha,
        socket_inode=socket_inode,
        trial_tx_id=trial_tx_id,
    )


def process_is_alive(pid: int, expected_start_time_ticks: str | None = None) -> bool:
    proc = Path("/proc") / str(pid)
    try:
        stat_raw = (proc / "stat").read_bytes()
    except OSError:
        return False
    after_comm = stat_raw.rpartition(b") ")[2].split()
    if len(after_comm) <= 19 or after_comm[0] == b"Z":
        return False
    if expected_start_time_ticks is not None and after_comm[19].decode("ascii", "ignore") != expected_start_time_ticks:
        return False
    return True


def read_official_service_meta(run_root: Path) -> dict[str, Any]:
    """Read runtime supervisor metadata for the single official IPC MainPID & socket."""
    dir_fd = _validate_private_dir(run_root)
    try:
        try:
            fd = os.open(
                OFFICIAL_SERVICE_META_NAME,
                os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK,
                dir_fd=dir_fd,
            )
        except FileNotFoundError as exc:
            raise OptionCError("updater_ipc_official_service_missing") from exc
        except OSError as exc:
            raise OptionCError("updater_ipc_official_service_unreadable") from exc
        with os.fdopen(fd, "rb") as stream:
            st = os.fstat(stream.fileno())
            if (
                not stat.S_ISREG(st.st_mode)
                or stat.S_IMODE(st.st_mode) != 0o600
                or st.st_uid != os.geteuid()
                or st.st_nlink != 1
                or not (0 < st.st_size <= _RECORD_LIMIT)
            ):
                raise OptionCError("updater_ipc_official_service_invalid")
            raw = stream.read(_RECORD_LIMIT + 1)
    finally:
        os.close(dir_fd)
    try:
        meta = json.loads(raw.decode("utf-8"), object_pairs_hook=_unique_pairs)
    except (UnicodeDecodeError, ValueError) as exc:
        raise OptionCError("updater_ipc_official_service_corrupt") from exc
    required_keys = {
        "pid",
        "start_time_ticks",
        "slot_path",
        "slot_sha256",
        "socket_path",
        "socket_inode",
        "socket_fs_dev",
        "socket_fs_ino",
    }
    if not isinstance(meta, dict) or set(meta.keys()) != required_keys:
        raise OptionCError("updater_ipc_official_service_invalid")
    return meta


def ipc_call(socket_path: Path, request: dict[str, Any], *, timeout_s: float = 2.0) -> dict[str, Any]:
    """Send one JSON line request to the real AF_UNIX IPC server and parse response."""
    payload = (json.dumps(request, sort_keys=True, separators=(",", ":")) + "\n").encode("utf-8")
    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as sock:
        sock.settimeout(timeout_s)
        sock.connect(str(socket_path))
        sock.sendall(payload)
        sock.shutdown(socket.SHUT_WR)
        chunks: list[bytes] = []
        while True:
            part = sock.recv(4096)
            if not part:
                break
            chunks.append(part)
    raw = b"".join(chunks)
    if not raw.endswith(b"\n"):
        raise OptionCError("ipc_response_truncated")
    return json.loads(raw.decode("utf-8"), object_pairs_hook=_unique_pairs)


def check_realtime_write_admission(
    state_root: Path,
    releases_root: Path,
    *,
    self_slot_path: Path,
    self_version: str,
    channel: str = "ipc",
    run_root: Path | None = None,
    bound_socket_stat: tuple[int, int] | None = None,
    cli_explicit_host_call: bool = False,
    fail_dir_sync: bool = False,
    dir_fd: int | None = None,
) -> dict[str, Any]:
    """V3.1 §2.3 Step 4 + R-03/R-04 fix: Real-time persistent admission before ANY business write.

    Channel separation (R-03):
      - channel == "ipc": Must be the single official running IPC service instance (matches
        official MainPID + /proc start_time_ticks + official listening socket inode + live
        socket filesystem stat at run_root/ha-ota.sock), in addition to version + SHA-256.
      - channel == "cli": Must be an explicit host-owner direct CLI call (cli_explicit_host_call=True),
        never usable by an IPC server daemon; still enforces trial is None, accepted slot match,
        and directory fsync barrier.

    Durability barrier (R-04):
      - Calls os.fsync(dir_fd) inside state_dir_lock before admitting writes so visible-but-unsynced
        state transitions never permit dirty writes.
    """
    if channel not in ("ipc", "cli"):
        raise OptionCError("updater_admission_channel_invalid")
    actual_self_sha = sha256_file(self_slot_path.resolve(strict=True))

    def _check(fd: int) -> dict[str, Any]:
        record = read_state_record(fd)
        if derive_state(record) != STATE_NORMAL:
            raise OptionCError("updater_trial_readonly_active")
        accepted = record["accepted"]
        verify_slot_file(releases_root, accepted)
        if accepted["version"] != self_version or accepted["pyz_sha256"] != actual_self_sha:
            raise OptionCError("updater_process_not_accepted")

        # R-04 durability barrier: confirm state directory is durably synced before allowing write!
        try:
            if fail_dir_sync:
                raise OSError(errno.EIO, "injected admission dir_fsync failure")
            os.fsync(fd)
        except OSError as exc:
            raise OptionCError("updater_state_dir_sync_failed") from exc

        if channel == "ipc":
            if run_root is None:
                raise OptionCError("updater_ipc_not_official_instance")
            try:
                meta = read_official_service_meta(run_root)
            except OptionCError as exc:
                raise OptionCError("updater_ipc_not_official_instance") from exc
            official_sock = (run_root / OFFICIAL_IPC_SOCKET_NAME).resolve()
            if meta["socket_path"] != str(official_sock):
                raise OptionCError("updater_ipc_not_official_instance")
            self_pid = os.getpid()
            try:
                self_ticks, _ = _read_proc_stat_and_cmdline(self_pid)
            except OptionCError as exc:
                raise OptionCError("updater_ipc_not_official_instance") from exc
            if meta["pid"] != self_pid or meta["start_time_ticks"] != self_ticks:
                raise OptionCError("updater_ipc_not_official_instance")
            try:
                sock_st = os.lstat(official_sock)
            except OSError as exc:
                raise OptionCError("updater_ipc_not_official_instance") from exc
            if (
                not stat.S_ISSOCK(sock_st.st_mode)
                or sock_st.st_uid != os.geteuid()
                or sock_st.st_dev != meta["socket_fs_dev"]
                or sock_st.st_ino != meta["socket_fs_ino"]
            ):
                raise OptionCError("updater_ipc_not_official_instance")
            if bound_socket_stat is not None and (sock_st.st_dev, sock_st.st_ino) != bound_socket_stat:
                raise OptionCError("updater_ipc_not_official_instance")
            try:
                live_id = inspect_process_identity(
                    self_pid,
                    expected_slot_path=self_slot_path,
                    expected_slot_sha256=accepted["pyz_sha256"],
                    expected_socket_path=official_sock,
                )
            except OptionCError as exc:
                raise OptionCError("updater_ipc_not_official_instance") from exc
            if live_id.socket_inode != meta["socket_inode"]:
                raise OptionCError("updater_ipc_not_official_instance")
        else:
            # Explicit direct host CLI admission
            if not cli_explicit_host_call:
                raise OptionCError("updater_cli_admission_explicit_flag_required")
            st_dir = os.fstat(fd)
            if st_dir.st_uid != os.geteuid():
                raise OptionCError("updater_cli_owner_mismatch")

        return record

    if dir_fd is not None:
        return _check(dir_fd)
    with state_dir_lock(state_root) as acquired_fd:
        return _check(acquired_fd)


def register_business_upgrade(
    maint_root: Path,
    state_root: Path,
    releases_root: Path,
    *,
    self_slot_path: Path,
    self_version: str,
    component: str,
    target_version: str,
    business_auth_id: str,
    channel: str = "cli",
    run_root: Path | None = None,
    bound_socket_stat: tuple[int, int] | None = None,
    cli_explicit_host_call: bool = True,
    fail_dir_sync: bool = False,
    hold_after_lock_s: float = 0.0,
    lock_trace: list[str] | None = None,
) -> dict[str, Any]:
    """Shared business write admission + registration under maintenance -> state dir lock."""
    if component not in ("manager", "broker", "homeassistant"):
        raise OptionCError("business_component_invalid")

    with ordered_locks(maint_root, state_root, trace=lock_trace) as dir_fd:
        if hold_after_lock_s > 0:
            time.sleep(hold_after_lock_s)
        check_realtime_write_admission(
            state_root,
            releases_root,
            self_slot_path=self_slot_path,
            self_version=self_version,
            channel=channel,
            run_root=run_root,
            bound_socket_stat=bound_socket_stat,
            cli_explicit_host_call=cli_explicit_host_call,
            fail_dir_sync=fail_dir_sync,
            dir_fd=dir_fd,
        )
        if _has_active_business_tx(dir_fd):
            raise OptionCError("business_upgrade_already_active")

        # Check business authorization single-use ledger
        auth_path = state_root / BUSINESS_AUTH_FILE
        used_auths: list[str] = []
        if auth_path.exists():
            used_auths = json.loads(auth_path.read_text(encoding="utf-8")).get("consumed", [])
        if business_auth_id in used_auths:
            raise OptionCError("business_auth_already_consumed")

        tx_doc = {
            "component": component,
            "target_version": target_version,
            "authorization_id": business_auth_id,
            "status": "QUEUED",
            "registered_by_version": self_version,
            "registered_by_pid": os.getpid(),
            "registered_channel": channel,
        }
        atomic_write_json(state_root, dir_fd, BUSINESS_TX_FILE, tx_doc)
        atomic_write_json(
            state_root,
            dir_fd,
            BUSINESS_AUTH_FILE,
            {"consumed": [*used_auths, business_auth_id]},
        )
        return tx_doc


def commit_trial(
    state_root: Path,
    releases_root: Path,
    *,
    transaction_id: str,
    verified_identity: ProcessIdentity,
    socket_path: Path,
    boot_sha256: str | None = None,
    now_monotonic: int | None = None,
    before_replace_hook: Callable[[], None] | None = None,
    after_replace_hook: Callable[[], None] | None = None,
    fail_stage: str | None = None,
    lock_timeout_s: float = 2.0,
) -> dict[str, Any]:
    """V3.1 §2.4 Commit: under short state dir lock, re-verify tx, deadline, and running identity."""
    with state_dir_lock(state_root, timeout_s=lock_timeout_s) as dir_fd:
        record = read_state_record(dir_fd)
        boot = current_boot_sha256() if boot_sha256 is None else boot_sha256
        if derive_state(record) != STATE_TRIAL_AWAITING_DECISION:
            raise OptionCError("updater_commit_not_in_trial_awaiting_decision")
        trial = record["trial"]
        assert trial is not None
        if trial["transaction_id"] != transaction_id:
            raise OptionCError("updater_commit_tx_mismatch")
        if trial["boot_sha256"] != boot:
            raise OptionCError("updater_commit_boot_mismatch")
        now = int(time.monotonic()) if now_monotonic is None else int(now_monotonic)
        if now >= trial["deadline_monotonic"]:
            raise OptionCError("updater_commit_expired_or_revoked")

        candidate = trial["candidate"]
        cand_path = verify_slot_file(releases_root, candidate)

        if before_replace_hook is not None:
            before_replace_hook()

        # Fast local re-check of candidate identity inside state dir lock (no external wait!)
        current_id = inspect_process_identity(
            verified_identity.pid,
            expected_slot_path=cand_path,
            expected_slot_sha256=candidate["pyz_sha256"],
            expected_socket_path=socket_path,
        )
        if (
            current_id.pid != verified_identity.pid
            or current_id.start_time_ticks != verified_identity.start_time_ticks
            or current_id.slot_sha256 != verified_identity.slot_sha256
            or current_id.socket_inode != verified_identity.socket_inode
        ):
            raise OptionCError("updater_commit_process_changed")

        # Re-check deadline right before publishing
        now2 = int(time.monotonic()) if now_monotonic is None else int(now_monotonic)
        if now2 >= trial["deadline_monotonic"]:
            raise OptionCError("updater_commit_expired_or_revoked")

        promoted = {
            "schema": STATE_SCHEMA,
            "accepted": candidate,
            "highest_accepted_version": record["highest_accepted_version"],
            "consumed_authorizations": record["consumed_authorizations"],
            "trial": None,
        }
        validate_state_record(promoted)
        atomic_write_json(state_root, dir_fd, STATE_FILE, promoted, fail_stage=fail_stage)

    if after_replace_hook is not None:
        after_replace_hook()
    return promoted


class RealProcessServiceHandle:
    """Minimal real Linux child-process launcher for the IPC service (NOT a systemd simulator)."""

    def __init__(
        self,
        *,
        maint_root: Path,
        state_root: Path,
        releases_root: Path,
        socket_path: Path,
        launch_log: Path,
        backup_dir: Path,
    ) -> None:
        self.maint_root = maint_root
        self.state_root = state_root
        self.releases_root = releases_root
        self.socket_path = socket_path
        self.run_root = socket_path.parent
        self.launch_log = launch_log
        self.backup_dir = backup_dir
        self.proc: subprocess.Popen[bytes] | None = None
        self.identity: ProcessIdentity | None = None
        self.start_count: int = 0
        self.restart_count: int = 0

    def _write_official_meta(self, identity: ProcessIdentity) -> None:
        st = os.lstat(self.socket_path)
        meta = {
            "pid": identity.pid,
            "start_time_ticks": identity.start_time_ticks,
            "slot_path": identity.slot_path,
            "slot_sha256": identity.slot_sha256,
            "socket_path": str(self.socket_path.resolve()),
            "socket_inode": identity.socket_inode,
            "socket_fs_dev": st.st_dev,
            "socket_fs_ino": st.st_ino,
        }
        dir_fd = _validate_private_dir(self.run_root)
        try:
            atomic_write_json(self.run_root, dir_fd, OFFICIAL_SERVICE_META_NAME, meta)
        finally:
            os.close(dir_fd)

    def _clear_official_meta(self, *, only_if_pid: int | None = None) -> None:
        meta_path = self.run_root / OFFICIAL_SERVICE_META_NAME
        if only_if_pid is not None and meta_path.exists():
            try:
                cur = read_official_service_meta(self.run_root)
                if cur.get("pid") != only_if_pid:
                    return
            except OptionCError:
                pass
        meta_path.unlink(missing_ok=True)

    def _owned_socket_fs_stat(self, pid: int | None) -> tuple[int, int] | None:
        if pid is None:
            return None
        try:
            meta = read_official_service_meta(self.run_root)
        except OptionCError:
            return None
        if meta.get("pid") != pid:
            return None
        return (int(meta["socket_fs_dev"]), int(meta["socket_fs_ino"]))

    def _unlink_socket_if_owned(
        self,
        *,
        expected_pid: int | None,
        expected_fs_stat: tuple[int, int] | None,
    ) -> bool:
        """R-01A fix: Unlink socket_path ONLY if it still belongs to the stopped process/inode."""
        if expected_pid is None or expected_fs_stat is None:
            return False
        meta_path = self.run_root / OFFICIAL_SERVICE_META_NAME
        if meta_path.exists():
            try:
                cur_meta = read_official_service_meta(self.run_root)
                if cur_meta.get("pid") != expected_pid:
                    return False
            except OptionCError:
                return False
        try:
            cur_st = os.lstat(self.socket_path)
        except FileNotFoundError:
            return False
        except OSError:
            return False
        if (cur_st.st_dev, cur_st.st_ino) != expected_fs_stat:
            return False
        self.socket_path.unlink(missing_ok=True)
        return True

    def stop_current(self, *, timeout_s: float = 2.0) -> None:
        stopped_pid: int | None = None
        owned_fs_stat: tuple[int, int] | None = None
        if self.proc is not None:
            stopped_pid = self.proc.pid
            owned_fs_stat = self._owned_socket_fs_stat(stopped_pid)
            if self.proc.poll() is None:
                self.proc.terminate()
                try:
                    self.proc.wait(timeout=timeout_s)
                except subprocess.TimeoutExpired:
                    self.proc.kill()
                    self.proc.wait(timeout=2.0)
            self.proc = None
            self.identity = None
        self._clear_official_meta(only_if_pid=stopped_pid)
        self._unlink_socket_if_owned(expected_pid=stopped_pid, expected_fs_stat=owned_fs_stat)

    def stop_verified_target(
        self,
        *,
        expected_tx_id: str,
        expected_candidate_slot: dict[str, str],
        timeout_s: float = 2.0,
    ) -> str:
        """R-01 fix: Stop ONLY if the currently running process belongs to expected_tx_id.

        Never blindly kills a newly switched transaction's candidate or unrelated process,
        and never unlinks socket_path unless ownership still matches the stopped process/inode.
        Returns one of: "stopped", "no_process", "foreign_target_protected".
        """
        proc = self.proc
        if proc is None or proc.poll() is not None:
            self.proc = None
            self.identity = None
            return "no_process"

        try:
            live_ticks, cmdline = _read_proc_stat_and_cmdline(proc.pid)
        except OptionCError:
            self.proc = None
            self.identity = None
            return "no_process"

        running_tx_id = _extract_cmdline_flag(cmdline, b"--trial-tx-id")
        running_ver = _extract_cmdline_flag(cmdline, b"--version")
        if running_tx_id != expected_tx_id or running_ver != expected_candidate_slot["version"]:
            # Currently running process does NOT belong to expected_tx_id -> protect it!
            return "foreign_target_protected"

        # Confirm process identity still matches immediately before signaling
        if not process_is_alive(proc.pid, expected_start_time_ticks=live_ticks):
            self.proc = None
            self.identity = None
            return "no_process"

        pid = proc.pid
        owned_fs_stat = self._owned_socket_fs_stat(pid)
        proc.terminate()
        try:
            proc.wait(timeout=timeout_s)
        except subprocess.TimeoutExpired:
            if process_is_alive(pid, expected_start_time_ticks=live_ticks):
                proc.kill()
                proc.wait(timeout=2.0)
        if self.proc is proc:
            self.proc = None
            self.identity = None
        self._clear_official_meta(only_if_pid=pid)
        self._unlink_socket_if_owned(expected_pid=pid, expected_fs_stat=owned_fs_stat)
        return "stopped"

    def _spawn_from_decision(
        self,
        decision: dict[str, Any],
        *,
        wait_ready_s: float = 3.0,
        extra_env: dict[str, str] | None = None,
    ) -> dict[str, Any]:
        slot = decision["slot"]
        slot_path = Path(decision["slot_path"]).resolve(strict=True)
        env = {
            "PATH": os.environ.get("PATH", "/usr/bin:/bin"),
            "PYTHONDONTWRITEBYTECODE": "1",
            **(extra_env or {}),
        }
        cmd = [
            sys.executable,
            str(slot_path),
            "--maint-root",
            str(self.maint_root),
            "--state-root",
            str(self.state_root),
            "--releases-root",
            str(self.releases_root),
            "--run-root",
            str(self.run_root),
            "--socket-path",
            str(self.socket_path),
            "--launch-log",
            str(self.launch_log),
            "--backup-dir",
            str(self.backup_dir),
            "--version",
            slot["version"],
        ]
        if decision["trial_tx_id"] is not None:
            cmd.extend(["--trial-tx-id", decision["trial_tx_id"]])

        self.proc = subprocess.Popen(
            cmd,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            env=env,
        )
        self.start_count += 1

        # Wait for socket & health readiness
        deadline = time.monotonic() + wait_ready_s
        while time.monotonic() < deadline:
            if self.proc.poll() is not None:
                raise OptionCError("updater_service_exited_early")
            if self.socket_path.exists():
                try:
                    resp = ipc_call(self.socket_path, {"operation": "health"}, timeout_s=0.5)
                    if resp.get("accepted") is True and resp.get("version") == slot["version"]:
                        self.identity = inspect_process_identity(
                            self.proc.pid,
                            expected_slot_path=slot_path,
                            expected_slot_sha256=slot["pyz_sha256"],
                            expected_socket_path=self.socket_path,
                        )
                        self._write_official_meta(self.identity)
                        return {**decision, "spawned": True, "pid": self.proc.pid, "identity": self.identity}
                except (OSError, OptionCError):
                    pass
            time.sleep(0.03)
        raise OptionCError("updater_service_ready_timeout")

    def start_via_launcher(
        self,
        *,
        boot_sha256: str | None = None,
        now_monotonic: int | None = None,
        consume_fail_stage: str | None = None,
        crash_after_consume: bool = False,
        wait_ready_s: float = 3.0,
        extra_env: dict[str, str] | None = None,
        skip_stop: bool = False,
        require_revoked_trial_tx_id: str | None = None,
    ) -> dict[str, Any]:
        """Stop any previous instance (unless skip_stop), consume ticket if valid, and spawn slot."""
        if not skip_stop:
            self.stop_current()
        elif self.proc is not None and self.proc.poll() is None:
            raise OptionCError("updater_recovery_live_process_already_running")
        decision = consume_for_ipc_launch(
            self.state_root,
            self.releases_root,
            boot_sha256=boot_sha256,
            now_monotonic=now_monotonic,
            fail_stage=consume_fail_stage,
            require_revoked_trial_tx_id=require_revoked_trial_tx_id,
        )
        self.restart_count += 1
        if crash_after_consume:
            return {**decision, "spawned": False, "pid": None}
        return self._spawn_from_decision(decision, wait_ready_s=wait_ready_s, extra_env=extra_env)


def recover_trial(
    state_root: Path,
    releases_root: Path,
    service: RealProcessServiceHandle,
    *,
    force: bool = False,
    expected_tx_id: str | None = None,
    boot_sha256: str | None = None,
    now_monotonic: int | None = None,
    interrupt_after_step: int | None = None,
    before_step2_hook: Callable[[], None] | None = None,
    before_stop_target_hook: Callable[[], None] | None = None,
    step1_fail_stage: str | None = None,
    step4_fail_stage: str | None = None,
    lock_timeout_s: float = 2.0,
) -> dict[str, Any]:
    """V3.1 §2.4 Exact 4-step recovery order (NEVER acquires .maintenance.lock!).

    R-01 fix: Never blindly restarts the service; re-verifies trial.transaction_id under
              short state_dir_lock before acting AND verifies the running target process
              belongs to target_tx_id before signaling it.
    R-02 fix: Monotonic clock and boot identity are read strictly INSIDE state_dir_lock
              in Steps 1 and 4 (and inside consume_for_ipc_launch in Step 2).
    R-04 fix: Step 1 & Step 4 persistence failures leave trial/durability fail-closed.
    """
    # --- STEP 1: Revoke/zero remaining_attempts while KEEPING trial on disk ---
    with state_dir_lock(state_root, timeout_s=lock_timeout_s) as dir_fd:
        record = read_state_record(dir_fd)
        now_s1 = int(time.monotonic()) if now_monotonic is None else int(now_monotonic)
        boot_s1 = current_boot_sha256() if boot_sha256 is None else boot_sha256
        if derive_state(record) == STATE_NORMAL:
            os.fsync(dir_fd)
            return {"outcome": "already_normal", "accepted": record["accepted"], "trial": None}
        trial = record["trial"]
        assert trial is not None
        if expected_tx_id is not None and trial["transaction_id"] != expected_tx_id:
            return {
                "outcome": "stale_tx_ignored",
                "expected_tx_id": expected_tx_id,
                "current_tx_id": trial["transaction_id"],
            }

        expired_or_cross_boot = (trial["boot_sha256"] != boot_s1) or (now_s1 >= trial["deadline_monotonic"])
        if not force and not expired_or_cross_boot:
            return {"outcome": "trial_still_live", "tx_id": trial["transaction_id"]}

        # Tighten deadline strictly below now on early abort (force=True) so old activator loses commit eligibility!
        new_deadline = min(trial["deadline_monotonic"], max(1, now_s1 - 1)) if force else trial["deadline_monotonic"]
        updated_trial = {
            **trial,
            "remaining_attempts": 0,
            "deadline_monotonic": new_deadline,
        }
        step1_record = {**record, "trial": updated_trial}
        atomic_write_json(state_root, dir_fd, STATE_FILE, step1_record, fail_stage=step1_fail_stage)
        target_tx_id = trial["transaction_id"]
        target_candidate = trial["candidate"]
        accepted = record["accepted"]
        accepted_path = verify_slot_file(releases_root, accepted)

    if interrupt_after_step == 1:
        raise OptionCError("injected_interrupt_after_step_1")

    if before_step2_hook is not None:
        before_step2_hook()

    # --- STEP 2: Re-check tx ownership, stop ONLY target_tx_id's candidate, bring up accepted ---
    with state_dir_lock(state_root, timeout_s=lock_timeout_s) as dir_fd:
        check_s2 = read_state_record(dir_fd)
        if derive_state(check_s2) == STATE_NORMAL:
            os.fsync(dir_fd)
            return {
                "outcome": "stale_tx_ignored",
                "expected_tx_id": target_tx_id,
                "current_tx_id": None,
            }
        s2_trial = check_s2["trial"]
        assert s2_trial is not None
        if s2_trial["transaction_id"] != target_tx_id or s2_trial["remaining_attempts"] != 0:
            return {
                "outcome": "stale_tx_ignored",
                "expected_tx_id": target_tx_id,
                "current_tx_id": s2_trial["transaction_id"],
            }

    accepted_already_healthy = False
    if service.proc is not None and service.proc.poll() is None and service.identity is not None:
        try:
            live_id = inspect_process_identity(
                service.proc.pid,
                expected_slot_path=accepted_path,
                expected_slot_sha256=accepted["pyz_sha256"],
                expected_socket_path=service.socket_path,
            )
            health = ipc_call(service.socket_path, {"operation": "health"}, timeout_s=1.0)
            if (
                health.get("accepted") is True
                and health.get("version") == accepted["version"]
                and live_id.slot_sha256 == accepted["pyz_sha256"]
            ):
                accepted_already_healthy = True
        except (OSError, OptionCError):
            accepted_already_healthy = False

    if not accepted_already_healthy:
        if before_stop_target_hook is not None:
            before_stop_target_hook()
        stop_status = service.stop_verified_target(
            expected_tx_id=target_tx_id,
            expected_candidate_slot=target_candidate,
        )
        if stop_status == "foreign_target_protected":
            return {
                "outcome": "stale_tx_target_mismatch",
                "expected_tx_id": target_tx_id,
            }
        # Re-check under short state_dir_lock that target_tx_id is STILL the active revoked trial
        with state_dir_lock(state_root, timeout_s=lock_timeout_s) as dir_fd:
            check_launch = read_state_record(dir_fd)
            if derive_state(check_launch) == STATE_NORMAL:
                os.fsync(dir_fd)
                return {
                    "outcome": "stale_tx_ignored",
                    "expected_tx_id": target_tx_id,
                    "current_tx_id": None,
                }
            cl_trial = check_launch["trial"]
            assert cl_trial is not None
            if cl_trial["transaction_id"] != target_tx_id or cl_trial["remaining_attempts"] != 0:
                return {
                    "outcome": "stale_tx_ignored",
                    "expected_tx_id": target_tx_id,
                    "current_tx_id": cl_trial["transaction_id"],
                }
        # Pass original now_monotonic (None in real-clock mode so launcher reads fresh clock in lock)
        try:
            service.start_via_launcher(
                boot_sha256=boot_sha256,
                now_monotonic=now_monotonic,
                skip_stop=True,
                require_revoked_trial_tx_id=target_tx_id,
            )
        except OptionCError as err:
            if err.code in (
                "updater_recovery_stale_tx_before_launch",
                "updater_recovery_live_process_already_running",
            ):
                return {
                    "outcome": "stale_tx_ignored",
                    "expected_tx_id": target_tx_id,
                    "reason": err.code,
                }
            raise

    if interrupt_after_step == 2:
        raise OptionCError("injected_interrupt_after_step_2")

    # --- STEP 3: Confirm candidate exited, verify accepted identity + listener + IPC health ---
    if service.proc is None or service.proc.poll() is not None:
        raise OptionCError("updater_recovery_accepted_not_running")
    verified_accepted_id = inspect_process_identity(
        service.proc.pid,
        expected_slot_path=accepted_path,
        expected_slot_sha256=accepted["pyz_sha256"],
        expected_socket_path=service.socket_path,
    )
    health_resp = ipc_call(service.socket_path, {"operation": "health"}, timeout_s=1.0)
    if health_resp.get("accepted") is not True or health_resp.get("version") != accepted["version"]:
        raise OptionCError("updater_recovery_health_failed")
    status_resp = ipc_call(service.socket_path, {"operation": "product_status"}, timeout_s=1.0)
    if status_resp.get("accepted") is not True:
        raise OptionCError("updater_recovery_status_failed")

    if interrupt_after_step == 3:
        raise OptionCError("injected_interrupt_after_step_3")

    # --- STEP 4: Re-acquire state dir lock, verify consistency, and FINALLY clear trial ---
    with state_dir_lock(state_root, timeout_s=lock_timeout_s) as dir_fd:
        latest = read_state_record(dir_fd)
        now_s4 = int(time.monotonic()) if now_monotonic is None else int(now_monotonic)
        boot_s4 = current_boot_sha256() if boot_sha256 is None else boot_sha256
        if derive_state(latest) == STATE_NORMAL:
            os.fsync(dir_fd)
            return {"outcome": "already_normal", "accepted": latest["accepted"], "trial": None}
        latest_trial = latest["trial"]
        assert latest_trial is not None
        if latest_trial["transaction_id"] != target_tx_id:
            raise OptionCError("updater_recovery_tx_replaced")
        if latest["accepted"] != accepted:
            raise OptionCError("updater_recovery_accepted_changed")
        if latest_trial["remaining_attempts"] != 0:
            raise OptionCError("updater_recovery_remaining_nonzero")
        if latest_trial["boot_sha256"] == boot_s4 and now_s4 < latest_trial["deadline_monotonic"]:
            raise OptionCError("updater_recovery_trial_not_expired")

        # Fast local identity re-check of accepted process before clearing trial
        rechecked = inspect_process_identity(
            verified_accepted_id.pid,
            expected_slot_path=accepted_path,
            expected_slot_sha256=accepted["pyz_sha256"],
            expected_socket_path=service.socket_path,
        )
        if (
            rechecked.pid != verified_accepted_id.pid
            or rechecked.start_time_ticks != verified_accepted_id.start_time_ticks
            or rechecked.socket_inode != verified_accepted_id.socket_inode
        ):
            raise OptionCError("updater_recovery_accepted_changed_before_clear")

        cleared = {
            "schema": STATE_SCHEMA,
            "accepted": accepted,
            "highest_accepted_version": latest["highest_accepted_version"],
            "consumed_authorizations": latest["consumed_authorizations"],
            "trial": None,
        }
        validate_state_record(cleared)
        atomic_write_json(state_root, dir_fd, STATE_FILE, cleared, fail_stage=step4_fail_stage)

    return {
        "outcome": "recovered",
        "accepted": accepted,
        "trial": None,
        "restarted_accepted": not accepted_already_healthy,
        "accepted_identity": verified_accepted_id,
    }


def write_slot_script(
    releases_root: Path,
    version: str,
    *,
    crash_on_start: bool = False,
) -> tuple[Path, str]:
    """Generate a real standalone slot Python executable for isolated subprocess testing."""
    slot_dir = releases_root / version
    slot_dir.mkdir(parents=True, exist_ok=True)
    os.chmod(slot_dir, 0o755)
    slot_path = slot_dir / "updater_slot.py"
    proto_dir = Path(__file__).resolve().parent

    script = f'''#!/usr/bin/env python3
"""Isolated slot binary v{version} for Option C feasibility testing."""
from __future__ import annotations

import argparse
import json
import os
import signal
import socket
import sys
import time
from pathlib import Path

sys.path.insert(0, {str(proto_dir)!r})
import option_c_prototype as proto

CRASH_ON_START = {crash_on_start!r}
SLOT_VERSION = {version!r}


def _append_launch_log(log_path: Path, entry: dict) -> None:
    line = (json.dumps(entry, sort_keys=True, separators=(",", ":")) + "\\n").encode("utf-8")
    fd = os.open(log_path, os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600)
    try:
        os.write(fd, line)
        os.fsync(fd)
    finally:
        os.close(fd)


def _handle_request(
    req: dict,
    *,
    maint_root: Path,
    state_root: Path,
    releases_root: Path,
    run_root: Path,
    bound_socket_stat: tuple[int, int],
    backup_dir: Path,
    self_path: Path,
    version: str,
    trial_tx_id: str | None,
) -> dict:
    op = req.get("operation")
    if not isinstance(op, str):
        return {{"accepted": False, "code": "invalid_operation"}}

    # Read-only whitelist (allowed during trial and normal operation)
    if op in proto.READONLY_IPC_OPERATIONS:
        try:
            snap = proto.readonly_inspect_state(state_root)
        except proto.OptionCError as err:
            return {{"accepted": False, "code": err.code}}
        return {{
            "accepted": True,
            "code": op,
            "version": version,
            "pid": os.getpid(),
            "logical_state": snap["logical_state"],
            "accepted_version": snap["accepted"]["version"],
            "trial_tx_id": snap["trial"]["transaction_id"] if snap["trial"] else None,
            "launch_trial_tx_id": trial_tx_id,
        }}

    # Default-deny unknown operations
    if op not in proto.WRITE_IPC_OPERATIONS:
        return {{"accepted": False, "code": "operation_not_allowed"}}

    # Explicit write operations: ALWAYS perform real-time IPC instance + disk admission check!
    fail_dir_sync = bool(req.get("inject_dir_sync_fail", False))
    try:
        if op in ("submit_manager_upgrade", "submit_broker_upgrade", "submit_ha_upgrade"):
            component_map = {{
                "submit_manager_upgrade": "manager",
                "submit_broker_upgrade": "broker",
                "submit_ha_upgrade": "homeassistant",
            }}
            tx = proto.register_business_upgrade(
                maint_root,
                state_root,
                releases_root,
                self_slot_path=self_path,
                self_version=version,
                component=component_map[op],
                target_version=str(req.get("target_version", "2.0.0")),
                business_auth_id=str(req.get("authorization_id", f"AUTH-{{op}}")),
                channel="ipc",
                run_root=run_root,
                bound_socket_stat=bound_socket_stat,
                cli_explicit_host_call=False,
                fail_dir_sync=fail_dir_sync,
            )
            return {{"accepted": True, "code": "registered", "tx": tx, "pid": os.getpid()}}
        if op == "delete_backup":
            with proto.ordered_locks(maint_root, state_root) as dir_fd:
                proto.check_realtime_write_admission(
                    state_root,
                    releases_root,
                    self_slot_path=self_path,
                    self_version=version,
                    channel="ipc",
                    run_root=run_root,
                    bound_socket_stat=bound_socket_stat,
                    cli_explicit_host_call=False,
                    fail_dir_sync=fail_dir_sync,
                    dir_fd=dir_fd,
                )
                target = backup_dir / str(req.get("name", "backup-1.dat"))
                if target.exists():
                    target.unlink()
            return {{"accepted": True, "code": "backup_deleted", "pid": os.getpid()}}
    except proto.OptionCError as err:
        return {{"accepted": False, "code": err.code, "pid": os.getpid()}}

    return {{"accepted": False, "code": "operation_not_allowed"}}


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--maint-root", type=Path, required=True)
    parser.add_argument("--state-root", type=Path, required=True)
    parser.add_argument("--releases-root", type=Path, required=True)
    parser.add_argument("--run-root", type=Path, default=None)
    parser.add_argument("--socket-path", type=Path, required=True)
    parser.add_argument("--launch-log", type=Path, required=True)
    parser.add_argument("--backup-dir", type=Path, required=True)
    parser.add_argument("--version", required=True)
    parser.add_argument("--trial-tx-id", default=None)
    args = parser.parse_args()

    run_root = args.run_root if args.run_root is not None else args.socket_path.parent
    self_path = Path(__file__).resolve(strict=True)
    _append_launch_log(
        args.launch_log,
        {{
            "version": args.version,
            "pid": os.getpid(),
            "trial_tx_id": args.trial_tx_id,
            "ts": time.time(),
        }},
    )

    if CRASH_ON_START or os.environ.get("SIMULATE_ACCEPTED_CRASH") == "1":
        return 42

    stop = False

    def _on_term(_signum, _frame):
        nonlocal stop
        stop = True

    signal.signal(signal.SIGTERM, _on_term)
    signal.signal(signal.SIGINT, _on_term)

    args.socket_path.unlink(missing_ok=True)
    srv = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    bound_path_fd: int | None = None
    try:
        srv.bind(str(args.socket_path))
        os.chmod(args.socket_path, 0o600)
        sock_st = os.lstat(args.socket_path)
        bound_socket_stat = (sock_st.st_dev, sock_st.st_ino)
        # Keep an O_PATH fd open so the filesystem inode cannot be recycled while we run
        if hasattr(os, "O_PATH"):
            bound_path_fd = os.open(args.socket_path, os.O_PATH | os.O_NOFOLLOW)
        srv.listen(8)
        srv.settimeout(0.1)
        while not stop:
            try:
                conn, _ = srv.accept()
            except TimeoutError:
                continue
            except OSError:
                if stop:
                    break
                raise
            with conn:
                conn.settimeout(1.0)
                chunks = []
                while True:
                    chunk = conn.recv(4096)
                    if not chunk:
                        break
                    chunks.append(chunk)
                raw = b"".join(chunks).strip()
                try:
                    req = json.loads(raw.decode("utf-8"))
                    if not isinstance(req, dict):
                        resp = {{"accepted": False, "code": "invalid_json"}}
                    else:
                        resp = _handle_request(
                            req,
                            maint_root=args.maint_root,
                            state_root=args.state_root,
                            releases_root=args.releases_root,
                            run_root=run_root,
                            bound_socket_stat=bound_socket_stat,
                            backup_dir=args.backup_dir,
                            self_path=self_path,
                            version=args.version,
                            trial_tx_id=args.trial_tx_id,
                        )
                except Exception:
                    resp = {{"accepted": False, "code": "request_parse_error"}}
                conn.sendall((json.dumps(resp, sort_keys=True, separators=(",", ":")) + "\\n").encode("utf-8"))
    finally:
        srv.close()
        if bound_path_fd is not None:
            os.close(bound_path_fd)
        # Only unlink if socket_path still points to OUR bound inode (never unlink a successor's socket!)
        try:
            cur_st = os.lstat(args.socket_path)
            if (cur_st.st_dev, cur_st.st_ino) == bound_socket_stat:
                args.socket_path.unlink(missing_ok=True)
        except OSError:
            pass
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
'''
    slot_path.write_text(script, encoding="utf-8")
    os.chmod(slot_path, 0o755)
    return slot_path, sha256_file(slot_path)
