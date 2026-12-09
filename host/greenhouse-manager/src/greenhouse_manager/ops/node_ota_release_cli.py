"""Offline Node OTA Ed25519 keygen, channel signing, and verification CLI."""

from __future__ import annotations

import argparse
import base64
import getpass
import hashlib
import json
import os
import shutil
import sys
import time
from pathlib import Path
from typing import Any

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from ..runtime.node_ota_contract import (
    ESP_IMAGE_MAGIC_BYTE,
    FIRMWARE_FORMAT_ESP32C6_APP,
    FIRMWARE_MAX_BYTES,
    FIRMWARE_MIN_BYTES,
    INDEX_SCHEMA,
    RELEASE_SCHEMA,
    TRUST_SCHEMA,
    NodeOtaContractError,
    canonical_json_bytes,
    evaluate_node_upgrade_eligibility,
    parse_trust_policy,
    verify_node_ota_channel_dir,
    verify_node_ota_index,
)


def _write_private_bytes(path: Path, data: bytes) -> None:
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    try:
        os.write(fd, data)
    finally:
        os.close(fd)


def _load_private_key(path: Path, *, password: bytes | None) -> Ed25519PrivateKey:
    raw = path.read_bytes()
    try:
        loaded = serialization.load_pem_private_key(raw, password=password)
    except (TypeError, ValueError) as exc:
        raise NodeOtaContractError("node_ota_private_key_invalid", str(exc)) from exc
    if not isinstance(loaded, Ed25519PrivateKey):
        raise NodeOtaContractError("node_ota_private_key_invalid", "key is not Ed25519")
    return loaded


def _public_der_from_private(private_key: Ed25519PrivateKey) -> bytes:
    return private_key.public_key().public_bytes(
        encoding=serialization.Encoding.DER,
        format=serialization.PublicFormat.SubjectPublicKeyInfo,
    )


def _format_cpp_pubkey(raw_32: bytes) -> str:
    hex_bytes = ", ".join(f"0x{b:02x}" for b in raw_32)
    return f"inline constexpr std::array<uint8_t, 32> kNodeOtaPublicKey = {{{hex_bytes}}};"


def generate_signer_bundle(
    *,
    output_dir: Path,
    base_url: str,
    minimum_index_sequence: int = 1,
    passphrase: bytes | None = None,
) -> dict[str, Any]:
    if output_dir.exists():
        raise NodeOtaContractError("node_ota_output_exists", f"refusing to overwrite {output_dir}")
    output_dir.mkdir(parents=True, mode=0o700)

    private_key = Ed25519PrivateKey.generate()
    encryption: serialization.KeySerializationEncryption = (
        serialization.BestAvailableEncryption(passphrase) if passphrase else serialization.NoEncryption()
    )
    private_pem = private_key.private_bytes(
        encoding=serialization.Encoding.PEM,
        format=serialization.PrivateFormat.PKCS8,
        encryption_algorithm=encryption,
    )
    public_der = _public_der_from_private(private_key)
    trust_doc = {
        "schema": TRUST_SCHEMA,
        "base_url": base_url.rstrip("/"),
        "minimum_index_sequence": minimum_index_sequence,
        "public_key_der_base64": base64.b64encode(public_der).decode("ascii"),
    }
    trust_raw = canonical_json_bytes(trust_doc)
    trust = parse_trust_policy(trust_raw)

    _write_private_bytes(output_dir / "node-ota-signer.pem", private_pem)
    (output_dir / "node-ota-signer-public.der").write_bytes(public_der)
    (output_dir / "trust.json").write_bytes(trust_raw)
    (output_dir / "node_ota_public_key.inc").write_text(
        _format_cpp_pubkey(trust.raw_public_key) + "\n",
        encoding="utf-8",
    )

    return {
        "status": "NODE_OTA_KEYGEN_OK",
        "output_dir": str(output_dir),
        "public_key_sha256": trust.public_key_sha256,
        "encrypted_private_key": bool(passphrase),
        "base_url": trust.base_url,
        "minimum_index_sequence": trust.minimum_index_sequence,
    }


