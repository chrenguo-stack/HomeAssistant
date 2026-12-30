"""Offline regression checks for the KF-199 factory and slot boundaries."""
import ast
import hashlib
import io
import json
import subprocess
import sys
from contextlib import redirect_stdout
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools"))

import n3w_t1_core_updater_self_update as trial_self_update
import n3w_t1_core_updater_startup_contract as trial_startup_contract
import n3w_t1_core_updater_systemd as trial_systemd
import n3w_t1_core_updater_bootstrap as boot
import n3w_t1_core_updater_candidate_runtime as candidate_runtime
import n3w_t1_core_updater_ha_recovery_deploy as deploy
import n3w_t1_core_updater_ha_recovery_startup as startup
import n3w_t1_core_updater_host as host
import n3w_t1_f4_activation_host as activation
from n3w_t1_core_updater_ha_monitoring_evidence import FACTORY_SELF_TEST_DEADLINE_NS as deadline


def test_factory_retry_window_and_context_reset(monkeypatch):
    now = [0]
    limits = []

    def probe():
        limits.append(deadline.get())
        now[0] += (12 if len(limits) < 3 else 11) * 10**9
        return SimpleNamespace(verdict="PASS", sha256="a" * 64)

    runtime = SimpleNamespace(
        _allow_pre_reboot_deferred_units=True,
        acceptance_observer=lambda: SimpleNamespace(run_monitoring_self_test=probe),
    )
    clock = SimpleNamespace(
        monotonic_ns=lambda: now[0],
        sleep=lambda seconds: now.__setitem__(0, now[0] + seconds * 10**9),
    )
    monkeypatch.setattr(candidate_runtime, "time", clock)
    assert deploy._activation_monitoring_digest(runtime) == "a" * 64
    assert limits == [12 * 10**9, 25 * 10**9, 38 * 10**9]
    assert deadline.get() is None
    runtime._allow_pre_reboot_deferred_units = False
    deploy._activation_monitoring_digest(runtime)
    assert limits[3:] == [None]


def test_factory_timeout_clamps_only_inside_context(monkeypatch):
    runtime = startup.LocalHaPredecessorRuntime()
    monkeypatch.setattr(startup, "time", SimpleNamespace(monotonic_ns=lambda: 10**9))
    monkeypatch.setattr(host.LocalHost, "_run", lambda self, argv, **kw: kw["timeout"])
    token = deadline.set(3 * 10**9)
    try:
        assert runtime._run(["probe"]) == 2
        assert runtime._run(["probe"], timeout=1) == 1
        deadline.set(10**9)
        with pytest.raises(subprocess.TimeoutExpired):
            runtime._run(["probe"])
    finally:
        deadline.reset(token)
    assert runtime._run(["probe"]) == 60


@pytest.mark.parametrize("allow,enabled", [(True, True), (False, True), (True, False)])
def test_deferred_units_only_before_boot(allow, enabled, monkeypatch):
    runtime = host.LocalHost(allow_pre_reboot_deferred_units=allow)
    assert host.PRE_REBOOT_DEFERRED_UNITS == {host.PROVISION_UNIT, host.CERT_LIFECYCLE_TIMER}

    def state(action, unit):
        if action == "is-enabled":
            return "disabled" if not enabled and unit == host.PROVISION_UNIT else "enabled"
        return "inactive" if unit in host.PRE_REBOOT_DEFERRED_UNITS | {host.CERT_LIFECYCLE_UNIT} else "active"

    monkeypatch.setattr(runtime, "_systemctl", state)
    monkeypatch.setattr(runtime, "_run", lambda argv, **kw: subprocess.CompletedProcess(
        argv, 0, b"running" if "is-system-running" in argv else b""))
    if allow and enabled:
        runtime._system_health_v2()
    else:
        with pytest.raises(host.UpdaterError, match="unit_health_invalid"):
            runtime._system_health_v2()


