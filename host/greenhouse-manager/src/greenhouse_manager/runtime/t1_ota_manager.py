from __future__ import annotations

import json
import re
import time
from collections.abc import Mapping
from contextlib import suppress
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any, NotRequired, Protocol, TypedDict

APPROVED_MANIFEST_SCHEMA = "gh.n3w-t1-ota-approved-manifest/1"
TARGET_MANIFEST_SCHEMA = "gh.n3w-t1-core-updater-target/2"
PRODUCT_INTENT_REQUEST_SCHEMA = "gh.n3w-t1-ota-product-intent-request/1"
PRODUCT_INTENT_SCHEMA = "gh.n3w-t1-ota-product-intent/1"
PRODUCT_INTENT_REASONS_SCHEMA = "gh.n3w-t1-ota-product-intent/2"
PRODUCT_INTENT_REASONS_OPERATION = "offers_with_reasons"
JOURNAL_LIMIT_UNAVAILABLE_REASON = "journal_limit_reached"
_UNCERTAIN_IPC_ERROR_CODES = frozenset({"ota_ipc_response_invalid", "ota_ipc_unavailable"})
PRODUCT_INTENT_COMPONENTS = ("manager", "broker")
PRODUCT_INTENT_ACTIONS = ("CHECK", "PREPARE", "INSTALL", "UPGRADE")
HOMEASSISTANT_COMPONENT = "homeassistant"
HOMEASSISTANT_PLATFORM = "linux/arm64"

_VERSION_RE = re.compile(r"^[0-9]{4}\.[0-9]{1,2}\.[0-9]{1,3}$")
_RELEASE_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{2,127}$")
_SHA256_RE = re.compile(r"^[0-9a-f]{64}$")
_GIT_SHA_RE = re.compile(r"^[0-9a-f]{40}$")
_IMAGE_RE = re.compile(
    r"^local/n3w-homeassistant:(?P<version>[0-9]{4}\.[0-9]{1,2}\.[0-9]{1,3})-"
    r"(?P<revision>[0-9a-f]{8,64})$"
)

_IDLE_PHASES = {
    "DISCOVERED",
    "READY_TO_INSTALL",
    "COMMITTED",
    "ROLLED_BACK",
    "ERROR",
}
_IN_PROGRESS_PHASES = {
    "RECOVERING",
    "PREPARE_REQUESTED",
    "USB_QUALIFIED_FORMATTED_BOUND",
    "USB_QUALIFIED_BOUND",
    "TARGET_DOWNLOADING_VERIFYING",
    "INSTALL_REQUESTED_REVALIDATING",
    "PREDECESSOR_RECOVERY_PREPARING",
    "HA_QUIESCED_DATA_BACKUP_PREPARING",
    "RECOVERY_ADMISSION_COMPLETE",
    "LIVE_AUTHORIZATION_CLAIMED",
    "INTERNAL_PREDECESSOR_CAPACITY_RELEASED",
    "TARGET_INSTALLED_STARTED",
    "TARGET_ACCEPTANCE",
}
_ALLOWED_PHASES = _IDLE_PHASES | _IN_PROGRESS_PHASES
_PREPARE_RETRYABLE_ERROR_CODES = frozenset({
    "ha_usb_target_space_insufficient",
    "ha_usb_predecessor_space_insufficient",
})


class ApprovedManifestProvider(Protocol):
    def get_approved_homeassistant_manifest(self) -> Mapping[str, Any] | None:
        """Return one provider-verified approved manifest envelope, or None."""


class OtaIntentSink(Protocol):
    def submit_homeassistant_ota_intent(self, intent: OtaControlIntent) -> None:
        """Submit a validated, non-privileged intent to the next bounded layer."""


class OtaRuntimeStateProvider(Protocol):
    def get_homeassistant_ota_runtime_state(self) -> OtaRuntimeSnapshot:
        """Return the current public OTA transaction projection."""


class ProductArchivedTerminal(TypedDict):
    transaction_status: str
    phase: str


class ProductComponentStatus(TypedDict):
    transaction_status: str
    phase: str | None
    recovery_required: bool | None
    media_state: str
    running: bool | None
    running_image_tag: str | None
    archive_state_available: NotRequired[bool]
    archived_terminal: NotRequired[ProductArchivedTerminal | None]
    bound_media_presence: NotRequired[str]
    bound_media_mounts: NotRequired[str]


