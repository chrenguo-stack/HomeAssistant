#!/usr/bin/env python3
from __future__ import annotations

import argparse
import copy
import fcntl
import hashlib
import json
import os
import re
import stat
import subprocess
import sys
import tempfile
import time
import zipfile
from collections.abc import Callable
from contextlib import AbstractContextManager
from pathlib import Path
from typing import BinaryIO

from n3w_t1_core_updater_common import COMPOSE, COMPOSE_ENV, PROJECT, SERVICES_UNIT, UpdaterError, sha256_bytes
from n3w_t1_core_updater_ha_ipc import (
    APPROVED_MANIFEST, IPC_SERVICE_UNIT, IPC_SOCKET, IPC_SOCKET_UNIT, MANAGER_PEER_UID, RELEASE_PIN, RELEASE_PIN_SCHEMA,
    SIGNED_INDEX_STATE, HostOtaAdmission, candidate_admission, ha_image_version, read_local_release_input,
    read_signed_index,
)
from n3w_t1_core_updater_ha_recovery_startup import (
    RECOVERY_ARCHIVE,
    RECOVERY_RETRY_UNIT,
    RECOVERY_STARTUP_UNIT,
    RECOVERY_TIMER,
    LocalHaPredecessorRuntime,
    cli as recovery_cli,
)
from n3w_t1_core_updater_signed_release import (
    VerifiedHaRelease, check_signed_release, open_signed_archive, verify_signed_release,
)
from n3w_t1_core_updater_host import HOMEASSISTANT_SERVICES_READINESS_TIMEOUT_SECONDS
from n3w_t1_core_updater_v2_common import (
    SHA256, UpdaterV2Error, canonical, converge_homeassistant_ota_version_env,
)
from n3w_t1_core_updater_v2_state import STATE_ROOT_V2, V2StateStore
from n3w_t1_portable_image_identity import (
    DIGEST, PortableImageIdentityError, factory_identity, observe_docker_image, parse_verified_load_archive,
    valid_factory_identity, verify_runtime_document,
)


