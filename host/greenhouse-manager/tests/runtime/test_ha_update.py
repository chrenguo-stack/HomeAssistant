from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path

import pytest

from greenhouse_manager.runtime.ha_update import HomeAssistantUpdateSurface
from greenhouse_manager.runtime.t1_ota_manager import (
    OtaRuntimeSnapshot,
    ProductOtaSnapshot,
    T1OtaManager,
)


def approved_manifest() -> dict:
    target_path = (
        Path(__file__).resolve().parents[4]
        / "infra/n3w-t1/upgrades/homeassistant-2026.10.4.json"
    )
    return {
        "schema": "gh.n3w-t1-ota-approved-manifest/1",
        "approval_status": "APPROVED",
        "signature_status": "VERIFIED",
        "validity_status": "VALID",
        "verification_status": "PASS",
        "version": "2026.10.4",
        "release_identity": "homeassistant-2026.10.4",
        "target_archive_size_bytes": 835309535,
        "target": json.loads(target_path.read_text(encoding="utf-8")),
    }


class Provider:
    def get_approved_homeassistant_manifest(self):
        return approved_manifest()


class Runtime:
    def __init__(
        self, phase: str, progress: int | None = None, error_code: str | None = None
    ) -> None:
        self.phase = phase
        self.progress = progress
        self.error_code = error_code

    def get_homeassistant_ota_runtime_state(self) -> OtaRuntimeSnapshot:
        return OtaRuntimeSnapshot(
            phase=self.phase,
            progress_percent=self.progress,
            error_code=self.error_code,
        )


def projection(phase: str):
    runtime = Runtime(phase)
    ota = T1OtaManager(
        installed_version="2026.10.0",
        manifest_provider=Provider(),
        runtime_state_provider=runtime,
    )
    return ota.project()


def by_topic(messages):
    return {message.topic: message for message in messages}


def test_update_and_prepare_discovery_are_separate_before_prepare() -> None:
    surface = HomeAssistantUpdateSurface(system_id="system-001")
    projected = projection("DISCOVERED")

    messages = by_topic(
        surface.messages(
            manifest=projected.manifest,
            status=projected.status,
        )
    )

    update = messages["homeassistant/update/n3w_t1_homeassistant/config"]
    prepare = messages["homeassistant/button/n3w_t1_homeassistant_prepare/config"]
    assert "device_class" not in update.payload
    assert "command_topic" not in update.payload
    assert prepare.payload["command_topic"] == (
        "gh/v1/system-001/control/t1/homeassistant/ota"
    )
    assert '"action":"PREPARE"' in prepare.payload["payload_press"]
    assert update.retain is True
    assert prepare.retain is True
    system = messages["homeassistant/sensor/n3w_t1_system_ota/config"]
    assert system.payload["state_topic"] == system.payload["json_attributes_topic"] == (
        "gh/v1/system-001/state/t1/homeassistant/ota/attributes"
    )
    assert "command_topic" not in system.payload
    assert "product_ota_status" in system.payload["json_attributes_template"]


def test_install_command_appears_only_when_ready_to_install() -> None:
    surface = HomeAssistantUpdateSurface(system_id="system-001")
    projected = projection("READY_TO_INSTALL")

    messages = by_topic(
        surface.messages(
            manifest=projected.manifest,
            status=projected.status,
        )
    )

    update = messages["homeassistant/update/n3w_t1_homeassistant/config"]
    prepare = messages["homeassistant/button/n3w_t1_homeassistant_prepare/config"]
    assert update.payload["command_topic"] == (
        "gh/v1/system-001/control/t1/homeassistant/ota"
    )
    assert '"action":"INSTALL"' in update.payload["payload_install"]
    assert prepare.payload == b""


def test_state_and_attributes_expose_only_public_projection() -> None:
    surface = HomeAssistantUpdateSurface(system_id="system-001")
    runtime = Runtime("TARGET_DOWNLOADING_VERIFYING", 37)
    ota = T1OtaManager(
        installed_version="2026.10.0",
        manifest_provider=Provider(),
        runtime_state_provider=runtime,
    )
    projected = ota.project()

    messages = by_topic(
        surface.messages(
            manifest=projected.manifest,
            status=projected.status,
        )
    )
    state = messages["gh/v1/system-001/state/t1/homeassistant/ota"].payload
    notice = state.pop("release_summary")
    assert "保持供电和 U 盘连接" in notice
    assert "Home Assistant 可能暂时打不开" in notice
    assert "维护期曲线可能有缺口" in notice
    assert "升级只需点击一次" in notice
    assert "服务恢复，再打开 T1 设备页的「系统更新状态」查看结果" in notice
    attributes = messages[
        "gh/v1/system-001/state/t1/homeassistant/ota/attributes"
    ].payload

    assert state == {
        "installed_version": "2026.10.0",
        "latest_version": "2026.10.4",
        "title": "Home Assistant",
        "in_progress": True,
        "update_percentage": 37,
    }
    assert attributes == {
        "installed_version": "2026.10.0",
        "latest_approved_version": "2026.10.4",
        "update_available": True,
        "ota_phase": "TARGET_DOWNLOADING_VERIFYING",
        "progress_percent_or_null": 37,
        "ready_to_install": False,
        "in_progress": True,
        "error_code_or_null": None,
        "status_message_or_null": None,
        "product_ota_status": None,
    }
    encoded = repr((state, attributes))
    for forbidden in (
        "/dev/",
        "/var/",
        "authorization",
        "usb_serial",
        "target_image_ref",
        "target_archive_sha256",
    ):
        assert forbidden not in encoded


