"""Build one offline sequence-7 Manager release from canonical main artifact 16026690159."""

from __future__ import annotations

import argparse
import base64
import hashlib
import json
import shutil
import tempfile
import time
from pathlib import Path
from unittest.mock import patch
from zipfile import ZIP_DEFLATED, ZipFile

import build_r9_03_manager_channel as r903_builder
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

CHANNEL_ROOT = "https://ota.hahub.top/host/s1-06-test/"
EXPECTED_BUSINESS_KEY_SHA256 = "4cfe5eebd13a8c16e51d5bba8611e1b794ecbd8383408cd047631b444b9d417d"
EXPECTED_UPDATER_KEY_SHA256 = "90e381d5c5478adb02c18844576be430ddc143000cc1f8af7a72a156c3a72d24"
EXPECTED_UPDATER_SLOT_SHA256 = "3f3d275d7e2839fe29d06ce4b69603d2a60339ad0768fce4357cb32d3db8fa05"
EXPECTED_FIXED_ENTRY_SHA256 = "5d021fdcde835d8e24cff667c3cf9a25245f81c3c60d62f4f87c36430f4fdf47"
EXPECTED_PREDECESSOR_RELEASE_ID = "14e9aef6b781c7545bafec9b4e5db720da2d0c34fb834a9e7fdab05b48baae72"
EXPECTED_PREDECESSOR_STACK = "0.0.7"
EXPECTED_PREDECESSOR_MANAGER = "local/greenhouse-manager:fresh-dc1b3bde17ff"
EXPECTED_PREDECESSOR_RUNTIME_SHA256 = "a950a5f58841251eef8fe4773722308872d77f447a07413d85dd6d822a6b3f7e"

ARTIFACT_ID = 16026690159
ARTIFACT_NAME = "n3w-t1-manager-ota-candidate-2574a367174126c79046ae30d078fdb2a92c6fea"
EXPECTED_ARTIFACT_ZIP_SHA256 = "7aefb0752c725ff94e2be5f61ae2875167375d78680891249fd623bcaefec9fe"
EXPECTED_SOURCE_HEAD = "2574a367174126c79046ae30d078fdb2a92c6fea"
EXPECTED_TARGET_MANAGER = "local/greenhouse-manager:fresh-2574a3671741"

NEXT_SEQUENCE = 7
NEXT_STACK = "0.0.8"
LIFETIME_SECONDS = 24 * 60 * 60
SCOPE = "SPARE_T1_R10_03_KF175_MANAGER_S1_CHANNEL_ONLY"


def require(condition: bool, message: str) -> None:
    if not condition:
        raise ValueError(message)


def file_sha256(path: Path) -> str:
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def verify_and_extract_candidate(archive_zip: Path, destination_tar: Path) -> dict:
    require(file_sha256(archive_zip) == EXPECTED_ARTIFACT_ZIP_SHA256, "candidate_zip_digest_mismatch")
    with ZipFile(archive_zip) as original:
        require(original.testzip() is None, "candidate_zip_corrupted")
        names = set(original.namelist())
        require({"binding.json", "manager-arm64.tar", "SHA256SUMS"}.issubset(names), "candidate_zip_members_missing")
        binding = json.loads(original.read("binding.json"))
        require(
            isinstance(binding, dict)
            and binding.get("schema") == "gh.n3w-t1-manager-ota-verification/1"
            and binding.get("source_head") == EXPECTED_SOURCE_HEAD,
            "candidate_binding_schema_or_head_mismatch",
        )
        manager = binding.get("manager")
        require(
            isinstance(manager, dict)
            and manager.get("image") == EXPECTED_TARGET_MANAGER
            and manager.get("platform") == "linux/arm64"
            and isinstance(manager.get("tar_sha256"), str)
            and isinstance(manager.get("tar_size_bytes"), int)
            and isinstance(manager.get("image_id"), str),
            "candidate_manager_binding_invalid",
        )
        sums: dict[str, str] = {}
        for line in original.read("SHA256SUMS").decode("utf-8").splitlines():
            if not line.strip():
                continue
            digest_hex, rel = line.split("  ", 1)
            sums[rel] = digest_hex
        require(
            sums.get("manager-arm64.tar") == manager["tar_sha256"]
            and sums.get("binding.json") == hashlib.sha256(original.read("binding.json")).hexdigest(),
            "candidate_sha256sums_mismatch",
        )
        with original.open("manager-arm64.tar") as stream, destination_tar.open("xb") as out:
            shutil.copyfileobj(stream, out)
    require(
        destination_tar.stat().st_size == manager["tar_size_bytes"]
        and file_sha256(destination_tar) == manager["tar_sha256"],
        "candidate_tar_digest_mismatch",
    )
    with destination_tar.open("rb") as file:
        identity = parse_verified_load_archive(
            file,
            archive_sha256=manager["tar_sha256"],
            archive_size_bytes=manager["tar_size_bytes"],
            expected_tag=EXPECTED_TARGET_MANAGER,
        )
    require(identity.os == "linux" and identity.architecture == "arm64", "candidate_platform_mismatch")
    require(
        manager["image_id"] in {identity.config_digest, identity.manifest_digest},
        "candidate_image_id_mismatch",
    )
    return {
        "source_head": EXPECTED_SOURCE_HEAD,
        "manager_image": EXPECTED_TARGET_MANAGER,
        "platform": "linux/arm64",
        "archive_sha256": manager["tar_sha256"],
        "archive_bytes": manager["tar_size_bytes"],
        "image_id": manager["image_id"],
        "config_digest": identity.config_digest,
    }


