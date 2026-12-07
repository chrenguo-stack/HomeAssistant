from contextlib import contextmanager
from dataclasses import replace
from hashlib import sha256
import io
import json
import os
from pathlib import Path
import socket
import subprocess
import sys
import tempfile
import threading
from types import SimpleNamespace
from urllib.error import HTTPError
from urllib.request import urlopen

from paho.mqtt import client as mqtt
from playwright.sync_api import expect, sync_playwright
from pytest import MonkeyPatch

from ha_browser import HA, device_page, initialize_ha, login, until

WORK = Path(os.environ["R902_LAB_ROOT"]).resolve()
REPO = Path(os.environ["R902_REPO"]).resolve()
FROZEN = Path(os.environ["R902_FROZEN_PYZ"]).resolve()
MANAGER = Path(__file__).with_name("manager.py")
STATUS_ENTRYPOINT = Path(sys.executable).with_name("greenhouse-t1-ota-status")

sys.path[:0] = [str(FROZEN), str(REPO / "tools"), str(REPO / "tests/tools")]

import n3w_t1_core_updater_ha_recovery_startup as startup
import n3w_t1_core_updater_product_intent as product
import n3w_t1_core_updater_signed_release as distribution
import n3w_t1_core_updater_v2 as manager_updater
from n3w_t1_core_updater_broker import BrokerOtaEngine
from n3w_t1_core_updater_ha_ipc import HaUsbIpcDispatcher, HaUsbIpcExecutor, UnixSocketHaOtaServer, REQUEST_SCHEMA, RESPONSE_SCHEMA
from n3w_t1_core_updater_ha_usb import (
    claim_live_authorization, classify_power_loss_reentry, record_media_bound,
    record_pre_cutover_failure_terminal, record_predecessor_capacity_released,
    record_predecessor_recovery_and_ha_quiesced, record_recovery_admission, record_rollback_complete,
    record_target_ready, record_target_started, start_predecessor_recovery, start_target_preparation,
)
from n3w_t1_core_updater_v2_common import UpdaterV2Error
from n3w_t1_core_updater_product_status import PRODUCT_STATUS_HISTORY_REQUEST_SCHEMA
from n3w_t1_core_updater_broker_state import B9
from n3w_t1_core_updater_ha_usb_state import HaUsbStateStore
from n3w_t1_core_updater_v2_state import V2StateStore
from test_n3w_t1_core_updater_a2 import FakeHost, FakePolicy, NEW, baseline, target
from test_n3w_t1_core_updater_broker_engine import PRED_IMAGE, TARGET_IMAGE, _dummy_creds, _fail_acceptance, _FakePolicy, _pass_acceptance, _setup_fixture
from test_n3w_t1_core_updater_ha_ipc import Resolver, _approved_release, _ready_ha
from test_n3w_t1_core_updater_ha_usb_r2 import (
    AUTHORIZATION_ID, CURRENT, CURRENT_IDENTITY, OTHER_UUID, TARGET, TARGET_BYTES, TARGET_SHA, USB_UUID,
    SyntheticDockerHost, SyntheticHaData, SyntheticUsb,
)
from test_n3w_t1_core_updater_release_contract import EXPIRY, canonical, canonical_sha256, image_archive, make_signer, write_install_bundle
from greenhouse_manager.runtime.t1_ota_ipc import UnixSocketOtaBridge
from greenhouse_manager.runtime.topics import t1_homeassistant_ota_control_topic

assert sha256(FROZEN.read_bytes()).hexdigest() == "3f3d275d7e2839fe29d06ce4b69603d2a60339ad0768fce4357cb32d3db8fa05"
assert all(str(FROZEN) in module.__file__ for module in (startup, product, manager_updater, distribution))
TOPIC = t1_homeassistant_ota_control_topic("greenhouse")
STATUS = "http://127.0.0.1:38765/"
DOCKER = ["docker", "--host=unix:///var/run/docker.sock"]
BROKER = os.environ.get("R902_BROKER_CONTAINER", "n3w-r902-broker")

