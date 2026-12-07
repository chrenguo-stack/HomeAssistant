import base64
import hashlib
import json
import os
import shutil
import stat
import subprocess
import sys
import zipfile
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

ROOT = Path(__file__).resolve().parents[2]
for extra in (ROOT / "tools", ROOT / "experiments/n3w_t1_updater"):
    if str(extra) not in sys.path:
        sys.path.append(str(extra))

import replace_spare_updater_bootstrap as repair
from n3w_t1_core_updater_ha_recovery_deploy import (
    ARCHIVE,
    BOOTSTRAP_UNITS,
    MANIFEST,
    build_updater_bootstrap,
)
from n3w_t1_core_updater_v2_state import V2StateStore

SLOT_MAIN = """
import json
import sys

args = sys.argv[1:]
if args == ["--manager-recovery-capability"]:
    print("MANAGER_RECOVERY_GUARD_V2")
    raise SystemExit(0)
if args == ["--manager-target-acceptance-capability"]:
    print("MANAGER_TARGET_ACCEPTANCE_V1")
    raise SystemExit(0)
if args in (["--check-application-start"], ["--check-broker-start"], ["--check-broker-cert-lifecycle"]):
    raise SystemExit(0)
if args == ["--product-status"]:
    print(json.dumps({
        "schema": "gh.n3w-t1-ota-status/1",
        "transaction_state_available": True,
        "active_component": None,
        "components": {
            "manager": {"state": "IDLE"},
            "homeassistant": {"state": "IDLE"},
            "broker": {"state": "IDLE"},
        },
    }, sort_keys=True))
    raise SystemExit(0)
raise SystemExit(2)
"""

LAUNCHER_SHIM = """
import runpy
import sys
from pathlib import Path

entry, state, releases = sys.argv[1:4]
extra = sys.argv[4:]
ns = runpy.run_path(entry)
raise SystemExit(ns["main"](extra, state_root=Path(state), releases=Path(releases)))
"""


def _build_packages(tmp_path: Path):
    old_dir = tmp_path / "pkg-old"
    new_dir = tmp_path / "pkg-new"
    old_msha = build_updater_bootstrap(ROOT, repair.OLD_SOURCE_HEAD, old_dir)
    new_msha = build_updater_bootstrap(ROOT, repair.NEW_SOURCE_HEAD, new_dir)
    return SimpleNamespace(
        old_entry=(old_dir / ARCHIVE).read_bytes(),
        old_manifest=(old_dir / MANIFEST).read_bytes(),
        old_manifest_sha=old_msha,
        new_entry=(new_dir / ARCHIVE).read_bytes(),
        new_manifest=(new_dir / MANIFEST).read_bytes(),
        new_manifest_sha=new_msha,
        units={name: (new_dir / name).read_bytes() for name in BOOTSTRAP_UNITS},
    )


def _write_file(path: Path, raw: bytes, mode: int) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(raw)
    path.chmod(mode)


def _build_fixture_slot(path: Path) -> str:
    path.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(path, "w") as zf:
        zf.writestr(zipfile.ZipInfo("__main__.py"), SLOT_MAIN.encode())
    path.chmod(0o644)
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _make_entry_runner(shim_path: Path):
    def runner(layout: repair.HostLayout, target: Path, *args: str):
        if target == layout.entry:
            return subprocess.run(
                [sys.executable, "-IB", str(shim_path), str(target), str(layout.state), str(layout.releases), *args],
                check=False,
                capture_output=True,
                text=True,
                timeout=25,
            )
        return subprocess.run(
            [sys.executable, "-IB", str(target), *args],
            check=False,
            capture_output=True,
            text=True,
            timeout=25,
        )

    return runner


