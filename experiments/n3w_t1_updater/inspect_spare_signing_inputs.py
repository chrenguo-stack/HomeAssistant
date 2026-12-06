"""Collect the current R9-03 signing inputs from the registered spare T1."""

from __future__ import annotations

import hashlib
import json
import os
import platform
import re
import subprocess
import sys
import tempfile
import time
from datetime import UTC, datetime
from pathlib import Path

import inspect_spare_baseline as baseline

CHANNEL_HOST = "ota.hahub.top"
CHANNEL_PREFIX = "/host/s1-06-test"
BUSINESS_KEY_SHA256 = "a81ab2c446f9fd160c090f97e3c08af88e85e25d8302d29351c978facdfbb425"
UPDATER_KEY_SHA256 = "90e381d5c5478adb02c18844576be430ddc143000cc1f8af7a72a156c3a72d24"
UPDATER_SHA256 = "3f3d275d7e2839fe29d06ce4b69603d2a60339ad0768fce4357cb32d3db8fa05"
TARGET_MANAGER = "local/greenhouse-manager:fresh-dc1b3bde17ff"
BOOT_ID = Path("/proc/sys/kernel/random/boot_id")


def digest(raw: bytes) -> str:
    return hashlib.sha256(raw).hexdigest()


def reason(error: Exception) -> str:
    message = str(error)
    return message if re.fullmatch(r"[a-z][a-z0-9_]{2,80}", message) else type(error).__name__


def device_identity(report: dict) -> Path:
    baseline.require(os.geteuid() == 0 and platform.system() == "Linux"
                     and platform.machine() in {"aarch64", "arm64"}, "spare_root_arm64_required")
    key = baseline.run("/usr/bin/ssh-keygen", "-lf", "/etc/ssh/ssh_host_ed25519_key.pub", "-E", "sha256")
    fingerprint = key.stdout.split()
    baseline.require(key.returncode == 0 and len(fingerprint) > 1
                     and fingerprint[1] == baseline.HOST_FINGERPRINT, "spare_t1_identity_mismatch")
    report["spare_identity"] = "MATCH"
    report["boot_id_sha256"] = digest(BOOT_ID.read_bytes().strip())
    report["fixed_entry_sha256"] = baseline.checksum(baseline.ENTRY)
    baseline.require(report["fixed_entry_sha256"] == baseline.BOOTSTRAP_SHA, "updater_bootstrap_changed")
    slot = baseline.slot_for(report["fixed_entry_sha256"], report)
    baseline.require(report["slot_sha256"] == UPDATER_SHA256, "updater_slot_differs_from_s2")
    return slot


def local_channel(root, records, *, business_key_sha256=None):
    from n3w_t1_core_updater_ha_ipc import read_local_release_input
    from n3w_t1_core_updater_release_contract import (
        INDEX_LIMIT,
        INDEX_SCHEMA,
        _release_pin,
        component_index_entries,
        signed_object,
    )
    from n3w_t1_core_updater_self_update import _updater_trust_key
    from n3w_t1_core_updater_signed_release import _distribution_policy

    host, prefix, minimum, key = _distribution_policy(root / "trust.json", private=True)
    baseline.require((host, prefix) == (CHANNEL_HOST, CHANNEL_PREFIX), "business_channel_changed")
    business_fingerprint = digest(key)
    updater_fingerprint = digest(_updater_trust_key(root.parent))
    expected = BUSINESS_KEY_SHA256 if business_key_sha256 is None else business_key_sha256
    baseline.require(business_fingerprint == expected, "business_trust_key_changed")
    baseline.require(updater_fingerprint == UPDATER_KEY_SHA256, "updater_trust_key_changed")
    committed = {}
    for record in records.values():
        if record and record["status"] == "COMMITTED" and "signed_release" in record:
            pin = _release_pin(record["signed_release"])
            committed[record["component"]] = {"sequence": pin.index_sequence, "sha256": pin.index_sha256}
    caches = {}
    for component in ("manager", "homeassistant", "broker"):
        path = root / component / "index.json"
        if not os.path.lexists(path):
            continue
        raw = read_local_release_input(path, limit=INDEX_LIMIT, private=True)
        index = signed_object(raw, INDEX_SCHEMA, {"sequence", "expires_at_unix", "entries"})
        component_index_entries(index)
        sequence = index["sequence"]
        baseline.require(type(sequence) is int and sequence > 0, "local_cached_index_sequence_invalid")
        caches[component] = {"sequence": sequence, "sha256": digest(raw)}
    return {
        "origin": f"https://{host}{prefix}/",
        "business_key_sha256": business_fingerprint,
        "updater_key_sha256": updater_fingerprint,
        "policy_minimum_sequence": minimum,
        "committed_index_pins": committed,
        "protected_cache_observations": caches,
        "local_maximum_observed_sequence": max(
            [minimum, *(record["sequence"] for record in committed.values()),
             *(cache["sequence"] for cache in caches.values())]
        ),
    }, key