def test_usb_capacity_failure_exposes_prepare_again_and_plain_language_guidance() -> None:
    surface = HomeAssistantUpdateSurface(system_id="system-001")
    runtime = Runtime(
        "TARGET_DOWNLOADING_VERIFYING",
        error_code="ha_usb_predecessor_space_insufficient",
    )
    ota = T1OtaManager(
        installed_version="2026.10.0",
        manifest_provider=Provider(),
        runtime_state_provider=runtime,
    )
    projected = ota.project()
    assert projected.status.in_progress is False

    messages = by_topic(
        surface.messages(
            manifest=projected.manifest,
            status=projected.status,
        )
    )
    prepare = messages["homeassistant/button/n3w_t1_homeassistant_prepare/config"]
    attributes = messages[
        "gh/v1/system-001/state/t1/homeassistant/ota/attributes"
    ].payload

    assert prepare.payload != b""
    assert attributes["error_code_or_null"] == "ha_usb_predecessor_space_insufficient"
    assert "USB 剩余空间不足" in attributes["status_message_or_null"]
    assert "重新点击“准备 Home Assistant 升级”" in attributes["status_message_or_null"]


def test_system_entry_exposes_one_upgrade_button_per_approved_component() -> None:
    from greenhouse_manager.runtime.t1_ota_manager import (
        PRODUCT_INTENT_REQUEST_SCHEMA,
        PRODUCT_INTENT_SCHEMA,
        ProductIntentPanel,
    )

    surface = HomeAssistantUpdateSurface(system_id="system-001")
    projected = projection("READY_TO_INSTALL")
    panel: ProductIntentPanel = {
        "schema": PRODUCT_INTENT_SCHEMA,
        "offers": {
            "manager": {
                "offer_id": "a" * 64, "release_id": "b" * 64, "target_tag": "fresh-fixture",
                "next_action": "UPGRADE", "last_result": None,
            },
            "broker": {
                "offer_id": "c" * 64, "release_id": "d" * 64, "target_tag": "broker-fixture",
                "next_action": "UPGRADE", "last_result": None,
            },
        },
        "usb_eject_state": "SAFE_TO_REMOVE",
    }
    messages = by_topic(surface.messages(
        manifest=projected.manifest, status=projected.status, product_intents=panel,
    ))
    for component in ("manager", "broker"):
        for action in ("check", "prepare", "install", "upgrade"):
            button = messages[f"homeassistant/button/n3w_t1_{component}_{action}/config"]
            assert button.qos == 1 and button.retain is True
            if action == "upgrade":
                assert button.payload["name"].startswith("升级 ")
                assert "请保持供电" in button.payload["name"]
                assert "服务恢复后查看「系统更新状态」" in button.payload["name"]
                assert "entity_category" not in button.payload
                assert button.payload["command_topic"] == "gh/v1/system-001/control/t1/homeassistant/ota"
                assert button.payload["retain"] is False
                assert json.loads(button.payload["payload_press"]) == {
                    "schema": PRODUCT_INTENT_REQUEST_SCHEMA, "component": component,
                    "offer_id": panel["offers"][component]["offer_id"], "action": action.upper(),
                }
            else:
                assert button.payload == b""
    system = messages["homeassistant/sensor/n3w_t1_system_ota/config"]
    assert system.payload["expire_after"] == 30
    assert "SAFE_TO_REMOVE" in system.payload["value_template"]
    attributes = messages["gh/v1/system-001/state/t1/homeassistant/ota/attributes"].payload
    assert attributes["product_ota_intents"]["usb_eject_state"] == "SAFE_TO_REMOVE"
    assert attributes["product_ota_intents"]["observed_at"]
    fresh = by_topic(surface.messages(manifest=projected.manifest, status=projected.status))
    assert fresh["homeassistant/button/n3w_t1_manager_upgrade/config"].payload == b""
    assert fresh["homeassistant/button/n3w_t1_broker_upgrade/config"].payload == b""


