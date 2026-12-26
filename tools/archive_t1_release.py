"""Copy and verify the four private R10-04 ZIPs without extracting or deleting them."""

import argparse
import hashlib
import json
import os
import shutil
import subprocess
import tempfile
from pathlib import Path

MANIFEST = (
    Path(__file__).resolve().parents[1]
    / "docs/test-evidence/t1-ota-v1.4-s4/artifacts/r10-04-release-package-readiness.json"
)
REPO = "chrenguo-stack/HomeAssistant"
EXPECTED = {16026457151, 16026690159, 16025617038, 16024420424}


def checksum(path):
    digest = hashlib.sha256()
    with path.open("rb") as source:
        for block in iter(lambda: source.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def verify(path, size, digest):
    if path.is_symlink() or not path.is_file():
        raise SystemExit(f"Missing or unsafe file: {path.name}")
    if path.stat().st_size != size or checksum(path) != digest:
        raise SystemExit(f"Size or digest mismatch: {path.name}")


def save(path, size, digest, artifact_id=None, payload=None):
    if path.exists() or path.is_symlink():
        verify(path, size, digest)
        return
    if shutil.disk_usage(path.parent).free < 2 * size + 64 * 1024 * 1024:
        raise SystemExit(f"Insufficient space for {path.name}")
    with tempfile.TemporaryDirectory(dir=path.parent) as work:
        tmp = Path(work) / "copy"
        with tmp.open("xb") as target:
            if payload is not None:
                target.write(payload)
            else:
                subprocess.run(
                    ["gh", "api", "--hostname", "github.com",
                     f"repos/{REPO}/actions/artifacts/{artifact_id}/zip"],
                    stdout=target, check=True,
                )
        verify(tmp, size, digest)
        # Publish only complete files. Do not overwrite existing destinations.
        with tmp.open("rb") as src, path.open("xb") as dst:
            shutil.copyfileobj(src, dst, 1024 * 1024)
    verify(path, size, digest)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path)
    parser.add_argument("--verify-only", action="store_true")
    args = parser.parse_args()
    os.umask(0o077)
    root = args.directory.resolve()
    if root.is_relative_to(MANIFEST.parents[4]):
        raise SystemExit("Choose a private destination outside the source checkout")
    raw = MANIFEST.read_bytes()
    candidate = json.loads(raw)["canonical_release_candidate"]
    items = candidate["artifacts"]
    if candidate["repository"] != REPO or len(items) != 4 or {
        item["artifact_id"] for item in items.values()
    } != EXPECTED:
        raise SystemExit("Unexpected archive manifest")
    if not args.verify_only:
        root.mkdir(mode=0o700, parents=True, exist_ok=True)
    sums = []
    for key, item in sorted(items.items()):
        aid = item["artifact_id"]
        name = f"{aid}-{key}.zip"
        if Path(name).name != name:
            raise SystemExit("Unexpected artifact name")
        digest = (item.get("zip_digest") or item["digest"]).removeprefix("sha256:")
        size = item["size_bytes"]
        if not args.verify_only:
            save(root / name, size, digest, artifact_id=aid)
        verify(root / name, size, digest)
        sums.append(f"{digest}  {name}\n")
        print(f"Verified {name}", flush=True)
    sums.append(f"{hashlib.sha256(raw).hexdigest()}  {MANIFEST.name}\n")
    for name, content in [(MANIFEST.name, raw), ("SHA256SUMS", "".join(sums).encode())]:
        digest = hashlib.sha256(content).hexdigest()
        if not args.verify_only:
            save(root / name, len(content), digest, payload=content)
        verify(root / name, len(content), digest)
    print("Verified four ZIPs, release manifest and SHA256SUMS")


if __name__ == "__main__":
    main()
