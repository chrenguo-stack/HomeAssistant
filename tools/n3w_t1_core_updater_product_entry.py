from __future__ import annotations

import argparse
import json
import os
import subprocess
from pathlib import Path
from typing import Any, Sequence

from n3w_t1_core_updater_broker import BrokerOtaEngine
from n3w_t1_core_updater_broker_state import PREPARE_REJECTED, BrokerStateStore
from n3w_t1_core_updater_common import UpdaterError
from n3w_t1_core_updater_ha_ipc import (
    APPROVED_MANIFEST, IPC_SOCKET, RELEASE_PIN, HaUsbIpcExecutor, LocalApprovedHaRelease,
)
from n3w_t1_core_updater_ha_mounted_media import observe_bound_usb_mounts
from n3w_t1_core_updater_ha_recovery_startup import LocalHaPredecessorRuntime
from n3w_t1_core_updater_ha_usb_state import HaUsbStateStore
from n3w_t1_core_updater_product_status import read_product_status
from n3w_t1_core_updater_release_contract import LocalComponentInstall
from n3w_t1_core_updater_v2 import MultiComponentCoreUpdater
from n3w_t1_core_updater_v2_common import (
    APPLY_CONFIRMATION_V2, COMPONENTS, SHA256, ComponentTarget, UpgradeBaseline, UpdaterV2Error, canonical, sha256_bytes,
)
from n3w_t1_core_updater_v2_state import V2StateStore

PRODUCT_ACTION_SCHEMA = "gh.n3w-t1-ota-product-action/1"


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="ha-recovery.pyz product-update")
    components = parser.add_subparsers(dest="component", required=True)
    for component in COMPONENTS:
        actions = components.add_parser(component).add_subparsers(dest="action", required=True)
        actions.add_parser("status")
        if component == "homeassistant":
            eject = actions.add_parser("eject")
            eject.add_argument("--transaction-id", required=True)
            eject.add_argument("--confirmation", required=True)
        for action in ("check", "prepare", "install"):
            command = actions.add_parser(action)
            if component == "homeassistant":
                command.add_argument("--release-id", required=True)
            elif component == "manager" or action != "install":
                command.add_argument("--target-manifest", type=Path, required=True)
                command.add_argument("--baseline-manifest", type=Path, required=True)
            if action == "install":
                command.add_argument("--confirmation", required=True)
                if component != "homeassistant":
                    command.add_argument("--authorization-id", required=True)
                if component == "broker":
                    command.add_argument("--transaction-id", required=True)
                elif component == "manager":
                    command.add_argument("--release-id", required=True)
    return parser


def _ha_action(args: argparse.Namespace, store: V2StateStore, host: LocalHaPredecessorRuntime) -> dict[str, Any]:
    resolver = LocalApprovedHaRelease(
        store.root / RELEASE_PIN, IPC_SOCKET.with_name(APPROVED_MANIFEST),
        lambda: host._runtime("homeassistant"), require_signed=True,
    )
    executor = HaUsbIpcExecutor(store=HaUsbStateStore(store.root), admission_resolver=resolver)
    if args.action == "check":
        candidate = executor.check_release(args.release_id)
        return {"status": "SIGNED_CANDIDATE_PIN_VERIFIED", "current_image": candidate.current_image_ref,
                "target_image": candidate.target_image_ref, "usb_required": True}
    if args.action == "install" and args.confirmation != APPLY_CONFIRMATION_V2:
        raise UpdaterV2Error("apply_confirmation_missing")
    result = executor.submit(args.action.upper(), args.release_id)
    return {"status": "INTENT_ACCEPTED", "phase": result["phase"], "usb_required": True}


def _broker_result(result: dict[str, Any]) -> dict[str, Any]:
    return {key: result[key] for key in ("status", "phase", "transaction_id_sha256", "error_code")}


