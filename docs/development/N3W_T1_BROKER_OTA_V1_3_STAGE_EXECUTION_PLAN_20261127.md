# N3-W T1 Core Stack OTA V1.3 — Broker OTA 阶段执行计划 (2026-11-27)

> 本计划遵循 `docs/development/STAGE_EXECUTION_PLAN_STANDARD.md` 与 `docs/development/templates/STAGE_EXECUTION_PLAN_TEMPLATE.md` 规范。
> 产品架构上位权威：`docs/development/N3W_T1_CORE_STACK_OTA_PRODUCT_ARCHITECTURE_V1.3_20261123.md`。
> 技术详细设计权威：`docs/development/N3W_T1_BROKER_OTA_V1_3_ARCHITECTURE_AND_DESIGN_20261127.md`。

---

## 1. 计划身份

```text
PLAN_ID=N3W_T1_CORE_STACK_OTA_V1_3_BROKER_OTA_PLAN_20261127
PLAN_VERSION=1.8
PLAN_STATUS=CLOSED

LONG_TERM_GOAL=完成 T1_Core_Stack OTA V1.3 全栈四组件（Manager、HomeAssistant、Broker、Updater）及多组件整套提交的产品级交付
STAGE_GOAL=完成 Broker（Mosquitto）单组件 OTA 的设计、源码实现、确定性模拟与 Docker 隔离验证、备用 T1 实机物理验收及闭环归档，同时保证已验收的 Home Assistant V1.3 与 Manager Generic V2 路径零回归

TARGET_REPOSITORY=chrenguo-stack/HomeAssistant_Anti
BRANCH=feat/t1-broker-ota-v1-3-20261127
BASE_LOCKED_HA_V1_3_HEAD=676985216d6b653ff790d9f1109d0bc48ef15bf2
TASK_CHAIN_MUTATION_ALLOWED=false
```

- 上位路线 / 产品 authority：`docs/development/N3W_T1_CORE_STACK_OTA_PRODUCT_ARCHITECTURE_V1.3_20261123.md`
- 技术设计 authority：`docs/development/N3W_T1_BROKER_OTA_V1_3_ARCHITECTURE_AND_DESIGN_20261127.md`
- 创建原因：HA 单组件 OTA R8 物理验收已 `CLOSED_PASS`（`UNARCHIVED_CRITICAL_RESULT_COUNT=0`）且 A2 本地全量等价 CI 验证全绿，按 V1.3 附录 A 顺序正式开启 Broker OTA 首次设计、开发与测试阶段。
- 适用范围：斐讯 T1 上 `local/n3w-mosquitto:*`（`linux/arm64`）单组件 OTA 及其宿主恢复引擎、数据备份/原子恢复与安全边界验收。

---

## 2. 范围

### IN_SCOPE
- Broker 单组件 OTA 状态机（`B0`–`B10A`/`B10B`）、宿主事务锁与 HA/Manager 事务互斥。
- `/var/lib/n3wfc4-broker`（`dynamic-security.json` + `mosquitto.db`）静止快照、动态 `/` 容量准入与幂等原子恢复（无需 U 盘）。
- `LocalHost.observe_state_v2()` 对 Broker 停服态的精确分类，以及 `n3wfc4-broker-activation.service` boot-guard 与证书生命周期定时任务互斥。
- V1.3 第 6 节 Broker 业务验收与负向安全边界校验（TLS 8883 + SNI、匿名/错密码拒绝、1883/8883 认证连接、DynSec 语义连续性、ingress guard、零多余匿名 volume、Manager/HA 应用收敛）。
- 完整单元测试、中断/重启确定性模拟、本地 Docker 真实 Mosquitto 容器隔离验证。
- （经独立授权后）备用 T1 只读预检与实机物理验收（正常提交、真实故障注入自动回滚、`SIGKILL` 与真实 `reboot` 断电续办）。

