import json
import sys
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

import n3w_t1_core_updater_a1_policy as authority

ROOT = Path(__file__).resolve().parents[2]
sys.path.append(str(ROOT / "experiments/n3w_t1_updater"))
import diagnose_r9_05_manager_ha_offer as diagnose

TOPIC = "homeassistant/button/n3w_t1_manager_upgrade/config"


def test_discovery_diagnostic_only_reports_matching_send_rules():
    exact = {"acltype": "publishClientSend", "topic": TOPIC, "allow": True}
    denied = {"acltype": "publishClientSend", "topic": "homeassistant/button/+/config", "allow": False}
    unrelated = {"acltype": "subscribePattern", "topic": "homeassistant/#", "allow": False}
    document = {
        "defaultACLAccess": {"publishClientSend": False},
        "clients": [{"username": "private-identity", "roles": [{"rolename": "direct"}],
                     "groups": [{"groupname": "shared"}]}],
        "groups": [{"groupname": "shared", "roles": [{"rolename": "indirect"}]}],
        "roles": [{"rolename": "direct", "acls": [exact, unrelated]}, {"rolename": "indirect", "acls": [denied]}],
    }
    assert diagnose.discovery_acl(document, "private-identity", TOPIC) == {
        "client_found": True, "default_publish": False, "matching_rule_decisions": ["ALLOW", "DENY"],
    }
    assert diagnose.discovery_acl(document, "missing", TOPIC)["client_found"] is False


def test_registry_projects_exact_button_and_operator_label():
    entity = {"platform": "mqtt", "unique_id": "n3w_one_t1_manager_upgrade",
              "entity_id": "button.n3w_manager", "name": "Custom label", "original_name": "Expected label",
              "disabled_by": "user", "hidden_by": None, "options": {"private": "value"}}
    another = {**entity, "unique_id": "n3w_two_t1_manager_upgrade"}
    matches = diagnose.manager_registry({"data": {"entities": [entity, another]}}, entity["unique_id"])
    assert matches == [{"entity_id": "button.n3w_manager", "name": "Custom label", "original_name": "Expected label",
                        "disabled_by": "user", "hidden_by": None}]


def test_observer_returns_offer_and_registry_without_credentials(monkeypatch, tmp_path):
    manager_identity = tmp_path / "manager.env"
    manager_identity.write_text("GH_MQTT_USERNAME=covered-user\nGH_MQTT_PASSWORD=excluded-value")
    broker_config = tmp_path / "dynsec.json"
    broker_config.write_text(json.dumps({"defaultACLAccess": {"publishClientSend": False},
                                         "clients": [{"username": "covered-user"}], "roles": []}))
    entry = {"platform": "mqtt", "unique_id": "n3w_one_t1_manager_upgrade", "entity_id": "button.n3w_manager"}
    (tmp_path / "core.entity_registry").write_text(json.dumps({"data": {"entities": [entry]}}))
    monkeypatch.setattr(authority, "DYNSEC", broker_config)
    monkeypatch.setattr(authority, "HA_STORAGE", tmp_path)
    monkeypatch.setattr(authority, "MQTT_IDENTITIES", {"manager": manager_identity})
    offer = {"offer_id": "a" * 64, "release_id": "b" * 64, "target_tag": "fresh-dc1b3bde17ff", "next_action": "UPGRADE"}
    projected = {"offer": offer, "discovery_topic": TOPIC, "button_name": "升级 Manager fresh-dc1b3bde17ff",
                 "entity_unique_id": entry["unique_id"]}
    commands = []

    def run(argv, **kwargs):
        commands.append(argv[:2])
        if argv[:2] == ("docker", "exec"):
            assert "submit_product_intent" not in kwargs["input"]
            return SimpleNamespace(stdout=json.dumps(projected))
        return SimpleNamespace(stdout=f"Denied PUBLISH to {TOPIC} for covered-user\n", stderr="")

    monkeypatch.setattr(diagnose.subprocess, "run", run)
    product = Mock()
    product._journal.return_value = {"offers": {}}
    product.panel.return_value = {"offers": {"manager": offer}}
    host = Mock()
    host._runtime.return_value = {"image_ref": "current", "image_id": "image"}
    prior = {"running": {"manager": {"image_id": "image"}}}
    result = diagnose.observe(product, host, {"target_release_id": offer["release_id"]}, prior, offer["offer_id"])
    assert result["exact_candidate_ready"]
    assert result["broker_discovery_denials_in_recent_logs"] == 1
    assert result["ha_manager_upgrade_entities"][0]["entity_id"] == entry["entity_id"]
    assert result["manager_discovery_acl"]["matching_rule_decisions"] == []
    assert commands == [("docker", "exec"), ("docker", "logs")]
    assert not any(value in json.dumps(result) for value in ("covered-user", "excluded-value", "n3w_one"))
