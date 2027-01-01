from __future__ import annotations

import json
import os
import sqlite3
import subprocess
import sys
from contextlib import closing
from pathlib import Path
from types import SimpleNamespace

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "tools"))

from n3w_t1_core_updater_common import PROJECT, UpdaterError
from n3w_t1_core_updater_ha_acceptance import HaAcceptanceEvidence, LocalHaAcceptanceObserver
from n3w_t1_core_updater_ha_backup import (
    BACKUP_ARCHIVE_NAME,
    BACKUP_METADATA_NAME,
    HA_DATABASE_NAME,
    OFFICIAL_BASE_HA_CONFIG_TEXT,
    OFFICIAL_MONITORING_HA_CONFIG_TEXT,
    ProtectedHaDataBackup,
    verify_official_ha_config_bytes,
)
from n3w_t1_core_updater_ha_data_evidence import MANAGER_PAIRING_DB, HaProtectedDataEvidence, read_local_database
from n3w_t1_core_updater_ha_recovery_deploy import BASE_HA_CONFIG, MONITORING_CONFIGURATION
from n3w_t1_core_updater_ha_recovery_startup import LocalHaPredecessorRuntime
from n3w_t1_core_updater_ha_usb_state import HaUsbStateStore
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


# ---------------------------------------------------------------------------
# KF-197: Positive-proof HA recorder history coverage before backup/upgrade
# ---------------------------------------------------------------------------

KF197_TX = "4" * 64
KF197_PREV_TX = "3" * 64
REPO_ROOT = Path(__file__).resolve().parents[2]


def _kf197_backup_fixture(
    tmp_path: Path,
    *,
    product_text: str | None = OFFICIAL_BASE_HA_CONFIG_TEXT,
    monitoring_text: str | None = None,
    create_db: bool = True,
    samples: tuple[tuple[int, float, str], ...] = (
        (1, 1900000001.0, "21.4"),
        (2, 1900000061.5, "22.1"),
    ),
    mountinfo_path: Path | None = None,
    container_mounts_provider=None,
    allow_fresh_empty_database: bool = False,
):
    tmp_path.mkdir(mode=0o700, parents=True, exist_ok=True)
    work = tmp_path / "work"
    usb = tmp_path / "usb"
    ha_root = tmp_path / "config"
    for directory in (work, usb, ha_root):
        directory.mkdir(mode=0o700, exist_ok=True)
    key = tmp_path / "system-root.key"
    if not key.exists():
        key.write_bytes(os.urandom(32))
        key.chmod(0o600)
    product_cfg = tmp_path / "homeassistant-configuration.yaml"
    if product_text is not None:
        product_cfg.write_text(product_text, encoding="utf-8")
    extra_cfg = tmp_path / "ha-ota-monitoring.configuration.yaml"
    if monitoring_text is not None:
        extra_cfg.write_text(monitoring_text, encoding="utf-8")
    db_path = ha_root / HA_DATABASE_NAME
    if create_db:
        with closing(sqlite3.connect(db_path)) as con:
            con.executescript(
                """
                CREATE TABLE states_meta (metadata_id INTEGER PRIMARY KEY, entity_id TEXT NOT NULL);
                CREATE TABLE states (
                    state_id INTEGER PRIMARY KEY,
                    metadata_id INTEGER NOT NULL,
                    last_updated_ts REAL NOT NULL,
                    state TEXT NOT NULL
                );
                INSERT INTO states_meta VALUES (1, 'sensor.greenhouse_temp');
                """
            )
            con.executemany(
                "INSERT INTO states VALUES (?, 1, ?, ?)",
                samples,
            )
            con.commit()
    kwargs = {
        "work_root": work,
        "ha_data_root": ha_root,
        "system_root_key": key,
        "product_config": product_cfg,
        "extra_configs": (extra_cfg,),
        "container_mounts_provider": container_mounts_provider,
        "allow_fresh_empty_database": allow_fresh_empty_database,
    }
    if mountinfo_path is not None:
        kwargs["mountinfo_path"] = mountinfo_path
    provider = ProtectedHaDataBackup(**kwargs)
    return provider, usb, db_path, product_cfg, extra_cfg


def test_kf197_official_repo_templates_match_positive_allowlist():
    base_bytes = (REPO_ROOT / BASE_HA_CONFIG).read_bytes()
    monitoring_bytes = base_bytes + MONITORING_CONFIGURATION
    assert verify_official_ha_config_bytes(base_bytes) == "base"
    assert verify_official_ha_config_bytes(monitoring_bytes) == "monitoring"


