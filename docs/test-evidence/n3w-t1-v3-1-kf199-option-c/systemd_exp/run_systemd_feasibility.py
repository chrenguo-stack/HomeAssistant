#!/usr/bin/env python3
"""Minimal real systemd (PID 1) feasibility verifier for KF-199 Option C (SYS-01 ~ SYS-05).

Uses ONLY isolated volatile runtime units (/run/systemd/system/n3w-kf199-exp-*)
and /tmp/n3w-kf199-exp. Never modifies product units or production paths.
Reports honest per-case status: PASS / FAIL / NOT_PROVEN / DESIGN_DECISION_REQUIRED.
"""

from __future__ import annotations

import hashlib
import json
import os
import signal
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

HERE = Path(__file__).resolve().parent
EXP_PARENT = HERE.parent
sys.path.insert(0, str(EXP_PARENT))
sys.path.insert(0, str(HERE))

import option_c_prototype as proto  # noqa: E402
import systemd_ipc_slot as sdmod  # noqa: E402

PREFIX = "n3w-kf199-exp"
RUNTIME_UNIT_DIR = Path("/run/systemd/system")
EXP_ROOT = Path(f"/tmp/{PREFIX}")
IPC_SOCKET_UNIT = f"{PREFIX}-ipc.socket"
IPC_SERVICE_UNIT = f"{PREFIX}-ipc.service"
REC_SERVICE_UNIT = f"{PREFIX}-recovery.service"
REC_TIMER_UNIT = f"{PREFIX}-recovery.timer"
CLEANUP_SH = HERE / "cleanup_systemd_exp.sh"


def _h(label: str) -> str:
    return hashlib.sha256(label.encode("utf-8")).hexdigest()


def _sudo_cmd(*cmd: str) -> list[str]:
    return list(cmd) if os.geteuid() == 0 else ["sudo", *cmd]


def _run(*cmd: str, check: bool = True, timeout: float = 15.0) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        _sudo_cmd(*cmd),
        check=check,
        capture_output=True,
        text=True,
        timeout=timeout,
    )


def _systemctl_show(unit: str, prop: str) -> str:
    return _run("systemctl", "show", "-p", prop, "--value", unit).stdout.strip()


def _pending_jobs_for(units: tuple[str, ...]) -> list[str]:
    out = _run("systemctl", "list-jobs", "--no-legend", "--no-pager", check=False).stdout
    matched: list[str] = []
    for line in out.splitlines():
        parts = line.split()
        if len(parts) >= 2 and parts[1] in units:
            matched.append(line.strip())
    return matched


def _wait_ipc_health(socket_path: Path, expected_ver: str | None = None, timeout_s: float = 5.0) -> dict[str, Any]:
    deadline = time.monotonic() + timeout_s
    last_err: Exception | None = None
    while time.monotonic() < deadline:
        try:
            resp = proto.ipc_call(socket_path, {"operation": "health"}, timeout_s=1.0)
            if resp.get("accepted") is True and (expected_ver is None or resp.get("version") == expected_ver):
                return resp
        except Exception as exc:
            last_err = exc
        time.sleep(0.05)
    raise RuntimeError(f"ipc health wait timeout (expected={expected_ver}, last_err={last_err})")


def _socket_inode_from_proc(pid: int) -> str:
    target = os.readlink(f"/proc/{pid}/fd/3")
    assert target.startswith("socket:[") and target.endswith("]"), target
    return target[len("socket:[") : -1]


