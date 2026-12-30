"""Offline R3 fault injection using real directory locks, replacements and IPC admission."""
import errno
import fcntl
import json
import os
import signal
import socket
import stat
import subprocess
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest.mock import patch

import pytest

from test_n3w_t1_core_updater_bootstrap import (
    ROOT, IsolatedRuntime, host, ready_switch, write_record,
)
import test_n3w_t1_core_updater_ha_recovery_deploy as deployment
from test_n3w_t1_core_updater_ha_recovery_deploy import package
from test_n3w_t1_kf199_option_c_product import _init_sandbox, _issue_review_ticket

import n3w_t1_core_updater_bootstrap as boot
import n3w_t1_core_updater_candidate_runtime as candidate
import n3w_t1_core_updater_controller as controller
import n3w_t1_core_updater_ha_ipc as ipc
import n3w_t1_core_updater_startup_contract as ledger
import n3w_t1_core_updater_systemd as systemd
from n3w_t1_core_updater_ha_usb_state import HaUsbStateStore
from n3w_t1_core_updater_v2_common import UpdaterV2Error
from n3w_t1_core_updater_v2_state import V2StateStore

UNIT = "fixture.service"
A = ledger.ACTIVATION_RECORD


def recover(runtime, **kwargs):
    return controller.resume_recovery(runtime.state, runtime.releases, runtime, expected_unit=UNIT, **kwargs)


def activate(runtime):
    return controller.activate_trial(runtime.state, runtime.releases, runtime, expected_unit=UNIT)


def cli(runtime):
    # Only the CLI entry check is stubbed. File ownership checks use the real uid.
    uid = os.geteuid()
    first = iter([0])
    with patch.object(os, "geteuid", lambda: next(first, uid)), patch.object(systemd, "HostRuntime", return_value=runtime):
        return boot.main([boot.ACTIVATE_COMMAND], state_root=runtime.state, releases=runtime.releases,
                         activate_unit=UNIT, recovery_unit=UNIT)


@pytest.mark.parametrize("fault", ["dir_eio", "before_handoff", "old_tx", "old_boot", "wrong_deadline"])
def test_m02_unacknowledged_ticket_never_executes(tmp_path, monkeypatch, fault):
    sb = _init_sandbox(tmp_path)
    state = sb.state_root
    runtime = IsolatedRuntime(state, sb.releases, sb.slots["1.0.0"][0])
    monkeypatch.setattr(boot, "_current_process_cgroup", lambda: "/" + UNIT)
    sync, replace = os.fsync, os.replace
    writes, synced = [], []

    def record(src, dst, **kw):
        replace(src, dst, **kw)
        if dst == A:
            writes.append(dst)

    def fsync(fd):
        if writes and stat.S_ISDIR(os.fstat(fd).st_mode):
            if fault == "dir_eio":
                raise OSError(errno.EIO, "issue")
            synced.append(A)
        sync(fd)

    monkeypatch.setattr(os, "replace", record)
    monkeypatch.setattr(os, "fsync", fsync)
    if fault == "dir_eio":
        with pytest.raises(ledger.BootstrapError) as raised:
            _issue_review_ticket(sb)
        assert raised.value.details == dict(stage="dir_fsync", file=A, errno=errno.EIO,
                                            transaction_id="tx-prodfix-0001", restart_forbidden=True)
    elif fault == "before_handoff":
        with patch.object(ledger, "publish_volatile", side_effect=SystemExit), pytest.raises(SystemExit):
            _issue_review_ticket(sb)
        assert synced == [A]
    else:
        ticket = _issue_review_ticket(sb)
        trial = ticket["trial"]
        if fault == "old_tx":
            trial["transaction_id"] = "tx-new-0002"
        elif fault == "old_boot":
            ledger.publish_volatile(state, "handoff", "0" * 64 + ledger.credential(ticket)[64:])
        else:
            trial["deadline_monotonic"] += 1
        write_record(state / A, ticket)
    before = ledger.read_volatile(state, "handoff")
    for _ in range(2):
        with pytest.raises(ledger.BootstrapError, match="updater_trial_handoff_missing"):
            activate(runtime)
        with pytest.raises(ledger.BootstrapError, match="updater_trial_handoff_missing"):
            boot.select_updater(state, sb.releases, ipc=True)
    assert runtime.restarts == [] and writes == [A]
    assert boot.readonly_inspect_state(state)["trial"]["remaining_attempts"] == 1
    assert ledger.read_volatile(state, "handoff") == before
    print(f"{fault} issue_A_writes=1 compensation=0 candidate_starts=0")