SCHEMA = "gh.n3w-t1-ha-recovery-install/1"
BOOTSTRAP_INSTALL_SCHEMA = "gh.n3w-t1-updater-bootstrap-install/1"
BOOTSTRAP_UNITS = (
    "n3w-t1-updater-recovery.service",
    "n3w-t1-updater-recovery.timer",
    "n3w-t1-updater-activate.service",
)
BOOTSTRAP_ENABLED_UNITS = ("n3w-t1-updater-recovery.service", "n3w-t1-updater-recovery.timer")
MANIFEST = "manifest.json"
ARCHIVE = "ha-recovery.pyz"
GUARD = "ota-ha-recovery.conf"
BROKER_ACTIVATION_UNIT = "n3wfc4-broker-activation.service"
BROKER_CERT_LIFECYCLE_UNIT = "n3wfc4-broker-certificate-lifecycle.service"
BROKER_GUARD_FILENAME = "ota-broker-recovery.conf"
BROKER_ACTIVATION_GUARD = "ota-broker-activation-recovery.conf"
BROKER_CERT_LIFECYCLE_GUARD = "ota-broker-cert-lifecycle-recovery.conf"
GUARDS = (GUARD, BROKER_ACTIVATION_GUARD, BROKER_CERT_LIFECYCLE_GUARD)
CANDIDATE_COMPOSE = "ha-ota-candidate.compose.yml"
MONITORING_CONFIG = "ha-ota-monitoring.configuration.yaml"
MONITORING_MODULE = "ha-ota-monitoring.py"
MONITORING_MANIFEST = "ha-ota-monitoring.manifest.json"
MONITORING_SOURCE = "infra/n3w-t1/homeassistant/custom_components/n3w_ota_monitoring"
MONITORING_DESTINATION = Path(RECOVERY_ARCHIVE).parent / "n3w_ota_monitoring"
MONITORING_TARGET = str(Path("/config/custom_components") / MONITORING_DESTINATION.name)
BASE_HA_CONFIG = "infra/n3w-t1/production/homeassistant-configuration.yaml"
ACTIVE_HA_CONFIG = "/opt/HomeAssistant/" + BASE_HA_CONFIG
HA_CONFIG_TARGET = "/config/configuration.yaml"
MONITORING_CONFIGURATION = b"\nn3w_ota_monitoring:\n  system_id: !env_var GH_SYSTEM_ID\n"
CANDIDATE_DOWNLOAD_LOCK = ".ha-candidate-download.lock"
CANDIDATE_DOWNLOAD_PART = ".ha-candidate-download.part"
BASE_COMPOSE = "infra/n3w-t1/production/docker-compose.fresh.yml"
PERSISTENT_UNITS = (RECOVERY_STARTUP_UNIT, RECOVERY_TIMER, IPC_SOCKET_UNIT)
ENABLEMENT_DIRS = ("multi-user.target.wants", "timers.target.wants", "sockets.target.wants")
DESTINATIONS = {
    ARCHIVE: RECOVERY_ARCHIVE.removeprefix("/"),
    RECOVERY_STARTUP_UNIT: f"etc/systemd/system/{RECOVERY_STARTUP_UNIT}",
    RECOVERY_RETRY_UNIT: f"etc/systemd/system/{RECOVERY_RETRY_UNIT}",
    RECOVERY_TIMER: f"etc/systemd/system/{RECOVERY_TIMER}",
    IPC_SOCKET_UNIT: f"etc/systemd/system/{IPC_SOCKET_UNIT}",
    IPC_SERVICE_UNIT: f"etc/systemd/system/{IPC_SERVICE_UNIT}",
    GUARD: f"etc/systemd/system/{SERVICES_UNIT}.d/{GUARD}",
    BROKER_ACTIVATION_GUARD: f"etc/systemd/system/{BROKER_ACTIVATION_UNIT}.d/{BROKER_GUARD_FILENAME}",
    BROKER_CERT_LIFECYCLE_GUARD: f"etc/systemd/system/{BROKER_CERT_LIFECYCLE_UNIT}.d/{BROKER_GUARD_FILENAME}",
    CANDIDATE_COMPOSE: str(Path(RECOVERY_ARCHIVE).with_name(CANDIDATE_COMPOSE)).removeprefix("/"),
    MONITORING_CONFIG: str(Path(RECOVERY_ARCHIVE).with_name(MONITORING_CONFIG)).removeprefix("/"),
    MONITORING_MODULE: str(MONITORING_DESTINATION / "__init__.py").removeprefix("/"),
    MONITORING_MANIFEST: str(MONITORING_DESTINATION / "manifest.json").removeprefix("/"),
}
MODULES = (
    "n3w_t1_core_stack_release",
    "n3w_t1_core_updater_a1_policy",
    "n3w_t1_core_updater_broker",
    "n3w_t1_core_updater_broker_acceptance",
    "n3w_t1_core_updater_broker_backup",
    "n3w_t1_core_updater_broker_state",
    "n3w_t1_core_updater_bootstrap",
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
    "n3w_t1_core_updater_ha_recovery_deploy",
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


def _candidate_settings(version: str) -> dict[str, str]:
    return {
        "GH_N3W_T1_OTA_ENABLED": "true",
        "GH_N3W_T1_OTA_INSTALLED_VERSION": version,
        "GH_N3W_T1_OTA_MANIFEST_PATH": str(IPC_SOCKET.with_name(APPROVED_MANIFEST)),
        "GH_N3W_T1_OTA_SOCKET_PATH": str(IPC_SOCKET),
    }


def _candidate_compose(base: bytes) -> bytes:
    """Create the opt-in candidate from the exact fresh stack Compose template."""
    prefix, manager_header, rest = base.decode().partition("\n  manager:\n")
    manager, ha_header, suffix = rest.partition("\n  homeassistant:\n")
    environment = "    environment:\n"
    volumes = "    volumes:\n"
    if (
        not manager_header or not ha_header or manager.count(environment) != 1 or manager.count(volumes) != 1
        or "GH_N3W_T1_OTA_" in manager or str(IPC_SOCKET.parent) in manager
    ):
        raise UpdaterError("ha_recovery_candidate_compose_template_drift")
    manager = manager.replace(environment, environment + "".join(
        f'      {key}: "{value}"\n' for key, value in _candidate_settings(
            "${GH_N3W_T1_OTA_INSTALLED_VERSION:?HA predecessor version required}"
        ).items()
    ))
    manager = manager.replace(volumes, volumes + (
        "      - type: bind\n"
        f"        source: {IPC_SOCKET.parent}\n"
        f"        target: {IPC_SOCKET.parent}\n"
        "        read_only: true\n"
        "        bind:\n"
        "          create_host_path: false\n"
    ))
    config = f"        source: {ACTIVE_HA_CONFIG}\n        target: {HA_CONFIG_TARGET}\n        read_only: true\n"
    if suffix.count(volumes) != 1 or suffix.count(config) != 1 or environment in suffix or MONITORING_TARGET in suffix:
        raise UpdaterError("ha_recovery_candidate_ha_template_drift")
    suffix = suffix.replace(volumes, (
        "    environment:\n"
        '      GH_SYSTEM_ID: "${GH_SYSTEM_ID:?GH_SYSTEM_ID required}"\n'
        "    volumes:\n"
        "      - type: bind\n"
        f"        source: {MONITORING_DESTINATION}\n"
        f"        target: {MONITORING_TARGET}\n"
        "        read_only: true\n"
        "        bind:\n"
        "          create_host_path: false\n"
    ))
    suffix = suffix.replace(config, (
        f"        source: /{DESTINATIONS[MONITORING_CONFIG]}\n"
        f"        target: {HA_CONFIG_TARGET}\n"
        "        read_only: true\n"
        "        bind:\n"
        "          create_host_path: false\n"
    ))
    return (prefix + manager_header + manager + ha_header + suffix).encode()


def build(repo: Path, source_head: str, destination: Path) -> str:
    if re.fullmatch(r"[0-9a-f]{40}", source_head) is None:
        raise UpdaterError("ha_recovery_install_source_invalid")

    def source(path: str) -> bytes:
        return subprocess.check_output(("git", "show", f"{source_head}:{path}"), cwd=repo)

    modules = {f"{name}.py": source(f"tools/{name}.py") for name in MODULES}
    modules["__main__.py"] = b"""import sys

# Only exact slot probes can skip the factory/install and IPC import graph.
if sys.argv[1:] == ["--manager-recovery-capability"]:
    from n3w_t1_core_updater_manager_data import report_recovery_capability
    raise SystemExit(report_recovery_capability())
if sys.argv[1:] == ["--manager-target-acceptance-capability"]:
    from n3w_t1_core_updater_manager_data import report_target_capability
    raise SystemExit(report_target_capability())
if len(sys.argv) == 2 and sys.argv[1] in (
    "--product-status", "--check-broker-start", "--check-broker-cert-lifecycle",
    "--check-application-start",
):
    from n3w_t1_core_updater_ha_recovery_startup import cli
    raise SystemExit(cli())

from n3w_t1_core_updater_ha_recovery_deploy import bundle_main
raise SystemExit(bundle_main())
"""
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
    with zipfile.ZipFile(destination / ARCHIVE, "w") as archive:
        for name, content in sorted(modules.items()):
            archive.writestr(zipfile.ZipInfo(name), content)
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

    launcher = source("tools/n3w_t1_core_updater_bootstrap.py")
    units = {name: source(f"infra/n3w-t1/systemd/{name}") for name in BOOTSTRAP_UNITS}
    destination.mkdir(mode=0o700)
    with zipfile.ZipFile(destination / ARCHIVE, "w") as archive:
        archive.writestr(zipfile.ZipInfo("__main__.py"), launcher)
        name = "n3w_t1_maintenance_transaction.py"
        archive.writestr(zipfile.ZipInfo(name), source(f"tools/{name}"))
    for name, content in units.items():
        (destination / name).write_bytes(content)
    files = {name: sha256_bytes((destination / name).read_bytes()) for name in (ARCHIVE, *units)}
    manifest = canonical({"schema": BOOTSTRAP_INSTALL_SCHEMA, "source_head": source_head, "files": files}) + b"\n"
    (destination / MANIFEST).write_bytes(manifest)
    return sha256_bytes(manifest)


def _verified_package(package: Path, expected: str) -> tuple[str, dict[str, bytes]]:
    if SHA256.fullmatch(expected) is None:
        raise UpdaterError("ha_recovery_install_manifest_digest_invalid")
    if package.is_symlink() or {path.name for path in package.iterdir()} != {*DESTINATIONS, MANIFEST}:
        raise UpdaterError("ha_recovery_install_file_set_invalid")

    def read(name: str) -> bytes:
        path = package / name
        if not stat.S_ISREG(path.lstat().st_mode):
            raise UpdaterError("ha_recovery_install_package_file_invalid")
        return path.read_bytes()

    manifest = read(MANIFEST)
    if sha256_bytes(manifest) != expected:
        raise UpdaterError("ha_recovery_install_manifest_digest_mismatch")
    document = json.loads(manifest)
    if (
        not isinstance(document, dict) or document.get("schema") != SCHEMA
        or not isinstance(document.get("source_head"), str)
        or re.fullmatch(r"[0-9a-f]{40}", document["source_head"]) is None
    ):
        raise UpdaterError("ha_recovery_install_manifest_invalid")
    payload = {name: read(name) for name in DESTINATIONS}
    if {name: sha256_bytes(value) for name, value in payload.items()} != document.get("files"):
        raise UpdaterError("ha_recovery_install_payload_digest_mismatch")
    return document["source_head"], payload


def _chmod_directory(path: Path, mode: int) -> None:
    fd = os.open(path, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        os.fchmod(fd, mode)
    finally:
        os.close(fd)


def _check_directory(path: Path, *, public: bool) -> None:
    entry = path.lstat()
    if (not stat.S_ISDIR(entry.st_mode) or entry.st_uid != os.geteuid()
            or entry.st_mode & 0o022 or (public and entry.st_mode & 0o055 != 0o055)):
        raise UpdaterError("ha_recovery_install_directory_invalid")


def _ensure_public_directory(directory: Path) -> None:
    try:
        directory.mkdir(mode=0o755)
    except FileExistsError:
        _check_directory(directory, public=True)
    else:
        _chmod_directory(directory, 0o755)


def _validate_path(root: Path, target: Path, content: bytes, *, public_root: Path | None = None) -> bool:
    if public_root is None:
        public_root = (root / DESTINATIONS[ARCHIVE]).parent
    for path in (root, *(root / parent for parent in target.relative_to(root).parents if parent.parts)):
        if not os.path.lexists(path):
            continue
        _check_directory(path, public=path.is_relative_to(public_root))
    if not os.path.lexists(target):
        return False
    entry = target.lstat()
    if (
        not stat.S_ISREG(entry.st_mode) or entry.st_uid != os.geteuid()
        or stat.S_IMODE(entry.st_mode) != 0o644 or target.read_bytes() != content
    ):
        raise UpdaterError("ha_recovery_install_existing_file_drift")
    return True


def _sync_directory(path: Path) -> None:
    descriptor = os.open(path, os.O_RDONLY | os.O_DIRECTORY)
    try:
        os.fsync(descriptor)
    finally:
        os.close(descriptor)


def _publish(target: Path, content: bytes, created: list[Path], *, mode: int = 0o644) -> None:
    fd, temporary = tempfile.mkstemp(prefix=f".{target.name}.", dir=target.parent)
    try:
        with os.fdopen(fd, "wb") as stream:
            os.fchmod(stream.fileno(), mode)
            stream.write(content)
            stream.flush()
            os.fsync(stream.fileno())
        os.link(temporary, target)
        created.append(target)
        _sync_directory(target.parent)
        _sync_directory(target.parent.parent)
    finally:
        Path(temporary).unlink()


def _install_file(root: Path, target: Path, content: bytes, created: list[Path]) -> None:
    program = (root / DESTINATIONS[ARCHIVE]).parent
    if target.is_relative_to(program):
        program.parent.mkdir(parents=True, exist_ok=True)
        _ensure_public_directory(program)
        directory = program
        for part in target.parent.relative_to(program).parts:
            directory /= part
            _ensure_public_directory(directory)
    else:
        target.parent.mkdir(mode=0o755, parents=True, exist_ok=True)
    _publish(target, content, created)


def _systemctl(*args: str, check: bool = True) -> str:
    return subprocess.run(
        ("/usr/bin/systemctl", *args), capture_output=True, text=True, check=check, timeout=30,
    ).stdout.strip()


DOCKER_BIN = "/usr/bin/docker"


def _render_candidate_compose(path: Path, *, predecessor_version: str | None = None) -> dict:
    environment = {"PATH": os.defpath}
    if predecessor_version is not None:
        if re.fullmatch(r"[0-9]{4}\.[0-9]{1,2}\.[0-9]{1,3}", predecessor_version) is None:
            raise UpdaterError("ha_recovery_candidate_predecessor_version_invalid")
        environment["GH_N3W_T1_OTA_INSTALLED_VERSION"] = predecessor_version
    result = subprocess.run(
        (DOCKER_BIN, "compose", "--project-name", PROJECT,
         "--project-directory", str(COMPOSE.parent), "--env-file", str(COMPOSE_ENV),
         "-f", str(path), "--profile", "application", "config", "--format", "json"),
        cwd=COMPOSE.parent, env=environment, capture_output=True, timeout=120,
    )
    if result.returncode != 0:
        stderr = result.stderr.decode(errors="replace")
        missing = re.search(r"required variable ([A-Z][A-Z0-9_]*) is missing a value", stderr)
        if missing is not None:
            raise UpdaterError(
                f"ha_recovery_candidate_compose_required_variable_missing:{missing.group(1)}"
            )
        raise UpdaterError("ha_recovery_candidate_compose_render_failed")
    try:
        document = json.loads(result.stdout)
    except json.JSONDecodeError as error:
        raise UpdaterError("ha_recovery_candidate_compose_render_invalid") from error
    if not isinstance(document, dict):
        raise UpdaterError("ha_recovery_candidate_compose_render_invalid")
    return document


def _matching_read_only_bind(volumes: list, source: str, target: str, reason: str) -> dict:
    mount = {"type": "bind", "source": source, "target": target, "read_only": True}
    matches = [v for v in volumes if isinstance(v, dict) and v.get("target") == target]
    # Compose may retain an empty bind object after omitting a false option.
    if len(matches) != 1 or matches[0] not in (
        mount, {**mount, "bind": {}}, {**mount, "bind": {"create_host_path": False}},
    ):
        raise UpdaterError(reason)
    return matches[0]


def _verify_candidate_delta(active: dict, staged: dict, version: str) -> None:
    services = staged.get("services")
    manager = services.get("manager") if isinstance(services, dict) else None
    environment = manager.get("environment") if isinstance(manager, dict) else None
    volumes = manager.get("volumes") if isinstance(manager, dict) else None
    if not isinstance(environment, dict) or not isinstance(volumes, list):
        raise UpdaterError("ha_recovery_candidate_manager_invalid")
    expected = _candidate_settings(version)
    if {key: environment.get(key) for key in expected} != expected:
        raise UpdaterError("ha_recovery_candidate_manager_settings_drift")
    volumes.remove(_matching_read_only_bind(
        volumes, str(IPC_SOCKET.parent), str(IPC_SOCKET.parent), "ha_recovery_candidate_manager_mount_drift",
    ))
    for key in expected:
        environment.pop(key)

    ha = services.get("homeassistant")
    active_ha = active["services"].get("homeassistant")
    system_id = environment.get("GH_SYSTEM_ID")
    if (
        not isinstance(system_id, str) or re.fullmatch(r"[a-zA-Z0-9_-]{3,64}", system_id) is None
        or not isinstance(ha, dict) or ha.get("environment") != {"GH_SYSTEM_ID": system_id}
        or not isinstance(ha.get("volumes"), list) or not isinstance(active_ha, dict)
        or not isinstance(active_ha.get("volumes"), list) or "environment" in active_ha
    ):
        raise UpdaterError("ha_recovery_candidate_ha_environment_drift")
    ha_volumes = ha["volumes"]
    config = _matching_read_only_bind(
        ha_volumes, f"/{DESTINATIONS[MONITORING_CONFIG]}", HA_CONFIG_TARGET,
        "ha_recovery_candidate_ha_config_mount_drift",
    )
    active_config = _matching_read_only_bind(
        active_ha["volumes"], ACTIVE_HA_CONFIG, HA_CONFIG_TARGET, "ha_recovery_candidate_active_ha_config_drift",
    )
    ha_volumes.remove(_matching_read_only_bind(
        ha_volumes, str(MONITORING_DESTINATION), MONITORING_TARGET, "ha_recovery_candidate_ha_monitoring_mount_drift",
    ))
    ha_volumes[ha_volumes.index(config)] = active_config
    del ha["environment"]
    if staged != active:
        raise UpdaterError("ha_recovery_candidate_unexpected_compose_change")


def check_candidate_activation(
    package: Path, expected: str, *, root: Path = Path("/"),
    runtime=None, systemctl=_systemctl, render=_render_candidate_compose,
) -> dict:
    source_head, payload = _verified_package(package, expected)
    store = V2StateStore(root / STATE_ROOT_V2.relative_to("/"))
    if not store.root.is_dir():
        raise UpdaterError("ha_recovery_candidate_install_incomplete")
    with store.lock():
        _require_idle(store)
        for name, target in _installed_targets(root, payload).items():
            if not _validate_path(root, target, payload[name]):
                raise UpdaterError("ha_recovery_candidate_install_incomplete")
        socket = root / IPC_SOCKET.relative_to("/")
        metadata = socket.lstat()
        directory = socket.parent.lstat()
        if (
            socket.resolve(strict=True) != socket
            or not stat.S_ISDIR(directory.st_mode) or directory.st_uid != os.geteuid()
            or directory.st_mode & 0o022 or directory.st_mode & 0o005 != 0o005
            or not stat.S_ISSOCK(metadata.st_mode) or metadata.st_uid != os.geteuid()
            or metadata.st_gid != MANAGER_PEER_UID or stat.S_IMODE(metadata.st_mode) != 0o660
            or systemctl("is-enabled", IPC_SOCKET_UNIT) != "enabled"
            or systemctl("show", "--property=SubState", "--value", IPC_SOCKET_UNIT) not in {"listening", "running"}
        ):
            raise UpdaterError("ha_recovery_candidate_socket_unavailable")
        runtime = LocalHaPredecessorRuntime() if runtime is None else runtime
        observed = runtime._runtime("homeassistant")
        version = ha_image_version(observed["image_ref"])
        if version is None:
            raise UpdaterError("ha_recovery_candidate_predecessor_version_unknown")
        binding = runtime.capture_start_binding({
            "current_image_ref": observed["image_ref"],
            "current_image_identity": {"runtime_image_id": observed["image_id"]},
        })
        active = render(root / COMPOSE.relative_to("/"))
        services = active.get("services")
        if not isinstance(services, dict) or any(
            not isinstance(services.get(name), dict) or services[name].get("image") != image["reference"]
            for name, image in binding["images"].items()
        ):
            raise UpdaterError("ha_recovery_candidate_active_compose_image_drift")
        if runtime.image_binding_modes_v2().get("homeassistant") != "dynamic":
            raise UpdaterError("ha_recovery_candidate_predecessor_binding_not_dynamic")
        active_path = root / COMPOSE.relative_to("/")
        if active_path.is_symlink() or not active_path.is_file():
            raise UpdaterError("ha_recovery_candidate_active_compose_invalid")
        candidate_payload = _candidate_compose(active_path.read_bytes())
        with tempfile.TemporaryDirectory(prefix="n3w-ha-activation-preflight-") as raw:
            candidate = Path(raw) / CANDIDATE_COMPOSE
            candidate.write_bytes(candidate_payload)
            candidate.chmod(0o600)
            _verify_candidate_delta(
                active,
                render(candidate, predecessor_version=version),
                version,
            )
        config = payload[MONITORING_CONFIG]
        if not config.endswith(MONITORING_CONFIGURATION):
            raise UpdaterError("ha_recovery_candidate_ha_config_template_drift")
        active_config = root / ACTIVE_HA_CONFIG.removeprefix("/")
        if not _validate_path(root, active_config, config.removesuffix(MONITORING_CONFIGURATION)):
            raise UpdaterError("ha_recovery_candidate_active_ha_config_missing")
        manager_self_test = runtime.candidate_manager_monitoring_self_test_available()
        if manager_self_test is not True:
            raise UpdaterError("ha_recovery_candidate_manager_monitoring_self_test_required")
    return {
        "source_head": source_head,
        "status": "CANDIDATE_ACTIVATION_PREFLIGHT_PASS",
        "predecessor_version": version,
        "manager_monitoring_self_test_available": True,
        "monitoring_mode": "natural_with_self_test_fallback",
    }


def _activation_monitoring_digest(runtime: LocalHaPredecessorRuntime) -> str:
    from n3w_t1_core_updater_ha_monitoring_evidence import FACTORY_SELF_TEST_DEADLINE_NS

    observer = runtime.acceptance_observer()
    factory = getattr(runtime, "_allow_pre_reboot_deferred_units", False) is True
    attempts = 3 if factory else 1
    window_ns = 12 * 10**9  # Manager request maximum age
    # Include identity probes and inter-attempt sleeps in the cold-start budget.
    end = time.monotonic_ns() + attempts * window_ns + (attempts - 1) * 10**9 if factory else None
    for attempt in range(attempts):
        if end is None:
            proof = observer.run_monitoring_self_test()
        else:
            if attempt:
                if time.monotonic_ns() + 10**9 >= end:
                    break
                time.sleep(1)
            now = time.monotonic_ns()
            if now >= end:
                break
            deadline = min(end, now + window_ns)
            token = FACTORY_SELF_TEST_DEADLINE_NS.set(deadline)
            try:
                proof = observer.run_monitoring_self_test()
            finally:
                FACTORY_SELF_TEST_DEADLINE_NS.reset(token)
            if time.monotonic_ns() >= deadline:
                continue
        if proof.verdict == "PASS" and isinstance(proof.sha256, str) and SHA256.fullmatch(proof.sha256):
            return proof.sha256
    raise UpdaterError("ha_recovery_candidate_monitoring_self_test_failed")


def activate_candidate_runtime(
    package: Path, expected: str, *, root: Path = Path("/"),
    runtime: LocalHaPredecessorRuntime | None = None,
    systemctl=_systemctl,
    render=_render_candidate_compose,
    before_cutover: Callable[[], None] | None = None,
    after_start_check: Callable[[], None] | None = None,
    after_rollback: Callable[[], None] | None = None,
) -> dict[str, object]:
    """Activate the exact monitoring/OTA runtime before a business HA transaction exists."""
    preflight = check_candidate_activation(
        package, expected, root=root, runtime=runtime, systemctl=systemctl, render=render,
    )
    source_head, payload = _verified_package(package, expected)
    runtime = LocalHaPredecessorRuntime() if runtime is None else runtime
    store = V2StateStore(root / STATE_ROOT_V2.relative_to("/"))
    active_path = root / COMPOSE.relative_to("/")
    env_path = root / COMPOSE_ENV.relative_to("/")

    with store.lock():
        _require_idle(store)
        for name, target in _installed_targets(root, payload).items():
            if not _validate_path(root, target, payload[name]):
                raise UpdaterError("ha_recovery_candidate_install_incomplete")
        if runtime.candidate_manager_monitoring_self_test_available() is not True:
            raise UpdaterError("ha_recovery_candidate_manager_monitoring_self_test_required")

        observed = runtime._runtime("homeassistant")
        version = ha_image_version(observed["image_ref"])
        if version is None:
            raise UpdaterError("ha_recovery_candidate_predecessor_version_unknown")
        before_binding = runtime.capture_start_binding({
            "current_image_ref": observed["image_ref"],
            "current_image_identity": {"runtime_image_id": observed["image_id"]},
        })
        if active_path.is_symlink() or not active_path.is_file():
            raise UpdaterError("ha_recovery_candidate_active_compose_invalid")
        if env_path.is_symlink() or not env_path.is_file():
            raise UpdaterError("ha_recovery_candidate_active_env_invalid")
        original = active_path.read_bytes()
        original_env = env_path.read_bytes()
        candidate_payload = _candidate_compose(original)
        candidate_env = converge_homeassistant_ota_version_env(
            original_env, observed["image_ref"],
        )

        active = render(active_path)
        with tempfile.TemporaryDirectory(prefix="n3w-ha-activation-live-") as raw:
            candidate_path = Path(raw) / CANDIDATE_COMPOSE
            candidate_path.write_bytes(candidate_payload)
            candidate_path.chmod(0o600)
            staged = render(candidate_path, predecessor_version=version)
            expected_runtime = copy.deepcopy(staged)
            _verify_candidate_delta(active, copy.deepcopy(staged), version)

        if before_cutover is not None:
            before_cutover()

        env_written = False
        candidate_written = False
        try:
            # The ordinary compose ignores the extra version key, so publish it first.
            # If power is lost after this write, the old runtime remains bootable.
            runtime._replace_product_file(
                env_path,
                candidate_env,
                verify_error="ha_recovery_candidate_active_env_replace_failed",
            )
            env_written = candidate_env != original_env
            # Publish the already-preflighted compose while the old containers are still serving.
            # If power is lost now, systemd has both inputs required to boot the candidate runtime.
            runtime._replace_product_file(
                active_path,
                candidate_payload,
                verify_error="ha_recovery_candidate_active_compose_replace_failed",
            )
            candidate_written = candidate_payload != original

            runtime.stop_services()
            runtime.start_services(
                readiness_timeout=HOMEASSISTANT_SERVICES_READINESS_TIMEOUT_SECONDS,
            )

            after = render(active_path)
            if after != expected_runtime:
                raise UpdaterError("ha_recovery_candidate_active_compose_runtime_drift")
            after_binding = runtime.capture_start_binding({
                "current_image_ref": observed["image_ref"],
                "current_image_identity": {"runtime_image_id": observed["image_id"]},
            })
            if after_binding["images"] != before_binding["images"]:
                raise UpdaterError("ha_recovery_candidate_runtime_image_drift")
            if after_start_check is not None:
                after_start_check()
            if runtime.candidate_manager_monitoring_self_test_available() is not True:
                raise UpdaterError("ha_recovery_candidate_manager_monitoring_self_test_unavailable")
            monitoring_digest = _activation_monitoring_digest(runtime)
        except Exception as error:
            try:
                if candidate_written:
                    try:
                        runtime.stop_services()
                    except Exception:
                        pass
                    runtime._replace_product_file(
                        active_path,
                        original,
                        verify_error="ha_recovery_candidate_original_compose_restore_failed",
                    )
                if env_written:
                    runtime._replace_product_file(
                        env_path,
                        original_env,
                        verify_error="ha_recovery_candidate_original_env_restore_failed",
                    )
                if candidate_written:
                    runtime.start_services(
                        readiness_timeout=HOMEASSISTANT_SERVICES_READINESS_TIMEOUT_SECONDS,
                    )
                    restored = runtime.capture_start_binding({
                        "current_image_ref": observed["image_ref"],
                        "current_image_identity": {"runtime_image_id": observed["image_id"]},
                    })
                    if restored != before_binding:
                        raise UpdaterError("ha_recovery_candidate_original_runtime_restore_drift")
            except Exception as restore_error:
                raise UpdaterError("ha_recovery_candidate_activation_rollback_failed") from restore_error
            if after_rollback is not None:
                try:
                    after_rollback()
                except Exception as role_rollback_error:
                    raise role_rollback_error from error
            raise error

    return {
        **preflight,
        "source_head": source_head,
        "status": "CANDIDATE_RUNTIME_ACTIVATED",
        "monitoring_self_test_sha256": monitoring_digest,
        "runtime_images_unchanged": True,
        "installed_version_env_bound": True,
        "broker_mutation": False,
    }


def _require_idle(store: V2StateStore) -> None:
    try:
        store.require_idle(active_reason="ha_recovery_install_transaction_active")
    except UpdaterV2Error as error:
        raise UpdaterError(str(error)) from error


def _stage_target_archive(
    runtime: LocalHaPredecessorRuntime, open_archive: Callable[[int], AbstractContextManager[BinaryIO]],
    target: Path, admission: HostOtaAdmission,
) -> None:
    lock = target.parent / CANDIDATE_DOWNLOAD_LOCK
    descriptor = os.open(lock, os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW | os.O_NONBLOCK, 0o600)
    try:
        metadata = os.fstat(descriptor)
        if not stat.S_ISREG(metadata.st_mode) or stat.S_IMODE(metadata.st_mode) != 0o600 or metadata.st_uid != os.geteuid():
            raise UpdaterError("ha_recovery_candidate_download_lock_invalid")
        try:
            fcntl.flock(descriptor, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError as error:
            raise UpdaterError("ha_recovery_candidate_download_busy") from error
        partial = target.parent / CANDIDATE_DOWNLOAD_PART
        # The previous downloader may have lost power before it could remove this file.
        partial.unlink(missing_ok=True)
        _stage_locked_target_archive(runtime, open_archive, target, admission, partial)
    finally:
        os.close(descriptor)


def _stage_locked_target_archive(
    runtime: LocalHaPredecessorRuntime, open_archive: Callable[[int], AbstractContextManager[BinaryIO]],
    target: Path, admission: HostOtaAdmission, partial: Path,
) -> None:
    size = admission.target_archive_size
    digest = admission.target_archive_sha256
    if os.path.lexists(target):
        if stat.S_IMODE(target.lstat().st_mode) != 0o600:
            raise UpdaterError("ha_recovery_candidate_staged_archive_invalid")
        with runtime._open_target_source(target, size) as staged:
            if hashlib.file_digest(staged, "sha256").hexdigest() != digest:
                raise UpdaterError("ha_recovery_candidate_staged_archive_invalid")
            staged.seek(0)
            parse_verified_load_archive(
                staged, archive_sha256=digest, archive_size_bytes=size, expected_tag=admission.target_image_ref,
            )
        return

    with open_archive(size) as incoming:
        fd = os.open(partial, os.O_RDWR | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
        try:
            observed = hashlib.sha256()
            remaining = size
            with os.fdopen(fd, "w+b") as staged:
                while remaining:
                    block = incoming.read(min(1024 * 1024, remaining))
                    if not block:
                        break
                    staged.write(block)
                    observed.update(block)
                    remaining -= len(block)
                if remaining or incoming.read(1) or observed.hexdigest() != digest:
                    raise UpdaterError("ha_recovery_candidate_archive_digest_mismatch")
                staged.flush()
                staged.seek(0)
                parse_verified_load_archive(
                    staged, archive_sha256=digest, archive_size_bytes=size, expected_tag=admission.target_image_ref,
                )
                os.fsync(staged.fileno())
            os.link(partial, target)
            _sync_directory(target.parent)
        finally:
            partial.unlink(missing_ok=True)


def _write_candidate_record(path: Path, content: bytes, mode: int) -> None:
    fd, temporary_path = tempfile.mkstemp(prefix=f".{path.name}.", dir=path.parent)
    temporary = Path(temporary_path)
    try:
        with os.fdopen(fd, "wb") as stream:
            os.fchmod(stream.fileno(), mode)
            stream.write(content)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, path)
        _sync_directory(path.parent)
    finally:
        temporary.unlink(missing_ok=True)


def materialize_candidate(
    manifest: Path, manifest_sha256: str, archive: Path, expires_at_unix: int,
    *, root: Path = Path("/"), runtime: LocalHaPredecessorRuntime | None = None,
) -> dict:
    if SHA256.fullmatch(manifest_sha256) is None:
        raise UpdaterError("ha_recovery_candidate_approval_digest_invalid")
    raw = read_local_release_input(manifest, limit=32768, private=False)
    if sha256_bytes(raw) != manifest_sha256:
        raise UpdaterError("ha_recovery_candidate_approval_digest_mismatch")
    runtime = LocalHaPredecessorRuntime() if runtime is None else runtime
    return _materialize_candidate(
        raw, expires_at_unix, lambda size: runtime._open_target_source(archive, size), root=root, runtime=runtime,
    )


def materialize_signed_candidate(
    trust_policy: Path, *, root: Path = Path("/"), runtime: LocalHaPredecessorRuntime | None = None,
) -> dict:
    release = verify_signed_release(trust_policy)
    runtime = LocalHaPredecessorRuntime() if runtime is None else runtime
    return _materialize_candidate(
        release.approved_manifest, release.expires_at_unix, lambda _: open_signed_archive(release),
        root=root, runtime=runtime, signed_release=release,
    )


def _validate_signed_index(path: Path, release: VerifiedHaRelease) -> dict:
    signed_index = {"sequence": release.index_sequence, "sha256": release.index_sha256}
    if os.path.lexists(path):
        previous = read_signed_index(path)
        if release.index_sequence < previous["sequence"]:
            raise UpdaterError("ha_recovery_signed_index_replay")
        if release.index_sequence == previous["sequence"] and signed_index != previous:
            raise UpdaterError("ha_recovery_signed_index_sequence_conflict")
    return signed_index


def _materialize_candidate(
    raw: bytes, expires_at_unix: int, open_archive: Callable[[int], AbstractContextManager[BinaryIO]],
    *, root: Path, runtime: LocalHaPredecessorRuntime, signed_release: VerifiedHaRelease | None = None,
) -> dict:
    if type(expires_at_unix) is not int or expires_at_unix <= time.time():
        raise UpdaterError("ha_recovery_candidate_approval_expired")

    store = V2StateStore(root / STATE_ROOT_V2.relative_to("/"))
    export = root / IPC_SOCKET.parent.relative_to("/")
    index_path = store.root / SIGNED_INDEX_STATE
    with store.lock():
        _require_idle(store)
        directory = export.lstat()
        if (
            export.resolve(strict=True) != export or not stat.S_ISDIR(directory.st_mode)
            or directory.st_uid != os.geteuid() or directory.st_mode & 0o022
            or directory.st_mode & 0o005 != 0o005
        ):
            raise UpdaterError("ha_recovery_candidate_export_directory_invalid")
        if signed_release is not None:
            _validate_signed_index(index_path, signed_release)
        admission = candidate_admission(raw, runtime._runtime("homeassistant"))
        predecessor = {
            "current_image_ref": admission.current_image_ref,
            "current_image_identity": admission.current_image_identity,
        }
        binding = runtime.capture_start_binding(predecessor)
        if signed_release is not None and binding["images"] != signed_release.predecessor_images:
            raise UpdaterError("ha_recovery_signed_predecessor_identity_mismatch")

    # Let startup and IPC acquire the state lock during the potentially long transfer.
    target = store.root / f"ha-target-{admission.target_archive_sha256}.tar"
    _stage_target_archive(runtime, open_archive, target, admission)

    with store.lock():
        _require_idle(store)
        if binding != runtime.capture_start_binding(predecessor):
            raise UpdaterError("ha_recovery_candidate_predecessor_changed")
        if expires_at_unix <= time.time():
            raise UpdaterError("ha_recovery_candidate_approval_expired")

        pin = {
            "schema": RELEASE_PIN_SCHEMA, "manifest_sha256": sha256_bytes(raw),
            "predecessor_image_id": admission.current_image_identity["runtime_image_id"],
            "expires_at_unix": expires_at_unix,
        }
        if signed_release is not None:
            signed_index = _validate_signed_index(index_path, signed_release)
            pin["signed_index"] = signed_index
            pin["predecessor_binding_sha256"] = sha256_bytes(canonical(binding))
            _write_candidate_record(index_path, canonical(signed_index), 0o600)
        # PREPARE checks all records under this lock and refuses an incomplete publication.
        _write_candidate_record(store.root / RELEASE_PIN, canonical(pin), 0o600)
        _write_candidate_record(export / APPROVED_MANIFEST, raw, 0o644)
    result = {"status": "CANDIDATE_MATERIALIZED", "release_identity": admission.release_identity, "target_source": str(target)}
    if signed_release is not None:
        result.update(index_sequence=signed_release.index_sequence, index_sha256=signed_release.index_sha256)
    return result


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
                    _install_file(root, target, payload[name], created)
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
                    _install_file(root, targets[guard_name], payload[guard_name], created)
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


def factory_manager_identity(image_id: str) -> dict[str, str]:
    if not DIGEST.fullmatch(image_id):
        raise UpdaterError("factory_manager_image_invalid")
    observation = observe_docker_image(image_id)
    doc = observation.document
    if observation.status != "AVAILABLE" or not doc or doc.get("Id") != image_id:
        raise UpdaterError("factory_manager_image_invalid")
    return factory_identity(doc)


def build_factory(repo: Path, source_head: str, destination: Path, manager_image_id: str,
                  manager_image_identity: dict[str, str] | None = None) -> str:
    if not re.fullmatch(r"sha256:[a-f0-9]{64}", manager_image_id):
        raise UpdaterError("factory_manager_image_invalid")
    destination.mkdir(mode=0o755)
    binding = {"schema": FACTORY_SCHEMA, "source_head": source_head, "platform": "linux/arm64",
               "manager_image_id": manager_image_id}
    if manager_image_identity is not None:
        if not valid_factory_identity(manager_image_identity):
            raise UpdaterError("factory_manager_image_invalid")
        binding["manager_image_identity"] = manager_image_identity
    for role, builder in (("recovery", build), ("launcher", build_updater_bootstrap)):
        folder = destination / role
        binding[role] = builder(repo, source_head, folder)
        (folder / ARCHIVE).rename(folder / FACTORY_ARCHIVES[role])
    raw = canonical(binding) + b"\n"
    (destination / MANIFEST).write_bytes(raw)
    return sha256_bytes(raw)


def _factory_inputs(package: Path, authority: Path, work: Path, machine: str):
    from n3w_t1_core_updater_bootstrap import Slot, _unique_fields
    from n3w_t1_core_updater_ha_ipc import read_local_release_input
    from n3w_t1_core_updater_self_update import _updater_trust_key

    def read(path, limit=16384, private=False):
        return read_local_release_input(path, limit=limit, private=private)

    try:
        policy = json.loads(read(authority, private=True), object_pairs_hook=_unique_fields)
        raw = read(package / MANIFEST)
        binding = json.loads(raw, object_pairs_hook=_unique_fields)
    except (json.JSONDecodeError, ValueError) as error:
        raise UpdaterError("factory_binding_invalid") from error
    if (not isinstance(policy, dict)
            or set(policy) != {"schema", "source_head", "manifest_sha256", "updater_version",
                               "updater_trust", "business_trust"}
            or not isinstance(binding, dict)
            or set(binding) - {"manager_image_identity"} != {
                "schema", "source_head", "platform", "manager_image_id", "recovery", "launcher"}
            or ("manager_image_identity" in binding and not valid_factory_identity(binding["manager_image_identity"]))
            or machine not in ("aarch64", "arm64") or binding["platform"] != "linux/arm64"
            or binding["schema"] != FACTORY_SCHEMA or policy["schema"] != FACTORY_SCHEMA
            or policy["manifest_sha256"] != sha256_bytes(raw)
            or binding["source_head"] != policy["source_head"]
            or not isinstance(binding["manager_image_id"], str)
            or not re.fullmatch(r"sha256:[0-9a-f]{64}", binding["manager_image_id"])
            or {p.name for p in package.iterdir()} != {MANIFEST, *FACTORY_ARCHIVES}):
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
    from dataclasses import asdict

    import n3w_t1_core_updater_bootstrap as boot
    from n3w_t1_core_updater_self_update import _stage_trial_pyz, _updater_trust_key, _verify_bootstrap_enrollment

    state = root / STATE_ROOT_V2.relative_to("/")
    releases = root / boot.RELEASES_ROOT.relative_to("/")
    store = V2StateStore(state)
    targets = {root / DESTINATIONS[ARCHIVE]: files[ARCHIVE],
               **{root / "etc/systemd/system" / name: files[name] for name in BOOTSTRAP_UNITS}}
    _validate_path(root, state / ".factory-path-check", b"")
    with store.lock():
        if os.path.lexists(state / boot.ACTIVATION_RECORD):
            store.require_idle_for_updater()
            accepted, path = boot.read_accepted_slot(state, releases)
            if not os.path.lexists(state / "updater-bootstrap.json"):
                if accepted != slot or not all(_validate_path(root, p, v) for p, v in targets.items()):
                    raise UpdaterError("factory_enrollment_incomplete")
                fd = boot._private_directory(state)
                try:
                    if boot.record_has_active_trial(boot._read_activation(fd)):
                        raise UpdaterError("factory_enrollment_incomplete")
                    boot._write_record(state, fd, "updater-bootstrap.json", manifest)
                finally:
                    os.close(fd)
            _verify_bootstrap_enrollment(state, root)
            _updater_trust_key(state)
            if not (state / "signed-releases/trust.json").is_file():
                raise UpdaterError("factory_business_trust_missing")
            return path
        store.require_idle_for_updater()
        installed = {"schema": boot.INSTALLED_SCHEMA, "updater_version": slot.version,
                     "updater_pyz_sha256": slot.pyz_sha256, "highest_accepted_version": slot.version}
        records = {**trust, boot.INSTALLED_RECORD: installed}
        for name, document in records.items():
            path = state / name
            if path.parent.is_symlink():
                raise UpdaterError("factory_state_path_invalid")
            if os.path.lexists(path):
                with os.fdopen(os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK), "rb") as stream:
                    entry = os.fstat(stream.fileno())
                    if (not stat.S_ISREG(entry.st_mode) or entry.st_nlink != 1 or entry.st_uid != os.geteuid()
                            or stat.S_IMODE(entry.st_mode) != 0o600 or entry.st_size > 16384
                            or json.load(stream, object_pairs_hook=boot._unique_fields) != document):
                        raise UpdaterError("factory_state_conflict")
        for name, destination in DESTINATIONS.items():
            if name != ARCHIVE:
                _validate_path(root, root / destination, payload[name])
        existing = {path: _validate_path(root, path, data) for path, data in targets.items()}
        _validate_path(root, releases / slot.version / ARCHIVE, payload[ARCHIVE])
        releases.parent.parent.mkdir(parents=True, exist_ok=True)
        _ensure_public_directory(releases.parent)
        _stage_trial_pyz(releases, slot.version, payload[ARCHIVE])
        for path, data in targets.items():
            if not existing[path]:
                _install_file(root, path, data, [])
        for name, document in records.items():
            path = state / name
            path.parent.mkdir(mode=0o700, exist_ok=True)
            fd = boot._private_directory(path.parent)
            try:
                if not os.path.lexists(path):
                    boot._write_record(path.parent, fd, path.name, document)
            finally:
                os.close(fd)
        _updater_trust_key(state)
        maint_dir = root / "var/lib/n3w-t1-maintenance"
        if not os.path.lexists(maint_dir):
            maint_dir.mkdir(mode=0o700, parents=True)
        fd = boot._private_directory(state)
        try:
            boot._write_record(state, fd, boot.ACTIVATION_RECORD, boot.new_idle_activation_record(slot))
            boot._write_record(state, fd, "updater-bootstrap.json", manifest)
            _verify_bootstrap_enrollment(state, root)
        finally:
            os.close(fd)
        return boot.read_accepted_slot(state, releases)[1]


def _installed_targets(root, payload):
    """A registered launcher is never the ordinary recovery installation target."""
    import n3w_t1_core_updater_bootstrap as boot
    from n3w_t1_core_updater_self_update import _verify_bootstrap_enrollment

    state = root / STATE_ROOT_V2.relative_to("/")
    targets = {name: root / relative for name, relative in DESTINATIONS.items()}
    if os.path.lexists(state / boot.ACTIVATION_RECORD):
        _verify_bootstrap_enrollment(state, root)
        accepted, path = boot.read_accepted_slot(state, root / boot.RELEASES_ROOT.relative_to("/"))
        if accepted.pyz_sha256 != sha256_bytes(payload[ARCHIVE]):
            raise UpdaterError("factory_accepted_version_differs")
        targets[ARCHIVE] = path
    return targets


# Transient, non-secret per-activation rollback backup inside existing STATE_ROOT_V2
# (0o700 dir, 0o600 file). This is NOT a new persistent authorization ledger:
# - Relationship to existing deployment backup: activate_candidate_runtime() owns the
#   local compose/env deployment backup and rollback; factory-ota-role-diff.json pairs with
#   it for the remote broker DynSec role-mutation window by recording exact pre/post ACL
#   sets (original_acls, existing_ota_acls, added_acls, expected_after_acls) before sync.
# - Lifecycle: created only while a role mutation is active ("syncing" -> "applied"),
#   deleted immediately after verified activation (CANDIDATE_RUNTIME_ACTIVATED /
#   REGISTERED_RUNTIME_VERIFIED) or verified rollback ("rolling_back" -> unlink), and
#   retained on disk only after a crash, interrupted run, failed monitoring on an
#   already-enabled host, or external DynSec drift for fail-closed re-entry reconciliation.
FACTORY_ROLE_DIFF_RECORD = "factory-ota-role-diff.json"
FACTORY_ROLE_DIFF_RECORD_SCHEMA = "gh.n3w-t1-factory-role-diff-backup/1"
OTA_ROLE_DIFF_SCHEMA = "gh.n3w.t1-ota-role-diff/1"
FACTORY_ROLE_DIFF_PHASES = frozenset({"syncing", "applied", "rolling_back"})
FACTORY_ROLE_SERVICES = ("manager", "homeassistant")
_ROLE_DIFF_LIMIT = 262144


def _validate_acl_list(value: object) -> set[tuple[str, str, bool, int]]:
    if not isinstance(value, list):
        raise UpdaterError("factory_role_diff_invalid")
    entries: set[tuple[str, str, bool, int]] = set()
    for item in value:
        if not isinstance(item, dict) or set(item) != {"acltype", "topic", "allow", "priority"}:
            raise UpdaterError("factory_role_diff_invalid")
        acl_type = item["acltype"]
        topic = item["topic"]
        allow = item["allow"]
        priority = item["priority"]
        if (
            not isinstance(acl_type, str)
            or not isinstance(topic, str)
            or not isinstance(allow, bool)
            or not isinstance(priority, int)
            or isinstance(priority, bool)
        ):
            raise UpdaterError("factory_role_diff_invalid")
        entry = (acl_type, topic, allow, priority)
        if entry in entries:
            raise UpdaterError("factory_role_diff_invalid")
        entries.add(entry)
    return entries


def _validate_ota_role_diff(role_diff: object, *, system_id: str) -> dict:
    if (
        not isinstance(role_diff, dict)
        or role_diff.get("schema") != OTA_ROLE_DIFF_SCHEMA
        or role_diff.get("system_id") != system_id
        or role_diff.get("secret_values_included") is not False
    ):
        raise UpdaterError("factory_role_diff_invalid")
    roles = role_diff.get("roles")
    if not isinstance(roles, dict) or set(roles) != set(FACTORY_ROLE_SERVICES):
        raise UpdaterError("factory_role_diff_invalid")
    for service in FACTORY_ROLE_SERVICES:
        entry = roles[service]
        expected_role = f"gh-service-{system_id}-{service}"
        if not isinstance(entry, dict) or entry.get("rolename") != expected_role:
            raise UpdaterError("factory_role_diff_invalid")
        original = _validate_acl_list(entry.get("original_acls"))
        existing_ota = _validate_acl_list(entry.get("existing_ota_acls"))
        added = _validate_acl_list(entry.get("added_acls"))
        expected_after = _validate_acl_list(entry.get("expected_after_acls"))
        if (
            not original.isdisjoint(added)
            or not existing_ota <= original
            or expected_after != (original | added)
        ):
            raise UpdaterError("factory_role_diff_invalid")
    return role_diff


def _read_factory_role_diff(state: Path, *, system_id: str) -> dict | None:
    import n3w_t1_core_updater_bootstrap as boot

    if not os.path.lexists(state):
        return None
    try:
        dir_fd = boot._private_directory(state)
    except Exception as error:
        raise UpdaterError("factory_role_diff_invalid") from error
    fd = -1
    try:
        try:
            fd = os.open(FACTORY_ROLE_DIFF_RECORD, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=dir_fd)
        except FileNotFoundError:
            return None
        except OSError as error:
            raise UpdaterError("factory_role_diff_invalid") from error
        entry = os.fstat(fd)
        if (
            not stat.S_ISREG(entry.st_mode)
            or entry.st_nlink != 1
            or entry.st_uid != os.geteuid()
            or stat.S_IMODE(entry.st_mode) != 0o600
            or entry.st_size > _ROLE_DIFF_LIMIT
        ):
            raise UpdaterError("factory_role_diff_invalid")
        with os.fdopen(fd, "rb") as stream:
            fd = -1
            record = json.load(stream, object_pairs_hook=boot._unique_fields)
    except UpdaterError:
        raise
    except Exception as error:
        raise UpdaterError("factory_role_diff_invalid") from error
    finally:
        if fd >= 0:
            os.close(fd)
        os.close(dir_fd)
    if (
        not isinstance(record, dict)
        or record.get("schema") != FACTORY_ROLE_DIFF_RECORD_SCHEMA
        or record.get("system_id") != system_id
        or record.get("phase") not in FACTORY_ROLE_DIFF_PHASES
        or record.get("secret_values_included") is not False
    ):
        raise UpdaterError("factory_role_diff_invalid")
    _validate_ota_role_diff(record.get("role_diff"), system_id=system_id)
    return record


def _write_factory_role_diff(state: Path, *, system_id: str, phase: str, role_diff: dict) -> None:
    import n3w_t1_core_updater_bootstrap as boot

    if phase not in FACTORY_ROLE_DIFF_PHASES:
        raise UpdaterError("factory_role_diff_invalid")
    _validate_ota_role_diff(role_diff, system_id=system_id)
    record = {
        "schema": FACTORY_ROLE_DIFF_RECORD_SCHEMA,
        "system_id": system_id,
        "phase": phase,
        "secret_values_included": False,
        "role_diff": role_diff,
    }
    fd = boot._private_directory(state)
    try:
        boot._write_record(state, fd, FACTORY_ROLE_DIFF_RECORD, record)
    finally:
        os.close(fd)


def _remove_factory_role_diff(state: Path) -> None:
    import n3w_t1_core_updater_bootstrap as boot

    if not os.path.lexists(state / FACTORY_ROLE_DIFF_RECORD):
        return
    fd = boot._private_directory(state)
    try:
        try:
            os.unlink(FACTORY_ROLE_DIFF_RECORD, dir_fd=fd)
        except FileNotFoundError:
            pass
        os.fsync(fd)
    finally:
        os.close(fd)


def _factory_role_docker_command(
    image: str, script: str, *args: str, interactive: bool = False,
) -> tuple[str, ...]:
    broker_host = os.environ.get("GH_BROKER_TLS_HOST")
    return (
        DOCKER_BIN, "run", "--rm",
        *(["-i"] if interactive else []),
        "--pull=never", "--network=host",
        *(["--env", f"GH_BROKER_TLS_HOST={broker_host}"] if broker_host else []),
        "--add-host=armbian:127.0.0.1", "--read-only", "--cap-drop=ALL", "--user=0:0",
        "--security-opt=no-new-privileges",
        "--mount=type=bind,src=/opt/greenhouse-secrets/broker/dynsec-admin-password,dst=/run/admin,readonly",
        "--mount=type=bind,src=/etc/n3wfc4/tls/ca.pem,dst=/run/ca.pem,readonly",
        "--entrypoint=python", image, "-I", "-c", script, *args,
    )


def _plan_factory_roles(image: str, system_id: str) -> dict:
    command = _factory_role_docker_command(
        image,
        ("import json, sys; from greenhouse_manager.bootstrap.fresh_broker import plan_factory_roles; "
         "print(json.dumps(plan_factory_roles(sys.argv[1]), sort_keys=True))"),
        system_id,
    )
    completed = subprocess.run(command, check=False, capture_output=True, text=True, timeout=120)
    if completed.returncode != 0:
        raise UpdaterError("factory_role_sync_failed")
    try:
        document = json.loads(completed.stdout)
    except json.JSONDecodeError as error:
        raise UpdaterError("factory_role_diff_invalid") from error
    return _validate_ota_role_diff(document, system_id=system_id)


def _extract_drift_report(stderr: str) -> dict | None:
    lines = [line for line in stderr.strip().splitlines() if line.strip()]
    if not lines:
        return None
    try:
        payload = json.loads(lines[-1])
    except json.JSONDecodeError:
        return None
    if isinstance(payload, dict) and isinstance(payload.get("report"), dict):
        return payload["report"]
    return None


def _sync_factory_roles(image: str, system_id: str, *, expected_diff: dict | None = None) -> dict:
    if expected_diff is None:
        command = _factory_role_docker_command(
            image,
            ("import json, sys; from greenhouse_manager.bootstrap.fresh_broker import sync_factory_roles; "
             "print(json.dumps(sync_factory_roles(sys.argv[1]), sort_keys=True))"),
            system_id,
        )
        completed = subprocess.run(command, check=False, capture_output=True, text=True, timeout=120)
    else:
        _validate_ota_role_diff(expected_diff, system_id=system_id)
        command = _factory_role_docker_command(
            image,
            ("import json, sys; from greenhouse_manager.bootstrap.fresh_broker import "
             "OtaRoleRollbackDriftError, sync_factory_roles\n"
             "try:\n"
             "    print(json.dumps(sync_factory_roles(sys.argv[1], expected_diff=json.load(sys.stdin)), sort_keys=True))\n"
             "except OtaRoleRollbackDriftError as err:\n"
             "    print(json.dumps({'error': err.code, 'report': err.report}, sort_keys=True), file=sys.stderr)\n"
             "    raise SystemExit(3)\n"),
            system_id,
            interactive=True,
        )
        completed = subprocess.run(
            command, input=json.dumps(expected_diff, sort_keys=True),
            check=False, capture_output=True, text=True, timeout=120,
        )
    if completed.returncode != 0:
        stderr = completed.stderr or ""
        if completed.returncode == 3 or "ota_role_external_drift" in stderr:
            error = UpdaterError("factory_role_external_drift")
            report = _extract_drift_report(stderr)
            if report is not None:
                error.drift_report = report  # type: ignore[attr-defined]
            raise error
        raise UpdaterError("factory_role_sync_failed")
    try:
        document = json.loads(completed.stdout)
    except json.JSONDecodeError as error:
        raise UpdaterError("factory_role_diff_invalid") from error
    return _validate_ota_role_diff(document, system_id=system_id)


def _rollback_factory_roles(
    image: str, system_id: str, role_diff: dict, *, allow_partial_applied: bool = False,
) -> dict:
    _validate_ota_role_diff(role_diff, system_id=system_id)
    command = _factory_role_docker_command(
        image,
        ("import json, sys; from greenhouse_manager.bootstrap.fresh_broker import "
         "FreshBrokerBootstrapError, OtaRoleRollbackDriftError, rollback_factory_roles; "
         "allow_partial = sys.argv[2] == '1';\n"
         "try:\n"
         "    result = rollback_factory_roles(sys.argv[1], json.load(sys.stdin), allow_partial_applied=allow_partial)\n"
         "except OtaRoleRollbackDriftError as err:\n"
         "    print(json.dumps({'error': err.code, 'report': err.report}, sort_keys=True), file=sys.stderr)\n"
         "    raise SystemExit(3)\n"
         "except FreshBrokerBootstrapError as err:\n"
         "    print(str(err), file=sys.stderr)\n"
         "    raise SystemExit(2)\n"
         "print(json.dumps(result, sort_keys=True))\n"),
        system_id,
        "1" if allow_partial_applied else "0",
        interactive=True,
    )
    completed = subprocess.run(
        command, input=json.dumps(role_diff, sort_keys=True),
        check=False, capture_output=True, text=True, timeout=120,
    )
    if completed.returncode != 0:
        stderr = completed.stderr or ""
        if completed.returncode == 3 or "ota_role_external_drift" in stderr:
            error = UpdaterError("factory_role_external_drift")
            report = _extract_drift_report(stderr)
            if report is not None:
                error.drift_report = report  # type: ignore[attr-defined]
            raise error
        if "ota_role_rollback_unverified" in stderr:
            raise UpdaterError("factory_role_rollback_unverified")
        raise UpdaterError("factory_role_rollback_failed")
    try:
        result = json.loads(completed.stdout)
    except json.JSONDecodeError as error:
        raise UpdaterError("factory_role_rollback_unverified") from error
    if not isinstance(result, dict) or result.get("restored") is not True or result.get("system_id") != system_id:
        raise UpdaterError("factory_role_rollback_unverified")
    return result


def _factory_ready(systemctl):
    from n3w_t1_core_updater_bootstrap import BootstrapError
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


def _factory_role_image(runtime, binding, local_id):
    if isinstance(local_id, str) and DIGEST.fullmatch(local_id):
        if local_id == binding["manager_image_id"]:
            return local_id
        identity = binding.get("manager_image_identity")
        if identity is not None:
            try:
                doc = runtime.image_document(local_id)
                if isinstance(doc, dict) and doc.get("Id") == local_id:
                    verdict = verify_runtime_document(
                        identity, doc, factory_config_digest=binding["manager_image_id"],
                    )
                    if verdict.status == "VERIFIED":
                        return local_id
            except (PortableImageIdentityError, UpdaterError, OSError, subprocess.SubprocessError) as error:
                raise UpdaterError("factory_manager_binding_invalid") from error
    raise UpdaterError("factory_manager_binding_invalid")


def install_factory(package, authority, *, root=Path("/"), systemctl=_systemctl, runtime=None,
                    machine=None, render=_render_candidate_compose, sync_roles=_sync_factory_roles,
                    plan_roles=None, rollback_roles=None):
    import n3w_t1_core_updater_bootstrap as boot

    if runtime is None:
        runtime = LocalHaPredecessorRuntime(allow_pre_reboot_deferred_units=True)
    state = root / STATE_ROOT_V2.relative_to("/")
    blank_host = not os.path.lexists(root / boot.STATE_ROOT.relative_to("/") / boot.ACTIVATION_RECORD)
    with boot.registered_maintenance_idle(root, allow_missing_on_blank_host=blank_host), tempfile.TemporaryDirectory(prefix="t1-factory-") as temp:
        work = Path(temp)
        binding, payload, files, manifest, slot, trust = _factory_inputs(
            package, authority, work, machine or os.uname().machine,
        )
        active = root / COMPOSE.relative_to("/")
        config = render(active)["services"]["manager"]["environment"]
        system_id = config["GH_SYSTEM_ID"]
        enabled = config.get("GH_N3W_T1_OTA_ENABLED") == "true"
        registered = os.path.lexists(root / boot.STATE_ROOT.relative_to("/") / boot.ACTIVATION_RECORD)
        manager = runtime._runtime("manager")
        if (not re.fullmatch(r"[A-Za-z0-9_-]{3,64}", system_id)
                or (enabled and not registered)):
            raise UpdaterError("factory_manager_binding_invalid")
        role_image = _factory_role_image(runtime, binding, manager.get("image_id"))

        use_default_roles = sync_roles is _sync_factory_roles
        plan_fn = _plan_factory_roles if (plan_roles is None and use_default_roles) else plan_roles
        rollback_fn = _rollback_factory_roles if (rollback_roles is None and use_default_roles) else rollback_roles

        def _invoke_role_rollback(
            role_diff: dict, *, allow_partial_applied: bool, primary_error: Exception | None = None,
        ) -> None:
            if rollback_fn is None:
                raise UpdaterError("factory_role_rollback_failed") from primary_error
            _write_factory_role_diff(state, system_id=system_id, phase="rolling_back", role_diff=role_diff)
            try:
                result = rollback_fn(
                    role_image,
                    system_id,
                    role_diff,
                    allow_partial_applied=allow_partial_applied,
                )
            except UpdaterError as error:
                if primary_error is not None and error.__cause__ is None:
                    raise error from primary_error
                raise
            except Exception as error:
                cause = primary_error or error
                if getattr(error, "code", None) == "ota_role_external_drift" or "ota_role_external_drift" in str(error):
                    wrapped = UpdaterError("factory_role_external_drift")
                    if hasattr(error, "report"):
                        wrapped.drift_report = error.report  # type: ignore[attr-defined]
                    raise wrapped from cause
                if "ota_role_rollback_unverified" in str(error):
                    raise UpdaterError("factory_role_rollback_unverified") from cause
                raise UpdaterError("factory_role_rollback_failed") from cause
            if result is not None and (
                not isinstance(result, dict)
                or result.get("restored") is not True
                or result.get("system_id") != system_id
            ):
                raise UpdaterError("factory_role_rollback_unverified") from primary_error
            _remove_factory_role_diff(state)

        pending_diff_record = _read_factory_role_diff(state, system_id=system_id)
        if pending_diff_record is not None and (not enabled or pending_diff_record["phase"] != "applied"):
            _invoke_role_rollback(
                pending_diff_record["role_diff"],
                allow_partial_applied=pending_diff_record["phase"] != "applied",
            )
            pending_diff_record = None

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

        def _probe_ipc() -> None:
            boot.HostRuntime._run(
                (sys.executable, "-I", str(root / DESTINATIONS[ARCHIVE]), "--probe-updater-ipc"),
                timeout=5, user=MANAGER_PEER_UID, group=MANAGER_PEER_UID, extra_groups=(),
            )

        _probe_ipc()

        def _sync_roles_with_backup() -> dict | None:
            if plan_fn is not None:
                planned = _validate_ota_role_diff(
                    plan_fn(role_image, system_id),
                    system_id=system_id,
                )
                _write_factory_role_diff(state, system_id=system_id, phase="syncing", role_diff=planned)
                try:
                    if sync_roles is _sync_factory_roles:
                        returned = sync_roles(role_image, system_id, expected_diff=planned)
                    else:
                        returned = sync_roles(role_image, system_id)
                except Exception as sync_error:
                    if rollback_fn is not None:
                        _invoke_role_rollback(planned, allow_partial_applied=True, primary_error=sync_error)
                    raise
                if returned is not None:
                    _validate_ota_role_diff(returned, system_id=system_id)
                    if returned != planned:
                        if rollback_fn is not None:
                            _invoke_role_rollback(planned, allow_partial_applied=True)
                        raise UpdaterError("factory_role_external_drift")
                _write_factory_role_diff(state, system_id=system_id, phase="applied", role_diff=planned)
                return planned
            returned = sync_roles(role_image, system_id)
            if returned is not None:
                validated = _validate_ota_role_diff(returned, system_id=system_id)
                _write_factory_role_diff(state, system_id=system_id, phase="applied", role_diff=validated)
                return validated
            return None

        def _verify_enabled_pending_role_diff(pending_diff: dict) -> None:
            if plan_fn is None:
                raise UpdaterError("factory_role_external_drift")
            live_plan = _validate_ota_role_diff(
                plan_fn(role_image, system_id),
                system_id=system_id,
            )
            drifted_roles: dict[str, dict] = {}
            for service in FACTORY_ROLE_SERVICES:
                live_entry = live_plan["roles"][service]
                pending_entry = pending_diff["roles"][service]
                live_acls = _validate_acl_list(live_entry["original_acls"])
                live_added = _validate_acl_list(live_entry["added_acls"])
                pending_original = _validate_acl_list(pending_entry["original_acls"])
                pending_added = _validate_acl_list(pending_entry["added_acls"])
                pending_expected = _validate_acl_list(pending_entry["expected_after_acls"])
                if live_acls != pending_expected or live_added:
                    drifted_roles[service] = {
                        "rolename": pending_entry["rolename"],
                        "missing_original": [
                            {"acltype": k, "topic": t, "allow": a, "priority": p}
                            for k, t, a, p in sorted(pending_original - live_acls)
                        ],
                        "missing_added": [
                            {"acltype": k, "topic": t, "allow": a, "priority": p}
                            for k, t, a, p in sorted(pending_added - live_acls)
                        ],
                        "unexpected_extra": [
                            {"acltype": k, "topic": t, "allow": a, "priority": p}
                            for k, t, a, p in sorted(live_acls - pending_expected)
                        ],
                        "still_missing_ota": [
                            {"acltype": k, "topic": t, "allow": a, "priority": p}
                            for k, t, a, p in sorted(live_added)
                        ],
                    }
            if drifted_roles:
                error = UpdaterError("factory_role_external_drift")
                error.drift_report = {  # type: ignore[attr-defined]
                    "schema": "gh.n3w.t1-ota-role-drift/1",
                    "system_id": system_id,
                    "secret_values_included": False,
                    "roles": drifted_roles,
                }
                raise error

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
            if pending_diff_record is not None:
                # Re-entry with an applied diff from an interrupted activation: inspect
                # live roles read-only and never overwrite factory-ota-role-diff.json.
                _verify_enabled_pending_role_diff(pending_diff_record["role_diff"])
                active_diff = None
            else:
                active_diff = _sync_roles_with_backup()
            try:
                proof = runtime.acceptance_observer().run_monitoring_self_test()
                if proof.verdict != "PASS" or not proof.sha256 or not SHA256.fullmatch(proof.sha256):
                    raise UpdaterError("factory_monitoring_failed")
            except Exception as error:
                if active_diff is not None:
                    _invoke_role_rollback(active_diff, allow_partial_applied=False, primary_error=error)
                raise
            if active_diff is not None or pending_diff_record is not None:
                _remove_factory_role_diff(state)
            return {"status": "REGISTERED_RUNTIME_VERIFIED", "source_head": binding["source_head"]}

        active_diff_box: list[dict | None] = [None]

        def before_cutover() -> None:
            active_diff_box[0] = _sync_roles_with_backup()

        def after_start_check() -> None:
            _factory_ready(systemctl)
            _probe_ipc()

        def after_rollback() -> None:
            if active_diff_box[0] is not None:
                _invoke_role_rollback(active_diff_box[0], allow_partial_applied=False)

        result = activate_candidate_runtime(
            recovery,
            digest,
            root=root,
            systemctl=systemctl,
            runtime=runtime,
            render=render,
            before_cutover=before_cutover,
            after_start_check=after_start_check,
            after_rollback=after_rollback,
        )
        if active_diff_box[0] is not None:
            _remove_factory_role_diff(state)
        return result


# Generated from the same reviewed codes.txt as the spare receiver.
_FACTORY_ERROR_CODES = frozenset("""
factory_accepted_version_differs factory_binding_invalid factory_bootstrap_failed
factory_business_trust_missing factory_child_docker_failed factory_child_python3_failed
factory_child_systemctl_failed factory_enrollment_incomplete factory_environment_drift
factory_install_failed factory_install_requires_root factory_inventory_invalid
factory_ipc_not_ready factory_ipc_start_failed factory_ipc_start_timeout factory_launcher_invalid
factory_manager_binding_invalid factory_manager_image_invalid factory_monitoring_config_invalid
factory_monitoring_failed factory_mount_invalid factory_ota_authorization_invalid
factory_ota_authorization_replay factory_ota_compose_drift factory_ota_not_ready
factory_ota_payload_drift factory_ota_policy_invalid factory_ota_readback_failed
factory_ota_replay factory_ota_stage_invalid factory_public_policy_invalid
factory_public_policy_missing
factory_role_diff_invalid factory_role_external_drift factory_role_rollback_failed
factory_role_rollback_unverified factory_role_sync_failed factory_state_conflict
factory_state_path_invalid factory_unit_unverified
ha_ota_ipc_release_input_unavailable ha_recovery_candidate_activation_rollback_failed
ha_recovery_candidate_active_compose_image_drift ha_recovery_candidate_active_compose_invalid
ha_recovery_candidate_active_compose_replace_failed
ha_recovery_candidate_active_compose_runtime_drift ha_recovery_candidate_active_env_invalid
ha_recovery_candidate_active_env_replace_failed ha_recovery_candidate_active_ha_config_drift
ha_recovery_candidate_active_ha_config_missing ha_recovery_candidate_approval_digest_invalid
ha_recovery_candidate_approval_digest_mismatch ha_recovery_candidate_approval_expired
ha_recovery_candidate_archive_digest_mismatch ha_recovery_candidate_compose_render_failed
ha_recovery_candidate_compose_render_invalid
ha_recovery_candidate_compose_required_variable_missing
ha_recovery_candidate_compose_template_drift ha_recovery_candidate_download_busy
ha_recovery_candidate_download_lock_invalid ha_recovery_candidate_export_directory_invalid
ha_recovery_candidate_ha_config_mount_drift ha_recovery_candidate_ha_config_template_drift
ha_recovery_candidate_ha_environment_drift ha_recovery_candidate_ha_monitoring_mount_drift
ha_recovery_candidate_ha_template_drift ha_recovery_candidate_install_incomplete
ha_recovery_candidate_manager_invalid ha_recovery_candidate_manager_monitoring_probe_failed
ha_recovery_candidate_manager_monitoring_self_test_required
ha_recovery_candidate_manager_monitoring_self_test_unavailable
ha_recovery_candidate_manager_mount_drift ha_recovery_candidate_manager_settings_drift
ha_recovery_candidate_monitoring_self_test_failed
ha_recovery_candidate_original_compose_restore_failed
ha_recovery_candidate_original_env_restore_failed
ha_recovery_candidate_original_runtime_restore_drift
ha_recovery_candidate_predecessor_binding_not_dynamic ha_recovery_candidate_predecessor_changed
ha_recovery_candidate_predecessor_version_invalid
ha_recovery_candidate_predecessor_version_unknown ha_recovery_candidate_runtime_image_drift
ha_recovery_candidate_socket_unavailable ha_recovery_candidate_staged_archive_invalid
ha_recovery_candidate_unexpected_compose_change ha_recovery_install_directory_invalid
ha_recovery_install_enablement_unverified ha_recovery_install_existing_file_drift
ha_recovery_install_file_set_invalid ha_recovery_install_manifest_digest_invalid
ha_recovery_install_manifest_digest_mismatch ha_recovery_install_manifest_invalid
ha_recovery_install_package_file_invalid ha_recovery_install_payload_digest_mismatch
ha_recovery_install_readback_failed ha_recovery_install_source_invalid
ha_recovery_install_transaction_active ha_recovery_install_unit_state_invalid
ha_usb_predecessor_acceptance_baseline_unavailable
ha_usb_predecessor_acceptance_runtime_unavailable ha_usb_predecessor_archive_identity_drift
ha_usb_predecessor_archive_size_invalid ha_usb_predecessor_health_checkpoint_invalid
ha_usb_predecessor_homeassistant_image_drift ha_usb_predecessor_image_binding_invalid
ha_usb_predecessor_image_pull_allowed ha_usb_predecessor_image_restore_phase_invalid
ha_usb_predecessor_image_set_invalid ha_usb_predecessor_launch_binding_drift
ha_usb_predecessor_launch_identity_invalid ha_usb_predecessor_local_image_missing
ha_usb_predecessor_not_verified ha_usb_predecessor_prepare_phase_invalid
ha_usb_predecessor_protected_bind_invalid ha_usb_predecessor_protected_bind_missing
ha_usb_predecessor_ready_phase_invalid ha_usb_predecessor_release_admission_invalid
ha_usb_predecessor_release_admission_missing ha_usb_predecessor_release_container_invalid
ha_usb_predecessor_release_intent_invalid ha_usb_predecessor_release_not_allowed
ha_usb_predecessor_release_not_observed ha_usb_predecessor_release_observation_invalid
ha_usb_predecessor_release_recovery_reserve_insufficient
ha_usb_predecessor_release_revalidation_changed
ha_usb_predecessor_release_revalidation_not_admitted ha_usb_predecessor_release_status_unresolved
ha_usb_predecessor_release_writers_active ha_usb_predecessor_running_image_drift
ha_usb_predecessor_running_mount_drift ha_usb_predecessor_running_mounts_invalid
ha_usb_predecessor_service_configuration_unloaded ha_usb_predecessor_service_count_invalid
ha_usb_predecessor_service_state_unresolved ha_usb_predecessor_space_insufficient
ha_usb_predecessor_start_binding_invalid ha_usb_predecessor_start_binding_unavailable
ha_usb_predecessor_start_too_early ha_usb_predecessor_verified_invalid
ha_usb_recovery_admission_phase_invalid ha_usb_recovery_archive_digest_mismatch
ha_usb_recovery_archive_file_changed ha_usb_recovery_archive_file_invalid
ha_usb_recovery_mount_changed ha_usb_recovery_mount_observation_unavailable
ha_usb_recovery_mount_unverified ha_usb_recovery_program_unavailable
ha_usb_recovery_required_invalid ha_usb_recovery_timer_not_armed ha_usb_recovery_unit_unavailable
ha_usb_recovery_unmount_failed ha_usb_recovery_unmount_unverified ha_usb_recovery_uuid_missing
ha_usb_recovery_workspace_file_unsupported ha_usb_recovery_workspace_not_on_budgeted_filesystem
ha_usb_rollback_application_not_quiesced ha_usb_rollback_boot_guard_unavailable
ha_usb_rollback_broker_binding_drift ha_usb_rollback_broker_unavailable
ha_usb_rollback_compose_binding_drift ha_usb_rollback_data_backup_identity_drift
ha_usb_rollback_data_not_published ha_usb_rollback_data_not_restored
ha_usb_rollback_homeassistant_version_binding_invalid
ha_usb_rollback_image_load_writers_not_quiesced ha_usb_rollback_isolated_mount_required
ha_usb_rollback_material_transaction_changed ha_usb_rollback_monitoring_evidence_pending
ha_usb_rollback_mount_discovery_failed ha_usb_rollback_original_device_changed
ha_usb_rollback_original_device_path_invalid ha_usb_rollback_original_filesystem_invalid
ha_usb_rollback_original_mount_required ha_usb_rollback_ota_version_binding_drift
ha_usb_rollback_phase_invalid ha_usb_rollback_predecessor_health_pending
ha_usb_rollback_predecessor_image_load_unconfirmed
ha_usb_rollback_predecessor_image_lookup_unavailable ha_usb_rollback_predecessor_image_tag_drift
ha_usb_rollback_predecessor_load_intent_drift ha_usb_rollback_predecessor_loaded_image_drift
ha_usb_rollback_predecessor_not_restored ha_usb_rollback_protected_data_drift
ha_usb_rollback_protected_data_evidence_pending ha_usb_rollback_published_data_binding_drift
ha_usb_rollback_published_data_may_have_target_writes ha_usb_rollback_space_insufficient
ha_usb_rollback_status_invalid ha_usb_rollback_target_container_ambiguous
ha_usb_rollback_target_container_drift ha_usb_rollback_target_exclusive_reference_unverified
ha_usb_rollback_target_has_other_users ha_usb_rollback_target_ownership_unverified
ha_usb_rollback_target_release_identity_drift ha_usb_rollback_target_release_identity_invalid
ha_usb_rollback_target_release_invalid ha_usb_rollback_target_release_not_admitted
ha_usb_rollback_target_release_not_observed ha_usb_rollback_target_release_prestate_changed
ha_usb_rollback_untagged_target_ownership_unverified ha_usb_unguarded_container_restart_enabled
manager_container_count_invalid manager_runtime_identity_invalid manager_runtime_image_drift
manager_runtime_platform_unsupported multiple_active_transactions product_intent_pending
reboot_not_observed transaction_root_changed updater_activation_digest_invalid
updater_activation_directory_changed updater_activation_directory_invalid
updater_activation_duplicate_field updater_activation_file_invalid
updater_activation_record_invalid updater_activation_record_missing
updater_activation_transaction_invalid updater_activation_unavailable
updater_bootstrap_binding_invalid updater_bootstrap_binding_mismatch
updater_bootstrap_io_unavailable updater_bootstrap_source_invalid updater_first_migration_pending
updater_first_migration_unavailable updater_guard_selection_changed
updater_guard_selection_unavailable updater_lock_order_violation updater_maintenance_active
updater_persist_failed_dir_fsync updater_registered_maintenance_busy
updater_registered_maintenance_invalid updater_registered_maintenance_missing
updater_registered_maintenance_pending updater_runtime_command_failed
updater_runtime_output_invalid updater_slot_business_status_changed
updater_slot_business_status_invalid updater_slot_capability_mismatch updater_slot_digest_mismatch
updater_slot_file_invalid updater_slot_invalid updater_slot_path_invalid
updater_trial_slot_conflict upgrade_transaction_busy
""".split())


def _factory_error_code(error: Exception, fallback: str) -> str:
    raw = str(error)
    if raw in _FACTORY_ERROR_CODES:
        return raw
    child = re.fullmatch(r"command_failed:(python3|docker|systemctl):(.+)", raw, re.DOTALL)
    if child:
        program, detail = child.groups()
        if detail in _FACTORY_ERROR_CODES:
            return detail
        return f"factory_child_{program}_failed"
    if re.fullmatch(r"ha_recovery_candidate_compose_required_variable_missing:[A-Z][A-Z0-9_]*", raw):
        return "ha_recovery_candidate_compose_required_variable_missing"
    return fallback


def bundle_main() -> int:
    action = sys.argv[1:2]
    if action == ["factory-install"]:
        from n3w_t1_core_updater_bootstrap import BootstrapError
        try:
            if len(sys.argv) != 2 or os.geteuid() != 0:
                raise UpdaterError("factory_install_requires_root")
            result = install_factory(Path(sys.argv[0]).resolve().parents[1],
                                     Path(sys.argv[0]).resolve().parents[2] / "ota-factory-policy.json")
        except (BootstrapError, UpdaterError, UpdaterV2Error) as error:
            fallback = "factory_bootstrap_failed" if isinstance(error, BootstrapError) else "factory_install_failed"
            print(_factory_error_code(error, fallback), file=sys.stderr)
            return 2
        print(json.dumps(result))
        return 0
    if action in (["check-updater-release"], ["arm-updater-trial"]):
        from n3w_t1_core_updater_bootstrap import ACTIVATION_RECORD, RELEASES_ROOT, BootstrapError, read_accepted_slot
        from n3w_t1_core_updater_self_update import arm_local_updater_trial, check_updater_release
        from n3w_t1_core_updater_v2_common import safe_error_code

        parser = argparse.ArgumentParser(prog=f"ha-recovery.pyz {action[0]}")
        parser.add_argument("--package", type=Path, required=True)
        if action == ["check-updater-release"]:
            parser.add_argument("--require-idle", action="store_true")
        args = parser.parse_args(sys.argv[2:])
        if os.geteuid() != 0:
            parser.error("this command requires root")
        try:
            if action == ["arm-updater-trial"]:
                result = arm_local_updater_trial(
                    args.package, state_root=STATE_ROOT_V2, releases=RELEASES_ROOT, check_systemd=True,
                )
            else:
                installed_pyz = Path(RECOVERY_ARCHIVE)
                if os.path.lexists(STATE_ROOT_V2 / ACTIVATION_RECORD):
                    _, installed_pyz = read_accepted_slot(STATE_ROOT_V2, RELEASES_ROOT)
                result = check_updater_release(
                    args.package, state_root=STATE_ROOT_V2, installed_pyz=installed_pyz, require_idle=args.require_idle,
                )
        except (OSError, BootstrapError, UpdaterV2Error) as error:
            print(json.dumps({"status": "REJECTED", "reason": safe_error_code(error)}, sort_keys=True))
            return 1
        print(json.dumps(result, sort_keys=True))
        return 0
    if action == ["product-update"]:
        from n3w_t1_core_updater_product_entry import cli

        return cli(sys.argv[2:])
    if action not in (
        ["install"], ["check-candidate-activation"], ["activate-candidate-runtime"],
        ["materialize-candidate"], ["check-signed-release"], ["materialize-signed-candidate"],
    ):
        return recovery_cli()
    parser = argparse.ArgumentParser(prog=f"ha-recovery.pyz {action[0]}")
    if action in (["check-signed-release"], ["materialize-signed-candidate"]):
        parser.add_argument("--trust-policy", type=Path, required=True)
    elif action == ["materialize-candidate"]:
        parser.add_argument("--approved-manifest", type=Path, required=True)
        parser.add_argument("--approved-manifest-sha256", required=True)
        parser.add_argument("--target-archive", type=Path, required=True)
        parser.add_argument("--expires-at-unix", type=int, required=True)
    else:
        parser.add_argument("--manifest-sha256", required=True)
    args = parser.parse_args(sys.argv[2:])
    if os.geteuid() != 0:
        parser.error("this command requires root")
    if action == ["check-signed-release"]:
        result = check_signed_release(args.trust_policy)
    elif action == ["materialize-signed-candidate"]:
        result = materialize_signed_candidate(args.trust_policy)
    elif action == ["materialize-candidate"]:
        result = materialize_candidate(
            args.approved_manifest, args.approved_manifest_sha256, args.target_archive, args.expires_at_unix,
        )
    else:
        operation = {
            "install": install,
            "check-candidate-activation": check_candidate_activation,
            "activate-candidate-runtime": activate_candidate_runtime,
        }[action[0]]
        result = operation(Path(sys.argv[0]).resolve().parent, args.manifest_sha256)
    print(json.dumps(result, sort_keys=True))
    return 0


def _parse_factory_public_policy(raw: str) -> dict[str, object]:
    from n3w_t1_core_updater_bootstrap import _unique_fields

    try:
        policy = json.loads(raw, object_pairs_hook=_unique_fields)
    except (json.JSONDecodeError, ValueError) as error:
        raise UpdaterError("factory_public_policy_invalid") from error
    if (
        not isinstance(policy, dict)
        or set(policy) != {"updater_version", "updater_trust", "business_trust"}
        or not isinstance(policy["updater_trust"], dict)
        or not isinstance(policy["business_trust"], dict)
        or set(policy["updater_trust"]) != {"schema", "public_key_der_base64"}
        or set(policy["business_trust"]) != {
            "schema", "public_key_der_base64", "base_url", "minimum_index_sequence",
        }
    ):
        raise UpdaterError("factory_public_policy_invalid")
    return policy


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--source-head", required=True)
    parser.add_argument("--destination", required=True, type=Path)
    parser.add_argument("--updater-bootstrap", action="store_true", help="build the separate bootstrap artifact")
    parser.add_argument("--factory-manager-image-id")
    parser.add_argument("--factory-manager-portable", action="store_true")
    parser.add_argument(
        "--require-activatable", "--formal-delivery", dest="require_activatable", action="store_true",
        help="fail closed when N3W_T1_FACTORY_PUBLIC_POLICY is absent instead of emitting REVIEW_ONLY",
    )
    args = parser.parse_args()
    if (args.require_activatable or args.factory_manager_portable) and not args.factory_manager_image_id:
        parser.error("factory options require --factory-manager-image-id")
    if args.factory_manager_image_id:
        if args.updater_bootstrap:
            parser.error("factory already includes the bootstrap")
        public = (os.environ.get("N3W_T1_FACTORY_PUBLIC_POLICY") or "").strip()
        if not public:
            if args.require_activatable:
                raise UpdaterError("factory_public_policy_missing")
            policy = None
        else:
            policy = _parse_factory_public_policy(public)
        digest = build_factory(Path(__file__).resolve().parents[1], args.source_head, args.destination,
                               args.factory_manager_image_id,
                               factory_manager_identity(args.factory_manager_image_id)
                               if args.factory_manager_portable else None)
        print(digest)
        if policy is not None:
            policy.update(schema=FACTORY_SCHEMA, source_head=args.source_head, manifest_sha256=digest)
            path = args.destination.parent / "ota-factory-policy.json"
            with tempfile.TemporaryDirectory() as tmp:
                candidate = Path(tmp) / "policy"
                candidate.write_bytes(canonical(policy))
                candidate.chmod(0o600)
                _factory_inputs(args.destination.resolve(), candidate, Path(tmp), "aarch64")
                fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
                with os.fdopen(fd, "wb") as output:
                    os.fchmod(output.fileno(), 0o600)
                    output.write(candidate.read_bytes())
        else:
            print("REVIEW_ONLY: missing factory public policy, activation unavailable", file=sys.stderr)
        return 0
    build_package = build_updater_bootstrap if args.updater_bootstrap else build
    print(build_package(Path(__file__).resolve().parents[1], args.source_head, args.destination))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
