"""Offline spare T1 fixtures only. No deployment, trial grants or production authority."""

from __future__ import annotations

import argparse
import base64
import hashlib
import io
import json
import os
import stat
import subprocess
import sys
import tempfile
import zipfile
from pathlib import Path

import n3w_t1_core_updater_ha_recovery_deploy as deploy
import n3w_t1_core_updater_release_contract as contract
import n3w_t1_core_updater_self_update as update
from cryptography.hazmat.primitives.asymmetric.ed25519 import (
    Ed25519PrivateKey,
    Ed25519PublicKey,
)
from n3w_t1_core_updater_v2_common import (
    UpdaterV2Error,
    canonical,
    safe_error_code,
    sha256_bytes,
)
from n3w_t1_portable_image_identity import factory_identity_from_oci

REPO = Path(__file__).resolve().parents[1]
ORIGIN = "https://spare-test.invalid/releases"
SCOPE = "SPARE_TEST_ONLY"


def public_policy(
    version: str, updater: Ed25519PublicKey, business: Ed25519PublicKey
) -> dict:
    """The factory variable has an exact field set. Keep the scope in a separate receipt."""
    update._version(version)
    if updater.public_bytes_raw() == business.public_bytes_raw():
        raise UpdaterV2Error("updater_release_shared_business_key")

    def encoded(key: Ed25519PublicKey) -> str:
        return base64.b64encode(
            contract.ED25519_SPKI_PREFIX + key.public_bytes_raw()
        ).decode("ascii")

    return {
        "updater_version": version,
        "updater_trust": {
            "schema": update.TRUST_SCHEMA,
            "public_key_der_base64": encoded(updater),
        },
        "business_trust": {
            "schema": contract.TRUST_SCHEMA,
            "public_key_der_base64": encoded(business),
            "base_url": ORIGIN,
            "minimum_index_sequence": 1,
        },
    }


def _write(path: Path, data: bytes) -> None:
    with path.open("xb") as stream:
        os.fchmod(stream.fileno(), 0o600)
        stream.write(data)


def _factory(root: Path, head: str, manager: str, policy: dict, archive: Path | None) -> None:
    digest = deploy.build_factory(
        REPO, head, root / "ota-factory", manager,
        factory_identity_from_oci(archive, manager) if archive else deploy.factory_manager_identity(manager),
    )
    _write(root / "factory-public-policy.json", canonical(policy))
    bound = dict(
        policy, schema=deploy.FACTORY_SCHEMA, source_head=head, manifest_sha256=digest
    )
    _write(root / "ota-factory-policy.json", canonical(bound))


def _offer(
    directory: Path,
    source: Path,
    head: str,
    version: str,
    predecessor: dict,
    artifact_id: int,
    expiry: int,
    signer: Ed25519PrivateKey,
) -> None:
    directory.mkdir(mode=0o700)
    archive = directory / update.RECOVERY_PACKAGE
    # Fixed metadata, ordering and STORED bytes avoid time, umask and zlib variation.
    with zipfile.ZipFile(archive, "x") as bundle:
        for name in sorted((*deploy.DESTINATIONS, deploy.MANIFEST)):
            info = zipfile.ZipInfo(name)
            info.create_system = 3
            info.external_attr = (stat.S_IFREG | 0o644) << 16
            bundle.writestr(info, (source / name).read_bytes())
    archive.chmod(0o600)
    pyz = (source / deploy.ARCHIVE).read_bytes()
    with zipfile.ZipFile(io.BytesIO(pyz)) as program:
        checker = program.read(update.CHECKER_MEMBER)
    manifest = canonical(
        {
            "schema": update.RELEASE_SCHEMA,
            "updater_version": version,
            "source_head": head,
            "updater_pyz_sha256": sha256_bytes(pyz),
            "checker_version": contract.CHECKER_VERSION,
            "checker_sha256": sha256_bytes(checker),
            "artifact_id": artifact_id,
            "artifact_name": f"spare-test-only-updater-{version}",
            "artifact_digest_sha256": sha256_bytes(archive.read_bytes()),
            "artifact_size_bytes": archive.stat().st_size,
            "recovery_manifest_sha256": sha256_bytes(
                (source / deploy.MANIFEST).read_bytes()
            ),
            "supported_target_schemas": sorted(update.REQUIRED_TARGET_SCHEMAS),
            "supported_transaction_schemas": sorted(
                update.REQUIRED_TRANSACTION_SCHEMAS
            ),
            "supported_stack_release_schemas": sorted(
                update.REQUIRED_STACK_RELEASE_SCHEMAS
            ),
            "capabilities": sorted(update.REQUIRED_CAPABILITIES),
            "release_state": "APPROVED",
            "expires_at_unix": expiry,
            "predecessor": predecessor,
        }
    )
    _write(directory / update.RELEASE_MANIFEST, manifest)
    _write(directory / update.RELEASE_SIGNATURE, signer.sign(manifest))


