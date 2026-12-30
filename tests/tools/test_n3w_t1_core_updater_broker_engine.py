from __future__ import annotations

import copy
import json
import os
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

import n3w_t1_core_updater_slot_entry as slot_entry
import n3w_t1_core_updater as updater_cli
import n3w_t1_core_updater_ha_recovery_startup as recovery_startup
import n3w_t1_core_updater_v2 as manager_updater
import test_n3w_t1_core_updater_a2 as manager_fixture
from n3w_t1_core_updater_broker import BrokerOtaEngine
from n3w_t1_core_updater_broker_acceptance import MqttCredentials
from n3w_t1_core_updater_broker_backup import DYNSEC_FILENAME, parse_dynsec_summary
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
    PREPARE_REJECTED,
    BrokerStateStore,
)
from n3w_t1_core_updater_common import UpdaterError
from n3w_t1_core_updater_ha_acceptance import NATURAL_MONITORING_METHOD, SELF_TEST_MONITORING_METHOD
from n3w_t1_core_updater_host import EXPECTED_LISTENERS
from n3w_t1_core_updater_v2_common import (
    A1_CLASSIFICATION_SHA256,
    APPLY_CONFIRMATION_V2,
    TARGET_SCHEMA_V2,
    ComponentTarget,
    UpgradeBaseline,
    UpdaterV2Error,
    sha256_file,
)
from n3w_t1_core_updater_v2_state import V2StateStore


@pytest.fixture(autouse=True)
def simulated_release_admission(monkeypatch):
    """Existing engine/recovery scenarios exercise synthetic, unsigned archives."""
    monkeypatch.setattr(BrokerOtaEngine, "_verify_signed_prepare", lambda *args, **kwargs: {})
    monkeypatch.setattr(BrokerOtaEngine, "_recheck_install_admission", lambda *args, **kwargs: None)


PRED_IMAGE = "local/n3w-mosquitto:2.1.2-3184566d"
PRED_ID = "sha256:" + "a" * 64
TARGET_IMAGE = "local/n3w-mosquitto:2.1.4-abcdef01"
TARGET_ID = "sha256:" + "b" * 64
MGR_IMAGE = "local/greenhouse-manager:fresh-5b32e1ae8210"
HA_IMAGE = "local/n3w-homeassistant:2026.10.4-5881590f"
CONTRACT_SHA = {
    "manager": "1" * 64,
    "homeassistant": "2" * 64,
    "broker": "3" * 64,
}


class _FakePolicy:
    def capture(self) -> dict[str, Any]:
        return {"hard": "ok"}

    def hard_authority(self, snapshot: dict[str, Any]) -> dict[str, Any]:
        return {"hard": "ok"}

    def validate_baseline(self, component: str, snapshot: dict[str, Any], expected: dict[str, Any]) -> None:
        assert snapshot == expected

    def validate_pre(self, component: str, snapshot: dict[str, Any]) -> None:
        return None

    def validate_post(self, component: str, before: dict[str, Any], after: dict[str, Any]) -> None:
        return None


class _FakeBrokerHost:
    def __init__(self, data_dir: Path, *, root_free_bytes: int = 4_000_000_000) -> None:
        self.data_dir = data_dir
        self.root_free_bytes = root_free_bytes
        self.binding = PRED_IMAGE
        self.images: dict[str, str] = {PRED_IMAGE: PRED_ID}
        self.running = True
        self.broker_running = True
        self.boot = "1" * 64
        self.volumes = ("vol_a", "vol_b")
        self.quiesce_calls = 0
        self.activate_calls = 0
        self.guard_released = 0
        self.mutate_on_target_start = False
        self.manager_runtime = lambda: (MGR_IMAGE, "sha256:" + "8" * 64)

    def _compose(self) -> dict[str, Any]:
        return {
            "services": {
                "manager": {"image": self.manager_runtime()[0], "network_mode": "host", "pull_policy": "never"},
                "homeassistant": {"image": HA_IMAGE, "network_mode": "host", "pull_policy": "never"},
                "broker": {"image": self.binding, "pull_policy": "never"},
            }
        }

    def render_compose(self) -> dict[str, Any]:
        return copy.deepcopy(self._compose())

    def inspect_v2(self) -> dict[str, Any]:
        assert self.running and self.broker_running
        return self.observe_v2()

    def observe_v2(self) -> dict[str, Any]:
        broker_id = self.images[self.binding]
        manager_ref, manager_id = self.manager_runtime()
        return {
            "image_bindings": {
                "manager": manager_ref,
                "homeassistant": HA_IMAGE,
                "broker": self.binding,
            },
            "image_binding_modes": {
                "manager": "dynamic",
                "homeassistant": "dynamic",
                "broker": "dynamic",
            },
            "compose_render": self.render_compose(),
            "compose_env_sha256": "e" * 64,
            "compose_render_sha256": "f" * 64,
            "services_unit": {"execstart_sha256": "4" * 64, "execstop_sha256": "5" * 64},
            "listeners": dict(EXPECTED_LISTENERS),
            "mqtt_authenticated": {"manager": True, "homeassistant": True},
            "homeassistant_http_status": 401,
            "runtime": {
                "manager": {
                    "image_ref": manager_ref,
                    "image_id": manager_id,
                    "network_mode": "host",
                    "platform": "linux/arm64",
                    "runtime_contract_sha256": CONTRACT_SHA["manager"],
                },
                "homeassistant": {
                    "image_ref": HA_IMAGE,
                    "image_id": "sha256:" + "9" * 64,
                    "network_mode": "host",
                    "platform": "linux/arm64",
                    "runtime_contract_sha256": CONTRACT_SHA["homeassistant"],
                },
                "broker": {
                    "image_ref": self.binding,
                    "image_id": broker_id,
                    "network_mode": "default",
                    "platform": "linux/arm64",
                    "runtime_contract_sha256": CONTRACT_SHA["broker"],
                },
            },
        }

    def observe_broker_monitoring(self, snapshot: dict[str, Any], *, self_test: bool = False) -> str | None:
        return "5" * 64

    def observe_state_v2(self) -> dict[str, Any]:
        if not self.running:
            return {
                "application_state": "stopped" if self.broker_running else "broker_and_services_stopped",
                "health_state": "NOT_RUNNING",
                "image_bindings": {
                    "broker": self.binding, "manager": self.manager_runtime()[0], "homeassistant": HA_IMAGE,
                },
                "image_binding_modes": {"broker": "dynamic", "manager": "dynamic", "homeassistant": "dynamic"},
            }
        snap = self.observe_v2()
        return {
            "application_state": "running",
            "health_state": "HEALTHY",
            "image_bindings": snap["image_bindings"],
            "image_binding_modes": snap["image_binding_modes"],
            "snapshot": snap,
        }

    def assert_mutation_safe(self, component: str) -> None:
        return None

    def assert_component_upgradeable(self, component: str) -> None:
        return None

    def require_broker_recovery_dispatch(self) -> None:
        return None

    def image_id(self, reference: str) -> str | None:
        return self.images.get(reference)

    def load_image(self, tar_path: Path) -> None:
        self.images[TARGET_IMAGE] = TARGET_ID

    def verify_image_archive(self, reference: str, tar_path: Path, expected_sha256: str) -> str:
        assert sha256_file(tar_path) == expected_sha256
        return self.images[reference]

    def component_binding_v2(self, component: str) -> str:
        assert component == "broker"
        return self.binding

    def rewrite_component_image(self, component: str, expected: str, replacement: str) -> str:
        assert component == "broker"
        assert self.binding == expected
        self.binding = replacement
        return "0" * 64

    def quiesce_component(self, component: str) -> None:
        assert component == "broker"
        self.quiesce_calls += 1
        self.running = False
        self.broker_running = False

    def broker_recovery_boot_identity(self) -> str:
        return self.boot

    def start_broker_services(self) -> None:
        self.activate_component("broker")

    def broker_peer_start_condition_failed(self) -> bool:
        return False

    def broker_continuity(self, baseline) -> None:
        assert self.broker_running
        assert baseline == {"image_ref": self.binding, "image_id": self.images[self.binding]}

    def activate_component(self, component: str) -> None:
        assert component == "broker"
        self.activate_calls += 1
        self.broker_running = True
        self.running = True
        if self.binding == TARGET_IMAGE and self.mutate_on_target_start:
            (self.data_dir / "target-canary.txt").write_text("target-wrote", encoding="utf-8")
            dynsec = json.loads((self.data_dir / DYNSEC_FILENAME).read_text(encoding="utf-8"))
            dynsec["clients"].append({"username": "target_mutated", "roles": []})
            (self.data_dir / DYNSEC_FILENAME).write_text(json.dumps(dynsec), encoding="utf-8")

    def release_component_guard(self) -> None:
        self.guard_released += 1

    def docker_volume_names(self) -> tuple[str, ...]:
        return self.volumes

    def root_available_bytes(self, path: Path = Path("/var/lib")) -> int:
        return self.root_free_bytes

    def component_container_residue(self, component: str) -> list[dict[str, Any]]:
        return []

    def broker_listener_endpoints(self, port: int) -> tuple[str, ...]:
        return (f"127.0.0.1:{port}",)

    def broker_ingress_guard_active(self) -> bool:
        return True


def _setup_fixture(tmp_path: Path, *, root_free_bytes: int = 4_000_000_000) -> tuple[
    _FakeBrokerHost, BrokerStateStore, Path, ComponentTarget, UpgradeBaseline, Path, Path
]:
    data_dir = tmp_path / "n3wfc4-broker"
    data_dir.mkdir(parents=True, mode=0o700)
    dynsec = {
        "clients": [
            {"username": "manager", "clientid": "mgr", "roles": [{"rolename": "mgr"}]},
            {"username": "homeassistant", "clientid": "ha", "roles": [{"rolename": "ha"}]},
        ],
        "roles": [{"rolename": "mgr", "acls": []}, {"rolename": "ha", "acls": []}],
        "groups": [],
        "defaultACLAccess": {"publishClientSend": False},
    }
    dynsec_path = data_dir / DYNSEC_FILENAME
    dynsec_path.write_text(json.dumps(dynsec), encoding="utf-8")
    os.chmod(dynsec_path, 0o600)
    (data_dir / "mosquitto.db").write_bytes(b"MOSQDB\x00original")
    os.chmod(data_dir / "mosquitto.db", 0o600)

    tar_path = tmp_path / "broker-2.1.4.tar"
    tar_path.write_bytes(b"MOCK_BROKER_TAR" * 1024)
    tar_sha = sha256_file(tar_path)

    target = ComponentTarget.from_document(
        {
            "schema": TARGET_SCHEMA_V2,
            "component": "broker",
            "mutation_profile": "IMAGE_ONLY_V1",
            "target_image_ref": TARGET_IMAGE,
            "target_platform": "linux/arm64",
            "target_archive_sha256": tar_sha,
            "artifact_identity": {
                "artifact_id": 202,
                "artifact_digest_sha256": "7" * 64,
                "artifact_name": "n3w-t1-broker-2.1.4-arm64",
            },
            "expected_predecessor_image_ref": PRED_IMAGE,
            "rollback_compatible": True,
            "compatibility_evidence": {
                "schema": "gh.n3w-t1-core-updater-compatibility/1",
                "mutation_profile": "IMAGE_ONLY_V1",
                "peer_contracts_compatible": True,
                "persistent_schema_compatible": True,
                "review_evidence_sha256": "6" * 64,
            },
            "a1_classification_sha256": A1_CLASSIFICATION_SHA256,
        }
    )
    baseline = UpgradeBaseline(
        stack_images={"manager": MGR_IMAGE, "homeassistant": HA_IMAGE, "broker": PRED_IMAGE},
        image_binding_modes={"manager": "dynamic", "homeassistant": "dynamic", "broker": "dynamic"},
        platforms={"manager": "linux/arm64", "homeassistant": "linux/arm64", "broker": "linux/arm64"},
        runtime_contract_sha256=dict(CONTRACT_SHA),
        a1_hard_authority={"hard": "ok"},
        a1_classification_sha256=A1_CLASSIFICATION_SHA256,
    )
    host = _FakeBrokerHost(data_dir, root_free_bytes=root_free_bytes)
    store = BrokerStateStore(tmp_path / "state")
    run_dir = tmp_path / "run"
    return host, store, data_dir, target, baseline, tar_path, run_dir


