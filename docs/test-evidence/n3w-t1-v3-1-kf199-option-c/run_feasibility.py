#!/usr/bin/env python3
"""One-command isolated feasibility runner for KF-199 V3.1 Option C (C-01, C-02, C-03).

Usage:
    python3 docs/test-evidence/n3w-t1-v3-1-kf199-option-c/run_feasibility.py
    python3 docs/test-evidence/n3w-t1-v3-1-kf199-option-c/run_feasibility.py --json

Strictly FEASIBILITY_ONLY: uses temporary directories, real Linux subprocesses,
real fcntl.flock file locks, real AF_UNIX IPC sockets, and /proc process identity.
Touches zero product files or host runtime state.
"""

from __future__ import annotations

import argparse
import errno
import hashlib
import json
import os
import shutil
import signal
import subprocess
import sys
import tempfile
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

import option_c_prototype as proto


def _h(label: str) -> str:
    return hashlib.sha256(label.encode("utf-8")).hexdigest()


def _wait_barrier(barrier: Path, timeout_s: float = 10.0) -> None:
    deadline = time.monotonic() + timeout_s
    while not barrier.exists():
        if time.monotonic() >= deadline:
            raise TimeoutError("barrier timeout")
        time.sleep(0.005)


def _read_launch_log(path: Path) -> list[dict[str, Any]]:
    if not path.exists():
        return []
    entries: list[dict[str, Any]] = []
    for line in path.read_text(encoding="utf-8").splitlines():
        if line.strip():
            entries.append(json.loads(line))
    return entries


def _snapshot_tree_hashes(paths: list[Path]) -> dict[str, str]:
    out: dict[str, str] = {}
    for p in paths:
        if p.is_file():
            out[p.name] = proto.sha256_file(p)
        elif p.is_dir():
            for child in sorted(p.rglob("*")):
                if child.is_file():
                    out[str(child.relative_to(p.parent))] = proto.sha256_file(child)
    return out


@dataclass
class Sandbox:
    root: Path
    maint_root: Path
    state_root: Path
    releases_root: Path
    run_root: Path
    backup_dir: Path
    recovery_dir: Path
    socket_path: Path
    launch_log: Path
    slots: dict[str, tuple[Path, str]]
    service: proto.RealProcessServiceHandle

    def cleanup(self) -> None:
        self.service.stop_current()
        shutil.rmtree(self.root, ignore_errors=True)


def _make_sandbox(versions: tuple[str, ...] = ("1.0.0", "1.1.0", "1.2.0")) -> Sandbox:
    root = Path(tempfile.mkdtemp(prefix="kf199-optc-")).resolve()
    maint_root = root / "maint"
    state_root = root / "state"
    releases_root = root / "releases"
    run_root = root / "run"
    backup_dir = root / "backups"
    recovery_dir = root / "recovery-materials"
    for d in (maint_root, state_root, run_root, backup_dir, recovery_dir):
        d.mkdir(mode=0o700)
        os.chmod(d, 0o700)
    releases_root.mkdir(mode=0o755)
    os.chmod(releases_root, 0o755)

    slots: dict[str, tuple[Path, str]] = {}
    for ver in versions:
        slots[ver] = proto.write_slot_script(releases_root, ver)

    proto.init_accepted_state(state_root, releases_root, version=versions[0])
    socket_path = run_root / "ha-ota.sock"
    launch_log = root / "launches.jsonl"
    service = proto.RealProcessServiceHandle(
        maint_root=maint_root,
        state_root=state_root,
        releases_root=releases_root,
        socket_path=socket_path,
        launch_log=launch_log,
        backup_dir=backup_dir,
    )
    return Sandbox(
        root=root,
        maint_root=maint_root,
        state_root=state_root,
        releases_root=releases_root,
        run_root=run_root,
        backup_dir=backup_dir,
        recovery_dir=recovery_dir,
        socket_path=socket_path,
        launch_log=launch_log,
        slots=slots,
        service=service,
    )


def _spawn_worker(args: list[str]) -> subprocess.Popen[str]:
    return subprocess.Popen(
        [sys.executable, str(Path(__file__).resolve()), *args],
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )


# ---------------------------------------------------------------------------
# Subprocess worker modes (real Linux child processes for flock & signal tests)
# ---------------------------------------------------------------------------


def _run_worker(ns: argparse.Namespace) -> int:
    mode = ns.worker
    if mode == "consume-race":
        _wait_barrier(Path(ns.barrier))
        try:
            decision = proto.consume_for_ipc_launch(Path(ns.state_root), Path(ns.releases_root))
            if decision["selected_role"] == "candidate":
                # Actually execute the candidate binary briefly (writes launch log then exits)
                log_path = Path(ns.launch_log)
                entry = {
                    "version": decision["slot"]["version"],
                    "role": "candidate",
                    "pid": os.getpid(),
                    "tx_id": decision["trial_tx_id"],
                }
                fd = os.open(log_path, os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600)
                try:
                    os.write(fd, (json.dumps(entry) + "\n").encode("utf-8"))
                    os.fsync(fd)
                finally:
                    os.close(fd)
            print(json.dumps({"ok": True, "selected_role": decision["selected_role"]}))
            return 0
        except proto.OptionCError as err:
            print(json.dumps({"ok": False, "error": err.code}))
            return 0

    if mode == "commit-worker":
        _wait_barrier(Path(ns.barrier))
        ident = proto.ProcessIdentity(
            pid=int(ns.cand_pid),
            start_time_ticks=str(ns.cand_start_ticks),
            slot_path=str(ns.cand_slot_path),
            slot_sha256=str(ns.cand_sha),
            socket_inode=str(ns.cand_sock_inode),
        )
        try:
            proto.commit_trial(
                Path(ns.state_root),
                Path(ns.releases_root),
                transaction_id=str(ns.tx_id),
                verified_identity=ident,
                socket_path=Path(ns.socket_path),
            )
            print(json.dumps({"worker": "commit", "ok": True}))
        except proto.OptionCError as err:
            print(json.dumps({"worker": "commit", "ok": False, "error": err.code}))
        return 0

    if mode == "recover-step1-worker":
        _wait_barrier(Path(ns.barrier))
        # Runs Step 1 of recovery (state dir lock + zero attempts + tighten deadline + keep trial)
        try:
            with proto.state_dir_lock(Path(ns.state_root)) as dir_fd:
                record = proto.read_state_record(dir_fd)
                now = int(time.monotonic())
                if proto.derive_state(record) == proto.STATE_NORMAL:
                    print(json.dumps({"worker": "recover_step1", "ok": False, "error": "already_normal"}))
                    return 0
                trial = record["trial"]
                assert trial is not None
                if trial["transaction_id"] != ns.tx_id:
                    print(json.dumps({"worker": "recover_step1", "ok": False, "error": "stale_tx"}))
                    return 0
                updated = {
                    **record,
                    "trial": {
                        **trial,
                        "remaining_attempts": 0,
                        "deadline_monotonic": min(trial["deadline_monotonic"], max(1, now - 1)),
                    },
                }
                proto.atomic_write_json(Path(ns.state_root), dir_fd, proto.STATE_FILE, updated)
            print(json.dumps({"worker": "recover_step1", "ok": True}))
        except proto.OptionCError as err:
            print(json.dumps({"worker": "recover_step1", "ok": False, "error": err.code}))
        return 0

    if mode == "activator-issue-and-wait":
        proto.issue_trial(
            Path(ns.maint_root),
            Path(ns.state_root),
            Path(ns.releases_root),
            transaction_id=str(ns.tx_id),
            candidate_version=str(ns.cand_ver),
            candidate_expected_sha256=str(ns.cand_sha),
            manifest_sha256=_h(f"manifest-{ns.tx_id}"),
            authorization_sha256=_h(f"auth-{ns.tx_id}"),
            ttl_seconds=int(ns.ttl),
        )
        Path(ns.ready_file).write_text("issued\n", encoding="utf-8")
        # Wait until parent kills us (simulating activator alive after ticket issuance, then SIGKILL)
        while True:
            time.sleep(0.5)

    if mode == "activator-pause-before-commit":
        # Verify candidate identity, write ready marker, then wait for barrier (parent SIGSTOPs us)
        ident = proto.inspect_process_identity(
            int(ns.cand_pid),
            expected_slot_path=Path(ns.cand_slot_path),
            expected_slot_sha256=str(ns.cand_sha),
            expected_socket_path=Path(ns.socket_path),
        )
        Path(ns.ready_file).write_text("verified\n", encoding="utf-8")
        _wait_barrier(Path(ns.barrier), timeout_s=30.0)
        # Resurrected! Attempt BOTH stale commit and stale rollback for old tx_id
        commit_res: dict[str, Any]
        try:
            proto.commit_trial(
                Path(ns.state_root),
                Path(ns.releases_root),
                transaction_id=str(ns.tx_id),
                verified_identity=ident,
                socket_path=Path(ns.socket_path),
            )
            commit_res = {"ok": True}
        except proto.OptionCError as err:
            commit_res = {"ok": False, "error": err.code}

        dummy_svc = proto.RealProcessServiceHandle(
            maint_root=Path(ns.maint_root),
            state_root=Path(ns.state_root),
            releases_root=Path(ns.releases_root),
            socket_path=Path(ns.socket_path),
            launch_log=Path(ns.launch_log),
            backup_dir=Path(ns.backup_dir),
        )
        try:
            rec_res = proto.recover_trial(
                Path(ns.state_root),
                Path(ns.releases_root),
                dummy_svc,
                force=True,
                expected_tx_id=str(ns.tx_id),
            )
        except proto.OptionCError as err:
            rec_res = {"error": err.code}
        print(json.dumps({"stale_commit": commit_res, "stale_recover": rec_res}))
        return 0

    if mode == "wedged-maint-holder":
        with proto.maintenance_lock(Path(ns.maint_root)):
            Path(ns.ready_file).write_text("locked\n", encoding="utf-8")
            while True:
                time.sleep(0.5)

    if mode == "wedged-dir-holder":
        with proto.state_dir_lock(Path(ns.state_root)):
            Path(ns.ready_file).write_text("locked\n", encoding="utf-8")
            while True:
                time.sleep(0.5)

    if mode == "business-upgrade-worker":
        _wait_barrier(Path(ns.barrier))
        try:
            tx = proto.register_business_upgrade(
                Path(ns.maint_root),
                Path(ns.state_root),
                Path(ns.releases_root),
                self_slot_path=Path(ns.self_slot_path),
                self_version=str(ns.self_version),
                component="manager",
                target_version="2.0.0",
                business_auth_id=str(ns.auth_id),
                hold_after_lock_s=0.01,
            )
            print(json.dumps({"worker": "business", "ok": True, "tx_status": tx["status"]}))
        except proto.OptionCError as err:
            print(json.dumps({"worker": "business", "ok": False, "error": err.code}))
        return 0

    if mode == "issue-trial-worker":
        _wait_barrier(Path(ns.barrier))
        try:
            rec = proto.issue_trial(
                Path(ns.maint_root),
                Path(ns.state_root),
                Path(ns.releases_root),
                transaction_id=str(ns.tx_id),
                candidate_version=str(ns.cand_ver),
                candidate_expected_sha256=str(ns.cand_sha),
                manifest_sha256=_h(f"manifest-{ns.tx_id}"),
                authorization_sha256=_h(f"auth-{ns.tx_id}"),
                hold_after_lock_s=0.01,
            )
            print(json.dumps({"worker": "issue_trial", "ok": True, "state": proto.derive_state(rec)}))
        except proto.OptionCError as err:
            print(json.dumps({"worker": "issue_trial", "ok": False, "error": err.code}))
        return 0

    raise ValueError(f"unknown worker mode: {mode}")


# ---------------------------------------------------------------------------
# C-01: One-time trial ticket & persistence consistency
# ---------------------------------------------------------------------------


