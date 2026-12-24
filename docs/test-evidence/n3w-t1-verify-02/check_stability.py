"""[GPT] T1-VERIFY-02. Disposable Linux process, state and certificate fixtures only."""
import inspect
import json
import os
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest
import test_n3w_t1_core_updater_bootstrap as fx
from test_n3w_t1_core_updater_bootstrap import host, ready_switch
import test_n3w_broker_certificate_lifecycle as cert
import n3w_t1_core_updater_bootstrap as boot
import n3w_t1_core_updater_ha_recovery_startup as startup

OWNER = """
import os, sys
from pathlib import Path
import n3w_t1_core_updater_bootstrap as b
s, r = map(Path,sys.argv[1:3])
class Runtime:
    def verify_slot(self, path):
        return {}
    def restart_ipc(self):
        if sys.argv[3] == 'fork' and os.fork() == 0:
            os.close(1)
            sys.stdin.read()
            os._exit(0)
        print('ready', flush=True)
        sys.stdin.read()
        os._exit(0)
b.activate_trial(s,r,Runtime(),host_root=s.parent)
"""

LAUNCH = """
import os, sys, time
from pathlib import Path
import n3w_t1_core_updater_bootstrap as b
s,r = map(Path,sys.argv[1:3])
line,pid = map(int,sys.argv[3:])
def stop(frame,event,arg):
    if pid > 1 and line > 0 and event=='line' and frame.f_lineno==line and frame.f_code in (b.select_updater.__code__, b.main.__code__):
        sys.settrace(None)
        os.kill(pid,9)
        for _ in range(400):
            try:
                with b._switch_permit(s):
                    print('confirmed free',file=sys.stderr,flush=True)
                break
            except b.SwitchPermitBusy:
                time.sleep(.005)
        else:
            raise RuntimeError('permit did not release')
    return stop
sys.settrace(stop)
sys.exit(b.main(['--serve-ipc'], state_root=s, releases=r))
"""


@pytest.mark.parametrize("cut", ["normal", "before", "after", "written", "exec", "fork"])
def test_switch(ready_switch, cut):
    s,r,prev,cand,act,record = ready_switch
    marks = dict(before="with _switch_permit(state_root)", after="path = _verified_pyz(releases, target)",
                 written='return path, "VERIFYING"', exec="os.execv(sys.executable")
    line = 0
    if cut in marks:
        fn = boot.main if cut == "exec" else boot.select_updater
        lines, start = inspect.getsourcelines(fn)
        line, = [start+i for i,v in enumerate(lines) if marks[cut] in v]
    p = subprocess.Popen([sys.executable,"-c",OWNER,str(s),str(r),cut],
                         stdin=subprocess.PIPE,stdout=subprocess.PIPE,text=True)
    try:
        assert p.stdout.readline().strip() == "ready"
        assert json.loads(act.read_bytes())["phase"] == "SWITCHING"
        if cut == "fork":
            p.kill()
            p.wait(timeout=4)
        args = [sys.executable,"-c",LAUNCH,str(s),str(r),str(line),str(p.pid)]
        out = subprocess.run(args, capture_output=True,text=True,timeout=6,check=True)
        if line:
            assert "confirmed free" in out.stderr
            assert p.wait(timeout=4) == -9
        phase = json.loads(act.read_bytes())["phase"]
        print(cut, out.stdout.strip(), phase, out.stderr.strip())
        if cut == "normal":
            assert out.stdout.strip() == "trial candidate process"
            assert subprocess.check_output(args,text=True,timeout=6).strip() == "accepted predecessor process"
        else:
            assert out.stdout.strip() == "accepted predecessor process"
            assert phase == "RESTORING"
    finally:
        p.stdin.close()
        p.wait(timeout=4)
        p.stdout.close()


