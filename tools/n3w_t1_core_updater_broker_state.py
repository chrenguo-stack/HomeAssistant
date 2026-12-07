from __future__ import annotations

import copy
import json
import os
import re
import stat
import tempfile
import time
from pathlib import Path
from typing import Any

from n3w_t1_core_updater_common import IMAGE_ID
from n3w_t1_core_updater_ha_acceptance import MONITORING_METHODS
from n3w_t1_core_updater_v2_common import (
    IMAGE_PREFIXES,
    SHA256,
    UpdaterV2Error,
    canonical,
    sha256_bytes,
)
from n3w_t1_core_updater_v2_state import STATE_ROOT_V2, V2StateStore


BROKER_TX_SCHEMA = "gh.n3w-t1-core-updater-broker-transaction/1"
BROKER_ACTIVE_FILE = "broker-upgrade.json"
PREPARE_REJECTED = "PREPARE_REJECTED"
BROKER_TERMINAL_STATUSES = frozenset({"COMMITTED", "ROLLED_BACK", PREPARE_REJECTED})
BROKER_STATUSES = BROKER_TERMINAL_STATUSES | {"ACTIVE", "RECOVERING"}

B0 = "B0_DISCOVERED"
B1 = "B1_PREPARE_REQUESTED"
B2 = "B2_TARGET_STAGING_VERIFYING"
B2R = "B2R_PREPARE_REJECTED"
B3 = "B3_READY_TO_INSTALL"
B4 = "B4_INSTALL_REVALIDATING"
B5 = "B5_BROKER_QUIESCED_DATA_BACKUP"
B6 = "B6_TARGET_BINDING_PUBLISHED"
B7 = "B7_TARGET_STARTED"
B8 = "B8_TARGET_ACCEPTANCE"
B9 = "B9_ROLLING_BACK"
B10A = "B10A_COMMITTED"
B10B = "B10B_ROLLED_BACK"

PHASES = (B0, B1, B2, B2R, B3, B4, B5, B6, B7, B8, B9, B10A, B10B)
PRE_STOP_PHASES = frozenset({B0, B1, B2, B3, B4})
PRE_TARGET_WRITE_STOPPED_PHASES = frozenset({B5, B6})
TARGET_WRITES_POSSIBLE_PHASES = frozenset({B7, B8, B9})
BOOT_GUARD_PHASES = frozenset({B5, B6, B7, B8, B9})
CERT_LIFECYCLE_BLOCK_PHASES = frozenset({B4, B5, B6, B7, B8, B9})

STARTING_PREDECESSOR = "STARTING_PREDECESSOR"
VERIFYING_PREDECESSOR = "VERIFYING_PREDECESSOR"
PREDECESSOR_RECOVERY_STEPS = frozenset({STARTING_PREDECESSOR, VERIFYING_PREDECESSOR})

CAPACITY_OPERATIONS = frozenset({"target_image_load", "broker_data_backup"})

_ALLOWED_TRANSITIONS: dict[str, frozenset[str]] = {
    B0: frozenset({B1}),
    B1: frozenset({B2, B2R}),
    B2: frozenset({B3, B2R}),
    B2R: frozenset(),
    B3: frozenset({B2R, B4, B10B}),
    B4: frozenset({B3, B5, B9}),
    B5: frozenset({B6, B9, B10B}),
    B6: frozenset({B7, B9, B10B}),
    B7: frozenset({B8, B9}),
    B8: frozenset({B10A, B9}),
    B9: frozenset({B10B}),
    B10A: frozenset(),
    B10B: frozenset(),
}

_FORBIDDEN_KEY_FRAGMENTS = (
    "password",
    "secret",
    "private_key",
    "token",
)


def _check_no_secrets(value: Any, path: str = "") -> None:
    if isinstance(value, dict):
        for key, item in value.items():
            lowered = str(key).lower()
            if any(fragment in lowered for fragment in _FORBIDDEN_KEY_FRAGMENTS):
                raise UpdaterV2Error(f"broker_tx_forbidden_key:{key}")
            _check_no_secrets(item, f"{path}.{key}")
    elif isinstance(value, list):
        for index, item in enumerate(value):
            _check_no_secrets(item, f"{path}[{index}]")


def _is_sha256(value: Any) -> bool:
    return isinstance(value, str) and SHA256.fullmatch(value) is not None


