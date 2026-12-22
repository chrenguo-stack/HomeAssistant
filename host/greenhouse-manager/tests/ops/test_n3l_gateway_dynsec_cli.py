from __future__ import annotations

import io
import json
import os
from pathlib import Path
from typing import Any

from greenhouse_manager.ops import n3l_gateway_dynsec_cli as cli
from greenhouse_manager.runtime.dynsec_api import DynsecError


class FakeBrokerTransport:
    def __init__(self) -> None:
        self.roles: dict[str, dict[str, Any]] = {}
        self.clients: dict[str, dict[str, Any]] = {}
        self.commands: list[dict[str, Any]] = []

    def execute(self, commands: tuple[dict[str, Any], ...]) -> tuple[dict[str, Any], ...]:
        responses: list[dict[str, Any]] = []
        for command in commands:
            self.commands.append(dict(command))
            op = command["command"]
            if op == "createRole":
                name = command["rolename"]
                if name in self.roles:
                    raise DynsecError(f"role {name} exists")
                self.roles[name] = {
                    "rolename": name,
                    "acls": list(command["acls"]),
                }
                responses.append({"command": op})
            elif op == "createClient":
                username = command["username"]
                if username in self.clients:
                    raise DynsecError(f"client {username} exists")
                self.clients[username] = {
                    "username": username,
                    "clientid": command["clientid"],
                    "password": command["password"],
                    "roles": list(command["roles"]),
                }
                responses.append({"command": op})
            elif op == "setClientPassword":
                username = command["username"]
                if username not in self.clients:
                    raise DynsecError(f"client {username} missing")
                self.clients[username]["password"] = command["password"]
                responses.append({"command": op})
            elif op == "listClients":
                responses.append(
                    {
                        "command": op,
                        "data": {
                            "clients": [
                                {"username": username}
                                for username in sorted(self.clients)
                            ]
                        },
                    }
                )
            elif op == "listRoles":
                responses.append(
                    {
                        "command": op,
                        "data": {
                            "roles": [
                                {"rolename": name}
                                for name in sorted(self.roles)
                            ]
                        },
                    }
                )
            elif op == "getClient":
                client = self.clients[command["username"]]
                responses.append(
                    {
                        "command": op,
                        "data": {
                            "client": {
                                "username": client["username"],
                                "clientid": client["clientid"],
                                "roles": client["roles"],
                            }
                        },
                    }
                )
            elif op == "getRole":
                role = self.roles[command["rolename"]]
                responses.append({"command": op, "data": {"role": role}})
            elif op == "deleteClient":
                self.clients.pop(command["username"], None)
                responses.append({"command": op})
            elif op == "deleteRole":
                self.roles.pop(command["rolename"], None)
                responses.append({"command": op})
            else:
                raise DynsecError(f"unsupported command: {op}")
        return tuple(responses)


def test_cli_plan_outputs_sanitized_gateway_acl_without_broker_or_secrets() -> None:
    stdout = io.StringIO()
    stderr = io.StringIO()

    rc = cli.main(
        [
            "plan",
            "--system-id",
            "greenhouse",
            "--gateway-id",
            "gw_n3l_01",
            "--generation",
            "1",
        ],
        stdout=stdout,
        stderr=stderr,
    )

    assert rc == 0
    assert stderr.getvalue() == ""
    report = json.loads(stdout.getvalue())
    assert report["username"] == "ghg_gw_n3l_01"
    assert report["client_id"] == "gw_n3l_01"
    assert report["role_name"] == "gh-gateway-greenhouse-gw_n3l_01"
    assert report["secret_values_included"] is False
    assert "password" not in stdout.getvalue()


