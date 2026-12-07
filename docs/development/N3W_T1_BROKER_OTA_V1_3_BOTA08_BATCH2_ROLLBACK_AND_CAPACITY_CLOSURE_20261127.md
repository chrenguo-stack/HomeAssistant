# N3-W T1 Core Stack OTA V1.3 — Broker OTA `BOTA-08` Batch 2 Real Fault-Injection Rollback & Dynamic Capacity Closure (2026-11-27)

```text
STAGE_ID=N3W_T1_CORE_STACK_OTA_V1_3_BROKER_OTA
TASK_ID=BOTA-08-BATCH-2
TASK_VERDICT=CLOSED_PASS
NEXT_SUBTASK_ID=BOTA-08-BATCH-3
NEXT_SUBTASK_SCOPE=SPARE_T1_SIGKILL_AND_REAL_REBOOT_INTERRUPTION_RESUME_ACCEPTANCE
NEXT_SUBTASK_REQUIRES_SEPARATE_EXPLICIT_AUTHORIZATION=true
AUTO_EXECUTE_BATCH3=false

TARGET_REPOSITORY=chrenguo-stack/HomeAssistant_Anti
BRANCH=feat/t1-broker-ota-v1-3-20261127
CONVERGED_PRODUCT_SOURCE_HEAD=626f6c80a650ba58f96d69a510a03090df7ae8d8
LIVE_RECOVERY_PYZ_SHA256=6d49417ee2917cfc17c85ef3032e1ae4dfbd17e2d95751bead970bb4fca94686
BATCH2_EXECUTOR_COMMIT=c05b83c

HOST_ED25519_FINGERPRINT=SHA256:LmyuK0O6XX0IGPpTtBdaa/WEQgd7Msr0Swv4hubkqQE
STAGED_TARGET_212_TAR_SIZE=27549696
STAGED_TARGET_212_TAR_SHA256=7ff611dfa337e156b5f9e9818b4572f1f6a7dc3a1e766ec628be6cc24160fb96

TEST1_B2_CAP_TX_ID=dfa2be796678fe76fb8f28ff5a944831e3bb2cc697506ee07e4a09012521d15f
TEST1_B2_CAP_TX_FILE_SHA256=b9f085c10e3a2bff6b4e6a3abf59d54265e01fe52044b32ee3305955d59b80e0
TEST1_B2_CAP_PRIOR_RUN_TX_ID=8a82ab5e872d5672551f8db4608368ae6cd86ad40a58a5b5289eb85bfbfa30d4

TEST2_B5_CAP_TX_ID=a4629386d016a7086270663546077d01e739c3b3579ce268723b5b26f7b3b6e9
TEST2_B5_CAP_TX_FILE_SHA256=af334d5e9f541899f61b812b256db4c7689588f9263d70fd2f9ccbd8d986f517

TEST3_ROLLBACK_TX_ID=67bb6da78f500b53e0a4af6aae7325e2bd423180cfc3d6f56cb1afd7e47ff4de
TEST3_ROLLBACK_TX_FILE_SHA256=8d8ea8460eeb37cc5198acb2d31d7a1f51ff5f67e1446962d9b86c6ab5074a79
TEST3_BROKER_DATA_INODE_SWAP=799985->60306
TEST3_CANARY_FILE_ELIMINATED=true
TEST3_CANARY_ROLE_ELIMINATED=true

POST_BROKER_IMAGE_REF=local/n3w-mosquitto:2.1.4-5d96ab48
POST_BROKER_IMAGE_ID=sha256:77c0c69f40d3e57b7f4d964188e4fa8b280af80a7894fbdb3cfeb4b5e7f5657b
POST_BROKER_BINDING_MODE=dynamic
POST_DYNSEC_FILE_SHA256=b319d0027f67b9d5cf4c06fc4aed3eec45df6a1e11f286f724027cedcfa889cb
POST_DYNSEC_SEMANTIC_SHA256=38c3c8d2b7bb0b5e5754573978a5ff34336c9b698708c4110310589ac325f853
POST_DOCKER_VOLUME_COUNT=0
POST_HA_TX_FILE_SHA256=f99faf6ddf1858649ed52cb5b9a940a691001487fe4b56681cd5b02daa2ba2ba

UNARCHIVED_CRITICAL_RESULT_COUNT=0
PRODUCTION_ROLLOUT_AUTHORIZED=false
```

