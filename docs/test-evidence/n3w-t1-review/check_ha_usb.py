"""T1-07 offline review. Only synthetic device observations and temporary files."""

import os
import sqlite3
import subprocess
import sys
from contextlib import contextmanager
from types import SimpleNamespace

import n3w_t1_core_updater_ha_backup as backup
import n3w_t1_core_updater_ha_eject as eject
import n3w_t1_core_updater_ha_mounted_media as media
import pytest
import test_n3w_t1_core_updater_ha_ipc as ipc
import test_n3w_t1_core_updater_ha_usb_r2 as r2
from n3w_t1_core_updater_v2_common import UpdaterV2Error

TX = "4" * 64


@pytest.fixture
def lab(tmp_path):
    for name in ("work", "usb", "config"):
        (tmp_path / name).mkdir(mode=0o700)
    key = tmp_path / "fixture"
    key.write_bytes(os.urandom(32))
    key.chmod(0o600)
    provider = backup.ProtectedHaDataBackup(
        work_root=tmp_path / "work",
        ha_data_root=tmp_path / "config",
        system_root_key=key,
        product_config=tmp_path / "product.yaml",
    )
    fd = os.open(tmp_path / "usb", os.O_RDONLY | os.O_DIRECTORY)
    try:
        yield provider, fd
    finally:
        os.close(fd)


def test_wal_roundtrip(lab, tmp_path):
    provider, fd = lab
    db = provider.ha_data_root / backup.HA_DATABASE_NAME
    subprocess.run(
        [
            sys.executable,
            "-c",
            """
import os,sys,sqlite3
db=sqlite3.connect(sys.argv[1])
db.execute("pragma journal_mode=wal")
db.execute("pragma wal_autocheckpoint=0")
db.execute("create table history(value real)")
db.execute("insert into history values (26.5)")
db.commit()
db.execute("insert into history values (99)")
os._exit(0)
""",
            str(db),
        ],
        check=True,
    )
    assert db.with_name(db.name + "-wal").stat().st_size > 0
    registry = provider.ha_data_root / ".storage" / "lab.json"
    registry.parent.mkdir()
    registry.write_text('{"name":"温室 A"}')
    registry.chmod(0o600)
    size = provider.measure_archive_size(TX)
    record = provider.create(fd, TX)
    assert record.archive_size_bytes == size
    assert provider.verify(fd, TX, record) == record
    stage = tmp_path / "restored"
    registry.write_text("{}")
    provider.restore_to_stage(fd, TX, record, stage)
    restored = stage / ".storage" / "lab.json"
    assert (
        restored.read_text() == '{"name":"温室 A"}'
        and restored.stat().st_mode & 0o777 == 0o600
    )
    with sqlite3.connect(stage / db.name) as conn:
        assert conn.execute("pragma integrity_check").fetchall() == [("ok",)]
        assert conn.execute("select * from history").fetchall() == [(26.5,)]
    with pytest.raises(UpdaterV2Error):
        provider.restore_to_stage(fd, "5" * 64, record, tmp_path / "wrong")
    assert not (tmp_path / "wrong").exists()


@pytest.mark.parametrize("style", ["plain", "quoted", "inline"])
def test_external_recorder(lab, tmp_path, style):
    provider, fd = lab
    external = tmp_path / "history.db"
    with sqlite3.connect(external) as db:
        db.execute("create table history(value real)")
        db.execute("insert into history values (25)")
    url = "sqlite:///" + str(external)
    yaml = {
        "plain": f"recorder:\n  db_url: {url}\n",
        "quoted": f'recorder:\n  "db_url": {url}\n',
        "inline": f'recorder: {{db_url: "{url}"}}\n',
    }[style]
    provider.product_config.write_text(yaml)
    subprocess.run(
        [
            os.environ["HA_PYTHON"],
            "-I",
            "-c",
            """
import sys
from homeassistant.components.recorder import CONFIG_SCHEMA
from homeassistant.util.yaml import parse_yaml
assert CONFIG_SCHEMA(parse_yaml(sys.argv[1]))["recorder"]["db_url"] == sys.argv[2]
""",
            yaml,
            url,
        ],
        check=True,
    )
    # A prior default database may still exist after a recorder location change.
    with sqlite3.connect(provider.ha_data_root / backup.HA_DATABASE_NAME) as old:
        old.execute("create table history(value real)")
        old.execute("insert into history values (11)")
    try:
        provider.measure_archive_size(TX)
        record = provider.create(fd, TX)
    except UpdaterV2Error as exc:
        assert "external_state_unsupported" in str(exc)
        return
    stage = tmp_path / "restore"
    provider.restore_to_stage(fd, TX, record, stage)
    with sqlite3.connect(stage / backup.HA_DATABASE_NAME) as restored:
        assert restored.execute("select value from history").fetchall() == [(11,)]
    assert not (stage / external.name).exists()
    print(style, record.complete_production_config, record.unsupported_external_state)
    assert not record.complete_production_config or record.unsupported_external_state


