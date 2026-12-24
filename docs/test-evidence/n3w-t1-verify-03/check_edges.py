"""[GPT] VERIFY-03. Temporary synthetic data, no device access."""
import json
import os
import sqlite3
import subprocess
import sys
from pathlib import Path
from unittest.mock import Mock

import pytest
import check_manager as m
import check_ha_usb as usb
from check_ha_usb import lab
import test_t1_ota_manager as ctrl
import n3w_t1_core_updater_ha_usb_state as ledger
from greenhouse_manager.runtime.ha_update import HomeAssistantUpdateSurface
from greenhouse_manager.runtime.replay_registry import ReplayRegistryUnavailable


@pytest.mark.parametrize("rc",[4,15])
def test_loss(tmp_path,caplog,rc):
    path=tmp_path/"reg.db"
    with m.RegistrationRegistry(path) as reg, m.ReplayRegistry(tmp_path/"seen") as replay:
        m.register(reg)
        svc=m.service(path,reg,replay)
        svc.client.publish.return_value=Mock(rc=rc)
        svc._on_message(svc.client,None,m.sample(1))
        assert any("MQTT publish failed" in r.message and "/telemetry" in r.message for r in caplog.records)
        svc.client.publish.reset_mock()
        svc.client.publish.return_value=Mock(rc=0)
        for seq in (1,2,1,2):
            svc._on_message(svc.client,None,m.sample(seq))
        assert [json.loads(c.kwargs["payload"])["seq"] for c in svc.client.publish.call_args_list
                if c.args[0].endswith("/telemetry")]==[2]


def canonical(replay):
    return m.N3wCanonicalIngressCoordinator(replay_registry=replay,ingress_allowed=lambda _:True)


def post(c,seq,boot=m.BOOT):
    return c.process(node_id=m.NODE_ID,boot_id=boot,seq=seq,source="relay" if seq%2 else "direct",
                     gateway_id="gtw" if seq%2 else None,now=m.NOW).status


def rows(db):
    with sqlite3.connect(db) as con:
        return [x[0] for x in con.execute("select seq from n3w_replay_seen order by seq")]


def test_cursor_restart(tmp_path):
    db=tmp_path/"seen"
    with m.ReplayRegistry(db) as replay:
        c=canonical(replay)
        for seq in range(200):
            assert post(c,seq)=="accepted"
    with sqlite3.connect(db) as con:
        con.execute("delete from n3w_canonical_cursors")
    with m.ReplayRegistry(db) as replay:
        c=canonical(replay)
        assert post(c,2)=="rejected" and post(c,199)=="duplicate"
        assert post(c,300)=="accepted" and post(c,201)=="rejected"
        assert rows(db)==[300]
        assert post(c,0,"boot_0000000000000002")=="accepted"
        assert post(c,301)=="rejected" and rows(db)==[0]


def test_cursor_ahead(tmp_path):
    db=tmp_path/"seen"
    with m.ReplayRegistry(db) as replay:
        c=canonical(replay)
        for seq in range(10):
            assert post(c,seq)=="accepted"
    with sqlite3.connect(db) as con:
        con.execute("update n3w_canonical_cursors set seq=500")
    before=rows(db)
    with m.ReplayRegistry(db) as replay:
        try:
            c=canonical(replay)
        except ReplayRegistryUnavailable:
            assert rows(db)==before
            return
        print("cursor mismatch",len(before),len(rows(db)),post(c,10))
        assert rows(db)==before, "inconsistent high-water must not discard all detail"


def test_interrupt(tmp_path):
    db=tmp_path/"seen"
    with m.ReplayRegistry(db) as replay:
        assert post(canonical(replay),1)=="accepted"
    code="""import os,sys
from check_edges import *
with m.ReplayRegistry(Path(sys.argv[1])) as replay:
    c=canonical(replay)
    replay._connection.set_trace_callback(lambda sql:os._exit(74) if sql.strip()=='COMMIT' else None)
    post(c,200)
"""
    p=subprocess.run([sys.executable,"-c",code,str(db)],timeout=10)
    assert p.returncode==74 and rows(db)==[1]
    with m.ReplayRegistry(db) as replay:
        c=canonical(replay)
        assert post(c,1)=="duplicate" and post(c,200)=="accepted"


