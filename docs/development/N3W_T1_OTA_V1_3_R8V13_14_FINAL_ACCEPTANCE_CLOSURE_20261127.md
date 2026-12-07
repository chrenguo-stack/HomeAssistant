# R8V13-14 Home Assistant OTA V1.3 R8 Physical Acceptance Final Conclusion (2026-11-27)

## 1. Final Verdict

```text
STAGE_ID=N3W_T1_CORE_STACK_OTA_V1_3_R8_PHYSICAL_ACCEPTANCE
TASK_ID=R8V13-14
FINAL_ACCEPTANCE_VERDICT=PASS
STAGE_STATUS=CLOSED
TARGET_REPOSITORY=chrenguo-stack/HomeAssistant_Anti
BRANCH=fix/r8v13-07-u11-pending-acceptance-reentry-20261126
FINAL_CONVERGED_PRODUCT_SOURCE_HEAD=8bf8a94c071a0db2f6f9f2c12d2f5100b3dadd85
FINAL_LIVE_RECOVERY_PYZ_SHA256=a9339b217b72d537d5895cc90c06fe0a8fe6f40476abf790ae5e174cbe1c8e15
FINAL_LIVE_RECOVERY_PYZ_SIZE=509280
FINAL_CANDIDATE_MANIFEST_SHA256=efd32c2bcbb7e817332a8dc620f8372a81b19da7e27fbc202f36e3bf8ec6e8a7
TEN_NON_PYZ_INSTALLED_EXACT=true
HOST_ED25519_FINGERPRINT=SHA256:LmyuK0O6XX0IGPpTtBdaa/WEQgd7Msr0Swv4hubkqQE
UNARCHIVED_CRITICAL_RESULT_COUNT=0
BROKER_OTA_AUTO_AUTHORIZED=false
MERGE_AUTO_AUTHORIZED=false
RELEASE_AUTO_AUTHORIZED=false
PRODUCTION_ROLLOUT_AUTO_AUTHORIZED=false
```

Home Assistant single-component OTA **V1.3** has completed **all 14 tasks (`R8V13-01` through `R8V13-14`)** and satisfied **8/8 `STAGE_EXIT_CRITERIA`** on real spare T1 hardware. All 5 product defects surfaced during physical acceptance (**`KF-155`**, **`KF-156`**, **`KF-157`**, **`KF-158`**, **`KF-159`**) were fixed at source with RED→GREEN regression tests, deployed via deterministic single-file `ha-recovery.pyz` replacements (10/10 non-pyz control-plane files byte-identical throughout), and verified live on real spare T1 transactions (`GUARDED`).

---

## 2. Complete Task Chain & Physical Transaction Matrix (`R8V13-01` → `R8V13-14`)

