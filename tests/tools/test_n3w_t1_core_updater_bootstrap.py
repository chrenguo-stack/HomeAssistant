from __future__ import annotations

import hashlib
import json
import os
import socket
import stat
import subprocess
import sys
import threading
import time
from pathlib import Path
from types import SimpleNamespace
from zipfile import ZipFile

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools"))

import n3w_t1_core_updater_bootstrap as bootstrap
from n3w_t1_core_updater_common import TX_SCHEMA
from n3w_t1_core_updater_ha_ipc import HaUsbIpcExecutor, HostOtaAdmission
from n3w_t1_core_updater_ha_usb_state import U1, HaUsbStateStore
from n3w_t1_core_updater_product_intent import JOURNAL_FILE, JOURNAL_SCHEMA, REQUEST_SCHEMA, ProductIntents
from n3w_t1_core_updater_v2_common import UpdaterV2Error
from n3w_t1_core_updater_v2_state import V2StateStore


def write_record(path: Path, record: dict) -> None:
    path.write_text(json.dumps(record, sort_keys=True) + "\n", encoding="utf-8")
    path.chmod(0o600)


@pytest.fixture
def host(tmp_path):
    state = tmp_path / "state"
    state.mkdir(mode=0o700)
    releases = tmp_path / "releases"
    previous = releases / "0.1.0" / "ha-recovery.pyz"
    previous.parent.mkdir(parents=True)
    releases.chmod(0o755)
    previous.parent.chmod(0o755)
    with ZipFile(previous, "w") as archive:
        archive.writestr("__main__.py", "print('accepted predecessor process')\n")
    previous.chmod(0o644)
    prev_sha = hashlib.sha256(previous.read_bytes()).hexdigest()
    activation = state / bootstrap.ACTIVATION_RECORD
    auth_sha = "c" * 64
    record = {
        "schema": bootstrap.ACTIVATION_SCHEMA_V2,
        "accepted": {"version": "0.1.0", "pyz_sha256": prev_sha},
        "consumed_authorizations": [auth_sha],
        "trial": {
            "transaction_id": "tx-bootstrap-0001",
            "candidate": {"version": "0.2.0", "pyz_sha256": "b" * 64},
            "authorization_sha256": auth_sha,
            "manifest_sha256": "d" * 64,
            "boot_sha256": "e" * 64,
            "deadline_monotonic": 120,
            "remaining_attempts": 1,
        },
    }
    write_record(state / bootstrap.INSTALLED_RECORD, {
        "schema": bootstrap.INSTALLED_SCHEMA,
        "updater_version": "0.1.0",
        "updater_pyz_sha256": prev_sha,
        "highest_accepted_version": "0.2.0",
    })
    return state, releases, previous, activation, record


def run_locked_guard(state, releases, *args):
    invocation = (
        "import sys; from pathlib import Path; sys.path.insert(0, sys.argv[1]); "
        "from n3w_t1_core_updater_bootstrap import main; "
        "raise SystemExit(main(sys.argv[4:], state_root=Path(sys.argv[2]), releases=Path(sys.argv[3])))"
    )
    with V2StateStore(state).lock():
        return subprocess.run(
            (sys.executable, "-I", "-c", invocation, str(ROOT / "tools"), str(state), str(releases), *args),
            capture_output=True, text=True, check=False, timeout=10,
        )


@pytest.mark.parametrize("guard", ["--check-application-start", "--check-broker-start", "--check-broker-cert-lifecycle",
                                  "--manager-recovery-capability", "--manager-target-acceptance-capability"])
@pytest.mark.parametrize("schema_kind", ["v2_normal", "v1_committed", "v1_rolled_back"])
def test_guard_selects_accepted_terminal_slot_while_business_lock_is_held(host, guard, schema_kind):
    state, releases, _, activation, record = host
    if schema_kind == "v2_normal":
        terminal = {**record, "trial": None}
    elif schema_kind == "v1_committed":
        terminal = {
            "schema": bootstrap.ACTIVATION_SCHEMA_V1,
            "phase": "COMMITTED",
            "accepted": record["accepted"],
            "transaction": None,
        }
    else:
        terminal = {
            "schema": bootstrap.ACTIVATION_SCHEMA_V1,
            "phase": "ROLLED_BACK",
            "accepted": record["accepted"],
            "transaction": {
                "candidate": record["trial"]["candidate"],
                "authorization_sha256": record["trial"]["authorization_sha256"],
                "manifest_sha256": record["trial"]["manifest_sha256"],
                "boot_sha256": record["trial"]["boot_sha256"],
                "deadline_monotonic": 120,
            },
        }
    write_record(activation, terminal)
    result = run_locked_guard(state, releases, guard)
    assert result.returncode == 0, result.stderr
    assert result.stdout.strip() == "accepted predecessor process"
    assert json.loads(activation.read_bytes()) == terminal


