from __future__ import annotations

import argparse
import json
import os
import sys
import threading
from collections.abc import Sequence
from dataclasses import asdict
from pathlib import Path
from typing import Protocol, TextIO

import paho.mqtt.client as mqtt

from ..runtime.credential_lifecycle import CredentialLifecycleStore, CredentialState
from ..runtime.dynsec_api import DynsecProvisioner, PahoDynsecTransport
from ..runtime.dynsec_plan import (
    build_gateway_provisioning_plan,
    build_node_provisioning_plan,
)
from ..runtime.n3l_store import N3lSqliteStore
from ..runtime.registration import (
    RegistrationRegistry,
    RetirementJob,
    RetirementState,
)

DEFAULT_DB_PATH = "/var/lib/greenhouse-manager/registration.sqlite3"
FEEDBACK_RETIRED = "设备已停用"
FEEDBACK_RETIRED_UI_PENDING = "设备已停用，界面清理待确认"
FEEDBACK_INCOMPLETE = "停用尚未完成"


class CredentialRevoker(Protocol):
    def revoke(self, job: RetirementJob, generation: int) -> None: ...


def _read_secret(path_text: str) -> str:
    path = Path(path_text).expanduser()
    if not path.is_absolute() or path.is_symlink() or not path.is_file():
        raise ValueError("provisioning password file must be a regular absolute path")
    if path.stat().st_mode & 0o077:
        raise ValueError(
            "provisioning password file must not be accessible by group or other"
        )
    value = path.read_text(encoding="utf-8").rstrip("\r\n")
    if not value or "\n" in value or "\r" in value or "\x00" in value:
        raise ValueError(
            "provisioning password file must contain one non-empty secret"
        )
    return value


