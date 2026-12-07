from __future__ import annotations

import ctypes
import json
import os
import shutil
import stat
from collections.abc import Callable
from pathlib import Path
from typing import Any

from n3w_t1_core_updater_v2_common import (
    SHA256,
    UpdaterV2Error,
    canonical,
    sha256_bytes,
    sha256_file,
)


DEFAULT_BROKER_DATA_DIR = Path("/var/lib/n3wfc4-broker")
DEFAULT_BROKER_OWNER = (1883, 1883)
DYNSEC_FILENAME = "dynamic-security.json"
BACKUP_MANIFEST_FILENAME = "backup-manifest.json"
BACKUP_MANIFEST_SCHEMA = "gh.n3w-t1-core-updater-broker-backup/1"

TARGET_LOAD_MULTIPLIER = 3
TARGET_LOAD_OVERHEAD_BYTES = 128 * 1024 * 1024
BACKUP_SIZE_MULTIPLIER = 2
BACKUP_OVERHEAD_BYTES = 64 * 1024 * 1024

DIRECTORY_FLAGS = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
RENAME_EXCHANGE = 2


def _fsync_dir(path: Path) -> None:
    fd = os.open(path, DIRECTORY_FLAGS)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def _fsync_file(path: Path) -> None:
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def _exchange_directories(
    first_parent: int,
    first_name: str,
    second_parent: int,
    second_name: str,
) -> None:
    exchange = getattr(ctypes.CDLL(None, use_errno=True), "renameat2", None)
    if exchange is None:
        raise UpdaterV2Error("broker_data_restore_atomic_exchange_unavailable")
    exchange.argtypes = (
        ctypes.c_int,
        ctypes.c_char_p,
        ctypes.c_int,
        ctypes.c_char_p,
        ctypes.c_uint,
    )
    exchange.restype = ctypes.c_int
    if exchange(
        first_parent,
        os.fsencode(first_name),
        second_parent,
        os.fsencode(second_name),
        RENAME_EXCHANGE,
    ):
        err = ctypes.get_errno()
        raise OSError(err, f"broker data directory exchange failed (errno={err})")


def _directory_inode(path: Path) -> tuple[int, int]:
    fd = os.open(path, DIRECTORY_FLAGS)
    try:
        info = os.fstat(fd)
        return info.st_dev, info.st_ino
    finally:
        os.close(fd)


