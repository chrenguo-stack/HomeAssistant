from __future__ import annotations

import json
import multiprocessing
import os
import signal
import sqlite3
import subprocess
import sys
from contextlib import closing
from pathlib import Path
from types import SimpleNamespace

import pytest

import n3w_t1_core_updater_slot_entry as slot_entry
import n3w_t1_core_updater_manager_data as data
import n3w_t1_core_updater_ha_recovery_startup as startup
import n3w_t1_core_updater_v2 as updater_module
from n3w_t1_core_updater_ha_usb_state import HaUsbStateStore
from n3w_t1_core_updater_v2_common import (
    APPLY_CONFIRMATION_V2,
    ROLLBACK_CONFIRMATION_V2,
    UpdaterV2Error,
    sha256_file,
)
from n3w_t1_core_updater_v2_state import V2StateStore
from test_n3w_t1_core_updater_a2 import FakeHost, FakePolicy, NEW, OLD, baseline, stub_release_admission, target


class Interrupted(BaseException):
    pass


def _create_uncheckpointed_database(database: Path) -> None:
    script = """
import os, sqlite3, sys
db = sqlite3.connect(sys.argv[1])
db.execute("PRAGMA journal_mode=WAL")
db.execute("PRAGMA wal_autocheckpoint=0")
db.execute("CREATE TABLE readings (value TEXT)")
db.execute("INSERT INTO readings VALUES ('predecessor')")
db.commit()
os._exit(0)
"""
    subprocess.run([sys.executable, "-c", script, str(database)], check=True)
    assert database.with_name(database.name + "-wal").is_file()
    assert database.with_name(database.name + "-shm").is_file()


def _tree_bytes(roots):
    return {
        (role, path.relative_to(root)): path.read_bytes()
        for role, root in roots.items() for path in root.rglob("*") if path.is_file()
    }


@pytest.fixture
def install(tmp_path, monkeypatch):
    store = V2StateStore(tmp_path / "state")
    roots = {role: tmp_path / role for role in ("manager", "n3w")}
    for root in roots.values():
        root.mkdir(mode=0o700)
    _create_uncheckpointed_database(roots["manager"] / "manager-state.sqlite3")
    _create_uncheckpointed_database(roots["n3w"] / "replay.sqlite3")
    key = tmp_path / "fixture.key"
    key.write_bytes(b"x" * 32)
    key.chmod(0o600)
    provider = data.ManagerDataRecovery(store.root, roots, key=key)
    monkeypatch.setattr(updater_module, "os", SimpleNamespace(geteuid=lambda: 0))
    monkeypatch.setattr(updater_module, "LocalA1Policy", FakePolicy)
    monkeypatch.setattr(updater_module.MultiComponentCoreUpdater, "_recheck_install_admission", stub_release_admission)

    class Host(FakeHost):
        running = True
        fail_target = False
        target_starts = 0
        predecessor_starts = 0
        predecessor_ready = True
        boot_identity = "b" * 64

        def manager_data_recovery(self, state_root):
            assert state_root == store.root
            return provider

        def assert_manager_data_quiesced(self):
            assert not self.running

        def manager_recovery_boot_identity(self):
            return self.boot_identity

        def inspect_v2(self):
            if not self.predecessor_ready and self.predecessor_starts:
                raise UpdaterV2Error("mqtt_current_authentication_missing")
            return super().inspect_v2()

        def observe_manager_recovery_state(self):
            if not self.running:
                return self.observe_state_v2()
            snapshot = FakeHost.inspect_v2(self)
            return {
                "application_state": "running", "snapshot": snapshot,
                "image_bindings": snapshot["image_bindings"], "image_binding_modes": snapshot["image_binding_modes"],
            }

        def observe_state_v2(self):
            if self.running:
                return super().observe_state_v2()
            return {
                "application_state": "stopped",
                "image_bindings": dict(self.bindings),
                "image_binding_modes": {name: "dynamic" for name in self.bindings},
                "health_state": "NOT_RUNNING",
            }

        def quiesce_component(self, component):
            assert self.running
            self.running = False
            super().quiesce_component(component)

        def activate_component(self, component):
            tx = store.read()
            assert startup.main(application_condition=True) == 0
            assert startup.main(application_condition=True) == 1
            self.running = True
            super().activate_component(component)
            if self.bindings["manager"] == NEW["manager"]:
                self.target_starts += 1
                assert tx["manager_data"]["backups"].keys() == roots.keys()
                if self.fail_target:
                    for root in roots.values():
                        (root / "target-writes").write_bytes(b"new data")
                    raise UpdaterV2Error("injected_manager_target_failure")
            else:
                self.predecessor_starts += 1

    host = Host()
    monkeypatch.setattr(startup, "HaUsbStateStore", lambda: HaUsbStateStore(store.root))
    monkeypatch.setattr(startup, "LocalHaPredecessorRuntime", lambda: host)
    monkeypatch.setattr(startup, "LocalHost", lambda **kwargs: host)
    updater = updater_module.MultiComponentCoreUpdater(host, store, FakePolicy())
    archive = tmp_path / "manager.tar"
    archive.write_bytes(b"synthetic manager image")

    def apply():
        return updater.apply(
            target("manager", sha256_file(archive)), baseline(), archive,
            authorization_id="N3W_T1_CORE_UPDATER_MANAGER_TEST_01", confirmation=APPLY_CONFIRMATION_V2,
        )

    return SimpleNamespace(
        host=host, store=store, updater=updater, roots=roots, provider=provider, apply=apply,
    )


