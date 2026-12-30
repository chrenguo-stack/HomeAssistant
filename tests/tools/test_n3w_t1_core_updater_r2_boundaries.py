"""Offline checks of the actual source-bound artifacts and admission paths."""

from __future__ import annotations

import ast
import json
import os
import subprocess
import sys
import zipfile
from pathlib import Path

import pytest

import n3w_t1_core_updater_artifact_contract as contract
import n3w_t1_core_updater_ha_recovery_deploy as deploy
from n3w_t1_core_updater_ha_usb_state import HaUsbStateStore
from n3w_t1_core_updater_v2_common import UpdaterV2Error
from test_n3w_t1_core_updater_ha_usb_r1 import transaction
from test_n3w_t1_core_updater_self_update import arm, enrolled_host as enrolled_host, offer as offer, recovery as recovery

ROOT = Path(__file__).resolve().parents[2]
PREFIX = "n3w_t1_core_updater_"
FIXED = {"bootstrap", "startup_contract", "systemd", "controller"}
USB = {"ha_usb", "ha_usb_media", "ha_usb_state", "ha_mounted_media", "ha_eject"}
STARTUP = {
    "n3w-t1-ha-recovery-startup.service", "n3w-t1-ha-recovery-retry.service",
    "n3w-t1-ha-recovery-retry.timer", "n3w-t1-ha-ota-ipc.socket", "n3w-t1-ha-ota-ipc.service",
    "ota-ha-recovery.conf", "ota-broker-activation-recovery.conf", "ota-broker-cert-lifecycle-recovery.conf",
}
BUSINESS = {
    "ha-ota-candidate.compose.yml", "ha-ota-monitoring.configuration.yaml",
    "ha-ota-monitoring.py", "ha-ota-monitoring.manifest.json",
}


def imports(source):
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.ImportFrom):
            assert not node.level
            yield node.module
        elif isinstance(node, ast.Import):
            yield from (item.name for item in node.names)
        elif isinstance(node, ast.Call):
            assert ast.unparse(node.func).split(".")[-1] not in {"import_module", "__import__", "exec", "eval"}


@pytest.fixture(scope="module")
def archives(tmp_path_factory, recovery):
    out = tmp_path_factory.mktemp("r2")
    head = json.loads((recovery / contract.MANIFEST).read_bytes())["source_head"]
    deploy.build_updater_bootstrap(ROOT, head, out / "fixed")
    deploy.build_installer(ROOT, head, out / "installer.pyz")
    return out / "fixed" / contract.ARCHIVE, recovery / contract.ARCHIVE, out / "installer.pyz"


def test_fixed_members_and_full_closure(archives):
    with zipfile.ZipFile(archives[0]) as archive:
        expected = {PREFIX + name for name in FIXED}
        assert sorted(archive.namelist()) == sorted(["__main__.py", *(m + ".py" for m in expected)])
        sizes = {}
        for name in archive.namelist():
            source = archive.read(name)
            sizes[name] = len(source.splitlines())
            assert all(m.split(".")[0] in sys.stdlib_module_names | expected for m in imports(source))
        assert 800 <= sizes[PREFIX + "bootstrap.py"] <= 1000
        assert sum(sizes.values()) <= 2400


def test_slot_excludes_installation_and_freezes_usb(archives):
    with zipfile.ZipFile(archives[1]) as archive:
        assert sorted(archive.namelist()) == sorted(["__main__.py", *(m + ".py" for m in deploy.SLOT_MODULES)])
        assert PREFIX + "ha_recovery_deploy.py" not in archive.namelist()
        for name in USB:
            path = PREFIX + name + ".py"
            assert archive.read(path) == (ROOT / "tools" / path).read_bytes()
        for name in archive.namelist():
            assert PREFIX + "ha_recovery_deploy" not in set(imports(archive.read(name)))
    with zipfile.ZipFile(archives[2]) as installer:
        assert PREFIX + "ha_recovery_deploy.py" in installer.namelist()
        assert b"installer_main" in installer.read("__main__.py")


