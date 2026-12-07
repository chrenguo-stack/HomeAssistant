"""Register and observe the approved sequence-6 Manager trial on the spare T1."""

from __future__ import annotations

import hashlib
import json
import os
import subprocess
import sys
import tempfile
import time
from datetime import UTC, datetime

import apply_r9_03_spare_business_trust as state_access
import diagnose_r9_05_manager_ha_offer as diagnose
import inspect_r9_04_spare_preflight as preflight
import inspect_spare_baseline as baseline
import inspect_spare_signing_inputs as probe

APPROVAL_ID = "R9-05-SPARE-MANAGER-SEQ6-NORMAL-ONE-CLICK"
APPROVAL_FILE = "manager-product-approval.json"
BACKUP_FILE = "manager-product-approval.r9-05-seq6.before.json"
WAIT_SECONDS = 15 * 60


def target_document(freeze, prior):
    from n3w_t1_core_updater_v2_common import (
        A1_CLASSIFICATION_SHA256,
        MUTATION_PROFILE_IMAGE_ONLY,
        TARGET_SCHEMA_V2,
        ComponentTarget,
    )

    previous = prior["accepted_release"]
    return ComponentTarget.from_document({
        "schema": TARGET_SCHEMA_V2, "component": "manager", "mutation_profile": MUTATION_PROFILE_IMAGE_ONLY,
        "target_image_ref": freeze["manager_image"], "target_platform": "linux/arm64",
        "target_archive_sha256": freeze["archive_sha256"],
        "artifact_identity": {"artifact_id": freeze["artifact_id"],
                              "artifact_digest_sha256": freeze["artifact_zip_sha256"],
                              "artifact_name": "n3w-r9-03-manager-maintenance-arm64"},
        "expected_predecessor_image_ref": previous["components"]["manager"]["image"],
        "rollback_compatible": True, "a1_classification_sha256": A1_CLASSIFICATION_SHA256,
        "compatibility_evidence": {"schema": "gh.n3w-t1-core-updater-compatibility/1",
                                   "mutation_profile": MUTATION_PROFILE_IMAGE_ONLY,
                                   "peer_contracts_compatible": True, "persistent_schema_compatible": True,
                                   "predecessor_source_head": previous["product_source_head"],
                                   "target_source_head": freeze["source_head"],
                                   "review_evidence_sha256": freeze["compatibility_sha256"]},
    }).public()


