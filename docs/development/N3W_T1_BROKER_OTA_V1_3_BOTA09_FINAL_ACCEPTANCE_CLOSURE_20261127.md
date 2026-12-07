# N3-W T1 Core Stack OTA V1.3 — Broker OTA `BOTA-09` Final Acceptance Conclusion & Stage Closure (2026-11-28)

```text
STAGE_ID=N3W_T1_CORE_STACK_OTA_V1_3_BROKER_OTA
PLAN_ID=N3W_T1_CORE_STACK_OTA_V1_3_BROKER_OTA_PLAN_20261127
TASK_ID=BOTA-09
TASK_VERDICT=CLOSED_PASS
FINAL_ACCEPTANCE_VERDICT=PASS
STAGE_STATUS=CLOSED
STAGE_EXIT_CRITERIA_MET=6/6

TARGET_REPOSITORY=chrenguo-stack/HomeAssistant_Anti
BRANCH=feat/t1-broker-ota-v1-3-20261127
BASE_LOCKED_HA_V1_3_HEAD=676985216d6b653ff790d9f1109d0bc48ef15bf2
BOTA08_LIVE_TESTED_PRODUCT_HEAD=626f6c80a650ba58f96d69a510a03090df7ae8d8
BOTA091_HARDENED_PRODUCT_HEAD=d679188b707c3c7af10f5382176cef98da4ff1f8

DETERMINISTIC_REBUILD_VERIFIED=EXACT_MATCH
LIVE_TESTED_RECOVERY_PYZ_SHA256=6d49417ee2917cfc17c85ef3032e1ae4dfbd17e2d95751bead970bb4fca94686
LIVE_TESTED_RECOVERY_PYZ_SIZE=623157
BOTA091_CANDIDATE_PYZ_SHA256=3dbd3dde031c3192efa4e2bd0ff9c91b317e4ca246f99fad7491ae60f1a8abab
BOTA091_CANDIDATE_PYZ_SIZE=628904
BOTA091_CANDIDATE_MANIFEST_SHA256=d71c03d99e87c84b18a9e3b9fa3773be852f5d138c2074e6af0b5b59d8341eb9
DROPIN_BROKER_ACTIVATION_SHA256=505345c5749906919542df4746c19a4c74f3ba6ddd9ace91e53ce32ca299bfdc
DROPIN_BROKER_CERT_LIFECYCLE_SHA256=a2b1c31276986d1bfb6f46e6e016663cf95fdf7ad30558c5444f53d187954e20
FROZEN_BROKER_214_MANIFEST_SHA256=74cefdd3008e9fea0829ef191ad4d483d12a0704e1018ce57ccfb8ab36d5e481
FROZEN_BROKER_214_TAR_SHA256=e20fd5e3abbc9715d82a8f5d3821e746d71ef1b530e3b146053423e8bb133a8c

KF_160_STATUS=GUARDED
KF_160_REPAIR_HEAD=626f6c80a650ba58f96d69a510a03090df7ae8d8
BOTA091_LOCAL_CI=432_PASSED_2_SKIPPED_0_FAILED
BOTA091_LIVE_REVERIFY_STATUS=PENDING_OPTIONAL_FRESH_DEVICE_BOOT_REVERIFY

HOST_ED25519_FINGERPRINT=SHA256:LmyuK0O6XX0IGPpTtBdaa/WEQgd7Msr0Swv4hubkqQE
FINAL_BROKER_IMAGE_REF=local/n3w-mosquitto:2.1.4-5d96ab48
FINAL_BROKER_IMAGE_ID=sha256:77c0c69f40d3e57b7f4d964188e4fa8b280af80a7894fbdb3cfeb4b5e7f5657b
FINAL_BROKER_BINDING_MODE=dynamic
FINAL_DYNSEC_FILE_SHA256=b319d0027f67b9d5cf4c06fc4aed3eec45df6a1e11f286f724027cedcfa889cb
FINAL_DYNSEC_SEMANTIC_SHA256=38c3c8d2b7bb0b5e5754573978a5ff34336c9b698708c4110310589ac325f853
FINAL_BROKER_TX_ID=3e183a90de14990b71bfd6a6098bf9cc696a1aac791fd57614bab88b0d5596d5
FINAL_BROKER_TX_FILE_SHA256=066c1a823f2974966fd7af9bed63816873bec1d3db1512e9701ba776c4feb6cc
FINAL_HA_TX_FILE_SHA256=f99faf6ddf1858649ed52cb5b9a940a691001487fe4b56681cd5b02daa2ba2ba
FINAL_DOCKER_VOLUME_COUNT=0

UNARCHIVED_CRITICAL_RESULT_COUNT=0
NEXT_ACTION=STOP_BROKER_OTA_STAGE_CLOSED_OPTIONAL_BOTA091_LIVE_REVERIFY_OR_START_MOTA01
PRODUCTION_ROLLOUT_AUTHORIZED=false
```

