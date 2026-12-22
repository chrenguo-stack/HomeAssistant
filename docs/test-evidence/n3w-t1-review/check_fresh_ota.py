"""From a clean target checkout, run with its own venv and Docker Compose v2.
Renders configuration and builds two local PYZs. No container or live T1 access.
Exit 1 means the fresh template alone does not expose all three runtime bindings.
"""

import copy
import hashlib
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path
from unittest.mock import patch

root = Path.cwd()
sys.path[:0] = [str(root / "tools"), str(root / "host/greenhouse-manager/src")]
import n3w_t1_clean_product_deployment_gate as gate
import n3w_t1_core_updater_ha_recovery_deploy as ota
from greenhouse_manager.runtime import config
from greenhouse_manager.runtime.n3w_manager_runtime_wiring import build_t1_ota_manager

head = subprocess.check_output(["git", "rev-parse", "HEAD"], text=True).strip()
subprocess.run(
    ["git", "diff", "--exit-code", "--quiet", "HEAD", "--", "tools", "infra", "host"],
    check=True,
)
version = "2026.10.0"
image = "local/greenhouse-manager:fresh-" + head[:12]


def render(path):
    env = {
        "PATH": os.environ["PATH"],
        "HOME": os.environ["HOME"],
        "GH_SYSTEM_ID": "freshci01",
        "GH_MQTT_USERNAME": "ghs_freshci01_manager",
        "GH_MQTT_CLIENT_ID": "gh-manager-freshci01",
        "GH_N3W_PAIRING_MANAGER_ID": "gh-manager-freshci01",
        "GH_N3W_PROVISIONING_USERNAME": "ghs_freshci01_provisioning",
        "GH_N3W_PROVISIONING_CLIENT_ID": "gh-provisioning-freshci01",
        "GH_MANAGER_IMAGE": image,
        "GH_HOMEASSISTANT_IMAGE": gate.EXPECTED_HA_IMAGE,
        "GH_BROKER_IMAGE": gate.EXPECTED_BROKER_IMAGE,
        "GH_N3W_T1_OTA_INSTALLED_VERSION": version,
    }
    return json.loads(
        subprocess.check_output(
            [
                "docker",
                "compose",
                "--env-file",
                os.devnull,
                "--profile",
                "*",
                "-f",
                str(path),
                "config",
                "--format",
                "json",
            ],
            env=env,
        )
    )


def inspect_bindings(doc):
    svc = doc["services"]
    manager = svc["manager"]
    with (
        patch.dict(os.environ, manager["environment"], clear=True),
        patch.object(config, "_read_private_secret", return_value="fixture"),
    ):
        settings = config.Settings.from_env()
        bridge = build_t1_ota_manager(settings)
    return {
        "manager_bridge": bridge is not None,
        "ipc_mount": any(
            v["target"] == str(ota.IPC_SOCKET.parent) for v in manager["volumes"]
        ),
        "ha_monitor": any(
            v["target"] == ota.MONITORING_TARGET
            for v in svc["homeassistant"]["volumes"]
        ),
    }


with tempfile.TemporaryDirectory() as directory:
    pkg = Path(directory) / "recovery"
    boot = Path(directory) / "launcher"
    ota.build(root, head, pkg)
    ota.build_updater_bootstrap(root, head, boot)
    fresh = render(root / ota.BASE_COMPOSE)
    candidate = render(pkg / ota.CANDIDATE_COMPOSE)
    gate.validate_compose_document(fresh, expected_manager_image=image)
    ota._verify_candidate_delta(fresh, copy.deepcopy(candidate), version)
    actual = inspect_bindings(fresh)
    control = inspect_bindings(candidate)
    if not all(control.values()):
        raise RuntimeError("positive control missing OTA bindings")
    print(
        json.dumps(
            {
                "head": head,
                "fresh": actual,
                "control": control,
                "recovery_sha256": hashlib.sha256(
                    (pkg / ota.ARCHIVE).read_bytes()
                ).hexdigest(),
                "launcher_sha256": hashlib.sha256(
                    (boot / ota.ARCHIVE).read_bytes()
                ).hexdigest(),
            },
            sort_keys=True,
        )
    )
    sys.exit(0 if all(actual.values()) else 1)
