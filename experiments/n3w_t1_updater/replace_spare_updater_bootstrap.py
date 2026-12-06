"""Controlled replacement, verification, and rollback of the spare T1 Updater fixed launcher."""

from __future__ import annotations

import base64
import fcntl
import hashlib
import json
import os
import platform
import re
import stat
import subprocess
import sys
import tempfile
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

APPROVAL_ID = "R9-05-SPARE-BOOTSTRAP-LOCK-REPAIR-REPLACE"
HOST_FINGERPRINT = "SHA256:LmyuK0O6XX0IGPpTtBdaa/WEQgd7Msr0Swv4hubkqQE"
OLD_SOURCE_HEAD = "80e45af247bf260c2bd54e51acb7689a93d7bdeb"
OLD_ENTRY_SHA = "5be405c104cd1c72aaf21ab788666ceec77b10eca15fbe29d8776bb2e8b09e26"
OLD_MANIFEST_SHA = "65dd3db1ca66434ecf8fbfd9898841d9f758567a2799724d2455c935072e3bf5"
NEW_SOURCE_HEAD = "d9780d30e128bb0cfbd7258f1c3147d450fc92f3"
NEW_ENTRY_SHA = "5d021fdcde835d8e24cff667c3cf9a25245f81c3c60d62f4f87c36430f4fdf47"
NEW_MANIFEST_SHA = "a352a356d7afb8f227f2e210b6a93d0689d0da86c439b870c779e81875dd8179"
SLOT_VERSION = "0.2.0"
SLOT_SHA = "3f3d275d7e2839fe29d06ce4b69603d2a60339ad0768fce4357cb32d3db8fa05"
BOOTSTRAP_SCHEMA = "gh.n3w-t1-updater-bootstrap-install/1"
ACTIVATION_SCHEMA = "gh.n3w-t1-core-updater-activation/1"
INSTALLED_SCHEMA = "gh.n3w-t1-core-updater-installed/1"
MIGRATION_SCHEMA = "gh.n3w-t1-updater-migration/1"
RECOVERY_UNITS = {
    "n3w-t1-updater-recovery.service": "e7fb65249a61f28995fe920e60d9088af86d939892b6cbaaf2af6fd0ccbea0aa",
    "n3w-t1-updater-recovery.timer": "5227c20afc19dff89664d10bc01136d1a51d1770b919002cda264a06f8e2b4b4",
}
REQUIRED_ACTIVE_UNITS = (
    "n3w-t1-updater-recovery.timer",
    "n3w-t1-ha-ota-ipc.socket",
    "n3w-t1-ha-recovery-retry.timer",
)
REQUIRED_ENABLED_UNITS = (
    "n3w-t1-updater-recovery.service",
    "n3w-t1-updater-recovery.timer",
    "n3w-t1-ha-recovery-startup.service",
    "n3w-t1-ha-recovery-retry.timer",
    "n3w-t1-ha-ota-ipc.socket",
)
CAPABILITY_CHECKS = (
    ("--manager-recovery-capability", "MANAGER_RECOVERY_GUARD_V2"),
    ("--manager-target-acceptance-capability", "MANAGER_TARGET_ACCEPTANCE_V1"),
)
SLOT_GUARDS = (
    "--check-application-start",
    "--check-broker-start",
    "--check-broker-cert-lifecycle",
)
SIZE_LIMIT = 8 * 1024 * 1024
BACKUP_SUBDIR = "bootstrap-repair-backup-r9-05"
BOOT_ID = Path("/proc/sys/kernel/random/boot_id")