@pytest.mark.parametrize("corruption", ["mode", "parent", "hardlink", "symlink"])
def test_private_handoff_is_fail_closed(ready_switch, corruption):
    state, releases, previous, *_ = ready_switch
    path = ledger.runtime_path(state, "handoff")
    assert stat.S_IMODE(path.stat().st_mode) == 0o600 and stat.S_IMODE(path.parent.stat().st_mode) == 0o700
    if corruption == "mode":
        path.chmod(0o644)
    elif corruption == "parent":
        path.parent.chmod(0o755)
    elif corruption == "hardlink":
        os.link(path, state / "link")
    else:
        path.rename(state / "target")
        path.symlink_to(state / "target")
    with pytest.raises((ledger.BootstrapError, OSError)):
        boot.select_updater(state, releases, ipc=True)
    assert boot.readonly_inspect_state(state)["trial"]["remaining_attempts"] == 1


def fresh_client(state, reason):
    command = """
import os, sys
from pathlib import Path
sys.path.insert(0, sys.argv[1])
import n3w_t1_core_updater_ha_ipc as frozen_ipc
frozen_ipc.require_ha_writes = lambda: None
from n3w_t1_core_updater_ha_ipc import HaUsbIpcExecutor
from n3w_t1_core_updater_ha_usb_state import HaUsbStateStore
from n3w_t1_core_updater_v2_common import UpdaterV2Error
from n3w_t1_core_updater_v2_state import V2StateStore
state = Path(sys.argv[2])
events = []
executor = HaUsbIpcExecutor(store=HaUsbStateStore(state), admission_resolver=events.append)
def claim():
    store = V2StateStore(state)
    with store.lock():
        store.require_idle()
for op in (claim, lambda: executor.submit("PREPARE", "a"*64), lambda: executor.submit("INSTALL", "a"*64)):
    try:
        op()
    except UpdaterV2Error as exc:
        assert str(exc) == sys.argv[3], exc
    else:
        raise AssertionError("admitted")
assert events == []
print("new_ipc_pid", os.getpid(), sys.argv[3], "business_events=0")
"""
    subprocess.run([sys.executable, "-I", "-c", command, ROOT / "tools", state, reason], timeout=8, check=True)


def test_m01_commit_eio_simultaneous_timer_onfailure_and_new_ipc(ready_switch, monkeypatch, capsys):
    # Exercise the frozen engine behind the first-release write policy.
    monkeypatch.setattr("n3w_t1_core_updater_ha_ipc.require_ha_writes", lambda: None)
    state, releases, previous, target, activation, ticket = ready_switch
    runtime = IsolatedRuntime(state, releases, previous)
    sync, replace = os.fsync, os.replace
    writes = []

    def record(src, dst, **kw):
        replace(src, dst, **kw)
        if dst == A:
            writes.append(json.loads(activation.read_bytes())["trial"])

    def fault(fd):
        if writes and writes[-1] is None and stat.S_ISDIR(os.fstat(fd).st_mode):
            raise OSError(errno.EIO, "terminal")
        sync(fd)

    monkeypatch.setattr(os, "replace", record)
    with patch.object(os, "fsync", fault):
        assert cli(runtime) == 1
    err = capsys.readouterr().err.splitlines()
    assert err[0] == "updater_persist_failed_dir_fsync"
    assert json.loads(err[1]) == dict(stage="dir_fsync", file=A, errno=errno.EIO,
                                      transaction_id=ticket["trial"]["transaction_id"], restart_forbidden=True)
    before = ledger.read_volatile(state, "handoff")
    assert before and json.loads(activation.read_bytes())["trial"] is None
    server = ipc.UnixSocketHaOtaServer(
        dispatcher=None, path=state / "unused.sock", state_root=state, expected_peer_uid=os.getuid(),
        self_slot_sha256=ticket["trial"]["candidate"]["pyz_sha256"],
        trial_tx_id=ticket["trial"]["transaction_id"], trial_deadline_monotonic=time.monotonic() - 1,
    )
    assert server._trial_expired_without_commit() and server.trial_tx_id is not None
    barrier = threading.Barrier(3)

    def arrive(force):
        barrier.wait(timeout=5)
        return recover(runtime, force=force)["outcome"]

    # Both systemd triggers use the same resume command. Also test manual force.
    with ThreadPoolExecutor(3) as pool:
        assert list(pool.map(arrive, (False, False, True))) == ["READ_ONLY"] * 3
    reason = "updater_terminal_sync_unconfirmed"
    assert capsys.readouterr().err.count(reason) == 3
    events = []
    executor = ipc.HaUsbIpcExecutor(store=HaUsbStateStore(state), admission_resolver=events.append)
    with pytest.raises(UpdaterV2Error, match=reason):
        executor.submit("PREPARE", "a"*64)
    assert events == []
    assert boot.select_updater(state, releases, ipc=True)[0] == target
    fresh_client(state, reason)
    assert len(writes) == 2 and writes[0]["remaining_attempts"] == 0 and writes[1] is None
    assert ledger.read_volatile(state, "handoff") == before and runtime.restarts == [target]
    print("commit EIO exit=1 timer+OnFailure+force=READ_ONLY warnings=3 terminal_A_writes=1 business_events=0")


