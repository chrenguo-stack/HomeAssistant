import base64
import json
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.append(str(ROOT / "experiments/n3w_t1_updater"))
import inspect_spare_signing_inputs as probe
from n3w_t1_core_stack_release import make_release, release_material
from n3w_t1_core_updater_common import COMPOSE
from n3w_t1_core_updater_host import LocalHost
from n3w_t1_core_updater_product_intent import ProductIntents
from n3w_t1_core_updater_signed_release import UpdaterV2Error
from n3w_t1_core_updater_v2_state import V2StateStore
from test_n3w_t1_core_updater_release_contract import make_signer


def private_document(path, doc):
    path.write_text(json.dumps(doc))
    path.chmod(0o600)


@pytest.fixture
def inputs(tmp_path, monkeypatch):
    signing = tmp_path / "signing"
    signing.mkdir()
    key, sign = make_signer(signing)
    separate = tmp_path / "updater-key"
    separate.mkdir()
    updater_key, _ = make_signer(separate)
    state = tmp_path / "state"
    state.mkdir(mode=0o700)
    root = state / "signed-releases"
    root.mkdir(mode=0o700)
    manager = root / "manager"
    manager.mkdir(mode=0o700)
    stored = release_material(json.loads((ROOT / "infra/n3w-t1/releases/1.0.0/release.json").read_bytes()))
    stored["runtime_contract"]["live_compose_path"] = str(COMPOSE)
    accepted = make_release(stored)
    runtime = {
        "runtime": {name: {"image_ref": value["image"], "image_id": f"sha256:{number:064x}",
                           "platform": "linux/arm64"}
                    for number, (name, value) in enumerate(accepted["components"].items(), 1)},
        "image_bindings": {name: value["image"] for name, value in accepted["components"].items()},
        "image_binding_modes": accepted["runtime_contract"]["image_binding_modes"],
    }
    index = {"schema": "gh.n3w-t1-ota-single-component-index/1", "sequence": 9, "expires_at_unix": 1,
             "entries": [{"component": "manager", "release_id": "a" * 64,
                          "release_sha256": "b" * 64, "release_path": "candidate/release.json"}]}
    private_document(root / "accepted-release.json", accepted)
    private_document(root / "trust.json", {"schema": "gh.n3w-t1-ota-release-trust/1",
                     "base_url": f"https://{probe.CHANNEL_HOST}{probe.CHANNEL_PREFIX}",
                     "minimum_index_sequence": 5, "public_key_der_base64": base64.b64encode(key).decode()})
    private_document(state / "updater-trust.json", {"schema": "gh.n3w-t1-core-updater-trust/1",
                     "public_key_der_base64": base64.b64encode(updater_key).decode()})
    private_document(manager / "index.json", {**index, "sequence": 7})
    boot = tmp_path / "boot"
    boot.write_text("fixture-boot\n")
    slot = tmp_path / "slot"
    slot.write_bytes(b"fixture-updater-bytes")
    facts = {"boot_id_sha256": probe.digest(boot.read_bytes().strip()),
             "slot_sha256": probe.digest(slot.read_bytes()), "fixed_entry_sha256": probe.digest(slot.read_bytes())}
    monkeypatch.setattr(probe.baseline, "STATE", state)
    monkeypatch.setattr(probe.baseline, "ENTRY", slot)
    monkeypatch.setattr(probe.baseline, "checksum", lambda path: probe.digest(path.read_bytes()))
    monkeypatch.setattr(probe, "BOOT_ID", boot)
    monkeypatch.setattr(probe, "BUSINESS_KEY_SHA256", probe.digest(key))
    monkeypatch.setattr(probe, "UPDATER_KEY_SHA256", probe.digest(updater_key))
    monkeypatch.setattr(LocalHost, "_observe_runtime_bindings_v2", lambda self: runtime)
    pin = {"index_sequence": 8, "index_sha256": "a" * 64, "release_id": "c" * 64, "manifest_sha256": "d" * 64}
    monkeypatch.setattr(V2StateStore, "read_transaction_snapshot", lambda self: ({
        "v2": {"component": "manager", "status": "COMMITTED", "signed_release": pin},
    }, None))
    monkeypatch.setattr(ProductIntents, "pending", lambda self: False)
    raw = json.dumps(index).encode()
    signature = sign(raw)
    monkeypatch.setattr("n3w_t1_core_updater_signed_release._fetch_https",
                        lambda host, path, limit: signature if path.endswith(".sig") else raw)
    return state, runtime, slot, facts