@pytest.mark.parametrize("free", [2, 3, 4])
def test_block_rounding(tmp_path, monkeypatch, free):
    class SourceOpened(Exception):
        pass

    @contextmanager
    def source():
        raise SourceOpened
        yield

    fd = os.open(tmp_path, os.O_RDONLY | os.O_DIRECTORY)
    events = []
    monkeypatch.setattr(
        media.os, "fstatvfs", lambda _: SimpleNamespace(f_frsize=4096, f_bavail=free)
    )
    try:
        with pytest.raises(SourceOpened if free >= 3 else UpdaterV2Error):
            media._prepare_archive(
                fd,
                "target",
                "fixture",
                source,
                expected_size=4097,
                capacity_admit=lambda *a: events.append(a),
            )
    finally:
        os.close(fd)
    assert events == [("target_archive", 12288, 4096 * free, free >= 3)]


@pytest.mark.parametrize("accepted", [False, True])
def test_resume(tmp_path, accepted):
    tx, *_ = r2.drive_to_u8(tmp_path)
    tx = r2.claim_live_authorization(tx, r2.AUTHORIZATION_ID)
    if accepted:
        tx = r2.record_target_accepted(
            r2.record_target_started(r2.record_predecessor_capacity_released(tx))
        )
    store = r2.HaUsbStateStore(tmp_path / "journal")
    store.write(tx)
    before = store.path.read_bytes()
    for uuid in [None, r2.OTHER_UUID, r2.USB_UUID]:
        recovered = r2.HaUsbStateStore(store.root).read()

        def classify(uuid=uuid, recovered=recovered):
            return r2.classify_power_loss_reentry(
                recovered,
                usb_present=uuid is not None,
                observed_usb_filesystem_uuid=uuid,
            )

        if uuid is None:
            assert classify() == "RECOVERY_MEDIA_REQUIRED"
        elif uuid == r2.OTHER_UUID:
            with pytest.raises(UpdaterV2Error):
                classify()
        else:
            assert classify() == (
                "FORWARD_COMMIT_ELIGIBLE" if accepted else "ROLLBACK_REQUIRED"
            )
        assert store.path.read_bytes() == before


def test_receipt_write_interruption(tmp_path, monkeypatch):
    executor, _, store = ipc._executor(tmp_path)
    ready = ipc._ready_ha(executor, store)
    terminal = ipc.record_pre_cutover_failure_terminal(
        {**ready, "failure_code": "ha_usb_install_revalidation_failed"}
    )
    store.write(terminal)
    v2 = eject.V2StateStore(store.root)
    block = tmp_path / "block"
    domain = tmp_path / "usb"
    attachment = eject.Attachment("fixture", "8:16", 123, block, domain, "part", "8:17")
    monkeypatch.setattr(eject, "_SYS_BLOCK", block)
    monkeypatch.setattr(eject, "_SYS_DEVICES", tmp_path)
    monkeypatch.setattr(
        eject, "_boot_id", lambda: "11111111-2222-3333-4444-555555555555"
    )
    monkeypatch.setattr(eject, "_bound_attachment", lambda *_: attachment)
    released = []
    monkeypatch.setattr(eject, "_release_attachment", lambda *_: released.append(True))
    monkeypatch.setattr(eject, "observe_bound_usb_presence", lambda *_: "NOT_OBSERVED")

    def interrupt(*_):
        raise KeyboardInterrupt

    monkeypatch.setattr(eject.HaUsbStateStore, "write", interrupt)
    with pytest.raises(KeyboardInterrupt):
        eject.eject_bound_disk(
            v2, terminal["transaction_id_sha256"], eject.EJECT_CONFIRMATION
        )
    assert released == [True] and store.read() == terminal
    assert (
        eject.read_eject_state(eject.V2StateStore(store.root)) == "EJECT_NOT_VERIFIED"
    )


@pytest.mark.parametrize("prior", [30, 31])
def test_capacity_completion_at_limit(tmp_path, prior):
    import n3w_t1_core_updater_ha_usb_state as state
    import test_n3w_t1_ota_v1_3_dynamic_usb_capacity as cap

    tx = state.new_transaction(
        current_image_ref="local/n3w-homeassistant:2026.10.0-test",
        current_image_identity={"test": "predecessor"},
        target_manifest_identity={"release_identity": "homeassistant-test"},
        target_image_ref="local/n3w-homeassistant:2026.10.4-test",
        target_archive_sha256="a" * 64,
        target_archive_size=100,
    )
    floor = cap.USB_MEASURED_USABLE_CAPACITY_MIN_BYTES
    report = cap.UsbCapacityReport(
        measured_usable_bytes=floor,
        required_bytes=100,
        measured_floor_bytes=floor,
        measured_floor_pass=True,
        transaction_formula_pass=True,
        capacity_pass=True,
    )
    tx = cap.start_target_preparation(
        cap.record_existing_media_bound(
            cap.request_prepare(tx), filesystem_uuid=r2.USB_UUID, capacity_report=report
        )
    )
    args = {"operation": "target_archive", "required_bytes": 120}
    for _ in range(prior):
        tx = state.record_usb_capacity_event(
            tx, **args, available_bytes_before=100, capacity_pass=False
        )
    args.update(available_bytes_before=200, capacity_pass=True)
    store = state.HaUsbStateStore(tmp_path / "state")
    store.write(state.record_usb_capacity_event(tx, **args))
    reopened = state.HaUsbStateStore(store.root).read()
    assert len(reopened["usb_capacity_events"]) == prior + 1
    completed = state.record_usb_capacity_event(
        reopened, **args, actual_written_bytes=100, available_bytes_after=100
    )
    assert len(completed["usb_capacity_events"]) == prior + 1
    assert completed["usb_capacity_events"][-1]["actual_written_bytes"] == 100