### OUT_OF_SCOPE
- 修改已闭环的 Home Assistant OTA V1.3 行为或破坏 Manager Generic V2 既有测试。
- 多组件组合整套提交（`Broker + Manager` / `Broker + HA`）— 列为本阶段闭环后的下一独立阶段。
- `T1_Core_Updater` 自身签名自更新交付链路 — 列为独立后续阶段。
- R9 普通用户 UI 端到端验收、R10 合并至正式主仓库 `chrenguo-stack/HomeAssistant`、打正式发布标签或生产 T1 推送。

---

## 3. 完整任务链

```text
TASK_CHAIN=
BOTA-01 (架构与详细设计 + 阶段执行计划)
→ BOTA-02 (Broker 目标镜像候选冻结 & 持久数据前后向兼容性 Docker 实验室验证)
→ BOTA-03 (宿主状态分类修复 + /var/lib/n3wfc4-broker 备份/原子恢复 + 动态 / 容量准入)
→ BOTA-04 (Broker 验收与负向安全边界校验器实现 + Docker 真实 Mosquitto 集成测试)
→ BOTA-05 (Broker 自治事务与断电/重启恢复引擎 + Boot-Guard/证书互斥 + 全中断模拟矩阵)
→ BOTA-06 (本地全量等价 CI + 独立源码复核 + 确定性部署候选包构建)
→ BOTA-07 (备用 T1 只读预检 — 需单独明确授权)
→ BOTA-08 (备用 T1 Broker OTA 实机物理验收 — 需单独明确授权)
→ BOTA-09 (Broker OTA 最终验收结论与归档闭环)

INITIAL_TASK=BOTA-01
```

---

## 4. 任务节点

### BOTA-01 — 架构与详细设计 + 阶段执行计划
```text
TASK_ID=BOTA-01
GOAL=完成现有 Broker 运行基线与 Generic V2 源码只读审计，输出可落地的 Broker OTA 详细设计与完整阶段执行计划
PRECONDITIONS=HA V1.3 R8 CLOSED_PASS (UNARCHIVED_CRITICAL_RESULT_COUNT=0) 且 A2 本地全量等价 CI PASS
ACTIONS=1. 只读审计 Broker 运行配置、systemd、证书生命周期、ingress guard 与 Generic V2 源码 6 处缺口；2. 编写设计文档与阶段执行计划并推送至 HomeAssistant_Anti 分支；3. 提交用户审阅确认设计决策
EXIT_CRITERIA=设计文档与阶段计划归档入仓、安全扫描 PASS、用户确认进入实现阶段
EVIDENCE=N3W_T1_BROKER_OTA_V1_3_ARCHITECTURE_AND_DESIGN_20261127.md + 本计划文档
NEXT_TASK=BOTA-02
STOP_BOUNDARY=等待用户审阅设计方案并确认启动 BOTA-02（不修改任何产品源码、不触碰 T1）
```

### BOTA-02 — Broker 目标镜像候选冻结 & 兼容性验证
```text
TASK_ID=BOTA-02
GOAL=确定备用 T1 实机验收使用的真实 ARM64 Mosquitto 前代/目标版本对，并在本地 Docker 隔离环境中证明配置、DynSec 与 mosquitto.db 前后向兼容
PRECONDITIONS=BOTA-01 通过用户确认
ACTIONS=1. 核查官方 eclipse-mosquitto ARM64 可用版本（对比当前 2.1.2-3184566d）；2. 在本地隔离 Docker 中验证目标镜像加载 mosquitto.conf、dynamic-security.json、TLS 8883、mosquitto.db 升降级读写兼容且零多余匿名 volume；3. 冻结 target manifest 与 compatibility review JSON
EXIT_CRITERIA=目标版本对、兼容证明与 target manifest 冻结入仓，测试全绿
EVIDENCE=infra/n3w-t1/upgrades/broker-*.json + 隔离兼容性验证测试与记录
NEXT_TASK=BOTA-03
STOP_BOUNDARY=仅本地与仓库文档/manifest/测试，不触碰 T1
```

