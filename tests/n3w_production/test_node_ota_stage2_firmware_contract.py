from __future__ import annotations

import base64
import json
import os
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
CORE = ROOT / "firmware/esphome_rc/components/greenhouse_n3w_core"
FW = ROOT / "firmware/esphome_rc/f1_0_rc2"
HOST_TEST_SRC = ROOT / "tests/n3w_production/n3w_node_ota_host_test.cpp"
SCHEMA_DIR = ROOT / "protocols/ota/schemas"


def text(path: Path) -> str:
    return path.read_text(encoding="utf-8")


def test_stage2_firmware_config_and_rollback_contracts() -> None:
    core_yml = text(FW / "packages/core.yml")
    transport_yml = text(FW / "packages/n3w_product_transport.yml")
    display_yml = text(FW / "packages/display.yml")
    target_yml = text(FW / "greenhouse_c6_node.yml")
    init_py = text(CORE / "__init__.py")

    assert 'CONFIG_BOOTLOADER_APP_ROLLBACK_ENABLE: "y"' in core_yml
    assert 'CONFIG_MBEDTLS_CERTIFICATE_BUNDLE: "y"' in core_yml
    assert 'CONFIG_MBEDTLS_CERTIFICATE_BUNDLE_DEFAULT_CMN: "y"' in core_yml

    assert 'include_builtin_idf_component("app_update")' in init_py
    assert 'add_idf_sdkconfig_option("CONFIG_BOOTLOADER_APP_ROLLBACK_ENABLE", True)' in init_py
    assert "set_ota_hardware_model" in init_py
    assert "set_ota_fw_build_seq" in init_py
    assert "set_ota_public_key_hex" in init_py
    assert "set_ota_channel_base_url" in init_py

    assert 'project_version: "F1.0-RC2-N3W-TARGET-0.3"' in target_yml
    assert 'n3w_hardware_model: "greenhouse-wifi-c6"' in target_yml
    assert 'n3w_fw_build_seq: "3"' in target_yml
    assert 'node_ota_channel_url: "https://ota.hahub.top/node"' in target_yml
    assert 'battery_low_threshold: "-1.00"' in target_yml

    assert "set_ota_low_battery_guard" in transport_yml
    assert "set_ota_pre_ota_safety_hook" in transport_yml
    assert "set_ota_unix_time_provider" in transport_yml
    assert "maintenance_display_ready()" in transport_yml
    assert "n3w_maintenance_qr_ready" in transport_yml

    assert "n3w_maintenance_qr_ready" in display_yml
    page4 = display_yml.split("// ─── PAGE 4：", 1)[1].split(
        "// ─── 底部页码与时间 ───", 1
    )[0]
    assert '"离线维护"' in page4
    assert '"扫码升级"' in page4

    glyph_lines = re.findall(r'^\s*glyphs: "(.*)"$', display_yml, flags=re.MULTILINE)
    assert len(glyph_lines) >= 2
    f10_glyphs = glyph_lines[0]
    for line in ("离线维护", "扫码升级"):
        assert set(line) <= set(f10_glyphs)
        assert len(line) * 10 <= 64


def test_stage2_portal_restricts_maintenance_mode_and_stays_transport_free() -> None:
    portal_cpp = text(CORE / "n3w_registration_portal.cpp")
    portal_h = text(CORE / "n3w_registration_portal.h")
    scope = portal_cpp + "\n" + portal_h

    for route in (
        '"/api/v1/ota/status"',
        '"/api/v1/ota/check"',
        '"/api/v1/ota/install-online"',
        '"/api/v1/ota/upload-manifest"',
        '"/api/v1/ota/upload-firmware"',
    ):
        assert route in portal_cpp

    assert "maintenance_only_mode" in portal_cpp
    assert 'root["status"] = "maintenance_only";' in portal_cpp
    assert "esp_http_client" not in scope
    assert "esp_ota_ops" not in scope
    assert "esp_tls" not in scope