def test_cli_authorize_inspect_renew_and_revoke_lifecycle(tmp_path: Path) -> None:
    transport = FakeBrokerTransport()
    secret_file = tmp_path / "gw_n3l_01.password"

    out = io.StringIO()
    rc = cli.main(
        [
            "authorize",
            "--system-id",
            "greenhouse",
            "--gateway-id",
            "gw_n3l_01",
            "--generation",
            "1",
            "--password-out",
            str(secret_file),
        ],
        stdout=out,
        stderr=io.StringIO(),
        transport_factory=lambda _args: transport,
    )
    assert rc == 0
    gen1_password = secret_file.read_text(encoding="utf-8").strip()
    assert len(gen1_password) == 43
    assert os.stat(secret_file).st_mode & 0o777 == 0o600
    assert gen1_password not in out.getvalue()
    assert json.loads(out.getvalue())["action"] == "authorize"
    assert transport.clients["ghg_gw_n3l_01"]["password"] == gen1_password

    inspect_out = io.StringIO()
    rc = cli.main(
        [
            "inspect",
            "--system-id",
            "greenhouse",
            "--gateway-id",
            "gw_n3l_01",
            "--generation",
            "1",
        ],
        stdout=inspect_out,
        stderr=io.StringIO(),
        transport_factory=lambda _args: transport,
    )
    assert rc == 0
    assert json.loads(inspect_out.getvalue())["exact_match"] is True

    verified_passwords: list[str] = []
    renew_out = io.StringIO()
    rc = cli.main(
        [
            "renew",
            "--system-id",
            "greenhouse",
            "--gateway-id",
            "gw_n3l_01",
            "--current-generation",
            "1",
            "--new-generation",
            "2",
            "--current-password-file",
            str(secret_file),
            "--password-out",
            str(secret_file),
        ],
        stdout=renew_out,
        stderr=io.StringIO(),
        transport_factory=lambda _args: transport,
        verify_credentials=lambda creds: verified_passwords.append(creds.password),
    )
    assert rc == 0
    gen2_password = secret_file.read_text(encoding="utf-8").strip()
    assert gen2_password != gen1_password
    assert verified_passwords == [gen2_password]
    assert gen1_password not in renew_out.getvalue()
    assert gen2_password not in renew_out.getvalue()
    assert transport.clients["ghg_gw_n3l_01"]["password"] == gen2_password

    revoke_out = io.StringIO()
    rc = cli.main(
        [
            "revoke",
            "--system-id",
            "greenhouse",
            "--gateway-id",
            "gw_n3l_01",
            "--generation",
            "2",
        ],
        stdout=revoke_out,
        stderr=io.StringIO(),
        transport_factory=lambda _args: transport,
    )
    assert rc == 0
    assert json.loads(revoke_out.getvalue())["action"] == "revoke"
    assert "ghg_gw_n3l_01" not in transport.clients
    assert "gh-gateway-greenhouse-gw_n3l_01" not in transport.roles


def test_cli_renew_rolls_back_and_preserves_password_file_on_verify_failure(
    tmp_path: Path,
) -> None:
    transport = FakeBrokerTransport()
    secret_file = tmp_path / "gw_n3l_01.password"

    assert (
        cli.main(
            [
                "authorize",
                "--system-id",
                "greenhouse",
                "--gateway-id",
                "gw_n3l_01",
                "--generation",
                "1",
                "--password-out",
                str(secret_file),
            ],
            stdout=io.StringIO(),
            stderr=io.StringIO(),
            transport_factory=lambda _args: transport,
        )
        == 0
    )
    original_password = secret_file.read_text(encoding="utf-8").strip()

    def reject(_creds: Any) -> None:
        raise RuntimeError("gateway auth probe failed")

    stderr = io.StringIO()
    rc = cli.main(
        [
            "renew",
            "--system-id",
            "greenhouse",
            "--gateway-id",
            "gw_n3l_01",
            "--current-generation",
            "1",
            "--new-generation",
            "2",
            "--current-password-file",
            str(secret_file),
            "--password-out",
            str(secret_file),
        ],
        stdout=io.StringIO(),
        stderr=stderr,
        transport_factory=lambda _args: transport,
        verify_credentials=reject,
    )
    assert rc != 0
    assert original_password not in stderr.getvalue()
    assert secret_file.read_text(encoding="utf-8").strip() == original_password
    assert transport.clients["ghg_gw_n3l_01"]["password"] == original_password


def test_cli_rejects_non_gw_n3l_gateway_id() -> None:
    stderr = io.StringIO()
    rc = cli.main(
        [
            "plan",
            "--system-id",
            "greenhouse",
            "--gateway-id",
            "node_001",
            "--generation",
            "1",
        ],
        stdout=io.StringIO(),
        stderr=stderr,
    )
    assert rc != 0
    assert "gw_n3l_" in stderr.getvalue()
