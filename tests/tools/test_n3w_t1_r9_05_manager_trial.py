import json
import sys
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from n3w_t1_core_updater_host import LocalHost
from n3w_t1_core_updater_product_intent import APPROVAL_SCHEMA, ProductIntents
from n3w_t1_core_updater_release_contract import ReleasePin
from n3w_t1_core_updater_v2 import MultiComponentCoreUpdater
from n3w_t1_core_updater_v2_state import V2StateStore

ROOT = Path(__file__).resolve().parents[2]
sys.path.append(str(ROOT / "experiments/n3w_t1_updater"))
import run_spare_r9_05_manager_trial as trial


@pytest.fixture
def inputs(tmp_path, monkeypatch):
    evidence = ROOT / "docs/test-evidence/t1-ota-v1.4-s3/artifacts/r9-03-signing"
    freeze = json.loads((evidence / "manager-candidate-freeze.json").read_bytes())
    prior = json.loads((evidence / "r9-04-spare-preflight-live.json").read_bytes())
    freeze["expires_at_unix"] = 2147483647
    tmp_path.chmod(0o700)
    root = tmp_path / "signed-releases"
    root.mkdir(mode=0o700)
    store = V2StateStore(tmp_path)
    product = ProductIntents(store)
    host = Mock(spec=LocalHost)
    target = trial.target_document(freeze, prior)
    channel = {"origin": freeze["channel_origin"], "policy_minimum_sequence": 6,
               "local_maximum_observed_sequence": 6, "updater_key_sha256": freeze["updater_key_sha256"]}
    monkeypatch.setattr(trial.probe, "local_channel", lambda *a, **kw: (channel, b"fixture"))
    monkeypatch.setattr("n3w_t1_core_updater_release_contract.read_accepted_release",
                        lambda _: prior["accepted_release"])
    monkeypatch.setattr("n3w_t1_core_updater_release_contract.installed_runtime_sha256",
                        lambda *_: freeze["predecessor_runtime_sha256"])
    monkeypatch.setattr(MultiComponentCoreUpdater, "baseline", lambda _: {"fixture": "baseline"})
    return SimpleNamespace(store=store, root=root, product=product, host=host, freeze=freeze, prior=prior,
                           target=target, args=(store, product, host, freeze, prior, target))


def old_approval(data, *, expiry=1):
    old = {"schema": APPROVAL_SCHEMA, "manifest_sha256": "b" * 64, "expires_at_unix": expiry,
           "target": data.target, "baseline": {"old": "baseline"}}
    path = data.root / trial.APPROVAL_FILE
    raw = trial.state_access.canonical(old)
    trial.state_access.atomic_policy(path, raw)
    return path, raw


def test_register_only_exact_manager_approval_backs_up_and_is_idempotent(inputs):
    path, old = old_approval(inputs)
    offer = trial.register_locked(*inputs.args)
    assert sorted(p.name for p in inputs.root.iterdir()) == sorted((trial.APPROVAL_FILE, trial.BACKUP_FILE))
    assert (inputs.root / trial.BACKUP_FILE).read_bytes() == old
    saved, saved_offer = inputs.product._approval("manager")
    assert offer == saved_offer == trial.registered_offer(inputs.store, inputs.freeze, inputs.target)
    assert saved["target"] == inputs.target and saved["manifest_sha256"] == inputs.freeze["manifest_sha256"]
    inode = path.stat().st_ino
    assert trial.register_locked(*inputs.args) == offer
    assert path.stat().st_ino == inode
    assert inputs.product._journal()["offers"] == {}


def test_other_live_approval_blocks_without_writing(inputs):
    path, old = old_approval(inputs, expiry=inputs.freeze["expires_at_unix"])
    with pytest.raises(RuntimeError, match="unexpired_other_manager_approval"):
        trial.register_locked(*inputs.args)
    assert path.read_bytes() == old
    assert not (inputs.root / trial.BACKUP_FILE).exists()


