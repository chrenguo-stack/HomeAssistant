"""Observe the existing Manager offer through IPC, MQTT discovery and HA storage."""

from __future__ import annotations

import json
import subprocess

import inspect_spare_baseline as baseline

MANAGER_PROBE = r"""
import json
from greenhouse_manager.runtime.config import Settings
from greenhouse_manager.runtime.ha_update import HomeAssistantUpdateSurface
from greenhouse_manager.runtime.t1_ota_ipc import UnixSocketOtaBridge
from greenhouse_manager.runtime.t1_ota_manager import OtaControlError

config = Settings.from_env()
surface = HomeAssistantUpdateSurface(system_id=config.system_id, prefix=config.ha_discovery_prefix)
topic = config.ha_discovery_prefix + "/button/n3w_t1_manager_upgrade/config"
result = {"discovery_topic": topic, "ota_enabled": config.n3w_t1_ota_enabled,
          "ha_discovery_enabled": config.ha_discovery_enabled, "offer": None, "button_name": None}
try:
    panel = UnixSocketOtaBridge(config.n3w_t1_ota_socket_path).get_product_intent_panel()
    result["offer"] = panel["offers"].get("manager")
    message = next(item for item in surface._product_actions(panel) if item.topic == topic)
    if message.payload:
        result["button_name"] = message.payload["name"]
        result["entity_unique_id"] = message.payload["unique_id"]
except OtaControlError as error:
    result["ipc_error"] = error.code
print(json.dumps(result))
"""


def topic_matches(rule, topic):
    levels = topic.split("/")
    parts = rule.split("/")
    for index, part in enumerate(parts):
        if part == "#":
            return index == len(parts) - 1
        if index >= len(levels) or part not in ("+", levels[index]):
            return False
    return len(parts) == len(levels)


def discovery_acl(document, username, topic):
    client = next((entry for entry in document["clients"] if entry.get("username") == username), None)
    default = document["defaultACLAccess"].get("publishClientSend")
    if client is None:
        return {"client_found": False, "default_publish": default, "matching_rule_decisions": []}
    groups = {item["groupname"] for item in client.get("groups", [])}
    roles = {item["rolename"] for item in client.get("roles", [])}
    for group in document.get("groups", []):
        if group.get("groupname") in groups:
            roles.update(item["rolename"] for item in group.get("roles", []))
    decisions = sorted({
        "ALLOW" if rule["allow"] else "DENY"
        for role in document["roles"] if role.get("rolename") in roles
        for rule in role["acls"] if rule.get("acltype") == "publishClientSend" and topic_matches(rule["topic"], topic)
    })
    return {"client_found": True, "default_publish": default, "matching_rule_decisions": decisions}


def manager_registry(document, unique_id):
    fields = ("entity_id", "name", "original_name", "disabled_by", "hidden_by")
    matches = []
    for entity in document["data"]["entities"]:
        identity = entity.get("unique_id")
        if entity.get("platform") != "mqtt" or not isinstance(identity, str):
            continue
        if identity == unique_id or (unique_id is None and identity.endswith("_t1_manager_upgrade")):
            matches.append({key: entity.get(key) for key in fields})
    return matches


def observe(product, host, freeze, prior, offer_id):
    from n3w_t1_core_updater_a1_policy import DYNSEC, HA_STORAGE, MQTT_IDENTITIES

    before = product._journal()
    current = product.panel()["offers"].get("manager")
    entry = before["offers"].get(f"manager:{offer_id}")
    manager = host._runtime("manager")
    report = {"host_offer": current, "requested_intent_state": entry["state"] if entry else None,
              "running_manager": manager["image_ref"], "exact_candidate_ready": bool(
                  current and current["offer_id"] == offer_id
                  and current["release_id"] == freeze["target_release_id"] and current["next_action"] == "UPGRADE"),
              }
    if manager["image_id"] != prior["running"]["manager"]["image_id"]:
        return report
    manager_id = host._container_id("manager")
    try:
        result = subprocess.run(("docker", "exec", "-i", manager_id, "python3", "-I", "-"),
                                input=MANAGER_PROBE, capture_output=True, text=True, check=True, timeout=25)
        projected = json.loads(result.stdout)
    except (OSError, ValueError, subprocess.SubprocessError) as error:
        projected = {"probe_error": type(error).__name__}
    identity = projected.pop("entity_unique_id", None)
    report["manager_projection"] = projected
    topic = projected.get("discovery_topic")
    if topic:
        try:
            identity_file = MQTT_IDENTITIES["manager"].read_text()
            users = [line.split("=", 1)[1] for line in identity_file.splitlines() if line.startswith("GH_MQTT_USERNAME=")]
            baseline.require(len(users) == 1 and users[0], "manager_mqtt_identity_unavailable")
            report["manager_discovery_acl"] = discovery_acl(json.loads(DYNSEC.read_bytes()), users[0], topic)
        except (OSError, ValueError, KeyError, RuntimeError) as error:
            report["manager_discovery_acl"] = {"probe_error": type(error).__name__}
        try:
            logs = subprocess.run(("docker", "logs", "--since", "30m", "--tail", "1200", host._container_id("broker")),
                                  capture_output=True, text=True, check=True, timeout=15)
            lines = (logs.stdout + "\n" + logs.stderr).splitlines()
            report["broker_discovery_denials_in_recent_logs"] = sum(
                topic in line and "denied publish" in line.lower() for line in lines
            )
        except (OSError, ValueError, RuntimeError, subprocess.SubprocessError) as error:
            report["broker_log_probe_error"] = type(error).__name__
    try:
        registry = json.loads((HA_STORAGE / "core.entity_registry").read_bytes())
        report["ha_manager_upgrade_entities"] = manager_registry(registry, identity)
    except (OSError, ValueError, KeyError) as error:
        report["ha_registry_probe_error"] = type(error).__name__
    baseline.require(before == product._journal() and manager_id == host._container_id("manager"),
                     "manager_discovery_snapshot_changed")
    return report
