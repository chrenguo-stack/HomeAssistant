import logging
import sqlite3
import subprocess
import sys
from datetime import UTC, datetime
from pathlib import Path

import pytest

from greenhouse_manager.runtime.n3w_canonical_ingress import N3wCanonicalIngressCoordinator
from greenhouse_manager.runtime.n3w_path_lease_legacy import (
    N3wPathLeaseCoordinator,
    PathLeasePolicy,
    PathOwner,
)
from greenhouse_manager.runtime.replay_registry import ReplayRegistry

NOW = datetime(2026, 8, 16, 12, 0, tzinfo=UTC)
NODE_ID = "node_child01"
NODE_HEALTHY = "node_child02"


def boot(value: int) -> str:
    return f"boot_{value:016x}"


def test_multi_ingress_latest_valid_wins_without_path_owner(tmp_path) -> None:
    with ReplayRegistry(tmp_path / "replay.sqlite3") as replay:
        canonical = N3wCanonicalIngressCoordinator(
            replay_registry=replay,
            ingress_allowed=lambda _node_id: True,
        )
        assert canonical.process(
            node_id=NODE_ID,
            boot_id=boot(1),
            seq=100,
            source="direct",
            now=NOW,
        ).status == "accepted"
        assert canonical.process(
            node_id=NODE_ID,
            boot_id=boot(1),
            seq=100,
            source="relay",
            gateway_id="node_relay01",
            now=NOW,
        ).status == "duplicate"
        assert canonical.process(
            node_id=NODE_ID,
            boot_id=boot(1),
            seq=101,
            source="relay",
            gateway_id="node_relay02",
            now=NOW,
        ).status == "accepted"
        stale = canonical.process(
            node_id=NODE_ID,
            boot_id=boot(1),
            seq=100,
            source="direct",
            now=NOW,
        )
        assert stale.status == "rejected"
        assert stale.code == "stale_sequence"
        assert canonical.process(
            node_id=NODE_ID,
            boot_id=boot(1),
            seq=102,
            source="direct",
            now=NOW,
        ).status == "accepted"
        snapshot = canonical.snapshot(NODE_ID)
        audit = canonical.audit()

    assert snapshot.seq == 102
    assert snapshot.last_source == "direct"
    assert audit["path_lease_dependency"] is False
    assert audit["candidate_path_state"] is False


def test_new_boot_accepts_sequence_reset_and_old_boot_is_stale(tmp_path) -> None:
    with ReplayRegistry(tmp_path / "replay.sqlite3") as replay:
        canonical = N3wCanonicalIngressCoordinator(
            replay_registry=replay,
            ingress_allowed=lambda _node_id: True,
        )
        assert canonical.process(
            node_id=NODE_ID,
            boot_id=boot(7),
            seq=900,
            source="direct",
            now=NOW,
        ).status == "accepted"
        assert canonical.process(
            node_id=NODE_ID,
            boot_id=boot(8),
            seq=0,
            source="relay",
            gateway_id="node_relay01",
            now=NOW,
        ).status == "accepted"
        stale = canonical.process(
            node_id=NODE_ID,
            boot_id=boot(7),
            seq=901,
            source="direct",
            now=NOW,
        )

    assert stale.status == "rejected"
    assert stale.code == "stale_boot_session"


def test_missing_periodic_sample_recovers_on_next_sequence(tmp_path) -> None:
    with ReplayRegistry(tmp_path / "replay.sqlite3") as replay:
        canonical = N3wCanonicalIngressCoordinator(
            replay_registry=replay,
            ingress_allowed=lambda _node_id: True,
        )
        assert canonical.process(
            node_id=NODE_ID,
            boot_id=boot(3),
            seq=40,
            source="direct",
            now=NOW,
        ).status == "accepted"
        assert canonical.process(
            node_id=NODE_ID,
            boot_id=boot(3),
            seq=42,
            source="relay",
            gateway_id="node_relay01",
            now=NOW,
        ).status == "accepted"


