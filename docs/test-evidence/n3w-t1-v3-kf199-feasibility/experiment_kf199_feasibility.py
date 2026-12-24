#!/usr/bin/env python3
"""Minimal isolated feasibility experiment for V3.0 KF-199 execution handoff.

Runs real child processes in a private /dev/shm temp directory and never edits
product files or touches host systemd/Docker/T1 state.
"""

from __future__ import annotations

import ctypes
import hashlib
import inspect
import json
import os
import platform
import signal
import socket
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from zipfile import ZipFile

ROOT = Path(__file__).resolve().parents[3]
TOOLS = ROOT / "tools"
if str(TOOLS) not in sys.path:
    sys.path.insert(0, str(TOOLS))

import n3w_t1_core_updater_bootstrap as boot  # noqa: E402

PR_SET_PDEATHSIG = 1
PR_SET_CHILD_SUBREAPER = 36
PR_SET_NO_NEW_PRIVS = 38


def _write_json(path: Path, data: dict) -> None:
    path.write_text(json.dumps(data, sort_keys=True) + "\n", encoding="utf-8")
    path.chmod(0o600)


def _count_lines(path: Path) -> int:
    if not path.exists():
        return 0
    return sum(1 for line in path.read_text(encoding="utf-8").splitlines() if line.strip())


def _build_fixture(base: Path, *, serve_socket: bool = False) -> tuple[Path, Path, Path, Path, Path, Path]:
    state = base / "state"
    state.mkdir(mode=0o700)
    releases = base / "releases"
    prev_marker = base / "predecessor_exec.log"
    cand_marker = base / "candidate_exec.log"

    def make_pyz(version: str, label: str, marker: Path) -> Path:
        pyz = releases / version / "ha-recovery.pyz"
        pyz.parent.mkdir(parents=True, exist_ok=True)
        if serve_socket:
            code = f"""
import json, os, socket, sys
with open({str(marker)!r}, "a", encoding="utf-8") as f:
    f.write(f"{{os.getpid()}}\\n")
    f.flush()
    os.fsync(f.fileno())
if "--serve-ipc" in sys.argv[1:] and os.environ.get("LISTEN_PID") == str(os.getpid()) and os.environ.get("LISTEN_FDS") == "1":
    sock = socket.socket(fileno=3)
    sock.settimeout(5.0)
    try:
        conn, _ = sock.accept()
        with conn:
            req = conn.recv(4096)
            resp = json.dumps({{
                "schema": "gh.n3w-t1-ha-ota-ipc-response/1",
                "accepted": True,
                "code": "status",
                "phase": "DISCOVERED",
                "progress_percent": None,
                "error_code": None,
                "slot": {label!r},
            }}) + "\\n"
            conn.sendall(resp.encode("utf-8"))
        # Stay alive briefly if instructed to test parent SIGKILL while running.
        if os.environ.get("KF199_HOLD_OPEN") == "1":
            import time
            time.sleep(10.0)
    finally:
        sock.close()
else:
    print({label!r}, flush=True)
"""
        else:
            code = f"""
import os
with open({str(marker)!r}, "a", encoding="utf-8") as f:
    f.write(f"{{os.getpid()}}\\n")
    f.flush()
    os.fsync(f.fileno())
print({label!r}, flush=True)
"""
        with ZipFile(pyz, "w") as zf:
            zf.writestr("__main__.py", code)
        pyz.chmod(0o644)
        return pyz

    prev_pyz = make_pyz("0.1.0", "accepted predecessor process", prev_marker)
    cand_pyz = make_pyz("0.2.0", "trial candidate process", cand_marker)
    prev_sha = hashlib.sha256(prev_pyz.read_bytes()).hexdigest()
    cand_sha = hashlib.sha256(cand_pyz.read_bytes()).hexdigest()
    boot_sha = boot._boot_sha256()

    _write_json(state / boot.INSTALLED_RECORD, {
        "schema": boot.INSTALLED_SCHEMA,
        "updater_version": "0.1.0",
        "updater_pyz_sha256": prev_sha,
        "highest_accepted_version": "0.2.0",
    })
    _write_json(state / boot.ACTIVATION_RECORD, {
        "schema": boot.ACTIVATION_SCHEMA,
        "phase": "TRIAL",
        "accepted": {"version": "0.1.0", "pyz_sha256": prev_sha},
        "transaction": {
            "candidate": {"version": "0.2.0", "pyz_sha256": cand_sha},
            "authorization_sha256": "c" * 64,
            "manifest_sha256": "d" * 64,
            "boot_sha256": boot_sha,
            "deadline_monotonic": int(time.monotonic() + 120),
        },
    })
    return state, releases, prev_pyz, cand_pyz, prev_marker, cand_marker


