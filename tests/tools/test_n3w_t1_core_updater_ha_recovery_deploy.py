from __future__ import annotations

import copy
import io
import json
import os
import shutil
import stat
import subprocess
import sys
import tarfile
from pathlib import Path
from types import SimpleNamespace

import pytest

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "tools"))

import n3w_t1_core_updater_ha_recovery_deploy as deploy
from n3w_t1_core_updater_common import UpdaterError, sha256_bytes
from n3w_t1_core_updater_ha_ipc import (
    APPROVED_MANIFEST,
    APPROVED_MANIFEST_SCHEMA,
    IPC_SOCKET,
    RELEASE_PIN,
    HaUsbIpcExecutor,
    LocalApprovedHaRelease,
)
from n3w_t1_core_updater_ha_usb_state import HaUsbStateStore
from n3w_t1_core_updater_v2_common import UpdaterV2Error
from n3w_t1_portable_image_identity import PortableImageIdentityError
from test_n3w_t1_core_updater_ha_usb_r1 import transaction as ha_usb_transaction


@pytest.fixture
def package(tmp_path):
    head = subprocess.check_output(("git", "rev-parse", "HEAD"), cwd=REPO, text=True).strip()
    staged = tmp_path / "candidate"
    digest = deploy.build(REPO, head, staged)
    return staged, digest, head


class Systemd:
    def __init__(self, root: Path):
        self.root = root
        self.enabled: set[str] = set()
        self.changes: list[tuple[str, ...]] = []
        self.fail_reload = False

    def __call__(self, *args, check=True):
        if args[0] == "is-enabled":
            return "enabled" if args[1] in self.enabled else "disabled"
        self.changes.append(args)
        if args[:2] == ("--no-reload", "enable"):
            assert not (self.root / deploy.DESTINATIONS[deploy.GUARD]).exists()
            assert all((self.root / deploy.DESTINATIONS[unit]).is_file() for unit in args[2:])
            for unit, directory in zip(deploy.PERSISTENT_UNITS, deploy.ENABLEMENT_DIRS):
                if unit in args[2:]:
                    target = self.root / deploy.DESTINATIONS[unit]
                    wants = target.parent / directory
                    wants.mkdir(exist_ok=True)
                    (wants / unit).symlink_to(target)
            self.enabled.update(args[2:])
        elif args[:2] == ("--no-reload", "disable"):
            assert all((self.root / deploy.DESTINATIONS[unit]).is_file() for unit in args[2:])
            for unit, directory in zip(deploy.PERSISTENT_UNITS, deploy.ENABLEMENT_DIRS):
                if unit in args[2:]:
                    (self.root / deploy.DESTINATIONS[unit]).with_name(directory).joinpath(unit).unlink()
            self.enabled.difference_update(args[2:])
        else:
            assert args == ("daemon-reload",)
            if self.fail_reload:
                self.fail_reload = False
                raise UpdaterError("simulated_systemd_reload_failure")
        return ""


@pytest.mark.parametrize("component", ["manager", "homeassistant", "broker"])
@pytest.mark.parametrize("action", ["check", "prepare", "install", "status"])
def test_bundle_product_entry_delegates_a_single_component(component, action, tmp_path, monkeypatch, capsys):
    import n3w_t1_core_updater_product_entry as entry

    root = tmp_path / "private-state"
    state = SimpleNamespace(root=root, read_ha_usb_guard=lambda: None)
    host = SimpleNamespace(
        running_component_images=lambda: pytest.fail("runtime must be simulated"),
        image_storage_available_bytes=lambda: 10_000,
    )
    target = SimpleNamespace(
        component=component, expected_predecessor_image_ref="candidate:old", target_image_ref="candidate:new",
    )
    baseline = SimpleNamespace(public=lambda: {"test": "baseline"})
    component_archive = root / "signed-releases" / component / "archive.tar"
    authorization_id = "private-synthetic-authorization"
    candidate_id = "a" * 64 if component != "homeassistant" else "homeassistant-2026.10.4"
    transaction_id = "b" * 64
    confirmation = entry.APPLY_CONFIRMATION_V2
    calls = []

    def load_target(path):
        assert path == Path("target.json") and action in ("check", "prepare", "install")
        return target

    def load_baseline(path):
        assert path == Path("baseline.json")
        return baseline

    def broker_result(value):
        return {"status": value, "phase": "B3", "transaction_id_sha256": transaction_id, "error_code": None}

    def broker(*, host, store):
        assert component == "broker" and store.root == root
        return SimpleNamespace(
            check_candidate=lambda *inputs: calls.append(("broker-check", *inputs)) or candidate_id,
            prepare=lambda *inputs: calls.append(("broker-prepare", *inputs)) or broker_result("ACTIVE"),
            install=lambda **options: calls.append(("broker-install", options)) or broker_result("COMMITTED"),
        )

    def manager(runtime, store):
        assert runtime is host and store is state and component == "manager"
        return SimpleNamespace(
            plan=lambda *inputs: {"current": {"image": "candidate:old"}, "target_image_prestate": "ABSENT"},
            apply=lambda *inputs, **options: calls.append(("manager-install", *inputs, options))
            or {"status": "PASS", "transaction_status": "COMMITTED"},
        )

    def verify_candidate(proposed, archive, enough):
        assert proposed is target and archive == component_archive and enough(10)
        calls.append(("manager-verified",))
        return SimpleNamespace(pin=SimpleNamespace(release_id=candidate_id))

    def resolver(*_args, require_signed):
        assert component == "homeassistant" and require_signed is True
        return object()

    def ha_executor(**_options):
        return SimpleNamespace(
            check_release=lambda identity: calls.append(("ha-check", identity)) or SimpleNamespace(
                current_image_ref="candidate:old", target_image_ref="candidate:new",
            ),
            submit=lambda verb, identity: calls.append(("ha-intent", verb, identity)) or {"phase": "QUEUED"},
        )

    monkeypatch.setattr(entry.os, "geteuid", lambda: 0)
    monkeypatch.setattr(entry, "V2StateStore", lambda: state)
    monkeypatch.setattr(entry, "LocalHaPredecessorRuntime", lambda: host)
    monkeypatch.setattr(entry, "BrokerStateStore", lambda path: SimpleNamespace(root=path))
    monkeypatch.setattr(entry, "BrokerOtaEngine", broker)
    monkeypatch.setattr(entry, "MultiComponentCoreUpdater", manager)
    monkeypatch.setattr(entry.ComponentTarget, "load", load_target)
    monkeypatch.setattr(entry.UpgradeBaseline, "load", load_baseline)
    monkeypatch.setattr(host, "inspect_v2", dict, raising=False)
    monkeypatch.setattr(entry.LocalComponentInstall, "read", lambda *_: SimpleNamespace(verify_prepare=verify_candidate))
    monkeypatch.setattr(entry, "LocalApprovedHaRelease", resolver)
    monkeypatch.setattr(entry, "HaUsbIpcExecutor", ha_executor)
    monkeypatch.setattr(entry, "read_product_status", lambda *_args, **_kwargs: {
        "active_component": "broker", "transaction_state_available": True,
        "components": {component: {"transaction_status": "IDLE"}},
    })
    args = ["ha-recovery.pyz", "product-update", component, action]
    if action != "status":
        if component == "homeassistant":
            args += ["--release-id", candidate_id]
        elif component == "manager" or action != "install":
            args += ["--target-manifest", "target.json", "--baseline-manifest", "baseline.json"]
        if action == "install":
            args += ["--confirmation", confirmation]
            if component != "homeassistant":
                args += ["--authorization-id", authorization_id]
                args += ["--transaction-id", transaction_id] if component == "broker" else ["--release-id", candidate_id]
    monkeypatch.setattr(sys, "argv", args)
    assert deploy.bundle_main() == 0
    output = capsys.readouterr().out
    result = json.loads(output)
    assert result["component"] == component and result["action"] == action
    assert authorization_id not in output
    if action == "status":
        assert calls == [] and result["status"] == "OBSERVATION"
    elif component == "homeassistant":
        assert calls == ([("ha-check", candidate_id)] if action == "check" else [
            ("ha-intent", action.upper(), candidate_id),
        ])
        assert result["usb_required"] is True
    elif component == "broker" and action == "install":
        assert calls == [("broker-install", {
            "authorization_id": authorization_id, "confirmation": confirmation,
            "expected_transaction_id": transaction_id,
        })]
    elif component == "broker":
        assert calls == [(f"broker-{action}", target, baseline, component_archive)]
    elif action == "install":
        assert calls == [("manager-install", target, baseline, component_archive, {
            "authorization_id": authorization_id, "confirmation": confirmation,
            "expected_release_id": candidate_id,
        })]
    else:
        assert calls == [("manager-verified",)]


def test_product_entry_rejects_multi_component_and_foreign_manifest(monkeypatch, capsys):
    import n3w_t1_core_updater_product_entry as entry

    monkeypatch.setattr(entry.os, "geteuid", lambda: 0)
    monkeypatch.setattr(entry, "LocalHaPredecessorRuntime", SimpleNamespace)
    with pytest.raises(SystemExit) as error:
        entry.cli(["manager", "broker", "install"])
    assert error.value.code == 2
    monkeypatch.setattr(entry.ComponentTarget, "load", lambda _: SimpleNamespace(component="broker"))
    monkeypatch.setattr(entry.UpgradeBaseline, "load", lambda _: pytest.fail("cross-component candidate"))
    assert entry.cli(["manager", "prepare", "--target-manifest", "target", "--baseline-manifest", "baseline"]) == 2
    assert json.loads(capsys.readouterr().out)["reason"] == "product_update_component_mismatch"


def test_exact_package_installs_and_executes_self_contained_recovery(package, tmp_path):
    staged, digest, head = package
    assert deploy.build(REPO, head, tmp_path / "repeated-build") == digest
    root = tmp_path / "host"
    root.mkdir()
    manager = Systemd(root)
    result = deploy.install(staged, digest, root=root, systemctl=manager)
    assert result == {
        "schema": deploy.SCHEMA, "source_head": head, "installed": True, "units_started": False,
    }
    assert manager.enabled == set(deploy.PERSISTENT_UNITS)
    assert manager.changes == [("--no-reload", "enable", *deploy.PERSISTENT_UNITS), ("daemon-reload",)]
    installed = root / deploy.DESTINATIONS[deploy.ARCHIVE]
    for name, target in deploy.DESTINATIONS.items():
        assert (root / target).read_bytes() == (staged / name).read_bytes()
        assert (root / target).stat().st_mode & 0o777 == 0o644
    assert (staged / deploy.MONITORING_CONFIG).read_bytes() == (
        (REPO / deploy.BASE_HA_CONFIG).read_bytes() + deploy.MONITORING_CONFIGURATION
    )
    assert (staged / deploy.MONITORING_MODULE).read_bytes() == (
        REPO / deploy.MONITORING_SOURCE / "__init__.py"
    ).read_bytes()
    monitoring_manifest = json.loads((staged / deploy.MONITORING_MANIFEST).read_bytes())
    assert monitoring_manifest["domain"] == "n3w_ota_monitoring"
    assert {"mqtt", "n3w_mqtt_bootstrap"} <= set(monitoring_manifest["dependencies"])
    stdout = subprocess.check_output((sys.executable, "-I", installed, "--help"), cwd=tmp_path, text=True)
    assert all(flag in stdout for flag in ("--check-application-start", "--resume-pending", "--install-requested", "--serve-ipc"))
    assert "--issue-prepare-authority" in stdout and "--issue-install-authority" in stdout
    assert "--maintenance-submit-approved-release" in stdout and "--release-identity" in stdout
    assert "--retire-precutover-failure" in stdout
    assert "--product-status" in stdout
    product_help = subprocess.check_output(
        (sys.executable, "-I", installed, "product-update", "--help"), cwd=tmp_path, text=True,
    )
    assert "{manager,homeassistant,broker}" in product_help
    capability = subprocess.check_output(
        (sys.executable, "-I", installed, "--manager-recovery-capability"), cwd=tmp_path, text=True,
    )
    assert capability.strip() == "MANAGER_RECOVERY_GUARD_V2"
    target_acceptance = subprocess.check_output(
        (sys.executable, "-I", installed, "--manager-target-acceptance-capability"), cwd=tmp_path, text=True,
    )
    assert target_acceptance.strip() == "MANAGER_TARGET_ACCEPTANCE_V1"
    for name in (deploy.RECOVERY_STARTUP_UNIT, deploy.RECOVERY_RETRY_UNIT):
        unit = root / deploy.DESTINATIONS[name]
        assert "ConditionPathExists=|/var/lib/n3w-t1-core-updater/upgrade.json\n" in unit.read_text()
    retry = (root / deploy.DESTINATIONS[deploy.RECOVERY_RETRY_UNIT]).read_text()
    for component in ("manager", "broker"):
        assert f"ConditionPathExists=|/var/lib/n3w-t1-core-updater/signed-releases/{component}-product-approval.json\n" in retry
    check_help = subprocess.check_output(
        (sys.executable, "-I", installed, "check-candidate-activation", "--help"), cwd=tmp_path, text=True,
    )
    assert "--manifest-sha256" in check_help
    activate_help = subprocess.check_output(
        (sys.executable, "-I", installed, "activate-candidate-runtime", "--help"), cwd=tmp_path, text=True,
    )
    assert "--manifest-sha256" in activate_help
    stage_help = subprocess.check_output(
        (sys.executable, "-I", installed, "materialize-candidate", "--help"), cwd=tmp_path, text=True,
    )
    assert "--approved-manifest-sha256" in stage_help
    for command in ("check-signed-release", "materialize-signed-candidate"):
        signed_help = subprocess.check_output(
            (sys.executable, "-I", installed, command, "--help"), cwd=tmp_path, text=True,
        )
        assert "--trust-policy" in signed_help
    assert deploy.install(staged, digest, root=root, systemctl=manager) == result
    assert manager.changes[2:] == [("daemon-reload",)]


