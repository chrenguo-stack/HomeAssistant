from __future__ import annotations

import base64
import hashlib
import ipaddress
import json
import os
import secrets
import shutil
from collections.abc import Callable
from dataclasses import asdict, dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import ExtendedKeyUsageOID, NameOID

from greenhouse_manager.ops.t1_clean_service_credential_bundle import (
    create_clean_service_credential_bundle,
    verify_clean_service_credential_bundle,
)
from greenhouse_manager.runtime.dynsec_api import DynsecProvisioner, DynsecTransport
from greenhouse_manager.runtime.service_identity_plan import (
    ServiceCredentials,
    ServiceIdentityPlan,
    build_service_identity_plan,
)

SCHEMA = "gh.n3w.t1-fresh-broker-bootstrap/1"
DEFAULT_SERVER_NAME = "mqtt.greenhouse.local"
DEFAULT_COMPATIBILITY_DNS = ("armbian",)
CA_VALIDITY_DAYS = 3650
SERVER_VALIDITY_DAYS = 825
ADMIN_USERNAME = "admin"
SERVICE_NAMES = ("provisioning", "manager", "homeassistant")


class FreshBrokerBootstrapError(RuntimeError):
    pass


@dataclass(frozen=True, slots=True)
class FreshBrokerBootstrapReport:
    schema: str
    system_id: str
    server_name: str
    san_dns: tuple[str, ...]
    san_ip: tuple[str, ...]
    ca_sha256: str
    server_sha256: str
    service_count: int
    node_credential_count: int
    dynsec_admin_secret_created: bool
    broker_transport_ca_separate_from_system_ca: bool
    secret_values_included: bool
    production_service_start: bool
    network_operation: bool
    board_access: bool

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def _contains_symlink(path: Path) -> bool:
    current = path
    while True:
        if current.is_symlink():
            return True
        if current == current.parent:
            return False
        current = current.parent


def _private_directory(path: Path) -> None:
    path.mkdir(mode=0o700)
    os.chmod(path, 0o700)
    if path.is_symlink() or path.stat().st_mode & 0o777 != 0o700:
        raise FreshBrokerBootstrapError("private_directory_invalid")


def _write_private(path: Path, payload: bytes) -> None:
    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_NOFOLLOW", 0)
    descriptor = os.open(path, flags, 0o600)
    try:
        with os.fdopen(descriptor, "wb") as stream:
            stream.write(payload)
            stream.flush()
            os.fsync(stream.fileno())
        os.chmod(path, 0o600)
    except Exception:
        path.unlink(missing_ok=True)
        raise


def _canonical_json(value: object) -> bytes:
    return json.dumps(
        value,
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
    ).encode("utf-8")


def _certificate_fingerprint(certificate: x509.Certificate) -> str:
    return certificate.fingerprint(hashes.SHA256()).hex()


def _generate_tls(
    *,
    system_id: str,
    server_name: str,
    compatibility_dns: tuple[str, ...],
    now: datetime,
) -> tuple[bytes, bytes, bytes, bytes, tuple[str, ...], tuple[str, ...]]:
    ca_key = ec.generate_private_key(ec.SECP256R1())
    ca_name = x509.Name(
        [
            x509.NameAttribute(NameOID.ORGANIZATION_NAME, "Greenhouse N3-W"),
            x509.NameAttribute(NameOID.COMMON_NAME, f"Greenhouse Broker CA {system_id}"),
        ]
    )
    ca_certificate = (
        x509.CertificateBuilder()
        .subject_name(ca_name)
        .issuer_name(ca_name)
        .public_key(ca_key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - timedelta(minutes=5))
        .not_valid_after(now + timedelta(days=CA_VALIDITY_DAYS))
        .add_extension(x509.BasicConstraints(ca=True, path_length=0), critical=True)
        .add_extension(
            x509.KeyUsage(
                digital_signature=True,
                content_commitment=False,
                key_encipherment=False,
                data_encipherment=False,
                key_agreement=False,
                key_cert_sign=True,
                crl_sign=True,
                encipher_only=None,
                decipher_only=None,
            ),
            critical=True,
        )
        .sign(ca_key, hashes.SHA256())
    )

    server_key = ec.generate_private_key(ec.SECP256R1())
    server_subject = x509.Name(
        [
            x509.NameAttribute(NameOID.ORGANIZATION_NAME, "Greenhouse N3-W"),
            x509.NameAttribute(NameOID.COMMON_NAME, server_name),
        ]
    )
    dns_names = tuple(dict.fromkeys((server_name, *compatibility_dns)))
    ip_names = ("127.0.0.1",)
    san = x509.SubjectAlternativeName(
        [
            *(x509.DNSName(name) for name in dns_names),
            *(x509.IPAddress(ipaddress.ip_address(value)) for value in ip_names),
        ]
    )
    server_certificate = (
        x509.CertificateBuilder()
        .subject_name(server_subject)
        .issuer_name(ca_certificate.subject)
        .public_key(server_key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - timedelta(minutes=5))
        .not_valid_after(now + timedelta(days=SERVER_VALIDITY_DAYS))
        .add_extension(x509.BasicConstraints(ca=False, path_length=None), critical=True)
        .add_extension(
            x509.KeyUsage(
                digital_signature=True,
                content_commitment=False,
                key_encipherment=False,
                data_encipherment=False,
                key_agreement=True,
                key_cert_sign=False,
                crl_sign=False,
                encipher_only=False,
                decipher_only=False,
            ),
            critical=True,
        )
        .add_extension(
            x509.ExtendedKeyUsage([ExtendedKeyUsageOID.SERVER_AUTH]),
            critical=False,
        )
        .add_extension(san, critical=False)
        .sign(ca_key, hashes.SHA256())
    )

    return (
        ca_key.private_bytes(
            serialization.Encoding.PEM,
            serialization.PrivateFormat.PKCS8,
            serialization.NoEncryption(),
        ),
        ca_certificate.public_bytes(serialization.Encoding.PEM),
        server_key.private_bytes(
            serialization.Encoding.PEM,
            serialization.PrivateFormat.PKCS8,
            serialization.NoEncryption(),
        ),
        server_certificate.public_bytes(serialization.Encoding.PEM),
        dns_names,
        ip_names,
    )