def run_c01() -> dict[str, Any]:
    results: list[dict[str, Any]] = []

    # C-01.1: 8-process concurrent consumption race -> candidate starts strictly <= 1 (exact 1)
    sb = _make_sandbox()
    try:
        _, sha11 = sb.slots["1.1.0"]
        issued = proto.issue_trial(
            sb.maint_root,
            sb.state_root,
            sb.releases_root,
            transaction_id="tx-c01-race-01",
            candidate_version="1.1.0",
            candidate_expected_sha256=sha11,
            manifest_sha256=_h("c01-race-manifest"),
            authorization_sha256=_h("c01-race-auth"),
        )
        assert "phase" not in issued and "state" not in issued
        assert proto.derive_state(issued) == proto.STATE_PENDING_TRIAL

        barrier = sb.root / "barrier"
        workers = [
            _spawn_worker(
                [
                    "--worker",
                    "consume-race",
                    "--barrier",
                    str(barrier),
                    "--state-root",
                    str(sb.state_root),
                    "--releases-root",
                    str(sb.releases_root),
                    "--launch-log",
                    str(sb.launch_log),
                ]
            )
            for _ in range(8)
        ]
        time.sleep(0.15)
        barrier.write_text("go\n", encoding="utf-8")
        outs = []
        for proc in workers:
            out, err = proc.communicate(timeout=10)
            assert proc.returncode == 0, err
            outs.append(json.loads(out.strip()))

        cand_selected = sum(1 for o in outs if o.get("selected_role") == "candidate")
        acc_selected = sum(1 for o in outs if o.get("selected_role") == "accepted")
        log_entries = _read_launch_log(sb.launch_log)
        after = proto.readonly_inspect_state(sb.state_root)
        assert cand_selected == 1
        assert acc_selected == 7
        assert len(log_entries) == 1 and log_entries[0]["version"] == "1.1.0"
        assert after["logical_state"] == proto.STATE_TRIAL_AWAITING_DECISION
        assert after["trial"]["remaining_attempts"] == 0
        results.append(
            {
                "case": "C-01.1_concurrent_8proc_consume",
                "status": "PASS",
                "candidate_starts": len(log_entries),
                "accepted_selections": acc_selected,
                "remaining_attempts_after": after["trial"]["remaining_attempts"],
            }
        )
    finally:
        sb.cleanup()

    # C-01.2: Persist-before-exec fault injection + post-consume crash + readonly probes non-consuming
    sb = _make_sandbox()
    try:
        _, sha11 = sb.slots["1.1.0"]

        # Issue-time persistence failures leave no ticket & 0 candidate launches
        issue_fail_codes: dict[str, str] = {}
        for stage in ("write", "file_fsync", "replace"):
            try:
                proto.issue_trial(
                    sb.maint_root,
                    sb.state_root,
                    sb.releases_root,
                    transaction_id=f"tx-issue-fail-{stage}",
                    candidate_version="1.1.0",
                    candidate_expected_sha256=sha11,
                    manifest_sha256=_h(f"man-{stage}"),
                    authorization_sha256=_h(f"auth-{stage}"),
                    fail_stage=stage,
                )
                raise AssertionError(f"expected failure at {stage}")
            except proto.OptionCError as err:
                issue_fail_codes[stage] = err.code
            assert proto.readonly_inspect_state(sb.state_root)["logical_state"] == proto.STATE_NORMAL

        # Issue valid ticket
        proto.issue_trial(
            sb.maint_root,
            sb.state_root,
            sb.releases_root,
            transaction_id="tx-c01-persist",
            candidate_version="1.1.0",
            candidate_expected_sha256=sha11,
            manifest_sha256=_h("c01-persist-man"),
            authorization_sha256=_h("c01-persist-auth"),
        )

        # Read-only inspection / self-check probes MUST NOT consume ticket
        for _ in range(3):
            snap = proto.readonly_inspect_state(sb.state_root)
            assert snap["logical_state"] == proto.STATE_PENDING_TRIAL
            assert snap["trial"]["remaining_attempts"] == 1

        # Consume persistence failures: write, file_fsync, replace -> 0 candidate launches
        consume_fail_codes: dict[str, str] = {}
        for stage in ("write", "file_fsync", "replace"):
            try:
                sb.service.start_via_launcher(consume_fail_stage=stage)
                raise AssertionError(f"expected consume failure at {stage}")
            except proto.OptionCError as err:
                consume_fail_codes[stage] = err.code
            assert len(_read_launch_log(sb.launch_log)) == 0
            assert proto.readonly_inspect_state(sb.state_root)["trial"]["remaining_attempts"] == 1

        # dir_fsync failure after os.replace -> candidate MUST NOT start (0 launches), and next launch sees 0
        try:
            sb.service.start_via_launcher(consume_fail_stage="dir_fsync")
            raise AssertionError("expected dir_fsync failure")
        except proto.OptionCError as err:
            consume_fail_codes["dir_fsync"] = err.code
        assert len(_read_launch_log(sb.launch_log)) == 0
        assert proto.readonly_inspect_state(sb.state_root)["trial"]["remaining_attempts"] == 0

        # Subsequent restart after dir_fsync failure selects accepted (0 candidate launches)
        res_after_dirfail = sb.service.start_via_launcher()
        assert res_after_dirfail["selected_role"] == "accepted"
        cand_logs = [e for e in _read_launch_log(sb.launch_log) if e["version"] == "1.1.0"]
        assert len(cand_logs) == 0

        # Recover cleanly, then test post-consume crash before candidate exec
        proto.recover_trial(sb.state_root, sb.releases_root, sb.service, force=True)
        _, sha12 = sb.slots["1.2.0"]
        proto.issue_trial(
            sb.maint_root,
            sb.state_root,
            sb.releases_root,
            transaction_id="tx-c01-post-consume-crash",
            candidate_version="1.2.0",
            candidate_expected_sha256=sha12,
            manifest_sha256=_h("c01-pcc-man"),
            authorization_sha256=_h("c01-pcc-auth"),
        )
        crash_res = sb.service.start_via_launcher(crash_after_consume=True)
        assert crash_res["consumed_ticket"] is True and crash_res["spawned"] is False
        assert proto.readonly_inspect_state(sb.state_root)["trial"]["remaining_attempts"] == 0
        # Next restart MUST NOT replenish ticket -> launches accepted 1.0.0, 1.2.0 launches == 0
        next_res = sb.service.start_via_launcher()
        assert next_res["selected_role"] == "accepted"
        cand12_logs = [e for e in _read_launch_log(sb.launch_log) if e["version"] == "1.2.0"]
        assert len(cand12_logs) == 0

        results.append(
            {
                "case": "C-01.2_persist_before_exec_and_faults",
                "status": "PASS",
                "issue_fail_codes": issue_fail_codes,
                "consume_fail_codes": consume_fail_codes,
                "candidate_starts_across_all_faults": len(cand_logs) + len(cand12_logs),
            }
        )
    finally:
        sb.cleanup()

    # C-01.3: Invalid / stale / cross-boot / corrupt ticket matrix -> 0 candidate launches
    sb = _make_sandbox()
    try:
        _, sha11 = sb.slots["1.1.0"]
        _, sha12 = sb.slots["1.2.0"]
        matrix_outcomes: dict[str, str] = {}

        # (a) No ticket
        r_no_ticket = sb.service.start_via_launcher()
        assert r_no_ticket["selected_role"] == "accepted"
        matrix_outcomes["no_ticket"] = "selected_accepted"

        # (b) Expired ticket (remaining=1, now >= deadline)
        now = int(time.monotonic())
        proto.issue_trial(
            sb.maint_root,
            sb.state_root,
            sb.releases_root,
            transaction_id="tx-c01-expired",
            candidate_version="1.1.0",
            candidate_expected_sha256=sha11,
            manifest_sha256=_h("c01-exp-man"),
            authorization_sha256=_h("c01-exp-auth"),
            ttl_seconds=10,
            now_monotonic=now,
        )
        r_exp = sb.service.start_via_launcher(now_monotonic=now + 15)
        assert r_exp["selected_role"] == "accepted" and r_exp.get("revoked_stale_ticket") is True
        assert proto.readonly_inspect_state(sb.state_root)["trial"]["remaining_attempts"] == 0
        matrix_outcomes["expired_ticket"] = "revoked_and_selected_accepted"

        # (c) Already consumed ticket (remaining=0)
        r_consumed = sb.service.start_via_launcher(now_monotonic=now + 1)
        assert r_consumed["selected_role"] == "accepted"
        matrix_outcomes["already_consumed"] = "selected_accepted"

        # Recover to test cross-boot
        proto.recover_trial(sb.state_root, sb.releases_root, sb.service, force=True, now_monotonic=now + 16)

        # (d) Cross-boot (boot_sha256 changed, remaining=1)
        proto.issue_trial(
            sb.maint_root,
            sb.state_root,
            sb.releases_root,
            transaction_id="tx-c01-crossboot",
            candidate_version="1.2.0",
            candidate_expected_sha256=sha12,
            manifest_sha256=_h("c01-boot-man"),
            authorization_sha256=_h("c01-boot-auth"),
            boot_sha256=_h("boot-A"),
        )
        r_boot = sb.service.start_via_launcher(boot_sha256=_h("boot-B"))
        assert r_boot["selected_role"] == "accepted" and r_boot.get("revoked_stale_ticket") is True
        matrix_outcomes["cross_boot"] = "revoked_and_selected_accepted"

        # (e) Corrupt record cases -> fail-closed (never treated as NORMAL, 0 candidate launches)
        state_file = sb.state_root / proto.STATE_FILE
        good_bytes = state_file.read_bytes()

        corrupt_cases: list[tuple[str, Any]] = [
            ("corrupt_json", lambda: state_file.write_bytes(b"{broken-json")),
            ("missing_file", lambda: state_file.unlink()),
            (
                "duplicate_keys",
                lambda: state_file.write_text(
                    '{"schema":"x","schema":"y","accepted":null,"highest_accepted_version":"1.0.0",'
                    '"consumed_authorizations":[],"trial":null}\n',
                    encoding="utf-8",
                ),
            ),
            (
                "invalid_remaining_2",
                lambda: state_file.write_text(
                    json.dumps(
                        {
                            **json.loads(good_bytes),
                            "trial": {**json.loads(good_bytes)["trial"], "remaining_attempts": 2},
                        }
                    )
                    + "\n",
                    encoding="utf-8",
                ),
            ),
            (
                "invalid_remaining_bool_true",
                lambda: state_file.write_text(
                    json.dumps(
                        {
                            **json.loads(good_bytes),
                            "trial": {**json.loads(good_bytes)["trial"], "remaining_attempts": True},
                        }
                    )
                    + "\n",
                    encoding="utf-8",
                ),
            ),
            (
                "extra_phase_field",
                lambda: state_file.write_text(
                    json.dumps({**json.loads(good_bytes), "phase": "COMMITTED"}) + "\n",
                    encoding="utf-8",
                ),
            ),
            ("bad_permissions_0644", lambda: os.chmod(state_file, 0o644)),
            (
                "symlink_state_file",
                lambda: (
                    state_file.unlink(),
                    os.symlink(sb.root / "launches.jsonl", state_file),
                ),
            ),
        ]
        for name, mutate in corrupt_cases:
            state_file.unlink(missing_ok=True)
            state_file.write_bytes(good_bytes)
            os.chmod(state_file, 0o600)
            mutate()
            try:
                proto.consume_for_ipc_launch(sb.state_root, sb.releases_root)
                raise AssertionError(f"corrupt case {name} should fail closed")
            except proto.OptionCError as err:
                matrix_outcomes[name] = f"fail_closed:{err.code}"

        # Restore good state, recover, then test tampered candidate binary digest mismatch
        state_file.unlink(missing_ok=True)
        state_file.write_bytes(good_bytes)
        os.chmod(state_file, 0o600)
        proto.recover_trial(sb.state_root, sb.releases_root, sb.service, force=True)
        cand13_path, sha13 = proto.write_slot_script(sb.releases_root, "1.3.0")
        proto.issue_trial(
            sb.maint_root,
            sb.state_root,
            sb.releases_root,
            transaction_id="tx-c01-tamper",
            candidate_version="1.3.0",
            candidate_expected_sha256=sha13,
            manifest_sha256=_h("c01-tamper-man"),
            authorization_sha256=_h("c01-tamper-auth"),
        )
        # Tamper candidate file AFTER ticket issuance, BEFORE consumption
        cand13_path.write_text(cand13_path.read_text(encoding="utf-8") + "\n# tampered\n", encoding="utf-8")
        try:
            sb.service.start_via_launcher()
            raise AssertionError("tampered candidate must fail closed")
        except proto.OptionCError as err:
            matrix_outcomes["tampered_candidate_digest"] = f"fail_closed:{err.code}"

        all_logs = _read_launch_log(sb.launch_log)
        cand_starts = [e for e in all_logs if e["version"] != "1.0.0"]
        assert len(cand_starts) == 0
        results.append(
            {
                "case": "C-01.3_invalid_stale_crossboot_corrupt_matrix",
                "status": "PASS",
                "candidate_starts": len(cand_starts),
                "scenarios_verified": len(matrix_outcomes),
                "outcomes": matrix_outcomes,
            }
        )
    finally:
        sb.cleanup()

    # C-01.4: Downgrade watermark & authorization replay protection
    sb = _make_sandbox(("1.0.0", "1.0.5", "1.1.0", "1.2.0"))
    try:
        _, sha105 = sb.slots["1.0.5"]
        _, sha11 = sb.slots["1.1.0"]
        _, sha12 = sb.slots["1.2.0"]
        auth1 = _h("c01-4-auth-1")
        proto.issue_trial(
            sb.maint_root,
            sb.state_root,
            sb.releases_root,
            transaction_id="tx-c01-wm-1",
            candidate_version="1.1.0",
            candidate_expected_sha256=sha11,
            manifest_sha256=_h("c01-4-man-1"),
            authorization_sha256=auth1,
        )
        # Consume & roll back to 1.0.0
        sb.service.start_via_launcher()
        proto.recover_trial(sb.state_root, sb.releases_root, sb.service, force=True)
        snap = proto.readonly_inspect_state(sb.state_root)
        assert snap["accepted"]["version"] == "1.0.0"
        assert snap["highest_accepted_version"] == "1.1.0"
        assert snap["trial"] is None

        checks: dict[str, str] = {}
        # Replay 1.1.0 with fresh auth -> rejected
        try:
            proto.issue_trial(
                sb.maint_root,
                sb.state_root,
                sb.releases_root,
                transaction_id="tx-c01-wm-replay",
                candidate_version="1.1.0",
                candidate_expected_sha256=sha11,
                manifest_sha256=_h("c01-4-man-2"),
                authorization_sha256=_h("c01-4-auth-2"),
            )
            raise AssertionError("version replay should fail")
        except proto.OptionCError as err:
            checks["version_replay_1.1.0"] = err.code
            assert err.code == "updater_release_replay_or_downgrade"

        # Downgrade 1.0.5 with fresh auth -> rejected
        try:
            proto.issue_trial(
                sb.maint_root,
                sb.state_root,
                sb.releases_root,
                transaction_id="tx-c01-wm-downgrade",
                candidate_version="1.0.5",
                candidate_expected_sha256=sha105,
                manifest_sha256=_h("c01-4-man-3"),
                authorization_sha256=_h("c01-4-auth-3"),
            )
            raise AssertionError("downgrade should fail")
        except proto.OptionCError as err:
            checks["downgrade_1.0.5"] = err.code
            assert err.code == "updater_release_replay_or_downgrade"

        # Reuse consumed auth1 for higher version 1.2.0 -> rejected
        try:
            proto.issue_trial(
                sb.maint_root,
                sb.state_root,
                sb.releases_root,
                transaction_id="tx-c01-auth-replay",
                candidate_version="1.2.0",
                candidate_expected_sha256=sha12,
                manifest_sha256=_h("c01-4-man-4"),
                authorization_sha256=auth1,
            )
            raise AssertionError("auth replay should fail")
        except proto.OptionCError as err:
            checks["authorization_replay"] = err.code
            assert err.code == "updater_authorization_replayed"

        # Wrong expected digest for 1.2.0 -> rejected
        try:
            proto.issue_trial(
                sb.maint_root,
                sb.state_root,
                sb.releases_root,
                transaction_id="tx-c01-bad-digest",
                candidate_version="1.2.0",
                candidate_expected_sha256=_h("wrong-digest"),
                manifest_sha256=_h("c01-4-man-5"),
                authorization_sha256=_h("c01-4-auth-5"),
            )
            raise AssertionError("digest mismatch should fail")
        except proto.OptionCError as err:
            checks["digest_mismatch"] = err.code
            assert err.code == "updater_slot_digest_mismatch"

        results.append(
            {
                "case": "C-01.4_watermark_auth_digest_guards",
                "status": "PASS",
                "watermark_after_rollback": snap["highest_accepted_version"],
                "checks": checks,
            }
        )
    finally:
        sb.cleanup()

    # C-01.5 (R-02 regression): Ticket expires while waiting for state_dir_lock -> 0 candidate launches
    sb = _make_sandbox(("1.0.0", "1.1.0"))
    holder: subprocess.Popen[str] | None = None
    try:
        _, sha11 = sb.slots["1.1.0"]
        proto.issue_trial(
            sb.maint_root,
            sb.state_root,
            sb.releases_root,
            transaction_id="tx-c01-5-lockwait-exp",
            candidate_version="1.1.0",
            candidate_expected_sha256=sha11,
            manifest_sha256=_h("c01-5-man"),
            authorization_sha256=_h("c01-5-auth"),
            ttl_seconds=1,
        )
        ready = sb.root / "c01-5-locked"
        holder = subprocess.Popen(
            [
                sys.executable,
                "-c",
                f"import fcntl, os, time, pathlib; "
                f"fd = os.open({str(sb.state_root)!r}, os.O_RDONLY | os.O_DIRECTORY); "
                f"fcntl.flock(fd, fcntl.LOCK_EX); "
                f"pathlib.Path({str(ready)!r}).write_text('1'); "
                f"time.sleep(1.7); os.close(fd)",
            ],
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
        )
        _wait_barrier(ready)
        t_before_call = int(time.monotonic())
        decision = proto.consume_for_ipc_launch(sb.state_root, sb.releases_root, lock_timeout_s=3.5)
        t_after_lock = int(time.monotonic())
        holder.wait(timeout=3.0)
        holder = None

        snap = proto.readonly_inspect_state(sb.state_root)
        cand_logs = [e for e in _read_launch_log(sb.launch_log) if e["version"] == "1.1.0"]
        assert decision["selected_role"] == "accepted"
        assert decision["consumed_ticket"] is False
        assert decision.get("revoked_stale_ticket") is True
        assert snap["trial"]["remaining_attempts"] == 0
        assert len(cand_logs) == 0
        results.append(
            {
                "case": "C-01.5_ticket_expires_while_waiting_for_state_dir_lock",
                "status": "PASS",
                "call_monotonic": t_before_call,
                "after_lock_monotonic": t_after_lock,
                "selected_role": decision["selected_role"],
                "candidate_starts": len(cand_logs),
                "revoked_stale_ticket": True,
            }
        )
    finally:
        if holder is not None and holder.poll() is None:
            os.kill(holder.pid, signal.SIGKILL)
            holder.wait(timeout=3.0)
        sb.cleanup()

    # C-01.6 (R-04 regression): Issue dir_fsync failure -> deterministic in-place revoke, 0 silent launches
    sb = _make_sandbox(("1.0.0", "1.1.0", "1.2.0"))
    try:
        _, sha11 = sb.slots["1.1.0"]
        _, sha12 = sb.slots["1.2.0"]
        auth_r04 = _h("c01-6-auth")
        try:
            proto.issue_trial(
                sb.maint_root,
                sb.state_root,
                sb.releases_root,
                transaction_id="tx-c01-6-dirfsync",
                candidate_version="1.1.0",
                candidate_expected_sha256=sha11,
                manifest_sha256=_h("c01-6-man"),
                authorization_sha256=auth_r04,
                fail_stage="dir_fsync",
            )
            raise AssertionError("expected dir_fsync error on issue")
        except proto.OptionCError as err:
            issue_err = err.code
            assert err.code == "updater_persist_failed_dir_fsync"

        # State on disk MUST already be revoked in-place (remaining=0, deadline < now), watermark monotonic!
        snap_after_fail = proto.readonly_inspect_state(sb.state_root)
        assert snap_after_fail["trial"] is not None
        assert snap_after_fail["trial"]["remaining_attempts"] == 0
        assert snap_after_fail["highest_accepted_version"] == "1.1.0"

        # Subsequent launch MUST NOT silently run candidate 1.1.0 -> selects accepted 1.0.0!
        launched = sb.service.start_via_launcher()
        assert launched["selected_role"] == "accepted" and launched["slot"]["version"] == "1.0.0"
        cand11_starts = [e for e in _read_launch_log(sb.launch_log) if e["version"] == "1.1.0"]
        assert len(cand11_starts) == 0

        # Business writes remain blocked until recovery cleanly clears the revoked trial
        w_blocked = proto.ipc_call(
            sb.socket_path, {"operation": "submit_manager_upgrade", "authorization_id": "AUTH-C01-6-BLK"}
        )
        assert w_blocked["accepted"] is False and w_blocked["code"] == "updater_trial_readonly_active"

        # Recovery clears trial without restarting healthy accepted; watermark & consumed auth remain durable!
        rec = proto.recover_trial(sb.state_root, sb.releases_root, sb.service, force=True)
        assert rec["outcome"] == "recovered" and rec["restarted_accepted"] is False
        snap_clean = proto.readonly_inspect_state(sb.state_root)
        assert snap_clean["trial"] is None and snap_clean["highest_accepted_version"] == "1.1.0"

        # Replaying auth_r04 on 1.2.0 is still rejected!
        try:
            proto.issue_trial(
                sb.maint_root,
                sb.state_root,
                sb.releases_root,
                transaction_id="tx-c01-6-replay",
                candidate_version="1.2.0",
                candidate_expected_sha256=sha12,
                manifest_sha256=_h("c01-6-man2"),
                authorization_sha256=auth_r04,
            )
            raise AssertionError("auth replay after issue dir_fsync failure must be rejected")
        except proto.OptionCError as err:
            replay_err = err.code
            assert err.code == "updater_authorization_replayed"

        results.append(
            {
                "case": "C-01.6_issue_dir_fsync_failure_deterministic_revoke",
                "status": "PASS",
                "issue_error": issue_err,
                "candidate_starts": len(cand11_starts),
                "write_blocked_before_recovery": w_blocked["code"],
                "watermark_preserved": snap_clean["highest_accepted_version"],
                "auth_replay_rejected": replay_err,
            }
        )
    finally:
        sb.cleanup()

    # C-01.7 (R-04A fix): Real os.fsync(dir_fd) EIO WITHOUT fail_stage test tag -> classified as dir_fsync & revoked
    sb = _make_sandbox(("1.0.0", "1.1.0"))
    orig_fsync = os.fsync
    try:
        _, sha11 = sb.slots["1.1.0"]
        state_st = os.lstat(sb.state_root)
        injected_count = {"dir_eio": 0}

        def _fail_once_real_dir_fsync(fd: int) -> None:
            st = os.fstat(fd)
            if (st.st_dev, st.st_ino) == (state_st.st_dev, state_st.st_ino) and injected_count["dir_eio"] == 0:
                injected_count["dir_eio"] += 1
                raise OSError(errno.EIO, "simulated kernel dir_fsync EIO")
            return orig_fsync(fd)

        os.fsync = _fail_once_real_dir_fsync  # type: ignore[assignment]
        try:
            proto.issue_trial(
                sb.maint_root,
                sb.state_root,
                sb.releases_root,
                transaction_id="tx-c01-7-real-eio",
                candidate_version="1.1.0",
                candidate_expected_sha256=sha11,
                manifest_sha256=_h("c01-7-man"),
                authorization_sha256=_h("c01-7-auth"),
            )
            raise AssertionError("expected real dir_fsync EIO to fail issue_trial")
        except proto.OptionCError as err:
            real_eio_code = err.code
            real_eio_stage = err.details.get("stage")
            assert err.code == "updater_persist_failed_dir_fsync"
            assert real_eio_stage == "dir_fsync"
        finally:
            os.fsync = orig_fsync  # type: ignore[assignment]

        snap_7 = proto.readonly_inspect_state(sb.state_root)
        assert snap_7["trial"] is not None and snap_7["trial"]["remaining_attempts"] == 0
        launched_7 = sb.service.start_via_launcher()
        assert launched_7["selected_role"] == "accepted"
        cand11_starts_7 = [e for e in _read_launch_log(sb.launch_log) if e["version"] == "1.1.0"]
        assert len(cand11_starts_7) == 0

        results.append(
            {
                "case": "C-01.7_real_dir_fsync_eio_without_fail_stage_tag",
                "status": "PASS",
                "issue_error_code": real_eio_code,
                "classified_stage": real_eio_stage,
                "remaining_attempts_after_revoke": snap_7["trial"]["remaining_attempts"],
                "candidate_starts": len(cand11_starts_7),
            }
        )
    finally:
        os.fsync = orig_fsync  # type: ignore[assignment]
        sb.cleanup()

    # C-01.8 (R-04B closure): Double persistence failure (dir_fsync fail + compensating revoke fail)
    # Records all 4 sub-scenarios honestly; marks storage-self-heal residual window as DESIGN_DECISION_REQUIRED!
    sub_18: dict[str, Any] = {}

    # Sub-scenario 1: issue dir_fsync fails + compensating revoke succeeds -> candidate starts 0
    sb = _make_sandbox(("1.0.0", "1.1.0"))
    try:
        _, sha11 = sb.slots["1.1.0"]
        try:
            proto.issue_trial(
                sb.maint_root,
                sb.state_root,
                sb.releases_root,
                transaction_id="tx-c01-8-sub1",
                candidate_version="1.1.0",
                candidate_expected_sha256=sha11,
                manifest_sha256=_h("c01-8-m1"),
                authorization_sha256=_h("c01-8-a1"),
                fail_stage="dir_fsync",
            )
            raise AssertionError("expected dir_fsync error")
        except proto.OptionCError as err:
            assert err.code == "updater_persist_failed_dir_fsync"
        dec1 = proto.consume_for_ipc_launch(sb.state_root, sb.releases_root)
        assert dec1["selected_role"] == "accepted" and dec1["consumed_ticket"] is False
        sub_18["1_dir_fsync_fail_comp_ok"] = {"status": "PASS", "candidate_starts": 0}
    finally:
        sb.cleanup()

    # Sub-scenarios 2, 3, 4: issue dir_fsync fails AND compensating revoke also fails
    sb = _make_sandbox(("1.0.0", "1.1.0"))
    orig_fsync = os.fsync
    try:
        _, sha11 = sb.slots["1.1.0"]
        try:
            proto.issue_trial(
                sb.maint_root,
                sb.state_root,
                sb.releases_root,
                transaction_id="tx-c01-8-double",
                candidate_version="1.1.0",
                candidate_expected_sha256=sha11,
                manifest_sha256=_h("c01-8-m2"),
                authorization_sha256=_h("c01-8-a2"),
                fail_stage="dir_fsync",
                fallback_fail_stage="write",
            )
            raise AssertionError("expected double failure error")
        except proto.OptionCError as err:
            assert err.code == "updater_persist_uncertain_dir_fsync_and_revoke_failed"
            assert err.details.get("primary_error") == "updater_persist_failed_dir_fsync"
            assert err.details.get("compensating_error") == "updater_persist_failed_write"
            assert err.details.get("allow_service_restart") is False
            double_err_code = err.code
            double_err_details = err.details
        # Caller honors allow_service_restart == False -> 0 active restarts triggered!
        assert sb.service.restart_count == 0
        sub_18["2_double_fail_explicit_uncertain_no_restart"] = {
            "status": "PASS",
            "error_code": double_err_code,
            "primary_error": double_err_details["primary_error"],
            "compensating_error": double_err_details["compensating_error"],
            "allow_service_restart": double_err_details["allow_service_restart"],
            "active_service_restarts": sb.service.restart_count,
        }

        # Sub-scenario 3: Storage stays broken (dir_fsync keeps raising EIO) -> consume barrier blocks, 0 candidate starts
        state_st = os.lstat(sb.state_root)

        def _persistent_dir_eio(fd: int) -> None:
            st = os.fstat(fd)
            if (st.st_dev, st.st_ino) == (state_st.st_dev, state_st.st_ino):
                raise OSError(errno.EIO, "persistent storage EIO")
            return orig_fsync(fd)

        os.fsync = _persistent_dir_eio  # type: ignore[assignment]
        persistent_err = None
        try:
            proto.consume_for_ipc_launch(sb.state_root, sb.releases_root)
            raise AssertionError("persistent dir_fsync EIO must block consume")
        except OSError as exc:
            persistent_err = f"OSError(errno={exc.errno})"
        finally:
            os.fsync = orig_fsync  # type: ignore[assignment]
        sub_18["3_persistent_storage_fault_blocked"] = {
            "status": "PASS",
            "blocked_by": persistent_err,
            "candidate_starts": 0,
        }

        # Sub-scenario 4: Storage subsequently self-heals while the replaced visible ticket (remaining=1)
        # remains on disk, and an unrelated/later restart occurs -> record actual behavior honestly!
        snap_before_heal = proto.readonly_inspect_state(sb.state_root)
        dec_after_heal = proto.consume_for_ipc_launch(sb.state_root, sb.releases_root)
        sub_18["4_storage_self_heal_residual_visible_ticket"] = {
            "status": "DESIGN_DECISION_REQUIRED",
            "disk_remaining_before_heal": snap_before_heal["trial"]["remaining_attempts"],
            "observed_selected_role_if_restarted_after_heal": dec_after_heal["selected_role"],
            "observed_consumed_ticket": dec_after_heal["consumed_ticket"],
            "note": (
                "Under single-file atomic replace without 2PC or a 3rd lock, if os.replace succeeded, "
                "both dir_fsync and compensating revoke failed, and storage later self-heals, a complete "
                "remaining=1 ticket remains on disk and an unrelated restart can still consume that single "
                "bounded read-only attempt unless V3.1 defines an explicit policy for this double-EIO self-heal window."
            ),
        }
    finally:
        os.fsync = orig_fsync  # type: ignore[assignment]
        sb.cleanup()

    results.append(
        {
            "case": "C-01.8_double_persistence_failure_boundary",
            "status": "DESIGN_DECISION_REQUIRED",
            "sub_scenarios": sub_18,
        }
    )

    c01_status = "PASS" if all(c["status"] == "PASS" for c in results) else "DESIGN_DECISION_REQUIRED"
    return {"group": "C-01", "status": c01_status, "cases": results}


