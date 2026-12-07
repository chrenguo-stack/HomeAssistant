from __future__ import annotations

import os
import re
import sqlite3
import subprocess
import time
from dataclasses import asdict
from pathlib import Path
from typing import TYPE_CHECKING, Any

from n3w_t1_core_updater_a1_policy import A1Policy, LocalA1Policy
from n3w_t1_core_updater_common import UpdaterError
from n3w_t1_core_updater_components import adapter_for
from n3w_t1_core_updater_v2_common import (
    APPLY_CONFIRMATION_V2,
    AUTHORIZATION_ID,
    INSPECT_SCHEMA_V2,
    PLAN_SCHEMA_V2,
    ROLLBACK_CONFIRMATION_V2,
    STATUS_SCHEMA_V2,
    TERMINAL_TX_V2,
    TX_SCHEMA_V2,
    ComponentTarget,
    UpgradeBaseline,
    UpdaterV2Error,
    V2Host,
    sha256_file,
    sha256_bytes,
    canonical,
    safe_error_code,
    validate_component_candidate,
)
from n3w_t1_core_updater_v2_state import V2StateStore

if TYPE_CHECKING:
    from n3w_t1_core_updater_release_contract import ReleasePin


MANAGER_TARGET_ATTEMPTS = 3
MANAGER_TARGET_RETRY_SECONDS = 30


class ManagerTargetEvidenceUnavailable(UpdaterV2Error):
    pass


