"""Product-level regression suite for KF-199 V3.1 Option C (FIX-01 ~ FIX-05 & A2).

Directly exercises product entrypoints in:
- tools/n3w_t1_core_updater_bootstrap.py
- tools/n3w_t1_core_updater_v2_state.py
- tools/n3w_t1_core_updater_ha_ipc.py

Covers:
- FIX-01: Single locked ticket-issuing core (_issue_trial_locked), single continuous
  maintenance_lock hold, strict maintenance_lock -> state_dir_lock order, single
  dir_fsync EIO without handoff (0 candidate starts).
- FIX-02: A2 second fault armed but unreachable, first error preserved, no restart
  or business writes even after storage recovery, independent expiry recovery.
- FIX-03: Strict tx_id, TTL (default 300s, max 300s, reject 301/0/-1/bool), auth expiry
  clamping, digests, version monotonicity, watermark, consumed_authorizations replay.
- FIX-04: Strict systemd list-jobs/show/MainPID/(ActiveState, SubState) whitelist validation
  and hard-enforced ZERO systemctl calls inside state_dir_lock.
- FIX-05: All 10 independent review counterexample cases migrated from kf199_final_review.py
  directly onto product entrypoints (10/10 PASS) plus A2 dual fault.
- FIX-C failure input: Activator SIGKILL during switch window + independent recovery while
  maintenance_lock is held.
- Legacy v1 rejection and in-place preservation (never converted to new ticket).
- Main-loop sd_notify (READY=1, WATCHDOG=1), trial deadline non-zero exit (75), post-commit
  continuity, and standalone operation without a notification socket.
"""

from __future__ import annotations

import errno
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
from unittest.mock import patch
from zipfile import ZipFile

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools"))

import n3w_t1_core_updater_controller as trial_controller
import n3w_t1_core_updater_self_update as trial_self_update
import n3w_t1_core_updater_startup_contract as trial_startup_contract
import n3w_t1_core_updater_systemd as trial_systemd
import n3w_t1_core_updater_bootstrap as boot
import n3w_t1_core_updater_ha_ipc as ha_ipc
from n3w_t1_core_updater_ha_usb_state import HaUsbStateStore
from n3w_t1_core_updater_v2_common import UpdaterV2Error
from n3w_t1_core_updater_v2_state import V2StateStore