# ---------------------------------------------------------------------------
# C-02: Commit/Rollback concurrency & fault recovery
# ---------------------------------------------------------------------------


def run_c02() -> dict[str, Any]:
    results: list[dict[str, Any]] = []

    # C-02.1: Commit vs Rollback race (deterministic both orders + 10-round multi-process race)
    race_commit_wins = 0
    race_recover_wins = 0

    # Deterministic A: Commit wins -> Recovery sees already_normal and does NOT roll back
    sb = _make_sandbox()
    try:
        _, sha11 = sb.slots["1.1.0"]
        proto.issue_trial(
            sb.maint_root,
            sb.state_root,
            sb.releases_root,
            transaction_id="tx-c02-det-a",
            candidate_version="1.1.0",
            candidate_expected_sha256=sha11,
            manifest_sha256=_h("c02-da-man"),
            authorization_sha256=_h("c02-da-auth"),
        )
        launched = sb.service.start_via_launcher()
        assert launched["selected_role"] == "candidate"
        proto.commit_trial(
            sb.state_root,
            sb.releases_root,
            transaction_id="tx-c02-det-a",
            verified_identity=launched["identity"],
            socket_path=sb.socket_path,
        )
        rec_after = proto.recover_trial(
            sb.state_root, sb.releases_root, sb.service, force=True, expected_tx_id="tx-c02-det-a"
        )
        assert rec_after["outcome"] == "already_normal"
        assert proto.readonly_inspect_state(sb.state_root)["accepted"]["version"] == "1.1.0"
    finally:
        sb.cleanup()

    # Deterministic B: Recovery Step 1 wins (force=True tightens deadline) -> Commit rejected -> Recovery finishes
    sb = _make_sandbox()
    try:
        _, sha11 = sb.slots["1.1.0"]
        proto.issue_trial(
            sb.maint_root,
            sb.state_root,
            sb.releases_root,
            transaction_id="tx-c02-det-b",
            candidate_version="1.1.0",
            candidate_expected_sha256=sha11,
            manifest_sha256=_h("c02-db-man"),
            authorization_sha256=_h("c02-db-auth"),
            ttl_seconds=120,
        )
        launched = sb.service.start_via_launcher()
        try:
            proto.recover_trial(
                sb.state_root,
                sb.releases_root,
                sb.service,
                force=True,
                expected_tx_id="tx-c02-det-b",
                interrupt_after_step=1,
            )
        except proto.OptionCError as err:
            assert err.code == "injected_interrupt_after_step_1"
        # Old activator tries to commit now -> MUST fail immediately because deadline was tightened!
        try:
            proto.commit_trial(
                sb.state_root,
                sb.releases_root,
                transaction_id="tx-c02-det-b",
                verified_identity=launched["identity"],
                socket_path=sb.socket_path,
            )
            raise AssertionError("commit must fail after Step 1 early rollback")
        except proto.OptionCError as err:
            assert err.code == "updater_commit_expired_or_revoked"
        # Finish recovery
        rec_fin = proto.recover_trial(sb.state_root, sb.releases_root, sb.service, force=True)
        assert rec_fin["outcome"] == "recovered"
        assert proto.readonly_inspect_state(sb.state_root)["accepted"]["version"] == "1.0.0"
        assert proto.readonly_inspect_state(sb.state_root)["trial"] is None
    finally:
        sb.cleanup()

    # 10-round real multi-process race on state_dir_lock
    for i in range(10):
        sb = _make_sandbox()
        try:
            _, sha11 = sb.slots["1.1.0"]
            tx_id = f"tx-c02-race-{i:02d}"
            proto.issue_trial(
                sb.maint_root,
                sb.state_root,
                sb.releases_root,
                transaction_id=tx_id,
                candidate_version="1.1.0",
                candidate_expected_sha256=sha11,
                manifest_sha256=_h(f"man-{tx_id}"),
                authorization_sha256=_h(f"auth-{tx_id}"),
                ttl_seconds=120,
            )
            launched = sb.service.start_via_launcher()
            ident = launched["identity"]
            barrier = sb.root / "race-barrier"
            p_commit = _spawn_worker(
                [
                    "--worker",
                    "commit-worker",
                    "--barrier",
                    str(barrier),
                    "--state-root",
                    str(sb.state_root),
                    "--releases-root",
                    str(sb.releases_root),
                    "--socket-path",
                    str(sb.socket_path),
                    "--tx-id",
                    tx_id,
                    "--cand-pid",
                    str(ident.pid),
                    "--cand-start-ticks",
                    ident.start_time_ticks,
                    "--cand-slot-path",
                    ident.slot_path,
                    "--cand-sha",
                    ident.slot_sha256,
                    "--cand-sock-inode",
                    str(ident.socket_inode),
                ]
            )
            p_rec = _spawn_worker(
                [
                    "--worker",
                    "recover-step1-worker",
                    "--barrier",
                    str(barrier),
                    "--state-root",
                    str(sb.state_root),
                    "--tx-id",
                    tx_id,
                ]
            )
            time.sleep(0.08)
            barrier.write_text("go\n", encoding="utf-8")
            out_c, err_c = p_commit.communicate(timeout=10)
            out_r, err_r = p_rec.communicate(timeout=10)
            assert p_commit.returncode == 0 and p_rec.returncode == 0, (err_c, err_r)
            res_c = json.loads(out_c.strip())
            res_r = json.loads(out_r.strip())
            # Strictly mutually exclusive winner!
            assert (1 if res_c["ok"] else 0) + (1 if res_r["ok"] else 0) == 1, (res_c, res_r)
            if res_c["ok"]:
                race_commit_wins += 1
                snap = proto.readonly_inspect_state(sb.state_root)
                assert snap["accepted"]["version"] == "1.1.0" and snap["trial"] is None
            else:
                race_recover_wins += 1
                snap = proto.readonly_inspect_state(sb.state_root)
                assert snap["accepted"]["version"] == "1.0.0" and snap["trial"] is not None
                fin = proto.recover_trial(sb.state_root, sb.releases_root, sb.service, force=True)
                assert fin["outcome"] == "recovered"
                assert proto.readonly_inspect_state(sb.state_root)["trial"] is None
        finally:
            sb.cleanup()

    results.append(
        {
            "case": "C-02.1_commit_vs_rollback_lock_race",
            "status": "PASS",
            "deterministic_orders_verified": 2,
            "multiprocess_race_rounds": 10,
            "commit_wins": race_commit_wins,
            "recover_wins": race_recover_wins,
            "dual_winners": 0,
        }
    )

    # C-02.2: Commit critical-point candidate crash (pre-replace, process-swap, post-replace)
    # Case A: Candidate SIGKILLed right before identity recheck inside commit lock
    sb = _make_sandbox()
    try:
        _, sha11 = sb.slots["1.1.0"]
        proto.issue_trial(
            sb.maint_root,
            sb.state_root,
            sb.releases_root,
            transaction_id="tx-c02-crash-pre",
            candidate_version="1.1.0",
            candidate_expected_sha256=sha11,
            manifest_sha256=_h("c02-cp-man"),
            authorization_sha256=_h("c02-cp-auth"),
        )
        launched = sb.service.start_via_launcher()

        def _kill_before_replace() -> None:
            assert sb.service.proc is not None
            os.kill(sb.service.proc.pid, signal.SIGKILL)
            sb.service.proc.wait(timeout=3.0)

        try:
            proto.commit_trial(
                sb.state_root,
                sb.releases_root,
                transaction_id="tx-c02-crash-pre",
                verified_identity=launched["identity"],
                socket_path=sb.socket_path,
                before_replace_hook=_kill_before_replace,
            )
            raise AssertionError("commit must fail when candidate dies before replace")
        except proto.OptionCError as err:
            pre_crash_err = err.code
            assert err.code in ("updater_proc_missing", "updater_proc_zombie")
        assert proto.readonly_inspect_state(sb.state_root)["accepted"]["version"] == "1.0.0"
        assert proto.readonly_inspect_state(sb.state_root)["trial"] is not None
        rec = proto.recover_trial(sb.state_root, sb.releases_root, sb.service, force=True)
        assert rec["outcome"] == "recovered"
    finally:
        sb.cleanup()

    # Case B: Process replaced on socket before commit
    sb = _make_sandbox()
    try:
        _, sha11 = sb.slots["1.1.0"]
        proto.issue_trial(
            sb.maint_root,
            sb.state_root,
            sb.releases_root,
            transaction_id="tx-c02-proc-swap",
            candidate_version="1.1.0",
            candidate_expected_sha256=sha11,
            manifest_sha256=_h("c02-ps-man"),
            authorization_sha256=_h("c02-ps-auth"),
        )
        launched = sb.service.start_via_launcher()
        old_ident = launched["identity"]
        # Restart service -> spawns accepted 1.0.0 on the socket (different PID + different slot)
        sb.service.start_via_launcher()
        try:
            proto.commit_trial(
                sb.state_root,
                sb.releases_root,
                transaction_id="tx-c02-proc-swap",
                verified_identity=old_ident,
                socket_path=sb.socket_path,
            )
            raise AssertionError("commit must fail when process was replaced")
        except proto.OptionCError as err:
            swap_err = err.code
            assert err.code in (
                "updater_proc_missing",
                "updater_proc_slot_mismatch",
                "updater_commit_process_changed",
            )
    finally:
        sb.cleanup()

    # Case C: Candidate crashes AFTER atomic os.replace committed accepted=1.1.0, trial=None
    sb = _make_sandbox()
    try:
        _, sha11 = sb.slots["1.1.0"]
        proto.issue_trial(
            sb.maint_root,
            sb.state_root,
            sb.releases_root,
            transaction_id="tx-c02-crash-post",
            candidate_version="1.1.0",
            candidate_expected_sha256=sha11,
            manifest_sha256=_h("c02-post-man"),
            authorization_sha256=_h("c02-post-auth"),
        )
        launched = sb.service.start_via_launcher()

        def _kill_after_replace() -> None:
            assert sb.service.proc is not None
            os.kill(sb.service.proc.pid, signal.SIGKILL)
            sb.service.proc.wait(timeout=3.0)

        proto.commit_trial(
            sb.state_root,
            sb.releases_root,
            transaction_id="tx-c02-crash-post",
            verified_identity=launched["identity"],
            socket_path=sb.socket_path,
            after_replace_hook=_kill_after_replace,
        )
        snap = proto.readonly_inspect_state(sb.state_root)
        assert snap["accepted"]["version"] == "1.1.0" and snap["trial"] is None
        # Recovery sees already_normal -> does NOT auto-downgrade!
        rec_post = proto.recover_trial(sb.state_root, sb.releases_root, sb.service, force=True)
        assert rec_post["outcome"] == "already_normal"
        assert proto.readonly_inspect_state(sb.state_root)["accepted"]["version"] == "1.1.0"
    finally:
        sb.cleanup()

    results.append(
        {
            "case": "C-02.2_commit_critical_point_crashes",
            "status": "PASS",
            "pre_replace_crash_error": pre_crash_err,
            "process_swap_error": swap_err,
            "post_replace_crash_accepted_preserved": "1.1.0",
        }
    )

    # C-02.3: Activator death after issuance & activator SIGSTOP/SIGCONT resurrection across new tx2
    # Subcase A: Activator SIGKILLed right after issuing ticket
    sb = _make_sandbox()
    try:
        _, sha11 = sb.slots["1.1.0"]
        ready = sb.root / "act-ready"
        act = _spawn_worker(
            [
                "--worker",
                "activator-issue-and-wait",
                "--maint-root",
                str(sb.maint_root),
                "--state-root",
                str(sb.state_root),
                "--releases-root",
                str(sb.releases_root),
                "--tx-id",
                "tx-c02-act-dead",
                "--cand-ver",
                "1.1.0",
                "--cand-sha",
                sha11,
                "--ttl",
                "2",
                "--ready-file",
                str(ready),
            ]
        )
        _wait_barrier(ready)
        os.kill(act.pid, signal.SIGKILL)
        act.wait(timeout=3.0)

        # Service starts -> candidate starts strictly once
        launched = sb.service.start_via_launcher()
        assert launched["selected_role"] == "candidate"
        # Before expiry, non-forced recovery observes trial_still_live
        rec_early = proto.recover_trial(sb.state_root, sb.releases_root, sb.service, force=False)
        assert rec_early["outcome"] == "trial_still_live"
        # After deadline expires, external recovery restores 1.0.0 and clears trial
        rec_expired = proto.recover_trial(
            sb.state_root,
            sb.releases_root,
            sb.service,
            force=False,
            now_monotonic=int(time.monotonic()) + 10,
        )
        assert rec_expired["outcome"] == "recovered"
        assert proto.readonly_inspect_state(sb.state_root)["accepted"]["version"] == "1.0.0"
        assert proto.readonly_inspect_state(sb.state_root)["trial"] is None
    finally:
        sb.cleanup()

    # Subcase B: Activator 1 SIGSTOPped before commit, tx1 rolled back, tx2 started, Activator 1 SIGCONTed
    sb = _make_sandbox()
    try:
        _, sha11 = sb.slots["1.1.0"]
        _, sha12 = sb.slots["1.2.0"]
        proto.issue_trial(
            sb.maint_root,
            sb.state_root,
            sb.releases_root,
            transaction_id="tx-c02-old-tx1",
            candidate_version="1.1.0",
            candidate_expected_sha256=sha11,
            manifest_sha256=_h("c02-tx1-man"),
            authorization_sha256=_h("c02-tx1-auth"),
        )
        launched1 = sb.service.start_via_launcher()
        ident1 = launched1["identity"]
        ready_p = sb.root / "pause-ready"
        barrier_p = sb.root / "pause-barrier"
        act1 = _spawn_worker(
            [
                "--worker",
                "activator-pause-before-commit",
                "--maint-root",
                str(sb.maint_root),
                "--state-root",
                str(sb.state_root),
                "--releases-root",
                str(sb.releases_root),
                "--socket-path",
                str(sb.socket_path),
                "--launch-log",
                str(sb.launch_log),
                "--backup-dir",
                str(sb.backup_dir),
                "--tx-id",
                "tx-c02-old-tx1",
                "--cand-pid",
                str(ident1.pid),
                "--cand-slot-path",
                ident1.slot_path,
                "--cand-sha",
                ident1.slot_sha256,
                "--ready-file",
                str(ready_p),
                "--barrier",
                str(barrier_p),
            ]
        )
        _wait_barrier(ready_p)
        # Freeze Activator 1 with real SIGSTOP!
        os.kill(act1.pid, signal.SIGSTOP)
        # Recover tx1 -> restores 1.0.0, clears trial
        rec1 = proto.recover_trial(sb.state_root, sb.releases_root, sb.service, force=True)
        assert rec1["outcome"] == "recovered"

        # Start new transaction tx2 (1.2.0)
        proto.issue_trial(
            sb.maint_root,
            sb.state_root,
            sb.releases_root,
            transaction_id="tx-c02-new-tx2",
            candidate_version="1.2.0",
            candidate_expected_sha256=sha12,
            manifest_sha256=_h("c02-tx2-man"),
            authorization_sha256=_h("c02-tx2-auth"),
        )
        launched2 = sb.service.start_via_launcher()
        assert launched2["selected_role"] == "candidate" and launched2["slot"]["version"] == "1.2.0"

        # Now resurrect frozen Activator 1 with SIGCONT!
        barrier_p.write_text("resume\n", encoding="utf-8")
        os.kill(act1.pid, signal.SIGCONT)
        out_a1, err_a1 = act1.communicate(timeout=10)
        assert act1.returncode == 0, err_a1
        stale_res = json.loads(out_a1.strip())
        assert stale_res["stale_commit"]["ok"] is False
        assert stale_res["stale_commit"]["error"] == "updater_commit_tx_mismatch"
        assert stale_res["stale_recover"]["outcome"] == "stale_tx_ignored"

        # tx2 is completely untouched and commits cleanly!
        proto.commit_trial(
            sb.state_root,
            sb.releases_root,
            transaction_id="tx-c02-new-tx2",
            verified_identity=launched2["identity"],
            socket_path=sb.socket_path,
        )
        snap2 = proto.readonly_inspect_state(sb.state_root)
        assert snap2["accepted"]["version"] == "1.2.0" and snap2["trial"] is None

        results.append(
            {
                "case": "C-02.3_activator_death_and_sigstop_resurrection",
                "status": "PASS",
                "dead_activator_recovered": True,
                "stale_commit_error": stale_res["stale_commit"]["error"],
                "stale_recover_outcome": stale_res["stale_recover"]["outcome"],
                "new_tx2_committed_version": snap2["accepted"]["version"],
            }
        )
    finally:
        sb.cleanup()

    # C-02.4: Strict 4-step recovery order & resumability across interruption at EVERY step
    sb = _make_sandbox()
    try:
        _, sha11 = sb.slots["1.1.0"]
        proto.issue_trial(
            sb.maint_root,
            sb.state_root,
            sb.releases_root,
            transaction_id="tx-c02-4step",
            candidate_version="1.1.0",
            candidate_expected_sha256=sha11,
            manifest_sha256=_h("c02-4s-man"),
            authorization_sha256=_h("c02-4s-auth"),
        )
        sb.service.start_via_launcher()
        step_observations: dict[str, dict[str, Any]] = {}

        # Interrupt after Step 1, Step 2, Step 3
        for step in (1, 2, 3):
            try:
                proto.recover_trial(
                    sb.state_root,
                    sb.releases_root,
                    sb.service,
                    force=True,
                    interrupt_after_step=step,
                )
                raise AssertionError(f"expected interrupt after step {step}")
            except proto.OptionCError as err:
                assert err.code == f"injected_interrupt_after_step_{step}"
            snap = proto.readonly_inspect_state(sb.state_root)
            assert snap["trial"] is not None and snap["trial"]["remaining_attempts"] == 0
            # Business writes MUST STILL be rejected while trial remains on disk!
            write_resp = proto.ipc_call(
                sb.socket_path,
                {"operation": "submit_manager_upgrade", "authorization_id": f"AUTH-STEP-{step}"},
            )
            assert write_resp["accepted"] is False and write_resp["code"] == "updater_trial_readonly_active"
            step_observations[f"after_step_{step}"] = {
                "trial_present": True,
                "remaining_attempts": snap["trial"]["remaining_attempts"],
                "business_write_code": write_resp["code"],
            }

        # Interrupt during Step 4 write (os.replace fails) -> trial STILL present, writes STILL blocked
        try:
            proto.recover_trial(
                sb.state_root,
                sb.releases_root,
                sb.service,
                force=True,
                step4_fail_stage="replace",
            )
            raise AssertionError("expected step4 write failure")
        except proto.OptionCError as err:
            assert err.code == "updater_persist_failed_replace"
        assert proto.readonly_inspect_state(sb.state_root)["trial"] is not None
        w_s4 = proto.ipc_call(
            sb.socket_path, {"operation": "submit_manager_upgrade", "authorization_id": "AUTH-STEP-4"}
        )
        assert w_s4["accepted"] is False and w_s4["code"] == "updater_trial_readonly_active"
        step_observations["after_step_4_fail"] = {
            "trial_present": True,
            "business_write_code": w_s4["code"],
        }

        # Final resume: accepted 1.0.0 is ALREADY healthy -> MUST NOT redundantly restart it!
        restarts_before = sb.service.restart_count
        fin = proto.recover_trial(sb.state_root, sb.releases_root, sb.service, force=True)
        assert fin["outcome"] == "recovered"
        assert fin["restarted_accepted"] is False
        assert sb.service.restart_count == restarts_before
        assert proto.readonly_inspect_state(sb.state_root)["trial"] is None
        # Now business write succeeds on restored 1.0.0!
        w_ok = proto.ipc_call(
            sb.socket_path, {"operation": "submit_manager_upgrade", "authorization_id": "AUTH-RECOVERED"}
        )
        assert w_ok["accepted"] is True and w_ok["code"] == "registered"

        results.append(
            {
                "case": "C-02.4_four_step_recovery_interrupt_resume",
                "status": "PASS",
                "step_observations": step_observations,
                "redundant_restart_on_healthy_accepted": fin["restarted_accepted"],
                "post_recovery_write_accepted": w_ok["accepted"],
            }
        )
    finally:
        sb.cleanup()

    # C-02.5: Maintenance lock non-blocking for recovery + wedged state_dir_lock timeout & SIGKILL release
    sb = _make_sandbox()
    maint_holder: subprocess.Popen[str] | None = None
    dir_holder: subprocess.Popen[str] | None = None
    try:
        _, sha11 = sb.slots["1.1.0"]
        proto.issue_trial(
            sb.maint_root,
            sb.state_root,
            sb.releases_root,
            transaction_id="tx-c02-lock-indep",
            candidate_version="1.1.0",
            candidate_expected_sha256=sha11,
            manifest_sha256=_h("c02-li-man"),
            authorization_sha256=_h("c02-li-auth"),
            ttl_seconds=120,
        )
        sb.service.start_via_launcher()

        # Wedge .maintenance.lock in a separate real Linux child process
        maint_ready = sb.root / "maint-locked"
        maint_holder = _spawn_worker(
            [
                "--worker",
                "wedged-maint-holder",
                "--maint-root",
                str(sb.maint_root),
                "--ready-file",
                str(maint_ready),
            ]
        )
        _wait_barrier(maint_ready)
        # Confirm .maintenance.lock is genuinely busy
        try:
            with proto.maintenance_lock(sb.maint_root, timeout_s=0.05):
                raise AssertionError("maintenance lock should be busy")
        except proto.LockBusyError as err:
            assert err.code == "maintenance_lock_busy"

        # Recovery MUST succeed rapidly WITHOUT waiting for .maintenance.lock!
        t0 = time.monotonic()
        rec_under_maint = proto.recover_trial(sb.state_root, sb.releases_root, sb.service, force=True)
        elapsed_under_maint = round(time.monotonic() - t0, 3)
        assert rec_under_maint["outcome"] == "recovered"
        assert proto.readonly_inspect_state(sb.state_root)["trial"] is None

        # Clean up maint_holder and now test wedged state_dir_lock + external SIGKILL release
        os.kill(maint_holder.pid, signal.SIGKILL)
        maint_holder.wait(timeout=3.0)
        maint_holder = None

        _, sha12 = sb.slots["1.2.0"]
        proto.issue_trial(
            sb.maint_root,
            sb.state_root,
            sb.releases_root,
            transaction_id="tx-c02-dir-wedge",
            candidate_version="1.2.0",
            candidate_expected_sha256=sha12,
            manifest_sha256=_h("c02-dw-man"),
            authorization_sha256=_h("c02-dw-auth"),
            ttl_seconds=120,
        )
        sb.service.start_via_launcher()
        dir_ready = sb.root / "dir-locked"
        dir_holder = _spawn_worker(
            [
                "--worker",
                "wedged-dir-holder",
                "--state-root",
                str(sb.state_root),
                "--ready-file",
                str(dir_ready),
            ]
        )
        _wait_barrier(dir_ready)
        # Bounded lock timeout prevents infinite hang
        try:
            proto.recover_trial(
                sb.state_root, sb.releases_root, sb.service, force=True, lock_timeout_s=0.25
            )
            raise AssertionError("expected state_dir_lock_busy")
        except proto.LockBusyError as err:
            dir_busy_code = err.code
            assert err.code == "state_dir_lock_busy"

        # External timeout supervisor SIGKILLs wedged holder -> kernel immediately releases flock
        os.kill(dir_holder.pid, signal.SIGKILL)
        dir_holder.wait(timeout=3.0)
        dir_holder = None

        rec_after_kill = proto.recover_trial(sb.state_root, sb.releases_root, sb.service, force=True)
        assert rec_after_kill["outcome"] == "recovered"
        assert proto.readonly_inspect_state(sb.state_root)["trial"] is None

        results.append(
            {
                "case": "C-02.5_maint_lock_nonblocking_and_wedged_lock_kill",
                "status": "PASS",
                "recovery_seconds_while_maint_locked": elapsed_under_maint,
                "wedged_dir_lock_error": dir_busy_code,
                "recovered_after_external_sigkill": True,
            }
        )
    finally:
        for p in (maint_holder, dir_holder):
            if p is not None and p.poll() is None:
                os.kill(p.pid, signal.SIGKILL)
                p.wait(timeout=3.0)
        sb.cleanup()

    # C-02.6: Consecutive accepted startup failures -> no auto-downgrade, watermark intact, recovery materials intact
    sb = _make_sandbox()
    try:
        _, sha11 = sb.slots["1.1.0"]
        rec_mat = sb.recovery_dir / "predecessor-recovery.json"
        rec_mat.write_text(json.dumps({"predecessor": "1.0.0", "intact": True}) + "\n", encoding="utf-8")

        proto.issue_trial(
            sb.maint_root,
            sb.state_root,
            sb.releases_root,
            transaction_id="tx-c02-promote-then-crash",
            candidate_version="1.1.0",
            candidate_expected_sha256=sha11,
            manifest_sha256=_h("c02-6-man"),
            authorization_sha256=_h("c02-6-auth"),
        )
        launched = sb.service.start_via_launcher()
        proto.commit_trial(
            sb.state_root,
            sb.releases_root,
            transaction_id="tx-c02-promote-then-crash",
            verified_identity=launched["identity"],
            socket_path=sb.socket_path,
        )
        sb.service.stop_current()

        before_state_bytes = (sb.state_root / proto.STATE_FILE).read_bytes()
        before_pred_sha = proto.sha256_file(sb.slots["1.0.0"][0])
        before_mat_sha = proto.sha256_file(rec_mat)

        fail_count = 0
        for _ in range(3):
            try:
                sb.service.start_via_launcher(extra_env={"SIMULATE_ACCEPTED_CRASH": "1"})
                raise AssertionError("expected simulated accepted crash")
            except proto.OptionCError as err:
                assert err.code == "updater_service_exited_early"
                fail_count += 1

        after_state_bytes = (sb.state_root / proto.STATE_FILE).read_bytes()
        after_snap = proto.readonly_inspect_state(sb.state_root)
        assert after_state_bytes == before_state_bytes
        assert after_snap["accepted"]["version"] == "1.1.0"
        assert after_snap["highest_accepted_version"] == "1.1.0"
        assert after_snap["trial"] is None
        assert proto.sha256_file(sb.slots["1.0.0"][0]) == before_pred_sha
        assert proto.sha256_file(rec_mat) == before_mat_sha

        results.append(
            {
                "case": "C-02.6_accepted_consecutive_crash_no_autodowngrade",
                "status": "PASS",
                "consecutive_crash_attempts": fail_count,
                "state_bytes_unchanged": True,
                "accepted_remains": after_snap["accepted"]["version"],
                "watermark_remains": after_snap["highest_accepted_version"],
                "recovery_materials_intact": True,
            }
        )
    finally:
        sb.cleanup()

    # C-02.7: Consumed-not-started gap & late-restart safety
    sb = _make_sandbox()
    try:
        _, sha11 = sb.slots["1.1.0"]
        _, sha12 = sb.slots["1.2.0"]
        # (a) Consumed-but-not-yet-started gap: remaining=0, no service process alive yet.
        # If accepted cannot start healthy yet, recovery MUST NOT clear trial prematurely!
        proto.issue_trial(
            sb.maint_root,
            sb.state_root,
            sb.releases_root,
            transaction_id="tx-c02-gap",
            candidate_version="1.1.0",
            candidate_expected_sha256=sha11,
            manifest_sha256=_h("c02-gap-man"),
            authorization_sha256=_h("c02-gap-auth"),
        )
        gap_res = sb.service.start_via_launcher(crash_after_consume=True)
        assert gap_res["consumed_ticket"] is True and gap_res["spawned"] is False
        # Temporarily force accepted startup failure during Step 2 -> recovery fails, trial MUST stay!
        orig_start = sb.service.start_via_launcher

        def _failing_start(**kwargs: Any) -> dict[str, Any]:
            return orig_start(extra_env={"SIMULATE_ACCEPTED_CRASH": "1"}, **kwargs)

        sb.service.start_via_launcher = _failing_start  # type: ignore[method-assign]
        try:
            proto.recover_trial(sb.state_root, sb.releases_root, sb.service, force=True)
            raise AssertionError("recovery must fail when accepted cannot start")
        except proto.OptionCError as err:
            gap_fail_code = err.code
            assert err.code == "updater_service_exited_early"
        finally:
            sb.service.start_via_launcher = orig_start  # type: ignore[method-assign]
        # Trial MUST still be present on disk (not prematurely cleared!)
        assert proto.readonly_inspect_state(sb.state_root)["trial"] is not None
        # Once accepted starts healthy, recovery completes and clears trial
        rec_gap = proto.recover_trial(sb.state_root, sb.releases_root, sb.service, force=True)
        assert rec_gap["outcome"] == "recovered"
        assert proto.readonly_inspect_state(sb.state_root)["trial"] is None

        # (b) Late restart safety:
        # 1) After tx1 rollback, a late restart only launches accepted 1.0.0 (never resurrects 1.1.0)
        late_after_rb = sb.service.start_via_launcher()
        assert late_after_rb["selected_role"] == "accepted" and late_after_rb["slot"]["version"] == "1.0.0"

        # 2) While tx2 (1.2.0) is PENDING_TRIAL (remaining=1), an early/stray restart consumes the
        #    single attempt; the subsequent restart from tx2's activator sees remaining=0 and falls
        #    back to accepted -> total 1.2.0 candidate starts strictly == 1 (never 2)!
        proto.issue_trial(
            sb.maint_root,
            sb.state_root,
            sb.releases_root,
            transaction_id="tx-c02-late-tx2",
            candidate_version="1.2.0",
            candidate_expected_sha256=sha12,
            manifest_sha256=_h("c02-late-man"),
            authorization_sha256=_h("c02-late-auth"),
        )
        r_stray = sb.service.start_via_launcher()
        assert r_stray["selected_role"] == "candidate" and r_stray["slot"]["version"] == "1.2.0"
        r_second = sb.service.start_via_launcher()
        assert r_second["selected_role"] == "accepted" and r_second["slot"]["version"] == "1.0.0"
        logs_120 = [e for e in _read_launch_log(sb.launch_log) if e["version"] == "1.2.0"]
        logs_110 = [e for e in _read_launch_log(sb.launch_log) if e["version"] == "1.1.0"]
        assert len(logs_120) == 1
        assert len(logs_110) == 0

        results.append(
            {
                "case": "C-02.7_consumed_gap_and_late_restart_safety",
                "status": "PASS",
                "gap_unhealthy_recovery_error": gap_fail_code,
                "trial_retained_until_accepted_healthy": True,
                "late_restart_tx1_resurrections": len(logs_110),
                "stray_plus_activator_restart_tx2_starts": len(logs_120),
            }
        )
    finally:
        sb.cleanup()

    # C-02.8 (R-01 regression): Stale recovery paused before Step 2 / before target stop across tx2
    # Pause Point A: paused right after Step 1 releases state_dir_lock
    sb = _make_sandbox(("1.0.0", "1.1.0", "1.2.0"))
    try:
        _, sha11 = sb.slots["1.1.0"]
        _, sha12 = sb.slots["1.2.0"]
        proto.issue_trial(
            sb.maint_root,
            sb.state_root,
            sb.releases_root,
            transaction_id="tx-c02-8a-tx1",
            candidate_version="1.1.0",
            candidate_expected_sha256=sha11,
            manifest_sha256=_h("c02-8a-m1"),
            authorization_sha256=_h("c02-8a-a1"),
        )
        sb.service.start_via_launcher()
        ctx_a: dict[str, Any] = {}

        def _during_pause_a() -> None:
            # Recovery B finishes tx1 rollback & clears trial
            rec_b = proto.recover_trial(sb.state_root, sb.releases_root, sb.service, force=True)
            assert rec_b["outcome"] == "recovered"
            # New tx2 issues & launches candidate 1.2.0
            proto.issue_trial(
                sb.maint_root,
                sb.state_root,
                sb.releases_root,
                transaction_id="tx-c02-8a-tx2",
                candidate_version="1.2.0",
                candidate_expected_sha256=sha12,
                manifest_sha256=_h("c02-8a-m2"),
                authorization_sha256=_h("c02-8a-a2"),
            )
            l2 = sb.service.start_via_launcher()
            assert l2["selected_role"] == "candidate" and l2["slot"]["version"] == "1.2.0"
            ctx_a["tx2_ident"] = l2["identity"]

        res_a = proto.recover_trial(
            sb.state_root,
            sb.releases_root,
            sb.service,
            force=True,
            expected_tx_id="tx-c02-8a-tx1",
            before_step2_hook=_during_pause_a,
        )
        assert res_a["outcome"] == "stale_tx_ignored"
        tx2_id_a: proto.ProcessIdentity = ctx_a["tx2_ident"]
        assert proto.process_is_alive(tx2_id_a.pid, expected_start_time_ticks=tx2_id_a.start_time_ticks)
        h_a = proto.ipc_call(sb.socket_path, {"operation": "health"})
        assert h_a["accepted"] is True and h_a["version"] == "1.2.0" and h_a["pid"] == tx2_id_a.pid
        # tx2 commits cleanly!
        proto.commit_trial(
            sb.state_root,
            sb.releases_root,
            transaction_id="tx-c02-8a-tx2",
            verified_identity=tx2_id_a,
            socket_path=sb.socket_path,
        )
        assert proto.readonly_inspect_state(sb.state_root)["accepted"]["version"] == "1.2.0"
    finally:
        sb.cleanup()

    # Pause Point B: switch happens AFTER Step 2 state check, right BEFORE signaling target
    sb = _make_sandbox(("1.0.0", "1.1.0", "1.2.0"))
    try:
        _, sha11 = sb.slots["1.1.0"]
        _, sha12 = sb.slots["1.2.0"]
        proto.issue_trial(
            sb.maint_root,
            sb.state_root,
            sb.releases_root,
            transaction_id="tx-c02-8b-tx1",
            candidate_version="1.1.0",
            candidate_expected_sha256=sha11,
            manifest_sha256=_h("c02-8b-m1"),
            authorization_sha256=_h("c02-8b-a1"),
        )
        sb.service.start_via_launcher()
        ctx_b: dict[str, Any] = {}

        def _during_pause_b() -> None:
            rec_b = proto.recover_trial(sb.state_root, sb.releases_root, sb.service, force=True)
            assert rec_b["outcome"] == "recovered"
            proto.issue_trial(
                sb.maint_root,
                sb.state_root,
                sb.releases_root,
                transaction_id="tx-c02-8b-tx2",
                candidate_version="1.2.0",
                candidate_expected_sha256=sha12,
                manifest_sha256=_h("c02-8b-m2"),
                authorization_sha256=_h("c02-8b-a2"),
            )
            l2 = sb.service.start_via_launcher()
            ctx_b["tx2_ident"] = l2["identity"]

        res_b = proto.recover_trial(
            sb.state_root,
            sb.releases_root,
            sb.service,
            force=True,
            expected_tx_id="tx-c02-8b-tx1",
            before_stop_target_hook=_during_pause_b,
        )
        assert res_b["outcome"] == "stale_tx_target_mismatch"
        tx2_id_b: proto.ProcessIdentity = ctx_b["tx2_ident"]
        assert proto.process_is_alive(tx2_id_b.pid, expected_start_time_ticks=tx2_id_b.start_time_ticks)
        h_b = proto.ipc_call(sb.socket_path, {"operation": "health"})
        assert h_b["accepted"] is True and h_b["version"] == "1.2.0" and h_b["pid"] == tx2_id_b.pid

        results.append(
            {
                "case": "C-02.8_stale_recovery_paused_across_tx2_protects_new_candidate",
                "status": "PASS",
                "pause_before_step2_outcome": res_a["outcome"],
                "pause_before_stop_target_outcome": res_b["outcome"],
                "tx2_candidate_killed_count": 0,
                "tx2_committed_cleanly": True,
            }
        )
    finally:
        sb.cleanup()

    # C-02.9: Multi-recovery interleaving & late restarts -> no interference, no double consume, no dual win
    sb = _make_sandbox(("1.0.0", "1.1.0", "1.2.0"))
    try:
        _, sha11 = sb.slots["1.1.0"]
        _, sha12 = sb.slots["1.2.0"]
        proto.issue_trial(
            sb.maint_root,
            sb.state_root,
            sb.releases_root,
            transaction_id="tx-c02-9-tx1",
            candidate_version="1.1.0",
            candidate_expected_sha256=sha11,
            manifest_sha256=_h("c02-9-m1"),
            authorization_sha256=_h("c02-9-a1"),
        )
        sb.service.start_via_launcher()

        # Two concurrent recover-step1-worker child processes race on tx1
        barrier = sb.root / "c02-9-barrier"
        w1 = _spawn_worker(
            [
                "--worker",
                "recover-step1-worker",
                "--barrier",
                str(barrier),
                "--state-root",
                str(sb.state_root),
                "--tx-id",
                "tx-c02-9-tx1",
            ]
        )
        w2 = _spawn_worker(
            [
                "--worker",
                "recover-step1-worker",
                "--barrier",
                str(barrier),
                "--state-root",
                str(sb.state_root),
                "--tx-id",
                "tx-c02-9-tx1",
            ]
        )
        time.sleep(0.08)
        barrier.write_text("go\n", encoding="utf-8")
        out1, err1 = w1.communicate(timeout=10)
        out2, err2 = w2.communicate(timeout=10)
        assert w1.returncode == 0 and w2.returncode == 0, (err1, err2)
        assert json.loads(out1)["ok"] is True and json.loads(out2)["ok"] is True

        # Complete tx1 recovery cleanly
        rec1 = proto.recover_trial(sb.state_root, sb.releases_root, sb.service, force=True, expected_tx_id="tx-c02-9-tx1")
        assert rec1["outcome"] == "recovered"

        # Issue & start tx2 (1.2.0)
        proto.issue_trial(
            sb.maint_root,
            sb.state_root,
            sb.releases_root,
            transaction_id="tx-c02-9-tx2",
            candidate_version="1.2.0",
            candidate_expected_sha256=sha12,
            manifest_sha256=_h("c02-9-m2"),
            authorization_sha256=_h("c02-9-a2"),
        )
        l2 = sb.service.start_via_launcher()
        tx2_id: proto.ProcessIdentity = l2["identity"]

        # Late recovery for old tx1 arrives while tx2 is active -> ignored, tx2 untouched
        late_rec = proto.recover_trial(
            sb.state_root, sb.releases_root, sb.service, force=True, expected_tx_id="tx-c02-9-tx1"
        )
        assert late_rec["outcome"] == "stale_tx_ignored"
        assert proto.process_is_alive(tx2_id.pid, expected_start_time_ticks=tx2_id.start_time_ticks)

        # Late consume_for_ipc_launch while tx2 already consumed (remaining=0) -> never re-consumes 1.2.0
        extra_dec = proto.consume_for_ipc_launch(sb.state_root, sb.releases_root)
        assert extra_dec["selected_role"] == "accepted" and extra_dec["consumed_ticket"] is False

        # Commit tx2 succeeds cleanly
        proto.commit_trial(
            sb.state_root,
            sb.releases_root,
            transaction_id="tx-c02-9-tx2",
            verified_identity=tx2_id,
            socket_path=sb.socket_path,
        )
        logs_120 = [e for e in _read_launch_log(sb.launch_log) if e["version"] == "1.2.0"]
        assert len(logs_120) == 1
        assert proto.readonly_inspect_state(sb.state_root)["accepted"]["version"] == "1.2.0"

        results.append(
            {
                "case": "C-02.9_interleaved_recoveries_and_late_restarts_no_interference",
                "status": "PASS",
                "late_tx1_recovery_outcome": late_rec["outcome"],
                "tx2_candidate_starts": len(logs_120),
                "double_consume_count": 0,
                "tx2_final_accepted": "1.2.0",
            }
        )
    finally:
        sb.cleanup()

    # C-02.10 (R-04 full cutpoint coverage): promote / revoke / clear across write, file_fsync, replace, dir_fsync
    cutpoint_results: dict[str, dict[str, str]] = {"revoke": {}, "promote": {}, "clear": {}}

    # (a) Revoke (Step 1) cutpoints
    sb = _make_sandbox(("1.0.0", "1.1.0"))
    try:
        _, sha11 = sb.slots["1.1.0"]
        proto.issue_trial(
            sb.maint_root,
            sb.state_root,
            sb.releases_root,
            transaction_id="tx-c02-10-rev",
            candidate_version="1.1.0",
            candidate_expected_sha256=sha11,
            manifest_sha256=_h("c02-10-rm"),
            authorization_sha256=_h("c02-10-ra"),
            ttl_seconds=120,
        )
        launched = sb.service.start_via_launcher()
        for stage in ("write", "file_fsync", "replace", "dir_fsync"):
            try:
                proto.recover_trial(
                    sb.state_root,
                    sb.releases_root,
                    sb.service,
                    force=True,
                    step1_fail_stage=stage,
                )
                raise AssertionError(f"expected step1 failure at {stage}")
            except proto.OptionCError as err:
                cutpoint_results["revoke"][stage] = err.code
                assert err.code == f"updater_persist_failed_{stage}"
            # Trial MUST remain on disk blocking writes
            assert proto.readonly_inspect_state(sb.state_root)["trial"] is not None
            w = proto.ipc_call(
                sb.socket_path, {"operation": "submit_manager_upgrade", "authorization_id": f"AUTH-REV-{stage}"}
            )
            assert w["accepted"] is False and w["code"] == "updater_trial_readonly_active"
        # After dir_fsync failure on Step 1, deadline was tightened on disk -> old activator CANNOT commit!
        try:
            proto.commit_trial(
                sb.state_root,
                sb.releases_root,
                transaction_id="tx-c02-10-rev",
                verified_identity=launched["identity"],
                socket_path=sb.socket_path,
            )
            raise AssertionError("commit must fail after Step 1 replace+dir_fsync failure")
        except proto.OptionCError as err:
            assert err.code == "updater_commit_expired_or_revoked"
        rec_fin = proto.recover_trial(sb.state_root, sb.releases_root, sb.service, force=True)
        assert rec_fin["outcome"] == "recovered"
    finally:
        sb.cleanup()

    # (b) Promote (commit_trial) cutpoints
    sb = _make_sandbox(("1.0.0", "1.1.0"))
    try:
        _, sha11 = sb.slots["1.1.0"]
        proto.issue_trial(
            sb.maint_root,
            sb.state_root,
            sb.releases_root,
            transaction_id="tx-c02-10-prom",
            candidate_version="1.1.0",
            candidate_expected_sha256=sha11,
            manifest_sha256=_h("c02-10-pm"),
            authorization_sha256=_h("c02-10-pa"),
            ttl_seconds=120,
        )
        launched = sb.service.start_via_launcher()
        for stage in ("write", "file_fsync", "replace"):
            try:
                proto.commit_trial(
                    sb.state_root,
                    sb.releases_root,
                    transaction_id="tx-c02-10-prom",
                    verified_identity=launched["identity"],
                    socket_path=sb.socket_path,
                    fail_stage=stage,
                )
                raise AssertionError(f"expected promote failure at {stage}")
            except proto.OptionCError as err:
                cutpoint_results["promote"][stage] = err.code
                assert err.code == f"updater_persist_failed_{stage}"
            assert proto.readonly_inspect_state(sb.state_root)["accepted"]["version"] == "1.0.0"
            assert proto.readonly_inspect_state(sb.state_root)["trial"] is not None
            w = proto.ipc_call(
                sb.socket_path, {"operation": "submit_manager_upgrade", "authorization_id": f"AUTH-PROM-{stage}"}
            )
            assert w["accepted"] is False and w["code"] == "updater_trial_readonly_active"

        # Promote dir_fsync failure: error raised, dirty write blocked while dir sync fails, monotonic once synced!
        try:
            proto.commit_trial(
                sb.state_root,
                sb.releases_root,
                transaction_id="tx-c02-10-prom",
                verified_identity=launched["identity"],
                socket_path=sb.socket_path,
                fail_stage="dir_fsync",
            )
            raise AssertionError("expected promote dir_fsync failure")
        except proto.OptionCError as err:
            cutpoint_results["promote"]["dir_fsync"] = err.code
            assert err.code == "updater_persist_failed_dir_fsync"
        # While dir sync still fails -> 0 dirty writes!
        w_unsynced = proto.ipc_call(
            sb.socket_path,
            {
                "operation": "submit_manager_upgrade",
                "authorization_id": "AUTH-PROM-UNSYNCED",
                "inject_dir_sync_fail": True,
            },
        )
        assert w_unsynced["accepted"] is False and w_unsynced["code"] == "updater_state_dir_sync_failed"
        # Once dir sync succeeds -> visible accepted=1.1.0 is durably synced and write succeeds monotonically!
        w_synced = proto.ipc_call(
            sb.socket_path,
            {"operation": "submit_manager_upgrade", "authorization_id": "AUTH-PROM-SYNCED"},
        )
        assert w_synced["accepted"] is True and w_synced["code"] == "registered"
        assert proto.readonly_inspect_state(sb.state_root)["accepted"]["version"] == "1.1.0"
    finally:
        sb.cleanup()

    # (c) Clear (Step 4) cutpoints
    sb = _make_sandbox(("1.0.0", "1.1.0"))
    try:
        _, sha11 = sb.slots["1.1.0"]
        proto.issue_trial(
            sb.maint_root,
            sb.state_root,
            sb.releases_root,
            transaction_id="tx-c02-10-clr",
            candidate_version="1.1.0",
            candidate_expected_sha256=sha11,
            manifest_sha256=_h("c02-10-cm"),
            authorization_sha256=_h("c02-10-ca"),
            ttl_seconds=120,
        )
        sb.service.start_via_launcher()
        for stage in ("write", "file_fsync", "replace"):
            try:
                proto.recover_trial(
                    sb.state_root,
                    sb.releases_root,
                    sb.service,
                    force=True,
                    step4_fail_stage=stage,
                )
                raise AssertionError(f"expected step4 failure at {stage}")
            except proto.OptionCError as err:
                cutpoint_results["clear"][stage] = err.code
                assert err.code == f"updater_persist_failed_{stage}"
            assert proto.readonly_inspect_state(sb.state_root)["trial"] is not None
            w = proto.ipc_call(
                sb.socket_path, {"operation": "submit_manager_upgrade", "authorization_id": f"AUTH-CLR-{stage}"}
            )
            assert w["accepted"] is False and w["code"] == "updater_trial_readonly_active"

        # Step 4 dir_fsync failure: error raised, dirty write blocked while sync fails, recovery retry syncs cleanly!
        try:
            proto.recover_trial(
                sb.state_root,
                sb.releases_root,
                sb.service,
                force=True,
                step4_fail_stage="dir_fsync",
            )
            raise AssertionError("expected step4 dir_fsync failure")
        except proto.OptionCError as err:
            cutpoint_results["clear"]["dir_fsync"] = err.code
            assert err.code == "updater_persist_failed_dir_fsync"
        w_clr_unsynced = proto.ipc_call(
            sb.socket_path,
            {
                "operation": "submit_manager_upgrade",
                "authorization_id": "AUTH-CLR-UNSYNCED",
                "inject_dir_sync_fail": True,
            },
        )
        assert w_clr_unsynced["accepted"] is False and w_clr_unsynced["code"] == "updater_state_dir_sync_failed"
        rec_retry = proto.recover_trial(sb.state_root, sb.releases_root, sb.service, force=True)
        assert rec_retry["outcome"] == "already_normal"
        w_clr_ok = proto.ipc_call(
            sb.socket_path, {"operation": "submit_manager_upgrade", "authorization_id": "AUTH-CLR-SYNCED"}
        )
        assert w_clr_ok["accepted"] is True and w_clr_ok["code"] == "registered"
    finally:
        sb.cleanup()

    results.append(
        {
            "case": "C-02.10_all_persistence_cutpoints_promote_revoke_clear",
            "status": "PASS",
            "cutpoints_verified": 12,
            "dirty_writes_allowed": 0,
            "cutpoint_errors": cutpoint_results,
        }
    )

    # C-02.11 (R-01A fix): Stale recovery pauses after old tx1 process exits and BEFORE socket unlink,
    # while tx2 launches 1.2.0 on ha-ota.sock -> ownership check prevents unlinking tx2's live socket!
    sb = _make_sandbox(("1.0.0", "1.1.0", "1.2.0"))
    try:
        _, sha11 = sb.slots["1.1.0"]
        _, sha12 = sb.slots["1.2.0"]
        proto.issue_trial(
            sb.maint_root,
            sb.state_root,
            sb.releases_root,
            transaction_id="tx-c02-11-tx1",
            candidate_version="1.1.0",
            candidate_expected_sha256=sha11,
            manifest_sha256=_h("c02-11-m1"),
            authorization_sha256=_h("c02-11-a1"),
        )
        sb.service.start_via_launcher()
        orig_clear = sb.service._clear_official_meta
        ctx_11: dict[str, Any] = {}

        def _pause_before_socket_unlink(*, only_if_pid: int | None = None) -> None:
            orig_clear(only_if_pid=only_if_pid)
            if not ctx_11.get("injected"):
                ctx_11["injected"] = True
                sb.service._clear_official_meta = orig_clear  # type: ignore[method-assign]
                rec_b = proto.recover_trial(sb.state_root, sb.releases_root, sb.service, force=True)
                assert rec_b["outcome"] == "recovered"
                proto.issue_trial(
                    sb.maint_root,
                    sb.state_root,
                    sb.releases_root,
                    transaction_id="tx-c02-11-tx2",
                    candidate_version="1.2.0",
                    candidate_expected_sha256=sha12,
                    manifest_sha256=_h("c02-11-m2"),
                    authorization_sha256=_h("c02-11-a2"),
                )
                l2 = sb.service.start_via_launcher()
                ctx_11["tx2_ident"] = l2["identity"]
                st_before = os.lstat(sb.socket_path)
                ctx_11["tx2_sock_stat_before"] = (st_before.st_dev, st_before.st_ino)

        sb.service._clear_official_meta = _pause_before_socket_unlink  # type: ignore[method-assign]
        stop_res = sb.service.stop_verified_target(
            expected_tx_id="tx-c02-11-tx1",
            expected_candidate_slot={"version": "1.1.0", "slot": "1.1.0", "pyz_sha256": sha11},
        )
        assert stop_res == "stopped"

        tx2_id_11: proto.ProcessIdentity = ctx_11["tx2_ident"]
        assert sb.socket_path.exists()
        st_after = os.lstat(sb.socket_path)
        assert (st_after.st_dev, st_after.st_ino) == ctx_11["tx2_sock_stat_before"]
        assert proto.process_is_alive(tx2_id_11.pid, expected_start_time_ticks=tx2_id_11.start_time_ticks)
        h_11 = proto.ipc_call(sb.socket_path, {"operation": "health"})
        assert h_11["accepted"] is True and h_11["version"] == "1.2.0" and h_11["pid"] == tx2_id_11.pid
        # Promote tx2 and verify business write still works over official socket!
        proto.commit_trial(
            sb.state_root,
            sb.releases_root,
            transaction_id="tx-c02-11-tx2",
            verified_identity=tx2_id_11,
            socket_path=sb.socket_path,
        )
        w_11 = proto.ipc_call(
            sb.socket_path, {"operation": "submit_manager_upgrade", "authorization_id": "AUTH-C02-11-OK"}
        )
        assert w_11["accepted"] is True and w_11["pid"] == tx2_id_11.pid

        results.append(
            {
                "case": "C-02.11_socket_cleanup_ownership_protects_tx2_listener",
                "status": "PASS",
                "tx2_still_alive": True,
                "tx2_socket_inode_unchanged": True,
                "tx2_ipc_health_ok": True,
                "tx2_post_commit_business_write_ok": True,
            }
        )
    finally:
        sb.cleanup()

    # C-02.12 (R-01B handoff): Late launch takeover counterexample in Python prototype -> honestly NOT_PROVEN!
    # Do NOT build a fake systemd job scheduler in Python; reproduce & record the boundary and hand off to real systemd SYS-04.
    sb = _make_sandbox(("1.0.0", "1.1.0", "1.2.0"))
    late_handle: proto.RealProcessServiceHandle | None = None
    tx2_proc_12: subprocess.Popen[bytes] | None = None
    try:
        _, sha11 = sb.slots["1.1.0"]
        _, sha12 = sb.slots["1.2.0"]
        proto.issue_trial(
            sb.maint_root,
            sb.state_root,
            sb.releases_root,
            transaction_id="tx-c02-12-tx1",
            candidate_version="1.1.0",
            candidate_expected_sha256=sha11,
            manifest_sha256=_h("c02-12-m1"),
            authorization_sha256=_h("c02-12-a1"),
        )
        sb.service.start_via_launcher()
        try:
            proto.recover_trial(sb.state_root, sb.releases_root, sb.service, force=True, interrupt_after_step=1)
        except proto.OptionCError:
            pass
        sb.service.stop_verified_target(
            expected_tx_id="tx-c02-12-tx1",
            expected_candidate_slot={"version": "1.1.0", "slot": "1.1.0", "pyz_sha256": sha11},
        )
        # Stale recovery A forms final launch decision (accepted 1.0.0) before pausing across tx2!
        stale_decision = proto.consume_for_ipc_launch(
            sb.state_root, sb.releases_root, require_revoked_trial_tx_id="tx-c02-12-tx1"
        )
        proto.recover_trial(sb.state_root, sb.releases_root, sb.service, force=True)
        proto.issue_trial(
            sb.maint_root,
            sb.state_root,
            sb.releases_root,
            transaction_id="tx-c02-12-tx2",
            candidate_version="1.2.0",
            candidate_expected_sha256=sha12,
            manifest_sha256=_h("c02-12-m2"),
            authorization_sha256=_h("c02-12-a2"),
        )
        l2 = sb.service.start_via_launcher()
        tx2_pid_12 = l2["pid"]
        tx2_proc_12 = sb.service.proc
        late_handle = proto.RealProcessServiceHandle(
            maint_root=sb.maint_root,
            state_root=sb.state_root,
            releases_root=sb.releases_root,
            socket_path=sb.socket_path,
            launch_log=sb.launch_log,
            backup_dir=sb.backup_dir,
        )
        late_spawn = late_handle._spawn_from_decision(stale_decision)
        health_after_12 = proto.ipc_call(sb.socket_path, {"operation": "health"})

        results.append(
            {
                "case": "C-02.12_late_launch_takeover_counterexample_handoff",
                "status": "NOT_PROVEN",
                "counterexample_observed_in_python_prototype": (
                    health_after_12.get("version") == "1.0.0" and health_after_12.get("pid") != tx2_pid_12
                ),
                "tx2_pid": tx2_pid_12,
                "late_spawn_pid": late_spawn["pid"],
                "listener_version_after_late_spawn": health_after_12.get("version"),
                "handoff_target": "Real systemd Socket Activation & unit job serialization (SYS-04)",
            }
        )
    finally:
        if late_handle is not None:
            late_handle.stop_current()
        if tx2_proc_12 is not None and tx2_proc_12.poll() is None:
            tx2_proc_12.terminate()
            try:
                tx2_proc_12.wait(timeout=2.0)
            except subprocess.TimeoutExpired:
                tx2_proc_12.kill()
                tx2_proc_12.wait(timeout=2.0)
        sb.cleanup()

    c02_status = "PASS" if all(c["status"] == "PASS" for c in results) else "NOT_PROVEN"
    return {"group": "C-02", "status": c02_status, "cases": results}


