"""Fetch signed release metadata and archives from the host's trusted HTTPS origin."""

from __future__ import annotations

import http.client
import re
import ssl
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

from n3w_t1_core_stack_release import StackReleaseError, parse_semver
from n3w_t1_core_updater_ha_ipc import (
    HostOtaAdmission, candidate_admission, read_local_release_input,
)
from n3w_t1_core_updater_release_contract import (
    CHECKER_CAPABILITIES as COMPONENT_CAPABILITIES, CHECKER_VERSION as COMPONENT_CHECKER_VERSION,
    INDEX_LIMIT, RELEASE_LIMIT, TRUST_SCHEMA, ComponentRelease, SignedMetadata, component_index_entries,
    predecessor_images, relative_path, require_sha256, require_unexpired, signed_object,
    single_component_plan, trust_key, verify_component_index, verify_component_release, verify_signed_bytes,
)
from n3w_t1_core_updater_v2_common import UpdaterV2Error, canonical, sha256_bytes

INDEX_SCHEMA = "gh.n3w-t1-ota-release-index/1"
DISTRIBUTION_SCHEMA = "gh.n3w-t1-ota-ha-release-distribution/1"
CHECKER_VERSION = "0.1.0"
CHECKER_CAPABILITIES = frozenset({"STACK_RELEASE_V1", "HA_IMAGE_UPGRADE_V1", "STACK_ROLLBACK_V1"})
_HOST = re.compile(r"[A-Za-z0-9](?:[A-Za-z0-9.-]{0,251}[A-Za-z0-9])?")


@dataclass(frozen=True, slots=True)
class VerifiedHaRelease:
    host: str
    archive_path: str
    index_sequence: int
    index_sha256: str
    expires_at_unix: int
    manifest_sha256: str
    predecessor_release_id: str
    predecessor_images: dict[str, dict[str, str]]
    approved_manifest: bytes
    admission: HostOtaAdmission


@contextmanager
def _https_response(host: str, path: str) -> Iterator[http.client.HTTPResponse]:
    connection = http.client.HTTPSConnection(host, timeout=10, context=ssl.create_default_context())
    try:
        try:
            connection.request("GET", path, headers={"Accept-Encoding": "identity"})
            response = connection.getresponse()
        except (OSError, http.client.HTTPException) as error:
            raise UpdaterV2Error("signed_release_https_unavailable") from error
        try:
            if response.status != 200 or response.getheader("Content-Encoding", "identity").lower() != "identity":
                raise UpdaterV2Error("signed_release_https_response_invalid")
            yield response
        finally:
            response.close()
    finally:
        connection.close()


def _fetch_https(host: str, path: str, limit: int) -> bytes:
    with _https_response(host, path) as response:
        try:
            return response.read(limit + 1)
        except (OSError, http.client.HTTPException) as error:
            raise UpdaterV2Error("signed_release_https_unavailable") from error


@contextmanager
def open_signed_archive(release: VerifiedHaRelease) -> Iterator[http.client.HTTPResponse]:
    with open_release_archive(release.host, release.archive_path, release.admission.target_archive_size) as response:
        yield response


@contextmanager
def open_release_archive(host: str, path: str, size: int) -> Iterator[http.client.HTTPResponse]:
    with _https_response(host, path) as response:
        length = response.getheader("Content-Length")
        if length is not None and length != str(size):
            raise UpdaterV2Error("signed_release_archive_length_mismatch")
        try:
            yield response
        except http.client.HTTPException as error:
            raise UpdaterV2Error("signed_release_archive_transfer_failed") from error


def _distribution_policy(trust_policy: Path, *, private: bool) -> tuple[str, str, int, bytes]:
    policy = signed_object(read_local_release_input(trust_policy, limit=4096, private=private), TRUST_SCHEMA, {
        "base_url", "minimum_index_sequence", "public_key_der_base64",
    })
    base = policy["base_url"]
    if not isinstance(base, str) or re.fullmatch(r"https://[A-Za-z0-9.-]+(/[A-Za-z0-9_.\-/]+)?", base) is None:
        raise UpdaterV2Error("signed_release_origin_invalid")
    location = urlsplit(base)
    if _HOST.fullmatch(location.netloc) is None:
        raise UpdaterV2Error("signed_release_origin_invalid")
    prefix = location.path.rstrip("/")
    if prefix:
        relative_path(prefix[1:])
    minimum = policy["minimum_index_sequence"]
    if type(minimum) is not int or minimum <= 0:
        raise UpdaterV2Error("signed_release_sequence_policy_invalid")
    return location.netloc, prefix, minimum, trust_key(policy["public_key_der_base64"])


def fetch_component_release(
    trust_policy: Path, component: str, manifest_sha256: str,
) -> tuple[ComponentRelease, str, str, SignedMetadata, bytes]:
    host, prefix, minimum, key = _distribution_policy(trust_policy, private=True)
    index_path = f"{prefix}/index.json"
    raw = _fetch_https(host, index_path, INDEX_LIMIT)
    signature = _fetch_https(host, index_path + ".sig", 64)
    entries = component_index_entries(verify_component_index(raw, signature, key, minimum))
    entry = entries.get(manifest_sha256)
    if entry is None or entry["component"] != component:
        raise UpdaterV2Error("signed_release_approved_manifest_unavailable")
    manifest_path = f"{prefix}/{entry['release_path']}"
    metadata = SignedMetadata(
        raw, signature, _fetch_https(host, manifest_path, RELEASE_LIMIT),
        _fetch_https(host, manifest_path + ".sig", 64),
    )
    release = verify_component_release(
        metadata, key=key, minimum_sequence=minimum, updater_version=COMPONENT_CHECKER_VERSION,
        updater_capabilities=COMPONENT_CAPABILITIES,
    )
    if release.pin.manifest_sha256 != manifest_sha256:
        raise UpdaterV2Error("signed_release_index_manifest_binding_mismatch")
    compatibility = _fetch_https(host, manifest_path + ".compatibility.json", RELEASE_LIMIT)
    if not 0 < len(compatibility) <= RELEASE_LIMIT:
        raise UpdaterV2Error("signed_release_metadata_size_invalid")
    return release, host, f"{prefix}/{release.archive_path}", metadata, compatibility


