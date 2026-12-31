#!/usr/bin/env python3
"""Stable host entry for selecting a verified Updater slot without importing it.

KF-199 V3.1 Option C minimal product implementation:
- Exactly 3 derived logical states in v2 records (no persisted phase/state field):
  * trial is None                      -> NORMAL
  * trial is not None, remaining == 1  -> PENDING_TRIAL
  * trial is not None, remaining == 0  -> TRIAL_AWAITING_DECISION
- Legacy v1 (gh.n3w-t1-core-updater-activation/1) records are explicitly recognized:
  unfinished legacy transactions never convert into Option C tickets and recover safely.
- Exactly 2 lock classes (no Switch lock, no long-lived Controller lock, no 3rd lock):
  * Maintenance lock (.maintenance.lock)
  * State directory lock (fcntl.flock on state_root directory fd)
  Fixed lock order whenever both are needed: maintenance_lock -> state_dir_lock.
- ZERO external systemctl invocations are allowed while holding state_dir_lock.
- Single locked ticket-issuing core (_issue_trial_locked) shared by all issuing entrypoints.
- Approved A2 persistence semantics: single dir_fsync EIO triggers in-lock compensating
  revocation (0 candidate starts); dual persistence fault preserves both error layers,
  reports uncertain persistence, and forbids active restart by the failing flow.
"""

from __future__ import annotations

import fcntl
import hashlib
import json
import os
import re
import socket
import stat
import subprocess
import sys
import tempfile
import time
from collections.abc import Callable
from contextlib import contextmanager
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

STATE_ROOT = Path("/var/lib/n3w-t1-core-updater")
RELEASES_ROOT = Path("/opt/n3w-t1-core-updater/releases")
ACTIVATION_RECORD = "updater-activation.json"
ACTIVATION_SCHEMA_V1 = "gh.n3w-t1-core-updater-activation/1"
ACTIVATION_SCHEMA_V2 = "gh.n3w-t1-core-updater-activation/2"
ACTIVATION_SCHEMA = ACTIVATION_SCHEMA_V2
INSTALLED_RECORD = "updater-installed.json"
INSTALLED_SCHEMA = "gh.n3w-t1-core-updater-installed/1"
MIGRATION_RECORD = "updater-migration.json"
MIGRATION_SCHEMA = "gh.n3w-t1-updater-migration/1"
TRIAL_AUTHORIZATION_RECORD = "updater-trial-authorization.json"
TRIAL_AUTHORIZATION_SCHEMA = "gh.n3w-t1-core-updater-trial-authorization/1"

# Derived logical states for Option C v2 (never persisted as a separate field).
STATE_NORMAL = "NORMAL"
STATE_PENDING_TRIAL = "PENDING_TRIAL"
STATE_TRIAL_AWAITING_DECISION = "TRIAL_AWAITING_DECISION"

# Legacy v1 phases kept strictly for explicit recognition & safe recovery.
LEGACY_ACTIVE_PHASES = frozenset({
    "ARMING", "TRIAL", "STARTING", "SWITCHING", "VERIFYING", "COMMITTING", "RESTORING",
})
LEGACY_TERMINAL_PHASES = frozenset({"COMMITTED", "ROLLED_BACK"})

# Admission covers activation through commit, not post-revocation recovery.
DEFAULT_TRIAL_TTL_SECONDS = 300
# Before raising H, both the local grant and the effective trial window must
# have 265 seconds left. Internal callers requesting shorter TTLs are rejected.
MIN_REMAINING_TRIAL_SECONDS = 265
SLOT_COMMAND_SECONDS = 8
SLOT_BUDGET_SECONDS = 51
IPC_RESTART_SECONDS = 75
RECOVERY_WAIT_SECONDS = 300
CONTROLLER_WAIT_SECONDS = 650
MAX_TRIAL_TTL_SECONDS = 300
MAX_CONSUMED_AUTHORIZATIONS = 256

RECOVERY_COMMAND = "--recover-updater"
RESUME_COMMAND = "--resume-updater-recovery"
CHECK_TRIAL_COMMAND = "--check-updater-trial"
ACTIVATE_COMMAND = "--activate-updater-trial"
DELEGATE_ACTIVATE_COMMAND = "--delegate-updater-activate"
DELEGATE_RECOVERY_COMMAND = "--delegate-updater-recovery"

IPC_SERVICE = "n3w-t1-ha-ota-ipc.service"
IPC_SOCKET_UNIT = "n3w-t1-ha-ota-ipc.socket"
RECOVERY_SERVICE = "n3w-t1-updater-recovery.service"
ACTIVATE_SERVICE = "n3w-t1-updater-activate.service"
IPC_SOCKET = Path("/run/n3w/t1-ota/ha-ota.sock")
MANAGER_UID = 999

# Env markers exported by the fixed launcher to the exec'd slot process.
# Admission NEVER trusts these alone; every write re-reads disk under state_dir_lock.
ENV_TRIAL_TX_ID = "N3W_T1_UPDATER_TRIAL_TX_ID"
ENV_TRIAL_DEADLINE_MONOTONIC = "N3W_T1_UPDATER_TRIAL_DEADLINE_MONOTONIC"
ENV_SLOT_PATH = "N3W_T1_UPDATER_SLOT_PATH"
ENV_SLOT_SHA256 = "N3W_T1_UPDATER_SLOT_SHA256"

_SLOT_GUARDS = ("--check-broker-start", "--check-broker-cert-lifecycle", "--check-application-start")
_GUARD_PROBES = (*_SLOT_GUARDS, "--manager-recovery-capability", "--manager-target-acceptance-capability", "--help")
_IDLE_IPC_PHASES = ("DISCOVERED", "COMMITTED", "ROLLED_BACK")
_PUBLIC_ERROR_CODE = re.compile(r"[a-z0-9_]{3,96}")
_STATUS_LABEL = re.compile(r"[A-Z][A-Z0-9_]{0,95}")
_SHA256 = re.compile(r"[a-f0-9]{64}")
_VERSION = re.compile(r"(?:0|[1-9][0-9]*)(?:\.(?:0|[1-9][0-9]*)){2}")
_TX_ID = re.compile(r"[a-zA-Z0-9][a-zA-Z0-9._-]{3,127}")
_BOOT_ID = re.compile(rb"[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}")
_JOB_ID = re.compile(r"[0-9]+")
_UNIT_NAME = re.compile(r"[A-Za-z0-9@._:-]+\.[a-z]+")
_NONNEG_INT = re.compile(r"0|[1-9][0-9]*")
_RECORD_LIMIT = 32768
_PYZ_LIMIT = 32 * 1024 * 1024

_VALID_JOB_TYPES = frozenset({
    "start", "stop", "restart", "reload", "try-restart", "reload-or-restart", "verify-active", "nop",
})
_VALID_JOB_STATES = frozenset({"running", "waiting"})

# FIX-04 strict systemd (ActiveState, SubState) whitelists.
_TRANSITIONAL_SUBSTATES: dict[str, frozenset[str]] = {
    "activating": frozenset({
        "condition", "start-pre", "start", "start-post", "auto-restart", "auto-restart-queued",
    }),
    "deactivating": frozenset({
        "stop", "stop-watchdog", "stop-sigterm", "stop-sigkill", "stop-post",
        "final-watchdog", "final-sigterm", "final-sigkill",
    }),
    "reloading": frozenset({"reload", "reload-signal", "reload-notify"}),
}
_IPC_QUIESCENT_STATES = frozenset({("active", "running"), ("inactive", "dead"), ("failed", "failed")})
_ONESHOT_QUIESCENT_STATES = frozenset({("inactive", "dead"), ("failed", "failed")})
_ONESHOT_ACTIVE_BUSY_STATES = frozenset({("active", "running"), ("active", "exited")})

# Process-local state_dir_lock depth and optional audit hook (FIX-04 zero systemctl inside lock).
_STATE_DIR_LOCK_DEPTH = 0
_LOCK_AUDIT_HOOK: Callable[[str, dict[str, Any]], None] | None = None


class BootstrapError(RuntimeError):
    """An unavailable or untrusted activation fact with machine-checkable error code."""

    def __init__(self, code: str, *, details: dict[str, Any] | None = None) -> None:
        super().__init__(code)
        self.code = code
        self.details: dict[str, Any] = details or {}


class StateLockBusy(BlockingIOError):
    """The shared Updater and business state directory is already locked."""


class MaintenanceLockBusy(BootstrapError):
    """The maintenance lock (.maintenance.lock) is currently held."""


@dataclass(frozen=True)
class Slot:
    version: str
    pyz_sha256: str

    @classmethod
    def read(cls, value: object) -> Slot:
        if not isinstance(value, dict) or value.keys() != {"version", "pyz_sha256"}:
            raise BootstrapError("updater_slot_invalid")
        version = value["version"]
        if not isinstance(version, str) or len(version) > 64 or _VERSION.fullmatch(version) is None:
            raise BootstrapError("updater_slot_invalid")
        return cls(version, _digest(value["pyz_sha256"]))


@dataclass(frozen=True)
class ProcessIdentity:
    pid: int
    start_time_ticks: bytes
    slot_path: str
    socket_inode: str
    cgroup_unit: str | None = None


def set_lock_audit_hook(hook: Callable[[str, dict[str, Any]], None] | None) -> None:
    """Register an optional process-local audit callback for lock and systemctl events."""
    global _LOCK_AUDIT_HOOK
    _LOCK_AUDIT_HOOK = hook


def _emit_audit(event: str, **fields: Any) -> None:
    hook = _LOCK_AUDIT_HOOK
    if hook is not None:
        hook(event, {"state_dir_lock_held": _STATE_DIR_LOCK_DEPTH > 0, **fields})


def is_state_dir_lock_held() -> bool:
    return _STATE_DIR_LOCK_DEPTH > 0


@contextmanager
def state_dir_lock_guard():
    """Track state_dir_lock ownership in this process so systemctl calls are hard-blocked."""
    global _STATE_DIR_LOCK_DEPTH
    _STATE_DIR_LOCK_DEPTH += 1
    _emit_audit("state_dir_lock_enter", depth=_STATE_DIR_LOCK_DEPTH)
    try:
        yield
    finally:
        _emit_audit("state_dir_lock_exit", depth=_STATE_DIR_LOCK_DEPTH)
        _STATE_DIR_LOCK_DEPTH -= 1


def _digest(value: object, code: str = "updater_activation_digest_invalid") -> str:
    if not isinstance(value, str) or _SHA256.fullmatch(value) is None:
        raise BootstrapError(code)
    return value


def _validate_tx_id(value: object) -> str:
    if not isinstance(value, str) or _TX_ID.fullmatch(value) is None:
        raise BootstrapError("updater_tx_id_invalid")
    return value


def _validate_ttl(ttl_seconds: object) -> int:
    if type(ttl_seconds) is not int or not (1 <= ttl_seconds <= MAX_TRIAL_TTL_SECONDS):
        raise BootstrapError("updater_ttl_invalid")
    return ttl_seconds


def _unique_fields(fields: list[tuple]) -> dict:
    result = {}
    for name, value in fields:
        if name in result:
            raise BootstrapError("updater_activation_duplicate_field")
        result[name] = value
    return result


def _private_directory(root: Path) -> int:
    flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
    directory = os.open(root, flags)
    try:
        entry = os.fstat(directory)
        if (
            root.resolve(strict=True) != root
            or not os.path.samestat(entry, root.lstat())
            or entry.st_uid != os.geteuid()
            or entry.st_mode & 0o077
        ):
            raise BootstrapError("updater_activation_directory_invalid")
    except BaseException:
        os.close(directory)
        raise
    return directory