# ---------------------------------------------------------------------------
# C-03: Read-only whitelist, seamless promotion, and business upgrade mutex
# ---------------------------------------------------------------------------


def run_c03() -> dict[str, Any]:
    results: list[dict[str, Any]] = []

    # C-03.1 & C-03.2: Read-only whitelist + post-activator-death 0 mutations + seamless promotion + residual denial
    sb = _make_sandbox()
    residual_100: subprocess.Popen[bytes] | None = None
    rogue_120: subprocess.Popen[bytes] | None = None
    try:
        slot10_path, _ = sb.slots["1.0.0"]
        slot11_path, sha11 = sb.slots["1.1.0"]
        slot12_path, _ = sb.slots["1.2.0"]

        # Seed business state, tx ledger, auth ledger, and backup
        biz_data = sb.state_root / proto.BUSINESS_DATA_FILE
        biz_tx = sb.state_root / proto.BUSINESS_TX_FILE
        biz_auth = sb.state_root / proto.BUSINESS_AUTH_FILE
        backup_file = sb.backup_dir / "backup-1.dat"
        biz_data.write_text('{"greenhouse_nodes":4,"history_rows":128}\n', encoding="utf-8")
        biz_tx.write_text('{"status":"IDLE"}\n', encoding="utf-8")
        biz_auth.write_text('{"consumed":[]}\n', encoding="utf-8")
        backup_file.write_bytes(b"predecessor-ha-backup-payload-v1\n")
        for f in (biz_data, biz_tx, biz_auth, backup_file):
            os.chmod(f, 0o600)

        monitored_paths = [biz_data, biz_tx, biz_auth, sb.backup_dir]
        hashes_before = _snapshot_tree_hashes(monitored_paths)

        # Spawn real activator to issue ticket, then SIGKILL it so .maintenance.lock is FREE
        ready = sb.root / "c03-act-ready"
        act = _spawn_worker(
            [
                "--worker",
                "activator-issue-and-wait",
                "--maint-root",
                str(sb.maint_root),
                "--state-root",
                str(sb.state_root),
                "--releases-root",
                str(sb.releases_root),
                "--tx-id",
                "tx-c03-trial",
                "--cand-ver",
                "1.1.0",
                "--cand-sha",
                sha11,
                "--ttl",
                "120",
                "--ready-file",
                str(ready),
            ]
        )
        _wait_barrier(ready)
        os.kill(act.pid, signal.SIGKILL)
        act.wait(timeout=3.0)

        # Prove .maintenance.lock is FREE after activator death
        with proto.maintenance_lock(sb.maint_root, timeout_s=0.1):
            maint_lock_free = True

        # Start candidate 1.1.0 on real Unix socket
        launched = sb.service.start_via_launcher()
        assert launched["selected_role"] == "candidate"
        pre_commit_id: proto.ProcessIdentity = launched["identity"]

        # Read-only whitelist MUST succeed during trial
        ro_results: dict[str, bool] = {}
        for op in sorted(proto.READONLY_IPC_OPERATIONS):
            resp = proto.ipc_call(sb.socket_path, {"operation": op})
            assert resp["accepted"] is True and resp["version"] == "1.1.0", (op, resp)
            assert resp["logical_state"] == proto.STATE_TRIAL_AWAITING_DECISION
            ro_results[op] = True

        # ALL business writes & unknown operations MUST be rejected while trial is on disk (even with maint lock free!)
        denied_results: dict[str, str] = {}
        for op in (
            "submit_manager_upgrade",
            "submit_broker_upgrade",
            "submit_ha_upgrade",
            "delete_backup",
            "unknown_future_write_cmd",
        ):
            resp = proto.ipc_call(
                sb.socket_path,
                {"operation": op, "authorization_id": f"AUTH-DENIED-{op}", "name": "backup-1.dat"},
            )
            assert resp["accepted"] is False, (op, resp)
            denied_results[op] = str(resp["code"])

        # Direct host/CLI write bypassing IPC MUST also be rejected
        try:
            proto.register_business_upgrade(
                sb.maint_root,
                sb.state_root,
                sb.releases_root,
                self_slot_path=slot11_path,
                self_version="1.1.0",
                component="manager",
                target_version="2.0.0",
                business_auth_id="AUTH-DIRECT-CLI",
            )
            raise AssertionError("direct business write during trial should fail")
        except proto.OptionCError as err:
            denied_results["direct_cli_write"] = err.code
            assert err.code == "updater_trial_readonly_active"

        # Verify ZERO mutations across business data, tx ledger, auth ledger, and backups!
        hashes_during_trial = _snapshot_tree_hashes(monitored_paths)
        assert hashes_during_trial == hashes_before

        results.append(
            {
                "case": "C-03.1_readonly_whitelist_and_zero_mutation_after_activator_death",
                "status": "PASS",
                "maintenance_lock_free_after_death": maint_lock_free,
                "readonly_ops_allowed": ro_results,
                "write_and_unknown_ops_denied": denied_results,
                "business_files_mutated": 0,
            }
        )

        # C-03.2: Seamless zero-second-restart promotion & residual/non-accepted process denial
        proto.commit_trial(
            sb.state_root,
            sb.releases_root,
            transaction_id="tx-c03-trial",
            verified_identity=pre_commit_id,
            socket_path=sb.socket_path,
        )
        # Immediately after commit, rejected requests MUST NOT have been deferred/executed!
        assert _snapshot_tree_hashes(monitored_paths) == hashes_before

        # Send legitimate write to the EXACT SAME process (no second restart!)
        w1 = proto.ipc_call(
            sb.socket_path,
            {"operation": "submit_manager_upgrade", "authorization_id": "AUTH-POST-COMMIT-1"},
        )
        assert w1["accepted"] is True and w1["code"] == "registered"
        assert w1["pid"] == pre_commit_id.pid
        post_commit_id = proto.inspect_process_identity(
            pre_commit_id.pid,
            expected_slot_path=slot11_path,
            expected_slot_sha256=sha11,
            expected_socket_path=sb.socket_path,
        )
        assert post_commit_id.pid == pre_commit_id.pid
        assert post_commit_id.start_time_ticks == pre_commit_id.start_time_ticks

        # Duplicate submit must NOT double-register
        w1_dup = proto.ipc_call(
            sb.socket_path,
            {"operation": "submit_manager_upgrade", "authorization_id": "AUTH-POST-COMMIT-1"},
        )
        assert w1_dup["accepted"] is False

        # Clear business tx back to IDLE so we can test residual 1.0.0 and non-accepted 1.2.0 denial
        with proto.ordered_locks(sb.maint_root, sb.state_root) as dir_fd:
            proto.atomic_write_json(sb.state_root, dir_fd, proto.BUSINESS_TX_FILE, {"status": "IDLE"})

        # Spawn residual old accepted 1.0.0 process AND rogue non-accepted 1.2.0 process on separate sockets
        res_sock_100 = sb.run_root / "residual-100.sock"
        rogue_sock_120 = sb.run_root / "rogue-120.sock"
        env = {"PATH": os.environ.get("PATH", "/usr/bin:/bin"), "PYTHONDONTWRITEBYTECODE": "1"}
        residual_100 = subprocess.Popen(
            [
                sys.executable,
                str(slot10_path),
                "--maint-root",
                str(sb.maint_root),
                "--state-root",
                str(sb.state_root),
                "--releases-root",
                str(sb.releases_root),
                "--socket-path",
                str(res_sock_100),
                "--launch-log",
                str(sb.launch_log),
                "--backup-dir",
                str(sb.backup_dir),
                "--version",
                "1.0.0",
            ],
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            env=env,
        )
        rogue_120 = subprocess.Popen(
            [
                sys.executable,
                str(slot12_path),
                "--maint-root",
                str(sb.maint_root),
                "--state-root",
                str(sb.state_root),
                "--releases-root",
                str(sb.releases_root),
                "--socket-path",
                str(rogue_sock_120),
                "--launch-log",
                str(sb.launch_log),
                "--backup-dir",
                str(sb.backup_dir),
                "--version",
                "1.2.0",
            ],
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            env=env,
        )
        for sock_p in (res_sock_100, rogue_sock_120):
            _wait_barrier(sock_p, timeout_s=5.0)
            time.sleep(0.05)

        r_old_biz = proto.ipc_call(
            res_sock_100, {"operation": "submit_broker_upgrade", "authorization_id": "AUTH-OLD-100"}
        )
        r_old_del = proto.ipc_call(res_sock_100, {"operation": "delete_backup", "name": "backup-1.dat"})
        r_rogue = proto.ipc_call(
            rogue_sock_120, {"operation": "submit_ha_upgrade", "authorization_id": "AUTH-ROGUE-120"}
        )
        assert r_old_biz["accepted"] is False and r_old_biz["code"] == "updater_process_not_accepted"
        assert r_old_del["accepted"] is False and r_old_del["code"] == "updater_process_not_accepted"
        assert r_rogue["accepted"] is False and r_rogue["code"] == "updater_process_not_accepted"
        assert backup_file.exists()

        # Post-promotion live state corruption -> promoted 1.1.0 immediately fails closed (proves real-time disk check!)
        (sb.state_root / proto.STATE_FILE).write_bytes(b"{corrupt")
        r_live_corrupt = proto.ipc_call(
            sb.socket_path, {"operation": "submit_broker_upgrade", "authorization_id": "AUTH-CORRUPT"}
        )
        assert r_live_corrupt["accepted"] is False and r_live_corrupt["code"] == "updater_state_corrupt"

        results.append(
            {
                "case": "C-03.2_seamless_promotion_and_residual_process_denial",
                "status": "PASS",
                "same_pid_before_and_after_commit": True,
                "same_start_time_ticks": True,
                "second_restarts": 0,
                "duplicate_submit_rejected": not w1_dup["accepted"],
                "residual_100_error": r_old_biz["code"],
                "rogue_120_error": r_rogue["code"],
                "live_disk_corruption_error": r_live_corrupt["code"],
            }
        )
    finally:
        for p in (residual_100, rogue_120):
            if p is not None and p.poll() is None:
                p.terminate()
                try:
                    p.wait(timeout=2.0)
                except subprocess.TimeoutExpired:
                    p.kill()
                    p.wait(timeout=2.0)
        sb.cleanup()

    # C-03.3: Business upgrade admission vs self-update ticket issuance mutex under .maintenance.lock
    # Check exact lock order trace first
    sb = _make_sandbox()
    try:
        slot10_path, _ = sb.slots["1.0.0"]
        _, sha11 = sb.slots["1.1.0"]
        trace_biz: list[str] = []
        proto.register_business_upgrade(
            sb.maint_root,
            sb.state_root,
            sb.releases_root,
            self_slot_path=slot10_path,
            self_version="1.0.0",
            component="manager",
            target_version="2.0.0",
            business_auth_id="AUTH-TRACE-1",
            lock_trace=trace_biz,
        )
        expected_order = [
            "acquire:maintenance_lock",
            "acquire:state_dir_lock",
            "release:state_dir_lock",
            "release:maintenance_lock",
        ]
        assert trace_biz == expected_order

        # Deterministic Order A: business tx active -> issue_trial rejected
        try:
            proto.issue_trial(
                sb.maint_root,
                sb.state_root,
                sb.releases_root,
                transaction_id="tx-c03-blocked-by-biz",
                candidate_version="1.1.0",
                candidate_expected_sha256=sha11,
                manifest_sha256=_h("c03-blk-man"),
                authorization_sha256=_h("c03-blk-auth"),
            )
            raise AssertionError("issue_trial must be blocked when business tx active")
        except proto.OptionCError as err:
            assert err.code == "business_upgrade_active"
    finally:
        sb.cleanup()

    # Deterministic Order B: trial issued -> business upgrade rejected + verify issue_trial lock trace
    sb = _make_sandbox()
    try:
        slot10_path, _ = sb.slots["1.0.0"]
        _, sha11 = sb.slots["1.1.0"]
        trace_issue: list[str] = []
        proto.issue_trial(
            sb.maint_root,
            sb.state_root,
            sb.releases_root,
            transaction_id="tx-c03-blocks-biz",
            candidate_version="1.1.0",
            candidate_expected_sha256=sha11,
            manifest_sha256=_h("c03-blk2-man"),
            authorization_sha256=_h("c03-blk2-auth"),
            lock_trace=trace_issue,
        )
        assert trace_issue == [
            "acquire:maintenance_lock",
            "acquire:state_dir_lock",
            "release:state_dir_lock",
            "release:maintenance_lock",
        ]
        try:
            proto.register_business_upgrade(
                sb.maint_root,
                sb.state_root,
                sb.releases_root,
                self_slot_path=slot10_path,
                self_version="1.0.0",
                component="broker",
                target_version="2.0.0",
                business_auth_id="AUTH-BLOCKED-BY-TRIAL",
            )
            raise AssertionError("business upgrade must be blocked when trial active")
        except proto.OptionCError as err:
            assert err.code == "updater_trial_readonly_active"
    finally:
        sb.cleanup()

    # 12-round concurrent multi-process race: business upgrade vs self-update issue_trial
    biz_wins = 0
    trial_wins = 0
    for i in range(12):
        sb = _make_sandbox()
        try:
            slot10_path, _ = sb.slots["1.0.0"]
            _, sha11 = sb.slots["1.1.0"]
            barrier = sb.root / "mutex-barrier"
            p_biz = _spawn_worker(
                [
                    "--worker",
                    "business-upgrade-worker",
                    "--barrier",
                    str(barrier),
                    "--maint-root",
                    str(sb.maint_root),
                    "--state-root",
                    str(sb.state_root),
                    "--releases-root",
                    str(sb.releases_root),
                    "--self-slot-path",
                    str(slot10_path),
                    "--self-version",
                    "1.0.0",
                    "--auth-id",
                    f"AUTH-RACE-{i:02d}",
                ]
            )
            p_issue = _spawn_worker(
                [
                    "--worker",
                    "issue-trial-worker",
                    "--barrier",
                    str(barrier),
                    "--maint-root",
                    str(sb.maint_root),
                    "--state-root",
                    str(sb.state_root),
                    "--releases-root",
                    str(sb.releases_root),
                    "--tx-id",
                    f"tx-c03-race-{i:02d}",
                    "--cand-ver",
                    "1.1.0",
                    "--cand-sha",
                    sha11,
                ]
            )
            time.sleep(0.06)
            barrier.write_text("go\n", encoding="utf-8")
            out_b, err_b = p_biz.communicate(timeout=10)
            out_t, err_t = p_issue.communicate(timeout=10)
            assert p_biz.returncode == 0 and p_issue.returncode == 0, (err_b, err_t)
            rb = json.loads(out_b.strip())
            rt = json.loads(out_t.strip())
            assert (1 if rb["ok"] else 0) + (1 if rt["ok"] else 0) == 1, (rb, rt)

            # Verify disk state NEVER has both active business tx and active trial!
            snap = proto.readonly_inspect_state(sb.state_root)
            tx_path = sb.state_root / proto.BUSINESS_TX_FILE
            biz_active = tx_path.exists() and json.loads(tx_path.read_text(encoding="utf-8")).get("status") == "QUEUED"
            trial_active = snap["trial"] is not None
            assert (1 if biz_active else 0) + (1 if trial_active else 0) == 1
            if rb["ok"]:
                biz_wins += 1
            else:
                trial_wins += 1
        finally:
            sb.cleanup()

    results.append(
        {
            "case": "C-03.3_business_upgrade_vs_self_update_mutex",
            "status": "PASS",
            "lock_order_verified": "maintenance_lock -> state_dir_lock",
            "multiprocess_race_rounds": 12,
            "business_wins": biz_wins,
            "self_update_wins": trial_wins,
            "coexistence_collisions": 0,
        }
    )

    # C-03.4 (R-03 regression): Same version + same .pyz SHA-256 second instance -> 0 writes allowed;
    # also explicitly verifies IPC vs host CLI channel separation!
    sb = _make_sandbox(("1.0.0", "1.1.0"))
    second_100: subprocess.Popen[bytes] | None = None
    try:
        slot10_path, _ = sb.slots["1.0.0"]
        backup_file = sb.backup_dir / "backup-c03-4.dat"
        backup_file.write_bytes(b"backup-c03-4-data\n")
        os.chmod(backup_file, 0o600)

        # Start official 1.0.0 service on official ha-ota.sock
        official = sb.service.start_via_launcher()
        assert official["selected_role"] == "accepted"

        # Spawn SECOND 1.0.0 process with IDENTICAL binary & SHA-256 on an unofficial socket
        unofficial_sock = sb.run_root / "unofficial-second-100.sock"
        env = {"PATH": os.environ.get("PATH", "/usr/bin:/bin"), "PYTHONDONTWRITEBYTECODE": "1"}
        second_100 = subprocess.Popen(
            [
                sys.executable,
                str(slot10_path),
                "--maint-root",
                str(sb.maint_root),
                "--state-root",
                str(sb.state_root),
                "--releases-root",
                str(sb.releases_root),
                "--run-root",
                str(sb.run_root),
                "--socket-path",
                str(unofficial_sock),
                "--launch-log",
                str(sb.launch_log),
                "--backup-dir",
                str(sb.backup_dir),
                "--version",
                "1.0.0",
            ],
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            env=env,
        )
        _wait_barrier(unofficial_sock, timeout_s=5.0)
        time.sleep(0.05)

        second_inst_allowed = 0
        second_inst_codes: dict[str, str] = {}
        for op in (
            "submit_manager_upgrade",
            "submit_broker_upgrade",
            "submit_ha_upgrade",
            "delete_backup",
        ):
            r = proto.ipc_call(
                unofficial_sock,
                {"operation": op, "authorization_id": f"AUTH-SECOND-{op}", "name": "backup-c03-4.dat"},
            )
            if r.get("accepted") is True:
                second_inst_allowed += 1
            second_inst_codes[op] = str(r.get("code"))
            assert r.get("accepted") is False and r.get("code") == "updater_ipc_not_official_instance"
        assert second_inst_allowed == 0
        assert backup_file.exists()

        # Verify channel separation:
        # 1) Calling channel="ipc" outside official listener -> rejected
        try:
            proto.register_business_upgrade(
                sb.maint_root,
                sb.state_root,
                sb.releases_root,
                self_slot_path=slot10_path,
                self_version="1.0.0",
                component="manager",
                target_version="2.0.0",
                business_auth_id="AUTH-DIRECT-IPC-REJECT",
                channel="ipc",
                run_root=sb.run_root,
            )
            raise AssertionError("direct ipc channel call must be rejected")
        except proto.OptionCError as err:
            ipc_direct_err = err.code
            assert err.code == "updater_ipc_not_official_instance"

        # 2) Calling channel="cli" without explicit host flag -> rejected
        try:
            proto.register_business_upgrade(
                sb.maint_root,
                sb.state_root,
                sb.releases_root,
                self_slot_path=slot10_path,
                self_version="1.0.0",
                component="manager",
                target_version="2.0.0",
                business_auth_id="AUTH-CLI-IMPLICIT-REJECT",
                channel="cli",
                cli_explicit_host_call=False,
            )
            raise AssertionError("implicit cli call must be rejected")
        except proto.OptionCError as err:
            cli_implicit_err = err.code
            assert err.code == "updater_cli_admission_explicit_flag_required"

        # 3) Legitimate explicit host CLI call in NORMAL mode -> succeeds with registered_channel="cli"
        cli_tx = proto.register_business_upgrade(
            sb.maint_root,
            sb.state_root,
            sb.releases_root,
            self_slot_path=slot10_path,
            self_version="1.0.0",
            component="manager",
            target_version="2.0.0",
            business_auth_id="AUTH-CLI-EXPLICIT-OK",
            channel="cli",
            cli_explicit_host_call=True,
        )
        assert cli_tx["registered_channel"] == "cli" and cli_tx["status"] == "QUEUED"

        results.append(
            {
                "case": "C-03.4_same_version_same_sha256_second_instance_denied",
                "status": "PASS",
                "official_pid": official["pid"],
                "second_instance_pid": second_100.pid,
                "second_instance_writes_allowed": second_inst_allowed,
                "second_instance_error_codes": second_inst_codes,
                "direct_ipc_channel_error": ipc_direct_err,
                "implicit_cli_error": cli_implicit_err,
                "explicit_host_cli_admitted_in_normal": True,
            }
        )
    finally:
        if second_100 is not None and second_100.poll() is None:
            second_100.terminate()
            try:
                second_100.wait(timeout=2.0)
            except subprocess.TimeoutExpired:
                second_100.kill()
                second_100.wait(timeout=2.0)
        sb.cleanup()

    # C-03.5 (R-03 regression): Official listener switch -> residual old same-version instance IMMEDIATELY denied
    sb = _make_sandbox(("1.0.0", "1.1.0"))
    old_proc_a: subprocess.Popen[bytes] | None = None
    try:
        backup_file = sb.backup_dir / "backup-c03-5.dat"
        backup_file.write_bytes(b"backup-c03-5-data\n")
        os.chmod(backup_file, 0o600)

        # Start official 1.0.0 instance A on official ha-ota.sock
        inst_a = sb.service.start_via_launcher()
        pid_a = inst_a["pid"]
        old_proc_a = sb.service.proc
        assert old_proc_a is not None

        # Detach handle reference WITHOUT killing instance A, and rename ha-ota.sock -> residual-a.sock
        # so instance A stays alive and reachable as a residual old same-version listener!
        residual_a_sock = sb.run_root / "residual-a.sock"
        os.rename(sb.socket_path, residual_a_sock)
        sb.service.proc = None
        sb.service.identity = None

        # Start NEW official 1.0.0 instance B on official ha-ota.sock (updates official-service.json -> pid_B)
        inst_b = sb.service.start_via_launcher(skip_stop=True)
        pid_b = inst_b["pid"]
        assert pid_b != pid_a

        # Residual instance A (same version 1.0.0, same SHA-256, originally bound ha-ota.sock) tries to write -> DENIED!
        r_old_mgr = proto.ipc_call(
            residual_a_sock,
            {"operation": "submit_manager_upgrade", "authorization_id": "AUTH-RESIDUAL-A-MGR"},
        )
        r_old_del = proto.ipc_call(
            residual_a_sock,
            {"operation": "delete_backup", "name": "backup-c03-5.dat"},
        )
        assert r_old_mgr["accepted"] is False and r_old_mgr["code"] == "updater_ipc_not_official_instance"
        assert r_old_del["accepted"] is False and r_old_del["code"] == "updater_ipc_not_official_instance"
        assert backup_file.exists()

        # New official instance B on ha-ota.sock succeeds!
        r_new_b = proto.ipc_call(
            sb.socket_path,
            {"operation": "submit_manager_upgrade", "authorization_id": "AUTH-OFFICIAL-B-OK"},
        )
        assert r_new_b["accepted"] is True and r_new_b["pid"] == pid_b

        # Stop official instance B (now no official listener exists) -> residual A STILL denied!
        sb.service.stop_current()
        r_old_after_stop = proto.ipc_call(
            residual_a_sock,
            {"operation": "delete_backup", "name": "backup-c03-5.dat"},
        )
        assert r_old_after_stop["accepted"] is False and r_old_after_stop["code"] == "updater_ipc_not_official_instance"
        assert backup_file.exists()

        results.append(
            {
                "case": "C-03.5_official_listener_switch_and_residual_same_version_denied",
                "status": "PASS",
                "residual_pid_a": pid_a,
                "new_official_pid_b": pid_b,
                "residual_write_error_while_b_active": r_old_mgr["code"],
                "residual_delete_error_after_b_stopped": r_old_after_stop["code"],
                "new_official_b_write_accepted": r_new_b["accepted"],
            }
        )
    finally:
        if old_proc_a is not None and old_proc_a.poll() is None:
            old_proc_a.terminate()
            try:
                old_proc_a.wait(timeout=2.0)
            except subprocess.TimeoutExpired:
                old_proc_a.kill()
                old_proc_a.wait(timeout=2.0)
        sb.cleanup()

    return {"group": "C-03", "status": "PASS", "cases": results}