def _owner_script() -> str:
    return """
import os, sys, time
from pathlib import Path
sys.path.insert(0, sys.argv[1])
import n3w_t1_core_updater_bootstrap as b

state, releases = Path(sys.argv[2]), Path(sys.argv[3])
mode = sys.argv[4]

if mode == "recovery_lock":
    with b._controller(state):
        with b._locked_state(state) as d:
            rec = b._required_activation(d)
            b._write_record(state, d, b.ACTIVATION_RECORD, {**rec, "phase": "SWITCHING"})
        print("ready", flush=True)
        sys.stdin.read()
    sys.exit(0)

if mode == "fork_atfork":
    active_fds = set()
    def _close_in_child():
        for fd in list(active_fds):
            try:
                os.close(fd)
            except OSError:
                pass
        active_fds.clear()
    os.register_at_fork(after_in_child=_close_in_child)
    from contextlib import contextmanager
    @contextmanager
    def _tracked_permit(root):
        d = b._private_directory(root)
        active_fds.add(d)
        try:
            fd = os.open(b.SWITCH_LOCK, os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC, 0o600, dir_fd=d)
            active_fds.add(fd)
            try:
                import fcntl
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                yield
            finally:
                active_fds.discard(fd)
                os.close(fd)
        finally:
            active_fds.discard(d)
            os.close(d)
    b._switch_permit = _tracked_permit

class DummyRuntime:
    def verify_slot(self, path):
        return {}
    def restart_ipc(self):
        if mode in ("fork", "fork_atfork"):
            pid = os.fork()
            if pid == 0:
                os.close(1)
                sys.stdin.read()
                os._exit(0)
        print("ready", flush=True)
        sys.stdin.read()
        os._exit(0)

b.activate_trial(state, releases, DummyRuntime(), host_root=state.parent)
"""


def _launch_script(*, recheck_before_exec: bool = False) -> str:
    return f"""
import os, sys, time
from pathlib import Path
sys.path.insert(0, sys.argv[1])
import n3w_t1_core_updater_bootstrap as b

state, releases = Path(sys.argv[2]), Path(sys.argv[3])
target_line, owner_pid, mode = int(sys.argv[4]), int(sys.argv[5]), sys.argv[6]
target_fn = b.main if mode == "exec" else b.select_updater

def stop(frame, event, arg):
    if owner_pid > 1 and target_line > 0 and event == "line" and frame.f_lineno == target_line and frame.f_code is target_fn.__code__:
        sys.settrace(None)
        os.kill(owner_pid, 9)
        for _ in range(400):
            try:
                with b._switch_permit(state):
                    print("confirmed_free", file=sys.stderr, flush=True)
                break
            except b.SwitchPermitBusy:
                time.sleep(0.005)
        else:
            raise RuntimeError("switch permit did not release")
    return stop

if {recheck_before_exec!r}:
    orig_execv = os.execv
    def checked_execv(path, argv):
        if "--serve-ipc" in argv and "0.2.0" in " ".join(argv):
            try:
                with b._switch_permit(state):
                    # Permit became free before exec -> refuse candidate!
                    raise b.BootstrapError("recheck_saw_permit_free")
            except b.SwitchPermitBusy:
                pass
            if mode == "exec" and owner_pid > 1:
                # Simulate activator dying AFTER the final permit check and BEFORE kernel execve.
                os.kill(owner_pid, 9)
                for _ in range(400):
                    try:
                        with b._switch_permit(state):
                            print("confirmed_free", file=sys.stderr, flush=True)
                        break
                    except b.SwitchPermitBusy:
                        time.sleep(0.005)
                else:
                    raise RuntimeError("switch permit did not release")
        return orig_execv(path, argv)
    os.execv = checked_execv

if not ({recheck_before_exec!r} and mode == "exec"):
    sys.settrace(stop)
sys.exit(b.main(["--serve-ipc"], state_root=state, releases=releases))
"""