@dataclass(frozen=True)
class HostLayout:
    host_root: Path = Path("/")
    owner_uid: int = 0
    owner_gid: int = 0
    python_bin: str = "/usr/bin/python3"
    expected_slot_sha: str = SLOT_SHA

    @property
    def entry(self) -> Path:
        return self.host_root / "opt/n3w-t1-core-updater/ha-recovery.pyz"

    @property
    def releases(self) -> Path:
        return self.host_root / "opt/n3w-t1-core-updater/releases"

    @property
    def slot(self) -> Path:
        return self.releases / SLOT_VERSION / "ha-recovery.pyz"

    @property
    def state(self) -> Path:
        return self.host_root / "var/lib/n3w-t1-core-updater"

    @property
    def manifest(self) -> Path:
        return self.state / "updater-bootstrap.json"

    @property
    def backup_dir(self) -> Path:
        return self.state / BACKUP_SUBDIR

    @property
    def backup_entry(self) -> Path:
        return self.backup_dir / "ha-recovery.pyz"

    @property
    def backup_manifest(self) -> Path:
        return self.backup_dir / "updater-bootstrap.json"

    @property
    def systemd_dir(self) -> Path:
        return self.host_root / "etc/systemd/system"


def require(condition: bool, reason: str) -> None:
    if not condition:
        raise RuntimeError(reason)


def digest(raw: bytes) -> str:
    return hashlib.sha256(raw).hexdigest()


def reason(error: Exception) -> str:
    message = str(error)
    return message if re.fullmatch(r"[a-z][a-z0-9_]{2,80}", message) else type(error).__name__


def run(*command: str, timeout: int = 20) -> subprocess.CompletedProcess[str]:
    return subprocess.run(command, check=False, capture_output=True, text=True, timeout=timeout)


def _sync_directory(path: Path) -> None:
    fd = os.open(path, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def _check_parents(path: Path, layout: HostLayout) -> None:
    root = layout.host_root.resolve()
    current = path.parent
    while True:
        metadata = current.lstat()
        require(
            stat.S_ISDIR(metadata.st_mode)
            and metadata.st_uid == layout.owner_uid
            and not (metadata.st_mode & 0o022),
            "bootstrap_directory_untrusted",
        )
        if current == root or current == current.parent:
            break
        current = current.parent


def _check_private_dir(path: Path, layout: HostLayout) -> None:
    _check_parents(path, layout)
    metadata = path.lstat()
    require(
        stat.S_ISDIR(metadata.st_mode)
        and metadata.st_uid == layout.owner_uid
        and metadata.st_gid == layout.owner_gid
        and stat.S_IMODE(metadata.st_mode) == 0o700,
        "bootstrap_private_directory_untrusted",
    )


def read_exact(path: Path, mode: int, layout: HostLayout, *, absent: bool = False) -> bytes | None:
    try:
        path.lstat()
    except FileNotFoundError:
        if absent:
            return None
        raise RuntimeError("bootstrap_file_missing") from None
    _check_parents(path, layout)
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(fd, "rb") as stream:
        metadata = os.fstat(stream.fileno())
        require(
            stat.S_ISREG(metadata.st_mode)
            and metadata.st_uid == layout.owner_uid
            and metadata.st_gid == layout.owner_gid
            and stat.S_IMODE(metadata.st_mode) == mode
            and metadata.st_nlink == 1
            and 0 < metadata.st_size <= SIZE_LIMIT,
            "bootstrap_file_metadata_untrusted",
        )
        raw = stream.read(SIZE_LIMIT + 1)
        require(len(raw) == metadata.st_size, "bootstrap_file_size_changed")
        return raw


def _clear_staging(path: Path, layout: HostLayout) -> Path:
    temporary = path.with_name(f".{path.name}.bootstrap-repair-part")
    try:
        metadata = temporary.lstat()
    except FileNotFoundError:
        return temporary
    require(
        stat.S_ISREG(metadata.st_mode)
        and metadata.st_uid == layout.owner_uid
        and metadata.st_gid == layout.owner_gid
        and metadata.st_nlink == 1
        and stat.S_IMODE(metadata.st_mode) in (0o600, 0o644),
        "bootstrap_staging_file_untrusted",
    )
    temporary.unlink()
    return temporary


def publish(path: Path, raw: bytes, mode: int, layout: HostLayout) -> None:
    _check_parents(path, layout)
    temporary = _clear_staging(path, layout)
    fd = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
    try:
        with os.fdopen(fd, "wb") as stream:
            os.fchmod(stream.fileno(), mode)
            stream.write(raw)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, path)
        _sync_directory(path.parent)
        require(read_exact(path, mode, layout) == raw, "bootstrap_write_readback_failed")
    finally:
        temporary.unlink(missing_ok=True)


