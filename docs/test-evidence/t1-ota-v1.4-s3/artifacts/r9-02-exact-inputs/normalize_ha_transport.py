"""Build a deterministic Docker transport from pinned HA OCI layers."""
from hashlib import sha256
import gzip
import io
import json
from pathlib import Path
import subprocess
import sys
import tarfile

from restore_ha_transport import CONFIG, IMAGE_TAG, OCI_MANIFEST, blobname, json_member


def verify_layer(directory, descriptor, expected_diff_id):
    blob = directory / blobname(descriptor["digest"])
    assert descriptor["mediaType"] == "application/vnd.oci.image.layer.v1.tar+zstd"
    with blob.open("rb") as content:
        from hashlib import file_digest
        assert "sha256:" + file_digest(content, "sha256").hexdigest() == descriptor["digest"]
    decompressed = sha256()
    size = 0
    with subprocess.Popen(["zstd", "-dc", "--", str(blob)], stdout=subprocess.PIPE) as process:
        assert process.stdout is not None
        while chunk := process.stdout.read(1 << 20):
            size += len(chunk)
            decompressed.update(chunk)
        assert process.wait() == 0
    assert "sha256:" + decompressed.hexdigest() == expected_diff_id
    return blob, size


def normalize(directory):
    manifest_raw = (directory / blobname(OCI_MANIFEST)).read_bytes()
    assert "sha256:" + sha256(manifest_raw).hexdigest() == OCI_MANIFEST
    manifest = json.loads(manifest_raw)
    config_raw = (directory / blobname(CONFIG)).read_bytes()
    assert "sha256:" + sha256(config_raw).hexdigest() == CONFIG
    config = json.loads(config_raw)
    assert config["architecture"] == "arm64" and config["os"] == "linux"
    diff_ids = config["rootfs"]["diff_ids"]
    original = manifest["layers"]
    assert len(original) == len(diff_ids) == 22
    layers = []
    for number, (source, diff) in enumerate(zip(original, diff_ids, strict=True), 1):
        blob, size = verify_layer(directory, source, diff)
        layers.append((f"layer-{number:02d}/layer.tar", blob, size))

    config_name = CONFIG.removeprefix("sha256:") + ".json"
    target = directory / "homeassistant-2026.10.4-arm64-accepted-format.tar.gz"
    with target.open("wb") as output, gzip.GzipFile(filename="", mode="wb", fileobj=output, mtime=0,
                                                    compresslevel=1) as compressed, tarfile.open(
        mode="w|", fileobj=compressed,
    ) as archive:
        info = tarfile.TarInfo(config_name)
        info.size = len(config_raw)
        archive.addfile(info, io.BytesIO(config_raw))
        json_member(archive, "manifest.json", [{
            "Config": config_name, "RepoTags": [IMAGE_TAG], "Layers": [layer[0] for layer in layers],
        }])
        for name, blob, size in layers:
            with subprocess.Popen(["zstd", "-dc", "--", str(blob)], stdout=subprocess.PIPE) as process:
                info = tarfile.TarInfo(name)
                info.size = size
                archive.addfile(info, process.stdout)
                assert process.wait() == 0
        print(f"ZSTD_LAYERS_VERIFIED={len(layers)} ROOTFS_BYTES={sum(layer[2] for layer in layers)}", flush=True)

if __name__ == "__main__":
    normalize(Path(sys.argv[1]))
