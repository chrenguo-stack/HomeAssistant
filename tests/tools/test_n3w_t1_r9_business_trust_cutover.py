import base64
import hashlib
import io
import json
import sys
from contextlib import contextmanager
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from n3w_t1_core_stack_release import canonical
from n3w_t1_core_updater_release_contract import (
    CHECKER_CAPABILITIES,
    INDEX_SCHEMA,
    TRUST_SCHEMA,
    SignedMetadata,
    verify_component_release,
)
from test_n3w_t1_core_updater_release_contract import EXPIRY, make_manifest, make_signer

sys.path.append(str(Path(__file__).resolve().parents[2] / "experiments/n3w_t1_updater"))
import apply_r9_03_spare_business_trust as cutover


@pytest.fixture
def inputs(tmp_path):
    signer = tmp_path / "new"
    old = tmp_path / "old"
    signer.mkdir()
    old.mkdir()
    key, sign = make_signer(signer)
    prior, _ = make_signer(old)
    def sha(raw):
        return hashlib.sha256(raw).hexdigest()

    manifest, tar = make_manifest()
    serialized = canonical(manifest)
    index = canonical({"schema": INDEX_SCHEMA, "sequence": 6, "expires_at_unix": EXPIRY, "entries": [
        {"component": "manager", "release_path": "fixture/release.json", "release_sha256": sha(serialized),
         "release_id": manifest["target"]["release_id"]},
    ]})
    index_sig, manifest_sig = sign(index), sign(serialized)
    release = verify_component_release(SignedMetadata(index, index_sig, serialized, manifest_sig),
                                       key=key, minimum_sequence=6, updater_version="0.2.0",
                                       updater_capabilities=CHECKER_CAPABILITIES)
    scope = {"scope": "SPARE_T1_MANAGER_S1_CHANNEL_ONLY", "next_sequence": 6,
             "origin": "https://ota.hahub.top/host/s1-06-test/", "previous_index_sequence": 5,
             "target_release_id": release.pin.release_id,
             "previous_business_key_sha256": sha(prior), "replacement_business_key_sha256": sha(key),
             "predecessor_runtime_sha256": release.predecessor_runtime_sha256}
    public = {"replacement_public_key_der_base64": base64.b64encode(key).decode()}
    files = {"index.json": index, "index.json.sig": index_sig, "release.json": serialized,
             "release.json.sig": manifest_sig, "compatibility.json": b"fixture review"}
    proof = {"scope": scope["scope"], "target_release_id": scope["target_release_id"],
             "index_sequence": 6, "independent_formal_signature_verification": "PASS",
             "predecessor_runtime_sha256": scope["predecessor_runtime_sha256"],
             "replacement_business_key_sha256": scope["replacement_business_key_sha256"],
             "return_members": {name: {"bytes": len(raw), "sha256": sha(raw)} for name, raw in files.items()},
             "predecessor_release_id": release.predecessor_id, "expires_at_unix": EXPIRY,
             "tar_bytes": len(tar), "tar_sha256": sha(tar)}
    root = tmp_path / "signed-releases"
    root.mkdir(mode=0o700)
    old_raw = canonical({"schema": TRUST_SCHEMA, "base_url": scope["origin"], "minimum_index_sequence": 5,
                         "public_key_der_base64": base64.b64encode(prior).decode()})
    cutover.atomic_policy(root / "trust.json", old_raw)
    return SimpleNamespace(root=root, scope=scope, public=public, proof=proof, release=release,
                           key=key, files=files, tar=tar, old_raw=old_raw)