def test_initialization_imports_legacy_path_high_water_before_path_removal(tmp_path) -> None:
    with ReplayRegistry(tmp_path / "replay.sqlite3") as replay:
        legacy = N3wPathLeaseCoordinator(
            replay_registry=replay,
            policy=PathLeasePolicy(
                stability_window_s=0,
                minimum_distinct_frames=1,
                lease_ttl_s=30,
                old_path_grace_s=0,
            ),
            ingress_allowed=lambda _node_id: True,
        )
        assert legacy.process(
            node_id=NODE_ID,
            boot_id=boot(9),
            seq=100,
            owner=PathOwner("direct"),
            now=NOW,
        ).status == "accepted"

        canonical = N3wCanonicalIngressCoordinator(
            replay_registry=replay,
            ingress_allowed=lambda _node_id: True,
        )
        assert canonical.snapshot(NODE_ID).seq == 100
        stale = canonical.process(
            node_id=NODE_ID,
            boot_id=boot(9),
            seq=99,
            source="relay",
            gateway_id="node_relay01",
            now=NOW,
        )
        advanced = canonical.process(
            node_id=NODE_ID,
            boot_id=boot(9),
            seq=101,
            source="relay",
            gateway_id="node_relay01",
            now=NOW,
        )

    assert stale.status == "rejected"
    assert stale.code == "stale_sequence"
    assert advanced.status == "accepted"


def test_kf194_trims_replay_seen_to_64_seq_window_and_on_startup(tmp_path: Path) -> None:
    database = tmp_path / "replay.sqlite3"
    with ReplayRegistry(database) as replay:
        canonical = N3wCanonicalIngressCoordinator(
            replay_registry=replay,
            ingress_allowed=lambda _node_id: True,
        )
        for seq in range(1, 201):
            decision = canonical.process(
                node_id=NODE_ID,
                boot_id=boot(10),
                seq=seq,
                source="direct",
                now=NOW,
            )
            assert decision.status == "accepted"
        count = replay._connection.execute(
            "SELECT COUNT(*) FROM n3w_replay_seen WHERE node_id = ?", (NODE_ID,)
        ).fetchone()[0]
        assert count == 64
        assert replay.audit()["status"] == "passed"

    with ReplayRegistry(database) as replay:
        canonical = N3wCanonicalIngressCoordinator(
            replay_registry=replay,
            ingress_allowed=lambda _node_id: True,
        )
        assert canonical.snapshot(NODE_ID).seq == 200
        stale = canonical.process(
            node_id=NODE_ID, boot_id=boot(10), seq=10, source="direct", now=NOW
        )
        assert stale.code == "stale_sequence"
        dup = canonical.process(
            node_id=NODE_ID, boot_id=boot(10), seq=200, source="direct", now=NOW
        )
        assert dup.status == "duplicate"
        assert replay.audit()["status"] == "passed"

    # Sparse/jumped sequences trim everything <= max_seq - 64.
    sparse_db = tmp_path / "sparse.sqlite3"
    with ReplayRegistry(sparse_db) as replay:
        for seq in (1, 10, 50, 136, 137, 200):
            replay.commit(node_id=NODE_ID, boot_id=boot(11), seq=seq)
        canonical = N3wCanonicalIngressCoordinator(
            replay_registry=replay,
            ingress_allowed=lambda _node_id: True,
        )
        seqs = [
            row[0]
            for row in replay._connection.execute(
                "SELECT seq FROM n3w_replay_seen WHERE node_id = ? ORDER BY seq",
                (NODE_ID,),
            ).fetchall()
        ]
        assert seqs == [137, 200]
        assert replay.audit()["status"] == "passed"

    # Legacy pre-existing DB with > 200 rows is trimmed automatically at startup.
    legacy_db = tmp_path / "legacy.sqlite3"
    with ReplayRegistry(legacy_db) as replay:
        for seq in range(1, 251):
            replay.commit(node_id=NODE_ID, boot_id=boot(12), seq=seq)
        assert replay._connection.execute("SELECT COUNT(*) FROM n3w_replay_seen").fetchone()[0] == 250
        canonical = N3wCanonicalIngressCoordinator(
            replay_registry=replay,
            ingress_allowed=lambda _node_id: True,
        )
        assert canonical.snapshot(NODE_ID).seq == 250
        assert replay._connection.execute("SELECT COUNT(*) FROM n3w_replay_seen").fetchone()[0] == 64
        assert replay.audit()["status"] == "passed"


