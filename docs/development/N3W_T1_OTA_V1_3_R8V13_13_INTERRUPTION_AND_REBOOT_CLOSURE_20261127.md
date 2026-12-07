# R8V13-13 Critical Interruption & Real-Reboot Resume Physical Acceptance Closure (2026-11-27)

## 1. Executive Summary

`R8V13-13` (critical persistence-boundary interruption and real-reboot resume physical acceptance) is **CLOSED_PASS**, and **`KF-159` is promoted to `GUARDED`**.

Across 4 fresh physical transactions (**Tx E1**, **Tx E2**, **Tx E3**, **Tx E4**) including **3 sudden `SIGKILL` interruptions** and **2 real host reboots (`systemctl reboot`)** on spare T1, all 5 required persistence boundaries were verified end-to-end under product `n3w-t1-ha-recovery-startup.service` and `n3w-t1-ha-recovery-retry.service+timer` ownership:

1. **Boundary 1 — First-Stop / `U7` `SIGKILL` Interruption (`Tx E1`)**:
   - Fresh `Tx E1` (`dd1e8b36...`, `2026.10.0 -> 2026.10.4`) was `SIGKILL`ed immediately on entering `U7_HA_QUIESCED_DATA_BACKUP_PREPARING` (`predecessor_start` persisted, HA stopped, `authorization_claimed=False`).
   - Natural `retry.timer` autonomously restored `n3wfc4-services-activation.service` and committed terminal `ROLLED_BACK` (`a0880638...`, `failure_code=ha_usb_pre_cutover_interrupted`, `pre_cutover_predecessor_restored=True`, `recovery_required=False`, `authorization_claimed=False`, `authorization_consumed=False`, `SELF_TEST=bbb355f6...`).
2. **Boundary 2 — Post-Predecessor-Release / `U10` `SIGKILL` Interruption (`Tx E2`)**:
   - Fresh `Tx E2` (`4f7f9b7e...`, `2026.10.0 -> 2026.10.4`) was `SIGKILL`ed immediately on entering `U10_INTERNAL_PREDECESSOR_CAPACITY_RELEASED` (`predecessor_release_observed=True`, `2026.10.0 NOT_FOUND`, `boot_guard_blocked=true`, `target_load_identity=False`, `authorization_consumed=True`).
   - Product `_reconcile_predecessor_release()` reconciled actual image state without replaying the consumed authorization or repeating deletes, reloaded exact `2026.10.0` from USB (`77f90194...`), restarted services, passed health, and committed durable `U13B_ROLLED_BACK` (`b7737f51...`, `FINAL_LAUNCH=fd2122b0...`, `INODE=92`, `PROTECTED_DATA_COMPARE=PASS`, `SELF_TEST=6bae5774...`, `BOOT_GUARD_CHECK=PASS`).
3. **Boundary 5 — Post-Commit `U13A_COMMITTED` Real Reboot #1 (`Tx E3`)**:
   - Fresh `Tx E3` (`0edccc61...`, `2026.10.0 -> 2026.10.4`) committed cleanly to `U13A_COMMITTED` (`c7554758...`, exact `2026.10.4-5881590f`, `launch_sha256=f2e9a8c0...`, `INODE=92`, `SELF_TEST=2b9c0d5b...`).
   - Wrote durable `.r8v13_13_postcommit_keep` marker and executed real `systemctl reboot` #1 (`boot_id`: `11e64568-... -> 50ee67eb-...`).
   - After services started and a full 30s `retry.timer` cycle elapsed: `Tx E3` file SHA256 remained **byte-for-byte unchanged** (`c7554758...`), post-commit marker remained intact, exact `2026.10.4-5881590f` healthy (`2026.10.0 NOT_FOUND`, `INODE=92`, `SELF_TEST=bcae12bf...`, `IPC=COMMITTED`, `BOOT_GUARD_RC=0`).
