from __future__ import annotations

import os
import sqlite3
import sys
from contextlib import closing
from pathlib import Path
from types import SimpleNamespace

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "tools"))

from n3w_t1_core_updater_common import UpdaterError
from n3w_t1_core_updater_ha_acceptance import HaAcceptanceEvidence, LocalHaAcceptanceObserver
from n3w_t1_core_updater_ha_backup import HA_DATABASE_NAME
from n3w_t1_core_updater_ha_data_evidence import MANAGER_PAIRING_DB, HaProtectedDataEvidence, read_local_database
from n3w_t1_core_updater_ha_recovery_startup import LocalHaPredecessorRuntime
from n3w_t1_core_updater_v2_common import UpdaterV2Error


@pytest.fixture
def databases(tmp_path):
    history = tmp_path / "ha" / HA_DATABASE_NAME
    pairing = tmp_path / "manager" / MANAGER_PAIRING_DB.name
    history.parent.mkdir()
    pairing.parent.mkdir()
    with closing(sqlite3.connect(history)) as connection:
        connection.executescript(
            """
            CREATE TABLE states_meta (metadata_id INTEGER PRIMARY KEY, entity_id TEXT NOT NULL);
            CREATE TABLE states (
                state_id INTEGER PRIMARY KEY, metadata_id INTEGER, last_updated_ts REAL, state TEXT
            );
            INSERT INTO states_meta VALUES (1, 'sensor.fixture_temperature');
            """
        )
    with closing(sqlite3.connect(pairing)) as connection:
        connection.executescript(
            """
            CREATE TABLE registrations (
                node_id TEXT PRIMARY KEY, current_pairing_id TEXT, pairing_epoch INTEGER, retired_at TEXT
            );
            CREATE TABLE pairing_sessions (pairing_id TEXT PRIMARY KEY, state TEXT);
            """
        )
    return history, pairing


def test_live_wal_and_stable_sample_are_observed_read_only(databases):
    history, pairing = databases
    protected = HaProtectedDataEvidence(history, pairing)
    with closing(sqlite3.connect(history)) as writer:
        writer.execute("PRAGMA journal_mode=WAL")
        writer.execute("PRAGMA wal_autocheckpoint=0")
        writer.execute("INSERT INTO states VALUES (1, 1, 1900000000.125, '16.3')")
        writer.commit()
        wal = history.with_name(history.name + "-wal")
        before = (history.read_bytes(), wal.read_bytes())
        sample = protected.capture()
        assert sample["history"]["at"] == 1900000000.125
        assert protected.compare(sample) == "PASS"
        assert (history.read_bytes(), wal.read_bytes()) == before
        writer.execute("UPDATE states SET state_id=7")
        writer.execute("INSERT INTO states VALUES (9, 1, 1900000001.125, '17.5')")
        writer.commit()
        assert protected.compare(sample) == "PASS"
        writer.execute("DELETE FROM states WHERE state_id=7")
        writer.commit()
        assert protected.compare(sample) == "EVIDENCE_UNAVAILABLE"


def test_empty_baseline_accepts_new_data_but_matching_pairing_must_persist(databases):
    history, pairing = databases
    protected = HaProtectedDataEvidence(history, pairing)
    empty = protected.capture()
    assert empty == {"history": None, "pairing": None}
    with closing(sqlite3.connect(pairing)) as writer:
        writer.executescript(
            """
            INSERT INTO pairing_sessions VALUES ('fixture-assignment', 'approved');
            INSERT INTO registrations VALUES ('fixture-node', 'fixture-assignment', 1, NULL);
            """
        )
        assert protected.compare(empty) == "PASS"
        sampled = protected.capture()
        assert sampled["pairing"]["node"] == "fixture-node"
        assert protected.compare(sampled) == "PASS"
        writer.execute("UPDATE registrations SET pairing_epoch = 2")
        writer.commit()
        assert protected.compare(sampled) == "PROVEN_FAIL"


def _close_as_clean_wal(history: Path) -> list[Path]:
    with closing(sqlite3.connect(history)) as writer:
        writer.execute("PRAGMA journal_mode=WAL")
        writer.execute("INSERT INTO states VALUES (1, 1, 1900000000.125, '16.3')")
        writer.commit()
    sidecars = [history.with_name(history.name + suffix) for suffix in ("-wal", "-shm")]
    assert history.read_bytes()[18:20] == b"\2\2"
    assert not any(path.exists() for path in sidecars)
    return sidecars