@pytest.mark.parametrize("key", ["? db_url\n  ", r'"db\u005furl"'])
def test_kf197_rejects_complex_and_escaped_yaml_external_db_keys(tmp_path: Path, key: str):
    provider, usb, local_db, product_cfg, _ = _kf197_backup_fixture(
        tmp_path, create_db=False, product_text=None
    )
    external = tmp_path / "outside.db"
    for db, value in ((external, 25), (local_db, 11)):
        with closing(sqlite3.connect(db)) as con:
            con.execute("CREATE TABLE history (value INTEGER)")
            con.execute("INSERT INTO history VALUES (?)", (value,))
            con.commit()
    product_cfg.write_text(f"recorder:\n  {key}: sqlite:///{external}\n", encoding="utf-8")

    with pytest.raises(UpdaterV2Error, match="unsupported"):
        provider.measure_archive_size(KF197_TX)

    fd = os.open(usb, os.O_RDONLY | os.O_DIRECTORY)
    try:
        with pytest.raises(UpdaterV2Error, match="unsupported"):
            provider.create(fd, KF197_TX)
    finally:
        os.close(fd)
    assert list(usb.iterdir()) == []


@pytest.mark.parametrize(
    "bad_yaml",
    [
        'recorder:\n  "db_url": sqlite:////outside.db\n',
        "recorder:\n  'db_url': sqlite:////outside.db\n",
        "recorder: {db_url: sqlite:////outside.db}\n",
        "recorder: !include recorder.yaml\n",
        "homeassistant:\n  packages: !include_dir_named packages\n",
        OFFICIAL_BASE_HA_CONFIG_TEXT + "recorder: !include_dir_merge_named rec\n",
        OFFICIAL_BASE_HA_CONFIG_TEXT + "unknown_component: true\n",
        "default_config: | # block scalar\n  # hidden\n",
        "default_config: # inline comment not allowed\n",
        "---\n" + OFFICIAL_BASE_HA_CONFIG_TEXT,
    ],
)
def test_kf197_rejects_quoted_inline_include_unknown_and_noncanonical_configs(
    tmp_path: Path, bad_yaml: str
):
    provider, usb, _, _, _ = _kf197_backup_fixture(tmp_path, product_text=bad_yaml)
    with pytest.raises(UpdaterV2Error, match="unsupported"):
        provider.measure_archive_size(KF197_TX)
    fd = os.open(usb, os.O_RDONLY | os.O_DIRECTORY)
    try:
        with pytest.raises(UpdaterV2Error, match="unsupported"):
            provider.create(fd, KF197_TX)
    finally:
        os.close(fd)
    assert list(usb.iterdir()) == []


def test_kf197_rejects_missing_config_and_unknown_yaml_in_data_root(tmp_path: Path):
    provider, _, _, _, _ = _kf197_backup_fixture(tmp_path, product_text=None)
    with pytest.raises(UpdaterV2Error, match="ha_data_backup_config_unverified_unsupported"):
        provider.measure_archive_size(KF197_TX)

    provider2, _, _, _, _ = _kf197_backup_fixture(tmp_path / "case2")
    (provider2.ha_data_root / "recorder.yaml").write_text("db_url: sqlite:////x.db\n", encoding="utf-8")
    with pytest.raises(UpdaterV2Error, match="ha_data_backup_external_state_unsupported"):
        provider2.measure_archive_size(KF197_TX)


def test_kf197_missing_database_requires_independently_verifiable_fresh_install(tmp_path: Path):
    provider, _, _, _, _ = _kf197_backup_fixture(tmp_path / "no-db", create_db=False)
    with pytest.raises(UpdaterV2Error, match="ha_data_backup_database_missing_unsupported"):
        provider.measure_archive_size(KF197_TX)

    # Even with opt-in fresh flag, established HA .storage markers prove it is NOT fresh.
    onboarded, _, _, _, _ = _kf197_backup_fixture(
        tmp_path / "onboarded", create_db=False, allow_fresh_empty_database=True
    )
    (onboarded.ha_data_root / ".storage").mkdir()
    (onboarded.ha_data_root / ".storage" / "core.config_entries").write_text("{}", encoding="utf-8")
    with pytest.raises(UpdaterV2Error, match="ha_data_backup_database_missing_unsupported"):
        onboarded.measure_archive_size(KF197_TX)

    # Truly fresh empty install with opt-in basis succeeds.
    fresh, usb, _, _, _ = _kf197_backup_fixture(
        tmp_path / "fresh", create_db=False, allow_fresh_empty_database=True
    )
    size = fresh.measure_archive_size(KF197_TX)
    fd = os.open(usb, os.O_RDONLY | os.O_DIRECTORY)
    try:
        record = fresh.create(fd, KF197_TX)
        assert record.archive_size_bytes == size
        assert fresh.verify(fd, KF197_TX, record) == record
    finally:
        os.close(fd)


