# R8V13-10 Dynamic Capacity Insufficient Fault Injection Closure (2026-11-26)

## 1. Executive Summary

`R8V13-10` (V1.3 dynamic capacity insufficient fault injection) is **CLOSED_PASS**.

During pre-execution source review, a genuine V1.3 defect (**`KF-158`**) was discovered in `tools/n3w_t1_core_updater_ha_recovery_startup.py`: `U1 -> U2` passed `target_archive_size` instead of `0` (Layer-1 14 GiB media qualification only), preempting Layer-2 `U3` `target_archive` admission and blocking IPC error reporting and `replaceable_capacity_blocked_preparation()`. `KF-158` was repaired on host (`ac2b183bc7fea636e5f65a2cd53d6d5971805e43`, RED→GREEN regression tests passed), deterministically rebuilt (`26afb32ebc02d929818f2263d7b624f294c892692913f2de8cf732980911d3dd`, `509,176` bytes, 10/10 non-pyz control-plane files byte-identical), and deployed via controlled single-file `ha-recovery.pyz` replacement (`RESULT=R8V13_10_KF158_PYZ_REPLACEMENT_PASS`).

Using strictly non-destructive, reversible `fallocate` balloons (in isolated temporary paths outside `N3W-OTA/` and HA data, unconditionally cleaned in `finally`) without deleting any historical USB directory or replaying any terminal transaction, ALL 6 `R8V13-10` acceptance criteria passed live on spare T1 across `Tx C1`, `Tx C2`, `Tx C3`, and `Tx C4`:

1. **`target_archive` USB space insufficient (`Tx C1` & `Tx C2`)**: qualified 16GB USB entered `U3`, recorded `usb_capacity_events` (`target_archive, capacity_pass=false, actual_written_bytes=null`), set `failure_code=ha_usb_target_space_insufficient` before writing a single byte, exposed `error_code=ha_usb_target_space_insufficient` via `HaUsbIpcExecutor.status()`, and returned `PREPARE_WAITING_FOR_USB_SPACE` with zero repeated writes/events.
2. **Allowed same-transaction continuation (`Tx C1` & `Tx C3`)**: freeing USB space allowed the product timer/service to resume the exact same transaction (`Tx C1` naturally resumed to `U4`; `Tx C3` resumed after `predecessor_archive` block reusing verified `target.tar` with unchanged inode/mtime/size).
3. **Allowed fresh-PREPARE replacement vs forbidden non-blocked replacement (`Tx C2` vs `Tx C1`)**: capacity-blocked `U3` `Tx C2` (`0 B` written) was cleanly replaced by fresh PREPARE `Tx C3`, archiving `Tx C2` to `history/` while preserving `Tx C2`'s USB directory; non-blocked `U4` `Tx C1` rejected replacement PREPARE with `ha_usb_transaction_active`.
4. **`predecessor_archive` USB space insufficient (`Tx C3`)**: after writing `target.tar` (`835,309,535 B`), live free space (`1,097,416,704 B`) fell below read-only measured predecessor export (`2,448,527,360 B`); product failed closed before exporting a single byte (`ha_usb_predecessor_space_insufficient`, `predecessor.tar` absent, IPC error exact, `PREPARE_WAITING_FOR_USB_SPACE`), then resumed in-place to `U4` when space was restored.
5. **Post-stop `protected_data_backup` USB space insufficient (`Tx C3`)**: after `U7` quiesced services, read-only backup measurement (`2,179,072 B` required) exceeded live USB free (`1,196,032 B`); product persisted `protected_data_backup` `capacity_pass=false, actual_written_bytes=null`, failed closed before creating `ha-backup` (`ha_usb_backup_space_insufficient`), and **automatically restored exact healthy `2026.10.0`** (`ROLLED_BACK`, `pre_cutover_predecessor_restored=true`, `authorization_claimed=false`, `authorization_consumed=false`, self-test `2f64fc63...` PASS).
6. **Pre-stop (`Tx C1`) & post-stop (`Tx C4`) internal `/` space insufficient**: pre-stop `/` shortage (`1.99 GiB < 2.29 GiB`) failed closed at `U5 -> U4` (`ha_usb_install_revalidation_failed`) without stopping HA; post-stop `/` shortage injected during `U7` (`4.68 GB -> 1.99 GB < 2.29 GiB`) failed closed in `_validate_install_materials()` BEFORE `U8/U9` (`ha_usb_install_materials_unavailable`) and **automatically restored exact healthy `2026.10.0`** (`ROLLED_BACK`, `pre_cutover_predecessor_restored=true`, `authorization_claimed=false`, `authorization_consumed=false`, self-test `a3301865...` PASS, boot guard PASS).