def build_signed_node_ota_channel(
    *,
    trust_path: Path,
    private_key_path: Path,
    firmware_bin_path: Path,
    output_dir: Path,
    hardware_model: str,
    fw_version: str,
    fw_build_seq: int,
    minimum_from_seq: int,
    source_commit_sha: str,
    release_notes: str,
    sequence: int,
    expires_at_unix: int,
    highest_observed_sequence: int = 0,
    previous_channel_dir: Path | None = None,
    passphrase: bytes | None = None,
    now_unix: int | None = None,
) -> dict[str, Any]:
    if output_dir.exists():
        raise NodeOtaContractError("node_ota_output_exists", f"refusing to overwrite {output_dir}")

    trust = parse_trust_policy(trust_path.read_bytes())
    private_key = _load_private_key(private_key_path, password=passphrase)
    actual_pub_der = _public_der_from_private(private_key)
    if actual_pub_der != trust.public_key_der:
        raise NodeOtaContractError("node_ota_signer_key_mismatch")

    if sequence <= highest_observed_sequence:
        raise NodeOtaContractError("node_ota_sequence_not_strictly_higher")
    if sequence < trust.minimum_index_sequence:
        raise NodeOtaContractError("node_ota_index_sequence_below_minimum")

    if not firmware_bin_path.is_file():
        raise NodeOtaContractError("node_ota_firmware_missing")
    fw_bytes = firmware_bin_path.read_bytes()
    if not (FIRMWARE_MIN_BYTES <= len(fw_bytes) <= FIRMWARE_MAX_BYTES):
        raise NodeOtaContractError("node_ota_firmware_size_invalid")
    if fw_bytes[0] != ESP_IMAGE_MAGIC_BYTE:
        raise NodeOtaContractError("node_ota_firmware_magic_invalid")
    fw_sha256 = hashlib.sha256(fw_bytes).hexdigest()

    # Preserve existing verified entries for OTHER hardware models when updating a multi-model channel.
    preserved_entries: list[dict[str, Any]] = []
    preserved_files: list[tuple[Path, str]] = []
    if previous_channel_dir is not None:
        prev_index = verify_node_ota_index(
            trust,
            (previous_channel_dir / "index.json").read_bytes(),
            (previous_channel_dir / "index.json.sig").read_bytes(),
            now_unix=now_unix,
        )
        if sequence <= prev_index.sequence:
            raise NodeOtaContractError("node_ota_sequence_not_strictly_higher")
        for existing in prev_index.entries:
            if existing.hardware_model == hardware_model:
                continue
            verified_prev = verify_node_ota_channel_dir(
                trust,
                previous_channel_dir,
                hardware_model=existing.hardware_model,
                now_unix=now_unix,
            )
            preserved_entries.append(
                {
                    "hardware_model": existing.hardware_model,
                    "fw_version": existing.fw_version,
                    "fw_build_seq": existing.fw_build_seq,
                    "release_path": existing.release_path,
                    "release_sha256": existing.release_sha256,
                }
            )
            preserved_files.append((previous_channel_dir / existing.release_path, existing.release_path))
            preserved_files.append(
                (previous_channel_dir / f"{existing.release_path}.sig", f"{existing.release_path}.sig")
            )
            preserved_files.append((verified_prev.firmware_path, verified_prev.release.firmware.path))

    # Build release manifest using deterministic path bound to firmware sha256.
    rel_dir = f"releases/{hardware_model}-{fw_build_seq}-{fw_sha256[:12]}"
    fw_rel_path = f"{rel_dir}/firmware.ota.bin"
    release_rel_path = f"{rel_dir}/release.json"
    release_doc = {
        "schema": RELEASE_SCHEMA,
        "hardware_model": hardware_model,
        "fw_version": fw_version,
        "fw_build_seq": fw_build_seq,
        "minimum_from_seq": minimum_from_seq,
        "expires_at_unix": expires_at_unix,
        "source_commit_sha": source_commit_sha,
        "release_notes": release_notes,
        "firmware": {
            "path": fw_rel_path,
            "format": FIRMWARE_FORMAT_ESP32C6_APP,
            "size_bytes": len(fw_bytes),
            "sha256": fw_sha256,
        },
    }
    release_raw = canonical_json_bytes(release_doc)
    release_sha256 = hashlib.sha256(release_raw).hexdigest()
    release_sig = private_key.sign(release_raw)

    new_entry = {
        "hardware_model": hardware_model,
        "fw_version": fw_version,
        "fw_build_seq": fw_build_seq,
        "release_path": release_rel_path,
        "release_sha256": release_sha256,
    }
    all_entries = sorted(
        [*preserved_entries, new_entry],
        key=lambda item: str(item["hardware_model"]),
    )
    index_doc = {
        "schema": INDEX_SCHEMA,
        "sequence": sequence,
        "expires_at_unix": expires_at_unix,
        "entries": all_entries,
    }
    index_raw = canonical_json_bytes(index_doc)
    index_sig = private_key.sign(index_raw)

    output_dir.mkdir(parents=True)
    for src, rel in preserved_files:
        dst = output_dir / rel
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(src, dst)

    (output_dir / rel_dir).mkdir(parents=True, exist_ok=True)
    (output_dir / fw_rel_path).write_bytes(fw_bytes)
    (output_dir / release_rel_path).write_bytes(release_raw)
    (output_dir / f"{release_rel_path}.sig").write_bytes(release_sig)
    (output_dir / "index.json").write_bytes(index_raw)
    (output_dir / "index.json.sig").write_bytes(index_sig)

    # Round-trip self-verify every model entry in the produced channel directory.
    for item in all_entries:
        verify_node_ota_channel_dir(
            trust,
            output_dir,
            hardware_model=str(item["hardware_model"]),
            now_unix=now_unix,
            highest_observed_sequence=highest_observed_sequence,
        )

    return {
        "status": "NODE_OTA_CHANNEL_SIGNED",
        "output_dir": str(output_dir),
        "public_key_sha256": trust.public_key_sha256,
        "sequence": sequence,
        "hardware_model": hardware_model,
        "fw_version": fw_version,
        "fw_build_seq": fw_build_seq,
        "release_sha256": release_sha256,
        "firmware_sha256": fw_sha256,
        "firmware_size_bytes": len(fw_bytes),
        "entry_count": len(all_entries),
    }