def test_uses_observed_signing_authority_and_reports_expired_index_without_writing(inputs):
    state, _, slot, facts = inputs
    before = {str(path): path.read_bytes() for path in state.rglob("*") if path.is_file()}
    assert probe.sample(facts, slot) == "BASELINE_OBSERVED"
    assert facts["accepted_release"]["stack_version"] == "1.0.0"
    assert facts["channel"]["policy_minimum_sequence"] == 5
    assert facts["channel"]["protected_cache_observations"]["manager"]["sequence"] == 7
    assert facts["channel"]["local_maximum_observed_sequence"] == 8
    assert facts["channel"]["published_index"]["sequence"] == 9
    assert facts["channel"]["published_index"]["expired"] is True
    assert "public_key_der_base64" not in json.dumps(facts)
    assert {str(path): path.read_bytes() for path in state.rglob("*") if path.is_file()} == before


def test_unverified_channel_keeps_only_local_values(inputs, monkeypatch):
    _, _, slot, facts = inputs
    monkeypatch.setattr("n3w_t1_core_updater_signed_release._fetch_https", lambda *_: bytes(64))
    assert probe.sample(facts, slot) == "CHANNEL_CHECK_PENDING"
    assert facts["channel"]["local_maximum_observed_sequence"] == 8
    assert facts["channel"]["published_index"] == {"signature": "UNVERIFIED", "reason": "signed_release_signature_invalid"}


def test_active_intent_stops_before_reading_docker(inputs, monkeypatch):
    _, _, slot, facts = inputs
    monkeypatch.setattr(ProductIntents, "pending", lambda self: True)
    monkeypatch.setattr(LocalHost, "_observe_runtime_bindings_v2", lambda self: pytest.fail("unexpected Docker access"))
    with pytest.raises(RuntimeError, match="ota_transaction_active"):
        probe.sample(facts, slot)


def test_runtime_drift_stops_at_frozen_contract(inputs):
    _, runtime, slot, facts = inputs
    runtime["runtime"]["manager"]["image_ref"] += "-unexpected"
    with pytest.raises(UpdaterV2Error, match="signed_release_accepted_predecessor_drift"):
        probe.sample(facts, slot)


def test_device_snapshot_motion_stops(inputs, monkeypatch):
    _, runtime, slot, facts = inputs

    def fetch(*_):
        runtime["runtime"]["manager"]["image_id"] = "sha256:" + "d" * 64
        return bytes(64)

    monkeypatch.setattr("n3w_t1_core_updater_signed_release._fetch_https", fetch)
    with pytest.raises(RuntimeError, match="signing_input_snapshot_changed"):
        probe.sample(facts, slot)


def test_wrong_spare_identity_stops_before_reading_ota_files(monkeypatch):
    monkeypatch.setattr(probe.os, "geteuid", lambda: 0)
    monkeypatch.setattr(probe.platform, "system", lambda: "Linux")
    monkeypatch.setattr(probe.platform, "machine", lambda: "aarch64")
    monkeypatch.setattr(probe.baseline, "run", lambda *_: SimpleNamespace(returncode=0, stdout="256 SHA256:other"))
    monkeypatch.setattr(probe.baseline, "checksum", lambda _: pytest.fail("unexpected OTA file access"))
    with pytest.raises(RuntimeError, match="spare_t1_identity_mismatch"):
        probe.device_identity({})