| Task | Scope | Key Physical Transaction(s) / Terminal SHA256 | Live `ha-recovery.pyz` | Outcome | Closure Doc |
|---|---|---|---|---|---|
| `R8V13-01`–`05` | V1.3 CI/package closure, spare T1 deploy, legacy U1 rebind, V1.3 dynamic-capacity U4 compat, legacy tx retirement & monitoring activation | Legacy tx retired terminal; Manager successor + candidate monitoring active | Initial V1.3 | **PASS** | `N3W_CURRENT_STATE.md` |
| `R8V13-06`–`07` | Tx A (`2026.10.4 -> 2026.10.0`) predecessor baseline prep & `U5 -> U13A_COMMITTED`; `KF-155` repaired & live-verified | `Tx A` `86b2fb28...` (`7de77da1...`) → `U13A_COMMITTED` | `507b23c9...` (`KF-155`) | **PASS** | `N3W_T1_OTA_V1_3_R8V13_07_U11_PENDING_ACCEPTANCE_REENTRY_DUAL_BUG_ROOT_CAUSE_AND_SOURCE_REPAIR_20261126.md` |
| `R8V13-08` | Read-only exact `2026.10.0-0c73235a` healthy baseline confirmation | `Tx A` terminal no-replay; `SELF_TEST=c6e5fd6c...` | `507b23c9...` | **PASS** | `N3W_T1_OTA_V1_3_R8V13_08_EXACT_2026_10_0_READONLY_BASELINE_CLOSURE_20261126.md` |
| `R8V13-09` | Tx B fresh R8 (`2026.10.0 -> 2026.10.4`) normal success path; `KF-156`/`KF-157` repaired & live-verified | `Tx B2` `f16cc8ee...` (`24008b66...`) → `U13A_COMMITTED` (1470s, 3/3 capacity events) | `0357cdd2...` (`KF-156`/`157`) | **PASS** | `N3W_T1_OTA_V1_3_R8V13_09_TX_B_U13A_COMMITTED_CLOSURE_20261126.md` |
| `R8V13-10` | Dynamic capacity fault injection (all 6 V1.3 USB & `/` capacity boundaries); `KF-158` repaired & live-verified | `Tx C1` `454288a1...` (`bc72906b...`), `Tx C2` `639141c6...`, `Tx C3` `70f017c9...` (`97d484b8...`), `Tx C4` `e32c73ef...` (`49bad2b2...`) | `26afb32e...` (`KF-158`) | **PASS** | `N3W_T1_OTA_V1_3_R8V13_10_DYNAMIC_CAPACITY_FAULT_INJECTION_CLOSURE_20261126.md` |
| `R8V13-11` | Recovery & real fault injection (archive drift, post-release load fail, U11 acceptance fail, IPC outage isolation, boot-guard block) | `Tx D1` `43dac755...` (`ba333090...`), `Tx D2` `ce8133db...` (`f78fdb0c...`) | `26afb32e...` | **PASS** | `N3W_T1_OTA_V1_3_R8V13_11_FAULT_INJECTION_AND_RECOVERY_CLOSURE_20261126.md` |
| `R8V13-12` | Full destructive-boundary `U13B_ROLLED_BACK` acceptance (target release, ext4 inode swap `73->92`, canary removal, predecessor reload, health pending retry) | `Tx D2` `ce8133db...` (`f78fdb0c...`) → `U13B_ROLLED_BACK` | `26afb32e...` | **PASS** | `N3W_T1_OTA_V1_3_R8V13_12_FULL_U13B_ROLLBACK_CLOSURE_20261126.md` |
| `R8V13-13` | 5 persistence-boundary interruption & real-reboot tests (3 `SIGKILL` + 2 real `systemctl reboot`); `KF-159` discovered, repaired & live-verified on unmounted-host `ro,noload` USB | `Tx E1` `dd1e8b36...` (`a0880638...`), `Tx E2` `4f7f9b7e...` (`b7737f51...`), `Tx E3` `0edccc61...` (`c7554758...`, Reboot #1), `Tx E4` `6d0f36d1...` (`f99faf6d...`, Reboot #2 + `PUBLISHED` `SIGKILL`, inode `92->32->32`) | `26afb32e...` → `a9339b21...` (`KF-159`) | **PASS** | `N3W_T1_OTA_V1_3_R8V13_13_INTERRUPTION_AND_REBOOT_CLOSURE_20261127.md` |
| `R8V13-14` | Independent evidence audit, source/package/transaction provenance binding, and final R8 V1.3 conclusion | Full matrix audited | `a9339b21...` | **PASS** | This document |

---

## 3. Source / Package Convergence Audit (`KF-155` → `KF-159`)

Every product change made during R8 physical acceptance is narrow, strictly audited, and cumulative onto `FINAL_CONVERGED_PRODUCT_SOURCE_HEAD = 8bf8a94c071a0db2f6f9f2c12d2f5100b3dadd85`:

- **`KF-155` (`c47d2429...`, `GUARDED`)**: U11 pending-acceptance timer reentry + strip `retry_after_unix` in `_resume_ha_data_rollback()`. Live-verified in `R8V13-07`, `R8V13-09`, `R8V13-11/12`, `R8V13-13`.
- **`KF-156` & `KF-157` (`b5dafbd4...`, `GUARDED`)**: Single-pass streaming `SafeTar` for `.tar.gz` targets + reload post-backup tx before `record_recovery_admission()`. Live-verified in `R8V13-09`, `R8V13-10`, `R8V13-11/12`, `R8V13-13`.
- **`KF-158` (`ac2b183b...`, `GUARDED`)**: Layer-1 14 GiB floor only in `U1 -> U2` so `U3` performs per-operation `target_archive` dynamic capacity admission. Live-verified in `R8V13-10`, `R8V13-11/12`, `R8V13-13`.
- **`KF-159` (`8bf8a94c...`, `GUARDED`)**: 2-line surgical fix in `tools/n3w_t1_core_updater_ha_mounted_media.py` adding `allow_read_only: bool = False` to `HaMountedBackupProvider.verify_backup()` and passing `allow_read_only=True` ONLY from `verify_rollback_materials(data_restore=True)`. Default `allow_read_only=False` preserves 100% identical behavior across all forward-install (`U1`–`U10`) and dynamic-capacity paths while fixing post-reboot `PrivateMounts=yes` `ro,noload` rollback. Verified by RED→GREEN unit tests (`224 passed, 0 failed` across HA updater suites) and live on spare T1 post-Reboot-#2 `Tx E4` (`a9339b21...`, `POST_REBOOT_2_HOST_USB_MOUNTED=false`).

---

## 4. `STAGE_EXIT_CRITERIA` Verification (8 / 8 PASS)

1. **Exact healthy `2026.10.0` predecessor baseline established & verified**: **PASS** (`R8V13-07` `Tx A` + `R8V13-08` read-only closure).
2. **Fresh R8 `2026.10.0 -> 2026.10.4` normal success path `U13A` accepted**: **PASS** (`R8V13-09` `Tx B2` `24008b66...`, plus `R8V13-13` `Tx E3` `c7554758...`).
3. **`target` / `predecessor` / `protected-data backup` dynamic capacity shortage fail-closed evidence**: **PASS** (`R8V13-10` `Tx C1`–`Tx C4`, all 6 boundaries).
4. **Representative real failure enters and completes `U13B` autonomous recovery with healthy predecessor & protected data**: **PASS** (`R8V13-11` + `R8V13-12` `Tx D1`/`Tx D2`, plus `R8V13-13` `Tx E2`/`Tx E4`).
5. **Critical persistence-boundary interruption / real-reboot resume & recovery accepted**: **PASS** (`R8V13-13` `Tx E1`–`Tx E4`, 3 `SIGKILL` + 2 real host reboots).
6. **User-facing terminal contract strictly limited to "升级成功" (`COMMITTED`) or "升级失败，系统已自动恢复原版本" (`ROLLED_BACK`)**: **PASS** (verified via `HaUsbIpcExecutor.status()` across all terminal transactions).
7. **Source, tests, deterministic package (`a9339b21...`), live transactions, and archive records mutually bound**: **PASS**.
8. **`UNARCHIVED_CRITICAL_RESULT_COUNT=0`**: **PASS**.

---

## 5. Post-R8 Spare T1 State & Downstream Residual Items (Not Auto-Authorized)

- **Current spare T1 state**: Healthy on exact `local/n3w-homeassistant:2026.10.4-5881590f` (`sha256:31bc185b...`), `2026.10.0 NOT_FOUND`, live `ha-recovery.pyz = a9339b217b72d537d5895cc90c06fe0a8fe6f40476abf790ae5e174cbe1c8e15`, `INODE=32`, `PROTECTED_DATA_COMPARE=PASS`, `SELF_TEST=7f9037be...`, `BOOT_GUARD_CHECK=PASS`, bound USB free `4.84 GiB` (`5,194,285,056` bytes), `/` free `4.35 GiB` (`4,671,590,400` bytes).
- **Downstream items requiring separate explicit authorization (NOT authorized by R8 closure)**:
  1. **Final CI & signed/official release artifact build** on the converged source head (`>= 8bf8a94c...`, carrying `KF-155` through `KF-159`) before any PR merge or release.
  2. **R9 product-level acceptance / UI end-to-end acceptance** (if scheduled, including optional USB archival cleanup of R8 test directories under allowlist).
  3. **Broker OTA** (was `DEFERRED_UNTIL_HA_OTA_ACCEPTANCE_CLOSED`; now unblocked as a separate future stage, not auto-started).
  4. **PR merge to canonical repository, release tagging, and production T1 rollout**.
