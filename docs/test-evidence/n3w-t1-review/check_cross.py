"""T1-09: local test broker, disposable sockets and repository host fixtures only."""

import json
import os
import socket
import subprocess
import tempfile
import time
import uuid
from contextlib import closing
from pathlib import Path
from types import SimpleNamespace

import n3w_t1_core_updater_ha_ipc as ipc
import n3w_t1_core_updater_product_intent as intents
import paho.mqtt.client as mqtt
import pytest
import test_n3w_t1_core_updater_bootstrap as slots
import test_n3w_t1_core_updater_ha_ipc as ha
import test_n3w_t1_core_updater_manager_data as data
import test_n3w_t1_core_updater_release_contract as release
from greenhouse_manager.runtime.ha_update import HomeAssistantUpdateSurface
from greenhouse_manager.runtime.mqtt_service import ManagerMqttService
from greenhouse_manager.runtime.t1_ota_ipc import UnixSocketOtaBridge
from greenhouse_manager.runtime.t1_ota_manager import T1OtaManager
from n3w_t1_core_updater_v2_common import UpdaterV2Error
from n3w_t1_core_updater_v2_state import V2StateStore

install = data.install
host = slots.host
ready_switch = slots.ready_switch


@pytest.fixture(scope="module")
def broker():
    name = "t109-" + uuid.uuid4().hex[:10]

    def docker(*args):
        return subprocess.check_output(["docker", *args], text=True, timeout=30).strip()

    docker(
        "run",
        "--rm",
        "-d",
        "--name",
        name,
        "-p",
        "127.0.0.1::1883",
        "--entrypoint",
        "sh",
        "eclipse-mosquitto:2.1.2-alpine",
        "-c",
        'mosquitto_passwd -b -c /tmp/users lab fixture09 && chown mosquitto /tmp/users && printf "listener 1883\\npassword_file /tmp/users\\nallow_anonymous false\\n" >/tmp/lab.conf && exec mosquitto -c /tmp/lab.conf',
    )
    try:
        port = int(docker("port", name, "1883/tcp").split(":")[-1])
        time.sleep(0.5)
        yield port
    finally:
        docker("stop", name)


def deliver(port, button, app):
    client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, protocol=mqtt.MQTTv5)
    client.username_pw_set("lab", "fixture09")
    received = []

    def connected(c, u, flags, code, props):
        assert not code.is_failure
        c.subscribe(button["command_topic"], qos=1)

    def subscribed(c, u, mid, codes, props):
        assert not codes[0].is_failure
        c.publish(
            button["command_topic"],
            button["payload_press"],
            qos=button["qos"],
            retain=button["retain"],
        )

    def message(c, u, msg):
        assert msg.qos == 1 and not msg.retain
        received.append(ManagerMqttService._on_ota_message(app, msg))

    client.on_connect = connected
    client.on_subscribe = subscribed
    client.on_message = message
    client.connect("127.0.0.1", port)
    try:
        until = time.monotonic() + 6
        while not received and time.monotonic() < until:
            assert client.loop(timeout=0.2) == 0
        assert received == [True]
    finally:
        client.disconnect()


def transport(server, original, button, port, loss):
    with (
        tempfile.TemporaryDirectory() as scratch,
        socket.socket(socket.AF_UNIX) as listener,
    ):
        path = Path(scratch) / "fixture.sock"
        listener.bind(str(path))
        listener.listen()
        listener.settimeout(9)
        pid = os.fork()
        if pid == 0:
            try:
                conn, _ = listener.accept()
                with conn:
                    response = original(server, ipc._read_frame(conn))
                    assert json.loads(response)["accepted"]
                    if loss:
                        os._exit(71)
                    conn.sendall(response)
                os._exit(0)
            finally:
                os._exit(81)
        bridge = UnixSocketOtaBridge(path)
        manager = T1OtaManager(
            installed_version="2026.10.0",
            manifest_provider=None,
            product_intent_provider=bridge,
        )
        app = SimpleNamespace(
            settings=SimpleNamespace(system_id="lab"),
            ota_manager=manager,
            _publish_ota_surface=lambda: None,
        )
        try:
            deliver(port, button, app)
        finally:
            assert os.waitpid(pid, 0)[1] == ((71 if loss else 0) << 8)


