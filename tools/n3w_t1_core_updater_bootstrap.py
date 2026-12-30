#!/usr/bin/env python3
"""Stable host entry for selecting a verified Updater slot without importing it.

KF-199 V3.1 Option C minimal product implementation:
- Exactly 3 derived logical states in v2 records (no persisted phase/state field):
  * trial is None                      -> NORMAL
  * trial is not None, remaining == 1  -> PENDING_TRIAL
  * trial is not None, remaining == 0  -> TRIAL_AWAITING_DECISION
- Unsupported ledgers and migration markers block selection without changing disk.
- Exactly 2 lock classes (no Switch lock, no long-lived Controller lock, no 3rd lock):
  * Maintenance lock (.maintenance.lock)
  * State directory lock (fcntl.flock on state_root directory fd)
  Fixed lock order whenever both are needed: maintenance_lock -> state_dir_lock.
- ZERO external systemctl invocations are allowed while holding state_dir_lock.
- A visible rename is not proof of sync. Only a successful issuer may hand
  off a ticket and only durable terminal publication ends its write protection.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import socket
import stat
import subprocess
import sys
import time
from collections.abc import Callable
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import n3w_t1_core_updater_startup_contract as ledger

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
_PYZ_LIMIT = 32 * 1024 * 1024


@dataclass(frozen=True)
class ProcessIdentity:
    pid: int
    start_time_ticks: bytes
    slot_path: str
    socket_inode: str
    cgroup_unit: str | None = None


_BOOT_ID = re.compile(rb"[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}")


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
            raise ledger.BootstrapError("updater_activation_directory_invalid")
    except BaseException:
        os.close(directory)
        raise
    return directory


@contextmanager
def _locked_state(root: Path, *, timeout_s: float = 0.0, trace: list[str] | None = None):
    """Acquire state_dir_lock (Lock Class 2). Must be held only for short local operations."""
    directory = _private_directory(root)
    try:
        ledger.lock_state_fd(directory, timeout_s)
        if not os.path.samestat(os.fstat(directory), root.lstat()):
            raise ledger.BootstrapError("updater_activation_directory_changed")
        if trace is not None:
            trace.append("acquire:state_dir_lock")
        with ledger.state_dir_lock_guard():
            yield directory
        if trace is not None:
            trace.append("release:state_dir_lock")
    finally:
        os.close(directory)


def record_has_active_trial(record: dict) -> bool:
    ledger._validate_activation_v2(record)
    return record["trial"] is not None


def _boot_sha256() -> str:
    value = Path("/proc/sys/kernel/random/boot_id").read_bytes().strip()
    if _BOOT_ID.fullmatch(value) is None:
        raise ledger.BootstrapError("updater_boot_identity_unavailable")
    return hashlib.sha256(value).hexdigest()


def _validated_installation(directory: int, record: dict, *, repairing: bool = False) -> dict:
    accepted = ledger.Slot.read(record["accepted"])
    trial = record["trial"]
    target = ledger.Slot.read(trial["candidate"]) if trial is not None else None
    installed = ledger._read_installed(
        directory, accepted,
        alternate=target if trial is not None else None,
    )
    if target is not None:
        water = ledger._version(installed["highest_accepted_version"])
        if water > ledger._version(target.version) or (
            not repairing and installed["highest_accepted_version"] != target.version
        ):
            raise ledger.BootstrapError("updater_trial_watermark_not_durable")
    return installed


def _raise_watermark(root: Path, directory: int, installed: dict, target: ledger.Slot) -> dict:
    if ledger._version(installed["highest_accepted_version"]) < ledger._version(target.version):
        updated = {**installed, "highest_accepted_version": target.version}
        ledger._write_record(root, directory, ledger.INSTALLED_RECORD, updated)
        return updated
    return installed



def readonly_inspect_state(state_root: Path) -> dict[str, Any]:
    """Read-only inspection of activation state without mutating disk or acquiring write locks."""
    directory = _private_directory(state_root)
    try:
        record = _required_activation(directory)
        return {
            "schema": record["schema"],
            "logical_state": ledger.derive_logical_state(record),
            "accepted": record["accepted"],
            "trial": record["trial"],
            "consumed_authorizations": record["consumed_authorizations"],
        }
    finally:
        os.close(directory)


def _check_accepted_slot(releases: Path, slot: ledger.Slot) -> tuple[bool, str | None]:
    """Return (available, error_code) without mutating activation records."""
    try:
        _verified_pyz(releases, slot)
    except FileNotFoundError:
        return False, "updater_accepted_slot_missing"
    except OSError:
        return False, "updater_accepted_slot_unreadable"
    except ledger.BootstrapError as error:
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
    - Rejects any active trial.
    - Syncs directory durability barrier on idle state.
    - Verifies accepted slot availability (KF-200).
    - When invoked from an IPC slot process, verifies self identity matches accepted slot.
    """
    directory = _private_directory(root)
    try:
        record = ledger._read_activation(directory)
        if record is None:
            return
        if record_has_active_trial(record):
            raise ledger.BootstrapError("updater_maintenance_active")
        _validated_installation(directory, record)
        ledger.require_settled(root)
        try:
            os.fsync(directory)
        except OSError as error:
            raise ledger.BootstrapError("updater_activation_unavailable") from error
        accepted = ledger.Slot.read(record["accepted"])
        target_releases = releases if releases is not None else (ledger.RELEASES_ROOT if root == ledger.STATE_ROOT else None)
        accepted_path: Path | None = None
        if target_releases is not None:
            available, reason = _check_accepted_slot(target_releases, accepted)
            if not available:
                raise ledger.BootstrapError(reason or "updater_accepted_slot_unavailable")
            accepted_path = target_releases / accepted.version / "ha-recovery.pyz"

        slot_path_env = os.environ.get(ENV_SLOT_PATH)
        slot_sha_env = os.environ.get(ENV_SLOT_SHA256)
        effective_path = self_slot_path or (Path(slot_path_env) if slot_path_env else None)
        effective_sha = self_slot_sha256 or slot_sha_env
        if effective_sha is not None and effective_sha != accepted.pyz_sha256:
            raise ledger.BootstrapError("updater_ipc_process_not_accepted")
        if effective_path is not None and accepted_path is not None:
            try:
                if effective_path.resolve(strict=True) != accepted_path.resolve(strict=True):
                    raise ledger.BootstrapError("updater_ipc_process_not_accepted")
            except OSError as error:
                raise ledger.BootstrapError("updater_ipc_process_not_accepted") from error
    finally:
        os.close(directory)


