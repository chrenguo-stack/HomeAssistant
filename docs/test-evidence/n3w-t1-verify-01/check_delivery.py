"""[GPT] VERIFY-01. Run only against disposable local Docker, as described in REPORT.md."""
import os
import shutil
import subprocess
from pathlib import Path

import pytest
import test_n3w_t1_broker_ota as lab
import test_n3w_t1_core_updater_ha_recovery_deploy as harness
from test_n3w_t1_core_updater_ha_recovery_deploy import factory
from test_n3w_t1_core_updater_release_contract import signer
from greenhouse_manager.bootstrap import fresh_broker
from greenhouse_manager.runtime.service_identity_plan import ota_service_acls

deploy = harness.deploy


def test_compose_cli_location(tmp_path, monkeypatch):
    """Keep all assertions, adapt only the absolute executable path in this test."""
    original = subprocess.run

    def run(args, *rest, **kw):
        if not Path("/usr/bin/docker").exists() and args[0] == "/usr/bin/docker":
            args = (shutil.which("docker"), *args[1:])
        return original(args, *rest, **kw)

    monkeypatch.setattr(subprocess, "run", run)
    harness.test_runtime_candidate_preserves_production_hybrid_binding_contract(tmp_path, monkeypatch)


def test_failed_activation_restores_both_roles(factory, signer, request, tmp_path, monkeypatch):
    """Couple real DynSec to simulated factory runtime, sample BEFORE automatic test retry."""
    assert os.getenv("T1_BROKER_LAB") == "1"
    monkeypatch.setattr(lab, "SYSTEM", "fixture")
    sync = fresh_broker.synchronize_ota_roles
    install = deploy.install_factory
    observed = []

    def exercise(transport, *, system_id):
        if observed:
            return sync(transport, system_id=system_id)
        plans = [lab.build_service_identity_plan(system_id=system_id, service=s, generation=1)
                 for s in ("manager", "homeassistant")]

        def snapshot():
            result = []
            for plan in plans:
                reply = transport.execute((dict(command="getRole", rolename=plan.role_name),))[0]
                role = lab.api.DynsecProvisioner._detail(reply, nested_key="role")
                result.append(set(lab.api.DynsecProvisioner._acl_bindings(role["acls"])))
            return result

        fresh = snapshot()
        for plan in plans:
            for acl in ota_service_acls(system_id, plan.service):
                transport.execute((dict(command="removeRoleACL", rolename=plan.role_name,
                                        acltype=acl.acl_type, topic=acl.topic),))
        before = snapshot()
        assert [len(x) for x in before] == [17, 9]

        def wrapped(*args, **kw):
            fake = kw["sync_roles"]

            def real(image, sid):
                fake(image, sid)
                assert sid == system_id
                sync(transport, system_id=sid)
                assert snapshot() == fresh

            kw["sync_roles"] = real
            try:
                return install(*args, **kw)
            except deploy.UpdaterError as exc:
                assert "monitoring_self_test_failed" in str(exc)
                after = snapshot()
                observed.append([len(x - y) for x, y in zip(after, before)])
                print("ACL delta after activation rollback, before retry:", observed[-1])
                raise

        with monkeypatch.context() as ctx:
            ctx.setattr(deploy, "install_factory", wrapped)
            harness.test_empty_factory_composes_and_retries_with_real_manager(factory, ctx, True)
        assert snapshot() == fresh
        print("retry and registered readback completed")

    monkeypatch.setattr(fresh_broker, "synchronize_ota_roles", exercise)
    lab.test_broker(tmp_path, signer, request)
    assert observed == [[0, 0]], "unexpected ACL residue after activation failure"


@pytest.mark.parametrize("with_policy", [False, True])
def test_real_cli_to_f5(factory, tmp_path, with_policy):
    import hashlib
    import json
    import sys
    import tarfile
    import n3w_t1_production_v2_executor as executor

    _, fixture_policy, _, image = factory
    policy = json.loads(fixture_policy.read_bytes())
    head = policy["source_head"]
    env = {"PATH": os.environ["PATH"]}
    if with_policy:
        env["N3W_T1_FACTORY_PUBLIC_POLICY"] = json.dumps({
            k: policy[k] for k in ("updater_version", "updater_trust", "business_trust")
        })
    base = tmp_path / "payload"
    home = base / "runtime-source/opt/HomeAssistant"
    home.mkdir(parents=True)
    dest = home / "ota-factory"
    result = subprocess.run([sys.executable, deploy.__file__, "--source-head", head,
                             "--destination", str(dest), "--factory-manager-image-id", image],
                            env=env, check=True, capture_output=True, text=True)
    assert ("activation unavailable" in result.stderr) == (not with_policy)
    assert (home / "ota-factory-policy.json").exists() == with_policy
    runtime = tmp_path / "runtime-payload.tar.gz"
    subprocess.run(["tar", "-C", str(base), "-czf", str(runtime), "."], check=True)
    sidecar = tmp_path / "runtime-payload.sha256"
    sidecar.write_text(hashlib.sha256(runtime.read_bytes()).hexdigest())
    outer = tmp_path / "f3.tar"
    with tarfile.open(outer, "w") as tar:
        for path in (runtime, sidecar):
            tar.add(path, arcname=path.name)
    if not with_policy:
        with pytest.raises(executor.ProductionExecutorError, match="ota-factory-policy.json"):
            executor._check_factory_payload(outer, head)
        return
    executor._check_factory_payload(outer, head)
    child = """import sys, pathlib
from pathlib import Path
sys.path.insert(0, sys.argv[1])
import n3w_t1_core_updater_ha_recovery_deploy as ota
home = Path(sys.argv[2])
work = Path(sys.argv[3])
work.mkdir(mode=0o700)
assert ota._factory_inputs(home/'ota-factory', home/'ota-factory-policy.json',
                            work, 'aarch64')[0]['source_head'] == sys.argv[4]
"""
    # Emulate F3 policy permissions. Use the packaged modules only, no host installation.
    (home / "ota-factory-policy.json").chmod(0o600)
    subprocess.run([sys.executable, "-I", "-c", child, str(dest / "recovery/recovery.pyz"),
                    str(home), str(tmp_path / "work"), head], check=True)