@pytest.mark.parametrize(("active", "status", "intent", "message"), [
    (None, "IDLE", "QUEUED", "Manager 已排队"),
    (None, "IDLE", "RUNNING", "Manager 正在处理"),
    ("manager", "APPLYING", "RUNNING", "Manager 升级进行中"),
    ("manager", "ROLLING_BACK", "RUNNING", "Manager 正在恢复"),
    (None, "COMMITTED", None, "Manager 升级成功（当前运行 fresh-observed）"),
    (None, "ROLLED_BACK", None, "Manager 升级失败，已恢复升级前的版本（当前运行 fresh-observed）"),
    (None, "IDLE", "REJECTED", "Manager 升级未开始"),
    (None, "IDLE", "OUTCOME_UNKNOWN", "Manager 结果待核对"),
])
def test_system_entry_displays_observed_upgrade_status(active, status, intent, message) -> None:
    surface = HomeAssistantUpdateSurface(system_id="system-001")
    projected = projection("DISCOVERED")
    snapshot = ProductOtaSnapshot({
        "schema": "gh.n3w-t1-ota-product-status/4",
        "active_component": active,
        "transaction_state_available": True,
        "components": {
            component: {
                "transaction_status": status if component == "manager" else "IDLE", "phase": None,
                "recovery_required": None, "media_state": "NOT_APPLICABLE", "running": True,
                "running_image_tag": "fresh-observed" if component == "manager" else None,
            }
            for component in ("manager", "homeassistant", "broker")
        },
    }, datetime.now(UTC))
    panel = {
        "schema": "gh.n3w-t1-ota-product-intent/1",
        "offers": {"manager": {
            "offer_id": "a" * 64, "release_id": "b" * 64, "target_tag": "candidate",
            "next_action": None, "last_result": intent,
        }},
        "usb_eject_state": "NOT_BOUND",
    }
    messages = by_topic(surface.messages(
        manifest=projected.manifest, status=projected.status, product_status=snapshot, product_intents=panel,
    ))
    system = messages["homeassistant/sensor/n3w_t1_system_ota/config"]
    assert "product_ota_message" in system.payload["value_template"]
    assert "command_topic" not in system.payload
    attributes = messages["gh/v1/system-001/state/t1/homeassistant/ota/attributes"].payload
    assert attributes["product_ota_message"] == message


def test_long_image_tags_keep_terminal_messages_within_ha_sensor_limit() -> None:
    surface = HomeAssistantUpdateSurface(system_id="system-001")
    projected = projection("DISCOVERED")
    components = {
        component: {
            "transaction_status": "ROLLED_BACK", "phase": None,
            "recovery_required": False, "media_state": "NOT_APPLICABLE",
            "running": True, "running_image_tag": "a" * 240,
        }
        for component in ("manager", "homeassistant", "broker")
    }
    # Without latest_component or an active intent, multiple stale ledgers must not be concatenated.
    ambiguous = ProductOtaSnapshot({
        "schema": "gh.n3w-t1-ota-status/4",
        "active_component": None,
        "transaction_state_available": True,
        "components": components,
    }, datetime.now(UTC))
    ambiguous_attrs = by_topic(
        surface.messages(manifest=None, status=projected.status, product_status=ambiguous)
    )["gh/v1/system-001/state/t1/homeassistant/ota/attributes"].payload
    assert "product_ota_message" not in ambiguous_attrs
    assert ambiguous_attrs["product_ota_status"]["components"]["manager"]["running_image_tag"] == "a" * 240

    # With a focused component whose tag would exceed the HA 255-char sensor limit, drop only the tag suffix.
    focused = ProductOtaSnapshot({
        "schema": "gh.n3w-t1-ota-status/5",
        "active_component": None,
        "latest_component": "homeassistant",
        "transaction_state_available": True,
        "components": components,
    }, datetime.now(UTC))
    focused_attrs = by_topic(
        surface.messages(manifest=None, status=projected.status, product_status=focused)
    )["gh/v1/system-001/state/t1/homeassistant/ota/attributes"].payload
    assert focused_attrs["product_ota_message"] == "Home Assistant 升级失败，已恢复升级前的版本"
    assert len(focused_attrs["product_ota_message"] + " · USB 可安全拔除") <= 255