4. **Boundary 3 — Pre-Commit `U11` Real Reboot #2 + `KF-155` Boot Takeover + `KF-159` Discovery & Live Fix (`Tx E4`)**:
   - Fresh `Tx E4` (`6d0f36d1...`, `2026.10.4 -> 2026.10.0` using preserved exact `2026.10.0` archive `e52d1277...`) crossed cutover into `U11 WRITES_POSSIBLE`, wrote benign canary `.r8v13_13_precommit_canary`, stopped `retry.timer`, `SIGKILL`ed `retry.service`, synced, and executed real `systemctl reboot` #2 (`boot_id`: `50ee67eb-... -> 12f3f772-...`).
   - On reboot with host USB unmounted (`POST_REBOOT_2_HOST_USB_MOUNTED=false`), `startup.service` marked `recovery_required=True` and handed off to `retry.service` (`PrivateMounts=yes`), which exposed genuine P0 product defect **`KF-159`**: `mount_original_for_recovery()` intentionally mounted USB `ro,noload`, yet `verify_rollback_materials(data_restore=True)` called `verify_backup()` with default `allow_read_only=False`, failing every 90s with `ha_usb_original_mount_not_writable`.
   - `KF-159` was repaired in 2 lines (`8bf8a94c071a0db2f6f9f2c12d2f5100b3dadd85`, RED→GREEN in `test_n3w_t1_ota_r8v13_13_kf159_ro_rollback_verify.py`, 224 passed / 0 failed across HA updater suites), deterministically built (`a9339b217b72d537d5895cc90c06fe0a8fe6f40476abf790ae5e174cbe1c8e15`, `509,280` bytes, 10/10 non-pyz byte-identical), and atomically deployed as a single-file `ha-recovery.pyz` replacement (`de7748da...`, `KF159_PYZ_REPLACEMENT_PASS=true`) **without mounting USB on the host or mutating `Tx E4`**.
   - Natural `retry.service` (`PrivateMounts=yes`, `ro,noload` USB) then autonomously passed `verify_rollback_materials(data_restore=True)`, released `2026.10.0`, atomically swapped protected HA data (`inode 92 -> 32`), reloaded exact `2026.10.4` (`6502b8cd...`), and started `n3wfc4-services-activation.service`.
5. **Boundary 4 — Post-`PUBLISHED` / Service-Start Secondary `SIGKILL` (`Tx E4`)**:
   - Immediately after `ha_data_restore.step == PUBLISHED`, `predecessor_load_identity` recorded, and `n3wfc4-services-activation.service` `activating` (before `U13B`), `retry.service` was `SIGKILL`ed (`TX_E4_PUBLISHED_SIGKILL_CAPTURED=true|published_inode=32`).
   - Natural `retry.timer` resumed health verification without repeating image deletion or data swap (`TX_E4_INODE_CHAIN=pre:92|pub:32|final:32`) and committed durable `U13B_ROLLED_BACK` (`f99faf6d...`, canary absent, `PROTECTED_DATA_COMPARE=PASS`, `NORMALIZED_LAUNCH=f2e9a8c0...`, `NEW_LIVE_LAUNCH=fde7b0a0...`, `SELF_TEST=7f9037be...`, `BOOT_GUARD_CHECK=PASS`, `IPC=ROLLED_BACK`).

---

## 2. Verified Physical Evidence (Sanitized)

