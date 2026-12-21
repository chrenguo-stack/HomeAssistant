from __future__ import annotations

import base64
import binascii
import json
import threading
from dataclasses import dataclass
from datetime import UTC, datetime
from importlib.resources import files
from typing import Any, Literal

from jsonschema import Draft202012Validator, FormatChecker

from .ingest import PublishMessage, TelemetryProcessor
from .n3l_router import (
    TS1_DEFAULT_ERROR_S,
    TS1_DEFAULT_MAX_AGE_S,
    CmdAckHandlingResult,
    CommandDispatchResult,
    GatewayHeartbeatResult,
    HandoverResult,
    N3lRouter,
    TimeSyncIssueResult,
)
from .n3l_wire import (
    CMD_MAX_WINDOW_S,
    KEY_LEN,
    CmdAckBody,
    FrameType,
    HandoverBody,
    N3lAuthError,
    N3lFrameFormatError,
    N3lPayloadError,
    N3lWireError,
    TelemBody,
    decode_frame,
    peek_frame_header,
    telem_to_canonical_payload,
)
from .n3w_canonical_ingress import N3wCanonicalIngressCoordinator
from .topics import parse_gateway_frame_topic, parse_gateway_status_topic

N3lIngressStatus = Literal["accepted", "duplicate", "rejected"]


@dataclass(frozen=True, slots=True)
class N3lGatewayStatusResult:
    status: Literal["accepted", "rejected"]
    gateway_id: str | None
    code: str | None = None
    detail: str | None = None
    heartbeat: GatewayHeartbeatResult | None = None


@dataclass(frozen=True, slots=True)
class N3lIngressResult:
    status: N3lIngressStatus
    frame_type: str | None
    gateway_id: str | None
    node_id: str | None
    messages: tuple[PublishMessage, ...] = ()
    code: str | None = None
    detail: str | None = None
    dedup_key: tuple[str, str, int] | None = None
    ack_result: CmdAckHandlingResult | None = None
    handover_result: HandoverResult | None = None


def _load_packaged_schema(filename: str) -> Draft202012Validator:
    schema_path = files("greenhouse_manager").joinpath(f"schemas/{filename}")
    with schema_path.open("r", encoding="utf-8") as handle:
        schema = json.load(handle)
    return Draft202012Validator(schema, format_checker=FormatChecker())


def _parse_json_object(payload: bytes | str) -> tuple[dict[str, Any] | None, str | None]:
    try:
        text = payload.decode("utf-8") if isinstance(payload, bytes) else payload
        document = json.loads(text)
    except (UnicodeDecodeError, json.JSONDecodeError, TypeError) as exc:
        return (None, f"invalid JSON payload: {exc}")
    if not isinstance(document, dict):
        return (None, "payload must be a JSON object")
    return (document, None)


def _validate_document(
    validator: Draft202012Validator, document: dict[str, Any]
) -> str | None:
    errors = sorted(
        validator.iter_errors(document),
        key=lambda error: list(error.absolute_path),
    )
    if not errors:
        return None
    first = errors[0]
    path = ".".join(str(part) for part in first.absolute_path) or "$"
    return f"schema validation failed at {path}: {first.message}"


def peek_gateway_frame_schema(payload: bytes | str) -> str | None:
    """Return the JSON `schema` field of a gateway frame envelope, if readable."""
    document, _err = _parse_json_object(payload)
    if document is None:
        return None
    schema = document.get("schema")
    return schema if isinstance(schema, str) else None


