"""R4A: real signed local packages, disk ledgers and controllers, offline host adapters."""
import errno
import json
import os
import stat
import subprocess
import sys
from types import SimpleNamespace

import pytest

import n3w_t1_core_updater_bootstrap as boot
import n3w_t1_core_updater_ha_ipc as ipc
import n3w_t1_core_updater_product_entry as entry
import n3w_t1_core_updater_product_intent as product
import n3w_t1_core_updater_product_status as status
import n3w_t1_core_updater_self_update as update
import n3w_t1_core_updater_slot_entry as slot
import n3w_t1_core_updater_startup_contract as ledger
import n3w_t1_core_updater_systemd as systemd
import n3w_t1_core_updater_v2_state as state
from n3w_t1_core_updater_broker_state import BrokerStateStore
from n3w_t1_core_updater_ha_usb_state import HaUsbStateStore
from n3w_t1_core_updater_v2_common import TX_SCHEMA_V2, UpdaterV2Error, canonical, sha256_bytes
from test_n3w_t1_core_updater_a2 import target
from test_n3w_t1_core_updater_bootstrap import IsolatedRuntime
from test_n3w_t1_core_updater_ha_ipc import _broker_record
from test_n3w_t1_core_updater_ha_usb_r1 import transaction
from test_n3w_t1_core_updater_r3_faults import cli, recover
from test_n3w_t1_core_updater_release_contract import signer, test_product_one_click_from_signed_distribution as exercise
from test_n3w_t1_core_updater_self_update import enrolled_host, offer, put, recovery
from test_n3w_t1_kf199_option_c_product import _review_query


def send(root, request):
    # New dispatcher on every call. No client/session history survives.
    executor = ipc.HaUsbIpcExecutor(store=HaUsbStateStore(root), admission_resolver=None)
    dispatcher = ipc.HaUsbIpcDispatcher(executor, product_handler=entry.handle_ipc)
    return json.loads(dispatcher.handle(canonical(request)))


def poll(root, tx=None):
    return send(root, dict(schema=product.REQUEST_SCHEMA, component="updater",
                           operation="status", transaction_id=tx))


class Runtime(IsolatedRuntime):
    def verify_slot(self, path):
        if path == self.previous:
            assert path.read_bytes() == b"fixture predecessor executable"
        else:
            subprocess.run([sys.executable, "-I", "-S", path, "--manager-recovery-capability"],
                           capture_output=True, check=True, timeout=10)


@pytest.fixture
def site(offer, enrolled_host, monkeypatch):
    host, releases, previous = enrolled_host
    root = offer.state
    signed = root / "signed-releases"
    signed.mkdir(mode=0o700)
    package = offer.package.rename(signed / "updater")
    monkeypatch.setattr(product, "HOST_ROOT", host)
    monkeypatch.setattr(ledger, "RELEASES_ROOT", releases)
    monkeypatch.setattr(boot, "_current_process_cgroup", lambda: "/system.slice/fixture.service")
    tx = "1" * 64
    request = dict(schema=product.REQUEST_SCHEMA, operation="submit", component="updater",
                   request_id=tx, action="UPGRADE", target_version=offer.document["updater_version"],
                   manifest_sha256=sha256_bytes((package / update.RELEASE_MANIFEST).read_bytes()))
    calls = []
    fixture = SimpleNamespace(root=root, tx=tx, request=request, calls=calls, package=package, timeout=False,
                              runtime=Runtime(root, releases, previous), grant=root / ledger.TRIAL_AUTHORIZATION_RECORD)

    def systemctl(args, *, timeout_s=5, **_):
        assert not ledger.is_state_dir_lock_held()
        if args[0] in ("show", "list-jobs"):
            return _review_query("normal")(["systemctl", *args], timeout_s)
        assert args == ["--no-block", "start", boot.ACTIVATE_SERVICE] and timeout_s <= 2
        assert state.maintenance_owner.get() is None
        with update.registered_maintenance_idle(host), state.V2StateStore(root).lock():
            record = boot.readonly_inspect_state(root)
            ledger.require_handoff(root, record)
            assert record["trial"]["remaining_attempts"] == 1
            assert record["trial"]["authorization_sha256"] == sha256_bytes(fixture.grant.read_bytes())
            assert record["trial"]["transaction_id"] == tx
            assert state.V2StateStore(root).read_intent_journal()["active"] is None
        calls.append(args)
        if fixture.timeout:
            raise subprocess.TimeoutExpired(args, timeout_s)
        return subprocess.CompletedProcess(args, 0, "", "")

    monkeypatch.setattr(systemd, "run_systemctl", systemctl)
    return fixture


