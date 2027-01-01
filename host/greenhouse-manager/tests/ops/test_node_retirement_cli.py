from __future__ import annotations

import json
import sqlite3
from datetime import UTC, datetime, timedelta
from io import StringIO
from pathlib import Path
from unittest.mock import Mock, patch

import pytest

from greenhouse_manager.ops.node_retirement_cli import (
    FEEDBACK_INCOMPLETE,
    FEEDBACK_RETIRED,
    FEEDBACK_RETIRED_UI_PENDING,
    classify_retirement_feedback,
    main,
)
from greenhouse_manager.runtime.config import Settings
from greenhouse_manager.runtime.credential_lifecycle import (
    CredentialLifecycleStore,
    CredentialState,
)
from greenhouse_manager.runtime.mqtt_service import ManagerMqttService
from greenhouse_manager.runtime.registration import (
    NodeIdLeaseState,
    RegistrationRegistry,
    RetirementJob,
    RetirementState,
)

HARDWARE_ID = "ghw-c6-98a316a9f2f8"
PAIRING_ID = "c83aeb0d-8f48-4a39-a34b-ea584a588475"
NODE_ID = "gh-n1-a9f2f8"
LOGICAL_LOCATION_ID = "greenhouse-bed-01"
REPLACEMENT_HARDWARE_ID = "ghw-c6-112233445566"
REPLACEMENT_PAIRING_ID = "2f4a7c9e-1d8b-4a30-9f5c-0123456789ab"
REPLACEMENT_NODE_ID = "gh-n2-445566"
NOW = datetime(2026, 12, 24, 8, 0, tzinfo=UTC)


class FakeRevoker:
    def __init__(self) -> None:
        self.calls: list[tuple[str, int]] = []

    def revoke(self, job: object, generation: int) -> None:
        self.calls.append((job.node_id, generation))


def hello(
    *,
    hardware_id: str = HARDWARE_ID,
    pairing_id: str = PAIRING_ID,
    pairing_epoch: int = 3,
) -> dict[str, object]:
    return {
        "schema": "gh.pair.hello/1",
        "pairing_id": pairing_id,
        "pairing_epoch": pairing_epoch,
        "hardware_id": hardware_id,
        "model": "greenhouse-wifi-c6",
        "fw_version": "simulator-M2.1c",
        "node_nonce": "MDEyMzQ1Njc4OWFiY2RlZjAxMjM0NTY3ODlhYmNkZWY",
        "capabilities": ["mqtt-runtime-credentials", "lcd-pairing-qr"],
        "sent_at_ms": 120345,
    }


def database(tmp_path: Path) -> Path:
    path = tmp_path / "registration.sqlite3"
    now = datetime.now(UTC)
    with RegistrationRegistry(path) as registry:
        registry.observe_hello(hello(), now=now)
        registry.approve(
            HARDWARE_ID,
            PAIRING_ID,
            node_id=NODE_ID,
            logical_location_id=LOGICAL_LOCATION_ID,
            now=now,
        )
    with CredentialLifecycleStore(path) as lifecycle:
        lifecycle.activate(
            hardware_id=HARDWARE_ID,
            node_id=NODE_ID,
            generation=2,
            now=now,
        )
    return path


def run(
    path: Path,
    *args: str,
    revoker: FakeRevoker | None = None,
    ha_ui_cleanup_verified: bool | None = None,
) -> tuple[int, object, str]:
    stdout = StringIO()
    stderr = StringIO()
    code = main(
        ["--db", str(path), *args],
        stdout=stdout,
        stderr=stderr,
        credential_revoker=revoker,
        ha_ui_cleanup_verified=ha_ui_cleanup_verified,
    )
    document = json.loads(stdout.getvalue()) if stdout.getvalue() else None
    return code, document, stderr.getvalue()