def _run_cut_case(
    exp_dir: Path,
    cut: str,
    *,
    owner_mode: str | None = None,
    recheck_before_exec: bool = False,
) -> dict:
    with tempfile.TemporaryDirectory(dir=exp_dir, prefix=f"cut-{cut}-") as td:
        base = Path(td)
        base.chmod(0o755)
        state, releases, _prev_pyz, _cand_pyz, prev_marker, cand_marker = _build_fixture(base)
        marks = {
            "before": "with _switch_permit(state_root)",
            "after": "path = _verified_pyz(releases, target)",
            "written": 'return path, "VERIFYING"',
            "exec": "os.execv(sys.executable",
        }
        line = 0
        if cut in marks:
            fn = boot.main if cut == "exec" else boot.select_updater
            lines, start = inspect.getsourcelines(fn)
            matches = [start + i for i, text in enumerate(lines) if marks[cut] in text]
            assert len(matches) == 1, f"expected 1 match for {cut}, got {matches}"
            line = matches[0]

        actual_owner_mode = owner_mode or cut
        owner_cmd = [sys.executable, "-c", _owner_script(), str(TOOLS), str(state), str(releases), actual_owner_mode]
        owner = subprocess.Popen(
            owner_cmd, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True
        )
        second_stdout = None
        try:
            ready = owner.stdout.readline().strip()
            assert ready == "ready", f"owner failed to reach ready for {cut}: {ready!r} err={owner.stderr.read()!r}"
            phase_before = json.loads((state / boot.ACTIVATION_RECORD).read_bytes())["phase"]
            assert phase_before == "SWITCHING", f"unexpected phase {phase_before}"

            if cut == "fork":
                # Kill parent activator while forked child inherits the lock FD.
                owner.kill()
                owner.wait(timeout=4)
                time.sleep(0.05)

            launch_cmd = [
                sys.executable, "-c", _launch_script(recheck_before_exec=recheck_before_exec),
                str(TOOLS), str(state), str(releases), str(line), str(owner.pid), cut,
            ]
            # For fork_atfork, run as a fork cut after killing parent.
            if owner_mode == "fork_atfork":
                owner.kill()
                owner.wait(timeout=4)
                time.sleep(0.05)
                launch_cmd = [
                    sys.executable, "-c", _launch_script(recheck_before_exec=recheck_before_exec),
                    str(TOOLS), str(state), str(releases), "0", "0", "normal",
                ]

            proc = subprocess.run(launch_cmd, capture_output=True, text=True, timeout=6, check=False)
            confirmed_free = "confirmed_free" in proc.stderr
            if cut == "normal":
                second = subprocess.run(
                    [sys.executable, "-c", _launch_script(), str(TOOLS), str(state), str(releases), "0", "0", "normal"],
                    capture_output=True, text=True, timeout=6, check=True,
                )
                second_stdout = second.stdout.strip()
        finally:
            try:
                owner.stdin.close()
            except OSError:
                pass
            if owner.poll() is None:
                owner.kill()
            owner.wait(timeout=4)
            # Note: any forked sleeper inheriting stdin gets EOF once stdin closes.
            time.sleep(0.05)
            owner.stdout.close()
            owner.stderr.close()

        cand_execs = _count_lines(cand_marker)
        prev_execs = _count_lines(prev_marker)
        final_phase = json.loads((state / boot.ACTIVATION_RECORD).read_bytes())["phase"]
        return {
            "cut": cut if owner_mode is None else owner_mode,
            "recheck_before_exec": recheck_before_exec,
            "confirmed_free": confirmed_free,
            "candidate_execs": cand_execs,
            "predecessor_execs": prev_execs,
            "second_launch": second_stdout,
            "final_phase": final_phase,
            "launch_rc": proc.returncode,
            "launch_stderr": proc.stderr.strip(),
            "pass_v3": (
                (cand_execs == 1 and second_stdout == "accepted predecessor process")
                if cut == "normal" and owner_mode is None
                else (cand_execs == 0 and prev_execs == 1)
            ),
        }


