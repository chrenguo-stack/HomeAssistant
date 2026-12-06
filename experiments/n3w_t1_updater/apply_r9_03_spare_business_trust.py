"""Read back the approved S1 publication, then switch only the spare T1 business trust."""

from __future__ import annotations

import fcntl
import hashlib
import json
import os
import stat
import subprocess
import sys
import tempfile
import time
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path

import inspect_spare_baseline as baseline
import inspect_spare_signing_inputs as probe

APPROVAL_ID = "R9-03-SPARE-S1-SEQ6-PUBLISH-AND-TRUST"
NEXT_SEQUENCE = 6
ARCHIVE_TIMEOUT_SECONDS = 30 * 60
ARCHIVE_PROGRESS_SECONDS = 30


def canonical(document):
    return json.dumps(document, sort_keys=True, separators=(",", ":")).encode()


def check_bytes(raw, facts):
    baseline.require(len(raw) == facts["bytes"] and probe.digest(raw) == facts["sha256"],
                     "published_file_bytes_differ")
    return raw


def verify_archive(host, path, release, report):
    from n3w_t1_core_updater_release_contract import require_unexpired
    from n3w_t1_core_updater_signed_release import open_release_archive

    digest = hashlib.sha256()
    remaining = release.archive_size
    started = time.monotonic()
    deadline = started + ARCHIVE_TIMEOUT_SECONDS
    next_progress = started + ARCHIVE_PROGRESS_SECONDS
    report.update(archive_expected_bytes=remaining, archive_downloaded_bytes=0, archive_elapsed_seconds=0)
    try:
        with open_release_archive(host, path, remaining) as response:
            while remaining:
                now = time.monotonic()
                baseline.require(now < deadline, "published_archive_download_timeout")
                require_unexpired(release.expires_at_unix)
                chunk = response.read1(min(1024 * 1024, remaining))
                baseline.require(bool(chunk), "published_archive_length_differs")
                digest.update(chunk)
                remaining -= len(chunk)
                downloaded = release.archive_size - remaining
                report["archive_downloaded_bytes"] = downloaded
                if now >= next_progress:
                    print(f"R9-03 HTTPS TAR {downloaded}/{release.archive_size} bytes "
                          f"({int(now - started)} s)", file=sys.stderr, flush=True)
                    next_progress = now + ARCHIVE_PROGRESS_SECONDS
            baseline.require(not response.read1(1), "published_archive_length_differs")
            baseline.require(time.monotonic() < deadline, "published_archive_download_timeout")
    except TimeoutError as error:
        raise RuntimeError("published_archive_read_idle_timeout") from error
    finally:
        report["archive_elapsed_seconds"] = int(time.monotonic() - started)
    baseline.require(digest.hexdigest() == release.archive_sha256, "published_archive_digest_differs")


def verify_published(scope, proof, key, report):
    from n3w_t1_core_updater_release_contract import (
        CHECKER_CAPABILITIES,
        INDEX_LIMIT,
        RELEASE_LIMIT,
        SignedMetadata,
        verify_component_index,
        verify_component_release,
    )
    from n3w_t1_core_updater_signed_release import _fetch_https

    host, prefix = probe.CHANNEL_HOST, probe.CHANNEL_PREFIX
    facts = proof["return_members"]

    def exact(path, name, limit):
        return check_bytes(_fetch_https(host, f"{prefix}/{path}", limit), facts[name])

    index = exact("index.json", "index.json", INDEX_LIMIT)
    index_sig = exact("index.json.sig", "index.json.sig", 64)
    parsed = verify_component_index(index, index_sig, key, NEXT_SEQUENCE)
    baseline.require(len(parsed["entries"]) == 1, "published_component_scope_differs")
    release_path = parsed["entries"][0]["release_path"]
    manifest = exact(release_path, "release.json", RELEASE_LIMIT)
    manifest_sig = exact(release_path + ".sig", "release.json.sig", 64)
    exact(release_path + ".compatibility.json", "compatibility.json", RELEASE_LIMIT)
    release = verify_component_release(
        SignedMetadata(index, index_sig, manifest, manifest_sig), key=key, minimum_sequence=NEXT_SEQUENCE,
        updater_version="0.2.0", updater_capabilities=CHECKER_CAPABILITIES,
    )
    baseline.require(release.component == "manager" and release.pin.index_sequence == NEXT_SEQUENCE
                     and release.pin.release_id == scope["target_release_id"]
                     and release.predecessor_id == proof["predecessor_release_id"]
                     and release.predecessor_runtime_sha256 == scope["predecessor_runtime_sha256"]
                     and release.expires_at_unix == proof["expires_at_unix"]
                     and release.archive_size == proof["tar_bytes"]
                     and release.archive_sha256 == proof["tar_sha256"], "published_release_binding_differs")
    report.update(published_metadata="VERIFIED", index_sequence=release.pin.index_sequence,
                  manifest_sha256=release.pin.manifest_sha256)
    verify_archive(host, f"{prefix}/{release.archive_path}", release, report)
    # Detect an index switch or inconsistent edge cache during the full TAR read.
    exact("index.json", "index.json", INDEX_LIMIT)
    exact("index.json.sig", "index.json.sig", 64)
    return release


