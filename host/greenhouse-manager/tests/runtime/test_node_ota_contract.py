from __future__ import annotations

import ast
import base64
import hashlib
import json
import shutil
import subprocess
from pathlib import Path

import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from jsonschema import Draft202012Validator

from greenhouse_manager.runtime.dynsec_plan import build_node_provisioning_plan
from greenhouse_manager.runtime.node_ota_contract import (
    COMMAND_SCHEMA,
    ESP_IMAGE_MAGIC_BYTE,
    FIRMWARE_FORMAT_ESP32C6_APP,
    FIRMWARE_MIN_BYTES,
    INDEX_SCHEMA,
    RELEASE_SCHEMA,
    STATUS_SCHEMA,
    TRUST_SCHEMA,
    NodeOtaContractError,
    NodeUpgradeDecision,
    canonical_json_bytes,
    evaluate_node_upgrade_eligibility,
    parse_trust_policy,
    validate_node_ota_command,
    validate_node_ota_status,
    verify_ed25519_signature,
    verify_node_ota_channel_dir,
    verify_node_ota_index,
    verify_node_ota_release,
)
from greenhouse_manager.runtime.topics import (
    node_ota_command_topic,
    node_ota_status_subscription,
    node_ota_status_topic,
    parse_node_ota_status_topic,
)

SCHEMAS_DIR = Path(__file__).resolve().parents[2] / "src/greenhouse_manager/schemas"
NOW = 1_800_000_000
FUTURE = NOW + 3600


def _load_schema(name: str) -> Draft202012Validator:
    schema = json.loads((SCHEMAS_DIR / name).read_text(encoding="utf-8"))
    Draft202012Validator.check_schema(schema)
    return Draft202012Validator(schema)


def _make_fake_esp_image(size: int = FIRMWARE_MIN_BYTES + 128, fill: int = 0x5A) -> bytes:
    return bytes([ESP_IMAGE_MAGIC_BYTE]) + bytes([fill]) * (size - 1)


def _build_fixture_channel(
    tmp_path: Path,
    *,
    hardware_model: str = "greenhouse-wifi-c6",
    fw_version: str = "F1.0-RC2-N3W-TARGET-0.3",
    fw_build_seq: int = 3,
    minimum_from_seq: int = 0,
    sequence: int = 1,
    expires_at_unix: int = FUTURE,
    firmware_bytes: bytes | None = None,
) -> tuple[Ed25519PrivateKey, bytes, Path]:
    private_key = Ed25519PrivateKey.generate()
    pub_der = private_key.public_key().public_bytes(
        encoding=serialization.Encoding.DER,
        format=serialization.PublicFormat.SubjectPublicKeyInfo,
    )
    trust_raw = canonical_json_bytes(
        {
            "schema": TRUST_SCHEMA,
            "base_url": "https://ota.hahub.top/node",
            "minimum_index_sequence": 1,
            "public_key_der_base64": base64.b64encode(pub_der).decode("ascii"),
        }
    )

    fw = _make_fake_esp_image() if firmware_bytes is None else firmware_bytes
    fw_sha = hashlib.sha256(fw).hexdigest()
    rel_dir = f"releases/{hardware_model}-{fw_build_seq}"
    release_rel = f"{rel_dir}/release.json"
    fw_rel = f"{rel_dir}/firmware.ota.bin"

    release_doc = {
        "schema": RELEASE_SCHEMA,
        "hardware_model": hardware_model,
        "fw_version": fw_version,
        "fw_build_seq": fw_build_seq,
        "minimum_from_seq": minimum_from_seq,
        "expires_at_unix": expires_at_unix,
        "source_commit_sha": "4ac0c38e1234567890abcdef1234567890abcdef",
        "release_notes": "Power optimizations and Node OTA rollback guard",
        "firmware": {
            "path": fw_rel,
            "format": FIRMWARE_FORMAT_ESP32C6_APP,
            "size_bytes": len(fw),
            "sha256": fw_sha,
        },
    }
    release_raw = canonical_json_bytes(release_doc)
    release_sig = private_key.sign(release_raw)
    release_sha = hashlib.sha256(release_raw).hexdigest()

    index_doc = {
        "schema": INDEX_SCHEMA,
        "sequence": sequence,
        "expires_at_unix": expires_at_unix,
        "entries": [
            {
                "hardware_model": hardware_model,
                "fw_version": fw_version,
                "fw_build_seq": fw_build_seq,
                "release_path": release_rel,
                "release_sha256": release_sha,
            }
        ],
    }
    index_raw = canonical_json_bytes(index_doc)
    index_sig = private_key.sign(index_raw)

    channel = tmp_path / "channel"
    (channel / rel_dir).mkdir(parents=True)
    (channel / fw_rel).write_bytes(fw)
    (channel / release_rel).write_bytes(release_raw)
    (channel / f"{release_rel}.sig").write_bytes(release_sig)
    (channel / "index.json").write_bytes(index_raw)
    (channel / "index.json.sig").write_bytes(index_sig)
    return private_key, trust_raw, channel