def published_index(channel, key):
    from n3w_t1_core_updater_release_contract import (
        INDEX_LIMIT,
        INDEX_SCHEMA,
        component_index_entries,
        signed_object,
        verify_signed_bytes,
    )
    from n3w_t1_core_updater_signed_release import _fetch_https

    path = f"{CHANNEL_PREFIX}/index.json"
    raw = _fetch_https(CHANNEL_HOST, path, INDEX_LIMIT)
    signature = _fetch_https(CHANNEL_HOST, path + ".sig", 64)
    # Use RAM for the frozen verifier's temporary public verification inputs.
    previous = tempfile.tempdir
    tempfile.tempdir = "/dev/shm"
    try:
        verify_signed_bytes(key, raw, signature, INDEX_LIMIT)
    finally:
        tempfile.tempdir = previous
    index = signed_object(raw, INDEX_SCHEMA, {"sequence", "expires_at_unix", "entries"})
    component_index_entries(index)
    sequence, expiry = index["sequence"], index["expires_at_unix"]
    baseline.require(type(sequence) is int and sequence > 0 and type(expiry) is int and expiry > 0,
                     "published_index_fields_invalid")
    return {"signature": "VERIFIED", "sequence": sequence, "sha256": digest(raw),
            "expires_at_unix": expiry, "expired": expiry <= time.time(),
            "below_local_maximum": sequence < channel["local_maximum_observed_sequence"]}


def read_published_file(path, facts, limit):
    from n3w_t1_core_updater_signed_release import _fetch_https

    raw = _fetch_https(CHANNEL_HOST, f"{CHANNEL_PREFIX}/{path}", limit)
    baseline.require(len(raw) == facts["bytes"] and digest(raw) == facts["sha256"],
                     "published_file_bytes_differ")
    return raw


def verify_candidate_metadata(proof, key):
    from n3w_t1_core_updater_release_contract import (
        CHECKER_CAPABILITIES,
        INDEX_LIMIT,
        RELEASE_LIMIT,
        SignedMetadata,
        verify_component_index,
        verify_component_release,
    )

    facts = proof["return_members"]
    sequence = proof["index_sequence"]
    index = read_published_file("index.json", facts["index.json"], INDEX_LIMIT)
    index_sig = read_published_file("index.json.sig", facts["index.json.sig"], 64)
    parsed = verify_component_index(index, index_sig, key, sequence)
    baseline.require(len(parsed["entries"]) == 1, "published_component_scope_differs")
    path = parsed["entries"][0]["release_path"]
    manifest = read_published_file(path, facts["release.json"], RELEASE_LIMIT)
    manifest_sig = read_published_file(path + ".sig", facts["release.json.sig"], 64)
    read_published_file(path + ".compatibility.json", facts["compatibility.json"], RELEASE_LIMIT)
    release = verify_component_release(
        SignedMetadata(index, index_sig, manifest, manifest_sig), key=key, minimum_sequence=sequence,
        updater_version="0.2.0", updater_capabilities=CHECKER_CAPABILITIES,
    )
    baseline.require(release.component == "manager" and release.pin.index_sequence == sequence
                     and release.pin.release_id == proof["target_release_id"]
                     and release.predecessor_id == proof["predecessor_release_id"]
                     and release.predecessor_runtime_sha256 == proof["predecessor_runtime_sha256"]
                     and release.expires_at_unix == proof["expires_at_unix"]
                     and release.archive_size == proof["tar_bytes"]
                     and release.archive_sha256 == proof["tar_sha256"], "published_release_binding_differs")
    return release