def test_live_candidate_renderer_injects_predecessor_version(monkeypatch):
    calls = []

    def run(argv, **kwargs):
        calls.append((argv, kwargs))
        return SimpleNamespace(returncode=0, stdout=b"{}", stderr=b"")

    monkeypatch.setattr(deploy.subprocess, "run", run)

    assert deploy._render_candidate_compose(Path("/tmp/active.yml")) == {}
    assert calls[-1][1]["env"] == {"PATH": os.defpath}

    assert deploy._render_candidate_compose(
        Path("/tmp/candidate.yml"), predecessor_version="2026.10.4",
    ) == {}
    assert calls[-1][1]["env"] == {
        "PATH": os.defpath,
        "GH_N3W_T1_OTA_INSTALLED_VERSION": "2026.10.4",
    }

    with pytest.raises(UpdaterError, match="predecessor_version_invalid"):
        deploy._render_candidate_compose(
            Path("/tmp/candidate.yml"), predecessor_version="not-a-version",
        )


def test_live_candidate_renderer_reports_missing_required_variable(monkeypatch):
    def run(argv, **kwargs):
        return SimpleNamespace(
            returncode=1,
            stdout=b"",
            stderr=(
                b"error while interpolating services.broker.image: required variable "
                b"GH_BROKER_IMAGE is missing a value: GH_BROKER_IMAGE required"
            ),
        )

    monkeypatch.setattr(deploy.subprocess, "run", run)
    with pytest.raises(
        UpdaterError,
        match="compose_required_variable_missing:GH_BROKER_IMAGE",
    ):
        deploy._render_candidate_compose(Path("/tmp/candidate.yml"))


def test_runtime_candidate_preserves_production_hybrid_binding_contract(tmp_path, monkeypatch):
    docker_bin = shutil.which("docker")
    if docker_bin is None:
        pytest.skip("Docker Compose CLI unavailable")

    active = tmp_path / "docker-compose.yml"
    env_file = tmp_path / "docker-compose.env"
    candidate = tmp_path / deploy.CANDIDATE_COMPOSE

    manager = "local/greenhouse-manager:fixture"
    homeassistant = "local/n3w-homeassistant:2026.10.4-fixture"
    broker = "local/n3w-mosquitto:2.1.2-fixture"

    active_text = (REPO / deploy.BASE_COMPOSE).read_text()
    active_text = active_text.replace(
        '    image: "${GH_BROKER_IMAGE:?GH_BROKER_IMAGE required}"',
        f"    image: {broker}",
        1,
    )
    active_text = active_text.replace(
        "    tmpfs:\n      - /mosquitto/log\n",
        "",
        1,
    )
    assert "GH_BROKER_IMAGE" not in active_text
    assert "/mosquitto/log" not in active_text
    active.write_text(active_text)

    env_file.write_text(
        "\n".join([
            f"GH_MANAGER_IMAGE={manager}",
            f"GH_HOMEASSISTANT_IMAGE={homeassistant}",
            "GH_MQTT_CLIENT_ID=fixture-manager",
            "GH_MQTT_USERNAME=fixture-manager",
            "GH_N3W_PAIRING_MANAGER_ID=fixture-manager",
            "GH_N3W_PROVISIONING_CLIENT_ID=fixture-provisioning",
            "GH_N3W_PROVISIONING_USERNAME=fixture-provisioning",
            "GH_SYSTEM_ID=fixture",
            "",
        ])
    )
    assert "GH_BROKER_IMAGE=" not in env_file.read_text()

    monkeypatch.setattr(deploy, "DOCKER_BIN", docker_bin)
    monkeypatch.setattr(deploy, "COMPOSE", active)
    monkeypatch.setattr(deploy, "COMPOSE_ENV", env_file)

    before = deploy._render_candidate_compose(active)
    candidate.write_bytes(deploy._candidate_compose(active.read_bytes()))
    after = deploy._render_candidate_compose(
        candidate, predecessor_version="2026.10.4",
    )
    deploy._verify_candidate_delta(before, copy.deepcopy(after), "2026.10.4")
    assert after["services"]["broker"] == before["services"]["broker"]


def test_candidate_compose_renders_only_ota_and_ha_monitoring_bindings(package, tmp_path):
    if shutil.which("docker") is None:
        pytest.skip("Docker Compose CLI unavailable")
    staged, _, _ = package
    base = REPO / deploy.BASE_COMPOSE
    candidate = staged / deploy.CANDIDATE_COMPOSE
    environment = {
        **os.environ,
        "GH_BROKER_IMAGE": "local/n3w-mosquitto:fixture",
        "GH_MANAGER_IMAGE": "local/greenhouse-manager:fixture",
        "GH_HOMEASSISTANT_IMAGE": "local/n3w-homeassistant:fixture",
        "GH_MQTT_CLIENT_ID": "fixture-manager",
        "GH_MQTT_USERNAME": "fixture-manager",
        "GH_N3W_PAIRING_MANAGER_ID": "fixture-manager",
        "GH_N3W_PROVISIONING_CLIENT_ID": "fixture-provisioning",
        "GH_N3W_PROVISIONING_USERNAME": "fixture-provisioning",
        "GH_SYSTEM_ID": "fixture",
        "GH_N3W_T1_OTA_INSTALLED_VERSION": "2026.10.0",
    }

    def render(path):
        return json.loads(subprocess.check_output(
            ("docker", "compose", "-f", str(path), "--profile", "application", "config", "--format", "json"),
            env=environment, cwd=tmp_path,
        ))

    original = render(base)
    configured = render(candidate)
    deploy._verify_candidate_delta(original, copy.deepcopy(configured), "2026.10.0")
    manager = configured["services"]["manager"]
    expected = {
        "GH_N3W_T1_OTA_ENABLED": "true",
        "GH_N3W_T1_OTA_INSTALLED_VERSION": "2026.10.0",
        "GH_N3W_T1_OTA_MANIFEST_PATH": str(IPC_SOCKET.with_name(APPROVED_MANIFEST)),
        "GH_N3W_T1_OTA_SOCKET_PATH": str(IPC_SOCKET),
    }
    assert {key: manager["environment"].pop(key) for key in expected} == expected
    assert "create_host_path: false" in candidate.read_text()
    ota_mount = next(volume for volume in manager["volumes"] if volume["target"] == str(IPC_SOCKET.parent))
    assert ota_mount["type"] == "bind"
    assert ota_mount["source"] == str(IPC_SOCKET.parent)
    assert ota_mount["read_only"] is True
    assert ota_mount.get("bind", {}).get("create_host_path", False) is False
    ha = configured["services"]["homeassistant"]
    assert ha["environment"] == {"GH_SYSTEM_ID": manager["environment"]["GH_SYSTEM_ID"]}
    bindings = {volume["target"]: volume for volume in ha["volumes"]}
    assert bindings[deploy.HA_CONFIG_TARGET]["source"] == f"/{deploy.DESTINATIONS[deploy.MONITORING_CONFIG]}"
    assert bindings[deploy.MONITORING_TARGET]["source"] == str(deploy.MONITORING_DESTINATION)
    assert all(bindings[target]["read_only"] is True for target in (deploy.HA_CONFIG_TARGET, deploy.MONITORING_TARGET))
    environment["GH_N3W_T1_OTA_INSTALLED_VERSION"] = ""
    with pytest.raises(subprocess.CalledProcessError):
        render(candidate)
    assert render(base) == original


def test_candidate_runtime_activation_is_transaction_idle_and_self_tested(package, tmp_path, monkeypatch):
    staged, digest, head = package
    root = tmp_path / "host"
    root.mkdir()
    deploy.install(staged, digest, root=root, systemctl=Systemd(root))

    active_path = root / deploy.COMPOSE.relative_to("/")
    env_path = root / deploy.COMPOSE_ENV.relative_to("/")
    active_path.parent.mkdir(parents=True, exist_ok=True)
    original = (REPO / deploy.BASE_COMPOSE).read_bytes()
    active_path.write_bytes(original)

    ref = "local/n3w-homeassistant:2026.10.0-01234567"
    env_path.write_text(
        "GH_MANAGER_IMAGE=manager\n"
        f"GH_HOMEASSISTANT_IMAGE={ref}\n"
        "GH_SYSTEM_ID=fixture\n"
    )
    active = {"services": {
        "manager": {"environment": {"GH_SYSTEM_ID": "fixture"}, "volumes": [], "image": "manager"},
        "broker": {"image": "broker"},
        "homeassistant": {"image": ref, "volumes": [{
            "type": "bind", "source": deploy.ACTIVE_HA_CONFIG,
            "target": deploy.HA_CONFIG_TARGET, "read_only": True,
        }]},
    }}
    proposed = copy.deepcopy(active)
    proposed["services"]["manager"]["environment"].update(deploy._candidate_settings("2026.10.0"))
    proposed["services"]["manager"]["volumes"] = [{
        "type": "bind", "source": str(IPC_SOCKET.parent), "target": str(IPC_SOCKET.parent),
        "read_only": True, "bind": {"create_host_path": False},
    }]
    ha = proposed["services"]["homeassistant"]
    ha["environment"] = {"GH_SYSTEM_ID": "fixture"}
    ha["volumes"][0]["source"] = f"/{deploy.DESTINATIONS[deploy.MONITORING_CONFIG]}"
    ha["volumes"].append({
        "type": "bind", "source": str(deploy.MONITORING_DESTINATION),
        "target": deploy.MONITORING_TARGET, "read_only": True,
        "bind": {"create_host_path": False},
    })

    monkeypatch.setattr(deploy, "check_candidate_activation", lambda *a, **k: {
        "source_head": head,
        "status": "CANDIDATE_ACTIVATION_PREFLIGHT_PASS",
        "predecessor_version": "2026.10.0",
        "manager_monitoring_self_test_available": True,
        "monitoring_mode": "natural_with_self_test_fallback",
    })

    actions = []
    binding = {"images": {
        "manager": {"reference": "manager"},
        "broker": {"reference": "broker"},
        "homeassistant": {"reference": ref},
    }}

    class Runtime:
        def candidate_manager_monitoring_self_test_available(self):
            return True

        def _runtime(self, name):
            assert name == "homeassistant"
            return {"image_ref": ref, "image_id": "sha256:" + "c" * 64}

        def capture_start_binding(self, document):
            assert document["current_image_ref"] == ref
            return copy.deepcopy(binding)

        def stop_services(self):
            actions.append("stop")

        def start_services(self, *, readiness_timeout):
            assert readiness_timeout == deploy.HOMEASSISTANT_SERVICES_READINESS_TIMEOUT_SECONDS
            actions.append("start")

        def _replace_product_file(self, path, payload, *, verify_error):
            actions.append(("replace", sha256_bytes(payload)))
            path.write_bytes(payload)
            return sha256_bytes(payload)

        def acceptance_observer(self):
            return SimpleNamespace(
                run_monitoring_self_test=lambda: SimpleNamespace(verdict="PASS", sha256="a" * 64)
            )

    def render(path, *, predecessor_version=None):
        if "GH_N3W_T1_OTA_ENABLED" in path.read_text():
            return copy.deepcopy(proposed)
        return copy.deepcopy(active)

    result = deploy.activate_candidate_runtime(
        staged, digest, root=root, runtime=Runtime(),
        systemctl=lambda *a, **k: "", render=render,
    )
    assert result["status"] == "CANDIDATE_RUNTIME_ACTIVATED"
    assert result["source_head"] == head
    assert result["monitoring_self_test_sha256"] == "a" * 64
    assert result["runtime_images_unchanged"] is True
    assert result["installed_version_env_bound"] is True
    assert result["broker_mutation"] is False
    assert "stop" in actions and actions[-1] == "start"
    assert "GH_N3W_T1_OTA_ENABLED" in active_path.read_text()
    assert "GH_N3W_T1_OTA_INSTALLED_VERSION=2026.10.0" in env_path.read_text()


