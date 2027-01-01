from __future__ import annotations

import logging
import re
import sqlite3
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Literal

from .replay_registry import ReplayRegistry, ReplayRegistryUnavailable, ReplayTuple, validate_replay_tuple

LOGGER = logging.getLogger(__name__)

_SCHEMA_VERSION = 1
_SESSION_HEX = re.compile(r"^[0-9a-f]{16}$")
_BOOT_ID = re.compile(r"^boot_([0-9a-f]{16})$")
_MAX_SEQ = 2**32 - 1
REPLAY_SEEN_WINDOW = 64
STARTUP_TRIM_BATCH_SIZE = 256
IngressSource = Literal["direct", "relay"]
CanonicalStatus = Literal["accepted", "duplicate", "rejected"]


@dataclass(frozen=True, slots=True)
class CanonicalCursorSnapshot:
    node_id: str
    boot_id: str
    boot_session: int
    seq: int
    last_source: IngressSource | None
    last_gateway_id: str | None
    updated_at: datetime


@dataclass(frozen=True, slots=True)
class CanonicalIngressDecision:
    status: CanonicalStatus
    node_id: str
    source: IngressSource
    code: str | None = None
    gateway_id: str | None = None
    boot_id: str | None = None
    seq: int | None = None


@dataclass(frozen=True, slots=True)
class _NodeStateAssessment:
    node_id: str
    consistent: bool
    empty: bool
    anomaly_code: str | None = None
    anomaly_detail: str | None = None
    proven_boot: int | None = None
    proven_max_seq: int | None = None
    seen_min_seq: int | None = None
    cursor_boot: int | None = None
    cursor_seq: int | None = None
    legacy_boot: int | None = None
    legacy_seq: int | None = None
    legacy_updated_at: datetime | None = None


def _timestamp(value: datetime) -> str:
    if value.tzinfo is None:
        raise ValueError("canonical clock must be timezone-aware")
    return value.astimezone(UTC).isoformat(timespec="milliseconds").replace("+00:00", "Z")


def _parse_timestamp(value: object) -> datetime:
    if not isinstance(value, str):
        raise ReplayRegistryUnavailable("canonical_cursor_corrupt")
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError as error:
        raise ReplayRegistryUnavailable("canonical_cursor_corrupt") from error
    if parsed.tzinfo is None:
        raise ReplayRegistryUnavailable("canonical_cursor_corrupt")
    return parsed.astimezone(UTC)


def _session_hex(value: int) -> str:
    return f"{value:016x}"


def _parse_session_hex(value: object) -> int:
    if not isinstance(value, str) or _SESSION_HEX.fullmatch(value) is None:
        raise ReplayRegistryUnavailable("canonical_cursor_corrupt")
    parsed = int(value, 16)
    if parsed == 0:
        raise ReplayRegistryUnavailable("canonical_cursor_corrupt")
    return parsed


def _try_parse_session_hex(value: object) -> int | None:
    if not isinstance(value, str) or _SESSION_HEX.fullmatch(value) is None:
        return None
    parsed = int(value, 16)
    if parsed == 0:
        return None
    return parsed


def _try_parse_boot_id(value: object) -> int | None:
    if not isinstance(value, str):
        return None
    match = _BOOT_ID.fullmatch(value)
    if match is None:
        return None
    parsed = int(match.group(1), 16)
    if parsed == 0:
        return None
    return parsed


def _try_parse_seq(value: object) -> int | None:
    if not isinstance(value, int) or isinstance(value, bool) or not 0 <= value <= _MAX_SEQ:
        return None
    return value


def _try_parse_timestamp(value: object) -> datetime | None:
    if not isinstance(value, str):
        return None
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    if parsed.tzinfo is None:
        return None
    return parsed.astimezone(UTC)


def _has_legacy_path_table(connection: sqlite3.Connection) -> bool:
    row = connection.execute(
        """
        SELECT 1 FROM sqlite_master
        WHERE type = 'table' AND name = 'n3w_path_leases'
        """
    ).fetchone()
    return row is not None


