"""T1-08 isolated Linux checks. No access to real systemd units or host slots."""

import json
import os
import shutil
import subprocess
import sys
from types import SimpleNamespace

import n3w_t1_core_updater_bootstrap as boot
import n3w_t1_core_updater_ha_recovery_deploy as deploy
import pytest
import test_n3w_t1_core_updater_bootstrap as fixtures
import test_n3w_t1_core_updater_ha_recovery_deploy as deployment
from n3w_t1_core_updater_v2_common import UpdaterV2Error
from n3w_t1_core_updater_v2_state import V2StateStore

host = fixtures.host
ready_switch = fixtures.ready_switch


def test_local_compose_path(tmp_path, monkeypatch):
    binary = shutil.which("docker")
    assert binary

    def render(args, **kwargs):
        assert args[:2] == ("/usr/bin/docker", "compose") and "config" in args
        return subprocess.run((binary, *args[1:]), check=False, **kwargs)

    monkeypatch.setattr(deploy, "subprocess", SimpleNamespace(run=render))
    deployment.test_runtime_candidate_preserves_production_hybrid_binding_contract(
        tmp_path, monkeypatch
    )


@pytest.mark.parametrize(
    "cut",
    ["STARTING", "SWITCHING", "VERIFYING", "COMMITTING", "installed", "COMMITTED"],
)
def test_process_exit(ready_switch, tmp_path, cut):
    state, releases, previous, candidate, activation, _ = ready_switch
    pid = os.fork()
    if pid == 0:
        write = boot._write_record

        def stop(root, directory, name, record):
            write(root, directory, name, record)
            if record.get("phase") == cut or (
                name == boot.INSTALLED_RECORD and cut == "installed"
            ):
                os._exit(71)

        boot._write_record = stop
        try:
            boot.activate_trial(
                state,
                releases,
                fixtures.IsolatedRuntime(state, releases, previous),
                host_root=tmp_path,
            )
        finally:
            os._exit(72)
    assert os.waitpid(pid, 0)[1] == (71 << 8)
    committed = cut == "COMMITTED"
    if not committed:
        with pytest.raises(UpdaterV2Error, match="updater_maintenance_active"):
            V2StateStore(state).require_idle()
    retry = fixtures.IsolatedRuntime(state, releases, previous)
    phase = "COMMITTED" if committed else "ROLLED_BACK"
    assert boot.resume_recovery(state, releases, retry) == {
        "phase": phase,
        "recovery_required": False,
    }
    assert boot.select_updater(state, releases, ipc=True) == (
        candidate if committed else previous,
        phase,
    )
    installed = json.loads((state / boot.INSTALLED_RECORD).read_bytes())
    assert installed["highest_accepted_version"] == "0.2.0"
    assert installed["updater_version"] == ("0.2.0" if committed else "0.1.0")
    V2StateStore(state).require_idle()
    before = activation.read_bytes()
    assert boot.resume_recovery(state, releases, retry)["phase"] == phase
    assert activation.read_bytes() == before and retry.restarts == (
        [] if committed else [previous]
    )


@pytest.mark.parametrize("stage", ["STARTING", "VERIFYING", "COMMITTING"])
def test_deadline_at_check(ready_switch, tmp_path, monkeypatch, stage):
    state, releases, previous, _, activation, record = ready_switch
    deadline = record["transaction"]["deadline_monotonic"]
    clock = [deadline - 1]
    monkeypatch.setattr(boot, "time", SimpleNamespace(monotonic=lambda: clock[0]))
    write = boot._write_record

    def expire(root, directory, name, doc):
        write(root, directory, name, doc)
        if doc.get("phase") == stage:
            clock[0] = deadline

    monkeypatch.setattr(boot, "_write_record", expire)
    runtime = fixtures.IsolatedRuntime(state, releases, previous)
    assert (
        boot.activate_trial(state, releases, runtime, host_root=tmp_path)["phase"]
        == "ROLLED_BACK"
    )
    assert (
        runtime.running == previous
        and json.loads(activation.read_bytes())["phase"] == "ROLLED_BACK"
    )


