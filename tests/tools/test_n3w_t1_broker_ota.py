"""Run via pytest -s using PYTHONPATH=.:tools:tests/tools. Loopback lab only."""

import json
import os
import secrets
import subprocess
import sys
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
from test_n3w_t1_core_updater_ha_recovery_deploy import factory  # noqa: F401
from test_n3w_t1_core_updater_release_contract import signer  # noqa: F401

IMAGE = os.getenv(
    "T1_BROKER_IMAGE",
    "sha256:ceaa1d541610ed761c1399787c4108d4cfa6eec6a28bdefe4d169c9d675d18ee",
)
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
    diff_first = synchronize_ota_roles(t_ok, system_id=SYSTEM)
    first_added = t_ok.added
    assert first_added > 0
    assert diff_first["secret_values_included"] is False
    assert len(diff_first["roles"]["manager"]["added_acls"]) == first_added
    assert len(diff_first["roles"]["homeassistant"]["added_acls"]) == 0
    diff_second = synchronize_ota_roles(t_ok, system_id=SYSTEM)
    assert t_ok.added == first_added
    assert diff_second["roles"]["manager"]["added_acls"] == []
    assert diff_second["roles"]["homeassistant"]["added_acls"] == []


def test_plan_and_rollback_ota_roles_preserves_preexisting_n3l_and_guards_drift():
    import copy

    from greenhouse_manager.bootstrap.fresh_broker import (
        OTA_ROLE_DIFF_SCHEMA,
        FreshBrokerBootstrapError,
        OtaRoleRollbackDriftError,
        plan_ota_role_sync,
        rollback_ota_roles,
        synchronize_ota_roles,
    )
    from greenhouse_manager.runtime.service_identity_plan import ota_service_acls

    class RichFakeTransport:
        def __init__(self, *, mode: str = "legacy"):
            self.roles = {}
            self.clients = {}
            self.removed_calls = []
            self.added_calls = []
            for service in ("manager", "homeassistant"):
                plan = build_service_identity_plan(
                    system_id=SYSTEM,
                    service=service,
                    generation=1,
                    include_n3l_gateway_acls=(service == "manager"),
                    include_n3l_control_acls=True,
                )
                self.clients[plan.username] = {
                    "username": plan.username,
                    "clientid": plan.client_id,
                    "roles": [{"rolename": plan.role_name, "priority": 100}],
                }
                acls = [
                    {
                        "acltype": a.acl_type,
                        "topic": a.topic,
                        "allow": a.allow,
                        "priority": a.priority,
                    }
                    for a in plan.acls
                ]
                ota_list = list(ota_service_acls(SYSTEM, service))
                if mode == "legacy":
                    drop = {(a.acl_type, a.topic) for a in ota_list}
                    acls = [a for a in acls if (a["acltype"], a["topic"]) not in drop]
                elif mode == "partial" and service == "manager":
                    # Keep first 3 OTA ACLs pre-existing, drop the remaining 11.
                    drop = {(a.acl_type, a.topic) for a in ota_list[3:]}
                    acls = [a for a in acls if (a["acltype"], a["topic"]) not in drop]
                elif mode == "partial" and service == "homeassistant":
                    drop = {(a.acl_type, a.topic) for a in ota_list}
                    acls = [a for a in acls if (a["acltype"], a["topic"]) not in drop]
                self.roles[plan.role_name] = acls

        def snapshot(self):
            return {
                name: {
                    (a["acltype"], a["topic"], a["allow"], a["priority"]) for a in acls
                }
                for name, acls in self.roles.items()
            }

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
                                    {"acltype": "unsubscribe", "allow": True},
                                ]
                            },
                        }
                    )
                elif name == "getClient":
                    out.append({"command": name, "data": {"client": self.clients[cmd["username"]]}})
                elif name == "getRole":
                    out.append(
                        {
                            "command": name,
                            "data": {
                                "role": {
                                    "rolename": cmd["rolename"],
                                    "acls": list(self.roles[cmd["rolename"]]),
                                }
                            },
                        }
                    )
                elif name == "addRoleACL":
                    self.added_calls.append(dict(cmd))
                    self.roles[cmd["rolename"]].append(
                        {
                            "acltype": cmd["acltype"],
                            "topic": cmd["topic"],
                            "allow": cmd["allow"],
                            "priority": cmd["priority"],
                        }
                    )
                    out.append({"command": name})
                elif name == "removeRoleACL":
                    self.removed_calls.append(dict(cmd))
                    self.roles[cmd["rolename"]] = [
                        a
                        for a in self.roles[cmd["rolename"]]
                        if not (a["acltype"] == cmd["acltype"] and a["topic"] == cmd["topic"])
                    ]
                    out.append({"command": name})
                else:
                    raise AssertionError(name)
            return tuple(out)

    # 1. Legacy roles + N3-L custom ACLs: sync adds [14, 1], rollback restores exact original including N3-L.
    t_legacy = RichFakeTransport(mode="legacy")
    before_legacy = t_legacy.snapshot()
    diff_legacy = plan_ota_role_sync(t_legacy, system_id=SYSTEM)
    assert diff_legacy["schema"] == OTA_ROLE_DIFF_SCHEMA
    assert diff_legacy["secret_values_included"] is False
    assert len(diff_legacy["roles"]["manager"]["added_acls"]) == 14
    assert len(diff_legacy["roles"]["homeassistant"]["added_acls"]) == 1
    assert len(diff_legacy["roles"]["manager"]["existing_ota_acls"]) == 0
    synchronize_ota_roles(t_legacy, system_id=SYSTEM, expected_diff=diff_legacy)
    rb = rollback_ota_roles(t_legacy, system_id=SYSTEM, role_diff=diff_legacy)
    assert rb["restored"] is True
    assert rb["removed_counts"] == {"manager": 14, "homeassistant": 1}
    assert t_legacy.snapshot() == before_legacy

    # 2. Already-authorized host (0 delta): rollback executes ZERO removeRoleACL and preserves all ACLs.
    t_full = RichFakeTransport(mode="full")
    before_full = t_full.snapshot()
    diff_full = synchronize_ota_roles(t_full, system_id=SYSTEM)
    assert diff_full["roles"]["manager"]["added_acls"] == []
    assert diff_full["roles"]["homeassistant"]["added_acls"] == []
    assert len(diff_full["roles"]["manager"]["existing_ota_acls"]) == 14
    assert len(diff_full["roles"]["homeassistant"]["existing_ota_acls"]) == 1
    rb_full = rollback_ota_roles(t_full, system_id=SYSTEM, role_diff=diff_full)
    assert rb_full["restored"] is True
    assert rb_full["removed_counts"] == {"manager": 0, "homeassistant": 0}
    assert t_full.removed_calls == []
    assert t_full.snapshot() == before_full

    # 3. Partial pre-existing OTA ACLs + N3-L: only newly added [11, 1] are removed.
    t_partial = RichFakeTransport(mode="partial")
    before_partial = t_partial.snapshot()
    diff_partial = synchronize_ota_roles(t_partial, system_id=SYSTEM)
    assert len(diff_partial["roles"]["manager"]["existing_ota_acls"]) == 3
    assert len(diff_partial["roles"]["manager"]["added_acls"]) == 11
    assert len(diff_partial["roles"]["homeassistant"]["added_acls"]) == 1
    rb_partial = rollback_ota_roles(t_partial, system_id=SYSTEM, role_diff=diff_partial)
    assert rb_partial["removed_counts"] == {"manager": 11, "homeassistant": 1}
    assert t_partial.snapshot() == before_partial

    # 4. External concurrent drift: extra ACL added / original ACL removed / added ACL removed -> zero blind deletes.
    mgr_role = build_service_identity_plan(system_id=SYSTEM, service="manager", generation=1).role_name
    for drift_kind in ("extra_acl", "removed_original", "removed_added"):
        t_drift = RichFakeTransport(mode="legacy")
        diff_d = synchronize_ota_roles(t_drift, system_id=SYSTEM)
        if drift_kind == "extra_acl":
            t_drift.roles[mgr_role].append(
                {"acltype": "publishClientSend", "topic": "custom/external/topic", "allow": True, "priority": 100}
            )
        elif drift_kind == "removed_original":
            t_drift.roles[mgr_role] = [
                a for a in t_drift.roles[mgr_role]
                if a["topic"] != "gh/bootstrap/v1/node/+/hello"
            ]
        else:
            first_added = diff_d["roles"]["manager"]["added_acls"][0]
            t_drift.roles[mgr_role] = [
                a for a in t_drift.roles[mgr_role]
                if not (a["acltype"] == first_added["acltype"] and a["topic"] == first_added["topic"])
            ]
        drifted_before = t_drift.snapshot()
        with pytest.raises(OtaRoleRollbackDriftError, match="ota_role_external_drift") as exc_info:
            rollback_ota_roles(t_drift, system_id=SYSTEM, role_diff=diff_d, allow_partial_applied=False)
        assert exc_info.value.report["secret_values_included"] is False
        assert "manager" in exc_info.value.report["roles"]
        assert t_drift.removed_calls == []
        assert t_drift.snapshot() == drifted_before

    # 5. Crash recovery (allow_partial_applied=True): partial subset cleanly rolled back.
    t_crash = RichFakeTransport(mode="legacy")
    before_crash = t_crash.snapshot()
    diff_crash = plan_ota_role_sync(t_crash, system_id=SYSTEM)
    for item in diff_crash["roles"]["manager"]["added_acls"][:4]:
        t_crash.roles[mgr_role].append(dict(item))
    rb_crash = rollback_ota_roles(t_crash, system_id=SYSTEM, role_diff=diff_crash, allow_partial_applied=True)
    assert rb_crash["removed_counts"] == {"manager": 4, "homeassistant": 0}
    assert t_crash.snapshot() == before_crash

    # 6. TOCTOU drift between plan and apply fails before any addRoleACL.
    t_toctou = RichFakeTransport(mode="legacy")
    diff_toctou = plan_ota_role_sync(t_toctou, system_id=SYSTEM)
    t_toctou.roles[mgr_role].append(
        {"acltype": "publishClientSend", "topic": "custom/concurrent/topic", "allow": True, "priority": 100}
    )
    with pytest.raises(OtaRoleRollbackDriftError, match="ota_role_external_drift"):
        synchronize_ota_roles(t_toctou, system_id=SYSTEM, expected_diff=diff_toctou)
    assert t_toctou.added_calls == []

    # 7. Tampered diff trying to remove a non-OTA ACL is rejected before any DynSec mutation.
    t_tamper = RichFakeTransport(mode="full")
    diff_tamper = copy.deepcopy(plan_ota_role_sync(t_tamper, system_id=SYSTEM))
    non_ota = {
        "acltype": "publishClientSend",
        "topic": f"gh/v1/{SYSTEM}/state/#",
        "allow": True,
        "priority": 100,
    }
    diff_tamper["roles"]["manager"]["original_acls"] = [
        a for a in diff_tamper["roles"]["manager"]["original_acls"] if a != non_ota
    ]
    diff_tamper["roles"]["manager"]["added_acls"].append(non_ota)
    with pytest.raises(FreshBrokerBootstrapError, match="ota_role_diff_invalid"):
        rollback_ota_roles(t_tamper, system_id=SYSTEM, role_diff=diff_tamper)
    assert t_tamper.removed_calls == []


