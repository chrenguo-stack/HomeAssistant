# R8V13-07 U11 Pending-Acceptance Reentry Dual-Bug Root Cause, Source Repair & Live Physical Closure (2026-11-26)

```text
TASK_ID=R8V13-07
KNOWN_FAILURE_ID=KF-155
KF_STATUS=GUARDED
TARGET_REPOSITORY=chrenguo-stack/HomeAssistant_Anti
BASE_BRANCH=review/t1-ota-r8-existing-tx-predecessor-prep-20261123
BASE_HEAD_SHA=b42fd47125f4641827f3ac9dd90ce6f98b476693
REPAIR_BRANCH=fix/r8v13-07-u11-pending-acceptance-reentry-20261126
SOURCE_REPAIR_COMMIT=c47d24294306be1b121aaadaf7c03f3d144e46b4
SOURCE_REPAIR_MANIFEST_SHA256=48d4ccd69f512bd21b5a7600cba583e035433113006d7280f0251f83c31e596a
CANDIDATE_HA_RECOVERY_PYZ_SHA256=507b23c92fcd853fa06340c713e247da28bcce5c572e466bae8ba3bcff029bd0
CANDIDATE_HA_RECOVERY_PYZ_SIZE_BYTES=502850
OLD_LIVE_HA_RECOVERY_PYZ_SHA256=807110108df6580328e9ecde2ea18321c199b07caab4fb1c087f81d8df1b7cd2
TEN_NON_PYZ_PAYLOADS_BYTE_IDENTICAL=true
REPLACEMENT_EXECUTOR_COMMIT=25bd01ad36f99475e39abb1bddc8625e6a8d27cc
REPLACEMENT_EXECUTOR_SHA256=d93f6782c668a0c47979ace5b3f7fa07ae984ab48bde51d92a6d105858f6aadf
T1_DEPLOYMENT_EXECUTED=true
LIVE_REPLACEMENT_RESULT=R8V13_07_U11_PYZ_REPLACEMENT_PASS
LIVE_OBSERVE_RESULT=R8V13_07_U11_OBSERVE_PASS
FINAL_TX_STATUS=COMMITTED
FINAL_TX_PHASE=U13A_COMMITTED
FINAL_TX_FILE_SHA256=7de77da1a77b68d2cebd2e4fb66cfd437af454daed6af8e7310307b9bffbb94c
FINAL_TX_ATTEMPTS=2
R8V13_08_AUTO_ADVANCE=false
SECRET_VALUES_INCLUDED=false
```

## 1. Sanitized Live Physical Progression Archive (Steps 3–5, 2026-11-26)

The following live spare-T1 execution facts from the preceding session are archived here to satisfy `docs/development/development-artifact-archive-rules.md` (`UNARCHIVED_CRITICAL_RESULT_COUNT=0`):

- **Target host (sanitized)**: spare T1, SSH ED25519 host key fingerprint `SHA256:LmyuK0O6XX0IGPpTtBdaa/WEQgd7Msr0Swv4hubkqQE` (LAN address kept private via operator environment variable `N3W_T1_SSH_TARGET`).
- **Step 3 — Fresh read-only rebind**: `PASS` (15/15 checks matched).
- **Step 4 — Pin Refresh V2 + INSTALL intent**: single-execution `PASS`. Atomically updated Release Pin (SHA256 `809cefe4e22181286be5af6fcc315690c0c29c3aad313396a7e2b696aaac668e`, expiry `1795698764`) and submitted INSTALL intent, advancing transaction `86b2fb28429672f6bd27269a62549d774e50814e1e428d6a79a8de531eb0cea0` to `U5_INSTALL_REQUESTED_REVALIDATING`.
- **Step 5 — Install Reentry V1**:
  - Issued fresh Install Authority (SHA256 `db407c521f8605eaf9e85785b0808f3fdc78ecf1ab576d10e3ac0877f08dbde7`).
  - `PRODUCT_WORKER_DISPATCH_1` (`RC=0`) completed U5→U11 cutover (`2026.10.0` image loaded and started) and Attempt 1 (`EVIDENCE_UNAVAILABLE` with persisted `retry_after_unix=1795679171`).
  - `PRODUCT_WORKER_DISPATCH_2` (`RC=1`) and subsequent 30-second timer ticks consistently returned `RECOVERY_STARTUP_NEEDS_REVIEW` with `failure_reason=ha_usb_target_acceptance_invalid`.