@pytest.mark.parametrize("fault", ["ok", "duplicate", "entry", "domain", "foreign", "disabled", "extra"])
def test_entity_allowlist(fault, tmp_path):
    # Exercise the actual embedded registry reader without invoking Docker.
    script = next(c for c in activation._homeassistant_private_audit.__code__.co_consts
                  if isinstance(c, str) and "core.entity_registry" in c)
    rows = [dict(platform="mqtt", config_entry_id="entry", disabled_by=None,
                 entity_id=domain + ".fixture", unique_id="n3w_lab_t1_" + suffix)
            for domain, suffix in [("sensor", "system_ota"), ("update", "homeassistant_update")]]
    if fault == "extra":
        rows.append(rows[0].copy())
    rows[0].update({
        "duplicate": {"unique_id": rows[1]["unique_id"], "entity_id": "update.fixture"},
        "entry": {"config_entry_id": "other"}, "domain": {"entity_id": "binary_sensor.fixture"},
        "foreign": {"unique_id": "n3w_other_t1_system_ota"}, "disabled": {"disabled_by": "user"},
    }.get(fault, {}))
    entry = dict(domain="mqtt", entry_id="entry", data={})
    for name, data in [("core.config_entries", {"data": {"entries": [entry]}}),
                       ("core.entity_registry", {"data": {"entities": rows}}),
                       ("ha-mqtt-bootstrap.json", {})]:
        (tmp_path / name).write_text(json.dumps(data))
    (tmp_path / "gh_homeassistant_mqtt_password").write_text("")
    local = script.replace("from pathlib import Path", "")
    output = io.StringIO()
    with patch.object(sys, "argv", ["audit", "lab"]), redirect_stdout(output):
        exec(local, {"Path": lambda path: tmp_path / Path(path).name})
    assert json.loads(output.getvalue())["ota_entities_valid"] is (fault == "ok")


@pytest.mark.parametrize("seconds", [264, 265])
def test_grant_before_watermark(tmp_path, seconds):
    root = tmp_path / "state"
    root.mkdir(mode=0o700)
    releases = tmp_path / "slots"

    def slot(version):
        path = releases / version / "ha-recovery.pyz"
        path.parent.mkdir(parents=True)
        path.write_bytes(version.encode())
        return trial_startup_contract.Slot(version, hashlib.sha256(path.read_bytes()).hexdigest())

    def put(name, data):
        path = root / name
        path.write_text(json.dumps(data, sort_keys=True) + "\n")
        path.chmod(0o600)
        return path

    old, new = slot("1.0.0"), slot("1.0.1")
    record = put(trial_startup_contract.INSTALLED_RECORD, dict(
        schema=trial_startup_contract.INSTALLED_SCHEMA, updater_version=old.version,
        updater_pyz_sha256=old.pyz_sha256, highest_accepted_version=old.version))
    ledger = put(trial_startup_contract.ACTIVATION_RECORD, trial_self_update.new_idle_activation_record(old, consumed_authorizations=[]))
    before = record.read_bytes(), ledger.read_bytes()
    grant = put(trial_startup_contract.TRIAL_AUTHORIZATION_RECORD, dict(
        schema=trial_startup_contract.TRIAL_AUTHORIZATION_SCHEMA, manifest_sha256="b" * 64,
        predecessor_pyz_sha256=old.pyz_sha256, expires_at_unix=1000 + seconds))
    with patch.object(trial_startup_contract, "_trusted_wall", return_value=1000), boot._locked_state(root) as fd:
        def issue():
            trial_self_update._issue_trial_locked(
                root, fd, releases, accepted=old, target=new, transaction_id="offline-test",
                authorization_sha256=hashlib.sha256(grant.read_bytes()).hexdigest(),
                manifest_sha256="b" * 64, boot_sha256="c" * 64,
                now_monotonic=100, expires_at_unix=1000 + seconds)
        if seconds == 264:
            with pytest.raises(trial_startup_contract.BootstrapError, match="updater_trial_authorization_expired"):
                issue()
            assert before == (record.read_bytes(), ledger.read_bytes())
        else:
            issue()
            assert json.loads(record.read_bytes())["highest_accepted_version"] == new.version