class PahoCredentialRevoker:
    def __init__(
        self,
        *,
        host: str,
        port: int,
        username: str,
        password: str,
        client_id: str,
        tls: bool,
        ca_file: str | None,
        timeout_s: float = 10.0,
    ) -> None:
        self.host = host
        self.port = port
        self.username = username
        self.password = password
        self.client_id = client_id
        self.tls = tls
        self.ca_file = ca_file
        self.timeout_s = timeout_s

    def _deprovision_plan(self, plan: object) -> None:
        connected = threading.Event()
        connection_error: list[str] = []
        client = mqtt.Client(
            callback_api_version=mqtt.CallbackAPIVersion.VERSION2,
            client_id=self.client_id,
            protocol=mqtt.MQTTv5,
        )
        client.username_pw_set(self.username, self.password)
        if self.tls:
            client.tls_set(ca_certs=self.ca_file)
        transport = PahoDynsecTransport(client, timeout_s=self.timeout_s)

        def on_connect(
            _client: mqtt.Client,
            _userdata: object,
            _flags: mqtt.ConnectFlags,
            reason_code: mqtt.ReasonCode,
            _properties: mqtt.Properties | None,
        ) -> None:
            if reason_code.is_failure:
                connection_error.append(str(reason_code))
            connected.set()

        client.on_connect = on_connect
        client.on_message = transport.on_message
        client.reconnect_delay_set(min_delay=1, max_delay=5)
        try:
            client.connect(self.host, self.port, keepalive=30)
            client.loop_start()
            if not connected.wait(self.timeout_s):
                raise RuntimeError("provisioning MQTT connection timed out")
            if connection_error:
                raise RuntimeError("provisioning MQTT connection was rejected")
            DynsecProvisioner(transport).deprovision(plan)  # type: ignore[arg-type]
        finally:
            client.disconnect()
            client.loop_stop()

    def revoke(self, job: RetirementJob, generation: int) -> None:
        plan = build_node_provisioning_plan(
            system_id=job.system_id,
            node_id=job.node_id,
            generation=generation,
        )
        self._deprovision_plan(plan)

    def revoke_gateway(
        self, job: RetirementJob, gateway_id: str, generation: int = 1
    ) -> None:
        plan = build_gateway_provisioning_plan(
            system_id=job.system_id,
            gateway_id=gateway_id,
            generation=generation,
        )
        self._deprovision_plan(plan)


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Retire greenhouse nodes through the durable C-07 outbox"
    )
    parser.add_argument(
        "--db",
        default=os.getenv("GH_PAIRING_DB_PATH", DEFAULT_DB_PATH),
        help="registration SQLite path",
    )
    parser.add_argument(
        "--n3l-state-db",
        default=os.getenv("GREENHOUSE_N3L_STATE_DB_PATH") or None,
        help="optional N3-L state SQLite path for linked LoRa node/gateway cleanup",
    )
    parser.add_argument(
        "--ha-ui-cleanup-verified",
        action="store_true",
        default=False,
        help="explicit read-only confirmation that HA UI entities were verified removed",
    )
    subparsers = parser.add_subparsers(dest="command", required=True)

    retire = subparsers.add_parser(
        "retire",
        help="atomically retire a registration and queue external cleanup",
    )
    retire.add_argument("hardware_id")
    retire.add_argument("--system-id", default=os.getenv("GH_SYSTEM_ID", "dev"))
    retire.add_argument("--reason", default="operator_retired")
    retire.add_argument(
        "--defer-credential-revocation",
        action="store_true",
        help="queue only; node_id remains non-reusable until revocation succeeds",
    )

    list_cmd = subparsers.add_parser("list", help="list retirement outbox records")

    status = subparsers.add_parser("status", help="show one retirement record")
    status.add_argument("retirement_id", type=int)

    revoke = subparsers.add_parser(
        "revoke-credentials",
        help="delete the node Dynamic Security client/role and release metadata",
    )
    revoke.add_argument("retirement_id", type=int)
    revoke.add_argument("--mqtt-host", default=os.getenv("GH_MQTT_HOST", "mosquitto"))
    revoke.add_argument(
        "--mqtt-port",
        type=int,
        default=int(os.getenv("GH_MQTT_PORT", "1883")),
    )
    revoke.add_argument("--username", default=os.getenv("GH_PROVISIONING_MQTT_USERNAME"))
    revoke.add_argument(
        "--password-file",
        default=os.getenv("GH_PROVISIONING_MQTT_PASSWORD_FILE"),
    )
    revoke.add_argument(
        "--client-id",
        default=os.getenv("GH_PROVISIONING_MQTT_CLIENT_ID"),
    )
    revoke.add_argument(
        "--tls",
        action=argparse.BooleanOptionalAction,
        default=os.getenv("GH_MQTT_TLS", "").lower() in {"1", "true", "yes", "on"},
    )
    revoke.add_argument("--ca-file", default=os.getenv("GH_MQTT_CA_FILE"))

    isolated = subparsers.add_parser(
        "confirm-isolated",
        help="record externally verified revocation and private ingress isolation",
    )
    isolated.add_argument("retirement_id", type=int)
    isolated.add_argument("--evidence", required=True)
    isolated.add_argument(
        "--credentials-revoked-externally",
        action="store_true",
        required=True,
    )
    isolated.add_argument(
        "--private-ingress-disabled",
        action="store_true",
        required=True,
    )
    for subparser in (retire, list_cmd, status, revoke, isolated):
        subparser.add_argument(
            "--ha-ui-cleanup-verified",
            action="store_true",
            default=argparse.SUPPRESS,
            help="explicit read-only confirmation that HA UI entities were verified removed",
        )
    return parser