def test_m01_sigkill_after_sync_before_cleanup_and_reboot(ready_switch, monkeypatch, capsys):
    state, releases, previous, target, activation, ticket = ready_switch
    runtime = IsolatedRuntime(state, releases, previous)
    pid = os.fork()
    if pid == 0:
        try:
            ledger.finish_handoff = lambda *_: os.kill(os.getpid(), signal.SIGKILL)
            activate(runtime)
        finally:
            os._exit(2)
    assert os.waitstatus_to_exitcode(os.waitpid(pid, 0)[1]) == -signal.SIGKILL
    assert json.loads(activation.read_bytes())["accepted"] == ticket["trial"]["candidate"]
    assert recover(runtime)["outcome"] == "READ_ONLY"
    assert "updater_terminal_sync_unconfirmed" in capsys.readouterr().err
    fresh_client(state, "updater_terminal_sync_unconfirmed")
    ledger.runtime_path(state, "handoff").unlink()
    monkeypatch.setattr(boot, "_boot_sha256", lambda: "1"*64)
    assert recover(runtime)["outcome"] == "NOOP"
    boot.require_updater_idle(state, releases=releases, self_slot_path=target)
    assert runtime.restarts == []
    print("SIGKILL after dir_fsync: READ_ONLY until simulated reboot, verified NOOP")


@pytest.mark.parametrize("case,code", [
    ("commit", 0), ("rollback", 10), ("unproved", 1), ("delegate_error", 1),
    ("delegate_timeout", 1), ("timeout", 10), ("probe_timeout", 10), ("ipc_health_unverified", 10),
])
def test_activation_exit_and_systemd_success_set(ready_switch, case, code, capsys):
    state, releases, previous, target, activation, ticket = ready_switch
    fault = None if case in {"commit", "ipc_health_unverified"} else "candidate_self_test"
    runtime = IsolatedRuntime(state, releases, previous, fault=fault)
    if case == "unproved":
        def forged():
            write_record(activation, {**ticket, "trial": None})
        runtime.trigger_recovery_unit = forged
    if case == "delegate_error":
        def failed():
            raise ledger.BootstrapError("updater_recovery_unit_start_failed")
        runtime.trigger_recovery_unit = failed
    if case == "delegate_timeout":
        def stalled(cmd, seconds):
            assert cmd[-2:] == ["start", boot.RECOVERY_SERVICE]
            raise subprocess.TimeoutExpired(cmd, seconds)
        runtime.trigger_recovery_unit = systemd.HostRuntime(query_runner=stalled).trigger_recovery_unit
    if case == "ipc_health_unverified":
        verify_ipc = runtime.verify_ipc
        host_runtime = systemd.HostRuntime(verify_ipc_timeout_s=0)

        def failed_probe(path):
            if path == previous:
                return verify_ipc(path)
            assert path == target
            with patch.object(host_runtime, "_running_identity"), patch.object(
                host_runtime, "_probe_ipc", side_effect=ledger.BootstrapError("fixture_probe_failed"),
            ):
                return host_runtime.verify_ipc(path)
        runtime.verify_ipc = failed_probe
    if case in {"timeout", "probe_timeout"}:
        verify = runtime.verify_slot
        run_probe = systemd.HostRuntime._run  # capture before cli substitutes the runtime constructor

        def timeout(path):
            if path == target:
                if case == "probe_timeout":
                    with patch.object(subprocess, "run", side_effect=subprocess.TimeoutExpired("probe", 8)):
                        return run_probe(("probe",))
                raise ledger.BootstrapError("updater_runtime_command_timeout")
            return verify(path)
        runtime.verify_slot = timeout
    with patch.object(runtime, "trigger_recovery_unit", wraps=runtime.trigger_recovery_unit) as delegate:
        assert cli(runtime) == code
        assert delegate.call_count == int(case != "commit")
    captured = capsys.readouterr()
    if case in {"delegate_error", "delegate_timeout"}:
        reason = "updater_recovery_unit_start_failed" if case == "delegate_error" else "updater_runtime_command_timeout"
        assert reason in captured.err and not captured.out
        assert boot.readonly_inspect_state(state)["trial"]["remaining_attempts"] == 0
    else:
        result = json.loads(captured.out)
        assert result["outcome"] == {0: "COMMITTED", 10: "ROLLED_BACK", 1: "FAILED"}[code]
        assert result["transaction_id"] == ticket["trial"]["transaction_id"]
        reason = result["reason"]
        if case in {"timeout", "probe_timeout"}:
            assert reason == "updater_runtime_command_timeout"
        if case == "ipc_health_unverified":
            assert reason == "updater_ipc_health_unverified"
    service = (ROOT / "infra/n3w-t1/systemd/n3w-t1-updater-activate.service").read_text().splitlines()
    assert [line for line in service if line.startswith("SuccessExitStatus=")] == ["SuccessExitStatus=10"]
    assert "OnFailure=n3w-t1-updater-recovery.service" in service
    if code == 10:
        expected = [target, previous] if case == "ipc_health_unverified" else [previous]
        assert runtime.restarts == expected
        assert ledger.read_volatile(state, "handoff") == "rolled " + ledger.binding(ticket)
        assert recover(runtime)["outcome"] == "NOOP" and runtime.restarts == expected
    print(case, reason, "exit", code, "OnFailure by unit semantics", code not in {0, 10})


