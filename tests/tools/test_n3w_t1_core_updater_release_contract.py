from __future__ import annotations

import base64
import copy
import io
import json
import socket
import subprocess
import sys
import tarfile
from dataclasses import replace
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools"))

import n3w_t1_core_updater_product_entry as product_callbacks
from n3w_t1_core_stack_release import canonical, canonical_sha256, make_release, release_material
from n3w_t1_core_updater import main
from n3w_t1_core_updater_release_contract import (
    CHECKER_CAPABILITIES, CHECKER_VERSION, INDEX_SCHEMA, RELEASE_SCHEMA, TRUST_SCHEMA,
    InstallAuthorization, InstallFacts, SignedMetadata, recheck_component_install, verify_component_release,
)
from n3w_t1_core_updater_v2_common import UpdaterV2Error, sha256_bytes

EXPIRY = 2147483647


def make_signer(tmp_path):
    pem = tmp_path / "fixture.pem"
    payload = tmp_path / "payload"
    openssl = "/usr/bin/openssl"
    subprocess.run((openssl, "genpkey", "-algorithm", "ED25519", "-out", str(pem)), check=True)
    key = subprocess.check_output((openssl, "pkey", "-in", str(pem), "-pubout", "-outform", "DER"))

    def sign(raw):
        payload.write_bytes(raw)
        return subprocess.check_output((openssl, "pkeyutl", "-sign", "-rawin", "-inkey", str(pem), "-in", str(payload)))

    return key, sign


@pytest.fixture
def signer(tmp_path):
    return make_signer(tmp_path)


def image_archive(tag, architecture="arm64"):
    layer = b"synthetic immutable layer"
    config = canonical({
        "architecture": architecture, "os": "linux", "config": {},
        "rootfs": {"type": "layers", "diff_ids": ["sha256:" + sha256_bytes(layer)]},
    })
    config_name = sha256_bytes(config) + ".json"
    manifest = canonical([{"Config": config_name, "Layers": ["layer.tar"], "RepoTags": [tag]}])
    stream = io.BytesIO()
    with tarfile.open(fileobj=stream, mode="w") as archive:
        for name, data in ((config_name, config), ("layer.tar", layer), ("manifest.json", manifest)):
            member = tarfile.TarInfo(name)
            member.size = len(data)
            archive.addfile(member, io.BytesIO(data))
    return stream.getvalue()


def make_manifest(component="manager", *, archive_tag=None, architecture="arm64"):
    original = json.loads((ROOT / "infra/n3w-t1/releases/1.0.0/release.json").read_bytes())
    material = release_material(original)
    material["runtime_contract"]["image_binding_modes"][component] = "dynamic"
    previous = make_release(material)
    target = release_material(previous)
    target["stack_version"] = "1.0.1"
    target["components"][component]["image"] += "-fixture"
    tag = target["components"][component]["image"]
    payload = image_archive(archive_tag or tag, architecture)
    target["components"][component]["identity"] = {"kind": "tar_sha256", "sha256": sha256_bytes(payload)}
    runtime_ids = {
        name: "sha256:" + str(number) * 64 for number, name in enumerate(previous["components"], 1)
    }
    manifest = {
        "schema": RELEASE_SCHEMA, "component": component, "expires_at_unix": EXPIRY,
        "predecessor": previous, "predecessor_runtime_image_ids": runtime_ids,
        "target": make_release(target), "compatibility_sha256": sha256_bytes(b"local compatibility"),
        "archive": {
            "path": "fixture/image.tar", "size_bytes": len(payload), "sha256": sha256_bytes(payload),
            "platform": "linux/arm64",
        },
        "minimum_updater_version": CHECKER_VERSION,
        "required_updater_capabilities": sorted(CHECKER_CAPABILITIES),
    }
    return manifest, payload


def signed_metadata(manifest, signer, *, index_edit=None, raw_edit=None, other_components=()):
    key, sign = signer
    raw = canonical(manifest)
    if raw_edit is not None:
        raw = raw_edit(raw)
    entry = {
        "component": manifest["component"], "release_id": manifest["target"]["release_id"],
        "release_path": "fixture/release.json", "release_sha256": sha256_bytes(raw),
    }
    index = {"schema": INDEX_SCHEMA, "sequence": 5, "expires_at_unix": EXPIRY, "entries": [entry]}
    for component in other_components:
        other, _ = make_manifest(component)
        index["entries"].append({
            "component": component, "release_id": other["target"]["release_id"],
            "release_path": f"{component}/release.json", "release_sha256": sha256_bytes(canonical(other)),
        })
    if index_edit is not None:
        index_edit(index)
    index_raw = canonical(index)
    return SignedMetadata(index_raw, sign(index_raw), raw, sign(raw)), {
        "key": key, "minimum_sequence": 5, "updater_version": CHECKER_VERSION,
        "updater_capabilities": CHECKER_CAPABILITIES,
    }


def observed_stack(manifest):
    before = manifest["predecessor"]
    return {
        "release_id": before["release_id"], "runtime_contract": copy.deepcopy(before["runtime_contract"]),
        "components": {
            name: {
                "reference": component["image"], "platform": component["platform"],
                "runtime_id": manifest["predecessor_runtime_image_ids"][name],
            }
            for name, component in before["components"].items()
        },
    }


def local_facts(release, manifest):
    intent = sha256_bytes(b"fixture intent")
    return InstallFacts(
        transaction_id="fixture-tx", intent_sha256=intent, prepared_release=release.pin,
        predecessor_runtime_sha256=canonical_sha256(observed_stack(manifest)),
        compatibility_sha256=sha256_bytes(b"local compatibility"),
        authorization=InstallAuthorization("fixture-tx", release.pin, intent, EXPIRY, False),
        recovery_ready=True, capacity_ready=True,
    )


@pytest.mark.parametrize("component", ("manager", "broker", "homeassistant"))
def test_component_install_rechecks_cached_materials_offline(component, signer, monkeypatch):
    manifest, payload = make_manifest(component)
    metadata, policy = signed_metadata(
        manifest, signer, other_components=set(("manager", "broker", "homeassistant")) - {component},
    )
    prepared = verify_component_release(metadata, **policy)
    facts = local_facts(prepared, manifest)

    def forbidden(*args, **kwargs):
        pytest.fail("offline install attempted a network connection")

    monkeypatch.setattr(socket, "create_connection", forbidden)
    monkeypatch.setattr(socket.socket, "connect", forbidden)
    archive = io.BytesIO(payload)
    assert recheck_component_install(metadata, facts, archive, **policy) == prepared
    assert prepared.component == component
    assert archive.tell() == 0


