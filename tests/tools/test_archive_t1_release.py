"""Exercise the private release archiver without network or real artifacts."""

import hashlib
import json
import sys

import pytest

from tools import archive_t1_release as archive


def test_archive_and_verify_offline(tmp_path, monkeypatch):
    original = json.loads(archive.MANIFEST.read_bytes())
    candidate = original["canonical_release_candidate"]
    fixture = tmp_path / "repo/docs/test-evidence/test/artifacts/fixture.json"
    fixture.parent.mkdir(parents=True)
    target = tmp_path / "private"
    calls = []

    def fake_gh(command, stdout, check):
        assert check
        endpoint = command[-1]
        assert endpoint.startswith(f"repos/{archive.REPO}/actions/artifacts/")
        assert endpoint.endswith("/zip")
        payload = endpoint.split("/")[-2].encode()
        calls.append(payload)
        stdout.write(payload)

    for item in candidate["artifacts"].values():
        sample = str(item["artifact_id"]).encode()
        item["size_bytes"] = len(sample)
        field = "zip_digest" if "zip_digest" in item else "digest"
        item[field] = "sha256:" + hashlib.sha256(sample).hexdigest()
    fixture.write_text(json.dumps(original), encoding="utf-8")
    monkeypatch.setattr(archive, "MANIFEST", fixture)
    monkeypatch.setattr(archive.subprocess, "run", fake_gh)
    monkeypatch.setattr(sys, "argv", ["archive", str(target)])
    archive.main()
    archive.main()
    assert len(calls) == 4
    assert len(list(target.glob("*.zip"))) == 4
    assert (target / "SHA256SUMS").is_file()
    monkeypatch.setattr(sys, "argv", ["archive", "--verify-only", str(target)])
    archive.main()
    victim = next(target.glob("*.zip"))
    victim.write_bytes(b"x" * victim.stat().st_size)
    with pytest.raises(SystemExit, match="mismatch"):
        archive.main()
    assert len(calls) == 4
