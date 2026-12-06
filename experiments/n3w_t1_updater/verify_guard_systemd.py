"""Run real transient systemd conditions against an isolated Manager transaction."""

from __future__ import annotations

import hashlib
import json
import os
import shlex
import subprocess
import sys
import tempfile
from contextlib import nullcontext
from pathlib import Path
from zipfile import ZipFile

from n3w_t1_core_updater_bootstrap import ACTIVATION_RECORD, ACTIVATION_SCHEMA, INSTALLED_RECORD, INSTALLED_SCHEMA
from n3w_t1_core_updater_ha_backup import HaDataBackupRecord
from n3w_t1_core_updater_manager_data import DATA_SCHEMA, allow_manager_start
from n3w_t1_core_updater_v2_common import TX_SCHEMA_V2
from n3w_t1_core_updater_v2_state import V2StateStore

ORIGINAL_BOOTSTRAP = "5be405c104cd1c72aaf21ab788666ceec77b10eca15fbe29d8776bb2e8b09e26"
ORIGINAL_SLOT = "3f3d275d7e2839fe29d06ce4b69603d2a60339ad0768fce4357cb32d3db8fa05"

LAUNCH = """
import runpy
import sys
from pathlib import Path

entry, state, releases, action = sys.argv[1:]
bootstrap = runpy.run_path(entry)
raise SystemExit(bootstrap["main"]([action], state_root=Path(state), releases=Path(releases)))
"""

FIXTURE_SLOT_MAIN = """
from functools import partial
import os
from pathlib import Path

from n3w_t1_core_updater_ha_usb_state import HaUsbStateStore
import n3w_t1_core_updater_ha_recovery_startup as startup


class ImageFixture:
    def component_binding_v2(self, name):
        assert name == "manager"
        return os.environ["N3W_GUARD_TEST_IMAGE"]

    def image_id(self, reference):
        assert reference == os.environ["N3W_GUARD_TEST_IMAGE"]
        return os.environ["N3W_GUARD_TEST_IMAGE_ID"]


startup.HaUsbStateStore = partial(HaUsbStateStore, Path(os.environ["N3W_GUARD_TEST_STATE"]))
startup.LocalHaPredecessorRuntime = ImageFixture
raise SystemExit(startup.cli())
"""


def sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def record(path: Path, values: dict) -> None:
    path.write_text(json.dumps(values), encoding="utf-8")
    path.chmod(0o600)


def manager_transaction(*, rollback: bool) -> tuple[dict, str, str]:
    previous = "local/greenhouse-manager:unmodified"
    target = "local/greenhouse-manager:isolated-target"
    previous_id, target_id = "sha256:" + "a" * 64, "sha256:" + "b" * 64
    receipt = HaDataBackupRecord(
        archive_sha256="c" * 64, archive_size_bytes=4096, manifest_sha256="d" * 64,
        verified=True, fsynced=True, consistent_preupgrade_point=True, complete_production_config=True,
        storage_integrity_verified=True, ownership_metadata_present=True, confidentiality_protected=True,
        authenticity_protected=True, unsupported_external_state=False,
    ).public()
    roles = {"manager": [1, 2], "n3w": [1, 3]}
    transaction = {
        "schema": TX_SCHEMA_V2, "component": "manager", "transaction_id_sha256": "e" * 64,
        "phase": "ROLLBACK_AUTHORIZED" if rollback else "ACTIVATING",
        "status": "ROLLING_BACK" if rollback else "APPLYING",
        "target": {"target_image_ref": target}, "target_runtime_image_id": target_id,
        "predecessor_image": previous, "predecessor_image_id": previous_id,
        "manager_data": {
            "schema": DATA_SCHEMA, "roots": roles, "target_writes_possible": True, "capacity": [],
            "backups": {role: {"restore_stage_bytes": 4096, "archive": receipt} for role in roles},
        },
    }
    if rollback:
        transaction["manager_data"]["restore"] = {
            role: {"step": "PUBLISHED", "identity": [identity[0], identity[1] + 10]}
            for role, identity in roles.items()
        }
    return transaction, previous if rollback else target, previous_id if rollback else target_id


