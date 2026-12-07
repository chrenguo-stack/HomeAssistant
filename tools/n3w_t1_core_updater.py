#!/usr/bin/env python3
from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Sequence

from n3w_t1_core_updater_broker import BrokerOtaEngine, rejected_broker_prepare
from n3w_t1_core_updater_broker_state import PREPARE_REJECTED
from n3w_t1_core_updater_common import STATUS_SCHEMA, Target, UpdaterError
from n3w_t1_core_updater_core import CoreUpdater
from n3w_t1_core_updater_host import LocalHost
from n3w_t1_core_updater_state import StateStore
from n3w_t1_core_updater_v2 import MultiComponentCoreUpdater
from n3w_t1_core_updater_v2_common import (
    COMPONENTS,
    STATUS_SCHEMA_V2,
    TARGET_SCHEMA_V2,
    ComponentTarget,
    UpgradeBaseline,
    UpdaterV2Error,
)
from n3w_t1_core_updater_v2_state import V2StateStore


def parser() -> argparse.ArgumentParser:
    command = argparse.ArgumentParser(prog="t1-core-updater")
    sub = command.add_subparsers(dest="command", required=True)
    inspect = sub.add_parser("inspect")
    inspect.add_argument("--component", choices=COMPONENTS)
    sub.add_parser("baseline")
    plan = sub.add_parser("plan")
    plan.add_argument("--target-manifest", type=Path, required=True)
    plan.add_argument("--baseline-manifest", type=Path)
    plan.add_argument("--manager-tar", type=Path)
    plan.add_argument("--image-tar", type=Path)
    apply = sub.add_parser("apply")
    apply.add_argument("--target-manifest", type=Path, required=True)
    apply.add_argument("--baseline-manifest", type=Path)
    apply.add_argument("--manager-tar", type=Path)
    apply.add_argument("--image-tar", type=Path)
    apply.add_argument("--authorization-id", required=True)
    apply.add_argument("--confirmation", required=True)
    rollback = sub.add_parser("rollback")
    rollback.add_argument("--confirmation", required=True)
    sub.add_parser("status")
    sub.add_parser("runtime-state")
    release_check = sub.add_parser("check-component-release", help="verify a local signed release and archive")
    release_check.add_argument("--trust-policy", type=Path, required=True)
    release_check.add_argument("--cache-directory", type=Path, required=True)
    release_check.add_argument("--image-tar", type=Path, required=True)
    updater_check = sub.add_parser("check-updater-release", help="verify a local signed Updater package")
    updater_check.add_argument("--require-idle", action="store_true")
    updater_archive = sub.add_parser("archive-updater-release", help="archive verified Updater release metadata")
    for updater_release in (updater_check, updater_archive):
        updater_release.add_argument("--package", type=Path, required=True)
        updater_release.add_argument("--state-root", type=Path, required=True)
        updater_release.add_argument("--installed-pyz", type=Path, required=True)
    updater_archive.add_argument("--archive-root", type=Path, required=True)
    broker_prepare = sub.add_parser("broker-prepare")
    broker_prepare.add_argument("--target-manifest", type=Path, required=True)
    broker_prepare.add_argument("--baseline-manifest", type=Path, required=True)
    broker_prepare.add_argument("--image-tar", type=Path, required=True)
    broker_install = sub.add_parser("broker-install")
    broker_install.add_argument("--authorization-id", required=True)
    broker_install.add_argument("--confirmation", required=True)
    broker_recover = sub.add_parser("broker-recover")
    broker_recover.add_argument("--pending-only", action="store_true")
    sub.add_parser("broker-status")
    sub.add_parser("broker-check-start")
    sub.add_parser("broker-check-cert-lifecycle")
    return command


def safe_reason(error: Exception) -> str:
    value = str(error)
    if (
        not value
        or len(value) > 200
        or any(character in value for character in ("/", "\\", "@"))
    ):
        return type(error).__name__
    return value


def _target_schema(path: Path) -> str | None:
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError):
        return None
    return value.get("schema") if isinstance(value, dict) else None