def broker_install_accepted(document: dict[str, Any]) -> bool:
    return (
        document["authorization_claimed"] is True
        and document["authorization_consumed"] is True
        and _is_sha256(document.get("authorization_id_sha256"))
    )


def _is_nonneg_int(value: Any) -> bool:
    return type(value) is int and value >= 0


def validate_capacity_event(event: Any) -> dict[str, Any]:
    if not isinstance(event, dict):
        raise UpdaterV2Error("broker_capacity_event_invalid")
    required_keys = {
        "operation",
        "required_bytes",
        "available_bytes_before",
        "capacity_pass",
        "actual_written_bytes",
        "available_bytes_after",
    }
    if not required_keys.issubset(event):
        raise UpdaterV2Error("broker_capacity_event_keys_invalid")
    if event["operation"] not in CAPACITY_OPERATIONS:
        raise UpdaterV2Error("broker_capacity_operation_invalid")
    if not _is_nonneg_int(event["required_bytes"]) or not _is_nonneg_int(
        event["available_bytes_before"]
    ):
        raise UpdaterV2Error("broker_capacity_bytes_invalid")
    if type(event["capacity_pass"]) is not bool:
        raise UpdaterV2Error("broker_capacity_pass_invalid")
    if event["actual_written_bytes"] is not None and not _is_nonneg_int(
        event["actual_written_bytes"]
    ):
        raise UpdaterV2Error("broker_capacity_written_bytes_invalid")
    if event["available_bytes_after"] is not None and not _is_nonneg_int(
        event["available_bytes_after"]
    ):
        raise UpdaterV2Error("broker_capacity_after_bytes_invalid")
    return copy.deepcopy(event)


def record_capacity_event(
    document: dict[str, Any],
    *,
    operation: str,
    required_bytes: int,
    available_bytes_before: int,
    capacity_pass: bool,
    actual_written_bytes: int | None = None,
    available_bytes_after: int | None = None,
) -> dict[str, Any]:
    event = validate_capacity_event(
        {
            "operation": operation,
            "required_bytes": required_bytes,
            "available_bytes_before": available_bytes_before,
            "capacity_pass": capacity_pass,
            "actual_written_bytes": actual_written_bytes,
            "available_bytes_after": available_bytes_after,
            "recorded_at_unix": int(time.time()),
        }
    )
    events = document.setdefault("capacity_events", [])
    if not isinstance(events, list):
        raise UpdaterV2Error("broker_capacity_events_invalid")
    events.append(event)
    return event


