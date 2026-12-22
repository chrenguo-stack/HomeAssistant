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


def test_kf186_authorize_and_renew_reject_directory_target_before_broker_mutation(
    tmp_path: Path,
) -> None:
    transport = FakeBrokerTransport()
    bad_target = tmp_path / "existing-dir"
    bad_target.mkdir()

    stderr = io.StringIO()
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
            str(bad_target),
        ],
        stdout=io.StringIO(),
        stderr=stderr,
        transport_factory=lambda _args: transport,
    )
    assert rc != 0
    assert transport.commands == []
    assert transport.clients == {}
    assert transport.roles == {}

    good_file = tmp_path / "gw_n3l_01.password"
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
                str(good_file),
            ],
            stdout=io.StringIO(),
            stderr=io.StringIO(),
            transport_factory=lambda _args: transport,
        )
        == 0
    )
    gen1_password = good_file.read_text(encoding="utf-8").strip()
    commands_before_renew = len(transport.commands)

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
            str(good_file),
            "--password-out",
            str(bad_target),
        ],
        stdout=io.StringIO(),
        stderr=io.StringIO(),
        transport_factory=lambda _args: transport,
        verify_credentials=lambda _creds: None,
    )
    assert rc != 0
    assert len(transport.commands) == commands_before_renew
    assert transport.clients["ghg_gw_n3l_01"]["password"] == gen1_password
    assert good_file.read_text(encoding="utf-8").strip() == gen1_password


def test_kf186_authorize_and_renew_roll_back_remote_if_atomic_publish_fails(
    tmp_path: Path,
    monkeypatch: Any,
) -> None:
    transport = FakeBrokerTransport()
    secret_file = tmp_path / "gw_n3l_01.password"

    def fail_replace(_src: Any, _dst: Any) -> None:
        raise OSError("injected atomic replace failure")

    monkeypatch.setattr(cli.os, "replace", fail_replace)
    stderr = io.StringIO()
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
        stdout=io.StringIO(),
        stderr=stderr,
        transport_factory=lambda _args: transport,
    )
    assert rc != 0
    assert "ghg_gw_n3l_01" not in transport.clients
    assert "gh-gateway-greenhouse-gw_n3l_01" not in transport.roles
    assert not secret_file.exists()

    monkeypatch.undo()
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
    gen1_password = secret_file.read_text(encoding="utf-8").strip()

    monkeypatch.setattr(cli.os, "replace", fail_replace)
    stderr_renew = io.StringIO()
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
        stderr=stderr_renew,
        transport_factory=lambda _args: transport,
        verify_credentials=lambda _creds: None,
    )
    assert rc != 0
    assert gen1_password not in stderr_renew.getvalue()
    assert transport.clients["ghg_gw_n3l_01"]["password"] == gen1_password
    assert secret_file.read_text(encoding="utf-8").strip() == gen1_password


def test_kf185_gateway_esphome_template_binds_client_id_and_disables_default_topics() -> None:
    from greenhouse_manager.runtime.dynsec_plan import build_gateway_provisioning_plan

    repo_root = Path(__file__).resolve().parents[4]
    template = (repo_root / "firmware/esphome_rc/n3l/gateway_mains.yml").read_text(
        encoding="utf-8"
    )
    lines = template.splitlines()
    mqtt_idx = lines.index("mqtt:")
    mqtt_block: dict[str, str] = {}
    for line in lines[mqtt_idx + 1 :]:
        if line and not line.startswith(" "):
            break
        stripped = line.strip()
        if not stripped or stripped.startswith("#"):
            continue
        key, _sep, value = stripped.partition(":")
        mqtt_block[key.strip()] = value.strip().strip('"')

    assert mqtt_block.get("client_id") == "${gateway_id}"
    assert mqtt_block.get("discovery") == "false"
    for disabled_key in (
        "topic_prefix",
        "log_topic",
        "birth_message",
        "will_message",
        "shutdown_message",
    ):
        assert mqtt_block.get(disabled_key) == "null", f"mqtt.{disabled_key} must be null"

    rendered_ids = []
    for gw_id in ("gw_n3l_01", "gw_n3l_02"):
        rendered_client_id = mqtt_block["client_id"].replace("${gateway_id}", gw_id)
        plan = build_gateway_provisioning_plan(
            system_id="greenhouse", gateway_id=gw_id, generation=1
        )
        assert rendered_client_id == plan.client_id
        rendered_ids.append(rendered_client_id)
    assert len(set(rendered_ids)) == 2