@pytest.mark.parametrize(
    "mount_kind",
    [
        "same_device_bind_on_db",
        "same_device_bind_on_subdir",
        "same_device_bind_on_root",
        "cross_device_submount",
    ],
)
def test_kf197_rejects_same_device_bind_mounts_and_cross_device_submounts(
    tmp_path: Path, mount_kind: str
):
    mountinfo = tmp_path / "mountinfo"
    provider, usb, db_path, _, _ = _kf197_backup_fixture(
        tmp_path, mountinfo_path=mountinfo
    )
    resolved_root = provider.ha_data_root.resolve(strict=True)
    dev = resolved_root.stat().st_dev
    same_maj_min = f"{os.major(dev)}:{os.minor(dev)}"
    lines = [
        f"20 1 {same_maj_min} / / rw,relatime - tmpfs tmpfs rw",
    ]
    if mount_kind == "same_device_bind_on_db":
        lines.append(
            f"91 20 {same_maj_min} /external/history.db {db_path.resolve()} rw,relatime - tmpfs tmpfs rw"
        )
    elif mount_kind == "same_device_bind_on_subdir":
        sub = resolved_root / ".storage"
        sub.mkdir()
        lines.append(
            f"92 20 {same_maj_min} /external/storage {sub} rw,relatime - tmpfs tmpfs rw"
        )
    elif mount_kind == "same_device_bind_on_root":
        lines.append(
            f"93 20 {same_maj_min} /other-ha-root {resolved_root} rw,relatime - tmpfs tmpfs rw"
        )
    else:
        sub = resolved_root / "extdb"
        sub.mkdir()
        lines.append(
            f"94 20 8:99 / {sub} rw,relatime - ext4 /dev/sdb99 rw"
        )
    mountinfo.write_text("\n".join(lines) + "\n", encoding="utf-8")

    with pytest.raises(UpdaterV2Error, match="ha_data_backup_external_state_unsupported"):
        provider.measure_archive_size(KF197_TX)
    fd = os.open(usb, os.O_RDONLY | os.O_DIRECTORY)
    try:
        with pytest.raises(UpdaterV2Error, match="ha_data_backup_external_state_unsupported"):
            provider.create(fd, KF197_TX)
    finally:
        os.close(fd)
    assert list(usb.iterdir()) == []


def test_kf197_container_mount_binding_proves_active_config_and_rejects_shadowing_db(tmp_path: Path):
    external_db = tmp_path / "outside.db"
    external_db.write_bytes(b"SQLite format 3\0" + b"\0" * 84)
    mounts_state: list[dict[str, object]] = []
    provider, usb, _, product_cfg, _ = _kf197_backup_fixture(
        tmp_path, container_mounts_provider=lambda: mounts_state
    )
    resolved_root = str(provider.ha_data_root.resolve(strict=True))
    resolved_cfg = str(product_cfg.resolve(strict=True))

    # Valid container mounts succeed.
    mounts_state[:] = [
        {"Destination": "/config", "Source": resolved_root, "Type": "bind", "RW": True},
        {"Destination": "/config/configuration.yaml", "Source": resolved_cfg, "Type": "bind", "RW": False},
    ]
    size = provider.measure_archive_size(KF197_TX)
    assert size > 0

    # Shadowing /config/home-assistant_v2.db inside container must fail closed.
    mounts_state.append(
        {"Destination": "/config/home-assistant_v2.db", "Source": str(external_db), "Type": "bind", "RW": True}
    )
    fd = os.open(usb, os.O_RDONLY | os.O_DIRECTORY)
    try:
        with pytest.raises(UpdaterV2Error, match="ha_data_backup_external_state_unsupported"):
            provider.create(fd, KF197_TX)
    finally:
        os.close(fd)


@pytest.mark.parametrize("drift_kind", ["config_to_monitoring", "config_to_external", "db_mutated"])
def test_kf197_detects_drift_between_measure_and_create(tmp_path: Path, drift_kind: str):
    provider, usb, db_path, product_cfg, _ = _kf197_backup_fixture(tmp_path)
    assert provider.measure_archive_size(KF197_TX) > 0

    if drift_kind == "config_to_monitoring":
        product_cfg.write_text(OFFICIAL_MONITORING_HA_CONFIG_TEXT, encoding="utf-8")
        expected = "ha_data_backup_source_drift"
    elif drift_kind == "config_to_external":
        product_cfg.write_text("recorder:\n  db_url: sqlite:////outside.db\n", encoding="utf-8")
        expected = "ha_data_backup_external_state_unsupported"
    else:
        with closing(sqlite3.connect(db_path)) as con:
            con.execute("INSERT INTO states VALUES (3, 1, 1900000120.0, '23.0')")
            con.commit()
        expected = "ha_data_backup_source_drift"

    fd = os.open(usb, os.O_RDONLY | os.O_DIRECTORY)
    try:
        with pytest.raises(UpdaterV2Error, match=expected):
            provider.create(fd, KF197_TX)
    finally:
        os.close(fd)
    assert list(usb.iterdir()) == []