def test_retire_command_queues_durable_cleanup(tmp_path: Path) -> None:
    path = database(tmp_path)
    code, document, error = run(
        path,
        "retire",
        HARDWARE_ID,
        "--system-id",
        "greenhouse",
        "--defer-credential-revocation",
    )

    assert code == 0
    assert error == ""
    assert document["node_id"] == NODE_ID
    assert document["logical_location_id"] == LOGICAL_LOCATION_ID
    assert document["runtime_cleanup_complete"] is False
    assert document["credentials_revoked"] is False
    assert document["display_message"] == FEEDBACK_INCOMPLETE
    assert document["retirement_confirmed"] is False
    assert document["ui_cleanup_status"] == "not_applicable"


def test_retire_command_can_revoke_credentials_without_secrets_in_output(
    tmp_path: Path,
) -> None:
    path = database(tmp_path)
    revoker = FakeRevoker()

    code, document, error = run(
        path,
        "retire",
        HARDWARE_ID,
        "--system-id",
        "greenhouse",
        revoker=revoker,
    )

    assert code == 0
    assert error == ""
    assert revoker.calls == [(NODE_ID, 2)]
    assert document["credentials_revoked"] is True
    assert document["runtime_cleanup_complete"] is False
    assert document["display_message"] == FEEDBACK_INCOMPLETE
    assert document["retirement_confirmed"] is False
    assert document["ui_cleanup_status"] == "not_applicable"
    assert "password" not in json.dumps(document)
    with CredentialLifecycleStore(path) as lifecycle:
        record = lifecycle.get(HARDWARE_ID)
    assert record.node_id is None
    assert record.last_node_id == NODE_ID


class FailingRevoker:
    def revoke(self, job: object, generation: int) -> None:
        raise RuntimeError("injected revocation failure")


def test_credential_revocation_failure_is_recorded_in_outbox(tmp_path: Path) -> None:
    path = database(tmp_path)

    code, document, error = run(
        path,
        "retire",
        HARDWARE_ID,
        "--system-id",
        "greenhouse",
        revoker=FailingRevoker(),
    )

    assert code == 3
    assert document is None
    assert "injected revocation failure" in error
    with RegistrationRegistry(path) as registry:
        job = registry.list_retirement_jobs()[0]
    assert job.attempts == 1
    assert job.last_error == "credential_revocation_failed:RuntimeError"
    assert job.credentials_revoked is False

    status_code, status_doc, status_err = run(
        path,
        "status",
        str(job.retirement_id),
        "--ha-ui-cleanup-verified",
    )
    assert status_code == 0
    assert status_err == ""
    assert status_doc["display_message"] == FEEDBACK_INCOMPLETE
    assert status_doc["retirement_confirmed"] is False
    assert status_doc["ui_cleanup_status"] == "not_applicable"


def _synthetic_job(
    *,
    credentials_revoked: bool,
    runtime_cleanup_complete: bool,
    state: RetirementState,
    last_error: str | None = None,
) -> RetirementJob:
    return RetirementJob(
        retirement_id=1,
        hardware_id=HARDWARE_ID,
        pairing_id=PAIRING_ID,
        node_id=NODE_ID,
        logical_location_id=LOGICAL_LOCATION_ID,
        system_id="greenhouse",
        reason="operator_retired",
        credentials_revoked=credentials_revoked,
        credential_evidence="dynsec_client_role_deleted" if credentials_revoked else None,
        runtime_cleanup_complete=runtime_cleanup_complete,
        state=state,
        attempts=1 if last_error else 0,
        last_error=last_error,
        created_at=NOW,
        updated_at=NOW,
        completed_at=NOW if state is RetirementState.COMPLETED else None,
    )