@pytest.mark.parametrize(("fault", "reason"), [
    ("index_signature", "signature_invalid"),
    ("manifest_signature", "signature_invalid"),
    ("foreign_key", "signature_invalid"),
    ("unsupported_key_encoding", "trust_key_invalid"),
    ("index_digest", "index_manifest_binding_mismatch"),
    ("index_release_id", "stack_scope_mismatch"),
    ("index_component", "stack_scope_mismatch"),
    ("index_duplicate", "index_entries_invalid"),
    ("stale_sequence", "index_sequence_too_old"),
    ("expired_index", "signed_release_expired"),
    ("expired_manifest", "signed_release_expired"),
    ("unsafe_path", "signed_release_path_invalid"),
    ("duplicate_fields", "signed_release_json_invalid"),
    ("extra_field", "signed_release_document_invalid"),
    ("zero", "stack_contract_invalid"),
    ("contract_only", "stack_scope_mismatch"),
    ("contract_and_component", "stack_scope_mismatch"),
    ("multiple_components", "stack_scope_mismatch"),
    ("same_tag", "target_reference_conflict"),
    ("wrong_platform", "archive_binding_mismatch"),
    ("wrong_archive", "archive_binding_mismatch"),
    ("bad_size", "archive_binding_mismatch"),
    ("missing_peer_id", "predecessor_image_ids_invalid"),
    ("newer_updater", "updater_version_insufficient"),
    ("unsupported_capability", "updater_capabilities_unsupported"),
])
def test_signed_release_rejects_invalid_contract(fault, reason, signer):
    manifest, _ = make_manifest()
    if fault in {"zero", "contract_only", "contract_and_component", "multiple_components", "same_tag"}:
        target = release_material(manifest["target"])
        if fault in {"zero", "contract_only"}:
            target["components"] = copy.deepcopy(manifest["predecessor"]["components"])
        if fault in {"contract_only", "contract_and_component"}:
            target["runtime_contract"]["live_compose_path"] += ".other"
        if fault == "multiple_components":
            target["components"]["broker"]["image"] += "-second"
        if fault == "same_tag":
            target["components"]["manager"]["image"] = manifest["predecessor"]["components"]["manager"]["image"]
        manifest["target"] = make_release(target)
    elif fault == "expired_manifest":
        manifest["expires_at_unix"] = 1
    elif fault == "extra_field":
        manifest["command"] = "fixture"
    elif fault == "wrong_platform":
        manifest["archive"]["platform"] = "linux/amd64"
    elif fault == "wrong_archive":
        manifest["archive"]["sha256"] = "b" * 64
    elif fault == "bad_size":
        manifest["archive"]["size_bytes"] = True
    elif fault == "missing_peer_id":
        del manifest["predecessor_runtime_image_ids"]["broker"]
    elif fault == "newer_updater":
        manifest["minimum_updater_version"] = "9.0.0"
    elif fault == "unsupported_capability":
        manifest["required_updater_capabilities"].append("UNSUPPORTED")

    def edit_index(index):
        entry = index["entries"][0]
        if fault == "index_digest":
            entry["release_sha256"] = "f" * 64
        elif fault == "index_release_id":
            entry["release_id"] = "f" * 64
        elif fault == "index_component":
            entry["component"] = "broker"
        elif fault == "index_duplicate":
            index["entries"].append(entry.copy())
        elif fault == "stale_sequence":
            index["sequence"] -= 1
        elif fault == "expired_index":
            index["expires_at_unix"] = 1
        elif fault == "unsafe_path":
            entry["release_path"] = "../not-allowed.json"

    def edit_raw(raw):
        if fault == "duplicate_fields":
            return raw.replace(b'"component":"manager"', b'"component":"broker","component":"manager"', 1)
        return raw

    metadata, policy = signed_metadata(manifest, signer, index_edit=edit_index, raw_edit=edit_raw)
    if fault == "index_signature":
        metadata = replace(metadata, index_signature=metadata.manifest_signature)
    elif fault == "manifest_signature":
        metadata = replace(metadata, manifest_signature=metadata.index_signature)
    elif fault == "foreign_key":
        policy["key"] = policy["key"][:-32] + b"\x00" * 32
    elif fault == "unsupported_key_encoding":
        policy["key"] = policy["key"][-32:]
    with pytest.raises(UpdaterV2Error, match=reason):
        verify_component_release(metadata, **policy)


@pytest.mark.parametrize(("fault", "reason"), [
    ("metadata_changed", "signature_invalid"),
    ("metadata_missing", "metadata_size_invalid"),
    ("prepared_pin_changed", "prepared_pin_mismatch"),
    ("predecessor", "predecessor_drift"),
    ("peer", "predecessor_drift"),
    ("contract", "predecessor_drift"),
    ("compatibility", "compatibility_unverified"),
    ("missing_authorization", "authorization_invalid"),
    ("wrong_transaction", "authorization_invalid"),
    ("wrong_release", "authorization_invalid"),
    ("wrong_intent", "authorization_invalid"),
    ("consumed", "authorization_invalid"),
    ("expired", "authorization_invalid"),
    ("recovery", "recovery_unverified"),
    ("capacity", "capacity_insufficient"),
    ("size", "archive_length_mismatch"),
    ("digest", "archive_digest_mismatch"),
    ("target_tag", "archive_identity_invalid"),
    ("artifact_platform", "archive_identity_invalid"),
])
def test_install_rejects_before_admitting(fault, reason, signer):
    manifest, payload = make_manifest(
        archive_tag="local/greenhouse-manager:other" if fault == "target_tag" else None,
        architecture="amd64" if fault == "artifact_platform" else "arm64",
    )
    metadata, policy = signed_metadata(manifest, signer)
    release = verify_component_release(metadata, **policy)
    facts = local_facts(release, manifest)
    if fault == "metadata_changed":
        metadata = replace(metadata, manifest=metadata.manifest + b" ")
    elif fault == "metadata_missing":
        metadata = replace(metadata, manifest=b"")
    elif fault == "prepared_pin_changed":
        facts = replace(facts, prepared_release=replace(release.pin, index_sha256="a" * 64))
    elif fault in {"predecessor", "peer", "contract"}:
        observed = observed_stack(manifest)
        if fault == "contract":
            observed["runtime_contract"]["live_compose_path"] += ".other"
        else:
            name = "manager" if fault == "predecessor" else "broker"
            observed["components"][name]["runtime_id"] = "sha256:" + "a" * 64
        facts = replace(facts, predecessor_runtime_sha256=canonical_sha256(observed))
    elif fault == "compatibility":
        facts = replace(facts, compatibility_sha256="a" * 64)
    elif fault == "missing_authorization":
        facts = replace(facts, authorization=None)
    elif fault in {"wrong_transaction", "wrong_release", "wrong_intent", "consumed", "expired"}:
        value = {
            "wrong_transaction": {"transaction_id": "different"},
            "wrong_release": {"release": replace(release.pin, index_sequence=1)},
            "wrong_intent": {"intent_sha256": "a" * 64},
            "consumed": {"consumed": True},
            "expired": {"expires_at_unix": 1},
        }[fault]
        facts = replace(facts, authorization=replace(facts.authorization, **value))
    elif fault == "recovery":
        facts = replace(facts, recovery_ready=False)
    elif fault == "capacity":
        facts = replace(facts, capacity_ready=False)
    elif fault == "size":
        payload += b" "
    elif fault == "digest":
        payload = b" " + payload[1:]
    with pytest.raises(UpdaterV2Error, match=reason):
        recheck_component_install(metadata, facts, io.BytesIO(payload), **policy)


