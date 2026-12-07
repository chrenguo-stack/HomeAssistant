"""Sample, prepare, and verify the sequence-7 Manager KF-175 live trial on the spare T1."""

from __future__ import annotations

import hashlib
import json
import os
import subprocess
import sys
import time
from datetime import UTC, datetime

import apply_r9_03_spare_business_trust as state_access
import inspect_spare_baseline as baseline
import inspect_spare_signing_inputs as probe

APPROVAL_ID = "R10-03-KF175-SPARE-MANAGER-SEQ7-ONE-CLICK"
APPROVAL_FILE = "manager-product-approval.json"
BACKUP_FILE = "manager-product-approval.r10-03-seq7.before.json"
BUSINESS_KEY_SHA256 = "4cfe5eebd13a8c16e51d5bba8611e1b794ecbd8383408cd047631b444b9d417d"
TARGET_MANAGER = "local/greenhouse-manager:fresh-2574a3671741"
PREDECESSOR_MANAGER = "local/greenhouse-manager:fresh-dc1b3bde17ff"
WAIT_SECONDS = 15 * 60


def sample_spare(report: dict, slot: baseline.Path) -> str:
    from n3w_t1_core_updater_bootstrap import require_updater_idle
    from n3w_t1_core_updater_common import COMPOSE
    from n3w_t1_core_updater_host import LocalHost
    from n3w_t1_core_updater_product_intent import ProductIntents
    from n3w_t1_core_updater_release_contract import (
        read_accepted_release,
        release_runtime_sha256,
        require_private_release_directory,
    )
    from n3w_t1_core_updater_v2_state import V2StateStore

    root = baseline.STATE / "signed-releases"
    require_private_release_directory(baseline.STATE)
    require_private_release_directory(root)
    store = V2StateStore(baseline.STATE)
    intents = ProductIntents(store)
    host = LocalHost()

    def snapshot():
        require_updater_idle(baseline.STATE)
        records, active = store.read_transaction_snapshot()
        pending = intents.pending()
        baseline.require(active is None and not pending, "ota_transaction_active")
        accepted = read_accepted_release(root)
        observed = host._observe_runtime_bindings_v2()
        channel, _ = probe.local_channel(root, records, business_key_sha256=BUSINESS_KEY_SHA256)
        running = {
            component: {name: runtime[name] for name in ("image_ref", "image_id", "platform")}
            for component, runtime in observed["runtime"].items()
        }
        baseline.require(running["manager"]["image_ref"] == PREDECESSOR_MANAGER, "manager_not_at_0_0_7_predecessor")
        baseline.require(running["manager"]["image_ref"] != TARGET_MANAGER, "manager_already_at_target")
        return {
            "accepted_release": accepted,
            "running": running,
            "compose_path": str(COMPOSE),
            "image_binding_modes": observed["image_binding_modes"],
            "runtime_binding_sha256": release_runtime_sha256(accepted, observed),
            "channel": channel,
        }, records

    observed, records = snapshot()
    baseline.require((observed, records) == snapshot(), "signing_input_snapshot_changed")
    baseline.require(
        probe.digest(probe.BOOT_ID.read_bytes().strip()) == report["boot_id_sha256"]
        and baseline.checksum(slot) == report["slot_sha256"]
        and baseline.checksum(baseline.ENTRY) == report["fixed_entry_sha256"],
        "device_or_updater_changed",
    )
    report.update(observed)
    return "BASELINE_OBSERVED"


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
    baseline.require(
        manager_pin.get("release_id") != freeze["target_release_id"]
        and manager_pin.get("manifest_sha256") != freeze["manifest_sha256"],
        "frozen_manager_candidate_already_attempted",
    )
    channel, _ = probe.local_channel(root, records, business_key_sha256=freeze["business_key_sha256"])
    sequence = freeze["index_sequence"]
    accepted = read_accepted_release(root)
    baseline.require(
        accepted == prior["accepted_release"]
        and channel["origin"] == freeze["channel_origin"]
        and channel["policy_minimum_sequence"] <= sequence
        and channel["local_maximum_observed_sequence"] <= sequence
        and channel["updater_key_sha256"] == freeze["updater_key_sha256"],
        "spare_predecessor_or_channel_changed",
    )
    baseline.require(
        installed_runtime_sha256(root, host.inspect_v2()) == freeze["predecessor_runtime_sha256"],
        "spare_runtime_changed",
    )
    host.require_manager_recovery_guard()
    host.assert_component_upgradeable("manager")
    doc = {
        "schema": APPROVAL_SCHEMA,
        "manifest_sha256": freeze["manifest_sha256"],
        "expires_at_unix": freeze["expires_at_unix"],
        "target": target,
        "baseline": MultiComponentCoreUpdater(host, store).baseline(),
    }
    raw = state_access.canonical(doc)
    offer_id = probe.digest(raw)
    journal_offers = product._journal()["offers"]
    baseline.require(f"manager:{offer_id}" not in journal_offers, "one_click_already_requested")
    path, backup = root / APPROVAL_FILE, root / BACKUP_FILE

    def read(file_path):
        return read_local_release_input(file_path, limit=16384, private=True)

    require_unexpired(doc["expires_at_unix"])
    previous = read(path) if os.path.lexists(path) else None
    if previous == raw:
        return offer_id
    if previous is not None:
        prior_approval = signed_object(
            previous, APPROVAL_SCHEMA, {"manifest_sha256", "expires_at_unix", "target", "baseline"},
        )
        prev_offer_id = probe.digest(previous)
        prev_entry = journal_offers.get(f"manager:{prev_offer_id}") or {}
        prev_committed = prev_entry.get("state") == "COMMITTED"
        expiry = prior_approval["expires_at_unix"]
        baseline.require(
            prev_committed or (type(expiry) is int and expiry <= time.time()),
            "unexpired_other_manager_approval",
        )
        if os.path.lexists(backup):
            baseline.require(read(backup) == previous, "previous_manager_approval_backup_differs")
        else:
            state_access.atomic_policy(backup, previous)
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

    expected = {
        "schema": APPROVAL_SCHEMA,
        "manifest_sha256": freeze["manifest_sha256"],
        "expires_at_unix": freeze["expires_at_unix"],
        "target": target,
    }
    return [name for name, value in expected.items() if approval.get(name) != value]