class N3lIngressCoordinator:
    """Coordinate N3-L gateway status/frame ingress with canonical telemetry & TS1 control."""

    def __init__(
        self,
        *,
        router: N3lRouter,
        processor: TelemetryProcessor,
        canonical: N3wCanonicalIngressCoordinator | None = None,
        cluster_link_key: bytes | None = None,
    ) -> None:
        if processor.system_id != router.system_id:
            raise ValueError("system_id_mismatch")
        if cluster_link_key is not None and (
            not isinstance(cluster_link_key, bytes) or len(cluster_link_key) != KEY_LEN
        ):
            raise ValueError("cluster_link_key must be 32 bytes")
        self.router = router
        self.processor = processor
        self.canonical = canonical
        self.cluster_link_key = cluster_link_key
        self.system_id = router.system_id
        self._lock = threading.RLock()

        self._frame_validator = _load_packaged_schema("gh.lora.frame-1.schema.json")
        self._gw_status_validator = _load_packaged_schema("gh.lora.gw-status-1.schema.json")
        self._tx_validator = _load_packaged_schema("gh.lora.tx-1.schema.json")

    def _validate_tx_payload(self, payload: dict[str, Any]) -> None:
        err = _validate_document(self._tx_validator, payload)
        if err is not None:
            raise ValueError(f"Generated gh.lora.tx/1 payload failed validation: {err}")

    def process_gateway_status(
        self,
        topic: str,
        payload: bytes | str,
        *,
        received_at: datetime | None = None,
    ) -> N3lGatewayStatusResult:
        observed_at = received_at or datetime.now(UTC)
        try:
            parsed_topic = parse_gateway_status_topic(topic)
        except ValueError as exc:
            return N3lGatewayStatusResult(
                status="rejected",
                gateway_id=None,
                code="topic_invalid",
                detail=str(exc),
            )
        if parsed_topic.system_id != self.system_id:
            return N3lGatewayStatusResult(
                status="rejected",
                gateway_id=parsed_topic.gateway_id,
                code="gateway_system_mismatch",
            )

        document, json_err = _parse_json_object(payload)
        if document is None:
            return N3lGatewayStatusResult(
                status="rejected",
                gateway_id=parsed_topic.gateway_id,
                code="payload_invalid",
                detail=json_err,
            )

        schema_err = _validate_document(self._gw_status_validator, document)
        if schema_err is not None:
            return N3lGatewayStatusResult(
                status="rejected",
                gateway_id=parsed_topic.gateway_id,
                code="schema_validation_failed",
                detail=schema_err,
            )

        if document["gateway_id"] != parsed_topic.gateway_id:
            return N3lGatewayStatusResult(
                status="rejected",
                gateway_id=parsed_topic.gateway_id,
                code="gateway_id_mismatch",
            )

        with self._lock:
            hb = self.router.record_gateway_heartbeat(
                system_id=parsed_topic.system_id,
                gateway_id=parsed_topic.gateway_id,
                short_addr=int(document["short_addr"]),
                uptime_s=int(document["uptime_s"]),
                accepting_nodes=bool(document["accepting_nodes"]),
                mains_powered=bool(document["mains_powered"]),
                radio_healthy=bool(document["radio_healthy"]),
                active_children=tuple(str(item) for item in document["active_children"]),
                tx_queue_depth=int(document.get("tx_queue_depth", 0)),
                dropped_frames=int(document.get("dropped_frames", 0)),
                fw_version=(
                    str(document["fw_version"]) if "fw_version" in document else None
                ),
                now=observed_at,
            )
        if hb.status != "accepted":
            return N3lGatewayStatusResult(
                status="rejected",
                gateway_id=parsed_topic.gateway_id,
                code=hb.code,
                heartbeat=hb,
            )
        return N3lGatewayStatusResult(
            status="accepted",
            gateway_id=parsed_topic.gateway_id,
            heartbeat=hb,
        )

    def process_gateway_frame(
        self,
        topic: str,
        payload: bytes | str,
        *,
        received_at: datetime | None = None,
    ) -> N3lIngressResult:
        observed_at = received_at or datetime.now(UTC)
        try:
            parsed_topic = parse_gateway_frame_topic(topic)
        except ValueError as exc:
            return N3lIngressResult(
                status="rejected",
                frame_type=None,
                gateway_id=None,
                node_id=None,
                code="topic_invalid",
                detail=str(exc),
            )
        if parsed_topic.system_id != self.system_id:
            return N3lIngressResult(
                status="rejected",
                frame_type=None,
                gateway_id=parsed_topic.gateway_id,
                node_id=parsed_topic.node_id,
                code="gateway_system_mismatch",
            )

        document, json_err = _parse_json_object(payload)
        if document is None:
            return N3lIngressResult(
                status="rejected",
                frame_type=None,
                gateway_id=parsed_topic.gateway_id,
                node_id=parsed_topic.node_id,
                code="payload_invalid",
                detail=json_err,
            )

        schema_err = _validate_document(self._frame_validator, document)
        if schema_err is not None:
            return N3lIngressResult(
                status="rejected",
                frame_type=None,
                gateway_id=parsed_topic.gateway_id,
                node_id=parsed_topic.node_id,
                code="schema_validation_failed",
                detail=schema_err,
            )

        if document["gateway_id"] != parsed_topic.gateway_id:
            return N3lIngressResult(
                status="rejected",
                frame_type=None,
                gateway_id=parsed_topic.gateway_id,
                node_id=parsed_topic.node_id,
                code="gateway_id_mismatch",
            )
        if document["node_id"] != parsed_topic.node_id:
            return N3lIngressResult(
                status="rejected",
                frame_type=None,
                gateway_id=parsed_topic.gateway_id,
                node_id=parsed_topic.node_id,
                code="node_id_mismatch",
            )

        with self._lock:
            allowed, reason, _gw_lease = self.router.authorize_gateway(
                parsed_topic.gateway_id,
                system_id=parsed_topic.system_id,
                now=observed_at,
            )
            if not allowed:
                return N3lIngressResult(
                    status="rejected",
                    frame_type=None,
                    gateway_id=parsed_topic.gateway_id,
                    node_id=parsed_topic.node_id,
                    code=reason,
                )

            try:
                raw_frame = base64.b64decode(document["frame_b64"], validate=True)
            except (ValueError, binascii.Error) as exc:
                return N3lIngressResult(
                    status="rejected",
                    frame_type=None,
                    gateway_id=parsed_topic.gateway_id,
                    node_id=parsed_topic.node_id,
                    code="invalid_frame_b64",
                    detail=str(exc),
                )

            try:
                header = peek_frame_header(raw_frame)
            except N3lFrameFormatError as exc:
                return N3lIngressResult(
                    status="rejected",
                    frame_type=None,
                    gateway_id=parsed_topic.gateway_id,
                    node_id=parsed_topic.node_id,
                    code=exc.code,
                    detail=exc.detail,
                )

            node = self.router.get_node(parsed_topic.node_id)
            if node is None:
                return N3lIngressResult(
                    status="rejected",
                    frame_type=header.frame_type.name.lower(),
                    gateway_id=parsed_topic.gateway_id,
                    node_id=parsed_topic.node_id,
                    code="unknown_lora_node",
                )
            if header.src_short != node.lora_short_addr:
                return N3lIngressResult(
                    status="rejected",
                    frame_type=header.frame_type.name.lower(),
                    gateway_id=parsed_topic.gateway_id,
                    node_id=parsed_topic.node_id,
                    code="src_short_mismatch",
                )
            if header.key_epoch != node.lora_key_epoch:
                return N3lIngressResult(
                    status="rejected",
                    frame_type=header.frame_type.name.lower(),
                    gateway_id=parsed_topic.gateway_id,
                    node_id=parsed_topic.node_id,
                    code="key_epoch_mismatch",
                )

            if header.frame_type is FrameType.TELEM:
                return self._handle_telem(
                    raw_frame=raw_frame,
                    gateway_id=parsed_topic.gateway_id,
                    node_id=node.node_id,
                    node_root_key=node.node_root_key,
                    observed_at=observed_at,
                )
            if header.frame_type is FrameType.CMD_ACK:
                return self._handle_cmd_ack(
                    raw_frame=raw_frame,
                    gateway_id=parsed_topic.gateway_id,
                    node_id=node.node_id,
                    node_root_key=node.node_root_key,
                    observed_at=observed_at,
                )
            if header.frame_type is FrameType.HANDOVER:
                return self._handle_handover(
                    raw_frame=raw_frame,
                    gateway_id=parsed_topic.gateway_id,
                    node_id=node.node_id,
                    observed_at=observed_at,
                )

            return N3lIngressResult(
                status="rejected",
                frame_type=header.frame_type.name.lower(),
                gateway_id=parsed_topic.gateway_id,
                node_id=parsed_topic.node_id,
                code="unsupported_uplink_frame_type",
            )

    def _handle_telem(
        self,
        *,
        raw_frame: bytes,
        gateway_id: str,
        node_id: str,
        node_root_key: bytes,
        observed_at: datetime,
    ) -> N3lIngressResult:
        try:
            decoded = decode_frame(
                raw_frame,
                system_id=self.system_id,
                root_key=node_root_key,
            )
        except N3lAuthError as exc:
            return N3lIngressResult(
                status="rejected",
                frame_type="telem",
                gateway_id=gateway_id,
                node_id=node_id,
                code="frame_auth_failed",
                detail=exc.detail,
            )
        except (N3lPayloadError, N3lWireError) as exc:
            return N3lIngressResult(
                status="rejected",
                frame_type="telem",
                gateway_id=gateway_id,
                node_id=node_id,
                code=exc.code,
                detail=exc.detail,
            )

        assert isinstance(decoded.body, TelemBody)
        self.router.update_node_boot_id(node_id, decoded.header.boot_id)

        canonical_payload = telem_to_canonical_payload(
            node_id=node_id,
            header=decoded.header,
            body=decoded.body,
        )
        ingress_topic = f"gh/v1/{self.system_id}/ingress/node/{node_id}/telemetry"
        prepared = self.processor.prepare(
            ingress_topic,
            json.dumps(canonical_payload, separators=(",", ":"), sort_keys=True),
            received_at=observed_at,
        )
        if prepared.status == "rejected":
            return N3lIngressResult(
                status="rejected",
                frame_type="telem",
                gateway_id=gateway_id,
                node_id=node_id,
                code="canonical_validation_rejected",
                detail=prepared.reason,
                dedup_key=prepared.dedup_key,
            )
        assert prepared.dedup_key is not None

        if self.canonical is not None:
            decision = self.canonical.process(
                node_id=prepared.dedup_key[0],
                boot_id=prepared.dedup_key[1],
                seq=prepared.dedup_key[2],
                source="relay",
                gateway_id=gateway_id,
                now=observed_at,
            )
            if decision.status == "duplicate":
                return N3lIngressResult(
                    status="duplicate",
                    frame_type="telem",
                    gateway_id=gateway_id,
                    node_id=node_id,
                    code=decision.code,
                    dedup_key=prepared.dedup_key,
                )
            if decision.status != "accepted":
                return N3lIngressResult(
                    status="rejected",
                    frame_type="telem",
                    gateway_id=gateway_id,
                    node_id=node_id,
                    code=decision.code,
                    dedup_key=prepared.dedup_key,
                )

        if prepared.status == "duplicate":
            return N3lIngressResult(
                status="duplicate",
                frame_type="telem",
                gateway_id=gateway_id,
                node_id=node_id,
                code="canonical_duplicate",
                detail=prepared.reason,
                dedup_key=prepared.dedup_key,
            )

        assert prepared.prepared is not None
        committed = self.processor.commit_prepared(prepared.prepared)
        return N3lIngressResult(
            status=committed.status,
            frame_type="telem",
            gateway_id=gateway_id,
            node_id=node_id,
            messages=committed.messages,
            code=("canonical_duplicate" if committed.status == "duplicate" else None),
            detail=committed.reason,
            dedup_key=committed.dedup_key,
        )

    def _handle_cmd_ack(
        self,
        *,
        raw_frame: bytes,
        gateway_id: str,
        node_id: str,
        node_root_key: bytes,
        observed_at: datetime,
    ) -> N3lIngressResult:
        try:
            decoded = decode_frame(
                raw_frame,
                system_id=self.system_id,
                root_key=node_root_key,
            )
        except N3lAuthError as exc:
            return N3lIngressResult(
                status="rejected",
                frame_type="cmd_ack",
                gateway_id=gateway_id,
                node_id=node_id,
                code="frame_auth_failed",
                detail=exc.detail,
            )
        except (N3lPayloadError, N3lWireError) as exc:
            return N3lIngressResult(
                status="rejected",
                frame_type="cmd_ack",
                gateway_id=gateway_id,
                node_id=node_id,
                code=exc.code,
                detail=exc.detail,
            )

        assert isinstance(decoded.body, CmdAckBody)
        ack_result = self.router.handle_cmd_ack(
            node_id=node_id,
            gateway_id=gateway_id,
            header=decoded.header,
            body=decoded.body,
            now=observed_at,
        )
        messages: list[PublishMessage] = []
        if ack_result.ts1_tx is not None:
            self._validate_tx_payload(ack_result.ts1_tx.payload)
            messages.append(
                PublishMessage(
                    topic=ack_result.ts1_tx.topic,
                    payload=ack_result.ts1_tx.payload,
                    qos=1,
                    retain=False,
                )
            )
        status: N3lIngressStatus = (
            "accepted"
            if ack_result.status == "accepted"
            else ("duplicate" if ack_result.status == "duplicate" else "rejected")
        )
        return N3lIngressResult(
            status=status,
            frame_type="cmd_ack",
            gateway_id=gateway_id,
            node_id=node_id,
            messages=tuple(messages),
            code=ack_result.code,
            ack_result=ack_result,
        )

    def _handle_handover(
        self,
        *,
        raw_frame: bytes,
        gateway_id: str,
        node_id: str,
        observed_at: datetime,
    ) -> N3lIngressResult:
        if self.cluster_link_key is None:
            return N3lIngressResult(
                status="rejected",
                frame_type="handover",
                gateway_id=gateway_id,
                node_id=node_id,
                code="cluster_link_key_unconfigured",
            )
        try:
            decoded = decode_frame(
                raw_frame,
                system_id=self.system_id,
                root_key=self.cluster_link_key,
            )
        except N3lAuthError as exc:
            return N3lIngressResult(
                status="rejected",
                frame_type="handover",
                gateway_id=gateway_id,
                node_id=node_id,
                code="frame_auth_failed",
                detail=exc.detail,
            )
        except (N3lPayloadError, N3lWireError) as exc:
            return N3lIngressResult(
                status="rejected",
                frame_type="handover",
                gateway_id=gateway_id,
                node_id=node_id,
                code=exc.code,
                detail=exc.detail,
            )

        assert isinstance(decoded.body, HandoverBody)
        ho = self.router.accept_handover(
            node_id=node_id,
            gateway_id=gateway_id,
            header=decoded.header,
            body=decoded.body,
            now=observed_at,
        )
        return N3lIngressResult(
            status=ho.status,
            frame_type="handover",
            gateway_id=gateway_id,
            node_id=node_id,
            code=ho.code,
            handover_result=ho,
        )

    def build_command_publish(
        self,
        *,
        node_id: str,
        action_code: int,
        args: bytes = b"",
        window_s: int = CMD_MAX_WINDOW_S,
        boot_id: int | None = None,
        now: datetime | None = None,
    ) -> tuple[CommandDispatchResult, PublishMessage | None]:
        with self._lock:
            result = self.router.dispatch_command(
                node_id=node_id,
                action_code=action_code,
                args=args,
                window_s=window_s,
                boot_id=boot_id,
                now=now,
            )
        if result.status != "dispatched" or result.tx is None:
            return (result, None)
        self._validate_tx_payload(result.tx.payload)
        return (
            result,
            PublishMessage(
                topic=result.tx.topic,
                payload=result.tx.payload,
                qos=1,
                retain=False,
            ),
        )

    def build_time_sync_publish(
        self,
        *,
        node_id: str,
        boot_id: int | None = None,
        error_s: int = TS1_DEFAULT_ERROR_S,
        max_age_s: int = TS1_DEFAULT_MAX_AGE_S,
        enforce_cooldown: bool = False,
        now: datetime | None = None,
    ) -> tuple[TimeSyncIssueResult, PublishMessage | None]:
        with self._lock:
            result = self.router.issue_time_sync(
                node_id=node_id,
                boot_id=boot_id,
                error_s=error_s,
                max_age_s=max_age_s,
                enforce_cooldown=enforce_cooldown,
                now=now,
            )
        if result.status != "issued" or result.tx is None:
            return (result, None)
        self._validate_tx_payload(result.tx.payload)
        return (
            result,
            PublishMessage(
                topic=result.tx.topic,
                payload=result.tx.payload,
                qos=1,
                retain=False,
            ),
        )

    def diagnostics_snapshot(self, *, now: datetime | None = None) -> dict[str, Any]:
        """Return sanitized N3-L diagnostics snapshot without exposing any key material."""
        with self._lock:
            snap = self.router.diagnostics_snapshot(now=now)
            snap["cluster_link_key_configured"] = self.cluster_link_key is not None
            snap["canonical_replay_enabled"] = self.canonical is not None
            return snap