def _seen_seqs(database: Path, node_id: str) -> list[int]:
    with sqlite3.connect(database) as con:
        return [
            row[0]
            for row in con.execute(
                "SELECT seq FROM n3w_replay_seen WHERE node_id = ? ORDER BY seq",
                (node_id,),
            ).fetchall()
        ]


def test_kf194_cursor_ahead_preserves_detail_high_water_and_serves_other_nodes(
    tmp_path: Path,
    caplog: pytest.LogCaptureFixture,
) -> None:
    database = tmp_path / "cursor_ahead.sqlite3"
    with ReplayRegistry(database) as replay:
        canonical = N3wCanonicalIngressCoordinator(
            replay_registry=replay,
            ingress_allowed=lambda _node_id: True,
        )
        for seq in range(10):
            assert (
                canonical.process(
                    node_id=NODE_ID,
                    boot_id=boot(1),
                    seq=seq,
                    source="direct",
                    now=NOW,
                ).status
                == "accepted"
            )
        assert (
            canonical.process(
                node_id=NODE_HEALTHY,
                boot_id=boot(1),
                seq=5,
                source="direct",
                now=NOW,
            ).status
            == "accepted"
        )

    # Inject cursor ahead of replay_seen (0..9 detail vs cursor=500).
    with sqlite3.connect(database) as con:
        con.execute(
            "UPDATE n3w_canonical_cursors SET seq = 500 WHERE node_id = ?",
            (NODE_ID,),
        )

    before_rows = _seen_seqs(database, NODE_ID)
    assert before_rows == list(range(10))

    with caplog.at_level(logging.WARNING), ReplayRegistry(database) as replay:
        canonical = N3wCanonicalIngressCoordinator(
            replay_registry=replay,
            ingress_allowed=lambda _node_id: True,
        )
        # Startup preserves detail rows and never lowers cursor high-water.
        assert _seen_seqs(database, NODE_ID) == before_rows
        assert canonical.snapshot(NODE_ID).seq == 500
        assert NODE_ID in canonical.quarantined_nodes()
        assert "canonical_cursor_seq_ahead_of_replay" in canonical.quarantined_nodes()[NODE_ID]
        assert canonical.audit()["status"] == "degraded"
        assert canonical.audit()["quarantined_node_count"] == 1

        # Subsequent writes (old, equal, higher, and new boot) are ALL rejected without wiping 0..9.
        for incoming_boot, incoming_seq in (
            (boot(1), 10),
            (boot(1), 500),
            (boot(1), 501),
            (boot(2), 0),
        ):
            decision = canonical.process(
                node_id=NODE_ID,
                boot_id=incoming_boot,
                seq=incoming_seq,
                source="relay",
                gateway_id="gw_lab_01",
                now=NOW,
            )
            assert decision.status == "rejected"
            assert decision.code == "canonical_cursor_seq_ahead_of_replay"
            assert _seen_seqs(database, NODE_ID) == before_rows
            assert canonical.snapshot(NODE_ID).seq == 500

        # Healthy node continues serving normally.
        healthy_next = canonical.process(
            node_id=NODE_HEALTHY,
            boot_id=boot(1),
            seq=6,
            source="relay",
            gateway_id="gw_lab_01",
            now=NOW,
        )
        assert healthy_next.status == "accepted"
        assert canonical.snapshot(NODE_HEALTHY).seq == 6
        assert _seen_seqs(database, NODE_HEALTHY) == [5, 6]

    assert any(
        "canonical_cursor_seq_ahead_of_replay" in rec.message and NODE_ID in rec.message
        for rec in caplog.records
    )