def build(
    args: argparse.Namespace,
    signer: Ed25519PrivateKey,
    business: Ed25519PublicKey | None,
) -> dict:
    """Publish only after the product factory and offer validators have both succeeded."""
    head = subprocess.check_output(
        ("git", "rev-parse", "HEAD"), cwd=REPO, text=True
    ).strip()
    output = args.output.absolute()
    if os.path.lexists(output):
        raise FileExistsError("spare_output_exists")
    if args.command != "factory":
        if update._version(args.target_version) <= update._version(
            args.predecessor_version
        ):
            raise ValueError("updater_release_replay_or_downgrade")
        contract.require_unexpired(args.expires_at_unix)
        if args.artifact_id < 1:
            raise ValueError("invalid_test_artifact_id")
    with tempfile.TemporaryDirectory(dir=output.parent) as temp:
        work = Path(temp)
        stage = work / "output"
        stage.mkdir(mode=0o700)
        if args.command == "candidate":
            factory = args.factory.absolute()
        else:
            if business is None:
                raise ValueError("missing_test_business_key")
            factory = stage
            _factory(
                factory,
                head,
                args.manager_image_id,
                public_policy(
                    args.predecessor_version,
                    signer.public_key(),
                    business,
                ),
                getattr(args, "manager_image_archive", None),
            )

        state = work / "verification"
        state.mkdir(mode=0o700)
        binding, payload, _, _, slot, trust = deploy._factory_inputs(
            factory / "ota-factory",
            factory / "ota-factory-policy.json",
            state,
            "aarch64",
        )
        if trust["signed-releases/trust.json"]["base_url"] != ORIGIN:
            raise ValueError("spare_policy_required")
        if (
            update._updater_trust_key(state)
            != contract.ED25519_SPKI_PREFIX + signer.public_key().public_bytes_raw()
        ):
            raise ValueError("spare_signer_mismatch")
        if slot.version != args.predecessor_version or (
            args.predecessor_sha256 is not None
            and slot.pyz_sha256 != args.predecessor_sha256
        ):
            raise ValueError("updater_release_predecessor_mismatch")
        predecessor = {
            "updater_version": slot.version,
            "updater_pyz_sha256": slot.pyz_sha256,
        }
        receipt = {
            "scope": SCOPE,
            "production_authority": False,
            "source_head": head,
            "factory_head": binding["source_head"],
            "predecessor": predecessor,
            "manager_image_id": binding["manager_image_id"],
            "policy_sha256": sha256_bytes(
                (factory / "ota-factory-policy.json").read_bytes()
            ),
        }
        if args.command != "factory":
            source = work / "candidate"
            deploy.build(REPO, head, source)
            companions = set(deploy.DESTINATIONS) - {deploy.ARCHIVE}
            if len(companions) != 12 or any(
                (source / name).read_bytes() != payload[name] for name in companions
            ):
                raise ValueError("updater_trial_non_pyz_payload_drift")
            offer = stage / "candidate"
            _offer(
                offer,
                source,
                head,
                args.target_version,
                predecessor,
                args.artifact_id,
                args.expires_at_unix,
                signer,
            )
            _write(
                state / update.INSTALLED_RECORD,
                canonical(
                    {
                        "schema": update.INSTALLED_SCHEMA,
                        **predecessor,
                        "highest_accepted_version": slot.version,
                    }
                ),
            )
            result = update.check_updater_release(
                offer,
                state_root=state,
                installed_pyz=state / "recovery" / deploy.ARCHIVE,
            )
            receipt["candidate"] = result
            receipt["same_pyz"] = slot.pyz_sha256 == result["updater_pyz_sha256"]
        _write(stage / "SPARE_TEST_ONLY.json", canonical(receipt))
        stage.rename(output)
    return receipt


def _test_key(entropy: bytes, purpose: bytes) -> Ed25519PrivateKey:
    # Domain separation keeps even accidentally repeated test inputs out of other key roles.
    if len(entropy) != 32:
        raise ValueError("expected_32_bytes_of_temporary_entropy")
    seed = hashlib.sha256(b"n3w-spare-test-only/" + purpose + b"/" + entropy).digest()
    return Ed25519PrivateKey.from_private_bytes(seed)


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    for action in ("kit", "factory", "candidate"):
        cmd = commands.add_parser(action)
        cmd.add_argument("--output", type=Path, required=True)
        cmd.add_argument("--predecessor-version", required=True)
        cmd.add_argument("--predecessor-sha256", required=action == "candidate")
        cmd.add_argument(
            "--test-seed-pipe",
            action="store_true",
            required=action == "candidate",
            help="read exactly 32 random test bytes via stdin pipe only",
        )
        if action == "candidate":
            cmd.add_argument("--factory", type=Path, required=True)
        else:
            cmd.add_argument("--manager-image-id", required=True)
            cmd.add_argument("--manager-image-archive", type=Path, help="offline greenhouse-manager-arm64.tar (OCI)")
        if action != "factory":
            cmd.add_argument("--target-version", required=True)
            cmd.add_argument("--artifact-id", type=int, required=True)
            cmd.add_argument("--expires-at-unix", type=int, required=True)
    args = parser.parse_args(argv)
    try:
        if args.test_seed_pipe:
            if not stat.S_ISFIFO(os.fstat(sys.stdin.fileno()).st_mode):
                raise ValueError("test_key_requires_pipe")
            entropy = sys.stdin.buffer.read(33)
        else:
            entropy = os.urandom(32)
        signer = _test_key(entropy, b"updater")
        business = (
            None
            if args.command == "candidate"
            else _test_key(entropy, b"business").public_key()
        )
        print(json.dumps(build(args, signer, business), sort_keys=True))
        return 0
    except (
        ValueError,
        OSError,
        RuntimeError,
        KeyError,
        TypeError,
        subprocess.CalledProcessError,
    ) as error:
        print(
            json.dumps(
                {
                    "scope": SCOPE,
                    "status": "REJECTED",
                    "reason": safe_error_code(error)
                    if isinstance(error, (ValueError, RuntimeError))
                    else type(error).__name__,
                }
            )
        )
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
