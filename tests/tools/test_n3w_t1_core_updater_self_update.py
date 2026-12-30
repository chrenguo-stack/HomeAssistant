from __future__ import annotations

import base64
import io
import json
import stat
import subprocess
import sys
import zipfile
from pathlib import Path
from types import SimpleNamespace

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools"))

import n3w_t1_core_updater_artifact_contract as artifacts
import n3w_t1_core_updater_ha_recovery_deploy as deploy
import n3w_t1_core_updater_self_update as update
import n3w_t1_core_updater_controller as trial_controller
from n3w_t1_core_updater import main
from n3w_t1_core_updater_product_intent import JOURNAL_FILE, JOURNAL_SCHEMA
from n3w_t1_core_updater_release_contract import TRUST_SCHEMA as COMPONENT_TRUST_SCHEMA
from n3w_t1_core_updater_v2_common import UpdaterV2Error, canonical, sha256_bytes
from test_n3w_t1_core_updater_release_contract import make_signer


def put(path, value):
    path.write_bytes(canonical(value))
    path.chmod(0o600)


def write_zip(path, members, *, links=()):
    with zipfile.ZipFile(path, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        for name, content in members.items():
            if name in links:
                entry = zipfile.ZipInfo(name)
                entry.create_system = 3
                entry.external_attr = (stat.S_IFLNK | 0o777) << 16
                archive.writestr(entry, content)
            else:
                archive.writestr(name, content)


@pytest.fixture(scope="module")
def recovery(tmp_path_factory):
    head = subprocess.check_output(("git", "rev-parse", "HEAD"), cwd=ROOT, text=True).strip()
    directory = tmp_path_factory.mktemp("updater-package") / "recovery"
    deploy.build(ROOT, head, directory)
    return directory


@pytest.fixture
def offer(tmp_path, recovery):
    key, sign = make_signer(tmp_path)
    state = tmp_path / "state"
    state.mkdir(mode=0o700)
    installed = tmp_path / "installed.pyz"
    installed.write_bytes(b"fixture predecessor executable")
    before = {
        "updater_version": "0.1.0",
        "updater_pyz_sha256": sha256_bytes(installed.read_bytes()),
    }
    installed_record = {"schema": update.INSTALLED_SCHEMA, **before, "highest_accepted_version": "0.1.0"}
    key_text = base64.b64encode(key).decode()
    put(state / "updater-trust.json", {"schema": update.TRUST_SCHEMA, "public_key_der_base64": key_text})
    put(state / "updater-installed.json", installed_record)
    package = tmp_path / "offer"
    package.mkdir()
    archive = package / update.RECOVERY_PACKAGE
    members = {path.name: path.read_bytes() for path in recovery.iterdir()}
    write_zip(archive, members)
    recovery_manifest = json.loads(members[deploy.MANIFEST])
    with zipfile.ZipFile(io.BytesIO(members[deploy.ARCHIVE])) as pyz:
        checker = pyz.read(update.CHECKER_MEMBER)
    document = {
        "schema": update.RELEASE_SCHEMA,
        "updater_version": "0.2.0",
        "source_head": recovery_manifest["source_head"],
        "updater_pyz_sha256": recovery_manifest["files"][deploy.ARCHIVE],
        "checker_version": "0.1.0",
        "checker_sha256": sha256_bytes(checker),
        "artifact_id": 23,
        "artifact_name": "updater-fixture-0.2.0",
        "artifact_digest_sha256": sha256_bytes(archive.read_bytes()),
        "artifact_size_bytes": archive.stat().st_size,
        "recovery_manifest_sha256": sha256_bytes(members[deploy.MANIFEST]),
        "supported_target_schemas": sorted(update.REQUIRED_TARGET_SCHEMAS),
        "supported_transaction_schemas": sorted(update.REQUIRED_TRANSACTION_SCHEMAS),
        "supported_stack_release_schemas": sorted(update.REQUIRED_STACK_RELEASE_SCHEMAS),
        "capabilities": sorted(update.REQUIRED_CAPABILITIES),
        "release_state": "APPROVED",
        "expires_at_unix": 2147483647,
        "predecessor": before,
    }

    def publish_signature(raw=None, *, signer=sign):
        raw = canonical(document) if raw is None else raw
        (package / update.RELEASE_MANIFEST).write_bytes(raw)
        (package / update.RELEASE_SIGNATURE).write_bytes(signer(raw))

    publish_signature()
    return SimpleNamespace(
        state=state, installed=installed, installed_record=installed_record, key=key_text,
        package=package, document=document, members=members, archive=archive, publish_signature=publish_signature,
    )


def verify(offer):
    return update.verify_local_updater_release(offer.package, state_root=offer.state, installed_pyz=offer.installed)


def cli_args(command, offer):
    return [
        command, "--package", str(offer.package), "--state-root", str(offer.state),
        "--installed-pyz", str(offer.installed),
    ]


def test_engineering_entry_verifies_signed_release_without_installing(offer, capsys):
    assert main(cli_args("check-updater-release", offer)) == 0
    result = json.loads(capsys.readouterr().out)
    assert result == {
        "status": "PASS", "updater_version": "0.2.0", "checker_version": "0.1.0",
        "source_head": offer.document["source_head"], "updater_pyz_sha256": offer.document["updater_pyz_sha256"],
        "artifact_id": 23, "artifact_digest_sha256": offer.document["artifact_digest_sha256"],
        "manifest_sha256": sha256_bytes((offer.package / update.RELEASE_MANIFEST).read_bytes()),
    }
    release = verify(offer)
    assert dict(release.payload) == {name: offer.members[name] for name in deploy.DESTINATIONS}
    assert offer.installed.read_bytes() == b"fixture predecessor executable"
    assert json.loads((offer.state / "updater-installed.json").read_bytes()) == offer.installed_record


def test_built_pyz_contains_host_verification_entry(recovery):
    result = subprocess.check_output(
        (sys.executable, "-I", str(recovery / deploy.ARCHIVE), "check-updater-release", "--help"), text=True,
    )
    assert "--package" in result
    assert "--require-idle" in result
    assert "--state-root" not in result
    with zipfile.ZipFile(recovery / deploy.ARCHIVE) as archive:
        assert "n3w_t1_core_updater_self_update.py" in archive.namelist()


def test_cli_preflight_checks_queue_without_claiming_authority(offer, capsys):
    args = cli_args("check-updater-release", offer) + ["--require-idle"]
    assert main(args) == 0
    assert json.loads(capsys.readouterr().out)["maintenance_idle"]
    offer_id = "manager:" + "f" * 64
    journal = offer.state / JOURNAL_FILE
    put(journal, {
        "schema": JOURNAL_SCHEMA,
        "active": offer_id,
        "offers": {offer_id: {"digest": "f" * 64, "action": "UPGRADE", "state": "QUEUED", "transaction": None}},
    })
    before = journal.read_bytes()
    assert main(args) == 1
    assert json.loads(capsys.readouterr().out) == {"status": "REJECTED", "reason": "product_intent_pending"}
    assert journal.read_bytes() == before


@pytest.mark.parametrize(
    ("key", "value", "reason"),
    [
        ("updater_version", "0.1.0", "updater_release_replay_or_downgrade"),
        ("updater_version", "0.0.9", "updater_release_replay_or_downgrade"),
        ("updater_version", "0.02.0", "updater_release_version_invalid"),
        ("expires_at_unix", 1, "signed_release_expired"),
        ("artifact_id", True, "updater_release_identity_invalid"),
        ("artifact_size_bytes", 1, "updater_release_archive_binding_mismatch"),
        ("source_head", "1" * 40, "updater_release_source_head_mismatch"),
        ("updater_pyz_sha256", "1" * 64, "updater_release_payload_digest_mismatch"),
        ("checker_sha256", "1" * 64, "updater_release_checker_digest_mismatch"),
        ("recovery_manifest_sha256", "1" * 64, "updater_release_recovery_manifest_mismatch"),
        ("supported_transaction_schemas", [deploy.SCHEMA], "updater_release_compatibility_unsupported"),
        ("capabilities", ["STACK_RELEASE_V1", "STACK_RELEASE_V1"], "updater_release_compatibility_unsupported"),
        ("release_state", "DRAFT", "updater_release_identity_invalid"),
        ("predecessor", {"updater_version": "0.1.0", "updater_pyz_sha256": "1" * 64},
         "updater_release_predecessor_mismatch"),
    ],
)
def test_invalid_signed_contract_is_rejected(offer, key, value, reason):
    offer.document[key] = value
    offer.publish_signature()
    with pytest.raises(UpdaterV2Error, match=reason):
        verify(offer)


def test_high_water_blocks_replay_after_restoring_predecessor(offer):
    offer.installed_record["highest_accepted_version"] = "0.2.0"
    put(offer.state / "updater-installed.json", offer.installed_record)
    with pytest.raises(UpdaterV2Error, match="updater_release_replay_or_downgrade"):
        verify(offer)


@pytest.mark.parametrize("fault", ["wrong_signer", "modified_metadata", "duplicate_signed_field", "component_trust"])
def test_signature_and_purpose_are_verified(offer, tmp_path, fault):
    reason = "signed_release_signature_invalid"
    if fault == "wrong_signer":
        wrong = tmp_path / "wrong"
        wrong.mkdir()
        _, sign = make_signer(wrong)
        offer.publish_signature(signer=sign)
    elif fault == "modified_metadata":
        offer.document["artifact_id"] = 99
        (offer.package / update.RELEASE_MANIFEST).write_bytes(canonical(offer.document))
    elif fault == "duplicate_signed_field":
        raw = canonical(offer.document).replace(b'{"artifact_digest_sha256"', b'{"artifact_id":23,"artifact_digest_sha256"', 1)
        offer.publish_signature(raw)
        reason = "signed_release_json_invalid"
    else:
        put(offer.state / "updater-trust.json", {
            "schema": COMPONENT_TRUST_SCHEMA, "public_key_der_base64": offer.key,
            "base_url": "https://example.com/fixtures", "minimum_index_sequence": 1,
        })
        reason = "signed_release_document_invalid"
    with pytest.raises(UpdaterV2Error, match=reason):
        verify(offer)


@pytest.mark.parametrize("fault", ["writable_trust", "symlink_trust", "installed_drift"])
def test_local_authority_rejects_unsafe_or_wrong_host_inputs(offer, tmp_path, fault):
    trust = offer.state / "updater-trust.json"
    reason = "ha_ota_ipc_release_input_unavailable"
    if fault == "writable_trust":
        trust.chmod(0o666)
    elif fault == "symlink_trust":
        replacement = tmp_path / "trust-copy.json"
        trust.rename(replacement)
        trust.symlink_to(replacement)
    else:
        offer.installed.write_bytes(b"unexpected executable")
        reason = "updater_release_installed_pyz_mismatch"
    with pytest.raises(UpdaterV2Error, match=reason):
        verify(offer)


@pytest.mark.parametrize(
    ("fault", "reason"),
    [
        ("swapped_zip", "updater_release_archive_binding_mismatch"),
        ("changed_payload", "updater_release_payload_digest_mismatch"),
        ("extra_member", "updater_release_archive_members_mismatch"),
        ("nonregular_member", "updater_release_archive_member_invalid"),
    ],
)
def test_zip_and_manifest_bind_all_members(offer, fault, reason):
    if fault == "extra_member":
        offer.members["extra.txt"] = b"unbound member"
    if fault in {"swapped_zip", "changed_payload"}:
        offer.members[deploy.RECOVERY_TIMER] += b"\n"
    links = (deploy.RECOVERY_TIMER,) if fault == "nonregular_member" else ()
    write_zip(offer.archive, offer.members, links=links)
    if fault != "swapped_zip":
        offer.document["artifact_size_bytes"] = offer.archive.stat().st_size
        offer.document["artifact_digest_sha256"] = sha256_bytes(offer.archive.read_bytes())
        offer.publish_signature()
    with pytest.raises(UpdaterV2Error, match=reason):
        verify(offer)


def test_archive_publication_is_append_only_including_idempotent_retry(offer, tmp_path, capsys):
    archive = tmp_path / "archive"
    archive.mkdir()
    args = cli_args("archive-updater-release", offer) + ["--archive-root", str(archive)]
    assert main(args) == 0
    assert json.loads(capsys.readouterr().out)["archived"]
    path = archive / "0.2.0"
    original = {p.name: p.read_bytes() for p in path.iterdir()}
    inode = path.stat().st_ino
    assert original[update.RELEASE_MANIFEST] == (offer.package / update.RELEASE_MANIFEST).read_bytes()
    assert main(args) == 0
    assert path.stat().st_ino == inode
    capsys.readouterr()
    offer.document["artifact_id"] = 99
    offer.publish_signature()
    assert main(args) == 1
    assert json.loads(capsys.readouterr().out)["reason"] == "updater_release_archive_version_conflict"
    assert {p.name: p.read_bytes() for p in path.iterdir()} == original
    assert path.stat().st_ino == inode


def test_archive_interruption_leaves_version_available_for_retry(offer, tmp_path, monkeypatch):
    archive = tmp_path / "archive"
    archive.mkdir()
    release = verify(offer)
    original_publish = deploy._publish

    def interrupt_on_signature(path, content, created):
        if path.name == update.RELEASE_SIGNATURE:
            raise OSError("injected archive write failure")
        original_publish(path, content, created)

    with monkeypatch.context() as patch:
        patch.setattr(artifacts, "_publish", interrupt_on_signature)
        with pytest.raises(OSError, match="injected archive write failure"):
            update.archive_verified_updater_release(release, archive)
    assert not list(archive.iterdir())
    assert update.archive_verified_updater_release(release, archive) == archive / "0.2.0"


@pytest.mark.parametrize("key_policy", ["shared", "distinct", "invalid", "invalid_origin", "invalid_sequence"])
def test_updater_trust_is_distinct_from_enrolled_business_trust(offer, tmp_path, key_policy):
    business = offer.state / "signed-releases"
    business.mkdir(mode=0o700)
    key = offer.key
    if key_policy in ("distinct", "invalid_origin", "invalid_sequence"):
        signer_root = tmp_path / "business-signer"
        signer_root.mkdir()
        key = base64.b64encode(make_signer(signer_root)[0]).decode()
    policy = business / "trust.json"
    put(policy, {
        "schema": COMPONENT_TRUST_SCHEMA, "public_key_der_base64": key,
        "base_url": "http://example.com/fixtures" if key_policy == "invalid_origin" else "https://example.com/fixtures",
        "minimum_index_sequence": True if key_policy == "invalid_sequence" else 1,
    })
    if key_policy == "distinct":
        assert verify(offer).public()["status"] == "PASS"
    else:
        if key_policy == "invalid":
            policy.chmod(0o666)
        reason = {
            "shared": "updater_release_shared_business_key",
            "invalid": "ha_ota_ipc_release_input_unavailable",
            "invalid_origin": "signed_release_origin_invalid",
            "invalid_sequence": "signed_release_sequence_policy_invalid",
        }[key_policy]
        with pytest.raises(UpdaterV2Error, match=reason):
            verify(offer)


def test_independent_bootstrap_artifact_never_expands_the_signed_recovery_zip(offer, recovery, tmp_path):
    source_head = json.loads((recovery / deploy.MANIFEST).read_bytes())["source_head"]
    base = tmp_path / "bootstrap"
    digest = deploy.build_updater_bootstrap(ROOT, source_head, base)
    assert digest == deploy.build_updater_bootstrap(ROOT, source_head, tmp_path / "repeat")
    assert {p.name for p in base.iterdir()} == {deploy.ARCHIVE, deploy.MANIFEST, *deploy.BOOTSTRAP_UNITS}
    assert all(not (recovery / unit).exists() for unit in deploy.BOOTSTRAP_UNITS)
    assert len(verify(offer).payload) == 13
    with zipfile.ZipFile(base / deploy.ARCHIVE) as pyz:
        assert set(pyz.namelist()) == {"__main__.py", *(name + ".py" for name in deploy.FIXED_MODULES)}
        for module in deploy.FIXED_MODULES:
            assert pyz.read(module + ".py") == subprocess.check_output((
                "git", "show", f"{source_head}:tools/{module}.py",
            ), cwd=ROOT)
    unit = deploy.BOOTSTRAP_UNITS[0]
    offer.members[unit] = (base / unit).read_bytes()
    write_zip(offer.archive, offer.members)
    offer.document["artifact_size_bytes"] = offer.archive.stat().st_size
    offer.document["artifact_digest_sha256"] = sha256_bytes(offer.archive.read_bytes())
    offer.publish_signature()
    with pytest.raises(UpdaterV2Error, match="updater_release_archive_members_mismatch"):
        verify(offer)


@pytest.fixture
def enrolled_host(offer, tmp_path):
    import n3w_t1_core_updater_startup_contract as trial_startup_contract

    host = tmp_path / "host"
    (host / "var/lib/n3w-t1-maintenance").mkdir(parents=True, mode=0o700)
    releases = host / "opt/n3w-t1-core-updater/releases"
    previous = releases / "0.1.0" / deploy.ARCHIVE
    previous.parent.mkdir(parents=True)
    previous.write_bytes(offer.installed.read_bytes())
    put(offer.state / trial_startup_contract.ACTIVATION_RECORD, update.new_idle_activation_record(
        trial_startup_contract.Slot("0.1.0", offer.installed_record["updater_pyz_sha256"]),
    ))
    base = tmp_path / "bootstrap"
    deploy.build_updater_bootstrap(ROOT, offer.document["source_head"], base)
    put(offer.state / "updater-bootstrap.json", json.loads((base / deploy.MANIFEST).read_bytes()))
    launcher = host / deploy.DESTINATIONS[deploy.ARCHIVE]
    launcher.write_bytes((base / deploy.ARCHIVE).read_bytes())
    launcher.chmod(0o644)
    for unit in deploy.BOOTSTRAP_UNITS:
        path = host / "etc/systemd/system" / unit
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes((base / unit).read_bytes())
        path.chmod(0o644)
    for name, relative in deploy.DESTINATIONS.items():
        if name != deploy.ARCHIVE:
            path = host / relative
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(offer.members[name])
            path.chmod(0o644)
    grant = {
        "schema": update.TRIAL_AUTHORIZATION_SCHEMA,
        "manifest_sha256": sha256_bytes((offer.package / update.RELEASE_MANIFEST).read_bytes()),
        "predecessor_pyz_sha256": offer.installed_record["updater_pyz_sha256"],
        "expires_at_unix": 2147483647,
    }
    put(offer.state / "updater-trial-authorization.json", grant)
    return host, releases, previous


def arm(offer, enrolled_host):
    host, releases, _ = enrolled_host
    return update.arm_local_updater_trial(offer.package, state_root=offer.state, releases=releases, host_root=host)


@pytest.mark.parametrize(("fault", "reason"), [
    ("signature", "signed_release_signature_invalid"),
    ("archive", "updater_release_archive_binding_mismatch"),
    ("expiry", "signed_release_expired"),
])
def test_invalid_signed_offer_never_publishes_a_slot_or_changes_host_records(offer, enrolled_host, fault, reason):
    _, releases, previous = enrolled_host
    if fault == "signature":
        signature = offer.package / update.RELEASE_SIGNATURE
        raw = signature.read_bytes()
        signature.write_bytes(bytes([raw[0] ^ 1]) + raw[1:])
    elif fault == "archive":
        with offer.archive.open("ab") as stream:
            stream.write(b"fixture trailing bytes")
    else:
        offer.document["expires_at_unix"] = 1
        offer.publish_signature()
    before = {path.name: path.read_bytes() for path in offer.state.iterdir()}
    previous_bytes = previous.read_bytes()

    with pytest.raises(UpdaterV2Error, match=reason):
        arm(offer, enrolled_host)
    assert list(releases.iterdir()) == [previous.parent]
    assert previous.read_bytes() == previous_bytes
    assert {path.name: path.read_bytes() for path in offer.state.iterdir()} == before


def test_arming_persists_watermark_before_trial_and_only_stages_pyz(offer, enrolled_host):
    import n3w_t1_core_updater_startup_contract as trial_startup_contract
    import n3w_t1_core_updater_bootstrap as bootstrap

    host, releases, previous = enrolled_host
    launcher = host / deploy.DESTINATIONS[deploy.ARCHIVE]
    before = launcher.read_bytes()
    armed = arm(offer, enrolled_host)
    assert armed["status"] == "TRIAL_ARMED" and armed["updater_version"] == "0.2.0"
    assert launcher.read_bytes() == before
    assert (releases / "0.2.0" / deploy.ARCHIVE).read_bytes() == offer.members[deploy.ARCHIVE]
    activation = json.loads((offer.state / trial_startup_contract.ACTIVATION_RECORD).read_bytes())
    assert trial_startup_contract.derive_logical_state(activation) == trial_startup_contract.STATE_PENDING_TRIAL
    assert activation["trial"]["remaining_attempts"] == 1
    grant = (offer.state / trial_startup_contract.TRIAL_AUTHORIZATION_RECORD).read_bytes()
    assert activation["trial"]["authorization_sha256"] == sha256_bytes(grant)
    assert "authorization_file_sha256" not in activation["trial"]
    assert json.loads((offer.state / trial_startup_contract.INSTALLED_RECORD).read_bytes()) == {
        **offer.installed_record, "highest_accepted_version": "0.2.0",
    }
    assert trial_controller.check_trial_slot(offer.state, releases) == {
        "logical_state": trial_startup_contract.STATE_PENDING_TRIAL,
        "transaction_id": armed["transaction_id"],
        "updater_version": "0.2.0",
        "updater_pyz_sha256": offer.document["updater_pyz_sha256"],
        "remaining_attempts": 1,
    }
    put(offer.state / trial_startup_contract.INSTALLED_RECORD, offer.installed_record)
    with pytest.raises(trial_startup_contract.BootstrapError, match="updater_trial_watermark_not_durable"):
        trial_controller.check_trial_slot(offer.state, releases)
    assert bootstrap.select_updater(offer.state, releases, restore=True) == (
        previous, trial_startup_contract.STATE_TRIAL_AWAITING_DECISION,
    )
    with pytest.raises(UpdaterV2Error, match="updater_release_replay_or_downgrade"):
        verify(offer)


@pytest.mark.parametrize("fault", ["bootstrap", "ordinary_unit", "grant", "shared_signer"])
def test_arming_rejects_unbound_host_facts_before_staging(offer, enrolled_host, fault):
    import n3w_t1_core_updater_startup_contract as trial_startup_contract

    host, releases, _ = enrolled_host
    if fault == "grant":
        (offer.state / "updater-trial-authorization.json").unlink()
        reason = "ha_ota_ipc_release_input_unavailable"
    elif fault == "shared_signer":
        business = offer.state / "signed-releases"
        business.mkdir(mode=0o700)
        put(business / "trust.json", {
            "schema": COMPONENT_TRUST_SCHEMA, "public_key_der_base64": offer.key,
            "base_url": "https://example.com/fixtures", "minimum_index_sequence": 1,
        })
        reason = "updater_release_shared_business_key"
    else:
        name = deploy.ARCHIVE if fault == "bootstrap" else deploy.RECOVERY_TIMER
        (host / deploy.DESTINATIONS[name]).write_bytes(b"changed")
        reason = "updater_bootstrap_binding_mismatch" if fault == "bootstrap" else "updater_trial_non_pyz_payload_drift"
    with pytest.raises(UpdaterV2Error, match=reason):
        arm(offer, enrolled_host)
    assert not (releases / "0.2.0").exists()
    assert trial_startup_contract.derive_logical_state(
        json.loads((offer.state / trial_startup_contract.ACTIVATION_RECORD).read_bytes())
    ) == trial_startup_contract.STATE_NORMAL


@pytest.mark.parametrize("cut", ["before_watermark", "before_trial"])
def test_partial_arming_preserves_watermark_and_never_exposes_partial_trial(offer, enrolled_host, monkeypatch, cut):
    import n3w_t1_core_updater_startup_contract as trial_startup_contract
    import n3w_t1_core_updater_bootstrap as bootstrap

    _, releases, previous = enrolled_host
    write_record = trial_startup_contract._write_record_staged

    def interrupted_write(root, directory, name, record, *, pre_replace_check=None):
        if (cut == "before_watermark" and name == trial_startup_contract.INSTALLED_RECORD) or (
            cut == "before_trial" and name == trial_startup_contract.ACTIVATION_RECORD and record.get("trial") is not None
        ):
            raise OSError("injected interrupted write")
        write_record(root, directory, name, record, pre_replace_check=pre_replace_check)

    with monkeypatch.context() as patch:
        patch.setattr(trial_startup_contract, "_write_record_staged", interrupted_write)
        with pytest.raises(OSError, match="injected interrupted write"):
            arm(offer, enrolled_host)
    activation = json.loads((offer.state / trial_startup_contract.ACTIVATION_RECORD).read_bytes())
    assert activation["trial"] is None
    with pytest.raises(trial_startup_contract.BootstrapError, match="updater_trial_not_armed"):
        trial_controller.check_trial_slot(offer.state, releases)
    assert bootstrap.select_updater(offer.state, releases, ipc=True) == (previous, trial_startup_contract.STATE_NORMAL)
    installed = json.loads((offer.state / trial_startup_contract.INSTALLED_RECORD).read_bytes())
    expected_water = "0.1.0" if cut == "before_watermark" else "0.2.0"
    assert installed == {**offer.installed_record, "highest_accepted_version": expected_water}


def test_visible_slot_must_be_synced_on_retry_before_claiming_authority(offer, enrolled_host, monkeypatch):
    import n3w_t1_core_updater_startup_contract as trial_startup_contract

    _, releases, _ = enrolled_host
    activation = offer.state / trial_startup_contract.ACTIVATION_RECORD
    installed = offer.state / trial_startup_contract.INSTALLED_RECORD
    before = activation.read_bytes(), installed.read_bytes()
    sync = deploy._sync_directory

    def fail_publication(path):
        if path == releases:
            raise OSError("injected slot directory synchronization failure")
        sync(path)

    with monkeypatch.context() as context:
        context.setattr(artifacts, "_sync_directory", fail_publication)
        for _ in range(2):
            with pytest.raises(OSError, match="injected slot directory synchronization failure"):
                arm(offer, enrolled_host)
            staged = releases / "0.2.0" / deploy.ARCHIVE
            assert staged.read_bytes() == offer.members[deploy.ARCHIVE]
            assert (activation.read_bytes(), installed.read_bytes()) == before

    assert arm(offer, enrolled_host)["status"] == "TRIAL_ARMED"
    assert json.loads(installed.read_bytes())["highest_accepted_version"] == "0.2.0"


@pytest.mark.parametrize("fault", ["lost", "sync", "dual"])
def test_external_grant_at_ticket_replace_and_compensation(offer, enrolled_host, monkeypatch, fault):
    import n3w_t1_core_updater_startup_contract as trial_startup_contract

    grant = offer.state / trial_startup_contract.TRIAL_AUTHORIZATION_RECORD
    raw = grant.read_bytes()
    ledger = offer.state / trial_startup_contract.ACTIVATION_RECORD
    original = ledger.read_bytes()
    write = trial_startup_contract._write_record_staged

    attempts = []

    def interrupt(root, directory, name, record, *, pre_replace_check=None):
        if name != trial_startup_contract.ACTIVATION_RECORD:
            return write(root, directory, name, record, pre_replace_check=pre_replace_check)
        attempts.append(record["trial"]["remaining_attempts"])
        if attempts[-1] == 0:
            if fault == "dual":
                raise trial_startup_contract.BootstrapError("updater_persist_failed_file_fsync")
            return write(root, directory, name, record, pre_replace_check=pre_replace_check)
        if fault == "lost":
            def revoke():
                grant.unlink()
                pre_replace_check()

            return write(root, directory, name, record, pre_replace_check=revoke)
        write(root, directory, name, record, pre_replace_check=pre_replace_check)
        raise trial_startup_contract.BootstrapError("updater_persist_failed_dir_fsync")

    monkeypatch.setattr(trial_startup_contract, "_write_record_staged", interrupt)
    reason = {
        "lost": "updater_trial_authorization_missing",
        "sync": "updater_persist_failed_dir_fsync",
        "dual": "updater_persist_failed_dir_fsync",
    }[fault]
    with pytest.raises(UpdaterV2Error, match=reason) as caught:
        arm(offer, enrolled_host)
    assert json.loads((offer.state / trial_startup_contract.INSTALLED_RECORD).read_bytes())["highest_accepted_version"] == "0.2.0"
    if fault == "lost":
        assert ledger.read_bytes() == original and not grant.exists()
    else:
        assert grant.read_bytes() == raw
        saved = json.loads(ledger.read_bytes())
        assert saved["consumed_authorizations"] == [sha256_bytes(raw)]
        assert saved["trial"]["remaining_attempts"] == 1
        assert attempts == [1]
        assert trial_startup_contract.read_volatile(offer.state, "handoff") is None
