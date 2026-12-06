"""Build one offline Manager release from the verified R9-03 spare T1 snapshot."""

from __future__ import annotations

import argparse
import base64
import getpass
import hashlib
import json
import shutil
import subprocess
import tempfile
import time
import warnings
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile

from n3w_t1_core_stack_release import (
    canonical,
    canonical_sha256,
    make_release,
    release_material,
)
from n3w_t1_core_updater_release_contract import (
    CHECKER_CAPABILITIES,
    INDEX_LIMIT,
    INDEX_SCHEMA,
    RELEASE_SCHEMA,
    SignedMetadata,
    component_index_entries,
    local_compatibility_sha256,
    release_runtime_sha256,
    signed_object,
    single_component_plan,
    trust_key,
    verify_component_release,
)
from n3w_t1_core_updater_v2_common import A1_CLASSIFICATION_SHA256, ComponentTarget
from n3w_t1_portable_image_identity import parse_verified_load_archive

ROOT = Path(__file__).resolve().parents[2]
EVIDENCE = ROOT / "docs/test-evidence/t1-ota-v1.4-s3/artifacts"
READBACK = EVIDENCE / "r9-03-signing/spare-readback.json"
BINDING = EVIDENCE / "r9-03-maintenance/manager-arm64-binding.json"
CHANNEL_ROOT = "https://ota.hahub.top/host/s1-06-test/"
NEXT_SEQUENCE = 6
NEXT_STACK = "0.0.7"
LIFETIME_SECONDS = 24 * 60 * 60


def require(condition, message):
    if not condition:
        raise ValueError(message)


def digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def material(receipt, binding):
    before = receipt["accepted_release"]
    channel = receipt["channel"]
    observed = channel["published_index"]
    require(receipt["status"] == "BASELINE_OBSERVED" and receipt["spare_identity"] == "MATCH"
            and receipt["installed_version"] == receipt["highest_accepted_version"] == "0.2.0"
            and receipt["activation_phase"] == "COMMITTED", "spare_receipt_invalid")
    require(channel["origin"] == CHANNEL_ROOT and observed["signature"] == "VERIFIED"
            and max(observed["sequence"], channel["local_maximum_observed_sequence"],
                    channel["policy_minimum_sequence"]) + 1 == NEXT_SEQUENCE, "spare_channel_changed")
    snapshot = {"runtime": receipt["running"], "image_binding_modes": receipt["image_binding_modes"],
                "image_bindings": {name: item["image_ref"] for name, item in receipt["running"].items()}}
    runtime_hash = release_runtime_sha256(before, snapshot)
    require(runtime_hash == receipt["runtime_binding_sha256"]
            and snapshot["image_binding_modes"]["manager"] == "dynamic", "spare_runtime_binding_drift")
    require(binding["round_trip"] == "PASS", "candidate_roundtrip_unverified")
    manager = binding["manager"]
    next_stack = release_material(before)
    next_stack.update(stack_version=NEXT_STACK, product_source_head=manager["source_head"])
    next_stack["components"]["manager"] = {
        "image": manager["manager_image"], "platform": manager["platform"],
        "identity": {"kind": "tar_sha256", "sha256": manager["archive_sha256"]},
    }
    after = make_release(next_stack)
    plan = single_component_plan(before, after, "manager", after["release_id"])
    schema = "gh.n3w-t1-core-updater-compatibility/1"
    compatibility = {
        "schema": schema, "component": "manager", "mutation_profile": "IMAGE_ONLY_V1",
        "peer_contracts_compatible": True, "persistent_schema_compatible": True, "rollback_compatible": True,
        "database_migration_required": False, "config_migration_required": False,
        "runtime_template_change_required": False,
        "predecessor_release_id": before["release_id"], "target_release_id": after["release_id"],
        "predecessor_runtime_sha256": runtime_hash,
        "predecessor_source_head": before["product_source_head"], "target_source_head": manager["source_head"],
        "validated_evidence": ["EV-20261206-005", "EV-20261206-006", "EV-20261206-007", "EV-20261206-008"],
    }
    review_digest = canonical_sha256(compatibility)
    review = {"canonical_payload_sha256": review_digest, "canonicalization": "sorted compact UTF-8 JSON",
              "payload": compatibility}
    target = ComponentTarget.from_document({
        "schema": "gh.n3w-t1-core-updater-target/2", "component": "manager", "mutation_profile": "IMAGE_ONLY_V1",
        "target_image_ref": manager["manager_image"], "target_platform": manager["platform"],
        "target_archive_sha256": manager["archive_sha256"],
        "artifact_identity": {"artifact_id": binding["artifact_id"], "artifact_digest_sha256": binding["zip_sha256"],
                              "artifact_name": "n3w-r9-03-manager-maintenance-arm64"},
        "expected_predecessor_image_ref": before["components"]["manager"]["image"], "rollback_compatible": True,
        "compatibility_evidence": {name: compatibility[name] for name in (
            "schema", "mutation_profile", "peer_contracts_compatible", "persistent_schema_compatible",
            "predecessor_source_head", "target_source_head",
        )} | {"review_evidence_sha256": review_digest},
        "a1_classification_sha256": A1_CLASSIFICATION_SHA256,
    })
    return before, after, plan, target, review