def ensure_backup_dir(layout: HostLayout) -> None:
    _check_private_dir(layout.state, layout)
    layout.backup_dir.mkdir(mode=0o700, exist_ok=True)
    _check_private_dir(layout.backup_dir, layout)
    _sync_directory(layout.state)


def _unique_fields(pairs: list[tuple[str, object]]) -> dict:
    result = {}
    for key, value in pairs:
        require(key not in result, "bootstrap_manifest_duplicate_key")
        result[key] = value
    return result


def parse_manifest(raw: bytes, *, expected_source: str, expected_entry_sha: str) -> dict:
    doc = json.loads(raw, object_pairs_hook=_unique_fields)
    expected_files = {"ha-recovery.pyz": expected_entry_sha, **RECOVERY_UNITS}
    require(
        isinstance(doc, dict)
        and doc == {"schema": BOOTSTRAP_SCHEMA, "source_head": expected_source, "files": expected_files},
        "bootstrap_manifest_binding_invalid",
    )
    return doc


def validate_candidate(new_entry: bytes, new_manifest: bytes) -> None:
    require(digest(new_entry) == NEW_ENTRY_SHA, "candidate_entry_sha_mismatch")
    require(digest(new_manifest) == NEW_MANIFEST_SHA, "candidate_manifest_sha_mismatch")
    parse_manifest(new_manifest, expected_source=NEW_SOURCE_HEAD, expected_entry_sha=NEW_ENTRY_SHA)


def verify_device_identity(report: dict) -> None:
    require(
        os.geteuid() == 0 and platform.system() == "Linux" and platform.machine() in {"aarch64", "arm64"},
        "spare_root_arm64_required",
    )
    key = run("/usr/bin/ssh-keygen", "-lf", "/etc/ssh/ssh_host_ed25519_key.pub", "-E", "sha256")
    fields = key.stdout.split()
    require(key.returncode == 0 and len(fields) > 1 and fields[1] == HOST_FINGERPRINT, "spare_t1_identity_mismatch")
    report["spare_identity"] = "MATCH"
    report["boot_id_sha256"] = digest(BOOT_ID.read_bytes().strip())


