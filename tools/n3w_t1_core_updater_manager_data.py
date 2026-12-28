from __future__ import annotations

import fcntl
import os
import re
import shutil
import stat
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any

from n3w_t1_core_updater_broker_backup import _exchange_directories
from n3w_t1_core_updater_common import IMAGE_ID
from n3w_t1_core_updater_ha_backup import (
    BACKUP_METADATA_MAX_BYTES,
    DEFAULT_SYSTEM_ROOT_KEY,
    ProtectedHaDataBackup,
    backup_record_from_document,
)
from n3w_t1_core_updater_v2_common import SHA256, TERMINAL_TX_V2, UpdaterV2Error, canonical, sha256_bytes, sha256_file

DIRECTORY_FLAGS = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
DATA_SCHEMA = "gh.n3w-t1-manager-recovery-data/1"
MANAGER_RECOVERY_GUARD = "MANAGER_RECOVERY_GUARD_V2"
MANAGER_TARGET_ACCEPTANCE_CAPABILITY = "MANAGER_TARGET_ACCEPTANCE_V1"
DATA_ROLES = {"manager", "n3w"}
N3L_SCHEMA = "gh.n3w-t1-manager-recovery-data/2"
N3L_CAPABILITY = "MANAGER_N3L_RECOVERY_V1"
ROLES_BY_SCHEMA = {DATA_SCHEMA: DATA_ROLES, N3L_SCHEMA: DATA_ROLES | {"n3l"}}
DATABASE_SUFFIXES = {".db", ".sqlite", ".sqlite3"}
SIDECARS = ("-wal", "-journal", "-shm")


def _identity(path: Path) -> list[int]:
    metadata = path.lstat()
    if not stat.S_ISDIR(metadata.st_mode) or path.resolve(strict=True) != path:
        raise UpdaterV2Error("manager_data_directory_invalid")
    return [metadata.st_dev, metadata.st_ino]


def _valid_identity(identity: Any) -> bool:
    return (isinstance(identity, list) and len(identity) == 2
            and all(type(value) is int for value in identity) and identity[0] >= 0 and identity[1] > 0)


