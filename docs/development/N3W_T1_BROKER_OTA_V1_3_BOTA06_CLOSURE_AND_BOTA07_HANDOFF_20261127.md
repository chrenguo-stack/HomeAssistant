# N3-W T1 Core Stack OTA V1.3 — Broker OTA `BOTA-01`–`BOTA-06` Closure & `BOTA-07` New-Chat Handoff (2026-11-27)

```text
STAGE_ID=N3W_T1_CORE_STACK_OTA_V1_3_BROKER_OTA
CURRENT_COMPLETED_TASK=BOTA-06
NEXT_TASK_ID=BOTA-07
NEXT_TASK_SCOPE=SPARE_T1_BROKER_READONLY_PREFLIGHT
NEXT_TASK_REQUIRES_SEPARATE_EXPLICIT_AUTHORIZATION=true
AUTO_EXECUTE_BOTA07=false

TARGET_REPOSITORY=chrenguo-stack/HomeAssistant_Anti
BRANCH=feat/t1-broker-ota-v1-3-20261127
BASE_LOCKED_HA_V1_3_HEAD=676985216d6b653ff790d9f1109d0bc48ef15bf2
CONVERGED_BROKER_PRODUCT_SOURCE_HEAD=a38feece8c1d86df78432ec4eaad16b6667e0f31

DETERMINISTIC_RECOVERY_PYZ_SHA256=dc03180fd076f71a068fbd6135092db4ed64c12275e10e77732fa753f093465e
DETERMINISTIC_RECOVERY_PYZ_SIZE=617452
DETERMINISTIC_MANIFEST_SHA256=0f8323d91d53df5b1af533bd1f84a6e293ca1be2048a72d6fdb0ae7e3cca6915
DETERMINISTIC_REBUILD_EXACT_MATCH=true

PY_COMPILE=PASS
PYTEST_FULL_OTA_SUITE=425_PASSED_1_SKIPPED_0_FAILED
PYTEST_MANAGER_OTA_SUITE=35_PASSED_0_FAILED
PUBLIC_REPO_SAFETY=PASS
SYSTEMD_ANALYZE_VERIFY=PASS
ORPHAN_MODULE_COUNT=0
UNARCHIVED_CRITICAL_RESULT_COUNT=0
LIVE_T1_MUTATION=false
PRODUCTION_ROLLOUT_AUTHORIZED=false
```

---

## 1. Completed Milestone Chain (`BOTA-01` → `BOTA-06`)

| Task | Commit | Deliverable | Verification |
|---|---|---|---|
| `BOTA-01` | `0a6e864` | Read-only Broker runtime & Generic V2 6-gap audit, detailed design (`N3W_T1_BROKER_OTA_V1_3_ARCHITECTURE_AND_DESIGN_20261127.md`), stage plan (`N3W_T1_BROKER_OTA_V1_3_STAGE_EXECUTION_PLAN_20261127.md`) | User confirmed; `public-repository-safety: passed` |
| `BOTA-02` | `0aa69f7` | Activated stage plan; froze `eclipse-mosquitto:2.1.2-alpine` -> `2.1.4-alpine` (2026-11-17 security/bugfix patch release) compatibility review (`infra/n3w-t1/upgrades/broker-2.1.4-compatibility-review.json`, canonical SHA `bdfb41cf68a759b474436e84ff8940ec7844e094222a099c1edf9191b3a5998d`) | `2 passed` |
| `BOTA-03` | `c1a72cc` | Fixed `observe_state_v2()` & V2 classifier for stopped Broker (`broker_and_services_stopped`); added `tools/n3w_t1_core_updater_broker_state.py` (`B0`–`B10A`/`B10B`, mutual exclusion vs HA/V2/legacy, secret-key guard) & `tools/n3w_t1_core_updater_broker_backup.py` (`/var/lib/n3wfc4-broker` quiescent snapshot, dynamic `/` admission, crash-safe `renameat2(RENAME_EXCHANGE)` idempotent restore) | `103 passed` |
| `BOTA-04` | `39442c1` | Added V1.3 §6 Broker acceptance & negative security-boundary oracle (`tools/n3w_t1_core_updater_broker_acceptance.py`): container/portable identity, zero orphan Docker volumes (`KF-103`), loopback-only `1883` + ingress guard, live TLSv1.2+ `armbian:8883` handshake + wrong-SNI rejection, authenticated `1883`/`8883` MQTT 5.0 probes, negative anonymous (`1883`/`8883`) & bad-password rejection, DynSec semantic continuity, peer/HA convergence | `4 passed` (real OpenSSL CA/SAN certs + live local TCP & TLSv1.2+ MQTT 5.0 test broker, zero secret echo) |
| `BOTA-05` | `2614578` | Added `tools/n3w_t1_core_updater_broker.py` (`BrokerOtaEngine` with volatile `/run` boot-guard token, cert-lifecycle guard, dynamic `/` pre-stop & post-stop admission, idempotent `B9` resume); wired into `n3w_t1_core_updater.py`, `n3w_t1_core_updater_ha_recovery_startup.py`, `ha-recovery.pyz` `MODULES`, and systemd drop-ins `n3wfc4-broker-activation.service.d/ota-broker-recovery.conf` + `n3wfc4-broker-certificate-lifecycle.service.d/ota-broker-recovery.conf` | `66 passed` |
| `BOTA-06` | `a38feec` | Bound `BrokerStateStore(store.root)` in `ha_recovery_startup.main()` & short-circuited idle `advance_or_recover()` (resolved non-root test `PermissionError`); ran full equivalent CI, byte-reproducible `ha-recovery.pyz` build, isolated `python3 -I` CLI probes, `public-repository-safety`, and `systemd-analyze verify` | **425 passed, 1 skipped, 0 failed** + **35 passed** Manager OTA + **9/9** safety tests + `SYSTEMD_ANALYZE_VERIFY=PASS` |