def serve(monkeypatch, data, *, corrupted=None, corrupt_archive=False, flip_index=False, stream=io.BytesIO):
    route = {name: value for name, value in data.files.items()}
    route["release.json.compatibility.json"] = route["compatibility.json"]
    counts = {}

    def fetch(host, path, limit):
        assert host == "ota.hahub.top" and path.startswith("/host/s1-06-test/")
        name = path.rsplit("/", 1)[-1]
        counts[name] = counts.get(name, 0) + 1
        value = route[name]
        assert len(value) <= limit
        if name == corrupted or (flip_index and name == "index.json" and counts[name] > 1):
            return value[:-1] + bytes((value[-1] ^ 1,))
        return value

    @contextmanager
    def archive(host, path, length):
        assert host == "ota.hahub.top" and path == "/host/s1-06-test/fixture/image.tar"
        assert length == len(data.tar)
        yield stream(bytes((data.tar[0] ^ 1,)) + data.tar[1:] if corrupt_archive else data.tar)

    monkeypatch.setattr("n3w_t1_core_updater_signed_release._fetch_https", fetch)
    monkeypatch.setattr("n3w_t1_core_updater_signed_release.open_release_archive", archive)


def test_real_signed_publication_readback(inputs, monkeypatch):
    serve(monkeypatch, inputs)
    report = {}
    assert cutover.verify_published(inputs.scope, inputs.proof, inputs.key, report) == inputs.release
    assert report["published_metadata"] == "VERIFIED"
    assert report["archive_downloaded_bytes"] == report["archive_expected_bytes"] == len(inputs.tar)


@pytest.mark.parametrize(("options", "error"), [
    ({"corrupted": "index.json.sig"}, "published_file_bytes_differ"),
    ({"corrupted": "release.json.compatibility.json"}, "published_file_bytes_differ"),
    ({"flip_index": True}, "published_file_bytes_differ"),
    ({"corrupt_archive": True}, "published_archive_digest_differs"),
])
def test_publication_mismatch_stops(inputs, monkeypatch, options, error):
    serve(monkeypatch, inputs, **options)
    with pytest.raises(RuntimeError, match=error):
        cutover.verify_published(inputs.scope, inputs.proof, inputs.key, {})
    assert (inputs.root / "trust.json").read_bytes() == inputs.old_raw


