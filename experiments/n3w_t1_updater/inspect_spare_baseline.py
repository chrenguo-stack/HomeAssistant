"""Read the spare T1 Updater baseline from an existing authenticated session."""

from __future__ import annotations

import hashlib
import json
import os
import platform
import re
import stat
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

HOST_FINGERPRINT = "SHA256:LmyuK0O6XX0IGPpTtBdaa/WEQgd7Msr0Swv4hubkqQE"
ENTRY = Path("/opt/n3w-t1-core-updater/ha-recovery.pyz")
STATE = Path("/var/lib/n3w-t1-core-updater")
R2_SHA = "5be82d4e9868fbcfc7ef63c991c06152c43ae6e227b4ce9dc036d25f3e756c28"
PREVIOUS_BOOTSTRAP_SHA = "5be405c104cd1c72aaf21ab788666ceec77b10eca15fbe29d8776bb2e8b09e26"
BOOTSTRAP_SHA = "5d021fdcde835d8e24cff667c3cf9a25245f81c3c60d62f4f87c36430f4fdf47"
KNOWN_SLOTS = {
    R2_SHA: "archived_r2",
    "7108e9b7c6a7017d38f18e1cc9645f9fd5d26bf83b8081e585253043fe606663": "lab_predecessor",
    "3f3d275d7e2839fe29d06ce4b69603d2a60339ad0768fce4357cb32d3db8fa05": "uota05_candidate",
}
UNITS = (
    "n3w-t1-ha-ota-ipc.socket", "n3w-t1-ha-ota-ipc.service", "n3w-t1-ha-recovery-startup.service",
    "n3w-t1-ha-recovery-retry.timer", "n3w-t1-updater-recovery.service", "n3w-t1-updater-recovery.timer",
)
RECORDS = ("updater-bootstrap.json", "updater-activation.json", "updater-installed.json", "updater-trust.json")
FROZEN_PAYLOAD = {
    "/etc/systemd/system/n3w-t1-ha-recovery-startup.service": "228ed9e8d5dea24f2a8b22e2be3f23b348156cded5ae78402ce362f9ee1957c1",
    "/etc/systemd/system/n3w-t1-ha-recovery-retry.service": "9dfc2f62e243eac5406c1ed9832b6c511ec397340030b4638c4678472f5a017a",
    "/etc/systemd/system/n3w-t1-ha-recovery-retry.timer": "28463790f935361a0b53935a2ef68620178c2b90cfbfafa209bbea1024660f8f",
    "/etc/systemd/system/n3w-t1-ha-ota-ipc.socket": "3fe49568640fcd84b53e0b20b1c225b678855fbd28993adabab0fb9048cd5c49",
    "/etc/systemd/system/n3w-t1-ha-ota-ipc.service": "101ae89088bf5749e3ec97e853e5c994f2622ac3b72826aba65d89c52a3c4538",
    "/etc/systemd/system/n3wfc4-services-activation.service.d/ota-ha-recovery.conf": "56122da602fb46af0b3fba6b839dab9cd7ac54905b163a6ed18e124fc14910e2",
    "/etc/systemd/system/n3wfc4-broker-activation.service.d/ota-broker-recovery.conf": "505345c5749906919542df4746c19a4c74f3ba6ddd9ace91e53ce32ca299bfdc",
    "/etc/systemd/system/n3wfc4-broker-certificate-lifecycle.service.d/ota-broker-recovery.conf": "a2b1c31276986d1bfb6f46e6e016663cf95fdf7ad30558c5444f53d187954e20",
    "/opt/n3w-t1-core-updater/ha-ota-candidate.compose.yml": "c6381d8cfa39ffb1fa82ef0bce7705cf7ff80f45ec2144a507cdfc5f69e2b9bd",
    "/opt/n3w-t1-core-updater/ha-ota-monitoring.configuration.yaml": "97c26f3c46977fd0e3954dfbed3e87bdbedbe8c023bf897c2ebe3fa01460f003",
    "/opt/n3w-t1-core-updater/n3w_ota_monitoring/__init__.py": "94347a2d183fa5ba2a0c3570f48f812f2cd686fecc4d966cc2f904df004b2d1a",
    "/opt/n3w-t1-core-updater/n3w_ota_monitoring/manifest.json": "dabda554722edbc46fe98535e24591c3d0cd92f6a30a2800fff4a03a14b7d424",
}
VERSION = re.compile(r"(?:0|[1-9][0-9]*)(?:\.(?:0|[1-9][0-9]*)){2}")