def test_signed_channel_roundtrip_and_json_schemas(tmp_path: Path) -> None:
    _key, trust_raw, channel = _build_fixture_channel(tmp_path)
    trust = parse_trust_policy(trust_raw)
    assert len(trust.raw_public_key) == 32

    _load_schema("gh.node-ota.trust-1.schema.json").validate(json.loads(trust_raw))
    _load_schema("gh.node-ota.index-1.schema.json").validate(
        json.loads((channel / "index.json").read_bytes())
    )

    verified = verify_node_ota_channel_dir(
        trust,
        channel,
        hardware_model="greenhouse-wifi-c6",
        now_unix=NOW,
    )
    _load_schema("gh.node-ota.release-1.schema.json").validate(
        json.loads((channel / verified.entry.release_path).read_bytes())
    )
    assert verified.index.sequence == 1
    assert verified.release.fw_version == "F1.0-RC2-N3W-TARGET-0.3"
    assert verified.release.fw_build_seq == 3
    assert verified.firmware_path.is_file()


@pytest.mark.skipif(shutil.which("openssl") is None, reason="openssl CLI unavailable")
def test_ed25519_interoperability_with_openssl_cli(tmp_path: Path) -> None:
    priv_pem = tmp_path / "signer.pem"
    pub_der = tmp_path / "signer.der"
    payload = tmp_path / "payload.json"
    sig_file = tmp_path / "payload.sig"
    payload.write_bytes(b'{"hello":"node-ota"}\n')

    subprocess.run(
        ["openssl", "genpkey", "-algorithm", "ED25519", "-out", str(priv_pem)],
        check=True,
        capture_output=True,
    )
    subprocess.run(
        ["openssl", "pkey", "-in", str(priv_pem), "-pubout", "-outform", "DER", "-out", str(pub_der)],
        check=True,
        capture_output=True,
    )
    subprocess.run(
        [
            "openssl",
            "pkeyutl",
            "-sign",
            "-inkey",
            str(priv_pem),
            "-rawin",
            "-in",
            str(payload),
            "-out",
            str(sig_file),
        ],
        check=True,
        capture_output=True,
    )

    # OpenSSL-created signature verifies in runtime verifier.
    verify_ed25519_signature(pub_der.read_bytes(), payload.read_bytes(), sig_file.read_bytes())

    # Cryptography-created signature verifies in OpenSSL CLI.
    loaded_priv = serialization.load_pem_private_key(priv_pem.read_bytes(), password=None)
    assert isinstance(loaded_priv, Ed25519PrivateKey)
    py_sig = tmp_path / "py.sig"
    py_sig.write_bytes(loaded_priv.sign(payload.read_bytes()))
    verify_proc = subprocess.run(
        [
            "openssl",
            "pkeyutl",
            "-verify",
            "-pubin",
            "-keyform",
            "DER",
            "-inkey",
            str(pub_der),
            "-rawin",
            "-in",
            str(payload),
            "-sigfile",
            str(py_sig),
        ],
        capture_output=True,
    )
    assert verify_proc.returncode == 0, verify_proc.stderr