### BOTA-03 — 宿主状态分类、数据备份/原子恢复与动态容量准入
```text
TASK_ID=BOTA-03
GOAL=修复 observe_state_v2() 在 Broker 停服时的 UNRESOLVED 缺陷，实现 /var/lib/n3wfc4-broker 静止快照、动态 / 容量准入与幂等原子恢复
PRECONDITIONS=BOTA-02 PASS
ACTIONS=1. 扩展 tools/n3w_t1_core_updater_host.py 支持 Broker 停服/单活态精确分类与 Docker volume 集合盘点；2. 实现 tools/n3w_t1_core_updater_broker_state.py 与 tools/n3w_t1_core_updater_broker_backup.py（含 1883:1883 权限保护、SHA256 清单、DynSec 语义摘要、STAGING->PUBLISHED->CLEANED 原子交换）；3. 补齐 V2StateStore 互斥守卫与 RED->GREEN 单元测试
EXIT_CRITERIA=Broker 备份/恢复/容量/停服分类单测全绿，且既有 408+ HA/V2 回归测试零失败
EVIDENCE=对应源码 + tests/tools/test_n3w_t1_core_updater_broker_*.py 全绿输出
NEXT_TASK=BOTA-04
STOP_BOUNDARY=不触碰 T1
```

### BOTA-04 — Broker 验收与负向安全边界校验器
```text
TASK_ID=BOTA-04
GOAL=实现符合 V1.3 第 6 节的 Broker 业务验收与负向安全边界校验器，并在本地真实 Docker Mosquitto 容器中通过正反对照测试
PRECONDITIONS=BOTA-03 PASS
ACTIONS=1. 实现 tools/n3w_t1_core_updater_broker_acceptance.py：实时 TLS 1.2+ armbian:8883 握手、1883/8883 匿名拒绝、错密码拒绝、HA(1883)/Manager(8883) 认证连接、DynSec 成员语义一致、loopback-1883 与 ingress-guard 检查、零多余 Docker volume 检查；2. 编写基于真实 Docker Mosquitto 容器的正反对照集成测试（验证放开匿名/坏证书/缺角色均能被拦截）
EXIT_CRITERIA=单测与本地 Docker 真实 Mosquitto 正反对照集成测试全部 PASS
EVIDENCE=tools/n3w_t1_core_updater_broker_acceptance.py + 单元与 Docker 集成测试全绿输出
NEXT_TASK=BOTA-05
STOP_BOUNDARY=仅本地 Docker 测试，不触碰 T1
```

### BOTA-05 — Broker 自治事务引擎、Boot-Guard 与中断/重启模拟矩阵
```text
TASK_ID=BOTA-05
GOAL=实现完整 B0-B10A/B10B 事务引擎，接入现有宿主 startup/retry 恢复循环、Broker boot-guard 与证书生命周期互斥，完成全边界崩溃/重启模拟验证
PRECONDITIONS=BOTA-04 PASS
ACTIONS=1. 实现 tools/n3w_t1_core_updater_broker.py 并接入 t1-core-updater CLI 与宿主 recovery startup/retry 循环；2. 添加 n3wfc4-broker-activation.service.d/ota-broker-recovery.conf boot-guard 与证书生命周期活跃事务互斥；3. 编写确定性模拟测试覆盖 B1-B10 全阶段中断、SIGKILL、重启、DATA_RESTORE PUBLISHED 后二次中断、动态 / 容量不足与终态不可重放
EXIT_CRITERIA=全边界中断/重启模拟矩阵 PASS，终态严格仅 COMMITTED 或 ROLLED_BACK，无孤立模块
EVIDENCE=对应源码 + systemd drop-in + 全中断模拟测试集全绿输出
NEXT_TASK=BOTA-06
STOP_BOUNDARY=不触碰 T1
```