@pytest.mark.parametrize("fault,exit_code,outcome", [(None, 0, "COMMITTED"), ("candidate_start", 10, "ROLLED_BACK")])
def test_signed_upgrade_disconnect_replay_and_patrol(site, fault, exit_code, outcome, capsys):
    site.runtime.fault = fault
    root = site.root
    assert len(json.loads(site.grant.read_bytes())) == 4 and stat.S_IMODE(site.grant.stat().st_mode) == 0o600
    response = send(root, site.request)
    assert response.get("transaction_id") == site.tx, response
    assert response["outcome"] == "OUTCOME_UNKNOWN" and len(site.calls) == 1
    assert not site.runtime.restarts
    assert poll(root, site.tx)["logical_state"] == "PENDING_TRIAL"
    assert send(root, site.request) == response
    for change in ({"manifest_sha256": "a"*64}, {"target_version": "0.3.0"}):
        assert send(root, {**site.request, **change})["code"] == "product_request_conflict"
    assert cli(site.runtime) == exit_code
    assert outcome in capsys.readouterr().out
    result = poll(root, site.tx)
    assert result["outcome"] == outcome and result["logical_state"] == "NORMAL"
    assert not result["read_only"] and result["service_health"] == "RUNNING"
    installed = json.loads((root / ledger.INSTALLED_RECORD).read_bytes())
    activation = json.loads((root / ledger.ACTIVATION_RECORD).read_bytes())
    assert activation["trial"] is None and result["accepted"] == activation["accepted"]
    assert result["highest_accepted_version"] == installed["highest_accepted_version"] == "0.2.0"
    assert result["accepted"]["version"] == installed["updater_version"] == ("0.1.0" if fault else "0.2.0")
    if fault:
        assert result["message"] == "升级失败且已回滚旧版" and site.runtime.running == site.runtime.previous
    assert recover(site.runtime)["outcome"] == "NOOP"
    assert poll(root) == result and poll(root, "9"*64)["outcome"] == "OUTCOME_UNKNOWN"
    site.grant.unlink()
    assert send(root, site.request) == response and len(site.calls) == 1
    if fault:
        ledger.runtime_path(root, "handoff").unlink()
        assert poll(root)["outcome"] == "OUTCOME_UNKNOWN"
    print("exit", exit_code, "NOOP preserved", outcome, "activation requests", len(site.calls))


def test_io_b_plus_terminal_directory_eio_is_read_only(site, monkeypatch):
    assert send(site.root, site.request)["accepted"]
    real_sync = os.fsync

    def sync(fd):
        if stat.S_ISDIR(os.fstat(fd).st_mode) and boot.readonly_inspect_state(site.root)["trial"] is None:
            raise OSError(errno.EIO, "terminal directory")
        real_sync(fd)

    with monkeypatch.context() as m:
        m.setattr(os, "fsync", sync)
        assert cli(site.runtime) == 1
    assert recover(site.runtime)["outcome"] == "READ_ONLY"
    result = poll(site.root)
    assert result["accepted"]["version"] == "0.2.0" and result["logical_state"] == "NORMAL"
    assert result["read_only"] and result["outcome"] == "NEEDS_RECOVERY"


