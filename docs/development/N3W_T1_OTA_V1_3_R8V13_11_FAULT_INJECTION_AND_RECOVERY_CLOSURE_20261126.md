# R8V13-11 Recovery & Real Fault Injection Closure (2026-11-27)

## 1. Executive Summary

`R8V13-11` (recovery & real fault injection) is **CLOSED_PASS**.

On spare T1 running exact V1.3 `ha-recovery.pyz` (`26afb32ebc02d929818f2263d7b624f294c892692913f2de8cf732980911d3dd`, `KF-156`/`KF-157`/`KF-158` all `GUARDED`), two fresh `2026.10.0 -> 2026.10.4` transactions (**Tx D1** and **Tx D2**) proved all 5 required fault classes and auxiliary observation/IPC outage isolation end-to-end under product `n3w-t1-ha-recovery-retry.service + timer` ownership, with zero product code changes and zero real database corruption:

1. **Archive / identity drift — pre-stop (`Tx D1` Sub-case 1a)**: flipping 1 byte at offset `835,305,439` of `N3W-OTA/<Tx D1>/target.tar` at `U4` caused `U5` `verify_install_materials()` to fail closed back to `U4` (`ha_usb_install_revalidation_failed`) without stopping HA or claiming authorization.
2. **Archive / identity drift — post-release & target load failure (`Tx D1` Sub-case 1b)**: after restoring the byte and advancing through `U5 -> U9` (authorization consumed, `2026.10.0` predecessor image released), flipping 1 byte at offset `835,305,439` caused `U10` `load_target_after_release()` to reject the corrupted archive before `docker load` (`TX_D1_ARCHIVE_DRIFT_LOGGED=true`, `tload=False`), triggering automatic `_reconcile_predecessor_release()` to reload exact `2026.10.0` (`77f90194...`) from USB, restart services, verify health across 2 natural retry ticks, and commit durable `U13B_ROLLED_BACK` (`ba333090...`).
3. **Target start/runtime & business acceptance failure (`Tx D2`)**: after real cutover into `U11_TARGET_INSTALLED_STARTED` (`target_activation=WRITES_POSSIBLE`), stopping `n3wfc4-services-activation.service` simulated target runtime failure; `--check-application-start` boot guard blocked unpermitted target restart (`boot_guard_blocked=true`); natural 30s timer exhausted all 3 acceptance attempts (`attempts=1 -> 2 -> 3`) and persisted `failure_code=ha_usb_target_acceptance_evidence_unavailable`, `recovery_required=true`.
4. **Protected-data rollback (`Tx D2`)**: a benign target-era canary file (`/var/lib/n3wfc4-homeassistant/.r8v13_11_target_write_canary`) written during `U11` was completely removed by product `restore_preupgrade_data()` (`EXCHANGE_PENDING -> PUBLISHED`, ext4 directory inode exchanged `73 -> 92`), while real protected-data baseline comparison returned `PASS`.
5. **Recovery-health pending & auxiliary IPC outage isolation (`Tx D2`)**: stopping `n3w-t1-ha-ota-ipc.service` and `n3w-t1-ha-ota-ipc.socket` (`inactive`) during `U11` did not interrupt or delay product recovery; after `dstep=PUBLISHED`, the retry worker held `ACTIVE / rec=True` across 2 natural timer re-entry ticks until restored `2026.10.0` health actually passed, never prematurely closing `U13B` and never re-running data exchange.

---

## 2. Verified Physical Evidence (Sanitized)

