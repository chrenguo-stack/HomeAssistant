from __future__ import annotations

import hashlib
import hmac
import json
import os
import posixpath
import re
import shutil
import sqlite3
import stat
import subprocess
import tempfile
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Any, BinaryIO, Protocol

from n3w_t1_core_updater_v2_common import SHA256, UpdaterV2Error, canonical


@dataclass(frozen=True)
class HaDataBackupRecord:
    archive_sha256: str
    archive_size_bytes: int
    manifest_sha256: str
    verified: bool
    fsynced: bool
    consistent_preupgrade_point: bool
    complete_production_config: bool
    storage_integrity_verified: bool
    ownership_metadata_present: bool
    confidentiality_protected: bool
    authenticity_protected: bool
    unsupported_external_state: bool

    def public(self) -> dict[str, str | int | bool]:
        return {
            "archive_sha256": self.archive_sha256,
            "archive_size_bytes": self.archive_size_bytes,
            "manifest_sha256": self.manifest_sha256,
            "verified": self.verified,
            "fsynced": self.fsynced,
            "consistent_preupgrade_point": self.consistent_preupgrade_point,
            "complete_production_config": self.complete_production_config,
            "storage_integrity_verified": self.storage_integrity_verified,
            "ownership_metadata_present": self.ownership_metadata_present,
            "confidentiality_protected": self.confidentiality_protected,
            "authenticity_protected": self.authenticity_protected,
            "unsupported_external_state": self.unsupported_external_state,
        }


class HaDataBackupProvider(Protocol):
    def create_consistent_backup(
        self,
        *,
        transaction_id_sha256: str,
    ) -> HaDataBackupRecord:
        ...

    def verify_backup(
        self,
        record: HaDataBackupRecord,
    ) -> HaDataBackupRecord:
        ...


def validate_backup_record(record: HaDataBackupRecord) -> HaDataBackupRecord:
    if (
        not isinstance(record.archive_sha256, str)
        or SHA256.fullmatch(record.archive_sha256) is None
        or not isinstance(record.manifest_sha256, str)
        or SHA256.fullmatch(record.manifest_sha256) is None
        or not isinstance(record.archive_size_bytes, int)
        or isinstance(record.archive_size_bytes, bool)
        or record.archive_size_bytes <= 0
    ):
        raise UpdaterV2Error("ha_data_backup_identity_invalid")
    if record.unsupported_external_state is True:
        raise UpdaterV2Error("ha_data_backup_external_state_unsupported")
    required_true = (
        record.verified,
        record.fsynced,
        record.consistent_preupgrade_point,
        record.complete_production_config,
        record.storage_integrity_verified,
        record.ownership_metadata_present,
        record.confidentiality_protected,
        record.authenticity_protected,
    )
    if any(value is not True for value in required_true):
        raise UpdaterV2Error("ha_data_backup_contract_incomplete")
    return record


def backup_record_from_document(value: object) -> HaDataBackupRecord:
    if not isinstance(value, dict):
        raise UpdaterV2Error("ha_data_backup_document_invalid")
    try:
        return validate_backup_record(HaDataBackupRecord(**value))
    except TypeError as error:
        raise UpdaterV2Error("ha_data_backup_document_invalid") from error


BACKUP_SCHEMA = "gh.n3w-t1-ha-data-backup-protected/1"
BACKUP_ARCHIVE_NAME = "homeassistant-preupgrade.tar.gz.enc"
BACKUP_METADATA_NAME = "homeassistant-preupgrade.metadata.json"
BACKUP_METADATA_MAX_BYTES = 16_384
BACKUP_ENCRYPTION = "aes-256-ctr+pbkdf2-sha256"
BACKUP_AUTHENTICATION = "hmac-sha256-etm"
BACKUP_KEY_DERIVATION = "hmac-sha256-system-root-key-v1"
BACKUP_PBKDF2_ITERATIONS = 200_000
DEFAULT_HA_DATA_ROOT = Path("/var/lib/n3wfc4-homeassistant")
HA_DATABASE_NAME = "home-assistant_v2.db"
SQLITE_HEADER_PREFIX = b"SQLite format 3\0"
DEFAULT_SYSTEM_ROOT_KEY = Path(
    "/var/lib/greenhouse-manager/identity/system-root.key"
)
DEFAULT_PRODUCT_HA_CONFIG = Path(
    "/opt/HomeAssistant/infra/n3w-t1/production/"
    "homeassistant-configuration.yaml"
)
DEFAULT_MONITORING_HA_CONFIG = Path(
    "/opt/n3w-t1-core-updater/ha-ota-monitoring.configuration.yaml"
)
DEFAULT_MOUNTINFO_PATH = Path("/proc/self/mountinfo")
HA_CONFIG_MAX_BYTES = 16_384
# Official production HA configurations derived directly from
# infra/n3w-t1/production/homeassistant-configuration.yaml and
# tools/n3w_t1_core_updater_ha_recovery_deploy.py.
OFFICIAL_BASE_HA_CONFIG_LINES: tuple[str, ...] = (
    "default_config:",
    "n3w_mqtt_bootstrap:",
    "  metadata_file: /run/n3w/ha-mqtt-bootstrap.json",
)
OFFICIAL_MONITORING_HA_CONFIG_LINES: tuple[str, ...] = (
    *OFFICIAL_BASE_HA_CONFIG_LINES,
    "n3w_ota_monitoring:",
    "  system_id: !env_var GH_SYSTEM_ID",
)
OFFICIAL_BASE_HA_CONFIG_TEXT = (
    "default_config:\n\n"
    "n3w_mqtt_bootstrap:\n"
    "  metadata_file: /run/n3w/ha-mqtt-bootstrap.json\n"
)
OFFICIAL_MONITORING_HA_CONFIG_TEXT = (
    OFFICIAL_BASE_HA_CONFIG_TEXT
    + "\nn3w_ota_monitoring:\n"
    + "  system_id: !env_var GH_SYSTEM_ID\n"
)
ALLOWED_EMPTY_HA_YAML_NAMES = frozenset(
    {"automations.yaml", "scripts.yaml", "scenes.yaml"}
)
ALLOWED_CONTAINER_CONFIG_SUBMOUNTS = frozenset(
    {
        "/config/configuration.yaml",
        "/config/custom_components/n3w_mqtt_bootstrap",
        "/config/custom_components/n3w_ota_monitoring",
    }
)
ESTABLISHED_HA_STORAGE_MARKERS = frozenset(
    {
        "core.config_entries",
        "core.entity_registry",
        "core.device_registry",
        "onboarding",
        "auth",
    }
)
_MOUNTINFO_OCTAL_RE = re.compile(r"\\([0-7]{3})")
ARCHIVE_BLOCK_BYTES = 1024 * 1024