def validate_broker_transaction(document: Any) -> dict[str, Any]:
    if not isinstance(document, dict):
        raise UpdaterV2Error("broker_tx_invalid")
    _check_no_secrets(document)
    if document.get("schema") != BROKER_TX_SCHEMA:
        raise UpdaterV2Error("broker_tx_schema_invalid")
    if document.get("component") != "broker":
        raise UpdaterV2Error("broker_tx_component_invalid")
    if not _is_sha256(document.get("transaction_id_sha256")):
        raise UpdaterV2Error("broker_tx_id_invalid")
    status = document.get("status")
    phase = document.get("phase")
    if status not in BROKER_STATUSES or phase not in PHASES:
        raise UpdaterV2Error("broker_tx_status_or_phase_invalid")
    if phase == B10A and status != "COMMITTED":
        raise UpdaterV2Error("broker_tx_committed_status_mismatch")
    if phase == B10B and status != "ROLLED_BACK":
        raise UpdaterV2Error("broker_tx_rolled_back_status_mismatch")
    if (phase == B2R) != (status == PREPARE_REJECTED):
        raise UpdaterV2Error("broker_tx_prepare_rejected_status_mismatch")
    if status in BROKER_TERMINAL_STATUSES and document.get("recovery_required") is not False:
        raise UpdaterV2Error("broker_tx_terminal_recovery_required_invalid")
    if status in BROKER_TERMINAL_STATUSES and phase not in {B2R, B10A, B10B}:
        raise UpdaterV2Error("broker_tx_terminal_phase_invalid")
    if status == PREPARE_REJECTED and (
        document.get("authorization_claimed") is not False
        or document.get("authorization_consumed") is not False
        or document.get("authorization_id_sha256") is not None
        or document.get("target_writes_possible") is not False
        or document.get("broker_backup") is not None
        or document.get("broker_data_restore") is not None
        or document.get("committed_at_unix") is not None
        or document.get("rolled_back_at_unix") is not None
        or not _is_nonneg_int(document.get("prepare_rejected_at_unix"))
        or not isinstance(document.get("failure_code"), str)
        or len(document["failure_code"]) > 200
        or re.fullmatch(r"[a-z0-9_]+(?::[a-z0-9_]+)*", document["failure_code"]) is None
    ):
        raise UpdaterV2Error("broker_prepare_rejected_record_invalid")

    predecessor = document.get("predecessor_image")
    target = document.get("target_image")
    prefix = IMAGE_PREFIXES["broker"]
    if (
        not isinstance(predecessor, str)
        or not predecessor.startswith(prefix)
        or not isinstance(target, str)
        or not target.startswith(prefix)
        or predecessor == target
    ):
        raise UpdaterV2Error("broker_tx_images_invalid")
    pred_id = document.get("predecessor_image_id")
    if not isinstance(pred_id, str) or IMAGE_ID.fullmatch(pred_id) is None:
        raise UpdaterV2Error("broker_tx_predecessor_image_id_invalid")

    if type(document.get("target_writes_possible")) is not bool:
        raise UpdaterV2Error("broker_tx_target_writes_possible_invalid")
    if type(document.get("authorization_claimed")) is not bool:
        raise UpdaterV2Error("broker_tx_authorization_claimed_invalid")
    if type(document.get("authorization_consumed")) is not bool:
        raise UpdaterV2Error("broker_tx_authorization_consumed_invalid")
    if type(document.get("recovery_required")) is not bool:
        raise UpdaterV2Error("broker_tx_recovery_required_invalid")
    if (
        "predecessor_binding_mode" in document
        and document["predecessor_binding_mode"] not in {"dynamic", "legacy_static"}
    ):
        raise UpdaterV2Error("broker_tx_predecessor_binding_mode_invalid")

    if (
        not _is_nonneg_int(document.get("acceptance_attempts"))
        or not _is_nonneg_int(document.get("max_acceptance_attempts"))
        or document["max_acceptance_attempts"] == 0
        or document["acceptance_attempts"] > document["max_acceptance_attempts"]
        or not _is_nonneg_int(document.get("acceptance_next_attempt_at_unix", 0))
    ):
        raise UpdaterV2Error("broker_tx_acceptance_budget_invalid")

    if "monitoring_baseline" in document:
        monitoring = document["monitoring_baseline"]
        if (
            not isinstance(monitoring, dict)
            or set(monitoring) != {"method", "sha256"}
            or monitoring["method"] not in MONITORING_METHODS
            or not _is_sha256(monitoring["sha256"])
            or phase in {B0, B1, B2, B2R, B3}
            or not broker_install_accepted(document)
        ):
            raise UpdaterV2Error("broker_tx_monitoring_baseline_invalid")

    if "predecessor_start_boot" in document and not _is_sha256(document["predecessor_start_boot"]):
        raise UpdaterV2Error("broker_tx_predecessor_start_boot_invalid")
    if "predecessor_application_retry_boot" in document and (
        phase not in {B9, B10B} or not _is_sha256(document["predecessor_application_retry_boot"])
    ):
        raise UpdaterV2Error("broker_tx_predecessor_application_retry_boot_invalid")
    if (
        "predecessor_monitoring_sha256" in document
        and (phase != B10B or not _is_sha256(document["predecessor_monitoring_sha256"]))
    ):
        raise UpdaterV2Error("broker_tx_predecessor_monitoring_invalid")
    if "predecessor_monitoring_method" in document and (
        document["predecessor_monitoring_method"] not in MONITORING_METHODS
        or not _is_sha256(document.get("predecessor_monitoring_sha256"))
    ):
        raise UpdaterV2Error("broker_tx_predecessor_monitoring_invalid")
    if "predecessor_health" in document:
        health = document["predecessor_health"]
        if (
            not isinstance(health, dict)
            or set(health) != {"verdict", "reason"}
            or health["verdict"] not in ("PASS", "PROVEN_FAIL", "EVIDENCE_UNAVAILABLE")
            or phase not in {B9, B10B}
            or (health["verdict"] == "PASS") != (phase == B10B)
            or (health["verdict"] == "PASS") != (health["reason"] is None)
            or (health["reason"] is not None and not isinstance(health["reason"], str))
        ):
            raise UpdaterV2Error("broker_tx_predecessor_health_invalid")

    events = document.get("capacity_events")
    if not isinstance(events, list):
        raise UpdaterV2Error("broker_tx_capacity_events_invalid")
    for event in events:
        validate_capacity_event(event)
    return copy.deepcopy(document)


