"""Exercise the exact R9-03 Manager signing package without using the S1 key."""
import argparse
import base64
import copy
import json
import secrets
import subprocess
import tempfile
from pathlib import Path
from unittest.mock import Mock, patch

from build_r9_03_manager_channel import (
    BINDING,
    READBACK,
    build,
    material,
    openssl_callbacks,
    require,
    rotation_approval,
)
from n3w_t1_core_stack_release import canonical, canonical_sha256
from n3w_t1_core_updater_release_contract import (
    INDEX_SCHEMA,
    TRUST_SCHEMA,
    UpdaterV2Error,
    check_cached_component_release,
    verify_component_index,
)
from n3w_t1_core_updater_v2_common import sha256_bytes


def rehearse_replacement(receipt, binding, artifact, root, previous_public, current, verify):
    secret = root / "replacement.pem"
    passphrase = secrets.token_urlsafe(24)
    subprocess.run(("/usr/bin/openssl", "genpkey", "-algorithm", "ED25519", "-aes-256-cbc",
                    "-pass", "stdin", "-out", str(secret)), input=(passphrase + "\n").encode(), check=True)
    public = subprocess.check_output(
        ("/usr/bin/openssl", "pkey", "-in", str(secret), "-passin", "stdin", "-pubout", "-outform", "DER"),
        input=(passphrase + "\n").encode(),
    )
    sign, _ = openssl_callbacks("/usr/bin/openssl", secret, root, expected_public=public)
    _, target, _, _, _ = material(receipt, binding)
    approval = rotation_approval(receipt, binding, target["release_id"], sha256_bytes(public))
    forbidden_sign = Mock(side_effect=AssertionError("candidate signed before approval checks"))
    output = root / "replacement"
    for key, provided, expected in (
        (public, approval, "unexpected_previous_business_key"),
        (previous_public, {**approval, "next_sequence": 5}, "key_replacement_approval_mismatch"),
    ):
        try:
            build(receipt, binding, artifact, public, current, forbidden_sign, verify, output,
                  previous_public=key, approved_replacement=provided)
        except ValueError as error:
            require(str(error) == expected, "replacement_guard_returned_unexpected_error")
        else:
            raise AssertionError("invalid replacement input passed")
    forbidden_sign.assert_not_called()
    require(not output.exists(), "rejected_replacement_created_output")
    with patch("getpass.getpass", return_value=passphrase) as prompt:
        result = build(receipt, binding, artifact, public, current, sign, verify, output,
                       previous_public=previous_public, approved_replacement=approval)
    prompt.assert_called_once()
    require(result["previous_business_key_sha256"] == sha256_bytes(previous_public), "old_key_binding_drift")
    index_bytes = (output / "site/index.json").read_bytes()
    index_signature = (output / "site/index.json.sig").read_bytes()
    index = verify_component_index(index_bytes, index_signature, public, minimum_sequence=6)
    bundle = output / "site" / Path(index["entries"][0]["release_path"]).parent
    for name in ("index.json", "index.json.sig"):
        (bundle / name).write_bytes((output / "site" / name).read_bytes())
    trust = root / "replacement-trust.json"
    trust.write_bytes(canonical({"schema": TRUST_SCHEMA, "base_url": receipt["channel"]["origin"],
                                "minimum_index_sequence": 6,
                                "public_key_der_base64": base64.b64encode(public).decode()}))
    verified = check_cached_component_release(trust, bundle, bundle / "image.tar")
    require(verified["release_id"] == target["release_id"], "replacement_target_drift")
    lower = canonical({**index, "sequence": 5})
    for raw, signature, key, expected in (
        (index_bytes, index_signature, previous_public, "signed_release_signature_invalid"),
        (lower, sign(lower), public, "signed_release_index_sequence_too_old"),
    ):
        try:
            verify_component_index(raw, signature, key, minimum_sequence=6)
        except UpdaterV2Error as error:
            require(str(error) == expected, "rotated_index_returned_unexpected_error")
        else:
            raise AssertionError("invalid rotated index passed")
    return {"previous_index_verified_with_old_key": True, "new_release_verified_with_replacement_key": True,
            "wrong_previous_key_and_changed_approval_rejected": True, "older_sequence_rejected": True,
            "old_key_cannot_verify_new_index": True, "encrypted_replacement_key_single_prompt": True,
            "result": "PASS"}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("artifact", type=Path)
    args = parser.parse_args()
    original, binding = (json.loads(path.read_bytes()) for path in (READBACK, BINDING))
    with tempfile.TemporaryDirectory(prefix="r903-manager-rehearsal-") as folder:
        root = Path(folder).resolve()
        secret = root / "rehearsal.pem"
        subprocess.run(("/usr/bin/openssl", "genpkey", "-algorithm", "ED25519", "-out", str(secret)), check=True)
        public = subprocess.check_output(
            ("/usr/bin/openssl", "pkey", "-in", str(secret), "-pubout", "-outform", "DER")
        )
        sign, verify = openssl_callbacks("/usr/bin/openssl", secret, root)
        prior = canonical({
            "schema": INDEX_SCHEMA, "sequence": 5, "expires_at_unix": 1796439154,
            "entries": [{"component": "manager", "release_id": original["accepted_release"]["release_id"],
                         "release_path": "rehearsal/previous.json", "release_sha256": "a" * 64}],
        })
        current = prior, sign(prior)

        private_operation = Mock(side_effect=AssertionError("candidate was signed before validation"))
        output = root / "delivery"
        try:
            build(original, binding, args.artifact, public, current, private_operation, verify, output)
        except ValueError as error:
            require(str(error) == "unexpected_business_signer", "wrong_official_key_gate")
        else:
            raise AssertionError("fixture business key passed official gate")

        fixture = copy.deepcopy(original)
        fixture["channel"]["business_key_sha256"] = sha256_bytes(public)
        fixture["channel"]["published_index"]["sha256"] = sha256_bytes(prior)
        try:
            build(fixture, binding, args.artifact, public, (prior + b"\n", current[1]),
                  private_operation, verify, output)
        except ValueError as error:
            require(str(error) == "published_index_changed_refresh_spare_readback", "wrong_channel_gate")
        else:
            raise AssertionError("changed index passed channel gate")
        private_operation.assert_not_called()
        result = build(fixture, binding, args.artifact, public, current, sign, verify, output)

        trust = root / "trust.json"
        trust.write_bytes(canonical({"schema": TRUST_SCHEMA, "base_url": "https://rehearsal.invalid/ota/",
                                    "minimum_index_sequence": 6,
                                    "public_key_der_base64": base64.b64encode(public).decode()}))
        index = json.loads((output / "site/index.json").read_bytes())
        bundle = output / "site" / Path(index["entries"][0]["release_path"]).parent
        for name in ("index.json", "index.json.sig"):
            (bundle / name).write_bytes((output / "site" / name).read_bytes())
        verified = check_cached_component_release(trust, bundle, bundle / "image.tar")
        require(verified["release_id"] == result["release_id"], "rehearsal_release_drift")
        require(verified["archive_sha256"] == binding["manager"]["archive_sha256"], "artifact_drift")
        plan = json.loads((output / "upgrade-plan.json").read_bytes())
        replacement = rehearse_replacement(fixture, binding, args.artifact, root, public, current, verify)
        print(json.dumps({
            "rehearsal": "PASS", "scope": "temporary_ed25519_key_and_previous_index_fixture",
            "predecessor_release_id": result["predecessor_release_id"],
            "target_release_id": result["release_id"], "predecessor_runtime_sha256": original["runtime_binding_sha256"],
            "receipt_sha256": canonical_sha256(original), "compatibility_sha256": result["compatibility_sha256"],
            "archive_sha256": verified["archive_sha256"], "archive_bytes": verified["archive_size_bytes"],
            "sequence": result["sequence"], "plan_id": plan["plan_id"], "actions": plan["component_actions"],
            "runtime_contract_action": plan["runtime_contract_action"], "blocked_wrong_signer_and_old_index_drift": True,
            "replacement_rehearsal": replacement,
        }, sort_keys=True))


if __name__ == "__main__":
    main()