### BOTA-06 — 本地全量等价 CI、独立源码复核与确定性候选包
```text
TASK_ID=BOTA-06
GOAL=完成收敛后代码头的全量等价 CI 验证、独立安全/架构源码复核、systemd-analyze verify 及确定性宿主安装包构建
PRECONDITIONS=BOTA-05 PASS
ACTIONS=1. 运行全量 pytest（含既有 408+ HA/Manager 测试 + 全部新增 Broker 测试 + Docker 真实 Mosquitto 集成测试）；2. 运行 public-repository-safety 全仓扫描；3. 构建确定性部署候选包并记录 exact SHA256 与 manifest；4. 归档复核报告
EXIT_CRITERIA=全量测试 0 失败、公开安全扫描 PASS、systemd verify PASS、候选包摘要锁定
EVIDENCE=BOTA-06 复核与构建归档文档 + 候选包 SHA256
NEXT_TASK=BOTA-07
STOP_BOUNDARY=在进入备用 T1 只读预检前必须停止并请求用户明确授权
```

### BOTA-07 — 备用 T1 只读预检（需单独授权）
```text
TASK_ID=BOTA-07
GOAL=零写入核查备用 T1 实时 Broker 镜像、GH_BROKER_IMAGE 动态绑定、/var/lib/n3wfc4-broker 大小与权限、/ 可用空间、证书生命周期与 ingress guard 基线
PRECONDITIONS=BOTA-06 CLOSED_PASS 且获得用户明确只读预检授权
ACTIONS=在备用 T1 上运行受控只读预检脚本并归档完整基线证据
EXIT_CRITERIA=备用 T1 基线满足全部 Broker OTA 准入条件且 LIVE_T1_MUTATION=false
EVIDENCE=BOTA-07 只读预检归档报告
NEXT_TASK=BOTA-08
STOP_BOUNDARY=预检 PASS 不构成写入授权；进入 BOTA-08 前必须停止并请求实机写入授权
```

### BOTA-08 — 备用 T1 Broker OTA 实机物理验收（需单独授权）
```text
TASK_ID=BOTA-08
GOAL=在备用 T1 真实硬件上完成 Broker OTA 正常升级提交、真实故障自动回滚（含 /var/lib/n3wfc4-broker 数据金丝雀恢复）、容量不足拦截及 SIGKILL + 真实整机 reboot 中断续办验收
PRECONDITIONS=BOTA-07 CLOSED_PASS 且获得用户明确实机写入/重启授权
ACTIONS=分批执行：1. 正常 B10A 提交 + 正负向安全边界实测；2. 真实故障注入 B10B 回滚（含 /var/lib/n3wfc4-broker 金丝雀消除与原版还原）；3. B5 停服 SIGKILL、B7 真实 reboot、B9 PUBLISHED 二次中断、B10A 提交后真实 reboot 不变性验证
EXIT_CRITERIA=全部实机验收场景 PASS，系统健康收敛，无孤立容器/匿名 volume 泄漏，所有实机证据归档入仓
EVIDENCE=BOTA-08 实机验收归档报告与全部终态事务 SHA256
NEXT_TASK=BOTA-09
STOP_BOUNDARY=实机全部证据归档后方可进入 BOTA-09
```

### BOTA-09 — Broker OTA 最终验收结论与阶段闭环
```text
TASK_ID=BOTA-09
GOAL=完成源码、候选包、测试与实机事务的独立追溯审计，输出 Broker OTA 最终验收结论并关闭本阶段
PRECONDITIONS=BOTA-08 CLOSED_PASS 且 UNARCHIVED_CRITICAL_RESULT_COUNT=0
ACTIONS=独立核对源码头、部署包 SHA256、已知故障防护与实机终态事务；更新 N3W_CURRENT_STATE.md 与本计划状态为 CLOSED
EXIT_CRITERIA=所有 STAGE_EXIT_CRITERIA 满足，UNARCHIVED_CRITICAL_RESULT_COUNT=0
EVIDENCE=Broker OTA 最终验收结论文档 + N3W_CURRENT_STATE.md 同步提交
NEXT_TASK=STAGE_CLOSED (下游独立授权：多组件整套提交 / Updater 自更新 / R9 / R10)
STOP_BOUNDARY=阶段闭环停止，不自动开启多组件组合、Updater 自更新、R9 或 R10
```

---

## 5. 阶段完成条件