@contextmanager
def _locked_state(root: Path, *, timeout_s: float = 0.0, trace: list[str] | None = None):
    """Acquire state_dir_lock (Lock Class 2). Must be held only for short local operations."""
    directory = _private_directory(root)
    try:
        deadline = time.monotonic() + max(0.0, timeout_s)
        while True:
            try:
                fcntl.flock(directory, fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except BlockingIOError as error:
                if timeout_s <= 0.0 or time.monotonic() >= deadline:
                    raise StateLockBusy(*error.args) from error
                time.sleep(0.01)
        if not os.path.samestat(os.fstat(directory), root.lstat()):
            raise BootstrapError("updater_activation_directory_changed")
        if trace is not None:
            trace.append("acquire:state_dir_lock")
        with state_dir_lock_guard():
            yield directory
        if trace is not None:
            trace.append("release:state_dir_lock")
    finally:
        os.close(directory)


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
    if is_state_dir_lock_held():
        raise BootstrapError("updater_lock_order_violation")

    from n3w_t1_maintenance_transaction import ACTIVE_STATES, MaintenanceTransactionError, TransactionStore

    root = maint_dir if maint_dir is not None else host_root / "var/lib/n3w-t1-maintenance"
    require_root_owner = maint_dir is None and host_root == Path("/")
    try:
        directory = _private_directory(root)
    except FileNotFoundError as error:
        if os.path.lexists(root):
            raise BootstrapError("updater_registered_maintenance_invalid") from None
        if allow_missing_on_blank_host:
            yield
            return
        raise BootstrapError("updater_registered_maintenance_missing") from error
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
                raise BootstrapError("updater_registered_maintenance_invalid")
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
                os.close(_private_directory(transactions))
                for path in sorted(transactions.glob("*.json")):
                    try:
                        transaction = TransactionStore(path).load()
                    except MaintenanceTransactionError as error:
                        raise BootstrapError("updater_registered_maintenance_invalid") from error
                    if path.stem != transaction["transaction_id"]:
                        raise BootstrapError("updater_registered_maintenance_invalid")
                    if transaction["state"] in ACTIVE_STATES | {"BLOCKED"}:
                        raise BootstrapError("updater_registered_maintenance_pending")
            try:
                yield
            finally:
                if trace is not None:
                    trace.append("release:maintenance_lock")
        finally:
            os.close(descriptor)
    finally:
        os.close(directory)


# ---------------------------------------------------------------------------
# FIX-04: Centralized audited systemctl runner & strict state validators
# ---------------------------------------------------------------------------

def run_systemctl(
    args: list[str] | tuple[str, ...],
    *,
    timeout_s: float = 5.0,
    use_sudo: bool = False,
    query_runner: Callable[[list[str], float], subprocess.CompletedProcess[str]] | None = None,
) -> subprocess.CompletedProcess[str]:
    """Centralized systemctl runner; HARD-FAILS if called while holding state_dir_lock."""
    if is_state_dir_lock_held():
        _emit_audit("forbidden_systemctl_inside_state_dir_lock", cmd=list(args))
        raise BootstrapError("forbidden_systemctl_inside_state_dir_lock")
    base = ["/usr/bin/systemctl", *args]
    cmd = ["sudo", *base] if (use_sudo and os.geteuid() != 0) else base
    _emit_audit("exec_systemctl", cmd=list(args))
    if query_runner is not None:
        return query_runner(cmd, timeout_s)
    return subprocess.run(
        cmd,
        capture_output=True,
        text=True,
        timeout=timeout_s,
        stdin=subprocess.DEVNULL,
        env={"PATH": "/usr/sbin:/usr/bin:/sbin:/bin", "LC_ALL": "C"},
        check=False,
    )


def parse_list_jobs_strict(stdout: str) -> list[dict[str, str]]:
    """Fail-closed parser for `systemctl list-jobs --no-legend --no-pager`."""
    jobs: list[dict[str, str]] = []
    for raw_line in stdout.splitlines():
        line = raw_line.strip()
        if not line:
            continue
        parts = line.split()
        if len(parts) < 4:
            raise BootstrapError("updater_systemd_query_malformed", details={"line": line})
        job_id, unit, job_type, job_state = parts[0], parts[1], parts[2], parts[3]
        if (
            _JOB_ID.fullmatch(job_id) is None
            or _UNIT_NAME.fullmatch(unit) is None
            or job_type not in _VALID_JOB_TYPES
            or job_state not in _VALID_JOB_STATES
        ):
            raise BootstrapError("updater_systemd_query_malformed", details={"line": line})
        jobs.append({"job_id": job_id, "unit": unit, "type": job_type, "state": job_state})
    return jobs


def parse_systemctl_show_strict(stdout: str, required_keys: tuple[str, ...]) -> dict[str, str]:
    """Fail-closed parser for `systemctl show -p ...`."""
    props: dict[str, str] = {}
    for raw_line in stdout.splitlines():
        line = raw_line.strip()
        if not line:
            continue
        if "=" not in line:
            raise BootstrapError("updater_systemd_query_malformed", details={"line": line})
        key, value = line.split("=", 1)
        if not key or key in props:
            raise BootstrapError("updater_systemd_query_malformed", details={"line": line})
        props[key] = value
    missing = [key for key in required_keys if key not in props or not props[key]]
    if missing:
        raise BootstrapError("updater_systemd_query_malformed", details={"missing_keys": missing})
    return props


def validate_unit_state_strict(unit: str, props: dict[str, str], *, role: str) -> str:
    """FIX-04 strict whitelist validation of systemd (ActiveState, SubState, MainPID).

    Returns "quiescent" or "busy". Raises BootstrapError on malformed, unknown, or
    contradictory property combinations (fail-closed).
    """
    active = props["ActiveState"]
    sub = props["SubState"]
    pair = (active, sub)

    if role == "ipc":
        main_pid_raw = props.get("MainPID", "")
        if _NONNEG_INT.fullmatch(main_pid_raw) is None:
            raise BootstrapError(
                "updater_systemd_query_malformed",
                details={"unit": unit, "field": "MainPID", "value": main_pid_raw},
            )
        main_pid = int(main_pid_raw)
        if pair in _IPC_QUIESCENT_STATES:
            if pair == ("active", "running") and main_pid <= 0:
                raise BootstrapError(
                    "updater_systemd_state_invalid",
                    details={"unit": unit, "active": active, "sub": sub, "main_pid": main_pid},
                )
            if pair in {("inactive", "dead"), ("failed", "failed")} and main_pid != 0:
                raise BootstrapError(
                    "updater_systemd_state_invalid",
                    details={"unit": unit, "active": active, "sub": sub, "main_pid": main_pid},
                )
            return "quiescent"
        if sub in _TRANSITIONAL_SUBSTATES.get(active, frozenset()):
            return "busy"
        raise BootstrapError(
            "updater_systemd_state_invalid",
            details={"unit": unit, "active": active, "sub": sub, "main_pid": main_pid},
        )

    if role == "oneshot":
        if pair in _ONESHOT_QUIESCENT_STATES:
            return "quiescent"
        if pair in _ONESHOT_ACTIVE_BUSY_STATES or sub in _TRANSITIONAL_SUBSTATES.get(active, frozenset()):
            return "busy"
        raise BootstrapError(
            "updater_systemd_state_invalid",
            details={"unit": unit, "active": active, "sub": sub},
        )

    raise BootstrapError("updater_systemd_state_invalid", details={"unit": unit, "role": role})


def query_systemd_switch_state(
    *,
    ipc_unit: str = IPC_SERVICE,
    recovery_unit: str = RECOVERY_SERVICE,
    activate_unit: str = ACTIVATE_SERVICE,
    allow_self_activate_unit: bool = False,
    timeout_s: float = 5.0,
    query_runner: Callable[[list[str], float], subprocess.CompletedProcess[str]] | None = None,
) -> dict[str, Any]:
    """Fail-closed systemd job-queue & unit-state check (MUST run outside state_dir_lock)."""
    try:
        jobs_proc = run_systemctl(
            ["list-jobs", "--no-legend", "--no-pager"],
            timeout_s=timeout_s,
            query_runner=query_runner,
        )
    except subprocess.TimeoutExpired as error:
        raise BootstrapError("updater_systemd_query_timeout", details={"query": "list-jobs"}) from error
    except OSError as error:
        raise BootstrapError("updater_systemd_query_failed", details={"query": "list-jobs"}) from error
    if jobs_proc.returncode != 0:
        raise BootstrapError(
            "updater_systemd_query_failed",
            details={"query": "list-jobs", "rc": jobs_proc.returncode},
        )
    all_jobs = parse_list_jobs_strict(jobs_proc.stdout)
    watched_units = {ipc_unit, recovery_unit}
    if not allow_self_activate_unit:
        watched_units.add(activate_unit)
    blocking_jobs = [job for job in all_jobs if job["unit"] in watched_units]

    try:
        ipc_proc = run_systemctl(
            ["show", "-p", "ActiveState", "-p", "SubState", "-p", "MainPID", ipc_unit],
            timeout_s=timeout_s,
            query_runner=query_runner,
        )
    except subprocess.TimeoutExpired as error:
        raise BootstrapError("updater_systemd_query_timeout", details={"query": "show-ipc"}) from error
    except OSError as error:
        raise BootstrapError("updater_systemd_query_failed", details={"query": "show-ipc"}) from error
    if ipc_proc.returncode != 0:
        raise BootstrapError(
            "updater_systemd_query_failed",
            details={"query": "show-ipc", "rc": ipc_proc.returncode},
        )
    ipc_props = parse_systemctl_show_strict(ipc_proc.stdout, ("ActiveState", "SubState", "MainPID"))
    ipc_status = validate_unit_state_strict(ipc_unit, ipc_props, role="ipc")

    extra_units = [recovery_unit] + ([] if allow_self_activate_unit else [activate_unit])
    unit_states: dict[str, dict[str, str]] = {ipc_unit: ipc_props}
    extra_busy = False
    for unit in extra_units:
        try:
            u_proc = run_systemctl(
                ["show", "-p", "ActiveState", "-p", "SubState", unit],
                timeout_s=timeout_s,
                query_runner=query_runner,
            )
        except subprocess.TimeoutExpired as error:
            raise BootstrapError("updater_systemd_query_timeout", details={"query": f"show-{unit}"}) from error
        except OSError as error:
            raise BootstrapError("updater_systemd_query_failed", details={"query": f"show-{unit}"}) from error
        if u_proc.returncode != 0:
            raise BootstrapError(
                "updater_systemd_query_failed",
                details={"query": f"show-{unit}", "rc": u_proc.returncode},
            )
        props = parse_systemctl_show_strict(u_proc.stdout, ("ActiveState", "SubState"))
        unit_states[unit] = props
        if validate_unit_state_strict(unit, props, role="oneshot") == "busy":
            extra_busy = True

    if blocking_jobs or ipc_status == "busy" or extra_busy:
        raise BootstrapError(
            "updater_service_switch_in_progress",
            details={"blocking_jobs": blocking_jobs, "unit_states": unit_states},
        )
    return {"blocking_jobs": blocking_jobs, "unit_states": unit_states}


# ---------------------------------------------------------------------------
# Record parsing, 3 derived logical states, and atomic staged persistence
# ---------------------------------------------------------------------------

def _read_record(directory: int, name: str) -> dict | None:
    flags = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK
    try:
        descriptor = os.open(name, flags, dir_fd=directory)
    except FileNotFoundError:
        return None
    with os.fdopen(descriptor, "rb") as stream:
        entry = os.fstat(stream.fileno())
        if (
            not stat.S_ISREG(entry.st_mode)
            or stat.S_IMODE(entry.st_mode) != 0o600
            or entry.st_uid != os.geteuid()
            or entry.st_nlink != 1
            or not 0 < entry.st_size <= _RECORD_LIMIT
        ):
            raise BootstrapError("updater_activation_file_invalid")
        raw = stream.read(_RECORD_LIMIT + 1)
    if not 0 < len(raw) <= _RECORD_LIMIT:
        raise BootstrapError("updater_activation_file_invalid")
    try:
        record = json.loads(raw, object_pairs_hook=_unique_fields)
    except (ValueError, RecursionError) as error:
        raise BootstrapError("updater_activation_record_invalid") from error
    if not isinstance(record, dict):
        raise BootstrapError("updater_activation_record_invalid")
    return record


def is_legacy_activation(record: dict) -> bool:
    return record.get("schema") == ACTIVATION_SCHEMA_V1


def new_idle_activation_record(accepted: Slot, *, consumed_authorizations: list[str] | None = None) -> dict:
    """Create a fresh Option C v2 idle record (logical state NORMAL, trial=None)."""
    return {
        "schema": ACTIVATION_SCHEMA_V2,
        "accepted": asdict(accepted),
        "consumed_authorizations": list(consumed_authorizations or []),
        "trial": None,
    }


def _validate_activation_v1(record: dict) -> dict:
    if (
        record.keys() != {"schema", "phase", "accepted", "transaction"}
        or record["schema"] != ACTIVATION_SCHEMA_V1
        or not isinstance(record["phase"], str)
        or record["phase"] not in LEGACY_ACTIVE_PHASES | LEGACY_TERMINAL_PHASES
    ):
        raise BootstrapError("updater_activation_record_invalid")
    accepted = Slot.read(record["accepted"])
    tx = record["transaction"]
    if tx is None and record["phase"] == "COMMITTED":
        return record
    if not isinstance(tx, dict) or tx.keys() != {
        "candidate", "authorization_sha256", "manifest_sha256", "boot_sha256", "deadline_monotonic",
    }:
        raise BootstrapError("updater_activation_transaction_invalid")
    candidate = Slot.read(tx["candidate"])
    if (
        type(tx["deadline_monotonic"]) is not int
        or tx["deadline_monotonic"] <= 0
        or (record["phase"] == "COMMITTED") != (candidate == accepted)
        or (record["phase"] != "COMMITTED" and _version(candidate.version) <= _version(accepted.version))
    ):
        raise BootstrapError("updater_activation_transaction_invalid")
    for name in ("authorization_sha256", "manifest_sha256", "boot_sha256"):
        _digest(tx[name])
    return record


def _validate_activation_v2(record: dict) -> dict:
    if (
        record.keys() != {"schema", "accepted", "consumed_authorizations", "trial"}
        or record["schema"] != ACTIVATION_SCHEMA_V2
    ):
        raise BootstrapError("updater_activation_record_invalid")
    accepted = Slot.read(record["accepted"])
    consumed = record["consumed_authorizations"]
    if (
        not isinstance(consumed, list)
        or len(consumed) > MAX_CONSUMED_AUTHORIZATIONS
        or len(consumed) != len(set(consumed))
    ):
        raise BootstrapError("updater_activation_record_invalid")
    for item in consumed:
        _digest(item, "updater_authorization_digest_invalid")
    trial = record["trial"]
    if trial is None:
        return record
    base_keys = {
        "transaction_id", "candidate", "authorization_sha256", "manifest_sha256",
        "boot_sha256", "deadline_monotonic", "remaining_attempts",
    }
    if not isinstance(trial, dict) or trial.keys() not in (base_keys, base_keys | {"authorization_file_sha256"}):
        raise BootstrapError("updater_activation_transaction_invalid")
    _validate_tx_id(trial["transaction_id"])
    candidate = Slot.read(trial["candidate"])
    if _version(candidate.version) <= _version(accepted.version):
        raise BootstrapError("updater_activation_transaction_invalid")
    auth_digest = _digest(trial["authorization_sha256"], "updater_authorization_digest_invalid")
    if auth_digest not in consumed:
        raise BootstrapError("updater_activation_transaction_invalid")
    if "authorization_file_sha256" in trial:
        _digest(trial["authorization_file_sha256"], "updater_authorization_digest_invalid")
    _digest(trial["manifest_sha256"], "updater_manifest_digest_invalid")
    _digest(trial["boot_sha256"])
    if (
        type(trial["deadline_monotonic"]) is not int
        or trial["deadline_monotonic"] <= 0
        or type(trial["remaining_attempts"]) is not int
        or trial["remaining_attempts"] not in (0, 1)
    ):
        raise BootstrapError("updater_activation_transaction_invalid")
    return record


def _read_trial_authorization_locked(
    directory: int,
    *,
    allow_auto_generated: bool = False,
) -> tuple[bytes, dict, str]:
    """Read and strictly validate persisted updater-trial-authorization.json under state_dir_lock.

    Formal pre-staged authorization paths (allow_auto_generated=False) strictly accept ONLY the
    4-field schema and reject any record carrying an auto_generated marker.
    """
    flags = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK
    try:
        descriptor = os.open(TRIAL_AUTHORIZATION_RECORD, flags, dir_fd=directory)
    except FileNotFoundError as error:
        raise BootstrapError("updater_trial_authorization_missing") from error
    except OSError as error:
        raise BootstrapError("updater_trial_authorization_invalid") from error
    with os.fdopen(descriptor, "rb") as stream:
        entry = os.fstat(stream.fileno())
        if (
            not stat.S_ISREG(entry.st_mode)
            or stat.S_IMODE(entry.st_mode) != 0o600
            or entry.st_uid != os.geteuid()
            or entry.st_nlink != 1
            or not 0 < entry.st_size <= _RECORD_LIMIT
        ):
            raise BootstrapError("updater_trial_authorization_invalid")
        raw = stream.read(_RECORD_LIMIT + 1)
    if not 0 < len(raw) <= _RECORD_LIMIT:
        raise BootstrapError("updater_trial_authorization_invalid")
    try:
        doc = json.loads(raw, object_pairs_hook=_unique_fields)
    except (ValueError, RecursionError) as error:
        raise BootstrapError("updater_trial_authorization_invalid") from error
    base_keys = {"schema", "manifest_sha256", "predecessor_pyz_sha256", "expires_at_unix"}
    allowed_keys = (base_keys, base_keys | {"auto_generated"}) if allow_auto_generated else (base_keys,)
    if (
        not isinstance(doc, dict)
        or doc.keys() not in allowed_keys
        or doc["schema"] != TRIAL_AUTHORIZATION_SCHEMA
        or type(doc["expires_at_unix"]) is not int
        or doc["expires_at_unix"] <= 0
        or ("auto_generated" in doc and doc["auto_generated"] is not True)
    ):
        raise BootstrapError("updater_trial_authorization_invalid")
    _digest(doc["manifest_sha256"], "updater_trial_authorization_invalid")
    _digest(doc["predecessor_pyz_sha256"], "updater_trial_authorization_invalid")
    return raw, doc, hashlib.sha256(raw).hexdigest()


def _ensure_trial_authorization_binding_locked(
    root: Path,
    directory: int,
    *,
    accepted: Slot,
    manifest_sha256: str,
    authorization_sha256: str,
    expires_at_unix: int | None,
    anchor_wall: float,
    effective_ttl: int,
    require_existing_authorization: bool = True,
) -> tuple[str, int, bool]:
    """Ensure immutable persisted trial authorization binding exists and is fsynced before ticket write.

    Returns (grant_file_sha256, effective_expiry, created_auto_generated).
    - Formal pre-staged callers (require_existing_authorization=True) fail closed if the 4-field
      external grant is missing or contains auto_generated; never auto-creates or deletes it.
    - Programmatic callers (require_existing_authorization=False) may auto-generate a marked
      grant (`auto_generated: True`) when missing, or safely replace an unreferenced orphan
      `auto_generated: True` file left behind by an interrupted prior issuance (when trial is None).
      An unmarked external pre-staged file is NEVER overwritten or deleted.
    """
    def _write_auto_generated() -> tuple[str, int, bool]:
        bound_expiry = expires_at_unix if expires_at_unix is not None else int(anchor_wall) + effective_ttl + 3600
        grant_doc = {
            "schema": TRIAL_AUTHORIZATION_SCHEMA,
            "manifest_sha256": manifest_sha256,
            "predecessor_pyz_sha256": accepted.pyz_sha256,
            "expires_at_unix": bound_expiry,
            "auto_generated": True,
        }
        _write_record_staged(root, directory, TRIAL_AUTHORIZATION_RECORD, grant_doc)
        _, _, new_sha = _read_trial_authorization_locked(directory, allow_auto_generated=True)
        return new_sha, bound_expiry, True

    try:
        raw, doc, file_sha = _read_trial_authorization_locked(
            directory, allow_auto_generated=not require_existing_authorization,
        )
    except BootstrapError as err:
        if err.code != "updater_trial_authorization_missing" or require_existing_authorization:
            raise
        return _write_auto_generated()

    # Caller already verified record["trial"] is None. In programmatic mode, an existing
    # auto_generated=True file on disk is provably an unreferenced orphan from a prior
    # aborted/SIGKILL'd issuance -> safely replace it while preserving watermark!
    if doc.get("auto_generated") is True:
        if require_existing_authorization:
            raise BootstrapError("updater_trial_authorization_invalid")
        return _write_auto_generated()

    # External pre-staged 4-field authorization file: enforce exact match, NEVER overwrite or delete!
    if (
        file_sha != authorization_sha256
        or doc["manifest_sha256"] != manifest_sha256
        or doc["predecessor_pyz_sha256"] != accepted.pyz_sha256
    ):
        raise BootstrapError("updater_trial_authorization_mismatch")
    if anchor_wall >= doc["expires_at_unix"]:
        raise BootstrapError("updater_trial_authorization_expired")
    # Ensure the pre-existing authorization file & directory entry are durable.
    try:
        fd = os.open(TRIAL_AUTHORIZATION_RECORD, os.O_RDONLY | os.O_NOFOLLOW, dir_fd=directory)
        try:
            os.fsync(fd)
        finally:
            os.close(fd)
        os.fsync(directory)
    except OSError as error:
        raise BootstrapError(
            "updater_persist_failed_file_fsync",
            details={"file": TRIAL_AUTHORIZATION_RECORD, "stage": "auth_fsync", "errno": error.errno},
        ) from error
    effective_expiry = doc["expires_at_unix"] if expires_at_unix is None else min(expires_at_unix, doc["expires_at_unix"])
    return file_sha, effective_expiry, False


def _verify_trial_authorization_binding_locked(
    directory: int,
    record: dict,
    accepted: Slot,
    *,
    now_wall: float | None = None,
) -> dict:
    """PROD-FIX-03: End-to-end re-verification of persisted authorization & manifest binding before consume."""
    trial = record["trial"]
    assert trial is not None
    if trial["authorization_sha256"] not in record["consumed_authorizations"]:
        raise BootstrapError("updater_activation_transaction_invalid")
    _, doc, file_sha = _read_trial_authorization_locked(directory, allow_auto_generated=True)
    expected_file_sha = trial.get("authorization_file_sha256", trial["authorization_sha256"])
    if (
        file_sha != expected_file_sha
        or doc["manifest_sha256"] != trial["manifest_sha256"]
        or doc["predecessor_pyz_sha256"] != accepted.pyz_sha256
    ):
        raise BootstrapError("updater_trial_authorization_mismatch")
    wall = time.time() if now_wall is None else now_wall
    if wall >= doc["expires_at_unix"]:
        raise BootstrapError("updater_trial_authorization_expired")
    return doc


def _cleanup_trial_authorization_locked(directory: int) -> None:
    """Remove bound trial authorization file ONLY after terminal commit/rollback or unreferenced auto-grant abort."""
    try:
        os.unlink(TRIAL_AUTHORIZATION_RECORD, dir_fd=directory)
    except FileNotFoundError:
        return
    try:
        os.fsync(directory)
    except OSError:
        pass


def derive_logical_state(record: dict) -> str:
    """Derive one of exactly 3 logical states from persisted fields (never stored)."""
    if is_legacy_activation(record):
        _validate_activation_v1(record)
        return STATE_NORMAL if record["phase"] in LEGACY_TERMINAL_PHASES else STATE_TRIAL_AWAITING_DECISION
    _validate_activation_v2(record)
    trial = record["trial"]
    if trial is None:
        return STATE_NORMAL
    if trial["remaining_attempts"] == 1:
        return STATE_PENDING_TRIAL
    return STATE_TRIAL_AWAITING_DECISION


def record_has_active_trial(record: dict) -> bool:
    if is_legacy_activation(record):
        return record["phase"] in LEGACY_ACTIVE_PHASES
    return record["trial"] is not None


def _read_activation(directory: int) -> dict | None:
    record = _read_record(directory, ACTIVATION_RECORD)
    if record is None:
        return None
    schema = record.get("schema")
    if schema == ACTIVATION_SCHEMA_V2:
        return _validate_activation_v2(record)
    if schema == ACTIVATION_SCHEMA_V1:
        return _validate_activation_v1(record)
    raise BootstrapError("updater_activation_record_invalid")


def readonly_inspect_state(state_root: Path) -> dict[str, Any]:
    """Read-only inspection of activation state without mutating disk or acquiring write locks."""
    directory = _private_directory(state_root)
    try:
        record = _required_activation(directory)
        return {
            "schema": record["schema"],
            "logical_state": derive_logical_state(record),
            "accepted": record["accepted"],
            "trial": None if is_legacy_activation(record) else record["trial"],
            "legacy_phase": record["phase"] if is_legacy_activation(record) else None,
            "consumed_authorizations": [] if is_legacy_activation(record) else record["consumed_authorizations"],
        }
    finally:
        os.close(directory)


def _check_accepted_slot(releases: Path, slot: Slot) -> tuple[bool, str | None]:
    """Return (available, error_code) without mutating activation records."""
    try:
        _verified_pyz(releases, slot)
    except FileNotFoundError:
        return False, "updater_accepted_slot_missing"
    except OSError:
        return False, "updater_accepted_slot_unreadable"
    except BootstrapError as error:
        return False, str(error)
    return True, None


def require_updater_idle(
    root: Path,
    *,
    releases: Path | None = None,
    self_slot_path: Path | None = None,
    self_slot_sha256: str | None = None,
) -> None:
    """Called under state_dir_lock before allowing any business write.

    Enforces real-time dynamic admission (V3.1 §2.3 #4):
    - Rejects any active trial (or legacy active phase).
    - Syncs directory durability barrier on idle state.
    - Verifies accepted slot availability (KF-200).
    - When invoked from an IPC slot process, verifies self identity matches accepted slot.
    """
    directory = _private_directory(root)
    try:
        record = _read_activation(directory)
        if record is None:
            return
        if record_has_active_trial(record):
            raise BootstrapError("updater_maintenance_active")
        _validated_installation(directory, record)
        try:
            os.fsync(directory)
        except OSError as error:
            raise BootstrapError("updater_activation_unavailable") from error
        accepted = Slot.read(record["accepted"])
        target_releases = releases if releases is not None else (RELEASES_ROOT if root == STATE_ROOT else None)
        accepted_path: Path | None = None
        if target_releases is not None:
            available, reason = _check_accepted_slot(target_releases, accepted)
            if not available:
                raise BootstrapError(reason or "updater_accepted_slot_unavailable")
            accepted_path = target_releases / accepted.version / "ha-recovery.pyz"

        slot_path_env = os.environ.get(ENV_SLOT_PATH)
        slot_sha_env = os.environ.get(ENV_SLOT_SHA256)
        effective_path = self_slot_path or (Path(slot_path_env) if slot_path_env else None)
        effective_sha = self_slot_sha256 or slot_sha_env
        if effective_sha is not None and effective_sha != accepted.pyz_sha256:
            raise BootstrapError("updater_ipc_process_not_accepted")
        if effective_path is not None and accepted_path is not None:
            try:
                if effective_path.resolve(strict=True) != accepted_path.resolve(strict=True):
                    raise BootstrapError("updater_ipc_process_not_accepted")
            except OSError as error:
                raise BootstrapError("updater_ipc_process_not_accepted") from error
    finally:
        os.close(directory)


def _verified_pyz(releases: Path, slot: Slot) -> Path:
    path = releases / slot.version / "ha-recovery.pyz"
    if path.resolve(strict=True) != path:
        raise BootstrapError("updater_slot_path_invalid")
    for directory in (releases, path.parent):
        entry = directory.lstat()
        if (not stat.S_ISDIR(entry.st_mode) or entry.st_uid != os.geteuid()
                or entry.st_mode & 0o022 or entry.st_mode & 0o055 != 0o055):
            raise BootstrapError("updater_slot_path_invalid")
    descriptor = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(descriptor, "rb") as stream:
        entry = os.fstat(stream.fileno())
        if (
            not stat.S_ISREG(entry.st_mode)
            or entry.st_uid != os.geteuid()
            or entry.st_mode & 0o022
            or not 0 < entry.st_size <= _PYZ_LIMIT
        ):
            raise BootstrapError("updater_slot_file_invalid")
        raw = stream.read(_PYZ_LIMIT + 1)
    if len(raw) != entry.st_size or hashlib.sha256(raw).hexdigest() != slot.pyz_sha256:
        raise BootstrapError("updater_slot_digest_mismatch")
    return path


def _boot_sha256() -> str:
    value = Path("/proc/sys/kernel/random/boot_id").read_bytes().strip()
    if _BOOT_ID.fullmatch(value) is None:
        raise BootstrapError("updater_boot_identity_unavailable")
    return hashlib.sha256(value).hexdigest()


def _write_record_staged(
    root: Path,
    directory: int,
    name: str,
    record: dict,
    *,
    pre_replace_check: Callable[[], None] | None = None,
) -> None:
    """Atomic temp write -> file fsync -> [optional pre_replace_check] -> os.replace -> dir fsync."""
    if not os.path.samestat(os.fstat(directory), root.lstat()):
        raise BootstrapError("updater_activation_directory_changed")
    descriptor, temporary = tempfile.mkstemp(prefix=".updater-activation-", dir=root)
    temp_path = Path(temporary)
    replaced = False
    try:
        try:
            os.fchmod(descriptor, 0o600)
            with os.fdopen(descriptor, "w", encoding="utf-8") as stream:
                descriptor = -1
                json.dump(record, stream, sort_keys=True)
                stream.write("\n")
                stream.flush()
                os.fsync(stream.fileno())
        except OSError as error:
            raise BootstrapError(
                "updater_persist_failed_file_fsync",
                details={"file": name, "stage": "file_fsync", "errno": error.errno},
            ) from error
        if pre_replace_check is not None:
            pre_replace_check()
        try:
            os.replace(temp_path.name, name, src_dir_fd=directory, dst_dir_fd=directory)
            replaced = True
        except OSError as error:
            raise BootstrapError(
                "updater_persist_failed_replace",
                details={"file": name, "stage": "replace", "errno": error.errno},
            ) from error
        try:
            os.fsync(directory)
        except OSError as error:
            raise BootstrapError(
                "updater_persist_failed_dir_fsync",
                details={"file": name, "stage": "dir_fsync", "errno": error.errno},
            ) from error
    finally:
        if descriptor >= 0:
            try:
                os.close(descriptor)
            except OSError:
                pass
        if not replaced:
            temp_path.unlink(missing_ok=True)


_WRITE_RECORD_STAGED_IMPL = _write_record_staged


def _write_record(root: Path, directory: int, name: str, record: dict) -> None:
    """Backward-compatible wrapper delegating to _write_record_staged."""
    _write_record_staged(root, directory, name, record)


def _version(value: object) -> tuple[int, ...]:
    if not isinstance(value, str) or len(value) > 64 or _VERSION.fullmatch(value) is None:
        raise BootstrapError("updater_slot_invalid")
    return tuple(int(part) for part in value.split("."))


def _read_installed(directory: int, accepted: Slot, *, alternate: Slot | None = None) -> dict:
    installed = _read_record(directory, INSTALLED_RECORD)
    if (
        installed is None
        or installed.keys() != {"schema", "updater_version", "updater_pyz_sha256", "highest_accepted_version"}
        or installed["schema"] != INSTALLED_SCHEMA
    ):
        raise BootstrapError("updater_installed_slot_mismatch")
    slot = Slot.read({"version": installed["updater_version"], "pyz_sha256": installed["updater_pyz_sha256"]})
    if slot not in (accepted, alternate) or _version(installed["highest_accepted_version"]) < _version(slot.version):
        raise BootstrapError("updater_installed_slot_mismatch")
    return installed


def _validated_installation(directory: int, record: dict, *, repairing: bool = False) -> dict:
    accepted = Slot.read(record["accepted"])
    if is_legacy_activation(record):
        phase, tx = record["phase"], record["transaction"]
        target = Slot.read(tx["candidate"]) if tx is not None else None
        installed = _read_installed(
            directory, accepted,
            alternate=target if phase in {"COMMITTING", "RESTORING"} else None,
        )
        if target is not None:
            water = _version(installed["highest_accepted_version"])
            if water > _version(target.version) or (
                phase != "ARMING" and not repairing and installed["highest_accepted_version"] != target.version
            ):
                raise BootstrapError("updater_trial_watermark_not_durable")
            if phase in LEGACY_TERMINAL_PHASES:
                try:
                    os.fsync(directory)
                except OSError as error:
                    raise BootstrapError(
                        "updater_persist_failed_dir_fsync",
                        details={"stage": "dir_fsync", "errno": error.errno},
                    ) from error
        return installed

    trial = record["trial"]
    target = Slot.read(trial["candidate"]) if trial is not None else None
    installed = _read_installed(
        directory, accepted,
        alternate=target if trial is not None else None,
    )
    if target is not None:
        water = _version(installed["highest_accepted_version"])
        if water > _version(target.version) or (
            not repairing and installed["highest_accepted_version"] != target.version
        ):
            raise BootstrapError("updater_trial_watermark_not_durable")
    return installed


def _raise_watermark(root: Path, directory: int, installed: dict, target: Slot) -> dict:
    if _version(installed["highest_accepted_version"]) < _version(target.version):
        updated = {**installed, "highest_accepted_version": target.version}
        _write_record(root, directory, INSTALLED_RECORD, updated)
        return updated
    return installed


def read_accepted_slot(state_root: Path, releases: Path) -> tuple[Slot, Path]:
    """Inspect the selected predecessor while the maintenance caller holds the host lock."""
    directory = _private_directory(state_root)
    try:
        record = _read_activation(directory)
        if record is None or record_has_active_trial(record):
            raise BootstrapError("updater_accepted_slot_unavailable")
        accepted = Slot.read(record["accepted"])
        _validated_installation(directory, record)
        return accepted, _verified_pyz(releases, accepted)
    finally:
        os.close(directory)


# ---------------------------------------------------------------------------
# FIX-01 / FIX-02 / FIX-03: Single locked ticket-issuing core (NO duplication)
# ---------------------------------------------------------------------------

def _issue_trial_locked(
    root: Path,
    directory: int,
    releases: Path,
    *,
    accepted: Slot,
    target: Slot,
    transaction_id: str,
    authorization_sha256: str,
    manifest_sha256: str,
    ttl_seconds: int = DEFAULT_TRIAL_TTL_SECONDS,
    expires_at_unix: int | None = None,
    boot_sha256: str | None = None,
    now_monotonic: int | None = None,
    now_wall: float | None = None,
    check_business_idle: Callable[[], None] | None = None,
    trace: list[str] | None = None,
    require_existing_authorization: bool = True,
) -> dict:
    """Single authoritative locked ticket-issuing core shared by ALL issuing entrypoints.

    Preconditions:
    - Caller holds maintenance_lock (if applicable) and state_dir_lock (directory fd).
    - Any systemd pre-checks have ALREADY completed OUTSIDE state_dir_lock.

    Enforces FIX-01 (single core + dir_fsync EIO compensating revocation),
    FIX-02 (A2 dual persistence fault error preservation & restart_forbidden=True),
    FIX-03 (strict tx_id, TTL, expiry, identity, digest, version, watermark, auth replay),
    and R2-03 (require_existing_authorization=True default fail-closed for prepared paths).
    """
    _validate_tx_id(transaction_id)
    validated_ttl = _validate_ttl(ttl_seconds)
    auth_digest = _digest(authorization_sha256, "updater_authorization_digest_invalid")
    manifest_digest = _digest(manifest_sha256, "updater_manifest_digest_invalid")
    Slot.read(asdict(accepted))
    Slot.read(asdict(target))

    # PROD-FIX-04: Anchor wall & monotonic clocks immediately on authorization validation
    # so subsequent file checks or watermark fsync NEVER shift the deadline forward.
    anchor_wall = time.time() if now_wall is None else float(now_wall)
    anchor_mono = time.monotonic() if now_monotonic is None else float(now_monotonic)

    effective_ttl = validated_ttl
    if expires_at_unix is not None:
        if type(expires_at_unix) is not int:
            raise BootstrapError("updater_trial_authorization_expired")
        remaining_auth = int(expires_at_unix - anchor_wall)
        if remaining_auth < 1:
            raise BootstrapError("updater_trial_authorization_expired")
        effective_ttl = min(validated_ttl, remaining_auth)

    deadline_monotonic = int(anchor_mono) + effective_ttl
    if deadline_monotonic <= 0:
        raise BootstrapError("updater_trial_authorization_expired")

    record = _read_activation(directory)
    if record is None:
        raise BootstrapError("updater_accepted_slot_unavailable")
    if is_legacy_activation(record):
        if record["phase"] in LEGACY_ACTIVE_PHASES:
            raise BootstrapError("updater_legacy_transaction_pending")
        consumed: list[str] = []
    else:
        if record["trial"] is not None:
            raise BootstrapError("updater_trial_already_active")
        consumed = list(record["consumed_authorizations"])

    if Slot.read(record["accepted"]) != accepted:
        raise BootstrapError("updater_accepted_slot_unavailable")

    installed = _validated_installation(directory, record)
    if _version(target.version) <= _version(installed["highest_accepted_version"]):
        raise BootstrapError("updater_release_replay_or_downgrade")
    if auth_digest in consumed:
        raise BootstrapError("updater_authorization_replayed")
    if len(consumed) >= MAX_CONSUMED_AUTHORIZATIONS:
        raise BootstrapError("updater_consumed_authorizations_limit_reached")

    if check_business_idle is not None:
        check_business_idle()

    _verified_pyz(releases, accepted)
    _verified_pyz(releases, target)

    # PROD-FIX-03 / R2-03: Ensure authoritative trial authorization binding is durably persisted
    # BEFORE watermark raise & ticket write. Formal paths enforce require_existing_authorization=True.
    grant_file_sha256, effective_expiry, created_auto_grant = _ensure_trial_authorization_binding_locked(
        root,
        directory,
        accepted=accepted,
        manifest_sha256=manifest_digest,
        authorization_sha256=auth_digest,
        expires_at_unix=expires_at_unix,
        anchor_wall=anchor_wall,
        effective_ttl=effective_ttl,
        require_existing_authorization=require_existing_authorization,
    )

    try:
        if expires_at_unix is not None or effective_expiry is not None:
            grant_remaining = int(effective_expiry - anchor_wall)
            if grant_remaining < 1:
                raise BootstrapError("updater_trial_authorization_expired")
            deadline_monotonic = min(deadline_monotonic, int(anchor_mono) + min(validated_ttl, grant_remaining))

        # Reject an already inadequate grant before consuming the high-water mark.
        current_mono = time.monotonic() if now_monotonic is None else float(now_monotonic)
        current_wall = time.time() if now_wall is None else float(now_wall)
        if min(deadline_monotonic - current_mono, effective_expiry - current_wall) < MIN_REMAINING_TRIAL_SECONDS:
            raise BootstrapError("updater_trial_authorization_expired")

        # Watermark MUST be persisted before exposing a ticket.
        _raise_watermark(root, directory, installed, target)

        # PROD-FIX-04: Re-check anchored absolute deadline & wall expiry AFTER watermark & checks,
        # immediately before publishing ACTIVATION_RECORD. Never shift deadline forward!
        post_mono = time.monotonic() if now_monotonic is None else float(now_monotonic)
        post_wall = time.time() if now_wall is None else float(now_wall)
        if post_mono >= deadline_monotonic:
            raise BootstrapError("updater_trial_authorization_expired")
        if expires_at_unix is not None and post_wall >= expires_at_unix:
            raise BootstrapError("updater_trial_authorization_expired")
        if post_wall >= effective_expiry:
            raise BootstrapError("updater_trial_authorization_expired")

        boot = _boot_sha256() if boot_sha256 is None else _digest(boot_sha256)
        new_record = {
            "schema": ACTIVATION_SCHEMA_V2,
            "accepted": asdict(accepted),
            "consumed_authorizations": [*consumed, auth_digest],
            "trial": {
                "transaction_id": transaction_id,
                "candidate": asdict(target),
                "authorization_sha256": auth_digest,
                "authorization_file_sha256": grant_file_sha256,
                "manifest_sha256": manifest_digest,
                "boot_sha256": boot,
                "deadline_monotonic": deadline_monotonic,
                "remaining_attempts": 1,
            },
        }
        _validate_activation_v2(new_record)

        try:
            _write_record_staged(root, directory, ACTIVATION_RECORD, new_record)
        except BootstrapError as err:
            if err.code == "updater_persist_failed_dir_fsync":
                # FIX-01 & A2: atomic replace succeeded, parent dir_fsync failed -> attempt
                # in-lock compensating revocation while keeping raised watermark, consumed auth & grant.
                revoked_now = int(time.monotonic()) if now_monotonic is None else int(now_monotonic)
                revoked_record = {
                    **new_record,
                    "trial": {
                        **new_record["trial"],
                        "remaining_attempts": 0,
                        "deadline_monotonic": max(1, revoked_now - 1),
                    },
                }
                _validate_activation_v2(revoked_record)
                try:
                    _write_record_staged(root, directory, ACTIVATION_RECORD, revoked_record)
                except BootstrapError as comp_err:
                    # Approved A2 dual persistence fault: preserve both error layers,
                    # explicitly report uncertain persistence, forbid active restart!
                    raise BootstrapError(
                        "updater_persist_uncertain_dir_fsync_and_revoke_failed",
                        details={
                            "primary_error": err.code,
                            "primary_details": err.details,
                            "compensating_error": comp_err.code,
                            "compensating_details": comp_err.details,
                            "persistence_uncertain": True,
                            "restart_forbidden": True,
                            "transaction_id": transaction_id,
                        },
                    ) from comp_err
                raise BootstrapError(
                    "updater_persist_failed_dir_fsync",
                    details={
                        **err.details,
                        "compensated": True,
                        "remaining_attempts": 0,
                        "transaction_id": transaction_id,
                    },
                ) from err
            raise
    except BaseException:
        # R2-03 orphan cleanup: if this call auto-generated the grant AND ACTIVATION_RECORD was NOT
        # replaced with an active trial (preserving A2 redline whenever trial is not None!), clean
        # up the unreferenced auto-generated file in-lock while keeping any raised watermark.
        if created_auto_grant:
            try:
                after_err = _read_activation(directory)
                if after_err is None or not record_has_active_trial(after_err):
                    _cleanup_trial_authorization_locked(directory)
            except BaseException:
                pass
        raise

    if trace is not None:
        trace.append("write_ticket:ok")
    return new_record


def arm_prepared_trial(
    root: Path,
    releases: Path,
    accepted: Slot,
    target: Slot,
    *,
    authorization_sha256: str,
    manifest_sha256: str,
    expires_at_unix: int,
    transaction_id: str | None = None,
    ttl_seconds: int = DEFAULT_TRIAL_TTL_SECONDS,
    boot_sha256: str | None = None,
    now_monotonic: int | None = None,
    now_wall: float | None = None,
) -> dict:
    """Persist watermark & one-time trial ticket while caller holds maintenance -> state_dir_lock.

    Delegates directly to the single locked core (_issue_trial_locked) with
    require_existing_authorization=True (R2-03: formal prepared path NEVER auto-creates grants).
    """
    tx_id = transaction_id or f"tx-{authorization_sha256[:16]}"
    directory = _private_directory(root)
    try:
        with state_dir_lock_guard():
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
                now_wall=now_wall,
                require_existing_authorization=True,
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
    ipc_unit: str = IPC_SERVICE,
    recovery_unit: str = RECOVERY_SERVICE,
    activate_unit: str = ACTIVATE_SERVICE,
    allow_self_activate_unit: bool = False,
    query_runner: Callable[[list[str], float], subprocess.CompletedProcess[str]] | None = None,
    check_business_idle: Callable[[], None] | None = None,
    boot_sha256: str | None = None,
    now_monotonic: int | None = None,
    now_wall: float | None = None,
    lock_timeout_s: float = 2.0,
    hold_between_check_and_write_s: float = 0.0,
    lock_trace: list[str] | None = None,
    require_existing_authorization: bool = False,
) -> dict:
    """Unified product ticket-issuing entrypoint (FIX-01 / FIX-03 / FIX-04 / R2-03).

    Acquires maintenance_lock ONCE continuously across optional systemd switch-state query
    and state_dir_lock ticket write (zero self-deadlock, zero check-to-write gap, zero
    systemctl calls inside state_dir_lock), delegating ticket creation to _issue_trial_locked.
    """
    _validate_tx_id(transaction_id)
    _validate_ttl(ttl_seconds)
    target = Slot.read({"version": candidate_version, "pyz_sha256": candidate_expected_sha256})
    _digest(manifest_sha256, "updater_manifest_digest_invalid")
    _digest(authorization_sha256, "updater_authorization_digest_invalid")
    # Pre-check candidate slot outside locks.
    _verified_pyz(releases, target)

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
            if hold_between_check_and_write_s > 0:
                time.sleep(hold_between_check_and_write_s)

        with _locked_state(state_root, timeout_s=lock_timeout_s, trace=lock_trace) as directory:
            current = _required_activation(directory)
            accepted = Slot.read(current["accepted"])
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
                now_wall=now_wall,
                check_business_idle=check_business_idle,
                trace=lock_trace,
                require_existing_authorization=require_existing_authorization,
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
    ipc_unit: str = IPC_SERVICE,
    recovery_unit: str = RECOVERY_SERVICE,
    activate_unit: str = ACTIVATE_SERVICE,
    allow_self_activate_unit: bool = False,
    query_runner: Callable[[list[str], float], subprocess.CompletedProcess[str]] | None = None,
    check_business_idle: Callable[[], None] | None = None,
    boot_sha256: str | None = None,
    now_monotonic: int | None = None,
    now_wall: float | None = None,
    lock_timeout_s: float = 2.0,
    hold_between_check_and_write_s: float = 0.0,
    lock_trace: list[str] | None = None,
    require_existing_authorization: bool = False,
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
        now_wall=now_wall,
        lock_timeout_s=lock_timeout_s,
        hold_between_check_and_write_s=hold_between_check_and_write_s,
        lock_trace=lock_trace,
        require_existing_authorization=require_existing_authorization,
    )


