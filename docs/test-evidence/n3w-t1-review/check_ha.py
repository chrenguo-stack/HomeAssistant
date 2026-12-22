"""T1-05. Dedicated local lab only. Requires disposable broker and HA Core."""

import json
import os
import shutil
import sqlite3
import subprocess
import tempfile
import time
from datetime import UTC, datetime, timedelta
from pathlib import Path

from greenhouse_manager.runtime.ha_discovery import HomeAssistantDiscovery
from greenhouse_manager.runtime.ingest import TelemetryProcessor
from paho.mqtt import publish
from test_ha_update import HomeAssistantUpdateSurface, projection
from test_node_retirement_runtime import NODE_ID, telemetry

HOST = "127.0.0.1"
AUTH = {"username": "lab", "password": os.environ["T105_FIXTURE"]}
TOPIC = f"gh/v1/greenhouse/ingress/node/{NODE_ID}/telemetry"
OBSERVER = """
import asyncio, json
from pathlib import Path
from homeassistant.helpers import entity_registry as er

async def async_setup(hass, config):
    async def observe():
        while True:
            data = {}
            for entry in list(er.async_get(hass).entities.values()):
                if entry.platform != "mqtt":
                    continue
                flag = Path(hass.config.path("rename"))
                if entry.unique_id.endswith("_air_temperature_c") and flag.exists():
                    entry = er.async_get(hass).async_update_entity(entry.entity_id, name="Bed A")
                    flag.unlink()
                state = hass.states.get(entry.entity_id)
                data[entry.unique_id] = [entry.entity_id, state.state if state else None,
                                         entry.device_id, entry.id, entry.name, entry.config_entry_id]
            out = Path(hass.config.path("observe.json"))
            tmp = out.with_suffix(".tmp")
            await hass.async_add_executor_job(tmp.write_text,json.dumps(data))
            tmp.replace(out)
            await asyncio.sleep(0.5)
    hass.async_create_background_task(observe(), "lab observer")
    return True
"""


def prepare(root):
    cc = root / "custom_components"
    name = "n3w_mqtt_bootstrap"
    shutil.copytree(
        Path("infra/n3w-t1/homeassistant/custom_components") / name, cc / name
    )
    pwd = root / "fixture"
    pwd.write_text(AUTH["password"])
    pwd.chmod(0o600)
    mod = cc / name / "__init__.py"
    mod.write_text(
        mod.read_text().replace("/run/secrets/gh_homeassistant_mqtt_password", str(pwd))
    )
    meta = root / "metadata.json"
    meta.write_text(
        json.dumps(
            {
                "schema": "gh.n3w.t1-clean-homeassistant-mqtt-bootstrap/1",
                "service": "homeassistant",
                "broker": HOST,
                "port": 1883,
                "protocol": "5",
                "username": "lab",
                "client_id": "t105-lab",
                "generation": 1,
                "password_file": str(pwd),
                "official_config_flow_only": True,
                "direct_storage_edit_forbidden": True,
                "automatic_apply": True,
                "operator_plaintext_copy_required": False,
            }
        )
    )
    meta.chmod(0o600)
    observer = cc / "lab_observer"
    observer.mkdir()
    (observer / "__init__.py").write_text(OBSERVER)
    (observer / "manifest.json").write_text(
        json.dumps(
            {
                "domain": "lab_observer",
                "name": "Lab",
                "version": "1.0.0",
                "requirements": [],
            }
        )
    )
    (root / "configuration.yaml").write_text(f"""
homeassistant:
  name: Lab
  time_zone: UTC
  country: US
  latitude: 0
  longitude: 0
  elevation: 0
http:
  server_host: 127.0.0.1
recorder:
  commit_interval: 1
history:
lab_observer:
n3w_mqtt_bootstrap:
  metadata_file: {meta}
logger:
  default: warning
  logs:
    custom_components.n3w_mqtt_bootstrap: info
""")


def send(messages):
    for m in messages:
        payload = json.dumps(m.payload) if isinstance(m.payload, dict) else m.payload
        publish.single(
            m.topic, payload, qos=m.qos, retain=m.retain, hostname=HOST, auth=AUTH
        )


