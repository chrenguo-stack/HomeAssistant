"""Explicit runtime routing. No installation code is shipped in this archive."""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

from n3w_t1_core_updater_bootstrap import _SLOT_ACTIONS, _SLOT_REQUESTS


def recovery_cli(argv=None) -> int:
    import n3w_t1_core_updater_product_entry as products
    from n3w_t1_core_updater_ha_recovery_startup import cli

    args = sys.argv[1:] if argv is None else argv
    if any(arg.partition("=")[0] in {
        "--maintenance-submit-approved-release", "--issue-prepare-authority",
        "--issue-install-authority", "--install-requested",
    } for arg in args) and not {"--help", "-h"}.intersection(args):
        from n3w_t1_core_updater_ha_ipc import require_ha_writes
        from n3w_t1_core_updater_v2_common import UpdaterV2Error

        try:
            require_ha_writes()
        except UpdaterV2Error as error:
            print(json.dumps({"status": "STOP", "reason": str(error)}))
            return 2
    return cli(argv, products=products)


def main() -> int:
    action = sys.argv[1:2]
    if action and action[0] in _SLOT_ACTIONS and len(sys.argv) != 2:
        print("unexpected slot arguments", file=sys.stderr)
        return 2
    if action != ["product-update"] and len(sys.argv) > 3 and {"--help", "-h"}.intersection(sys.argv[2:]):
        print("unexpected slot arguments", file=sys.stderr)
        return 2
    # Keep exact capability probes independent of business and IPC imports.
    if sys.argv[1:] == ["--manager-recovery-capability"]:
        from n3w_t1_core_updater_manager_data import report_recovery_capability
        return report_recovery_capability()
    if sys.argv[1:] == ["--manager-target-acceptance-capability"]:
        from n3w_t1_core_updater_manager_data import report_target_capability
        return report_target_capability()
    if not action or action[0] in _SLOT_ACTIONS or (
        action[0].startswith("--") and action[0] in _SLOT_REQUESTS
    ):
        return recovery_cli()
    if action in (["check-updater-release"], ["arm-updater-trial"]):
        from n3w_t1_core_updater_artifact_contract import RECOVERY_ARCHIVE
        from n3w_t1_core_updater_bootstrap import read_accepted_slot
        from n3w_t1_core_updater_self_update import arm_local_updater_trial, check_updater_release
        from n3w_t1_core_updater_startup_contract import ACTIVATION_RECORD, RELEASES_ROOT, BootstrapError
        from n3w_t1_core_updater_v2_common import UpdaterV2Error, safe_error_code
        from n3w_t1_core_updater_v2_state import STATE_ROOT_V2

        parser = argparse.ArgumentParser(allow_abbrev=False, prog=f"ha-recovery.pyz {action[0]}")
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
        ["check-candidate-activation"], ["activate-candidate-runtime"],
        ["materialize-candidate"], ["check-signed-release"], ["materialize-signed-candidate"],
    ):
        print("unknown slot command", file=sys.stderr)
        return 2
    if action[0] in {"materialize-candidate", "materialize-signed-candidate", "activate-candidate-runtime"} and not (
        {"--help", "-h"}.intersection(sys.argv)
    ):
        print(json.dumps({"status": "STOP", "reason": "ha_image_update_disabled"}))
        return 2
    from n3w_t1_core_updater_candidate_runtime import (
        activate_candidate_runtime,
        check_candidate_activation,
        materialize_candidate,
        materialize_signed_candidate,
    )
    from n3w_t1_core_updater_signed_release import check_signed_release

    parser = argparse.ArgumentParser(allow_abbrev=False, prog=f"ha-recovery.pyz {action[0]}")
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
            "check-candidate-activation": check_candidate_activation,
            "activate-candidate-runtime": activate_candidate_runtime,
        }[action[0]]
        result = operation(Path(sys.argv[0]).resolve().parent, args.manifest_sha256)
    print(json.dumps(result, sort_keys=True))
    return 0