def test_negative_security_rejections(tmp_path: Path) -> None:
    private_key, trust_raw, channel = _build_fixture_channel(tmp_path, sequence=5)
    trust = parse_trust_policy(trust_raw)
    index_raw = (channel / "index.json").read_bytes()
    index_sig = (channel / "index.json.sig").read_bytes()

    # Wrong signature / tampered payload.
    with pytest.raises(NodeOtaContractError) as exc:
        verify_node_ota_index(trust, index_raw + b" ", index_sig, now_unix=NOW)
    assert exc.value.code == "node_ota_signature_invalid"

    # Expired index.
    with pytest.raises(NodeOtaContractError) as exc:
        verify_node_ota_index(trust, index_raw, index_sig, now_unix=FUTURE)
    assert exc.value.code == "node_ota_index_expired"

    # Sequence rollback.
    with pytest.raises(NodeOtaContractError) as exc:
        verify_node_ota_index(trust, index_raw, index_sig, now_unix=NOW, highest_observed_sequence=6)
    assert exc.value.code == "node_ota_index_sequence_rollback"

    # Duplicate JSON keys even when validly signed.
    dup_raw = (
        f'{{"schema":"{INDEX_SCHEMA}","sequence":5,"sequence":5,"expires_at_unix":{FUTURE},"entries":[]}}'
    ).encode()
    with pytest.raises(NodeOtaContractError) as exc:
        verify_node_ota_index(trust, dup_raw, private_key.sign(dup_raw), now_unix=NOW)
    assert exc.value.code == "node_ota_json_invalid"

    # Path traversal even when validly signed.
    traversal_raw = canonical_json_bytes(
        {
            "schema": INDEX_SCHEMA,
            "sequence": 6,
            "expires_at_unix": FUTURE,
            "entries": [
                {
                    "hardware_model": "greenhouse-wifi-c6",
                    "fw_version": "0.3",
                    "fw_build_seq": 3,
                    "release_path": "../escape/release.json",
                    "release_sha256": "a" * 64,
                }
            ],
        }
    )
    with pytest.raises(NodeOtaContractError) as exc:
        verify_node_ota_index(trust, traversal_raw, private_key.sign(traversal_raw), now_unix=NOW)
    assert exc.value.code == "node_ota_path_invalid"

    # Tampered firmware binary fails digest check.
    verified = verify_node_ota_channel_dir(trust, channel, hardware_model="greenhouse-wifi-c6", now_unix=NOW)
    bad_bytes = bytearray(verified.firmware_path.read_bytes())
    bad_bytes[-1] ^= 0xFF
    verified.firmware_path.write_bytes(bytes(bad_bytes))
    with pytest.raises(NodeOtaContractError) as exc:
        verify_node_ota_channel_dir(trust, channel, hardware_model="greenhouse-wifi-c6", now_unix=NOW)
    assert exc.value.code == "node_ota_firmware_digest_mismatch"