def _exp3_predecessor_only_cut(exp_dir: Path, cut: str) -> dict:
    """Verify predecessor-only independent launcher NEVER executes candidate."""
    with tempfile.TemporaryDirectory(dir=exp_dir, prefix=f"p3-indep-{cut}-") as td:
        base = Path(td)
        base.chmod(0o755)
        state, releases, _prev_pyz, _cand_pyz, prev_marker, cand_marker = _build_fixture(base)
        owner = subprocess.Popen(
            [sys.executable, "-c", _owner_script(), str(TOOLS), str(state), str(releases),
             "fork" if cut == "fork" else ("recovery_lock" if cut == "recovery_lock" else "normal")],
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
        )
        try:
            assert owner.stdout.readline().strip() == "ready"
            if cut in ("fork", "after_kill"):
                owner.kill()
                owner.wait(timeout=4)
                time.sleep(0.05)

            # Strict predecessor-only IPC selector: never probes _switch_permit to run candidate.
            launcher = """
import os, sys
from pathlib import Path
sys.path.insert(0, sys.argv[1])
import n3w_t1_core_updater_bootstrap as b
state, releases = Path(sys.argv[2]), Path(sys.argv[3])
with b._locked_state(state) as d:
    record = b._required_activation(d)
    phase = record["phase"]
    installed = b._validated_installation(d, record, repairing=phase in b.ACTIVE_PHASES - {"RESTORING"})
    predecessor = b._verified_pyz(releases, b.Slot.read(record["accepted"]))
    if phase in b.ACTIVE_PHASES - {"RESTORING"}:
        b._mark_restoring(state, d, record, installed)
os.execv(sys.executable, (sys.executable, "-I", str(predecessor), "--serve-ipc"))
"""
            res = subprocess.run(
                [sys.executable, "-c", launcher, str(TOOLS), str(state), str(releases)],
                capture_output=True, text=True, timeout=6, check=True,
            )
            _ = res
        finally:
            try:
                owner.stdin.close()
            except OSError:
                pass
            if owner.poll() is None:
                owner.kill()
            owner.wait(timeout=4)
            time.sleep(0.05)
            owner.stdout.close()
            owner.stderr.close()

        cand_execs = _count_lines(cand_marker)
        prev_execs = _count_lines(prev_marker)
        final_phase = json.loads((state / boot.ACTIVATION_RECORD).read_bytes())["phase"]
        return {
            "cut": f"indep_{cut}",
            "candidate_execs": cand_execs,
            "predecessor_execs": prev_execs,
            "final_phase": final_phase,
            "pass_v3": cand_execs == 0 and prev_execs == 1,
        }