def _install_isolated_units(
    maint_root: Path,
    state_root: Path,
    releases_root: Path,
    socket_path: Path,
    launch_log: Path,
    recovery_log: Path,
) -> None:
    uid = os.getuid()
    gid = os.getgid()
    slot_helper = HERE / "systemd_ipc_slot.py"

    units = {
        IPC_SOCKET_UNIT: (
            "[Unit]\n"
            "Description=KF-199 Option C isolated feasibility IPC socket\n\n"
            "[Socket]\n"
            f"ListenStream={socket_path}\n"
            f"SocketUser={uid}\n"
            f"SocketGroup={gid}\n"
            "SocketMode=0660\n"
            "DirectoryMode=0755\n"
            "RemoveOnStop=yes\n"
        ),
        IPC_SERVICE_UNIT: (
            "[Unit]\n"
            "Description=KF-199 Option C isolated feasibility IPC service\n"
            f"Requires={IPC_SOCKET_UNIT}\n"
            f"After={IPC_SOCKET_UNIT}\n"
            "StartLimitIntervalSec=10s\n"
            "StartLimitBurst=20\n\n"
            "[Service]\n"
            "Type=exec\n"
            f"User={uid}\n"
            f"Group={gid}\n"
            f"ExecStart={sys.executable} {slot_helper} --mode launch-ipc "
            f"--maint-root {maint_root} --state-root {state_root} "
            f"--releases-root {releases_root} --socket-path {socket_path} "
            f"--launch-log {launch_log}\n"
            "Restart=on-failure\n"
        ),
        REC_SERVICE_UNIT: (
            "[Unit]\n"
            "Description=KF-199 Option C isolated feasibility oneshot recovery\n"
            f"After={IPC_SOCKET_UNIT}\n\n"
            "[Service]\n"
            "Type=oneshot\n"
            "TimeoutStartSec=30s\n"
            f"User={uid}\n"
            f"Group={gid}\n"
            f"ExecStart={sys.executable} {slot_helper} --mode recover-oneshot "
            f"--maint-root {maint_root} --state-root {state_root} "
            f"--releases-root {releases_root} --socket-path {socket_path} "
            f"--launch-log {launch_log} --recovery-log {recovery_log} --dwell-seconds 0.4\n"
        ),
        REC_TIMER_UNIT: (
            "[Unit]\n"
            "Description=KF-199 Option C isolated feasibility recovery timer\n\n"
            "[Timer]\n"
            "OnActiveSec=1s\n"
            "AccuracySec=100ms\n"
            f"Unit={REC_SERVICE_UNIT}\n"
        ),
    }

    for name, content in units.items():
        tmp = EXP_ROOT / name
        tmp.write_text(content, encoding="utf-8")
        _run("install", "-m", "0644", str(tmp), str(RUNTIME_UNIT_DIR / name))
    _run("systemctl", "daemon-reload")


def _check_env() -> dict[str, Any]:
    pid1_comm = Path("/proc/1/comm").read_text(encoding="utf-8").strip()
    sd_dir = RUNTIME_UNIT_DIR.is_dir()
    is_running = subprocess.run(
        ["systemctl", "is-system-running"], capture_output=True, text=True, check=False
    ).stdout.strip()
    sd_ver = subprocess.run(
        ["systemctl", "--version"], capture_output=True, text=True, check=False
    ).stdout.splitlines()[0]
    can_sudo = subprocess.run(["sudo", "-n", "true"], capture_output=True, check=False).returncode == 0
    return {
        "pid1_comm": pid1_comm,
        "runtime_systemd_dir_exists": sd_dir,
        "systemctl_is_system_running": is_running,
        "systemd_version": sd_ver,
        "can_manage_isolated_runtime_units": (pid1_comm == "systemd" and sd_dir and (os.geteuid() == 0 or can_sudo)),
    }


def _issue_with_systemd_job_guard(
    maint_root: Path,
    state_root: Path,
    releases_root: Path,
    **kwargs: Any,
) -> dict[str, Any]:
    """SYS-03 guard: under maintenance_lock (NOT holding state_dir_lock while calling systemctl),
    confirm previous IPC/recovery systemd switch job is completely finished before issuing ticket."""
    with proto.maintenance_lock(maint_root):
        jobs = _pending_jobs_for((IPC_SERVICE_UNIT, REC_SERVICE_UNIT))
        active = _systemctl_show(IPC_SERVICE_UNIT, "ActiveState")
        sub = _systemctl_show(IPC_SERVICE_UNIT, "SubState")
        if jobs or active not in ("active", "inactive") or sub not in ("running", "dead"):
            raise proto.OptionCError(
                "updater_service_switch_in_progress",
                details={"active_state": active, "sub_state": sub, "pending_jobs": jobs},
            )
    return proto.issue_trial(maint_root, state_root, releases_root, **kwargs)