@pytest.mark.parametrize(
    (
        "credentials_revoked",
        "runtime_cleanup_complete",
        "state",
        "ha_ui_cleanup_verified",
        "expected_message",
        "expected_confirmed",
        "expected_ui_status",
    ),
    [
        # Tier 3: incomplete revocation / runtime cleanup / non-completed state
        # NEVER claims retired even if ha_ui_cleanup_verified=True is mistakenly passed.
        (False, False, RetirementState.PENDING, None, FEEDBACK_INCOMPLETE, False, "not_applicable"),
        (False, False, RetirementState.PENDING, False, FEEDBACK_INCOMPLETE, False, "not_applicable"),
        (False, False, RetirementState.PENDING, True, FEEDBACK_INCOMPLETE, False, "not_applicable"),
        (False, True, RetirementState.COMPLETED, True, FEEDBACK_INCOMPLETE, False, "not_applicable"),
        (True, False, RetirementState.PENDING, None, FEEDBACK_INCOMPLETE, False, "not_applicable"),
        (True, False, RetirementState.PENDING, True, FEEDBACK_INCOMPLETE, False, "not_applicable"),
        (True, True, RetirementState.PENDING, True, FEEDBACK_INCOMPLETE, False, "not_applicable"),
        # Tier 2: confirmed retirement + Broker cleanup complete, HA offline/unverified
        (
            True,
            True,
            RetirementState.COMPLETED,
            None,
            FEEDBACK_RETIRED_UI_PENDING,
            True,
            "pending_confirmation",
        ),
        (
            True,
            True,
            RetirementState.COMPLETED,
            False,
            FEEDBACK_RETIRED_UI_PENDING,
            True,
            "pending_confirmation",
        ),
        # Tier 1: confirmed retirement + explicit read-only HA UI cleanup verification
        (True, True, RetirementState.COMPLETED, True, FEEDBACK_RETIRED, True, "verified"),
    ],
)
def test_kf195_three_tier_feedback_matrix_and_anti_inference(
    credentials_revoked: bool,
    runtime_cleanup_complete: bool,
    state: RetirementState,
    ha_ui_cleanup_verified: bool | None,
    expected_message: str,
    expected_confirmed: bool,
    expected_ui_status: str,
) -> None:
    job = _synthetic_job(
        credentials_revoked=credentials_revoked,
        runtime_cleanup_complete=runtime_cleanup_complete,
        state=state,
    )
    feedback = classify_retirement_feedback(
        job,
        ha_ui_cleanup_verified=ha_ui_cleanup_verified,
    )
    assert feedback == {
        "display_message": expected_message,
        "retirement_confirmed": expected_confirmed,
        "ui_cleanup_status": expected_ui_status,
    }