def test_lost_activation_ack_never_resubmits(site):
    site.timeout = True
    assert send(site.root, site.request)["outcome"] == "NEEDS_RECOVERY"
    assert send(site.root, site.request)["transaction_id"] == site.tx
    boot.select_updater(site.root, site.runtime.releases, ipc=True)
    assert poll(site.root)["logical_state"] == "TRIAL_AWAITING_DECISION"
    assert len(site.calls) == 1


@pytest.mark.parametrize("fault", ["expired", "missing", "extra", "signature", "digest", "version", "request"])
def test_admission_fails_before_ticket(site, fault):
    req = site.request.copy()
    if fault == "missing":
        site.grant.unlink()
    elif fault in ("extra", "expired"):
        grant = json.loads(site.grant.read_bytes())
        grant.update({"extra": True} if fault == "extra" else {"expires_at_unix": 1704067200})
        put(site.grant, grant)
    elif fault == "signature":
        (site.package / update.RELEASE_SIGNATURE).write_bytes(b"!" * 64)
    else:
        req.update({"digest": {"manifest_sha256": "0"*64}, "version": {"target_version": "0.3.0"},
                    "request": {"request_id": "../invalid"}}[fault])
    assert not send(site.root, req)["accepted"]
    assert not site.calls and boot.readonly_inspect_state(site.root)["trial"] is None
    assert not (site.root / state.JOURNAL_FILE).exists()


@pytest.mark.parametrize("owner,reason", [
    ("manager", "upgrade_transaction_active"), ("broker", "broker_transaction_active"),
    ("ha", "ha_usb_transaction_active"), ("queued", "product_intent_pending"),
])
def test_historical_or_active_owner_excludes_updater(site, owner, reason):
    store = state.V2StateStore(site.root)
    if owner == "manager":
        store.write(dict(schema=TX_SCHEMA_V2, component="manager", status="ROLLING_BACK", phase="ROLLBACK_AUTHORIZED"))
    elif owner == "broker":
        BrokerStateStore(site.root).write(_broker_record())
    elif owner == "ha":
        HaUsbStateStore(site.root).write(transaction())
    else:
        key = "broker:" + "a"*64
        put(site.root / state.JOURNAL_FILE, dict(schema=state.JOURNAL_SCHEMA, active=key, offers={
            key: dict(digest="b"*64, action="UPGRADE", state="QUEUED", transaction="c"*64),
        }))
    before = store.read_transaction_snapshot(), store.read_intent_journal()
    response = send(site.root, site.request)
    assert response["code"] == reason
    assert before == (store.read_transaction_snapshot(), store.read_intent_journal())
    assert not site.calls and boot.readonly_inspect_state(site.root)["trial"] is None


@pytest.mark.parametrize("component", ["manager", "broker"])
def test_trial_blocks_business(site, component):
    assert send(site.root, site.request)["accepted"]
    request = dict(schema=product.REQUEST_SCHEMA, component=component, operation="submit",
                   offer_id="7"*64, action="UPGRADE")
    assert send(site.root, request)["code"] == "updater_maintenance_active"
    assert state.V2StateStore(site.root).read_intent_journal()["active"] is None