@pytest.mark.parametrize("fault", [
    None, "empty_bind", "socket", "version", "mount", "create_path", "broker", "transaction",
    "monitoring_mount", "system_id", "active_config", "manager_probe", "legacy_manager",
])
def test_activation_preflight_is_read_only(package, tmp_path, monkeypatch, fault):
    staged, digest, head = package
    root = tmp_path / "host"
    root.mkdir()
    manager = Systemd(root)
    deploy.install(staged, digest, root=root, systemctl=manager)
    path = root / IPC_SOCKET.relative_to("/")
    path.parent.mkdir(parents=True)
    path.parent.chmod(0o755)
    path.touch()
    original_lstat = Path.lstat

    def lstat(candidate):
        if candidate == path:
            return SimpleNamespace(
                st_mode=stat.S_IFSOCK | 0o660, st_uid=os.geteuid(), st_gid=deploy.MANAGER_PEER_UID,
            )
        return original_lstat(candidate)

    monkeypatch.setattr(Path, "lstat", lstat)

    def unit_status(*args):
        if args[0] == "is-enabled":
            return manager(*args)
        assert args == ("show", "--property=SubState", "--value", deploy.IPC_SOCKET_UNIT)
        return "dead" if fault == "socket" else "listening"

    ref = "local/n3w-homeassistant:2026.10.0-01234567"
    config = root / deploy.ACTIVE_HA_CONFIG.removeprefix("/")
    config.parent.mkdir(parents=True)
    config.write_bytes(b"drift\n" if fault == "active_config" else (REPO / deploy.BASE_HA_CONFIG).read_bytes())
    config.chmod(0o644)
    active = {"services": {
        "manager": {"environment": {"GH_SYSTEM_ID": "fixture"}, "volumes": [], "image": "manager"},
        "broker": {"image": "broker"},
        "homeassistant": {"image": ref, "volumes": [{
            "type": "bind", "source": deploy.ACTIVE_HA_CONFIG, "target": deploy.HA_CONFIG_TARGET, "read_only": True,
        }]},
    }}
    proposed = copy.deepcopy(active)
    proposed["services"]["manager"]["environment"].update(deploy._candidate_settings(
        "2026.10.4" if fault == "version" else "2026.10.0",
    ))
    proposed["services"]["manager"]["volumes"] = [{
        "type": "bind", "source": str(IPC_SOCKET.parent), "target": str(IPC_SOCKET.parent),
        "read_only": fault != "mount", "bind": {} if fault == "empty_bind" else {
            "create_host_path": fault == "create_path",
        },
    }]
    ha = proposed["services"]["homeassistant"]
    ha["environment"] = {"GH_SYSTEM_ID": "different" if fault == "system_id" else "fixture"}
    ha["volumes"][0]["source"] = f"/{deploy.DESTINATIONS[deploy.MONITORING_CONFIG]}"
    ha["volumes"].append({
        "type": "bind", "source": str(deploy.MONITORING_DESTINATION), "target": deploy.MONITORING_TARGET,
        "read_only": fault != "monitoring_mount",
    })
    if fault == "broker":
        proposed["services"]["broker"]["image"] = "unexpected"
    if fault == "transaction":
        store = HaUsbStateStore(root / deploy.STATE_ROOT_V2.relative_to("/"))
        store.write(ha_usb_transaction())

    active_path = root / deploy.COMPOSE.relative_to("/")
    active_path.parent.mkdir(parents=True, exist_ok=True)
    active_payload = (REPO / deploy.BASE_COMPOSE).read_bytes()
    active_path.write_bytes(active_payload)

    observed = {"image_ref": ref, "image_id": "sha256:" + "c" * 64}
    bound = []

    def capture_binding(document):
        bound.append(document)
        return {"images": {name: {"reference": config["image"]} for name, config in active["services"].items()}}

    manager_checks = []

    def candidate_manager_monitoring_self_test_available():
        manager_checks.append(True)
        if fault == "manager_probe":
            raise UpdaterError("ha_recovery_candidate_manager_monitoring_probe_failed")
        return fault != "legacy_manager"

    runtime = SimpleNamespace(
        _runtime=lambda name: observed,
        capture_start_binding=capture_binding,
        image_binding_modes_v2=lambda: {"homeassistant": "dynamic"},
        candidate_manager_monitoring_self_test_available=candidate_manager_monitoring_self_test_available,
    )

    render_calls = []

    def render(candidate, *, predecessor_version=None):
        render_calls.append((candidate.name, predecessor_version))
        return copy.deepcopy(active if candidate.name == "docker-compose.yml" else proposed)

    errors = {
        "socket": "candidate_socket_unavailable", "version": "manager_settings_drift",
        "mount": "manager_mount_drift", "create_path": "manager_mount_drift",
        "broker": "unexpected_compose_change", "transaction": "transaction_active",
        "monitoring_mount": "ha_monitoring_mount_drift", "system_id": "ha_environment_drift",
        "active_config": "install_existing_file_drift", "manager_probe": "manager_monitoring_probe_failed",
        "legacy_manager": "manager_monitoring_self_test_required",
    }
    changes = manager.changes[:]
    if fault in errors:
        with pytest.raises(UpdaterError, match=errors[fault]):
            deploy.check_candidate_activation(
                staged, digest, root=root, runtime=runtime, systemctl=unit_status, render=render,
            )
    else:
        result = deploy.check_candidate_activation(
            staged, digest, root=root, runtime=runtime, systemctl=unit_status, render=render,
        )
        assert result == {
            "source_head": head,
            "status": "CANDIDATE_ACTIVATION_PREFLIGHT_PASS",
            "predecessor_version": "2026.10.0",
            "manager_monitoring_self_test_available": True,
            "monitoring_mode": "natural_with_self_test_fallback",
        }
        assert bound == [{
            "current_image_ref": observed["image_ref"], "current_image_identity": {"runtime_image_id": observed["image_id"]},
        }]
    assert manager.changes == changes
    if fault not in {"socket", "transaction", "active_config"}:
        assert ("ha-ota-candidate.compose.yml", "2026.10.0") in render_calls
    if fault not in {
        "socket", "transaction", "active_config", "version", "mount", "create_path",
        "broker", "monitoring_mount", "system_id",
    }:
        assert manager_checks == [True]
    assert active_path.read_bytes() == active_payload


@pytest.mark.parametrize("fault", [None, "manifest_digest", "archive_digest", "extra_tag", "interrupted_publication"])
def test_materialize_candidate_is_bound_and_retryable(tmp_path, monkeypatch, fault):
    target = json.loads((REPO / "infra/n3w-t1/upgrades/homeassistant-2026.10.4.json").read_bytes())
    source = tmp_path / "incoming.tar"
    layer = b"test layer"
    config = json.dumps({
        "architecture": "arm64", "os": "linux", "config": {"Entrypoint": ["homeassistant"]},
        "rootfs": {"type": "layers", "diff_ids": ["sha256:" + sha256_bytes(layer)]},
    }).encode()
    config_name = sha256_bytes(config) + ".json"
    tags = [target["target_image_ref"]]
    if fault == "extra_tag":
        tags.append("local/unrelated:fixture")
    saved = [{"Config": config_name, "RepoTags": tags, "Layers": ["layer.tar"]}]
    with tarfile.open(source, "w") as archive:
        for name, value in ((config_name, config), ("manifest.json", json.dumps(saved).encode()), ("layer.tar", layer)):
            member = tarfile.TarInfo(name)
            member.size = len(value)
            archive.addfile(member, io.BytesIO(value))
    target["target_archive_sha256"] = "0" * 64 if fault == "archive_digest" else sha256_bytes(source.read_bytes())
    manifest = tmp_path / "approval.json"
    release = "homeassistant-2026.10.4"
    manifest.write_text(json.dumps({
        "schema": APPROVED_MANIFEST_SCHEMA, "release_identity": release, "version": "2026.10.4",
        "approval_status": "APPROVED", "signature_status": "VERIFIED", "validity_status": "VALID",
        "verification_status": "PASS", "target_archive_size_bytes": source.stat().st_size, "target": target,
    }))
    approved_digest = "0" * 64 if fault == "manifest_digest" else sha256_bytes(manifest.read_bytes())
    current = {"image_ref": target["expected_predecessor_image_ref"], "image_id": "sha256:" + "d" * 64,
               "platform": "linux/arm64"}
    root = tmp_path / "host"
    outbound = root / IPC_SOCKET.parent.relative_to("/")
    outbound.mkdir(parents=True)
    outbound.chmod(0o755)
    store = HaUsbStateStore(root / deploy.STATE_ROOT_V2.relative_to("/"))
    public_manifest, pin = outbound / APPROVED_MANIFEST, store.root / RELEASE_PIN
    runtime = SimpleNamespace(
        _runtime=lambda service: current, _open_target_source=deploy.LocalHaPredecessorRuntime._open_target_source,
        capture_start_binding=lambda transaction: transaction,
    )
    resolver = LocalApprovedHaRelease(pin, public_manifest, lambda: current)

    def materialize():
        return deploy.materialize_candidate(manifest, approved_digest, source, 0x7FFFFFFF, root=root, runtime=runtime)

    if fault in {"manifest_digest", "archive_digest", "extra_tag"}:
        reason = {"manifest_digest": "approval_digest_mismatch", "archive_digest": "archive_digest_mismatch",
                  "extra_tag": "image_load_requires_exact_single_tag"}
        with pytest.raises((UpdaterError, PortableImageIdentityError), match=reason[fault]):
            materialize()
        assert not pin.exists() and not public_manifest.exists() and not list(store.root.glob("*.tar"))
        return

    if fault == "interrupted_publication":
        publish = deploy._write_candidate_record
        public_manifest.write_bytes(b"previous manifest")

        def interrupt(path, content, mode):
            if path == public_manifest:
                raise OSError("simulated public manifest interruption")
            publish(path, content, mode)

        with monkeypatch.context() as patch:
            patch.setattr(deploy, "_write_candidate_record", interrupt)
            with pytest.raises(OSError, match="simulated public manifest interruption"):
                materialize()
        with pytest.raises(UpdaterV2Error, match="release_digest_mismatch"):
            resolver.resolve_homeassistant_release(release)

    result = materialize()
    staged = Path(result["target_source"])
    assert result["status"] == "CANDIDATE_MATERIALIZED" and staged.parent == store.root
    assert staged.read_bytes() == source.read_bytes() and staged.stat().st_mode & 0o777 == 0o600
    assert public_manifest.read_bytes() == manifest.read_bytes() and public_manifest.stat().st_mode & 0o777 == 0o644
    assert pin.stat().st_mode & 0o777 == 0o600
    source.unlink()
    assert materialize() == result
    assert store.read() is None
    executor = HaUsbIpcExecutor(store=store, admission_resolver=resolver)
    assert executor.submit("PREPARE", release)["phase"] == "PREPARE_REQUESTED"
    assert store.read()["target_archive_sha256"] == target["target_archive_sha256"]
    assert store.read()["authorization_consumed"] is False
    with pytest.raises(UpdaterError, match="transaction_active"):
        materialize()