def test_updater_cli_verifies_local_cache_without_constructing_host(signer, tmp_path, capsys, monkeypatch):
    manifest, payload = make_manifest("broker")
    metadata, policy = signed_metadata(manifest, signer)
    trust = tmp_path / "trust.json"
    trust.write_bytes(canonical({
        "schema": TRUST_SCHEMA, "base_url": "https://releases.example.test/ota",
        "minimum_index_sequence": policy["minimum_sequence"],
        "public_key_der_base64": base64.b64encode(signer[0]).decode(),
    }))
    local = {
        "index.json": metadata.index, "index.json.sig": metadata.index_signature,
        "release.json": metadata.manifest, "release.json.sig": metadata.manifest_signature, "image.tar": payload,
    }
    for filename, contents in local.items():
        (tmp_path / filename).write_bytes(contents)
    monkeypatch.setattr("n3w_t1_core_updater.LocalHost", lambda: pytest.fail("host access in read-only checker"))
    args = [
        "check-component-release", "--trust-policy", str(trust), "--cache-directory", str(tmp_path),
        "--image-tar", str(tmp_path / "image.tar"),
    ]
    assert main(args) == 0
    result = json.loads(capsys.readouterr().out)
    assert result["status"] == "CACHED_COMPONENT_RELEASE_VERIFIED"
    assert result["component"] == "broker"
    assert result["archive_sha256"] == sha256_bytes(payload)
    (tmp_path / "index.json.sig").unlink()
    assert main(args) == 1
    assert json.loads(capsys.readouterr().out)["reason"] == "signed_release_local_input_unavailable"


def write_install_bundle(state_root, component_target, snapshot, baseline_sha, signer, *, archive=None):
    from dataclasses import asdict

    from n3w_t1_core_updater_common import COMPOSE
    from n3w_t1_core_updater_release_contract import PREPARED_SCHEMA

    component = component_target.component
    manifest, _ = make_manifest(component)
    before = release_material(manifest["predecessor"])
    before["runtime_contract"]["live_compose_path"] = str(COMPOSE)
    before["runtime_contract"]["image_binding_modes"] = snapshot["image_binding_modes"]
    for name, record in before["components"].items():
        record["image"] = snapshot["image_bindings"][name]
    manifest["predecessor"] = make_release(before)
    manifest["predecessor_runtime_image_ids"] = {
        name: facts["image_id"] for name, facts in snapshot["runtime"].items()
    }

    after = release_material(manifest["predecessor"])
    after["stack_version"] = "1.0.1"
    after["components"][component] = {
        "image": component_target.target_image_ref, "platform": component_target.target_platform,
        "identity": {"kind": "tar_sha256", "sha256": component_target.target_archive_sha256},
    }
    manifest["target"] = make_release(after)
    if archive is None:
        archive = image_archive(component_target.target_image_ref)
    assert sha256_bytes(archive) == component_target.target_archive_sha256
    manifest["archive"].update(sha256=sha256_bytes(archive), size_bytes=len(archive))

    compatibility = {
        "schema": "gh.n3w-t1-core-updater-compatibility/1", "component": component,
        "mutation_profile": "IMAGE_ONLY_V1", "peer_contracts_compatible": True,
        "persistent_schema_compatible": True, "rollback_compatible": True,
        "database_migration_required": False, "config_migration_required": False,
        "runtime_template_change_required": False,
    }
    review_digest = canonical_sha256(compatibility)
    manifest["compatibility_sha256"] = review_digest
    component_target = replace(component_target, compatibility_evidence={
        **component_target.compatibility_evidence, "review_evidence_sha256": review_digest,
    })
    metadata, policy = signed_metadata(manifest, signer)
    release = verify_component_release(metadata, **policy)

    root = state_root / "signed-releases"
    destination = root / component
    state_root.mkdir(mode=0o700, exist_ok=True)
    root.mkdir(mode=0o700)
    destination.mkdir(mode=0o700)
    prepared = {
        "schema": PREPARED_SCHEMA, "release": asdict(release.pin),
        "target_sha256": canonical_sha256(component_target.public()), "baseline_sha256": baseline_sha,
    }
    files = {
        root / "trust.json": canonical({
            "schema": TRUST_SCHEMA, "base_url": "https://releases.example.test/ota",
            "minimum_index_sequence": policy["minimum_sequence"],
            "public_key_der_base64": base64.b64encode(signer[0]).decode(),
        }),
        root / "accepted-release.json": canonical(manifest["predecessor"]),
        destination / "index.json": metadata.index,
        destination / "index.json.sig": metadata.index_signature,
        destination / "release.json": metadata.manifest,
        destination / "release.json.sig": metadata.manifest_signature,
        destination / "prepared.json": canonical(prepared),
        destination / "compatibility.json": canonical({
            "payload": compatibility, "canonical_payload_sha256": review_digest,
            "canonicalization": "sorted compact UTF-8 JSON",
        }),
        destination / "archive.tar": archive,
    }
    for path, contents in files.items():
        path.write_bytes(contents)
        path.chmod(0o600)
    return component_target, destination, release, canonical_sha256(prepared)


def write_install_authorization(destination, release, transaction_id, authorization_id, *, expires_at=EXPIRY):
    from dataclasses import asdict

    from n3w_t1_core_updater_release_contract import AUTHORIZATION_SCHEMA

    authority = destination / "install-authorization.json"
    authority.write_bytes(canonical({
        "schema": AUTHORIZATION_SCHEMA, "transaction_id": transaction_id,
        "release": asdict(release.pin), "intent_sha256": sha256_bytes(authorization_id.encode()),
        "expires_at_unix": expires_at,
    }))
    authority.chmod(0o600)


