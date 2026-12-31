from datetime import UTC, datetime
from pathlib import Path

from greenhouse_manager.runtime.n3w_canonical_ingress import N3wCanonicalIngressCoordinator
from greenhouse_manager.runtime.n3w_path_lease_legacy import (
    N3wPathLeaseCoordinator,
    PathLeasePolicy,
    PathOwner,
)
from greenhouse_manager.runtime.replay_registry import ReplayRegistry

NOW = datetime(2026, 8, 16, 12, 0, tzinfo=UTC)
NODE_ID = "node_child01"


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
