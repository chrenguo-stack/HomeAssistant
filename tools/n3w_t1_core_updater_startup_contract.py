"""Shared activation ledgers, binding, durability and short-lock primitives."""

from __future__ import annotations

import fcntl
import hashlib
import json
import math
import os
import re
import stat
import sys
import tempfile
import time
from collections.abc import Callable
from contextlib import contextmanager, suppress
from dataclasses import dataclass
from pathlib import Path
from typing import Any

STATE_ROOT = Path("/var/lib/n3w-t1-core-updater")
RELEASES_ROOT = Path("/opt/n3w-t1-core-updater/releases")
ACTIVATION_RECORD = "updater-activation.json"
ACTIVATION_SCHEMA_V2 = "gh.n3w-t1-core-updater-activation/2"
ACTIVATION_SCHEMA = ACTIVATION_SCHEMA_V2
INSTALLED_RECORD = "updater-installed.json"
INSTALLED_SCHEMA = "gh.n3w-t1-core-updater-installed/1"
TRIAL_AUTHORIZATION_RECORD = "updater-trial-authorization.json"
TRIAL_AUTHORIZATION_SCHEMA = "gh.n3w-t1-core-updater-trial-authorization/1"

# Derived logical states for Option C v2 (never persisted as a separate field).
STATE_NORMAL = "NORMAL"
STATE_PENDING_TRIAL = "PENDING_TRIAL"
STATE_TRIAL_AWAITING_DECISION = "TRIAL_AWAITING_DECISION"

MAX_CONSUMED_AUTHORIZATIONS = 256

_SHA256 = re.compile(r"[a-f0-9]{64}")
_VERSION = re.compile(r"(?:0|[1-9][0-9]*)(?:\.(?:0|[1-9][0-9]*)){2}")
_TX_ID = re.compile(r"[a-zA-Z0-9][a-zA-Z0-9._-]{3,127}")
_NONNEG_INT = re.compile(r"0|[1-9][0-9]*")
_RECORD_LIMIT = 32768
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


def _unique_fields(fields: list[tuple]) -> dict:
    result = {}
    for name, value in fields:
        if name in result:
            raise BootstrapError("updater_activation_duplicate_field")
        result[name] = value
    return result


def lock_state_fd(directory: int, timeout_s: float) -> None:
    """Take the short lock on an open state directory. Closing the fd releases it."""
    start = time.monotonic()
    deadline = start + max(0.0, timeout_s)
    while True:
        try:
            fcntl.flock(directory, fcntl.LOCK_EX | fcntl.LOCK_NB)
            break
        except BlockingIOError as error:
            if timeout_s <= 0.0 or time.monotonic() >= deadline:
                busy = StateLockBusy(*error.args)
                busy.wait_ms = round((time.monotonic() - start) * 1000, 2)
                busy.holder = _holder(os.fstat(directory))
                raise busy from error
            time.sleep(0.01)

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


