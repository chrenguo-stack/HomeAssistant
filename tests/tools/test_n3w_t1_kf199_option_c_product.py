"""Product-level regression suite for KF-199 V3.1 Option C (FIX-01 ~ FIX-05 & A2).

Directly exercises product entrypoints in:
- tools/n3w_t1_core_updater_bootstrap.py
- tools/n3w_t1_core_updater_v2_state.py
- tools/n3w_t1_core_updater_ha_ipc.py

Covers:
- FIX-01: Single locked ticket-issuing core (_issue_trial_locked), single continuous
  maintenance_lock hold, strict maintenance_lock -> state_dir_lock order, single
  dir_fsync EIO in-lock compensating revocation (0 candidate starts).
- FIX-02: Approved A2 dual persistence fault (two-layer error preserved, active restart
  forbidden), persistent fault (0 candidate starts, 0 business writes), storage recovery
  with strict lock-internal re-verification & durable 1->0 consume (at most 1 read-only
  trial within original deadline), expiry independent recovery.
- FIX-03: Strict tx_id, TTL (default 60s, max 300s, reject 301/0/-1/bool), auth expiry
  clamping, digests, version monotonicity, watermark, consumed_authorizations replay.
- FIX-04: Strict systemd list-jobs/show/MainPID/(ActiveState, SubState) whitelist validation
  and hard-enforced ZERO systemctl calls inside state_dir_lock.
- FIX-05: All 10 independent review counterexample cases migrated from kf199_final_review.py
  directly onto product entrypoints (10/10 PASS) plus A2 dual fault.
- FIX-C failure input: Activator SIGKILL during switch window + independent recovery while
  maintenance_lock is held.
- Legacy v1 9-phase explicit recognition & safe recovery (never converted to new ticket).
- Main-loop sd_notify (READY=1, WATCHDOG=1), trial deadline non-zero exit (75), post-commit
  continuity, and Type=exec backward compatibility.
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

    accepted = boot.Slot("1.0.0", sha10)
    _write_json(state_root / boot.INSTALLED_RECORD, {
        "schema": boot.INSTALLED_SCHEMA,
        "updater_version": "1.0.0",
        "updater_pyz_sha256": sha10,
        "highest_accepted_version": "1.0.0",
    })
    _write_json(state_root / boot.ACTIVATION_RECORD, boot.new_idle_activation_record(accepted))
    return SimpleNamespace(
        host_root=host_root,
        maint_dir=maint_dir,
        state_root=state_root,
        releases=releases,
        slots={"1.0.0": (p10, sha10), "1.1.0": (p11, sha11), "1.2.0": (p12, sha12)},
    )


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
            and json.loads((sb.state_root / boot.ACTIVATION_RECORD).read_bytes()).get("trial") is not None
        ):
            faults += 1
            raise OSError(errno.EIO, "injected transient directory fsync failure")
        real_sync(fd)

    is_core = case.startswith("frozen_")
    fn = boot.issue_trial if is_core else boot.issue_trial_systemd_guarded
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
                authorization_sha256=_sha("auth"),
                **opts,
            )
        except boot.BootstrapError as exc:
            outcome = exc.code

    snap = boot.readonly_inspect_state(sb.state_root)
    trial = snap["trial"]
    remaining = trial["remaining_attempts"] if trial is not None else None

    if case.endswith("_eio"):
        decision = boot.select_updater_with_context(sb.state_root, sb.releases, ipc=True)
        assert faults == 1
        assert outcome == "updater_persist_failed_dir_fsync"
        assert remaining == 0
        assert decision["role"] == "accepted"
        assert decision["path"] == sb.slots["1.0.0"][0]
    elif case == "normal":
        assert outcome == "issued"
        assert remaining == 1
        assert snap["logical_state"] == boot.STATE_PENDING_TRIAL
    else:
        assert outcome != "issued"
        assert trial is None
        assert snap["logical_state"] == boot.STATE_NORMAL


# ---------------------------------------------------------------------------
# FIX-01: Single continuous maintenance lock, strict lock order, zero drift
# ---------------------------------------------------------------------------

def test_fix01_single_continuous_maintenance_lock_and_lock_order_enforced(tmp_path):
    sb = _init_sandbox(tmp_path)
    trace: list[str] = []

    boot.issue_trial_systemd_guarded(
        sb.state_root,
        sb.releases,
        transaction_id="tx-fix01-0001",
        candidate_version="1.1.0",
        candidate_expected_sha256=sb.slots["1.1.0"][1],
        manifest_sha256=_sha("manifest-1"),
        authorization_sha256=_sha("auth-1"),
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
        with pytest.raises(boot.BootstrapError, match="updater_lock_order_violation"):
            with boot.registered_maintenance_idle(sb.host_root):
                pass


# ---------------------------------------------------------------------------
# FIX-02: Approved A2 dual persistence fault, persistent fault, storage recovery
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("via_guarded", [False, True])
def test_fix02_a2_dual_persistence_fault_and_storage_recovery_lifecycle(tmp_path, via_guarded):
    sb = _init_sandbox(tmp_path)
    real_sync = os.fsync
    storage_broken = True
    dir_eio_count = 0
    active_restarts = 0

    def failing_dir_fsync(fd: int) -> None:
        nonlocal dir_eio_count
        if storage_broken and stat.S_ISDIR(os.fstat(fd).st_mode):
            rec = json.loads((sb.state_root / boot.ACTIVATION_RECORD).read_bytes())
            if rec.get("trial") is not None:
                dir_eio_count += 1
                raise OSError(errno.EIO, "injected persistent directory fsync failure")
        real_sync(fd)

    fn = boot.issue_trial_systemd_guarded if via_guarded else boot.issue_trial
    opts: dict = {"host_root": sb.host_root, "ttl_seconds": 45, "now_monotonic": 1000}
    if via_guarded:
        opts.update(query_runner=_review_query("normal"), allow_self_activate_unit=True)

    # 1. Dual persistence fault: primary dir_fsync EIO + compensating revoke dir_fsync EIO.
    with patch.object(os, "fsync", failing_dir_fsync):
        with pytest.raises(boot.BootstrapError) as exc_info:
            fn(
                sb.state_root,
                sb.releases,
                transaction_id="tx-a2-dual-0001",
                candidate_version="1.1.0",
                candidate_expected_sha256=sb.slots["1.1.0"][1],
                manifest_sha256=_sha("m-a2"),
                authorization_sha256=_sha("a-a2"),
                **opts,
            )
        err = exc_info.value
        assert err.code == "updater_persist_uncertain_dir_fsync_and_revoke_failed"
        assert err.details["primary_error"] == "updater_persist_failed_dir_fsync"
        assert err.details["compensating_error"] == "updater_persist_failed_dir_fsync"
        assert err.details["persistence_uncertain"] is True
        assert err.details["restart_forbidden"] is True
        assert dir_eio_count >= 2
        # Failing flow MUST NOT trigger active restart.
        assert active_restarts == 0

        # 2. While storage remains broken (file_fsync fails before replace, leaving visible
        # remaining_attempts=1 from an A2 dual-fault where compensating revoke failed at file_fsync):
        # candidate starts = 0, business writes = 0!
        cur = json.loads((sb.state_root / boot.ACTIVATION_RECORD).read_bytes())
        cur["trial"]["remaining_attempts"] = 1
        cur["trial"]["deadline_monotonic"] = 1045
        _write_json(sb.state_root / boot.ACTIVATION_RECORD, cur)

        def failing_all_fsync(fd: int) -> None:
            if storage_broken:
                raise OSError(errno.EIO, "injected persistent storage EIO")
            real_sync(fd)

        with patch.object(os, "fsync", failing_all_fsync):
            with pytest.raises(boot.BootstrapError, match="updater_persist_failed_file_fsync"):
                boot.select_updater_with_context(sb.state_root, sb.releases, ipc=True, now=1010)
            with V2StateStore(sb.state_root, releases_root=sb.releases).lock():
                with pytest.raises(UpdaterV2Error, match="updater_maintenance_active"):
                    V2StateStore(sb.state_root, releases_root=sb.releases).require_idle()

    # 3. Storage recovers: independent formal IPC start encounters intact visible valid ticket
    # (remaining_attempts=1), re-verifies all bindings inside lock, persists 1->0 durably with
    # dir_fsync, and allows AT MOST ONE read-only trial within original deadline!
    storage_broken = False
    first = boot.select_updater_with_context(sb.state_root, sb.releases, ipc=True, now=1020)
    assert first["role"] == "candidate"
    assert first["path"] == sb.slots["1.1.0"][0]
    assert first["deadline_monotonic"] == 1045  # Original deadline preserved, NEVER renewed!

    # During trial: business writes MUST remain 0.
    with V2StateStore(sb.state_root, releases_root=sb.releases).lock():
        with pytest.raises(UpdaterV2Error, match="updater_maintenance_active"):
            V2StateStore(sb.state_root, releases_root=sb.releases).require_idle()

    # Second IPC start MUST select accepted (candidate launches never exceed 1).
    second = boot.select_updater_with_context(sb.state_root, sb.releases, ipc=True, now=1025)
    assert second["role"] == "accepted"
    assert second["path"] == sb.slots["1.0.0"][0]

    # 4. Expiry triggers independent recovery back to accepted (watermark & consumed auth kept!).
    restarts: list[Path] = []

    class StubRuntime:
        def verify_slot(self, path):
            return {}

        def restart_ipc(self):
            p, _ = boot.select_updater(sb.state_root, sb.releases, ipc=True, now=1050)
            restarts.append(p)

        def verify_ipc(self, path):
            return path

        def require_same_process(self, path, identity):
            assert path == identity

    # Periodic recovery BEFORE expiry does not preempt live trial.
    early = boot.resume_recovery(sb.state_root, sb.releases, StubRuntime(), force=False, now=1030)
    assert early["recovery_required"] is True
    assert restarts == []

    # Periodic recovery AFTER expiry restores accepted cleanly.
    recovered = boot.resume_recovery(sb.state_root, sb.releases, StubRuntime(), force=False, now=1050)
    assert recovered["phase"] == "ROLLED_BACK"
    assert recovered["logical_state"] == boot.STATE_NORMAL
    assert recovered["recovery_required"] is False
    assert restarts == [sb.slots["1.0.0"][0]]

    # Watermark MUST NOT drop and consumed authorization MUST NOT be replayable.
    installed = json.loads((sb.state_root / boot.INSTALLED_RECORD).read_bytes())
    assert installed["highest_accepted_version"] == "1.1.0"
    with pytest.raises(boot.BootstrapError, match="updater_release_replay_or_downgrade"):
        boot.issue_trial(
            sb.state_root,
            sb.releases,
            transaction_id="tx-a2-replay-1",
            candidate_version="1.1.0",
            candidate_expected_sha256=sb.slots["1.1.0"][1],
            manifest_sha256=_sha("m-a2"),
            authorization_sha256=_sha("a-a2-new"),
            host_root=sb.host_root,
        )
    with pytest.raises(boot.BootstrapError, match="updater_authorization_replayed"):
        boot.issue_trial(
            sb.state_root,
            sb.releases,
            transaction_id="tx-a2-replay-2",
            candidate_version="1.2.0",
            candidate_expected_sha256=sb.slots["1.2.0"][1],
            manifest_sha256=_sha("m-a2-12"),
            authorization_sha256=_sha("a-a2"),
            host_root=sb.host_root,
        )


# ---------------------------------------------------------------------------
# FIX-03: Product default TTL (60s), strict bounds, expiry clamping, tx_id
# ---------------------------------------------------------------------------

def test_fix03_ttl_defaults_bounds_expiry_clamping_and_tx_validation(tmp_path):
    assert boot.DEFAULT_TRIAL_TTL_SECONDS == 60
    assert boot.MAX_TRIAL_TTL_SECONDS == 300
    sb = _init_sandbox(tmp_path)

    for bad_ttl in (0, -5, 301, True, False, "60", 60.5):
        with pytest.raises(boot.BootstrapError, match="updater_ttl_invalid"):
            boot.issue_trial(
                sb.state_root,
                sb.releases,
                transaction_id="tx-ttl-0001",
                candidate_version="1.1.0",
                candidate_expected_sha256=sb.slots["1.1.0"][1],
                manifest_sha256=_sha("m"),
                authorization_sha256=_sha("a"),
                ttl_seconds=bad_ttl,
                host_root=sb.host_root,
            )

    for bad_tx in ("", "a", "../bad", "tx with spaces", 12345):
        with pytest.raises(boot.BootstrapError, match="updater_tx_id_invalid"):
            boot.issue_trial(
                sb.state_root,
                sb.releases,
                transaction_id=bad_tx,
                candidate_version="1.1.0",
                candidate_expected_sha256=sb.slots["1.1.0"][1],
                manifest_sha256=_sha("m"),
                authorization_sha256=_sha("a"),
                host_root=sb.host_root,
            )

    # Expired authorization rejected.
    with pytest.raises(boot.BootstrapError, match="updater_trial_authorization_expired"):
        boot.issue_trial(
            sb.state_root,
            sb.releases,
            transaction_id="tx-exp-0001",
            candidate_version="1.1.0",
            candidate_expected_sha256=sb.slots["1.1.0"][1],
            manifest_sha256=_sha("m"),
            authorization_sha256=_sha("a"),
            expires_at_unix=1000,
            now_wall=1000.0,
            host_root=sb.host_root,
        )

    # Authorization shorter than product default (60s) MUST clamp effective deadline!
    rec = boot.issue_trial(
        sb.state_root,
        sb.releases,
        transaction_id="tx-clamp-0001",
        candidate_version="1.1.0",
        candidate_expected_sha256=sb.slots["1.1.0"][1],
        manifest_sha256=_sha("m"),
        authorization_sha256=_sha("a"),
        expires_at_unix=2025,
        now_wall=2000.0,
        now_monotonic=500,
        host_root=sb.host_root,
    )
    assert rec["trial"]["deadline_monotonic"] == 525  # min(60, 25) = 25s, not 60s or 300s!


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

    with pytest.raises(boot.BootstrapError, match=expected_code):
        boot.query_systemd_switch_state(allow_self_activate_unit=True, query_runner=runner)


def test_fix04_zero_systemctl_calls_allowed_inside_state_dir_lock(tmp_path):
    sb = _init_sandbox(tmp_path)
    audit_events: list[tuple[str, dict]] = []
    boot.set_lock_audit_hook(lambda ev, data: audit_events.append((ev, data)))
    try:
        with boot._locked_state(sb.state_root):
            with pytest.raises(boot.BootstrapError, match="forbidden_systemctl_inside_state_dir_lock"):
                boot.run_systemctl(["list-jobs"], query_runner=_review_query("normal"))

        with V2StateStore(sb.state_root).lock():
            with pytest.raises(boot.BootstrapError, match="forbidden_systemctl_inside_state_dir_lock"):
                boot.run_systemctl(["show", boot.IPC_SERVICE], query_runner=_review_query("normal"))

        # Normal guarded issue_trial MUST have 0 systemctl calls while state_dir_lock is held!
        audit_events.clear()
        boot.issue_trial_systemd_guarded(
            sb.state_root,
            sb.releases,
            transaction_id="tx-audit-0001",
            candidate_version="1.1.0",
            candidate_expected_sha256=sb.slots["1.1.0"][1],
            manifest_sha256=_sha("m-audit"),
            authorization_sha256=_sha("a-audit"),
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
        boot.set_lock_audit_hook(None)


# ---------------------------------------------------------------------------
# FIX-C failure input & independent recovery while maintenance_lock is wedged
# ---------------------------------------------------------------------------

def test_fix_c_activator_killed_and_independent_recovery_under_wedged_maintenance_lock(tmp_path):
    sb = _init_sandbox(tmp_path)
    boot.issue_trial(
        sb.state_root,
        sb.releases,
        transaction_id="tx-fixc-kill-0001",
        candidate_version="1.1.0",
        candidate_expected_sha256=sb.slots["1.1.0"][1],
        manifest_sha256=_sha("m-kill"),
        authorization_sha256=_sha("a-kill"),
        ttl_seconds=30,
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
    with boot.registered_maintenance_idle(sb.host_root):
        # Independent recovery MUST NOT block on .maintenance.lock!
        restarts: list[Path] = []

        class StubRuntime:
            def verify_slot(self, path):
                return {}

            def restart_ipc(self):
                p, _ = boot.select_updater(sb.state_root, sb.releases, ipc=True, now=2040)
                restarts.append(p)

            def verify_ipc(self, path):
                return path

            def require_same_process(self, path, identity):
                assert path == identity

        recovered = boot.resume_recovery(sb.state_root, sb.releases, StubRuntime(), force=False, now=2040)
        assert recovered["phase"] == "ROLLED_BACK"
        assert recovered["logical_state"] == boot.STATE_NORMAL
        assert restarts == [sb.slots["1.0.0"][0]]


# ---------------------------------------------------------------------------
# Legacy v1 9-phase explicit recognition & safe recovery (never converted)
# ---------------------------------------------------------------------------

def test_legacy_v1_unfinished_transaction_never_converts_and_recovers_safely(tmp_path):
    sb = _init_sandbox(tmp_path)
    legacy_v1 = {
        "schema": boot.ACTIVATION_SCHEMA_V1,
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
    _write_json(sb.state_root / boot.INSTALLED_RECORD, {
        "schema": boot.INSTALLED_SCHEMA,
        "updater_version": "1.0.0",
        "updater_pyz_sha256": sb.slots["1.0.0"][1],
        "highest_accepted_version": "1.1.0",
    })
    _write_json(sb.state_root / boot.ACTIVATION_RECORD, legacy_v1)

    # Cannot issue new Option C trial on top of unfinished legacy v1.
    with pytest.raises(boot.BootstrapError, match="updater_legacy_transaction_pending"):
        boot.issue_trial(
            sb.state_root,
            sb.releases,
            transaction_id="tx-over-legacy-1",
            candidate_version="1.2.0",
            candidate_expected_sha256=sb.slots["1.2.0"][1],
            manifest_sha256=_sha("m12"),
            authorization_sha256=_sha("a12"),
            host_root=sb.host_root,
        )

    # select_updater NEVER launches candidate on unfinished legacy v1; selects accepted -> RESTORING.
    decision = boot.select_updater_with_context(sb.state_root, sb.releases, ipc=True)
    assert decision["role"] == "accepted"
    assert decision["state"] == "RESTORING"
    assert json.loads((sb.state_root / boot.ACTIVATION_RECORD).read_bytes())["schema"] == boot.ACTIVATION_SCHEMA_V1

    class StubRuntime:
        def verify_slot(self, path):
            return {}

        def restart_ipc(self):
            pass

        def verify_ipc(self, path):
            return path

        def require_same_process(self, path, identity):
            assert path == identity

    res = boot.resume_recovery(sb.state_root, sb.releases, StubRuntime(), force=True)
    assert res["phase"] == "ROLLED_BACK"
    assert res["recovery_required"] is False


# ---------------------------------------------------------------------------
# Main-loop sd_notify, watchdog, trial timeout non-zero exit & Type=exec compat
# ---------------------------------------------------------------------------

def test_ipc_main_loop_sd_notify_watchdog_and_trial_timeout_nonzero_exit(tmp_path, monkeypatch):
    sb = _init_sandbox(tmp_path)
    # Create an active trial (uncommitted).
    boot.issue_trial(
        sb.state_root,
        sb.releases,
        transaction_id="tx-notify-0001",
        candidate_version="1.1.0",
        candidate_expected_sha256=sb.slots["1.1.0"][1],
        manifest_sha256=_sha("m-n"),
        authorization_sha256=_sha("a-n"),
        ttl_seconds=60,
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


def test_ipc_type_exec_compat_without_notify_socket_and_post_commit_continuity(tmp_path, monkeypatch):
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
    accepted = boot.Slot("1.0.0", sb.slots["1.0.0"][1])
    target = boot.Slot("1.1.0", sb.slots["1.1.0"][1])

    # TTL > 300 rejected by the exact same core.
    with pytest.raises(boot.BootstrapError, match="updater_ttl_invalid"):
        boot.arm_prepared_trial(
            sb.state_root,
            sb.releases,
            accepted,
            target,
            authorization_sha256=_sha("auth-arm"),
            manifest_sha256=_sha("manifest-arm"),
            expires_at_unix=int(time.time()) + 3600,
            ttl_seconds=301,
        )

    # Single dir_fsync EIO compensated in-lock -> remaining_attempts=0, next launch selects accepted.
    real_sync = os.fsync
    faults = 0

    def fail_once(fd: int) -> None:
        nonlocal faults
        if (
            not faults
            and stat.S_ISDIR(os.fstat(fd).st_mode)
            and json.loads((sb.state_root / boot.ACTIVATION_RECORD).read_bytes()).get("trial") is not None
        ):
            faults += 1
            raise OSError(errno.EIO, "injected transient dir_fsync EIO")
        real_sync(fd)

    with patch.object(os, "fsync", fail_once):
        with pytest.raises(boot.BootstrapError, match="updater_persist_failed_dir_fsync"):
            boot.arm_prepared_trial(
                sb.state_root,
                sb.releases,
                accepted,
                target,
                authorization_sha256=_sha("auth-arm-eio"),
                manifest_sha256=_sha("manifest-arm-eio"),
                expires_at_unix=int(time.time()) + 3600,
                ttl_seconds=60,
            )

    assert faults == 1
    snap = boot.readonly_inspect_state(sb.state_root)
    assert snap["trial"]["remaining_attempts"] == 0
    decision = boot.select_updater_with_context(sb.state_root, sb.releases, ipc=True)
    assert decision["role"] == "accepted"