def test_kf195_cli_commands_preserve_keys_and_feedback_tiers(tmp_path: Path) -> None:
    path = database(tmp_path)
    revoker = FakeRevoker()

    # 1. Deferred retire -> Tier 3 ("停用尚未完成")
    code, retired_doc, err = run(
        path,
        "retire",
        HARDWARE_ID,
        "--system-id",
        "greenhouse",
        "--defer-credential-revocation",
    )
    assert code == 0 and err == ""
    retirement_id = retired_doc["retirement_id"]
    for legacy_key in (
        "retirement_id",
        "hardware_id",
        "pairing_id",
        "node_id",
        "logical_location_id",
        "system_id",
        "reason",
        "credentials_revoked",
        "credential_evidence",
        "runtime_cleanup_complete",
        "state",
        "attempts",
        "last_error",
        "created_at",
        "updated_at",
        "completed_at",
    ):
        assert legacy_key in retired_doc
    assert retired_doc["display_message"] == FEEDBACK_INCOMPLETE

    # 2. revoke-credentials -> revoked, Broker cleanup still pending -> Tier 3
    code, revoked_doc, err = run(
        path,
        "revoke-credentials",
        str(retirement_id),
        "--ha-ui-cleanup-verified",
        revoker=revoker,
    )
    assert code == 0 and err == ""
    assert revoked_doc["credentials_revoked"] is True
    assert revoked_doc["runtime_cleanup_complete"] is False
    assert revoked_doc["display_message"] == FEEDBACK_INCOMPLETE
    assert revoked_doc["ui_cleanup_status"] == "not_applicable"

    # 3. Complete Broker runtime cleanup -> default status & list return Tier 2
    with RegistrationRegistry(path) as registry:
        registry.mark_runtime_cleanup_complete(retirement_id, now=NOW)

    code, status_unverified, err = run(path, "status", str(retirement_id))
    assert code == 0 and err == ""
    assert status_unverified["state"] == "completed"
    assert status_unverified["display_message"] == FEEDBACK_RETIRED_UI_PENDING
    assert status_unverified["retirement_confirmed"] is True
    assert status_unverified["ui_cleanup_status"] == "pending_confirmation"

    code, list_unverified, err = run(path, "list")
    assert code == 0 and err == ""
    assert len(list_unverified) == 1
    assert list_unverified[0]["display_message"] == FEEDBACK_RETIRED_UI_PENDING

    # 4. Explicit --ha-ui-cleanup-verified (both after and before subcommand) -> Tier 1
    code, status_verified_after, err = run(
        path, "status", str(retirement_id), "--ha-ui-cleanup-verified"
    )
    assert code == 0 and err == ""
    assert status_verified_after["display_message"] == FEEDBACK_RETIRED
    assert status_verified_after["ui_cleanup_status"] == "verified"

    code, list_verified_before, err = run(path, "--ha-ui-cleanup-verified", "list")
    assert code == 0 and err == ""
    assert list_verified_before[0]["display_message"] == FEEDBACK_RETIRED

    # 5. confirm-isolated on already-completed job respects verified vs default unverified
    code, iso_default, err = run(
        path,
        "confirm-isolated",
        str(retirement_id),
        "--evidence",
        "broker_acl_audit",
        "--credentials-revoked-externally",
        "--private-ingress-disabled",
    )
    assert code == 0 and err == ""
    assert iso_default["display_message"] == FEEDBACK_RETIRED_UI_PENDING

    code, iso_verified, err = run(
        path,
        "confirm-isolated",
        str(retirement_id),
        "--evidence",
        "broker_acl_audit",
        "--credentials-revoked-externally",
        "--private-ingress-disabled",
        ha_ui_cleanup_verified=True,
    )
    assert code == 0 and err == ""
    assert iso_verified["display_message"] == FEEDBACK_RETIRED