def test_diagnostic_keeps_reading_ha_when_registered_approval_differs(inputs, monkeypatch):
    path, previous = old_approval(inputs)
    manager = inputs.root / "manager"
    manager.mkdir(mode=0o700)
    prepared = manager / "prepared.json"
    trial.state_access.atomic_policy(prepared, trial.state_access.canonical({
        "release": {"index_sequence": 5, "manifest_sha256": "b" * 64},
    }))
    observe = Mock(return_value={"ha_manager_upgrade_entities": []})
    monkeypatch.setattr(trial.diagnose, "observe", observe)
    report = {}
    trial.diagnose_trial(*inputs.args, report)
    assert report["status"] == "R9_05_HA_DISCOVERY_DIAGNOSED"
    assert report["registered_approval"]["differences"] == ["manifest_sha256", "expires_at_unix"]
    assert report["registered_approval"]["observed_manifest_sha256"] == "b" * 64
    assert report["cached_manager_metadata"]["prepared.json"]["index_sequence"] == 5
    observe.assert_called_once_with(inputs.product, inputs.host, inputs.freeze, inputs.prior, None)
    assert path.read_bytes() == previous
    with pytest.raises(RuntimeError, match="registered_manager_approval_differs"):
        trial.registered_offer(inputs.store, inputs.freeze, inputs.target)


def test_missing_approval_is_reported_without_preventing_ha_diagnosis(inputs, monkeypatch):
    observe = Mock(return_value={"ha_manager_upgrade_entities": []})
    monkeypatch.setattr(trial.diagnose, "observe", observe)
    report = {}
    trial.diagnose_trial(*inputs.args, report)
    assert report["status"] == "R9_05_HA_DISCOVERY_DIAGNOSED"
    assert report["registered_approval"] == {"present": False, "read_error": "ha_ota_ipc_release_input_unavailable"}
    assert not list(inputs.root.iterdir())
    observe.assert_called_once_with(inputs.product, inputs.host, inputs.freeze, inputs.prior, None)


def test_readback_failure_restores_original_approval(inputs, monkeypatch):
    path, old = old_approval(inputs)
    monkeypatch.setattr(inputs.product, "_approval", lambda _: ({}, "a" * 64))
    with pytest.raises(RuntimeError, match="manager_approval_readback_differs"):
        trial.register_locked(*inputs.args)
    assert path.read_bytes() == old
    assert (inputs.root / trial.BACKUP_FILE).read_bytes() == old


def test_prepared_ready_rechecks_archive_and_exact_offer(inputs, monkeypatch):
    archive = b"fixture archive"
    inputs.freeze.update(archive_bytes=len(archive), archive_sha256=trial.probe.digest(archive))
    offer_id = trial.register_locked(*inputs.args)
    manager = inputs.root / "manager"
    manager.mkdir(mode=0o700)
    path = manager / "archive.tar"
    trial.state_access.atomic_policy(path, archive)
    freeze = inputs.freeze
    offer = SimpleNamespace(offer_id=offer_id, directory=manager, target=SimpleNamespace(public=lambda: inputs.target),
                            pin=ReleasePin(6, freeze["index_sha256"], freeze["target_release_id"], freeze["manifest_sha256"]))
    monkeypatch.setattr(inputs.product, "panel",
                        lambda: {"offers": {"manager": {"offer_id": offer_id, "next_action": "UPGRADE"}}})
    monkeypatch.setattr(inputs.product, "_offer", lambda _: offer)
    report = {}
    assert trial.inspect_trial(*inputs.args, report) == "R9_05_READY_FOR_ONE_HA_CLICK"
    assert report["offer_id"] == offer_id and report["next_ha_action"] == "UPGRADE"
    assert report["prepared_index_sequence"] == 6
    assert report["prepared_manifest_sha256"] == freeze["manifest_sha256"]
    assert report["prepared_release_id"] == freeze["target_release_id"]
    trial.state_access.atomic_policy(path, b"x" * len(archive))
    with pytest.raises(RuntimeError, match="prepared_archive_differs"):
        trial.inspect_trial(*inputs.args, {})


def test_completed_journal_cannot_rearm_even_when_baseline_is_unchanged(inputs, monkeypatch):
    offer = trial.register_locked(*inputs.args)
    journal = {"active": None, "offers": {f"manager:{offer}": {"state": "ROLLED_BACK"}}}
    monkeypatch.setattr(inputs.product, "_journal", lambda: journal)
    with pytest.raises(RuntimeError, match="one_click_already_requested"):
        trial.register_locked(*inputs.args)