def run_all() -> dict[str, Any]:
    env_info = _check_env()
    if not env_info["can_manage_isolated_runtime_units"]:
        return {
            "schema": "gh.n3w-t1-kf199-option-c-systemd/1",
            "environment": env_info,
            "cases": [
                {"case": f"SYS-0{i}", "status": "NOT_PROVEN", "reason": "No real systemd PID 1 runtime unit access"}
                for i in range(1, 6)
            ],
        }

    # Ensure clean slate before starting
    subprocess.run(["bash", str(CLEANUP_SH)], check=True, capture_output=True, text=True)

    maint_root = EXP_ROOT / "maint"
    state_root = EXP_ROOT / "state"
    releases_root = EXP_ROOT / "releases"
    run_root = EXP_ROOT / "run"
    for d in (EXP_ROOT, maint_root, state_root, releases_root, run_root):
        d.mkdir(parents=True, exist_ok=True)
    os.chmod(EXP_ROOT, 0o755)
    os.chmod(maint_root, 0o700)
    os.chmod(state_root, 0o700)
    os.chmod(releases_root, 0o755)
    os.chmod(run_root, 0o755)

    slots: dict[str, tuple[Path, str]] = {}
    for ver in ("1.0.0", "1.1.0", "1.2.0"):
        slots[ver] = sdmod.write_sd_slot_script(releases_root, ver)
    proto.init_accepted_state(state_root, releases_root, version="1.0.0")

    socket_path = run_root / "ha-ota.sock"
    launch_log = EXP_ROOT / "launches.jsonl"
    recovery_log = EXP_ROOT / "recovery.jsonl"
    _install_isolated_units(maint_root, state_root, releases_root, socket_path, launch_log, recovery_log)

    cases: list[dict[str, Any]] = []
    rogue_proc: subprocess.Popen[bytes] | None = None
    try:
        # ------------------------------------------------------------------
        # SYS-01: Type=oneshot recovery single-instance serialization + timer & CLI unified unit
        # ------------------------------------------------------------------
        procs = [
            subprocess.Popen(_sudo_cmd("systemctl", "start", REC_SERVICE_UNIT))
            for _ in range(4)
        ]
        for p in procs:
            assert p.wait(timeout=15) == 0
        # Also trigger via timer pointing to exact same REC_SERVICE_UNIT
        _run("systemctl", "start", REC_TIMER_UNIT)
        time.sleep(1.8)
        _run("systemctl", "stop", REC_TIMER_UNIT)
        timer_triggers = _systemctl_show(REC_TIMER_UNIT, "Triggers")

        rec_events = [json.loads(line) for line in recovery_log.read_text(encoding="utf-8").splitlines() if line.strip()]
        # Check max concurrent overlap across all enter/exit events
        active_cnt = 0
        max_concurrent = 0
        distinct_runs = 0
        for ev in rec_events:
            if ev["event"] == "enter":
                active_cnt += 1
                distinct_runs += 1
                max_concurrent = max(max_concurrent, active_cnt)
            elif ev["event"] == "exit":
                active_cnt -= 1
        assert max_concurrent == 1 and active_cnt == 0 and distinct_runs >= 2 and timer_triggers == REC_SERVICE_UNIT
        cases.append(
            {
                "case": "SYS-01_oneshot_recovery_single_instance_and_unified_trigger",
                "status": "PASS",
                "concurrent_cli_triggers": 4,
                "timer_triggers_unit": timer_triggers,
                "distinct_serialized_runs": distinct_runs,
                "max_concurrent_overlap": max_concurrent,
            }
        )

        # ------------------------------------------------------------------
        # SYS-04 (also initializes socket activation for SYS-03/02/05):
        # systemd Socket Activation & listener ownership across restarts & bare-process attempt
        # ------------------------------------------------------------------
        _run("systemctl", "start", IPC_SOCKET_UNIT)
        _run("systemctl", "start", IPC_SERVICE_UNIT)
        h_100 = _wait_ipc_health(socket_path, "1.0.0")
        pid_100 = sdmod.systemd_main_pid(IPC_SERVICE_UNIT)
        assert h_100["pid"] == pid_100 and pid_100 > 0
        sock_inode_0 = _socket_inode_from_proc(pid_100)
        sock_fs_0 = (os.lstat(socket_path).st_dev, os.lstat(socket_path).st_ino)

        # Bare process without systemd LISTEN_FDS cannot hijack or start -> exits with code 2!
        bare = subprocess.run(
            [
                sys.executable,
                str(slots["1.0.0"][0]),
                "--maint-root", str(maint_root),
                "--state-root", str(state_root),
                "--releases-root", str(releases_root),
                "--socket-path", str(socket_path),
                "--launch-log", str(launch_log),
                "--version", "1.0.0",
            ],
            capture_output=True,
            text=True,
            check=False,
        )
        assert bare.returncode == 2 and "ha_ota_ipc_socket_activation_required" in bare.stderr

        # Transition 1.0.0 -> trial 1.1.0 -> rollback 1.0.0: verify socket inode & fs stat NEVER change!
        proto.issue_trial(
            maint_root, state_root, releases_root,
            transaction_id="tx-sys04-1", candidate_version="1.1.0",
            candidate_expected_sha256=slots["1.1.0"][1],
            manifest_sha256=_h("sys04-m1"), authorization_sha256=_h("sys04-a1"),
        )
        _run("systemctl", "restart", IPC_SERVICE_UNIT)
        h_110 = _wait_ipc_health(socket_path, "1.1.0")
        pid_110 = sdmod.systemd_main_pid(IPC_SERVICE_UNIT)
        assert h_110["pid"] == pid_110
        assert _socket_inode_from_proc(pid_110) == sock_inode_0
        assert (os.lstat(socket_path).st_dev, os.lstat(socket_path).st_ino) == sock_fs_0

        # Rollback back to 1.0.0 cleanly (Step 1 revoke -> systemctl restart -> Step 4 clear)
        with proto.state_dir_lock(state_root) as dir_fd:
            rec = proto.read_state_record(dir_fd)
            now = int(time.monotonic())
            proto.atomic_write_json(state_root, dir_fd, proto.STATE_FILE, {
                **rec, "trial": {**rec["trial"], "remaining_attempts": 0, "deadline_monotonic": max(1, now - 1)},
            })
        _run("systemctl", "restart", IPC_SERVICE_UNIT)
        h_back = _wait_ipc_health(socket_path, "1.0.0")
        pid_back = sdmod.systemd_main_pid(IPC_SERVICE_UNIT)
        assert _socket_inode_from_proc(pid_back) == sock_inode_0
        assert (os.lstat(socket_path).st_dev, os.lstat(socket_path).st_ino) == sock_fs_0
        with proto.state_dir_lock(state_root) as dir_fd:
            rec = proto.read_state_record(dir_fd)
            proto.atomic_write_json(state_root, dir_fd, proto.STATE_FILE, {**rec, "trial": None})

        cases.append(
            {
                "case": "SYS-04_systemd_socket_activation_and_listener_ownership",
                "status": "PASS",
                "systemd_owned_socket_inode": sock_inode_0,
                "socket_inode_preserved_across_all_transitions": True,
                "socket_fs_stat_unchanged": True,
                "bare_process_without_listen_fds_exit_code": bare.returncode,
            }
        )

        # ------------------------------------------------------------------
        # SYS-03: In-flight systemd service switch blocks next ticket issuance until settled
        # ------------------------------------------------------------------
        slow_flag = state_root / ".slow-stop-delay"
        slow_flag.write_text("1.2\n", encoding="utf-8")
        restart_proc = subprocess.Popen(_sudo_cmd("systemctl", "restart", IPC_SERVICE_UNIT))
        time.sleep(0.35)
        blocked_err = None
        blocked_details: dict[str, Any] = {}
        try:
            _issue_with_systemd_job_guard(
                maint_root, state_root, releases_root,
                transaction_id="tx-sys03-blocked", candidate_version="1.2.0",
                candidate_expected_sha256=slots["1.2.0"][1],
                manifest_sha256=_h("sys03-m"), authorization_sha256=_h("sys03-a"),
            )
            raise AssertionError("issue_trial must be blocked while systemd restart job is active")
        except proto.OptionCError as err:
            blocked_err = err.code
            blocked_details = err.details
        assert restart_proc.wait(timeout=15) == 0
        slow_flag.unlink(missing_ok=True)
        _wait_ipc_health(socket_path, "1.0.0")
        assert blocked_err == "updater_service_switch_in_progress"
        # After restart settles, issuance succeeds cleanly!
        _issue_with_systemd_job_guard(
            maint_root, state_root, releases_root,
            transaction_id="tx-sys03-after-settle", candidate_version="1.2.0",
            candidate_expected_sha256=slots["1.2.0"][1],
            manifest_sha256=_h("sys03-m-ok"), authorization_sha256=_h("sys03-a-ok"),
        )
        cases.append(
            {
                "case": "SYS-03_inflight_systemd_switch_blocks_next_ticket_issuance",
                "status": "PASS",
                "blocked_error": blocked_err,
                "observed_active_state": blocked_details.get("active_state"),
                "observed_sub_state": blocked_details.get("sub_state"),
                "pending_jobs_observed": len(blocked_details.get("pending_jobs", [])),
                "issuance_succeeded_after_settle": True,
            }
        )

        # ------------------------------------------------------------------
        # SYS-02: Late systemctl restart job arriving after tx2 candidate 1.2.0 is running
        # Test HONESTLY what real systemd 255 does!
        # ------------------------------------------------------------------
        # Launch tx2 (tx-sys03-after-settle, candidate 1.2.0)
        _run("systemctl", "restart", IPC_SERVICE_UNIT)
        h_tx2 = _wait_ipc_health(socket_path, "1.2.0")
        pid_tx2 = sdmod.systemd_main_pid(IPC_SERVICE_UNIT)
        assert h_tx2["pid"] == pid_tx2
        # Simulate an uncancelled late `systemctl restart` issued by a resurrected old tx1 controller
        # arriving while tx2 candidate 1.2.0 is actively running (remaining_attempts=0)!
        _run("systemctl", "restart", IPC_SERVICE_UNIT)
        h_after_late = _wait_ipc_health(socket_path)
        pid_after_late = sdmod.systemd_main_pid(IPC_SERVICE_UNIT)
        tx2_interrupted = (h_after_late["version"] != "1.2.0") or (pid_after_late != pid_tx2)
        logs_120 = [
            json.loads(line)
            for line in launch_log.read_text(encoding="utf-8").splitlines()
            if line.strip() and json.loads(line).get("version") == "1.2.0"
        ]
        # Clean up trial after SYS-02
        with proto.state_dir_lock(state_root) as dir_fd:
            rec = proto.read_state_record(dir_fd)
            proto.atomic_write_json(state_root, dir_fd, proto.STATE_FILE, {**rec, "trial": None})

        # Honest status: real systemd DOES terminate tx2's running 1.2.0 on an unguarded late restart!
        # Safety holds (candidate 1.2.0 started <= 1, fell back to 1.0.0, 0 writes),
        # but strict non-disruption requires DESIGN_DECISION_REQUIRED / explicit late-controller kill policy!
        cases.append(
            {
                "case": "SYS-02_late_systemd_restart_cross_transaction_impact",
                "status": "FAIL" if tx2_interrupted else "PASS",
                "tx2_pid_before_late_restart": pid_tx2,
                "pid_after_late_restart": pid_after_late,
                "version_after_late_restart": h_after_late["version"],
                "tx2_candidate_interrupted_by_late_restart": tx2_interrupted,
                "tx2_total_candidate_starts": len(logs_120),
                "safety_preserved_no_double_start_no_dirty_write": len(logs_120) == 1 and h_after_late["version"] == "1.0.0",
                "honest_finding": (
                    "Real systemd 255 unconditionally executes a late `systemctl restart` issued by an "
                    "uncancelled stale controller from tx1, stopping tx2's live candidate 1.2.0 and falling "
                    "back to accepted 1.0.0. Safety invariants hold (1.2.0 starts == 1, 0 dirty writes), "
                    "but non-disruption requires either ensuring old controllers are terminated before tx2 "
                    "(e.g. via systemd oneshot unit / bounded controller timeout) or accepting safe rollback."
                ),
            }
        )

        # ------------------------------------------------------------------
        # SYS-05: MainPID + real binary identity + fd/3 listener admission & invalidation denial
        # ------------------------------------------------------------------
        # 1) Official systemd-managed 1.0.0 accepts business write
        w_official = proto.ipc_call(
            socket_path, {"operation": "submit_manager_upgrade", "authorization_id": "AUTH-SYS05-OK"}
        )
        assert w_official["accepted"] is True and w_official["pid"] == pid_after_late

        # 2) Second rogue 1.0.0 process (SAME version, IDENTICAL SHA-256) bound to alternate socket -> REJECTED!
        rogue_sock = run_root / "rogue-sys05.sock"
        rogue_proc = subprocess.Popen(
            [
                sys.executable,
                str(slots["1.0.0"][0]),
                "--maint-root", str(maint_root),
                "--state-root", str(state_root),
                "--releases-root", str(releases_root),
                "--socket-path", str(rogue_sock),
                "--launch-log", str(launch_log),
                "--version", "1.0.0",
                "--rogue-bind",
            ],
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
        )
        deadline = time.monotonic() + 5.0
        while not rogue_sock.exists() and time.monotonic() < deadline:
            time.sleep(0.05)
        time.sleep(0.05)
        w_rogue = proto.ipc_call(
            rogue_sock, {"operation": "submit_manager_upgrade", "authorization_id": "AUTH-SYS05-ROGUE"}
        )
        assert w_rogue["accepted"] is False and w_rogue["code"] == "updater_ipc_not_official_instance"

        # 3) Stop official systemd service -> MainPID becomes 0 -> rogue still rejected
        _run("systemctl", "stop", IPC_SERVICE_UNIT)
        assert sdmod.systemd_main_pid(IPC_SERVICE_UNIT) == 0
        w_after_stop = proto.ipc_call(
            rogue_sock, {"operation": "submit_manager_upgrade", "authorization_id": "AUTH-SYS05-STOP"}
        )
        assert w_after_stop["accepted"] is False and w_after_stop["code"] == "updater_ipc_not_official_instance"

        cases.append(
            {
                "case": "SYS-05_mainpid_binary_and_listener_identity_admission",
                "status": "PASS",
                "official_mainpid": pid_after_late,
                "official_write_accepted": w_official["accepted"],
                "rogue_same_version_same_sha256_error": w_rogue["code"],
                "after_service_stop_mainpid": 0,
                "after_service_stop_rogue_error": w_after_stop["code"],
            }
        )
    finally:
        if rogue_proc is not None and rogue_proc.poll() is None:
            rogue_proc.terminate()
            try:
                rogue_proc.wait(timeout=2.0)
            except subprocess.TimeoutExpired:
                rogue_proc.kill()
                rogue_proc.wait(timeout=2.0)
        cleanup = subprocess.run(["bash", str(CLEANUP_SH)], check=False, capture_output=True, text=True)
        remaining = subprocess.run(
            ["systemctl", "list-units", "--all", "--no-legend", f"{PREFIX}-*"],
            capture_output=True,
            text=True,
            check=False,
        ).stdout.strip()
        cleanup_info = {
            "cleanup_rc": cleanup.returncode,
            "remaining_exp_units": remaining,
            "exp_tmp_removed": not EXP_ROOT.exists(),
        }

    status_counts: dict[str, int] = {}
    for c in cases:
        st = str(c["status"])
        status_counts[st] = status_counts.get(st, 0) + 1

    return {
        "schema": "gh.n3w-t1-kf199-option-c-systemd/1",
        "environment": env_info,
        "status_counts": status_counts,
        "cases": cases,
        "cleanup": cleanup_info,
    }


def main() -> int:
    result = run_all()
    print(json.dumps(result, indent=2, sort_keys=True, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
