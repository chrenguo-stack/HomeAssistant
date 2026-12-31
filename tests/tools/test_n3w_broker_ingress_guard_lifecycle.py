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


def test_kf189_dispatcher_records_marker_and_resumes_only_guard_stopped_services(tmp_path: Path) -> None:
    import subprocess
    import sys

    script = read(DISPATCHER)
    marker = tmp_path / "guard-stopped"
    log = tmp_path / "calls.log"
    state_broker = tmp_path / "broker-fail"
    state_svc = tmp_path / "svc-active"
    fake_ctl = tmp_path / "systemctl"
    fake_timeout = tmp_path / "timeout"
    fake_rm = tmp_path / "rm"

    fake_timeout.write_text("#!/bin/sh\nshift\nexec \"$@\"\n", encoding="utf-8")
    fake_timeout.chmod(0o755)
    fake_rm.write_text("#!/bin/sh\n/bin/rm \"$@\"\n", encoding="utf-8")
    fake_rm.chmod(0o755)
    fake_ctl.write_text(
        f"""#!/bin/sh
echo "$*" >> "{log}"
if [ "$1" = "--quiet" ] && [ "$2" = "is-active" ] && [ "$3" = "docker.service" ]; then
    exit 0
fi
if [ "$1" = "--quiet" ] && [ "$2" = "is-active" ] && [ "$3" = "n3wfc4-services-activation.service" ]; then
    [ -f "{state_svc}" ]
    exit $?
fi
if [ "$1" = "reload-or-restart" ] && [ "$2" = "n3wfc4-broker-ingress-guard.service" ] && [ -f "{state_broker}" ]; then
    exit 1
fi
exit 0
""",
        encoding="utf-8",
    )
    fake_ctl.chmod(0o755)
    patched = (
        script.replace("/usr/bin/systemctl", str(fake_ctl))
        .replace("/usr/bin/timeout", str(fake_timeout))
        .replace("/usr/bin/rm", str(fake_rm))
        .replace("/run/n3wfc4-guard-stopped-services", str(marker))
    )
    runner = tmp_path / "dispatcher"
    runner.write_text(patched, encoding="utf-8")
    runner.chmod(0o755)

    # 1. Manually stopped services + guard failure => NO marker, NO start on recovery.
    state_broker.touch()
    assert subprocess.run([str(runner), "eth0", "up"], check=False).returncode == 1
    assert not marker.exists()
    state_broker.unlink()
    assert subprocess.run([str(runner), "eth0", "up"], check=False).returncode == 0
    assert "start --no-block n3wfc4-services-activation.service" not in log.read_text(encoding="utf-8")

    # 2. Active services + guard failure + repeated failure => marker preserved; recovery starts --no-block.
    log.write_text("", encoding="utf-8")
    state_svc.touch()
    state_broker.touch()
    assert subprocess.run([str(runner), "eth0", "up"], check=False).returncode == 1
    assert marker.exists()
    state_svc.unlink()
    assert subprocess.run([str(runner), "eth0", "up"], check=False).returncode == 1
    assert marker.exists()
    state_broker.unlink()
    assert subprocess.run([str(runner), "eth0", "up"], check=False).returncode == 0
    assert "start --no-block n3wfc4-services-activation.service" in log.read_text(encoding="utf-8")
    assert marker.exists()  # Cleared only after verified active.

    # 3. Once services are active, subsequent recovery event clears the marker.
    state_svc.touch()
    assert subprocess.run([str(runner), "eth0", "up"], check=False).returncode == 0
    assert not marker.exists()

    # 4. Verify systemd unit wiring and _resume_guard_stopped_services helper.
    f4_services = read(INFRA / "f4/n3wfc4-services-activation.service")
    retry_unit = read(INFRA / "systemd/n3w-t1-ha-recovery-retry.service")
    assert "ExecStartPost=-/usr/bin/rm -f /run/n3wfc4-guard-stopped-services" in f4_services
    assert "ConditionPathExists=|/run/n3wfc4-guard-stopped-services" in retry_unit

    sys.path.insert(0, str(ROOT / "tools"))
    import n3w_t1_core_updater_ha_recovery_startup as startup

    calls: list[tuple[str, ...]] = []

    def fake_run(argv, **kwargs):
        calls.append(tuple(argv))
        is_svc = argv[-1] == "n3wfc4-services-activation.service" and argv[2] == "is-active"
        return subprocess.CompletedProcess(argv, 1 if is_svc else 0)

    assert startup._resume_guard_stopped_services(marker, systemctl=fake_run) == "NO_MARKER"
    marker.touch()
    assert startup._resume_guard_stopped_services(marker, systemctl=fake_run) == "START_REQUESTED"
    assert marker.exists()
    assert any(c[-3:] == ("start", "--no-block", "n3wfc4-services-activation.service") for c in calls)

    def active_run(argv, **kwargs):
        return subprocess.CompletedProcess(argv, 0)

    assert startup._resume_guard_stopped_services(marker, systemctl=active_run) == "CLEARED_ACTIVE"
    assert not marker.exists()
