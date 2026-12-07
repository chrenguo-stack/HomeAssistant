from __future__ import annotations

import gzip
import hashlib
import io
import json
import subprocess
import sys
import tarfile
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools"))
import n3w_t1_portable_image_identity as identity  # noqa: E402


def _sha(value: bytes) -> str:
    return hashlib.sha256(value).hexdigest()


def _tar_add(tar: tarfile.TarFile, name: str, data: bytes) -> None:
    info = tarfile.TarInfo(name)
    info.size = len(data)
    tar.addfile(info, io.BytesIO(data))


def _classic_archive(
    path: Path,
    *,
    tag: str = "local/manager:test",
    cmd: list[str] | None = None,
    raw_config: bytes | None = None,
    additional_tags: tuple[str, ...] = (),
) -> tuple[dict[str, object], bytes]:
    layer = b"classic-layer-content\n"
    diff_id = "sha256:" + _sha(layer)
    config_doc = {
        "architecture": "arm64",
        "os": "linux",
        "rootfs": {"type": "layers", "diff_ids": [diff_id]},
        "config": {
            "Entrypoint": ["greenhouse-manager"],
            "Cmd": cmd,
            "User": "greenhouse",
            "Env": ["A=1", "B=2"],
            "WorkingDir": "/app",
            "Labels": {"org.example.release": "r10"},
            "Healthcheck": None,
            "StopSignal": None,
            "Volumes": None,
            "ExposedPorts": None,
        },
    }
    config_bytes = raw_config or json.dumps(
        config_doc, sort_keys=True, separators=(",", ":")
    ).encode()
    config_name = _sha(config_bytes) + ".json"
    manifest = [{
        "Config": config_name,
        "RepoTags": [tag, *additional_tags],
        "Layers": ["layer/layer.tar"],
    }]
    with tarfile.open(path, "w") as tar:
        _tar_add(tar, config_name, config_bytes)
        _tar_add(
            tar,
            "manifest.json",
            json.dumps(manifest, sort_keys=True, separators=(",", ":")).encode(),
        )
        _tar_add(tar, "layer/layer.tar", layer)
    return config_doc, layer


def _runtime(config_doc: dict[str, object], *, runtime_id: str = "sha256:" + "f" * 64):
    return {
        "Id": runtime_id,
        "Architecture": config_doc["architecture"],
        "Os": config_doc["os"],
        "Config": config_doc["config"],
        "RootFS": {"Layers": config_doc["rootfs"]["diff_ids"]},
    }


def test_authenticated_load_rejects_a_second_repository_tag(tmp_path: Path) -> None:
    path = tmp_path / "predecessor.tar"
    tag = "local/n3w-homeassistant:predecessor"
    _classic_archive(path, tag=tag, additional_tags=("local/other:untouched",))
    normal = identity.parse_image_archive(path, expected_tag=tag)
    with path.open("rb") as source, pytest.raises(
        identity.PortableImageIdentityError, match="image_load_requires_exact_single_tag",
    ):
        identity.parse_verified_load_archive(
            source, archive_sha256=normal.archive_sha256,
            archive_size_bytes=normal.archive_size_bytes, expected_tag=tag,
        )


def _oci_archive(
    path: Path,
    *,
    duplicate_platform: bool = False,
    omit_platform: bool = False,
    descriptor_architecture: str = "arm64",
    descriptor_variant: str | None = None,
    docker_tag: str | None = None,
) -> dict[str, object]:
    uncompressed_layer = b"uncompressed-rootfs"
    layer = gzip.compress(uncompressed_layer, mtime=0)
    diff = "sha256:" + _sha(uncompressed_layer)
    config = {
        "architecture": "arm64",
        "os": "linux",
        "rootfs": {"type": "layers", "diff_ids": [diff]},
        "config": {
            "Entrypoint": ["greenhouse-manager"],
            "Cmd": None,
            "User": "greenhouse",
            "Env": ["A=1"],
            "WorkingDir": "/app",
            "Labels": {"org.example.release": "r10"},
            "Healthcheck": None,
            "StopSignal": None,
            "Volumes": None,
            "ExposedPorts": None,
        },
    }
    config_bytes = json.dumps(config, sort_keys=True, separators=(",", ":")).encode()
    config_digest = "sha256:" + _sha(config_bytes)
    layer_digest = "sha256:" + _sha(layer)
    manifest = {
        "schemaVersion": 2,
        "mediaType": "application/vnd.oci.image.manifest.v1+json",
        "config": {
            "mediaType": "application/vnd.oci.image.config.v1+json",
            "digest": config_digest,
            "size": len(config_bytes),
        },
        "layers": [{
            "mediaType": "application/vnd.oci.image.layer.v1.tar+gzip",
            "digest": layer_digest,
            "size": len(layer),
        }],
    }
    manifest_bytes = json.dumps(
        manifest, sort_keys=True, separators=(",", ":")
    ).encode()
    manifest_digest = "sha256:" + _sha(manifest_bytes)
    descriptor = {
        "mediaType": "application/vnd.oci.image.manifest.v1+json",
        "digest": manifest_digest,
        "size": len(manifest_bytes),
    }
    if not omit_platform:
        platform = {
            "os": "linux",
            "architecture": descriptor_architecture,
        }
        if descriptor_variant is not None:
            platform["variant"] = descriptor_variant
        descriptor["platform"] = platform
    manifests = [descriptor, dict(descriptor)] if duplicate_platform else [descriptor]
    index = {
        "schemaVersion": 2,
        "manifests": manifests,
    }
    with tarfile.open(path, "w") as tar:
        _tar_add(tar, "oci-layout", b'{"imageLayoutVersion":"1.0.0"}')
        _tar_add(
            tar,
            "index.json",
            json.dumps(index, sort_keys=True, separators=(",", ":")).encode(),
        )
        _tar_add(tar, "blobs/sha256/" + config_digest.split(":", 1)[1], config_bytes)
        _tar_add(tar, "blobs/sha256/" + manifest_digest.split(":", 1)[1], manifest_bytes)
        _tar_add(tar, "blobs/sha256/" + layer_digest.split(":", 1)[1], layer)
        if docker_tag is not None:
            docker_manifest = [{
                "Config": "blobs/sha256/" + config_digest.split(":", 1)[1],
                "Layers": ["blobs/sha256/" + layer_digest.split(":", 1)[1]],
                "RepoTags": [docker_tag],
            }]
            _tar_add(tar, "manifest.json", json.dumps(docker_manifest).encode())
    return config