def _exp3_activator_owned_trial(exp_dir: Path, scenario: str) -> dict:
    """Prototype Path 1: activator spawns trial child bound with PR_SET_PDEATHSIG(SIGKILL)."""
    libc = ctypes.CDLL("libc.so.6", use_errno=True)
    # Become child subreaper so orphaned trial children reparent to this runner and we can verify exact waitpid status.
    rc_sub = libc.prctl(PR_SET_CHILD_SUBREAPER, 1, 0, 0, 0)
    assert rc_sub == 0, f"PR_SET_CHILD_SUBREAPER failed errno={ctypes.get_errno()}"

    with tempfile.TemporaryDirectory(dir=exp_dir, prefix=f"p3-own-{scenario}-") as td:
        base = Path(td)
        base.chmod(0o755)
        state, releases, _prev_pyz, cand_pyz, prev_marker, cand_marker = _build_fixture(base, serve_socket=True)
        sock_path = base / "trial-ota.sock"
        child_pid_file = base / "trial_child.pid"

        parent_script = """
import ctypes, json, os, signal, socket, sys, time
from pathlib import Path
sys.path.insert(0, sys.argv[1])
import n3w_t1_core_updater_bootstrap as b

state, releases, cand_pyz, sock_path, child_pid_file = map(Path, sys.argv[2:7])
scenario = sys.argv[7]
PR_SET_PDEATHSIG = 1
PR_SET_NO_NEW_PRIVS = 38
libc = ctypes.CDLL("libc.so.6", use_errno=True)

active_fds = set()
def _close_locks_in_child():
    for fd in list(active_fds):
        try:
            os.close(fd)
        except OSError:
            pass
    active_fds.clear()
os.register_at_fork(after_in_child=_close_locks_in_child)

def _open_listener(path: Path) -> socket.socket:
    s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    s.bind(str(path))
    os.chmod(path, 0o600)
    s.listen(4)
    return s

with b._controller(state), b._switch_permit(state):
    with b._locked_state(state) as d:
        rec = b._required_activation(d)
        b._write_record(state, d, b.ACTIVATION_RECORD, {**rec, "phase": "SWITCHING"})
    if scenario == "before_fork":
        print("kill_me_now", flush=True)
        time.sleep(10.0)
        os._exit(1)

    listener = _open_listener(sock_path)
    parent_pid = os.getpid()
    r_armed, w_armed = os.pipe()
    r_go, w_go = os.pipe()

    pid = os.fork()
    if pid == 0:
        try:
            os.close(r_armed)
            os.close(w_go)
            if scenario == "after_fork_before_prctl":
                os.write(w_armed, b"pre_prctl\\n")
                os.close(w_armed)
                # Wait until coordinator kills parent and releases barrier.
                os.read(r_go, 16)
                os.close(r_go)
            if libc.prctl(PR_SET_PDEATHSIG, signal.SIGKILL, 0, 0, 0) != 0:
                os._exit(126)
            if os.getppid() != parent_pid:
                os._exit(127)
            if scenario == "after_prctl_before_exec":
                os.write(w_armed, b"post_prctl\\n")
                os.close(w_armed)
                # Wait here until parent is SIGKILL'd -> kernel must SIGKILL us immediately.
                time.sleep(10.0)
                os._exit(125)
            os.close(w_armed)
            os.close(r_go)
            libc.prctl(PR_SET_NO_NEW_PRIVS, 1, 0, 0, 0)
            os.set_inheritable(listener.fileno(), True)
            if listener.fileno() != 3:
                os.dup2(listener.fileno(), 3)
                os.set_inheritable(3, True)
                os.close(listener.fileno())
            env = {
                "PATH": "/usr/sbin:/usr/bin:/sbin:/bin",
                "LC_ALL": "C",
                "LISTEN_PID": str(os.getpid()),
                "LISTEN_FDS": "1",
            }
            if scenario == "while_candidate_running":
                env["KF199_HOLD_OPEN"] = "1"
            os.execve(sys.executable, [sys.executable, "-I", str(cand_pyz), "--serve-ipc"], env)
        except BaseException:
            os._exit(124)

    os.close(w_armed)
    os.close(r_go)
    listener.close()
    child_pid_file.write_text(str(pid), encoding="utf-8")

    if scenario in ("after_fork_before_prctl", "after_prctl_before_exec"):
        msg = os.read(r_armed, 64).decode("ascii").strip()
        os.close(r_armed)
        print(f"kill_me_now:{msg}:{pid}", flush=True)
        # Keep w_go open until runner kills us; then kernel closes w_go so pre-prctl child resumes!
        time.sleep(10.0)
        os._exit(1)

    os.close(r_armed)
    os.close(w_go)

    # Normal or while_candidate_running: probe status over Unix socket.
    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as cli:
        cli.settimeout(3.0)
        cli.connect(str(sock_path))
        cli.sendall(b'{"schema":"gh.n3w-t1-ha-ota-ipc-request/1","operation":"status"}\\n')
        cli.shutdown(socket.SHUT_WR)
        raw = cli.recv(4096)
    status = json.loads(raw.decode("utf-8"))
    assert status.get("accepted") is True and status.get("code") == "status", f"bad status {status}"
    if scenario == "while_candidate_running":
        print(f"kill_me_now:running:{pid}", flush=True)
        time.sleep(10.0)
        os._exit(1)

    _, exit_status = os.waitpid(pid, 0)
    print(json.dumps({"ok": True, "child_rc": exit_status, "slot": status.get("slot")}), flush=True)
"""
        proc = subprocess.Popen(
            [sys.executable, "-c", parent_script, str(TOOLS), str(state), str(releases),
             str(cand_pyz), str(sock_path), str(child_pid_file), scenario],
            stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
        )
        child_exit = None
        child_pid = None
        normal_info = None
        try:
            line = proc.stdout.readline().strip()
            if scenario == "normal_trial":
                normal_info = json.loads(line)
                proc.wait(timeout=5)
                assert proc.returncode == 0, f"normal_trial failed: {proc.stderr.read()}"
            else:
                assert line.startswith("kill_me_now"), f"unexpected line {line!r} err={proc.stderr.read()!r}"
                os.kill(proc.pid, signal.SIGKILL)
                proc.wait(timeout=5)
                if child_pid_file.exists():
                    child_pid = int(child_pid_file.read_text(encoding="utf-8").strip())
                    # Reap reparented child (we are subreaper).
                    deadline = time.monotonic() + 3.0
                    while time.monotonic() < deadline:
                        wpid, wstatus = os.waitpid(child_pid, os.WNOHANG)
                        if wpid == child_pid:
                            if os.WIFSIGNALED(wstatus):
                                child_exit = -os.WTERMSIG(wstatus)
                            else:
                                child_exit = os.WEXITSTATUS(wstatus)
                            break
                        time.sleep(0.01)
                    else:
                        # Cleanup safety if test ever failed.
                        try:
                            os.kill(child_pid, signal.SIGKILL)
                        except ProcessLookupError:
                            pass
                        os.waitpid(child_pid, 0)
                        child_exit = "TIMEOUT_STILL_ALIVE"
        finally:
            if proc.poll() is None:
                proc.kill()
                proc.wait(timeout=5)
            # Reap any unexpected strays reparented to us.
            while True:
                try:
                    wpid, _ = os.waitpid(-1, os.WNOHANG)
                    if wpid == 0:
                        break
                except ChildProcessError:
                    break
            proc.stdout.close()
            proc.stderr.close()

        cand_execs = _count_lines(cand_marker)
        prev_execs = _count_lines(prev_marker)
        if scenario == "normal_trial":
            passed = cand_execs == 1 and prev_execs == 0 and bool(normal_info and normal_info.get("ok"))
        elif scenario == "while_candidate_running":
            passed = cand_execs == 1 and child_exit == -9
        elif scenario == "after_prctl_before_exec":
            passed = cand_execs == 0 and child_exit == -9
        elif scenario == "after_fork_before_prctl":
            passed = cand_execs == 0 and child_exit == 127
        elif scenario == "before_fork":
            passed = cand_execs == 0 and child_pid is None
        else:
            passed = False

        return {
            "scenario": scenario,
            "activator_rc": proc.returncode,
            "child_pid": child_pid,
            "child_exit": child_exit,
            "candidate_execs": cand_execs,
            "predecessor_execs": prev_execs,
            "normal_info": normal_info,
            "pass_v3": passed,
        }


