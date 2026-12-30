#!/usr/bin/env python3
from __future__ import annotations

import argparse
import json
import os
import re
import stat
import subprocess
import sys
import tempfile
import zipfile
from collections.abc import Callable
from pathlib import Path

from n3w_t1_core_updater_artifact_contract import (
    ACTIVE_HA_CONFIG,
    ARCHIVE,
    BASE_COMPOSE,
    BASE_HA_CONFIG,
    BOOTSTRAP_ENABLED_UNITS,
    BOOTSTRAP_INSTALL_SCHEMA,
    BOOTSTRAP_UNITS,
    BROKER_ACTIVATION_GUARD,
    BROKER_ACTIVATION_UNIT,
    BROKER_CERT_LIFECYCLE_GUARD,
    BROKER_CERT_LIFECYCLE_UNIT,
    BROKER_GUARD_FILENAME,
    CANDIDATE_COMPOSE,
    CANDIDATE_DOWNLOAD_LOCK,
    CANDIDATE_DOWNLOAD_PART,
    DESTINATIONS,
    ENABLEMENT_DIRS,
    GUARD,
    GUARDS,
    HA_CONFIG_TARGET,
    IPC_SERVICE_UNIT,
    IPC_SOCKET_UNIT,
    L14_ERRORS_V1,
    MANIFEST,
    MONITORING_CONFIG,
    MONITORING_CONFIGURATION,
    MONITORING_DESTINATION,
    MONITORING_MANIFEST,
    MONITORING_MODULE,
    MONITORING_SOURCE,
    MONITORING_TARGET,
    PERSISTENT_UNITS,
    RECOVERY_RETRY_UNIT,
    RECOVERY_STARTUP_UNIT,
    RECOVERY_TIMER,
    SCHEMA,
    _ensure_program_dir,
    _publish,
    _sync_directory,
    _validate_parents,
    _validate_path,
)
from n3w_t1_core_updater_candidate_runtime import (
    DOCKER_BIN,
    _activation_monitoring_digest,
    _candidate_compose,
    _candidate_settings,
    _installed_targets,
    _matching_read_only_bind,
    _render_candidate_compose,
    _require_idle,
    _systemctl,
    _verified_package,
    _verify_candidate_delta,
    _write_candidate_record,
    activate_candidate_runtime,
    materialize_candidate,
    materialize_signed_candidate,
)
from n3w_t1_core_updater_common import COMPOSE, COMPOSE_ENV, SERVICES_UNIT, UpdaterError, sha256_bytes
from n3w_t1_core_updater_ha_ipc import IPC_SOCKET, MANAGER_PEER_UID, ha_image_version
from n3w_t1_core_updater_ha_recovery_startup import LocalHaPredecessorRuntime
from n3w_t1_core_updater_host import HOMEASSISTANT_SERVICES_READINESS_TIMEOUT_SECONDS
from n3w_t1_core_updater_v2_common import SHA256, UpdaterV2Error, canonical
from n3w_t1_core_updater_v2_state import STATE_ROOT_V2, V2StateStore