def evidence(**details):
    print(json.dumps(details, ensure_ascii=False, sort_keys=True), flush=True)

def docker(*args):
    return subprocess.run([*DOCKER, *args], check=True, capture_output=True, text=True).stdout.strip()

def stop_process(process):
    if process.poll() is None:
        process.terminate()
        try:
            process.wait(timeout=6)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait(timeout=6)

def page_result():
    try:
        response = urlopen(STATUS, timeout=4)
    except HTTPError as error:
        response = error
    with response:
        return response.status, response.read().decode()

def launch(browser, component, scenario):
    with tempfile.TemporaryDirectory(prefix="r902-", dir="/tmp") as raw, MonkeyPatch.context() as patch:
        work = Path(raw)
        state = work / "state"
        state.mkdir(mode=0o700)
        store = V2StateStore(state)
        ha_store = HaUsbStateStore(state)
        resolver = Resolver()
        media_present = [False]
        if component == "homeassistant":
            resolve = resolver.resolve_homeassistant_release
            def lab_release(release_identity):
                return replace(
                    resolve(release_identity), current_image_ref=CURRENT,
                    current_image_identity={"portable_identity_sha256": CURRENT_IDENTITY, "platform": "linux/arm64"},
                    target_image_ref=TARGET, target_archive_sha256=TARGET_SHA, target_archive_size=len(TARGET_BYTES),
                )
            resolver.resolve_homeassistant_release = lab_release
            patch.setattr("n3w_t1_core_updater_ha_ipc.observe_bound_usb_mounts",
                          lambda *_: ("OBSERVED", "MOUNT_SEEN") if media_present[0] else ("NOT_OBSERVED", "UNKNOWN"))
        candidate_path, _, _ = _approved_release(work, ha_store)
        if candidate_path.name != "approved-homeassistant.json":
            candidate_path.rename(work / "approved-homeassistant.json")
        if component != "homeassistant":
            (work / "approved-homeassistant.json").unlink()
        if component in ("manager", "homeassistant"):
            host = FakeHost()
            host.image_storage_available_bytes = lambda: 512 * 1024 * 1024
            before = baseline()
            proposal = target("manager", sha256(image_archive(NEW["manager"])).hexdigest())
            patch.setattr(manager_updater, "os", SimpleNamespace(geteuid=lambda: 0))
            patch.setattr(manager_updater, "LocalA1Policy", FakePolicy)
            patch.setattr(product, "MultiComponentCoreUpdater",
                          lambda host, store: manager_updater.MultiComponentCoreUpdater(host, store, FakePolicy()))
        else:
            host, broker_store, broker_data, proposal, before, _tar, run_dir = _setup_fixture(work)
            host.image_storage_available_bytes = lambda: host.root_free_bytes
            proposal = replace(proposal, target_archive_sha256=sha256(image_archive(TARGET_IMAGE)).hexdigest())
            import n3w_t1_core_updater_broker as broker_module
            restore = broker_module.restore_broker_backup
            restore_blocked = [False]
            predecessor_health = ["CONVERGING"]
            host.mutate_on_target_start = True
            observe = host.observe_state_v2

            def inject_restore_failure(*args, **kwargs):
                if restore_blocked[0]:
                    raise OSError("injected restore I/O error")
                return restore(*args, **kwargs)

            def observe_predecessor():
                sample = observe()
                if host.binding == PRED_IMAGE and sample["application_state"] == "running":
                    sample["health_state"] = predecessor_health[0]
                return sample

            def engine(**kwargs):
                return BrokerOtaEngine(
                    **kwargs, policy=_FakePolicy(), broker_data_dir=broker_data, expected_broker_owner=None,
                    volatile_run_dir=run_dir, acceptance_fn=_fail_acceptance,
                    credentials_loader=_dummy_creds, require_root=False,
                )

            patch.setattr(product, "BrokerOtaEngine", engine)
            patch.setattr(broker_module, "BrokerOtaEngine", engine)
            patch.setattr(broker_module, "restore_broker_backup", inject_restore_failure)
            patch.setattr(host, "observe_state_v2", observe_predecessor)
        worker = product.ProductIntents(store)
        patch.setattr(startup, "HaUsbStateStore", lambda: ha_store)
        patch.setattr(startup, "LocalHaPredecessorRuntime", lambda: host)
        patch.setattr(startup, "LocalHost", lambda **_: host)
        if component != "homeassistant":
            prepare_offer(work, store, host, before, proposal, patch)
        mqtt_observations, ipc_observations = [], []
        drop_reply = threading.Event()
        repeated_click = threading.Event()
        if scenario == "lost_response":
            drop_reply.set()
        executor = HaUsbIpcExecutor(store=ha_store, admission_resolver=resolver)
        if component == "broker":
            old = _ready_ha(executor, ha_store)
            terminal = record_pre_cutover_failure_terminal({
                **old, "failure_code": "ha_usb_install_revalidation_failed",
            })
            ha_store.write(terminal)
            ha_store._archive_current(terminal, retain_current=True)

        class ObservableDispatcher(HaUsbIpcDispatcher):
            def handle(self, payload):
                request = json.loads(payload)
                response = super().handle(payload)
                if request.get("operation") == "submit":
                    document = json.loads(response)
                    dropped = drop_reply.is_set()
                    ipc_observations.append({
                        "request": request, "accepted": document["accepted"], "dropped": dropped,
                    })
                    if dropped:
                        drop_reply.clear()
                        repeated_click.wait(0.6)
                        return b""
                return response

        def observe_mqtt(_client, _data, message):
            mqtt_observations.append((json.loads(message.payload), message.qos, message.retain))
            if len(mqtt_observations) > 1:
                repeated_click.set()

        listener = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id="r902-observer")
        listener.username_pw_set("observer", os.environ["R902_MQTT_PASSWORD"])
        connected = threading.Event()
        listener.on_connect = lambda client, *_: client.subscribe(TOPIC, qos=1)
        listener.on_subscribe = lambda *_: connected.set()
        listener.on_message = observe_mqtt
        listener.connect("127.0.0.1", 31883)
        listener.loop_start()
        assert connected.wait(5)
        sock = work / "host.sock"
        server = UnixSocketHaOtaServer(dispatcher=ObservableDispatcher(executor), path=sock, expected_peer_uid=os.getuid())
        server.start()
        status_log = (WORK / "logs/status.log").open("ab")
        manager_log = (WORK / f"logs/manager-{component}-{scenario}.log").open("wb")
        status_process = subprocess.Popen([str(STATUS_ENTRYPOINT),
                                           "--socket", str(sock), "--port", "38765"],
                                          stdout=status_log, stderr=status_log)
        manager = subprocess.Popen([sys.executable, str(MANAGER),
                                    str(work / "manager-state"), str(work)],
                                   stdout=manager_log, stderr=manager_log)

        def running_images(_host):
            binding = host.inspect_v2()["image_bindings"] if component != "broker" else host.observe_state_v2()["image_bindings"]
            def reachable(port):
                try:
                    with socket.create_connection(("127.0.0.1", port), timeout=1):
                        return True
                except OSError:
                    return False
            alive = {"manager": manager.poll() is None, "homeassistant": reachable(38123), "broker": reachable(31883)}
            return {name: [ref] if alive[name] else [] for name, ref in binding.items()}

        patch.setattr("n3w_t1_core_updater_ha_ipc.LocalHost.running_component_images", running_images)
        import n3w_t1_core_updater_ha_ipc as host_ipc

        read_status = host_ipc.read_product_status

        def record_status_fault(*args, **kwargs):
            try:
                return read_status(*args, **kwargs)
            except Exception as error:
                evidence(event="status_observation_exception", error_type=type(error).__name__)
                raise

        patch.setattr(host_ipc, "read_product_status", record_status_fault)
        try:
            until(lambda: page_result()[0] == 200)
            context, page = login(browser)
            device_page(page)
            evidence(event="device", component=component, scenario=scenario, browser="chromium",
                     text=page.locator("body").aria_snapshot().splitlines()[-27:])
            if component == "homeassistant":
                ha_case(page, ha_store, work, media_present, mqtt_observations, ipc_observations)
            else:
                action = "Manager" if component == "manager" else "Broker"
                button = page.get_by_text(f"升级 {action}", exact=False).first
                expect(button).to_be_visible(timeout=25000)
                click_button(page, button, repeat=scenario == "lost_response")
                until(lambda: len(ipc_observations) >= (2 if scenario == "lost_response" else 1))
                assert mqtt_observations[0][1:] == (1, False)
                assert ipc_observations[0]["request"]["action"] == "UPGRADE"
                assert ipc_observations[0]["accepted"]
                before_journal = worker._journal()
                evidence(event="queued", component=component, requests=len(ipc_observations),
                         transaction=next(iter(before_journal["offers"].values()))["transaction"], qos=1, retained=False)
                assert len(before_journal["offers"]) == 1 and next(iter(before_journal["offers"].values()))["state"] == "QUEUED"
                assert not store.path.exists()
                expected_terminal = "ROLLED_BACK" if scenario == "rollback" else "COMMITTED"
                if scenario == "lost_response":
                    assert ipc_observations[0]["dropped"]
                    assert ipc_observations[1]["accepted"] and not ipc_observations[1]["dropped"]
                    assert ipc_observations[0]["request"] == ipc_observations[1]["request"]
                    assert mqtt_observations[0] == mqtt_observations[1]
                    evidence(event="duplicate_and_lost_ack", first_ack="dropped", second_ack="accepted",
                             offer_count=len(before_journal["offers"]), same_mqtt=True)
                    watch = page.get_by_text("Manager 已排队", exact=False).first
                    expect(watch).to_be_visible(timeout=20000)
                    page.close()
                    stop_process(manager)
                    docker("stop", BROKER)
                    try:
                        assert page_result()[0] == 200
                        startup.main(pending_only=True)
                        status, body = page_result()
                        assert status == 200 and "升级成功" in body and "服务暂不可用" in body
                        evidence(event="observation_outage", component=component, status=status,
                                 chromium_closed=True, manager_stopped=True, broker_stopped=True,
                                 outcome="COMMITTED", version_oracle="fixture bindings with real process reachability")
                        server.stop()
                        assert page_result()[0] == 503
                        evidence(event="host_status_unavailable", http=503)
                        server.start()
                        assert page_result()[0] == 200
                    finally:
                        docker("start", BROKER)
                    manager = subprocess.Popen(
                        [sys.executable, str(MANAGER), str(work / "manager-state"), str(work)],
                        stdout=manager_log, stderr=manager_log,
                    )
                    page = context.new_page()
                    page.goto(HA)
                    device_page(page)
                    expect(page.get_by_text("Manager 升级成功", exact=False).first).to_be_visible(timeout=30000)
                    assert host.events.count("rewrite:manager") == host.events.count("quiesce:manager") == 1
                    evidence(event="manager_reopened", browser_status="Manager 升级成功", business_changes=1)
                elif scenario == "unknown_outcome":
                    def interrupt(*_args, **_kwargs):
                        raise KeyboardInterrupt

                    with MonkeyPatch.context() as interruption:
                        interruption.setattr(product.ProductIntents, "_product_authorization", interrupt)
                        try:
                            startup.main(pending_only=True)
                        except KeyboardInterrupt:
                            pass
                        else:
                            raise AssertionError("worker never reached the interruption point")
                    state = next(iter(worker._journal()["offers"].values()))["state"]
                    assert state == "RUNNING" and not store.path.exists()
                    assert host.inspect_v2()["image_bindings"] == before.stack_images
                    close_dialog(page)
                    expect(page.get_by_text("Manager 正在处理", exact=False).first).to_be_visible(timeout=25000)
                    evidence(event="worker_interrupted", journal_state=state, claims=0, business_changes=0,
                             browser_status="Manager 正在处理")
                    assert startup.main(pending_only=True) == 0
                    assert store.read()["status"] == "COMMITTED" and host.events.count("rewrite:manager") == 1
                    expect(page.get_by_text("Manager 升级成功", exact=False).first).to_be_visible(timeout=25000)
                    evidence(event="worker_resumed", journal_state="COMMITTED", business_changes=1)
                    context.close()
                    return
                else:
                    restore_blocked[0] = True
                    startup.main(pending_only=True)
                    pending = store.read_broker_guard()
                    assert pending["phase"] == B9 and pending["recovery_required"] is True
                    assert pending["rollback_step"] == "RESTORING_BROKER_DATA"
                    close_dialog(page)
                    try:
                        snapshot_components, snapshot_owner = store.read_transaction_snapshot()
                        evidence(event="broker_pending_ledger", owner=snapshot_owner,
                                 states={n: rec["status"] for n, rec in snapshot_components.items() if rec})
                    except Exception as ex:
                        evidence(event="broker_pending_ledger_error", code=str(ex))
                    raw_status = exchange(sock, {"schema": "gh.n3w-t1-ota-status-request/4", "operation": "status"})
                    evidence(event="broker_pending_status", status=raw_status)
                    expect(page.get_by_text("Broker 正在恢复", exact=False).first).to_be_visible(timeout=25000)
                    assert "升级失败，已恢复升级前的版本" not in page_result()[1].split("<h2>Broker</h2>")[1]
                    legacy = exchange(sock, {"schema": REQUEST_SCHEMA, "operation": "status"})
                    assert legacy["schema"] == RESPONSE_SCHEMA and legacy["phase"] == "ROLLED_BACK"
                    projected = UnixSocketOtaBridge(str(sock)).get_product_ota_status()
                    assert projected["active_component"] == "broker"
                    assert projected["components"]["homeassistant"]["transaction_status"] == "ROLLED_BACK"
                    evidence(event="restore_failure", component="broker", phase=B9, recovery_required=True,
                             current_activity=projected["active_component"], old_ha_legacy=legacy["phase"],
                             browser_status="Broker 正在恢复")
                    old_ha = ha_store.path.read_bytes()
                    history = exchange(sock, {"schema": PRODUCT_STATUS_HISTORY_REQUEST_SCHEMA, "operation": "status"})
                    assert history["active_component"] == "broker"
                    assert history["components"]["homeassistant"]["archived_terminal"]["transaction_status"] == "ROLLED_BACK"
                    assert any(p.read_bytes().strip() == old_ha.strip() for p in store.history.glob("*.json"))
                    restore_blocked[0] = False
                    assert startup.main(pending_only=True) == 0
                    waiting_health = store.read_broker_guard()
                    assert waiting_health["status"] == "RECOVERING"
                    assert waiting_health["predecessor_health"]["verdict"] == "EVIDENCE_UNAVAILABLE"
                    predecessor_health[0] = "HEALTHY"
                    assert startup.main(pending_only=True) == 0
                    expect(page.get_by_text("升级失败，已恢复升级前的版本", exact=False).first).to_be_visible(timeout=25000)
                    evidence(event="verified_recovery", component="broker", archive_read=True,
                             before_health="EVIDENCE_UNAVAILABLE", after_health="PASS",
                             browser_status="Broker 升级失败，已恢复升级前的版本")
                ledger = store.read() if component == "manager" else store.read_broker_guard()
                assert ledger["status"] == expected_terminal
                assert ledger["authorization_consumed"] is True
                after = host.inspect_v2()["image_bindings"]
                assert all(after[c] == ref for c, ref in before.stack_images.items() if c != component)
                expected = proposal.target_image_ref if expected_terminal == "COMMITTED" else before.stack_images[component]
                assert after[component] == expected
                snapshot = {p.name: p.read_bytes() for p in state.glob("*.json")}
                until(lambda: page_result()[0] == 200)
                UnixSocketOtaBridge(str(sock)).get_product_intent_panel()
                assert snapshot == {p.name: p.read_bytes() for p in state.glob("*.json")}
                evidence(event="terminal", component=component, status=ledger["status"], authorization_consumed=True,
                         status_readonly=True, mqtt_click_count=len(mqtt_observations), ipc_submissions=len(ipc_observations),
                         prior=before.stack_images, after=after, candidate_sha256=proposal.target_archive_sha256)
            context.close()
        finally:
            stop_process(manager)
            stop_process(status_process)
            server.stop()
            status_log.close()
            manager_log.close()
            listener.disconnect()
            listener.loop_stop()