def registered_offer(store, freeze, target):
    from n3w_t1_core_updater_product_intent import _read

    approval, offer_id = _read(store.root / "signed-releases" / APPROVAL_FILE, 16384)
    baseline.require(not approval_differences(approval, freeze, target), "registered_manager_approval_differs")
    return offer_id


def inspect_trial(store, product, host, freeze, prior, target, report):
    from n3w_t1_core_updater_product_intent import OFFER_SCHEMA, _read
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
            return "R10_03_KF175_PREPARING"
        candidate = product._offer("manager")
        baseline.require(
            candidate.offer_id == offer_id
            and candidate.target.public() == target
            and candidate.pin.release_id == freeze["target_release_id"]
            and candidate.pin.index_sha256 == freeze["index_sha256"]
            and candidate.pin.manifest_sha256 == freeze["manifest_sha256"]
            and candidate.pin.index_sequence == freeze["index_sequence"],
            "prepared_candidate_differs",
        )
        with _open_local_file(candidate.directory / "archive.tar", protected=True) as archive:
            baseline.require(
                os.fstat(archive.fileno()).st_size == freeze["archive_bytes"]
                and hashlib.file_digest(archive, "sha256").hexdigest() == freeze["archive_sha256"],
                "prepared_archive_differs",
            )
        baseline.require(
            journal == product._journal() and candidate == product._offer("manager"),
            "offer_changed_during_readback",
        )
        report.update(
            candidate_image=freeze["manager_image"],
            archive_sha256=freeze["archive_sha256"],
            prepared_index_sequence=candidate.pin.index_sequence,
            prepared_manifest_sha256=candidate.pin.manifest_sha256,
            prepared_release_id=candidate.pin.release_id,
            next_ha_action="UPGRADE",
        )
        return "R10_03_KF175_READY_FOR_ONE_HA_CLICK"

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
        return "R10_03_KF175_" + state

    record = product._product_record("manager", entry)
    pin = record["signed_release"] if record else {}
    baseline.require(
        record
        and record["status"] == state
        and record["authorization_consumed"]
        and pin["release_id"] == freeze["target_release_id"]
        and pin["index_sequence"] == freeze["index_sequence"]
        and pin["index_sha256"] == freeze["index_sha256"]
        and pin["manifest_sha256"] == freeze["manifest_sha256"],
        "exact_manager_transaction_unavailable",
    )
    accepted = read_accepted_release(root)
    snapshot = host.inspect_v2()
    runtime = snapshot["runtime"]
    baseline.require(
        all(runtime[name]["image_id"] == prior["running"][name]["image_id"] for name in ("broker", "homeassistant")),
        "peer_running_image_changed",
    )
    runtime_sha = release_runtime_sha256(accepted, snapshot)
    if state == "COMMITTED":
        baseline.require(
            accepted["release_id"] == freeze["target_release_id"]
            and accepted["stack_version"] == freeze["target_stack_version"]
            and committed_component_release(
                root / "manager",
                record,
                snapshot,
                predecessor_release_id=freeze["predecessor_release_id"],
            )
            == accepted,
            "manager_commit_binding_differs",
        )
    else:
        baseline.require(
            accepted == prior["accepted_release"] and runtime_sha == freeze["predecessor_runtime_sha256"],
            "manager_rollback_binding_differs",
        )
    baseline.require(
        journal == product._journal() and record == product._product_record("manager", entry),
        "manager_terminal_changed_during_readback",
    )
    report.update(
        accepted_release_id=accepted["release_id"],
        stack_version=accepted["stack_version"],
        running_images={name: item["image_ref"] for name, item in runtime.items()},
        running_image_ids={name: item["image_id"] for name, item in runtime.items()},
        mqtt_authenticated=snapshot["mqtt_authenticated"],
        homeassistant_http_status=snapshot["homeassistant_http_status"],
        runtime_binding_sha256=runtime_sha,
        host_transaction_started_at_unix=record["started_at_unix"],
    )
    return "R10_03_KF175_" + state + "_HEALTHY"


