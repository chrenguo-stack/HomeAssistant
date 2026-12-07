# N3-W T1 Core Stack OTA V1.4.1 — S1-05 至 S1-06 新会话交接

`HANDOFF_TEMPLATE_VERSION=1.5` · 2026-12-02（新加坡时间）

**新会话先复核已完成的 S1-01 至 S1-05。五项均通过后进入 S1-06「统一产品入口与只读状态」。** 用户已在本轮给出此顺序。产品开发限于 PR #12 的实施分支。

## 1. 任务权威与任务链

~~~text
MASTER_TASK_DOCUMENT=docs/development/N3W_T1_SINGLE_COMPONENT_OTA_V1_4_S1_STAGE_EXECUTION_PLAN_20261130.md
MASTER_TASK_DOCUMENT_VERSION=1.27
MASTER_TASK_DOCUMENT_SHA=85c803d1f61a341dc8338de1073aa7e1000e5420
LONG_TERM_GOAL=N3W_T1_OTA_PRODUCTIZATION
CURRENT_STAGE=N3W_T1_CORE_STACK_OTA_V1_4_S1_SINGLE_COMPONENT_CONVERGENCE
CURRENT_TASK=S1-05
NEXT_TASK=S1-06
NEXT_TASK_CHAIN=S1-06 -> S1-07 -> S1-08 -> S2
STAGE_EXIT_CRITERIA=主计划第 6 节
OUT_OF_SCOPE=本次交接仅归档。下一会话复核通过后授权推进 S1-06，范围止于 S1-06。
TASK_CHAIN_MUTATION_ALLOWED=false
TASK_ALIGNMENT=PASS
~~~