def collect(report: dict) -> str:
    slot = device_identity(report)
    for name in ("DOCKER_CONTEXT", "DOCKER_TLS", "DOCKER_TLS_VERIFY"):
        os.environ.pop(name, None)
    os.environ["DOCKER_HOST"] = "unix:///var/run/docker.sock"
    os.environ["PATH"] = "/usr/sbin:/usr/bin:/sbin:/bin"
    sys.path.insert(0, str(slot))
    try:
        return sample(report, slot)
    finally:
        sys.path.remove(str(slot))


def sample(report: dict, slot: Path, *, business_key_sha256=None,
           read_published=published_index) -> str:
    from n3w_t1_core_updater_bootstrap import require_updater_idle
    from n3w_t1_core_updater_common import COMPOSE
    from n3w_t1_core_updater_host import LocalHost
    from n3w_t1_core_updater_product_intent import ProductIntents
    from n3w_t1_core_updater_release_contract import (
        read_accepted_release,
        release_runtime_sha256,
        require_private_release_directory,
    )
    from n3w_t1_core_updater_v2_state import V2StateStore

    root = baseline.STATE / "signed-releases"
    require_private_release_directory(baseline.STATE)
    require_private_release_directory(root)
    store = V2StateStore(baseline.STATE)
    intents = ProductIntents(store)
    host = LocalHost()

    def snapshot():
        require_updater_idle(baseline.STATE)
        records, active = store.read_transaction_snapshot()
        pending = intents.pending()
        baseline.require(active is None and not pending, "ota_transaction_active")
        accepted = read_accepted_release(root)
        observed = host._observe_runtime_bindings_v2()
        channel, key = local_channel(root, records, business_key_sha256=business_key_sha256)
        running = {component: {name: runtime[name] for name in ("image_ref", "image_id", "platform")}
                   for component, runtime in observed["runtime"].items()}
        baseline.require(running["manager"]["image_ref"] != TARGET_MANAGER, "manager_already_at_target")
        return {
            "accepted_release": accepted,
            "running": running,
            "compose_path": str(COMPOSE),
            "image_binding_modes": observed["image_binding_modes"],
            "runtime_binding_sha256": release_runtime_sha256(accepted, observed),
            "channel": channel,
        }, records, key

    observed, records, key = snapshot()
    try:
        remote = read_published(observed["channel"], key)
    except (OSError, RuntimeError, ValueError) as error:
        remote = {"signature": "UNVERIFIED", "reason": reason(error)}
    baseline.require((observed, records, key) == snapshot(), "signing_input_snapshot_changed")
    baseline.require(digest(BOOT_ID.read_bytes().strip()) == report["boot_id_sha256"]
                     and baseline.checksum(slot) == report["slot_sha256"]
                     and baseline.checksum(baseline.ENTRY) == report["fixed_entry_sha256"],
                     "device_or_updater_changed")
    report.update(observed)
    report["channel"]["published_index"] = remote
    return "BASELINE_OBSERVED" if remote["signature"] == "VERIFIED" else "CHANNEL_CHECK_PENDING"


def main() -> int:
    report = {"stage": "R9-03", "scope": "read_only", "observed_at_utc": datetime.now(UTC).isoformat()}
    try:
        report["status"] = collect(report)
    except (KeyError, OSError, RuntimeError, TypeError, ValueError, subprocess.SubprocessError) as error:
        report.update(status="STOP", reason=reason(error))
    print(json.dumps(report, sort_keys=True))
    return {"BASELINE_OBSERVED": 0, "CHANNEL_CHECK_PENDING": 3, "STOP": 2}[report["status"]]


if __name__ == "__main__":
    raise SystemExit(main())