def _pass_acceptance(**kwargs: Any) -> dict[str, Any]:
    return {"verdict": "PASS", "failed_checks": [], "checks": {"all": {"pass": True}}}


def _fail_acceptance(**kwargs: Any) -> dict[str, Any]:
    return {
        "verdict": "PROVEN_FAIL",
        "failed_checks": ["negative_anonymous_and_bad_auth"],
        "checks": {"negative_anonymous_and_bad_auth": {"pass": False}},
    }


def _dummy_creds() -> tuple[MqttCredentials, MqttCredentials]:
    return (
        MqttCredentials("homeassistant", "p1", "c1"),
        MqttCredentials("manager", "p2", "c2"),
    )


def _accepted_install(store):
    tx = store.read()
    tx.update(phase=B4, authorization_claimed=True, authorization_consumed=True, authorization_id_sha256="a" * 64)
    return store.write(tx)


def test_broker_normal_commit_and_postcommit_reboot_immutability(tmp_path: Path) -> None:
    host, store, data_dir, target, baseline, tar_path, run_dir = _setup_fixture(tmp_path)
    engine = BrokerOtaEngine(
        host=host,
        store=store,
        policy=_FakePolicy(),
        broker_data_dir=data_dir,
        expected_broker_owner=None,
        volatile_run_dir=run_dir,
        acceptance_fn=_pass_acceptance,
        credentials_loader=_dummy_creds,
        require_root=False,
    )

    prep = engine.prepare(target, baseline, tar_path)
    assert prep["phase"] == B3
    assert prep["status"] == "ACTIVE"
    assert host.quiesce_calls == 0
    assert PRED_IMAGE in host.images and TARGET_IMAGE in host.images

    res = engine.install(
        authorization_id="N3W_T1_CORE_UPDATER_BROKER_TEST_01",
        confirmation=APPLY_CONFIRMATION_V2,
    )
    assert res["phase"] == B10A
    assert res["status"] == "COMMITTED"
    assert res["recovery_required"] is False
    assert host.binding == TARGET_IMAGE
    assert PRED_IMAGE in host.images  # Predecessor preserved locally!
    assert len(res["capacity_events"]) == 2
    assert engine.check_broker_start() is True
    assert engine.check_cert_lifecycle_allowed() is True

    # Simulated real reboot: /run wiped; terminal COMMITTED tx is immutable & never replayed
    tx_before = store.path.read_bytes()
    rec = engine.advance_or_recover()
    assert rec["status"] == "NO_PENDING_RECOVERY"
    assert store.path.read_bytes() == tx_before

    with pytest.raises(UpdaterV2Error, match="broker_ready_to_install_required"):
        engine.install(
            authorization_id="N3W_T1_CORE_UPDATER_BROKER_TEST_02",
            confirmation=APPLY_CONFIRMATION_V2,
        )


def test_broker_dynamic_capacity_prestop_and_poststop_fail_closed(tmp_path: Path) -> None:
    # 1. Pre-stop shortage in B2: fails closed without stopping services
    host, store, data_dir, target, baseline, tar_path, run_dir = _setup_fixture(
        tmp_path / "pre", root_free_bytes=1024
    )
    engine = BrokerOtaEngine(
        host=host, store=store, policy=_FakePolicy(), broker_data_dir=data_dir,
        expected_broker_owner=None, volatile_run_dir=run_dir,
        acceptance_fn=_pass_acceptance, credentials_loader=_dummy_creds, require_root=False,
    )
    prep = engine.prepare(target, baseline, tar_path)
    assert prep["phase"] == B2R
    assert prep["status"] == PREPARE_REJECTED
    assert prep["install_accepted"] is False
    assert prep["authorization_consumed"] is False
    assert prep["error_code"] == "broker_internal_target_space_insufficient"
    assert host.quiesce_calls == 0
    assert host.activate_calls == 0
    assert engine.status()["status"] == PREPARE_REJECTED
    assert engine.advance_or_recover()["status"] == "NO_PENDING_RECOVERY"
    with pytest.raises(UpdaterV2Error, match="broker_ready_to_install_required"):
        engine.install(authorization_id="N3W_T1_CORE_UPDATER_BROKER_TEST_03", confirmation=APPLY_CONFIRMATION_V2)
    with V2StateStore(store.root).lock():
        assert V2StateStore(store.root).require_idle()["broker"]["status"] == PREPARE_REJECTED
    host.root_free_bytes = 500_000_000
    replacement = engine.prepare(target, baseline, tar_path)
    assert replacement["phase"] == B3
    assert replacement["transaction_id_sha256"] != prep["transaction_id_sha256"]
    archived = json.loads(next(store.history.glob("*-broker-*.json")).read_text())
    assert archived["status"] == PREPARE_REJECTED
    assert archived["authorization_id_sha256"] is None
    assert archived["rolled_back_at_unix"] is None

    # 2. Post-first-stop shortage in B5: restores healthy predecessor before reporting failure!
    host2, store2, data_dir2, target2, baseline2, tar_path2, run_dir2 = _setup_fixture(
        tmp_path / "post", root_free_bytes=500_000_000
    )
    engine2 = BrokerOtaEngine(
        host=host2, store=store2, policy=_FakePolicy(), broker_data_dir=data_dir2,
        expected_broker_owner=None, volatile_run_dir=run_dir2,
        acceptance_fn=_pass_acceptance, credentials_loader=_dummy_creds, require_root=False,
    )
    assert engine2.prepare(target2, baseline2, tar_path2)["phase"] == B3
    host2.root_free_bytes = 1024  # Disk fills up right before B5 backup!
    res = engine2.install(
        authorization_id="N3W_T1_CORE_UPDATER_BROKER_TEST_03",
        confirmation=APPLY_CONFIRMATION_V2,
    )
    assert res["phase"] == B10B
    assert res["status"] == "ROLLED_BACK"
    assert res["install_accepted"] is True
    assert res["authorization_consumed"] is True
    assert res["error_code"] == "broker_internal_backup_space_insufficient"
    assert host2.running is True and host2.broker_running is True
    assert host2.binding == PRED_IMAGE


@pytest.mark.parametrize("interrupted_phase", [B1, B2])
def test_broker_startup_rejects_interrupted_prepare_without_rollback(tmp_path, monkeypatch, interrupted_phase):
    host, store, data_dir, target, baseline, tar_path, run_dir = _setup_fixture(tmp_path)
    engine = BrokerOtaEngine(host=host, store=store, policy=_FakePolicy(), require_root=False)
    write = store.write

    def persist_then_interrupt(tx):
        saved = write(tx)
        if saved["phase"] == interrupted_phase:
            raise KeyboardInterrupt
        return saved

    with monkeypatch.context() as process:
        process.setattr(store, "write", persist_then_interrupt)
        with pytest.raises(KeyboardInterrupt):
            engine.prepare(target, baseline, tar_path)

    recovered = BrokerOtaEngine(host=host, store=BrokerStateStore(store.root), policy=_FakePolicy(), require_root=False)
    assert recovered.advance_or_recover(pending_only=True)["status"] == PREPARE_REJECTED
    assert recovered.status()["error_code"] == "broker_pre_stop_interrupted"
    assert recovered.status()["install_accepted"] is False
    assert recovered.status()["authorization_consumed"] is False
    assert recovered.advance_or_recover()["status"] == "NO_PENDING_RECOVERY"
    assert host.quiesce_calls == host.activate_calls == 0


def test_broker_product_check_and_stale_install_selection(tmp_path, monkeypatch):
    host, store, _, target, baseline, archive, _ = _setup_fixture(tmp_path)
    engine = BrokerOtaEngine(host=host, store=store, policy=_FakePolicy(), require_root=False)
    with monkeypatch.context() as check:
        check.setattr(engine, "_verify_signed_prepare", lambda *_: {"signed_release": {"release_id": "a" * 64}})
        candidate = engine.check_candidate(target, baseline, archive)
    assert candidate == "a" * 64 and store.read() is None
    prepared = engine.prepare(target, baseline, archive)
    before = store.path.read_bytes()
    assert prepared["phase"] == B3
    with pytest.raises(UpdaterV2Error, match="broker_install_transaction_changed"):
        engine.install(
            authorization_id="N3W_T1_CORE_UPDATER_BROKER_STALE_SELECTION", confirmation=APPLY_CONFIRMATION_V2,
            expected_transaction_id="f" * 64,
        )
    assert host.quiesce_calls == host.activate_calls == 0
    assert store.path.read_bytes() == before and store.read()["authorization_consumed"] is False


@pytest.mark.parametrize("fault", ["manifest", "digest", "load", "locked"])
def test_broker_prepare_cli_reports_rejected_without_opening_install(tmp_path, monkeypatch, capsys, fault):
    host, store, data_dir, target, baseline, tar_path, run_dir = _setup_fixture(tmp_path)
    engine = BrokerOtaEngine(host=host, store=store, policy=_FakePolicy(), require_root=False)
    monkeypatch.setattr(updater_cli, "BrokerOtaEngine", lambda **_: engine)
    target_file = tmp_path / "target.json"
    baseline_file = tmp_path / "baseline.json"
    target_file.write_text(json.dumps(target.public()))
    baseline_file.write_text(json.dumps(baseline.public()))
    if fault == "manifest":
        target_file.write_text("{}")
    elif fault == "digest":
        tar_path.write_bytes(b"changed archive")
    elif fault == "load":
        def fail_load(_):
            raise UpdaterError("command_failed:docker:fixture details should not appear")

        monkeypatch.setattr(host, "load_image", fail_load)

    args = [
        "broker-prepare", "--target-manifest", str(target_file), "--baseline-manifest", str(baseline_file),
        "--image-tar", str(tar_path),
    ]
    if fault == "locked":
        with store.lock():
            assert updater_cli.main(args) == 2
    else:
        assert updater_cli.main(args) == 2
    captured = capsys.readouterr().out
    reply = json.loads(captured)
    assert reply["status"] == PREPARE_REJECTED
    assert reply["phase"] == B2R
    assert reply["error_code"] == {
        "manifest": "target_manifest_schema_invalid",
        "digest": "broker_target_archive_sha256_mismatch",
        "load": "broker_prepare_execution_failed",
        "locked": "upgrade_transaction_busy",
    }[fault]
    assert "fixture details" not in captured
    assert reply["install_accepted"] is False
    assert reply["authorization_consumed"] is False
    tx = store.read()
    if fault in {"manifest", "locked"}:
        assert tx is None
    else:
        assert tx["status"] == PREPARE_REJECTED
        assert tx["authorization_id_sha256"] is None
    assert host.quiesce_calls == host.activate_calls == 0