def test_verified_two_root_backups_are_persisted_before_target_start(install):
    before = _tree_bytes(install.roots)
    assert install.apply()["status"] == "PASS"
    tx = install.store.read()
    assert tx["status"] == "COMMITTED"
    assert tx["manager_data"]["target_writes_possible"]
    assert install.host.target_starts == 1
    assert _tree_bytes(install.roots) == before
    capacity = tx["manager_data"]["capacity"]
    assert {row["operation"] for row in capacity} == {
        "backup", "restore_staging", "sqlite_verification", "restore_verification",
    }
    for role, receipt in tx["manager_data"]["backups"].items():
        row = next(item for item in capacity if item["operation"] == "backup" and item["role"] == role)
        assert row["actual_written_bytes"] == receipt["archive"]["archive_size_bytes"]
        assert row["available_bytes_after"] > 0



def test_manager_target_evidence_retries_from_the_timer_without_stopping_services(install, monkeypatch, capsys):
    now = [1000]
    monkeypatch.setattr(updater_module, "time", SimpleNamespace(time=lambda: now[0]))
    original_capture = FakePolicy.capture
    target_samples = []

    def capture(policy):
        if install.host.bindings["manager"] == NEW["manager"]:
            target_samples.append(now[0])
            if len(target_samples) == 1:
                raise OSError("target observation temporarily unavailable")
        return original_capture(policy)

    monkeypatch.setattr(FakePolicy, "capture", capture)
    pending = install.apply()
    assert pending["status"] == "TARGET_EVIDENCE_PENDING"
    tx = install.store.read()
    assert tx["authorization_consumed"] and tx["phase"] == "VERIFYING"
    assert install.host.running and install.host.bindings["manager"] == NEW["manager"]
    assert install.host.events.count("quiesce:manager") == 1

    assert slot_entry.recovery_cli(["--resume-pending"]) == 0
    assert json.loads(capsys.readouterr().out)["status"] == "MANAGER_TARGET_EVIDENCE_PENDING"
    assert target_samples == [1000]
    now[0] = tx["manager_data"]["target_acceptance"]["next_attempt_at_unix"]
    assert slot_entry.recovery_cli(["--resume-pending"]) == 0
    assert json.loads(capsys.readouterr().out)["status"] == "MANAGER_COMMITTED"
    assert install.store.read()["status"] == "COMMITTED"
    assert install.host.target_starts == 1 and install.host.predecessor_starts == 0
    assert install.host.events.count("quiesce:manager") == 1


def test_manager_target_missing_evidence_exhausts_one_persistent_budget(install, monkeypatch):
    now = [1000]
    monkeypatch.setattr(updater_module, "time", SimpleNamespace(time=lambda: now[0]))
    original_capture = FakePolicy.capture

    def capture(policy):
        if install.host.bindings["manager"] == NEW["manager"]:
            raise OSError("target observation temporarily unavailable")
        return original_capture(policy)

    monkeypatch.setattr(FakePolicy, "capture", capture)
    assert install.apply()["status"] == "TARGET_EVIDENCE_PENDING"
    for attempt in (2, 3):
        state = install.store.read()["manager_data"]["target_acceptance"]
        assert state["attempts"] == attempt - 1
        assert install.host.events.count("quiesce:manager") == 1
        now[0] = state["next_attempt_at_unix"]
        fresh = updater_module.MultiComponentCoreUpdater(install.host, V2StateStore(install.store.root))
        result = fresh.resume_manager_recovery()
        if attempt == 2:
            assert result["status"] == "TARGET_EVIDENCE_PENDING"
    assert result["transaction_status"] == "ROLLED_BACK"
    tx = install.store.read()
    assert tx["manager_data"]["target_acceptance"]["attempts"] == 3
    assert tx["apply_error_code"] == "manager_target_evidence_budget_exhausted"
    assert install.host.predecessor_starts == 1
    assert fresh.resume_manager_recovery() is None