def _read_passphrase(args: argparse.Namespace) -> bytes | None:
    if getattr(args, "no_passphrase", False):
        return None
    env_name = getattr(args, "passphrase_env", None)
    if env_name:
        value = os.environ.get(env_name)
        if not value:
            raise NodeOtaContractError("node_ota_passphrase_missing", f"env {env_name} is empty")
        return value.encode("utf-8")
    entered = getpass.getpass("Ed25519 private key passphrase: ")
    return entered.encode("utf-8") if entered else None


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="greenhouse-manager-node-ota-release",
        description="Offline Ed25519 keygen, signing, and verification for Node OTA /node/ channels.",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    keygen = sub.add_parser(
        "keygen", help="Generate an offline Ed25519 Node OTA signer keypair and trust.json."
    )
    keygen.add_argument("--output-dir", type=Path, required=True)
    keygen.add_argument("--base-url", default="https://ota.hahub.top/node")
    keygen.add_argument("--minimum-index-sequence", type=int, default=1)
    keygen.add_argument("--passphrase-env", default=None)
    keygen.add_argument("--no-passphrase", action="store_true")

    sign = sub.add_parser("sign", help="Build and sign a Node OTA static channel directory.")
    sign.add_argument("--trust", type=Path, required=True)
    sign.add_argument("--private-key", type=Path, required=True)
    sign.add_argument("--firmware-bin", type=Path, required=True)
    sign.add_argument("--output-dir", type=Path, required=True)
    sign.add_argument("--hardware-model", required=True)
    sign.add_argument("--fw-version", required=True)
    sign.add_argument("--fw-build-seq", type=int, required=True)
    sign.add_argument("--minimum-from-seq", type=int, default=0)
    sign.add_argument("--source-commit-sha", required=True)
    sign.add_argument("--release-notes", required=True)
    sign.add_argument("--sequence", type=int, required=True)
    sign.add_argument("--highest-observed-sequence", type=int, default=0)
    sign.add_argument("--valid-days", type=int, default=90)
    sign.add_argument("--expires-at-unix", type=int, default=None)
    sign.add_argument("--previous-channel-dir", type=Path, default=None)
    sign.add_argument("--passphrase-env", default=None)
    sign.add_argument("--no-passphrase", action="store_true")

    verify = sub.add_parser("verify", help="Verify a signed Node OTA channel directory against trust.json.")
    verify.add_argument("--trust", type=Path, required=True)
    verify.add_argument("--channel-dir", type=Path, required=True)
    verify.add_argument("--hardware-model", required=True)
    verify.add_argument("--highest-observed-sequence", type=int, default=0)
    verify.add_argument("--node-fw-version", default=None)
    verify.add_argument("--node-fw-build-seq", type=int, default=None)

    return parser