def require(condition, reason):
    if not condition:
        raise RuntimeError(reason)


def run(*command):
    return subprocess.run(command, capture_output=True, text=True, timeout=15)


def protected_bytes(path, *, limit, private=False, mode=None):
    mask = 0o077 if private else 0o022
    require(path.resolve(strict=True) == path, "unexpected_file_path")
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(fd, "rb") as stream:
        entry = os.fstat(stream.fileno())
        require(stat.S_ISREG(entry.st_mode) and entry.st_uid == 0 and not entry.st_mode & mask
                and (mode is None or stat.S_IMODE(entry.st_mode) == mode)
                and 0 < entry.st_size <= limit, "unexpected_file_metadata")
        content = stream.read(limit + 1)
        require(len(content) == entry.st_size, "unstable_file_size")
        return content


def checksum(path, *, mode=None):
    return hashlib.sha256(protected_bytes(path, limit=32 * 1024 * 1024, mode=mode)).hexdigest()


def frozen_payload_states():
    states = {}
    for name, expected in FROZEN_PAYLOAD.items():
        path = Path(name)
        try:
            for ancestor in path.parents:
                metadata = ancestor.lstat()
                require(stat.S_ISDIR(metadata.st_mode) and metadata.st_uid == 0
                        and not metadata.st_mode & 0o022, "unexpected_payload_directory")
            states[name] = "MATCH" if checksum(path, mode=0o644) == expected else "DIFFERENT"
        except FileNotFoundError:
            states[name] = "MISSING"
        except (OSError, RuntimeError):
            states[name] = "UNVERIFIED"
    return states


def slot_for(entry_sha, report):
    report["maintenance_files"] = {name: os.path.lexists(STATE / name) for name in RECORDS}
    if entry_sha == BOOTSTRAP_SHA:
        require(all(report["maintenance_files"].values()), "incomplete_bootstrap_enrollment")
        activation = json.loads(protected_bytes(STATE / RECORDS[1], limit=8192, private=True))
        installed = json.loads(protected_bytes(STATE / RECORDS[2], limit=8192, private=True))
        phase = activation["phase"]
        require(activation["schema"] == "gh.n3w-t1-core-updater-activation/1"
                and installed["schema"] == "gh.n3w-t1-core-updater-installed/1"
                and phase in ("ARMING", "TRIAL", "STARTING", "SWITCHING", "VERIFYING", "COMMITTING",
                              "RESTORING", "COMMITTED", "ROLLED_BACK"), "unknown_activation_state")
        report["activation_phase"] = phase
        require(phase in ("COMMITTED", "ROLLED_BACK"), "updater_maintenance_active")
        accepted = activation["accepted"]
        version = accepted["version"]
        high_water = installed["highest_accepted_version"]
        require(all(isinstance(v, str) and len(v) <= 64 and VERSION.fullmatch(v)
                    for v in (version, high_water)), "invalid_updater_version")
        require(installed["updater_version"] == version and installed["updater_pyz_sha256"] == accepted["pyz_sha256"]
                and tuple(map(int, high_water.split("."))) >= tuple(map(int, version.split("."))),
                "installed_slot_mismatch")
        slot = ENTRY.parent / "releases" / version / ENTRY.name
        report["installed_version"] = version
        report["highest_accepted_version"] = high_water
        report["slot_sha256"] = checksum(slot)
        require(report["slot_sha256"] == accepted["pyz_sha256"], "accepted_slot_digest_mismatch")
        return slot

    require(entry_sha in KNOWN_SLOTS, "unrecognized_fixed_entry")
    require(not any(report["maintenance_files"][name] for name in RECORDS[:3]), "unexpected_bootstrap_records")
    report["slot_sha256"] = entry_sha
    return ENTRY