def verify_slot_and_units(layout: HostLayout, report: dict, *, check_systemd: bool = True) -> None:
    _check_private_dir(layout.state, layout)
    activation = json.loads(
        read_exact(layout.state / "updater-activation.json", 0o600, layout),
        object_pairs_hook=_unique_fields,
    )
    installed = json.loads(
        read_exact(layout.state / "updater-installed.json", 0o600, layout),
        object_pairs_hook=_unique_fields,
    )
    migration_raw = read_exact(layout.state / "updater-migration.json", 0o600, layout, absent=True)
    if migration_raw is not None:
        migration = json.loads(migration_raw, object_pairs_hook=_unique_fields)
        require(
            migration.get("schema") == MIGRATION_SCHEMA and migration.get("phase") == "COMMITTED",
            "updater_migration_not_committed",
        )
    require(
        activation.get("schema") == ACTIVATION_SCHEMA
        and activation.get("phase") in {"COMMITTED", "ROLLED_BACK"}
        and activation.get("accepted") == {"version": SLOT_VERSION, "pyz_sha256": layout.expected_slot_sha},
        "updater_activation_unexpected",
    )
    require(
        installed.get("schema") == INSTALLED_SCHEMA
        and installed.get("updater_version") == SLOT_VERSION
        and installed.get("updater_pyz_sha256") == layout.expected_slot_sha
        and installed.get("highest_accepted_version") == SLOT_VERSION,
        "updater_installed_unexpected",
    )
    slot_raw = read_exact(layout.slot, 0o644, layout)
    require(digest(slot_raw) == layout.expected_slot_sha, "updater_slot_sha_mismatch")
    for unit_name, expected_sha in RECOVERY_UNITS.items():
        unit_raw = read_exact(layout.systemd_dir / unit_name, 0o644, layout)
        require(digest(unit_raw) == expected_sha, "updater_recovery_unit_drift")
    report.update(
        installed_version=SLOT_VERSION,
        highest_accepted_version=SLOT_VERSION,
        activation_phase=activation["phase"],
        slot_sha256=layout.expected_slot_sha,
        recovery_units_verified=True,
    )
    if check_systemd:
        services = {}
        for unit in sorted(set(REQUIRED_ACTIVE_UNITS) | set(REQUIRED_ENABLED_UNITS) | {"n3w-t1-ha-ota-ipc.service"}):
            result = run("/usr/bin/systemctl", "show", "--property=LoadState,ActiveState,UnitFileState,MainPID", unit)
            require(result.returncode == 0, "systemctl_show_failed")
            props = dict(line.split("=", 1) for line in result.stdout.splitlines() if "=" in line)
            services[unit] = props
        for unit in REQUIRED_ACTIVE_UNITS:
            require(services[unit].get("ActiveState") == "active", "required_unit_inactive")
        for unit in REQUIRED_ENABLED_UNITS:
            require(services[unit].get("UnitFileState") == "enabled", "required_unit_not_enabled")
        pid = services["n3w-t1-ha-ota-ipc.service"].get("MainPID", "0")
        if re.fullmatch(r"[1-9][0-9]*", pid):
            argv = (Path("/proc") / pid / "cmdline").read_bytes().split(b"\0")
            require(
                len(argv) == 5 and argv[1:4] == [b"-I", os.fsencode(layout.slot), b"--serve-ipc"],
                "ipc_service_slot_mismatch",
            )
            report["ipc_process_slot_match"] = True
        else:
            report["ipc_process_slot_match"] = None
        report["systemd_units"] = {
            name: {k: v for k, v in props.items() if k in ("ActiveState", "UnitFileState", "LoadState")}
            for name, props in services.items()
        }


@contextmanager
def product_worker_lock(layout: HostLayout):
    path = layout.state / ".product-intent-worker"
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    try:
        info = os.fstat(fd)
        require(
            stat.S_ISREG(info.st_mode)
            and info.st_uid == layout.owner_uid
            and stat.S_IMODE(info.st_mode) == 0o600,
            "product_intent_worker_invalid",
        )
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError as error:
            raise RuntimeError("product_intent_worker_busy") from error
        require(os.path.samestat(info, path.lstat()), "product_intent_worker_changed")
        yield
    finally:
        os.close(fd)


def _run_entry(layout: HostLayout, target: Path, *args: str) -> subprocess.CompletedProcess[str]:
    return run(layout.python_bin, "-IB", str(target), *args, timeout=25)


def verify_locked_guards(
    layout: HostLayout,
    host,
    *,
    entry_runner=_run_entry,
) -> dict:
    """Verify repaired guard probes succeed while the parent holds the business state lock."""
    host.require_manager_recovery_guard()
    capabilities = {}
    for flag, expected in CAPABILITY_CHECKS:
        result = entry_runner(layout, layout.entry, flag)
        require(result.returncode == 0 and result.stdout.strip() == expected, "locked_capability_guard_failed")
        capabilities[flag] = expected
    guards = {}
    for flag in SLOT_GUARDS:
        result = entry_runner(layout, layout.entry, flag)
        require(result.returncode == 0, "locked_slot_guard_failed")
        guards[flag] = "PASS"
    # Negative control: general non-guard commands must stay blocked under the business lock.
    blocked = entry_runner(layout, layout.entry, "--product-status")
    require(
        blocked.returncode != 0 and blocked.stderr.strip() == "updater_bootstrap_io_unavailable",
        "locked_non_guard_not_blocked",
    )
    return {
        "manager_recovery_guard": "PASS",
        "capabilities": capabilities,
        "slot_guards": guards,
        "non_guard_blocked_reason": blocked.stderr.strip(),
    }


