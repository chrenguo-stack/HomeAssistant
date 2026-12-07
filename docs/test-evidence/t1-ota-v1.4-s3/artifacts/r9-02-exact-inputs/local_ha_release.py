"""Stage the re-encoded HA transport with an isolated test signature."""
from hashlib import file_digest
import io
import os
from pathlib import Path
from types import SimpleNamespace

from n3w_t1_core_stack_release import make_release, release_material
from n3w_t1_core_updater_ha_ipc import APPROVED_MANIFEST, IPC_SOCKET, LocalApprovedHaRelease, RELEASE_PIN
from n3w_t1_core_updater_ha_recovery import ImageRecoveryRecord
from n3w_t1_core_updater_v2_common import canonical, sha256_bytes
from n3w_t1_portable_image_identity import parse_verified_load_archive
from test_n3w_t1_core_updater_signed_release import signed_inputs, simulated_predecessor


def stage(deploy, signing, work, state, manifest_path, patch):
    archive = Path(os.environ["R902_REENCODED_HA_ARCHIVE"])
    with archive.open("rb") as stream:
        digest = file_digest(stream, "sha256").hexdigest()
    size = archive.stat().st_size
    assert digest == os.environ["R902_REENCODED_HA_SHA256"]

    root = work / "candidate-root"
    exports = root / IPC_SOCKET.parent.relative_to("/")
    exports.mkdir(mode=0o755, parents=True)
    exports.chmod(0o755)
    policy, index, release, sign = signed_inputs.__wrapped__(work)
    candidate = release["ha_candidate"]
    candidate["target_archive_size_bytes"] = size
    candidate["target"]["target_archive_sha256"] = digest
    stack = release_material(release["target"])
    stack["components"]["homeassistant"]["identity"]["sha256"] = digest
    release["target"] = make_release(stack)
    candidate["release_identity"] = index["release_id"] = release["target"]["release_id"]
    raw_release = canonical(release)
    index["release_sha256"] = sha256_bytes(raw_release)
    raw_index = canonical(index)

    prefix = "/ota/"
    archive_url = prefix + release["archive_path"]
    release_url = prefix + index["release_path"]
    metadata = {
        prefix + "index.json": raw_index,
        prefix + "index.json.sig": sign(raw_index),
        release_url: raw_release,
        release_url + ".sig": sign(raw_release),
    }

    def connect(host, *, timeout, context):
        assert host == "releases.example.test" and context.check_hostname
        path = None

        def request(method, requested_path, *, headers):
            assert method == "GET" and headers == {"Accept-Encoding": "identity"}
            nonlocal path
            path = requested_path

        def response():
            stream = archive.open("rb") if path == archive_url else io.BytesIO(metadata[path])
            return SimpleNamespace(
                status=200, read=stream.read, close=stream.close,
                getheader=lambda name, default=None: (
                    str(size) if name == "Content-Length" and path == archive_url else default
                ),
            )

        return SimpleNamespace(request=request, getresponse=response, close=lambda: None)

    _, current, runtime = simulated_predecessor(release)
    with patch.context() as local:
        local.setattr(signing.http.client, "HTTPSConnection", connect)
        outcome = deploy.materialize_signed_candidate(policy, root=root, runtime=runtime)
    assert outcome["status"] == "CANDIDATE_MATERIALIZED"
    staged = Path(outcome["target_source"])
    assert staged.parent == state and staged.stat().st_size == size
    manifest_path.write_bytes((exports / APPROVED_MANIFEST).read_bytes())
    manifest_path.chmod(0o644)
    resolver = LocalApprovedHaRelease(state / RELEASE_PIN, manifest_path, lambda: current, require_signed=True)
    with staged.open("rb") as stream:
        identity = parse_verified_load_archive(
            stream, archive_sha256=digest, archive_size_bytes=size, expected_tag=candidate["target"]["target_image_ref"],
        )
    assert identity.rootfs_diff_ids_sha256 == os.environ["R902_REENCODED_HA_ROOTFS_SHA256"]
    target_record = ImageRecoveryRecord(
        kind="target", image_ref=candidate["target"]["target_image_ref"],
        archive_sha256=digest, archive_size_bytes=size,
        portable_identity_sha256=sha256_bytes(canonical(identity.to_dict())), platform="linux/arm64",
        verified=True, fsynced=True,
    )
    return resolver, target_record