def _generate_registration_tls(
    *,
    system_id: str,
    now: datetime,
) -> tuple[bytes, bytes]:
    key = ec.generate_private_key(ec.SECP256R1())
    common_name = (
        "n3w-registration-"
        + hashlib.sha256(system_id.encode("utf-8")).hexdigest()[:16]
    )
    subject = x509.Name(
        [
            x509.NameAttribute(
                NameOID.ORGANIZATION_NAME,
                "Greenhouse N3-W",
            ),
            x509.NameAttribute(
                NameOID.COMMON_NAME,
                common_name,
            ),
        ]
    )
    certificate = (
        x509.CertificateBuilder()
        .subject_name(subject)
        .issuer_name(subject)
        .public_key(key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - timedelta(minutes=5))
        .not_valid_after(now + timedelta(days=SERVER_VALIDITY_DAYS))
        .add_extension(
            x509.BasicConstraints(ca=False, path_length=None),
            critical=True,
        )
        .add_extension(
            x509.KeyUsage(
                digital_signature=True,
                content_commitment=False,
                key_encipherment=False,
                data_encipherment=False,
                key_agreement=True,
                key_cert_sign=False,
                crl_sign=False,
                encipher_only=False,
                decipher_only=False,
            ),
            critical=True,
        )
        .add_extension(
            x509.ExtendedKeyUsage(
                [ExtendedKeyUsageOID.SERVER_AUTH]
            ),
            critical=False,
        )
        .sign(key, hashes.SHA256())
    )
    return (
        key.private_bytes(
            serialization.Encoding.PEM,
            serialization.PrivateFormat.PKCS8,
            serialization.NoEncryption(),
        ),
        certificate.public_bytes(
            serialization.Encoding.PEM
        ),
    )


def _load_certificate(path: Path) -> x509.Certificate:
    try:
        return x509.load_pem_x509_certificate(path.read_bytes())
    except (OSError, ValueError) as error:
        raise FreshBrokerBootstrapError("certificate_invalid") from error


def _load_private_key(path: Path):
    try:
        return serialization.load_pem_private_key(path.read_bytes(), password=None)
    except (OSError, ValueError, TypeError) as error:
        raise FreshBrokerBootstrapError("private_key_invalid") from error