def classify_retirement_feedback(
    job: RetirementJob,
    *,
    ha_ui_cleanup_verified: bool | None = None,
) -> dict[str, object]:
    """Classify retirement confirmation separately from HA UI entity cleanup.

    Broker empty-payload ACKs, zero retained messages, or reconnects never
    auto-promote to ``FEEDBACK_RETIRED`` without explicit read-only HA UI
    verification (``ha_ui_cleanup_verified=True``).
    """
    retirement_confirmed = (
        job.credentials_revoked
        and job.runtime_cleanup_complete
        and job.state is RetirementState.COMPLETED
    )
    if not retirement_confirmed:
        return {
            "display_message": FEEDBACK_INCOMPLETE,
            "retirement_confirmed": False,
            "ui_cleanup_status": "not_applicable",
        }
    if ha_ui_cleanup_verified is True:
        return {
            "display_message": FEEDBACK_RETIRED,
            "retirement_confirmed": True,
            "ui_cleanup_status": "verified",
        }
    return {
        "display_message": FEEDBACK_RETIRED_UI_PENDING,
        "retirement_confirmed": True,
        "ui_cleanup_status": "pending_confirmation",
    }


def _job_document(
    job: RetirementJob,
    *,
    ha_ui_cleanup_verified: bool | None = None,
) -> dict[str, object]:
    document = asdict(job)
    for key in ("created_at", "updated_at", "completed_at"):
        value = document[key]
        document[key] = (
            value.isoformat(timespec="milliseconds").replace("+00:00", "Z")
            if value is not None
            else None
        )
    document.update(
        classify_retirement_feedback(
            job,
            ha_ui_cleanup_verified=ha_ui_cleanup_verified,
        )
    )
    return document


def _write(output: TextIO, document: object) -> None:
    json.dump(
        document,
        output,
        ensure_ascii=False,
        separators=(",", ":"),
        default=str,
    )
    output.write("\n")


def _build_revoker(args: argparse.Namespace, system_id: str) -> CredentialRevoker:
    if not args.username:
        raise ValueError("provisioning MQTT username is required")
    if not args.password_file:
        raise ValueError("provisioning MQTT password file is required")
    if args.tls and not args.ca_file:
        raise ValueError("MQTT CA file is required when TLS is enabled")
    client_id = args.client_id or f"gh-provisioning-{system_id}"
    return PahoCredentialRevoker(
        host=args.mqtt_host,
        port=args.mqtt_port,
        username=args.username,
        password=_read_secret(args.password_file),
        client_id=client_id,
        tls=args.tls,
        ca_file=args.ca_file,
    )


def _cleanup_n3l_state(
    n3l_state_db: str | None,
    *,
    system_id: str,
    node_id: str,
    lora_gateway_id: str | None,
) -> None:
    if not n3l_state_db:
        return
    db_path = Path(n3l_state_db).expanduser()
    if not db_path.exists():
        return
    store = N3lSqliteStore(db_path)
    try:
        store.retire_node(system_id, node_id)
        if lora_gateway_id is not None:
            store.retire_gateway(system_id, lora_gateway_id)
    finally:
        store.close()


def _revoke_job(
    database: Path,
    registry: RegistrationRegistry,
    job: RetirementJob,
    revoker: CredentialRevoker,
    *,
    n3l_state_db: str | None = None,
) -> RetirementJob:
    lora_gateway_id: str | None = None
    try:
        reg_record = registry.get(job.hardware_id)
        lora_gateway_id = reg_record.lora_gateway_id
    except KeyError:
        lora_gateway_id = None

    try:
        with CredentialLifecycleStore(database) as lifecycle_store:
            lifecycle = lifecycle_store.get(job.hardware_id)
            lifecycle_node_id = lifecycle.node_id or lifecycle.last_node_id
            if lifecycle_node_id != job.node_id:
                raise ValueError(
                    "credential lifecycle node_id does not match retirement job"
                )
            if lifecycle.state is not CredentialState.REVOKED:
                revoker.revoke(job, lifecycle.active_generation)
                if lora_gateway_id is not None:
                    revoke_gw = getattr(revoker, "revoke_gateway", None)
                    if callable(revoke_gw):
                        revoke_gw(job, lora_gateway_id, 1)
                lifecycle_store.revoke(job.hardware_id, reason="node_retired")
        _cleanup_n3l_state(
            n3l_state_db,
            system_id=job.system_id,
            node_id=job.node_id,
            lora_gateway_id=lora_gateway_id,
        )
    except Exception as error:
        registry.record_retirement_failure(
            job.retirement_id,
            f"credential_revocation_failed:{type(error).__name__}",
        )
        raise
    return registry.mark_credentials_revoked(
        job.retirement_id,
        evidence="dynsec_client_role_deleted",
    )