def _parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="KF-199 V3.1 Option C isolated feasibility runner.")
    parser.add_argument("--json", action="store_true", help="Output full structured JSON report.")
    # Internal worker arguments (real Linux child processes)
    parser.add_argument("--worker", default=None)
    parser.add_argument("--barrier", default=None)
    parser.add_argument("--ready-file", default=None)
    parser.add_argument("--maint-root", default=None)
    parser.add_argument("--state-root", default=None)
    parser.add_argument("--releases-root", default=None)
    parser.add_argument("--socket-path", default=None)
    parser.add_argument("--launch-log", default=None)
    parser.add_argument("--backup-dir", default=None)
    parser.add_argument("--tx-id", default=None)
    parser.add_argument("--cand-ver", default=None)
    parser.add_argument("--cand-sha", default=None)
    parser.add_argument("--cand-pid", default=None)
    parser.add_argument("--cand-start-ticks", default=None)
    parser.add_argument("--cand-slot-path", default=None)
    parser.add_argument("--cand-sock-inode", default=None)
    parser.add_argument("--self-slot-path", default=None)
    parser.add_argument("--self-version", default=None)
    parser.add_argument("--auth-id", default=None)
    parser.add_argument("--ttl", default="60")
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    ns = _parse_args(argv)
    if ns.worker is not None:
        return _run_worker(ns)

    t0 = time.monotonic()
    groups = [run_c01(), run_c02(), run_c03()]
    elapsed = round(time.monotonic() - t0, 3)

    all_cases = [c for g in groups for c in g["cases"]]
    status_counts: dict[str, int] = {}
    for c in all_cases:
        st = str(c["status"])
        status_counts[st] = status_counts.get(st, 0) + 1
    has_fail = status_counts.get("FAIL", 0) > 0
    if has_fail:
        overall = "FAIL"
    elif status_counts.get("PASS", 0) == len(all_cases):
        overall = "PASS"
    else:
        overall = "PASS_WITH_EXPLICIT_BOUNDARIES"

    summary = {
        "schema": "gh.n3w-t1-kf199-option-c-feasibility/1",
        "mode": "FEASIBILITY_ONLY",
        "elapsed_seconds": elapsed,
        "overall_status": overall,
        "total_cases": len(all_cases),
        "status_counts": status_counts,
        "groups": groups,
    }
    if ns.json:
        print(json.dumps(summary, indent=2, sort_keys=True, ensure_ascii=False))
    else:
        print(
            f"KF-199 Option C Feasibility ({summary['mode']}) — {summary['overall_status']} "
            f"({elapsed}s, counts={status_counts})"
        )
        for g in groups:
            print(f"  [{g['group']}] {g['status']} ({len(g['cases'])} subcases)")
            for c in g["cases"]:
                print(f"    - {c['case']}: {c['status']}")
        print(json.dumps(summary, sort_keys=True, ensure_ascii=False))
    return 1 if has_fail else 0


if __name__ == "__main__":
    raise SystemExit(main())
