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


def _make_dispatcher_runner(
    tmp_path: Path,
    *,
    marker: Path,
    log: Path,
    state_svc: Path,
    fail_spec: Path,
) -> Path:
    script = read(DISPATCHER)
    fake_ctl = tmp_path / "systemctl"
    fake_timeout = tmp_path / "timeout"

    fake_timeout.write_text("#!/bin/sh\nshift\nexec \"$@\"\n", encoding="utf-8")
    fake_timeout.chmod(0o755)
    fake_ctl.write_text(
        f"""#!/bin/sh
echo "$*" >> "{log}"
if [ -f "{fail_spec}" ]; then
    fail_cmd="$(cat "{fail_spec}")"
    if [ "$*" = "$fail_cmd" ]; then
        exit 1
    fi
fi
if [ "$1" = "--quiet" ] && [ "$2" = "is-active" ] && [ "$3" = "docker.service" ]; then
    exit 0
fi
if [ "$1" = "--quiet" ] && [ "$2" = "is-active" ] && [ "$3" = "n3wfc4-services-activation.service" ]; then
    [ -f "{state_svc}" ]
    exit $?
fi
exit 0
""",
        encoding="utf-8",
    )
    fake_ctl.chmod(0o755)
    patched = (
        script.replace("/usr/bin/systemctl", str(fake_ctl))
        .replace("/usr/bin/timeout", str(fake_timeout))
        .replace("/run/n3wfc4-guard-stopped-services", str(marker))
    )
    runner = tmp_path / "dispatcher"
    runner.write_text(patched, encoding="utf-8")
    runner.chmod(0o755)
    return runner


def test_kf189_dispatcher_records_marker_and_resumes_only_guard_stopped_services(
    tmp_path: Path,
) -> None:
    import subprocess

    marker = tmp_path / "guard-stopped"
    log = tmp_path / "calls.log"
    state_svc = tmp_path / "svc-active"
    fail_spec = tmp_path / "fail-spec"
    runner = _make_dispatcher_runner(
        tmp_path,
        marker=marker,
        log=log,
        state_svc=state_svc,
        fail_spec=fail_spec,
    )

    # 1. Manually stopped services + guard failure => NO marker, NO start on recovery.
    for fault in (
        "reload-or-restart n3wfc4-broker-ingress-guard.service",
        "reload-or-restart n3wfc4-registration-ingress-guard.service",
        "start n3wfc4-broker-activation.service",
    ):
        log.write_text("", encoding="utf-8")
        fail_spec.write_text(fault, encoding="utf-8")
        assert subprocess.run([str(runner), "eth0", "up"], check=False).returncode == 1
        assert not marker.exists()
        fail_spec.unlink()
        assert subprocess.run([str(runner), "eth0", "up"], check=False).returncode == 0
        assert (
            "start --no-block n3wfc4-services-activation.service"
            not in log.read_text(encoding="utf-8")
        )

    # 2. Active services + guard failure + repeated failure => marker preserved; recovery starts --no-block.
    log.write_text("", encoding="utf-8")
    state_svc.touch()
    fail_spec.write_text(
        "reload-or-restart n3wfc4-broker-ingress-guard.service",
        encoding="utf-8",
    )
    assert subprocess.run([str(runner), "eth0", "up"], check=False).returncode == 1
    assert marker.exists()
    original_marker = marker.read_text(encoding="utf-8")
    assert "services=1" in original_marker
    assert "broker=1" in original_marker
    state_svc.unlink()
    assert subprocess.run([str(runner), "eth0", "up"], check=False).returncode == 1
    assert marker.exists()
    assert marker.read_text(encoding="utf-8") == original_marker
    fail_spec.unlink()
    assert subprocess.run([str(runner), "eth0", "up"], check=False).returncode == 0
    assert (
        "start --no-block n3wfc4-services-activation.service"
        in log.read_text(encoding="utf-8")
    )
    assert marker.exists()  # Never cleared on start request.

    # 3. Active services on repeated network event: do NOT restart, and NEVER clear marker on is-active alone.
    log.write_text("", encoding="utf-8")
    state_svc.touch()
    assert subprocess.run([str(runner), "eth0", "up"], check=False).returncode == 0
    assert (
        "start --no-block n3wfc4-services-activation.service"
        not in log.read_text(encoding="utf-8")
    )
    assert marker.exists()

    # 4. Stale boot_id or canceled services=0 marker: dispatcher does NOT start services.
    state_svc.unlink()
    log.write_text("", encoding="utf-8")
    marker.write_text(
        "version=1\nboot_id=00000000-0000-0000-0000-000000000000\nservices=1\nbroker=1\n",
        encoding="utf-8",
    )
    assert subprocess.run([str(runner), "eth0", "up"], check=False).returncode == 0
    assert (
        "start --no-block n3wfc4-services-activation.service"
        not in log.read_text(encoding="utf-8")
    )

    log.write_text("", encoding="utf-8")
    marker.write_text("version=1\nboot_id=\nservices=0\nbroker=1\n", encoding="utf-8")
    assert subprocess.run([str(runner), "eth0", "up"], check=False).returncode == 0
    assert (
        "start --no-block n3wfc4-services-activation.service"
        not in log.read_text(encoding="utf-8")
    )

    # 5. Verify systemd unit wiring preserves ExecStartPre/ExecCondition and removes premature ExecStartPost rm.
    f4_services = read(INFRA / "f4/n3wfc4-services-activation.service")
    retry_unit = read(INFRA / "systemd/n3w-t1-ha-recovery-retry.service")
    assert "ExecStartPost=-/usr/bin/rm -f /run/n3wfc4-guard-stopped-services" not in f4_services
    assert "ExecStartPre=/usr/local/sbin/n3w-t1-f4-activation eligibility --phase services" in f4_services
    assert "/usr/local/sbin/n3w-t1-broker-authenticated-readiness" in f4_services
    assert "ConditionPathExists=|/run/n3wfc4-guard-stopped-services" in retry_unit


