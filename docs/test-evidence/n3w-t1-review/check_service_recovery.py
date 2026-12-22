"""Run from repo root. Simulate dispatcher calls. --compose adds isolated disposable containers."""

import json
import shlex
import subprocess
import sys
import tempfile
import time
import uuid
from pathlib import Path

root = Path("infra/n3w-t1")
broker = "n3wfc4-broker-activation.service"
app = "n3wfc4-services-activation.service"
units = {u: (root / "systemd" / u).read_text() for u in (broker, app)}
dispatcher = (
    root / "NetworkManager/dispatcher.d/90-n3wfc4-broker-ingress-guard"
).read_text()
# Replace all systemctl invocations including those under timeout. No host calls.
mock = """
ctl() {
    echo "$@"
    if [ "$1" = "$FAIL_ACTION" ] && [ "$2" = "$FAIL_UNIT" ]; then return 1; fi
    return 0
}
"""
for prefix in ("/usr/bin/timeout 20s ", "/usr/bin/timeout 30s ", ""):
    dispatcher = dispatcher.replace(prefix + "/usr/bin/systemctl ", "ctl ")
assert "systemctl" not in dispatcher


def event(action, failure=("", ""), interface="eth0"):
    result = subprocess.run(
        ["/bin/sh", "-c", mock + dispatcher, "dispatch", interface, action],
        check=False,
        env={"FAIL_ACTION": failure[0], "FAIL_UNIT": failure[1]},
        capture_output=True,
        text=True,
    )
    return result.returncode, result.stdout.splitlines()


def simulate():
    assert event("up", interface="lo") == (0, [])
    assert event("unrelated") == (0, [])
    assert event("up", ("--quiet", "is-active")) == (
        0,
        ["--quiet is-active docker.service"],
    )
    assert broker in next(
        line.split("=", 1)[1].split()
        for line in units[app].splitlines()
        if line.startswith("Requires=")
    )
    assert app not in units[broker]
    assert "Restart=always" in units[app]
    for failure in (
        ("reload-or-restart", "n3wfc4-broker-ingress-guard.service"),
        ("reload-or-restart", "n3wfc4-registration-ingress-guard.service"),
        ("start", broker),
    ):
        rc, commands = event("dhcp4-change", failure)
        assert rc == 1 and commands[-1] == "stop " + broker
        # Successful explicit stop propagates via Requires. Restart=always
        # does not undo an explicit dependency stop. No other actor in model.
        result, calls = event("up")
        assert result == 0 and "start " + broker in calls
        print(failure, "after recovery", calls)
        yield "start " + app in calls


def compose():
    image = "sha256:ceaa1d541610ed761c1399787c4108d4cfa6eec6a28bdefe4d169c9d675d18ee"
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "compose.json"
        base = [
            "docker",
            "compose",
            "-p",
            "review" + uuid.uuid4().hex[:12],
            "-f",
            str(path),
        ]
        for target in ("manager", "homeassistant", "broker"):
            owner = broker if target == "broker" else app
            args = shlex.split(
                next(
                    line
                    for line in units[owner].splitlines()
                    if line.startswith("ExecStart=")
                )
            )
            args = args[args.index("up") :]
            names = ["broker"] if owner == broker else ["manager", "homeassistant"]
            services = {
                name: {
                    "image": image,
                    "pull_policy": "never",
                    "network_mode": "none",
                    "restart": "no",
                    "entrypoint": [
                        "/bin/sh",
                        "-c",
                        "if [ ! -f /tmp/once ]; then touch /tmp/once; sleep 2; exit 17; fi; exec sleep 45"
                        if name == target
                        else "exec sleep 45",
                    ],
                    "stop_grace_period": "1s",
                }
                for name in names
            }
            path.write_text(json.dumps({"services": services}))
            start = time.monotonic()
            try:
                proc = subprocess.run(
                    base + args, timeout=25, check=False, capture_output=True, text=True
                )
                rows = subprocess.check_output(
                    base + ["ps", "-a", "--format", "json"], text=True
                )
                states = {
                    s["Service"]: (s["State"], s["ExitCode"])
                    for s in map(json.loads, rows.splitlines())
                }
                print(
                    target, proc.returncode, states, round(time.monotonic() - start, 2)
                )
                assert set(states) == set(names) and states[target] == ("exited", 17), (
                    proc.stderr
                )
                assert all(s == "exited" for s, _ in states.values())
                # Repeat the exact foreground command once, like a supervisor.
                time.sleep(5)
                with subprocess.Popen(
                    base + args, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL
                ) as retry:
                    try:
                        time.sleep(4)
                        running = subprocess.check_output(
                            base + ["ps", "--services", "--status", "running"],
                            text=True,
                        ).splitlines()
                        print("retry", target, running)
                        assert retry.poll() is None and set(running) == set(names)
                    finally:
                        retry.terminate()
                        try:
                            retry.wait(timeout=8)
                        except subprocess.TimeoutExpired:
                            retry.kill()
            finally:
                subprocess.run(
                    base + ["down", "-v", "--timeout", "1"],
                    check=True,
                    capture_output=True,
                )


restored = list(simulate())
if "--compose" in sys.argv:
    compose()
sys.exit(0 if all(restored) else 1)