@pytest.mark.parametrize("cut", ["expired", "consuming_before_write", "consuming_after_write"])
def test_revoke_after_launcher_cut_delegates_once(ready_switch, cut, capsys):
    state, releases, previous, _, activation, ticket = ready_switch
    runtime = IsolatedRuntime(state, releases, previous)
    restart = runtime.controlled_restart_ipc
    write = ledger._write_record_staged

    def interrupted(*args, **kwargs):
        if cut == "consuming_after_write":
            write(*args, **kwargs)
        raise SystemExit

    def switch(root, *, caller_role, **kwargs):
        if caller_role == "recovery":
            return restart(root, caller_role=caller_role, **kwargs)
        if cut == "expired":
            # Pass initial selection, then expire just before the 1 -> 0 write.
            with patch.object(boot, "_trial_live_v2", side_effect=[True, False]):
                assert boot.select_updater(root, releases, ipc=True)[0] == previous
            current = json.loads(activation.read_bytes())["trial"]
            assert current["remaining_attempts"] == 0
            assert current["deadline_monotonic"] < ticket["trial"]["deadline_monotonic"]
            assert ledger.read_volatile(root, "handoff") == ledger.credential(ticket)
            raise ledger.BootstrapError("updater_trial_expired")
        with patch.object(ledger, "_write_record_staged", interrupted), pytest.raises(SystemExit):
            boot.select_updater(root, releases, ipc=True)
        assert ledger.read_volatile(root, "handoff") == ledger.binding(ticket) + " consuming"
        assert json.loads(activation.read_bytes())["trial"]["remaining_attempts"] == int(cut == "consuming_before_write")
        raise ledger.BootstrapError("updater_runtime_command_failed")

    runtime.controlled_restart_ipc = switch
    with patch.object(runtime, "trigger_recovery_unit", wraps=runtime.trigger_recovery_unit) as delegate:
        assert cli(runtime) == 10
        delegate.assert_called_once_with()
    result = json.loads(capsys.readouterr().out)
    assert result["outcome"] == "ROLLED_BACK" and not result["recovery_required"]
    assert result["reason"] == ("updater_trial_expired" if cut == "expired" else "updater_runtime_command_failed")
    assert result["transaction_id"] == ticket["trial"]["transaction_id"]
    assert runtime.restarts == [previous]
    assert json.loads(activation.read_bytes()) == {**ticket, "trial": None}
    assert ledger.read_volatile(state, "handoff") == "rolled " + ledger.binding(ticket)
    print(cut, result["outcome"], result["reason"], "exit=10 delegation=1")