@pytest.mark.skipif(
    not os.getenv("T1_BROKER_LAB"), reason="requires isolated AMD64 broker"
)
def test_broker_kf190_live_dynsec_activation_rollback_and_replay(tmp_path, signer, request, monkeypatch):  # noqa: F811
    """Real Mosquitto 2.1.2-alpine + DynSec E2E verification for KF-190."""
    import base64
    import stat
    from types import SimpleNamespace

    import n3w_t1_core_updater_bootstrap as boot
    import n3w_t1_core_updater_ha_recovery_deploy as deploy
    import n3w_t1_core_updater_self_update as updater
    import n3w_t1_core_updater_signed_release as business
    import test_n3w_t1_core_updater_ha_recovery_deploy as deploy_tests
    from greenhouse_manager.bootstrap.fresh_broker import (
        plan_ota_role_sync,
        rollback_ota_roles,
        synchronize_ota_roles,
    )
    from greenhouse_manager.runtime.ha_update import HomeAssistantUpdateSurface
    from greenhouse_manager.runtime.mqtt_service import ManagerMqttService
    from greenhouse_manager.runtime.service_identity_plan import (
        T1_DISCOVERY,
        ota_service_acls,
    )
    from greenhouse_manager.runtime.t1_ota_ipc import UnixSocketOtaBridge
    from greenhouse_manager.runtime.t1_ota_manager import (
        PRODUCT_INTENT_REQUEST_SCHEMA,
        T1OtaManager,
    )
    from n3w_t1_core_updater_common import UpdaterError
    from n3w_t1_core_updater_ha_ipc import (
        IPC_SOCKET,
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
        make_signer,
        sha256_bytes,
        write_install_bundle,
    )

    system_id = "fixture"
    name = "t1kf190-" + secrets.token_hex(6)
    admin = secrets.token_hex(24)
    cfg = Path("infra/n3w-t1/broker/mosquitto.conf").resolve()
    tls_work = tmp_path / "tls-work"
    tls_work.mkdir()
    material = make_material(tls_work, server_name="localhost,DNS:armbian")
    tls = tmp_path / "tls"
    tls.mkdir()
    tls.chmod(0o755)
    for k, f in [("server_cert", "server.pem"), ("server_key", "server.key"), ("ca_cert", "ca.pem")]:
        (tls / f).write_bytes(material[k].read_bytes())
        (tls / f).chmod(0o644)
    volume = run("docker", "volume", "create")
    clients = []

    def connect(user, secret, identifier):
        client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, identifier, protocol=mqtt.MQTTv5)
        client.username_pw_set(user, secret)
        clients.append(client)
        client.tls_set(ca_certs=str(material["ca_cert"]))
        conn = Queue()
        client.on_connect = lambda c, u, f, r, p: conn.put(r.value)
        client.connect("localhost", port)
        client.loop_start()
        assert conn.get(timeout=5) == 0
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

    def build_factory_host(case_dir: Path):
        case_dir.mkdir(parents=True, exist_ok=True)
        head = subprocess.check_output(("git", "rev-parse", "HEAD"), cwd=deploy_tests.REPO, text=True).strip()
        folder = case_dir / "factory"
        image = "sha256:" + "a" * 64
        digest = deploy.build_factory(deploy_tests.REPO, head, folder, image)
        policy = case_dir / "authority.json"

        def key():
            return base64.b64encode(make_signer(case_dir)[0]).decode()

        policy.write_text(json.dumps({
            "schema": deploy.FACTORY_SCHEMA, "source_head": head, "manifest_sha256": digest,
            "updater_version": "0.2.0",
            "updater_trust": {"schema": updater.TRUST_SCHEMA, "public_key_der_base64": key()},
            "business_trust": {"schema": business.TRUST_SCHEMA, "public_key_der_base64": key(),
                               "base_url": "https://example.org/releases", "minimum_index_sequence": 7},
        }))
        policy.chmod(0o600)
        root = case_dir / "host"
        root.mkdir()
        active = root / deploy.COMPOSE.relative_to("/")
        active.parent.mkdir(parents=True)
        base_compose = (deploy_tests.REPO / deploy.BASE_COMPOSE).read_bytes()
        active.write_bytes(base_compose)
        config_path = root / deploy.ACTIVE_HA_CONFIG.removeprefix("/")
        config_path.parent.mkdir(parents=True)
        config_path.write_bytes((deploy_tests.REPO / deploy.BASE_HA_CONFIG).read_bytes())
        config_path.chmod(0o644)
        ref = "local/n3w-homeassistant:2026.10.0-01234567"
        env_path = root / deploy.COMPOSE_ENV.relative_to("/")
        env_path.write_text(
            f"GH_HOMEASSISTANT_IMAGE={ref}\nGH_MANAGER_IMAGE=local/greenhouse-manager:fixture\n"
            f"GH_SYSTEM_ID={system_id}\nGH_BROKER_IMAGE=local/n3w-mosquitto:fixture\n"
            "GH_MQTT_USERNAME=fixture\nGH_MQTT_CLIENT_ID=fixture\nGH_N3W_PAIRING_MANAGER_ID=fixture\n"
            "GH_N3W_PROVISIONING_USERNAME=provision\nGH_N3W_PROVISIONING_CLIENT_ID=provision\n"
        )
        original_env = env_path.read_bytes()

        def render(path, *, predecessor_version=None):
            env = {"PATH": os.environ["PATH"], "HOME": os.environ["HOME"]}
            if predecessor_version:
                env["GH_N3W_T1_OTA_INSTALLED_VERSION"] = predecessor_version
            return json.loads(subprocess.check_output((
                "docker", "compose", "--env-file", str(env_path), "--profile", "*", "-f", str(path),
                "config", "--format", "json",
            ), env=env))

        units = deploy_tests.Systemd(root)
        sock = root / IPC_SOCKET.relative_to("/")
        sock.parent.mkdir(parents=True)
        sock.parent.chmod(0o755)
        sock.touch()
        started_units = set()

        def systemctl(*args, **kwargs):
            if args[0] == "enable":
                units.enabled.add(args[1])
            elif args[0] == "start":
                started_units.update(args[1:])
            elif args[0] == "show":
                if deploy.IPC_SERVICE_UNIT in args:
                    return "Type=notify\nActiveState=active\nSubState=running\nResult=success\nMainPID=4242\n"
                return "listening"
            else:
                return units(*args, **kwargs)

        binding = {"images": {n: {"reference": spec["image"]} for n, spec in render(active)["services"].items()}}
        proof = SimpleNamespace(verdict="FAIL", sha256="a" * 64)
        events = []
        runtime = SimpleNamespace(
            _runtime=lambda n: {"image_ref": ref, "image_id": image},
            image_binding_modes_v2=lambda: {"homeassistant": "dynamic"},
            capture_start_binding=lambda doc: binding,
            candidate_manager_monitoring_self_test_available=lambda: True,
            stop_services=lambda: events.append("stop"),
            start_services=lambda **opts: events.append("start"),
            _replace_product_file=lambda path, data, **opts: path.write_bytes(data),
            acceptance_observer=lambda: SimpleNamespace(run_monitoring_self_test=lambda: proof),
        )
        return SimpleNamespace(
            folder=folder, policy=policy, root=root, image=image, active=active,
            base_compose=base_compose, env_path=env_path, original_env=original_env,
            sock=sock, systemctl=systemctl, render=render, runtime=runtime,
            proof=proof, events=events,
        )

    try:
        run(
            "docker", "run", "--rm", "-i", "--network", "none",
            "-v", volume + ":/mosquitto/data", IMAGE,
            "mosquitto_ctrl", "dynsec", "init", "/mosquitto/data/dynamic-security.json", "admin",
            input=admin + "\n" + admin + "\n",
        )
        run(
            "docker", "run", "-d", "--name", name, "-p", "127.0.0.1::8883",
            "-v", volume + ":/mosquitto/data",
            "-v", str(cfg) + ":/mosquitto/config/mosquitto.conf:ro",
            "-v", str(tls) + ":/mosquitto/tls:ro",
            IMAGE,
        )

        def ready():
            for _ in range(60):
                raw = run("docker", "port", name, "8883")
                if raw:
                    n = int(raw.rsplit(":", 1)[1])
                    try:
                        load_tool()._probe_verified("127.0.0.1", n, "localhost", material["ca_cert"])
                        return n
                    except RuntimeError:
                        pass
                time.sleep(0.1)
            raise RuntimeError("loopback TLS not ready")

        port = ready()
        ctl = connect("admin", admin, "kf190admin")
        transport = api.PahoDynsecTransport(ctl)
        ctl.on_message = transport.on_message
        creds = {}
        plans = {}
        for service in ("manager", "homeassistant", "provisioning"):
            plan = build_service_identity_plan(
                system_id=system_id,
                service=service,
                generation=1,
                include_n3l_gateway_acls=(service == "manager"),
                include_n3l_control_acls=(service in ("manager", "homeassistant")),
            )
            plans[service] = plan
            pw = secrets.token_hex(24)
            creds[service] = (plan.username, pw, plan.client_id)
            if service == "manager":
                transport.execute(api.baseline_commands(plan))
            api.DynsecProvisioner(transport).provision(
                plan, ServiceCredentials(plan.username, plan.client_id, 1, pw)
            )

        def snapshot():
            out = []
            for svc in ("manager", "homeassistant"):
                reply = transport.execute(({"command": "getRole", "rolename": plans[svc].role_name},))[0]
                role = api.DynsecProvisioner._detail(reply, nested_key="role")
                out.append(set(api.DynsecProvisioner._acl_bindings(role["acls"])))
            return out

        fresh_with_n3l = snapshot()
        real_lstat = Path.lstat
        active_socks = set()
        monkeypatch.setattr(
            Path, "lstat",
            lambda p: SimpleNamespace(
                st_mode=stat.S_IFSOCK | 0o660, st_uid=os.geteuid(), st_gid=deploy.MANAGER_PEER_UID,
            ) if p in active_socks else real_lstat(p),
        )
        monkeypatch.setattr(boot.HostRuntime, "_run", staticmethod(lambda *a, **kw: None))

        def plan_cb(img, sid):
            return plan_ota_role_sync(transport, system_id=sid)

        def sync_cb(img, sid):
            return synchronize_ota_roles(transport, system_id=sid)

        def rollback_cb(img, sid, diff, *, allow_partial_applied=False):
            return rollback_ota_roles(transport, system_id=sid, role_diff=diff, allow_partial_applied=allow_partial_applied)

        # Case 1: Already-authorized host with custom N3-L ACLs (0 delta) -> activation failure removes 0 ACLs.
        h1 = build_factory_host(tmp_path / "case1_already_auth")
        active_socks.add(h1.sock)
        with pytest.raises(UpdaterError, match="monitoring_self_test_failed"):
            deploy.install_factory(
                h1.folder, h1.policy, root=h1.root, machine="arm64", runtime=h1.runtime,
                systemctl=h1.systemctl, render=h1.render,
                plan_roles=plan_cb, sync_roles=sync_cb, rollback_roles=rollback_cb,
            )
        assert snapshot() == fresh_with_n3l
        assert not (h1.root / deploy.STATE_ROOT_V2.relative_to("/") / deploy.FACTORY_ROLE_DIFF_RECORD).exists()

        # Case 2: Legacy host (strip all 14+1 OTA ACLs, keep N3-L ACLs) -> failure restores [0, 0] delta, then retry succeeds.
        for svc in ("manager", "homeassistant"):
            for acl in ota_service_acls(system_id, svc):
                transport.execute(({"command": "removeRoleACL", "rolename": plans[svc].role_name,
                                    "acltype": acl.acl_type, "topic": acl.topic},))
        before_legacy = snapshot()
        assert [len(x - y) for x, y in zip(fresh_with_n3l, before_legacy)] == [14, 1]

        h2 = build_factory_host(tmp_path / "case2_legacy")
        active_socks.add(h2.sock)
        with pytest.raises(UpdaterError, match="monitoring_self_test_failed"):
            deploy.install_factory(
                h2.folder, h2.policy, root=h2.root, machine="arm64", runtime=h2.runtime,
                systemctl=h2.systemctl, render=h2.render,
                plan_roles=plan_cb, sync_roles=sync_cb, rollback_roles=rollback_cb,
            )
        after_legacy_fail = snapshot()
        assert [len(x - y) for x, y in zip(after_legacy_fail, before_legacy)] == [0, 0]
        assert after_legacy_fail == before_legacy
        assert h2.active.read_bytes() == h2.base_compose
        assert h2.env_path.read_bytes() == h2.original_env
        assert not (h2.root / deploy.STATE_ROOT_V2.relative_to("/") / deploy.FACTORY_ROLE_DIFF_RECORD).exists()

        # Case 3: Partial pre-existing OTA ACLs + N3-L -> only newly added subset rolled back.
        pre_existing_subset = list(ota_service_acls(system_id, "manager"))[:3]
        for acl in pre_existing_subset:
            transport.execute(({"command": "addRoleACL", "rolename": plans["manager"].role_name,
                                "acltype": acl.acl_type, "topic": acl.topic,
                                "allow": acl.allow, "priority": acl.priority},))
        before_partial = snapshot()
        h3 = build_factory_host(tmp_path / "case3_partial")
        active_socks.add(h3.sock)
        with pytest.raises(UpdaterError, match="monitoring_self_test_failed"):
            deploy.install_factory(
                h3.folder, h3.policy, root=h3.root, machine="arm64", runtime=h3.runtime,
                systemctl=h3.systemctl, render=h3.render,
                plan_roles=plan_cb, sync_roles=sync_cb, rollback_roles=rollback_cb,
            )
        assert snapshot() == before_partial

        # Case 4: External concurrent modification during activation failure -> refuses blind delete, preserves diff.
        h4 = build_factory_host(tmp_path / "case4_drift")
        active_socks.add(h4.sock)
        external_topic = f"gh/v1/{system_id}/custom/concurrent"
        orig_self_test = h4.runtime.acceptance_observer

        def drift_during_monitoring():
            transport.execute(({"command": "addRoleACL", "rolename": plans["manager"].role_name,
                                "acltype": "publishClientSend", "topic": external_topic,
                                "allow": True, "priority": 100},))
            return orig_self_test()

        h4.runtime.acceptance_observer = drift_during_monitoring
        with pytest.raises(UpdaterError, match="factory_role_external_drift") as drift_err:
            deploy.install_factory(
                h4.folder, h4.policy, root=h4.root, machine="arm64", runtime=h4.runtime,
                systemctl=h4.systemctl, render=h4.render,
                plan_roles=plan_cb, sync_roles=sync_cb, rollback_roles=rollback_cb,
            )
        assert getattr(drift_err.value, "drift_report", None) is not None
        assert (h4.root / deploy.STATE_ROOT_V2.relative_to("/") / deploy.FACTORY_ROLE_DIFF_RECORD).is_file()
        # External ACL was NOT blind-deleted!
        assert any(t == external_topic for _, t, _, _ in snapshot()[0])
        # Clean up external ACL and verify re-entry cleanly reconciles the persisted diff back to before_partial.
        transport.execute(({"command": "removeRoleACL", "rolename": plans["manager"].role_name,
                            "acltype": "publishClientSend", "topic": external_topic},))
        h4.runtime.acceptance_observer = orig_self_test
        h4.proof.verdict = "PASS"
        assert deploy.install_factory(
            h4.folder, h4.policy, root=h4.root, machine="arm64", runtime=h4.runtime,
            systemctl=h4.systemctl, render=h4.render,
            plan_roles=plan_cb, sync_roles=sync_cb, rollback_roles=rollback_cb,
        )["status"] == "CANDIDATE_RUNTIME_ACTIVATED"
        assert snapshot() == fresh_with_n3l
        assert not (h4.root / deploy.STATE_ROOT_V2.relative_to("/") / deploy.FACTORY_ROLE_DIFF_RECORD).exists()

        # Case 5: Live MQTT 5 permissions on all 11 generated discovery topics + restart + replay/non-reuse.
        surface = HomeAssistantUpdateSurface(system_id)
        generated_discovery = [
            surface.update_discovery_topic,
            surface.prepare_discovery_topic,
            surface.product_discovery_topic,
            *(msg.topic for msg in surface._product_actions(None, None)),
        ]
        assert len(generated_discovery) == 11
        assert tuple(generated_discovery) == T1_DISCOVERY

        m = connect(*creds["manager"])
        ha = connect(*creds["homeassistant"])
        state_topic = f"gh/v1/{system_id}/state/t1/homeassistant/ota"
        cmd_topic = t1_homeassistant_ota_control_topic(system_id)

        discovery_q = Queue()
        ha.on_message = lambda c, u, msg: discovery_q.put((msg.topic, msg.payload))
        assert sub(ha, "homeassistant/#") == 1
        for topic in generated_discovery:
            for payload in (b"{}", b""):
                assert pub(m, topic, payload, True) < 128
                assert discovery_q.get(timeout=4) == (topic, payload)

        # Negative authorization checks.
        assert pub(ha, state_topic) == 135
        assert pub(m, "homeassistant/button/n3w_t1_unknown/config") == 135
        assert pub(m, cmd_topic) == 135
        assert pub(ha, cmd_topic.replace(system_id, "foreign")) == 135
        assert pub(ha, f"gh/v1/{system_id}/control/node/unrelated/ota") == 135
        assert sub(m, cmd_topic.replace(system_id, "foreign")) == 135

        # MQTT 5 retainAsPublished preserves retain flag; Manager rejects retained command, accepts non-retained once.
        messages = Queue()
        m.on_message = lambda c, u, msg: messages.put(msg)
        sub_ack = Queue()
        m.on_subscribe = lambda c, u, mid, r, p: sub_ack.put(r[0].value)
        m.subscribe(cmd_topic, options=mqtt.SubscribeOptions(qos=1, retainAsPublished=True))
        assert sub_ack.get(timeout=5) == 1

        state_root = tmp_path / "ota-state"
        proposal, private, release, _ = write_install_bundle(
            state_root,
            target("manager", sha256_bytes(image_archive(NEW["manager"]))),
            FakeHost().inspect_v2(),
            canonical_sha256(baseline().public()),
            signer,
        )
        offer_path = private / "frontend.json"
        offer_id = "b" * 64
        offer_path.write_bytes(canonical({
            "schema": OFFER_SCHEMA,
            "offer_id": offer_id,
            "expires_at_unix": EXPIRY,
            "release_id": release.pin.release_id,
            "target": proposal.public(),
            "baseline": baseline().public(),
        }))
        offer_path.chmod(0o600)
        worker = ProductIntents(V2StateStore(state_root))
        server = UnixSocketHaOtaServer(
            path=tmp_path / "kf190-ipc",
            expected_peer_uid=os.geteuid(),
            dispatcher=HaUsbIpcDispatcher(
                HaUsbIpcExecutor(store=HaUsbStateStore(state_root), admission_resolver=object())
            ),
        )
        server.start()
        request.addfinalizer(server.stop)
        host_bridge = UnixSocketOtaBridge(tmp_path / "kf190-ipc")
        service = Mock()
        service.settings.system_id = system_id
        service.ota_manager = T1OtaManager(
            installed_version="2026.10.0",
            manifest_provider=Mock(),
            product_intent_provider=host_bridge,
        )
        req_payload = json.dumps({
            "schema": PRODUCT_INTENT_REQUEST_SCHEMA,
            "component": "manager",
            "action": "CHECK",
            "offer_id": offer_id,
        })
        assert pub(ha, cmd_topic, req_payload, True) == 0
        retained_msg = messages.get(timeout=4)
        assert retained_msg.retain is True
        assert ManagerMqttService._on_ota_message(service, retained_msg)
        assert not worker.pending()
        assert pub(ha, cmd_topic, req_payload, False) == 0
        live_msg = messages.get(timeout=4)
        assert live_msg.retain is False
        assert ManagerMqttService._on_ota_message(service, live_msg)
        assert worker.pending() is True
        journal_before_restart = worker._journal()
        assert journal_before_restart["offers"]["manager:" + offer_id]["state"] == "QUEUED"
        assert pub(ha, cmd_topic, b"", True) == 0

        # Restart broker, verify re-delivery of same offer/authorization does NOT create duplicate or reuse offer.
        close()
        run("docker", "restart", name)
        port = ready()
        m = connect(*creds["manager"])
        ha = connect(*creds["homeassistant"])
        replay_q = Queue()
        m.on_message = lambda c, u, msg: replay_q.put(msg)
        sub_ack2 = Queue()
        m.on_subscribe = lambda c, u, mid, r, p: sub_ack2.put(r[0].value)
        m.subscribe(cmd_topic, options=mqtt.SubscribeOptions(qos=1, retainAsPublished=True))
        assert sub_ack2.get(timeout=5) == 1
        assert pub(ha, cmd_topic, req_payload, False) == 0
        replayed_msg = replay_q.get(timeout=4)
        assert replayed_msg.payload == req_payload.encode()
        assert ManagerMqttService._on_ota_message(service, replayed_msg)
        # Still exactly one queued entry for this offer (no duplicate / no authorization reuse).
        assert worker.pending() is True
        assert worker._journal() == journal_before_restart
        assert list(worker._journal()["offers"].keys()) == ["manager:" + offer_id]
    finally:
        close()
        subprocess.run(["docker", "rm", "-f", name], check=False, capture_output=True)
        run("docker", "volume", "rm", volume)