def validate_manager_data(tx: dict[str, Any]) -> dict[str, Any]:
    data = tx.get("manager_data")
    if not isinstance(data, dict) or not isinstance(data.get("schema"), str) or tx.get("component") != "manager":
        raise UpdaterV2Error("manager_data_transaction_invalid")
    roles = ROLES_BY_SCHEMA.get(data["schema"])
    roots = data.get("roots")
    if (not isinstance(roots, dict) or roots.keys() != roles
        or not all(_valid_identity(identity) for identity in roots.values())
        or type(data.get("target_writes_possible")) is not bool or not isinstance(data.get("capacity"), list)):
        raise UpdaterV2Error("manager_data_transaction_invalid")
    if "backups" in data or data["target_writes_possible"]:
        backups = data.get("backups")
        if not isinstance(backups, dict) or backups.keys() != roles:
            raise UpdaterV2Error("manager_backup_incomplete")
        if "n3l" in roles:
            digest = data.get("n3l_database_sha256")
            if not isinstance(digest, str) or SHA256.fullmatch(digest) is None:
                raise UpdaterV2Error("manager_n3l_receipt_invalid")
        for receipt in backups.values():
            if (not isinstance(receipt, dict) or type(receipt.get("restore_stage_bytes")) is not int
                or receipt["restore_stage_bytes"] <= 0):
                raise UpdaterV2Error("manager_backup_receipt_invalid")
            backup_record_from_document(receipt.get("archive"))
    steps = data.get("restore", {})
    if not isinstance(steps, dict) or not steps.keys() <= roles:
        raise UpdaterV2Error("manager_restore_progress_invalid")
    for role, step in steps.items():
        if (not isinstance(step, dict) or step.get("step") not in {"STAGED", "PUBLISHED"}
            or not _valid_identity(step.get("identity")) or step["identity"][0] != roots[role][0]
            or step["identity"] == roots[role]):
            raise UpdaterV2Error("manager_restore_progress_invalid")
    if "target_acceptance" in data:
        target = data["target_acceptance"]
        if (not isinstance(target, dict)
            or target.keys() != {"boot", "max_attempts", "retry_seconds", "attempts", "next_attempt_at_unix",
                                 "verdict", "reason"}
            or not isinstance(target.get("boot"), str)
            or SHA256.fullmatch(target["boot"]) is None
            or not all(type(target.get(key)) is int for key in (
                "attempts", "max_attempts", "retry_seconds", "next_attempt_at_unix",
            ))
            or not 0 <= target["attempts"] <= target["max_attempts"]
            or not 1 <= target["max_attempts"] <= 10 or not 1 <= target["retry_seconds"] <= 3600
            or target["next_attempt_at_unix"] < 0
            or target.get("verdict") not in ("PASS", "PROVEN_FAIL", "EVIDENCE_UNAVAILABLE")
            or not data["target_writes_possible"]
            or (target["attempts"] == 0) != (target["next_attempt_at_unix"] == 0)):
            raise UpdaterV2Error("manager_target_acceptance_progress_invalid")
        if target["verdict"] == "PASS":
            if target["reason"] is not None or tx.get("status") != "COMMITTED" or not target["attempts"]:
                raise UpdaterV2Error("manager_target_acceptance_progress_invalid")
        elif (not isinstance(target.get("reason"), str)
              or re.fullmatch(r"[A-Za-z0-9_:]{1,180}", target["reason"]) is None
              or tx.get("status") == "COMMITTED"):
            raise UpdaterV2Error("manager_target_acceptance_progress_invalid")
        if tx.get("phase") == "VERIFYING" and (
            tx.get("status") != "APPLYING" or steps or target["verdict"] != "EVIDENCE_UNAVAILABLE"
        ):
            raise UpdaterV2Error("manager_target_acceptance_progress_invalid")
    if tx.get("phase") == "PREDECESSOR_HEALTH_PENDING":
        start_boot = data.get("predecessor_start_boot")
        if (not isinstance(start_boot, str) or SHA256.fullmatch(start_boot) is None
            or (data["target_writes_possible"] and any(
                steps.get(role, {}).get("step") != "PUBLISHED" for role in roles
            ))):
            raise UpdaterV2Error("manager_predecessor_health_progress_invalid")
    return data


def _reject_nested_mounts(root: Path) -> None:
    # A bind mount can have the same st_dev as its parent and still prevent a safe exchange.
    with Path("/proc/self/mountinfo").open(encoding="utf-8") as mounts:
        for row in mounts:
            mount = re.sub(r"\\([0-7]{3})", lambda match: chr(int(match[1], 8)), row.split()[4])
            if Path(mount).is_relative_to(root):
                raise UpdaterV2Error("manager_data_nested_mount_unsupported")


@contextmanager
def _private_dir(path: Path, *, create: bool = False) -> Iterator[int]:
    if create:
        path.mkdir(mode=0o700)
    descriptor = os.open(path, DIRECTORY_FLAGS)
    try:
        metadata = os.fstat(descriptor)
        if metadata.st_uid != os.getuid() or stat.S_IMODE(metadata.st_mode) != 0o700:
            raise UpdaterV2Error("manager_recovery_directory_not_private")
        yield descriptor
    finally:
        os.close(descriptor)


def _tree(root: Path) -> tuple[list[Path], list[int]]:
    device, _ = _identity(root)
    _reject_nested_mounts(root)
    files = []
    sizes = [0]  # Root directory.
    for directory, names, entries in os.walk(root, followlinks=False, onerror=_raise):
        for name in names + entries:
            path = Path(directory) / name
            metadata = path.lstat()
            if metadata.st_dev != device:
                raise UpdaterV2Error("manager_data_filesystem_changed")
            if stat.S_ISDIR(metadata.st_mode):
                sizes.append(0)
            elif stat.S_ISREG(metadata.st_mode) and metadata.st_nlink == 1:
                files.append(path)
                sizes.append(metadata.st_size)
            else:
                raise UpdaterV2Error("manager_data_entry_unsupported")
    return files, sizes


