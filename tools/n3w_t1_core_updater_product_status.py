from __future__ import annotations

import os
import re
import subprocess
from collections.abc import Callable
from pathlib import Path
from typing import Any

import n3w_t1_core_updater_bootstrap as launcher
import n3w_t1_core_updater_startup_contract as ledger
import n3w_t1_core_updater_systemd as systemd
from n3w_t1_core_updater_common import UpdaterError
from n3w_t1_core_updater_ha_ipc import ha_image_version
from n3w_t1_core_updater_ha_usb_state import PREPARE_CAPACITY_FAILURES, U13A
from n3w_t1_core_updater_v2_common import COMPONENTS, IMAGE_PREFIXES, TERMINAL_TX_V2, UpdaterV2Error
from n3w_t1_core_updater_v2_state import V2StateStore

PRODUCT_STATUS_REQUEST_SCHEMA = "gh.n3w-t1-ota-status-request/1"
PRODUCT_STATUS_SCHEMA = "gh.n3w-t1-ota-status/1"
PRODUCT_STATUS_HISTORY_REQUEST_SCHEMA = "gh.n3w-t1-ota-status-request/2"
PRODUCT_STATUS_HISTORY_SCHEMA = "gh.n3w-t1-ota-status/2"
PRODUCT_STATUS_MEDIA_REQUEST_SCHEMA = "gh.n3w-t1-ota-status-request/3"
PRODUCT_STATUS_MEDIA_SCHEMA = "gh.n3w-t1-ota-status/3"
PRODUCT_STATUS_MOUNT_REQUEST_SCHEMA = "gh.n3w-t1-ota-status-request/4"
PRODUCT_STATUS_MOUNT_SCHEMA = "gh.n3w-t1-ota-status/4"
PRODUCT_STATUS_LATEST_REQUEST_SCHEMA = "gh.n3w-t1-ota-status-request/5"
PRODUCT_STATUS_LATEST_SCHEMA = "gh.n3w-t1-ota-status/5"
PRODUCT_STATUS_FULL_REQUEST_SCHEMA = "gh.n3w-t1-ota-status-request/6"
PRODUCT_STATUS_FULL_SCHEMA = "gh.n3w-t1-ota-status/6"
_COMPONENT_BY_LEDGER = {"legacy": "manager", "ha": "homeassistant", "broker": "broker"}
_IMAGE_TAG = re.compile(r"[a-zA-Z0-9_][a-zA-Z0-9_.-]{0,127}")


def _ledger_timestamp(record: dict[str, Any]) -> int | None:
    for field in ("updated_at_unix", "started_at_unix", "created_at_unix"):
        value = record.get(field)
        if type(value) is int and value > 0:
            return value
    return None


def _ha_media_state(record: dict[str, Any] | None) -> str:
    if record is None:
        return "NOT_REQUESTED"
    if record["status"] in TERMINAL_TX_V2:
        return "EJECT_NOT_VERIFIED"
    if record.get("failure_code") in PREPARE_CAPACITY_FAILURES:
        return "CAPACITY_BLOCKED"
    return "BINDING_RECORDED" if record["usb_capacity_verified"] else "AWAITING_BINDING"


def _ledger_projection(
    records: dict[str, dict[str, Any] | None], active_owner: str | None, *, full=False,
) -> tuple[str | None, str | None, dict[str, dict[str, Any]]]:
    current = {component: records[owner] for owner, component in _COMPONENT_BY_LEDGER.items()}
    active = _COMPONENT_BY_LEDGER.get(active_owner)
    v2 = records["v2"]
    if v2 is not None:
        component = v2.get("component")
        if component not in COMPONENTS:
            raise UpdaterV2Error("ota_v2_ledger_component_invalid")
        if active_owner == "v2":
            active = component
        if current[component] is None or active_owner == "v2" or (
            component == "manager" and active_owner != "legacy"
        ):
            current[component] = v2
    result = {}
    non_idle: list[tuple[str, dict[str, Any]]] = []
    for component, record in current.items():
        status = record["status"] if record is not None else "IDLE"
        if record is not None:
            non_idle.append((component, record))
        recovery_required = record is not None and record.get("recovery_required") is True
        if record is not None and (component == "manager" or record is v2):
            recovery_required = status not in TERMINAL_TX_V2
        media_state = "NOT_APPLICABLE"
        if component == "homeassistant":
            media_state = _ha_media_state(record) if record is records["ha"] else "UNKNOWN"
        result[component] = {
            "transaction_status": status,
            "phase": record["phase"] if record is not None else None,
            "recovery_required": recovery_required,
            "media_state": media_state,
        }
        if full:
            data = record or {}
            result[component]["transaction_id_sha256"] = data.get("transaction_id_sha256")
            if component == "broker":
                backup = data.get("broker_backup")
                report = data.get("last_acceptance_report")
                result[component].update(
                    backup_recorded=isinstance(backup, dict) and bool(backup.get("manifest_sha256")),
                    acceptance_verdict=report.get("verdict") if isinstance(report, dict) else None,
                )
            if component == "homeassistant":
                field = "target_image_ref" if data.get("phase") == U13A else "current_image_ref"
                result[component].update(installed_version=ha_image_version(data.get(field)),
                                         data_backup_verified=data.get("ha_data_backup_verified"))
    latest: str | None
    if active is not None:
        latest = active
    elif len(non_idle) == 1:
        latest = non_idle[0][0]
    elif len(non_idle) > 1:
        stamped = [(component, _ledger_timestamp(record)) for component, record in non_idle]
        if any(ts is None for _, ts in stamped):
            latest = None
        else:
            max_ts = max(ts for _, ts in stamped if ts is not None)
            winners = [component for component, ts in stamped if ts == max_ts]
            latest = winners[0] if len(winners) == 1 else None
    else:
        latest = None
    return active, latest, result