@pytest.mark.parametrize("overlap", [False, True])
def test_orphan_with_concurrent_recovery(ready_switch, monkeypatch, tmp_path, overlap):
    import threading
    from concurrent.futures import ThreadPoolExecutor

    state, releases, previous, _candidate, activation, _record = ready_switch
    pid = os.fork()
    if pid == 0:
        worker = fixtures.IsolatedRuntime(state, releases, previous)
        worker.restart_ipc = lambda: os._exit(73)
        try:
            boot.activate_trial(state, releases, worker, host_root=tmp_path)
        finally:
            os._exit(74)
    assert os.waitpid(pid, 0)[1] == (73 << 8)
    assert json.loads(activation.read_bytes())["phase"] == "SWITCHING"

    def launch():
        # Run the selector in a separate process. The only selectable slots are temporary print fixtures.
        proc = subprocess.run(
            [
                sys.executable,
                "-c",
                """from pathlib import Path
import sys
import n3w_t1_core_updater_bootstrap as b
sys.exit(b.main(["--serve-ipc"],state_root=Path(sys.argv[1]),releases=Path(sys.argv[2])))
""",
                str(state),
                str(releases),
            ],
            capture_output=True,
            text=True,
            timeout=4,
            check=True,
        )
        return proc.stdout.strip(), json.loads(activation.read_bytes())["phase"]

    if not overlap:
        selected, phase = launch()
    runtime = fixtures.IsolatedRuntime(state, releases, previous)
    entered = threading.Event()
    resume = threading.Event()
    real = boot._finish_recovery

    def pause(*a, **kwargs):
        entered.set()
        assert resume.wait(5)
        return real(*a, **kwargs)

    monkeypatch.setattr(boot, "_finish_recovery", pause)
    with ThreadPoolExecutor(max_workers=1) as pool:
        result = pool.submit(boot.resume_recovery, state, releases, runtime)
        try:
            assert entered.wait(5)
            if overlap:
                selected, phase = launch()
            print("recovery overlap", overlap, selected, phase)
            with pytest.raises(UpdaterV2Error, match="updater_maintenance_active"):
                V2StateStore(state).require_idle()
        finally:
            resume.set()
        assert result.result(timeout=5)["phase"] == "ROLLED_BACK"
    assert runtime.running == previous
    assert selected == "accepted predecessor process" and phase == "RESTORING"


@pytest.mark.parametrize("outcome", ["COMMITTED", "ROLLED_BACK"])
def test_terminal_slot_missing(ready_switch, tmp_path, outcome):
    state, releases, previous, candidate, activation, _ = ready_switch
    runtime = fixtures.IsolatedRuntime(
        state,
        releases,
        previous,
        fault="candidate_start" if outcome == "ROLLED_BACK" else None,
    )
    assert (
        boot.activate_trial(state, releases, runtime, host_root=tmp_path)["phase"]
        == outcome
    )
    path = candidate if outcome == "COMMITTED" else previous
    path.rename(path.with_suffix(".offline"))
    before = activation.read_bytes()
    with pytest.raises(FileNotFoundError):
        boot.select_updater(state, releases)
    result = boot.resume_recovery(state, releases, runtime)
    print("missing", outcome, result)
    assert activation.read_bytes() == before
    assert result["recovery_required"]


def test_retry_previous_health(ready_switch, tmp_path):
    state, releases, previous, _, activation, _ = ready_switch
    failed = fixtures.IsolatedRuntime(
        state, releases, previous, fault="predecessor_health"
    )
    with pytest.raises(boot.BootstrapError, match="fixture_predecessor_unsafe"):
        boot.resume_recovery(state, releases, failed, force=True)
    assert json.loads(activation.read_bytes())["phase"] == "RESTORING"
    with pytest.raises(UpdaterV2Error, match="updater_maintenance_active"):
        V2StateStore(state).require_idle()
    retry = fixtures.IsolatedRuntime(state, releases, previous)
    assert boot.resume_recovery(state, releases, retry) == {
        "phase": "ROLLED_BACK",
        "recovery_required": False,
    }
    assert retry.running == previous
