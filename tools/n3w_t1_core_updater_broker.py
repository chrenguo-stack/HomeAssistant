from __future__ import annotations

import copy
import fcntl
import os
import re
import stat
import subprocess
import time
from collections.abc import Callable
from contextlib import contextmanager
from dataclasses import asdict
from pathlib import Path
from typing import Any, Iterator

from n3w_t1_core_updater_a1_policy import A1Policy, LocalA1Policy
from n3w_t1_core_updater_broker_acceptance import (
    DEFAULT_BROKER_CA_FILE,
    DEFAULT_BROKER_TLS_SERVER_NAME,
    EVIDENCE_UNAVAILABLE,
    PASS,
    PROVEN_FAIL,
    MqttCredentials,
    evaluate_broker_acceptance,
    load_ha_mqtt_credentials,
    load_manager_mqtt_credentials,
)
from n3w_t1_core_updater_broker_backup import (
    DEFAULT_BROKER_DATA_DIR,
    DEFAULT_BROKER_OWNER,
    create_broker_backup,
    measure_broker_data,
    required_bytes_for_backup,
    required_bytes_for_target_load,
    restore_broker_backup,
    verify_broker_backup,
)
from n3w_t1_core_updater_broker_state import (
    B1,
    B2,
    B2R,
    B3,
    B4,
    B5,
    B6,
    B7,
    B8,
    B9,
    B10A,
    B10B,
    BOOT_GUARD_PHASES,
    BROKER_TERMINAL_STATUSES,
    CERT_LIFECYCLE_BLOCK_PHASES,
    PRE_TARGET_WRITE_STOPPED_PHASES,
    PREDECESSOR_RECOVERY_STEPS,
    PREPARE_REJECTED,
    STARTING_PREDECESSOR,
    VERIFYING_PREDECESSOR,
    BrokerStateStore,
    broker_install_accepted,
    new_broker_transaction,
    record_capacity_event,
)
from n3w_t1_core_updater_common import IMAGE_ID, UpdaterError
from n3w_t1_core_updater_components import adapter_for
from n3w_t1_core_updater_ha_acceptance import NATURAL_MONITORING_METHOD, SELF_TEST_MONITORING_METHOD
from n3w_t1_core_updater_host import LocalHost
from n3w_t1_core_updater_v2_common import (
    A1_CLASSIFICATION_SHA256,
    APPLY_CONFIRMATION_V2,
    AUTHORIZATION_ID,
    COMPONENTS,
    SHA256,
    STATUS_SCHEMA_V2,
    SUPPORTED_PLATFORM,
    ComponentTarget,
    UpgradeBaseline,
    UpdaterV2Error,
    canonical,
    safe_error_code,
    sha256_bytes,
    sha256_file,
    validate_component_candidate,
)


DEFAULT_VOLATILE_RUN_DIR = Path("/run/n3w-t1-core-updater")
START_TOKEN_FILENAME = "allow-broker-start.token"
APPLICATION_START_TOKEN_FILENAME = "allow-broker-application-start.token"
BROKER_STATUS_SCHEMA = "gh.n3w-t1-core-updater-broker-status/1"
# Preserve the existing ten-minute readiness window across three default attempts.
ACCEPTANCE_RETRY_SECONDS = 300

AcceptanceFn = Callable[..., dict[str, Any]]
CredentialsFn = Callable[[], tuple[MqttCredentials, MqttCredentials]]


def _default_credentials_loader() -> tuple[MqttCredentials, MqttCredentials]:
    return (load_ha_mqtt_credentials(), load_manager_mqtt_credentials())


def _prepare_failure_code(error: Exception) -> str:
    # Keep host command output and paths out of status and the private journal.
    if isinstance(error, (UpdaterError, UpdaterV2Error)):
        code = safe_error_code(error)
        if not code.startswith("command_failed:") and re.fullmatch(r"[a-z0-9_]+(?::[a-z0-9_]+)*", code):
            return code
    return "broker_prepare_execution_failed"


def rejected_broker_prepare(error: Exception) -> dict[str, Any]:
    """Report a refusal before this PREPARE has a persisted transaction."""
    return {
        "schema": BROKER_STATUS_SCHEMA,
        "operation": "prepare",
        "component": "broker",
        "status": PREPARE_REJECTED,
        "phase": B2R,
        "recovery_required": False,
        "install_accepted": False,
        "authorization_consumed": False,
        "error_code": _prepare_failure_code(error),
        "transaction_id_sha256": None,
        "capacity_events": [],
    }