@pytest.fixture
def spare_env(tmp_path, monkeypatch):
    pkgs = _build_packages(tmp_path)
    host_root = tmp_path / "host"
    host_root.mkdir(mode=0o755)
    uid, gid = os.geteuid(), os.getegid()

    slot_path = host_root / "opt/n3w-t1-core-updater/releases" / repair.SLOT_VERSION / "ha-recovery.pyz"
    slot_sha = _build_fixture_slot(slot_path)
    layout = repair.HostLayout(
        host_root=host_root,
        owner_uid=uid,
        owner_gid=gid,
        python_bin=sys.executable,
        expected_slot_sha=slot_sha,
    )

    layout.state.mkdir(parents=True, mode=0o700)
    (layout.state / "signed-releases").mkdir(mode=0o700)
    (layout.state / "signed-releases/accepted-release.json").write_text(
        json.dumps({"release_id": "rel-0.0.6", "stack_version": "0.0.6"}),
        encoding="utf-8",
    )
    (layout.state / "signed-releases/accepted-release.json").chmod(0o600)
    _write_file(layout.state / ".product-intent-worker", b"", 0o600)
    _write_file(
        layout.state / "updater-activation.json",
        json.dumps({
            "schema": repair.ACTIVATION_SCHEMA,
            "phase": "COMMITTED",
            "accepted": {"version": repair.SLOT_VERSION, "pyz_sha256": slot_sha},
            "transaction": None,
        }).encode(),
        0o600,
    )
    _write_file(
        layout.state / "updater-installed.json",
        json.dumps({
            "schema": repair.INSTALLED_SCHEMA,
            "updater_version": repair.SLOT_VERSION,
            "updater_pyz_sha256": slot_sha,
            "highest_accepted_version": repair.SLOT_VERSION,
        }).encode(),
        0o600,
    )
    _write_file(
        layout.state / "updater-migration.json",
        json.dumps({
            "schema": repair.MIGRATION_SCHEMA,
            "phase": "COMMITTED",
            "authorization_sha256": "a" * 64,
            "manifest_sha256": "b" * 64,
            "boot_sha256": "c" * 64,
            "device_sha256": "d" * 64,
            "baseline_sha256": "e" * 64,
        }).encode(),
        0o600,
    )
    _write_file(layout.entry, pkgs.old_entry, 0o644)
    _write_file(layout.manifest, pkgs.old_manifest, 0o600)
    for unit_name, unit_bytes in pkgs.units.items():
        _write_file(layout.systemd_dir / unit_name, unit_bytes, 0o644)

    shim = tmp_path / "run_bootstrap_shim.py"
    shim.write_text(LAUNCHER_SHIM, encoding="utf-8")
    runner = _make_entry_runner(shim)

    host = Mock()
    host._observe_runtime_bindings_v2.return_value = {
        "runtime": {
            "manager": {"image_id": "sha256:" + "1" * 64},
            "homeassistant": {"image_id": "sha256:" + "2" * 64},
            "broker": {"image_id": "sha256:" + "3" * 64},
        }
    }

    def check_manager_guard():
        res = runner(layout, layout.entry, "--manager-target-acceptance-capability")
        if res.returncode != 0 or res.stdout.strip() != "MANAGER_TARGET_ACCEPTANCE_V1":
            raise RuntimeError("manager_recovery_guard_not_available")

    host.require_manager_recovery_guard.side_effect = check_manager_guard

    monkeypatch.setattr(
        "n3w_t1_core_updater_release_contract.read_accepted_release",
        lambda _: {"release_id": "rel-0.0.6", "stack_version": "0.0.6"},
    )
    return SimpleNamespace(layout=layout, pkgs=pkgs, host=host, runner=runner, tmp_path=tmp_path)


def test_deterministic_old_and_new_bootstrap_digests(tmp_path):
    pkgs = _build_packages(tmp_path)
    assert repair.digest(pkgs.old_entry) == repair.OLD_ENTRY_SHA
    assert pkgs.old_manifest_sha == repair.OLD_MANIFEST_SHA
    assert repair.digest(pkgs.new_entry) == repair.NEW_ENTRY_SHA
    assert pkgs.new_manifest_sha == repair.NEW_MANIFEST_SHA
    assert {k: repair.digest(v) for k, v in pkgs.units.items()} == repair.RECOVERY_UNITS