# ---------------------------------------------------------------------------
# Consumption (select_updater) — Single-use & A2 storage-recovery compliant
# ---------------------------------------------------------------------------

def _trial_live_v2(trial: dict, boot: str | None = None, now: int | None = None) -> bool:
    current_boot = _boot_sha256() if boot is None else boot
    current_now = time.monotonic() if now is None else now
    return current_boot == trial["boot_sha256"] and current_now < trial["deadline_monotonic"]


def _trial_live_v1(record: dict, boot: str | None = None, now: int | None = None) -> bool:
    tx = record["transaction"]
    return (
        (boot if boot is not None else _boot_sha256()) == tx["boot_sha256"]
        and (now if now is not None else time.monotonic()) < tx["deadline_monotonic"]
    )


def _mark_legacy_restoring(root: Path, directory: int, record: dict, installed: dict) -> dict:
    _raise_watermark(root, directory, installed, Slot.read(record["transaction"]["candidate"]))
    updated = {**record, "phase": "RESTORING"}
    _write_record(root, directory, ACTIVATION_RECORD, updated)
    return updated


def _revoke_trial_v2_locked(
    root: Path,
    directory: int,
    record: dict,
    *,
    now: int | None = None,
) -> dict:
    trial = record["trial"]
    assert trial is not None
    current_now = int(time.monotonic()) if now is None else int(now)
    tight_deadline = min(trial["deadline_monotonic"], max(1, current_now - 1))
    if trial["remaining_attempts"] == 0 and trial["deadline_monotonic"] == tight_deadline:
        # Ensure directory durability barrier even when already revoked.
        try:
            os.fsync(directory)
        except OSError as error:
            raise BootstrapError(
                "updater_persist_failed_dir_fsync",
                details={"stage": "dir_fsync", "errno": error.errno},
            ) from error
        return record
    revoked = {
        **record,
        "trial": {
            **trial,
            "remaining_attempts": 0,
            "deadline_monotonic": tight_deadline,
        },
    }
    _validate_activation_v2(revoked)
    _write_record_staged(root, directory, ACTIVATION_RECORD, revoked)
    return revoked