def test_classic_archive_accepts_different_host_local_dot_id(tmp_path: Path) -> None:
    archive = tmp_path / "image.tar"
    config, _ = _classic_archive(archive)
    parsed = identity.parse_image_archive(archive, expected_tag="local/manager:test")

    assert parsed.representation == "docker-save"
    assert parsed.config_digest.startswith("sha256:")
    assert parsed.manifest_digest is None

    verdict = identity.verify_runtime_document(
        parsed,
        _runtime(config, runtime_id="sha256:" + "9" * 64),
    )
    assert verdict.status == "VERIFIED"
    assert verdict.reason == "portable_identity_match"
    assert verdict.runtime_image_id == "sha256:" + "9" * 64


def test_runtime_same_rootfs_but_changed_cmd_is_mismatch(tmp_path: Path) -> None:
    archive = tmp_path / "image.tar"
    config, _ = _classic_archive(archive, cmd=["serve"])
    parsed = identity.parse_image_archive(archive)
    runtime = _runtime(config)
    runtime["Config"] = dict(runtime["Config"])
    runtime["Config"]["Cmd"] = ["other"]

    verdict = identity.verify_runtime_document(parsed, runtime)
    assert verdict.status == "MISMATCH"
    assert verdict.reason == "config_semantics_mismatch"


def test_runtime_rootfs_drift_is_mismatch(tmp_path: Path) -> None:
    archive = tmp_path / "image.tar"
    config, _ = _classic_archive(archive)
    parsed = identity.parse_image_archive(archive)
    runtime = _runtime(config)
    runtime["RootFS"] = {"Layers": ["sha256:" + "0" * 64]}

    verdict = identity.verify_runtime_document(parsed, runtime)
    assert verdict.status == "MISMATCH"
    assert verdict.reason == "rootfs_diff_ids_mismatch"


def test_archive_sha_and_size_binding_are_enforced(tmp_path: Path) -> None:
    archive = tmp_path / "image.tar"
    _classic_archive(archive)
    with pytest.raises(identity.PortableImageIdentityError, match="archive_sha256_mismatch"):
        identity.parse_image_archive(archive, expected_archive_sha256="0" * 64)
    with pytest.raises(identity.PortableImageIdentityError, match="archive_size_mismatch"):
        identity.parse_image_archive(
            archive,
            expected_archive_size_bytes=archive.stat().st_size + 1,
        )


def test_classic_layer_diff_id_is_verified(tmp_path: Path) -> None:
    archive = tmp_path / "image.tar"
    config, _ = _classic_archive(archive)
    config["rootfs"]["diff_ids"] = ["sha256:" + "0" * 64]
    config_bytes = json.dumps(config, sort_keys=True, separators=(",", ":")).encode()
    config_name = _sha(config_bytes) + ".json"
    manifest = [{"Config": config_name, "RepoTags": [], "Layers": ["layer.tar"]}]
    with tarfile.open(archive, "w") as tar:
        _tar_add(tar, config_name, config_bytes)
        _tar_add(tar, "manifest.json", json.dumps(manifest).encode())
        _tar_add(tar, "layer.tar", b"real-layer")
    with pytest.raises(identity.PortableImageIdentityError, match="docker_layer_diff_id_mismatch"):
        identity.parse_image_archive(archive)