FIXED_MODULES = (
    "n3w_t1_core_updater_bootstrap",
    "n3w_t1_core_updater_startup_contract",
    "n3w_t1_core_updater_systemd",
    "n3w_t1_core_updater_controller",
)
SLOT_MODULES = (
    *FIXED_MODULES,
    "n3w_t1_core_updater_artifact_contract",
    "n3w_t1_core_updater_slot_entry",
    "n3w_t1_core_updater_candidate_runtime",
    "n3w_t1_core_stack_release",
    "n3w_t1_core_updater_a1_policy",
    "n3w_t1_core_updater_broker",
    "n3w_t1_core_updater_broker_acceptance",
    "n3w_t1_core_updater_broker_backup",
    "n3w_t1_core_updater_broker_state",
    "n3w_t1_core_updater_common",
    "n3w_t1_core_updater_components",
    "n3w_t1_core_updater_ha_acceptance",
    "n3w_t1_core_updater_ha_backup",
    "n3w_t1_core_updater_ha_data_evidence",
    "n3w_t1_core_updater_ha_eject",
    "n3w_t1_core_updater_ha_ipc",
    "n3w_t1_core_updater_ha_monitoring_evidence",
    "n3w_t1_core_updater_ha_mounted_media",
    "n3w_t1_core_updater_ha_recovery",
    "n3w_t1_core_updater_ha_recovery_startup",
    "n3w_t1_core_updater_ha_usb",
    "n3w_t1_core_updater_ha_usb_media",
    "n3w_t1_core_updater_ha_usb_state",
    "n3w_t1_core_updater_host",
    "n3w_t1_core_updater_manager_data",
    "n3w_t1_core_updater_product_status",
    "n3w_t1_core_updater_product_entry",
    "n3w_t1_core_updater_product_intent",
    "n3w_t1_core_updater_release_contract",
    "n3w_t1_core_updater_self_update",
    "n3w_t1_core_updater_signed_release",
    "n3w_t1_core_updater_v2",
    "n3w_t1_core_updater_v2_common",
    "n3w_t1_core_updater_v2_state",
    "n3w_t1_maintenance_transaction",
    "n3w_t1_portable_image_identity",
)


INSTALLER = "installer.pyz"
INSTALLER_MODULES = (*SLOT_MODULES, "n3w_t1_core_updater_ha_recovery_deploy")


def _write_pyz(path: Path, source: Callable, modules: tuple[str, ...], entry: bytes) -> None:
    with zipfile.ZipFile(path, "w") as archive:
        archive.writestr(zipfile.ZipInfo("__main__.py"), entry)
        for name in sorted(modules):
            archive.writestr(zipfile.ZipInfo(f"{name}.py"), source(f"tools/{name}.py"))


def build_installer(repo: Path, source_head: str, destination: Path) -> str:
    if re.fullmatch(r"[0-9a-f]{40}", source_head) is None:
        raise UpdaterError("ha_recovery_install_source_invalid")

    def source(path: str) -> bytes:
        return subprocess.check_output(("git", "show", f"{source_head}:{path}"), cwd=repo)

    _write_pyz(destination, source, INSTALLER_MODULES,
               b"from n3w_t1_core_updater_ha_recovery_deploy import installer_main\nraise SystemExit(installer_main())\n")
    return sha256_bytes(destination.read_bytes())


def build(repo: Path, source_head: str, destination: Path) -> str:
    if re.fullmatch(r"[0-9a-f]{40}", source_head) is None:
        raise UpdaterError("ha_recovery_install_source_invalid")

    def source(path: str) -> bytes:
        return subprocess.check_output(("git", "show", f"{source_head}:{path}"), cwd=repo)

    unit_source = "infra/n3w-t1/systemd"
    payload = {unit: source(f"{unit_source}/{unit}") for unit in (*PERSISTENT_UNITS, RECOVERY_RETRY_UNIT, IPC_SERVICE_UNIT)}
    payload[GUARD] = source(f"{unit_source}/{SERVICES_UNIT}.d/{GUARD}")
    payload[BROKER_ACTIVATION_GUARD] = source(
        f"{unit_source}/{BROKER_ACTIVATION_UNIT}.d/{BROKER_GUARD_FILENAME}"
    )
    payload[BROKER_CERT_LIFECYCLE_GUARD] = source(
        f"{unit_source}/{BROKER_CERT_LIFECYCLE_UNIT}.d/{BROKER_GUARD_FILENAME}"
    )
    payload[CANDIDATE_COMPOSE] = _candidate_compose(source(BASE_COMPOSE))
    base_config = source(BASE_HA_CONFIG)
    if not base_config.endswith(b"\n") or b"n3w_ota_monitoring" in base_config:
        raise UpdaterError("ha_recovery_candidate_ha_config_template_drift")
    payload[MONITORING_CONFIG] = base_config + MONITORING_CONFIGURATION
    payload[MONITORING_MODULE] = source(f"{MONITORING_SOURCE}/__init__.py")
    payload[MONITORING_MANIFEST] = source(f"{MONITORING_SOURCE}/manifest.json")
    destination.mkdir(mode=0o700)
    _write_pyz(destination / ARCHIVE, source, SLOT_MODULES,
               b"from n3w_t1_core_updater_slot_entry import main\nraise SystemExit(main())\n")
    for name, content in payload.items():
        (destination / name).write_bytes(content)
    files = {name: sha256_bytes((destination / name).read_bytes()) for name in DESTINATIONS}
    manifest = json.dumps(
        {"schema": SCHEMA, "source_head": source_head, "files": files}, sort_keys=True, indent=2,
    ).encode() + b"\n"
    (destination / MANIFEST).write_bytes(manifest)
    return sha256_bytes(manifest)


