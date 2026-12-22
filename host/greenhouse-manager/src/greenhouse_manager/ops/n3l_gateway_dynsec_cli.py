from __future__ import annotations

import argparse
import json
import os
import sys
import tempfile
import threading
from collections.abc import Callable, Iterator, Sequence
from contextlib import contextmanager
from pathlib import Path
from typing import TextIO

import paho.mqtt.client as mqtt

from ..runtime.dynsec_api import (
    DynsecProvisioner,
    DynsecTransport,
    PahoDynsecTransport,
    set_client_password_command,
)
from ..runtime.dynsec_plan import (
    GatewayCredentials,
    build_gateway_provisioning_plan,
    generate_gateway_credentials,
)


def _read_secret_file(path_text: str) -> str:
    path = Path(path_text).expanduser()
    if not path.is_absolute() or path.is_symlink() or not path.is_file():
        raise ValueError("secret file must be a regular absolute path")
    if path.stat().st_mode & 0o077:
        raise ValueError("secret file must not be accessible by group or other")
    value = path.read_text(encoding="utf-8").rstrip("\r\n")
    if not value or "\n" in value or "\r" in value or "\x00" in value:
        raise ValueError("secret file must contain one non-empty secret")
    return value


def _stage_secret_file(path_text: str, secret: str) -> tuple[Path, Path]:
    target = Path(path_text).expanduser()
    if not target.is_absolute() or target.is_symlink():
        raise ValueError("password output path must be a regular absolute path")
    if target.exists() and target.is_dir():
        raise ValueError("password output path must not be a directory")
    target.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(
        prefix=f".{target.name}.",
        suffix=".tmp",
        dir=str(target.parent),
    )
    tmp_path = Path(tmp_name)
    try:
        os.fchmod(fd, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(f"{secret}\n")
            handle.flush()
            os.fsync(handle.fileno())
    except Exception:
        tmp_path.unlink(missing_ok=True)
        raise
    return tmp_path, target


def _publish_staged_secret(tmp_path: Path, target: Path) -> None:
    os.replace(tmp_path, target)
    os.chmod(target, 0o600)


@contextmanager
def _paho_dynsec_transport(args: argparse.Namespace) -> Iterator[DynsecTransport]:
    if not args.username or not args.password_file or not args.client_id:
        raise ValueError(
            "provisioning MQTT username, password-file, and client-id are required"
        )
    password = _read_secret_file(args.password_file)
    connected = threading.Event()
    connection_error: list[str] = []
    client = mqtt.Client(
        callback_api_version=mqtt.CallbackAPIVersion.VERSION2,
        client_id=args.client_id,
        protocol=mqtt.MQTTv5,
    )
    client.username_pw_set(args.username, password)
    if args.tls:
        client.tls_set(ca_certs=args.ca_file)
    transport = PahoDynsecTransport(client, timeout_s=args.timeout_s)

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
        client.connect(args.mqtt_host, args.mqtt_port, keepalive=30)
        client.loop_start()
        if not connected.wait(args.timeout_s):
            raise RuntimeError("provisioning MQTT connection timed out")
        if connection_error:
            raise RuntimeError("provisioning MQTT connection was rejected")
        yield transport
    finally:
        client.disconnect()
        client.loop_stop()


def _probe_gateway_credentials(
    args: argparse.Namespace,
    credentials: GatewayCredentials,
) -> None:
    connected = threading.Event()
    connection_error: list[str] = []
    client = mqtt.Client(
        callback_api_version=mqtt.CallbackAPIVersion.VERSION2,
        client_id=credentials.client_id,
        protocol=mqtt.MQTTv5,
    )
    client.username_pw_set(credentials.username, credentials.password)
    if args.tls:
        client.tls_set(ca_certs=args.ca_file)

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
    try:
        client.connect(args.mqtt_host, args.mqtt_port, keepalive=30)
        client.loop_start()
        if not connected.wait(args.timeout_s):
            raise RuntimeError("gateway credential verification timed out")
        if connection_error:
            raise RuntimeError("gateway credential verification was rejected")
    finally:
        client.disconnect()
        client.loop_stop()


def _add_mqtt_args(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--mqtt-host", default=os.getenv("GH_MQTT_HOST", "armbian"))
    parser.add_argument(
        "--mqtt-port",
        type=int,
        default=int(os.getenv("GH_MQTT_PORT", "8883")),
    )
    parser.add_argument(
        "--username",
        default=os.getenv("GH_N3W_PROVISIONING_USERNAME"),
    )
    parser.add_argument(
        "--password-file",
        default=os.getenv("GH_N3W_PROVISIONING_PASSWORD_FILE"),
    )
    parser.add_argument(
        "--client-id",
        default=os.getenv("GH_N3W_PROVISIONING_CLIENT_ID"),
    )
    parser.add_argument(
        "--tls",
        action=argparse.BooleanOptionalAction,
        default=os.getenv("GH_MQTT_TLS", "true").lower() in {"1", "true", "yes", "on"},
    )
    parser.add_argument("--ca-file", default=os.getenv("GH_MQTT_CA_FILE"))
    parser.add_argument("--timeout-s", type=float, default=10.0)


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Manage least-privilege Mosquitto Dynamic Security roles for N3-L gateways (gw_n3l_*)"
    )
    subparsers = parser.add_subparsers(dest="command", required=True)

    plan_cmd = subparsers.add_parser(
        "plan",
        help="render sanitized least-privilege DynSec plan for an N3-L gateway",
    )
    plan_cmd.add_argument("--system-id", required=True)
    plan_cmd.add_argument("--gateway-id", required=True)
    plan_cmd.add_argument("--generation", type=int, default=1)

    auth_cmd = subparsers.add_parser(
        "authorize",
        help="provision least-privilege DynSec role and client for an N3-L gateway",
    )
    auth_cmd.add_argument("--system-id", required=True)
    auth_cmd.add_argument("--gateway-id", required=True)
    auth_cmd.add_argument("--generation", type=int, default=1)
    auth_cmd.add_argument("--password-out", required=True)
    _add_mqtt_args(auth_cmd)

    inspect_cmd = subparsers.add_parser(
        "inspect",
        help="inspect live Broker DynSec state against the expected gateway plan",
    )
    inspect_cmd.add_argument("--system-id", required=True)
    inspect_cmd.add_argument("--gateway-id", required=True)
    inspect_cmd.add_argument("--generation", type=int, default=1)
    _add_mqtt_args(inspect_cmd)

    renew_cmd = subparsers.add_parser(
        "renew",
        help="rotate an N3-L gateway DynSec password with verification and rollback",
    )
    renew_cmd.add_argument("--system-id", required=True)
    renew_cmd.add_argument("--gateway-id", required=True)
    renew_cmd.add_argument("--current-generation", type=int, required=True)
    renew_cmd.add_argument("--new-generation", type=int, required=True)
    renew_cmd.add_argument("--current-password-file", required=True)
    renew_cmd.add_argument("--password-out", required=True)
    _add_mqtt_args(renew_cmd)

    revoke_cmd = subparsers.add_parser(
        "revoke",
        help="deprovision an N3-L gateway DynSec client and role idempotently",
    )
    revoke_cmd.add_argument("--system-id", required=True)
    revoke_cmd.add_argument("--gateway-id", required=True)
    revoke_cmd.add_argument("--generation", type=int, default=1)
    _add_mqtt_args(revoke_cmd)

    return parser


def _write_json(output: TextIO, document: dict[str, object]) -> None:
    json.dump(document, output, ensure_ascii=False, separators=(",", ":"))
    output.write("\n")


def main(
    argv: Sequence[str] | None = None,
    *,
    stdout: TextIO | None = None,
    stderr: TextIO | None = None,
    transport_factory: Callable[[argparse.Namespace], DynsecTransport] | None = None,
    verify_credentials: Callable[[GatewayCredentials], None] | None = None,
) -> int:
    output = stdout or sys.stdout
    error_output = stderr or sys.stderr
    args = _parser().parse_args(argv)

    try:
        if args.command == "plan":
            plan = build_gateway_provisioning_plan(
                system_id=args.system_id,
                gateway_id=args.gateway_id,
                generation=args.generation,
            )
            _write_json(
                output,
                {
                    "schema": "gh.n3l.gateway-dynsec-plan/1",
                    "action": "plan",
                    "system_id": plan.system_id,
                    "gateway_id": plan.gateway_id,
                    "generation": plan.generation,
                    "username": plan.username,
                    "client_id": plan.client_id,
                    "role_name": plan.role_name,
                    "acl_count": len(plan.acls),
                    "secret_values_included": False,
                },
            )
            return 0

        @contextmanager
        def _open_transport() -> Iterator[DynsecTransport]:
            if transport_factory is not None:
                yield transport_factory(args)
                return
            with _paho_dynsec_transport(args) as live_transport:
                yield live_transport

        if args.command == "authorize":
            plan = build_gateway_provisioning_plan(
                system_id=args.system_id,
                gateway_id=args.gateway_id,
                generation=args.generation,
            )
            credentials = generate_gateway_credentials(plan)
            tmp_path, target = _stage_secret_file(
                args.password_out, credentials.password
            )
            keep_staged_for_recovery = False
            try:
                with _open_transport() as transport:
                    provisioner = DynsecProvisioner(transport)
                    provisioner.provision(plan, credentials)
                    try:
                        _publish_staged_secret(tmp_path, target)
                    except Exception as publish_error:
                        try:
                            provisioner.deprovision(plan)
                        except Exception as rollback_error:
                            keep_staged_for_recovery = True
                            raise RuntimeError(
                                "local secret publish failed and remote rollback failed; "
                                f"staged 0600 secret retained at {tmp_path}"
                            ) from rollback_error
                        raise RuntimeError(
                            "local secret publish failed; newly authorized gateway rolled back"
                        ) from publish_error
            finally:
                if not keep_staged_for_recovery:
                    tmp_path.unlink(missing_ok=True)
            _write_json(
                output,
                {
                    "schema": "gh.n3l.gateway-dynsec-operation/1",
                    "action": "authorize",
                    "status": "PASS",
                    "system_id": plan.system_id,
                    "gateway_id": plan.gateway_id,
                    "generation": plan.generation,
                    "username": plan.username,
                    "client_id": plan.client_id,
                    "role_name": plan.role_name,
                    "secret_values_included": False,
                },
            )
            return 0

        if args.command == "inspect":
            plan = build_gateway_provisioning_plan(
                system_id=args.system_id,
                gateway_id=args.gateway_id,
                generation=args.generation,
            )
            with _open_transport() as transport:
                inspection = DynsecProvisioner(transport).inspect_plan(plan)
            _write_json(
                output,
                {
                    "schema": "gh.n3l.gateway-dynsec-inspection/1",
                    "action": "inspect",
                    "system_id": plan.system_id,
                    "gateway_id": plan.gateway_id,
                    "username": plan.username,
                    "role_name": plan.role_name,
                    "client_present": inspection.client_present,
                    "role_present": inspection.role_present,
                    "client_matches": inspection.client_matches,
                    "role_matches": inspection.role_matches,
                    "exact_match": inspection.exact_match,
                    "secret_values_included": False,
                },
            )
            return 0

        if args.command == "renew":
            current_plan = build_gateway_provisioning_plan(
                system_id=args.system_id,
                gateway_id=args.gateway_id,
                generation=args.current_generation,
            )
            next_plan = build_gateway_provisioning_plan(
                system_id=args.system_id,
                gateway_id=args.gateway_id,
                generation=args.new_generation,
            )
            current_password = _read_secret_file(args.current_password_file)
            current_credentials = GatewayCredentials(
                username=current_plan.username,
                client_id=current_plan.client_id,
                generation=current_plan.generation,
                password=current_password,
            )
            replacement_credentials = generate_gateway_credentials(next_plan)
            verifier = (
                verify_credentials
                if verify_credentials is not None
                else lambda creds: _probe_gateway_credentials(args, creds)
            )
            tmp_path, target = _stage_secret_file(
                args.password_out, replacement_credentials.password
            )
            keep_staged_for_recovery = False
            try:
                with _open_transport() as transport:
                    DynsecProvisioner(transport).rotate_password(
                        current_plan,
                        current_credentials,
                        replacement_credentials,
                        verifier,
                    )
                    try:
                        _publish_staged_secret(tmp_path, target)
                    except Exception as publish_error:
                        try:
                            transport.execute(
                                (
                                    set_client_password_command(
                                        current_plan, current_credentials
                                    ),
                                )
                            )
                        except Exception as rollback_error:
                            keep_staged_for_recovery = True
                            raise RuntimeError(
                                "local secret publish failed and remote password rollback failed; "
                                f"staged 0600 secret retained at {tmp_path}"
                            ) from rollback_error
                        raise RuntimeError(
                            "local secret publish failed; remote gateway password rolled back"
                        ) from publish_error
            finally:
                if not keep_staged_for_recovery:
                    tmp_path.unlink(missing_ok=True)
            _write_json(
                output,
                {
                    "schema": "gh.n3l.gateway-dynsec-operation/1",
                    "action": "renew",
                    "status": "PASS",
                    "system_id": next_plan.system_id,
                    "gateway_id": next_plan.gateway_id,
                    "previous_generation": current_plan.generation,
                    "generation": next_plan.generation,
                    "username": next_plan.username,
                    "client_id": next_plan.client_id,
                    "role_name": next_plan.role_name,
                    "secret_values_included": False,
                },
            )
            return 0

        if args.command == "revoke":
            plan = build_gateway_provisioning_plan(
                system_id=args.system_id,
                gateway_id=args.gateway_id,
                generation=args.generation,
            )
            with _open_transport() as transport:
                DynsecProvisioner(transport).deprovision(plan)
            _write_json(
                output,
                {
                    "schema": "gh.n3l.gateway-dynsec-operation/1",
                    "action": "revoke",
                    "status": "PASS",
                    "system_id": plan.system_id,
                    "gateway_id": plan.gateway_id,
                    "username": plan.username,
                    "client_id": plan.client_id,
                    "role_name": plan.role_name,
                    "secret_values_included": False,
                },
            )
            return 0

        raise ValueError(f"unsupported command: {args.command}")
    except Exception as error:
        print(f"n3l gateway dynsec error: {error}", file=error_output)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