---

## 1. Independent Provenance & Reproducibility Audit

1. **Live-tested `BOTA-08` provenance (`626f6c80...`)**:
   - Deterministic rebuild of `626f6c80a650ba58f96d69a510a03090df7ae8d8` produced `ha-recovery.pyz` `6d49417ee2917cfc17c85ef3032e1ae4dfbd17e2d95751bead970bb4fca94686` (`623,157` B) and `manifest.json` `211ed2299b2b909404b214ddd1577d93a391ecd01ac6105fd46ab7ff7797f655` — **byte-identical** to the live `/opt/n3w-t1-core-updater/ha-recovery.pyz` deployed on spare T1 for `BOTA-08` (Batch 1 `B8 -> B10A` recovery and all of Batch 2 & Batch 3).
   - Frozen target manifest `infra/n3w-t1/upgrades/broker-2.1.4.json` (`74cefdd3...`, ARM64 tar `e20fd5e3...`) and both Broker systemd drop-ins (`505345c5...`, `a2b1c312...`) matched byte-for-byte.
2. **Post-review `BOTA-09.1` hardened candidate (`d679188b...`)**:
   - Following independent read-only code review, all 8 identified recovery/mutex/idempotency/acceptance/packaging findings were resolved in `d679188b707c3c7af10f5382176cef98da4ff1f8` (Section 5 below).
   - Deterministic standard deploy bundle rebuilt from `d679188b...` (now including both Broker systemd drop-ins and updated `ConditionPathExists=|` recovery units): `ha-recovery.pyz` **`3dbd3dde031c3192efa4e2bd0ff9c91b317e4ca246f99fad7491ae60f1a8abab`** (`628,904` B), `manifest.json` **`d71c03d99e87c84b18a9e3b9fa3773be852f5d138c2074e6af0b5b59d8341eb9`**.
3. **Regression & safety verification**:
   - Full clean-worktree local CI on `d679188b...`: **`432 passed, 2 skipped, 0 failed`** (excluding only the external env-gated `U1_MANAGER_PACKAGE_DIR` historical package test); `systemd-analyze verify` clean (`0`); `python3 tools/check_public_repository_safety.py`: **passed**.

---

## 2. Known Hardware Defect Ledger

| ID | Discovery Point | Root Cause | Repair Commit & Guard | Status |
|---|---|---|---|---|
| `KF-160` | `BOTA-08` Batch 1 live `B8 -> B10A_COMMITTED` write | Negative-probe report key `"bad_password_1883"` matched `BrokerStateStore._FORBIDDEN_KEY_FRAGMENTS` (`"password"`), raising `broker_tx_forbidden_key:bad_password_1883`, and `_install_locked` exception handler passed mutated in-memory `tx` into `_execute_rollback()` | `626f6c80a650ba58f96d69a510a03090df7ae8d8`: renamed key to `"invalid_auth_1883"`, reloaded clean persisted `tx` before rollback, added direct `_check_no_secrets` regression test; live-verified via unmodified `--resume-pending` (`B8 -> B10A_COMMITTED`) | **GUARDED** |

---

## 3. Complete Spare-T1 Physical Transaction Ledger (`BOTA-08` Batches 1–3)