---

## 1. Execution Scope & Product-Code Integrity

- Executed under explicit user authorization for `BOTA-08` Batch 2 on spare T1 (`SHA256:LmyuK0O6XX0IGPpTtBdaa/WEQgd7Msr0Swv4hubkqQE`) using the unmodified live installed `/opt/n3w-t1-core-updater/ha-recovery.pyz` (`6d49417ee2917cfc17c85ef3032e1ae4dfbd17e2d95751bead970bb4fca94686`, product source head `626f6c80a650ba58f96d69a510a03090df7ae8d8`).
- Executor script: `tools/execution_packages/n3w/t1_broker_ota_bota08/N3W_T1_BROKER_OTA_BOTA08_BATCH2_ROLLBACK_AND_CAPACITY_20261127.py` (`c05b83c`), unit-tested via `tests/tools/test_n3w_t1_broker_ota_bota08_batch2.py`.
- Rollback test candidate image archive exported directly from spare T1's locally cached predecessor image `local/n3w-mosquitto:2.1.2-3184566d` (`27,549,696` B, SHA256 `7ff611dfa337e156b5f9e9818b4572f1f6a7dc3a1e766ec628be6cc24160fb96`), testing `2.1.4-5d96ab48 -> 2.1.2-3184566d` under controlled fault and capacity injection with zero product-code modification.

---

## 2. Physical Test Matrix Results (3 / 3 PASS)

### 2.1 Test 1 — Pre-Stop `B2` Dynamic `/` Capacity Shortage (`target_image_load`)
- **Transaction ID**: `dfa2be796678fe76fb8f28ff5a944831e3bb2cc697506ee07e4a09012521d15f` (file SHA256 `b9f085c10e3a2bff6b4e6a3abf59d54265e01fe52044b32ee3305955d59b80e0`; prior first-run confirmation Tx `8a82ab5e872d5672551f8db4608368ae6cd86ad40a58a5b5289eb85bfbfa30d4` yielded identical `B10B_ROLLED_BACK` fail-closed outcome).
- **Capacity event**: `operation=target_image_load`, `required_bytes=216,866,816`, `available_bytes_before=10,485,760`, `available_bytes_after=10,485,760`, `actual_written_bytes=0`, `capacity_pass=false`.
- **Outcome**: `phase=B10B_ROLLED_BACK`, `status=ROLLED_BACK`, `error_code=broker_internal_target_space_insufficient`, `broker_container_unchanged=true` (zero Broker or peer service stop).

### 2.2 Test 2 — Post-Stop `B5` Dynamic `/` Capacity Shortage (`broker_data_backup`)
- **Transaction ID**: `a4629386d016a7086270663546077d01e739c3b3579ce268723b5b26f7b3b6e9` (file SHA256 `af334d5e9f541899f61b812b256db4c7689588f9263d70fd2f9ccbd8d986f517`).
- **Capacity events**:
  1. `target_image_load`: `required_bytes=216,866,816`, `available_bytes_before=4,555,116,544`, `actual_written_bytes=0`, `capacity_pass=true`.
  2. `broker_data_backup`: `required_bytes=67,171,164`, `available_bytes_before=10,485,760`, `available_bytes_after=10,485,760`, `actual_written_bytes=0`, `capacity_pass=false`.
- **Outcome**: After `B5` quiesced services and Broker, backup capacity admission failed closed with `error_code=broker_internal_backup_space_insufficient`, autonomously restored healthy predecessor `local/n3w-mosquitto:2.1.4-5d96ab48` with `docker_volumes=[]`, and converged to `phase=B10B_ROLLED_BACK`, `status=ROLLED_BACK`.