@patch("greenhouse_manager.runtime.mqtt_service.mqtt.Client")
def test_kf195_online_6_to_0_and_offline_ha_restart_resend_flows(
    client_class: object,
    tmp_path: Path,
) -> None:
    path = database(tmp_path)
    revoker = FakeRevoker()

    # Step 1: Retire & revoke credentials via CLI
    code, doc, err = run(
        path,
        "retire",
        HARDWARE_ID,
        "--system-id",
        "greenhouse",
        revoker=revoker,
    )
    assert code == 0 and err == ""
    retirement_id = doc["retirement_id"]
    assert doc["display_message"] == FEEDBACK_INCOMPLETE

    # Step 2: Simulate Broker retained topics (2 discovery + 3 state) and
    # HA entity table (6 entities) during online vs offline cleanup.
    broker_retained: dict[str, bytes] = {
        f"homeassistant/device/{NODE_ID}/config": b'{"dev":{"ids":["gh-n1-a9f2f8"]}}',
        f"homeassistant/binary_sensor/{NODE_ID}_connectivity/config": b'{"name":"conn"}',
        f"gh/v1/greenhouse/state/{NODE_ID}/telemetry": b'{"air_temperature_c":26.5}',
        f"gh/v1/greenhouse/state/{NODE_ID}/availability": b"online",
        f"gh/v1/greenhouse/state/{NODE_ID}/diagnostic": b'{"rssi":-60}',
    }
    ha_online_entities = {f"sensor.{NODE_ID}_{idx}": "26.5" for idx in range(6)}
    ha_offline_entities = {f"sensor.{NODE_ID}_{idx}": "26.5" for idx in range(6)}

    def broker_publish(topic: str, payload: bytes = b"", qos: int = 0, retain: bool = False):
        if retain:
            if payload == b"":
                broker_retained.pop(topic, None)
            else:
                broker_retained[topic] = payload
        # Online HA receives discovery tombstone live -> 6 -> 0 entities
        if topic == f"homeassistant/device/{NODE_ID}/config" and payload == b"":
            ha_online_entities.clear()
        # Offline HA misses empty retained publish -> after restart, 6 remain unavailable
        info = Mock(rc=0)
        info.is_published.return_value = True
        return info

    client = client_class.return_value
    client.publish.side_effect = broker_publish

    service = ManagerMqttService(
        Settings(
            system_id="greenhouse",
            pairing_intake_enabled=False,
            pairing_db_path=str(path),
        )
    )
    try:
        service._process_retirement_jobs()
        # Broker has zero retained messages across all 5 topics
        assert broker_retained == {}

        # Online HA 6 -> 0 readback confirmed -> Tier 1 ("设备已停用")
        assert len(ha_online_entities) == 0
        code, online_doc, _ = run(
            path,
            "status",
            str(retirement_id),
            ha_ui_cleanup_verified=(len(ha_online_entities) == 0),
        )
        assert code == 0
        assert online_doc["display_message"] == FEEDBACK_RETIRED
        assert online_doc["ui_cleanup_status"] == "verified"

        # Offline HA restart + empty-config resend: 6 entities remain unavailable
        for entity_id in list(ha_offline_entities):
            ha_offline_entities[entity_id] = "unavailable"
        broker_publish(f"homeassistant/device/{NODE_ID}/config", b"", qos=1, retain=True)
        service._process_retirement_jobs()
        assert broker_retained == {}
        assert len(ha_offline_entities) == 6

        # Even with 0 Broker retained messages and reconnect/resend, offline HA
        # MUST report Tier 2 ("设备已停用，界面清理待确认") — never auto-promoted!
        code, offline_default, _ = run(path, "status", str(retirement_id))
        assert code == 0
        assert offline_default["display_message"] == FEEDBACK_RETIRED_UI_PENDING
        assert offline_default["ui_cleanup_status"] == "pending_confirmation"

        code, offline_explicit, _ = run(
            path,
            "status",
            str(retirement_id),
            ha_ui_cleanup_verified=(len(ha_offline_entities) == 0),
        )
        assert code == 0
        assert offline_explicit["display_message"] == FEEDBACK_RETIRED_UI_PENDING
        assert offline_explicit["ui_cleanup_status"] == "pending_confirmation"

        # Stale telemetry replay for retired node MUST be rejected; no old data replayed
        client.publish.reset_mock()
        stale_msg = Mock(
            topic=f"gh/v1/greenhouse/state/{NODE_ID}/telemetry",
            payload=json.dumps(
                {
                    "schema": "gh.telemetry/1",
                    "node_id": NODE_ID,
                    "boot_id": "boot_01J2A6Q9T8W4",
                    "seq": 9,
                    "uptime_ms": 9000,
                    "sampled_at": "2026-12-24T08:00:00Z",
                    "received_at": "2026-12-24T08:00:00.000Z",
                    "cap_hash": "sha256:3e19f73d5c27a84b",
                    "fw_version": "simulator-M2.1c",
                    "measurements": {"air_temperature_c": 25.0},
                    "quality": {"air_temperature_c": "ok"},
                    "power": {
                        "source": "main",
                        "battery_v": None,
                        "battery_pct": None,
                        "low": False,
                    },
                }
            ).encode("utf-8"),
        )
        service._on_message(client, None, stale_msg)
        client.publish.assert_not_called()
        assert broker_retained == {}
    finally:
        assert service.registration_registry is not None
        service.registration_registry.close()

    # Revoked credential lifecycle stays REVOKED (never restored)
    with CredentialLifecycleStore(path) as lifecycle:
        cred = lifecycle.get(HARDWARE_ID)
    assert cred.state is CredentialState.REVOKED
    assert cred.node_id is None
    assert cred.last_node_id == NODE_ID