def _validate_activation_v2(record: dict) -> dict:
    if (
        not isinstance(record, dict) or record.keys() != {"schema", "accepted", "consumed_authorizations", "trial"}
        or record["schema"] != ACTIVATION_SCHEMA_V2
    ):
        raise BootstrapError("updater_activation_record_invalid")
    accepted = Slot.read(record["accepted"])
    consumed = record["consumed_authorizations"]
    if (
        not isinstance(consumed, list)
        or len(consumed) > MAX_CONSUMED_AUTHORIZATIONS
        or any(not isinstance(item, str) for item in consumed)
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
    # Earlier v2 tickets may repeat the same digest. A second authority is invalid.
    if not isinstance(trial, dict) or trial.keys() not in (base_keys, base_keys | {"authorization_file_sha256"}):
        raise BootstrapError("updater_activation_transaction_invalid")
    _validate_tx_id(trial["transaction_id"])
    candidate = Slot.read(trial["candidate"])
    if _version(candidate.version) <= _version(accepted.version):
        raise BootstrapError("updater_activation_transaction_invalid")
    auth_digest = _digest(trial["authorization_sha256"], "updater_authorization_digest_invalid")
    if auth_digest not in consumed or trial.get("authorization_file_sha256", auth_digest) != auth_digest:
        raise BootstrapError("updater_activation_transaction_invalid")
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


def _trusted_wall() -> float:
    """Require plausible civil time even when the host is offline."""
    wall = time.time()
    # Reject clocks before 2024-01-01 UTC or beyond representable civil dates.
    if type(wall) not in (float, int) or not math.isfinite(wall) or not 1704067200 <= wall < 253402300800:
        raise BootstrapError("updater_trial_clock_untrusted")
    return wall


def _bound_grant_expiry(
    directory: int, accepted: Slot, authorization_sha256: str, manifest_sha256: str, *, sync: bool = False,
) -> int:
    """Validate the external grant in place. Only its owner may publish or remove it."""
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
        if sync:
            try:
                os.fsync(stream.fileno())
                os.fsync(directory)
            except OSError as error:
                raise BootstrapError(
                    "updater_persist_failed_file_fsync",
                    details={"file": TRIAL_AUTHORIZATION_RECORD, "stage": "auth_fsync", "errno": error.errno},
                ) from error
    if len(raw) != entry.st_size:
        raise BootstrapError("updater_trial_authorization_invalid")
    try:
        doc = json.loads(raw, object_pairs_hook=_unique_fields)
    except (ValueError, RecursionError) as error:
        raise BootstrapError("updater_trial_authorization_invalid") from error
    base_keys = {"schema", "manifest_sha256", "predecessor_pyz_sha256", "expires_at_unix"}
    if (
        not isinstance(doc, dict)
        or doc.keys() != base_keys
        or doc["schema"] != TRIAL_AUTHORIZATION_SCHEMA
        or type(doc["expires_at_unix"]) is not int
        or not 0 < doc["expires_at_unix"] < 253402300800
    ):
        raise BootstrapError("updater_trial_authorization_invalid")
    _digest(doc["manifest_sha256"], "updater_trial_authorization_invalid")
    _digest(doc["predecessor_pyz_sha256"], "updater_trial_authorization_invalid")
    file_sha = hashlib.sha256(raw).hexdigest()
    if (
        file_sha != authorization_sha256
        or doc["manifest_sha256"] != manifest_sha256
        or doc["predecessor_pyz_sha256"] != accepted.pyz_sha256
    ):
        raise BootstrapError("updater_trial_authorization_mismatch")
    if _trusted_wall() >= doc["expires_at_unix"]:
        raise BootstrapError("updater_trial_authorization_expired")
    return doc["expires_at_unix"]


def _verify_trial_authorization_binding_locked(directory: int, record: dict, accepted: Slot) -> None:
    trial = record["trial"]
    _bound_grant_expiry(directory, accepted, trial["authorization_sha256"], trial["manifest_sha256"])


def derive_logical_state(record: dict) -> str:
    """Derive one of exactly 3 logical states from persisted fields (never stored)."""
    _validate_activation_v2(record)
    trial = record["trial"]
    if trial is None:
        return STATE_NORMAL
    if trial["remaining_attempts"] == 1:
        return STATE_PENDING_TRIAL
    return STATE_TRIAL_AWAITING_DECISION


def _read_activation(directory: int) -> dict | None:
    try:
        os.stat("updater-migration.json", dir_fd=directory, follow_symlinks=False)
    except FileNotFoundError:
        pass
    except OSError as error:
        raise BootstrapError("updater_activation_unavailable") from error
    else:
        raise BootstrapError("updater_guard_selection_unavailable")
    record = _read_record(directory, ACTIVATION_RECORD)
    return None if record is None else _validate_activation_v2(record)


def _write_record_staged(
    root: Path,
    directory: int,
    name: str,
    record: dict,
    *,
    pre_replace_check: Callable[[], None] | None = None,
) -> None:
    """Atomic temp write -> file fsync -> [optional pre_replace_check] -> os.replace -> dir fsync."""
    stage = "prepare"
    temporary = None
    descriptor = -1
    try:
        if not os.path.samestat(os.fstat(directory), root.lstat()):
            raise BootstrapError("updater_activation_directory_changed")
        descriptor, temporary = tempfile.mkstemp(prefix=".updater-activation-", dir=root)
        os.fchmod(descriptor, 0o600)
        stage = "write"
        with os.fdopen(descriptor, "w", encoding="utf-8") as stream:
            descriptor = -1
            json.dump(record, stream, sort_keys=True)
            stream.write("\n")
            stream.flush()
            stage = "file_fsync"
            os.fsync(stream.fileno())
        if pre_replace_check is not None:
            stage = "pre_replace_check"
            pre_replace_check()
        stage = "replace"
        os.replace(Path(temporary).name, name, src_dir_fd=directory, dst_dir_fd=directory)
        temporary = None
        stage = "dir_fsync"
        os.fsync(directory)
    except (OSError, BootstrapError) as error:
        # A domain veto is not a write failure. Preserve an underlying I/O
        # error even if a validator translated it to a domain exception.
        if isinstance(error, BootstrapError):
            if not isinstance(error.__cause__, OSError) or isinstance(error.__cause__, FileNotFoundError):
                raise
            error = error.__cause__
        raise BootstrapError(
            f"updater_persist_failed_{stage}",
            details={"file": name, "stage": stage, "errno": error.errno, "restart_forbidden": True,
                     "transaction_id": (record.get("trial") or {}).get("transaction_id")},
        ) from error
    finally:
        if descriptor >= 0:
            with suppress(OSError):
                os.close(descriptor)
        if temporary is not None:
            with suppress(OSError):
                os.unlink(temporary)


@contextmanager
def writing(tx_id: str):
    """Also bind writes of I and terminal A, which contain no transaction id."""
    try:
        yield
    except BootstrapError as error:
        error.details.update(transaction_id=tx_id)
        raise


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


# IO-B+: the only transaction association is volatile and outlives either oneshot.
# Alternative state roots inject a private sandbox outside the state directory.
def runtime_path(root: Path, name: str, *, create: bool = False) -> Path:
    production = root == STATE_ROOT
    directory = Path("/run/n3w-t1-updater") if production else root.with_name("." + root.name + "-run")
    if create:
        directory.mkdir(mode=0o700, exist_ok=True)
    if directory.is_symlink() or directory.resolve() != directory:
        raise BootstrapError("updater_runtime_path_invalid")
    try:
        entry = directory.lstat()
    except FileNotFoundError:
        if create:
            raise
    else:
        if (not stat.S_ISDIR(entry.st_mode) or stat.S_IMODE(entry.st_mode) != 0o700
                or entry.st_uid != (0 if production else os.getuid())):
            raise BootstrapError("updater_runtime_path_invalid")
    return directory / name


def read_volatile(root: Path, name: str) -> str | None:
    path = runtime_path(root, name)
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    except FileNotFoundError:
        return None
    with os.fdopen(fd, "rb") as stream:
        entry = os.fstat(fd)
        if (not stat.S_ISREG(entry.st_mode) or entry.st_nlink != 1 or stat.S_IMODE(entry.st_mode) != 0o600
                or entry.st_uid != (0 if root == STATE_ROOT else os.getuid()) or not 0 < entry.st_size <= 512):
            raise BootstrapError("updater_runtime_file_invalid")
        raw = stream.read(513)
        if len(raw) != entry.st_size or not raw.isascii():
            raise BootstrapError("updater_runtime_file_invalid")
        return raw.decode("ascii")


def publish_volatile(root: Path, name: str, value: str) -> None:
    path = runtime_path(root, name, create=True)
    fd, temporary = tempfile.mkstemp(dir=path.parent)
    try:
        with os.fdopen(fd, "wb") as stream:
            stream.write(value.encode("ascii"))
        os.replace(temporary, path)
    finally:
        with suppress(OSError):
            os.unlink(temporary)


def binding(record: dict) -> str:
    trial = record["trial"]
    # Recovery shortens the deadline. Keep identity stable through revocation.
    facts = [record["accepted"], trial["candidate"], trial["manifest_sha256"], trial["authorization_sha256"]]
    digest = hashlib.sha256(json.dumps(facts, sort_keys=True).encode()).hexdigest()
    return f'{trial["boot_sha256"]} {trial["transaction_id"]} {digest}'


def credential(record: dict) -> str:
    trial = record["trial"]
    return f'{binding(record)} {trial["deadline_monotonic"]}:{trial["remaining_attempts"]}'


def require_handoff(root: Path, record: dict) -> None:
    if read_volatile(root, "handoff") != credential(record):
        raise BootstrapError("updater_trial_handoff_missing", details={"restart_forbidden": True})


def pending_handoff(root: Path) -> str | None:
    value = read_volatile(root, "handoff")
    if value is None or re.fullmatch(r"rolled [a-f0-9]{64} [a-zA-Z0-9._-]{4,128} [a-f0-9]{64}", value):
        return None
    parts = value.split()
    if len(parts) != 4:
        raise BootstrapError("updater_runtime_file_invalid")
    return parts[1]


def require_settled(root: Path) -> None:
    tx = pending_handoff(root)
    if tx is not None:
        raise BootstrapError("updater_terminal_sync_unconfirmed", details={"transaction_id": tx})


def finish_handoff(root: Path, record: dict, *, rollback: bool = False) -> None:
    """Called under the same short lock only after terminal directory sync."""
    if rollback:
        value = read_volatile(root, "handoff")
        if value and value.startswith(binding(record) + " "):
            publish_volatile(root, "handoff", "rolled " + binding(record))
    else:
        require_handoff(root, record)
        runtime_path(root, "handoff").unlink()


def _holder(entry) -> str:
    # Observe the kernel's actual FLOCK owner without taking any other lock.
    key = f"{os.major(entry.st_dev):02x}:{os.minor(entry.st_dev):02x}:{entry.st_ino}"
    with suppress(OSError, ValueError):
        for line in Path("/proc/locks").read_text().splitlines():
            fields = line.split()
            if len(fields) >= 6 and fields[1] == "FLOCK" and fields[5] == key:
                pid = int(fields[4])
                return f"{pid}:" + Path(f"/proc/{pid}/comm").read_text().strip()
    return "unknown"


def report_contention(root: Path, busy: StateLockBusy | None) -> None:
    # Each timer invocation is a new process. This diagnostic counter never
    # grants permission and never participates in activation or recovery.
    try:
        old = read_volatile(root, "busy")
        if not busy and not old:
            return
        count, total = old.split() if old else ("0", "0")
        if not busy:
            runtime_path(root, "busy").unlink()
            print(f"state_dir_lock recovered rounds={count} total_ms={total}", file=sys.stderr)
            return
        rounds = int(count) + 1
        elapsed = getattr(busy, "wait_ms", 0)
        total = round(float(total) + elapsed, 2)
        publish_volatile(root, "busy", f"{rounds} {total}")
        if rounds == 1 or rounds % 3 == 0:
            level = "WARNING" if rounds >= 3 else "INFO"
            print(level, "DEFERRED_BUSY state_dir_lock busy", f"rounds={rounds} wait_ms={elapsed} total_ms={total}",
                  "holder=" + getattr(busy, "holder", "unknown"), file=sys.stderr)
    except (OSError, ValueError, BootstrapError) as error:
        print("state_dir_lock diagnostic failure", error, busy, file=sys.stderr)
