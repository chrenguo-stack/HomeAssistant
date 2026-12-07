from __future__ import annotations

import hashlib
import json
from pathlib import Path

import pytest

from n3w_t1_core_updater_v2_common import (
    A1_CLASSIFICATION_SHA256,
    TARGET_SCHEMA_V2,
    ComponentTarget,
    UpdaterV2Error,
)


REPO_ROOT = Path(__file__).resolve().parents[2]
REVIEW_PATH = REPO_ROOT / "infra/n3w-t1/upgrades/broker-2.1.4-compatibility-review.json"


def _canonical_sha256(payload: dict) -> str:
    raw = json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(raw).hexdigest()


def test_broker_2_1_4_compatibility_review_canonical_digest_and_invariants() -> None:
    doc = json.loads(REVIEW_PATH.read_text(encoding="utf-8"))
    payload = doc["payload"]
    assert doc["canonical_payload_sha256"] == _canonical_sha256(payload)
    assert payload["schema"] == "gh.n3w-t1-core-updater-compatibility/1"
    assert payload["component"] == "broker"
    assert payload["mutation_profile"] == "IMAGE_ONLY_V1"
    assert payload["predecessor_image_ref"] == "local/n3w-mosquitto:2.1.2-3184566d"
    assert payload["target_upstream_tag"] == "eclipse-mosquitto:2.1.4-alpine"
    assert payload["target_platform"] == "linux/arm64"
    assert payload["peer_contracts_compatible"] is True
    assert payload["persistent_schema_compatible"] is True
    assert payload["dynamic_security_json_forward_backward_compatible"] is True
    assert payload["mosquitto_db_persistence_forward_backward_compatible"] is True
    assert payload["rollback_compatible"] is True


def test_component_target_accepts_broker_2_1_4_bound_to_compatibility_review() -> None:
    doc = json.loads(REVIEW_PATH.read_text(encoding="utf-8"))
    review_sha = doc["canonical_payload_sha256"]
    target_doc = {
        "schema": TARGET_SCHEMA_V2,
        "component": "broker",
        "mutation_profile": "IMAGE_ONLY_V1",
        "target_image_ref": "local/n3w-mosquitto:2.1.4-abcdef01",
        "target_platform": "linux/arm64",
        "target_archive_sha256": "1" * 64,
        "artifact_identity": {
            "artifact_id": 1,
            "artifact_digest_sha256": "2" * 64,
            "artifact_name": "n3w-t1-broker-2.1.4-arm64",
        },
        "expected_predecessor_image_ref": "local/n3w-mosquitto:2.1.2-3184566d",
        "rollback_compatible": True,
        "compatibility_evidence": {
            "schema": "gh.n3w-t1-core-updater-compatibility/1",
            "mutation_profile": "IMAGE_ONLY_V1",
            "peer_contracts_compatible": True,
            "persistent_schema_compatible": True,
            "review_evidence_sha256": review_sha,
        },
        "a1_classification_sha256": A1_CLASSIFICATION_SHA256,
    }
    target = ComponentTarget.from_document(target_doc)
    assert target.component == "broker"
    assert target.target_image_ref == "local/n3w-mosquitto:2.1.4-abcdef01"
    assert target.expected_predecessor_image_ref == "local/n3w-mosquitto:2.1.2-3184566d"

    bad_namespace = dict(target_doc, target_image_ref="eclipse-mosquitto:2.1.4-alpine")
    with pytest.raises(UpdaterV2Error, match="target_image_namespace_invalid"):
        ComponentTarget.from_document(bad_namespace)

    not_advanced = dict(target_doc, target_image_ref="local/n3w-mosquitto:2.1.2-3184566d")
    with pytest.raises(UpdaterV2Error, match="target_not_advanced"):
        ComponentTarget.from_document(not_advanced)


def test_frozen_broker_2_1_4_target_manifest_binds_review_and_archive() -> None:
    target_path = REPO_ROOT / "infra/n3w-t1/upgrades/broker-2.1.4.json"
    review_doc = json.loads(REVIEW_PATH.read_text(encoding="utf-8"))
    target = ComponentTarget.load(target_path)
    assert target.component == "broker"
    assert target.mutation_profile == "IMAGE_ONLY_V1"
    assert target.target_image_ref == "local/n3w-mosquitto:2.1.4-5d96ab48"
    assert target.expected_predecessor_image_ref == "local/n3w-mosquitto:2.1.2-3184566d"
    assert target.target_platform == "linux/arm64"
    assert (
        target.target_archive_sha256
        == "e20fd5e3abbc9715d82a8f5d3821e746d71ef1b530e3b146053423e8bb133a8c"
    )
    assert target.rollback_compatible is True
    assert target.a1_classification_sha256 == A1_CLASSIFICATION_SHA256
    assert (
        target.compatibility_evidence["review_evidence_sha256"]
        == review_doc["canonical_payload_sha256"]
    )

