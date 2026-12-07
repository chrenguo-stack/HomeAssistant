# N3-W T1 Core Stack OTA V1.4.1 — S1-01 mini handoff

MINI_HANDOFF_TEMPLATE_VERSION=1.2

日期：2026-11-30
仓库：chrenguo-stack/HomeAssistant_Anti

## 1. 当前任务与停点

~~~text
HANDOFF_ID=N3W_T1_OTA_V1_4_1_S1_01_HANDOFF_20261130
HANDOFF_STATUS=READY_FOR_S1_02
PREVIOUS_TASK=S1-01
S1_01_STATUS=COMPLETE_BASELINE_CONVERGENCE_ONLY
CURRENT_TASK=S1-02
NEXT_TASK=S1-02
S1_02_STATUS=READY_NOT_STARTED
TASK_CHAIN_MUTATION_ALLOWED=false
TEAM_SHARED_WORKSPACE=GITHUB
PRODUCT_SOURCE_MUTATION_THIS_TURN=false
T1_ACCESS=false
T1_MUTATION=false
BOARD_ACCESS=false
MERGE=false
RELEASE=false
TEST_EVIDENCE_IDS=EV-20261130-001,EV-20261130-002,EV-20261130-003,EV-20261130-004,EV-20261130-005,EV-20261201-001
NEW_TEST_EVIDENCE_IDS=EV-20261130-003,EV-20261130-004,EV-20261130-005,EV-20261201-001
UNARCHIVED_CRITICAL_RESULT_COUNT=0
ARCHIVE_AUDIT=PASS
PUBLIC_SOURCE_ARCHIVED=NOT_APPLICABLE_NO_SOURCE_CHANGE
PUBLIC_TESTS_ARCHIVED=NOT_APPLICABLE_NO_TEST_CHANGE
PUBLIC_DOCS_ARCHIVED=true
KNOWN_FAILURES_UPDATED=NOT_REQUIRED
PRIVATE_RAW_EVIDENCE_PRESENT=false
PRIVATE_RAW_EVIDENCE_PUBLICLY_EXPOSED=false
PRIVATE_EVIDENCE_BINDING_ARCHIVED=NOT_REQUIRED
IMPORTANT_ENVIRONMENT_FACTS_ARCHIVED=NOT_REQUIRED
REGRESSION_GUARD_ARCHIVED=NOT_REQUIRED
UNTRACKED_CRITICAL_ARTIFACTS=0
UNARCHIVED_CRITICAL_KNOWLEDGE=0
REMOTE_EXACT_BINDING=PASS
WORKTREE_CLEAN=NOT_APPLICABLE_REMOTE_ONLY_NO_LOCAL_WORKTREE_ACCESSED
NEXT_SAFE_ENTRY_POINT=S1-02_AFTER_FRESH_REBIND_AND_NEXT_USER_INSTRUCTION
USER_NEXT_STEP=WAIT_FOR_NEXT_EXPLICIT_INSTRUCTION
~~~

S1-01 已完成 GitHub 实施分支、V1.4.1 架构、S1 主计划、Current State、State Index、项目上下文、证据索引和交接指针收敛。产品源码、产品测试和 CI workflow 均未修改。没有访问 T1、板卡、USB、Docker 运行环境或生产服务。

## 2. 唯一实施分支与精确源码起点

