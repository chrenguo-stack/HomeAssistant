from __future__ import annotations

import fcntl
import json
import os
import re
import shutil
import stat
import subprocess
import tempfile
import time
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

from n3w_t1_core_updater_broker import BrokerOtaEngine
from n3w_t1_core_updater_broker_state import B3, BrokerStateStore
from n3w_t1_core_updater_common import UpdaterError
from n3w_t1_core_updater_ha_ipc import read_local_release_input, reject_duplicate_fields
from n3w_t1_core_updater_release_contract import (
    AUTHORIZATION_SCHEMA, PREPARED_SCHEMA, LocalComponentInstall, ReleasePin, require_private_release_directory,
    committed_component_release, frontend_install_authority, installed_runtime_sha256,
    local_compatibility_sha256, read_accepted_release, unprojected_ha_commit, verified_local_component_offer,
)
from n3w_t1_core_updater_signed_release import fetch_component_release, open_release_archive
from n3w_t1_core_updater_v2 import MultiComponentCoreUpdater
from n3w_t1_core_updater_v2_common import (
    APPLY_CONFIRMATION_V2, AUTHORIZATION_ID, IMAGE_PREFIXES, SHA256, ComponentTarget,
    UpgradeBaseline, UpdaterV2Error, canonical, sha256_bytes,
)
from n3w_t1_core_updater_v2_state import V2StateStore

REQUEST_SCHEMA = "gh.n3w-t1-ota-product-intent-request/1"
RESPONSE_SCHEMA = "gh.n3w-t1-ota-product-intent/1"
RESPONSE_REASONS_SCHEMA = "gh.n3w-t1-ota-product-intent/2"
OFFERS_WITH_REASONS_OPERATION = "offers_with_reasons"
JOURNAL_LIMIT_REASON = "journal_limit_reached"
OFFER_SCHEMA = "gh.n3w-t1-ota-frontend-offer/1"
GRANT_SCHEMA = "gh.n3w-t1-ota-frontend-install/1"
APPROVAL_SCHEMA = "gh.n3w-t1-ota-product-release-approval/1"
JOURNAL_SCHEMA = "gh.n3w-t1-ota-product-intent-journal/1"
JOURNAL_FILE = "product-user-intent.json"
COMPONENTS = ("manager", "broker")
ACTIONS = ("CHECK", "PREPARE", "INSTALL", "UPGRADE")
STATES = ("QUEUED", "RUNNING", "CHECKED", "PREPARED", "COMMITTED", "ROLLED_BACK", "NEEDS_RECOVERY",
          "REJECTED", "OUTCOME_UNKNOWN")
MAX_OFFERS = 128
_INPUT_ERRORS = (
    UpdaterV2Error, UpdaterError, OSError, ValueError, KeyError, TypeError, RecursionError, subprocess.SubprocessError,
)


def _read(path: Path, limit: int) -> tuple[dict[str, Any], str]:
    raw = read_local_release_input(path, limit=limit, private=True)
    document = json.loads(raw, object_pairs_hook=reject_duplicate_fields)
    if not isinstance(document, dict):
        raise UpdaterV2Error("product_intent_document_invalid")
    return document, sha256_bytes(raw)


def _sha(value: object) -> bool:
    return isinstance(value, str) and SHA256.fullmatch(value) is not None


def _current_expiry(value: object) -> bool:
    return type(value) is int and value > time.time()