@pytest.mark.parametrize("fault", ["payload", "candidate_compose", "active_transaction", "existing_file"])
def test_recovery_install_rejects_unverified_or_busy_install(package, tmp_path, fault):
    staged, digest, _ = package
    root = tmp_path / "host"
    root.mkdir()
    manager = Systemd(root)
    if fault == "payload":
        (staged / deploy.RECOVERY_TIMER).write_bytes(b"changed timer")
        reason = "payload_digest_mismatch"
    elif fault == "candidate_compose":
        (staged / deploy.CANDIDATE_COMPOSE).write_bytes(b"changed compose")
        reason = "payload_digest_mismatch"
    elif fault == "active_transaction":
        store = HaUsbStateStore(root / deploy.STATE_ROOT_V2.relative_to("/"))
        store.write(ha_usb_transaction())
        reason = "transaction_active"
    else:
        existing = root / deploy.DESTINATIONS[deploy.RECOVERY_TIMER]
        existing.parent.mkdir(parents=True)
        existing.write_bytes(b"administrator file")
        reason = "existing_file_drift"
    with pytest.raises(UpdaterError, match=reason):
        deploy.install(staged, digest, root=root, systemctl=manager)
    assert not manager.changes
    assert not (root / deploy.DESTINATIONS[deploy.GUARD]).exists()
    if fault == "existing_file":
        assert existing.read_bytes() == b"administrator file"


def test_recovery_install_can_retry_after_reload_failure(package, tmp_path):
    staged, digest, _ = package
    root = tmp_path / "host"
    root.mkdir()
    manager = Systemd(root)
    manager.fail_reload = True
    with pytest.raises(UpdaterError, match="simulated_systemd_reload_failure"):
        deploy.install(staged, digest, root=root, systemctl=manager)
    assert not manager.enabled
    assert all(not (root / dest).exists() for dest in deploy.DESTINATIONS.values())
    assert deploy.install(staged, digest, root=root, systemctl=manager)["installed"]


LOCAL_MANAGER = "sha256:" + "f" * 64


def manager_doc(image_id):
    return {"Id": image_id, "Os": "linux", "Architecture": "arm64", "Config": {"Cmd": ["manager"]},
            "RootFS": {"Layers": ["sha256:" + "b" * 64]}}


@pytest.fixture
def factory(tmp_path, request):
    import base64

    import n3w_t1_core_updater_self_update as updater
    import n3w_t1_core_updater_signed_release as business
    from test_n3w_t1_core_updater_release_contract import make_signer

    head = subprocess.check_output(("git", "rev-parse", "HEAD"), cwd=REPO, text=True).strip()
    folder = tmp_path / "factory"
    image = "sha256:" + "a" * 64
    cross_store = getattr(request, "param", False)
    identity = deploy.factory_identity(manager_doc(image)) if cross_store else None
    digest = deploy.build_factory(REPO, head, folder, image, identity)
    if cross_store:
        image = LOCAL_MANAGER
    policy = tmp_path / "authority.json"

    def key():
        return base64.b64encode(make_signer(tmp_path)[0]).decode()

    policy.write_text(json.dumps({
        "schema": deploy.FACTORY_SCHEMA, "source_head": head, "manifest_sha256": digest,
        "updater_version": "0.2.0",
        "updater_trust": {"schema": updater.TRUST_SCHEMA, "public_key_der_base64": key()},
        "business_trust": {"schema": business.TRUST_SCHEMA, "public_key_der_base64": key(),
                           "base_url": "https://example.org/releases", "minimum_index_sequence": 7},
    }))
    policy.chmod(0o600)
    root = tmp_path / "host"
    root.mkdir()
    return folder, policy, root, image


@pytest.mark.parametrize("fault", ["swap", "missing", "source", "architecture", "version", "trust", "unsafe"])
def test_factory_rejects_unbound_material_before_write(factory, tmp_path, fault):
    folder, policy, root, _ = factory
    raw = json.loads(policy.read_bytes())
    machine = "aarch64"
    recovery = folder / "recovery/recovery.pyz"
    launcher = folder / "launcher/launcher.pyz"
    if fault == "swap":
        a, b = recovery.read_bytes(), launcher.read_bytes()
        recovery.write_bytes(b)
        launcher.write_bytes(a)
    elif fault == "missing":
        launcher.unlink()
    elif fault == "source":
        raw["source_head"] = "f" * 40
    elif fault == "architecture":
        machine = "x86_64"
    elif fault == "version":
        raw["updater_version"] = "../1"
    elif fault == "trust":
        raw["updater_trust"]["public_key_der_base64"] = raw["business_trust"]["public_key_der_base64"]
    else:
        launcher.chmod(0o666)
    policy.write_text(json.dumps(raw))
    from n3w_t1_core_updater_bootstrap import BootstrapError
    with pytest.raises((UpdaterError, UpdaterV2Error, BootstrapError)):
        deploy.install_factory(folder, policy, root=root, machine=machine)
    assert not list(root.iterdir())


@pytest.mark.parametrize("interrupted", [None, "updater-installed.json", "updater-activation.json", "updater-bootstrap.json"])
def test_factory_enrollment_retry_and_watermark(factory, tmp_path, monkeypatch, interrupted):
    import n3w_t1_core_updater_bootstrap as boot

    folder, policy, root, _ = factory
    work = tmp_path / "work"
    work.mkdir()
    binding, *inputs = deploy._factory_inputs(folder, policy, work, "aarch64")
    state = root / boot.STATE_ROOT.relative_to("/")
    systemd = Systemd(root)
    if interrupted:
        write = boot._write_record

        def fail(path, fd, name, value):
            if name == interrupted:
                raise OSError("interrupted")
            write(path, fd, name, value)

        with monkeypatch.context() as patch:
            patch.setattr(boot, "_write_record", fail)
            with pytest.raises(OSError, match="interrupted"):
                deploy._enroll_factory(root, *inputs)
        assert not systemd.enabled
    accepted = deploy._enroll_factory(root, *inputs)
    assert accepted.read_bytes() == (folder / "recovery/recovery.pyz").read_bytes()
    launcher = root / deploy.DESTINATIONS[deploy.ARCHIVE]
    assert launcher.read_bytes() == (folder / "launcher/launcher.pyz").read_bytes()
    deploy.install(work / "recovery", binding["recovery"], root=root, systemctl=systemd)
    record = state / boot.INSTALLED_RECORD
    installed = json.loads(record.read_bytes())
    installed["highest_accepted_version"] = "1.0.0"
    record.write_text(json.dumps(installed))
    before = {p: p.read_bytes() for p in state.rglob("*") if p.is_file()}
    assert deploy._enroll_factory(root, *inputs) == accepted
    deploy.install(work / "recovery", binding["recovery"], root=root, systemctl=systemd)
    assert all(p.read_bytes() == raw for p, raw in before.items())
    assert launcher.read_bytes() == (folder / "launcher/launcher.pyz").read_bytes()
    accepted.unlink()
    with pytest.raises(FileNotFoundError):
        deploy._enroll_factory(root, *inputs)
    assert not accepted.exists()


@pytest.mark.parametrize("failure", [False, True])
@pytest.mark.parametrize("factory", [False, True], indirect=True, ids=["legacy", "cross-store"])
def test_empty_factory_composes_and_retries_with_real_manager(factory, monkeypatch, failure):
    if not shutil.which("docker"):
        pytest.skip("Docker Compose unavailable")
    import n3w_t1_core_updater_bootstrap as boot
    from greenhouse_manager.runtime import config
    from greenhouse_manager.runtime.n3w_manager_runtime_wiring import (
        build_t1_ota_manager,
    )

    folder, policy, root, image = factory
    active = root / deploy.COMPOSE.relative_to("/")
    active.parent.mkdir(parents=True)
    base = (REPO / deploy.BASE_COMPOSE).read_bytes()
    active.write_bytes(base)
    config_path = root / deploy.ACTIVE_HA_CONFIG.removeprefix("/")
    config_path.parent.mkdir(parents=True)
    config_path.write_bytes((REPO / deploy.BASE_HA_CONFIG).read_bytes())
    config_path.chmod(0o644)
    ref = "local/n3w-homeassistant:2026.10.0-01234567"
    env_path = root / deploy.COMPOSE_ENV.relative_to("/")
    env_path.write_text(
        f"GH_HOMEASSISTANT_IMAGE={ref}\nGH_MANAGER_IMAGE=local/greenhouse-manager:fixture\n"
        "GH_SYSTEM_ID=fixture\nGH_BROKER_IMAGE=local/n3w-mosquitto:fixture\n"
        "GH_MQTT_USERNAME=fixture\nGH_MQTT_CLIENT_ID=fixture\nGH_N3W_PAIRING_MANAGER_ID=fixture\n"
        "GH_N3W_PROVISIONING_USERNAME=provision\nGH_N3W_PROVISIONING_CLIENT_ID=provision\n"
    )
    original_env = env_path.read_bytes()

    def render(path, *, predecessor_version=None):
        env = {"PATH": os.environ["PATH"], "HOME": os.environ["HOME"]}
        if predecessor_version:
            env["GH_N3W_T1_OTA_INSTALLED_VERSION"] = predecessor_version
        return json.loads(subprocess.check_output((
            "docker", "compose", "--env-file", str(env_path), "--profile", "*", "-f", str(path),
            "config", "--format", "json",
        ), env=env))

    def check_runtime(ota):
        import n3w_t1_core_updater_host as updater_host
        import n3w_t1_f4_activation_host as host

        services = render(active)["services"]
        assert updater_host.N3L_ROOT in updater_host._compose_data_binds(services["manager"])
        updater_host._validate_manager_data_paths(services["manager"]["environment"])
        for name in ("homeassistant", "manager"):
            spec = services[name]
            doc = {
                "Config": {"User": spec.get("user"), "Env": [
                    f"{k}={v}" for k, v in spec.get("environment", {}).items()
                ]},
                "HostConfig": {
                    "NetworkMode": spec["network_mode"], "ReadonlyRootfs": spec.get("read_only"),
                    "Tmpfs": dict(x.split(":", 1) for x in spec.get("tmpfs", [])),
                },
                "Mounts": [
                    {"Type": v["type"], "Destination": v["target"], "Source": v["source"],
                     "RW": not v.get("read_only", False)} for v in spec["volumes"]
                ],
            }
            if name == "homeassistant":
                host._homeassistant_runtime_contract(doc, ota=ota)
                continue
            host._manager_runtime_contract(doc, ota=ota, factory=not ota)
            for mount in doc["Mounts"]:
                mount["RW"] = not mount["RW"]
                with pytest.raises(host.F4Error, match="manager_mount_contract_invalid"):
                    host._manager_runtime_contract(doc, ota=ota, factory=not ota)
                mount["RW"] = not mount["RW"]

    check_runtime(False)
    units = Systemd(root)
    sock = root / IPC_SOCKET.relative_to("/")
    sock.parent.mkdir(parents=True)
    sock.parent.chmod(0o755)
    sock.touch()
    lstat = Path.lstat
    monkeypatch.setattr(Path, "lstat", lambda p: SimpleNamespace(
        st_mode=stat.S_IFSOCK | 0o660, st_uid=os.geteuid(), st_gid=deploy.MANAGER_PEER_UID,
    ) if p == sock else lstat(p))
    events = []

    started_units = set()

    def systemctl(*args, **kwargs):
        if args[0] == "enable":
            units.enabled.add(args[1])
        elif args[0] == "start":
            started_units.update(args[1:])
        elif args[0] == "show":
            if deploy.IPC_SERVICE_UNIT in args:
                assert deploy.IPC_SERVICE_UNIT in started_units
                return "Type=notify\nActiveState=active\nSubState=running\nResult=success\nMainPID=4242\n"
            return "listening"
        else:
            return units(*args, **kwargs)

    def probe(argv, **kwargs):
        assert argv[-1] == "--probe-updater-ipc" and kwargs["user"] == kwargs["group"] == 999
        assert kwargs["extra_groups"] == ()
        events.append("probe")

    def sync(expected, system_id):
        assert expected == image and system_id == "fixture" and events[-1] == "probe"
        events.append("sync")

    monkeypatch.setattr(boot.HostRuntime, "_run", staticmethod(probe))
    monkeypatch.setattr(config, "_read_private_secret", lambda *args, **kwargs: "fixture")
    binding = {"images": {name: {"reference": spec["image"]}
                          for name, spec in render(active)["services"].items()}}
    proof = SimpleNamespace(verdict="FAIL" if failure else "PASS", sha256="a" * 64)
    runtime = SimpleNamespace(
        _runtime=lambda name: {"image_ref": ref, "image_id": image},
        image_document=lambda local_id: manager_doc(local_id) if local_id == image else None,
        image_binding_modes_v2=lambda: {"homeassistant": "dynamic"},
        capture_start_binding=lambda doc: binding,
        candidate_manager_monitoring_self_test_available=lambda: True,
        stop_services=lambda: events.append("stop"),
        start_services=lambda **opts: events.append("start"),
        _replace_product_file=lambda path, data, **opts: path.write_bytes(data),
        acceptance_observer=lambda: SimpleNamespace(run_monitoring_self_test=lambda: proof),
    )

    def install():
        return deploy.install_factory(folder, policy, root=root, machine="arm64", runtime=runtime,
                                      systemctl=systemctl, render=render, sync_roles=sync)

    if failure:
        with pytest.raises(UpdaterError, match="monitoring_self_test_failed"):
            install()
        assert active.read_bytes() == base and env_path.read_bytes() == original_env
        proof.verdict = "PASS"
    assert install()["status"] == "CANDIDATE_RUNTIME_ACTIVATED"
    assert install()["status"] == "REGISTERED_RUNTIME_VERIFIED"
    check_runtime(True)
    assert events[-2:] == ["probe", "sync"]
    with monkeypatch.context() as patch:
        for key, value in render(active)["services"]["manager"]["environment"].items():
            patch.setenv(key, value)
        assert build_t1_ota_manager(config.Settings.from_env()) is not None