```text
TARGET_REPOSITORY=chrenguo-stack/HomeAssistant_Anti
BRANCH=fix/r8v13-07-u11-pending-acceptance-reentry-20261126
TASK_ID=R8V13-11
R8V13_11_STATUS=PASS
LIVE_RECOVERY_PYZ_SHA256=26afb32ebc02d929818f2263d7b624f294c892692913f2de8cf732980911d3dd
HOST_ED25519_FINGERPRINT=SHA256:LmyuK0O6XX0IGPpTtBdaa/WEQgd7Msr0Swv4hubkqQE

PART1_EXECUTOR=tools/execution_packages/n3w/t1_ota_r8v13_11/N3W_T1_R8V13_11_PART1_TX_D1_DRIFT_AND_LOAD_FAILURE_20261126.py
PART1_EXECUTOR_COMMIT=3e4261a13d1fed8d0a8ee10161827d7305d16c21
PART1_RESULT=R8V13_11_PART1_TX_D1_PASS
TX_D1_ID=43dac75536acb22e482129766b777119f25e7a1a33523dde64360864f6692f72
TX_D1_TERMINAL_FILE_SHA256=ba333090033152052fc6d723ccf3bd99b1e7f9bf6436310087f9cdf49b17ac1c
TX_D1_SUBCASE_1A_PRESTOP_ARCHIVE_DRIFT=PASS
TX_D1_SUBCASE_1B_POST_RELEASE_LOAD_FAIL_TO_U13B=PASS
TX_D1_ARCHIVE_DRIFT_LOGGED=true
TX_D1_PREDECESSOR_RELOAD_SHA256=77f9019474c5256bfb249bb381743cbf0f18c4341236f0b61205a67139d64686
TX_D1_FINAL_SELF_TEST_SHA256=e9b89935e2599c43c6a034ff624f4bcb36351110ce62442dc9e4c01205d5862d

PART2_EXECUTOR=tools/execution_packages/n3w/t1_ota_r8v13_11/N3W_T1_R8V13_11_12_PART2_TX_D2_U11_DATA_ROLLBACK_AND_U13B_20261126.py
PART2_EXECUTOR_COMMIT=eb28252cf9805a94942f905658fad904cc4c425e
TX_D2_ID=ce8133db68c57058166e84983dca53b21cd7842f5b5f8fc380bacfd5349106e2
TX_D2_TERMINAL_FILE_SHA256=f78fdb0c59b019657ce7c54fd4f6cdfb03a76ec63e3e789f9ae0a7b7e3c96ec2
TX_D2_STATUS=ROLLED_BACK
TX_D2_PHASE=U13B_ROLLED_BACK
TX_D2_FAILURE_CODE=ha_usb_target_acceptance_evidence_unavailable
TX_D2_ACCEPTANCE_ATTEMPTS=3
TX_D2_TARGET_RELEASE_STEP=RELEASED
TX_D2_DATA_RESTORE_STEP=PUBLISHED
TX_D2_INODE_EXCHANGE=orig:73->staged:92->live:92
TX_D2_CANARY_REVERTED=true
TX_D2_U11_BOOT_GUARD_BLOCKED=true
TX_D2_IPC_OUTAGE_ISOLATED=true
TX_D2_RECOVERY_HEALTH_PENDING_RETRIES_OBSERVED=2
TX_D2_PROTECTED_DATA_COMPARE=PASS
TX_D2_NORMALIZED_LAUNCH_SHA256=6df314ff886a9960c1ee9c52928391d4d36cc288242425bccb16ad1c00c8209d
TX_D2_NEW_LIVE_LAUNCH_SHA256=fd2122b06198ddefb4641b07fac7e06289a46bed9fc24f2aaf0419395ba6958c
TX_D2_FINAL_SELF_TEST_SHA256=8dab783df5871289819680021daade4a72994df4771187f395dd3762479d84e4
HA_RUNNING_REF=local/n3w-homeassistant:2026.10.0-0c73235a
HA_RUNNING_ID=sha256:c261fa53f30508951833492ba2a19af6cfbb6aa8f2806b531d8f5c6599265306
TARGET_2026_10_4_PRESENT=false
IPC_FINAL={"error_code": "ha_usb_target_acceptance_evidence_unavailable", "phase": "ROLLED_BACK", "progress_percent": null}
IPC_SOCKET_STATE=active
BOOT_GUARD_CHECK=PASS
USB_AVAILABLE_BYTES_AFTER=13376274432
ROOT_AVAILABLE_BYTES_AFTER=4677107712
```

## 3. Checker vs Product Boundary Note

In `Tx D2` `FINAL_VERIFY`, the script initially flagged `live_launch_sha_drift:fd2122b0...` because `_probe_runtime()` called `_restart_binding()` without `published=tx["ha_data_restore"]`. Source inspection (`tools/n3w_t1_core_updater_ha_recovery_startup.py` lines 702–713) confirmed this was an expected consequence of genuine atomic ext4 directory exchange (`inode 73 -> 92`), and passing `published=tx["ha_data_restore"]` reproduced exact `6df314ff...` (`NORMALIZED_LAUNCH_SHA256=6df314ff...`). The checker script was updated accordingly.