def build_updater_bootstrap(repo: Path, source_head: str, destination: Path) -> str:
    """Build the independent host enrollment artifact outside the signed Updater ZIP."""
    if re.fullmatch(r"[0-9a-f]{40}", source_head) is None:
        raise UpdaterError("updater_bootstrap_source_invalid")

    def source(path: str) -> bytes:
        return subprocess.check_output(("git", "show", f"{source_head}:{path}"), cwd=repo)

    units = {name: source(f"infra/n3w-t1/systemd/{name}") for name in BOOTSTRAP_UNITS}
    destination.mkdir(mode=0o700)
    _write_pyz(destination / ARCHIVE, source, FIXED_MODULES,
               b"from n3w_t1_core_updater_bootstrap import main\nraise SystemExit(main())\n")
    for name, content in units.items():
        (destination / name).write_bytes(content)
    files = {name: sha256_bytes((destination / name).read_bytes()) for name in (ARCHIVE, *units)}
    manifest = canonical({"schema": BOOTSTRAP_INSTALL_SCHEMA, "source_head": source_head, "files": files}) + b"\n"
    (destination / MANIFEST).write_bytes(manifest)
    return sha256_bytes(manifest)


def install(package: Path, expected: str, *, root: Path = Path("/"), systemctl=_systemctl) -> dict:
    source_head, payload = _verified_package(package, expected)
    store = V2StateStore(root / STATE_ROOT_V2.relative_to("/"))
    with store.lock():
        _require_idle(store)
        targets = _installed_targets(root, payload)
        existing = {name: _validate_path(root, target, payload[name]) for name, target in targets.items()}
        created: list[Path] = []
        to_enable: list[str] = []
        enable_attempted = False
        try:
            for name, target in targets.items():
                if name not in GUARDS and not existing[name]:
                    _publish(target, payload[name], created, install_root=root)
            for unit in PERSISTENT_UNITS:
                state = systemctl("is-enabled", unit, check=False)
                if state not in {"enabled", "disabled"}:
                    raise UpdaterError("ha_recovery_install_unit_state_invalid")
                if state == "disabled":
                    to_enable.append(unit)
            if to_enable:
                enable_attempted = True
                systemctl("--no-reload", "enable", *to_enable)
            if any(systemctl("is-enabled", unit) != "enabled" for unit in PERSISTENT_UNITS):
                raise UpdaterError("ha_recovery_install_enablement_unverified")
            for directory in ENABLEMENT_DIRS:
                _sync_directory(targets[RECOVERY_TIMER].parent / directory)
            _sync_directory(targets[RECOVERY_TIMER].parent)
            for guard_name in GUARDS:
                if not existing[guard_name]:
                    _publish(targets[guard_name], payload[guard_name], created, install_root=root)
            systemctl("daemon-reload")
            if not all(_validate_path(root, target, payload[name]) for name, target in targets.items()):
                raise UpdaterError("ha_recovery_install_readback_failed")
        except Exception:
            for guard_name in reversed(GUARDS):
                if targets[guard_name] in created:
                    targets[guard_name].unlink()
                    _sync_directory(targets[guard_name].parent)
                    created.remove(targets[guard_name])
            if enable_attempted:
                systemctl("--no-reload", "disable", *to_enable)
            for path in reversed(created):
                path.unlink()
                _sync_directory(path.parent)
            systemctl("daemon-reload")
            raise
    return {"schema": SCHEMA, "source_head": source_head, "installed": True, "units_started": False}