def _collect_all_node_ids(
    connection: sqlite3.Connection,
    *,
    has_legacy_table: bool,
) -> list[str]:
    queries = [
        "SELECT DISTINCT node_id FROM n3w_replay_state",
        "SELECT DISTINCT node_id FROM n3w_replay_seen",
        "SELECT DISTINCT node_id FROM n3w_canonical_cursors",
    ]
    if has_legacy_table:
        queries.append("SELECT DISTINCT node_id FROM n3w_path_leases")
    node_ids: set[str] = set()
    for query in queries:
        for row in connection.execute(query).fetchall():
            node_id = row[0]
            if isinstance(node_id, str):
                node_ids.add(node_id)
    return sorted(node_ids)


def _assess_node_state(
    connection: sqlite3.Connection,
    node_id: str,
    *,
    has_legacy_table: bool,
) -> _NodeStateAssessment:
    """Verify cross-source consistency for one node across state, seen, cursor, and legacy lease."""
    state_row = connection.execute(
        "SELECT highest_session_hex FROM n3w_replay_state WHERE node_id = ?",
        (node_id,),
    ).fetchone()
    state_boot: int | None = None
    if state_row is not None:
        state_boot = _try_parse_session_hex(state_row["highest_session_hex"])
        if state_boot is None:
            return _NodeStateAssessment(
                node_id=node_id,
                consistent=False,
                empty=False,
                anomaly_code="replay_state_corrupt",
                anomaly_detail=(
                    f"invalid highest_session_hex={state_row['highest_session_hex']!r}"
                ),
            )

    seen_rows = connection.execute(
        """
        SELECT
            boot_id,
            COUNT(*) AS row_count,
            MIN(seq) AS min_seq,
            MAX(seq) AS max_seq,
            SUM(
                CASE
                    WHEN typeof(seq) != 'integer' OR seq < 0 OR seq > ? THEN 1
                    ELSE 0
                END
            ) AS invalid_seq_count
        FROM n3w_replay_seen
        WHERE node_id = ?
        GROUP BY boot_id
        """,
        (_MAX_SEQ, node_id),
    ).fetchall()
    seen_by_boot: dict[int, tuple[int, int, int]] = {}
    for row in seen_rows:
        boot_session = _try_parse_boot_id(row["boot_id"])
        min_seq = _try_parse_seq(row["min_seq"])
        max_seq = _try_parse_seq(row["max_seq"])
        if (
            boot_session is None
            or row["invalid_seq_count"]
            or min_seq is None
            or max_seq is None
        ):
            return _NodeStateAssessment(
                node_id=node_id,
                consistent=False,
                empty=False,
                anomaly_code="replay_seen_corrupt",
                anomaly_detail=(
                    f"corrupt replay_seen group boot_id={row['boot_id']!r} "
                    f"invalid_seq_count={row['invalid_seq_count']!r}"
                ),
            )
        seen_by_boot[boot_session] = (int(row["row_count"]), min_seq, max_seq)

    cursor_row = connection.execute(
        """
        SELECT boot_session_hex, seq, last_source, last_gateway_id, updated_at
        FROM n3w_canonical_cursors
        WHERE node_id = ?
        """,
        (node_id,),
    ).fetchone()
    cursor_boot: int | None = None
    cursor_seq: int | None = None
    if cursor_row is not None:
        cursor_boot = _try_parse_session_hex(cursor_row["boot_session_hex"])
        cursor_seq = _try_parse_seq(cursor_row["seq"])
        cursor_source = cursor_row["last_source"]
        cursor_ts = _try_parse_timestamp(cursor_row["updated_at"])
        if (
            cursor_boot is None
            or cursor_seq is None
            or cursor_source not in {None, "direct", "relay"}
            or cursor_ts is None
        ):
            return _NodeStateAssessment(
                node_id=node_id,
                consistent=False,
                empty=False,
                anomaly_code="canonical_cursor_corrupt",
                anomaly_detail=(
                    f"corrupt cursor boot={cursor_row['boot_session_hex']!r} "
                    f"seq={cursor_row['seq']!r} source={cursor_source!r}"
                ),
            )

    legacy_boot: int | None = None
    legacy_seq: int | None = None
    legacy_updated_at: datetime | None = None
    if has_legacy_table:
        legacy_row = connection.execute(
            """
            SELECT canonical_boot_session_hex, canonical_seq, updated_at
            FROM n3w_path_leases
            WHERE node_id = ?
            """,
            (node_id,),
        ).fetchone()
        if legacy_row is not None:
            legacy_boot = _try_parse_session_hex(legacy_row["canonical_boot_session_hex"])
            legacy_seq = _try_parse_seq(legacy_row["canonical_seq"])
            legacy_updated_at = _try_parse_timestamp(legacy_row["updated_at"])
            if legacy_boot is None or legacy_seq is None or legacy_updated_at is None:
                return _NodeStateAssessment(
                    node_id=node_id,
                    consistent=False,
                    empty=False,
                    anomaly_code="legacy_path_lease_corrupt",
                    anomaly_detail=(
                        f"corrupt legacy path lease "
                        f"boot={legacy_row['canonical_boot_session_hex']!r} "
                        f"seq={legacy_row['canonical_seq']!r}"
                    ),
                )

    if state_boot is None and not seen_by_boot and cursor_boot is None and legacy_boot is None:
        return _NodeStateAssessment(node_id=node_id, consistent=True, empty=True)

    if seen_by_boot and state_boot is None:
        return _NodeStateAssessment(
            node_id=node_id,
            consistent=False,
            empty=False,
            anomaly_code="replay_seen_without_state",
            anomaly_detail=f"seen_boots={sorted(seen_by_boot.keys())} without replay_state",
        )

    if state_boot is not None and not seen_by_boot:
        return _NodeStateAssessment(
            node_id=node_id,
            consistent=False,
            empty=False,
            anomaly_code="replay_seen_missing_for_state",
            anomaly_detail=(
                f"state_boot={_session_hex(state_boot)} has no replay_seen detail rows "
                f"(cursor={(cursor_boot, cursor_seq)})"
            ),
        )

    if state_boot is None and cursor_boot is not None:
        return _NodeStateAssessment(
            node_id=node_id,
            consistent=False,
            empty=False,
            anomaly_code="canonical_cursor_without_replay_state",
            anomaly_detail=(
                f"cursor=({_session_hex(cursor_boot)}, {cursor_seq}) without replay_state"
            ),
        )

    if state_boot is None and legacy_boot is not None:
        return _NodeStateAssessment(
            node_id=node_id,
            consistent=False,
            empty=False,
            anomaly_code="legacy_path_without_replay_state",
            anomaly_detail=(
                f"legacy_path=({_session_hex(legacy_boot)}, {legacy_seq}) without replay_state"
            ),
        )

    assert state_boot is not None
    if set(seen_by_boot.keys()) != {state_boot}:
        return _NodeStateAssessment(
            node_id=node_id,
            consistent=False,
            empty=False,
            anomaly_code="replay_seen_boot_mismatch",
            anomaly_detail=(
                f"state_boot={_session_hex(state_boot)} disagrees with "
                f"seen_boots={[_session_hex(b) for b in sorted(seen_by_boot)]}"
            ),
        )

    _row_count, seen_min_seq, seen_max_seq = seen_by_boot[state_boot]
    proven_hw = (state_boot, seen_max_seq)

    if cursor_boot is not None:
        assert cursor_seq is not None
        if cursor_boot > state_boot:
            return _NodeStateAssessment(
                node_id=node_id,
                consistent=False,
                empty=False,
                anomaly_code="canonical_cursor_boot_ahead_of_replay",
                anomaly_detail=(
                    f"cursor=({_session_hex(cursor_boot)}, {cursor_seq}) ahead of "
                    f"replay=({_session_hex(state_boot)}, {seen_max_seq})"
                ),
                proven_boot=state_boot,
                proven_max_seq=seen_max_seq,
                seen_min_seq=seen_min_seq,
                cursor_boot=cursor_boot,
                cursor_seq=cursor_seq,
            )
        if cursor_boot == state_boot and cursor_seq > seen_max_seq:
            return _NodeStateAssessment(
                node_id=node_id,
                consistent=False,
                empty=False,
                anomaly_code="canonical_cursor_seq_ahead_of_replay",
                anomaly_detail=(
                    f"cursor=({_session_hex(cursor_boot)}, {cursor_seq}) ahead of "
                    f"replay_seen max_seq={seen_max_seq} (min_seq={seen_min_seq})"
                ),
                proven_boot=state_boot,
                proven_max_seq=seen_max_seq,
                seen_min_seq=seen_min_seq,
                cursor_boot=cursor_boot,
                cursor_seq=cursor_seq,
            )

    if legacy_boot is not None:
        assert legacy_seq is not None
        if (legacy_boot, legacy_seq) > proven_hw:
            return _NodeStateAssessment(
                node_id=node_id,
                consistent=False,
                empty=False,
                anomaly_code="legacy_path_ahead_of_replay",
                anomaly_detail=(
                    f"legacy_path=({_session_hex(legacy_boot)}, {legacy_seq}) ahead of "
                    f"replay=({_session_hex(state_boot)}, {seen_max_seq})"
                ),
                proven_boot=state_boot,
                proven_max_seq=seen_max_seq,
                seen_min_seq=seen_min_seq,
                cursor_boot=cursor_boot,
                cursor_seq=cursor_seq,
                legacy_boot=legacy_boot,
                legacy_seq=legacy_seq,
                legacy_updated_at=legacy_updated_at,
            )

    return _NodeStateAssessment(
        node_id=node_id,
        consistent=True,
        empty=False,
        proven_boot=state_boot,
        proven_max_seq=seen_max_seq,
        seen_min_seq=seen_min_seq,
        cursor_boot=cursor_boot,
        cursor_seq=cursor_seq,
        legacy_boot=legacy_boot,
        legacy_seq=legacy_seq,
        legacy_updated_at=legacy_updated_at,
    )


