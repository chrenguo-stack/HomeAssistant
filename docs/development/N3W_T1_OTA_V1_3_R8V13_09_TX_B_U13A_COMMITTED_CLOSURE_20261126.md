# R8V13-09 Fresh Transaction B (`2026.10.0 -> 2026.10.4`) U13A_COMMITTED Closure (2026-11-26)

## 1. Executive Summary

`R8V13-09` (Transaction B fresh R8 `2026.10.0-0c73235a -> 2026.10.4-5881590f` normal success path) is **CLOSED_PASS**.

After Attempt 01 (`c6f8f9a0...`) terminally rolled back (`U13B_ROLLED_BACK`) and exposed two genuine product defects (`KF-156` and `KF-157`), both defects were repaired in source (`b5dafbd4c28e3647a52e9af4b9f3142ea57cb6a5`, 398 passed / 1 skipped), deployed via controlled single-file `ha-recovery.pyz` replacement (`0357cdd27139aad8fbb768d59e69ae5b6ec45cacc2a0b7603ff0c7a3140c28c3`, 10/10 non-pyz control-plane files byte-identical), and verified end-to-end on fresh Transaction B Attempt 02 (`f16cc8ee83c01671b95a7e8b8a6d15de2b24a804a103ed0a9d2d04f476c6805d`).

Under explicit operator authorizations for both PREPARE (`U0 -> U4`) and INSTALL (`U4 -> U13A`, delegated to product `n3w-t1-ha-recovery-retry.service`), Transaction B Attempt 02 completed:
- **PREPARE (`U0 -> U4`)**: `1061s` (~17.7 min vs ~28 min before `KF-156`),
- **INSTALL & Cutover (`U5 -> U13A_COMMITTED`)**: **`1470s` (~24.5 min total vs >50+ min before `KF-156`)**, well inside product `TimeoutStartSec=45min` (2700s),
- **V1.3 Dynamic USB Capacity Ledger (`KF-157`)**: all **3** operations (`target_archive`, `predecessor_archive`, `protected_data_backup`) persisted cleanly through `U13A_COMMITTED`,
- **U11 Timer Re-entry (`KF-155`)**: natural 30s timer re-entry across Acceptance Attempts 1 -> 2 -> 3 (`monitoring_path=PASS`, `protected_data=PASS`, `receipt=true`, `retry_after_unix=null`) -> durable `U13A_COMMITTED`.

Spare T1 is now running exact healthy `local/n3w-homeassistant:2026.10.4-5881590f` (`HA_PORTABLE_IDENTITY_VERDICT=VERIFIED`, old `2026.10.0` image absent, `POST_COMMIT_LAUNCH_SHA256=987189cc...`, `PROTECTED_DATA_BASELINE_COMPARE=PASS`, `MANAGER_BROKER_HA_SELF_TEST=PASS`, all listeners exact, boot guard PASS).

Both **`KF-156`** and **`KF-157`** are now promoted to **`GUARDED`**. Execution stops cleanly before `R8V13-10` (dynamic capacity insufficient fault injection), which requires separate explicit authorization.

---

## 2. Verified Physical Evidence (Sanitized)

