from __future__ import annotations

import argparse
import json
import os
import subprocess
from pathlib import Path
from typing import Any, Sequence

import n3w_t1_core_updater_ha_ipc as ha_ipc
from n3w_t1_core_updater_broker import BrokerOtaEngine
from n3w_t1_core_updater_broker_state import PREPARE_REJECTED, BrokerStateStore
from n3w_t1_core_updater_common import UpdaterError
from n3w_t1_core_updater_ha_ipc import (
    APPROVED_MANIFEST,
    IPC_SERVICE_UNIT,
    IPC_SOCKET,
    RELEASE_PIN,
    HaUsbIpcExecutor,
    LocalApprovedHaRelease,
)
from n3w_t1_core_updater_ha_mounted_media import observe_bound_usb_mounts, observe_bound_usb_presence
from n3w_t1_core_updater_ha_recovery_startup import LocalHaPredecessorRuntime
from n3w_t1_core_updater_ha_usb_state import HaUsbStateStore
from n3w_t1_core_updater_host import LocalHost
from n3w_t1_core_updater_product_status import (
    PRODUCT_STATUS_HISTORY_REQUEST_SCHEMA,
    PRODUCT_STATUS_LATEST_REQUEST_SCHEMA,
    PRODUCT_STATUS_MEDIA_REQUEST_SCHEMA,
    PRODUCT_STATUS_MOUNT_REQUEST_SCHEMA,
    PRODUCT_STATUS_REQUEST_SCHEMA,
    PRODUCT_STATUS_FULL_REQUEST_SCHEMA,
    read_product_status as project_status,
)
from n3w_t1_core_updater_release_contract import LocalComponentInstall
from n3w_t1_core_updater_v2 import MultiComponentCoreUpdater
from n3w_t1_core_updater_v2_common import (
    APPLY_CONFIRMATION_V2,
    COMPONENTS,
    SHA256,
    UpdaterV2Error,
    UpgradeBaseline,
    canonical,
    sha256_bytes,
)
from n3w_t1_core_updater_v2_state import V2StateStore

PRODUCT_ACTION_SCHEMA = "gh.n3w-t1-ota-product-action/1"


def read_product_status(*args, **kwargs):
    # Fixed launcher probes require the exact legacy three-component schema.
    return project_status(*args, **kwargs, include_updater=False)


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(allow_abbrev=False, prog="ha-recovery.pyz product-update")
    components = parser.add_subparsers(dest="component", required=True)
    updater = components.add_parser("updater", allow_abbrev=False).add_subparsers(dest="action", required=True)
    updater.add_parser("status", allow_abbrev=False).add_argument("--transaction-id")
    updater.add_parser("check", allow_abbrev=False)
    upgrade = updater.add_parser("upgrade", allow_abbrev=False)
    for flag in ("--request-id", "--target-version", "--manifest-sha256"):
        upgrade.add_argument(flag, required=True)
    for component in COMPONENTS:
        component_parser = components.add_parser(component, allow_abbrev=False)
        if component == "homeassistant":
            component_parser.description = "Read-only. Image upgrades and media ejection are disabled."
        actions = component_parser.add_subparsers(dest="action", required=True)
        actions.add_parser("status", allow_abbrev=False)
        if component == "homeassistant":
            eject = actions.add_parser("eject", allow_abbrev=False)
            eject.add_argument("--transaction-id", required=True)
            eject.add_argument("--confirmation", required=True)
        for action in ("check", "prepare", "install"):
            command = actions.add_parser(action, allow_abbrev=False)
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
    ha_ipc.require_ha_writes()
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


def _load_target(path: Path):
    from n3w_t1_core_updater_product_intent import business_target
    from n3w_t1_core_updater_v2_state import reject_duplicate_fields

    if path.is_symlink() or not path.is_file():
        raise UpdaterV2Error("target_manifest_invalid")
    return business_target(json.loads(path.read_bytes(), object_pairs_hook=reject_duplicate_fields))


def _require_business_review(store, component, target=None):
    from n3w_t1_core_updater_product_intent import business_target, require_image_only_review

    if target is None:
        prepared = store.read_broker_guard()
        if prepared is None:
            raise UpdaterV2Error("product_intent_broker_preparation_changed")
        target = business_target(prepared["target"])
    require_image_only_review(store.root / "signed-releases" / component, target)