def test_real_pyz_replace_verify_idempotent_status_and_rollback(spare_env):
    env = spare_env
    # Confirm old fixed entry actually reproduces the business lock conflict first.
    store = V2StateStore(env.layout.state)
    with store.lock():
        old_locked = env.runner(env.layout, env.layout.entry, "--manager-target-acceptance-capability")
        assert old_locked.returncode != 0
        assert old_locked.stderr.strip() == "updater_bootstrap_io_unavailable"

    # Controlled apply replaces fixed entry & manifest after verified backup, then passes real locked+unlocked checks.
    applied = repair.execute(
        env.pkgs.new_entry,
        env.pkgs.new_manifest,
        "apply",
        repair.APPROVAL_ID,
        layout=env.layout,
        host=env.host,
        check_device=False,
        check_systemd=False,
        entry_runner=env.runner,
    )
    assert applied["status"] == "SPARE_BOOTSTRAP_REPLACED_AND_VERIFIED"
    assert applied["replacement_action"] == "REPLACED"
    assert applied["fixed_entry_sha256"] == repair.NEW_ENTRY_SHA
    assert applied["bootstrap_manifest_sha256"] == repair.NEW_MANIFEST_SHA
    assert applied["enrollment_verified"] is True
    assert applied["backup"]["backup_entry_sha256"] == repair.OLD_ENTRY_SHA
    assert applied["backup"]["backup_manifest_sha256"] == repair.OLD_MANIFEST_SHA
    assert applied["locked_verification"]["manager_recovery_guard"] == "PASS"
    assert applied["locked_verification"]["non_guard_blocked_reason"] == "updater_bootstrap_io_unavailable"
    assert applied["unlocked_verification"]["slot_parity"] == "MATCH"
    assert stat.S_IMODE(env.layout.entry.lstat().st_mode) == 0o644
    assert stat.S_IMODE(env.layout.manifest.lstat().st_mode) == 0o600
    assert stat.S_IMODE(env.layout.backup_dir.lstat().st_mode) == 0o700
    assert stat.S_IMODE(env.layout.backup_entry.lstat().st_mode) == 0o600
    assert stat.S_IMODE(env.layout.backup_manifest.lstat().st_mode) == 0o600

    # Idempotent re-apply keeps backups and passes all checks.
    reapplied = repair.execute(
        env.pkgs.new_entry,
        env.pkgs.new_manifest,
        "apply",
        repair.APPROVAL_ID,
        layout=env.layout,
        host=env.host,
        check_device=False,
        check_systemd=False,
        entry_runner=env.runner,
    )
    assert reapplied["status"] == "SPARE_BOOTSTRAP_REPLACED_AND_VERIFIED"
    assert reapplied["replacement_action"] == "ALREADY_REPLACED"

    # Read-only status observes new state and runs locked + unlocked verification without mutation.
    status_report = repair.execute(
        env.pkgs.new_entry,
        env.pkgs.new_manifest,
        "status",
        "",
        layout=env.layout,
        host=env.host,
        check_device=False,
        check_systemd=False,
        entry_runner=env.runner,
    )
    assert status_report["status"] == "SPARE_BOOTSTRAP_STATUS_OBSERVED"
    assert status_report["fixed_entry_sha256"] == repair.NEW_ENTRY_SHA
    assert status_report["locked_verification"]["manager_recovery_guard"] == "PASS"

    # Explicit rollback cleanly restores exact old fixed entry & manifest.
    rolled = repair.execute(
        env.pkgs.new_entry,
        env.pkgs.new_manifest,
        "rollback",
        repair.APPROVAL_ID,
        layout=env.layout,
        host=env.host,
        check_device=False,
        check_systemd=False,
        entry_runner=env.runner,
    )
    assert rolled["status"] == "SPARE_BOOTSTRAP_ROLLED_BACK_VERIFIED"
    assert rolled["rollback_action"] == "RESTORED_OLD"
    assert repair.digest(env.layout.entry.read_bytes()) == repair.OLD_ENTRY_SHA
    assert repair.digest(env.layout.manifest.read_bytes()) == repair.OLD_MANIFEST_SHA


def test_auto_rollback_on_locked_verification_failure(spare_env):
    env = spare_env
    env.host.require_manager_recovery_guard.side_effect = RuntimeError("manager_recovery_guard_not_available")
    report = {}
    with pytest.raises(RuntimeError, match="manager_recovery_guard_not_available"):
        repair.execute(
            env.pkgs.new_entry,
            env.pkgs.new_manifest,
            "apply",
            repair.APPROVAL_ID,
            layout=env.layout,
            host=env.host,
            check_device=False,
            check_systemd=False,
            entry_runner=env.runner,
            report=report,
        )
    assert report["auto_rollback"] == "RESTORED_OLD_VERIFIED"
    assert repair.digest(env.layout.entry.read_bytes()) == repair.OLD_ENTRY_SHA
    assert repair.digest(env.layout.manifest.read_bytes()) == repair.OLD_MANIFEST_SHA
    assert repair.digest(env.layout.backup_entry.read_bytes()) == repair.OLD_ENTRY_SHA
    assert repair.digest(env.layout.backup_manifest.read_bytes()) == repair.OLD_MANIFEST_SHA