```text
STAGE_EXIT_CRITERIA=
- Broker 单组件 OTA 详细设计与 B0-B10A/B10B 事务实现严格满足 V1.3 产品架构与 module-lifecycle-rules.md
- 已验收的 Home Assistant OTA V1.3 与 Manager Generic V2 全量回归测试零退化
- 本地 Docker 真实 Mosquitto 集成测试证明 TLS 8883+SNI、匿名/错密码拒绝、DynSec 语义连续性与零多余匿名 volume
- 备用 T1 实机验收通过正常 B10A 提交、真实故障 B10B 回滚（含 /var/lib/n3wfc4-broker 原子恢复）、动态 / 容量拦截及 SIGKILL / 真实 reboot 中断续办
- 用户侧终态合同严格仅两种（COMMITTED / ROLLED_BACK），无 FAILED_EMERGENCY 暴露
- 源码、测试、确定性候选包、实机事务与归档记录相互绑定，UNARCHIVED_CRITICAL_RESULT_COUNT=0
```

---

## 6. 任务链变更记录

| Revision | Commit | Change | Reason | Current State synchronized |
|---|---|---|---|---|
| v1.0 | `0a6e864` | 初始 Broker OTA V1.3 阶段执行计划（`BOTA-01`–`BOTA-09`） | HA OTA V1.3 R8 闭环 + A2 全量校验 PASS 后正式启动 Broker OTA 设计阶段 | `BOTA-01` 入仓 |
| v1.1 | `0aa69f7` | `PLAN_STATUS=ACTIVE`；完成 `BOTA-02`（冻结 `2.1.2 -> 2.1.4` 兼容性审查） | 用户确认设计方案并授权按序推进本地研发 | 同步 |
| v1.2 | `c1a72cc` / `39442c1` / `2614578` / `a38feec` | 完成 `BOTA-03`–`BOTA-06` 源码实现、测试、确定性构建与全量等价 CI（`425+35 passed`），停在 `BOTA-07` 只读预检授权边界前 | 本地研发与验证闭环，等待用户确认进入备用 T1 只读预检 `BOTA-07` | 见 `N3W_T1_BROKER_OTA_V1_3_BOTA06_CLOSURE_AND_BOTA07_HANDOFF_20261127.md` |
| v1.3 | `140b8ab` / `5c93cda` / `bc6126c` / `c292dff` | 完成 `BOTA-07` 备用 T1 严格只读预检（`T1_MUTATION=false`、`HARD_BLOCKERS=NONE`）并冻结真实 ARM64 `local/n3w-mosquitto:2.1.4-5d96ab48` 清单（`infra/n3w-t1/upgrades/broker-2.1.4.json`），识别 `legacy_static` 等 4 项 `BOTA-08` 前置待收敛项 | `BOTA-07` 归档闭环，停在 `BOTA-08` 实机写入授权边界前 | 见 `N3W_T1_BROKER_OTA_V1_3_BOTA07_READONLY_PREFLIGHT_CLOSURE_20261127.md` |
| v1.4 | `dd68329` / `6278890` / `626f6c8` / `814dd59` / `5b824cc` | 完成 Broker `legacy_static -> dynamic` 自动收敛源码实现，获授权完成 `BOTA-08` 第 1 批实机控制面部署与 `2.1.2-3184566d -> 2.1.4-5d96ab48` 正常 `B10A_COMMITTED`（Tx `3c40d608...`，8/8 安全与业务验收 PASS），发现并实机闭环修复 `KF-160`（`GUARDED`，`ha-recovery.pyz` `6d49417e...`） | `BOTA-08` 第 1 批实机证据归档闭环，停在第 2 批故障注入回滚与容量拦截授权边界前 | 见 `N3W_T1_BROKER_OTA_V1_3_BOTA08_BATCH1_COMMIT_CLOSURE_20261127.md` |
| v1.5 | `a57d821` / `c05b83c` / `d0ae186` | 获授权完成 `BOTA-08` 第 2 批实机物理验收（`BOTA08_BATCH2_ROLLBACK_AND_CAPACITY_PASS`）：B2 停机前动态容量拒止（Tx `dfa2be79...`，零停服）、B5 停机后备份容量拒止自动回滚（Tx `a4629386...`）、真实故障注入 + 金丝雀文件/角色清除 + ext4 `renameat2(RENAME_EXCHANGE)` 原子 inode 交换回滚（Tx `67bb6da7...`，`799985->60306`，DynSec 原样恢复 `b319d002...`、0 匿名卷、终态不重放、三项守卫全放行） | `BOTA-08` 第 2 批实机证据归档闭环，停在第 3 批 `SIGKILL` 与真实 `systemctl reboot` 断电续办授权边界前 | 见 `N3W_T1_BROKER_OTA_V1_3_BOTA08_BATCH2_ROLLBACK_AND_CAPACITY_CLOSURE_20261127.md` |
| v1.6 | `615f38b` / `ca86b13` / `b6f506f` / `d8e8162` / `9743f2e` | 获授权完成 `BOTA-08` 第 3 批实机 `SIGKILL` + 2 次真实 `systemctl reboot` 验收（`BOTA08_BATCH3_SIGKILL_AND_REBOOT_PASS`，3 个不同内核 `boot_id`，含 B5 `SIGKILL`、B9 `PUBLISHED` 二次 `SIGKILL` `duplicate_overwrite_skipped=true`、B7 真实重启开机自治恢复、对称 `B10A_COMMITTED` + 第 2 次重启零重放），并完成 `BOTA-09` 独立追溯审计（`ha-recovery.pyz` `6d49417e...` 字节级可复现、6/6 退出条件满足）；`PLAN_STATUS=CLOSED` | Broker OTA 阶段全部闭环（`UNARCHIVED_CRITICAL_RESULT_COUNT=0`），按停机边界停止，不自动开启多组件整套提交、Updater 自更新、R9 或 R10 | 见 `N3W_T1_BROKER_OTA_V1_3_BOTA09_FINAL_ACCEPTANCE_CLOSURE_20261127.md` 与 `N3W_CURRENT_STATE.md` |
| v1.7 | `d679188` / 本提交 | 完成 `BOTA-09.1` 独立只读复核全部 8 项加固修复（`ConditionPathExists=|` 双触发、`B4->B9` 状态转换与 `HEALTHY` 检查、`legacy_static` 半写入回滚重入、HA↔Broker 双向互斥、`STAGING` 态 `staged_inode` 幂等认领、DynSec 组成员/优先级语义补全、负向探针白名单、标准部署包纳入两份 Broker drop-in），本地干净全量 CI `432 passed, 2 skipped, 0 failed`、`systemd-analyze verify` 零告警，重建确定性候选包 `ha-recovery.pyz` `3dbd3dde...`（`manifest.json` `d71c03d9...`）并同步更正 Batch 1 归属措辞与新对话交接文档 | 将独立复核指出的所有恢复阻断与缺口在进入 S1 多组件编排前一次性闭环 | 见 `N3W_T1_BROKER_OTA_V1_3_BOTA09_FINAL_ACCEPTANCE_CLOSURE_20261127.md` 与 `N3W_T1_CORE_STACK_OTA_V1_3_POST_BROKER_ROADMAP_AND_NEW_CHAT_HANDOFF_20261128.md` |

