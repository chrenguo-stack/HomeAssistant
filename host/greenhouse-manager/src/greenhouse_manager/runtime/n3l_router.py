from __future__ import annotations

import base64
import re
import threading
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Literal

from .n3l_store import (
    MAX_UINT32,
    N3lSequenceExhaustedError,
    N3lSqliteStore,
    N3lStorageError,
)
from .n3l_wire import (
    CMD_MAX_ARG_LEN,
    CMD_MAX_WINDOW_S,
    MAX_SHORT_ADDR,
    MIN_SHORT_ADDR,
    TS1_MAX_ERROR_S,
    TS1_MAX_MAX_AGE_S,
    TS1_MIN_MAX_AGE_S,
    ActionCode,
    CmdAckBody,
    CmdAckStatus,
    CmdReqBody,
    FrameHeader,
    FrameType,
    HandoverBody,
    HandoverReason,
    TimeSyncBody,
    encode_frame,
)
from .topics import gateway_tx_topic

GATEWAY_HEARTBEAT_INTERVAL_S = 15
GATEWAY_OFFLINE_TIMEOUT_S = 45
TS1_DEFAULT_ERROR_S = 2
TS1_DEFAULT_MAX_AGE_S = 21600
TS1_DEFAULT_COOLDOWN_S = 15
TS1_TX_TTL_S = 10
DEFAULT_LORA_CHANNEL = 23

VALID_LORA_ROLES = frozenset(
    {"sensor_battery", "control_mains", "mixed_mains", "gateway_mains"}
)
CONTROL_CAPABLE_ROLES = frozenset({"control_mains", "mixed_mains"})
_ID_RE = re.compile(r"^[A-Za-z0-9_-]{3,64}$")


def _utc_now(now: datetime | None = None) -> datetime:
    current = now if now is not None else datetime.now(UTC)
    if current.tzinfo is None:
        raise ValueError("timestamp must be timezone-aware")
    return current.astimezone(UTC)


def _validate_id(value: str, label: str) -> str:
    if not isinstance(value, str) or _ID_RE.fullmatch(value) is None:
        raise ValueError(f"{label} must match [A-Za-z0-9_-]{{3,64}}")
    return value


def _validate_short_addr(addr: int, label: str = "short_addr") -> int:
    if (
        not isinstance(addr, int)
        or isinstance(addr, bool)
        or not MIN_SHORT_ADDR <= addr <= MAX_SHORT_ADDR
    ):
        raise ValueError(f"{label} must be in 1..65534")
    return addr


def _validate_channel(channel: int) -> int:
    if not isinstance(channel, int) or isinstance(channel, bool) or not 0 <= channel <= 83:
        raise ValueError("channel must be in 0..83")
    return channel


@dataclass(frozen=True, slots=True)
class GatewayLease:
    gateway_id: str
    system_id: str
    short_addr: int
    expires_at: datetime
    revoked: bool = False
    channel: int = DEFAULT_LORA_CHANNEL


@dataclass(frozen=True, slots=True)
class GatewayStatusSnapshot:
    gateway_id: str
    short_addr: int
    uptime_s: int
    accepting_nodes: bool
    mains_powered: bool
    radio_healthy: bool
    active_children: tuple[str, ...]
    tx_queue_depth: int
    dropped_frames: int
    fw_version: str | None
    last_heartbeat_at: datetime


@dataclass(frozen=True, slots=True)
class LoraNodeRecord:
    node_id: str
    lora_short_addr: int
    lora_role: str
    lora_key_epoch: int
    node_root_key: bytes
    transport: str = "lora"
    channel: int = DEFAULT_LORA_CHANNEL
    last_boot_id: int | None = None


@dataclass(frozen=True, slots=True)
class NodeRoute:
    node_id: str
    active_gateway_id: str
    path_version: int
    updated_at: datetime
    last_handover_reason: HandoverReason | None = None


@dataclass(frozen=True, slots=True)
class DownlinkTxDirective:
    gateway_id: str
    topic: str
    payload: dict[str, Any]
    frame_bytes: bytes


@dataclass(frozen=True, slots=True)
class InFlightCommand:
    cmd_id: int
    node_id: str
    gateway_id: str
    path_version: int
    boot_id: int
    action_code: int
    args: bytes
    issued_unix_s: int
    expires_unix_s: int
    tx_id: str
    status: str
    ack_status: CmdAckStatus | None = None
    executed_unix_s: int | None = None
    cmd_high_water: int | None = None
    effect_count: int | None = None


@dataclass(frozen=True, slots=True)
class GatewayHeartbeatResult:
    status: Literal["accepted", "rejected"]
    gateway_id: str
    code: str | None = None
    snapshot: GatewayStatusSnapshot | None = None


@dataclass(frozen=True, slots=True)
class HandoverResult:
    status: Literal["accepted", "duplicate", "rejected"]
    node_id: str
    gateway_id: str
    code: str | None = None
    route: NodeRoute | None = None


@dataclass(frozen=True, slots=True)
class CommandDispatchResult:
    status: Literal["dispatched", "rejected"]
    node_id: str
    code: str | None = None
    command: InFlightCommand | None = None
    tx: DownlinkTxDirective | None = None


@dataclass(frozen=True, slots=True)
class TimeSyncIssueResult:
    status: Literal["issued", "cooldown_suppressed", "rejected"]
    node_id: str
    code: str | None = None
    sync_seq: int | None = None
    tx: DownlinkTxDirective | None = None


@dataclass(frozen=True, slots=True)
class CmdAckHandlingResult:
    status: Literal["accepted", "stale_path", "duplicate", "unknown", "rejected"]
    node_id: str
    gateway_id: str
    cmd_id: int
    code: str | None = None
    command: InFlightCommand | None = None
    ts1_tx: DownlinkTxDirective | None = None
    ts1_suppressed_by_cooldown: bool = False


@dataclass(slots=True)
class N3lRouterCounters:
    gateway_lease_rejected: int = 0
    gateway_heartbeats_accepted: int = 0
    handovers_accepted: int = 0
    handovers_duplicate: int = 0
    handovers_rejected: int = 0
    commands_dispatched: int = 0
    commands_rejected: int = 0
    cmd_ack_accepted: int = 0
    cmd_ack_stale_path: int = 0
    cmd_ack_duplicate: int = 0
    cmd_ack_unknown: int = 0
    ts1_issued: int = 0
    ts1_cooldown_suppressed: int = 0
    storage_errors: int = 0
    sequence_exhausted: int = 0