def test_auto_rollback_on_unlocked_verification_failure(spare_env, monkeypatch):
    env = spare_env
    monkeypatch.setattr(repair, "verify_unlocked_parity", lambda *a, **kw: (_ for _ in ()).throw(RuntimeError("unlocked_slot_guard_failed")))
    report = {}
    with pytest.raises(RuntimeError, match="unlocked_slot_guard_failed"):
        repair.execute(
            env.pkgs.new_entry,
            env.pkgs.new_manifest,
            "apply",
            repair.APPROVAL_ID,
            layout=env.layout,
            host=env.host,
            check_device=False,
            check_systemd=False,
            entry_runner=env.runner,
            report=report,
        )
    assert report["auto_rollback"] == "RESTORED_OLD_VERIFIED"
    assert repair.digest(env.layout.entry.read_bytes()) == repair.OLD_ENTRY_SHA
    assert repair.digest(env.layout.manifest.read_bytes()) == repair.OLD_MANIFEST_SHA


def test_refuses_wrong_approval_candidate_drift_and_state_drift(spare_env):
    env = spare_env
    with pytest.raises(RuntimeError, match="bootstrap_repair_approval_invalid"):
        repair.execute(
            env.pkgs.new_entry, env.pkgs.new_manifest, "apply", "WRONG-APPROVAL",
            layout=env.layout, host=env.host, check_device=False, check_systemd=False, entry_runner=env.runner,
        )

    with pytest.raises(RuntimeError, match="candidate_entry_sha_mismatch"):
        repair.execute(
            env.pkgs.new_entry + b"x", env.pkgs.new_manifest, "apply", repair.APPROVAL_ID,
            layout=env.layout, host=env.host, check_device=False, check_systemd=False, entry_runner=env.runner,
        )

    # Drifted current fixed entry stops before creating backups or mutating anything.
    _write_file(env.layout.entry, env.pkgs.old_entry + b"\x00", 0o644)
    with pytest.raises(RuntimeError, match="bootstrap_current_state_unexpected"):
        repair.execute(
            env.pkgs.new_entry, env.pkgs.new_manifest, "apply", repair.APPROVAL_ID,
            layout=env.layout, host=env.host, check_device=False, check_systemd=False, entry_runner=env.runner,
        )
    assert not env.layout.backup_dir.exists()


def test_refuses_active_updater_trial_or_tampered_backup(spare_env):
    env = spare_env
    # Tampered pre-existing backup refuses to proceed.
    env.layout.backup_dir.mkdir(mode=0o700)
    _write_file(env.layout.backup_entry, b"tampered", 0o600)
    with pytest.raises(RuntimeError, match="existing_entry_backup_differs"):
        repair.execute(
            env.pkgs.new_entry, env.pkgs.new_manifest, "apply", repair.APPROVAL_ID,
            layout=env.layout, host=env.host, check_device=False, check_systemd=False, entry_runner=env.runner,
        )
    assert repair.digest(env.layout.entry.read_bytes()) == repair.OLD_ENTRY_SHA

    # Non-terminal updater activation refuses to proceed.
    shutil.rmtree(env.layout.backup_dir)
    _write_file(
        env.layout.state / "updater-activation.json",
        json.dumps({
            "schema": repair.ACTIVATION_SCHEMA,
            "phase": "TRIAL",
            "accepted": {"version": repair.SLOT_VERSION, "pyz_sha256": env.layout.expected_slot_sha},
            "transaction": {"version": "0.3.0"},
        }).encode(),
        0o600,
    )
    with pytest.raises(RuntimeError, match="updater_activation_unexpected"):
        repair.execute(
            env.pkgs.new_entry, env.pkgs.new_manifest, "apply", repair.APPROVAL_ID,
            layout=env.layout, host=env.host, check_device=False, check_systemd=False, entry_runner=env.runner,
        )


