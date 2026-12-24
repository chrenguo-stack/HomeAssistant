"""[GPT] Run only in the VERIFY-03 disposable loopback harness."""
import os
import tempfile
from pathlib import Path
from threading import Event
from unittest.mock import Mock
from paho.mqtt import client as mqtt, publish
import check_manager as m
from greenhouse_manager.runtime.topics import canonical_telemetry_subscription


auth = dict(username="lab", password=os.environ["T105_FIXTURE"])


def connect(on_message):
    c = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, protocol=mqtt.MQTTv5)
    c.username_pw_set(**auth)
    c.on_message = on_message
    c.connect("127.0.0.1", 1883)
    c.loop_start()
    return c


def snapshot(topic):
    received, ack, seen = Event(), Event(), []
    def observe(client, userdata, msg):
        if msg.retain and msg.payload:
            seen.append(msg.topic)
            received.set()
    client = connect(observe)
    try:
        client.on_subscribe = lambda c,u,i,codes,p: ack.set() if not any(x.is_failure for x in codes) else None
        client.subscribe(topic, 1)
        assert ack.wait(4)
        received.wait(1)
        return seen
    finally:
        client.disconnect()
        client.loop_stop()


def run(root, overlap):
    path = root / "registry"
    with m.RegistrationRegistry(path) as reg, m.ReplayRegistry(root / "seen") as replay:
        m.register(reg)
        seed = m.service(path, reg, replay)
        seed.client.publish.return_value = Mock(rc=0)
        seed._on_message(seed.client, None, m.sample())
        canonical, = [x for x in seed.client.publish.call_args_list if x.args[0].endswith("/telemetry")]
        topic = canonical.args[0]
        assert canonical.kwargs["retain"]
        publish.single(topic, canonical.kwargs["payload"], qos=1, retain=True,
                       auth=auth, hostname="127.0.0.1")
        svc = m.service(path, reg, replay)
        paused, resume, sent = Event(), Event(), Event()
        config = []
        client = connect(svc._on_message)
        svc.client = client
        original = client.publish

        def timed(t, *, payload, qos, retain):
            if t.startswith("homeassistant/device/") and payload:
                config.append(t)
                paused.set()
                assert resume.wait(6)
                info = original(t, payload, qos, retain)
                sent.set()
                return info
            info = original(t, payload, qos, retain)
            if t in config and not payload:
                resume.set()
            return info
        client.publish = timed
        try:
            client.subscribe(canonical_telemetry_subscription("greenhouse"), 1)
            assert paused.wait(5), "no discovery on canonical restore"
            if not overlap:
                resume.set()
                assert sent.wait(4)
            with m.RegistrationRegistry(path) as op:
                job = op.retire(m.HARDWARE_ID, system_id="greenhouse", now=m.NOW)
                op.mark_credentials_revoked(job.retirement_id, evidence="fixture", now=m.NOW)
            svc._process_retirement_jobs()
            assert sent.wait(4)
            svc._process_retirement_jobs()
            state = reg.get_retirement_job(job.retirement_id).state
            assert state == m.RetirementState.COMPLETED
        finally:
            resume.set()
            client.disconnect()
            client.loop_stop()
        remaining = snapshot(config[0])
        telemetry = snapshot(topic)
        with m.RegistrationRegistry(path) as reopened:
            restarted = m.service(path, reopened, replay)
            restarted.client = connect(restarted._on_message)
            try:
                restarted._process_retirement_jobs()
                assert reopened.get_retirement_job(job.retirement_id).state == m.RetirementState.COMPLETED
            finally:
                restarted.client.disconnect()
                restarted.client.loop_stop()
        again = snapshot(config[0])
        print("reopen", len(again), flush=True)
        print("overlap", overlap, "state", state, "discovery", len(remaining),
              "telemetry", len(telemetry), flush=True)
        assert not telemetry and not remaining and not again, "retained discovery after COMPLETED"


for race in (False, True):
    with tempfile.TemporaryDirectory() as tmp:
        run(Path(tmp), race)
