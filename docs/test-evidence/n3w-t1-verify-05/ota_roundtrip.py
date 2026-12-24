"""[GPT] Loopback TLS + Unix IPC. Synthetic distribution and simulated execution only."""
import json
import os
import threading
from queue import Queue
from unittest.mock import Mock

import pytest
import test_n3w_t1_broker_ota as lab
import test_n3w_t1_core_updater_release_contract as release
import n3w_t1_core_updater_ha_ipc as ipc
from n3w_t1_core_updater_product_intent import ProductIntents
from n3w_t1_core_updater_v2_state import V2StateStore
from greenhouse_manager.runtime.t1_ota_ipc import UnixSocketOtaBridge
from greenhouse_manager.runtime.t1_ota_manager import T1OtaManager, PRODUCT_INTENT_REQUEST_SCHEMA
from greenhouse_manager.runtime.mqtt_service import ManagerMqttService


@pytest.mark.parametrize("part", ["manager", "broker"])
@pytest.mark.parametrize("outcome", ["commit", "rollback"])
def test_lost_response(tmp_path, monkeypatch, request, capsys, caplog, part, outcome):
    assert os.environ.get("T1_BROKER_LAB") and not os.environ.get("T1_MANAGER_LAB")
    topic = lab.t1_homeassistant_ota_control_topic(lab.SYSTEM)
    publish, subscribe = lab.mqtt.Client.publish, lab.mqtt.Client.subscribe
    original = ipc.HaUsbIpcDispatcher.handle
    real_dispatch = ProductIntents.dispatch
    receivers, deliveries, stops = [], [], []
    inbox = Queue()

    def sub(client, name, *args, **kwargs):
        if name == topic and "options" in kwargs:
            receivers.append(client)
        return subscribe(client, name, *args, **kwargs)

    def dispatch(worker, host):
        try:
            return real_dispatch(worker, host)
        finally:
            stops.append(host.events.count("quiesce:manager") if part == "manager" else host.quiesce_calls)

    def exercise(ha):
        manager, = receivers
        manager.message_callback_add(topic, lambda c, u, msg: inbox.put(msg))
        previous = ha.on_publish
        try:
            ha.on_publish = None
            def submit(dispatcher, raw):
                obj = json.loads(raw)
                if obj.get("operation") != "submit" or threading.current_thread() is not threading.main_thread():
                    return original(dispatcher, raw)
                del obj["operation"]
                assert obj["schema"] == PRODUCT_INTENT_REQUEST_SCHEMA
                assert obj["action"] == "UPGRADE" and obj["component"] == part
                root = dispatcher.executor.store.root
                worker = ProductIntents(V2StateStore(root))
                before = worker.path.read_bytes() if worker.path.exists() else None
                replies = []

                class DropFirst:
                    def handle(self, frame):
                        reply = original(dispatcher, frame)
                        replies.append(reply)
                        return reply if deliveries else b""

                path = tmp_path / "bridge"
                server = ipc.UnixSocketHaOtaServer(dispatcher=DropFirst(), path=path,
                                                  expected_peer_uid=os.getuid())
                server.start()
                try:
                    service = Mock()
                    service.settings.system_id = lab.SYSTEM
                    service.ota_manager = T1OtaManager(installed_version="2026.10.0",
                        manifest_provider=Mock(), product_intent_provider=UnixSocketOtaBridge(path))
                    for _ in range(1 if deliveries else 2):
                        info = publish(ha, topic, json.dumps(obj), 1, False)
                        info.wait_for_publish(4)
                        assert info.is_published()
                        msg = inbox.get(timeout=4)
                        assert not msg.retain and msg.qos == 1 and json.loads(msg.payload) == obj
                        assert ManagerMqttService._on_ota_message(service, msg)
                        assert json.loads(replies[-1])["accepted"]
                        journal = worker._journal()
                        assert len(journal["offers"]) == 1
                        state = next(iter(journal["offers"].values()))["state"]
                        if before is not None:
                            assert worker.path.read_bytes() == before
                        before = worker.path.read_bytes()
                        deliveries.append(state)
                    assert len(replies) == service._publish_ota_surface.call_count
                    return replies[-1]
                finally:
                    server.stop()

            with monkeypatch.context() as patch:
                patch.setattr(ipc.HaUsbIpcDispatcher, "handle", submit)
                patch.setattr(ProductIntents, "dispatch", dispatch)
                d = tmp_path / "signed"
                d.mkdir()
                release.test_product_one_click_from_signed_distribution(
                    part, outcome, d, patch, release.make_signer(d), capsys)
        finally:
            ha.on_publish = previous
            manager.message_callback_remove(topic)

    def pub(client, name, payload=None, qos=0, retain=False, *args, **kwargs):
        if name == topic and isinstance(payload, str) and not retain and not deliveries:
            exercise(client)
        return publish(client, name, payload, qos, retain, *args, **kwargs)

    monkeypatch.setattr(lab.mqtt.Client, "subscribe", sub)
    monkeypatch.setattr(lab.mqtt.Client, "publish", pub)
    lab.test_broker(tmp_path, release.make_signer(tmp_path), request)
    assert deliveries == ["QUEUED"] * 3 + ["COMMITTED" if outcome == "commit" else "ROLLED_BACK"]
    print(part, outcome, deliveries, stops)
    assert stops == ([0, 1, 1] if outcome == "commit" else [0, 2, 2])
    assert sum("reason=ota_ipc_response_invalid" in r.message for r in caplog.records) == 1