def validate_transition(previous_phase: str, next_phase: str) -> None:
    if previous_phase == next_phase:
        return
    allowed = _ALLOWED_TRANSITIONS.get(previous_phase)
    if allowed is None or next_phase not in allowed:
        raise UpdaterV2Error(
            f"broker_tx_transition_invalid:{previous_phase}->{next_phase}"
        )


def new_broker_transaction(
    *,
    predecessor_image: str,
    predecessor_image_id: str,
    predecessor_runtime_contract_sha256: str,
    predecessor_network_mode: Any,
    pre_peer_runtime: dict[str, Any],
    pre_docker_volumes: list[str],
    target_document: dict[str, Any],
    baseline_sha256: str,
    predecessor_binding_mode: str = "dynamic",
    max_acceptance_attempts: int = 3,
    now_unix: int | None = None,
) -> dict[str, Any]:
    created_at = int(time.time()) if now_unix is None else int(now_unix)
    tx_seed = {
        "component": "broker",
        "predecessor_image": predecessor_image,
        "predecessor_image_id": predecessor_image_id,
        "target_image": target_document["target_image_ref"],
        "target_archive_sha256": target_document["target_archive_sha256"],
        "baseline_sha256": baseline_sha256,
        "created_at_unix": created_at,
        "nonce": os.urandom(16).hex(),
    }
    tx_id = sha256_bytes(canonical(tx_seed))
    doc: dict[str, Any] = {
        "schema": BROKER_TX_SCHEMA,
        "component": "broker",
        "transaction_id_sha256": tx_id,
        "status": "ACTIVE",
        "phase": B1,
        "recovery_required": False,
        "failure_code": None,
        "predecessor_image": predecessor_image,
        "predecessor_image_id": predecessor_image_id,
        "predecessor_binding_mode": predecessor_binding_mode,
        "predecessor_runtime_contract_sha256": predecessor_runtime_contract_sha256,
        "predecessor_network_mode": predecessor_network_mode,
        "pre_peer_runtime": copy.deepcopy(pre_peer_runtime),
        "pre_docker_volumes": sorted(pre_docker_volumes),
        "target_image": target_document["target_image_ref"],
        "target_runtime_image_id": None,
        "target_archive_sha256": target_document["target_archive_sha256"],
        "target": copy.deepcopy(target_document),
        "baseline_sha256": baseline_sha256,
        "authorization_claimed": False,
        "authorization_consumed": False,
        "authorization_id_sha256": None,
        "target_writes_possible": False,
        "broker_backup": None,
        "broker_data_restore": None,
        "rollback_step": None,
        "acceptance_attempts": 0,
        "max_acceptance_attempts": max_acceptance_attempts,
        "last_acceptance_report": None,
        "capacity_events": [],
        "created_at_unix": created_at,
        "updated_at_unix": created_at,
        "committed_at_unix": None,
        "rolled_back_at_unix": None,
    }
    return validate_broker_transaction(doc)


