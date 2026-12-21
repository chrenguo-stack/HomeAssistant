from __future__ import annotations

import base64
import hashlib
import hmac
import json
import struct
from pathlib import Path

import pytest
from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from jsonschema import Draft202012Validator, ValidationError

REPO_ROOT = Path(__file__).resolve().parents[4]
LORA_DIR = REPO_ROOT / "protocols" / "lora"
SCHEMAS_DIR = LORA_DIR / "schemas"


def _derive_subkey(root: bytes, purpose: str, system_id: str, scope_short: int, key_epoch: int) -> bytes:
    info = (
        b"N3L-V1|"
        + purpose.encode("ascii")
        + b"|"
        + system_id.encode("ascii")
        + b"|"
        + struct.pack(">HH", scope_short, key_epoch)
    )
    return hmac.new(root, info, hashlib.sha256).digest()


def _open_frame(frame: bytes, *, system_id: str, node_key: bytes, link_key: bytes) -> tuple[dict, bytes]:
    assert 36 <= len(frame) <= 128
    magic, ver, ftype, flags, plen, src, dst, epoch, boot_id, seq = struct.unpack(
        ">2sBBBBHHHII", frame[:20]
    )
    assert magic == b"N3" and ver == 1 and len(frame) == 20 + plen + 16
    hdr = frame[:20]
    body = frame[20 : 20 + plen]
    tag = frame[20 + plen :]
    header_dict = {
        "type": ftype,
        "flags": flags,
        "src_short": src,
        "dst_short": dst,
        "key_epoch": epoch,
        "boot_id": boot_id,
        "seq": seq,
    }
    if ftype in (1, 2, 3):
        purpose = {1: "telem", 2: "cmd_req", 3: "cmd_ack"}[ftype]
        scope = src if ftype in (1, 3) else dst
        subkey = _derive_subkey(node_key, purpose, system_id, scope, epoch)
        nonce = struct.pack(">BBHII", ftype, 0, epoch, boot_id, seq)
        plain = AESGCM(subkey).decrypt(nonce, body + tag, hdr)
        return header_dict, plain
    if ftype == 4:
        subkey = _derive_subkey(node_key, "ts1", system_id, dst, epoch)
    else:
        subkey = _derive_subkey(link_key, "link", system_id, 0, epoch)
    expected = hmac.new(subkey, hdr + body, hashlib.sha256).digest()[:16]
    if not hmac.compare_digest(expected, tag):
        raise InvalidTag("hmac mismatch")
    return header_dict, body


def test_core_pin_matches_synced_ewm22m_sha256() -> None:
    pin = json.loads((LORA_DIR / "core-pin.json").read_text(encoding="utf-8"))
    assert pin["upstream_commit"] == "563ab22c550ef457c48c30e5567cbe4c441b91c3"
    assert pin["isolation_boundary"]["main_merge_authorized"] is False
    for entry in pin["synced_files"]:
        local = REPO_ROOT / entry["local_path"]
        assert local.is_file(), f"Missing pinned file: {local}"
        digest = hashlib.sha256(local.read_bytes()).hexdigest()
        assert digest == entry["sha256"], f"Hash drift in {entry['local_path']}"


def test_mqtt_json_schemas_accept_valid_and_reject_invalid() -> None:
    vectors = json.loads((LORA_DIR / "n3l-v1-test-vectors.json").read_text(encoding="utf-8"))
    mapping = [
        ("gh.lora.frame-1.schema.json", "gh_lora_frame_1"),
        ("gh.lora.tx-1.schema.json", "gh_lora_tx_1"),
        ("gh.lora.gw-status-1.schema.json", "gh_lora_gw_status_1"),
    ]
    for schema_file, example_key in mapping:
        schema = json.loads((SCHEMAS_DIR / schema_file).read_text(encoding="utf-8"))
        validator = Draft202012Validator(schema)
        sample = dict(vectors["mqtt_examples"][example_key])
        validator.validate(sample)

        # Unknown property must be rejected (additionalProperties=false)
        bad = dict(sample)
        bad["unexpected_field"] = 1
        with pytest.raises(ValidationError):
            validator.validate(bad)


def test_wire_vectors_valid_and_negative() -> None:
    vectors = json.loads((LORA_DIR / "n3l-v1-test-vectors.json").read_text(encoding="utf-8"))
    sid = vectors["system_id"]
    node_key = bytes.fromhex(vectors["node_root_key_hex"])
    link_key = bytes.fromhex(vectors["cluster_link_key_hex"])

    assert len(vectors["valid_frames"]) == 7
    for entry in vectors["valid_frames"]:
        raw = bytes.fromhex(entry["frame_hex"])
        assert len(raw) == entry["frame_len"] <= 128
        assert base64.b64decode(entry["frame_b64"]) == raw
        hdr, _ = _open_frame(raw, system_id=sid, node_key=node_key, link_key=link_key)
        assert hdr == entry["header"]

    for neg in vectors["negative_frames"]:
        raw = bytes.fromhex(neg["frame_hex"])
        if neg["expected_error"] == "auth":
            with pytest.raises(InvalidTag):
                _open_frame(raw, system_id=sid, node_key=node_key, link_key=link_key)
        elif neg["name"] == "cmd_req_window_exceeds_10s":
            _, plain = _open_frame(raw, system_id=sid, node_key=node_key, link_key=link_key)
            _, issued, expires, _, _ = struct.unpack(">IIIHB", plain[:15])
            assert expires - issued > 10
        elif neg["name"] == "telem_fault_quality_with_nonzero_raw":
            _, plain = _open_frame(raw, system_id=sid, node_key=node_key, link_key=link_key)
            q, val = struct.unpack(">Bi", plain[13:18])
            assert q != 0 and val != 0