def main() -> int:
    with tempfile.TemporaryDirectory(dir="/dev/shm", prefix="kf199-exp-") as root_td:
        exp_dir = Path(root_td)
        exp_dir.chmod(0o755)

        exp1 = [
            _run_cut_case(exp_dir, cut)
            for cut in ("normal", "recovery_lock", "before", "after", "written", "exec", "fork")
        ]
        exp2 = [
            _run_cut_case(exp_dir, "fork", owner_mode="fork_atfork", recheck_before_exec=True),
            _run_cut_case(exp_dir, "after", recheck_before_exec=True),
            _run_cut_case(exp_dir, "written", recheck_before_exec=True),
            _run_cut_case(exp_dir, "exec", recheck_before_exec=True),
        ]
        exp3_indep = [
            _exp3_predecessor_only_cut(exp_dir, cut)
            for cut in ("recovery_lock", "normal", "after_kill", "fork")
        ]
        exp3_owned = [
            _exp3_activator_owned_trial(exp_dir, sc)
            for sc in (
                "before_fork",
                "after_fork_before_prctl",
                "after_prctl_before_exec",
                "while_candidate_running",
                "normal_trial",
            )
        ]

    summary = {
        "env": {
            "kernel": platform.release(),
            "machine": platform.machine(),
            "python": platform.python_version(),
        },
        "exp1_v2_baseline": exp1,
        "exp2_atfork_and_recheck": exp2,
        "exp3_path1_predecessor_only": exp3_indep,
        "exp3_path1_activator_owned": exp3_owned,
    }
    print(json.dumps(summary, indent=2, sort_keys=True))

    # Assert expected empirical findings (not pretending V2 baseline passes!).
    exp1_map = {r["cut"]: r for r in exp1}
    assert exp1_map["normal"]["pass_v3"] is True
    assert exp1_map["recovery_lock"]["candidate_execs"] == 0
    assert exp1_map["before"]["candidate_execs"] == 0
    assert exp1_map["after"]["candidate_execs"] == 1
    assert exp1_map["written"]["candidate_execs"] == 1
    assert exp1_map["exec"]["candidate_execs"] == 1
    assert exp1_map["fork"]["candidate_execs"] == 1

    exp2_map = {r["cut"]: r for r in exp2}
    assert exp2_map["fork_atfork"]["candidate_execs"] == 0
    assert exp2_map["after"]["candidate_execs"] == 0
    assert exp2_map["written"]["candidate_execs"] == 0
    assert exp2_map["exec"]["candidate_execs"] == 1  # Fundamental POSIX TOCTOU gap!

    assert all(r["pass_v3"] for r in exp3_indep), f"exp3_indep failed: {exp3_indep}"
    assert all(r["pass_v3"] for r in exp3_owned), f"exp3_owned failed: {exp3_owned}"
    print("KF199_FEASIBILITY_EMPIRICAL_ASSERTIONS=PASS")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