def _trim_replay_seen(
    connection: sqlite3.Connection,
    *,
    node_id: str,
    boot_id: str,
    max_seq: int,
    window: int,
) -> int:
    """Keep only recent sequence positions per (node_id, boot_id) without changing high-water."""
    if max_seq < window:
        return 0
    cursor = connection.execute(
        """
        DELETE FROM n3w_replay_seen
        WHERE node_id = ? AND boot_id = ? AND seq <= ?
        """,
        (node_id, boot_id, max_seq - window),
    )
    return int(cursor.rowcount)


def _trim_replay_seen_batch(
    connection: sqlite3.Connection,
    *,
    node_id: str,
    boot_id: str,
    max_seq: int,
    window: int,
    batch_size: int,
) -> int:
    """Delete at most ``batch_size`` oldest out-of-window rows for bounded short transactions."""
    if max_seq < window:
        return 0
    cursor = connection.execute(
        """
        DELETE FROM n3w_replay_seen
        WHERE rowid IN (
            SELECT rowid
            FROM n3w_replay_seen
            WHERE node_id = ? AND boot_id = ? AND seq <= ?
            ORDER BY seq ASC
            LIMIT ?
        )
        """,
        (node_id, boot_id, max_seq - window, batch_size),
    )
    return int(cursor.rowcount)