def _verify_tls(root: Path, *, server_name: str) -> dict[str, Any]:
    tls = root / "tls"
    for name in (
        "ca.key",
        "ca.pem",
        "server.key",
        "server.pem",
        "registration.key",
        "registration.pem",
    ):
        path = tls / name
        if (
            not path.is_file()
            or path.is_symlink()
            or path.stat().st_mode & 0o777 != 0o600
        ):
            raise FreshBrokerBootstrapError("tls_inventory_invalid")

    ca = _load_certificate(tls / "ca.pem")
    server = _load_certificate(tls / "server.pem")
    registration = _load_certificate(
        tls / "registration.pem"
    )
    ca_key = _load_private_key(tls / "ca.key")
    server_key = _load_private_key(tls / "server.key")
    registration_key = _load_private_key(
        tls / "registration.key"
    )

    if ca.subject != ca.issuer:
        raise FreshBrokerBootstrapError("ca_not_self_issued")
    if ca.extensions.get_extension_for_class(x509.BasicConstraints).value.ca is not True:
        raise FreshBrokerBootstrapError("ca_constraints_invalid")
    if server.issuer != ca.subject:
        raise FreshBrokerBootstrapError("server_issuer_invalid")
    if server.extensions.get_extension_for_class(x509.BasicConstraints).value.ca is not False:
        raise FreshBrokerBootstrapError("server_constraints_invalid")

    ca.public_key().verify(
        server.signature,
        server.tbs_certificate_bytes,
        ec.ECDSA(server.signature_hash_algorithm),
    )

    ca_public = ca.public_key().public_bytes(
        serialization.Encoding.DER,
        serialization.PublicFormat.SubjectPublicKeyInfo,
    )
    ca_key_public = ca_key.public_key().public_bytes(
        serialization.Encoding.DER,
        serialization.PublicFormat.SubjectPublicKeyInfo,
    )
    server_public = server.public_key().public_bytes(
        serialization.Encoding.DER,
        serialization.PublicFormat.SubjectPublicKeyInfo,
    )
    server_key_public = server_key.public_key().public_bytes(
        serialization.Encoding.DER,
        serialization.PublicFormat.SubjectPublicKeyInfo,
    )
    if not secrets.compare_digest(ca_public, ca_key_public):
        raise FreshBrokerBootstrapError("ca_key_mismatch")
    if not secrets.compare_digest(server_public, server_key_public):
        raise FreshBrokerBootstrapError("server_key_mismatch")

    registration_public = registration.public_key().public_bytes(
        serialization.Encoding.DER,
        serialization.PublicFormat.SubjectPublicKeyInfo,
    )
    registration_key_public = (
        registration_key.public_key().public_bytes(
            serialization.Encoding.DER,
            serialization.PublicFormat.SubjectPublicKeyInfo,
        )
    )
    if not secrets.compare_digest(
        registration_public,
        registration_key_public,
    ):
        raise FreshBrokerBootstrapError(
            "registration_key_mismatch"
        )
    if secrets.compare_digest(
        registration_public,
        server_public,
    ):
        raise FreshBrokerBootstrapError(
            "registration_key_not_dedicated"
        )
    if registration.subject != registration.issuer:
        raise FreshBrokerBootstrapError(
            "registration_certificate_not_self_issued"
        )
    registration.public_key().verify(
        registration.signature,
        registration.tbs_certificate_bytes,
        ec.ECDSA(registration.signature_hash_algorithm),
    )
    if (
        registration.extensions
        .get_extension_for_class(
            x509.BasicConstraints
        )
        .value.ca
        is not False
    ):
        raise FreshBrokerBootstrapError(
            "registration_constraints_invalid"
        )
    registration_eku = (
        registration.extensions
        .get_extension_for_class(
            x509.ExtendedKeyUsage
        )
        .value
    )
    if ExtendedKeyUsageOID.SERVER_AUTH not in registration_eku:
        raise FreshBrokerBootstrapError(
            "registration_server_auth_missing"
        )

    san = server.extensions.get_extension_for_class(x509.SubjectAlternativeName).value
    dns_names = tuple(san.get_values_for_type(x509.DNSName))
    ip_names = tuple(str(value) for value in san.get_values_for_type(x509.IPAddress))
    if server_name not in dns_names or "127.0.0.1" not in ip_names:
        raise FreshBrokerBootstrapError("server_san_invalid")
    eku = server.extensions.get_extension_for_class(x509.ExtendedKeyUsage).value
    if ExtendedKeyUsageOID.SERVER_AUTH not in eku:
        raise FreshBrokerBootstrapError("server_auth_missing")

    return {
        "ca_sha256": _certificate_fingerprint(ca),
        "server_sha256": _certificate_fingerprint(server),
        "registration_sha256": _certificate_fingerprint(
            registration
        ),
        "san_dns": dns_names,
        "san_ip": ip_names,
    }


def create_fresh_broker_materials(
    destination: str | Path,
    *,
    system_id: str,
    server_name: str = DEFAULT_SERVER_NAME,
    compatibility_dns: tuple[str, ...] = DEFAULT_COMPATIBILITY_DNS,
    now: datetime | None = None,
    random_bytes: Callable[[int], bytes] = secrets.token_bytes,
) -> FreshBrokerBootstrapReport:
    requested = Path(destination).expanduser()
    if requested.exists() or requested.is_symlink():
        raise FreshBrokerBootstrapError("destination_already_exists")
    if not requested.parent.is_dir() or _contains_symlink(requested.parent):
        raise FreshBrokerBootstrapError("destination_parent_invalid")

    observed = (now or datetime.now(UTC)).astimezone(UTC)
    root = requested.parent.resolve() / requested.name
    created = False
    try:
        _private_directory(root)
        created = True
        _private_directory(root / "tls")
        _private_directory(root / "private")

        ca_key, ca_cert, server_key, server_cert, dns_names, ip_names = _generate_tls(
            system_id=system_id,
            server_name=server_name,
            compatibility_dns=compatibility_dns,
            now=observed,
        )
        registration_key, registration_cert = (
            _generate_registration_tls(
                system_id=system_id,
                now=observed,
            )
        )
        for name, payload in (
            ("ca.key", ca_key),
            ("ca.pem", ca_cert),
            ("server.key", server_key),
            ("server.pem", server_cert),
            ("registration.key", registration_key),
            ("registration.pem", registration_cert),
        ):
            _write_private(root / "tls" / name, payload)

        admin_password = base64.urlsafe_b64encode(random_bytes(32)).rstrip(b"=")
        _write_private(root / "private" / "dynsec-admin-password", admin_password + b"\n")

        create_clean_service_credential_bundle(
            root / "service-credentials",
            system_id=system_id,
            generation=1,
            random_bytes=random_bytes,
        )

        tls_report = _verify_tls(root, server_name=server_name)
        manifest = {
            "schema": SCHEMA,
            "system_id": system_id,
            "server_name": server_name,
            "san_dns": list(dns_names),
            "san_ip": list(ip_names),
            "ca_sha256": tls_report["ca_sha256"],
            "server_sha256": tls_report["server_sha256"],
            "registration_sha256": (
                tls_report["registration_sha256"]
            ),
            "service_count": 3,
            "service_names": list(SERVICE_NAMES),
            "node_credential_count": 0,
            "node_precreation_forbidden": True,
            "dynsec_admin_username": ADMIN_USERNAME,
            "dynsec_admin_password_path": "private/dynsec-admin-password",
            "dynsec_admin_runtime_use_forbidden": True,
            "broker_transport_ca_separate_from_system_ca": True,
            "secret_values_included": False,
            "production_service_start": False,
            "network_operation": False,
            "board_access": False,
        }
        _write_private(root / "manifest.json", _canonical_json(manifest) + b"\n")
        return verify_fresh_broker_materials(root)
    except Exception:
        if created:
            shutil.rmtree(root, ignore_errors=True)
        raise