class BrokerStateStore:
    def __init__(self, root: Path = STATE_ROOT_V2) -> None:
        self.root = root
        self.path = root / BROKER_ACTIVE_FILE
        self.history = root / "history"
        self.backups_root = root / "broker-backups"
        self._v2_store = V2StateStore(root)

    def _validate_private_dir(self, path: Path) -> None:
        if path.is_symlink() or not path.is_dir():
            raise UpdaterV2Error("broker_tx_directory_invalid")
        meta = path.stat()
        if stat.S_IMODE(meta.st_mode) & 0o077:
            raise UpdaterV2Error("broker_tx_directory_not_private")
        if meta.st_uid != os.getuid():
            raise UpdaterV2Error("broker_tx_directory_owner_invalid")

    def _existing_root(self) -> bool:
        if self.root.is_symlink():
            raise UpdaterV2Error("broker_tx_root_symlink")
        if not self.root.exists():
            return False
        self._validate_private_dir(self.root)
        return True

    def _ensure_root(self) -> None:
        if not self._existing_root():
            self.root.mkdir(parents=True, mode=0o700)
        self._validate_private_dir(self.root)

    def _ensure_dir(self, path: Path) -> None:
        if path.is_symlink():
            raise UpdaterV2Error("broker_tx_subdir_symlink")
        if not path.exists():
            path.mkdir(mode=0o700)
        self._validate_private_dir(path)

    def lock(self):
        return self._v2_store.lock()

    def read(self) -> dict[str, Any] | None:
        return self._v2_store.read_broker_guard()

    def _read_transaction(self, path: Path) -> dict[str, Any]:
        if path.is_symlink() or not path.is_file():
            raise UpdaterV2Error("broker_tx_invalid")
        meta = path.stat()
        if stat.S_IMODE(meta.st_mode) != 0o600:
            raise UpdaterV2Error("broker_tx_metadata_invalid")
        if meta.st_uid != os.getuid():
            raise UpdaterV2Error("broker_tx_owner_invalid")
        try:
            doc = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, UnicodeError, json.JSONDecodeError) as error:
            raise UpdaterV2Error("broker_tx_invalid") from error
        return validate_broker_transaction(doc)

    def was_authorization_consumed(self, authorization_sha256: str) -> bool:
        if not self.history.exists() and not self.history.is_symlink():
            return False
        self._validate_private_dir(self.history)
        for path in self.history.glob("*-broker-*.json"):
            document = self._read_transaction(path)
            if document["authorization_consumed"] and document.get("authorization_id_sha256") == authorization_sha256:
                return True
        return False

    def _archive_active(self, document: dict[str, Any]) -> Path:
        self._ensure_dir(self.history)
        digest = sha256_bytes(canonical(document))[:16]
        stamp = int(time.time())
        destination = self.history / f"{stamp}-broker-{digest}.json"
        if destination.exists() or destination.is_symlink():
            destination = self.history / f"{stamp}-broker-{digest}-{os.urandom(3).hex()}.json"
        os.replace(self.path, destination)
        os.chmod(destination, 0o600)
        for directory in (self.history, self.root):
            fd = os.open(directory, os.O_RDONLY | getattr(os, "O_DIRECTORY", 0))
            try:
                os.fsync(fd)
            finally:
                os.close(fd)
        return destination

    def prepare_new(self) -> None:
        self._ensure_root()
        current_broker = self._v2_store.require_idle()["broker"]
        if current_broker is not None:
            self._archive_active(current_broker)

    def write(self, document: dict[str, Any]) -> dict[str, Any]:
        validated = validate_broker_transaction(document)
        existing = self.read()
        if existing is not None and (
            existing["transaction_id_sha256"] == validated["transaction_id_sha256"]
        ):
            validate_transition(existing["phase"], validated["phase"])
            if (
                "monitoring_baseline" in existing
                and validated.get("monitoring_baseline") != existing["monitoring_baseline"]
            ):
                raise UpdaterV2Error("broker_tx_monitoring_baseline_changed")
        validated["updated_at_unix"] = int(time.time())
        self._ensure_root()
        payload = json.dumps(validated, sort_keys=True, indent=2) + "\n"
        fd, raw = tempfile.mkstemp(prefix=f".{self.path.name}.", dir=self.root)
        temporary = Path(raw)
        try:
            os.fchmod(fd, 0o600)
            with os.fdopen(fd, "w", encoding="utf-8") as stream:
                stream.write(payload)
                stream.flush()
                os.fsync(stream.fileno())
            os.replace(temporary, self.path)
            dir_fd = os.open(self.root, os.O_RDONLY | getattr(os, "O_DIRECTORY", 0))
            try:
                os.fsync(dir_fd)
            finally:
                os.close(dir_fd)
        finally:
            temporary.unlink(missing_ok=True)
        return validated

    def backup_dir_for(self, tx_id: str) -> Path:
        if not _is_sha256(tx_id):
            raise UpdaterV2Error("broker_tx_id_invalid")
        self._ensure_root()
        self._ensure_dir(self.backups_root)
        return self.backups_root / tx_id
