from __future__ import annotations

import json
import logging
import os
import re
import stat
import threading
import time
from collections import OrderedDict
from contextlib import suppress
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import paho.mqtt.client as mqtt

from .config import Settings
from .ha_discovery import HomeAssistantDiscovery
from .ha_n3l import (
    HomeAssistantN3lSurface,
    N3lControlError,
    parse_n3l_ha_control_payload,
)
from .ha_node_ota import HomeAssistantNodeOtaSurface, parse_node_ota_install_payload
from .ha_update import HomeAssistantUpdateSurface
from .history_replay import HistoryReplayProcessor, HistoryReplayResult
from .history_store import HistoryStore
from .history_worker import HistoryReplayWorker, HistoryWorkItem
from .ingest import PublishMessage, TelemetryProcessor
from .n3l_ingress import N3lIngressCoordinator, peek_gateway_frame_schema
from .n3l_router import N3lRouter
from .n3l_wire import ActionCode
from .node_ota_http import NodeOtaDownloadServer
from .node_ota_manager import NodeOtaManager
from .pairing_intake import (
    PAIRING_HELLO_SUBSCRIPTION,
    PairingHelloProcessor,
    redacted_hardware_id,
    redacted_pairing_id,
)
from .registration import (
    NodeIdLeaseState,
    RegistrationRegistry,
    RetirementJob,
    RetirementState,
)
from .t1_ota_ipc import STATUS_URL_FILENAME, read_public_status_url
from .t1_ota_manager import OtaControlError, T1OtaManager
from .topics import (
    canonical_telemetry_subscription,
    diagnostic_topic,
    gateway_frame_subscription,
    gateway_status_subscription,
    history_replay_subscription,
    ingress_subscription,
    n3l_ha_control_subscription,
    node_ota_ha_control_subscription,
    node_ota_status_subscription,
    parse_canonical_telemetry_topic,
    parse_gateway_frame_topic,
    parse_gateway_status_topic,
    parse_history_replay_topic,
    parse_n3l_ha_control_topic,
    parse_node_ota_ha_control_topic,
    parse_node_ota_status_topic,
    parse_node_telemetry_topic,
    t1_homeassistant_ota_control_topic,
)

_LOGGER = logging.getLogger(__name__)
_OTA_SELF_TEST_REQUEST = Path("/dev/shm/n3w-ota-monitoring-request.json")
_OTA_SELF_TEST_MAX_AGE_NS = 12_000_000_000
_RETIREMENT_GATE_ACQUIRE_TIMEOUT_S = 0.5
_RETIREMENT_INFLIGHT_DRAIN_TIMEOUT_S = 5.0
_RETIREMENT_MAX_SWEEP_PASSES = 3
_MAX_PUBACK_RESULTS = 4096
_ACCEPTED_PUBACK_REASON_CODES = frozenset({0x00, 0x10})
_MISSING_PUBACK = object()
_PAHO_CLIENT_CLASS = mqtt.Client
_PAHO_MESSAGE_INFO_CLASS = mqtt.MQTTMessageInfo


def _extract_puback_reason_code(reason_code: Any) -> int | None:
    if reason_code is None or isinstance(reason_code, bool):
        return None
    if isinstance(reason_code, int):
        return reason_code
    value = getattr(reason_code, "value", None)
    if isinstance(value, int) and not isinstance(value, bool):
        return value
    return None


def _is_puback_reason_code_accepted(reason_code: Any) -> bool:
    if reason_code is None or reason_code is _MISSING_PUBACK:
        return False
    if bool(getattr(reason_code, "is_failure", False)):
        return False
    code = _extract_puback_reason_code(reason_code)
    return code in _ACCEPTED_PUBACK_REASON_CODES


@dataclass(slots=True)
class _PendingPublish:
    session_epoch: int
    info: Any


@dataclass(slots=True)
class _NodePublishGate:
    lock: threading.Lock
    epoch: int = 0
    pending_infos: list[_PendingPublish] = field(default_factory=list)


def _is_publish_info_done(info: Any) -> bool:
    if isinstance(info, mqtt.MQTTMessageInfo):
        if info.rc == mqtt.MQTT_ERR_QUEUE_SIZE:
            return True
        if info.rc in (mqtt.MQTT_ERR_SUCCESS, mqtt.MQTT_ERR_AGAIN):
            return bool(info.is_published())
        # Paho 2.2.0 keeps QoS>=1 messages with rc=MQTT_ERR_NO_CONN in
        # _out_messages and delivers them after reconnect, signaling
        # _set_as_published() without resetting info.rc back to 0.
        with info._condition:
            return bool(info._published)
    is_published = getattr(info, "is_published", None)
    if callable(is_published):
        try:
            return bool(is_published())
        except ValueError:
            return True
        except RuntimeError:
            if getattr(info, "rc", None) == mqtt.MQTT_ERR_QUEUE_SIZE:
                return True
            return bool(getattr(info, "_published", False))
    return True


def _is_paho_queued_on_error(message: PublishMessage, info: Any) -> bool:
    if message.qos <= 0:
        return False
    if getattr(info, "rc", None) == mqtt.MQTT_ERR_QUEUE_SIZE:
        return False
    if isinstance(info, mqtt.MQTTMessageInfo):
        return not _is_publish_info_done(info)
    return not _is_publish_info_done(info)


def _wait_for_publish_info(info: Any, *, timeout: float) -> bool:
    if _is_publish_info_done(info):
        return True
    if isinstance(info, mqtt.MQTTMessageInfo) and info.rc not in (
        mqtt.MQTT_ERR_SUCCESS,
        mqtt.MQTT_ERR_AGAIN,
        mqtt.MQTT_ERR_QUEUE_SIZE,
    ):
        deadline = time.monotonic() + max(timeout, 0.0)
        with info._condition:
            while not info._published:
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    break
                info._condition.wait(timeout=remaining)
            return bool(info._published)
    wait_fn = getattr(info, "wait_for_publish", None)
    if callable(wait_fn):
        with suppress(RuntimeError, ValueError):
            wait_fn(timeout=timeout)
    return _is_publish_info_done(info)


def _payload_bytes(payload: dict[str, Any] | bytes | str) -> bytes:
    if isinstance(payload, bytes):
        return payload
    if isinstance(payload, str):
        return payload.encode("utf-8")
    return json.dumps(
        payload,
        ensure_ascii=False,
        separators=(",", ":"),
        sort_keys=True,
    ).encode("utf-8")


def _now_text() -> str:
    return datetime.now(UTC).isoformat(timespec="milliseconds").replace("+00:00", "Z")


def _load_n3l_cluster_link_key(path_text: str | None) -> bytes | None:
    if not path_text:
        return None
    raw_bytes = Path(path_text).expanduser().read_bytes()
    if len(raw_bytes) == 32:
        key = raw_bytes
    else:
        hex_text = raw_bytes.decode("ascii").strip()
        if len(hex_text) != 64:
            raise ValueError("n3l_cluster_link_key_file must contain 32 raw bytes or 64 hex chars")
        key = bytes.fromhex(hex_text)
    if not any(key):
        raise ValueError("n3l_cluster_link_key_file must not be all-zero")
    return key