def prepare_offer(work, store, host, before, proposal, patch):
    proposal, published, release, _ = write_install_bundle(
        work / "publisher", proposal, host.inspect_v2(), canonical_sha256(before.public()), make_signer(work),
    )
    source = published.parent
    signed = store.root / "signed-releases"
    signed.mkdir(mode=0o700)
    for name in ("trust.json", "accepted-release.json"):
        dst = signed / name
        dst.write_bytes((source / name).read_bytes())
        dst.chmod(0o600)
    approval = signed / f"{proposal.component}-product-approval.json"
    approval.write_bytes(canonical(dict(schema=product.APPROVAL_SCHEMA, manifest_sha256=release.pin.manifest_sha256,
                                        expires_at_unix=EXPIRY, target=proposal.public(), baseline=before.public())))
    approval.chmod(0o600)
    samples = {
        "/ota/index.json": source.joinpath(proposal.component, "index.json").read_bytes(),
        "/ota/index.json.sig": published.joinpath("index.json.sig").read_bytes(),
        "/ota/fixture/release.json": published.joinpath("release.json").read_bytes(),
        "/ota/fixture/release.json.sig": published.joinpath("release.json.sig").read_bytes(),
        "/ota/fixture/release.json.compatibility.json": published.joinpath("compatibility.json").read_bytes(),
        "/ota/fixture/image.tar": published.joinpath("archive.tar").read_bytes(),
    }

    class Response(io.BytesIO):
        def getheader(self, _name):
            return None

    @contextmanager
    def transport(origin, path):
        assert origin == "releases.example.test"
        with Response(samples[path]) as response:
            yield response

    patch.setattr(distribution, "_https_response", transport)
    assert startup.main(pending_only=True) == 0
    panel = product.ProductIntents(store).panel()
    assert panel["offers"][proposal.component]["next_action"] == "UPGRADE"
    assert not (store.root / "product-user-intent.json").exists()