def test_kf195_history_attribution_preserved_and_same_name_repairing_clean(
    tmp_path: Path,
) -> None:
    path = database(tmp_path)
    revoker = FakeRevoker()

    # Retire and complete cleanup for original hardware at LOGICAL_LOCATION_ID
    code, retired_doc, err = run(
        path,
        "retire",
        HARDWARE_ID,
        "--system-id",
        "greenhouse",
        revoker=revoker,
    )
    assert code == 0 and err == ""
    retirement_id = retired_doc["retirement_id"]
    with RegistrationRegistry(path) as registry:
        registry.mark_runtime_cleanup_complete(retirement_id, now=NOW)
        assert registry.node_id_lease_state(NODE_ID) is NodeIdLeaseState.RETIRED

        # Re-pair a replacement device at the SAME logical_location_id ("greenhouse-bed-01")
        later = NOW + timedelta(minutes=5)
        registry.observe_hello(
            hello(
                hardware_id=REPLACEMENT_HARDWARE_ID,
                pairing_id=REPLACEMENT_PAIRING_ID,
                pairing_epoch=1,
            ),
            now=later,
        )
        replacement = registry.approve(
            REPLACEMENT_HARDWARE_ID,
            REPLACEMENT_PAIRING_ID,
            node_id=REPLACEMENT_NODE_ID,
            logical_location_id=LOGICAL_LOCATION_ID,
            now=later,
        )
        assert replacement.node_id == REPLACEMENT_NODE_ID
        assert replacement.logical_location_id == LOGICAL_LOCATION_ID
        assert registry.node_id_lease_state(REPLACEMENT_NODE_ID) is NodeIdLeaseState.ACTIVE
        # Old node_id lease stays RETIRED; old ingress remains blocked
        assert registry.node_id_lease_state(NODE_ID) is NodeIdLeaseState.RETIRED
        assert registry.is_node_id_ingress_allowed(NODE_ID) is False
        assert registry.is_node_id_ingress_allowed(REPLACEMENT_NODE_ID) is True

    # Historical attribution in registration_node_history keeps both closed old
    # assignment and active new assignment without overwriting history.
    with sqlite3.connect(str(path)) as conn:
        conn.row_factory = sqlite3.Row
        rows = conn.execute(
            """
            SELECT hardware_id, node_id, logical_location_id, released_at, retirement_event_id
            FROM registration_node_history
            ORDER BY rowid
            """
        ).fetchall()
    assert len(rows) == 2
    old_row, new_row = rows
    assert old_row["hardware_id"] == HARDWARE_ID
    assert old_row["node_id"] == NODE_ID
    assert old_row["logical_location_id"] == LOGICAL_LOCATION_ID
    assert old_row["released_at"] is not None
    assert old_row["retirement_event_id"] is not None
    assert new_row["hardware_id"] == REPLACEMENT_HARDWARE_ID
    assert new_row["node_id"] == REPLACEMENT_NODE_ID
    assert new_row["logical_location_id"] == LOGICAL_LOCATION_ID
    assert new_row["released_at"] is None

    # Original credentials remain revoked (never revived by same-name re-pairing)
    with CredentialLifecycleStore(path) as lifecycle:
        old_cred = lifecycle.get(HARDWARE_ID)
    assert old_cred.state is CredentialState.REVOKED

    # Original retirement record feedback stays intact via CLI
    code, status_doc, err = run(path, "status", str(retirement_id))
    assert code == 0 and err == ""
    assert status_doc["display_message"] == FEEDBACK_RETIRED_UI_PENDING
    assert status_doc["logical_location_id"] == LOGICAL_LOCATION_ID