@pytest.mark.parametrize("fault", [None, "review_only", "substitution"])
def test_f5_checks_nested_factory_inputs_before_ssh(factory, tmp_path, fault):
    import n3w_t1_production_v2_executor as executor

    folder, policy, _, _ = factory
    base = "runtime-source/opt/HomeAssistant/"
    if fault == "substitution":
        (folder / "launcher/launcher.pyz").write_bytes((folder / "recovery/recovery.pyz").read_bytes())
    runtime = tmp_path / "runtime-payload.tar.gz"
    with tarfile.open(runtime, "w:gz") as archive:
        archive.add(folder, arcname=base + "ota-factory")
        if fault != "review_only":
            archive.add(policy, arcname=base + "ota-factory-policy.json")
    sidecar = tmp_path / "runtime-payload.sha256"
    sidecar.write_text(sha256_bytes(runtime.read_bytes()))
    payload = tmp_path / "f3"
    with tarfile.open(payload, "w") as archive:
        archive.add(runtime, arcname=runtime.name)
        archive.add(sidecar, arcname=sidecar.name)
    head = json.loads(policy.read_bytes())["source_head"]
    if fault:
        with pytest.raises(executor.ProductionExecutorError):
            executor._check_factory_payload(payload, head)
    else:
        executor._check_factory_payload(payload, head)


def test_factory_ipc_unit_includes_notify_and_protection_contract(package):
    import configparser

    staged, _, _ = package
    unit = configparser.ConfigParser()
    name = "n3w-t1-ha-ota-ipc.service"
    assert (staged / name).read_bytes() == (REPO / "infra/n3w-t1/systemd" / name).read_bytes()
    unit.read_string((staged / name).read_text())
    assert unit["Unit"]["StartLimitIntervalSec"] == "60s"
    assert unit["Unit"]["StartLimitBurst"] == "5"
    assert unit["Service"]["Type"] == "notify"
    assert unit["Service"]["WatchdogSec"] == "30s"
    assert unit["Service"]["TimeoutStartSec"] == "30s"
    assert unit["Service"]["Restart"] == "on-failure"
    assert unit["Service"]["RestartSec"] == "1s"


# Exercise the standalone spare CLI in the same exact-source suite as build_factory.
@pytest.fixture
def spare_args(tmp_path, monkeypatch):
    # Emulate the build daemon for CLI subprocesses. Never query the developer's Docker store.
    image = "sha256:" + "a" * 64
    docker = tmp_path / "docker"
    docker.write_text(f"""#!/bin/sh
test "$*" = "image inspect {image}" || exit 1
echo '{json.dumps([manager_doc(image)])}'
""")
    docker.chmod(0o700)
    monkeypatch.setenv("PATH", f"{tmp_path}{os.pathsep}{os.environ['PATH']}")
    import time

    return SimpleNamespace(
        command="kit", output=tmp_path / "kit", manager_image_id="sha256:" + "a" * 64,
        predecessor_version="1.0.0", predecessor_sha256=None, target_version="1.0.1",
        artifact_id=23, expires_at_unix=int(time.time()) + 3600,
    )


def test_spare_release_cli_reproducible_and_verified_by_product(spare_args, tmp_path):
    import zipfile

    import n3w_t1_spare_release as spare

    args = spare_args
    seed = os.urandom(32)
    factory = args.output
    tool = (sys.executable, str(REPO / "tools/n3w_t1_spare_release.py"))
    common = ("--predecessor-version", args.predecessor_version, "--test-seed-pipe")
    candidate = ("--target-version", args.target_version, "--expires-at-unix", str(args.expires_at_unix),
                 "--artifact-id", str(args.artifact_id))
    raw = subprocess.check_output((*tool, "kit", *common, *candidate, "--output", factory,
                                   "--manager-image-id", args.manager_image_id), input=seed)
    receipt = json.loads(raw)
    binding = json.loads((factory / "ota-factory/manifest.json").read_bytes())
    assert binding["manager_image_identity"] == deploy.factory_identity(manager_doc(args.manager_image_id))
    assert receipt["scope"] == "SPARE_TEST_ONLY" and receipt["production_authority"] is False
    assert receipt["candidate"]["status"] == "PASS"
    assert json.loads((factory / "SPARE_TEST_ONLY.json").read_bytes()) == receipt
    policy = json.loads((factory / "factory-public-policy.json").read_bytes())
    assert policy["business_trust"]["public_key_der_base64"] != policy["updater_trust"]["public_key_der_base64"]
    assert policy["business_trust"]["base_url"] == spare.ORIGIN
    offer = factory / "candidate"
    assert {p.name for p in offer.iterdir()} == {"manifest.json", "manifest.sig", "recovery.zip"}
    assert (offer / "manifest.sig").stat().st_size == 64
    with zipfile.ZipFile(offer / "recovery.zip") as archive:
        assert len(archive.infolist()) == 14
        for name in set(deploy.DESTINATIONS) - {deploy.ARCHIVE}:
            assert archive.read(name) == (factory / "ota-factory/recovery" / name).read_bytes()

    state = tmp_path / "state"
    state.mkdir(mode=0o700)
    _, _, _, _, slot, _ = deploy._factory_inputs(
        factory / "ota-factory", factory / "ota-factory-policy.json", state, "aarch64",
    )
    installed = {"schema": spare.update.INSTALLED_SCHEMA, **receipt["predecessor"],
                 "highest_accepted_version": slot.version}
    record = state / "updater-installed.json"
    record.write_text(json.dumps(installed))
    record.chmod(0o600)
    check = (sys.executable, str(REPO / "tools/n3w_t1_core_updater.py"), "check-updater-release",
             "--package", offer, "--state-root", state, "--installed-pyz", state / "recovery/ha-recovery.pyz")
    assert json.loads(subprocess.check_output(check)) == receipt["candidate"]

    replay = tmp_path / "replay"
    rebuild = (*tool, "candidate", *common, *candidate, "--output", replay, "--factory", factory,
               "--predecessor-sha256", slot.pyz_sha256)
    subprocess.run(rebuild, input=seed, check=True, capture_output=True)
    for path in offer.iterdir():
        assert (replay / "candidate" / path.name).read_bytes() == path.read_bytes()
    forbidden = [seed, *(spare._test_key(seed, role).private_bytes_raw() for role in (b"business", b"updater"))]
    for data in [raw, *(p.read_bytes() for p in tmp_path.rglob("*") if p.is_file())]:
        assert all(secret not in data for secret in forbidden)
    (offer / "manifest.sig").write_bytes(bytes(64))
    rejected = subprocess.run(check, capture_output=True)
    assert rejected.returncode != 0 and json.loads(rejected.stdout)["status"] == "REJECTED"


def test_spare_rejects_shared_key_and_invalid_seed():
    import n3w_t1_spare_release as spare

    key = spare.Ed25519PrivateKey.generate().public_key()
    with pytest.raises(UpdaterV2Error, match="updater_release_shared_business_key"):
        spare.public_policy("1.0.0", key, key)
    with pytest.raises(ValueError, match="expected_32"):
        spare._test_key(b"", b"updater")


@pytest.mark.parametrize("version", ["1.0.0", "0.9.0", "not-semver"])
def test_spare_rejects_non_increasing_version(spare_args, version):
    import n3w_t1_spare_release as spare

    spare_args.target_version = version
    with pytest.raises((ValueError, UpdaterV2Error), match="version_invalid|replay_or_downgrade"):
        spare.build(spare_args, spare.Ed25519PrivateKey.generate(), None)
    assert not spare_args.output.exists()


def test_spare_checks_predecessor_signer_and_all_companions(spare_args, tmp_path, monkeypatch):
    import n3w_t1_spare_release as spare

    signer = spare.Ed25519PrivateKey.generate()
    spare_args.command = "factory"
    receipt = spare.build(spare_args, signer, spare.Ed25519PrivateKey.generate().public_key())
    with pytest.raises(FileExistsError):
        spare.build(spare_args, signer, None)
    spare_args.command = "candidate"
    spare_args.factory = spare_args.output
    spare_args.output = tmp_path / "rejected"
    spare_args.predecessor_sha256 = "b" * 64
    with pytest.raises(ValueError, match="predecessor_mismatch"):
        spare.build(spare_args, signer, None)
    spare_args.predecessor_sha256 = receipt["predecessor"]["updater_pyz_sha256"]
    with pytest.raises(ValueError, match="signer_mismatch"):
        spare.build(spare_args, spare.Ed25519PrivateKey.generate(), None)
    original = deploy.build

    def changed_source(repo, head, destination):
        digest = original(repo, head, destination)
        (destination / changed).write_bytes(b"drift")
        return digest

    monkeypatch.setattr(deploy, "build", changed_source)
    for changed in sorted(set(deploy.DESTINATIONS) - {deploy.ARCHIVE}):
        with pytest.raises(ValueError, match="updater_trial_non_pyz_payload_drift"):
            spare.build(spare_args, signer, None)
        assert not spare_args.output.exists()