def _sync_directory(path: Path) -> None:
    descriptor = os.open(path, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        os.fsync(descriptor)
    finally:
        os.close(descriptor)


def _private_open(path: str, flags: int) -> int:
    return os.open(path, flags, 0o600)


def _product_authorization_id(offer_sha256: str) -> str:
    return "N3W_T1_CORE_UPDATER_PRODUCT_" + offer_sha256


@contextmanager
def _candidate_stage(root: Path) -> Iterator[Path]:
    # Only the worker holding .product-intent-worker can enter here.
    stage = root / ".product-candidate"
    if stage.exists() or stage.is_symlink():
        require_private_release_directory(stage)
        shutil.rmtree(stage)
    stage.mkdir(mode=0o700)
    try:
        yield stage
    finally:
        shutil.rmtree(stage)


@dataclass(frozen=True)
class Offer:
    offer_id: str
    digest: str
    directory: Path
    target: ComponentTarget
    baseline: UpgradeBaseline
    pin: ReleasePin
    predecessor_id: str
    expires_at_unix: int
    approval: str | None = None

    @property
    def key(self) -> str:
        return f"{self.target.component}:{self.offer_id}"


class ProductIntents:
    def __init__(self, store: V2StateStore) -> None:
        self.store = store
        self.path = store.root / JOURNAL_FILE

    def _approval(self, component: str) -> tuple[dict[str, Any], str]:
        root = self.store.root / "signed-releases"
        for path in (self.store.root, root):
            require_private_release_directory(path)
        document, digest = _read(root / f"{component}-product-approval.json", 16384)
        if (
            set(document) != {"schema", "manifest_sha256", "expires_at_unix", "target", "baseline"}
            or document["schema"] != APPROVAL_SCHEMA or not _sha(document["manifest_sha256"])
            or not _current_expiry(document["expires_at_unix"])
        ):
            raise UpdaterV2Error("product_intent_approval_invalid")
        return document, digest

    def _offer(self, component: str) -> Offer:
        directory = self.store.root / "signed-releases" / component
        document, digest = _read(directory / "frontend.json", 16384)
        if (
            set(document) - {"approval_sha256"}
            != {"schema", "offer_id", "expires_at_unix", "release_id", "target", "baseline"}
            or document["schema"] != OFFER_SCHEMA or not _sha(document["offer_id"])
            or not _sha(document["release_id"]) or not _current_expiry(document["expires_at_unix"])
        ):
            raise UpdaterV2Error("product_intent_offer_unavailable")
        target = ComponentTarget.from_document(document["target"])
        baseline = UpgradeBaseline.from_document(document["baseline"])
        if target.component != component:
            raise UpdaterV2Error("product_intent_offer_unavailable")
        release = verified_local_component_offer(self.store.root, target, sha256_bytes(canonical(baseline.public())))
        if release.pin.release_id != document["release_id"]:
            raise UpdaterV2Error("product_intent_offer_unavailable")
        approval = document.get("approval_sha256")
        if "approval_sha256" in document:
            if not _sha(approval) or approval != document["offer_id"]:
                raise UpdaterV2Error("product_intent_approval_invalid")
        return Offer(
            document["offer_id"], digest, directory, target, baseline, release.pin, release.predecessor_id,
            min(document["expires_at_unix"], release.expires_at_unix), approval,
        )

    def _approved_expiry(self, offer: Offer) -> int:
        approval, digest = self._approval(offer.target.component)
        if (
            digest != offer.approval or approval["manifest_sha256"] != offer.pin.manifest_sha256
            or approval["target"] != offer.target.public() or approval["baseline"] != offer.baseline.public()
            or read_accepted_release(offer.directory.parent)["release_id"] != offer.predecessor_id
        ):
            raise UpdaterV2Error("product_intent_approval_changed")
        return approval["expires_at_unix"]

    def _refresh(self, component: str, host: Any) -> bool:
        root = self.store.root / "signed-releases"
        approval, digest = self._approval(component)
        if f"{component}:{digest}" in self._journal()["offers"]:
            return False
        try:
            if self._offer(component).approval == digest:
                return False
        except _INPUT_ERRORS:
            pass
        target = ComponentTarget.from_document(approval["target"])
        baseline = UpgradeBaseline.from_document(approval["baseline"])
        release, origin, archive_path, metadata, compatibility = fetch_component_release(
            root / "trust.json", component, approval["manifest_sha256"],
        )
        if (
            target.component != component or target.target_image_ref != release.target_image
            or target.target_archive_sha256 != release.archive_sha256 or target.target_platform != release.platform
            or target.compatibility_evidence["review_evidence_sha256"] != release.compatibility_sha256
            or baseline.stack_images[component] != target.expected_predecessor_image_ref
            or baseline.image_binding_modes[component] != "dynamic"
            or installed_runtime_sha256(root, host.inspect_v2()) != release.predecessor_runtime_sha256
        ):
            raise UpdaterV2Error("product_intent_candidate_mismatch")
        files = {
            "index.json": metadata.index, "index.json.sig": metadata.index_signature,
            "release.json": metadata.manifest, "release.json.sig": metadata.manifest_signature,
            "compatibility.json": compatibility,
            "prepared.json": canonical({
                "schema": PREPARED_SCHEMA, "release": asdict(release.pin),
                "target_sha256": sha256_bytes(canonical(target.public())),
                "baseline_sha256": sha256_bytes(canonical(baseline.public())),
            }),
            "frontend.json": canonical({
                "schema": OFFER_SCHEMA, "offer_id": digest, "approval_sha256": digest,
                "expires_at_unix": min(approval["expires_at_unix"], release.expires_at_unix),
                "release_id": release.pin.release_id, "target": target.public(), "baseline": baseline.public(),
            }),
        }
        with _candidate_stage(root) as stage:
            # Includes the bounded signed metadata and the two local JSON documents.
            overhead = sum(len(raw) for raw in files.values()) + 64 * 1024
            if shutil.disk_usage(stage).free < release.archive_size + overhead:
                raise UpdaterV2Error("product_intent_cache_capacity_insufficient")
            with open_release_archive(origin, archive_path, release.archive_size) as response:
                with open(stage / "archive.tar", "xb+", opener=_private_open) as archive:
                    remaining = release.archive_size
                    while remaining:
                        block = response.read(min(remaining, 1024 * 1024))
                        if not block:
                            raise UpdaterV2Error("signed_release_archive_length_mismatch")
                        archive.write(block)
                        remaining -= len(block)
                    if response.read(1):
                        raise UpdaterV2Error("signed_release_archive_length_mismatch")
                    archive.flush()
                    required = release.verify_archive(archive)
                    if host.image_id(target.target_image_ref) is None and host.image_storage_available_bytes() < required:
                        raise UpdaterV2Error("signed_release_capacity_insufficient")
                    os.fsync(archive.fileno())
            for filename, raw in files.items():
                with open(stage / filename, "xb", opener=_private_open) as stream:
                    stream.write(raw)
                    stream.flush()
                    os.fsync(stream.fileno())
            if local_compatibility_sha256(stage, target) != release.compatibility_sha256:
                raise UpdaterV2Error("signed_release_compatibility_unverified")
            with self.store.lock():
                self.store.require_updater_idle()
                if self.pending() or self.store.read_transaction_snapshot()[1] is not None:
                    return False
                if self._approval(component)[1] != digest:
                    return False
                if installed_runtime_sha256(root, host.inspect_v2()) != release.predecessor_runtime_sha256:
                    return False
                destination = root / component
                destination.mkdir(mode=0o700, exist_ok=True)
                require_private_release_directory(destination)
                (destination / "frontend.json").unlink(missing_ok=True)
                _sync_directory(destination)
                for filename in ("archive.tar", *(filename for filename in files if filename != "frontend.json")):
                    (stage / filename).replace(destination / filename)
                _sync_directory(destination)
                _sync_directory(root)
                (stage / "frontend.json").replace(destination / "frontend.json")
                _sync_directory(destination)
        return True

    def _journal(self) -> dict[str, Any]:
        if not self.path.exists() and not self.path.is_symlink():
            return {"schema": JOURNAL_SCHEMA, "active": None, "offers": {}}
        self.store._validate_private_dir(self.store.root)
        journal, _ = _read(self.path, 131072)
        active = journal.get("active")
        offers = journal.get("offers")
        if (
            set(journal) != {"schema", "active", "offers"} or journal["schema"] != JOURNAL_SCHEMA
            or not isinstance(offers, dict) or len(offers) > MAX_OFFERS
            or active is not None and (not isinstance(active, str) or active not in offers)
        ):
            raise UpdaterV2Error("product_intent_journal_invalid")
        for key, entry in offers.items():
            if (
                re.fullmatch(r"(manager|broker):[0-9a-f]{64}", key) is None
                or not isinstance(entry, dict) or set(entry) != {"digest", "action", "state", "transaction"}
                or not _sha(entry["digest"]) or entry["action"] not in ACTIONS or entry["state"] not in STATES
                or entry["transaction"] is not None and not _sha(entry["transaction"])
                or (entry["state"] in ("QUEUED", "RUNNING")) != (key == active)
            ):
                raise UpdaterV2Error("product_intent_journal_invalid")
        return journal

    def pending(self) -> bool:
        return self._journal()["active"] is not None

    def _write_document(self, path: Path, document: dict[str, Any]) -> None:
        descriptor, name = tempfile.mkstemp(prefix=".product-intent-", dir=path.parent)
        temp = Path(name)
        try:
            with os.fdopen(descriptor, "wb") as stream:
                stream.write(canonical(document))
                stream.flush()
                os.fsync(stream.fileno())
            temp.replace(path)
            _sync_directory(path.parent)
        finally:
            temp.unlink(missing_ok=True)

    def _write(self, journal: dict[str, Any]) -> None:
        self._write_document(self.path, journal)

    def _install_authorization(self, offer: Offer, transaction: str | None) -> str:
        grant, _ = _read(offer.directory / "frontend-install.json", 4096)
        if (
            set(grant) != {"schema", "offer_sha256", "authorization_id", "expires_at_unix"}
            or grant["schema"] != GRANT_SCHEMA or grant["offer_sha256"] != offer.digest
            or not isinstance(grant["authorization_id"], str)
            or AUTHORIZATION_ID.fullmatch(grant["authorization_id"]) is None
            or not _current_expiry(grant["expires_at_unix"])
        ):
            raise UpdaterV2Error("product_intent_install_not_authorized")
        if offer.target.component == "broker":
            prepared = self.store.read_broker_guard()
            if (
                transaction is None or prepared is None or prepared["phase"] != B3
                or prepared["transaction_id_sha256"] != transaction
                or prepared.get("signed_release", {}).get("release_id") != offer.pin.release_id
            ):
                raise UpdaterV2Error("product_intent_broker_preparation_changed")
        frontend_install_authority(offer.directory, offer.pin, grant["authorization_id"], transaction)
        return grant["authorization_id"]

    def _next(self, offer: Offer, journal: dict[str, Any], owner: str | None) -> str | None:
        entry = journal["offers"].get(offer.key)
        if journal["active"] is not None or (entry is not None and entry["digest"] != offer.digest):
            return None
        state = entry["state"] if entry is not None else None
        if offer.approval is not None:
            if state is None and owner is None and len(journal["offers"]) < MAX_OFFERS:
                self._approved_expiry(offer)
                return "UPGRADE"
            return None
        if state == "PREPARED":
            allowed_owner = "broker" if offer.target.component == "broker" else None
            if owner != allowed_owner:
                return None
            try:
                self._install_authorization(offer, entry["transaction"])
            except _INPUT_ERRORS:
                return None
            return "INSTALL"
        if owner is not None:
            return None
        if state == "CHECKED":
            return "PREPARE"
        if state is None and len(journal["offers"]) < MAX_OFFERS:
            return "CHECK"
        return None

    def _unavailable_reason(
        self, offer: Offer, journal: dict[str, Any], owner: str | None,
    ) -> str | None:
        if (
            journal["active"] is not None
            or owner is not None
            or offer.key in journal["offers"]
            or len(journal["offers"]) < MAX_OFFERS
        ):
            return None
        if offer.approval is not None:
            self._approved_expiry(offer)
        try:
            self.store.require_updater_idle()
        except _INPUT_ERRORS:
            return None
        return JOURNAL_LIMIT_REASON

    def panel(self, *, include_reasons: bool = False) -> dict[str, Any]:
        from n3w_t1_core_updater_ha_eject import read_eject_state

        offers = {}
        try:
            before = self._journal()
            _, owner = self.store.read_transaction_snapshot()
            for component in COMPONENTS:
                try:
                    offer = self._offer(component)
                    entry = before["offers"].get(offer.key)
                    if entry is not None and entry["digest"] != offer.digest:
                        continue
                    action = self._next(offer, before, owner)
                    item: dict[str, Any] = {
                        "offer_id": offer.offer_id, "release_id": offer.pin.release_id,
                        "target_tag": offer.target.target_image_ref.removeprefix(IMAGE_PREFIXES[component]),
                        "next_action": action, "last_result": entry["state"] if entry else None,
                    }
                    if include_reasons:
                        item["unavailable_reason"] = (
                            None if action is not None else self._unavailable_reason(offer, before, owner)
                        )
                    offers[component] = item
                except _INPUT_ERRORS:
                    continue
            if before != self._journal() or owner != self.store.read_transaction_snapshot()[1]:
                offers = {}
        except _INPUT_ERRORS:
            offers = {}
        schema = RESPONSE_REASONS_SCHEMA if include_reasons else RESPONSE_SCHEMA
        return {"schema": schema, "offers": offers, "usb_eject_state": read_eject_state(self.store)}

    def handle(self, document: dict[str, Any]) -> dict[str, Any]:
        if document == {"schema": REQUEST_SCHEMA, "operation": "offers"}:
            return self.panel()
        if document == {"schema": REQUEST_SCHEMA, "operation": OFFERS_WITH_REASONS_OPERATION}:
            return self.panel(include_reasons=True)
        if (
            set(document) != {"schema", "operation", "component", "offer_id", "action"}
            or document["schema"] != REQUEST_SCHEMA or document["operation"] != "submit" or document["component"] not in COMPONENTS
            or document["action"] not in ACTIONS or not _sha(document["offer_id"])
        ):
            raise UpdaterV2Error("product_intent_fields_invalid")
        with self.store.lock():
            journal = self._journal()
            key = f'{document["component"]}:{document["offer_id"]}'
            previous = journal["offers"].get(key)
            if document["action"] == "UPGRADE" and previous is not None and previous["action"] == "UPGRADE":
                return {"schema": RESPONSE_SCHEMA, "accepted": True}
            self.store.require_updater_idle()
            offer = self._offer(document["component"])
            _, owner = self.store.read_transaction_snapshot()
            if offer.offer_id != document["offer_id"] or self._next(offer, journal, owner) != document["action"]:
                raise UpdaterV2Error("product_intent_not_admitted")
            transaction = previous["transaction"] if previous else None
            if document["action"] == "UPGRADE":
                if offer.target.component == "broker":
                    transaction = sha256_bytes(canonical({"broker_product_offer_sha256": offer.digest}))
                else:
                    prepared, _ = _read(offer.directory / "prepared.json", 4096)
                    transaction = sha256_bytes(canonical(prepared))
            journal["offers"][offer.key] = {
                "digest": offer.digest, "action": document["action"], "state": "QUEUED",
                "transaction": transaction,
            }
            journal["active"] = offer.key
            self._write(journal)
        return {"schema": RESPONSE_SCHEMA, "accepted": True}

    def _product_authorization(self, offer: Offer, transaction: str) -> str:
        with self.store.lock():
            if self._offer(offer.target.component) != offer:
                raise UpdaterV2Error("product_intent_offer_changed")
            expiry = min(self._approved_expiry(offer), offer.expires_at_unix)
            authorization_id = _product_authorization_id(offer.digest)
            self._write_document(offer.directory / "install-authorization.json", {
                "schema": AUTHORIZATION_SCHEMA, "release": asdict(offer.pin), "transaction_id": transaction,
                "intent_sha256": sha256_bytes(authorization_id.encode()), "expires_at_unix": expiry,
            })
        return authorization_id

    def _product_record(self, component: str, entry: dict[str, Any]) -> dict[str, Any] | None:
        record = self.store.read_broker_guard() if component == "broker" else self.store.read()
        if record is None or record.get("transaction_id_sha256") != entry["transaction"]:
            return None
        if record.get("authorization_consumed") and record.get("authorization_id_sha256") != sha256_bytes(
            _product_authorization_id(entry["digest"]).encode(),
        ):
            return None
        return record

    def _execute_upgrade(self, key: str, entry: dict[str, Any], host: Any) -> str:
        component = key.split(":", 1)[0]
        transaction = entry["transaction"]
        if not _sha(transaction):
            raise UpdaterV2Error("product_intent_journal_invalid")
        record = self._product_record(component, entry)
        if record is not None and record["status"] in ("COMMITTED", "ROLLED_BACK"):
            return record["status"]
        if record is not None and record["authorization_consumed"]:
            return "RUNNING"
        broker = None
        if component == "broker":
            broker = BrokerOtaEngine(host=host, store=BrokerStateStore(self.store.root))
        try:
            if record is not None and record["status"] == "PREPARE_REJECTED":
                return "REJECTED"
            offer = self._offer(component)
            if offer.key != key or offer.digest != entry["digest"]:
                raise UpdaterV2Error("product_intent_offer_changed")
            self._approved_expiry(offer)
            target, baseline = offer.target, offer.baseline
            archive = offer.directory / "archive.tar"
            if broker is not None:
                if record is None:
                    result = broker.prepare(
                        target, baseline, archive, expected_release_id=offer.pin.release_id,
                        product_transaction_id=transaction,
                    )
                    if result["phase"] != B3 or result["transaction_id_sha256"] != transaction:
                        return "REJECTED"
                elif record["phase"] != B3 or record["signed_release"] != asdict(offer.pin):
                    raise UpdaterV2Error("product_intent_broker_preparation_changed")
                broker.install(
                    authorization_id=self._product_authorization(offer, transaction),
                    confirmation=APPLY_CONFIRMATION_V2, expected_transaction_id=transaction,
                )
            else:
                manager = MultiComponentCoreUpdater(host, self.store)
                manager.plan(target, baseline, archive)
                manager.apply(
                    target, baseline, archive, authorization_id=self._product_authorization(offer, transaction),
                    confirmation=APPLY_CONFIRMATION_V2, expected_release_id=offer.pin.release_id,
                )
        except _INPUT_ERRORS:
            if broker is not None:
                broker.reject_product_prepare(transaction)
        record = self._product_record(component, entry)
        if record is not None and record["status"] in ("COMMITTED", "ROLLED_BACK"):
            return record["status"]
        return "RUNNING" if record is not None and record["authorization_consumed"] else "REJECTED"

    def reconcile_committed_ha(self, host: Any) -> None:
        """Publish the verified HA terminal before it can be replaced by a new migration."""
        guard = self.store.read_ha_usb_guard()
        if guard is None or guard["status"] != "COMMITTED" or "signed_release" not in guard:
            return
        with self.store.lock():
            records, owner = self.store.read_transaction_snapshot()
            if owner is not None:
                return
            record = records["ha"]
            root = self.store.root / "signed-releases"
            predecessor = unprojected_ha_commit(root, record)
            if predecessor is None:
                return
            pin = record["signed_release"]
            if not isinstance(pin, dict) or pin.get("release_id") != record["target_manifest_identity"]["release_identity"]:
                raise UpdaterV2Error("signed_release_committed_transaction_drift")
            directory = root / "homeassistant"
            require_private_release_directory(directory)
            release = committed_component_release(
                directory, {**record, "target_runtime_image_id": record["target_loaded_image_id"]}, host.inspect_v2(),
                predecessor_release_id=predecessor["release_id"],
            )
            self._write_document(root / "accepted-release.json", release)

    def _project_commit(self, key: str, entry: dict[str, Any], host: Any) -> None:
        component = key.split(":", 1)[0]
        record = self._product_record(component, entry)
        if record is None:
            raise UpdaterV2Error("product_intent_committed_transaction_unavailable")
        root = self.store.root / "signed-releases"
        release = committed_component_release(root / component, record, host.inspect_v2())
        self._write_document(root / "accepted-release.json", release)

    def _execute(self, offer: Offer, entry: dict[str, Any], host: Any) -> tuple[str, str | None]:
        target, baseline = offer.target, offer.baseline
        archive = offer.directory / "archive.tar"
        action = entry["action"]
        transaction = entry["transaction"]
        if target.component == "broker":
            engine = BrokerOtaEngine(host=host, store=BrokerStateStore(self.store.root))
            if action == "CHECK":
                result = engine.check_candidate(target, baseline, archive)
                return ("CHECKED" if result == offer.pin.release_id else "REJECTED"), None
            if action == "PREPARE":
                result = engine.prepare(target, baseline, archive, expected_release_id=offer.pin.release_id)
                transaction = result.get("transaction_id_sha256")
                if result["phase"] == B3 and _sha(transaction):
                    return "PREPARED", transaction
                return "REJECTED", None
            result = engine.install(
                authorization_id=self._install_authorization(offer, transaction), confirmation=APPLY_CONFIRMATION_V2,
                expected_transaction_id=transaction,
            )
        else:
            manager = MultiComponentCoreUpdater(host, self.store)
            if action != "INSTALL":
                plan = manager.plan(target, baseline, archive)
                admission = LocalComponentInstall.read(
                    self.store.root, target, sha256_bytes(canonical(baseline.public())), host.inspect_v2(),
                )
                release = admission.verify_prepare(target, archive, lambda size: (
                    plan["target_image_prestate"] == "PRESENT_AND_EXACT" or host.image_storage_available_bytes() >= size
                ))
                if release.pin != offer.pin:
                    return "REJECTED", None
                return ("CHECKED" if action == "CHECK" else "PREPARED"), None
            result = manager.apply(
                target, baseline, archive, authorization_id=self._install_authorization(offer, transaction),
                confirmation=APPLY_CONFIRMATION_V2, expected_release_id=offer.pin.release_id,
            )
        outcome = result.get("transaction_status", result["status"])
        return (outcome if outcome in ("COMMITTED", "ROLLED_BACK") else "NEEDS_RECOVERY"), transaction

    def dispatch(self, host: Any) -> str:
        if not self.path.exists() and not self.path.is_symlink() and not any(
            (self.store.root / "signed-releases" / f"{component}-product-approval.json").is_file()
            for component in COMPONENTS
        ):
            return "NO_PENDING_RECOVERY"
        self.store._validate_private_dir(self.store.root)
        worker = os.open(self.store.root / ".product-intent-worker", os.O_CREAT | os.O_RDONLY | os.O_NOFOLLOW, 0o600)
        try:
            metadata = os.fstat(worker)
            if not stat.S_ISREG(metadata.st_mode) or stat.S_IMODE(metadata.st_mode) != 0o600 or metadata.st_uid != os.getuid():
                raise UpdaterV2Error("product_intent_worker_invalid")
            try:
                fcntl.flock(worker, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                return "NO_PENDING_RECOVERY"
            with self.store.lock():
                self.store.require_updater_idle()
                journal = self._journal()
                key = journal["active"]
                owner = self.store.read_transaction_snapshot()[1]
                if key is not None:
                    entry = journal["offers"][key]
                    if entry["state"] == "RUNNING" and entry["action"] != "UPGRADE":
                        entry["state"] = "OUTCOME_UNKNOWN"
                        journal["active"] = None
                        self._write(journal)
                        return "PRODUCT_INTENT_OUTCOME_UNKNOWN"
                    entry["state"] = "RUNNING"
                    self._write(journal)
            if key is None:
                if owner is None:
                    for component in COMPONENTS:
                        try:
                            if self._refresh(component, host):
                                return "PRODUCT_INTENT_CANDIDATE_READY"
                        except _INPUT_ERRORS:
                            continue
                return "NO_PENDING_RECOVERY"
            if entry["action"] == "UPGRADE":
                state = self._execute_upgrade(key, entry, host)
                if state != "RUNNING":
                    with self.store.lock():
                        if state == "COMMITTED":
                            self._project_commit(key, entry, host)
                        entry["state"] = state
                        journal["active"] = None
                        self._write(journal)
                return f"PRODUCT_INTENT_{state}"
            try:
                offer = self._offer(key.split(":", 1)[0])
                if offer.key != key or offer.digest != entry["digest"]:
                    raise UpdaterV2Error("product_intent_offer_changed")
                state, transaction = self._execute(offer, entry, host)
            except _INPUT_ERRORS:
                # An install exception can follow durable acceptance. The ledger, not the UI journal,
                # owns recovery and will be serviced first on the next timer tick.
                state = "OUTCOME_UNKNOWN" if entry["action"] == "INSTALL" else "REJECTED"
                transaction = entry["transaction"]
            with self.store.lock():
                entry.update(state=state, transaction=transaction)
                journal["active"] = None
                self._write(journal)
            return f"PRODUCT_INTENT_{state}"
        finally:
            os.close(worker)