@pytest.mark.parametrize(("fault", "reason"), [
    (None, None),
    ("no_cache", "protected_directory_invalid"),
    ("bad_signature", "signature_invalid"),
    ("peer_drift", "predecessor_drift"),
    ("wrong_intent", "install_authorization_invalid"),
    ("expired_authority", "install_authorization_invalid"),
    ("missing_authority", "local_input_unavailable"),
    ("world_writable_archive", "local_input_unavailable"),
    ("same_tag_conflict", "target_image_conflict"),
    ("capacity", "capacity_insufficient"),
    ("replay", "install_authorization_invalid"),
])
def test_manager_product_apply_requires_offline_signed_admission(signer, tmp_path, monkeypatch, fault, reason):
    import n3w_t1_core_updater_v2 as core
    from n3w_t1_core_updater_v2_common import APPLY_CONFIRMATION_V2, TX_SCHEMA_V2
    from n3w_t1_core_updater_v2_state import V2StateStore
    from test_n3w_t1_core_updater_a2 import FakeHost, FakePolicy, NEW, OLD, baseline, target

    owner = core.os.geteuid()
    if owner != 0:
        original_root = core.os.geteuid
        # Simulate the root entry gate without changing ownership requirements inside the cache reader.
        monkeypatch.setattr(core, "os", type("SimulatedOs", (), {"geteuid": staticmethod(lambda: 0)}))
        assert original_root() == owner
    host = FakeHost()
    store = V2StateStore(tmp_path / "state")
    manager_target = target("manager", sha256_bytes(image_archive(NEW["manager"])))
    baseline_record = baseline()
    manager_target, destination, release, transaction_id = write_install_bundle(
        store.root, manager_target, host.inspect_v2(), canonical_sha256(baseline_record.public()), signer,
    )
    authorization = "N3W_T1_CORE_UPDATER_MANAGER_OFFLINE_TEST"
    write_install_authorization(
        destination, release, transaction_id, authorization, expires_at=1 if fault == "expired_authority" else EXPIRY,
    )
    archive = destination / "archive.tar"
    if fault == "no_cache":
        archive = tmp_path / "unsigned.tar"
        archive.write_bytes((destination / "archive.tar").read_bytes())
        destination.rename(destination.with_name("unsigned"))
    elif fault == "bad_signature":
        (destination / "release.json.sig").write_bytes(b"x" * 64)
    elif fault == "peer_drift":
        host.image_ids[OLD["broker"]] = "sha256:" + "f" * 64
    elif fault == "wrong_intent":
        authorization += "_WRONG"
    elif fault == "missing_authority":
        (destination / "install-authorization.json").unlink()
    elif fault == "world_writable_archive":
        archive.chmod(0o666)
    elif fault == "same_tag_conflict":
        host.verify_image_archive = lambda *_: "sha256:" + "f" * 64
    elif fault == "capacity":
        host.image_ids.pop(NEW["manager"])
        host.image_storage_available_bytes = lambda: 0
    elif fault == "replay":
        store.write({
            "schema": TX_SCHEMA_V2, "phase": "COMMITTED", "status": "COMMITTED",
            "authorization_id_sha256": sha256_bytes(authorization.encode()), "authorization_consumed": True,
        })
        store.prepare_new()

    def no_network(*args, **kwargs):
        pytest.fail("INSTALL attempted a network connection")

    monkeypatch.setattr(socket, "create_connection", no_network)
    monkeypatch.setattr(socket.socket, "connect", no_network)
    updater = core.MultiComponentCoreUpdater(host, store, FakePolicy())
    if reason:
        with pytest.raises(UpdaterV2Error, match=reason):
            updater.apply(manager_target, baseline_record, archive,
                          authorization_id=authorization, confirmation=APPLY_CONFIRMATION_V2)
        assert store.read() is None
        assert host.events == ["release-guard"]
        assert host.bindings == OLD
    else:
        result = updater.apply(manager_target, baseline_record, archive,
                               authorization_id=authorization, confirmation=APPLY_CONFIRMATION_V2)
        assert result["status"] == "PASS"
        assert store.read()["signed_release"]["release_id"] == release.pin.release_id
        assert host.events == ["quiesce:manager", "rewrite:manager", "activate:manager", "release-guard"]


@pytest.mark.parametrize(("fault", "reason"), [
    (None, None),
    ("unsigned_prepare", "signed_release_unprotected_install_archive"),
    ("legacy_prepared", "broker_preparation_drift"),
    ("signature_changed", "signature_invalid"),
    ("wrong_transaction", "install_authorization_invalid"),
    ("backup_capacity", "capacity_insufficient"),
    ("broker_runtime", "broker_predecessor_drift"),
    ("peer_runtime", "peer_runtime_drift:manager:runtime_contract_sha256"),
    ("peer_platform", "broker_predecessor_combination_drift"),
    ("peer_binding_mode", "broker_predecessor_combination_drift"),
    ("a1_authority", "broker_predecessor_combination_drift"),
    ("docker_volumes", "broker_predecessor_volume_drift"),
    ("recovery_dispatch", "broker_recovery_timer_not_armed"),
    ("staged_image", "broker_target_image_missing"),
])
def test_broker_product_prepare_and_install_recheck_signed_material(signer, tmp_path, monkeypatch, fault, reason):
    from n3w_t1_core_updater_broker import BrokerOtaEngine
    from n3w_t1_core_updater_broker_state import B3, B10A
    from n3w_t1_core_updater_v2_common import APPLY_CONFIRMATION_V2
    from test_n3w_t1_core_updater_broker_engine import (
        PRED_IMAGE, TARGET_IMAGE, _dummy_creds, _FakePolicy, _pass_acceptance, _setup_fixture,
    )

    host, store, data_dir, target, baseline, unsigned, run_dir = _setup_fixture(tmp_path)
    host.image_storage_available_bytes = lambda: host.root_free_bytes
    target = replace(target, target_archive_sha256=sha256_bytes(image_archive(TARGET_IMAGE)))
    target, destination, release, _ = write_install_bundle(
        store.root, target, host.inspect_v2(), canonical_sha256(baseline.public()), signer,
    )
    policy = _FakePolicy()
    engine = BrokerOtaEngine(
        host=host, store=store, policy=policy, broker_data_dir=data_dir,
        expected_broker_owner=None, volatile_run_dir=run_dir, acceptance_fn=_pass_acceptance,
        credentials_loader=_dummy_creds, require_root=False,
    )

    def no_network(*args, **kwargs):
        pytest.fail("Broker OTA attempted a network connection in the local simulation")

    monkeypatch.setattr(socket, "create_connection", no_network)
    monkeypatch.setattr(socket.socket, "connect", no_network)
    if fault == "unsigned_prepare":
        rejected = engine.prepare(target, baseline, unsigned)
        assert rejected["status"] == "PREPARE_REJECTED"
        assert rejected["error_code"] == reason
        assert rejected["install_accepted"] is False
        assert rejected["authorization_consumed"] is False
        assert store.read() is None
        assert TARGET_IMAGE not in host.images
        assert host.quiesce_calls == 0
        return

    assert engine.prepare(target, baseline, destination / "archive.tar")["phase"] == B3
    assert host.quiesce_calls == 0
    tx = store.read()
    transaction_id = tx["transaction_id_sha256"] if fault != "wrong_transaction" else "0" * 64
    authorization = "N3W_T1_CORE_UPDATER_BROKER_OFFLINE_TEST"
    write_install_authorization(destination, release, transaction_id, authorization)
    if fault == "legacy_prepared":
        tx.pop("signed_release")
        tx.pop("signed_prepare_sha256")
        store.write(tx)
    elif fault == "signature_changed":
        (destination / "release.json.sig").write_bytes(b"x" * 64)
    elif fault == "backup_capacity":
        host.root_free_bytes = 0

    if fault == "a1_authority":
        monkeypatch.setattr(policy, "hard_authority", lambda _: {"hard": "changed"})
    elif fault == "docker_volumes":
        host.volumes = (*host.volumes, "unexpected")
    elif fault == "recovery_dispatch":
        def timer_unavailable():
            raise UpdaterV2Error("broker_recovery_timer_not_armed")

        monkeypatch.setattr(host, "require_broker_recovery_dispatch", timer_unavailable)
    elif fault == "staged_image":
        host.images[TARGET_IMAGE] = "sha256:" + "a" * 64
    elif fault in {"broker_runtime", "peer_runtime", "peer_platform", "peer_binding_mode"}:
        original_observe = host.observe_v2

        def drifted_snapshot():
            snapshot = original_observe()
            if fault == "broker_runtime":
                snapshot["runtime"]["broker"]["image_id"] = "sha256:" + "0" * 64
            elif fault == "peer_runtime":
                snapshot["runtime"]["manager"]["runtime_contract_sha256"] = "0" * 64
            elif fault == "peer_platform":
                snapshot["runtime"]["manager"]["platform"] = "linux/amd64"
            else:
                snapshot["image_binding_modes"]["homeassistant"] = "legacy_static"
            return snapshot

        monkeypatch.setattr(host, "observe_v2", drifted_snapshot)

    if reason:
        with pytest.raises(UpdaterV2Error, match=reason):
            engine.install(authorization_id=authorization, confirmation=APPLY_CONFIRMATION_V2)
        assert store.read()["phase"] == B3
        assert store.read()["authorization_claimed"] is False
        assert store.read()["authorization_consumed"] is False
        assert host.quiesce_calls == 0
        assert host.binding == PRED_IMAGE
    else:
        result = engine.install(authorization_id=authorization, confirmation=APPLY_CONFIRMATION_V2)
        assert result["phase"] == B10A
        assert host.binding == TARGET_IMAGE
        assert store.read()["authorization_consumed"] is True