def verify_fresh_broker_materials(
    directory: str | Path,
) -> FreshBrokerBootstrapReport:
    requested = Path(directory).expanduser()
    if _contains_symlink(requested):
        raise FreshBrokerBootstrapError("root_unsafe")
    root = requested.resolve()
    if not root.is_dir() or root.stat().st_mode & 0o777 != 0o700:
        raise FreshBrokerBootstrapError("root_unsafe")

    top_level = {path.name for path in root.iterdir()}
    if top_level != {"tls", "private", "service-credentials", "manifest.json"}:
        raise FreshBrokerBootstrapError("top_level_inventory_invalid")
    for name in ("tls", "private", "service-credentials"):
        child = root / name
        if child.is_symlink() or not child.is_dir() or child.stat().st_mode & 0o777 != 0o700:
            raise FreshBrokerBootstrapError("private_directory_invalid")

    admin = root / "private" / "dynsec-admin-password"
    if (
        not admin.is_file()
        or admin.is_symlink()
        or admin.stat().st_mode & 0o777 != 0o600
        or not admin.read_text(encoding="utf-8").strip()
    ):
        raise FreshBrokerBootstrapError("dynsec_admin_secret_invalid")

    service_manifest = verify_clean_service_credential_bundle(root / "service-credentials")
    manifest_path = root / "manifest.json"
    if (
        not manifest_path.is_file()
        or manifest_path.is_symlink()
        or manifest_path.stat().st_mode & 0o777 != 0o600
    ):
        raise FreshBrokerBootstrapError("manifest_invalid")
    try:
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError) as error:
        raise FreshBrokerBootstrapError("manifest_invalid") from error
    if (
        not isinstance(manifest, dict)
        or manifest.get("schema") != SCHEMA
        or manifest.get("service_count") != 3
        or manifest.get("service_names") != list(SERVICE_NAMES)
        or manifest.get("node_credential_count") != 0
        or manifest.get("node_precreation_forbidden") is not True
        or manifest.get("dynsec_admin_runtime_use_forbidden") is not True
        or manifest.get("broker_transport_ca_separate_from_system_ca") is not True
        or manifest.get("secret_values_included") is not False
        or manifest.get("production_service_start") is not False
        or manifest.get("network_operation") is not False
        or manifest.get("board_access") is not False
        or service_manifest.get("system_id") != manifest.get("system_id")
    ):
        raise FreshBrokerBootstrapError("manifest_contract_invalid")

    server_name = manifest.get("server_name")
    if not isinstance(server_name, str) or not server_name:
        raise FreshBrokerBootstrapError("server_name_invalid")
    tls_report = _verify_tls(root, server_name=server_name)
    if (
        manifest.get("ca_sha256") != tls_report["ca_sha256"]
        or manifest.get("server_sha256") != tls_report["server_sha256"]
        or manifest.get("registration_sha256")
        != tls_report["registration_sha256"]
        or manifest.get("san_dns") != list(tls_report["san_dns"])
        or manifest.get("san_ip") != list(tls_report["san_ip"])
    ):
        raise FreshBrokerBootstrapError("tls_manifest_binding_invalid")

    return FreshBrokerBootstrapReport(
        schema=SCHEMA,
        system_id=str(manifest["system_id"]),
        server_name=server_name,
        san_dns=tuple(tls_report["san_dns"]),
        san_ip=tuple(tls_report["san_ip"]),
        ca_sha256=str(tls_report["ca_sha256"]),
        server_sha256=str(tls_report["server_sha256"]),
        service_count=3,
        node_credential_count=0,
        dynsec_admin_secret_created=True,
        broker_transport_ca_separate_from_system_ca=True,
        secret_values_included=False,
        production_service_start=False,
        network_operation=False,
        board_access=False,
    )


def _service_materials(
    credential_root: Path,
    *,
    system_id: str,
) -> tuple[dict[str, ServiceIdentityPlan], dict[str, ServiceCredentials]]:
    manifest = verify_clean_service_credential_bundle(credential_root)
    if manifest.get("system_id") != system_id:
        raise FreshBrokerBootstrapError("service_system_id_mismatch")
    plans: dict[str, ServiceIdentityPlan] = {}
    credentials: dict[str, ServiceCredentials] = {}
    for service in SERVICE_NAMES:
        plan = build_service_identity_plan(
            system_id=system_id,
            service=service,  # type: ignore[arg-type]
            generation=1,
        )
        identity_path = credential_root / service / "identity.json"
        try:
            identity = json.loads(identity_path.read_text(encoding="utf-8"))
        except (OSError, UnicodeError, json.JSONDecodeError) as error:
            raise FreshBrokerBootstrapError("service_identity_invalid") from error
        if (
            not isinstance(identity, dict)
            or identity.get("service") != service
            or identity.get("system_id") != system_id
            or identity.get("generation") != 1
            or identity.get("username") != plan.username
            or identity.get("client_id") != plan.client_id
            or identity.get("role_name") != plan.role_name
        ):
            raise FreshBrokerBootstrapError("service_identity_binding_invalid")
        password = (credential_root / service / "password").read_text(
            encoding="utf-8"
        ).rstrip("\r\n")
        if not password:
            raise FreshBrokerBootstrapError("service_password_missing")
        plans[service] = plan
        credentials[service] = ServiceCredentials(
            username=plan.username,
            client_id=plan.client_id,
            generation=plan.generation,
            password=password,
        )
    return plans, credentials