def test_interruption_during_manager_target_sample_charges_the_attempt(install, monkeypatch):
    now = [1000]
    monkeypatch.setattr(updater_module, "time", SimpleNamespace(time=lambda: now[0]))
    original_capture = FakePolicy.capture
    samples = []

    def capture(policy):
        if install.host.bindings["manager"] == NEW["manager"]:
            samples.append(now[0])
            if len(samples) == 1:
                raise Interrupted
        return original_capture(policy)

    monkeypatch.setattr(FakePolicy, "capture", capture)
    with pytest.raises(Interrupted):
        install.apply()
    tx = install.store.read()
    acceptance = tx["manager_data"]["target_acceptance"]
    assert acceptance["attempts"] == 1
    assert acceptance["reason"] == "manager_target_collection_interrupted"
    assert tx["authorization_consumed"]
    fresh = updater_module.MultiComponentCoreUpdater(install.host, V2StateStore(install.store.root))
    assert fresh.resume_manager_recovery()["status"] == "TARGET_EVIDENCE_PENDING"
    now[0] = acceptance["next_attempt_at_unix"]
    assert fresh.resume_manager_recovery()["transaction_status"] == "COMMITTED"
    assert install.store.read()["manager_data"]["target_acceptance"]["attempts"] == 2
    assert install.host.events.count("quiesce:manager") == 1


def test_manager_proven_target_failure_rolls_back_on_first_attempt(install, monkeypatch):
    original_validate = FakePolicy.validate_post

    def validate(policy, component, before, after):
        if install.host.bindings["manager"] == NEW["manager"]:
            raise UpdaterV2Error("a1_schema_drift:manager")
        return original_validate(policy, component, before, after)

    monkeypatch.setattr(FakePolicy, "validate_post", validate)
    with pytest.raises(UpdaterV2Error, match="a1_schema_drift:manager"):
        install.apply()
    tx = install.store.read()
    assert tx["status"] == "ROLLED_BACK"
    report = tx["manager_data"]["target_acceptance"]
    assert report["attempts"] == 1 and report["verdict"] == "PROVEN_FAIL"
    assert install.host.target_starts == install.host.predecessor_starts == 1


def test_missing_loaded_guard_rejects_before_claim(install, monkeypatch):
    def unavailable():
        raise UpdaterV2Error("manager_recovery_guard_not_loaded")

    monkeypatch.setattr(install.host, "require_manager_recovery_guard", unavailable)
    with pytest.raises(UpdaterV2Error, match="manager_recovery_guard_not_loaded"):
        install.apply()
    assert install.store.read() is None
    assert install.host.events == ["release-guard"]


@pytest.mark.parametrize("operation", ["backup", "sqlite_verification", "restore_staging", "restore_verification"])
def test_capacity_shortfall_after_quiesce_resumes_predecessor(install, monkeypatch, operation):
    capacity = data._capacity

    def capacity_check(path, step, role, needed, record):
        if step == operation:
            with monkeypatch.context() as limited:
                limited.setattr(data, "_available_bytes", lambda _: 0)
                return capacity(path, step, role, needed, record)
        return capacity(path, step, role, needed, record)

    monkeypatch.setattr(data, "_capacity", capacity_check)
    previous = _tree_bytes(install.roots)
    with pytest.raises(UpdaterV2Error, match=f"manager_{operation}_space_insufficient"):
        install.apply()
    tx = install.store.read()
    assert tx["status"] == "ROLLED_BACK"
    assert tx["authorization_consumed"]
    assert not tx["manager_data"]["target_writes_possible"]
    assert any(row["operation"] == operation and not row["capacity_pass"] for row in tx["manager_data"]["capacity"])
    assert install.host.predecessor_starts == 1 and install.host.target_starts == 0
    assert install.host.events.count("quiesce:manager") == 1
    assert _tree_bytes(install.roots) == previous