任何增加、删除、重排任务节点或范围变化都必须先修改本文件并留下 Git 记录。

## 7. 2026-11-29 — Authorized post-closure follow-up BOTA-09.1 / BOTA-09.2

The original BOTA-01 through BOTA-09 task chain and historical acceptance record remain intact. The user requested BOTA-09.1 lightweight physical revalidation, then explicitly entered BOTA-09.2 after the new finding. This supplemental active task does not authorize downstream MOTA, Updater self-update, R9, R10, merge, release or production rollout.

```text
FOLLOWUP_STATUS=CLOSED_PASS_SCOPED_LAB
TASK_ID=BOTA-09.2
PRECONDITIONS=BOTA091_LIVE_REVERIFY_COMPLETED_WITH_OPEN_FINDING
CURRENT_SUBTASK=S7_CLOSED_PASS_SCOPED_LAB
TASK_CHAIN=S1_BASELINE -> S2_SOURCE_REPAIR -> S3_REGRESSION_AUTHORING -> S4_NATIVE_LINUX_VALIDATION_AND_EXACT_BUILD -> S5_DEPLOYMENT_PREPARATION_AND_AUTHORIZED_DEPLOY -> S6_AUTHORIZED_ACTIVE_BROKER_ONLY_RECOVERY -> S7_FINAL_ACCEPTANCE_ARCHIVE
S1=PASS
S2=COMMITTED
S3=PASS
S4=PASS_LOCAL_APPLICABLE_SCOPE
S5=PASS_EXACT_REDEPLOYMENT
S6=PASS_ATTEMPT02_STARTUP_DIRECT_RECOVERY
S7=CLOSED_PASS_SCOPED_LAB
PRODUCT_SOURCE_HEAD=dc64425087557fa3d6c3d9e099aa6ba9b8fa980b
DEPLOYED_SOURCE_HEAD=dc64425087557fa3d6c3d9e099aa6ba9b8fa980b
REPAIR_TEST_STATUS=PASS_471_2_SKIP_1_DESELECTED
REPAIR_EXACT_CANDIDATE=PASS
REPAIR_PYZ_SHA256=b314e96c91742e3524ed5fe322722bab0014ef0fdbbc691fb1287c81ecd42733
REPAIR_MANIFEST_SHA256=5617fdc1cf4a9ee7d14968b07a82a0a86da8dce686e16398e2120407d5d99801
REDEPLOY_AUTHORIZED_AND_COMPLETED=true
S6_ATTEMPT02_AUTHORIZED_AND_COMPLETED=true
S7_BLOCKED=false
EXIT_CRITERIA=RED reproduces original dispatch defect; GREEN focused and applicable regression pass; safety and deterministic build verified; exact deployed candidate passes representative active Broker-only reboot recovery under explicit authorization; final evidence archived
NEXT_TASK=STOP_BEFORE_SEPARATELY_AUTHORIZED_DOWNSTREAM
STOP_BOUNDARY=No T1 mutation or reboot before fresh read-only baseline, exact validated candidate and explicit authorization; no downstream tasks or merge
```