class BrokerOtaEngine:
    """V1.3 host-autonomous Broker (Mosquitto) single-component OTA engine."""

    def __init__(
        self,
        host: Any | None = None,
        store: BrokerStateStore | None = None,
        policy: A1Policy | None = None,
        *,
        broker_data_dir: Path = DEFAULT_BROKER_DATA_DIR,
        expected_broker_owner: tuple[int, int] | None = DEFAULT_BROKER_OWNER,
        volatile_run_dir: Path = DEFAULT_VOLATILE_RUN_DIR,
        acceptance_fn: AcceptanceFn = evaluate_broker_acceptance,
        credentials_loader: CredentialsFn = _default_credentials_loader,
        ca_file: Path = DEFAULT_BROKER_CA_FILE,
        tls_server_name: str = DEFAULT_BROKER_TLS_SERVER_NAME,
        require_root: bool = True,
    ) -> None:
        self.host = host if host is not None else LocalHost()
        self.store = store if store is not None else BrokerStateStore()
        self.policy = policy if policy is not None else LocalA1Policy()
        self.broker_data_dir = broker_data_dir
        self.expected_broker_owner = expected_broker_owner
        self.volatile_run_dir = volatile_run_dir
        self.acceptance_fn = acceptance_fn
        self.credentials_loader = credentials_loader
        self.ca_file = ca_file
        self.tls_server_name = tls_server_name
        self.require_root = require_root

    def _require_root_if_enforced(self) -> None:
        if self.require_root and os.geteuid() != 0:
            raise UpdaterV2Error("root_required")

    @property
    def _start_token_path(self) -> Path:
        return self.volatile_run_dir / START_TOKEN_FILENAME

    @staticmethod
    def _start_binding(tx: dict[str, Any], *, application: bool = False) -> dict[str, str] | None:
        if tx["phase"] == B7 and tx["target_writes_possible"]:
            reference, image_id = tx["target_image"], tx["target_runtime_image_id"]
        elif tx["phase"] == B9 and (
            tx.get("rollback_step") == STARTING_PREDECESSOR
            or application and tx.get("rollback_step") == VERIFYING_PREDECESSOR
        ):
            reference, image_id = tx["predecessor_image"], tx["predecessor_image_id"]
        else:
            return None
        if not isinstance(image_id, str) or IMAGE_ID.fullmatch(image_id) is None:
            return None
        return {
            "transaction_id": tx["transaction_id_sha256"], "phase": tx["phase"],
            "reference": reference, "image_id": image_id, "scope": "application" if application else "broker",
        }

    @contextmanager
    def _start_permit_descriptor(self, path: Path, flags: int) -> Iterator[int]:
        directory = self.volatile_run_dir.lstat()
        if (
            not stat.S_ISDIR(directory.st_mode) or directory.st_uid != os.geteuid()
            or directory.st_mode & 0o077
        ):
            raise UpdaterV2Error("broker_start_permit_directory_invalid")
        fd = os.open(path, flags | os.O_NOFOLLOW | os.O_NONBLOCK, 0o600)
        try:
            entry = os.fstat(fd)
            if (
                not stat.S_ISREG(entry.st_mode) or stat.S_IMODE(entry.st_mode) != 0o600
                or entry.st_uid != os.geteuid() or entry.st_nlink != 1
            ):
                raise UpdaterV2Error("broker_start_permit_invalid")
            yield fd
        finally:
            os.close(fd)

    @contextmanager
    def _controlled_broker_start_window(self, tx: dict[str, Any], *, application: bool = False) -> Iterator[None]:
        binding = self._start_binding(tx, application=application)
        if binding is None:
            raise UpdaterV2Error("broker_start_permit_not_admitted")
        self.volatile_run_dir.mkdir(parents=True, exist_ok=True, mode=0o700)
        path = self.volatile_run_dir / APPLICATION_START_TOKEN_FILENAME if application else self._start_token_path
        with self._start_permit_descriptor(path, os.O_RDWR | os.O_CREAT) as fd:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            payload = canonical(binding)
            os.ftruncate(fd, 0)
            if os.write(fd, payload) != len(payload):
                raise UpdaterV2Error("broker_start_permit_write_incomplete")
            try:
                yield
            finally:
                path.unlink(missing_ok=True)

    def _take_live_start_permit(self, path: Path, binding: dict[str, str]) -> bool:
        try:
            with self._start_permit_descriptor(path, os.O_RDONLY) as fd:
                try:
                    fcntl.flock(fd, fcntl.LOCK_SH | fcntl.LOCK_NB)
                except BlockingIOError:
                    expected = canonical(binding)
                    if os.pread(fd, len(expected) + 1, 0) != expected:
                        return False
                    if not os.path.samestat(os.fstat(fd), path.lstat()):
                        return False
                    path.unlink()
                    return True
        except (OSError, UpdaterV2Error):
            return False
        return False

    def check_broker_start(self, *, application: bool = False) -> bool:
        """Allow a guarded start only while its controlling process is active."""
        tx = self.store.read()
        if tx is None or tx["status"] in BROKER_TERMINAL_STATUSES or tx["phase"] not in BOOT_GUARD_PHASES:
            return True
        binding = self._start_binding(tx, application=application)
        if binding is None:
            return False
        if (
            self.host.component_binding_v2("broker") != binding["reference"]
            or self.host.image_id(binding["reference"]) != binding["image_id"]
        ):
            return False
        if application and tx.get("rollback_step") == VERIFYING_PREDECESSOR:
            self.host.broker_continuity({"image_ref": binding["reference"], "image_id": binding["image_id"]})
        path = self.volatile_run_dir / APPLICATION_START_TOKEN_FILENAME if application else self._start_token_path
        return self._take_live_start_permit(path, binding)

    def check_cert_lifecycle_allowed(self) -> bool:
        """Systemd ExecCondition mutual-exclusion guard for broker-certificate-lifecycle."""
        tx = self.store.read()
        if tx is None or tx["status"] in BROKER_TERMINAL_STATUSES:
            return True
        return tx["phase"] not in CERT_LIFECYCLE_BLOCK_PHASES

    def _validate_baseline(
        self,
        baseline: UpgradeBaseline,
        snapshot: dict[str, Any],
        policy_doc: dict[str, Any],
    ) -> None:
        if baseline.stack_images != snapshot["image_bindings"]:
            raise UpdaterV2Error("baseline_stack_image_drift")
        if baseline.image_binding_modes != snapshot["image_binding_modes"]:
            raise UpdaterV2Error("baseline_image_binding_mode_drift")
        current_platforms = {
            name: snapshot["runtime"][name].get("platform")
            for name in ("manager", "homeassistant", "broker")
        }
        if baseline.platforms != current_platforms:
            raise UpdaterV2Error("baseline_platform_drift")
        for name, expected in baseline.runtime_contract_sha256.items():
            if snapshot["runtime"][name].get("runtime_contract_sha256") != expected:
                raise UpdaterV2Error(f"baseline_runtime_contract_drift:{name}")
        self.policy.validate_baseline("broker", policy_doc, baseline.a1_hard_authority)

    def _verify_signed_prepare(
        self, target: ComponentTarget, baseline_sha: str, pre: dict[str, Any], archive: Path,
    ) -> dict[str, Any]:
        from n3w_t1_core_updater_release_contract import LocalComponentInstall

        admission = LocalComponentInstall.read(self.store.root, target, baseline_sha, pre)
        release = admission.verify_prepare(
            target, archive, lambda required: self.host.image_storage_available_bytes() >= required,
        )
        return {"signed_release": asdict(release.pin), "signed_prepare_sha256": admission.transaction_id}

    def prepare(
        self,
        target: ComponentTarget,
        baseline: UpgradeBaseline,
        tar_path: Path,
        *,
        max_acceptance_attempts: int = 3,
        expected_release_id: str | None = None,
        product_transaction_id: str | None = None,
    ) -> dict[str, Any]:
        """Validate and stage a release without accepting an INSTALL."""
        try:
            self._require_root_if_enforced()
            if target.component != "broker":
                raise UpdaterV2Error("broker_component_required")
            if tar_path.is_symlink() or not tar_path.is_file():
                raise UpdaterV2Error("broker_target_tar_invalid")
            if product_transaction_id is not None and SHA256.fullmatch(product_transaction_id) is None:
                raise UpdaterV2Error("broker_product_transaction_id_invalid")
            with self.store.lock():
                return self._prepare_locked(
                    target, baseline, tar_path, max_acceptance_attempts, expected_release_id, product_transaction_id,
                )
        except UpdaterV2Error as error:
            if str(error) in {"upgrade_transaction_busy", "root_required", "broker_component_required",
                              "broker_target_tar_invalid"}:
                return rejected_broker_prepare(error)
            raise

    def _check_prepare_inputs(
        self, target: ComponentTarget, baseline: UpgradeBaseline, tar_path: Path,
    ) -> tuple[dict[str, Any], str, dict[str, Any], str | None]:
        if target.component != "broker":
            raise UpdaterV2Error("broker_component_required")
        if tar_path.is_symlink() or not tar_path.is_file():
            raise UpdaterV2Error("broker_target_tar_invalid")
        adapter = adapter_for("broker")
        pre = self.host.inspect_v2()
        self.host.assert_mutation_safe("broker")
        self.host.assert_component_upgradeable("broker")
        pre_policy = self.policy.capture()
        self.policy.validate_pre("broker", pre_policy)
        self._validate_baseline(baseline, pre, pre_policy)

        predecessor = adapter.current_binding(pre)
        if predecessor != target.expected_predecessor_image_ref:
            raise UpdaterV2Error("target_predecessor_mismatch")
        predecessor_id = self.host.image_id(predecessor)
        if predecessor_id != pre["runtime"]["broker"]["image_id"]:
            raise UpdaterV2Error("predecessor_image_authority_drift")

        baseline_sha = sha256_bytes(canonical(baseline.public()))
        signed_binding = self._verify_signed_prepare(target, baseline_sha, pre, tar_path)
        target_prestate = self.host.image_id(target.target_image_ref)
        if target_prestate is not None and self.host.verify_image_archive(
            target.target_image_ref, tar_path, target.target_archive_sha256,
        ) != target_prestate:
            raise UpdaterV2Error("signed_release_target_image_conflict")
        return pre, baseline_sha, signed_binding, target_prestate

    def check_candidate(self, target: ComponentTarget, baseline: UpgradeBaseline, tar_path: Path) -> str:
        """Recheck a selected candidate without creating or staging a transaction."""
        _, _, signed_binding, _ = self._check_prepare_inputs(target, baseline, tar_path)
        return signed_binding["signed_release"]["release_id"]

    def _prepare_locked(
        self, target: ComponentTarget, baseline: UpgradeBaseline, tar_path: Path, max_acceptance_attempts: int,
        expected_release_id: str | None = None,
        product_transaction_id: str | None = None,
    ) -> dict[str, Any]:
        try:
            pre, baseline_sha, signed_binding, target_prestate = self._check_prepare_inputs(
                target, baseline, tar_path,
            )
            if expected_release_id is not None and signed_binding["signed_release"]["release_id"] != expected_release_id:
                raise UpdaterV2Error("broker_prepare_release_changed")
            adapter = adapter_for("broker")
            predecessor = target.expected_predecessor_image_ref
            predecessor_id = pre["runtime"]["broker"]["image_id"]
            pre_volumes = list(self.host.docker_volume_names())
            tx = new_broker_transaction(
                predecessor_image=predecessor,
                predecessor_image_id=predecessor_id,
                predecessor_binding_mode=pre["image_binding_modes"]["broker"],
                predecessor_runtime_contract_sha256=pre["runtime"]["broker"][
                    "runtime_contract_sha256"
                ],
                predecessor_network_mode=pre["runtime"]["broker"]["network_mode"],
                pre_peer_runtime=adapter.peer_runtime_authority(pre),
                pre_docker_volumes=pre_volumes,
                target_document=target.public(),
                baseline_sha256=baseline_sha,
                max_acceptance_attempts=max_acceptance_attempts,
            )
            if product_transaction_id is not None:
                tx["transaction_id_sha256"] = product_transaction_id
            tx.update(signed_binding)
            self.store.prepare_new()
        except (UpdaterV2Error, UpdaterError, OSError, subprocess.SubprocessError) as error:
            return rejected_broker_prepare(error)

        tx = self.store.write(tx)
        tx["phase"] = B2
        tx = self.store.write(tx)
        try:
            self._stage_prepared_image(tx, target, tar_path, target_prestate)
        except (UpdaterV2Error, UpdaterError, OSError, subprocess.SubprocessError) as error:
            return self._finalize_rejected_prepare(tx, _prepare_failure_code(error))
        tx["phase"] = B3
        return self._public_result("prepare", self.store.write(tx))

    def _stage_prepared_image(
        self, tx: dict[str, Any], target: ComponentTarget, tar_path: Path, target_prestate: str | None,
    ) -> None:
        if sha256_file(tar_path) != target.target_archive_sha256:
            raise UpdaterV2Error("broker_target_archive_sha256_mismatch")

        tar_size = tar_path.stat().st_size
        required = required_bytes_for_target_load(tar_size)
        available_before = self.host.root_available_bytes()
        if available_before < required:
            record_capacity_event(
                tx,
                operation="target_image_load",
                required_bytes=required,
                available_bytes_before=available_before,
                capacity_pass=False,
                actual_written_bytes=0,
                available_bytes_after=available_before,
            )
            raise UpdaterV2Error("broker_internal_target_space_insufficient")

        target_runtime_id = target_prestate
        if target_runtime_id is None:
            self.host.load_image(tar_path)
            target_runtime_id = self.host.verify_image_archive(
                target.target_image_ref, tar_path, target.target_archive_sha256,
            )
        record_capacity_event(
            tx,
            operation="target_image_load",
            required_bytes=required,
            available_bytes_before=available_before,
            capacity_pass=True,
            actual_written_bytes=0 if target_prestate is not None else tar_size,
            available_bytes_after=self.host.root_available_bytes(),
        )
        tx["target_runtime_image_id"] = target_runtime_id

    def _finalize_rejected_prepare(self, tx: dict[str, Any], failure_code: str) -> dict[str, Any]:
        tx.update(phase=B2R, status=PREPARE_REJECTED, failure_code=failure_code,
                  prepare_rejected_at_unix=int(time.time()))
        return self._public_result("prepare", self.store.write(tx))

    def reject_product_prepare(self, transaction_id: str) -> None:
        """Retire the exact product preparation if installation was never accepted."""
        with self.store.lock():
            tx = self.store.read()
            if (tx is not None and tx["transaction_id_sha256"] == transaction_id
                    and tx["phase"] == B3 and not tx["authorization_claimed"]):
                self._finalize_rejected_prepare(tx, "broker_product_install_not_admitted")

    def install(
        self,
        *,
        authorization_id: str,
        confirmation: str,
        expected_transaction_id: str | None = None,
    ) -> dict[str, Any]:
        """Install prepared Broker (B3 -> B4 -> B5 -> B6 -> B7 -> B8 -> B10A/B10B)."""
        self._require_root_if_enforced()
        if confirmation != APPLY_CONFIRMATION_V2:
            raise UpdaterV2Error("apply_confirmation_missing")
        if AUTHORIZATION_ID.fullmatch(authorization_id) is None:
            raise UpdaterV2Error("authorization_id_invalid")

        with self.store.lock():
            tx = self.store.read()
            if tx is None or tx["phase"] != B3 or tx["status"] != "ACTIVE":
                raise UpdaterV2Error("broker_ready_to_install_required")
            if expected_transaction_id is not None and tx["transaction_id_sha256"] != expected_transaction_id:
                raise UpdaterV2Error("broker_install_transaction_changed")
            if tx["authorization_consumed"] or tx["authorization_claimed"]:
                raise UpdaterV2Error("broker_authorization_already_used")

            try:
                return self._install_locked(tx, authorization_id=authorization_id)
            finally:
                self.host.release_component_guard()

    def _recheck_install_admission(
        self, tx: dict[str, Any], pre: dict[str, Any], authorization_id: str,
    ) -> None:
        from n3w_t1_core_updater_release_contract import LocalComponentInstall

        target = ComponentTarget.from_document(tx["target"])
        admission = LocalComponentInstall.read(self.store.root, target, tx["baseline_sha256"], pre)
        if (
            tx.get("signed_prepare_sha256") != admission.transaction_id
            or tx.get("signed_release") != asdict(admission.prepared)
        ):
            raise UpdaterV2Error("signed_release_broker_preparation_drift")
        backup_size = measure_broker_data(
            self.broker_data_dir, expected_owner=self.expected_broker_owner,
        )["total_bytes"]
        required_backup = required_bytes_for_backup(backup_size)
        admission.verify_install(
            target, admission.archive_path(), authorization_id=authorization_id,
            consumed=self.store.was_authorization_consumed(sha256_bytes(authorization_id.encode("utf-8"))),
            recovery_ready=pre["runtime"]["broker"]["image_id"] == tx["predecessor_image_id"],
            archive_capacity=lambda _: self.host.root_available_bytes(self.store.root) >= required_backup,
            transaction_id=tx["transaction_id_sha256"],
        )

    def _recheck_predecessor(self, tx: dict[str, Any], pre: dict[str, Any]) -> None:
        adapter = adapter_for("broker")
        runtime = pre["runtime"]
        broker = runtime["broker"]
        if (
            adapter.current_binding(pre) != tx["predecessor_image"]
            or broker["image_ref"] != tx["predecessor_image"]
            or broker["image_id"] != tx["predecessor_image_id"]
            or broker["network_mode"] != tx["predecessor_network_mode"]
            or broker["runtime_contract_sha256"] != tx["predecessor_runtime_contract_sha256"]
            or pre["image_binding_modes"]["broker"] != tx["predecessor_binding_mode"]
        ):
            raise UpdaterV2Error("broker_predecessor_drift")
        adapter.verify_peer_runtime(pre, tx["pre_peer_runtime"])

        policy = self.policy.capture()
        self.policy.validate_pre("broker", policy)
        current_baseline = UpgradeBaseline(
            stack_images=pre["image_bindings"],
            image_binding_modes=pre["image_binding_modes"],
            platforms={name: runtime[name]["platform"] for name in COMPONENTS},
            runtime_contract_sha256={name: runtime[name]["runtime_contract_sha256"] for name in COMPONENTS},
            a1_hard_authority=self.policy.hard_authority(policy),
            a1_classification_sha256=A1_CLASSIFICATION_SHA256,
        )
        if sha256_bytes(canonical(current_baseline.public())) != tx["baseline_sha256"]:
            raise UpdaterV2Error("broker_predecessor_combination_drift")
        if sorted(self.host.docker_volume_names()) != tx["pre_docker_volumes"]:
            raise UpdaterV2Error("broker_predecessor_volume_drift")

    def _monitoring_digest(self, snapshot: dict[str, Any], *, self_test: bool) -> str | None:
        try:
            digest = self.host.observe_broker_monitoring(snapshot, self_test=self_test)
        except (UpdaterError, UpdaterV2Error, OSError, subprocess.SubprocessError):
            return None
        return digest if isinstance(digest, str) and SHA256.fullmatch(digest) else None

    def _collect_monitoring(
        self, snapshot: dict[str, Any], *, allow_self_test: bool,
    ) -> dict[str, str] | None:
        digest = self._monitoring_digest(snapshot, self_test=False)
        if digest is not None:
            return {"method": NATURAL_MONITORING_METHOD, "sha256": digest}
        if allow_self_test:
            digest = self._monitoring_digest(snapshot, self_test=True)
            if digest is not None:
                return {"method": SELF_TEST_MONITORING_METHOD, "sha256": digest}
        return None

    def _observe_qualified_monitoring(self, tx: dict[str, Any], snapshot: dict[str, Any]) -> dict[str, str] | None:
        return self._collect_monitoring(
            snapshot, allow_self_test=tx.get("monitoring_baseline", {}).get("method") == SELF_TEST_MONITORING_METHOD,
        )

    def _install_locked(
        self,
        tx: dict[str, Any],
        *,
        authorization_id: str,
    ) -> dict[str, Any]:
        # B4: re-validate pre-stop health & safety before claiming authority
        self.host.assert_mutation_safe("broker")
        self.host.assert_component_upgradeable("broker")
        self.host.require_broker_recovery_dispatch()
        pre = self.host.inspect_v2()
        self._recheck_predecessor(tx, pre)
        if self.host.image_id(tx["predecessor_image"]) != tx["predecessor_image_id"]:
            raise UpdaterV2Error("broker_predecessor_image_missing")
        if self.host.image_id(tx["target_image"]) != tx["target_runtime_image_id"]:
            raise UpdaterV2Error("broker_target_image_missing")

        self._recheck_install_admission(tx, pre, authorization_id)
        monitoring = self._collect_monitoring(pre, allow_self_test=True)
        if monitoring is None:
            raise UpdaterV2Error("broker_predecessor_monitoring_unavailable")
        tx["monitoring_baseline"] = monitoring
        tx["authorization_claimed"] = True
        tx["authorization_consumed"] = True
        tx["authorization_id_sha256"] = sha256_bytes(authorization_id.encode("utf-8"))
        tx["phase"] = B4
        tx = self.store.write(tx)

        # B5: First stop! Quiesce services + broker, measure & backup /var/lib/n3wfc4-broker
        tx["phase"] = B5
        tx["recovery_required"] = True
        tx = self.store.write(tx)

        before_render = pre["compose_render"]
        try:
            self.host.quiesce_component("broker")
            measured = measure_broker_data(
                self.broker_data_dir,
                expected_owner=self.expected_broker_owner,
            )
            required = required_bytes_for_backup(measured["total_bytes"])
            available_before = self.host.root_available_bytes(self.store.root)
            if available_before < required:
                record_capacity_event(
                    tx,
                    operation="broker_data_backup",
                    required_bytes=required,
                    available_bytes_before=available_before,
                    capacity_pass=False,
                    actual_written_bytes=0,
                    available_bytes_after=available_before,
                )
                tx = self.store.write(tx)
                return self._execute_rollback(
                    tx, failure_code="broker_internal_backup_space_insufficient"
                )

            backup_dir = self.store.backup_dir_for(tx["transaction_id_sha256"])
            backup_meta = create_broker_backup(
                self.broker_data_dir,
                backup_dir,
                expected_owner=self.expected_broker_owner,
                available_bytes=available_before,
            )
            cap = backup_meta["capacity_event"]
            record_capacity_event(
                tx,
                operation=cap["operation"],
                required_bytes=cap["required_bytes"],
                available_bytes_before=cap["available_bytes_before"],
                capacity_pass=cap["capacity_pass"],
                actual_written_bytes=cap["actual_written_bytes"],
                available_bytes_after=cap["available_bytes_after"],
            )
            tx["broker_backup"] = {
                "backup_dir": backup_meta["backup_dir"],
                "manifest_sha256": backup_meta["manifest_sha256"],
                "total_bytes": backup_meta["total_bytes"],
                "file_count": backup_meta["file_count"],
                "dynsec_summary": backup_meta["dynsec_summary"],
            }
            tx = self.store.write(tx)

            # B6: Atomically rewrite GH_BROKER_IMAGE and validate target-only compose delta
            self.host.rewrite_component_image(
                "broker",
                tx["predecessor_image"],
                tx["target_image"],
            )
            after_render = self.host.render_compose()
            validate_component_candidate(
                before_render,
                after_render,
                "broker",
                tx["predecessor_image"],
                tx["target_image"],
            )
            tx["phase"] = B6
            tx = self.store.write(tx)

            # B7: Mark target_writes_possible=True BEFORE starting target Broker!
            tx["target_writes_possible"] = True
            tx["phase"] = B7
            tx = self.store.write(tx)

            with self._controlled_broker_start_window(tx), self._controlled_broker_start_window(tx, application=True):
                self.host.start_broker_services()

            # B8: Run V1.3 Section 6 Broker acceptance & negative security boundary checks
            tx["phase"] = B8
            tx = self.store.write(tx)
        except Exception as error:
            clean_tx = self.store.read()
            if clean_tx is None or clean_tx["status"] in BROKER_TERMINAL_STATUSES:
                raise
            return self._execute_rollback(
                clean_tx,
                failure_code=f"broker_install_error:{safe_error_code(error)}",
            )
        return self._run_acceptance_or_rollback(tx, operation="install")

    def _run_acceptance_or_rollback(
        self,
        tx: dict[str, Any],
        *,
        operation: str,
    ) -> dict[str, Any]:
        if tx.get("failure_code"):
            return self._execute_rollback(tx, failure_code=tx["failure_code"])

        max_attempts = tx["max_acceptance_attempts"]
        if tx["acceptance_attempts"] >= max_attempts:
            return self._execute_rollback(tx, failure_code="broker_target_evidence_budget_exhausted")
        now = int(time.time())
        if now < tx.get("acceptance_next_attempt_at_unix", 0):
            return self._public_result(operation, tx)

        # Reserve the attempt before collection so an interrupted process cannot reset the budget.
        tx["acceptance_attempts"] += 1
        tx["acceptance_next_attempt_at_unix"] = now + ACCEPTANCE_RETRY_SECONDS
        tx["last_acceptance_report"] = self._acceptance_observation(
            EVIDENCE_UNAVAILABLE, "broker_target_collection_interrupted",
        )
        tx["status"] = "RECOVERING"
        tx["recovery_required"] = True
        tx = self.store.write(tx)

        report = self._evaluate_target_acceptance(tx)
        tx["last_acceptance_report"] = report
        if report["verdict"] == PASS:
            tx["phase"] = B10A
            tx["status"] = "COMMITTED"
            tx["recovery_required"] = False
            tx["committed_at_unix"] = int(time.time())
            return self._public_result(operation, self.store.write(tx))

        if report["verdict"] == PROVEN_FAIL:
            tx["failure_code"] = "broker_target_acceptance_proven_failed"
        elif tx["acceptance_attempts"] >= max_attempts:
            tx["failure_code"] = "broker_target_evidence_budget_exhausted"
        tx = self.store.write(tx)
        if tx["failure_code"]:
            return self._execute_rollback(tx, failure_code=tx["failure_code"])
        return self._public_result(operation, tx)

    @staticmethod
    def _acceptance_observation(verdict: str, code: str) -> dict[str, Any]:
        return {"verdict": verdict, "failed_checks": [code], "checks": {}}

    @staticmethod
    def _observed_drift_code(error: Exception) -> str | None:
        code = safe_error_code(error)
        if code in {
            "compose_env_manager_image_drift", "host_network_contract_drift",
            "runtime_network_contract_drift", "pull_policy_contract_drift",
        } or code in {
            f"{component}_{check}"
            for component in COMPONENTS
            for check in ("runtime_image_drift", "compose_env_image_drift", "mqtt_authenticated_identity_mismatch")
        }:
            return code
        return None

    def _evaluate_target_acceptance(self, tx: dict[str, Any]) -> dict[str, Any]:
        try:
            snapshot = self.host.observe_v2()
        except (UpdaterV2Error, UpdaterError, OSError, subprocess.SubprocessError) as error:
            code = self._observed_drift_code(error)
            if code:
                return self._acceptance_observation(PROVEN_FAIL, code)
            return self._acceptance_observation(EVIDENCE_UNAVAILABLE, "broker_target_runtime_unavailable")

        try:
            ha_creds, mgr_creds = self.credentials_loader()
        except (UpdaterV2Error, UpdaterError, OSError):
            return self._acceptance_observation(EVIDENCE_UNAVAILABLE, "broker_probe_credentials_unavailable")
        try:
            report = self.acceptance_fn(
                snapshot=snapshot,
                expected_image_ref=tx["target_image"],
                expected_image_id=tx["target_runtime_image_id"],
                expected_runtime_contract_sha256=tx["predecessor_runtime_contract_sha256"],
                expected_network_mode=tx["predecessor_network_mode"],
                expected_peer_runtime=tx["pre_peer_runtime"],
                expected_docker_volumes=tx["pre_docker_volumes"],
                observed_docker_volumes=self.host.docker_volume_names(),
                broker_residue_containers=self.host.component_container_residue("broker"),
                port_1883_endpoints=self.host.broker_listener_endpoints(1883),
                ingress_guard_active=self.host.broker_ingress_guard_active(),
                expected_dynsec_summary=tx["broker_backup"]["dynsec_summary"],
                broker_data_dir=self.broker_data_dir,
                expected_owner=self.expected_broker_owner,
                ha_credentials=ha_creds,
                manager_credentials=mgr_creds,
                ca_file=self.ca_file,
                tls_server_name=self.tls_server_name,
            )
        except (UpdaterV2Error, UpdaterError, OSError, subprocess.SubprocessError):
            return self._acceptance_observation(EVIDENCE_UNAVAILABLE, "broker_target_checks_unavailable")
        if report.get("verdict") == PASS:
            monitoring = self._observe_qualified_monitoring(tx, snapshot)
            verdict = PASS if monitoring is not None else EVIDENCE_UNAVAILABLE
            report["checks"]["monitoring_path"] = {
                "pass": verdict == PASS,
                "verdict": verdict,
                "evidence_sha256": monitoring["sha256"] if monitoring else None,
                "method": monitoring["method"] if monitoring else None,
            }
            if monitoring is None:
                report["verdict"] = EVIDENCE_UNAVAILABLE
                report["failed_checks"].append("monitoring_path")
        if report.get("verdict") not in {PASS, PROVEN_FAIL, EVIDENCE_UNAVAILABLE}:
            return self._acceptance_observation(EVIDENCE_UNAVAILABLE, "broker_target_verdict_invalid")
        return report

    def _execute_rollback(
        self,
        tx: dict[str, Any],
        *,
        failure_code: str,
    ) -> dict[str, Any]:
        """Idempotent autonomous rollback to healthy predecessor Broker + Services."""
        if tx["status"] == "COMMITTED":
            raise UpdaterV2Error("committed_transaction_rollback_forbidden")
        if not broker_install_accepted(tx):
            raise UpdaterV2Error("broker_install_acceptance_unproven")
        if tx["phase"] == B9 and tx.get("rollback_step") in PREDECESSOR_RECOVERY_STEPS:
            return self._resume_predecessor(tx)
        tx["phase"] = B9
        tx["status"] = "RECOVERING"
        tx["recovery_required"] = True
        if not tx.get("failure_code"):
            tx["failure_code"] = failure_code
        tx = self.store.write(tx)

        # Step 1: Stop services + broker safely
        tx["rollback_step"] = "STOPPING_SERVICES_AND_BROKER"
        tx = self.store.write(tx)
        self.host.quiesce_component("broker")

        # Step 2: Restore /var/lib/n3wfc4-broker ONLY if target_writes_possible is True
        if tx["target_writes_possible"]:
            backup_info = tx.get("broker_backup")
            if not isinstance(backup_info, dict) or not backup_info.get("backup_dir"):
                raise UpdaterV2Error("broker_rollback_backup_missing")
            backup_dir = Path(backup_info["backup_dir"])
            existing_restore = tx.get("broker_data_restore")
            # Only verify backup if we haven't already PUBLISHED the restore
            if not (
                isinstance(existing_restore, dict)
                and existing_restore.get("step") in {"PUBLISHED", "CLEANED"}
            ):
                verify_broker_backup(backup_dir)

            tx["rollback_step"] = "RESTORING_BROKER_DATA"
            tx = self.store.write(tx)

            def _record_step(step_state: dict[str, Any]) -> None:
                tx["broker_data_restore"] = copy.deepcopy(step_state)
                self.store.write(tx)

            final_restore = restore_broker_backup(
                backup_dir,
                self.broker_data_dir,
                tx_id=tx["transaction_id_sha256"],
                expected_owner=self.expected_broker_owner,
                existing_restore_state=existing_restore,
                on_step=_record_step,
            )
            tx["broker_data_restore"] = final_restore
            tx = self.store.write(tx)

        # Step 3: Restore Broker image binding to predecessor (preserving legacy_static if started there)
        tx["rollback_step"] = "RESTORING_PREDECESSOR_BINDING"
        tx = self.store.write(tx)
        predecessor_mode = tx.get("predecessor_binding_mode", "dynamic")
        if predecessor_mode == "legacy_static":
            before_render = None
            try:
                current_binding = self.host.component_binding_v2("broker")
                if current_binding not in {tx["target_image"], tx["predecessor_image"]}:
                    raise UpdaterV2Error("broker_rollback_binding_unknown")
                if current_binding == tx["target_image"]:
                    before_render = self.host.render_compose()
            except UpdaterError as error:
                # Re-entrant recovery if a prior crash occurred between restoring
                # docker-compose.yml (static predecessor) and removing GH_BROKER_IMAGE from .env.
                if str(error) != "broker_compose_env_image_drift":
                    raise
            self.host.restore_component_binding(
                "broker",
                tx["target_image"],
                tx["predecessor_image"],
                "legacy_static",
            )
            if self.host.component_binding_v2("broker") != tx["predecessor_image"]:
                raise UpdaterV2Error("broker_rollback_binding_restore_unverified")
            if before_render is not None:
                after_render = self.host.render_compose()
                validate_component_candidate(
                    before_render,
                    after_render,
                    "broker",
                    tx["target_image"],
                    tx["predecessor_image"],
                )
        else:
            current_binding = self.host.component_binding_v2("broker")
            if current_binding not in {tx["target_image"], tx["predecessor_image"]}:
                raise UpdaterV2Error("broker_rollback_binding_unknown")
            if current_binding == tx["target_image"]:
                before_render = self.host.render_compose()
                self.host.rewrite_component_image(
                    "broker",
                    tx["target_image"],
                    tx["predecessor_image"],
                )
                after_render = self.host.render_compose()
                validate_component_candidate(
                    before_render,
                    after_render,
                    "broker",
                    tx["target_image"],
                    tx["predecessor_image"],
                )

        # Persist the boundary before giving the restored predecessor permission to run.
        tx["rollback_step"] = STARTING_PREDECESSOR
        return self._resume_predecessor(self.store.write(tx))

    def _predecessor_result(
        self, tx: dict[str, Any], verdict: str, reason: str | None,
    ) -> dict[str, Any]:
        health = {"verdict": verdict, "reason": reason}
        if verdict == PASS:
            tx.update(
                rollback_step="COMPLETED", phase=B10B, status="ROLLED_BACK",
                recovery_required=False, rolled_back_at_unix=int(time.time()),
            )
        if verdict == PASS or tx.get("predecessor_health") != health:
            tx["predecessor_health"] = health
            tx = self.store.write(tx)
        return self._public_result("rollback", tx)

    def _restored_data_drift(self, tx: dict[str, Any]) -> bool:
        live = self.broker_data_dir.lstat()
        mode = stat.S_IMODE(live.st_mode)
        if (
            not stat.S_ISDIR(live.st_mode)
            or mode & 0o700 != 0o700
            or mode & 0o022
            or (self.expected_broker_owner is not None
                and (live.st_uid, live.st_gid) != self.expected_broker_owner)
        ):
            return True
        if not tx["target_writes_possible"]:
            return False
        restore = tx.get("broker_data_restore")
        return (
            not isinstance(restore, dict)
            or restore.get("step") != "CLEANED"
            or restore.get("published_inode") != live.st_ino
            or restore.get("live_dev") != live.st_dev
        )

    @staticmethod
    def _predecessor_binding_matches(tx: dict[str, Any], observed: dict[str, Any]) -> bool:
        bindings = {
            "broker": tx["predecessor_image"],
            **{peer: runtime["image_ref"] for peer, runtime in tx["pre_peer_runtime"].items()},
        }
        return (
            observed.get("image_bindings") == bindings
            and observed.get("image_binding_modes", {}).get("broker")
            == tx.get("predecessor_binding_mode", "dynamic")
        )

    def _predecessor_observation_error(self, tx: dict[str, Any], error: Exception) -> dict[str, Any]:
        if code := self._observed_drift_code(error):
            return self._predecessor_result(tx, PROVEN_FAIL, code)
        return self._predecessor_result(tx, EVIDENCE_UNAVAILABLE, "broker_predecessor_observation_unavailable")

    def _resume_predecessor(self, tx: dict[str, Any]) -> dict[str, Any]:
        try:
            if self._restored_data_drift(tx):
                return self._predecessor_result(tx, PROVEN_FAIL, "broker_restored_data_identity_drift")
            observed = self.host.observe_state_v2()
            boot = self.host.broker_recovery_boot_identity()
        except (UpdaterV2Error, UpdaterError, OSError, subprocess.SubprocessError) as error:
            return self._predecessor_observation_error(tx, error)
        if not self._predecessor_binding_matches(tx, observed):
            return self._predecessor_result(tx, PROVEN_FAIL, "broker_predecessor_binding_drift")

        if observed["application_state"] in {"stopped", "broker_and_services_stopped"}:
            if tx.get("predecessor_start_boot") == boot:
                if (tx.get("predecessor_health") == {
                        "verdict": PROVEN_FAIL, "reason": "broker_predecessor_stopped_after_start",
                    } and tx.get("predecessor_application_retry_boot") != boot
                        and tx.get("rollback_step") == VERIFYING_PREDECESSOR
                        and observed["application_state"] == "stopped"
                        and self.host.broker_peer_start_condition_failed()):
                    try:
                        self.host.broker_continuity({
                            "image_ref": tx["predecessor_image"], "image_id": tx["predecessor_image_id"],
                        })
                        if any(self.host.image_id(peer["image_ref"]) != peer["image_id"]
                               for peer in tx["pre_peer_runtime"].values()):
                            return self._predecessor_result(tx, PROVEN_FAIL, "broker_predecessor_peer_runtime_drift")
                        tx["predecessor_application_retry_boot"] = boot
                        tx = self.store.write(tx)
                        with self._controlled_broker_start_window(tx, application=True):
                            self.host.start_broker_peer_services()
                    except (UpdaterV2Error, UpdaterError, OSError, subprocess.SubprocessError):
                        return self._predecessor_result(tx, EVIDENCE_UNAVAILABLE, "broker_predecessor_start_unproven")
                    return self._resume_predecessor(tx)
                return self._predecessor_result(tx, PROVEN_FAIL, "broker_predecessor_stopped_after_start")
            try:
                image_id = self.host.image_id(tx["predecessor_image"])
                if observed["application_state"] == "stopped":
                    self.host.broker_continuity({
                        "image_ref": tx["predecessor_image"], "image_id": tx["predecessor_image_id"],
                    })
            except (UpdaterV2Error, UpdaterError, OSError, subprocess.SubprocessError) as error:
                if isinstance(error, UpdaterError) and str(error) == "broker_continuity_failed":
                    return self._predecessor_result(tx, PROVEN_FAIL, "broker_predecessor_runtime_drift")
                return self._predecessor_result(tx, EVIDENCE_UNAVAILABLE, "broker_predecessor_image_unavailable")
            if image_id is None:
                return self._predecessor_result(tx, EVIDENCE_UNAVAILABLE, "broker_predecessor_image_unavailable")
            if image_id != tx["predecessor_image_id"]:
                return self._predecessor_result(tx, PROVEN_FAIL, "broker_predecessor_staged_image_drift")
            tx["rollback_step"] = STARTING_PREDECESSOR
            tx = self.store.write(tx)
            try:
                with self._controlled_broker_start_window(tx), self._controlled_broker_start_window(tx, application=True):
                    self.host.start_broker_services()
            except (UpdaterV2Error, UpdaterError, OSError, subprocess.SubprocessError):
                return self._predecessor_result(tx, EVIDENCE_UNAVAILABLE, "broker_predecessor_start_unproven")
            tx.update(rollback_step=VERIFYING_PREDECESSOR, predecessor_start_boot=boot)
            tx = self.store.write(tx)
            try:
                observed = self.host.observe_state_v2()
            except (UpdaterV2Error, UpdaterError, OSError, subprocess.SubprocessError) as error:
                return self._predecessor_observation_error(tx, error)

        if observed["application_state"] != "running":
            return self._predecessor_result(tx, EVIDENCE_UNAVAILABLE, "broker_predecessor_runtime_unavailable")
        if not self._predecessor_binding_matches(tx, observed):
            return self._predecessor_result(tx, PROVEN_FAIL, "broker_predecessor_binding_drift")
        if tx.get("predecessor_start_boot") != boot or tx["rollback_step"] != VERIFYING_PREDECESSOR:
            tx.update(rollback_step=VERIFYING_PREDECESSOR, predecessor_start_boot=boot)
            tx = self.store.write(tx)

        post = observed["snapshot"]
        broker = post["runtime"]["broker"]
        if (
            broker.get("image_ref") != tx["predecessor_image"]
            or broker.get("image_id") != tx["predecessor_image_id"]
            or broker.get("network_mode") != tx["predecessor_network_mode"]
            or broker.get("platform") != SUPPORTED_PLATFORM
            or broker.get("runtime_contract_sha256") != tx["predecessor_runtime_contract_sha256"]
        ):
            return self._predecessor_result(tx, PROVEN_FAIL, "broker_predecessor_runtime_drift")
        try:
            adapter_for("broker").verify_peer_runtime(post, tx["pre_peer_runtime"])
        except UpdaterV2Error:
            return self._predecessor_result(tx, PROVEN_FAIL, "broker_predecessor_peer_runtime_drift")
        if observed.get("health_state") != "HEALTHY":
            return self._predecessor_result(tx, EVIDENCE_UNAVAILABLE, "broker_predecessor_health_unavailable")
        monitoring = self._observe_qualified_monitoring(tx, post)
        if monitoring is None:
            return self._predecessor_result(tx, EVIDENCE_UNAVAILABLE, "broker_predecessor_monitoring_unavailable")
        tx["predecessor_monitoring_sha256"] = monitoring["sha256"]
        tx["predecessor_monitoring_method"] = monitoring["method"]
        return self._predecessor_result(tx, PASS, None)

    def advance_or_recover(self, *, pending_only: bool = False) -> dict[str, Any]:
        """Host-autonomous startup/timer recovery entrypoint (V1.3 two-terminal-state)."""
        if not self.store.path.exists() and not self.store.path.is_symlink():
            return {
                "schema": BROKER_STATUS_SCHEMA,
                "status": "NO_PENDING_RECOVERY",
                "component": "broker",
                "transaction_status": None,
                "phase": None,
            }
        with self.store.lock():
            tx = self.store.read()
            if tx is None or tx["status"] in BROKER_TERMINAL_STATUSES:
                return {
                    "schema": BROKER_STATUS_SCHEMA,
                    "status": "NO_PENDING_RECOVERY",
                    "component": "broker",
                    "transaction_status": tx["status"] if tx else None,
                    "phase": tx["phase"] if tx else None,
                }

            phase = tx["phase"]
            if phase in {B1, B2}:
                return self._finalize_rejected_prepare(
                    tx, "broker_pre_stop_interrupted"
                )
            if phase == B3:
                return {
                    "schema": BROKER_STATUS_SCHEMA,
                    "status": "NO_PENDING_RECOVERY" if pending_only else "READY_TO_INSTALL",
                    "component": "broker",
                    "transaction_status": tx["status"],
                    "phase": phase,
                }

            if not broker_install_accepted(tx):
                raise UpdaterV2Error("broker_install_acceptance_unproven")
            try:
                if phase == B4:
                    # B4 precedes the first stop and any target writes. Keep the
                    # running predecessor and verify its exact identity through B9.
                    tx.update(
                        phase=B9, status="RECOVERING", recovery_required=True,
                        rollback_step=VERIFYING_PREDECESSOR, failure_code="broker_revalidation_interrupted",
                    )
                    return self._resume_predecessor(self.store.write(tx))

                if phase in PRE_TARGET_WRITE_STOPPED_PHASES:
                    return self._execute_rollback(
                        tx, failure_code="broker_pre_cutover_interrupted"
                    )

                if phase == B7:
                    # Interrupted while starting target (or rebooted with boot-guard blocking).
                    # Per V1.3 Section 5, take the provably safe predecessor rollback path!
                    return self._execute_rollback(
                        tx, failure_code="broker_target_start_interrupted"
                    )

                if phase == B8:
                    return self._run_acceptance_or_rollback(tx, operation="recover")

                if phase == B9:
                    return self._execute_rollback(
                        tx,
                        failure_code=tx.get("failure_code") or "broker_rollback_resumed",
                    )

                raise UpdaterV2Error(f"broker_unhandled_phase:{phase}")
            finally:
                self.host.release_component_guard()

    def status(self) -> dict[str, Any]:
        tx = self.store.read()
        if tx is None:
            return {
                "schema": BROKER_STATUS_SCHEMA,
                "component": "broker",
                "status": "IDLE",
                "phase": None,
                "recovery_required": False,
                "install_accepted": False,
                "authorization_consumed": False,
                "error_code": None,
                "transaction_id_sha256": None,
            }
        return self._public_result("status", tx)

    @staticmethod
    def _public_result(operation: str, tx: dict[str, Any]) -> dict[str, Any]:
        return {
            "schema": BROKER_STATUS_SCHEMA,
            "operation": operation,
            "component": "broker",
            "status": tx["status"],
            "phase": tx["phase"],
            "recovery_required": tx["recovery_required"],
            "install_accepted": broker_install_accepted(tx),
            "authorization_consumed": tx["authorization_consumed"],
            "error_code": tx.get("failure_code"),
            "transaction_id_sha256": tx["transaction_id_sha256"],
            "predecessor_image": tx["predecessor_image"],
            "target_image": tx["target_image"],
            "acceptance_attempts": tx["acceptance_attempts"],
            "acceptance_verdict": (tx.get("last_acceptance_report") or {}).get("verdict"),
            "acceptance_next_attempt_at_unix": tx.get("acceptance_next_attempt_at_unix") if tx["phase"] == B8 else None,
            "rollback_step": tx.get("rollback_step"),
            "predecessor_health": tx.get("predecessor_health"),
            "broker_data_restore": tx.get("broker_data_restore"),
            "capacity_events": tx.get("capacity_events", []),
        }