def _verified_pyz(releases: Path, slot: ledger.Slot) -> Path:
    path = releases / slot.version / "ha-recovery.pyz"
    if path.resolve(strict=True) != path:
        raise ledger.BootstrapError("updater_slot_path_invalid")
    for directory in (releases, path.parent):
        entry = directory.lstat()
        if not stat.S_ISDIR(entry.st_mode) or entry.st_uid != os.geteuid() or entry.st_mode & 0o022:
            raise ledger.BootstrapError("updater_slot_path_invalid")
    descriptor = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(descriptor, "rb") as stream:
        entry = os.fstat(stream.fileno())
        if (
            not stat.S_ISREG(entry.st_mode)
            or entry.st_uid != os.geteuid()
            or entry.st_mode & 0o022
            or not 0 < entry.st_size <= _PYZ_LIMIT
        ):
            raise ledger.BootstrapError("updater_slot_file_invalid")
        raw = stream.read(_PYZ_LIMIT + 1)
    if len(raw) != entry.st_size or hashlib.sha256(raw).hexdigest() != slot.pyz_sha256:
        raise ledger.BootstrapError("updater_slot_digest_mismatch")
    return path


def read_accepted_slot(state_root: Path, releases: Path) -> tuple[ledger.Slot, Path]:
    """Inspect the selected predecessor while the maintenance caller holds the host lock."""
    directory = _private_directory(state_root)
    try:
        record = ledger._read_activation(directory)
        if record is None or record_has_active_trial(record):
            raise ledger.BootstrapError("updater_accepted_slot_unavailable")
        accepted = ledger.Slot.read(record["accepted"])
        _validated_installation(directory, record)
        return accepted, _verified_pyz(releases, accepted)
    finally:
        os.close(directory)


