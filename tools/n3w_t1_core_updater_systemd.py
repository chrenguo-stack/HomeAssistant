"""Audited systemd calls and local runtime health verification."""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

import n3w_t1_core_updater_bootstrap as launcher
import n3w_t1_core_updater_startup_contract as ledger

SLOT_COMMAND_SECONDS = 8
SLOT_BUDGET_SECONDS = 51
IPC_RESTART_SECONDS = 75
RECOVERY_WAIT_SECONDS = 300
CONTROLLER_WAIT_SECONDS = 650
_JOB_ID = re.compile(r"[0-9]+")
_UNIT_NAME = re.compile(r"[A-Za-z0-9@._:-]+\.[a-z]+")

_VALID_JOB_TYPES = frozenset({
    "start", "stop", "restart", "reload", "try-restart", "reload-or-restart", "verify-active", "nop",
})
_VALID_JOB_STATES = frozenset({"running", "waiting"})

# FIX-04 strict systemd (ActiveState, SubState) whitelists.
_TRANSITIONAL_SUBSTATES: dict[str, frozenset[str]] = {
    "activating": frozenset({
        "condition", "start-pre", "start", "start-post", "auto-restart", "auto-restart-queued",
    }),
    "deactivating": frozenset({
        "stop", "stop-watchdog", "stop-sigterm", "stop-sigkill", "stop-post",
        "final-watchdog", "final-sigterm", "final-sigkill",
    }),
    "reloading": frozenset({"reload", "reload-signal", "reload-notify"}),
}
_IPC_QUIESCENT_STATES = frozenset({("active", "running"), ("inactive", "dead"), ("failed", "failed")})
_ONESHOT_QUIESCENT_STATES = frozenset({("inactive", "dead"), ("failed", "failed")})
_ONESHOT_ACTIVE_BUSY_STATES = frozenset({("active", "running"), ("active", "exited")})

# ---------------------------------------------------------------------------
# FIX-04: Centralized audited systemctl runner & strict state validators
# ---------------------------------------------------------------------------

