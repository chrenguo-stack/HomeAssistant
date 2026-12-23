from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
INFRA = ROOT / "infra/n3w-t1"
GUARD_UNIT = INFRA / "systemd/n3wfc4-broker-ingress-guard.service"
ACTIVATION_UNIT = INFRA / "systemd/n3wfc4-broker-activation.service"
SERVICES_UNIT = INFRA / "systemd/n3wfc4-services-activation.service"
DISPATCHER = (
    INFRA
    / "NetworkManager/dispatcher.d/90-n3wfc4-broker-ingress-guard"
)
PERSISTENCE_INSTALLER = INFRA / "install-systemd-persistence.sh"
FRESH_STAGED_INSTALLER = INFRA / "install-systemd-staged.sh"
PRODUCTION_ACTIVATOR = INFRA / "activate-systemd-production.sh"


def read(path: Path) -> str:
    return path.read_text(encoding="utf-8")


def test_guard_unit_orders_after_docker_before_broker_activation() -> None:
    unit = read(GUARD_UNIT)

    assert "Requires=docker.service" in unit
    assert "After=docker.service" in unit
    assert "Before=n3wfc4-broker-activation.service" in unit
    assert "PartOf=docker.service" in unit
    assert "WantedBy=docker.service" in unit
    assert (
        "ExecStart=/usr/local/sbin/n3w-broker-ingress-guard --apply"
        in unit
    )
    assert (
        "ExecReload=/usr/local/sbin/n3w-broker-ingress-guard --apply"
        in unit
    )
    assert "network-online.target" not in unit


def test_broker_activation_is_runtime_supervisor() -> None:
    unit = read(ACTIVATION_UNIT)

    assert "Type=simple" in unit
    assert (
        "Requires=docker.service n3wfc4-broker-ingress-guard.service"
        in unit
    )
    assert (
        "After=docker.service n3wfc4-broker-ingress-guard.service"
        in unit
    )
    assert "PartOf=docker.service" in unit
    assert "WantedBy=docker.service" in unit
    assert "EnvironmentFile=/etc/n3wfc4/broker-activation.env" in unit
    assert "Environment=COMPOSE_IGNORE_ORPHANS=true" in unit
    assert (
        "ExecStartPre=/usr/bin/systemctl reload "
        "n3wfc4-broker-ingress-guard.service"
        in unit
    )
    assert unit.count("--project-name ${N3WFC4_COMPOSE_PROJECT_NAME}") == 2
    assert "up --no-deps --no-log-prefix --exit-code-from broker broker" in unit
    assert "up -d" not in unit
    assert "stop broker" in unit
    assert "--remove-orphans" not in unit
    assert "Restart=always" in unit
    assert "RestartSec=5" in unit
    assert "RemainAfterExit=yes" not in unit


def test_services_activation_waits_for_authenticated_broker() -> None:
    unit = read(SERVICES_UNIT)

    assert "Requires=docker.service n3wfc4-broker-activation.service" in unit
    assert "After=docker.service n3wfc4-broker-activation.service" in unit
    assert "Type=simple" in unit
    assert "/usr/local/sbin/n3w-t1-broker-authenticated-readiness" in unit
    assert "--metadata-file /opt/greenhouse-secrets/mqtt/homeassistant/mqtt-bootstrap.json" in unit
    assert "--password-file /opt/greenhouse-secrets/mqtt/homeassistant/password" in unit
    assert "--profile application up --no-deps --no-log-prefix --abort-on-container-exit manager homeassistant" in unit
    assert "stop homeassistant manager" in unit
    assert "Restart=always" in unit
    assert "WantedBy=docker.service" in unit


def test_dispatcher_only_handles_eth0_and_bounded_network_events() -> None:
    script = read(DISPATCHER)

    assert '[ "$interface" = "eth0" ] || exit 0' in script
    for action in (
        "pre-up",
        "up",
        "dhcp4-change",
        "reapply",
        "pre-down",
        "down",
    ):
        assert action in script
    assert "is-active docker.service || exit 0" in script
    assert "/usr/bin/timeout 20s" in script
    assert (
        "reload-or-restart n3wfc4-broker-ingress-guard.service"
        in script
    )
    assert "systemctl reload n3wfc4-broker-ingress-guard.service" not in script
    assert "systemctl restart n3wfc4-broker-ingress-guard.service" not in script


def test_dispatcher_recovers_broker_after_guard_recovers() -> None:
    script = read(DISPATCHER)
    guard = (
        "/usr/bin/timeout 20s /usr/bin/systemctl reload-or-restart "
        "n3wfc4-broker-ingress-guard.service"
    )
    start = (
        "/usr/bin/timeout 30s /usr/bin/systemctl start "
        "n3wfc4-broker-activation.service"
    )
    stop = (
        "/usr/bin/timeout 30s /usr/bin/systemctl stop "
        "n3wfc4-broker-activation.service"
    )

    assert guard in script
    assert start in script
    assert stop in script
    assert script.index(guard) < script.index(start) < script.index(stop)


def test_dispatcher_guard_or_broker_start_failure_stops_activation_owner() -> None:
    script = read(DISPATCHER)

    assert (
        "/usr/bin/timeout 30s /usr/bin/systemctl stop "
        "n3wfc4-broker-activation.service"
        in script
    )
    assert script.rstrip().endswith("exit 1")