@pytest.mark.parametrize("factory_mode", [False, True])
def test_program_install_restrictive_umask(request, tmp_path, monkeypatch, factory_mode):
    import n3w_t1_core_updater_bootstrap as boot

    if factory_mode:
        folder, policy, root, image = request.getfixturevalue("factory")
        monkeypatch.setattr(boot.HostRuntime, "_run", staticmethod(lambda *a, **kw: None))
        monkeypatch.setattr(deploy, "activate_candidate_runtime", lambda *a, **kw: "activated")
    else:
        staged, digest, _ = request.getfixturevalue("package")
        root = tmp_path / "host"
        root.mkdir()
    system = root / "etc/systemd/system"
    system.mkdir(parents=True)
    (root / "opt").mkdir()
    ancestors = [tmp_path, root, root / "opt", root / "etc", system.parent, system]
    for path in ancestors:
        path.chmod(0o700)
    units = Systemd(root)

    def systemctl(*args, **kwargs):
        if args[0] == "enable":
            units.enabled.add(args[1])
        elif args[0] == "show":
            return "Type=notify\nActiveState=active\nSubState=running\nResult=success\nMainPID=42"
        elif args[0] != "start":
            return units(*args, **kwargs)

    previous = os.umask(0o077)
    try:
        if factory_mode:
            result = deploy.install_factory(
                folder, policy, root=root, machine="arm64", systemctl=systemctl,
                runtime=SimpleNamespace(_runtime=lambda name: {"image_id": image}),
                render=lambda path: {"services": {"manager": {"environment": {"GH_SYSTEM_ID": "fixture"}}}},
                sync_roles=lambda *args: None,
            )
            assert result == "activated"
        else:
            assert deploy.install(staged, digest, root=root, systemctl=units)["installed"]
    finally:
        os.umask(previous)
    assert all(stat.S_IMODE(path.stat().st_mode) == 0o700 for path in ancestors)
    program = (root / deploy.DESTINATIONS[deploy.ARCHIVE]).parent
    state = root / boot.STATE_ROOT.relative_to("/")
    assert (program / "n3w_ota_monitoring").is_dir()
    if factory_mode:
        assert (program / "releases/0.2.0" / deploy.ARCHIVE).is_file()
        assert (state / "signed-releases/trust.json").is_file()
    for base, directory, file in [(program, 0o755, 0o644), (state, 0o700, 0o600)]:
        for item in (base, *base.rglob("*")):
            assert stat.S_IMODE(item.stat().st_mode) == (directory if item.is_dir() else file), item
    assert all(stat.S_IMODE((root / p).stat().st_mode) == 0o644 for p in deploy.DESTINATIONS.values())


def test_public_install_rejects_directory_drift(package, tmp_path):
    staged, digest, _ = package
    root = tmp_path / "host"
    program = (root / deploy.DESTINATIONS[deploy.ARCHIVE]).parent
    monitoring = program / "n3w_ota_monitoring"
    monitoring.mkdir(parents=True)
    for path in (program, monitoring):
        for mode in (0o700, 0o711, 0o750, 0o775):
            path.chmod(mode)
            with pytest.raises(UpdaterError, match="directory_invalid"):
                deploy.install(staged, digest, root=root, systemctl=Systemd(root))
            assert stat.S_IMODE(path.stat().st_mode) == mode
        path.chmod(0o755)
    target = monitoring.rename(tmp_path / "other")
    monitoring.symlink_to(target)
    with pytest.raises(UpdaterError, match="directory_invalid"):
        deploy.install(staged, digest, root=root, systemctl=Systemd(root))
    assert not list(target.iterdir())


def _sample_role_diff(system_id: str = "fixture", *, added: bool = True) -> dict:
    mgr_orig = [
        {"acltype": "publishClientSend", "topic": f"gh/v1/{system_id}/state/#", "allow": True, "priority": 100},
    ]
    ha_orig = [
        {"acltype": "publishClientSend", "topic": "homeassistant/status", "allow": True, "priority": 100},
    ]
    mgr_added = [
        {
            "acltype": "publishClientSend",
            "topic": "homeassistant/update/n3w_t1_homeassistant/config",
            "allow": True,
            "priority": 100,
        },
    ] if added else []
    ha_added = [
        {
            "acltype": "publishClientSend",
            "topic": f"gh/v1/{system_id}/control/t1/homeassistant/ota",
            "allow": True,
            "priority": 100,
        },
    ] if added else []
    return {
        "schema": deploy.OTA_ROLE_DIFF_SCHEMA,
        "system_id": system_id,
        "secret_values_included": False,
        "roles": {
            "manager": {
                "rolename": f"gh-service-{system_id}-manager",
                "original_acls": mgr_orig,
                "existing_ota_acls": [],
                "added_acls": mgr_added,
                "expected_after_acls": mgr_orig + mgr_added,
            },
            "homeassistant": {
                "rolename": f"gh-service-{system_id}-homeassistant",
                "original_acls": ha_orig,
                "existing_ota_acls": [],
                "added_acls": ha_added,
                "expected_after_acls": ha_orig + ha_added,
            },
        },
    }


@pytest.mark.parametrize(
    "fault",
    [
        "preflight_before_sync",
        "sync_failure",
        "post_sync_ipc_failure",
        "post_sync_monitoring_failure",
        "rollback_failure",
        "external_drift",
        "reentry_syncing",
        "reentry_applied",
        "reentry_rolling_back",
        "reentry_drift",
        "corrupt_diff_file",
    ],
)
@pytest.mark.parametrize("factory", [False, True], indirect=True, ids=["legacy", "cross-store"])
def test_factory_role_sync_ordering_and_stepwise_fault_injection(factory, monkeypatch, fault):
    """Step-by-step KF-190 fault injection for preflight ordering, sync, IPC, monitoring, rollback, drift, and re-entry."""
    import n3w_t1_core_updater_bootstrap as boot

    folder, policy, root, image = factory
    active = root / deploy.COMPOSE.relative_to("/")
    active.parent.mkdir(parents=True)
    base_compose = (REPO / deploy.BASE_COMPOSE).read_bytes()
    active.write_bytes(base_compose)
    config_path = root / deploy.ACTIVE_HA_CONFIG.removeprefix("/")
    config_path.parent.mkdir(parents=True)
    config_path.write_bytes((REPO / deploy.BASE_HA_CONFIG).read_bytes())
    config_path.chmod(0o644)
    ref = "local/n3w-homeassistant:2026.10.0-01234567"
    env_path = root / deploy.COMPOSE_ENV.relative_to("/")
    env_path.write_text(
        f"GH_HOMEASSISTANT_IMAGE={ref}\nGH_MANAGER_IMAGE=local/greenhouse-manager:fixture\n"
        "GH_SYSTEM_ID=fixture\nGH_BROKER_IMAGE=local/n3w-mosquitto:fixture\n"
    )
    original_env = env_path.read_bytes()

    base_rendered = {
        "services": {
            "manager": {"environment": {"GH_SYSTEM_ID": "fixture"}, "volumes": [], "image": "local/greenhouse-manager:fixture"},
            "broker": {"image": "local/n3w-mosquitto:fixture"},
            "homeassistant": {
                "image": ref,
                "volumes": [{
                    "type": "bind", "source": deploy.ACTIVE_HA_CONFIG,
                    "target": deploy.HA_CONFIG_TARGET, "read_only": True,
                }],
            },
        }
    }
    candidate_rendered = copy.deepcopy(base_rendered)
    candidate_rendered["services"]["manager"]["environment"].update(deploy._candidate_settings("2026.10.0"))
    candidate_rendered["services"]["manager"]["volumes"] = [{
        "type": "bind", "source": str(IPC_SOCKET.parent), "target": str(IPC_SOCKET.parent),
        "read_only": True, "bind": {"create_host_path": False},
    }]
    ha_c = candidate_rendered["services"]["homeassistant"]
    ha_c["environment"] = {"GH_SYSTEM_ID": "fixture"}
    ha_c["volumes"][0]["source"] = f"/{deploy.DESTINATIONS[deploy.MONITORING_CONFIG]}"
    ha_c["volumes"].append({
        "type": "bind", "source": str(deploy.MONITORING_DESTINATION), "target": deploy.MONITORING_TARGET,
        "read_only": True, "bind": {"create_host_path": False},
    })

    def render(path, *, predecessor_version=None):
        if "GH_N3W_T1_OTA_ENABLED" in path.read_text():
            return copy.deepcopy(candidate_rendered)
        return copy.deepcopy(base_rendered)

    units = Systemd(root)
    sock = root / IPC_SOCKET.relative_to("/")
    sock.parent.mkdir(parents=True)
    sock.parent.chmod(0o755)
    sock.touch()
    real_lstat = Path.lstat
    monkeypatch.setattr(
        Path, "lstat",
        lambda p: SimpleNamespace(
            st_mode=stat.S_IFSOCK | 0o660, st_uid=os.geteuid(), st_gid=deploy.MANAGER_PEER_UID,
        ) if p == sock else real_lstat(p),
    )

    events = []
    probe_count = [0]

    def systemctl(*args, **kwargs):
        if args[0] == "enable":
            units.enabled.add(args[1])
        elif args[0] == "start":
            return ""
        elif args[0] == "show":
            if deploy.IPC_SERVICE_UNIT in args:
                return "Type=notify\nActiveState=active\nSubState=running\nResult=success\nMainPID=4242\n"
            return "listening"
        else:
            return units(*args, **kwargs)

    def probe(argv, **kwargs):
        probe_count[0] += 1
        events.append(f"probe:{probe_count[0]}")
        if fault == "post_sync_ipc_failure" and probe_count[0] == 2:
            raise UpdaterError("factory_ipc_not_ready")

    monkeypatch.setattr(boot.HostRuntime, "_run", staticmethod(probe))
    binding = {"images": {n: {"reference": spec["image"]} for n, spec in base_rendered["services"].items()}}
    proof = SimpleNamespace(
        verdict="FAIL" if fault in {"post_sync_monitoring_failure", "rollback_failure", "external_drift"} else "PASS",
        sha256="a" * 64,
    )
    runtime = SimpleNamespace(
        _runtime=lambda name: {"image_ref": ref, "image_id": image},
        image_document=lambda local_id: manager_doc(local_id) if local_id == image else None,
        image_binding_modes_v2=lambda: {"homeassistant": "dynamic"},
        capture_start_binding=lambda doc: copy.deepcopy(binding),
        candidate_manager_monitoring_self_test_available=lambda: fault != "preflight_before_sync",
        stop_services=lambda: events.append("stop"),
        start_services=lambda **opts: events.append("start"),
        _replace_product_file=lambda path, data, **opts: (events.append(f"replace:{path.name}"), path.write_bytes(data))[1],
        acceptance_observer=lambda: SimpleNamespace(run_monitoring_self_test=lambda: proof),
    )

    diff = _sample_role_diff("fixture", added=True)
    state = root / deploy.STATE_ROOT_V2.relative_to("/")
    diff_file = state / deploy.FACTORY_ROLE_DIFF_RECORD

    if fault in {"reentry_syncing", "reentry_applied", "reentry_rolling_back", "reentry_drift", "corrupt_diff_file"}:
        state.mkdir(parents=True, mode=0o700)
        os.chmod(state, 0o700)
        if fault == "corrupt_diff_file":
            diff_file.write_text("{corrupt")
            diff_file.chmod(0o600)
        else:
            phase = {
                "reentry_syncing": "syncing",
                "reentry_applied": "applied",
                "reentry_rolling_back": "rolling_back",
                "reentry_drift": "applied",
            }[fault]
            deploy._write_factory_role_diff(state, system_id="fixture", phase=phase, role_diff=diff)

    def plan_cb(img, sid):
        assert img == image
        events.append("plan")
        return copy.deepcopy(diff)

    def sync_cb(img, sid):
        assert img == image
        events.append("sync")
        assert diff_file.is_file() and stat.S_IMODE(diff_file.stat().st_mode) == 0o600
        if fault == "sync_failure":
            raise UpdaterError("factory_role_sync_failed")
        return copy.deepcopy(diff)

    rollback_calls = []

    def rollback_cb(img, sid, role_diff, *, allow_partial_applied=False):
        assert img == image
        events.append(f"rollback:{allow_partial_applied}")
        rollback_calls.append((sid, allow_partial_applied, role_diff))
        if fault == "rollback_failure":
            raise RuntimeError("broker_unreachable")
        if fault in {"external_drift", "reentry_drift"}:
            err = RuntimeError("ota_role_external_drift")
            err.code = "ota_role_external_drift"
            err.report = {"schema": "gh.n3w.t1-ota-role-drift/1", "roles": {"manager": {"unexpected_extra": ["x"]}}}
            raise err
        return {"restored": True, "system_id": sid, "removed_counts": {"manager": 1, "homeassistant": 1}}

    def run_install():
        return deploy.install_factory(
            folder, policy, root=root, machine="arm64", runtime=runtime,
            systemctl=systemctl, render=render,
            plan_roles=plan_cb, sync_roles=sync_cb, rollback_roles=rollback_cb,
        )

    if fault == "preflight_before_sync":
        with pytest.raises(UpdaterError, match="manager_monitoring_self_test_required"):
            run_install()
        assert "plan" not in events and "sync" not in events and not rollback_calls
        assert not diff_file.exists()
        return

    if fault == "corrupt_diff_file":
        with pytest.raises(UpdaterError, match="factory_role_diff_invalid"):
            run_install()
        assert "plan" not in events and "sync" not in events
        return

    if fault == "sync_failure":
        with pytest.raises(UpdaterError, match="factory_role_sync_failed"):
            run_install()
        assert len(rollback_calls) == 1 and rollback_calls[0][1] is True
        assert not diff_file.exists()
        return

    if fault in {"post_sync_ipc_failure", "post_sync_monitoring_failure"}:
        expected = "factory_ipc_not_ready" if fault == "post_sync_ipc_failure" else "monitoring_self_test_failed"
        with pytest.raises(UpdaterError, match=expected):
            run_install()
        # Operational entrypoints withdrawn & restored BEFORE role rollback!
        assert active.read_bytes() == base_compose
        assert env_path.read_bytes() == original_env
        assert len(rollback_calls) == 1 and rollback_calls[0][1] is False
        assert events.index("rollback:False") > events.index("start")
        assert events[-1] == "rollback:False"
        assert not diff_file.exists()
        return

    if fault == "rollback_failure":
        with pytest.raises(UpdaterError, match="factory_role_rollback_failed") as exc:
            run_install()
        assert "monitoring_self_test_failed" in str(exc.value.__cause__)
        assert diff_file.is_file()
        assert json.loads(diff_file.read_text())["phase"] == "rolling_back"
        return

    if fault in {"external_drift", "reentry_drift"}:
        with pytest.raises(UpdaterError, match="factory_role_external_drift") as exc:
            run_install()
        assert getattr(exc.value, "drift_report", None) is not None
        assert diff_file.is_file()
        if fault == "reentry_drift":
            assert "plan" not in events and "sync" not in events
        return

    # Re-entry recovery paths: reconcile interrupted diff BEFORE running new plan/sync, then activate cleanly!
    result = run_install()
    assert result["status"] == "CANDIDATE_RUNTIME_ACTIVATED"
    expected_partial = fault != "reentry_applied"
    assert len(rollback_calls) == 1 and rollback_calls[0][1] is expected_partial
    assert events.index(f"rollback:{expected_partial}") < events.index("plan")
    assert not diff_file.exists()