All transactions executed on spare T1 (`SHA256:LmyuK0O6XX0IGPpTtBdaa/WEQgd7Msr0Swv4hubkqQE`). Exact runtime binary provenance: Batch 1 Tx `3c40d608...` began on pre-fix `b56361c8...` (triggering `KF-160` at `B8`), was replaced with `6d49417e...`, and resumed `B8 -> B10A_COMMITTED`; all Batch 2 and Batch 3 transactions (including full end-to-end `2.1.2 -> 2.1.4` commit `3e183a90...`) ran exclusively on `6d49417e...`:

| Batch / Scenario | Transaction ID | Terminal Phase / Status | Key Physical Proof | Closure Archive |
|---|---|---|---|---|
| Batch 1: `2.1.2 (legacy_static) -> 2.1.4 (dynamic)` + `KF-160` live recovery (`b56361c8 -> 6d49417e`) | `3c40d608...` (`2d5cc152...`) | `B10A_COMMITTED` / `COMMITTED` | Atomic `legacy_static -> dynamic`, `KF-160` live `B8 -> B10A` recovery, 8/8 V1.3 §6 checks PASS (`TLSv1.3` SNI, wrong-SNI reject, loopback `1883`, anon/bad-auth `CONNACK 135`, DynSec intact, 0 volumes) | `...BOTA08_BATCH1_COMMIT_CLOSURE_20261127.md` |
| Batch 2 / Test 1: Pre-stop `B2` `/` capacity shortage (`6d49417e`) | `dfa2be79...` (`b9f085c1...`) | `B10B_ROLLED_BACK` / `ROLLED_BACK` | `broker_internal_target_space_insufficient`, written `0` B, zero service stop (container unchanged) | `...BOTA08_BATCH2_ROLLBACK_AND_CAPACITY_CLOSURE_20261127.md` |
| Batch 2 / Test 2: Post-stop `B5` backup `/` capacity shortage (`6d49417e`) | `a4629386...` (`af334d5e...`) | `B10B_ROLLED_BACK` / `ROLLED_BACK` | `broker_internal_backup_space_insufficient`, written `0` B, healthy `2.1.4` restored, 0 volumes | `...BOTA08_BATCH2_ROLLBACK_AND_CAPACITY_CLOSURE_20261127.md` |
| Batch 2 / Test 3: Real fault-injection + canary + ext4 `renameat2` rollback (`6d49417e`) | `67bb6da7...` (`8d8ea846...`) | `B10B_ROLLED_BACK` / `ROLLED_BACK` | Unmodified `evaluate_broker_acceptance()` failed `dynsec_semantic_continuity` 3/3; `renameat2(RENAME_EXCHANGE)` swapped ext4 inode `799985 -> 60306`; canary file & role eliminated; DynSec byte-identical `b319d002...` | `...BOTA08_BATCH2_ROLLBACK_AND_CAPACITY_CLOSURE_20261127.md` |
| Batch 3 / Test 1: `B5` stopped-Broker `SIGKILL` (`-9`) (`6d49417e`) | `10ce6139...` (`01725f04...`) | `B10B_ROLLED_BACK` / `ROLLED_BACK` | All 3 guards blocked (`1`) mid-crash; unmodified `--resume-pending` recovered (`broker_pre_cutover_interrupted`) | `...BOTA08_BATCH3_SIGKILL_AND_REBOOT_CLOSURE_20261127.md` |
| Batch 3 / Test 2: `B9` post-`PUBLISHED` secondary `SIGKILL` (`-9`) (`6d49417e`) | `f0d3796d...` (`3400ecd6...`) | `B10B_ROLLED_BACK` / `ROLLED_BACK` | Killed immediately after durable `step=PUBLISHED` write (`60306 -> 39`); `--resume-pending` resumed with **`duplicate_overwrite_skipped=true`**, preserved inode `39 == 39`, cleaned leftover staging dir | `...BOTA08_BATCH3_SIGKILL_AND_REBOOT_CLOSURE_20261127.md` |
| Batch 3 / Test 3: `B7` `SIGKILL` + real `systemctl reboot` #1 (`12f3f772 -> dcfca7ef`, `6d49417e`) | `d17b9c89...` (`30e6f8a1...`) | `B10B_ROLLED_BACK` / `ROLLED_BACK` | Volatile `/run` start token cleared across reboot; host systemd autonomously converged (`broker_target_start_interrupted`), ext4 `renameat2` `39 -> 60328`, canary eliminated, healthy `2.1.4` | `...BOTA08_BATCH3_SIGKILL_AND_REBOOT_CLOSURE_20261127.md` |
| Batch 3 / Test 4a: Clean symmetric downgrade `2.1.4 -> 2.1.2` (`6d49417e`) | `852aa551...` | `B10A_COMMITTED` / `COMMITTED` | Clean bidirectional downgrade verified on live stack | `...BOTA08_BATCH3_SIGKILL_AND_REBOOT_CLOSURE_20261127.md` |
| Batch 3 / Test 4b: Full end-to-end frozen-manifest `2.1.2 -> 2.1.4` + real `systemctl reboot` #2 (`dcfca7ef -> bb200ec6`, `6d49417e`) | `3e183a90...` (`066c1a82...`) | `B10A_COMMITTED` / `COMMITTED` | End-to-end commit on `6d49417e...`; `broker-upgrade.json` byte-identical across reboot (`066c1a82...`), inode `60328 == 60328`, `--resume-pending` strict no-op, healthy `2.1.4-5d96ab48`, 0 volumes, 3/3 guards open | `...BOTA08_BATCH3_SIGKILL_AND_REBOOT_CLOSURE_20261127.md` |

