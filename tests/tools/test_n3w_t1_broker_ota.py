"""Run via pytest -s using PYTHONPATH=.:tools:tests/tools. Loopback lab only."""

import json
import os
import secrets
import subprocess
import time
from pathlib import Path
from queue import Queue
from unittest.mock import Mock

import paho.mqtt.client as mqtt
import pytest
from greenhouse_manager.runtime import dynsec_api as api
from greenhouse_manager.runtime.service_identity_plan import (
    ServiceCredentials,
    build_service_identity_plan,
)
from greenhouse_manager.runtime.topics import t1_homeassistant_ota_control_topic
from test_n3w_broker_certificate_lifecycle import load_tool, make_material
from test_n3w_t1_core_updater_release_contract import signer  # noqa: F401

IMAGE = "sha256:ceaa1d541610ed761c1399787c4108d4cfa6eec6a28bdefe4d169c9d675d18ee"
SYSTEM = "review03"


def run(*args, **kwargs):
    return subprocess.run(
        args, check=True, capture_output=True, text=True, timeout=30, **kwargs
    ).stdout.strip()


@pytest.mark.skipif(
    not os.getenv("T1_BROKER_LAB"), reason="requires isolated AMD64 broker"
)
def test_broker(tmp_path, signer, request):  # noqa: F811
    from greenhouse_manager.bootstrap.fresh_broker import synchronize_ota_roles
    from greenhouse_manager.runtime.mqtt_service import ManagerMqttService
    from greenhouse_manager.runtime.service_identity_plan import T1_DISCOVERY
    from greenhouse_manager.runtime.t1_ota_manager import (
        PRODUCT_INTENT_REQUEST_SCHEMA,
        T1OtaManager,
    )

    name = "t103-" + secrets.token_hex(6)
    admin = secrets.token_hex(24)
    cfg = Path("infra/n3w-t1/broker/mosquitto.conf").resolve()
    material = make_material(tmp_path, server_name="localhost,DNS:armbian")
    tls = tmp_path / "tls"
    tls.mkdir()
    tls.chmod(0o755)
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

        def sync():
            synchronize_ota_roles(transport, system_id=SYSTEM)

        sync()
        for service, kind, topic in [
            ("manager", "publishClientSend", T1_DISCOVERY[0]),
            (
                "homeassistant",
                "publishClientSend",
                t1_homeassistant_ota_control_topic(SYSTEM),
            ),
        ]:
            plan = build_service_identity_plan(
                system_id=SYSTEM, service=service, generation=1
            )
            transport.execute(
                (
                    {
                        "command": "removeRoleACL",
                        "rolename": plan.role_name,
                        "acltype": kind,
                        "topic": topic,
                    },
                )
            )
        if image := os.getenv("T1_MANAGER_LAB"):
            password = tmp_path / "admin"
            password.write_text(admin)
            password.chmod(0o600)
            address = run(
                "docker",
                "inspect",
                "-f",
                "{{.NetworkSettings.Networks.bridge.IPAddress}}",
                name,
            )
            run(
                "docker",
                "run",
                "--rm",
                "--pull=never",
                "--read-only",
                "--cap-drop=ALL",
                f"--user={os.geteuid()}:{os.getegid()}",
                "--security-opt=no-new-privileges",
                "--add-host=armbian:" + address,
                "-v",
                f"{password}:/run/admin:ro",
                "-v",
                f"{material['ca_cert']}:/run/ca.pem:ro",
                "--entrypoint=python",
                image,
                "-I",
                "-c",
                "from greenhouse_manager.bootstrap.fresh_broker import sync_factory_roles; sync_factory_roles('review03')",
            )
            assert api.DynsecProvisioner(transport).inspect_plan(plan).exact_match
        sync()
        sync()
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
        discovery = Queue()
        ha.on_message = lambda c, u, msg: discovery.put((msg.topic, msg.payload))
        assert sub(ha, "homeassistant/#") == 1
        for topic in T1_DISCOVERY:
            for payload in (b"{}", b""):
                assert pub(m, topic, payload, True) < 128
                assert discovery.get(timeout=4) == (topic, payload)
        assert pub(m, "homeassistant/button/n3w_t1_unknown/config") == 135
        assert pub(m, cmd) == 135
        assert pub(ha, cmd.replace(SYSTEM, "foreign")) == 135
        assert pub(ha, f"gh/v1/{SYSTEM}/control/node/a/ota") == 135
        assert sub(m, cmd.replace(SYSTEM, "foreign")) == 135
        messages = Queue()
        m.on_message = lambda c, u, msg: messages.put(msg)
        ack = Queue()
        m.on_subscribe = lambda c, u, mid, r, p: ack.put(r[0].value)
        m.subscribe(cmd, options=mqtt.SubscribeOptions(qos=1, retainAsPublished=True))
        assert ack.get(timeout=5) == 1
        from greenhouse_manager.runtime.t1_ota_ipc import UnixSocketOtaBridge
        from n3w_t1_core_updater_ha_ipc import (
            HaUsbIpcDispatcher,
            HaUsbIpcExecutor,
            UnixSocketHaOtaServer,
        )
        from n3w_t1_core_updater_ha_usb_state import HaUsbStateStore
        from n3w_t1_core_updater_product_intent import OFFER_SCHEMA, ProductIntents
        from n3w_t1_core_updater_v2_state import V2StateStore
        from test_n3w_t1_core_updater_a2 import NEW, FakeHost, baseline, target
        from test_n3w_t1_core_updater_release_contract import (
            EXPIRY,
            canonical,
            canonical_sha256,
            image_archive,
            sha256_bytes,
            write_install_bundle,
        )

        root = tmp_path / "state"
        proposal, private, release, _ = write_install_bundle(
            root,
            target("manager", sha256_bytes(image_archive(NEW["manager"]))),
            FakeHost().inspect_v2(),
            canonical_sha256(baseline().public()),
            signer,
        )
        path = private / "frontend.json"
        path.write_bytes(
            canonical(
                {
                    "schema": OFFER_SCHEMA,
                    "offer_id": "a" * 64,
                    "expires_at_unix": EXPIRY,
                    "release_id": release.pin.release_id,
                    "target": proposal.public(),
                    "baseline": baseline().public(),
                }
            )
        )
        path.chmod(0o600)
        worker = ProductIntents(V2StateStore(root))
        server = UnixSocketHaOtaServer(
            path=tmp_path / "ipc",
            expected_peer_uid=os.geteuid(),
            dispatcher=HaUsbIpcDispatcher(
                HaUsbIpcExecutor(
                    store=HaUsbStateStore(root), admission_resolver=object()
                )
            ),
        )
        server.start()
        request.addfinalizer(server.stop)
        host = UnixSocketOtaBridge(tmp_path / "ipc")
        assert (
            host.get_product_intent_panel()["offers"]["manager"]["next_action"]
            == "CHECK"
        )
        service = Mock()
        service.settings.system_id = SYSTEM
        service.ota_manager = T1OtaManager(
            installed_version="2026.10.0",
            manifest_provider=Mock(),
            product_intent_provider=host,
        )
        request = json.dumps(
            {
                "schema": PRODUCT_INTENT_REQUEST_SCHEMA,
                "component": "manager",
                "action": "CHECK",
                "offer_id": "a" * 64,
            }
        )
        for retained in (True, False):
            assert pub(ha, cmd, request, retained) == 0
            assert ManagerMqttService._on_ota_message(service, messages.get(timeout=4))
            if retained:
                assert not worker.pending()
        assert worker.pending()
        assert worker._journal()["offers"]["manager:" + "a" * 64]["state"] == "QUEUED"
        assert pub(ha, cmd, b"", True) == 0
        close()
        run("docker", "restart", name)
        port = ready()
        ha = connect(*creds["homeassistant"])
        ha.on_message = lambda c, u, msg: received.put((msg.payload, msg.retain))
        assert sub(ha, state) == 1
        assert received.get(timeout=5) == (b"fixture", True)
        print("TLS, live delivery, HA state denial, reconnect and retained replay OK")
        m = connect(*creds["manager"])
        m.on_message = lambda c, u, msg: received.put(msg.payload)
        assert sub(m, cmd) == 1
        assert pub(ha, cmd, request) == 0
        assert received.get(timeout=4) == request.encode()
    finally:
        close()
        subprocess.run(["docker", "rm", "-f", name], check=False, capture_output=True)
        run("docker", "volume", "rm", volume)