def select_updater_with_context(
    state_root: Path,
    releases: Path,
    *,
    restore: bool = False,
    ipc: bool = False,
    boot_sha256: str | None = None,
    now: int | None = None,
    now_wall: float | None = None,
    lock_timeout_s: float = 0.0,
) -> dict[str, Any]:
    """Select verified executable slot under short state_dir_lock.

    - Only formal IPC startup (ipc=True, verified by caller via socket activation) may consume
      a valid remaining_attempts==1 ticket.
    - Consumption re-verifies all A2/V3.1 bindings (persisted authorization file SHA-256,
      manifest_sha256, predecessor_pyz_sha256, expires_at_unix, consumed auth, candidate digest,
      same boot, watermark) BEFORE persisting 1->0, and re-checks the monotonic deadline BOTH
      before writing 1->0 and after persisting 1->0 without ever restoring consumed attempts.
    - Legacy v1 active records NEVER launch candidates; they transition to RESTORING.
    """
    with _locked_state(state_root, timeout_s=lock_timeout_s) as directory:
        record = _required_activation(directory)
        accepted = Slot.read(record["accepted"])

        # Explicit legacy v1 handling (V3.1 §2.5: never convert active v1 to new ticket).
        if is_legacy_activation(record):
            phase = record["phase"]
            restoring = phase in LEGACY_ACTIVE_PHASES - {"RESTORING"}
            installed = _validated_installation(directory, record, repairing=restoring or phase == "RESTORING")
            predecessor = _verified_pyz(releases, accepted)
            if restoring:
                _mark_legacy_restoring(state_root, directory, record, installed)
                return {
                    "path": predecessor,
                    "state": "RESTORING",
                    "role": "accepted",
                    "slot": accepted,
                    "trial_tx_id": None,
                    "deadline_monotonic": None,
                }
            return {
                "path": predecessor,
                "state": phase,
                "role": "accepted",
                "slot": accepted,
                "trial_tx_id": None,
                "deadline_monotonic": None,
            }

        # Option C v2 path.
        trial = record["trial"]
        if trial is None:
            _validated_installation(directory, record)
            predecessor = _verified_pyz(releases, accepted)
            try:
                os.fsync(directory)
            except OSError as error:
                raise BootstrapError(
                    "updater_persist_failed_dir_fsync",
                    details={"stage": "dir_fsync", "errno": error.errno},
                ) from error
            return {
                "path": predecessor,
                "state": STATE_NORMAL,
                "role": "accepted",
                "slot": accepted,
                "trial_tx_id": None,
                "deadline_monotonic": None,
            }

        live = _trial_live_v2(trial, boot_sha256, now)
        revoking = restore or not live
        installed = _validated_installation(directory, record, repairing=revoking)
        predecessor = _verified_pyz(releases, accepted)

        if revoking:
            _raise_watermark(state_root, directory, installed, Slot.read(trial["candidate"]))
            _revoke_trial_v2_locked(state_root, directory, record, now=now)
            return {
                "path": predecessor,
                "state": STATE_TRIAL_AWAITING_DECISION,
                "role": "accepted",
                "slot": accepted,
                "trial_tx_id": None,
                "deadline_monotonic": None,
            }

        if ipc and trial["remaining_attempts"] == 1:
            # PROD-FIX-03 & PROD-FIX-04: Perform ALL heavy checks (persisted authorization binding,
            # watermark durability, candidate pyz SHA-256) strictly BEFORE persisting 1->0.
            target = Slot.read(trial["candidate"])
            _verify_trial_authorization_binding_locked(directory, record, accepted, now_wall=now_wall)
            if installed["highest_accepted_version"] != target.version:
                raise BootstrapError("updater_trial_watermark_not_durable")
            candidate_path = _verified_pyz(releases, target)

            # PROD-FIX-04 Check #1 (immediately before writing 1->0): re-read monotonic clock.
            if not _trial_live_v2(trial, boot_sha256, now):
                _raise_watermark(state_root, directory, installed, target)
                _revoke_trial_v2_locked(state_root, directory, record, now=now)
                return {
                    "path": predecessor,
                    "state": STATE_TRIAL_AWAITING_DECISION,
                    "role": "accepted",
                    "slot": accepted,
                    "trial_tx_id": None,
                    "deadline_monotonic": None,
                }

            consumed_record = {
                **record,
                "trial": {
                    **trial,
                    "remaining_attempts": 0,
                },
            }
            _validate_activation_v2(consumed_record)
            _write_record_staged(state_root, directory, ACTIVATION_RECORD, consumed_record)

            # PROD-FIX-04 Check #2 (immediately after durable 1->0 persist, before returning candidate):
            # if expired during persist, forbid launching candidate and NEVER restore remaining_attempts.
            if not _trial_live_v2(trial, boot_sha256, now):
                return {
                    "path": predecessor,
                    "state": STATE_TRIAL_AWAITING_DECISION,
                    "role": "accepted",
                    "slot": accepted,
                    "trial_tx_id": None,
                    "deadline_monotonic": None,
                }

            return {
                "path": candidate_path,
                "state": STATE_TRIAL_AWAITING_DECISION,
                "role": "candidate",
                "slot": target,
                "trial_tx_id": trial["transaction_id"],
                "deadline_monotonic": trial["deadline_monotonic"],
            }

        # Non-IPC call or remaining_attempts == 0 -> never consume or re-launch candidate.
        return {
            "path": predecessor,
            "state": derive_logical_state(record),
            "role": "accepted",
            "slot": accepted,
            "trial_tx_id": None,
            "deadline_monotonic": None,
        }