def test_button():
    surface=HomeAssistantUpdateSurface("greenhouse")
    ota,rt,sink=ctrl.manager(phase="READY_TO_INSTALL")
    def render(version):
        rt.installed_version=version
        p=ota.project()
        return {v.topic:v for v in surface.messages(manifest=p.manifest,status=p.status)}[surface.update_discovery_topic]
    initial=render("2026.10.0")
    command=initial.payload["payload_install"].encode()
    assert json.loads(command)==json.loads(ctrl.payload("INSTALL"))
    for version in ("2026.10.4","2026.10.10"):
        for _ in range(2):
            current=render(version)
            assert current.retain and current.qos==1
            assert not {"command_topic","payload_install"}.intersection(current.payload)
            with pytest.raises(ctrl.OtaControlError):
                ota.handle_control(command)
    assert not sink.intents
    render("2026.10.0")
    ota.handle_control(command)
    assert len(sink.intents)==1


@pytest.mark.parametrize("key",['? db_url\n  ',r'"db\u005furl"'])
def test_history(lab,tmp_path,key):
    provider,fd=lab
    external=tmp_path/"outside.db"
    name=usb.backup.HA_DATABASE_NAME
    for db,value in ((external,25),(provider.ha_data_root/name,11)):
        with sqlite3.connect(db) as con:
            con.execute("create table history(value integer)")
            con.execute("insert into history values (?)",(value,))
    url="sqlite:///"+str(external)
    yaml=f"recorder:\n  {key}: {url}\n"
    provider.product_config.write_text(yaml)
    subprocess.run([os.environ["HA_PYTHON"],"-I","-c","""
import sys
from homeassistant.components.recorder import CONFIG_SCHEMA
from homeassistant.util.yaml import parse_yaml
assert CONFIG_SCHEMA(parse_yaml(sys.argv[1]))['recorder']['db_url']==sys.argv[2]
""",yaml,url],check=True)
    try:
        provider.measure_archive_size(usb.TX)
        record=provider.create(fd,usb.TX)
    except usb.UpdaterV2Error as e:
        assert "unsupported" in str(e)
        return
    assert provider.verify(fd,usb.TX,record)==record
    stage=tmp_path/"restored"
    provider.restore_to_stage(fd,usb.TX,record,stage)
    with sqlite3.connect(stage/name) as con:
        assert con.execute("pragma integrity_check").fetchone()==("ok",)
        assert con.execute("select value from history").fetchall()==[(11,)]
    assert not (stage/external.name).exists()
    print("actual=25 restored=11 complete=",record.complete_production_config)
    assert not record.complete_production_config or record.unsupported_external_state


def test_capacity(tmp_path):
    usb.test_capacity_completion_at_limit(tmp_path,31)
    store=ledger.HaUsbStateStore(tmp_path/"state")
    tx=store.read()
    original=json.dumps(tx,sort_keys=True)
    args=dict(operation="target_archive",required_bytes=120,available_bytes_before=200,
              capacity_pass=True,actual_written_bytes=100,available_bytes_after=100)
    for change in (dict(operation="protected_data_backup"),dict(required_bytes=121),
                   dict(available_bytes_before=201),dict(actual_written_bytes=121)):
        with pytest.raises(usb.UpdaterV2Error):
            ledger.record_usb_capacity_event(tx,**{**args,**change})
        assert json.dumps(tx,sort_keys=True)==original and store.read()==tx
    complete=ledger.record_usb_capacity_event(tx,**args)
    store.write(complete)
    for extra in (args,dict(operation="target_archive",required_bytes=120,available_bytes_before=0,capacity_pass=False)):
        with pytest.raises(usb.UpdaterV2Error):
            ledger.record_usb_capacity_event(store.read(),**extra)
    assert store.read()==complete and len(complete["usb_capacity_events"])==32