@pytest.mark.parametrize("bad", [
    "missing", "other_tx", "other_boot", "rolled", "truncated", "bad_attempts",
    "zero_deadline", "suffix", "trailing_newline", "empty", "non_ascii",
])
def test_invalid_revoke_handoff_never_delegates(ready_switch, bad):
    state, releases, previous, _, activation, ticket = ready_switch
    runtime = IsolatedRuntime(state, releases, previous)
    path = ledger.runtime_path(state, "handoff")
    binding = ledger.binding(ticket)
    original = ledger.credential(ticket)
    before = activation.read_bytes(), (state / ledger.INSTALLED_RECORD).read_bytes()

    def fail_after_entry(path_to_slot):
        # The exact entry check has passed. Only the revocation path sees this fault.
        if bad == "missing":
            path.unlink()
        elif bad == "non_ascii":
            path.write_bytes(bytes([255]))
        else:
            value = {
                "other_tx": original.replace(ticket["trial"]["transaction_id"], "other-transaction"),
                "other_boot": "0" * 64 + original[64:],
                "rolled": "rolled " + binding,
                "truncated": binding + " ",
                "bad_attempts": binding + " 123:2",
                "zero_deadline": binding + " 0:1",
                "suffix": binding + " consuming extra",
                "trailing_newline": original + "\n",
                "empty": "",
            }[bad]
            ledger.publish_volatile(state, "handoff", value)
        raise ledger.BootstrapError("fixture_candidate_self_test_failed")

    runtime.verify_slot = fail_after_entry
    with patch.object(runtime, "trigger_recovery_unit") as delegate:
        with pytest.raises(ledger.BootstrapError, match="^updater_trial_handoff_missing$") as caught:
            activate(runtime)
        assert caught.value.details == {"restart_forbidden": True}
        delegate.assert_not_called()
    assert runtime.restarts == []
    assert before == (activation.read_bytes(), (state / ledger.INSTALLED_RECORD).read_bytes())


def test_recovery_noop_waiting_stale_and_busy_summary(ready_switch, capsys):
    state, releases, previous, _, activation, ticket = ready_switch
    runtime = IsolatedRuntime(state, releases, previous)
    before = {path: path.read_bytes() for path in state.iterdir()}
    token = ledger.read_volatile(state, "handoff")
    assert recover(runtime)["outcome"] == "WAITING"
    assert recover(runtime, expected_tx_id="stale-0001", force=True)["outcome"] == "STALE_TX_IGNORED"
    old = {**ticket, "trial": {**ticket["trial"], "transaction_id": "old-0001"}}
    with boot._locked_state(state):
        ledger.finish_handoff(state, old, rollback=True)
    assert ledger.read_volatile(state, "handoff") == token
    logs = []
    with boot._locked_state(state):
        for _ in range(3):
            started = time.monotonic()
            assert recover(runtime)["outcome"] == "DEFERRED_BUSY"
            assert 1.9 <= time.monotonic() - started < 4
            logs.append(capsys.readouterr().err)
    assert "INFO" in logs[0] and not logs[1] and "WARNING" in logs[2] and "rounds=3" in logs[2]
    assert "wait_ms=" in logs[2] and f"holder={os.getpid()}:" in logs[2]
    assert recover(runtime)["outcome"] == "WAITING"
    summary = capsys.readouterr().err
    assert "recovered rounds=3" in summary
    assert before == {path: path.read_bytes() for path in state.iterdir()}
    assert recover(runtime, force=True)["outcome"] == "ROLLED_BACK"
    after = {path: path.read_bytes() for path in state.iterdir()}
    assert recover(runtime)["outcome"] == "NOOP" and runtime.restarts == [previous]
    assert after == {path: path.read_bytes() for path in state.iterdir()}
    print("WAITING STALE_TX_IGNORED DEFERRED_BUSY x3 NOOP", "".join(logs), summary)