FACTORY_SCHEMA = "gh.n3w-t1-factory-ota/1"
FACTORY_ARCHIVES = {"recovery": "recovery.pyz", "launcher": "launcher.pyz"}


def build_factory(repo: Path, source_head: str, destination: Path, manager_image_id: str) -> str:
    if not re.fullmatch(r"sha256:[a-f0-9]{64}", manager_image_id):
        raise UpdaterError("factory_manager_image_invalid")
    destination.mkdir(mode=0o755)
    binding = {"schema": FACTORY_SCHEMA, "source_head": source_head, "platform": "linux/arm64",
               "manager_image_id": manager_image_id}
    for role, builder in (("recovery", build), ("launcher", build_updater_bootstrap)):
        folder = destination / role
        binding[role] = builder(repo, source_head, folder)
        (folder / ARCHIVE).rename(folder / FACTORY_ARCHIVES[role])
    binding["installer"] = build_installer(repo, source_head, destination / INSTALLER)
    raw = canonical(binding) + b"\n"
    (destination / MANIFEST).write_bytes(raw)
    return sha256_bytes(raw)


def _factory_inputs(package: Path, authority: Path, work: Path, machine: str):
    from n3w_t1_core_updater_artifact_contract import read_local_release_input
    from n3w_t1_core_updater_self_update import _updater_trust_key
    from n3w_t1_core_updater_startup_contract import Slot, _unique_fields

    def read(path, limit=16384, private=False):
        return read_local_release_input(path, limit=limit, private=private)

    policy = json.loads(read(authority, private=True), object_pairs_hook=_unique_fields)
    raw = read(package / MANIFEST)
    binding = json.loads(raw, object_pairs_hook=_unique_fields)
    if (machine not in ("aarch64", "arm64") or binding["platform"] != "linux/arm64"
            or binding["schema"] != FACTORY_SCHEMA or policy["schema"] != FACTORY_SCHEMA
            or policy["manifest_sha256"] != sha256_bytes(raw)
            or binding["source_head"] != policy["source_head"]
            or not re.fullmatch(r"sha256:[0-9a-f]{64}", binding["manager_image_id"])
            or {p.name for p in package.iterdir()} != {MANIFEST, INSTALLER, *FACTORY_ARCHIVES}
            or binding["installer"] != sha256_bytes(read(package / INSTALLER, 16 << 20))):
        raise UpdaterError("factory_binding_invalid")
    for role, filename in FACTORY_ARCHIVES.items():
        folder = package / role
        names = set(DESTINATIONS) if role == "recovery" else {ARCHIVE, *BOOTSTRAP_UNITS}
        if {p.name for p in folder.iterdir()} != (names - {ARCHIVE}) | {filename, MANIFEST}:
            raise UpdaterError("factory_inventory_invalid")
        stage = work / role
        stage.mkdir(mode=0o700)
        for name in (*names, MANIFEST):
            (stage / name).write_bytes(read(folder / (filename if name == ARCHIVE else name), 16 << 20))
    head, payload = _verified_package(work / "recovery", binding["recovery"])
    launcher = work / "launcher"
    raw = (launcher / MANIFEST).read_bytes()
    manifest = json.loads(raw, object_pairs_hook=_unique_fields)
    files = {name: (launcher / name).read_bytes() for name in (ARCHIVE, *BOOTSTRAP_UNITS)}
    if (head != binding["source_head"] or sha256_bytes(raw) != binding["launcher"]
            or manifest != {"schema": BOOTSTRAP_INSTALL_SCHEMA, "source_head": head,
                            "files": {k: sha256_bytes(v) for k, v in files.items()}}
            or payload[ARCHIVE] == files[ARCHIVE]):
        raise UpdaterError("factory_launcher_invalid")
    slot = Slot.read({"version": policy["updater_version"], "pyz_sha256": sha256_bytes(payload[ARCHIVE])})
    trust = {"updater-trust.json": policy["updater_trust"], "signed-releases/trust.json": policy["business_trust"]}
    (work / "signed-releases").mkdir(mode=0o700)
    for name, document in trust.items():
        (work / name).write_bytes(canonical(document))
        (work / name).chmod(0o600)
    _updater_trust_key(work)
    return binding, payload, files, manifest, slot, trust