**`KF-158` is now promoted to `GUARDED`**. Execution stops cleanly before `R8V13-11` (recovery / real fault injection).

---

## 2. Verified Physical Evidence (Sanitized)

```text
TARGET_REPOSITORY=chrenguo-stack/HomeAssistant_Anti
BRANCH=fix/r8v13-07-u11-pending-acceptance-reentry-20261126
TASK_ID=R8V13-10
R8V13_10_STATUS=PASS
KF_158_SOURCE_REPAIR_HEAD=ac2b183bc7fea636e5f65a2cd53d6d5971805e43
KF_158_PYZ_REPLACEMENT_RESULT=R8V13_10_KF158_PYZ_REPLACEMENT_PASS
OLD_RECOVERY_PYZ_SHA256=0357cdd27139aad8fbb768d59e69ae5b6ec45cacc2a0b7603ff0c7a3140c28c3
LIVE_RECOVERY_PYZ_SHA256=26afb32ebc02d929818f2263d7b624f294c892692913f2de8cf732980911d3dd
LIVE_RECOVERY_PYZ_SIZE=509176
TEN_NON_PYZ_INSTALLED_EXACT=true
HOST_ED25519_FINGERPRINT=SHA256:LmyuK0O6XX0IGPpTtBdaa/WEQgd7Msr0Swv4hubkqQE

TX_C1_ID=454288a11c9c86a0db0528435d6f42343d25e3db0ae996b814c3f6eee0d18065
TX_C1_TERMINAL_FILE_SHA256=bc72906bfed83e808b78c2e1f5a83a522435ca3981f0b34b97e52f37d1b6ceba
TX_C1_PROVEN=target_shortage_u3_block+natural_timer_same_tx_u4+non_blocked_u4_reject_replace+prestop_root_shortage_u5_to_u4+clean_u13a_2026_10_0

TX_C2_ID=639141c68ae19180352ab26d7c9bb27d3a544ba264b9e19e5e16d5dd253b458e
TX_C2_PROVEN=target_shortage_500MiB_u3_block+ipc_error_code+prepare_waiting_zero_repeat+fresh_prepare_replace_archived_usb_preserved

TX_C3_ID=70f017c9f0a1ed4a3ae159f719660be7d76251dc2a0238dc32ee35b7de13b2c5
TX_C3_TERMINAL_FILE_SHA256=97d484b88d5c5c44f10b6f0e894daf444aef1d5b148d12bbcffc39342305ab45
TX_C3_STATUS=ROLLED_BACK
TX_C3_PHASE=U7_HA_QUIESCED_DATA_BACKUP_PREPARING
TX_C3_FAILURE_CODE=ha_usb_backup_space_insufficient
TX_C3_PRE_CUTOVER_RESTORED=true
TX_C3_POST_RESTORE_SELF_TEST_SHA256=2f64fc638efa19f2a52c0b95965159577dd71a7bf77404fa764b2169deeb7af3
TX_C3_CAPACITY_EVENTS=[{"actual_written_bytes": 835309535, "available_bytes_after": 1097416704, "available_bytes_before": 1932730368, "capacity_pass": true, "operation": "target_archive", "required_bytes": 835313664}, {"actual_written_bytes": null, "available_bytes_after": null, "available_bytes_before": 1097416704, "capacity_pass": false, "operation": "predecessor_archive", "required_bytes": 2448527360}, {"actual_written_bytes": 2448522752, "available_bytes_after": 3583176704, "available_bytes_before": 6031704064, "capacity_pass": true, "operation": "predecessor_archive", "required_bytes": 2448527360}, {"actual_written_bytes": null, "available_bytes_after": null, "available_bytes_before": 1196032, "capacity_pass": false, "operation": "protected_data_backup", "required_bytes": 2179072}]

TX_C4_ID=e32c73efe2d8cba2f4339b552eedbfa1a3d0592a0eb21a8e1a4565b139598a86
TX_C4_TERMINAL_FILE_SHA256=49bad2b25fea9368feb47ced862156916adb326d401de37ddbe5cc644f4c855d
TX_C4_STATUS=ROLLED_BACK
TX_C4_PHASE=U7_HA_QUIESCED_DATA_BACKUP_PREPARING
TX_C4_FAILURE_CODE=ha_usb_install_materials_unavailable
TX_C4_RECOVERY_REQUIRED=false
TX_C4_PRE_CUTOVER_RESTORED=true
TX_C4_AUTHORIZATION_CLAIMED=false
TX_C4_AUTHORIZATION_CONSUMED=false
TX_C4_CAPACITY_EVENTS=[{"actual_written_bytes": 835309535, "available_bytes_after": 2747858944, "available_bytes_before": 3583172608, "capacity_pass": true, "operation": "target_archive", "required_bytes": 835313664}, {"actual_written_bytes": 2448522752, "available_bytes_after": 299331584, "available_bytes_before": 2747858944, "capacity_pass": true, "operation": "predecessor_archive", "required_bytes": 2448527360}, {"actual_written_bytes": 2187927, "available_bytes_after": 297132032, "available_bytes_before": 299331584, "capacity_pass": true, "operation": "protected_data_backup", "required_bytes": 2211840}]

FINAL_LAUNCH_SHA256=6df314ff886a9960c1ee9c52928391d4d36cc288242425bccb16ad1c00c8209d
HA_RUNNING_REF=local/n3w-homeassistant:2026.10.0-0c73235a
HA_RUNNING_ID=sha256:c261fa53f30508951833492ba2a19af6cfbb6aa8f2806b531d8f5c6599265306
FINAL_SELF_TEST_VERDICT=PASS
FINAL_SELF_TEST_SHA256=a33018658ec00b45b22beb93a802acad1d70f21700ba7552c150548cc440343d
BOOT_GUARD_CHECK=PASS
BALLOONS_ABSENT=true
HISTORICAL_USB_DIRS_COUNT=8
HISTORICAL_USB_DELETED=false
USB_AVAILABLE_BYTES_AFTER=297136128
ROOT_AVAILABLE_BYTES_AFTER=4681990144
KF_158_STATUS=GUARDED
R8V13_11_AUTO_ADVANCE=false
```

---

## 3. Next Gate & Storage Notice Before `R8V13-11`

- Spare T1 is now healthy on exact `local/n3w-homeassistant:2026.10.0-0c73235a` (ready forward baseline `2026.10.0 -> 2026.10.4` for `R8V13-11`–`R8V13-13`), with zero temporary balloons remaining and `/` at `4.36 GiB` free.
- Because `R8V13-10` strictly obeyed the non-deletion rule (all 8 historical/test `N3W-OTA/` directories preserved), the current bound USB now has **`297,136,128` bytes (~`283 MiB`) free**.
- Before starting **`R8V13-11`** (recovery / real fault injection, requiring ~`3.06 GiB` per fresh `2026.10.0 -> 2026.10.4` transaction), the operator must explicitly choose and authorize one of:
  1. Swap in a larger/freshly prepared qualified 16GB+ ext4 USB stick, OR
  2. Explicitly authorize bounded cleanup of already-archived non-user R8 test directories on the current spare-T1 USB (`Tx A`, `Tx B1`, `Tx B2`, `Tx C1`–`Tx C4`) while preserving any user files.