def test_factory_role_docker_helpers_and_error_codes(monkeypatch):
    diff = _sample_role_diff("fixture", added=True)
    seen = []

    def fake_run(cmd, **kwargs):
        seen.append((cmd, kwargs))
        script = cmd[cmd.index("-c") + 1]
        compile(script, "<factory-role-inline>", "exec")
        if "plan_factory_roles" in script:
            return SimpleNamespace(returncode=0, stdout=json.dumps(diff), stderr="")
        if "sync_factory_roles" in script:
            assert json.loads(kwargs["input"]) == diff
            return SimpleNamespace(returncode=0, stdout=json.dumps(diff), stderr="")
        if "rollback_factory_roles" in script:
            if cmd[-1] == "1":
                payload = {"error": "ota_role_external_drift", "report": {"roles": {"manager": {}}}}
                return SimpleNamespace(returncode=3, stdout="", stderr=json.dumps(payload))
            return SimpleNamespace(
                returncode=0,
                stdout=json.dumps({"restored": True, "system_id": "fixture", "removed_counts": {"manager": 1, "homeassistant": 1}}),
                stderr="",
            )
        raise AssertionError(cmd)

    monkeypatch.setattr(deploy.subprocess, "run", fake_run)
    assert deploy._plan_factory_roles("sha256:" + "a" * 64, "fixture") == diff
    assert deploy._sync_factory_roles("sha256:" + "a" * 64, "fixture", expected_diff=diff) == diff
    assert deploy._rollback_factory_roles("sha256:" + "a" * 64, "fixture", diff, allow_partial_applied=False)["restored"] is True
    with pytest.raises(UpdaterError, match="factory_role_external_drift") as exc:
        deploy._rollback_factory_roles("sha256:" + "a" * 64, "fixture", diff, allow_partial_applied=True)
    assert exc.value.drift_report == {"roles": {"manager": {}}}
    for code in (
        "factory_role_diff_invalid",
        "factory_role_external_drift",
        "factory_role_rollback_failed",
        "factory_role_rollback_unverified",
    ):
        assert deploy._factory_error_code(UpdaterError(code), "fallback") == code


@pytest.mark.parametrize(
    "scenario",
    [
        "applied_pass",
        "applied_monitoring_fail",
        "applied_external_drift",
        "applied_partial_missing",
        "syncing",
        "rolling_back",
        "syncing_drift",
        "rolling_back_drift",
        "clean_enabled_adds_then_monitoring_fails",
    ],
)
@pytest.mark.parametrize("factory", [False, True], indirect=True, ids=["legacy", "cross-store"])
def test_factory_enabled_reentry_pending_role_diff_closure(factory, monkeypatch, scenario):
    """Enabled-host re-entry must verify existing applied diffs read-only without overwriting them."""
    import n3w_t1_core_updater_bootstrap as boot

    folder, policy, root, image = factory
    active = root / deploy.COMPOSE.relative_to("/")
    active.parent.mkdir(parents=True)
    active.write_bytes((REPO / deploy.BASE_COMPOSE).read_bytes())
    config_path = root / deploy.ACTIVE_HA_CONFIG.removeprefix("/")
    config_path.parent.mkdir(parents=True)
    config_path.write_bytes((REPO / deploy.BASE_HA_CONFIG).read_bytes())
    config_path.chmod(0o644)
    ref = "local/n3w-homeassistant:2026.10.0-01234567"
    env_path = root / deploy.COMPOSE_ENV.relative_to("/")
    env_path.write_text(
        f"GH_HOMEASSISTANT_IMAGE={ref}\nGH_MANAGER_IMAGE=local/greenhouse-manager:fixture\n"
        "GH_SYSTEM_ID=fixture\nGH_BROKER_IMAGE=local/n3w-mosquitto:fixture\n"
    )

    base_rendered = {
        "services": {
            "manager": {"environment": {"GH_SYSTEM_ID": "fixture"}, "volumes": [], "image": "local/greenhouse-manager:fixture"},
            "broker": {"image": "local/n3w-mosquitto:fixture"},
            "homeassistant": {
                "image": ref,
                "volumes": [{
                    "type": "bind", "source": deploy.ACTIVE_HA_CONFIG,
                    "target": deploy.HA_CONFIG_TARGET, "read_only": True,
                }],
            },
        }
    }
    candidate_rendered = copy.deepcopy(base_rendered)
    candidate_rendered["services"]["manager"]["environment"].update(deploy._candidate_settings("2026.10.0"))
    candidate_rendered["services"]["manager"]["volumes"] = [{
        "type": "bind", "source": str(IPC_SOCKET.parent), "target": str(IPC_SOCKET.parent),
        "read_only": True, "bind": {"create_host_path": False},
    }]
    ha_c = candidate_rendered["services"]["homeassistant"]
    ha_c["environment"] = {"GH_SYSTEM_ID": "fixture"}
    ha_c["volumes"][0]["source"] = f"/{deploy.DESTINATIONS[deploy.MONITORING_CONFIG]}"
    ha_c["volumes"].append({
        "type": "bind", "source": str(deploy.MONITORING_DESTINATION), "target": deploy.MONITORING_TARGET,
        "read_only": True, "bind": {"create_host_path": False},
    })

    def render(path, *, predecessor_version=None):
        if "GH_N3W_T1_OTA_ENABLED" in path.read_text():
            return copy.deepcopy(candidate_rendered)
        return copy.deepcopy(base_rendered)

    units = Systemd(root)
    sock = root / IPC_SOCKET.relative_to("/")
    sock.parent.mkdir(parents=True)
    sock.parent.chmod(0o755)
    sock.touch()
    real_lstat = Path.lstat
    monkeypatch.setattr(
        Path, "lstat",
        lambda p: SimpleNamespace(
            st_mode=stat.S_IFSOCK | 0o660, st_uid=os.geteuid(), st_gid=deploy.MANAGER_PEER_UID,
        ) if p == sock else real_lstat(p),
    )

    def systemctl(*args, **kwargs):
        if args[0] == "enable":
            units.enabled.add(args[1])
        elif args[0] == "start":
            return ""
        elif args[0] == "show":
            if deploy.IPC_SERVICE_UNIT in args:
                return "Type=notify\nActiveState=active\nSubState=running\nResult=success\nMainPID=4242\n"
            return "listening"
        else:
            return units(*args, **kwargs)

    monkeypatch.setattr(boot.HostRuntime, "_run", staticmethod(lambda *a, **kw: None))
    binding = {"images": {n: {"reference": spec["image"]} for n, spec in base_rendered["services"].items()}}
    proof = SimpleNamespace(verdict="PASS", sha256="a" * 64)
    events = []
    in_reentry = [False]

    def run_monitoring():
        events.append("monitoring")
        if in_reentry[0] and scenario == "applied_pass":
            assert diff_file.read_bytes() == original_diff_bytes
        return proof

    runtime = SimpleNamespace(
        _runtime=lambda name: {"image_ref": ref, "image_id": image},
        image_document=lambda local_id: manager_doc(local_id) if local_id == image else None,
        image_binding_modes_v2=lambda: {"homeassistant": "dynamic"},
        capture_start_binding=lambda doc: copy.deepcopy(binding),
        candidate_manager_monitoring_self_test_available=lambda: True,
        stop_services=lambda: None,
        start_services=lambda **opts: None,
        _replace_product_file=lambda path, data, **opts: path.write_bytes(data),
        acceptance_observer=lambda: SimpleNamespace(run_monitoring_self_test=run_monitoring),
    )

    # First activate cleanly so host is registered and enabled=True.
    initial_diff = _sample_role_diff("fixture", added=True)
    assert deploy.install_factory(
        folder, policy, root=root, machine="arm64", runtime=runtime,
        systemctl=systemctl, render=render,
        plan_roles=lambda img, sid: copy.deepcopy(initial_diff),
        sync_roles=lambda img, sid: copy.deepcopy(initial_diff),
        rollback_roles=lambda *a, **kw: pytest.fail("unexpected rollback during initial activation"),
    )["status"] == "CANDIDATE_RUNTIME_ACTIVATED"

    state = root / deploy.STATE_ROOT_V2.relative_to("/")
    diff_file = state / deploy.FACTORY_ROLE_DIFF_RECORD
    assert not diff_file.exists()

    # Build expected live post-sync plan (original_acls == expected_after_acls, added_acls == []).
    live_matching_plan = copy.deepcopy(initial_diff)
    for svc in deploy.FACTORY_ROLE_SERVICES:
        entry = live_matching_plan["roles"][svc]
        entry["original_acls"] = copy.deepcopy(entry["expected_after_acls"])
        entry["existing_ota_acls"] = copy.deepcopy(entry["added_acls"])
        entry["added_acls"] = []

    live_drifted_plan = copy.deepcopy(live_matching_plan)
    extra_acl = {
        "acltype": "publishClientSend",
        "topic": "gh/v1/fixture/custom/external",
        "allow": True,
        "priority": 100,
    }
    live_drifted_plan["roles"]["manager"]["original_acls"].append(extra_acl)
    live_drifted_plan["roles"]["manager"]["expected_after_acls"].append(extra_acl)

    interrupted = scenario.removesuffix("_drift") in {"syncing", "rolling_back"}
    original_diff_bytes = b""
    if scenario != "clean_enabled_adds_then_monitoring_fails":
        phase = scenario.removesuffix("_drift") if interrupted else "applied"
        deploy._write_factory_role_diff(state, system_id="fixture", phase=phase, role_diff=initial_diff)
        original_diff_bytes = diff_file.read_bytes()

    events.clear()
    in_reentry[0] = True
    rollback_calls = []
    proof.verdict = (
        "FAIL"
        if scenario in {"applied_monitoring_fail", "clean_enabled_adds_then_monitoring_fails"}
        else "PASS"
    )

    def reentry_plan(img, sid):
        assert img == image
        events.append("plan")
        if interrupted:
            assert not diff_file.exists()
            return copy.deepcopy(initial_diff)
        if scenario == "applied_external_drift":
            return copy.deepcopy(live_drifted_plan)
        if scenario in {"applied_partial_missing", "clean_enabled_adds_then_monitoring_fails"}:
            return copy.deepcopy(initial_diff)
        return copy.deepcopy(live_matching_plan)

    def reentry_sync(img, sid):
        assert img == image
        events.append("sync")
        return copy.deepcopy(initial_diff)

    def reentry_rollback(img, sid, role_diff, *, allow_partial_applied=False):
        assert img == image
        events.append(f"rollback:{allow_partial_applied}")
        rollback_calls.append((sid, allow_partial_applied, role_diff))
        if interrupted and scenario.endswith("_drift"):
            raise UpdaterError("factory_role_external_drift")
        return {"restored": True, "system_id": sid, "removed_counts": {"manager": 1, "homeassistant": 1}}

    def run_reentry():
        return deploy.install_factory(
            folder, policy, root=root, machine="arm64", runtime=runtime,
            systemctl=systemctl, render=render,
            plan_roles=reentry_plan, sync_roles=reentry_sync, rollback_roles=reentry_rollback,
        )

    if scenario == "applied_pass":
        result = run_reentry()
        assert result["status"] == "REGISTERED_RUNTIME_VERIFIED"
        assert events == ["plan", "monitoring"]
        assert not rollback_calls
        assert not diff_file.exists()
        return

    if scenario == "applied_monitoring_fail":
        with pytest.raises(UpdaterError, match="factory_monitoring_failed"):
            run_reentry()
        assert events == ["plan", "monitoring"]
        assert not rollback_calls
        assert diff_file.read_bytes() == original_diff_bytes
        return

    if scenario in {"applied_external_drift", "applied_partial_missing"}:
        with pytest.raises(UpdaterError, match="factory_role_external_drift") as exc:
            run_reentry()
        report = getattr(exc.value, "drift_report", None)
        assert isinstance(report, dict) and "manager" in report["roles"]
        if scenario == "applied_external_drift":
            assert report["roles"]["manager"]["unexpected_extra"] == [extra_acl]
        else:
            assert report["roles"]["manager"]["missing_added"] == initial_diff["roles"]["manager"]["added_acls"]
            assert report["roles"]["manager"]["still_missing_ota"] == initial_diff["roles"]["manager"]["added_acls"]
        assert events == ["plan"]
        assert not rollback_calls
        assert diff_file.read_bytes() == original_diff_bytes
        return

    if interrupted:
        if scenario.endswith("_drift"):
            with pytest.raises(UpdaterError, match="factory_role_external_drift"):
                run_reentry()
            assert events == ["rollback:True"]
            pending = json.loads(diff_file.read_bytes())
            assert pending["phase"] == "rolling_back"
            assert pending["role_diff"] == initial_diff
        else:
            assert run_reentry()["status"] == "REGISTERED_RUNTIME_VERIFIED"
            assert events == ["rollback:True", "plan", "sync", "monitoring"]
            assert not diff_file.exists()
        assert rollback_calls == [("fixture", True, initial_diff)]
        return

    assert scenario == "clean_enabled_adds_then_monitoring_fails"
    with pytest.raises(UpdaterError, match="factory_monitoring_failed"):
        run_reentry()
    assert events == ["plan", "sync", "monitoring", "rollback:False"]
    assert rollback_calls == [("fixture", False, initial_diff)]
    assert not diff_file.exists()