# ---------------------------------------------------------------------------
# Consumption (select_updater) — Single-use, bound to a synced handoff
# ---------------------------------------------------------------------------

def _trial_live_v2(trial: dict, boot: str | None = None, now: int | None = None) -> bool:
    current_boot = _boot_sha256() if boot is None else boot
    current_now = time.monotonic() if now is None else now
    return current_boot == trial["boot_sha256"] and current_now < trial["deadline_monotonic"]


def select_updater_with_context(
    state_root: Path,
    releases: Path,
    *,
    restore: bool = False,
    ipc: bool = False,
    boot_sha256: str | None = None,
    now: int | None = None,
    lock_timeout_s: float = 0.0,
) -> dict[str, Any]:
    """Select verified executable slot under short state_dir_lock.

    - Only formal IPC startup (ipc=True, verified by caller via socket activation) may consume
      a valid remaining_attempts==1 ticket with a matching handoff.
    - Consumption re-verifies all A2/V3.1 bindings (persisted authorization file SHA-256,
      manifest_sha256, predecessor_pyz_sha256, expires_at_unix, consumed auth, candidate digest,
      same boot, watermark) BEFORE persisting 1->0, and re-checks the monotonic deadline BOTH
      before writing 1->0 and after persisting 1->0 without ever restoring consumed attempts.
    - Unsupported activation ledgers are rejected in place.
    """
    from n3w_t1_core_updater_controller import _revoke_trial_v2_locked

    with _locked_state(state_root, timeout_s=lock_timeout_s) as directory:
        record = _required_activation(directory)
        accepted = ledger.Slot.read(record["accepted"])

        trial = record["trial"]
        if trial is None:
            _validated_installation(directory, record)
            predecessor = _verified_pyz(releases, accepted)
            try:
                os.fsync(directory)
            except OSError as error:
                raise ledger.BootstrapError(
                    "updater_persist_failed_dir_fsync",
                    details={"stage": "dir_fsync", "errno": error.errno},
                ) from error
            return {
                "path": predecessor,
                "state": ledger.STATE_NORMAL,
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
            with ledger.writing(trial["transaction_id"]):
                _raise_watermark(state_root, directory, installed, ledger.Slot.read(trial["candidate"]))
            _revoke_trial_v2_locked(state_root, directory, record, now=now)
            return {
                "path": predecessor,
                "state": ledger.STATE_TRIAL_AWAITING_DECISION,
                "role": "accepted",
                "slot": accepted,
                "trial_tx_id": None,
                "deadline_monotonic": None,
            }

        if ipc and trial["remaining_attempts"] == 1:
            # PROD-FIX-03 & PROD-FIX-04: Perform ALL heavy checks (persisted authorization binding,
            # watermark durability, candidate pyz SHA-256) strictly BEFORE persisting 1->0.
            target = ledger.Slot.read(trial["candidate"])
            ledger._verify_trial_authorization_binding_locked(directory, record, accepted)
            if installed["highest_accepted_version"] != target.version:
                raise ledger.BootstrapError("updater_trial_watermark_not_durable")
            ledger.require_handoff(state_root, record)
            candidate_path = _verified_pyz(releases, target)

            # PROD-FIX-04 Check #1 (immediately before writing 1->0): re-read monotonic clock.
            if not _trial_live_v2(trial, boot_sha256, now):
                with ledger.writing(trial["transaction_id"]):
                    _raise_watermark(state_root, directory, installed, target)
                _revoke_trial_v2_locked(state_root, directory, record, now=now)
                return {
                    "path": predecessor,
                    "state": ledger.STATE_TRIAL_AWAITING_DECISION,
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
            ledger._validate_activation_v2(consumed_record)
            # An interrupted consume must neither authorize a retry nor be
            # mistaken for a durably consumed ticket by the other process.
            ledger.publish_volatile(state_root, "handoff", ledger.binding(record) + " consuming")
            ledger._write_record_staged(state_root, directory, ledger.ACTIVATION_RECORD, consumed_record)
            ledger.publish_volatile(state_root, "handoff", ledger.credential(consumed_record))
            ledger._verify_trial_authorization_binding_locked(directory, consumed_record, accepted)

            # PROD-FIX-04 Check #2 (immediately after durable 1->0 persist, before returning candidate):
            # if expired during persist, forbid launching candidate and NEVER restore remaining_attempts.
            if not _trial_live_v2(trial, boot_sha256, now):
                return {
                    "path": predecessor,
                    "state": ledger.STATE_TRIAL_AWAITING_DECISION,
                    "role": "accepted",
                    "slot": accepted,
                    "trial_tx_id": None,
                    "deadline_monotonic": None,
                }

            return {
                "path": candidate_path,
                "state": ledger.STATE_TRIAL_AWAITING_DECISION,
                "role": "candidate",
                "slot": target,
                "trial_tx_id": trial["transaction_id"],
                "deadline_monotonic": trial["deadline_monotonic"],
            }

        # Non-IPC call or remaining_attempts == 0 -> never consume or re-launch candidate.
        return {
            "path": predecessor,
            "state": ledger.derive_logical_state(record),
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
    """Select verified slot path and derived logical state."""
    decision = select_updater_with_context(
        state_root, releases, restore=restore, ipc=ipc, boot_sha256=boot_sha256, now=now,
    )
    return decision["path"], decision["state"]


def _select_guard_slot_while_locked(state_root: Path, releases: Path) -> Path:
    # A business transaction can synchronously invoke systemd while holding the state lock.
    # Resolve only an already accepted idle slot, without taking over a trial or recovery.
    directory = _private_directory(state_root)
    try:
        record = _required_activation(directory)
        if record_has_active_trial(record):
            raise ledger.BootstrapError("updater_guard_selection_unavailable")
        installed = _validated_installation(directory, record)
        path = _verified_pyz(releases, ledger.Slot.read(record["accepted"]))
        if (
            _required_activation(directory) != record
            or ledger._read_record(directory, ledger.INSTALLED_RECORD) != installed
            or not os.path.samestat(os.fstat(directory), state_root.lstat())
        ):
            raise ledger.BootstrapError("updater_guard_selection_changed")
        return path
    finally:
        os.close(directory)


def _required_activation(directory: int) -> dict:
    record = ledger._read_activation(directory)
    if record is None:
        raise ledger.BootstrapError("updater_activation_record_missing")
    return record


# ---------------------------------------------------------------------------
# Process identity & HostRuntime (FIX-04: MainPID outside lock, /proc inside)
# ---------------------------------------------------------------------------

def _read_ipc_status(*, ipc_socket: Path | None = None, manager_uid: int | None = None) -> None:
    socket_path = IPC_SOCKET if ipc_socket is None else ipc_socket
    expected_uid = MANAGER_UID if manager_uid is None else manager_uid
    if os.geteuid() != expected_uid:
        raise ledger.BootstrapError("updater_ipc_probe_uid_invalid")
    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as client:
        client.settimeout(2.0)
        client.connect(str(socket_path))
        client.sendall(b'{"schema":"gh.n3w-t1-ha-ota-ipc-request/1","operation":"status"}\n')
        client.shutdown(socket.SHUT_WR)
        with client.makefile("rb") as response:
            raw = response.read(ledger._RECORD_LIMIT + 1)
    try:
        status = json.loads(raw, object_pairs_hook=ledger._unique_fields)
    except (ValueError, RecursionError) as error:
        raise ledger.BootstrapError("updater_ipc_status_invalid") from error
    if (
        len(raw) > ledger._RECORD_LIMIT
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
        raise ledger.BootstrapError("updater_ipc_status_invalid")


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
        start_time = _process_start(proc / "stat", "updater_ipc_process_invalid")

        expected = (os.fsencode(sys.executable), b"-I", os.fsencode(path), b"--serve-ipc", b"")
        if not os.path.samefile(proc / "exe", sys.executable) or (proc / "cmdline").read_bytes().split(b"\0") != list(expected):
            raise ledger.BootstrapError("updater_ipc_process_mismatch")

        inode = os.readlink(proc / "fd/3")
        if not (inode.startswith("socket:[") and inode.endswith("]")):
            raise ledger.BootstrapError("updater_ipc_listener_mismatch")
        if check_unix_table:
            with Path("/proc/net/unix").open(encoding="utf-8") as sockets:
                for line in sockets:
                    fields = line.split()
                    if len(fields) == 8 and fields[7] == str(ipc_socket) and inode == f"socket:[{fields[6]}]":
                        break
                else:
                    raise ledger.BootstrapError("updater_ipc_listener_mismatch")

        if expected_cgroup_unit is not None:
            cg = _current_process_cgroup(pid)
            if not cg.endswith(f"/{expected_cgroup_unit}"):
                raise ledger.BootstrapError("updater_ipc_process_mismatch")
    except OSError as error:
        raise ledger.BootstrapError("updater_ipc_process_missing") from error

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
        raise ledger.BootstrapError("updater_ipc_process_changed")


def verify_official_ipc_instance_outside_lock(
    *,
    ipc_unit: str = IPC_SERVICE,
    ipc_socket: Path = IPC_SOCKET,
    require_cgroup: bool = True,
    query_runner: Callable[[list[str], float], subprocess.CompletedProcess[str]] | None = None,
) -> tuple[int, bytes, str]:
    """FIX-04 Step 1 (OUTSIDE state_dir_lock): query real systemd MainPID + local /proc facts."""
    import n3w_t1_core_updater_systemd as systemd

    self_pid = os.getpid()
    try:
        res = systemd.run_systemctl(["show", "-p", "MainPID", "--value", ipc_unit], timeout_s=5.0, query_runner=query_runner)
    except (subprocess.SubprocessError, OSError) as error:
        raise ledger.BootstrapError("updater_ipc_not_official_instance") from error
    if res.returncode != 0:
        raise ledger.BootstrapError("updater_ipc_not_official_instance")
    pid_raw = res.stdout.strip()
    if ledger._NONNEG_INT.fullmatch(pid_raw) is None or int(pid_raw) != self_pid:
        raise ledger.BootstrapError("updater_ipc_not_official_instance")
    if require_cgroup and not _current_process_cgroup().endswith(f"/{ipc_unit}"):
        raise ledger.BootstrapError("updater_ipc_not_official_instance")
    try:
        start_ticks = _process_start(Path(f"/proc/{self_pid}/stat"), "updater_ipc_not_official_instance")
        fd3 = os.readlink(f"/proc/{self_pid}/fd/3")
        if not (fd3.startswith("socket:[") and fd3.endswith("]")):
            raise ledger.BootstrapError("updater_ipc_not_official_instance")
        with Path("/proc/net/unix").open(encoding="utf-8") as sockets:
            for line in sockets:
                fields = line.split()
                if len(fields) == 8 and fields[7] == str(ipc_socket) and fd3 == f"socket:[{fields[6]}]":
                    break
            else:
                raise ledger.BootstrapError("updater_ipc_not_official_instance")
    except OSError as error:
        raise ledger.BootstrapError("updater_ipc_not_official_instance") from error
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
        raise ledger.BootstrapError("updater_ipc_not_official_instance")
    if require_cgroup and not _current_process_cgroup().endswith(f"/{ipc_unit}"):
        raise ledger.BootstrapError("updater_ipc_not_official_instance")
    try:
        if _process_start(Path(f"/proc/{expected_pid}/stat"), "updater_ipc_not_official_instance") != expected_start_ticks:
            raise ledger.BootstrapError("updater_ipc_not_official_instance")
        if os.readlink(f"/proc/{expected_pid}/fd/3") != expected_fd3_inode:
            raise ledger.BootstrapError("updater_ipc_not_official_instance")
    except OSError as error:
        raise ledger.BootstrapError("updater_ipc_not_official_instance") from error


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
    if ledger._NONNEG_INT.fullmatch(listen_pid) is None or int(listen_pid) != self_pid:
        raise ledger.BootstrapError(
            "updater_ipc_socket_activation_required",
            details={"reason": "listen_pid_mismatch"},
        )
    if listen_fds != "1":
        raise ledger.BootstrapError(
            "updater_ipc_socket_activation_required",
            details={"reason": "listen_fds_invalid"},
        )
    if not _current_process_cgroup().endswith(f"/{ipc_unit}"):
        raise ledger.BootstrapError(
            "updater_ipc_unit_mismatch",
            details={"expected_unit": ipc_unit},
        )
    try:
        _process_start(Path("/proc/self/stat"), "updater_ipc_process_invalid")
        inode = os.readlink("/proc/self/fd/3")
        if not (inode.startswith("socket:[") and inode.endswith("]")):
            raise ledger.BootstrapError(
                "updater_ipc_socket_activation_required",
                details={"reason": "fd3_not_socket"},
            )
        dup_fd = os.dup(3)
        try:
            with socket.socket(fileno=dup_fd) as sock:
                dup_fd = -1
                if sock.family != socket.AF_UNIX:
                    raise ledger.BootstrapError(
                        "updater_ipc_socket_activation_required",
                        details={"reason": "fd3_not_unix"},
                    )
                if sock.getsockopt(socket.SOL_SOCKET, socket.SO_TYPE) != socket.SOCK_STREAM:
                    raise ledger.BootstrapError(
                        "updater_ipc_socket_activation_required",
                        details={"reason": "fd3_not_stream"},
                    )
                if sock.getsockopt(socket.SOL_SOCKET, socket.SO_ACCEPTCONN) != 1:
                    raise ledger.BootstrapError(
                        "updater_ipc_socket_activation_required",
                        details={"reason": "fd3_not_listening"},
                    )
                sock_name = sock.getsockname()
                if isinstance(sock_name, bytes):
                    sock_name = sock_name.decode("utf-8", errors="surrogateescape")
                if sock_name != str(ipc_socket):
                    raise ledger.BootstrapError(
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
            raise ledger.BootstrapError("updater_ipc_listener_mismatch", details={"reason": "socket_path_relative"})
        try:
            sock_stat = ipc_socket.lstat()
        except OSError as error:
            raise ledger.BootstrapError(
                "updater_ipc_listener_mismatch",
                details={"reason": "socket_path_missing", "expected": str(ipc_socket)},
            ) from error
        if (
            stat.S_ISLNK(sock_stat.st_mode)
            or not stat.S_ISSOCK(sock_stat.st_mode)
            or sock_stat.st_uid != os.geteuid()
            or (stat.S_IMODE(sock_stat.st_mode) & 0o002) != 0
        ):
            raise ledger.BootstrapError(
                "updater_ipc_listener_mismatch",
                details={"reason": "socket_path_invalid", "expected": str(ipc_socket)},
            )
        try:
            canonical_socket = ipc_socket.resolve(strict=True)
        except OSError as error:
            raise ledger.BootstrapError(
                "updater_ipc_listener_mismatch",
                details={"reason": "socket_path_unresolvable", "expected": str(ipc_socket)},
            ) from error
        if canonical_socket != ipc_socket:
            raise ledger.BootstrapError(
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
            raise ledger.BootstrapError(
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
            raise ledger.BootstrapError(
                "updater_ipc_listener_mismatch",
                details={
                    "reason": "socket_binding_ambiguous_or_missing",
                    "expected": str(canonical_socket),
                    "bound_count": len(bound_inodes),
                },
            )
    except ledger.BootstrapError:
        raise
    except OSError as error:
        raise ledger.BootstrapError("updater_ipc_socket_activation_required") from error


def _process_start(path: Path, error: str) -> bytes:
    # comm may contain spaces and parentheses. Field 22 is starttime.
    fields = path.read_bytes().rpartition(b") ")[2].split()
    if len(fields) <= 19 or fields[0] == b"Z" or not fields[19].isdigit():
        raise ledger.BootstrapError(error)
    return fields[19]


_SLOT_ACTIONS = frozenset({
    *_GUARD_PROBES, "-h", "--manager-n3l-capability", "--resume-pending",
    "--install-requested", "--serve-ipc", "--product-status", "--product-status-with-history",
    "--product-status-with-media", "--product-status-with-mounts", "--retire-precutover-failure",
})
_SLOT_REQUESTS = frozenset({
    "--issue-prepare-authority", "--issue-install-authority", "--maintenance-submit-approved-release",
    "check-updater-release", "arm-updater-trial", "product-update", "check-candidate-activation",
    "activate-candidate-runtime", "materialize-candidate", "check-signed-release", "materialize-signed-candidate",
})


def main(
    argv: list[str] | None = None,
    *,
    state_root: Path = ledger.STATE_ROOT,
    releases: Path = ledger.RELEASES_ROOT,
    ipc_unit: str = IPC_SERVICE,
    socket_unit: str = IPC_SOCKET_UNIT,
    activate_unit: str = ACTIVATE_SERVICE,
    recovery_unit: str = RECOVERY_SERVICE,
    ipc_socket: Path = IPC_SOCKET,
    manager_uid: int = MANAGER_UID,
) -> int:
    import n3w_t1_core_updater_controller as controller
    import n3w_t1_core_updater_systemd as systemd

    args = sys.argv[1:] if argv is None else argv
    try:
        if args == ["--probe-updater-ipc"]:
            _read_ipc_status(ipc_socket=ipc_socket, manager_uid=manager_uid)
            return 0
        if args == [CHECK_TRIAL_COMMAND]:
            print(json.dumps(controller.check_trial_slot(state_root, releases), sort_keys=True))
            return 0
        if args in ([DELEGATE_ACTIVATE_COMMAND], [DELEGATE_RECOVERY_COMMAND]):
            target_unit = activate_unit if args == [DELEGATE_ACTIVATE_COMMAND] else recovery_unit
            print(json.dumps(controller.delegate_controlled_unit(target_unit), sort_keys=True))
            return 0
        if args in ([ACTIVATE_COMMAND], [RECOVERY_COMMAND], [RESUME_COMMAND]):
            if os.geteuid() != 0:
                raise ledger.BootstrapError("updater_controller_requires_root")
            runtime = systemd.HostRuntime(
                ipc_unit=ipc_unit,
                socket_unit=socket_unit,
                recovery_unit=recovery_unit,
                activate_unit=activate_unit,
                ipc_socket=ipc_socket,
                manager_uid=manager_uid,
            )
            activating = args == [ACTIVATE_COMMAND]
            result = (
                controller.activate_trial(state_root, releases, runtime, expected_unit=activate_unit)
                if activating
                else controller.resume_recovery(
                    state_root, releases, runtime, force=args == [RECOVERY_COMMAND], expected_unit=recovery_unit,
                )
            )
            if result["outcome"] != "DEFERRED_BUSY":
                print(json.dumps(result, sort_keys=True))
            if activating:
                return {"COMMITTED": 0, "ROLLED_BACK": 10}.get(result["outcome"], 1)
            return int(result["outcome"] == "READ_ONLY")
        if args and args[0] not in _SLOT_REQUESTS and (len(args) != 1 or args[0] not in _SLOT_ACTIONS):
            raise ledger.BootstrapError("updater_command_invalid")
        is_ipc = args == ["--serve-ipc"]
        if is_ipc:
            # PROD-FIX-02: Formal socket activation & IPC unit identity verification BEFORE ticket consume.
            _verify_formal_ipc_launch_context(ipc_unit=ipc_unit, ipc_socket=ipc_socket)
        try:
            decision = select_updater_with_context(
                state_root, releases, ipc=is_ipc, lock_timeout_s=2.0 if is_ipc else 0.0,
            )
            path = decision["path"]
        except ledger.StateLockBusy as error:
            if is_ipc:
                raise ledger.BootstrapError("updater_state_lock_busy", details={
                    "wait_ms": getattr(error, "wait_ms", 0),
                    "holder": getattr(error, "holder", "unknown"),
                }) from error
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
                raise ledger.BootstrapError("updater_trial_expired")
        os.execve(sys.executable, exec_argv, env)
    except ledger.BootstrapError as error:
        print(str(error), file=sys.stderr)
        if error.details.get("stage") or error.code in {"updater_terminal_sync_unconfirmed", "updater_state_lock_busy"}:
            print(json.dumps(error.details, default=str), file=sys.stderr)
        return 1
    except OSError:
        print("updater_bootstrap_io_unavailable", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