```text
TARGET_REPOSITORY=chrenguo-stack/HomeAssistant_Anti
BRANCH=fix/r8v13-07-u11-pending-acceptance-reentry-20261126
TASK_ID=R8V13-13
R8V13_13_STATUS=PASS
HOST_ED25519_FINGERPRINT=SHA256:LmyuK0O6XX0IGPpTtBdaa/WEQgd7Msr0Swv4hubkqQE

KF_159_SOURCE_REPAIR_HEAD=8bf8a94c071a0db2f6f9f2c12d2f5100b3dadd85
KF_159_EXECUTOR_HEAD=de7748da1d6fc99b2b7bb9869aa6b83fc7cda303
KF_159_STATUS=GUARDED
OLD_RECOVERY_PYZ_SHA256=26afb32ebc02d929818f2263d7b624f294c892692913f2de8cf732980911d3dd
LIVE_RECOVERY_PYZ_SHA256=a9339b217b72d537d5895cc90c06fe0a8fe6f40476abf790ae5e174cbe1c8e15
LIVE_RECOVERY_PYZ_SIZE=509280
TEN_NON_PYZ_INSTALLED_EXACT=true

TX_E1_ID=dd1e8b3683da96ed6b8394f96160a09e9738c48152e81a43bcc8fe2c03242ac7
TX_E1_TERMINAL_FILE_SHA256=a08806386e09687c7d81fb3130d84b0221aae63f3e347a52878ae772beffe046
TX_E1_BOUNDARY=U7_FIRST_STOP_SIGKILL
TX_E1_RESULT=ROLLED_BACK|ha_usb_pre_cutover_interrupted|pre_cutover_predecessor_restored=true|auth_claimed=false
TX_E1_SELF_TEST_SHA256=bbb355f634a3071a6b28809b943934834769f46ffa104f14c5ce6e932c37d8b0

TX_E2_ID=4f7f9b7e91a35fd93a68add0dc09463b5854bae1333e866d003a74ea61f4dafa
TX_E2_TERMINAL_FILE_SHA256=b7737f51bcd5ac6adb044a39384a14e3413f0f2a2e8b4eb0edb854072a10049e
TX_E2_BOUNDARY=U10_POST_PREDECESSOR_RELEASE_SIGKILL
TX_E2_RESULT=U13B_ROLLED_BACK|boot_guard_blocked=true|pred_image_absent_at_kill=true|reload=77f9019474c5256bfb249bb381743cbf0f18c4341236f0b61205a67139d64686
TX_E2_SELF_TEST_SHA256=6bae57743db63a02c062193f119ff026b1576731bcb418d386157a414931dc4a

TX_E3_ID=0edccc61cec913b78c9e45d2009ef34eee4db9597b2f9451a8e500b062ecfffd
TX_E3_TERMINAL_FILE_SHA256=c7554758f11088e39c0d019faaf36eb5c263e0226d324d6b35836daacfb31fa1
TX_E3_BOUNDARY=POST_COMMIT_U13A_REAL_REBOOT_1
TX_E3_REBOOT_BOOT_ID_CHANGE=11e64568-9969-454a-b755-eaedec3848f9->50ee67eb-157e-4ace-9cca-76718cecf459
TX_E3_FILE_SHA256_UNCHANGED=true
TX_E3_POSTCOMMIT_DATA_PRESERVED=true
TX_E3_POST_REBOOT_SELF_TEST_SHA256=bcae12bf11ca30a5b195274608fc71e76b4bf285da7a115df108d84d3321b4f2

TX_E4_ID=6d0f36d1dfa8584477f2046bad5cb3ccf5458fea75b27da34a49c71e3758f102
TX_E4_PRE_PATCH_FILE_SHA256=817bcf82999c79dc0f6952f19f43d1dffa274ad2b98755b680ed0fe88561f142
TX_E4_TERMINAL_FILE_SHA256=f99faf6ddf1858649ed52cb5b9a940a691001487fe4b56681cd5b02daa2ba2ba
TX_E4_BOUNDARY=PRE_COMMIT_U11_REAL_REBOOT_2_AND_POST_PUBLISHED_SECONDARY_SIGKILL
TX_E4_REBOOT_BOOT_ID_CHANGE=50ee67eb-157e-4ace-9cca-76718cecf459->12f3f772-55b3-4f25-accc-3f6e7498914a
TX_E4_POST_REBOOT_HOST_USB_MOUNTED=false
TX_E4_INODE_CHAIN=pre:92|pub:32|final:32
TX_E4_PREDECESSOR_LOAD_SHA256=6502b8cdbf706d746e32311fdaa39ffc5ca703d76f766806bbb21d3c71278d1f
TX_E4_PRECOMMIT_CANARY_ABSENT=true
TX_E4_IPC_FINAL={"error_code": null, "phase": "ROLLED_BACK", "progress_percent": null}
TX_E4_TERMINAL_NO_REPLAY=true

HA_RUNNING_REF=local/n3w-homeassistant:2026.10.4-5881590f
HA_RUNNING_ID=sha256:31bc185bfa185ed3dddce2f5bab867eb7d4ae96302bfd8b7f839fb0a9d5b7365
TARGET_2026_10_0_STATUS=NOT_FOUND
NORMALIZED_LAUNCH_SHA256=f2e9a8c07afe2887ebfd31ef176a74040251ed592ea866ef083708b63e4e20a1
NEW_LIVE_LAUNCH_SHA256=fde7b0a0fa8e67eb263c371752276f507328b00b817fbe151217cf693346afb0
FINAL_HA_DATA_INODE=32
FINAL_PROTECTED_DATA_COMPARE=PASS
FINAL_SELF_TEST_SHA256=7f9037be027e1665f81487deb0fad64d1466183c22369b8033ae507b93881984
BOOT_GUARD_CHECK=PASS
USB_AVAILABLE_BYTES_AFTER=5194285056
ROOT_AVAILABLE_BYTES_AFTER=4671590400
```

---

## 3. Execution Packages & Tests Archived

- `tools/execution_packages/n3w/t1_ota_r8v13_13/N3W_T1_R8V13_13_PRE_USB_ALLOWLIST_CLEANUP_20261127.py`
- `tools/execution_packages/n3w/t1_ota_r8v13_13/N3W_T1_R8V13_13_PART1_TX_E1_E2_SIGKILL_RECOVERY_20261127.py`
- `tools/execution_packages/n3w/t1_ota_r8v13_13/N3W_T1_R8V13_13_PART2_TX_E3_E4_REBOOT_PERSISTENCE_20261127.py`
- `tools/execution_packages/n3w/t1_ota_r8v13_13/N3W_T1_R8V13_13_PART2_BOUNDARY5_AND_BOUNDARY34_REBOOT_20261127.py`
- `tools/execution_packages/n3w/t1_ota_r8v13_13/N3W_T1_R8V13_13_KF159_PYZ_REPLACEMENT_AND_TX_E4_CLOSURE_20261127.py`
- `tests/tools/test_n3w_t1_ota_r8v13_13_kf159_ro_rollback_verify.py`
- `tests/tools/test_n3w_t1_ota_r8v13_13_executors.py`
