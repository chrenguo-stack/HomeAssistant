"""Wire contracts and file primitives shared by installer and slot."""

from __future__ import annotations

import os
import re
import stat
import tempfile
from pathlib import Path
from types import MappingProxyType
from typing import Any, NamedTuple
from urllib.parse import urlsplit

from n3w_t1_core_updater_common import SERVICES_UNIT, UpdaterError
from n3w_t1_core_updater_release_contract import TRUST_SCHEMA, relative_path, signed_object, trust_key
from n3w_t1_core_updater_v2_common import UpdaterV2Error

RECOVERY_ARCHIVE = "/opt/n3w-t1-core-updater/ha-recovery.pyz"
RECOVERY_STARTUP_UNIT = "n3w-t1-ha-recovery-startup.service"
RECOVERY_RETRY_UNIT = "n3w-t1-ha-recovery-retry.service"
RECOVERY_TIMER = "n3w-t1-ha-recovery-retry.timer"
IPC_SOCKET_UNIT = "n3w-t1-ha-ota-ipc.socket"
IPC_SERVICE_UNIT = "n3w-t1-ha-ota-ipc.service"
APPROVED_MANIFEST_SCHEMA = "gh.n3w-t1-ota-approved-manifest/1"
HA_USB_TX_SCHEMA = "gh.n3w-t1-core-updater-homeassistant-usb-transaction/1"
HA_CHECKER_CAPABILITIES = frozenset({"STACK_RELEASE_V1", "HA_IMAGE_UPGRADE_V1", "STACK_ROLLBACK_V1"})
_HOST = re.compile(r"[A-Za-z0-9](?:[A-Za-z0-9.-]{0,251}[A-Za-z0-9])?")

SCHEMA = "gh.n3w-t1-ha-recovery-install/1"
BOOTSTRAP_INSTALL_SCHEMA = "gh.n3w-t1-updater-bootstrap-install/1"
BOOTSTRAP_UNITS = (
    "n3w-t1-updater-recovery.service",
    "n3w-t1-updater-recovery.timer",
    "n3w-t1-updater-activate.service",
)
BOOTSTRAP_ENABLED_UNITS = ("n3w-t1-updater-recovery.service", "n3w-t1-updater-recovery.timer")
MANIFEST = "manifest.json"
ARCHIVE = "ha-recovery.pyz"
GUARD = "ota-ha-recovery.conf"
BROKER_ACTIVATION_UNIT = "n3wfc4-broker-activation.service"
BROKER_CERT_LIFECYCLE_UNIT = "n3wfc4-broker-certificate-lifecycle.service"
BROKER_GUARD_FILENAME = "ota-broker-recovery.conf"
BROKER_ACTIVATION_GUARD = "ota-broker-activation-recovery.conf"
BROKER_CERT_LIFECYCLE_GUARD = "ota-broker-cert-lifecycle-recovery.conf"
GUARDS = (GUARD, BROKER_ACTIVATION_GUARD, BROKER_CERT_LIFECYCLE_GUARD)
CANDIDATE_COMPOSE = "ha-ota-candidate.compose.yml"
MONITORING_CONFIG = "ha-ota-monitoring.configuration.yaml"
MONITORING_MODULE = "ha-ota-monitoring.py"
MONITORING_MANIFEST = "ha-ota-monitoring.manifest.json"
MONITORING_SOURCE = "infra/n3w-t1/homeassistant/custom_components/n3w_ota_monitoring"
MONITORING_DESTINATION = Path(RECOVERY_ARCHIVE).parent / "n3w_ota_monitoring"
MONITORING_TARGET = str(Path("/config/custom_components") / MONITORING_DESTINATION.name)
BASE_HA_CONFIG = "infra/n3w-t1/production/homeassistant-configuration.yaml"
ACTIVE_HA_CONFIG = "/opt/HomeAssistant/" + BASE_HA_CONFIG
HA_CONFIG_TARGET = "/config/configuration.yaml"
MONITORING_CONFIGURATION = b"\nn3w_ota_monitoring:\n  system_id: !env_var GH_SYSTEM_ID\n"
CANDIDATE_DOWNLOAD_LOCK = ".ha-candidate-download.lock"
CANDIDATE_DOWNLOAD_PART = ".ha-candidate-download.part"
BASE_COMPOSE = "infra/n3w-t1/production/docker-compose.fresh.yml"
PERSISTENT_UNITS = (RECOVERY_STARTUP_UNIT, RECOVERY_TIMER, IPC_SOCKET_UNIT)
ENABLEMENT_DIRS = ("multi-user.target.wants", "timers.target.wants", "sockets.target.wants")
STARTUP_DESTINATIONS = {
    RECOVERY_STARTUP_UNIT: f"etc/systemd/system/{RECOVERY_STARTUP_UNIT}",
    RECOVERY_RETRY_UNIT: f"etc/systemd/system/{RECOVERY_RETRY_UNIT}",
    RECOVERY_TIMER: f"etc/systemd/system/{RECOVERY_TIMER}",
    IPC_SOCKET_UNIT: f"etc/systemd/system/{IPC_SOCKET_UNIT}",
    IPC_SERVICE_UNIT: f"etc/systemd/system/{IPC_SERVICE_UNIT}",
    GUARD: f"etc/systemd/system/{SERVICES_UNIT}.d/{GUARD}",
    BROKER_ACTIVATION_GUARD: f"etc/systemd/system/{BROKER_ACTIVATION_UNIT}.d/{BROKER_GUARD_FILENAME}",
    BROKER_CERT_LIFECYCLE_GUARD: f"etc/systemd/system/{BROKER_CERT_LIFECYCLE_UNIT}.d/{BROKER_GUARD_FILENAME}",
}
BUSINESS_DESTINATIONS = {
    CANDIDATE_COMPOSE: str(Path(RECOVERY_ARCHIVE).with_name(CANDIDATE_COMPOSE)).removeprefix("/"),
    MONITORING_CONFIG: str(Path(RECOVERY_ARCHIVE).with_name(MONITORING_CONFIG)).removeprefix("/"),
    MONITORING_MODULE: str(MONITORING_DESTINATION / "__init__.py").removeprefix("/"),
    MONITORING_MANIFEST: str(MONITORING_DESTINATION / "manifest.json").removeprefix("/"),
}
DESTINATIONS = {
    ARCHIVE: RECOVERY_ARCHIVE.removeprefix("/"),
    **STARTUP_DESTINATIONS,
    **BUSINESS_DESTINATIONS,
}