def test_dispatcher_does_not_accept_event_subnet_as_authority() -> None:
    script = read(DISPATCHER)

    forbidden = (
        "IP4_ADDRESS",
        "DHCP4_",
        "CONNECTION_IP4",
        "192.168.",
        "10.0.",
        "172.16.",
    )
    for value in forbidden:
        assert value not in script


def test_systemd_persistence_installer_enables_all_units_without_starting_them() -> None:
    script = read(PERSISTENCE_INSTALLER)

    enable = (
        '/usr/bin/systemctl enable "$GUARD" "$REGISTRATION_GUARD" '
        '"$ACTIVATION" "$SERVICES" "$CERT_TIMER"'
    )
    guard_check = '/usr/bin/systemctl is-enabled "$GUARD"'
    registration_guard_check = (
        '/usr/bin/systemctl is-enabled "$REGISTRATION_GUARD"'
    )
    activation_check = '/usr/bin/systemctl is-enabled "$ACTIVATION"'
    services_check = '/usr/bin/systemctl is-enabled "$SERVICES"'

    assert enable in script
    assert guard_check in script
    assert registration_guard_check in script
    assert activation_check in script
    assert script.index(enable) < script.index(guard_check)
    assert script.index(enable) < script.index(registration_guard_check)
    assert script.index(enable) < script.index(activation_check)
    assert script.index(enable) < script.index(services_check)
    assert '"$guard_state" = "enabled"' in script
    assert '"$registration_guard_state" = "enabled"' in script
    assert '"$activation_state" = "enabled"' in script
    assert '"$services_state" = "enabled"' in script
    assert "SERVICES_ACTIVATION_ENABLED=%s" in script
    assert "SYSTEMD_PERSISTENCE_INSTALL=PASS" in script
    assert "enable --now" not in script
    assert "restart " not in script
    assert "start " not in script
    assert "stop " not in script


def test_fresh_staged_installer_keeps_production_activation_disabled() -> None:
    script = read(FRESH_STAGED_INSTALLER)

    assert (
        '/usr/bin/systemctl enable "$GUARD" "$REGISTRATION_GUARD" "$PROVISION"'
        in script
    )
    assert (
        '/usr/bin/systemctl disable "$ACTIVATION" "$SERVICES" "$CERT_TIMER"'
        not in script
    )
    assert '"$guard_state" = "enabled"' in script
    assert '"$registration_guard_state" = "enabled"' in script
    assert '"$provision_state" = "enabled"' in script
    assert '"$activation_state" != "enabled"' in script
    assert '"$services_state" != "enabled"' in script
    assert '"$cert_timer_state" != "enabled"' in script
    assert "FRESH_STAGED_SYSTEMD_INSTALL=PASS" in script
    assert "enable --now" not in script
    assert "systemctl start" not in script
    assert "systemctl disable" not in script


def test_production_activator_is_enable_only_and_separate_from_f3() -> None:
    script = read(PRODUCTION_ACTIVATOR)

    assert '/usr/bin/systemctl enable "$ACTIVATION" "$SERVICES" "$CERT_TIMER"' in script
    assert "PRODUCTION_ACTIVATION_ENABLE=PASS" in script
    assert "enable --now" not in script
    assert "systemctl start" not in script
    assert "systemctl restart" not in script


def test_dispatcher_remembers_running_group_and_operator_cancel(tmp_path):
    import subprocess

    pending = tmp_path / "n3wfc4-network-recovery.pending"
    script = read(DISPATCHER).replace("/run/n3wfc4-", f"{tmp_path}/n3wfc4-")
    for prefix in ("/usr/bin/timeout 20s ", "/usr/bin/timeout 30s ", ""):
        script = script.replace(prefix + "/usr/bin/systemctl ", "ctl ")
    assert "systemctl" not in script
    mock = """
ctl() {
    echo "$@"
    if [ "$*" = "--quiet is-active n3wfc4-services-activation.service" ]; then
        return "$INACTIVE"
    fi
    if [ "$*" = "$FAIL" ]; then return 1; fi
    return 0
}
"""
    def event(*args, inactive=False, fault=""):
        result = subprocess.run(
            ("/bin/sh", "-c", mock + script, "dispatch", *args),
            capture_output=True, text=True, timeout=5, env={"INACTIVE": str(int(inactive)), "FAIL": fault},
        )
        assert result.returncode == int(bool(fault)), result.stderr
        return result.stdout.splitlines()

    for failure in ("reload-or-restart n3wfc4-broker-ingress-guard.service",
                    "reload-or-restart n3wfc4-registration-ingress-guard.service",
                    "start n3wfc4-broker-activation.service"):
        assert event("eth0", "up", inactive=True, fault=failure)[-1] == "stop n3wfc4-broker-activation.service"
        assert not pending.exists()
        event("eth0", "up", fault=failure)
        assert pending.is_file() and pending.stat().st_mode & 0o077 == 0
        event("eth0", "up", inactive=True, fault="reload-or-restart n3wfc4-broker-ingress-guard.service")
        assert event("eth0", "up", inactive=True)[-1] == "--no-block start n3w-t1-ha-recovery-retry.service"
        assert pending.exists()
        assert event("--operator-stop") == ["stop n3wfc4-services-activation.service"]
        assert not pending.exists()
        assert event("eth0", "up", inactive=True)[-1] == "start n3wfc4-broker-activation.service"
