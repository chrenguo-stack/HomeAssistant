# R8V13-13 Critical Interruption & Reboot Resume Physical Acceptance Design (2026-11-27)

## 1. Approved Scope & Preconditions

- **Repository**: `chrenguo-stack/HomeAssistant_Anti` ONLY (branch `fix/r8v13-07-u11-pending-acceptance-reentry-20261126`).
- **Live updater**: `ha-recovery.pyz` = `26afb32ebc02d929818f2263d7b624f294c892692913f2de8cf732980911d3dd` (**zero product code changes required**).
- **Pre-R8V13-13 baseline**:
  - Terminal `Tx D2`: `ce8133db68c57058166e84983dca53b21cd7842f5b5f8fc380bacfd5349106e2` (`f78fdb0c...`, `ROLLED_BACK / U13B_ROLLED_BACK`, `recovery_required=false`, **NO-REPLAY**).
  - Running HA: `local/n3w-homeassistant:2026.10.0-0c73235a` (`sha256:c261fa53...`), live launch SHA256 `fd2122b06198ddefb4641b07fac7e06289a46bed9fc24f2aaf0419395ba6958c` (inode `92`).
  - Target archive source: `N3W-OTA/f16cc8ee.../target.tar` (`835,309,535` bytes, `eba1da95...`).

## 2. Approved Execution Packages

1. **Step 0 — Pre-R8V13-13 USB Allowlist Cleanup** (~5s):
   - Script: `tools/execution_packages/n3w/t1_ota_r8v13_13/N3W_T1_R8V13_13_PRE_USB_ALLOWLIST_CLEANUP_20261127.py`
   - Approval env: `N3W_T1_R8V13_13_USB_CLEANUP_APPROVED=YES`
   - Deletes ONLY archived `Tx D1` (`43dac755...`) and `Tx D2` (`ce8133db...`) on bound USB `b72ac2fc-...`, restoring ~`18.58 GiB` free headroom while preserving `f16cc8ee...`, `f6eb053e...`, and all non-OTA top-level entries.

2. **Step 1 — Part 1 (`Tx E1` + `Tx E2`, Process-Level `SIGKILL` Interruption, No Host Reboot, ~40 min)**:
   - Script: `tools/execution_packages/n3w/t1_ota_r8v13_13/N3W_T1_R8V13_13_PART1_TX_E1_E2_SIGKILL_RECOVERY_20261127.py`
   - Approval env: `N3W_T1_R8V13_13_PART1_APPROVED=YES`
   - **`Tx E1` (Boundary 1 — First Stop / `U7` interruption)**: `SIGKILL` `n3w-t1-ha-recovery-retry.service` right inside `U7_HA_QUIESCED_DATA_BACKUP_PREPARING` (`predecessor_start` persisted, HA stopped, `authorization_claimed=False`) → real `n3w-t1-ha-recovery-startup.service` + `retry.timer` recovery → `ROLLED_BACK` (`pre_cutover_predecessor_restored=True`, `failure_code=ha_usb_pre_cutover_interrupted`, authorization never claimed/consumed).
   - **`Tx E2` (Boundary 2 — Post-Predecessor-Release / `U10` interruption)**: `SIGKILL` `n3w-t1-ha-recovery-retry.service` immediately on entering `U10_INTERNAL_PREDECESSOR_CAPACITY_RELEASED` (`authorization_consumed=True`, `2026.10.0` deleted, before `target_activation`) → verify boot guard blocks start (`rc != 0`) and `2026.10.0` absent → real `startup.service` + `retry.timer` `_reconcile_predecessor_release()` reloads exact `2026.10.0` from USB (`predecessor_reload_identity`), no auth replay, no duplicate delete, commits durable `U13B_ROLLED_BACK`.

3. **Step 2 — Part 2 (`Tx E3` + `Tx E4`, 2 Real Host Reboots `systemctl reboot`, ~75 min)**:
   - Script: `tools/execution_packages/n3w/t1_ota_r8v13_13/N3W_T1_R8V13_13_PART2_TX_E3_E4_REBOOT_PERSISTENCE_20261127.py`
   - Approval env: `N3W_T1_R8V13_13_PART2_APPROVED=YES`
   - **`Tx E3` (Boundary 3 — Pre-commit `U11` Real Reboot + `KF-155` Boot Takeover, AND Boundary 4 — Post-`PUBLISHED` / Service-Start Secondary `SIGKILL`)**:
     - Enter `U11` (`WRITES_POSSIBLE`), write benign canary `.r8v13_13_precommit_canary`, `SIGKILL` `retry.service`, `sync`, execute real `systemctl reboot` #1.
     - Confirm `boot_id` changed; do NOT manually mount USB during rollback (proves `PrivateMounts=yes` autonomous recovery if fstab absent).
     - Observe `startup.service` / `retry.service` autonomous rollback; right after `ha_data_restore.step == PUBLISHED`, `predecessor_load_identity` recorded, and `SERVICES_UNIT` active/activating (before `U13B`), record `published_inode` and `SIGKILL` `retry.service`.
     - Observe natural `retry.timer` finish `U13B_ROLLED_BACK` with **zero duplicate delete**, **zero duplicate data swap** (`final_inode == published_inode != pre_reboot_inode`), canary removed, `PROTECTED_DATA_COMPARE=PASS`, exact `2026.10.0` healthy, `SELF_TEST=PASS`.
   - **`Tx E4` (Boundary 5 — Post-Commit `U13A_COMMITTED` Real Reboot)**:
     - Complete fresh `2026.10.0 -> 2026.10.4` normal upgrade to `U13A_COMMITTED`; write benign `.r8v13_13_postcommit_keep` marker; execute real `systemctl reboot` #2.
     - Confirm `boot_id` changed; wait for `SERVICES_UNIT` active + 1 full 30s `retry.timer` tick; verify `TX_E4` file SHA256 unchanged byte-for-byte, post-commit marker intact (cleaned after verification), exact `2026.10.4-5881590f` healthy, `2026.10.0 NOT_FOUND`, `SELF_TEST=PASS`, `BOOT_GUARD_RC=0`, `IPC=COMMITTED`.

## 3. Closure Target

- After Step 0 + Step 1 + Step 2 all PASS, archive `R8V13-13` as `CLOSED_PASS` in `STAGE_EXECUTION_PLAN_TEMPLATE.md`, `N3W_CURRENT_STATE.md`, and `N3W_CURRENT_STATE_INDEX.md`, then stop cleanly before `R8V13-14` (final R8 V1.3 acceptance conclusion).