- **Frozen live state captured at stop**:
  - Transaction ID: `86b2fb28429672f6bd27269a62549d774e50814e1e428d6a79a8de531eb0cea0`
  - Transaction file SHA256: `5b165ed482588bf6e5dba5a017e5a85542378e1dc20e91a88f0d53ea7709a530`
  - Core fields: `status="ACTIVE"`, `phase="U11_TARGET_INSTALLED_STARTED"`, `failure_code=null`, `recovery_required=false`, `authorization_claimed=true`, `authorization_consumed=true`, `authorization_id_sha256="ce90b8725e3849209ad6a2efbacff83f404db467160864e4450eb983bfea17fd"`, `predecessor_release_observed=true`, `target_loaded_image_id="sha256:c261fa53f30508951833492ba2a19af6cfbb6aa8f2806b531d8f5c6599265306"`, `target_activation="WRITES_POSSIBLE"`.
  - `target_acceptance`: `rule="HA_IMPACT_V1"`, `attempts=1`, `monitoring_method="MAINTENANCE_SELF_TEST_V1"`, `last_attempt_verdicts={"monitoring_path":"EVIDENCE_UNAVAILABLE","protected_data":"EVIDENCE_UNAVAILABLE"}`, `retry_after_unix=1795679171`, `baseline` + `data_sample` (`history` + `pairing`, canonical hash matching `baseline.protected_data`).
  - Running containers: `n3wfc4-homeassistant-1` (`local/n3w-homeassistant:2026.10.0-0c73235a`), `n3wfc4-manager-1` (`local/greenhouse-manager:fresh-1cae18039eee`), `n3wfc4-broker-1` (`local/n3w-mosquitto:2.1.2-3184566d`).
  - Bound USB: UUID `b72ac2fc-79a0-4fb8-888e-f35b0114f959`, mounted at `/mnt/n3w-ha-r8-predecessor` (~17.1 GiB free).
  - Live `/opt/n3w-t1-core-updater/ha-recovery.pyz` SHA256: `807110108df6580328e9ecde2ea18321c199b07caab4fb1c087f81d8df1b7cd2`.

## 2. Confirmed Dual Root Cause (Zero-Write Stack Proof + Source Proof)

1. **Bug 1 (Primary — `tools/n3w_t1_core_updater_ha_usb.py`, `resume_host_recovery`)**:
   - `n3w_t1_core_updater_ha_recovery_startup.main(pending_only=True)` invokes `resume_host_recovery(..., pending_only=True)` before `_dispatch_pending_candidate()`.
   - Because `ha_data_rollback_required(current)` returns `True` for `phase == U11` with `target_activation == "WRITES_POSSIBLE"`, `resume_host_recovery(..., pending_only=True)` preempted a legitimate U11 pending-acceptance timer-reentry state and entered `_resume_ha_data_rollback()`, never reaching `_dispatch_pending_candidate()`.
2. **Bug 2 (Coupled — `tools/n3w_t1_core_updater_ha_usb.py`, `_resume_ha_data_rollback`)**:
   - `_resume_ha_data_rollback()` flipped `recovery_required` from `False` to `True` and called `store.write(current)` without stripping `target_acceptance["retry_after_unix"]`.
   - `_validate_target_acceptance()` in `tools/n3w_t1_core_updater_ha_usb_state.py` enforces `recovery_required is False` whenever `retry_after_unix` is present, raising `ha_usb_target_acceptance_invalid`.
   - While this incidentally prevented Bug 1 from triggering a false rollback during timer ticks, it also guaranteed that a real power-loss/boot takeover (`pending_only=False`) during the U11 retry window would crash instead of safely rolling back to `U13B`.
3. **Test Blind Spot**:
   - Existing U11 tests called `_dispatch_pending_candidate()` or `accept_and_commit_target()` directly without exercising the full `main(pending_only=True)` and `main(pending_only=False)` entrypoints against a real validating `HaUsbStateStore`.

## 3. Minimal Source Repair (`c47d24294306be1b121aaadaf7c03f3d144e46b4`)

Only `tools/n3w_t1_core_updater_ha_usb.py` was modified in product source:

1. Added `_pending_target_acceptance_reentry(document)` requiring all of:
   - `status == "ACTIVE"`, `phase == U11`, `recovery_required is False`, `failure_code is None`, `target_activation == TARGET_WRITES_POSSIBLE`, `"ha_data_restore" not in document`;
   - `target_acceptance` is a `dict` without `"receipt"`, `0 < attempts < HA_ACCEPTANCE_ATTEMPTS`, positive integer `retry_after_unix`, and `destructive_cutover_allowed(document)`.
2. In `resume_host_recovery(..., pending_only=pending_only)`:
   - Only when `pending_only=True` and `_pending_target_acceptance_reentry(current)` holds, return `"NO_PENDING_RECOVERY"` so `main(pending_only=True)` hands off to `_dispatch_pending_candidate()`.
   - Preserves all existing fail-closed rollback semantics: `pending_only=False` (boot/power-loss takeover where `ExecCondition` blocks starting the unaccepted target), `after_target_observed` (`attempts == 0`, no `retry_after_unix`), `recovery_required=True`, non-null `failure_code`, `ha_data_restore`, and `check_application_start` (`ha_data_rollback_required` unchanged).
3. In `_resume_ha_data_rollback()`:
   - When transitioning `recovery_required` from `False` to `True`, strips `retry_after_unix` from `target_acceptance` (if present) prior to `store.write(current)`.

## 4. RED → GREEN Regression Proof & Local Verification Matrix

- **RED phase (before source edit)**:
  - `tests/tools/test_n3w_t1_core_updater_ha_usb_r2.py::test_u11_pending_acceptance_main_reentry_and_boot_takeover`: 5/6 FAILED (`wait_then_commit`, `retry_then_exhaust_rollback`, `retry_then_proven_fail_rollback`, `boot_takeover_rollback`, `boot_takeover_missing_media_then_timer_rollback`) with exact stdout `{"status": "RECOVERY_STARTUP_NEEDS_REVIEW"}` and stderr `{"failure_reason": "ha_usb_target_acceptance_invalid"}`; negative control `recovery_required_timer_rollback` PASSED.
  - `tests/tools/test_n3w_t1_ota_r8v13_07_target_acceptance_timer_reentry.py`: `test_u11_main_pending_only_reenters_acceptance_instead_of_rollback` FAILED on Bug 1 (`resume_host_recovery` entering rollback guard); `test_u11_main_boot_takeover_strips_retry_after_before_rollback_write` FAILED on Bug 2 (`ha_usb_target_acceptance_invalid`).
- **GREEN phase (after source edit, `c47d24294306be1b121aaadaf7c03f3d144e46b4`)**:
  - Focused U11 regression suite (`-k test_u11`): **12 passed, 0 failed**.
  - Full HA target-binding CI test suite (`n3w-t1-core-updater-homeassistant-target-binding-ci.yml`, 20 test modules): **336 passed, 1 expected skipped** (`test_signed_distribution_stages_frozen_ha_archive` requires downloaded exact HA archive dir), **0 failed**.
  - Full R8 spare-preflight focused CI suite (`n3w-t1-ota-r8-spare-preflight-ci.yml`, 24 test modules): **201 passed, 0 failed**.
  - Controlled U11 replacement executor suite (`test_n3w_t1_ota_r8v13_07_u11_reentry_pyz_replacement.py`): **7 passed, 0 failed**.
  - `py_compile`: **PASS** on all modified source/test/executor modules.
  - `ruff check`: **0 errors** in all new/modified files and touched hunks.
  - `python3 tools/check_public_repository_safety.py`: **PASS**.
  - `systemd-analyze verify` on all 5 candidate systemd units: **PASS**.
  - Two-clean-build reproducibility check via `tools/n3w_t1_core_updater_ha_recovery_deploy.py --source-head c47d24294306be1b121aaadaf7c03f3d144e46b4`: **byte-identical** `ha-recovery.pyz` (`507b23c92fcd853fa06340c713e247da28bcce5c572e466bae8ba3bcff029bd0`, `502850` bytes) and `manifest.json` (`48d4ccd69f512bd21b5a7600cba583e035433113006d7280f0251f83c31e596a`); `python3 -I ha-recovery.pyz --help` **PASS**; **10/10 non-pyz install payloads byte-identical** to base commit `b42fd47125f4641827f3ac9dd90ce6f98b476693` (whose base `ha-recovery.pyz` SHA256 `807110108df6580328e9ecde2ea18321c199b07caab4fb1c087f81d8df1b7cd2` matches the live spare T1 binary byte-for-byte).