def _unescape_mountinfo_field(value: str) -> str:
    return _MOUNTINFO_OCTAL_RE.sub(lambda match: chr(int(match.group(1), 8)), value)


def verify_official_ha_config_bytes(payload: bytes) -> str:
    """Positively verify HA configuration bytes against official templates only.

    Fail closed on any unrecognized key, tag, include, flow mapping, complex key,
    escape sequence, or non-official structure without building a YAML parser.
    """
    if len(payload) > HA_CONFIG_MAX_BYTES:
        raise UpdaterV2Error("ha_data_backup_external_state_unsupported")
    try:
        text = payload.decode("utf-8")
    except UnicodeDecodeError as error:
        raise UpdaterV2Error("ha_data_backup_external_state_unsupported") from error
    if "\ufeff" in text:
        raise UpdaterV2Error("ha_data_backup_external_state_unsupported")
    normalized_text = text.replace("\r\n", "\n")
    if "\r" in normalized_text:
        raise UpdaterV2Error("ha_data_backup_external_state_unsupported")
    for char in normalized_text:
        code = ord(char)
        if char == "\n":
            continue
        if code < 0x20 or code == 0x7F or char in ("\u0085", "\u2028", "\u2029"):
            raise UpdaterV2Error("ha_data_backup_external_state_unsupported")

    # Pure full-line '#' comments cannot alter semantics because none of the
    # allowed template lines can open a multiline scalar, quote, or flow node.
    lines: list[str] = []
    for raw_line in normalized_text.split("\n"):
        trimmed = raw_line.rstrip(" ")
        if not trimmed or trimmed.lstrip(" ").startswith("#"):
            continue
        lines.append(trimmed)

    observed = tuple(lines)
    if observed == OFFICIAL_BASE_HA_CONFIG_LINES:
        return "base"
    if observed == OFFICIAL_MONITORING_HA_CONFIG_LINES:
        return "monitoring"
    raise UpdaterV2Error("ha_data_backup_external_state_unsupported")


def _verify_empty_ha_yaml_stub(payload: bytes) -> None:
    if len(payload) > HA_CONFIG_MAX_BYTES:
        raise UpdaterV2Error("ha_data_backup_external_state_unsupported")
    try:
        text = payload.decode("utf-8")
    except UnicodeDecodeError as error:
        raise UpdaterV2Error("ha_data_backup_external_state_unsupported") from error
    lines = [
        line.strip()
        for line in text.replace("\r\n", "\n").split("\n")
        if line.strip() and not line.lstrip(" ").startswith("#")
    ]
    if lines not in ([], ["[]"], ["{}"]):
        raise UpdaterV2Error("ha_data_backup_external_state_unsupported")