def test_synchronize_ota_roles_idempotent_conflict_and_readback_rollback():
    from greenhouse_manager.bootstrap.fresh_broker import (
        FreshBrokerBootstrapError,
        synchronize_ota_roles,
    )
    from greenhouse_manager.runtime.service_identity_plan import ota_service_acls

    class FakeTransport:
        def __init__(self, *, fail_readback: bool = False, conflict: bool = False):
            self.fail_readback = fail_readback
            self.roles = {}
            self.clients = {}
            self.added = 0
            for service in ("manager", "homeassistant"):
                plan = build_service_identity_plan(system_id=SYSTEM, service=service, generation=1)
                self.clients[plan.username] = {"username": plan.username, "clientid": plan.client_id, "roles": [{"rolename": plan.role_name, "priority": 100}]}
                acls = [
                    {"acltype": a.acl_type, "topic": a.topic, "allow": a.allow, "priority": a.priority}
                    for a in plan.acls
                ]
                self.roles[plan.role_name] = acls
            mgr_plan = build_service_identity_plan(system_id=SYSTEM, service="manager", generation=1)
            ota_topics = {(a.acl_type, a.topic) for a in ota_service_acls(SYSTEM, "manager")}
            self.roles[mgr_plan.role_name] = [
                a for a in self.roles[mgr_plan.role_name]
                if (a["acltype"], a["topic"]) not in ota_topics
            ]
            if conflict:
                first = ota_service_acls(SYSTEM, "manager")[0]
                self.roles[mgr_plan.role_name].append(
                    {"acltype": first.acl_type, "topic": first.topic, "allow": False, "priority": 100}
                )

        def execute(self, commands):
            out = []
            for cmd in commands:
                name = cmd["command"]
                if name == "listClients":
                    out.append({"command": name, "data": {"clients": list(self.clients)}})
                elif name == "listRoles":
                    out.append({"command": name, "data": {"roles": list(self.roles)}})
                elif name == "getDefaultACLAccess":
                    out.append(
                        {
                            "command": name,
                            "data": {
                                "acls": [
                                    {"acltype": "publishClientSend", "allow": False},
                                    {"acltype": "publishClientReceive", "allow": False},
                                    {"acltype": "subscribe", "allow": False},
                                    {"acltype": "unsubscribe", "allow": False},
                                ]
                            },
                        }
                    )
                elif name == "getClient":
                    c = self.clients[cmd["username"]]
                    out.append({"command": name, "data": {"client": c}})
                elif name == "getRole":
                    r = self.roles[cmd["rolename"]]
                    out.append({"command": name, "data": {"role": {"rolename": cmd["rolename"], "acls": list(r)}}})
                elif name == "addRoleACL":
                    self.added += 1
                    if not (self.fail_readback and self.added == 1):
                        self.roles[cmd["rolename"]].append(
                            {"acltype": cmd["acltype"], "topic": cmd["topic"], "allow": cmd["allow"], "priority": cmd["priority"]}
                        )
                    out.append({"command": name})
                elif name == "removeRoleACL":
                    self.roles[cmd["rolename"]] = [
                        a for a in self.roles[cmd["rolename"]]
                        if not (a["acltype"] == cmd["acltype"] and a["topic"] == cmd["topic"])
                    ]
                    out.append({"command": name})
                else:
                    raise AssertionError(name)
            return tuple(out)

    # 1. Conflict fails closed with zero writes.
    t_conflict = FakeTransport(conflict=True)
    with pytest.raises(FreshBrokerBootstrapError, match="ota_role_conflict"):
        synchronize_ota_roles(t_conflict, system_id=SYSTEM)
    assert t_conflict.added == 0

    # 2. Readback failure rolls back every attempted ACL.
    t_rb = FakeTransport(fail_readback=True)
    mgr_role = build_service_identity_plan(system_id=SYSTEM, service="manager", generation=1).role_name
    before = list(t_rb.roles[mgr_role])
    with pytest.raises(FreshBrokerBootstrapError, match="ota_role_readback_failed"):
        synchronize_ota_roles(t_rb, system_id=SYSTEM)
    assert t_rb.roles[mgr_role] == before

    # 3. Normal sync adds missing ACLs once; rerun is a no-op.
    t_ok = FakeTransport()
    synchronize_ota_roles(t_ok, system_id=SYSTEM)
    first_added = t_ok.added
    assert first_added > 0
    synchronize_ota_roles(t_ok, system_id=SYSTEM)
    assert t_ok.added == first_added
