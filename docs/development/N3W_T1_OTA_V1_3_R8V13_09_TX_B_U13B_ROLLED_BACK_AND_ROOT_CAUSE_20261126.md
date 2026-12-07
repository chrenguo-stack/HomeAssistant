# R8V13-09 Transaction B (`c6f8f9a0...`) U13B_ROLLED_BACK Physical Closure & Root-Cause Analysis (2026-11-26)

## 1. Executive Summary

Under explicit operator approval (`N3W_T1_R8V13_09_TX_B_INSTALL_APPROVED=YES`), the `R8V13-09` Step 2 INSTALL/cutover executor (`tools/execution_packages/n3w/t1_ota_r8v13_09/N3W_T1_R8V13_09_TX_B_INSTALL_TO_TERMINAL_20261126.py`, commit `18550abad60ab6a528d2a6e96faae3a3cb9b3d38`, SHA256 `a90d83da...`) advanced fresh Transaction B (`c6f8f9a04f04215a894cb47f0c07f87e125c35e841394de006e3bbee56cc10fb`, `2026.10.0-0c73235a -> 2026.10.4-5881590f`) from `U4_READY_TO_INSTALL` through `U5 -> U6 -> U7 -> U8 -> U9 -> U10_INTERNAL_PREDECESSOR_CAPACITY_RELEASED`.

While `load_target_after_release` was running its second full verification pass on the real production gzipped target archive (`target.tar`, `835,309,535` bytes `.tar.gz`, `2.45 GB` uncompressed), the foreground `--resume-pending` subprocess hit the executor's `timeout=2400`s (40 min) and received `SIGKILL` (`~08:57:10–08:57:30+08:00`), releasing `store.lock()`.

Twelve seconds later (`08:57:32+08:00`), the product systemd recovery owner (`n3w-t1-ha-recovery-retry.service` via `n3w-t1-ha-recovery-retry.timer`) acquired the transaction lock, automatically reconciled `U10` (`recovery_required=true`, `target_release_step="RELEASED"`, `target_release_image_id=null`), reloaded exact predecessor `local/n3w-homeassistant:2026.10.0-0c73235a` from bound USB, restarted `n3wfc4-services-activation.service`, waited cleanly through `RECOVERY_PROTECTED_DATA_EVIDENCE_PENDING` and `RECOVERY_MONITORING_EVIDENCE_PENDING`, and terminally closed Transaction B as **`ROLLED_BACK / U13B_ROLLED_BACK`** at `09:12:57+08:00` (`TX_FILE_SHA256=ab3ae24fbc830676cd17df09795f7c1ba23eeced25ba1f73fea291290e7cbb5b`).

Spare T1 is **100% healthy on exact `2026.10.0-0c73235a`**. Transaction B (`c6f8f9a0...`) and its consumed install authorization are **TERMINAL and MUST NEVER BE REPLAYED**.

This physical run uncovered **two genuine product defects** (registered as `KF-156` and `KF-157`), both confirmed in source and live forensics:

1. **`KF-156` (Primary Root Cause — Real `.tar.gz` $O(N^2)$ Gzip Rewind & Install Timeout)**:
   - Transaction A (`R8V13-07`) used an **uncompressed** `2.45 GB` `.tar` target archive; Transaction B (`R8V13-09`) is the first real physical run using a **production gzipped `.tar.gz`** target (`835,309,535` bytes compressed, `2.45 GB` uncompressed).
   - `SafeTar` (`tools/n3w_t1_portable_image_identity.py`) iterates all tar members to EOF and then `_parse_oci()` calls `archive.hash_and_size(path)` and `archive.diff_id_and_size(path, media_type)` separately per layer. On a `gzip.GzipFile` stream, each backward seek rewinds to byte 0 and re-decompresses the entire `.tar.gz` prefix through `_AuthenticatedArchiveReader` (per-1MiB SHA256 re-verification), causing **~13–14 minutes per pass** on T1 ARM Cortex-A53.
   - A single `install_requested()` invokes `_authenticate_image("target.tar")` **twice** (`U5` + `U10`), pushing total install duration to **~50+ minutes**, which exceeds **both** the R8V13-09 executor's `timeout=2400` (40 min) **and** the product systemd unit `infra/n3w-t1/systemd/n3w-t1-ha-recovery-retry.service`'s `TimeoutStartSec=45min` (2700s).