def parse_dynsec_summary(path: Path) -> dict[str, Any]:
    """Parse dynamic-security.json and return a secret-free semantic summary."""
    if path.is_symlink() or not path.is_file():
        raise UpdaterV2Error("broker_dynsec_file_invalid")
    try:
        doc = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError) as error:
        raise UpdaterV2Error("broker_dynsec_json_invalid") from error
    if not isinstance(doc, dict):
        raise UpdaterV2Error("broker_dynsec_json_invalid")

    clients_raw = doc.get("clients")
    roles_raw = doc.get("roles")
    groups_raw = doc.get("groups", [])
    default_acl = doc.get("defaultACLAccess")
    anonymous_group = doc.get("anonymousGroup")

    if not isinstance(clients_raw, list) or not isinstance(roles_raw, list):
        raise UpdaterV2Error("broker_dynsec_structure_invalid")
    if not isinstance(groups_raw, list):
        raise UpdaterV2Error("broker_dynsec_groups_invalid")

    def _priority_sort_key(value: Any) -> tuple[int, str]:
        return (0, str(value)) if value is not None else (1, "")

    clients: list[dict[str, Any]] = []
    for entry in clients_raw:
        if not isinstance(entry, dict) or not isinstance(entry.get("username"), str):
            raise UpdaterV2Error("broker_dynsec_client_entry_invalid")
        client_roles = sorted(
            (
                {
                    "rolename": str(role["rolename"]),
                    "priority": role.get("priority"),
                }
                for role in (entry.get("roles") or [])
                if isinstance(role, dict) and isinstance(role.get("rolename"), str)
            ),
            key=lambda item: (item["rolename"], _priority_sort_key(item["priority"])),
        )
        client_groups = sorted(
            (
                {
                    "groupname": str(group["groupname"]),
                    "priority": group.get("priority"),
                }
                for group in (entry.get("groups") or [])
                if isinstance(group, dict) and isinstance(group.get("groupname"), str)
            ),
            key=lambda item: (item["groupname"], _priority_sort_key(item["priority"])),
        )
        clients.append(
            {
                "username": entry["username"],
                "clientid": entry.get("clientid"),
                "disabled": bool(entry.get("disabled", False)),
                "roles": client_roles,
                "groups": client_groups,
            }
        )
    clients.sort(key=lambda item: item["username"])

    roles: list[dict[str, Any]] = []
    for entry in roles_raw:
        if not isinstance(entry, dict) or not isinstance(entry.get("rolename"), str):
            raise UpdaterV2Error("broker_dynsec_role_entry_invalid")
        acls = sorted(
            (
                {
                    "acltype": acl.get("acltype"),
                    "topic": acl.get("topic"),
                    "allow": acl.get("allow"),
                    "priority": acl.get("priority"),
                }
                for acl in (entry.get("acls") or [])
                if isinstance(acl, dict)
            ),
            key=lambda a: (
                str(a["acltype"]),
                str(a["topic"]),
                str(a["allow"]),
                _priority_sort_key(a["priority"]),
            ),
        )
        roles.append({"rolename": entry["rolename"], "acls": acls})
    roles.sort(key=lambda item: item["rolename"])

    groups: list[dict[str, Any]] = []
    for entry in groups_raw:
        if not isinstance(entry, dict) or not isinstance(entry.get("groupname"), str):
            raise UpdaterV2Error("broker_dynsec_group_entry_invalid")
        group_roles = sorted(
            (
                {
                    "rolename": str(r["rolename"]),
                    "priority": r.get("priority"),
                }
                for r in (entry.get("roles") or [])
                if isinstance(r, dict) and isinstance(r.get("rolename"), str)
            ),
            key=lambda item: (item["rolename"], _priority_sort_key(item["priority"])),
        )
        group_clients = sorted(
            (
                {
                    "username": str(c["username"]),
                    "priority": c.get("priority"),
                }
                for c in (entry.get("clients") or [])
                if isinstance(c, dict) and isinstance(c.get("username"), str)
            ),
            key=lambda item: (item["username"], _priority_sort_key(item["priority"])),
        )
        groups.append(
            {
                "groupname": entry["groupname"],
                "roles": group_roles,
                "clients": group_clients,
            }
        )
    groups.sort(key=lambda item: item["groupname"])

    semantic_core = {
        "clients": clients,
        "roles": roles,
        "groups": groups,
        "defaultACLAccess": default_acl,
        "anonymousGroup": anonymous_group,
    }
    return {
        "client_count": len(clients),
        "role_count": len(roles),
        "group_count": len(groups),
        "client_usernames": [c["username"] for c in clients],
        "role_names": [r["rolename"] for r in roles],
        "group_names": [g["groupname"] for g in groups],
        "semantic_sha256": sha256_bytes(canonical(semantic_core)),
    }


def _validate_data_dir(
    data_dir: Path,
    *,
    expected_owner: tuple[int, int] | None,
) -> dict[str, Any]:
    if data_dir.is_symlink() or not data_dir.is_dir():
        raise UpdaterV2Error("broker_data_dir_invalid")
    meta = data_dir.stat()
    mode = stat.S_IMODE(meta.st_mode)
    if (mode & 0o700) != 0o700 or (mode & 0o022) != 0:
        raise UpdaterV2Error("broker_data_dir_mode_unsafe")
    if expected_owner is not None and (meta.st_uid, meta.st_gid) != expected_owner:
        raise UpdaterV2Error("broker_data_dir_owner_invalid")
    return {
        "uid": meta.st_uid,
        "gid": meta.st_gid,
        "mode": format(mode, "04o"),
    }


def measure_broker_data(
    data_dir: Path = DEFAULT_BROKER_DATA_DIR,
    *,
    expected_owner: tuple[int, int] | None = DEFAULT_BROKER_OWNER,
) -> dict[str, Any]:
    dir_meta = _validate_data_dir(data_dir, expected_owner=expected_owner)
    files: list[dict[str, Any]] = []
    total_bytes = 0
    for entry in sorted(data_dir.iterdir(), key=lambda p: p.name):
        if entry.is_symlink():
            raise UpdaterV2Error(f"broker_data_symlink_forbidden:{entry.name}")
        if not entry.is_file():
            raise UpdaterV2Error(f"broker_data_non_regular_entry:{entry.name}")
        info = entry.stat()
        total_bytes += info.st_size
        files.append(
            {
                "name": entry.name,
                "size": info.st_size,
                "uid": info.st_uid,
                "gid": info.st_gid,
                "mode": format(stat.S_IMODE(info.st_mode), "04o"),
            }
        )
    dynsec_path = data_dir / DYNSEC_FILENAME
    if not dynsec_path.is_file():
        raise UpdaterV2Error("broker_dynsec_missing")
    dynsec_summary = parse_dynsec_summary(dynsec_path)
    return {
        "directory": dir_meta,
        "files": files,
        "total_bytes": total_bytes,
        "dynsec_summary": dynsec_summary,
    }