@pytest.mark.parametrize("component", ["manager", "broker"])
@pytest.mark.parametrize("scenario", ["success", "rollback"])
def test_signed_business_outcome_and_reconnect(component, scenario, tmp_path, monkeypatch, signer, capsys):
    # Reuse the real signed distribution -> worker -> engine -> recovery scenario.
    observed = []
    dispatch = product.ProductIntents.dispatch

    def trace(self, host):
        observed.append(host)
        return dispatch(self, host)

    monkeypatch.setattr(product.ProductIntents, "dispatch", trace)
    exercise(component, scenario, tmp_path, monkeypatch, signer, capsys)
    root = tmp_path / "state"
    store = state.V2StateStore(root)
    key, = store.read_intent_journal()["offers"]
    lookup = dict(schema=product.REQUEST_SCHEMA, operation="status", component=component, offer_id=key.split(":")[1])
    result = send(root, lookup)
    images = observed[-1].inspect_v2()["image_bindings"]
    projection = status.read_product_status(store, lambda: {name: [image] for name, image in images.items()})
    view = projection["components"][component]
    assert view["transaction_id_sha256"] == result["transaction_id"]
    expected = "ROLLED_BACK" if scenario == "rollback" else "COMMITTED"
    assert view["transaction_status"] == result["outcome"] == expected
    assert view["service_health"] == "RUNNING" and view["running_image_tag"] == images[component].split(":")[-1]
    if component == "broker":
        assert view["backup_recorded"]
        assert view["acceptance_verdict"] == ("PROVEN_FAIL" if scenario == "rollback" else "PASS")
    replay = {**lookup, "operation": "submit", "action": "UPGRADE"}
    assert product.ProductIntents(store).handle(replay)["transaction_id"] == result["transaction_id"]
    assert send(root, {**replay, "action": "INSTALL"})["code"] == "product_request_conflict"
    assert send(root, lookup) == result and store.read_intent_journal()["active"] is None


@pytest.mark.parametrize("verb", ["prepare", "install", "eject"])
def test_default_ha_policy_precedes_media_and_state(tmp_path, monkeypatch, verb, capsys):
    root = tmp_path / "absent"
    reason = "ha_image_update_disabled"

    def forbidden(*args, **kwargs):
        pytest.fail("no media, resolution, subprocess or writer lock before policy")

    monkeypatch.setattr(subprocess, "run", forbidden)
    monkeypatch.setattr(entry, "observe_bound_usb_presence", forbidden)
    monkeypatch.setattr(entry, "observe_bound_usb_mounts", forbidden)
    monkeypatch.setattr(HaUsbStateStore, "lock", forbidden)
    monkeypatch.setattr(entry, "LocalApprovedHaRelease", forbidden)
    executor = ipc.HaUsbIpcExecutor(store=HaUsbStateStore(root), admission_resolver=forbidden)
    command = dict(schema=ipc.REQUEST_SCHEMA, operation="submit", action=verb.upper(), target_release_id="a"*64)
    intent = dict(schema=product.REQUEST_SCHEMA, operation="submit", action=verb.upper(),
                  component="homeassistant", offer_id="a"*64)
    store = state.V2StateStore(root)
    args = SimpleNamespace(component="homeassistant", action=verb)
    for operation in (
        lambda: executor.submit(verb.upper(), "a"*64), lambda: entry.handle_ipc(executor, command),
        lambda: entry.handle_ipc(executor, intent), lambda: product.ProductIntents(store).handle(intent),
        lambda: entry._ha_action(args, store, None), lambda: entry._run(args, store, None),
    ):
        with pytest.raises(UpdaterV2Error, match=reason):
            operation()
    for request in (command, intent):
        result = send(root, request)
        assert result["code"] == reason and not result["accepted"]
    monkeypatch.setattr(sys, "argv", ["slot.pyz", "product-update", "homeassistant", verb])
    assert slot.main() == 2 and json.loads(capsys.readouterr().out)["reason"] == reason
    assert not root.exists()


def test_read_only_ha_version_and_four_components(tmp_path, monkeypatch):
    root = tmp_path / "state"
    images = {"homeassistant": ["local/n3w-homeassistant:2026.10.0-0c73235a"]}
    monkeypatch.setattr(entry.LocalHost, "running_component_images", lambda self: images)
    result = send(root, {"schema": status.PRODUCT_STATUS_FULL_REQUEST_SCHEMA, "operation": "status"})
    assert set(result["components"]) == {"manager", "broker", "updater", "homeassistant"}
    ha = result["components"]["homeassistant"]
    assert ha["running_image_tag"] == "2026.10.0-0c73235a" and ha["service_health"] == "RUNNING"
    assert ha["installed_version"] == "2026.10.0"
    assert ha["read_only"] and not ha["image_update_allowed"] and "media_state" not in ha
    assert result["components"]["updater"]["outcome"] == "OUTCOME_UNKNOWN"
    assert not root.exists()