2. **`KF-157` (Secondary Product Defect — Stale Snapshot Clobbers `protected_data_backup` Capacity Event)**:
   - In `HaPredecessorRecovery.install_recovery_point()` (`tools/n3w_t1_core_updater_ha_usb.py`), `backups.create_consistent_backup()` writes the 3rd V1.3 `usb_capacity_events` entry (`operation="protected_data_backup"`) into `self.store`, but `record_recovery_admission(stopped, ...)` uses the stale pre-backup `stopped` snapshot and overwrites `self.store`, erasing the `"protected_data_backup"` event (confirmed in both Transaction A and Transaction B: only 2 entries remained).

---

## 2. Verified Physical Evidence & Exact Timeline (Sanitized)

```text
TARGET_REPOSITORY=chrenguo-stack/HomeAssistant_Anti
BRANCH=fix/r8v13-07-u11-pending-acceptance-reentry-20261126
EXECUTOR=tools/execution_packages/n3w/t1_ota_r8v13_09/N3W_T1_R8V13_09_TX_B_INSTALL_TO_TERMINAL_20261126.py
EXECUTOR_COMMIT=18550abad60ab6a528d2a6e96faae3a3cb9b3d38
HOST_ED25519_FINGERPRINT=SHA256:LmyuK0O6XX0IGPpTtBdaa/WEQgd7Msr0Swv4hubkqQE
LIVE_RECOVERY_PYZ_SHA256=507b23c92fcd853fa06340c713e247da28bcce5c572e466bae8ba3bcff029bd0

TRANSACTION_B_ID=c6f8f9a04f04215a894cb47f0c07f87e125c35e841394de006e3bbee56cc10fb
TRANSACTION_B_TERMINAL_FILE_SHA256=ab3ae24fbc830676cd17df09795f7c1ba23eeced25ba1f73fea291290e7cbb5b
TRANSACTION_B_STATUS=ROLLED_BACK
TRANSACTION_B_PHASE=U13B_ROLLED_BACK
TRANSACTION_B_FAILURE_CODE=null
TRANSACTION_B_RECOVERY_REQUIRED=false
TRANSACTION_B_AUTHORIZATION_CLAIMED=true
TRANSACTION_B_AUTHORIZATION_CONSUMED=true
TRANSACTION_B_PREDECESSOR_RELEASE_OBSERVED=true
TRANSACTION_B_TARGET_RELEASE_STEP=RELEASED
TRANSACTION_B_TARGET_RELEASE_IMAGE_ID=null
TRANSACTION_B_TARGET_LOAD_IDENTITY=null
TRANSACTION_B_TARGET_LOADED_IMAGE_ID=null
TRANSACTION_B_TARGET_ACTIVATION=null
TRANSACTION_B_HA_DATA_RESTORE=null
TRANSACTION_B_USB_CAPACITY_EVENTS_COUNT=2
TRANSACTION_B_CREATED_AT_UNIX=1795736214
TRANSACTION_B_U10_UPDATED_AT_UNIX=1795740303
TRANSACTION_B_TERMINAL_UPDATED_AT_UNIX=1795741977
TRANSACTION_B_TERMINAL_NO_REPLAY=true

PREDECESSOR_RELEASE_ADMISSION_INSTALL_REQUIRED_BYTES=2447053824
PREDECESSOR_RELEASE_ADMISSION_INTERNAL_AVAILABLE_BYTES=4680175616
PREDECESSOR_RELEASE_ADMISSION_RECOVERY_REQUIRED_BYTES=2454151168
PREDECESSOR_RELEASE_ADMISSION_RECOVERY_WORKSPACE_BYTES=5664768

RECOVERED_HOMEASSISTANT=local/n3w-homeassistant:2026.10.0-0c73235a
RECOVERED_HOMEASSISTANT_ID=sha256:c261fa53f30508951833492ba2a19af6cfbb6aa8f2806b531d8f5c6599265306
RECOVERED_MANAGER=local/greenhouse-manager:fresh-1cae18039eee
RECOVERED_BROKER=local/n3w-mosquitto:2.1.2-3184566d
TARGET_2026_10_4_PRESENT=false
SERVICES_ACTIVATION_STATE=active
BROKER_ACTIVATION_STATE=active
RECOVERY_RETRY_SERVICE_STATE=inactive
RECOVERY_RETRY_TIMER_STATE=active
OOM_KILLER_EVENTS=0
ROOT_AVAILABLE_BYTES_AFTER=4682297344
USB_AVAILABLE_BYTES_AFTER=15050772480

R8V13_09_RESULT=NOT_PASS_YET
R8V13_10_AUTO_ADVANCE=false
KF_156_STATUS=OPEN
KF_157_STATUS=OPEN
```

