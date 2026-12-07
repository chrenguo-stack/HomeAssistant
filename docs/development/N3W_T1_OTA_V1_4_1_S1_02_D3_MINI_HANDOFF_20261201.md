# N3-W T1 Core Stack OTA V1.4.1 — S1-02 D3 mini handoff

`MINI_HANDOFF_TEMPLATE_VERSION=1.2`

日期：2026-12-01

本交接按 `docs/development/templates/mini-handoff-template.md` V1.2 编写。
本文件是恢复现场快照，不改变 S1 主计划任务链，不授予新的执行权限。

## 1. 当前任务与停点

- 当前任务：S1-02「单组件签名准入和旧写入口收敛」。
- 已完成：D1 Legacy 新事务入口关闭；D2 Generic V2 限制为 Manager-only，并将 HA P3 模拟与正式 Generic V2 入口隔离。
- 当前状态：D1/D2 已有提交及相关 CI 证据；D3 尚未完成。
- 当前停点：D3 公共签名发布合同设计/实现边界。上一轮曾生成一个未提交的 821 行公共模块预览；未进入分支、无测试、无提交，不得作为实现起点。上一轮因发现 HA 专用验证器与三组件公共合同边界未厘清而停止。
- 下一步安全顺序：先修复 S1-02 的文档/状态坐标并归档 D1/D2 CI 证据，再继续 D3；不得直接从旧预览代码续写。

~~~text
HANDOFF_ID=N3W_T1_OTA_V1_4_1_S1_02_D3_HANDOFF_20261201
HANDOFF_STATUS=READY_FOR_FRESH_REBIND_AND_STATE_RECONCILIATION
PREVIOUS_TASK=S1-02_D1_D2
CURRENT_TASK=S1-02
CURRENT_SUBSTEP=D3
NEXT_TASK=S1-02_D3_AFTER_STATE_RECONCILIATION
S1_01_STATUS=COMPLETE_BASELINE_CONVERGENCE_ONLY
D1_STATUS=COMPLETE_COMMITTED
D2_STATUS=COMPLETE_COMMITTED
D3_STATUS=INCOMPLETE_STOPPED_BEFORE_COMMIT
D3_PREVIEW_STATUS=UNCOMMITTED_NON_AUTHORITATIVE
D3_PREVIEW_REUSE=PROHIBITED
TASK_CHAIN_MUTATION_ALLOWED=false
~~~ 

### D1 / D2 精确提交和变更范围