class ManagerMqttService:
    _puback_sequence = 0

    @property
    def client(self) -> mqtt.Client:
        return self._client

    @client.setter
    def client(self, value: mqtt.Client) -> None:
        if not hasattr(self, "_client"):
            self._client = value
            return
        with self._session_epoch_mutex():
            if self._client is not value:
                self._client = value
                self._advance_session_locked()

    def __init__(
        self,
        settings: Settings,
        *,
        ota_manager: T1OtaManager | None = None,
        node_ota_manager: NodeOtaManager | None = None,
        node_ota_server: NodeOtaDownloadServer | None = None,
        n3l_ingress: N3lIngressCoordinator | None = None,
    ) -> None:
        settings.validate()
        self.settings = settings
        self._lifecycle_lock = threading.RLock()
        self.processor = TelemetryProcessor(
            system_id=settings.system_id,
            dedup_capacity=settings.dedup_capacity,
            stale_after_s=settings.stale_after_s,
        )
        self.n3l_ingress: N3lIngressCoordinator | None = None
        self._owned_n3l_router: N3lRouter | None = None
        self._owned_n3l_replay_registry: object | None = None
        if settings.n3l_enabled:
            if n3l_ingress is not None:
                if n3l_ingress.system_id != settings.system_id:
                    raise ValueError("n3l_ingress system_id does not match manager system_id")
                self.n3l_ingress = n3l_ingress
            else:
                from .n3w_canonical_ingress import N3wCanonicalIngressCoordinator
                from .replay_registry import ReplayRegistry

                cluster_link_key = _load_n3l_cluster_link_key(settings.n3l_cluster_link_key_file)
                n3l_router = N3lRouter(
                    system_id=settings.system_id,
                    state_db_path=settings.n3l_state_db_path,
                )
                replay_registry: ReplayRegistry | None = None
                try:
                    replay_path = settings.n3l_replay_db_path
                    if replay_path is None and settings.n3l_state_db_path is not None:
                        replay_path = str(
                            Path(settings.n3l_state_db_path).with_name("n3l-replay.sqlite3")
                        )
                    canonical = None
                    if replay_path is not None:
                        replay_registry = ReplayRegistry(replay_path)
                        canonical = N3wCanonicalIngressCoordinator(
                            replay_registry=replay_registry,
                            ingress_allowed=lambda node_id: n3l_router.get_node(node_id)
                            is not None,
                        )
                    self.n3l_ingress = N3lIngressCoordinator(
                        router=n3l_router,
                        processor=self.processor,
                        canonical=canonical,
                        cluster_link_key=cluster_link_key,
                    )
                except Exception:
                    if replay_registry is not None:
                        with suppress(Exception):
                            replay_registry.close()
                    with suppress(Exception):
                        n3l_router.close()
                    raise
                self._owned_n3l_router = n3l_router
                self._owned_n3l_replay_registry = replay_registry
        self.discovery = HomeAssistantDiscovery(
            system_id=settings.system_id,
            prefix=settings.ha_discovery_prefix,
            device_name_prefix=settings.ha_device_name_prefix,
            enabled=settings.ha_discovery_enabled,
        )
        self.ota_manager = ota_manager
        self.ha_update = (
            HomeAssistantUpdateSurface(
                system_id=settings.system_id,
                prefix=settings.ha_discovery_prefix,
            )
            if ota_manager is not None and settings.ha_discovery_enabled
            else None
        )
        self.node_ota_manager = node_ota_manager
        self.node_ota_server = node_ota_server
        self.ha_node_ota = (
            HomeAssistantNodeOtaSurface(
                system_id=settings.system_id,
                prefix=settings.ha_discovery_prefix,
                device_name_prefix=settings.ha_device_name_prefix,
                enabled=settings.ha_discovery_enabled,
            )
            if node_ota_manager is not None and settings.ha_discovery_enabled
            else None
        )
        self.ha_n3l = (
            HomeAssistantN3lSurface(
                system_id=settings.system_id,
                prefix=settings.ha_discovery_prefix,
                device_name_prefix=settings.ha_device_name_prefix,
                enabled=settings.ha_discovery_enabled,
                control_enabled=settings.n3l_ha_control_enabled,
            )
            if self.n3l_ingress is not None
            and (
                settings.n3l_ha_diagnostics_enabled
                or settings.n3l_ha_control_enabled
            )
            else None
        )
        self._last_node_ota_sync_mono: float = 0.0
        self._node_publish_locks: dict[str, threading.Lock] = {}
        self._node_publish_gates: dict[str, _NodePublishGate] = {}
        self._session_epoch_lock = threading.Lock()
        self._mqtt_session_epoch: int = 0
        self._puback_results: OrderedDict[tuple[int, int, int], Any] = OrderedDict()
        self._publish_tls = threading.local()
        self.registration_registry: RegistrationRegistry | None = None
        self.pairing_processor: PairingHelloProcessor | None = None
        registration_path = Path(settings.pairing_db_path)
        if settings.pairing_intake_enabled or registration_path.exists():
            self.registration_registry = RegistrationRegistry(
                registration_path,
                pending_ttl_s=settings.pairing_pending_ttl_s,
            )
        if settings.pairing_intake_enabled:
            assert self.registration_registry is not None
            self.pairing_processor = PairingHelloProcessor(self.registration_registry)

        self.history_store: HistoryStore | None = None
        self.history_processor: HistoryReplayProcessor | None = None
        self.history_worker: HistoryReplayWorker | None = None
        if settings.history_replay_enabled:
            self.history_store = HistoryStore(
                settings.history_db_path,
                retention_days=settings.history_retention_days,
                max_records=settings.history_max_records,
                max_db_bytes=settings.history_max_db_bytes,
            )
            self.history_processor = HistoryReplayProcessor(
                system_id=settings.system_id,
                store=self.history_store,
                retention_days=settings.history_retention_days,
                max_future_skew_s=settings.history_max_future_skew_s,
                max_records_per_page=settings.history_max_records_per_page,
                max_payload_bytes=settings.history_max_payload_bytes,
            )
            self.history_worker = HistoryReplayWorker(
                processor=self.history_processor,
                on_result=self._handle_history_result,
                queue_capacity=settings.history_queue_capacity,
                max_pages_per_minute=settings.history_max_pages_per_minute,
                rate_state_capacity=settings.history_rate_state_capacity,
                rate_state_ttl_s=settings.history_rate_state_ttl_s,
                prune_interval_s=settings.history_prune_interval_s,
            )

        self.client = mqtt.Client(
            callback_api_version=mqtt.CallbackAPIVersion.VERSION2,
            client_id=settings.mqtt_client_id,
            protocol=mqtt.MQTTv5,
        )
        self.client.on_connect = self._on_connect
        self.client.on_disconnect = self._on_disconnect
        self.client.on_message = self._on_message
        self.client.on_publish = self._on_publish
        self.client.reconnect_delay_set(min_delay=1, max_delay=15)
        self.client.enable_logger(_LOGGER)

        if settings.mqtt_username and settings.mqtt_password:
            self.client.username_pw_set(settings.mqtt_username, settings.mqtt_password)
        if settings.mqtt_tls:
            self.client.tls_set(ca_certs=settings.mqtt_ca_file)

    def _publish_thread_local(self) -> threading.local:
        tls = getattr(self, "_publish_tls", None)
        if tls is None:
            with self._lifecycle_lock:
                tls = getattr(self, "_publish_tls", None)
                if tls is None:
                    tls = threading.local()
                    self._publish_tls = tls
        return tls

    def _session_epoch_mutex(self) -> threading.Lock:
        lock = getattr(self, "_session_epoch_lock", None)
        if lock is None:
            with self._lifecycle_lock:
                lock = getattr(self, "_session_epoch_lock", None)
                if lock is None:
                    lock = threading.Lock()
                    self._session_epoch_lock = lock
        return lock

    def _on_publish(
        self,
        client: mqtt.Client,
        userdata: Any,
        mid: int,
        reason_code: Any = None,
        properties: Any = None,
    ) -> None:
        # Strict leaf-lock-only callback (V3.1 KF-192 P1-D): NEVER acquire
        # gate.lock, _lifecycle_lock, or SQLite locks, and NEVER block here.
        _ = (userdata, properties)
        # Paho invokes QoS 1 callbacks before removing the outbound message.
        # Read its identity here, never acquire a Paho mutex under the leaf lock.
        outgoing = getattr(client, "_out_messages", None)
        message = outgoing.get(mid) if isinstance(outgoing, dict) else None
        receipt_info = getattr(message, "info", None)
        with self._session_epoch_lock:
            if client is not self.client:
                return
            results = self._puback_results
            key = (id(client), self._mqtt_session_epoch, int(mid))
            self._puback_sequence += 1
            previous = results.get(key)
            previous_seq = previous[0] if previous is not None else 0
            results[key] = (self._puback_sequence, previous_seq, receipt_info, reason_code)
            results.move_to_end(key)
            while len(results) > _MAX_PUBACK_RESULTS:
                results.popitem(last=False)

    def _ensure_publish_callback_bound(self, client: Any) -> None:
        if not isinstance(client, _PAHO_CLIENT_CLASS):
            return
        current = client.on_publish
        if getattr(current, "_gh_puback_owner", None) is self:
            return
        if getattr(current, "_gh_puback_owner", None) is not None:
            current = current._gh_puback_observer
        if getattr(current, "__func__", None) is ManagerMqttService._on_publish:
            if current.__self__ is self:
                return
            current = None
        if current is None:
            client.on_publish = self._on_publish
            return

        def _chained_on_publish(
            cb_client: Any,
            cb_userdata: Any,
            cb_mid: int,
            cb_reason_code: Any = None,
            cb_properties: Any = None,
            _prev: Any = current,
        ) -> None:
            self._on_publish(
                cb_client, cb_userdata, cb_mid, cb_reason_code, cb_properties
            )
            _prev(cb_client, cb_userdata, cb_mid, cb_reason_code, cb_properties)

        _chained_on_publish._gh_puback_owner = self  # type: ignore[attr-defined]
        _chained_on_publish._gh_puback_observer = current  # type: ignore[attr-defined]
        client.on_publish = _chained_on_publish

    def _consume_puback_reason_code(
        self,
        *,
        client: Any,
        session_epoch: int,
        mid: Any,
        after: int,
        info: Any,
        require_identity: bool,
    ) -> tuple[bool, Any]:
        valid_mid = isinstance(mid, int) and not isinstance(mid, bool)
        with self._session_epoch_mutex():
            session_matches = (
                client is self.client
                and int(getattr(self, "_mqtt_session_epoch", 0)) == session_epoch
            )
            results = getattr(self, "_puback_results", None)
            if not valid_mid or results is None:
                return session_matches, _MISSING_PUBACK
            receipt = results.pop((id(client), session_epoch, mid), None)
            if receipt is None:
                return session_matches, _MISSING_PUBACK
            seq, previous_seq, receipt_info, reason_code = receipt
            # Reject stale or multiple callbacks in the send window. A real
            # outbound message must also be the exact one returned by publish.
            if seq <= after or previous_seq > after or (
                (require_identity or receipt_info is not None) and receipt_info is not info
            ):
                return session_matches, _MISSING_PUBACK
            return session_matches, reason_code

    def _publish(
        self,
        message: PublishMessage,
        *,
        wait_for_ack: bool = False,
    ) -> bool:
        client = self.client
        self._ensure_publish_callback_bound(client)
        require_identity = (
            wait_for_ack and isinstance(client, _PAHO_CLIENT_CLASS) and client.is_connected()
        )
        with self._session_epoch_mutex():
            session_before = getattr(self, "_mqtt_session_epoch", 0)
            after = self._puback_sequence
        info = client.publish(
            message.topic,
            payload=_payload_bytes(message.payload),
            qos=message.qos,
            retain=message.retain,
        )
        # Always expose the returned info object (including rc=MQTT_ERR_NO_CONN)
        # so node/gateway publish critical sections can track QoS>=1 messages
        # that Paho retains in its outbound queue for delivery after reconnect.
        self._publish_thread_local().last_info = info
        if info.rc != mqtt.MQTT_ERR_SUCCESS:
            _LOGGER.error("MQTT publish failed topic=%s rc=%s", message.topic, info.rc)
            return False
        if wait_for_ack:
            try:
                info.wait_for_publish(timeout=10)
            except (RuntimeError, ValueError) as error:
                _LOGGER.error(
                    "MQTT publish acknowledgement failed topic=%s error=%s",
                    message.topic,
                    type(error).__name__,
                )
                return False
            is_published = getattr(info, "is_published", None)
            if callable(is_published) and not is_published():
                _LOGGER.error(
                    "MQTT publish acknowledgement timed out topic=%s",
                    message.topic,
                )
                return False
            mid = getattr(info, "mid", None)
            session_matches, reason_code = self._consume_puback_reason_code(
                client=client,
                session_epoch=session_before,
                mid=mid,
                after=after,
                info=info,
                require_identity=require_identity,
            )
            strict_puback = (
                isinstance(client, _PAHO_CLIENT_CLASS)
                or isinstance(info, _PAHO_MESSAGE_INFO_CLASS)
                or getattr(client, "_enforce_puback_reason_code", False) is True
            )
            if strict_puback:
                if not session_matches or not isinstance(mid, int) or isinstance(mid, bool):
                    _LOGGER.error(
                        "MQTT publish PUBACK attribution mismatch topic=%s mid=%r session_matches=%s",
                        message.topic,
                        mid,
                        session_matches,
                    )
                    return False
                if reason_code is _MISSING_PUBACK:
                    _LOGGER.error(
                        "MQTT publish PUBACK reason code missing topic=%s mid=%d",
                        message.topic,
                        mid,
                    )
                    return False
                if not _is_puback_reason_code_accepted(reason_code):
                    _LOGGER.error(
                        "MQTT publish PUBACK rejected topic=%s mid=%d reason_code=%s",
                        message.topic,
                        mid,
                        reason_code,
                    )
                    return False
            elif reason_code is not _MISSING_PUBACK and not _is_puback_reason_code_accepted(
                reason_code
            ):
                _LOGGER.error(
                    "MQTT publish PUBACK rejected topic=%s mid=%r reason_code=%s",
                    message.topic,
                    mid,
                    reason_code,
                )
                return False
        return True

    def _node_publish_gate(self, key: str) -> _NodePublishGate:
        with self._lifecycle_lock:
            locks = getattr(self, "_node_publish_locks", None)
            if locks is None:
                locks = {}
                self._node_publish_locks = locks
            gates = getattr(self, "_node_publish_gates", None)
            if gates is None:
                gates = {}
                self._node_publish_gates = gates
            gate = gates.get(key)
            if gate is None:
                lock = locks.get(key)
                if lock is None:
                    lock = threading.Lock()
                    locks[key] = lock
                gate = _NodePublishGate(lock=lock)
                gates[key] = gate
            return gate

    def _node_lock(self, node_id: str) -> threading.Lock:
        return self._node_publish_gate(node_id).lock

    def _current_mqtt_session_epoch(self) -> int:
        with self._session_epoch_mutex():
            return int(getattr(self, "_mqtt_session_epoch", 0))

    def _bump_mqtt_session_epoch(self) -> None:
        with self._session_epoch_mutex():
            self._advance_session_locked()

    def _advance_session_locked(self) -> None:
        self._mqtt_session_epoch = int(getattr(self, "_mqtt_session_epoch", 0)) + 1
        results = getattr(self, "_puback_results", None)
        if results is not None:
            results.clear()

    def _is_node_publish_allowed(self, node_id: str) -> bool:
        if self.registration_registry is None:
            return True
        return self.registration_registry.is_node_id_ingress_allowed(node_id)

    def _is_gateway_publish_allowed(self, gateway_id: str) -> bool:
        if self.n3l_ingress is None:
            return True
        with self._lifecycle_lock:
            lease = self.n3l_ingress.router.get_gateway_lease(gateway_id)
        return not (lease is not None and lease.revoked)

    def _record_pending_publish_locked(
        self,
        gate: _NodePublishGate,
        session_epoch: int,
        info: Any,
    ) -> None:
        # Prune ONLY confirmed-done entries. Never truncate or silently drop
        # unconfirmed MQTTMessageInfo objects regardless of pending count.
        gate.pending_infos = [
            entry for entry in gate.pending_infos if not _is_publish_info_done(entry.info)
        ]
        if not _is_publish_info_done(info):
            gate.pending_infos.append(
                _PendingPublish(session_epoch=session_epoch, info=info)
            )

    def _publish_for_node(
        self,
        node_id: str,
        message: PublishMessage,
    ) -> tuple[bool, bool]:
        # V3.1 KF-192: perform eligibility re-check and non-blocking enqueue
        # inside the same short per-node critical section (never waiting for
        # network PUBACK under any lock).
        gate = self._node_publish_gate(node_id)
        tls = self._publish_thread_local()
        with gate.lock:
            if not self._is_node_publish_allowed(node_id):
                return False, False
            tls.last_info = None
            session_epoch = self._current_mqtt_session_epoch()
            try:
                published = self._publish(message)
            finally:
                info = tls.last_info
                tls.last_info = None
            if published or (
                info is not None and _is_paho_queued_on_error(message, info)
            ):
                gate.epoch += 1
                if info is not None:
                    self._record_pending_publish_locked(gate, session_epoch, info)
            return published, True

    def _publish_for_gateway(
        self,
        gateway_id: str,
        message: PublishMessage,
    ) -> tuple[bool, bool]:
        gate = self._node_publish_gate(f"__n3l_gw__:{gateway_id}")
        tls = self._publish_thread_local()
        with gate.lock:
            if not self._is_gateway_publish_allowed(gateway_id):
                return False, False
            tls.last_info = None
            session_epoch = self._current_mqtt_session_epoch()
            try:
                published = self._publish(message)
            finally:
                info = tls.last_info
                tls.last_info = None
            if published or (
                info is not None and _is_paho_queued_on_error(message, info)
            ):
                gate.epoch += 1
                if info is not None:
                    self._record_pending_publish_locked(gate, session_epoch, info)
            return published, True

    def _is_retirement_job_binding_active(self, job: RetirementJob) -> bool:
        if self.registration_registry is None:
            return False
        try:
            current_job = self.registration_registry.get_retirement_job(job.retirement_id)
        except KeyError:
            return False
        if (
            not current_job.credentials_revoked
            or current_job.runtime_cleanup_complete
            or current_job.state is RetirementState.COMPLETED
        ):
            return False
        lease_state = self.registration_registry.node_id_lease_state(job.node_id)
        return lease_state in {NodeIdLeaseState.RETIRING, NodeIdLeaseState.RETIRED}

    def _extract_node_ota_topic_node_id(self, topic: str) -> str | None:
        prefix = f"gh/v1/{self.settings.system_id}/out/node/"
        suffix = "/ota/command"
        if topic.startswith(prefix) and topic.endswith(suffix):
            node_id = topic[len(prefix) : -len(suffix)]
            return node_id or None
        return None

    def _extract_n3l_topic_target(self, topic: str) -> tuple[str | None, str | None]:
        discovery_prefix = f"{self.settings.ha_discovery_prefix}/device/"
        if topic.startswith(discovery_prefix) and topic.endswith("/config"):
            slug = topic[len(discovery_prefix) : -len("/config")]
            if slug.startswith("n3l_gw_"):
                gw_id = slug[len("n3l_gw_") :]
                return None, gw_id or None
            if slug.endswith("_n3l"):
                node_id = slug[: -len("_n3l")]
                return node_id or None, None
        node_diag_prefix = f"gh/v1/{self.settings.system_id}/state/n3l/node/"
        if topic.startswith(node_diag_prefix):
            for suffix in ("/diagnostics", "/command_result"):
                if topic.endswith(suffix):
                    node_id = topic[len(node_diag_prefix) : -len(suffix)]
                    return node_id or None, None
        gw_diag_prefix = f"gh/v1/{self.settings.system_id}/state/n3l/gateway/"
        if topic.startswith(gw_diag_prefix) and topic.endswith("/diagnostics"):
            gw_id = topic[len(gw_diag_prefix) : -len("/diagnostics")]
            return None, gw_id or None
        return None, None

    def _publish_discovery(self, document: dict[str, Any]) -> None:
        node_id = str(document["node_id"])
        if not self._is_node_publish_allowed(node_id):
            return
        with self._lifecycle_lock:
            messages = self.discovery.messages_for_telemetry(document)

        publish_failed = False
        dropped_retired = False
        for outgoing in messages:
            published, allowed = self._publish_for_node(node_id, outgoing)
            if not allowed:
                dropped_retired = True
                break
            if not published:
                publish_failed = True
                _LOGGER.warning(
                    "Deferred Home Assistant discovery node=%s topic=%s; will retry",
                    node_id,
                    outgoing.topic,
                )
                continue
            _LOGGER.info(
                "Published Home Assistant discovery node=%s topic=%s",
                node_id,
                outgoing.topic,
            )

        if publish_failed or dropped_retired:
            with self._lifecycle_lock:
                self.discovery.clear_node_cache(node_id)
                if dropped_retired:
                    self.processor.clear_node_state(node_id)

    def _publish_ota_monitoring_self_test(self) -> None:
        if self.ota_manager is None or not self.client.is_connected():
            return
        # Claim the one-slot request before reading so a new request cannot be
        # removed while the current one is being handled.
        claimed = _OTA_SELF_TEST_REQUEST.with_suffix(".claimed")
        try:
            _OTA_SELF_TEST_REQUEST.replace(claimed)
        except OSError:
            return
        try:
            fd = os.open(claimed, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
            with os.fdopen(fd, "rb") as stream:
                info = os.fstat(stream.fileno())
                if (
                    not stat.S_ISREG(info.st_mode) or stat.S_IMODE(info.st_mode) != 0o600
                    or info.st_uid != os.geteuid()
                ):
                    return
                raw = stream.read(257)
            if len(raw) > 256:
                return
            request = json.loads(raw)
            if not isinstance(request, dict) or set(request) != {"challenge", "requested_ns"}:
                return
            challenge, requested = request["challenge"], request["requested_ns"]
            if (
                not isinstance(challenge, str) or not re.fullmatch(r"[0-9a-f]{32}", challenge)
                or type(requested) is not int
                or not 0 <= time.monotonic_ns() - requested <= _OTA_SELF_TEST_MAX_AGE_NS
            ):
                return
        except (OSError, ValueError, RecursionError):
            return
        finally:
            with suppress(OSError):
                claimed.unlink(missing_ok=True)

        # Use the normal authenticated publisher. Keep maintenance frames away
        # from sensor topics, discovery, replay cursors and Recorder state.
        self._publish(PublishMessage(
            topic=f"gh/v1/{self.settings.system_id}/state/ota-monitoring/self-test",
            payload={"schema": "gh.ota-monitoring-self-test/1", "challenge": challenge},
            qos=0,
            retain=False,
        ))

    def _publish_ota_surface(self) -> None:
        if self.ota_manager is None or self.ha_update is None:
            return
        projection = self.ota_manager.project()
        url_path = Path(self.settings.n3w_t1_ota_manifest_path).expanduser().with_name(STATUS_URL_FILENAME)
        for outgoing in self.ha_update.messages(
            manifest=projection.manifest,
            status=projection.status,
            product_status=projection.product_status,
            product_intents=projection.product_intents,
            status_url=read_public_status_url(url_path),
            receipt_pending_component=projection.receipt_pending_component,
        ):
            if not self._publish(outgoing):
                _LOGGER.warning(
                    "Deferred Home Assistant OTA projection topic=%s",
                    outgoing.topic,
                )

    def _publish_node_ota_surface(self, node_id: str | None = None) -> None:
        if self.node_ota_manager is None or self.ha_node_ota is None:
            return
        node_ids = (node_id,) if node_id is not None else self.node_ota_manager.list_node_ids()
        for target_id in node_ids:
            if not self._is_node_publish_allowed(target_id):
                continue
            projection = self.node_ota_manager.project_node(target_id)
            if projection is None:
                continue
            with self._lifecycle_lock:
                messages = self.ha_node_ota.messages(projection)
            publish_failed = False
            dropped_retired = False
            for outgoing in messages:
                published, allowed = self._publish_for_node(target_id, outgoing)
                if not allowed:
                    dropped_retired = True
                    break
                if not published:
                    publish_failed = True
                    _LOGGER.warning(
                        "Deferred Home Assistant node OTA projection node=%s topic=%s",
                        target_id,
                        outgoing.topic,
                    )
            if publish_failed or dropped_retired:
                with self._lifecycle_lock:
                    self.ha_node_ota.clear_node_cache(target_id)
                    if dropped_retired:
                        self.node_ota_manager.clear_node_state(target_id)

    def _observe_node_ota_telemetry(
        self,
        node_id: str,
        *,
        fw_version: str | None,
        ingress_source: str,
    ) -> None:
        if self.node_ota_manager is None or not self._is_node_publish_allowed(node_id):
            return
        self.node_ota_manager.observe_node_telemetry(
            node_id,
            fw_version=fw_version,
            ingress_source=ingress_source,
        )
        self._publish_node_ota_surface(node_id)

    def _publish_n3l_diagnostics(self) -> None:
        if self.n3l_ingress is None or self.ha_n3l is None:
            return
        with self._lifecycle_lock:
            snapshot = self.n3l_ingress.diagnostics_snapshot()
        nodes = snapshot.get("nodes")
        if isinstance(nodes, dict) and self.registration_registry is not None:
            allowed_nodes = {
                nid: info
                for nid, info in nodes.items()
                if self._is_node_publish_allowed(str(nid))
            }
            if len(allowed_nodes) != len(nodes):
                snapshot = dict(snapshot)
                snapshot["nodes"] = allowed_nodes
        with self._lifecycle_lock:
            messages = self.ha_n3l.messages_for_snapshot(snapshot)
        for outgoing in messages:
            target_node_id, target_gw_id = self._extract_n3l_topic_target(outgoing.topic)
            if target_node_id is not None:
                published, allowed = self._publish_for_node(target_node_id, outgoing)
                if not allowed or not published:
                    with self._lifecycle_lock:
                        self.ha_n3l.clear_node_cache(target_node_id)
            elif target_gw_id is not None:
                published, allowed = self._publish_for_gateway(target_gw_id, outgoing)
                if not allowed or not published:
                    with self._lifecycle_lock:
                        self.ha_n3l.clear_gateway_cache(target_gw_id)
            else:
                self._publish(outgoing)

    def _clear_node_runtime_state(
        self,
        node_id: str,
        *,
        lora_gateway_id: str | None = None,
        retire_router: bool = False,
    ) -> None:
        with self._lifecycle_lock:
            self.processor.clear_node_state(node_id)
            self.discovery.clear_node_cache(node_id)
            if self.ha_node_ota is not None:
                self.ha_node_ota.clear_node_cache(node_id)
            if self.node_ota_manager is not None:
                self.node_ota_manager.clear_node_state(node_id)
            if self.ha_n3l is not None:
                self.ha_n3l.clear_node_cache(node_id)
                if lora_gateway_id is not None:
                    self.ha_n3l.clear_gateway_cache(lora_gateway_id)
            if retire_router and self.n3l_ingress is not None:
                self.n3l_ingress.router.retire_node(node_id)
                if lora_gateway_id is not None:
                    self.n3l_ingress.router.retire_gateway(lora_gateway_id)

    def _drain_gate_backlog(
        self,
        gate: _NodePublishGate,
        *,
        job: RetirementJob,
    ) -> tuple[bool, int, str]:
        # Wait with bounded timeout for any in-flight per-node publish critical
        # section to finish. Never emit cleanup tombstones while lock-contended
        # or before old-session publishes are confirmed drained (V3.1 KF-192).
        acquired = gate.lock.acquire(timeout=_RETIREMENT_GATE_ACQUIRE_TIMEOUT_S)
        if not acquired:
            if not self._is_retirement_job_binding_active(job):
                return False, 0, "retirement_binding_superseded"
            return False, 0, "inflight_node_publish_active"

        try:
            if not self._is_retirement_job_binding_active(job):
                return False, gate.epoch, "retirement_binding_superseded"
            pending = [
                entry
                for entry in gate.pending_infos
                if not _is_publish_info_done(entry.info)
            ]
            gate.pending_infos = list(pending)
            epoch_snapshot = gate.epoch
        finally:
            gate.lock.release()

        if pending:
            deadline = time.monotonic() + _RETIREMENT_INFLIGHT_DRAIN_TIMEOUT_S
            for entry in pending:
                remaining = deadline - time.monotonic()
                if remaining <= 0 or not _wait_for_publish_info(
                    entry.info, timeout=remaining
                ):
                    return False, epoch_snapshot, "old_session_backlog_unconfirmed"
            acquired = gate.lock.acquire(timeout=_RETIREMENT_GATE_ACQUIRE_TIMEOUT_S)
            if not acquired:
                return False, epoch_snapshot, "inflight_node_publish_active"
            try:
                if not self._is_retirement_job_binding_active(job):
                    return False, gate.epoch, "retirement_binding_superseded"
                remaining_pending = [
                    entry
                    for entry in gate.pending_infos
                    if not _is_publish_info_done(entry.info)
                ]
                gate.pending_infos = remaining_pending
                if remaining_pending:
                    return False, gate.epoch, "old_session_backlog_unconfirmed"
                epoch_snapshot = gate.epoch
            finally:
                gate.lock.release()

        return True, epoch_snapshot, ""

    def _process_retirement_jobs(self) -> None:
        if self.registration_registry is None:
            return
        for job in self.registration_registry.list_retirement_jobs(
            ready_for_runtime_cleanup_only=True
        ):
            if not self._is_retirement_job_binding_active(job):
                continue
            reg_record = None
            with suppress(KeyError):
                reg_record = self.registration_registry.get(job.hardware_id)
            lora_gateway_id = (
                reg_record.lora_gateway_id
                if reg_record is not None and reg_record.pairing_id == job.pairing_id
                else None
            )
            with self._lifecycle_lock:
                node_ota_retire = (
                    self.ha_node_ota.retirement_messages(job.node_id)
                    if self.ha_node_ota is not None
                    else ()
                )
                n3l_node_retire: tuple[PublishMessage, ...] = ()
                n3l_gw_retire: tuple[PublishMessage, ...] = ()
                if self.ha_n3l is not None:
                    n3l_node_retire = self.ha_n3l.retirement_messages_for_node(
                        job.node_id
                    )
                    if lora_gateway_id is not None:
                        n3l_gw_retire = self.ha_n3l.retirement_messages_for_gateway(
                            lora_gateway_id
                        )
                messages = (
                    *self.discovery.retirement_messages(job.node_id),
                    *node_ota_retire,
                    *n3l_node_retire,
                    *n3l_gw_retire,
                    *self.processor.retirement_messages(job.node_id),
                )

            # 1. Block new runtime emissions for this retiring binding before
            #    draining old-session backlog or publishing tombstones.
            self._clear_node_runtime_state(
                job.node_id,
                lora_gateway_id=lora_gateway_id,
                retire_router=True,
            )

            node_gate = self._node_publish_gate(job.node_id)
            gw_gate = (
                self._node_publish_gate(f"__n3l_gw__:{lora_gateway_id}")
                if lora_gateway_id is not None
                else None
            )
            cleanup_confirmed = False
            failure_reason = "mqtt_tombstone_publish_failed"

            for _pass in range(_RETIREMENT_MAX_SWEEP_PASSES):
                # 2. First confirm old-session backlog for this binding has been
                #    processed (in-flight critical sections exited and queued
                #    pre-retirement publishes ACKed), WITHOUT holding any lock
                #    while waiting on broker acknowledgements.
                node_ok, node_epoch_before, node_reason = self._drain_gate_backlog(
                    node_gate,
                    job=job,
                )
                if not node_ok:
                    failure_reason = node_reason
                    break

                gw_epoch_before = 0
                if gw_gate is not None:
                    gw_ok, gw_epoch_before, gw_reason = self._drain_gate_backlog(
                        gw_gate,
                        job=job,
                    )
                    if not gw_ok:
                        failure_reason = gw_reason
                        break

                if not self._is_retirement_job_binding_active(job):
                    failure_reason = "retirement_binding_superseded"
                    break

                session_before = self._current_mqtt_session_epoch()

                # 3. Only after old-session backlog is confirmed processed,
                #    publish the dynamic cleanup tombstone list and wait for
                #    broker PUBACK with ZERO locks held (no node lock, no
                #    lifecycle lock, no SQLite write transaction).
                if not all(
                    self._publish(message, wait_for_ack=True) for message in messages
                ):
                    failure_reason = "mqtt_tombstone_publish_failed"
                    break

                session_after = self._current_mqtt_session_epoch()

                # 4. Verify no new publish or MQTT session disconnect/reconnect
                #    occurred during the authoritative cleanup sweep, and that
                #    the retirement binding is still active before marking
                #    broker cleanup complete.
                with node_gate.lock:
                    node_clean = node_gate.epoch == node_epoch_before and not any(
                        not _is_publish_info_done(entry.info)
                        for entry in node_gate.pending_infos
                    )
                gw_clean = True
                if gw_gate is not None:
                    with gw_gate.lock:
                        gw_clean = gw_gate.epoch == gw_epoch_before and not any(
                            not _is_publish_info_done(entry.info)
                            for entry in gw_gate.pending_infos
                        )

                if node_clean and gw_clean and session_after == session_before:
                    if self._is_retirement_job_binding_active(job):
                        cleanup_confirmed = True
                    else:
                        failure_reason = "retirement_binding_superseded"
                    break

                # A session transition or overlapping pre-retirement publish
                # occurred during the sweep; loop to re-drain and issue a clean
                # post-reconnect authoritative cleanup pass.
                failure_reason = "inflight_publish_overlap_retry_exhausted"

            if not cleanup_confirmed:
                if failure_reason != "retirement_binding_superseded":
                    self.registration_registry.record_retirement_failure(
                        job.retirement_id,
                        failure_reason,
                    )
                _LOGGER.warning(
                    "Deferred node retirement cleanup retirement_id=%d node=%s reason=%s",
                    job.retirement_id,
                    job.node_id,
                    failure_reason,
                )
                continue

            self._clear_node_runtime_state(
                job.node_id,
                lora_gateway_id=lora_gateway_id,
                retire_router=True,
            )
            if self._current_mqtt_session_epoch() != session_before:
                self.registration_registry.record_retirement_failure(
                    job.retirement_id, "mqtt_session_changed"
                )
                continue
            completed = self.registration_registry.mark_runtime_cleanup_complete(
                job.retirement_id
            )
            _LOGGER.info(
                "Completed runtime retirement cleanup retirement_id=%d node=%s state=%s",
                completed.retirement_id,
                completed.node_id,
                completed.state,
            )

    def _publish_diagnostic(self, node_id: str, reason: str) -> None:
        self._publish_for_node(
            node_id,
            PublishMessage(
                topic=diagnostic_topic(self.settings.system_id, node_id),
                payload={
                    "schema": "gh.diagnostic/1",
                    "node_id": node_id,
                    "state": "invalid_telemetry",
                    "message": reason[:512],
                    "updated_at": _now_text(),
                },
            ),
        )

    def _on_connect(
        self,
        client: mqtt.Client,
        userdata: Any,
        flags: mqtt.ConnectFlags,
        reason_code: mqtt.ReasonCode,
        properties: mqtt.Properties | None,
    ) -> None:
        if reason_code.is_failure:
            _LOGGER.error("MQTT connection rejected: %s", reason_code)
            return
        self._bump_mqtt_session_epoch()

        topics = [
            ingress_subscription(self.settings.system_id),
            canonical_telemetry_subscription(self.settings.system_id),
        ]
        if self.history_processor is not None:
            topics.append(history_replay_subscription(self.settings.system_id))
        if self.pairing_processor is not None:
            topics.append(PAIRING_HELLO_SUBSCRIPTION)
        if self.ota_manager is not None:
            topics.append(
                t1_homeassistant_ota_control_topic(self.settings.system_id)
            )
        if self.node_ota_manager is not None:
            topics.append(node_ota_status_subscription(self.settings.system_id))
            topics.append(node_ota_ha_control_subscription(self.settings.system_id))
        if self.settings.n3l_enabled and self.n3l_ingress is not None:
            topics.append(gateway_frame_subscription(self.settings.system_id))
            topics.append(gateway_status_subscription(self.settings.system_id))
            if self.settings.n3l_ha_control_enabled:
                topics.append(n3l_ha_control_subscription(self.settings.system_id))
        for topic in topics:
            if topic == t1_homeassistant_ota_control_topic(self.settings.system_id):
                # Preserve RETAIN even for live deliveries so the intent guard sees it.
                result, _mid = client.subscribe(
                    topic, options=mqtt.SubscribeOptions(qos=1, retainAsPublished=True)
                )
            else:
                result, _mid = client.subscribe(topic, qos=1)
            if result != mqtt.MQTT_ERR_SUCCESS:
                _LOGGER.error("MQTT subscribe failed topic=%s rc=%s", topic, result)
                continue
            _LOGGER.info("Subscribed to %s", topic)
        self._publish_ota_surface()
        self._publish_node_ota_surface()
        self._publish_n3l_diagnostics()

    def _on_disconnect(
        self,
        client: mqtt.Client,
        userdata: Any,
        disconnect_flags: mqtt.DisconnectFlags,
        reason_code: mqtt.ReasonCode,
        properties: mqtt.Properties | None,
    ) -> None:
        self._bump_mqtt_session_epoch()
        if reason_code.is_failure:
            _LOGGER.warning("Unexpected MQTT disconnect: %s", reason_code)
        else:
            _LOGGER.info("MQTT disconnected")

    def _handle_history_result(self, result: HistoryReplayResult) -> None:
        for outgoing in result.messages:
            self._publish(outgoing)
        if result.status in {"accepted", "duplicate"}:
            _LOGGER.info(
                "History replay status=%s node=%s batch=%s page=%s",
                result.status,
                result.node_id,
                result.batch_id,
                result.page_index,
            )
        elif result.status == "retry":
            _LOGGER.error(
                "Deferred history replay without ACK node=%s batch=%s page=%s reason=%s",
                result.node_id,
                result.batch_id,
                result.page_index,
                result.reason,
            )
        else:
            _LOGGER.warning(
                "Rejected history replay node=%s batch=%s page=%s reason=%s",
                result.node_id,
                result.batch_id,
                result.page_index,
                result.reason,
            )

    def _on_history_message(self, message: mqtt.MQTTMessage) -> bool:
        if self.history_worker is None:
            return False
        try:
            history_topic = parse_history_replay_topic(message.topic)
        except ValueError:
            return False

        payload = message.payload
        try:
            payload_size = len(payload)
        except TypeError:
            _LOGGER.warning(
                "Deferred history replay without ACK node=%s reason=invalid_payload",
                history_topic.node_id,
            )
            return True
        if payload_size > self.settings.history_max_payload_bytes:
            _LOGGER.warning(
                "Deferred history replay without ACK node=%s reason=payload_too_large",
                history_topic.node_id,
            )
            return True

        qos = getattr(message, "qos", 1)
        if type(qos) is int and qos != 1:
            _LOGGER.warning(
                "Deferred history replay without ACK node=%s reason=qos_must_be_1",
                history_topic.node_id,
            )
            return True

        try:
            payload_bytes = payload if isinstance(payload, bytes) else bytes(payload)
        except (TypeError, ValueError):
            _LOGGER.warning(
                "Deferred history replay without ACK node=%s reason=invalid_payload",
                history_topic.node_id,
            )
            return True

        node_allowed = True
        if self.registration_registry is not None:
            node_allowed = (
                self.registration_registry.node_id_lease_state(history_topic.node_id)
                is NodeIdLeaseState.ACTIVE
            )
        status = self.history_worker.submit(
            HistoryWorkItem(
                node_id=history_topic.node_id,
                topic=message.topic,
                payload=payload_bytes,
                retained=bool(message.retain),
                node_allowed=node_allowed,
                received_at=datetime.now(UTC),
            )
        )
        if status != "queued":
            _LOGGER.warning(
                "Deferred history replay without ACK node=%s reason=%s",
                history_topic.node_id,
                status,
            )
        return True

    def _on_ota_message(self, message: mqtt.MQTTMessage) -> bool:
        if (
            self.ota_manager is None
            or message.topic
            != t1_homeassistant_ota_control_topic(self.settings.system_id)
        ):
            return False
        if bool(getattr(message, "retain", False)):
            _LOGGER.warning(
                "Rejected Home Assistant OTA intent reason=ota_intent_retained_rejected"
            )
            self._publish_ota_surface()
            return True
        qos = getattr(message, "qos", None)
        if type(qos) is not int or qos != 1:
            _LOGGER.warning(
                "Rejected Home Assistant OTA intent reason=ota_intent_qos_invalid"
            )
            self._publish_ota_surface()
            return True
        try:
            intent = self.ota_manager.handle_control(message.payload)
        except OtaControlError as error:
            _LOGGER.warning(
                "Rejected Home Assistant OTA intent reason=%s",
                error.code,
            )
            self._publish_ota_surface()
            return True
        _LOGGER.info(
            "Accepted Home Assistant OTA intent action=%s target_release=%s",
            intent.action,
            intent.target_release_id,
        )
        self._publish_ota_surface()
        return True

    def _on_node_ota_message(self, message: mqtt.MQTTMessage) -> bool:
        if self.node_ota_manager is None:
            return False

        try:
            status_topic = parse_node_ota_status_topic(message.topic)
        except ValueError:
            status_topic = None
        if status_topic is not None:
            if status_topic.system_id != self.settings.system_id:
                return True
            if not self._is_node_publish_allowed(status_topic.node_id):
                _LOGGER.warning(
                    "Rejected node OTA status for retired or unassigned node=%s",
                    status_topic.node_id,
                )
                return True
            payload_bytes = (
                message.payload
                if isinstance(message.payload, bytes)
                else bytes(message.payload)
            )
            result = self.node_ota_manager.handle_node_status(
                status_topic.node_id,
                payload_bytes,
            )
            for outgoing in result.messages:
                target_node = (
                    self._extract_node_ota_topic_node_id(outgoing.topic)
                    or status_topic.node_id
                )
                self._publish_for_node(target_node, outgoing)
            for affected_node in result.affected_nodes:
                self._publish_node_ota_surface(affected_node)
            return True

        try:
            control_topic = parse_node_ota_ha_control_topic(message.topic)
        except ValueError:
            control_topic = None
        if control_topic is None:
            return False
        if control_topic.system_id != self.settings.system_id:
            return True
        if not self._is_node_publish_allowed(control_topic.node_id):
            _LOGGER.warning(
                "Rejected Home Assistant node OTA trigger for retired or unassigned node=%s",
                control_topic.node_id,
            )
            return True
        if bool(getattr(message, "retain", False)):
            _LOGGER.warning(
                "Rejected retained Home Assistant node OTA trigger node=%s",
                control_topic.node_id,
            )
            return True
        qos = getattr(message, "qos", None)
        if type(qos) is not int or qos != 1:
            _LOGGER.warning(
                "Rejected non-QoS1 Home Assistant node OTA trigger node=%s",
                control_topic.node_id,
            )
            return True

        payload_bytes = (
            message.payload
            if isinstance(message.payload, bytes)
            else bytes(message.payload)
        )
        try:
            expected_ver, expected_seq = parse_node_ota_install_payload(payload_bytes)
        except (UnicodeDecodeError, ValueError) as exc:
            _LOGGER.warning(
                "Rejected malformed Home Assistant node OTA trigger node=%s err=%s",
                control_topic.node_id,
                exc,
            )
            return True

        action = self.node_ota_manager.request_node_upgrade(
            control_topic.node_id,
            expected_fw_version=expected_ver,
            expected_fw_build_seq=expected_seq,
        )
        for outgoing in action.messages:
            target_node = (
                self._extract_node_ota_topic_node_id(outgoing.topic)
                or control_topic.node_id
            )
            self._publish_for_node(target_node, outgoing)
        for affected_node in action.affected_nodes:
            self._publish_node_ota_surface(affected_node)
        if not action.affected_nodes:
            self._publish_node_ota_surface(control_topic.node_id)
        _LOGGER.info(
            "Processed Home Assistant node OTA request node=%s status=%s job=%s reason=%s",
            control_topic.node_id,
            action.status,
            action.job_id,
            action.reason,
        )
        return True

    def _on_n3l_control_message(self, message: mqtt.MQTTMessage) -> bool:
        try:
            control_topic = parse_n3l_ha_control_topic(message.topic)
        except ValueError:
            return False
        if not self.settings.n3l_enabled or self.n3l_ingress is None or self.ha_n3l is None:
            return True
        if control_topic.system_id != self.settings.system_id:
            return True
        node_id = control_topic.node_id

        def _publish_result(
            *,
            action: str,
            status: str,
            code: str | None = None,
            request_id: str | None = None,
            cmd_id: int | None = None,
            sync_seq: int | None = None,
            tx_id: str | None = None,
        ) -> None:
            assert self.ha_n3l is not None
            self._publish_for_node(
                node_id,
                self.ha_n3l.command_result_message(
                    node_id=node_id,
                    action=action,
                    status=status,
                    code=code,
                    request_id=request_id,
                    cmd_id=cmd_id,
                    sync_seq=sync_seq,
                    tx_id=tx_id,
                ),
            )

        if not self.settings.n3l_ha_control_enabled:
            _LOGGER.warning(
                "Rejected N3-L HA control while disabled node=%s",
                node_id,
            )
            return True
        if bool(getattr(message, "retain", False)):
            _LOGGER.warning(
                "Rejected retained N3-L HA control node=%s",
                node_id,
            )
            _publish_result(
                action="unknown",
                status="rejected",
                code="n3l_control_retained_rejected",
            )
            return True
        qos = getattr(message, "qos", None)
        if type(qos) is not int or qos != 1:
            _LOGGER.warning(
                "Rejected non-QoS1 N3-L HA control node=%s",
                node_id,
            )
            _publish_result(
                action="unknown",
                status="rejected",
                code="n3l_control_qos_invalid",
            )
            return True
        if not self._is_node_publish_allowed(node_id):
            _LOGGER.warning(
                "Rejected N3-L HA control for retired or unassigned node=%s",
                node_id,
            )
            return True

        payload_bytes = (
            message.payload
            if isinstance(message.payload, bytes)
            else bytes(message.payload)
        )
        try:
            req = parse_n3l_ha_control_payload(payload_bytes)
        except N3lControlError as exc:
            _LOGGER.warning(
                "Rejected malformed N3-L HA control node=%s code=%s",
                node_id,
                exc.code,
            )
            _publish_result(action="unknown", status="rejected", code=exc.code)
            return True

        if req.action == "relay_set" and not self.settings.n3l_ha_relay_control_enabled:
            _LOGGER.warning(
                "Rejected N3-L relay_set while relay control disabled node=%s",
                node_id,
            )
            _publish_result(
                action=req.action,
                status="rejected",
                code="relay_control_disabled",
                request_id=req.request_id,
            )
            return True

        if req.action == "time_sync":
            with self._lifecycle_lock:
                ts_res, tx_msg = self.n3l_ingress.build_time_sync_publish(
                    node_id=node_id,
                    enforce_cooldown=True,
                )
            if tx_msg is not None:
                self._publish_for_node(node_id, tx_msg)
            _publish_result(
                action=req.action,
                status=ts_res.status,
                code=ts_res.code,
                request_id=req.request_id,
                sync_seq=ts_res.sync_seq,
                tx_id=(
                    str(ts_res.tx.payload.get("tx_id"))
                    if ts_res.tx is not None
                    else None
                ),
            )
            self._publish_n3l_diagnostics()
            return True

        action_code = (
            int(ActionCode.NOOP_PING)
            if req.action == "noop_ping"
            else int(ActionCode.RELAY_SET)
        )
        args = (
            bytes([req.channel, 1 if req.state else 0])
            if req.action == "relay_set"
            and req.channel is not None
            and req.state is not None
            else b""
        )
        with self._lifecycle_lock:
            cmd_res, tx_msg = self.n3l_ingress.build_command_publish(
                node_id=node_id,
                action_code=action_code,
                args=args,
                window_s=req.window_s,
            )
        if tx_msg is not None:
            self._publish_for_node(node_id, tx_msg)
        _publish_result(
            action=req.action,
            status=cmd_res.status,
            code=cmd_res.code,
            request_id=req.request_id,
            cmd_id=cmd_res.command.cmd_id if cmd_res.command is not None else None,
            tx_id=cmd_res.command.tx_id if cmd_res.command is not None else None,
        )
        self._publish_n3l_diagnostics()
        return True

    def _on_n3l_message(self, message: mqtt.MQTTMessage) -> bool:
        if not self.settings.n3l_enabled or self.n3l_ingress is None:
            return False

        try:
            status_topic = parse_gateway_status_topic(message.topic)
        except ValueError:
            status_topic = None
        if status_topic is not None:
            if status_topic.system_id != self.settings.system_id:
                return True
            with self._lifecycle_lock:
                status_result = self.n3l_ingress.process_gateway_status(
                    message.topic,
                    message.payload,
                )
            if status_result.status == "accepted":
                _LOGGER.debug(
                    "Accepted N3-L gateway status gateway=%s",
                    status_result.gateway_id,
                )
                self._publish_n3l_diagnostics()
            else:
                _LOGGER.warning(
                    "Rejected N3-L gateway status gateway=%s code=%s",
                    status_result.gateway_id,
                    status_result.code,
                )
            return True

        try:
            frame_topic = parse_gateway_frame_topic(message.topic)
        except ValueError:
            frame_topic = None
        if frame_topic is None:
            return False
        if peek_gateway_frame_schema(message.payload) == "gh.relay/2":
            return False
        if frame_topic.system_id != self.settings.system_id:
            return True
        if not self._is_node_publish_allowed(frame_topic.node_id):
            _LOGGER.warning(
                "Rejected N3-L frame for retired or unassigned node=%s gateway=%s",
                frame_topic.node_id,
                frame_topic.gateway_id,
            )
            return True

        with self._lifecycle_lock:
            result = self.n3l_ingress.process_gateway_frame(
                message.topic,
                message.payload,
            )

        target_node_id = result.node_id or frame_topic.node_id
        canonical_document: dict[str, Any] | None = None
        dropped_retired = False
        for outgoing in result.messages:
            _published, allowed = self._publish_for_node(target_node_id, outgoing)
            if not allowed:
                dropped_retired = True
                break
            if outgoing.topic.endswith("/telemetry") and isinstance(outgoing.payload, dict):
                canonical_document = outgoing.payload

        if dropped_retired:
            with self._lifecycle_lock:
                self.processor.clear_node_state(target_node_id)
                self.discovery.clear_node_cache(target_node_id)
            _LOGGER.info(
                "Dropped accepted N3-L frame publish after retirement node=%s gateway=%s",
                target_node_id,
                result.gateway_id,
            )
            return True

        if canonical_document is not None:
            self._publish_discovery(canonical_document)
            raw_fw = canonical_document.get("fw_version")
            self._observe_node_ota_telemetry(
                str(canonical_document["node_id"]),
                fw_version=raw_fw if isinstance(raw_fw, str) else None,
                ingress_source="relay",
            )

        if result.status == "accepted":
            _LOGGER.info(
                "Accepted N3-L frame type=%s gateway=%s node=%s key=%s",
                result.frame_type,
                result.gateway_id,
                result.node_id,
                result.dedup_key,
            )
            self._publish_n3l_diagnostics()
        elif result.status == "duplicate":
            _LOGGER.debug(
                "Ignored duplicate N3-L frame type=%s gateway=%s node=%s code=%s",
                result.frame_type,
                result.gateway_id,
                result.node_id,
                result.code,
            )
        else:
            _LOGGER.warning(
                "Rejected N3-L frame type=%s gateway=%s node=%s code=%s",
                result.frame_type,
                result.gateway_id,
                result.node_id,
                result.code,
            )
        return True

    def _on_message(self, client: mqtt.Client, userdata: Any, message: mqtt.MQTTMessage) -> None:
        if self._on_ota_message(message):
            return
        if self._on_node_ota_message(message):
            return
        if self._on_n3l_control_message(message):
            return
        if self._on_n3l_message(message):
            return

        if self.pairing_processor is not None and message.topic.startswith("gh/bootstrap/v1/node/"):
            result = self.pairing_processor.process(message.topic, message.payload)
            log_values = (
                result.status,
                redacted_hardware_id(result.hardware_id),
                redacted_pairing_id(result.pairing_id),
                result.state,
            )
            if result.status in {"created", "duplicate", "superseded"}:
                _LOGGER.info(
                    "Pairing hello status=%s hardware_suffix=%s pairing_prefix=%s state=%s",
                    *log_values,
                )
            else:
                _LOGGER.warning(
                    "Rejected pairing hello reason=%s hardware_suffix=%s pairing_prefix=%s",
                    result.reason,
                    redacted_hardware_id(result.hardware_id),
                    redacted_pairing_id(result.pairing_id),
                )
            return

        if self._on_history_message(message):
            return

        canonical_prefix = f"gh/v1/{self.settings.system_id}/state/"
        if message.topic.startswith(canonical_prefix) and message.topic.endswith("/telemetry"):
            try:
                canonical = parse_canonical_telemetry_topic(message.topic)
            except ValueError:
                canonical = None
            if not message.payload:
                if canonical is not None:
                    with self._lifecycle_lock:
                        self.processor.clear_node_state(canonical.node_id)
                        self.discovery.clear_node_cache(canonical.node_id)
                return
            if canonical is not None and not self._is_node_publish_allowed(
                canonical.node_id
            ):
                with self._lifecycle_lock:
                    self.processor.clear_node_state(canonical.node_id)
                    self.discovery.clear_node_cache(canonical.node_id)
                _LOGGER.warning(
                    "Ignored retained canonical state for retired or unassigned node=%s",
                    canonical.node_id,
                )
                return
            with self._lifecycle_lock:
                restored = self.processor.restore_canonical(message.topic, message.payload)
            if canonical is not None and not self._is_node_publish_allowed(
                canonical.node_id
            ):
                with self._lifecycle_lock:
                    self.processor.clear_node_state(canonical.node_id)
                    self.discovery.clear_node_cache(canonical.node_id)
                _LOGGER.warning(
                    "Cleared restored canonical state after concurrent retirement node=%s",
                    canonical.node_id,
                )
                return
            if restored.status == "restored":
                _LOGGER.debug(
                    "Restored canonical telemetry node=%s key=%s last_seen=%s",
                    restored.node_id,
                    restored.dedup_key,
                    restored.last_seen,
                )
                try:
                    document = json.loads(message.payload.decode("utf-8"))
                except (UnicodeDecodeError, json.JSONDecodeError):
                    document = None
                if isinstance(document, dict):
                    self._publish_discovery(document)
            else:
                _LOGGER.warning(
                    "Rejected canonical telemetry recovery node=%s reason=%s",
                    restored.node_id,
                    restored.reason,
                )
            return

        try:
            ingress = parse_node_telemetry_topic(message.topic)
        except ValueError:
            ingress = None
        if ingress is not None and not self._is_node_publish_allowed(ingress.node_id):
            _LOGGER.warning(
                "Rejected telemetry for retired or unassigned node=%s",
                ingress.node_id,
            )
            return

        with self._lifecycle_lock:
            result = self.processor.process(message.topic, message.payload)

        if result.status == "accepted":
            node_id = result.node_id or (ingress.node_id if ingress is not None else None)
            canonical_document: dict[str, Any] | None = None
            for outgoing in result.messages:
                if node_id is not None:
                    _published, allowed = self._publish_for_node(node_id, outgoing)
                    if not allowed:
                        with self._lifecycle_lock:
                            self.processor.clear_node_state(node_id)
                            self.discovery.clear_node_cache(node_id)
                        _LOGGER.info(
                            "Dropped accepted telemetry after retirement node=%s",
                            node_id,
                        )
                        return
                else:
                    self._publish(outgoing)
                if outgoing.topic.endswith("/telemetry"):
                    canonical_document = outgoing.payload
            if canonical_document is not None:
                self._publish_discovery(canonical_document)
                raw_fw = canonical_document.get("fw_version")
                self._observe_node_ota_telemetry(
                    str(canonical_document["node_id"]),
                    fw_version=raw_fw if isinstance(raw_fw, str) else None,
                    ingress_source="direct",
                )
            _LOGGER.info("Accepted telemetry node=%s key=%s", result.node_id, result.dedup_key)
            return

        if result.status == "duplicate":
            _LOGGER.debug("Ignored duplicate telemetry node=%s key=%s", result.node_id, result.dedup_key)
            return

        _LOGGER.warning("Rejected telemetry node=%s reason=%s", result.node_id, result.reason)
        if result.node_id:
            self._publish_diagnostic(result.node_id, result.reason or "unknown validation error")

    def _tick_node_ota(self) -> None:
        if self.node_ota_manager is None:
            return
        now_mono = time.monotonic()
        if (
            self._last_node_ota_sync_mono == 0.0
            or now_mono - self._last_node_ota_sync_mono >= self.settings.node_ota_sync_interval_s
        ):
            self._last_node_ota_sync_mono = now_mono
            try:
                self.node_ota_manager.sync_from_remote()
                self._publish_node_ota_surface()
            except Exception as exc:
                _LOGGER.debug("Node OTA remote sync skipped or failed: %s", exc)
        expired = self.node_ota_manager.expire_stale_jobs()
        for outgoing in expired.messages:
            target_node = self._extract_node_ota_topic_node_id(outgoing.topic)
            if target_node is not None:
                self._publish_for_node(target_node, outgoing)
            else:
                self._publish(outgoing)
        for affected_node in expired.affected_nodes:
            self._publish_node_ota_surface(affected_node)

    def run(self) -> None:
        _LOGGER.info(
            "Starting greenhouse-manager system_id=%s broker=%s:%d "
            "ha_discovery=%s pairing_intake=%s history_replay=%s n3w_runtime=%s node_ota=%s",
            self.settings.system_id,
            self.settings.mqtt_host,
            self.settings.mqtt_port,
            self.settings.ha_discovery_enabled,
            self.settings.pairing_intake_enabled,
            self.settings.history_replay_enabled,
            self.settings.n3w_runtime_enabled,
            self.node_ota_manager is not None,
        )
        loop_started = False
        try:
            if self.history_worker is not None:
                self.history_worker.start()
            if self.node_ota_server is not None:
                self.node_ota_server.start()
            self.client.connect(
                self.settings.mqtt_host,
                self.settings.mqtt_port,
                keepalive=60,
            )
            self.client.loop_start()
            loop_started = True
            while True:
                time.sleep(5)
                if self.history_worker is not None and not self.history_worker.is_alive:
                    health = self.history_worker.health
                    _LOGGER.error(
                        "C-06 history worker stopped; restarting failures=%d "
                        "last_stage=%s last_type=%s",
                        health.failure_count,
                        health.last_failure_stage,
                        health.last_failure_type,
                    )
                    self.history_worker.start()
                if self.pairing_processor is not None:
                    expired = self.pairing_processor.expire_pending()
                    if expired:
                        _LOGGER.info("Expired pairing registrations count=%d", expired)
                self._publish_ota_monitoring_self_test()
                self._process_retirement_jobs()
                if self.ota_manager is not None:
                    self._publish_ota_surface()
                self._tick_node_ota()
                self._publish_n3l_diagnostics()
                with self._lifecycle_lock:
                    stale_messages = self.processor.stale_messages()
                for message in stale_messages:
                    node_id = (
                        message.payload.get("node_id")
                        if isinstance(message.payload, dict)
                        else None
                    )
                    if isinstance(node_id, str):
                        published, allowed = self._publish_for_node(node_id, message)
                        if not allowed:
                            with self._lifecycle_lock:
                                self.processor.clear_node_state(node_id)
                            continue
                        if published:
                            _LOGGER.info("Published unavailable state topic=%s", message.topic)
                            continue
                        with self._lifecycle_lock:
                            self.processor.mark_unavailable_publish_failed(node_id)
                        _LOGGER.warning("Deferred unavailable state topic=%s; will retry", message.topic)
                        continue
                    if self._publish(message):
                        _LOGGER.info("Published unavailable state topic=%s", message.topic)
                        continue
                    _LOGGER.warning("Deferred unavailable state topic=%s; will retry", message.topic)
        except KeyboardInterrupt:
            _LOGGER.info("Stopping greenhouse-manager")
        finally:
            self.client.disconnect()
            if loop_started:
                self.client.loop_stop()
            if self.node_ota_server is not None:
                with suppress(Exception):
                    self.node_ota_server.close()
            if self.node_ota_manager is not None:
                with suppress(Exception):
                    self.node_ota_manager.close()
            if self.history_worker is not None:
                self.history_worker.stop()
            if self.history_store is not None:
                self.history_store.close()
            if self.registration_registry is not None:
                self.registration_registry.close()
            if self._owned_n3l_replay_registry is not None:
                with suppress(Exception):
                    self._owned_n3l_replay_registry.close()  # type: ignore[attr-defined]
            if self._owned_n3l_router is not None:
                with suppress(Exception):
                    self._owned_n3l_router.close()