```text
TARGET_REPOSITORY=chrenguo-stack/HomeAssistant_Anti
BRANCH=fix/r8v13-07-u11-pending-acceptance-reentry-20261126
TASK_ID=R8V13-09
R8V13_09_STATUS=PASS
R8V13_09_RESULT=R8V13_09_TX_B_ATTEMPT02_U13A_COMMITTED_PASS

KF_156_KF_157_SOURCE_REPAIR_HEAD=b5dafbd4c28e3647a52e9af4b9f3142ea57cb6a5
LIVE_RECOVERY_PYZ_SHA256=0357cdd27139aad8fbb768d59e69ae5b6ec45cacc2a0b7603ff0c7a3140c28c3
LIVE_RECOVERY_PYZ_SIZE=509236
TEN_NON_PYZ_INSTALLED_EXACT=true
HOST_ED25519_FINGERPRINT=SHA256:LmyuK0O6XX0IGPpTtBdaa/WEQgd7Msr0Swv4hubkqQE

PREPARE_EXECUTOR=tools/execution_packages/n3w/t1_ota_r8v13_09/N3W_T1_R8V13_09_TX_B_ATTEMPT02_PREPARE_TO_U4_20261126.py
PREPARE_EXECUTOR_COMMIT=bb348d1b51dd8b9a5c1ce74fb50110127be0ffeb
PREPARE_EXECUTOR_SHA256=6978978aa3530a95667a6c195bbbf8580a68989735074cdafa902079c9a70563
PREPARE_TO_U4_ELAPSED_SECONDS=1061

INSTALL_EXECUTOR=tools/execution_packages/n3w/t1_ota_r8v13_09/N3W_T1_R8V13_09_TX_B_ATTEMPT02_INSTALL_TO_TERMINAL_20261126.py
INSTALL_EXECUTOR_COMMIT=12ce1cfb29f644402d1cf5b2cb4f8d2fb78eb76c
INSTALL_EXECUTOR_SHA256=3ff1d90944f31dbf8139576fee30526bfef25650db50b4fe2fc8d2aec43c8045
PRODUCT_RECOVERY_OWNER=n3w-t1-ha-recovery-retry.service+timer
INSTALL_TO_TERMINAL_ELAPSED_SECONDS=1470

TRANSACTION_B2_ID=f16cc8ee83c01671b95a7e8b8a6d15de2b24a804a103ed0a9d2d04f476c6805d
TRANSACTION_B2_U4_FILE_SHA256=a33fe5928ee0132251d3c5b85e022c71388abcbf6a1ccd92b1ffd7c0544a1142
TRANSACTION_B2_TERMINAL_FILE_SHA256=24008b661dcf55dd02bab09ae898b1de1da02d397c8dff9e67e1590a73250f55
TRANSACTION_B2_STATUS=COMMITTED
TRANSACTION_B2_PHASE=U13A_COMMITTED
TRANSACTION_B2_FAILURE_CODE=null
TRANSACTION_B2_RECOVERY_REQUIRED=false
TRANSACTION_B2_AUTHORIZATION_CLAIMED=true
TRANSACTION_B2_AUTHORIZATION_CONSUMED=true
TRANSACTION_B2_AUTHORIZATION_ID_SHA256=b4156107cb73195f34800a57bb3a8f1a93ba836eb92169cd88fd9bbfd4ee085a
TRANSACTION_B2_TERMINAL_NO_REPLAY=true

TRANSACTION_B2_ACCEPTANCE_ATTEMPTS=3
TRANSACTION_B2_ACCEPTANCE_VERDICTS={"monitoring_path": "PASS", "protected_data": "PASS"}
TRANSACTION_B2_ACCEPTANCE_RECEIPT_PRESENT=true
TRANSACTION_B2_ACCEPTANCE_RETRY_AFTER_UNIX=null

USB_CAPACITY_EVENT_OPERATIONS=["target_archive", "predecessor_archive", "protected_data_backup"]
USB_TARGET_ARCHIVE_EVENT={"actual_written_bytes": 835309535, "available_bytes_after": 14215454720, "available_bytes_before": 15050768384, "capacity_pass": true, "operation": "target_archive", "required_bytes": 835313664}
USB_PREDECESSOR_ARCHIVE_EVENT={"actual_written_bytes": 2448522752, "available_bytes_after": 11766927360, "available_bytes_before": 14215454720, "capacity_pass": true, "operation": "predecessor_archive", "required_bytes": 2448527360}
USB_PROTECTED_DATA_BACKUP_EVENT={"actual_written_bytes": 2092449, "available_bytes_after": 11764826112, "available_bytes_before": 11766927360, "capacity_pass": true, "operation": "protected_data_backup", "required_bytes": 2113536}

POST_COMMIT_LAUNCH_SHA256=987189ccd61c0784db089b08e51a9ad3ff317372ad8a952dcda7a03a6d844c70
HA_RUNNING_REF=local/n3w-homeassistant:2026.10.4-5881590f
HA_RUNNING_ID=sha256:31bc185bfa185ed3dddce2f5bab867eb7d4ae96302bfd8b7f839fb0a9d5b7365
HA_PORTABLE_IDENTITY_VERDICT=VERIFIED
OTA_INSTALLED_VERSION=2026.10.4
OLD_2026_10_0_IMAGE_PRESENT=false
PROTECTED_DATA_BASELINE_COMPARE=PASS
PROTECTED_DATA_FRESH_SAMPLE_SHA256=275a0b99f4e81a4657c9c0b3952361c7b711e4b27e099ce267488a856ec0114b
MANAGER_BROKER_HA_SELF_TEST=PASS
MANAGER_BROKER_HA_SELF_TEST_SHA256=0e65dde74c064eb4a48dafc11179b9cc96710017b2cc5a8871ad6f5222f2a080
LISTENERS={"tcp_47110": 1, "tcp_47112": 0, "tcp_8883": 1, "udp_47111": 1}
BOOT_GUARD_CHECK_APPLICATION_START=PASS
BOUND_USB_TX_A_PRESERVED=true
BOUND_USB_TX_B1_PRESERVED=true
BOUND_USB_TX_B2_PRESERVED=true
USB_AVAILABLE_BYTES_AFTER=11764826112
ROOT_AVAILABLE_BYTES_AFTER=4681273344

KF_156_STATUS=GUARDED
KF_157_STATUS=GUARDED
INSTALL_AUTHORITY_REPLAY=false
BROKER_OTA=false
HOST_REBOOT=false
R8V13_10_AUTO_ADVANCE=false
```