def test_broker_acceptance_failure_rolls_back_and_eliminates_data_canary(tmp_path: Path) -> None:
    host, store, data_dir, target, baseline, tar_path, run_dir = _setup_fixture(tmp_path)
    host.mutate_on_target_start = True
    orig_dynsec = parse_dynsec_summary(data_dir / DYNSEC_FILENAME)

    engine = BrokerOtaEngine(
        host=host, store=store, policy=_FakePolicy(), broker_data_dir=data_dir,
        expected_broker_owner=None, volatile_run_dir=run_dir,
        acceptance_fn=_fail_acceptance, credentials_loader=_dummy_creds, require_root=False,
    )
    assert engine.prepare(target, baseline, tar_path)["phase"] == B3
    res = engine.install(
        authorization_id="N3W_T1_CORE_UPDATER_BROKER_TEST_04",
        confirmation=APPLY_CONFIRMATION_V2,
    )
    assert res["phase"] == B10B
    assert res["status"] == "ROLLED_BACK"
    assert res["recovery_required"] is False
    assert host.binding == PRED_IMAGE
    assert host.running and host.broker_running
    assert not (data_dir / "target-canary.txt").exists()
    assert parse_dynsec_summary(data_dir / DYNSEC_FILENAME) == orig_dynsec
    assert res["broker_data_restore"]["step"] == "CLEANED"
    assert res["acceptance_attempts"] == 1
    assert res["acceptance_verdict"] == "PROVEN_FAIL"
    assert res["error_code"] == "broker_target_acceptance_proven_failed"


def test_broker_failure_preserves_committed_manager_image_ledger_and_new_data(tmp_path, monkeypatch):
    host, broker_store, broker_data, target, baseline, tar_path, run_dir = _setup_fixture(tmp_path)
    manager_host = manager_fixture.FakeHost()
    manager_host.bindings.update(homeassistant=HA_IMAGE, broker=PRED_IMAGE)
    manager_host.image_ids.update({MGR_IMAGE: "sha256:" + "8" * 64, HA_IMAGE: "sha256:" + "9" * 64,
                                   PRED_IMAGE: PRED_ID})

    def manager_runtime():
        reference = manager_host.component_binding_v2("manager")
        return reference, manager_host.image_id(reference)

    host.manager_runtime = manager_runtime
    manager_store = V2StateStore(broker_store.root)
    manager = manager_updater.MultiComponentCoreUpdater(manager_host, manager_store, manager_fixture.FakePolicy())
    monkeypatch.setattr(manager_updater, "os", SimpleNamespace(geteuid=lambda: 0))
    monkeypatch.setattr(manager_updater.MultiComponentCoreUpdater, "_recheck_install_admission",
                        manager_fixture.stub_release_admission)
    manager_tar = tmp_path / "manager.tar"
    manager_tar.write_bytes(b"synthetic-manager-image")
    manager_target = replace(manager_fixture.target("manager", sha256_file(manager_tar)), target_image_ref=MGR_IMAGE)
    manager_baseline = replace(manager_fixture.baseline(), stack_images=dict(manager_host.bindings))
    manager_data = tmp_path / "manager-data"
    manager_data.mkdir()
    manager_state = manager_data / "readings"
    manager_state.write_bytes(b"before-manager-ota")

    assert manager.apply(
        manager_target, manager_baseline, manager_tar, authorization_id="N3W_T1_CORE_UPDATER_MANAGER_TEST_01",
        confirmation=APPLY_CONFIRMATION_V2,
    )["status"] == "PASS"
    assert manager_store.read()["status"] == "COMMITTED"
    committed_ledger = manager_store.path.read_bytes()
    committed_runtime = host.observe_v2()["runtime"]["manager"]
    assert committed_runtime["image_ref"] == MGR_IMAGE
    manager_state.write_bytes(b"reading-collected-after-manager-commit")

    host.mutate_on_target_start = True
    original_broker_db = (broker_data / "mosquitto.db").read_bytes()
    broker = BrokerOtaEngine(
        host=host, store=broker_store, policy=_FakePolicy(), broker_data_dir=broker_data,
        expected_broker_owner=None, volatile_run_dir=run_dir, acceptance_fn=_fail_acceptance,
        credentials_loader=_dummy_creds, require_root=False,
    )
    assert broker.prepare(target, baseline, tar_path)["phase"] == B3
    result = broker.install(
        authorization_id="N3W_T1_CORE_UPDATER_BROKER_TEST_04", confirmation=APPLY_CONFIRMATION_V2,
    )

    assert result["status"] == "ROLLED_BACK"
    assert result["broker_data_restore"]["step"] == "CLEANED"
    assert host.binding == PRED_IMAGE and host.image_id(PRED_IMAGE) == PRED_ID
    assert (broker_data / "mosquitto.db").read_bytes() == original_broker_db
    assert not (broker_data / "target-canary.txt").exists()
    assert host.observe_v2()["runtime"]["manager"] == committed_runtime
    assert manager_store.path.read_bytes() == committed_ledger
    assert manager_state.read_bytes() == b"reading-collected-after-manager-commit"
    assert sorted(path.name for path in broker_store.root.glob("*.json")) == ["broker-upgrade.json", "upgrade.json"]


def test_broker_start_and_autonomous_recovery_reject_dangling_ledger(tmp_path):
    host, store, data_dir, _, _, _, run_dir = _setup_fixture(tmp_path)
    store.root.mkdir(mode=0o700)
    store.path.symlink_to(store.root / "missing")
    engine = BrokerOtaEngine(
        host=host, store=store, policy=_FakePolicy(), broker_data_dir=data_dir,
        expected_broker_owner=None, volatile_run_dir=run_dir, require_root=False,
    )

    with pytest.raises(UpdaterV2Error, match="transaction_invalid"):
        engine.check_broker_start()
    with pytest.raises(UpdaterV2Error, match="transaction_invalid"):
        engine.advance_or_recover()
    assert store.path.is_symlink()
    assert host.activate_calls == host.quiesce_calls == 0


@pytest.mark.parametrize("argv", [[], ["--resume-pending"]], ids=["startup", "retry"])
def test_broker_reboot_in_b7_boot_guard_blocks_and_autonomous_recovery_restores(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], argv: list[str],
) -> None:
    host, store, data_dir, target, baseline, tar_path, run_dir = _setup_fixture(tmp_path)
    orig_dynsec = parse_dynsec_summary(data_dir / DYNSEC_FILENAME)
    engine = BrokerOtaEngine(
        host=host, store=store, policy=_FakePolicy(), broker_data_dir=data_dir,
        expected_broker_owner=None, volatile_run_dir=run_dir,
        acceptance_fn=_pass_acceptance, credentials_loader=_dummy_creds, require_root=False,
    )
    assert engine.prepare(target, baseline, tar_path)["phase"] == B3

    # Manually advance state to B7 with backup + target binding + target canary + reboot (stopped, empty /run)
    tx = _accepted_install(store)
    backup_dir = store.backup_dir_for(tx["transaction_id_sha256"])
    from n3w_t1_core_updater_broker_backup import create_broker_backup
    meta = create_broker_backup(data_dir, backup_dir, expected_owner=None)
    for phase in (B5, B6):
        tx["phase"] = phase
        store.write(tx)
    tx["broker_backup"] = {
        "backup_dir": meta["backup_dir"],
        "manifest_sha256": meta["manifest_sha256"],
        "total_bytes": meta["total_bytes"],
        "file_count": meta["file_count"],
        "dynsec_summary": meta["dynsec_summary"],
    }
    tx["phase"] = B7
    tx["target_writes_possible"] = True
    tx["recovery_required"] = True
    store.write(tx)
    host.binding = TARGET_IMAGE
    host.running = False
    host.broker_running = False
    (data_dir / "target-canary.txt").write_text("canary-before-reboot", encoding="utf-8")

    # On boot: /run is empty -> boot-guard MUST block broker start AND cert lifecycle!
    assert engine.check_broker_start() is False
    assert engine.check_cert_lifecycle_allowed() is False

    # Exercise the actual startup/retry CLI with a real state store and engine,
    # not just a direct engine call; there is no HA transaction ledger.
    import n3w_t1_core_updater_broker as broker_mod
    from n3w_t1_core_updater_ha_usb_state import HaUsbStateStore

    ha_store = HaUsbStateStore(store.root)
    assert not ha_store.path.exists()
    monkeypatch.setattr(recovery_startup, "HaUsbStateStore", lambda: ha_store)
    monkeypatch.setattr(recovery_startup, "LocalHaPredecessorRuntime", lambda: host)
    calls = []

    def bind_engine(host=None, store=None):
        assert store.root == ha_store.root
        calls.append(True)
        return engine

    activate = host.activate_component

    def guarded_activate(component):
        assert host.binding == PRED_IMAGE
        assert engine.check_broker_start() is True
        assert engine.check_broker_start() is False
        activate(component)

    monkeypatch.setattr(host, "activate_component", guarded_activate)
    monkeypatch.setattr(broker_mod, "BrokerOtaEngine", bind_engine)
    assert slot_entry.recovery_cli(argv) == 0
    assert calls == [True]
    assert json.loads(capsys.readouterr().out)["status"] == "BROKER_ROLLED_BACK"
    rec = store.read()
    assert rec is not None
    assert rec["phase"] == B10B
    assert rec["status"] == "ROLLED_BACK"
    assert host.binding == PRED_IMAGE
    assert host.running and host.broker_running
    assert not (data_dir / "target-canary.txt").exists()
    assert parse_dynsec_summary(data_dir / DYNSEC_FILENAME) == orig_dynsec
    assert engine.check_broker_start() is True
    assert engine.check_cert_lifecycle_allowed() is True


def test_broker_b9_secondary_sigkill_after_published_never_overwrites_twice(tmp_path: Path) -> None:
    host, store, data_dir, target, baseline, tar_path, run_dir = _setup_fixture(tmp_path)
    engine = BrokerOtaEngine(
        host=host, store=store, policy=_FakePolicy(), broker_data_dir=data_dir,
        expected_broker_owner=None, volatile_run_dir=run_dir,
        acceptance_fn=_pass_acceptance, credentials_loader=_dummy_creds, require_root=False,
    )
    assert engine.prepare(target, baseline, tar_path)["phase"] == B3
    tx = _accepted_install(store)
    backup_dir = store.backup_dir_for(tx["transaction_id_sha256"])
    from n3w_t1_core_updater_broker_backup import create_broker_backup
    meta = create_broker_backup(data_dir, backup_dir, expected_owner=None)
    for phase in (B5, B6, B7, B9):
        tx["phase"] = phase
        store.write(tx)
    live_inode = data_dir.stat().st_ino
    post_pub_marker = data_dir / "post-published-marker.txt"
    post_pub_marker.write_text("must-survive", encoding="utf-8")

    tx["status"] = "RECOVERING"
    tx["recovery_required"] = True
    tx["target_writes_possible"] = True
    tx["broker_backup"] = {"backup_dir": meta["backup_dir"], "dynsec_summary": meta["dynsec_summary"]}
    tx["broker_data_restore"] = {
        "step": "PUBLISHED",
        "original_inode": live_inode - 1,
        "staged_inode": live_inode,
        "published_inode": live_inode,
        "manifest_sha256": meta["manifest_sha256"],
    }
    store.write(tx)
    host.binding = TARGET_IMAGE
    host.running = False
    host.broker_running = False

    rec = engine.advance_or_recover()
    assert rec["phase"] == B10B
    assert rec["status"] == "ROLLED_BACK"
    assert rec["broker_data_restore"]["duplicate_overwrite_skipped"] is True
    assert data_dir.stat().st_ino == live_inode
    assert post_pub_marker.exists()
    assert host.binding == PRED_IMAGE
    assert host.running and host.broker_running