class N3lRouter:
    """Application-layer N3-L gateway lease, single-active-path, command, and TS1 router."""

    def __init__(
        self,
        *,
        system_id: str,
        gateway_offline_timeout_s: int = GATEWAY_OFFLINE_TIMEOUT_S,
        ts1_cooldown_s: int = TS1_DEFAULT_COOLDOWN_S,
        state_db_path: str | Path | None = None,
        store: N3lSqliteStore | None = None,
    ) -> None:
        self.system_id = _validate_id(system_id, "system_id")
        if gateway_offline_timeout_s < 1:
            raise ValueError("gateway_offline_timeout_s must be positive")
        if ts1_cooldown_s < 0:
            raise ValueError("ts1_cooldown_s must be non-negative")
        if state_db_path is not None and store is not None:
            raise ValueError("Specify either state_db_path or store, not both")
        self.gateway_offline_timeout_s = gateway_offline_timeout_s
        self.ts1_cooldown_s = ts1_cooldown_s
        self._owns_store = state_db_path is not None
        self._store: N3lSqliteStore | None = (
            N3lSqliteStore(state_db_path) if state_db_path is not None else store
        )

        self._lock = threading.RLock()
        self._leases: dict[str, GatewayLease] = {}
        self._gw_short_to_id: dict[int, str] = {}
        self._gw_status: dict[str, GatewayStatusSnapshot] = {}

        self._nodes: dict[str, LoraNodeRecord] = {}
        self._node_short_to_id: dict[int, str] = {}
        self._routes: dict[str, NodeRoute] = {}

        self._next_cmd_id: dict[str, int] = {}
        self._in_flight_cmd: dict[str, InFlightCommand] = {}
        self._cmd_history: dict[tuple[str, int], InFlightCommand] = {}

        self._next_sync_seq: dict[str, int] = {}
        self._last_ts1_at: dict[str, datetime] = {}

        self.counters = N3lRouterCounters()

        if self._store is not None:
            self._restore_from_store()

    def close(self) -> None:
        with self._lock:
            if self._owns_store and self._store is not None:
                self._store.close()
                self._store = None

    def _restore_from_store(self) -> None:
        assert self._store is not None
        for row in self._store.load_gateway_leases(self.system_id):
            lease = GatewayLease(
                gateway_id=str(row["gateway_id"]),
                system_id=str(row["system_id"]),
                short_addr=int(row["short_addr"]),  # type: ignore[arg-type]
                expires_at=row["expires_at"],  # type: ignore[arg-type]
                revoked=bool(row["revoked"]),
                channel=int(row["channel"]),  # type: ignore[arg-type]
            )
            self._leases[lease.gateway_id] = lease
            if not lease.revoked:
                self._gw_short_to_id[lease.short_addr] = lease.gateway_id

        for row in self._store.load_nodes(self.system_id):
            rec = LoraNodeRecord(
                node_id=str(row["node_id"]),
                lora_short_addr=int(row["lora_short_addr"]),  # type: ignore[arg-type]
                lora_role=str(row["lora_role"]),
                lora_key_epoch=int(row["lora_key_epoch"]),  # type: ignore[arg-type]
                node_root_key=row["node_root_key"],  # type: ignore[arg-type]
                channel=int(row["channel"]),  # type: ignore[arg-type]
                last_boot_id=row["last_boot_id"],  # type: ignore[arg-type]
            )
            self._nodes[rec.node_id] = rec
            self._node_short_to_id[rec.lora_short_addr] = rec.node_id

        for row in self._store.load_routes(self.system_id):
            reason_raw = row["last_handover_reason"]
            route = NodeRoute(
                node_id=str(row["node_id"]),
                active_gateway_id=str(row["active_gateway_id"]),
                path_version=int(row["path_version"]),  # type: ignore[arg-type]
                updated_at=row["updated_at"],  # type: ignore[arg-type]
                last_handover_reason=(
                    HandoverReason(int(reason_raw)) if reason_raw is not None else None  # type: ignore[arg-type]
                ),
            )
            self._routes[route.node_id] = route

        for (node_id, purpose), high_water in self._store.load_sequences(self.system_id).items():
            if purpose == "cmd_id":
                self._next_cmd_id[node_id] = high_water
            elif purpose == "sync_seq":
                self._next_sync_seq[node_id] = high_water

        for row in self._store.load_commands(self.system_id):
            ack_raw = row["ack_status"]
            cmd = InFlightCommand(
                cmd_id=int(row["cmd_id"]),  # type: ignore[arg-type]
                node_id=str(row["node_id"]),
                gateway_id=str(row["gateway_id"]),
                path_version=int(row["path_version"]),  # type: ignore[arg-type]
                boot_id=int(row["boot_id"]),  # type: ignore[arg-type]
                action_code=int(row["action_code"]),  # type: ignore[arg-type]
                args=row["args"],  # type: ignore[arg-type]
                issued_unix_s=int(row["issued_unix_s"]),  # type: ignore[arg-type]
                expires_unix_s=int(row["expires_unix_s"]),  # type: ignore[arg-type]
                tx_id=str(row["tx_id"]),
                status=str(row["status"]),
                ack_status=(
                    CmdAckStatus(int(ack_raw)) if ack_raw is not None else None  # type: ignore[arg-type]
                ),
                executed_unix_s=row["executed_unix_s"],  # type: ignore[arg-type]
                cmd_high_water=row["cmd_high_water"],  # type: ignore[arg-type]
                effect_count=row["effect_count"],  # type: ignore[arg-type]
            )
            if cmd.cmd_id > self._next_cmd_id.get(cmd.node_id, 0):
                self._next_cmd_id[cmd.node_id] = cmd.cmd_id
            if cmd.status == "pending":
                active_route = self._routes.get(cmd.node_id)
                if active_route is not None and (
                    cmd.path_version < active_route.path_version
                    or cmd.gateway_id != active_route.active_gateway_id
                ):
                    cmd = InFlightCommand(
                        cmd_id=cmd.cmd_id,
                        node_id=cmd.node_id,
                        gateway_id=cmd.gateway_id,
                        path_version=cmd.path_version,
                        boot_id=cmd.boot_id,
                        action_code=cmd.action_code,
                        args=cmd.args,
                        issued_unix_s=cmd.issued_unix_s,
                        expires_unix_s=cmd.expires_unix_s,
                        tx_id=cmd.tx_id,
                        status="superseded",
                        ack_status=cmd.ack_status,
                        executed_unix_s=cmd.executed_unix_s,
                        cmd_high_water=cmd.cmd_high_water,
                        effect_count=cmd.effect_count,
                    )
                    self._store.save_command(self.system_id, cmd)
                else:
                    self._in_flight_cmd[cmd.node_id] = cmd
            self._cmd_history[(cmd.node_id, cmd.cmd_id)] = cmd

    def refresh_from_store(self) -> None:
        """Reload persisted leases, nodes, routes, sequences, and commands from SQLite."""
        with self._lock:
            if self._store is None:
                return
            self._leases.clear()
            self._gw_short_to_id.clear()
            self._nodes.clear()
            self._node_short_to_id.clear()
            self._routes.clear()
            self._in_flight_cmd.clear()
            self._cmd_history.clear()
            self._restore_from_store()

    def retire_node(self, node_id: str) -> dict[str, object]:
        """Idempotently retire a LoRa child node while preserving sequence high-water marks."""
        with self._lock:
            summary: dict[str, object]
            if self._store is not None:
                summary = self._store.retire_node(self.system_id, node_id)
            else:
                existing = self._nodes.get(node_id)
                pending = self._in_flight_cmd.get(node_id)
                summary = {
                    "node_removed": existing is not None,
                    "released_short_addr": (
                        existing.lora_short_addr if existing is not None else None
                    ),
                    "route_removed": node_id in self._routes,
                    "commands_superseded": (
                        1 if pending is not None and pending.status == "pending" else 0
                    ),
                }
            removed_node = self._nodes.pop(node_id, None)
            if (
                removed_node is not None
                and self._node_short_to_id.get(removed_node.lora_short_addr) == node_id
            ):
                self._node_short_to_id.pop(removed_node.lora_short_addr, None)
            self._routes.pop(node_id, None)
            pending_cmd = self._in_flight_cmd.pop(node_id, None)
            if pending_cmd is not None and pending_cmd.status == "pending":
                superseded = InFlightCommand(
                    cmd_id=pending_cmd.cmd_id,
                    node_id=pending_cmd.node_id,
                    gateway_id=pending_cmd.gateway_id,
                    path_version=pending_cmd.path_version,
                    boot_id=pending_cmd.boot_id,
                    action_code=pending_cmd.action_code,
                    args=pending_cmd.args,
                    issued_unix_s=pending_cmd.issued_unix_s,
                    expires_unix_s=pending_cmd.expires_unix_s,
                    tx_id=pending_cmd.tx_id,
                    status="superseded",
                )
                self._cmd_history[(node_id, superseded.cmd_id)] = superseded
            self._last_ts1_at.pop(node_id, None)
            return summary

    def retire_gateway(self, gateway_id: str) -> dict[str, object]:
        """Idempotently revoke a LoRa gateway lease and clear routes/pending commands."""
        with self._lock:
            summary: dict[str, object]
            if self._store is not None:
                summary = self._store.retire_gateway(self.system_id, gateway_id)
            else:
                lease = self._leases.get(gateway_id)
                affected_routes = [
                    nid
                    for nid, route in self._routes.items()
                    if route.active_gateway_id == gateway_id
                ]
                affected_cmds = [
                    cmd
                    for cmd in self._in_flight_cmd.values()
                    if cmd.gateway_id == gateway_id and cmd.status == "pending"
                ]
                summary = {
                    "lease_revoked": lease is not None and not lease.revoked,
                    "released_short_addr": (
                        lease.short_addr if lease is not None and not lease.revoked else None
                    ),
                    "routes_cleared": len(affected_routes),
                    "commands_superseded": len(affected_cmds),
                }
            lease = self._leases.get(gateway_id)
            if lease is not None:
                if self._gw_short_to_id.get(lease.short_addr) == gateway_id:
                    self._gw_short_to_id.pop(lease.short_addr, None)
                self._leases[gateway_id] = GatewayLease(
                    gateway_id=lease.gateway_id,
                    system_id=lease.system_id,
                    short_addr=lease.short_addr,
                    expires_at=lease.expires_at,
                    revoked=True,
                    channel=lease.channel,
                )
            self._gw_status.pop(gateway_id, None)
            for nid in [
                nid for nid, route in self._routes.items() if route.active_gateway_id == gateway_id
            ]:
                self._routes.pop(nid, None)
            for nid, cmd in list(self._in_flight_cmd.items()):
                if cmd.gateway_id == gateway_id and cmd.status == "pending":
                    superseded = InFlightCommand(
                        cmd_id=cmd.cmd_id,
                        node_id=cmd.node_id,
                        gateway_id=cmd.gateway_id,
                        path_version=cmd.path_version,
                        boot_id=cmd.boot_id,
                        action_code=cmd.action_code,
                        args=cmd.args,
                        issued_unix_s=cmd.issued_unix_s,
                        expires_unix_s=cmd.expires_unix_s,
                        tx_id=cmd.tx_id,
                        status="superseded",
                    )
                    self._cmd_history[(nid, superseded.cmd_id)] = superseded
                    self._in_flight_cmd.pop(nid, None)
            return summary

    # ------------------------------------------------------------------
    # Gateway lease & heartbeat registry (ADR-0012 #3)
    # ------------------------------------------------------------------

    def register_gateway_lease(self, lease: GatewayLease) -> None:
        _validate_id(lease.gateway_id, "gateway_id")
        _validate_id(lease.system_id, "system_id")
        _validate_short_addr(lease.short_addr, "gateway short_addr")
        _validate_channel(lease.channel)
        expires_at = _utc_now(lease.expires_at)
        normalized = GatewayLease(
            gateway_id=lease.gateway_id,
            system_id=lease.system_id,
            short_addr=lease.short_addr,
            expires_at=expires_at,
            revoked=bool(lease.revoked),
            channel=lease.channel,
        )
        with self._lock:
            if normalized.system_id == self.system_id:
                existing_node = self._node_short_to_id.get(normalized.short_addr)
                if existing_node is not None and not normalized.revoked:
                    raise ValueError(
                        f"short_addr {normalized.short_addr} already assigned to node {existing_node}"
                    )
                existing_gw = self._gw_short_to_id.get(normalized.short_addr)
                if (
                    existing_gw is not None
                    and existing_gw != normalized.gateway_id
                    and not normalized.revoked
                ):
                    raise ValueError(
                        f"short_addr {normalized.short_addr} already assigned to gateway {existing_gw}"
                    )
                prev = self._leases.get(normalized.gateway_id)
                if (
                    prev is not None
                    and prev.system_id == self.system_id
                    and self._gw_short_to_id.get(prev.short_addr) == normalized.gateway_id
                ):
                    self._gw_short_to_id.pop(prev.short_addr, None)
                if not normalized.revoked:
                    self._gw_short_to_id[normalized.short_addr] = normalized.gateway_id
            if self._store is not None and normalized.system_id == self.system_id:
                self._store.save_gateway_lease(normalized)
            self._leases[normalized.gateway_id] = normalized

    def revoke_gateway_lease(self, gateway_id: str) -> None:
        with self._lock:
            lease = self._leases.get(gateway_id)
            if lease is None:
                raise KeyError(gateway_id)
            revoked_lease = GatewayLease(
                gateway_id=lease.gateway_id,
                system_id=lease.system_id,
                short_addr=lease.short_addr,
                expires_at=lease.expires_at,
                revoked=True,
                channel=lease.channel,
            )
            if self._store is not None and revoked_lease.system_id == self.system_id:
                self._store.save_gateway_lease(revoked_lease)
            if self._gw_short_to_id.get(lease.short_addr) == gateway_id:
                self._gw_short_to_id.pop(lease.short_addr, None)
            self._gw_status.pop(gateway_id, None)
            self._leases[gateway_id] = revoked_lease

    def get_gateway_lease(self, gateway_id: str) -> GatewayLease | None:
        with self._lock:
            return self._leases.get(gateway_id)

    def authorize_gateway(
        self,
        gateway_id: str,
        *,
        system_id: str,
        now: datetime | None = None,
    ) -> tuple[bool, str | None, GatewayLease | None]:
        current = _utc_now(now)
        with self._lock:
            if system_id != self.system_id:
                self.counters.gateway_lease_rejected += 1
                return (False, "gateway_system_mismatch", None)
            lease = self._leases.get(gateway_id)
            if lease is None:
                self.counters.gateway_lease_rejected += 1
                return (False, "gateway_not_licensed", None)
            if lease.system_id != self.system_id:
                self.counters.gateway_lease_rejected += 1
                return (False, "gateway_system_mismatch", None)
            if lease.revoked:
                self.counters.gateway_lease_rejected += 1
                return (False, "gateway_lease_revoked", None)
            if current >= lease.expires_at:
                self.counters.gateway_lease_rejected += 1
                return (False, "gateway_lease_expired", None)
            return (True, None, lease)

    def record_gateway_heartbeat(
        self,
        *,
        system_id: str,
        gateway_id: str,
        short_addr: int,
        uptime_s: int,
        accepting_nodes: bool,
        mains_powered: bool,
        radio_healthy: bool,
        active_children: tuple[str, ...],
        tx_queue_depth: int = 0,
        dropped_frames: int = 0,
        fw_version: str | None = None,
        now: datetime | None = None,
    ) -> GatewayHeartbeatResult:
        current = _utc_now(now)
        with self._lock:
            allowed, reason, lease = self.authorize_gateway(
                gateway_id, system_id=system_id, now=current
            )
            if not allowed or lease is None:
                return GatewayHeartbeatResult(
                    status="rejected", gateway_id=gateway_id, code=reason
                )
            if short_addr != lease.short_addr:
                self.counters.gateway_lease_rejected += 1
                return GatewayHeartbeatResult(
                    status="rejected",
                    gateway_id=gateway_id,
                    code="gateway_short_addr_mismatch",
                )
            snapshot = GatewayStatusSnapshot(
                gateway_id=gateway_id,
                short_addr=short_addr,
                uptime_s=uptime_s,
                accepting_nodes=accepting_nodes,
                mains_powered=mains_powered,
                radio_healthy=radio_healthy,
                active_children=tuple(active_children),
                tx_queue_depth=tx_queue_depth,
                dropped_frames=dropped_frames,
                fw_version=fw_version,
                last_heartbeat_at=current,
            )
            self._gw_status[gateway_id] = snapshot
            self.counters.gateway_heartbeats_accepted += 1
            return GatewayHeartbeatResult(
                status="accepted", gateway_id=gateway_id, snapshot=snapshot
            )

    def get_gateway_status(self, gateway_id: str) -> GatewayStatusSnapshot | None:
        with self._lock:
            return self._gw_status.get(gateway_id)

    def is_gateway_online(self, gateway_id: str, *, now: datetime | None = None) -> bool:
        current = _utc_now(now)
        with self._lock:
            lease = self._leases.get(gateway_id)
            if (
                lease is None
                or lease.system_id != self.system_id
                or lease.revoked
                or current >= lease.expires_at
            ):
                return False
            status = self._gw_status.get(gateway_id)
            if status is None or not status.radio_healthy:
                return False
            elapsed = (current - status.last_heartbeat_at).total_seconds()
            return elapsed < self.gateway_offline_timeout_s

    def detect_offline_gateways(self, *, now: datetime | None = None) -> tuple[str, ...]:
        current = _utc_now(now)
        with self._lock:
            offline: list[str] = []
            for gw_id, lease in self._leases.items():
                if lease.system_id != self.system_id:
                    continue
                if not self.is_gateway_online(gw_id, now=current):
                    offline.append(gw_id)
            offline.sort()
            return tuple(offline)

    # ------------------------------------------------------------------
    # LoRa node registry (ADR-0012 #1 / #2)
    # ------------------------------------------------------------------

    def register_node(self, record: LoraNodeRecord) -> None:
        _validate_id(record.node_id, "node_id")
        _validate_short_addr(record.lora_short_addr, "lora_short_addr")
        _validate_channel(record.channel)
        if record.transport != "lora":
            raise ValueError("N3-L node registry requires transport='lora'")
        if record.lora_role not in VALID_LORA_ROLES or record.lora_role == "gateway_mains":
            raise ValueError(f"Unsupported child node lora_role: {record.lora_role}")
        if (
            not isinstance(record.lora_key_epoch, int)
            or isinstance(record.lora_key_epoch, bool)
            or record.lora_key_epoch < 1
        ):
            raise ValueError("lora_key_epoch must be >= 1")
        if not isinstance(record.node_root_key, bytes) or len(record.node_root_key) != 32:
            raise ValueError("node_root_key must be 32 bytes")
        if not any(record.node_root_key):
            raise ValueError("node_root_key must not be all-zero")
        if record.last_boot_id is not None and (
            not isinstance(record.last_boot_id, int)
            or isinstance(record.last_boot_id, bool)
            or record.last_boot_id < 1
        ):
            raise ValueError("last_boot_id must be >= 1")

        with self._lock:
            existing_gw = self._gw_short_to_id.get(record.lora_short_addr)
            if existing_gw is not None:
                raise ValueError(
                    f"lora_short_addr {record.lora_short_addr} already assigned to gateway {existing_gw}"
                )
            existing_node = self._node_short_to_id.get(record.lora_short_addr)
            if existing_node is not None and existing_node != record.node_id:
                raise ValueError(
                    f"lora_short_addr {record.lora_short_addr} already assigned to node {existing_node}"
                )
            prev = self._nodes.get(record.node_id)
            if self._store is not None:
                self._store.save_node(self.system_id, record)
            if prev is not None:
                self._node_short_to_id.pop(prev.lora_short_addr, None)
            self._nodes[record.node_id] = record
            self._node_short_to_id[record.lora_short_addr] = record.node_id

    def get_node(self, node_id: str) -> LoraNodeRecord | None:
        with self._lock:
            return self._nodes.get(node_id)

    def get_node_by_short_addr(self, short_addr: int) -> LoraNodeRecord | None:
        with self._lock:
            node_id = self._node_short_to_id.get(short_addr)
            return self._nodes.get(node_id) if node_id is not None else None

    def update_node_boot_id(self, node_id: str, boot_id: int) -> None:
        if not isinstance(boot_id, int) or isinstance(boot_id, bool) or boot_id < 1:
            return
        with self._lock:
            node = self._nodes.get(node_id)
            if node is None:
                return
            if node.last_boot_id is None or boot_id > node.last_boot_id:
                updated = LoraNodeRecord(
                    node_id=node.node_id,
                    lora_short_addr=node.lora_short_addr,
                    lora_role=node.lora_role,
                    lora_key_epoch=node.lora_key_epoch,
                    node_root_key=node.node_root_key,
                    transport=node.transport,
                    channel=node.channel,
                    last_boot_id=boot_id,
                )
                if self._store is not None:
                    self._store.save_node(self.system_id, updated)
                self._nodes[node_id] = updated

    # ------------------------------------------------------------------
    # Single-active-path routing table & failover handover (ADR-0012 #4)
    # ------------------------------------------------------------------

    def get_route(self, node_id: str) -> NodeRoute | None:
        with self._lock:
            return self._routes.get(node_id)

    def bind_node_path(
        self,
        *,
        node_id: str,
        gateway_id: str,
        path_version: int = 1,
        now: datetime | None = None,
    ) -> NodeRoute:
        current = _utc_now(now)
        if not isinstance(path_version, int) or isinstance(path_version, bool) or path_version < 1:
            raise ValueError("path_version must be >= 1")
        with self._lock:
            if node_id not in self._nodes:
                raise KeyError(f"Unknown LoRa node: {node_id}")
            allowed, reason, _lease = self.authorize_gateway(
                gateway_id, system_id=self.system_id, now=current
            )
            if not allowed:
                raise ValueError(f"Gateway not authorized: {reason}")
            existing = self._routes.get(node_id)
            if existing is not None and path_version <= existing.path_version:
                raise ValueError("path_version must strictly advance over existing route")
            route = NodeRoute(
                node_id=node_id,
                active_gateway_id=gateway_id,
                path_version=path_version,
                updated_at=current,
                last_handover_reason=HandoverReason.INITIAL_BIND,
            )
            if self._store is not None:
                self._store.save_route(self.system_id, route)
            self._routes[node_id] = route
            return route

    def accept_handover(
        self,
        *,
        node_id: str,
        gateway_id: str,
        header: FrameHeader,
        body: HandoverBody,
        now: datetime | None = None,
    ) -> HandoverResult:
        current = _utc_now(now)
        with self._lock:
            allowed, reason, lease = self.authorize_gateway(
                gateway_id, system_id=self.system_id, now=current
            )
            if not allowed or lease is None:
                self.counters.handovers_rejected += 1
                return HandoverResult(
                    status="rejected", node_id=node_id, gateway_id=gateway_id, code=reason
                )
            node = self._nodes.get(node_id)
            if node is None:
                self.counters.handovers_rejected += 1
                return HandoverResult(
                    status="rejected",
                    node_id=node_id,
                    gateway_id=gateway_id,
                    code="unknown_lora_node",
                )
            if header.src_short != node.lora_short_addr:
                self.counters.handovers_rejected += 1
                return HandoverResult(
                    status="rejected",
                    node_id=node_id,
                    gateway_id=gateway_id,
                    code="src_short_mismatch",
                )
            if header.dst_short != lease.short_addr:
                self.counters.handovers_rejected += 1
                return HandoverResult(
                    status="rejected",
                    node_id=node_id,
                    gateway_id=gateway_id,
                    code="handover_dst_gateway_mismatch",
                )

            self.update_node_boot_id(node_id, header.boot_id)

            existing = self._routes.get(node_id)
            if existing is not None:
                if body.new_path_version < existing.path_version:
                    self.counters.handovers_rejected += 1
                    return HandoverResult(
                        status="rejected",
                        node_id=node_id,
                        gateway_id=gateway_id,
                        code="stale_path_version",
                        route=existing,
                    )
                if body.new_path_version == existing.path_version:
                    if existing.active_gateway_id == gateway_id:
                        self.counters.handovers_duplicate += 1
                        return HandoverResult(
                            status="duplicate",
                            node_id=node_id,
                            gateway_id=gateway_id,
                            code="duplicate_handover",
                            route=existing,
                        )
                    self.counters.handovers_rejected += 1
                    return HandoverResult(
                        status="rejected",
                        node_id=node_id,
                        gateway_id=gateway_id,
                        code="path_version_conflict",
                        route=existing,
                    )

            new_route = NodeRoute(
                node_id=node_id,
                active_gateway_id=gateway_id,
                path_version=body.new_path_version,
                updated_at=current,
                last_handover_reason=body.reason,
            )
            pending = self._in_flight_cmd.get(node_id)
            superseded: InFlightCommand | None = None
            if pending is not None and pending.status == "pending":
                superseded = InFlightCommand(
                    cmd_id=pending.cmd_id,
                    node_id=pending.node_id,
                    gateway_id=pending.gateway_id,
                    path_version=pending.path_version,
                    boot_id=pending.boot_id,
                    action_code=pending.action_code,
                    args=pending.args,
                    issued_unix_s=pending.issued_unix_s,
                    expires_unix_s=pending.expires_unix_s,
                    tx_id=pending.tx_id,
                    status="superseded",
                )
            if self._store is not None:
                self._store.commit_handover(self.system_id, new_route, superseded)
            self._routes[node_id] = new_route
            if superseded is not None:
                self._cmd_history[(node_id, superseded.cmd_id)] = superseded
                self._in_flight_cmd.pop(node_id, None)

            self.counters.handovers_accepted += 1
            return HandoverResult(
                status="accepted",
                node_id=node_id,
                gateway_id=gateway_id,
                route=new_route,
            )

    # ------------------------------------------------------------------
    # Authorized single-in-flight command dispatcher & CMD_ACK tracking
    # ------------------------------------------------------------------

    def get_in_flight_command(self, node_id: str) -> InFlightCommand | None:
        with self._lock:
            return self._in_flight_cmd.get(node_id)

    def get_command(self, node_id: str, cmd_id: int) -> InFlightCommand | None:
        with self._lock:
            return self._cmd_history.get((node_id, cmd_id))

    def _active_route_and_lease(
        self, node_id: str, *, now: datetime
    ) -> tuple[LoraNodeRecord | None, NodeRoute | None, GatewayLease | None, str | None]:
        node = self._nodes.get(node_id)
        if node is None:
            return (None, None, None, "unknown_lora_node")
        route = self._routes.get(node_id)
        if route is None:
            return (node, None, None, "no_active_route")
        allowed, reason, lease = self.authorize_gateway(
            route.active_gateway_id, system_id=self.system_id, now=now
        )
        if not allowed or lease is None:
            return (node, route, None, reason)
        if not self.is_gateway_online(route.active_gateway_id, now=now):
            return (node, route, lease, "active_gateway_offline")
        return (node, route, lease, None)

    def dispatch_command(
        self,
        *,
        node_id: str,
        action_code: int,
        args: bytes = b"",
        window_s: int = CMD_MAX_WINDOW_S,
        boot_id: int | None = None,
        now: datetime | None = None,
    ) -> CommandDispatchResult:
        current = _utc_now(now)
        now_unix_s = int(current.timestamp())
        with self._lock:
            if (
                not isinstance(window_s, int)
                or isinstance(window_s, bool)
                or not 1 <= window_s <= CMD_MAX_WINDOW_S
            ):
                self.counters.commands_rejected += 1
                return CommandDispatchResult(
                    status="rejected", node_id=node_id, code="cmd_window_out_of_range"
                )
            if not isinstance(args, bytes) or len(args) > CMD_MAX_ARG_LEN:
                self.counters.commands_rejected += 1
                return CommandDispatchResult(
                    status="rejected", node_id=node_id, code="invalid_cmd_args"
                )

            node, route, lease, err = self._active_route_and_lease(node_id, now=current)
            if err is not None or node is None or route is None or lease is None:
                self.counters.commands_rejected += 1
                return CommandDispatchResult(status="rejected", node_id=node_id, code=err)

            if (
                action_code == int(ActionCode.RELAY_SET)
                and node.lora_role not in CONTROL_CAPABLE_ROLES
            ):
                self.counters.commands_rejected += 1
                return CommandDispatchResult(
                    status="rejected", node_id=node_id, code="node_role_not_control_capable"
                )

            target_boot_id = boot_id if boot_id is not None else node.last_boot_id
            if target_boot_id is None or target_boot_id < 1:
                self.counters.commands_rejected += 1
                return CommandDispatchResult(
                    status="rejected", node_id=node_id, code="node_boot_id_unknown"
                )

            pending = self._in_flight_cmd.get(node_id)
            expired_prev: InFlightCommand | None = None
            if pending is not None and pending.status == "pending":
                if now_unix_s > pending.expires_unix_s:
                    expired_prev = InFlightCommand(
                        cmd_id=pending.cmd_id,
                        node_id=pending.node_id,
                        gateway_id=pending.gateway_id,
                        path_version=pending.path_version,
                        boot_id=pending.boot_id,
                        action_code=pending.action_code,
                        args=pending.args,
                        issued_unix_s=pending.issued_unix_s,
                        expires_unix_s=pending.expires_unix_s,
                        tx_id=pending.tx_id,
                        status="expired",
                    )
                else:
                    self.counters.commands_rejected += 1
                    return CommandDispatchResult(
                        status="rejected",
                        node_id=node_id,
                        code="command_in_flight",
                        command=pending,
                    )

            expires_unix_s = now_unix_s + window_s
            cur_cmd = self._next_cmd_id.get(node_id, 0)
            if cur_cmd >= MAX_UINT32:
                self.counters.commands_rejected += 1
                self.counters.sequence_exhausted += 1
                return CommandDispatchResult(
                    status="rejected", node_id=node_id, code="sequence_exhausted"
                )

            if self._store is not None:
                try:
                    cmd_id, tx_id = self._store.reserve_and_record_command(
                        self.system_id,
                        node_id=node_id,
                        gateway_id=route.active_gateway_id,
                        path_version=route.path_version,
                        boot_id=target_boot_id,
                        action_code=action_code,
                        args=args,
                        issued_unix_s=now_unix_s,
                        expires_unix_s=expires_unix_s,
                        tx_id_prefix=f"cmd-{node.lora_short_addr:04x}",
                        min_current=cur_cmd,
                        expired_previous=expired_prev,
                    )
                except N3lSequenceExhaustedError:
                    self.counters.commands_rejected += 1
                    self.counters.sequence_exhausted += 1
                    return CommandDispatchResult(
                        status="rejected", node_id=node_id, code="sequence_exhausted"
                    )
                except N3lStorageError:
                    self.counters.commands_rejected += 1
                    self.counters.storage_errors += 1
                    return CommandDispatchResult(
                        status="rejected", node_id=node_id, code="storage_error"
                    )
            else:
                cmd_id = cur_cmd + 1
                tx_id = f"cmd-{node.lora_short_addr:04x}-{cmd_id}"

            if expired_prev is not None:
                self._cmd_history[(node_id, expired_prev.cmd_id)] = expired_prev
                self._in_flight_cmd.pop(node_id, None)
            self._next_cmd_id[node_id] = cmd_id

            header = FrameHeader(
                frame_type=FrameType.CMD_REQ,
                flags=0,
                src_short=lease.short_addr,
                dst_short=node.lora_short_addr,
                key_epoch=node.lora_key_epoch,
                boot_id=target_boot_id,
                seq=cmd_id,
            )
            body = CmdReqBody(
                path_version=route.path_version,
                issued_unix_s=now_unix_s,
                expires_unix_s=expires_unix_s,
                action_code=action_code,
                args=args,
            )
            frame_bytes = encode_frame(
                header=header,
                body=body,
                system_id=self.system_id,
                root_key=node.node_root_key,
            )

            tx_payload: dict[str, Any] = {
                "schema": "gh.lora.tx/1",
                "tx_id": tx_id,
                "target_node_id": node.node_id,
                "target_short_addr": node.lora_short_addr,
                "channel": lease.channel,
                "path_version": route.path_version,
                "expires_at_s": expires_unix_s,
                "kind": "cmd_req",
                "frame_b64": base64.b64encode(frame_bytes).decode("ascii"),
            }
            command = InFlightCommand(
                cmd_id=cmd_id,
                node_id=node.node_id,
                gateway_id=route.active_gateway_id,
                path_version=route.path_version,
                boot_id=target_boot_id,
                action_code=action_code,
                args=args,
                issued_unix_s=now_unix_s,
                expires_unix_s=expires_unix_s,
                tx_id=tx_id,
                status="pending",
            )
            self._in_flight_cmd[node.node_id] = command
            self._cmd_history[(node.node_id, cmd_id)] = command
            self.counters.commands_dispatched += 1

            directive = DownlinkTxDirective(
                gateway_id=route.active_gateway_id,
                topic=gateway_tx_topic(self.system_id, route.active_gateway_id),
                payload=tx_payload,
                frame_bytes=frame_bytes,
            )
            return CommandDispatchResult(
                status="dispatched",
                node_id=node.node_id,
                command=command,
                tx=directive,
            )

    def handle_cmd_ack(
        self,
        *,
        node_id: str,
        gateway_id: str,
        header: FrameHeader,
        body: CmdAckBody,
        now: datetime | None = None,
    ) -> CmdAckHandlingResult:
        current = _utc_now(now)
        cmd_id = header.seq
        with self._lock:
            node = self._nodes.get(node_id)
            if node is None:
                return CmdAckHandlingResult(
                    status="rejected",
                    node_id=node_id,
                    gateway_id=gateway_id,
                    cmd_id=cmd_id,
                    code="unknown_lora_node",
                )
            self.update_node_boot_id(node_id, header.boot_id)

            route = self._routes.get(node_id)
            if route is not None and body.path_version < route.path_version:
                self.counters.cmd_ack_stale_path += 1
                return CmdAckHandlingResult(
                    status="stale_path",
                    node_id=node_id,
                    gateway_id=gateway_id,
                    cmd_id=cmd_id,
                    code="stale_path_version",
                )

            record = self._cmd_history.get((node_id, cmd_id))
            if record is None:
                self.counters.cmd_ack_unknown += 1
                return CmdAckHandlingResult(
                    status="unknown",
                    node_id=node_id,
                    gateway_id=gateway_id,
                    cmd_id=cmd_id,
                    code="unknown_cmd_id",
                )
            if record.ack_status is not None:
                self.counters.cmd_ack_duplicate += 1
                return CmdAckHandlingResult(
                    status="duplicate",
                    node_id=node_id,
                    gateway_id=gateway_id,
                    cmd_id=cmd_id,
                    code="duplicate_cmd_ack",
                    command=record,
                )
            if body.path_version != record.path_version:
                self.counters.cmd_ack_stale_path += 1
                return CmdAckHandlingResult(
                    status="stale_path",
                    node_id=node_id,
                    gateway_id=gateway_id,
                    cmd_id=cmd_id,
                    code="cmd_path_version_mismatch",
                    command=record,
                )

            updated = InFlightCommand(
                cmd_id=record.cmd_id,
                node_id=record.node_id,
                gateway_id=record.gateway_id,
                path_version=record.path_version,
                boot_id=record.boot_id,
                action_code=record.action_code,
                args=record.args,
                issued_unix_s=record.issued_unix_s,
                expires_unix_s=record.expires_unix_s,
                tx_id=record.tx_id,
                status=body.status.name.lower(),
                ack_status=body.status,
                executed_unix_s=body.executed_unix_s,
                cmd_high_water=body.cmd_high_water,
                effect_count=body.effect_count,
            )
            if self._store is not None:
                self._store.save_command(self.system_id, updated)
            self._cmd_history[(node_id, cmd_id)] = updated
            current_in_flight = self._in_flight_cmd.get(node_id)
            if current_in_flight is not None and current_in_flight.cmd_id == cmd_id:
                self._in_flight_cmd.pop(node_id, None)
            self.counters.cmd_ack_accepted += 1

            ts1_tx: DownlinkTxDirective | None = None
            suppressed = False
            if body.status is CmdAckStatus.REJECT_CLOCK_UNSYNCED:
                ts1_result = self.issue_time_sync(
                    node_id=node_id,
                    boot_id=header.boot_id,
                    enforce_cooldown=True,
                    now=current,
                )
                if ts1_result.status == "issued":
                    ts1_tx = ts1_result.tx
                elif ts1_result.status == "cooldown_suppressed":
                    suppressed = True

            return CmdAckHandlingResult(
                status="accepted",
                node_id=node_id,
                gateway_id=gateway_id,
                cmd_id=cmd_id,
                command=updated,
                ts1_tx=ts1_tx,
                ts1_suppressed_by_cooldown=suppressed,
            )

    # ------------------------------------------------------------------
    # TS1 authenticated time-sync issuer with anti-storm cooldown
    # ------------------------------------------------------------------

    def issue_time_sync(
        self,
        *,
        node_id: str,
        boot_id: int | None = None,
        error_s: int = TS1_DEFAULT_ERROR_S,
        max_age_s: int = TS1_DEFAULT_MAX_AGE_S,
        enforce_cooldown: bool = False,
        now: datetime | None = None,
    ) -> TimeSyncIssueResult:
        current = _utc_now(now)
        now_unix_s = int(current.timestamp())
        with self._lock:
            if not 0 <= error_s <= TS1_MAX_ERROR_S:
                return TimeSyncIssueResult(
                    status="rejected", node_id=node_id, code="invalid_error_s"
                )
            if not TS1_MIN_MAX_AGE_S <= max_age_s <= TS1_MAX_MAX_AGE_S:
                return TimeSyncIssueResult(
                    status="rejected", node_id=node_id, code="invalid_max_age_s"
                )
            node, route, lease, err = self._active_route_and_lease(node_id, now=current)
            if err is not None or node is None or route is None or lease is None:
                return TimeSyncIssueResult(status="rejected", node_id=node_id, code=err)

            if enforce_cooldown and self.ts1_cooldown_s > 0:
                last_at = self._last_ts1_at.get(node_id)
                if (
                    last_at is not None
                    and (current - last_at).total_seconds() < self.ts1_cooldown_s
                ):
                    self.counters.ts1_cooldown_suppressed += 1
                    return TimeSyncIssueResult(
                        status="cooldown_suppressed",
                        node_id=node_id,
                        code="ts1_cooldown_active",
                    )

            target_boot_id = boot_id if boot_id is not None else node.last_boot_id
            if target_boot_id is None or target_boot_id < 1:
                return TimeSyncIssueResult(
                    status="rejected", node_id=node_id, code="node_boot_id_unknown"
                )

            cur_sync = self._next_sync_seq.get(node_id, 0)
            if cur_sync >= MAX_UINT32:
                self.counters.sequence_exhausted += 1
                return TimeSyncIssueResult(
                    status="rejected", node_id=node_id, code="sequence_exhausted"
                )
            if self._store is not None:
                try:
                    sync_seq = self._store.reserve_sequence(
                        self.system_id, node_id, "sync_seq", min_current=cur_sync
                    )
                except N3lSequenceExhaustedError:
                    self.counters.sequence_exhausted += 1
                    return TimeSyncIssueResult(
                        status="rejected", node_id=node_id, code="sequence_exhausted"
                    )
                except N3lStorageError:
                    self.counters.storage_errors += 1
                    return TimeSyncIssueResult(
                        status="rejected", node_id=node_id, code="storage_error"
                    )
            else:
                sync_seq = cur_sync + 1
            self._next_sync_seq[node_id] = sync_seq

            header = FrameHeader(
                frame_type=FrameType.TIME_SYNC,
                flags=0,
                src_short=lease.short_addr,
                dst_short=node.lora_short_addr,
                key_epoch=node.lora_key_epoch,
                boot_id=target_boot_id,
                seq=sync_seq,
            )
            body = TimeSyncBody(
                path_version=route.path_version,
                unix_s=now_unix_s,
                error_s=error_s,
                max_age_s=max_age_s,
            )
            frame_bytes = encode_frame(
                header=header,
                body=body,
                system_id=self.system_id,
                root_key=node.node_root_key,
            )

            tx_id = f"ts1-{node.lora_short_addr:04x}-{sync_seq}"
            tx_payload: dict[str, Any] = {
                "schema": "gh.lora.tx/1",
                "tx_id": tx_id,
                "target_node_id": node.node_id,
                "target_short_addr": node.lora_short_addr,
                "channel": lease.channel,
                "path_version": route.path_version,
                "expires_at_s": now_unix_s + TS1_TX_TTL_S,
                "kind": "time_sync",
                "frame_b64": base64.b64encode(frame_bytes).decode("ascii"),
            }
            self._last_ts1_at[node_id] = current
            self.counters.ts1_issued += 1

            directive = DownlinkTxDirective(
                gateway_id=route.active_gateway_id,
                topic=gateway_tx_topic(self.system_id, route.active_gateway_id),
                payload=tx_payload,
                frame_bytes=frame_bytes,
            )
            return TimeSyncIssueResult(
                status="issued",
                node_id=node_id,
                sync_seq=sync_seq,
                tx=directive,
            )

    def diagnostics_snapshot(self, *, now: datetime | None = None) -> dict[str, Any]:
        """Return a read-only, secret-free diagnostic snapshot for M6-08 verification."""
        current = _utc_now(now)
        with self._lock:
            gateways: dict[str, dict[str, Any]] = {}
            for gw_id in sorted(self._leases):
                lease = self._leases[gw_id]
                snap = self._gw_status.get(gw_id)
                gateways[gw_id] = {
                    "short_addr": lease.short_addr,
                    "channel": lease.channel,
                    "revoked": lease.revoked,
                    "lease_expired": current >= lease.expires_at,
                    "online": self.is_gateway_online(gw_id, now=current),
                    "radio_healthy": snap.radio_healthy if snap is not None else None,
                    "accepting_nodes": snap.accepting_nodes if snap is not None else None,
                    "active_children_count": len(snap.active_children) if snap is not None else 0,
                    "tx_queue_depth": snap.tx_queue_depth if snap is not None else 0,
                    "dropped_frames": snap.dropped_frames if snap is not None else 0,
                    "fw_version": snap.fw_version if snap is not None else None,
                }

            nodes: dict[str, dict[str, Any]] = {}
            for node_id in sorted(self._nodes):
                rec = self._nodes[node_id]
                route = self._routes.get(node_id)
                inflight = self._in_flight_cmd.get(node_id)
                last_cmd_id = self._next_cmd_id.get(node_id, 0)
                last_cmd = (
                    self._cmd_history.get((node_id, last_cmd_id))
                    if last_cmd_id > 0
                    else None
                )
                nodes[node_id] = {
                    "lora_short_addr": rec.lora_short_addr,
                    "lora_role": rec.lora_role,
                    "lora_key_epoch": rec.lora_key_epoch,
                    "last_boot_id": rec.last_boot_id,
                    "active_gateway_id": route.active_gateway_id if route is not None else None,
                    "path_version": route.path_version if route is not None else 0,
                    "cmd_high_water": last_cmd_id,
                    "sync_seq_high_water": self._next_sync_seq.get(node_id, 0),
                    "in_flight_cmd_id": inflight.cmd_id if inflight is not None else None,
                    "last_cmd_status": last_cmd.status if last_cmd is not None else "idle",
                }

            return {
                "schema": "gh.n3l.diagnostics/1",
                "system_id": self.system_id,
                "profile": "Q-V1.2",
                "wire_version": 1,
                "storage_backend": "sqlite" if self._store is not None else "memory",
                "counters": {
                    "gateway_lease_rejected": self.counters.gateway_lease_rejected,
                    "gateway_heartbeats_accepted": self.counters.gateway_heartbeats_accepted,
                    "handovers_accepted": self.counters.handovers_accepted,
                    "handovers_duplicate": self.counters.handovers_duplicate,
                    "handovers_rejected": self.counters.handovers_rejected,
                    "commands_dispatched": self.counters.commands_dispatched,
                    "commands_rejected": self.counters.commands_rejected,
                    "cmd_ack_accepted": self.counters.cmd_ack_accepted,
                    "cmd_ack_stale_path": self.counters.cmd_ack_stale_path,
                    "cmd_ack_duplicate": self.counters.cmd_ack_duplicate,
                    "cmd_ack_unknown": self.counters.cmd_ack_unknown,
                    "ts1_issued": self.counters.ts1_issued,
                    "ts1_cooldown_suppressed": self.counters.ts1_cooldown_suppressed,
                    "storage_errors": self.counters.storage_errors,
                    "sequence_exhausted": self.counters.sequence_exhausted,
                },
                "gateways": gateways,
                "nodes": nodes,
            }