def test_candidate_activation_long_maintenance_short_lock_and_systemctl(package, tmp_path, monkeypatch, host):
    source, _, _, _, ticket = host
    root = tmp_path / "host"
    state = root / ledger.STATE_ROOT.relative_to("/")
    deploy = deployment.deploy
    releases = root / ledger.RELEASES_ROOT.relative_to("/")
    previous = releases / "0.1.0" / deploy.ARCHIVE
    base = tmp_path / "bootstrap"
    deploy.build_updater_bootstrap(ROOT, package[2], base)
    lock = root / "var/lib/n3w-t1-maintenance/.maintenance.lock"
    outer = candidate._activate_candidate_runtime_locked
    monitor = candidate._activation_monitoring_digest
    calls = []

    def check_reservation():
        assert not ledger.is_state_dir_lock_held()
        with lock.open() as stream, pytest.raises(BlockingIOError):
            fcntl.flock(stream, fcntl.LOCK_EX | fcntl.LOCK_NB)

    def held(*args, **kw):
        check_reservation()
        previous.parent.mkdir(parents=True)
        launcher = root / deploy.DESTINATIONS[deploy.ARCHIVE]
        launcher.rename(previous)
        launcher.write_bytes((base / deploy.ARCHIVE).read_bytes())
        launcher.chmod(0o644)
        for unit in deploy.BOOTSTRAP_UNITS:
            path = root / "etc/systemd/system" / unit
            path.write_bytes((base / unit).read_bytes())
            path.chmod(0o644)
        write_record(state / "updater-bootstrap.json", json.loads((base / deploy.MANIFEST).read_bytes()))
        digest = deployment.sha256_bytes(previous.read_bytes())
        ticket["accepted"]["pyz_sha256"] = digest
        write_record(state / A, {**ticket, "trial": None})
        installed = json.loads((source / ledger.INSTALLED_RECORD).read_bytes())
        write_record(state / ledger.INSTALLED_RECORD, {**installed, "updater_pyz_sha256": digest})
        calls.append(time.monotonic())
        result = outer(*args, **kw)
        check_reservation()
        return result

    def slow(runtime):
        check_reservation()
        fresh_client(state, "updater_registered_maintenance_busy")
        time.sleep(30.1)
        check_reservation()
        start = time.monotonic()
        assert recover(IsolatedRuntime(state, releases, previous))["outcome"] == "NOOP"
        elapsed = time.monotonic() - start
        assert elapsed < 2 and start - calls[0] > 30
        print(f"maintenance={start-calls[0]:.3f}s recovery={elapsed:.4f}s")
        return monitor(runtime)

    monkeypatch.setattr(boot, "_current_process_cgroup", lambda: "/" + UNIT)
    monkeypatch.setattr(candidate, "_activate_candidate_runtime_locked", held)
    monkeypatch.setattr(candidate, "_activation_monitoring_digest", slow)
    deployment.test_candidate_runtime_activation_is_transaction_idle_and_self_tested(package, tmp_path, monkeypatch)
    assert len(calls) == 1
    with lock.open() as stream:
        fcntl.flock(stream, fcntl.LOCK_EX | fcntl.LOCK_NB)
    print("maintenance acquired once, systemctl=2 inside_state_dir_lock=0, no slow host calls under short lock")


@pytest.mark.parametrize("stage", ["prepare", "write", "file_fsync", "pre_replace_check", "replace", "dir_fsync"])
def test_atomic_write_preserves_first_fault_and_never_replaces_twice(host, stage, monkeypatch):
    state, _, _, activation, record = host
    write_record(activation, {**record, "trial": None})
    before = activation.read_bytes()
    replacements = []
    original = os.replace
    sync = os.fsync

    def fail(*args, **kwargs):
        raise OSError(errno.EIO, stage)

    def replace(src, dst, **kwargs):
        replacements.append(dst)
        if stage == "replace":
            fail()
        original(src, dst, **kwargs)

    def inject(fd):
        if stage == "dir_fsync" and stat.S_ISDIR(os.fstat(fd).st_mode):
            fail()
        sync(fd)

    with boot._locked_state(state) as directory:
        monkeypatch.setattr(os, "replace", replace)
        if stage == "prepare":
            monkeypatch.setattr(os, "fchmod", fail)
        if stage == "write":
            monkeypatch.setattr(json, "dump", fail)
        monkeypatch.setattr(os, "fsync", fail if stage == "file_fsync" else inject)
        with pytest.raises(ledger.BootstrapError) as raised:
            ledger._write_record_staged(state, directory, A, record,
                                        pre_replace_check=fail if stage == "pre_replace_check" else None)
    assert raised.value.details == dict(file=A, stage=stage, errno=errno.EIO, restart_forbidden=True,
                                        transaction_id=record["trial"]["transaction_id"])
    assert replacements == ([A] if stage in {"replace", "dir_fsync"} else [])
    if stage != "dir_fsync":
        assert activation.read_bytes() == before
    assert not list(state.glob(".updater-activation-*"))