@pytest.mark.parametrize("profile", ["base", "monitoring"])
def test_kf197_base_and_monitoring_configs_restore_verified_history_and_wal(
    tmp_path: Path, profile: str
):
    monitoring = OFFICIAL_MONITORING_HA_CONFIG_TEXT if profile == "monitoring" else None
    product = (
        "# Benign full-line comment (# db_url: sqlite:////ignored.db)\n"
        + OFFICIAL_BASE_HA_CONFIG_TEXT
    )
    provider, usb, db_path, _, _ = _kf197_backup_fixture(
        tmp_path,
        product_text=product,
        monitoring_text=monitoring,
        create_db=False,
    )
    # Docker creates an empty 0-byte mountpoint stub at /config/configuration.yaml.
    (provider.ha_data_root / "configuration.yaml").write_bytes(b"")

    # Create WAL database with committed history rows across a time range and an
    # uncommitted row that must NOT appear after restore.
    subprocess.run(
        [
            sys.executable,
            "-c",
            """
import os, sqlite3, sys
con = sqlite3.connect(sys.argv[1])
con.execute("PRAGMA journal_mode=WAL")
con.execute("PRAGMA wal_autocheckpoint=0")
con.executescript('''
    CREATE TABLE states_meta (metadata_id INTEGER PRIMARY KEY, entity_id TEXT NOT NULL);
    CREATE TABLE states (
        state_id INTEGER PRIMARY KEY,
        metadata_id INTEGER NOT NULL,
        last_updated_ts REAL NOT NULL,
        state TEXT NOT NULL
    );
    INSERT INTO states_meta VALUES (1, 'sensor.greenhouse_temp');
    INSERT INTO states VALUES (1, 1, 1900000001.0, '21.4');
    INSERT INTO states VALUES (2, 1, 1900000301.5, '22.8');
''')
con.commit()
con.execute("INSERT INTO states VALUES (3, 1, 1900000999.0, '99.9')")
os._exit(0)
""",
            str(db_path),
        ],
        check=True,
    )
    wal_path = db_path.with_name(db_path.name + "-wal")
    assert wal_path.stat().st_size > 0
    original_snapshot = (db_path.read_bytes(), wal_path.read_bytes())

    size = provider.measure_archive_size(KF197_TX)
    fd = os.open(usb, os.O_RDONLY | os.O_DIRECTORY)
    try:
        record = provider.create(fd, KF197_TX)
        assert record.archive_size_bytes == size
        assert record.complete_production_config is True
        assert record.unsupported_external_state is False
        assert provider.verify(fd, KF197_TX, record) == record

        stage = tmp_path / "isolated-restore"
        provider.restore_to_stage(fd, KF197_TX, record, stage)
    finally:
        os.close(fd)

    # Original DB & WAL were never mutated.
    assert (db_path.read_bytes(), wal_path.read_bytes()) == original_snapshot

    # Isolated restored DB passes PRAGMA integrity_check and preserves history & time range.
    with closing(sqlite3.connect(stage / HA_DATABASE_NAME)) as restored:
        assert restored.execute("PRAGMA integrity_check").fetchall() == [("ok",)]
        rows = restored.execute(
            "SELECT m.entity_id, s.last_updated_ts, s.state "
            "FROM states AS s JOIN states_meta AS m ON m.metadata_id = s.metadata_id "
            "ORDER BY s.state_id"
        ).fetchall()
        assert rows == [
            ("sensor.greenhouse_temp", 1900000001.0, "21.4"),
            ("sensor.greenhouse_temp", 1900000301.5, "22.8"),
        ]
        min_ts, max_ts = restored.execute(
            "SELECT MIN(last_updated_ts), MAX(last_updated_ts) FROM states"
        ).fetchone()
        assert (min_ts, max_ts) == (1900000001.0, 1900000301.5)


class _SimulatedCut(BaseException):
    pass