def register_locked(store, product, host, freeze, prior, target):
    from n3w_t1_core_updater_ha_ipc import read_local_release_input
    from n3w_t1_core_updater_product_intent import APPROVAL_SCHEMA, _sync_directory
    from n3w_t1_core_updater_release_contract import (
        installed_runtime_sha256,
        read_accepted_release,
        require_unexpired,
        signed_object,
    )
    from n3w_t1_core_updater_v2 import MultiComponentCoreUpdater

    root = store.root / "signed-releases"
    records = store.require_idle()
    baseline.require(not product.pending(), "ota_transaction_active")
    manager_record = records["v2"] or {}
    manager_pin = manager_record.get("signed_release") or {}
    baseline.require(manager_pin.get("release_id") != freeze["target_release_id"]
                     and manager_pin.get("manifest_sha256") != freeze["manifest_sha256"],
                     "frozen_manager_candidate_already_attempted")
    channel, _ = probe.local_channel(root, records, business_key_sha256=freeze["business_key_sha256"])
    sequence = freeze["index_sequence"]
    accepted = read_accepted_release(root)
    baseline.require(accepted == prior["accepted_release"]
                     and channel["origin"] == freeze["channel_origin"]
                     and channel["policy_minimum_sequence"] == sequence
                     and channel["local_maximum_observed_sequence"] == sequence
                     and channel["updater_key_sha256"] == freeze["updater_key_sha256"], "spare_predecessor_or_channel_changed")
    baseline.require(installed_runtime_sha256(root, host.inspect_v2()) == freeze["predecessor_runtime_sha256"],
                     "spare_runtime_changed")
    host.require_manager_recovery_guard()
    host.assert_component_upgradeable("manager")
    doc = {"schema": APPROVAL_SCHEMA, "manifest_sha256": freeze["manifest_sha256"],
           "expires_at_unix": freeze["expires_at_unix"], "target": target,
           "baseline": MultiComponentCoreUpdater(host, store).baseline()}
    raw = state_access.canonical(doc)
    offer_id = probe.digest(raw)
    baseline.require(f"manager:{offer_id}" not in product._journal()["offers"], "one_click_already_requested")
    path, backup = root / APPROVAL_FILE, root / BACKUP_FILE

    def read(path):
        return read_local_release_input(path, limit=16384, private=True)

    require_unexpired(doc["expires_at_unix"])
    previous = read(path) if os.path.lexists(path) else None
    if previous == raw:
        return offer_id
    if previous is not None:
        prior_approval = signed_object(previous, APPROVAL_SCHEMA,
                                       {"manifest_sha256", "expires_at_unix", "target", "baseline"})
        expiry = prior_approval["expires_at_unix"]
        baseline.require(type(expiry) is int and expiry <= time.time(), "unexpired_other_manager_approval")
        if os.path.lexists(backup):
            baseline.require(read(backup) == previous, "previous_manager_approval_backup_differs")
        else:
            state_access.atomic_policy(backup, previous)
    require_unexpired(doc["expires_at_unix"])
    try:
        state_access.atomic_policy(path, raw)
        baseline.require(product._approval("manager") == (doc, offer_id), "manager_approval_readback_differs")
    except (OSError, RuntimeError, ValueError):
        if os.path.lexists(path) and read(path) == raw:
            if previous is None:
                path.unlink()
                _sync_directory(root)
            else:
                state_access.atomic_policy(path, previous)
        raise
    return offer_id


def approval_differences(approval, freeze, target):
    from n3w_t1_core_updater_product_intent import APPROVAL_SCHEMA

    expected = {"schema": APPROVAL_SCHEMA, "manifest_sha256": freeze["manifest_sha256"],
                "expires_at_unix": freeze["expires_at_unix"], "target": target}
    return [name for name, value in expected.items() if approval.get(name) != value]


def registered_offer(store, freeze, target):
    from n3w_t1_core_updater_product_intent import _read

    approval, offer_id = _read(store.root / "signed-releases" / APPROVAL_FILE, 16384)
    baseline.require(not approval_differences(approval, freeze, target), "registered_manager_approval_differs")
    return offer_id


def diagnose_trial(store, product, host, freeze, prior, target, report):
    from n3w_t1_core_updater_product_intent import _read

    root = store.root / "signed-releases"
    path = root / APPROVAL_FILE
    try:
        approval, offer_id = _read(path, 16384)
    except (OSError, RuntimeError, ValueError) as error:
        offer_id = None
        differences = ["unreadable"]
        report["registered_approval"] = {"present": os.path.lexists(path), "read_error": probe.reason(error)}
    else:
        differences = approval_differences(approval, freeze, target)
        report["registered_approval"] = diagnose.approval_summary(approval, offer_id, differences, freeze, target)
    report["cached_manager_metadata"] = diagnose.cached_manager_metadata(root / "manager")
    report.update(diagnose.observe(product, host, freeze, prior, offer_id if not differences else None))
    report["status"] = "R9_05_HA_DISCOVERY_DIAGNOSED"