@pytest.mark.parametrize("component", ["manager", "broker"])
def test_product_intents_use_signed_offer_and_host_owned_install_grant(
    signer, tmp_path, monkeypatch, capsys, component,
):
    # Exercise the frozen engine behind the first-release write policy.
    monkeypatch.setattr("n3w_t1_core_updater_ha_ipc.require_ha_writes", lambda: None)
    import n3w_t1_core_updater_ha_recovery_startup as startup
    import n3w_t1_core_updater_product_intent as product
    import n3w_t1_core_updater_v2 as core
    from n3w_t1_core_updater_broker import BrokerOtaEngine
    from n3w_t1_core_updater_ha_ipc import HaUsbIpcDispatcher, HaUsbIpcExecutor
    from n3w_t1_core_updater_ha_usb_state import HaUsbStateStore
    from n3w_t1_core_updater_v2_state import V2StateStore
    from test_n3w_t1_core_updater_a2 import FakeHost, FakePolicy, NEW, baseline, target
    from test_n3w_t1_core_updater_broker_engine import (
        TARGET_IMAGE, _dummy_creds, _FakePolicy, _pass_acceptance, _setup_fixture,
    )

    if component == "manager":
        if core.os.geteuid() != 0:
            monkeypatch.setattr(core, "os", type("SimulatedOs", (), {"geteuid": staticmethod(lambda: 0)}))
        host = FakeHost()
        baseline_doc = baseline()
        proposal = target(component, sha256_bytes(image_archive(NEW[component])))
        root = tmp_path / "state"
        monkeypatch.setattr(product, "MultiComponentCoreUpdater",
                            lambda host, store: core.MultiComponentCoreUpdater(host, store, FakePolicy()))
    else:
        host, state, data_dir, proposal, baseline_doc, _archive, run_dir = _setup_fixture(tmp_path)
        host.image_storage_available_bytes = lambda: host.root_free_bytes
        proposal = replace(proposal, target_archive_sha256=sha256_bytes(image_archive(TARGET_IMAGE)))
        root = state.root
        monkeypatch.setattr(product, "BrokerOtaEngine", lambda **kwargs: BrokerOtaEngine(
            **kwargs, policy=_FakePolicy(), broker_data_dir=data_dir, expected_broker_owner=None,
            volatile_run_dir=run_dir, acceptance_fn=_pass_acceptance, credentials_loader=_dummy_creds,
            require_root=False,
        ))

    def write_private(path, document):
        path.write_bytes(canonical(document))
        path.chmod(0o600)

    proposal, private, release, prepared = write_install_bundle(
        root, proposal, host.inspect_v2(), canonical_sha256(baseline_doc.public()), signer,
    )
    offer_id = "7" * 64
    offer = {
        "schema": product.OFFER_SCHEMA, "offer_id": offer_id, "expires_at_unix": EXPIRY,
        "release_id": release.pin.release_id, "target": proposal.public(), "baseline": baseline_doc.public(),
    }
    path = private / "frontend.json"
    write_private(path, offer)
    worker = product.ProductIntents(V2StateStore(root))
    ha = HaUsbIpcExecutor(store=HaUsbStateStore(root), admission_resolver=object())
    server = HaUsbIpcDispatcher(ha, product_handler=product_callbacks.handle_ipc)
    monkeypatch.setattr(startup, "HaUsbStateStore", lambda: ha.store)
    monkeypatch.setattr(startup, "LocalHaPredecessorRuntime", lambda: host)
    monkeypatch.setattr(startup, "LocalHost", lambda **_: host)

    def tick(expected):
        assert startup.main(products=product_callbacks, pending_only=True) == 0
        assert json.loads(capsys.readouterr().out) == {"status": "PRODUCT_INTENT_" + expected}

    def submit(action, **extra):
        return json.loads(server.handle(canonical({
            "schema": product.REQUEST_SCHEMA, "operation": "submit", "component": component,
            "offer_id": offer_id, "action": action, **extra,
        })))

    def panel():
        return json.loads(server.handle(canonical({"schema": product.REQUEST_SCHEMA, "operation": "offers"})))

    signature = private / "release.json.sig"
    original_signature = signature.read_bytes()
    signature.write_bytes(b"!" * 64)
    assert panel()["offers"] == {} and not worker.path.exists()
    signature.write_bytes(original_signature)
    assert panel()["offers"][component]["next_action"] == "CHECK"
    assert submit("INSTALL")["accepted"] is False
    assert submit("CHECK", archive="/path")["accepted"] is False
    assert submit("CHECK", offer_id="3" * 64)["accepted"] is False
    assert not worker.path.exists()

    for action, result in (("CHECK", "CHECKED"), ("PREPARE", "PREPARED")):
        assert panel()["offers"][component]["next_action"] == action
        assert submit(action) == {"schema": product.RESPONSE_SCHEMA, "accepted": True}
        assert panel()["offers"][component]["last_result"] == "QUEUED"
        assert submit(action)["accepted"] is False
        with pytest.raises(UpdaterV2Error, match="product_intent_pending"):
            ha.submit("PREPARE", "synthetic-ha-release")
        tick(result)
        assert panel()["offers"][component]["last_result"] == result
        assert submit(action)["accepted"] is False
    assert panel()["offers"][component]["next_action"] is None
    transaction = prepared if component == "manager" else state.read()["transaction_id_sha256"]
    authorization = "N3W_T1_CORE_UPDATER_FRONTEND_OFFLINE_TEST"
    write_install_authorization(private, release, "0" * 64, authorization)
    write_private(private / "frontend-install.json", {
        "schema": product.GRANT_SCHEMA, "offer_sha256": sha256_bytes(canonical(offer)),
        "authorization_id": authorization, "expires_at_unix": EXPIRY,
    })
    assert panel()["offers"][component]["next_action"] is None
    assert submit("INSTALL")["accepted"] is False
    write_install_authorization(private, release, transaction, authorization)
    assert panel()["offers"][component]["next_action"] == "INSTALL"
    assert authorization not in json.dumps(panel())
    assert submit("INSTALL")["accepted"] is True
    tick("COMMITTED")
    assert panel()["offers"][component]["last_result"] == "COMMITTED"
    assert submit("INSTALL")["accepted"] is False
    assert worker.dispatch(host) == "NO_PENDING_RECOVERY"
    reads = worker.path.read_bytes()
    panel()
    assert worker.path.read_bytes() == reads