@pytest.mark.parametrize("cutpoint", ["measure", "create", "verify", "restore"])
def test_kf197_four_cutpoint_interruptions_preserve_original_db_and_verified_backup(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, cutpoint: str
):
    provider, prev_usb, db_path, _, _ = _kf197_backup_fixture(tmp_path)
    original_db_bytes = db_path.read_bytes()

    # First produce an already-verified backup (representing the prior recoverable copy).
    prev_size = provider.measure_archive_size(KF197_PREV_TX)
    prev_fd = os.open(prev_usb, os.O_RDONLY | os.O_DIRECTORY)
    try:
        prev_record = provider.create(prev_fd, KF197_PREV_TX)
        assert prev_record.archive_size_bytes == prev_size
        assert provider.verify(prev_fd, KF197_PREV_TX, prev_record) == prev_record
        prev_archive_bytes = (prev_usb / BACKUP_ARCHIVE_NAME).read_bytes()
        prev_meta_bytes = (prev_usb / BACKUP_METADATA_NAME).read_bytes()

        next_usb = tmp_path / "usb-next"
        next_usb.mkdir(mode=0o700)
        next_fd = os.open(next_usb, os.O_RDONLY | os.O_DIRECTORY)
        try:
            if cutpoint == "measure":
                def cut_measure(*_args, **_kwargs):
                    raise _SimulatedCut("cut during measure")

                monkeypatch.setattr(provider, "_keys", cut_measure)
                with pytest.raises(_SimulatedCut):
                    provider.measure_archive_size(KF197_TX)
            elif cutpoint == "create":
                assert provider.measure_archive_size(KF197_TX) > 0
                real_manifest = provider._manifest

                def cut_create(*args, **kwargs):
                    real_manifest(*args, **kwargs)
                    raise _SimulatedCut("cut during create")

                monkeypatch.setattr(provider, "_manifest", cut_create)
                with pytest.raises(_SimulatedCut):
                    provider.create(next_fd, KF197_TX)
                # Partial uncommitted archive is cleaned up and no metadata was written.
                assert not (next_usb / BACKUP_ARCHIVE_NAME).exists()
                assert not (next_usb / BACKUP_METADATA_NAME).exists()
            elif cutpoint == "verify":
                def cut_verify(*_args, **_kwargs):
                    raise _SimulatedCut("cut during verify")

                monkeypatch.setattr(provider, "_manifest", cut_verify)
                with pytest.raises(_SimulatedCut):
                    provider.verify(prev_fd, KF197_PREV_TX, prev_record)
            else:
                real_verify_sqlite = provider._verify_sqlite

                def cut_restore(data_root: Path):
                    real_verify_sqlite(data_root)
                    raise _SimulatedCut("cut during restore")

                monkeypatch.setattr(provider, "_verify_sqlite", cut_restore)
                with pytest.raises(_SimulatedCut):
                    provider.restore_to_stage(
                        prev_fd, KF197_PREV_TX, prev_record, tmp_path / "partial-stage"
                    )
        finally:
            os.close(next_fd)

        monkeypatch.undo()

        # Original DB remains byte-identical, integrity-clean, and readable.
        assert db_path.read_bytes() == original_db_bytes
        with closing(sqlite3.connect(db_path)) as con:
            assert con.execute("PRAGMA integrity_check").fetchall() == [("ok",)]
            assert con.execute("SELECT state_id, state FROM states ORDER BY state_id").fetchall() == [
                (1, "21.4"),
                (2, "22.1"),
            ]

        # Previously verified backup remains byte-identical, verifiable, and restorable.
        assert (prev_usb / BACKUP_ARCHIVE_NAME).read_bytes() == prev_archive_bytes
        assert (prev_usb / BACKUP_METADATA_NAME).read_bytes() == prev_meta_bytes
        assert provider.verify(prev_fd, KF197_PREV_TX, prev_record) == prev_record
        restored_dir = tmp_path / f"verified-restore-{cutpoint}"
        provider.restore_to_stage(prev_fd, KF197_PREV_TX, prev_record, restored_dir)
        with closing(sqlite3.connect(restored_dir / HA_DATABASE_NAME)) as restored:
            assert restored.execute("PRAGMA integrity_check").fetchall() == [("ok",)]
            assert restored.execute("SELECT state_id, state FROM states ORDER BY state_id").fetchall() == [
                (1, "21.4"),
                (2, "22.1"),
            ]
    finally:
        os.close(prev_fd)


def test_kf197_manifest_rejects_archive_missing_database_member(tmp_path: Path):
    provider, usb, db_path, _, _ = _kf197_backup_fixture(tmp_path)
    fd = os.open(usb, os.O_RDONLY | os.O_DIRECTORY)
    try:
        provider.create(fd, KF197_TX)
        passphrase, _ = provider._keys(KF197_TX)
        with (usb / BACKUP_ARCHIVE_NAME).open("rb") as archive:
            with pytest.raises(UpdaterV2Error, match="ha_data_backup_database_member_missing"):
                provider._manifest(
                    archive,
                    passphrase,
                    required_members={f"./{HA_DATABASE_NAME}": db_path.stat().st_size + 1},
                )
            with pytest.raises(UpdaterV2Error, match="ha_data_backup_database_member_missing"):
                provider._manifest(
                    archive,
                    passphrase,
                    required_members={"./missing-history.db": 100},
                )
    finally:
        os.close(fd)