def _raise(error: OSError) -> None:
    raise error


def _databases(files: list[Path]) -> list[Path]:
    databases = {path for path in files if path.suffix in DATABASE_SUFFIXES}
    for path in files:
        for suffix in SIDECARS:
            if path.name.endswith(suffix):
                main = path.with_name(path.name.removesuffix(suffix))
                if main.suffix in DATABASE_SUFFIXES and main not in databases:
                    raise UpdaterV2Error("manager_data_orphan_sqlite_sidecar")
    return sorted(databases)


def _round_bytes(count: int, block: int) -> int:
    return ((count + block - 1) // block) * block


def _block_size(path: Path) -> int:
    return os.statvfs(path).f_frsize


def _restore_bytes(sizes: list[int], block: int) -> int:
    # Count allocated payload and a directory-entry block for each member.
    return sum(block + _round_bytes(count, block) for count in sizes) + block


def _sqlite_verification_bytes(database: Path, block: int) -> int:
    # SQLite may replay WAL into the private verification copy and create a journal.
    companions = [database.with_name(database.name + suffix) for suffix in SIDECARS]
    if not any(path.exists() for path in companions):
        return 0
    payload = sum(_round_bytes(path.stat().st_size, block)
                  for path in [database, *companions] if path.exists())
    return payload * 3 + 16 * block


def _available_bytes(path: Path) -> int:
    info = os.statvfs(path)
    return info.f_bavail * info.f_frsize


def _capacity(path: Path, operation: str, role: str, required: int,
              record: Callable[[dict[str, Any]], None]) -> dict[str, Any]:
    available = _available_bytes(path)
    event = {
        "operation": operation, "role": role, "required_bytes": required, "available_bytes_before": available,
        "capacity_pass": available >= required, "actual_written_bytes": None, "available_bytes_after": None,
    }
    record(event)
    if not event["capacity_pass"]:
        raise UpdaterV2Error(f"manager_{operation}_space_insufficient")
    return event


class _ProtectedManagerRoot(ProtectedHaDataBackup):
    def __init__(self, root: Path, work: Path, key: Path, role: str, record_capacity):
        super().__init__(ha_data_root=root, work_root=work, system_root_key=key)
        self.role = role
        self.record_capacity = record_capacity

    def _validate_source_tree(self) -> None:
        _tree(self.ha_data_root)

    def _verify_sqlite(self, data_root: Path) -> None:
        files, _ = _tree(data_root)
        for database in _databases(files):
            required = _sqlite_verification_bytes(database, _block_size(self.work_root))
            if required:
                _capacity(self.work_root, "sqlite_verification", self.role, required, self.record_capacity)
            self._verify_database(database)


def _n3l_database_digest(root: Path) -> str:
    # Both databases contain monotonic state. Include uncheckpointed WAL and journals.
    files, _ = _tree(root)
    _databases(files)
    return sha256_bytes(canonical({
        str(path.relative_to(root)): sha256_file(path) for path in files
        if path.name.endswith((".sqlite3", ".sqlite3-wal", ".sqlite3-journal"))
    }))


class ManagerDataRecovery:
    def __init__(self, state_root: Path, roots: dict[str, Path], *, key: Path = DEFAULT_SYSTEM_ROOT_KEY):
        if roots.keys() not in ROLES_BY_SCHEMA.values() or len(set(roots.values())) != len(roots):
            raise UpdaterV2Error("manager_data_roots_invalid")
        self.state_root = state_root
        self.roots = roots
        self.key = key

    def capture(self) -> dict[str, Any]:
        scope = {}
        for role, path in self.roots.items():
            identity = _identity(path)
            if _identity(path.parent)[0] != identity[0]:
                raise UpdaterV2Error("manager_data_restore_filesystem_mismatch")
            _reject_nested_mounts(path)
            scope[role] = identity
        # Fail before quiescing when the established system-root key is absent or unsafe.
        ProtectedHaDataBackup(work_root=self.state_root, system_root_key=self.key)._root_key()
        return {"schema": N3L_SCHEMA if "n3l" in scope else DATA_SCHEMA, "roots": scope, "target_writes_possible": False, "capacity": []}

    def verify_live_roots(self, tx: dict[str, Any]) -> None:
        saved = validate_manager_data(tx)
        if self.roots.keys() != saved["roots"].keys():
            raise UpdaterV2Error("manager_data_scope_changed")
        for role, root in self.roots.items():
            expected = saved["roots"][role]
            if saved["target_writes_possible"]:
                step = saved.get("restore", {}).get(role, {})
                if step.get("step") != "PUBLISHED":
                    raise UpdaterV2Error("manager_data_restore_incomplete")
                expected = step["identity"]
            if _identity(root) != expected:
                raise UpdaterV2Error("manager_predecessor_data_binding_drift")
            _reject_nested_mounts(root)

    def _archive_root(self, tx: dict[str, Any]) -> Path:
        identity = tx["transaction_id_sha256"]
        if not isinstance(identity, str) or SHA256.fullmatch(identity) is None:
            raise UpdaterV2Error("manager_backup_transaction_invalid")
        return self.state_root / "manager-backups" / identity

    @staticmethod
    def _role_id(tx: dict[str, Any], role: str) -> str:
        return sha256_bytes(canonical({"manager_transaction": tx["transaction_id_sha256"], "role": role}))

    @contextmanager
    def _archives(self, tx: dict[str, Any], *, create: bool = False) -> Iterator[Path]:
        root = self._archive_root(tx)
        with _private_dir(self.state_root) as state_fd:
            if create:
                root.parent.mkdir(mode=0o700, exist_ok=True)
                os.fsync(state_fd)
            with _private_dir(root.parent) as parent_fd, _private_dir(root, create=create) as root_fd:
                if create:
                    os.fsync(parent_fd)
                yield root
                os.fsync(root_fd)

    def create(self, tx: dict[str, Any], record_capacity) -> dict[str, Any]:
        scope = validate_manager_data(tx)["roots"]
        if scope != self.capture()["roots"]:
            raise UpdaterV2Error("manager_data_scope_changed_during_stop")
        if "n3l" in scope:
            tx["manager_data"]["n3l_database_sha256"] = _n3l_database_digest(self.roots["n3l"])
        receipts = {}
        with self._archives(tx, create=True) as archive_root:
            for role, root in self.roots.items():
                files, sizes = _tree(root)
                provider = _ProtectedManagerRoot(root, archive_root, self.key, role, record_capacity)
                identity = self._role_id(tx, role)
                measured = provider.measure_archive_size(identity, verify_sqlite=False)
                block = _block_size(archive_root)
                event = _capacity(archive_root, "backup", role,
                                  _round_bytes(measured, block) + BACKUP_METADATA_MAX_BYTES + 4 * block,
                                  record_capacity)
                with _private_dir(archive_root / role, create=True) as fd:
                    backup = provider.create(fd, identity)
                    if backup.archive_size_bytes != measured or scope[role] != _identity(root):
                        raise UpdaterV2Error("manager_backup_changed_during_capture")
                    provider.verify(fd, identity, backup)
                event.update(actual_written_bytes=measured, available_bytes_after=_available_bytes(archive_root))
                record_capacity(event)
                receipts[role] = {
                    "archive": backup.public(),
                    "restore_stage_bytes": _restore_bytes(sizes, _block_size(root.parent)),
                    "verification_peak_bytes": max(
                        (_sqlite_verification_bytes(database, block) for database in _databases(files)), default=0,
                    ),
                }
            # Preserve room for every sibling staging directory, including roles sharing a filesystem.
            available_by_device = {}
            for role, root in self.roots.items():
                device = scope[role][0]
                reserved = available_by_device.get(device, 0)
                required = receipts[role]["restore_stage_bytes"]
                _capacity(root.parent, "restore_staging", role, reserved + required, record_capacity)
                available_by_device[device] = reserved + required
            verification_peak = max(receipt["verification_peak_bytes"] for receipt in receipts.values())
            shared_staging = available_by_device.get(archive_root.stat().st_dev, 0)
            if verification_peak:
                _capacity(archive_root, "restore_verification", "all", verification_peak + shared_staging,
                          record_capacity)
        if "n3l" in scope and _n3l_database_digest(self.roots["n3l"]) != tx["manager_data"]["n3l_database_sha256"]:
            raise UpdaterV2Error("manager_backup_changed_during_capture")
        return receipts

    def restore(self, tx: dict[str, Any], record_capacity, persist: Callable[[], None]) -> None:
        saved = validate_manager_data(tx)
        if self.roots.keys() != saved["roots"].keys():
            raise UpdaterV2Error("manager_data_scope_changed")
        if "backups" not in saved:
            raise UpdaterV2Error("manager_backup_required_for_restore")
        if "n3l" in self.roots and _n3l_database_digest(self.roots["n3l"]) != saved["n3l_database_sha256"]:
            raise UpdaterV2Error("manager_n3l_progress_changed")
        steps = saved.setdefault("restore", {})
        with self._archives(tx) as archive_root:
            for role, root in self.roots.items():
                receipt = saved["backups"][role]
                stage_parent = root.parent / f".manager-ota-{root.name}-{tx['transaction_id_sha256']}"
                staged = stage_parent / "data"
                previous = steps.get(role)
                original = saved["roots"][role]
                live_identity = _identity(root)
                _reject_nested_mounts(root)
                if previous and previous["identity"] == live_identity:
                    if previous["step"] == "STAGED":
                        if _identity(staged) != original:
                            raise UpdaterV2Error("manager_restore_exchange_unconfirmed")
                        with _private_dir(stage_parent) as stage_fd:
                            live_parent_fd = os.open(root.parent, DIRECTORY_FLAGS)
                            try:
                                os.fsync(live_parent_fd)
                                os.fsync(stage_fd)
                            finally:
                                os.close(live_parent_fd)
                    steps[role] = {"step": "PUBLISHED", "identity": live_identity}
                    persist()
                    continue
                if live_identity != original or (previous and previous["step"] != "STAGED"):
                    raise UpdaterV2Error("manager_restore_live_directory_drift")
                stage_parent.mkdir(mode=0o700, exist_ok=True)
                with _private_dir(stage_parent) as stage_fd:
                    if previous is None:
                        if staged.exists() or staged.is_symlink():
                            _reject_nested_mounts(staged)
                            _identity(staged)
                            shutil.rmtree(staged)
                        required = receipt["restore_stage_bytes"]
                        if type(required) is not int or required <= 0:
                            raise UpdaterV2Error("manager_restore_capacity_record_invalid")
                        event = _capacity(root.parent, "restore_staging", role, required, record_capacity)
                        provider = _ProtectedManagerRoot(root, archive_root, self.key, role, record_capacity)
                        with _private_dir(archive_root / role) as fd:
                            provider.restore_to_stage(fd, self._role_id(tx, role),
                                                      backup_record_from_document(receipt["archive"]), staged)
                        os.fsync(stage_fd)
                        _, staged_sizes = _tree(staged)
                        event.update(actual_written_bytes=sum(staged_sizes), available_bytes_after=_available_bytes(root.parent))
                        record_capacity(event)
                        previous = {"step": "STAGED", "identity": _identity(staged)}
                        steps[role] = previous
                        persist()
                    if previous["identity"] != _identity(staged) or previous["identity"][0] != original[0]:
                        raise UpdaterV2Error("manager_restore_staging_drift")
                    if role == "n3l" and _n3l_database_digest(staged) != saved["n3l_database_sha256"]:
                        raise UpdaterV2Error("manager_n3l_staging_drift")
                    parent_fd = os.open(root.parent, DIRECTORY_FLAGS)
                    try:
                        _exchange_directories(stage_fd, staged.name, parent_fd, root.name)
                        os.fsync(parent_fd)
                        os.fsync(stage_fd)
                    finally:
                        os.close(parent_fd)
                    if _identity(root) != previous["identity"]:
                        raise UpdaterV2Error("manager_restore_publish_drift")
                    steps[role] = {"step": "PUBLISHED", "identity": previous["identity"]}
                    persist()


def _start_binding(tx: dict[str, Any]) -> tuple[str, str] | None:
    saved = validate_manager_data(tx)
    if tx["phase"] == "ACTIVATING" and saved.get("target_writes_possible") is True and saved.get("backups"):
        ref, image_id = tx["target"]["target_image_ref"], tx["target_runtime_image_id"]
    elif tx["phase"] in {"ROLLBACK_AUTHORIZED", "PREDECESSOR_HEALTH_PENDING"}:
        if saved.get("target_writes_possible") is not False:
            published = {role for role, step in saved.get("restore", {}).items() if step.get("step") == "PUBLISHED"}
            if published != saved["roots"].keys():
                return None
        ref, image_id = tx["predecessor_image"], tx["predecessor_image_id"]
    else:
        return None
    if not isinstance(ref, str) or not isinstance(image_id, str) or IMAGE_ID.fullmatch(image_id) is None:
        return None
    return ref, image_id


@contextmanager
def _permit(state_root: Path, flags: int) -> Iterator[tuple[int, int]]:
    with _private_dir(state_root) as parent:
        fd = os.open(".manager-start", flags | os.O_NOFOLLOW | os.O_NONBLOCK, 0o600, dir_fd=parent)
        try:
            entry = os.fstat(fd)
            if (not stat.S_ISREG(entry.st_mode) or stat.S_IMODE(entry.st_mode) != 0o600
                or entry.st_uid != os.getuid() or entry.st_nlink != 1):
                raise UpdaterV2Error("manager_start_permit_invalid")
            yield fd, parent
        finally:
            os.close(fd)


def _permit_payload(tx: dict[str, Any], binding: tuple[str, str]) -> bytes:
    return canonical([tx["transaction_id_sha256"], tx["phase"], *binding])


@contextmanager
def allow_manager_start(state_root: Path, tx: dict[str, Any]) -> Iterator[None]:
    binding = _start_binding(tx)
    if binding is None:
        raise UpdaterV2Error("manager_start_permit_not_admitted")
    payload = _permit_payload(tx, binding)
    with _permit(state_root, os.O_RDWR | os.O_CREAT) as (fd, parent):
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        os.ftruncate(fd, 0)
        if os.write(fd, payload) != len(payload):
            raise UpdaterV2Error("manager_start_permit_write_failed")
        try:
            yield
        finally:
            try:
                os.unlink(".manager-start", dir_fd=parent)
            except FileNotFoundError:
                pass  # The condition consumed it.


def check_manager_start(state_root: Path, tx: dict[str, Any] | None, host) -> bool:
    if tx is None or "manager_data" not in tx or tx.get("status") in TERMINAL_TX_V2:
        return True
    binding = _start_binding(tx)
    if binding is None or host.component_binding_v2("manager") != binding[0] or host.image_id(binding[0]) != binding[1]:
        return False
    expected = _permit_payload(tx, binding)
    try:
        with _permit(state_root, os.O_RDONLY) as (fd, parent):
            try:
                fcntl.flock(fd, fcntl.LOCK_SH | fcntl.LOCK_NB)
            except BlockingIOError:
                if (os.pread(fd, len(expected) + 1, 0) != expected
                    or not os.path.samestat(os.fstat(fd), os.stat(".manager-start", dir_fd=parent, follow_symlinks=False))):
                    return False
                os.unlink(".manager-start", dir_fd=parent)
                return True
    except (OSError, UpdaterV2Error):
        return False
    return False


def report_recovery_capability() -> int:
    from n3w_t1_core_updater_v2 import MultiComponentCoreUpdater

    if callable(MultiComponentCoreUpdater.resume_manager_recovery):
        print(MANAGER_RECOVERY_GUARD)
        return 0
    return 1


def report_target_capability() -> int:
    from n3w_t1_core_updater_v2 import MultiComponentCoreUpdater

    if callable(MultiComponentCoreUpdater._advance_manager_target):
        print(MANAGER_TARGET_ACCEPTANCE_CAPABILITY)
        return 0
    return 1