---

## 4. `STAGE_EXIT_CRITERIA` Verification (6 / 6 PASS)

| # | Exit Criterion (`N3W_T1_BROKER_OTA_V1_3_STAGE_EXECUTION_PLAN_20261127.md`) | Verdict |
|---|---|---|
| 1 | Broker single-component OTA design & `B0`–`B10A`/`B10B` implementation adhere strictly to V1.3 product architecture and `module-lifecycle-rules.md` | **PASS** (`BOTA-01`–`BOTA-06` + `BOTA-09.1`) |
| 2 | Previously accepted Home Assistant OTA V1.3 & Manager Generic V2 regression suites have zero degradation | **PASS** (432 passed, 0 failures; live `homeassistant-usb-upgrade.json` byte-unchanged `f99faf6d...`) |
| 3 | Local Docker real Mosquitto integration tests prove TLS 8883+SNI, anonymous/bad-auth rejection, DynSec semantic continuity, and zero orphan Docker volumes | **PASS** (`BOTA-04`–`BOTA-06` + `BOTA-09.1` tightened checks) |
| 4 | Spare T1 physical acceptance passes normal `B10A` commit, real fault-injection `B10B` rollback (with `/var/lib/n3wfc4-broker` atomic `renameat2` restore), dynamic `/` capacity guards, and `SIGKILL` / real `systemctl reboot` resume | **PASS** (`BOTA-08` Batches 1–3, 9 live transactions, 3 distinct kernel `boot_id`s on `6d49417e...`) |
| 5 | User-facing terminal contract strictly exposes only two terminal states (`COMMITTED` / `ROLLED_BACK`) with no `FAILED_EMERGENCY` exposure | **PASS** |
| 6 | Source head, tests, deterministic candidate package, live transactions, and archive records are cryptographically bound with `UNARCHIVED_CRITICAL_RESULT_COUNT=0` | **PASS** |

---

## 5. `BOTA-09.1` Independent Review Hardening Closure (`d679188b...`)

All 8 engineering findings from the independent read-only code review have been fixed, unit-tested (`432 passed, 2 skipped, 0 failed`), and packaged into deterministic candidate `3dbd3dde...` (`manifest.json` `d71c03d9...`):

