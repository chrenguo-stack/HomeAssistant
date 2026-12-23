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
    path.write_text(json.dumps(record), encoding="utf-8")
    path.chmod(0o600)


@pytest.fixture
def host(tmp_path, monkeypatch):
    state = tmp_path / "state"
    state.mkdir(mode=0o700)
    releases = tmp_path / "releases"
    monkeypatch.setattr(bootstrap, "RELEASES_ROOT", releases)
    previous = releases / "0.1.0" / "ha-recovery.pyz"
    previous.parent.mkdir(parents=True)
    with ZipFile(previous, "w") as archive:
        archive.writestr("__main__.py", "print('accepted predecessor process')\n")
    activation = state / bootstrap.ACTIVATION_RECORD
    record = {
        "schema": bootstrap.ACTIVATION_SCHEMA,
        "phase": "TRIAL",
        "accepted": {
            "version": "0.1.0", "pyz_sha256": hashlib.sha256(previous.read_bytes()).hexdigest(),
        },
        "transaction": {
            "candidate": {"version": "0.2.0", "pyz_sha256": "b" * 64},
            "authorization_sha256": "c" * 64,
            "manifest_sha256": "d" * 64,
            "boot_sha256": "e" * 64,
            "deadline_monotonic": 120,
        },
    }
    write_record(state / bootstrap.INSTALLED_RECORD, {
        "schema": bootstrap.INSTALLED_SCHEMA, "updater_version": "0.1.0",
        "updater_pyz_sha256": record["accepted"]["pyz_sha256"], "highest_accepted_version": "0.2.0",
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
@pytest.mark.parametrize("phase", ["COMMITTED", "ROLLED_BACK"])
def test_guard_selects_accepted_terminal_slot_while_business_lock_is_held(host, guard, phase):
    state, releases, _, activation, record = host
    terminal = {**record, "phase": phase}
    if phase == "COMMITTED":
        terminal["transaction"] = None
    write_record(activation, terminal)
    result = run_locked_guard(state, releases, guard)
    assert result.returncode == 0, result.stderr
    assert result.stdout.strip() == "accepted predecessor process"
    assert json.loads(activation.read_bytes()) == terminal


@pytest.mark.parametrize("args", [(), ("--serve-ipc",), ("--resume-pending",), ("--check-application-start", "--extra")])
def test_busy_selector_never_delegates_other_commands(host, args):
    state, releases, _, activation, record = host
    write_record(activation, {**record, "phase": "COMMITTED", "transaction": None})
    result = run_locked_guard(state, releases, *args)
    assert result.returncode == 1
    assert result.stderr.strip() == "updater_bootstrap_io_unavailable" and not result.stdout


def test_busy_guard_rejects_trial_without_changing_activation(host):
    state, releases, _, activation, record = host
    write_record(activation, record)
    result = run_locked_guard(state, releases, "--check-application-start")
    assert result.returncode == 1
    assert result.stderr.strip() == "updater_guard_selection_unavailable" and not result.stdout
    assert json.loads(activation.read_bytes()) == record


def test_busy_guard_rejects_unfinished_migration_or_modified_slot(host):
    state, releases, slot, activation, record = host
    write_record(activation, {**record, "phase": "COMMITTED", "transaction": None})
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
    write_record(activation, {**record, "phase": "COMMITTED", "transaction": None})
    installed = state / bootstrap.INSTALLED_RECORD

    def verify(*_):
        write_record(installed, {**json.loads(installed.read_bytes()), "highest_accepted_version": "0.3.0"})
        return previous

    monkeypatch.setattr(bootstrap, "_verified_pyz", verify)
    with V2StateStore(state).lock(), pytest.raises(bootstrap.BootstrapError, match="updater_guard_selection_changed"):
        bootstrap._select_guard_slot_while_locked(state, releases)


def test_new_process_runs_verified_predecessor_when_trial_never_started(host):
    state, releases, _, activation, record = host
    # The staged candidate is absent, and the persisted boot identity belongs to the previous boot.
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
    assert observed == {**record, "phase": "RESTORING"}
    assert activation.stat().st_mode & 0o777 == 0o600
    with V2StateStore(state).lock():
        with pytest.raises(UpdaterV2Error, match="updater_maintenance_active"):
            V2StateStore(state).require_idle()


@pytest.mark.parametrize("reason", ["deadline", "explicit"])
def test_recovery_selection_keeps_obligation_until_verified(host, reason):
    state, releases, previous, activation, record = host
    write_record(activation, record)
    assert bootstrap.select_updater(state, releases, boot_sha256="e" * 64, now=119) == (previous, "TRIAL")
    args = {"boot_sha256": "e" * 64, "now": 120} if reason == "deadline" else {"restore": True}
    assert bootstrap.select_updater(state, releases, **args) == (previous, "RESTORING")
    persisted = activation.read_bytes()
    assert bootstrap.select_updater(state, releases, restore=True) == (previous, "RESTORING")
    assert activation.read_bytes() == persisted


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
    record["phase"] = "UNKNOWN"
    write_record(activation, record)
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
    write_record(activation, {**record, "phase": "COMMITTED", "transaction": None})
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
    write_record(activation, {**record, "phase": "RESTORING"})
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
        path, phase = bootstrap.select_updater(self.state, self.releases, ipc=True)
        self.restarts.append(path)
        with V2StateStore(self.state).lock():
            with pytest.raises(UpdaterV2Error, match="updater_maintenance_active"):
                V2StateStore(self.state).require_idle()
        if path != self.previous:
            assert phase == "VERIFYING"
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
    with ZipFile(candidate, "w") as archive:
        archive.writestr("__main__.py", "print('trial candidate process')\n")
    record["transaction"].update({
        "candidate": {"version": "0.2.0", "pyz_sha256": hashlib.sha256(candidate.read_bytes()).hexdigest()},
        "boot_sha256": bootstrap._boot_sha256(),
        "deadline_monotonic": int(time.monotonic() + 60),
    })
    write_record(activation, record)
    return state, releases, previous, candidate, activation, record


def test_switch_single_claim_keeps_predecessor_and_commits_only_after_ipc(ready_switch, tmp_path):
    state, releases, previous, candidate, activation, record = ready_switch
    runtime = IsolatedRuntime(state, releases, previous)
    assert bootstrap.activate_trial(state, releases, runtime, host_root=tmp_path) == {
        "phase": "COMMITTED", "recovery_required": False,
    }
    assert runtime.restarts == [candidate]
    assert bootstrap.select_updater(state, releases)[0] == candidate
    assert json.loads(activation.read_bytes()) == {
        **record, "phase": "COMMITTED", "accepted": record["transaction"]["candidate"],
    }
    assert previous.is_file()
    with pytest.raises(bootstrap.BootstrapError, match="updater_trial_not_armed"):
        bootstrap.activate_trial(state, releases, runtime, host_root=tmp_path)
    assert runtime.restarts == [candidate]
    with V2StateStore(state).lock():
        V2StateStore(state).require_idle()


@pytest.mark.parametrize("fault", ["candidate_self_test", "candidate_start", "wrong_ipc_identity", "candidate_missing"])
def test_failed_switch_uses_verified_predecessor_and_preserves_watermark(ready_switch, tmp_path, fault):
    state, releases, previous, candidate, activation, record = ready_switch
    runtime = IsolatedRuntime(state, releases, previous, fault=fault)
    if fault == "candidate_missing":
        candidate.unlink()
    assert bootstrap.activate_trial(state, releases, runtime, host_root=tmp_path) == {
        "phase": "ROLLED_BACK", "recovery_required": False,
    }
    assert runtime.restarts == (
        [candidate, previous] if fault in {"candidate_start", "wrong_ipc_identity"} else [previous]
    )
    assert json.loads(activation.read_bytes()) == {**record, "phase": "ROLLED_BACK"}
    installed = json.loads((state / bootstrap.INSTALLED_RECORD).read_bytes())
    assert installed["updater_version"] == "0.1.0"
    assert installed["highest_accepted_version"] == "0.2.0"


def test_cut_after_candidate_install_record_restores_on_new_controller(ready_switch, tmp_path, monkeypatch):
    state, releases, previous, candidate, activation, record = ready_switch
    runtime = IsolatedRuntime(state, releases, previous)
    write = bootstrap._write_record

    class PowerCut(BaseException):
        pass

    def interrupt(*args):
        if args[2] == bootstrap.ACTIVATION_RECORD and args[3]["phase"] == "COMMITTED":
            raise PowerCut
        write(*args)

    with monkeypatch.context() as context:
        context.setattr(bootstrap, "_write_record", interrupt)
        with pytest.raises(PowerCut):
            bootstrap.activate_trial(state, releases, runtime, host_root=tmp_path)
    assert json.loads(activation.read_bytes())["phase"] == "COMMITTING"
    assert json.loads((state / bootstrap.INSTALLED_RECORD).read_bytes())["updater_version"] == "0.2.0"
    assert runtime.restarts == [candidate]
    with V2StateStore(state).lock():
        with pytest.raises(UpdaterV2Error, match="updater_maintenance_active"):
            V2StateStore(state).require_idle()
    retry = IsolatedRuntime(state, releases, previous, fault="predecessor_health")
    with pytest.raises(bootstrap.BootstrapError, match="fixture_predecessor_unsafe"):
        bootstrap.resume_recovery(state, releases, retry)
    assert json.loads(activation.read_bytes()) == {**record, "phase": "RESTORING"}
    assert json.loads((state / bootstrap.INSTALLED_RECORD).read_bytes())["updater_version"] == "0.2.0"
    retry.fault = None
    assert bootstrap.resume_recovery(state, releases, retry)["phase"] == "ROLLED_BACK"
    assert json.loads((state / bootstrap.INSTALLED_RECORD).read_bytes())["updater_version"] == "0.1.0"


def test_orphaned_switch_cannot_start_candidate_on_socket_restart(ready_switch):
    state, releases, previous, _, activation, record = ready_switch
    write_record(activation, {**record, "phase": "SWITCHING"})
    assert bootstrap.select_updater(state, releases, ipc=True) == (previous, "RESTORING")


def test_enrolled_host_with_missing_activation_fails_closed(host):
    state, _, _, _, _ = host
    write_record(state / "updater-bootstrap.json", {})
    with V2StateStore(state).lock():
        assert V2StateStore(state).read_transaction_snapshot()[1] is None
        with pytest.raises(UpdaterV2Error, match="updater_activation_record_missing"):
            V2StateStore(state).require_idle()


class Interrupted(BaseException):
    pass


@pytest.mark.parametrize(("record_name", "written_phase", "after", "remaining_phase"), [
    (bootstrap.ACTIVATION_RECORD, "STARTING", True, "STARTING"),
    (bootstrap.ACTIVATION_RECORD, "SWITCHING", True, "SWITCHING"),
    (bootstrap.ACTIVATION_RECORD, "VERIFYING", True, "VERIFYING"),
    (bootstrap.ACTIVATION_RECORD, "COMMITTING", True, "COMMITTING"),
    (bootstrap.INSTALLED_RECORD, "0.2.0", False, "COMMITTING"),
    (bootstrap.INSTALLED_RECORD, "0.2.0", True, "COMMITTING"),
    (bootstrap.ACTIVATION_RECORD, "COMMITTED", False, "COMMITTING"),
    (bootstrap.ACTIVATION_RECORD, "COMMITTED", True, "COMMITTED"),
])
def test_reboot_reconciles_each_switch_boundary(
    ready_switch, tmp_path, monkeypatch, record_name, written_phase, after, remaining_phase,
):
    state, releases, previous, candidate, activation, trial = ready_switch
    runtime = IsolatedRuntime(state, releases, previous)
    write = bootstrap._write_record

    def interrupt(root, directory, name, record):
        is_boundary = name == record_name and record.get("phase", record.get("updater_version")) == written_phase
        if is_boundary and not after:
            raise Interrupted
        write(root, directory, name, record)
        if is_boundary:
            raise Interrupted

    with monkeypatch.context() as context:
        context.setattr(bootstrap, "_write_record", interrupt)
        with pytest.raises(Interrupted):
            bootstrap.activate_trial(state, releases, runtime, host_root=tmp_path)

    assert json.loads(activation.read_bytes())["phase"] == remaining_phase
    changed_boot = "f" * 64
    assert trial["transaction"]["boot_sha256"] != changed_boot
    monkeypatch.setattr(bootstrap, "_boot_sha256", lambda: changed_boot)
    retry = IsolatedRuntime(state, releases, previous)
    committed = remaining_phase == "COMMITTED"
    outcome = "COMMITTED" if committed else "ROLLED_BACK"
    selected = candidate if committed else previous
    assert bootstrap.select_updater(state, releases, ipc=True) == (
        selected, "COMMITTED" if committed else "RESTORING",
    )
    assert bootstrap.resume_recovery(state, releases, retry) == {"phase": outcome, "recovery_required": False}
    assert retry.restarts == ([] if committed else [previous])
    terminal_bytes = activation.read_bytes()
    assert bootstrap.resume_recovery(state, releases, retry, force=True)["phase"] == outcome
    assert activation.read_bytes() == terminal_bytes
    installed = json.loads((state / bootstrap.INSTALLED_RECORD).read_bytes())
    assert installed["updater_version"] == ("0.2.0" if committed else "0.1.0")
    assert installed["highest_accepted_version"] == "0.2.0"
    with pytest.raises(bootstrap.BootstrapError, match="updater_trial_not_armed"):
        bootstrap.activate_trial(state, releases, retry, host_root=tmp_path)


@pytest.mark.parametrize("phase", ["COMMITTED", "ROLLED_BACK"])
def test_terminal_rename_requires_directory_sync_before_success(ready_switch, tmp_path, monkeypatch, phase):
    state, releases, previous, candidate, activation, _ = ready_switch
    runtime = IsolatedRuntime(state, releases, previous)
    sync = os.fsync

    def fail_terminal_sync(fd):
        if stat.S_ISDIR(os.fstat(fd).st_mode) and json.loads(activation.read_bytes())["phase"] == phase:
            raise OSError("fixture directory sync failed after rename")
        sync(fd)

    with monkeypatch.context() as context:
        context.setattr(bootstrap.os, "fsync", fail_terminal_sync)
        with pytest.raises(OSError, match="fixture directory sync failed"):
            if phase == "COMMITTED":
                bootstrap.activate_trial(state, releases, runtime, host_root=tmp_path)
            else:
                bootstrap.resume_recovery(state, releases, runtime, force=True)
        assert json.loads(activation.read_bytes())["phase"] == phase
        with pytest.raises(OSError, match="fixture directory sync failed"):
            bootstrap.resume_recovery(state, releases, runtime, force=True)
        with V2StateStore(state).lock():
            with pytest.raises(UpdaterV2Error, match="updater_activation_unavailable"):
                V2StateStore(state).require_idle()

    restarts = runtime.restarts.copy()
    assert bootstrap.resume_recovery(state, releases, runtime, force=True)["phase"] == phase
    assert runtime.restarts == restarts == ([candidate] if phase == "COMMITTED" else [previous])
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
    assert bootstrap.activate_trial(state, releases, runtime, host_root=tmp_path)["phase"] == outcome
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


@pytest.mark.parametrize("cut", ["normal", "before", "after", "written", "recovery", "fork"])
def test_ipc_switch_process_output(ready_switch, tmp_path, cut):
    state, releases, _, _, activation, record = ready_switch
    write_record(activation, {**record, "phase": "SWITCHING"})
    # The lock holder is a separate process. The fork child stays alive across owner death.
    controller = subprocess.Popen(
        [sys.executable, "-c", """
import os, sys
from pathlib import Path
import n3w_t1_core_updater_bootstrap as b
from contextlib import nullcontext
root = Path(sys.argv[1])
with b._controller(root), (nullcontext() if sys.argv[2] == 'recovery' else b._controller(root, switch=True)):
    if sys.argv[2] == 'fork' and os.fork() == 0:
        os.close(1)
        sys.stdin.read()
        os._exit(0)
    print('ready', flush=True)
    sys.stdin.read()
""", str(state), cut], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True,
        env={**os.environ, "PYTHONPATH": str(ROOT / "tools")},
    )
    try:
        assert controller.stdout.readline() == "ready\n"
        if cut == "fork":
            controller.kill()
            controller.wait(timeout=5)
        command = [sys.executable, "-c", """
import os, sys, time
from pathlib import Path
import n3w_t1_core_updater_bootstrap as b
state, releases = map(Path, sys.argv[1:3])
pid, cut = int(sys.argv[3]), sys.argv[4]
probe, write, execute = b._switch_held, b._write_record, os.execv
def kill():
    os.kill(pid, 9)
    for _ in range(500):
        if not probe(state):
            return
        time.sleep(.005)
    raise RuntimeError('switch lock not released')
def check(root):
    if cut == 'before':
        kill()
    held = probe(root)
    if cut == 'after' and held:
        kill()
    return held
def publish(*args):
    write(*args)
    if cut == 'written' and args[-1]['phase'] == 'VERIFYING':
        kill()
def launch(*args):
    if cut == 'exec':
        kill()
    execute(*args)
b._switch_held, b._write_record, os.execv = check, publish, launch
sys.exit(b.main(['--serve-ipc'], state_root=state, releases=releases))
""", str(state), str(releases), str(controller.pid), cut]
        result = subprocess.run(command, text=True, capture_output=True, timeout=8,
                                env={**os.environ, "PYTHONPATH": str(ROOT / "tools")})
        assert result.returncode == 0, result.stderr
        if cut == "normal":
            assert result.stdout.strip() == "trial candidate process"
            second = subprocess.check_output(command, text=True, timeout=8,
                                             env={**os.environ, "PYTHONPATH": str(ROOT / "tools")})
            assert second.strip() == "accepted predecessor process"
        else:
            assert result.stdout.strip() == "accepted predecessor process"
            assert json.loads(activation.read_bytes())["phase"] == "RESTORING"
    finally:
        controller.stdin.close()
        controller.wait(timeout=5)
        controller.stdout.close()


@pytest.mark.parametrize("phase", ["COMMITTED", "ROLLED_BACK"])
@pytest.mark.parametrize("fault", ["missing", "unreadable", "digest_mismatch"])
def test_terminal_health_does_not_rewrite_accepted_history(ready_switch, tmp_path, phase, fault):
    state, releases, previous, candidate, activation, _ = ready_switch
    runtime = IsolatedRuntime(state, releases, previous, fault="candidate_start" if phase == "ROLLED_BACK" else None)
    assert bootstrap.activate_trial(state, releases, runtime, host_root=tmp_path)["phase"] == phase
    path = candidate if phase == "COMMITTED" else previous
    records = (activation, state / bootstrap.INSTALLED_RECORD)
    before = [p.read_bytes() for p in records]
    original = path.read_bytes()
    if fault == "missing":
        path.unlink()
    elif fault == "unreadable":
        path.chmod(0o666)
    else:
        path.write_bytes(b"not the accepted slot")
    code = "updater_accepted_program_" + fault
    assert bootstrap.resume_recovery(state, releases, runtime) == {
        "phase": phase, "recovery_required": True, "reason": code,
    }
    with pytest.raises(UpdaterV2Error, match=code):
        V2StateStore(state).require_idle()
    assert [p.read_bytes() for p in records] == before
    path.write_bytes(original)
    path.chmod(0o644)
    V2StateStore(state).require_idle()