---

## 2. Independent Source & Module Lifecycle Audit (`module-lifecycle-rules.md`)

- **Zero orphan modules**: All 4 new focused modules (`n3w_t1_core_updater_broker_state.py`, `n3w_t1_core_updater_broker_backup.py`, `n3w_t1_core_updater_broker_acceptance.py`, `n3w_t1_core_updater_broker.py`) are imported and executed through production CLI & host recovery entrypoints (`tools/n3w_t1_core_updater.py`, `tools/n3w_t1_core_updater_ha_recovery_startup.py`) and bundled directly into `ha-recovery.pyz`.
- **Naming discipline**: No version/stage suffixes (`_v2`, `_lab`, `_probe`) on any new module.
- **HA & Manager zero regression**: All 408 existing HA/V2/deploy/R8V13-13 tests and 35 Manager OTA unit tests pass with 0 failures; `ha-recovery-install` keeps all 10 non-pyz `DESTINATIONS` intact.
- **Deterministic packaging**: Rebuilt `ha-recovery.pyz` twice from `a38feece...`; both builds produced exact SHA256 `dc03180fd076f71a068fbd6135092db4ed64c12275e10e77732fa753f093465e` (`617,452` bytes) and manifest SHA256 `0f8323d91d53df5b1af533bd1f84a6e293ca1be2048a72d6fdb0ae7e3cca6915`.

---

## 3. New-Conversation Handoff Prompt for `BOTA-07` → `BOTA-09`

If switching to a fresh conversation for spare-T1 physical preflight (`BOTA-07`) and physical acceptance (`BOTA-08`–`BOTA-09`), copy the following prompt directly:

> 继续 `chrenguo-stack/HomeAssistant_Anti` 分支 `feat/t1-broker-ota-v1-3-20261127` 上的 **T1_Core_Stack OTA V1.3 Broker OTA** 任务。
>
> 请先只读对齐以下文件，严禁触碰 `chrenguo-stack/HomeAssistant`，严禁未经明确授权修改备用 T1：
> - `docs/development/N3W_T1_BROKER_OTA_V1_3_ARCHITECTURE_AND_DESIGN_20261127.md`
> - `docs/development/N3W_T1_BROKER_OTA_V1_3_STAGE_EXECUTION_PLAN_20261127.md`
> - `docs/development/N3W_T1_BROKER_OTA_V1_3_BOTA06_CLOSURE_AND_BOTA07_HANDOFF_20261127.md`
> - `infra/n3w-t1/upgrades/broker-2.1.4-compatibility-review.json`
>
> 当前已完成 `BOTA-01`–`BOTA-06`（源码收敛头 `a38feece8c1d86df78432ec4eaad16b6667e0f31`，全量等价 CI 425+35 passed，确定性 `ha-recovery.pyz` SHA256 `dc03180fd076f71a068fbd6135092db4ed64c12275e10e77732fa753f093465e`）。
>
> 请进入 **`BOTA-07`（备用 T1 只读预检）**：
> 1. 先准备受控只读预检脚本（核查备用 T1 实时 `GH_BROKER_IMAGE`、运行中的 `local/n3w-mosquitto:2.1.2-3184566d`、`/var/lib/n3wfc4-broker` 大小与权限、`/` 剩余空间、`n3wfc4-broker-ingress-guard.service`、`n3wfc4-broker-certificate-lifecycle`、Docker volumes 及 `ha-recovery.pyz` 现状），并在 Mac 上获取真实 ARM64 `eclipse-mosquitto:2.1.4-alpine` 导出包以冻结 `infra/n3w-t1/upgrades/broker-2.1.4.json`；
> 2. 提醒：我的 Mac 使用 zsh（命令中禁止包含 `#` 注释行，连接备用 T1 `<SPARE_T1_SSH_TARGET>` 使用交互式密码登录；如遇 GitHub HTTP/2 断连则用 `git -c http.version=HTTP/1.1 pull`）；在 VM 中跑 pytest 需使用 `/dev/shm` 作为 `TMPDIR`/`--basetemp`。
> 3. 完成 `BOTA-07` 并归档前不得自动进入 `BOTA-08` 实机写入。

---

## 4. Open Notes for `BOTA-07` / `BOTA-08` Execution

1. **Materializing real ARM64 `eclipse-mosquitto:2.1.4-alpine` tar**: Because the cloud devbox blocks outbound Docker Hub DNS, `BOTA-07` preparation should pull `eclipse-mosquitto:2.1.4-alpine` (`--platform linux/arm64`) on the user's Mac (or via GitHub Actions if Actions are enabled), tag it as `local/n3w-mosquitto:2.1.4-<digest8>`, save `broker-2.1.4-arm64.tar`, and bind its exact measured `target_archive_sha256` & portable identity into `infra/n3w-t1/upgrades/broker-2.1.4.json` (linked to `broker-2.1.4-compatibility-review.json` SHA `bdfb41cf...`).
2. **Spare T1 pre-existing state (from closed `R8V13-14`)**: Host fingerprint `SHA256:LmyuK0O6XX0IGPpTtBdaa/WEQgd7Msr0Swv4hubkqQE`, HA running `local/n3w-homeassistant:2026.10.4-5881590f`, `/` free `~4.35 GiB`, live `ha-recovery.pyz` `a9339b21...` (will need controlled single-file upgrade to `dc03180f...` + installing the two new Broker systemd drop-ins under explicit `BOTA-08` authorization).
