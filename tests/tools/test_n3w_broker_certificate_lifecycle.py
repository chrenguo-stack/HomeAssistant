from __future__ import annotations

import importlib.util
import json
import os
import stat
import subprocess
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
TOOL = ROOT / "tools/n3w_broker_certificate_lifecycle.py"


def load_tool():
    specification = importlib.util.spec_from_file_location(
        "n3w_broker_certificate_lifecycle",
        TOOL,
    )
    assert specification is not None
    assert specification.loader is not None
    module = importlib.util.module_from_spec(specification)
    sys.modules[specification.name] = module
    specification.loader.exec_module(module)
    return module


def openssl(*argv: str) -> None:
    subprocess.run(
        ("openssl", *argv),
        check=True,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )


def private(path: Path) -> Path:
    os.chmod(path, 0o600)
    return path


def make_material(
    root: Path,
    *,
    server_name: str = "broker.test",
    server_days: int = 120,
    ca_days: int = 3650,
) -> dict[str, Path]:
    ca_key = root / "ca.key"
    ca_cert = root / "ca.pem"
    server_key = root / "server.key"
    server_csr = root / "server.csr"
    server_cert = root / "server.pem"
    ca_config = root / "ca.cnf"
    server_ext = root / "server.ext"

    ca_config.write_text(
        "\n".join(
            (
                "[req]",
                "prompt=no",
                "distinguished_name=dn",
                "x509_extensions=ca_ext",
                "[dn]",
                "O=Greenhouse Test",
                "CN=Greenhouse Test CA",
                "[ca_ext]",
                "basicConstraints=critical,CA:TRUE,pathlen:0",
                "keyUsage=critical,keyCertSign,cRLSign",
                "subjectKeyIdentifier=hash",
                "",
            )
        ),
        encoding="utf-8",
    )
    server_ext.write_text(
        "\n".join(
            (
                "[server_ext]",
                "basicConstraints=critical,CA:FALSE",
                "extendedKeyUsage=serverAuth",
                f"subjectAltName=DNS:{server_name}",
                "",
            )
        ),
        encoding="utf-8",
    )

    openssl("genpkey", "-algorithm", "EC", "-pkeyopt", "ec_paramgen_curve:P-256", "-out", str(ca_key))
    private(ca_key)
    openssl(
        "req",
        "-new",
        "-x509",
        "-key",
        str(ca_key),
        "-config",
        str(ca_config),
        "-days",
        str(ca_days),
        "-sha256",
        "-out",
        str(ca_cert),
    )
    openssl("genpkey", "-algorithm", "EC", "-pkeyopt", "ec_paramgen_curve:P-256", "-out", str(server_key))
    private(server_key)
    openssl(
        "req",
        "-new",
        "-key",
        str(server_key),
        "-subj",
        f"/O=Greenhouse Test/CN={server_name}",
        "-out",
        str(server_csr),
    )
    openssl(
        "x509",
        "-req",
        "-in",
        str(server_csr),
        "-CA",
        str(ca_cert),
        "-CAkey",
        str(ca_key),
        "-set_serial",
        "0x1001",
        "-days",
        str(server_days),
        "-sha256",
        "-extfile",
        str(server_ext),
        "-extensions",
        "server_ext",
        "-out",
        str(server_cert),
    )
    return {
        "ca_key": ca_key,
        "ca_cert": ca_cert,
        "server_key": server_key,
        "server_cert": server_cert,
    }


def config_for(tool, root: Path, material: dict[str, Path], *, server_name: str = "broker.test"):
    status_dir = root / "status"
    status_dir.mkdir(mode=0o700)
    return tool.LifecycleConfig(
        server_cert=material["server_cert"],
        server_key=material["server_key"],
        ca_cert=material["ca_cert"],
        ca_key=material["ca_key"],
        system_ca=None,
        server_name=server_name,
        status_file=status_dir / "status.json",
        allowed_roots=(root,),
    )


def test_server_state_boundaries() -> None:
    tool = load_tool()
    now = datetime(2026, 9, 29, tzinfo=UTC)

    def info(days: int):
        return tool.CertificateInfo(
            not_before=now - timedelta(days=1),
            not_after=now + timedelta(days=days),
            fingerprint="1" * 64,
            serial="01",
            subject="subject",
            issuer="issuer",
            san_dns=("broker.test",),
            is_ca=False,
            server_auth=True,
        )

    config = tool.LifecycleConfig(
        server_cert=Path("/tmp/server.pem"),
        ca_cert=Path("/tmp/ca.pem"),
        server_name="broker.test",
        status_file=Path("/tmp/status.json"),
        allowed_roots=(Path("/tmp"),),
    )
    assert tool._server_state(info(91), now, config) == "HEALTHY"
    assert tool._server_state(info(90), now, config) == "WARNING"
    assert tool._server_state(info(60), now, config) == "RENEW_DUE"
    assert tool._server_state(info(30), now, config) == "CRITICAL"
    assert tool._server_state(info(0), now, config) == "EXPIRED"


def test_ca_state_boundaries() -> None:
    tool = load_tool()
    now = datetime(2026, 9, 29, tzinfo=UTC)

    def info(days: int):
        return tool.CertificateInfo(
            not_before=now - timedelta(days=1),
            not_after=now + timedelta(days=days),
            fingerprint="2" * 64,
            serial="02",
            subject="subject",
            issuer="issuer",
            san_dns=(),
            is_ca=True,
            server_auth=False,
        )

    config = tool.LifecycleConfig(
        server_cert=Path("/tmp/server.pem"),
        ca_cert=Path("/tmp/ca.pem"),
        server_name="broker.test",
        status_file=Path("/tmp/status.json"),
        allowed_roots=(Path("/tmp"),),
    )
    assert tool._ca_state(info(731), now, config) == "HEALTHY"
    assert tool._ca_state(info(730), now, config) == "WARNING"
    assert tool._ca_state(info(365), now, config) == "CRITICAL"
    assert tool._ca_state(info(0), now, config) == "EXPIRED"


def test_audit_never_requires_private_keys(tmp_path: Path) -> None:
    tool = load_tool()
    material = make_material(tmp_path)
    status_dir = tmp_path / "status"
    status_dir.mkdir(mode=0o700)
    config = tool.LifecycleConfig(
        server_cert=material["server_cert"],
        ca_cert=material["ca_cert"],
        server_name="broker.test",
        status_file=status_dir / "status.json",
        allowed_roots=(tmp_path,),
    )
    document, code = tool.audit(config)
    assert code == 0
    assert document["server_state"] == "HEALTHY"
    assert document["ca_state"] == "HEALTHY"
    assert document["renewal_attempted"] is False


def test_inspect_rejects_hostname_mismatch(tmp_path: Path) -> None:
    tool = load_tool()
    material = make_material(tmp_path, server_name="broker.test")
    config = config_for(tool, tmp_path, material, server_name="other.test")
    with pytest.raises(tool.LifecycleError, match="server_certificate_san_mismatch"):
        tool.audit(config)


def test_private_key_permission_guard(tmp_path: Path) -> None:
    tool = load_tool()
    material = make_material(tmp_path, server_days=20)
    os.chmod(material["ca_key"], 0o644)
    config = config_for(tool, tmp_path, material)
    with pytest.raises(tool.LifecycleError, match="private_key_permissions_unsafe"):
        tool.auto_renew(config)


