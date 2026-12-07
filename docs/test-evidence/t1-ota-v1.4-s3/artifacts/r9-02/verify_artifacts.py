"""Verify downloaded, immutable GitHub Actions ZIPs for the R9-02 lab."""
import hashlib
import io
import json
from pathlib import Path
import sys
from zipfile import ZipFile

DIGESTS = {
    15860198124: "1871eaf5b1ea3a52d2ecf2e85a4210b812ed6759f5a42dfc58e9d17a94c431ce",
    15907502860: "020450090065f15e973a275cc74dd257882ea301d7a0d6c63b9909e3f15ea228",
    15907208386: "1cc009242d38a5ce48dbed9c9c38f06688603fd3a51b336b9c5e09fbfd148ad7",
}

def digest(data):
    return hashlib.sha256(data).hexdigest()

def verify_artifacts(root):
    for identifier, expected in DIGESTS.items():
        path, = root.glob(f"*/{identifier}.zip")
        raw = path.read_bytes()
        assert digest(raw) == expected
        with ZipFile(io.BytesIO(raw)) as outer:
            assert outer.testzip() is None
            record = dict(artifact=identifier, transport_sha256=expected, length=len(raw), crc=True)
            if identifier == 15860198124:
                verify_package(outer, record, "recovery.zip", 13,
                               "a68b2f6a572b8287a07318e18fb69a3633ed70e66528c40bc5d6975aa2820f1b",
                               "3f3d275d7e2839fe29d06ce4b69603d2a60339ad0768fce4357cb32d3db8fa05")
                verify_package(outer, record, "bootstrap.zip", 3,
                               "83a469085a263adbba3f178932e3ade4fbafd26609f7b9ccf8aabb77fee9a9c2",
                               "5be405c104cd1c72aaf21ab788666ceec77b10eca15fbe29d8776bb2e8b09e26")
                record["binding"] = json.loads(outer.read("binding.json"))
            if identifier == 15907502860:
                with ZipFile(io.BytesIO(outer.read("migration.zip"))) as migration:
                    verify_package(migration, record, "bridge.zip", 13,
                                   "f67895ae80b4b8eaf79cc2d8f3d55d42a3062c0598ad44cb2085b6c43ab8b55c",
                                   "4ee7ae91f7d08012d9f164e7982da1403d57354e8b40b5da2b87f6553e628c4c")
            if identifier == 15907208386:
                record["historical_case_files"] = sum(name.endswith(".jsonl") for name in outer.namelist())
            print(json.dumps(record, sort_keys=True))

def verify_package(outer, record, name, member_count, package_digest, pyz_digest):
    payload = outer.read(name)
    assert digest(payload) == package_digest
    with ZipFile(io.BytesIO(payload)) as inner:
        assert inner.testzip() is None
        manifest = json.loads(inner.read("manifest.json"))
        assert set(inner.namelist()) == set(manifest["files"]) | {"manifest.json"}
        assert len(manifest["files"]) == member_count
        assert all(digest(inner.read(file)) == expected for file, expected in manifest["files"].items())
        assert digest(inner.read("ha-recovery.pyz")) == pyz_digest
    record[name] = dict(sha256=package_digest, payloads=member_count, pyz_sha256=pyz_digest)

if __name__ == "__main__":
    verify_artifacts(Path(sys.argv[1]))
