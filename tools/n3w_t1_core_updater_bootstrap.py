#!/usr/bin/env python3
"""Stable host entry for selecting a verified Updater slot without importing it."""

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
from contextlib import contextmanager
from dataclasses import asdict, dataclass
from pathlib import Path

STATE_ROOT = Path("/var/lib/n3w-t1-core-updater")
RELEASES_ROOT = Path("/opt/n3w-t1-core-updater/releases")
ACTIVATION_RECORD = "updater-activation.json"
ACTIVATION_SCHEMA = "gh.n3w-t1-core-updater-activation/1"
INSTALLED_RECORD = "updater-installed.json"
INSTALLED_SCHEMA = "gh.n3w-t1-core-updater-installed/1"
MIGRATION_RECORD = "updater-migration.json"
MIGRATION_SCHEMA = "gh.n3w-t1-updater-migration/1"
RECOVERY_COMMAND = "--recover-updater"
RESUME_COMMAND = "--resume-updater-recovery"
CHECK_TRIAL_COMMAND = "--check-updater-trial"
ACTIVATE_COMMAND = "--activate-updater-trial"
ACTIVE_PHASES = {"ARMING", "TRIAL", "STARTING", "SWITCHING", "VERIFYING", "COMMITTING", "RESTORING"}
TERMINAL_PHASES = {"COMMITTED", "ROLLED_BACK"}
IPC_SERVICE = "n3w-t1-ha-ota-ipc.service"
IPC_SOCKET = Path("/run/n3w/t1-ota/ha-ota.sock")
MANAGER_UID = 999
_SLOT_GUARDS = ("--check-broker-start", "--check-broker-cert-lifecycle", "--check-application-start")
_GUARD_PROBES = (*_SLOT_GUARDS, "--manager-recovery-capability", "--manager-target-acceptance-capability")
_IDLE_IPC_PHASES = ("DISCOVERED", "COMMITTED", "ROLLED_BACK")
_PUBLIC_ERROR_CODE = re.compile(r"[a-z0-9_]{3,96}")
_STATUS_LABEL = re.compile(r"[A-Z][A-Z0-9_]{0,95}")
_SHA256 = re.compile(r"[a-f0-9]{64}")
_VERSION = re.compile(r"(?:0|[1-9][0-9]*)(?:\.(?:0|[1-9][0-9]*)){2}")
_BOOT_ID = re.compile(rb"[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}")
_RECORD_LIMIT = 8192
_PYZ_LIMIT = 32 * 1024 * 1024


class BootstrapError(RuntimeError):
    """An unavailable or untrusted activation fact."""


class ControllerBusy(BootstrapError):
    """Another controller owns the active switch."""


class StateLockBusy(BlockingIOError):
    """The shared Updater and business state directory is already locked."""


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


def _digest(value: object) -> str:
    if not isinstance(value, str) or _SHA256.fullmatch(value) is None:
        raise BootstrapError("updater_activation_digest_invalid")
    return value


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


_owned_locks: set[int] = set()


def _drop_inherited_locks() -> None:
    # Closing an inherited reference must not unlock the parent's open description.
    while _owned_locks:
        os.close(_owned_locks.pop())


os.register_at_fork(after_in_child=_drop_inherited_locks)