def provision_fresh_service_identities(
    transport: DynsecTransport,
    credential_root: str | Path,
    *,
    system_id: str,
) -> dict[str, object]:
    plans, credentials = _service_materials(
        Path(credential_root).expanduser().resolve(),
        system_id=system_id,
    )
    provisioner = DynsecProvisioner(transport)
    provisioner.apply_baseline(plans["manager"])
    for service in SERVICE_NAMES:
        provisioner.provision(plans[service], credentials[service])
    return {
        "schema": "gh.n3w.t1-fresh-dynsec-service-bootstrap/1",
        "system_id": system_id,
        "service_count": 3,
        "service_usernames": [plans[name].username for name in SERVICE_NAMES],
        "service_client_ids": [plans[name].client_id for name in SERVICE_NAMES],
        "service_roles": [plans[name].role_name for name in SERVICE_NAMES],
        "node_credential_count": 0,
        "default_acl_applied": True,
        "secret_values_included": False,
        "production_service_start": False,
        "board_access": False,
    }


def audit_fresh_dynsec_document(
    path: str | Path,
    *,
    system_id: str,
) -> dict[str, object]:
    source = Path(path).expanduser()
    if (
        not source.is_file()
        or source.is_symlink()
        or source.stat().st_mode & 0o777 != 0o600
    ):
        raise FreshBrokerBootstrapError("dynsec_document_unsafe")
    try:
        document = json.loads(source.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError) as error:
        raise FreshBrokerBootstrapError("dynsec_document_invalid") from error
    if not isinstance(document, dict):
        raise FreshBrokerBootstrapError("dynsec_document_invalid")

    defaults = document.get("defaultACLAccess")
    expected_defaults = {
        "publishClientSend": False,
        "publishClientReceive": False,
        "subscribe": False,
        "unsubscribe": True,
    }
    if defaults != expected_defaults:
        raise FreshBrokerBootstrapError("dynsec_default_acl_invalid")

    clients = document.get("clients")
    roles = document.get("roles")
    if not isinstance(clients, list) or not isinstance(roles, list):
        raise FreshBrokerBootstrapError("dynsec_inventory_invalid")
    usernames = {
        item.get("username")
        for item in clients
        if isinstance(item, dict) and isinstance(item.get("username"), str)
    }
    role_names = {
        item.get("rolename")
        for item in roles
        if isinstance(item, dict) and isinstance(item.get("rolename"), str)
    }
    plans = {
        service: build_service_identity_plan(
            system_id=system_id,
            service=service,  # type: ignore[arg-type]
            generation=1,
        )
        for service in SERVICE_NAMES
    }
    required_users = {plan.username for plan in plans.values()}
    required_roles = {plan.role_name for plan in plans.values()}
    if ADMIN_USERNAME not in usernames or not required_users <= usernames:
        raise FreshBrokerBootstrapError("dynsec_service_clients_missing")
    if not required_roles <= role_names:
        raise FreshBrokerBootstrapError("dynsec_service_roles_missing")
    if any(
        username.startswith("ghn_")
        for username in usernames
        if isinstance(username, str)
    ):
        raise FreshBrokerBootstrapError("dynsec_node_client_precreated")
    if any(
        role.startswith(f"gh-node-{system_id}-")
        for role in role_names
        if isinstance(role, str)
    ):
        raise FreshBrokerBootstrapError("dynsec_node_role_precreated")
    if any(
        username.startswith("ghg_")
        for username in usernames
        if isinstance(username, str)
    ):
        raise FreshBrokerBootstrapError("dynsec_gateway_client_precreated")
    if any(
        role.startswith(f"gh-gateway-{system_id}-")
        for role in role_names
        if isinstance(role, str)
    ):
        raise FreshBrokerBootstrapError("dynsec_gateway_role_precreated")

    return {
        "schema": "gh.n3w.t1-fresh-dynsec-audit/1",
        "status": "PASS",
        "default_acl_exact": True,
        "service_client_count": 3,
        "service_role_count": 3,
        "node_client_count": 0,
        "node_role_count": 0,
        "gateway_client_count": 0,
        "gateway_role_count": 0,
        "admin_runtime_use_forbidden": True,
        "secret_values_included": False,
    }


OTA_ROLE_DIFF_SCHEMA = "gh.n3w.t1-ota-role-diff/1"
OTA_ROLE_ROLLBACK_SCHEMA = "gh.n3w.t1-ota-role-rollback/1"
OTA_ROLE_DRIFT_SCHEMA = "gh.n3w.t1-ota-role-drift/1"
OTA_ROLE_SERVICES = ("manager", "homeassistant")


