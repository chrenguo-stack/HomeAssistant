"""Fixed trial controller, commit and rollback recovery."""

from __future__ import annotations

import os
import re
import subprocess
import sys
import time
from collections.abc import Callable
from dataclasses import asdict
from pathlib import Path
from typing import Any

import n3w_t1_core_updater_bootstrap as launcher
import n3w_t1_core_updater_startup_contract as ledger
import n3w_t1_core_updater_systemd as systemd


def delegate_controlled_unit(
    unit: str,
    *,
    use_sudo: bool = False,
    query_runner: Callable[[list[str], float], subprocess.CompletedProcess[str]] | None = None,
) -> dict[str, Any]:
    """PROD-FIX-01 / R2-01: Delegate manual CLI controller requests to the controlled systemd unit."""
    if os.geteuid() != 0:
        raise ledger.BootstrapError("updater_controller_requires_root")
    res = systemd._run_systemctl_control(
        ["start", unit], timeout_s=systemd.CONTROLLER_WAIT_SECONDS, use_sudo=use_sudo, query_runner=query_runner, unit=unit,
    )
    if res.returncode != 0:
        raise ledger.BootstrapError(
            "updater_controlled_unit_start_failed",
            details={"unit": unit, "rc": res.returncode},
        )
    return {"delegated": True, "unit": unit}


# ---------------------------------------------------------------------------
# V3.1 §2.4 Commit & Independent 4-Step Recovery (no maintenance_lock in recovery)
# ---------------------------------------------------------------------------

def _write_installed_slot(root: Path, directory: int, record: dict, slot: ledger.Slot) -> None:
    installed = launcher._validated_installation(directory, record, repairing=True)
    highest = installed["highest_accepted_version"]
    if ledger._version(slot.version) > ledger._version(highest):
        highest = slot.version
    with ledger.writing(record["trial"]["transaction_id"]):
        ledger._write_record(root, directory, ledger.INSTALLED_RECORD, {
            **installed,
            "updater_version": slot.version,
            "updater_pyz_sha256": slot.pyz_sha256,
            "highest_accepted_version": highest,
        })


def _result(state, outcome, tx=None, reason=None, *, required=False, **extra):
    return {
        "logical_state": state, "outcome": outcome, "transaction_id": tx,
        "reason": reason, "recovery_required": required, **extra,
    }


def _revoke_failed_activation_for_recovery(
    root: Path,
    *,
    expected_record: dict,
    now: int | None = None,
) -> None:
    """Revoke failed trial in-place (keeping trial non-None) so independent recovery.service runs Steps 2-4."""
    with launcher._locked_state(root, timeout_s=2.0) as directory:
        current = launcher._required_activation(directory)
        binding = ledger.binding(expected_record)
        if not current["trial"] or ledger.binding(current) != binding:
            raise ledger.BootstrapError("updater_trial_state_changed")
        # Revocation alone tolerates a launcher cut between handoff and ledger writes.
        try:
            value = ledger.read_volatile(root, "handoff")
        except (ledger.BootstrapError, OSError) as error:
            raise ledger.BootstrapError(
                "updater_trial_handoff_missing", details={"restart_forbidden": True},
            ) from error
        prefix = binding + " "
        if not value or not value.startswith(prefix) or not re.fullmatch(
            r"consuming|[1-9][0-9]*:[01]", value[len(prefix):],
        ):
            raise ledger.BootstrapError("updater_trial_handoff_missing", details={"restart_forbidden": True})
        installed = launcher._validated_installation(directory, current, repairing=True)
        with ledger.writing(current["trial"]["transaction_id"]):
            launcher._raise_watermark(root, directory, installed, ledger.Slot.read(current["trial"]["candidate"]))
        _revoke_trial_v2_locked(root, directory, current, now=now)