def _enroll_factory(root, payload, files, manifest, slot, trust):

    import n3w_t1_core_updater_bootstrap as boot
    import n3w_t1_core_updater_self_update as trial_self_update
    import n3w_t1_core_updater_startup_contract as trial_startup_contract
    from n3w_t1_core_updater_self_update import (
        _stage_trial_pyz,
        _updater_trust_key,
        _verify_bootstrap_enrollment,
    )

    state = root / STATE_ROOT_V2.relative_to("/")
    releases = root / trial_startup_contract.RELEASES_ROOT.relative_to("/")
    store = V2StateStore(state)
    targets = {root / DESTINATIONS[ARCHIVE]: files[ARCHIVE],
               **{root / "etc/systemd/system" / name: files[name] for name in BOOTSTRAP_UNITS}}
    _validate_path(root, state / ".factory-path-check", b"")
    with store.lock():
        if os.path.lexists(state / trial_startup_contract.ACTIVATION_RECORD):
            store.require_idle_for_updater()
            accepted, path = boot.read_accepted_slot(state, releases)
            _validate_parents(root, path)
            _validate_parents(root, root / DESTINATIONS[MONITORING_MODULE])
            if not os.path.lexists(state / "updater-bootstrap.json"):
                if accepted != slot or not all(_validate_path(root, p, v) for p, v in targets.items()):
                    raise UpdaterError("factory_enrollment_incomplete")
                fd = boot._private_directory(state)
                try:
                    if boot.record_has_active_trial(trial_startup_contract._read_activation(fd)):
                        raise UpdaterError("factory_enrollment_incomplete")
                    trial_startup_contract._write_record(state, fd, "updater-bootstrap.json", manifest)
                finally:
                    os.close(fd)
            _verify_bootstrap_enrollment(state, root)
            _updater_trust_key(state)
            if not (state / "signed-releases/trust.json").is_file():
                raise UpdaterError("factory_business_trust_missing")
            return path
        store.require_idle_for_updater()
        installed = {"schema": trial_startup_contract.INSTALLED_SCHEMA, "updater_version": slot.version,
                     "updater_pyz_sha256": slot.pyz_sha256, "highest_accepted_version": slot.version}
        records = {**trust, trial_startup_contract.INSTALLED_RECORD: installed}
        for name, document in records.items():
            path = state / name
            if path.parent.is_symlink():
                raise UpdaterError("factory_state_path_invalid")
            if os.path.lexists(path):
                with os.fdopen(os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK), "rb") as stream:
                    entry = os.fstat(stream.fileno())
                    if (not stat.S_ISREG(entry.st_mode) or entry.st_nlink != 1 or entry.st_uid != os.geteuid()
                            or stat.S_IMODE(entry.st_mode) != 0o600 or entry.st_size > 16384
                            or json.load(stream, object_pairs_hook=trial_startup_contract._unique_fields) != document):
                        raise UpdaterError("factory_state_conflict")
        for name, destination in DESTINATIONS.items():
            if name != ARCHIVE:
                _validate_path(root, root / destination, payload[name])
        existing = {path: _validate_path(root, path, data) for path, data in targets.items()}
        _validate_path(root, releases / slot.version / ARCHIVE, payload[ARCHIVE])
        _ensure_program_dir(root, releases)
        _stage_trial_pyz(releases, slot.version, payload[ARCHIVE])
        for path, data in targets.items():
            if not existing[path]:
                _publish(path, data, [], install_root=root)
        for name, document in records.items():
            path = state / name
            path.parent.mkdir(mode=0o700, exist_ok=True)
            fd = boot._private_directory(path.parent)
            try:
                if not os.path.lexists(path):
                    trial_startup_contract._write_record(path.parent, fd, path.name, document)
            finally:
                os.close(fd)
        _updater_trust_key(state)
        maint_dir = root / "var/lib/n3w-t1-maintenance"
        if not os.path.lexists(maint_dir):
            maint_dir.mkdir(mode=0o700, parents=True)
        fd = boot._private_directory(state)
        try:
            trial_startup_contract._write_record(state, fd, trial_startup_contract.ACTIVATION_RECORD, trial_self_update.new_idle_activation_record(slot))
            trial_startup_contract._write_record(state, fd, "updater-bootstrap.json", manifest)
            _verify_bootstrap_enrollment(state, root)
        finally:
            os.close(fd)
        return boot.read_accepted_slot(state, releases)[1]


