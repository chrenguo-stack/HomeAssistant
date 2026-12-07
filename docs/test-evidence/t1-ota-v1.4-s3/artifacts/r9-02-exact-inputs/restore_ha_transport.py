"""Repackage the pinned, public HA OCI image for isolated validation."""
from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256
import io
import json
from pathlib import Path
import re
import sys
import tarfile
from urllib.parse import urlencode
from urllib.request import Request, urlopen

REGISTRY = "https://ghcr.io"
REPOSITORY = "home-assistant/home-assistant"
OCI_MANIFEST = "sha256:5881590fca108a6e6b5eb9fff1718baeddda9d6dd5b52d1594e3386fe33b4d66"
CONFIG = "sha256:59160fc724d82aa83186f577f46aa8c8abe40af4052502eb32b621943582a5f6"
IMAGE_TAG = "local/n3w-homeassistant:2026.10.4-5881590f"
ACCEPT = "application/vnd.oci.image.manifest.v1+json,application/vnd.docker.distribution.manifest.v2+json"


def acquire_token():
    query = urlencode(dict(service="ghcr.io", scope=f"repository:{REPOSITORY}:pull"))
    with urlopen(f"{REGISTRY}/token?{query}", timeout=30) as response:
        return json.load(response)["token"]


def registry_request(token, source, *, accept=None):
    headers = {"Accept": accept} if accept else {}
    request = Request(f"{REGISTRY}/v2/{REPOSITORY}/{source}", headers=headers)
    request.add_unredirected_header("Authorization", "Bearer " + token)
    return urlopen(request, timeout=50)


def blobname(digest):
    assert re.fullmatch(r"sha256:[0-9a-f]{64}", digest)
    return "blobs/sha256/" + digest.removeprefix("sha256:")


def fetch_blob(directory, token, descriptor):
    digest, size = descriptor["digest"], descriptor["size"]
    path = directory / blobname(digest)
    hasher = sha256()
    downloaded = 0
    part = path.with_suffix(".part")
    try:
        with registry_request(token, f"blobs/{digest}") as response, part.open("wb") as stream:
            while data := response.read(1 << 20):
                downloaded += len(data)
                assert downloaded <= size
                hasher.update(data)
                stream.write(data)
        assert downloaded == size and "sha256:" + hasher.hexdigest() == digest
        part.replace(path)
    finally:
        part.unlink(missing_ok=True)
    return downloaded


def json_member(archive, name, document):
    payload = json.dumps(document, sort_keys=True, separators=(",", ":")).encode()
    entry = tarfile.TarInfo(name)
    entry.size = len(payload)
    archive.addfile(entry, io.BytesIO(payload))


def recover(directory):
    (directory / "blobs/sha256").mkdir(parents=True, exist_ok=True)
    token = acquire_token()
    with registry_request(token, f"manifests/{OCI_MANIFEST}", accept=ACCEPT) as response:
        payload = response.read()
    assert "sha256:" + sha256(payload).hexdigest() == OCI_MANIFEST
    manifest = json.loads(payload)
    assert manifest["config"]["digest"] == CONFIG
    (directory / blobname(OCI_MANIFEST)).write_bytes(payload)
    descriptors = {item["digest"]: item for item in [manifest["config"], *manifest["layers"]]}
    with ThreadPoolExecutor(max_workers=4) as pool:
        tasks = [pool.submit(fetch_blob, directory, token, item) for item in descriptors.values()]
        for task in tasks:
            print(f"verified_blob_bytes={task.result()}", flush=True)

    index_entry = {
        "mediaType": manifest["mediaType"], "digest": OCI_MANIFEST, "size": len(payload),
        "platform": {"os": "linux", "architecture": "arm64"},
        "annotations": {"io.containerd.image.name": IMAGE_TAG,
                        "org.opencontainers.image.ref.name": IMAGE_TAG.split(":")[-1]},
    }
    docker_entry = {
        "Config": blobname(CONFIG), "RepoTags": [IMAGE_TAG],
        "Layers": [blobname(layer["digest"]) for layer in manifest["layers"]],
    }
    with tarfile.open(directory / "homeassistant-2026.10.4-arm64-oci.tar", "w") as archive:
        json_member(archive, "oci-layout", {"imageLayoutVersion": "1.0.0"})
        json_member(archive, "index.json", {"schemaVersion": 2, "manifests": [index_entry]})
        json_member(archive, "manifest.json", [docker_entry])
        for digest in [OCI_MANIFEST, *sorted(descriptors)]:
            name = blobname(digest)
            image_blob = directory / name
            with image_blob.open("rb") as stream:
                member = tarfile.TarInfo(name)
                member.size = image_blob.stat().st_size
                archive.addfile(member, stream)

if __name__ == "__main__":
    recover(Path(sys.argv[1]))