def _finish_recovery(
    root: Path,
    releases: Path,
    runtime: systemd.HostRuntime,
    *,
    force: bool = False,
    expected_tx_id: str | None = None,
    boot_sha256: str | None = None,
    now: int | None = None,
    expected_unit: str = systemd._DEFAULT_UNIT,
) -> dict[str, Any]:
    """V3.1 §2.4 4-step rollback (NEVER acquires maintenance_lock, NEVER clears trial early)."""
    effective_unit = (
        runtime.recovery_unit
        if expected_unit == systemd._DEFAULT_UNIT
        else expected_unit
    )
    # PROD-FIX-01: Enforce recovery controller unit identity BEFORE any state read/write or restart.
    systemd._require_controller_unit(effective_unit)

    # Step 1 (short state_dir_lock): inspect, bind tx_id, revoke in-place keeping trial.
    with launcher._locked_state(root, timeout_s=2.0) as directory:
        record = launcher._required_activation(directory)
        trial = record["trial"]
        state = ledger.derive_logical_state(record)
        tx_id = trial["transaction_id"] if trial else None
        if expected_tx_id is not None and tx_id != expected_tx_id:
            return _result(state, "STALE_TX_IGNORED", expected_tx_id, "transaction_changed", required=bool(trial))
        if trial is None:
            launcher._validated_installation(directory, record)
            pending = ledger.pending_handoff(root)
            if pending:
                print("updater_terminal_sync_unconfirmed", pending, file=sys.stderr)
                return _result(state, "READ_ONLY", pending, "updater_terminal_sync_unconfirmed", required=True)
            idle_accepted = ledger.Slot.read(record["accepted"])
        elif not force and launcher._trial_live_v2(trial, boot_sha256, now):
            launcher._validated_installation(directory, record)
            return _result(state, "WAITING", tx_id, "live_trial", required=True)
        else:
            installed = launcher._validated_installation(directory, record, repairing=True)
            with ledger.writing(trial["transaction_id"]):
                launcher._raise_watermark(root, directory, installed, ledger.Slot.read(trial["candidate"]))
            revoked_record = _revoke_trial_v2_locked(root, directory, record, now=now)
            accepted = ledger.Slot.read(revoked_record["accepted"])
            accepted_path = launcher._verified_pyz(releases, accepted)

    if trial is None:
        available, reason = launcher._check_accepted_slot(releases, idle_accepted)
        if reason:
            print(reason, file=sys.stderr)
        return _result(state, "NOOP", reason=reason, accepted_slot_available=available, accepted_slot_error=reason)

    # Step 2 (outside locks): check for any late/in-flight systemd jobs or transitional state on
    # ipc_unit BEFORE considering is_ipc_already_healthy(). Whenever any pending job/transition is
    # observed (or uncertain), NEVER skip restart — serialize recovery through controlled_restart_ipc().
    identity = None
    if not runtime.ipc_has_inflight_job_or_transition():
        identity = runtime.is_ipc_already_healthy(accepted_path)
    if identity is None:
        switch = runtime.controlled_restart_ipc(
            root, caller_role="recovery", expected_tx_id=tx_id, expected_unit=effective_unit,
        )
        if not switch.get("restarted"):
            with launcher._locked_state(root, timeout_s=2.0) as directory:
                current = launcher._required_activation(directory)
                return _result(ledger.derive_logical_state(current), "STALE_TX_IGNORED", tx_id,
                               "transaction_changed", required=launcher.record_has_active_trial(current))

    # Step 3 (outside locks): verify accepted slot & official IPC health/identity.
    runtime.verify_slot(accepted_path)
    identity = runtime.verify_ipc(accepted_path)

    # Step 4 (short state_dir_lock, ZERO systemctl): verify tx still matches, reconcile installed,
    # locally re-check accepted process, clear trial=None + dir_fsync.
    with launcher._locked_state(root, timeout_s=2.0) as directory:
        current = launcher._required_activation(directory)
        if current != revoked_record:
            raise ledger.BootstrapError("updater_trial_state_changed")
        _write_installed_slot(root, directory, current, accepted)
        runtime.require_same_process(launcher._verified_pyz(releases, accepted), identity)
        cleared = {
            "schema": ledger.ACTIVATION_SCHEMA_V2,
            "accepted": current["accepted"],
            "consumed_authorizations": current["consumed_authorizations"],
            "trial": None,
        }
        ledger._validate_activation_v2(cleared)
        with ledger.writing(tx_id):
            ledger._write_record_staged(root, directory, ledger.ACTIVATION_RECORD, cleared)
        # Only this verified recovery may acknowledge the matching transaction.
        ledger.finish_handoff(root, current, rollback=True)

    return _result(ledger.STATE_NORMAL, "ROLLED_BACK", tx_id, accepted_slot_available=True, accepted_slot_error=None)