def main(argv: list[str] | None = None) -> int:
    parser = _build_parser()
    args = parser.parse_args(argv)
    try:
        if args.command == "keygen":
            result = generate_signer_bundle(
                output_dir=args.output_dir,
                base_url=args.base_url,
                minimum_index_sequence=args.minimum_index_sequence,
                passphrase=_read_passphrase(args),
            )
        elif args.command == "sign":
            expires_at = (
                args.expires_at_unix
                if args.expires_at_unix is not None
                else int(time.time()) + max(1, args.valid_days) * 86400
            )
            result = build_signed_node_ota_channel(
                trust_path=args.trust,
                private_key_path=args.private_key,
                firmware_bin_path=args.firmware_bin,
                output_dir=args.output_dir,
                hardware_model=args.hardware_model,
                fw_version=args.fw_version,
                fw_build_seq=args.fw_build_seq,
                minimum_from_seq=args.minimum_from_seq,
                source_commit_sha=args.source_commit_sha,
                release_notes=args.release_notes,
                sequence=args.sequence,
                expires_at_unix=expires_at,
                highest_observed_sequence=args.highest_observed_sequence,
                previous_channel_dir=args.previous_channel_dir,
                passphrase=_read_passphrase(args),
            )
        elif args.command == "verify":
            trust = parse_trust_policy(args.trust.read_bytes())
            verified = verify_node_ota_channel_dir(
                trust,
                args.channel_dir,
                hardware_model=args.hardware_model,
                highest_observed_sequence=args.highest_observed_sequence,
            )
            result = {
                "status": "NODE_OTA_CHANNEL_VERIFIED",
                "sequence": verified.index.sequence,
                "hardware_model": verified.release.hardware_model,
                "fw_version": verified.release.fw_version,
                "fw_build_seq": verified.release.fw_build_seq,
                "minimum_from_seq": verified.release.minimum_from_seq,
                "release_sha256": verified.release.raw_sha256,
                "firmware_sha256": verified.release.firmware.sha256,
                "firmware_size_bytes": verified.release.firmware.size_bytes,
            }
            if args.node_fw_version is not None and args.node_fw_build_seq is not None:
                eligibility = evaluate_node_upgrade_eligibility(
                    verified.release,
                    node_hardware_model=args.hardware_model,
                    node_fw_version=args.node_fw_version,
                    node_fw_build_seq=args.node_fw_build_seq,
                )
                result["eligibility"] = {
                    "decision": eligibility.decision.value,
                    "eligible": eligibility.eligible,
                    "reason": eligibility.reason,
                }
        else:
            parser.error(f"Unknown command: {args.command}")
            return 2
    except NodeOtaContractError as exc:
        print(
            json.dumps({"status": "ERROR", "code": exc.code, "detail": exc.detail}, ensure_ascii=False),
            file=sys.stderr,
        )
        return 1

    print(json.dumps(result, ensure_ascii=False, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