@pytest.mark.parametrize(("intent", "manager_status", "latest", "expected_message"), [
    ("QUEUED", "COMMITTED", None, "Manager 已排队"),
    ("RUNNING", "COMMITTED", None, "Manager 正在处理"),
    ("COMMITTED", "COMMITTED", None, "Manager 升级成功（当前运行 fresh-dc1b3bde17ff）"),
    (None, "COMMITTED", "manager", "Manager 升级成功（当前运行 fresh-dc1b3bde17ff）"),
])
def test_manager_transaction_never_mixes_historical_ha_or_broker_status(
    intent, manager_status, latest, expected_message,
) -> None:
    surface = HomeAssistantUpdateSurface(system_id="system-001")
    projected = projection("DISCOVERED")
    status_doc = {
        "schema": "gh.n3w-t1-ota-status/5" if latest else "gh.n3w-t1-ota-status/4",
        "active_component": None,
        "transaction_state_available": True,
        "components": {
            "manager": {
                "transaction_status": manager_status, "phase": "COMMITTED",
                "recovery_required": False, "media_state": "NOT_APPLICABLE",
                "running": True, "running_image_tag": "fresh-dc1b3bde17ff",
            },
            "homeassistant": {
                "transaction_status": "ROLLED_BACK", "phase": "U13B_ROLLED_BACK",
                "recovery_required": False, "media_state": "EJECT_NOT_VERIFIED",
                "running": True, "running_image_tag": "2026.10.4-5881590f",
            },
            "broker": {
                "transaction_status": "COMMITTED", "phase": "B10A_COMMITTED",
                "recovery_required": False, "media_state": "NOT_APPLICABLE",
                "running": True, "running_image_tag": "2.1.2-3184566d",
            },
        },
    }
    if latest is not None:
        status_doc["latest_component"] = latest
    snapshot = ProductOtaSnapshot(status_doc, datetime.now(UTC))
    offers = {}
    if intent is not None:
        offers["manager"] = {
            "offer_id": "a" * 64, "release_id": "b" * 64, "target_tag": "fresh-dc1b3bde17ff",
            "next_action": None, "last_result": intent,
        }
    panel = {
        "schema": "gh.n3w-t1-ota-product-intent/1",
        "offers": offers,
        "usb_eject_state": "SAFE_TO_REMOVE",
    }
    messages = by_topic(surface.messages(
        manifest=projected.manifest, status=projected.status, product_status=snapshot, product_intents=panel,
    ))
    attributes = messages["gh/v1/system-001/state/t1/homeassistant/ota/attributes"].payload
    assert attributes["product_ota_message"] == expected_message
    assert "Home Assistant" not in attributes["product_ota_message"]
    assert "Broker" not in attributes["product_ota_message"]
    template = messages["homeassistant/sensor/n3w_t1_system_ota/config"].payload["value_template"]
    assert "message[:15] == 'Home Assistant '" in template
    # All three components stay inspectable in attributes while the summary shows one transaction.
    comps = attributes["product_ota_status"]["components"]
    assert comps["homeassistant"]["transaction_status"] == "ROLLED_BACK"
    assert comps["broker"]["transaction_status"] == "COMMITTED"


def test_value_template_appends_usb_eject_only_for_homeassistant_focus() -> None:
    jinja2 = pytest.importorskip("jinja2")
    surface = HomeAssistantUpdateSurface(system_id="system-001")
    projected = projection("DISCOVERED")
    now = datetime.now(UTC)

    def render_for(latest: str) -> str:
        snapshot = ProductOtaSnapshot({
            "schema": "gh.n3w-t1-ota-status/5",
            "active_component": None,
            "latest_component": latest,
            "transaction_state_available": True,
            "components": {
                "manager": {
                    "transaction_status": "COMMITTED", "phase": "COMMITTED",
                    "recovery_required": False, "media_state": "NOT_APPLICABLE",
                    "running": True, "running_image_tag": "fresh-dc1b3bde17ff",
                },
                "homeassistant": {
                    "transaction_status": "ROLLED_BACK", "phase": "U13B_ROLLED_BACK",
                    "recovery_required": False, "media_state": "EJECT_NOT_VERIFIED",
                    "running": True, "running_image_tag": "2026.10.4-5881590f",
                },
                "broker": {
                    "transaction_status": "COMMITTED", "phase": "B10A_COMMITTED",
                    "recovery_required": False, "media_state": "NOT_APPLICABLE",
                    "running": True, "running_image_tag": "2.1.2-3184566d",
                },
            },
        }, now)
        panel = {
            "schema": "gh.n3w-t1-ota-product-intent/1",
            "offers": {},
            "usb_eject_state": "SAFE_TO_REMOVE",
        }
        messages = by_topic(surface.messages(
            manifest=projected.manifest,
            status=projected.status,
            product_status=snapshot,
            product_intents=panel,
        ))
        template_str = messages["homeassistant/sensor/n3w_t1_system_ota/config"].payload["value_template"]
        attrs = messages["gh/v1/system-001/state/t1/homeassistant/ota/attributes"].payload

        def as_timestamp(value, default=None):
            if value is None:
                return default
            if isinstance(value, datetime):
                return value.timestamp()
            return datetime.fromisoformat(value).timestamp()

        env = jinja2.Environment()
        return env.from_string(template_str).render(
            value_json=attrs, now=lambda: now, as_timestamp=as_timestamp,
        )

    assert render_for("manager") == "Manager 升级成功（当前运行 fresh-dc1b3bde17ff）"
    assert render_for("broker") == "Broker 升级成功（当前运行 2.1.2-3184566d）"
    assert render_for("homeassistant") == (
        "Home Assistant 升级失败，已恢复升级前的版本（当前运行 2026.10.4-5881590f） · USB 可安全拔除"
    )