def select_updater(
    state_root: Path,
    releases: Path,
    *,
    restore: bool = False,
    ipc: bool = False,
    boot_sha256: str | None = None,
    now: int | None = None,
) -> tuple[Path, str]:
    """Select verified slot path and derived logical state (or legacy phase)."""
    decision = select_updater_with_context(
        state_root, releases, restore=restore, ipc=ipc, boot_sha256=boot_sha256, now=now,
    )
    return decision["path"], decision["state"]


def _select_guard_slot_while_locked(state_root: Path, releases: Path) -> Path:
    # A business transaction can synchronously invoke systemd while holding the state lock.
    # Resolve only an already accepted idle slot, without taking over a trial or recovery.
    directory = _private_directory(state_root)
    try:
        migration = _read_record(directory, MIGRATION_RECORD)
        if migration is not None and (migration.get("schema"), migration.get("phase")) != (MIGRATION_SCHEMA, "COMMITTED"):
            raise BootstrapError("updater_guard_selection_unavailable")
        record = _required_activation(directory)
        if record_has_active_trial(record):
            raise BootstrapError("updater_guard_selection_unavailable")
        installed = _validated_installation(directory, record)
        path = _verified_pyz(releases, Slot.read(record["accepted"]))
        if (
            _required_activation(directory) != record
            or _read_record(directory, INSTALLED_RECORD) != installed
            or _read_record(directory, MIGRATION_RECORD) != migration
            or not os.path.samestat(os.fstat(directory), state_root.lstat())
        ):
            raise BootstrapError("updater_guard_selection_changed")
        return path
    finally:
        os.close(directory)


def _required_activation(directory: int) -> dict:
    record = _read_activation(directory)
    if record is None:
        raise BootstrapError("updater_activation_record_missing")
    return record


def check_trial_slot(state_root: Path, releases: Path) -> dict:
    """Check that the armed candidate ticket is eligible to start without launching it."""
    with _locked_state(state_root) as directory:
        record = _required_activation(directory)
        if is_legacy_activation(record):
            raise BootstrapError("updater_legacy_transaction_pending")
        if derive_logical_state(record) != STATE_PENDING_TRIAL:
            raise BootstrapError("updater_trial_not_armed")
        trial = record["trial"]
        if not _trial_live_v2(trial):
            raise BootstrapError("updater_trial_expired")
        _validated_installation(directory, record)
        target = Slot.read(trial["candidate"])
        _verified_pyz(releases, target)
        return {
            "logical_state": STATE_PENDING_TRIAL,
            "transaction_id": trial["transaction_id"],
            "updater_version": target.version,
            "updater_pyz_sha256": target.pyz_sha256,
            "remaining_attempts": trial["remaining_attempts"],
        }


# ---------------------------------------------------------------------------
# Process identity & HostRuntime (FIX-04: MainPID outside lock, /proc inside)
# ---------------------------------------------------------------------------

def _read_ipc_status(*, ipc_socket: Path | None = None, manager_uid: int | None = None) -> None:
    socket_path = IPC_SOCKET if ipc_socket is None else ipc_socket
    expected_uid = MANAGER_UID if manager_uid is None else manager_uid
    if os.geteuid() != expected_uid:
        raise BootstrapError("updater_ipc_probe_uid_invalid")
    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as client:
        client.settimeout(2.0)
        client.connect(str(socket_path))
        client.sendall(b'{"schema":"gh.n3w-t1-ha-ota-ipc-request/1","operation":"status"}\n')
        client.shutdown(socket.SHUT_WR)
        with client.makefile("rb") as response:
            raw = response.read(_RECORD_LIMIT + 1)
    try:
        status = json.loads(raw, object_pairs_hook=_unique_fields)
    except (ValueError, RecursionError) as error:
        raise BootstrapError("updater_ipc_status_invalid") from error
    if (
        len(raw) > _RECORD_LIMIT
        or not raw.endswith(b"\n")
        or not isinstance(status, dict)
        or status.keys() != {"schema", "accepted", "code", "phase", "progress_percent", "error_code"}
        or status["schema"] != "gh.n3w-t1-ha-ota-ipc-response/1"
        or status["accepted"] is not True
        or status["code"] != "status"
        or status["phase"] not in _IDLE_IPC_PHASES
        or (status["progress_percent"] is not None and (
            type(status["progress_percent"]) is not int or not 0 <= status["progress_percent"] <= 100
        ))
        or (status["error_code"] is not None and (
            not isinstance(status["error_code"], str) or _PUBLIC_ERROR_CODE.fullmatch(status["error_code"]) is None
        ))
    ):
        raise BootstrapError("updater_ipc_status_invalid")


def _valid_idle_component(name: str, component: object) -> bool:
    if (
        not isinstance(component, dict)
        or component.get("recovery_required") is not False
        or not {"transaction_status", "phase", "media_state"} <= component.keys()
        or not isinstance(component["media_state"], str)
        or _STATUS_LABEL.fullmatch(component["media_state"]) is None
    ):
        return False
    status, phase = component["transaction_status"], component["phase"]
    if status == "IDLE":
        return phase is None
    terminal = ("COMMITTED", "ROLLED_BACK", "PREPARE_REJECTED") if name == "broker" else ("COMMITTED", "ROLLED_BACK")
    return status in terminal and isinstance(phase, str) and _STATUS_LABEL.fullmatch(phase) is not None


def _current_process_cgroup(pid: int | None = None) -> str:
    target = "self" if pid is None else str(pid)
    try:
        return Path(f"/proc/{target}/cgroup").read_text(encoding="utf-8").strip()
    except OSError:
        return ""


def _inspect_proc_identity_local(
    pid: int,
    path: Path,
    *,
    ipc_socket: Path,
    expected_cgroup_unit: str | None = None,
    check_unix_table: bool = True,
) -> ProcessIdentity:
    """Purely local /proc inspection (ZERO systemctl subprocess calls)."""
    proc = Path("/proc") / str(pid)
    try:
        stat_raw = (proc / "stat").read_bytes()
        after_comm = stat_raw.rpartition(b") ")[2].split()
        if len(after_comm) <= 19 or after_comm[0] == b"Z" or not after_comm[19].isdigit():
            raise BootstrapError("updater_ipc_process_invalid")
        start_time = after_comm[19]

        expected = (os.fsencode(sys.executable), b"-I", os.fsencode(path), b"--serve-ipc", b"")
        if not os.path.samefile(proc / "exe", sys.executable) or (proc / "cmdline").read_bytes().split(b"\0") != list(expected):
            raise BootstrapError("updater_ipc_process_mismatch")

        inode = os.readlink(proc / "fd/3")
        if not (inode.startswith("socket:[") and inode.endswith("]")):
            raise BootstrapError("updater_ipc_listener_mismatch")
        if check_unix_table:
            with Path("/proc/net/unix").open(encoding="utf-8") as sockets:
                for line in sockets:
                    fields = line.split()
                    if len(fields) == 8 and fields[7] == str(ipc_socket) and inode == f"socket:[{fields[6]}]":
                        break
                else:
                    raise BootstrapError("updater_ipc_listener_mismatch")

        if expected_cgroup_unit is not None:
            cg = _current_process_cgroup(pid)
            if not cg.endswith(f"/{expected_cgroup_unit}"):
                raise BootstrapError("updater_ipc_process_mismatch")
    except OSError as error:
        raise BootstrapError("updater_ipc_process_missing") from error

    return ProcessIdentity(
        pid=pid,
        start_time_ticks=start_time,
        slot_path=str(path),
        socket_inode=inode,
        cgroup_unit=expected_cgroup_unit,
    )