def verify_unlocked_parity(layout: HostLayout, *, entry_runner=_run_entry) -> dict:
    """Verify unlocked fixed entry matches the accepted slot on capabilities, status, and guards."""
    capabilities = {}
    for flag, expected in CAPABILITY_CHECKS:
        entry_res = entry_runner(layout, layout.entry, flag)
        slot_res = entry_runner(layout, layout.slot, flag)
        require(
            entry_res.returncode == 0
            and slot_res.returncode == 0
            and entry_res.stdout.strip() == expected
            and slot_res.stdout.strip() == expected,
            "unlocked_capability_mismatch",
        )
        capabilities[flag] = expected
    entry_status_res = entry_runner(layout, layout.entry, "--product-status")
    slot_status_res = entry_runner(layout, layout.slot, "--product-status")
    require(entry_status_res.returncode == 0 and slot_status_res.returncode == 0, "unlocked_product_status_failed")
    entry_status = json.loads(entry_status_res.stdout, object_pairs_hook=_unique_fields)
    slot_status = json.loads(slot_status_res.stdout, object_pairs_hook=_unique_fields)
    require(
        entry_status.get("schema") == "gh.n3w-t1-ota-status/1"
        and entry_status.get("transaction_state_available") is True
        and entry_status.get("active_component") is None
        and entry_status.get("components") == slot_status.get("components"),
        "unlocked_product_status_mismatch",
    )
    guards = {}
    for flag in SLOT_GUARDS:
        entry_res = entry_runner(layout, layout.entry, flag)
        slot_res = entry_runner(layout, layout.slot, flag)
        require(entry_res.returncode == 0 and slot_res.returncode == 0, "unlocked_slot_guard_failed")
        guards[flag] = "PASS"
    return {
        "capabilities": capabilities,
        "slot_guards": guards,
        "product_status_idle": True,
        "slot_parity": "MATCH",
    }


def _backup_old(layout: HostLayout, old_entry: bytes, old_manifest: bytes) -> dict:
    require(digest(old_entry) == OLD_ENTRY_SHA, "old_entry_backup_source_mismatch")
    require(digest(old_manifest) == OLD_MANIFEST_SHA, "old_manifest_backup_source_mismatch")
    parse_manifest(old_manifest, expected_source=OLD_SOURCE_HEAD, expected_entry_sha=OLD_ENTRY_SHA)
    ensure_backup_dir(layout)
    for path, raw, error_code in (
        (layout.backup_entry, old_entry, "existing_entry_backup_differs"),
        (layout.backup_manifest, old_manifest, "existing_manifest_backup_differs"),
    ):
        existing = read_exact(path, 0o600, layout, absent=True)
        if existing is None:
            publish(path, raw, 0o600, layout)
        else:
            require(existing == raw, error_code)
    readback_entry = read_exact(layout.backup_entry, 0o600, layout)
    readback_manifest = read_exact(layout.backup_manifest, 0o600, layout)
    require(
        digest(readback_entry) == OLD_ENTRY_SHA and digest(readback_manifest) == OLD_MANIFEST_SHA,
        "backup_readback_mismatch",
    )
    parse_manifest(readback_manifest, expected_source=OLD_SOURCE_HEAD, expected_entry_sha=OLD_ENTRY_SHA)
    return {
        "backup_dir": str(layout.backup_dir),
        "backup_entry_sha256": OLD_ENTRY_SHA,
        "backup_manifest_sha256": OLD_MANIFEST_SHA,
        "restore_bundle_verified": True,
    }