def test_symlinked_material_is_rejected(tmp_path: Path) -> None:
    tool = load_tool()
    material = make_material(tmp_path)
    link = tmp_path / "server-link.pem"
    link.symlink_to(material["server_cert"])
    config = config_for(tool, tmp_path, material)
    config = tool.LifecycleConfig(
        server_cert=link,
        server_key=config.server_key,
        ca_cert=config.ca_cert,
        ca_key=config.ca_key,
        server_name=config.server_name,
        status_file=config.status_file,
        allowed_roots=config.allowed_roots,
    )
    with pytest.raises(tool.LifecycleError, match="path_contains_symlink"):
        tool.audit(config)


def test_healthy_auto_renew_is_read_only(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    tool = load_tool()
    material = make_material(tmp_path, server_days=120)
    config = config_for(tool, tmp_path, material)
    before = material["server_cert"].read_bytes()

    def forbidden(*_args, **_kwargs):
        raise AssertionError("mutation must not run")

    monkeypatch.setattr(tool, "_generate_candidate", forbidden)
    monkeypatch.setattr(tool, "_restart_activation", forbidden)
    document, code = tool.auto_renew(config)
    assert code == 0
    assert document["server_state"] == "HEALTHY"
    assert document["renewal_attempted"] is False
    assert material["server_cert"].read_bytes() == before


def test_warning_auto_renew_is_read_only(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    tool = load_tool()
    material = make_material(tmp_path, server_days=75)
    config = config_for(tool, tmp_path, material)

    def forbidden(*_args, **_kwargs):
        raise AssertionError("mutation must not run")

    monkeypatch.setattr(tool, "_restart_activation", forbidden)
    document, code = tool.auto_renew(config)
    assert code == 0
    assert document["server_state"] == "WARNING"
    assert document["result"] == "monitoring_warning"
    assert document["renewal_attempted"] is False


def test_ca_remaining_lifetime_blocks_server_renewal(tmp_path: Path) -> None:
    tool = load_tool()
    material = make_material(
        tmp_path,
        server_days=20,
        ca_days=850,
    )
    config = config_for(tool, tmp_path, material)
    before = material["server_cert"].read_bytes()
    document, code = tool.auto_renew(config)
    assert code == 2
    assert document["ca_state"] == "CA_ROLLOVER_REQUIRED"
    assert document["result"] == "ca_rollover_required"
    assert document["renewal_attempted"] is False
    assert material["server_cert"].read_bytes() == before


def test_wrong_server_private_key_fails_before_mutation(tmp_path: Path) -> None:
    tool = load_tool()
    material = make_material(tmp_path, server_days=20)
    other = tmp_path / "other.key"
    openssl("genpkey", "-algorithm", "EC", "-pkeyopt", "ec_paramgen_curve:P-256", "-out", str(other))
    private(other)
    config = config_for(tool, tmp_path, material)
    config = tool.LifecycleConfig(
        server_cert=config.server_cert,
        server_key=other,
        ca_cert=config.ca_cert,
        ca_key=config.ca_key,
        server_name=config.server_name,
        status_file=config.status_file,
        allowed_roots=config.allowed_roots,
    )
    with pytest.raises(tool.LifecycleError, match="server_private_key_mismatch"):
        tool.auto_renew(config)


def test_wrong_ca_private_key_fails_before_mutation(tmp_path: Path) -> None:
    tool = load_tool()
    material = make_material(tmp_path, server_days=20)
    other = tmp_path / "other-ca.key"
    openssl("genpkey", "-algorithm", "EC", "-pkeyopt", "ec_paramgen_curve:P-256", "-out", str(other))
    private(other)
    config = config_for(tool, tmp_path, material)
    config = tool.LifecycleConfig(
        server_cert=config.server_cert,
        server_key=config.server_key,
        ca_cert=config.ca_cert,
        ca_key=other,
        server_name=config.server_name,
        status_file=config.status_file,
        allowed_roots=config.allowed_roots,
    )
    with pytest.raises(tool.LifecycleError, match="ca_private_key_mismatch"):
        tool.auto_renew(config)


def test_successful_renewal_reuses_key_and_restarts_once(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    tool = load_tool()
    material = make_material(tmp_path, server_days=20)
    config = config_for(tool, tmp_path, material)
    old = tool._certificate_info(material["server_cert"])
    restarts: list[str] = []

    monkeypatch.setattr(tool, "_unit_is_active", lambda _unit: True)
    monkeypatch.setattr(
        tool,
        "_probe_unverified",
        lambda *_args, **_kwargs: tool._certificate_info(config.server_cert).fingerprint,
    )
    monkeypatch.setattr(
        tool,
        "_probe_verified",
        lambda *_args, **_kwargs: tool._certificate_info(config.server_cert).fingerprint,
    )
    monkeypatch.setattr(
        tool,
        "_restart_activation",
        lambda unit: restarts.append(unit),
    )

    document, code = tool.auto_renew(config)
    new = tool._certificate_info(material["server_cert"])
    assert code == 0
    assert document["result"] == "renewed"
    assert document["renewal_attempted"] is True
    assert old.fingerprint != new.fingerprint
    assert tool._keys_match(material["server_cert"], material["server_key"])
    assert restarts == [tool.EXPECTED_ACTIVATION_UNIT]
    assert new.server_auth is True
    assert new.is_ca is False
    assert new.san_dns == ("broker.test",)


def test_postrenew_failure_restores_old_certificate(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    tool = load_tool()
    material = make_material(tmp_path, server_days=20)
    config = config_for(tool, tmp_path, material)
    old_bytes = material["server_cert"].read_bytes()
    old_fingerprint = tool._certificate_info(material["server_cert"]).fingerprint
    verified_calls = 0
    restarts: list[str] = []

    monkeypatch.setattr(tool, "_unit_is_active", lambda _unit: True)
    monkeypatch.setattr(
        tool,
        "_probe_unverified",
        lambda *_args, **_kwargs: tool._certificate_info(config.server_cert).fingerprint,
    )

    def probe_verified(*_args, **_kwargs):
        nonlocal verified_calls
        verified_calls += 1
        if verified_calls == 2:
            raise tool.LifecycleError("synthetic_postrenew_failure")
        return tool._certificate_info(config.server_cert).fingerprint

    monkeypatch.setattr(tool, "_probe_verified", probe_verified)
    monkeypatch.setattr(
        tool,
        "_restart_activation",
        lambda unit: restarts.append(unit),
    )

    document, code = tool.auto_renew(config)
    assert code == 2
    assert document["result"] == "renewal_failed_rolled_back"
    assert document["rollback_attempted"] is True
    assert material["server_cert"].read_bytes() == old_bytes
    assert tool._certificate_info(material["server_cert"]).fingerprint == old_fingerprint
    assert len(restarts) == 2


def test_rollback_restart_failure_stays_unproven(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    tool = load_tool()
    material = make_material(tmp_path, server_days=20)
    config = config_for(tool, tmp_path, material)
    restart_count = 0
    verified_calls = 0

    monkeypatch.setattr(tool, "_unit_is_active", lambda _unit: True)
    monkeypatch.setattr(
        tool,
        "_probe_unverified",
        lambda *_args, **_kwargs: tool._certificate_info(config.server_cert).fingerprint,
    )

    def probe_verified(*_args, **_kwargs):
        nonlocal verified_calls
        verified_calls += 1
        if verified_calls == 2:
            raise tool.LifecycleError("synthetic_postrenew_failure")
        return tool._certificate_info(config.server_cert).fingerprint

    def restart(_unit: str):
        nonlocal restart_count
        restart_count += 1
        if restart_count == 2:
            raise tool.LifecycleError("synthetic_rollback_restart_failure")

    monkeypatch.setattr(tool, "_probe_verified", probe_verified)
    monkeypatch.setattr(tool, "_restart_activation", restart)

    document, code = tool.auto_renew(config)
    assert code == 3
    assert document["result"] == "rollback_unproven"
    assert document["rollback_attempted"] is True
    assert any(
        path.name.startswith(".n3w-certificate-lifecycle.")
        for path in tmp_path.iterdir()
        if path.is_dir()
    )


def test_generated_candidate_does_not_create_serial_side_file(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    tool = load_tool()
    material = make_material(tmp_path, server_days=20)
    config = config_for(tool, tmp_path, material)

    monkeypatch.setattr(tool, "_unit_is_active", lambda _unit: True)
    monkeypatch.setattr(
        tool,
        "_probe_unverified",
        lambda *_args, **_kwargs: tool._certificate_info(config.server_cert).fingerprint,
    )
    monkeypatch.setattr(
        tool,
        "_probe_verified",
        lambda *_args, **_kwargs: tool._certificate_info(config.server_cert).fingerprint,
    )
    monkeypatch.setattr(tool, "_restart_activation", lambda _unit: None)

    document, code = tool.auto_renew(config)
    assert code == 0
    assert document["result"] == "renewed"
    assert not list(tmp_path.glob("*.srl"))


def test_status_document_contains_no_private_paths_or_pem(tmp_path: Path) -> None:
    tool = load_tool()
    material = make_material(tmp_path)
    config = config_for(tool, tmp_path, material)
    document, _ = tool.audit(config)
    tool._atomic_write_status(config.status_file, document)
    raw = config.status_file.read_text(encoding="utf-8")
    parsed = json.loads(raw)
    assert "BEGIN CERTIFICATE" not in raw
    assert "PRIVATE KEY" not in raw
    assert str(tmp_path) not in raw
    assert parsed["server_sha256_fingerprint"]
    assert parsed["ca_sha256_fingerprint"]
    assert stat.S_IMODE(config.status_file.stat().st_mode) == 0o600


def test_failure_status_is_reason_code_only(tmp_path: Path) -> None:
    tool = load_tool()
    status_dir = tmp_path / "status"
    status_dir.mkdir(mode=0o700)
    path = status_dir / "status.json"
    tool._write_failure_status(
        path,
        now=datetime(2026, 9, 29, tzinfo=UTC),
        code="certificate_invalid",
    )
    raw = path.read_text(encoding="utf-8")
    assert str(tmp_path) not in raw
    assert json.loads(raw)["result"] == "certificate_invalid"


def test_system_ca_is_monitor_only(tmp_path: Path) -> None:
    tool = load_tool()
    material = make_material(tmp_path)
    system_root = tmp_path / "system"
    system_root.mkdir()
    system_material = make_material(system_root, server_name="unused.test")
    config = config_for(tool, tmp_path, material)
    config = tool.LifecycleConfig(
        server_cert=config.server_cert,
        server_key=config.server_key,
        ca_cert=config.ca_cert,
        ca_key=config.ca_key,
        system_ca=system_material["ca_cert"],
        server_name=config.server_name,
        status_file=config.status_file,
        allowed_roots=config.allowed_roots,
    )
    document, code = tool.audit(config)
    assert code == 0
    assert document["system_ca_state"] == "HEALTHY"
    assert document["system_ca_sha256_fingerprint"]


def test_systemd_timer_and_service_contract() -> None:
    service = (
        ROOT
        / "infra/n3w-t1/systemd/n3wfc4-broker-certificate-lifecycle.service"
    ).read_text(encoding="utf-8")
    timer = (
        ROOT
        / "infra/n3w-t1/systemd/n3wfc4-broker-certificate-lifecycle.timer"
    ).read_text(encoding="utf-8")
    installer = (
        ROOT / "infra/n3w-t1/install-systemd-persistence.sh"
    ).read_text(encoding="utf-8")

    assert "Type=oneshot" in service
    assert (
        "After=docker.service n3wfc4-broker-ingress-guard.service "
        "n3wfc4-broker-activation.service"
        in service
    )
    assert "auto-renew" in service
    assert "n3wfc4-broker-activation.service" in service
    assert "Restart=always" not in service
    assert "OnCalendar=daily" in timer
    assert "RandomizedDelaySec=1h" in timer
    assert "Persistent=true" in timer
    assert "WantedBy=timers.target" in timer
    assert "n3wfc4-broker-certificate-lifecycle.timer" in installer
    assert "enable --now" not in installer
    assert "systemctl start" not in installer
    assert "systemctl restart" not in installer


def test_existing_activation_and_guard_ordering_is_unchanged() -> None:
    activation = (
        ROOT / "infra/n3w-t1/systemd/n3wfc4-broker-activation.service"
    ).read_text(encoding="utf-8")
    guard = (
        ROOT / "infra/n3w-t1/systemd/n3wfc4-broker-ingress-guard.service"
    ).read_text(encoding="utf-8")
    assert "Requires=docker.service n3wfc4-broker-ingress-guard.service" in activation
    assert "After=docker.service n3wfc4-broker-ingress-guard.service" in activation
    assert "ExecStartPre=/usr/bin/systemctl reload n3wfc4-broker-ingress-guard.service" in activation
    assert "Before=n3wfc4-broker-activation.service" in guard


def test_expired_inspect_uses_no_check_time_only(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    tool = load_tool()
    server_path = tmp_path / "server.pem"
    ca_path = tmp_path / "ca.pem"
    server_path.write_text("placeholder", encoding="utf-8")
    ca_path.write_text("placeholder", encoding="utf-8")
    now = datetime(2026, 9, 29, tzinfo=UTC)
    server = tool.CertificateInfo(
        not_before=now - timedelta(days=100),
        not_after=now - timedelta(days=1),
        fingerprint="3" * 64,
        serial="03",
        subject="server",
        issuer="ca",
        san_dns=("broker.test",),
        is_ca=False,
        server_auth=True,
    )
    ca = tool.CertificateInfo(
        not_before=now - timedelta(days=100),
        not_after=now + timedelta(days=2000),
        fingerprint="4" * 64,
        serial="04",
        subject="ca",
        issuer="ca",
        san_dns=(),
        is_ca=True,
        server_auth=False,
    )
    infos = iter((server, ca))
    calls: list[bool] = []
    monkeypatch.setattr(tool, "_certificate_info", lambda _path: next(infos))
    monkeypatch.setattr(
        tool,
        "_verify_certificate",
        lambda *_args, no_check_time, **_kwargs: calls.append(no_check_time),
    )
    status_dir = tmp_path / "status"
    status_dir.mkdir(mode=0o700)
    config = tool.LifecycleConfig(
        server_cert=server_path,
        ca_cert=ca_path,
        server_name="broker.test",
        status_file=status_dir / "status.json",
        allowed_roots=(tmp_path,),
    )
    inspected_server, _, _ = tool._inspect(config, now=now)
    assert inspected_server.not_after < now
    assert calls == [True]


def test_directory_fsync_failure_after_replace_enters_rollback(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    tool = load_tool()
    material = make_material(tmp_path, server_days=20)
    config = config_for(tool, tmp_path, material)
    old_bytes = material["server_cert"].read_bytes()
    fsync_calls = 0
    restarts: list[str] = []

    monkeypatch.setattr(tool, "_unit_is_active", lambda _unit: True)
    monkeypatch.setattr(
        tool,
        "_probe_unverified",
        lambda *_args, **_kwargs: tool._certificate_info(config.server_cert).fingerprint,
    )
    monkeypatch.setattr(
        tool,
        "_probe_verified",
        lambda *_args, **_kwargs: tool._certificate_info(config.server_cert).fingerprint,
    )
    monkeypatch.setattr(
        tool,
        "_restart_activation",
        lambda unit: restarts.append(unit),
    )

    original_fsync = tool._fsync_directory

    def fail_first_directory_fsync(path: Path):
        nonlocal fsync_calls
        fsync_calls += 1
        if fsync_calls == 1:
            raise OSError("synthetic fsync failure")
        return original_fsync(path)

    monkeypatch.setattr(tool, "_fsync_directory", fail_first_directory_fsync)

    document, code = tool.auto_renew(config)
    assert code == 2
    assert document["result"] == "renewal_failed_rolled_back"
    assert document["rollback_attempted"] is True
    assert material["server_cert"].read_bytes() == old_bytes
    assert restarts == [tool.EXPECTED_ACTIVATION_UNIT]


def _fast_config(tool, base_config):
    from dataclasses import replace

    return replace(
        base_config,
        total_budget_seconds=5.0,
        rollback_reserve_seconds=2.0,
        probe_wait_seconds=1.5,
        probe_interval_seconds=0.05,
    )


def _transient_error(tool):
    err = tool.LifecycleError("tls_verified_probe_failed")
    err.__cause__ = ConnectionRefusedError("listener not up yet")
    return err


def _ssl_error(tool):
    import ssl

    err = tool.LifecycleError("tls_verified_probe_failed")
    err.__cause__ = ssl.SSLCertVerificationError("hostname mismatch")
    return err


def test_kf191_delayed_tls_listener_renews_without_false_rollback(tmp_path: Path, monkeypatch) -> None:
    tool = load_tool()
    material = make_material(tmp_path, server_days=20)
    config = _fast_config(tool, config_for(tool, tmp_path, material))
    old_fp = tool._certificate_info(config.server_cert).fingerprint
    restarts: list[str] = []
    attempts = 0

    monkeypatch.setattr(tool, "_unit_is_active", lambda _unit: True)
    monkeypatch.setattr(tool, "_restart_activation", lambda unit: restarts.append(unit))
    monkeypatch.setattr(tool, "_probe_unverified", lambda *_a, **_kw: old_fp)

    def delayed_verified(*_a, **_kw):
        nonlocal attempts
        attempts += 1
        if attempts == 1:
            return old_fp  # pre-change check
        if attempts <= 3:
            raise _transient_error(tool)
        return tool._certificate_info(config.server_cert).fingerprint

    monkeypatch.setattr(tool, "_probe_verified", delayed_verified)
    document, code = tool.auto_renew(config)
    assert code == 0
    assert document["result"] == "renewed"
    assert len(restarts) == 1
    assert attempts == 4


def test_kf191_ssl_error_fails_fast_and_rolls_back_with_slow_listener(tmp_path: Path, monkeypatch) -> None:
    tool = load_tool()
    material = make_material(tmp_path, server_days=20)
    config = _fast_config(tool, config_for(tool, tmp_path, material))
    old_bytes = material["server_cert"].read_bytes()
    old_fp = tool._certificate_info(config.server_cert).fingerprint
    restarts: list[str] = []
    post_renew_attempts = 0
    rollback_unverified_attempts = 0

    monkeypatch.setattr(tool, "_unit_is_active", lambda _unit: True)
    monkeypatch.setattr(tool, "_restart_activation", lambda unit: restarts.append(unit))

    def fake_unverified(*_a, **_kw):
        nonlocal rollback_unverified_attempts
        if len(restarts) == 0:
            return old_fp
        rollback_unverified_attempts += 1
        if rollback_unverified_attempts < 3:
            raise _transient_error(tool)
        return old_fp

    def fake_verified(*_a, **_kw):
        nonlocal post_renew_attempts
        if len(restarts) == 0:
            return old_fp
        if len(restarts) == 1:
            post_renew_attempts += 1
            raise _ssl_error(tool)
        return old_fp

    monkeypatch.setattr(tool, "_probe_unverified", fake_unverified)
    monkeypatch.setattr(tool, "_probe_verified", fake_verified)
    document, code = tool.auto_renew(config)
    assert code == 2
    assert document["result"] == "renewal_failed_rolled_back"
    assert post_renew_attempts == 1  # No retry on SSL verification failure.
    assert rollback_unverified_attempts == 3
    assert len(restarts) == 2
    assert material["server_cert"].read_bytes() == old_bytes


def test_kf191_persistent_refused_rolls_back_within_budget(tmp_path: Path, monkeypatch) -> None:
    from dataclasses import replace

    tool = load_tool()
    material = make_material(tmp_path, server_days=20)
    config = replace(
        _fast_config(tool, config_for(tool, tmp_path, material)),
        probe_wait_seconds=0.25,
    )
    old_fp = tool._certificate_info(config.server_cert).fingerprint
    restarts: list[str] = []

    monkeypatch.setattr(tool, "_unit_is_active", lambda _unit: True)
    monkeypatch.setattr(tool, "_restart_activation", lambda unit: restarts.append(unit))
    monkeypatch.setattr(tool, "_probe_unverified", lambda *_a, **_kw: old_fp)

    def fake_verified(*_a, **_kw):
        if len(restarts) == 1:
            raise _transient_error(tool)
        return old_fp

    monkeypatch.setattr(tool, "_probe_verified", fake_verified)
    document, code = tool.auto_renew(config)
    assert code == 2
    assert document["result"] == "renewal_failed_rolled_back"
    assert len(restarts) == 2


def test_kf191_expired_predecessor_rollback_reports_expired(tmp_path: Path, monkeypatch) -> None:
    tool = load_tool()
    material = make_material(tmp_path, server_days=20)
    config = _fast_config(tool, config_for(tool, tmp_path, material))
    old_info = tool._certificate_info(config.server_cert)
    future = old_info.not_after + timedelta(hours=1)
    restarts: list[str] = []

    monkeypatch.setattr(tool, "_unit_is_active", lambda _unit: True)
    monkeypatch.setattr(tool, "_restart_activation", lambda unit: restarts.append(unit))
    monkeypatch.setattr(tool, "_probe_unverified", lambda *_a, **_kw: old_info.fingerprint)

    def fake_verified(*_a, **_kw):
        if len(restarts) == 1:
            raise _ssl_error(tool)
        return old_info.fingerprint

    monkeypatch.setattr(tool, "_probe_verified", fake_verified)
    document, code = tool.auto_renew(config, now=future)
    assert code == 2
    assert document["result"] == "renewal_failed_rolled_back_expired"
    assert document["rollback_attempted"] is True
    assert document["rollback_verified"] is False
    assert document["backup_preserved"] is True
    assert document["alarm"] == "rollback_certificate_expired"
    assert document["server_state"] == "EXPIRED"
    backup_dirs = [
        path
        for path in tmp_path.iterdir()
        if path.is_dir() and path.name.startswith(".n3w-certificate-lifecycle.")
    ]
    assert len(backup_dirs) == 1
    assert (backup_dirs[0] / "server.previous.pem").is_file()


def test_kf191_simulated_110s_plus_80s_restarts_respect_shared_budget_and_verify_reserves(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from types import SimpleNamespace

    tool = load_tool()
    material = make_material(tmp_path, server_days=20)
    config = config_for(tool, tmp_path, material)
    old_bytes = config.server_cert.read_bytes()
    old_fp = tool._certificate_info(config.server_cert).fingerprint
    now = [0.0]
    restart_timeouts: list[float] = []
    real_run = tool._run

    def simulated_run(argv, **kwargs):
        if argv[0] != "systemctl":
            return real_run(argv, **kwargs)
        assert argv[1] == "restart"
        limit = kwargs["timeout"]
        restart_timeouts.append(limit)
        delay = (110.0, 80.0)[len(restart_timeouts) - 1]
        now[0] += min(limit, delay)
        if delay > limit:
            raise tool.LifecycleError("subprocess_unavailable")
        return ""

    monkeypatch.setattr(tool, "_run", simulated_run)
    monkeypatch.setattr(tool, "_unit_is_active", lambda _unit: True)
    monkeypatch.setattr(tool, "_inspect_restart_job_state", lambda _unit, **_kw: "settled")
    monkeypatch.setattr(tool, "time", SimpleNamespace(monotonic=lambda: now[0]))
    monkeypatch.setattr(tool, "_probe_unverified", lambda *_a, **_kw: old_fp)
    monkeypatch.setattr(tool, "_probe_verified", lambda *_a, **_kw: old_fp)

    document, code = tool.auto_renew(config)
    assert restart_timeouts == [95.0, 45.0]
    assert now[0] == 140.0
    assert now[0] <= config.total_budget_seconds
    assert config.server_cert.read_bytes() == old_bytes
    assert code == 3
    assert document["result"] == "rollback_unproven"
    assert document["rollback_attempted"] is True
    assert document["rollback_verified"] is False
    assert document["backup_preserved"] is True
    assert document["alarm"] == "subprocess_unavailable"
    assert any(
        (path / "server.previous.pem").is_file()
        for path in tmp_path.iterdir()
        if path.is_dir() and path.name.startswith(".n3w-certificate-lifecycle.")
    )


def test_kf191_slow_listener_timeout_and_refused_retry_within_budget(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    tool = load_tool()
    material = make_material(tmp_path, server_days=20)
    config = _fast_config(tool, config_for(tool, tmp_path, material))
    old_fp = tool._certificate_info(config.server_cert).fingerprint
    restarts: list[str] = []
    probe_timeouts: list[float] = []
    post_attempts = 0

    monkeypatch.setattr(tool, "_unit_is_active", lambda _unit: True)
    monkeypatch.setattr(tool, "_restart_activation", lambda unit: restarts.append(unit))
    monkeypatch.setattr(tool, "_probe_unverified", lambda *_a, **_kw: old_fp)

    def flaky_verified(*_a, **kw):
        nonlocal post_attempts
        if not restarts:
            return old_fp
        probe_timeouts.append(kw["timeout"])
        post_attempts += 1
        if post_attempts == 1:
            err = tool.LifecycleError("tls_verified_probe_failed")
            err.__cause__ = ConnectionRefusedError("listener starting")
            raise err
        if post_attempts == 2:
            err = tool.LifecycleError("tls_verified_probe_failed")
            err.__cause__ = TimeoutError("handshake timed out")
            raise err
        return tool._certificate_info(config.server_cert).fingerprint

    monkeypatch.setattr(tool, "_probe_verified", flaky_verified)
    document, code = tool.auto_renew(config)
    assert code == 0
    assert document["result"] == "renewed"
    assert len(restarts) == 1
    assert post_attempts == 3
    assert all(0 < t <= config.total_budget_seconds - config.rollback_reserve_seconds for t in probe_timeouts)


@pytest.mark.parametrize(
    "failure_kind",
    [
        "ssl_chain",
        "ssl_hostname",
        "ssl_expired",
        "connection_reset",
        "host_unreachable",
        "net_unreachable",
        "wrong_fingerprint",
    ],
)
def test_kf191_non_transient_probe_errors_fail_immediately_with_zero_retries(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    failure_kind: str,
) -> None:
    import errno
    import ssl

    tool = load_tool()
    material = make_material(tmp_path, server_days=20)
    config = _fast_config(tool, config_for(tool, tmp_path, material))
    old_bytes = config.server_cert.read_bytes()
    old_fp = tool._certificate_info(config.server_cert).fingerprint
    restarts: list[str] = []
    post_renew_calls = 0

    monkeypatch.setattr(tool, "_unit_is_active", lambda _unit: True)
    monkeypatch.setattr(tool, "_restart_activation", lambda unit: restarts.append(unit))
    monkeypatch.setattr(tool, "_probe_unverified", lambda *_a, **_kw: old_fp)

    def fake_verified(*_a, **_kw):
        nonlocal post_renew_calls
        if len(restarts) == 0:
            return old_fp
        if len(restarts) == 1:
            post_renew_calls += 1
            if failure_kind == "wrong_fingerprint":
                return "0" * 64
            err = tool.LifecycleError("tls_verified_probe_failed")
            if failure_kind == "ssl_chain":
                err.__cause__ = ssl.SSLCertVerificationError("unable to get local issuer certificate")
            elif failure_kind == "ssl_hostname":
                err.__cause__ = ssl.SSLCertVerificationError("Hostname mismatch")
            elif failure_kind == "ssl_expired":
                err.__cause__ = ssl.SSLCertVerificationError("certificate has expired")
            elif failure_kind == "connection_reset":
                err.__cause__ = ConnectionResetError("connection reset by peer")
            elif failure_kind == "host_unreachable":
                err.__cause__ = OSError(errno.EHOSTUNREACH, "host unreachable")
            elif failure_kind == "net_unreachable":
                err.__cause__ = OSError(errno.ENETUNREACH, "network unreachable")
            raise err
        return old_fp

    monkeypatch.setattr(tool, "_probe_verified", fake_verified)
    document, code = tool.auto_renew(config)
    assert post_renew_calls == 1
    assert code == 2
    assert document["result"] == "renewal_failed_rolled_back"
    assert document["rollback_verified"] is True
    assert config.server_cert.read_bytes() == old_bytes


def test_kf191_slow_rollback_start_within_reserve_proves_verified_healthy_recovery(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from types import SimpleNamespace

    tool = load_tool()
    material = make_material(tmp_path, server_days=20)
    config = config_for(tool, tmp_path, material)
    old_bytes = config.server_cert.read_bytes()
    old_fp = tool._certificate_info(config.server_cert).fingerprint
    now = [0.0]
    restart_limits: list[float] = []
    rollback_probes = 0
    real_run = tool._run

    def fake_sleep(seconds: float) -> None:
        now[0] += seconds

    def simulated_run(argv, **kwargs):
        if argv[0] != "systemctl":
            return real_run(argv, **kwargs)
        limit = kwargs["timeout"]
        restart_limits.append(limit)
        # Forward restart takes 30s; slow rollback restart takes 35s within rollback reserve.
        delay = 30.0 if len(restart_limits) == 1 else 35.0
        assert delay <= limit
        now[0] += delay
        return ""

    monkeypatch.setattr(tool, "_run", simulated_run)
    monkeypatch.setattr(tool, "_unit_is_active", lambda _unit: True)
    monkeypatch.setattr(
        tool,
        "time",
        SimpleNamespace(monotonic=lambda: now[0], sleep=fake_sleep),
    )

    def fake_unverified(*_a, **kw):
        nonlocal rollback_probes
        if len(restart_limits) == 0:
            now[0] += 5.0
            return old_fp
        rollback_probes += 1
        assert 0 < kw["timeout"] <= config.total_budget_seconds - now[0]
        if rollback_probes <= 2:
            err = tool.LifecycleError("tls_probe_failed")
            err.__cause__ = ConnectionRefusedError("broker container booting")
            raise err
        return old_fp

    def fake_verified(*_a, **_kw):
        if len(restart_limits) == 0:
            return old_fp
        if len(restart_limits) == 1:
            return "f" * 64  # Candidate fingerprint mismatch triggers rollback.
        return old_fp

    monkeypatch.setattr(tool, "_probe_unverified", fake_unverified)
    monkeypatch.setattr(tool, "_probe_verified", fake_verified)

    document, code = tool.auto_renew(config)
    assert code == 2
    assert document["result"] == "renewal_failed_rolled_back"
    assert document["rollback_attempted"] is True
    assert document["rollback_verified"] is True
    assert document["backup_preserved"] is False
    assert restart_limits == [90.0, 105.0]
    assert rollback_probes == 3
    assert now[0] <= config.total_budget_seconds
    assert config.server_cert.read_bytes() == old_bytes
    assert not any(
        path.name.startswith(".n3w-certificate-lifecycle.")
        for path in tmp_path.iterdir()
    )


def test_kf191_rollback_budget_exhausted_proves_unproven_path_with_backup_and_alarm(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from types import SimpleNamespace

    tool = load_tool()
    material = make_material(tmp_path, server_days=20)
    config = config_for(tool, tmp_path, material)
    old_bytes = config.server_cert.read_bytes()
    old_fp = tool._certificate_info(config.server_cert).fingerprint
    now = [0.0]
    restart_limits: list[float] = []
    real_run = tool._run

    def fake_sleep(seconds: float) -> None:
        now[0] += seconds

    def simulated_run(argv, **kwargs):
        if argv[0] != "systemctl":
            return real_run(argv, **kwargs)
        limit = kwargs["timeout"]
        restart_limits.append(limit)
        delay = 90.0 if len(restart_limits) == 1 else 34.0
        assert delay <= limit
        now[0] += delay
        return ""

    monkeypatch.setattr(tool, "_run", simulated_run)
    monkeypatch.setattr(tool, "_unit_is_active", lambda _unit: True)
    monkeypatch.setattr(
        tool,
        "time",
        SimpleNamespace(monotonic=lambda: now[0], sleep=fake_sleep),
    )

    def fake_unverified(*_a, **kw):
        if len(restart_limits) == 0:
            return old_fp
        # Consume 2s per refused rollback attempt until total 150s budget is exhausted.
        step = min(2.0, kw["timeout"])
        now[0] += step
        err = tool.LifecycleError("tls_probe_failed")
        err.__cause__ = ConnectionRefusedError("still down")
        raise err

    def fake_verified(*_a, **kw):
        if len(restart_limits) == 0:
            return old_fp
        step = min(5.0, kw["timeout"])
        now[0] += step
        err = tool.LifecycleError("tls_verified_probe_failed")
        err.__cause__ = ConnectionRefusedError("forward probe refused")
        raise err

    monkeypatch.setattr(tool, "_probe_unverified", fake_unverified)
    monkeypatch.setattr(tool, "_probe_verified", fake_verified)

    document, code = tool.auto_renew(config)
    assert code == 3
    assert document["result"] == "rollback_unproven"
    assert document["rollback_verified"] is False
    assert document["backup_preserved"] is True
    assert document["alarm"] in {"tls_probe_failed", "tls_readiness_timeout"}
    assert now[0] <= config.total_budget_seconds + 1e-6
    assert config.server_cert.read_bytes() == old_bytes
    assert any(
        (path / "server.previous.pem").is_file()
        for path in tmp_path.iterdir()
        if path.is_dir() and path.name.startswith(".n3w-certificate-lifecycle.")
    )


def test_kf191_forward_restart_timeout_waits_for_inflight_job_then_recovers(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from types import SimpleNamespace

    tool = load_tool()
    material = make_material(tmp_path, server_days=20)
    config = config_for(tool, tmp_path, material)
    old_bytes = config.server_cert.read_bytes()
    old_fp = tool._certificate_info(config.server_cert).fingerprint
    now = [0.0]
    restart_limits: list[float] = []
    job_states = iter(("in_flight", "in_flight", "settled"))
    job_timeouts: list[float] = []
    real_run = tool._run

    def fake_sleep(seconds: float) -> None:
        now[0] += seconds

    def simulated_run(argv, **kwargs):
        if argv[0] != "systemctl":
            return real_run(argv, **kwargs)
        limit = kwargs["timeout"]
        restart_limits.append(limit)
        if len(restart_limits) == 1:
            now[0] += limit
            raise tool.LifecycleError("subprocess_unavailable")
        now[0] += 10.0
        return ""

    def fake_inspect_job(_unit: str, *, timeout: float):
        job_timeouts.append(timeout)
        return next(job_states)

    monkeypatch.setattr(tool, "_run", simulated_run)
    monkeypatch.setattr(tool, "_unit_is_active", lambda _unit: True)
    monkeypatch.setattr(tool, "_inspect_restart_job_state", fake_inspect_job)
    monkeypatch.setattr(
        tool,
        "time",
        SimpleNamespace(monotonic=lambda: now[0], sleep=fake_sleep),
    )
    monkeypatch.setattr(tool, "_probe_unverified", lambda *_a, **_kw: old_fp)
    monkeypatch.setattr(tool, "_probe_verified", lambda *_a, **_kw: old_fp)

    document, code = tool.auto_renew(config)
    assert code == 2
    assert document["result"] == "renewal_failed_rolled_back"
    assert document["rollback_verified"] is True
    assert len(job_timeouts) == 3
    assert restart_limits == [95.0, 44.0]
    assert now[0] == 106.0
    assert config.server_cert.read_bytes() == old_bytes


@pytest.mark.parametrize("job_state", ["in_flight", "unknown"])
def test_kf191_forward_restart_timeout_unsettled_job_prevents_overlap(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    job_state: str,
) -> None:
    from types import SimpleNamespace

    tool = load_tool()
    material = make_material(tmp_path, server_days=20)
    config = config_for(tool, tmp_path, material)
    old_bytes = config.server_cert.read_bytes()
    old_fp = tool._certificate_info(config.server_cert).fingerprint
    now = [0.0]
    restart_calls = 0
    real_run = tool._run

    def fake_sleep(seconds: float) -> None:
        now[0] += seconds

    def simulated_run(argv, **kwargs):
        nonlocal restart_calls
        if argv[0] != "systemctl":
            return real_run(argv, **kwargs)
        restart_calls += 1
        now[0] += kwargs["timeout"]
        raise tool.LifecycleError("subprocess_unavailable")

    monkeypatch.setattr(tool, "_run", simulated_run)
    monkeypatch.setattr(tool, "_unit_is_active", lambda _unit: True)
    monkeypatch.setattr(tool, "_inspect_restart_job_state", lambda _u, **_kw: job_state)
    monkeypatch.setattr(
        tool,
        "time",
        SimpleNamespace(monotonic=lambda: now[0], sleep=fake_sleep),
    )
    monkeypatch.setattr(tool, "_probe_unverified", lambda *_a, **_kw: old_fp)
    monkeypatch.setattr(tool, "_probe_verified", lambda *_a, **_kw: old_fp)

    document, code = tool.auto_renew(config)
    assert code == 3
    assert restart_calls == 1  # Never overlaps a second restart while job is unsettled/unknown.
    assert document["result"] == "rollback_unproven"
    assert document["rollback_verified"] is False
    assert document["backup_preserved"] is True
    assert document["alarm"] == (
        "restart_job_still_active" if job_state == "in_flight" else "restart_job_state_unknown"
    )
    assert now[0] <= config.total_budget_seconds
    assert config.server_cert.read_bytes() != old_bytes
    backup_files = [
        path / "server.previous.pem"
        for path in tmp_path.iterdir()
        if path.is_dir() and path.name.startswith(".n3w-certificate-lifecycle.")
    ]
    assert len(backup_files) == 1
    assert backup_files[0].read_bytes() == old_bytes


@pytest.mark.parametrize(
    ("returncode", "stdout", "expected"),
    [
        (0, "ActiveState=active\nSubState=running\nResult=success\nJob=\n", "settled"),
        (0, "ActiveState=inactive\nSubState=dead\nResult=success\nJob=0\n", "settled"),
        (0, "ActiveState=failed\nSubState=failed\nResult=exit-code\nJob=\n", "settled"),
        (0, "ActiveState=activating\nSubState=start\nResult=success\nJob=42\n", "in_flight"),
        (0, "ActiveState=active\nSubState=running\nResult=success\nJob=99\n", "in_flight"),
        (0, "ActiveState=deactivating\nSubState=stop-sigterm\nResult=success\nJob=\n", "in_flight"),
        (0, "ActiveState=active\nSubState=auto-restart\nResult=success\nJob=\n", "in_flight"),
        (1, "", "unknown"),
        (0, "ActiveState=\nSubState=\nJob=\n", "unknown"),
    ],
)
def test_kf191_inspect_restart_job_state_parses_systemd_properties(
    monkeypatch: pytest.MonkeyPatch,
    returncode: int,
    stdout: str,
    expected: str,
) -> None:
    from types import SimpleNamespace

    tool = load_tool()
    monkeypatch.setattr(
        tool.subprocess,
        "run",
        lambda *_a, **_kw: SimpleNamespace(returncode=returncode, stdout=stdout, stderr=""),
    )
    assert tool._inspect_restart_job_state(tool.EXPECTED_ACTIVATION_UNIT, timeout=5.0) == expected


def test_kf191_boundary_insufficient_forward_budget_before_swap_aborts_without_mutation(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from types import SimpleNamespace

    tool = load_tool()
    material = make_material(tmp_path, server_days=20)
    config = config_for(tool, tmp_path, material)
    old_bytes = config.server_cert.read_bytes()
    old_fp = tool._certificate_info(config.server_cert).fingerprint
    now = [0.0]
    restarts: list[str] = []
    real_generate = tool._generate_candidate

    def slow_generate(cfg, workspace):
        result = real_generate(cfg, workspace)
        now[0] = 92.0  # Only 13s < 15s (verify reserve 10s + min restart 5s) left before 105s.
        return result

    monkeypatch.setattr(tool, "time", SimpleNamespace(monotonic=lambda: now[0]))
    monkeypatch.setattr(tool, "_unit_is_active", lambda _unit: True)
    monkeypatch.setattr(tool, "_probe_unverified", lambda *_a, **_kw: old_fp)
    monkeypatch.setattr(tool, "_probe_verified", lambda *_a, **_kw: old_fp)
    monkeypatch.setattr(tool, "_generate_candidate", slow_generate)
    monkeypatch.setattr(tool, "_restart_activation", lambda unit: restarts.append(unit))

    document, code = tool.auto_renew(config)
    assert code == 2
    assert document["result"] == "forward_budget_insufficient_before_swap"
    assert document["rollback_attempted"] is False
    assert restarts == []
    assert config.server_cert.read_bytes() == old_bytes


def test_kf191_boundary_insufficient_budget_after_swap_before_restart_rolls_back(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from types import SimpleNamespace

    tool = load_tool()
    material = make_material(tmp_path, server_days=20)
    config = config_for(tool, tmp_path, material)
    old_bytes = config.server_cert.read_bytes()
    old_fp = tool._certificate_info(config.server_cert).fingerprint
    now = [0.0]
    restarts: list[str] = []
    real_fsync = tool._fsync_directory
    fsync_calls = 0

    def slow_fsync(path: Path) -> None:
        nonlocal fsync_calls
        fsync_calls += 1
        real_fsync(path)
        if fsync_calls == 1:
            now[0] = 96.0  # Remaining forward 9s <= 10s forward verify reserve.

    monkeypatch.setattr(tool, "time", SimpleNamespace(monotonic=lambda: now[0]))
    monkeypatch.setattr(tool, "_unit_is_active", lambda _unit: True)
    monkeypatch.setattr(tool, "_probe_unverified", lambda *_a, **_kw: old_fp)
    monkeypatch.setattr(tool, "_probe_verified", lambda *_a, **_kw: old_fp)
    monkeypatch.setattr(tool, "_fsync_directory", slow_fsync)
    monkeypatch.setattr(tool, "_restart_activation", lambda unit: restarts.append(unit))

    document, code = tool.auto_renew(config)
    assert code == 2
    assert document["result"] == "renewal_failed_rolled_back"
    assert document["renewal_failure_reason"] == "forward_restart_budget_exhausted"
    assert document["rollback_verified"] is True
    assert restarts == [tool.EXPECTED_ACTIVATION_UNIT]  # Only the rollback restart ran.
    assert config.server_cert.read_bytes() == old_bytes


def test_kf191_precheck_openssl_and_probes_receive_capped_timeouts_from_entry(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from types import SimpleNamespace

    tool = load_tool()
    material = make_material(tmp_path, server_days=20)
    config = config_for(tool, tmp_path, material)
    old_fp = tool._certificate_info(config.server_cert).fingerprint
    now = [0.0]
    openssl_timeouts: list[float] = []
    probe_timeouts: list[float] = []
    real_run = tool._run

    def tracking_run(argv, **kwargs):
        openssl_timeouts.append(kwargs["timeout"])
        if len(openssl_timeouts) == 1:
            now[0] = 98.0  # Only 7.0s left before forward_deadline (105.0s).
        return real_run(argv, **kwargs)

    def tracking_probe(*_a, **kwargs):
        probe_timeouts.append(kwargs["timeout"])
        return old_fp

    monkeypatch.setattr(tool, "time", SimpleNamespace(monotonic=lambda: now[0]))
    monkeypatch.setattr(tool, "_run", tracking_run)
    monkeypatch.setattr(tool, "_unit_is_active", lambda _unit: True)
    monkeypatch.setattr(tool, "_probe_unverified", tracking_probe)
    monkeypatch.setattr(tool, "_probe_verified", tracking_probe)

    document, code = tool.auto_renew(config)
    assert code == 2
    assert document["result"] == "forward_budget_insufficient_before_swap"
    assert openssl_timeouts[0] == 20.0
    assert all(t == 7.0 for t in openssl_timeouts[1:])
    assert probe_timeouts == [7.0, 7.0]


def test_kf191_maintenance_lock_and_broker_ota_mutual_exclusion_preserved(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    import fcntl

    tool = load_tool()
    material = make_material(tmp_path, server_days=20)
    config = config_for(tool, tmp_path, material)
    old_bytes = config.server_cert.read_bytes()
    lock_path = config.status_file.parent / ".certificate-lifecycle.lock"
    fd = os.open(lock_path, os.O_RDWR | os.O_CREAT, 0o600)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        rc = tool.main(
            [
                "auto-renew",
                "--server-cert",
                str(config.server_cert),
                "--server-key",
                str(config.server_key),
                "--ca-cert",
                str(config.ca_cert),
                "--ca-key",
                str(config.ca_key),
                "--server-name",
                config.server_name,
                "--status-file",
                str(config.status_file),
                "--allowed-root",
                str(tmp_path),
            ]
        )
    finally:
        fcntl.flock(fd, fcntl.LOCK_UN)
        os.close(fd)

    output = json.loads(capsys.readouterr().out.strip().splitlines()[-1])
    assert rc == 2
    assert output["result"] == "lifecycle_lock_busy"
    assert config.server_cert.read_bytes() == old_bytes

    f4_unit = (
        ROOT / "infra/n3w-t1/f4/n3wfc4-broker-certificate-lifecycle.service"
    ).read_text(encoding="utf-8")
    assert "TimeoutStartSec=180" in f4_unit
    assert "ExecStartPre=/usr/local/sbin/n3w-t1-f4-activation eligibility --phase certificate" in f4_unit
    ota_dropin = (
        ROOT
        / "infra/n3w-t1/systemd/n3wfc4-broker-certificate-lifecycle.service.d/"
        "ota-broker-recovery.conf"
    ).read_text(encoding="utf-8")
    assert "--check-broker-cert-lifecycle" in ota_dropin


@pytest.mark.parametrize("elapsed", [0.75, 1.0, 1.001])
def test_kf191_ca_load_debits_connect_budget(monkeypatch, elapsed):
    from types import SimpleNamespace

    tool = load_tool()
    clock = [0.0]
    timeouts = []

    class Context:
        def load_verify_locations(self, **kwargs):
            clock[0] += elapsed

    def connect(address, timeout):
        timeouts.append(timeout)
        raise TimeoutError

    monkeypatch.setattr(tool, "time", SimpleNamespace(monotonic=lambda: clock[0]))
    monkeypatch.setattr(tool.ssl, "SSLContext", lambda *_: Context())
    monkeypatch.setattr(tool.socket, "create_connection", connect)
    with pytest.raises(tool.LifecycleError):
        tool._probe_verified("127.0.0.1", 8883, "broker.test", Path("unused"), timeout=1.0)
    assert timeouts == ([0.25] if elapsed == 0.75 else [])


@pytest.mark.parametrize("case", [
    "unknown", "settled", "late_forward", "late_rollback", "forward_boundary",
])
def test_kf191_deadline_and_job_query(tmp_path, monkeypatch, case):
    from types import SimpleNamespace

    tool = load_tool()
    cfg = config_for(tool, tmp_path, make_material(tmp_path, server_days=20))
    old = cfg.server_cert.read_bytes()
    fp = tool._certificate_info(cfg.server_cert).fingerprint
    clock = [0.0]
    commands = []
    run = tool._run

    def command(args, **kw):
        if args[0] != "systemctl":
            return run(args, **kw)
        commands.append(args[1])
        if args[1] == "show":
            assert 0 < kw["timeout"] <= 150 - clock[0]
            if case == "unknown":
                raise tool.LifecycleError("subprocess_unavailable")
            return "ActiveState=active\nSubState=running\nJob=0\n"
        assert args[1] == "restart"
        if len(commands) == 1 and case not in {"late_forward", "forward_boundary"}:
            clock[0] += kw["timeout"]
            raise tool.LifecycleError("subprocess_unavailable")
        return ""

    def verified(*args, **kwargs):
        if not commands:
            return fp
        if commands == ["restart"]:
            candidate = tool._certificate_info(cfg.server_cert).fingerprint
            clock[0] = 105.0 if case == "forward_boundary" else 150.001
            return candidate
        if case == "late_rollback":
            clock[0] = 150.001
        return fp

    monkeypatch.setattr(tool, "_unit_is_active", lambda _: True)
    monkeypatch.setattr(tool, "_run", command)
    monkeypatch.setattr(tool, "time", SimpleNamespace(monotonic=lambda: clock[0]))
    monkeypatch.setattr(tool, "_probe_unverified", lambda *a, **kw: fp)
    monkeypatch.setattr(tool, "_probe_verified", verified)
    doc, code = tool.auto_renew(cfg)
    if case in {"settled", "forward_boundary"}:
        if case == "settled":
            assert commands == ["restart", "show", "restart"]
        else:
            assert doc["alarm"] == "forward_deadline_exceeded" and doc["renewal_failure_reason"]
        assert code == 2 and doc["rollback_verified"]
        assert doc["result"] == "renewal_failed_rolled_back"
        assert cfg.server_cert.read_bytes() == old
        assert not doc["backup_preserved"] and not list(tmp_path.glob(".n3w-certificate-lifecycle.*"))
        return
    if case == "unknown":
        assert commands == ["restart", "show"]
        assert doc["alarm"] == "restart_job_state_unknown"
    assert code == 3 and doc["result"] == "rollback_unproven"
    assert not doc["rollback_verified"]
    assert doc["backup_preserved"] and doc["alarm"]
    assert any(p.read_bytes() == old for p in tmp_path.glob(".n3w-*/server.previous.pem"))


def test_status_replace_completes_directory_sync_across_deadline(tmp_path, monkeypatch):
    tool = load_tool()
    path = tmp_path / "status.json"
    clock = [0.0]
    synced = []
    fsync = os.fsync

    def sync(fd):
        fsync(fd)
        synced.append(stat.S_ISDIR(os.fstat(fd).st_mode))
        clock[0] = 105.001

    monkeypatch.setattr(tool.time, "monotonic", lambda: clock[0])
    monkeypatch.setattr(tool.os, "fsync", sync)
    with tool._budget_phase(105.0):
        tool._atomic_write_status(path, {"result": "renewed"})
    assert synced == [False, True] and json.loads(path.read_text())["result"] == "renewed"