def verify_same_process_local(
    path: Path,
    identity: ProcessIdentity,
    *,
    ipc_socket: Path = IPC_SOCKET,
) -> None:
    """FIX-04 fast local identity re-check safe inside state_dir_lock (ZERO systemctl)."""
    current = _inspect_proc_identity_local(
        identity.pid,
        path,
        ipc_socket=ipc_socket,
        expected_cgroup_unit=identity.cgroup_unit,
        check_unix_table=False,
    )
    if current != identity:
        raise BootstrapError("updater_ipc_process_changed")


def verify_official_ipc_instance_outside_lock(
    *,
    ipc_unit: str = IPC_SERVICE,
    ipc_socket: Path = IPC_SOCKET,
    require_cgroup: bool = True,
    query_runner: Callable[[list[str], float], subprocess.CompletedProcess[str]] | None = None,
) -> tuple[int, bytes, str]:
    """FIX-04 Step 1 (OUTSIDE state_dir_lock): query real systemd MainPID + local /proc facts."""
    self_pid = os.getpid()
    try:
        res = run_systemctl(["show", "-p", "MainPID", "--value", ipc_unit], timeout_s=5.0, query_runner=query_runner)
    except (subprocess.SubprocessError, OSError) as error:
        raise BootstrapError("updater_ipc_not_official_instance") from error
    if res.returncode != 0:
        raise BootstrapError("updater_ipc_not_official_instance")
    pid_raw = res.stdout.strip()
    if _NONNEG_INT.fullmatch(pid_raw) is None or int(pid_raw) != self_pid:
        raise BootstrapError("updater_ipc_not_official_instance")
    if require_cgroup and not _current_process_cgroup().endswith(f"/{ipc_unit}"):
        raise BootstrapError("updater_ipc_not_official_instance")
    try:
        stat_raw = Path(f"/proc/{self_pid}/stat").read_bytes()
        after_comm = stat_raw.rpartition(b") ")[2].split()
        if len(after_comm) <= 19 or not after_comm[19].isdigit():
            raise BootstrapError("updater_ipc_not_official_instance")
        start_ticks = after_comm[19]
        fd3 = os.readlink(f"/proc/{self_pid}/fd/3")
        if not (fd3.startswith("socket:[") and fd3.endswith("]")):
            raise BootstrapError("updater_ipc_not_official_instance")
        with Path("/proc/net/unix").open(encoding="utf-8") as sockets:
            for line in sockets:
                fields = line.split()
                if len(fields) == 8 and fields[7] == str(ipc_socket) and fd3 == f"socket:[{fields[6]}]":
                    break
            else:
                raise BootstrapError("updater_ipc_not_official_instance")
    except OSError as error:
        raise BootstrapError("updater_ipc_not_official_instance") from error
    return self_pid, start_ticks, fd3


def reverify_official_ipc_instance_local(
    expected_pid: int,
    expected_start_ticks: bytes,
    expected_fd3_inode: str,
    *,
    ipc_unit: str = IPC_SERVICE,
    require_cgroup: bool = True,
) -> None:
    """FIX-04 Step 2 (INSIDE state_dir_lock): purely local fast re-check (ZERO systemctl)."""
    if os.getpid() != expected_pid:
        raise BootstrapError("updater_ipc_not_official_instance")
    if require_cgroup and not _current_process_cgroup().endswith(f"/{ipc_unit}"):
        raise BootstrapError("updater_ipc_not_official_instance")
    try:
        stat_raw = Path(f"/proc/{expected_pid}/stat").read_bytes()
        after_comm = stat_raw.rpartition(b") ")[2].split()
        if len(after_comm) <= 19 or after_comm[19] != expected_start_ticks:
            raise BootstrapError("updater_ipc_not_official_instance")
        if os.readlink(f"/proc/{expected_pid}/fd/3") != expected_fd3_inode:
            raise BootstrapError("updater_ipc_not_official_instance")
    except OSError as error:
        raise BootstrapError("updater_ipc_not_official_instance") from error


_DEFAULT_UNIT = "__default__"


def _require_controller_unit(expected_unit: str | None) -> None:
    """PROD-FIX-01: Enforce controller systemd unit cgroup identity before any state mutation or restart."""
    if expected_unit is None:
        return
    if not _current_process_cgroup().endswith(f"/{expected_unit}"):
        raise BootstrapError(
            "updater_controller_unit_mismatch",
            details={"expected_unit": expected_unit},
        )


def _run_systemctl_control(
    args: list[str] | tuple[str, ...],
    *,
    timeout_s: float,
    use_sudo: bool = False,
    query_runner: Callable[[list[str], float], subprocess.CompletedProcess[str]] | None = None,
    unit: str | None = None,
) -> subprocess.CompletedProcess[str]:
    """R2-01: Execute a control/inspection systemctl call and convert subprocess timeouts/errors to BootstrapError."""
    try:
        return run_systemctl(args, timeout_s=timeout_s, use_sudo=use_sudo, query_runner=query_runner)
    except subprocess.TimeoutExpired as error:
        raise BootstrapError(
            "updater_runtime_command_timeout",
            details={"cmd": list(args), "unit": unit, "timeout_s": timeout_s},
        ) from error
    except (subprocess.SubprocessError, OSError) as error:
        raise BootstrapError(
            "updater_runtime_command_failed",
            details={"cmd": list(args), "unit": unit},
        ) from error


def delegate_controlled_unit(
    unit: str,
    *,
    use_sudo: bool = False,
    query_runner: Callable[[list[str], float], subprocess.CompletedProcess[str]] | None = None,
) -> dict[str, Any]:
    """PROD-FIX-01 / R2-01: Delegate manual CLI controller requests to the controlled systemd unit."""
    if os.geteuid() != 0:
        raise BootstrapError("updater_controller_requires_root")
    res = _run_systemctl_control(
        ["start", unit], timeout_s=CONTROLLER_WAIT_SECONDS, use_sudo=use_sudo, query_runner=query_runner, unit=unit,
    )
    if res.returncode != 0:
        raise BootstrapError(
            "updater_controlled_unit_start_failed",
            details={"unit": unit, "rc": res.returncode},
        )
    return {"delegated": True, "unit": unit}


def _verify_formal_ipc_launch_context(
    *,
    ipc_unit: str = IPC_SERVICE,
    ipc_socket: Path = IPC_SOCKET,
) -> None:
    """PROD-FIX-02 / R2-02: Verify formal systemd socket activation & IPC unit identity BEFORE consumption.

    Checks LISTEN_PID, LISTEN_FDS, IPC service cgroup ownership, local /proc/self/stat,
    fd/3 real listening AF_UNIX/SOCK_STREAM socket attributes & bound path, live non-symlink
    filesystem socket path & parent directory safety, and unique /proc/net/unix bound/listening
    binding matching fd/3 inode (rejects unlinked, rebound, or ambiguous socket paths without
    comparing sockfs/fs inodes or issuing connect() probes).
    """
    self_pid = os.getpid()
    listen_pid = os.environ.get("LISTEN_PID", "")
    listen_fds = os.environ.get("LISTEN_FDS", "")
    if _NONNEG_INT.fullmatch(listen_pid) is None or int(listen_pid) != self_pid:
        raise BootstrapError(
            "updater_ipc_socket_activation_required",
            details={"reason": "listen_pid_mismatch"},
        )
    if listen_fds != "1":
        raise BootstrapError(
            "updater_ipc_socket_activation_required",
            details={"reason": "listen_fds_invalid"},
        )
    if not _current_process_cgroup().endswith(f"/{ipc_unit}"):
        raise BootstrapError(
            "updater_ipc_unit_mismatch",
            details={"expected_unit": ipc_unit},
        )
    try:
        stat_raw = Path("/proc/self/stat").read_bytes()
        after_comm = stat_raw.rpartition(b") ")[2].split()
        if len(after_comm) <= 19 or after_comm[0] == b"Z" or not after_comm[19].isdigit():
            raise BootstrapError("updater_ipc_process_invalid")
        inode = os.readlink("/proc/self/fd/3")
        if not (inode.startswith("socket:[") and inode.endswith("]")):
            raise BootstrapError(
                "updater_ipc_socket_activation_required",
                details={"reason": "fd3_not_socket"},
            )
        dup_fd = os.dup(3)
        try:
            with socket.socket(fileno=dup_fd) as sock:
                dup_fd = -1
                if sock.family != socket.AF_UNIX:
                    raise BootstrapError(
                        "updater_ipc_socket_activation_required",
                        details={"reason": "fd3_not_unix"},
                    )
                if sock.getsockopt(socket.SOL_SOCKET, socket.SO_TYPE) != socket.SOCK_STREAM:
                    raise BootstrapError(
                        "updater_ipc_socket_activation_required",
                        details={"reason": "fd3_not_stream"},
                    )
                if sock.getsockopt(socket.SOL_SOCKET, socket.SO_ACCEPTCONN) != 1:
                    raise BootstrapError(
                        "updater_ipc_socket_activation_required",
                        details={"reason": "fd3_not_listening"},
                    )
                sock_name = sock.getsockname()
                if isinstance(sock_name, bytes):
                    sock_name = sock_name.decode("utf-8", errors="surrogateescape")
                if sock_name != str(ipc_socket):
                    raise BootstrapError(
                        "updater_ipc_listener_mismatch",
                        details={"expected": str(ipc_socket)},
                    )
        finally:
            if dup_fd >= 0:
                try:
                    os.close(dup_fd)
                except OSError:
                    pass

        # R2-02: Validate live filesystem socket path & parent directory (no symlinks, S_ISSOCK,
        # safe owner/mode compatible with SocketGroup=0 and SocketGroup=999, no connect() probe).
        if not ipc_socket.is_absolute():
            raise BootstrapError("updater_ipc_listener_mismatch", details={"reason": "socket_path_relative"})
        try:
            sock_stat = ipc_socket.lstat()
        except OSError as error:
            raise BootstrapError(
                "updater_ipc_listener_mismatch",
                details={"reason": "socket_path_missing", "expected": str(ipc_socket)},
            ) from error
        if (
            stat.S_ISLNK(sock_stat.st_mode)
            or not stat.S_ISSOCK(sock_stat.st_mode)
            or sock_stat.st_uid != os.geteuid()
            or (stat.S_IMODE(sock_stat.st_mode) & 0o002) != 0
        ):
            raise BootstrapError(
                "updater_ipc_listener_mismatch",
                details={"reason": "socket_path_invalid", "expected": str(ipc_socket)},
            )
        try:
            canonical_socket = ipc_socket.resolve(strict=True)
        except OSError as error:
            raise BootstrapError(
                "updater_ipc_listener_mismatch",
                details={"reason": "socket_path_unresolvable", "expected": str(ipc_socket)},
            ) from error
        if canonical_socket != ipc_socket:
            raise BootstrapError(
                "updater_ipc_listener_mismatch",
                details={"reason": "socket_path_symlink", "expected": str(ipc_socket)},
            )
        parent = ipc_socket.parent
        parent_stat = parent.lstat()
        if (
            stat.S_ISLNK(parent_stat.st_mode)
            or not stat.S_ISDIR(parent_stat.st_mode)
            or parent_stat.st_uid not in {0, os.geteuid()}
            or ((stat.S_IMODE(parent_stat.st_mode) & 0o002) != 0 and not (parent_stat.st_mode & stat.S_ISVTX))
        ):
            raise BootstrapError(
                "updater_ipc_listener_mismatch",
                details={"reason": "socket_parent_unsafe", "expected": str(ipc_socket)},
            )

        # R2-02: Require the canonical path's bound/listening endpoints (St=="01") in /proc/net/unix
        # to uniquely match our fd/3 socket inode (rejects unlinked/rebound/ambiguous bindings while
        # ignoring transiently accepted St=="03" peer connections).
        bound_inodes: set[str] = set()
        with Path("/proc/net/unix").open(encoding="utf-8") as sockets:
            for line in sockets:
                fields = line.split()
                if len(fields) == 8 and fields[7] == str(canonical_socket) and fields[5] == "01":
                    bound_inodes.add(f"socket:[{fields[6]}]")
        if bound_inodes != {inode}:
            raise BootstrapError(
                "updater_ipc_listener_mismatch",
                details={
                    "reason": "socket_binding_ambiguous_or_missing",
                    "expected": str(canonical_socket),
                    "bound_count": len(bound_inodes),
                },
            )
    except BootstrapError:
        raise
    except OSError as error:
        raise BootstrapError("updater_ipc_socket_activation_required") from error