def test_existing_exact_manager_transaction_blocks_rearming_after_approval_changes(inputs, monkeypatch):
    path, previous = old_approval(inputs)
    manager_record = {"status": "ROLLED_BACK", "signed_release": {"release_id": inputs.freeze["target_release_id"]}}
    monkeypatch.setattr(inputs.store, "require_idle", lambda: {"v2": manager_record})
    with pytest.raises(RuntimeError, match="frozen_manager_candidate_already_attempted"):
        trial.register_locked(*inputs.args)
    assert path.read_bytes() == previous
    assert not (inputs.root / trial.BACKUP_FILE).exists()


@pytest.mark.parametrize("state", ["COMMITTED", "ROLLED_BACK"])
def test_terminal_requires_exact_transaction_and_healthy_runtime(inputs, monkeypatch, state):
    from n3w_t1_core_updater_product_intent import OFFER_SCHEMA

    offer_id = trial.register_locked(*inputs.args)
    freeze = inputs.freeze
    manager_dir = inputs.root / "manager"
    manager_dir.mkdir(mode=0o700)
    frontend_raw = trial.state_access.canonical({
        "schema": OFFER_SCHEMA,
        "offer_id": offer_id,
        "approval_sha256": offer_id,
        "expires_at_unix": freeze["expires_at_unix"],
        "release_id": freeze["target_release_id"],
        "target": inputs.target,
        "baseline": {"fixture": "baseline"},
    })
    trial.state_access.atomic_policy(manager_dir / "frontend.json", frontend_raw)
    frontend_digest = trial.probe.digest(frontend_raw)
    assert frontend_digest != offer_id
    terminal = {"action": "UPGRADE", "state": state, "digest": frontend_digest, "transaction": "a" * 64}
    journal = {"offers": {f"manager:{offer_id}": terminal}}
    record = {"status": state, "authorization_consumed": True, "started_at_unix": 100,
              "signed_release": {"release_id": freeze["target_release_id"], "index_sequence": 6,
                                 "index_sha256": freeze["index_sha256"], "manifest_sha256": freeze["manifest_sha256"]}}
    snapshot = {"runtime": inputs.prior["running"], "mqtt_authenticated": {"manager": True, "homeassistant": True},
                "homeassistant_http_status": 401}
    inputs.host.inspect_v2.return_value = snapshot
    monkeypatch.setattr(inputs.product, "_journal", lambda: journal)
    monkeypatch.setattr(inputs.product, "_product_record", lambda *_: record)
    monkeypatch.setattr("n3w_t1_core_updater_release_contract.release_runtime_sha256",
                        lambda *_: freeze["predecessor_runtime_sha256"])
    stack_version = "0.0.6"
    if state == "COMMITTED":
        stack_version = freeze["target_stack_version"]
        accepted = {"release_id": freeze["target_release_id"], "stack_version": stack_version}
        monkeypatch.setattr("n3w_t1_core_updater_release_contract.read_accepted_release", lambda _: accepted)
        monkeypatch.setattr("n3w_t1_core_updater_release_contract.committed_component_release",
                            lambda *args, **kwargs: accepted)
    report = {}
    assert trial.inspect_trial(*inputs.args, report) == f"R9_05_{state}_HEALTHY"
    assert report["stack_version"] == stack_version
    assert report["frontend_offer_digest"] == frontend_digest
    record["signed_release"]["index_sequence"] = 5
    with pytest.raises(RuntimeError, match="exact_manager_transaction_unavailable"):
        trial.inspect_trial(*inputs.args, {})
    terminal["digest"] = offer_id
    with pytest.raises(RuntimeError, match="unexpected_manager_intent"):
        trial.inspect_trial(*inputs.args, {})


def test_r9_05_runner_requires_repaired_fixed_launcher_digest():
    assert trial.baseline.BOOTSTRAP_SHA == "5d021fdcde835d8e24cff667c3cf9a25245f81c3c60d62f4f87c36430f4fdf47"
    assert trial.baseline.PREVIOUS_BOOTSTRAP_SHA == "5be405c104cd1c72aaf21ab788666ceec77b10eca15fbe29d8776bb2e8b09e26"
    assert trial.baseline.BOOTSTRAP_SHA != trial.baseline.PREVIOUS_BOOTSTRAP_SHA

