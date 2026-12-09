from __future__ import annotations

import json
import stat
from pathlib import Path

from greenhouse_manager.ops.node_ota_release_cli import main
from greenhouse_manager.runtime.node_ota_contract import (
    ESP_IMAGE_MAGIC_BYTE,
    FIRMWARE_MIN_BYTES,
)


def _write_fake_bin(path: Path, fill: int = 0x33) -> Path:
    path.write_bytes(bytes([ESP_IMAGE_MAGIC_BYTE]) + bytes([fill]) * (FIRMWARE_MIN_BYTES + 255))
    return path


def test_cli_keygen_sign_verify_and_multimodel_preservation(tmp_path: Path, capsys) -> None:
    key_dir = tmp_path / "keys"
    rc = main(
        [
            "keygen",
            "--output-dir",
            str(key_dir),
            "--base-url",
            "https://ota.hahub.top/node",
            "--minimum-index-sequence",
            "1",
            "--no-passphrase",
        ]
    )
    assert rc == 0
    keygen_out = json.loads(capsys.readouterr().out)
    assert keygen_out["status"] == "NODE_OTA_KEYGEN_OK"
    assert (key_dir / "trust.json").is_file()
    assert (key_dir / "node_ota_public_key.inc").is_file()
    assert stat.S_IMODE((key_dir / "node-ota-signer.pem").stat().st_mode) == 0o600

    # Sign first channel with Wi-Fi C6 model.
    wifi_bin = _write_fake_bin(tmp_path / "wifi_v2.ota.bin", fill=0x11)
    ch1 = tmp_path / "channel-seq1"
    rc = main(
        [
            "sign",
            "--trust",
            str(key_dir / "trust.json"),
            "--private-key",
            str(key_dir / "node-ota-signer.pem"),
            "--firmware-bin",
            str(wifi_bin),
            "--output-dir",
            str(ch1),
            "--hardware-model",
            "greenhouse-wifi-c6",
            "--fw-version",
            "F1.0-RC2-N3W-TARGET-0.2",
            "--fw-build-seq",
            "2",
            "--minimum-from-seq",
            "0",
            "--source-commit-sha",
            "4ac0c38e1234567890abcdef1234567890abcdef",
            "--release-notes",
            "Initial Wi-Fi C6 release",
            "--sequence",
            "1",
            "--no-passphrase",
        ]
    )
    assert rc == 0
    sign1 = json.loads(capsys.readouterr().out)
    assert sign1["status"] == "NODE_OTA_CHANNEL_SIGNED"
    assert sign1["entry_count"] == 1

    # Sign second channel adding LoRa C6 while preserving Wi-Fi C6 entry.
    lora_bin = _write_fake_bin(tmp_path / "lora_v1.ota.bin", fill=0x22)
    ch2 = tmp_path / "channel-seq2"
    rc = main(
        [
            "sign",
            "--trust",
            str(key_dir / "trust.json"),
            "--private-key",
            str(key_dir / "node-ota-signer.pem"),
            "--firmware-bin",
            str(lora_bin),
            "--output-dir",
            str(ch2),
            "--hardware-model",
            "greenhouse-lora-c6",
            "--fw-version",
            "F1.0-LORA-0.1",
            "--fw-build-seq",
            "1",
            "--minimum-from-seq",
            "0",
            "--source-commit-sha",
            "4ac0c38e1234567890abcdef1234567890abcdef",
            "--release-notes",
            "Initial LoRa C6 release",
            "--sequence",
            "2",
            "--highest-observed-sequence",
            "1",
            "--previous-channel-dir",
            str(ch1),
            "--no-passphrase",
        ]
    )
    assert rc == 0
    sign2 = json.loads(capsys.readouterr().out)
    assert sign2["entry_count"] == 2

    # Verify both models from ch2 and check node eligibility output.
    rc = main(
        [
            "verify",
            "--trust",
            str(key_dir / "trust.json"),
            "--channel-dir",
            str(ch2),
            "--hardware-model",
            "greenhouse-wifi-c6",
            "--highest-observed-sequence",
            "2",
            "--node-fw-version",
            "F1.0-RC2-N3W-TARGET-0.1",
            "--node-fw-build-seq",
            "1",
        ]
    )
    assert rc == 0
    verify_out = json.loads(capsys.readouterr().out)
    assert verify_out["status"] == "NODE_OTA_CHANNEL_VERIFIED"
    assert verify_out["eligibility"]["decision"] == "UPGRADE_AVAILABLE"
    assert verify_out["eligibility"]["eligible"] is True


def test_cli_refuses_overwrite_and_rejects_non_monotonic_sequence(tmp_path: Path, capsys) -> None:
    key_dir = tmp_path / "keys"
    assert main(["keygen", "--output-dir", str(key_dir), "--no-passphrase"]) == 0
    capsys.readouterr()

    # Overwrite protection on keygen.
    assert main(["keygen", "--output-dir", str(key_dir), "--no-passphrase"]) == 1
    err = json.loads(capsys.readouterr().err)
    assert err["code"] == "node_ota_output_exists"

    # Non-monotonic sequence rejected on sign.
    fw_bin = _write_fake_bin(tmp_path / "fw.bin")
    rc = main(
        [
            "sign",
            "--trust",
            str(key_dir / "trust.json"),
            "--private-key",
            str(key_dir / "node-ota-signer.pem"),
            "--firmware-bin",
            str(fw_bin),
            "--output-dir",
            str(tmp_path / "out"),
            "--hardware-model",
            "greenhouse-wifi-c6",
            "--fw-version",
            "0.2",
            "--fw-build-seq",
            "2",
            "--source-commit-sha",
            "4ac0c38e1234567890abcdef1234567890abcdef",
            "--release-notes",
            "test",
            "--sequence",
            "5",
            "--highest-observed-sequence",
            "5",
            "--no-passphrase",
        ]
    )
    assert rc == 1
    err = json.loads(capsys.readouterr().err)
    assert err["code"] == "node_ota_sequence_not_strictly_higher"