@pytest.mark.parametrize("fault", ["interrupted", "replaced"])
def test_product_intent_never_executes_interrupted_or_replaced_offer(signer, tmp_path, monkeypatch, fault):
    import n3w_t1_core_updater_product_intent as product
    from n3w_t1_core_updater_v2_state import V2StateStore
    from test_n3w_t1_core_updater_a2 import FakeHost, NEW, baseline, target

    host = FakeHost()
    baseline_doc = baseline()
    worker = product.ProductIntents(V2StateStore(tmp_path / "state"))
    proposal, private, release, _ = write_install_bundle(
        worker.store.root, target("manager", sha256_bytes(image_archive(NEW["manager"]))),
        host.inspect_v2(), canonical_sha256(baseline_doc.public()), signer,
    )
    raw = {
        "schema": product.OFFER_SCHEMA, "offer_id": "7" * 64, "expires_at_unix": EXPIRY,
        "release_id": release.pin.release_id, "target": proposal.public(), "baseline": baseline_doc.public(),
    }
    path = private / "frontend.json"
    path.write_bytes(canonical(raw))
    path.chmod(0o600)
    worker.handle({
        "schema": product.REQUEST_SCHEMA, "operation": "submit", "component": "manager",
        "offer_id": raw["offer_id"], "action": "CHECK",
    })
    if fault == "interrupted":
        journal = worker._journal()
        journal["offers"][journal["active"]]["state"] = "RUNNING"
        worker._write(journal)
        expected = "OUTCOME_UNKNOWN"
    else:
        path.write_bytes(canonical({**raw, "expires_at_unix": EXPIRY - 1}))
        expected = "REJECTED"
    monkeypatch.setattr(worker, "_execute", lambda *_: pytest.fail("unbound action dispatched"))
    assert worker.dispatch(host) == "PRODUCT_INTENT_" + expected
    path.write_bytes(canonical(raw))
    assert worker.panel()["offers"]["manager"]["last_result"] == expected
    assert worker.panel()["offers"]["manager"]["next_action"] is None