@pytest.mark.parametrize("terminal", ["COMMITTED", "ROLLED_BACK"])
@pytest.mark.parametrize("fault", ["missing", "drift", "mode"])
def test_business(ready_switch, tmp_path, monkeypatch, terminal, fault):
    s,r,prev,cand,act,_ = ready_switch
    monkeypatch.setattr(boot,"STATE_ROOT",s)
    monkeypatch.setattr(boot,"RELEASES_ROOT",r)
    runtime = fx.IsolatedRuntime(s,r,prev,fault="candidate_start" if terminal=="ROLLED_BACK" else None)
    assert boot.activate_trial(s,r,runtime,host_root=tmp_path)["phase"] == terminal
    path = cand if terminal=="COMMITTED" else prev
    raw = path.read_bytes()
    calls = []
    release = "homeassistant-2026.10.4"
    def resolve(identity):
        calls.append(identity)
        return fx.HostOtaAdmission(release_identity=release,
            current_image_ref="local/n3w-homeassistant:2026.10.0-0c73235a",
            current_image_identity={"digest":"old"},
            target_manifest_identity={"release_identity":release,"manifest_sha256":"b"*64},
            target_image_ref="local/n3w-homeassistant:2026.10.4-5881590f",
            target_archive_sha256="a"*64,target_archive_size=835309535)
    ha = fx.HaUsbStateStore(s)
    def session():
        return fx.HaUsbIpcExecutor(store=ha,admission_resolver=SimpleNamespace(resolve_homeassistant_release=resolve))
    live = session()
    if fault == "missing":
        path.unlink()
    elif fault == "mode":
        path.chmod(0o666)
    else:
        path.write_bytes(b"drift")
    result = boot.resume_recovery(s,r,runtime)
    code = result["accepted_slot_error"]
    assert result["phase"] == terminal and result["accepted_slot_available"] is False and code
    def snapshot():
        return {x.name:x.read_bytes() for x in s.rglob("*.json")}
    before = snapshot()
    for executor in (live,session()):
        for action in ("PREPARE","INSTALL"):
            with pytest.raises(fx.UpdaterV2Error,match=code):
                executor.submit(action,release)
    for component in ("manager","broker"):
        for action in ("CHECK","PREPARE","INSTALL","UPGRADE"):
            with pytest.raises(fx.UpdaterV2Error,match=code):
                fx.ProductIntents(fx.V2StateStore(s)).handle(dict(schema=fx.REQUEST_SCHEMA,
                    operation="submit",component=component,offer_id="a"*64,action=action))
    assert not calls and before == snapshot()
    path.write_bytes(raw)
    path.chmod(0o644)
    assert live.submit("PREPARE",release)["phase"]=="PREPARE_REQUESTED"
    prepared = snapshot()
    with pytest.raises(fx.UpdaterV2Error, match="ha_usb_transaction_active"):
        session().submit("PREPARE",release)
    assert prepared == snapshot() and ha.read()["authorization_claimed"] is False


def test_restart_budget(tmp_path, monkeypatch):
    # Real test certificate generation and file swap. Model only service, clock, probe.
    tool = cert.load_tool()
    material = cert.make_material(tmp_path, server_days=20)
    cfg = cert.config_for(tool,tmp_path,material)
    old = cfg.server_cert.read_bytes()
    old_fp = tool._certificate_info(cfg.server_cert).fingerprint
    now = [0.]
    timeouts = []
    run = tool._run
    def simulated(args, **kw):
        if args[0] != "systemctl":
            return run(args, **kw)
        assert args[1] == "restart"
        limit = kw["timeout"]
        timeouts.append(limit)
        delay = (110,80)[len(timeouts)-1]
        now[0] += min(limit,delay)
        if delay > limit:
            raise tool.LifecycleError("subprocess_unavailable")
        return ""
    monkeypatch.setattr(tool,"_run",simulated)
    monkeypatch.setattr(tool,"_unit_is_active",lambda _: True)
    monkeypatch.setattr(tool,"time",SimpleNamespace(monotonic=lambda: now[0]))
    for name in ("_probe_verified","_probe_unverified"):
        monkeypatch.setattr(tool,name,lambda *a,**kw:old_fp)
    doc,code = tool.auto_renew(cfg)
    print("limits",timeouts,"elapsed",now[0],"result",doc["result"],code)
    assert cfg.server_cert.read_bytes()==old
    assert now[0] <= cfg.total_budget_seconds