def click_button(page, text, *, repeat=False):
    text.click()
    evidence(event="control_opened", text=page.locator("body").aria_snapshot().splitlines()[-27:])
    press = page.locator("ha-control-button").get_by_role("button", name="Press", exact=True)
    expect(press).to_be_visible(timeout=10000)
    if repeat:
        press.dblclick(delay=60)
    else:
        press.click()

def close_dialog(page):
    close = page.get_by_role("button", name="Close", exact=True)
    if close.count():
        close.first.click()

def exchange(sock, document):
    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as client:
        client.settimeout(4)
        client.connect(str(sock))
        client.sendall(canonical(document) + b"\n")
        client.shutdown(socket.SHUT_WR)
        return json.loads(client.makefile("rb").readline())

def ha_case(page, ha_store, work, media_present, mqtt_observations, ipc_observations):
    button = page.get_by_text("准备 Home Assistant 升级", exact=False).first
    expect(button).to_be_visible(timeout=25000)
    click_button(page, button)
    until(lambda: len(ipc_observations) >= 1)
    current = ha_store.read()
    assert current["phase"] == "U1_PREPARE_REQUESTED"
    close_dialog(page)
    expect(page.get_by_text("等待本次升级使用的 U 盘", exact=False).first).to_be_visible(timeout=25000)

    media = SyntheticUsb(work / "synthetic-usb")
    docker_fixture = SyntheticDockerHost()
    ha_fixture = SyntheticHaData(work / "synthetic-config")
    bound = record_media_bound(
        current, format_authorization=media.format(), filesystem_uuid=USB_UUID,
        measured_usable_bytes=media.report.measured_usable_bytes, capacity_report=media.report,
    )
    media_present[0] = True
    target_record = media.target_record()
    ready = record_target_ready(start_target_preparation(bound), target=target_record)
    ha_store.write(ready)
    expect(page.get_by_text("准备完成，等待安装", exact=False).first).to_be_visible(timeout=25000)
    page.get_by_text("Home Assistant", exact=True).last.click()
    expect(page.get_by_text("请保持供电和 U 盘连接", exact=False).first).to_be_visible(timeout=12000)
    evidence(event="ha_update_dialog", text=page.locator("body").aria_snapshot().splitlines()[-36:])
    page.get_by_role("button", name="Update", exact=True).last.click(timeout=10000)
    until(lambda: len(ipc_observations) >= 2)
    doc = ha_store.read()
    assert doc["phase"] == "U5_INSTALL_REQUESTED_REVALIDATING"
    assert not doc["authorization_consumed"]
    assert [item[0]["action"] for item in mqtt_observations] == ["PREPARE", "INSTALL"]
    assert [item[1:] for item in mqtt_observations] == [(1, False), (1, False)]
    evidence(event="ha_prepare_install", prepare=current["phase"], ready=ready["phase"], install=doc["phase"],
             usb="fixture", authorization_consumed=False, mqtt_qos=1, retained=False)

    predecessor = docker_fixture.verify_predecessor(media, docker_fixture.export_predecessor(media))
    ha_fixture.quiesce()
    doc = record_predecessor_recovery_and_ha_quiesced(
        start_predecessor_recovery(doc), predecessor=predecessor, ha_quiesced=not ha_fixture.running,
    )
    backup = ha_fixture.verify_backup(media, ha_fixture.create_backup(media))
    doc = record_recovery_admission(
        doc, target=target_record, predecessor=predecessor, backup=backup, observed_usb_filesystem_uuid=USB_UUID,
        capacity_report=media.report, production_prestate_exact=docker_fixture.active == CURRENT,
    )
    doc = claim_live_authorization(doc, AUTHORIZATION_ID)
    docker_fixture.remove_predecessor(predecessor)
    doc = record_predecessor_capacity_released(doc)
    docker_fixture.load_target(target_record)
    ha_fixture.start_target()
    doc = {**record_target_started(doc), "recovery_required": True}
    media_present[0] = False
    ha_store.write(doc)
    before = ha_store.path.read_bytes()
    assert classify_power_loss_reentry(doc, usb_present=False,
                                      observed_usb_filesystem_uuid=None) == "RECOVERY_MEDIA_REQUIRED"
    try:
        classify_power_loss_reentry(doc, usb_present=True, observed_usb_filesystem_uuid=OTHER_UUID)
    except UpdaterV2Error as error:
        assert str(error) == "usb_filesystem_uuid_mismatch"
    else:
        raise AssertionError("wrong fixture media accepted")
    assert ha_store.path.read_bytes() == before

    close_dialog(page)
    evidence(event="ha_active_recovery", ledger_status=doc["status"], recovery_required=True,
             missing="RECOVERY_MEDIA_REQUIRED", wrong="usb_filesystem_uuid_mismatch")
    wait_text = "正在恢复，请插回本次升级使用的 U 盘"
    expect(page.get_by_text(wait_text, exact=False).first).to_be_visible(timeout=25000)
    assert wait_text in page_result()[1]

    media_present[0] = True
    assert classify_power_loss_reentry(doc, usb_present=True,
                                      observed_usb_filesystem_uuid=USB_UUID) == "ROLLBACK_REQUIRED"
    expect(page.get_by_text(wait_text, exact=False)).to_have_count(0, timeout=25000)
    expect(page.get_by_text("Home Assistant 正在恢复", exact=False).first).to_be_visible(timeout=25000)
    docker_fixture.restore_predecessor(media, predecessor)
    ha_fixture.restore_backup(media, backup)
    restored = "preupgrade" in (ha_fixture.root / ".storage/core.config").read_text()
    terminal = record_rollback_complete(doc, observed_usb_filesystem_uuid=USB_UUID,
                                       predecessor_image_restored=docker_fixture.active == CURRENT,
                                       ha_data_backup_restored=restored)
    ha_store.write(terminal)
    expect(page.get_by_text("升级失败，已恢复升级前的版本", exact=False).first).to_be_visible(timeout=25000)
    assert page.get_by_text("USB 可安全拔除", exact=False).count() == 0
    assert terminal["transaction_id_sha256"] == current["transaction_id_sha256"]
    evidence(event="ha_original_media_returned", status=terminal["status"], same_transaction=True,
             predecessor_data_restored=restored, original="ROLLBACK_REQUIRED", safe_eject_shown=False)
    verify_eject_notice(page, ha_store, work, media_present, terminal["transaction_id_sha256"])