def test_stage2_cpp_host_unit_tests_and_python_cli_ed25519_cross_interop(
    tmp_path: Path,
) -> None:
    binary = tmp_path / "n3w_node_ota_host_test"
    compile_cmd = [
        "g++",
        "-std=c++17",
        "-O2",
        "-Wall",
        "-Wextra",
        "-Werror",
        f"-I{CORE}",
        str(CORE / "n3w_node_ota_ed25519.cpp"),
        str(CORE / "n3w_node_ota_core.cpp"),
        str(HOST_TEST_SRC),
        "-o",
        str(binary),
    ]
    subprocess.run(compile_cmd, check=True)

    unit_run = subprocess.run(
        [str(binary)], check=True, capture_output=True, text=True
    )
    assert "N3W_NODE_OTA_HOST_TEST_PASS" in unit_run.stdout

    # Cross-language cryptographic proof: generate Ed25519 keys & signed channel
    # with Stage 1 Python CLI, then verify index + release + firmware in the
    # compiled ESP32-C6 C++ engine!
    key_dir = tmp_path / "keys"
    channel_dir = tmp_path / "channel"
    fw_path = tmp_path / "firmware.ota.bin"
    fw_path.write_bytes(b"\xe9" + b"\x42" * (70 * 1024 - 1))

    env_python = sys.executable
    cli_env = dict(os.environ)
    src_path = str(ROOT / "host/greenhouse-manager/src")
    cli_env["PYTHONPATH"] = (
        f"{src_path}:{cli_env['PYTHONPATH']}"
        if cli_env.get("PYTHONPATH")
        else src_path
    )
    subprocess.run(
        [
            env_python,
            "-m",
            "greenhouse_manager.ops.node_ota_release_cli",
            "keygen",
            "--output-dir",
            str(key_dir),
            "--base-url",
            "https://ota.hahub.top/node",
            "--no-passphrase",
        ],
        check=True,
        env=cli_env,
    )

    subprocess.run(
        [
            env_python,
            "-m",
            "greenhouse_manager.ops.node_ota_release_cli",
            "sign",
            "--trust",
            str(key_dir / "trust.json"),
            "--private-key",
            str(key_dir / "node-ota-signer.pem"),
            "--firmware-bin",
            str(fw_path),
            "--output-dir",
            str(channel_dir),
            "--hardware-model",
            "greenhouse-wifi-c6",
            "--fw-version",
            "F1.0-RC2-N3W-TARGET-0.3",
            "--fw-build-seq",
            "3",
            "--minimum-from-seq",
            "2",
            "--source-commit-sha",
            "0123456789abcdef0123456789abcdef01234567",
            "--release-notes",
            "Stage 2 C++ Ed25519 interop proof",
            "--sequence",
            "1",
            "--expires-at-unix",
            "1900000000",
            "--no-passphrase",
        ],
        check=True,
        env=cli_env,
    )

    trust = json.loads((key_dir / "trust.json").read_text(encoding="utf-8"))
    spki_der = base64.b64decode(trust["public_key_der_base64"])
    assert len(spki_der) == 44
    raw_pubkey_hex = spki_der[-32:].hex()

    verify_run = subprocess.run(
        [str(binary), "--verify-channel", str(channel_dir), raw_pubkey_hex, "1800000000"],
        check=True,
        capture_output=True,
        text=True,
    )
    assert "VERIFIED_RELEASE=F1.0-RC2-N3W-TARGET-0.3 SEQ=3" in verify_run.stdout

    # Tamper 1 byte in index.json -> C++ Ed25519 verifier must reject it!
    index_path = channel_dir / "index.json"
    original = index_path.read_bytes()
    index_path.write_bytes(original + b" ")
    tampered_run = subprocess.run(
        [str(binary), "--verify-channel", str(channel_dir), raw_pubkey_hex, "1800000000"],
        check=False,
        capture_output=True,
        text=True,
    )
    assert tampered_run.returncode == 3
    assert "INDEX_ERROR=index_signature_invalid" in tampered_run.stderr