@pytest.mark.parametrize(("active", "ha_status", "phase", "media", "presence", "recovery", "message"), [
    (None, "COMMITTED", "U13A_COMMITTED", "EJECT_NOT_VERIFIED", "OBSERVED", False, "升级成功"),
    (None, "ROLLED_BACK", "U13B_ROLLED_BACK", "EJECT_NOT_VERIFIED", "OBSERVED", False,
     "升级失败，已恢复升级前的版本"),
    ("homeassistant", "ACTIVE", "U11_TARGET_INSTALLED_STARTED", "BINDING_RECORDED", "NOT_OBSERVED", True,
     "正在恢复，请插回本次升级使用的 U 盘"),
    ("homeassistant", "ACTIVE", "U11_TARGET_INSTALLED_STARTED", "BINDING_RECORDED", "OBSERVED", True,
     "正在恢复"),
    ("homeassistant", "ACTIVE", "U11_TARGET_INSTALLED_STARTED", "BINDING_RECORDED", "OBSERVED", False,
     "升级进行中"),
    ("homeassistant", "ACTIVE", "U4_READY_TO_INSTALL", "BINDING_RECORDED", "OBSERVED", False,
     "准备完成，等待安装"),
])
def test_system_entry_preserves_ha_terminal_and_steps(
    active, ha_status, phase, media, presence, recovery, message,
):
    projected = projection("DISCOVERED")
    snapshot = ProductOtaSnapshot({
        "schema": "gh.n3w-t1-ota-status/4",
        "active_component": active,
        "transaction_state_available": True,
        "components": {
            "manager": {"transaction_status": "IDLE"},
            "broker": {"transaction_status": "IDLE"},
            "homeassistant": {
                "transaction_status": ha_status, "phase": phase, "media_state": media,
                "bound_media_presence": presence, "recovery_required": recovery,
                "running": True, "running_image_tag": "2026.10.0-0c73235a",
            },
        },
    }, datetime.now(UTC))
    messages = by_topic(HomeAssistantUpdateSurface(system_id="system-001").messages(
        manifest=projected.manifest, status=projected.status, product_status=snapshot,
    ))
    attributes = messages["gh/v1/system-001/state/t1/homeassistant/ota/attributes"].payload
    version = "（当前运行 2026.10.0-0c73235a）" if active is None else ""
    assert attributes["product_ota_message"] == f"Home Assistant {message}{version}"


def test_status_url_appears_before_install_without_changing_controls() -> None:
    surface = HomeAssistantUpdateSurface(system_id="system-001")
    projected = projection("DISCOVERED")
    url = "https://status.example.test/"
    messages = by_topic(surface.messages(
        manifest=projected.manifest, status=projected.status, status_url=url,
    ))
    discovery = messages[surface.update_discovery_topic].payload
    assert discovery["device"]["configuration_url"] == url
    assert "command_topic" not in discovery
    assert messages[surface.prepare_discovery_topic].payload["device"]["configuration_url"] == url
    assert messages[surface.product_discovery_topic].payload["device"]["configuration_url"] == url
    assert messages[discovery["state_topic"]].payload["release_summary"].endswith(
        f"[查看独立更新状态]({url})"
    )

    default = by_topic(surface.messages(manifest=projected.manifest, status=projected.status))
    assert "configuration_url" not in default[surface.update_discovery_topic].payload["device"]


@pytest.mark.parametrize("installed,expect_install", [
    ("2026.10.0", True),
    ("2026.10.4", False),
    ("2026.10.10", False),
])
def test_kf196_install_command_requires_update_available(
    installed: str,
    expect_install: bool,
) -> None:
    surface = HomeAssistantUpdateSurface(system_id="system-001")
    ota = T1OtaManager(
        installed_version=installed,
        manifest_provider=Provider(),
        runtime_state_provider=Runtime("READY_TO_INSTALL"),
    )
    projected = ota.project()
    messages = by_topic(surface.messages(manifest=projected.manifest, status=projected.status))
    update = messages[surface.update_discovery_topic].payload
    assert ("command_topic" in update) is expect_install
    assert ("payload_install" in update) is expect_install


def _idle_product_snapshot(active: str | None = None, manager_status: str = "IDLE") -> ProductOtaSnapshot:
    return ProductOtaSnapshot(
        {
            "schema": "gh.n3w-t1-ota-status/5",
            "active_component": active,
            "latest_component": "manager" if manager_status != "IDLE" else None,
            "transaction_state_available": True,
            "components": {
                "manager": {
                    "transaction_status": manager_status,
                    "phase": "COMPLETED" if manager_status == "COMMITTED" else "IDLE",
                    "running": True,
                    "running_image_tag": "2026.10.0",
                },
                "broker": {
                    "transaction_status": "IDLE", "running": True, "running_image_tag": "2.1.2",
                },
                "homeassistant": {
                    "transaction_status": "IDLE", "running": True, "running_image_tag": "2026.10.0",
                },
            },
        },
        datetime.now(UTC),
    )


