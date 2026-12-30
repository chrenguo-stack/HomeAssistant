#!/usr/bin/env python3
"""Isolated real systemd product integration verifier for KF-199 V3.1 Option C.

Exercises REAL product code via the OFFICIAL CLI entrypoint (`boot.main(...)`) and
isolated units rendered directly from the OFFICIAL templates under `infra/n3w-t1/systemd/`:
- tools/n3w_t1_core_updater_bootstrap.py
- tools/n3w_t1_core_updater_self_update.py
- tools/n3w_t1_core_updater_ha_ipc.py
- tools/n3w_t1_core_updater_v2_state.py
- tools/n3w_t1_core_updater_ha_recovery_deploy.py

Creates temporary runtime units ONLY under /run/systemd/system/n3w-kf199-prodtest-*
and temporary state ONLY under /tmp/n3w-kf199-prodtest. Never touches any host
production unit or state directory.

Runs 13 product scenarios (PROD-SYS-01 .. PROD-SYS-13):
- PROD-SYS-01 .. PROD-SYS-10: Core V3.1 Option C + FIX-01..FIX-05 + Type=notify/WatchdogSec
- PROD-SYS-11: Foreign controller cgroup / direct CLI rejected by official boot.main()
- PROD-SYS-12: Non-socket-activated --serve-ipc rejected by official boot.main() with 0 ticket consumption
- PROD-SYS-13: Activation failure inside activate.service revokes Step 1 & delegates Steps 2-4
  to independent recovery.service in its own cgroup without impersonation

Performs guaranteed cleanup with pre/post audit and returns exit code 0 ONLY if all
13 scenarios PASS, audit_systemctl_calls_inside_state_dir_lock == 0, and cleanup_ok == True.
"""

from __future__ import annotations

import argparse
import errno
import hashlib
import json
import os
import platform
import shutil
import signal
import socket
import stat
import subprocess
import sys
import time
from pathlib import Path
from typing import Any
from unittest.mock import patch
from zipfile import ZipFile

REPO_ROOT = Path(__file__).resolve().parents[2]
TOOLS_DIR = REPO_ROOT / "tools"
SYSTEMD_TEMPLATES_DIR = REPO_ROOT / "infra/n3w-t1/systemd"
sys.path.insert(0, str(TOOLS_DIR))

import n3w_t1_core_updater_self_update as trial_self_update
import n3w_t1_core_updater_startup_contract as trial_startup_contract
import n3w_t1_core_updater_bootstrap as boot
import n3w_t1_core_updater_ha_ipc as ha_ipc
from n3w_t1_core_updater_ha_usb_state import HaUsbStateStore

UNIT_PREFIX = "n3w-kf199-prodtest"
RUNTIME_SYSTEMD_DIR = Path("/run/systemd/system")
WORK_ROOT = Path("/tmp/n3w-kf199-prodtest")

IPC_SOCKET_UNIT = f"{UNIT_PREFIX}-ipc.socket"
IPC_SERVICE_UNIT = f"{UNIT_PREFIX}-ipc.service"
ACTIVATE_SERVICE_UNIT = f"{UNIT_PREFIX}-activate.service"
RECOVERY_SERVICE_UNIT = f"{UNIT_PREFIX}-recovery.service"
RECOVERY_TIMER_UNIT = f"{UNIT_PREFIX}-recovery.timer"
FOREIGN_SERVICE_UNIT = f"{UNIT_PREFIX}-foreign.service"
ALL_UNITS = (
    RECOVERY_TIMER_UNIT,
    RECOVERY_SERVICE_UNIT,
    ACTIVATE_SERVICE_UNIT,
    IPC_SERVICE_UNIT,
    IPC_SOCKET_UNIT,
    FOREIGN_SERVICE_UNIT,
)

STATE_ROOT = WORK_ROOT / "state"
MAINT_ROOT = WORK_ROOT / "host/var/lib/n3w-t1-maintenance"
HOST_ROOT = WORK_ROOT / "host"
RELEASES_ROOT = WORK_ROOT / "releases"
IPC_SOCKET_PATH = WORK_ROOT / "ha-ota.sock"
LAUNCH_LOG = WORK_ROOT / "launches.jsonl"
AUDIT_LOG = WORK_ROOT / "lock-audit.jsonl"
RECOVERY_LOG = WORK_ROOT / "recovery-runs.jsonl"
FAULT_CFG = WORK_ROOT / "fault-cfg.json"