def rotation_approval(receipt, binding, target_release_id, replacement_sha256):
    channel = receipt["channel"]
    return {
        "schema": "gh.n3w-t1-r9-03-spare-business-key-replacement/1",
        "scope": "SPARE_T1_MANAGER_S1_CHANNEL_ONLY",
        "origin": channel["origin"],
        "previous_business_key_sha256": channel["business_key_sha256"],
        "replacement_business_key_sha256": replacement_sha256,
        "updater_key_sha256": channel["updater_key_sha256"],
        "previous_index_sequence": channel["published_index"]["sequence"],
        "previous_index_sha256": channel["published_index"]["sha256"],
        "next_sequence": NEXT_SEQUENCE,
        "predecessor_runtime_sha256": receipt["runtime_binding_sha256"],
        "target_release_id": target_release_id,
        "artifact_zip_sha256": binding["zip_sha256"],
    }


def build(receipt, binding, archive_zip, public, current, sign, verify, output,
          *, previous_public=None, approved_replacement=None):
    before, after, plan, target, review = material(receipt, binding)
    channel = receipt["channel"]
    key = trust_key(base64.b64encode(public).decode("ascii"))
    key_sha = hashlib.sha256(key).hexdigest()
    previous_key = key
    require((previous_public is None) == (approved_replacement is None), "incomplete_key_replacement_inputs")
    if approved_replacement is None:
        require(key_sha == channel["business_key_sha256"], "unexpected_business_signer")
    else:
        previous_key = trust_key(base64.b64encode(previous_public).decode("ascii"))
        require(hashlib.sha256(previous_key).hexdigest() == channel["business_key_sha256"],
                "unexpected_previous_business_key")
        require(key_sha != channel["business_key_sha256"], "replacement_key_unchanged")
        require(approved_replacement == rotation_approval(receipt, binding, after["release_id"], key_sha),
                "key_replacement_approval_mismatch")
    require(key_sha != channel["updater_key_sha256"], "unexpected_business_signer")
    old_index, old_sig = current
    require(len(old_index) <= INDEX_LIMIT and hashlib.sha256(old_index).hexdigest() == channel["published_index"]["sha256"],
            "published_index_changed_refresh_spare_readback")
    verify(previous_key, old_index, old_sig)
    previous = signed_object(old_index, INDEX_SCHEMA, {"sequence", "expires_at_unix", "entries"})
    component_index_entries(previous)
    require(previous["sequence"] == NEXT_SEQUENCE - 1, "published_index_sequence_changed")
    require(not output.exists() and not output.is_symlink(), "output_already_exists")
    manager = binding["manager"]
    require(digest(archive_zip) == binding["zip_sha256"], "candidate_zip_digest_mismatch")

    with tempfile.TemporaryDirectory(prefix=".r903-sign-", dir=output.parent) as scratch:
        root = Path(scratch).resolve() / "output"
        root.mkdir(mode=0o700)
        site = root / "site"
        bundle = site / f"manager-{manager['source_head'][:12]}"
        bundle.mkdir(parents=True)
        archive = bundle / "image.tar"
        with ZipFile(archive_zip) as original:
            embedded = json.loads(original.read("binding.json"))
            require(embedded == manager and original.testzip() is None, "candidate_zip_binding_invalid")
            with original.open("manager-arm64.tar") as stream, archive.open("xb") as file:
                shutil.copyfileobj(stream, file)
        require(archive.stat().st_size == manager["archive_bytes"] and digest(archive) == manager["archive_sha256"],
                "candidate_tar_digest_mismatch")
        with archive.open("rb") as file:
            identity = parse_verified_load_archive(file, archive_sha256=manager["archive_sha256"],
                                                  archive_size_bytes=manager["archive_bytes"],
                                                  expected_tag=manager["manager_image"])
        require(identity.config_digest == manager["config_id"], "candidate_image_config_mismatch")

        (bundle / "release.json.compatibility.json").write_bytes(canonical(review))
        local_review = root / "compatibility.json"
        local_review.write_bytes(canonical(review))
        local_review.chmod(0o600)
        compatibility_sha = local_compatibility_sha256(root, target)
        (root / "target.json").write_bytes(canonical(target.public()))
        (root / "upgrade-plan.json").write_bytes(canonical(plan))
        expiry = int(time.time()) + LIFETIME_SECONDS
        manifest = canonical({
            "schema": RELEASE_SCHEMA, "component": "manager", "expires_at_unix": expiry,
            "predecessor": before, "target": after,
            "predecessor_runtime_image_ids": {name: runtime["image_id"] for name, runtime in receipt["running"].items()},
            "archive": {"path": archive.relative_to(site).as_posix(), "size_bytes": manager["archive_bytes"],
                        "sha256": manager["archive_sha256"], "platform": manager["platform"]},
            "compatibility_sha256": compatibility_sha, "minimum_updater_version": "0.1.0",
            "required_updater_capabilities": sorted(CHECKER_CAPABILITIES),
        })
        manifest_sha = hashlib.sha256(manifest).hexdigest()
        index = canonical({
            "schema": INDEX_SCHEMA, "sequence": NEXT_SEQUENCE, "expires_at_unix": expiry,
            "entries": [{"component": "manager", "release_id": after["release_id"],
                         "release_path": (bundle / "release.json").relative_to(site).as_posix(),
                         "release_sha256": manifest_sha}],
        })
        index_sig, manifest_sig = sign(index), sign(manifest)
        from unittest.mock import patch

        with patch("n3w_t1_core_updater_release_contract.verify_signature", verify):
            release = verify_component_release(
                SignedMetadata(index, index_sig, manifest, manifest_sig), key=key, minimum_sequence=NEXT_SEQUENCE,
                updater_version=receipt["installed_version"], updater_capabilities=CHECKER_CAPABILITIES,
            )
        require(release.predecessor_runtime_sha256 == receipt["runtime_binding_sha256"], "signed_predecessor_drift")
        files = {"index.json": index, "index.json.sig": index_sig, "release.json": manifest,
                 "release.json.sig": manifest_sig, "compatibility.json": canonical(review), "business-public.der": key}
        for directory, names in ((site, ("index.json", "index.json.sig")), (bundle, ("release.json", "release.json.sig"))):
            for name in names:
                (directory / name).write_bytes(files[name])
        with ZipFile(root / "return-for-verification.zip", "x", compression=ZIP_DEFLATED) as returned:
            for name, raw in files.items():
                returned.writestr(name, raw)
        result = {"status": "MANAGER_CHANNEL_SIGNED_AND_VERIFIED", "sequence": release.pin.index_sequence,
                  "expires_at_unix": release.expires_at_unix, "predecessor_release_id": release.predecessor_id,
                  "release_id": release.pin.release_id, "index_sha256": release.pin.index_sha256,
                  "manifest_sha256": manifest_sha, "archive_sha256": release.archive_sha256,
                  "business_key_sha256": key_sha, "compatibility_sha256": compatibility_sha}
        if approved_replacement is not None:
            result["previous_business_key_sha256"] = channel["business_key_sha256"]
        (root / "signing-receipt.json").write_bytes(canonical(result) + b"\n")
        require(not output.exists() and not output.is_symlink(), "output_already_exists")
        root.rename(output)
    return result