def test_clean_wal_database_is_read_without_creating_sidecars(databases):
    history, pairing = databases
    protected = HaProtectedDataEvidence(history, pairing)
    empty = protected.capture()
    sidecars = _close_as_clean_wal(history)
    with closing(sqlite3.connect(pairing)) as writer:
        writer.execute("PRAGMA journal_mode=WAL")
        writer.executescript(
            """
            INSERT INTO pairing_sessions VALUES ('fixture-assignment', 'approved');
            INSERT INTO registrations VALUES ('fixture-node', 'fixture-assignment', 1, NULL);
            """
        )
    pairing_sidecars = [pairing.with_name(pairing.name + suffix) for suffix in ("-wal", "-shm")]
    assert not any(path.exists() for path in pairing_sidecars)

    assert protected.compare(empty) == "PASS"
    sample = protected.capture()
    assert sample["history"]["at"] == 1900000000.125
    assert sample["pairing"]["node"] == "fixture-node"
    assert protected.compare(sample) == "PASS"
    assert not any(path.exists() for path in sidecars + pairing_sidecars)

    with closing(sqlite3.connect(pairing)) as writer:
        writer.execute("UPDATE registrations SET pairing_epoch = 2")
        writer.commit()
    assert not any(path.exists() for path in pairing_sidecars)
    assert protected.compare(sample) == "PROVEN_FAIL"
    assert not any(path.exists() for path in sidecars + pairing_sidecars)


@pytest.mark.parametrize("partial", ["-wal", "-shm"])
def test_partial_wal_sidecar_fails_closed_without_creating_the_other(databases, partial):
    history, pairing = databases
    protected = HaProtectedDataEvidence(history, pairing)
    sample = protected.capture()
    sidecars = _close_as_clean_wal(history)
    present = history.with_name(history.name + partial)
    present.write_bytes(b"")
    assert protected.compare(sample) == "EVIDENCE_UNAVAILABLE"
    with pytest.raises(UpdaterV2Error, match="ha_usb_data_evidence_sidecar_invalid"):
        protected.capture()
    assert [path.exists() for path in sidecars] == [path == present for path in sidecars]


def test_symlink_sidecar_fails_closed(databases, tmp_path):
    history, pairing = databases
    protected = HaProtectedDataEvidence(history, pairing)
    sample = protected.capture()
    _close_as_clean_wal(history)
    target = tmp_path / "elsewhere"
    target.write_bytes(b"")
    history.with_name(history.name + "-journal").symlink_to(target)
    assert protected.compare(sample) == "EVIDENCE_UNAVAILABLE"


def test_clean_wal_read_fails_closed_if_writer_appears_or_file_changes(databases):
    history, pairing = databases
    sidecars = _close_as_clean_wal(history)
    with pytest.raises(UpdaterV2Error, match="ha_usb_data_evidence_database_changed"):
        with read_local_database(history) as connection:
            assert connection.execute("SELECT count(*) FROM states").fetchone() == (1,)
            sidecars[0].write_bytes(b"")
    sidecars[0].unlink()
    with pytest.raises(UpdaterV2Error, match="ha_usb_data_evidence_database_changed"):
        with read_local_database(history) as connection:
            connection.execute("SELECT count(*) FROM states").fetchone()
            stat = history.stat()
            os.utime(history, ns=(stat.st_atime_ns, stat.st_mtime_ns + 1_000_000))
    assert not any(path.exists() for path in sidecars)


def test_rollback_health_rechecks_frozen_data_without_running_observer(databases, monkeypatch):
    history, pairing = databases
    protected = HaProtectedDataEvidence(history, pairing)
    monitoring = SimpleNamespace(
        capture_baseline=lambda _: "a" * 64,
        observe=lambda *_args, **_kwargs: pytest.fail("status/data checks must not run monitoring probes"),
    )
    observer = LocalHaAcceptanceObserver(monitoring, protected)
    baseline = observer.capture_baseline({})
    document = {"target_acceptance": {"data_sample": baseline.data_sample}, "predecessor_start": {"binding": "fixture"}}
    verdict = observer.observe(document, "protected_data", fallback=False)
    assert verdict == HaAcceptanceEvidence("PASS", baseline.checks["protected_data"])

    origins = {
        "homeassistant": {"/config": str(history.parent)},
        "manager": {str(MANAGER_PAIRING_DB.parent): str(pairing.parent)},
    }
    runtime = LocalHaPredecessorRuntime()
    monkeypatch.setattr(runtime, "_restart_binding", lambda: (document["predecessor_start"], origins))
    monkeypatch.setattr(runtime, "_verify_published_launch", lambda _: (document["predecessor_start"], origins))
    monkeypatch.setattr(runtime, "_systemctl", lambda *_: "active")
    monkeypatch.setattr(runtime, "_check_running_predecessor", lambda *_: {"homeassistant": 1, "manager": 1, "broker": 1})
    monkeypatch.setattr(runtime, "_homeassistant_http_status", lambda **_: 200)
    monkeypatch.setattr(runtime, "_mqtt_authenticated", lambda _: True)
    runtime.verify_published_predecessor_health(document)
    history.rename(history.with_name("unavailable"))
    with pytest.raises(UpdaterError, match="rollback_protected_data_evidence_pending"):
        runtime.verify_published_predecessor_health(document)
    assert not history.exists()
    history.with_name("unavailable").rename(history)
    runtime.verify_resident_predecessor_health(document)