def test_rollback_budget_uses_the_expanded_oci_layer(tmp_path: Path) -> None:
    path = tmp_path / "predecessor.tar"
    tag = "local/n3w-homeassistant:predecessor"
    _oci_archive(path, docker_tag=tag)
    expected = identity.parse_image_archive(path, expected_tag=tag)
    sizes: list[int] = []
    with path.open("rb") as source:
        actual = identity.parse_verified_load_archive(
            source, archive_sha256=expected.archive_sha256, archive_size_bytes=expected.archive_size_bytes,
            expected_tag=tag, unpacked_sizes=sizes,
        )
    assert actual.to_dict() == expected.to_dict()
    assert sizes == [len(b"uncompressed-rootfs")]


def test_oci_graph_and_platform_are_verified(tmp_path: Path) -> None:
    archive = tmp_path / "oci.tar"
    config = _oci_archive(archive)
    parsed = identity.parse_image_archive(archive)

    assert parsed.representation == "oci-layout"
    assert parsed.manifest_digest is not None
    assert parsed.index_digest is not None
    assert identity.verify_runtime_document(parsed, _runtime(config)).status == "VERIFIED"


def test_oci_single_manifest_without_descriptor_platform_uses_config(
    tmp_path: Path,
) -> None:
    archive = tmp_path / "oci-no-platform.tar"
    config = _oci_archive(archive, omit_platform=True)

    parsed = identity.parse_image_archive(archive)

    assert parsed.representation == "oci-layout"
    assert parsed.os == "linux"
    assert parsed.architecture == "arm64"
    assert identity.verify_runtime_document(parsed, _runtime(config)).status == "VERIFIED"


def test_oci_arm64_v8_descriptor_matches_unspecified_expected_variant(
    tmp_path: Path,
) -> None:
    archive = tmp_path / "oci-arm64-v8.tar"
    config = _oci_archive(archive, descriptor_variant="v8")

    parsed = identity.parse_image_archive(archive)

    assert parsed.architecture == "arm64"
    assert identity.verify_runtime_document(parsed, _runtime(config)).status == "VERIFIED"


def test_oci_wrong_explicit_architecture_stops(tmp_path: Path) -> None:
    archive = tmp_path / "oci-wrong-platform.tar"
    _oci_archive(archive, descriptor_architecture="amd64")

    with pytest.raises(
        identity.PortableImageIdentityError,
        match="oci_platform_ambiguous",
    ):
        identity.parse_image_archive(archive)


def test_oci_ambiguous_platform_stops(tmp_path: Path) -> None:
    archive = tmp_path / "oci.tar"
    _oci_archive(archive, duplicate_platform=True)
    with pytest.raises(identity.PortableImageIdentityError, match="oci_platform_ambiguous"):
        identity.parse_image_archive(archive)


def test_duplicate_tar_member_is_rejected(tmp_path: Path) -> None:
    archive = tmp_path / "dup.tar"
    with tarfile.open(archive, "w") as tar:
        _tar_add(tar, "manifest.json", b"[]")
        _tar_add(tar, "manifest.json", b"[]")
    with pytest.raises(identity.PortableImageIdentityError, match="archive_duplicate_member"):
        identity.parse_image_archive(archive)


def test_path_traversal_member_is_rejected(tmp_path: Path) -> None:
    archive = tmp_path / "bad.tar"
    with tarfile.open(archive, "w") as tar:
        _tar_add(tar, "../manifest.json", b"[]")
    with pytest.raises(identity.PortableImageIdentityError, match="archive_path_traversal"):
        identity.parse_image_archive(archive)


def test_symlink_member_is_rejected(tmp_path: Path) -> None:
    archive = tmp_path / "bad-link.tar"
    with tarfile.open(archive, "w") as tar:
        info = tarfile.TarInfo("manifest.json")
        info.type = tarfile.SYMTYPE
        info.linkname = "elsewhere"
        tar.addfile(info)
    with pytest.raises(identity.PortableImageIdentityError, match="archive_link_member_forbidden"):
        identity.parse_image_archive(archive)


def test_duplicate_json_key_is_rejected(tmp_path: Path) -> None:
    archive = tmp_path / "dup-json.tar"
    layer = b"x"
    diff = "sha256:" + _sha(layer)
    raw = (
        '{"architecture":"arm64","os":"linux","rootfs":{"type":"layers","diff_ids":["'
        + diff
        + '"]},"config":{"Cmd":["a"],"Cmd":["b"]}}'
    ).encode()
    config_name = _sha(raw) + ".json"
    manifest = [{"Config": config_name, "RepoTags": [], "Layers": ["layer.tar"]}]
    with tarfile.open(archive, "w") as tar:
        _tar_add(tar, config_name, raw)
        _tar_add(tar, "manifest.json", json.dumps(manifest).encode())
        _tar_add(tar, "layer.tar", layer)
    with pytest.raises(identity.PortableImageIdentityError, match="duplicate_json_key"):
        identity.parse_image_archive(archive)