### Forensic Timeline (T1 Local Time `+08:00`)

1. `07:36:54` (`1795736214`): Fresh Transaction B created at `U1` (Step 1 PREPARE).
2. `07:38:04`: `target.tar` (`835,309,535` bytes `.tar.gz`) written to USB; `parse_verified_load_archive` ran `~07:38 -> ~07:51` (~13 min).
3. `08:03:59`: `predecessor.tar` (`2,448,522,752` bytes uncompressed `.tar`) verified & fsynced; Tx B reached `U4_READY_TO_INSTALL` (`TX_FILE_SHA256=e9d24977...`).
4. `~08:17`: Step 2 INSTALL executed under explicit approval (`PREMUTATION_REBIND=PASS`, `INSTALL_INTENT_SUBMITTED=PASS`, `INSTALL_AUTHORITY_ISSUED=PASS`), launching `--resume-pending` (`timeout=2400`s).
5. `~08:17 -> 08:40:21` (~23 min): `U5->U6` `before = materials.verify_install_materials()` authenticated `target.tar` (~13–14 min) and `predecessor.tar` (~8–9 min), captured predecessor start binding & acceptance baseline, quiesced services, and created `ha-backup` at `08:40:21` (`U7`).
6. `08:40:21 -> 08:45:03` (~4 min 42 s): `after = verify_install_materials()` + `admit_predecessor_release()` (`U8->U9`) + `release_exact_predecessor()` (`docker container rm` + `docker image rm`) persisted `U10_INTERNAL_PREDECESSOR_CAPACITY_RELEASED` at `08:45:03` (`1795740303`).
7. `08:45:03 -> ~08:57:10–08:57:30` (~12 min): `load_target_after_release()` entered `_load_bound_image("target.tar") -> _authenticate_image("target.tar")` (second ~13–14 min pass on `.tar.gz`). Every 30s through `08:57:02–08:57:06`, `n3w-t1-ha-recovery-retry.service` saw `upgrade_transaction_busy` and exited in ~4.5s.
8. `~08:57:10–08:57:30`: Executor `subprocess.run(..., timeout=2400)` expired (`TimeoutExpired`) and killed the foreground `--resume-pending` worker (`OOM_KILLER_EVENTS=0`), releasing `store.lock()` before `record_load_intent()` or `docker image load` was reached.
9. `08:57:32 -> 09:12:57` (15 min 25 s): `n3w-t1-ha-recovery-retry.service` acquired `store.lock()`, entered `_reconcile_predecessor_release()`, set `recovery_required=true`, recorded `target_release_step="RELEASED"`, reloaded `local/n3w-homeassistant:2026.10.0-0c73235a` from `predecessor.tar`, started `n3wfc4-services-activation.service`, transitioned cleanly through `RECOVERY_PROTECTED_DATA_EVIDENCE_PENDING` (`09:11:09/27/48`) and `RECOVERY_MONITORING_EVIDENCE_PENDING` (`09:12:32`), and terminally wrote `ROLLED_BACK / U13B_ROLLED_BACK` (`09:12:57`, `1795741977`).

---

## 3. Boundaries & Required Follow-up

- **Never replay** Transaction B (`c6f8f9a0...`) or its consumed install authorization; do not delete any USB transaction directories without separate explicit authorization.
- **Host-side source repair required before retrying `R8V13-09`**:
  1. Fix `KF-156` in `tools/n3w_t1_portable_image_identity.py` (eliminate backward gzip rewinds in `SafeTar` / single-pass verification of `.tar.gz` archives while preserving every fail-closed security invariant, plus audit `n3w-t1-ha-recovery-retry.service` `TimeoutStartSec` / R8V13-09 executor dispatch semantics so future INSTALL delegates to the product recovery unit rather than a short foreground timeout).
  2. Fix `KF-157` in `tools/n3w_t1_core_updater_ha_usb.py` (`install_recovery_point` must re-read the post-backup transaction from `self.store` before calling `record_recovery_admission` so the `"protected_data_backup"` event in `usb_capacity_events` is preserved).
- Any T1 updater replacement or new fresh Transaction B attempt requires completed host-side RED→GREEN tests, exact package build/binding, read-only T1 rebind, and separate explicit operator authorization.