- D1 commit [`7865756fc4d1dc7e37fa2fa26c9c1a0a5498a545`](https://github.com/chrenguo-stack/HomeAssistant_Anti/commit/7865756fc4d1dc7e37fa2fa26c9c1a0a5498a545)：关闭 Legacy 新事务 plan/apply 入口；产品 CoreUpdater 默认拒绝 legacy apply；Generic V2 的 plan/apply 拒绝 Home Assistant 与 Broker 目标，只允许 Manager。
- D2 test-contract commit [`5f3a4b6524b5d4f287162fa87069195c435f630d`](https://github.com/chrenguo-stack/HomeAssistant_Anti/commit/5f3a4b6524b5d4f287162fa87069195c435f630d)：Generic V2 的正向变更/回滚测试只保留 Manager 参数，不再把 HA/Broker 当作 Generic V2 正常执行对象。
- D2 isolation/final commit [`d5a13706937c2afdfb9d3fefbe19ff1e88950b46`](https://github.com/chrenguo-stack/HomeAssistant_Anti/commit/d5a13706937c2afdfb9d3fefbe19ff1e88950b46)：将 Generic V2 Manager 限制提取为统一守卫；HA P3 模拟测试使用专用模拟子类，避免模拟测试绕过或污染正式 Manager-only 入口。

主要改动文件：
- `tools/n3w_t1_core_updater.py`
- `tools/n3w_t1_core_updater_core.py`
- `tools/n3w_t1_core_updater_v2.py`
- `tests/tools/test_n3w_t1_core_updater.py`
- `tests/tools/test_n3w_t1_core_updater_a2.py`
- `tests/tools/test_n3w_t1_core_updater_ha_p3_simulation.py`

D1/D2 最新有效相关 CI（精确 head 为 d5a1370）：
- Manager A-to-B run [46553087966](https://github.com/chrenguo-stack/HomeAssistant_Anti/actions/runs/46553087966)：PASS；source、exact-manager-slice、KF-144 successor package、pre-U1 V2 simulation 四个 job 均 PASS。
- HA target-binding run [46553087838](https://github.com/chrenguo-stack/HomeAssistant_Anti/actions/runs/46553087838)：PASS；source 与 exact-binding 两个 job 均 PASS。
- Public Repository Safety run [46553087834](https://github.com/chrenguo-stack/HomeAssistant_Anti/actions/runs/46553087834)：PASS。
- Current Authority run [46553087981](https://github.com/chrenguo-stack/HomeAssistant_Anti/actions/runs/46553087981)：PASS。
- Fast Source / Exact Closure run [46553087988](https://github.com/chrenguo-stack/HomeAssistant_Anti/actions/runs/46553087988)：PASS。
- T1 deployment gate run [46553089328](https://github.com/chrenguo-stack/HomeAssistant_Anti/actions/runs/46553089328)：PASS；这是 CI gate，不代表执行了 T1 部署。
- 中间提交曾有 Manager/HA CI 失败；最终以 d5a1370 的上述精确 head 结果为准，不把中间失败误写成最终失败，也不隐藏其修复过程。

## 2. GitHub 续接入口

- 仓库：`chrenguo-stack/HomeAssistant_Anti`
- PR #12：[integrate(ota): V1.4.1 S1 clean single-component OTA successor](https://github.com/chrenguo-stack/HomeAssistant_Anti/pull/12)
- 唯一实施分支：`integrate/n3w-t1-ota-v1-4-s1-clean-successor-20261130`
- 本交接生成前已核对分支 HEAD：`d5a13706937c2afdfb9d3fefbe19ff1e88950b46`
- 对应 Git tree：`b176bda5caf4e767afd327f528cb3856a640d6f5`
- PR 状态：OPEN / DRAFT / NOT MERGED。
- V1.4.1 架构：commit `efd9865e34d16a748b079d99735e72054912a9e0`，blob `88d1443ca95384d5277a8491c5c7d81af6e94e34`。
- S1 Master Task Document：`docs/development/N3W_T1_SINGLE_COMPONENT_OTA_V1_4_S1_STAGE_EXECUTION_PLAN_20261130.md`，当前 blob `ede4fb4caa2fe5aa960365bff3fefa06150e367b`。
- Current State：`docs/development/N3W_CURRENT_STATE.md`，当前 blob `92703345d0ff555452bb69d96b27d80ee4d70f85`。
- State Index：`docs/development/N3W_CURRENT_STATE_INDEX.md`，当前 blob `38e46ac6c9198d3ea4085bb734b398a57292dc87`。
- 上一份 S1-01 mini handoff：`docs/development/N3W_T1_OTA_V1_4_1_S1_01_MINI_HANDOFF_20261130.md`，blob `9019f0c9ead86cefa0ee894cda130320e32ac0b3`。
- mini 模板 authority：`docs/development/templates/mini-handoff-template.md`，V1.2，blob `3d57e9a2283acda660357d89c82de623cee4d972`。
- 项目规则：`AGENTS.md`、`docs/skills/greenhouse-github-development-efficiency/SKILL.md`、`docs/development/development-artifact-archive-rules.md`、`docs/development/TEAM_COLLABORATION_WORKSPACE_STANDARD.md`、`docs/development/STAGE_EXECUTION_PLAN_STANDARD.md`。

### 当前必须先解决的状态不一致

PR #12 最新分支 head 已包含 D1/D2 源码及测试提交，但下列状态文档仍保留 S1-02 `READY_NOT_STARTED`，且仍将产品源码基线写为 S1-01 时的 `a93987d29254470770949f13c435382611190f48` / tree `7eafb4196b783b1aed9aae6db2707230f00e4560`：

- S1 主计划 §S1-02；
- `N3W_CURRENT_STATE.md`；
- `N3W_CURRENT_STATE_INDEX.md`；
- PR #12 描述；
- S1-01 handoff 的 S1-02 启动状态。

因此，S1-01 的 `a93987d` 是 S1-02 改码前历史起点，不再是当前 D3 的源码起点。当前 D3 必须从分支 head `d5a13706937c2afdfb9d3fefbe19ff1e88950b46` / tree `b176bda5caf4e767afd327f528cb3856a640d6f5` 继续。

按 Stage Execution Plan Standard，handoff 不得自行改写 master plan 或 Current State。新会话必须先修复这些任务坐标，再开始 D3。

## 3. 下一步

- 下一动作：新会话先 fresh rebind PR #12、分支 head、Master Task Document、Current State、State Index 和 d5a1370 的相关 CI；将 D1/D2 已完成、D3 未完成、当前执行源码 head/tree 同步到主计划和状态文档；同时补齐 D1/D2 精确 CI 结果的结构化 EV 记录并运行证据校验。全部对齐后，才开始 D3。
- D3 范围：定义 Manager/Broker/HA 共享的签名发布数据合同与最小共用验证原语；保留 HA 专用验证器的既有职责，只有在合同兼容性和测试证明后才做必要抽取。先定 schema、字段约束、模块边界与正反测试矩阵，再分小步实现。
- D3 必须遵守 V1.4.1 §2.5 和 S1-02 的 INSTALL_RECHECK：签名索引/发布清单绑定、单组件目标、批准前代与 peer 身份、平台/工件摘要和大小、兼容性、Updater 版本/能力、授权、恢复材料、容量均须在 INSTALL 时基于本地可信材料重核；材料齐全且通过时支持离线 INSTALL，不要求联网刷新索引；不匹配或缺失必须在停服前拒绝。
- D3 禁止：一次性重写成大型共享验证器；把 HA 专用规则误推广成 Manager/Broker 通用规则；允许零差异、合同单独变化或多组件变化；把 CI artifact 当作产品签名授权；先停服后才发现准入失败。
- 过程控制：每个小节点先定义完成条件和测试；完成一个可验证节点即反馈；同一节点反复报错或出现无法解释的源码/证据漂移时立即停止，不循环试错，不一次推进多个后续任务。
- 暂停边界：D3 完成并提交必要测试/证据后停止，等待用户下一步指令；不自动进入 S1-03。

~~~text
NEXT_TASK_CHAIN=S1-02(D1 COMPLETE -> D2 COMPLETE -> D3 INCOMPLETE -> S1-02 EXIT) -> S1-03
TASK_CHAIN_MUTATION_ALLOWED=false
PRODUCT_SOURCE_MUTATION_ALLOWED=D3_SCOPE_ONLY_AFTER_STATE_ALIGNMENT
T1_ACCESS=false
T1_MUTATION=false
BOARD_ACCESS=false
USB_ACCESS=false
DOCKER_PRODUCTION_ACCESS=false
PRODUCTION_MUTATION=false
MERGE=false
RELEASE=false
~~~ 

## 3A. 条件补充信息

~~~text
TARGET=GitHub repository chrenguo-stack/HomeAssistant_Anti, PR #12 branch integrate/n3w-t1-ota-v1-4-s1-clean-successor-20261130
MUTATION_OR_RECOVERY_ACTION=仅允许文档/证据归档及经 fresh rebind 后的 D3 源码与测试；无生产动作
PRE_ACTION_BASELINE=branch d5a13706937c2afdfb9d3fefbe19ff1e88950b46, tree b176bda5caf4e767afd327f528cb3856a640d6f5

AUTHORIZATION_SOURCE=用户对 S1-02 D3 开发的明确指令
AUTHORIZATION_SCOPE=仅 D3 共享签名发布合同与必要测试；本交接不扩大范围
AUTHORIZATION_STATE=granted_for_D3_source_and_test_work
AUTHORIZATION_REPLAY_ALLOWED=false

EXACT_SOURCE_HEAD=d5a13706937c2afdfb9d3fefbe19ff1e88950b46
EXACT_SOURCE_TREE=b176bda5caf4e767afd327f528cb3856a640d6f5
EXACT_ARTIFACT=Manager A-to-B run 46553087966; HA target-binding run 46553087838; no D3 package artifact
EXACT_TRANSACTION=N/A
EXACT_RUNTIME_AUTHORITY=production authority unchanged; no T1/runtime action in this task

LAST_SUCCESSFUL_STEP=D1/D2 source/test changes committed; Manager A-to-B and HA target-binding both PASS on d5a1370
ACTUAL_CHANGES_ALREADY_MADE=Legacy CLI plan/apply bypass disabled; legacy CoreUpdater write disabled by default; Generic V2 plan/apply Manager-only; Generic V2 tests aligned; HA P3 simulation isolated in a dedicated test subclass
ROLLBACK_OR_RECOVERY_ENTRY=N/A; no production/runtime mutation; preserve all branch history
FRESH_REBIND_REQUIRED=true
STOP_CONDITION=任何状态文档仍与实际分支不一致时不得开始 D3；同一实现节点反复失败时停止；不得访问 T1/板卡/USB/生产服务
~~~ 

D3 未提交预览说明：
- 预览路径：`tools/n3w_t1_core_updater_signed_release_common.py`。
- 预览约 821 行，曾创建未附着到分支的 Git tree object；该预览没有提交 SHA，tree SHA 未作为权威保存。
- 在 d5a1370 分支上读取该路径返回 404；没有对应测试文件、commit 或 CI。
- 该预览已被判定为非权威探索产物，禁止恢复或直接提交；新会话应基于当前 head 重新设计最小公共合同。

## 4. 新会话启动语

~~~text
继续「温室环境监测系统（ESP32-C6）」项目，仓库 chrenguo-stack/HomeAssistant_Anti，推进 T1 Core Stack OTA V1.4.1 的 S1-02。

先读取：
- docs/development/templates/mini-handoff-template.md
- docs/development/N3W_T1_CORE_STACK_OTA_PRODUCT_ARCHITECTURE_V1.4.1_20261130.md
- docs/development/N3W_T1_SINGLE_COMPONENT_OTA_V1_4_S1_STAGE_EXECUTION_PLAN_20261130.md
- docs/development/N3W_CURRENT_STATE.md
- docs/development/N3W_CURRENT_STATE_INDEX.md
- docs/development/N3W_T1_OTA_V1_4_1_S1_02_D3_MINI_HANDOFF_20261201.md
- AGENTS.md 及其要求的开发、归档、协作规则

Fresh rebind：
- PR #12 和分支 integrate/n3w-t1-ota-v1-4-s1-clean-successor-20261130
- 当前 head、tree 和 PR 状态
- D1 commit 7865756fc4d1dc7e37fa2fa26c9c1a0a5498a545
- D2 commits 5f3a4b6524b5d4f287162fa87069195c435f630d、d5a13706937c2afdfb9d3fefbe19ff1e88950b46
- Manager A-to-B run 46553087966、HA target-binding run 46553087838
- Master plan / Current State / State Index 的任务坐标

当前停点：
D1、D2 已完成；D3 尚未完成。先处理 S1-02 文档状态与 D1/D2 CI 证据归档，再开始 D3。当前源码起点为 d5a13706937c2afdfb9d3fefbe19ff1e88950b46 / tree b176bda5caf4e767afd327f528cb3856a640d6f5。

当前任务：
S1-02 / D3 共享签名发布合同。

下一任务链：
完成状态对齐与证据归档 -> D3 设计/最小实现/测试/提交 -> 停止并等待用户指令 -> 后续按主计划进入 S1-03。

按用户要求小步推进并及时反馈；同一节点频繁出错即停止，不循环试错。不得复用未提交的 821 行预览代码。不得访问 T1、板卡、USB、生产服务；不得合并 main、发布或部署。
~~~

## 5. mini handoff 完整性检查

~~~text
MINI_HANDOFF_TEMPLATE_VERSION=1.2
MINI_HANDOFF_COMPLETE=PASS

TEAM_SHARED_WORKSPACE=GITHUB
GITHUB_STATE_ALIGNED=false
IMPORTANT_CHAT_ONLY_ARTIFACT_COUNT=0
UNARCHIVED_CRITICAL_RESULT_COUNT=1

LIVE_OR_PHYSICAL_MUTATION_PENDING=false
PRODUCTION_RECOVERY_IN_PROGRESS=false
UNCONSUMED_ONE_SHOT_AUTHORIZATION=false
ROLLBACK_STATE_AMBIGUOUS=false
CURRENT_STATE_AMBIGUOUS=true

SUPPLEMENT_REQUIRED=true
SUPPLEMENT_COMPLETE=true
FORMAL_HANDOFF_RECOMMENDED=false

FRESH_REBIND_REQUIRED=true
MASTER_TASK_DOCUMENT_BOUND=true
TASK_ALIGNMENT=FAIL
NEXT_ACTION_EXPLICIT=true
NEXT_TASK_CHAIN_EXPLICIT=true
STOP_BOUNDARY_EXPLICIT=true

TEAM_SHARE_COMPLETENESS=FAIL
RESUME_D3_IMPLEMENTATION_ALLOWED=false
RESUME_ALLOWED_AFTER=MASTER_PLAN_CURRENT_STATE_INDEX_ALIGNMENT_AND_EV_ARCHIVE
TEST_EVIDENCE_IDS=NOT_YET_ASSIGNED_D1_D2_CI_ARCHIVE_REQUIRED
~~~

说明：
- 本 handoff 已完整记录恢复所需信息，但当前 GitHub 的主计划、Current State、State Index 与实际 D1/D2 进度不一致，因此 `TASK_ALIGNMENT=FAIL`。新会话先恢复一致性，未通过前不得开始 D3 实现。
- D1/D2 的最终 CI 已在 GitHub Actions 可追溯，但尚未在 `docs/test-evidence/index.jsonl` 中找到对应 EV 记录；按仓库归档规则，先补录并验证后再开始新的开发边界。
- `TEAM_SHARE_COMPLETENESS=FAIL` 反映上述状态/证据归档债务，不表示 D1/D2 的最新相关 CI 失败。
- 本 handoff 不改变产品源码、生产 authority 或任务链，不构成 T1、板卡、合并或发布授权。