def _sync_factory_roles(image: str, system_id: str) -> None:
    broker_host = os.environ.get("GH_BROKER_TLS_HOST")
    command = (
        DOCKER_BIN, "run", "--rm", "--pull=never", "--network=host",
        *(["--env", f"GH_BROKER_TLS_HOST={broker_host}"] if broker_host else []),
        "--add-host=armbian:127.0.0.1", "--read-only", "--cap-drop=ALL", "--user=0:0",
        "--security-opt=no-new-privileges",
        "--mount=type=bind,src=/opt/greenhouse-secrets/broker/dynsec-admin-password,dst=/run/admin,readonly",
        "--mount=type=bind,src=/etc/n3wfc4/tls/ca.pem,dst=/run/ca.pem,readonly",
        "--entrypoint=python", image, "-I", "-c",
        ("import sys; from greenhouse_manager.bootstrap.fresh_broker import sync_factory_roles; "
         "sync_factory_roles(sys.argv[1])"), system_id,
    )
    completed = subprocess.run(command, check=False, timeout=120)
    if completed.returncode != 0:
        raise UpdaterError("factory_role_sync_failed")


def _factory_ready(systemctl):
    from n3w_t1_core_updater_startup_contract import BootstrapError
    try:
        systemctl("start", IPC_SERVICE_UNIT)
        raw = systemctl("show", "--property=Type,ActiveState,SubState,Result,MainPID", IPC_SERVICE_UNIT)
        state = dict(row.split("=", 1) for row in raw.splitlines())
        if (state.get("Type") != "notify" or state.get("ActiveState") != "active"
                or state.get("SubState") != "running" or state.get("Result") != "success"
                or int(state.get("MainPID", "0")) <= 1):
            raise BootstrapError("factory_ipc_not_ready")
    except subprocess.TimeoutExpired as error:
        raise BootstrapError("factory_ipc_start_timeout") from error
    except (subprocess.SubprocessError, OSError, ValueError) as error:
        raise BootstrapError("factory_ipc_start_failed") from error