def _kf197_product_runtime_fixture(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    *,
    profile: str = "base",
    create_db: bool = True,
):
    tmp_path.mkdir(mode=0o700, parents=True, exist_ok=True)
    state_root = tmp_path / "state"
    usb_root = tmp_path / "usb"
    ha_root = tmp_path / "ha-data"
    bootstrap_dir = tmp_path / "custom_components" / "n3w_mqtt_bootstrap"
    monitoring_dir = tmp_path / "custom_components" / "n3w_ota_monitoring"
    for directory in (state_root, usb_root, ha_root, bootstrap_dir, monitoring_dir):
        directory.mkdir(mode=0o700, parents=True, exist_ok=True)

    key_dir = tmp_path / "identity"
    key_dir.mkdir(mode=0o700, exist_ok=True)
    key_path = key_dir / "system-root.key"
    key_path.write_bytes(os.urandom(32))
    key_path.chmod(0o600)

    product_cfg = tmp_path / "homeassistant-configuration.yaml"
    product_cfg.write_text(OFFICIAL_BASE_HA_CONFIG_TEXT, encoding="utf-8")
    monitoring_cfg = tmp_path / "ha-ota-monitoring.configuration.yaml"
    if profile == "monitoring":
        monitoring_cfg.write_text(OFFICIAL_MONITORING_HA_CONFIG_TEXT, encoding="utf-8")

    # Docker creates an empty 0-byte mountpoint stub at /config/configuration.yaml.
    (ha_root / "configuration.yaml").write_bytes(b"")

    db_path = ha_root / HA_DATABASE_NAME
    if create_db:
        with closing(sqlite3.connect(db_path)) as con:
            con.executescript(
                """
                CREATE TABLE states_meta (metadata_id INTEGER PRIMARY KEY, entity_id TEXT NOT NULL);
                CREATE TABLE states (
                    state_id INTEGER PRIMARY KEY,
                    metadata_id INTEGER NOT NULL,
                    last_updated_ts REAL NOT NULL,
                    state TEXT NOT NULL
                );
                INSERT INTO states_meta VALUES (1, 'sensor.greenhouse_temp');
                INSERT INTO states VALUES (1, 1, 1900000010.0, '21.5');
                INSERT INTO states VALUES (2, 1, 1900000070.0, '22.3');
                """
            )
            con.commit()

    usb_uuid = "11111111-2222-4333-8444-555555555555"
    container_id = "c" * 64
    active_cfg = monitoring_cfg if profile == "monitoring" else product_cfg
    mounts_state: list[dict[str, object]] = [
        {"Destination": "/config", "Source": str(ha_root), "Type": "bind", "RW": True},
        {"Destination": "/config/configuration.yaml", "Source": str(active_cfg), "Type": "bind", "RW": False},
        {
            "Destination": "/config/custom_components/n3w_mqtt_bootstrap",
            "Source": str(bootstrap_dir),
            "Type": "bind",
            "RW": False,
        },
        {
            "Destination": "/run/n3w/ha-mqtt-bootstrap.json",
            "Source": str(tmp_path / "mqtt-bootstrap.json"),
            "Type": "bind",
            "RW": False,
        },
    ]
    if profile == "monitoring":
        mounts_state.append(
            {
                "Destination": "/config/custom_components/n3w_ota_monitoring",
                "Source": str(monitoring_dir),
                "Type": "bind",
                "RW": False,
            }
        )

    docker_state: dict[str, object] = {
        "ps_rc": 0,
        "container_ids": [container_id],
        "inspect_raw": None,
        "commands": [],
    }

    expected_ps_argv = (
        "docker",
        "ps",
        "-aq",
        "--no-trunc",
        "--filter",
        f"label=com.docker.compose.project={PROJECT}",
        "--filter",
        "label=com.docker.compose.service=homeassistant",
    )

    def fake_run(argv, *, timeout=60, check=True):
        docker_state["commands"].append(tuple(argv))
        if argv == (
            "findmnt",
            "--list",
            "--json",
            "--source",
            f"UUID={usb_uuid}",
            "--output",
            "TARGET",
        ):
            return SimpleNamespace(
                returncode=0,
                stdout=json.dumps({"filesystems": [{"target": str(usb_root)}]}).encode("utf-8"),
                stderr=b"",
            )
        if tuple(argv) == expected_ps_argv:
            rc = docker_state["ps_rc"]
            stdout = ("\n".join(docker_state["container_ids"]) + "\n").encode("utf-8") if docker_state["container_ids"] else b""
            if check and rc:
                raise UpdaterError("command_failed:docker:ps")
            return SimpleNamespace(returncode=rc, stdout=stdout, stderr=b"")
        if tuple(argv[:4]) == ("docker", "inspect", "--format", "{{json .Mounts}}"):
            assert argv[4] == container_id
            raw = docker_state["inspect_raw"]
            if raw is None:
                raw = json.dumps(mounts_state).encode("utf-8")
            return SimpleNamespace(returncode=0, stdout=raw, stderr=b"")
        raise AssertionError(f"unexpected command: {argv!r}")

    runtime = LocalHaPredecessorRuntime()
    runtime.ha_data_root = ha_root
    runtime.ha_system_root_key = key_path
    runtime.ha_product_config = product_cfg
    runtime.ha_extra_configs = (monitoring_cfg,)
    monkeypatch.setattr(runtime, "_run", fake_run)

    store = HaUsbStateStore(state_root)
    document = {"usb_filesystem_uuid": usb_uuid}
    mounted = runtime.mounted_recovery_provider(store, document, require_original=True)
    return (
        runtime,
        mounted,
        usb_root,
        db_path,
        product_cfg,
        monitoring_cfg,
        mounts_state,
        docker_state,
    )