PRODUCT_COMPONENT_NAMES = {"manager": "Manager", "homeassistant": "Home Assistant", "broker": "Broker"}
_TERMINAL_MESSAGES = {
    "COMMITTED": "升级成功",
    "ROLLED_BACK": "升级失败，已恢复升级前的版本",
    "PREPARE_REJECTED": "升级未开始",
}
_RECOVERY_STATUSES = {"ROLLING_BACK", "RECOVERING", "FAILED_EMERGENCY"}


def product_component_message(record: ProductComponentStatus, *, active: bool) -> str | None:
    status = record["transaction_status"]
    if active:
        # HA's USB ledger can keep ACTIVE while recording a pending recovery.
        ha_recovery_pending = (
            status == "ACTIVE"
            and record["media_state"] == "BINDING_RECORDED"
            and record["recovery_required"] is True
        )
        if status in _RECOVERY_STATUSES or ha_recovery_pending:
            if record.get("bound_media_presence") == "NOT_OBSERVED":
                return "正在恢复，请插回本次升级使用的 U 盘"
            return "正在恢复"
        if record["media_state"] == "CAPACITY_BLOCKED":
            return "等待 U 盘空间"
        if record["media_state"] == "AWAITING_BINDING":
            return "等待本次升级使用的 U 盘"
        if record["phase"] in {"U4_READY_TO_INSTALL", "B3_READY_TO_INSTALL"}:
            return "准备完成，等待安装"
        if record["phase"] in {"U3_TARGET_DOWNLOADING_VERIFYING", "B2_TARGET_STAGING_VERIFYING"}:
            return "正在下载并校验更新"
        return "升级进行中"
    if status in _TERMINAL_MESSAGES:
        return _TERMINAL_MESSAGES[status]
    archived = record.get("archived_terminal")
    if status == "IDLE" and archived is not None:
        return f"上次{_TERMINAL_MESSAGES[archived['transaction_status']]}"
    return None


class ProductOtaStatus(TypedDict):
    schema: str
    transaction_state_available: bool
    active_component: str | None
    latest_component: NotRequired[str | None]
    components: dict[str, ProductComponentStatus]


class ProductOtaStatusProvider(Protocol):
    def get_product_ota_status(self) -> ProductOtaStatus:
        """Read the public status of all three components from the host."""


class ProductOffer(TypedDict):
    offer_id: str
    release_id: str
    target_tag: str
    next_action: str | None
    last_result: str | None
    unavailable_reason: NotRequired[str | None]


class ProductIntentPanel(TypedDict):
    schema: str
    offers: dict[str, ProductOffer]
    usb_eject_state: str


class ProductIntentProvider(Protocol):
    def get_product_intent_panel(self) -> ProductIntentPanel: ...

    def submit_product_intent(self, component: str, offer_id: str, action: str) -> None: ...


class OtaControlError(ValueError):
    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


@dataclass(frozen=True, slots=True)
class ApprovedManifest:
    manifest_schema_supported: bool
    approval_status: str
    component: str
    version: str
    platform: str
    target_archive_size_bytes: int
    target_archive_sha256: str
    target_image_identity: str
    release_identity: str
    verification_status: str


@dataclass(frozen=True, slots=True)
class OtaRuntimeSnapshot:
    phase: str = "DISCOVERED"
    progress_percent: int | None = None
    error_code: str | None = None
    installed_version: str | None = None

    def validate(self) -> OtaRuntimeSnapshot:
        if self.phase not in _ALLOWED_PHASES:
            raise OtaControlError("ota_runtime_phase_invalid")
        if self.progress_percent is not None and (
            type(self.progress_percent) is not int
            or not 0 <= self.progress_percent <= 100
        ):
            raise OtaControlError("ota_runtime_progress_invalid")
        if self.error_code is not None:
            _require_public_error_code(self.error_code)
        if self.installed_version is not None:
            _stable_version(self.installed_version, code="ota_runtime_installed_version_invalid")
        return self


@dataclass(frozen=True, slots=True)
class OtaStatus:
    installed_version: str
    latest_approved_version: str
    update_available: bool
    ota_phase: str
    progress_percent_or_null: int | None
    ready_to_install: bool
    in_progress: bool
    error_code_or_null: str | None