def install_factory(package, authority, *, root=Path("/"), systemctl=_systemctl, runtime=None,
                    machine=None, render=_render_candidate_compose, sync_roles=_sync_factory_roles):
    import n3w_t1_core_updater_self_update as trial_self_update
    import n3w_t1_core_updater_startup_contract as trial_startup_contract
    import n3w_t1_core_updater_systemd as trial_systemd

    if runtime is None:
        runtime = LocalHaPredecessorRuntime(allow_pre_reboot_deferred_units=True)
    blank_host = not os.path.lexists(root / trial_startup_contract.STATE_ROOT.relative_to("/") / trial_startup_contract.ACTIVATION_RECORD)
    with trial_self_update.registered_maintenance_idle(root, allow_missing_on_blank_host=blank_host), tempfile.TemporaryDirectory(prefix="t1-factory-") as temp:
        work = Path(temp)
        binding, payload, files, manifest, slot, trust = _factory_inputs(
            package, authority, work, machine or os.uname().machine,
        )
        active = root / COMPOSE.relative_to("/")
        config = render(active)["services"]["manager"]["environment"]
        system_id = config["GH_SYSTEM_ID"]
        enabled = config.get("GH_N3W_T1_OTA_ENABLED") == "true"
        registered = os.path.lexists(root / trial_startup_contract.STATE_ROOT.relative_to("/") / trial_startup_contract.ACTIVATION_RECORD)
        manager = runtime._runtime("manager")
        if (not re.fullmatch(r"[A-Za-z0-9_-]{3,64}", system_id)
                or (enabled and not registered)
                or (not enabled and manager["image_id"] != binding["manager_image_id"])):
            raise UpdaterError("factory_manager_binding_invalid")
        _enroll_factory(root, payload, files, manifest, slot, trust)
        recovery = work / "recovery"
        digest = binding["recovery"]
        if not enabled:
            install(recovery, digest, root=root, systemctl=systemctl)
        for unit in (*PERSISTENT_UNITS, *BOOTSTRAP_ENABLED_UNITS):
            if systemctl("is-enabled", unit, check=False) == "disabled":
                systemctl("enable", unit)
            if systemctl("is-enabled", unit) != "enabled":
                raise UpdaterError("factory_unit_unverified")
        systemctl("start", IPC_SOCKET_UNIT, RECOVERY_TIMER, BOOTSTRAP_ENABLED_UNITS[1])
        _factory_ready(systemctl)
        trial_systemd.HostRuntime._run(
            (sys.executable, "-I", str(root / DESTINATIONS[ARCHIVE]), "--probe-updater-ipc"),
            timeout=5, user=MANAGER_PEER_UID, group=MANAGER_PEER_UID, extra_groups=(),
        )

        def verify():
            if enabled:
                observed = render(active)["services"]
                version = ha_image_version(runtime._runtime("homeassistant")["image_ref"])
                if (not version or any(config.get(k) != v for k, v in _candidate_settings(version).items())
                        or observed["homeassistant"]["environment"].get("GH_SYSTEM_ID") != system_id):
                    raise UpdaterError("factory_environment_drift")
                _matching_read_only_bind(observed["homeassistant"]["volumes"],
                                         f"/{DESTINATIONS[MONITORING_CONFIG]}", HA_CONFIG_TARGET,
                                         "factory_monitoring_config_invalid")
                for service, target in (("manager", str(IPC_SOCKET.parent)), ("homeassistant", MONITORING_TARGET)):
                    _matching_read_only_bind(observed[service]["volumes"], (
                        str(IPC_SOCKET.parent) if service == "manager" else str(MONITORING_DESTINATION)
                    ), target, "factory_mount_invalid")
                proof = runtime.acceptance_observer().run_monitoring_self_test()
                if proof.verdict != "PASS" or not proof.sha256 or not SHA256.fullmatch(proof.sha256):
                    raise UpdaterError("factory_monitoring_failed")
                return {"status": "REGISTERED_RUNTIME_VERIFIED", "source_head": binding["source_head"]}
            return activate_candidate_runtime(recovery, digest, root=root, systemctl=systemctl,
                                              runtime=runtime, render=render)

        sync_roles(binding["manager_image_id"], system_id)
        return verify()


def _factory_error_code(error: Exception, fallback: str) -> str:
    raw = str(error)
    if raw in L14_ERRORS_V1:
        return raw
    child = re.fullmatch(r"command_failed:(python3|docker|systemctl):(.+)", raw, re.DOTALL)
    if child:
        program, detail = child.groups()
        if detail in L14_ERRORS_V1:
            return detail
        return f"factory_child_{program}_failed"
    if re.fullmatch(r"ha_recovery_candidate_compose_required_variable_missing:[A-Z][A-Z0-9_]*", raw):
        return "ha_recovery_candidate_compose_required_variable_missing"
    return fallback