@pytest.mark.parametrize("profile", ["base", "monitoring"])
def test_kf197_product_mounted_recovery_provider_base_and_monitoring_roundtrip(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, profile: str
):
    (
        _runtime,
        mounted,
        usb_root,
        db_path,
        _product_cfg,
        _monitoring_cfg,
        _mounts_state,
        docker_state,
    ) = _kf197_product_runtime_fixture(tmp_path, monkeypatch, profile=profile)
    assert mounted.mountpoint == usb_root
    assert mounted.backup.require_container_mounts is True
    assert mounted.backup.container_mounts_provider is not None

    size = mounted.backup.measure_archive_size(KF197_TX)
    assert size > 0
    ps_after_measure = sum(1 for cmd in docker_state["commands"] if cmd[:2] == ("docker", "ps"))
    inspect_after_measure = sum(1 for cmd in docker_state["commands"] if cmd[:2] == ("docker", "inspect"))
    assert ps_after_measure >= 2
    assert inspect_after_measure >= 2

    fd = os.open(usb_root, os.O_RDONLY | os.O_DIRECTORY)
    try:
        record = mounted.backup.create(fd, KF197_TX)
        assert record.archive_size_bytes == size
        assert record.complete_production_config is True
        assert record.unsupported_external_state is False
        assert sum(1 for cmd in docker_state["commands"] if cmd[:2] == ("docker", "ps")) > ps_after_measure
        assert sum(1 for cmd in docker_state["commands"] if cmd[:2] == ("docker", "inspect")) > inspect_after_measure

        assert mounted.backup.verify(fd, KF197_TX, record) == record
        stage = tmp_path / "product-restore"
        mounted.backup.restore_to_stage(fd, KF197_TX, record, stage)
    finally:
        os.close(fd)

    with closing(sqlite3.connect(stage / HA_DATABASE_NAME)) as restored:
        assert restored.execute("PRAGMA integrity_check").fetchall() == [("ok",)]
        assert restored.execute(
            "SELECT state_id, last_updated_ts, state FROM states ORDER BY state_id"
        ).fetchall() == [
            (1, 1900000010.0, "21.5"),
            (2, 1900000070.0, "22.3"),
        ]
    assert (stage / HA_DATABASE_NAME).stat().st_size == db_path.stat().st_size


@pytest.mark.parametrize(
    "fault",
    [
        "shadowed_db_mount",
        "config_root_mismatch",
        "unverified_config_mount",
        "missing_config_mount_with_empty_stub",
        "volume_mount_at_config",
        "duplicate_config_submount",
        "noncanonical_dest_path",
        "container_missing",
        "container_ambiguous",
        "docker_ps_failed",
        "docker_inspect_corrupt",
        "mount_provider_cleared",
    ],
)
def test_kf197_product_mounted_recovery_provider_fails_closed_on_mount_violations(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, fault: str
):
    (
        _runtime,
        mounted,
        usb_root,
        _db_path,
        product_cfg,
        _monitoring_cfg,
        mounts_state,
        docker_state,
    ) = _kf197_product_runtime_fixture(tmp_path, monkeypatch, profile="base")

    if fault == "shadowed_db_mount":
        external_db = tmp_path / "external-recorder.db"
        external_db.write_bytes(b"SQLite format 3\0" + b"\0" * 84)
        mounts_state.append(
            {
                "Destination": "/config/home-assistant_v2.db",
                "Source": str(external_db),
                "Type": "bind",
                "RW": True,
            }
        )
    elif fault == "config_root_mismatch":
        other_root = tmp_path / "other-ha-data"
        other_root.mkdir(mode=0o700)
        mounts_state[0]["Source"] = str(other_root)
    elif fault == "unverified_config_mount":
        evil_cfg = tmp_path / "evil-configuration.yaml"
        evil_cfg.write_text("recorder:\n  db_url: sqlite:////outside.db\n", encoding="utf-8")
        mounts_state[1]["Source"] = str(evil_cfg)
    elif fault == "missing_config_mount_with_empty_stub":
        mounts_state[:] = [m for m in mounts_state if m["Destination"] != "/config/configuration.yaml"]
    elif fault == "volume_mount_at_config":
        mounts_state[0]["Type"] = "volume"
    elif fault == "duplicate_config_submount":
        mounts_state.append(
            {
                "Destination": "/config/configuration.yaml",
                "Source": str(product_cfg),
                "Type": "bind",
                "RW": False,
            }
        )
    elif fault == "noncanonical_dest_path":
        mounts_state[1]["Destination"] = "/config//configuration.yaml"
    elif fault == "container_missing":
        docker_state["container_ids"] = []
    elif fault == "container_ambiguous":
        docker_state["container_ids"] = ["c" * 64, "d" * 64]
    elif fault == "docker_ps_failed":
        docker_state["ps_rc"] = 1
    elif fault == "docker_inspect_corrupt":
        docker_state["inspect_raw"] = b"{not-a-mount-list}"
    elif fault == "mount_provider_cleared":
        mounted.backup.container_mounts_provider = None

    with pytest.raises(UpdaterV2Error, match="unsupported"):
        mounted.backup.measure_archive_size(KF197_TX)

    fd = os.open(usb_root, os.O_RDONLY | os.O_DIRECTORY)
    try:
        with pytest.raises(UpdaterV2Error, match="unsupported"):
            mounted.backup.create(fd, KF197_TX)
    finally:
        os.close(fd)
    assert list(usb_root.iterdir()) == []