1. **Fresh-device boot recovery triggers**: Updated `infra/n3w-t1/systemd/n3w-t1-ha-recovery-startup.service` and `n3w-t1-ha-recovery-retry.service` to use systemd triggering OR conditions (`ConditionPathExists=|/var/lib/n3w-t1-core-updater/homeassistant-usb-upgrade.json` + `ConditionPathExists=|/var/lib/n3w-t1-core-updater/broker-upgrade.json`); verified with `systemd-analyze verify`.
2. **`B4 -> B9` transition & `HEALTHY` guard**: Added `B9` to `_ALLOWED_TRANSITIONS[B4]` in `tools/n3w_t1_core_updater_broker_state.py` and required `observed.get("health_state") == "HEALTHY"` before skipping rollback in `B4` recovery (`tools/n3w_t1_core_updater_broker.py`).
3. **`legacy_static` half-written rollback re-entry**: Updated `B9` Step 3 in `tools/n3w_t1_core_updater_broker.py` to tolerate `broker_compose_env_image_drift` when restoring `legacy_static` (re-entering idempotent `restore_component_binding()` cleanly when interrupted between `docker-compose.yml` and `.env` writes).
4. **Bidirectional HA ↔ Broker mutual exclusion**: Added `generic.read_broker_guard()` rejection (`broker_transaction_active`) in `HaUsbStateStore.prepare_new()` (`tools/n3w_t1_core_updater_ha_usb_state.py`) and in `deploy._require_idle()` (`tools/n3w_t1_core_updater_ha_recovery_deploy.py`).
5. **`STAGING` pre-`PUBLISHED` swap-claim idempotency**: Updated `restore_broker_backup()` (`tools/n3w_t1_core_updater_broker_backup.py`) to detect `step == "STAGING"` where `live_ino == staged_inode` (crash after `renameat2(RENAME_EXCHANGE)` and before durable `PUBLISHED` write), claiming the completed swap without a second exchange (`duplicate_overwrite_skipped=True`).
6. **Complete DynSec authorization semantics**: Extended `parse_dynsec_summary()` to include `clients[*].groups`, `groups[*].clients`, role/group/ACL `priority`, and top-level `anonymousGroup` while still excluding credentials.
7. **Strict negative MQTT probe whitelist**: Replaced blacklist checks in `evaluate_broker_acceptance()` (`tools/n3w_t1_core_updater_broker_acceptance.py`) with `_is_explicit_mqtt_rejection()` accepting only explicit non-zero `mqtt_connack_rejected:*` or `mqtt_peer_closed` (with established TLS required on `8883`), rejecting timeouts (`mqtt_io_error`) and malformed responses.
8. **Standard deploy bundle completeness**: Added both Broker systemd drop-ins (`BROKER_ACTIVATION_GUARD`, `BROKER_CERT_LIFECYCLE_GUARD`) to `DESTINATIONS`, `GUARDS`, `build()`, and `install()` in `tools/n3w_t1_core_updater_ha_recovery_deploy.py`.

> **Physical Verification Scope Note**: All 9 `BOTA-08` physical transactions on spare T1 stand as valid physical evidence for tested scenarios on `6d49417e...`. Before production rollout or multi-component live execution, an optional lightweight spare-T1 re-verification of hardened candidate `3dbd3dde...` (deploying the updated 13-file standard bundle and testing a fresh-device boot recovery without `homeassistant-usb-upgrade.json`) is recommended under separate authorization.

---

## 6. Stage Stop Boundary

Stage **`N3W_T1_CORE_STACK_OTA_V1_3_BROKER_OTA`** (`BOTA-01` through `BOTA-09` + `BOTA-09.1` local hardening) is **`CLOSED` (`UNARCHIVED_CRITICAL_RESULT_COUNT=0`)**.
Per the stage execution plan stop boundary, execution stops here and does **not** automatically initiate:
- Un-authorized spare-T1 writes,
- Multi-component coordinated commit (`Broker + Manager` / `Broker + HA`),
- `T1_Core_Updater` signed self-update delivery pipeline,
- R9 end-user UI acceptance, or
- R10 merge to canonical `chrenguo-stack/HomeAssistant`, release tagging, or production T1 rollout.
