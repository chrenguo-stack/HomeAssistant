#!/usr/bin/env python3
"""Final-round real systemd control plane for KF-199 Option C (SYS-F01 ~ SYS-F09).

Strictly preserves V3.1 Option C minimalism:
- Reuses frozen option_c_prototype.py (3 derived states, 2 lock classes ONLY).
- Zero product code edits, zero 3rd lock, zero long-held controller lock, zero DB.
- Single continuous maintenance_lock hold for systemd job/unit check + ticket issuance
  (zero flock self-deadlock, zero gap between check and write).
- Zero external systemctl calls inside state_dir_lock (enforced and audit-logged!).
- Three lines of defense:
  1. Single-instance Type=oneshot activate unit (KillMode=control-group, TimeoutStartSec)
     + independent Type=oneshot recovery unit (never blocked by activate or maint lock).
  2. Strict fail-closed systemd list-jobs / unit-state drain check before ticket issuance.
  3. Unified controlled_service_restart entrypoint bound to tx_id & unit cgroup.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import signal
import socket
import subprocess
import sys
import time
from collections.abc import Callable
from contextlib import contextmanager
from pathlib import Path
from typing import Any

EXP_PARENT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(EXP_PARENT))
import option_c_prototype as proto  # noqa: E402

PREFIX = "n3w-kf199-exp"
IPC_SOCKET_UNIT = f"{PREFIX}-ipc.socket"
IPC_SERVICE_UNIT = f"{PREFIX}-ipc.service"
ACTIVATE_SERVICE_UNIT = f"{PREFIX}-activate.service"
RECOVERY_SERVICE_UNIT = f"{PREFIX}-recovery.service"
RECOVERY_TIMER_UNIT = f"{PREFIX}-recovery.timer"

# Process-local guard proving ZERO systemctl invocations occur while holding state_dir_lock.
_IN_STATE_DIR_LOCK = False
_AUDIT_LOG_PATH: Path | None = None

_JOB_ID_RE = re.compile(r"^[0-9]+$")
_VALID_JOB_TYPES = frozenset({"start", "stop", "restart", "reload", "try-restart", "reload-or-restart", "verify-active", "nop"})
_VALID_JOB_STATES = frozenset({"running", "waiting"})


def set_audit_log(path: Path | None) -> None:
    global _AUDIT_LOG_PATH
    _AUDIT_LOG_PATH = path


def _audit_event(event: str, **fields: Any) -> None:
    if _AUDIT_LOG_PATH is None:
        return
    entry = {
        "event": event,
        "pid": os.getpid(),
        "ts_monotonic": round(time.monotonic(), 6),
        "state_dir_lock_held": _IN_STATE_DIR_LOCK,
        **fields,
    }
    line = (json.dumps(entry, sort_keys=True, separators=(",", ":")) + "\n").encode("utf-8")
    fd = os.open(_AUDIT_LOG_PATH, os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o644)
    try:
        os.write(fd, line)
    finally:
        os.close(fd)


@contextmanager
def audited_state_dir_lock(
    state_root: Path,
    *,
    timeout_s: float = 2.0,
    trace: list[str] | None = None,
):
    """Wrapper around frozen proto.state_dir_lock that enforces & logs zero systemctl inside lock."""
    global _IN_STATE_DIR_LOCK
    with proto.state_dir_lock(state_root, timeout_s=timeout_s, trace=trace) as dir_fd:
        _IN_STATE_DIR_LOCK = True
        _audit_event("state_dir_lock_enter")
        try:
            yield dir_fd
        finally:
            _audit_event("state_dir_lock_exit")
            _IN_STATE_DIR_LOCK = False


def _sudo_prefix(cmd: list[str]) -> list[str]:
    return cmd if os.geteuid() == 0 else ["sudo", *cmd]


def run_systemctl(
    args: list[str],
    *,
    timeout_s: float = 5.0,
    need_sudo: bool = False,
    query_runner: Callable[[list[str], float], subprocess.CompletedProcess[str]] | None = None,
) -> subprocess.CompletedProcess[str]:
    """Centralized audited systemctl executor; HARD-FAILS if invoked inside state_dir_lock!"""
    if _IN_STATE_DIR_LOCK:
        _audit_event("forbidden_systemctl_inside_state_dir_lock", cmd=args)
        raise proto.OptionCError("forbidden_systemctl_inside_state_dir_lock")
    full_cmd = _sudo_prefix(["systemctl", *args]) if need_sudo else ["systemctl", *args]
    _audit_event("exec_systemctl", cmd=args)
    if query_runner is not None:
        return query_runner(full_cmd, timeout_s)
    return subprocess.run(
        full_cmd,
        capture_output=True,
        text=True,
        timeout=timeout_s,
        check=False,
    )


def parse_list_jobs_strict(stdout: str) -> list[dict[str, str]]:
    """Fail-closed parser for `systemctl list-jobs --no-legend --no-pager`."""
    jobs: list[dict[str, str]] = []
    for raw_line in stdout.splitlines():
        line = raw_line.strip()
        if not line:
            continue
        parts = line.split()
        if len(parts) < 4:
            raise proto.OptionCError("updater_systemd_query_malformed", details={"line": line})
        job_id, unit, job_type, job_state = parts[0], parts[1], parts[2], parts[3]
        if (
            _JOB_ID_RE.fullmatch(job_id) is None
            or "." not in unit
            or job_type not in _VALID_JOB_TYPES
            or job_state not in _VALID_JOB_STATES
        ):
            raise proto.OptionCError("updater_systemd_query_malformed", details={"line": line})
        jobs.append({"job_id": job_id, "unit": unit, "type": job_type, "state": job_state})
    return jobs


def parse_systemctl_show_strict(stdout: str, required_keys: tuple[str, ...]) -> dict[str, str]:
    """Fail-closed parser for `systemctl show -p ...`."""
    props: dict[str, str] = {}
    for raw_line in stdout.splitlines():
        line = raw_line.strip()
        if not line:
            continue
        if "=" not in line:
            raise proto.OptionCError("updater_systemd_query_malformed", details={"line": line})
        k, v = line.split("=", 1)
        if not k or k in props:
            raise proto.OptionCError("updater_systemd_query_malformed", details={"line": line})
        props[k] = v
    missing = [k for k in required_keys if k not in props or not props[k]]
    if missing:
        raise proto.OptionCError("updater_systemd_query_malformed", details={"missing_keys": missing})
    return props


def query_systemd_switch_state(
    *,
    allow_self_activate_unit: bool = False,
    timeout_s: float = 5.0,
    query_runner: Callable[[list[str], float], subprocess.CompletedProcess[str]] | None = None,
) -> dict[str, Any]:
    """Defense Layer 2: Fail-closed systemd job-queue & unit-state check (NEVER inside state_dir_lock)."""
    try:
        jobs_proc = run_systemctl(
            ["list-jobs", "--no-legend", "--no-pager"],
            timeout_s=timeout_s,
            query_runner=query_runner,
        )
    except subprocess.TimeoutExpired as exc:
        raise proto.OptionCError("updater_systemd_query_timeout", details={"query": "list-jobs"}) from exc
    except OSError as exc:
        raise proto.OptionCError("updater_systemd_query_failed", details={"query": "list-jobs", "err": str(exc)}) from exc
    if jobs_proc.returncode != 0:
        raise proto.OptionCError(
            "updater_systemd_query_failed",
            details={"query": "list-jobs", "rc": jobs_proc.returncode, "stderr": jobs_proc.stderr.strip()[:200]},
        )
    all_jobs = parse_list_jobs_strict(jobs_proc.stdout)
    watched_units = {IPC_SERVICE_UNIT, RECOVERY_SERVICE_UNIT}
    if not allow_self_activate_unit:
        watched_units.add(ACTIVATE_SERVICE_UNIT)
    blocking_jobs = [j for j in all_jobs if j["unit"] in watched_units]

    try:
        ipc_proc = run_systemctl(
            ["show", "-p", "ActiveState", "-p", "SubState", "-p", "MainPID", IPC_SERVICE_UNIT],
            timeout_s=timeout_s,
            query_runner=query_runner,
        )
    except subprocess.TimeoutExpired as exc:
        raise proto.OptionCError("updater_systemd_query_timeout", details={"query": "show-ipc"}) from exc
    except OSError as exc:
        raise proto.OptionCError("updater_systemd_query_failed", details={"query": "show-ipc"}) from exc
    if ipc_proc.returncode != 0:
        raise proto.OptionCError(
            "updater_systemd_query_failed",
            details={"query": "show-ipc", "rc": ipc_proc.returncode},
        )
    ipc_props = parse_systemctl_show_strict(ipc_proc.stdout, ("ActiveState", "SubState", "MainPID"))

    # Also check recovery unit and (when external) activate unit are not transitional
    extra_units = [RECOVERY_SERVICE_UNIT] + ([] if allow_self_activate_unit else [ACTIVATE_SERVICE_UNIT])
    unit_states: dict[str, dict[str, str]] = {IPC_SERVICE_UNIT: ipc_props}
    for unit in extra_units:
        try:
            u_proc = run_systemctl(
                ["show", "-p", "ActiveState", "-p", "SubState", unit],
                timeout_s=timeout_s,
                query_runner=query_runner,
            )
        except subprocess.TimeoutExpired as exc:
            raise proto.OptionCError("updater_systemd_query_timeout", details={"query": f"show-{unit}"}) from exc
        except OSError as exc:
            raise proto.OptionCError("updater_systemd_query_failed", details={"query": f"show-{unit}"}) from exc
        if u_proc.returncode != 0:
            raise proto.OptionCError(
                "updater_systemd_query_failed",
                details={"query": f"show-{unit}", "rc": u_proc.returncode},
            )
        unit_states[unit] = parse_systemctl_show_strict(u_proc.stdout, ("ActiveState", "SubState"))

    ipc_busy = ipc_props["ActiveState"] not in ("active", "inactive", "failed") or ipc_props["SubState"] not in (
        "running",
        "dead",
        "failed",
    )
    other_busy = any(
        unit_states[u]["ActiveState"] in ("activating", "deactivating", "reloading") for u in extra_units
    )
    if blocking_jobs or ipc_busy or other_busy:
        raise proto.OptionCError(
            "updater_service_switch_in_progress",
            details={
                "blocking_jobs": blocking_jobs,
                "unit_states": unit_states,
            },
        )
    return {"blocking_jobs": blocking_jobs, "unit_states": unit_states}


def issue_trial_systemd_guarded(
    maint_root: Path,
    state_root: Path,
    releases_root: Path,
    *,
    transaction_id: str,
    candidate_version: str,
    candidate_expected_sha256: str,
    manifest_sha256: str,
    authorization_sha256: str,
    ttl_seconds: int = 60,
    allow_self_activate_unit: bool = False,
    hold_between_check_and_write_s: float = 0.0,
    lock_trace: list[str] | None = None,
    query_runner: Callable[[list[str], float], subprocess.CompletedProcess[str]] | None = None,
) -> dict[str, Any]:
    """SYS-F05/F06: Single continuous maintenance_lock hold covering BOTH systemd check and ticket write!

    - Acquires maintenance_lock ONCE (no flock self-deadlock!).
    - Runs systemd list-jobs/show check BEFORE acquiring state_dir_lock (zero systemctl inside state_dir_lock!).
    - While STILL holding the same maintenance_lock (zero gap!), acquires state_dir_lock and writes ticket.
    """
    proto._check_sha256(candidate_expected_sha256, "updater_candidate_digest_invalid")
    proto._check_sha256(manifest_sha256, "updater_manifest_digest_invalid")
    proto._check_sha256(authorization_sha256, "updater_authorization_digest_invalid")
    cand_slot = {
        "version": candidate_version,
        "slot": candidate_version,
        "pyz_sha256": candidate_expected_sha256,
    }
    proto.verify_slot_file(releases_root, cand_slot)

    with proto.maintenance_lock(maint_root, trace=lock_trace):
        if lock_trace is not None:
            lock_trace.append("systemd_check:start")
        query_systemd_switch_state(
            allow_self_activate_unit=allow_self_activate_unit,
            query_runner=query_runner,
        )
        if lock_trace is not None:
            lock_trace.append("systemd_check:ok")
        if hold_between_check_and_write_s > 0:
            time.sleep(hold_between_check_and_write_s)

        with audited_state_dir_lock(state_root, trace=lock_trace) as dir_fd:
            record = proto.read_state_record(dir_fd)
            if proto.derive_state(record) != proto.STATE_NORMAL:
                raise proto.OptionCError("updater_trial_already_active")
            if proto._has_active_business_tx(dir_fd):
                raise proto.OptionCError("business_upgrade_active")
            if proto.parse_version(candidate_version) <= proto.parse_version(record["highest_accepted_version"]):
                raise proto.OptionCError("updater_release_replay_or_downgrade")
            if authorization_sha256 in record["consumed_authorizations"]:
                raise proto.OptionCError("updater_authorization_replayed")

            proto.verify_slot_file(releases_root, record["accepted"])
            proto.verify_slot_file(releases_root, cand_slot)

            now = int(time.monotonic())
            boot = proto.current_boot_sha256()
            new_record = {
                "schema": proto.STATE_SCHEMA,
                "accepted": record["accepted"],
                "highest_accepted_version": candidate_version,
                "consumed_authorizations": [*record["consumed_authorizations"], authorization_sha256],
                "trial": {
                    "transaction_id": transaction_id,
                    "candidate": cand_slot,
                    "manifest_sha256": manifest_sha256,
                    "authorization_sha256": authorization_sha256,
                    "boot_sha256": boot,
                    "deadline_monotonic": now + ttl_seconds,
                    "remaining_attempts": 1,
                },
            }
            proto.validate_state_record(new_record)
            proto.atomic_write_json(state_root, dir_fd, proto.STATE_FILE, new_record)
            if lock_trace is not None:
                lock_trace.append("write_ticket:ok")
            return new_record


def current_process_cgroup() -> str:
    try:
        return Path("/proc/self/cgroup").read_text(encoding="utf-8").strip()
    except OSError:
        return ""


def controlled_service_restart(
    state_root: Path,
    *,
    caller_role: str,
    expected_tx_id: str,
    require_unit_cgroup: bool = True,
) -> dict[str, Any]:
    """Defense Layer 3: Unified controlled service switch entrypoint (no bypass systemctl restart)."""
    if caller_role not in ("activate", "recovery"):
        raise proto.OptionCError("updater_switch_caller_role_invalid")
    expected_unit = ACTIVATE_SERVICE_UNIT if caller_role == "activate" else RECOVERY_SERVICE_UNIT
    cgroup = current_process_cgroup()
    if require_unit_cgroup and not cgroup.endswith(f"/{expected_unit}"):
        raise proto.OptionCError(
            "updater_switch_bypass_rejected",
            details={"expected_unit": expected_unit, "actual_cgroup": cgroup},
        )

    # Short state_dir_lock check BEFORE invoking systemctl (NEVER hold lock across systemctl!)
    with audited_state_dir_lock(state_root) as dir_fd:
        rec = proto.read_state_record(dir_fd)
        trial = rec["trial"]
        if trial is None or trial["transaction_id"] != expected_tx_id:
            return {
                "restarted": False,
                "reason": "stale_tx_before_switch",
                "expected_tx_id": expected_tx_id,
                "current_tx_id": trial["transaction_id"] if trial else None,
            }
        if caller_role == "activate" and trial["remaining_attempts"] != 1:
            return {"restarted": False, "reason": "activate_ticket_already_consumed"}
        if caller_role == "recovery" and trial["remaining_attempts"] != 0:
            return {"restarted": False, "reason": "recovery_ticket_not_revoked"}

    # Execute systemctl restart strictly OUTSIDE state_dir_lock!
    res = run_systemctl(["restart", IPC_SERVICE_UNIT], timeout_s=20.0, need_sudo=True)
    if res.returncode != 0:
        raise proto.OptionCError(
            "updater_controlled_restart_failed",
            details={"rc": res.returncode, "stderr": res.stderr.strip()[:200]},
        )
    return {"restarted": True, "caller_role": caller_role, "tx_id": expected_tx_id}


def check_systemd_ipc_admission_lockfree_systemctl(
    maint_root: Path,
    state_root: Path,
    releases_root: Path,
    socket_path: Path,
    *,
    self_slot_path: Path,
    self_version: str,
    backup_dir: Path | None = None,
    write_action: Callable[[int], dict[str, Any]],
) -> dict[str, Any]:
    """SYS-F07: Real systemd MainPID + listener admission with ZERO systemctl calls inside state_dir_lock!

    1. OUTSIDE locks: query real `systemctl show -p MainPID --value` and verify MainPID == self PID,
       /proc/<pid>/fd/3 matches systemd-owned socket inode, and /proc/self/cgroup matches IPC unit.
    2. INSIDE ordered_locks (maintenance_lock -> audited_state_dir_lock): purely local fast checks
       only (disk state, trial is None, accepted binary SHA256, dir_fsync barrier, local /proc/self
       cgroup + fd/3 + start_time_ticks re-check — ZERO subprocesses!), then execute write_action!
    """
    self_pid = os.getpid()
    # Step 1 (OUTSIDE locks): real systemd MainPID check
    show_res = run_systemctl(["show", "-p", "MainPID", "--value", IPC_SERVICE_UNIT], timeout_s=5.0)
    if show_res.returncode != 0:
        raise proto.OptionCError("updater_ipc_not_official_instance")
    main_pid_str = show_res.stdout.strip()
    if not main_pid_str.isdigit() or int(main_pid_str) != self_pid:
        raise proto.OptionCError("updater_ipc_not_official_instance")

    pre_ticks, _ = proto._read_proc_stat_and_cmdline(self_pid)
    if not current_process_cgroup().endswith(f"/{IPC_SERVICE_UNIT}"):
        raise proto.OptionCError("updater_ipc_not_official_instance")
    try:
        fd3_target = os.readlink(f"/proc/{self_pid}/fd/3")
    except OSError as exc:
        raise proto.OptionCError("updater_ipc_not_official_instance") from exc
    if not (fd3_target.startswith("socket:[") and fd3_target.endswith("]")):
        raise proto.OptionCError("updater_ipc_not_official_instance")
    fd3_inode = fd3_target[len("socket:[") : -1]

    # Step 2 (INSIDE ordered_locks): purely local non-blocking verification (ZERO systemctl!)
    with proto.maintenance_lock(maint_root):
        with audited_state_dir_lock(state_root) as dir_fd:
            proto.check_realtime_write_admission(
                state_root,
                releases_root,
                self_slot_path=self_slot_path,
                self_version=self_version,
                channel="cli",
                cli_explicit_host_call=True,
                dir_fd=dir_fd,
            )
            # Local fast /proc re-check (no external commands!)
            live_ticks, _ = proto._read_proc_stat_and_cmdline(self_pid)
            if live_ticks != pre_ticks or not current_process_cgroup().endswith(f"/{IPC_SERVICE_UNIT}"):
                raise proto.OptionCError("updater_ipc_not_official_instance")
            live_id = proto.inspect_process_identity(
                self_pid,
                expected_slot_path=self_slot_path,
                expected_slot_sha256=proto.sha256_file(self_slot_path.resolve(strict=True)),
                expected_socket_path=socket_path,
            )
            if live_id.socket_inode != fd3_inode:
                raise proto.OptionCError("updater_ipc_not_official_instance")
            return write_action(dir_fd)


def _wait_ipc_ready(socket_path: Path, expected_ver: str, timeout_s: float = 5.0) -> dict[str, Any]:
    deadline = time.monotonic() + timeout_s
    while time.monotonic() < deadline:
        try:
            resp = proto.ipc_call(socket_path, {"operation": "health"}, timeout_s=1.0)
            if resp.get("accepted") is True and resp.get("version") == expected_ver:
                return resp
        except Exception:
            pass
        time.sleep(0.05)
    raise proto.OptionCError("updater_ipc_health_timeout")


def _run_activate_oneshot(args: argparse.Namespace) -> int:
    """Defense Layer 1: Single-instance Type=oneshot activation controller unit entrypoint."""
    cfg_path: Path = args.activate_config
    cfg = json.loads(cfg_path.read_text(encoding="utf-8"))
    pid_file = cfg.get("pid_file")
    if pid_file:
        Path(pid_file).write_text(f"{os.getpid()}\n", encoding="utf-8")

    # Optional wedged-maint-lock simulation (SYS-F04): hold .maintenance.lock and stall until systemd kills cgroup
    if cfg.get("hold_maint_lock_and_stall"):
        with proto.maintenance_lock(args.maint_root):
            if cfg.get("ready_file"):
                Path(cfg["ready_file"]).write_text(f"locked:{os.getpid()}\n", encoding="utf-8")
            while True:
                time.sleep(0.5)

    # Step 1: Issue trial under single continuous maintenance_lock (allow self activate unit)
    issue_trial_systemd_guarded(
        args.maint_root,
        args.state_root,
        args.releases_root,
        transaction_id=cfg["transaction_id"],
        candidate_version=cfg["candidate_version"],
        candidate_expected_sha256=cfg["candidate_sha256"],
        manifest_sha256=cfg["manifest_sha256"],
        authorization_sha256=cfg["authorization_sha256"],
        ttl_seconds=int(cfg.get("ttl_seconds", 60)),
        allow_self_activate_unit=True,
    )

    if cfg.get("ready_file"):
        Path(cfg["ready_file"]).write_text(f"issued:{os.getpid()}\n", encoding="utf-8")

    # Optional crash-after-issue (SYS-F03 abnormal exit test)
    if cfg.get("crash_after_issue"):
        return 17

    # Optional pause before controlled restart (SYS-F01 frozen activator test)
    if cfg.get("stall_before_restart"):
        while True:
            time.sleep(0.5)

    # Step 2: Controlled service restart (Defense Layer 3)
    sw = controlled_service_restart(
        args.state_root,
        caller_role="activate",
        expected_tx_id=cfg["transaction_id"],
        require_unit_cgroup=True,
    )
    if not sw.get("restarted"):
        return 3

    # Step 3: Verify candidate health & identity outside lock
    health = _wait_ipc_ready(args.socket_path, cfg["candidate_version"], timeout_s=5.0)
    cand_pid = int(health["pid"])
    cand_slot = args.releases_root / cfg["candidate_version"] / "updater_slot.py"
    ident = proto.inspect_process_identity(
        cand_pid,
        expected_slot_path=cand_slot,
        expected_slot_sha256=cfg["candidate_sha256"],
        expected_socket_path=args.socket_path,
    )

    if cfg.get("dwell_before_commit_s", 0) > 0:
        time.sleep(float(cfg["dwell_before_commit_s"]))

    if cfg.get("skip_commit"):
        return 0

    # Step 4: Commit trial under short state_dir_lock
    proto.commit_trial(
        args.state_root,
        args.releases_root,
        transaction_id=cfg["transaction_id"],
        verified_identity=ident,
        socket_path=args.socket_path,
    )
    return 0


def _run_recovery_oneshot(args: argparse.Namespace) -> int:
    """Independent Type=oneshot recovery controller (NEVER acquires .maintenance.lock!)."""
    force = (args.state_root / ".force-recovery").exists()
    # Step 1: Under short state_dir_lock, revoke remaining_attempts=0, tighten deadline, KEEP trial
    with audited_state_dir_lock(args.state_root) as dir_fd:
        rec = proto.read_state_record(dir_fd)
        now = int(time.monotonic())
        boot = proto.current_boot_sha256()
        if proto.derive_state(rec) == proto.STATE_NORMAL:
            os.fsync(dir_fd)
            return 0
        trial = rec["trial"]
        assert trial is not None
        expired = (trial["boot_sha256"] != boot) or (now >= trial["deadline_monotonic"])
        if not force and not expired:
            return 0
        target_tx_id = trial["transaction_id"]
        accepted = rec["accepted"]
        accepted_path = proto.verify_slot_file(args.releases_root, accepted)
        updated = {
            **rec,
            "trial": {
                **trial,
                "remaining_attempts": 0,
                "deadline_monotonic": min(trial["deadline_monotonic"], max(1, now - 1)) if force else trial["deadline_monotonic"],
            },
        }
        proto.atomic_write_json(args.state_root, dir_fd, proto.STATE_FILE, updated)

    # Step 2: Outside lock, check if accepted is already healthy; otherwise controlled restart
    already_healthy = False
    try:
        h = proto.ipc_call(args.socket_path, {"operation": "health"}, timeout_s=1.0)
        if h.get("accepted") is True and h.get("version") == accepted["version"]:
            main_res = run_systemctl(["show", "-p", "MainPID", "--value", IPC_SERVICE_UNIT], timeout_s=5.0)
            if main_res.returncode == 0 and main_res.stdout.strip().isdigit() and int(main_res.stdout.strip()) == int(h["pid"]):
                already_healthy = True
    except Exception:
        already_healthy = False

    if not already_healthy:
        sw = controlled_service_restart(
            args.state_root,
            caller_role="recovery",
            expected_tx_id=target_tx_id,
            require_unit_cgroup=True,
        )
        if not sw.get("restarted"):
            return 0

    # Step 3: Verify accepted identity + health outside lock
    h_acc = _wait_ipc_ready(args.socket_path, accepted["version"], timeout_s=5.0)
    acc_pid = int(h_acc["pid"])
    acc_id = proto.inspect_process_identity(
        acc_pid,
        expected_slot_path=accepted_path,
        expected_slot_sha256=accepted["pyz_sha256"],
        expected_socket_path=args.socket_path,
    )

    # Step 4: Under short state_dir_lock, re-verify tx & accepted identity, then clear trial
    with audited_state_dir_lock(args.state_root) as dir_fd:
        latest = proto.read_state_record(dir_fd)
        if proto.derive_state(latest) == proto.STATE_NORMAL:
            os.fsync(dir_fd)
            return 0
        lt = latest["trial"]
        assert lt is not None
        if lt["transaction_id"] != target_tx_id or lt["remaining_attempts"] != 0:
            return 0
        recheck = proto.inspect_process_identity(
            acc_id.pid,
            expected_slot_path=accepted_path,
            expected_slot_sha256=accepted["pyz_sha256"],
            expected_socket_path=args.socket_path,
        )
        if recheck.start_time_ticks != acc_id.start_time_ticks or recheck.socket_inode != acc_id.socket_inode:
            return 4
        cleared = {**latest, "trial": None}
        proto.validate_state_record(cleared)
        proto.atomic_write_json(args.state_root, dir_fd, proto.STATE_FILE, cleared)
    return 0


def _run_launch_ipc(args: argparse.Namespace) -> int:
    if os.environ.get("LISTEN_PID") != str(os.getpid()) or os.environ.get("LISTEN_FDS") != "1":
        print("ha_ota_ipc_socket_activation_required", file=sys.stderr)
        return 2
    decision = proto.consume_for_ipc_launch(args.state_root, args.releases_root)
    slot = decision["slot"]
    slot_path = Path(decision["slot_path"]).resolve(strict=True)
    os.set_inheritable(3, True)
    cmd = [
        sys.executable,
        str(slot_path),
        "--maint-root", str(args.maint_root),
        "--state-root", str(args.state_root),
        "--releases-root", str(args.releases_root),
        "--socket-path", str(args.socket_path),
        "--launch-log", str(args.launch_log),
        "--backup-dir", str(args.backup_dir),
        "--version", slot["version"],
    ]
    if args.audit_log is not None:
        cmd.extend(["--audit-log", str(args.audit_log)])
    if decision["trial_tx_id"] is not None:
        cmd.extend(["--trial-tx-id", decision["trial_tx_id"]])
    os.execv(sys.executable, cmd)
    return 1


def write_final_slot_script(releases_root: Path, version: str) -> tuple[Path, str]:
    """Generate minimal socket-activated slot binary with lock-audited write admission."""
    slot_dir = releases_root / version
    slot_dir.mkdir(parents=True, exist_ok=True)
    os.chmod(slot_dir, 0o755)
    slot_path = slot_dir / "updater_slot.py"
    sd_dir = Path(__file__).resolve().parent
    parent_dir = sd_dir.parent
    code = f'''#!/usr/bin/env python3
from __future__ import annotations
import argparse, json, os, signal, socket, sys, time
from pathlib import Path
sys.path.insert(0, {str(parent_dir)!r})
sys.path.insert(0, {str(sd_dir)!r})
import option_c_prototype as proto
import systemd_control as sdctl

def _append_log(path: Path, entry: dict) -> None:
    line = (json.dumps(entry, sort_keys=True, separators=(",", ":")) + "\\n").encode("utf-8")
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o644)
    try:
        os.write(fd, line)
    finally:
        os.close(fd)

def main() -> int:
    p = argparse.ArgumentParser()
    p.add_argument("--maint-root", type=Path, required=True)
    p.add_argument("--state-root", type=Path, required=True)
    p.add_argument("--releases-root", type=Path, required=True)
    p.add_argument("--socket-path", type=Path, required=True)
    p.add_argument("--launch-log", type=Path, required=True)
    p.add_argument("--backup-dir", type=Path, required=True)
    p.add_argument("--audit-log", type=Path, default=None)
    p.add_argument("--version", required=True)
    p.add_argument("--trial-tx-id", default=None)
    p.add_argument("--rogue-bind", action="store_true", default=False)
    args = p.parse_args()
    if args.audit_log is not None:
        sdctl.set_audit_log(args.audit_log)
    self_path = Path(__file__).resolve(strict=True)
    _append_log(args.launch_log, {{
        "version": args.version, "pid": os.getpid(), "trial_tx_id": args.trial_tx_id, "ts": time.time(),
    }})
    # Controlled crash triggers for SYS-F08 (without tampering binary SHA256!)
    crash_ver_flag = args.state_root / f".crash-version-{{args.version}}"
    if crash_ver_flag.exists():
        return 42
    if not args.rogue_bind:
        if os.environ.get("LISTEN_PID") != str(os.getpid()) or os.environ.get("LISTEN_FDS") != "1":
            print("ha_ota_ipc_socket_activation_required", file=sys.stderr)
            return 2
        srv = socket.socket(fileno=3)
    else:
        args.socket_path.unlink(missing_ok=True)
        srv = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        srv.bind(str(args.socket_path))
        os.chmod(args.socket_path, 0o660)
        srv.listen(4)
    stop = False
    slow_stop = args.state_root / ".slow-stop-delay"
    def _on_term(_s, _f):
        nonlocal stop
        if slow_stop.exists():
            try:
                time.sleep(min(float(slow_stop.read_text().strip()), 3.0))
            except Exception:
                pass
        stop = True
    signal.signal(signal.SIGTERM, _on_term)
    srv.settimeout(0.1)
    try:
        while not stop:
            try:
                conn, _ = srv.accept()
            except TimeoutError:
                continue
            except OSError:
                if stop:
                    break
                raise
            with conn:
                conn.settimeout(1.0)
                raw = b""
                while True:
                    chunk = conn.recv(4096)
                    if not chunk:
                        break
                    raw += chunk
                try:
                    req = json.loads(raw.decode("utf-8"))
                except Exception:
                    conn.sendall(b'{{"accepted":false,"code":"invalid_json"}}\\n')
                    continue
                op = req.get("operation")
                if op in proto.READONLY_IPC_OPERATIONS:
                    snap = proto.readonly_inspect_state(args.state_root)
                    resp = {{
                        "accepted": True, "code": op, "version": args.version, "pid": os.getpid(),
                        "logical_state": snap["logical_state"], "trial_tx_id": args.trial_tx_id,
                    }}
                elif op in ("submit_manager_upgrade", "submit_broker_upgrade", "submit_ha_upgrade", "delete_backup"):
                    def _do_write(dir_fd: int) -> dict:
                        if op == "delete_backup":
                            t = args.backup_dir / str(req.get("name", "backup-f09.dat"))
                            if t.exists():
                                t.unlink()
                            return {{"accepted": True, "code": "backup_deleted", "pid": os.getpid()}}
                        comp = {{"submit_manager_upgrade": "manager", "submit_broker_upgrade": "broker", "submit_ha_upgrade": "homeassistant"}}[op]
                        auth_id = str(req.get("authorization_id", f"AUTH-{{op}}"))
                        auth_path = args.state_root / proto.BUSINESS_AUTH_FILE
                        used = json.loads(auth_path.read_text(encoding="utf-8")).get("consumed", []) if auth_path.exists() else []
                        if auth_id in used:
                            raise proto.OptionCError("business_auth_already_consumed")
                        tx = {{
                            "component": comp, "status": "QUEUED", "authorization_id": auth_id,
                            "registered_by_pid": os.getpid(), "registered_by_version": args.version,
                        }}
                        proto.atomic_write_json(args.state_root, dir_fd, proto.BUSINESS_TX_FILE, tx)
                        proto.atomic_write_json(args.state_root, dir_fd, proto.BUSINESS_AUTH_FILE, {{"consumed": [*used, auth_id]}})
                        return {{"accepted": True, "code": "registered", "pid": os.getpid(), "version": args.version}}
                    try:
                        resp = sdctl.check_systemd_ipc_admission_lockfree_systemctl(
                            args.maint_root, args.state_root, args.releases_root, args.socket_path,
                            self_slot_path=self_path, self_version=args.version,
                            backup_dir=args.backup_dir, write_action=_do_write,
                        )
                    except proto.OptionCError as err:
                        resp = {{"accepted": False, "code": err.code, "pid": os.getpid()}}
                else:
                    resp = {{"accepted": False, "code": "operation_not_allowed"}}
                conn.sendall((json.dumps(resp, sort_keys=True) + "\\n").encode("utf-8"))
    finally:
        if args.rogue_bind:
            srv.close()
            args.socket_path.unlink(missing_ok=True)
    return 0

if __name__ == "__main__":
    raise SystemExit(main())
'''
    slot_path.write_text(code, encoding="utf-8")
    os.chmod(slot_path, 0o755)
    return slot_path, proto.sha256_file(slot_path)


def main() -> int:
    p = argparse.ArgumentParser()
    p.add_argument("--mode", choices=("launch-ipc", "activate-oneshot", "recover-oneshot"), required=True)
    p.add_argument("--maint-root", type=Path, required=True)
    p.add_argument("--state-root", type=Path, required=True)
    p.add_argument("--releases-root", type=Path, required=True)
    p.add_argument("--socket-path", type=Path, required=True)
    p.add_argument("--launch-log", type=Path, required=True)
    p.add_argument("--backup-dir", type=Path, required=True)
    p.add_argument("--audit-log", type=Path, default=None)
    p.add_argument("--activate-config", type=Path, default=None)
    args = p.parse_args()
    if args.audit_log is not None:
        set_audit_log(args.audit_log)
    if args.mode == "launch-ipc":
        return _run_launch_ipc(args)
    if args.mode == "activate-oneshot":
        return _run_activate_oneshot(args)
    return _run_recovery_oneshot(args)


if __name__ == "__main__":
    raise SystemExit(main())