class MultiComponentCoreUpdater:
    def __init__(
        self,
        host: V2Host,
        store: V2StateStore,
        policy: A1Policy | None = None,
    ) -> None:
        self.host = host
        self.store = store
        self.policy = policy or LocalA1Policy()

    @staticmethod
    def _public_snapshot(snapshot: dict[str, Any]) -> dict[str, Any]:
        runtime = snapshot["runtime"]
        return {
            "image_bindings": snapshot["image_bindings"],
            "image_binding_modes": snapshot["image_binding_modes"],
            "compose_env_sha256": snapshot["compose_env_sha256"],
            "compose_render_sha256": snapshot["compose_render_sha256"],
            "services_unit": snapshot["services_unit"],
            "runtime": {
                name: {
                    "image_ref": runtime[name]["image_ref"],
                    "image_id": runtime[name]["image_id"],
                    "network_mode": runtime[name]["network_mode"],
                    "platform": runtime[name]["platform"],
                    "runtime_contract_sha256": runtime[name][
                        "runtime_contract_sha256"
                    ],
                }
                for name in ("broker", "manager", "homeassistant")
            },
            "listeners": snapshot["listeners"],
            "mqtt_authenticated": snapshot.get("mqtt_authenticated"),
            "homeassistant_http_status": snapshot.get(
                "homeassistant_http_status"
            ),
        }

    def _classify_transaction_state(
        self,
        transaction: dict[str, Any],
        observed: dict[str, Any],
    ) -> tuple[str, str]:
        component = transaction.get("component")
        if component not in {"manager", "homeassistant", "broker"}:
            return "UNRESOLVED", "FAILED"

        bindings = observed.get("image_bindings")
        modes = observed.get("image_binding_modes")
        if not isinstance(bindings, dict) or not isinstance(modes, dict):
            return "UNRESOLVED", "FAILED"
        binding = bindings.get(component)
        binding_mode = modes.get(component)
        predecessor = transaction.get("predecessor_image")
        predecessor_mode = transaction.get(
            "predecessor_binding_mode",
            "dynamic",
        )
        if predecessor_mode not in {"dynamic", "legacy_static"}:
            return "UNRESOLVED", "FAILED"
        target_doc = transaction.get("target")
        target = (
            target_doc.get("target_image_ref")
            if isinstance(target_doc, dict)
            else None
        )
        application_state = observed.get("application_state")
        health_state = str(observed.get("health_state") or "FAILED")

        if application_state == "stopped" or (
            component == "broker"
            and application_state == "broker_and_services_stopped"
        ):
            if binding == predecessor and binding_mode == predecessor_mode:
                return "APPLICATION_STOPPED_PREDECESSOR", "NOT_RUNNING"
            if (
                binding == predecessor
                and predecessor_mode == "legacy_static"
                and binding_mode == "dynamic"
            ):
                return (
                    "APPLICATION_STOPPED_PREDECESSOR_TRANSITION",
                    "NOT_RUNNING",
                )
            if binding == target and binding_mode == "dynamic":
                return "APPLICATION_STOPPED_TARGET", "NOT_RUNNING"
            return "UNRESOLVED", "FAILED"

        if application_state != "running":
            return "UNRESOLVED", "FAILED"

        snapshot = observed.get("snapshot")
        runtime = snapshot.get("runtime") if isinstance(snapshot, dict) else None
        item = runtime.get(component) if isinstance(runtime, dict) else None
        if not isinstance(item, dict):
            return "UNRESOLVED", "FAILED"

        adapter = adapter_for(component)
        peer_authority = transaction.get("pre_peer_runtime")
        if (
            not isinstance(peer_authority, dict)
            or set(peer_authority) != set(adapter.peers)
        ):
            return "UNRESOLVED", "FAILED"
        try:
            adapter.verify_peer_runtime(
                snapshot,
                peer_authority,
            )
        except Exception:
            return "UNRESOLVED", "FAILED"

        predecessor_runtime_matches = (
            binding == predecessor
            and item.get("image_ref") == predecessor
            and item.get("image_id") == transaction.get("predecessor_image_id")
            and item.get("runtime_contract_sha256")
            == transaction.get("predecessor_runtime_contract_sha256")
        )
        if predecessor_runtime_matches and binding_mode == predecessor_mode:
            return "PREDECESSOR_BOUND_RUNNING", health_state
        if (
            predecessor_runtime_matches
            and predecessor_mode == "legacy_static"
            and binding_mode == "dynamic"
        ):
            return "PREDECESSOR_BINDING_TRANSITION_RUNNING", health_state

        if (
            binding == target
            and binding_mode == "dynamic"
            and item.get("image_ref") == target
            and item.get("image_id")
            == transaction.get("target_runtime_image_id")
            and item.get("runtime_contract_sha256")
            == transaction.get("predecessor_runtime_contract_sha256")
        ):
            return "TARGET_BOUND_RUNNING", health_state

        return "UNRESOLVED", "FAILED"

    def runtime_state(self) -> dict[str, Any]:
        transaction = self.store.read()
        legacy = self.store.read_legacy()
        observed = self.host.observe_state_v2()

        runtime_class = "NO_V2_TRANSACTION"
        health_state = str(observed.get("health_state") or "FAILED")
        if isinstance(transaction, dict):
            runtime_class, health_state = self._classify_transaction_state(
                transaction,
                observed,
            )

        public_observed = {
            "application_state": observed.get("application_state"),
            "services_owner_state": observed.get("services_owner_state"),
            "running_counts": observed.get("running_counts"),
            "image_bindings": observed.get("image_bindings"),
            "image_binding_modes": observed.get("image_binding_modes"),
            "listeners": observed.get("listeners"),
            "health_state": observed.get("health_state"),
            "snapshot": (
                self._public_snapshot(observed["snapshot"])
                if isinstance(observed.get("snapshot"), dict)
                else None
            ),
        }
        return {
            "schema": STATUS_SCHEMA_V2,
            "status": "PASS",
            "operation": "runtime-state",
            "component": (
                transaction.get("component")
                if isinstance(transaction, dict)
                else None
            ),
            "mutation": False,
            "runtime_class": runtime_class,
            "health_state": health_state,
            "observed": public_observed,
            "transaction": transaction,
            "legacy_manager_transaction": legacy,
        }

    def baseline(self) -> dict[str, Any]:
        snapshot = self.host.inspect_v2()
        self.host.assert_mutation_safe("broker")
        policy = self.policy.capture()
        self.policy.validate_pre("manager", policy)
        baseline = UpgradeBaseline(
            stack_images=dict(snapshot["image_bindings"]),
            image_binding_modes=dict(snapshot["image_binding_modes"]),
            platforms={
                component: snapshot["runtime"][component]["platform"]
                for component in ("manager", "homeassistant", "broker")
            },
            runtime_contract_sha256={
                component: snapshot["runtime"][component][
                    "runtime_contract_sha256"
                ]
                for component in ("manager", "homeassistant", "broker")
            },
            a1_hard_authority=self.policy.hard_authority(policy),
            a1_classification_sha256=(
                "e664ced300ea2bb743b116550b7a3e22237e7f556f54400a060eef30671d30e7"
            ),
        )
        return baseline.public()

    def _validate_baseline(
        self,
        component: str,
        baseline: UpgradeBaseline,
        snapshot: dict[str, Any],
        policy: dict[str, Any],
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
            current = snapshot["runtime"][name].get(
                "runtime_contract_sha256"
            )
            if current != expected:
                raise UpdaterV2Error(
                    f"baseline_runtime_contract_drift:{name}"
                )
        self.policy.validate_baseline(
            component,
            policy,
            baseline.a1_hard_authority,
        )

    def inspect(self, component: str | None = None) -> dict[str, Any]:
        snapshot = self.host.inspect_v2()
        policy = self.policy.capture()
        if component is not None:
            adapter_for(component)
            self.policy.validate_pre(component, policy)
        return {
            "schema": INSPECT_SCHEMA_V2,
            "status": "PASS",
            "operation": "inspect",
            "component": component or "all",
            "mutation": False,
            "snapshot": self._public_snapshot(snapshot),
            "a1_policy_sha256": sha256_bytes(canonical(policy)),
        }

    def _require_manager_target(self, target: ComponentTarget) -> None:
        if target.component != "manager":
            raise UpdaterV2Error("generic_v2_manager_only")

    def plan(
        self,
        target: ComponentTarget,
        baseline: UpgradeBaseline,
        tar_path: Path | None = None,
    ) -> dict[str, Any]:
        self._require_manager_target(target)
        adapter = adapter_for(target.component)
        pre = self.host.inspect_v2()
        self.host.assert_mutation_safe(target.component)
        self.host.assert_component_upgradeable(target.component)
        policy = self.policy.capture()
        self.policy.validate_pre(target.component, policy)
        self._validate_baseline(
            target.component,
            baseline,
            pre,
            policy,
        )

        current = adapter.current_binding(pre)
        predecessor_mode = pre["image_binding_modes"][target.component]
        if current != target.expected_predecessor_image_ref:
            raise UpdaterV2Error("target_predecessor_mismatch")
        if current == target.target_image_ref:
            raise UpdaterV2Error("target_already_active")

        predecessor_id = self.host.image_id(current)
        runtime = pre["runtime"][target.component]
        if predecessor_id != runtime["image_id"]:
            raise UpdaterV2Error("predecessor_image_authority_drift")

        target_prestate = self.host.image_id(target.target_image_ref)
        archive_verified = False
        if tar_path is not None:
            if sha256_file(tar_path) != target.target_archive_sha256:
                raise UpdaterV2Error("target_archive_sha256_mismatch")
            archive_verified = True
            if target_prestate is not None:
                self.host.verify_image_archive(
                    target.target_image_ref,
                    tar_path,
                    target.target_archive_sha256,
                )
        elif target_prestate is not None:
            raise UpdaterV2Error("target_image_portable_identity_requires_archive")

        return {
            "schema": PLAN_SCHEMA_V2,
            "status": "PASS",
            "operation": "plan",
            "component": target.component,
            "mutation": False,
            "current": {
                "image": current,
                "image_id": predecessor_id,
                "binding_mode": predecessor_mode,
            },
            "target": target.public(),
            "baseline_sha256": sha256_bytes(canonical(baseline.public())),
            "target_image_prestate": (
                "ABSENT" if target_prestate is None else "PRESENT_AND_EXACT"
            ),
            "target_archive_verified": archive_verified,
            "actions": [
                "verify_or_load_exact_target_image",
                f"quiesce_{target.component}_production_owner",
                *(
                    ["verify_quiesced_manager_data_backup_and_restore_capacity"]
                    if target.component == "manager" else []
                ),
                *(
                    [f"converge_{target.component}_runtime_template"]
                    if predecessor_mode == "legacy_static"
                    else []
                ),
                f"replace_only_{target.component}_image_binding",
                "validate_effective_compose_delta_target_only",
                f"activate_{target.component}_production_owner",
                "verify_target_and_peer_hard_contracts",
                "verify_a1_soft_runtime_health",
            ],
            "rollback_available": True,
        }

    def apply(
        self,
        target: ComponentTarget,
        baseline: UpgradeBaseline,
        tar_path: Path,
        *,
        authorization_id: str,
        confirmation: str,
        expected_release_id: str | None = None,
    ) -> dict[str, Any]:
        self._require_manager_target(target)
        if os.geteuid() != 0:
            raise UpdaterV2Error("root_required")
        if confirmation != APPLY_CONFIRMATION_V2:
            raise UpdaterV2Error("apply_confirmation_missing")
        if AUTHORIZATION_ID.fullmatch(authorization_id) is None:
            raise UpdaterV2Error("authorization_id_invalid")
        with self.store.lock():
            try:
                return self._apply_locked(
                    target,
                    baseline,
                    tar_path,
                    authorization_id=authorization_id,
                    expected_release_id=expected_release_id,
                )
            finally:
                self.host.release_component_guard()

    def _recheck_install_admission(
        self, target: ComponentTarget, archive: Path, pre: dict[str, Any], *, baseline_sha: str,
        authorization_id: str, authorization_sha: str, predecessor_available: bool, target_present: bool,
    ) -> tuple[str, ReleasePin]:
        from n3w_t1_core_updater_release_contract import LocalComponentInstall

        admission = LocalComponentInstall.read(self.store.root, target, baseline_sha, pre)
        release = admission.verify_install(
            target, archive, authorization_id=authorization_id,
            consumed=self.store.was_authorization_consumed(authorization_sha),
            recovery_ready=predecessor_available and pre["image_binding_modes"][target.component] == "dynamic",
            archive_capacity=lambda required: (
                target_present or self.host.image_storage_available_bytes() >= required
            ),
        )
        return admission.transaction_id, release.pin

    def _apply_locked(
        self,
        target: ComponentTarget,
        baseline: UpgradeBaseline,
        tar_path: Path,
        *,
        authorization_id: str,
        expected_release_id: str | None = None,
    ) -> dict[str, Any]:
        if sha256_file(tar_path) != target.target_archive_sha256:
            raise UpdaterV2Error("target_archive_sha256_mismatch")

        adapter = adapter_for(target.component)
        pre = self.host.inspect_v2()
        self.host.assert_mutation_safe(target.component)
        self.host.assert_component_upgradeable(target.component)
        pre_policy = self.policy.capture()
        self.policy.validate_pre(target.component, pre_policy)
        self._validate_baseline(
            target.component,
            baseline,
            pre,
            pre_policy,
        )

        predecessor = adapter.current_binding(pre)
        if predecessor != target.expected_predecessor_image_ref:
            raise UpdaterV2Error("target_predecessor_mismatch")
        predecessor_id = self.host.image_id(predecessor)
        if predecessor_id != pre["runtime"][target.component]["image_id"]:
            raise UpdaterV2Error("predecessor_image_authority_drift")

        target_prestate = self.host.image_id(target.target_image_ref)
        baseline_sha = sha256_bytes(canonical(baseline.public()))
        authorization_sha = sha256_bytes(authorization_id.encode("utf-8"))
        transaction_id, release_pin = self._recheck_install_admission(
            target, tar_path, pre, baseline_sha=baseline_sha, authorization_id=authorization_id,
            authorization_sha=authorization_sha, predecessor_available=predecessor_id is not None,
            target_present=target_prestate is not None,
        )
        if expected_release_id is not None and release_pin.release_id != expected_release_id:
            raise UpdaterV2Error("manager_install_release_changed")
        if target_prestate is not None and self.host.verify_image_archive(
            target.target_image_ref, tar_path, target.target_archive_sha256,
        ) != target_prestate:
            raise UpdaterV2Error("signed_release_target_image_conflict")
        manager_data = None
        trial_boot = None
        if target.component == "manager":
            self.host.require_manager_recovery_guard()
            trial_boot = self.host.manager_recovery_boot_identity()
            manager_data = self.host.manager_data_recovery(self.store.root).capture()
        self.store.prepare_new()
        tx = {
            "schema": TX_SCHEMA_V2,
            "status": "APPLYING",
            "phase": "AUTHORIZED",
            "component": target.component,
            "transaction_id_sha256": transaction_id,
            "signed_release": asdict(release_pin),
            "authorization_id_sha256": authorization_sha,
            "authorization_consumed": True,
            "predecessor_image": predecessor,
            "predecessor_image_id": predecessor_id,
            "predecessor_binding_mode": pre["image_binding_modes"][
                target.component
            ],
            "predecessor_network_mode": pre["runtime"][target.component][
                "network_mode"
            ],
            "predecessor_runtime_contract_sha256": pre["runtime"][
                target.component
            ]["runtime_contract_sha256"],
            "pre_peer_runtime": adapter.peer_runtime_authority(pre),
            "pre_a1_policy": pre_policy,
            "baseline_sha256": baseline_sha,
            "target": target.public(),
            "started_at_unix": int(time.time()),
            "candidate_image_preexisting": target_prestate is not None,
        }
        if manager_data is not None:
            tx["manager_data"] = manager_data
        self.store.write(tx)

        try:
            if target_prestate is None:
                self.host.load_image(tar_path)
                target_runtime_id = self.host.verify_image_archive(
                    target.target_image_ref, tar_path, target.target_archive_sha256,
                )
            else:
                target_runtime_id = target_prestate
            tx.update(
                phase="TARGET_IMAGE_READY",
                target_runtime_image_id=target_runtime_id,
            )
            self.store.write(tx)

            before_render = pre["compose_render"]
            tx.update(phase="QUIESCING")
            self.store.write(tx)
            adapter.quiesce(self.host)
            tx.update(phase="QUIESCED")
            self.store.write(tx)

            if manager_data is not None:
                self.host.assert_manager_data_quiesced()
                manager_data["backups"] = self.host.manager_data_recovery(self.store.root).create(
                    tx, lambda event: self._record_manager_capacity(tx, event),
                )
                self.host.assert_manager_data_quiesced()
                self.store.write(tx)

            self.host.rewrite_component_image(
                target.component,
                predecessor,
                target.target_image_ref,
            )
            after_render = self.host.render_compose()
            validate_component_candidate(
                before_render,
                after_render,
                target.component,
                predecessor,
                target.target_image_ref,
            )
            tx.update(phase="TARGET_BINDING_PUBLISHED")
            self.store.write(tx)

            tx.update(phase="ACTIVATING")
            if manager_data is not None:
                manager_data["target_writes_possible"] = True
            self.store.write(tx)
            self._activate_for_transaction(adapter, tx)
            if manager_data is not None:
                tx.update(phase="VERIFYING")
                manager_data["target_acceptance"] = {
                    "boot": trial_boot,
                    "max_attempts": MANAGER_TARGET_ATTEMPTS,
                    "retry_seconds": MANAGER_TARGET_RETRY_SECONDS,
                    "attempts": 0,
                    "next_attempt_at_unix": 0,
                    "verdict": "EVIDENCE_UNAVAILABLE",
                    "reason": "manager_target_not_observed",
                }
                self.store.write(tx)
                return self._advance_manager_target(tx, target, operation="apply")

            tx.update(phase="TARGET_RUNTIME_STARTED")
            self.store.write(tx)
            post = self.host.inspect_v2()
            self._validate_target_runtime(tx, target, post)
            post_policy = self.policy.capture()
            self.policy.validate_post(target.component, tx["pre_a1_policy"], post_policy)
            tx.update(phase="VERIFYING")
            self.store.write(tx)
            return self._commit_target(tx, post, post_policy, operation="apply")
        except Exception as error:
            durable = self.store.read()
            if durable is None or durable.get("status") == "COMMITTED":
                raise
            if "manager_data" in durable:
                may_have_mutated = durable["phase"] not in {"AUTHORIZED", "TARGET_IMAGE_READY"}
                durable.update(failure_reason=type(error).__name__, apply_error_code=safe_error_code(error))
                self.store.write(durable)
                recovery = self._resume_manager_locked(durable, operation="apply")
                if recovery["transaction_status"] != "ROLLED_BACK":
                    recovery["t1_mutation"] = may_have_mutated or recovery["t1_mutation"]
                    return recovery
                raise
            self._rollback_after_failure(
                target,
                durable,
                reason=type(error).__name__,
                error_code=safe_error_code(error),
            )
            raise

    @staticmethod
    def _validate_target_runtime(tx: dict[str, Any], target: ComponentTarget, post: dict[str, Any]) -> None:
        adapter = adapter_for(target.component)
        adapter.verify_target_runtime(
            post, target, tx["target_runtime_image_id"], tx["predecessor_network_mode"],
        )
        if post["image_binding_modes"].get(target.component) != "dynamic":
            raise UpdaterV2Error("post_target_binding_mode_invalid")
        if post["runtime"][target.component]["runtime_contract_sha256"] != tx["predecessor_runtime_contract_sha256"]:
            raise UpdaterV2Error("post_target_runtime_contract_drift")
        adapter.verify_peer_runtime(post, tx["pre_peer_runtime"])

    def _commit_target(
        self, tx: dict[str, Any], post: dict[str, Any], post_policy: dict[str, Any], *, operation: str,
    ) -> dict[str, Any]:
        self.store.write(dict(
            tx, status="COMMITTED", phase="COMMITTED", committed_at_unix=int(time.time()),
            post_a1_policy_sha256=sha256_bytes(canonical(post_policy)),
        ))
        return {
            "schema": STATUS_SCHEMA_V2, "status": "PASS", "operation": operation, "component": tx["component"],
            "transaction_status": "COMMITTED", "phase": "COMMITTED", "recovery_required": False,
            "authorization_consumed": True, "runtime": self._public_snapshot(post), "t1_mutation": True,
        }

    def _verify_manager_target(
        self, tx: dict[str, Any], target: ComponentTarget,
    ) -> tuple[dict[str, Any], dict[str, Any]]:
        try:
            boot = self.host.manager_recovery_boot_identity()
        except (OSError, UpdaterError, UpdaterV2Error) as error:
            raise ManagerTargetEvidenceUnavailable("manager_target_boot_unavailable") from error
        if boot != tx["manager_data"]["target_acceptance"]["boot"]:
            # The application start guard blocks unattended trial start on the new boot.
            raise UpdaterV2Error("manager_target_trial_interrupted_by_reboot")
        try:
            post = self.host.inspect_v2()
        except (UpdaterError, UpdaterV2Error, OSError, subprocess.SubprocessError) as error:
            code = self._recovery_code(error)
            if code in {
                "host_network_contract_drift", "runtime_network_contract_drift",
                "pull_policy_contract_drift", "compose_env_manager_image_drift",
            } or code.endswith(("_runtime_image_drift", "_compose_env_image_drift",
                                "_mqtt_authenticated_identity_mismatch")):
                raise
            raise ManagerTargetEvidenceUnavailable("manager_target_runtime_unavailable") from error
        self._validate_target_runtime(tx, target, post)
        try:
            post_policy = self.policy.capture()
        except sqlite3.Error as error:
            code = getattr(error, "sqlite_errorcode", 0)
            if (code & 0xFF) in (sqlite3.SQLITE_CORRUPT, sqlite3.SQLITE_NOTADB):
                raise UpdaterV2Error("manager_target_sqlite_corrupt") from error
            raise ManagerTargetEvidenceUnavailable("manager_target_a1_evidence_unavailable") from error
        except (UpdaterError, UpdaterV2Error, OSError, subprocess.SubprocessError) as error:
            raise ManagerTargetEvidenceUnavailable("manager_target_a1_evidence_unavailable") from error
        try:
            self.policy.validate_post("manager", tx["pre_a1_policy"], post_policy)
        except UpdaterV2Error as error:
            if self._recovery_code(error).startswith("a1_ha_storage_missing:"):
                raise ManagerTargetEvidenceUnavailable(self._recovery_code(error)) from error
            raise
        return post, post_policy

    def _rollback_manager_target(
        self, tx: dict[str, Any], error: Exception, *, operation: str,
    ) -> dict[str, Any]:
        tx.update(
            status="ROLLING_BACK", phase="ROLLBACK_AUTHORIZED",
            failure_reason=type(error).__name__, apply_error_code=safe_error_code(error),
        )
        self.store.write(tx)
        if operation == "apply":
            # Preserve the install caller's error contract. Its rollback handler uses this ledger.
            raise error
        return self._resume_manager_locked(tx, operation=operation)

    def _advance_manager_target(
        self, tx: dict[str, Any], target: ComponentTarget, *, operation: str,
    ) -> dict[str, Any]:
        from n3w_t1_core_updater_manager_data import validate_manager_data

        acceptance = validate_manager_data(tx)["target_acceptance"]
        now = int(time.time())
        if acceptance["attempts"] >= acceptance["max_attempts"]:
            return self._rollback_manager_target(
                tx, UpdaterV2Error("manager_target_evidence_budget_exhausted"), operation=operation,
            )
        if now >= acceptance["next_attempt_at_unix"]:
            # Charge a round before observing so killing the worker cannot reset the budget.
            acceptance.update(
                attempts=acceptance["attempts"] + 1, next_attempt_at_unix=now + acceptance["retry_seconds"],
                verdict="EVIDENCE_UNAVAILABLE", reason="manager_target_collection_interrupted",
            )
            self.store.write(tx)
            try:
                post, post_policy = self._verify_manager_target(tx, target)
            except ManagerTargetEvidenceUnavailable as error:
                acceptance["reason"] = self._recovery_code(error)
                if acceptance["attempts"] >= acceptance["max_attempts"]:
                    return self._rollback_manager_target(
                        tx, UpdaterV2Error("manager_target_evidence_budget_exhausted"), operation=operation,
                    )
                self.store.write(tx)
            except (UpdaterV2Error, UpdaterError) as error:
                acceptance.update(verdict="PROVEN_FAIL", reason=self._recovery_code(error))
                return self._rollback_manager_target(tx, error, operation=operation)
            else:
                acceptance.update(verdict="PASS", reason=None)
                return {**self._commit_target(tx, post, post_policy, operation=operation),
                        "target_acceptance": acceptance}
        return {
            "schema": STATUS_SCHEMA_V2, "status": "TARGET_EVIDENCE_PENDING", "operation": operation,
            "component": "manager", "transaction_status": tx["status"], "phase": tx["phase"],
            "recovery_required": True, "authorization_consumed": True, "t1_mutation": operation == "apply",
            "target_acceptance": acceptance,
        }

    def _record_manager_capacity(self, tx: dict[str, Any], event: dict[str, Any]) -> None:
        capacity = tx["manager_data"]["capacity"]
        for index, previous in enumerate(capacity):
            if (previous["operation"], previous["role"]) == (event["operation"], event["role"]):
                capacity[index] = dict(event)
                break
        else:
            capacity.append(dict(event))
        self.store.write(tx)

    @staticmethod
    def _manager_restore_owed(tx: dict[str, Any]) -> bool:
        data = tx.get("manager_data")
        if data is None:
            return False
        if data.get("target_writes_possible") is False:
            return False
        published = {role for role, step in data.get("restore", {}).items() if step.get("step") == "PUBLISHED"}
        return published != data["roots"].keys()

    def _restore_manager_data(self, tx: dict[str, Any]) -> None:
        if self._manager_restore_owed(tx):
            self.host.assert_manager_data_quiesced()
            self.host.manager_data_recovery(self.store.root).restore(
                tx, lambda event: self._record_manager_capacity(tx, event), lambda: self.store.write(tx),
            )
            if self._manager_restore_owed(tx):
                raise UpdaterV2Error("manager_data_restore_incomplete")

    def _verify_manager_peer_bindings(self, tx: dict[str, Any]) -> None:
        peers = tx.get("pre_peer_runtime")
        if not isinstance(peers, dict) or peers.keys() != {"broker", "homeassistant"}:
            raise UpdaterV2Error("manager_recovery_peer_authority_invalid")
        for peer, authority in peers.items():
            reference = authority["image_ref"]
            if self.host.component_binding_v2(peer) != reference:
                raise UpdaterV2Error(f"peer_runtime_drift:{peer}:image_ref")
            if self.host.image_id(reference) != authority["image_id"]:
                raise UpdaterV2Error(f"peer_runtime_drift:{peer}:image_id")

    def _manager_start_window(self, tx: dict[str, Any]):
        from n3w_t1_core_updater_manager_data import allow_manager_start

        self._verify_manager_peer_bindings(tx)
        return allow_manager_start(self.store.root, tx)

    def _activate_for_transaction(self, adapter, tx: dict[str, Any]) -> None:
        if "manager_data" not in tx:
            adapter.activate(self.host)
            return
        with self._manager_start_window(tx):
            adapter.activate(self.host)

    @staticmethod
    def manager_recovery_active(tx: dict[str, Any] | None) -> bool:
        return tx is not None and "manager_data" in tx and tx.get("status") not in TERMINAL_TX_V2

    def resume_manager_recovery(self) -> dict[str, Any] | None:
        """Take over the existing transaction once no installer holds its directory lock."""
        if not self.manager_recovery_active(self.store.read()):
            return None
        if os.geteuid() != 0:
            raise UpdaterV2Error("root_required")
        with self.store.lock():
            tx = self.store.read()
            if not self.manager_recovery_active(tx):
                return None
            if tx["phase"] == "VERIFYING" and "target_acceptance" in tx["manager_data"]:
                target = ComponentTarget.from_document(tx["target"])
                return self._advance_manager_target(tx, target, operation="recover")
            return self._resume_manager_locked(tx, operation="recover")

    @staticmethod
    def _recovery_code(error: Exception) -> str:
        code = safe_error_code(error)
        if re.fullmatch(r"(?:a1|ha|manager|peer_runtime|mqtt|broker|listener|homeassistant|services)_[a-z0-9_:]{1,170}", code):
            return code
        return type(error).__name__

    def _manager_recovery_result(
        self, tx: dict[str, Any], operation: str, verdict: str, code: str | None,
        *, snapshot: dict[str, Any] | None = None, mutated: bool = False,
    ) -> dict[str, Any]:
        data = tx["manager_data"]
        evidence = {"verdict": verdict, "reason": code}
        if verdict == "PASS":
            tx.update(status="ROLLED_BACK", phase="ROLLED_BACK", rolled_back_at_unix=int(time.time()))
        if verdict == "PASS" or data.get("predecessor_health") != evidence:
            data["predecessor_health"] = evidence
            self.store.write(tx)
        status = {
            "PASS": "PASS",
            "EVIDENCE_UNAVAILABLE": "RECOVERY_EVIDENCE_PENDING",
            "PROVEN_FAIL": "RECOVERY_NEEDS_REVIEW",
        }[verdict]
        return {
            "schema": STATUS_SCHEMA_V2, "operation": operation, "component": "manager", "status": status,
            "phase": tx["phase"], "transaction_status": tx["status"], "predecessor_health": evidence,
            "recovery_required": verdict != "PASS", "authorization_consumed": tx["authorization_consumed"],
            "t1_mutation": mutated,
            **({"runtime": self._public_snapshot(snapshot)} if snapshot is not None else {}),
        }

    def _mark_predecessor_health_pending(self, tx: dict[str, Any], boot: str) -> None:
        if (tx["phase"] != "PREDECESSOR_HEALTH_PENDING"
            or tx["manager_data"].get("predecessor_start_boot") != boot):
            tx.update(status="ROLLING_BACK", phase="PREDECESSOR_HEALTH_PENDING")
            tx["manager_data"]["predecessor_start_boot"] = boot
            self.store.write(tx)

    def _check_manager_predecessor(self, tx: dict[str, Any], operation: str, *, mutated: bool) -> dict[str, Any]:
        try:
            self.host.manager_data_recovery(self.store.root).verify_live_roots(tx)
        except OSError as error:
            return self._manager_recovery_result(
                tx, operation, "EVIDENCE_UNAVAILABLE", self._recovery_code(error), mutated=mutated,
            )
        except RuntimeError as error:
            return self._manager_recovery_result(tx, operation, "PROVEN_FAIL", self._recovery_code(error), mutated=mutated)
        try:
            snapshot = self.host.inspect_v2()
            observed = {
                "application_state": "running", "snapshot": snapshot, "health_state": "HEALTHY",
                "image_bindings": snapshot["image_bindings"], "image_binding_modes": snapshot["image_binding_modes"],
            }
            runtime_class, _ = self._classify_transaction_state(tx, observed)
            if runtime_class != "PREDECESSOR_BOUND_RUNNING":
                return self._manager_recovery_result(
                    tx, operation, "PROVEN_FAIL", "manager_predecessor_runtime_drift", mutated=mutated,
                )
            sample = self.policy.capture()
        except (OSError, RuntimeError, sqlite3.Error, subprocess.SubprocessError, ValueError) as error:
            code = self._recovery_code(error)
            proven = code.endswith("_runtime_image_drift") or code.endswith("_mqtt_authenticated_identity_mismatch")
            verdict = "PROVEN_FAIL" if proven else "EVIDENCE_UNAVAILABLE"
            return self._manager_recovery_result(tx, operation, verdict, code, mutated=mutated)
        try:
            self.policy.validate_post("manager", tx["pre_a1_policy"], sample)
        except (RuntimeError, ValueError) as error:
            code = self._recovery_code(error)
            verdict = "EVIDENCE_UNAVAILABLE" if code.startswith("a1_ha_storage_missing:") else "PROVEN_FAIL"
            return self._manager_recovery_result(tx, operation, verdict, code, mutated=mutated)
        tx.update(last_runtime_class="PREDECESSOR_BOUND_RUNNING", last_health_state="HEALTHY", t1_mutation=mutated)
        return self._manager_recovery_result(tx, operation, "PASS", None, snapshot=snapshot, mutated=mutated)

    def _resume_manager_locked(self, tx: dict[str, Any], *, operation: str) -> dict[str, Any]:
        target = ComponentTarget.from_document(tx["target"])
        if target.component != "manager" or target.expected_predecessor_image_ref != tx["predecessor_image"]:
            raise UpdaterV2Error("manager_recovery_target_invalid")
        try:
            observed = self.host.observe_manager_recovery_state()
            boot = self.host.manager_recovery_boot_identity()
        except (OSError, RuntimeError, subprocess.SubprocessError, ValueError) as error:
            return self._manager_recovery_result(tx, operation, "EVIDENCE_UNAVAILABLE", self._recovery_code(error))
        runtime_class, _ = self._classify_transaction_state(tx, observed)
        if runtime_class == "PREDECESSOR_BOUND_RUNNING":
            if self._manager_restore_owed(tx):
                return self._manager_recovery_result(
                    tx, operation, "PROVEN_FAIL", "manager_restore_owed_while_predecessor_running",
                )
            self._mark_predecessor_health_pending(tx, boot)
            return self._check_manager_predecessor(tx, operation, mutated=False)
        if runtime_class == "UNRESOLVED":
            verdict = "PROVEN_FAIL" if observed.get("application_state") in {"running", "stopped"} else "EVIDENCE_UNAVAILABLE"
            return self._manager_recovery_result(tx, operation, verdict, "manager_recovery_runtime_unresolved")
        pending = tx["phase"] == "PREDECESSOR_HEALTH_PENDING"
        if pending and (
            runtime_class != "APPLICATION_STOPPED_PREDECESSOR"
            or tx["manager_data"]["predecessor_start_boot"] == boot
        ):
            return self._manager_recovery_result(
                tx, operation, "PROVEN_FAIL", "manager_predecessor_stopped_or_binding_drift",
            )
        adapter = adapter_for("manager")
        mutated = False
        try:
            if self.host.image_id(tx["predecessor_image"]) != tx["predecessor_image_id"]:
                raise UpdaterV2Error("manager_recovery_predecessor_image_missing")
            self._verify_manager_peer_bindings(tx)
            if not pending:
                tx.update(status="ROLLING_BACK", phase="ROLLBACK_AUTHORIZED")
                self.store.write(tx)
                mutated = True
                if observed["application_state"] == "running":
                    adapter.quiesce(self.host)
                self._restore_manager_data(tx)
                self._restore_predecessor_binding(target, tx)
            self.host.manager_data_recovery(self.store.root).verify_live_roots(tx)
        except (OSError, RuntimeError, subprocess.SubprocessError, ValueError) as error:
            return self._manager_recovery_result(tx, operation, "PROVEN_FAIL", self._recovery_code(error), mutated=mutated)
        start_error = None
        try:
            with self._manager_start_window(tx):
                try:
                    self.host.start_manager_predecessor()
                except (OSError, RuntimeError, subprocess.SubprocessError) as error:
                    start_error = self._recovery_code(error)
        except (OSError, RuntimeError, subprocess.SubprocessError) as error:
            return self._manager_recovery_result(tx, operation, "PROVEN_FAIL", self._recovery_code(error), mutated=mutated)
        self._mark_predecessor_health_pending(tx, boot)
        if start_error is not None:
            return self._manager_recovery_result(tx, operation, "EVIDENCE_UNAVAILABLE", start_error, mutated=True)
        return self._check_manager_predecessor(tx, operation, mutated=True)

    @staticmethod
    def _predecessor_binding_mode(tx: dict[str, Any]) -> str:
        mode = tx.get("predecessor_binding_mode", "dynamic")
        if mode not in {"dynamic", "legacy_static"}:
            raise UpdaterV2Error("predecessor_binding_mode_invalid")
        return mode

    def _restore_predecessor_binding(
        self,
        target: ComponentTarget,
        tx: dict[str, Any],
    ) -> None:
        binding = self.host.component_binding_v2(target.component)
        if binding not in {
            target.target_image_ref,
            tx["predecessor_image"],
        }:
            raise UpdaterV2Error("rollback_binding_unknown")
        before_render = (
            self.host.render_compose()
            if binding == target.target_image_ref
            else None
        )
        predecessor_mode = self._predecessor_binding_mode(tx)
        if predecessor_mode == "legacy_static":
            self.host.restore_component_binding(
                target.component,
                target.target_image_ref,
                tx["predecessor_image"],
                predecessor_mode,
            )
        elif binding == target.target_image_ref:
            self.host.rewrite_component_image(
                target.component,
                target.target_image_ref,
                tx["predecessor_image"],
            )
        if before_render is not None:
            after_render = self.host.render_compose()
            validate_component_candidate(
                before_render,
                after_render,
                target.component,
                target.target_image_ref,
                tx["predecessor_image"],
            )

    def _rollback_after_failure(
        self,
        target: ComponentTarget,
        tx: dict[str, Any],
        *,
        reason: str,
        error_code: str,
    ) -> None:
        adapter = adapter_for(target.component)
        try:
            if tx.get("phase") in {"AUTHORIZED", "TARGET_IMAGE_READY"}:
                observed = self.host.observe_state_v2()
                runtime_class, health_state = self._classify_transaction_state(
                    tx,
                    observed,
                )
                if runtime_class != "PREDECESSOR_BOUND_RUNNING":
                    raise UpdaterV2Error("prestop_runtime_drift")
                if health_state != "HEALTHY":
                    self.host.wait_services()
                current = self.host.inspect_v2()
                if (
                    adapter.current_binding(current) != tx["predecessor_image"]
                    or current["image_binding_modes"].get(target.component)
                    != self._predecessor_binding_mode(tx)
                    or current["runtime"][target.component]["image_id"]
                    != tx["predecessor_image_id"]
                    or current["runtime"][target.component][
                        "runtime_contract_sha256"
                    ]
                    != tx["predecessor_runtime_contract_sha256"]
                ):
                    raise UpdaterV2Error("prestop_runtime_drift")
                adapter.verify_peer_runtime(current, tx["pre_peer_runtime"])
                self.policy.validate_post(
                    target.component,
                    tx["pre_a1_policy"],
                    self.policy.capture(),
                )
                tx.update(
                    status="ROLLED_BACK",
                    phase="ROLLED_BACK",
                    failure_reason=reason,
                    apply_error_code=error_code,
                    last_runtime_class="PREDECESSOR_BOUND_RUNNING",
                    last_health_state="HEALTHY",
                    rolled_back_at_unix=int(time.time()),
                    t1_mutation=False,
                )
                self.store.write(tx)
                return

            interrupted_phase = tx.get("phase")
            tx.update(status="ROLLING_BACK", phase="ROLLBACK_AUTHORIZED")
            self.store.write(tx)
            if interrupted_phase not in {"QUIESCED", "TARGET_BINDING_PUBLISHED"}:
                adapter.quiesce(self.host)
            self._restore_manager_data(tx)
            self._restore_predecessor_binding(target, tx)
            self._activate_for_transaction(adapter, tx)
            post = self.host.inspect_v2()
            if (
                adapter.current_binding(post) != tx["predecessor_image"]
                or post["image_binding_modes"].get(target.component)
                != self._predecessor_binding_mode(tx)
                or post["runtime"][target.component]["image_id"]
                != tx["predecessor_image_id"]
                or post["runtime"][target.component][
                    "runtime_contract_sha256"
                ]
                != tx["predecessor_runtime_contract_sha256"]
            ):
                raise UpdaterV2Error("rollback_predecessor_runtime_invalid")
            adapter.verify_peer_runtime(post, tx["pre_peer_runtime"])
            self.policy.validate_post(
                target.component,
                tx["pre_a1_policy"],
                self.policy.capture(),
            )
            tx.update(
                status="ROLLED_BACK",
                phase="ROLLED_BACK",
                failure_reason=reason,
                apply_error_code=error_code,
                last_runtime_class="PREDECESSOR_BOUND_RUNNING",
                last_health_state="HEALTHY",
                rolled_back_at_unix=int(time.time()),
                t1_mutation=True,
            )
            self.store.write(tx)
        except Exception as rollback_error:
            runtime_class = "UNRESOLVED"
            health_state = "FAILED"
            try:
                observed = self.host.observe_state_v2()
                runtime_class, health_state = self._classify_transaction_state(
                    tx,
                    observed,
                )
            except Exception:
                pass
            tx.update(
                status="FAILED_EMERGENCY",
                phase="FAILED_EMERGENCY",
                failure_reason=reason,
                apply_error_code=error_code,
                rollback_error=type(rollback_error).__name__,
                rollback_error_code=safe_error_code(rollback_error),
                last_runtime_class=runtime_class,
                last_health_state=health_state,
            )
            self.store.write(tx)
            raise UpdaterV2Error("automatic_rollback_failed") from rollback_error

    def rollback(self, *, confirmation: str) -> dict[str, Any]:
        if os.geteuid() != 0:
            raise UpdaterV2Error("root_required")
        if confirmation != ROLLBACK_CONFIRMATION_V2:
            raise UpdaterV2Error("rollback_confirmation_missing")
        with self.store.lock():
            tx = self.store.read()
            if tx is not None and tx.get("status") == "COMMITTED":
                raise UpdaterV2Error("committed_transaction_rollback_forbidden")
            if tx is None or tx.get("status") not in {
                "APPLYING",
                "ROLLING_BACK",
                "FAILED_EMERGENCY",
            }:
                raise UpdaterV2Error("recoverable_transaction_required")
            if "manager_data" in tx:
                if tx["phase"] == "VERIFYING" and "target_acceptance" in tx["manager_data"]:
                    return self._rollback_manager_target(
                        tx, UpdaterV2Error("manager_target_rollback_requested"), operation="rollback",
                    )
                return self._resume_manager_locked(tx, operation="rollback")
            target_doc = tx.get("target")
            if not isinstance(target_doc, dict):
                raise UpdaterV2Error("rollback_transaction_authority_invalid")
            target = ComponentTarget(
                component=str(target_doc["component"]),
                mutation_profile=str(target_doc["mutation_profile"]),
                target_image_ref=str(target_doc["target_image_ref"]),
                target_platform=str(target_doc["target_platform"]),
                target_archive_sha256=str(target_doc["target_archive_sha256"]),
                artifact_identity=dict(target_doc["artifact_identity"]),
                expected_predecessor_image_ref=str(
                    target_doc["expected_predecessor_image_ref"]
                ),
                rollback_compatible=bool(target_doc["rollback_compatible"]),
                compatibility_evidence=dict(
                    target_doc["compatibility_evidence"]
                ),
                a1_classification_sha256=str(
                    target_doc["a1_classification_sha256"]
                ),
            )
            adapter = adapter_for(target.component)

            observed = self.host.observe_state_v2()
            runtime_class, health_state = self._classify_transaction_state(
                tx,
                observed,
            )
            if runtime_class == "UNRESOLVED":
                raise UpdaterV2Error("rollback_runtime_unresolved")

            if runtime_class == "PREDECESSOR_BOUND_RUNNING":
                if self._manager_restore_owed(tx):
                    raise UpdaterV2Error("manager_restore_owed_while_predecessor_running")
                if health_state != "HEALTHY":
                    self.host.wait_services()
                current = self.host.inspect_v2()
                if (
                    adapter.current_binding(current) != tx["predecessor_image"]
                    or current["image_binding_modes"].get(target.component)
                    != self._predecessor_binding_mode(tx)
                    or current["runtime"][target.component]["image_id"]
                    != tx["predecessor_image_id"]
                    or current["runtime"][target.component][
                        "runtime_contract_sha256"
                    ]
                    != tx["predecessor_runtime_contract_sha256"]
                ):
                    raise UpdaterV2Error(
                        "rollback_predecessor_runtime_invalid"
                    )
                adapter.verify_peer_runtime(current, tx["pre_peer_runtime"])
                self.policy.validate_post(
                    target.component,
                    tx["pre_a1_policy"],
                    self.policy.capture(),
                )
                tx.update(
                    status="ROLLED_BACK",
                    phase="ROLLED_BACK",
                    last_runtime_class="PREDECESSOR_BOUND_RUNNING",
                    last_health_state="HEALTHY",
                    rolled_back_at_unix=int(time.time()),
                    t1_mutation=False,
                )
                self.store.write(tx)
                return {
                    "schema": STATUS_SCHEMA_V2,
                    "status": "PASS",
                    "operation": "rollback",
                    "component": target.component,
                    "transaction_status": "ROLLED_BACK",
                    "runtime": self._public_snapshot(current),
                    "t1_mutation": False,
                }

            if runtime_class not in {
                "TARGET_BOUND_RUNNING",
                "PREDECESSOR_BINDING_TRANSITION_RUNNING",
                "APPLICATION_STOPPED_PREDECESSOR",
                "APPLICATION_STOPPED_PREDECESSOR_TRANSITION",
                "APPLICATION_STOPPED_TARGET",
            }:
                raise UpdaterV2Error("rollback_runtime_class_invalid")

            if self.host.image_id(tx["predecessor_image"]) != tx[
                "predecessor_image_id"
            ]:
                raise UpdaterV2Error("rollback_predecessor_image_missing")

            tx.update(
                status="ROLLING_BACK",
                phase="ROLLBACK_AUTHORIZED",
                last_runtime_class=runtime_class,
                last_health_state=health_state,
            )
            self.store.write(tx)

            try:
                if runtime_class in {
                    "TARGET_BOUND_RUNNING",
                    "PREDECESSOR_BINDING_TRANSITION_RUNNING",
                }:
                    adapter.quiesce(self.host)
                elif runtime_class in {
                    "APPLICATION_STOPPED_TARGET",
                    "APPLICATION_STOPPED_PREDECESSOR",
                    "APPLICATION_STOPPED_PREDECESSOR_TRANSITION",
                }:
                    pass

                self._restore_manager_data(tx)
                self._restore_predecessor_binding(target, tx)

                self._activate_for_transaction(adapter, tx)
                post = self.host.inspect_v2()
                if (
                    adapter.current_binding(post) != tx["predecessor_image"]
                    or post["image_binding_modes"].get(target.component)
                    != self._predecessor_binding_mode(tx)
                    or post["runtime"][target.component]["image_id"]
                    != tx["predecessor_image_id"]
                    or post["runtime"][target.component][
                        "runtime_contract_sha256"
                    ]
                    != tx["predecessor_runtime_contract_sha256"]
                ):
                    raise UpdaterV2Error(
                        "rollback_predecessor_runtime_invalid"
                    )
                adapter.verify_peer_runtime(post, tx["pre_peer_runtime"])
                self.policy.validate_post(
                    target.component,
                    tx["pre_a1_policy"],
                    self.policy.capture(),
                )
                tx.update(
                    status="ROLLED_BACK",
                    phase="ROLLED_BACK",
                    last_runtime_class="PREDECESSOR_BOUND_RUNNING",
                    last_health_state="HEALTHY",
                    rolled_back_at_unix=int(time.time()),
                    t1_mutation=True,
                )
                self.store.write(tx)
                return {
                    "schema": STATUS_SCHEMA_V2,
                    "status": "PASS",
                    "operation": "rollback",
                    "component": target.component,
                    "transaction_status": "ROLLED_BACK",
                    "runtime": self._public_snapshot(post),
                    "t1_mutation": True,
                }
            except Exception as error:
                failed_class = "UNRESOLVED"
                failed_health = "FAILED"
                try:
                    current_observed = self.host.observe_state_v2()
                    failed_class, failed_health = (
                        self._classify_transaction_state(
                            tx,
                            current_observed,
                        )
                    )
                except Exception:
                    pass
                tx.update(
                    status="FAILED_EMERGENCY",
                    phase="FAILED_EMERGENCY",
                    rollback_error=type(error).__name__,
                    rollback_error_code=safe_error_code(error),
                    last_runtime_class=failed_class,
                    last_health_state=failed_health,
                )
                self.store.write(tx)
                raise
            finally:
                self.host.release_component_guard()

    def status(self) -> dict[str, Any]:
        transaction = self.store.read()
        legacy = self.store.read_legacy()
        return {
            "schema": STATUS_SCHEMA_V2,
            "status": "PASS",
            "operation": "status",
            "component": (
                transaction.get("component")
                if isinstance(transaction, dict)
                else None
            ),
            "mutation": False,
            "recovery_required": (
                transaction is not None
                and transaction.get("status") not in {
                    "COMMITTED",
                    "ROLLED_BACK",
                }
            )
            or (
                legacy is not None
                and legacy.get("status") not in {
                    "COMMITTED",
                    "ROLLED_BACK",
                }
            ),
            "transaction": transaction,
            "legacy_manager_transaction": legacy,
        }