@pytest.mark.parametrize("module", ["v2_state", "ha_ipc", "ha_recovery_startup", "self_update"])
def test_no_reverse_imports_in_any_scope(module):
    dependencies = set(imports((ROOT / "tools" / (PREFIX + module + ".py")).read_bytes()))
    assert not any(name.startswith(PREFIX + "product_") for name in dependencies)
    if module == "self_update":
        assert dependencies.isdisjoint(PREFIX + m for m in USB | {"ha_recovery_deploy", "ha_ipc"})


def test_real_arm_from_isolated_slot_has_no_usb_or_installer(archives, offer, enrolled_host, tmp_path):
    host, releases, _ = enrolled_host
    code = """
import sys
from pathlib import Path
sys.path.insert(0, sys.argv[1])
from n3w_t1_core_updater_self_update import arm_local_updater_trial
package, state, releases, host = map(Path, sys.argv[2:])
arm_local_updater_trial(package, state_root=state, releases=releases, host_root=host)
print(*sorted(name for name in sys.modules if name.startswith('n3w_')))
"""
    result = subprocess.run(
        [sys.executable, "-I", "-c", code, archives[1], offer.package, offer.state, releases, host],
        cwd=tmp_path, env={"PATH": os.defpath}, check=True, capture_output=True, text=True,
    )
    print("ARM_MODULES", result.stdout.strip())
    assert set(result.stdout.split()).isdisjoint(PREFIX + m for m in USB | {"ha_recovery_deploy"})
    assert json.loads((offer.state / "updater-activation.json").read_bytes())["trial"]["remaining_attempts"] == 1


def test_existing_ha_transaction_blocks_ticket(offer, enrolled_host):
    store = HaUsbStateStore(offer.state)
    with store.lock():
        store.write(transaction())
    before = {p: p.read_bytes() for p in offer.state.iterdir() if p.is_file()}
    with pytest.raises(UpdaterV2Error, match="ha_usb_transaction_active"):
        arm(offer, enrolled_host)
    assert before == {p: p.read_bytes() for p in offer.state.iterdir() if p.is_file()}


@pytest.mark.parametrize("name", sorted(STARTUP | BUSINESS))
def test_each_non_pyz_byte_drift_refuses_before_staging(offer, enrolled_host, name):
    assert set(contract.STARTUP_DESTINATIONS) == STARTUP
    assert set(contract.BUSINESS_DESTINATIONS) == BUSINESS
    assert set(contract.DESTINATIONS) == STARTUP | BUSINESS | {contract.ARCHIVE}
    root, releases, previous = enrolled_host
    path = root / contract.DESTINATIONS[name]
    raw = path.read_bytes()
    path.write_bytes(bytes([raw[0] ^ 1]) + raw[1:])
    with pytest.raises(UpdaterV2Error, match="^updater_trial_non_pyz_payload_drift$"):
        arm(offer, enrolled_host)
    assert list(releases.iterdir()) == [previous.parent]
    assert json.loads((offer.state / "updater-activation.json").read_bytes())["trial"] is None


@pytest.mark.parametrize(("role", "args"), [
    (0, ["install"]), (0, ["--serve-ipc", "--unknown"]), (1, ["factory-install"]), (1, ["install"]),
    (1, ["--manager-recovery-capabil"]), (1, ["product-update", "manager", "unknown"]),
    (1, ["check-updater-release", "--pack", "untrusted"]), (2, ["--resume-pending"]),
    (1, ["--help", "--unknown"]), (1, ["product-update", "--help", "--unknown"]),
    (2, ["install", "--help", "--unknown"]), (2, ["install", "--unknown"]), (2, ["factory-install", "--unknown"]),
])
def test_unknown_or_foreign_command_fails_closed(archives, role, args, tmp_path):
    result = subprocess.run([sys.executable, "-I", archives[role], *args], cwd=tmp_path,
                            env={"PATH": os.defpath}, capture_output=True, text=True, timeout=15)
    assert result.returncode == (1 if role == 0 else 2)
    assert result.stderr and "Traceback" not in result.stderr
