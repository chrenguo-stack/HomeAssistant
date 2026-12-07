from __future__ import annotations

import base64
import hashlib
import io
import json
import subprocess
import sys
import tarfile
import time
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
from zipfile import ZipFile

import pytest

ROOT = Path(__file__).resolve().parents[2]
for extra in (ROOT / "tools", ROOT / "experiments/n3w_t1_updater"):
    if str(extra) not in sys.path:
        sys.path.insert(0, str(extra))

import build_r10_03_kf175_manager_channel as builder
import run_spare_r10_03_kf175_trial as runner
from n3w_t1_core_stack_release import canonical, make_release
from n3w_t1_core_updater_product_intent import (
    APPROVAL_SCHEMA,
    JOURNAL_SCHEMA,
    OFFER_SCHEMA,
    ProductIntents,
)
from n3w_t1_core_updater_release_contract import (
    INDEX_SCHEMA,
    release_runtime_sha256,
)
from n3w_t1_core_updater_v2_state import V2StateStore


def _make_docker_save_tar(path: Path, tag: str) -> tuple[str, int, str]:
    layer_bytes = b"layer-content-for-r10-03-kf175-test"
    layer_sha = hashlib.sha256(layer_bytes).hexdigest()
    config = {
        "architecture": "arm64",
        "os": "linux",
        "rootfs": {"type": "layers", "diff_ids": [f"sha256:{layer_sha}"]},
        "config": {"User": "greenhouse", "Entrypoint": ["greenhouse-manager"]},
    }
    config_bytes = json.dumps(config, sort_keys=True, separators=(",", ":")).encode()
    config_sha = hashlib.sha256(config_bytes).hexdigest()
    manifest = [{"Config": f"{config_sha}.json", "RepoTags": [tag], "Layers": [f"{layer_sha}/layer.tar"]}]
    manifest_bytes = json.dumps(manifest, separators=(",", ":")).encode()
    with tarfile.open(path, "w") as tar:
        for name, data in (
            (f"{config_sha}.json", config_bytes),
            (f"{layer_sha}/layer.tar", layer_bytes),
            ("manifest.json", manifest_bytes),
        ):
            info = tarfile.TarInfo(name)
            info.size = len(data)
            tar.addfile(info, io.BytesIO(data))
    raw = path.read_bytes()
    return hashlib.sha256(raw).hexdigest(), len(raw), f"sha256:{config_sha}"


def _make_ed25519_keypair(tmp_path: Path) -> tuple[Path, bytes]:
    priv = tmp_path / "signer.pem"
    pub = tmp_path / "signer-public.der"
    subprocess.run(["openssl", "genpkey", "-algorithm", "ED25519", "-out", str(priv)], check=True, capture_output=True)
    subprocess.run(
        ["openssl", "pkey", "-in", str(priv), "-pubout", "-outform", "DER", "-out", str(pub)],
        check=True,
        capture_output=True,
    )
    return priv, pub.read_bytes()


def _sign_and_verify(priv: Path, scratch: Path):
    def sign(raw: bytes) -> bytes:
        p = scratch / "in.bin"
        p.write_bytes(raw)
        res = subprocess.run(
            ["openssl", "pkeyutl", "-sign", "-rawin", "-inkey", str(priv), "-in", str(p)],
            check=True,
            capture_output=True,
        )
        return res.stdout

    def verify(key: bytes, raw: bytes, sig: bytes) -> None:
        k = scratch / "pub.der"
        p = scratch / "in.bin"
        s = scratch / "sig.bin"
        k.write_bytes(key)
        p.write_bytes(raw)
        s.write_bytes(sig)
        subprocess.run(
            [
                "openssl", "pkeyutl", "-verify", "-rawin", "-pubin", "-keyform", "DER",
                "-inkey", str(k), "-in", str(p), "-sigfile", str(s),
            ],
            check=True,
            capture_output=True,
        )

    return sign, verify