@pytest.fixture
def broker_rollback_fixture(tmp_path, monkeypatch):
    import n3w_t1_core_updater_broker as broker

    host, store, data_dir, target, baseline, tar_path, run_dir = _setup_fixture(tmp_path)
    host.mutate_on_target_start = True
    observations = {"health": "CONVERGING"}
    read_host = host.observe_state_v2
    restore = broker.restore_broker_backup
    restore_calls = []

    def observe():
        sample = read_host()
        if host.binding == PRED_IMAGE and sample["application_state"] == "running":
            if observations["health"] is None:
                raise OSError("temporary visibility loss")
            sample["health_state"] = observations["health"]
        return sample

    def track_restore(*args, **kwargs):
        restore_calls.append(True)
        return restore(*args, **kwargs)

    def engine():
        return BrokerOtaEngine(
            host=host, store=BrokerStateStore(store.root), policy=_FakePolicy(), broker_data_dir=data_dir,
            expected_broker_owner=None, volatile_run_dir=run_dir, acceptance_fn=_fail_acceptance,
            credentials_loader=_dummy_creds, require_root=False,
        )

    def install():
        return engine().install(
            authorization_id="N3W_T1_CORE_UPDATER_BROKER_PREDECESSOR_RECHECK",
            confirmation=APPLY_CONFIRMATION_V2,
        )

    monkeypatch.setattr(host, "observe_state_v2", observe)
    monkeypatch.setattr(broker, "restore_broker_backup", track_restore)
    assert engine().prepare(target, baseline, tar_path)["phase"] == B3
    return SimpleNamespace(
        engine=engine, install=install, host=host, store=store, data=data_dir,
        restore_calls=restore_calls, observations=observations,
    )


def test_broker_b9_timed_recovery_keeps_running_predecessor_and_new_data(
    broker_rollback_fixture, monkeypatch, capsys,
):
    import n3w_t1_core_updater_broker as broker
    from n3w_t1_core_updater_ha_usb_state import HaUsbStateStore

    fixture = broker_rollback_fixture
    result = fixture.install()
    assert result["phase"] == B9
    assert result["status"] == "RECOVERING"
    assert result["rollback_step"] == "VERIFYING_PREDECESSOR"
    assert result["predecessor_health"]["verdict"] == "EVIDENCE_UNAVAILABLE"
    assert fixture.host.binding == PRED_IMAGE
    assert fixture.host.running and fixture.host.broker_running
    assert not (fixture.data / "target-canary.txt").exists()
    inode = fixture.data.stat().st_ino
    authorization = fixture.store.read()["authorization_id_sha256"]
    new_data = fixture.data / "new-predecessor-data.txt"
    new_data.write_text("new data after rollback", encoding="utf-8")

    monkeypatch.setattr(recovery_startup, "HaUsbStateStore", lambda: HaUsbStateStore(fixture.store.root))
    monkeypatch.setattr(recovery_startup, "LocalHaPredecessorRuntime", lambda: fixture.host)
    monkeypatch.setattr(broker, "BrokerOtaEngine", lambda host=None, store=None: fixture.engine())
    fixture.observations["health"] = None
    for _ in range(12):
        assert slot_entry.recovery_cli(["--resume-pending"]) == 0
        assert json.loads(capsys.readouterr().out)["status"] == "BROKER_RECOVERING"
        ledger = fixture.store.read()
        assert ledger["phase"] == B9
        assert ledger["rolled_back_at_unix"] is None
        assert ledger["authorization_consumed"] is True
        assert ledger["authorization_id_sha256"] == authorization
        assert ledger["predecessor_health"]["verdict"] == "EVIDENCE_UNAVAILABLE"

    fixture.observations["health"] = "HEALTHY"
    assert slot_entry.recovery_cli(["--resume-pending"]) == 0
    assert json.loads(capsys.readouterr().out)["status"] == "BROKER_ROLLED_BACK"
    assert fixture.store.read()["predecessor_health"] == {"verdict": "PASS", "reason": None}
    assert fixture.engine().advance_or_recover()["status"] == "NO_PENDING_RECOVERY"
    assert fixture.host.quiesce_calls == fixture.host.activate_calls == 2
    assert fixture.restore_calls == [True]
    assert fixture.data.stat().st_ino == inode
    assert new_data.read_text(encoding="utf-8") == "new data after rollback"


def test_broker_b9_new_boot_starts_only_the_restored_predecessor(
    broker_rollback_fixture, monkeypatch,
):
    fixture = broker_rollback_fixture
    assert fixture.install()["phase"] == B9
    fixture.host.running = fixture.host.broker_running = False
    same_boot = fixture.engine().advance_or_recover()
    assert same_boot["predecessor_health"]["verdict"] == "PROVEN_FAIL"
    assert fixture.host.activate_calls == 2

    fixture.host.boot = "2" * 64
    assert fixture.engine().check_broker_start() is False
    start = fixture.host.start_broker_services

    def guarded_start():
        assert fixture.host.binding == PRED_IMAGE
        assert fixture.engine().check_broker_start() is True
        assert fixture.engine().check_broker_start() is False
        start()

    monkeypatch.setattr(fixture.host, "start_broker_services", guarded_start)
    assert fixture.engine().advance_or_recover()["phase"] == B9
    assert fixture.host.activate_calls == 3
    assert fixture.store.read()["predecessor_start_boot"] == fixture.host.boot
    assert fixture.engine().check_cert_lifecycle_allowed() is False

    fixture.observations["health"] = "HEALTHY"
    assert fixture.engine().advance_or_recover()["phase"] == B10B
    assert fixture.host.quiesce_calls == 2
    assert fixture.host.activate_calls == 3
    assert fixture.restore_calls == [True]


@pytest.mark.parametrize("start_succeeds", (True, False))
def test_broker_b9_same_boot_retries_only_peers_after_condition_failure(
    broker_rollback_fixture, monkeypatch, start_succeeds,
):
    fixture = broker_rollback_fixture
    assert fixture.install()["phase"] == B9
    fixture.host.running = False
    engine = fixture.engine()
    assert engine.advance_or_recover()["predecessor_health"]["reason"] == "broker_predecessor_stopped_after_start"
    fixture.observations["health"] = "HEALTHY"
    monkeypatch.setattr(fixture.host, "broker_peer_start_condition_failed", lambda: True)
    fixture.host.images.update({
        peer["image_ref"]: peer["image_id"] for peer in fixture.store.read()["pre_peer_runtime"].values()
    })
    starts = []

    def start_peers():
        assert fixture.host.binding == PRED_IMAGE and fixture.host.broker_running
        assert not engine.check_broker_start()
        assert engine.check_broker_start(application=True)
        assert not engine.check_broker_start(application=True)
        starts.append(True)
        fixture.host.running = start_succeeds

    monkeypatch.setattr(fixture.host, "start_broker_peer_services", start_peers, raising=False)
    result = engine.advance_or_recover()
    assert result["phase"] == (B10B if start_succeeds else B9)
    engine.advance_or_recover()
    assert starts == [True]
    assert fixture.host.activate_calls == 2
    assert fixture.restore_calls == [True]


def test_broker_b9_interrupted_after_start_observes_instead_of_restarting(
    broker_rollback_fixture, monkeypatch,
):
    fixture = broker_rollback_fixture
    start = fixture.host.start_broker_services

    def interrupted_start():
        start()
        if fixture.host.binding == PRED_IMAGE:
            raise KeyboardInterrupt

    monkeypatch.setattr(fixture.host, "start_broker_services", interrupted_start)
    with pytest.raises(KeyboardInterrupt):
        fixture.install()
    assert fixture.store.read()["rollback_step"] == "STARTING_PREDECESSOR"
    pending = fixture.engine().advance_or_recover(pending_only=True)
    assert pending["rollback_step"] == "VERIFYING_PREDECESSOR"
    assert pending["predecessor_health"]["verdict"] == "EVIDENCE_UNAVAILABLE"
    fixture.observations["health"] = "HEALTHY"
    assert fixture.engine().advance_or_recover(pending_only=True)["phase"] == B10B
    assert fixture.host.activate_calls == fixture.host.quiesce_calls == 2
    assert fixture.restore_calls == [True]


def test_broker_b9_legacy_verifying_predecessor_continues_without_restart(broker_rollback_fixture):
    fixture = broker_rollback_fixture
    assert fixture.install()["phase"] == B9
    tx = fixture.store.read()
    tx.pop("predecessor_start_boot")
    tx.pop("predecessor_health")
    fixture.store.write(tx)
    fixture.observations["health"] = "HEALTHY"
    assert fixture.engine().advance_or_recover()["phase"] == B10B
    assert fixture.host.activate_calls == fixture.host.quiesce_calls == 2
    assert fixture.restore_calls == [True]


def test_broker_b9_does_not_start_services_against_a_different_running_broker(
    broker_rollback_fixture, monkeypatch,
):
    fixture = broker_rollback_fixture
    assert fixture.install()["phase"] == B9
    fixture.host.boot = "2" * 64
    observe = fixture.host.observe_state_v2

    def partial_state():
        return {**observe(), "application_state": "stopped", "snapshot": None}

    def wrong_broker(expected):
        assert expected["image_id"] == PRED_ID
        raise UpdaterError("broker_continuity_failed")

    monkeypatch.setattr(fixture.host, "observe_state_v2", partial_state)
    monkeypatch.setattr(fixture.host, "broker_continuity", wrong_broker, raising=False)
    result = fixture.engine().advance_or_recover()
    assert result["predecessor_health"] == {
        "verdict": "PROVEN_FAIL", "reason": "broker_predecessor_runtime_drift",
    }
    assert fixture.host.activate_calls == fixture.host.quiesce_calls == 2
    assert fixture.restore_calls == [True]


