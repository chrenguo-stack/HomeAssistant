"""Read-only R9-04 check for the frozen Manager candidate on the registered spare."""

from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
from datetime import UTC, datetime

import inspect_spare_baseline as baseline
import inspect_spare_signing_inputs as probe


def published_candidate(freeze, proof, channel, key):
    from n3w_t1_core_updater_release_contract import INDEX_LIMIT
    from n3w_t1_core_updater_signed_release import open_release_archive

    sequence = freeze["index_sequence"]
    baseline.require(channel["origin"] == freeze["channel_origin"]
                     and channel["policy_minimum_sequence"] == sequence
                     and channel["local_maximum_observed_sequence"] == sequence
                     and channel["business_key_sha256"] == freeze["business_key_sha256"]
                     and channel["updater_key_sha256"] == freeze["updater_key_sha256"],
                     "frozen_channel_policy_differs")
    release = probe.verify_candidate_metadata(proof, key)
    baseline.require(release.pin.index_sequence == sequence
                     and release.pin.index_sha256 == freeze["index_sha256"]
                     and release.pin.manifest_sha256 == freeze["manifest_sha256"]
                     and release.pin.release_id == freeze["target_release_id"]
                     and release.predecessor_id == freeze["predecessor_release_id"]
                     and release.predecessor_runtime_sha256 == freeze["predecessor_runtime_sha256"]
                     and release.target_image == freeze["manager_image"]
                     and release.compatibility_sha256 == freeze["compatibility_sha256"]
                     and release.archive_size == freeze["archive_bytes"]
                     and release.archive_sha256 == freeze["archive_sha256"]
                     and release.expires_at_unix == freeze["expires_at_unix"], "frozen_candidate_differs")
    with open_release_archive(probe.CHANNEL_HOST, f"{probe.CHANNEL_PREFIX}/{release.archive_path}",
                              release.archive_size) as response:
        baseline.require(bool(response.read1(1)), "published_archive_unavailable")
    facts = proof["return_members"]
    probe.read_published_file("index.json", facts["index.json"], INDEX_LIMIT)
    probe.read_published_file("index.json.sig", facts["index.json.sig"], 64)
    return {"signature": "VERIFIED", "sequence": sequence, "sha256": release.pin.index_sha256,
            "manifest_sha256": release.pin.manifest_sha256, "expires_at_unix": release.expires_at_unix,
            "target_release_id": release.pin.release_id, "archive": "REACHABLE",
            "archive_sha256": release.archive_sha256}


def read_preflight(freeze, proof, report, slot):
    from n3w_t1_core_updater_release_contract import require_unexpired

    baseline.require(freeze["schema"] == "gh.n3w-t1-r9-03-manager-candidate-freeze/1"
                     and freeze["status"] == "FROZEN_FOR_SPARE_READ_ONLY_PREFLIGHT"
                     and freeze["scope"] == proof["scope"] == "SPARE_T1_MANAGER_S1_CHANNEL_ONLY"
                     and freeze["component"] == "manager" and freeze["index_sequence"] == 6
                     and report["installed_version"] == freeze["updater_version"]
                     and report["slot_sha256"] == freeze["updater_pyz_sha256"],
                     "frozen_preflight_inputs_differ")
    require_unexpired(freeze["expires_at_unix"])

    def read_published(channel, key):
        return published_candidate(freeze, proof, channel, key)

    result = probe.sample(report, slot, business_key_sha256=freeze["business_key_sha256"],
                          read_published=read_published)
    if result != "BASELINE_OBSERVED":
        raise RuntimeError(report["channel"]["published_index"]["reason"])
    accepted = report["accepted_release"]
    baseline.require(accepted["release_id"] == freeze["predecessor_release_id"]
                     and accepted["stack_version"] == freeze["predecessor_stack_version"]
                     and report["runtime_binding_sha256"] == freeze["predecessor_runtime_sha256"],
                     "frozen_predecessor_differs")
    require_unexpired(freeze["expires_at_unix"])
    report.update(status="R9_04_SPARE_PREFLIGHT_PASSED", candidate_component=freeze["component"],
                  target_stack_version=freeze["target_stack_version"],
                  prior_full_archive_evidence=freeze["cutover_evidence_id"])


def main(freeze, proof):
    report = {"stage": "R9-04", "scope": "read_only", "observed_at_utc": datetime.now(UTC).isoformat()}
    try:
        slot = probe.device_identity(report)
        for name in ("DOCKER_CONTEXT", "DOCKER_TLS", "DOCKER_TLS_VERIFY"):
            os.environ.pop(name, None)
        os.environ.update(DOCKER_HOST="unix:///var/run/docker.sock", PATH="/usr/sbin:/usr/bin:/sbin:/bin")
        sys.path.insert(0, str(slot))
        tempfile.tempdir = "/dev/shm"
        read_preflight(freeze, proof, report, slot)
    except (KeyError, OSError, RuntimeError, TypeError, ValueError, subprocess.SubprocessError) as error:
        report.update(status="STOP", reason=probe.reason(error))
    print(json.dumps(report, sort_keys=True))
    return 0 if report["status"] == "R9_04_SPARE_PREFLIGHT_PASSED" else 2