def test_kf194_runtime_post_startup_anomaly_detected_on_next_write(
    tmp_path: Path,
    caplog: pytest.LogCaptureFixture,
) -> None:
    database = tmp_path / "runtime_anomaly.sqlite3"
    with ReplayRegistry(database) as replay:
        canonical = N3wCanonicalIngressCoordinator(
            replay_registry=replay,
            ingress_allowed=lambda _node_id: True,
        )
        for seq in range(10):
            assert (
                canonical.process(
                    node_id=NODE_ID,
                    boot_id=boot(1),
                    seq=seq,
                    source="direct",
                    now=NOW,
                ).status
                == "accepted"
            )
        assert (
            canonical.process(
                node_id=NODE_HEALTHY,
                boot_id=boot(1),
                seq=1,
                source="direct",
                now=NOW,
            ).status
            == "accepted"
        )

        # Mutate cursor AFTER startup without reopening coordinator.
        replay._connection.execute(
            "UPDATE n3w_canonical_cursors SET seq = 500 WHERE node_id = ?",
            (NODE_ID,),
        )

        with caplog.at_level(logging.WARNING):
            for incoming_seq in (10, 501):
                decision = canonical.process(
                    node_id=NODE_ID,
                    boot_id=boot(1),
                    seq=incoming_seq,
                    source="direct",
                    now=NOW,
                )
                assert decision.status == "rejected"
                assert decision.code == "canonical_cursor_seq_ahead_of_replay"

        assert _seen_seqs(database, NODE_ID) == list(range(10))
        assert canonical.snapshot(NODE_ID).seq == 500
        assert (
            canonical.process(
                node_id=NODE_HEALTHY,
                boot_id=boot(1),
                seq=2,
                source="direct",
                now=NOW,
            ).status
            == "accepted"
        )

    assert any("write anomaly" in rec.message and NODE_ID in rec.message for rec in caplog.records)


@pytest.mark.parametrize(
    ("mutation_sql", "expected_code"),
    [
        (
            "UPDATE n3w_canonical_cursors SET boot_session_hex = '0000000000000005' "
            "WHERE node_id = 'node_child01'",
            "canonical_cursor_boot_ahead_of_replay",
        ),
        (
            "DELETE FROM n3w_replay_seen WHERE node_id = 'node_child01'",
            "replay_seen_missing_for_state",
        ),
        (
            "UPDATE n3w_replay_state SET highest_session_hex = '0000000000000002' "
            "WHERE node_id = 'node_child01'",
            "replay_seen_boot_mismatch",
        ),
        (
            "UPDATE n3w_canonical_cursors SET boot_session_hex = 'not_hex' "
            "WHERE node_id = 'node_child01'",
            "canonical_cursor_corrupt",
        ),
    ],
)
def test_kf194_cross_source_anomalies_preserve_state_and_isolate_node(
    tmp_path: Path,
    mutation_sql: str,
    expected_code: str,
) -> None:
    database = tmp_path / "cross_source.sqlite3"
    with ReplayRegistry(database) as replay:
        canonical = N3wCanonicalIngressCoordinator(
            replay_registry=replay,
            ingress_allowed=lambda _node_id: True,
        )
        for seq in range(5):
            assert (
                canonical.process(
                    node_id=NODE_ID,
                    boot_id=boot(1),
                    seq=seq,
                    source="direct",
                    now=NOW,
                ).status
                == "accepted"
            )
        assert (
            canonical.process(
                node_id=NODE_HEALTHY,
                boot_id=boot(1),
                seq=1,
                source="direct",
                now=NOW,
            ).status
            == "accepted"
        )

    with sqlite3.connect(database) as con:
        con.execute(mutation_sql)
    expected_seen = _seen_seqs(database, NODE_ID)

    with ReplayRegistry(database) as replay:
        canonical = N3wCanonicalIngressCoordinator(
            replay_registry=replay,
            ingress_allowed=lambda _node_id: True,
        )
        assert _seen_seqs(database, NODE_ID) == expected_seen
        assert NODE_ID in canonical.quarantined_nodes()
        assert expected_code in canonical.quarantined_nodes()[NODE_ID]

        decision = canonical.process(
            node_id=NODE_ID,
            boot_id=boot(1),
            seq=10,
            source="direct",
            now=NOW,
        )
        assert decision.status == "rejected"
        assert decision.code == expected_code
        assert _seen_seqs(database, NODE_ID) == expected_seen

        # Healthy node stays unaffected.
        assert (
            canonical.process(
                node_id=NODE_HEALTHY,
                boot_id=boot(1),
                seq=2,
                source="direct",
                now=NOW,
            ).status
            == "accepted"
        )