def verify_signed_release(
    trust_policy: Path, *, fetch: Callable[[str, str, int], bytes] = _fetch_https,
) -> VerifiedHaRelease:
    host, prefix, minimum, key = _distribution_policy(trust_policy, private=False)

    def read_signed(name: str, limit: int) -> bytes:
        path = f"{prefix}/{relative_path(name)}"
        raw = fetch(host, path, limit)
        if not raw or len(raw) > limit:
            raise UpdaterV2Error("signed_release_metadata_size_invalid")
        verify_signed_bytes(key, raw, fetch(host, path + ".sig", 64), limit)
        return raw

    index_raw = read_signed("index.json", INDEX_LIMIT)
    index = signed_object(index_raw, INDEX_SCHEMA, {
        "sequence", "expires_at_unix", "release_id", "release_path", "release_sha256",
    })
    expiry = require_unexpired(index["expires_at_unix"])
    sequence = index["sequence"]
    if type(sequence) is not int or sequence < minimum:
        raise UpdaterV2Error("signed_release_index_sequence_too_old")
    release_id = require_sha256(index["release_id"])
    expected_digest = require_sha256(index["release_sha256"])
    manifest = read_signed(index["release_path"], RELEASE_LIMIT)
    if sha256_bytes(manifest) != expected_digest:
        raise UpdaterV2Error("signed_release_index_manifest_binding_mismatch")
    release = signed_object(manifest, DISTRIBUTION_SCHEMA, {
        "expires_at_unix", "predecessor", "target", "minimum_updater_version",
        "required_updater_capabilities", "ha_candidate", "archive_path", "predecessor_runtime_image_ids",
    })
    expiry = min(expiry, require_unexpired(release["expires_at_unix"]))
    try:
        if parse_semver(release["minimum_updater_version"]) > parse_semver(CHECKER_VERSION):
            raise UpdaterV2Error("signed_release_updater_version_insufficient")
    except StackReleaseError as error:
        raise UpdaterV2Error("signed_release_stack_contract_invalid") from error
    capabilities = release["required_updater_capabilities"]
    if (
        not isinstance(capabilities, list) or not all(isinstance(item, str) for item in capabilities)
        or set(capabilities) != CHECKER_CAPABILITIES or len(capabilities) != len(CHECKER_CAPABILITIES)
    ):
        raise UpdaterV2Error("signed_release_updater_capabilities_unsupported")
    plan = single_component_plan(release["predecessor"], release["target"], "homeassistant", release_id)
    if release["target"]["runtime_contract"]["image_binding_modes"]["homeassistant"] != "dynamic":
        raise UpdaterV2Error("signed_release_stack_scope_mismatch")
    predecessors = release["predecessor"]["components"]
    runtime_ids = release["predecessor_runtime_image_ids"]
    images = predecessor_images(release["predecessor"], runtime_ids)
    predecessor = predecessors["homeassistant"]
    target = release["target"]["components"]["homeassistant"]
    candidate = canonical(release["ha_candidate"])
    # The checker validates the signed declaration. Live materialization must prove the actual predecessor.
    admission = candidate_admission(candidate, {
        "image_ref": predecessor["image"], "image_id": runtime_ids["homeassistant"],
        "platform": predecessor["platform"],
    })
    if (
        admission.release_identity != release_id or admission.target_image_ref != target["image"]
        or target["identity"] != {"kind": "tar_sha256", "sha256": admission.target_archive_sha256}
    ):
        raise UpdaterV2Error("signed_release_candidate_binding_mismatch")
    if len(candidate) > 32768:
        raise UpdaterV2Error("signed_release_candidate_size_invalid")
    return VerifiedHaRelease(
        host=host, archive_path=f"{prefix}/{relative_path(release['archive_path'])}",
        index_sequence=sequence, index_sha256=sha256_bytes(index_raw), expires_at_unix=require_unexpired(expiry),
        manifest_sha256=expected_digest, predecessor_release_id=plan["from_release_id"],
        predecessor_images=images, approved_manifest=candidate, admission=admission,
    )


def check_signed_release(
    trust_policy: Path, *, fetch: Callable[[str, str, int], bytes] = _fetch_https,
) -> dict[str, object]:
    release = verify_signed_release(trust_policy, fetch=fetch)
    return {
        "status": "SIGNED_RELEASE_VERIFIED", "index_sequence": release.index_sequence,
        "release_id": release.admission.release_identity, "predecessor_release_id": release.predecessor_release_id,
        "signed_manifest_sha256": release.manifest_sha256,
        "approved_ha_manifest_sha256": sha256_bytes(release.approved_manifest),
        "archive_sha256": release.admission.target_archive_sha256,
        "archive_size_bytes": release.admission.target_archive_size,
    }