@pytest.mark.parametrize("entry", ["manual", "boot", "timer"])
def test_process_interruption_during_backup_blocks_start_and_rolls_back_without_replay(
    install, monkeypatch, capsys, entry,
):
    create = data._ProtectedManagerRoot.create

    def interrupted(provider, *args):
        if provider.role == "n3w":
            raise Interrupted
        return create(provider, *args)

    monkeypatch.setattr(data._ProtectedManagerRoot, "create", interrupted)
    before = _tree_bytes(install.roots)
    with pytest.raises(Interrupted):
        install.apply()
    tx = install.store.read()
    assert tx["phase"] == "QUIESCED"
    assert "backups" not in tx["manager_data"]
    assert not data.check_manager_start(install.store.root, tx, install.host)
    if entry == "manual":
        assert install.updater.rollback(confirmation=ROLLBACK_CONFIRMATION_V2)["status"] == "PASS"
    else:
        command = ["--resume-pending"] if entry == "timer" else []
        with install.store.lock():
            assert slot_entry.recovery_cli(command) == 0
            assert capsys.readouterr().out == ""
            assert install.host.predecessor_starts == 0
        assert slot_entry.recovery_cli(command) == 0
        assert json.loads(capsys.readouterr().out)["transaction_status"] == "ROLLED_BACK"
    assert install.store.read()["status"] == "ROLLED_BACK"
    assert install.host.events.count("quiesce:manager") == 1
    assert install.host.predecessor_starts == 1 and install.host.target_starts == 0
    assert _tree_bytes(install.roots) == before


@pytest.mark.parametrize("interrupt", [False, True])
def test_failed_target_restores_both_roots_and_reconciles_exchange_interrupt(install, monkeypatch, interrupt):
    before = _tree_bytes(install.roots)
    install.host.fail_target = True
    if interrupt:
        exchange = data._exchange_directories

        def exchanged_then_killed(*args):
            exchange(*args)
            raise Interrupted

        with monkeypatch.context() as injected:
            injected.setattr(data, "_exchange_directories", exchanged_then_killed)
            with pytest.raises(Interrupted):
                install.apply()
        tx = install.store.read()
        assert tx["phase"] == "ROLLBACK_AUTHORIZED"
        assert tx["manager_data"]["restore"]["manager"]["step"] == "STAGED"
        assert not data.check_manager_start(install.store.root, tx, install.host)
        published_inode = install.roots["manager"].stat().st_ino
        assert install.updater.rollback(confirmation=ROLLBACK_CONFIRMATION_V2)["status"] == "PASS"
        assert install.roots["manager"].stat().st_ino == published_inode
    else:
        with pytest.raises(UpdaterV2Error, match="injected_manager_target_failure"):
            install.apply()
    tx = install.store.read()
    assert tx["status"] == "ROLLED_BACK"
    assert all(step["step"] == "PUBLISHED" for step in tx["manager_data"]["restore"].values())
    assert _tree_bytes(install.roots) == before
    assert install.host.bindings == OLD
    assert install.host.target_starts == install.host.predecessor_starts == 1
    for role, filename in (("manager", "manager-state.sqlite3"), ("n3w", "replay.sqlite3")):
        with closing(sqlite3.connect(install.roots[role] / filename)) as connection:
            assert connection.execute("SELECT value FROM readings").fetchall() == [("predecessor",)]


def test_changed_archive_prevents_starting_predecessor_on_target_data(install, monkeypatch):
    install.host.fail_target = True
    activate = install.host.activate_component

    def corrupt_archive(component):
        try:
            activate(component)
        except UpdaterV2Error:
            archive = next((install.store.root / "manager-backups").glob("*/manager/*.enc"))
            payload = archive.read_bytes()
            archive.write_bytes(payload[:-1] + bytes([payload[-1] ^ 1]))
            raise

    monkeypatch.setattr(install.host, "activate_component", corrupt_archive)
    result = install.apply()
    assert result["status"] == "RECOVERY_NEEDS_REVIEW"
    assert result["predecessor_health"]["verdict"] == "PROVEN_FAIL"
    assert install.store.read()["status"] == "ROLLING_BACK"
    assert install.host.predecessor_starts == 0
    assert not install.host.running