def test_kf194_legacy_path_ahead_of_replay_is_quarantined_without_deleting_detail(
    tmp_path: Path,
) -> None:
    database = tmp_path / "legacy_ahead.sqlite3"
    with ReplayRegistry(database) as replay:
        legacy = N3wPathLeaseCoordinator(
            replay_registry=replay,
            policy=PathLeasePolicy(
                stability_window_s=0,
                minimum_distinct_frames=1,
                lease_ttl_s=30,
                old_path_grace_s=0,
            ),
            ingress_allowed=lambda _node_id: True,
        )
        for seq in range(5):
            assert (
                legacy.process(
                    node_id=NODE_ID,
                    boot_id=boot(9),
                    seq=seq,
                    owner=PathOwner("direct"),
                    now=NOW,
                ).status
                == "accepted"
            )

    with sqlite3.connect(database) as con:
        con.execute(
            "UPDATE n3w_path_leases SET canonical_seq = 500 WHERE node_id = ?",
            (NODE_ID,),
        )

    with ReplayRegistry(database) as replay:
        canonical = N3wCanonicalIngressCoordinator(
            replay_registry=replay,
            ingress_allowed=lambda _node_id: True,
        )
        assert _seen_seqs(database, NODE_ID) == [0, 1, 2, 3, 4]
        assert NODE_ID in canonical.quarantined_nodes()
        decision = canonical.process(
            node_id=NODE_ID,
            boot_id=boot(9),
            seq=10,
            source="direct",
            now=NOW,
        )
        assert decision.status == "rejected"
        assert decision.code == "legacy_path_ahead_of_replay"
        assert _seen_seqs(database, NODE_ID) == [0, 1, 2, 3, 4]


def test_kf194_missing_cursor_reconstructs_on_startup_and_runtime(tmp_path: Path) -> None:
    database = tmp_path / "missing_cursor.sqlite3"
    with ReplayRegistry(database) as replay:
        canonical = N3wCanonicalIngressCoordinator(
            replay_registry=replay,
            ingress_allowed=lambda _node_id: True,
        )
        for seq in range(200):
            assert (
                canonical.process(
                    node_id=NODE_ID,
                    boot_id=boot(1),
                    seq=seq,
                    source="relay" if seq % 2 else "direct",
                    gateway_id="gw_lab_01" if seq % 2 else None,
                    now=NOW,
                ).status
                == "accepted"
            )

    with sqlite3.connect(database) as con:
        con.execute("DELETE FROM n3w_canonical_cursors")

    with ReplayRegistry(database) as replay:
        canonical = N3wCanonicalIngressCoordinator(
            replay_registry=replay,
            ingress_allowed=lambda _node_id: True,
        )
        assert canonical.snapshot(NODE_ID).seq == 199
        assert (
            canonical.process(
                node_id=NODE_ID, boot_id=boot(1), seq=2, source="direct", now=NOW
            ).status
            == "rejected"
        )
        assert (
            canonical.process(
                node_id=NODE_ID, boot_id=boot(1), seq=199, source="direct", now=NOW
            ).status
            == "duplicate"
        )
        assert (
            canonical.process(
                node_id=NODE_ID, boot_id=boot(1), seq=300, source="direct", now=NOW
            ).status
            == "accepted"
        )
        assert _seen_seqs(database, NODE_ID) == [300]

        # Delete cursor at runtime and ensure next write reconstructs before evaluating.
        replay._connection.execute("DELETE FROM n3w_canonical_cursors WHERE node_id = ?", (NODE_ID,))
        stale_after_runtime_delete = canonical.process(
            node_id=NODE_ID, boot_id=boot(1), seq=201, source="direct", now=NOW
        )
        assert stale_after_runtime_delete.status == "rejected"
        assert stale_after_runtime_delete.code == "stale_sequence"
        assert canonical.snapshot(NODE_ID).seq == 300

        assert (
            canonical.process(
                node_id=NODE_ID, boot_id=boot(2), seq=0, source="direct", now=NOW
            ).status
            == "accepted"
        )
        assert _seen_seqs(database, NODE_ID) == [0]
        assert (
            canonical.process(
                node_id=NODE_ID, boot_id=boot(1), seq=301, source="direct", now=NOW
            ).status
            == "rejected"
        )