@pytest.mark.parametrize("args", [(), ("--serve-ipc",), ("--resume-pending",), ("--check-application-start", "--extra")])
def test_busy_selector_never_delegates_other_commands(host, args):
    state, releases, _, activation, record = host
    write_record(activation, {**record, "trial": None})
    result = run_locked_guard(state, releases, *args)
    assert result.returncode == 1
    expected_err = (
        "updater_ipc_socket_activation_required"
        if args == ("--serve-ipc",)
        else "updater_bootstrap_io_unavailable"
    )
    assert result.stderr.strip() == expected_err and not result.stdout


def test_busy_guard_rejects_trial_without_changing_activation(host):
    state, releases, _, activation, record = host
    write_record(activation, record)
    result = run_locked_guard(state, releases, "--check-application-start")
    assert result.returncode == 1
    assert result.stderr.strip() == "updater_guard_selection_unavailable" and not result.stdout
    assert json.loads(activation.read_bytes()) == record


def test_busy_guard_rejects_unfinished_migration_or_modified_slot(host):
    state, releases, slot, activation, record = host
    write_record(activation, {**record, "trial": None})
    migration = state / bootstrap.MIGRATION_RECORD
    write_record(migration, {"schema": bootstrap.MIGRATION_SCHEMA, "phase": "PENDING"})
    result = run_locked_guard(state, releases, "--check-application-start")
    assert result.returncode == 1 and result.stderr.strip() == "updater_guard_selection_unavailable"
    write_record(migration, {"schema": bootstrap.MIGRATION_SCHEMA, "phase": "COMMITTED"})
    slot.write_bytes(b"modified slot")
    result = run_locked_guard(state, releases, "--check-application-start")
    assert result.returncode == 1 and result.stderr.strip() == "updater_slot_digest_mismatch"


def test_busy_guard_rejects_installed_record_changed_during_slot_verification(host, monkeypatch):
    state, releases, previous, activation, record = host
    write_record(activation, {**record, "trial": None})
    installed = state / bootstrap.INSTALLED_RECORD

    def verify(*_):
        write_record(installed, {**json.loads(installed.read_bytes()), "highest_accepted_version": "0.3.0"})
        return previous

    monkeypatch.setattr(bootstrap, "_verified_pyz", verify)
    with V2StateStore(state).lock(), pytest.raises(bootstrap.BootstrapError, match="updater_guard_selection_changed"):
        bootstrap._select_guard_slot_while_locked(state, releases)


def test_new_process_runs_verified_predecessor_when_trial_cross_boot(host):
    state, releases, _, activation, record = host
    # Staged candidate is absent, and persisted boot identity belongs to previous boot.
    assert not (releases / "0.2.0").exists()
    write_record(activation, record)
    invocation = (
        "import sys; from pathlib import Path; sys.path.insert(0, sys.argv[1]); "
        "from n3w_t1_core_updater_bootstrap import main; "
        "raise SystemExit(main([], state_root=Path(sys.argv[2]), releases=Path(sys.argv[3])))"
    )
    result = subprocess.run(
        (sys.executable, "-I", "-c", invocation, str(ROOT / "tools"), str(state), str(releases)),
        capture_output=True, text=True, check=True,
    )
    assert result.stdout.strip() == "accepted predecessor process"
    observed = json.loads(activation.read_bytes())
    assert bootstrap.derive_logical_state(observed) == bootstrap.STATE_TRIAL_AWAITING_DECISION
    assert observed["trial"]["remaining_attempts"] == 0
    assert activation.stat().st_mode & 0o777 == 0o600
    with V2StateStore(state).lock():
        with pytest.raises(UpdaterV2Error, match="updater_maintenance_active"):
            V2StateStore(state).require_idle()