@dataclass(frozen=True, slots=True)
class ProductOtaSnapshot:
    status: ProductOtaStatus
    observed_at: datetime


@dataclass(frozen=True, slots=True)
class OtaProjection:
    manifest: ApprovedManifest | None
    status: OtaStatus
    product_status: ProductOtaSnapshot | None = None
    product_intents: ProductIntentPanel | None = None
    receipt_pending_component: str | None = None


@dataclass(frozen=True, slots=True)
class OtaControlIntent:
    action: str
    target_release_id: str


def _require_public_error_code(value: str) -> str:
    if not re.fullmatch(r"[a-z0-9_]{3,96}", value):
        raise OtaControlError("ota_error_code_invalid")
    return value


def _require_exact_keys(
    value: Mapping[str, Any],
    expected: set[str],
    *,
    code: str,
) -> None:
    if set(value) != expected:
        raise OtaControlError(code)


def _mapping(value: object, *, code: str) -> Mapping[str, Any]:
    if not isinstance(value, Mapping):
        raise OtaControlError(code)
    if not all(isinstance(key, str) for key in value):
        raise OtaControlError(code)
    return value


def _sha256(value: object, *, code: str) -> str:
    if not isinstance(value, str) or _SHA256_RE.fullmatch(value) is None:
        raise OtaControlError(code)
    return value


def _git_sha(value: object, *, code: str) -> str:
    if not isinstance(value, str) or _GIT_SHA_RE.fullmatch(value) is None:
        raise OtaControlError(code)
    return value


def _stable_version(value: object, *, code: str = "approved_manifest_version_invalid") -> str:
    if not isinstance(value, str) or _VERSION_RE.fullmatch(value) is None:
        raise OtaControlError(code)
    return value


def _release_identity(value: object, *, code: str = "approved_manifest_release_invalid") -> str:
    if not isinstance(value, str) or _RELEASE_ID_RE.fullmatch(value) is None:
        raise OtaControlError(code)
    return value


def compare_versions(left: str, right: str) -> int:
    left_parts = tuple(int(part) for part in _stable_version(left).split("."))
    right_parts = tuple(int(part) for part in _stable_version(right).split("."))
    return (left_parts > right_parts) - (left_parts < right_parts)


