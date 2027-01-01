#!/usr/bin/env python3
from __future__ import annotations

import hashlib
import json
import re
import subprocess
import tarfile
import zlib
from dataclasses import asdict, dataclass
from pathlib import Path, PurePosixPath
from typing import Any, BinaryIO, Callable, Iterable, Sequence

SCHEMA = "gh.n3w-t1-portable-image-identity/1"
VERDICT_SCHEMA = "gh.n3w-t1-portable-image-verdict/1"
SHA256 = re.compile(r"^[0-9a-f]{64}$")
DIGEST = re.compile(r"^sha256:([0-9a-f]{64})$")
MAX_JSON_BYTES = 16 * 1024 * 1024
MAX_TOTAL_BUFFERED_METADATA_BYTES = 32 * 1024 * 1024
_STREAM_CHUNK_BYTES = 1024 * 1024
_SMALL_METADATA_BYTES = 64 * 1024
_METADATA_NAMES = frozenset({
    "manifest.json",
    "repositories",
    "index.json",
    "oci-layout",
})
OCI_MANIFEST_MEDIA_TYPES = frozenset({
    "application/vnd.oci.image.manifest.v1+json",
    "application/vnd.docker.distribution.manifest.v2+json",
})
OCI_CONFIG_MEDIA_TYPES = frozenset({
    "application/vnd.oci.image.config.v1+json",
    "application/vnd.docker.container.image.v1+json",
})
UNCOMPRESSED_LAYER_MEDIA_TYPES = frozenset({
    "application/vnd.oci.image.layer.v1.tar",
    "application/vnd.oci.image.layer.nondistributable.v1.tar",
})
GZIP_LAYER_MEDIA_TYPES = frozenset({
    "application/vnd.oci.image.layer.v1.tar+gzip",
    "application/vnd.oci.image.layer.nondistributable.v1.tar+gzip",
    "application/vnd.docker.image.rootfs.diff.tar.gzip",
    "application/vnd.docker.image.rootfs.foreign.diff.tar.gzip",
})
MAX_ARCHIVE_BYTES = 32 * 1024 * 1024 * 1024
MAX_LAYER_UNCOMPRESSED_BYTES = 32 * 1024 * 1024 * 1024
MAX_TAR_MEMBERS = 200_000

CONFIG_FIELDS = (
    "Entrypoint",
    "Cmd",
    "User",
    "Env",
    "WorkingDir",
    "Labels",
    "Healthcheck",
    "StopSignal",
    "Volumes",
    "ExposedPorts",
)


class PortableImageIdentityError(RuntimeError):
    pass


class UnsupportedImageArchive(PortableImageIdentityError):
    pass


@dataclass(frozen=True)
class PortableImageIdentity:
    schema: str
    representation: str
    archive_sha256: str
    archive_size_bytes: int
    os: str
    architecture: str
    variant: str | None
    config_digest: str
    manifest_digest: str | None
    index_digest: str | None
    config_semantics_sha256: str
    rootfs_diff_ids: tuple[str, ...]
    rootfs_diff_ids_sha256: str

    def to_dict(self) -> dict[str, Any]:
        value = asdict(self)
        value["rootfs_diff_ids"] = list(self.rootfs_diff_ids)
        return value


@dataclass(frozen=True)
class DockerObservation:
    status: str
    reason: str
    reference: str
    document: dict[str, Any] | None

    def to_dict(self) -> dict[str, Any]:
        return {
            "status": self.status,
            "reason": self.reason,
            "reference": self.reference,
            "document": self.document,
        }


@dataclass(frozen=True)
class VerificationVerdict:
    schema: str
    status: str
    reason: str
    runtime_image_id: str | None
    config_digest: str

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def _canonical_bytes(value: Any) -> bytes:
    return json.dumps(
        value,
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
    ).encode("utf-8")


def _sha256_bytes(value: bytes) -> str:
    return hashlib.sha256(value).hexdigest()