def activate_trial(
    root: Path,
    releases: Path,
    runtime: systemd.HostRuntime,
    *,
    host_root: Path = Path("/"),
    expected_tx_id: str | None = None,
    expected_unit: str = systemd._DEFAULT_UNIT,
    boot_sha256: str | None = None,
    now: int | None = None,
) -> dict[str, Any]:
    """Activate an armed one-time trial ticket without holding long-lived locks.

    - PROD-FIX-01: Verifies activation controller unit cgroup BEFORE any state mutation or restart.
    - Reads PENDING_TRIAL under short state_dir_lock (no Switch lock, no Controller lock).
    - Pre-verifies candidate slot outside locks.
    - Requests controlled IPC restart outside locks (launcher consumes 1->0 once).
    - Verifies candidate IPC health & identity outside locks.
    - Commit under the short lock after a local process and grant check.
    - On failure revoke and delegate recovery to the independent controller.
    """
    effective_unit = (
        runtime.activate_unit
        if expected_unit == systemd._DEFAULT_UNIT
        else expected_unit
    )
    # PROD-FIX-01: Enforce activation controller unit identity BEFORE any state read/write or restart.
    systemd._require_controller_unit(effective_unit)

    with launcher._locked_state(root, timeout_s=2.0) as directory:
        record = launcher._required_activation(directory)
        if ledger.derive_logical_state(record) != ledger.STATE_PENDING_TRIAL:
            raise ledger.BootstrapError("updater_trial_not_armed")
        trial = record["trial"]
        if expected_tx_id is not None and trial["transaction_id"] != expected_tx_id:
            raise ledger.BootstrapError("updater_trial_state_changed")
        if not launcher._trial_live_v2(trial, boot_sha256, now):
            raise ledger.BootstrapError("updater_trial_expired")
        launcher._validated_installation(directory, record)
        accepted = ledger.Slot.read(record["accepted"])
        ledger._verify_trial_authorization_binding_locked(directory, record, accepted)
        target = ledger.Slot.read(trial["candidate"])
        ledger.require_handoff(root, record)
        previous_path = launcher._verified_pyz(releases, accepted)
        tx_id = trial["transaction_id"]

    def _handle_activation_failure(cause: str) -> dict[str, Any]:
        _revoke_failed_activation_for_recovery(root, expected_record=record, now=now)
        runtime.trigger_recovery_unit()
        # A successful systemctl job can also mean WAITING or NOOP. Demand
        # the independent controller's exact health + durable rollback receipt.
        with launcher._locked_state(root, timeout_s=2.0) as directory:
            final = launcher._required_activation(directory)
            launcher._validated_installation(directory, final)
            proved = (
                final["trial"] is None and final["accepted"] == record["accepted"]
                and final["consumed_authorizations"] == record["consumed_authorizations"]
                and ledger.read_volatile(root, "handoff") == "rolled " + ledger.binding(record)
                and launcher._verified_pyz(releases, accepted) == previous_path
            )
        outcome = "ROLLED_BACK" if proved else "FAILED"
        return _result(ledger.derive_logical_state(final), outcome, tx_id, cause,
                       required=not proved, delegated_recovery=True)

    try:
        candidate_path = launcher._verified_pyz(releases, target)
        if runtime.verify_slot(candidate_path) != runtime.verify_slot(previous_path):
            raise ledger.BootstrapError("updater_slot_business_status_changed")

        switch = runtime.controlled_restart_ipc(
            root, caller_role="activate", expected_tx_id=tx_id, expected_unit=effective_unit,
        )
        if not switch.get("restarted"):
            raise ledger.BootstrapError("updater_trial_state_changed", details=switch)

        identity = runtime.verify_ipc(candidate_path)

        # Short state_dir_lock commit (ZERO systemctl!).
        with launcher._locked_state(root, timeout_s=2.0) as directory:
            current = launcher._required_activation(directory)
            if current["trial"] is None:
                raise ledger.BootstrapError("updater_trial_state_changed")
            cur_trial = current["trial"]
            if (
                cur_trial["transaction_id"] != tx_id
                or ledger.Slot.read(cur_trial["candidate"]) != target
                or ledger.Slot.read(current["accepted"]) != accepted
                or cur_trial["remaining_attempts"] != 0
            ):
                raise ledger.BootstrapError("updater_trial_state_changed")
            if not launcher._trial_live_v2(cur_trial, boot_sha256, now):
                raise ledger.BootstrapError("updater_trial_expired")
            ledger.require_handoff(root, current)
            launcher._validated_installation(directory, current)
            ledger._verify_trial_authorization_binding_locked(directory, current, accepted)
            runtime.require_same_process(launcher._verified_pyz(releases, target), identity)
            _write_installed_slot(root, directory, current, target)
            runtime.require_same_process(launcher._verified_pyz(releases, target), identity)
            if not launcher._trial_live_v2(cur_trial, boot_sha256, now):
                raise ledger.BootstrapError("updater_trial_expired")
            committed = {
                "schema": ledger.ACTIVATION_SCHEMA_V2,
                "accepted": asdict(target),
                "consumed_authorizations": current["consumed_authorizations"],
                "trial": None,
            }
            ledger._validate_activation_v2(committed)

            def _pre_commit_replace_check() -> None:
                ledger._verify_trial_authorization_binding_locked(directory, current, accepted)
                # Uses already-verified candidate_path without re-hashing the .pyz archive on disk.
                runtime.require_same_process(candidate_path, identity)
                if not launcher._trial_live_v2(cur_trial, boot_sha256, now):
                    raise ledger.BootstrapError("updater_trial_expired")

            with ledger.writing(tx_id):
                ledger._write_record_staged(
                    root, directory, ledger.ACTIVATION_RECORD, committed,
                    pre_replace_check=_pre_commit_replace_check,
                )
            ledger.finish_handoff(root, current)
    except ledger.BootstrapError as error:
        if error.details.get("restart_forbidden") or error.code.startswith("updater_persist_"):
            raise
        if isinstance(error.__cause__, subprocess.TimeoutExpired):
            return _handle_activation_failure("updater_runtime_command_timeout")
        return _handle_activation_failure(error.code)
    except FileNotFoundError:
        return _handle_activation_failure("updater_slot_missing")

    return _result(ledger.STATE_NORMAL, "COMMITTED", tx_id)