@pytest.mark.parametrize("component", ["manager", "broker"])
@pytest.mark.parametrize("scenario", ["commit", "rollback"])
def test_lost_reply(tmp_path, monkeypatch, capsys, broker, component, scenario):
    original = ipc.HaUsbIpcDispatcher.handle
    seen = []

    def dispatch(server, payload):
        doc = json.loads(payload)
        if seen or doc.get("operation") != "submit":
            return original(server, payload)
        seen.append(True)
        store = server.executor.store
        worker = intents.ProductIntents(V2StateStore(store.root))
        surface = HomeAssistantUpdateSurface(system_id="lab")
        button = next(
            m.payload
            for m in surface._product_actions(worker.panel(), None)
            if m.topic.endswith(f"_{component}_upgrade/config")
        )
        assert json.loads(button["payload_press"])["offer_id"] == doc["offer_id"]
        transport(server, original, button, broker, True)
        journal = worker.path.read_bytes()
        assert len(worker._journal()["offers"]) == 1 and worker.pending()
        conflict = ipc.HaUsbIpcExecutor(store=store, admission_resolver=ha.Resolver())
        with pytest.raises(UpdaterV2Error, match="product_intent_pending"):
            conflict.submit("PREPARE", ha.RELEASE)
        assert store.read() is None
        with pytest.raises(UpdaterV2Error, match="product_intent_pending"):
            worker.store.require_idle_for_updater()
        transport(server, original, button, broker, False)
        assert worker.path.read_bytes() == journal
        return original(server, payload)

    monkeypatch.setattr(ipc.HaUsbIpcDispatcher, "handle", dispatch)
    release.test_product_one_click_from_signed_distribution(
        component,
        scenario,
        tmp_path,
        monkeypatch,
        release.make_signer(tmp_path),
        capsys,
    )
    assert seen == [True]


@pytest.mark.parametrize("cut", [1, 2])
def test_two_root_recovery(install, monkeypatch, cut):
    before = data._tree_bytes(install.roots)
    original = data.data._exchange_directories
    calls = []

    def interrupted(*args):
        original(*args)
        calls.append(True)
        if len(calls) == cut:
            raise data.Interrupted

    install.host.fail_target = True
    with monkeypatch.context() as patch:
        patch.setattr(data.data, "_exchange_directories", interrupted)
        with pytest.raises(data.Interrupted):
            install.apply()
    assert len(calls) == cut
    assert not data.data.check_manager_start(
        install.store.root, install.store.read(), install.host
    )
    store = V2StateStore(install.store.root)
    with pytest.raises(UpdaterV2Error):
        store.require_idle_for_updater()
    assert data.startup.main(pending_only=True) == 0
    assert store.read()["status"] == "ROLLED_BACK"
    assert install.host.bindings == data.OLD and install.host.predecessor_starts == 1
    assert before == data._tree_bytes(install.roots)
    for role, name in [("manager", "manager-state.sqlite3"), ("n3w", "replay.sqlite3")]:
        with closing(data.sqlite3.connect(install.roots[role] / name)) as db:
            assert db.execute("pragma integrity_check").fetchall() == [("ok",)]
            assert db.execute("select * from readings").fetchall() == [("predecessor",)]
            db.execute("insert into readings values ('after-recovery')")
            db.commit()
    assert data.startup.main(pending_only=True) == 0
    assert install.host.predecessor_starts == 1
    for role, name in [("manager", "manager-state.sqlite3"), ("n3w", "replay.sqlite3")]:
        with closing(data.sqlite3.connect(install.roots[role] / name)) as db:
            assert db.execute(
                "select value from readings order by rowid"
            ).fetchall() == [("predecessor",), ("after-recovery",)]