def main(argv: Sequence[str] | None = None) -> int:
    args = parser().parse_args(argv)
    if args.command in ("check-updater-release", "archive-updater-release"):
        from n3w_t1_core_updater_self_update import (
            archive_verified_updater_release, check_updater_release, verify_local_updater_release,
        )

        try:
            if args.command == "check-updater-release":
                result = check_updater_release(
                    args.package, state_root=args.state_root, installed_pyz=args.installed_pyz,
                    require_idle=args.require_idle,
                )
            else:
                release = verify_local_updater_release(
                    args.package, state_root=args.state_root, installed_pyz=args.installed_pyz,
                )
                archive_verified_updater_release(release, args.archive_root)
                result = {**release.public(), "archived": True}
        except (OSError, UpdaterV2Error) as error:
            print(json.dumps({"status": "REJECTED", "reason": safe_reason(error)}, sort_keys=True))
            return 1
        print(json.dumps(result, sort_keys=True))
        return 0
    if args.command == "check-component-release":
        from n3w_t1_core_updater_release_contract import check_cached_component_release

        try:
            result = check_cached_component_release(args.trust_policy, args.cache_directory, args.image_tar)
        except UpdaterV2Error as error:
            print(json.dumps({"status": "REJECTED", "reason": safe_reason(error)}, sort_keys=True))
            return 1
        print(json.dumps(result, sort_keys=True))
        return 0
    host = LocalHost()
    legacy = CoreUpdater(host, StateStore())
    v2_store = V2StateStore()
    v2 = MultiComponentCoreUpdater(host, v2_store)
    broker = BrokerOtaEngine(host=host)
    v2_operation = False
    try:
        if args.command == "inspect":
            v2_operation = args.component is not None
            result = (
                v2.inspect(args.component)
                if v2_operation
                else legacy.inspect()
            )
        elif args.command == "baseline":
            v2_operation = True
            result = v2.baseline()
        elif args.command == "plan":
            if _target_schema(args.target_manifest) == TARGET_SCHEMA_V2:
                v2_operation = True
                if args.baseline_manifest is None:
                    raise UpdaterV2Error("baseline_manifest_required")
                archive = args.image_tar or args.manager_tar
                result = v2.plan(
                    ComponentTarget.load(args.target_manifest),
                    UpgradeBaseline.load(args.baseline_manifest),
                    archive,
                )
            else:
                raise UpdaterError("legacy_new_plan_disabled")
        elif args.command == "apply":
            if _target_schema(args.target_manifest) == TARGET_SCHEMA_V2:
                v2_operation = True
                archive = args.image_tar or args.manager_tar
                if archive is None:
                    raise UpdaterV2Error("target_archive_required")
                if args.baseline_manifest is None:
                    raise UpdaterV2Error("baseline_manifest_required")
                result = v2.apply(
                    ComponentTarget.load(args.target_manifest),
                    UpgradeBaseline.load(args.baseline_manifest),
                    archive,
                    authorization_id=args.authorization_id,
                    confirmation=args.confirmation,
                )
            else:
                raise UpdaterError("legacy_new_write_disabled")
        elif args.command == "rollback":
            v2_operation = v2_store.path.exists()
            result = (
                v2.rollback(confirmation=args.confirmation)
                if v2_operation
                else legacy.rollback(confirmation=args.confirmation)
            )
        elif args.command == "status":
            v2_operation = v2_store.path.exists()
            result = v2.status() if v2_operation else legacy.status()
        elif args.command == "runtime-state":
            v2_operation = True
            result = v2.runtime_state()
        elif args.command == "broker-prepare":
            v2_operation = True
            try:
                target = ComponentTarget.load(args.target_manifest)
                baseline = UpgradeBaseline.load(args.baseline_manifest)
            except UpdaterV2Error as error:
                result = rejected_broker_prepare(error)
            else:
                result = broker.prepare(target, baseline, args.image_tar)
        elif args.command == "broker-install":
            v2_operation = True
            result = broker.install(
                authorization_id=args.authorization_id,
                confirmation=args.confirmation,
            )
        elif args.command == "broker-recover":
            v2_operation = True
            result = broker.advance_or_recover(pending_only=args.pending_only)
        elif args.command == "broker-status":
            v2_operation = True
            result = broker.status()
        elif args.command == "broker-check-start":
            return 0 if broker.check_broker_start() else 1
        elif args.command == "broker-check-cert-lifecycle":
            return 0 if broker.check_cert_lifecycle_allowed() else 1
        else:
            raise UpdaterError("command_unknown")
    except Exception as error:
        print(
            json.dumps(
                {
                    "schema": (
                        STATUS_SCHEMA_V2 if v2_operation else STATUS_SCHEMA
                    ),
                    "status": "STOP",
                    "operation": args.command,
                    "reason": safe_reason(error),
                    "t1_mutation": (
                        "UNKNOWN"
                        if args.command in {"apply", "rollback", "broker-install", "broker-recover"}
                        else False
                    ),
                },
                sort_keys=True,
            )
        )
        return 2
    print(json.dumps(result, sort_keys=True))
    if args.command == "broker-prepare" and result["status"] == PREPARE_REJECTED:
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