@pytest.mark.parametrize("drift_kind", ["drift_to_monitoring_config", "drift_to_shadowed_db"])
def test_kf197_product_mounted_recovery_provider_detects_mount_drift_between_measure_and_create(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, drift_kind: str
):
    (
        _runtime,
        mounted,
        usb_root,
        _db_path,
        _product_cfg,
        monitoring_cfg,
        mounts_state,
        _docker_state,
    ) = _kf197_product_runtime_fixture(tmp_path, monkeypatch, profile="base")
    monitoring_cfg.write_text(OFFICIAL_MONITORING_HA_CONFIG_TEXT, encoding="utf-8")

    assert mounted.backup.measure_archive_size(KF197_TX) > 0

    if drift_kind == "drift_to_monitoring_config":
        mounts_state[1]["Source"] = str(monitoring_cfg)
        expected = "ha_data_backup_source_drift"
    else:
        external_db = tmp_path / "external-drift.db"
        external_db.write_bytes(b"SQLite format 3\0" + b"\0" * 84)
        mounts_state.append(
            {
                "Destination": "/config/home-assistant_v2.db",
                "Source": str(external_db),
                "Type": "bind",
                "RW": True,
            }
        )
        expected = "ha_data_backup_external_state_unsupported"

    fd = os.open(usb_root, os.O_RDONLY | os.O_DIRECTORY)
    try:
        with pytest.raises(UpdaterV2Error, match=expected):
            mounted.backup.create(fd, KF197_TX)
    finally:
        os.close(fd)
    assert list(usb_root.iterdir()) == []


def test_kf197_product_mounted_recovery_provider_refuses_missing_db(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    (
        _runtime,
        mounted,
        usb_root,
        _db_path,
        _product_cfg,
        _monitoring_cfg,
        _mounts_state,
        _docker_state,
    ) = _kf197_product_runtime_fixture(tmp_path, monkeypatch, profile="base", create_db=False)

    with pytest.raises(UpdaterV2Error, match="ha_data_backup_database_missing_unsupported"):
        mounted.backup.measure_archive_size(KF197_TX)

    fd = os.open(usb_root, os.O_RDONLY | os.O_DIRECTORY)
    try:
        with pytest.raises(UpdaterV2Error, match="ha_data_backup_database_missing_unsupported"):
            mounted.backup.create(fd, KF197_TX)
    finally:
        os.close(fd)
    assert list(usb_root.iterdir()) == []


def test_kf197_default_blueprints_are_not_configuration_entry_points(tmp_path):
    provider, *_ = _kf197_backup_fixture(tmp_path)
    root = provider.ha_data_root
    for name in (
        "automation/homeassistant/motion_light.yaml",
        "automation/homeassistant/notify_leaving_zone.yaml",
        "script/homeassistant/confirmable_notification.yaml",
        "script/homeassistant/extra.yaml",
        "automation/custom/sample.yaml",
        "imported.yml",
    ):
        path = root / "blueprints" / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("blueprint: {}\n")
    assert provider.measure_archive_size(KF197_TX) > 0
    for name in ("extra.yaml", "packages/extra.yml", "blueprints-old/extra.yaml"):
        unexpected = root / name
        unexpected.parent.mkdir(exist_ok=True)
        unexpected.write_text("blueprint: {}\n")
        with pytest.raises(UpdaterV2Error, match="ha_data_backup_external_state_unsupported"):
            provider.measure_archive_size(KF197_TX)
        unexpected.unlink()


@pytest.mark.parametrize("kind", ["symlink", "hardlink", "oversize"])
def test_kf197_default_blueprint_must_be_regular_and_bounded(tmp_path, kind):
    provider, *_ = _kf197_backup_fixture(tmp_path)
    path = provider.ha_data_root / "blueprints/automation/homeassistant/motion_light.yaml"
    path.parent.mkdir(parents=True)
    target = provider.ha_data_root / "source"
    target.write_text("blueprint: {}\n")
    if kind == "symlink":
        path.symlink_to(target)
    elif kind == "hardlink":
        path.hardlink_to(target)
    else:
        path.write_bytes(b"x" * 16_385)
    with pytest.raises(UpdaterV2Error, match="ha_data_backup_external_state_unsupported"):
        provider.measure_archive_size(KF197_TX)