Progress: `docs/development/N3W_T1_BROKER_OTA_V1_3_BOTA092_STARTUP_DISPATCH_REPAIR_PROGRESS_20261129.md`.
Native Linux execution entry: `docs/development/N3W_T1_BOTA092_NATIVE_LINUX_VALIDATION_ENTRY_20261129.md`.
Historical PLAN_STATUS=CLOSED describes the original stage, not this new active follow-up. The current follow-up is now closed within the scoped lab acceptance boundary.

S4 closure: `docs/development/N3W_T1_BOTA092_NATIVE_LINUX_VALIDATION_PASS_CANDIDATE_BINDING_20261129.md`. Native Linux 459 passed, 2 skipped, 1 deselected; tools unittest 9 passed; safety, deterministic build and all 13 payloads verified. Exact PYZ SHA256 b04760b7e4b876d12d52180e23e89077eddeb74542ede80303e150c1feb19333 (630958 bytes), manifest SHA256 7592e71a884d2b408b8d497c57aa5fcb064c0c8194efa4f4cd8f5a99dedbebe6. Only PYZ differs from verified BOTA-09.1 payloads. S5 offline preparation may proceed; CI-only and external-archive checks remain unverified, and project CI policy must be reconciled before live deployment. Explicit authorization required even for fresh T1 read-only access under current user boundary; separate bounded authorization required for writes and S6 interruption/reboot.

S5 read-only evidence and manifest comparison: `docs/development/N3W_T1_BOTA092_S5_READONLY_BASELINE_EVIDENCE_20261129.md`. User authorized read-only spare T1 baseline; collection and predecessor manifest match passed 13/13. Candidate differs only in PYZ; no T1 mutation. S5.2 CI remains pending, S5.4 requires CI success and separate explicit deployment authorization. Fresh critical baseline recheck at authorized deployment. Fresh MQTT authentication and guard execution not claimed.