def _sample_receipt(business_key_sha: str) -> dict:
    before = make_release({
        "schema": "gh.n3w-t1-core-stack-release/1",
        "stack_version": "0.0.7",
        "product_source_head": "dc1b3bde17ff0000000000000000000000000000",
        "components": {
            "broker": {
                "image": "local/n3w-mosquitto:2.1.2-3184566d",
                "platform": "linux/arm64",
                "identity": {"kind": "tar_sha256", "sha256": "5992cfb4105f31eb80c9f220bc1ae2c6ab6506b8f4b685ccfb74df17865879b6"},
            },
            "homeassistant": {
                "image": "local/n3w-homeassistant:2026.10.4-5881590f",
                "platform": "linux/arm64",
                "identity": {"kind": "tar_sha256", "sha256": "eba1da958fc9c759c30d1cb34445c364e895bcd8d5e6c0d8392ab6849ece9973"},
            },
            "manager": {
                "image": builder.EXPECTED_PREDECESSOR_MANAGER,
                "platform": "linux/arm64",
                "identity": {"kind": "tar_sha256", "sha256": "1" * 64},
            },
        },
        "runtime_contract": {
            "image_binding_modes": {"broker": "dynamic", "homeassistant": "dynamic", "manager": "dynamic"},
            "live_compose_path": "/etc/n3wfc4/docker-compose.yml",
            "service_owners": {
                "broker": "n3wfc4-broker-activation.service",
                "homeassistant": "n3wfc4-services-activation.service",
                "manager": "n3wfc4-services-activation.service",
            },
        },
    })
    running = {
        "broker": {"image_ref": "local/n3w-mosquitto:2.1.2-3184566d", "image_id": "sha256:" + "a" * 64, "platform": "linux/arm64"},
        "homeassistant": {"image_ref": "local/n3w-homeassistant:2026.10.4-5881590f", "image_id": "sha256:" + "b" * 64, "platform": "linux/arm64"},
        "manager": {"image_ref": builder.EXPECTED_PREDECESSOR_MANAGER, "image_id": "sha256:" + "c" * 64, "platform": "linux/arm64"},
    }
    modes = {"broker": "dynamic", "homeassistant": "dynamic", "manager": "dynamic"}
    snapshot = {"runtime": running, "image_binding_modes": modes, "image_bindings": {k: v["image_ref"] for k, v in running.items()}}
    rt_sha = release_runtime_sha256(before, snapshot)
    return {
        "status": "BASELINE_OBSERVED",
        "spare_identity": "MATCH",
        "installed_version": "0.2.0",
        "highest_accepted_version": "0.2.0",
        "activation_phase": "COMMITTED",
        "fixed_entry_sha256": builder.EXPECTED_FIXED_ENTRY_SHA256,
        "slot_sha256": builder.EXPECTED_UPDATER_SLOT_SHA256,
        "accepted_release": before,
        "running": running,
        "image_binding_modes": modes,
        "runtime_binding_sha256": rt_sha,
        "channel": {
            "origin": builder.CHANNEL_ROOT,
            "business_key_sha256": business_key_sha,
            "updater_key_sha256": builder.EXPECTED_UPDATER_KEY_SHA256,
            "local_maximum_observed_sequence": 6,
            "policy_minimum_sequence": 6,
        },
    }


