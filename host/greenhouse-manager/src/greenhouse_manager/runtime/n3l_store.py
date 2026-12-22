from __future__ import annotations

import os
import sqlite3
import threading
from collections.abc import Iterator
from contextlib import contextmanager, suppress
from datetime import UTC, datetime
from pathlib import Path
from typing import TYPE_CHECKING, Literal

if TYPE_CHECKING:
    from .n3l_router import GatewayLease, InFlightCommand, LoraNodeRecord, NodeRoute

MAX_UINT32 = 0xFFFFFFFF
SequencePurpose = Literal["cmd_id", "sync_seq"]


class N3lStorageError(RuntimeError):
    """Fail-closed persistence error for N3-L Manager state."""


class N3lSequenceExhaustedError(N3lStorageError):
    """Raised when a monotonic uint32 sequence counter reaches 0xFFFFFFFF."""


def _iso(dt: datetime) -> str:
    return dt.astimezone(UTC).isoformat()


def _parse_iso(raw: str) -> datetime:
    parsed = datetime.fromisoformat(raw)
    if parsed.tzinfo is None:
        return parsed.replace(tzinfo=UTC)
    return parsed.astimezone(UTC)


class N3lSqliteStore:
    """Transactional SQLite persistence for N3-L leases, nodes, routes, sequences, and commands.

    Kept strictly separate from upstream telemetry replay tables (KF-181 / KF-183).
    """

    def __init__(self, db_path: str | Path) -> None:
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        self._conn = sqlite3.connect(
            str(self.db_path),
            isolation_level=None,
            check_same_thread=False,
        )
        self._conn.row_factory = sqlite3.Row
        with suppress(OSError):
            os.chmod(self.db_path, 0o600)
        self._init_schema()

    def close(self) -> None:
        with self._lock:
            self._conn.close()

    def _init_schema(self) -> None:
        try:
            with self._lock:
                self._conn.execute("PRAGMA journal_mode=WAL")
                self._conn.execute("PRAGMA synchronous=FULL")
                self._conn.execute("PRAGMA foreign_keys=ON")
                self._conn.executescript(
                    """
                    CREATE TABLE IF NOT EXISTS n3l_gateway_leases (
                        system_id TEXT NOT NULL,
                        gateway_id TEXT NOT NULL,
                        short_addr INTEGER NOT NULL,
                        expires_at_iso TEXT NOT NULL,
                        revoked INTEGER NOT NULL,
                        channel INTEGER NOT NULL,
                        PRIMARY KEY (system_id, gateway_id)
                    );
                    CREATE TABLE IF NOT EXISTS n3l_nodes (
                        system_id TEXT NOT NULL,
                        node_id TEXT NOT NULL,
                        lora_short_addr INTEGER NOT NULL,
                        lora_role TEXT NOT NULL,
                        lora_key_epoch INTEGER NOT NULL,
                        node_root_key_hex TEXT NOT NULL,
                        channel INTEGER NOT NULL,
                        last_boot_id INTEGER,
                        PRIMARY KEY (system_id, node_id)
                    );
                    CREATE TABLE IF NOT EXISTS n3l_routes (
                        system_id TEXT NOT NULL,
                        node_id TEXT NOT NULL,
                        active_gateway_id TEXT NOT NULL,
                        path_version INTEGER NOT NULL,
                        updated_at_iso TEXT NOT NULL,
                        last_handover_reason INTEGER,
                        PRIMARY KEY (system_id, node_id)
                    );
                    CREATE TABLE IF NOT EXISTS n3l_sequences (
                        system_id TEXT NOT NULL,
                        node_id TEXT NOT NULL,
                        purpose TEXT NOT NULL,
                        high_water INTEGER NOT NULL,
                        PRIMARY KEY (system_id, node_id, purpose)
                    );
                    CREATE TABLE IF NOT EXISTS n3l_commands (
                        system_id TEXT NOT NULL,
                        node_id TEXT NOT NULL,
                        cmd_id INTEGER NOT NULL,
                        gateway_id TEXT NOT NULL,
                        path_version INTEGER NOT NULL,
                        boot_id INTEGER NOT NULL,
                        action_code INTEGER NOT NULL,
                        args_hex TEXT NOT NULL,
                        issued_unix_s INTEGER NOT NULL,
                        expires_unix_s INTEGER NOT NULL,
                        tx_id TEXT NOT NULL,
                        status TEXT NOT NULL,
                        ack_status INTEGER,
                        executed_unix_s INTEGER,
                        cmd_high_water INTEGER,
                        effect_count INTEGER,
                        PRIMARY KEY (system_id, node_id, cmd_id)
                    );
                    """
                )
        except sqlite3.Error as exc:
            raise N3lStorageError(f"failed to initialize N3-L SQLite schema: {exc}") from exc

    @contextmanager
    def transaction(self) -> Iterator[sqlite3.Connection]:
        with self._lock:
            try:
                self._conn.execute("BEGIN IMMEDIATE")
            except sqlite3.Error as exc:
                raise N3lStorageError(f"failed to start transaction: {exc}") from exc
            try:
                yield self._conn
                self._conn.execute("COMMIT")
            except Exception as exc:
                with suppress(sqlite3.Error):
                    self._conn.execute("ROLLBACK")
                if isinstance(exc, N3lStorageError):
                    raise
                if isinstance(exc, sqlite3.Error):
                    raise N3lStorageError(f"SQLite transaction failed: {exc}") from exc
                raise

    # ------------------------------------------------------------------
    # Leases, nodes, and routes
    # ------------------------------------------------------------------

    def save_gateway_lease(self, lease: GatewayLease) -> None:
        with self.transaction() as conn:
            conn.execute(
                """
                INSERT INTO n3l_gateway_leases
                    (system_id, gateway_id, short_addr, expires_at_iso, revoked, channel)
                VALUES (?, ?, ?, ?, ?, ?)
                ON CONFLICT(system_id, gateway_id) DO UPDATE SET
                    short_addr = excluded.short_addr,
                    expires_at_iso = excluded.expires_at_iso,
                    revoked = excluded.revoked,
                    channel = excluded.channel
                """,
                (
                    lease.system_id,
                    lease.gateway_id,
                    lease.short_addr,
                    _iso(lease.expires_at),
                    1 if lease.revoked else 0,
                    lease.channel,
                ),
            )

    def load_gateway_leases(self, system_id: str) -> list[dict[str, object]]:
        with self._lock:
            try:
                rows = self._conn.execute(
                    """
                    SELECT system_id, gateway_id, short_addr, expires_at_iso, revoked, channel
                    FROM n3l_gateway_leases
                    WHERE system_id = ?
                    ORDER BY gateway_id ASC
                    """,
                    (system_id,),
                ).fetchall()
            except sqlite3.Error as exc:
                raise N3lStorageError(f"failed to load leases: {exc}") from exc
        return [
            {
                "system_id": str(r["system_id"]),
                "gateway_id": str(r["gateway_id"]),
                "short_addr": int(r["short_addr"]),
                "expires_at": _parse_iso(str(r["expires_at_iso"])),
                "revoked": bool(r["revoked"]),
                "channel": int(r["channel"]),
            }
            for r in rows
        ]

    def save_node(self, system_id: str, record: LoraNodeRecord) -> None:
        with self.transaction() as conn:
            conn.execute(
                """
                INSERT INTO n3l_nodes
                    (system_id, node_id, lora_short_addr, lora_role, lora_key_epoch,
                     node_root_key_hex, channel, last_boot_id)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(system_id, node_id) DO UPDATE SET
                    lora_short_addr = excluded.lora_short_addr,
                    lora_role = excluded.lora_role,
                    lora_key_epoch = excluded.lora_key_epoch,
                    node_root_key_hex = excluded.node_root_key_hex,
                    channel = excluded.channel,
                    last_boot_id = excluded.last_boot_id
                """,
                (
                    system_id,
                    record.node_id,
                    record.lora_short_addr,
                    record.lora_role,
                    record.lora_key_epoch,
                    record.node_root_key.hex(),
                    record.channel,
                    record.last_boot_id,
                ),
            )

    def load_nodes(self, system_id: str) -> list[dict[str, object]]:
        with self._lock:
            try:
                rows = self._conn.execute(
                    """
                    SELECT node_id, lora_short_addr, lora_role, lora_key_epoch,
                           node_root_key_hex, channel, last_boot_id
                    FROM n3l_nodes
                    WHERE system_id = ?
                    ORDER BY node_id ASC
                    """,
                    (system_id,),
                ).fetchall()
            except sqlite3.Error as exc:
                raise N3lStorageError(f"failed to load nodes: {exc}") from exc
        return [
            {
                "node_id": str(r["node_id"]),
                "lora_short_addr": int(r["lora_short_addr"]),
                "lora_role": str(r["lora_role"]),
                "lora_key_epoch": int(r["lora_key_epoch"]),
                "node_root_key": bytes.fromhex(str(r["node_root_key_hex"])),
                "channel": int(r["channel"]),
                "last_boot_id": int(r["last_boot_id"]) if r["last_boot_id"] is not None else None,
            }
            for r in rows
        ]

    @staticmethod
    def _upsert_route(conn: sqlite3.Connection, system_id: str, route: NodeRoute) -> None:
        conn.execute(
            """
            INSERT INTO n3l_routes
                (system_id, node_id, active_gateway_id, path_version, updated_at_iso,
                 last_handover_reason)
            VALUES (?, ?, ?, ?, ?, ?)
            ON CONFLICT(system_id, node_id) DO UPDATE SET
                active_gateway_id = excluded.active_gateway_id,
                path_version = excluded.path_version,
                updated_at_iso = excluded.updated_at_iso,
                last_handover_reason = excluded.last_handover_reason
            WHERE excluded.path_version >= n3l_routes.path_version
            """,
            (
                system_id,
                route.node_id,
                route.active_gateway_id,
                route.path_version,
                _iso(route.updated_at),
                (
                    int(route.last_handover_reason)
                    if route.last_handover_reason is not None
                    else None
                ),
            ),
        )

    def save_route(self, system_id: str, route: NodeRoute) -> None:
        with self.transaction() as conn:
            self._upsert_route(conn, system_id, route)

    def commit_handover(
        self,
        system_id: str,
        route: NodeRoute,
        superseded_command: InFlightCommand | None = None,
    ) -> None:
        with self.transaction() as conn:
            self._upsert_route(conn, system_id, route)
            if superseded_command is not None:
                self._upsert_command(conn, system_id, superseded_command)

    def load_routes(self, system_id: str) -> list[dict[str, object]]:
        with self._lock:
            try:
                rows = self._conn.execute(
                    """
                    SELECT node_id, active_gateway_id, path_version, updated_at_iso,
                           last_handover_reason
                    FROM n3l_routes
                    WHERE system_id = ?
                    ORDER BY node_id ASC
                    """,
                    (system_id,),
                ).fetchall()
            except sqlite3.Error as exc:
                raise N3lStorageError(f"failed to load routes: {exc}") from exc
        return [
            {
                "node_id": str(r["node_id"]),
                "active_gateway_id": str(r["active_gateway_id"]),
                "path_version": int(r["path_version"]),
                "updated_at": _parse_iso(str(r["updated_at_iso"])),
                "last_handover_reason": (
                    int(r["last_handover_reason"])
                    if r["last_handover_reason"] is not None
                    else None
                ),
            }
            for r in rows
        ]

    # ------------------------------------------------------------------
    # Atomic short-addr allocation, stage rollback & retirement (M7-A-02)
    # ------------------------------------------------------------------

    @staticmethod
    def _allocate_short_addr_conn(conn: sqlite3.Connection, system_id: str) -> int:
        used: set[int] = set()
        for row in conn.execute(
            "SELECT lora_short_addr FROM n3l_nodes WHERE system_id = ?",
            (system_id,),
        ).fetchall():
            used.add(int(row["lora_short_addr"]))
        for row in conn.execute(
            "SELECT short_addr FROM n3l_gateway_leases WHERE system_id = ? AND revoked = 0",
            (system_id,),
        ).fetchall():
            used.add(int(row["short_addr"]))
        for candidate in range(1, 0xFFFF):
            if candidate not in used:
                return candidate
        raise N3lStorageError("lora_short_addr_exhausted")

    def allocate_and_save_node(
        self,
        system_id: str,
        *,
        node_id: str,
        lora_role: str,
        lora_key_epoch: int,
        node_root_key: bytes,
        channel: int,
    ) -> int:
        with self.transaction() as conn:
            existing = conn.execute(
                "SELECT lora_short_addr FROM n3l_nodes WHERE system_id = ? AND node_id = ?",
                (system_id, node_id),
            ).fetchone()
            if existing is not None:
                raise N3lStorageError(f"n3l node already exists: {node_id}")
            short_addr = self._allocate_short_addr_conn(conn, system_id)
            conn.execute(
                """
                INSERT INTO n3l_nodes
                    (system_id, node_id, lora_short_addr, lora_role, lora_key_epoch,
                     node_root_key_hex, channel, last_boot_id)
                VALUES (?, ?, ?, ?, ?, ?, ?, NULL)
                """,
                (
                    system_id,
                    node_id,
                    short_addr,
                    lora_role,
                    lora_key_epoch,
                    node_root_key.hex(),
                    channel,
                ),
            )
            return short_addr

    def allocate_and_save_gateway_lease(
        self,
        system_id: str,
        *,
        gateway_id: str,
        expires_at: datetime,
        channel: int,
    ) -> int:
        with self.transaction() as conn:
            existing = conn.execute(
                """
                SELECT revoked FROM n3l_gateway_leases
                WHERE system_id = ? AND gateway_id = ?
                """,
                (system_id, gateway_id),
            ).fetchone()
            if existing is not None:
                raise N3lStorageError(f"n3l gateway lease already exists: {gateway_id}")
            short_addr = self._allocate_short_addr_conn(conn, system_id)
            conn.execute(
                """
                INSERT INTO n3l_gateway_leases
                    (system_id, gateway_id, short_addr, expires_at_iso, revoked, channel)
                VALUES (?, ?, ?, ?, 0, ?)
                """,
                (
                    system_id,
                    gateway_id,
                    short_addr,
                    _iso(expires_at),
                    channel,
                ),
            )
            return short_addr

    def delete_node_stage(self, system_id: str, node_id: str) -> bool:
        with self.transaction() as conn:
            cur = conn.execute(
                "DELETE FROM n3l_nodes WHERE system_id = ? AND node_id = ?",
                (system_id, node_id),
            )
            return cur.rowcount > 0

    def delete_gateway_lease_stage(self, system_id: str, gateway_id: str) -> bool:
        with self.transaction() as conn:
            cur = conn.execute(
                "DELETE FROM n3l_gateway_leases WHERE system_id = ? AND gateway_id = ?",
                (system_id, gateway_id),
            )
            return cur.rowcount > 0

    def retire_node(self, system_id: str, node_id: str) -> dict[str, object]:
        """Atomically clear active node record, short-addr mapping, route, and pending cmds.

        Preserves n3l_sequences high-water marks and command history per ADR-0003 / KF-183.
        """
        with self.transaction() as conn:
            row = conn.execute(
                "SELECT lora_short_addr FROM n3l_nodes WHERE system_id = ? AND node_id = ?",
                (system_id, node_id),
            ).fetchone()
            released_short_addr = int(row["lora_short_addr"]) if row is not None else None
            node_del = conn.execute(
                "DELETE FROM n3l_nodes WHERE system_id = ? AND node_id = ?",
                (system_id, node_id),
            )
            route_del = conn.execute(
                "DELETE FROM n3l_routes WHERE system_id = ? AND node_id = ?",
                (system_id, node_id),
            )
            cmd_upd = conn.execute(
                """
                UPDATE n3l_commands
                SET status = 'superseded'
                WHERE system_id = ? AND node_id = ? AND status = 'pending'
                """,
                (system_id, node_id),
            )
            return {
                "node_removed": node_del.rowcount > 0,
                "released_short_addr": released_short_addr,
                "route_removed": route_del.rowcount > 0,
                "commands_superseded": cmd_upd.rowcount,
            }

    def retire_gateway(self, system_id: str, gateway_id: str) -> dict[str, object]:
        """Atomically revoke gateway lease, clear child routes, and supersede pending cmds."""
        with self.transaction() as conn:
            row = conn.execute(
                """
                SELECT short_addr, revoked FROM n3l_gateway_leases
                WHERE system_id = ? AND gateway_id = ?
                """,
                (system_id, gateway_id),
            ).fetchone()
            released_short_addr = (
                int(row["short_addr"]) if row is not None and not bool(row["revoked"]) else None
            )
            lease_upd = conn.execute(
                """
                UPDATE n3l_gateway_leases
                SET revoked = 1
                WHERE system_id = ? AND gateway_id = ? AND revoked = 0
                """,
                (system_id, gateway_id),
            )
            route_del = conn.execute(
                "DELETE FROM n3l_routes WHERE system_id = ? AND active_gateway_id = ?",
                (system_id, gateway_id),
            )
            cmd_upd = conn.execute(
                """
                UPDATE n3l_commands
                SET status = 'superseded'
                WHERE system_id = ? AND gateway_id = ? AND status = 'pending'
                """,
                (system_id, gateway_id),
            )
            return {
                "lease_revoked": lease_upd.rowcount > 0,
                "released_short_addr": released_short_addr,
                "routes_cleared": route_del.rowcount,
                "commands_superseded": cmd_upd.rowcount,
            }

    # ------------------------------------------------------------------
    # Monotonic sequence reservation & command journal (KF-183)
    # ------------------------------------------------------------------

    def load_sequences(self, system_id: str) -> dict[tuple[str, str], int]:
        with self._lock:
            try:
                rows = self._conn.execute(
                    """
                    SELECT node_id, purpose, high_water
                    FROM n3l_sequences
                    WHERE system_id = ?
                    """,
                    (system_id,),
                ).fetchall()
            except sqlite3.Error as exc:
                raise N3lStorageError(f"failed to load sequences: {exc}") from exc
        return {(str(r["node_id"]), str(r["purpose"])): int(r["high_water"]) for r in rows}

    def set_sequence_floor(
        self, system_id: str, node_id: str, purpose: SequencePurpose, floor_value: int
    ) -> None:
        if not 0 <= floor_value <= MAX_UINT32:
            raise N3lStorageError("sequence floor out of uint32 range")
        with self.transaction() as conn:
            conn.execute(
                """
                INSERT INTO n3l_sequences (system_id, node_id, purpose, high_water)
                VALUES (?, ?, ?, ?)
                ON CONFLICT(system_id, node_id, purpose) DO UPDATE SET
                    high_water = MAX(n3l_sequences.high_water, excluded.high_water)
                """,
                (system_id, node_id, purpose, floor_value),
            )

    def reserve_sequence(
        self,
        system_id: str,
        node_id: str,
        purpose: SequencePurpose,
        *,
        min_current: int = 0,
    ) -> int:
        with self.transaction() as conn:
            row = conn.execute(
                """
                SELECT high_water FROM n3l_sequences
                WHERE system_id = ? AND node_id = ? AND purpose = ?
                """,
                (system_id, node_id, purpose),
            ).fetchone()
            current = max(int(row["high_water"]) if row is not None else 0, min_current)
            if current >= MAX_UINT32:
                raise N3lSequenceExhaustedError(f"{purpose} sequence exhausted for {node_id}")
            nxt = current + 1
            conn.execute(
                """
                INSERT INTO n3l_sequences (system_id, node_id, purpose, high_water)
                VALUES (?, ?, ?, ?)
                ON CONFLICT(system_id, node_id, purpose) DO UPDATE SET
                    high_water = excluded.high_water
                """,
                (system_id, node_id, purpose, nxt),
            )
            return nxt

    def reserve_and_record_command(
        self,
        system_id: str,
        *,
        node_id: str,
        gateway_id: str,
        path_version: int,
        boot_id: int,
        action_code: int,
        args: bytes,
        issued_unix_s: int,
        expires_unix_s: int,
        tx_id_prefix: str,
        min_current: int = 0,
        expired_previous: InFlightCommand | None = None,
    ) -> tuple[int, str]:
        """Atomically settle any expired pending cmd, reserve cmd_id, and persist pending cmd."""
        with self.transaction() as conn:
            if expired_previous is not None:
                self._upsert_command(conn, system_id, expired_previous)
            row = conn.execute(
                """
                SELECT high_water FROM n3l_sequences
                WHERE system_id = ? AND node_id = ? AND purpose = 'cmd_id'
                """,
                (system_id, node_id),
            ).fetchone()
            current = max(int(row["high_water"]) if row is not None else 0, min_current)
            if current >= MAX_UINT32:
                raise N3lSequenceExhaustedError(f"cmd_id sequence exhausted for {node_id}")
            cmd_id = current + 1
            tx_id = f"{tx_id_prefix}-{cmd_id}"
            conn.execute(
                """
                INSERT INTO n3l_sequences (system_id, node_id, purpose, high_water)
                VALUES (?, ?, 'cmd_id', ?)
                ON CONFLICT(system_id, node_id, purpose) DO UPDATE SET
                    high_water = excluded.high_water
                """,
                (system_id, node_id, cmd_id),
            )
            conn.execute(
                """
                INSERT INTO n3l_commands (
                    system_id, node_id, cmd_id, gateway_id, path_version, boot_id,
                    action_code, args_hex, issued_unix_s, expires_unix_s, tx_id,
                    status, ack_status, executed_unix_s, cmd_high_water, effect_count
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'pending', NULL, NULL, NULL, NULL)
                """,
                (
                    system_id,
                    node_id,
                    cmd_id,
                    gateway_id,
                    path_version,
                    boot_id,
                    action_code,
                    args.hex(),
                    issued_unix_s,
                    expires_unix_s,
                    tx_id,
                ),
            )
            return cmd_id, tx_id

    @staticmethod
    def _upsert_command(
        conn: sqlite3.Connection, system_id: str, cmd: InFlightCommand
    ) -> None:
        conn.execute(
            """
            INSERT INTO n3l_commands (
                system_id, node_id, cmd_id, gateway_id, path_version, boot_id,
                action_code, args_hex, issued_unix_s, expires_unix_s, tx_id,
                status, ack_status, executed_unix_s, cmd_high_water, effect_count
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(system_id, node_id, cmd_id) DO UPDATE SET
                status = excluded.status,
                ack_status = excluded.ack_status,
                executed_unix_s = excluded.executed_unix_s,
                cmd_high_water = excluded.cmd_high_water,
                effect_count = excluded.effect_count
            """,
            (
                system_id,
                cmd.node_id,
                cmd.cmd_id,
                cmd.gateway_id,
                cmd.path_version,
                cmd.boot_id,
                cmd.action_code,
                cmd.args.hex(),
                cmd.issued_unix_s,
                cmd.expires_unix_s,
                cmd.tx_id,
                cmd.status,
                int(cmd.ack_status) if cmd.ack_status is not None else None,
                cmd.executed_unix_s,
                cmd.cmd_high_water,
                cmd.effect_count,
            ),
        )

    def save_command(self, system_id: str, cmd: InFlightCommand) -> None:
        with self.transaction() as conn:
            self._upsert_command(conn, system_id, cmd)

    def load_commands(self, system_id: str) -> list[dict[str, object]]:
        with self._lock:
            try:
                rows = self._conn.execute(
                    """
                    SELECT node_id, cmd_id, gateway_id, path_version, boot_id,
                           action_code, args_hex, issued_unix_s, expires_unix_s, tx_id,
                           status, ack_status, executed_unix_s, cmd_high_water, effect_count
                    FROM n3l_commands
                    WHERE system_id = ?
                    ORDER BY cmd_id ASC
                    """,
                    (system_id,),
                ).fetchall()
            except sqlite3.Error as exc:
                raise N3lStorageError(f"failed to load commands: {exc}") from exc
        return [
            {
                "node_id": str(r["node_id"]),
                "cmd_id": int(r["cmd_id"]),
                "gateway_id": str(r["gateway_id"]),
                "path_version": int(r["path_version"]),
                "boot_id": int(r["boot_id"]),
                "action_code": int(r["action_code"]),
                "args": bytes.fromhex(str(r["args_hex"])),
                "issued_unix_s": int(r["issued_unix_s"]),
                "expires_unix_s": int(r["expires_unix_s"]),
                "tx_id": str(r["tx_id"]),
                "status": str(r["status"]),
                "ack_status": int(r["ack_status"]) if r["ack_status"] is not None else None,
                "executed_unix_s": (
                    int(r["executed_unix_s"]) if r["executed_unix_s"] is not None else None
                ),
                "cmd_high_water": (
                    int(r["cmd_high_water"]) if r["cmd_high_water"] is not None else None
                ),
                "effect_count": (
                    int(r["effect_count"]) if r["effect_count"] is not None else None
                ),
            }
            for r in rows
        ]