def test_rejects_bad_esp_image_magic_and_index_release_mismatch(tmp_path: Path) -> None:
    bad_magic = b"\x00" * (FIRMWARE_MIN_BYTES + 64)
    _key, trust_raw, channel = _build_fixture_channel(tmp_path, firmware_bytes=bad_magic)
    trust = parse_trust_policy(trust_raw)
    with pytest.raises(NodeOtaContractError) as exc:
        verify_node_ota_channel_dir(trust, channel, hardware_model="greenhouse-wifi-c6", now_unix=NOW)
    assert exc.value.code == "node_ota_firmware_magic_invalid"

    # Index entry points to release with mismatched model/version.
    private_key, trust_raw2, channel2 = _build_fixture_channel(tmp_path / "m2")
    trust2 = parse_trust_policy(trust_raw2)
    index2 = verify_node_ota_index(
        trust2,
        (channel2 / "index.json").read_bytes(),
        (channel2 / "index.json.sig").read_bytes(),
        now_unix=NOW,
    )
    entry = index2.entries[0]
    mismatched_release = canonical_json_bytes(
        {
            "schema": RELEASE_SCHEMA,
            "hardware_model": "greenhouse-lora-c6",
            "fw_version": entry.fw_version,
            "fw_build_seq": entry.fw_build_seq,
            "minimum_from_seq": 0,
            "expires_at_unix": FUTURE,
            "source_commit_sha": "4ac0c38e1234567890abcdef1234567890abcdef",
            "release_notes": "wrong model",
            "firmware": {
                "path": "releases/other/firmware.ota.bin",
                "format": FIRMWARE_FORMAT_ESP32C6_APP,
                "size_bytes": FIRMWARE_MIN_BYTES,
                "sha256": "b" * 64,
            },
        }
    )
    with pytest.raises(NodeOtaContractError) as exc:
        verify_node_ota_release(
            trust2,
            entry,
            mismatched_release,
            private_key.sign(mismatched_release),
            now_unix=NOW,
        )
    assert exc.value.code == "node_ota_release_digest_mismatch"


def test_eligibility_matrix_prevents_duplicates_downgrades_and_cross_model_flash(tmp_path: Path) -> None:
    _key, trust_raw, channel = _build_fixture_channel(
        tmp_path,
        hardware_model="greenhouse-wifi-c6",
        fw_version="F1.0-RC2-N3W-TARGET-0.4",
        fw_build_seq=4,
        minimum_from_seq=2,
    )
    trust = parse_trust_policy(trust_raw)
    release = verify_node_ota_channel_dir(
        trust, channel, hardware_model="greenhouse-wifi-c6", now_unix=NOW
    ).release

    # Eligible upgrade.
    res = evaluate_node_upgrade_eligibility(
        release,
        node_hardware_model="greenhouse-wifi-c6",
        node_fw_version="F1.0-RC2-N3W-TARGET-0.2",
        node_fw_build_seq=2,
    )
    assert res.eligible is True
    assert res.decision == NodeUpgradeDecision.UPGRADE_AVAILABLE

    # Already up to date (prevents duplicate install).
    res = evaluate_node_upgrade_eligibility(
        release,
        node_hardware_model="greenhouse-wifi-c6",
        node_fw_version="F1.0-RC2-N3W-TARGET-0.4",
        node_fw_build_seq=4,
    )
    assert res.eligible is False
    assert res.decision == NodeUpgradeDecision.ALREADY_UP_TO_DATE

    # Downgrade rejected.
    res = evaluate_node_upgrade_eligibility(
        release,
        node_hardware_model="greenhouse-wifi-c6",
        node_fw_version="F1.0-RC2-N3W-TARGET-0.5",
        node_fw_build_seq=5,
    )
    assert res.eligible is False
    assert res.decision == NodeUpgradeDecision.DOWNGRADE_REJECTED

    # Same build_seq with different fw_version rejected (must bump fw_build_seq).
    res = evaluate_node_upgrade_eligibility(
        release,
        node_hardware_model="greenhouse-wifi-c6",
        node_fw_version="F1.0-RC2-N3W-TARGET-0.4-alt",
        node_fw_build_seq=4,
    )
    assert res.eligible is False
    assert res.decision == NodeUpgradeDecision.DOWNGRADE_REJECTED

    # Source build_seq below minimum_from_seq rejected.
    res = evaluate_node_upgrade_eligibility(
        release,
        node_hardware_model="greenhouse-wifi-c6",
        node_fw_version="F1.0-RC2-N3W-TARGET-0.1",
        node_fw_build_seq=1,
    )
    assert res.eligible is False
    assert res.decision == NodeUpgradeDecision.INCOMPATIBLE_SOURCE_SEQ

    # Hardware model mismatch rejected.
    res = evaluate_node_upgrade_eligibility(
        release,
        node_hardware_model="greenhouse-lora-c6",
        node_fw_version="F1.0-RC2-N3W-TARGET-0.2",
        node_fw_build_seq=2,
    )
    assert res.eligible is False
    assert res.decision == NodeUpgradeDecision.HARDWARE_MODEL_MISMATCH


