from __future__ import annotations

import fcntl
import json
import os
import re
import stat
import tempfile
import time
from contextlib import contextmanager
from contextvars import ContextVar
from itertools import groupby
from pathlib import Path
from typing import Any, Iterator

from n3w_t1_core_updater_artifact_contract import (
    HA_USB_TX_SCHEMA as HA_USB_TX_SCHEMA_GUARD, read_local_release_input, reject_duplicate_fields,
)
from n3w_t1_core_updater_common import TX_SCHEMA as MANAGER_TX_SCHEMA
from n3w_t1_core_updater_v2_common import (
    COMPONENTS,
    SHA256,
    TERMINAL_TX_V2,
    TX_SCHEMA_V2,
    UpdaterV2Error,
    canonical,
    sha256_bytes,
)

STATE_ROOT_V2 = Path("/var/lib/n3w-t1-core-updater")
HA_USB_ACTIVE_FILE_GUARD = "homeassistant-usb-upgrade.json"
BROKER_TX_SCHEMA_GUARD = "gh.n3w-t1-core-updater-broker-transaction/1"
BROKER_ACTIVE_FILE_GUARD = "broker-upgrade.json"

# The existing class-1 flock reserves candidate activation across slow host
# calls. Business clients sample it BEFORE the short lock. A busy reservation
# inhibits claims only, so status reads and independent recovery can proceed.
maintenance_owner = ContextVar("maintenance_owner", default=None)
_reserved = ContextVar("maintenance_reserved", default=None)