def run_systemctl(
    args: list[str] | tuple[str, ...],
    *,
    timeout_s: float = 5.0,
    use_sudo: bool = False,
    query_runner: Callable[[list[str], float], subprocess.CompletedProcess[str]] | None = None,
) -> subprocess.CompletedProcess[str]:
    """Centralized systemctl runner; HARD-FAILS if called while holding state_dir_lock."""
    if ledger.is_state_dir_lock_held():
        ledger._emit_audit("forbidden_systemctl_inside_state_dir_lock", cmd=list(args))
        raise ledger.BootstrapError("forbidden_systemctl_inside_state_dir_lock")
    base = ["/usr/bin/systemctl", *args]
    cmd = ["sudo", *base] if (use_sudo and os.geteuid() != 0) else base
    ledger._emit_audit("exec_systemctl", cmd=list(args))
    if query_runner is not None:
        return query_runner(cmd, timeout_s)
    return subprocess.run(
        cmd,
        capture_output=True,
        text=True,
        timeout=timeout_s,
        stdin=subprocess.DEVNULL,
        env={"PATH": "/usr/sbin:/usr/bin:/sbin:/bin", "LC_ALL": "C"},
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
            raise ledger.BootstrapError("updater_systemd_query_malformed", details={"line": line})
        job_id, unit, job_type, job_state = parts[0], parts[1], parts[2], parts[3]
        if (
            _JOB_ID.fullmatch(job_id) is None
            or _UNIT_NAME.fullmatch(unit) is None
            or job_type not in _VALID_JOB_TYPES
            or job_state not in _VALID_JOB_STATES
        ):
            raise ledger.BootstrapError("updater_systemd_query_malformed", details={"line": line})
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
            raise ledger.BootstrapError("updater_systemd_query_malformed", details={"line": line})
        key, value = line.split("=", 1)
        if not key or key in props:
            raise ledger.BootstrapError("updater_systemd_query_malformed", details={"line": line})
        props[key] = value
    missing = [key for key in required_keys if key not in props or not props[key]]
    if missing:
        raise ledger.BootstrapError("updater_systemd_query_malformed", details={"missing_keys": missing})
    return props


def validate_unit_state_strict(unit: str, props: dict[str, str], *, role: str) -> str:
    """FIX-04 strict whitelist validation of systemd (ActiveState, SubState, MainPID).

    Returns "quiescent" or "busy". Raises BootstrapError on malformed, unknown, or
    contradictory property combinations (fail-closed).
    """
    active = props["ActiveState"]
    sub = props["SubState"]
    pair = (active, sub)

    if role == "ipc":
        main_pid_raw = props.get("MainPID", "")
        if ledger._NONNEG_INT.fullmatch(main_pid_raw) is None:
            raise ledger.BootstrapError(
                "updater_systemd_query_malformed",
                details={"unit": unit, "field": "MainPID", "value": main_pid_raw},
            )
        main_pid = int(main_pid_raw)
        if pair in _IPC_QUIESCENT_STATES:
            if pair == ("active", "running") and main_pid <= 0:
                raise ledger.BootstrapError(
                    "updater_systemd_state_invalid",
                    details={"unit": unit, "active": active, "sub": sub, "main_pid": main_pid},
                )
            if pair in {("inactive", "dead"), ("failed", "failed")} and main_pid != 0:
                raise ledger.BootstrapError(
                    "updater_systemd_state_invalid",
                    details={"unit": unit, "active": active, "sub": sub, "main_pid": main_pid},
                )
            return "quiescent"
        if sub in _TRANSITIONAL_SUBSTATES.get(active, frozenset()):
            return "busy"
        raise ledger.BootstrapError(
            "updater_systemd_state_invalid",
            details={"unit": unit, "active": active, "sub": sub, "main_pid": main_pid},
        )

    if role == "oneshot":
        if pair in _ONESHOT_QUIESCENT_STATES:
            return "quiescent"
        if pair in _ONESHOT_ACTIVE_BUSY_STATES or sub in _TRANSITIONAL_SUBSTATES.get(active, frozenset()):
            return "busy"
        raise ledger.BootstrapError(
            "updater_systemd_state_invalid",
            details={"unit": unit, "active": active, "sub": sub},
        )

    raise ledger.BootstrapError("updater_systemd_state_invalid", details={"unit": unit, "role": role})


_DEFAULT_UNIT = "__default__"


def _require_controller_unit(expected_unit: str) -> None:
    """PROD-FIX-01: Enforce controller systemd unit cgroup identity before any state mutation or restart."""
    if not expected_unit or not launcher._current_process_cgroup().endswith(f"/{expected_unit}"):
        raise ledger.BootstrapError(
            "updater_controller_unit_mismatch",
            details={"expected_unit": expected_unit},
        )


def _run_systemctl_control(
    args: list[str] | tuple[str, ...],
    *,
    timeout_s: float,
    use_sudo: bool = False,
    query_runner: Callable[[list[str], float], subprocess.CompletedProcess[str]] | None = None,
    unit: str | None = None,
) -> subprocess.CompletedProcess[str]:
    """R2-01: Execute a control/inspection systemctl call and convert subprocess timeouts/errors to BootstrapError."""
    try:
        return run_systemctl(args, timeout_s=timeout_s, use_sudo=use_sudo, query_runner=query_runner)
    except subprocess.TimeoutExpired as error:
        raise ledger.BootstrapError(
            "updater_runtime_command_timeout",
            details={"cmd": list(args), "unit": unit, "timeout_s": timeout_s},
        ) from error
    except (subprocess.SubprocessError, OSError) as error:
        raise ledger.BootstrapError(
            "updater_runtime_command_failed",
            details={"cmd": list(args), "unit": unit},
        ) from error


class HostRuntime:
    """Check installed commands and live systemd socket without holding state_dir_lock across systemctl."""

    def __init__(
        self,
        *,
        ipc_unit: str = launcher.IPC_SERVICE,
        socket_unit: str = launcher.IPC_SOCKET_UNIT,
        recovery_unit: str = launcher.RECOVERY_SERVICE,
        activate_unit: str = launcher.ACTIVATE_SERVICE,
        ipc_socket: Path = launcher.IPC_SOCKET,
        manager_uid: int = launcher.MANAGER_UID,
        use_sudo: bool = False,
        verify_ipc_timeout_s: float = 10.0,
        query_runner: Callable[[list[str], float], subprocess.CompletedProcess[str]] | None = None,
    ) -> None:
        self.ipc_unit = ipc_unit
        self.socket_unit = socket_unit
        self.recovery_unit = recovery_unit
        self.activate_unit = activate_unit
        self.ipc_socket = ipc_socket
        self.manager_uid = manager_uid
        self.use_sudo = use_sudo
        self.verify_ipc_timeout_s = verify_ipc_timeout_s
        self.query_runner = query_runner

    @staticmethod
    def _run(command: tuple, *, timeout: int = SLOT_COMMAND_SECONDS, **options) -> bytes:
        try:
            result = subprocess.run(
                command, check=True, timeout=timeout, stdin=subprocess.DEVNULL,
                stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                env={"PATH": "/usr/sbin:/usr/bin:/sbin:/bin", "LC_ALL": "C"}, **options,
            )
        except (subprocess.SubprocessError, OSError) as error:
            raise ledger.BootstrapError("updater_runtime_command_failed") from error
        if len(result.stdout) > ledger._RECORD_LIMIT:
            raise ledger.BootstrapError("updater_runtime_output_invalid")
        return result.stdout.strip()

    def verify_slot(self, path: Path) -> dict:
        command = (sys.executable, "-I", str(path))
        deadline = time.monotonic() + SLOT_BUDGET_SECONDS

        def probe(argv: tuple) -> bytes:
            # Never start a guard without its full budget, never retry a guard.
            if deadline - time.monotonic() < SLOT_COMMAND_SECONDS:
                raise ledger.BootstrapError("updater_runtime_command_timeout")
            output = self._run(argv)
            if time.monotonic() >= deadline:
                raise ledger.BootstrapError("updater_runtime_command_timeout")
            return output

        for action, expected in (
            ("--manager-recovery-capability", b"MANAGER_RECOVERY_GUARD_V2"),
            ("--manager-target-acceptance-capability", b"MANAGER_TARGET_ACCEPTANCE_V1"),
        ):
            if probe((*command, action)) != expected:
                raise ledger.BootstrapError("updater_slot_capability_mismatch")
        try:
            status = json.loads(probe((*command, "--product-status")), object_pairs_hook=ledger._unique_fields)
        except (ValueError, RecursionError) as error:
            raise ledger.BootstrapError("updater_slot_business_status_invalid") from error
        if (
            not isinstance(status, dict)
            or status.get("schema") != "gh.n3w-t1-ota-status/1"
            or status.get("transaction_state_available") is not True
            or "active_component" not in status
            or status["active_component"] is not None
            or not isinstance(status.get("components"), dict)
            or status["components"].keys() != {"manager", "homeassistant", "broker"}
            or any(
                not launcher._valid_idle_component(name, component) for name, component in status["components"].items()
            )
        ):
            raise ledger.BootstrapError("updater_slot_business_status_invalid")
        for action in launcher._SLOT_GUARDS:
            probe((*command, action))
        return {
            name: {key: component[key] for key in ("transaction_status", "phase", "media_state", "recovery_required")}
            for name, component in status["components"].items()
        }

    def restart_ipc(self) -> None:
        """Restart official IPC service strictly OUTSIDE state_dir_lock (R2-01 timeout-safe)."""
        start_sock = _run_systemctl_control(
            ["start", self.socket_unit],
            timeout_s=12.0,
            use_sudo=self.use_sudo,
            query_runner=self.query_runner,
            unit=self.socket_unit,
        )
        if start_sock.returncode != 0:
            raise ledger.BootstrapError("updater_runtime_command_failed", details={"unit": self.socket_unit, "rc": start_sock.returncode})
        restart_svc = _run_systemctl_control(
            ["restart", self.ipc_unit],
            timeout_s=IPC_RESTART_SECONDS,
            use_sudo=self.use_sudo,
            query_runner=self.query_runner,
            unit=self.ipc_unit,
        )
        if restart_svc.returncode != 0:
            raise ledger.BootstrapError("updater_runtime_command_failed", details={"unit": self.ipc_unit, "rc": restart_svc.returncode})

    def trigger_recovery_unit(self) -> None:
        """PROD-FIX-01 / R2-01: Delegate recovery Steps 2-4 to independent recovery systemd unit outside locks."""
        res = _run_systemctl_control(
            ["start", self.recovery_unit],
            timeout_s=RECOVERY_WAIT_SECONDS,
            use_sudo=self.use_sudo,
            query_runner=self.query_runner,
            unit=self.recovery_unit,
        )
        if res.returncode != 0:
            raise ledger.BootstrapError(
                "updater_recovery_unit_start_failed",
                details={"unit": self.recovery_unit, "rc": res.returncode},
            )

    def ipc_has_inflight_job_or_transition(self) -> bool:
        """R2-01 (OUTSIDE locks): Return True if ipc_unit/socket_unit has pending systemd jobs or transitional state.

        Fail-closed: returns True on any query timeout/error/malformed state so recovery NEVER skips
        controlled_restart_ipc() while a late systemd job from a timed-out client could still be active.
        """
        try:
            jobs_res = _run_systemctl_control(
                ["list-jobs", "--no-legend", "--no-pager"],
                timeout_s=5.0,
                query_runner=self.query_runner,
                unit=self.ipc_unit,
            )
            if jobs_res.returncode != 0:
                return True
            jobs = parse_list_jobs_strict(jobs_res.stdout)
            if any(job["unit"] in {self.ipc_unit, self.socket_unit} for job in jobs):
                return True

            ipc_res = _run_systemctl_control(
                ["show", "-p", "ActiveState", "-p", "SubState", "-p", "MainPID", self.ipc_unit],
                timeout_s=5.0,
                query_runner=self.query_runner,
                unit=self.ipc_unit,
            )
            if ipc_res.returncode != 0:
                return True
            props = parse_systemctl_show_strict(ipc_res.stdout, ("ActiveState", "SubState", "MainPID"))
            state = validate_unit_state_strict(self.ipc_unit, props, role="ipc")
            if state != "quiescent" or (props["ActiveState"], props["SubState"]) != ("active", "running"):
                return True
            return False
        except (ledger.BootstrapError, OSError):
            return True

    def controlled_restart_ipc(
        self,
        state_root: Path,
        *,
        caller_role: str,
        expected_tx_id: str,
        expected_unit: str = _DEFAULT_UNIT,
    ) -> dict[str, Any]:
        """Unified controlled service switch entrypoint: binds tx_id, role & controller unit cgroup."""
        if caller_role not in ("activate", "recovery"):
            raise ledger.BootstrapError("updater_switch_caller_role_invalid")
        role_unit = self.activate_unit if caller_role == "activate" else self.recovery_unit
        if expected_unit == _DEFAULT_UNIT:
            effective_unit = role_unit
        else:
            effective_unit = expected_unit
            if effective_unit != role_unit:
                raise ledger.BootstrapError(
                    "updater_controller_unit_mismatch",
                    details={"expected_unit": role_unit, "got_unit": effective_unit},
                )
        _require_controller_unit(effective_unit)

        # Brief local check under state_dir_lock BEFORE systemctl (never across systemctl).
        with launcher._locked_state(state_root, timeout_s=2.0) as directory:
            rec = launcher._required_activation(directory)
            trial = rec["trial"]
            if trial is None or trial["transaction_id"] != expected_tx_id:
                return {"restarted": False, "reason": "stale_tx_before_switch"}
            if caller_role == "activate" and trial["remaining_attempts"] != 1:
                return {"restarted": False, "reason": "activate_ticket_already_consumed"}
            if caller_role == "activate":
                ledger.require_handoff(state_root, rec)
            if caller_role == "recovery" and trial["remaining_attempts"] != 0:
                return {"restarted": False, "reason": "recovery_ticket_not_revoked"}

        self.restart_ipc()
        return {"restarted": True, "caller_role": caller_role, "tx_id": expected_tx_id}

    def _running_identity(self, path: Path) -> launcher.ProcessIdentity:
        """Obtain official MainPID via systemctl OUTSIDE state_dir_lock, then inspect /proc + cgroup."""
        res = _run_systemctl_control(
            ["show", "-p", "MainPID", "--value", self.ipc_unit],
            timeout_s=6.0,
            query_runner=self.query_runner,
            unit=self.ipc_unit,
        )
        if res.returncode != 0:
            raise ledger.BootstrapError("updater_ipc_process_missing")
        pid_raw = res.stdout.strip()
        if re.fullmatch(r"[1-9][0-9]*", pid_raw) is None:
            raise ledger.BootstrapError("updater_ipc_process_missing")
        return launcher._inspect_proc_identity_local(
            int(pid_raw),
            path,
            ipc_socket=self.ipc_socket,
            expected_cgroup_unit=self.ipc_unit,
            check_unix_table=True,
        )

    def _probe_ipc(self) -> None:
        if os.geteuid() == self.manager_uid:
            launcher._read_ipc_status(ipc_socket=self.ipc_socket, manager_uid=self.manager_uid)
            return
        self._run(
            (sys.executable, "-I", os.path.abspath(sys.argv[0]), "--probe-updater-ipc"),
            timeout=4, user=self.manager_uid, group=self.manager_uid, extra_groups=(),
        )

    def verify_ipc(self, path: Path) -> launcher.ProcessIdentity:
        deadline = time.monotonic() + self.verify_ipc_timeout_s
        while True:
            try:
                identity = self._running_identity(path)
                self._probe_ipc()
                launcher.verify_same_process_local(path, identity, ipc_socket=self.ipc_socket)
                return identity
            except (OSError, ledger.BootstrapError) as error:
                if time.monotonic() >= deadline:
                    raise ledger.BootstrapError("updater_ipc_health_unverified") from error
                time.sleep(0.2)

    def is_ipc_already_healthy(self, path: Path) -> launcher.ProcessIdentity | None:
        """Non-restarting check: if official IPC is already healthy on `path`, return identity."""
        try:
            identity = self._running_identity(path)
            self._probe_ipc()
            launcher.verify_same_process_local(path, identity, ipc_socket=self.ipc_socket)
            return identity
        except (OSError, ledger.BootstrapError):
            return None

    def require_same_process(self, path: Path, identity: launcher.ProcessIdentity) -> None:
        """FIX-04: Strictly local /proc re-check (ZERO systemctl calls inside state_dir_lock)."""
        launcher.verify_same_process_local(path, identity, ipc_socket=self.ipc_socket)