def test_kf196_127_vs_128_journal_limit_and_non_cap_exclusion(tmp_path: Path) -> None:
    import sys

    repo_root = Path(__file__).resolve().parents[4]
    if str(repo_root / "tools") not in sys.path:
        sys.path.insert(0, str(repo_root / "tools"))
    if str(repo_root / "tests" / "tools") not in sys.path:
        sys.path.insert(0, str(repo_root / "tests" / "tools"))

    import n3w_t1_core_updater_product_intent as product
    import test_n3w_t1_core_updater_bootstrap as boot
    import test_n3w_t1_core_updater_release_contract as release
    from n3w_t1_core_updater_product_intent import (
        JOURNAL_LIMIT_REASON,
        MAX_OFFERS,
        OFFERS_WITH_REASONS_OPERATION,
        REQUEST_SCHEMA,
        RESPONSE_REASONS_SCHEMA,
        RESPONSE_SCHEMA,
        ProductIntents,
    )
    from n3w_t1_core_updater_v2_common import sha256_bytes
    from n3w_t1_core_updater_v2_state import V2StateStore
    from test_n3w_t1_core_updater_a2 import NEW, FakeHost, baseline, target

    signer = release.make_signer(tmp_path)
    state_root, releases, _, activation, record = boot.host.__wrapped__(tmp_path)
    boot.write_record(activation, {**record, "trial": None})
    store = V2StateStore(state_root, releases_root=releases)
    intents = ProductIntents(store)
    host = FakeHost()
    baseline_doc = baseline()
    proposal = target("manager", sha256_bytes(release.image_archive(NEW["manager"])))
    proposal, private, rel, _prepared = release.write_install_bundle(
        state_root, proposal, host.inspect_v2(), release.canonical_sha256(baseline_doc.public()), signer,
    )
    offer_id = "7" * 64
    offer = {
        "schema": product.OFFER_SCHEMA,
        "offer_id": offer_id,
        "expires_at_unix": release.EXPIRY,
        "release_id": rel.pin.release_id,
        "target": proposal.public(),
        "baseline": baseline_doc.public(),
    }
    frontend = private / "frontend.json"
    frontend.write_bytes(release.canonical(offer))
    frontend.chmod(0o600)

    # Seed 127 prior journal entries -> new offer is admitted (CHECK) with no cap reason.
    entries_127 = {
        f"manager:{i:064x}": {
            "digest": f"{i:064x}", "action": "UPGRADE", "state": "COMMITTED", "transaction": None,
        }
        for i in range(MAX_OFFERS - 1)
    }
    journal_schema = "gh.n3w-t1-ota-product-intent-journal/1"
    intents._write({"schema": journal_schema, "active": None, "offers": entries_127})
    v2_127 = intents.handle({"schema": REQUEST_SCHEMA, "operation": OFFERS_WITH_REASONS_OPERATION})
    assert v2_127["schema"] == RESPONSE_REASONS_SCHEMA
    assert v2_127["offers"]["manager"]["next_action"] == "CHECK"
    assert v2_127["offers"]["manager"]["unavailable_reason"] is None

    # Seed 128th prior entry -> brand-new offer is blocked ONLY by 128 cap; journal not truncated.
    entries_128 = {
        **entries_127,
        f"manager:{MAX_OFFERS:064x}": {
            "digest": f"{MAX_OFFERS:064x}", "action": "UPGRADE", "state": "COMMITTED", "transaction": None,
        },
    }
    intents._write({"schema": journal_schema, "active": None, "offers": entries_128})

    # Legacy v1 operation stays strictly 5 keys (zero unnegotiated extension for old Manager).
    v1_128 = intents.handle({"schema": REQUEST_SCHEMA, "operation": "offers"})
    assert v1_128["schema"] == RESPONSE_SCHEMA
    assert set(v1_128["offers"]["manager"]) == {
        "offer_id", "release_id", "target_tag", "next_action", "last_result",
    }
    assert v1_128["offers"]["manager"]["next_action"] is None

    # Negotiated v2 operation reports journal_limit_reached, and panel shows exact Chinese prompt.
    v2_128 = intents.handle({"schema": REQUEST_SCHEMA, "operation": OFFERS_WITH_REASONS_OPERATION})
    assert v2_128["offers"]["manager"]["next_action"] is None
    assert v2_128["offers"]["manager"]["unavailable_reason"] == JOURNAL_LIMIT_REASON
    assert len(intents._journal()["offers"]) == MAX_OFFERS

    surface = HomeAssistantUpdateSurface(system_id="system-001")
    projected = projection("DISCOVERED")
    attrs = by_topic(surface.messages(
        manifest=projected.manifest,
        status=projected.status,
        product_status=_idle_product_snapshot(manager_status="COMMITTED"),
        product_intents=v2_128,
    ))["gh/v1/system-001/state/t1/homeassistant/ota/attributes"].payload
    assert "升级记录已达上限，本次升级未开始" in attrs["product_ota_message"]
    assert len(intents._journal()["offers"]) == MAX_OFFERS

    def cap_reason():
        return intents.panel(include_reasons=True)["offers"]["manager"]["unavailable_reason"]

    boot.write_record(activation, record)
    assert cap_reason() is None
    assert json.loads(activation.read_bytes()) == record
    boot.write_record(activation, {})
    assert cap_reason() is None
    boot.write_record(activation, {**record, "trial": None})
    assert cap_reason() == JOURNAL_LIMIT_REASON

    # Active/maintenance transaction in journal MUST NOT misreport cap-full.
    entries_active = {
        **entries_127,
        f"manager:{MAX_OFFERS:064x}": {
            "digest": f"{MAX_OFFERS:064x}", "action": "UPGRADE", "state": "RUNNING", "transaction": None,
        },
    }
    intents._write({
        "schema": journal_schema,
        "active": f"manager:{MAX_OFFERS:064x}",
        "offers": entries_active,
    })
    v2_active = intents.handle({"schema": REQUEST_SCHEMA, "operation": OFFERS_WITH_REASONS_OPERATION})
    assert v2_active["offers"]["manager"]["unavailable_reason"] is None

    # Existing in-flight entry inside the 128-entry journal still resumes safely (CHECKED -> PREPARE).
    in_flight_entries = dict(entries_127)
    raw_offer = intents._offer("manager")
    in_flight_entries[raw_offer.key] = {
        "digest": raw_offer.digest, "action": "CHECK", "state": "CHECKED", "transaction": None,
    }
    assert len(in_flight_entries) == MAX_OFFERS
    intents._write({"schema": journal_schema, "active": None, "offers": in_flight_entries})
    v2_resume = intents.handle({"schema": REQUEST_SCHEMA, "operation": OFFERS_WITH_REASONS_OPERATION})
    assert v2_resume["offers"]["manager"]["unavailable_reason"] is None
    assert v2_resume["offers"]["manager"]["next_action"] == "PREPARE"
    assert v2_resume["offers"]["manager"]["offer_id"] == offer_id