class OtaRoleRollbackDriftError(FreshBrokerBootstrapError):
    """Raised when live DynSec roles drifted concurrently and cannot be blindly reverted."""

    def __init__(self, code: str, *, report: dict[str, Any]) -> None:
        super().__init__(code)
        self.code = code
        self.report = report


def _acl_tuple_to_dict(acl: tuple[str, str, bool, int]) -> dict[str, Any]:
    acl_type, topic, allow, priority = acl
    return {
        "acltype": acl_type,
        "topic": topic,
        "allow": allow,
        "priority": priority,
    }


def _parse_acl_entries(value: object) -> set[tuple[str, str, bool, int]]:
    if not isinstance(value, list):
        raise FreshBrokerBootstrapError("ota_role_diff_invalid")
    parsed: set[tuple[str, str, bool, int]] = set()
    for item in value:
        if not isinstance(item, dict) or set(item) != {"acltype", "topic", "allow", "priority"}:
            raise FreshBrokerBootstrapError("ota_role_diff_invalid")
        acl_type = item["acltype"]
        topic = item["topic"]
        allow = item["allow"]
        priority = item["priority"]
        if (
            not isinstance(acl_type, str)
            or not isinstance(topic, str)
            or not isinstance(allow, bool)
            or not isinstance(priority, int)
            or isinstance(priority, bool)
        ):
            raise FreshBrokerBootstrapError("ota_role_diff_invalid")
        entry = (acl_type, topic, allow, priority)
        if entry in parsed:
            raise FreshBrokerBootstrapError("ota_role_diff_invalid")
        parsed.add(entry)
    return parsed


def _read_ota_role_acls(
    transport: DynsecTransport,
    provisioner: DynsecProvisioner,
    plan: ServiceIdentityPlan,
) -> set[tuple[str, str, bool, int]]:
    response = transport.execute(({"command": "getRole", "rolename": plan.role_name},))[0]
    role = provisioner._detail(response, nested_key="role")
    if role.get("rolename") != plan.role_name:
        raise FreshBrokerBootstrapError("ota_role_binding_invalid")
    return set(provisioner._acl_bindings(role.get("acls")))


def _validate_ota_role_diff(
    role_diff: dict[str, Any],
    *,
    system_id: str,
) -> dict[
    str,
    tuple[
        ServiceIdentityPlan,
        set[tuple[str, str, bool, int]],
        set[tuple[str, str, bool, int]],
        set[tuple[str, str, bool, int]],
    ],
]:
    from greenhouse_manager.runtime.service_identity_plan import ota_service_acls

    if (
        not isinstance(role_diff, dict)
        or role_diff.get("schema") != OTA_ROLE_DIFF_SCHEMA
        or role_diff.get("system_id") != system_id
        or role_diff.get("secret_values_included") is not False
    ):
        raise FreshBrokerBootstrapError("ota_role_diff_invalid")
    roles = role_diff.get("roles")
    if not isinstance(roles, dict) or set(roles) != set(OTA_ROLE_SERVICES):
        raise FreshBrokerBootstrapError("ota_role_diff_invalid")
    validated: dict[
        str,
        tuple[
            ServiceIdentityPlan,
            set[tuple[str, str, bool, int]],
            set[tuple[str, str, bool, int]],
            set[tuple[str, str, bool, int]],
        ],
    ] = {}
    for service in OTA_ROLE_SERVICES:
        plan = build_service_identity_plan(system_id=system_id, service=service, generation=1)
        entry = roles[service]
        if not isinstance(entry, dict) or entry.get("rolename") != plan.role_name:
            raise FreshBrokerBootstrapError("ota_role_diff_invalid")
        original = _parse_acl_entries(entry.get("original_acls"))
        existing_ota = _parse_acl_entries(entry.get("existing_ota_acls"))
        added = _parse_acl_entries(entry.get("added_acls"))
        expected_after = _parse_acl_entries(entry.get("expected_after_acls"))
        allowed_ota = {
            (a.acl_type, a.topic, a.allow, a.priority)
            for a in ota_service_acls(system_id, service)
        }
        if (
            not added <= allowed_ota
            or not original.isdisjoint(added)
            or existing_ota != (original & allowed_ota)
            or expected_after != (original | added)
        ):
            raise FreshBrokerBootstrapError("ota_role_diff_invalid")
        validated[service] = (plan, original, added, expected_after)
    return validated


def plan_ota_role_sync(
    transport: DynsecTransport,
    *,
    system_id: str,
) -> dict[str, Any]:
    """Read back both service roles before mutation and compute the exact non-secret OTA diff."""
    from greenhouse_manager.runtime.service_identity_plan import ota_service_acls

    provisioner = DynsecProvisioner(transport)
    roles: dict[str, dict[str, Any]] = {}
    for service in OTA_ROLE_SERVICES:
        plan = build_service_identity_plan(system_id=system_id, service=service, generation=1)
        if not provisioner.inspect_plan(plan).client_matches:
            raise FreshBrokerBootstrapError("ota_role_client_invalid")
        original = _read_ota_role_acls(transport, provisioner, plan)
        needed = {
            (a.acl_type, a.topic, a.allow, a.priority)
            for a in ota_service_acls(system_id, service)
        }
        if any(
            (k, t) == (kind, topic) and (k, t, allow, priority) not in needed
            for k, t, allow, priority in original
            for kind, topic, _, _ in needed
        ):
            raise FreshBrokerBootstrapError("ota_role_conflict")
        added = needed - original
        existing_ota = original & needed
        expected_after = original | needed
        roles[service] = {
            "rolename": plan.role_name,
            "original_acls": [_acl_tuple_to_dict(a) for a in sorted(original)],
            "existing_ota_acls": [_acl_tuple_to_dict(a) for a in sorted(existing_ota)],
            "added_acls": [_acl_tuple_to_dict(a) for a in sorted(added)],
            "expected_after_acls": [_acl_tuple_to_dict(a) for a in sorted(expected_after)],
        }
    return {
        "schema": OTA_ROLE_DIFF_SCHEMA,
        "system_id": system_id,
        "secret_values_included": False,
        "roles": roles,
    }