@pytest.mark.parametrize(("component", "scenario"), [
    ("manager", "commit"), ("manager", "rollback"), ("manager", "interrupted_before_install"),
    ("manager", "target_evidence_pending"),
    ("manager", "interrupted_after_install"), ("manager", "interrupted_during_install"),
    ("manager", "bad_signature"), ("manager", "bad_archive"),
    ("manager", "predecessor_drift"), ("manager", "approval_revoked"), ("manager", "active_transaction"),
    ("broker", "commit"), ("broker", "rollback"), ("broker", "interrupted_after_prepare"),
    ("broker", "revoked_after_prepare"),
])
def test_product_one_click_from_signed_distribution(component, scenario, tmp_path, monkeypatch, signer, capsys):
    from contextlib import contextmanager

    import n3w_t1_core_updater_ha_recovery_startup as startup
    import n3w_t1_core_updater_product_intent as product
    import n3w_t1_core_updater_signed_release as distribution
    import n3w_t1_core_updater_v2 as core
    from n3w_t1_core_updater_broker import BrokerOtaEngine
    from n3w_t1_core_updater_ha_ipc import HaUsbIpcDispatcher, HaUsbIpcExecutor
    from n3w_t1_core_updater_ha_usb_state import HaUsbStateStore
    from n3w_t1_core_updater_v2_state import V2StateStore
    from test_n3w_t1_core_updater_a2 import FakeHost, FakePolicy, NEW, baseline, target
    from test_n3w_t1_core_updater_broker_engine import (
        TARGET_IMAGE, _dummy_creds, _fail_acceptance, _FakePolicy, _pass_acceptance, _setup_fixture,
    )

    if component == "manager":
        if core.os.geteuid() != 0:
            monkeypatch.setattr(core, "os", type("SimulatedOs", (), {"geteuid": staticmethod(lambda: 0)}))
        host = FakeHost()
        host.image_storage_available_bytes = lambda: 512 * 1024 * 1024
        baseline_doc = baseline()
        proposal = target(component, sha256_bytes(image_archive(NEW[component])))
        root = tmp_path / "state"
        if scenario == "rollback":
            host.fail_activate_count = 1
        monkeypatch.setattr(core, "LocalA1Policy", FakePolicy)
        monkeypatch.setattr(product, "MultiComponentCoreUpdater",
                            lambda host, store: core.MultiComponentCoreUpdater(host, store, FakePolicy()))
    else:
        host, state, data_dir, proposal, baseline_doc, _archive, run_dir = _setup_fixture(tmp_path)
        host.image_storage_available_bytes = lambda: host.root_free_bytes
        proposal = replace(proposal, target_archive_sha256=sha256_bytes(image_archive(TARGET_IMAGE)))
        root = state.root
        monkeypatch.setattr(product, "BrokerOtaEngine", lambda **kwargs: BrokerOtaEngine(
            **kwargs, policy=_FakePolicy(), broker_data_dir=data_dir, expected_broker_owner=None,
            volatile_run_dir=run_dir, acceptance_fn=_fail_acceptance if scenario == "rollback" else _pass_acceptance,
            credentials_loader=_dummy_creds, require_root=False,
        ))

    proposal, published, release, _ = write_install_bundle(
        tmp_path / "publisher", proposal, host.inspect_v2(), canonical_sha256(baseline_doc.public()), signer,
    )
    wire = {
        "/ota/index.json": (published / "index.json").read_bytes(),
        "/ota/index.json.sig": (published / "index.json.sig").read_bytes(),
        "/ota/fixture/release.json": (published / "release.json").read_bytes(),
        "/ota/fixture/release.json.sig": (published / "release.json.sig").read_bytes(),
        "/ota/fixture/release.json.compatibility.json": (published / "compatibility.json").read_bytes(),
        "/ota/fixture/image.tar": (published / "archive.tar").read_bytes(),
    }

    root.mkdir(mode=0o700, exist_ok=True)
    signed = root / "signed-releases"
    signed.mkdir(mode=0o700)

    def write_private(path, raw):
        path.write_bytes(raw)
        path.chmod(0o600)

    for name in ("trust.json", "accepted-release.json"):
        write_private(signed / name, (published.parent / name).read_bytes())
    approval_path = signed / f"{component}-product-approval.json"
    approval = canonical({
        "schema": product.APPROVAL_SCHEMA, "manifest_sha256": release.pin.manifest_sha256,
        "expires_at_unix": EXPIRY, "target": proposal.public(), "baseline": baseline_doc.public(),
    })
    write_private(approval_path, approval)
    requests = []

    class Response(io.BytesIO):
        def getheader(self, _name):
            return None

    @contextmanager
    def transport(origin, path):
        assert origin == "releases.example.test"
        requests.append(path)
        with Response(wire[path]) as response:
            yield response

    monkeypatch.setattr(distribution, "_https_response", transport)
    if scenario == "bad_signature":
        wire["/ota/fixture/release.json.sig"] = b"!" * 64
    elif scenario == "bad_archive":
        wire["/ota/fixture/image.tar"] = b"!" + wire["/ota/fixture/image.tar"][1:]
    elif scenario == "predecessor_drift":
        host.image_ids[host.bindings["broker"]] = "sha256:" + "f" * 64

    worker = product.ProductIntents(V2StateStore(root))
    ha = HaUsbIpcExecutor(store=HaUsbStateStore(root), admission_resolver=object())
    server = HaUsbIpcDispatcher(ha, product_handler=product_callbacks.handle_ipc)
    monkeypatch.setattr(startup, "HaUsbStateStore", lambda: ha.store)
    monkeypatch.setattr(startup, "LocalHaPredecessorRuntime", lambda: host)
    monkeypatch.setattr(startup, "LocalHost", lambda **_: host)

    def tick(expected):
        assert startup.main(products=product_callbacks, pending_only=True) == 0
        assert json.loads(capsys.readouterr().out) == {"status": "PRODUCT_INTENT_" + expected}

    def panel():
        return json.loads(server.handle(canonical({"schema": product.REQUEST_SCHEMA, "operation": "offers"})))

    def quiesce_count():
        return host.events.count("quiesce:manager") if component == "manager" else host.quiesce_calls

    original = host.inspect_v2()
    accepted_path = signed / "accepted-release.json"
    accepted_before = accepted_path.read_bytes()
    assert panel()["offers"] == {} and requests == []
    assert not (signed / component).exists()
    if scenario in {"bad_signature", "bad_archive", "predecessor_drift"}:
        assert worker.dispatch(host) == "NO_PENDING_RECOVERY"
        assert requests and not (signed / component).exists()
        assert not worker.path.exists() and quiesce_count() == 0
        return

    tick("CANDIDATE_READY")
    assert requests[-1] == "/ota/fixture/image.tar"
    assert not (signed / component / "install-authorization.json").exists()
    available = panel()["offers"][component]
    assert available["next_action"] == "UPGRADE"
    assert not worker.path.exists() and quiesce_count() == 0
    assert available["offer_id"] == sha256_bytes(approval)
    payload = canonical({
        "schema": product.REQUEST_SCHEMA, "operation": "submit", "component": component,
        "offer_id": available["offer_id"], "action": "UPGRADE",
    })

    # Once cached, neither host execution nor read-only status uses the network.
    monkeypatch.setattr(distribution, "_https_response", lambda *_: pytest.fail("unexpected network access"))
    if scenario == "active_transaction":
        monkeypatch.setattr(V2StateStore, "read_transaction_snapshot", lambda _: ({}, "ha"))
        assert json.loads(server.handle(payload))["accepted"] is False
        assert not worker.path.exists() and quiesce_count() == 0
        return

    assert json.loads(server.handle(payload))["accepted"] is True
    assert json.loads(server.handle(payload))["accepted"] is True
    assert panel()["offers"][component]["next_action"] is None
    if scenario == "approval_revoked":
        approval_path.unlink()

    def interrupt(*_args, **_kwargs):
        raise KeyboardInterrupt

    if scenario == "interrupted_before_install":
        with monkeypatch.context() as patch:
            patch.setattr(product.ProductIntents, "_product_authorization", interrupt)
            with pytest.raises(KeyboardInterrupt):
                startup.main(products=product_callbacks, pending_only=True)
        assert quiesce_count() == 0
    if scenario == "interrupted_during_install":
        with monkeypatch.context() as patch:
            patch.setattr(host, "quiesce_component", interrupt)
            with pytest.raises(KeyboardInterrupt):
                startup.main(products=product_callbacks, pending_only=True)
        assert worker.store.read()["authorization_consumed"]
        assert startup.main(products=product_callbacks, pending_only=True) == 0
        assert json.loads(capsys.readouterr().out)["status"] == "MANAGER_ROLLED_BACK"
    if scenario == "interrupted_after_install":
        with monkeypatch.context() as patch:
            patch.setattr(product.ProductIntents, "_project_commit", interrupt)
            with pytest.raises(KeyboardInterrupt):
                startup.main(products=product_callbacks, pending_only=True)
        assert worker.store.read()["status"] == "COMMITTED"
        assert accepted_path.read_bytes() == accepted_before
    if scenario in {"interrupted_after_prepare", "revoked_after_prepare"}:
        with monkeypatch.context() as patch:
            patch.setattr(product.ProductIntents, "_product_authorization", interrupt)
            with pytest.raises(KeyboardInterrupt):
                startup.main(products=product_callbacks, pending_only=True)
        prepared = worker.store.read_broker_guard()
        assert prepared["phase"] == product.B3 and not prepared["authorization_consumed"]
        if scenario == "revoked_after_prepare":
            approval_path.unlink()

    if scenario == "target_evidence_pending":
        from types import SimpleNamespace

        now = [1000]
        capture = FakePolicy.capture
        missing = []

        def capture_with_one_missing_sample(policy):
            if host.bindings["manager"] == NEW["manager"] and not missing:
                missing.append(True)
                raise OSError("temporary target evidence read error")
            return capture(policy)

        monkeypatch.setattr(core, "time", SimpleNamespace(time=lambda: now[0]))
        monkeypatch.setattr(FakePolicy, "capture", capture_with_one_missing_sample)
        tick("RUNNING")
        record = worker.store.read()
        bound_authorization = record["authorization_id_sha256"]
        assert record["authorization_consumed"] and quiesce_count() == 1
        assert accepted_path.read_bytes() == accepted_before
        assert panel()["offers"][component]["next_action"] is None

        now[0] = record["manager_data"]["target_acceptance"]["next_attempt_at_unix"]
        assert startup.main(products=product_callbacks, pending_only=True) == 0
        assert json.loads(capsys.readouterr().out)["status"] == "MANAGER_COMMITTED"
        assert worker.store.read()["authorization_id_sha256"] == bound_authorization
        assert quiesce_count() == 1 and missing == [True]
        assert accepted_path.read_bytes() == accepted_before

    expected = (
        "REJECTED" if scenario in {"approval_revoked", "revoked_after_prepare"}
        else "ROLLED_BACK" if scenario in {"rollback", "interrupted_during_install"} else "COMMITTED"
    )
    tick(expected)
    before_status = worker.path.read_bytes()
    final = panel()["offers"][component]
    assert final["next_action"] is None and final["last_result"] == expected
    assert worker.path.read_bytes() == before_status
    journal = worker._journal()
    assert journal["active"] is None and len(journal["offers"]) == 1

    observed = host.inspect_v2()
    peers = set(original["runtime"]) - {component}
    for peer in peers:
        assert observed["runtime"][peer]["image_id"] == original["runtime"][peer]["image_id"]
    if expected == "COMMITTED":
        assert observed["image_bindings"][component] == proposal.target_image_ref
        assert json.loads(accepted_path.read_bytes())["release_id"] == release.pin.release_id
    else:
        assert observed["image_bindings"][component] == original["image_bindings"][component]
        assert accepted_path.read_bytes() == accepted_before
    record = worker.store.read() if component == "manager" else worker.store.read_broker_guard()
    if expected == "REJECTED":
        assert record is None or not record["authorization_consumed"]
        assert quiesce_count() == 0
    else:
        assert record["authorization_consumed"]
        assert record["transaction_id_sha256"] == next(iter(journal["offers"].values()))["transaction"]
    assert json.loads(server.handle(payload))["accepted"] is True
    assert worker.dispatch(host) == "NO_PENDING_RECOVERY"