@pytest.mark.parametrize("reason", ["deadline", "explicit"])
def test_recovery_selection_keeps_obligation_until_verified(host, reason):
    state, releases, previous, activation, record = host
    write_record(activation, record)
    assert bootstrap.select_updater(state, releases, boot_sha256="e" * 64, now=119) == (
        previous, bootstrap.STATE_PENDING_TRIAL,
    )
    args = {"boot_sha256": "e" * 64, "now": 120} if reason == "deadline" else {"restore": True}
    assert bootstrap.select_updater(state, releases, **args) == (previous, bootstrap.STATE_TRIAL_AWAITING_DECISION)
    revoked = json.loads(activation.read_bytes())
    assert revoked["trial"]["remaining_attempts"] == 0
    assert bootstrap.select_updater(state, releases, restore=True, now=120) == (
        previous, bootstrap.STATE_TRIAL_AWAITING_DECISION,
    )


def test_predecessor_digest_drift_retains_recovery_obligation(host):
    state, releases, previous, activation, record = host
    write_record(activation, record)
    previous.write_bytes(b"unexpected predecessor")
    with pytest.raises(bootstrap.BootstrapError, match="updater_slot_digest_mismatch"):
        bootstrap.select_updater(state, releases, restore=True)
    assert json.loads(activation.read_bytes()) == record
    with pytest.raises(UpdaterV2Error, match="updater_maintenance_active"):
        V2StateStore(state).require_idle()


def test_invalid_updater_state_blocks_new_writes_but_leaves_readonly_snapshot(host):
    state, releases, _, activation, record = host
    corrupt = {**record, "unexpected_phase": "UNKNOWN"}
    write_record(activation, corrupt)
    errors = "updater_activation_record_invalid"
    with pytest.raises(bootstrap.BootstrapError, match=errors):
        bootstrap.select_updater(state, releases, restore=True)
    store = V2StateStore(state)
    with store.lock():
        assert store.read_transaction_snapshot()[1] is None
        with pytest.raises(UpdaterV2Error, match=errors):
            store.require_idle()


@pytest.mark.parametrize("state_value", ["QUEUED", "RUNNING"])
def test_pending_product_intent_blocks_claiming_updater_maintenance(host, state_value):
    state, _, _, activation, record = host
    write_record(activation, {**record, "trial": None})
    offer = "manager:" + "f" * 64
    write_record(state / JOURNAL_FILE, {
        "schema": JOURNAL_SCHEMA,
        "active": offer,
        "offers": {offer: {"digest": "f" * 64, "action": "UPGRADE", "state": state_value, "transaction": None}},
    })
    store = V2StateStore(state)
    with store.lock():
        assert store.read_transaction_snapshot()[1] is None
        with pytest.raises(UpdaterV2Error, match="product_intent_pending"):
            store.require_idle_for_updater()


def test_active_maintenance_rejects_ha_and_product_submissions_before_resolving_offers(host):
    state, _, _, activation, record = host
    write_record(activation, {**record, "trial": {**record["trial"], "remaining_attempts": 0}})
    product = ProductIntents(V2StateStore(state))
    with pytest.raises(UpdaterV2Error, match="updater_maintenance_active"):
        product.handle({
            "schema": REQUEST_SCHEMA, "operation": "submit",
            "component": "manager", "offer_id": "a" * 64, "action": "UPGRADE",
        })
    ha = HaUsbIpcExecutor(store=HaUsbStateStore(state), admission_resolver=None)
    with pytest.raises(UpdaterV2Error, match="updater_maintenance_active"):
        ha.submit("PREPARE", "a" * 64)
    assert not (state / JOURNAL_FILE).exists()