def _sha(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _sha_file(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _write_json(path: Path, doc: dict[str, Any]) -> None:
    path.write_text(json.dumps(doc, sort_keys=True) + "\n", encoding="utf-8")
    os.chmod(path, 0o600)


def _audit_to_file(event: str, data: dict[str, Any]) -> None:
    if not WORK_ROOT.exists():
        return
    fd = os.open(AUDIT_LOG, os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o644)
    try:
        payload = json.dumps({"event": event, "pid": os.getpid(), **data}, sort_keys=True) + "\n"
        os.write(fd, payload.encode("utf-8"))
    finally:
        os.close(fd)


def _sys(*args: str, timeout: float = 20.0) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["/usr/bin/systemctl", *args],
        capture_output=True,
        text=True,
        timeout=timeout,
        check=False,
    )


def _show_props(unit: str, *props: str) -> dict[str, str]:
    cmd = ["show", *(arg for p in props for arg in ("-p", p)), unit]
    res = _sys(*cmd)
    out: dict[str, str] = {}
    for line in res.stdout.splitlines():
        if "=" in line:
            k, v = line.split("=", 1)
            out[k.strip()] = v.strip()
    return out


def _ipc_request(socket_path: Path, req: dict[str, Any], *, timeout: float = 3.0) -> dict[str, Any]:
    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as cli:
        cli.settimeout(timeout)
        cli.connect(str(socket_path))
        cli.sendall((json.dumps(req, sort_keys=True) + "\n").encode("utf-8"))
        cli.shutdown(socket.SHUT_WR)
        raw = b""
        while True:
            chunk = cli.recv(4096)
            if not chunk:
                break
            raw += chunk
    return json.loads(raw.decode("utf-8"))


def _make_product_slot_pyz(version: str) -> tuple[Path, str]:
    """Build a runnable ha-recovery.pyz slot invoking REAL product UnixSocketHaOtaServer."""
    slot_dir = RELEASES_ROOT / version
    slot_dir.mkdir(parents=True, exist_ok=True)
    os.chmod(slot_dir, 0o755)
    pyz_path = slot_dir / "ha-recovery.pyz"
    main_code = f'''from __future__ import annotations
import json, os, signal, socket, sys, time
from pathlib import Path

sys.path.insert(0, {str(TOOLS_DIR)!r})
import n3w_t1_core_updater_self_update as trial_self_update
import n3w_t1_core_updater_startup_contract as trial_startup_contract
import n3w_t1_core_updater_bootstrap as boot
import n3w_t1_core_updater_ha_ipc as ha_ipc
from n3w_t1_core_updater_ha_usb_state import HaUsbStateStore

VERSION = {version!r}
STATE_ROOT = Path({str(STATE_ROOT)!r})
RELEASES_ROOT = Path({str(RELEASES_ROOT)!r})
IPC_SOCKET = Path({str(IPC_SOCKET_PATH)!r})
IPC_UNIT = {IPC_SERVICE_UNIT!r}
LAUNCH_LOG = Path({str(LAUNCH_LOG)!r})
AUDIT_LOG = Path({str(AUDIT_LOG)!r})

def _log_launch():
    entry = {{
        "version": VERSION, "pid": os.getpid(),
        "trial_tx_id": os.environ.get(boot.ENV_TRIAL_TX_ID),
        "ts": round(time.time(), 4),
    }}
    fd = os.open(LAUNCH_LOG, os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o644)
    try:
        os.write(fd, (json.dumps(entry, sort_keys=True) + "\\n").encode("utf-8"))
    finally:
        os.close(fd)

def _audit(event: str, data: dict) -> None:
    fd = os.open(AUDIT_LOG, os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o644)
    try:
        os.write(fd, (json.dumps({{"event": event, "pid": os.getpid(), **data}}, sort_keys=True) + "\\n").encode("utf-8"))
    finally:
        os.close(fd)

def _run_ipc() -> int:
    _log_launch()
    trial_startup_contract.set_lock_audit_hook(_audit)
    if (STATE_ROOT / f".crash-version-{{VERSION}}").exists():
        return 42
    if (STATE_ROOT / ".stall-main-loop").exists():
        ha_ipc._sd_notify("READY=1")
        while True:
            time.sleep(1.0)
    if os.environ.get("LISTEN_PID") != str(os.getpid()) or os.environ.get("LISTEN_FDS") != "1":
        print("ha_ota_ipc_socket_activation_required", file=sys.stderr)
        return 2

    ha_ipc.IPC_SOCKET = IPC_SOCKET
    ha_ipc.IPC_SERVICE_UNIT = IPC_UNIT
    ha_ipc.MANAGER_PEER_UID = os.geteuid()

    class _DummyResolver:
        def resolve_homeassistant_release(self, release_identity: str):
            return ha_ipc.HostOtaAdmission(
                release_identity=release_identity,
                current_image_ref="local/n3w-homeassistant:2026.10.0-0c73235a",
                current_image_identity={{"runtime_image_id": "sha256:" + "a" * 64, "platform": "linux/arm64"}},
                target_manifest_identity={{"release_identity": release_identity, "manifest_sha256": "b" * 64}},
                target_image_ref="local/n3w-homeassistant:2026.10.4-5881590f",
                target_archive_sha256="c" * 64,
                target_archive_size=1024,
            )

    store = HaUsbStateStore(STATE_ROOT)
    executor = ha_ipc.HaUsbIpcExecutor(store=store, admission_resolver=_DummyResolver())
    if (STATE_ROOT / f".bad-ipc-status-{{VERSION}}").exists():
        executor.status = lambda **_kw: {{"phase": "ERROR", "progress_percent": None, "error_code": None}}
    dispatcher = ha_ipc.HaUsbIpcDispatcher(executor)
    trial_tx_id, trial_deadline, slot_sha = ha_ipc._trial_deadline_from_env()
    server = ha_ipc.UnixSocketHaOtaServer(
        dispatcher=dispatcher,
        path=IPC_SOCKET,
        expected_peer_uid=os.geteuid(),
        state_root=STATE_ROOT,
        trial_tx_id=trial_tx_id,
        trial_deadline_monotonic=trial_deadline,
        self_slot_sha256=slot_sha,
    )
    slow_flag = STATE_ROOT / ".slow-stop-delay"
    def _on_term(_sig, _frame):
        if slow_flag.exists():
            try:
                time.sleep(min(float(slow_flag.read_text().strip()), 3.0))
            except Exception:
                pass
        server._stop.set()
    signal.signal(signal.SIGTERM, _on_term)

    with socket.socket(fileno=3) as listener:
        return server.serve_activated(listener)

def main() -> int:
    args = sys.argv[1:]
    if args == ["--serve-ipc"]:
        return _run_ipc()
    if args == ["--manager-recovery-capability"]:
        print("MANAGER_RECOVERY_GUARD_V2")
        return 0
    if args == ["--manager-target-acceptance-capability"]:
        print("MANAGER_TARGET_ACCEPTANCE_V1")
        return 0
    if args == ["--product-status"]:
        if (STATE_ROOT / f".fail-verify-{{VERSION}}").exists():
            print(json.dumps({{"schema": "gh.n3w-t1-ota-status/1", "transaction_state_available": False}}))
            return 0
        comp = {{"transaction_status": "IDLE", "phase": None, "media_state": "NOT_APPLICABLE", "recovery_required": False}}
        print(json.dumps({{
            "schema": "gh.n3w-t1-ota-status/1",
            "transaction_state_available": True,
            "active_component": None,
            "components": {{"manager": comp, "homeassistant": comp, "broker": comp}},
        }}))
        return 0
    if args in (["--check-broker-start"], ["--check-broker-cert-lifecycle"], ["--check-application-start"]):
        return 0
    return 0

if __name__ == "__main__":
    raise SystemExit(main())
'''
    with ZipFile(pyz_path, "w") as zf:
        zf.writestr("__main__.py", main_code)
    os.chmod(pyz_path, 0o644)
    return pyz_path, _sha_file(pyz_path)


def _render_official_unit(
    template_name: str,
    *,
    watchdog_sec: str | None = None,
) -> str:
    """Render an isolated unit directly from the official template under infra/n3w-t1/systemd/."""
    raw = (SYSTEMD_TEMPLATES_DIR / template_name).read_text(encoding="utf-8")
    runner_path = Path(__file__).resolve()
    py = sys.executable
    official_launcher = f"{py} -I {runner_path} --official-entry --"

    rendered = raw
    rendered = rendered.replace("n3w-t1-ha-ota-ipc.socket", IPC_SOCKET_UNIT)
    rendered = rendered.replace("n3w-t1-ha-ota-ipc.service", IPC_SERVICE_UNIT)
    rendered = rendered.replace("n3w-t1-updater-activate.service", ACTIVATE_SERVICE_UNIT)
    rendered = rendered.replace("n3w-t1-updater-recovery.service", RECOVERY_SERVICE_UNIT)
    rendered = rendered.replace("n3w-t1-updater-recovery.timer", RECOVERY_TIMER_UNIT)
    rendered = rendered.replace("/run/n3w/t1-ota/ha-ota.sock", str(IPC_SOCKET_PATH))
    rendered = rendered.replace(
        "/var/lib/n3w-t1-core-updater/updater-activation.json",
        str(STATE_ROOT / trial_startup_contract.ACTIVATION_RECORD),
    )
    rendered = rendered.replace(
        "/usr/bin/python3 -I /opt/n3w-t1-core-updater/ha-recovery.pyz",
        official_launcher,
    )
    if template_name == "n3w-t1-ha-ota-ipc.socket":
        rendered = rendered.replace("SocketGroup=999", "SocketGroup=0")
    elif template_name == "n3w-t1-ha-ota-ipc.service":
        rendered = rendered.replace("After=docker.service", f"After={IPC_SOCKET_UNIT}")
        rendered = rendered.replace("Requires=docker.service", f"Requires={IPC_SOCKET_UNIT}")
        for key, value in (("Type", "notify"), ("WatchdogSec", "30s")):
            settings = [line.strip() for line in raw.splitlines() if line.strip().startswith(key + "=")]
            if settings != [f"{key}={value}"]:
                raise ValueError(f"official IPC template drift: {key}")
        if watchdog_sec is not None:
            if watchdog_sec != "2s":
                raise ValueError("only the accelerated watchdog scenario may override WatchdogSec")
            rendered = rendered.replace("WatchdogSec=30s", "WatchdogSec=2s")
    elif template_name == "n3w-t1-updater-activate.service":
        rendered = rendered.replace("TimeoutStartSec=90s", "TimeoutStartSec=30s")
        rendered = rendered.replace("TimeoutStopSec=15s", "TimeoutStopSec=3s")
    elif template_name == "n3w-t1-updater-recovery.service":
        rendered = rendered.replace("TimeoutStartSec=90s", "TimeoutStartSec=20s")
        rendered = rendered.replace("TimeoutStopSec=15s", "TimeoutStopSec=3s")
    elif template_name == "n3w-t1-updater-recovery.timer":
        rendered = rendered.replace("OnBootSec=30s", "OnActiveSec=1s")
        rendered = rendered.replace("OnUnitInactiveSec=30s", "OnUnitInactiveSec=1s\nAccuracySec=200ms")
    return rendered


def _write_units(*, watchdog_sec: str | None = None) -> dict[str, str]:
    """Write isolated runtime units derived from official infra/n3w-t1/systemd templates."""
    mapping = {
        IPC_SOCKET_UNIT: "n3w-t1-ha-ota-ipc.socket",
        IPC_SERVICE_UNIT: "n3w-t1-ha-ota-ipc.service",
        ACTIVATE_SERVICE_UNIT: "n3w-t1-updater-activate.service",
        RECOVERY_SERVICE_UNIT: "n3w-t1-updater-recovery.service",
        RECOVERY_TIMER_UNIT: "n3w-t1-updater-recovery.timer",
    }
    units: dict[str, str] = {}
    for target_name, template_name in mapping.items():
        body = _render_official_unit(template_name, watchdog_sec=watchdog_sec)
        (RUNTIME_SYSTEMD_DIR / target_name).write_text(body, encoding="utf-8")
        units[target_name] = body
    reload_res = _sys("daemon-reload")
    if reload_res.returncode != 0:
        raise RuntimeError(f"daemon-reload failed: {reload_res.stderr}")
    return units


def _set_activate_fault_dropin(mode: str | None, extra: dict[str, Any] | None = None) -> None:
    """Apply or clear a temporary drop-in override ONLY for non-activation fault simulations."""
    dropin_dir = RUNTIME_SYSTEMD_DIR / f"{ACTIVATE_SERVICE_UNIT}.d"
    if mode is None:
        if dropin_dir.exists():
            shutil.rmtree(dropin_dir)
        FAULT_CFG.unlink(missing_ok=True)
    else:
        dropin_dir.mkdir(parents=True, exist_ok=True)
        cfg = {"mode": mode, **(extra or {})}
        FAULT_CFG.write_text(json.dumps(cfg, sort_keys=True), encoding="utf-8")
        runner_path = Path(__file__).resolve()
        (dropin_dir / "99-fault.conf").write_text(
            "[Service]\n"
            "ExecStart=\n"
            f"ExecStart={sys.executable} -I {runner_path} --fault-helper\n",
            encoding="utf-8",
        )
    reload_res = _sys("daemon-reload")
    if reload_res.returncode != 0:
        raise RuntimeError(f"daemon-reload failed: {reload_res.stderr}")


def _reset_state(slots: dict[str, tuple[Path, str]], version: str = "1.0.0") -> None:
    _set_activate_fault_dropin(None)
    _sys("stop", RECOVERY_TIMER_UNIT, ACTIVATE_SERVICE_UNIT, RECOVERY_SERVICE_UNIT, IPC_SERVICE_UNIT)
    _sys("reset-failed", *ALL_UNITS)
    for flag in STATE_ROOT.glob(".*"):
        if flag.is_file():
            flag.unlink(missing_ok=True)
    for f in STATE_ROOT.glob("*.json"):
        f.unlink(missing_ok=True)
    if (STATE_ROOT / "history").exists():
        shutil.rmtree(STATE_ROOT / "history")
    LAUNCH_LOG.write_text("", encoding="utf-8")
    RECOVERY_LOG.write_text("", encoding="utf-8")
    # R2-05: Keep AUDIT_LOG cumulative across ALL scenarios (never truncate in _reset_state).

    _, sha = slots[version]
    slot = trial_startup_contract.Slot(version, sha)
    _write_json(STATE_ROOT / trial_startup_contract.INSTALLED_RECORD, {
        "schema": trial_startup_contract.INSTALLED_SCHEMA,
        "updater_version": version,
        "updater_pyz_sha256": sha,
        "highest_accepted_version": version,
    })
    _write_json(STATE_ROOT / trial_startup_contract.ACTIVATION_RECORD, trial_startup_contract.new_idle_activation_record(slot))
    _sys("start", IPC_SOCKET_UNIT)
    _sys("start", IPC_SERVICE_UNIT)
    _wait_active(IPC_SERVICE_UNIT, timeout=5.0)
    deadline = time.monotonic() + 4.0
    while time.monotonic() < deadline:
        try:
            resp = _ipc_request(IPC_SOCKET_PATH, {"schema": ha_ipc.REQUEST_SCHEMA, "operation": "status"}, timeout=1.0)
            if resp.get("accepted") is True:
                break
        except OSError:
            time.sleep(0.05)


def _wait_active(unit: str, timeout: float = 5.0) -> dict[str, str]:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        props = _show_props(unit, "ActiveState", "SubState", "MainPID", "Result")
        if (
            props.get("ActiveState") == "active"
            and props.get("SubState") == "running"
            and int(props.get("MainPID", "0") or 0) > 0
        ):
            return props
        time.sleep(0.1)
    return _show_props(unit, "ActiveState", "SubState", "MainPID", "Result")


def _cleanup_snapshot() -> dict[str, Any]:
    unit_files = sorted(p.name for p in RUNTIME_SYSTEMD_DIR.glob(f"{UNIT_PREFIX}*"))
    list_res = _sys("list-units", "--all", "--no-legend", "--no-pager", f"{UNIT_PREFIX}*")
    loaded_units = [line.strip() for line in list_res.stdout.splitlines() if line.strip()]
    return {
        "unit_files_remaining": unit_files,
        "loaded_units_remaining": loaded_units,
        "work_root_exists": WORK_ROOT.exists(),
    }


def _cleanup_all() -> dict[str, Any]:
    pre = _cleanup_snapshot()
    _sys("stop", *ALL_UNITS)
    _sys("reset-failed", *ALL_UNITS)
    for unit_path in RUNTIME_SYSTEMD_DIR.glob(f"{UNIT_PREFIX}*"):
        if unit_path.is_dir():
            shutil.rmtree(unit_path, ignore_errors=False)
        else:
            unit_path.unlink(missing_ok=True)
    reload_res = _sys("daemon-reload")
    _sys("reset-failed")
    if WORK_ROOT.exists():
        shutil.rmtree(WORK_ROOT, ignore_errors=False)
    post = _cleanup_snapshot()
    cleanup_ok = (
        reload_res.returncode == 0
        and post["unit_files_remaining"] == []
        and post["loaded_units_remaining"] == []
        and post["work_root_exists"] is False
    )
    return {"pre_cleanup": pre, "post_cleanup": post, "daemon_reload_rc": reload_res.returncode, "cleanup_ok": cleanup_ok}


# ---------------------------------------------------------------------------
# Official product CLI entry & isolated fault-simulation helper
# ---------------------------------------------------------------------------

def _file_sha_or_none(path: Path) -> str | None:
    return _sha_file(path) if path.is_file() else None


def _count_launches() -> int:
    if not LAUNCH_LOG.is_file():
        return 0
    return sum(1 for line in LAUNCH_LOG.read_text(encoding="utf-8").splitlines() if line.strip())


def _run_official_entry(cli_args: list[str]) -> int:
    """Invoke REAL product boot.main() directly with ZERO bypass flags or shortcuts."""
    trial_startup_contract.set_lock_audit_hook(_audit_to_file)
    is_recovery_unit = cli_args == [boot.RESUME_COMMAND] and boot._current_process_cgroup().endswith(f"/{RECOVERY_SERVICE_UNIT}")
    act_before = _file_sha_or_none(STATE_ROOT / trial_startup_contract.ACTIVATION_RECORD) if is_recovery_unit else None
    inst_before = _file_sha_or_none(STATE_ROOT / trial_startup_contract.INSTALLED_RECORD) if is_recovery_unit else None
    launches_before = _count_launches() if is_recovery_unit else 0
    rc = boot.main(
        cli_args,
        state_root=STATE_ROOT,
        releases=RELEASES_ROOT,
        ipc_unit=IPC_SERVICE_UNIT,
        socket_unit=IPC_SOCKET_UNIT,
        activate_unit=ACTIVATE_SERVICE_UNIT,
        recovery_unit=RECOVERY_SERVICE_UNIT,
        ipc_socket=IPC_SOCKET_PATH,
        manager_uid=0,
    )
    if is_recovery_unit and WORK_ROOT.exists():
        entry = {
            "pid": os.getpid(),
            "rc": rc,
            "act_sha_before": act_before,
            "act_sha_after": _file_sha_or_none(STATE_ROOT / trial_startup_contract.ACTIVATION_RECORD),
            "inst_sha_before": inst_before,
            "inst_sha_after": _file_sha_or_none(STATE_ROOT / trial_startup_contract.INSTALLED_RECORD),
            "ipc_restarts": max(0, _count_launches() - launches_before),
            "ts": round(time.time(), 4),
        }
        fd = os.open(RECOVERY_LOG, os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o644)
        try:
            os.write(fd, (json.dumps(entry, sort_keys=True) + "\n").encode("utf-8"))
        finally:
            os.close(fd)
    return rc


def _run_fault_helper() -> int:
    """Fault-injection helper used ONLY by temporary drop-ins in PROD-SYS-01/03/04."""
    cfg = json.loads(FAULT_CFG.read_text(encoding="utf-8"))
    mode = cfg["mode"]
    if mode == "freeze_before_restart":
        Path(cfg["pid_file"]).write_text(str(os.getpid()), encoding="utf-8")
        os.kill(os.getpid(), signal.SIGSTOP)
        return 1
    if mode == "exit_nonzero":
        return 1
    if mode == "wedge_holding_maint_lock":
        with trial_self_update.registered_maintenance_idle(HOST_ROOT, timeout_s=2.0):
            Path(cfg["ready_file"]).write_text(str(os.getpid()), encoding="utf-8")
            time.sleep(30.0)
        return 0
    return 1


# ---------------------------------------------------------------------------
# PROD-SYS-01 .. PROD-SYS-13
# ---------------------------------------------------------------------------

def run_all_scenarios() -> dict[str, Any]:
    WORK_ROOT.mkdir(parents=True, exist_ok=True)
    STATE_ROOT.mkdir(parents=True, mode=0o700, exist_ok=True)
    MAINT_ROOT.mkdir(parents=True, mode=0o700, exist_ok=True)
    RELEASES_ROOT.mkdir(parents=True, mode=0o755, exist_ok=True)
    AUDIT_LOG.write_text("", encoding="utf-8")
    trial_startup_contract.set_lock_audit_hook(_audit_to_file)

    slots = {
        "1.0.0": _make_product_slot_pyz("1.0.0"),
        "1.1.0": _make_product_slot_pyz("1.1.0"),
        "1.2.0": _make_product_slot_pyz("1.2.0"),
        "1.3.0": _make_product_slot_pyz("1.3.0"),
    }
    units_text = _write_units()
    results: dict[str, dict[str, Any]] = {}
    runner_path = Path(__file__).resolve()

    # PROD-SYS-01: Frozen stale activator cleaned up by KillMode=control-group, then official activate.service commits tx2.
    _reset_state(slots, "1.0.0")
    pid_file = WORK_ROOT / "frozen-act.pid"
    pid_file.unlink(missing_ok=True)
    _set_activate_fault_dropin("freeze_before_restart", {"pid_file": str(pid_file)})
    _sys("start", "--no-block", ACTIVATE_SERVICE_UNIT)
    deadline = time.monotonic() + 5.0
    while not pid_file.exists() and time.monotonic() < deadline:
        time.sleep(0.05)
    frozen_pid = int(pid_file.read_text().strip())
    time.sleep(0.2)
    _sys("stop", ACTIVATE_SERVICE_UNIT)
    alive_after_stop = Path(f"/proc/{frozen_pid}").exists()
    act_props = _show_props(ACTIVATE_SERVICE_UNIT, "ActiveState", "Result")
    _set_activate_fault_dropin(None)

    trial_self_update.issue_trial_systemd_guarded(
        STATE_ROOT, RELEASES_ROOT,
        transaction_id="tx-prodsys01-120",
        candidate_version="1.2.0",
        candidate_expected_sha256=slots["1.2.0"][1],
        manifest_sha256=_sha("m01"),
        authorization_sha256=_sha("a01"),
        ttl_seconds=30,
        host_root=HOST_ROOT,
        ipc_unit=IPC_SERVICE_UNIT,
        recovery_unit=RECOVERY_SERVICE_UNIT,
        activate_unit=ACTIVATE_SERVICE_UNIT,
    )
    start_res = _sys("start", ACTIVATE_SERVICE_UNIT)
    snap01 = boot.readonly_inspect_state(STATE_ROOT)
    ipc01 = _wait_active(IPC_SERVICE_UNIT)
    grant_cleaned01 = not (STATE_ROOT / trial_startup_contract.TRIAL_AUTHORIZATION_RECORD).exists()
    results["PROD-SYS-01"] = {
        "ok": (
            not alive_after_stop and start_res.returncode == 0
            and snap01["accepted"]["version"] == "1.2.0"
            and snap01["logical_state"] == trial_startup_contract.STATE_NORMAL
            and grant_cleaned01
        ),
        "frozen_pid_alive_after_stop": alive_after_stop,
        "stopped_unit_result": act_props.get("Result"),
        "official_activate_rc": start_res.returncode,
        "accepted_version": snap01["accepted"]["version"],
        "grant_cleaned_after_commit": grant_cleaned01,
        "ipc_main_pid": ipc01.get("MainPID"),
    }

    # PROD-SYS-02: Real in-flight systemd restart job blocks issue_trial_systemd_guarded, succeeds after drain.
    _reset_state(slots, "1.0.0")
    (STATE_ROOT / ".slow-stop-delay").write_text("1.5", encoding="utf-8")
    _sys("restart", "--no-block", IPC_SERVICE_UNIT)
    time.sleep(0.25)
    busy_code = "issued"
    try:
        trial_self_update.issue_trial_systemd_guarded(
            STATE_ROOT, RELEASES_ROOT,
            transaction_id="tx-prodsys02-busy",
            candidate_version="1.1.0",
            candidate_expected_sha256=slots["1.1.0"][1],
            manifest_sha256=_sha("m02"),
            authorization_sha256=_sha("a02"),
            host_root=HOST_ROOT,
            ipc_unit=IPC_SERVICE_UNIT,
            recovery_unit=RECOVERY_SERVICE_UNIT,
            activate_unit=ACTIVATE_SERVICE_UNIT,
        )
    except trial_startup_contract.BootstrapError as exc:
        busy_code = exc.code
    (STATE_ROOT / ".slow-stop-delay").unlink(missing_ok=True)
    _wait_active(IPC_SERVICE_UNIT, timeout=6.0)
    time.sleep(0.3)
    after_drain = trial_self_update.issue_trial_systemd_guarded(
        STATE_ROOT, RELEASES_ROOT,
        transaction_id="tx-prodsys02-drain",
        candidate_version="1.1.0",
        candidate_expected_sha256=slots["1.1.0"][1],
        manifest_sha256=_sha("m02-ok"),
        authorization_sha256=_sha("a02-ok"),
        host_root=HOST_ROOT,
        ipc_unit=IPC_SERVICE_UNIT,
        recovery_unit=RECOVERY_SERVICE_UNIT,
        activate_unit=ACTIVATE_SERVICE_UNIT,
    )
    results["PROD-SYS-02"] = {
        "ok": busy_code == "updater_service_switch_in_progress" and after_drain["trial"]["remaining_attempts"] == 1,
        "busy_rejection_code": busy_code,
        "after_drain_tx_id": after_drain["trial"]["transaction_id"],
    }

    # PROD-SYS-03: After abnormal non-zero activator exit, immediate new tx3 commits cleanly via official activate.service.
    _reset_state(slots, "1.0.0")
    _set_activate_fault_dropin("exit_nonzero")
    bad_start = _sys("start", ACTIVATE_SERVICE_UNIT)
    bad_props = _show_props(ACTIVATE_SERVICE_UNIT, "ActiveState", "Result", "ExecMainStatus")
    _set_activate_fault_dropin(None)
    # Wait briefly if OnFailure triggered idle recovery.service.
    time.sleep(0.2)
    trial_self_update.issue_trial_systemd_guarded(
        STATE_ROOT, RELEASES_ROOT,
        transaction_id="tx-prodsys03-130",
        candidate_version="1.3.0",
        candidate_expected_sha256=slots["1.3.0"][1],
        manifest_sha256=_sha("m03"),
        authorization_sha256=_sha("a03"),
        host_root=HOST_ROOT,
        ipc_unit=IPC_SERVICE_UNIT,
        recovery_unit=RECOVERY_SERVICE_UNIT,
        activate_unit=ACTIVATE_SERVICE_UNIT,
    )
    ok_start = _sys("start", ACTIVATE_SERVICE_UNIT)
    snap03 = boot.readonly_inspect_state(STATE_ROOT)
    results["PROD-SYS-03"] = {
        "ok": bad_start.returncode != 0 and ok_start.returncode == 0 and snap03["accepted"]["version"] == "1.3.0",
        "abnormal_exit_result": bad_props.get("Result"),
        "tx3_accepted_version": snap03["accepted"]["version"],
    }

    # PROD-SYS-04: Periodic recovery before expiry keeps trial; timer recovers while maintenance_lock is wedged.
    _reset_state(slots, "1.0.0")
    trial_self_update.issue_trial_systemd_guarded(
        STATE_ROOT, RELEASES_ROOT,
        transaction_id="tx-prodsys04-rec",
        candidate_version="1.1.0",
        candidate_expected_sha256=slots["1.1.0"][1],
        manifest_sha256=_sha("m04"),
        authorization_sha256=_sha("a04"),
        ttl_seconds=2,
        host_root=HOST_ROOT,
        ipc_unit=IPC_SERVICE_UNIT,
        recovery_unit=RECOVERY_SERVICE_UNIT,
        activate_unit=ACTIVATE_SERVICE_UNIT,
    )
    # Periodic official recovery.service BEFORE expiry must leave trial untouched.
    pre_res = _sys("start", RECOVERY_SERVICE_UNIT)
    pre_exp_snap = boot.readonly_inspect_state(STATE_ROOT)

    # Wedge activate.service holding .maintenance.lock and start recovery.timer!
    ready_wedge = WORK_ROOT / "wedge.ready"
    ready_wedge.unlink(missing_ok=True)
    _set_activate_fault_dropin("wedge_holding_maint_lock", {"ready_file": str(ready_wedge)})
    _sys("start", "--no-block", ACTIVATE_SERVICE_UNIT)
    wd_deadline = time.monotonic() + 5.0
    while not ready_wedge.exists() and time.monotonic() < wd_deadline:
        time.sleep(0.05)

    t0 = time.monotonic()
    _sys("start", RECOVERY_TIMER_UNIT)
    rec_done = False
    while time.monotonic() - t0 < 8.0:
        if boot.readonly_inspect_state(STATE_ROOT)["trial"] is None:
            rec_done = True
            break
        time.sleep(0.15)
    recovery_elapsed = round(time.monotonic() - t0, 3)
    wedge_state = _show_props(ACTIVATE_SERVICE_UNIT, "ActiveState")
    _sys("stop", RECOVERY_TIMER_UNIT, ACTIVATE_SERVICE_UNIT)
    _set_activate_fault_dropin(None)
    snap04 = boot.readonly_inspect_state(STATE_ROOT)
    grant_cleaned04 = not (STATE_ROOT / trial_startup_contract.TRIAL_AUTHORIZATION_RECORD).exists()
    results["PROD-SYS-04"] = {
        "ok": (
            pre_res.returncode == 0
            and pre_exp_snap["trial"] is not None
            and rec_done
            and snap04["accepted"]["version"] == "1.0.0"
            and snap04["logical_state"] == trial_startup_contract.STATE_NORMAL
            and grant_cleaned04
        ),
        "pre_expiry_kept_trial": pre_exp_snap["trial"] is not None,
        "wedge_activate_state_during_recovery": wedge_state.get("ActiveState"),
        "timer_recovered_while_maint_locked": rec_done,
        "grant_cleaned_after_recovery": grant_cleaned04,
        "recovery_elapsed_s": recovery_elapsed,
    }

    # PROD-SYS-05: Continuous single maintenance_lock across real systemd check + state_dir_lock ticket write.
    _reset_state(slots, "1.0.0")
    trace05: list[str] = []
    trial_self_update.issue_trial_systemd_guarded(
        STATE_ROOT, RELEASES_ROOT,
        transaction_id="tx-prodsys05-lock",
        candidate_version="1.1.0",
        candidate_expected_sha256=slots["1.1.0"][1],
        manifest_sha256=_sha("m05"),
        authorization_sha256=_sha("a05"),
        host_root=HOST_ROOT,
        ipc_unit=IPC_SERVICE_UNIT,
        recovery_unit=RECOVERY_SERVICE_UNIT,
        activate_unit=ACTIVATE_SERVICE_UNIT,
        lock_trace=trace05,
    )
    results["PROD-SYS-05"] = {
        "ok": trace05 == [
            "acquire:maintenance_lock",
            "systemd_check:start",
            "systemd_check:ok",
            "acquire:state_dir_lock",
            "write_ticket:ok",
            "release:state_dir_lock",
            "release:maintenance_lock",
        ],
        "lock_trace": trace05,
        "maint_lock_acquisitions": trace05.count("acquire:maintenance_lock"),
    }

    # PROD-SYS-06: All 10 independent review counterexamples + A2 dual-fault on real product core.
    review_rows = []
    for case in (
        "normal", "busy", "list_rc1", "bad_pid", "mismatched_state",
        "unknown_recovery", "frozen_ttl301", "guarded_ttl301", "frozen_eio", "guarded_eio", "a2_dual_fault",
    ):
        _reset_state(slots, "1.0.0")
        real_sync = os.fsync
        faults: list[str] = []

        def _make_single_dir_eio():
            def _sync(fd: int) -> None:
                if (
                    not faults
                    and stat.S_ISDIR(os.fstat(fd).st_mode)
                    and json.loads((STATE_ROOT / trial_startup_contract.ACTIVATION_RECORD).read_bytes()).get("trial") is not None
                ):
                    faults.append("dir")
                    raise OSError(errno.EIO, "injected dir_fsync EIO")
                real_sync(fd)
            return _sync

        def _make_dir_then_file_eio():
            def _sync(fd: int) -> None:
                if json.loads((STATE_ROOT / trial_startup_contract.ACTIVATION_RECORD).read_bytes()).get("trial") is not None:
                    mode = os.fstat(fd).st_mode
                    if not faults and stat.S_ISDIR(mode):
                        faults.append("dir")
                        raise OSError(errno.EIO, "injected primary dir_fsync EIO")
                    if faults == ["dir"] and stat.S_ISREG(mode):
                        faults.append("file")
                        raise OSError(errno.EIO, "injected compensating revoke file_fsync EIO")
                real_sync(fd)
            return _sync

        def _q(c: str):
            def _inv(cmd, timeout_s):
                rc, out = 0, ""
                if "list-jobs" in cmd:
                    if c == "list_rc1":
                        rc = 1
                    elif c == "busy":
                        out = f"7094 {IPC_SERVICE_UNIT} restart running\n"
                elif cmd[-1] == IPC_SERVICE_UNIT:
                    pid = "bad" if c == "bad_pid" else "12345"
                    sub = "dead" if c == "mismatched_state" else "running"
                    out = f"ActiveState=active\nSubState={sub}\nMainPID={pid}\n"
                elif c == "unknown_recovery" and cmd[-1] == RECOVERY_SERVICE_UNIT:
                    out = "ActiveState=unknown\nSubState=unknown\n"
                else:
                    out = "ActiveState=inactive\nSubState=dead\n"
                return subprocess.CompletedProcess(cmd, rc, out, "")
            return _inv

        is_core = case.startswith("frozen_")
        fn = trial_self_update.issue_trial if is_core else trial_self_update.issue_trial_systemd_guarded
        opts: dict[str, Any] = {
            "host_root": HOST_ROOT,
            "ipc_unit": IPC_SERVICE_UNIT,
            "recovery_unit": RECOVERY_SERVICE_UNIT,
            "activate_unit": ACTIVATE_SERVICE_UNIT,
        }
        if not is_core:
            opts.update(query_runner=_q(case), allow_self_activate_unit=True)
        if case.endswith("_ttl301"):
            opts["ttl_seconds"] = 301
        sync_patch = _make_dir_then_file_eio() if case == "a2_dual_fault" else (_make_single_dir_eio() if case.endswith("_eio") else real_sync)
        outcome = "issued"
        restart_forbidden = False
        with patch.object(os, "fsync", sync_patch):
            try:
                fn(
                    STATE_ROOT, RELEASES_ROOT,
                    transaction_id="tx-prodsys06-rev",
                    candidate_version="1.1.0",
                    candidate_expected_sha256=slots["1.1.0"][1],
                    manifest_sha256=_sha("m06"),
                    authorization_sha256=_sha("a06"),
                    **opts,
                )
            except trial_startup_contract.BootstrapError as exc:
                outcome = exc.code
                restart_forbidden = bool(exc.details.get("restart_forbidden"))
        snap = boot.readonly_inspect_state(STATE_ROOT)
        rem = snap["trial"]["remaining_attempts"] if snap["trial"] else None
        if case == "a2_dual_fault":
            ok = (
                outcome == "updater_persist_uncertain_dir_fsync_and_revoke_failed"
                and restart_forbidden
                and faults == ["dir", "file"]
                and rem == 1
            )
        elif case.endswith("_eio"):
            nxt = boot.select_updater_with_context(STATE_ROOT, RELEASES_ROOT, ipc=True)
            ok = (faults == ["dir"] and outcome == "updater_persist_failed_dir_fsync" and rem == 0 and nxt["role"] == "accepted")
        elif case == "normal":
            ok = (outcome == "issued" and rem == 1)
        else:
            ok = (outcome != "issued" and snap["trial"] is None)
        review_rows.append({"case": case, "outcome": outcome, "remaining": rem, "faults": faults, "ok": ok})
    results["PROD-SYS-06"] = {
        "ok": all(r["ok"] for r in review_rows),
        "cases": review_rows,
    }

    # PROD-SYS-07: Official MainPID + fd/3 + cgroup write admission & ZERO systemctl inside state_dir_lock.
    _reset_state(slots, "1.0.0")
    ipc_props07 = _wait_active(IPC_SERVICE_UNIT)
    official_resp = _ipc_request(IPC_SOCKET_PATH, {
        "schema": ha_ipc.REQUEST_SCHEMA, "operation": "submit",
        "action": "PREPARE", "target_release_id": "homeassistant-2026.10.4",
    })
    rogue_code = "admitted"
    try:
        boot.verify_official_ipc_instance_outside_lock(
            ipc_unit=IPC_SERVICE_UNIT, ipc_socket=IPC_SOCKET_PATH, require_cgroup=True,
        )
    except trial_startup_contract.BootstrapError as exc:
        rogue_code = exc.code
    audit_lines = [json.loads(line) for line in AUDIT_LOG.read_text().splitlines() if line.strip()]
    inside_lock_sys = [e for e in audit_lines if e["event"] == "exec_systemctl" and e["state_dir_lock_held"]]
    total_sys = [e for e in audit_lines if e["event"] == "exec_systemctl"]
    results["PROD-SYS-07"] = {
        "ok": (
            official_resp.get("accepted") is True
            and rogue_code == "updater_ipc_not_official_instance"
            and len(inside_lock_sys) == 0
            and len(total_sys) >= 1
        ),
        "official_main_pid": ipc_props07.get("MainPID"),
        "official_write_accepted": official_resp.get("accepted"),
        "rogue_rejection_code": rogue_code,
        "audit_total_systemctl_calls": len(total_sys),
        "audit_systemctl_calls_inside_state_dir_lock": len(inside_lock_sys),
    }

    # PROD-SYS-08: Calibrated StartLimitIntervalSec/StartLimitBurst positive + negative verification.
    _reset_state(slots, "1.0.0")
    (STATE_ROOT / ".crash-version-1.1.0").write_text("1", encoding="utf-8")
    trial_self_update.issue_trial_systemd_guarded(
        STATE_ROOT, RELEASES_ROOT,
        transaction_id="tx-prodsys08-crash",
        candidate_version="1.1.0",
        candidate_expected_sha256=slots["1.1.0"][1],
        manifest_sha256=_sha("m08"),
        authorization_sha256=_sha("a08"),
        host_root=HOST_ROOT,
        ipc_unit=IPC_SERVICE_UNIT,
        recovery_unit=RECOVERY_SERVICE_UNIT,
        activate_unit=ACTIVATE_SERVICE_UNIT,
    )
    _sys("restart", IPC_SERVICE_UNIT)
    pos_deadline = time.monotonic() + 6.0
    pos_props: dict[str, str] = {}
    launches08: list[dict[str, Any]] = []
    pos_ok = False
    while time.monotonic() < pos_deadline:
        launches08 = [json.loads(l) for l in LAUNCH_LOG.read_text().splitlines() if l.strip()]
        pos_props = _show_props(IPC_SERVICE_UNIT, "ActiveState", "SubState", "MainPID", "NRestarts")
        if (
            pos_props.get("ActiveState") == "active"
            and pos_props.get("SubState") == "running"
            and any(l["version"] == "1.1.0" for l in launches08)
            and launches08[-1]["version"] == "1.0.0"
        ):
            pos_ok = True
            break
        time.sleep(0.1)
    _reset_state(slots, "1.0.0")
    before_bytes = (STATE_ROOT / trial_startup_contract.ACTIVATION_RECORD).read_bytes()
    (STATE_ROOT / ".crash-version-1.0.0").write_text("1", encoding="utf-8")
    _sys("restart", IPC_SERVICE_UNIT)
    neg_deadline = time.monotonic() + 8.0
    neg_props: dict[str, str] = {}
    while time.monotonic() < neg_deadline:
        neg_props = _show_props(IPC_SERVICE_UNIT, "ActiveState", "SubState", "Result", "NRestarts")
        if neg_props.get("ActiveState") == "failed":
            break
        time.sleep(0.15)
    after_bytes = (STATE_ROOT / trial_startup_contract.ACTIVATION_RECORD).read_bytes()
    (STATE_ROOT / ".crash-version-1.0.0").unlink(missing_ok=True)
    results["PROD-SYS-08"] = {
        "ok": pos_ok and neg_props.get("ActiveState") == "failed" and before_bytes == after_bytes,
        "positive_recovered_to_1_0_0": pos_ok,
        "negative_rate_limited_state": neg_props,
        "state_bytes_unchanged": before_bytes == after_bytes,
    }

    # PROD-SYS-09: Sustained business writes during trial/switch window -> 0 accepted, 0 mutated files.
    _reset_state(slots, "1.0.0")
    trial_self_update.issue_trial_systemd_guarded(
        STATE_ROOT, RELEASES_ROOT,
        transaction_id="tx-prodsys09-ro",
        candidate_version="1.1.0",
        candidate_expected_sha256=slots["1.1.0"][1],
        manifest_sha256=_sha("m09"),
        authorization_sha256=_sha("a09"),
        host_root=HOST_ROOT,
        ipc_unit=IPC_SERVICE_UNIT,
        recovery_unit=RECOVERY_SERVICE_UNIT,
        activate_unit=ACTIVATE_SERVICE_UNIT,
    )
    _sys("restart", IPC_SERVICE_UNIT)
    _wait_active(IPC_SERVICE_UNIT)
    accepted_writes = 0
    rejected_writes = 0
    rejection_codes: dict[str, int] = {}
    for i in range(12):
        resp = _ipc_request(IPC_SOCKET_PATH, {
            "schema": ha_ipc.REQUEST_SCHEMA, "operation": "submit",
            "action": "PREPARE", "target_release_id": f"homeassistant-2026.10.{i+1}",
        })
        if resp.get("accepted"):
            accepted_writes += 1
        else:
            rejected_writes += 1
            code = str(resp.get("code"))
            rejection_codes[code] = rejection_codes.get(code, 0) + 1
    ro_status = _ipc_request(IPC_SOCKET_PATH, {"schema": ha_ipc.REQUEST_SCHEMA, "operation": "status"})
    ha_tx_exists = (STATE_ROOT / "homeassistant-usb-upgrade.json").exists()
    results["PROD-SYS-09"] = {
        "ok": accepted_writes == 0 and rejected_writes == 12 and not ha_tx_exists and ro_status.get("accepted") is True,
        "accepted_writes": accepted_writes,
        "rejected_writes": rejected_writes,
        "rejection_codes": rejection_codes,
        "readonly_status_accepted": ro_status.get("accepted"),
        "ha_tx_file_created": ha_tx_exists,
    }

    # PROD-SYS-10: Real systemd Type=notify + WatchdogSec + hung-loop watchdog kill + trial-timeout exit 75 + fresh predecessor readiness.
    _write_units(watchdog_sec="2s")
    _reset_state(slots, "1.0.0")
    notify_props = _wait_active(IPC_SERVICE_UNIT, timeout=5.0)
    time.sleep(2.8)
    alive_past_wd = _show_props(IPC_SERVICE_UNIT, "ActiveState", "SubState", "MainPID", "NRestarts")
    wd_alive_ok = (
        notify_props.get("ActiveState") == "active"
        and alive_past_wd.get("ActiveState") == "active"
        and alive_past_wd.get("MainPID") == notify_props.get("MainPID")
    )

    (STATE_ROOT / ".stall-main-loop").write_text("1", encoding="utf-8")
    _sys("restart", IPC_SERVICE_UNIT)
    time.sleep(2.6)
    (STATE_ROOT / ".stall-main-loop").unlink(missing_ok=True)
    jres = subprocess.run(
        ["journalctl", "-u", IPC_SERVICE_UNIT, "-n", "30", "--no-pager"],
        capture_output=True, text=True, check=False,
    )
    watchdog_triggered = ("Watchdog timeout" in jres.stdout) or ("watchdog" in jres.stdout.lower())

    _reset_state(slots, "1.0.0")
    trial_self_update.issue_trial_systemd_guarded(
        STATE_ROOT, RELEASES_ROOT,
        transaction_id="tx-prodsys10-tout",
        candidate_version="1.1.0",
        candidate_expected_sha256=slots["1.1.0"][1],
        manifest_sha256=_sha("m10"),
        authorization_sha256=_sha("a10"),
        ttl_seconds=2,
        host_root=HOST_ROOT,
        ipc_unit=IPC_SERVICE_UNIT,
        recovery_unit=RECOVERY_SERVICE_UNIT,
        activate_unit=ACTIVATE_SERVICE_UNIT,
    )
    _sys("restart", IPC_SERVICE_UNIT)
    _wait_active(IPC_SERVICE_UNIT, timeout=5.0)
    time.sleep(2.8)
    _wait_active(IPC_SERVICE_UNIT, timeout=6.0)  # allow the official RestartSec=1s
    jres2 = subprocess.run(
        ["journalctl", "-u", IPC_SERVICE_UNIT, "-n", "40", "--no-pager"],
        capture_output=True, text=True, check=False,
    )
    exited_75 = "status=75" in jres2.stdout or "code=exited, status=75" in jres2.stdout
    post_timeout_launches = [json.loads(l) for l in LAUNCH_LOG.read_text().splitlines() if l.strip()]
    recovered_to_10 = bool(post_timeout_launches) and post_timeout_launches[-1]["version"] == "1.0.0"

    _write_units()
    _reset_state(slots, "1.0.0")
    fresh_props = _wait_active(IPC_SERVICE_UNIT, timeout=5.0)
    fresh_status = _ipc_request(IPC_SOCKET_PATH, {"schema": ha_ipc.REQUEST_SCHEMA, "operation": "status"})
    fresh_ok = (
        fresh_props.get("ActiveState") == "active"
        and fresh_props.get("SubState") == "running"
        and fresh_status.get("accepted") is True
    )

    results["PROD-SYS-10"] = {
        "ok": wd_alive_ok and watchdog_triggered and exited_75 and recovered_to_10 and fresh_ok,
        "notify_ready_and_watchdog_alive_past_2s": wd_alive_ok,
        "hung_main_loop_killed_by_systemd_watchdog": watchdog_triggered,
        "trial_timeout_exited_nonzero_75": exited_75,
        "post_timeout_restarted_accepted_1_0_0": recovered_to_10,
        "fresh_predecessor_notify_ready": fresh_ok,
    }

    # PROD-SYS-11 (NEW): Foreign controller cgroup / direct CLI rejected by official boot.main() with 0 restarts & 0 state mutation.
    _reset_state(slots, "1.0.0")
    trial_self_update.issue_trial_systemd_guarded(
        STATE_ROOT, RELEASES_ROOT,
        transaction_id="tx-prodsys11-neg",
        candidate_version="1.1.0",
        candidate_expected_sha256=slots["1.1.0"][1],
        manifest_sha256=_sha("m11"),
        authorization_sha256=_sha("a11"),
        host_root=HOST_ROOT,
        ipc_unit=IPC_SERVICE_UNIT,
        recovery_unit=RECOVERY_SERVICE_UNIT,
        activate_unit=ACTIVATE_SERVICE_UNIT,
    )
    before_act11 = (STATE_ROOT / trial_startup_contract.ACTIVATION_RECORD).read_bytes()
    before_pid11 = _wait_active(IPC_SERVICE_UNIT).get("MainPID")
    before_launches11 = LAUNCH_LOG.read_text()

    neg11_rows: list[dict[str, Any]] = []
    for cli_cmd in (boot.ACTIVATE_COMMAND, boot.RECOVERY_COMMAND, boot.RESUME_COMMAND):
        # Direct CLI outside expected controller unit.
        direct = subprocess.run(
            [sys.executable, "-I", str(runner_path), "--official-entry", "--", cli_cmd],
            capture_output=True, text=True, timeout=10.0, check=False,
        )
        neg11_rows.append({
            "via": "direct_cli",
            "cmd": cli_cmd,
            "rc": direct.returncode,
            "stderr": direct.stderr.strip(),
            "ok": direct.returncode == 1 and direct.stderr.strip() == "updater_controller_unit_mismatch",
        })
        # Foreign transient systemd service unit (capture exact error code via --pipe + journalctl fallback).
        _sys("reset-failed", FOREIGN_SERVICE_UNIT)
        foreign = subprocess.run(
            [
                "/usr/bin/systemd-run", "--wait", "--pipe", "--collect", "--quiet",
                f"--unit={FOREIGN_SERVICE_UNIT}",
                sys.executable, "-I", str(runner_path), "--official-entry", "--", cli_cmd,
            ],
            capture_output=True, text=True, timeout=15.0, check=False,
        )
        foreign_err = foreign.stderr.strip()
        if "updater_controller_unit_mismatch" not in foreign_err:
            j_for = subprocess.run(
                ["journalctl", "-u", FOREIGN_SERVICE_UNIT, "-n", "10", "--no-pager"],
                capture_output=True, text=True, check=False,
            )
            if "updater_controller_unit_mismatch" in j_for.stdout:
                foreign_err = "updater_controller_unit_mismatch"
        neg11_rows.append({
            "via": "foreign_systemd_unit",
            "cmd": cli_cmd,
            "rc": foreign.returncode,
            "stderr": foreign_err,
            "ok": foreign.returncode != 0 and "updater_controller_unit_mismatch" in foreign_err,
        })
    after_act11 = (STATE_ROOT / trial_startup_contract.ACTIVATION_RECORD).read_bytes()
    after_pid11 = _wait_active(IPC_SERVICE_UNIT).get("MainPID")
    after_launches11 = LAUNCH_LOG.read_text()
    results["PROD-SYS-11"] = {
        "ok": (
            all(r["ok"] for r in neg11_rows)
            and before_act11 == after_act11
            and before_pid11 == after_pid11
            and before_launches11 == after_launches11
        ),
        "cases": neg11_rows,
        "state_unchanged": before_act11 == after_act11,
        "ipc_restarts_zero": before_pid11 == after_pid11 and before_launches11 == after_launches11,
    }

    # PROD-SYS-12 (NEW): Non-socket-activated --serve-ipc rejected by official boot.main() with 0 ticket consumption.
    _reset_state(slots, "1.0.0")
    trial_self_update.issue_trial_systemd_guarded(
        STATE_ROOT, RELEASES_ROOT,
        transaction_id="tx-prodsys12-nosock",
        candidate_version="1.1.0",
        candidate_expected_sha256=slots["1.1.0"][1],
        manifest_sha256=_sha("m12"),
        authorization_sha256=_sha("a12"),
        host_root=HOST_ROOT,
        ipc_unit=IPC_SERVICE_UNIT,
        recovery_unit=RECOVERY_SERVICE_UNIT,
        activate_unit=ACTIVATE_SERVICE_UNIT,
    )
    launches_before12 = [json.loads(l) for l in LAUNCH_LOG.read_text().splitlines() if l.strip()]
    direct_ipc = subprocess.run(
        [sys.executable, "-I", str(runner_path), "--official-entry", "--", "--serve-ipc"],
        capture_output=True, text=True, timeout=10.0, check=False,
        env={"PATH": "/usr/sbin:/usr/bin:/sbin:/bin"},
    )
    snap12 = boot.readonly_inspect_state(STATE_ROOT)
    launches_after12 = [json.loads(l) for l in LAUNCH_LOG.read_text().splitlines() if l.strip()]
    cand_launches12 = [l for l in launches_after12 if l["version"] == "1.1.0"]
    results["PROD-SYS-12"] = {
        "ok": (
            direct_ipc.returncode == 1
            and direct_ipc.stderr.strip() == "updater_ipc_socket_activation_required"
            and snap12["trial"]["remaining_attempts"] == 1
            and len(launches_after12) == len(launches_before12)
            and len(cand_launches12) == 0
        ),
        "rc": direct_ipc.returncode,
        "stderr": direct_ipc.stderr.strip(),
        "remaining_attempts_after": snap12["trial"]["remaining_attempts"],
        "candidate_launches": len(cand_launches12),
    }

    # PROD-SYS-13 (R2-05 enhanced): Real activation failure (candidate 1.1.0 runs with bad IPC status) ->
    # activate.service revokes Step 1 & actively delegates to recovery.service (run #1, 1 IPC restart back to 1.0.0),
    # then activate.service exits 1 -> systemd OnFailure=recovery.service triggers run #2 (0 extra IPC restarts,
    # identical terminal state file SHA-256).
    _reset_state(slots, "1.0.0")
    tx13_id = "tx-prodsys13-deleg"
    (STATE_ROOT / ".bad-ipc-status-1.1.0").write_text("1", encoding="utf-8")
    trial_self_update.issue_trial_systemd_guarded(
        STATE_ROOT, RELEASES_ROOT,
        transaction_id=tx13_id,
        candidate_version="1.1.0",
        candidate_expected_sha256=slots["1.1.0"][1],
        manifest_sha256=_sha("m13"),
        authorization_sha256=_sha("a13"),
        host_root=HOST_ROOT,
        ipc_unit=IPC_SERVICE_UNIT,
        recovery_unit=RECOVERY_SERVICE_UNIT,
        activate_unit=ACTIVATE_SERVICE_UNIT,
    )
    act13_res = _sys("start", ACTIVATE_SERVICE_UNIT, timeout=30.0)
    # Wait for OnFailure=recovery.service to complete its 2nd (idempotent) execution!
    rec_wait_deadline = time.monotonic() + 6.0
    rec_runs13: list[dict[str, Any]] = []
    while time.monotonic() < rec_wait_deadline:
        rec_runs13 = [json.loads(l) for l in RECOVERY_LOG.read_text(encoding="utf-8").splitlines() if l.strip()]
        rec_state = _show_props(RECOVERY_SERVICE_UNIT, "ActiveState", "Result", "ExecMainStatus")
        if len(rec_runs13) >= 2 and rec_state.get("ActiveState") == "inactive":
            break
        time.sleep(0.1)
    snap13 = boot.readonly_inspect_state(STATE_ROOT)
    installed13 = json.loads((STATE_ROOT / trial_startup_contract.INSTALLED_RECORD).read_bytes())
    ipc13 = _wait_active(IPC_SERVICE_UNIT)
    status13 = _ipc_request(IPC_SOCKET_PATH, {"schema": ha_ipc.REQUEST_SCHEMA, "operation": "status"})
    rec13_props = _show_props(RECOVERY_SERVICE_UNIT, "Result", "ExecMainStatus")
    grant_cleaned13 = not (STATE_ROOT / trial_startup_contract.TRIAL_AUTHORIZATION_RECORD).exists()
    total_recovery_restarts13 = sum(int(r.get("ipc_restarts", 0)) for r in rec_runs13)
    idempotent_sha_ok = (
        len(rec_runs13) >= 2
        and rec_runs13[0]["act_sha_after"] is not None
        and rec_runs13[0]["act_sha_after"] == rec_runs13[1]["act_sha_before"] == rec_runs13[1]["act_sha_after"]
        and rec_runs13[0]["inst_sha_after"] is not None
        and rec_runs13[0]["inst_sha_after"] == rec_runs13[1]["inst_sha_before"] == rec_runs13[1]["inst_sha_after"]
        and rec_runs13[0]["ipc_restarts"] == 1
        and rec_runs13[1]["ipc_restarts"] == 0
    )

    # R2-05: Compute FULL-RUN cumulative systemctl lock audit across ALL 13 scenarios!
    audit_cumulative = [json.loads(line) for line in AUDIT_LOG.read_text(encoding="utf-8").splitlines() if line.strip()]
    cumulative_total_sys = [e for e in audit_cumulative if e["event"] == "exec_systemctl"]
    cumulative_inside_lock_sys = [e for e in cumulative_total_sys if e["state_dir_lock_held"]]
    cumulative_forbidden_sys = [e for e in audit_cumulative if e["event"] == "forbidden_systemctl_inside_state_dir_lock"]

    results["PROD-SYS-13"] = {
        "ok": (
            act13_res.returncode != 0
            and snap13["trial"] is None
            and snap13["logical_state"] == trial_startup_contract.STATE_NORMAL
            and snap13["accepted"]["version"] == "1.0.0"
            and installed13["updater_version"] == "1.0.0"
            and installed13["highest_accepted_version"] == "1.1.0"
            and rec13_props.get("Result") == "success"
            and rec13_props.get("ExecMainStatus") == "0"
            and ipc13.get("ActiveState") == "active"
            and status13.get("accepted") is True
            and grant_cleaned13
            and len(rec_runs13) == 2
            and total_recovery_restarts13 == 1
            and idempotent_sha_ok
            and len(cumulative_inside_lock_sys) == 0
        ),
        "original_transaction_id": tx13_id,
        "activate_unit_rc": act13_res.returncode,
        "recovery_unit_result": rec13_props,
        "recovery_executions": len(rec_runs13),
        "recovery_ipc_restarts": total_recovery_restarts13,
        "recovery_run_details": rec_runs13,
        "terminal_state_sha256_idempotent_across_onfailure": idempotent_sha_ok,
        "final_accepted_version": snap13["accepted"]["version"],
        "final_logical_state": snap13["logical_state"],
        "watermark_preserved": installed13["highest_accepted_version"],
        "grant_cleaned": grant_cleaned13,
        "ipc_healthy": status13.get("accepted") is True,
    }

    return {
        "host": {
            "platform": platform.platform(),
            "python": platform.python_version(),
            "systemd_version": _sys("--version").stdout.splitlines()[0] if _sys("--version").stdout else "unknown",
        },
        "official_entry_used": True,
        "cumulative_audit": {
            "total_systemctl_calls": len(cumulative_total_sys),
            "systemctl_calls_inside_state_dir_lock": len(cumulative_inside_lock_sys),
            "forbidden_systemctl_events": len(cumulative_forbidden_sys),
        },
        "product_sha256": {
            "tools/n3w_t1_core_updater_bootstrap.py": _sha_file(TOOLS_DIR / "n3w_t1_core_updater_bootstrap.py"),
            "tools/n3w_t1_core_updater_self_update.py": _sha_file(TOOLS_DIR / "n3w_t1_core_updater_self_update.py"),
            "tools/n3w_t1_core_updater_ha_ipc.py": _sha_file(TOOLS_DIR / "n3w_t1_core_updater_ha_ipc.py"),
            "tools/n3w_t1_core_updater_v2_state.py": _sha_file(TOOLS_DIR / "n3w_t1_core_updater_v2_state.py"),
            "tools/n3w_t1_core_updater_ha_recovery_deploy.py": _sha_file(TOOLS_DIR / "n3w_t1_core_updater_ha_recovery_deploy.py"),
            "infra/n3w-t1/systemd/n3w-t1-updater-activate.service": _sha_file(
                SYSTEMD_TEMPLATES_DIR / "n3w-t1-updater-activate.service"
            ),
            "infra/n3w-t1/systemd/n3w-t1-updater-recovery.service": _sha_file(
                SYSTEMD_TEMPLATES_DIR / "n3w-t1-updater-recovery.service"
            ),
            "infra/n3w-t1/systemd/n3w-t1-ha-ota-ipc.service": _sha_file(
                SYSTEMD_TEMPLATES_DIR / "n3w-t1-ha-ota-ipc.service"
            ),
        },
        "isolated_units_template_keys": sorted(units_text.keys()),
        "scenarios": results,
        "pass_count": sum(1 for v in results.values() if v["ok"]),
        "total_count": len(results),
    }


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--official-entry", action="store_true")
    parser.add_argument("--fault-helper", action="store_true")
    parser.add_argument("--write-evidence", type=Path, default=None)
    parser.add_argument("cli_args", nargs=argparse.REMAINDER)
    args = parser.parse_args()

    if args.official_entry:
        forwarded = args.cli_args[1:] if args.cli_args[:1] == ["--"] else args.cli_args
        return _run_official_entry(forwarded)
    if args.fault_helper:
        return _run_fault_helper()

    if os.geteuid() != 0:
        print("ERROR: isolated systemd product verifier requires root (run via sudo)", file=sys.stderr)
        return 2

    report: dict[str, Any] = {}
    run_error: str | None = None
    try:
        report = run_all_scenarios()
    except Exception as exc:
        run_error = f"{type(exc).__name__}: {exc}"
    finally:
        cleanup = _cleanup_all()

    report["run_error"] = run_error
    report["cleanup"] = cleanup
    cum = report.get("cumulative_audit", {})
    all_ok = (
        run_error is None
        and report.get("pass_count") == report.get("total_count") == 13
        and cum.get("systemctl_calls_inside_state_dir_lock") == 0
        and cum.get("forbidden_systemctl_events") == 0
        and cum.get("total_systemctl_calls", 0) >= 1
        and cleanup.get("cleanup_ok") is True
    )
    report["overall_pass"] = all_ok

    rendered = json.dumps(report, indent=2, sort_keys=True) + "\n"
    if args.write_evidence is not None:
        args.write_evidence.parent.mkdir(parents=True, exist_ok=True)
        args.write_evidence.write_text(rendered, encoding="utf-8")
    print(rendered)
    return 0 if all_ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