def inspect_trial(store, product, host, freeze, prior, target, report):
    from n3w_t1_core_updater_release_contract import (
        _open_local_file,
        committed_component_release,
        read_accepted_release,
        release_runtime_sha256,
        require_unexpired,
    )

    offer_id = registered_offer(store, freeze, target)
    report["offer_id"] = offer_id
    journal = product._journal()
    entry = journal["offers"].get(f"manager:{offer_id}")
    if entry is None:
        require_unexpired(freeze["expires_at_unix"])
        panel = product.panel()["offers"].get("manager")
        if not panel or panel["offer_id"] != offer_id or panel["next_action"] != "UPGRADE":
            return "R9_05_PREPARING"
        candidate = product._offer("manager")
        baseline.require(candidate.offer_id == offer_id and candidate.target.public() == target
                         and candidate.pin.release_id == freeze["target_release_id"]
                         and candidate.pin.index_sha256 == freeze["index_sha256"]
                         and candidate.pin.manifest_sha256 == freeze["manifest_sha256"]
                         and candidate.pin.index_sequence == freeze["index_sequence"], "prepared_candidate_differs")
        with _open_local_file(candidate.directory / "archive.tar", protected=True) as archive:
            baseline.require(os.fstat(archive.fileno()).st_size == freeze["archive_bytes"]
                             and hashlib.file_digest(archive, "sha256").hexdigest() == freeze["archive_sha256"],
                             "prepared_archive_differs")
        baseline.require(journal == product._journal() and candidate == product._offer("manager"),
                         "offer_changed_during_readback")
        report.update(candidate_image=freeze["manager_image"], archive_sha256=freeze["archive_sha256"],
                      prepared_index_sequence=candidate.pin.index_sequence,
                      prepared_manifest_sha256=candidate.pin.manifest_sha256,
                      prepared_release_id=candidate.pin.release_id,
                      next_ha_action="UPGRADE")
        return "R9_05_READY_FOR_ONE_HA_CLICK"

    from n3w_t1_core_updater_product_intent import OFFER_SCHEMA, _read

    root = store.root / "signed-releases"
    frontend_doc, frontend_digest = _read(root / "manager" / "frontend.json", 16384)
    baseline.require(
        entry["action"] == "UPGRADE"
        and frontend_doc.get("schema") == OFFER_SCHEMA
        and frontend_doc.get("offer_id") == offer_id
        and frontend_doc.get("approval_sha256") == offer_id
        and frontend_doc.get("release_id") == freeze["target_release_id"]
        and frontend_doc.get("target") == target
        and entry["digest"] == frontend_digest,
        "unexpected_manager_intent",
    )
    state = entry["state"]
    report.update(intent_state=state, frontend_offer_digest=frontend_digest, transaction_id_sha256=entry["transaction"])
    if state not in {"COMMITTED", "ROLLED_BACK"}:
        return "R9_05_" + state

    record = product._product_record("manager", entry)
    pin = record["signed_release"] if record else {}
    baseline.require(record and record["status"] == state and record["authorization_consumed"]
                     and pin["release_id"] == freeze["target_release_id"] and pin["index_sequence"] == freeze["index_sequence"]
                     and pin["index_sha256"] == freeze["index_sha256"]
                     and pin["manifest_sha256"] == freeze["manifest_sha256"], "exact_manager_transaction_unavailable")
    accepted = read_accepted_release(root)
    snapshot = host.inspect_v2()
    runtime = snapshot["runtime"]
    baseline.require(all(runtime[name]["image_id"] == prior["running"][name]["image_id"]
                         for name in ("broker", "homeassistant")), "peer_running_image_changed")
    runtime_sha = release_runtime_sha256(accepted, snapshot)
    if state == "COMMITTED":
        baseline.require(accepted["release_id"] == freeze["target_release_id"]
                         and accepted["stack_version"] == freeze["target_stack_version"]
                         and committed_component_release(root / "manager", record, snapshot,
                                                         predecessor_release_id=freeze["predecessor_release_id"]) == accepted,
                         "manager_commit_binding_differs")
    else:
        baseline.require(accepted == prior["accepted_release"]
                         and runtime_sha == freeze["predecessor_runtime_sha256"], "manager_rollback_binding_differs")
    baseline.require(journal == product._journal() and record == product._product_record("manager", entry),
                     "manager_terminal_changed_during_readback")
    report.update(accepted_release_id=accepted["release_id"], stack_version=accepted["stack_version"],
                  running_images={name: item["image_ref"] for name, item in runtime.items()},
                  running_image_ids={name: item["image_id"] for name, item in runtime.items()},
                  mqtt_authenticated=snapshot["mqtt_authenticated"],
                  homeassistant_http_status=snapshot["homeassistant_http_status"], runtime_binding_sha256=runtime_sha,
                  host_transaction_started_at_unix=record["started_at_unix"])
    return "R9_05_" + state + "_HEALTHY"