## 5. Controlled Live Replacement Execution & Natural Attempt 2 Physical Closure (2026-11-26)

Executed under explicit user authorization using `tools/execution_packages/n3w/t1_ota_r8v13_07/N3W_T1_R8V13_07_U11_REENTRY_PYZ_REPLACEMENT_20261126.py` (`25bd01ad36f99475e39abb1bddc8625e6a8d27cc`, SHA256 `d93f6782c668a0c47979ace5b3f7fa07ae984ab48bde51d92a6d105858f6aadf`):

1. **Fresh read-only rebind (`--mode readonly-rebind`)**: `RESULT=R8V13_07_U11_PYZ_REPLACEMENT_READONLY_REBIND_PASS` (`T1_MUTATION=false`). Verified host ED25519 fingerprint `SHA256:LmyuK0O6XX0IGPpTtBdaa/WEQgd7Msr0Swv4hubkqQE`, live `ha-recovery.pyz` `80711010...`, 10/10 non-pyz installed files exact, transaction `86b2fb28...` (`5b165ed4...`, `U11`, `attempts=1`), 3 containers exact, bound USB `/mnt/n3w-ha-r8-predecessor`.
2. **Controlled pyz-only atomic replacement (`--mode replace`)**: `RESULT=R8V13_07_U11_PYZ_REPLACEMENT_PASS`.
   - `OLD_RECOVERY_PYZ_SHA256=807110108df6580328e9ecde2ea18321c199b07caab4fb1c087f81d8df1b7cd2`
   - `LIVE_RECOVERY_PYZ_SHA256=507b23c92fcd853fa06340c713e247da28bcce5c572e466bae8ba3bcff029bd0`
   - `TEN_NON_PYZ_INSTALLED_EXACT=true`, `PRE_TIMER_TX_FILE_SHA256=5b165ed482588bf6e5dba5a017e5a85542378e1dc20e91a88f0d53ea7709a530`
   - `CONTAINERS_UNTOUCHED=true`, `HOST_REBOOT=false`, `INSTALL_REPLAY=false`, `R8V13_08_AUTO_ADVANCE=false`
3. **Post-replacement natural 30-second timer Attempt 2 observation (`--mode observe`)**: `RESULT=R8V13_07_U11_OBSERVE_PASS` (`T1_MUTATION=false`).
   - `LIVE_RECOVERY_PYZ_SHA256=507b23c92fcd853fa06340c713e247da28bcce5c572e466bae8ba3bcff029bd0`
   - `TX_FILE_SHA256=7de77da1a77b68d2cebd2e4fb66cfd437af454daed6af8e7310307b9bffbb94c`
   - `TX_STATUS=COMMITTED`, `TX_PHASE=U13A_COMMITTED`, `TX_FAILURE_CODE=null`, `TX_RECOVERY_REQUIRED=false`
   - `TX_ATTEMPTS=2`, `TX_LAST_ATTEMPT_VERDICTS={"monitoring_path": "PASS", "protected_data": "PASS"}`
   - `TX_RETRY_AFTER_UNIX=null`, `TX_RECEIPT_PRESENT=true`
   - `UPDATER_TIMER_STATE=active`, `UPDATER_RETRY_STATE=inactive`
   - `HA_CONTAINER_STATE=running|local/n3w-homeassistant:2026.10.0-0c73235a|sha256:c261fa53f30508951833492ba2a19af6cfbb6aa8f2806b531d8f5c6599265306`

## 6. Next Safe Boundary

- `R8V13-07` transaction A (`86b2fb28...`) has reached terminal `U13A_COMMITTED` on `2026.10.0-0c73235a` and must not be replayed.
- `R8V13-08` (read-only confirmation of the exact healthy `2026.10.0` predecessor baseline across HA, Manager, Broker, protected data, monitoring, and terminal transaction state) has **not** been auto-entered and awaits separate confirmation.
- Physical power-loss takeover validation for Bug 2 (`pending_only=False`) remains under `R8V13-13`.