def test_build_r10_03_kf175_channel_end_to_end(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    priv, pub = _make_ed25519_keypair(tmp_path)
    pub_sha = hashlib.sha256(pub).hexdigest()
    receipt = _sample_receipt(pub_sha)
    tar_path = tmp_path / "manager-arm64.tar"
    tar_sha, tar_size, image_id = _make_docker_save_tar(tar_path, builder.EXPECTED_TARGET_MANAGER)
    binding = {
        "schema": "gh.n3w-t1-manager-ota-verification/1",
        "source_head": builder.EXPECTED_SOURCE_HEAD,
        "manager": {
            "image": builder.EXPECTED_TARGET_MANAGER,
            "image_id": image_id,
            "platform": "linux/arm64",
            "tar_sha256": tar_sha,
            "tar_size_bytes": tar_size,
        },
        "recovery_manifest_sha256": "0" * 64,
        "test_only": True,
        "signed_release_included": False,
    }
    binding_bytes = json.dumps(binding, sort_keys=True, indent=2).encode()
    sums_bytes = (
        f"{hashlib.sha256(binding_bytes).hexdigest()}  binding.json\n"
        f"{tar_sha}  manager-arm64.tar\n"
    ).encode()
    zip_path = tmp_path / "manager-candidate.zip"
    with ZipFile(zip_path, "w") as zf:
        zf.writestr("binding.json", binding_bytes)
        zf.write(tar_path, "manager-arm64.tar")
        zf.writestr("SHA256SUMS", sums_bytes)
    zip_sha = hashlib.sha256(zip_path.read_bytes()).hexdigest()

    monkeypatch.setattr(builder, "EXPECTED_BUSINESS_KEY_SHA256", pub_sha)
    monkeypatch.setattr(builder, "EXPECTED_ARTIFACT_ZIP_SHA256", zip_sha)
    monkeypatch.setattr(builder, "EXPECTED_PREDECESSOR_RELEASE_ID", receipt["accepted_release"]["release_id"])
    monkeypatch.setattr(builder, "EXPECTED_PREDECESSOR_RUNTIME_SHA256", receipt["runtime_binding_sha256"])

    sign, verify = _sign_and_verify(priv, tmp_path)
    old_index = canonical({
        "schema": INDEX_SCHEMA,
        "sequence": 6,
        "expires_at_unix": int(time.time()) + 3600,
        "entries": [{
            "component": "manager",
            "release_id": receipt["accepted_release"]["release_id"],
            "release_path": "manager-dc1b3bde17ff/release.json",
            "release_sha256": "2" * 64,
        }],
    })
    old_sig = sign(old_index)

    out_dir = tmp_path / "seq7-out"
    result = builder.build(receipt, zip_path, pub, (old_index, old_sig), sign, verify, out_dir)
    assert result["status"] == "R10_03_KF175_CHANNEL_SIGNED_AND_VERIFIED"
    assert result["index_sequence"] == 7
    assert result["target_stack_version"] == "0.0.8"
    assert (out_dir / "site/index.json").is_file()
    assert (out_dir / "site/index.json.sig").is_file()
    assert (out_dir / "site/manager-2574a3671741/image.tar").is_file()
    assert (out_dir / "site/manager-2574a3671741/release.json").is_file()
    assert (out_dir / "site/manager-2574a3671741/release.json.sig").is_file()
    assert (out_dir / "site/manager-2574a3671741/release.json.compatibility.json").is_file()
    bundle = json.loads((out_dir / "trial-bundle.json").read_bytes())
    assert bundle["schema"] == "gh.n3w-t1-r10-03-kf175-trial-bundle/1"
    assert bundle["freeze"]["index_sequence"] == 7


def test_register_locked_allows_replacing_unexpired_committed_seq6_approval(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    state_root = tmp_path / "state"
    state_root.mkdir(mode=0o700)
    signed_root = state_root / "signed-releases"
    signed_root.mkdir(mode=0o700)
    store = V2StateStore(state_root)
    product = ProductIntents(store)
    _, pub = _make_ed25519_keypair(tmp_path)
    pub_sha = hashlib.sha256(pub).hexdigest()
    receipt = _sample_receipt(pub_sha)
    accepted = receipt["accepted_release"]

    (signed_root / "accepted-release.json").write_bytes(canonical(accepted))
    (signed_root / "accepted-release.json").chmod(0o600)
    trust_doc = {
        "schema": "gh.n3w-t1-ota-release-trust/1",
        "base_url": builder.CHANNEL_ROOT,
        "minimum_index_sequence": 6,
        "public_key_der_base64": base64.b64encode(pub).decode("ascii"),
    }
    (signed_root / "trust.json").write_bytes(canonical(trust_doc))
    (signed_root / "trust.json").chmod(0o600)

    old_approval = {
        "schema": APPROVAL_SCHEMA,
        "manifest_sha256": "3" * 64,
        "expires_at_unix": int(time.time()) + 7200,
        "target": {"component": "manager"},
        "baseline": {"old": True},
    }
    old_raw = canonical(old_approval)
    old_offer_id = hashlib.sha256(old_raw).hexdigest()
    (signed_root / runner.APPROVAL_FILE).write_bytes(old_raw)
    (signed_root / runner.APPROVAL_FILE).chmod(0o600)

    journal_path = state_root / "product-user-intent.json"
    journal = {
        "schema": JOURNAL_SCHEMA,
        "active": None,
        "offers": {
            f"manager:{old_offer_id}": {
                "action": "UPGRADE",
                "state": "COMMITTED",
                "digest": "4" * 64,
                "transaction": "5" * 64,
            }
        },
    }
    journal_path.write_bytes(canonical(journal))
    journal_path.chmod(0o600)

    class FakeHost:
        def inspect_v2(self):
            return {
                "runtime": receipt["running"],
                "image_binding_modes": receipt["image_binding_modes"],
                "image_bindings": {k: v["image_ref"] for k, v in receipt["running"].items()},
                "mqtt_authenticated": {"homeassistant": True, "manager": True},
                "homeassistant_http_status": 401,
            }

        def require_manager_recovery_guard(self):
            return None

        def assert_component_upgradeable(self, component: str):
            assert component == "manager"

    freeze = {
        "channel_origin": builder.CHANNEL_ROOT,
        "business_key_sha256": pub_sha,
        "updater_key_sha256": builder.EXPECTED_UPDATER_KEY_SHA256,
        "index_sequence": 7,
        "manifest_sha256": "6" * 64,
        "target_release_id": "7" * 64,
        "expires_at_unix": int(time.time()) + 3600,
        "predecessor_runtime_sha256": receipt["runtime_binding_sha256"],
    }
    prior = {
        "accepted_release": accepted,
        "running": receipt["running"],
        "runtime_binding_sha256": receipt["runtime_binding_sha256"],
    }
    target = {"component": "manager", "target_image_ref": builder.EXPECTED_TARGET_MANAGER}

    with (
        patch.object(
            runner.probe,
            "local_channel",
            return_value=(
                {
                    "origin": builder.CHANNEL_ROOT,
                    "business_key_sha256": pub_sha,
                    "updater_key_sha256": builder.EXPECTED_UPDATER_KEY_SHA256,
                    "policy_minimum_sequence": 6,
                    "local_maximum_observed_sequence": 6,
                },
                pub,
            ),
        ),
        patch("n3w_t1_core_updater_v2.MultiComponentCoreUpdater.baseline", return_value={"baseline": "v2"}),
    ):
        offer_id = runner.register_locked(store, product, FakeHost(), freeze, prior, target)
        assert len(offer_id) == 64
        assert (signed_root / runner.BACKUP_FILE).read_bytes() == old_raw

        # Unexpired non-committed approval must still be rejected.
        (signed_root / runner.APPROVAL_FILE).write_bytes(old_raw)
        journal["offers"][f"manager:{old_offer_id}"]["state"] = "ROLLED_BACK"
        journal_path.write_bytes(canonical(journal))
        with pytest.raises(RuntimeError, match="unexpired_other_manager_approval"):
            runner.register_locked(store, product, FakeHost(), freeze, prior, target)


def test_inspect_trial_committed_healthy_verifies_frontend_json_digest(tmp_path: Path) -> None:
    state_root = tmp_path / "state"
    state_root.mkdir(mode=0o700)
    signed_root = state_root / "signed-releases"
    signed_root.mkdir(mode=0o700)
    (signed_root / "manager").mkdir(mode=0o700)
    store = V2StateStore(state_root)
    product = ProductIntents(store)
    _, pub = _make_ed25519_keypair(tmp_path)
    receipt = _sample_receipt(hashlib.sha256(pub).hexdigest())
    before = receipt["accepted_release"]

    after = make_release({
        "schema": "gh.n3w-t1-core-stack-release/1",
        "stack_version": "0.0.8",
        "product_source_head": builder.EXPECTED_SOURCE_HEAD,
        "components": {
            **before["components"],
            "manager": {
                "image": builder.EXPECTED_TARGET_MANAGER,
                "platform": "linux/arm64",
                "identity": {"kind": "tar_sha256", "sha256": "8" * 64},
            },
        },
        "runtime_contract": before["runtime_contract"],
    })
    (signed_root / "accepted-release.json").write_bytes(canonical(after))
    (signed_root / "accepted-release.json").chmod(0o600)

    target = {"component": "manager", "target_image_ref": builder.EXPECTED_TARGET_MANAGER}
    freeze = {
        "index_sequence": 7,
        "index_sha256": "a" * 64,
        "manifest_sha256": "b" * 64,
        "target_release_id": after["release_id"],
        "target_stack_version": "0.0.8",
        "predecessor_release_id": before["release_id"],
        "predecessor_runtime_sha256": receipt["runtime_binding_sha256"],
        "expires_at_unix": int(time.time()) + 3600,
    }
    approval = {
        "schema": APPROVAL_SCHEMA,
        "manifest_sha256": freeze["manifest_sha256"],
        "expires_at_unix": freeze["expires_at_unix"],
        "target": target,
        "baseline": {"v2": True},
    }
    approval_raw = canonical(approval)
    offer_id = hashlib.sha256(approval_raw).hexdigest()
    (signed_root / runner.APPROVAL_FILE).write_bytes(approval_raw)
    (signed_root / runner.APPROVAL_FILE).chmod(0o600)

    frontend_doc = {
        "schema": OFFER_SCHEMA,
        "offer_id": offer_id,
        "approval_sha256": offer_id,
        "release_id": after["release_id"],
        "target": target,
    }
    frontend_raw = canonical(frontend_doc)
    frontend_digest = hashlib.sha256(frontend_raw).hexdigest()
    (signed_root / "manager" / "frontend.json").write_bytes(frontend_raw)
    (signed_root / "manager" / "frontend.json").chmod(0o600)

    journal_doc = {
        "schema": JOURNAL_SCHEMA,
        "active": None,
        "offers": {
            f"manager:{offer_id}": {
                "action": "UPGRADE",
                "state": "COMMITTED",
                "digest": frontend_digest,
                "transaction": "9" * 64,
            }
        },
    }
    (state_root / "product-user-intent.json").write_bytes(canonical(journal_doc))
    (state_root / "product-user-intent.json").chmod(0o600)

    record = {
        "status": "COMMITTED",
        "authorization_consumed": True,
        "started_at_unix": 1796610000,
        "signed_release": {
            "release_id": after["release_id"],
            "index_sequence": 7,
            "index_sha256": freeze["index_sha256"],
            "manifest_sha256": freeze["manifest_sha256"],
        },
    }
    running_after = {
        **receipt["running"],
        "manager": {"image_ref": builder.EXPECTED_TARGET_MANAGER, "image_id": "sha256:" + "d" * 64, "platform": "linux/arm64"},
    }
    host = SimpleNamespace(
        inspect_v2=lambda: {
            "runtime": running_after,
            "image_binding_modes": receipt["image_binding_modes"],
            "image_bindings": {k: v["image_ref"] for k, v in running_after.items()},
            "mqtt_authenticated": {"homeassistant": True, "manager": True},
            "homeassistant_http_status": 401,
        }
    )
    prior = {"accepted_release": before, "running": receipt["running"]}
    report: dict = {}
    with (
        patch.object(product, "_product_record", return_value=record),
        patch("n3w_t1_core_updater_release_contract.committed_component_release", return_value=after),
    ):
        status = runner.inspect_trial(store, product, host, freeze, prior, target, report)
    assert status == "R10_03_KF175_COMMITTED_HEALTHY"
    assert report["stack_version"] == "0.0.8"
    assert report["running_images"]["manager"] == builder.EXPECTED_TARGET_MANAGER


def test_main_prepare_uses_real_store_and_worker_locks(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    state_root = tmp_path / "state"
    state_root.mkdir(mode=0o700)
    (state_root / "signed-releases").mkdir(mode=0o700)
    worker_lock = state_root / ".product-intent-worker"
    worker_lock.write_bytes(b"")
    worker_lock.chmod(0o600)
    bundle = {
        "schema": "gh.n3w-t1-r10-03-kf175-trial-bundle/1",
        "freeze": {
            "scope": "SPARE_T1_R10_03_KF175_MANAGER_S1_CHANNEL_ONLY",
            "component": "manager",
            "index_sequence": 7,
            "updater_pyz_sha256": builder.EXPECTED_UPDATER_SLOT_SHA256,
        },
        "target": {"component": "manager"},
        "prior": {"accepted_release": {}, "running": {}},
    }

    def fake_identity(report: dict) -> Path:
        report["slot_sha256"] = builder.EXPECTED_UPDATER_SLOT_SHA256
        return ROOT / "tools"

    with (
        patch.object(runner.probe, "device_identity", side_effect=fake_identity),
        patch.object(runner.baseline, "STATE", state_root),
        patch.object(runner.baseline, "run", return_value=SimpleNamespace(returncode=0)),
        patch.object(runner, "register_locked", return_value="a" * 64),
        patch.object(runner, "inspect_trial", return_value="R10_03_KF175_READY_FOR_ONE_HA_CLICK"),
    ):
        rc = runner.main(bundle, "prepare", runner.APPROVAL_ID)
    assert rc == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["status"] == "R10_03_KF175_READY_FOR_ONE_HA_CLICK"


def test_shell_runner_syntax() -> None:
    script = ROOT / "experiments/n3w_t1_updater/run_r10_03_kf175_spare_trial.sh"
    res = subprocess.run(["bash", "-n", str(script)], capture_output=True, text=True, check=False)
    assert res.returncode == 0, res.stderr