def normalize_approved_manifest(document: Mapping[str, Any]) -> ApprovedManifest:
    envelope = _mapping(document, code="approved_manifest_invalid")
    _require_exact_keys(
        envelope,
        {
            "schema",
            "approval_status",
            "signature_status",
            "validity_status",
            "verification_status",
            "version",
            "release_identity",
            "target_archive_size_bytes",
            "target",
        },
        code="approved_manifest_fields_invalid",
    )
    if envelope["schema"] != APPROVED_MANIFEST_SCHEMA:
        raise OtaControlError("approved_manifest_schema_unsupported")
    if envelope["approval_status"] != "APPROVED":
        raise OtaControlError("approved_manifest_not_approved")
    if envelope["signature_status"] != "VERIFIED":
        raise OtaControlError("approved_manifest_signature_unverified")
    if envelope["validity_status"] != "VALID":
        raise OtaControlError("approved_manifest_expired_or_invalid")
    if envelope["verification_status"] != "PASS":
        raise OtaControlError("approved_manifest_verification_failed")

    version = _stable_version(envelope["version"])
    release_identity = _release_identity(envelope["release_identity"])
    size = envelope["target_archive_size_bytes"]
    if type(size) is not int or size <= 0 or size > 8 * 1024 * 1024 * 1024:
        raise OtaControlError("approved_manifest_archive_size_invalid")

    target = _mapping(envelope["target"], code="approved_manifest_target_invalid")
    _require_exact_keys(
        target,
        {
            "schema",
            "component",
            "mutation_profile",
            "target_image_ref",
            "target_platform",
            "target_archive_sha256",
            "artifact_identity",
            "expected_predecessor_image_ref",
            "rollback_compatible",
            "compatibility_evidence",
            "a1_classification_sha256",
        },
        code="approved_manifest_target_fields_invalid",
    )
    if target["schema"] != TARGET_MANIFEST_SCHEMA:
        raise OtaControlError("approved_manifest_target_schema_unsupported")
    if target["component"] != HOMEASSISTANT_COMPONENT:
        raise OtaControlError("approved_manifest_component_invalid")
    if target["mutation_profile"] != "IMAGE_ONLY_V1":
        raise OtaControlError("approved_manifest_mutation_profile_invalid")
    if target["target_platform"] != HOMEASSISTANT_PLATFORM:
        raise OtaControlError("approved_manifest_platform_invalid")
    if target["rollback_compatible"] is not True:
        raise OtaControlError("approved_manifest_rollback_contract_invalid")

    image_ref = target["target_image_ref"]
    if not isinstance(image_ref, str):
        raise OtaControlError("approved_manifest_target_image_invalid")
    image_match = _IMAGE_RE.fullmatch(image_ref)
    if image_match is None or image_match.group("version") != version:
        raise OtaControlError("approved_manifest_target_image_invalid")

    target_sha = _sha256(
        target["target_archive_sha256"],
        code="approved_manifest_target_sha256_invalid",
    )
    _sha256(
        target["a1_classification_sha256"],
        code="approved_manifest_classification_sha256_invalid",
    )

    artifact = _mapping(
        target["artifact_identity"],
        code="approved_manifest_artifact_identity_invalid",
    )
    _require_exact_keys(
        artifact,
        {"artifact_id", "artifact_digest_sha256", "artifact_name"},
        code="approved_manifest_artifact_fields_invalid",
    )
    if type(artifact["artifact_id"]) is not int or artifact["artifact_id"] <= 0:
        raise OtaControlError("approved_manifest_artifact_id_invalid")
    _sha256(
        artifact["artifact_digest_sha256"],
        code="approved_manifest_artifact_digest_invalid",
    )
    if not isinstance(artifact["artifact_name"], str) or not artifact["artifact_name"]:
        raise OtaControlError("approved_manifest_artifact_name_invalid")

    predecessor = target["expected_predecessor_image_ref"]
    if not isinstance(predecessor, str) or _IMAGE_RE.fullmatch(predecessor) is None:
        raise OtaControlError("approved_manifest_predecessor_invalid")

    compatibility = _mapping(
        target["compatibility_evidence"],
        code="approved_manifest_compatibility_invalid",
    )
    _require_exact_keys(
        compatibility,
        {
            "schema",
            "mutation_profile",
            "peer_contracts_compatible",
            "persistent_schema_compatible",
            "review_evidence_sha256",
            "predecessor_source_head",
            "target_source_head",
        },
        code="approved_manifest_compatibility_fields_invalid",
    )
    if compatibility["schema"] != "gh.n3w-t1-core-updater-compatibility/1":
        raise OtaControlError("approved_manifest_compatibility_schema_invalid")
    if compatibility["mutation_profile"] != "IMAGE_ONLY_V1":
        raise OtaControlError("approved_manifest_compatibility_profile_invalid")
    if compatibility["peer_contracts_compatible"] is not True:
        raise OtaControlError("approved_manifest_peer_contract_invalid")
    if compatibility["persistent_schema_compatible"] is not True:
        raise OtaControlError("approved_manifest_persistent_schema_invalid")
    _sha256(
        compatibility["review_evidence_sha256"],
        code="approved_manifest_review_evidence_invalid",
    )
    for key in ("predecessor_source_head", "target_source_head"):
        _git_sha(
            compatibility[key],
            code="approved_manifest_source_identity_invalid",
        )

    return ApprovedManifest(
        manifest_schema_supported=True,
        approval_status="APPROVED",
        component=HOMEASSISTANT_COMPONENT,
        version=version,
        platform=HOMEASSISTANT_PLATFORM,
        target_archive_size_bytes=size,
        target_archive_sha256=target_sha,
        target_image_identity=image_ref,
        release_identity=release_identity,
        verification_status="PASS",
    )