def _runtime_projection(component: str, images: list[str] | None) -> dict[str, Any]:
    if images is None or len(images) > 1:
        return {"running": None, "running_image_tag": None}
    if not images:
        return {"running": False, "running_image_tag": None}
    prefix = IMAGE_PREFIXES[component]
    reference = images[0]
    tag = reference.removeprefix(prefix) if reference.startswith(prefix) else ""
    return {"running": True, "running_image_tag": tag if _IMAGE_TAG.fullmatch(tag) else None}


def _ipc_health() -> str:
    try:
        keys = ("ActiveState", "SubState", "MainPID")
        proc = systemd.run_systemctl(
            ["show", "-p", keys[0], "-p", keys[1], "-p", keys[2], launcher.IPC_SERVICE], timeout_s=1,
        )
        if proc.returncode == 0:
            props = systemd.parse_systemctl_show_strict(proc.stdout, keys)
            if (props["ActiveState"], props["SubState"]) == ("active", "running") and int(props["MainPID"]) > 0:
                return "RUNNING"
            return "NOT_RUNNING"
    except (ledger.BootstrapError, OSError, ValueError, subprocess.SubprocessError):
        pass
    return "UNKNOWN"


def _snapshot(store):
    fd = launcher._private_directory(store.root)
    try:
        record = launcher._required_activation(fd)
        installed = launcher._validated_installation(fd, record)
        receipt = ledger.read_volatile(store.root, "handoff")
        pending = ledger.pending_handoff(store.root)
        return record, installed, receipt, pending, store.read_intent_journal()["offers"]
    finally:
        os.close(fd)


def read_updater_status(store: V2StateStore, transaction_id: str | None = None) -> dict:
    """Use the issuer's association and the controller's terminal evidence, never unit exit success."""
    result = {
        "accepted": None, "highest_accepted_version": None, "logical_state": "UNKNOWN",
        "read_only": True, "service_health": _ipc_health(), "transaction_id": transaction_id,
        "target_version": None, "outcome": "OUTCOME_UNKNOWN",
    }
    try:
        snapshot = _snapshot(store)
        record, installed, receipt, pending, offers = snapshot
        slot = ledger.Slot.read(record["accepted"])
        launcher._verified_pyz(store.releases_root or ledger.RELEASES_ROOT, slot)
        if snapshot != _snapshot(store):
            return result
    except (ledger.BootstrapError, UpdaterV2Error, OSError, ValueError, TypeError, RecursionError):
        return result

    trial = record["trial"]
    water = installed["highest_accepted_version"]
    read_only = receipt != ledger.credential(record) if trial else pending is not None
    result.update(accepted=record["accepted"], highest_accepted_version=water,
                  logical_state=ledger.derive_logical_state(record), read_only=read_only)
    if read_only:
        result["outcome"] = "NEEDS_RECOVERY"
    if trial:
        if transaction_id in (None, trial["transaction_id"]):
            result.update(transaction_id=trial["transaction_id"], target_version=trial["candidate"]["version"])
        return result

    entries = (entry for key, entry in offers.items() if key.startswith("updater:")
               and transaction_id in (None, entry["transaction"]))
    entry = max(entries, key=lambda e: ledger._version(e["target"]["version"]), default=None)
    if not entry:
        return result
    target = entry["target"]
    result.update(transaction_id=entry["transaction"], target_version=target["version"])
    if entry["state"] != "ISSUED":
        result["outcome"] = "NEEDS_RECOVERY"
        return result
    if (read_only or water != target["version"]
            or record["consumed_authorizations"][-1:] != [entry["authorization_sha256"]]):
        return result
    # Without a trial the validated I slot must equal A.accepted, including its SHA.
    if record["accepted"] == target and receipt is None:
        result["outcome"] = "COMMITTED"
    elif record["accepted"] == entry["predecessor"]:
        identity = ledger.binding({"accepted": record["accepted"], "trial": {
            "transaction_id": entry["transaction"], "boot_sha256": entry["boot_sha256"],
            "candidate": target, "manifest_sha256": entry["digest"],
            "authorization_sha256": entry["authorization_sha256"],
        }})
        if receipt == "rolled " + identity:
            result.update(outcome="ROLLED_BACK", message="升级失败且已回滚旧版")
    return result


