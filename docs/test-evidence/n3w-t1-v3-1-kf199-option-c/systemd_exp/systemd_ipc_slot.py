#!/usr/bin/env python3
"""Minimal socket-activated launcher & slot server for real systemd SYS-01..SYS-05.

Reuses option_c_prototype.py directly (3 derived states, 2 lock classes only).
Strictly isolated to /tmp/n3w-kf199-exp and n3w-kf199-exp-* runtime units.
"""

from __future__ import annotations

import argparse
import json
import os
import signal
import socket
import subprocess
import sys
import time
from pathlib import Path

EXP_PARENT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(EXP_PARENT))
import option_c_prototype as proto  # noqa: E402

IPC_UNIT = "n3w-kf199-exp-ipc.service"


def systemd_main_pid(unit: str = IPC_UNIT) -> int:
    out = subprocess.check_output(
        ["systemctl", "show", "-p", "MainPID", "--value", unit],
        text=True,
        timeout=5,
    ).strip()
    return int(out) if out.isdigit() else 0


def check_systemd_ipc_admission(
    state_root: Path,
    releases_root: Path,
    socket_path: Path,
    *,
    self_slot_path: Path,
    self_version: str,
    dir_fd: int,
) -> None:
    """SYS-05: Real-time disk + systemd MainPID + fd/3 listener inode + binary SHA256 admission."""
    # Reuse Option C core state + binary digest + dir_fsync checks via channel="cli" core logic,
    # then enforce real systemd MainPID & fd/3 socket activation ownership!
    proto.check_realtime_write_admission(
        state_root,
        releases_root,
        self_slot_path=self_slot_path,
        self_version=self_version,
        channel="cli",
        cli_explicit_host_call=True,
        dir_fd=dir_fd,
    )
    main_pid = systemd_main_pid(IPC_UNIT)
    if main_pid <= 0 or main_pid != os.getpid():
        raise proto.OptionCError("updater_ipc_not_official_instance")
    # Verify fd/3 belongs to the systemd-activated ListenStream socket inode
    try:
        fd3_target = os.readlink(f"/proc/{main_pid}/fd/3")
    except OSError as exc:
        raise proto.OptionCError("updater_ipc_not_official_instance") from exc
    if not (fd3_target.startswith("socket:[") and fd3_target.endswith("]")):
        raise proto.OptionCError("updater_ipc_not_official_instance")
    fd3_inode = fd3_target[len("socket:[") : -1]
    live_id = proto.inspect_process_identity(
        main_pid,
        expected_slot_path=self_slot_path,
        expected_slot_sha256=proto.sha256_file(self_slot_path.resolve(strict=True)),
        expected_socket_path=socket_path,
    )
    if live_id.socket_inode != fd3_inode:
        raise proto.OptionCError("updater_ipc_not_official_instance")


def _append_jsonl(path: Path, entry: dict) -> None:
    line = (json.dumps(entry, sort_keys=True, separators=(",", ":")) + "\n").encode("utf-8")
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o644)
    try:
        os.write(fd, line)
        os.fsync(fd)
    finally:
        os.close(fd)


def run_launcher(args: argparse.Namespace) -> int:
    """Exec into verified accepted/candidate slot preserving systemd socket activation fd 3."""
    if os.environ.get("LISTEN_PID") != str(os.getpid()) or os.environ.get("LISTEN_FDS") != "1":
        print("ha_ota_ipc_socket_activation_required", file=sys.stderr)
        return 2
    decision = proto.consume_for_ipc_launch(args.state_root, args.releases_root)
    slot = decision["slot"]
    slot_path = Path(decision["slot_path"]).resolve(strict=True)
    # Keep fd 3 inheritable across execv so MainPID and LISTEN_PID remain identical!
    os.set_inheritable(3, True)
    cmd = [
        sys.executable,
        str(slot_path),
        "--maint-root",
        str(args.maint_root),
        "--state-root",
        str(args.state_root),
        "--releases-root",
        str(args.releases_root),
        "--socket-path",
        str(args.socket_path),
        "--launch-log",
        str(args.launch_log),
        "--version",
        slot["version"],
    ]
    if decision["trial_tx_id"] is not None:
        cmd.extend(["--trial-tx-id", decision["trial_tx_id"]])
    os.execv(sys.executable, cmd)
    return 1