@contextmanager
def _locked_state(root: Path):
    directory = _private_directory(root)
    _owned_locks.add(directory)
    try:
        try:
            fcntl.flock(directory, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError as error:
            raise StateLockBusy(*error.args) from error
        yield directory
    finally:
        if directory in _owned_locks:
            _owned_locks.remove(directory)
            os.close(directory)


@contextmanager
def _controller(root: Path, *, switch: bool = False):
    # The IPC service resolves its slot under the shared state lock during restart.
    directory = _private_directory(root)
    try:
        descriptor = os.open(
            "updater-switch.lock" if switch else "updater-controller.lock", os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW | os.O_NONBLOCK,
            0o600, dir_fd=directory,
        )
        _owned_locks.add(descriptor)
        try:
            entry = os.fstat(descriptor)
            if (
                not stat.S_ISREG(entry.st_mode) or stat.S_IMODE(entry.st_mode) != 0o600
                or entry.st_uid != os.geteuid() or entry.st_nlink != 1
            ):
                raise BootstrapError("updater_controller_lock_invalid")
            try:
                fcntl.flock(descriptor, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError as error:
                raise ControllerBusy("updater_controller_busy") from error
            yield
        finally:
            if descriptor in _owned_locks:
                _owned_locks.remove(descriptor)
                os.close(descriptor)
    finally:
        os.close(directory)


@contextmanager
def registered_maintenance_idle(host_root: Path):
    """Honor the separate lock and durable registry used by the R10 maintenance executor."""
    from n3w_t1_maintenance_transaction import ACTIVE_STATES, MaintenanceTransactionError, TransactionStore

    root = host_root / "var/lib/n3w-t1-maintenance"
    try:
        directory = _private_directory(root)
    except FileNotFoundError:
        if os.path.lexists(root):
            raise BootstrapError("updater_registered_maintenance_invalid") from None
        yield
        return
    try:
        descriptor = os.open(
            ".maintenance.lock", os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW | os.O_NONBLOCK, 0o600, dir_fd=directory,
        )
        _owned_locks.add(descriptor)
        try:
            entry = os.fstat(descriptor)
            if (
                not stat.S_ISREG(entry.st_mode) or stat.S_IMODE(entry.st_mode) != 0o600
                or entry.st_uid != 0 or entry.st_gid != 0 or entry.st_nlink != 1
            ):
                raise BootstrapError("updater_registered_maintenance_invalid")
            try:
                fcntl.flock(descriptor, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError as error:
                raise BootstrapError("updater_registered_maintenance_busy") from error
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
            yield
        finally:
            if descriptor in _owned_locks:
                _owned_locks.remove(descriptor)
                os.close(descriptor)
    finally:
        os.close(directory)


def _read_record(directory: int, name: str) -> dict | None:
    flags = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK
    try:
        descriptor = os.open(name, flags, dir_fd=directory)
    except FileNotFoundError:
        return None
    with os.fdopen(descriptor, "rb") as stream:
        entry = os.fstat(stream.fileno())
        if (
            not stat.S_ISREG(entry.st_mode) or stat.S_IMODE(entry.st_mode) != 0o600
            or entry.st_uid != os.geteuid() or entry.st_nlink != 1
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


def _read_activation(directory: int) -> dict | None:
    record = _read_record(directory, ACTIVATION_RECORD)
    if record is None:
        return None
    if (
        record.keys() != {"schema", "phase", "accepted", "transaction"}
        or record["schema"] != ACTIVATION_SCHEMA
        or not isinstance(record["phase"], str)
        or record["phase"] not in ACTIVE_PHASES | TERMINAL_PHASES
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
        type(tx["deadline_monotonic"]) is not int or tx["deadline_monotonic"] <= 0
        or (record["phase"] == "COMMITTED") != (candidate == accepted)
        or (record["phase"] != "COMMITTED" and _version(candidate.version) <= _version(accepted.version))
    ):
        raise BootstrapError("updater_activation_transaction_invalid")
    for name in ("authorization_sha256", "manifest_sha256", "boot_sha256"):
        _digest(tx[name])
    return record


def _business_releases() -> Path:
    # Never derive the trusted program directory from a mutable state record.
    return RELEASES_ROOT


def require_updater_idle(root: Path) -> None:
    """Called with the existing host lock before allowing a new business write."""
    directory = _private_directory(root)
    try:
        record = _read_activation(directory)
        if record is not None:
            if record["phase"] in ACTIVE_PHASES:
                raise BootstrapError("updater_maintenance_active")
            _validated_installation(directory, record)
            _require_accepted_program(_business_releases(), record)
    finally:
        os.close(directory)


def _verified_pyz(releases: Path, slot: Slot) -> Path:
    path = releases / slot.version / "ha-recovery.pyz"
    if path.resolve(strict=True) != path:
        raise BootstrapError("updater_slot_path_invalid")
    for directory in (releases, path.parent):
        entry = directory.lstat()
        if not stat.S_ISDIR(entry.st_mode) or entry.st_uid != os.geteuid() or entry.st_mode & 0o022:
            raise BootstrapError("updater_slot_path_invalid")
    descriptor = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(descriptor, "rb") as stream:
        entry = os.fstat(stream.fileno())
        if (
            not stat.S_ISREG(entry.st_mode) or entry.st_uid != os.geteuid()
            or entry.st_mode & 0o022 or not 0 < entry.st_size <= _PYZ_LIMIT
        ):
            raise BootstrapError("updater_slot_file_invalid")
        raw = stream.read(_PYZ_LIMIT + 1)
    if len(raw) != entry.st_size or hashlib.sha256(raw).hexdigest() != slot.pyz_sha256:
        raise BootstrapError("updater_slot_digest_mismatch")
    return path


def _require_accepted_program(releases: Path, record: dict) -> None:
    try:
        _verified_pyz(releases, Slot.read(record["accepted"]))
    except FileNotFoundError as error:
        raise BootstrapError("updater_accepted_program_missing") from error
    except (OSError, RuntimeError) as error:
        if isinstance(error, BootstrapError) and str(error) == "updater_slot_digest_mismatch":
            raise BootstrapError("updater_accepted_program_digest_mismatch") from error
        raise BootstrapError("updater_accepted_program_unreadable") from error


def _boot_sha256() -> str:
    value = Path("/proc/sys/kernel/random/boot_id").read_bytes().strip()
    if _BOOT_ID.fullmatch(value) is None:
        raise BootstrapError("updater_boot_identity_unavailable")
    return hashlib.sha256(value).hexdigest()


def _write_record(root: Path, directory: int, name: str, record: dict) -> None:
    if not os.path.samestat(os.fstat(directory), root.lstat()):
        raise BootstrapError("updater_activation_directory_changed")
    descriptor, temporary = tempfile.mkstemp(prefix=".updater-activation-", dir=root)
    try:
        with os.fdopen(descriptor, "w", encoding="utf-8") as stream:
            json.dump(record, stream, sort_keys=True)
            stream.write("\n")
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(Path(temporary).name, name, src_dir_fd=directory, dst_dir_fd=directory)
        os.fsync(directory)
    finally:
        Path(temporary).unlink(missing_ok=True)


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
    phase, tx = record["phase"], record["transaction"]
    target = Slot.read(tx["candidate"]) if tx is not None else None
    installed = _read_installed(
        directory, Slot.read(record["accepted"]),
        alternate=target if phase in {"COMMITTING", "RESTORING"} else None,
    )
    if target is not None:
        water = _version(installed["highest_accepted_version"])
        if water > _version(target.version) or (
            phase != "ARMING" and not repairing and installed["highest_accepted_version"] != target.version
        ):
            raise BootstrapError("updater_trial_watermark_not_durable")
        # A terminal rename may be visible after its directory sync failed or was interrupted.
        if phase in TERMINAL_PHASES:
            os.fsync(directory)
    return installed


def _raise_watermark(root: Path, directory: int, installed: dict, target: Slot) -> None:
    if _version(installed["highest_accepted_version"]) < _version(target.version):
        _write_record(root, directory, INSTALLED_RECORD, {**installed, "highest_accepted_version": target.version})


def read_accepted_slot(state_root: Path, releases: Path) -> tuple[Slot, Path]:
    """Inspect the selected predecessor while the maintenance caller holds the host lock."""
    directory = _private_directory(state_root)
    try:
        record = _read_activation(directory)
        if record is None or record["phase"] not in TERMINAL_PHASES:
            raise BootstrapError("updater_accepted_slot_unavailable")
        accepted = Slot.read(record["accepted"])
        _validated_installation(directory, record)
        return accepted, _verified_pyz(releases, accepted)
    finally:
        os.close(directory)


def arm_prepared_trial(
    root: Path, releases: Path, accepted: Slot, target: Slot, *,
    authorization_sha256: str, manifest_sha256: str, expires_at_unix: int,
) -> None:
    """Persist the consumed version and recovery responsibility before enabling a trial."""
    directory = _private_directory(root)
    try:
        record = _read_activation(directory)
        if record is None or record["phase"] not in TERMINAL_PHASES or Slot.read(record["accepted"]) != accepted:
            raise BootstrapError("updater_accepted_slot_unavailable")
        installed = _validated_installation(directory, record)
        if _version(target.version) <= _version(installed["highest_accepted_version"]):
            raise BootstrapError("updater_release_replay_or_downgrade")
        _verified_pyz(releases, accepted)
        _verified_pyz(releases, target)
        lifetime = min(300, expires_at_unix - time.time())
        if lifetime < 1:
            raise BootstrapError("updater_trial_authorization_expired")
        trial = {
            **record,
            "phase": "ARMING",
            "transaction": {
                "candidate": {"version": target.version, "pyz_sha256": target.pyz_sha256},
                "authorization_sha256": _digest(authorization_sha256),
                "manifest_sha256": _digest(manifest_sha256),
                "boot_sha256": _boot_sha256(),
                "deadline_monotonic": int(time.monotonic() + lifetime),
            },
        }
        _write_record(root, directory, ACTIVATION_RECORD, trial)
        _raise_watermark(root, directory, installed, target)
        _write_record(root, directory, ACTIVATION_RECORD, {**trial, "phase": "TRIAL"})
    finally:
        os.close(directory)


def _switch_held(root: Path) -> bool:
    try:
        with _controller(root, switch=True):
            return False
    except ControllerBusy:
        return True


def select_updater(
    state_root: Path, releases: Path, *, restore: bool = False,
    ipc: bool = False, boot_sha256: str | None = None, now: int | None = None,
) -> tuple[Path, str]:
    """Select the accepted slot and record unfinished rollback when a trial cannot continue."""
    with _locked_state(state_root) as directory:
        record = _required_activation(directory)
        phase = record["phase"]
        restoring = phase in ACTIVE_PHASES - {"RESTORING"} and (
            restore or phase == "ARMING" or not _trial_live(record, boot_sha256, now)
        )
        installed = _validated_installation(directory, record, repairing=restoring)
        predecessor = _verified_pyz(releases, Slot.read(record["accepted"]))
        if restoring:
            _mark_restoring(state_root, directory, record, installed)
            return predecessor, "RESTORING"
        if ipc and phase == "SWITCHING":
            target = Slot.read(record["transaction"]["candidate"])
            if _switch_held(state_root):
                path = _verified_pyz(releases, target)
                if _switch_held(state_root) and _trial_live(record, boot_sha256, now):
                    _write_record(state_root, directory, ACTIVATION_RECORD, {**record, "phase": "VERIFYING"})
                    if _switch_held(state_root):
                        return path, "VERIFYING"
            _mark_restoring(state_root, directory, record, installed)
            return predecessor, "RESTORING"
        return predecessor, phase


def _select_guard_slot_while_locked(state_root: Path, releases: Path) -> Path:
    # A business transaction can synchronously invoke systemd while holding the state lock.
    # Resolve only an already accepted slot, without taking over a trial or recovery.
    directory = _private_directory(state_root)
    try:
        migration = _read_record(directory, MIGRATION_RECORD)
        if migration is not None and (migration.get("schema"), migration.get("phase")) != (MIGRATION_SCHEMA, "COMMITTED"):
            raise BootstrapError("updater_guard_selection_unavailable")
        record = _required_activation(directory)
        if record["phase"] not in TERMINAL_PHASES:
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


def _trial_live(record: dict, boot: str | None = None, now: int | None = None) -> bool:
    tx = record["transaction"]
    return (
        (boot if boot is not None else _boot_sha256()) == tx["boot_sha256"]
        and (now if now is not None else time.monotonic()) < tx["deadline_monotonic"]
    )


def _mark_restoring(root: Path, directory: int, record: dict, installed: dict) -> dict:
    _raise_watermark(root, directory, installed, Slot.read(record["transaction"]["candidate"]))
    record = {**record, "phase": "RESTORING"}
    _write_record(root, directory, ACTIVATION_RECORD, record)
    return record


def _require_trial(directory: int, record: dict, phase: str) -> dict:
    if record["phase"] != phase:
        raise BootstrapError("updater_trial_not_armed" if phase == "TRIAL" else "updater_trial_state_changed")
    if not _trial_live(record):
        raise BootstrapError("updater_trial_expired")
    return _validated_installation(directory, record)


def check_trial_slot(state_root: Path, releases: Path) -> dict:
    """Check that the armed candidate is eligible to start without launching it."""
    with _locked_state(state_root) as directory:
        record = _required_activation(directory)
        _require_trial(directory, record, "TRIAL")
        target = Slot.read(record["transaction"]["candidate"])
        _verified_pyz(releases, target)
        return {"phase": "TRIAL", "updater_version": target.version, "updater_pyz_sha256": target.pyz_sha256}


def _read_ipc_status() -> None:
    if os.geteuid() != MANAGER_UID:
        raise BootstrapError("updater_ipc_probe_uid_invalid")
    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as client:
        client.settimeout(2.0)
        client.connect(str(IPC_SOCKET))
        client.sendall(b'{"schema":"gh.n3w-t1-ha-ota-ipc-request/1","operation":"status"}\n')
        client.shutdown(socket.SHUT_WR)
        with client.makefile("rb") as response:
            raw = response.read(_RECORD_LIMIT + 1)
    try:
        status = json.loads(raw, object_pairs_hook=_unique_fields)
    except (ValueError, RecursionError) as error:
        raise BootstrapError("updater_ipc_status_invalid") from error
    if (
        len(raw) > _RECORD_LIMIT or not raw.endswith(b"\n")
        or not isinstance(status, dict)
        or status.keys() != {"schema", "accepted", "code", "phase", "progress_percent", "error_code"}
        or status["schema"] != "gh.n3w-t1-ha-ota-ipc-response/1"
        or status["accepted"] is not True or status["code"] != "status"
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
        not isinstance(component, dict) or component.get("recovery_required") is not False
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


class HostRuntime:
    """Check the installed commands and the live systemd socket without granting write access."""

    @staticmethod
    def _run(command: tuple, *, timeout: int = 6, **options) -> bytes:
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
        for action, expected in (
            ("--manager-recovery-capability", b"MANAGER_RECOVERY_GUARD_V2"),
            ("--manager-target-acceptance-capability", b"MANAGER_TARGET_ACCEPTANCE_V1"),
        ):
            if self._run((*command, action)) != expected:
                raise BootstrapError("updater_slot_capability_mismatch")
        try:
            status = json.loads(self._run((*command, "--product-status")), object_pairs_hook=_unique_fields)
        except (ValueError, RecursionError) as error:
            raise BootstrapError("updater_slot_business_status_invalid") from error
        if (
            not isinstance(status, dict) or status.get("schema") != "gh.n3w-t1-ota-status/1"
            or status.get("transaction_state_available") is not True or "active_component" not in status
            or status["active_component"] is not None
            or not isinstance(status.get("components"), dict)
            or status["components"].keys() != {"manager", "homeassistant", "broker"}
            or any(
                not _valid_idle_component(name, component) for name, component in status["components"].items()
            )
        ):
            raise BootstrapError("updater_slot_business_status_invalid")
        for action in _SLOT_GUARDS:
            self._run((*command, action))
        return {
            name: {key: component[key] for key in ("transaction_status", "phase", "media_state", "recovery_required")}
            for name, component in status["components"].items()
        }

    def restart_ipc(self) -> None:
        self._run(("/usr/bin/systemctl", "start", "n3w-t1-ha-ota-ipc.socket"), timeout=12)
        self._run(("/usr/bin/systemctl", "restart", IPC_SERVICE), timeout=20)

    def _running_identity(self, path: Path) -> tuple[int, bytes]:
        pid = self._run(("/usr/bin/systemctl", "show", "-p", "MainPID", "--value", IPC_SERVICE))
        if re.fullmatch(rb"[1-9][0-9]*", pid) is None:
            raise BootstrapError("updater_ipc_process_missing")
        proc = Path("/proc") / pid.decode("ascii")
        expected = (os.fsencode(sys.executable), b"-I", os.fsencode(path), b"--serve-ipc", b"")
        if not os.path.samefile(proc / "exe", sys.executable) or (proc / "cmdline").read_bytes().split(b"\0") != list(expected):
            raise BootstrapError("updater_ipc_process_mismatch")
        inode = os.readlink(proc / "fd/3")
        with Path("/proc/net/unix").open(encoding="utf-8") as sockets:
            for line in sockets:
                fields = line.split()
                if len(fields) == 8 and fields[7] == str(IPC_SOCKET) and inode == f"socket:[{fields[6]}]":
                    break
            else:
                raise BootstrapError("updater_ipc_listener_mismatch")
        fields = (proc / "stat").read_bytes().rpartition(b") ")[2].split()
        if len(fields) <= 19 or not fields[19].isdigit():
            raise BootstrapError("updater_ipc_process_invalid")
        start_time = fields[19]
        return int(pid), start_time

    def verify_ipc(self, path: Path) -> tuple[int, bytes]:
        deadline = time.monotonic() + 10
        while True:
            try:
                identity = self._running_identity(path)
                self._run(
                    (sys.executable, "-I", os.path.abspath(sys.argv[0]), "--probe-updater-ipc"),
                    timeout=4, user=MANAGER_UID, group=MANAGER_UID, extra_groups=(),
                )
                self.require_same_process(path, identity)
                return identity
            except (OSError, BootstrapError) as error:
                if time.monotonic() >= deadline:
                    raise BootstrapError("updater_ipc_health_unverified") from error
                time.sleep(0.2)

    def require_same_process(self, path: Path, identity: tuple[int, bytes]) -> None:
        if self._running_identity(path) != identity:
            raise BootstrapError("updater_ipc_process_changed")


def _finish_recovery(root: Path, releases: Path, runtime: HostRuntime, *, force: bool = False) -> str:
    with _locked_state(root) as directory:
        record = _required_activation(directory)
        phase = record["phase"]
        pending = phase in TERMINAL_PHASES or (phase == "TRIAL" and not force and _trial_live(record))
        installed = _validated_installation(directory, record, repairing=not pending)
        if pending:
            return phase
        if phase != "RESTORING":
            record = _mark_restoring(root, directory, record, installed)
        else:
            _raise_watermark(root, directory, installed, Slot.read(record["transaction"]["candidate"]))
        accepted = Slot.read(record["accepted"])
        path = _verified_pyz(releases, accepted)
    runtime.restart_ipc()
    runtime.verify_slot(path)
    identity = runtime.verify_ipc(path)
    with _locked_state(root) as directory:
        if _required_activation(directory) != record:
            raise BootstrapError("updater_trial_state_changed")
        _write_installed_slot(root, directory, record, accepted)
        runtime.require_same_process(_verified_pyz(releases, accepted), identity)
        _write_record(root, directory, ACTIVATION_RECORD, {**record, "phase": "ROLLED_BACK"})
    return "ROLLED_BACK"


def _write_installed_slot(root: Path, directory: int, record: dict, slot: Slot) -> None:
    installed = _validated_installation(directory, record)
    _write_record(root, directory, INSTALLED_RECORD, {
        **installed, "updater_version": slot.version, "updater_pyz_sha256": slot.pyz_sha256,
    })


def activate_trial(root: Path, releases: Path, runtime: HostRuntime, *, host_root: Path = Path("/")) -> dict:
    """Claim once, test and hand off IPC, and leave any failed trial to the stable recovery path."""
    with _controller(root), registered_maintenance_idle(host_root):
        with _locked_state(root) as directory:
            record = _required_activation(directory)
            _require_trial(directory, record, "TRIAL")
            previous = _verified_pyz(releases, Slot.read(record["accepted"]))
            target = Slot.read(record["transaction"]["candidate"])
            record = {**record, "phase": "STARTING"}
            _write_record(root, directory, ACTIVATION_RECORD, record)
        try:
            path = _verified_pyz(releases, target)
            if runtime.verify_slot(path) != runtime.verify_slot(previous):
                raise BootstrapError("updater_slot_business_status_changed")
            with _controller(root, switch=True):
                with _locked_state(root) as directory:
                    if _required_activation(directory) != record:
                        raise BootstrapError("updater_trial_state_changed")
                    _require_trial(directory, record, "STARTING")
                    _verified_pyz(releases, target)
                    record = {**record, "phase": "SWITCHING"}
                    _write_record(root, directory, ACTIVATION_RECORD, record)
                runtime.restart_ipc()
                identity = runtime.verify_ipc(path)
                with _locked_state(root) as directory:
                    record = {**record, "phase": "VERIFYING"}
                    if _required_activation(directory) != record:
                        raise BootstrapError("updater_trial_state_changed")
                    _require_trial(directory, record, "VERIFYING")
                    runtime.require_same_process(_verified_pyz(releases, target), identity)
                    _require_trial(directory, record, "VERIFYING")
                    record = {**record, "phase": "COMMITTING"}
                    _write_record(root, directory, ACTIVATION_RECORD, record)
                    _write_installed_slot(root, directory, record, target)
                    runtime.require_same_process(_verified_pyz(releases, target), identity)
                    _require_trial(directory, record, "COMMITTING")
                    _write_record(root, directory, ACTIVATION_RECORD, {
                        **record, "phase": "COMMITTED", "accepted": asdict(target),
                    })
        except (OSError, BootstrapError):
            phase = _finish_recovery(root, releases, runtime, force=True)
            return {"phase": phase, "recovery_required": phase in ACTIVE_PHASES}
    return {"phase": "COMMITTED", "recovery_required": False}


def resume_recovery(root: Path, releases: Path, runtime: HostRuntime, *, force: bool = False) -> dict:
    with _controller(root):
        phase = _finish_recovery(root, releases, runtime, force=force)
        if phase in TERMINAL_PHASES:
            with _locked_state(root) as directory:
                record = _required_activation(directory)
                if record["phase"] != phase:
                    raise BootstrapError("updater_trial_state_changed")
                try:
                    _require_accepted_program(releases, record)
                except BootstrapError as error:
                    return {"phase": phase, "recovery_required": True, "reason": str(error)}
    return {"phase": phase, "recovery_required": phase in ACTIVE_PHASES}


def _exec_if_candidate(root: Path, releases: Path, path: Path, args: list[str]) -> None:
    # A second IPC invocation in VERIFYING selects the predecessor, never the trial.
    with _locked_state(root) as directory:
        record = _required_activation(directory)
        if path == _verified_pyz(releases, Slot.read(record["accepted"])):
            return
        _require_trial(directory, record, "VERIFYING")
        if path != _verified_pyz(releases, Slot.read(record["transaction"]["candidate"])) or not _switch_held(root):
            raise BootstrapError("updater_switch_lost")
        os.execv(sys.executable, (sys.executable, "-I", str(path), *args))
        raise BootstrapError("updater_exec_returned")


def main(
    argv: list[str] | None = None, *, state_root: Path = STATE_ROOT, releases: Path = RELEASES_ROOT,
) -> int:
    args = sys.argv[1:] if argv is None else argv
    try:
        if args == ["--probe-updater-ipc"]:
            _read_ipc_status()
            return 0
        if args == [CHECK_TRIAL_COMMAND]:
            print(json.dumps(check_trial_slot(state_root, releases), sort_keys=True))
            return 0
        if args in ([ACTIVATE_COMMAND], [RECOVERY_COMMAND], [RESUME_COMMAND]):
            if os.geteuid() != 0:
                raise BootstrapError("updater_controller_requires_root")
            runtime = HostRuntime()
            activating = args == [ACTIVATE_COMMAND]
            result = (
                activate_trial(state_root, releases, runtime) if activating
                else resume_recovery(state_root, releases, runtime, force=args == [RECOVERY_COMMAND])
            )
            print(json.dumps(result, sort_keys=True))
            return int("reason" in result or (activating and result["phase"] != "COMMITTED"))
        try:
            path, phase = select_updater(state_root, releases, ipc=args == ["--serve-ipc"])
            if args == ["--serve-ipc"] and phase == "VERIFYING":
                _exec_if_candidate(state_root, releases, path, args)
        except StateLockBusy:
            if len(args) != 1 or args[0] not in _GUARD_PROBES:
                raise
            path = _select_guard_slot_while_locked(state_root, releases)
        os.execv(sys.executable, (sys.executable, "-I", str(path), *args))
    except BootstrapError as error:
        print(str(error), file=sys.stderr)
        return 1
    except OSError:
        print("updater_bootstrap_io_unavailable", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
