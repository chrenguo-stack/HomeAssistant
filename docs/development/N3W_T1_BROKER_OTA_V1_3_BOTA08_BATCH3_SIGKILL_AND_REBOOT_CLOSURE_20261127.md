# N3-W T1 Core Stack OTA V1.3 — Broker OTA `BOTA-08` Batch 3 Real `SIGKILL` & Host `systemctl reboot` Closure (2026-11-27)

```text
STAGE_ID=N3W_T1_CORE_STACK_OTA_V1_3_BROKER_OTA
TASK_ID=BOTA-08-BATCH-3
TASK_VERDICT=CLOSED_PASS
BOTA_08_OVERALL_VERDICT=CLOSED_PASS
NEXT_TASK_ID=BOTA-09
NEXT_TASK_SCOPE=INDEPENDENT_PROVENANCE_AUDIT_AND_STAGE_CLOSURE_NO_T1_MUTATION

TARGET_REPOSITORY=chrenguo-stack/HomeAssistant_Anti
BRANCH=feat/t1-broker-ota-v1-3-20261127
CONVERGED_PRODUCT_SOURCE_HEAD=626f6c80a650ba58f96d69a510a03090df7ae8d8
LIVE_RECOVERY_PYZ_SHA256=6d49417ee2917cfc17c85ef3032e1ae4dfbd17e2d95751bead970bb4fca94686
BATCH3_EXECUTOR_COMMIT=b6f506f

HOST_ED25519_FINGERPRINT=SHA256:LmyuK0O6XX0IGPpTtBdaa/WEQgd7Msr0Swv4hubkqQE
DISTINCT_KERNEL_BOOT_IDS=3
BOOT_ID_1_PRE_REBOOT1=12f3f772-55b3-4f25-accc-3f6e7498914a
BOOT_ID_2_POST_REBOOT1=dcfca7ef-43a9-4cfc-97a6-7cc5ae8e4ec4
BOOT_ID_3_POST_REBOOT2=bb200ec6-b6f6-40ee-8cef-c6f8e0800ffe

TEST1_B5_SIGKILL_TX_ID=10ce6139239535b357266b7fa090c82166a5ce3cff2a7fe09d8a0d91f33f26cd
TEST1_B5_SIGKILL_TX_FILE_SHA256=01725f043bdfb4be1e79d3550f2c9252c9d1b2cd8b5ab77708fb6c73fffde5ba

TEST2_B9_PUB_SIGKILL_TX_ID=f0d3796d38e5c060ed769da4ff0f505fb8f1b39966d207c008bdbbd477cec3b7
TEST2_B9_PUB_SIGKILL_TX_FILE_SHA256=3400ecd67a08cd66d380e28a655c7623eae6c7c764eb1e32f3d0bafb2faf85cf
TEST2_DUPLICATE_OVERWRITE_SKIPPED=true
TEST2_INODE_CHAIN=60306->39(PUBLISHED)->39(CLEANED)

TEST3_B7_REBOOT_TX_ID=d17b9c892a748f535e0b9c1ed6b71941032ced8bf7c40dced93bb168cdbabff2
TEST3_B7_REBOOT_TX_FILE_SHA256=30e6f8a1978ad82a3166775802b2a07aad649ffce13e14ce94793231c42e63f3
TEST3_B7_REBOOT_INODE_SWAP=39->60328

TEST4_DOWNGRADE_214_TO_212_TX_ID=852aa551a376a5c79f3b3a6fe03ab23ffaacab26b349aa474f396a17844f5627
TEST4_UPGRADE_212_TO_214_TX_ID=3e183a90de14990b71bfd6a6098bf9cc696a1aac791fd57614bab88b0d5596d5
TEST4_B10A_TX_FILE_SHA256_BEFORE_AND_AFTER_REBOOT2=066c1a823f2974966fd7af9bed63816873bec1d3db1512e9701ba776c4feb6cc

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

- Executed under explicit user authorization for `BOTA-08` Batch 3 (`SIGKILL` + 2 real host `systemctl reboot` cycles) on spare T1 (`SHA256:LmyuK0O6XX0IGPpTtBdaa/WEQgd7Msr0Swv4hubkqQE`) using the unmodified live `/opt/n3w-t1-core-updater/ha-recovery.pyz` (`6d49417ee2917cfc17c85ef3032e1ae4dfbd17e2d95751bead970bb4fca94686`, converged product source head `626f6c80a650ba58f96d69a510a03090df7ae8d8`).
- Controlled executor: `tools/execution_packages/n3w/t1_broker_ota_bota08/N3W_T1_BROKER_OTA_BOTA08_BATCH3_SIGKILL_AND_REBOOT_20261127.py` (`b6f506f`), unit-tested via `tests/tools/test_n3w_t1_broker_ota_bota08_batch3.py`.
- Confirmed **3 distinct Linux kernel boot IDs** (`12f3f772...` → `dcfca7ef...` → `bb200ec6...`), proving 2 genuine physical host reboots.

---

## 2. Physical Interruption & Reboot Matrix Results (4 / 4 PASS)

### 2.1 Test 1 — `B5_BROKER_QUIESCED_DATA_BACKUP` `SIGKILL` (`-9`) → Autonomous Resume
- **Transaction ID**: `10ce6139239535b357266b7fa090c82166a5ce3cff2a7fe09d8a0d91f33f26cd` (file SHA256 `01725f043bdfb4be1e79d3550f2c9252c9d1b2cd8b5ab77708fb6c73fffde5ba`, `138.56` s).
- **Mid-crash verification**: Child process terminated with exit code `-9` (`SIGKILL`) at `B5_BROKER_QUIESCED_DATA_BACKUP` (`recovery_required=true`, `target_writes_possible=false`); all 3 systemd `ExecCondition` guards (`--check-broker-start`, `--check-broker-cert-lifecycle`, `--check-application-start`) returned `1` (blocked).
- **Recovery outcome**: Invoking unmodified `/usr/bin/python3 -I /opt/n3w-t1-core-updater/ha-recovery.pyz --resume-pending` returned `{"status": "BROKER_ROLLED_BACK"}` and converged cleanly to `B10B_ROLLED_BACK` (`failure_code=broker_pre_cutover_interrupted`), healthy `local/n3w-mosquitto:2.1.4-5d96ab48`, `0` orphan volumes, and all 3 guards open (`0`).

### 2.2 Test 2 — `B9_ROLLING_BACK` `DATA_RESTORE PUBLISHED` Secondary `SIGKILL` (`-9`) → Non-Duplicate Restore Proof
- **Transaction ID**: `f0d3796d38e5c060ed769da4ff0f505fb8f1b39966d207c008bdbbd477cec3b7` (file SHA256 `3400ecd67a08cd66d380e28a655c7623eae6c7c764eb1e32f3d0bafb2faf85cf`, `244.30` s).
- **Mid-crash verification**: Real canary file `.bota08_batch3_b9_canary` + canary role triggered `B9` rollback; after `renameat2(RENAME_EXCHANGE)` swapped `/var/lib/n3wfc4-broker` (`60306` → `39`) and `broker-upgrade.json` durably recorded `broker_data_restore.step=PUBLISHED`, the child was killed with `-9` (`SIGKILL`) BEFORE staging cleanup. On disk, leftover `.n3wfc4-broker.restore.f0d3796d38e5c060` still existed and all 3 guards returned `1`.
- **Recovery outcome**: Unmodified `--resume-pending` returned `{"status": "BROKER_ROLLED_BACK"}`, recorded `step=CLEANED` with **`duplicate_overwrite_skipped=true`**, **preserved `live_inode == published_inode == 39`** (zero second directory swap / zero overwrite), removed the leftover staging directory, eliminated both canary artifacts, and restored healthy `2.1.4-5d96ab48` with all 3 guards open (`0`).

### 2.3 Test 3 — `B7_TARGET_STARTED` `SIGKILL` (`-9`) + Real `systemctl reboot` #1 → Host-Autonomous Boot Recovery
- **Transaction ID**: `d17b9c892a748f535e0b9c1ed6b71941032ced8bf7c40dced93bb168cdbabff2` (file SHA256 `30e6f8a1978ad82a3166775802b2a07aad649ffce13e14ce94793231c42e63f3`).
- **Pre-reboot state (`boot_id=12f3f772...`)**: Child killed with `-9` at `B7_TARGET_STARTED` (`GH_BROKER_IMAGE=local/n3w-mosquitto:2.1.2-3184566d`, `target_writes_possible=true`, canary `.bota08_batch3_b7_reboot_canary` present, volatile `/run/n3w-t1-core-updater/allow-broker-start.token` present, `--check-broker-cert-lifecycle` blocked with `1`), followed by real `systemctl reboot`.
- **Post-reboot autonomous convergence (`boot_id=dcfca7ef...`)**: Volatile `/run` start token disappeared across reboot; systemd boot recovery (`n3w-t1-ha-recovery-startup.service` / `n3w-t1-ha-recovery-retry.service`, `recovery_unit_evidence_in_journal=true`) converged **purely autonomously** (zero manual `--resume-pending`) to `B10B_ROLLED_BACK` (`failure_code=broker_target_start_interrupted`), atomically swapped `/var/lib/n3wfc4-broker` via ext4 `renameat2` (`39` → `60328`, `step=CLEANED`), eliminated `.bota08_batch3_b7_reboot_canary`, restored `dynamic-security.json` (`b319d002...`), restored `local/n3w-mosquitto:2.1.4-5d96ab48` (`dynamic`), `0` Docker volumes, all 3 guards `0`.

### 2.4 Test 4 — Symmetric `B10A_COMMITTED` + Real `systemctl reboot` #2 Immutability
- **Clean symmetric transitions before Reboot #2**:
  1. `2.1.4-5d96ab48` → `2.1.2-3184566d`: `B10A_COMMITTED` (Tx `852aa551a376a5c79f3b3a6fe03ab23ffaacab26b349aa474f396a17844f5627`).
  2. `2.1.2-3184566d` → `2.1.4-5d96ab48` (using frozen `infra/n3w-t1/upgrades/broker-2.1.4.json` + `e20fd5e3...` archive): `B10A_COMMITTED` (Tx `3e183a90de14990b71bfd6a6098bf9cc696a1aac791fd57614bab88b0d5596d5`, `broker-upgrade.json` SHA256 `066c1a823f2974966fd7af9bed63816873bec1d3db1512e9701ba776c4feb6cc`).
- **Post-Reboot #2 immutability (`boot_id=bb200ec6...`)**:
  - `broker-upgrade.json` SHA256 remained byte-identical across real reboot (`066c1a823f2974966fd7af9bed63816873bec1d3db1512e9701ba776c4feb6cc`, zero replay).
  - `/var/lib/n3wfc4-broker` inode remained unchanged (`60328 == 60328`).
  - Explicit `--resume-pending` returned `0` without altering `broker-upgrade.json`.
  - Native post-reboot stack converged healthy: `local/n3w-mosquitto:2.1.4-5d96ab48` (`sha256:77c0c69f...`, `dynamic`), `homeassistant_http_status=401`, `mqtt_authenticated={homeassistant:true, manager:true}`, `docker_volumes=[]`, all 3 guards `0`, `dynamic-security.json` `b319d002...` (semantic `38c3c8d2...`), `homeassistant-usb-upgrade.json` unchanged (`f99faf6d...`).

---

## 3. Operational Observation Noted for `BOTA-09` & Future Packaging

- On spare T1, `n3w-t1-ha-recovery-startup.service` and `n3w-t1-ha-recovery-retry.service` both fired cleanly on boot because `homeassistant-usb-upgrade.json` is already present. For a **fresh future T1 that has never run a Home Assistant OTA**, `infra/n3w-t1/systemd/n3w-t1-ha-recovery-startup.service` and `n3w-t1-ha-recovery-retry.service` currently gate on `ConditionPathExists=/var/lib/n3w-t1-core-updater/homeassistant-usb-upgrade.json`; before production packaging / R10, adding `ConditionPathExists=|/var/lib/n3w-t1-core-updater/broker-upgrade.json` (triggering condition OR) will ensure Broker-only OTA boot recovery works even on devices with zero prior HA OTA history. Recorded as a non-blocking follow-up item for `BOTA-09` and the downstream Updater packaging stage.

---

## 4. `BOTA-08` Overall Closure

All 3 batches of `BOTA-08` (Batch 1 `B10A_COMMITTED` + `KF-160 GUARDED`, Batch 2 real fault-injection `B10B_ROLLED_BACK` + dynamic `/` capacity guards, Batch 3 real `SIGKILL` + 2 real `systemctl reboot` cycles) are `CLOSED_PASS` with `UNARCHIVED_CRITICAL_RESULT_COUNT=0`. Ready to proceed directly to **`BOTA-09`** (local independent provenance audit and stage closure, zero T1 mutation).