@pytest.mark.parametrize("scenario", ["timer_retry", "prepare_pending", "peer_drift", "superseded", "legacy"])
def test_signed_ha_commit_reconciles_the_next_install_baseline(tmp_path, signer, monkeypatch, capsys, scenario):
    # Exercise the frozen engine behind the first-release write policy.
    monkeypatch.setattr("n3w_t1_core_updater_ha_ipc.require_ha_writes", lambda: None)
    from dataclasses import asdict
    from types import SimpleNamespace

    import n3w_t1_core_updater_ha_recovery_startup as startup
    from n3w_t1_core_updater_common import COMPOSE
    from n3w_t1_core_updater_ha_usb_state import HaUsbStateStore
    from n3w_t1_core_updater_release_contract import installed_runtime_sha256
    from n3w_t1_core_updater_v2_state import V2StateStore

    manifest, _ = make_manifest("homeassistant")
    for key in ("predecessor", "target"):
        material = release_material(manifest[key])
        material["runtime_contract"]["live_compose_path"] = str(COMPOSE)
        manifest[key] = make_release(material)
    metadata, policy = signed_metadata(manifest, signer)
    pin = verify_component_release(metadata, **policy).pin
    running = dict(manifest["predecessor_runtime_image_ids"], homeassistant="sha256:" + "b" * 64)
    terminal = {
        "status": "COMMITTED", "phase": "U13A_COMMITTED", "component": "homeassistant",
        "current_image_ref": manifest["predecessor"]["components"]["homeassistant"]["image"],
        "target_image_ref": manifest["target"]["components"]["homeassistant"]["image"],
        "target_loaded_image_id": running["homeassistant"], "authorization_consumed": True,
        "target_manifest_identity": {"release_identity": pin.release_id},
    }
    if scenario != "legacy":
        terminal["signed_release"] = asdict(pin)
    intact = copy.deepcopy(terminal)
    store = HaUsbStateStore(tmp_path / "state")
    store.root.mkdir(mode=0o700)
    monkeypatch.setattr(HaUsbStateStore, "read", lambda _: terminal)
    monkeypatch.setattr(V2StateStore, "read_ha_usb_guard", lambda _: terminal)
    root = store.root / "signed-releases"
    archive = root / "homeassistant"
    root.mkdir(mode=0o700)
    accepted = root / "accepted-release.json"
    after = manifest["target"]
    if scenario == "superseded":
        newer = release_material(after)
        newer["stack_version"] = "1.0.2"
        newer["components"]["broker"]["image"] += "-successor"
        after = make_release(newer)
    else:
        archive.mkdir(mode=0o700)
        (archive / "release.json").write_bytes(metadata.manifest)
        (archive / "release.json").chmod(0o600)
    accepted.write_bytes(canonical(after if scenario == "superseded" else manifest["predecessor"]))
    accepted.chmod(0o600)
    before = accepted.read_bytes()
    snapshot = {
        "image_binding_modes": after["runtime_contract"]["image_binding_modes"],
        "image_bindings": {name: image["image"] for name, image in after["components"].items()},
        "runtime": {name: {"image_ref": image["image"], "image_id": running[name], "platform": image["platform"]}
                    for name, image in after["components"].items()},
    }
    if scenario == "peer_drift":
        snapshot["runtime"]["broker"]["image_id"] = "sha256:" + "f" * 64
    runtime = SimpleNamespace(inspect_v2=lambda: snapshot)
    monkeypatch.setattr(startup, "HaUsbStateStore", lambda: store)
    monkeypatch.setattr(startup, "LocalHaPredecessorRuntime", lambda: runtime)
    recovery_status = "NO_PENDING_RECOVERY" if scenario == "timer_retry" else "COMMITTED"
    monkeypatch.setattr(startup, "resume_host_recovery", lambda *_args, **_kwargs: recovery_status)

    if scenario == "prepare_pending":
        from n3w_t1_core_updater_ha_ipc import HaUsbIpcExecutor

        executor = HaUsbIpcExecutor(store=store, admission_resolver=None)
        monkeypatch.setattr(executor, "check_release", lambda _: None)
        with pytest.raises(UpdaterV2Error, match="ha_ota_committed_release_projection_pending"):
            executor.submit("PREPARE", "another-release")
        assert accepted.read_bytes() == before
    elif scenario == "timer_retry":
        with pytest.raises(UpdaterV2Error, match="signed_release_accepted_predecessor_drift"):
            installed_runtime_sha256(root, snapshot)
        assert startup.main(products=product_callbacks, pending_only=True) == 0
        assert capsys.readouterr().out == ""
        assert accepted.read_bytes() == canonical(after)
        assert installed_runtime_sha256(root, snapshot)
        assert startup.main(products=product_callbacks, pending_only=True) == 0
        assert accepted.read_bytes() == canonical(after)
    else:
        assert startup.main(products=product_callbacks, pending_only=True) == (1 if scenario == "peer_drift" else 0)
        assert accepted.read_bytes() == before
    assert terminal == intact