def installer_main() -> int:
    action = sys.argv[1:2]
    if sys.argv[1:] in (["--help"], ["-h"], ["factory-install", "--help"]):
        print("installer.pyz {factory-install,install}")
        return 0
    if len(sys.argv) > 3 and {"--help", "-h"}.intersection(sys.argv[2:]):
        print("unexpected installer arguments", file=sys.stderr)
        return 2
    if action == ["factory-install"]:
        from n3w_t1_core_updater_startup_contract import BootstrapError
        try:
            if len(sys.argv) != 2 or os.geteuid() != 0:
                raise UpdaterError("factory_install_requires_root")
            result = install_factory(Path(sys.argv[0]).resolve().parent,
                                     Path(sys.argv[0]).resolve().parents[1] / "ota-factory-policy.json")
        except (BootstrapError, UpdaterError, UpdaterV2Error) as error:
            fallback = "factory_bootstrap_failed" if isinstance(error, BootstrapError) else "factory_install_failed"
            print(_factory_error_code(error, fallback), file=sys.stderr)
            return 2
        print(json.dumps(result))
        return 0
    if action != ["install"]:
        print("expected factory-install or install", file=sys.stderr)
        return 2
    parser = argparse.ArgumentParser(prog="installer.pyz install", allow_abbrev=False)
    parser.add_argument("--package", type=Path, required=True)
    parser.add_argument("--manifest-sha256", required=True)
    args = parser.parse_args(sys.argv[2:])
    if os.geteuid() != 0:
        parser.error("this command requires root")
    print(json.dumps(install(args.package, args.manifest_sha256), sort_keys=True))
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(allow_abbrev=False)
    parser.add_argument("--source-head", required=True)
    parser.add_argument("--destination", required=True, type=Path)
    parser.add_argument("--installer", action="store_true", help="build the separate installation executable")
    parser.add_argument("--updater-bootstrap", action="store_true", help="build the separate bootstrap artifact")
    parser.add_argument("--factory-manager-image-id")
    args = parser.parse_args()
    if args.installer:
        if args.updater_bootstrap or args.factory_manager_image_id:
            parser.error("choose a single artifact")
        print(build_installer(Path(__file__).resolve().parents[1], args.source_head, args.destination))
        return 0
    if args.factory_manager_image_id:
        if args.updater_bootstrap:
            parser.error("factory already includes the bootstrap")
        digest = build_factory(Path(__file__).resolve().parents[1], args.source_head, args.destination,
                               args.factory_manager_image_id)
        print(digest)
        public = os.environ.get("N3W_T1_FACTORY_PUBLIC_POLICY")
        if public:
            policy = json.loads(public)
            if (set(policy) != {"updater_version", "updater_trust", "business_trust"}
                    or set(policy["updater_trust"]) != {"schema", "public_key_der_base64"}
                    or set(policy["business_trust"]) != {
                        "schema", "public_key_der_base64", "base_url", "minimum_index_sequence"
                    }):
                raise UpdaterError("factory_public_policy_invalid")
            policy.update(schema=FACTORY_SCHEMA, source_head=args.source_head, manifest_sha256=digest)
            path = args.destination.parent / "ota-factory-policy.json"
            with tempfile.TemporaryDirectory() as tmp:
                candidate = Path(tmp) / "policy"
                candidate.write_bytes(canonical(policy))
                candidate.chmod(0o600)
                _factory_inputs(args.destination.resolve(), candidate, Path(tmp), "aarch64")
                with path.open("xb") as output:
                    output.write(candidate.read_bytes())
        else:
            print("REVIEW_ONLY: missing factory public policy, activation unavailable", file=sys.stderr)
        return 0
    build_package = build_updater_bootstrap if args.updater_bootstrap else build
    print(build_package(Path(__file__).resolve().parents[1], args.source_head, args.destination))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
