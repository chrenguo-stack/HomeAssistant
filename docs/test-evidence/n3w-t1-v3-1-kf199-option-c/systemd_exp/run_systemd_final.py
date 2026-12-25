#!/usr/bin/env python3
"""Final-round real systemd (PID 1) verification suite for KF-199 Option C (SYS-F01 ~ SYS-F09).

Usage:
    python3 docs/test-evidence/n3w-t1-v3-1-kf199-option-c/systemd_exp/run_systemd_final.py
    python3 docs/test-evidence/n3w-t1-v3-1-kf199-option-c/systemd_exp/run_systemd_final.py --write-evidence

Strict exit code contract:
- Returns 0 ONLY when all 9 cases (SYS-F01 ~ SYS-F09) PASS AND cleanup leaves 0 residual
  units and removes /tmp/n3w-kf199-exp completely.
- Returns non-zero (1) on ANY case FAIL or cleanup failure.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import signal
import subprocess
import sys
import threading
import time
from pathlib import Path
from typing import Any

HERE = Path(__file__).resolve().parent
EXP_PARENT = HERE.parent
REPO_ROOT = HERE.parents[3]
sys.path.insert(0, str(EXP_PARENT))
sys.path.insert(0, str(HERE))

import option_c_prototype as proto  # noqa: E402
import systemd_control as sdctl  # noqa: E402

PREFIX = sdctl.PREFIX
RUNTIME_UNIT_DIR = Path("/run/systemd/system")
EXP_ROOT = Path(f"/tmp/{PREFIX}")
CLEANUP_SH = HERE / "cleanup_systemd_exp.sh"
EVIDENCE_OUT = HERE / "FINAL_EVIDENCE.json"


def _h(label: str) -> str:
    return hashlib.sha256(label.encode("utf-8")).hexdigest()


def _sanitize_text(text: str) -> str:
    """Replace local workspace/home prefix with <REPO_ROOT> for public-repository safety."""
    repo_str = str(REPO_ROOT.resolve())
    home_str = str(Path.home().resolve())
    out = text.replace(repo_str, "<REPO_ROOT>")
    out = out.replace(home_str, "<HOME>")
    return out


def _sudo_cmd(*cmd: str) -> list[str]:
    return list(cmd) if os.geteuid() == 0 else ["sudo", *cmd]


def _run(*cmd: str, check: bool = True, timeout: float = 20.0) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        _sudo_cmd(*cmd),
        check=check,
        capture_output=True,
        text=True,
        timeout=timeout,
    )


def _systemctl_show(unit: str, *props: str) -> dict[str, str]:
    args = ["systemctl", "show"]
    for p in props:
        args.extend(["-p", p])
    args.append(unit)
    out = _run(*args).stdout
    result: dict[str, str] = {}
    for line in out.splitlines():
        if "=" in line:
            k, v = line.split("=", 1)
            result[k] = v
    return result


def _wait_ipc_health(socket_path: Path, expected_ver: str | None = None, timeout_s: float = 6.0) -> dict[str, Any]:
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


def _wait_file(path: Path, timeout_s: float = 6.0) -> str:
    deadline = time.monotonic() + timeout_s
    while time.monotonic() < deadline:
        if path.exists():
            txt = path.read_text(encoding="utf-8").strip()
            if txt:
                return txt
        time.sleep(0.03)
    raise TimeoutError(f"timeout waiting for {path}")


def _snapshot_files(paths: list[Path]) -> dict[str, str]:
    out: dict[str, str] = {}
    for p in paths:
        if p.is_file():
            out[p.name] = proto.sha256_file(p)
        elif p.is_dir():
            for child in sorted(p.rglob("*")):
                if child.is_file():
                    out[str(child.relative_to(p.parent))] = proto.sha256_file(child)
    return out


def _collect_host_env() -> dict[str, Any]:
    os_release: dict[str, str] = {}
    for line in Path("/etc/os-release").read_text(encoding="utf-8").splitlines():
        if "=" in line:
            k, v = line.split("=", 1)
            if k in ("PRETTY_NAME", "VERSION_ID", "ID"):
                os_release[k] = v.strip('"')
    uname = subprocess.check_output(["uname", "-srm"], text=True).strip()
    sd_ver = subprocess.check_output(["systemctl", "--version"], text=True).splitlines()[:2]
    pid1_ps = subprocess.check_output(["ps", "-p", "1", "-o", "pid=,comm=,args="], text=True).strip()
    is_running = subprocess.run(
        ["systemctl", "is-system-running"], capture_output=True, text=True, check=False
    ).stdout.strip()
    return {
        "os_release": os_release,
        "kernel_arch": uname,
        "python_version": sys.version.split()[0],
        "systemd_version": sd_ver,
        "pid1_ps": pid1_ps,
        "runtime_systemd_dir_exists": RUNTIME_UNIT_DIR.is_dir(),
        "systemctl_is_system_running": is_running,
    }


def _build_units(
    *,
    maint_root: Path,
    state_root: Path,
    releases_root: Path,
    socket_path: Path,
    launch_log: Path,
    backup_dir: Path,
    audit_log: Path,
    activate_cfg: Path,
    activate_timeout_s: int = 8,
) -> dict[str, str]:
    uid = os.getuid()
    gid = os.getgid()
    ctl = HERE / "systemd_control.py"
    common_args = (
        f"--maint-root {maint_root} --state-root {state_root} "
        f"--releases-root {releases_root} --socket-path {socket_path} "
        f"--launch-log {launch_log} --backup-dir {backup_dir} --audit-log {audit_log}"
    )
    return {
        sdctl.IPC_SOCKET_UNIT: (
            "[Unit]\n"
            "Description=KF-199 Option C final isolated IPC socket\n\n"
            "[Socket]\n"
            f"ListenStream={socket_path}\n"
            f"SocketUser={uid}\n"
            f"SocketGroup={gid}\n"
            "SocketMode=0660\n"
            "DirectoryMode=0755\n"
            "RemoveOnStop=yes\n"
        ),
        sdctl.IPC_SERVICE_UNIT: (
            "[Unit]\n"
            "Description=KF-199 Option C final isolated IPC service\n"
            f"Requires={sdctl.IPC_SOCKET_UNIT}\n"
            f"After={sdctl.IPC_SOCKET_UNIT}\n"
            "StartLimitIntervalSec=30s\n"
            "StartLimitBurst=6\n\n"
            "[Service]\n"
            "Type=exec\n"
            f"User={uid}\n"
            f"Group={gid}\n"
            f"ExecStart={sys.executable} {ctl} --mode launch-ipc {common_args}\n"
            "Restart=on-failure\n"
            "RestartSec=100ms\n"
        ),
        sdctl.ACTIVATE_SERVICE_UNIT: (
            "[Unit]\n"
            "Description=KF-199 Option C final single-instance activation controller\n"
            f"After={sdctl.IPC_SOCKET_UNIT}\n\n"
            "[Service]\n"
            "Type=oneshot\n"
            f"TimeoutStartSec={activate_timeout_s}s\n"
            "TimeoutStopSec=2s\n"
            "KillMode=control-group\n"
            f"User={uid}\n"
            f"Group={gid}\n"
            f"ExecStart={sys.executable} {ctl} --mode activate-oneshot {common_args} --activate-config {activate_cfg}\n"
        ),
        sdctl.RECOVERY_SERVICE_UNIT: (
            "[Unit]\n"
            "Description=KF-199 Option C final independent oneshot recovery controller\n"
            f"After={sdctl.IPC_SOCKET_UNIT}\n\n"
            "[Service]\n"
            "Type=oneshot\n"
            "TimeoutStartSec=30s\n"
            "TimeoutStopSec=2s\n"
            "KillMode=control-group\n"
            f"User={uid}\n"
            f"Group={gid}\n"
            f"ExecStart={sys.executable} {ctl} --mode recover-oneshot {common_args}\n"
        ),
        sdctl.RECOVERY_TIMER_UNIT: (
            "[Unit]\n"
            "Description=KF-199 Option C final recovery timer\n\n"
            "[Timer]\n"
            "OnActiveSec=30s\n"
            f"Unit={sdctl.RECOVERY_SERVICE_UNIT}\n"
        ),
    }


def _install_units(units: dict[str, str]) -> None:
    for name, content in units.items():
        tmp = EXP_ROOT / name
        tmp.write_text(content, encoding="utf-8")
        _run("install", "-m", "0644", str(tmp), str(RUNTIME_UNIT_DIR / name))
    _run("systemctl", "daemon-reload")


def _reset_sandbox_state(
    state_root: Path,
    releases_root: Path,
    maint_root: Path,
    *,
    accepted_version: str = "1.0.0",
) -> None:
    """Reset state files cleanly between isolated test cases and reset unit failed counters."""
    for unit in (sdctl.ACTIVATE_SERVICE_UNIT, sdctl.RECOVERY_SERVICE_UNIT, sdctl.IPC_SERVICE_UNIT):
        _run("systemctl", "stop", unit, check=False)
        _run("systemctl", "reset-failed", unit, check=False)
    for f in (
        state_root / proto.BUSINESS_TX_FILE,
        state_root / proto.BUSINESS_AUTH_FILE,
        state_root / ".slow-stop-delay",
        state_root / ".force-recovery",
        state_root / ".crash-version-1.0.0",
        state_root / ".crash-version-1.1.0",
        state_root / ".crash-version-1.2.0",
    ):
        f.unlink(missing_ok=True)
    proto.init_accepted_state(state_root, releases_root, version=accepted_version)
    _run("systemctl", "start", sdctl.IPC_SOCKET_UNIT)
    _run("systemctl", "start", sdctl.IPC_SERVICE_UNIT)


def _journal_excerpt(units: list[str], since_epoch: int, max_lines: int = 40) -> list[str]:
    cmd = ["journalctl", "--no-pager", f"--since=@{since_epoch}", "-n", str(max_lines)]
    for u in units:
        cmd.extend(["-u", u])
    out = _run(*cmd, check=False).stdout
    return [_sanitize_text(line) for line in out.splitlines() if line.strip()]


def run_suite() -> tuple[dict[str, Any], int]:
    run_started_epoch = int(time.time())
    host_env = _collect_host_env()

    # Clean start
    subprocess.run(["bash", str(CLEANUP_SH)], check=True, capture_output=True, text=True)

    maint_root = EXP_ROOT / "maint"
    state_root = EXP_ROOT / "state"
    releases_root = EXP_ROOT / "releases"
    run_root = EXP_ROOT / "run"
    backup_dir = EXP_ROOT / "backups"
    for d in (EXP_ROOT, maint_root, state_root, releases_root, run_root, backup_dir):
        d.mkdir(parents=True, exist_ok=True)
    os.chmod(EXP_ROOT, 0o755)
    os.chmod(maint_root, 0o700)
    os.chmod(state_root, 0o700)
    os.chmod(releases_root, 0o755)
    os.chmod(run_root, 0o755)
    os.chmod(backup_dir, 0o700)

    slots: dict[str, tuple[Path, str]] = {}
    for ver in ("1.0.0", "1.1.0", "1.2.0", "1.3.0"):
        slots[ver] = sdctl.write_final_slot_script(releases_root, ver)

    socket_path = run_root / "ha-ota.sock"
    launch_log = EXP_ROOT / "launches.jsonl"
    audit_log = EXP_ROOT / "lock-audit.jsonl"
    activate_cfg = EXP_ROOT / "activate-cfg.json"
    sdctl.set_audit_log(audit_log)

    units = _build_units(
        maint_root=maint_root,
        state_root=state_root,
        releases_root=releases_root,
        socket_path=socket_path,
        launch_log=launch_log,
        backup_dir=backup_dir,
        audit_log=audit_log,
        activate_cfg=activate_cfg,
        activate_timeout_s=5,
    )
    _install_units(units)
    sanitized_units = {name: _sanitize_text(body) for name, body in units.items()}

    cases: list[dict[str, Any]] = []
    rogue_procs: list[subprocess.Popen[bytes]] = []
    pre_cleanup_units = ""
    pre_cleanup_files: list[str] = []
    journal_lines: list[str] = []

    try:
        # ==================================================================
        # SYS-F01: Frozen old activator terminated by systemd cgroup -> zero interference with tx2
        # ==================================================================
        try:
            _reset_sandbox_state(state_root, releases_root, maint_root, accepted_version="1.0.0")
            _wait_ipc_health(socket_path, "1.0.0")
            pid_file_f01 = EXP_ROOT / "f01-act.pid"
            ready_f01 = EXP_ROOT / "f01-act.ready"
            for f in (pid_file_f01, ready_f01):
                f.unlink(missing_ok=True)
            activate_cfg.write_text(
                json.dumps(
                    {
                        "transaction_id": "tx-f01-old",
                        "candidate_version": "1.1.0",
                        "candidate_sha256": slots["1.1.0"][1],
                        "manifest_sha256": _h("f01-m1"),
                        "authorization_sha256": _h("f01-a1"),
                        "pid_file": str(pid_file_f01),
                        "ready_file": str(ready_f01),
                        "stall_before_restart": True,
                    }
                ),
                encoding="utf-8",
            )
            act1_proc = subprocess.Popen(_sudo_cmd("systemctl", "start", sdctl.ACTIVATE_SERVICE_UNIT))
            _wait_file(ready_f01)
            old_act_pid = int(pid_file_f01.read_text(encoding="utf-8").strip())
            # Freeze old activator with real SIGSTOP BEFORE it can call controlled_service_restart!
            os.kill(old_act_pid, signal.SIGSTOP)
            # Stop activate unit -> systemd KillMode=control-group SIGKILLs the SIGSTOP-frozen process!
            _run("systemctl", "stop", sdctl.ACTIVATE_SERVICE_UNIT, check=False)
            act1_proc.wait(timeout=10)
            old_alive_after_stop = proto.process_is_alive(old_act_pid)
            act1_state = _systemctl_show(sdctl.ACTIVATE_SERVICE_UNIT, "ActiveState", "Result")

            # Run independent recovery unit to clear tx1 cleanly
            (state_root / ".force-recovery").write_text("1\n", encoding="utf-8")
            _run("systemctl", "start", sdctl.RECOVERY_SERVICE_UNIT)
            (state_root / ".force-recovery").unlink(missing_ok=True)
            assert proto.readonly_inspect_state(state_root)["trial"] is None

            # Launch tx2 (1.2.0) via activate unit -> commits cleanly with zero interference!
            activate_cfg.write_text(
                json.dumps(
                    {
                        "transaction_id": "tx-f01-new-tx2",
                        "candidate_version": "1.2.0",
                        "candidate_sha256": slots["1.2.0"][1],
                        "manifest_sha256": _h("f01-m2"),
                        "authorization_sha256": _h("f01-a2"),
                    }
                ),
                encoding="utf-8",
            )
            _run("systemctl", "start", sdctl.ACTIVATE_SERVICE_UNIT)
            h_f01_tx2 = _wait_ipc_health(socket_path, "1.2.0")
            snap_f01 = proto.readonly_inspect_state(state_root)
            passed = (
                not old_alive_after_stop
                and snap_f01["accepted"]["version"] == "1.2.0"
                and snap_f01["trial"] is None
                and h_f01_tx2["version"] == "1.2.0"
            )
            cases.append(
                {
                    "case": "SYS-F01_frozen_old_activator_killed_by_cgroup_no_tx2_interference",
                    "status": "PASS" if passed else "FAIL",
                    "old_activator_pid": old_act_pid,
                    "old_activator_alive_after_cgroup_cleanup": old_alive_after_stop,
                    "old_activate_unit_state": act1_state,
                    "tx2_committed_version": snap_f01["accepted"]["version"],
                    "tx2_ipc_pid": h_f01_tx2["pid"],
                }
            )
        except Exception as exc:
            cases.append({"case": "SYS-F01_frozen_old_activator_killed_by_cgroup_no_tx2_interference", "status": "FAIL", "error": str(exc)})

        # ==================================================================
        # SYS-F02: In-flight submitted restart job drains before tx2 ticket issuance allowed
        # ==================================================================
        try:
            _reset_sandbox_state(state_root, releases_root, maint_root, accepted_version="1.0.0")
            _wait_ipc_health(socket_path, "1.0.0")
            (state_root / ".slow-stop-delay").write_text("1.5\n", encoding="utf-8")
            restart_bg = subprocess.Popen(_sudo_cmd("systemctl", "restart", sdctl.IPC_SERVICE_UNIT))
            time.sleep(0.35)
            blocked_code = None
            blocked_details: dict[str, Any] = {}
            try:
                sdctl.issue_trial_systemd_guarded(
                    maint_root, state_root, releases_root,
                    transaction_id="tx-f02-blocked", candidate_version="1.1.0",
                    candidate_expected_sha256=slots["1.1.0"][1],
                    manifest_sha256=_h("f02-m"), authorization_sha256=_h("f02-a"),
                )
            except proto.OptionCError as err:
                blocked_code = err.code
                blocked_details = err.details
            trial_while_busy = proto.readonly_inspect_state(state_root)["trial"]
            assert restart_bg.wait(timeout=15) == 0
            (state_root / ".slow-stop-delay").unlink(missing_ok=True)
            _wait_ipc_health(socket_path, "1.0.0")

            # After old restart job completes, tx2 issuance succeeds!
            issued_after = sdctl.issue_trial_systemd_guarded(
                maint_root, state_root, releases_root,
                transaction_id="tx-f02-after-drain", candidate_version="1.1.0",
                candidate_expected_sha256=slots["1.1.0"][1],
                manifest_sha256=_h("f02-m-ok"), authorization_sha256=_h("f02-a-ok"),
            )
            blocking_jobs = blocked_details.get("blocking_jobs", [])
            passed = (
                blocked_code == "updater_service_switch_in_progress"
                and trial_while_busy is None
                and len(blocking_jobs) >= 1
                and issued_after["trial"]["transaction_id"] == "tx-f02-after-drain"
            )
            cases.append(
                {
                    "case": "SYS-F02_inflight_restart_job_blocks_tx2_until_drained",
                    "status": "PASS" if passed else "FAIL",
                    "blocked_error": blocked_code,
                    "observed_blocking_jobs": blocking_jobs,
                    "observed_ipc_state": blocked_details.get("unit_states", {}).get(sdctl.IPC_SERVICE_UNIT),
                    "issuance_after_drain_tx_id": issued_after["trial"]["transaction_id"],
                }
            )
        except Exception as exc:
            cases.append({"case": "SYS-F02_inflight_restart_job_blocks_tx2_until_drained", "status": "FAIL", "error": str(exc)})

        # ==================================================================
        # SYS-F03: Immediate new transaction after normal & abnormal old activator exits
        # ==================================================================
        try:
            _reset_sandbox_state(state_root, releases_root, maint_root, accepted_version="1.0.0")
            _wait_ipc_health(socket_path, "1.0.0")
            # (a) Normal exit without commit -> recovery clears -> immediate tx2 succeeds
            activate_cfg.write_text(
                json.dumps(
                    {
                        "transaction_id": "tx-f03-normal-exit",
                        "candidate_version": "1.1.0",
                        "candidate_sha256": slots["1.1.0"][1],
                        "manifest_sha256": _h("f03-m1"),
                        "authorization_sha256": _h("f03-a1"),
                        "skip_commit": True,
                    }
                ),
                encoding="utf-8",
            )
            _run("systemctl", "start", sdctl.ACTIVATE_SERVICE_UNIT)
            (state_root / ".force-recovery").write_text("1\n", encoding="utf-8")
            _run("systemctl", "start", sdctl.RECOVERY_SERVICE_UNIT)
            (state_root / ".force-recovery").unlink(missing_ok=True)

            # Immediately trigger tx2 (1.2.0) with abnormal crash-after-issue exit (rc=17)
            activate_cfg.write_text(
                json.dumps(
                    {
                        "transaction_id": "tx-f03-abnormal-exit",
                        "candidate_version": "1.2.0",
                        "candidate_sha256": slots["1.2.0"][1],
                        "manifest_sha256": _h("f03-m2"),
                        "authorization_sha256": _h("f03-a2"),
                        "crash_after_issue": True,
                    }
                ),
                encoding="utf-8",
            )
            abn = _run("systemctl", "start", sdctl.ACTIVATE_SERVICE_UNIT, check=False)
            abn_state = _systemctl_show(sdctl.ACTIVATE_SERVICE_UNIT, "ActiveState", "Result")
            (state_root / ".force-recovery").write_text("1\n", encoding="utf-8")
            _run("systemctl", "start", sdctl.RECOVERY_SERVICE_UNIT)
            (state_root / ".force-recovery").unlink(missing_ok=True)
            _run("systemctl", "reset-failed", sdctl.ACTIVATE_SERVICE_UNIT, check=False)

            # Immediately launch & commit tx3 (1.3.0) right after abnormal exit!
            activate_cfg.write_text(
                json.dumps(
                    {
                        "transaction_id": "tx-f03-tx3-commit",
                        "candidate_version": "1.3.0",
                        "candidate_sha256": slots["1.3.0"][1],
                        "manifest_sha256": _h("f03-m3"),
                        "authorization_sha256": _h("f03-a3"),
                    }
                ),
                encoding="utf-8",
            )
            _run("systemctl", "start", sdctl.ACTIVATE_SERVICE_UNIT)
            h_f03 = _wait_ipc_health(socket_path, "1.3.0")
            snap_f03 = proto.readonly_inspect_state(state_root)
            passed = (
                abn.returncode != 0
                and snap_f03["accepted"]["version"] == "1.3.0"
                and snap_f03["trial"] is None
                and h_f03["version"] == "1.3.0"
            )
            cases.append(
                {
                    "case": "SYS-F03_immediate_new_tx_after_normal_and_abnormal_activator_exit",
                    "status": "PASS" if passed else "FAIL",
                    "abnormal_activator_rc": abn.returncode,
                    "abnormal_unit_state": abn_state,
                    "immediate_tx3_committed_version": snap_f03["accepted"]["version"],
                    "tx3_ipc_pid": h_f03["pid"],
                }
            )
        except Exception as exc:
            cases.append({"case": "SYS-F03_immediate_new_tx_after_normal_and_abnormal_activator_exit", "status": "FAIL", "error": str(exc)})

        # ==================================================================
        # SYS-F04: Concurrent activate & recovery + recovery succeeds while activate is wedged on maint lock!
        # ==================================================================
        try:
            _reset_sandbox_state(state_root, releases_root, maint_root, accepted_version="1.0.0")
            _wait_ipc_health(socket_path, "1.0.0")
            # Part A: Concurrent activate (with dwell before commit) vs forced recovery -> no deadlock, single clean outcome
            activate_cfg.write_text(
                json.dumps(
                    {
                        "transaction_id": "tx-f04-concurrent",
                        "candidate_version": "1.1.0",
                        "candidate_sha256": slots["1.1.0"][1],
                        "manifest_sha256": _h("f04-m1"),
                        "authorization_sha256": _h("f04-a1"),
                        "dwell_before_commit_s": 0.6,
                    }
                ),
                encoding="utf-8",
            )
            (state_root / ".force-recovery").write_text("1\n", encoding="utf-8")
            p_act = subprocess.Popen(_sudo_cmd("systemctl", "start", sdctl.ACTIVATE_SERVICE_UNIT))
            time.sleep(0.35)
            p_rec = subprocess.Popen(_sudo_cmd("systemctl", "start", sdctl.RECOVERY_SERVICE_UNIT))
            rc_act = p_act.wait(timeout=15)
            rc_rec = p_rec.wait(timeout=15)
            (state_root / ".force-recovery").unlink(missing_ok=True)
            snap_a = proto.readonly_inspect_state(state_root)
            h_a = _wait_ipc_health(socket_path, snap_a["accepted"]["version"])

            # Part B: Wedge activate unit holding .maintenance.lock while trial 1.2.0 is active ->
            # independent recovery unit MUST roll back rapidly WITHOUT being blocked by activate or .maintenance.lock!
            _reset_sandbox_state(state_root, releases_root, maint_root, accepted_version="1.0.0")
            _wait_ipc_health(socket_path, "1.0.0")
            sdctl.issue_trial_systemd_guarded(
                maint_root, state_root, releases_root,
                transaction_id="tx-f04-wedged-act", candidate_version="1.2.0",
                candidate_expected_sha256=slots["1.2.0"][1],
                manifest_sha256=_h("f04-m2"), authorization_sha256=_h("f04-a2"),
            )
            _run("systemctl", "restart", sdctl.IPC_SERVICE_UNIT)
            _wait_ipc_health(socket_path, "1.2.0")

            ready_f04 = EXP_ROOT / "f04-wedged.ready"
            ready_f04.unlink(missing_ok=True)
            activate_cfg.write_text(
                json.dumps({"hold_maint_lock_and_stall": True, "ready_file": str(ready_f04)}),
                encoding="utf-8",
            )
            wedged_act = subprocess.Popen(_sudo_cmd("systemctl", "start", sdctl.ACTIVATE_SERVICE_UNIT))
            _wait_file(ready_f04)
            # Confirm activate unit IS actively wedged and holding .maintenance.lock!
            act_busy_state = _systemctl_show(sdctl.ACTIVATE_SERVICE_UNIT, "ActiveState")
            maint_busy = False
            try:
                with proto.maintenance_lock(maint_root, timeout_s=0.05):
                    pass
            except proto.LockBusyError:
                maint_busy = True

            # Trigger independent recovery unit WHILE activate is wedged on .maintenance.lock!
            (state_root / ".force-recovery").write_text("1\n", encoding="utf-8")
            t0 = time.monotonic()
            _run("systemctl", "start", sdctl.RECOVERY_SERVICE_UNIT)
            rec_elapsed = round(time.monotonic() - t0, 3)
            (state_root / ".force-recovery").unlink(missing_ok=True)
            snap_b = proto.readonly_inspect_state(state_root)
            h_b = _wait_ipc_health(socket_path, "1.0.0")

            # Cleanly stop the wedged activate unit
            _run("systemctl", "stop", sdctl.ACTIVATE_SERVICE_UNIT, check=False)
            wedged_act.wait(timeout=10)
            _run("systemctl", "reset-failed", sdctl.ACTIVATE_SERVICE_UNIT, check=False)

            passed = (
                snap_a["trial"] is None
                and h_a["version"] == snap_a["accepted"]["version"]
                and act_busy_state.get("ActiveState") == "activating"
                and maint_busy
                and snap_b["trial"] is None
                and snap_b["accepted"]["version"] == "1.0.0"
                and h_b["version"] == "1.0.0"
            )
            cases.append(
                {
                    "case": "SYS-F04_activate_recovery_concurrency_and_wedged_activator_independence",
                    "status": "PASS" if passed else "FAIL",
                    "concurrent_activate_rc": rc_act,
                    "concurrent_recovery_rc": rc_rec,
                    "concurrent_settled_accepted": snap_a["accepted"]["version"],
                    "wedged_activate_state_during_recovery": act_busy_state.get("ActiveState"),
                    "maint_lock_held_by_wedged_activate": maint_busy,
                    "recovery_elapsed_while_activate_wedged_s": rec_elapsed,
                    "post_recovery_accepted": snap_b["accepted"]["version"],
                }
            )
        except Exception as exc:
            cases.append({"case": "SYS-F04_activate_recovery_concurrency_and_wedged_activator_independence", "status": "FAIL", "error": str(exc)})

        # ==================================================================
        # SYS-F05: Continuous single maintenance_lock admission (no gap, no flock self-deadlock)
        # ==================================================================
        try:
            _reset_sandbox_state(state_root, releases_root, maint_root, accepted_version="1.0.0")
            _wait_ipc_health(socket_path, "1.0.0")
            lock_trace: list[str] = []
            racer_result: dict[str, Any] = {}

            def _competing_business_write() -> None:
                # Start slightly after issue_trial_systemd_guarded acquires maintenance_lock
                time.sleep(0.08)
                t_start = time.monotonic()
                try:
                    proto.register_business_upgrade(
                        maint_root, state_root, releases_root,
                        self_slot_path=slots["1.0.0"][0], self_version="1.0.0",
                        component="manager", target_version="2.0.0",
                        business_auth_id="AUTH-F05-RACER",
                        channel="cli", cli_explicit_host_call=True,
                    )
                    racer_result["ok"] = True
                except proto.OptionCError as err:
                    racer_result["ok"] = False
                    racer_result["error"] = err.code
                racer_result["elapsed_s"] = round(time.monotonic() - t_start, 3)

            racer = threading.Thread(target=_competing_business_write)
            racer.start()
            sdctl.issue_trial_systemd_guarded(
                maint_root, state_root, releases_root,
                transaction_id="tx-f05-continuous", candidate_version="1.1.0",
                candidate_expected_sha256=slots["1.1.0"][1],
                manifest_sha256=_h("f05-m"), authorization_sha256=_h("f05-a"),
                hold_between_check_and_write_s=0.25,
                lock_trace=lock_trace,
            )
            racer.join(timeout=5.0)
            expected_trace = [
                "acquire:maintenance_lock",
                "systemd_check:start",
                "systemd_check:ok",
                "acquire:state_dir_lock",
                "write_ticket:ok",
                "release:state_dir_lock",
                "release:maintenance_lock",
            ]
            passed = (
                lock_trace == expected_trace
                and racer_result.get("ok") is False
                and racer_result.get("error") == "updater_trial_readonly_active"
                and racer_result.get("elapsed_s", 0) >= 0.15
            )
            cases.append(
                {
                    "case": "SYS-F05_continuous_maintenance_lock_no_gap_no_self_deadlock",
                    "status": "PASS" if passed else "FAIL",
                    "lock_trace": lock_trace,
                    "maint_lock_acquisitions": lock_trace.count("acquire:maintenance_lock"),
                    "racer_result": racer_result,
                }
            )
        except Exception as exc:
            cases.append({"case": "SYS-F05_continuous_maintenance_lock_no_gap_no_self_deadlock", "status": "FAIL", "error": str(exc)})

        # ==================================================================
        # SYS-F06: systemd query failure / timeout / malformed output -> strict Fail-Closed
        # ==================================================================
        try:
            _reset_sandbox_state(state_root, releases_root, maint_root, accepted_version="1.0.0")
            _wait_ipc_health(socket_path, "1.0.0")
            f06_errors: dict[str, str] = {}

            def _runner_rc1(cmd: list[str], timeout_s: float) -> subprocess.CompletedProcess[str]:
                return subprocess.CompletedProcess(cmd, 1, stdout="", stderr="Failed to connect to bus")

            def _runner_timeout(cmd: list[str], timeout_s: float) -> subprocess.CompletedProcess[str]:
                raise subprocess.TimeoutExpired(cmd, timeout_s)

            def _runner_malformed(cmd: list[str], timeout_s: float) -> subprocess.CompletedProcess[str]:
                return subprocess.CompletedProcess(cmd, 0, stdout="NOT_A_JOB_ID garbage\n", stderr="")

            def _runner_bad_show(cmd: list[str], timeout_s: float) -> subprocess.CompletedProcess[str]:
                if "list-jobs" in cmd:
                    return subprocess.CompletedProcess(cmd, 0, stdout="", stderr="")
                return subprocess.CompletedProcess(cmd, 0, stdout="ActiveState=active\nBROKEN_LINE_NO_EQUALS\n", stderr="")

            for label, runner_fn, expected_err in (
                ("list_jobs_rc1", _runner_rc1, "updater_systemd_query_failed"),
                ("list_jobs_timeout", _runner_timeout, "updater_systemd_query_timeout"),
                ("list_jobs_malformed", _runner_malformed, "updater_systemd_query_malformed"),
                ("show_malformed", _runner_bad_show, "updater_systemd_query_malformed"),
            ):
                try:
                    sdctl.issue_trial_systemd_guarded(
                        maint_root, state_root, releases_root,
                        transaction_id=f"tx-f06-{label}", candidate_version="1.1.0",
                        candidate_expected_sha256=slots["1.1.0"][1],
                        manifest_sha256=_h(f"f06-m-{label}"), authorization_sha256=_h(f"f06-a-{label}"),
                        query_runner=runner_fn,
                    )
                    f06_errors[label] = "UNEXPECTED_SUCCESS"
                except proto.OptionCError as err:
                    f06_errors[label] = err.code
                assert proto.readonly_inspect_state(state_root)["trial"] is None

            passed = (
                f06_errors == {
                    "list_jobs_rc1": "updater_systemd_query_failed",
                    "list_jobs_timeout": "updater_systemd_query_timeout",
                    "list_jobs_malformed": "updater_systemd_query_malformed",
                    "show_malformed": "updater_systemd_query_malformed",
                }
                and proto.readonly_inspect_state(state_root)["trial"] is None
            )
            cases.append(
                {
                    "case": "SYS-F06_systemd_query_error_timeout_malformed_fail_closed",
                    "status": "PASS" if passed else "FAIL",
                    "fail_closed_errors": f06_errors,
                    "trial_created_count": 0 if proto.readonly_inspect_state(state_root)["trial"] is None else 1,
                }
            )
        except Exception as exc:
            cases.append({"case": "SYS-F06_systemd_query_error_timeout_malformed_fail_closed", "status": "FAIL", "error": str(exc)})

        # ==================================================================
        # SYS-F07: MainPID & listener admission + ZERO systemctl inside state_dir_lock proof
        # ==================================================================
        try:
            audit_log.unlink(missing_ok=True)
            _reset_sandbox_state(state_root, releases_root, maint_root, accepted_version="1.0.0")
            h_f07 = _wait_ipc_health(socket_path, "1.0.0")
            main_pid_1 = int(_systemctl_show(sdctl.IPC_SERVICE_UNIT, "MainPID")["MainPID"])
            assert main_pid_1 == h_f07["pid"]

            # 1) Official MainPID accepts write
            w_ok = proto.ipc_call(
                socket_path, {"operation": "submit_manager_upgrade", "authorization_id": "AUTH-F07-OFFICIAL"}
            )
            # 2) Rogue same-version same-SHA256 process on alternate socket -> rejected
            rogue_sock = run_root / "rogue-f07.sock"
            rogue_p = subprocess.Popen(
                [
                    sys.executable, str(slots["1.0.0"][0]),
                    "--maint-root", str(maint_root), "--state-root", str(state_root),
                    "--releases-root", str(releases_root), "--socket-path", str(rogue_sock),
                    "--launch-log", str(launch_log), "--backup-dir", str(backup_dir),
                    "--audit-log", str(audit_log), "--version", "1.0.0", "--rogue-bind",
                ],
                stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
            )
            rogue_procs.append(rogue_p)
            deadline = time.monotonic() + 5.0
            while not rogue_sock.exists() and time.monotonic() < deadline:
                time.sleep(0.05)
            time.sleep(0.05)
            w_rogue = proto.ipc_call(
                rogue_sock, {"operation": "submit_manager_upgrade", "authorization_id": "AUTH-F07-ROGUE"}
            )
            # 3) Service switches MainPID -> new PID accepted, rogue still rejected; stop -> MainPID=0 rejected
            _run("systemctl", "restart", sdctl.IPC_SERVICE_UNIT)
            h_f07_2 = _wait_ipc_health(socket_path, "1.0.0")
            main_pid_2 = int(_systemctl_show(sdctl.IPC_SERVICE_UNIT, "MainPID")["MainPID"])
            w_rogue_after_switch = proto.ipc_call(
                rogue_sock, {"operation": "submit_manager_upgrade", "authorization_id": "AUTH-F07-ROGUE-2"}
            )
            _run("systemctl", "stop", sdctl.IPC_SERVICE_UNIT)
            main_pid_stopped = int(_systemctl_show(sdctl.IPC_SERVICE_UNIT, "MainPID")["MainPID"])
            w_rogue_stopped = proto.ipc_call(
                rogue_sock, {"operation": "submit_manager_upgrade", "authorization_id": "AUTH-F07-ROGUE-3"}
            )

            # Inspect lock-audit.jsonl: prove ZERO systemctl executions while state_dir_lock_held == True!
            audit_rows = [json.loads(l) for l in audit_log.read_text(encoding="utf-8").splitlines() if l.strip()]
            lock_entries = sum(1 for r in audit_rows if r["event"] == "state_dir_lock_enter")
            systemctl_calls = [r for r in audit_rows if r["event"] == "exec_systemctl"]
            systemctl_inside_lock = [r for r in systemctl_calls if r.get("state_dir_lock_held") is True]
            forbidden_events = [r for r in audit_rows if r["event"] == "forbidden_systemctl_inside_state_dir_lock"]

            passed = (
                w_ok.get("accepted") is True
                and w_rogue.get("accepted") is False and w_rogue.get("code") == "updater_ipc_not_official_instance"
                and main_pid_2 != main_pid_1 and main_pid_2 == h_f07_2["pid"]
                and w_rogue_after_switch.get("code") == "updater_ipc_not_official_instance"
                and main_pid_stopped == 0
                and w_rogue_stopped.get("code") == "updater_ipc_not_official_instance"
                and lock_entries >= 1
                and len(systemctl_calls) >= 3
                and len(systemctl_inside_lock) == 0
                and len(forbidden_events) == 0
            )
            cases.append(
                {
                    "case": "SYS-F07_mainpid_listener_admission_and_zero_systemctl_in_state_dir_lock",
                    "status": "PASS" if passed else "FAIL",
                    "official_mainpid_initial": main_pid_1,
                    "official_mainpid_after_restart": main_pid_2,
                    "official_write_accepted": w_ok.get("accepted"),
                    "rogue_same_version_error": w_rogue.get("code"),
                    "rogue_after_switch_error": w_rogue_after_switch.get("code"),
                    "rogue_after_stop_error": w_rogue_stopped.get("code"),
                    "audit_state_dir_lock_entries": lock_entries,
                    "audit_total_systemctl_calls": len(systemctl_calls),
                    "audit_systemctl_calls_inside_state_dir_lock": len(systemctl_inside_lock),
                }
            )
        except Exception as exc:
            cases.append({"case": "SYS-F07_mainpid_listener_admission_and_zero_systemctl_in_state_dir_lock", "status": "FAIL", "error": str(exc)})

        # ==================================================================
        # SYS-F08: Calibrated StartLimitBurst (NOT disabled!) — positive + negative dual verification
        # ==================================================================
        try:
            # Re-install IPC unit to guarantee fresh 30s StartLimit window for SYS-F08!
            _run("systemctl", "stop", sdctl.IPC_SERVICE_UNIT, check=False)
            _run("systemctl", "reset-failed", sdctl.IPC_SERVICE_UNIT, check=False)
            _install_units(units)
            _reset_sandbox_state(state_root, releases_root, maint_root, accepted_version="1.0.0")
            _wait_ipc_health(socket_path, "1.0.0")

            limit_props = _systemctl_show(
                sdctl.IPC_SERVICE_UNIT, "StartLimitIntervalUSec", "StartLimitBurst", "Restart"
            )
            # Positive side: normal start -> trial 1.1.0 crashes -> auto-restart/recovery back to 1.0.0 -> NO start-limit-hit!
            (state_root / ".crash-version-1.1.0").write_text("1\n", encoding="utf-8")
            sdctl.issue_trial_systemd_guarded(
                maint_root, state_root, releases_root,
                transaction_id="tx-f08-crash-trial", candidate_version="1.1.0",
                candidate_expected_sha256=slots["1.1.0"][1],
                manifest_sha256=_h("f08-m"), authorization_sha256=_h("f08-a"),
            )
            _run("systemctl", "restart", sdctl.IPC_SERVICE_UNIT)
            # Candidate 1.1.0 exits 42 -> Restart=on-failure brings back 1.0.0 automatically!
            h_pos = _wait_ipc_health(socket_path, "1.0.0", timeout_s=6.0)
            (state_root / ".crash-version-1.1.0").unlink(missing_ok=True)
            (state_root / ".force-recovery").write_text("1\n", encoding="utf-8")
            _run("systemctl", "start", sdctl.RECOVERY_SERVICE_UNIT)
            (state_root / ".force-recovery").unlink(missing_ok=True)
            pos_props = _systemctl_show(sdctl.IPC_SERVICE_UNIT, "ActiveState", "SubState", "Result", "NRestarts")
            snap_pos = proto.readonly_inspect_state(state_root)

            # Negative side: inject infinite crash loop on accepted 1.0.0 -> MUST hit systemd rate limit!
            before_neg_state = (state_root / proto.STATE_FILE).read_bytes()
            neg_since = int(time.time())
            (state_root / ".crash-version-1.0.0").write_text("1\n", encoding="utf-8")
            _run("systemctl", "restart", sdctl.IPC_SERVICE_UNIT, check=False)
            neg_deadline = time.monotonic() + 10.0
            neg_props: dict[str, str] = {}
            neg_journal: list[str] = []
            rate_limited = False
            while time.monotonic() < neg_deadline:
                neg_props = _systemctl_show(sdctl.IPC_SERVICE_UNIT, "ActiveState", "SubState", "Result", "NRestarts")
                if neg_props.get("ActiveState") == "failed" and neg_props.get("SubState") == "failed":
                    neg_journal = _journal_excerpt([sdctl.IPC_SERVICE_UNIT], since_epoch=neg_since - 1, max_lines=30)
                    if any("Start request repeated too quickly" in line for line in neg_journal) or neg_props.get("Result") == "start-limit-hit":
                        rate_limited = True
                        break
                time.sleep(0.15)
            # Also confirm an immediate start attempt while rate-limited is blocked with start-limit-hit
            blocked_start = _run("systemctl", "start", sdctl.IPC_SERVICE_UNIT, check=False)
            post_blocked_props = _systemctl_show(sdctl.IPC_SERVICE_UNIT, "ActiveState", "SubState", "Result", "NRestarts")
            (state_root / ".crash-version-1.0.0").unlink(missing_ok=True)
            after_neg_state = (state_root / proto.STATE_FILE).read_bytes()

            passed = (
                limit_props.get("StartLimitIntervalUSec") == "30s"
                and limit_props.get("StartLimitBurst") == "6"
                and pos_props.get("ActiveState") == "active"
                and pos_props.get("SubState") == "running"
                and pos_props.get("Result") != "start-limit-hit"
                and snap_pos["accepted"]["version"] == "1.0.0"
                and snap_pos["trial"] is None
                and h_pos["version"] == "1.0.0"
                and rate_limited
                and blocked_start.returncode != 0
                and neg_props.get("ActiveState") == "failed"
                and after_neg_state == before_neg_state
            )
            cases.append(
                {
                    "case": "SYS-F08_calibrated_start_limit_positive_rollback_and_negative_crash_loop",
                    "status": "PASS" if passed else "FAIL",
                    "configured_limits": limit_props,
                    "positive_trial_fail_rollback_state": pos_props,
                    "negative_crash_loop_state": neg_props,
                    "rate_limit_journal_hit": rate_limited,
                    "rate_limit_journal_lines": [l for l in neg_journal if "Start request repeated too quickly" in l or "Failed with result" in l],
                    "immediate_follow_up_start_rc": blocked_start.returncode,
                    "post_blocked_start_state": post_blocked_props,
                    "state_file_unchanged_after_crash_loop": after_neg_state == before_neg_state,
                }
            )
        except Exception as exc:
            cases.append({"case": "SYS-F08_calibrated_start_limit_positive_rollback_and_negative_crash_loop", "status": "FAIL", "error": str(exc)})

        # ==================================================================
        # SYS-F09: Sustained business write load during late-request/switch window -> 0 side effects
        # ==================================================================
        try:
            _run("systemctl", "stop", sdctl.IPC_SERVICE_UNIT, check=False)
            _run("systemctl", "reset-failed", sdctl.IPC_SERVICE_UNIT, check=False)
            _install_units(units)
            _reset_sandbox_state(state_root, releases_root, maint_root, accepted_version="1.0.0")
            _wait_ipc_health(socket_path, "1.0.0")

            biz_data = state_root / proto.BUSINESS_DATA_FILE
            biz_tx = state_root / proto.BUSINESS_TX_FILE
            biz_auth = state_root / proto.BUSINESS_AUTH_FILE
            bkp_file = backup_dir / "backup-f09.dat"
            biz_data.write_text('{"nodes":4,"history_rows":256}\n', encoding="utf-8")
            biz_tx.write_text('{"status":"IDLE"}\n', encoding="utf-8")
            biz_auth.write_text('{"consumed":[]}\n', encoding="utf-8")
            bkp_file.write_bytes(b"f09-backup-immutable-payload\n")
            for f in (biz_data, biz_tx, biz_auth, bkp_file):
                os.chmod(f, 0o600)
            monitored = [biz_data, biz_tx, biz_auth, backup_dir]
            snap_before = _snapshot_files(monitored)

            # Issue trial 1.1.0 FIRST so disk trial is present throughout the entire write-load window
            sdctl.issue_trial_systemd_guarded(
                maint_root, state_root, releases_root,
                transaction_id="tx-f09-load", candidate_version="1.1.0",
                candidate_expected_sha256=slots["1.1.0"][1],
                manifest_sha256=_h("f09-m"), authorization_sha256=_h("f09-a"),
            )

            stop_load = threading.Event()
            load_stats: dict[str, Any] = {"attempts": 0, "accepted": 0, "rejected": 0, "conn_errors": 0, "codes": {}}

            def _write_load_loop() -> None:
                ops = ("submit_manager_upgrade", "submit_broker_upgrade", "submit_ha_upgrade", "delete_backup")
                idx = 0
                while not stop_load.is_set():
                    op = ops[idx % len(ops)]
                    idx += 1
                    load_stats["attempts"] += 1
                    try:
                        r = proto.ipc_call(
                            socket_path,
                            {"operation": op, "authorization_id": f"AUTH-F09-{idx}", "name": "backup-f09.dat"},
                            timeout_s=0.5,
                        )
                        if r.get("accepted") is True:
                            load_stats["accepted"] += 1
                        else:
                            load_stats["rejected"] += 1
                            code = str(r.get("code"))
                            load_stats["codes"][code] = load_stats["codes"].get(code, 0) + 1
                    except Exception:
                        load_stats["conn_errors"] += 1
                    time.sleep(0.03)

            loader = threading.Thread(target=_write_load_loop)
            loader.start()
            try:
                # Start candidate 1.1.0 under sustained write load
                _run("systemctl", "restart", sdctl.IPC_SERVICE_UNIT)
                _wait_ipc_health(socket_path, "1.1.0")
                time.sleep(0.35)
                # Revoke & switch back to 1.0.0 (keep trial until load stops so every request is inside trial/switch window)
                with sdctl.audited_state_dir_lock(state_root) as dir_fd:
                    rec = proto.read_state_record(dir_fd)
                    now = int(time.monotonic())
                    proto.atomic_write_json(
                        state_root, dir_fd, proto.STATE_FILE,
                        {**rec, "trial": {**rec["trial"], "remaining_attempts": 0, "deadline_monotonic": max(1, now - 1)}},
                    )
                _run("systemctl", "restart", sdctl.IPC_SERVICE_UNIT)
                _wait_ipc_health(socket_path, "1.0.0")
                time.sleep(0.35)
            finally:
                stop_load.set()
                loader.join(timeout=5.0)

            snap_after = _snapshot_files(monitored)
            # Now cleanly clear trial via recovery unit
            (state_root / ".force-recovery").write_text("1\n", encoding="utf-8")
            _run("systemctl", "start", sdctl.RECOVERY_SERVICE_UNIT)
            (state_root / ".force-recovery").unlink(missing_ok=True)

            passed = (
                load_stats["attempts"] >= 20
                and load_stats["accepted"] == 0
                and load_stats["rejected"] >= 10
                and snap_after == snap_before
            )
            cases.append(
                {
                    "case": "SYS-F09_sustained_business_writes_during_switch_window_zero_side_effects",
                    "status": "PASS" if passed else "FAIL",
                    "load_stats": load_stats,
                    "hashes_before": snap_before,
                    "hashes_after": snap_after,
                    "mutated_files_count": 0 if snap_after == snap_before else -1,
                }
            )
        except Exception as exc:
            cases.append({"case": "SYS-F09_sustained_business_writes_during_switch_window_zero_side_effects", "status": "FAIL", "error": str(exc)})

        # Capture pre-cleanup inventory & journalctl evidence
        pre_cleanup_units = subprocess.run(
            ["systemctl", "list-units", "--all", "--no-legend", f"{PREFIX}-*"],
            capture_output=True, text=True, check=False,
        ).stdout.strip()
        pre_cleanup_files = sorted(str(p.name) for p in RUNTIME_UNIT_DIR.glob(f"{PREFIX}-*"))
        journal_lines = _journal_excerpt(
            [sdctl.IPC_SERVICE_UNIT, sdctl.ACTIVATE_SERVICE_UNIT, sdctl.RECOVERY_SERVICE_UNIT],
            since_epoch=run_started_epoch - 1,
            max_lines=45,
        )
    finally:
        for rp in rogue_procs:
            if rp.poll() is None:
                rp.terminate()
                try:
                    rp.wait(timeout=2.0)
                except subprocess.TimeoutExpired:
                    rp.kill()
                    rp.wait(timeout=2.0)
        cleanup = subprocess.run(["bash", str(CLEANUP_SH)], check=False, capture_output=True, text=True)
        post_cleanup_units = subprocess.run(
            ["systemctl", "list-units", "--all", "--no-legend", f"{PREFIX}-*"],
            capture_output=True, text=True, check=False,
        ).stdout.strip()
        post_cleanup_unit_files = sorted(str(p.name) for p in RUNTIME_UNIT_DIR.glob(f"{PREFIX}-*"))
        cleanup_ok = (
            cleanup.returncode == 0
            and not post_cleanup_units
            and len(post_cleanup_unit_files) == 0
            and not EXP_ROOT.exists()
        )
        cleanup_verification = {
            "pre_cleanup_units": pre_cleanup_units.splitlines(),
            "pre_cleanup_runtime_unit_files": pre_cleanup_files,
            "cleanup_rc": cleanup.returncode,
            "cleanup_stdout": cleanup.stdout.strip(),
            "post_cleanup_units": post_cleanup_units,
            "post_cleanup_runtime_unit_files": post_cleanup_unit_files,
            "exp_tmp_removed": not EXP_ROOT.exists(),
            "cleanup_ok": cleanup_ok,
        }

    status_counts: dict[str, int] = {}
    for c in cases:
        st = str(c["status"])
        status_counts[st] = status_counts.get(st, 0) + 1
    all_pass = len(cases) == 9 and status_counts.get("PASS", 0) == 9 and cleanup_verification["cleanup_ok"]

    script_hashes = {
        "systemd_control.py": proto.sha256_file(HERE / "systemd_control.py"),
        "run_systemd_final.py": proto.sha256_file(HERE / "run_systemd_final.py"),
        "cleanup_systemd_exp.sh": proto.sha256_file(CLEANUP_SH),
        "frozen_option_c_prototype.py": proto.sha256_file(EXP_PARENT / "option_c_prototype.py"),
    }

    evidence = {
        "schema": "gh.n3w-t1-kf199-option-c-systemd-final/1",
        "mode": "FEASIBILITY_ONLY",
        "overall_status": "PASS" if all_pass else "FAIL",
        "total_cases": len(cases),
        "status_counts": status_counts,
        "host_environment": host_env,
        "script_sha256": script_hashes,
        "temporary_unit_definitions_sanitized": sanitized_units,
        "cases": cases,
        "journalctl_excerpt_sanitized": journal_lines,
        "cleanup_verification": cleanup_verification,
    }
    return evidence, (0 if all_pass else 1)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Final-round real systemd verification (SYS-F01 ~ SYS-F09).")
    parser.add_argument("--write-evidence", action="store_true", help="Write sanitized raw evidence JSON to FINAL_EVIDENCE.json.")
    args = parser.parse_args(argv)
    evidence, rc = run_suite()
    rendered = json.dumps(evidence, indent=2, sort_keys=True, ensure_ascii=False)
    if args.write_evidence:
        EVIDENCE_OUT.write_text(rendered + "\n", encoding="utf-8")
    print(rendered)
    return rc


if __name__ == "__main__":
    raise SystemExit(main())