def run(root):
    p = TelemetryProcessor(system_id="greenhouse")
    discovery = HomeAssistantDiscovery("greenhouse")
    temp = NODE_ID + "_air_temperature_c"
    conn = NODE_ID + "_connectivity"
    now = datetime.now(UTC)

    def sample(seq, value):
        doc = telemetry()
        doc["seq"] = seq
        doc["measurements"]["air_temperature_c"] = value
        result = p.process(
            TOPIC, json.dumps(doc), received_at=now + timedelta(seconds=seq)
        )
        assert result.status == "accepted"
        return result.messages + discovery.messages_for_telemetry(
            result.messages[0].payload
        )

    first = sample(1, 25.0)
    deletes = discovery.retirement_messages(NODE_ID) + p.retirement_messages(NODE_ID)
    send(deletes)
    send(first)
    obs = root / "observe.json"

    def wait(label, check):
        data = {}
        for _ in range(120):
            time.sleep(0.5)
            if obs.exists():
                data = json.loads(obs.read_text())
                if check(data):
                    print(
                        label,
                        len(data),
                        data.get(temp, [None, None])[1],
                        data.get(conn, [None, None])[1],
                        flush=True,
                    )
                    return data
        raise AssertionError((label, {k: v[:2] for k, v in data.items()}))

    def online(d):
        return len(d) == 6 and d[temp][1] == "25.0" and d[conn][1] == "on"

    for cycle in range(4):
        if cycle == 3:
            send(deletes)
            from paho.mqtt import client as mqtt

            seen = []
            probe = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2)
            probe.username_pw_set(**AUTH)
            probe.on_message = lambda c, u, m, seen=seen: seen.append(m.topic)
            acknowledged = []
            probe.on_subscribe = lambda c, u, mid, codes, props, ack=acknowledged: (
                ack.extend(codes)
            )
            probe.connect(HOST)
            probe.subscribe([(m.topic, 1) for m in deletes])
            probe.loop_start()
            time.sleep(2)
            assert probe.is_connected() and not seen
            assert len(acknowledged) == len(deletes) and not any(
                code.is_failure for code in acknowledged
            )
            probe.disconnect()
            probe.loop_stop()
            print("offline retained", seen, flush=True)
        obs.unlink(missing_ok=True)
        proc = subprocess.Popen(
            [os.environ["T105_HASS"], "--skip-pip", "-c", str(root)]
        )
        try:
            if cycle == 0:
                a = wait("initial", online)
                assert len({v[2] for v in a.values()}) == 1 and a[temp][2]
                (root / "rename").touch()
                a = wait("renamed", lambda d: temp in d and d[temp][4] == "Bed A")
                send(p.stale_messages(now=now + timedelta(seconds=182)))
                wait(
                    "stale",
                    lambda d: (
                        temp in d
                        and d[temp][1] == "unavailable"
                        and d[conn][1] == "off"
                    ),
                )
                send(sample(2, 26.5))
                wait(
                    "recovered",
                    lambda d: temp in d and d[temp][1] == "26.5" and d[conn][1] == "on",
                )
                time.sleep(3)
            elif cycle == 1:
                b = wait(
                    "restart",
                    lambda d: (
                        len(d) == 6 and d[temp][1] == "26.5" and d[conn][1] == "on"
                    ),
                )
                assert {k: v[:1] + v[2:] for k, v in a.items()} == {
                    k: v[:1] + v[2:] for k, v in b.items()
                }
                with sqlite3.connect(
                    f"file:{root}/home-assistant_v2.db?mode=ro", uri=True
                ) as db:
                    states = [
                        x[0]
                        for x in db.execute(
                            "select state from states join states_meta using(metadata_id) where states_meta.entity_id=? order by state_id",
                            (b[temp][0],),
                        )
                    ]
                    print("history", states, flush=True)
                    assert all(x in states for x in ["25.0", "unavailable", "26.5"])
                send(deletes)
                wait("clean", lambda d: not d)
                send(deletes[:1] + first + deletes[1:])
                wait("overlap", lambda d: len(d) == 5 and temp in d and conn not in d)
            elif cycle == 2:
                time.sleep(9)
                wait(
                    "residue restart",
                    lambda d: (
                        len(d) == 5
                        and temp in d
                        and d[temp][1] == "unavailable"
                        and conn not in d
                    ),
                )
                send(deletes)
                wait("final cleanup", lambda d: not d)
                send(first)
                wait("offline baseline", online)
                time.sleep(2)
            else:
                time.sleep(10)
                orphan = wait(
                    "offline restart",
                    lambda d: len(d) == 6 and d[temp][1] == "unavailable",
                )
                print(
                    "offline states", {k: v[1] for k, v in orphan.items()}, flush=True
                )
                send(deletes)
                time.sleep(4)
                wait(
                    "offline retry",
                    lambda d: len(d) == 6 and d[temp][1] == "unavailable",
                )
                # Reset synthetic test fixture only, never replay data on a retired live node.
                send(first)
                wait("fixture restored", online)
                send(deletes)
                wait("fixture cleared", lambda d: not d)
                for phase, count in [("DISCOVERED", 3), ("READY_TO_INSTALL", 2)]:
                    projected = projection(phase)
                    surface = HomeAssistantUpdateSurface(system_id="greenhouse")
                    send(
                        surface.messages(
                            manifest=projected.manifest, status=projected.status
                        )
                    )
                    entries = wait(
                        "ota " + phase,
                        lambda d, count=count: (
                            len(d) == count
                            and all(
                                v[1] not in [None, "unavailable"] for v in d.values()
                            )
                        ),
                    )
                    print(
                        "ota states", {k: v[1] for k, v in entries.items()}, flush=True
                    )
                    assert ("n3w_greenhouse_t1_homeassistant_prepare" in entries) == (
                        count == 3
                    )
                    assert "n3w_greenhouse_t1_homeassistant_update" in entries
                    assert "n3w_greenhouse_t1_system_ota" in entries
        finally:
            proc.terminate()
            proc.wait(timeout=45)


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as tmp:
        prepare(Path(tmp))
        run(Path(tmp))