@pytest.mark.parametrize("fault", ["data_root", "peer_runtime"])
def test_broker_b9_proven_drift_keeps_recovery_open_without_mutation(broker_rollback_fixture, fault):
    fixture = broker_rollback_fixture
    assert fixture.install()["phase"] == B9
    fixture.observations["health"] = "HEALTHY"
    if fault == "data_root":
        fixture.data.rename(fixture.data.with_name("restored-data"))
        fixture.data.mkdir(mode=0o700)
        expected = "broker_restored_data_identity_drift"
    else:
        fixture.host.manager_runtime = lambda: (MGR_IMAGE, "sha256:" + "6" * 64)
        expected = "broker_predecessor_peer_runtime_drift"
    result = fixture.engine().advance_or_recover(pending_only=True)
    assert result["phase"] == B9
    assert result["predecessor_health"] == {"verdict": "PROVEN_FAIL", "reason": expected}
    assert fixture.host.activate_calls == fixture.host.quiesce_calls == 2
    assert fixture.restore_calls == [True]


@pytest.mark.parametrize("missing_on", ["predecessor", "target"])
def test_broker_requires_qualified_monitoring_before_stop_and_target_commit(
    tmp_path, monkeypatch, missing_on,
):
    host, store, data, target, baseline, archive, run_dir = _setup_fixture(tmp_path)
    engine = BrokerOtaEngine(
        host=host, store=store, policy=_FakePolicy(), broker_data_dir=data,
        expected_broker_owner=None, volatile_run_dir=run_dir, acceptance_fn=_pass_acceptance,
        credentials_loader=_dummy_creds, require_root=False,
    )

    self_tests = []

    def observe(snapshot, *, self_test=False):
        binding = snapshot["image_bindings"]["broker"]
        if self_test:
            self_tests.append(binding)
            return None
        missing = PRED_IMAGE if missing_on == "predecessor" else TARGET_IMAGE
        return None if binding == missing else "5" * 64

    monkeypatch.setattr(host, "observe_broker_monitoring", observe)
    assert engine.prepare(target, baseline, archive)["phase"] == B3
    install = dict(
        authorization_id="N3W_T1_CORE_UPDATER_BROKER_NATURAL_MONITORING",
        confirmation=APPLY_CONFIRMATION_V2,
    )
    if missing_on == "predecessor":
        with pytest.raises(UpdaterV2Error, match="broker_predecessor_monitoring_unavailable"):
            engine.install(**install)
        tx = store.read()
        assert tx["phase"] == B3 and tx["authorization_consumed"] is False
        assert host.quiesce_calls == host.activate_calls == 0
        assert "monitoring_baseline" not in tx and self_tests == [PRED_IMAGE]
    else:
        result = engine.install(**install)
        assert result["phase"] == B8 and result["acceptance_verdict"] == "EVIDENCE_UNAVAILABLE"
        assert store.read()["last_acceptance_report"]["failed_checks"] == ["monitoring_path"]
        assert store.read()["monitoring_baseline"]["method"] == NATURAL_MONITORING_METHOD
        assert not self_tests


def test_broker_predecessor_needs_fresh_monitoring_without_replaying_restore(
    broker_rollback_fixture, monkeypatch,
):
    fixture = broker_rollback_fixture
    assert fixture.install()["phase"] == B9
    fixture.observations["health"] = "HEALTHY"
    monkeypatch.setattr(fixture.host, "observe_broker_monitoring", lambda *_, **__: None)
    result = fixture.engine().advance_or_recover(pending_only=True)
    assert result["predecessor_health"] == {
        "verdict": "EVIDENCE_UNAVAILABLE", "reason": "broker_predecessor_monitoring_unavailable",
    }
    assert fixture.restore_calls == [True]
    assert fixture.host.quiesce_calls == fixture.host.activate_calls == 2
    monkeypatch.setattr(fixture.host, "observe_broker_monitoring", lambda *_, **__: "6" * 64)
    assert fixture.engine().advance_or_recover()["phase"] == B10B
    assert fixture.store.read()["predecessor_monitoring_sha256"] == "6" * 64


@pytest.mark.parametrize("finish", ["target_self_test", "target_natural", "rollback"])
def test_broker_quiet_monitoring_stays_qualified_after_process_restart(tmp_path, monkeypatch, finish):
    import n3w_t1_core_updater_broker as broker

    host, store, data, target, baseline, archive, run_dir = _setup_fixture(tmp_path)
    now = 1000
    ready = False
    requests = []
    monkeypatch.setattr(broker.time, "time", lambda: now)

    def observe(snapshot, *, self_test=False):
        binding = snapshot["image_bindings"]["broker"]
        if not self_test:
            return "6" * 64 if ready and finish == "target_natural" else None
        requests.append(binding)
        if not host.quiesce_calls:
            assert store.read()["phase"] == B3
            assert store.read()["authorization_consumed"] is False
            return "4" * 64
        return "5" * 64 if ready else None

    monkeypatch.setattr(host, "observe_broker_monitoring", observe)

    def engine():
        return BrokerOtaEngine(
            host=host, store=BrokerStateStore(store.root), policy=_FakePolicy(), broker_data_dir=data,
            expected_broker_owner=None, volatile_run_dir=run_dir, credentials_loader=_dummy_creds,
            require_root=False, acceptance_fn=_fail_acceptance if finish == "rollback" else _pass_acceptance,
        )

    assert engine().prepare(target, baseline, archive)["phase"] == B3
    result = engine().install(
        authorization_id="N3W_T1_CORE_UPDATER_BROKER_QUIET_MONITORING",
        confirmation=APPLY_CONFIRMATION_V2,
    )
    tx = store.read()
    assert tx["monitoring_baseline"] == {"method": SELF_TEST_MONITORING_METHOD, "sha256": "4" * 64}
    with pytest.raises(UpdaterV2Error, match="broker_tx_monitoring_baseline_changed"):
        store.write({**tx, "monitoring_baseline": {"method": NATURAL_MONITORING_METHOD, "sha256": "9" * 64}})

    if finish == "rollback":
        assert result["phase"] == B9
        assert result["predecessor_health"]["verdict"] == "EVIDENCE_UNAVAILABLE"
        assert requests == [PRED_IMAGE, PRED_IMAGE]
        (data / "restored-predecessor-data").write_bytes(b"new protected data")
    else:
        assert result["phase"] == B8
        assert result["acceptance_verdict"] == "EVIDENCE_UNAVAILABLE"
        assert requests == [PRED_IMAGE, TARGET_IMAGE]
        now = result["acceptance_next_attempt_at_unix"]

    ready = True
    result = engine().advance_or_recover(pending_only=True)
    tx = store.read()
    if finish == "rollback":
        assert result["phase"] == B10B
        assert tx["predecessor_monitoring_method"] == SELF_TEST_MONITORING_METHOD
        assert tx["predecessor_monitoring_sha256"] == "5" * 64
        assert host.activate_calls == host.quiesce_calls == 2
        assert requests == [PRED_IMAGE, PRED_IMAGE, PRED_IMAGE]
        assert (data / "restored-predecessor-data").read_bytes() == b"new protected data"
    else:
        assert result["phase"] == B10A
        proof = tx["last_acceptance_report"]["checks"]["monitoring_path"]
        if finish == "target_natural":
            assert proof == {"pass": True, "verdict": "PASS", "method": NATURAL_MONITORING_METHOD,
                             "evidence_sha256": "6" * 64}
            assert requests == [PRED_IMAGE, TARGET_IMAGE]
        else:
            assert proof == {"pass": True, "verdict": "PASS", "method": SELF_TEST_MONITORING_METHOD,
                             "evidence_sha256": "5" * 64}
            assert requests == [PRED_IMAGE, TARGET_IMAGE, TARGET_IMAGE]
        assert host.activate_calls == host.quiesce_calls == 1


def test_broker_b8_transient_retry_recovers_to_committed(tmp_path, monkeypatch):
    import n3w_t1_core_updater_broker as broker

    host, store, data_dir, target, baseline, tar_path, run_dir = _setup_fixture(tmp_path)
    host.mutate_on_target_start = True
    now = 1000
    monkeypatch.setattr(broker.time, "time", lambda: now)

    def acceptance(**kwargs):
        attempt = store.read()["acceptance_attempts"]
        if attempt == 1:
            raise OSError("evidence_unavailable")
        return _pass_acceptance()

    def engine():
        return BrokerOtaEngine(
            host=host, store=BrokerStateStore(store.root), policy=_FakePolicy(), broker_data_dir=data_dir,
            expected_broker_owner=None, volatile_run_dir=run_dir,
            acceptance_fn=acceptance, credentials_loader=_dummy_creds, require_root=False,
        )

    assert engine().prepare(target, baseline, tar_path)["phase"] == B3
    result = engine().install(
        authorization_id="N3W_T1_CORE_UPDATER_BROKER_NO_EVIDENCE",
        confirmation=APPLY_CONFIRMATION_V2,
    )
    assert result["phase"] == B8
    assert result["status"] == "RECOVERING"
    assert result["acceptance_verdict"] == "EVIDENCE_UNAVAILABLE"
    assert result["acceptance_attempts"] == 1
    assert (data_dir / "target-canary.txt").exists()
    assert host.quiesce_calls == host.activate_calls == 1

    early = engine().advance_or_recover(pending_only=True)
    assert early["acceptance_attempts"] == 1
    now = result["acceptance_next_attempt_at_unix"]
    recovered = engine().advance_or_recover(pending_only=True)
    assert recovered["phase"] == B10A
    assert recovered["status"] == "COMMITTED"
    assert recovered["acceptance_attempts"] == 2
    assert recovered["acceptance_verdict"] == "PASS"
    assert (data_dir / "target-canary.txt").exists()
    assert host.quiesce_calls == host.activate_calls == 1


def test_broker_b8_interrupted_attempt_cannot_reset_budget(tmp_path, monkeypatch):
    import n3w_t1_core_updater_broker as broker

    host, store, data_dir, target, baseline, tar_path, run_dir = _setup_fixture(tmp_path)
    host.mutate_on_target_start = True
    now = 1000
    monkeypatch.setattr(broker.time, "time", lambda: now)

    def interrupted(**kwargs):
        assert store.read()["acceptance_attempts"] == 1
        raise KeyboardInterrupt

    def engine(acceptance):
        return BrokerOtaEngine(
            host=host, store=BrokerStateStore(store.root), policy=_FakePolicy(), broker_data_dir=data_dir,
            expected_broker_owner=None, volatile_run_dir=run_dir,
            acceptance_fn=acceptance, credentials_loader=_dummy_creds, require_root=False,
        )

    assert engine(interrupted).prepare(target, baseline, tar_path, max_acceptance_attempts=2)["phase"] == B3
    with pytest.raises(KeyboardInterrupt):
        engine(interrupted).install(
            authorization_id="N3W_T1_CORE_UPDATER_BROKER_INTERRUPTED_EVIDENCE",
            confirmation=APPLY_CONFIRMATION_V2,
        )
    assert store.read()["acceptance_attempts"] == 1
    assert store.read()["last_acceptance_report"]["failed_checks"] == ["broker_target_collection_interrupted"]

    recovered = engine(lambda **kwargs: {
        "verdict": "EVIDENCE_UNAVAILABLE", "failed_checks": ["mqtt_missing"], "checks": {},
    })
    assert recovered.advance_or_recover(pending_only=True)["phase"] == B8
    now = store.read()["acceptance_next_attempt_at_unix"]
    result = recovered.advance_or_recover(pending_only=True)
    assert result["phase"] == B10B
    assert result["error_code"] == "broker_target_evidence_budget_exhausted"
    assert result["acceptance_attempts"] == 2
    assert result["acceptance_verdict"] == "EVIDENCE_UNAVAILABLE"
    assert host.quiesce_calls == host.activate_calls == 2
    assert not (data_dir / "target-canary.txt").exists()