class IsolatedRuntime:
    def __init__(self, state, releases, previous, *, fault=None):
        self.state = state
        self.releases = releases
        self.previous = previous
        self.fault = fault
        self.restarts = []
        self.running = None

    def verify_slot(self, path):
        if path != self.previous and self.fault == "candidate_self_test":
            raise bootstrap.BootstrapError("fixture_candidate_self_test_failed")
        subprocess.run((sys.executable, "-I", str(path)), check=True, capture_output=True)

    def restart_ipc(self):
        path, state_name = bootstrap.select_updater(self.state, self.releases, ipc=True)
        self.restarts.append(path)
        with V2StateStore(self.state).lock():
            with pytest.raises(UpdaterV2Error, match="updater_maintenance_active"):
                V2StateStore(self.state).require_idle()
        if path != self.previous:
            assert state_name == bootstrap.STATE_TRIAL_AWAITING_DECISION
            # Subsequent launches NEVER select candidate again (one-time ticket consumed 1->0).
            assert bootstrap.select_updater(self.state, self.releases)[0] == self.previous
            assert bootstrap.select_updater(self.state, self.releases, ipc=True)[0] == self.previous
            if self.fault == "candidate_start":
                raise bootstrap.BootstrapError("fixture_candidate_start_failed")
        self.running = path

    def verify_ipc(self, path):
        assert self.running == path
        if self.fault == "predecessor_health" and path == self.previous:
            raise bootstrap.BootstrapError("fixture_predecessor_unsafe")
        if self.fault == "wrong_ipc_identity" and path != self.previous:
            raise bootstrap.BootstrapError("fixture_ipc_wrong_pid")
        return path

    def require_same_process(self, path, identity):
        assert path == self.running == identity


@pytest.fixture
def ready_switch(host):
    state, releases, previous, activation, record = host
    candidate = releases / "0.2.0" / "ha-recovery.pyz"
    candidate.parent.mkdir()
    candidate.parent.chmod(0o755)
    with ZipFile(candidate, "w") as archive:
        archive.writestr("__main__.py", "print('trial candidate process')\n")
    candidate.chmod(0o644)
    grant_path = state / bootstrap.TRIAL_AUTHORIZATION_RECORD
    write_record(grant_path, {
        "schema": bootstrap.TRIAL_AUTHORIZATION_SCHEMA,
        "manifest_sha256": record["trial"]["manifest_sha256"],
        "predecessor_pyz_sha256": record["accepted"]["pyz_sha256"],
        "expires_at_unix": int(time.time()) + 3600,
    })
    record["trial"].update({
        "candidate": {"version": "0.2.0", "pyz_sha256": hashlib.sha256(candidate.read_bytes()).hexdigest()},
        "authorization_file_sha256": hashlib.sha256(grant_path.read_bytes()).hexdigest(),
        "boot_sha256": bootstrap._boot_sha256(),
        "deadline_monotonic": int(time.monotonic() + 60),
        "remaining_attempts": 1,
    })
    write_record(activation, record)
    return state, releases, previous, candidate, activation, record


def test_switch_single_claim_keeps_predecessor_and_commits_only_after_ipc(ready_switch, tmp_path):
    state, releases, previous, candidate, activation, record = ready_switch
    runtime = IsolatedRuntime(state, releases, previous)
    assert bootstrap.activate_trial(state, releases, runtime, host_root=tmp_path, expected_unit=None) == {
        "phase": "COMMITTED",
        "logical_state": bootstrap.STATE_NORMAL,
        "recovery_required": False,
        "transaction_id": record["trial"]["transaction_id"],
    }
    assert not (state / bootstrap.TRIAL_AUTHORIZATION_RECORD).exists()
    assert runtime.restarts == [candidate]
    assert bootstrap.select_updater(state, releases)[0] == candidate
    committed = json.loads(activation.read_bytes())
    assert committed == {
        "schema": bootstrap.ACTIVATION_SCHEMA_V2,
        "accepted": record["trial"]["candidate"],
        "consumed_authorizations": record["consumed_authorizations"],
        "trial": None,
    }
    assert previous.is_file()
    with pytest.raises(bootstrap.BootstrapError, match="updater_trial_not_armed"):
        bootstrap.activate_trial(state, releases, runtime, host_root=tmp_path, expected_unit=None)
    assert runtime.restarts == [candidate]
    with V2StateStore(state).lock():
        V2StateStore(state).require_idle()