2026-11-29 user decision: restore original local verification route for this bounded spare-T1 BOTA-09.2 stage. docs/development/N3W_T1_BOTA092_LOCAL_VALIDATION_ROUTE_RESTORATION_20261129.md records applicability assessment, deferred tests and remote CI debt; this supersedes the previous S5 remote-CI prerequisite only for this lab stage. S5.4 pending explicit deployment authorization, no full acceptance or merge/release authority. No new product source change.

S5 closure: `docs/development/N3W_T1_BOTA092_S5_DEPLOYMENT_CLOSURE_20261129.md`. Authorized attempt 01 stopped before replacement on pinned-ID probe mismatch; V2 reuses current-session log evidence. Attempt 02 exact PYZ replacement and postchecks PASS (operator-reported). Old PYZ backup retained; other 12 payloads, terminal records, DynSec, containers unchanged; OTA control restored. S6 separate authorization required for active Broker-only interruption/reboot, no HA ledger boot coverage and restoration. No further T1 access or writes now. Remote CI and external tests remain deferred, not passed. No full acceptance or merge/release authority.

S6 attempt 01: actual B7 SIGKILL and reboot, startup dispatch and guarded activation PASS, startup completion FAIL; first retry also failed, second retry completed B10B at boot monotonic 207.686 s; application HEALTHY, DynSec and HA/Manager ledgers intact. See `docs/development/N3W_T1_BOTA092_S6_BOOT_HEALTH_GATE_FINDING_20261129.md`. Both failures preceded global boot completion; structural boot-state gate defect identified, exact historical error code not proven. New test-only head 055105d7cfee7d455e144bd059260eb85b17cbfd; new repair source dc64425087557fa3d6c3d9e099aa6ba9b8fa980b scopes systemd starting allowance to Broker recovery dispatch; preserves all component checks and strict normal admission. The original repair-pending state is superseded by the local validation closure below. Old S4/S5 evidence is historical and valid for deployed bd16b73e only. No new live write/reboot authorized; S7 blocked.

Boot-health repair native validation and exact binding: `docs/development/N3W_T1_BOTA092_BOOT_HEALTH_LOCAL_VALIDATION_PASS_20261129.md`. RED expected 6 failures, 6 passes; focused 26 passed; full applicable 471 passed, 2 skipped, 1 deselected, zero failures; tools unittest 9 passed; safety and deterministic 13-file bundle verified, only PYZ changes. Candidate SHA256 b314e96c91742e3524ed5fe322722bab0014ef0fdbbc691fb1287c81ecd42733 (631412 bytes), manifest 5617fdc1cf4a9ee7d14968b07a82a0a86da8dce686e16398e2120407d5d99801. Operator reported evidence. Local scope PASS; prior deferred tests and remote CI debt remain. Deployment/reboot require new bounded authorization, S7 blocked.

Final scoped S6/S7 closure: `docs/development/N3W_T1_BOTA092_S6_ATTEMPT02_AND_S7_FINAL_CLOSURE_20261129.md`. User authorized exact redeployment and B7 reboot. Redeploy PASS; only PYZ changed to b314e96c91742e3524ed5fe322722bab0014ef0fdbbc691fb1287c81ecd42733. Changed boot e0c7eff4-345f-4576-b520-071138b9c330, tx ddec1ccc42d53c42f38867c43c513a6d96925885309108ec4a53f2d8baf9997e; startup ConditionResult=yes, exit 0/success, BROKER_ROLLED_BACK, retry status empty. Terminal SHA 886e8e72691eb47af1fd9d1d1c125613a92076c0b46f43da7944355a8060fb14; Broker data/stack health/guards/HA restoration/terminal immutability PASS. Operator-reported final collection; no raw attempt02 prepare stdout, no new OS-wide health observation. S7 scoped lab acceptance closed; remote CI and external-input checks remain deferred, HA hardening physical follow-up and cross-lineage packaging remain open before affected release/merge. No downstream authorization.