def test_broker_cli_and_recovery_startup_entrypoints_are_wired(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    store = BrokerStateStore(tmp_path / "state")
    monkeypatch.setattr(updater_cli, "BrokerOtaEngine", lambda host=None: BrokerOtaEngine(store=store, require_root=False))
    assert updater_cli.main(["broker-status"]) == 0
    assert updater_cli.main(["broker-check-start"]) == 0
    assert updater_cli.main(["broker-check-cert-lifecycle"]) == 0

    import n3w_t1_core_updater_broker as broker_mod
    monkeypatch.setattr(
        broker_mod,
        "BrokerOtaEngine",
        lambda host=None, store=None: BrokerOtaEngine(store=BrokerStateStore(tmp_path / "state"), require_root=False),
    )
    assert slot_entry.recovery_cli(["--check-broker-start"]) == 0
    assert slot_entry.recovery_cli(["--check-broker-cert-lifecycle"]) == 0


@pytest.mark.parametrize("argv", [[], ["--resume-pending"]], ids=["startup", "retry"])
@pytest.mark.parametrize("committed", [False, True], ids=["both-absent", "broker-terminal"])
def test_bota092_cli_no_work_is_nonmutating(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str],
    argv: list[str], committed: bool,
) -> None:
    import n3w_t1_core_updater_broker as broker_mod
    from n3w_t1_core_updater_ha_usb_state import HaUsbStateStore

    host, store, data_dir, target, baseline, tar_path, run_dir = _setup_fixture(tmp_path)
    engine = BrokerOtaEngine(
        host=host, store=store, policy=_FakePolicy(), broker_data_dir=data_dir,
        expected_broker_owner=None, volatile_run_dir=run_dir,
        acceptance_fn=_pass_acceptance, credentials_loader=_dummy_creds, require_root=False,
    )
    if committed:
        assert engine.prepare(target, baseline, tar_path)["phase"] == B3
        assert engine.install(
            authorization_id="N3W_T1_CORE_UPDATER_BROKER_BOTA092",
            confirmation=APPLY_CONFIRMATION_V2,
        )["phase"] == B10A
    before = store.path.read_bytes() if committed else None
    before_counts = (host.quiesce_calls, host.activate_calls)
    ha_store = HaUsbStateStore(store.root)
    assert not ha_store.path.exists()
    monkeypatch.setattr(recovery_startup, "HaUsbStateStore", lambda: ha_store)
    monkeypatch.setattr(recovery_startup, "LocalHaPredecessorRuntime", lambda: host)
    calls = []

    def bind_engine(host=None, store=None):
        assert store.root == ha_store.root
        calls.append(True)
        return engine

    monkeypatch.setattr(broker_mod, "BrokerOtaEngine", bind_engine)
    assert slot_entry.recovery_cli(argv) == 0
    assert calls == [True]
    assert (store.path.read_bytes() if store.path.exists() else None) == before
    assert not ha_store.path.exists()
    assert (host.quiesce_calls, host.activate_calls) == before_counts
    output = capsys.readouterr().out
    if not argv:
        assert json.loads(output)["status"] == "NO_PRE_CUTOVER_RECOVERY"
    else:
        assert output == ""


@pytest.mark.parametrize(
    "ha_status, recovery_status, expected_dispatch",
    [
        ("ACTIVE", "RECOVERING", False),
        ("ACTIVE", "NO_PRE_CUTOVER_RECOVERY", False),
        ("FAILED_EMERGENCY", "NO_PRE_CUTOVER_RECOVERY", False),
        ("COMMITTED", "NO_PRE_CUTOVER_RECOVERY", True),
        ("ROLLED_BACK", "NO_PRE_CUTOVER_RECOVERY", True),
        ("ACTIVE", "ROLLED_BACK", False),
    ],
)
def test_bota092_startup_preserves_ha_priority(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
    ha_status: str, recovery_status: str, expected_dispatch: bool,
) -> None:
    import n3w_t1_core_updater_broker as broker_mod
    from n3w_t1_core_updater_ha_usb_state import HaUsbStateStore

    ha_store = HaUsbStateStore(tmp_path / "state")
    monkeypatch.setattr(ha_store, "read", lambda: {"status": ha_status})
    monkeypatch.setattr(recovery_startup, "HaUsbStateStore", lambda: ha_store)
    monkeypatch.setattr(recovery_startup, "LocalHaPredecessorRuntime", lambda: object())
    monkeypatch.setattr(recovery_startup, "resume_host_recovery", lambda *a, **kw: recovery_status)
    calls = []

    class NoWorkEngine:
        def advance_or_recover(self, *, pending_only=False):
            assert pending_only is False
            calls.append(True)
            return {"status": "NO_PENDING_RECOVERY"}

    monkeypatch.setattr(broker_mod, "BrokerOtaEngine", lambda **kw: NoWorkEngine())
    assert slot_entry.recovery_cli([]) == 0
    assert calls == ([True] if expected_dispatch else [])



@pytest.mark.parametrize("argv", [[], ["--resume-pending"]], ids=["startup", "retry"])
@pytest.mark.parametrize("system_state, failed_unit, expected_ok", [
    ("starting", "", True),
    ("starting", "n3wfc4-services-activation.service", False),
    ("stopping", "", False),
    ("maintenance", "", False),
    ("running", "", True),
    ("degraded", "", True),
])
def test_bota092_broker_recovery_boot_health_gate(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str],
    argv: list[str], system_state: str, failed_unit: str, expected_ok: bool,
) -> None:
    import subprocess
    import n3w_t1_core_updater_broker as broker_mod
    import n3w_t1_core_updater_host as hostmod
    from n3w_t1_core_updater_common import UpdaterError
    from n3w_t1_core_updater_ha_usb_state import HaUsbStateStore

    ha_store = HaUsbStateStore(tmp_path / "state")
    monkeypatch.setattr(recovery_startup, "HaUsbStateStore", lambda: ha_store)
    assert not ha_store.path.exists()

    def run(self, args, *, timeout=60, check=True):
        args = tuple(args)
        if args == ("systemctl", "is-system-running"):
            return subprocess.CompletedProcess(args, 0 if system_state == "running" else 1,
                                               (system_state + "\n").encode(), b"")
        if args == ("systemctl", "--failed", "--no-legend", "--plain"):
            output = (failed_unit + " loaded failed failed\n").encode() if failed_unit else b""
            return subprocess.CompletedProcess(args, 0, output, b"")
        raise AssertionError(args)

    def systemctl(self, action, unit):
        if action == "is-active":
            return "inactive" if unit == hostmod.CERT_LIFECYCLE_UNIT else "active"
        assert action == "is-enabled"
        return "enabled"

    monkeypatch.setattr(hostmod.LocalHost, "_run", run)
    monkeypatch.setattr(hostmod.LocalHost, "_systemctl", systemctl)
    if system_state == "starting":
        with pytest.raises(UpdaterError, match="system_state_not_acceptable"):
            hostmod.LocalHost()._system_health_v2()

    class HealthCheckingBrokerEngine:
        def __init__(self, *, host, store):
            self.host = host
            assert store.root == ha_store.root

        def advance_or_recover(self, *, pending_only=False):
            assert pending_only == bool(argv)
            result = self.host._system_health_v2()
            assert result["system_state"] == system_state
            return {"status": "ROLLED_BACK"}

    monkeypatch.setattr(broker_mod, "BrokerOtaEngine", HealthCheckingBrokerEngine)
    rc = slot_entry.recovery_cli(argv)
    captured = capsys.readouterr()
    assert rc == (0 if expected_ok else 1)
    assert json.loads(captured.out)["status"] == (
        "BROKER_ROLLED_BACK" if expected_ok else "RECOVERY_STARTUP_NEEDS_REVIEW"
    )
    if system_state in {"stopping", "maintenance"}:
        assert json.loads(captured.err)["failure_reason"] == "system_state_not_acceptable"