### 2.3 Test 3 — Real Fault-Injection `B10B_ROLLED_BACK` + ext4 `renameat2(RENAME_EXCHANGE)` Atomic Restore
- **Transaction ID**: `67bb6da78f500b53e0a4af6aae7325e2bd423180cfc3d6f56cb1afd7e47ff4de` (file SHA256 `8d8ea8460eeb37cc5198acb2d31d7a1f51ff5f67e1446962d9b86c6ab5074a79`, total duration `204.15` s).
- **Capacity events (2/2 PASS)**:
  1. `target_image_load`: `required=216,866,816` B, `available_before=4,558,753,792` B, `capacity_pass=true`.
  2. `broker_data_backup`: `required=67,171,164` B, `available_before=4,559,253,504` B, `available_after=4,559,220,755` B, `written=32,749` B, `capacity_pass=true`.
- **Live fault injection after `B7` target start**:
  - Target `local/n3w-mosquitto:2.1.2-3184566d` started and passed 7/8 V1.3 §6 checks (identity, 0 volumes, loopback-only `127.0.0.1:1883` + ingress guard, `TLSv1.3` `armbian:8883` + wrong-SNI rejection, authenticated `1883`, negative anonymous `1883`/`8883` & `invalid_auth_1883` rejected `CONNACK 135`, HA HTTP `401` + peer runtime continuity).
  - Canary file `.bota08_rollback_canary` (`1883:1883`, `0600`) dropped into `/var/lib/n3wfc4-broker` and canary role `bota08-fault-injection-canary-role` appended to `dynamic-security.json` (observed semantic hash drifted to `1ca037befff2e7302e2167823f07334a528c26b5943e88100fda3ab23ec521b1`).
- **Unmodified acceptance detection & autonomous rollback**:
  - `evaluate_broker_acceptance()` failed `dynsec_semantic_continuity` (`dynsec_semantic_drift`) across `3/3` bounded acceptance attempts and triggered autonomous `B9` rollback (`error_code=broker_target_acceptance_failed:dynsec_semantic_continuity`).
  - `restore_broker_backup()` atomically swapped `/var/lib/n3wfc4-broker` on ext4 (`live_dev=45826`, `original_inode=799985` -> `staged_inode=60306` -> `published_inode=60306`, `step=CLEANED`, `manifest_sha256=44e29211046a4465288db1344cebc7952b1c1958ccebf64c6ed90646859a5677`).
  - Both canary artifacts were completely eliminated (`canary_file_eliminated=true`, `canary_role_eliminated=true`), restoring `dynamic-security.json` byte-for-byte (`b319d0027f67b9d5cf4c06fc4aed3eec45df6a1e11f286f724027cedcfa889cb`, semantic `38c3c8d2b7bb0b5e5754573978a5ff34336c9b698708c4110310589ac325f853`).

---

## 3. Post-Batch-2 Host Invariants

| Invariant | Observed Post-Batch-2 Value | Status |
|---|---|---|
| Live Broker image & mode | `local/n3w-mosquitto:2.1.4-5d96ab48` (`sha256:77c0c69f...`), `dynamic` | PASS |
| Application & MQTT auth | `homeassistant_http_status=401`, `mqtt_authenticated={homeassistant:true, manager:true}` | PASS |
| Docker volumes (`KF-103`) | `[]` (count = `0`) | PASS |
| Terminal non-replay (`--resume-pending`) | Exit `0`, `broker-upgrade.json` SHA256 unchanged (`8d8ea846...`) | PASS |
| Systemd `ExecCondition` guards (3/3) | `--check-broker-start`, `--check-broker-cert-lifecycle`, `--check-application-start` all return `0` | PASS |
| HA transaction isolation | `homeassistant-usb-upgrade.json` byte-unchanged (`f99faf6d...`) | PASS |

---

## 4. Stop Boundary Before `BOTA-08` Batch 3

Batch 2 is `CLOSED_PASS` with `UNARCHIVED_CRITICAL_RESULT_COUNT=0`.
Entering **`BOTA-08` Batch 3** (`B5` stopped-Broker `SIGKILL` autonomous resume, `B7` real host `systemctl reboot` boot-guard & autonomous startup/retry recovery, `B9` `DATA_RESTORE PUBLISHED` secondary `SIGKILL` non-duplicate restore proof, and post-`B10A_COMMITTED` real `systemctl reboot` immutability) requires separate explicit user authorization because it performs real host reboots on spare T1.
