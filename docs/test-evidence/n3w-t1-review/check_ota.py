"""Offline T1-06 boundary checks using the repository signed distribution fixture."""

from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from threading import Barrier

import n3w_t1_core_updater_product_intent as product
import pytest
import test_ha_update as ha
import test_n3w_t1_core_updater_release_contract as release
from greenhouse_manager.runtime import ha_update
from n3w_t1_core_updater_v2_state import V2StateStore

Worker = product.ProductIntents


def scenario(component, tmp_path, monkeypatch, capsys):
    release.test_product_one_click_from_signed_distribution(
        component,
        "commit",
        tmp_path,
        monkeypatch,
        release.make_signer(tmp_path),
        capsys,
    )


@pytest.mark.parametrize("component", ["manager", "broker"])
@pytest.mark.parametrize("boundary", ["before_baseline", "after_baseline"])
def test_restart_and_duplicate(tmp_path, monkeypatch, capsys, component, boundary):
    handle = Worker.handle
    project = Worker._project_commit
    dispatch = Worker.dispatch
    writes = Worker._write
    events = []

    def collect(self, doc):
        result = handle(self, doc)
        if doc["operation"] == "submit" and events == ["queued_write"]:
            events.append("queued")
            barrier = Barrier(8)

            def replay(_):
                barrier.wait(timeout=10)
                try:
                    return handle(Worker(V2StateStore(self.store.root)), doc)[
                        "accepted"
                    ]
                except product.UpdaterV2Error as exc:
                    assert "upgrade_transaction_busy" in str(exc)
                    return False

            with ThreadPoolExecutor(max_workers=8) as pool:
                replies = list(pool.map(replay, range(8)))
            assert all(type(v) is bool for v in replies)
            assert len(self._journal()["offers"]) == 1
        return result

    def cut(self, key, entry, host):
        if events == ["queued_write", "queued"]:
            if boundary == "after_baseline":
                project(self, key, entry, host)
            events.append("interrupted")
            raise KeyboardInterrupt
        return project(self, key, entry, host)

    def write(self, journal):
        if (
            journal["active"]
            and journal["offers"][journal["active"]]["state"] == "QUEUED"
        ):
            events.append("queued_write")
        return writes(self, journal)

    def restart(self, host):
        try:
            return dispatch(self, host)
        except KeyboardInterrupt:
            assert events[-1] == "interrupted"
            worker = Worker(V2StateStore(self.store.root))
            assert worker.pending()
            before = list(host.events) if component == "manager" else host.quiesce_calls
            result = dispatch(worker, host)
            assert before == (
                list(host.events) if component == "manager" else host.quiesce_calls
            )
            assert result == "PRODUCT_INTENT_COMMITTED"
            events.append("recovered")
            return result

    monkeypatch.setattr(Worker, "handle", collect)
    monkeypatch.setattr(Worker, "_project_commit", cut)
    monkeypatch.setattr(Worker, "dispatch", restart)
    monkeypatch.setattr(Worker, "_write", write)
    scenario(component, tmp_path, monkeypatch, capsys)
    assert events == ["queued_write", "queued", "interrupted", "recovered"]


@pytest.mark.parametrize("component", ["manager", "broker"])
def test_capacity(tmp_path, monkeypatch, capsys, component):
    handle = Worker.handle

    class Checked(BaseException):
        pass

    def check(self, doc):
        if doc["operation"] != "submit":
            return handle(self, doc)
        journal = self._journal()
        for i in range(128):
            journal["offers"][f"manager:{i:064x}"] = {
                "digest": "1" * 64,
                "transaction": "2" * 64,
                "action": "UPGRADE",
                "state": "COMMITTED",
            }
            if i in (126, 127):
                self._write(journal)
                panel = self.panel()
                offer = panel["offers"][component]
                surface = ha_update.HomeAssistantUpdateSurface(system_id="lab")
                topic = f"homeassistant/button/n3w_t1_{component}_upgrade/config"
                button = next(
                    m for m in surface._product_actions(panel, None) if m.topic == topic
                )
                assert bool(button.payload) == (i == 126)
                assert button.retain and button.qos == 1
                assert offer["next_action"] == ("UPGRADE" if i == 126 else None)
        before = self.path.read_bytes()
        with pytest.raises(product.UpdaterV2Error, match="product_intent_not_admitted"):
            handle(self, doc)
        assert self.path.read_bytes() == before
        raise Checked

    monkeypatch.setattr(Worker, "handle", check)
    with pytest.raises(Checked):
        scenario(component, tmp_path, monkeypatch, capsys)


@pytest.mark.parametrize("offset", [0, 1])
def test_template_clock_boundary(monkeypatch, offset):
    class Frozen(datetime):
        @classmethod
        def now(cls, tz=None):
            return cls(2026, 12, 22, 1, 0, 0, tzinfo=UTC)

    class Later(Frozen):
        @classmethod
        def now(cls, tz=None):
            return Frozen.now() + timedelta(seconds=offset)

    monkeypatch.setattr(ha, "datetime", Frozen)
    monkeypatch.setattr(ha_update, "datetime", Later)
    if offset:
        with pytest.raises(AssertionError, match="USB"):
            ha.test_value_template_appends_usb_eject_only_for_homeassistant_focus()
    else:
        ha.test_value_template_appends_usb_eject_only_for_homeassistant_focus()


@pytest.mark.parametrize("version", ["2026.10.0", "2026.10.4", "2026.10.10"])
@pytest.mark.parametrize("phase", ["DISCOVERED", "READY_TO_INSTALL"])
def test_ha_version_gate(version, phase):
    import test_t1_ota_manager as control

    ota, runtime, sink = control.manager(phase=phase)
    runtime.installed_version = version
    projection = ota.project()
    surface = ha_update.HomeAssistantUpdateSurface(system_id="lab")
    msgs = ha.by_topic(
        surface.messages(manifest=projection.manifest, status=projection.status)
    )
    topic = "command_topic" in msgs[surface.update_discovery_topic].payload
    assert topic == (phase == "READY_TO_INSTALL")
    assert projection.status.update_available == (version == "2026.10.0")
    for action in ("PREPARE", "INSTALL"):
        allowed = version == "2026.10.0" and (action == "INSTALL") == (
            phase == "READY_TO_INSTALL"
        )
        if allowed:
            ota.handle_control(control.payload(action))
        else:
            with pytest.raises(control.OtaControlError):
                ota.handle_control(control.payload(action))
    assert len(sink.intents) == int(version == "2026.10.0")