def test_slow_archive_can_finish_after_previous_deadline(inputs, monkeypatch, capsys):
    class SlowStream(io.BytesIO):
        def read1(self, size=-1):
            return super().read1(min(size, (len(inputs.tar) + 1) // 2))

    clock = iter([0, 0, 421, 790, 791])
    monkeypatch.setattr(cutover, "time", SimpleNamespace(monotonic=lambda: next(clock)))
    serve(monkeypatch, inputs, stream=SlowStream)
    report = {}
    assert cutover.verify_published(inputs.scope, inputs.proof, inputs.key, report) == inputs.release
    assert report["archive_elapsed_seconds"] == 791
    assert f"HTTPS TAR {len(inputs.tar)}/{len(inputs.tar)} bytes (421 s)" in capsys.readouterr().err


def test_total_archive_timeout_preserves_partial_progress(inputs, monkeypatch):
    class PartialStream(io.BytesIO):
        def read1(self, size=-1):
            return super().read1(min(size, 32))

    clock = iter([0, 0, 1801, 1802])
    monkeypatch.setattr(cutover, "time", SimpleNamespace(monotonic=lambda: next(clock)))
    serve(monkeypatch, inputs, stream=PartialStream)
    report = {}
    with pytest.raises(RuntimeError, match="published_archive_download_timeout"):
        cutover.verify_published(inputs.scope, inputs.proof, inputs.key, report)
    assert report["archive_downloaded_bytes"] == 32
    assert report["archive_elapsed_seconds"] == 1802
    assert (inputs.root / "trust.json").read_bytes() == inputs.old_raw


def test_archive_read_idle_timeout_has_distinct_reason(inputs, monkeypatch):
    class IdleStream(io.BytesIO):
        def read1(self, size=-1):
            raise TimeoutError

    serve(monkeypatch, inputs, stream=IdleStream)
    report = {}
    with pytest.raises(RuntimeError, match="published_archive_read_idle_timeout"):
        cutover.verify_published(inputs.scope, inputs.proof, inputs.key, report)
    assert report["archive_downloaded_bytes"] == 0
    assert (inputs.root / "trust.json").read_bytes() == inputs.old_raw


def test_switch_backs_up_policy_and_retries_without_writing(inputs):
    require_idle = Mock()
    args = (inputs.root, inputs.scope, inputs.public, inputs.release, require_idle)
    assert cutover.switch_locked(*args) == "REGISTERED"
    backup = inputs.root / "trust.r9-03-seq6.before.json"
    assert backup.read_bytes() == inputs.old_raw
    now = inputs.root / "trust.json"
    assert json.loads(now.read_bytes())["minimum_index_sequence"] == 6
    inode = now.stat().st_ino
    assert cutover.switch_locked(*args) == "ALREADY_REGISTERED"
    assert now.stat().st_ino == inode


def test_busy_spare_and_expired_signature_leave_original_policy(inputs):
    busy = Mock(side_effect=RuntimeError("ota_transaction_active"))
    args = (inputs.root, inputs.scope, inputs.public)
    with pytest.raises(RuntimeError, match="ota_transaction_active"):
        cutover.switch_locked(*args, inputs.release, busy)
    with pytest.raises(RuntimeError, match="signed_release_expired"):
        cutover.switch_locked(*args, SimpleNamespace(expires_at_unix=1), Mock())
    assert not (inputs.root / "trust.r9-03-seq6.before.json").exists()
    assert (inputs.root / "trust.json").read_bytes() == inputs.old_raw


def test_post_replace_guard_restores_old_bytes(inputs):
    changed = Mock(side_effect=[None, RuntimeError("spare_predecessor_differs")])
    with pytest.raises(RuntimeError, match="spare_predecessor_differs"):
        cutover.switch_locked(inputs.root, inputs.scope, inputs.public, inputs.release, changed)
    assert (inputs.root / "trust.json").read_bytes() == inputs.old_raw
    assert (inputs.root / "trust.r9-03-seq6.before.json").read_bytes() == inputs.old_raw


def test_apply_writes_only_business_policy_and_backup(inputs, monkeypatch):
    state = inputs.root.parent
    state.chmod(0o700)
    (state / ".product-intent-worker").touch(mode=0o600)
    updater = state / "updater-trust.json"
    updater_bytes = b"fixture updater trust"
    cutover.atomic_policy(updater, updater_bytes)
    updater_key = b"fixture updater public key"
    inputs.scope["updater_key_sha256"] = hashlib.sha256(updater_key).hexdigest()
    monkeypatch.setattr(cutover.baseline, "STATE", state)
    monkeypatch.setattr("n3w_t1_core_updater_self_update._updater_trust_key", lambda _: updater_key)
    monkeypatch.setattr("n3w_t1_core_updater_host.LocalHost._observe_runtime_bindings_v2", lambda _: {})
    monkeypatch.setattr("n3w_t1_core_updater_release_contract.read_accepted_release",
                        lambda _: {"release_id": inputs.release.predecessor_id})
    monkeypatch.setattr("n3w_t1_core_updater_release_contract.release_runtime_sha256",
                        lambda *_: inputs.release.predecessor_runtime_sha256)
    serve(monkeypatch, inputs, corrupt_archive=True)
    report = {}
    with pytest.raises(RuntimeError, match="published_archive_digest_differs"):
        cutover.apply(inputs.scope, inputs.proof, inputs.public, report)
    assert (inputs.root / "trust.json").read_bytes() == inputs.old_raw
    assert not (inputs.root / "trust.r9-03-seq6.before.json").exists()
    serve(monkeypatch, inputs)
    cutover.apply(inputs.scope, inputs.proof, inputs.public, report)
    assert report["https"] == "VERIFIED" and report["trust"] == "REGISTERED"
    assert set(inputs.root.iterdir()) == {inputs.root / "trust.json", inputs.root / "trust.r9-03-seq6.before.json"}
    assert updater.read_bytes() == updater_bytes