def observe_business(slot, report):
    sys.path.insert(0, str(slot))
    try:
        from n3w_t1_core_updater_host import LocalHost
        from n3w_t1_core_updater_product_intent import ProductIntents
        from n3w_t1_core_updater_v2_state import V2StateStore

        store = V2StateStore(STATE)
        intent = ProductIntents(store)
        before = store.read_transaction_snapshot()
        pending = intent.pending()
        records, active = before
        report["business"] = {
            "active_ledger": active,
            "queued_product_intent": pending,
            "ledger_states": {name: item["status"] if item is not None else None for name, item in records.items()},
        }
        for name in ("DOCKER_CONTEXT", "DOCKER_TLS", "DOCKER_TLS_VERIFY"):
            os.environ.pop(name, None)
        os.environ["DOCKER_HOST"] = "unix:///var/run/docker.sock"
        runtime = LocalHost()._observe_runtime_bindings_v2()
        require((before, pending) == (store.read_transaction_snapshot(), intent.pending()), "business_state_changed")
        report["business"]["running"] = {
            name: {field: item[field] for field in ("image_ref", "image_id", "platform")}
            for name, item in runtime["runtime"].items()
        }
    finally:
        sys.path.remove(str(slot))


def collect(report):
    require(os.geteuid() == 0 and platform.system() == "Linux"
            and platform.machine() in ("aarch64", "arm64"), "spare_root_arm64_required")
    key = run("/usr/bin/ssh-keygen", "-lf", "/etc/ssh/ssh_host_ed25519_key.pub", "-E", "sha256")
    require(key.returncode == 0 and len(key.stdout.split()) > 1 and key.stdout.split()[1] == HOST_FINGERPRINT,
            "spare_t1_identity_mismatch")
    report["spare_identity"] = "MATCH"
    boot = Path("/proc/sys/kernel/random/boot_id").read_bytes().strip()
    report["boot_id_sha256"] = hashlib.sha256(boot).hexdigest()
    report["fixed_entry_sha256"] = checksum(ENTRY)
    report["services"] = {
        unit: dict(line.split("=", 1) for line in run(
            "/usr/bin/systemctl", "show", "--property=LoadState,ActiveState,UnitFileState,MainPID", unit,
        ).stdout.splitlines() if "=" in line)
        for unit in UNITS
    }
    slot = slot_for(report["fixed_entry_sha256"], report)
    require(report["slot_sha256"] in KNOWN_SLOTS, "unrecognized_updater_slot")
    report["slot_binding"] = KNOWN_SLOTS[report["slot_sha256"]]
    report["non_pyz_payload"] = frozen_payload_states()
    pid = report["services"]["n3w-t1-ha-ota-ipc.service"].get("MainPID", "0")
    if re.fullmatch(r"[1-9][0-9]*", pid):
        argv = (Path("/proc") / pid / "cmdline").read_bytes().split(b"\0")
        report["ipc_process_slot_match"] = (
            len(argv) == 5 and argv[1:4] == [b"-I", os.fsencode(slot), b"--serve-ipc"]
        )
    else:
        report["ipc_process_slot_match"] = None
    caller = ("/usr/bin/python3", "-IB", str(slot))
    for option, marker in (("manager-recovery", "MANAGER_RECOVERY_GUARD_V2"),
                           ("manager-target-acceptance", "MANAGER_TARGET_ACCEPTANCE_V1")):
        result = run(*caller, f"--{option}-capability")
        report[option] = result.returncode == 0 and result.stdout.strip() == marker
    help_text = run(*caller, "arm-updater-trial", "--help")
    report["trial_arming"] = help_text.returncode == 0 and "usage: ha-recovery.pyz arm-updater-trial" in help_text.stdout
    # This is only presence of records in a separate registry. Inspection must not take its creating lock.
    registry = Path("/var/lib/n3w-t1-maintenance/transactions")
    if os.path.lexists(registry):
        require(registry.is_dir() and not registry.is_symlink(), "unrecognized_maintenance_registry")
    report["registered_maintenance_records_present"] = any(registry.glob("*.json"))
    observe_business(slot, report)
    require(checksum(ENTRY) == report["fixed_entry_sha256"] and checksum(slot) == report["slot_sha256"],
            "updater_bytes_changed")
    return "R2_MIGRATION_REQUIRED" if report["slot_sha256"] == R2_SHA else "BASELINE_OBSERVED"


def main():
    report = {
        "stage": "UOTA-06", "observed_at_utc": datetime.now(timezone.utc).isoformat(),
        "active_scope": "read_only",
    }
    try:
        report["status"] = collect(report)
    except Exception as error:
        report["status"] = "STOP"
        reason = str(error)
        report["reason"] = reason if re.fullmatch(r"[a-z][a-z0-9_]{2,80}", reason) else type(error).__name__
    print(json.dumps(report, sort_keys=True))
    return 2 if report["status"] == "STOP" else 0


if __name__ == "__main__":
    raise SystemExit(main())