@pytest.mark.parametrize("fault",["reload-or-restart n3wfc4-broker-ingress-guard.service",
    "reload-or-restart n3wfc4-registration-ingress-guard.service",
    "start n3wfc4-broker-activation.service"])
def test_guard_pair(tmp_path, fault):
    marker=tmp_path/"intent"
    script=Path("infra/n3w-t1/NetworkManager/dispatcher.d/90-n3wfc4-broker-ingress-guard").read_text()
    script=script.replace("/run/n3wfc4-guard-stopped-services",str(marker))
    for prefix in ("/usr/bin/timeout 20s ","/usr/bin/timeout 30s ",""):
        script=script.replace(prefix+"/usr/bin/systemctl ","ctl ")
    assert "systemctl" not in script and "/run/" not in script
    mock="""
ctl() {
    echo "$*"
    if [ "$*" = "$FAIL" ]; then return 1; fi
    if [ "$*" = "--quiet is-active n3wfc4-services-activation.service" ]; then return "$INACTIVE"; fi
    return 0
}
"""
    def call(fail,inactive):
        p=subprocess.run(["/bin/sh","-c",mock+script,"dispatcher","eth0","up"],
                         text=True,capture_output=True,env=dict(FAIL=fail,INACTIVE=str(inactive)),timeout=4)
        assert p.returncode==int(bool(fail)),p.stderr
        return p.stdout
    app="start --no-block n3wfc4-services-activation.service"
    call(fault,1)
    assert not marker.exists() and app not in call("",1)
    call(fault,0)
    call(fault,1)
    assert app in call("",1) and marker.exists()


@pytest.mark.parametrize("kind",["not_ready","broker_down","denied"])
def test_retry(tmp_path,kind):
    marker=tmp_path/"intent"
    marker.touch()
    calls=[]
    def ctl(args,**kw):
        calls.append(args[1:])
        if args[1]=="start":
            return SimpleNamespace(returncode=1)
        active = kind=="not_ready" if args[-1]==startup.SERVICES_UNIT else kind!="broker_down"
        return SimpleNamespace(returncode=0 if active else 3)
    result=startup._resume_guard_stopped_services(marker,systemctl=ctl)
    print(kind,result,calls,"intent",marker.exists())
    if kind=="broker_down":
        assert result=="WAITING_BROKER" and marker.exists()
    elif kind=="denied":
        assert marker.exists()
    else:
        assert marker.exists(), "is-active alone gives no Manager/HA readiness proof"


