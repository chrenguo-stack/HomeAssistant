"""Exercise the exact R9-03 Manager signing package without using the S1 key."""
import argparse
import base64
import copy
import json
import subprocess
import tempfile
from pathlib import Path
from unittest.mock import Mock

from build_r9_03_manager_channel import (
    BINDING,
    READBACK,
    build,
    openssl_callbacks,
    require,
)
from n3w_t1_core_stack_release import canonical, canonical_sha256
from n3w_t1_core_updater_release_contract import (
    INDEX_SCHEMA,
    TRUST_SCHEMA,
    check_cached_component_release,
)
from n3w_t1_core_updater_v2_common import sha256_bytes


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
        print(json.dumps({
            "rehearsal": "PASS", "scope": "temporary_ed25519_key_and_previous_index_fixture",
            "predecessor_release_id": result["predecessor_release_id"],
            "target_release_id": result["release_id"], "predecessor_runtime_sha256": original["runtime_binding_sha256"],
            "receipt_sha256": canonical_sha256(original), "compatibility_sha256": result["compatibility_sha256"],
            "archive_sha256": verified["archive_sha256"], "archive_bytes": verified["archive_size_bytes"],
            "sequence": result["sequence"], "plan_id": plan["plan_id"], "actions": plan["component_actions"],
            "runtime_contract_action": plan["runtime_contract_action"], "blocked_wrong_signer_and_old_index_drift": True,
        }, sort_keys=True))


if __name__ == "__main__":
    main()
