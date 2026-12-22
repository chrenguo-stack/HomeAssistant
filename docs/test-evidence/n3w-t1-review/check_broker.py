"""Run via pytest -s using PYTHONPATH=.:tools:tests/tools. Loopback lab only."""

import secrets
import socket
import ssl
import subprocess
import threading
import time
from dataclasses import replace
from pathlib import Path
from queue import Queue

import paho.mqtt.client as mqtt
import pytest
from greenhouse_manager.runtime import dynsec_api as api
from greenhouse_manager.runtime.service_identity_plan import (
    ServiceCredentials,
    build_service_identity_plan,
)
from greenhouse_manager.runtime.topics import t1_homeassistant_ota_control_topic
from test_n3w_broker_certificate_lifecycle import config_for, load_tool, make_material

IMAGE = "sha256:ceaa1d541610ed761c1399787c4108d4cfa6eec6a28bdefe4d169c9d675d18ee"
SYSTEM = "review03"


def run(*args, **kwargs):
    return subprocess.run(
        args, check=True, capture_output=True, text=True, timeout=30, **kwargs
    ).stdout.strip()


def test_broker(tmp_path):
    name = "t103-" + secrets.token_hex(6)
    admin = secrets.token_hex(24)
    cfg = Path("infra/n3w-t1/broker/mosquitto.conf").resolve()
    material = make_material(tmp_path, server_name="localhost")
    tls = tmp_path / "tls"
    tls.mkdir()
    for k, f in [
        ("server_cert", "server.pem"),
        ("server_key", "server.key"),
        ("ca_cert", "ca.pem"),
    ]:
        (tls / f).write_bytes(material[k].read_bytes())
        (tls / f).chmod(0o644)
    volume = run("docker", "volume", "create")
    clients = []

    def connect(user, secret, identifier, denied=False):
        client = mqtt.Client(
            mqtt.CallbackAPIVersion.VERSION2, identifier, protocol=mqtt.MQTTv5
        )
        if user:
            client.username_pw_set(user, secret)
        clients.append(client)
        client.tls_set(ca_certs=str(material["ca_cert"]))
        conn = Queue()
        client.on_connect = lambda c, u, f, r, p: conn.put(r.value)
        client.connect("localhost", port)
        client.loop_start()
        code = conn.get(timeout=5)
        if denied:
            assert code in (134, 135)
            client.disconnect()
            client.loop_stop()
        else:
            assert code == 0
        return client

    def pub(c, topic, payload=b"{}", retain=False):
        ack = Queue()
        c.on_publish = lambda c, u, m, r, p: ack.put(r.value)
        c.publish(topic, payload, 1, retain)
        return ack.get(timeout=4)

    def sub(c, topic):
        ack = Queue()
        c.on_subscribe = lambda c, u, m, r, p: ack.put(r[0].value)
        c.subscribe(topic, 1)
        return ack.get(timeout=4)

    def close():
        while clients:
            c = clients.pop()
            c.disconnect()
            c.loop_stop()

    try:
        run(
            "docker",
            "run",
            "--rm",
            "-i",
            "--network",
            "none",
            "-v",
            volume + ":/mosquitto/data",
            IMAGE,
            "mosquitto_ctrl",
            "dynsec",
            "init",
            "/mosquitto/data/dynamic-security.json",
            "admin",
            input=admin + "\n" + admin + "\n",
        )
        run(
            "docker",
            "run",
            "-d",
            "--name",
            name,
            "-p",
            "127.0.0.1::8883",
            "-v",
            volume + ":/mosquitto/data",
            "-v",
            str(cfg) + ":/mosquitto/config/mosquitto.conf:ro",
            "-v",
            str(tls) + ":/mosquitto/tls:ro",
            IMAGE,
        )

        def ready():
            for _ in range(60):
                raw = run("docker", "port", name, "8883")
                if raw:
                    n = int(raw.rsplit(":", 1)[1])
                    try:
                        load_tool()._probe_verified(
                            "127.0.0.1", n, "localhost", material["ca_cert"]
                        )
                        return n
                    except RuntimeError:
                        pass
                time.sleep(0.1)
            raise RuntimeError("loopback TLS not ready")

        port = ready()
        connect(None, None, "guest", denied=True)
        ctl = connect("admin", admin, "testadmin")
        transport = api.PahoDynsecTransport(ctl)
        ctl.on_message = transport.on_message
        creds = {}
        for service in ("manager", "homeassistant", "provisioning"):
            plan = build_service_identity_plan(
                system_id=SYSTEM, service=service, generation=1
            )
            pw = secrets.token_hex(24)
            creds[service] = (plan.username, pw, plan.client_id)
            if service == "manager":
                transport.execute(api.baseline_commands(plan))
            api.DynsecProvisioner(transport).provision(
                plan, ServiceCredentials(plan.username, plan.client_id, 1, pw)
            )
        m = connect(*creds["manager"])
        ha = connect(*creds["homeassistant"])
        state = f"gh/v1/{SYSTEM}/state/t1/homeassistant/ota"
        cmd = t1_homeassistant_ota_control_topic(SYSTEM)
        received = Queue()
        ha.on_message = lambda c, u, msg: received.put((msg.payload, msg.retain))
        assert sub(ha, state) == 1
        assert pub(m, state, b"fixture", True) == 0
        assert received.get(timeout=5)[0] == b"fixture"
        assert pub(ha, state) == 135
        result = {
            kind: pub(m, f"homeassistant/{kind.split('_')[0]}/{key}/config")
            for kind, key in [
                ("button", "n3w_t1_manager_upgrade"),
                ("sensor", "n3w_t1_system_ota"),
                ("update", "n3w_t1_homeassistant"),
                ("button_prepare", "n3w_t1_homeassistant_prepare"),
            ]
        }
        result["manager_sub"] = sub(m, cmd)
        result["ha_pub"] = pub(ha, cmd)
        print("OTA", result)
        close()
        run("docker", "restart", name)
        port = ready()
        ha = connect(*creds["homeassistant"])
        ha.on_message = lambda c, u, msg: received.put((msg.payload, msg.retain))
        assert sub(ha, state) == 1
        assert received.get(timeout=5) == (b"fixture", True)
        print("TLS, live delivery, HA state denial, reconnect and retained replay OK")
        assert all(code < 128 for code in result.values()), result
    finally:
        close()
        subprocess.run(["docker", "rm", "-f", name], check=False, capture_output=True)
        run("docker", "volume", "rm", volume)