def read_local_release_input(path: Path, *, limit: int, private: bool) -> bytes:
    reason = "ha_ota_ipc_release_input_unavailable"
    try:
        if path.resolve(strict=True) != path:
            raise UpdaterV2Error(reason)
        parent = path.parent.stat()
        if parent.st_uid != os.geteuid() or parent.st_mode & 0o022:
            raise UpdaterV2Error(reason)
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
        with os.fdopen(fd, "rb") as stream:
            entry = os.fstat(stream.fileno())
            if (
                not stat.S_ISREG(entry.st_mode) or entry.st_uid != os.geteuid() or entry.st_mode & 0o022
                or (private and stat.S_IMODE(entry.st_mode) != 0o600) or entry.st_size > limit
            ):
                raise UpdaterV2Error(reason)
            value = stream.read(limit + 1)
    except OSError as error:
        raise UpdaterV2Error(reason) from error
    if not value or len(value) > limit:
        raise UpdaterV2Error(reason)
    return value


def reject_duplicate_fields(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    result: dict[str, Any] = {}
    for key, value in pairs:
        if key in result:
            raise UpdaterV2Error("ha_ota_ipc_duplicate_field")
        result[key] = value
    return result


def _distribution_policy(trust_policy: Path, *, private: bool) -> tuple[str, str, int, bytes]:
    policy = signed_object(read_local_release_input(trust_policy, limit=4096, private=private), TRUST_SCHEMA, {
        "base_url", "minimum_index_sequence", "public_key_der_base64",
    })
    base = policy["base_url"]
    if not isinstance(base, str) or re.fullmatch(r"https://[A-Za-z0-9.-]+(/[A-Za-z0-9_.\-/]+)?", base) is None:
        raise UpdaterV2Error("signed_release_origin_invalid")
    location = urlsplit(base)
    if _HOST.fullmatch(location.netloc) is None:
        raise UpdaterV2Error("signed_release_origin_invalid")
    prefix = location.path.rstrip("/")
    if prefix:
        relative_path(prefix[1:])
    minimum = policy["minimum_index_sequence"]
    if type(minimum) is not int or minimum <= 0:
        raise UpdaterV2Error("signed_release_sequence_policy_invalid")
    return location.netloc, prefix, minimum, trust_key(policy["public_key_der_base64"])


def _validate_directory(path: Path, *, public: bool) -> None:
    entry = path.lstat()
    if (not stat.S_ISDIR(entry.st_mode) or entry.st_uid != os.geteuid() or entry.st_mode & 0o022
            or (public and entry.st_mode & 0o055 != 0o055)):
        raise UpdaterError("ha_recovery_install_directory_invalid")


def _program_dir(root: Path) -> Path:
    return root / Path(DESTINATIONS[ARCHIVE]).parent


def _chmod_directory(path: Path, mode: int) -> None:
    fd = os.open(path, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        os.fchmod(fd, mode)
    finally:
        os.close(fd)


def _ensure_program_dir(root: Path, directory: Path) -> None:
    # Only newly created directories inside the program tree belong to the installer.
    base = _program_dir(root)
    relative = directory.relative_to(base)
    if ".." in relative.parts:
        raise UpdaterError("ha_recovery_install_directory_invalid")
    base.parent.mkdir(parents=True, exist_ok=True)
    current = base.parent
    for part in (base.name, *relative.parts):
        current = current / part
        try:
            current.mkdir(mode=0o755)
        except FileExistsError:
            _validate_directory(current, public=True)
        else:
            _chmod_directory(current, 0o755)


def _validate_parents(root: Path, target: Path) -> None:
    for path in (root, *(root / parent for parent in target.relative_to(root).parents if parent.parts)):
        if os.path.lexists(path):
            _validate_directory(path, public=path.is_relative_to(_program_dir(root)))


def _validate_path(root: Path, target: Path, content: bytes) -> bool:
    _validate_parents(root, target)
    if not os.path.lexists(target):
        return False
    entry = target.lstat()
    if (
        not stat.S_ISREG(entry.st_mode) or entry.st_uid != os.geteuid()
        or stat.S_IMODE(entry.st_mode) != 0o644 or target.read_bytes() != content
    ):
        raise UpdaterError("ha_recovery_install_existing_file_drift")
    return True


def _sync_directory(path: Path) -> None:
    descriptor = os.open(path, os.O_RDONLY | os.O_DIRECTORY)
    try:
        os.fsync(descriptor)
    finally:
        os.close(descriptor)


def _publish(target: Path, content: bytes, created: list[Path], *, install_root: Path | None = None,
             public: bool = False) -> None:
    """Publish into a prepared private archive unless this is an install or public slot."""
    if install_root is not None:
        if target.is_relative_to(_program_dir(install_root)):
            _ensure_program_dir(install_root, target.parent)
        else:
            target.parent.mkdir(mode=0o755, parents=True, exist_ok=True)
    fd, temporary = tempfile.mkstemp(prefix=f".{target.name}.", dir=target.parent)
    try:
        with os.fdopen(fd, "wb") as stream:
            os.fchmod(stream.fileno(), 0o644 if install_root is not None or public else 0o600)
            stream.write(content)
            stream.flush()
            os.fsync(stream.fileno())
        os.link(temporary, target)
        created.append(target)
        _sync_directory(target.parent)
        _sync_directory(target.parent.parent)
    finally:
        Path(temporary).unlink()


class ErrorPolicy(NamedTuple):
    domain: str
    retryable: bool
    severity: str
    equivalent: str | None = None


# Stable wire names. Retryable means reassess after the condition clears,
# never automatic deployment authority. Historical names are receive-only.
L14_ERRORS_V1 = MappingProxyType({
    prefix + name: policy
    for prefix, policy, names in (
        ("factory_", ErrorPolicy("factory", False, "error"), """
            accepted_version_differs binding_invalid bootstrap_failed business_trust_missing child_docker_failed
            child_python3_failed child_systemctl_failed enrollment_incomplete environment_drift install_failed
            install_requires_root inventory_invalid ipc_start_failed ipc_start_timeout launcher_invalid
            manager_binding_invalid manager_image_invalid monitoring_config_invalid monitoring_failed mount_invalid
            ota_authorization_invalid ota_authorization_replay ota_compose_drift ota_payload_drift
            ota_policy_invalid ota_readback_failed ota_replay ota_stage_invalid public_policy_invalid
            role_sync_failed state_conflict state_path_invalid unit_unverified
        """.split()),
        ("factory_", ErrorPolicy("factory", True, "warning"), """
            ipc_not_ready ota_not_ready
        """.split()),
        ("ha_", ErrorPolicy("ha", False, "critical"), """
            recovery_candidate_activation_rollback_failed
        """.split()),
        ("ha_", ErrorPolicy("ha", False, "error"), """
            ota_ipc_release_input_unavailable recovery_candidate_active_compose_image_drift
            recovery_candidate_active_compose_invalid recovery_candidate_active_compose_replace_failed
            recovery_candidate_active_compose_runtime_drift recovery_candidate_active_env_invalid
            recovery_candidate_active_env_replace_failed recovery_candidate_active_ha_config_drift
            recovery_candidate_active_ha_config_missing recovery_candidate_approval_digest_invalid
            recovery_candidate_approval_digest_mismatch recovery_candidate_approval_expired
            recovery_candidate_archive_digest_mismatch recovery_candidate_compose_render_failed
            recovery_candidate_compose_render_invalid recovery_candidate_compose_required_variable_missing
            recovery_candidate_compose_template_drift recovery_candidate_download_lock_invalid
            recovery_candidate_export_directory_invalid recovery_candidate_ha_config_mount_drift
            recovery_candidate_ha_config_template_drift recovery_candidate_ha_environment_drift
            recovery_candidate_ha_monitoring_mount_drift recovery_candidate_ha_template_drift
            recovery_candidate_install_incomplete recovery_candidate_manager_invalid
            recovery_candidate_manager_monitoring_probe_failed
            recovery_candidate_manager_monitoring_self_test_required
            recovery_candidate_manager_monitoring_self_test_unavailable recovery_candidate_manager_mount_drift
            recovery_candidate_manager_settings_drift recovery_candidate_monitoring_self_test_failed
            recovery_candidate_original_compose_restore_failed recovery_candidate_original_env_restore_failed
            recovery_candidate_original_runtime_restore_drift recovery_candidate_predecessor_binding_not_dynamic
            recovery_candidate_predecessor_changed recovery_candidate_predecessor_version_invalid
            recovery_candidate_predecessor_version_unknown recovery_candidate_runtime_image_drift
            recovery_candidate_socket_unavailable recovery_candidate_staged_archive_invalid
            recovery_candidate_unexpected_compose_change recovery_install_directory_invalid
            recovery_install_enablement_unverified recovery_install_existing_file_drift
            recovery_install_file_set_invalid recovery_install_manifest_digest_invalid
            recovery_install_manifest_digest_mismatch recovery_install_manifest_invalid
            recovery_install_package_file_invalid recovery_install_payload_digest_mismatch
            recovery_install_readback_failed recovery_install_source_invalid recovery_install_transaction_active
            recovery_install_unit_state_invalid usb_predecessor_acceptance_baseline_unavailable
            usb_predecessor_acceptance_runtime_unavailable usb_predecessor_archive_identity_drift
            usb_predecessor_archive_size_invalid usb_predecessor_health_checkpoint_invalid
            usb_predecessor_homeassistant_image_drift usb_predecessor_image_binding_invalid
            usb_predecessor_image_pull_allowed usb_predecessor_image_restore_phase_invalid
            usb_predecessor_image_set_invalid usb_predecessor_launch_binding_drift
            usb_predecessor_launch_identity_invalid usb_predecessor_local_image_missing usb_predecessor_not_verified
            usb_predecessor_prepare_phase_invalid usb_predecessor_protected_bind_invalid
            usb_predecessor_protected_bind_missing usb_predecessor_ready_phase_invalid
            usb_predecessor_release_admission_invalid usb_predecessor_release_admission_missing
            usb_predecessor_release_container_invalid usb_predecessor_release_intent_invalid
            usb_predecessor_release_not_allowed usb_predecessor_release_not_observed
            usb_predecessor_release_observation_invalid usb_predecessor_release_recovery_reserve_insufficient
            usb_predecessor_release_revalidation_changed usb_predecessor_release_revalidation_not_admitted
            usb_predecessor_release_status_unresolved usb_predecessor_release_writers_active
            usb_predecessor_running_image_drift usb_predecessor_running_mount_drift
            usb_predecessor_running_mounts_invalid usb_predecessor_service_configuration_unloaded
            usb_predecessor_service_count_invalid usb_predecessor_service_state_unresolved
            usb_predecessor_space_insufficient usb_predecessor_start_binding_invalid
            usb_predecessor_start_binding_unavailable usb_predecessor_start_too_early
            usb_predecessor_verified_invalid usb_recovery_admission_phase_invalid
            usb_recovery_archive_digest_mismatch usb_recovery_archive_file_changed usb_recovery_archive_file_invalid
            usb_recovery_mount_changed usb_recovery_mount_observation_unavailable usb_recovery_mount_unverified
            usb_recovery_program_unavailable usb_recovery_required_invalid usb_recovery_timer_not_armed
            usb_recovery_unit_unavailable usb_recovery_unmount_failed usb_recovery_unmount_unverified
            usb_recovery_uuid_missing usb_recovery_workspace_file_unsupported
            usb_recovery_workspace_not_on_budgeted_filesystem usb_rollback_application_not_quiesced
            usb_rollback_boot_guard_unavailable usb_rollback_broker_binding_drift usb_rollback_broker_unavailable
            usb_rollback_compose_binding_drift usb_rollback_data_backup_identity_drift
            usb_rollback_data_not_published usb_rollback_data_not_restored
            usb_rollback_homeassistant_version_binding_invalid usb_rollback_image_load_writers_not_quiesced
            usb_rollback_isolated_mount_required usb_rollback_material_transaction_changed
            usb_rollback_mount_discovery_failed usb_rollback_original_device_changed
            usb_rollback_original_device_path_invalid usb_rollback_original_filesystem_invalid
            usb_rollback_original_mount_required usb_rollback_ota_version_binding_drift usb_rollback_phase_invalid
            usb_rollback_predecessor_image_load_unconfirmed usb_rollback_predecessor_image_lookup_unavailable
            usb_rollback_predecessor_image_tag_drift usb_rollback_predecessor_load_intent_drift
            usb_rollback_predecessor_loaded_image_drift usb_rollback_predecessor_not_restored
            usb_rollback_protected_data_drift usb_rollback_published_data_binding_drift
            usb_rollback_published_data_may_have_target_writes usb_rollback_space_insufficient
            usb_rollback_status_invalid usb_rollback_target_container_ambiguous usb_rollback_target_container_drift
            usb_rollback_target_exclusive_reference_unverified usb_rollback_target_has_other_users
            usb_rollback_target_ownership_unverified usb_rollback_target_release_identity_drift
            usb_rollback_target_release_identity_invalid usb_rollback_target_release_invalid
            usb_rollback_target_release_not_admitted usb_rollback_target_release_not_observed
            usb_rollback_target_release_prestate_changed usb_rollback_untagged_target_ownership_unverified
            usb_unguarded_container_restart_enabled
        """.split()),
        ("ha_", ErrorPolicy("ha", True, "warning"), """
            recovery_candidate_download_busy usb_rollback_monitoring_evidence_pending
            usb_rollback_predecessor_health_pending usb_rollback_protected_data_evidence_pending
        """.split()),
        ("manager_", ErrorPolicy("manager", False, "error"), """
            container_count_invalid runtime_identity_invalid runtime_image_drift runtime_platform_unsupported
        """.split()),
        ("product_", ErrorPolicy("product", True, "warning"), """
            intent_pending
        """.split()),
        ("", ErrorPolicy("transaction", False, "critical"), """
            multiple_active_transactions
        """.split()),
        ("", ErrorPolicy("transaction", False, "error"), """
            reboot_not_observed transaction_root_changed
        """.split()),
        ("", ErrorPolicy("transaction", True, "warning"), """
            upgrade_transaction_busy
        """.split()),
        ("updater_", ErrorPolicy("updater", False, "critical"), """
            persist_failed_dir_fsync
        """.split()),
        ("updater_", ErrorPolicy("updater", False, "error", "updater_guard_selection_unavailable"), """
            first_migration_pending first_migration_unavailable
        """.split()),
        ("updater_", ErrorPolicy("updater", False, "error"), """
            activation_digest_invalid activation_directory_changed activation_directory_invalid
            activation_duplicate_field activation_file_invalid activation_record_invalid activation_record_missing
            activation_transaction_invalid activation_unavailable bootstrap_binding_invalid
            bootstrap_binding_mismatch bootstrap_io_unavailable bootstrap_source_invalid guard_selection_changed
            guard_selection_unavailable lock_order_violation maintenance_active registered_maintenance_invalid
            registered_maintenance_missing runtime_command_failed runtime_output_invalid
            slot_business_status_changed slot_business_status_invalid slot_capability_mismatch slot_digest_mismatch
            slot_file_invalid slot_invalid slot_path_invalid trial_slot_conflict
        """.split()),
        ("updater_", ErrorPolicy("updater", True, "warning"), """
            registered_maintenance_busy registered_maintenance_pending
        """.split()),
    )
    for name in names
})