def read_product_status(
    store: V2StateStore, read_running_images: Callable[[], dict[str, list[str]]],
    *, include_history: bool = False,
    observe_bound_media: Callable[[str, Path], str] | None = None,
    observe_bound_mounts: Callable[[str, Path], tuple[str, str]] | None = None,
    include_latest: bool = False, include_updater: bool | None = None,
) -> dict[str, Any]:
    """Project public state without a writer lock, service actions or acceptance probes."""
    include_media = observe_bound_media is not None or observe_bound_mounts is not None
    if include_updater is None:
        include_updater = not (include_media or include_history or include_latest)
    if include_updater:
        include_media = False
        observe_bound_mounts = None
    include_history = include_history or include_media
    media_presence = "UNKNOWN"
    mount_observation = "UNKNOWN"
    latest: str | None = None
    try:
        before = store.read_transaction_snapshot()
        active, latest, components = _ledger_projection(*before, full=include_updater)
    except (UpdaterV2Error, OSError, TypeError, ValueError):
        before = None

    try:
        images = read_running_images()
    except (UpdaterError, OSError, ValueError, subprocess.SubprocessError):
        images = {}

    if include_media and before is not None and components["homeassistant"]["media_state"] != "UNKNOWN":
        ha = before[0]["ha"]
        uuid = ha.get("usb_filesystem_uuid") if ha is not None else None
        if uuid is None:
            media_presence = "NOT_BOUND"
            mount_observation = "NOT_BOUND"
        else:
            try:
                if observe_bound_mounts is not None:
                    observation, mounts = observe_bound_mounts(uuid, store.root)
                    if observation == "OBSERVED" and mounts in ("MOUNT_SEEN", "NO_MOUNT_SEEN"):
                        mount_observation = mounts
                else:
                    assert observe_bound_media is not None
                    observation = observe_bound_media(uuid, store.root)
                if observation in ("OBSERVED", "NOT_OBSERVED"):
                    media_presence = observation
            except (UpdaterV2Error, OSError, TypeError, ValueError, RecursionError, subprocess.SubprocessError):
                pass

    history = {}
    if include_history:
        try:
            history = store.read_terminal_history()
        except (UpdaterV2Error, OSError):
            pass

    try:
        if before is None or before != store.read_transaction_snapshot():
            raise UpdaterV2Error("ota_transaction_snapshot_unavailable")
        available = True
    except (UpdaterV2Error, OSError, TypeError, ValueError):
        active = None
        latest = None
        available = False
        media_presence = "UNKNOWN"
        mount_observation = "UNKNOWN"
        components = {
            component: {
                "transaction_status": "UNKNOWN",
                "phase": None,
                "recovery_required": None,
                "media_state": "UNKNOWN" if component == "homeassistant" else "NOT_APPLICABLE",
            }
            for component in COMPONENTS
        }

    for component, status in components.items():
        status.update(_runtime_projection(component, images.get(component)))
        if include_history:
            terminal = history.get(component)
            status["archive_state_available"] = component in history
            status["archived_terminal"] = (
                {"transaction_status": terminal[0], "phase": terminal[1]} if terminal else None
            )
        if include_media:
            status["bound_media_presence"] = media_presence if component == "homeassistant" else "NOT_APPLICABLE"
        if observe_bound_mounts is not None:
            status["bound_media_mounts"] = mount_observation if component == "homeassistant" else "NOT_APPLICABLE"
    schema = PRODUCT_STATUS_HISTORY_SCHEMA if include_history else PRODUCT_STATUS_SCHEMA
    if include_latest:
        schema = PRODUCT_STATUS_LATEST_SCHEMA
    elif observe_bound_mounts is not None:
        schema = PRODUCT_STATUS_MOUNT_SCHEMA
    elif include_media:
        schema = PRODUCT_STATUS_MEDIA_SCHEMA
    payload: dict[str, Any] = {
        "schema": schema,
        "transaction_state_available": available,
        "active_component": active,
        "components": components,
    }
    if include_latest:
        payload["latest_component"] = latest if available else None
    if include_updater:
        payload["schema"] = PRODUCT_STATUS_FULL_SCHEMA
        ha = components["homeassistant"]
        ha.pop("media_state", None)
        ha.update(read_only=True, image_update_allowed=False)
        if not ha.get("installed_version"):
            ha["installed_version"] = ha_image_version(IMAGE_PREFIXES["homeassistant"] + (ha["running_image_tag"] or ""))
        ha.setdefault("data_backup_verified", None)
        for state in components.values():
            state["service_health"] = {True: "RUNNING", False: "NOT_RUNNING", None: "UNKNOWN"}[state["running"]]
        updater = components["updater"] = read_updater_status(store)
        if updater["logical_state"] in (ledger.STATE_PENDING_TRIAL, ledger.STATE_TRIAL_AWAITING_DECISION):
            payload["active_component"] = "updater"
    return payload