def main(bundle, mode, approval):
    report = {
        "stage": "R10-03-KF175",
        "mode": mode,
        "approval_id": APPROVAL_ID,
        "observed_at_utc": datetime.now(UTC).isoformat(),
    }
    try:
        baseline.require(mode in {"sample", "prepare", "status"} and approval == APPROVAL_ID, "trial_scope_invalid")
        slot = probe.device_identity(report)
        for name in ("DOCKER_CONTEXT", "DOCKER_TLS", "DOCKER_TLS_VERIFY"):
            os.environ.pop(name, None)
        os.environ.update(DOCKER_HOST="unix:///var/run/docker.sock", PATH="/usr/sbin:/usr/bin:/sbin:/bin")
        sys.path.insert(0, str(slot))
        try:
            if mode == "sample":
                report["status"] = sample_spare(report, slot)
            else:
                baseline.require(
                    isinstance(bundle, dict)
                    and bundle.get("schema") == "gh.n3w-t1-r10-03-kf175-trial-bundle/1",
                    "trial_bundle_invalid",
                )
                freeze, target, prior = bundle["freeze"], bundle["target"], bundle["prior"]
                baseline.require(
                    freeze["scope"] == "SPARE_T1_R10_03_KF175_MANAGER_S1_CHANNEL_ONLY"
                    and freeze["component"] == "manager"
                    and freeze["index_sequence"] == 7
                    and report["slot_sha256"] == freeze["updater_pyz_sha256"],
                    "trial_inputs_differ",
                )
                import tempfile

                from n3w_t1_core_updater_host import LocalHost
                from n3w_t1_core_updater_product_intent import ProductIntents
                from n3w_t1_core_updater_v2_state import V2StateStore

                tempfile.tempdir = "/dev/shm"
                store = V2StateStore(baseline.STATE)
                product = ProductIntents(store)
                host = LocalHost()
                if mode == "prepare":
                    for unit in ("n3w-t1-ha-ota-ipc.socket", "n3w-t1-ha-recovery-retry.timer"):
                        baseline.require(
                            baseline.run("/usr/bin/systemctl", "is-active", "--quiet", unit).returncode == 0,
                            "required_product_unit_inactive",
                        )
                    with state_access.product_worker_lock(store.root), store.lock():
                        offer_id = register_locked(store, product, host, freeze, prior, target)
                    print(
                        f"R10-03 KF-175 Manager approval verified ({offer_id[:12]}). Waiting for the OTA timer.",
                        file=sys.stderr,
                        flush=True,
                    )
                    deadline = time.monotonic() + WAIT_SECONDS
                    while True:
                        status = inspect_trial(store, product, host, freeze, prior, target, report)
                        if status != "R10_03_KF175_PREPARING":
                            report["status"] = status
                            break
                        baseline.require(time.monotonic() < deadline, "manager_offer_prepare_timeout")
                        time.sleep(5)
                else:
                    report["status"] = inspect_trial(store, product, host, freeze, prior, target, report)
        finally:
            if str(slot) in sys.path:
                sys.path.remove(str(slot))
    except (KeyError, OSError, RuntimeError, TypeError, ValueError, subprocess.SubprocessError) as error:
        report.update(status="STOP", reason=probe.reason(error))
    report["completed_at_utc"] = datetime.now(UTC).isoformat()
    print(json.dumps(report, sort_keys=True))
    return 0 if report.get("status") in {
        "BASELINE_OBSERVED",
        "R10_03_KF175_READY_FOR_ONE_HA_CLICK",
        "R10_03_KF175_COMMITTED_HEALTHY",
        "R10_03_KF175_ROLLED_BACK_HEALTHY",
    } else 2