def main(freeze, proof, prior, mode, approval):
    report = {"stage": "R9-05", "mode": mode, "approval_id": APPROVAL_ID,
              "observed_at_utc": datetime.now(UTC).isoformat()}
    try:
        baseline.require(mode in {"prepare", "status", "diagnose"} and approval == APPROVAL_ID, "trial_scope_invalid")
        slot = probe.device_identity(report)
        baseline.require(freeze["scope"] == proof["scope"] == "SPARE_T1_MANAGER_S1_CHANNEL_ONLY"
                         and freeze["component"] == "manager" and freeze["index_sequence"] == 6
                         and prior["status"] == "R9_04_SPARE_PREFLIGHT_PASSED"
                         and prior["runtime_binding_sha256"] == freeze["predecessor_runtime_sha256"]
                         and report["slot_sha256"] == freeze["updater_pyz_sha256"], "trial_inputs_differ")
        for name in ("DOCKER_CONTEXT", "DOCKER_TLS", "DOCKER_TLS_VERIFY"):
            os.environ.pop(name, None)
        os.environ.update(DOCKER_HOST="unix:///var/run/docker.sock", PATH="/usr/sbin:/usr/bin:/sbin:/bin")
        sys.path.insert(0, str(slot))
        tempfile.tempdir = "/dev/shm"
        from n3w_t1_core_updater_host import LocalHost
        from n3w_t1_core_updater_product_intent import ProductIntents
        from n3w_t1_core_updater_v2_state import V2StateStore

        store, host = V2StateStore(baseline.STATE), LocalHost()
        product = ProductIntents(store)
        target = target_document(freeze, prior)
        if mode == "diagnose":
            diagnose_trial(store, product, host, freeze, prior, target, report)
        elif mode == "prepare":
            for unit in ("n3w-t1-ha-ota-ipc.socket", "n3w-t1-ha-recovery-retry.timer"):
                baseline.require(baseline.run("/usr/bin/systemctl", "is-active", "--quiet", unit).returncode == 0,
                                 "required_product_unit_inactive")
            observation = {key: report[key] for key in ("boot_id_sha256", "fixed_entry_sha256",
                                                        "slot_sha256", "installed_version")}
            preflight.read_preflight(freeze, proof, observation, slot)
            with state_access.product_worker_lock(store.root), store.lock():
                offer_id = register_locked(store, product, host, freeze, prior, target)
            print(f"R9-05 Manager approval verified ({offer_id[:12]}). Waiting for the OTA timer.", file=sys.stderr, flush=True)
        if mode != "diagnose":
            deadline = time.monotonic() + WAIT_SECONDS
            while True:
                report["status"] = inspect_trial(store, product, host, freeze, prior, target, report)
                if mode == "status" or report["status"] != "R9_05_PREPARING" or time.monotonic() >= deadline:
                    break
                time.sleep(10)
    except (KeyError, OSError, RuntimeError, TypeError, ValueError, subprocess.SubprocessError) as error:
        report.update(status="STOP", reason=probe.reason(error))
    report["completed_at_utc"] = datetime.now(UTC).isoformat()
    print(json.dumps(report, sort_keys=True))
    return 2 if report["status"] == "STOP" else 0