def test_kf189_resume_requires_auth_start_rc_and_business_health_readback(
    tmp_path: Path,
) -> None:
    import subprocess
    import sys

    sys.path.insert(0, str(ROOT / "tools"))
    import n3w_t1_core_updater_ha_recovery_startup as startup

    marker = tmp_path / "guard-stopped"
    now = [100.0]
    active = {
        startup.BROKER_INGRESS_GUARD_UNIT: True,
        startup.REGISTRATION_GUARD_UNIT: True,
        startup.BROKER_UNIT: True,
        startup.SERVICES_UNIT: False,
    }
    start_rc = {startup.SERVICES_UNIT: 1}
    calls: list[tuple[str, ...]] = []

    def fake_ctl(argv, **kwargs):
        calls.append(tuple(argv))
        if argv[1] == "--quiet" and argv[2] == "is-active":
            return subprocess.CompletedProcess(argv, 0 if active.get(argv[3], False) else 3)
        if argv[1] == "start":
            unit = argv[-1]
            rc = start_rc.get(unit, 0)
            if rc == 0:
                active[unit] = True
            return subprocess.CompletedProcess(argv, rc)
        if argv[1] == "stop":
            active[argv[-1]] = False
            return subprocess.CompletedProcess(argv, 0)
        return subprocess.CompletedProcess(argv, 0)

    # No marker => NO_MARKER, zero systemctl calls.
    assert (
        startup._resume_guard_stopped_services(
            marker,
            systemctl=fake_ctl,
            maintenance_active=lambda: False,
            boot_id="boot-current",
            clock=lambda: now[0],
        )
        == "NO_MARKER"
    )
    assert calls == []

    marker.write_text(
        "version=1\nboot_id=boot-current\nservices=1\nbroker=1\n",
        encoding="utf-8",
    )

    # 1. Broker authentication delay => WAITING_BROKER_AUTH, marker kept, 0 start calls.
    assert (
        startup._resume_guard_stopped_services(
            marker,
            systemctl=fake_ctl,
            maintenance_active=lambda: False,
            broker_auth_ready=lambda: False,
            services_health_ready=lambda: True,
            boot_id="boot-current",
            clock=lambda: now[0],
        )
        == "WAITING_BROKER_AUTH"
    )
    assert marker.exists()
    assert not any(c[1] == "start" for c in calls)

    # 2. Auth ready, application start returns non-zero => START_FAILED (not START_REQUESTED), marker kept.
    assert (
        startup._resume_guard_stopped_services(
            marker,
            systemctl=fake_ctl,
            maintenance_active=lambda: False,
            broker_auth_ready=lambda: True,
            services_health_ready=lambda: False,
            boot_id="boot-current",
            clock=lambda: now[0],
        )
        == "START_FAILED"
    )
    assert marker.exists()
    assert sum(1 for c in calls if c[1] == "start" and c[-1] == startup.SERVICES_UNIT) == 1

    # 3. Rate limit blocks immediate retry (<20s) => RATE_LIMITED, 0 new starts.
    now[0] += 5.0
    assert (
        startup._resume_guard_stopped_services(
            marker,
            systemctl=fake_ctl,
            maintenance_active=lambda: False,
            broker_auth_ready=lambda: True,
            services_health_ready=lambda: False,
            boot_id="boot-current",
            clock=lambda: now[0],
        )
        == "RATE_LIMITED"
    )
    assert marker.exists()
    assert sum(1 for c in calls if c[1] == "start" and c[-1] == startup.SERVICES_UNIT) == 1

    # 4. After retry window, start succeeds => START_REQUESTED, marker STILL kept until business health passes.
    now[0] += 25.0
    start_rc[startup.SERVICES_UNIT] = 0
    assert (
        startup._resume_guard_stopped_services(
            marker,
            systemctl=fake_ctl,
            maintenance_active=lambda: False,
            broker_auth_ready=lambda: True,
            services_health_ready=lambda: False,
            boot_id="boot-current",
            clock=lambda: now[0],
        )
        == "START_REQUESTED"
    )
    assert marker.exists()
    assert active[startup.SERVICES_UNIT] is True

    # 5. Services is-active=0, but Manager/HA business health NOT ready => WAITING_SERVICES_READY, marker kept, 0 restarts.
    starts_before = sum(1 for c in calls if c[1] == "start")
    assert (
        startup._resume_guard_stopped_services(
            marker,
            systemctl=fake_ctl,
            maintenance_active=lambda: False,
            broker_auth_ready=lambda: True,
            services_health_ready=lambda: False,
            boot_id="boot-current",
            clock=lambda: now[0],
        )
        == "WAITING_SERVICES_READY"
    )
    assert marker.exists()
    assert sum(1 for c in calls if c[1] == "start") == starts_before

    # 6. Manager/HA business health ready => CLEARED_READY, marker removed, 0 duplicate restarts.
    assert (
        startup._resume_guard_stopped_services(
            marker,
            systemctl=fake_ctl,
            maintenance_active=lambda: False,
            broker_auth_ready=lambda: True,
            services_health_ready=lambda: True,
            boot_id="boot-current",
            clock=lambda: now[0],
        )
        == "CLEARED_READY"
    )
    assert not marker.exists()
    assert sum(1 for c in calls if c[1] == "start") == starts_before