def resume_recovery(
    root: Path,
    releases: Path,
    runtime: systemd.HostRuntime,
    *,
    force: bool = False,
    expected_tx_id: str | None = None,
    boot_sha256: str | None = None,
    now: int | None = None,
    expected_unit: str = systemd._DEFAULT_UNIT,
) -> dict[str, Any]:
    """Independent recovery entrypoint (NEVER waits for maintenance_lock).

    - PROD-FIX-01: Enforces recovery controller unit cgroup identity by default.
    - force=False: periodic timer mode; only revokes expired/cross-boot/already-revoked trials.
    - force=True: explicit manual forced recovery; revokes immediately regardless of deadline.
    """
    try:
        result = _finish_recovery(
            root, releases, runtime, force=force, expected_tx_id=expected_tx_id,
            boot_sha256=boot_sha256, now=now, expected_unit=expected_unit,
        )
    except ledger.StateLockBusy as error:
        ledger.report_contention(root, error)
        return _result(None, "DEFERRED_BUSY", expected_tx_id, "state_dir_lock", required=True)
    ledger.report_contention(root, None)
    return result


def _revoke_trial_v2_locked(
    root: Path,
    directory: int,
    record: dict,
    *,
    now: int | None = None,
) -> dict:
    trial = record["trial"]
    assert trial is not None
    current_now = int(time.monotonic()) if now is None else int(now)
    tight_deadline = min(trial["deadline_monotonic"], max(1, current_now - 1))
    if trial["remaining_attempts"] == 0 and trial["deadline_monotonic"] == tight_deadline:
        # Ensure directory durability barrier even when already revoked.
        try:
            os.fsync(directory)
        except OSError as error:
            raise ledger.BootstrapError(
                "updater_persist_failed_dir_fsync",
                details={"stage": "dir_fsync", "errno": error.errno, "file": ledger.ACTIVATION_RECORD,
                         "transaction_id": trial["transaction_id"]},
            ) from error
        return record
    revoked = {
        **record,
        "trial": {
            **trial,
            "remaining_attempts": 0,
            "deadline_monotonic": tight_deadline,
        },
    }
    ledger._validate_activation_v2(revoked)
    ledger._write_record_staged(root, directory, ledger.ACTIVATION_RECORD, revoked)
    return revoked


def check_trial_slot(state_root: Path, releases: Path) -> dict:
    """Check that the armed candidate ticket is eligible to start without launching it."""
    with launcher._locked_state(state_root) as directory:
        record = launcher._required_activation(directory)
        if ledger.derive_logical_state(record) != ledger.STATE_PENDING_TRIAL:
            raise ledger.BootstrapError("updater_trial_not_armed")
        trial = record["trial"]
        if not launcher._trial_live_v2(trial):
            raise ledger.BootstrapError("updater_trial_expired")
        launcher._validated_installation(directory, record)
        ledger._verify_trial_authorization_binding_locked(directory, record, ledger.Slot.read(record["accepted"]))
        ledger.require_handoff(state_root, record)
        target = ledger.Slot.read(trial["candidate"])
        launcher._verified_pyz(releases, target)
        return {
            "logical_state": ledger.STATE_PENDING_TRIAL,
            "transaction_id": trial["transaction_id"],
            "updater_version": target.version,
            "updater_pyz_sha256": target.pyz_sha256,
            "remaining_attempts": trial["remaining_attempts"],
        }