架构权威固定在 `efd9865e34d16a748b079d99735e72054912a9e0`，blob `88d1443ca95384d5277a8491c5c7d81af6e94e34`。任务坐标由主计划和 Current State 给出。前序五项复核是用户指定的进场条件，任务链与编号沿用主计划。[V1.4.1 架构](https://github.com/chrenguo-stack/HomeAssistant_Anti/blob/efd9865e34d16a748b079d99735e72054912a9e0/docs/development/N3W_T1_CORE_STACK_OTA_PRODUCT_ARCHITECTURE_V1.4.1_20261130.md) · [S1 主计划](N3W_T1_SINGLE_COMPONENT_OTA_V1_4_S1_STAGE_EXECUTION_PLAN_20261130.md)

## 2. 目标与停点

- S1-01 基线与证据谱系已闭合。S1-02 至 S1-05 源码、本地及所需精确 CI 已按各自范围闭合。S1-05 的首次出口复核发现三项差异，修复后的复核为 PASS，见 `EV-20261202-003`。
- Current State 仍为 `CURRENT_TASK_ID=S1-05`、`NEXT_TASK_ID=S1-06`、`S1_06_STATUS=NOT_STARTED`。跨会话复核待执行。五项通过后，按主计划更新任务坐标并进入 S1-06，无需重复征求已给出的进场授权。
- 本轮只提交交接和修正 Working Context 的导航文字。源代码、源码测试、工作流、主计划与 Current State 延续既有绑定。

## 3. 代码与证据

仓库 `chrenguo-stack/HomeAssistant_Anti`，唯一实施分支 `integrate/n3w-t1-ota-v1-4-s1-clean-successor-20261130`。交接归档前已核对 PR #12 为 OPEN、DRAFT、未合并。新会话以远端实时 head 为准，确认交接提交及下表的精确来源均可追溯。[PR #12](https://github.com/chrenguo-stack/HomeAssistant_Anti/pull/12)

| 对象 | 精确绑定 |
|---|---|
| 交接归档前 PR 分支 head / tree | `7534d2e799a3bed7454a3187990ad776f0fc18ca` / `20018018347d279b1a26a6228c0c4e311b40445c` |
| S1-05 最终产品源码 / tree | `7b5ed80b5ec7017610de840bdeeccf68bd8c8515` / `46b32eeda0a60a5b6ccc0fc03a433a71cf843ba1` |
| S1-05 精确 CI 和出口复核基点 / tree | `00524d56062bef4f71ba217a29676849913712d9` / `50f8b84f96bb742b26247c249d1a187a76c5fbe9` |
| 交接时远端 `refs/heads/main` | `92e90cb2a71e30a7d429538009fce5984a324c4c` |
| PR 接口返回的 base SHA / 当前分支与远端 main 的共同祖先 | `36f9f344e7b2783cd65bad3add4b08abcd7dff78` |
| Current State / State Index blob | `ad2ee7a93c7ac3433c65f828469293ab9d508cbd` / `9d5f262e010658ed8eb4dcc052b13856894bf6b7` |

远端 main 从共同祖先前进了一笔，变更仅涉及 `AGENTS.md` 与 `docs/development/local-ai-task-splitting-rules.md`。新会话应同时复读实施分支规则和 main 的流程增量。最新规则把常规开发测试安排在云端 Linux，required gate 由 GitHub CI 承担，Mac 用于另获授权后的实机工作。复核时以明确绑定的实施源码为依据。[main 流程更新](https://github.com/chrenguo-stack/HomeAssistant_Anti/commit/92e90cb2a71e30a7d429538009fce5984a324c4c)

S1-05 的 Manager 四个作业、HA target-binding 两个作业和隔离 MQTT 作业通过。独立 HA exact-artifact 作业跳过，冻结 HA 归档由 target-binding 的 exact-binding 验证。CI 结果绑定 `00524d56` 的源码、配置与工件。[Manager CI](https://github.com/chrenguo-stack/HomeAssistant_Anti/actions/runs/46687689006) · [HA target-binding CI](https://github.com/chrenguo-stack/HomeAssistant_Anti/actions/runs/46687688722) · [隔离 MQTT CI](https://github.com/chrenguo-stack/HomeAssistant_Anti/actions/runs/46687688632) · [独立 HA workflow](https://github.com/chrenguo-stack/HomeAssistant_Anti/actions/runs/46687688377)

同一 CI head 的 H0/H1 定向测试为 151 项通过，评审包生成步骤退出 1。交接时以远端 main 复核，该步骤的 `git merge-base --is-ancestor` 前置条件确实不满足。原 CI 日志未打印步骤中解析出的 base SHA。新会话核对它是否为当前任务的必需检查，保留失败记录和基线差异。[H0/H1 CI](https://github.com/chrenguo-stack/HomeAssistant_Anti/actions/runs/46687688483)

## 4. 前序五项的复核依据

| 任务 | 已完成及本次应复核的判据 | 证据入口 |
|---|---|---|
| **S1-01** 归档与源谱系 | 唯一架构、实施 PR 与产品来源绑定。检查 S1-01 的文档归档和 HA 作业归因更正。区分生产现行权威、历史 BOTA/HA R8 和 S1 源码。 | `EV-20261130-005`、`EV-20261201-001`。[早期交接](N3W_T1_OTA_V1_4_1_S1_01_MINI_HANDOFF_20261130.md) |
| **S1-02** 单组件签名准入 | D1 关闭 Legacy 新事务写入口，D2 将正式 Generic V2 限于 Manager 并隔离 HA 模拟。D3 公共签名合同、三组件发布索引、单组件准入验证器和三个 INSTALL 入口均已有实现与证据。检查本地签名材料缺失、篡改和组合漂移的拒绝路径。 | `EV-20261201-002`、`007–009`、`014–015`（同日编号）。[签名合同](N3W_T1_OTA_V1_4_1_S1_02_SIGNED_RELEASE_CONTRACT.md) · [产品准入复核](../test-evidence/t1-ota-v1.4-s1/20261201-S1-02-product-install.md) |
| **S1-03** 全局互斥与独立恢复 | 核对 D4、D5 及共享事务互斥。确认 Broker 启动许可受事务约束，单组件失败仅恢复该组件，已有 COMMITTED 事务及新写入数据保留。 | `EV-20261201-016`、`017`、`020–021`。[事务与启动证据](../test-evidence/t1-ota-v1.4-s1/20261201-S1-03-transactions.md) |
| **S1-04** Manager 恢复 | 核对数据挂载和写入者约束、静止备份、动态容量、启动与定时接管。恢复后的健康补验跨进程继续，证据暂缺时保留已恢复服务和数据。 | `EV-20261201-022–024`、`026–029`。[Manager 恢复证据](../test-evidence/t1-ota-v1.4-s1/20261201-S1-04-manager-recovery.md) |
| **S1-05** HA/Broker 契约 | 核对 PREPARE 拒绝与已接受 INSTALL 失败分离、三值验收、离线重核、旧版补验和探针非干扰。复验以下三项修复。Broker 静默时停服前验证并持久保留等效自检资格，HA 启动期 503 单独出现时保持待补验，有合格自然收据时 HA 无主动自检发包。 | `EV-20261201-030–041`、`EV-20261202-001–003`。[HA/Broker 契约](../test-evidence/t1-ota-v1.4-s1/20261201-S1-05-ha-broker-contract.md) · [三项修复和出口复核](../test-evidence/t1-ota-v1.4-s1/20261202-S1-05-monitoring-acceptance-remediation.md) |

S1-05 本地完整源码回归 656 项通过、冻结工件用例 1 项本地跳过。重复出口复核核对了 14 条记录并重跑 122 项用例。正式 MQTT 隔离结果覆盖 OTA 维护自检、被动自然收据及独立 OTA 探针。系统服务启动前的历史就绪检查在已存在正式会话时的行为，仍保留为该结果的范围边界。HA R8 与 BOTA-09.2 的实机结果沿用各自原授权和测试范围。[S1-05 最终证据](../test-evidence/t1-ota-v1.4-s1/20261202-S1-05-monitoring-acceptance-remediation.md)

## 5. 执行范围与授权

- 用户已授权下一会话复核 S1-01 至 S1-05，通过后在 PR #12 进入 S1-06。允许源码阅读、受影响测试、隔离 CI 和 GitHub 归档。先保存复核结论，再更新 S1-06 任务坐标。
- 物理 T1（含只读访问）、板卡、USB、真实重启和断电、生产部署、合并 main、发布均排除在本交接范围。实机和生产一次性授权状态为无。
- 历史 D3 未提交的 821 行预览没有实施依据。D1/D2 和 D3 以已归档提交、合同与用例复核。已有证据充分时直接复用，只有相关源码、配置、工作流或产物绑定漂移时补查受影响项。
- 按小步推进并及时反馈。一个节点反复失败时保留已知结果和可复现线索，停在该节点，避免循环试错。

## 6. 新会话执行顺序

1. 完整读取本交接、适用仓库规则、S1 主计划、Current State 和 State Index。Fresh rebind 远端 main、PR #12、实施分支、产品源码和精确 CI head。确认状态坐标一致，核对 Git tree 及适用打包和 CI 输入变化。
2. 依次按表复核 S1-01 至 S1-05。每项记录 PASS、具体问题或缺证据，附对应 SHA、证据 ID 和必要的定向回归结果。检查 skipped、STOP、FAIL 的适用范围。若前序合同或授权/恢复边界仍有阻塞，先记录并停在该节点。
3. 五项均通过后进入 **S1-06「统一产品入口与只读状态」**。从现有 Manager、宿主 IPC 和 HA update 入口梳理组件选择、检查、准备、安装和只读状态。首个小步核对各组件权限、旧 HA schema、重复请求幂等、USB/维护停机/恢复状态以及前端断开时的宿主独立恢复。状态查询应无副作用，也不得推进事务或产生业务验收证据。按主计划补 IPC、Manager、前端和宿主隔离验证，归档后在 S1-06 边界汇报。[S1-06 条目](N3W_T1_SINGLE_COMPONENT_OTA_V1_4_S1_STAGE_EXECUTION_PLAN_20261130.md#s1-06--统一产品入口与只读状态)

~~~text
MASTER_PLAN_FOUND=true
CURRENT_TASK_EXISTS_IN_PLAN=true
NEXT_TASK_MATCHES_PLAN=true
HANDOFF_MATCHES_CURRENT_STATE=true
TASK_ALIGNMENT=PASS
NEXT_SESSION_S1_01_TO_S1_05_REVIEW=PENDING
S1_06_STATUS=NOT_STARTED
~~~

这些字段是本次归档时的快照，新会话须重新核对。

## 7. 必读定位与归档

- [适用仓库规则](../../AGENTS.md)及其引用文件。[工作上下文读取顺序](N3W_PROJECT_WORKING_CONTEXT.md#12-minimum-new-chat-read-set) · [阶段执行计划标准](STAGE_EXECUTION_PLAN_STANDARD.md)
- [Current State](N3W_CURRENT_STATE.md) · [State Index](N3W_CURRENT_STATE_INDEX.md) · [结构化证据台账](../test-evidence/index.jsonl) · [CI 策略](N3W_CI_POLICY_MANIFEST_V1.json) · [已知故障与回归保护](KNOWN_FAILURES_AND_REGRESSION_GUARDS.md)
- 与旧交接冲突时，用最新主计划、状态文档和精确证据还原任务位置。上一轮代码、测试及关键证据已在 PR 分支归档。续接不依赖本地临时文件、历史预览或聊天记录。

~~~text
TEAM_SHARED_WORKSPACE=GITHUB
IMPORTANT_CHAT_ONLY_ARTIFACT_COUNT=0
TEAM_SHARE_COMPLETENESS=PASS
UNARCHIVED_CRITICAL_RESULT_COUNT=0
TEST_EVIDENCE_IDS=EV-20261130-005,EV-20261201-001,EV-20261201-002,EV-20261201-007,EV-20261201-008,EV-20261201-009,EV-20261201-014,EV-20261201-015,EV-20261201-016,EV-20261201-017,EV-20261201-020,EV-20261201-021,EV-20261201-022,EV-20261201-023,EV-20261201-024,EV-20261201-026,EV-20261201-027,EV-20261201-028,EV-20261201-029,EV-20261201-030,EV-20261201-031,EV-20261201-032,EV-20261201-033,EV-20261201-034,EV-20261201-035,EV-20261201-036,EV-20261201-037,EV-20261201-038,EV-20261201-039,EV-20261201-040,EV-20261201-041,EV-20261202-001,EV-20261202-002,EV-20261202-003
~~~

证据 ID 均引用既有记录。本次交接没有新增产品测试。S1-01 至 S1-05 的中间结果和各次精确 run/job 可在台账按 Task ID 查询。