def test_command_status_schemas_and_existing_dynsec_acl_compatibility() -> None:
    cmd = {
        "schema": COMMAND_SCHEMA,
        "job_id": "job_20261209_0001",
        "node_id": "gh-node-01",
        "hardware_model": "greenhouse-wifi-c6",
        "fw_version": "F1.0-RC2-N3W-TARGET-0.3",
        "fw_build_seq": 3,
        "expires_at_unix": FUTURE,
        "release_url": "https://192.0.2.10:47112/api/v1/node-ota/release",
        "release_sig_url": "https://192.0.2.10:47112/api/v1/node-ota/release.sig",
        "firmware_url": "https://192.0.2.10:47112/api/v1/node-ota/firmware.ota.bin",
        "firmware_sha256": "c" * 64,
        "firmware_size_bytes": 1_200_000,
        "download_token": "tok_0123456789abcdef",
    }
    cmd_raw = canonical_json_bytes(cmd)
    _load_schema("gh.node-ota.command-1.schema.json").validate(cmd)
    assert validate_node_ota_command(cmd_raw, now_unix=NOW)["job_id"] == "job_20261209_0001"

    with pytest.raises(NodeOtaContractError) as exc:
        validate_node_ota_command(cmd_raw, now_unix=FUTURE)
    assert exc.value.code == "node_ota_command_expired"

    status = {
        "schema": STATUS_SCHEMA,
        "node_id": "gh-node-01",
        "hardware_model": "greenhouse-wifi-c6",
        "current_fw_version": "F1.0-RC2-N3W-TARGET-0.2",
        "current_fw_build_seq": 2,
        "job_id": "job_20261209_0001",
        "state": "DOWNLOADING",
        "progress_pct": 45,
        "error_code": None,
        "target_fw_version": "F1.0-RC2-N3W-TARGET-0.3",
        "target_fw_build_seq": 3,
    }
    status_raw = canonical_json_bytes(status)
    _load_schema("gh.node-ota.status-1.schema.json").validate(status)
    assert validate_node_ota_status(status_raw)["state"] == "DOWNLOADING"

    # Topics fit directly under existing per-node DynSec ACLs (zero ACL migration required).
    plan = build_node_provisioning_plan(system_id="greenhouse", node_id="gh-node-01", generation=1)
    cmd_topic = node_ota_command_topic("greenhouse", "gh-node-01")
    status_topic = node_ota_status_topic("greenhouse", "gh-node-01")
    assert cmd_topic == "gh/v1/greenhouse/out/node/gh-node-01/ota/command"
    assert status_topic == "gh/v1/greenhouse/ingress/node/gh-node-01/ota/status"
    assert node_ota_status_subscription("greenhouse") == "gh/v1/greenhouse/ingress/node/+/ota/status"
    parsed = parse_node_ota_status_topic(status_topic)
    assert (parsed.system_id, parsed.node_id) == ("greenhouse", "gh-node-01")

    allowed_pub = {a.topic for a in plan.acls if a.acl_type == "publishClientSend" and a.allow}
    allowed_sub = {a.topic for a in plan.acls if a.acl_type == "subscribePattern" and a.allow}
    assert any(status_topic.startswith(pattern.removesuffix("#")) for pattern in allowed_pub)
    assert any(cmd_topic.startswith(pattern.removesuffix("#")) for pattern in allowed_sub)


def test_runtime_node_ota_contract_never_imports_ops() -> None:
    module_path = Path(__file__).resolve().parents[2] / "src/greenhouse_manager/runtime/node_ota_contract.py"
    tree = ast.parse(module_path.read_text(encoding="utf-8"))
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                assert ".ops" not in alias.name
        elif isinstance(node, ast.ImportFrom) and node.module:
            assert "ops" not in node.module.split(".")