class HostRuntime:
    """Check installed commands and live systemd socket without holding state_dir_lock across systemctl."""

    def __init__(
        self,
        *,
        ipc_unit: str = IPC_SERVICE,
        socket_unit: str = IPC_SOCKET_UNIT,
        recovery_unit: str = RECOVERY_SERVICE,
        activate_unit: str = ACTIVATE_SERVICE,
        ipc_socket: Path = IPC_SOCKET,
        manager_uid: int = MANAGER_UID,
        use_sudo: bool = False,
        verify_ipc_timeout_s: float = 10.0,
        query_runner: Callable[[list[str], float], subprocess.CompletedProcess[str]] | None = None,
    ) -> None:
        self.ipc_unit = ipc_unit
        self.socket_unit = socket_unit
        self.recovery_unit = recovery_unit
        self.activate_unit = activate_unit
        self.ipc_socket = ipc_socket
        self.manager_uid = manager_uid
        self.use_sudo = use_sudo
        self.verify_ipc_timeout_s = verify_ipc_timeout_s
        self.query_runner = query_runner

    @staticmethod
    def _run(command: tuple, *, timeout: int = SLOT_COMMAND_SECONDS, **options) -> bytes:
        try:
            result = subprocess.run(
                command, check=True, timeout=timeout, stdin=subprocess.DEVNULL,
                stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                env={"PATH": "/usr/sbin:/usr/bin:/sbin:/bin", "LC_ALL": "C"}, **options,
            )
        except (subprocess.SubprocessError, OSError) as error:
            raise BootstrapError("updater_runtime_command_failed") from error
        if len(result.stdout) > _RECORD_LIMIT:
            raise BootstrapError("updater_runtime_output_invalid")
        return result.stdout.strip()

    def verify_slot(self, path: Path) -> dict:
        command = (sys.executable, "-I", str(path))
        deadline = time.monotonic() + SLOT_BUDGET_SECONDS

        def probe(argv: tuple) -> bytes:
            # Never start a guard without its full budget, never retry a guard.
            if deadline - time.monotonic() < SLOT_COMMAND_SECONDS:
                raise BootstrapError("updater_runtime_command_timeout")
            output = self._run(argv)
            if time.monotonic() >= deadline:
                raise BootstrapError("updater_runtime_command_timeout")
            return output

        for action, expected in (
            ("--manager-recovery-capability", b"MANAGER_RECOVERY_GUARD_V2"),
            ("--manager-target-acceptance-capability", b"MANAGER_TARGET_ACCEPTANCE_V1"),
        ):
            if probe((*command, action)) != expected:
                raise BootstrapError("updater_slot_capability_mismatch")
        try:
            status = json.loads(probe((*command, "--product-status")), object_pairs_hook=_unique_fields)
        except (ValueError, RecursionError) as error:
            raise BootstrapError("updater_slot_business_status_invalid") from error
        if (
            not isinstance(status, dict)
            or status.get("schema") != "gh.n3w-t1-ota-status/1"
            or status.get("transaction_state_available") is not True
            or "active_component" not in status
            or status["active_component"] is not None
            or not isinstance(status.get("components"), dict)
            or status["components"].keys() != {"manager", "homeassistant", "broker"}
            or any(
                not _valid_idle_component(name, component) for name, component in status["components"].items()
            )
        ):
            raise BootstrapError("updater_slot_business_status_invalid")
        for action in _SLOT_GUARDS:
            probe((*command, action))
        return {
            name: {key: component[key] for key in ("transaction_status", "phase", "media_state", "recovery_required")}
            for name, component in status["components"].items()
        }

    def query_switch_state(self, *, allow_self_activate_unit: bool = False) -> dict[str, Any]:
        return query_systemd_switch_state(
            ipc_unit=self.ipc_unit,
            recovery_unit=self.recovery_unit,
            activate_unit=self.activate_unit,
            allow_self_activate_unit=allow_self_activate_unit,
            query_runner=self.query_runner,
        )

    def restart_ipc(self) -> None:
        """Restart official IPC service strictly OUTSIDE state_dir_lock (R2-01 timeout-safe)."""
        start_sock = _run_systemctl_control(
            ["start", self.socket_unit],
            timeout_s=12.0,
            use_sudo=self.use_sudo,
            query_runner=self.query_runner,
            unit=self.socket_unit,
        )
        if start_sock.returncode != 0:
            raise BootstrapError("updater_runtime_command_failed", details={"unit": self.socket_unit, "rc": start_sock.returncode})
        restart_svc = _run_systemctl_control(
            ["restart", self.ipc_unit],
            timeout_s=IPC_RESTART_SECONDS,
            use_sudo=self.use_sudo,
            query_runner=self.query_runner,
            unit=self.ipc_unit,
        )
        if restart_svc.returncode != 0:
            raise BootstrapError("updater_runtime_command_failed", details={"unit": self.ipc_unit, "rc": restart_svc.returncode})

    def trigger_recovery_unit(self) -> None:
        """PROD-FIX-01 / R2-01: Delegate recovery Steps 2-4 to independent recovery systemd unit outside locks."""
        res = _run_systemctl_control(
            ["start", self.recovery_unit],
            timeout_s=RECOVERY_WAIT_SECONDS,
            use_sudo=self.use_sudo,
            query_runner=self.query_runner,
            unit=self.recovery_unit,
        )
        if res.returncode != 0:
            raise BootstrapError(
                "updater_recovery_unit_start_failed",
                details={"unit": self.recovery_unit, "rc": res.returncode},
            )

    def ipc_has_inflight_job_or_transition(self) -> bool:
        """R2-01 (OUTSIDE locks): Return True if ipc_unit/socket_unit has pending systemd jobs or transitional state.

        Fail-closed: returns True on any query timeout/error/malformed state so recovery NEVER skips
        controlled_restart_ipc() while a late systemd job from a timed-out client could still be active.
        """
        try:
            jobs_res = _run_systemctl_control(
                ["list-jobs", "--no-legend", "--no-pager"],
                timeout_s=5.0,
                query_runner=self.query_runner,
                unit=self.ipc_unit,
            )
            if jobs_res.returncode != 0:
                return True
            jobs = parse_list_jobs_strict(jobs_res.stdout)
            if any(job["unit"] in {self.ipc_unit, self.socket_unit} for job in jobs):
                return True

            ipc_res = _run_systemctl_control(
                ["show", "-p", "ActiveState", "-p", "SubState", "-p", "MainPID", self.ipc_unit],
                timeout_s=5.0,
                query_runner=self.query_runner,
                unit=self.ipc_unit,
            )
            if ipc_res.returncode != 0:
                return True
            props = parse_systemctl_show_strict(ipc_res.stdout, ("ActiveState", "SubState", "MainPID"))
            state = validate_unit_state_strict(self.ipc_unit, props, role="ipc")
            if state != "quiescent" or (props["ActiveState"], props["SubState"]) != ("active", "running"):
                return True
            return False
        except (BootstrapError, OSError):
            return True

    def controlled_restart_ipc(
        self,
        state_root: Path,
        *,
        caller_role: str,
        expected_tx_id: str,
        expected_unit: str | None = _DEFAULT_UNIT,
    ) -> dict[str, Any]:
        """Unified controlled service switch entrypoint: binds tx_id, role & controller unit cgroup."""
        if caller_role not in ("activate", "recovery"):
            raise BootstrapError("updater_switch_caller_role_invalid")
        role_unit = self.activate_unit if caller_role == "activate" else self.recovery_unit
        if expected_unit == _DEFAULT_UNIT:
            effective_unit: str | None = role_unit
        else:
            effective_unit = expected_unit
            if effective_unit is not None and effective_unit != role_unit:
                raise BootstrapError(
                    "updater_controller_unit_mismatch",
                    details={"expected_unit": role_unit, "got_unit": effective_unit},
                )
        _require_controller_unit(effective_unit)

        # Brief local check under state_dir_lock BEFORE systemctl (never across systemctl).
        with _locked_state(state_root, timeout_s=2.0) as directory:
            rec = _required_activation(directory)
            if is_legacy_activation(rec):
                if caller_role != "recovery":
                    return {"restarted": False, "reason": "legacy_transaction_active"}
            else:
                trial = rec["trial"]
                if trial is None or trial["transaction_id"] != expected_tx_id:
                    return {"restarted": False, "reason": "stale_tx_before_switch"}
                if caller_role == "activate" and trial["remaining_attempts"] != 1:
                    return {"restarted": False, "reason": "activate_ticket_already_consumed"}
                if caller_role == "recovery" and trial["remaining_attempts"] != 0:
                    return {"restarted": False, "reason": "recovery_ticket_not_revoked"}

        self.restart_ipc()
        return {"restarted": True, "caller_role": caller_role, "tx_id": expected_tx_id}

    def _running_identity(self, path: Path) -> ProcessIdentity:
        """Obtain official MainPID via systemctl OUTSIDE state_dir_lock, then inspect /proc + cgroup."""
        res = _run_systemctl_control(
            ["show", "-p", "MainPID", "--value", self.ipc_unit],
            timeout_s=6.0,
            query_runner=self.query_runner,
            unit=self.ipc_unit,
        )
        if res.returncode != 0:
            raise BootstrapError("updater_ipc_process_missing")
        pid_raw = res.stdout.strip()
        if re.fullmatch(r"[1-9][0-9]*", pid_raw) is None:
            raise BootstrapError("updater_ipc_process_missing")
        return _inspect_proc_identity_local(
            int(pid_raw),
            path,
            ipc_socket=self.ipc_socket,
            expected_cgroup_unit=self.ipc_unit,
            check_unix_table=True,
        )

    def _probe_ipc(self) -> None:
        if os.geteuid() == self.manager_uid:
            _read_ipc_status(ipc_socket=self.ipc_socket, manager_uid=self.manager_uid)
            return
        self._run(
            (sys.executable, "-I", os.path.abspath(sys.argv[0]), "--probe-updater-ipc"),
            timeout=4, user=self.manager_uid, group=self.manager_uid, extra_groups=(),
        )

    def verify_ipc(self, path: Path) -> ProcessIdentity:
        deadline = time.monotonic() + self.verify_ipc_timeout_s
        while True:
            try:
                identity = self._running_identity(path)
                self._probe_ipc()
                verify_same_process_local(path, identity, ipc_socket=self.ipc_socket)
                return identity
            except (OSError, BootstrapError) as error:
                if time.monotonic() >= deadline:
                    raise BootstrapError("updater_ipc_health_unverified") from error
                time.sleep(0.2)

    def is_ipc_already_healthy(self, path: Path) -> ProcessIdentity | None:
        """Non-restarting check: if official IPC is already healthy on `path`, return identity."""
        try:
            identity = self._running_identity(path)
            self._probe_ipc()
            verify_same_process_local(path, identity, ipc_socket=self.ipc_socket)
            return identity
        except (OSError, BootstrapError):
            return None

    def require_same_process(self, path: Path, identity: ProcessIdentity) -> None:
        """FIX-04: Strictly local /proc re-check (ZERO systemctl calls inside state_dir_lock)."""
        verify_same_process_local(path, identity, ipc_socket=self.ipc_socket)


# ---------------------------------------------------------------------------
# V3.1 §2.4 Commit & Independent 4-Step Recovery (no maintenance_lock in recovery)
# ---------------------------------------------------------------------------

def _write_installed_slot(root: Path, directory: int, record: dict, slot: Slot) -> None:
    installed = _validated_installation(directory, record, repairing=True)
    highest = installed["highest_accepted_version"]
    if _version(slot.version) > _version(highest):
        highest = slot.version
    _write_record(root, directory, INSTALLED_RECORD, {
        **installed,
        "updater_version": slot.version,
        "updater_pyz_sha256": slot.pyz_sha256,
        "highest_accepted_version": highest,
    })


def _finish_legacy_recovery(root: Path, releases: Path, runtime: HostRuntime, *, force: bool = False) -> str:
    """Safe recovery for legacy v1 records (never converts to Option C ticket)."""
    with _locked_state(root, timeout_s=2.0) as directory:
        record = _required_activation(directory)
        phase = record["phase"]
        pending = phase in LEGACY_TERMINAL_PHASES or (phase == "TRIAL" and not force and _trial_live_v1(record))
        installed = _validated_installation(directory, record, repairing=not pending)
        if pending:
            return phase
        if phase != "RESTORING":
            record = _mark_legacy_restoring(root, directory, record, installed)
        else:
            _raise_watermark(root, directory, installed, Slot.read(record["transaction"]["candidate"]))
        accepted = Slot.read(record["accepted"])
        path = _verified_pyz(releases, accepted)
    runtime.restart_ipc()
    runtime.verify_slot(path)
    identity = runtime.verify_ipc(path)
    with _locked_state(root, timeout_s=2.0) as directory:
        if _required_activation(directory) != record:
            raise BootstrapError("updater_trial_state_changed")
        _write_installed_slot(root, directory, record, accepted)
        runtime.require_same_process(_verified_pyz(releases, accepted), identity)
        _write_record(root, directory, ACTIVATION_RECORD, {**record, "phase": "ROLLED_BACK"})
    return "ROLLED_BACK"


def _revoke_failed_activation_for_recovery(
    root: Path,
    *,
    expected_tx_id: str,
    now: int | None = None,
) -> None:
    """Revoke failed trial in-place (keeping trial non-None) so independent recovery.service runs Steps 2-4."""
    with _locked_state(root, timeout_s=2.0) as directory:
        current = _required_activation(directory)
        if is_legacy_activation(current) or current["trial"] is None:
            return
        if current["trial"]["transaction_id"] != expected_tx_id:
            return
        installed = _validated_installation(directory, current, repairing=True)
        _raise_watermark(root, directory, installed, Slot.read(current["trial"]["candidate"]))
        _revoke_trial_v2_locked(root, directory, current, now=now)


def _finish_recovery(
    root: Path,
    releases: Path,
    runtime: HostRuntime,
    *,
    force: bool = False,
    expected_tx_id: str | None = None,
    boot_sha256: str | None = None,
    now: int | None = None,
    expected_unit: str | None = _DEFAULT_UNIT,
) -> dict[str, Any]:
    """V3.1 §2.4 4-step rollback (NEVER acquires maintenance_lock, NEVER clears trial early)."""
    effective_unit = (
        getattr(runtime, "recovery_unit", RECOVERY_SERVICE)
        if expected_unit == _DEFAULT_UNIT
        else expected_unit
    )
    # PROD-FIX-01: Enforce recovery controller unit identity BEFORE any state read/write or restart.
    _require_controller_unit(effective_unit)

    # Step 1 (short state_dir_lock): inspect, bind tx_id, revoke in-place keeping trial.
    with _locked_state(root, timeout_s=2.0) as directory:
        record = _required_activation(directory)
        is_legacy = is_legacy_activation(record)

    if is_legacy:
        phase = _finish_legacy_recovery(root, releases, runtime, force=force)
        return {
            "phase": phase,
            "logical_state": STATE_NORMAL if phase in LEGACY_TERMINAL_PHASES else STATE_TRIAL_AWAITING_DECISION,
            "recovery_required": phase in LEGACY_ACTIVE_PHASES,
        }

    with _locked_state(root, timeout_s=2.0) as directory:
        record = _required_activation(directory)
        trial = record["trial"]
        if trial is None:
            _validated_installation(directory, record)
            try:
                os.fsync(directory)
            except OSError as error:
                raise BootstrapError(
                    "updater_persist_failed_dir_fsync",
                    details={"stage": "dir_fsync", "errno": error.errno},
                ) from error
            return {
                "phase": "COMMITTED",
                "logical_state": STATE_NORMAL,
                "recovery_required": False,
            }
        tx_id = trial["transaction_id"]
        if expected_tx_id is not None and tx_id != expected_tx_id:
            return {
                "phase": "STALE_TX_IGNORED",
                "logical_state": derive_logical_state(record),
                "recovery_required": True,
            }
        live = _trial_live_v2(trial, boot_sha256, now)
        if not force and live:
            _validated_installation(directory, record)
            return {
                "phase": derive_logical_state(record),
                "logical_state": derive_logical_state(record),
                "recovery_required": True,
            }
        installed = _validated_installation(directory, record, repairing=True)
        _raise_watermark(root, directory, installed, Slot.read(trial["candidate"]))
        revoked_record = _revoke_trial_v2_locked(root, directory, record, now=now)
        accepted = Slot.read(revoked_record["accepted"])
        accepted_path = _verified_pyz(releases, accepted)

    # Step 2 (outside locks): check for any late/in-flight systemd jobs or transitional state on
    # ipc_unit BEFORE considering is_ipc_already_healthy(). Whenever any pending job/transition is
    # observed (or uncertain), NEVER skip restart — serialize recovery through controlled_restart_ipc().
    inflight_fn = getattr(runtime, "ipc_has_inflight_job_or_transition", None)
    has_inflight = inflight_fn() if callable(inflight_fn) else False
    already_healthy_fn = getattr(runtime, "is_ipc_already_healthy", None)
    identity = (
        already_healthy_fn(accepted_path)
        if (not has_inflight and callable(already_healthy_fn))
        else None
    )
    if identity is None:
        controlled_fn = getattr(runtime, "controlled_restart_ipc", None)
        if callable(controlled_fn):
            switch = controlled_fn(
                root, caller_role="recovery", expected_tx_id=tx_id, expected_unit=effective_unit,
            )
            if not switch.get("restarted"):
                with _locked_state(root, timeout_s=2.0) as directory:
                    current = _required_activation(directory)
                    return {
                        "phase": "COMMITTED" if current.get("trial") is None else "STALE_TX_IGNORED",
                        "logical_state": derive_logical_state(current),
                        "recovery_required": record_has_active_trial(current),
                    }
        else:
            runtime.restart_ipc()

    # Step 3 (outside locks): verify accepted slot & official IPC health/identity.
    runtime.verify_slot(accepted_path)
    identity = runtime.verify_ipc(accepted_path)

    # Step 4 (short state_dir_lock, ZERO systemctl): verify tx still matches, reconcile installed,
    # locally re-check accepted process, clear trial=None + dir_fsync, and clean up bound grant.
    with _locked_state(root, timeout_s=2.0) as directory:
        current = _required_activation(directory)
        if current != revoked_record:
            raise BootstrapError("updater_trial_state_changed")
        _write_installed_slot(root, directory, current, accepted)
        runtime.require_same_process(_verified_pyz(releases, accepted), identity)
        cleared = {
            "schema": ACTIVATION_SCHEMA_V2,
            "accepted": current["accepted"],
            "consumed_authorizations": current["consumed_authorizations"],
            "trial": None,
        }
        _validate_activation_v2(cleared)
        _write_record_staged(root, directory, ACTIVATION_RECORD, cleared)
        _cleanup_trial_authorization_locked(directory)

    return {
        "phase": "ROLLED_BACK",
        "logical_state": STATE_NORMAL,
        "recovery_required": False,
        "transaction_id": tx_id,
    }