def _run(args: argparse.Namespace, store: V2StateStore, host: LocalHaPredecessorRuntime) -> dict[str, Any]:
    component, action = args.component, args.action
    if action == "status":
        status = read_product_status(store, host.running_component_images, observe_bound_mounts=observe_bound_usb_mounts)
        from n3w_t1_core_updater_ha_eject import read_eject_state
        if component == "homeassistant":
            eject_state = read_eject_state(store)
            status["components"][component]["usb_eject_state"] = eject_state
            if eject_state == "SAFE_TO_REMOVE":
                status["components"][component]["media_state"] = eject_state
        return {"status": "OBSERVATION", "active_component": status["active_component"],
                "transaction_state_available": status["transaction_state_available"],
                "state": status["components"][component]}
    if component == "homeassistant":
        if action == "eject":
            from n3w_t1_core_updater_ha_eject import eject_bound_disk
            return {"status": eject_bound_disk(store, args.transaction_id, args.confirmation)}
        return _ha_action(args, store, host)

    if component == "broker":
        broker = BrokerOtaEngine(host=host, store=BrokerStateStore(store.root))
        if action == "install":
            if SHA256.fullmatch(args.transaction_id) is None:
                raise UpdaterV2Error("broker_install_transaction_id_invalid")
            return _broker_result(broker.install(
                authorization_id=args.authorization_id, confirmation=args.confirmation,
                expected_transaction_id=args.transaction_id,
            ))

    target = ComponentTarget.load(args.target_manifest)
    if target.component != component:
        raise UpdaterV2Error("product_update_component_mismatch")
    baseline = UpgradeBaseline.load(args.baseline_manifest)
    archive = store.root / "signed-releases" / component / "archive.tar"

    if component == "broker":
        if action == "prepare":
            return _broker_result(broker.prepare(target, baseline, archive))
        release_id = broker.check_candidate(target, baseline, archive)
        return {"status": "SIGNED_CANDIDATE_VERIFIED", "release_id": release_id,
                "current_image": target.expected_predecessor_image_ref, "target_image": target.target_image_ref}

    manager = MultiComponentCoreUpdater(host, store)
    if action == "install":
        if SHA256.fullmatch(args.release_id) is None:
            raise UpdaterV2Error("manager_install_release_id_invalid")
        result = manager.apply(
            target, baseline, archive, authorization_id=args.authorization_id,
            confirmation=args.confirmation, expected_release_id=args.release_id,
        )
        return {"status": result["status"], "transaction_status": result.get("transaction_status")}

    plan = manager.plan(target, baseline, archive)
    admission = LocalComponentInstall.read(store.root, target, sha256_bytes(canonical(baseline.public())), host.inspect_v2())
    release = admission.verify_prepare(
        target, archive,
        lambda size: plan["target_image_prestate"] == "PRESENT_AND_EXACT" or host.image_storage_available_bytes() >= size,
    )
    return {
        "status": "SIGNED_CANDIDATE_VERIFIED" if action == "check" else "LOCAL_PREPARATION_VERIFIED",
        "release_id": release.pin.release_id, "current_image": plan["current"]["image"],
        "target_image": target.target_image_ref,
    }


def cli(argv: Sequence[str]) -> int:
    parser = _parser()
    args = parser.parse_args(argv)
    if os.geteuid() != 0:
        parser.error("this command requires root")
    try:
        result = _run(args, V2StateStore(), LocalHaPredecessorRuntime())
    except (UpdaterError, UpdaterV2Error, OSError, ValueError, subprocess.SubprocessError) as error:
        reason = str(error) if isinstance(error, (UpdaterError, UpdaterV2Error)) else ""
        if not reason or len(reason) > 160 or any(character in reason for character in ("/", "\\", "@", "\n")):
            reason = type(error).__name__
        result = {"status": "STOP", "reason": reason}
    print(json.dumps({"schema": PRODUCT_ACTION_SCHEMA, "component": args.component, "action": args.action, **result},
                     sort_keys=True))
    return 2 if result["status"] in {"STOP", PREPARE_REJECTED} else 0