def _read_verified_backup(layout: HostLayout) -> tuple[bytes, bytes]:
    _check_private_dir(layout.backup_dir, layout)
    old_entry = read_exact(layout.backup_entry, 0o600, layout)
    old_manifest = read_exact(layout.backup_manifest, 0o600, layout)
    require(
        digest(old_entry) == OLD_ENTRY_SHA and digest(old_manifest) == OLD_MANIFEST_SHA,
        "verified_backup_missing_or_corrupt",
    )
    parse_manifest(old_manifest, expected_source=OLD_SOURCE_HEAD, expected_entry_sha=OLD_ENTRY_SHA)
    return old_entry, old_manifest


def _business_baseline(store, product, host) -> dict:
    from n3w_t1_core_updater_release_contract import read_accepted_release

    records, active = store.read_transaction_snapshot()
    pending = product.pending()
    require(active is None and not pending, "ota_transaction_active")
    accepted = read_accepted_release(store.root / "signed-releases")
    runtime = host._observe_runtime_bindings_v2()["runtime"]
    return {
        "accepted_release_id": accepted["release_id"],
        "stack_version": accepted["stack_version"],
        "ledger_states": {name: item["status"] if item is not None else None for name, item in records.items()},
        "running_image_ids": {name: info["image_id"] for name, info in runtime.items()},
    }