def activate_trial(
    root: Path,
    releases: Path,
    runtime: HostRuntime,
    *,
    host_root: Path = Path("/"),
    expected_tx_id: str | None = None,
    expected_unit: str | None = _DEFAULT_UNIT,
    boot_sha256: str | None = None,
    now: int | None = None,
) -> dict[str, Any]:
    """Activate an armed one-time trial ticket without holding long-lived locks.

    - PROD-FIX-01: Verifies activation controller unit cgroup BEFORE any state mutation or restart.
    - Reads PENDING_TRIAL under short state_dir_lock (no Switch lock, no Controller lock).
    - Pre-verifies candidate slot outside locks.
    - Requests controlled IPC restart outside locks (launcher consumes 1->0 once).
    - Verifies candidate IPC health & identity outside locks.
    - Commits accepted=candidate & trial=None under short state_dir_lock with local /proc check,
      and cleans up the persisted trial authorization file only after terminal commit.
    - On failure (except A2 restart_forbidden or terminal commit dir_fsync):
      * In formal systemd controller mode (effective_unit is not None), revokes trial in-place
        and delegates Steps 2-4 to the independent recovery systemd unit (never impersonating
        recovery_unit inside activate_unit's cgroup).
      * In stub-runtime unit tests (effective_unit is None), executes _finish_recovery directly.
    """
    effective_unit = (
        getattr(runtime, "activate_unit", ACTIVATE_SERVICE)
        if expected_unit == _DEFAULT_UNIT
        else expected_unit
    )
    # PROD-FIX-01: Enforce activation controller unit identity BEFORE any state read/write or restart.
    _require_controller_unit(effective_unit)

    with _locked_state(root, timeout_s=2.0) as directory:
        record = _required_activation(directory)
        if is_legacy_activation(record):
            raise BootstrapError("updater_legacy_transaction_pending")
        if derive_logical_state(record) != STATE_PENDING_TRIAL:
            raise BootstrapError("updater_trial_not_armed")
        trial = record["trial"]
        if expected_tx_id is not None and trial["transaction_id"] != expected_tx_id:
            raise BootstrapError("updater_trial_state_changed")
        if not _trial_live_v2(trial, boot_sha256, now):
            raise BootstrapError("updater_trial_expired")
        _validated_installation(directory, record)
        accepted = Slot.read(record["accepted"])
        target = Slot.read(trial["candidate"])
        previous_path = _verified_pyz(releases, accepted)
        tx_id = trial["transaction_id"]

    def _handle_activation_failure() -> dict[str, Any]:
        if effective_unit is not None and callable(getattr(runtime, "trigger_recovery_unit", None)):
            # Step 1 revoke in-place (short lock, keeps trial non-None), then delegate Steps 2-4
            # to independent n3w-t1-updater-recovery.service outside all locks.
            _revoke_failed_activation_for_recovery(root, expected_tx_id=tx_id, now=now)
            runtime.trigger_recovery_unit()
            inspected = readonly_inspect_state(root)
            rolled_back = inspected["trial"] is None and inspected["accepted"] == asdict(accepted)
            return {
                "phase": "ROLLED_BACK" if rolled_back else inspected["logical_state"],
                "logical_state": inspected["logical_state"],
                "recovery_required": inspected["trial"] is not None,
                "transaction_id": tx_id,
                "delegated_recovery": True,
            }
        recovery = _finish_recovery(
            root, releases, runtime, force=True, expected_tx_id=tx_id,
            boot_sha256=boot_sha256, now=now, expected_unit=None,
        )
        return {
            "phase": recovery["phase"],
            "logical_state": recovery["logical_state"],
            "recovery_required": recovery["recovery_required"],
            "transaction_id": tx_id,
        }

    try:
        candidate_path = _verified_pyz(releases, target)
        if runtime.verify_slot(candidate_path) != runtime.verify_slot(previous_path):
            raise BootstrapError("updater_slot_business_status_changed")

        controlled_fn = getattr(runtime, "controlled_restart_ipc", None)
        if callable(controlled_fn):
            switch = controlled_fn(
                root, caller_role="activate", expected_tx_id=tx_id, expected_unit=effective_unit,
            )
            if not switch.get("restarted"):
                raise BootstrapError("updater_trial_state_changed", details=switch)
        else:
            runtime.restart_ipc()

        identity = runtime.verify_ipc(candidate_path)

        # Short state_dir_lock commit (ZERO systemctl!).
        with _locked_state(root, timeout_s=2.0) as directory:
            current = _required_activation(directory)
            if is_legacy_activation(current) or current["trial"] is None:
                raise BootstrapError("updater_trial_state_changed")
            cur_trial = current["trial"]
            if (
                cur_trial["transaction_id"] != tx_id
                or Slot.read(cur_trial["candidate"]) != target
                or Slot.read(current["accepted"]) != accepted
                or cur_trial["remaining_attempts"] != 0
            ):
                raise BootstrapError("updater_trial_state_changed")
            if not _trial_live_v2(cur_trial, boot_sha256, now):
                raise BootstrapError("updater_trial_expired")
            _validated_installation(directory, current)
            runtime.require_same_process(_verified_pyz(releases, target), identity)
            _write_installed_slot(root, directory, current, target)
            runtime.require_same_process(_verified_pyz(releases, target), identity)
            if not _trial_live_v2(cur_trial, boot_sha256, now):
                raise BootstrapError("updater_trial_expired")
            committed = {
                "schema": ACTIVATION_SCHEMA_V2,
                "accepted": asdict(target),
                "consumed_authorizations": current["consumed_authorizations"],
                "trial": None,
            }
            _validate_activation_v2(committed)

            def _pre_commit_replace_check() -> None:
                # P1-R2-01: Pure kernel/memory check after temp file fsync, immediately before os.replace().
                # Uses already-verified candidate_path without re-hashing the .pyz archive on disk.
                runtime.require_same_process(candidate_path, identity)
                if not _trial_live_v2(cur_trial, boot_sha256, now):
                    raise BootstrapError("updater_trial_expired")

            if _write_record_staged is _WRITE_RECORD_STAGED_IMPL:
                _write_record_staged(
                    root,
                    directory,
                    ACTIVATION_RECORD,
                    committed,
                    pre_replace_check=_pre_commit_replace_check,
                )
            else:
                import inspect

                params = inspect.signature(_write_record_staged).parameters
                if "pre_replace_check" in params or any(
                    param.kind == inspect.Parameter.VAR_KEYWORD for param in params.values()
                ):
                    _write_record_staged(
                        root,
                        directory,
                        ACTIVATION_RECORD,
                        committed,
                        pre_replace_check=_pre_commit_replace_check,
                    )
                else:
                    _pre_commit_replace_check()
                    _write_record_staged(root, directory, ACTIVATION_RECORD, committed)
            _cleanup_trial_authorization_locked(directory)
    except BootstrapError as error:
        if error.details.get("restart_forbidden"):
            raise
        if error.code == "updater_persist_failed_dir_fsync":
            # Do not mask terminal commit dir_fsync failure with an extra rollback restart.
            raise
        return _handle_activation_failure()
    except OSError:
        return _handle_activation_failure()

    return {
        "phase": "COMMITTED",
        "logical_state": STATE_NORMAL,
        "recovery_required": False,
        "transaction_id": tx_id,
    }


def resume_recovery(
    root: Path,
    releases: Path,
    runtime: HostRuntime,
    *,
    force: bool = False,
    expected_tx_id: str | None = None,
    boot_sha256: str | None = None,
    now: int | None = None,
    expected_unit: str | None = _DEFAULT_UNIT,
) -> dict[str, Any]:
    """Independent recovery entrypoint (NEVER waits for maintenance_lock).

    - PROD-FIX-01: Enforces recovery controller unit cgroup identity by default.
    - force=False: periodic timer mode; only revokes expired/cross-boot/already-revoked trials.
    - force=True: explicit manual forced recovery; revokes immediately regardless of deadline.
    """
    recovery = _finish_recovery(
        root, releases, runtime, force=force, expected_tx_id=expected_tx_id,
        boot_sha256=boot_sha256, now=now, expected_unit=expected_unit,
    )
    available, reason = False, "updater_maintenance_active"
    if not recovery["recovery_required"]:
        with _locked_state(root, timeout_s=2.0) as directory:
            accepted = Slot.read(_required_activation(directory)["accepted"])
        available, reason = _check_accepted_slot(releases, accepted)
    return {
        "phase": recovery["phase"],
        "logical_state": recovery["logical_state"],
        "recovery_required": recovery["recovery_required"],
        "accepted_slot_available": available,
        "accepted_slot_error": reason,
    }


def main(
    argv: list[str] | None = None,
    *,
    state_root: Path = STATE_ROOT,
    releases: Path = RELEASES_ROOT,
    ipc_unit: str = IPC_SERVICE,
    socket_unit: str = IPC_SOCKET_UNIT,
    activate_unit: str = ACTIVATE_SERVICE,
    recovery_unit: str = RECOVERY_SERVICE,
    ipc_socket: Path = IPC_SOCKET,
    manager_uid: int = MANAGER_UID,
) -> int:
    args = sys.argv[1:] if argv is None else argv
    try:
        if args == ["--probe-updater-ipc"]:
            _read_ipc_status(ipc_socket=ipc_socket, manager_uid=manager_uid)
            return 0
        if args == [CHECK_TRIAL_COMMAND]:
            print(json.dumps(check_trial_slot(state_root, releases), sort_keys=True))
            return 0
        if args in ([DELEGATE_ACTIVATE_COMMAND], [DELEGATE_RECOVERY_COMMAND]):
            target_unit = activate_unit if args == [DELEGATE_ACTIVATE_COMMAND] else recovery_unit
            print(json.dumps(delegate_controlled_unit(target_unit), sort_keys=True))
            return 0
        if args in ([ACTIVATE_COMMAND], [RECOVERY_COMMAND], [RESUME_COMMAND]):
            if os.geteuid() != 0:
                raise BootstrapError("updater_controller_requires_root")
            runtime = HostRuntime(
                ipc_unit=ipc_unit,
                socket_unit=socket_unit,
                recovery_unit=recovery_unit,
                activate_unit=activate_unit,
                ipc_socket=ipc_socket,
                manager_uid=manager_uid,
            )
            activating = args == [ACTIVATE_COMMAND]
            result = (
                activate_trial(state_root, releases, runtime, expected_unit=activate_unit)
                if activating
                else resume_recovery(
                    state_root, releases, runtime, force=args == [RECOVERY_COMMAND], expected_unit=recovery_unit,
                )
            )
            print(json.dumps(result, sort_keys=True))
            return int(activating and result["phase"] != "COMMITTED")
        is_ipc = args == ["--serve-ipc"]
        if is_ipc:
            # PROD-FIX-02: Formal socket activation & IPC unit identity verification BEFORE ticket consume.
            _verify_formal_ipc_launch_context(ipc_unit=ipc_unit, ipc_socket=ipc_socket)
        try:
            decision = select_updater_with_context(state_root, releases, ipc=is_ipc)
            path = decision["path"]
        except StateLockBusy:
            if len(args) != 1 or args[0] not in _GUARD_PROBES:
                raise
            path = _select_guard_slot_while_locked(state_root, releases)
            decision = None
        env = os.environ.copy()
        if decision is not None:
            env[ENV_SLOT_PATH] = str(path)
            env[ENV_SLOT_SHA256] = decision["slot"].pyz_sha256
            if decision["trial_tx_id"] is not None:
                env[ENV_TRIAL_TX_ID] = decision["trial_tx_id"]
                env[ENV_TRIAL_DEADLINE_MONOTONIC] = str(decision["deadline_monotonic"])
            else:
                env.pop(ENV_TRIAL_TX_ID, None)
                env.pop(ENV_TRIAL_DEADLINE_MONOTONIC, None)
        exec_argv = (sys.executable, "-I", str(path), *args)
        if decision is not None and decision["role"] == "candidate":
            # R2-04: Final monotonic clock check immediately adjacent to os.execve() (after env & argv prep);
            # if expired, refuse to exec candidate and NEVER restore consumed attempts.
            if time.monotonic() >= decision["deadline_monotonic"]:
                raise BootstrapError("updater_trial_expired")
        os.execve(sys.executable, exec_argv, env)
    except BootstrapError as error:
        print(str(error), file=sys.stderr)
        return 1
    except OSError:
        print("updater_bootstrap_io_unavailable", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