class N3wCanonicalIngressCoordinator:
    """Durable transport-independent `(BOOT_ID, SEQ)` canonical high-water.

    The coordinator shares the ReplayRegistry transaction but owns no path lease,
    candidate path, TTL, switch window or grace period. Direct and Relay sources
    may both submit; only the highest valid telemetry tuple advances canonical
    state. Existing replay/path high-water is verified across sources during
    initialization and on every write: provably consistent cursors are
    reconciled and legacy excess rows are pruned in bounded short transactions,
    while unprovable anomalies preserve detail rows and high-water and
    quarantine only the affected node.
    """

    def __init__(
        self,
        *,
        replay_registry: ReplayRegistry,
        ingress_allowed: Callable[[str], bool],
        replay_seen_window: int = REPLAY_SEEN_WINDOW,
        startup_trim_batch_size: int = STARTUP_TRIM_BATCH_SIZE,
    ) -> None:
        if isinstance(replay_seen_window, bool) or replay_seen_window < 1:
            raise ValueError("replay_seen_window must be >= 1")
        if isinstance(startup_trim_batch_size, bool) or startup_trim_batch_size < 1:
            raise ValueError("startup_trim_batch_size must be >= 1")
        self.replay_registry = replay_registry
        self.ingress_allowed = ingress_allowed
        self.replay_seen_window = replay_seen_window
        self.startup_trim_batch_size = startup_trim_batch_size
        self._quarantined_nodes: dict[str, tuple[str, str]] = {}
        self._initialize()

    def _record_quarantine(
        self,
        assessment: _NodeStateAssessment,
        *,
        phase: str,
        incoming: ReplayTuple | None = None,
    ) -> None:
        assert assessment.anomaly_code is not None
        detail = assessment.anomaly_detail or assessment.anomaly_code
        self._quarantined_nodes[assessment.node_id] = (assessment.anomaly_code, detail)
        if incoming is None:
            LOGGER.warning(
                "Canonical ingress %s anomaly for node %s (%s): %s; preserving detail rows "
                "and high-water, quarantining affected node only",
                phase,
                assessment.node_id,
                assessment.anomaly_code,
                detail,
            )
        else:
            LOGGER.warning(
                "Canonical ingress %s anomaly for node %s (%s): %s; rejecting incoming "
                "boot=%s seq=%d while preserving detail rows and high-water",
                phase,
                assessment.node_id,
                assessment.anomaly_code,
                detail,
                incoming.boot_id,
                incoming.seq,
            )

    def _reconcile_consistent_cursor(
        self,
        connection: sqlite3.Connection,
        assessment: _NodeStateAssessment,
        *,
        observed_at: datetime,
    ) -> None:
        assert assessment.consistent and not assessment.empty
        assert assessment.proven_boot is not None and assessment.proven_max_seq is not None
        proven_hw = (assessment.proven_boot, assessment.proven_max_seq)
        if (
            assessment.cursor_boot is not None
            and assessment.cursor_seq is not None
            and (assessment.cursor_boot, assessment.cursor_seq) == proven_hw
        ):
            return
        updated_at = observed_at
        if (
            assessment.cursor_boot is None
            and assessment.legacy_boot is not None
            and assessment.legacy_seq is not None
            and assessment.legacy_updated_at is not None
            and (assessment.legacy_boot, assessment.legacy_seq) == proven_hw
        ):
            updated_at = assessment.legacy_updated_at
        self._merge_cursor(
            connection,
            node_id=assessment.node_id,
            boot_session=assessment.proven_boot,
            seq=assessment.proven_max_seq,
            source=None,
            gateway_id=None,
            updated_at=updated_at,
        )

    def _needs_trim(self, assessment: _NodeStateAssessment) -> bool:
        if not assessment.consistent or assessment.empty:
            return False
        assert assessment.proven_max_seq is not None and assessment.seen_min_seq is not None
        return (
            assessment.proven_max_seq >= self.replay_seen_window
            and assessment.seen_min_seq <= assessment.proven_max_seq - self.replay_seen_window
        )

    def _initialize(self) -> None:
        nodes_needing_trim: list[str] = []
        try:
            with self.replay_registry.transaction() as transaction:
                connection = transaction.connection
                connection.execute(
                    """
                    CREATE TABLE IF NOT EXISTS n3w_canonical_meta (
                        schema_version INTEGER NOT NULL
                    )
                    """
                )
                connection.execute(
                    """
                    CREATE TABLE IF NOT EXISTS n3w_canonical_cursors (
                        node_id TEXT PRIMARY KEY,
                        boot_session_hex TEXT NOT NULL,
                        seq INTEGER NOT NULL CHECK (seq >= 0),
                        last_source TEXT CHECK (
                            last_source IS NULL OR last_source IN ('direct', 'relay')
                        ),
                        last_gateway_id TEXT,
                        updated_at TEXT NOT NULL
                    )
                    """
                )
                versions = connection.execute(
                    "SELECT schema_version FROM n3w_canonical_meta"
                ).fetchall()
                if not versions:
                    connection.execute(
                        "INSERT INTO n3w_canonical_meta (schema_version) VALUES (?)",
                        (_SCHEMA_VERSION,),
                    )
                elif len(versions) != 1 or versions[0]["schema_version"] != _SCHEMA_VERSION:
                    raise ReplayRegistryUnavailable("canonical_cursor_schema_mismatch")

                has_legacy = _has_legacy_path_table(connection)
                now = datetime.now(UTC)
                for node_id in _collect_all_node_ids(connection, has_legacy_table=has_legacy):
                    assessment = _assess_node_state(
                        connection,
                        node_id,
                        has_legacy_table=has_legacy,
                    )
                    if not assessment.consistent:
                        self._record_quarantine(assessment, phase="startup")
                        continue
                    if assessment.empty:
                        continue
                    self._reconcile_consistent_cursor(connection, assessment, observed_at=now)
                    if self._needs_trim(assessment):
                        nodes_needing_trim.append(node_id)

            for node_id in nodes_needing_trim:
                self._trim_legacy_node_in_batches(node_id)
        except ReplayRegistryUnavailable:
            raise
        except sqlite3.Error as error:
            raise ReplayRegistryUnavailable("canonical_cursor_unavailable") from error

    def _trim_legacy_node_in_batches(self, node_id: str) -> None:
        """Prune pre-existing excess rows in bounded short transactions (no VACUUM)."""
        while True:
            with self.replay_registry.transaction() as transaction:
                connection = transaction.connection
                has_legacy = _has_legacy_path_table(connection)
                assessment = _assess_node_state(
                    connection,
                    node_id,
                    has_legacy_table=has_legacy,
                )
                if not assessment.consistent:
                    self._record_quarantine(assessment, phase="startup_trim")
                    return
                if not self._needs_trim(assessment):
                    return
                assert assessment.proven_boot is not None
                assert assessment.proven_max_seq is not None
                deleted = _trim_replay_seen_batch(
                    connection,
                    node_id=node_id,
                    boot_id=f"boot_{_session_hex(assessment.proven_boot)}",
                    max_seq=assessment.proven_max_seq,
                    window=self.replay_seen_window,
                    batch_size=self.startup_trim_batch_size,
                )
                if deleted < self.startup_trim_batch_size:
                    return

    def _merge_cursor(
        self,
        connection: sqlite3.Connection,
        *,
        node_id: str,
        boot_session: int,
        seq: int,
        source: IngressSource | None,
        gateway_id: str | None,
        updated_at: datetime,
    ) -> None:
        if not isinstance(seq, int) or isinstance(seq, bool) or seq < 0:
            raise ReplayRegistryUnavailable("canonical_cursor_corrupt")
        row = connection.execute(
            "SELECT boot_session_hex, seq FROM n3w_canonical_cursors WHERE node_id = ?",
            (node_id,),
        ).fetchone()
        should_write = row is None
        if row is not None:
            current_boot = _parse_session_hex(row["boot_session_hex"])
            current_seq = row["seq"]
            if not isinstance(current_seq, int) or isinstance(current_seq, bool) or current_seq < 0:
                raise ReplayRegistryUnavailable("canonical_cursor_corrupt")
            should_write = boot_session > current_boot or (
                boot_session == current_boot and seq > current_seq
            )
        if not should_write:
            return
        connection.execute(
            """
            INSERT INTO n3w_canonical_cursors (
                node_id, boot_session_hex, seq, last_source, last_gateway_id, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?)
            ON CONFLICT(node_id) DO UPDATE SET
                boot_session_hex = excluded.boot_session_hex,
                seq = excluded.seq,
                last_source = excluded.last_source,
                last_gateway_id = excluded.last_gateway_id,
                updated_at = excluded.updated_at
            """,
            (
                node_id,
                _session_hex(boot_session),
                seq,
                source,
                gateway_id,
                _timestamp(updated_at),
            ),
        )

    @staticmethod
    def _cursor_reject_values(current_boot: int, current_seq: int, key: ReplayTuple) -> str | None:
        if key.boot_session < current_boot:
            return "stale_boot_session"
        if key.boot_session == current_boot and key.seq < current_seq:
            return "stale_sequence"
        if key.boot_session == current_boot and key.seq == current_seq:
            return "duplicate_node_boot_seq"
        return None

    def process(
        self,
        *,
        node_id: str,
        boot_id: str,
        seq: int,
        source: IngressSource,
        gateway_id: str | None = None,
        now: datetime | None = None,
    ) -> CanonicalIngressDecision:
        if source not in {"direct", "relay"}:
            raise ValueError("canonical ingress source is invalid")
        if source == "direct" and gateway_id is not None:
            raise ValueError("direct ingress cannot carry gateway_id")
        observed_at = now or datetime.now(UTC)
        _timestamp(observed_at)
        try:
            key = validate_replay_tuple(node_id, boot_id, seq)
        except ValueError as error:
            return CanonicalIngressDecision(
                "rejected", node_id, source, str(error), gateway_id, boot_id, seq
            )
        try:
            allowed = self.ingress_allowed(node_id)
        except Exception:
            return CanonicalIngressDecision(
                "rejected", node_id, source, "lifecycle_unavailable", gateway_id, boot_id, seq
            )
        if allowed is not True:
            return CanonicalIngressDecision(
                "rejected", node_id, source, "node_ingress_not_allowed", gateway_id, boot_id, seq
            )

        try:
            with self.replay_registry.transaction() as transaction:
                connection = transaction.connection
                has_legacy = _has_legacy_path_table(connection)
                assessment = _assess_node_state(
                    connection,
                    node_id,
                    has_legacy_table=has_legacy,
                )
                if not assessment.consistent:
                    self._record_quarantine(assessment, phase="write", incoming=key)
                    return CanonicalIngressDecision(
                        "rejected",
                        node_id,
                        source,
                        assessment.anomaly_code,
                        gateway_id,
                        boot_id,
                        seq,
                    )
                self._quarantined_nodes.pop(node_id, None)

                if not assessment.empty:
                    assert assessment.proven_boot is not None
                    assert assessment.proven_max_seq is not None
                    self._reconcile_consistent_cursor(
                        connection,
                        assessment,
                        observed_at=observed_at,
                    )
                    reject = self._cursor_reject_values(
                        assessment.proven_boot,
                        assessment.proven_max_seq,
                        key,
                    )
                    if reject == "duplicate_node_boot_seq":
                        return CanonicalIngressDecision(
                            "duplicate", node_id, source, reject, gateway_id, boot_id, seq
                        )
                    if reject is not None:
                        return CanonicalIngressDecision(
                            "rejected", node_id, source, reject, gateway_id, boot_id, seq
                        )

                inspection = transaction.inspect(node_id=node_id, boot_id=boot_id, seq=seq)
                if inspection.status == "stale_boot_session":
                    return CanonicalIngressDecision(
                        "rejected", node_id, source, "stale_boot_session", gateway_id, boot_id, seq
                    )
                if inspection.status == "duplicate":
                    self._merge_cursor(
                        connection,
                        node_id=node_id,
                        boot_session=key.boot_session,
                        seq=key.seq,
                        source=source,
                        gateway_id=gateway_id,
                        updated_at=observed_at,
                    )
                    return CanonicalIngressDecision(
                        "duplicate", node_id, source, "duplicate_node_boot_seq", gateway_id, boot_id, seq
                    )

                committed = transaction.commit(node_id=node_id, boot_id=boot_id, seq=seq)
                if committed.status != "accepted":
                    status: CanonicalStatus = (
                        "duplicate" if committed.status == "duplicate" else "rejected"
                    )
                    return CanonicalIngressDecision(
                        status, node_id, source, committed.status, gateway_id, boot_id, seq
                    )
                self._merge_cursor(
                    connection,
                    node_id=node_id,
                    boot_session=key.boot_session,
                    seq=key.seq,
                    source=source,
                    gateway_id=gateway_id,
                    updated_at=observed_at,
                )
                _trim_replay_seen(
                    connection,
                    node_id=node_id,
                    boot_id=boot_id,
                    max_seq=key.seq,
                    window=self.replay_seen_window,
                )
                return CanonicalIngressDecision(
                    "accepted", node_id, source, None, gateway_id, boot_id, seq
                )
        except ReplayRegistryUnavailable:
            return CanonicalIngressDecision(
                "rejected", node_id, source, "canonical_cursor_unavailable", gateway_id, boot_id, seq
            )

    def quarantined_nodes(self) -> dict[str, str]:
        with self.replay_registry._lock:  # noqa: SLF001 - shared durable state boundary
            return {
                node_id: f"{code}: {detail}"
                for node_id, (code, detail) in sorted(self._quarantined_nodes.items())
            }

    def snapshot(self, node_id: str) -> CanonicalCursorSnapshot:
        with self.replay_registry._lock:  # noqa: SLF001 - shared durable state boundary
            self.replay_registry._require_open()  # noqa: SLF001
            row = self.replay_registry._connection.execute(  # noqa: SLF001
                "SELECT * FROM n3w_canonical_cursors WHERE node_id = ?",
                (node_id,),
            ).fetchone()
            if row is None:
                raise KeyError(node_id)
            boot_session = _parse_session_hex(row["boot_session_hex"])
            source = row["last_source"]
            if source not in {None, "direct", "relay"}:
                raise ReplayRegistryUnavailable("canonical_cursor_corrupt")
            return CanonicalCursorSnapshot(
                node_id=node_id,
                boot_id=f"boot_{boot_session:016x}",
                boot_session=boot_session,
                seq=row["seq"],
                last_source=source,
                last_gateway_id=row["last_gateway_id"],
                updated_at=_parse_timestamp(row["updated_at"]),
            )

    def audit(self) -> dict[str, int | str | bool]:
        with self.replay_registry._lock:  # noqa: SLF001 - shared durable state boundary
            self.replay_registry._require_open()  # noqa: SLF001
            try:
                connection = self.replay_registry._connection  # noqa: SLF001
                versions = connection.execute(
                    "SELECT schema_version FROM n3w_canonical_meta"
                ).fetchall()
                if len(versions) != 1 or versions[0]["schema_version"] != _SCHEMA_VERSION:
                    raise ReplayRegistryUnavailable("canonical_cursor_schema_mismatch")
                count = int(
                    connection.execute(
                        "SELECT COUNT(*) FROM n3w_canonical_cursors"
                    ).fetchone()[0]
                )
                has_legacy = _has_legacy_path_table(connection)
                anomaly_count = 0
                for node_id in _collect_all_node_ids(connection, has_legacy_table=has_legacy):
                    assessment = _assess_node_state(
                        connection,
                        node_id,
                        has_legacy_table=has_legacy,
                    )
                    if not assessment.consistent:
                        anomaly_count += 1
                return {
                    "schema": "gh.n3w-canonical-ingress-audit/1",
                    "status": "passed" if anomaly_count == 0 else "degraded",
                    "cursor_count": count,
                    "quarantined_node_count": anomaly_count,
                    "path_lease_dependency": False,
                    "candidate_path_state": False,
                }
            except sqlite3.Error as error:
                raise ReplayRegistryUnavailable("canonical_cursor_unavailable") from error