def test_kf189_maintenance_and_ota_pause_then_resume_without_new_network_event(
    tmp_path: Path,
) -> None:
    import fcntl
    import os
    import subprocess
    import sys

    sys.path.insert(0, str(ROOT / "tools"))
    import n3w_t1_core_updater_ha_recovery_startup as startup

    marker = tmp_path / "guard-stopped"
    marker.write_text(
        "version=1\nboot_id=boot-current\nservices=1\nbroker=1\n",
        encoding="utf-8",
    )
    maint_dir = tmp_path / "maint"
    maint_dir.mkdir(mode=0o700)
    state_root = tmp_path / "updater-state"
    state_root.mkdir(mode=0o700)
    lock_file = maint_dir / ".maintenance.lock"
    lock_file.touch(mode=0o600)

    active = {
        startup.BROKER_INGRESS_GUARD_UNIT: True,
        startup.REGISTRATION_GUARD_UNIT: True,
        startup.BROKER_UNIT: False,
        startup.SERVICES_UNIT: False,
    }
    calls: list[tuple[str, ...]] = []
    now = [200.0]

    def fake_ctl(argv, **kwargs):
        calls.append(tuple(argv))
        if argv[1] == "--quiet" and argv[2] == "is-active":
            return subprocess.CompletedProcess(argv, 0 if active.get(argv[3], False) else 3)
        if argv[1] == "start":
            active[argv[-1]] = True
            return subprocess.CompletedProcess(argv, 0)
        return subprocess.CompletedProcess(argv, 0)

    # 1. Active .maintenance.lock pauses recovery with 0 starts and preserves marker.
    fd = os.open(lock_file, os.O_RDWR)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        assert (
            startup._resume_guard_stopped_services(
                marker,
                systemctl=fake_ctl,
                state_root=state_root,
                maint_dir=maint_dir,
                broker_auth_ready=lambda: True,
                services_health_ready=lambda: True,
                boot_id="boot-current",
                clock=lambda: now[0],
            )
            == "PAUSED_MAINTENANCE"
        )
        assert marker.exists()
        assert calls == []
    finally:
        fcntl.flock(fd, fcntl.LOCK_UN)
        os.close(fd)

    # 2. Active OTA directory lock on updater state_root also pauses with 0 starts.
    dir_fd = os.open(state_root, os.O_RDONLY | os.O_DIRECTORY)
    try:
        fcntl.flock(dir_fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        assert (
            startup._resume_guard_stopped_services(
                marker,
                systemctl=fake_ctl,
                state_root=state_root,
                maint_dir=maint_dir,
                broker_auth_ready=lambda: True,
                services_health_ready=lambda: True,
                boot_id="boot-current",
                clock=lambda: now[0],
            )
            == "PAUSED_MAINTENANCE"
        )
        assert marker.exists()
        assert calls == []
    finally:
        fcntl.flock(dir_fd, fcntl.LOCK_UN)
        os.close(dir_fd)

    # 3. Maintenance ends with NO new NetworkManager event: 30s timer resumes Broker on-demand,
    # verifies auth readiness, starts Services, and clears marker only after business health passes.
    assert (
        startup._resume_guard_stopped_services(
            marker,
            systemctl=fake_ctl,
            state_root=state_root,
            maint_dir=maint_dir,
            broker_auth_ready=lambda: True,
            services_health_ready=lambda: False,
            boot_id="boot-current",
            clock=lambda: now[0],
        )
        == "START_REQUESTED"
    )
    assert active[startup.BROKER_UNIT] is True
    assert active[startup.SERVICES_UNIT] is True
    assert marker.exists()
    assert any(c == ("/usr/bin/systemctl", "start", startup.BROKER_UNIT) for c in calls)
    assert any(
        c == ("/usr/bin/systemctl", "start", "--no-block", startup.SERVICES_UNIT)
        for c in calls
    )

    now[0] += 30.0
    assert (
        startup._resume_guard_stopped_services(
            marker,
            systemctl=fake_ctl,
            state_root=state_root,
            maint_dir=maint_dir,
            broker_auth_ready=lambda: True,
            services_health_ready=lambda: True,
            boot_id="boot-current",
            clock=lambda: now[0],
        )
        == "CLEARED_READY"
    )
    assert not marker.exists()


def test_kf189_manual_stop_cancellation_cold_boot_and_guard_refailure(
    tmp_path: Path,
) -> None:
    import subprocess
    import sys

    sys.path.insert(0, str(ROOT / "tools"))
    import n3w_t1_core_updater_ha_recovery_startup as startup

    marker = tmp_path / "guard-stopped"
    calls: list[tuple[str, ...]] = []
    active = {
        startup.BROKER_INGRESS_GUARD_UNIT: True,
        startup.REGISTRATION_GUARD_UNIT: True,
        startup.BROKER_UNIT: False,
        startup.SERVICES_UNIT: False,
    }

    def fake_ctl(argv, **kwargs):
        calls.append(tuple(argv))
        if argv[1] == "--quiet" and argv[2] == "is-active":
            return subprocess.CompletedProcess(argv, 0 if active.get(argv[3], False) else 3)
        if argv[1] == "start":
            active[argv[-1]] = True
            return subprocess.CompletedProcess(argv, 0)
        if argv[1] == "stop":
            active[argv[-1]] = False
            return subprocess.CompletedProcess(argv, 0)
        return subprocess.CompletedProcess(argv, 0)

    # 1. Partial manual cancellation (cancel services, keep broker): 0 services starts, broker resumes & clears.
    marker.write_text(
        "version=1\nboot_id=boot-current\nservices=1\nbroker=1\n",
        encoding="utf-8",
    )
    partial = startup.cancel_guard_recovery_intent(
        marker,
        targets=("services",),
        stop_units=True,
        systemctl=fake_ctl,
    )
    assert partial == {
        "status": "CANCELED_PARTIAL",
        "canceled": ["services"],
        "remaining_intents": ["broker"],
        "marker_present": True,
    }
    assert ("/usr/bin/systemctl", "stop", startup.SERVICES_UNIT) in calls
    calls.clear()
    assert (
        startup._resume_guard_stopped_services(
            marker,
            systemctl=fake_ctl,
            maintenance_active=lambda: False,
            broker_auth_ready=lambda: True,
            services_health_ready=lambda: True,
            boot_id="boot-current",
        )
        == "CLEARED_READY"
    )
    assert not marker.exists()
    assert active[startup.BROKER_UNIT] is True
    assert active[startup.SERVICES_UNIT] is False
    assert not any(c[1] == "start" and c[-1] == startup.SERVICES_UNIT for c in calls)

    # 2. Full manual cancellation removes marker completely => 0 starts afterwards.
    marker.write_text(
        "version=1\nboot_id=boot-current\nservices=1\nbroker=1\n",
        encoding="utf-8",
    )
    calls.clear()
    active[startup.BROKER_UNIT] = False
    canceled = startup.cancel_guard_recovery_intent(
        marker,
        targets=("services", "broker"),
        stop_units=True,
        systemctl=fake_ctl,
    )
    assert canceled["status"] == "CANCELED_ALL"
    assert canceled["marker_present"] is False
    assert not marker.exists()
    calls.clear()
    assert (
        startup._resume_guard_stopped_services(
            marker,
            systemctl=fake_ctl,
            maintenance_active=lambda: False,
            broker_auth_ready=lambda: True,
            services_health_ready=lambda: True,
            boot_id="boot-current",
        )
        == "NO_MARKER"
    )
    assert calls == []

    # 3. Cold boot stale boot_id marker => discarded with 0 starts.
    marker.write_text(
        "version=1\nboot_id=previous-boot-id\nservices=1\nbroker=1\n",
        encoding="utf-8",
    )
    assert (
        startup._resume_guard_stopped_services(
            marker,
            systemctl=fake_ctl,
            maintenance_active=lambda: False,
            broker_auth_ready=lambda: True,
            services_health_ready=lambda: True,
            boot_id="new-boot-id",
        )
        == "STALE_BOOT_CLEARED"
    )
    assert not marker.exists()
    assert calls == []

    marker.write_text(
        "version=1\nboot_id=previous-boot-id\nservices=1\nbroker=1\n",
        encoding="utf-8",
    )
    assert startup._discard_stale_boot_guard_marker(marker, boot_id="new-boot-id") is True
    assert not marker.exists()

    # 4. Guard re-failure during recovery => immediate fail-safe stop of Broker, marker retained.
    marker.write_text(
        "version=1\nboot_id=boot-current\nservices=1\nbroker=1\n",
        encoding="utf-8",
    )
    active[startup.BROKER_UNIT] = True
    active[startup.SERVICES_UNIT] = True
    active[startup.REGISTRATION_GUARD_UNIT] = False
    calls.clear()
    assert (
        startup._resume_guard_stopped_services(
            marker,
            systemctl=fake_ctl,
            maintenance_active=lambda: False,
            broker_auth_ready=lambda: True,
            services_health_ready=lambda: True,
            boot_id="boot-current",
        )
        == "GUARD_FAILED_STOPPED"
    )
    assert marker.exists()
    assert active[startup.BROKER_UNIT] is False
    assert ("/usr/bin/systemctl", "stop", startup.BROKER_UNIT) in calls

    # 5. Guard re-failure mid-health-check (drops right after services_health_ready) => fail-safe stop, marker kept.
    active[startup.BROKER_INGRESS_GUARD_UNIT] = True
    active[startup.REGISTRATION_GUARD_UNIT] = True
    active[startup.BROKER_UNIT] = True
    active[startup.SERVICES_UNIT] = True
    calls.clear()

    def drop_guard_during_health() -> bool:
        active[startup.BROKER_INGRESS_GUARD_UNIT] = False
        return True

    assert (
        startup._resume_guard_stopped_services(
            marker,
            systemctl=fake_ctl,
            maintenance_active=lambda: False,
            broker_auth_ready=lambda: True,
            services_health_ready=drop_guard_during_health,
            boot_id="boot-current",
        )
        == "GUARD_FAILED_STOPPED"
    )
    assert marker.exists()
    assert ("/usr/bin/systemctl", "stop", startup.BROKER_UNIT) in calls

    # 6. Symlink or corrupt marker fails closed with 0 starts.
    target = tmp_path / "target-file"
    target.write_text("keep", encoding="utf-8")
    symlink_marker = tmp_path / "symlink-marker"
    symlink_marker.symlink_to(target)
    calls.clear()
    assert (
        startup._resume_guard_stopped_services(
            symlink_marker,
            systemctl=fake_ctl,
            maintenance_active=lambda: False,
            boot_id="boot-current",
        )
        == "INVALID_MARKER"
    )
    assert target.read_text(encoding="utf-8") == "keep"
    assert calls == []

    bad_marker = tmp_path / "corrupt-marker"
    bad_marker.write_text("not-valid-content\n", encoding="utf-8")
    assert (
        startup._resume_guard_stopped_services(
            bad_marker,
            systemctl=fake_ctl,
            maintenance_active=lambda: False,
            boot_id="boot-current",
        )
        == "INVALID_MARKER"
    )
    assert calls == []


def test_kf189_active_services_default_path_avoids_kicking_ha_mqtt_client(
    tmp_path: Path,
    monkeypatch,
) -> None:
    import subprocess
    import sys

    sys.path.insert(0, str(ROOT / "tools"))
    import n3w_t1_core_updater_ha_recovery_startup as startup

    marker = tmp_path / "guard-stopped"
    marker.write_text(
        "version=1\nboot_id=boot-current\nservices=1\nbroker=1\n",
        encoding="utf-8",
    )
    auth_probe_called = False

    def forbidden_auth_probe() -> bool:
        nonlocal auth_probe_called
        auth_probe_called = True
        return True

    monkeypatch.setattr(startup, "_default_broker_auth_ready", forbidden_auth_probe)

    def active_ctl(argv, **kwargs):
        return subprocess.CompletedProcess(argv, 0)

    # When services are already active, default path uses services_health_ready (LocalHost.observe_v2)
    # without running the active-connection HA client_id probe that would disconnect live HA.
    assert (
        startup._resume_guard_stopped_services(
            marker,
            systemctl=active_ctl,
            maintenance_active=lambda: False,
            services_health_ready=lambda: True,
            boot_id="boot-current",
        )
        == "CLEARED_READY"
    )
    assert auth_probe_called is False
    assert not marker.exists()


def test_kf189_cli_cancel_guard_recovery_and_active_ota_ledger_pause(
    tmp_path: Path,
    monkeypatch,
    capsys,
) -> None:
    import json
    import subprocess
    import sys

    sys.path.insert(0, str(ROOT / "tools"))
    import n3w_t1_core_updater_ha_recovery_startup as startup
    from n3w_t1_core_updater_v2_common import TX_SCHEMA_V2

    # 1. CLI --cancel-guard-recovery routes through cancel_guard_recovery_intent.
    marker = tmp_path / "guard-stopped"
    marker.write_text("version=1\nboot_id=boot-a\nservices=1\nbroker=1\n", encoding="utf-8")
    monkeypatch.setattr(startup, "_GUARD_STOPPED_SERVICES_MARKER", marker)
    monkeypatch.setattr(startup.os, "geteuid", lambda: 0)
    assert startup.cli(["--cancel-guard-recovery", "services"]) == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload == {
        "canceled": ["services"],
        "marker_present": True,
        "remaining_intents": ["broker"],
        "status": "CANCELED_PARTIAL",
    }
    assert startup.cli(["--cancel-guard-recovery"]) == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["status"] == "CANCELED_ALL"
    assert not marker.exists()

    # 2. Active V2 OTA ledger in state_root pauses guard recovery with 0 starts,
    #    and resumes automatically once the transaction reaches terminal COMMITTED.
    state_root = tmp_path / "state"
    state_root.mkdir(mode=0o700)
    upgrade = state_root / "upgrade.json"
    upgrade.write_text(
        json.dumps({"schema": TX_SCHEMA_V2, "status": "APPLYING", "phase": "ACTIVATING"}),
        encoding="utf-8",
    )
    upgrade.chmod(0o600)
    marker.write_text("version=1\nboot_id=boot-a\nservices=1\nbroker=1\n", encoding="utf-8")

    calls: list[tuple[str, ...]] = []
    active = {
        startup.BROKER_INGRESS_GUARD_UNIT: True,
        startup.REGISTRATION_GUARD_UNIT: True,
        startup.BROKER_UNIT: False,
        startup.SERVICES_UNIT: False,
    }

    def fake_ctl(argv, **kwargs):
        calls.append(tuple(argv))
        if argv[1] == "--quiet" and argv[2] == "is-active":
            return subprocess.CompletedProcess(argv, 0 if active.get(argv[3], False) else 3)
        if argv[1] == "start":
            active[argv[-1]] = True
            return subprocess.CompletedProcess(argv, 0)
        return subprocess.CompletedProcess(argv, 0)

    assert (
        startup._resume_guard_stopped_services(
            marker,
            systemctl=fake_ctl,
            state_root=state_root,
            maint_dir=tmp_path / "absent-maint",
            broker_auth_ready=lambda: True,
            services_health_ready=lambda: True,
            boot_id="boot-a",
        )
        == "PAUSED_MAINTENANCE"
    )
    assert calls == []
    assert marker.exists()

    upgrade.write_text(
        json.dumps(
            {
                "schema": TX_SCHEMA_V2,
                "status": "COMMITTED",
                "phase": "COMMITTED",
                "recovery_required": False,
            }
        ),
        encoding="utf-8",
    )
    upgrade.chmod(0o600)
    assert (
        startup._resume_guard_stopped_services(
            marker,
            systemctl=fake_ctl,
            state_root=state_root,
            maint_dir=tmp_path / "absent-maint",
            broker_auth_ready=lambda: True,
            services_health_ready=lambda: True,
            boot_id="boot-a",
        )
        == "START_REQUESTED"
    )
    assert active[startup.BROKER_UNIT] is True
    assert active[startup.SERVICES_UNIT] is True