def required_bytes_for_target_load(archive_size_bytes: int) -> int:
    if type(archive_size_bytes) is not int or archive_size_bytes <= 0:
        raise UpdaterV2Error("broker_target_archive_size_invalid")
    return archive_size_bytes * TARGET_LOAD_MULTIPLIER + TARGET_LOAD_OVERHEAD_BYTES


def required_bytes_for_backup(measured_data_bytes: int) -> int:
    if type(measured_data_bytes) is not int or measured_data_bytes < 0:
        raise UpdaterV2Error("broker_measured_data_size_invalid")
    return measured_data_bytes * BACKUP_SIZE_MULTIPLIER + BACKUP_OVERHEAD_BYTES


def available_bytes_at(path: Path) -> int:
    target = path
    while not target.exists() and target != target.parent:
        target = target.parent
    stats = os.statvfs(target)
    return int(stats.f_bavail * stats.f_frsize)


def create_broker_backup(
    data_dir: Path,
    backup_dir: Path,
    *,
    expected_owner: tuple[int, int] | None = DEFAULT_BROKER_OWNER,
    available_bytes: int | None = None,
) -> dict[str, Any]:
    """Create a quiescent, fsynced, read-back-verified snapshot of /var/lib/n3wfc4-broker."""
    if backup_dir.exists() or backup_dir.is_symlink():
        raise UpdaterV2Error("broker_backup_destination_exists")

    measured = measure_broker_data(data_dir, expected_owner=expected_owner)
    required = required_bytes_for_backup(measured["total_bytes"])
    free_before = (
        available_bytes_at(backup_dir.parent)
        if available_bytes is None
        else int(available_bytes)
    )
    if free_before < required:
        raise UpdaterV2Error("broker_internal_backup_space_insufficient")

    staging = backup_dir.parent / f".{backup_dir.name}.staging"
    if staging.exists() or staging.is_symlink():
        shutil.rmtree(staging)
    staging.mkdir(mode=0o700)
    try:
        manifest_files: list[dict[str, Any]] = []
        actual_written = 0
        for row in measured["files"]:
            src = data_dir / row["name"]
            dst = staging / row["name"]
            data = src.read_bytes()
            fd = os.open(dst, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
            with os.fdopen(fd, "wb") as stream:
                stream.write(data)
                stream.flush()
                os.fsync(stream.fileno())
            digest = sha256_file(dst)
            if digest != sha256_bytes(data):
                raise UpdaterV2Error("broker_backup_readback_mismatch")
            actual_written += len(data)
            manifest_files.append(
                {
                    "name": row["name"],
                    "size": len(data),
                    "sha256": digest,
                    "uid": row["uid"],
                    "gid": row["gid"],
                    "mode": row["mode"],
                }
            )

        manifest = {
            "schema": BACKUP_MANIFEST_SCHEMA,
            "directory": measured["directory"],
            "files": manifest_files,
            "total_bytes": actual_written,
            "dynsec_summary": measured["dynsec_summary"],
        }
        manifest_bytes = (json.dumps(manifest, sort_keys=True, indent=2) + "\n").encode(
            "utf-8"
        )
        manifest_path = staging / BACKUP_MANIFEST_FILENAME
        mfd = os.open(manifest_path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(mfd, "wb") as stream:
            stream.write(manifest_bytes)
            stream.flush()
            os.fsync(stream.fileno())
        _fsync_dir(staging)
        os.replace(staging, backup_dir)
        _fsync_dir(backup_dir.parent)
    except Exception:
        if staging.exists():
            shutil.rmtree(staging, ignore_errors=True)
        raise

    verified = verify_broker_backup(backup_dir)
    free_after = (
        available_bytes_at(backup_dir.parent)
        if available_bytes is None
        else max(0, free_before - (actual_written + len(manifest_bytes)))
    )
    return {
        "backup_dir": str(backup_dir),
        "manifest_sha256": sha256_file(backup_dir / BACKUP_MANIFEST_FILENAME),
        "total_bytes": verified["total_bytes"],
        "file_count": len(verified["files"]),
        "dynsec_summary": verified["dynsec_summary"],
        "capacity_event": {
            "operation": "broker_data_backup",
            "required_bytes": required,
            "available_bytes_before": free_before,
            "capacity_pass": True,
            "actual_written_bytes": actual_written + len(manifest_bytes),
            "available_bytes_after": free_after,
        },
    }


def verify_broker_backup(backup_dir: Path) -> dict[str, Any]:
    if backup_dir.is_symlink() or not backup_dir.is_dir():
        raise UpdaterV2Error("broker_backup_dir_invalid")
    manifest_path = backup_dir / BACKUP_MANIFEST_FILENAME
    if manifest_path.is_symlink() or not manifest_path.is_file():
        raise UpdaterV2Error("broker_backup_manifest_missing")
    try:
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError) as error:
        raise UpdaterV2Error("broker_backup_manifest_invalid") from error
    if not isinstance(manifest, dict) or manifest.get("schema") != BACKUP_MANIFEST_SCHEMA:
        raise UpdaterV2Error("broker_backup_manifest_schema_invalid")

    files = manifest.get("files")
    if not isinstance(files, list) or not files:
        raise UpdaterV2Error("broker_backup_manifest_files_invalid")

    expected_names = {BACKUP_MANIFEST_FILENAME}
    total_bytes = 0
    for row in files:
        if not isinstance(row, dict):
            raise UpdaterV2Error("broker_backup_entry_invalid")
        name = row.get("name")
        expected_sha = row.get("sha256")
        expected_size = row.get("size")
        if (
            not isinstance(name, str)
            or not name
            or "/" in name
            or name in {".", "..", BACKUP_MANIFEST_FILENAME}
            or not isinstance(expected_sha, str)
            or SHA256.fullmatch(expected_sha) is None
            or type(expected_size) is not int
            or expected_size < 0
        ):
            raise UpdaterV2Error("broker_backup_entry_invalid")
        expected_names.add(name)
        file_path = backup_dir / name
        if file_path.is_symlink() or not file_path.is_file():
            raise UpdaterV2Error(f"broker_backup_file_missing:{name}")
        if file_path.stat().st_size != expected_size:
            raise UpdaterV2Error(f"broker_backup_file_size_mismatch:{name}")
        if sha256_file(file_path) != expected_sha:
            raise UpdaterV2Error(f"broker_backup_file_sha256_mismatch:{name}")
        total_bytes += expected_size

    actual_names = {p.name for p in backup_dir.iterdir()}
    if actual_names != expected_names:
        raise UpdaterV2Error("broker_backup_file_set_drift")
    if DYNSEC_FILENAME not in expected_names:
        raise UpdaterV2Error("broker_backup_dynsec_missing")
    live_summary = parse_dynsec_summary(backup_dir / DYNSEC_FILENAME)
    if live_summary != manifest.get("dynsec_summary"):
        raise UpdaterV2Error("broker_backup_dynsec_summary_mismatch")
    if total_bytes != manifest.get("total_bytes"):
        raise UpdaterV2Error("broker_backup_total_bytes_mismatch")
    return manifest


def restore_broker_backup(
    backup_dir: Path,
    live_data_dir: Path,
    *,
    tx_id: str,
    expected_owner: tuple[int, int] | None = DEFAULT_BROKER_OWNER,
    existing_restore_state: dict[str, Any] | None = None,
    on_step: Callable[[dict[str, Any]], None] | None = None,
) -> dict[str, Any]:
    """Crash-safe, idempotent atomic restore of /var/lib/n3wfc4-broker via RENAME_EXCHANGE.

    If a previous attempt crashed after step=='PUBLISHED', this function NEVER overwrites
    live_data_dir a second time; it verifies live integrity and cleans leftover staging only.
    """
    if not isinstance(tx_id, str) or SHA256.fullmatch(tx_id) is None:
        raise UpdaterV2Error("broker_restore_tx_id_invalid")
    if live_data_dir.is_symlink() or not live_data_dir.is_dir():
        raise UpdaterV2Error("broker_live_data_dir_invalid")

    parent = live_data_dir.parent
    staged_name = f".{live_data_dir.name}.restore.{tx_id[:16]}"
    staged_dir = parent / staged_name

    # Idempotent resume after PUBLISHED (or after RENAME_EXCHANGE completed before PUBLISHED persisted):
    # never swap or overwrite live_data_dir a second time!
    if isinstance(existing_restore_state, dict):
        prev_step = existing_restore_state.get("step")
        if prev_step in {"PUBLISHED", "CLEANED"}:
            live_dev, live_ino = _directory_inode(live_data_dir)
            expected_ino = existing_restore_state.get("published_inode")
            if expected_ino is not None and live_ino != expected_ino:
                raise UpdaterV2Error("broker_restore_published_inode_drift")
            parse_dynsec_summary(live_data_dir / DYNSEC_FILENAME)
            if staged_dir.exists() and not staged_dir.is_symlink():
                shutil.rmtree(staged_dir)
                _fsync_dir(parent)
            final_state = {
                **existing_restore_state,
                "step": "CLEANED",
                "live_dev": live_dev,
                "live_inode": live_ino,
                "duplicate_overwrite_skipped": True,
            }
            if on_step is not None:
                on_step(final_state)
            return final_state

        if prev_step == "STAGING":
            live_dev, live_ino = _directory_inode(live_data_dir)
            staged_ino_recorded = existing_restore_state.get("staged_inode")
            if (
                type(staged_ino_recorded) is int
                and live_ino == staged_ino_recorded
            ):
                parse_dynsec_summary(live_data_dir / DYNSEC_FILENAME)
                published_state = {
                    **existing_restore_state,
                    "step": "PUBLISHED",
                    "published_inode": live_ino,
                }
                if on_step is not None:
                    on_step(published_state)
                if staged_dir.exists() and not staged_dir.is_symlink():
                    shutil.rmtree(staged_dir)
                    _fsync_dir(parent)
                final_state = {
                    **published_state,
                    "step": "CLEANED",
                    "live_dev": live_dev,
                    "live_inode": live_ino,
                    "duplicate_overwrite_skipped": True,
                }
                if on_step is not None:
                    on_step(final_state)
                return final_state

    manifest = verify_broker_backup(backup_dir)
    orig_dev, orig_ino = _directory_inode(live_data_dir)

    if staged_dir.exists() or staged_dir.is_symlink():
        if staged_dir.is_symlink():
            raise UpdaterV2Error("broker_restore_staging_symlink")
        shutil.rmtree(staged_dir)

    dir_mode = int(str(manifest["directory"]["mode"]), 8)
    staged_dir.mkdir(mode=0o700)
    try:
        for row in manifest["files"]:
            src = backup_dir / row["name"]
            dst = staged_dir / row["name"]
            data = src.read_bytes()
            file_mode = int(str(row["mode"]), 8)
            fd = os.open(dst, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
            with os.fdopen(fd, "wb") as stream:
                stream.write(data)
                stream.flush()
                os.fsync(stream.fileno())
            os.chmod(dst, file_mode)
            if expected_owner is not None and os.geteuid() == 0:
                os.chown(dst, int(row["uid"]), int(row["gid"]))
            if sha256_file(dst) != row["sha256"]:
                raise UpdaterV2Error(f"broker_restore_staged_sha256_mismatch:{row['name']}")
        os.chmod(staged_dir, dir_mode)
        if expected_owner is not None and os.geteuid() == 0:
            os.chown(
                staged_dir,
                int(manifest["directory"]["uid"]),
                int(manifest["directory"]["gid"]),
            )
        _fsync_dir(staged_dir)
        staged_dev, staged_ino = _directory_inode(staged_dir)
        if staged_dev != orig_dev:
            raise UpdaterV2Error("broker_restore_staging_off_filesystem")

        staging_state = {
            "step": "STAGING",
            "original_inode": orig_ino,
            "staged_inode": staged_ino,
            "published_inode": None,
            "manifest_sha256": sha256_file(backup_dir / BACKUP_MANIFEST_FILENAME),
        }
        if on_step is not None:
            on_step(staging_state)

        parent_fd = os.open(parent, DIRECTORY_FLAGS)
        try:
            _exchange_directories(parent_fd, live_data_dir.name, parent_fd, staged_name)
            os.fsync(parent_fd)
        finally:
            os.close(parent_fd)

        new_dev, new_ino = _directory_inode(live_data_dir)
        if new_ino != staged_ino:
            raise UpdaterV2Error("broker_restore_exchange_inode_mismatch")

        published_state = {
            "step": "PUBLISHED",
            "original_inode": orig_ino,
            "staged_inode": staged_ino,
            "published_inode": new_ino,
            "manifest_sha256": staging_state["manifest_sha256"],
        }
        if on_step is not None:
            on_step(published_state)

        # Clean up the old pre-rollback directory (now at staged_dir)
        shutil.rmtree(staged_dir)
        _fsync_dir(parent)

        cleaned_state = {
            **published_state,
            "step": "CLEANED",
            "live_dev": new_dev,
            "live_inode": new_ino,
            "duplicate_overwrite_skipped": False,
        }
        if on_step is not None:
            on_step(cleaned_state)
        return cleaned_state
    except Exception:
        # Only remove staging if exchange has NOT happened yet
        if staged_dir.exists():
            try:
                cur_dev, cur_ino = _directory_inode(live_data_dir)
                if cur_ino == orig_ino:
                    shutil.rmtree(staged_dir, ignore_errors=True)
            except Exception:
                pass
        raise