def test_live_socket_and_new_process(ready_switch, tmp_path, monkeypatch):
    import socket
    import n3w_t1_core_updater_ha_ipc as ipc
    s,r,prev,cand,act,_ = ready_switch
    monkeypatch.setattr(boot,"STATE_ROOT",s)
    monkeypatch.setattr(boot,"RELEASES_ROOT",r)
    runtime=fx.IsolatedRuntime(s,r,prev)
    assert boot.activate_trial(s,r,runtime,host_root=tmp_path)["phase"]=="COMMITTED"
    sock=tmp_path/"ipc"
    srv=ipc.UnixSocketHaOtaServer(path=sock,expected_peer_uid=os.geteuid(),
        dispatcher=ipc.HaUsbIpcDispatcher(fx.HaUsbIpcExecutor(
            store=fx.HaUsbStateStore(s),admission_resolver=None)))
    def request(**doc):
        with socket.socket(socket.AF_UNIX,socket.SOCK_STREAM) as c:
            c.settimeout(3)
            c.connect(str(sock))
            c.sendall(json.dumps(doc).encode()+b"\n")
            c.shutdown(socket.SHUT_WR)
            return json.loads(c.makefile("rb").readline())
    srv.start()
    try:
        assert request(schema=ipc.REQUEST_SCHEMA,operation="status")["accepted"]
        cand.rename(cand.with_suffix(".offline"))
        for action in ("PREPARE","INSTALL"):
            reply=request(schema=ipc.REQUEST_SCHEMA,operation="submit",action=action,
                          target_release_id="homeassistant-2026.10.4")
            assert not reply["accepted"] and reply["code"]=="updater_accepted_slot_missing"
        for component in ("broker","manager"):
            reply=request(schema=fx.REQUEST_SCHEMA,operation="submit",component=component,
                          offer_id="c"*64,action="CHECK")
            assert not reply["accepted"] and reply["code"]=="updater_accepted_slot_missing"
        assert request(schema=ipc.REQUEST_SCHEMA,operation="status")["accepted"]
        p=subprocess.run([sys.executable,"-c",LAUNCH,str(s),str(r),"0","0"],
                         text=True,capture_output=True,timeout=5)
        assert p.returncode==1 and not p.stdout
        assert not (s/fx.JOURNAL_FILE).exists() and fx.HaUsbStateStore(s).read() is None
    finally:
        srv.stop()


def test_bad_switch_lock(ready_switch):
    s,r,prev,cand,act,rec=ready_switch
    fx.write_record(act,{**rec,"phase":"SWITCHING"})
    (s/boot.SWITCH_LOCK).symlink_to(act)
    p=subprocess.run([sys.executable,"-c",LAUNCH,str(s),str(r),"0","0"],
                     text=True,capture_output=True,timeout=5)
    assert p.returncode==1 and not p.stdout and json.loads(act.read_bytes())["phase"]=="SWITCHING"


@pytest.mark.parametrize("delay",[0.0,0.5])
def test_rollback_wait(tmp_path,monkeypatch,delay):
    # Only rollback gets a transient refusal. Wrong candidate fingerprint must fail immediately.
    tool=cert.load_tool()
    cfg=cert.config_for(tool,tmp_path,cert.make_material(tmp_path,server_days=20))
    original=cfg.server_cert.read_bytes()
    fp=tool._certificate_info(cfg.server_cert).fingerprint
    restarts=[]
    calls=[]
    monkeypatch.setattr(tool,"_unit_is_active",lambda _:True)
    monkeypatch.setattr(tool,"_restart_activation",lambda unit:restarts.append(unit))
    def probe(*a,**kw):
        calls.append(len(restarts))
        if delay and len(restarts)==2 and calls.count(2)==1:
            raise ConnectionRefusedError()
        return fp
    for name in ("_probe_unverified","_probe_verified"):
        monkeypatch.setattr(tool,name,probe)
    doc,rc=tool.auto_renew(cfg)
    assert doc["result"]=="renewal_failed_rolled_back" and rc==2
    assert len(restarts)==2 and calls.count(1)==1 and cfg.server_cert.read_bytes()==original


@pytest.mark.parametrize("cut", ["STARTING","SWITCHING","VERIFYING","COMMITTING","installed","COMMITTED","retry"])
def test_prior_recovery_contract(ready_switch,tmp_path,monkeypatch,cut):
    """Check both added fields before passing original two to the unedited 2026-12-22 probe."""
    import up02
    real = boot.resume_recovery
    def checked(*args,**kwargs):
        result = real(*args,**kwargs)
        assert result["accepted_slot_available"] is True
        assert result["accepted_slot_error"] is None
        return {k:v for k,v in result.items() if k not in ("accepted_slot_error","accepted_slot_available")}
    monkeypatch.setattr(boot,"resume_recovery",checked)
    if cut=="retry":
        up02.test_retry_previous_health(ready_switch,tmp_path)
    else:
        up02.test_process_exit(ready_switch,tmp_path,cut)