def _sha(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _write_json(path: Path, doc: dict) -> None:
    path.write_text(json.dumps(doc, sort_keys=True) + "\n", encoding="utf-8")
    path.chmod(0o600)


def _make_slot(releases: Path, version: str, body: str = "print('slot ok')\n") -> tuple[Path, str]:
    slot_dir = releases / version
    slot_dir.mkdir(parents=True, exist_ok=True)
    os.chmod(slot_dir, 0o755)
    pyz = slot_dir / "ha-recovery.pyz"
    with ZipFile(pyz, "w") as archive:
        archive.writestr("__main__.py", body)
    os.chmod(pyz, 0o644)
    return pyz, hashlib.sha256(pyz.read_bytes()).hexdigest()


def _init_sandbox(tmp_path: Path):
    host_root = tmp_path / "host"
    maint_dir = host_root / "var/lib/n3w-t1-maintenance"
    maint_dir.mkdir(parents=True, mode=0o700)
    state_root = tmp_path / "state"
    state_root.mkdir(mode=0o700)
    releases = tmp_path / "releases"
    releases.mkdir(mode=0o755)

    p10, sha10 = _make_slot(releases, "1.0.0", "print('accepted-1.0.0')\n")
    p11, sha11 = _make_slot(releases, "1.1.0", "print('candidate-1.1.0')\n")
    p12, sha12 = _make_slot(releases, "1.2.0", "print('candidate-1.2.0')\n")

    accepted = trial_startup_contract.Slot("1.0.0", sha10)
    _write_json(state_root / trial_startup_contract.INSTALLED_RECORD, {
        "schema": trial_startup_contract.INSTALLED_SCHEMA,
        "updater_version": "1.0.0",
        "updater_pyz_sha256": sha10,
        "highest_accepted_version": "1.0.0",
    })
    _write_json(state_root / trial_startup_contract.ACTIVATION_RECORD, trial_self_update.new_idle_activation_record(accepted))
    return SimpleNamespace(
        host_root=host_root,
        maint_dir=maint_dir,
        state_root=state_root,
        releases=releases,
        slots={"1.0.0": (p10, sha10), "1.1.0": (p11, sha11), "1.2.0": (p12, sha12)},
    )


def _stage_grant(sb, manifest_sha256: str, *, expiry: int | None = None) -> str:
    """Act as the external issuer before entering the production API."""
    path = sb.state_root / trial_startup_contract.TRIAL_AUTHORIZATION_RECORD
    _write_json(path, {
        "schema": trial_startup_contract.TRIAL_AUTHORIZATION_SCHEMA,
        "manifest_sha256": manifest_sha256,
        "predecessor_pyz_sha256": sb.slots["1.0.0"][1],
        "expires_at_unix": int(time.time()) + 3600 if expiry is None else expiry,
    })
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _assert_grant_preserved(sb):
    raw = (sb.state_root / trial_startup_contract.TRIAL_AUTHORIZATION_RECORD).read_bytes()
    assert hashlib.sha256(raw).hexdigest() in boot.readonly_inspect_state(sb.state_root)["consumed_authorizations"]


class _RecoveryRuntime(trial_systemd.HostRuntime):
    def ipc_has_inflight_job_or_transition(self):
        return True  # Force the controlled switch without querying a host service.


def _recover(sb, runtime, *, now=None, force=False):
    with patch.object(boot, "_current_process_cgroup", return_value=f"0::/{boot.RECOVERY_SERVICE}"):
        return trial_controller.resume_recovery(sb.state_root, sb.releases, runtime, now=now, force=force)


def _review_query(case: str):
    """Exact 10-case systemd query matrix from kf199_final_review.py."""
    def invoke(cmd: list[str], timeout_s: float) -> subprocess.CompletedProcess[str]:
        rc, output = 0, ""
        if "list-jobs" in cmd:
            if case == "list_rc1":
                rc = 1
            elif case == "busy":
                output = f"7094 {boot.IPC_SERVICE} restart running\n"
        elif cmd[-1] == boot.IPC_SERVICE:
            pid = "bad" if case == "bad_pid" else "12345"
            sub = "dead" if case == "mismatched_state" else "running"
            output = f"ActiveState=active\nSubState={sub}\nMainPID={pid}\n"
        elif case == "unknown_recovery" and cmd[-1] == boot.RECOVERY_SERVICE:
            output = "ActiveState=unknown\nSubState=unknown\n"
        else:
            output = "ActiveState=inactive\nSubState=dead\n"
        return subprocess.CompletedProcess(cmd, rc, output, "")

    return invoke


# ---------------------------------------------------------------------------
# FIX-05: All 10 independent review counterexamples directly on product paths
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("case", [
    "normal",
    "busy",
    "list_rc1",
    "bad_pid",
    "mismatched_state",
    "unknown_recovery",
    "frozen_ttl301",
    "guarded_ttl301",
    "frozen_eio",
    "guarded_eio",
])
def test_fix05_all_ten_independent_review_cases_pass_on_product(tmp_path, case):
    sb = _init_sandbox(tmp_path)
    real_sync = os.fsync
    faults = 0

    def fail_once_dir_fsync(fd: int) -> None:
        nonlocal faults
        # Only fail dir_fsync on the ACTIVATION_RECORD write (after watermark is already written).
        if (
            not faults
            and stat.S_ISDIR(os.fstat(fd).st_mode)
            and json.loads((sb.state_root / trial_startup_contract.ACTIVATION_RECORD).read_bytes()).get("trial") is not None
        ):
            faults += 1
            raise OSError(errno.EIO, "injected transient directory fsync failure")
        real_sync(fd)

    is_core = case.startswith("frozen_")
    fn = trial_self_update.issue_trial if is_core else trial_self_update.issue_trial_systemd_guarded
    opts: dict = {"host_root": sb.host_root}
    if not is_core:
        opts.update(query_runner=_review_query(case), allow_self_activate_unit=True)
    if case.endswith("_ttl301"):
        opts["ttl_seconds"] = 301

    outcome = "issued"
    with patch.object(os, "fsync", fail_once_dir_fsync if case.endswith("_eio") else real_sync):
        try:
            fn(
                sb.state_root,
                sb.releases,
                transaction_id="tx-review-0001",
                candidate_version="1.1.0",
                candidate_expected_sha256=sb.slots["1.1.0"][1],
                manifest_sha256=_sha("manifest"),
                authorization_sha256=_stage_grant(sb, _sha("manifest")),
                **opts,
            )
        except trial_startup_contract.BootstrapError as exc:
            outcome = exc.code

    snap = boot.readonly_inspect_state(sb.state_root)
    trial = snap["trial"]
    remaining = trial["remaining_attempts"] if trial is not None else None

    if case.endswith("_eio"):
        assert faults == 1
        assert outcome == "updater_persist_failed_dir_fsync"
        assert remaining == 1
        with pytest.raises(trial_startup_contract.BootstrapError, match="updater_trial_handoff_missing"):
            boot.select_updater_with_context(sb.state_root, sb.releases, ipc=True)
    elif case == "normal":
        assert outcome == "issued"
        assert remaining == 1
        assert snap["logical_state"] == trial_startup_contract.STATE_PENDING_TRIAL
    else:
        assert outcome != "issued"
        assert trial is None
        assert snap["logical_state"] == trial_startup_contract.STATE_NORMAL


# ---------------------------------------------------------------------------
# FIX-01: Single continuous maintenance lock, strict lock order, zero drift
# ---------------------------------------------------------------------------

def test_fix01_single_continuous_maintenance_lock_and_lock_order_enforced(tmp_path):
    sb = _init_sandbox(tmp_path)
    trace: list[str] = []

    trial_self_update.issue_trial_systemd_guarded(
        sb.state_root,
        sb.releases,
        transaction_id="tx-fix01-0001",
        candidate_version="1.1.0",
        candidate_expected_sha256=sb.slots["1.1.0"][1],
        manifest_sha256=_sha("manifest-1"),
        authorization_sha256=_stage_grant(sb, _sha("manifest-1")),
        host_root=sb.host_root,
        allow_self_activate_unit=True,
        query_runner=_review_query("normal"),
        lock_trace=trace,
    )
    assert trace == [
        "acquire:maintenance_lock",
        "systemd_check:start",
        "systemd_check:ok",
        "acquire:state_dir_lock",
        "write_ticket:ok",
        "release:state_dir_lock",
        "release:maintenance_lock",
    ]
    assert trace.count("acquire:maintenance_lock") == 1

    # Reverse lock order (acquiring maintenance_lock while holding state_dir_lock) MUST fail closed.
    with boot._locked_state(sb.state_root):
        with pytest.raises(trial_startup_contract.BootstrapError, match="updater_lock_order_violation"):
            with trial_self_update.registered_maintenance_idle(sb.host_root):
                pass


# ---------------------------------------------------------------------------
# FIX-02: Approved A2 dual persistence fault, persistent fault, storage recovery
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("via_guarded", [False, True])
def test_fix02_a2_dual_persistence_fault_and_storage_recovery_lifecycle(tmp_path, via_guarded):
    sb = _init_sandbox(tmp_path)
    real_sync = os.fsync
    storage_broken = True
    faults: list[str] = []
    active_restarts: list[str] = []

    def failing_dir_then_file_fsync(fd: int) -> None:
        if storage_broken:
            rec = json.loads((sb.state_root / trial_startup_contract.ACTIVATION_RECORD).read_bytes())
            if rec.get("trial") is not None:
                mode = os.fstat(fd).st_mode
                if not faults and stat.S_ISDIR(mode):
                    faults.append("dir")
                    raise OSError(errno.EIO, "injected primary directory fsync failure")
                if faults == ["dir"] and stat.S_ISREG(mode):
                    faults.append("file")
                    raise OSError(errno.EIO, "injected compensating revoke file fsync failure")
        real_sync(fd)

    fn = trial_self_update.issue_trial_systemd_guarded if via_guarded else trial_self_update.issue_trial
    original_expiry = int(time.time()) + 3600
    auth_sha = _stage_grant(sb, _sha("m-a2"), expiry=original_expiry)
    opts: dict = {"host_root": sb.host_root, "now_monotonic": 1000}
    if via_guarded:
        opts.update(query_runner=_review_query("normal"), allow_self_activate_unit=True)

    # A second fault is armed but must never fire. No compensating write.
    with (
        patch.object(os, "fsync", failing_dir_then_file_fsync),
        patch.object(trial_systemd.HostRuntime, "restart_ipc", side_effect=lambda self: active_restarts.append("restart")),
    ):
        with pytest.raises(trial_startup_contract.BootstrapError) as exc_info:
            fn(
                sb.state_root,
                sb.releases,
                transaction_id="tx-a2-dual-0001",
                candidate_version="1.1.0",
                candidate_expected_sha256=sb.slots["1.1.0"][1],
                manifest_sha256=_sha("m-a2"),
                authorization_sha256=auth_sha,
                **opts,
            )
        err = exc_info.value
        assert err.code == "updater_persist_failed_dir_fsync"
        assert err.details == {
            "stage": "dir_fsync", "errno": errno.EIO, "file": trial_startup_contract.ACTIVATION_RECORD,
            "transaction_id": "tx-a2-dual-0001", "restart_forbidden": True,
        }
        assert faults == ["dir"]
        # Failing flow MUST NOT trigger active restart.
        assert active_restarts == []

        # Natural on-disk state preserves remaining_attempts=1 & original deadline=1300 (NO manual rewrite!).
        cur = json.loads((sb.state_root / trial_startup_contract.ACTIVATION_RECORD).read_bytes())
        assert cur["trial"]["remaining_attempts"] == 1
        assert cur["trial"]["deadline_monotonic"] == 1300
        assert (sb.state_root / trial_startup_contract.TRIAL_AUTHORIZATION_RECORD).is_file()

        # 2. While storage remains broken: candidate starts = 0, business writes = 0!
        def failing_all_fsync(fd: int) -> None:
            if storage_broken:
                raise OSError(errno.EIO, "injected persistent storage EIO")
            real_sync(fd)

        with patch.object(os, "fsync", failing_all_fsync):
            with pytest.raises(trial_startup_contract.BootstrapError, match="updater_trial_handoff_missing"):
                boot.select_updater_with_context(sb.state_root, sb.releases, ipc=True, now=1010)
            with V2StateStore(sb.state_root, releases_root=sb.releases).lock():
                with pytest.raises(UpdaterV2Error, match="updater_maintenance_active"):
                    V2StateStore(sb.state_root, releases_root=sb.releases).require_idle()

    # Recovery of storage cannot retrospectively acknowledge an issuance.
    storage_broken = False
    for now in (1020, 1025):
        with pytest.raises(trial_startup_contract.BootstrapError, match="updater_trial_handoff_missing"):
            boot.select_updater_with_context(sb.state_root, sb.releases, ipc=True, now=now)
        assert boot.readonly_inspect_state(sb.state_root)["trial"] == cur["trial"]
    with V2StateStore(sb.state_root, releases_root=sb.releases).lock():
        with pytest.raises(UpdaterV2Error, match="updater_maintenance_active"):
            V2StateStore(sb.state_root, releases_root=sb.releases).require_idle()

    # 4. Expiry triggers independent recovery back to accepted (watermark & consumed auth kept; grant preserved!).
    restarts: list[Path] = []

    class StubRuntime(_RecoveryRuntime):
        def verify_slot(self, path):
            return {}

        def restart_ipc(self):
            p, _ = boot.select_updater(sb.state_root, sb.releases, ipc=True, now=1305)
            restarts.append(p)

        def verify_ipc(self, path):
            return path

        def require_same_process(self, path, identity):
            assert path == identity

    # Periodic recovery BEFORE expiry does not preempt live trial.
    early = _recover(sb, StubRuntime(), now=1030)
    assert early["recovery_required"] is True
    assert restarts == []

    # Periodic recovery AFTER expiry restores accepted cleanly and preserves the external grant.
    recovered = _recover(sb, StubRuntime(), now=1305)
    assert recovered["outcome"] == "ROLLED_BACK"
    assert recovered["logical_state"] == trial_startup_contract.STATE_NORMAL
    assert recovered["recovery_required"] is False
    assert restarts == [sb.slots["1.0.0"][0]]
    _assert_grant_preserved(sb)

    # Watermark MUST NOT drop and consumed authorization MUST NOT be replayable.
    installed = json.loads((sb.state_root / trial_startup_contract.INSTALLED_RECORD).read_bytes())
    assert installed["highest_accepted_version"] == "1.1.0"
    with pytest.raises(trial_startup_contract.BootstrapError, match="updater_release_replay_or_downgrade"):
        trial_self_update.issue_trial(
            sb.state_root,
            sb.releases,
            transaction_id="tx-a2-replay-1",
            candidate_version="1.1.0",
            candidate_expected_sha256=sb.slots["1.1.0"][1],
            manifest_sha256=_sha("m-a2"),
            authorization_sha256=_stage_grant(sb, _sha("m-a2"), expiry=int(time.time()) + 7200),
            host_root=sb.host_root,
        )
    assert _stage_grant(sb, _sha("m-a2"), expiry=original_expiry) == auth_sha
    with pytest.raises(trial_startup_contract.BootstrapError, match="updater_authorization_replayed"):
        trial_self_update.issue_trial(
            sb.state_root,
            sb.releases,
            transaction_id="tx-a2-replay-2",
            candidate_version="1.2.0",
            candidate_expected_sha256=sb.slots["1.2.0"][1],
            manifest_sha256=_sha("m-a2"),
            authorization_sha256=auth_sha,
            host_root=sb.host_root,
        )


# ---------------------------------------------------------------------------
# FIX-03: Product default TTL (300s), strict bounds, expiry clamping, tx_id
# ---------------------------------------------------------------------------

def test_fix03_ttl_defaults_bounds_expiry_clamping_and_tx_validation(tmp_path, monkeypatch):
    assert trial_self_update.DEFAULT_TRIAL_TTL_SECONDS == 300
    assert trial_self_update.MIN_REMAINING_TRIAL_SECONDS == 265
    assert trial_self_update.MAX_TRIAL_TTL_SECONDS == 300
    sb = _init_sandbox(tmp_path)
    wall = 1800000000
    monkeypatch.setattr(time, "time", lambda: wall)
    grant_sha = _stage_grant(sb, _sha("m"))

    for bad_ttl in (0, -5, 301, True, False, "60", 60.5):
        with pytest.raises(trial_startup_contract.BootstrapError, match="updater_ttl_invalid"):
            trial_self_update.issue_trial(
                sb.state_root,
                sb.releases,
                transaction_id="tx-ttl-0001",
                candidate_version="1.1.0",
                candidate_expected_sha256=sb.slots["1.1.0"][1],
                manifest_sha256=_sha("m"),
                authorization_sha256=grant_sha,
                ttl_seconds=bad_ttl,
                host_root=sb.host_root,
            )

    for bad_tx in ("", "a", "../bad", "tx with spaces", 12345):
        with pytest.raises(trial_startup_contract.BootstrapError, match="updater_tx_id_invalid"):
            trial_self_update.issue_trial(
                sb.state_root,
                sb.releases,
                transaction_id=bad_tx,
                candidate_version="1.1.0",
                candidate_expected_sha256=sb.slots["1.1.0"][1],
                manifest_sha256=_sha("m"),
                authorization_sha256=grant_sha,
                host_root=sb.host_root,
            )

    # An expired package cannot be used with a still-live grant.
    with pytest.raises(trial_startup_contract.BootstrapError, match="updater_trial_authorization_expired"):
        trial_self_update.issue_trial(
            sb.state_root, sb.releases, host_root=sb.host_root,
            transaction_id="tx-exp-0001", candidate_version="1.1.0",
            candidate_expected_sha256=sb.slots["1.1.0"][1],
            manifest_sha256=_sha("m"), authorization_sha256=grant_sha,
            expires_at_unix=wall,
        )

    # The grant itself constrains the deadline, even when the package lasts longer.
    def issue(remaining):
        return trial_self_update.issue_trial(
            sb.state_root, sb.releases, host_root=sb.host_root,
            transaction_id="tx-clamp-0001", candidate_version="1.1.0",
            candidate_expected_sha256=sb.slots["1.1.0"][1],
            manifest_sha256=_sha("m"),
            authorization_sha256=_stage_grant(sb, _sha("m"), expiry=wall + remaining),
            expires_at_unix=wall + 3600, now_monotonic=500,
        )

    for remaining in (0, 25, 264):
        with pytest.raises(trial_startup_contract.BootstrapError, match="updater_trial_authorization_expired"):
            issue(remaining)
        assert boot.readonly_inspect_state(sb.state_root)["trial"] is None
    rec = issue(265)
    assert rec["trial"]["deadline_monotonic"] == 765


# ---------------------------------------------------------------------------
# FIX-04: Strict systemd validation & ZERO systemctl inside state_dir_lock
# ---------------------------------------------------------------------------

@pytest.mark.parametrize(("ipc_out", "rec_out", "expected_code"), [
    ("ActiveState=active\nSubState=running\nMainPID=0\n", "ActiveState=inactive\nSubState=dead\n", "updater_systemd_state_invalid"),
    ("ActiveState=inactive\nSubState=dead\nMainPID=999\n", "ActiveState=inactive\nSubState=dead\n", "updater_systemd_state_invalid"),
    ("ActiveState=active\nSubState=dead\nMainPID=123\n", "ActiveState=inactive\nSubState=dead\n", "updater_systemd_state_invalid"),
    ("ActiveState=active\nSubState=running\nMainPID=01\n", "ActiveState=inactive\nSubState=dead\n", "updater_systemd_query_malformed"),
    ("ActiveState=active\nSubState=running\n", "ActiveState=inactive\nSubState=dead\n", "updater_systemd_query_malformed"),
    ("ActiveState=active\nSubState=running\nMainPID=123\n", "ActiveState=unknown\nSubState=unknown\n", "updater_systemd_state_invalid"),
    ("ActiveState=deactivating\nSubState=stop-sigterm\nMainPID=123\n", "ActiveState=inactive\nSubState=dead\n", "updater_service_switch_in_progress"),
    ("ActiveState=active\nSubState=running\nMainPID=123\n", "ActiveState=activating\nSubState=start\n", "updater_service_switch_in_progress"),
])
def test_fix04_strict_systemd_state_and_pid_whitelist(ipc_out, rec_out, expected_code):
    def runner(cmd, timeout_s):
        if "list-jobs" in cmd:
            return subprocess.CompletedProcess(cmd, 0, "", "")
        if cmd[-1] == boot.IPC_SERVICE:
            return subprocess.CompletedProcess(cmd, 0, ipc_out, "")
        return subprocess.CompletedProcess(cmd, 0, rec_out, "")

    with pytest.raises(trial_startup_contract.BootstrapError, match=expected_code):
        trial_self_update.query_systemd_switch_state(allow_self_activate_unit=True, query_runner=runner)


def test_fix04_zero_systemctl_calls_allowed_inside_state_dir_lock(tmp_path):
    sb = _init_sandbox(tmp_path)
    audit_events: list[tuple[str, dict]] = []
    trial_startup_contract.set_lock_audit_hook(lambda ev, data: audit_events.append((ev, data)))
    try:
        with boot._locked_state(sb.state_root):
            with pytest.raises(trial_startup_contract.BootstrapError, match="forbidden_systemctl_inside_state_dir_lock"):
                trial_systemd.run_systemctl(["list-jobs"], query_runner=_review_query("normal"))

        with V2StateStore(sb.state_root).lock():
            with pytest.raises(trial_startup_contract.BootstrapError, match="forbidden_systemctl_inside_state_dir_lock"):
                trial_systemd.run_systemctl(["show", boot.IPC_SERVICE], query_runner=_review_query("normal"))

        # Normal guarded issue_trial MUST have 0 systemctl calls while state_dir_lock is held!
        audit_events.clear()
        trial_self_update.issue_trial_systemd_guarded(
            sb.state_root,
            sb.releases,
            transaction_id="tx-audit-0001",
            candidate_version="1.1.0",
            candidate_expected_sha256=sb.slots["1.1.0"][1],
            manifest_sha256=_sha("m-audit"),
            authorization_sha256=_stage_grant(sb, _sha("m-audit")),
            host_root=sb.host_root,
            allow_self_activate_unit=True,
            query_runner=_review_query("normal"),
        )
        inside_lock_calls = [
            data for ev, data in audit_events if ev == "exec_systemctl" and data["state_dir_lock_held"]
        ]
        assert inside_lock_calls == []
        assert any(ev == "exec_systemctl" for ev, _ in audit_events)
    finally:
        trial_startup_contract.set_lock_audit_hook(None)


# ---------------------------------------------------------------------------
# FIX-C failure input & independent recovery while maintenance_lock is wedged
# ---------------------------------------------------------------------------

def test_fix_c_activator_killed_and_independent_recovery_under_wedged_maintenance_lock(tmp_path):
    sb = _init_sandbox(tmp_path)
    trial_self_update.issue_trial(
        sb.state_root,
        sb.releases,
        transaction_id="tx-fixc-kill-0001",
        candidate_version="1.1.0",
        candidate_expected_sha256=sb.slots["1.1.0"][1],
        manifest_sha256=_sha("m-kill"),
        authorization_sha256=_stage_grant(sb, _sha("m-kill")),
        now_monotonic=2000,
        host_root=sb.host_root,
    )
    # Even if activator dies after issuing ticket: IPC consumes at most ONCE (1->0),
    # 2nd IPC start selects accepted, business writes remain 0.
    first = boot.select_updater_with_context(sb.state_root, sb.releases, ipc=True, now=2005)
    assert first["role"] == "candidate"
    second = boot.select_updater_with_context(sb.state_root, sb.releases, ipc=True, now=2006)
    assert second["role"] == "accepted"

    # Simulate another process wedged holding .maintenance.lock indefinitely.
    with trial_self_update.registered_maintenance_idle(sb.host_root):
        # Independent recovery MUST NOT block on .maintenance.lock!
        restarts: list[Path] = []

        class StubRuntime(_RecoveryRuntime):
            def verify_slot(self, path):
                return {}

            def restart_ipc(self):
                p, _ = boot.select_updater(sb.state_root, sb.releases, ipc=True, now=2305)
                restarts.append(p)

            def verify_ipc(self, path):
                return path

            def require_same_process(self, path, identity):
                assert path == identity

        recovered = _recover(sb, StubRuntime(), now=2305)
        assert recovered["outcome"] == "ROLLED_BACK"
        assert recovered["logical_state"] == trial_startup_contract.STATE_NORMAL
        assert restarts == [sb.slots["1.0.0"][0]]


# ---------------------------------------------------------------------------
# Legacy v1 rejection and in-place preservation (never converted)
# ---------------------------------------------------------------------------

def test_legacy_v1_unfinished_transaction_never_converts_and_recovers_safely(tmp_path):
    sb = _init_sandbox(tmp_path)
    legacy_v1 = {
        "schema": "gh.n3w-t1-core-updater-activation/1",
        "phase": "SWITCHING",
        "accepted": {"version": "1.0.0", "pyz_sha256": sb.slots["1.0.0"][1]},
        "transaction": {
            "candidate": {"version": "1.1.0", "pyz_sha256": sb.slots["1.1.0"][1]},
            "authorization_sha256": _sha("old-auth"),
            "manifest_sha256": _sha("old-manifest"),
            "boot_sha256": boot._boot_sha256(),
            "deadline_monotonic": int(time.monotonic() + 60),
        },
    }
    _write_json(sb.state_root / trial_startup_contract.INSTALLED_RECORD, {
        "schema": trial_startup_contract.INSTALLED_SCHEMA,
        "updater_version": "1.0.0",
        "updater_pyz_sha256": sb.slots["1.0.0"][1],
        "highest_accepted_version": "1.1.0",
    })
    _write_json(sb.state_root / trial_startup_contract.ACTIVATION_RECORD, legacy_v1)

    grant_sha = _stage_grant(sb, _sha("m12"))
    before = {p: p.read_bytes() for p in sb.state_root.iterdir()}
    # Cannot issue new Option C trial on top of unfinished legacy v1.
    with pytest.raises(trial_startup_contract.BootstrapError, match="updater_activation_record_invalid"):
        trial_self_update.issue_trial(
            sb.state_root,
            sb.releases,
            transaction_id="tx-over-legacy-1",
            candidate_version="1.2.0",
            candidate_expected_sha256=sb.slots["1.2.0"][1],
            manifest_sha256=_sha("m12"),
            authorization_sha256=grant_sha,
            host_root=sb.host_root,
        )

    for check in (
        lambda: boot.readonly_inspect_state(sb.state_root),
        lambda: boot.select_updater_with_context(sb.state_root, sb.releases, ipc=True),
        lambda: _recover(sb, _RecoveryRuntime(), force=True),
    ):
        with pytest.raises(trial_startup_contract.BootstrapError, match="updater_activation_record_invalid"):
            check()
    assert {p: p.read_bytes() for p in sb.state_root.iterdir()} == before


# ---------------------------------------------------------------------------
# Main-loop sd_notify, watchdog, trial timeout non-zero exit & standalone operation
# ---------------------------------------------------------------------------

def test_ipc_main_loop_sd_notify_watchdog_and_trial_timeout_nonzero_exit(tmp_path, monkeypatch):
    sb = _init_sandbox(tmp_path)
    # Create an active trial (uncommitted).
    trial_self_update.issue_trial(
        sb.state_root,
        sb.releases,
        transaction_id="tx-notify-0001",
        candidate_version="1.1.0",
        candidate_expected_sha256=sb.slots["1.1.0"][1],
        manifest_sha256=_sha("m-n"),
        authorization_sha256=_stage_grant(sb, _sha("m-n")),
        host_root=sb.host_root,
    )
    boot.select_updater_with_context(sb.state_root, sb.releases, ipc=True)

    sock_path = tmp_path / "ipc.sock"
    notify_events: list[str] = []
    monkeypatch.setenv("WATCHDOG_USEC", "200000")
    monkeypatch.setenv("WATCHDOG_PID", str(os.getpid()))

    dispatcher = ha_ipc.HaUsbIpcDispatcher(
        ha_ipc.HaUsbIpcExecutor(store=HaUsbStateStore(sb.state_root), admission_resolver=None)
    )
    server = ha_ipc.UnixSocketHaOtaServer(
        dispatcher=dispatcher,
        path=sock_path,
        expected_peer_uid=os.geteuid(),
        state_root=sb.state_root,
        trial_tx_id="tx-notify-0001",
        trial_deadline_monotonic=time.monotonic() + 0.35,
        self_slot_sha256=sb.slots["1.1.0"][1],
        notify_fn=lambda msg: notify_events.append(msg) or True,
    )
    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as listener:
        listener.bind(str(sock_path))
        listener.listen(4)
        exit_code = server.serve_activated(listener)

    assert exit_code == ha_ipc.TRIAL_TIMEOUT_EXIT_CODE == 75
    assert notify_events[0] == "READY=1"
    assert notify_events.count("WATCHDOG=1") >= 2
    assert any(ev.startswith("STATUS=") for ev in notify_events)


def test_ipc_standalone_without_notify_socket_and_post_commit_continuity(tmp_path, monkeypatch):
    sb = _init_sandbox(tmp_path)
    monkeypatch.delenv("NOTIFY_SOCKET", raising=False)
    monkeypatch.delenv("WATCHDOG_USEC", raising=False)
    assert ha_ipc._sd_notify("READY=1") is False

    # Already committed as 1.0.0 (trial=None): passing an expired deadline MUST NOT exit
    # because re-reading disk shows self_slot_sha256 is accepted and trial is None!
    sock_path = tmp_path / "ipc-commit.sock"
    dispatcher = ha_ipc.HaUsbIpcDispatcher(
        ha_ipc.HaUsbIpcExecutor(store=HaUsbStateStore(sb.state_root), admission_resolver=None)
    )
    server = ha_ipc.UnixSocketHaOtaServer(
        dispatcher=dispatcher,
        path=sock_path,
        expected_peer_uid=os.geteuid(),
        state_root=sb.state_root,
        trial_tx_id="tx-already-committed",
        trial_deadline_monotonic=time.monotonic() - 1.0,
        self_slot_sha256=sb.slots["1.0.0"][1],
    )
    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as listener:
        listener.bind(str(sock_path))
        listener.listen(4)
        stopper = threading.Timer(0.2, server._stop.set)
        stopper.start()
        try:
            exit_code = server.serve_activated(listener)
        finally:
            stopper.cancel()
    assert exit_code == 0
    assert server.trial_deadline_monotonic is None


def test_residual_stale_process_rejected_on_write_admission_after_commit(tmp_path, monkeypatch):
    sb = _init_sandbox(tmp_path)
    # Disk accepted is 1.0.0, but residual process claims 1.1.0 SHA256 -> MUST be rejected!
    monkeypatch.setenv(boot.ENV_SLOT_SHA256, sb.slots["1.1.0"][1])
    with V2StateStore(sb.state_root, releases_root=sb.releases).lock():
        with pytest.raises(UpdaterV2Error, match="updater_ipc_process_not_accepted"):
            V2StateStore(sb.state_root, releases_root=sb.releases).require_idle()

    # Matching accepted process SHA256 -> admitted cleanly!
    monkeypatch.setenv(boot.ENV_SLOT_SHA256, sb.slots["1.0.0"][1])
    with V2StateStore(sb.state_root, releases_root=sb.releases).lock():
        V2StateStore(sb.state_root, releases_root=sb.releases).require_idle()


def test_fix01_arm_prepared_trial_shares_same_core_for_ttl_and_eio(tmp_path):
    """Verify arm_prepared_trial (used by arm_local_updater_trial) routes to _issue_trial_locked."""
    sb = _init_sandbox(tmp_path)
    accepted = trial_startup_contract.Slot("1.0.0", sb.slots["1.0.0"][1])
    target = trial_startup_contract.Slot("1.1.0", sb.slots["1.1.0"][1])

    # TTL > 300 rejected by the exact same core.
    with pytest.raises(trial_startup_contract.BootstrapError, match="updater_ttl_invalid"):
        trial_self_update.arm_prepared_trial(
            sb.state_root,
            sb.releases,
            accepted,
            target,
            authorization_sha256=_sha("auth-arm"),
            manifest_sha256=_sha("manifest-arm"),
            expires_at_unix=int(time.time()) + 3600,
            ttl_seconds=301,
        )

    # R2-03: Missing pre-staged authorization MUST fail closed without raising watermark!
    manifest_eio = _sha("manifest-arm-eio")
    expiry_eio = int(time.time()) + 3600
    with pytest.raises(trial_startup_contract.BootstrapError, match="updater_trial_authorization_missing"):
        trial_self_update.arm_prepared_trial(
            sb.state_root,
            sb.releases,
            accepted,
            target,
            authorization_sha256=_sha("auth-arm-missing"),
            manifest_sha256=manifest_eio,
            expires_at_unix=expiry_eio,
        )
    assert json.loads((sb.state_root / trial_startup_contract.INSTALLED_RECORD).read_bytes())["highest_accepted_version"] == "1.0.0"

    # Pre-stage external 4-field grant matching arm_local_updater_trial contract.
    grant_path = sb.state_root / trial_startup_contract.TRIAL_AUTHORIZATION_RECORD
    _write_json(grant_path, {
        "schema": trial_startup_contract.TRIAL_AUTHORIZATION_SCHEMA,
        "manifest_sha256": manifest_eio,
        "predecessor_pyz_sha256": accepted.pyz_sha256,
        "expires_at_unix": expiry_eio,
    })
    auth_eio_sha = hashlib.sha256(grant_path.read_bytes()).hexdigest()

    # Failed final sync leaves a visible ticket without execution authority.
    real_sync = os.fsync
    faults = 0

    def fail_once(fd: int) -> None:
        nonlocal faults
        if (
            not faults
            and stat.S_ISDIR(os.fstat(fd).st_mode)
            and json.loads((sb.state_root / trial_startup_contract.ACTIVATION_RECORD).read_bytes()).get("trial") is not None
        ):
            faults += 1
            raise OSError(errno.EIO, "injected transient dir_fsync EIO")
        real_sync(fd)

    with patch.object(os, "fsync", fail_once):
        with pytest.raises(trial_startup_contract.BootstrapError, match="updater_persist_failed_dir_fsync"):
            trial_self_update.arm_prepared_trial(
                sb.state_root,
                sb.releases,
                accepted,
                target,
                authorization_sha256=auth_eio_sha,
                manifest_sha256=manifest_eio,
                expires_at_unix=expiry_eio,
            )

    assert faults == 1
    snap = boot.readonly_inspect_state(sb.state_root)
    assert snap["trial"]["remaining_attempts"] == 1
    with pytest.raises(trial_startup_contract.BootstrapError, match="updater_trial_handoff_missing"):
        boot.select_updater_with_context(sb.state_root, sb.releases, ipc=True)


# ---------------------------------------------------------------------------
# PROD-FIX-01 ~ PROD-FIX-06: Independent Review Counterexamples & Hardening
# ---------------------------------------------------------------------------

import itertools  # noqa: E402
from test_n3w_t1_core_updater_self_update import (  # noqa: E402, F401
    enrolled_host,
    offer,
    recovery,
    update,
)


def _issue_review_ticket(sb: SimpleNamespace, **kw) -> dict:
    return trial_self_update.issue_trial_systemd_guarded(
        sb.state_root,
        sb.releases,
        host_root=sb.host_root,
        query_runner=_review_query("normal"),
        transaction_id="tx-prodfix-0001",
        candidate_version="1.1.0",
        candidate_expected_sha256=sb.slots["1.1.0"][1],
        manifest_sha256=_sha("manifest-prodfix"),
        authorization_sha256=_stage_grant(sb, _sha("manifest-prodfix")),
        **kw,
    )


@pytest.mark.parametrize(
    "command",
    [boot.ACTIVATE_COMMAND, boot.RECOVERY_COMMAND, boot.RESUME_COMMAND],
)
def test_prod_fix01_foreign_controller_cgroup_rejected_before_state_or_restart(
    tmp_path, capsys, command,
):
    """PROD-FIX-01 (Review #1): Foreign cgroup controller is rejected before any state mutation or restart."""
    sb = _init_sandbox(tmp_path)
    _issue_review_ticket(sb)
    before_act = (sb.state_root / trial_startup_contract.ACTIVATION_RECORD).read_bytes()
    before_inst = (sb.state_root / trial_startup_contract.INSTALLED_RECORD).read_bytes()
    called: list[str] = []

    def fail_if_restart(self):
        called.append("restart")
        raise AssertionError("foreign controller must never reach restart_ipc")

    uid = tmp_path.stat().st_uid
    answers = itertools.chain([0], itertools.repeat(uid))
    with (
        patch.object(os, "geteuid", side_effect=lambda: next(answers)),
        patch.object(boot, "_current_process_cgroup", return_value="0::/other.service"),
        patch.object(trial_systemd.HostRuntime, "verify_slot", return_value={}),
        patch.object(trial_systemd.HostRuntime, "restart_ipc", fail_if_restart),
    ):
        rc = boot.main([command], state_root=sb.state_root, releases=sb.releases)

    err_out = capsys.readouterr().err.strip()
    assert rc == 1
    assert err_out == "updater_controller_unit_mismatch"
    assert called == []
    assert (sb.state_root / trial_startup_contract.ACTIVATION_RECORD).read_bytes() == before_act
    assert (sb.state_root / trial_startup_contract.INSTALLED_RECORD).read_bytes() == before_inst


@pytest.mark.parametrize(
    ("command", "expected_unit"),
    [
        (boot.DELEGATE_ACTIVATE_COMMAND, boot.ACTIVATE_SERVICE),
        (boot.DELEGATE_RECOVERY_COMMAND, boot.RECOVERY_SERVICE),
    ],
)
def test_prod_fix01_manual_cli_delegates_to_controlled_unit(tmp_path, capsys, command, expected_unit):
    """PROD-FIX-01: Manual CLI delegation routes cleanly through systemctl start <controlled-unit>."""
    invoked: list[list[str]] = []

    def fake_systemctl(args, timeout_s=10.0, **_kw):
        invoked.append(list(args))
        return subprocess.CompletedProcess(["systemctl", *args], 0, "", "")

    with (
        patch.object(os, "geteuid", return_value=0),
        patch.object(trial_systemd, "run_systemctl", side_effect=fake_systemctl),
    ):
        rc = boot.main([command], state_root=tmp_path, releases=tmp_path)

    assert rc == 0
    assert invoked == [["start", expected_unit]]
    assert json.loads(capsys.readouterr().out) == {"delegated": True, "unit": expected_unit}


def test_prod_fix01_activation_failure_revokes_and_delegates_independent_recovery_unit(tmp_path):
    """PROD-FIX-01 anti-regression: Activate failure NEVER impersonates recovery unit; delegates cleanly."""
    sb = _init_sandbox(tmp_path)
    _issue_review_ticket(sb)
    events: list[tuple[str, object]] = []

    class DelegatingRuntime(trial_systemd.HostRuntime):
        def verify_slot(self, path: Path) -> dict:
            if path == sb.slots["1.1.0"][0]:
                raise trial_startup_contract.BootstrapError("fixture_candidate_verify_failed")
            return {}

        def controlled_restart_ipc(self, state_root, *, caller_role, expected_tx_id, expected_unit=trial_systemd._DEFAULT_UNIT):
            events.append(("controlled_restart", caller_role, expected_unit))
            raise AssertionError("activate unit must never call recovery restart inline")

        def trigger_recovery_unit(self) -> None:
            # Must be invoked strictly OUTSIDE state_dir_lock, after Step-1 revoke in-place!
            assert not trial_startup_contract.is_state_dir_lock_held()
            snap = boot.readonly_inspect_state(sb.state_root)
            assert snap["trial"] is not None
            assert snap["trial"]["remaining_attempts"] == 0
            events.append(("trigger_recovery_unit", self.recovery_unit))
            # Simulate independent recovery.service executing inside ITS OWN recovery cgroup.
            with patch.object(boot, "_current_process_cgroup", return_value=f"0::/{self.recovery_unit}"):
                class RecoveryStub(_RecoveryRuntime):
                    recovery_unit = self.recovery_unit

                    def verify_slot(self, path):
                        return {}

                    def restart_ipc(self):
                        p, _ = boot.select_updater(sb.state_root, sb.releases, ipc=True)
                        events.append(("recovery_restart", p))

                    def verify_ipc(self, path):
                        return path

                    def require_same_process(self, path, identity):
                        assert path == identity

                res = trial_controller.resume_recovery(
                    sb.state_root, sb.releases, RecoveryStub(), force=False, expected_unit=self.recovery_unit,
                )
                assert res["outcome"] == "ROLLED_BACK"

    runtime = DelegatingRuntime()
    with patch.object(boot, "_current_process_cgroup", return_value=f"0::/{boot.ACTIVATE_SERVICE}"):
        result = trial_controller.activate_trial(sb.state_root, sb.releases, runtime, expected_unit=boot.ACTIVATE_SERVICE)

    assert result["outcome"] == "ROLLED_BACK"
    assert result["logical_state"] == trial_startup_contract.STATE_NORMAL
    assert result["recovery_required"] is False
    assert result["delegated_recovery"] is True
    assert events == [
        ("trigger_recovery_unit", boot.RECOVERY_SERVICE),
        ("recovery_restart", sb.slots["1.0.0"][0]),
    ]
    assert boot.readonly_inspect_state(sb.state_root)["trial"] is None
    _assert_grant_preserved(sb)


@pytest.mark.parametrize(
    ("env_override", "cgroup", "expected_err"),
    [
        ({}, f"0::/{boot.IPC_SERVICE}", "updater_ipc_socket_activation_required"),
        ({"LISTEN_PID": "9999999", "LISTEN_FDS": "1"}, f"0::/{boot.IPC_SERVICE}", "updater_ipc_socket_activation_required"),
        ({"LISTEN_PID": "SELF", "LISTEN_FDS": "2"}, f"0::/{boot.IPC_SERVICE}", "updater_ipc_socket_activation_required"),
        ({"LISTEN_PID": "SELF", "LISTEN_FDS": "1"}, "0::/foreign.service", "updater_ipc_unit_mismatch"),
        ({"LISTEN_PID": "SELF", "LISTEN_FDS": "1"}, f"0::/{boot.IPC_SERVICE}", "updater_ipc_socket_activation_required"),
    ],
)
def test_prod_fix02_non_socket_or_foreign_ipc_launch_fails_closed_without_consuming(
    tmp_path, capsys, env_override, cgroup, expected_err,
):
    """PROD-FIX-02 (Review #2): Unauthorized --serve-ipc fails closed with 0 ticket consumption and 0 execve."""
    sb = _init_sandbox(tmp_path)
    _issue_review_ticket(sb)
    env = {k: (str(os.getpid()) if v == "SELF" else v) for k, v in env_override.items()}
    with (
        patch.dict(os.environ, env, clear=True),
        patch.object(boot, "_current_process_cgroup", return_value=cgroup),
        patch.object(os, "execve") as mock_execve,
    ):
        rc = boot.main(["--serve-ipc"], state_root=sb.state_root, releases=sb.releases)

    err_out = capsys.readouterr().err.strip()
    assert rc == 1
    assert err_out == expected_err
    assert not mock_execve.called
    snap = boot.readonly_inspect_state(sb.state_root)
    assert snap["trial"]["remaining_attempts"] == 1


def test_prod_fix02_valid_socket_activation_consumes_once_and_launches_candidate_once(tmp_path):
    """PROD-FIX-02 positive control: Real listening AF_UNIX socket on fd 3 + matching cgroup consumes once."""
    sb = _init_sandbox(tmp_path)
    _issue_review_ticket(sb)
    sock_path = tmp_path / "ha-ota-test.sock"
    launched: list[tuple[str, tuple[str, ...]]] = []

    class ExecStop(Exception):
        pass

    def fake_execve(exe, argv, env):
        launched.append((exe, tuple(argv)))
        raise ExecStop()

    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as listener:
        listener.bind(str(sock_path))
        listener.listen(4)
        saved_fd3: int | None = None
        try:
            try:
                saved_fd3 = os.dup(3)
            except OSError:
                saved_fd3 = None
            os.dup2(listener.fileno(), 3)
            env = {"LISTEN_PID": str(os.getpid()), "LISTEN_FDS": "1"}
            with (
                patch.dict(os.environ, env, clear=True),
                patch.object(boot, "_current_process_cgroup", return_value=f"0::/{boot.IPC_SERVICE}"),
                patch.object(boot, "_locked_state", wraps=boot._locked_state) as locks,
                patch.object(os, "execve", side_effect=fake_execve),
            ):
                # 1st formal launch consumes 1->0 and launches candidate.
                with pytest.raises(ExecStop):
                    boot.main(
                        ["--serve-ipc"],
                        state_root=sb.state_root,
                        releases=sb.releases,
                        ipc_socket=sock_path,
                    )
                assert locks.call_count == 1  # no second lock between consumption and execve
                # 2nd formal launch MUST select accepted (0 additional candidate launches).
                with pytest.raises(ExecStop):
                    boot.main(
                        ["--serve-ipc"],
                        state_root=sb.state_root,
                        releases=sb.releases,
                        ipc_socket=sock_path,
                    )
        finally:
            if saved_fd3 is not None:
                os.dup2(saved_fd3, 3)
                os.close(saved_fd3)
            else:
                try:
                    os.close(3)
                except OSError:
                    pass

    assert len(launched) == 2
    assert launched[0][1][2] == str(sb.slots["1.1.0"][0])
    assert launched[1][1][2] == str(sb.slots["1.0.0"][0])
    assert boot.readonly_inspect_state(sb.state_root)["trial"]["remaining_attempts"] == 0


@pytest.mark.parametrize(
    ("mutation", "expected_err"),
    [
        ("unmodified", None),
        ("manifest_tampered", "updater_trial_authorization_mismatch"),
        ("predecessor_tampered", "updater_trial_authorization_mismatch"),
        ("expired", "updater_trial_authorization_expired"),
        ("missing", "updater_trial_authorization_missing"),
        ("revoked_consumed", "updater_activation_transaction_invalid"),
    ],
)
def test_prod_fix03_a2_dual_fault_arm_local_updater_trial_authority_verification(
    offer, enrolled_host, mutation, expected_err, monkeypatch,
):
    """PROD-FIX-03 (Review #3): A2 second fault armed but unreachable via arm_local_updater_trial + authority re-verify."""
    host, releases, _ = enrolled_host
    store = offer.state
    act_path = store / trial_startup_contract.ACTIVATION_RECORD
    grant_path = store / trial_startup_contract.TRIAL_AUTHORIZATION_RECORD
    real_sync = os.fsync
    faults: list[str] = []
    restarts: list[str] = []

    def once_each(fd: int) -> None:
        if json.loads(act_path.read_bytes()).get("trial") is not None:
            mode = os.fstat(fd).st_mode
            if not faults and stat.S_ISDIR(mode):
                faults.append("dir")
                raise OSError(errno.EIO, "directory sync")
            if faults == ["dir"] and stat.S_ISREG(mode):
                faults.append("file")
                raise OSError(errno.EIO, "compensating file sync")
        real_sync(fd)

    with (
        patch.object(os, "fsync", once_each),
        patch.object(trial_systemd.HostRuntime, "restart_ipc", side_effect=lambda self: restarts.append("restart")),
        pytest.raises(UpdaterV2Error, match="updater_persist_failed_dir_fsync"),
    ):
        update.arm_local_updater_trial(
            offer.package,
            state_root=store,
            releases=releases,
            host_root=host,
            check_systemd=True,
            query_runner=_review_query("normal"),
        )

    assert faults == ["dir"]
    assert restarts == []
    assert json.loads(act_path.read_bytes())["trial"]["remaining_attempts"] == 1
    assert grant_path.is_file()

    if mutation == "manifest_tampered":
        doc = json.loads(grant_path.read_bytes())
        doc["manifest_sha256"] = "0" * 64
        grant_path.write_text(json.dumps(doc), encoding="utf-8")
        grant_path.chmod(0o600)
    elif mutation == "predecessor_tampered":
        doc = json.loads(grant_path.read_bytes())
        doc["predecessor_pyz_sha256"] = "0" * 64
        grant_path.write_text(json.dumps(doc), encoding="utf-8")
        grant_path.chmod(0o600)
    elif mutation == "expired":
        monkeypatch.setattr(time, "time", lambda: 2147483648.0)
    elif mutation == "missing":
        grant_path.unlink()
    elif mutation == "revoked_consumed":
        rec = json.loads(act_path.read_bytes())
        rec["consumed_authorizations"] = []
        act_path.write_text(json.dumps(rec), encoding="utf-8")
        act_path.chmod(0o600)

    if expected_err is None:
        for _ in range(2):
            with pytest.raises(trial_startup_contract.BootstrapError, match="updater_trial_handoff_missing"):
                boot.select_updater_with_context(store, releases, ipc=True)
        assert json.loads(act_path.read_bytes())["trial"]["remaining_attempts"] == 1
    else:
        with pytest.raises(trial_startup_contract.BootstrapError, match=expected_err):
            boot.select_updater_with_context(store, releases, ipc=True)
        if mutation != "revoked_consumed":
            assert json.loads(act_path.read_bytes())["trial"]["remaining_attempts"] == 1


def test_prod_fix04_expiry_during_watermark_rejected_at_issue(tmp_path):
    """PROD-FIX-04 (Review #4a): Monotonic & wall deadline anchored before watermark; expiry during watermark rejects."""
    sb = _init_sandbox(tmp_path)
    wall = [1800000000]
    orig_watermark = boot._raise_watermark

    def slow_watermark(*args, **kwargs):
        result = orig_watermark(*args, **kwargs)
        wall[0] += 301
        return result

    with (
        patch.object(boot.time, "time", side_effect=lambda: wall[0]),
        patch.object(boot.time, "monotonic", side_effect=lambda: wall[0] - 800),
        patch.object(boot, "_raise_watermark", slow_watermark),
    ):
        with pytest.raises(trial_startup_contract.BootstrapError, match="updater_trial_authorization_expired"):
            _issue_review_ticket(sb, expires_at_unix=wall[0] + 300)

    assert wall[0] == 1800000301
    assert json.loads((sb.state_root / trial_startup_contract.INSTALLED_RECORD).read_bytes())["highest_accepted_version"] == "1.1.0"
    assert boot.readonly_inspect_state(sb.state_root)["trial"] is None


def test_prod_fix04_consume_expiry_before_and_after_persist_never_launches_or_restores(tmp_path):
    """PROD-FIX-04 (Review #4b): Expiry during pre-write checks OR post-persist pre-execve forbids candidate & never restores."""
    # Case A: Expiry during _verified_pyz BEFORE 1->0 write -> revokes & returns accepted.
    sb_a = _init_sandbox(tmp_path / "case_a")
    _issue_review_ticket(sb_a, now_monotonic=100)
    ticks_a = [101]
    orig_pyz = boot._verified_pyz

    def delayed_pyz(*args, **kwargs):
        res = orig_pyz(*args, **kwargs)
        ticks_a[0] = 401
        return res

    with (
        patch.object(boot.time, "monotonic", side_effect=lambda: ticks_a[0]),
        patch.object(boot, "_verified_pyz", side_effect=delayed_pyz),
    ):
        dec_a = boot.select_updater_with_context(sb_a.state_root, sb_a.releases, ipc=True)

    assert dec_a["role"] == "accepted"
    assert boot.readonly_inspect_state(sb_a.state_root)["trial"]["remaining_attempts"] == 0

    # Case B: Expiry DURING/AFTER durable 1->0 write -> returns accepted, NEVER launches candidate, NEVER restores 1!
    sb_b = _init_sandbox(tmp_path / "case_b")
    _issue_review_ticket(sb_b, now_monotonic=200)
    ticks_b = [201]
    orig_write = trial_startup_contract._write_record_staged

    def delayed_write(root, directory, name, doc, *, pre_replace_check=None):
        orig_write(root, directory, name, doc, pre_replace_check=pre_replace_check)
        if name == trial_startup_contract.ACTIVATION_RECORD and doc.get("trial", {}).get("remaining_attempts") == 0:
            ticks_b[0] = 505

    with (
        patch.object(boot.time, "monotonic", side_effect=lambda: ticks_b[0]),
        patch.object(trial_startup_contract, "_write_record_staged", side_effect=delayed_write),
    ):
        dec_b = boot.select_updater_with_context(sb_b.state_root, sb_b.releases, ipc=True)

    assert dec_b["role"] == "accepted"
    assert boot.readonly_inspect_state(sb_b.state_root)["trial"]["remaining_attempts"] == 0

    # Case C: Expiry right between select_updater_with_context returning candidate and os.execve in main()!
    sb_c = _init_sandbox(tmp_path / "case_c")
    _issue_review_ticket(sb_c, now_monotonic=300)
    ticks_c = [301]
    orig_select = boot.select_updater_with_context

    def select_then_expire(*args, **kwargs):
        res = orig_select(*args, **kwargs)
        ticks_c[0] = 605
        return res

    with (
        patch.object(boot.time, "monotonic", side_effect=lambda: ticks_c[0]),
        patch.object(boot, "_verify_formal_ipc_launch_context", return_value=None),
        patch.object(boot, "select_updater_with_context", side_effect=select_then_expire),
        patch.object(os, "execve") as mock_execve,
    ):
        rc = boot.main(["--serve-ipc"], state_root=sb_c.state_root, releases=sb_c.releases)

    assert rc == 1
    assert not mock_execve.called
    assert boot.readonly_inspect_state(sb_c.state_root)["trial"]["remaining_attempts"] == 0


def test_prod_fix05_missing_maintenance_dir_fails_closed_without_mkdir(tmp_path):
    """PROD-FIX-05 (Review #5): Missing maintenance directory fails closed without silently yielding or creating dir."""
    sb = _init_sandbox(tmp_path)
    sb.maint_dir.rmdir()
    trace: list[str] = []
    with pytest.raises(trial_startup_contract.BootstrapError, match="updater_registered_maintenance_missing"):
        _issue_review_ticket(sb, lock_trace=trace)
    assert not sb.maint_dir.exists()
    assert boot.readonly_inspect_state(sb.state_root)["trial"] is None


def test_prod_fix06_preflight_openssl_outside_state_lock_and_concurrent_recovery(offer, enrolled_host):
    """PROD-FIX-06 (Review #6): OpenSSL signature verification runs outside state_dir_lock so recovery never blocks."""
    host, releases, _ = enrolled_host
    observed_lock_held: list[bool] = []
    recovery_acquired_during_verify = threading.Event()
    verify_started = threading.Event()
    allow_verify_finish = threading.Event()
    orig_verify = update.verify_signed_bytes

    def slow_verify(*args, **kwargs):
        observed_lock_held.append(trial_startup_contract.is_state_dir_lock_held())
        verify_started.set()
        allow_verify_finish.wait(timeout=5.0)
        return orig_verify(*args, **kwargs)

    recovery_errors: list[BaseException] = []

    def concurrent_recovery():
        try:
            assert verify_started.wait(timeout=5.0)
            # While arm_local_updater_trial is inside OpenSSL verification (holding maintenance_lock),
            # independent recovery MUST immediately acquire state_dir_lock without blocking!
            with boot._locked_state(offer.state, timeout_s=0.5) as directory:
                assert boot._required_activation(directory)["trial"] is None
            recovery_acquired_during_verify.set()
        except BaseException as exc:
            recovery_errors.append(exc)
        finally:
            allow_verify_finish.set()

    worker = threading.Thread(target=concurrent_recovery)
    worker.start()
    try:
        with patch.object(update, "verify_signed_bytes", side_effect=slow_verify):
            armed = update.arm_local_updater_trial(
                offer.package,
                state_root=offer.state,
                releases=releases,
                host_root=host,
                check_systemd=True,
                query_runner=_review_query("normal"),
            )
    finally:
        allow_verify_finish.set()
        worker.join(timeout=5.0)

    assert not recovery_errors
    assert observed_lock_held == [False]
    assert recovery_acquired_during_verify.is_set()
    assert armed["status"] == "TRIAL_ARMED"
    assert (offer.state / trial_startup_contract.TRIAL_AUTHORIZATION_RECORD).is_file()


# ---------------------------------------------------------------------------
# R2-01 ~ R2-04: Round 2 Targeted Remediation Regression Suite
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("timeout_stage", ["start_socket", "restart_ipc", "show_mainpid"])
def test_r2_01_systemctl_timeouts_revoke_and_delegate_recovery(tmp_path, timeout_stage):
    """R2-01: Control systemctl TimeoutExpired is converted to BootstrapError, revokes Step 1, and delegates recovery."""
    sb = _init_sandbox(tmp_path)
    _issue_review_ticket(sb)
    delegated: list[str] = []

    injected = []

    def timeout_runner(cmd: list[str], secs: float) -> subprocess.CompletedProcess[str]:
        if timeout_stage == "start_socket" and cmd[1:3] == ["start", boot.IPC_SOCKET_UNIT]:
            injected.append(timeout_stage)
            raise subprocess.TimeoutExpired(cmd, secs)
        if timeout_stage == "restart_ipc" and cmd[1:3] == ["restart", boot.IPC_SERVICE]:
            injected.append(timeout_stage)
            raise subprocess.TimeoutExpired(cmd, secs)
        if timeout_stage == "show_mainpid" and cmd[1:4] == ["show", "-p", "MainPID"]:
            injected.append(timeout_stage)
            raise subprocess.TimeoutExpired(cmd, secs)
        return subprocess.CompletedProcess(cmd, 0, "", "")

    runtime = trial_systemd.HostRuntime(query_runner=timeout_runner, verify_ipc_timeout_s=0.1)

    def fake_delegate() -> None:
        assert not trial_startup_contract.is_state_dir_lock_held()
        snap = boot.readonly_inspect_state(sb.state_root)
        # Step 1 MUST have revoked ticket in-place before delegating to independent recovery.service!
        assert snap["trial"] is not None
        assert snap["trial"]["remaining_attempts"] == 0
        delegated.append(runtime.recovery_unit)

    with (
        patch.object(boot, "_current_process_cgroup", return_value=f"0::/{boot.ACTIVATE_SERVICE}"),
        patch.object(runtime, "verify_slot", return_value={}),
        patch.object(runtime, "trigger_recovery_unit", side_effect=fake_delegate),
    ):
        res = trial_controller.activate_trial(sb.state_root, sb.releases, runtime, expected_unit=boot.ACTIVATE_SERVICE)

    assert timeout_stage in injected
    assert delegated == [boot.RECOVERY_SERVICE]
    assert res["delegated_recovery"] is True
    assert boot.readonly_inspect_state(sb.state_root)["trial"]["remaining_attempts"] == 0
    # Next IPC selection MUST choose accepted (never candidate).
    nxt = boot.select_updater_with_context(sb.state_root, sb.releases, ipc=True)
    assert nxt["role"] == "accepted"

    # Also verify trigger_recovery_unit, delegate_controlled_unit, and query_systemd_switch_state timeouts.
    def always_timeout(cmd: list[str], secs: float) -> subprocess.CompletedProcess[str]:
        raise subprocess.TimeoutExpired(cmd, secs)

    with pytest.raises(trial_startup_contract.BootstrapError, match="updater_runtime_command_timeout"):
        trial_systemd.HostRuntime(query_runner=always_timeout).trigger_recovery_unit()
    with patch.object(os, "geteuid", return_value=0), pytest.raises(
        trial_startup_contract.BootstrapError, match="updater_runtime_command_timeout",
    ):
        trial_controller.delegate_controlled_unit(boot.ACTIVATE_SERVICE, query_runner=always_timeout)
    # Preserve existing query_systemd_switch_state timeout error code!
    with pytest.raises(trial_startup_contract.BootstrapError, match="updater_systemd_query_timeout"):
        trial_self_update.query_systemd_switch_state(query_runner=always_timeout)


@pytest.mark.parametrize("late_kind", ["pending_job", "transitional_state", "query_timeout"])
def test_r2_01_late_systemd_job_prevents_recovery_from_skipping_restart(tmp_path, late_kind):
    """R2-01: When ipc_unit has a late/pending systemd job or transitional state, Step 2 MUST NOT skip restart."""
    sb = _init_sandbox(tmp_path)
    _issue_review_ticket(sb)
    events: list[str] = []

    def query_runner(cmd: list[str], secs: float) -> subprocess.CompletedProcess[str]:
        if "list-jobs" in cmd:
            if late_kind == "query_timeout":
                raise subprocess.TimeoutExpired(cmd, secs)
            if late_kind == "pending_job":
                return subprocess.CompletedProcess(cmd, 0, f"8812 {boot.IPC_SERVICE} restart running\n", "")
            return subprocess.CompletedProcess(cmd, 0, "", "")
        if "show" in cmd:
            if late_kind == "transitional_state":
                return subprocess.CompletedProcess(
                    cmd, 0, "ActiveState=deactivating\nSubState=stop-sigterm\nMainPID=1234\n", "",
                )
            return subprocess.CompletedProcess(
                cmd, 0, "ActiveState=active\nSubState=running\nMainPID=1234\n", "",
            )
        return subprocess.CompletedProcess(cmd, 0, "", "")

    class RecoveryRuntime(trial_systemd.HostRuntime):
        def is_ipc_already_healthy(self, path: Path):
            events.append("is_ipc_already_healthy_called")
            return path  # Would have wrongly skipped restart if late-job check were absent!

        def restart_ipc(self) -> None:
            assert not trial_startup_contract.is_state_dir_lock_held()
            events.append("controlled_restart_ipc")

        def verify_slot(self, path: Path) -> dict:
            return {}

        def verify_ipc(self, path: Path):
            return path

        def require_same_process(self, path: Path, identity) -> None:
            assert path == identity

    runtime = RecoveryRuntime(query_runner=query_runner)
    with patch.object(boot, "_current_process_cgroup", return_value=f"0::/{boot.RECOVERY_SERVICE}"):
        out = trial_controller.resume_recovery(
            sb.state_root, sb.releases, runtime, force=True, expected_unit=boot.RECOVERY_SERVICE,
        )

    assert out["outcome"] == "ROLLED_BACK"
    assert out["logical_state"] == trial_startup_contract.STATE_NORMAL
    assert events == ["controlled_restart_ipc"]
    assert boot.readonly_inspect_state(sb.state_root)["trial"] is None


@pytest.mark.parametrize("case", ["unlinked", "rebound_same_path"])
def test_r2_02_unlinked_or_rebound_listening_socket_rejected_without_consuming(tmp_path, capsys, case):
    """R2-02: Unlinked or unlink+rebound socket path on fd/3 is rejected BEFORE consuming ticket."""
    sb = _init_sandbox(tmp_path)
    _issue_review_ticket(sb)
    sock_path = tmp_path / "ipc-r202.sock"
    replacement: socket.socket | None = None

    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as orig_sock:
        orig_sock.bind(str(sock_path))
        orig_sock.listen(4)
        sock_path.unlink()
        if case == "rebound_same_path":
            replacement = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
            replacement.bind(str(sock_path))
            replacement.listen(4)
        saved_fd3: int | None = None
        try:
            try:
                saved_fd3 = os.dup(3)
            except OSError:
                saved_fd3 = None
            os.dup2(orig_sock.fileno(), 3)
            env = {"LISTEN_PID": str(os.getpid()), "LISTEN_FDS": "1"}
            with (
                patch.dict(os.environ, env, clear=True),
                patch.object(boot, "_current_process_cgroup", return_value=f"0::/{boot.IPC_SERVICE}"),
                patch.object(os, "execve") as mock_execve,
            ):
                rc = boot.main(
                    ["--serve-ipc"],
                    state_root=sb.state_root,
                    releases=sb.releases,
                    ipc_socket=sock_path,
                )
        finally:
            if saved_fd3 is not None:
                os.dup2(saved_fd3, 3)
                os.close(saved_fd3)
            elif orig_sock.fileno() != 3:
                try:
                    os.close(3)
                except OSError:
                    pass
            if replacement is not None:
                replacement.close()

    assert rc == 1
    assert capsys.readouterr().err.strip() == "updater_ipc_listener_mismatch"
    assert not mock_execve.called
    assert boot.readonly_inspect_state(sb.state_root)["trial"]["remaining_attempts"] == 1


def test_r2_03_prepared_authorization_never_auto_rebuilt_and_rejects_auto_generated(offer, enrolled_host):
    """R2-03: Formal arm_local_updater_trial/arm_prepared_trial never auto-rebuild missing grants or accept auto_generated."""
    host, releases, _ = enrolled_host
    grant = offer.state / trial_startup_contract.TRIAL_AUTHORIZATION_RECORD
    original_issue = trial_self_update._issue_trial_locked

    def disappear_under_lock(*args, **kwargs):
        assert trial_startup_contract.is_state_dir_lock_held()
        grant.unlink()
        return original_issue(*args, **kwargs)

    with (
        patch.object(trial_self_update, "_issue_trial_locked", disappear_under_lock),
        pytest.raises(UpdaterV2Error, match="updater_trial_authorization_missing"),
    ):
        update.arm_local_updater_trial(
            offer.package,
            state_root=offer.state,
            releases=releases,
            host_root=host,
            check_systemd=True,
            query_runner=_review_query("normal"),
        )

    assert not grant.exists()
    assert boot.readonly_inspect_state(offer.state)["trial"] is None
    assert json.loads((offer.state / trial_startup_contract.INSTALLED_RECORD).read_bytes())["highest_accepted_version"] == "0.1.0"

    # Also verify formal arm_prepared_trial rejects an auto_generated=True file without deleting it!
    manifest_sha = hashlib.sha256((offer.package / update.RELEASE_MANIFEST).read_bytes()).hexdigest()
    auto_doc = {
        "schema": trial_startup_contract.TRIAL_AUTHORIZATION_SCHEMA,
        "manifest_sha256": manifest_sha,
        "predecessor_pyz_sha256": offer.installed_record["updater_pyz_sha256"],
        "expires_at_unix": int(time.time()) + 3600,
        "auto_generated": True,
    }
    _write_json(grant, auto_doc)
    auto_sha = hashlib.sha256(grant.read_bytes()).hexdigest()
    accepted = trial_startup_contract.Slot("0.1.0", offer.installed_record["updater_pyz_sha256"])
    cand_dir = releases / "0.2.0"
    cand_dir.mkdir(parents=True, exist_ok=True)
    cand_path = cand_dir / "ha-recovery.pyz"
    cand_path.write_bytes(offer.members["ha-recovery.pyz"])
    cand_path.chmod(0o644)
    target = trial_startup_contract.Slot("0.2.0", offer.document["updater_pyz_sha256"])

    with pytest.raises(trial_startup_contract.BootstrapError, match="updater_trial_authorization_invalid"):
        trial_self_update.arm_prepared_trial(
            offer.state,
            releases,
            accepted,
            target,
            authorization_sha256=auto_sha,
            manifest_sha256=manifest_sha,
            expires_at_unix=int(time.time()) + 3600,
        )
    assert grant.is_file()
    assert hashlib.sha256(grant.read_bytes()).hexdigest() == auto_sha
    assert json.loads((offer.state / trial_startup_contract.INSTALLED_RECORD).read_bytes())["highest_accepted_version"] == "0.1.0"


def test_r2_03_programmatic_orphan_cleanup_on_abort_sigkill_and_external_preservation(tmp_path):
    """Neither aborted publication nor a stale orphan lets the updater replace an external grant."""
    # Ordinary exception after watermark raise, before ticket publication.
    sb1 = _init_sandbox(tmp_path / "abort")
    orig_write = trial_startup_contract._write_record_staged
    external = sb1.state_root / trial_startup_contract.TRIAL_AUTHORIZATION_RECORD
    auth_sha = _stage_grant(sb1, _sha("m110"))
    identity = external.stat()

    def abort_before_ticket(root, directory, name, doc, *, pre_replace_check=None):
        if name == trial_startup_contract.ACTIVATION_RECORD:
            raise InterruptedError("simulated abort before publishing ticket")
        orig_write(root, directory, name, doc, pre_replace_check=pre_replace_check)

    with patch.object(trial_startup_contract, "_write_record_staged", abort_before_ticket), pytest.raises(InterruptedError):
        trial_self_update.issue_trial(
            sb1.state_root, sb1.releases, host_root=sb1.host_root,
            transaction_id="tx-r203-110", candidate_version="1.1.0",
            candidate_expected_sha256=sb1.slots["1.1.0"][1],
            manifest_sha256=_sha("m110"), authorization_sha256=auth_sha,
        )
    assert boot.readonly_inspect_state(sb1.state_root)["trial"] is None
    assert os.path.samestat(identity, external.stat())
    assert external.stat().st_mtime_ns == identity.st_mtime_ns
    assert hashlib.sha256(external.read_bytes()).hexdigest() == auth_sha
    assert json.loads((sb1.state_root / trial_startup_contract.INSTALLED_RECORD).read_bytes())["highest_accepted_version"] == "1.1.0"

    # After an external issuer provisions a new grant, retrying with 1.2.0 succeeds cleanly!
    issued = trial_self_update.issue_trial(
        sb1.state_root, sb1.releases, host_root=sb1.host_root,
        transaction_id="tx-r203-120", candidate_version="1.2.0",
        candidate_expected_sha256=sb1.slots["1.2.0"][1],
        manifest_sha256=_sha("m120"), authorization_sha256=_stage_grant(sb1, _sha("m120")),
    )
    assert issued["trial"]["remaining_attempts"] == 1
    assert boot.select_updater_with_context(sb1.state_root, sb1.releases, ipc=True)["role"] == "candidate"

    # Case 2: Simulated SIGKILL leaving orphan auto_generated=True file on disk with trial=None -> refuse without replacement.
    sb2 = _init_sandbox(tmp_path / "sigkill")
    orphan_grant = sb2.state_root / trial_startup_contract.TRIAL_AUTHORIZATION_RECORD
    _write_json(orphan_grant, {
        "schema": trial_startup_contract.TRIAL_AUTHORIZATION_SCHEMA,
        "manifest_sha256": _sha("m-old-sigkill"),
        "predecessor_pyz_sha256": sb2.slots["1.0.0"][1],
        "expires_at_unix": int(time.time()) + 3600,
        "auto_generated": True,
    })
    _write_json(sb2.state_root / trial_startup_contract.INSTALLED_RECORD, {
        "schema": trial_startup_contract.INSTALLED_SCHEMA,
        "updater_version": "1.0.0",
        "updater_pyz_sha256": sb2.slots["1.0.0"][1],
        "highest_accepted_version": "1.1.0",
    })
    orphan_bytes = orphan_grant.read_bytes()
    identity = orphan_grant.stat()
    with pytest.raises(trial_startup_contract.BootstrapError, match="updater_trial_authorization_invalid"):
        trial_self_update.issue_trial(
            sb2.state_root, sb2.releases, host_root=sb2.host_root,
            transaction_id="tx-r203-sigkill-120", candidate_version="1.2.0",
            candidate_expected_sha256=sb2.slots["1.2.0"][1],
            manifest_sha256=_sha("m120-sk"), authorization_sha256=hashlib.sha256(orphan_bytes).hexdigest(),
        )
    assert os.path.samestat(identity, orphan_grant.stat())
    assert orphan_grant.read_bytes() == orphan_bytes
    assert boot.readonly_inspect_state(sb2.state_root)["trial"] is None
    assert json.loads((sb2.state_root / trial_startup_contract.INSTALLED_RECORD).read_bytes())["highest_accepted_version"] == "1.1.0"

    # Case 3: Unmarked external 4-field pre-staged file that mismatches -> MUST reject and NEVER delete!
    sb3 = _init_sandbox(tmp_path / "external")
    ext_grant = sb3.state_root / trial_startup_contract.TRIAL_AUTHORIZATION_RECORD
    _write_json(ext_grant, {
        "schema": trial_startup_contract.TRIAL_AUTHORIZATION_SCHEMA,
        "manifest_sha256": _sha("m-external-other"),
        "predecessor_pyz_sha256": sb3.slots["1.0.0"][1],
        "expires_at_unix": int(time.time()) + 3600,
    })
    ext_bytes = ext_grant.read_bytes()
    with pytest.raises(trial_startup_contract.BootstrapError, match="updater_trial_authorization_mismatch"):
        trial_self_update.issue_trial(
            sb3.state_root, sb3.releases, host_root=sb3.host_root,
            transaction_id="tx-r203-ext", candidate_version="1.1.0",
            candidate_expected_sha256=sb3.slots["1.1.0"][1],
            manifest_sha256=_sha("m-different"), authorization_sha256=hashlib.sha256(ext_bytes).hexdigest(),
        )
    assert ext_grant.read_bytes() == ext_bytes


def test_r2_04_final_clock_adjacent_to_execve_blocks_expiry_during_env_copy(tmp_path, capsys):
    """R2-04: Clock expiring during os.environ.copy() is caught immediately before os.execve(); attempts stay 0."""
    sb = _init_sandbox(tmp_path)
    _issue_review_ticket(sb, now_monotonic=100)
    tick = [399.99]
    orig_copy = os.environ.copy

    def slow_copy():
        env = orig_copy()
        tick[0] = 400.01
        return env

    with (
        patch.object(boot, "_verify_formal_ipc_launch_context", return_value=None),
        patch.object(boot.time, "monotonic", side_effect=lambda: tick[0]),
        patch.object(os.environ, "copy", side_effect=slow_copy),
        patch.object(os, "execve") as mock_execve,
    ):
        rc = boot.main(["--serve-ipc"], state_root=sb.state_root, releases=sb.releases)

    assert rc == 1
    assert capsys.readouterr().err.strip() == "updater_trial_expired"
    assert not mock_execve.called
    assert boot.readonly_inspect_state(sb.state_root)["trial"]["remaining_attempts"] == 0


@pytest.mark.parametrize("wd_enabled", [False, True])
def test_r2_04_candidate_ipc_expired_at_entry_never_emits_ready_or_watchdog(tmp_path, monkeypatch, wd_enabled):
    """R2-04: Candidate IPC already expired at entry exits 75 BEFORE READY=1, WATCHDOG=1, or any dispatch."""
    sb = _init_sandbox(tmp_path)
    trial_self_update.issue_trial(
        sb.state_root,
        sb.releases,
        transaction_id="tx-r204-entry",
        candidate_version="1.1.0",
        candidate_expected_sha256=sb.slots["1.1.0"][1],
        manifest_sha256=_sha("m-r204-entry"),
        authorization_sha256=_stage_grant(sb, _sha("m-r204-entry")),
        host_root=sb.host_root,
    )
    boot.select_updater_with_context(sb.state_root, sb.releases, ipc=True)

    if wd_enabled:
        monkeypatch.setenv("WATCHDOG_USEC", "200000")
        monkeypatch.setenv("WATCHDOG_PID", str(os.getpid()))
    else:
        monkeypatch.delenv("WATCHDOG_USEC", raising=False)
        monkeypatch.delenv("WATCHDOG_PID", raising=False)

    notify_events: list[str] = []
    dispatched: list[bytes] = []
    orig_handle = ha_ipc.HaUsbIpcDispatcher.handle

    def track_handle(self, payload: bytes) -> bytes:
        dispatched.append(payload)
        return orig_handle(self, payload)

    sock_path = tmp_path / "ipc-expired.sock"
    dispatcher = ha_ipc.HaUsbIpcDispatcher(
        ha_ipc.HaUsbIpcExecutor(store=HaUsbStateStore(sb.state_root), admission_resolver=None)
    )
    server = ha_ipc.UnixSocketHaOtaServer(
        dispatcher=dispatcher,
        path=sock_path,
        expected_peer_uid=os.geteuid(),
        state_root=sb.state_root,
        trial_tx_id="tx-r204-entry",
        trial_deadline_monotonic=time.monotonic() - 1.0,
        self_slot_sha256=sb.slots["1.1.0"][1],
        notify_fn=lambda msg: notify_events.append(msg) or True,
    )
    with patch.object(ha_ipc.HaUsbIpcDispatcher, "handle", track_handle):
        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as listener:
            listener.bind(str(sock_path))
            listener.listen(4)
            exit_code = server.serve_activated(listener)

    ready_count = sum(1 for ev in notify_events if ev == "READY=1")
    watchdog_count = sum(1 for ev in notify_events if ev == "WATCHDOG=1")
    remaining = boot.readonly_inspect_state(sb.state_root)["trial"]["remaining_attempts"]

    assert ready_count == 0
    assert watchdog_count == 0
    assert len(dispatched) == 0
    assert exit_code == ha_ipc.TRIAL_TIMEOUT_EXIT_CODE == 75
    assert remaining == 0


# ---------------------------------------------------------------------------
# Round 2.1 (P1-R2-01): Pre-replace commit boundary & process liveness gate
# ---------------------------------------------------------------------------


def test_p1_r2_01_normal_commit_before_deadline_succeeds_without_rehash(tmp_path):
    """P1-R2-01 Case 1: Normal commit before deadline succeeds, preserves grant, 0 delegations, no .pyz re-hash inside pre_replace_check."""
    sb = _init_sandbox(tmp_path)
    issued = trial_self_update.issue_trial(
        sb.state_root,
        sb.releases,
        transaction_id="tx-p1r201-normal",
        candidate_version="1.1.0",
        candidate_expected_sha256=sb.slots["1.1.0"][1],
        manifest_sha256=_sha("m-p1r201-normal"),
        authorization_sha256=_stage_grant(sb, _sha("m-p1r201-normal")),
        host_root=sb.host_root,
    )
    deadline = issued["trial"]["deadline_monotonic"]
    delegations: list[str] = []
    replace_offsets: list[float] = []
    rehash_during_staged: list[int] = []
    in_terminal_staged = [False]
    orig_write_staged = trial_startup_contract._write_record_staged
    orig_verified_pyz = boot._verified_pyz
    orig_replace = os.replace

    def wrapped_write_staged(root, directory, name, record, *, pre_replace_check=None):
        is_terminal = name == trial_startup_contract.ACTIVATION_RECORD and record.get("trial") is None
        if is_terminal:
            assert callable(pre_replace_check)
            in_terminal_staged[0] = True
        try:
            return orig_write_staged(root, directory, name, record, pre_replace_check=pre_replace_check)
        finally:
            if is_terminal:
                in_terminal_staged[0] = False

    def wrapped_verified_pyz(releases, slot):
        if in_terminal_staged[0]:
            rehash_during_staged.append(1)
        return orig_verified_pyz(releases, slot)

    def observe_replace(src, dst, **kwargs):
        if dst == trial_startup_contract.ACTIVATION_RECORD:
            data = json.loads((sb.state_root / src).read_bytes())
            if data.get("trial") is None:
                replace_offsets.append(time.monotonic() - deadline)
        return orig_replace(src, dst, **kwargs)

    class Runtime(trial_systemd.HostRuntime):
        def verify_slot(self, path):
            return {}

        def restart_ipc(self):
            assert boot.select_updater_with_context(sb.state_root, sb.releases, ipc=True)["role"] == "candidate"

        def verify_ipc(self, path):
            return path

        def require_same_process(self, path, identity):
            assert path == identity

        def trigger_recovery_unit(self):
            delegations.append("recovery")

    with (
        patch.object(boot, "_current_process_cgroup", return_value=f"0::/{boot.ACTIVATE_SERVICE}"),
        patch.object(trial_startup_contract, "_write_record_staged", side_effect=wrapped_write_staged),
        patch.object(boot, "_verified_pyz", side_effect=wrapped_verified_pyz),
        patch.object(os, "replace", side_effect=observe_replace),
    ):
        outcome = trial_controller.activate_trial(sb.state_root, sb.releases, Runtime())

    snap = boot.readonly_inspect_state(sb.state_root)
    assert outcome["outcome"] == "COMMITTED"
    assert snap["accepted"]["version"] == "1.1.0"
    assert snap["trial"] is None
    _assert_grant_preserved(sb)
    assert delegations == []
    assert len(replace_offsets) == 1 and replace_offsets[0] < 0
    assert rehash_during_staged == []


def test_p1_r2_01_terminal_fsync_crossing_deadline_blocks_replace_and_rolls_back(tmp_path):
    """P1-R2-01 Case 2: Crossing deadline during terminal ACTIVATION_RECORD temp fsync aborts replace, cleans temp, preserves watermark, and recovers to 1.0.0."""
    sb = _init_sandbox(tmp_path)
    issued = trial_self_update.issue_trial(
        sb.state_root,
        sb.releases,
        transaction_id="tx-p1r201-stall",
        candidate_version="1.1.0",
        candidate_expected_sha256=sb.slots["1.1.0"][1],
        manifest_sha256=_sha("m-p1r201-stall"),
        authorization_sha256=_stage_grant(sb, _sha("m-p1r201-stall")),
        # Simulate elapsed trial time at entry without shortening the admission window.
        now_monotonic=int(time.monotonic()) - trial_self_update.DEFAULT_TRIAL_TTL_SECONDS + 3,
        host_root=sb.host_root,
    )
    deadline = issued["trial"]["deadline_monotonic"]
    orig_fsync = os.fsync
    orig_replace = os.replace
    terminal_replaces: list[float] = []
    delegations: list[str] = []

    def stalled_fsync(fd):
        orig_fsync(fd)
        if not stat.S_ISREG(os.fstat(fd).st_mode):
            return
        doc = json.loads(Path(f"/proc/self/fd/{fd}").read_bytes())
        if "trial" in doc and doc["trial"] is None and doc["accepted"]["version"] == "1.1.0":
            assert trial_startup_contract.is_state_dir_lock_held()
            assert time.monotonic() < deadline
            time.sleep(max(0.0, deadline - time.monotonic()) + 0.15)

    def observe_replace(src, dst, **kwargs):
        if dst == trial_startup_contract.ACTIVATION_RECORD:
            data = json.loads((sb.state_root / src).read_bytes())
            if data.get("trial") is None and data["accepted"]["version"] == "1.1.0":
                terminal_replaces.append(time.monotonic() - deadline)
        return orig_replace(src, dst, **kwargs)

    class RecoveryRuntime(trial_systemd.HostRuntime):
        def verify_slot(self, path):
            return {}

        def ipc_has_inflight_job_or_transition(self):
            return True

        def restart_ipc(self):
            assert boot.select_updater_with_context(sb.state_root, sb.releases, ipc=True)["slot"].version == "1.0.0"

        def verify_ipc(self, path):
            return path

        def require_same_process(self, path, identity):
            assert path == identity

    class ActivateRuntime(trial_systemd.HostRuntime):
        def verify_slot(self, path):
            return {}

        def restart_ipc(self):
            assert boot.select_updater_with_context(sb.state_root, sb.releases, ipc=True)["role"] == "candidate"

        def verify_ipc(self, path):
            return path

        def require_same_process(self, path, identity):
            assert path == identity

        def trigger_recovery_unit(self):
            assert not trial_startup_contract.is_state_dir_lock_held()
            delegations.append("recovery")
            # Before recovery completes, remaining_attempts MUST stay 0 (never restored to 1)
            # and no unpublished temp file may remain on disk.
            mid = boot.readonly_inspect_state(sb.state_root)
            assert mid["accepted"]["version"] == "1.0.0"
            assert mid["trial"]["remaining_attempts"] == 0
            assert not list(sb.state_root.glob(".updater-activation-*"))
            with patch.object(boot, "_current_process_cgroup", return_value=f"0::/{boot.RECOVERY_SERVICE}"):
                rec = trial_controller.resume_recovery(sb.state_root, sb.releases, RecoveryRuntime())
                assert rec["outcome"] == "ROLLED_BACK"

    with (
        patch.object(boot, "_current_process_cgroup", return_value=f"0::/{boot.ACTIVATE_SERVICE}"),
        patch.object(os, "fsync", side_effect=stalled_fsync),
        patch.object(os, "replace", side_effect=observe_replace),
    ):
        outcome = trial_controller.activate_trial(sb.state_root, sb.releases, ActivateRuntime())

    snap = boot.readonly_inspect_state(sb.state_root)
    installed = json.loads((sb.state_root / trial_startup_contract.INSTALLED_RECORD).read_text(encoding="utf-8"))
    assert outcome["outcome"] == "ROLLED_BACK" and outcome["reason"] == "updater_trial_expired"
    assert terminal_replaces == []
    assert delegations == ["recovery"]
    assert snap["accepted"]["version"] == "1.0.0"
    assert snap["trial"] is None
    assert len(snap["consumed_authorizations"]) == 1
    assert installed["updater_version"] == "1.0.0"
    assert installed["highest_accepted_version"] == "1.1.0"
    _assert_grant_preserved(sb)
    assert not list(sb.state_root.glob(".updater-activation-*"))


def test_p1_r2_01_expired_real_ipc_child_exiting_75_during_terminal_fsync_cannot_commit(tmp_path):
    """P1-R2-01 Case 3: Real UnixSocketHaOtaServer candidate child exits 75 during slow terminal fsync -> commit blocked and rolled back to 1.0.0."""
    import selectors

    sb = _init_sandbox(tmp_path)
    issued = trial_self_update.issue_trial(
        sb.state_root,
        sb.releases,
        transaction_id="tx-p1r201-child75",
        candidate_version="1.1.0",
        candidate_expected_sha256=sb.slots["1.1.0"][1],
        manifest_sha256=_sha("m-p1r201-child75"),
        authorization_sha256=_stage_grant(sb, _sha("m-p1r201-child75")),
        # Simulate elapsed trial time at entry without shortening the admission window.
        now_monotonic=int(time.monotonic()) - trial_self_update.DEFAULT_TRIAL_TTL_SECONDS + 3,
        host_root=sb.host_root,
    )
    deadline = issued["trial"]["deadline_monotonic"]
    orig_fsync = os.fsync
    orig_replace = os.replace
    terminal_replaces: list[float] = []
    delegations: list[str] = []

    child_code = (
        "import os, socket, sys\n"
        "from pathlib import Path\n"
        f"sys.path.insert(0, {str(ROOT / 'tools')!r})\n"
        "import n3w_t1_core_updater_ha_ipc as h\n"
        "root, sock_path, tx, dl, digest = sys.argv[1:]\n"
        "store = h.HaUsbStateStore(Path(root))\n"
        "disp = h.HaUsbIpcDispatcher(h.HaUsbIpcExecutor(store=store, admission_resolver=None))\n"
        "app = h.UnixSocketHaOtaServer(\n"
        "    dispatcher=disp, path=sock_path, expected_peer_uid=os.geteuid(),\n"
        "    state_root=Path(root), trial_tx_id=tx, trial_deadline_monotonic=int(dl),\n"
        "    self_slot_sha256=digest, notify_fn=lambda msg: print(msg, flush=True) or True,\n"
        ")\n"
        "with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as listener:\n"
        "    listener.bind(sock_path)\n"
        "    listener.listen(2)\n"
        "    raise SystemExit(app.serve_activated(listener))\n"
    )

    class Runtime(trial_systemd.HostRuntime):
        proc: subprocess.Popen[str] | None = None

        def verify_slot(self, path):
            return {}

        def restart_ipc(self):
            decision = boot.select_updater_with_context(sb.state_root, sb.releases, ipc=True)
            assert decision["role"] == "candidate"
            self.proc = subprocess.Popen(
                [
                    sys.executable,
                    "-I",
                    "-c",
                    child_code,
                    str(sb.state_root),
                    str(tmp_path / "ipc-child75.sock"),
                    decision["trial_tx_id"],
                    str(decision["deadline_monotonic"]),
                    decision["slot"].pyz_sha256,
                ],
                stdout=subprocess.PIPE,
                text=True,
            )

        def verify_ipc(self, path):
            assert self.proc is not None and self.proc.stdout is not None
            with selectors.DefaultSelector() as sel:
                sel.register(self.proc.stdout, selectors.EVENT_READ)
                assert sel.select(timeout=4)
            assert self.proc.stdout.readline().strip() == "READY=1"
            assert time.monotonic() < deadline
            return self.proc.pid

        def require_same_process(self, path, identity):
            assert self.proc is not None
            if self.proc.poll() is not None or identity != self.proc.pid:
                raise trial_startup_contract.BootstrapError("updater_ipc_process_changed")

        def trigger_recovery_unit(self):
            assert not trial_startup_contract.is_state_dir_lock_held()
            delegations.append("recovery")

    runtime = Runtime()

    def wait_child_exit_during_fsync(fd):
        orig_fsync(fd)
        if not stat.S_ISREG(os.fstat(fd).st_mode):
            return
        doc = json.loads(Path(f"/proc/self/fd/{fd}").read_bytes())
        if "trial" not in doc or doc["trial"] is not None or doc["accepted"]["version"] != "1.1.0":
            return
        assert runtime.proc is not None
        assert time.monotonic() < deadline
        assert runtime.proc.wait(timeout=6) == ha_ipc.TRIAL_TIMEOUT_EXIT_CODE == 75
        assert time.monotonic() >= deadline

    def observe_replace(src, dst, **kwargs):
        if dst == trial_startup_contract.ACTIVATION_RECORD:
            data = json.loads((sb.state_root / src).read_bytes())
            if data.get("trial") is None:
                terminal_replaces.append(time.monotonic() - deadline)
        return orig_replace(src, dst, **kwargs)

    try:
        with (
            patch.object(boot, "_current_process_cgroup", return_value=f"0::/{boot.ACTIVATE_SERVICE}"),
            patch.object(os, "fsync", side_effect=wait_child_exit_during_fsync),
            patch.object(os, "replace", side_effect=observe_replace),
        ):
            outcome = trial_controller.activate_trial(sb.state_root, sb.releases, runtime)
    finally:
        if runtime.proc is not None:
            if runtime.proc.poll() is None:
                runtime.proc.terminate()
            runtime.proc.wait(timeout=4)
            if runtime.proc.stdout is not None:
                runtime.proc.stdout.close()

    snap = boot.readonly_inspect_state(sb.state_root)
    assert outcome["outcome"] != "COMMITTED"
    assert terminal_replaces == []
    assert delegations == ["recovery"]
    assert snap["accepted"]["version"] == "1.0.0"
    assert snap["trial"]["remaining_attempts"] == 0
    assert boot.select_updater_with_context(sb.state_root, sb.releases, ipc=True)["slot"].version == "1.0.0"
    assert not list(sb.state_root.glob(".updater-activation-*"))


def test_p1_r2_01_post_replace_dir_fsync_failure_preserves_existing_persistence_semantics(tmp_path):
    """P1-R2-01 Case 4: Terminal os.replace() succeeds before deadline then parent dir_fsync fails -> raises updater_persist_failed_dir_fsync without rollback masking."""
    sb = _init_sandbox(tmp_path)
    trial_self_update.issue_trial(
        sb.state_root,
        sb.releases,
        transaction_id="tx-p1r201-dirfsync",
        candidate_version="1.1.0",
        candidate_expected_sha256=sb.slots["1.1.0"][1],
        manifest_sha256=_sha("m-p1r201-dirfsync"),
        authorization_sha256=_stage_grant(sb, _sha("m-p1r201-dirfsync")),
        host_root=sb.host_root,
    )
    orig_fsync = os.fsync
    orig_replace = os.replace
    terminal_replaced = [False]
    delegations: list[str] = []

    def track_replace(src, dst, **kwargs):
        if dst == trial_startup_contract.ACTIVATION_RECORD:
            data = json.loads((sb.state_root / src).read_bytes())
            if data.get("trial") is None and data["accepted"]["version"] == "1.1.0":
                terminal_replaced[0] = True
        return orig_replace(src, dst, **kwargs)

    def fail_dir_fsync_after_terminal_replace(fd):
        if terminal_replaced[0] and stat.S_ISDIR(os.fstat(fd).st_mode):
            raise OSError(errno.EIO, "injected terminal commit dir_fsync EIO")
        return orig_fsync(fd)

    class Runtime(trial_systemd.HostRuntime):
        def verify_slot(self, path):
            return {}

        def restart_ipc(self):
            assert boot.select_updater_with_context(sb.state_root, sb.releases, ipc=True)["role"] == "candidate"

        def verify_ipc(self, path):
            return path

        def require_same_process(self, path, identity):
            assert path == identity

        def trigger_recovery_unit(self):
            delegations.append("recovery")

    with (
        patch.object(boot, "_current_process_cgroup", return_value=f"0::/{boot.ACTIVATE_SERVICE}"),
        patch.object(os, "replace", side_effect=track_replace),
        patch.object(os, "fsync", side_effect=fail_dir_fsync_after_terminal_replace),
    ):
        with pytest.raises(trial_startup_contract.BootstrapError) as exc_info:
            trial_controller.activate_trial(sb.state_root, sb.releases, Runtime())

    assert exc_info.value.code == "updater_persist_failed_dir_fsync"
    assert delegations == []
    snap = boot.readonly_inspect_state(sb.state_root)
    assert snap["accepted"]["version"] == "1.1.0"
    assert snap["trial"] is None


def test_systemd_verifier_uses_shipped_notify_template(monkeypatch, tmp_path):
    import verify_kf199_option_c_systemd as verifier

    name = "n3w-t1-ha-ota-ipc.service"
    raw = (verifier.SYSTEMD_TEMPLATES_DIR / name).read_text()
    normal = verifier._render_official_unit(name)
    assert "Type=notify" in normal.splitlines()
    assert "WatchdogSec=30s" in normal.splitlines()
    fast = verifier._render_official_unit(name, watchdog_sec="2s")
    assert fast == normal.replace("WatchdogSec=30s", "WatchdogSec=2s")
    monkeypatch.setattr(verifier, "SYSTEMD_TEMPLATES_DIR", tmp_path)
    for drift in (raw.replace("Type=notify", "Type=exec"), raw.replace("WatchdogSec=30s", "")):
        (tmp_path / name).write_text(drift)
        with pytest.raises(ValueError, match="template drift"):
            verifier._render_official_unit(name, watchdog_sec="2s")