@pytest.mark.parametrize("component", ["manager", "broker"])
@pytest.mark.parametrize("mutation", ["ha_image", "database", "template"])
def test_business_manifest_cannot_expand_mutation_scope(component, mutation, tmp_path):
    document = target(component, "f"*64).public()
    path = tmp_path / "manifest"
    for container in (document, document["compatibility_evidence"]):
        container[mutation] = True
        path.write_bytes(canonical(document))
        with pytest.raises(UpdaterV2Error, match="unsupported_mutation"):
            entry._load_target(path)
        del container[mutation]


@pytest.mark.parametrize("cut", ["before_issue", "after_issue"])
def test_interrupted_binding_never_issues_again(site, monkeypatch, cut):
    class Interrupted(BaseException):
        pass

    original = update.arm_prepared_trial
    attempts = []

    def interrupt(*args, **kwargs):
        attempts.append(kwargs["transaction_id"])
        if cut == "after_issue":
            original(*args, **kwargs)
        raise Interrupted

    monkeypatch.setattr(update, "arm_prepared_trial", interrupt)
    with pytest.raises(Interrupted):
        send(site.root, site.request)
    assert not site.calls
    assert send(site.root, site.request)["outcome"] == "NEEDS_RECOVERY"
    assert send(site.root, {**site.request, "target_version": "0.4.0"})["code"] == "product_request_conflict"
    assert poll(site.root, site.tx)["outcome"] in ("OUTCOME_UNKNOWN", "NEEDS_RECOVERY")
    assert attempts == [site.tx] and not site.calls


def test_cli_signed_offer_and_status(site, monkeypatch, capsys):
    monkeypatch.setattr(entry, "V2StateStore", lambda root=site.root: state.V2StateStore(root))
    monkeypatch.setattr(entry, "os", SimpleNamespace(geteuid=lambda: 0))

    def command(*args):
        monkeypatch.setattr(sys, "argv", ["slot.pyz", "product-update", "updater", *args])
        assert slot.main() == 0
        return json.loads(capsys.readouterr().out)["state"]

    offer = command("check")["offers"]["updater"]
    assert offer["manifest_sha256"] == site.request["manifest_sha256"] and not site.calls
    assert command("upgrade", "--request-id", site.tx, "--manifest-sha256", offer["manifest_sha256"],
                   "--target-version", offer["target_version"])["transaction_id"] == site.tx
    assert command("status", "--transaction-id", site.tx) == poll(site.root, site.tx)
    assert len(site.calls) == 1


@pytest.mark.parametrize("field", ["homeassistant_change_required", "database_migration_required",
                                   "runtime_template_change_required"])
def test_cached_compatibility_review_rejects_peer_or_persistent_changes(tmp_path, field):
    proposal = target("manager", "1"*64)
    directory = tmp_path / "signed-releases" / "manager"
    directory.mkdir(parents=True, mode=0o700)
    payload = {"component": "manager", "mutation_profile": "IMAGE_ONLY_V1", "homeassistant_change_required": False,
               "database_migration_required": False, "config_migration_required": False,
               "runtime_template_change_required": False}
    payload[field] = True
    digest = sha256_bytes(canonical(payload))
    proposal.compatibility_evidence["review_evidence_sha256"] = digest
    put(directory / "compatibility.json", {"payload": payload, "canonical_payload_sha256": digest})
    with pytest.raises(UpdaterV2Error, match="unsupported_mutation"):
        entry._require_business_review(state.V2StateStore(tmp_path), "manager", proposal)