@pytest.mark.parametrize(
    ("stderr", "status", "reason"),
    [
        (b"Error: No such image", "NOT_FOUND", "image_not_found"),
        (b"permission denied", "PERMISSION_DENIED", "docker_permission_denied"),
        (b"Cannot connect to the Docker daemon", "DAEMON_UNAVAILABLE", "docker_daemon_unavailable"),
    ],
)
def test_docker_observation_distinguishes_failure_classes(
    stderr: bytes,
    status: str,
    reason: str,
) -> None:
    def runner(*_args, **_kwargs):
        return subprocess.CompletedProcess([], 1, b"", stderr)

    observed = identity.observe_docker_image("local/manager:test", runner=runner)
    assert observed.status == status
    assert observed.reason == reason


def test_malformed_docker_inspect_is_unsupported() -> None:
    def runner(*_args, **_kwargs):
        return subprocess.CompletedProcess([], 0, b"not-json", b"")

    observed = identity.observe_docker_image("local/manager:test", runner=runner)
    assert observed.status == "MALFORMED_RESPONSE"
    assert observed.reason == "docker_inspect_malformed"


def test_runtime_known_docker_default_representations_are_normalized(
    tmp_path: Path,
) -> None:
    archive = tmp_path / "image.tar"
    config, _ = _classic_archive(archive)
    parsed = identity.parse_image_archive(archive)
    runtime = _runtime(config)
    runtime["Config"] = dict(runtime["Config"])
    runtime["Config"].update({
        "Entrypoint": runtime["Config"].get("Entrypoint"),
        "Cmd": [],
        "Env": runtime["Config"].get("Env"),
        "User": runtime["Config"].get("User"),
        "WorkingDir": runtime["Config"].get("WorkingDir"),
        "Labels": runtime["Config"].get("Labels"),
        "Healthcheck": {},
        "StopSignal": "",
        "Volumes": {},
        "ExposedPorts": {},
    })
    assert identity.verify_runtime_document(parsed, runtime).status == "VERIFIED"


def test_classic_config_filename_must_bind_content_digest(tmp_path: Path) -> None:
    archive = tmp_path / "image.tar"
    layer = b"layer"
    diff = "sha256:" + _sha(layer)
    config = {
        "architecture": "arm64",
        "os": "linux",
        "rootfs": {"type": "layers", "diff_ids": [diff]},
        "config": {},
    }
    config_bytes = json.dumps(config, sort_keys=True, separators=(",", ":")).encode()
    manifest = [{"Config": "wrong.json", "RepoTags": [], "Layers": ["layer.tar"]}]
    with tarfile.open(archive, "w") as tar:
        _tar_add(tar, "wrong.json", config_bytes)
        _tar_add(tar, "manifest.json", json.dumps(manifest).encode())
        _tar_add(tar, "layer.tar", layer)
    with pytest.raises(
        identity.PortableImageIdentityError,
        match="docker_config_digest_binding_mismatch",
    ):
        identity.parse_image_archive(archive)


def test_nul_archive_member_name_is_rejected() -> None:
    with pytest.raises(
        identity.PortableImageIdentityError,
        match="archive_member_name_invalid",
    ):
        identity._safe_name("bad\x00name")


def test_verifier_maps_observation_failure_classes_without_false_not_found(
    tmp_path: Path,
) -> None:
    archive = tmp_path / "image.tar"
    config, _ = _classic_archive(archive)
    parsed = identity.parse_image_archive(archive)

    def missing(*_args, **_kwargs):
        return subprocess.CompletedProcess([], 1, b"", b"Error: No such image")

    def daemon(*_args, **_kwargs):
        return subprocess.CompletedProcess(
            [],
            1,
            b"",
            b"Cannot connect to the Docker daemon",
        )

    assert identity.verify_docker_image(
        parsed, "local/manager:test", runner=missing
    ).status == "MISMATCH"
    assert identity.verify_docker_image(
        parsed, "local/manager:test", runner=daemon
    ).status == "UNAVAILABLE"


def test_runtime_malformed_shape_is_unsupported_representation(
    tmp_path: Path,
) -> None:
    archive = tmp_path / "image.tar"
    _classic_archive(archive)
    parsed = identity.parse_image_archive(archive)
    verdict = identity.verify_runtime_document(parsed, {"Id": "sha256:" + "1" * 64})
    assert verdict.status == "UNSUPPORTED_REPRESENTATION"