@pytest.mark.skipif(
    not os.getenv("T1_BROKER_LAB"), reason="requires isolated AMD64 broker"
)
def test_verify01_check_delivery_failed_activation_restores_both_roles(
    factory, signer, request, tmp_path, monkeypatch  # noqa: F811
):
    """Full-assertion minimal adaptation of verify-01/check_delivery.py against live Mosquitto DynSec."""
    import test_n3w_t1_core_updater_ha_recovery_deploy as harness
    from greenhouse_manager.bootstrap import fresh_broker
    from greenhouse_manager.runtime.service_identity_plan import ota_service_acls

    assert os.getenv("T1_BROKER_LAB") == "1"
    monkeypatch.setattr(sys.modules[__name__], "SYSTEM", "fixture")
    deploy = harness.deploy
    plan_roles = fresh_broker.plan_ota_role_sync
    sync = fresh_broker.synchronize_ota_roles
    rollback_roles = fresh_broker.rollback_ota_roles
    install = deploy.install_factory
    observed = []

    def exercise(transport, *, system_id):
        if observed:
            return sync(transport, system_id=system_id)
        plans = [
            build_service_identity_plan(system_id=system_id, service=s, generation=1)
            for s in ("manager", "homeassistant")
        ]

        def snapshot():
            result = []
            for plan in plans:
                reply = transport.execute(
                    ({"command": "getRole", "rolename": plan.role_name},)
                )[0]
                role = api.DynsecProvisioner._detail(reply, nested_key="role")
                result.append(set(api.DynsecProvisioner._acl_bindings(role["acls"])))
            return result

        fresh = snapshot()
        for plan in plans:
            for acl in ota_service_acls(system_id, plan.service):
                transport.execute(
                    (
                        {
                            "command": "removeRoleACL",
                            "rolename": plan.role_name,
                            "acltype": acl.acl_type,
                            "topic": acl.topic,
                        },
                    )
                )
        before = snapshot()
        assert [len(x) for x in before] == [17, 9]

        def wrapped(*args, **kw):
            fake = kw["sync_roles"]

            def real_plan(image, sid):
                assert sid == system_id
                return plan_roles(transport, system_id=sid)

            def real_sync(image, sid):
                fake(image, sid)
                assert sid == system_id
                diff = sync(transport, system_id=sid)
                assert snapshot() == fresh
                return diff

            def real_rollback(image, sid, role_diff, *, allow_partial_applied=False):
                assert sid == system_id
                return rollback_roles(
                    transport,
                    system_id=sid,
                    role_diff=role_diff,
                    allow_partial_applied=allow_partial_applied,
                )

            kw["plan_roles"] = real_plan
            kw["sync_roles"] = real_sync
            kw["rollback_roles"] = real_rollback
            try:
                return install(*args, **kw)
            except deploy.UpdaterError as exc:
                assert "monitoring_self_test_failed" in str(exc)
                after = snapshot()
                observed.append([len(x - y) for x, y in zip(after, before)])
                raise

        with monkeypatch.context() as ctx:
            ctx.setattr(deploy, "install_factory", wrapped)
            harness.test_empty_factory_composes_and_retries_with_real_manager(
                factory, ctx, True
            )
        assert snapshot() == fresh

    monkeypatch.setattr(fresh_broker, "synchronize_ota_roles", exercise)
    test_broker(tmp_path, signer, request)
    assert observed == [[0, 0]], "unexpected ACL residue after activation failure"