@contextmanager
def business_window(root: Path):
    from n3w_t1_core_updater_startup_contract import is_state_dir_lock_held

    directory = root.parent / "n3w-t1-maintenance"
    if maintenance_owner.get() == directory or root.name != STATE_ROOT_V2.name:
        yield
        return
    if is_state_dir_lock_held():
        raise UpdaterV2Error("updater_lock_order_violation")
    try:
        fd = os.open(directory / ".maintenance.lock", os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    except FileNotFoundError:
        # Blank hosts can lack the registry. An installer still has to take
        # the same short lock and check all ledgers before starting work.
        yield
        return
    try:
        try:
            fcntl.flock(fd, fcntl.LOCK_SH | fcntl.LOCK_NB)
        except BlockingIOError:
            token = _reserved.set(root)
            try:
                yield
            finally:
                _reserved.reset(token)
        else:
            yield
    finally:
        os.close(fd)


_MANAGER_PHASES = {
    "v2": {
        "APPLYING": frozenset({
            "AUTHORIZED", "TARGET_IMAGE_READY", "QUIESCING", "QUIESCED", "TARGET_BINDING_PUBLISHED",
            "ACTIVATING", "TARGET_RUNTIME_STARTED", "VERIFYING",
        }),
        "ROLLING_BACK": frozenset({"ROLLBACK_AUTHORIZED", "PREDECESSOR_HEALTH_PENDING"}),
        "FAILED_EMERGENCY": frozenset({"FAILED_EMERGENCY", "ROLLBACK_FAILED"}),
        "COMMITTED": frozenset({"COMMITTED"}),
        "ROLLED_BACK": frozenset({"ROLLED_BACK", "ROLLBACK_COMPLETE"}),
    },
    "legacy": {
        "APPLYING": frozenset({
            "AUTHORIZED", "TARGET_IMAGE_LOADED", "STOPPING_APPLICATION_SERVICES",
            "APPLICATION_SERVICES_STOPPED", "MANAGER_BINDING_PUBLISHED", "TARGET_RUNTIME_STARTED",
        }),
        "ROLLING_BACK": frozenset({"ROLLBACK_AUTHORIZED", "RECOVERY_ROLLBACK_AUTHORIZED"}),
        "FAILED_EMERGENCY": frozenset({"ROLLBACK_FAILED"}),
        "COMMITTED": frozenset({"COMMITTED"}),
        "ROLLED_BACK": frozenset({
            "ROLLBACK_COMPLETE", "ROLLBACK_COMPLETE_PRESTOP", "RECOVERY_COMPLETE_PRESTOP",
            "RECOVERY_COMPLETE_FAILED_EMERGENCY", "RECOVERY_ROLLBACK_COMPLETE",
        }),
    },
}
_ACTIVE_REASONS = {
    "v2": "upgrade_transaction_active",
    "legacy": "legacy_transaction_reconciliation_required",
    "ha": "ha_usb_transaction_active",
    "broker": "broker_transaction_active",
}
_ARCHIVE_NAME = re.compile(
    r"([0-9]{1,12})-(?:(v2|legacy-v1|homeassistant-usb|broker)-)?([0-9a-f]{16})(?:-([0-9a-f]{6}))?\.json"
)
_ARCHIVE_FAMILIES = {
    "v2": ("v2", TX_SCHEMA_V2, COMPONENTS),
    "legacy-v1": ("legacy", MANAGER_TX_SCHEMA, ("manager",)),
    "homeassistant-usb": ("ha", HA_USB_TX_SCHEMA_GUARD, ("homeassistant",)),
    "broker": ("broker", BROKER_TX_SCHEMA_GUARD, ("broker",)),
}
_ARCHIVE_RECORD_LIMIT = 1024 * 1024
_ARCHIVE_SCAN_SECONDS = 0.5


def _unique_fields(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    document = {}
    for key, value in pairs:
        if key in document:
            raise ValueError("duplicate transaction field")
        document[key] = value
    return document


def _record_is_active(owner: str, record: dict[str, Any]) -> bool:
    if owner == "v2" and "manager_data" in record:
        from n3w_t1_core_updater_manager_data import validate_manager_data

        validate_manager_data(record)
    status = record.get("status")
    if owner in _MANAGER_PHASES:
        phase = record.get("phase")
        if (
            not isinstance(status, str) or not isinstance(phase, str)
            or phase not in _MANAGER_PHASES[owner].get(status, ())
        ):
            raise UpdaterV2Error("transaction_status_phase_invalid")
    terminal_statuses = TERMINAL_TX_V2
    if owner == "broker":
        from n3w_t1_core_updater_broker_state import BROKER_TERMINAL_STATUSES

        terminal_statuses = BROKER_TERMINAL_STATUSES
    if status not in terminal_statuses:
        return True
    if record.get("recovery_required", False) is not False:
        raise UpdaterV2Error("terminal_transaction_recovery_required")
    return False


def _read_archive(directory: int, name: str, schema: str, digest: str) -> dict[str, Any]:
    descriptor = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=directory)
    with os.fdopen(descriptor, "rb") as stream:
        metadata = os.fstat(stream.fileno())
        if (
            not stat.S_ISREG(metadata.st_mode)
            or stat.S_IMODE(metadata.st_mode) != 0o600
            or metadata.st_uid != os.getuid()
        ):
            raise UpdaterV2Error("transaction_history_metadata_invalid")
        data = stream.read(_ARCHIVE_RECORD_LIMIT + 1)
    if len(data) > _ARCHIVE_RECORD_LIMIT:
        raise UpdaterV2Error("transaction_history_record_too_large")
    record = json.loads(data.decode("utf-8"), object_pairs_hook=_unique_fields)
    if (
        not isinstance(record, dict) or record.get("schema") != schema
        or sha256_bytes(canonical(record))[:16] != digest
    ):
        raise UpdaterV2Error("transaction_history_record_invalid")
    if schema == HA_USB_TX_SCHEMA_GUARD:
        from n3w_t1_core_updater_ha_usb_state import validate_transaction_document

        return validate_transaction_document(record)
    if schema == BROKER_TX_SCHEMA_GUARD:
        from n3w_t1_core_updater_broker_state import validate_broker_transaction

        return validate_broker_transaction(record)
    return record


JOURNAL_SCHEMA = "gh.n3w-t1-ota-product-intent-journal/1"
JOURNAL_FILE = "product-user-intent.json"
ACTIONS = ("CHECK", "PREPARE", "INSTALL", "UPGRADE")
STATES = ("QUEUED", "RUNNING", "CHECKED", "PREPARED", "COMMITTED", "ROLLED_BACK", "NEEDS_RECOVERY",
          "REJECTED", "OUTCOME_UNKNOWN")
MAX_OFFERS = 128


def read_intent_document(path: Path, limit: int) -> tuple[dict[str, Any], str]:
    raw = read_local_release_input(path, limit=limit, private=True)
    document = json.loads(raw, object_pairs_hook=reject_duplicate_fields)
    if not isinstance(document, dict):
        raise UpdaterV2Error("product_intent_document_invalid")
    return document, sha256_bytes(raw)


def intent_digest_valid(value: object) -> bool:
    return isinstance(value, str) and SHA256.fullmatch(value) is not None


class V2StateStore:
    def __init__(self, root: Path = STATE_ROOT_V2, *, releases_root: Path | None = None) -> None:
        self.root = root
        self.releases_root = releases_root
        self.path = root / "upgrade.json"
        self.legacy_path = root / "manager-upgrade.json"
        self.ha_usb_path = root / HA_USB_ACTIVE_FILE_GUARD
        self.broker_path = root / BROKER_ACTIVE_FILE_GUARD
        self.history = root / "history"

    def _validate_private_dir(self, path: Path) -> None:
        if path.is_symlink() or not path.is_dir():
            raise UpdaterV2Error("transaction_directory_invalid")
        metadata = path.stat()
        if stat.S_IMODE(metadata.st_mode) & 0o077:
            raise UpdaterV2Error("transaction_directory_not_private")
        if metadata.st_uid != os.getuid():
            raise UpdaterV2Error("transaction_directory_owner_invalid")

    def _existing_root(self) -> bool:
        if self.root.is_symlink():
            raise UpdaterV2Error("transaction_root_symlink")
        if not self.root.exists():
            return False
        self._validate_private_dir(self.root)
        return True

    def _ensure_root(self) -> None:
        if not self._existing_root():
            self.root.mkdir(parents=True, exist_ok=True, mode=0o700)
        self._validate_private_dir(self.root)

    @contextmanager
    def lock(self) -> Iterator[None]:
        with business_window(self.root), self._state_lock():
            yield

    @contextmanager
    def _state_lock(self) -> Iterator[None]:
        from n3w_t1_core_updater_startup_contract import state_dir_lock_guard

        self._ensure_root()
        descriptor = os.open(
            self.root,
            os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW,
        )
        try:
            try:
                fcntl.flock(descriptor, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError as error:
                raise UpdaterV2Error("upgrade_transaction_busy") from error
            if not os.path.samestat(os.fstat(descriptor), self.root.lstat()):
                raise UpdaterV2Error("transaction_root_changed")
            with state_dir_lock_guard():
                self._ledger_snapshot()
                yield
        finally:
            try:
                fcntl.flock(descriptor, fcntl.LOCK_UN)
            except OSError:
                pass
            os.close(descriptor)

    def _read_path(self, path: Path, schema: str) -> dict[str, Any] | None:
        if not self._existing_root():
            return None
        if path.is_symlink():
            raise UpdaterV2Error("transaction_invalid")
        if not path.exists():
            return None
        if not path.is_file():
            raise UpdaterV2Error("transaction_invalid")
        metadata = path.stat()
        if stat.S_IMODE(metadata.st_mode) != 0o600:
            raise UpdaterV2Error("transaction_metadata_invalid")
        if metadata.st_uid != os.getuid():
            raise UpdaterV2Error("transaction_owner_invalid")
        try:
            document = json.loads(path.read_text(encoding="utf-8"), object_pairs_hook=_unique_fields)
        except (OSError, ValueError) as error:
            raise UpdaterV2Error("transaction_invalid") from error
        if not isinstance(document, dict) or document.get("schema") != schema:
            raise UpdaterV2Error("transaction_schema_invalid")
        return document

    def read(self) -> dict[str, Any] | None:
        return self._read_path(self.path, TX_SCHEMA_V2)

    def read_legacy(self) -> dict[str, Any] | None:
        return self._read_path(self.legacy_path, MANAGER_TX_SCHEMA)

    def read_ha_usb_guard(self) -> dict[str, Any] | None:
        document = self._read_path(self.ha_usb_path, HA_USB_TX_SCHEMA_GUARD)
        if document is None:
            return None
        from n3w_t1_core_updater_ha_usb_state import validate_transaction_document

        return validate_transaction_document(document)

    def read_broker_guard(self) -> dict[str, Any] | None:
        document = self._read_path(self.broker_path, BROKER_TX_SCHEMA_GUARD)
        if document is None:
            return None
        from n3w_t1_core_updater_broker_state import validate_broker_transaction

        return validate_broker_transaction(document)

    def _ledger_snapshot(self) -> tuple[dict[str, dict[str, Any] | None], str | None]:
        records = {
            "v2": self.read(),
            "legacy": self.read_legacy(),
            "ha": self.read_ha_usb_guard(),
            "broker": self.read_broker_guard(),
        }
        active = []
        for owner, record in records.items():
            if record is not None and _record_is_active(owner, record):
                active.append(owner)
        if len(active) > 1:
            raise UpdaterV2Error("multiple_active_transactions")
        return records, active[0] if active else None

    def require_idle(
        self, *, allow_active: str | None = None, active_reason: str | None = None,
    ) -> dict[str, dict[str, Any] | None]:
        """Validate all four ledgers before claiming a new or replaceable transaction."""
        self.require_updater_idle()
        records, active = self._ledger_snapshot()
        if active is not None and active != allow_active:
            raise UpdaterV2Error(active_reason or _ACTIVE_REASONS[active])
        return records

    def require_updater_idle(self) -> None:
        """Reject a new business write while the host Updater has recovery responsibility."""
        if _reserved.get() == self.root:
            raise UpdaterV2Error("updater_registered_maintenance_busy")
        try:
            (self.root / "updater-migration.json").lstat()
        except FileNotFoundError:
            pass
        except OSError as error:
            raise UpdaterV2Error("updater_activation_unavailable") from error
        else:
            raise UpdaterV2Error("updater_guard_selection_unavailable")
        try:
            (self.root / "updater-activation.json").lstat()
        except FileNotFoundError:
            try:
                (self.root / "updater-bootstrap.json").lstat()
            except FileNotFoundError:
                return
            except OSError as error:
                raise UpdaterV2Error("updater_activation_unavailable") from error
            raise UpdaterV2Error("updater_activation_record_missing") from None
        except OSError as error:
            raise UpdaterV2Error("updater_activation_unavailable") from error

        from n3w_t1_core_updater_startup_contract import BootstrapError
        from n3w_t1_core_updater_bootstrap import require_updater_idle

        try:
            require_updater_idle(self.root, releases=self.releases_root)
        except BootstrapError as error:
            raise UpdaterV2Error(str(error)) from error
        except OSError as error:
            raise UpdaterV2Error("updater_activation_unavailable") from error

    def read_intent_journal(self) -> dict[str, Any]:
        """Validate the existing journal before interpreting its busy bit."""
        path = self.root / JOURNAL_FILE
        if not path.exists() and not path.is_symlink():
            return {"schema": JOURNAL_SCHEMA, "active": None, "offers": {}}
        self._validate_private_dir(self.root)
        journal, _ = read_intent_document(path, 131072)
        active = journal.get("active")
        offers = journal.get("offers")
        if (
            set(journal) != {"schema", "active", "offers"} or journal["schema"] != JOURNAL_SCHEMA
            or not isinstance(offers, dict) or len(offers) > MAX_OFFERS
            or active is not None and (not isinstance(active, str) or active not in offers)
        ):
            raise UpdaterV2Error("product_intent_journal_invalid")
        for key, entry in offers.items():
            if re.fullmatch(r"updater:[0-9a-f]{64}", key):
                from n3w_t1_core_updater_startup_contract import BootstrapError, Slot, _version

                if (
                    key == active or not isinstance(entry, dict)
                    or set(entry) != {"digest", "action", "state", "transaction", "predecessor", "target",
                                      "authorization_sha256", "boot_sha256"}
                    or entry["transaction"] != key.partition(":")[2]
                    or entry["state"] not in ("BOUND", "ISSUED") or entry["action"] != "UPGRADE"
                    or not all(intent_digest_valid(entry[k]) for k in ("digest", "authorization_sha256", "boot_sha256"))
                ):
                    raise UpdaterV2Error("product_intent_journal_invalid")
                try:
                    if _version(Slot.read(entry["target"]).version) <= _version(Slot.read(entry["predecessor"]).version):
                        raise UpdaterV2Error("product_intent_journal_invalid")
                except BootstrapError as error:
                    raise UpdaterV2Error("product_intent_journal_invalid") from error
                continue
            if (
                re.fullmatch(r"(manager|broker):[0-9a-f]{64}", key) is None
                or not isinstance(entry, dict) or set(entry) != {"digest", "action", "state", "transaction"}
                or not intent_digest_valid(entry["digest"]) or entry["action"] not in ACTIONS or entry["state"] not in STATES
                or entry["transaction"] is not None and not intent_digest_valid(entry["transaction"])
                or (entry["state"] in ("QUEUED", "RUNNING")) != (key == active)
            ):
                raise UpdaterV2Error("product_intent_journal_invalid")
        return journal

    def require_idle_for_updater(self) -> None:
        """Check component ledgers and queued product writes under the shared host lock."""

        self.require_idle()
        if self.read_intent_journal()["active"] is not None:
            raise UpdaterV2Error("product_intent_pending")

    def read_transaction_snapshot(self) -> tuple[dict[str, dict[str, Any] | None], str | None]:
        """Read validated ledgers while an installer or recovery worker holds the writer lock."""
        return self._ledger_snapshot()

    @staticmethod
    def _terminal_history(directory: int) -> dict[str, tuple[str, str] | None]:
        deadline = time.monotonic() + _ARCHIVE_SCAN_SECONDS
        candidates = []
        with os.scandir(directory) as entries:
            for entry in entries:
                if time.monotonic() >= deadline:
                    raise UpdaterV2Error("transaction_history_scan_timeout")
                match = _ARCHIVE_NAME.fullmatch(entry.name)
                if match is not None:
                    stamp, family, digest, collision_suffix = match.groups()
                    if collision_suffix is None or family == "broker":
                        candidates.append((int(stamp), entry.name, family or "legacy-v1", digest))
        pending = set(COMPONENTS)
        results = {}
        for _, archives in groupby(sorted(candidates, reverse=True), key=lambda entry: entry[0]):
            unavailable = set()
            matches: dict[str, set[tuple[str, str]]] = {}
            for _, name, family, digest in archives:
                owner, schema, components = _ARCHIVE_FAMILIES[family]
                possible = pending.intersection(components)
                if not possible:
                    continue
                if time.monotonic() >= deadline:
                    unavailable.update(pending)
                    break
                try:
                    record = _read_archive(directory, name, schema, digest)
                    component = record.get("component") if owner == "v2" else components[0]
                    if component not in components:
                        raise UpdaterV2Error("transaction_history_component_invalid")
                    if component in pending and not _record_is_active(owner, record):
                        matches.setdefault(component, set()).add((record["status"], record["phase"]))
                except (UpdaterV2Error, OSError, ValueError, TypeError, RecursionError):
                    unavailable.update(possible)
            for component, terminals in matches.items():
                if component not in unavailable and len(terminals) == 1:
                    results[component] = terminals.pop()
            pending.difference_update(unavailable, matches)
            if not pending:
                break
        # Missing keys mean that the latest result for that component is unknown.
        results.update(dict.fromkeys(pending))
        return results

    def read_terminal_history(self) -> dict[str, tuple[str, str] | None]:
        """Read the most recent archived outcomes without affecting transaction state."""
        if not self._existing_root():
            return dict.fromkeys(COMPONENTS)
        try:
            directory = os.open(
                self.history, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW,
            )
        except FileNotFoundError:
            return dict.fromkeys(COMPONENTS)
        try:
            before = os.fstat(directory)
            if before.st_uid != os.getuid() or stat.S_IMODE(before.st_mode) & 0o077:
                raise UpdaterV2Error("transaction_history_metadata_invalid")
            results = self._terminal_history(directory)
            after = self.history.lstat()
            if (
                not os.path.samestat(before, after)
                or (before.st_mtime_ns, before.st_ctime_ns) != (after.st_mtime_ns, after.st_ctime_ns)
            ):
                raise UpdaterV2Error("transaction_history_changed")
            return results
        finally:
            os.close(directory)

    def was_authorization_consumed(self, authorization_sha256: str) -> bool:
        paths = [self.path]
        if self.history.exists() or self.history.is_symlink():
            self._validate_private_dir(self.history)
            paths.extend(self.history.glob("*-v2-*.json"))
        for path in paths:
            recorded = self._read_path(path, TX_SCHEMA_V2)
            if (
                recorded is not None and recorded.get("authorization_consumed") is True
                and recorded.get("authorization_id_sha256") == authorization_sha256
            ):
                return True
        return False

    def _ensure_history(self) -> None:
        if self.history.is_symlink():
            raise UpdaterV2Error("transaction_history_symlink")
        if not self.history.exists():
            self.history.mkdir(mode=0o700)
        self._validate_private_dir(self.history)

    def _archive_path(self, source: Path, document: dict[str, Any], prefix: str) -> None:
        self._ensure_history()
        digest = sha256_bytes(canonical(document))[:16]
        destination = self.history / f"{int(time.time())}-{prefix}-{digest}.json"
        if destination.exists() or destination.is_symlink():
            raise UpdaterV2Error("transaction_history_collision")
        os.replace(source, destination)
        os.chmod(destination, 0o600)
        for path in (self.history, self.root):
            descriptor = os.open(
                path,
                os.O_RDONLY | getattr(os, "O_DIRECTORY", 0),
            )
            try:
                os.fsync(descriptor)
            finally:
                os.close(descriptor)

    def prepare_new(self) -> None:
        self._ensure_root()

        records = self.require_idle()
        current, legacy = records["v2"], records["legacy"]
        if current is not None:
            self._archive_path(self.path, current, "v2")
        if legacy is not None:
            self._archive_path(self.legacy_path, legacy, "legacy-v1")

    def write(self, document: dict[str, Any]) -> None:
        if document.get("schema") != TX_SCHEMA_V2:
            raise UpdaterV2Error("transaction_schema_invalid")
        self._ensure_root()
        payload = json.dumps(document, sort_keys=True, indent=2) + "\n"
        fd, raw = tempfile.mkstemp(prefix=f".{self.path.name}.", dir=self.root)
        temporary = Path(raw)
        try:
            os.fchmod(fd, 0o600)
            with os.fdopen(fd, "w", encoding="utf-8") as stream:
                stream.write(payload)
                stream.flush()
                os.fsync(stream.fileno())
            os.replace(temporary, self.path)
            descriptor = os.open(
                self.root,
                os.O_RDONLY | getattr(os, "O_DIRECTORY", 0),
            )
            try:
                os.fsync(descriptor)
            finally:
                os.close(descriptor)
        finally:
            temporary.unlink(missing_ok=True)