def openssl_callbacks(openssl, private, scratch, *, expected_public=None):
    version = subprocess.check_output((openssl, "version"), text=True)
    require(version.startswith("OpenSSL 3."), "openssl_3_required")
    payload, signature, public = (scratch / name for name in ("payload", "signature", "public.der"))
    passphrase = None

    def sign(raw):
        nonlocal passphrase
        password_option = ()
        if expected_public is not None:
            password_option = ("-passin", "stdin")
            if passphrase is None:
                with warnings.catch_warnings():
                    warnings.simplefilter("error", getpass.GetPassWarning)
                    try:
                        phrase = getpass.getpass("Enter pass phrase for the S1 business private key: ")
                    except (getpass.GetPassWarning, EOFError) as error:
                        raise ValueError("interactive_terminal_required_for_signing") from error
                entered = phrase.encode("utf-8") + b"\n"
                result = subprocess.run(
                    (openssl, "pkey", "-in", str(private), *password_option, "-pubout", "-outform", "DER"),
                    input=entered, capture_output=True, check=False,
                )
                require(result.returncode == 0, "signing_private_key_unlock_failed")
                require(result.stdout == expected_public, "signing_private_key_public_mismatch")
                passphrase = entered
        payload.write_bytes(raw)
        result = subprocess.run(
            (openssl, "pkeyutl", "-sign", "-rawin", "-inkey", str(private), *password_option, "-in", str(payload)),
            input=passphrase, capture_output=True, check=False,
        )
        require(result.returncode == 0, "signing_private_key_operation_failed")
        return result.stdout

    def verify(key, raw, signed):
        require(len(signed) == 64, "ed25519_signature_length_invalid")
        public.write_bytes(key)
        payload.write_bytes(raw)
        signature.write_bytes(signed)
        subprocess.run((openssl, "pkeyutl", "-verify", "-rawin", "-pubin", "-keyform", "DER",
                        "-inkey", str(public), "-in", str(payload), "-sigfile", str(signature)),
                       check=True, capture_output=True)

    return sign, verify


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("artifact", "private-key", "public-key", "current-index-dir", "output"):
        parser.add_argument(f"--{name}", required=True, type=Path)
    parser.add_argument("--openssl", required=True)
    parser.add_argument("--previous-public-key", type=Path)
    parser.add_argument("--rotation-approval", type=Path)
    args = parser.parse_args()
    receipt, binding = (json.loads(path.read_bytes()) for path in (READBACK, BINDING))
    current = tuple((args.current_index_dir / name).read_bytes() for name in ("index.json", "index.json.sig"))
    previous_public = args.previous_public_key.read_bytes() if args.previous_public_key else None
    approved_replacement = json.loads(args.rotation_approval.read_bytes()) if args.rotation_approval else None
    public_key = args.public_key.read_bytes()
    with tempfile.TemporaryDirectory(prefix="r903-ed25519-") as folder:
        try:
            sign, verify = openssl_callbacks(args.openssl, args.private_key.resolve(strict=True), Path(folder),
                                              expected_public=public_key)
            result = build(receipt, binding, args.artifact, public_key, current, sign, verify,
                           args.output.absolute(), previous_public=previous_public,
                           approved_replacement=approved_replacement)
        except ValueError as error:
            raise SystemExit(f"STOP: {error}") from None
    print(json.dumps(result, sort_keys=True))


if __name__ == "__main__":
    main()