@pytest.mark.parametrize("fault", ["candidate_self_test", "candidate_start", "wrong_ipc_identity", "candidate_missing"])
def test_failed_switch_uses_verified_predecessor_and_preserves_watermark(ready_switch, tmp_path, fault):
    state, releases, previous, candidate, activation, record = ready_switch
    runtime = IsolatedRuntime(state, releases, previous, fault=fault)
    if fault == "candidate_missing":
        candidate.unlink()
    assert bootstrap.activate_trial(state, releases, runtime, host_root=tmp_path, expected_unit=None) == {
        "phase": "ROLLED_BACK",
        "logical_state": bootstrap.STATE_NORMAL,
        "recovery_required": False,
        "transaction_id": record["trial"]["transaction_id"],
    }
    assert not (state / bootstrap.TRIAL_AUTHORIZATION_RECORD).exists()
    assert runtime.restarts == (
        [candidate, previous] if fault in {"candidate_start", "wrong_ipc_identity"} else [previous]
    )
    rolled = json.loads(activation.read_bytes())
    assert rolled == {
        "schema": bootstrap.ACTIVATION_SCHEMA_V2,
        "accepted": record["accepted"],
        "consumed_authorizations": record["consumed_authorizations"],
        "trial": None,
    }
    installed = json.loads((state / bootstrap.INSTALLED_RECORD).read_bytes())
    assert installed["updater_version"] == "0.1.0"
    assert installed["highest_accepted_version"] == "0.2.0"


def test_cut_after_candidate_install_record_restores_on_independent_recovery(ready_switch, tmp_path, monkeypatch):
    state, releases, previous, candidate, activation, record = ready_switch
    runtime = IsolatedRuntime(state, releases, previous)
    write = bootstrap._write_record_staged

    class PowerCut(BaseException):
        pass

    def interrupt(root, directory, name, doc):
        if name == bootstrap.ACTIVATION_RECORD and doc.get("trial") is None:
            raise PowerCut
        write(root, directory, name, doc)

    with monkeypatch.context() as context:
        context.setattr(bootstrap, "_write_record_staged", interrupt)
        with pytest.raises(PowerCut):
            bootstrap.activate_trial(state, releases, runtime, host_root=tmp_path, expected_unit=None)
    # Trial ticket is still present with remaining_attempts=0; writes remain blocked!
    after_cut = json.loads(activation.read_bytes())
    assert after_cut["trial"] is not None and after_cut["trial"]["remaining_attempts"] == 0
    assert json.loads((state / bootstrap.INSTALLED_RECORD).read_bytes())["updater_version"] == "0.2.0"
    assert runtime.restarts == [candidate]
    with V2StateStore(state).lock():
        with pytest.raises(UpdaterV2Error, match="updater_maintenance_active"):
            V2StateStore(state).require_idle()
    retry = IsolatedRuntime(state, releases, previous, fault="predecessor_health")
    with pytest.raises(bootstrap.BootstrapError, match="fixture_predecessor_unsafe"):
        bootstrap.resume_recovery(state, releases, retry, force=True, expected_unit=None)
    # 4-step rollback kept trial until predecessor health verified!
    assert json.loads(activation.read_bytes())["trial"] is not None
    assert json.loads((state / bootstrap.INSTALLED_RECORD).read_bytes())["updater_version"] == "0.2.0"
    retry.fault = None
    assert bootstrap.resume_recovery(state, releases, retry, force=True, expected_unit=None)["phase"] == "ROLLED_BACK"
    assert json.loads(activation.read_bytes())["trial"] is None
    assert json.loads((state / bootstrap.INSTALLED_RECORD).read_bytes())["updater_version"] == "0.1.0"


def test_enrolled_host_with_missing_activation_fails_closed(host):
    state, _, _, _, _ = host
    write_record(state / "updater-bootstrap.json", {})
    with V2StateStore(state).lock():
        assert V2StateStore(state).read_transaction_snapshot()[1] is None
        with pytest.raises(UpdaterV2Error, match="updater_activation_record_missing"):
            V2StateStore(state).require_idle()


class Interrupted(BaseException):
    pass