def build(
    receipt: dict,
    archive_zip: Path,
    public: bytes,
    current: tuple[bytes, bytes],
    sign,
    verify,
    output: Path,
) -> dict:
    before = receipt["accepted_release"]
    channel = receipt["channel"]
    require(
        receipt.get("status") == "BASELINE_OBSERVED"
        and receipt.get("spare_identity") == "MATCH"
        and receipt.get("installed_version") == receipt.get("highest_accepted_version") == "0.2.0"
        and receipt.get("activation_phase") == "COMMITTED"
        and receipt.get("fixed_entry_sha256") == EXPECTED_FIXED_ENTRY_SHA256
        and receipt.get("slot_sha256") == EXPECTED_UPDATER_SLOT_SHA256
        and before.get("release_id") == EXPECTED_PREDECESSOR_RELEASE_ID
        and before.get("stack_version") == EXPECTED_PREDECESSOR_STACK
        and before["components"]["manager"]["image"] == EXPECTED_PREDECESSOR_MANAGER,
        "spare_receipt_invalid",
    )
    require(
        channel.get("origin") == CHANNEL_ROOT
        and channel.get("business_key_sha256") == EXPECTED_BUSINESS_KEY_SHA256
        and channel.get("updater_key_sha256") == EXPECTED_UPDATER_KEY_SHA256
        and channel.get("local_maximum_observed_sequence") == NEXT_SEQUENCE - 1
        and channel.get("policy_minimum_sequence") == NEXT_SEQUENCE - 1,
        "spare_channel_policy_mismatch",
    )
    snapshot = {
        "runtime": receipt["running"],
        "image_binding_modes": receipt["image_binding_modes"],
        "image_bindings": {name: item["image_ref"] for name, item in receipt["running"].items()},
    }
    runtime_hash = release_runtime_sha256(before, snapshot)
    require(
        runtime_hash == receipt.get("runtime_binding_sha256") == EXPECTED_PREDECESSOR_RUNTIME_SHA256
        and snapshot["image_binding_modes"]["manager"] == "dynamic",
        "spare_runtime_binding_drift",
    )

    key = trust_key(base64.b64encode(public).decode("ascii"))
    key_sha = hashlib.sha256(key).hexdigest()
    require(key_sha == EXPECTED_BUSINESS_KEY_SHA256 and key_sha != EXPECTED_UPDATER_KEY_SHA256, "unexpected_business_signer")

    old_index, old_sig = current
    require(len(old_index) <= INDEX_LIMIT, "published_index_too_large")
    verify(key, old_index, old_sig)
    previous = signed_object(old_index, INDEX_SCHEMA, {"sequence", "expires_at_unix", "entries"})
    component_index_entries(previous)
    require(previous["sequence"] == NEXT_SEQUENCE - 1, "published_index_sequence_changed")
    require(not output.exists() and not output.is_symlink(), "output_already_exists")

    with tempfile.TemporaryDirectory(prefix=".r1003-sign-", dir=output.parent) as scratch:
        root = Path(scratch).resolve() / "output"
        root.mkdir(mode=0o700)
        site = root / "site"
        bundle = site / f"manager-{EXPECTED_SOURCE_HEAD[:12]}"
        bundle.mkdir(parents=True)
        archive = bundle / "image.tar"
        manager = verify_and_extract_candidate(archive_zip, archive)

        next_stack = release_material(before)
        next_stack.update(stack_version=NEXT_STACK, product_source_head=manager["source_head"])
        next_stack["components"]["manager"] = {
            "image": manager["manager_image"],
            "platform": manager["platform"],
            "identity": {"kind": "tar_sha256", "sha256": manager["archive_sha256"]},
        }
        after = make_release(next_stack)
        plan = single_component_plan(before, after, "manager", after["release_id"])
        schema = "gh.n3w-t1-core-updater-compatibility/1"
        compatibility = {
            "schema": schema,
            "component": "manager",
            "mutation_profile": "IMAGE_ONLY_V1",
            "peer_contracts_compatible": True,
            "persistent_schema_compatible": True,
            "rollback_compatible": True,
            "database_migration_required": False,
            "config_migration_required": False,
            "runtime_template_change_required": False,
            "predecessor_release_id": before["release_id"],
            "target_release_id": after["release_id"],
            "predecessor_runtime_sha256": runtime_hash,
            "predecessor_source_head": before["product_source_head"],
            "target_source_head": manager["source_head"],
            "validated_evidence": ["EV-20261207-005", "EV-20261207-008", "EV-20261207-009"],
        }
        review_digest = canonical_sha256(compatibility)
        review = {
            "canonical_payload_sha256": review_digest,
            "canonicalization": "sorted compact UTF-8 JSON",
            "payload": compatibility,
        }
        target = ComponentTarget.from_document({
            "schema": "gh.n3w-t1-core-updater-target/2",
            "component": "manager",
            "mutation_profile": "IMAGE_ONLY_V1",
            "target_image_ref": manager["manager_image"],
            "target_platform": manager["platform"],
            "target_archive_sha256": manager["archive_sha256"],
            "artifact_identity": {
                "artifact_id": ARTIFACT_ID,
                "artifact_digest_sha256": EXPECTED_ARTIFACT_ZIP_SHA256,
                "artifact_name": ARTIFACT_NAME,
            },
            "expected_predecessor_image_ref": before["components"]["manager"]["image"],
            "rollback_compatible": True,
            "compatibility_evidence": {
                name: compatibility[name]
                for name in (
                    "schema",
                    "mutation_profile",
                    "peer_contracts_compatible",
                    "persistent_schema_compatible",
                    "predecessor_source_head",
                    "target_source_head",
                )
            }
            | {"review_evidence_sha256": review_digest},
            "a1_classification_sha256": A1_CLASSIFICATION_SHA256,
        })

        (bundle / "release.json.compatibility.json").write_bytes(canonical(review))
        local_review = root / "compatibility.json"
        local_review.write_bytes(canonical(review))
        local_review.chmod(0o600)
        compatibility_sha = local_compatibility_sha256(root, target)
        (root / "target.json").write_bytes(canonical(target.public()))
        (root / "upgrade-plan.json").write_bytes(canonical(plan))

        expiry = int(time.time()) + LIFETIME_SECONDS
        manifest = canonical({
            "schema": RELEASE_SCHEMA,
            "component": "manager",
            "expires_at_unix": expiry,
            "predecessor": before,
            "target": after,
            "predecessor_runtime_image_ids": {
                name: runtime["image_id"] for name, runtime in receipt["running"].items()
            },
            "archive": {
                "path": archive.relative_to(site).as_posix(),
                "size_bytes": manager["archive_bytes"],
                "sha256": manager["archive_sha256"],
                "platform": manager["platform"],
            },
            "compatibility_sha256": compatibility_sha,
            "minimum_updater_version": "0.1.0",
            "required_updater_capabilities": sorted(CHECKER_CAPABILITIES),
        })
        manifest_sha = hashlib.sha256(manifest).hexdigest()
        index = canonical({
            "schema": INDEX_SCHEMA,
            "sequence": NEXT_SEQUENCE,
            "expires_at_unix": expiry,
            "entries": [
                {
                    "component": "manager",
                    "release_id": after["release_id"],
                    "release_path": (bundle / "release.json").relative_to(site).as_posix(),
                    "release_sha256": manifest_sha,
                }
            ],
        })
        index_sig, manifest_sig = sign(index), sign(manifest)

        with patch("n3w_t1_core_updater_release_contract.verify_signature", verify):
            release = verify_component_release(
                SignedMetadata(index, index_sig, manifest, manifest_sig),
                key=key,
                minimum_sequence=NEXT_SEQUENCE,
                updater_version=receipt["installed_version"],
                updater_capabilities=CHECKER_CAPABILITIES,
            )
        require(release.predecessor_runtime_sha256 == runtime_hash, "signed_predecessor_drift")

        files = {
            "index.json": index,
            "index.json.sig": index_sig,
            "release.json": manifest,
            "release.json.sig": manifest_sig,
            "compatibility.json": canonical(review),
            "business-public.der": key,
        }
        for directory, names in (
            (site, ("index.json", "index.json.sig")),
            (bundle, ("release.json", "release.json.sig")),
        ):
            for name in names:
                (directory / name).write_bytes(files[name])

        freeze = {
            "scope": SCOPE,
            "component": "manager",
            "channel_origin": CHANNEL_ROOT,
            "business_key_sha256": key_sha,
            "updater_key_sha256": EXPECTED_UPDATER_KEY_SHA256,
            "updater_pyz_sha256": EXPECTED_UPDATER_SLOT_SHA256,
            "fixed_entry_sha256": EXPECTED_FIXED_ENTRY_SHA256,
            "artifact_id": ARTIFACT_ID,
            "artifact_name": ARTIFACT_NAME,
            "artifact_zip_sha256": EXPECTED_ARTIFACT_ZIP_SHA256,
            "source_head": EXPECTED_SOURCE_HEAD,
            "manager_image": EXPECTED_TARGET_MANAGER,
            "archive_sha256": manager["archive_sha256"],
            "archive_bytes": manager["archive_bytes"],
            "image_id": manager["image_id"],
            "index_sequence": release.pin.index_sequence,
            "index_sha256": release.pin.index_sha256,
            "manifest_sha256": manifest_sha,
            "compatibility_sha256": compatibility_sha,
            "expires_at_unix": release.expires_at_unix,
            "predecessor_release_id": release.predecessor_id,
            "predecessor_runtime_sha256": runtime_hash,
            "target_release_id": release.pin.release_id,
            "target_stack_version": NEXT_STACK,
        }
        trial_bundle = {
            "schema": "gh.n3w-t1-r10-03-kf175-trial-bundle/1",
            "freeze": freeze,
            "target": target.public(),
            "prior": {
                "accepted_release": before,
                "running": receipt["running"],
                "runtime_binding_sha256": runtime_hash,
            },
        }
        (root / "trial-bundle.json").write_bytes(canonical(trial_bundle) + b"\n")
        (root / "signing-receipt.json").write_bytes(canonical(freeze) + b"\n")
        with ZipFile(root / "return-for-verification.zip", "x", compression=ZIP_DEFLATED) as returned:
            for name, raw in files.items():
                returned.writestr(name, raw)
            returned.writestr("signing-receipt.json", canonical(freeze) + b"\n")

        require(not output.exists() and not output.is_symlink(), "output_already_exists")
        root.rename(output)
    return {"status": "R10_03_KF175_CHANNEL_SIGNED_AND_VERIFIED", **freeze}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("artifact", "spare-receipt", "private-key", "public-key", "current-index-dir", "output"):
        parser.add_argument(f"--{name}", required=True, type=Path)
    parser.add_argument("--openssl", required=True)
    args = parser.parse_args()
    receipt = json.loads(args.spare_receipt.read_bytes())
    current = tuple((args.current_index_dir / name).read_bytes() for name in ("index.json", "index.json.sig"))
    public_key = args.public_key.read_bytes()
    with tempfile.TemporaryDirectory(prefix="r1003-ed25519-") as folder:
        try:
            sign, verify = r903_builder.openssl_callbacks(
                args.openssl,
                args.private_key.resolve(strict=True),
                Path(folder),
                expected_public=public_key,
            )
            result = build(receipt, args.artifact, public_key, current, sign, verify, args.output.absolute())
        except ValueError as error:
            raise SystemExit(f"STOP: {error}") from None
    print(json.dumps(result, sort_keys=True))


if __name__ == "__main__":
    main()