def test_broker_localhost_legacy_static_converge_rewrite_and_restore(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    import n3w_t1_core_updater_host as hostmod
    from n3w_t1_core_updater_v2_common import (
        BROKER_DYNAMIC_IMAGE_VALUE,
        converge_broker_compose,
        converge_broker_env,
        restore_broker_compose,
        restore_broker_env,
    )

    compose_path = tmp_path / "docker-compose.yml"
    env_path = tmp_path / "docker-compose.env"
    original_compose = (
        "name: n3wfc4\n"
        "services:\n"
        "  broker:\n"
        f"    image: {PRED_IMAGE}\n"
        "    pull_policy: never\n"
        "  manager:\n"
        '    image: "${GH_MANAGER_IMAGE:?GH_MANAGER_IMAGE required}"\n'
        "  homeassistant:\n"
        '    image: "${GH_HOMEASSISTANT_IMAGE:?GH_HOMEASSISTANT_IMAGE required}"\n'
    ).encode("utf-8")
    original_env = (
        f"GH_MANAGER_IMAGE={MGR_IMAGE}\n"
        f"GH_HOMEASSISTANT_IMAGE={HA_IMAGE}\n"
    ).encode("utf-8")
    compose_path.write_bytes(original_compose)
    env_path.write_bytes(original_env)

    # Pure helper round-trip
    conv_compose = converge_broker_compose(original_compose, PRED_IMAGE)
    assert BROKER_DYNAMIC_IMAGE_VALUE.encode("utf-8") in conv_compose
    conv_env = converge_broker_env(original_env, PRED_IMAGE, TARGET_IMAGE)
    assert f"GH_BROKER_IMAGE={TARGET_IMAGE}\n".encode("utf-8") in conv_env
    assert restore_broker_compose(conv_compose, PRED_IMAGE) == original_compose
    assert restore_broker_env(conv_env, PRED_IMAGE, TARGET_IMAGE) == original_env

    # Full LocalHost atomic rewrite + rollback restore
    monkeypatch.setattr(hostmod, "COMPOSE", compose_path)
    monkeypatch.setattr(hostmod, "COMPOSE_ENV", env_path)
    host = hostmod.LocalHost()
    state = {"mode": "legacy_static", "binding": PRED_IMAGE}

    def fake_modes() -> dict[str, str]:
        return {"manager": "dynamic", "homeassistant": "dynamic", "broker": state["mode"]}

    def fake_render() -> dict[str, Any]:
        raw_c = compose_path.read_text(encoding="utf-8")
        raw_e = env_path.read_text(encoding="utf-8")
        if "GH_BROKER_IMAGE" in raw_c:
            val = next(
                ln.split("=", 1)[1]
                for ln in raw_e.splitlines()
                if ln.startswith("GH_BROKER_IMAGE=")
            )
            state["mode"] = "dynamic"
            state["binding"] = val
        else:
            val = next(
                ln.split(":", 1)[1].strip()
                for ln in raw_c.splitlines()
                if ln.strip().startswith("image:") and "mosquitto" in ln
            )
            state["mode"] = "legacy_static"
            state["binding"] = val
        return {"services": {"broker": {"image": val}}}

    monkeypatch.setattr(host, "image_binding_modes_v2", fake_modes)
    monkeypatch.setattr(host, "render_compose", fake_render)

    host.assert_component_upgradeable("broker")
    host.rewrite_component_image("broker", PRED_IMAGE, TARGET_IMAGE)
    assert fake_render()["services"]["broker"]["image"] == TARGET_IMAGE
    assert state["mode"] == "dynamic"
    assert f"GH_BROKER_IMAGE={TARGET_IMAGE}" in env_path.read_text(encoding="utf-8")
    assert BROKER_DYNAMIC_IMAGE_VALUE in compose_path.read_text(encoding="utf-8")

    # Restore back to exact legacy_static bytes
    host.restore_component_binding("broker", TARGET_IMAGE, PRED_IMAGE, "legacy_static")
    assert compose_path.read_bytes() == original_compose
    assert env_path.read_bytes() == original_env
    assert fake_render()["services"]["broker"]["image"] == PRED_IMAGE
    assert state["mode"] == "legacy_static"


def test_broker_engine_legacy_static_commit_and_rollback(tmp_path: Path) -> None:
    class _LegacyStaticBrokerHost(_FakeBrokerHost):
        def __init__(self, data_dir: Path) -> None:
            super().__init__(data_dir)
            self.binding_mode = "legacy_static"
            self.restore_calls: list[tuple[str, str, str, str]] = []

        def observe_v2(self) -> dict[str, Any]:
            snap = super().observe_v2()
            snap["image_binding_modes"]["broker"] = self.binding_mode
            return snap

        def observe_state_v2(self) -> dict[str, Any]:
            obs = super().observe_state_v2()
            obs["image_binding_modes"]["broker"] = self.binding_mode
            return obs

        def rewrite_component_image(self, component: str, expected: str, replacement: str) -> str:
            assert component == "broker"
            if self.binding_mode == "legacy_static":
                self.binding_mode = "dynamic"
            return super().rewrite_component_image(component, expected, replacement)

        def restore_component_binding(
            self,
            component: str,
            expected_current: str,
            predecessor: str,
            predecessor_mode: str,
        ) -> None:
            self.restore_calls.append(
                (component, expected_current, predecessor, predecessor_mode)
            )
            self.binding = predecessor
            self.binding_mode = predecessor_mode

    # 1. Happy path commit from legacy_static -> dynamic
    host1, store1, data1, target1, baseline1, tar1, run1 = _setup_fixture(tmp_path / "commit")
    lhost1 = _LegacyStaticBrokerHost(data1)
    baseline1 = UpgradeBaseline(
        stack_images=baseline1.stack_images,
        image_binding_modes={**baseline1.image_binding_modes, "broker": "legacy_static"},
        platforms=baseline1.platforms,
        runtime_contract_sha256=baseline1.runtime_contract_sha256,
        a1_hard_authority=baseline1.a1_hard_authority,
        a1_classification_sha256=baseline1.a1_classification_sha256,
    )
    eng1 = BrokerOtaEngine(
        host=lhost1, store=store1, policy=_FakePolicy(), broker_data_dir=data1,
        expected_broker_owner=None, volatile_run_dir=run1,
        acceptance_fn=_pass_acceptance, credentials_loader=_dummy_creds, require_root=False,
    )
    assert eng1.prepare(target1, baseline1, tar1)["phase"] == B3
    tx1 = store1.read()
    assert tx1 is not None and tx1["predecessor_binding_mode"] == "legacy_static"
    auth_id = "N3W_T1_CORE_UPDATER_BROKER_LEGACY_STATIC_TEST"
    res1 = eng1.install(authorization_id=auth_id, confirmation=APPLY_CONFIRMATION_V2)
    assert res1["phase"] == B10A
    assert res1["status"] == "COMMITTED"
    assert lhost1.binding == TARGET_IMAGE
    assert lhost1.binding_mode == "dynamic"

    # 2. Failed acceptance rollback restores legacy_static cleanly
    host2, store2, data2, target2, baseline2, tar2, run2 = _setup_fixture(tmp_path / "rollback")
    lhost2 = _LegacyStaticBrokerHost(data2)
    lhost2.mutate_on_target_start = True
    baseline2 = UpgradeBaseline(
        stack_images=baseline2.stack_images,
        image_binding_modes={**baseline2.image_binding_modes, "broker": "legacy_static"},
        platforms=baseline2.platforms,
        runtime_contract_sha256=baseline2.runtime_contract_sha256,
        a1_hard_authority=baseline2.a1_hard_authority,
        a1_classification_sha256=baseline2.a1_classification_sha256,
    )
    eng2 = BrokerOtaEngine(
        host=lhost2, store=store2, policy=_FakePolicy(), broker_data_dir=data2,
        expected_broker_owner=None, volatile_run_dir=run2,
        acceptance_fn=_fail_acceptance, credentials_loader=_dummy_creds, require_root=False,
    )
    assert eng2.prepare(target2, baseline2, tar2)["phase"] == B3
    res2 = eng2.install(authorization_id=auth_id, confirmation=APPLY_CONFIRMATION_V2)
    assert res2["phase"] == B10B
    assert res2["status"] == "ROLLED_BACK"
    assert lhost2.binding == PRED_IMAGE
    assert lhost2.binding_mode == "legacy_static"
    assert lhost2.restore_calls == [("broker", TARGET_IMAGE, PRED_IMAGE, "legacy_static")]


def test_recovery_systemd_units_and_deploy_manifest_cover_fresh_broker_devices() -> None:
    import n3w_t1_core_updater_ha_recovery_deploy as deploy

    repo_root = Path(__file__).resolve().parents[2]
    for unit_name in (
        "n3w-t1-ha-recovery-startup.service",
        "n3w-t1-ha-recovery-retry.service",
    ):
        text = (repo_root / "infra/n3w-t1/systemd" / unit_name).read_text(encoding="utf-8")
        lines = [line.strip() for line in text.splitlines()]
        assert (
            "ConditionPathExists=|/var/lib/n3w-t1-core-updater/homeassistant-usb-upgrade.json"
            in lines
        )
        assert (
            "ConditionPathExists=|/var/lib/n3w-t1-core-updater/broker-upgrade.json"
            in lines
        )
    assert deploy.BROKER_ACTIVATION_GUARD in deploy.DESTINATIONS
    assert deploy.BROKER_CERT_LIFECYCLE_GUARD in deploy.DESTINATIONS
    assert deploy.BROKER_ACTIVATION_GUARD in deploy.GUARDS
    assert deploy.BROKER_CERT_LIFECYCLE_GUARD in deploy.GUARDS


@pytest.mark.parametrize("stopped", [False, True])
def test_b4_recovery_verifies_predecessor_before_finishing(tmp_path, stopped):
    host, store, data, target, baseline, archive, run_dir = _setup_fixture(tmp_path)
    engine = BrokerOtaEngine(
        host=host, store=store, policy=_FakePolicy(), broker_data_dir=data,
        expected_broker_owner=None, volatile_run_dir=run_dir,
        acceptance_fn=_pass_acceptance, credentials_loader=_dummy_creds, require_root=False,
    )
    assert engine.prepare(target, baseline, archive)["phase"] == B3
    _accepted_install(store)
    host.running = host.broker_running = not stopped

    result = engine.advance_or_recover(pending_only=True)

    assert result["phase"] == B10B
    assert result["status"] == "ROLLED_BACK"
    assert result["error_code"] == "broker_revalidation_interrupted"
    assert result["predecessor_health"] == {"verdict": "PASS", "reason": None}
    assert store.read()["predecessor_monitoring_method"] == NATURAL_MONITORING_METHOD
    assert host.running and host.broker_running
    assert host.activate_calls == int(stopped)
    assert host.quiesce_calls == 0


@pytest.mark.parametrize(("fault", "verdict", "reason"), [
    ("broker", "PROVEN_FAIL", "broker_predecessor_runtime_drift"),
    ("manager", "PROVEN_FAIL", "broker_predecessor_peer_runtime_drift"),
    ("http_503", "EVIDENCE_UNAVAILABLE", "broker_predecessor_health_unavailable"),
    ("observation", "EVIDENCE_UNAVAILABLE", "broker_predecessor_observation_unavailable"),
    ("monitoring", "EVIDENCE_UNAVAILABLE", "broker_predecessor_monitoring_unavailable"),
])
def test_b4_recovery_keeps_unverified_predecessor_open(tmp_path, monkeypatch, fault, verdict, reason):
    host, store, data, target, baseline, archive, run_dir = _setup_fixture(tmp_path)

    def new_engine():
        return BrokerOtaEngine(
            host=host, store=BrokerStateStore(store.root), policy=_FakePolicy(), broker_data_dir=data,
            expected_broker_owner=None, volatile_run_dir=run_dir,
            acceptance_fn=_pass_acceptance, credentials_loader=_dummy_creds, require_root=False,
        )

    assert new_engine().prepare(target, baseline, archive)["phase"] == B3
    tx = _accepted_install(store)
    tx["monitoring_baseline"] = {"method": NATURAL_MONITORING_METHOD, "sha256": "4" * 64}
    store.write(tx)
    observation = host.observe_state_v2
    fault_active = True
    monitoring_calls = []

    def observe():
        if fault_active and fault == "observation":
            raise OSError("synthetic temporary observation failure")
        observed = observation()
        if fault_active and fault in {"broker", "manager"}:
            observed["snapshot"]["runtime"][fault]["image_id"] = "sha256:" + "7" * 64
        if fault_active and fault == "http_503":
            observed["health_state"] = "CONVERGING"
            observed["snapshot"]["homeassistant_http_status"] = 503
        return observed

    def monitoring(snapshot, *, self_test=False):
        monitoring_calls.append(self_test)
        return None if fault_active and fault == "monitoring" else "5" * 64

    monkeypatch.setattr(host, "observe_state_v2", observe)
    monkeypatch.setattr(host, "observe_broker_monitoring", monitoring)
    data_bytes = (data / DYNSEC_FILENAME).read_bytes()

    for _ in range(2):
        pending = new_engine().advance_or_recover(pending_only=True)
        assert (pending["phase"], pending["status"], pending["recovery_required"]) == (B9, "RECOVERING", True)
        assert pending["predecessor_health"] == {"verdict": verdict, "reason": reason}

    assert monitoring_calls == ([False, False] if fault == "monitoring" else [])
    fault_active = False
    finished = new_engine().advance_or_recover(pending_only=True)
    assert (finished["phase"], finished["recovery_required"]) == (B10B, False)
    assert finished["predecessor_health"] == {"verdict": "PASS", "reason": None}
    assert store.read()["authorization_id_sha256"] == tx["authorization_id_sha256"]
    assert store.read()["authorization_consumed"] is True
    assert monitoring_calls[-1:] == [False]
    assert host.quiesce_calls == host.activate_calls == 0
    assert (data / DYNSEC_FILENAME).read_bytes() == data_bytes


@pytest.mark.parametrize("has_natural_receipt", [False, True])
def test_b4_recovery_reuses_qualified_monitoring_with_natural_priority(tmp_path, monkeypatch, has_natural_receipt):
    host, store, data, target, baseline, archive, run_dir = _setup_fixture(tmp_path)
    engine = BrokerOtaEngine(
        host=host, store=store, policy=_FakePolicy(), broker_data_dir=data,
        expected_broker_owner=None, volatile_run_dir=run_dir,
        acceptance_fn=_pass_acceptance, credentials_loader=_dummy_creds, require_root=False,
    )
    assert engine.prepare(target, baseline, archive)["phase"] == B3
    tx = _accepted_install(store)
    tx["monitoring_baseline"] = {"method": SELF_TEST_MONITORING_METHOD, "sha256": "4" * 64}
    store.write(tx)
    monitoring_calls = []

    def monitoring(snapshot, *, self_test=False):
        monitoring_calls.append(self_test)
        return "5" * 64 if has_natural_receipt or self_test else None

    monkeypatch.setattr(host, "observe_broker_monitoring", monitoring)
    assert engine.advance_or_recover(pending_only=True)["phase"] == B10B
    assert monitoring_calls == ([False] if has_natural_receipt else [False, True])
    method = NATURAL_MONITORING_METHOD if has_natural_receipt else SELF_TEST_MONITORING_METHOD
    assert store.read()["predecessor_monitoring_method"] == method
    assert host.quiesce_calls == host.activate_calls == 0


def test_broker_does_not_recover_an_install_without_persisted_acceptance(tmp_path):
    host, store, _, target, baseline, tar_path, _ = _setup_fixture(tmp_path)
    engine = BrokerOtaEngine(host=host, store=store, policy=_FakePolicy(), require_root=False)
    assert engine.prepare(target, baseline, tar_path)["phase"] == B3
    tx = store.read()
    tx.update(phase=B4, authorization_claimed=True, authorization_consumed=True)
    store.write(tx)
    before = store.path.read_bytes()
    with pytest.raises(UpdaterV2Error, match="broker_install_acceptance_unproven"):
        engine.advance_or_recover()
    assert engine.status()["install_accepted"] is False
    assert store.path.read_bytes() == before
    assert host.quiesce_calls == host.activate_calls == 0


def test_b9_legacy_static_reentry_recovers_half_written_compose_env_drift(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from n3w_t1_core_updater_common import UpdaterError
    import n3w_t1_core_updater_host as host_mod

    # 1. Real LocalHost.restore_component_binding handles half-written state:
    #    docker-compose.yml already restored to static PRED_IMAGE, .env still holds GH_BROKER_IMAGE=TARGET_IMAGE
    compose_path = tmp_path / "docker-compose.yml"
    env_path = tmp_path / ".env"
    compose_path.write_text(
        f"services:\n  broker:\n    image: {PRED_IMAGE}\n",
        encoding="utf-8",
    )
    env_path.write_text(
        f"GH_MANAGER_IMAGE=local/greenhouse-manager:fresh-111111111111\n"
        f"GH_BROKER_IMAGE={TARGET_IMAGE}\n",
        encoding="utf-8",
    )
    monkeypatch.setattr(host_mod, "COMPOSE", compose_path)
    monkeypatch.setattr(host_mod, "COMPOSE_ENV", env_path)
    real_host = host_mod.LocalHost()
    monkeypatch.setattr(
        real_host,
        "render_compose",
        lambda: {"services": {"broker": {"image": PRED_IMAGE}}},
    )
    real_host.restore_component_binding("broker", TARGET_IMAGE, PRED_IMAGE, "legacy_static")
    assert f"GH_BROKER_IMAGE=" not in env_path.read_text(encoding="utf-8")
    assert PRED_IMAGE in compose_path.read_text(encoding="utf-8")

    # 2. Engine B9 re-entry tolerates broker_compose_env_image_drift and completes rollback
    class _HalfWrittenLegacyHost(_FakeBrokerHost):
        def __init__(self, data_dir: Path) -> None:
            super().__init__(data_dir)
            self.half_written = True
            self.binding_mode = "legacy_static"

        def component_binding_v2(self, component: str) -> str:
            if component == "broker" and self.half_written:
                raise UpdaterError("broker_compose_env_image_drift")
            return super().component_binding_v2(component)

        def restore_component_binding(
            self,
            component: str,
            expected_current: str,
            predecessor: str,
            predecessor_mode: str,
        ) -> None:
            assert component == "broker" and predecessor_mode == "legacy_static"
            self.half_written = False
            self.binding = predecessor

        def observe_v2(self) -> dict[str, Any]:
            snap = super().observe_v2()
            snap["image_binding_modes"]["broker"] = self.binding_mode
            return snap

        def observe_state_v2(self) -> dict[str, Any]:
            obs = super().observe_state_v2()
            obs["image_binding_modes"]["broker"] = self.binding_mode
            return obs

    host, store, data_dir, target, baseline, tar_path, run_dir = _setup_fixture(tmp_path / "eng")
    hhost = _HalfWrittenLegacyHost(data_dir)
    hhost.half_written = False
    baseline = UpgradeBaseline(
        stack_images=baseline.stack_images,
        image_binding_modes={**baseline.image_binding_modes, "broker": "legacy_static"},
        platforms=baseline.platforms,
        runtime_contract_sha256=baseline.runtime_contract_sha256,
        a1_hard_authority=baseline.a1_hard_authority,
        a1_classification_sha256=baseline.a1_classification_sha256,
    )
    engine = BrokerOtaEngine(
        host=hhost, store=store, policy=_FakePolicy(), broker_data_dir=data_dir,
        expected_broker_owner=None, volatile_run_dir=run_dir,
        acceptance_fn=_pass_acceptance, credentials_loader=_dummy_creds, require_root=False,
    )
    assert engine.prepare(target, baseline, tar_path)["phase"] == B3
    tx = _accepted_install(store)
    tx["phase"] = B5
    tx["recovery_required"] = True
    store.write(tx)
    tx["phase"] = B9
    tx["status"] = "RECOVERING"
    tx["rollback_step"] = "RESTORING_PREDECESSOR_BINDING"
    store.write(tx)

    # Now simulate crash between compose write and .env write!
    hhost.half_written = True
    hhost.broker_running = False
    hhost.running = False

    res = engine.advance_or_recover(pending_only=True)
    assert res["phase"] == B10B
    assert res["status"] == "ROLLED_BACK"
    assert hhost.half_written is False
    assert hhost.binding == PRED_IMAGE
    assert hhost.broker_running is True and hhost.running is True




def test_broker_keeps_durable_commit_when_operation_result_fails(tmp_path, monkeypatch):
    host, store, data_dir, target, baseline, tar_path, run_dir = _setup_fixture(tmp_path)
    engine = BrokerOtaEngine(
        host=host, store=store, policy=_FakePolicy(), broker_data_dir=data_dir,
        expected_broker_owner=None, volatile_run_dir=run_dir, acceptance_fn=_pass_acceptance,
        credentials_loader=_dummy_creds, require_root=False,
    )
    engine.prepare(target, baseline, tar_path)
    public_result = engine._public_result

    def interrupted_result(operation, document):
        if operation == "install" and document["status"] == "COMMITTED":
            raise OSError("response unavailable")
        return public_result(operation, document)

    monkeypatch.setattr(engine, "_public_result", interrupted_result)
    with pytest.raises(OSError, match="response unavailable"):
        engine.install(
            authorization_id="N3W_T1_CORE_UPDATER_BROKER_COMMIT_TEST",
            confirmation=APPLY_CONFIRMATION_V2,
        )
    before = store.path.read_bytes()
    assert engine.advance_or_recover()["status"] == "NO_PENDING_RECOVERY"
    assert store.path.read_bytes() == before
    assert store.read()["status"] == "COMMITTED"
    assert host.binding == TARGET_IMAGE
    assert host.quiesce_calls == host.activate_calls == 1


@pytest.fixture
def guarded_broker_start(tmp_path):
    host, store, data_dir, target, baseline, tar_path, run_dir = _setup_fixture(tmp_path)
    engine = BrokerOtaEngine(
        host=host, store=store, policy=_FakePolicy(), broker_data_dir=data_dir,
        expected_broker_owner=None, volatile_run_dir=run_dir, require_root=False,
    )
    engine.prepare(target, baseline, tar_path)
    document = _accepted_install(store)
    for phase in (B5, B6, B7):
        document["phase"] = phase
        document["target_writes_possible"] = phase == B7
        store.write(document)
    host.binding = TARGET_IMAGE
    return host, engine, document


def test_broker_live_permit_requires_matching_binding_image_and_transaction(guarded_broker_start):
    host, engine, document = guarded_broker_start
    with engine._controlled_broker_start_window({**document, "transaction_id_sha256": "9" * 64}):
        assert engine.check_broker_start() is False

    with engine._controlled_broker_start_window(document):
        host.binding = PRED_IMAGE
        assert engine.check_broker_start() is False
        host.binding = TARGET_IMAGE
        host.images[TARGET_IMAGE] = "sha256:" + "a" * 64
        assert engine.check_broker_start() is False
        host.images[TARGET_IMAGE] = TARGET_ID
        assert engine.check_broker_start() is True
        assert engine.check_broker_start() is False


def test_broker_and_application_have_independent_one_shot_permits(guarded_broker_start):
    _, engine, document = guarded_broker_start
    with engine._controlled_broker_start_window(document):
        assert not engine.check_broker_start(application=True)
        with engine._controlled_broker_start_window(document, application=True):
            assert engine.check_broker_start()
            assert not engine.check_broker_start()
            assert engine.check_broker_start(application=True)
            assert not engine.check_broker_start(application=True)
    assert not engine.check_broker_start(application=True)


def test_broker_and_application_exec_conditions_consume_separate_permits(guarded_broker_start, monkeypatch):
    import n3w_t1_core_updater_broker as broker
    import n3w_t1_core_updater_manager_data as manager
    from n3w_t1_core_updater_ha_usb_state import HaUsbStateStore

    host, engine, document = guarded_broker_start
    monkeypatch.setattr(recovery_startup, "HaUsbStateStore", lambda: HaUsbStateStore(engine.store.root))
    monkeypatch.setattr(recovery_startup, "LocalHaPredecessorRuntime", lambda: host)
    monkeypatch.setattr(broker, "BrokerOtaEngine", lambda **_: engine)
    monkeypatch.setattr(manager, "check_manager_start", lambda *_: True)
    monkeypatch.setattr(recovery_startup, "check_application_start", lambda *_: 0)

    with engine._controlled_broker_start_window(document), engine._controlled_broker_start_window(
        document, application=True
    ):
        assert recovery_startup.main(broker_condition=True) == 0
        assert recovery_startup.main(application_condition=True) == 0
        assert recovery_startup.main(application_condition=True) == 1


def test_broker_sigkill_leaves_a_file_without_start_authority(guarded_broker_start):
    import multiprocessing
    import signal

    _, engine, document = guarded_broker_start
    context = multiprocessing.get_context("fork")
    ready = context.Event()

    def hold():
        with engine._controlled_broker_start_window(document):
            ready.set()
            signal.pause()

    process = context.Process(target=hold)
    process.start()
    try:
        assert ready.wait(5)
        assert engine._start_token_path.is_file()
        process.kill()
        process.join(5)
        assert process.exitcode == -signal.SIGKILL
        assert engine._start_token_path.is_file()
        assert engine.check_broker_start() is False
        with engine._controlled_broker_start_window(document):
            assert engine.check_broker_start() is True
    finally:
        if process.is_alive():
            process.kill()
            process.join(5)