@pytest.mark.parametrize(("target_event", "after", "expect_committed"), [
    ("consume", True, False),
    ("installed_0_2_0", False, False),
    ("installed_0_2_0", True, False),
    ("commit", False, False),
    ("commit", True, True),
])
def test_reboot_reconciles_each_option_c_boundary(
    ready_switch, tmp_path, monkeypatch, target_event, after, expect_committed,
):
    state, releases, previous, candidate, activation, trial = ready_switch
    runtime = IsolatedRuntime(state, releases, previous)
    write = bootstrap._write_record_staged

    def interrupt(root, directory, name, doc):
        is_target = (
            (target_event == "consume" and name == bootstrap.ACTIVATION_RECORD and doc.get("trial") and doc["trial"]["remaining_attempts"] == 0)
            or (target_event == "installed_0_2_0" and name == bootstrap.INSTALLED_RECORD and doc.get("updater_version") == "0.2.0")
            or (target_event == "commit" and name == bootstrap.ACTIVATION_RECORD and doc.get("trial") is None)
        )
        if is_target and not after:
            raise Interrupted
        write(root, directory, name, doc)
        if is_target:
            raise Interrupted

    with monkeypatch.context() as context:
        context.setattr(bootstrap, "_write_record_staged", interrupt)
        with pytest.raises(Interrupted):
            bootstrap.activate_trial(state, releases, runtime, host_root=tmp_path, expected_unit=None)

    changed_boot = "f" * 64
    assert trial["trial"]["boot_sha256"] != changed_boot
    monkeypatch.setattr(bootstrap, "_boot_sha256", lambda: changed_boot)
    retry = IsolatedRuntime(state, releases, previous)
    selected = candidate if expect_committed else previous
    expected_state = bootstrap.STATE_NORMAL if expect_committed else bootstrap.STATE_TRIAL_AWAITING_DECISION
    assert bootstrap.select_updater(state, releases, ipc=True) == (selected, expected_state)
    outcome = "COMMITTED" if expect_committed else "ROLLED_BACK"
    assert bootstrap.resume_recovery(state, releases, retry, expected_unit=None) == {
        "phase": outcome,
        "logical_state": bootstrap.STATE_NORMAL,
        "recovery_required": False,
        "accepted_slot_available": True,
        "accepted_slot_error": None,
    }
    assert retry.restarts == ([] if expect_committed else [previous])
    installed = json.loads((state / bootstrap.INSTALLED_RECORD).read_bytes())
    assert installed["updater_version"] == ("0.2.0" if expect_committed else "0.1.0")
    assert installed["highest_accepted_version"] == "0.2.0"


@pytest.mark.parametrize("outcome", ["COMMITTED", "ROLLED_BACK"])
def test_terminal_rename_requires_directory_sync_before_success(ready_switch, tmp_path, monkeypatch, outcome):
    state, releases, previous, candidate, activation, _ = ready_switch
    runtime = IsolatedRuntime(state, releases, previous)
    sync = os.fsync

    def fail_terminal_sync(fd):
        if stat.S_ISDIR(os.fstat(fd).st_mode) and json.loads(activation.read_bytes())["trial"] is None:
            raise OSError("fixture directory sync failed after rename")
        sync(fd)

    with monkeypatch.context() as context:
        context.setattr(bootstrap.os, "fsync", fail_terminal_sync)
        with pytest.raises(bootstrap.BootstrapError, match="updater_persist_failed_dir_fsync"):
            if outcome == "COMMITTED":
                bootstrap.activate_trial(state, releases, runtime, host_root=tmp_path, expected_unit=None)
            else:
                bootstrap.resume_recovery(state, releases, runtime, force=True, expected_unit=None)
        assert json.loads(activation.read_bytes())["trial"] is None
        with pytest.raises(bootstrap.BootstrapError, match="updater_persist_failed_dir_fsync"):
            bootstrap.resume_recovery(state, releases, runtime, force=True, expected_unit=None)
        with V2StateStore(state).lock():
            with pytest.raises(UpdaterV2Error, match="updater_activation_unavailable"):
                V2StateStore(state).require_idle()

    restarts = runtime.restarts.copy()
    assert bootstrap.resume_recovery(state, releases, runtime, force=True, expected_unit=None)["logical_state"] == bootstrap.STATE_NORMAL
    assert runtime.restarts == restarts == ([candidate] if outcome == "COMMITTED" else [previous])
    with V2StateStore(state).lock():
        V2StateStore(state).require_idle()