def main(
    argv: Sequence[str] | None = None,
    *,
    stdout: TextIO | None = None,
    stderr: TextIO | None = None,
    credential_revoker: CredentialRevoker | None = None,
    ha_ui_cleanup_verified: bool | None = None,
) -> int:
    output = stdout or sys.stdout
    error_output = stderr or sys.stderr
    args = _parser().parse_args(argv)
    ui_verified: bool | None = (
        ha_ui_cleanup_verified
        if ha_ui_cleanup_verified is not None
        else (True if args.ha_ui_cleanup_verified else None)
    )
    database = Path(args.db)
    if not database.exists():
        print(f"Registration database does not exist: {database}", file=error_output)
        return 2

    try:
        with RegistrationRegistry(database) as registry:
            if args.command == "retire":
                job = registry.retire(
                    args.hardware_id,
                    system_id=args.system_id,
                    reason=args.reason,
                )
                reg_record = registry.get(args.hardware_id)
                _cleanup_n3l_state(
                    args.n3l_state_db,
                    system_id=job.system_id,
                    node_id=job.node_id,
                    lora_gateway_id=reg_record.lora_gateway_id,
                )
                if not args.defer_credential_revocation:
                    revoker = credential_revoker
                    if revoker is None:
                        revoke_args = argparse.Namespace(
                            mqtt_host=os.getenv("GH_MQTT_HOST", "mosquitto"),
                            mqtt_port=int(os.getenv("GH_MQTT_PORT", "1883")),
                            username=os.getenv("GH_PROVISIONING_MQTT_USERNAME"),
                            password_file=os.getenv(
                                "GH_PROVISIONING_MQTT_PASSWORD_FILE"
                            ),
                            client_id=os.getenv("GH_PROVISIONING_MQTT_CLIENT_ID"),
                            tls=os.getenv("GH_MQTT_TLS", "").lower()
                            in {"1", "true", "yes", "on"},
                            ca_file=os.getenv("GH_MQTT_CA_FILE"),
                        )
                        revoker = _build_revoker(revoke_args, job.system_id)
                    job = _revoke_job(
                        database,
                        registry,
                        job,
                        revoker,
                        n3l_state_db=args.n3l_state_db,
                    )
                _write(output, _job_document(job, ha_ui_cleanup_verified=ui_verified))
            elif args.command == "list":
                _write(
                    output,
                    [
                        _job_document(job, ha_ui_cleanup_verified=ui_verified)
                        for job in registry.list_retirement_jobs()
                    ],
                )
            elif args.command == "status":
                _write(
                    output,
                    _job_document(
                        registry.get_retirement_job(args.retirement_id),
                        ha_ui_cleanup_verified=ui_verified,
                    ),
                )
            elif args.command == "revoke-credentials":
                job = registry.get_retirement_job(args.retirement_id)
                revoker = credential_revoker or _build_revoker(args, job.system_id)
                job = _revoke_job(
                    database,
                    registry,
                    job,
                    revoker,
                    n3l_state_db=args.n3l_state_db,
                )
                _write(output, _job_document(job, ha_ui_cleanup_verified=ui_verified))
            elif args.command == "confirm-isolated":
                evidence = f"external_revocation_and_private_ingress:{args.evidence}"
                job = registry.mark_credentials_revoked(
                    args.retirement_id,
                    evidence=evidence,
                )
                _write(output, _job_document(job, ha_ui_cleanup_verified=ui_verified))
    except (KeyError, RuntimeError, ValueError) as error:
        print(f"Node retirement command failed: {error}", file=error_output)
        return 3
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