@contextmanager
def product_worker_lock(state):
    path = state / ".product-intent-worker"
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    try:
        info = os.fstat(fd)
        baseline.require(stat.S_ISREG(info.st_mode) and info.st_uid == os.geteuid()
                         and stat.S_IMODE(info.st_mode) == 0o600, "product_intent_worker_invalid")
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        baseline.require(os.path.samestat(info, path.lstat()), "product_intent_worker_changed")
        yield
    finally:
        os.close(fd)


def inspect_policy(path, scope, sequence, fingerprint):
    from n3w_t1_core_updater_signed_release import _distribution_policy

    host, prefix, minimum, key = _distribution_policy(path, private=True)
    baseline.require(f"https://{host}{prefix}/" == scope["origin"] and minimum == sequence
                     and probe.digest(key) == fingerprint, "business_trust_policy_differs")


def observed_sequences(root, records):
    from n3w_t1_core_updater_ha_ipc import read_local_release_input
    from n3w_t1_core_updater_release_contract import (
        INDEX_LIMIT,
        INDEX_SCHEMA,
        signed_object,
    )

    sequences = {record["signed_release"]["index_sequence"] for record in records.values()
                 if record and record.get("signed_release")}
    for component in ("manager", "homeassistant", "broker"):
        path = root / component / "index.json"
        if os.path.lexists(path):
            raw = read_local_release_input(path, limit=INDEX_LIMIT, private=True)
            index = signed_object(raw, INDEX_SCHEMA, {"sequence", "expires_at_unix", "entries"})
            sequences.add(index["sequence"])
    baseline.require(all(type(value) is int and value > 0 for value in sequences), "local_sequence_invalid")
    return sequences


def no_live_approvals(root):
    from n3w_t1_core_updater_ha_ipc import read_local_release_input
    from n3w_t1_core_updater_product_intent import APPROVAL_SCHEMA
    from n3w_t1_core_updater_release_contract import signed_object

    for component in ("manager", "broker"):
        path = root / f"{component}-product-approval.json"
        if os.path.lexists(path):
            raw = read_local_release_input(path, limit=16384, private=True)
            approval = signed_object(raw, APPROVAL_SCHEMA, {"manifest_sha256", "expires_at_unix", "target", "baseline"})
            expiry = approval["expires_at_unix"]
            baseline.require(type(expiry) is int and expiry <= time.time(), "unexpired_product_approval_present")