---

## 3. Observed Live Phase Progression (`INSTALL_TO_TERMINAL_ELAPSED_SECONDS=1470`)

| Elapsed | Phase | Notable State |
|---:|---|---|
| `t+0s` | `U5_INSTALL_REQUESTED_REVALIDATING` | Dispatched to `n3w-t1-ha-recovery-retry.service` |
| `t+340s` | `U6_PREDECESSOR_RECOVERY_PREPARING` | `before = verify_install_materials` completed in ~5.7 min (vs ~22 min before `KF-156`) |
| `t+360s` | `U7_HA_QUIESCED_DATA_BACKUP_PREPARING` | Services quiesced; `ha-backup` created with 3rd `usb_capacity_events` entry (`protected_data_backup`) |
| `t+480s` | `U8_RECOVERY_ADMISSION_COMPLETE` | Backup verified + materials re-verified (`KF-157` preserved all 3 events) |
| `t+600s` | `U9_LIVE_AUTHORIZATION_CLAIMED` | One-shot install authority claimed and consumed |
| `t+650s` | `U10_INTERNAL_PREDECESSOR_CAPACITY_RELEASED` | Predecessor `2026.10.0` container & image released |
| `t+1290s` | `U10` (`target_loaded=True`, `BINDING`) | Target `2026.10.4` `.tar.gz` authenticated + loaded + bound |
| `t+1300s` | `U10` (`WRITES_POSSIBLE`) | Target launch binding published |
| `t+1320s` | `U11_TARGET_INSTALLED_STARTED` (`attempts=1`) | Target `2026.10.4` started; initial acceptance attempt |
| `t+1390s` | `U11_TARGET_INSTALLED_STARTED` (`attempts=2`) | Natural timer re-entry (`KF-155`) |
| `t+1450s` | `U11_TARGET_INSTALLED_STARTED` (`attempts=3`) | Natural timer re-entry (`monitoring_path=PASS`, `protected_data=PASS`) |
| `t+1470s` | `U13A_COMMITTED` (`COMMITTED`) | Durable commit complete; post-terminal verification 100% PASS |

---

## 4. Next Gate & Boundaries

- Transaction B Attempt 02 (`f16cc8ee...`) and its consumed install authorization are **TERMINAL and MUST NEVER BE REPLAYED**.
- All historical USB transaction directories (`86b2fb28...`, `c6f8f9a0...`, `f16cc8ee...`) remain preserved (`10.96 GiB` free on USB).
- Next frozen task in `STAGE_EXECUTION_PLAN_TEMPLATE.md` is **`R8V13-10`** (dynamic capacity insufficient fault injection: target, predecessor export, protected-data backup, and internal space after stop). Requires explicit design review and operator authorization before any T1 mutation.
- Broker OTA, PR merge, release, and production deployment remain out of scope and unauthorized.