def test_kf196_lost_ipc_receipt_shows_checking_message_until_readback_confirms_terminal() -> None:
    from greenhouse_manager.runtime.t1_ota_manager import (
        PRODUCT_INTENT_REASONS_SCHEMA,
        PRODUCT_INTENT_REQUEST_SCHEMA,
        OtaControlError,
    )

    offer_id = "a" * 64
    panel_state: dict[str, object] = {
        "schema": PRODUCT_INTENT_REASONS_SCHEMA,
        "offers": {
            "manager": {
                "offer_id": offer_id, "release_id": "b" * 64, "target_tag": "2026.10.4",
                "next_action": "UPGRADE", "last_result": None, "unavailable_reason": None,
            },
        },
        "usb_eject_state": "NOT_BOUND",
    }
    status_state: dict[str, object] = _idle_product_snapshot().status

    class FlakyIpcProvider:
        def get_product_intent_panel(self):
            return panel_state

        def get_product_ota_status(self):
            return status_state

        def submit_product_intent(self, component: str, oid: str, action: str) -> None:
            raise OtaControlError("ota_ipc_response_invalid")

    provider = FlakyIpcProvider()
    ota = T1OtaManager(
        installed_version="2026.10.0",
        manifest_provider=Provider(),
        product_status_provider=provider,
        product_intent_provider=provider,
    )
    surface = HomeAssistantUpdateSurface(system_id="system-001")
    with pytest.raises(OtaControlError, match="ota_ipc_response_invalid"):
        ota.handle_control(json.dumps({
            "schema": PRODUCT_INTENT_REQUEST_SCHEMA,
            "component": "manager", "offer_id": offer_id, "action": "UPGRADE",
        }))

    # Before host readback reflects persisted state, panel displays "正在核对升级结果".
    p1 = ota.project()
    assert p1.receipt_pending_component == "manager"
    attrs1 = by_topic(surface.messages(
        manifest=p1.manifest, status=p1.status, product_status=p1.product_status,
        product_intents=p1.product_intents, receipt_pending_component=p1.receipt_pending_component,
    ))["gh/v1/system-001/state/t1/homeassistant/ota/attributes"].payload
    assert "正在核对升级结果" in attrs1["product_ota_message"]

    # Once readback observes actual persisted terminal state (ROLLED_BACK), display reflects real outcome.
    panel_state["offers"]["manager"]["next_action"] = None
    panel_state["offers"]["manager"]["last_result"] = "ROLLED_BACK"
    status_state = _idle_product_snapshot(manager_status="ROLLED_BACK").status
    p2 = ota.project()
    assert p2.receipt_pending_component is None
    attrs2 = by_topic(surface.messages(
        manifest=p2.manifest, status=p2.status, product_status=p2.product_status,
        product_intents=p2.product_intents, receipt_pending_component=p2.receipt_pending_component,
    ))["gh/v1/system-001/state/t1/homeassistant/ota/attributes"].payload
    assert "正在核对升级结果" not in attrs2["product_ota_message"]
    assert "已恢复升级前的版本" in attrs2["product_ota_message"]