@pytest.mark.parametrize("after_replace", [False, True])
def test_consume_interruption_cannot_launch_or_rearm(ready_switch, after_replace):
    state, releases, previous, _, activation, _ = ready_switch
    write = ledger._write_record_staged

    def interrupt(*args, **kwargs):
        if after_replace:
            write(*args, **kwargs)
        raise SystemExit

    with patch.object(ledger, "_write_record_staged", interrupt), pytest.raises(SystemExit):
        boot.select_updater(state, releases, ipc=True)
    assert json.loads(activation.read_bytes())["trial"]["remaining_attempts"] == int(not after_replace)
    if after_replace:
        assert boot.select_updater(state, releases, ipc=True)[0] == previous
    else:
        with pytest.raises(ledger.BootstrapError, match="updater_trial_handoff_missing"):
            boot.select_updater(state, releases, ipc=True)
    assert recover(IsolatedRuntime(state, releases, previous), force=True)["outcome"] == "ROLLED_BACK"


@pytest.mark.parametrize("blank", [True, False])
def test_factory_reuses_or_acquires_real_maintenance_lock(tmp_path, blank):
    from n3w_t1_core_updater_self_update import registered_maintenance_idle

    directory = tmp_path / "var/lib/n3w-t1-maintenance"
    if not blank:
        directory.mkdir(mode=0o700, parents=True)

    def held(*args, **kwargs):
        with (directory / ".maintenance.lock").open() as stream, pytest.raises(BlockingIOError):
            fcntl.flock(stream, fcntl.LOCK_EX | fcntl.LOCK_NB)
        return {"held": True}

    with registered_maintenance_idle(tmp_path, allow_missing_on_blank_host=blank):
        if blank:
            directory.mkdir(mode=0o700, parents=True)
        with patch.object(candidate, "_activate_candidate_runtime_locked", held):
            assert candidate.activate_candidate_runtime(tmp_path, "fixture", root=tmp_path)["held"]


@pytest.fixture
def idle_host(host):
    state, releases, previous, activation, record = host
    write_record(activation, {**record, "trial": None})
    return IsolatedRuntime(state, releases, previous)


def test_idle_hash_outside_state_lock(idle_host, monkeypatch, capsys):
    monkeypatch.setattr(boot, "_current_process_cgroup", lambda: "/" + UNIT)
    verify = boot._check_accepted_slot

    def check(releases, slot):
        assert ledger.is_state_dir_lock_held() is False
        return verify(releases, slot)

    with patch.object(boot, "_check_accepted_slot", side_effect=check) as verified:
        for reason in (None, "updater_slot_digest_mismatch", "updater_accepted_slot_missing"):
            if reason == "updater_slot_digest_mismatch":
                idle_host.previous.write_bytes(b"corrupt")
            elif reason:
                idle_host.previous.unlink()
            result = recover(idle_host)
            assert result["outcome"] == "NOOP"
            assert result["accepted_slot_available"] is (reason is None)
            assert result["accepted_slot_error"] == reason
            assert capsys.readouterr().err.strip() == (reason or "")
        assert verified.call_count == 3


@pytest.fixture
def activated_socket(idle_host, monkeypatch):
    path = idle_host.state / "ipc"
    monkeypatch.setenv("LISTEN_PID", str(os.getpid()))
    monkeypatch.setenv("LISTEN_FDS", "1")
    monkeypatch.setattr(boot, "_current_process_cgroup", lambda: "/" + boot.IPC_SERVICE)
    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as listener:
        listener.bind(str(path))
        listener.listen(1)
        if listener.fileno() == 3:
            yield path
            return
        saved = os.dup(3)
        try:
            os.dup2(listener.fileno(), 3)
            yield path
        finally:
            os.dup2(saved, 3)
            os.close(saved)