class ProtectedHaDataBackup:
    """Create and verify a quiesced HA archive in a pinned private directory."""

    def __init__(
        self, *, work_root: Path, ha_data_root: Path = DEFAULT_HA_DATA_ROOT,
        system_root_key: Path = DEFAULT_SYSTEM_ROOT_KEY,
        product_config: Path = DEFAULT_PRODUCT_HA_CONFIG,
        extra_configs: tuple[Path, ...] = (DEFAULT_MONITORING_HA_CONFIG,),
        mountinfo_path: Path = DEFAULT_MOUNTINFO_PATH,
        container_mounts_provider: Callable[[], list[dict[str, Any]]] | None = None,
        require_container_mounts: bool = False,
        allow_fresh_empty_database: bool = False,
    ) -> None:
        self.work_root = work_root
        self.ha_data_root = ha_data_root
        self.system_root_key = system_root_key
        self.product_config = product_config
        self.extra_configs = extra_configs
        self.mountinfo_path = mountinfo_path
        self.container_mounts_provider = container_mounts_provider
        self.require_container_mounts = require_container_mounts
        self.allow_fresh_empty_database = allow_fresh_empty_database
        self.openssl_binary = "/usr/bin/openssl"
        self.tar_binary = "/usr/bin/tar"
        self._preflight_proofs: dict[str, dict[str, Any]] = {}

    def _root_key(self) -> bytes:
        directory = self.system_root_key.parent
        if directory.is_symlink() or stat.S_IMODE(directory.stat().st_mode) & 0o022:
            raise UpdaterV2Error("ha_data_backup_root_key_directory_invalid")
        fd = os.open(self.system_root_key, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
        with os.fdopen(fd, "rb") as key:
            entry = os.fstat(key.fileno())
            if (
                not stat.S_ISREG(entry.st_mode) or entry.st_nlink != 1
                or stat.S_IMODE(entry.st_mode) != 0o600 or entry.st_size != 32
            ):
                raise UpdaterV2Error("ha_data_backup_root_key_invalid")
            value = key.read(33)
            if len(value) != 32:
                raise UpdaterV2Error("ha_data_backup_root_key_invalid")
            return value

    @staticmethod
    def _derive(
        root_key: bytes,
        transaction_id_sha256: str,
        purpose: bytes,
    ) -> bytes:
        if SHA256.fullmatch(transaction_id_sha256) is None:
            raise UpdaterV2Error("ha_data_backup_transaction_id_invalid")
        return hmac.new(
            root_key,
            b"gh.n3w.ha-backup.v1\x00"
            + purpose
            + b"\x00"
            + transaction_id_sha256.encode("ascii"),
            hashlib.sha256,
        ).digest()

    def _keys(self, transaction_id_sha256: str) -> tuple[bytes, bytes]:
        root = self._root_key()
        passphrase = self._derive(root, transaction_id_sha256, b"enc")
        mac_key = self._derive(root, transaction_id_sha256, b"mac")
        return passphrase.hex().encode("ascii"), mac_key

    def _verify_mountinfo(self, resolved_root: Path) -> tuple[str, str, str, str]:
        """Prove no mount (same-device bind or cross-device submount) covers or sits under root."""
        try:
            raw_lines = self.mountinfo_path.read_text(encoding="utf-8").splitlines()
        except (OSError, UnicodeError) as error:
            raise UpdaterV2Error(
                "ha_data_backup_mount_verification_unsupported"
            ) from error
        covering: tuple[int, tuple[str, str, str, str]] | None = None
        for row in raw_lines:
            if not row.strip():
                continue
            fields = row.split()
            if len(fields) < 10 or "-" not in fields[6:]:
                raise UpdaterV2Error("ha_data_backup_mount_verification_unsupported")
            mount_id = fields[0]
            maj_min = fields[2]
            fsroot = _unescape_mountinfo_field(fields[3])
            mount_point_raw = _unescape_mountinfo_field(fields[4])
            if not mount_point_raw.startswith("/"):
                raise UpdaterV2Error("ha_data_backup_mount_verification_unsupported")
            mount_point = Path(mount_point_raw)
            if mount_point.is_relative_to(resolved_root):
                raise UpdaterV2Error("ha_data_backup_external_state_unsupported")
            if resolved_root.is_relative_to(mount_point):
                depth = len(mount_point.parts)
                if covering is None or depth >= covering[0]:
                    covering = (depth, (mount_id, maj_min, fsroot, str(mount_point)))
        if covering is None:
            raise UpdaterV2Error("ha_data_backup_mount_verification_unsupported")
        return covering[1]

    @staticmethod
    def _read_regular_config_file(path: Path) -> tuple[os.stat_result, bytes]:
        try:
            fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
        except OSError as error:
            raise UpdaterV2Error(
                "ha_data_backup_external_state_unsupported"
            ) from error
        try:
            with os.fdopen(fd, "rb") as stream:
                metadata = os.fstat(stream.fileno())
                if not stat.S_ISREG(metadata.st_mode) or metadata.st_nlink != 1:
                    raise UpdaterV2Error("ha_data_backup_external_state_unsupported")
                payload = stream.read(HA_CONFIG_MAX_BYTES + 1)
                if len(payload) > HA_CONFIG_MAX_BYTES:
                    raise UpdaterV2Error("ha_data_backup_external_state_unsupported")
                return metadata, payload
        except UpdaterV2Error:
            raise
        except OSError as error:
            raise UpdaterV2Error(
                "ha_data_backup_external_state_probe_failed"
            ) from error

    def _is_verified_fresh_install(self, data_root: Path) -> bool:
        if not self.allow_fresh_empty_database:
            return False
        storage_dir = data_root / ".storage"
        if storage_dir.is_symlink():
            return False
        if storage_dir.is_dir():
            for marker in ESTABLISHED_HA_STORAGE_MARKERS:
                candidate = storage_dir / marker
                if candidate.exists() or candidate.is_symlink():
                    return False
        return True

    def _verify_container_mounts(
        self,
        resolved_root: Path,
        allowed_config_sources: set[Path],
    ) -> list[tuple[str, str, bool]] | None:
        if self.container_mounts_provider is None:
            if self.require_container_mounts:
                raise UpdaterV2Error("ha_data_backup_mount_verification_unsupported")
            return None
        try:
            mounts = self.container_mounts_provider()
        except Exception as error:
            raise UpdaterV2Error(
                "ha_data_backup_mount_verification_unsupported"
            ) from error
        if not isinstance(mounts, list) or not all(isinstance(item, dict) for item in mounts):
            raise UpdaterV2Error("ha_data_backup_mount_verification_unsupported")
        config_root_matches = 0
        active_config_mounted = False
        seen_destinations: set[str] = set()
        normalized: list[tuple[str, str, bool]] = []
        config_root = Path("/config")
        for mount in mounts:
            dest_raw = mount.get("Destination")
            source_raw = mount.get("Source")
            mount_type = mount.get("Type")
            rw = mount.get("RW")
            if (
                not isinstance(dest_raw, str)
                or not dest_raw.startswith("/")
                or "\x00" in dest_raw
            ):
                raise UpdaterV2Error("ha_data_backup_mount_verification_unsupported")
            normalized_dest = posixpath.normpath(dest_raw)
            dest = Path(normalized_dest)
            if not dest.is_relative_to(config_root):
                if config_root.is_relative_to(dest):
                    raise UpdaterV2Error("ha_data_backup_external_state_unsupported")
                continue
            if dest_raw != normalized_dest or dest_raw in seen_destinations:
                raise UpdaterV2Error("ha_data_backup_external_state_unsupported")
            seen_destinations.add(dest_raw)
            if (
                mount_type != "bind"
                or not isinstance(source_raw, str)
                or "\x00" in source_raw
                or not Path(source_raw).is_absolute()
                or type(rw) is not bool
            ):
                raise UpdaterV2Error("ha_data_backup_external_state_unsupported")
            source_path = Path(source_raw)
            if source_path.is_symlink():
                raise UpdaterV2Error("ha_data_backup_external_state_unsupported")
            try:
                resolved_source = source_path.resolve(strict=True)
            except OSError as error:
                raise UpdaterV2Error(
                    "ha_data_backup_external_state_unsupported"
                ) from error
            if dest == config_root:
                if rw is not True or resolved_source != resolved_root:
                    raise UpdaterV2Error("ha_data_backup_external_state_unsupported")
                config_root_matches += 1
            else:
                if dest_raw not in ALLOWED_CONTAINER_CONFIG_SUBMOUNTS or rw is not False:
                    raise UpdaterV2Error("ha_data_backup_external_state_unsupported")
                if dest_raw == "/config/configuration.yaml":
                    if resolved_source not in allowed_config_sources:
                        raise UpdaterV2Error("ha_data_backup_external_state_unsupported")
                    active_config_mounted = True
                elif not resolved_source.is_dir():
                    raise UpdaterV2Error("ha_data_backup_external_state_unsupported")
            normalized.append((dest_raw, str(resolved_source), rw))
        if config_root_matches != 1:
            raise UpdaterV2Error("ha_data_backup_external_state_unsupported")
        if (
            not active_config_mounted
            and (resolved_root / "configuration.yaml") not in allowed_config_sources
        ):
            raise UpdaterV2Error("ha_data_backup_config_unverified_unsupported")
        normalized.sort()
        return normalized

    def _validate_source_tree(self) -> dict[str, Any]:
        root = self.ha_data_root
        if root.is_symlink() or not root.is_dir():
            raise UpdaterV2Error("ha_data_backup_source_invalid")
        try:
            resolved_root = root.resolve(strict=True)
            root_stat = root.lstat()
            root_device = root_stat.st_dev
            parent_device = resolved_root.parent.stat().st_dev
        except OSError as error:
            raise UpdaterV2Error("ha_data_backup_source_invalid") from error
        if root_device != parent_device:
            raise UpdaterV2Error("ha_data_backup_external_state_unsupported")

        covering_mount = self._verify_mountinfo(resolved_root)

        verified_configs: list[tuple[str, int, int, int, int, str, str]] = []
        allowed_config_sources: set[Path] = set()
        for external_cfg in (self.product_config, *self.extra_configs):
            if external_cfg.exists() or external_cfg.is_symlink():
                metadata, payload = self._read_regular_config_file(external_cfg)
                profile = verify_official_ha_config_bytes(payload)
                resolved_cfg = external_cfg.resolve(strict=True)
                allowed_config_sources.add(resolved_cfg)
                verified_configs.append(
                    (
                        str(resolved_cfg),
                        metadata.st_dev,
                        metadata.st_ino,
                        metadata.st_size,
                        metadata.st_mtime_ns,
                        hashlib.sha256(payload).hexdigest(),
                        profile,
                    )
                )

        def _raise_walk_error(error: OSError) -> None:
            raise UpdaterV2Error("ha_data_backup_scan_failed") from error

        in_tree_yaml_paths: list[Path] = []
        for directory, names, files in os.walk(
            root, followlinks=False, onerror=_raise_walk_error
        ):
            base = Path(directory)
            for name in names + files:
                path = base / name
                try:
                    metadata = path.lstat()
                except OSError as error:
                    raise UpdaterV2Error("ha_data_backup_scan_failed") from error
                if stat.S_ISLNK(metadata.st_mode):
                    if path.suffix.lower() in {".yaml", ".yml"} or path.is_relative_to(root / "blueprints"):
                        raise UpdaterV2Error("ha_data_backup_external_state_unsupported")
                    try:
                        target = path.resolve(strict=True)
                        target.relative_to(resolved_root)
                        if target.stat().st_dev != root_device:
                            raise UpdaterV2Error(
                                "ha_data_backup_external_state_unsupported"
                            )
                    except UpdaterV2Error:
                        raise
                    except (OSError, ValueError) as error:
                        raise UpdaterV2Error(
                            "ha_data_backup_external_state_unsupported"
                        ) from error
                    continue
                if stat.S_ISREG(metadata.st_mode) and metadata.st_nlink != 1:
                    raise UpdaterV2Error("ha_data_backup_external_state_unsupported")
                if not (
                    stat.S_ISDIR(metadata.st_mode)
                    or stat.S_ISREG(metadata.st_mode)
                ):
                    raise UpdaterV2Error(
                        "ha_data_backup_special_file_unsupported"
                    )
                elif metadata.st_dev != root_device:
                    raise UpdaterV2Error(
                        "ha_data_backup_external_state_unsupported"
                    )
                if (
                    stat.S_ISREG(metadata.st_mode)
                    and path.suffix.lower() in {".yaml", ".yml"}
                ):
                    in_tree_yaml_paths.append(path)

        stub_configs: list[tuple[str, int, int, int, int]] = []
        for path in sorted(in_tree_yaml_paths):
            rel = path.relative_to(root)
            metadata, payload = self._read_regular_config_file(path)
            if rel == Path("configuration.yaml"):
                if payload == b"":
                    if not allowed_config_sources:
                        raise UpdaterV2Error(
                            "ha_data_backup_config_unverified_unsupported"
                        )
                    stub_configs.append(
                        (
                            str(rel),
                            metadata.st_dev,
                            metadata.st_ino,
                            metadata.st_size,
                            metadata.st_mtime_ns,
                        )
                    )
                else:
                    profile = verify_official_ha_config_bytes(payload)
                    resolved_cfg = path.resolve(strict=True)
                    allowed_config_sources.add(resolved_cfg)
                    verified_configs.append(
                        (
                            str(resolved_cfg),
                            metadata.st_dev,
                            metadata.st_ino,
                            metadata.st_size,
                            metadata.st_mtime_ns,
                            hashlib.sha256(payload).hexdigest(),
                            profile,
                        )
                    )
            else:
                if len(rel.parts) == 1 and rel.name in ALLOWED_EMPTY_HA_YAML_NAMES:
                    _verify_empty_ha_yaml_stub(payload)
                elif not (len(rel.parts) >= 2 and rel.parts[0] == "blueprints"):
                    raise UpdaterV2Error("ha_data_backup_external_state_unsupported")
                stub_configs.append(
                    (
                        str(rel),
                        metadata.st_dev,
                        metadata.st_ino,
                        metadata.st_size,
                        metadata.st_mtime_ns,
                    )
                )

        if not verified_configs:
            raise UpdaterV2Error("ha_data_backup_config_unverified_unsupported")

        container_mounts = self._verify_container_mounts(
            resolved_root, allowed_config_sources
        )
        database_proof = self._inspect_ha_database(root)

        verified_configs.sort()
        stub_configs.sort()
        return {
            "root": (str(resolved_root), root_stat.st_dev, root_stat.st_ino),
            "covering_mount": covering_mount,
            "configs": verified_configs,
            "stubs": stub_configs,
            "container_mounts": container_mounts,
            "database": database_proof,
        }

    def _inspect_ha_database(self, data_root: Path) -> dict[str, Any] | None:
        database = data_root / HA_DATABASE_NAME
        sidecars = [
            Path(str(database) + suffix) for suffix in ("-wal", "-journal", "-shm")
        ]
        present_sidecars = [
            path for path in sidecars if path.exists() or path.is_symlink()
        ]
        if not database.exists() and not database.is_symlink() and not present_sidecars:
            if self._is_verified_fresh_install(data_root):
                return None
            raise UpdaterV2Error("ha_data_backup_database_missing_unsupported")
        if database.is_symlink() or not database.is_file():
            raise UpdaterV2Error("ha_data_backup_sqlite_invalid")
        try:
            db_stat = database.lstat()
            if not stat.S_ISREG(db_stat.st_mode) or db_stat.st_nlink != 1:
                raise UpdaterV2Error("ha_data_backup_sqlite_invalid")
            with database.open("rb") as stream:
                header = stream.read(100)
        except UpdaterV2Error:
            raise
        except OSError as error:
            raise UpdaterV2Error("ha_data_backup_sqlite_check_failed") from error
        if len(header) < len(SQLITE_HEADER_PREFIX) or not header.startswith(
            SQLITE_HEADER_PREFIX
        ):
            raise UpdaterV2Error("ha_data_backup_sqlite_invalid")
        sidecar_info: list[tuple[str, int, int, int, int]] = []
        for path in present_sidecars:
            if path.is_symlink() or not path.is_file():
                raise UpdaterV2Error("ha_data_backup_sqlite_invalid")
            try:
                sc_stat = path.lstat()
            except OSError as error:
                raise UpdaterV2Error("ha_data_backup_sqlite_check_failed") from error
            if not stat.S_ISREG(sc_stat.st_mode) or sc_stat.st_nlink != 1:
                raise UpdaterV2Error("ha_data_backup_sqlite_invalid")
            sidecar_info.append(
                (
                    path.name,
                    sc_stat.st_dev,
                    sc_stat.st_ino,
                    sc_stat.st_size,
                    sc_stat.st_mtime_ns,
                )
            )
        sidecar_info.sort()
        return {
            "name": HA_DATABASE_NAME,
            "stat": (
                db_stat.st_dev,
                db_stat.st_ino,
                db_stat.st_size,
                db_stat.st_mtime_ns,
            ),
            "header_sha256": hashlib.sha256(header).hexdigest(),
            "sidecars": sidecar_info,
        }

    def _openssl_argv(self, *, pass_fd: int, decrypt: bool) -> list[str]:
        argv = [
            self.openssl_binary,
            "enc",
            "-aes-256-ctr",
            "-pbkdf2",
            "-iter",
            str(BACKUP_PBKDF2_ITERATIONS),
            "-md",
            "sha256",
            "-salt",
            "-pass",
            f"fd:{pass_fd}",
        ]
        if decrypt:
            argv.append("-d")
        return argv

    def _verify_sqlite(self, data_root: Path) -> None:
        info = self._inspect_ha_database(data_root)
        if info is None:
            return
        self._verify_database(data_root / HA_DATABASE_NAME)

    def _verify_database(self, database: Path) -> None:
        sidecars = [Path(str(database) + suffix) for suffix in ("-wal", "-journal", "-shm")]
        present = [path for path in sidecars if path.exists() or path.is_symlink()]
        if not database.exists() and not present:
            return
        if any(path.is_symlink() or not path.is_file() for path in [database, *present]):
            raise UpdaterV2Error("ha_data_backup_sqlite_invalid")
        try:
            if present:
                work = self.work_root.lstat()
                if (not stat.S_ISDIR(work.st_mode) or work.st_uid != os.geteuid()
                    or stat.S_IMODE(work.st_mode) & 0o077):
                    raise UpdaterV2Error("ha_data_backup_work_directory_invalid")
                with tempfile.TemporaryDirectory(prefix=".ha-sqlite-", dir=self.work_root) as directory:
                    scratch = Path(directory)
                    for path in [database, *present]:
                        if not path.name.endswith("-shm"):
                            shutil.copyfile(path, scratch / path.name)
                    self._quick_check((scratch / database.name).as_uri() + "?mode=rw")
            else:
                self._quick_check(database.as_uri() + "?mode=ro&immutable=1")
        except (OSError, sqlite3.Error) as error:
            raise UpdaterV2Error("ha_data_backup_sqlite_check_failed") from error

    @staticmethod
    def _quick_check(uri: str) -> None:
        connection = sqlite3.connect(uri, uri=True, timeout=10.0)
        try:
            if connection.execute("PRAGMA integrity_check").fetchall() != [("ok",)]:
                raise UpdaterV2Error("ha_data_backup_sqlite_integrity_failed")
        finally:
            connection.close()

    def _tar_pipeline(
        self,
        stream: BinaryIO,
        passphrase: bytes,
        tar_args: list[str],
        *,
        decrypt: bool,
        hash_listing: bool = False,
        authenticated_blocks: list[bytes] | None = None,
        required_members: dict[str, int] | None = None,
    ) -> str:
        if authenticated_blocks is not None and (not decrypt or hash_listing):
            raise ValueError("authenticated blocks require a decrypt pipeline without output capture")
        read_fd, write_fd = os.pipe()
        processes: list[subprocess.Popen[bytes]] = []
        try:
            with os.fdopen(write_fd, "wb") as writer:
                writer.write(passphrase + b"\n")
            crypto = self._openssl_argv(pass_fd=read_fd, decrypt=decrypt)
            tar = [self.tar_binary, *tar_args]
            producer_input = stream if decrypt else subprocess.DEVNULL
            if authenticated_blocks is not None:
                producer_input = subprocess.PIPE
            producer = subprocess.Popen(
                crypto if decrypt else tar,
                stdin=producer_input,
                stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                pass_fds=(read_fd,) if decrypt else (),
            )
            processes.append(producer)
            assert producer.stdout is not None
            try:
                consumer = subprocess.Popen(
                    tar if decrypt else crypto,
                    stdin=producer.stdout,
                    stdout=subprocess.PIPE if hash_listing else (subprocess.DEVNULL if decrypt else stream),
                    stderr=subprocess.DEVNULL,
                    pass_fds=() if decrypt else (read_fd,),
                )
                processes.append(consumer)
            finally:
                producer.stdout.close()
            if authenticated_blocks is not None:
                assert producer.stdin is not None
                with producer.stdin as sink:
                    self._feed_authenticated(stream, sink, authenticated_blocks)
            digest = hashlib.sha256()
            observed_members: dict[str, int] = {}
            remainder = b""
            if consumer.stdout is not None:
                with consumer.stdout as listing:
                    while block := listing.read(1024 * 1024):
                        digest.update(block)
                        if required_members:
                            chunk = remainder + block
                            lines = chunk.split(b"\n")
                            remainder = lines.pop()
                            self._collect_tar_listing_members(
                                lines, required_members, observed_members
                            )
                    if required_members and remainder:
                        self._collect_tar_listing_members(
                            [remainder], required_members, observed_members
                        )
            if consumer.wait() != 0 or producer.wait() != 0:
                raise UpdaterV2Error("ha_data_backup_archive_pipeline_failed")
            if required_members:
                for member, expected_size in required_members.items():
                    if observed_members.get(member) != expected_size:
                        raise UpdaterV2Error("ha_data_backup_database_member_missing")
            return digest.hexdigest()
        except OSError as error:
            raise UpdaterV2Error("ha_data_backup_archive_io_failed") from error
        finally:
            os.close(read_fd)
            for process in processes:
                if process.poll() is None:
                    process.kill()
                process.wait()

    @staticmethod
    def _collect_tar_listing_members(
        lines: list[bytes],
        required_members: dict[str, int],
        observed_members: dict[str, int],
    ) -> None:
        for line in lines:
            if not line.startswith(b"-"):
                continue
            parts = line.split(None, 5)
            if len(parts) != 6:
                continue
            size_raw = parts[2]
            if not size_raw.isdigit():
                continue
            member_name = parts[5].decode("utf-8", errors="replace")
            if member_name in required_members:
                observed_members[member_name] = int(size_raw)

    @staticmethod
    def _feed_authenticated(stream: BinaryIO, sink: BinaryIO, blocks: list[bytes]) -> None:
        # The removable file may change after authentication. Pass only bytes
        # from the authenticated read to the extraction process.
        stream.seek(0)
        for expected in blocks:
            block = stream.read(ARCHIVE_BLOCK_BYTES)
            if hashlib.sha256(block).digest() != expected:
                raise UpdaterV2Error("ha_data_backup_archive_changed")
            sink.write(block)
        if stream.read(1):
            raise UpdaterV2Error("ha_data_backup_archive_changed")

    @staticmethod
    def _ciphertext_identity(
        stream: BinaryIO, mac_key: bytes, transaction_id: str, manifest_sha: str,
        *, expected_size: int, blocks: list[bytes] | None = None,
    ) -> tuple[str, str]:
        digest = hashlib.sha256()
        tag = hmac.new(mac_key, digestmod=hashlib.sha256)
        tag.update(
            b"gh.n3w.ha-backup.auth.v1\x00"
            + transaction_id.encode("ascii") + b"\x00" + manifest_sha.encode("ascii") + b"\x00"
        )
        stream.seek(0)
        remaining = expected_size
        while remaining:
            block = stream.read(min(ARCHIVE_BLOCK_BYTES, remaining))
            if not block:
                raise UpdaterV2Error("ha_data_backup_identity_drift")
            remaining -= len(block)
            digest.update(block)
            tag.update(block)
            if blocks is not None:
                blocks.append(hashlib.sha256(block).digest())
        if stream.read(1):
            raise UpdaterV2Error("ha_data_backup_identity_drift")
        return digest.hexdigest(), tag.hexdigest()

    def _manifest(
        self,
        stream: BinaryIO,
        passphrase: bytes,
        *,
        required_members: dict[str, int] | None = None,
    ) -> str:
        stream.seek(0)
        return self._tar_pipeline(
            stream, passphrase,
            ["--list", "--verbose", "--full-time", "--utc", "--quoting-style=escape",
             "--numeric-owner", "--gzip", "--file=-"],
            decrypt=True, hash_listing=True, required_members=required_members,
        )

    @staticmethod
    def _required_archive_members(proof: dict[str, Any] | None) -> dict[str, int] | None:
        if proof is None or proof.get("database") is None:
            return None
        db_info = proof["database"]
        members = {f"./{db_info['name']}": int(db_info["stat"][2])}
        for name, _dev, _ino, size, _mtime in db_info["sidecars"]:
            if name.endswith(("-wal", "-journal")):
                members[f"./{name}"] = int(size)
        return members

    @staticmethod
    def _metadata(
        transaction_id: str, record: HaDataBackupRecord, tag: str
    ) -> dict[str, object]:
        return {
            "schema": BACKUP_SCHEMA,
            "transaction_id_sha256": transaction_id,
            "archive_name": BACKUP_ARCHIVE_NAME,
            "archive_sha256": record.archive_sha256,
            "archive_size_bytes": record.archive_size_bytes,
            "manifest_sha256": record.manifest_sha256,
            "encryption": BACKUP_ENCRYPTION,
            "authentication": BACKUP_AUTHENTICATION,
            "key_derivation": BACKUP_KEY_DERIVATION,
            "auth_tag_sha256": tag,
        }

    @staticmethod
    def _file(directory: int, name: str, *, create: bool = False) -> BinaryIO:
        flags = os.O_NOFOLLOW | os.O_NONBLOCK
        flags |= os.O_RDWR | os.O_CREAT | os.O_EXCL if create else os.O_RDONLY
        fd = os.open(name, flags, 0o600, dir_fd=directory)
        stream = os.fdopen(fd, "r+b" if create else "rb", buffering=0)
        entry = os.fstat(fd)
        if (
            not stat.S_ISREG(entry.st_mode) or entry.st_nlink != 1
            or entry.st_uid != os.geteuid() or stat.S_IMODE(entry.st_mode) != 0o600
            or entry.st_dev != os.fstat(directory).st_dev
        ):
            stream.close()
            raise UpdaterV2Error("ha_data_backup_file_identity_invalid")
        return stream

    def measure_archive_size(self, transaction_id: str, *, verify_sqlite: bool = True) -> int:
        """Count the exact quiesced backup stream without writing it to removable media."""
        before_proof = self._validate_source_tree()
        if verify_sqlite:
            self._verify_sqlite(self.ha_data_root)
        passphrase, _ = self._keys(transaction_id)
        read_fd, write_fd = os.pipe()
        processes: list[subprocess.Popen[bytes]] = []
        try:
            with os.fdopen(write_fd, "wb") as writer:
                writer.write(passphrase + b"\n")
            producer = subprocess.Popen(
                [
                    self.tar_binary,
                    "--create", "--gzip", "--file=-", "--numeric-owner", "--one-file-system",
                    "--directory", str(self.ha_data_root), ".",
                ],
                stdin=subprocess.DEVNULL,
                stdout=subprocess.PIPE,
                stderr=subprocess.DEVNULL,
            )
            processes.append(producer)
            assert producer.stdout is not None
            try:
                consumer = subprocess.Popen(
                    self._openssl_argv(pass_fd=read_fd, decrypt=False),
                    stdin=producer.stdout,
                    stdout=subprocess.PIPE,
                    stderr=subprocess.DEVNULL,
                    pass_fds=(read_fd,),
                )
                processes.append(consumer)
            finally:
                producer.stdout.close()
            assert consumer.stdout is not None
            total = 0
            with consumer.stdout as output:
                while block := output.read(ARCHIVE_BLOCK_BYTES):
                    total += len(block)
            if consumer.wait() != 0 or producer.wait() != 0 or total <= 0:
                raise UpdaterV2Error("ha_data_backup_measurement_failed")
            if before_proof is not None:
                after_proof = self._validate_source_tree()
                if after_proof != before_proof:
                    raise UpdaterV2Error("ha_data_backup_source_drift")
                self._preflight_proofs[transaction_id] = before_proof
            return total
        except OSError as error:
            raise UpdaterV2Error("ha_data_backup_measurement_failed") from error
        finally:
            try:
                os.close(read_fd)
            except OSError:
                pass
            for process in processes:
                if process.poll() is None:
                    process.kill()
                process.wait()

    def create(self, directory: int, transaction_id: str) -> HaDataBackupRecord:
        """Seal the snapshot. The install controller reopens it before admission."""
        before_proof = self._validate_source_tree()
        if (
            before_proof is not None
            and transaction_id in self._preflight_proofs
            and self._preflight_proofs[transaction_id] != before_proof
        ):
            raise UpdaterV2Error("ha_data_backup_source_drift")
        self._verify_sqlite(self.ha_data_root)
        passphrase, mac_key = self._keys(transaction_id)
        required_members = self._required_archive_members(before_proof)
        archive_created = False
        try:
            with self._file(directory, BACKUP_ARCHIVE_NAME, create=True) as archive:
                archive_created = True
                self._tar_pipeline(
                    archive, passphrase,
                    ["--create", "--gzip", "--file=-", "--numeric-owner", "--one-file-system",
                     "--directory", str(self.ha_data_root), "."],
                    decrypt=False,
                )
                os.fsync(archive.fileno())
                manifest = self._manifest(
                    archive, passphrase, required_members=required_members
                )
                archive.seek(0)
                self._tar_pipeline(
                    archive, passphrase,
                    ["--compare", "--numeric-owner", "--gzip", "--file=-",
                     "--directory", str(self.ha_data_root)],
                    decrypt=True,
                )
                if before_proof is not None:
                    after_proof = self._validate_source_tree()
                    if after_proof != before_proof:
                        raise UpdaterV2Error("ha_data_backup_source_drift")
                archive_size = os.fstat(archive.fileno()).st_size
                digest, tag = self._ciphertext_identity(
                    archive, mac_key, transaction_id, manifest, expected_size=archive_size,
                )
                record = HaDataBackupRecord(
                    archive_sha256=digest, archive_size_bytes=archive_size,
                    manifest_sha256=manifest, verified=True, fsynced=True,
                    consistent_preupgrade_point=True, complete_production_config=True,
                    storage_integrity_verified=True, ownership_metadata_present=True,
                    confidentiality_protected=True, authenticity_protected=True,
                    unsupported_external_state=False,
                )
            with self._file(directory, BACKUP_METADATA_NAME, create=True) as metadata:
                metadata.write(canonical(self._metadata(transaction_id, record, tag)) + b"\n")
                metadata.flush()
                os.fsync(metadata.fileno())
            os.fsync(directory)
            return record
        except BaseException:
            if archive_created:
                try:
                    os.unlink(BACKUP_ARCHIVE_NAME, dir_fd=directory)
                except OSError:
                    pass
            raise

    def verify(self, directory: int, transaction_id: str, record: HaDataBackupRecord) -> HaDataBackupRecord:
        with self._authenticated_archive(directory, transaction_id, record):
            return record

    @contextmanager
    def _authenticated_archive(
        self, directory: int, transaction_id: str, record: HaDataBackupRecord,
        *, blocks: list[bytes] | None = None,
    ) -> Iterator[tuple[BinaryIO, bytes]]:
        validate_backup_record(record)
        passphrase, mac_key = self._keys(transaction_id)
        with self._file(directory, BACKUP_METADATA_NAME) as metadata:
            raw = metadata.read(BACKUP_METADATA_MAX_BYTES + 1)
        try:
            if len(raw) > BACKUP_METADATA_MAX_BYTES:
                raise ValueError("oversized metadata")
            stored = json.loads(raw)
        except (UnicodeError, ValueError) as error:
            raise UpdaterV2Error("ha_data_backup_metadata_invalid") from error
        with self._file(directory, BACKUP_ARCHIVE_NAME) as archive:
            before = os.fstat(archive.fileno())
            if before.st_size != record.archive_size_bytes:
                raise UpdaterV2Error("ha_data_backup_identity_drift")
            digest, tag = self._ciphertext_identity(
                archive, mac_key, transaction_id, record.manifest_sha256,
                expected_size=record.archive_size_bytes, blocks=blocks,
            )
            if digest != record.archive_sha256:
                raise UpdaterV2Error("ha_data_backup_archive_hash_mismatch")
            observed_tag = stored.get("auth_tag_sha256") if isinstance(stored, dict) else None
            if (
                not isinstance(observed_tag, str) or SHA256.fullmatch(observed_tag) is None
                or not hmac.compare_digest(tag, observed_tag)
                or stored != self._metadata(transaction_id, record, tag)
            ):
                raise UpdaterV2Error("ha_data_backup_authentication_failed")
            # Staged restore compares the extracted tree using the same authenticated
            # bytes. Standalone readback independently checks the tar listing.
            if blocks is None and self._manifest(archive, passphrase) != record.manifest_sha256:
                raise UpdaterV2Error("ha_data_backup_manifest_hash_mismatch")
            yield archive, passphrase
            after = os.stat(BACKUP_ARCHIVE_NAME, dir_fd=directory, follow_symlinks=False)
            if (
                not os.path.samestat(before, after) or before.st_size != after.st_size
                or before.st_ctime_ns != after.st_ctime_ns
                or before.st_mtime_ns != after.st_mtime_ns
            ):
                raise UpdaterV2Error("ha_data_backup_archive_changed")

    def restore_to_stage(
        self, directory: int, transaction_id: str, record: HaDataBackupRecord, destination: Path,
    ) -> None:
        """Materialize into a fresh directory under a private host scratch parent."""
        blocks: list[bytes] = []
        with self._authenticated_archive(directory, transaction_id, record, blocks=blocks) as (
            archive, passphrase,
        ):
            destination.mkdir(mode=0o700)
            common = ["--numeric-owner", "--gzip", "--file=-", "--directory", str(destination)]
            self._tar_pipeline(
                archive, passphrase,
                ["--extract", "--same-permissions", "--delay-directory-restore", *common],
                decrypt=True, authenticated_blocks=blocks,
            )
            self._verify_sqlite(destination)
            self._tar_pipeline(
                archive, passphrase, ["--compare", *common],
                decrypt=True, authenticated_blocks=blocks,
            )
            self._sync_staged_tree(destination)

    @staticmethod
    def _sync_staged_tree(root: Path) -> None:
        def raise_walk_error(error: OSError) -> None:
            raise error

        for directory, _, files in os.walk(root, topdown=False, onerror=raise_walk_error):
            base = Path(directory)
            for name in [*files, "."]:
                path = base / name
                metadata = path.lstat()
                if stat.S_ISLNK(metadata.st_mode):
                    continue
                flags = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK
                if stat.S_ISDIR(metadata.st_mode):
                    flags |= os.O_DIRECTORY
                elif not stat.S_ISREG(metadata.st_mode):
                    raise UpdaterV2Error("ha_data_restore_special_file_unsupported")
                fd = os.open(path, flags)
                try:
                    os.fsync(fd)
                finally:
                    os.close(fd)