def synchronize_ota_roles(
    transport: DynsecTransport,
    *,
    system_id: str,
    expected_diff: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Idempotently ensure exact OTA ACLs on manager/homeassistant roles with readback and rollback."""
    provisioner = DynsecProvisioner(transport)
    diff = plan_ota_role_sync(transport, system_id=system_id)
    validated = _validate_ota_role_diff(diff, system_id=system_id)

    if expected_diff is not None:
        expected_validated = _validate_ota_role_diff(expected_diff, system_id=system_id)
        drifted_roles: dict[str, dict[str, Any]] = {}
        for service in OTA_ROLE_SERVICES:
            plan, live_original, _live_added, _live_after = validated[service]
            _, exp_original, exp_added, _exp_after = expected_validated[service]
            if live_original != exp_original:
                drifted_roles[service] = {
                    "rolename": plan.role_name,
                    "missing_original": [_acl_tuple_to_dict(a) for a in sorted(exp_original - live_original)],
                    "unexpected_extra": [_acl_tuple_to_dict(a) for a in sorted(live_original - exp_original)],
                    "unrecovered_added": [_acl_tuple_to_dict(a) for a in sorted(live_original & exp_added)],
                }
        if drifted_roles:
            raise OtaRoleRollbackDriftError(
                "ota_role_external_drift",
                report={
                    "schema": OTA_ROLE_DRIFT_SCHEMA,
                    "system_id": system_id,
                    "secret_values_included": False,
                    "roles": drifted_roles,
                },
            )

    changes: list[tuple[str, ServiceIdentityPlan, dict[str, Any]]] = []
    for service in OTA_ROLE_SERVICES:
        plan, _original, added, _expected_after = validated[service]
        for kind, topic, allow, priority in sorted(added):
            changes.append(
                (
                    service,
                    plan,
                    {
                        "rolename": plan.role_name,
                        "acltype": kind,
                        "topic": topic,
                        "allow": allow,
                        "priority": priority,
                    },
                )
            )

    attempted: list[tuple[str, ServiceIdentityPlan, dict[str, Any]]] = []
    try:
        for service, plan, item in changes:
            attempted.append((service, plan, item))
            transport.execute(({"command": "addRoleACL", **item},))
        for plan, _original, _added, expected_after in validated.values():
            if _read_ota_role_acls(transport, provisioner, plan) != expected_after:
                raise FreshBrokerBootstrapError("ota_role_readback_failed")
    except BaseException:
        attempted_by_service: dict[str, set[tuple[str, str, bool, int]]] = {
            service: set() for service in OTA_ROLE_SERVICES
        }
        for service, _plan, item in attempted:
            attempted_by_service[service].add(
                (item["acltype"], item["topic"], item["allow"], item["priority"])
            )
        drifted_roles = {}
        live_by_service: dict[str, set[tuple[str, str, bool, int]]] = {}
        for service in OTA_ROLE_SERVICES:
            plan, original, _added, _expected_after = validated[service]
            current = _read_ota_role_acls(transport, provisioner, plan)
            live_by_service[service] = current
            allowed_envelope = original | attempted_by_service[service]
            missing_original = original - current
            unexpected_extra = current - allowed_envelope
            if missing_original or unexpected_extra:
                drifted_roles[service] = {
                    "rolename": plan.role_name,
                    "missing_original": [_acl_tuple_to_dict(a) for a in sorted(missing_original)],
                    "unexpected_extra": [_acl_tuple_to_dict(a) for a in sorted(unexpected_extra)],
                    "unrecovered_added": [
                        _acl_tuple_to_dict(a)
                        for a in sorted(current & attempted_by_service[service])
                    ],
                }
        if drifted_roles:
            raise OtaRoleRollbackDriftError(
                "ota_role_external_drift",
                report={
                    "schema": OTA_ROLE_DRIFT_SCHEMA,
                    "system_id": system_id,
                    "secret_values_included": False,
                    "roles": drifted_roles,
                },
            ) from None
        for service, plan, item in reversed(attempted):
            entry = (item["acltype"], item["topic"], item["allow"], item["priority"])
            if entry in live_by_service[service]:
                transport.execute(
                    (
                        {
                            "command": "removeRoleACL",
                            "rolename": plan.role_name,
                            "acltype": item["acltype"],
                            "topic": item["topic"],
                        },
                    )
                )
                live_by_service[service].discard(entry)
        for plan, original, _added, _expected_after in validated.values():
            if _read_ota_role_acls(transport, provisioner, plan) != original:
                raise FreshBrokerBootstrapError("ota_role_rollback_unverified") from None
        raise
    return diff


def rollback_ota_roles(
    transport: DynsecTransport,
    *,
    system_id: str,
    role_diff: dict[str, Any],
    allow_partial_applied: bool = False,
) -> dict[str, Any]:
    """Safely revert only provably added OTA ACLs after verifying no concurrent external drift."""
    provisioner = DynsecProvisioner(transport)
    validated = _validate_ota_role_diff(role_diff, system_id=system_id)

    drifted_roles: dict[str, dict[str, Any]] = {}
    to_remove: dict[str, list[tuple[str, str, bool, int]]] = {}
    for service in OTA_ROLE_SERVICES:
        plan, original, added, expected_after = validated[service]
        client_matches = provisioner.inspect_plan(plan).client_matches
        current = _read_ota_role_acls(transport, provisioner, plan)
        missing_original = sorted(original - current)
        unexpected_extra = sorted(current - expected_after)
        missing_added = sorted(added - current) if not allow_partial_applied else []
        unrecovered_added = sorted(current & added)
        if not client_matches or missing_original or unexpected_extra or missing_added:
            drifted_roles[service] = {
                "rolename": plan.role_name,
                "client_matches": client_matches,
                "missing_original": [_acl_tuple_to_dict(a) for a in missing_original],
                "unexpected_extra": [_acl_tuple_to_dict(a) for a in unexpected_extra],
                "missing_added": [_acl_tuple_to_dict(a) for a in missing_added],
                "unrecovered_added": [_acl_tuple_to_dict(a) for a in unrecovered_added],
            }
        to_remove[service] = unrecovered_added

    if drifted_roles:
        raise OtaRoleRollbackDriftError(
            "ota_role_external_drift",
            report={
                "schema": OTA_ROLE_DRIFT_SCHEMA,
                "system_id": system_id,
                "secret_values_included": False,
                "roles": drifted_roles,
            },
        )

    for service in OTA_ROLE_SERVICES:
        plan, _original, _added, _expected_after = validated[service]
        for acl_type, topic, _allow, _priority in to_remove[service]:
            transport.execute(
                (
                    {
                        "command": "removeRoleACL",
                        "rolename": plan.role_name,
                        "acltype": acl_type,
                        "topic": topic,
                    },
                )
            )

    for service in OTA_ROLE_SERVICES:
        plan, original, _added, _expected_after = validated[service]
        if _read_ota_role_acls(transport, provisioner, plan) != original:
            raise FreshBrokerBootstrapError("ota_role_rollback_unverified")

    return {
        "schema": OTA_ROLE_ROLLBACK_SCHEMA,
        "system_id": system_id,
        "restored": True,
        "removed_counts": {service: len(to_remove[service]) for service in OTA_ROLE_SERVICES},
        "secret_values_included": False,
    }


def _run_with_factory_dynsec(
    operation: Callable[[DynsecTransport], dict[str, Any]],
    *,
    broker_host: str | None = None,
    broker_port: int = 8883,
) -> dict[str, Any]:
    import os
    import threading

    import paho.mqtt.client as mqtt

    from greenhouse_manager.runtime.dynsec_api import PahoDynsecTransport

    host = broker_host or os.environ.get("GH_BROKER_TLS_HOST") or "armbian"
    ready = threading.Event()
    client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, protocol=mqtt.MQTTv5)
    client.tls_set(ca_certs="/run/ca.pem")
    client.username_pw_set(ADMIN_USERNAME, Path("/run/admin").read_text().rstrip("\r\n"))
    transport = PahoDynsecTransport(client)
    client.on_message = transport.on_message
    client.on_connect = lambda c, u, flags, rc, props: ready.set() if rc == 0 else None

    client.connect(host, broker_port)
    client.loop_start()
    try:
        if not ready.wait(10):
            raise FreshBrokerBootstrapError("ota_role_connection_failed")
        return operation(transport)
    finally:
        client.disconnect()
        client.loop_stop()


def plan_factory_roles(
    system_id: str,
    *,
    broker_host: str | None = None,
    broker_port: int = 8883,
) -> dict[str, Any]:
    """Read-only one-shot helper that returns the non-secret OTA role diff before mutation."""
    return _run_with_factory_dynsec(
        lambda transport: plan_ota_role_sync(transport, system_id=system_id),
        broker_host=broker_host,
        broker_port=broker_port,
    )


def sync_factory_roles(
    system_id: str,
    *,
    broker_host: str | None = None,
    broker_port: int = 8883,
    expected_diff: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """One-shot delivery helper. Only the installer supplies the local admin socket inputs."""
    return _run_with_factory_dynsec(
        lambda transport: synchronize_ota_roles(
            transport,
            system_id=system_id,
            expected_diff=expected_diff,
        ),
        broker_host=broker_host,
        broker_port=broker_port,
    )


def rollback_factory_roles(
    system_id: str,
    role_diff: dict[str, Any],
    *,
    allow_partial_applied: bool = False,
    broker_host: str | None = None,
    broker_port: int = 8883,
) -> dict[str, Any]:
    """One-shot rollback helper that reverts only provably added OTA ACLs with drift checks."""
    return _run_with_factory_dynsec(
        lambda transport: rollback_ota_roles(
            transport,
            system_id=system_id,
            role_diff=role_diff,
            allow_partial_applied=allow_partial_applied,
        ),
        broker_host=broker_host,
        broker_port=broker_port,
    )