def test_mac_shell_runner_builds_exact_payload_in_bash_and_zsh(tmp_path):
    # Stage a temporary git repo copy with the new scripts committed so git archive works cleanly.
    repo = tmp_path / "repo"
    subprocess.run(["git", "clone", "--no-hardlinks", "--depth", "1", str(ROOT), str(repo)], check=True)
    for rel in (
        "experiments/n3w_t1_updater/replace_spare_updater_bootstrap.py",
        "experiments/n3w_t1_updater/run_spare_bootstrap_lock_repair.sh",
    ):
        dst = repo / rel
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(ROOT / rel, dst)
    subprocess.run(["git", "-C", str(repo), "config", "user.email", "test@example.com"], check=True)
    subprocess.run(["git", "-C", str(repo), "config", "user.name", "Test"], check=True)
    subprocess.run(["git", "-C", str(repo), "add", "experiments/n3w_t1_updater"], check=True)
    subprocess.run(["git", "-C", str(repo), "commit", "--allow-empty", "-m", "fixture commit"], check=True)
    pin = subprocess.check_output(["git", "-C", str(repo), "rev-parse", "HEAD"], text=True).strip()

    stub_bin = tmp_path / "bin"
    stub_bin.mkdir()
    captured = tmp_path / "captured.py"
    ssh_stub = stub_bin / "ssh"
    ssh_stub.write_text(
        f"#!/usr/bin/env bash\nset -euo pipefail\ncat > '{captured}'\nprintf '%s\\n' \"$*\" > '{tmp_path}/ssh_args.txt'\n",
        encoding="utf-8",
    )
    ssh_stub.chmod(0o755)

    env = {**os.environ, "PATH": f"{stub_bin}:{os.environ['PATH']}"}
    shells = ["bash"]
    if shutil.which("zsh"):
        shells.append("zsh")

    for shell in shells:
        captured.unlink(missing_ok=True)
        cmd = (
            f"set -euo pipefail; pin='{pin}'; runner='experiments/n3w_t1_updater/run_spare_bootstrap_lock_repair.sh'; "
            "stage=$(mktemp -d); trap 'rm -rf -- \"$stage\"' EXIT; "
            "git archive \"$pin\" -- \"$runner\" | tar -x -C \"$stage\"; "
            "bash \"$stage/$runner\" \"$pin\" apply"
        )
        result = subprocess.run(
            [shell, "-c", cmd],
            check=False,
            cwd=repo,
            input="spare-t1\n",
            text=True,
            capture_output=True,
            env=env,
            timeout=30,
        )
        assert result.returncode == 0, result.stderr
        payload = captured.read_text(encoding="utf-8")
        assert "R9-05-SPARE-BOOTSTRAP-LOCK-REPAIR-REPLACE" in payload
        assert "replace_spare_updater_bootstrap" in payload
        # Decode embedded entry & manifest base64 from the final call line and verify exact pinned SHA-256s.
        last_line = payload.strip().splitlines()[-1]
        parts = last_line.split("'")
        entry_raw = base64.b64decode(parts[1])
        manifest_raw = base64.b64decode(parts[3])
        assert repair.digest(entry_raw) == repair.NEW_ENTRY_SHA
        assert repair.digest(manifest_raw) == repair.NEW_MANIFEST_SHA
        assert "sudo -n /usr/bin/python3 -IB -" in (tmp_path / "ssh_args.txt").read_text(encoding="utf-8")

    # Invalid SSH target is rejected before ssh is invoked.
    captured.unlink(missing_ok=True)
    bad_target = subprocess.run(
        ["bash", str(repo / "experiments/n3w_t1_updater/run_spare_bootstrap_lock_repair.sh"), pin, "apply"],
        check=False,
        cwd=repo,
        input="spare-t1;whoami\n",
        text=True,
        capture_output=True,
        env=env,
        timeout=30,
    )
    assert bad_target.returncode != 0
    assert not captured.exists()


def test_refuses_busy_worker_lock_or_recovery_unit_drift(spare_env):
    env = spare_env
    # Drifted recovery unit fails preflight before any backup or write.
    unit_path = env.layout.systemd_dir / "n3w-t1-updater-recovery.service"
    original_unit = unit_path.read_bytes()
    _write_file(unit_path, original_unit + b"# drift\n", 0o644)
    with pytest.raises(RuntimeError, match="updater_recovery_unit_drift"):
        repair.execute(
            env.pkgs.new_entry, env.pkgs.new_manifest, "apply", repair.APPROVAL_ID,
            layout=env.layout, host=env.host, check_device=False, check_systemd=False, entry_runner=env.runner,
        )
    assert not env.layout.backup_dir.exists()
    _write_file(unit_path, original_unit, 0o644)

    # Busy product-intent worker lock blocks replacement without mutating files.
    with repair.product_worker_lock(env.layout), pytest.raises(RuntimeError, match="product_intent_worker_busy"):
        repair.execute(
            env.pkgs.new_entry, env.pkgs.new_manifest, "apply", repair.APPROVAL_ID,
            layout=env.layout, host=env.host, check_device=False, check_systemd=False, entry_runner=env.runner,
        )
    assert not env.layout.backup_dir.exists()


def test_main_outputs_sanitized_stop_json_and_exit_code_2(capsys):
    rc = repair.main(
        base64.b64encode(b"bad-entry").decode(),
        base64.b64encode(b"bad-manifest").decode(),
        "apply",
        repair.APPROVAL_ID,
    )
    assert rc == 2
    payload = json.loads(capsys.readouterr().out)
    assert payload["status"] == "STOP"
    assert payload["reason"] == "candidate_entry_sha_mismatch"
    assert payload["approval_id"] == repair.APPROVAL_ID