def verify(old_entry: Path, fixed_entry: Path, original_slot: Path) -> dict:
    assert sha(old_entry) == ORIGINAL_BOOTSTRAP and sha(original_slot) == ORIGINAL_SLOT
    with tempfile.TemporaryDirectory(prefix="n3w-systemd-guard-") as scratch:
        root = Path(scratch)
        state, releases = root / "state", root / "releases"
        state.mkdir(mode=0o700)
        slot = releases / "0.2.0" / "ha-recovery.pyz"
        slot.parent.mkdir(parents=True)
        with ZipFile(original_slot) as frozen, ZipFile(slot, "w") as fixture:
            for name in frozen.namelist():
                fixture.writestr(name, FIXTURE_SLOT_MAIN if name == "__main__.py" else frozen.read(name))
        activation = {"schema": ACTIVATION_SCHEMA, "phase": "COMMITTED", "transaction": None,
                      "accepted": {"version": "0.2.0", "pyz_sha256": sha(slot)}}
        record(state / INSTALLED_RECORD, {"schema": INSTALLED_SCHEMA, "updater_version": "0.2.0",
                                         "updater_pyz_sha256": sha(slot), "highest_accepted_version": "0.2.0"})
        launcher = root / "invoke.py"
        launcher.write_text(LAUNCH, encoding="utf-8")
        store = V2StateStore(state)

        def scenario(name, entry, *, rollback=False, permit=True, drift=False, trial=False):
            tx, image, image_id = manager_transaction(rollback=rollback)
            record(store.path, tx)
            updater = activation
            if trial:
                updater = {**activation, "phase": "TRIAL", "transaction": {
                    "candidate": {"version": "0.2.1", "pyz_sha256": "a" * 64},
                    "authorization_sha256": "b" * 64, "manifest_sha256": "c" * 64,
                    "boot_sha256": "d" * 64, "deadline_monotonic": 1,
                }}
                record(state / INSTALLED_RECORD, {"schema": INSTALLED_SCHEMA, "updater_version": "0.2.0",
                                                "updater_pyz_sha256": sha(slot), "highest_accepted_version": "0.2.1"})
            record(state / ACTIVATION_RECORD, updater)
            marker = root / name
            condition = shlex.join((sys.executable, "-I", str(launcher), str(entry),
                                    str(state), str(releases), "--check-application-start"))
            with store.lock(), allow_manager_start(state, tx) if permit else nullcontext():
                proc = subprocess.run((
                    "systemd-run", "--wait", "--collect", "--quiet", "--property=TimeoutStartSec=20s",
                    f"--property=ExecCondition={condition}",
                    f"--setenv=N3W_GUARD_TEST_STATE={state}", f"--setenv=N3W_GUARD_TEST_IMAGE={image}",
                    f"--setenv=N3W_GUARD_TEST_IMAGE_ID={'sha256:' + 'f' * 64 if drift else image_id}",
                    "/usr/bin/touch", str(marker),
                ), capture_output=True, text=True, timeout=30, check=False)
                permit_consumed = permit and not (state / ".manager-start").exists()
            assert json.loads((state / ACTIVATION_RECORD).read_bytes()) == updater
            return {"exec_start_ran": marker.exists(), "permit_consumed": permit_consumed,
                    "systemd_exit": proc.returncode, "systemd_stderr": proc.stderr.strip()}

        result = {"old_entry": scenario("old_entry", old_entry),
                  "target_start": scenario("target_start", fixed_entry),
                  "rollback_start": scenario("rollback_start", fixed_entry, rollback=True),
                  "missing_permit": scenario("missing_permit", fixed_entry, permit=False),
                  "wrong_image": scenario("wrong_image", fixed_entry, drift=True),
                  "updater_trial": scenario("updater_trial", fixed_entry, trial=True)}
        for name, item in result.items():
            expected = name in {"target_start", "rollback_start"}
            assert item["exec_start_ran"] == item["permit_consumed"] == expected, (name, item)
            assert item["systemd_exit"] == (0 if expected else 1), (name, item)
        return {"fixed_entry_sha256": sha(fixed_entry), "frozen_slot_sha256": sha(original_slot),
                "systemd": subprocess.check_output(("systemctl", "--version"), text=True).splitlines()[0],
                "systemd_cases": result}


if __name__ == "__main__":
    print(json.dumps(verify(*(Path(item).resolve() for item in sys.argv[1:])), indent=2, sort_keys=True))