def _run(args: argparse.Namespace, store: V2StateStore, host: LocalHaPredecessorRuntime) -> dict[str, Any]:
    component, action = args.component, args.action
    if component == "updater":
        from n3w_t1_core_updater_product_intent import REQUEST_SCHEMA, ProductIntents

        request = {"schema": REQUEST_SCHEMA, "component": component}
        if action == "status":
            request.update(operation="status", transaction_id=args.transaction_id)
        elif action == "check":
            request.update(operation="offers")
        else:
            request.update(operation="submit", action="UPGRADE", request_id=args.request_id,
                           target_version=args.target_version, manifest_sha256=args.manifest_sha256)
        result = ProductIntents(store).handle(request)
        return {"status": "OBSERVATION" if action in ("status", "check") else "INTENT_ACCEPTED", "state": result}
    if action == "status":
        status = project_status(store, host.running_component_images)
        return {"status": "OBSERVATION", "active_component": status["active_component"],
                "transaction_state_available": status["transaction_state_available"],
                "state": status["components"][component]}
    if component == "homeassistant":
        return _ha_action(args, store, host)

    if component == "broker":
        broker = BrokerOtaEngine(host=host, store=BrokerStateStore(store.root))
        if action == "install":
            if SHA256.fullmatch(args.transaction_id) is None:
                raise UpdaterV2Error("broker_install_transaction_id_invalid")
            _require_business_review(store, component)
            return _broker_result(broker.install(
                authorization_id=args.authorization_id, confirmation=args.confirmation,
                expected_transaction_id=args.transaction_id,
            ))

    target = _load_target(args.target_manifest)
    if target.component != component:
        raise UpdaterV2Error("product_update_component_mismatch")
    _require_business_review(store, component, target)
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
    if {"--help", "-h"}.intersection(argv) and (
        argv[-1] not in ("--help", "-h") or len(argv) > 3 or any(arg.startswith("-") for arg in argv[:-1])
    ):
        parser.error("unexpected product arguments")
    if len(argv) >= 2 and argv[0] == "homeassistant" and argv[1] in ("prepare", "install", "eject", "check") and not (
        {"-h", "--help"}.intersection(argv)
    ):
        try:
            ha_ipc.require_ha_writes()
        except UpdaterV2Error as error:
            print(json.dumps({"schema": PRODUCT_ACTION_SCHEMA, "status": "STOP", "reason": str(error)}))
            return 2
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


def reconcile(root: Path, runtime: LocalHaPredecessorRuntime) -> None:
    from n3w_t1_core_updater_product_intent import ProductIntents

    ProductIntents(V2StateStore(root)).reconcile_committed_ha(runtime)


def dispatch(store: V2StateStore, host: LocalHost) -> str:
    from n3w_t1_core_updater_product_intent import ProductIntents

    return ProductIntents(store).dispatch(host)


def handle_ipc(executor: HaUsbIpcExecutor, document: dict) -> bytes | None:
    schema = document.get("schema")
    from n3w_t1_core_updater_product_intent import REQUEST_SCHEMA as PRODUCT_INTENT_REQUEST_SCHEMA
    from n3w_t1_core_updater_product_intent import ProductIntents
    if document.get("operation") == "submit" and (
        document.get("component") == "homeassistant" or
        schema == ha_ipc.REQUEST_SCHEMA and set(document) == {"schema", "operation", "action", "target_release_id"}
        and document.get("action") in ("PREPARE", "INSTALL", "EJECT")
    ):
        ha_ipc.require_ha_writes()
    if schema == PRODUCT_INTENT_REQUEST_SCHEMA:
        from n3w_t1_core_updater_bootstrap import verify_official_ipc_instance_outside_lock
        from n3w_t1_core_updater_startup_contract import ACTIVATION_RECORD, BootstrapError

        identity = None
        if (
            document.get("operation") != "status"
            and os.environ.get("LISTEN_PID") == str(os.getpid())
            and os.environ.get("LISTEN_FDS") == "1"
            and (
                bool(os.environ.get("INVOCATION_ID"))
                or os.path.lexists(executor.store.root / ACTIVATION_RECORD)
            )
        ):
            try:
                identity = verify_official_ipc_instance_outside_lock(
                    ipc_unit=IPC_SERVICE_UNIT,
                    ipc_socket=IPC_SOCKET,
                    require_cgroup=True,
                )
            except BootstrapError as error:
                raise UpdaterV2Error(str(error)) from error
        result = ProductIntents(V2StateStore(executor.store.root), ipc_identity=identity).handle(document)
        # Existing Manager /1 accepts exactly schema + accepted. Lookup by offer_id returns the transaction.
        if document.get("operation") == "submit" and document.get("component") in ("manager", "broker"):
            result.pop("transaction_id", None)
        return json.dumps(result, sort_keys=True, separators=(",", ":")).encode("utf-8") + b"\n"
    if schema in (
        PRODUCT_STATUS_REQUEST_SCHEMA, PRODUCT_STATUS_HISTORY_REQUEST_SCHEMA,
        PRODUCT_STATUS_MEDIA_REQUEST_SCHEMA, PRODUCT_STATUS_MOUNT_REQUEST_SCHEMA,
        PRODUCT_STATUS_LATEST_REQUEST_SCHEMA, PRODUCT_STATUS_FULL_REQUEST_SCHEMA,
    ):
        if document != {"schema": schema, "operation": "status"}:
            raise UpdaterV2Error("ha_ota_ipc_request_fields_invalid")
        with_latest = schema == PRODUCT_STATUS_LATEST_REQUEST_SCHEMA
        status = project_status(
            V2StateStore(executor.store.root), LocalHost().running_component_images,
            include_updater=schema == PRODUCT_STATUS_FULL_REQUEST_SCHEMA,
            include_history=schema == PRODUCT_STATUS_HISTORY_REQUEST_SCHEMA,
            observe_bound_media=observe_bound_usb_presence if schema == PRODUCT_STATUS_MEDIA_REQUEST_SCHEMA else None,
            observe_bound_mounts=(
                observe_bound_usb_mounts
                if schema in (PRODUCT_STATUS_MOUNT_REQUEST_SCHEMA, PRODUCT_STATUS_LATEST_REQUEST_SCHEMA)
                else None
            ),
            include_latest=with_latest,
        )
        return json.dumps(status, sort_keys=True, separators=(",", ":")).encode("utf-8") + b"\n"
    return None