def _no_duplicate_object(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    result: dict[str, Any] = {}
    for key, value in pairs:
        if key in result:
            raise OtaControlError("ota_intent_duplicate_field")
        result[key] = value
    return result


def _decode_intent(payload: bytes | bytearray | memoryview | str) -> dict[str, Any]:
    if isinstance(payload, str):
        payload_bytes = payload.encode("utf-8")
    else:
        try:
            payload_bytes = bytes(payload)
        except (TypeError, ValueError) as error:
            raise OtaControlError("ota_intent_payload_invalid") from error
    if not payload_bytes or len(payload_bytes) > 4096:
        raise OtaControlError("ota_intent_payload_invalid")
    try:
        raw = payload_bytes.decode("utf-8")
        document = json.loads(raw, object_pairs_hook=_no_duplicate_object)
    except OtaControlError:
        raise
    except (UnicodeDecodeError, json.JSONDecodeError, RecursionError) as error:
        raise OtaControlError("ota_intent_payload_invalid") from error
    if not isinstance(document, dict):
        raise OtaControlError("ota_intent_payload_invalid")
    return document


def parse_control_intent(
    payload: bytes | bytearray | memoryview | str,
    *,
    expected_release_identity: str,
) -> OtaControlIntent:
    return _parse_ha_intent(_decode_intent(payload), expected_release_identity)


def _parse_ha_intent(document: dict[str, Any], expected_release_identity: str) -> OtaControlIntent:
    _require_exact_keys(
        document,
        {"action", "target_release_id"},
        code="ota_intent_fields_invalid",
    )
    action = document["action"]
    if action not in ("PREPARE", "INSTALL", "STATUS"):
        raise OtaControlError("ota_intent_action_invalid")
    release = _release_identity(
        document["target_release_id"],
        code="ota_intent_release_invalid",
    )
    if release != expected_release_identity:
        raise OtaControlError("ota_intent_release_mismatch")
    return OtaControlIntent(action=action, target_release_id=release)


class T1OtaManager:
    def __init__(
        self,
        *,
        installed_version: str,
        manifest_provider: ApprovedManifestProvider,
        intent_sink: OtaIntentSink | None = None,
        runtime_state_provider: OtaRuntimeStateProvider | None = None,
        product_status_provider: ProductOtaStatusProvider | None = None,
        product_intent_provider: ProductIntentProvider | None = None,
    ) -> None:
        self.installed_version = _stable_version(
            installed_version,
            code="installed_version_invalid",
        )
        self.manifest_provider = manifest_provider
        self.intent_sink = intent_sink
        self.runtime_state_provider = runtime_state_provider
        self.product_status_provider = product_status_provider
        self.product_intent_provider = product_intent_provider
        self._pending_receipt: tuple[str, str, str | None, float] | None = None

    def _manifest(self) -> ApprovedManifest:
        try:
            document = self.manifest_provider.get_approved_homeassistant_manifest()
        except OtaControlError:
            raise
        except Exception as error:
            raise OtaControlError("approved_manifest_provider_failed") from error
        if document is None:
            raise OtaControlError("approved_manifest_unavailable")
        return normalize_approved_manifest(document)

    def _runtime(self) -> OtaRuntimeSnapshot:
        if self.runtime_state_provider is None:
            return OtaRuntimeSnapshot()
        try:
            snapshot = self.runtime_state_provider.get_homeassistant_ota_runtime_state()
        except OtaControlError:
            raise
        except Exception as error:
            raise OtaControlError("ota_runtime_state_provider_failed") from error
        if not isinstance(snapshot, OtaRuntimeSnapshot):
            raise OtaControlError("ota_runtime_state_invalid")
        return snapshot.validate()

    def _status(
        self,
        *,
        manifest: ApprovedManifest | None,
        runtime: OtaRuntimeSnapshot,
    ) -> OtaStatus:
        installed = runtime.installed_version or self.installed_version
        latest = manifest.version if manifest else installed
        return OtaStatus(
            installed_version=installed,
            latest_approved_version=latest,
            update_available=compare_versions(latest, installed) > 0,
            ota_phase=runtime.phase,
            progress_percent_or_null=runtime.progress_percent,
            ready_to_install=manifest is not None and runtime.phase == "READY_TO_INSTALL",
            in_progress=(
                runtime.phase in _IN_PROGRESS_PHASES
                and runtime.error_code not in _PREPARE_RETRYABLE_ERROR_CODES
            ),
            error_code_or_null=runtime.error_code,
        )

    def _reconcile_pending_receipt(
        self,
        product_status: ProductOtaSnapshot | None,
        product_intents: ProductIntentPanel | None,
    ) -> str | None:
        if self._pending_receipt is None:
            return None
        comp, oid, prior, created = self._pending_receipt
        status = product_status.status if product_status else None
        active = status["active_component"] if status and status["transaction_state_available"] else None
        offer = product_intents["offers"].get(comp) if product_intents else None
        if (
            active == comp
            or time.monotonic() - created >= 30
            or (product_intents is not None and (
                not offer or offer["offer_id"] != oid or offer["last_result"] != prior
            ))
        ):
            self._pending_receipt = None
            return None
        return None if active else comp

    def project(self) -> OtaProjection:
        product_intents = None
        if self.product_intent_provider is not None:
            # Keep the current HA and read-only status available on older hosts.
            with suppress(OtaControlError):
                product_intents = self.product_intent_provider.get_product_intent_panel()
        product_status = None
        if self.product_status_provider is not None:
            try:
                status = self.product_status_provider.get_product_ota_status()
                product_status = ProductOtaSnapshot(status, datetime.now(UTC))
            except Exception:
                # The optional projection can fail independently of the HA controls.
                pass
        receipt_pending = self._reconcile_pending_receipt(product_status, product_intents)
        try:
            runtime = self._runtime()
        except OtaControlError as error:
            return OtaProjection(
                manifest=None,
                status=self._status(
                    manifest=None,
                    runtime=OtaRuntimeSnapshot(phase="ERROR", error_code=error.code),
                ),
                product_status=product_status,
                product_intents=product_intents,
                receipt_pending_component=receipt_pending,
            )
        try:
            manifest = self._manifest()
        except OtaControlError as error:
            manifest = None
            if runtime.phase == "DISCOVERED":
                runtime = OtaRuntimeSnapshot(
                    phase="ERROR", error_code=error.code, installed_version=runtime.installed_version,
                )
        return OtaProjection(
            manifest=manifest,
            status=self._status(manifest=manifest, runtime=runtime),
            product_status=product_status,
            product_intents=product_intents,
            receipt_pending_component=receipt_pending,
        )

    def handle_control(
        self,
        payload: bytes | bytearray | memoryview | str,
    ) -> OtaControlIntent:
        document = _decode_intent(payload)
        if document.get("schema") == PRODUCT_INTENT_REQUEST_SCHEMA:
            return self._handle_product_control(document)
        manifest = self._manifest()
        runtime = self._runtime()
        status = self._status(manifest=manifest, runtime=runtime)
        intent = _parse_ha_intent(document, manifest.release_identity)

        if intent.action == "STATUS":
            return intent
        if not status.update_available:
            raise OtaControlError("ota_update_not_available")
        if status.in_progress:
            raise OtaControlError("ota_transaction_in_progress")
        if intent.action == "PREPARE":
            if status.ready_to_install:
                raise OtaControlError("ota_already_ready_to_install")
        elif not status.ready_to_install:
            raise OtaControlError("ota_install_not_ready")

        if self.intent_sink is None:
            raise OtaControlError("ota_intent_sink_unavailable")
        try:
            self.intent_sink.submit_homeassistant_ota_intent(intent)
        except Exception as error:
            raise OtaControlError("ota_intent_sink_failed") from error
        return intent

    def _handle_product_control(self, document: dict[str, Any]) -> OtaControlIntent:
        _require_exact_keys(document, {"schema", "component", "offer_id", "action"},
                            code="ota_product_intent_fields_invalid")
        component, action = document["component"], document["action"]
        if component not in PRODUCT_INTENT_COMPONENTS or action not in PRODUCT_INTENT_ACTIONS:
            raise OtaControlError("ota_product_intent_fields_invalid")
        offer_id = _sha256(document["offer_id"], code="ota_product_intent_offer_invalid")
        if self.product_intent_provider is None:
            raise OtaControlError("ota_product_intent_unavailable")
        # A lost multi-step reply may leave the previous step visible on readback.
        prior = {"PREPARE": "CHECKED", "INSTALL": "PREPARED"}.get(action)
        if prior is not None:
            with suppress(OtaControlError):
                offer = self.product_intent_provider.get_product_intent_panel()["offers"].get(component)
                if offer and offer["offer_id"] == offer_id:
                    prior = offer["last_result"]
        try:
            self.product_intent_provider.submit_product_intent(component, offer_id, action)
        except OtaControlError as error:
            if error.code in _UNCERTAIN_IPC_ERROR_CODES:
                self._pending_receipt = (component, offer_id, prior, time.monotonic())
            raise
        if self._pending_receipt is not None and self._pending_receipt[0] == component:
            self._pending_receipt = None
        return OtaControlIntent(action, offer_id)