def write_sd_slot_script(releases_root: Path, version: str) -> tuple[Path, str]:
    """Generate a minimal socket-activated slot executable (uses fd 3, never unlinks socket!)."""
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
import systemd_ipc_slot as sdmod

def main() -> int:
    p = argparse.ArgumentParser()
    p.add_argument("--maint-root", type=Path, required=True)
    p.add_argument("--state-root", type=Path, required=True)
    p.add_argument("--releases-root", type=Path, required=True)
    p.add_argument("--socket-path", type=Path, required=True)
    p.add_argument("--launch-log", type=Path, required=True)
    p.add_argument("--version", required=True)
    p.add_argument("--trial-tx-id", default=None)
    p.add_argument("--rogue-bind", action="store_true", default=False)
    args = p.parse_args()
    self_path = Path(__file__).resolve(strict=True)
    sdmod._append_jsonl(args.launch_log, {{
        "version": args.version, "pid": os.getpid(), "trial_tx_id": args.trial_tx_id, "ts": time.time(),
    }})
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
    slow_stop_flag = args.state_root / ".slow-stop-delay"
    def _on_term(_s, _f):
        nonlocal stop
        if slow_stop_flag.exists():
            try:
                delay = float(slow_stop_flag.read_text().strip())
                time.sleep(min(delay, 3.0))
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
                req = json.loads(raw.decode("utf-8"))
                op = req.get("operation")
                if op in proto.READONLY_IPC_OPERATIONS:
                    snap = proto.readonly_inspect_state(args.state_root)
                    resp = {{
                        "accepted": True, "code": op, "version": args.version, "pid": os.getpid(),
                        "logical_state": snap["logical_state"], "trial_tx_id": args.trial_tx_id,
                    }}
                elif op == "submit_manager_upgrade":
                    try:
                        with proto.ordered_locks(args.maint_root, args.state_root) as dir_fd:
                            sdmod.check_systemd_ipc_admission(
                                args.state_root, args.releases_root, args.socket_path,
                                self_slot_path=self_path, self_version=args.version, dir_fd=dir_fd,
                            )
                            tx = {{
                                "component": "manager", "status": "QUEUED",
                                "authorization_id": str(req.get("authorization_id", "AUTH-SD")),
                                "registered_by_pid": os.getpid(), "registered_by_version": args.version,
                            }}
                            proto.atomic_write_json(args.state_root, dir_fd, proto.BUSINESS_TX_FILE, tx)
                        resp = {{"accepted": True, "code": "registered", "pid": os.getpid(), "version": args.version}}
                    except proto.OptionCError as err:
                        resp = {{"accepted": False, "code": err.code, "pid": os.getpid()}}
                else:
                    resp = {{"accepted": False, "code": "operation_not_allowed"}}
                conn.sendall((json.dumps(resp, sort_keys=True) + "\\n").encode("utf-8"))
    finally:
        # Under systemd Socket Activation, NEVER unlink the systemd-owned socket path!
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


def run_recovery_oneshot(args: argparse.Namespace) -> int:
    """Oneshot recovery entrypoint for SYS-01 serialization verification."""
    log_path = args.recovery_log
    t_enter = time.monotonic()
    _append_jsonl(log_path, {"event": "enter", "pid": os.getpid(), "ts": t_enter})
    if args.dwell_seconds > 0:
        time.sleep(args.dwell_seconds)
    t_exit = time.monotonic()
    _append_jsonl(log_path, {"event": "exit", "pid": os.getpid(), "ts": t_exit})
    return 0


def main() -> int:
    p = argparse.ArgumentParser()
    p.add_argument("--mode", choices=("launch-ipc", "recover-oneshot"), required=True)
    p.add_argument("--maint-root", type=Path, required=True)
    p.add_argument("--state-root", type=Path, required=True)
    p.add_argument("--releases-root", type=Path, required=True)
    p.add_argument("--socket-path", type=Path, required=True)
    p.add_argument("--launch-log", type=Path, required=True)
    p.add_argument("--recovery-log", type=Path, default=None)
    p.add_argument("--dwell-seconds", type=float, default=0.35)
    args = p.parse_args()
    if args.mode == "launch-ipc":
        return run_launcher(args)
    return run_recovery_oneshot(args)


if __name__ == "__main__":
    raise SystemExit(main())