def test_kf194_downgrade_and_reupgrade_reconciles_without_losing_high_water(
    tmp_path: Path,
) -> None:
    database = tmp_path / "downgrade.sqlite3"
    with ReplayRegistry(database) as replay:
        canonical = N3wCanonicalIngressCoordinator(
            replay_registry=replay,
            ingress_allowed=lambda _node_id: True,
        )
        for seq in range(200):
            assert (
                canonical.process(
                    node_id=NODE_ID,
                    boot_id=boot(1),
                    seq=seq,
                    source="direct",
                    now=NOW,
                ).status
                == "accepted"
            )
        assert _seen_seqs(database, NODE_ID) == list(range(136, 200))

    # Simulate downgraded older version writing seq=200..205 without updating n3w_canonical_cursors.
    with ReplayRegistry(database) as replay:
        for seq in range(200, 206):
            assert replay.commit(node_id=NODE_ID, boot_id=boot(1), seq=seq).status == "accepted"

    # Re-upgrade to new canonical coordinator: advances cursor to 205 and trims to 142..205.
    with ReplayRegistry(database) as replay:
        canonical = N3wCanonicalIngressCoordinator(
            replay_registry=replay,
            ingress_allowed=lambda _node_id: True,
        )
        assert canonical.snapshot(NODE_ID).seq == 205
        assert _seen_seqs(database, NODE_ID) == list(range(142, 206))
        assert (
            canonical.process(
                node_id=NODE_ID, boot_id=boot(1), seq=199, source="direct", now=NOW
            ).status
            == "rejected"
        )
        assert (
            canonical.process(
                node_id=NODE_ID, boot_id=boot(1), seq=205, source="direct", now=NOW
            ).status
            == "duplicate"
        )
        assert (
            canonical.process(
                node_id=NODE_ID, boot_id=boot(1), seq=206, source="direct", now=NOW
            ).status
            == "accepted"
        )

    # Simulate downgraded version advancing to a new boot without updating cursor.
    with ReplayRegistry(database) as replay:
        assert replay.commit(node_id=NODE_ID, boot_id=boot(2), seq=0).status == "accepted"

    with ReplayRegistry(database) as replay:
        canonical = N3wCanonicalIngressCoordinator(
            replay_registry=replay,
            ingress_allowed=lambda _node_id: True,
        )
        assert canonical.snapshot(NODE_ID).boot_session == 2
        assert canonical.snapshot(NODE_ID).seq == 0
        assert _seen_seqs(database, NODE_ID) == [0]
        assert (
            canonical.process(
                node_id=NODE_ID, boot_id=boot(1), seq=999, source="direct", now=NOW
            ).status
            == "rejected"
        )


def test_kf194_legacy_pruning_uses_bounded_short_tx_batches_and_resumes_after_interrupt(
    tmp_path: Path,
) -> None:
    database = tmp_path / "legacy_batches.sqlite3"
    with ReplayRegistry(database) as replay, replay.transaction() as tx:
        for seq in range(2000):
            assert tx.commit(node_id=NODE_ID, boot_id=boot(1), seq=seq).status == "accepted"
    assert len(_seen_seqs(database, NODE_ID)) == 2000

    # Interrupt startup pruning after 2 batch commits (batch_size=256) in a subprocess.
    code = """import os, sys
from pathlib import Path
from greenhouse_manager.runtime.n3w_canonical_ingress import N3wCanonicalIngressCoordinator
from greenhouse_manager.runtime.replay_registry import ReplayRegistry

commits = 0
def trace(sql):
    global commits
    if sql.strip() == "COMMIT":
        commits += 1
        # Commit 1 = schema/cursor init; Commit 2 = batch 1 (256 rows); Commit 3 = batch 2 (256 rows).
        if commits == 4:
            os._exit(75)

with ReplayRegistry(Path(sys.argv[1])) as replay:
    replay._connection.set_trace_callback(trace)
    N3wCanonicalIngressCoordinator(
        replay_registry=replay,
        ingress_allowed=lambda _node_id: True,
        startup_trim_batch_size=256,
    )
"""
    proc = subprocess.run([sys.executable, "-c", code, str(database)], timeout=15)
    assert proc.returncode == 75

    # After 2 committed batches (512 rows deleted), remaining 1488 rows are intact and consistent.
    mid_seqs = _seen_seqs(database, NODE_ID)
    assert len(mid_seqs) == 2000 - 512
    assert mid_seqs[0] == 512
    assert mid_seqs[-1] == 1999

    # Reopen resumes bounded-batch pruning cleanly and finishes at 1936..1999 (64 rows).
    commit_count = 0

    def count_commits(sql: str) -> None:
        nonlocal commit_count
        if sql.strip() == "COMMIT":
            commit_count += 1

    with ReplayRegistry(database) as replay:
        replay._connection.set_trace_callback(count_commits)
        canonical = N3wCanonicalIngressCoordinator(
            replay_registry=replay,
            ingress_allowed=lambda _node_id: True,
            startup_trim_batch_size=256,
        )
        replay._connection.set_trace_callback(None)
        assert commit_count >= 6  # 1 init + 6 bounded batches for remaining 1424 excess rows
        assert _seen_seqs(database, NODE_ID) == list(range(1936, 2000))
        assert canonical.snapshot(NODE_ID).seq == 1999
        assert replay.audit()["status"] == "passed"

    # Reopening again is idempotent and performs zero deletes.
    delete_count = 0

    def count_deletes(sql: str) -> None:
        nonlocal delete_count
        if "DELETE FROM n3w_replay_seen" in sql:
            delete_count += 1

    with ReplayRegistry(database) as replay:
        replay._connection.set_trace_callback(count_deletes)
        canonical = N3wCanonicalIngressCoordinator(
            replay_registry=replay,
            ingress_allowed=lambda _node_id: True,
            startup_trim_batch_size=256,
        )
        replay._connection.set_trace_callback(None)
        assert delete_count == 0
        assert _seen_seqs(database, NODE_ID) == list(range(1936, 2000))