def test_timer_rechecks_unavailable_health_after_worker_restarts_without_replay(install, capsys):
    install.host.fail_target = True
    install.host.predecessor_ready = False
    result = install.apply()
    assert result["status"] == "RECOVERY_EVIDENCE_PENDING"
    assert result["predecessor_health"] == {
        "verdict": "EVIDENCE_UNAVAILABLE", "reason": "mqtt_current_authentication_missing",
    }
    pending = install.store.read()
    assert pending["status"] == "ROLLING_BACK" and pending["phase"] == "PREDECESSOR_HEALTH_PENDING"
    assert pending["authorization_consumed"]
    events = list(install.host.events)
    durable = install.store.path.read_bytes()
    canary = install.roots["manager"] / "data-created-by-recovered-predecessor"
    canary.write_bytes(b"preserve me")

    for _ in range(12):
        # Each dispatch constructs a new engine over the same on-disk transaction.
        assert slot_entry.recovery_cli(["--resume-pending"]) == 0
        reply = json.loads(capsys.readouterr().out)
        assert reply["status"] == "MANAGER_RECOVERY_EVIDENCE_PENDING"
        assert reply["recovery_required"]
        assert install.store.path.read_bytes() == durable
    assert install.host.events == events
    assert canary.read_bytes() == b"preserve me"

    install.host.predecessor_ready = True
    assert slot_entry.recovery_cli(["--resume-pending"]) == 0
    assert json.loads(capsys.readouterr().out)["transaction_status"] == "ROLLED_BACK"
    completed = install.store.read()
    assert completed["manager_data"]["predecessor_health"] == {"verdict": "PASS", "reason": None}
    assert completed["authorization_id_sha256"] == pending["authorization_id_sha256"]
    assert completed["manager_data"]["restore"] == pending["manager_data"]["restore"]
    assert install.host.events == events
    assert canary.read_bytes() == b"preserve me"

    final_bytes = install.store.path.read_bytes()
    assert slot_entry.recovery_cli(["--resume-pending"]) == 0
    assert install.store.path.read_bytes() == final_bytes
    assert install.host.events == events


def test_boot_restarts_exact_predecessor_once_without_replaying_data_restore(install, capsys):
    install.host.fail_target = True
    install.host.predecessor_ready = False
    assert install.apply()["status"] == "RECOVERY_EVIDENCE_PENDING"
    tx = install.store.read()
    original_restore = tx["manager_data"]["restore"]
    marker = install.roots["n3w"] / "data-after-first-recovery"
    marker.write_bytes(b"existing predecessor write")
    install.host.running = False
    assert slot_entry.recovery_cli(["--resume-pending"]) == 0
    assert json.loads(capsys.readouterr().out)["status"] == "MANAGER_RECOVERY_NEEDS_REVIEW"
    assert install.host.predecessor_starts == 1

    install.host.boot_identity = "c" * 64
    assert slot_entry.recovery_cli([]) == 0
    assert json.loads(capsys.readouterr().out)["status"] == "MANAGER_RECOVERY_EVIDENCE_PENDING"
    assert install.host.predecessor_starts == 2 and install.host.target_starts == 1
    assert install.store.read()["manager_data"]["restore"] == original_restore
    assert marker.read_bytes() == b"existing predecessor write"
    assert install.host.events.count("rewrite:manager") == 2
    assert install.host.events.count("quiesce:manager") == 2


def test_recovery_worker_killed_after_old_service_start_does_not_restart_it(install, capsys, monkeypatch):
    install.host.fail_target = True
    install.host.predecessor_ready = False
    start = install.host.start_manager_predecessor

    def started_then_interrupted():
        start()
        raise Interrupted

    with monkeypatch.context() as injected:
        injected.setattr(install.host, "start_manager_predecessor", started_then_interrupted)
        with pytest.raises(Interrupted):
            install.apply()
    assert install.store.read()["phase"] == "ROLLBACK_AUTHORIZED"
    assert install.host.predecessor_starts == 1
    events = list(install.host.events)
    assert slot_entry.recovery_cli(["--resume-pending"]) == 0
    assert json.loads(capsys.readouterr().out)["phase"] == "PREDECESSOR_HEALTH_PENDING"
    assert install.host.events == events