def execute(
    new_entry: bytes,
    new_manifest: bytes,
    mode: str,
    approval: str,
    *,
    layout: HostLayout | None = None,
    host=None,
    check_device: bool = True,
    check_systemd: bool = True,
    entry_runner=_run_entry,
    report: dict | None = None,
) -> dict:
    if report is None:
        report = {}
    if layout is None:
        layout = HostLayout()
    report.update(
        stage="R9-05-BOOTSTRAP-REPAIR",
        mode=mode,
        approval_id=APPROVAL_ID,
        observed_at_utc=datetime.now(UTC).isoformat(),
    )
    require(mode in {"apply", "status", "rollback"}, "bootstrap_repair_mode_invalid")
    if mode in {"apply", "rollback"}:
        require(approval == APPROVAL_ID, "bootstrap_repair_approval_invalid")
    validate_candidate(new_entry, new_manifest)
    if check_device:
        verify_device_identity(report)
    verify_slot_and_units(layout, report, check_systemd=check_systemd)

    slot_str = str(layout.slot)
    inserted = False
    if slot_str not in sys.path:
        sys.path.insert(0, slot_str)
        inserted = True
    try:
        import n3w_t1_core_updater_bootstrap as bootstrap
        from n3w_t1_core_updater_host import LocalHost
        from n3w_t1_core_updater_product_intent import ProductIntents
        from n3w_t1_core_updater_self_update import _verify_bootstrap_enrollment
        from n3w_t1_core_updater_v2_state import V2StateStore

        store = V2StateStore(layout.state)
        product = ProductIntents(store)
        if host is None:
            for name in ("DOCKER_CONTEXT", "DOCKER_TLS", "DOCKER_TLS_VERIFY"):
                os.environ.pop(name, None)
            os.environ.update(DOCKER_HOST="unix:///var/run/docker.sock", PATH="/usr/sbin:/usr/bin:/sbin:/bin")
            tempfile.tempdir = "/dev/shm"
            host = LocalHost()

        if mode == "status":
            cur_entry = read_exact(layout.entry, 0o644, layout)
            cur_manifest = read_exact(layout.manifest, 0o600, layout)
            backup_entry = read_exact(layout.backup_entry, 0o600, layout, absent=True)
            backup_manifest = read_exact(layout.backup_manifest, 0o600, layout, absent=True)
            _verify_bootstrap_enrollment(layout.state, layout.host_root)
            report.update(
                fixed_entry_sha256=digest(cur_entry),
                bootstrap_manifest_sha256=digest(cur_manifest),
                backup_entry_sha256=digest(backup_entry) if backup_entry is not None else None,
                backup_manifest_sha256=digest(backup_manifest) if backup_manifest is not None else None,
                enrollment_verified=True,
                business_baseline=_business_baseline(store, product, host),
                unlocked_verification=verify_unlocked_parity(layout, entry_runner=entry_runner),
                status="SPARE_BOOTSTRAP_STATUS_OBSERVED",
            )
            if digest(cur_entry) == NEW_ENTRY_SHA:
                with bootstrap._controller(layout.state), bootstrap.registered_maintenance_idle(layout.host_root), (
                    product_worker_lock(layout)
                ), store.lock():
                    report["locked_verification"] = verify_locked_guards(layout, host, entry_runner=entry_runner)
            return report

        baseline_before = _business_baseline(store, product, host)
        report["business_baseline_before"] = baseline_before

        with bootstrap._controller(layout.state), bootstrap.registered_maintenance_idle(layout.host_root), (
            product_worker_lock(layout)
        ), store.lock():
            bootstrap.require_updater_idle(layout.state)
            store.require_idle()
            require(not product.pending(), "ota_transaction_active")
            require(_business_baseline(store, product, host) == baseline_before, "business_baseline_changed_prewrite")

            cur_entry = read_exact(layout.entry, 0o644, layout)
            cur_manifest = read_exact(layout.manifest, 0o600, layout)
            cur_entry_sha = digest(cur_entry)
            cur_manifest_sha = digest(cur_manifest)
            report.update(
                previous_entry_sha256=cur_entry_sha,
                previous_manifest_sha256=cur_manifest_sha,
            )

            if mode == "rollback":
                require(
                    cur_entry_sha in {OLD_ENTRY_SHA, NEW_ENTRY_SHA}
                    and cur_manifest_sha in {OLD_MANIFEST_SHA, NEW_MANIFEST_SHA},
                    "bootstrap_current_state_unexpected",
                )
                old_entry, old_manifest = _read_verified_backup(layout)
                if cur_entry_sha == OLD_ENTRY_SHA and cur_manifest_sha == OLD_MANIFEST_SHA:
                    report["rollback_action"] = "ALREADY_OLD"
                else:
                    publish(layout.entry, old_entry, 0o644, layout)
                    publish(layout.manifest, old_manifest, 0o600, layout)
                    report["rollback_action"] = "RESTORED_OLD"
                require(
                    digest(read_exact(layout.entry, 0o644, layout)) == OLD_ENTRY_SHA
                    and digest(read_exact(layout.manifest, 0o600, layout)) == OLD_MANIFEST_SHA,
                    "rollback_readback_mismatch",
                )
                _verify_bootstrap_enrollment(layout.state, layout.host_root)
            else:
                if cur_entry_sha == OLD_ENTRY_SHA and cur_manifest_sha == OLD_MANIFEST_SHA:
                    report["backup"] = _backup_old(layout, cur_entry, cur_manifest)
                    mutated = False
                    try:
                        publish(layout.entry, new_entry, 0o644, layout)
                        mutated = True
                        publish(layout.manifest, new_manifest, 0o600, layout)
                        require(
                            digest(read_exact(layout.entry, 0o644, layout)) == NEW_ENTRY_SHA
                            and digest(read_exact(layout.manifest, 0o600, layout)) == NEW_MANIFEST_SHA,
                            "new_bootstrap_readback_mismatch",
                        )
                        _verify_bootstrap_enrollment(layout.state, layout.host_root)
                        report["locked_verification"] = verify_locked_guards(layout, host, entry_runner=entry_runner)
                    except Exception:
                        if mutated:
                            publish(layout.entry, cur_entry, 0o644, layout)
                            publish(layout.manifest, cur_manifest, 0o600, layout)
                            restored_ok = (
                                digest(read_exact(layout.entry, 0o644, layout)) == OLD_ENTRY_SHA
                                and digest(read_exact(layout.manifest, 0o600, layout)) == OLD_MANIFEST_SHA
                            )
                            _verify_bootstrap_enrollment(layout.state, layout.host_root)
                            report["auto_rollback"] = "RESTORED_OLD_VERIFIED" if restored_ok else "RESTORE_UNVERIFIED"
                        raise
                    report["replacement_action"] = "REPLACED"
                elif cur_entry_sha == NEW_ENTRY_SHA and cur_manifest_sha == NEW_MANIFEST_SHA:
                    _read_verified_backup(layout)
                    report["backup"] = {
                        "backup_dir": str(layout.backup_dir),
                        "backup_entry_sha256": OLD_ENTRY_SHA,
                        "backup_manifest_sha256": OLD_MANIFEST_SHA,
                        "restore_bundle_verified": True,
                    }
                    _verify_bootstrap_enrollment(layout.state, layout.host_root)
                    report["locked_verification"] = verify_locked_guards(layout, host, entry_runner=entry_runner)
                    report["replacement_action"] = "ALREADY_REPLACED"
                else:
                    raise RuntimeError("bootstrap_current_state_unexpected")

        # Unlocked post-checks after releasing the business lock.
        try:
            _verify_bootstrap_enrollment(layout.state, layout.host_root)
            report["unlocked_verification"] = verify_unlocked_parity(layout, entry_runner=entry_runner)
            verify_slot_and_units(layout, report, check_systemd=check_systemd)
            baseline_after = _business_baseline(store, product, host)
            require(baseline_after == baseline_before, "business_baseline_changed_postwrite")
            report["business_baseline_after"] = baseline_after
            if check_device:
                require(digest(BOOT_ID.read_bytes().strip()) == report["boot_id_sha256"], "boot_id_changed")
            final_entry_sha = digest(read_exact(layout.entry, 0o644, layout))
            final_manifest_sha = digest(read_exact(layout.manifest, 0o600, layout))
            expected_final = (OLD_ENTRY_SHA, OLD_MANIFEST_SHA) if mode == "rollback" else (NEW_ENTRY_SHA, NEW_MANIFEST_SHA)
            require((final_entry_sha, final_manifest_sha) == expected_final, "final_bootstrap_digest_mismatch")
            _read_verified_backup(layout)
        except Exception:
            if mode == "apply" and report.get("replacement_action") == "REPLACED":
                old_entry, old_manifest = _read_verified_backup(layout)
                with bootstrap._controller(layout.state), bootstrap.registered_maintenance_idle(layout.host_root), (
                    product_worker_lock(layout)
                ), store.lock():
                    publish(layout.entry, old_entry, 0o644, layout)
                    publish(layout.manifest, old_manifest, 0o600, layout)
                    restored_ok = (
                        digest(read_exact(layout.entry, 0o644, layout)) == OLD_ENTRY_SHA
                        and digest(read_exact(layout.manifest, 0o600, layout)) == OLD_MANIFEST_SHA
                    )
                    _verify_bootstrap_enrollment(layout.state, layout.host_root)
                    report["auto_rollback"] = "RESTORED_OLD_VERIFIED" if restored_ok else "RESTORE_UNVERIFIED"
            raise
        report.update(
            fixed_entry_sha256=final_entry_sha,
            bootstrap_manifest_sha256=final_manifest_sha,
            enrollment_verified=True,
            status=(
                "SPARE_BOOTSTRAP_ROLLED_BACK_VERIFIED"
                if mode == "rollback"
                else "SPARE_BOOTSTRAP_REPLACED_AND_VERIFIED"
            ),
        )
        return report
    finally:
        if inserted and slot_str in sys.path:
            sys.path.remove(slot_str)


def main(new_entry_b64: str, new_manifest_b64: str, mode: str, approval: str) -> int:
    report: dict = {}
    try:
        execute(
            base64.b64decode(new_entry_b64),
            base64.b64decode(new_manifest_b64),
            mode,
            approval,
            report=report,
        )
    except (KeyError, OSError, RuntimeError, TypeError, ValueError, subprocess.SubprocessError) as error:
        report.update(status="STOP", reason=reason(error))
    report["completed_at_utc"] = datetime.now(UTC).isoformat()
    print(json.dumps(report, sort_keys=True))
    return 2 if report.get("status") == "STOP" else 0