def test_nested_timeouts_and_guard_budget(monkeypatch):
    assert (trial_systemd.SLOT_COMMAND_SECONDS, trial_systemd.SLOT_BUDGET_SECONDS) == (8, 51)
    assert (trial_self_update.DEFAULT_TRIAL_TTL_SECONDS, trial_self_update.MIN_REMAINING_TRIAL_SECONDS) == (300, 265)
    assert (trial_systemd.IPC_RESTART_SECONDS, trial_systemd.RECOVERY_WAIT_SECONDS, trial_systemd.CONTROLLER_WAIT_SECONDS) == (75, 300, 650)
    for service, limit in [("activate", 600), ("recovery", 260)]:
        unit = ROOT / "infra/n3w-t1/systemd" / f"n3w-t1-updater-{service}.service"
        assert f"TimeoutStartSec={limit}s" in unit.read_text().splitlines()
    assert "--help" in boot._GUARD_PROBES
    runtime = trial_systemd.HostRuntime()
    ticks = iter([0, 0, 44, 44])
    monkeypatch.setattr(trial_systemd, "time", SimpleNamespace(monotonic=lambda: next(ticks)))
    with patch.object(runtime, "_run", return_value=b"MANAGER_RECOVERY_GUARD_V2") as run:
        with pytest.raises(trial_startup_contract.BootstrapError, match="updater_runtime_command_timeout"):
            runtime.verify_slot(Path("slot"))
        assert run.call_count == 1
    with patch.object(subprocess, "run", side_effect=subprocess.TimeoutExpired("probe", 8)) as child:
        with pytest.raises(trial_startup_contract.BootstrapError, match="updater_runtime_command_failed"):
            runtime._run(("probe",))
        assert child.call_args.kwargs["timeout"] == 8


def test_probe_routing_and_ipc_preload():
    import inspect
    import n3w_t1_core_updater_v2 as v2

    tree = ast.parse(inspect.getsource(deploy.build))
    entry = next(node.value for node in ast.walk(tree)
                 if isinstance(node, ast.Constant) and isinstance(node.value, bytes)
                 and b"updater_slot_entry" in node.value)

    def invoke(action):
        with patch.object(sys, "argv", ["slot", action]), pytest.raises(SystemExit) as result:
            exec(entry, {})
        return result.value.code

    with patch.object(startup, "cli", return_value=11):
        for action in (*boot._SLOT_GUARDS, "--product-status"):
            assert invoke(action) == 11
        assert invoke("--serve-ipc") == 11
        assert invoke("--manager-recovery-capabil") == 2
        for action, method in [("--manager-recovery-capability", "resume_manager_recovery"),
                               ("--manager-target-acceptance-capability", "_advance_manager_target")]:
            assert invoke(action) == 0
            with patch.object(v2.MultiComponentCoreUpdater, method, None):
                assert invoke(action) == 1
            with patch.dict(sys.modules, {"n3w_t1_core_updater_v2": None}):
                with pytest.raises(ModuleNotFoundError):
                    invoke(action)


def test_ipc_ready_and_heartbeat_keep_preloaded_modules(monkeypatch):
    import n3w_t1_core_updater_ha_ipc as ipc

    names = {name for name in sys.modules if name.startswith("n3w_t1_core_updater_")}
    events = []

    def notify(message):
        events.append(message)
        assert names == {name for name in sys.modules if name.startswith("n3w_t1_core_updater_")}

    server = ipc.UnixSocketHaOtaServer(
        dispatcher=SimpleNamespace(), path=Path("/offline.sock"), expected_peer_uid=1,
        state_root=Path("/offline"), notify_fn=notify,
    )
    server._serve(watchdog_interval=15, send_ready=True)
    assert events == ["READY=1", "WATCHDOG=1"]


def test_l14_stable_catalog_and_child_mapping():
    catalog = deploy.L14_ERRORS_V1
    assert len(catalog) == 239
    raw = "".join(code + "\n" for code in sorted(catalog)).encode()
    assert hashlib.sha256(raw).hexdigest() == "f545a4b1b3bce76e68ed86b1f506524bbe9056e28578cf69784a214b257da682"
    for code, policy in catalog.items():
        assert policy.domain and type(policy.retryable) is bool
        assert policy.severity in {"warning", "error", "critical"}
        assert policy.equivalent is None or policy.equivalent in catalog
        assert deploy._factory_error_code(Exception(code), "fallback") == code
        assert deploy._factory_error_code(Exception("command_failed:python3:" + code), "fallback") == code
    assert deploy._factory_error_code(Exception("unknown"), "fallback") == "fallback"
    assert deploy._factory_error_code(Exception("command_failed:docker:unknown"), "fallback") == "factory_child_docker_failed"