def sha256_file(path: Path) -> str:
    if path.is_symlink() or not path.is_file():
        raise PortableImageIdentityError("archive_invalid")
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def _strict_object(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    result: dict[str, Any] = {}
    for key, value in pairs:
        if key in result:
            raise PortableImageIdentityError("duplicate_json_key")
        result[key] = value
    return result


def strict_json(data: bytes, *, name: str) -> Any:
    if len(data) > MAX_JSON_BYTES:
        raise PortableImageIdentityError(f"{name}_too_large")
    try:
        return json.loads(data.decode("utf-8"), object_pairs_hook=_strict_object)
    except UnicodeDecodeError as error:
        raise PortableImageIdentityError(f"{name}_encoding_invalid") from error
    except json.JSONDecodeError as error:
        raise PortableImageIdentityError(f"{name}_json_invalid") from error


def _safe_name(name: str) -> str:
    if not name or "\x00" in name:
        raise PortableImageIdentityError("archive_member_name_invalid")
    path = PurePosixPath(name)
    if path.is_absolute() or any(part in {"", ".", ".."} for part in path.parts):
        raise PortableImageIdentityError("archive_path_traversal")
    normalized = str(path)
    if normalized.startswith("../") or "/../" in normalized:
        raise PortableImageIdentityError("archive_path_traversal")
    return normalized


class _GzipStreamHasher:
    """Incremental RFC 1952 gzip hasher with bounded chunks and multi-member support."""

    def __init__(self, limit: int) -> None:
        self.limit = limit
        self.digest = hashlib.sha256()
        self.size = 0
        self.error: str | None = None
        self._decompressor: zlib._Decompress | None = zlib.decompressobj(16 + zlib.MAX_WBITS)
        self._pending_member_prefix = b""
        self._saw_any_member = False

    def feed(self, chunk: bytes) -> None:
        if self.error is not None or not chunk:
            return
        data = self._pending_member_prefix + chunk
        self._pending_member_prefix = b""
        while data:
            if self._decompressor is None:
                if len(data) < 2:
                    self._pending_member_prefix = data
                    return
                if data[:2] != b"\x1f\x8b":
                    self.error = "oci_layer_compression_invalid"
                    return
                self._decompressor = zlib.decompressobj(16 + zlib.MAX_WBITS)
            try:
                out = self._decompressor.decompress(data, _STREAM_CHUNK_BYTES)
                self._record(out)
                while self.error is None and self._decompressor.unconsumed_tail:
                    out = self._decompressor.decompress(
                        self._decompressor.unconsumed_tail, _STREAM_CHUNK_BYTES
                    )
                    self._record(out)
                if self.error is not None:
                    return
                if self._decompressor.eof:
                    tail = self._decompressor.flush(_STREAM_CHUNK_BYTES)
                    self._record(tail)
                    if self.error is not None:
                        return
                    self._saw_any_member = True
                    data = self._decompressor.unused_data
                    self._decompressor = None
                else:
                    data = b""
            except zlib.error:
                self.error = "oci_layer_compression_invalid"
                return

    def _record(self, out: bytes) -> None:
        if not out:
            return
        self.size += len(out)
        if self.size > self.limit:
            self.error = "oci_layer_uncompressed_size_limit_exceeded"
            return
        self.digest.update(out)

    def finish(self) -> tuple[str | None, int, str | None]:
        if self.error is not None:
            return None, self.size, self.error
        if self._pending_member_prefix or self._decompressor is not None or not self._saw_any_member:
            return None, self.size, "oci_layer_compression_invalid"
        return "sha256:" + self.digest.hexdigest(), self.size, None


class SafeTar:
    """Single-pass streaming tar verifier (zero backward seeks on compressed archives)."""

    def __init__(self, source: Path | BinaryIO):
        self.source = source
        self.tar: tarfile.TarFile | None = None
        self.members: dict[str, tarfile.TarInfo] = {}
        self._hashes: dict[str, tuple[str, int]] = {}
        self._payloads: dict[str, bytes] = {}
        self._gzip_results: dict[str, tuple[str | None, int, str | None]] = {}

    def __enter__(self) -> "SafeTar":
        try:
            if isinstance(self.source, Path):
                self.tar = tarfile.open(self.source, mode="r|*")
            else:
                self.tar = tarfile.open(fileobj=self.source, mode="r|*")
        except (tarfile.TarError, OSError, EOFError) as error:
            raise PortableImageIdentityError("archive_open_failed") from error
        member_count = 0
        buffered_total = 0
        try:
            for member in self.tar:
                member_count += 1
                if member_count > MAX_TAR_MEMBERS:
                    raise PortableImageIdentityError("archive_member_limit_exceeded")
                name = _safe_name(member.name)
                if name in self.members:
                    raise PortableImageIdentityError("archive_duplicate_member")
                if member.issym() or member.islnk():
                    raise PortableImageIdentityError("archive_link_member_forbidden")
                if not (member.isfile() or member.isdir()):
                    raise PortableImageIdentityError("archive_special_member_forbidden")
                self.members[name] = member
                if member.isfile():
                    buffered_total = self._consume_member(member, name, buffered_total)
        except (tarfile.TarError, OSError, EOFError) as error:
            raise PortableImageIdentityError("archive_open_failed") from error
        finally:
            if self.tar is not None:
                self.tar.close()
                self.tar = None
        return self

    def _consume_member(
        self, member: tarfile.TarInfo, name: str, buffered_total: int,
    ) -> int:
        assert self.tar is not None
        if member.size < 0:
            raise PortableImageIdentityError("archive_member_size_invalid")
        stream = self.tar.extractfile(member)
        if stream is None:
            raise PortableImageIdentityError("archive_member_read_failed")
        raw_digest = hashlib.sha256()
        raw_size = 0
        can_buffer = (
            member.size <= MAX_JSON_BYTES
            and buffered_total + member.size <= MAX_TOTAL_BUFFERED_METADATA_BYTES
        )
        known_metadata = (
            name in _METADATA_NAMES
            or name.endswith(".json")
            or member.size <= _SMALL_METADATA_BYTES
        )
        is_oci_blob = name.startswith("blobs/sha256/")
        buffer_chunks: list[bytes] | None = [] if (can_buffer and known_metadata) else None
        gzip_hasher: _GzipStreamHasher | None = None
        oci_probe = bytearray() if is_oci_blob else None
        try:
            while True:
                block = stream.read(_STREAM_CHUNK_BYTES)
                if not block:
                    break
                raw_size += len(block)
                raw_digest.update(block)
                if oci_probe is not None:
                    oci_probe.extend(block)
                    if len(oci_probe) >= 2:
                        probed = bytes(oci_probe)
                        oci_probe = None
                        if buffer_chunks is None and can_buffer:
                            if probed.lstrip()[:1] in {b"{", b"["}:
                                buffer_chunks = [probed]
                        elif buffer_chunks is not None:
                            buffer_chunks.append(block)
                        if probed[:2] == b"\x1f\x8b":
                            gzip_hasher = _GzipStreamHasher(MAX_LAYER_UNCOMPRESSED_BYTES)
                            gzip_hasher.feed(probed)
                    elif buffer_chunks is not None:
                        buffer_chunks.append(block)
                    continue
                if buffer_chunks is not None:
                    buffer_chunks.append(block)
                if gzip_hasher is not None:
                    gzip_hasher.feed(block)
            if oci_probe is not None and buffer_chunks is None and can_buffer:
                probed = bytes(oci_probe)
                if probed.lstrip()[:1] in {b"{", b"["}:
                    buffer_chunks = [probed]
        finally:
            stream.close()
        if raw_size != member.size:
            raise PortableImageIdentityError("archive_member_size_mismatch")
        self._hashes[name] = (raw_digest.hexdigest(), raw_size)
        if buffer_chunks is not None:
            self._payloads[name] = b"".join(buffer_chunks)
            buffered_total += raw_size
        if gzip_hasher is not None:
            self._gzip_results[name] = gzip_hasher.finish()
        return buffered_total

    def __exit__(self, *_exc: Any) -> None:
        if self.tar is not None:
            self.tar.close()
        self.tar = None

    def _member(self, name: str) -> tuple[str, tarfile.TarInfo]:
        normalized = _safe_name(name)
        member = self.members.get(normalized)
        if member is None or not member.isfile():
            raise PortableImageIdentityError(f"archive_member_missing:{normalized}")
        return normalized, member

    def read(self, name: str, *, max_bytes: int = MAX_JSON_BYTES) -> bytes:
        normalized, member = self._member(name)
        if member.size < 0 or member.size > max_bytes:
            raise PortableImageIdentityError("archive_member_size_invalid")
        data = self._payloads.get(normalized)
        if data is None:
            raise PortableImageIdentityError("archive_member_read_failed")
        if len(data) != member.size or len(data) > max_bytes:
            raise PortableImageIdentityError("archive_member_size_mismatch")
        return data

    def hash_and_size(self, name: str) -> tuple[str, int]:
        normalized, _ = self._member(name)
        result = self._hashes.get(normalized)
        if result is None:
            raise PortableImageIdentityError("archive_member_read_failed")
        return result

    def diff_id_and_size(self, name: str, media_type: str) -> tuple[str, int]:
        normalized, _ = self._member(name)
        if media_type in UNCOMPRESSED_LAYER_MEDIA_TYPES:
            digest, size = self.hash_and_size(normalized)
            if size > MAX_LAYER_UNCOMPRESSED_BYTES:
                raise PortableImageIdentityError(
                    "oci_layer_uncompressed_size_limit_exceeded"
                )
            return "sha256:" + digest, size
        if media_type in GZIP_LAYER_MEDIA_TYPES:
            diff_id, size, error = self._gzip_results.get(
                normalized, (None, 0, "oci_layer_compression_invalid")
            )
            if error is not None or diff_id is None:
                raise PortableImageIdentityError(
                    error or "oci_layer_compression_invalid"
                )
            return diff_id, size
        raise UnsupportedImageArchive("oci_layer_media_type_unsupported")


def _digest_blob_path(digest: str) -> str:
    match = DIGEST.fullmatch(digest)
    if match is None:
        raise PortableImageIdentityError("descriptor_digest_invalid")
    return f"blobs/sha256/{match.group(1)}"


def _descriptor_blob(
    archive: SafeTar,
    descriptor: Any,
    *,
    name: str,
    json_blob: bool,
) -> tuple[bytes | None, str]:
    if not isinstance(descriptor, dict):
        raise PortableImageIdentityError(f"{name}_descriptor_invalid")
    digest = descriptor.get("digest")
    size = descriptor.get("size")
    if not isinstance(digest, str) or DIGEST.fullmatch(digest) is None:
        raise PortableImageIdentityError(f"{name}_digest_invalid")
    if isinstance(size, bool) or not isinstance(size, int) or size < 0:
        raise PortableImageIdentityError(f"{name}_size_invalid")
    path = _digest_blob_path(digest)
    actual, actual_size = archive.hash_and_size(path)
    if f"sha256:{actual}" != digest or actual_size != size:
        raise PortableImageIdentityError(f"{name}_binding_mismatch")
    if not json_blob:
        return None, path
    return archive.read(path), path


def _platform(value: dict[str, Any]) -> tuple[str, str, str | None]:
    os_name = value.get("os")
    architecture = value.get("architecture")
    variant = value.get("variant")
    if not isinstance(os_name, str) or not os_name:
        raise PortableImageIdentityError("config_os_invalid")
    if not isinstance(architecture, str) or not architecture:
        raise PortableImageIdentityError("config_architecture_invalid")
    if variant is not None and (not isinstance(variant, str) or not variant):
        raise PortableImageIdentityError("config_variant_invalid")
    return os_name, architecture, variant


def _platform_matches(
    actual_os: str,
    actual_architecture: str,
    actual_variant: str | None,
    expected_os: str,
    expected_architecture: str,
    expected_variant: str | None,
) -> bool:
    if (
        actual_os != expected_os
        or actual_architecture != expected_architecture
    ):
        return False
    if actual_variant == expected_variant:
        return True
    return (
        expected_architecture == "arm64"
        and {actual_variant, expected_variant} <= {None, "v8"}
    )


def normalized_config_contract(config: Any) -> dict[str, Any]:
    raw = config if isinstance(config, dict) else {}
    sequence_fields = {"Entrypoint", "Cmd", "Env"}
    string_fields = {"User", "WorkingDir", "StopSignal"}
    mapping_fields = {"Labels", "Healthcheck", "Volumes", "ExposedPorts"}
    result: dict[str, Any] = {}
    for field in CONFIG_FIELDS:
        observed = raw.get(field)
        if field in sequence_fields and observed is None:
            observed = []
        elif field in string_fields and observed is None:
            observed = ""
        elif field in mapping_fields and observed is None:
            observed = {}
        result[field] = observed
    return result


def _config_semantics(config_doc: dict[str, Any]) -> dict[str, Any]:
    raw = config_doc.get("config")
    if raw is not None and not isinstance(raw, dict):
        raise PortableImageIdentityError("image_config_shape_invalid")
    return normalized_config_contract(raw)


def _rootfs_diff_ids(config_doc: dict[str, Any]) -> tuple[str, ...]:
    rootfs = config_doc.get("rootfs")
    if not isinstance(rootfs, dict) or rootfs.get("type") != "layers":
        raise PortableImageIdentityError("rootfs_invalid")
    values = rootfs.get("diff_ids")
    if not isinstance(values, list) or not values:
        raise PortableImageIdentityError("rootfs_diff_ids_invalid")
    result: list[str] = []
    for value in values:
        if not isinstance(value, str) or DIGEST.fullmatch(value) is None:
            raise PortableImageIdentityError("rootfs_diff_id_invalid")
        result.append(value)
    return tuple(result)


def _identity(
    *,
    representation: str,
    archive_sha256: str,
    archive_size_bytes: int,
    config_doc: dict[str, Any],
    config_digest: str,
    manifest_digest: str | None,
    index_digest: str | None,
) -> PortableImageIdentity:
    os_name, architecture, variant = _platform(config_doc)
    rootfs = _rootfs_diff_ids(config_doc)
    semantics = _config_semantics(config_doc)
    return PortableImageIdentity(
        schema=SCHEMA,
        representation=representation,
        archive_sha256=archive_sha256,
        archive_size_bytes=archive_size_bytes,
        os=os_name,
        architecture=architecture,
        variant=variant,
        config_digest=config_digest,
        manifest_digest=manifest_digest,
        index_digest=index_digest,
        config_semantics_sha256=_sha256_bytes(_canonical_bytes(semantics)),
        rootfs_diff_ids=rootfs,
        rootfs_diff_ids_sha256=_sha256_bytes(_canonical_bytes(list(rootfs))),
    )


def _parse_docker_save(
    archive: SafeTar,
    *,
    archive_sha256: str,
    archive_size_bytes: int,
    expected_tag: str | None,
    unpacked_sizes: list[int] | None = None,
) -> PortableImageIdentity:
    manifest = strict_json(archive.read("manifest.json"), name="docker_manifest")
    if not isinstance(manifest, list) or not manifest:
        raise PortableImageIdentityError("docker_manifest_shape_invalid")
    candidates: list[dict[str, Any]] = []
    for item in manifest:
        if not isinstance(item, dict):
            raise PortableImageIdentityError("docker_manifest_entry_invalid")
        tags = item.get("RepoTags")
        if tags is None:
            tags = []
        if not isinstance(tags, list) or not all(isinstance(tag, str) for tag in tags):
            raise PortableImageIdentityError("docker_manifest_tags_invalid")
        if expected_tag is None or expected_tag in tags:
            candidates.append(item)
    if len(candidates) != 1:
        raise PortableImageIdentityError("docker_manifest_image_ambiguous")
    item = candidates[0]
    config_name = item.get("Config")
    layers = item.get("Layers")
    if not isinstance(config_name, str) or not config_name:
        raise PortableImageIdentityError("docker_config_path_invalid")
    if not isinstance(layers, list) or not layers or not all(isinstance(x, str) for x in layers):
        raise PortableImageIdentityError("docker_layers_invalid")
    config_bytes = archive.read(config_name)
    config_sha = _sha256_bytes(config_bytes)
    expected_config_name = config_sha + ".json"
    if PurePosixPath(config_name).name != expected_config_name:
        raise PortableImageIdentityError("docker_config_digest_binding_mismatch")
    config_doc = strict_json(config_bytes, name="image_config")
    if not isinstance(config_doc, dict):
        raise PortableImageIdentityError("image_config_invalid")
    rootfs = _rootfs_diff_ids(config_doc)
    if len(rootfs) != len(layers):
        raise PortableImageIdentityError("docker_layer_count_mismatch")
    for layer_path, expected_diff_id in zip(layers, rootfs):
        actual, size = archive.hash_and_size(layer_path)
        if f"sha256:{actual}" != expected_diff_id:
            raise PortableImageIdentityError("docker_layer_diff_id_mismatch")
        if unpacked_sizes is not None:
            unpacked_sizes.append(size)
    return _identity(
        representation="docker-save",
        archive_sha256=archive_sha256,
        archive_size_bytes=archive_size_bytes,
        config_doc=config_doc,
        config_digest=f"sha256:{config_sha}",
        manifest_digest=None,
        index_digest=None,
    )


def _parse_oci(
    archive: SafeTar,
    *,
    archive_sha256: str,
    archive_size_bytes: int,
    platform_os: str,
    platform_architecture: str,
    platform_variant: str | None,
    unpacked_sizes: list[int] | None = None,
) -> PortableImageIdentity:
    layout = strict_json(archive.read("oci-layout"), name="oci_layout")
    if layout != {"imageLayoutVersion": "1.0.0"}:
        raise UnsupportedImageArchive("oci_layout_unsupported")
    index_bytes = archive.read("index.json")
    index = strict_json(index_bytes, name="oci_index")
    if not isinstance(index, dict) or index.get("schemaVersion") != 2:
        raise UnsupportedImageArchive("oci_index_unsupported")
    manifests = index.get("manifests")
    if not isinstance(manifests, list) or not manifests:
        raise PortableImageIdentityError("oci_index_manifests_invalid")
    selected: list[dict[str, Any]] = []
    unqualified: list[dict[str, Any]] = []
    for descriptor in manifests:
        if not isinstance(descriptor, dict):
            raise PortableImageIdentityError("oci_manifest_descriptor_invalid")
        platform = descriptor.get("platform")
        if platform is None:
            unqualified.append(descriptor)
            continue
        if not isinstance(platform, dict):
            raise PortableImageIdentityError("oci_manifest_platform_invalid")
        descriptor_os = platform.get("os")
        descriptor_architecture = platform.get("architecture")
        descriptor_variant = platform.get("variant")
        if (
            isinstance(descriptor_os, str)
            and isinstance(descriptor_architecture, str)
            and (
                descriptor_variant is None
                or isinstance(descriptor_variant, str)
            )
            and _platform_matches(
                descriptor_os,
                descriptor_architecture,
                descriptor_variant,
                platform_os,
                platform_architecture,
                platform_variant,
            )
        ):
            selected.append(descriptor)
    if not selected and len(manifests) == 1 and len(unqualified) == 1:
        selected = unqualified
    if len(selected) != 1:
        raise PortableImageIdentityError("oci_platform_ambiguous")
    descriptor = selected[0]
    if descriptor.get("mediaType") not in OCI_MANIFEST_MEDIA_TYPES:
        raise UnsupportedImageArchive("oci_manifest_media_type_unsupported")
    manifest_bytes, _ = _descriptor_blob(
        archive, descriptor, name="manifest", json_blob=True
    )
    assert manifest_bytes is not None
    manifest = strict_json(manifest_bytes, name="oci_manifest")
    if not isinstance(manifest, dict) or manifest.get("schemaVersion") != 2:
        raise UnsupportedImageArchive("oci_manifest_unsupported")
    config_descriptor = manifest.get("config")
    if (
        not isinstance(config_descriptor, dict)
        or config_descriptor.get("mediaType") not in OCI_CONFIG_MEDIA_TYPES
    ):
        raise UnsupportedImageArchive("oci_config_media_type_unsupported")
    config_bytes, _ = _descriptor_blob(
        archive, config_descriptor, name="config", json_blob=True
    )
    assert config_bytes is not None
    config_doc = strict_json(config_bytes, name="image_config")
    if not isinstance(config_doc, dict):
        raise PortableImageIdentityError("image_config_invalid")
    os_name, architecture, variant = _platform(config_doc)
    if not _platform_matches(
        os_name,
        architecture,
        variant,
        platform_os,
        platform_architecture,
        platform_variant,
    ):
        raise PortableImageIdentityError("oci_config_platform_mismatch")
    layers = manifest.get("layers")
    if not isinstance(layers, list) or not layers:
        raise PortableImageIdentityError("oci_layers_invalid")
    rootfs = _rootfs_diff_ids(config_doc)
    if len(rootfs) != len(layers):
        raise PortableImageIdentityError("oci_layer_count_mismatch")
    for index, (layer, expected_diff_id) in enumerate(
        zip(layers, rootfs),
        start=1,
    ):
        _unused, layer_path = _descriptor_blob(
            archive,
            layer,
            name=f"layer_{index}",
            json_blob=False,
        )
        media_type = layer.get("mediaType") if isinstance(layer, dict) else None
        if not isinstance(media_type, str):
            raise PortableImageIdentityError("oci_layer_media_type_invalid")
        observed_diff_id, size = archive.diff_id_and_size(layer_path, media_type)
        if observed_diff_id != expected_diff_id:
            raise PortableImageIdentityError("oci_layer_diff_id_mismatch")
        if unpacked_sizes is not None:
            unpacked_sizes.append(size)
    return _identity(
        representation="oci-layout",
        archive_sha256=archive_sha256,
        archive_size_bytes=archive_size_bytes,
        config_doc=config_doc,
        config_digest=str(config_descriptor["digest"]),
        manifest_digest=str(descriptor["digest"]),
        index_digest=f"sha256:{_sha256_bytes(index_bytes)}",
    )


def parse_image_archive(
    path: Path,
    *,
    expected_archive_sha256: str | None = None,
    expected_archive_size_bytes: int | None = None,
    expected_tag: str | None = None,
    platform_os: str = "linux",
    platform_architecture: str = "arm64",
    platform_variant: str | None = None,
) -> PortableImageIdentity:
    if path.is_symlink() or not path.is_file():
        raise PortableImageIdentityError("archive_invalid")
    size = path.stat().st_size
    if size > MAX_ARCHIVE_BYTES:
        raise PortableImageIdentityError("archive_size_limit_exceeded")
    digest = sha256_file(path)
    if expected_archive_sha256 is not None:
        if (
            not isinstance(expected_archive_sha256, str)
            or SHA256.fullmatch(expected_archive_sha256) is None
            or digest != expected_archive_sha256
        ):
            raise PortableImageIdentityError("archive_sha256_mismatch")
    if expected_archive_size_bytes is not None:
        if (
            isinstance(expected_archive_size_bytes, bool)
            or not isinstance(expected_archive_size_bytes, int)
            or expected_archive_size_bytes <= 0
        ):
            raise PortableImageIdentityError("archive_expected_size_invalid")
        if size != expected_archive_size_bytes:
            raise PortableImageIdentityError("archive_size_mismatch")
    return _parse_archive(path, digest, size, expected_tag, platform_os, platform_architecture, platform_variant)


def _require_single_load_tag(archive: SafeTar, expected_tag: str) -> None:
    manifest = strict_json(archive.read("manifest.json"), name="docker_manifest")
    if (
        not isinstance(manifest, list) or len(manifest) != 1
        or not isinstance(manifest[0], dict) or manifest[0].get("RepoTags") != [expected_tag]
    ):
        raise PortableImageIdentityError("image_load_requires_exact_single_tag")
    repository, tag = expected_tag.rsplit(":", 1)
    if "repositories" in archive.members:
        repositories = strict_json(archive.read("repositories"), name="docker_repositories")
        if (
            not isinstance(repositories, dict) or set(repositories) != {repository}
            or not isinstance(repositories[repository], dict) or set(repositories[repository]) != {tag}
        ):
            raise PortableImageIdentityError("image_load_repository_drift")
    if "index.json" in archive.members:
        index = strict_json(archive.read("index.json"), name="oci_index")
        descriptors = index.get("manifests") if isinstance(index, dict) else None
        if not isinstance(descriptors, list) or len(descriptors) != 1 or not isinstance(descriptors[0], dict):
            raise PortableImageIdentityError("image_load_requires_single_manifest")
        annotations = descriptors[0].get("annotations", {})
        named = (expected_tag, f"docker.io/{expected_tag}")
        if (
            not isinstance(annotations, dict)
            or annotations.get("io.containerd.image.name", expected_tag) not in named
            or annotations.get("org.opencontainers.image.ref.name", tag) not in (tag, *named)
        ):
            raise PortableImageIdentityError("image_load_oci_reference_drift")


def parse_verified_load_archive(
    source: BinaryIO, *, archive_sha256: str, archive_size_bytes: int, expected_tag: str,
    unpacked_sizes: list[int] | None = None,
) -> PortableImageIdentity:
    """Verify an authenticated, seekable Docker input against the single-image load contract."""
    if not 0 < archive_size_bytes <= MAX_ARCHIVE_BYTES:
        raise PortableImageIdentityError("archive_size_limit_exceeded")
    return _parse_archive(
        source, archive_sha256, archive_size_bytes, expected_tag, "linux", "arm64", None,
        single_load_tag=True, unpacked_sizes=unpacked_sizes,
    )


def _parse_archive(
    source: Path | BinaryIO, digest: str, size: int, expected_tag: str | None,
    platform_os: str, platform_architecture: str, platform_variant: str | None,
    *, single_load_tag: bool = False, unpacked_sizes: list[int] | None = None,
) -> PortableImageIdentity:
    with SafeTar(source) as archive:
        if single_load_tag:
            assert expected_tag is not None
            _require_single_load_tag(archive, expected_tag)
        if "oci-layout" in archive.members or "index.json" in archive.members:
            if "oci-layout" not in archive.members or "index.json" not in archive.members:
                raise UnsupportedImageArchive("partial_oci_layout")
            return _parse_oci(
                archive,
                archive_sha256=digest,
                archive_size_bytes=size,
                platform_os=platform_os,
                platform_architecture=platform_architecture,
                platform_variant=platform_variant,
                unpacked_sizes=unpacked_sizes,
            )
        if "manifest.json" in archive.members:
            identity = _parse_docker_save(
                archive,
                archive_sha256=digest,
                archive_size_bytes=size,
                expected_tag=expected_tag,
                unpacked_sizes=unpacked_sizes,
            )
            if single_load_tag and (identity.os, identity.architecture) != (platform_os, platform_architecture):
                raise PortableImageIdentityError("image_load_platform_drift")
            return identity
    raise UnsupportedImageArchive("archive_layout_unsupported")


def _runtime_semantics(document: dict[str, Any]) -> tuple[str, str, str | None, dict[str, Any], tuple[str, ...]]:
    os_name = document.get("Os")
    architecture = document.get("Architecture")
    variant = document.get("Variant")
    if not isinstance(os_name, str) or not isinstance(architecture, str):
        raise PortableImageIdentityError("runtime_platform_invalid")
    if variant is not None and not isinstance(variant, str):
        raise PortableImageIdentityError("runtime_platform_invalid")
    config = document.get("Config")
    if not isinstance(config, dict):
        raise PortableImageIdentityError("runtime_config_invalid")
    semantics = normalized_config_contract(config)
    rootfs = document.get("RootFS")
    layers = rootfs.get("Layers") if isinstance(rootfs, dict) else None
    if not isinstance(layers, list) or not layers or not all(isinstance(x, str) for x in layers):
        raise PortableImageIdentityError("runtime_rootfs_invalid")
    return os_name, architecture, variant, semantics, tuple(layers)


FACTORY_HASHES = ("rootfs_layers_sha256", "config_contract_sha256")


def valid_factory_identity(value: Any) -> bool:
    return (
        isinstance(value, dict) and set(value) == {"platform", *FACTORY_HASHES}
        and value["platform"] == "linux/arm64"
        and all(isinstance(value[k], str) and SHA256.fullmatch(value[k]) for k in FACTORY_HASHES)
    )


def factory_identity(document: dict[str, Any]) -> dict[str, str]:
    """Use the F3 payload's JSON encoding, including ASCII escaping of non-ASCII labels."""
    os_name, arch, _, config, layers = _runtime_semantics(document)
    if (os_name, arch) != ("linux", "arm64") or not all(DIGEST.fullmatch(layer) for layer in layers):
        raise PortableImageIdentityError("factory_manager_image_invalid")

    def digest(value: Any) -> str:
        return _sha256_bytes(json.dumps(value, sort_keys=True, separators=(",", ":")).encode())

    return {"platform": "linux/arm64", "rootfs_layers_sha256": digest(layers),
            "config_contract_sha256": digest(config)}


def factory_identity_from_oci(path: Path, image_id: str) -> dict[str, str]:
    """Verify the spare build's OCI graph and bind the selected ARM64 config to the supplied ID."""
    if path.is_symlink() or not path.is_file() or path.stat().st_size > MAX_ARCHIVE_BYTES:
        raise PortableImageIdentityError("archive_invalid")
    with SafeTar(path) as archive:
        parsed = _parse_oci(
            archive, archive_sha256=sha256_file(path), archive_size_bytes=path.stat().st_size,
            platform_os="linux", platform_architecture="arm64", platform_variant=None,
        )
        if parsed.config_digest != image_id:
            raise PortableImageIdentityError("factory_manager_image_invalid")
        config = strict_json(archive.read(_digest_blob_path(image_id)), name="manager_config")
        return factory_identity({"Os": parsed.os, "Architecture": parsed.architecture,
                                 "Config": config.get("config"), "RootFS": {"Layers": list(parsed.rootfs_diff_ids)}})


def verify_runtime_document(
    identity: PortableImageIdentity | dict[str, str],
    document: dict[str, Any],
    *,
    factory_config_digest: str | None = None,
) -> VerificationVerdict:
    runtime_id = document.get("Id") if isinstance(document.get("Id"), str) else None
    if isinstance(identity, dict):
        if not valid_factory_identity(identity) or not DIGEST.fullmatch(factory_config_digest or ""):
            raise PortableImageIdentityError("factory_manager_image_invalid")
        if factory_identity(document) != identity:
            return VerificationVerdict(VERDICT_SCHEMA, "MISMATCH", "factory_identity_mismatch",
                                       runtime_id, factory_config_digest)
        return VerificationVerdict(VERDICT_SCHEMA, "VERIFIED", "portable_identity_match",
                                   runtime_id, factory_config_digest)
    try:
        os_name, architecture, variant, semantics, layers = _runtime_semantics(document)
    except PortableImageIdentityError as error:
        return VerificationVerdict(
            VERDICT_SCHEMA, "UNSUPPORTED_REPRESENTATION", str(error), runtime_id, identity.config_digest
        )
    if (os_name, architecture, variant) != (
        identity.os,
        identity.architecture,
        identity.variant,
    ):
        return VerificationVerdict(
            VERDICT_SCHEMA, "MISMATCH", "platform_mismatch", runtime_id, identity.config_digest
        )
    if _sha256_bytes(_canonical_bytes(semantics)) != identity.config_semantics_sha256:
        return VerificationVerdict(
            VERDICT_SCHEMA, "MISMATCH", "config_semantics_mismatch", runtime_id, identity.config_digest
        )
    if layers != identity.rootfs_diff_ids:
        return VerificationVerdict(
            VERDICT_SCHEMA, "MISMATCH", "rootfs_diff_ids_mismatch", runtime_id, identity.config_digest
        )
    return VerificationVerdict(
        VERDICT_SCHEMA, "VERIFIED", "portable_identity_match", runtime_id, identity.config_digest
    )


def observe_docker_image(
    reference: str,
    *,
    runner: Callable[..., subprocess.CompletedProcess[bytes]] | None = None,
    timeout: int = 30,
) -> DockerObservation:
    if not isinstance(reference, str) or not reference or reference.strip() != reference:
        return DockerObservation("UNSUPPORTED", "reference_invalid", reference, None)
    execute = runner or subprocess.run
    try:
        result = execute(
            ("docker", "image", "inspect", reference),
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            timeout=timeout,
            check=False,
        )
    except FileNotFoundError:
        return DockerObservation("DAEMON_UNAVAILABLE", "docker_cli_unavailable", reference, None)
    except subprocess.TimeoutExpired:
        return DockerObservation("TIMEOUT", "docker_timeout", reference, None)
    if result.returncode:
        detail = (result.stderr or result.stdout).decode(errors="replace").casefold()
        if "no such image" in detail or "not found" in detail:
            return DockerObservation("NOT_FOUND", "image_not_found", reference, None)
        if "permission denied" in detail:
            return DockerObservation("PERMISSION_DENIED", "docker_permission_denied", reference, None)
        if "cannot connect" in detail or "daemon" in detail:
            return DockerObservation("DAEMON_UNAVAILABLE", "docker_daemon_unavailable", reference, None)
        return DockerObservation("UNAVAILABLE", "docker_inspect_failed", reference, None)
    try:
        value = strict_json(result.stdout, name="docker_inspect")
    except PortableImageIdentityError:
        return DockerObservation("MALFORMED_RESPONSE", "docker_inspect_malformed", reference, None)
    if not isinstance(value, list) or len(value) != 1 or not isinstance(value[0], dict):
        return DockerObservation("MALFORMED_RESPONSE", "docker_inspect_shape_invalid", reference, None)
    return DockerObservation("AVAILABLE", "docker_inspect_ok", reference, value[0])


def verify_docker_image(
    identity: PortableImageIdentity,
    reference: str,
    *,
    runner: Callable[..., subprocess.CompletedProcess[bytes]] | None = None,
    timeout: int = 30,
) -> VerificationVerdict:
    observation = observe_docker_image(reference, runner=runner, timeout=timeout)
    if observation.status == "NOT_FOUND":
        return VerificationVerdict(
            VERDICT_SCHEMA, "MISMATCH", observation.reason, None, identity.config_digest
        )
    if observation.status in {
        "DAEMON_UNAVAILABLE",
        "PERMISSION_DENIED",
        "TIMEOUT",
        "UNAVAILABLE",
    }:
        return VerificationVerdict(
            VERDICT_SCHEMA, "UNAVAILABLE", observation.reason, None, identity.config_digest
        )
    if observation.status != "AVAILABLE" or observation.document is None:
        return VerificationVerdict(
            VERDICT_SCHEMA,
            "UNSUPPORTED_REPRESENTATION",
            observation.reason,
            None,
            identity.config_digest,
        )
    return verify_runtime_document(identity, observation.document)


def identity_from_dict(value: Any) -> PortableImageIdentity:
    if not isinstance(value, dict) or value.get("schema") != SCHEMA:
        raise PortableImageIdentityError("identity_schema_invalid")
    expected = {
        "schema",
        "representation",
        "archive_sha256",
        "archive_size_bytes",
        "os",
        "architecture",
        "variant",
        "config_digest",
        "manifest_digest",
        "index_digest",
        "config_semantics_sha256",
        "rootfs_diff_ids",
        "rootfs_diff_ids_sha256",
    }
    if set(value) != expected:
        raise PortableImageIdentityError("identity_keys_invalid")
    if value.get("representation") not in {"docker-save", "oci-layout"}:
        raise PortableImageIdentityError("identity_representation_invalid")
    if (
        not isinstance(value.get("os"), str)
        or not value["os"]
        or value["os"].strip() != value["os"]
    ):
        raise PortableImageIdentityError("identity_os_invalid")
    if (
        not isinstance(value.get("architecture"), str)
        or not value["architecture"]
        or value["architecture"].strip() != value["architecture"]
    ):
        raise PortableImageIdentityError("identity_architecture_invalid")
    if value.get("variant") is not None and (
        not isinstance(value["variant"], str)
        or not value["variant"]
        or value["variant"].strip() != value["variant"]
    ):
        raise PortableImageIdentityError("identity_variant_invalid")
    if SHA256.fullmatch(value.get("archive_sha256", "")) is None:
        raise PortableImageIdentityError("identity_archive_sha_invalid")
    if (
        isinstance(value.get("archive_size_bytes"), bool)
        or not isinstance(value.get("archive_size_bytes"), int)
        or value["archive_size_bytes"] <= 0
    ):
        raise PortableImageIdentityError("identity_archive_size_invalid")
    if SHA256.fullmatch(value.get("config_semantics_sha256", "")) is None:
        raise PortableImageIdentityError("identity_config_semantics_sha_invalid")
    if DIGEST.fullmatch(value.get("config_digest", "")) is None:
        raise PortableImageIdentityError("identity_config_digest_invalid")
    for key in ("manifest_digest", "index_digest"):
        digest = value.get(key)
        if digest is not None and (
            not isinstance(digest, str) or DIGEST.fullmatch(digest) is None
        ):
            raise PortableImageIdentityError(f"identity_{key}_invalid")
    rootfs = value.get("rootfs_diff_ids")
    if (
        not isinstance(rootfs, list)
        or not rootfs
        or not all(
            isinstance(item, str) and DIGEST.fullmatch(item) is not None
            for item in rootfs
        )
    ):
        raise PortableImageIdentityError("identity_rootfs_invalid")
    rootfs_hash = value.get("rootfs_diff_ids_sha256")
    if not isinstance(rootfs_hash, str) or SHA256.fullmatch(rootfs_hash) is None:
        raise PortableImageIdentityError("identity_rootfs_hash_invalid")
    if _sha256_bytes(_canonical_bytes(rootfs)) != rootfs_hash:
        raise PortableImageIdentityError("identity_rootfs_hash_mismatch")
    if value["representation"] == "docker-save":
        if value["manifest_digest"] is not None or value["index_digest"] is not None:
            raise PortableImageIdentityError(
                "identity_docker_descriptor_digest_invalid"
            )
    elif value["manifest_digest"] is None or value["index_digest"] is None:
        raise PortableImageIdentityError(
            "identity_oci_descriptor_digest_missing"
        )
    return PortableImageIdentity(
        schema=SCHEMA,
        representation=str(value["representation"]),
        archive_sha256=str(value["archive_sha256"]),
        archive_size_bytes=int(value["archive_size_bytes"]),
        os=str(value["os"]),
        architecture=str(value["architecture"]),
        variant=value["variant"],
        config_digest=str(value["config_digest"]),
        manifest_digest=value["manifest_digest"],
        index_digest=value["index_digest"],
        config_semantics_sha256=str(value["config_semantics_sha256"]),
        rootfs_diff_ids=tuple(rootfs),
        rootfs_diff_ids_sha256=str(value["rootfs_diff_ids_sha256"]),
    )