def test_ipc_waits_for_short_lock(idle_host, activated_socket, capsys):
    locked = threading.Event()

    def hold():
        with boot._locked_state(idle_host.state):
            locked.set()
            time.sleep(0.15)

    with ThreadPoolExecutor(1) as pool, patch.object(os, "execve", side_effect=SystemExit) as launch:
        task = pool.submit(hold)
        assert locked.wait(2)
        start = time.monotonic()
        with pytest.raises(SystemExit):
            boot.main(["--serve-ipc"], state_root=idle_host.state, releases=idle_host.releases,
                      ipc_socket=activated_socket)
        assert 0.1 <= time.monotonic() - start < 2
        task.result()
        launch.assert_called_once()
        assert launch.call_args.args[1] == (sys.executable, "-I", str(idle_host.previous), "--serve-ipc")
        assert not capsys.readouterr().err


def test_ipc_busy_timeout_reports_holder(idle_host, activated_socket, capsys):
    with boot._locked_state(idle_host.state), patch.object(os, "execve") as launch:
        assert boot.main(["--serve-ipc"], state_root=idle_host.state, releases=idle_host.releases,
                         ipc_socket=activated_socket) == 1
        launch.assert_not_called()
    code, raw = capsys.readouterr().err.splitlines()
    assert code == "updater_state_lock_busy"
    details = json.loads(raw)
    assert 1900 <= details["wait_ms"] < 4000
    assert details["holder"] == f"{os.getpid()}:{Path('/proc/self/comm').read_text().strip()}"


def test_busy_non_ipc_and_unauthorized_ipc(idle_host, monkeypatch, capsys):
    monkeypatch.delenv("LISTEN_PID", raising=False)
    state = idle_host.state
    before = {p: p.read_bytes() for p in state.iterdir()}
    options = dict(state_root=state, releases=idle_host.releases)
    with boot._locked_state(state), patch.object(os, "execve", side_effect=SystemExit) as launch:
        with patch.object(boot, "_locked_state", wraps=boot._locked_state) as lock:
            assert boot.main(["--serve-ipc"], **options) == 1
            assert capsys.readouterr().err.strip() == "updater_ipc_socket_activation_required"
            lock.assert_not_called()
        start = time.monotonic()
        assert boot.main(["--resume-pending"], **options) == 1
        assert capsys.readouterr().err.strip() == "updater_bootstrap_io_unavailable"
        launch.assert_not_called()
        for probe in boot._GUARD_PROBES:
            with pytest.raises(SystemExit):
                boot.main([probe], **options)
            assert launch.call_args.args[1][2:] == (str(idle_host.previous), probe)
        assert time.monotonic() - start < 1
    assert before == {p: p.read_bytes() for p in state.iterdir()}


@pytest.mark.parametrize("case,expired", [
    ("next", False), ("settled", False), ("uncommitted", True), ("same_tx", True),
    ("pending_commit", True), ("old_handoff", True), ("damaged", True),
    ("unknown_tx", True), ("wrong_slot", True), ("bad_binding", True), ("consuming", False),
])
def test_ipc_old_deadline_across_trials(host, case, expired):
    state, _, _, activation, record = host
    trial = record["trial"]
    old = "tx-first-0001"
    slot = record["accepted"]["pyz_sha256"]
    if case == "uncommitted":
        slot = trial["candidate"]["pyz_sha256"]
    if case in ("uncommitted", "same_tx"):
        trial["transaction_id"] = old
    value = ledger.credential(record)
    if case == "bad_binding":
        value = "0" * 64 + value[64:]
    if case == "consuming":
        value = ledger.binding(record) + " consuming"
    if case in ("pending_commit", "old_handoff"):
        value = value.replace(trial["transaction_id"], old)
    if case in ("pending_commit", "settled"):
        record["trial"] = None
    if case != "settled":
        ledger.publish_volatile(state, "handoff", "damaged" if case == "damaged" else value)
    write_record(activation, record)
    events = []
    server = ipc.UnixSocketHaOtaServer(
        dispatcher=None, path=state / "unused.sock", state_root=state, expected_peer_uid=os.getuid(),
        self_slot_sha256="f" * 64 if case == "wrong_slot" else slot,
        trial_tx_id=None if case == "unknown_tx" else old,
        trial_deadline_monotonic=time.monotonic() - 1, notify_fn=events.append,
    )
    # No listener: a surviving loop returns after READY, without binding a socket.
    server._serve(send_ready=True)
    assert server.exit_code == (75 if expired else 0)
    assert ("READY=1" in events) == (not expired)
    assert (server.trial_deadline_monotonic is None) == (not expired)
    if not expired:
        assert server.trial_tx_id is None
    assert json.loads(activation.read_bytes()) == record
