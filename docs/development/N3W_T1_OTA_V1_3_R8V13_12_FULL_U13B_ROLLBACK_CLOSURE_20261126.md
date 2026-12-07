# R8V13-12 Full U13B Rollback Physical Acceptance Closure (2026-11-27)

## 1. Executive Summary

`R8V13-12` (full destructive-boundary `U13B_ROLLED_BACK` physical acceptance) is **CLOSED_PASS**.

Using the representative post-cutover failure selected in `R8V13-11` (**Tx D2**, `ce8133db68c57058166e84983dca53b21cd7842f5b5f8fc380bacfd5349106e2`, `2026.10.0-0c73235a -> 2026.10.4-5881590f`), the product state machine crossed every destructive boundary (`U9` authorization consumed, `U10` predecessor image deleted, target `2026.10.4` loaded/bound/started, `U11` `WRITES_POSSIBLE` with a real target-era canary file written to `/var/lib/n3wfc4-homeassistant`), failed target acceptance after 3 natural attempts, and autonomously executed complete rollback to durable **`U13B_ROLLED_BACK`**:

1. **Failed target image released**: `target_release_step = INTENT -> RELEASED`; `local/n3w-homeassistant:2026.10.4-5881590f` is `NOT_FOUND` in Docker.
2. **Exact protected HA data restored**: `ha_data_restore.step = EXCHANGE_PENDING -> PUBLISHED` with physical ext4 inode exchange (`original_inode=73 -> staged_inode=92 -> live=92`), completely eliminating the target-era canary file (`.r8v13_11_target_write_canary` absent) while passing real protected-data baseline comparison (`PROTECTED_DATA_COMPARE=PASS`).
3. **Exact predecessor image reloaded**: `ha_data_restore.predecessor_load_identity.archive_sha256 = 77f9019474c5256bfb249bb381743cbf0f18c4341236f0b61205a67139d64686`; HA is running exact `local/n3w-homeassistant:2026.10.0-0c73235a` (`sha256:c261fa53f30508951833492ba2a19af6cfbb6aa8f2806b531d8f5c6599265306`).
4. **Business health rebuilt before marking rollback complete**: product held `ACTIVE / rec=True` across 2 pending health ticks after `PUBLISHED`, and committed durable `U13B_ROLLED_BACK` only after monitoring & data health passed (`SELF_TEST=PASS|8dab783d...`, `BOOT_GUARD_RC=0`).
5. **User-facing terminal contract**: `HaUsbIpcExecutor.status()` reports `{"error_code": "ha_usb_target_acceptance_evidence_unavailable", "phase": "ROLLED_BACK", "progress_percent": null}` ("升级失败，系统已自动恢复原版本").

---

## 2. Verified Physical Evidence (Sanitized)

```text
TARGET_REPOSITORY=chrenguo-stack/HomeAssistant_Anti
BRANCH=fix/r8v13-07-u11-pending-acceptance-reentry-20261126
TASK_ID=R8V13-12
R8V13_12_STATUS=PASS
LIVE_RECOVERY_PYZ_SHA256=26afb32ebc02d929818f2263d7b624f294c892692913f2de8cf732980911d3dd
HOST_ED25519_FINGERPRINT=SHA256:LmyuK0O6XX0IGPpTtBdaa/WEQgd7Msr0Swv4hubkqQE

TX_D2_ID=ce8133db68c57058166e84983dca53b21cd7842f5b5f8fc380bacfd5349106e2
TX_D2_TERMINAL_FILE_SHA256=f78fdb0c59b019657ce7c54fd4f6cdfb03a76ec63e3e789f9ae0a7b7e3c96ec2
TX_D2_STATUS=ROLLED_BACK
TX_D2_PHASE=U13B_ROLLED_BACK
TX_D2_FAILURE_CODE=ha_usb_target_acceptance_evidence_unavailable
TX_D2_RECOVERY_REQUIRED=false
TX_D2_AUTHORIZATION_CLAIMED=true
TX_D2_AUTHORIZATION_CONSUMED=true
TX_D2_TERMINAL_NO_REPLAY=true

TX_D2_TARGET_RELEASE_STEP=RELEASED
TX_D2_DATA_RESTORE_STEP=PUBLISHED
TX_D2_INODE_EXCHANGE=orig:73|staged:92|live:92
TX_D2_PREDECESSOR_LOAD_SHA256=77f9019474c5256bfb249bb381743cbf0f18c4341236f0b61205a67139d64686
TX_D2_USB_CAPACITY_EVENTS=[{"actual_written_bytes": 835309535, "available_bytes_after": 15827058688, "available_bytes_before": 16662372352, "capacity_pass": true, "operation": "target_archive", "required_bytes": 835313664}, {"actual_written_bytes": 2448522752, "available_bytes_after": 13378531328, "available_bytes_before": 15827058688, "capacity_pass": true, "operation": "predecessor_archive", "required_bytes": 2448527360}, {"actual_written_bytes": 2247074, "available_bytes_after": 13376274432, "available_bytes_before": 13378531328, "capacity_pass": true, "operation": "protected_data_backup", "required_bytes": 2269184}]

HA_RUNNING_REF=local/n3w-homeassistant:2026.10.0-0c73235a
HA_RUNNING_ID=sha256:c261fa53f30508951833492ba2a19af6cfbb6aa8f2806b531d8f5c6599265306
TARGET_2026_10_4_STATUS=NOT_FOUND
NORMALIZED_LAUNCH_SHA256=6df314ff886a9960c1ee9c52928391d4d36cc288242425bccb16ad1c00c8209d
NEW_LIVE_LAUNCH_SHA256=fd2122b06198ddefb4641b07fac7e06289a46bed9fc24f2aaf0419395ba6958c
CANARY_ABSENT=true
PROTECTED_DATA_COMPARE=PASS
SELF_TEST_VERDICT=PASS
SELF_TEST_SHA256=8dab783df5871289819680021daade4a72994df4771187f395dd3762479d84e4
IPC_FINAL={"error_code": "ha_usb_target_acceptance_evidence_unavailable", "phase": "ROLLED_BACK", "progress_percent": null}
IPC_SOCKET_STATE=active
BOOT_GUARD_CHECK=PASS
USB_AVAILABLE_BYTES_AFTER=13376274432
ROOT_AVAILABLE_BYTES_AFTER=4677107712
R8V13_13_AUTO_ADVANCE=false
```

---

## 3. Next Gate

- Spare T1 is healthy on exact `local/n3w-homeassistant:2026.10.0-0c73235a` with new post-restore live launch SHA256 `fd2122b06198ddefb4641b07fac7e06289a46bed9fc24f2aaf0419395ba6958c`, `12.46 GiB` free on bound USB, and `4.36 GiB` free on `/`.
- Execution stops cleanly before **`R8V13-13`** (critical interruption / power-loss resume acceptance), which requires separate design review and explicit authorization.