@pytest.mark.parametrize("outcome", ["COMMITTED", "ROLLED_BACK"])
def test_old_manager_terminal_survives_and_only_one_new_ha_prepare_is_admitted(ready_switch, tmp_path, outcome):
    state, releases, previous, _, _, _ = ready_switch
    store = V2StateStore(state)
    write_record(store.legacy_path, {"schema": TX_SCHEMA, "status": "ROLLED_BACK", "phase": "ROLLBACK_COMPLETE"})
    legacy = store.legacy_path.read_bytes()
    release = "homeassistant-2026.10.4"
    resolve_calls = []

    def resolve(identity):
        resolve_calls.append(identity)
        return HostOtaAdmission(
            release_identity=release, current_image_ref="local/n3w-homeassistant:2026.10.0-0c73235a",
            current_image_identity={"digest": "old"},
            target_manifest_identity={"release_identity": release, "manifest_sha256": "b" * 64},
            target_image_ref="local/n3w-homeassistant:2026.10.4-5881590f",
            target_archive_sha256="a" * 64, target_archive_size=835309535,
        )

    ha = HaUsbStateStore(state)
    executor = HaUsbIpcExecutor(store=ha, admission_resolver=SimpleNamespace(resolve_homeassistant_release=resolve))
    with pytest.raises(UpdaterV2Error, match="updater_maintenance_active"):
        executor.submit("PREPARE", release)
    assert resolve_calls == []
    runtime = IsolatedRuntime(state, releases, previous, fault="candidate_start" if outcome == "ROLLED_BACK" else None)
    assert bootstrap.activate_trial(state, releases, runtime, host_root=tmp_path, expected_unit=None)["phase"] == outcome
    assert executor.submit("PREPARE", release)["phase"] == "PREPARE_REQUESTED"
    prepared = ha.read()
    assert prepared["phase"] == U1 and prepared["authorization_claimed"] is False
    with pytest.raises(UpdaterV2Error, match="ha_usb_transaction_active"):
        executor.submit("PREPARE", release)
    assert ha.read() == prepared and store.legacy_path.read_bytes() == legacy


@pytest.mark.parametrize("fault", [None, "missing_active", "malformed", "wrong_status", "missing_phase", "active"])
def test_self_check_requires_complete_idle_product_status(tmp_path, monkeypatch, fault):
    component = {"transaction_status": "IDLE", "phase": None, "media_state": "NOT_APPLICABLE", "recovery_required": False}
    status = {
        "schema": "gh.n3w-t1-ota-status/1", "transaction_state_available": True, "active_component": None,
        "components": {name: component.copy() for name in ("manager", "homeassistant", "broker")},
    }
    if fault == "missing_active":
        del status["active_component"]
    elif fault == "wrong_status":
        status["components"]["broker"]["transaction_status"] = "PREPARING"
    elif fault == "missing_phase":
        status["components"]["manager"]["transaction_status"] = "COMMITTED"
    elif fault == "active":
        status["active_component"] = "manager"
    actions = []

    def run(command):
        action = command[-1]
        actions.append(action)
        return {
            "--manager-recovery-capability": b"MANAGER_RECOVERY_GUARD_V2",
            "--manager-target-acceptance-capability": b"MANAGER_TARGET_ACCEPTANCE_V1",
            "--product-status": b'{"schema":' if fault == "malformed" else json.dumps(status).encode(),
        }.get(action, b"")

    runtime = bootstrap.HostRuntime()
    monkeypatch.setattr(runtime, "_run", run)
    if fault is None:
        assert runtime.verify_slot(tmp_path / "ha-recovery.pyz") == status["components"]
        assert actions[-3:] == list(bootstrap._SLOT_GUARDS)
    else:
        with pytest.raises(bootstrap.BootstrapError, match="updater_slot_business_status_invalid"):
            runtime.verify_slot(tmp_path / "ha-recovery.pyz")
        assert set(actions).isdisjoint(bootstrap._SLOT_GUARDS)


@pytest.mark.parametrize(("phase", "progress", "message", "valid"), [
    ("DISCOVERED", None, None, True),
    ("COMMITTED", None, None, True),
    ("ROLLED_BACK", None, "ha_usb_install_revalidation_failed", True),
    ("READY_TO_INSTALL", None, None, False),
    ("ERROR", None, None, False),
    ("UNKNOWN_PHASE", None, None, False),
    ("COMMITTED", True, None, False),
    ("ROLLED_BACK", None, "malformed code", False),
])
def test_legacy_ipc_only_accepts_idle_or_terminal_replies(tmp_path, monkeypatch, phase, progress, message, valid):
    path = tmp_path / "ipc.sock"
    monkeypatch.setattr(bootstrap, "IPC_SOCKET", path)
    monkeypatch.setattr(bootstrap, "MANAGER_UID", os.geteuid())
    response = {
        "schema": "gh.n3w-t1-ha-ota-ipc-response/1", "accepted": True, "code": "status",
        "phase": phase, "progress_percent": progress, "error_code": message,
    }
    with socket.socket(socket.AF_UNIX) as listener:
        listener.bind(str(path))
        listener.listen()

        def serve():
            with listener.accept()[0] as client:
                with client.makefile("rb") as request:
                    json.loads(request.read())
                client.sendall(json.dumps(response).encode() + b"\n")

        server = threading.Thread(target=serve)
        server.start()
        try:
            if valid:
                bootstrap._read_ipc_status()
            else:
                with pytest.raises(bootstrap.BootstrapError, match="updater_ipc_status_invalid"):
                    bootstrap._read_ipc_status()
        finally:
            server.join(timeout=3)
            assert not server.is_alive()