def test_sigkill_stale_target_permit_cannot_start_then_boot_recovers_old_image(install, capsys, monkeypatch):
    def interrupted_before_target_start(component):
        raise Interrupted

    with monkeypatch.context() as injected:
        injected.setattr(install.host, "activate_component", interrupted_before_target_start)
        with pytest.raises(Interrupted):
            install.apply()
    tx = install.store.read()
    assert tx["phase"] == "ACTIVATING"
    context = multiprocessing.get_context("fork")
    ready = context.Event()

    def hold_permit():
        with data.allow_manager_start(install.store.root, tx):
            ready.set()
            signal.pause()

    process = context.Process(target=hold_permit)
    process.start()
    try:
        assert ready.wait(10)
        os.kill(process.pid, signal.SIGKILL)
        process.join(10)
        assert process.exitcode == -signal.SIGKILL
    finally:
        if process.is_alive():
            process.kill()
            process.join()
        process.close()
    assert (install.store.root / ".manager-start").is_file()
    assert slot_entry.recovery_cli(["--check-application-start"]) == 1
    assert slot_entry.recovery_cli([]) == 0
    assert json.loads(capsys.readouterr().out)["status"] == "MANAGER_ROLLED_BACK"
    assert install.host.predecessor_starts == 1 and install.host.target_starts == 0
    assert install.host.bindings == OLD


@pytest.fixture
def three_roots(install, tmp_path):
    root = tmp_path / "n3l"
    root.mkdir(mode=0o700)
    install.roots["n3l"] = root
    return install


@pytest.mark.parametrize("populated", [False, True])
def test_n3l_empty_or_wal_recovery_after_interrupted_third_exchange(three_roots, monkeypatch, populated):
    install = three_roots
    if populated:
        for db in ("n3l-state.sqlite3", "n3l-replay.sqlite3"):
            _create_uncheckpointed_database(install.roots["n3l"] / db)
    before = _tree_bytes(install.roots)
    install.host.fail_target = True
    exchange = data._exchange_directories

    def interrupted(*args):
        exchange(*args)
        if args[-1] == "n3l":
            raise Interrupted

    with monkeypatch.context() as patch:
        patch.setattr(data, "_exchange_directories", interrupted)
        with pytest.raises(Interrupted):
            install.apply()
    tx = install.store.read()
    assert tx["manager_data"]["schema"] == data.N3L_SCHEMA
    assert tx["manager_data"]["restore"]["n3l"]["step"] == "STAGED"
    assert not data.check_manager_start(install.store.root, tx, install.host)
    assert install.updater.rollback(confirmation=ROLLBACK_CONFIRMATION_V2)["status"] == "PASS"
    assert _tree_bytes(install.roots) == before
    assert install.host.predecessor_starts == 1
    tx["manager_data"]["backups"].pop("n3l")
    with pytest.raises(UpdaterV2Error, match="manager_backup_incomplete"):
        data.validate_manager_data(tx)


@pytest.mark.parametrize("db", ["n3l-state.sqlite3", "n3l-replay.sqlite3"])
def test_n3l_new_monotonic_state_stops_rollback_before_exchange(three_roots, db, monkeypatch):
    install = three_roots
    install.host.fail_target = True
    activate = install.host.activate_component
    roots = install.provider.capture()["roots"]

    def new_state(component):
        try:
            activate(component)
        except UpdaterV2Error:
            _create_uncheckpointed_database(install.roots["n3l"] / db)
            raise

    monkeypatch.setattr(install.host, "activate_component", new_state)
    assert install.apply()["status"] == "RECOVERY_NEEDS_REVIEW"
    assert install.host.predecessor_starts == 0
    assert install.provider.capture()["roots"] == roots
    assert (install.roots["n3l"] / db).is_file()


def test_n3l_verified_commit_and_scope_downgrade_rejection(three_roots, capsys):
    assert slot_entry.recovery_cli(["--manager-n3l-capability"]) == 0
    assert capsys.readouterr().out.strip() == data.N3L_CAPABILITY
    assert three_roots.apply()["status"] == "PASS"
    tx = three_roots.store.read()
    assert set(tx["manager_data"]["backups"]) == {"manager", "n3w", "n3l"}
    three_roots.roots.pop("n3l")
    with pytest.raises(UpdaterV2Error, match="manager_data_scope_changed"):
        three_roots.provider.verify_live_roots(tx)
    tx["manager_data"]["schema"] = data.DATA_SCHEMA
    with pytest.raises(UpdaterV2Error, match="manager_data_transaction_invalid"):
        data.validate_manager_data(tx)