def atomic_policy(path, raw):
    writer, name = tempfile.mkstemp(prefix=".r903-trust-", dir=path.parent)
    pending = Path(name)
    try:
        with os.fdopen(writer, "wb") as stream:
            stream.write(raw)
            stream.flush()
            os.fsync(stream.fileno())
        pending.replace(path)
        directory = os.open(path.parent, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
        try:
            os.fsync(directory)
        finally:
            os.close(directory)
    finally:
        pending.unlink(missing_ok=True)


def switch_locked(root, scope, public, release, inspect_spare):
    from n3w_t1_core_updater_ha_ipc import read_local_release_input
    from n3w_t1_core_updater_release_contract import TRUST_SCHEMA, require_unexpired

    trust = root / "trust.json"
    backup = root / "trust.r9-03-seq6.before.json"
    expected = canonical({"schema": TRUST_SCHEMA, "base_url": scope["origin"], "minimum_index_sequence": NEXT_SEQUENCE,
                          "public_key_der_base64": public["replacement_public_key_der_base64"]})
    raw = read_local_release_input(trust, limit=4096, private=True)
    inspect_spare()
    require_unexpired(release.expires_at_unix)
    if raw == expected:
        inspect_policy(backup, scope, scope["previous_index_sequence"], scope["previous_business_key_sha256"])
        inspect_policy(trust, scope, NEXT_SEQUENCE, scope["replacement_business_key_sha256"])
        return "ALREADY_REGISTERED"
    old = scope["previous_index_sequence"]
    inspect_policy(trust, scope, old, scope["previous_business_key_sha256"])
    if os.path.lexists(backup):
        baseline.require(read_local_release_input(backup, limit=4096, private=True) == raw, "backup_policy_differs")
    else:
        atomic_policy(backup, raw)
    baseline.require(read_local_release_input(trust, limit=4096, private=True) == raw, "business_policy_changed")
    try:
        atomic_policy(trust, expected)
        baseline.require(read_local_release_input(trust, limit=4096, private=True) == expected, "new_policy_readback_differs")
        inspect_policy(trust, scope, NEXT_SEQUENCE, scope["replacement_business_key_sha256"])
        inspect_spare()
    except (OSError, RuntimeError, ValueError):
        if read_local_release_input(trust, limit=4096, private=True) == expected:
            atomic_policy(trust, raw)
        raise
    return "REGISTERED"


def apply(scope, proof, public, report):
    from n3w_t1_core_updater_ha_ipc import read_local_release_input
    from n3w_t1_core_updater_host import LocalHost
    from n3w_t1_core_updater_product_intent import ProductIntents
    from n3w_t1_core_updater_release_contract import (
        read_accepted_release,
        release_runtime_sha256,
        require_private_release_directory,
        trust_key,
    )
    from n3w_t1_core_updater_self_update import _updater_trust_key
    from n3w_t1_core_updater_v2_state import V2StateStore

    state = baseline.STATE
    root = state / "signed-releases"
    for directory in (state, root):
        require_private_release_directory(directory)
    key = trust_key(public["replacement_public_key_der_base64"])
    baseline.require(scope["origin"] == f"https://{probe.CHANNEL_HOST}{probe.CHANNEL_PREFIX}/"
                     and scope["scope"] == proof["scope"] == "SPARE_T1_MANAGER_S1_CHANNEL_ONLY"
                     and scope["next_sequence"] == proof["index_sequence"] == NEXT_SEQUENCE
                     and proof["independent_formal_signature_verification"] == "PASS"
                     and scope["target_release_id"] == proof["target_release_id"]
                     and scope["predecessor_runtime_sha256"] == proof["predecessor_runtime_sha256"]
                     and probe.digest(key) == scope["replacement_business_key_sha256"]
                     == proof["replacement_business_key_sha256"] != scope["updater_key_sha256"], "cutover_scope_differs")
    store, host = V2StateStore(state), LocalHost()
    updater_trust = state / "updater-trust.json"
    updater_bytes = read_local_release_input(updater_trust, limit=4096, private=True)

    def inspect_spare():
        records = store.require_idle()
        baseline.require(not ProductIntents(store).pending(), "ota_transaction_active")
        no_live_approvals(root)
        baseline.require(max(observed_sequences(root, records), default=0) < NEXT_SEQUENCE, "local_sequence_already_advanced")
        accepted = read_accepted_release(root)
        runtime = release_runtime_sha256(accepted, host._observe_runtime_bindings_v2())
        baseline.require(accepted["release_id"] == proof["predecessor_release_id"]
                         and runtime == scope["predecessor_runtime_sha256"], "spare_predecessor_differs")
        baseline.require(read_local_release_input(updater_trust, limit=4096, private=True) == updater_bytes
                         and probe.digest(_updater_trust_key(state)) == scope["updater_key_sha256"], "updater_trust_differs")

    inspect_spare()
    release = verify_published(scope, proof, key, report)
    report.update(https="VERIFIED", tar_sha256=release.archive_sha256)
    with product_worker_lock(state), store.lock():
        status = switch_locked(root, scope, public, release, inspect_spare)
    report.update(trust=status, business_key_sha256=probe.digest(key), minimum_index_sequence=NEXT_SEQUENCE,
                  accepted_release_id=proof["predecessor_release_id"], updater_key_sha256=scope["updater_key_sha256"])


def main(scope, proof, public, approval):
    report = {"stage": "R9-03", "approval_id": APPROVAL_ID, "observed_at_utc": datetime.now(UTC).isoformat()}
    try:
        baseline.require(approval == APPROVAL_ID, "cutover_approval_invalid")
        slot = probe.device_identity(report)
        for name in ("DOCKER_CONTEXT", "DOCKER_TLS", "DOCKER_TLS_VERIFY"):
            os.environ.pop(name, None)
        os.environ.update(DOCKER_HOST="unix:///var/run/docker.sock", PATH="/usr/sbin:/usr/bin:/sbin:/bin")
        sys.path.insert(0, str(slot))
        tempfile.tempdir = "/dev/shm"
        apply(scope, proof, public, report)
        report["status"] = "BUSINESS_TRUST_CUTOVER_VERIFIED"
    except (KeyError, OSError, RuntimeError, TypeError, ValueError, subprocess.SubprocessError) as error:
        report.update(status="STOP", reason=probe.reason(error))
    print(json.dumps(report, sort_keys=True))
    return 0 if report["status"] == "BUSINESS_TRUST_CUTOVER_VERIFIED" else 2
