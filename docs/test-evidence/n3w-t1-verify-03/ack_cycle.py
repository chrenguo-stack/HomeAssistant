"""[GPT] Run only via ha_lab.py on a fresh, disposable loopback Broker."""
import os
import tempfile
import time
from pathlib import Path
from threading import Event
from paho.mqtt import client as mqtt, publish
import check_manager as old


def run(root):
    path = root / "registry.db"
    with old.RegistrationRegistry(path) as reg, old.ReplayRegistry(root / "seen.db") as replay:
        old.register(reg)
        svc = old.service(path, reg, replay)
        client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2,protocol=mqtt.MQTTv5)
        svc.client = client
        auth = dict(username="lab",password=os.environ["T105_FIXTURE"])
        client.username_pw_set(**auth)
        subscribed, accepted, resume, done = (Event() for _ in range(4))
        handle, send = svc._handle_simplified_result, svc._publish

        def pause(result):
            assert result.status == "accepted"
            accepted.set()
            assert resume.wait(6)
            handle(result)
            done.set()

        def tombstone(message, *, wait_for_ack=False):
            if wait_for_ack:
                resume.set()
            return send(message, wait_for_ack=wait_for_ack)

        svc._handle_simplified_result = pause
        svc._publish = tombstone
        client.on_subscribe = lambda *args: subscribed.set()
        client.on_message = svc._on_message
        client.connect("127.0.0.1",1883)
        client.loop_start()
        try:
            client.subscribe(old.TOPIC,1)
            assert subscribed.wait(4)
            publish.single(old.TOPIC,old.sample().payload,qos=1,auth=auth,hostname="127.0.0.1")
            assert accepted.wait(4)
            with old.RegistrationRegistry(path) as operator:
                job = operator.retire(old.HARDWARE_ID,system_id="greenhouse",now=old.NOW)
                operator.mark_credentials_revoked(job.retirement_id,evidence="fixture",now=old.NOW)
            start = time.monotonic()
            svc._process_retirement_jobs()
            elapsed = time.monotonic()-start
            first = reg.get_retirement_job(job.retirement_id).state
            assert done.wait(4)
            svc._process_retirement_jobs()
            final = reg.get_retirement_job(job.retirement_id).state
            print("first",first,"elapsed",round(elapsed,2),"retry",final,flush=True)
            assert final == old.RetirementState.COMPLETED
            assert first == old.RetirementState.COMPLETED, "network callback stalled during ACK"
        finally:
            resume.set()
            client.disconnect()
            client.loop_stop()


with tempfile.TemporaryDirectory() as folder:
    run(Path(folder))