@pytest.mark.parametrize("component", ["manager", "broker"])
@pytest.mark.parametrize("order", ["ha_first", "concurrent"])
def test_cross_claim(tmp_path, monkeypatch, capsys, component, order):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Barrier

    original = ipc.HaUsbIpcDispatcher.handle

    class Done(Exception):
        pass

    def dispatch(server, payload):
        if json.loads(payload).get("operation") != "submit":
            return original(server, payload)
        store = server.executor.store
        executor = ipc.HaUsbIpcExecutor(store=store, admission_resolver=ha.Resolver())
        other = ipc.HaUsbIpcDispatcher(executor)
        note = json.dumps(
            {
                "schema": ipc.REQUEST_SCHEMA,
                "operation": "submit",
                "action": "PREPARE",
                "target_release_id": ha.RELEASE,
            }
        ).encode()
        worker = intents.ProductIntents(V2StateStore(store.root))
        for _ in range(2):
            assert worker.panel()["offers"][component]["next_action"] == "UPGRADE"
        if order == "ha_first":
            outcomes = [
                json.loads(original(other, note))["accepted"],
                json.loads(original(server, payload))["accepted"],
            ]
            assert outcomes == [True, False]
        else:
            gate = Barrier(2)

            def call(item):
                gate.wait(timeout=4)
                return json.loads(original(*item))["accepted"]

            with ThreadPoolExecutor(max_workers=2) as pool:
                outcomes = list(pool.map(call, [(other, note), (server, payload)]))
        assert sum(outcomes) == 1
        assert (store.read() is not None) == outcomes[0]
        assert worker.pending() == outcomes[1]
        assert not json.loads(original(other, note))["accepted"]
        with pytest.raises(UpdaterV2Error):
            worker.store.require_idle_for_updater()
        raise Done

    monkeypatch.setattr(ipc.HaUsbIpcDispatcher, "handle", dispatch)
    with pytest.raises(Done):
        release.test_product_one_click_from_signed_distribution(
            component,
            "commit",
            tmp_path,
            monkeypatch,
            release.make_signer(tmp_path),
            capsys,
        )


@pytest.mark.parametrize("phase", ["TRIAL", "COMMITTED", "ROLLED_BACK"])
@pytest.mark.parametrize("missing", [False, True])
def test_ha_after_slot_change(ready_switch, tmp_path, phase, missing):
    state, releases, previous, candidate, _, _ = ready_switch
    boot = slots.bootstrap
    store = ha.HaUsbStateStore(state)
    manifest, pin, current = ha._approved_release(tmp_path, store)
    resolver = ipc.LocalApprovedHaRelease(pin, manifest, lambda: current)
    executor = ipc.HaUsbIpcExecutor(store=store, admission_resolver=resolver)
    runtime = slots.IsolatedRuntime(
        state,
        releases,
        previous,
        fault="candidate_start" if phase == "ROLLED_BACK" else None,
    )
    if phase != "TRIAL":
        assert (
            boot.activate_trial(state, releases, runtime, host_root=tmp_path)["phase"]
            == phase
        )
    selected = candidate if phase == "COMMITTED" else previous
    if missing:
        selected.rename(selected.with_suffix(".offline"))
        with pytest.raises(FileNotFoundError):
            boot.select_updater(state, releases)
    else:
        assert boot.select_updater(state, releases)[0] == selected
    try:
        executor.submit("PREPARE", ha.RELEASE)
    except UpdaterV2Error:
        assert executor.store.read() is None
    tx = executor.store.read()
    if tx:
        assert tx["phase"] == ha.U1 and not tx["authorization_consumed"]
    assert (tx is not None) == (not missing and phase != "TRIAL"), (
        phase,
        missing,
        tx and tx["phase"],
    )