def test_kf194_exit_before_commit_rolls_back_atomically(tmp_path: Path) -> None:
    database = tmp_path / "exit_before_commit.sqlite3"
    with ReplayRegistry(database) as replay:
        canonical = N3wCanonicalIngressCoordinator(
            replay_registry=replay,
            ingress_allowed=lambda _node_id: True,
        )
        assert (
            canonical.process(
                node_id=NODE_ID, boot_id=boot(1), seq=1, source="direct", now=NOW
            ).status
            == "accepted"
        )

    code = """import os, sys
from datetime import UTC, datetime
from pathlib import Path
from greenhouse_manager.runtime.n3w_canonical_ingress import N3wCanonicalIngressCoordinator
from greenhouse_manager.runtime.replay_registry import ReplayRegistry

with ReplayRegistry(Path(sys.argv[1])) as replay:
    canonical = N3wCanonicalIngressCoordinator(
        replay_registry=replay,
        ingress_allowed=lambda _node_id: True,
    )
    replay._connection.set_trace_callback(
        lambda sql: os._exit(74) if sql.strip() == "COMMIT" else None
    )
    canonical.process(
        node_id="node_child01",
        boot_id="boot_0000000000000001",
        seq=200,
        source="direct",
        now=datetime(2026, 8, 16, 12, 0, tzinfo=UTC),
    )
"""
    proc = subprocess.run([sys.executable, "-c", code, str(database)], timeout=15)
    assert proc.returncode == 74
    assert _seen_seqs(database, NODE_ID) == [1]

    with ReplayRegistry(database) as replay:
        canonical = N3wCanonicalIngressCoordinator(
            replay_registry=replay,
            ingress_allowed=lambda _node_id: True,
        )
        assert canonical.snapshot(NODE_ID).seq == 1
        assert (
            canonical.process(
                node_id=NODE_ID, boot_id=boot(1), seq=1, source="direct", now=NOW
            ).status
            == "duplicate"
        )
        assert (
            canonical.process(
                node_id=NODE_ID, boot_id=boot(1), seq=200, source="direct", now=NOW
            ).status
            == "accepted"
        )


def test_kf194_standalone_replay_registry_out_of_order_semantics_unchanged(
    tmp_path: Path,
) -> None:
    database = tmp_path / "standalone_ooo.sqlite3"
    with ReplayRegistry(database) as replay:
        assert replay.commit(node_id=NODE_ID, boot_id=boot(1), seq=10).status == "accepted"
        assert replay.commit(node_id=NODE_ID, boot_id=boot(1), seq=5).status == "accepted"
        assert replay.commit(node_id=NODE_ID, boot_id=boot(1), seq=5).status == "duplicate"
        assert _seen_seqs(database, NODE_ID) == [5, 10]