@pytest.mark.parametrize("terminal_outcome", ["COMMITTED", "ROLLED_BACK"])
@pytest.mark.parametrize("fault,expected_error", [
    ("missing", "updater_accepted_slot_missing"),
    ("unreadable", "updater_accepted_slot_unreadable"),
    ("drift", "updater_slot_digest_mismatch"),
])
def test_kf200_terminal_slot_fault_blocks_writes_and_reports_unavailability(
    ready_switch, tmp_path, terminal_outcome, fault, expected_error,
):
    state, releases, previous, candidate, activation, _trial = ready_switch
    runtime = IsolatedRuntime(state, releases, previous)
    if terminal_outcome == "COMMITTED":
        assert bootstrap.activate_trial(state, releases, runtime, host_root=tmp_path, expected_unit=None)["phase"] == "COMMITTED"
        active_path = candidate
    else:
        assert bootstrap.resume_recovery(state, releases, runtime, force=True, expected_unit=None)["phase"] == "ROLLED_BACK"
        active_path = previous

    installed = state / bootstrap.INSTALLED_RECORD
    before_activation = activation.read_bytes()
    before_installed = installed.read_bytes()

    try:
        if fault == "missing":
            active_path.unlink()
        elif fault == "unreadable":
            active_path.chmod(0o000)
        else:
            active_path.write_bytes(b"corrupted-slot-bytes")

        result = bootstrap.resume_recovery(state, releases, runtime, expected_unit=None)
        assert result == {
            "phase": "COMMITTED",
            "logical_state": bootstrap.STATE_NORMAL,
            "recovery_required": False,
            "accepted_slot_available": False,
            "accepted_slot_error": expected_error,
        }
        assert activation.read_bytes() == before_activation
        assert installed.read_bytes() == before_installed
        with pytest.raises(bootstrap.BootstrapError, match=expected_error):
            bootstrap.require_updater_idle(state, releases=releases)
        with pytest.raises(UpdaterV2Error, match=expected_error):
            V2StateStore(state, releases_root=releases).require_updater_idle()
    finally:
        if fault == "unreadable" and active_path.exists():
            active_path.chmod(0o644)


def test_ipc_deadline_with_new_trial_on_disk(host):
    from n3w_t1_core_updater_ha_ipc import UnixSocketHaOtaServer

    state, _, _, activation, record = host
    write_record(activation, record)
    before = activation.read_bytes()
    server = UnixSocketHaOtaServer(
        dispatcher=None, path=state / "ipc", expected_peer_uid=os.geteuid(), state_root=state,
        trial_tx_id="tx-previous-0001", trial_deadline_monotonic=0,
        self_slot_sha256=record["accepted"]["pyz_sha256"], notify_fn=lambda message: True,
    )
    assert not server._trial_expired_without_commit()
    assert server.trial_tx_id is server.trial_deadline_monotonic is None
    assert activation.read_bytes() == before
    server.trial_tx_id = record["trial"]["transaction_id"]
    server.trial_deadline_monotonic = 0
    server._serve()
    assert server.exit_code == 75 and activation.read_bytes() == before


@pytest.mark.parametrize("mode", [0o700, 0o711, 0o750, 0o775])
def test_verified_slot_rejects_public_directory_drift(host, mode):
    _, releases, previous, _, record = host
    slot = bootstrap.Slot.read(record["accepted"])
    assert bootstrap._verified_pyz(releases, slot) == previous
    for directory in (previous.parent, releases):
        directory.chmod(mode)
        with pytest.raises(bootstrap.BootstrapError, match="slot_path_invalid"):
            bootstrap._verified_pyz(releases, slot)
        directory.chmod(0o755)