- 唯一实施分支：[PR #12](https://github.com/chrenguo-stack/HomeAssistant_Anti/pull/12)，branch integrate/n3w-t1-ota-v1-4-s1-clean-successor-20261130；PR 保持 Draft / Open / Not merged。
- S1-01 已验证的候选/文档 head：commit 8e6690c5cb55a866925dcc9c0297e7da1d8e9883 / tree 9dc22f2d2f30e53a5175258a4517a8d5a7166eeb。
- 最终归档复核基线 head：commit b0a2c17ea914053f30ef87ae5e75a49f0a4be997 / tree 92e5467f99b3dc3b77605cdafbf09567d6f0562f；其 S1 相关 CI 结果及精确 job 归因见 EV-20261201-001。后续文档同步提交仍需在启动新会话时 fresh rebind PR #12 最新 head。
- S1 执行源码基线：commit a93987d29254470770949f13c435382611190f48 / product-source tree 7eafb4196b783b1aed9aae6db2707230f00e4560。
- 中间候选：f4c8baa21a1432b7bd964ed320240edf6e55596a / tree abc6848e38c34901ebd4339e4d2c7d1514b4df91；不是活动实施分支。
- 文档归档提交链：
  - 589519378225034244253a130b3cd30dd996f0b2：V1.4.1 架构、S1 计划、Current State、State Index、项目上下文、证据索引和 handoff 首次对齐。
  - cbdcc9f10140e4e4fe18bbd159e96d55895a9a4c：恢复 State Index 中的历史 clean reference 和 live accepted 标记。
  - 8e6690c5cb55a866925dcc9c0297e7da1d8e9883：保留 pending-state regression test 所需的精确字符串大小写。
- V1.4.1 架构：commit efd9865e34d16a748b079d99735e72054912a9e0，blob 88d1443ca95384d5277a8491c5c7d81af6e94e34。
- 三组件审计：commit dacd9adad33a1f150b0caa2816af1e07a204d509，blob 8ec8e2b427ac4f4f34fd5429e22e2969d2af0fe5。
- 独立复核：commit 1c872e0794f7af65420d79477da090c7af61271c，blob a534983613641f393f2d1d312fa07ff7ff2fc574。
- S1 主计划：docs/development/N3W_T1_SINGLE_COMPONENT_OTA_V1_4_S1_STAGE_EXECUTION_PLAN_20261130.md，正文版本 1.1，blob ede4fb4caa2fe5aa960365bff3fefa06150e367b。
- 当前交接路径：docs/development/N3W_T1_OTA_V1_4_1_S1_01_MINI_HANDOFF_20261130.md。

S1-02 应从本 handoff 最终提交后的 PR #12 最新分支 head 启动；启动前 fresh rebind。产品源码起点仍为 a93987d / 7eafb419。S1-01 的文档提交不改变产品源码基线。

## 3. 固定源码与证据范围

### HA R8
- archive 676985216d6b653ff790d9f1109d0bc48ef15bf2 / tree 7be2298d67b0c273ad035789fb8b2a1cd0f99814。
- product source 8bf8a94c071a0db2f6f9f2c12d2f5100b3dadd85 / tree a931dac178c89bab11d5aed12b53035d2e0dba4e。
- 两树差异 8 个 blob，其中 2 个非 docs：R8V13-13 executor 测试和 KF159 PYZ 执行包。
- 历史证据：HA updater 408 passed、1 skipped；Manager/HA 控制面 35 passed；recovery PYZ SHA256 a9339b217b72d537d5895cc90c06fe0a8fe6f40476abf790ae5e174cbe1c8e15。35 项是 host Manager/IPC 测试，不是 Generic V2 Manager 自身升级闭环。

### Broker BOTA-09.2
- archive bf98149da1c4d7cf997c87525fb76e7859825b15 / tree 135cc7536c8703c07e7bd23275550f863019d93f。
- product source dc64425087557fa3d6c3d9e099aa6ba9b8fa980b / tree d0edfce345776dcf28a5a15645790fd9ee5b30d7。
- 两树差异 6 个 docs blob，产品源码一致。
- 回归 471 passed、2 skipped、1 deselected，9 unittest passed；PYZ SHA256 b314e96c91742e3524ed5fe322722bab0014ef0fdbbc691fb1287c81ecd42733；manifest SHA256 5617fdc1cf4a9ee7d14968b07a82a0a86da8dce686e16398e2120407d5d99801。
- 证据范围仅为备用 T1 scoped lab acceptance CLOSED_PASS_SCOPED_LAB；远端 Broker workflow 仍 DEFERRED_NOT_PASS。

### Manager Generic V2 与 HA package binding
- Manager KF-144 manifest 为 manager-1cae18039eee-kf144.json，IMAGE_ONLY_V1；target image local/greenhouse-manager:fresh-1cae18039eee；predecessor local/greenhouse-manager:fresh-44e7d7472714；target tar SHA256 bbce0ee5c399b2fbc315dcf34affb6391f54864144faba4f9efb983b160c8734。
- KF-144 上游工件：HomeAssistant run 45173188918 / artifact 14818431290 / digest 06baebb16e78f2d919e87cf4fd8bfadae43a59b78970151262fc4ef2d6edc4d4。
- Manager A-to-B run 46459920379 PASS；source 290 passed；exact-manager-slice PASS；KF-144 package PASS；pre-U1 V2 simulation 1 passed。
- KF-144 Manager package artifact 15398266883 / digest SHA256 162480dae2ebc5a80655b8fb8ecab0bea0fd0e38393bac852b5dbdd2acc51d05；PYZ SHA256 a13f115ee086a943083e009315a84c22f529dbbb62f905e7c116b536c82dfb9a；target image ID sha256:9547078268e5f2550b46583abbd87d9f0a6bbaa727a0af2c19379ca906954867。
- 独立旧 exact-manager-slice artifact 15397414486 / digest SHA256 0e3e5c292266a19fef128207ef3fec2b9e3613fed0515f5f46d8e31ca28b7277；它绑定 manager-5b32 旧目标，不是 KF-144 新目标包。
- HA 2026.10.4 target-binding run 46459920621 PASS；上游 artifact 13391983948 / digest df95749cec1e48796d2cf3241d19739601fe7be78c48638284d10eec786e4fd2；target archive SHA256 eba1da958fc9c759c30d1cb34445c364e895bcd8d5e6c0d8392ab6849ece9973，835309535 bytes；签名分发冻结 HA archive 测试 1 passed。
- HA recovery artifact 15398131129 / digest SHA256 4d03156fa1a38d60181334d0e2a54a82d850b08c4c68b85062a709678a4ae382。

### 树比较
- HA source → Broker source：63 个 blob 差异，37 个非 docs，包含 Broker 新增实现和共享 HA/host 整合。
- Broker source → PR #12 candidate：31 个 blob 差异，10 个非 docs，全部为治理、安全、证据工具及 CI；无未分类产品 updater/runtime 漂移。
- 中间候选 → PR #12 candidate：只有 Manager A-to-B 和 HA target-binding 两个 workflow blob 变化，产品源码未变。

## 4. S1-01 CI 与文档修复记录

旧 exact head a93987d 的最后记录仍为 23 success、4 pending、4 skipped、0 failure，时间 2026-11-30T09:01:27Z；该 SHA 已达到三次主动检查上限，本轮未再次轮询。

已验证候选 head 8e6690c5 的 S1 相关 CI：
- Manager A-to-B 46459920379：PASS。
- HA target binding 46459920621：PASS；其中 exact-binding job 完成冻结工件下载、目标绑定及签名分发校验。
- HA exact artifact workflow 46459920563：workflow 结果为 success，但 exact-artifact job 实际为 skipped；不得将该 job 记为 PASS。
- Current Authority 46459920443：PASS；一致性报告 PASS，回归测试 15 passed，accepted live authority contract PASS。
- Public repository safety 46459920556：PASS。
- Fast source/exact closure 46459920425：PASS。
- T1 deployment gate 46459920517：PASS（GitHub gate，不代表真实 T1 操作）。

最终归档复核基线 head b0a2c17 的 S1 相关 CI：
- Manager A-to-B 46536225842：PASS；source、exact-manager-slice、KF-144 successor package、pre-U1 V2 simulation 四个 job 全部 PASS。
  - KF-144 Manager package artifact 15434630984，SHA256 9884e91a6f0822a5c76259a6dfbed6de2f1b9868afbbc32902772a0f9fdcaec8。
  - 独立旧 manager-5b32 exact slice artifact 15433682757，SHA256 d94194a1c204c338124bed39e1c60fdf127be31dbd6a3c7f1bf45c7ff0c322dc；不是 KF-144 新目标包。
- HA exact-artifact workflow 46536225908：workflow 结果为 success，但 exact-artifact job 为 skipped；不作为 exact-artifact PASS。
- HA target-binding 46536226257：PASS；exact-binding job 完成上游工件身份核验、冻结 HA 工件下载、目标绑定和签名分发校验。
  - HA recovery artifact 15434911813，SHA256 54cd36ac704689c9c29e4a1bf49599ec90c92cf27378325219e9c22014656d91。
- Current Authority 46536226090：PASS。
- Public repository safety 46536226045：PASS；后续最新安全运行 46536669980：PASS。
- Fast source/exact closure 46536225986：PASS。
- T1 deployment gate 46536226265：PASS（仅 CI gate）。
- 上述结果只验证 b0a2c17 上既有产品源码及文档/证据状态，不代表 V1.4.1 产品功能验收、真实 T1 验收或发布批准。

文档 CI 中两次失败已归档并修复：
- EV-20261130-003：Current Authority 首次失败，State Index 缺少 historical clean reference；已恢复历史 source/head 和 manager 引用。
- EV-20261130-004：pending-state regression test 失败，State Index 没有保留精确的 “Live upgrade accepted” 大小写标记；已修复，Current Authority 15 项回归通过。
- EV-20261130-005：记录 8e6690c5 候选 head 的 Manager/HA package、simulation、Current Authority、安全和 fast CI 结果；HA exact-artifact job 的归因由 EV-20261201-001 更正。
- EV-20261201-001：记录 b0a2c17 归档复核 CI，并明确 HA exact-artifact job skipped、HA exact-binding job PASS；不把 skipped 记为通过。

EV-20261130-001/002 仍保留：前者记录上游 artifact API 仓库定位错误，后者记录 Manager PYZ 初始漏打包四个 Broker 模块。旧失败 package artifacts 15358087395 和 15358137661 禁止复用。新 head 已生成并验证的新 package artifact 不等于 V1.4.1 最终产品验收或发布批准。

## 5. V1.4.1 后续验收条件

- Broker PREPARE_REJECTED 与 accepted INSTALL failure 分离；准备拒绝不创建已接受事务、不停正式服务、不消费 INSTALL 授权。
- 旧版恢复后的健康补验跨进程重启持续；无累计总次数和固定时限；等待时不重复停服、恢复、目录切换或重放授权。
- 探针优先使用自然正式消息；必要探针隔离身份/通道，不驱逐正式 MQTT client、不写 retained、不污染 HA Recorder/历史曲线。
- INSTALL 离线重核本地签名材料、组件/组合身份、前代/peer、兼容性、执行器、授权、恢复点和容量；材料齐全且通过时允许离线安装；不通过时停服前拒绝。
- COMMITTED 事务不可回滚；进程退出、状态查询失败或 UI 断连不能降级为可回滚。
- A 成功后 B 失败，只回滚 B；保留 A 已提交版本和 A 成功后产生的新数据。

以上条件已写入 S1 主计划，原 S1-01～S1-08 编号不变；对应任务分别落在 S1-02、S1-03、S1-04、S1-05 和 S1-07。

## 6. MOTA 与授权边界

MOTA 保持 STOPPED_HISTORICAL_ONLY。f553c174a43f032bed00396e113a0598dc572cc8 相对 Broker archive 只有四份 MOTA 设计/计划文档差异，无可执行协调器；保留历史，不恢复实现。

PR #14（`docs/n3w-v14-architecture-review-handoff-20261130`）已明确标记为 SUPERSEDED / HISTORICAL ONLY，保留 Open / Draft 仅供追溯。其 V1.4 独立复核交接及 §4 旧启动提示不再是活动入口；当前唯一实施入口为 PR #12 / V1.4.1 S1。

本轮没有产品源码、产品测试或 workflow 修改，没有 main 合并、历史重写、T1/板卡/USB/Docker runtime 访问、生产服务变更、部署或发布。PR #12 仍为 Draft / Open。

## 7. S1-02 准确启动条件

1. 先读取本 handoff、Current State、State Index 和 S1 主计划。
2. 重新读取 PR #12 当前 head；确认仍是唯一实施分支且无未审阅的新提交。
3. 从 PR #12 最新文档归档 head 开始 S1-02；产品源码基线固定为 a93987d / tree 7eafb419。
4. 首个涉及 updater/target/package 的源码提交必须在新 source head 重新触发 Manager A-to-B 与 HA target-binding 两个 workflow；当前 head 的 PASS 只验证 S1-01 归档时的既有产品源码，不替代后续代码变更后的 CI。
5. 实施单组件签名准入、PREPARE/INSTALL 本地双重重核和旧写入口收敛。INSTALL 所需可信材料全部本地存在且重核通过时允许离线开始；缺失或不匹配时停服前拒绝。
6. 不执行 S1-03 及后续任务，除非后续授权明确扩展。

~~~text
FRESH_REBIND_REQUIRED=true
MASTER_TASK_DOCUMENT=docs/development/N3W_T1_SINGLE_COMPONENT_OTA_V1_4_S1_STAGE_EXECUTION_PLAN_20261130.md
MASTER_TASK_DOCUMENT_SHA=ede4fb4caa2fe5aa960365bff3fefa06150e367b
ARCHITECTURE_HEAD=efd9865e34d16a748b079d99735e72054912a9e0
IMPLEMENTATION_BRANCH=integrate/n3w-t1-ota-v1-4-s1-clean-successor-20261130
IMPLEMENTATION_PR=12
S1_01_VALIDATED_HEAD=8e6690c5cb55a866925dcc9c0297e7da1d8e9883
S1_01_VALIDATED_TREE=9dc22f2d2f30e53a5175258a4517a8d5a7166eeb
S1_01_ARCHIVE_VERIFICATION_BASE_HEAD=b0a2c17ea914053f30ef87ae5e75a49f0a4be997
S1_01_ARCHIVE_VERIFICATION_BASE_TREE=92e5467f99b3dc3b77605cdafbf09567d6f0562f
S1_01_ARCHIVE_CI_STATUS=ALL_S1_RELEVANT_PASS_WITH_HA_EXACT_BINDING
S1_01_ARCHIVE_HA_EXACT_ARTIFACT_JOB=SKIPPED_NOT_PASS_RUN_46536225908
S1_01_ARCHIVE_HA_EXACT_BINDING_JOB=PASS_RUN_46536226257
PR14_STATUS=SUPERSEDED_HISTORICAL_ONLY_OPEN_DRAFT
EXECUTION_SOURCE_COMMIT=a93987d29254470770949f13c435382611190f48
EXECUTION_SOURCE_TREE=7eafb4196b783b1aed9aae6db2707230f00e4560
CURRENT_TASK=S1-02
NEXT_TASK=S1-02
S1_01_STATUS=COMPLETE_BASELINE_CONVERGENCE_ONLY
S1_02_STATUS=READY_NOT_STARTED
MOTA_EXECUTION=STOPPED_HISTORICAL_ONLY
T1_ACCESS=false
T1_MUTATION=false
BOARD_ACCESS=false
MERGE=false
RELEASE=false
~~~