def test_archive_size_limit_is_enforced_before_hashing(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    archive = tmp_path / "image.tar"
    _classic_archive(archive)
    monkeypatch.setattr(identity, "MAX_ARCHIVE_BYTES", archive.stat().st_size - 1)
    with pytest.raises(
        identity.PortableImageIdentityError,
        match="archive_size_limit_exceeded",
    ):
        identity.parse_image_archive(archive)


def test_tar_member_limit_is_enforced(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    archive = tmp_path / "image.tar"
    _classic_archive(archive)
    monkeypatch.setattr(identity, "MAX_TAR_MEMBERS", 1)
    with pytest.raises(
        identity.PortableImageIdentityError,
        match="archive_member_limit_exceeded",
    ):
        identity.parse_image_archive(archive)


def test_identity_record_rejects_non_string_diff_id() -> None:
    value = {
        "schema": identity.SCHEMA,
        "representation": "docker-save",
        "archive_sha256": "1" * 64,
        "archive_size_bytes": 1,
        "os": "linux",
        "architecture": "arm64",
        "variant": None,
        "config_digest": "sha256:" + "2" * 64,
        "manifest_digest": None,
        "index_digest": None,
        "config_semantics_sha256": "3" * 64,
        "rootfs_diff_ids": [123],
        "rootfs_diff_ids_sha256": "4" * 64,
    }
    with pytest.raises(
        identity.PortableImageIdentityError,
        match="identity_rootfs_invalid",
    ):
        identity.identity_from_dict(value)


@pytest.mark.parametrize("invalid_size", [True, -1, 0, "1"])
def test_expected_archive_size_type_is_strict(
    tmp_path: Path,
    invalid_size,
) -> None:
    archive = tmp_path / "image.tar"
    _classic_archive(archive)
    with pytest.raises(
        identity.PortableImageIdentityError,
        match="archive_expected_size_invalid",
    ):
        identity.parse_image_archive(
            archive,
            expected_archive_size_bytes=invalid_size,
        )


def test_oci_layer_content_must_match_config_diff_id(tmp_path: Path) -> None:
    archive = tmp_path / "oci-wrong-diff.tar"
    _oci_archive(archive)
    with tarfile.open(archive, "r") as source:
        members = {}
        for member in source:
            if member.isfile():
                stream = source.extractfile(member)
                assert stream is not None
                members[member.name] = stream.read()
    config_name = next(
        name
        for name in members
        if name.startswith("blobs/sha256/")
        and b'"rootfs"' in members[name]
    )
    config = json.loads(members[config_name])
    config["rootfs"]["diff_ids"] = ["sha256:" + "0" * 64]
    config_bytes = json.dumps(config, sort_keys=True, separators=(",", ":")).encode()
    config_digest = "sha256:" + _sha(config_bytes)

    index = json.loads(members["index.json"])
    manifest_path = "blobs/sha256/" + index["manifests"][0]["digest"].split(":", 1)[1]
    manifest = json.loads(members[manifest_path])
    manifest["config"]["digest"] = config_digest
    manifest["config"]["size"] = len(config_bytes)
    manifest_bytes = json.dumps(manifest, sort_keys=True, separators=(",", ":")).encode()
    manifest_digest = "sha256:" + _sha(manifest_bytes)
    index["manifests"][0]["digest"] = manifest_digest
    index["manifests"][0]["size"] = len(manifest_bytes)

    layer_descriptor = manifest["layers"][0]
    layer_path = "blobs/sha256/" + layer_descriptor["digest"].split(":", 1)[1]
    with tarfile.open(archive, "w") as target:
        _tar_add(target, "oci-layout", members["oci-layout"])
        _tar_add(
            target,
            "index.json",
            json.dumps(index, sort_keys=True, separators=(",", ":")).encode(),
        )
        _tar_add(target, "blobs/sha256/" + config_digest.split(":", 1)[1], config_bytes)
        _tar_add(target, "blobs/sha256/" + manifest_digest.split(":", 1)[1], manifest_bytes)
        _tar_add(target, layer_path, members[layer_path])
    with pytest.raises(
        identity.PortableImageIdentityError,
        match="oci_layer_diff_id_mismatch",
    ):
        identity.parse_image_archive(archive)


def test_oci_invalid_gzip_layer_fails_closed(tmp_path: Path) -> None:
    archive = tmp_path / "oci-bad-gzip.tar"
    config = _oci_archive(archive)
    bad_layer = b"not-a-gzip-stream"
    config_bytes = json.dumps(config, sort_keys=True, separators=(",", ":")).encode()
    config_digest = "sha256:" + _sha(config_bytes)
    layer_digest = "sha256:" + _sha(bad_layer)
    manifest = {
        "schemaVersion": 2,
        "mediaType": "application/vnd.oci.image.manifest.v1+json",
        "config": {
            "mediaType": "application/vnd.oci.image.config.v1+json",
            "digest": config_digest,
            "size": len(config_bytes),
        },
        "layers": [{
            "mediaType": "application/vnd.oci.image.layer.v1.tar+gzip",
            "digest": layer_digest,
            "size": len(bad_layer),
        }],
    }
    manifest_bytes = json.dumps(manifest, sort_keys=True, separators=(",", ":")).encode()
    manifest_digest = "sha256:" + _sha(manifest_bytes)
    index = {
        "schemaVersion": 2,
        "manifests": [{
            "mediaType": "application/vnd.oci.image.manifest.v1+json",
            "digest": manifest_digest,
            "size": len(manifest_bytes),
            "platform": {"os": "linux", "architecture": "arm64"},
        }],
    }
    with tarfile.open(archive, "w") as tar:
        _tar_add(tar, "oci-layout", b'{"imageLayoutVersion":"1.0.0"}')
        _tar_add(tar, "index.json", json.dumps(index, sort_keys=True, separators=(",", ":")).encode())
        _tar_add(tar, "blobs/sha256/" + config_digest.split(":", 1)[1], config_bytes)
        _tar_add(tar, "blobs/sha256/" + manifest_digest.split(":", 1)[1], manifest_bytes)
        _tar_add(tar, "blobs/sha256/" + layer_digest.split(":", 1)[1], bad_layer)
    with pytest.raises(
        identity.PortableImageIdentityError,
        match="oci_layer_compression_invalid",
    ):
        identity.parse_image_archive(archive)


def test_oci_unsupported_layer_media_type_fails_closed(tmp_path: Path) -> None:
    archive = tmp_path / "oci-unsupported-layer.tar"
    uncompressed = b"layer"
    config = {
        "architecture": "arm64",
        "os": "linux",
        "rootfs": {
            "type": "layers",
            "diff_ids": ["sha256:" + _sha(uncompressed)],
        },
        "config": {},
    }
    config_bytes = json.dumps(config, sort_keys=True, separators=(",", ":")).encode()
    config_digest = "sha256:" + _sha(config_bytes)
    layer_digest = "sha256:" + _sha(uncompressed)
    manifest = {
        "schemaVersion": 2,
        "mediaType": "application/vnd.oci.image.manifest.v1+json",
        "config": {
            "mediaType": "application/vnd.oci.image.config.v1+json",
            "digest": config_digest,
            "size": len(config_bytes),
        },
        "layers": [{
            "mediaType": "application/example.unsupported",
            "digest": layer_digest,
            "size": len(uncompressed),
        }],
    }
    manifest_bytes = json.dumps(manifest, sort_keys=True, separators=(",", ":")).encode()
    manifest_digest = "sha256:" + _sha(manifest_bytes)
    index = {
        "schemaVersion": 2,
        "manifests": [{
            "mediaType": "application/vnd.oci.image.manifest.v1+json",
            "digest": manifest_digest,
            "size": len(manifest_bytes),
            "platform": {"os": "linux", "architecture": "arm64"},
        }],
    }
    with tarfile.open(archive, "w") as tar:
        _tar_add(tar, "oci-layout", b'{"imageLayoutVersion":"1.0.0"}')
        _tar_add(tar, "index.json", json.dumps(index, sort_keys=True, separators=(",", ":")).encode())
        _tar_add(tar, "blobs/sha256/" + config_digest.split(":", 1)[1], config_bytes)
        _tar_add(tar, "blobs/sha256/" + manifest_digest.split(":", 1)[1], manifest_bytes)
        _tar_add(tar, "blobs/sha256/" + layer_digest.split(":", 1)[1], uncompressed)
    with pytest.raises(
        identity.UnsupportedImageArchive,
        match="oci_layer_media_type_unsupported",
    ):
        identity.parse_image_archive(archive)


def test_identity_document_representation_descriptor_invariants(tmp_path: Path) -> None:
    archive = tmp_path / "classic.tar"
    _classic_archive(archive)
    classic = identity.parse_image_archive(archive).to_dict()
    classic["manifest_digest"] = "sha256:" + "1" * 64
    with pytest.raises(
        identity.PortableImageIdentityError,
        match="identity_docker_descriptor_digest_invalid",
    ):
        identity.identity_from_dict(classic)

    oci_archive = tmp_path / "oci.tar"
    _oci_archive(oci_archive)
    oci = identity.parse_image_archive(oci_archive).to_dict()
    oci["index_digest"] = None
    with pytest.raises(
        identity.PortableImageIdentityError,
        match="identity_oci_descriptor_digest_missing",
    ):
        identity.identity_from_dict(oci)


def test_oci_uncompressed_layer_resource_limit_fails_closed(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    archive = tmp_path / "oci-limit.tar"
    _oci_archive(archive)
    monkeypatch.setattr(identity, "MAX_LAYER_UNCOMPRESSED_BYTES", 4)
    with pytest.raises(
        identity.PortableImageIdentityError,
        match="oci_layer_uncompressed_size_limit_exceeded",
    ):
        identity.parse_image_archive(archive)


class _CountingArchiveStream(io.RawIOBase):
    """Track total bytes read and backward seeks against a seekable archive."""

    def __init__(self, data: bytes) -> None:
        self._data = data
        self._pos = 0
        self.total_bytes_read = 0
        self.backward_seeks = 0

    def readable(self) -> bool:
        return True

    def seekable(self) -> bool:
        return True

    def tell(self) -> int:
        return self._pos

    def seek(self, offset: int, whence: int = io.SEEK_SET) -> int:
        if whence == io.SEEK_CUR:
            target = self._pos + offset
        elif whence == io.SEEK_END:
            target = len(self._data) + offset
        elif whence == io.SEEK_SET:
            target = offset
        else:
            raise ValueError("invalid whence")
        if target < 0:
            raise ValueError("negative seek")
        if target < self._pos:
            self.backward_seeks += 1
        self._pos = target
        return self._pos

    def readinto(self, buffer: bytearray | memoryview) -> int:
        end = min(len(self._data), self._pos + len(buffer))
        count = end - self._pos
        if count <= 0:
            return 0
        buffer[:count] = self._data[self._pos:end]
        self._pos = end
        self.total_bytes_read += count
        return count


def _multi_layer_oci_tar_gz(
    path: Path,
    *,
    docker_tag: str = "local/n3w-homeassistant:2026.10.4-test",
    concatenated_gzip_layer: bool = False,
    trailing_garbage_on_gzip_layer: bool = False,
    truncate_gzip_layer: bool = False,
) -> tuple[dict[str, object], list[int]]:
    raw_layers = [
        (b"layer-0-uncompressed-" * 512, "application/vnd.oci.image.layer.v1.tar"),
        (b"layer-1-gzipped-part-a-" * 512, "application/vnd.oci.image.layer.v1.tar+gzip"),
        (b"layer-2-gzipped-part-b-" * 512, "application/vnd.oci.image.layer.v1.tar+gzip"),
        (b"layer-3-uncompressed-" * 512, "application/vnd.oci.image.layer.v1.tar"),
    ]
    diff_ids: list[str] = []
    unpacked_expected: list[int] = []
    blobs: list[tuple[str, bytes]] = []
    layer_descriptors: list[dict[str, object]] = []
    for idx, (uncompressed, media_type) in enumerate(raw_layers):
        diff_ids.append("sha256:" + _sha(uncompressed))
        unpacked_expected.append(len(uncompressed))
        if media_type.endswith("+gzip"):
            if concatenated_gzip_layer and idx == 1:
                mid = len(uncompressed) // 2
                blob = gzip.compress(uncompressed[:mid], mtime=0) + gzip.compress(
                    uncompressed[mid:], mtime=0
                )
            else:
                blob = gzip.compress(uncompressed, mtime=0)
            if trailing_garbage_on_gzip_layer and idx == 1:
                blob = blob + b"not-gzip-trailing-garbage"
            if truncate_gzip_layer and idx == 1:
                blob = blob[:-10]
        else:
            blob = uncompressed
        digest = "sha256:" + _sha(blob)
        blobs.append(("blobs/sha256/" + digest.split(":", 1)[1], blob))
        layer_descriptors.append({
            "mediaType": media_type,
            "digest": digest,
            "size": len(blob),
        })

    config = {
        "architecture": "arm64",
        "os": "linux",
        "rootfs": {"type": "layers", "diff_ids": diff_ids},
        "config": {
            "Entrypoint": ["homeassistant"],
            "Cmd": None,
            "User": "root",
            "Env": ["TZ=UTC"],
            "WorkingDir": "/config",
            "Labels": {"org.example.release": "2026.10.4"},
            "Healthcheck": None,
            "StopSignal": None,
            "Volumes": None,
            "ExposedPorts": None,
        },
    }
    config_bytes = json.dumps(config, sort_keys=True, separators=(",", ":")).encode()
    config_digest = "sha256:" + _sha(config_bytes)
    manifest = {
        "schemaVersion": 2,
        "mediaType": "application/vnd.oci.image.manifest.v1+json",
        "config": {
            "mediaType": "application/vnd.oci.image.config.v1+json",
            "digest": config_digest,
            "size": len(config_bytes),
        },
        "layers": layer_descriptors,
    }
    manifest_bytes = json.dumps(manifest, sort_keys=True, separators=(",", ":")).encode()
    manifest_digest = "sha256:" + _sha(manifest_bytes)
    index = {
        "schemaVersion": 2,
        "manifests": [{
            "mediaType": "application/vnd.oci.image.manifest.v1+json",
            "digest": manifest_digest,
            "size": len(manifest_bytes),
            "platform": {"os": "linux", "architecture": "arm64"},
            "annotations": {
                "io.containerd.image.name": docker_tag,
                "org.opencontainers.image.ref.name": docker_tag,
            },
        }],
    }
    docker_manifest = [{
        "Config": "blobs/sha256/" + config_digest.split(":", 1)[1],
        "Layers": [name for name, _ in blobs],
        "RepoTags": [docker_tag],
    }]
    with tarfile.open(path, "w:gz") as tar:
        # Place layers in reverse order before manifests/index to exercise non-sequential order.
        for name, blob in reversed(blobs):
            _tar_add(tar, name, blob)
        _tar_add(tar, "blobs/sha256/" + config_digest.split(":", 1)[1], config_bytes)
        _tar_add(tar, "blobs/sha256/" + manifest_digest.split(":", 1)[1], manifest_bytes)
        _tar_add(tar, "oci-layout", b'{"imageLayoutVersion":"1.0.0"}')
        _tar_add(tar, "index.json", json.dumps(index, sort_keys=True, separators=(",", ":")).encode())
        _tar_add(tar, "manifest.json", json.dumps(docker_manifest).encode())
    return config, unpacked_expected


def test_parse_verified_load_archive_gzip_oci_multi_layer_reads_single_pass_without_rewind(
    tmp_path: Path,
) -> None:
    archive = tmp_path / "target-oci.tar.gz"
    tag = "local/n3w-homeassistant:2026.10.4-test"
    _, expected_sizes = _multi_layer_oci_tar_gz(archive, docker_tag=tag)
    raw = archive.read_bytes()
    archive_sha = _sha(raw)
    counter = _CountingArchiveStream(raw)
    sizes: list[int] = []
    with io.BufferedReader(counter) as source:
        parsed = identity.parse_verified_load_archive(
            source,
            archive_sha256=archive_sha,
            archive_size_bytes=len(raw),
            expected_tag=tag,
            unpacked_sizes=sizes,
        )
    reference = identity.parse_image_archive(archive, expected_tag=tag)
    assert parsed == reference
    assert sizes == expected_sizes
    assert counter.backward_seeks == 0
    assert counter.total_bytes_read <= len(raw)


def test_parse_verified_load_archive_gzip_docker_save_reads_single_pass_without_rewind(
    tmp_path: Path,
) -> None:
    archive = tmp_path / "target-docker-save.tar.gz"
    tag = "local/n3w-homeassistant:2026.10.4-classic"
    layers = [b"classic-layer-a-" * 512, b"classic-layer-b-" * 512, b"classic-layer-c-" * 512]
    config_doc = {
        "architecture": "arm64",
        "os": "linux",
        "rootfs": {"type": "layers", "diff_ids": ["sha256:" + _sha(data) for data in layers]},
        "config": {
            "Entrypoint": ["homeassistant"],
            "Cmd": None,
            "User": "root",
            "Env": ["A=1"],
            "WorkingDir": "/config",
            "Labels": None,
            "Healthcheck": None,
            "StopSignal": None,
            "Volumes": None,
            "ExposedPorts": None,
        },
    }
    config_bytes = json.dumps(config_doc, sort_keys=True, separators=(",", ":")).encode()
    config_name = _sha(config_bytes) + ".json"
    layer_names = [f"layer-{idx}/layer.tar" for idx in range(len(layers))]
    manifest = [{"Config": config_name, "RepoTags": [tag], "Layers": layer_names}]
    with tarfile.open(archive, "w:gz") as tar:
        for name, data in reversed(list(zip(layer_names, layers))):
            _tar_add(tar, name, data)
        _tar_add(tar, config_name, config_bytes)
        _tar_add(tar, "manifest.json", json.dumps(manifest, sort_keys=True, separators=(",", ":")).encode())

    raw = archive.read_bytes()
    counter = _CountingArchiveStream(raw)
    sizes: list[int] = []
    with io.BufferedReader(counter) as source:
        parsed = identity.parse_verified_load_archive(
            source,
            archive_sha256=_sha(raw),
            archive_size_bytes=len(raw),
            expected_tag=tag,
            unpacked_sizes=sizes,
        )
    assert parsed.representation == "docker-save"
    assert sizes == [len(data) for data in layers]
    assert counter.backward_seeks == 0
    assert counter.total_bytes_read <= len(raw)


def test_oci_gzip_layer_edge_cases_concatenated_truncated_and_trailing_garbage(
    tmp_path: Path,
) -> None:
    concat_path = tmp_path / "oci-concat-gzip.tar.gz"
    _, expected_sizes = _multi_layer_oci_tar_gz(concat_path, concatenated_gzip_layer=True)
    raw = concat_path.read_bytes()
    sizes: list[int] = []
    with io.BufferedReader(_CountingArchiveStream(raw)) as source:
        parsed = identity.parse_verified_load_archive(
            source,
            archive_sha256=_sha(raw),
            archive_size_bytes=len(raw),
            expected_tag="local/n3w-homeassistant:2026.10.4-test",
            unpacked_sizes=sizes,
        )
    assert parsed.representation == "oci-layout"
    assert sizes == expected_sizes

    truncated_path = tmp_path / "oci-truncated-gzip.tar.gz"
    _multi_layer_oci_tar_gz(truncated_path, truncate_gzip_layer=True)
    with pytest.raises(identity.PortableImageIdentityError, match="oci_layer_compression_invalid"):
        identity.parse_image_archive(truncated_path)

    garbage_path = tmp_path / "oci-garbage-gzip.tar.gz"
    _multi_layer_oci_tar_gz(garbage_path, trailing_garbage_on_gzip_layer=True)
    with pytest.raises(identity.PortableImageIdentityError, match="oci_layer_compression_invalid"):
        identity.parse_image_archive(garbage_path)