def test_kf196_mqtt_puback_loss_is_distinct_from_ipc_receipt_loss() -> None:
    from unittest.mock import Mock

    from greenhouse_manager.runtime.mqtt_service import ManagerMqttService
    from greenhouse_manager.runtime.t1_ota_manager import PRODUCT_INTENT_REQUEST_SCHEMA, OtaControlError

    # MQTT PUBACK loss (publish returns False) logs warning without triggering IPC receipt-pending state.
    ota = T1OtaManager(installed_version="2026.10.0", manifest_provider=Provider())
    service = Mock()
    service.settings.system_id = "system-001"
    service.ota_manager = ota
    service._publish.return_value = False
    service.settings.n3w_t1_ota_manifest_path = "manifest.json"
    service.ha_update = HomeAssistantUpdateSurface(system_id="system-001")
    ManagerMqttService._publish_ota_surface(service)
    assert any(call.args[0].topic.endswith("/ota/attributes") for call in service._publish.call_args_list)

    assert ota.project().receipt_pending_component is None
    # Old-button replay with same-version manifest is rejected without mutating receipt_pending.
    ota_same = T1OtaManager(
        installed_version="2026.10.4",
        manifest_provider=Provider(),
        runtime_state_provider=Runtime("READY_TO_INSTALL"),
    )
    with pytest.raises(OtaControlError, match="ota_update_not_available"):
        ota_same.handle_control(json.dumps({
            "action": "INSTALL", "target_release_id": "homeassistant-2026.10.4",
        }))
    assert ota_same.project().receipt_pending_component is None
    assert PRODUCT_INTENT_REQUEST_SCHEMA


@pytest.mark.parametrize(("action", "prior"), [("PREPARE", "CHECKED"), ("INSTALL", "PREPARED")])
@pytest.mark.parametrize("outcome", ["progress", "active", "removed", "replaced", "expired"])
def test_kf196_multistep_uncertain_receipt(monkeypatch, action, prior, outcome):
    from unittest.mock import Mock

    from greenhouse_manager.runtime import t1_ota_manager as manager

    clock = Mock()
    clock.monotonic.return_value = 100
    monkeypatch.setattr(manager, "time", clock)
    provider = Mock()
    offer = {"offer_id": "a" * 64, "last_result": prior, "next_action": action, "target_tag": "2026.10.4"}
    offers = {"manager": offer}
    provider.get_product_intent_panel.return_value = {"offers": offers, "usb_eject_state": "NOT_BOUND"}
    provider.get_product_ota_status.return_value = _idle_product_snapshot().status
    provider.submit_product_intent.side_effect = manager.OtaControlError("ota_ipc_response_invalid")
    ota = T1OtaManager(installed_version="2026.10.0", manifest_provider=Provider(),
                       product_status_provider=provider, product_intent_provider=provider)
    with pytest.raises(manager.OtaControlError, match="ota_ipc_response_invalid"):
        ota.handle_control(json.dumps({
            "schema": manager.PRODUCT_INTENT_REQUEST_SCHEMA, "component": "manager",
            "offer_id": offer["offer_id"], "action": action,
        }))
    surface = HomeAssistantUpdateSurface(system_id="system-001")
    projection = ota.project()
    assert projection.receipt_pending_component == "manager"
    assert surface._product_message(
        projection.product_status, projection.product_intents, receipt_pending_component="manager",
    ) == "Manager 正在核对升级结果"
    provider.get_product_ota_status.return_value = _idle_product_snapshot(active="broker").status
    assert ota.project().receipt_pending_component is None
    provider.get_product_ota_status.return_value = _idle_product_snapshot().status
    assert ota.project().receipt_pending_component == "manager"
    if outcome == "progress":
        offer["last_result"] = "QUEUED"
    elif outcome == "active":
        provider.get_product_ota_status.return_value = _idle_product_snapshot(active="manager").status
    elif outcome == "removed":
        offers.clear()
    elif outcome == "replaced":
        offer["offer_id"] = "b" * 64
    else:
        clock.monotonic.return_value += 30
    assert ota.project().receipt_pending_component is None
    provider.get_product_ota_status.return_value = _idle_product_snapshot().status
    provider.get_product_intent_panel.side_effect = manager.OtaControlError("ota_ipc_response_invalid")
    assert ota.project().receipt_pending_component is None


def test_kf196_render_missing_status_with_bounded_pending_receipt():
    from datetime import timedelta

    jinja2 = pytest.importorskip("jinja2")
    surface = HomeAssistantUpdateSurface(system_id="system-001")
    p = projection("DISCOVERED")
    messages = by_topic(surface.messages(
        manifest=p.manifest, status=p.status, receipt_pending_component="manager",
    ))
    attrs = messages["gh/v1/system-001/state/t1/homeassistant/ota/attributes"].payload
    template = jinja2.Environment().from_string(
        messages["homeassistant/sensor/n3w_t1_system_ota/config"].payload["value_template"]
    )
    observed = datetime.fromisoformat(attrs["receipt_pending_at"])

    def timestamp(value, default=None):
        if not value:
            return default
        return (value if isinstance(value, datetime) else datetime.fromisoformat(value)).timestamp()

    def render(age):
        return template.render(
            value_json=attrs, now=lambda: observed + timedelta(seconds=age), as_timestamp=timestamp,
        )

    assert render(0) == "Manager 正在核对升级结果"
    assert render(30) == "状态不可用"
    del attrs["receipt_pending_at"]
    attrs["product_ota_message"] = "Manager 升级成功"
    assert render(0) == "状态不可用"