@pytest.mark.parametrize("enabled", [False, True])
@pytest.mark.parametrize("fault", ["layers", "config", "platform", "missing", "wrong_id", "legacy"])
@pytest.mark.parametrize("factory", [True], indirect=True)
def test_cross_store_rejects_before_role_work(factory, enabled, fault):
    import n3w_t1_core_updater_bootstrap as boot

    folder, policy, root, local = factory
    doc = manager_doc(local)
    if fault == "layers":
        doc["RootFS"]["Layers"] = ["sha256:" + "d" * 64]
    elif fault == "config":
        doc["Config"]["Cmd"] = ["other"]
    elif fault == "platform":
        doc["Architecture"] = "amd64"
    elif fault == "missing":
        doc = None
    elif fault == "wrong_id":
        doc["Id"] = "sha256:" + "d" * 64
    else:
        rebind_identity(folder, policy, None)
    if enabled:
        (root / "var/lib/n3w-t1-maintenance").mkdir(mode=0o700, parents=True)
        activation = root / boot.STATE_ROOT.relative_to("/") / boot.ACTIVATION_RECORD
        activation.parent.mkdir(parents=True)
        activation.touch()
    env = {"GH_SYSTEM_ID": "fixture", "GH_N3W_T1_OTA_ENABLED": str(enabled).lower()}
    runtime = SimpleNamespace(_runtime=lambda _: {"image_id": local}, image_document=lambda _: doc)
    with pytest.raises(UpdaterError, match="^factory_manager_binding_invalid$"):
        deploy.install_factory(
            folder, policy, root=root, machine="arm64", runtime=runtime,
            render=lambda _: {"services": {"manager": {"environment": env}}},
            sync_roles=lambda *_: pytest.fail("unexpected role change"),
        )


def rebind_identity(folder, policy, value):
    binding = json.loads((folder / deploy.MANIFEST).read_bytes())
    if value is None:
        del binding["manager_image_identity"]
    else:
        binding["manager_image_identity"] = value
    data = json.dumps(binding).encode()
    (folder / deploy.MANIFEST).write_bytes(data)
    policy.write_text(json.dumps({**json.loads(policy.read_bytes()), "manifest_sha256": sha256_bytes(data)}))


@pytest.mark.parametrize("fault", ["valid", "platform", "config_contract_sha256", "rootfs_layers_sha256",
                                   "extra", "legacy", "partial", "malformed"])
@pytest.mark.parametrize("factory", [True], indirect=True)
def test_factory_portable_outer_binding(factory, fault, tmp_path):
    import n3w_t1_production_v2_executor as executor

    folder, policy, _, local = factory
    binding = json.loads((folder / deploy.MANIFEST).read_bytes())
    head = binding["source_head"]
    identity = binding["manager_image_identity"]
    assert identity == deploy.factory_identity(manager_doc(local))
    manager = {"image_id": binding["manager_image_id"], **identity}
    if fault in {"extra", "malformed"}:
        identity["other" if fault == "extra" else "rootfs_layers_sha256"] = "invalid"
        rebind_identity(folder, policy, identity)
        with pytest.raises(UpdaterError, match="factory_binding_invalid"):
            deploy._factory_inputs(folder, policy, tmp_path, "arm64")
    elif fault == "legacy":
        rebind_identity(folder, policy, None)
    elif fault == "partial":
        del manager["rootfs_layers_sha256"]
    elif fault != "valid":
        manager[fault] = "linux/amd64" if fault == "platform" else "d" * 64
    outer = tmp_path / "payload-manifest.json"
    outer.write_text(json.dumps({"source_head": head, "images": {"manager": manager}}))
    runtime = tmp_path / "runtime-payload.tar.gz"
    with tarfile.open(runtime, "w:gz") as archive:
        archive.add(outer, outer.name)
        archive.add(folder, "runtime-source/opt/HomeAssistant/ota-factory")
        archive.add(policy, "runtime-source/opt/HomeAssistant/ota-factory-policy.json")
    sidecar = tmp_path / "runtime-payload.sha256"
    sidecar.write_text(sha256_bytes(runtime.read_bytes()))
    payload = tmp_path / "f3"
    with tarfile.open(payload, "w") as archive:
        archive.add(runtime, runtime.name)
        archive.add(sidecar, sidecar.name)
    if fault == "valid":
        executor._check_factory_payload(payload, head)
    else:
        with pytest.raises(executor.ProductionExecutorError, match="^factory_authority_invalid$"):
            executor._check_factory_payload(payload, head)


def test_f3_portable_factory_cli(spare_args, tmp_path):
    head = subprocess.check_output(("git", "rev-parse", "HEAD"), cwd=REPO, text=True).strip()
    destination = tmp_path / "portable"
    subprocess.run((sys.executable, deploy.__file__, "--source-head", head, "--destination", destination,
                    "--factory-manager-image-id", spare_args.manager_image_id, "--factory-manager-portable"),
                   check=True, env={**os.environ, "N3W_T1_FACTORY_PUBLIC_POLICY": ""})
    binding = json.loads((destination / deploy.MANIFEST).read_bytes())
    assert binding["manager_image_id"] == spare_args.manager_image_id
    assert binding["manager_image_identity"] == deploy.factory_identity(manager_doc(LOCAL_MANAGER))


def test_spare_factory_offline_oci_matches_containerd(tmp_path):
    import n3w_t1_portable_image_identity as portable
    from test_n3w_t1_portable_image_identity import _oci_archive, _runtime

    archive = tmp_path / "greenhouse-manager-arm64.tar"
    config = _oci_archive(archive)
    parsed = portable.parse_image_archive(archive)
    output = tmp_path / "kit"
    tool = (sys.executable, REPO / "tools/n3w_t1_spare_release.py", "factory", "--predecessor-version", "1.0.0",
            "--manager-image-archive", archive, "--output", output, "--manager-image-id")
    with pytest.raises(portable.PortableImageIdentityError, match="factory_manager_image_invalid"):
        portable.factory_identity_from_oci(archive, LOCAL_MANAGER)
    subprocess.run((*tool, parsed.config_digest), check=True, capture_output=True)
    binding = json.loads((output / "ota-factory/manifest.json").read_bytes())
    for local in (parsed.manifest_digest, parsed.index_digest):
        assert local and local != parsed.config_digest
        runtime = SimpleNamespace(image_document=lambda image: _runtime(config, runtime_id=image))
        assert deploy._factory_role_image(runtime, binding, local) == local