@pytest.mark.parametrize("delay", [0, 0.5])
def test_renewal(tmp_path, monkeypatch, delay):
    tool = load_tool()
    material = make_material(tmp_path, server_days=20)
    config = config_for(tool, tmp_path, material)
    original = config.server_cert.read_bytes()
    workers = []

    def serve(port, wait):
        context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        context.load_cert_chain(config.server_cert, config.server_key)
        sock = socket.socket()
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        sock.bind(("127.0.0.1", port))
        stop = threading.Event()
        ready = threading.Event()

        def worker():
            with sock:
                if stop.wait(wait):
                    return
                sock.listen()
                sock.settimeout(0.05)
                ready.set()
                while not stop.is_set():
                    try:
                        conn, _ = sock.accept()
                    except TimeoutError:
                        continue
                    with conn:
                        conn.settimeout(2)
                        with context.wrap_socket(conn, server_side=True):
                            pass

        t = threading.Thread(target=worker, daemon=True)
        workers.append((t, stop))
        t.start()
        if not wait:
            assert ready.wait(3)
        return sock.getsockname()[1]

    def halt():
        t, stop = workers[-1]
        stop.set()
        t.join(3)
        assert not t.is_alive()

    def restart(_unit):
        halt()
        serve(config.probe_port, delay)

    monkeypatch.setattr(tool, "_unit_is_active", lambda unit: True)
    monkeypatch.setattr(tool, "_restart_activation", restart)
    config = replace(config, probe_port=serve(0, 0))
    try:
        status, code = tool.auto_renew(config)
        time.sleep(delay + 0.1)
        observed = tool._probe_verified(
            config.probe_host, config.probe_port, config.server_name, config.ca_cert
        )
        assert observed == tool._certificate_info(config.server_cert).fingerprint
        print(
            "delay",
            delay,
            status["result"],
            "original restored",
            original == config.server_cert.read_bytes(),
            "restarts",
            len(workers) - 1,
        )
        assert code == 0 and status["result"] == "renewed"
    finally:
        halt()