def verify_eject_notice(page, ha_store, work, media_present, tx_id):
    import n3w_t1_core_updater_ha_eject as eject

    block_root = work / "fixture-sys-block"
    block = block_root / "8:16"
    block.mkdir(parents=True)
    domain = work / "fixture-sys-devices" / "usb"
    domain.mkdir(parents=True)
    attachment = eject.Attachment("/dev/sdb", "8:16", 123, block, domain, "/dev/sdb1", "8:17")

    def release(device, uuid, root):
        assert (device, uuid, root) == (attachment, USB_UUID, ha_store.root)
        block.rmdir()
        domain.rmdir()
        media_present[0] = False

    with MonkeyPatch.context() as fixture:
        fixture.setattr(eject, "_boot_id", lambda: "11111111-2222-3333-4444-555555555555")
        fixture.setattr(eject, "_SYS_BLOCK", block_root)
        fixture.setattr(eject, "_SYS_DEVICES", domain.parent)
        fixture.setattr(eject, "_bound_attachment", lambda *_: attachment)
        fixture.setattr(eject, "_release_attachment", release)
        fixture.setattr(eject, "observe_bound_usb_presence",
                        lambda *_: "OBSERVED" if media_present[0] else "NOT_OBSERVED")
        store = V2StateStore(ha_store.root)
        assert eject.read_eject_state(store) == "EJECT_NOT_VERIFIED"
        assert eject.eject_bound_disk(store, tx_id, eject.EJECT_CONFIRMATION) == "SAFE_TO_REMOVE"
        receipt = ha_store.read()["usb_safe_eject_receipt"]
        assert receipt["transaction_id_sha256"] == tx_id
        prompt = page.get_by_text("USB 可安全拔除", exact=False).first
        expect(prompt).to_be_visible(timeout=25000)
        block.mkdir()
        media_present[0] = True
        expect(prompt).to_have_count(0, timeout=25000)
        assert eject.read_eject_state(store) == "EJECT_NOT_VERIFIED"
        evidence(event="ha_eject_receipt", before="EJECT_NOT_VERIFIED", receipt="SAFE_TO_REMOVE",
                 reattached="EJECT_NOT_VERIFIED", backend="synthetic kernel detach")

if __name__ == "__main__":
    (WORK / "logs").mkdir(parents=True, exist_ok=True)
    initialize_ha()
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(executable_path="/usr/bin/chromium", args=["--disable-dev-shm-usage"])
        launch(browser, sys.argv[1], sys.argv[2])
