# N3-W T1 Core Stack OTA V1.4.1 — S1 单组件 OTA 收敛阶段执行计划

`STAGE_EXECUTION_PLAN_TEMPLATE_VERSION=1.0`

日期：2026-11-30（V1.44 归档修订：2026-12-04）

## 1. 计划身份与权威

~~~text
PLAN_ID=N3W_T1_CORE_STACK_OTA_V1_4_S1_SINGLE_COMPONENT_CONVERGENCE
PLAN_VERSION=1.44
PLAN_STATUS=ACTIVE
LONG_TERM_GOAL=N3W_T1_OTA_PRODUCTIZATION
STAGE_GOAL=V1_4_1_SINGLE_COMPONENT_OTA_CONVERGENCE
TASK_CHAIN_MUTATION_ALLOWED=false
ARCHITECTURE_VERSION=V1.4.1
ARCHITECTURE_HEAD=efd9865e34d16a748b079d99735e72054912a9e0
ARCHITECTURE_BLOB=88d1443ca95384d5277a8491c5c7d81af6e94e34
V1_4_1_ARCHITECTURE_BRANCH=docs/n3w-t1-ota-v1-4-1-20261130
MAIN_AT_REBIND=36f9f344e7b2783cd65bad3add4b08abcd7dff78
COMPONENT_AUDIT_BRANCH=review/n3w-t1-v1-4-1-component-audit-20261130
COMPONENT_AUDIT_HEAD=dacd9adad33a1f150b0caa2816af1e07a204d509
COMPONENT_AUDIT_BLOB=8ec8e2b427ac4f4f34fd5429e22e2969d2af0fe5
INDEPENDENT_REVIEW_BRANCH=review/n3w-t1-v141-audit-followup-plan-20261130
INDEPENDENT_REVIEW_HEAD=1c872e0794f7af65420d79477da090c7af61271c
INDEPENDENT_REVIEW_BLOB=a534983613641f393f2d1d312fa07ff7ff2fc574
IMPLEMENTATION_PR=12
IMPLEMENTATION_BRANCH=integrate/n3w-t1-ota-v1-4-s1-clean-successor-20261130
IMPLEMENTATION_BRANCH_HEAD_AT_S1_01_START=a93987d29254470770949f13c435382611190f48
EXECUTION_SOURCE_COMMIT=b5b9c76726bf80bf71a559ec69ea500c07b9a3bd
EXECUTION_SOURCE_TREE=17f0f3b52730a02e968fc6189aaf6b20460201f2
INTERMEDIATE_SOURCE_COMMIT=f4c8baa21a1432b7bd964ed320240edf6e55596a
INTERMEDIATE_SOURCE_TREE=abc6848e38c34901ebd4339e4d2c7d1514b4df91
HA_R8_ARCHIVE_HEAD=676985216d6b653ff790d9f1109d0bc48ef15bf2
HA_R8_ARCHIVE_TREE=7be2298d67b0c273ad035789fb8b2a1cd0f99814
HA_R8_PRODUCT_SOURCE_HEAD=8bf8a94c071a0db2f6f9f2c12d2f5100b3dadd85
HA_R8_PRODUCT_SOURCE_TREE=a931dac178c89bab11d5aed12b53035d2e0dba4e
BROKER_ARCHIVE_HEAD=bf98149da1c4d7cf997c87525fb76e7859825b15
BROKER_ARCHIVE_TREE=135cc7536c8703c07e7bd23275550f863019d93f
BROKER_PRODUCT_SOURCE_HEAD=dc64425087557fa3d6c3d9e099aa6ba9b8fa980b
BROKER_PRODUCT_SOURCE_TREE=d0edfce345776dcf28a5a15645790fd9ee5b30d7
HISTORICAL_MOTA_HEAD=f553c174a43f032bed00396e113a0598dc572cc8
HISTORICAL_MOTA_TREE=1ad47c1c926ae6c8a08e7f8b0c653d8fc7d4712d
ARCHITECTURE_APPENDIX_SOURCE_BASELINE=f553c174a43f032bed00396e113a0598dc572cc8
ARCHITECTURE_APPENDIX_SOURCE_BASELINE_ROLE=HISTORICAL_MOTA_DOCUMENT_PROVENANCE_ONLY_NOT_EXECUTION_SOURCE
PR12_OLD_EXECUTION_SOURCE_HEAD_LAST_OBSERVED_CI=23_SUCCESS_4_PENDING_4_SKIPPED_0_FAILURE
PR12_OLD_EXECUTION_SOURCE_HEAD_LAST_OBSERVED_AT=2026-11-30T09:01:27Z
PR12_OLD_EXECUTION_SOURCE_HEAD_CI_POLL_LIMIT=3_REACHED_NO_REPOLL_SAME_SHA
PR12_OLD_EXECUTION_SOURCE_HEAD_PENDING_S1_RELEVANT=MANAGER_A_TO_B,HA_2026_10_4_TARGET_BINDING
PR12_OLD_EXECUTION_SOURCE_HEAD_PENDING_OTHER=C07_NODE_RETIREMENT,M2_NODE_AUTH_BOARD_LAB
S1_01_VALIDATED_HEAD=8e6690c5cb55a866925dcc9c0297e7da1d8e9883
S1_01_VALIDATED_TREE=9dc22f2d2f30e53a5175258a4517a8d5a7166eeb
S1_01_ARCHIVE_COMMITS=589519378225034244253a130b3cd30dd996f0b2,cbdcc9f10140e4e4fe18bbd159e96d55895a9a4c,8e6690c5cb55a866925dcc9c0297e7da1d8e9883
S1_01_CI_STATUS=ALL_S1_RELEVANT_PASS_ON_8E6690C5
S1_01_CI_RUN_IDS=46459920379,46459920621,46459920563,46459920443,46459920556,46459920425,46459920517
S1_01_ARCHIVE_VERIFICATION_BASE_HEAD=b0a2c17ea914053f30ef87ae5e75a49f0a4be997
S1_01_ARCHIVE_VERIFICATION_BASE_TREE=92e5467f99b3dc3b77605cdafbf09567d6f0562f
S1_01_ARCHIVE_CI_STATUS=ALL_S1_RELEVANT_PASS_WITH_HA_EXACT_BINDING
S1_01_ARCHIVE_CI_RUN_IDS=46536225842,46536226257,46536225908,46536226090,46536226045,46536225986,46536226265,46536669980
S1_01_ARCHIVE_HA_EXACT_ARTIFACT_RUN=46536225908
S1_01_ARCHIVE_HA_EXACT_ARTIFACT_JOB=SKIPPED_NOT_PASS
S1_01_ARCHIVE_HA_EXACT_BINDING_RUN=46536226257
S1_01_ARCHIVE_HA_EXACT_BINDING_JOB=PASS
S1_01_NEW_EVIDENCE_IDS=EV-20261130-003,EV-20261130-004,EV-20261130-005,EV-20261201-001
PR14_STATUS=SUPERSEDED_HISTORICAL_ONLY_OPEN_DRAFT
PR14_SUPERSEDED_BY=PR12_V1_4_1_S1
S1_02_START_SOURCE_COMMIT=a93987d29254470770949f13c435382611190f48
S1_02_START_SOURCE_TREE=7eafb4196b783b1aed9aae6db2707230f00e4560
S1_02_START_BRANCH_HEAD=FRESH_REBIND_PR12_HEAD_AFTER_S1_01_FINAL_DOC_SYNC
S1_01_STATUS=COMPLETE_BASELINE_CONVERGENCE_ONLY
S1_02_STATUS=COMPLETE_SOURCE_LOCAL_AND_CI
CURRENT_SUBSTEP=S1_06_EXIT_PASS_SPARE_T1
S1_02_D1_STATUS=COMPLETE_COMMITTED
S1_02_D2_STATUS=COMPLETE_COMMITTED
S1_02_D3_STATUS=COMPLETE_SHARED_CONTRACT_LOCAL_AND_CI_PASS
S1_02_D3_LOCAL_EVIDENCE_IDS=EV-20261201-007,EV-20261201-008
S1_02_D3_CI_STATUS=MANAGER_AND_HA_EXACT_BINDING_PASS
S1_02_D3_CI_HEAD=3370116c148cafe7ea844c1670531db00f86af56
S1_02_D3_CI_EVIDENCE_ID=EV-20261201-009
S1_02_PRODUCT_INSTALL_LOCAL_STATUS=PASS
S1_02_PRODUCT_INSTALL_LOCAL_EVIDENCE_ID=EV-20261201-014
S1_02_PRODUCT_INSTALL_CI_STATUS=MANAGER_AND_HA_EXACT_BINDING_PASS
S1_02_PRODUCT_INSTALL_CI_HEAD=9b3abb54aa19ad44a674b9d687d084d10b4d3386
S1_02_PRODUCT_INSTALL_CI_EVIDENCE_ID=EV-20261201-015
S1_02_STOP=RELEASED_TO_S1_03
S1_03_STATUS=COMPLETE_SOURCE_LOCAL_AND_CI
S1_03_D4_EVIDENCE_ID=EV-20261201-016
S1_03_D5_EVIDENCE_ID=EV-20261201-017
S1_03_LOCAL_EVIDENCE_ID=EV-20261201-020
S1_03_CI_STATUS=MANAGER_AND_HA_EXACT_BINDING_PASS
S1_03_CI_HEAD=7f8071bb30ee5a5753f2ff07cebcb2509b686827
S1_03_CI_RUN_IDS=46603214342,46603214359
S1_03_CI_EVIDENCE_ID=EV-20261201-021
S1_03_STOP=RELEASED_TO_S1_04
S1_04_STATUS=COMPLETE_SOURCE_LOCAL_AND_CI
S1_04_DATA_SCOPE_EVIDENCE_ID=EV-20261201-022
S1_04_BACKUP_PRIMITIVE_EVIDENCE_ID=EV-20261201-023
S1_04_DATA_SCOPE_CI_EVIDENCE_ID=EV-20261201-024
S1_04_DATA_SCOPE_CI_HEAD=ffe7c71dc7c089c7ddf54028fae9157f2df386a9
S1_04_BACKUP_LOCAL_EVIDENCE_ID=EV-20261201-026
S1_04_BACKUP_CI_STATUS=MANAGER_AND_HA_EXACT_BINDING_PASS
S1_04_BACKUP_CI_HEAD=76960bed8a1d1bbf7597b108cffa941ca3d931da
S1_04_BACKUP_CI_EVIDENCE_ID=EV-20261201-027
S1_04_BOOT_RECOVERY_LOCAL_EVIDENCE_ID=EV-20261201-028
S1_04_BOOT_RECOVERY_CI_STATUS=MANAGER_AND_HA_EXACT_BINDING_PASS
S1_04_BOOT_RECOVERY_CI_HEAD=4c1067203b68437db5e3180f5f717647ae007b4c
S1_04_BOOT_RECOVERY_CI_EVIDENCE_ID=EV-20261201-029
S1_04_STOP=RELEASED_TO_S1_05
S1_05_STATUS=COMPLETE_SOURCE_LOCAL_AND_CI
S1_05_BROKER_PREPARE_LOCAL_EVIDENCE_ID=EV-20261201-030
S1_05_BROKER_PREPARE_CI_STATUS=MANAGER_AND_HA_EXACT_BINDING_PASS
S1_05_BROKER_PREPARE_CI_HEAD=983583df1d5933c1803f612c2cb7ec2f7ecc63c1
S1_05_BROKER_PREPARE_CI_EVIDENCE_ID=EV-20261201-031
S1_05_BROKER_ACCEPTANCE_LOCAL_EVIDENCE_ID=EV-20261201-032
S1_05_BROKER_ACCEPTANCE_CI_STATUS=MANAGER_AND_HA_EXACT_BINDING_PASS
S1_05_BROKER_ACCEPTANCE_CI_HEAD=98128090b65c8c838cebae25a85bb6ddee713936
S1_05_BROKER_ACCEPTANCE_CI_EVIDENCE_ID=EV-20261201-033
S1_05_BROKER_PREDECESSOR_LOCAL_EVIDENCE_ID=EV-20261201-034
S1_05_BROKER_PREDECESSOR_CI_STATUS=MANAGER_AND_HA_EXACT_BINDING_PASS
S1_05_BROKER_PREDECESSOR_CI_HEAD=faec745e2d587c007030197121d347b652d9db8c
S1_05_BROKER_PREDECESSOR_CI_EVIDENCE_ID=EV-20261201-035
S1_05_BROKER_FORMAL_LOCAL_EVIDENCE_IDS=EV-20261201-036,EV-20261201-037
S1_05_BROKER_FORMAL_CI_STATUS=ISOLATED_RUNTIME_AND_EXACT_PACKAGES_PASS
S1_05_BROKER_FORMAL_CI_HEAD=a581c530810d34c48d016ad385a31782e34c0b8d
S1_05_BROKER_FORMAL_CI_EVIDENCE_ID=EV-20261201-038
S1_05_HA_OFFLINE_AND_PREDECESSOR_LOCAL_EVIDENCE_ID=EV-20261201-039
S1_05_HA_OFFLINE_AND_PREDECESSOR_CI_STATUS=MANAGER_AND_HA_EXACT_BINDING_PASS
S1_05_HA_OFFLINE_AND_PREDECESSOR_CI_HEAD=9e2dd5abb51ec8e2f15a4c833d461f2f73aca26e
S1_05_HA_OFFLINE_AND_PREDECESSOR_CI_EVIDENCE_ID=EV-20261201-040
S1_05_PREVIOUS_SOURCE_EXIT_EVIDENCE_ID=EV-20261201-041
S1_05_PREVIOUS_SOURCE_EXIT_BLOCKERS=BROKER_QUIET_MONITORING_FALLBACK,BROKER_TRANSIENT_HTTP_VERDICT,HA_SELF_TEST_WITH_NATURAL_EVIDENCE
S1_05_MONITORING_ACCEPTANCE_LOCAL_EVIDENCE_ID=EV-20261202-001
S1_05_MONITORING_ACCEPTANCE_CI_STATUS=ISOLATED_RUNTIME_AND_EXACT_PACKAGES_PASS
S1_05_MONITORING_ACCEPTANCE_CI_HEAD=00524d56062bef4f71ba217a29676849913712d9
S1_05_MONITORING_ACCEPTANCE_CI_EVIDENCE_ID=EV-20261202-002
S1_05_PRIOR_SOURCE_EXIT_EVIDENCE_ID=EV-20261202-003
S1_05_BROKER_B4_LOCAL_EVIDENCE_ID=EV-20261202-009
S1_05_BROKER_B4_CI_HEAD=c02ec3d469d33374ad4e3e46ccc2515a0d036c92
S1_05_BROKER_B4_CI_EVIDENCE_ID=EV-20261202-010
S1_05_SOURCE_EXIT_EVIDENCE_ID=EV-20261202-011
S1_05_STOP=RELEASED_TO_S1_06
S1_06_STATUS=COMPLETE_SCOPED_LAB
S1_06_ONE_CLICK_REVIEW_EVIDENCE_ID=EV-20261203-001
S1_06_ENTRY_EVIDENCE_ID=EV-20261202-012
S1_06_HOST_STATUS_LOCAL_EVIDENCE_ID=EV-20261202-015
S1_06_HOST_STATUS_CI_HEAD=0c438ec50e1ea19b0879385ef9a7f08d2185884b
S1_06_HOST_STATUS_CI_EVIDENCE_ID=EV-20261202-016
S1_06_MANAGER_HA_STATUS_LOCAL_EVIDENCE_ID=EV-20261202-017
S1_06_MANAGER_HA_STATUS_CI_HEAD=6cb7cd97e1db0884f2a83ec4f1017979bf6f6ba6
S1_06_MANAGER_HA_STATUS_CI_EVIDENCE_ID=EV-20261202-018
S1_06_ARCHIVED_TERMINAL_LOCAL_EVIDENCE_ID=EV-20261202-019
S1_06_ARCHIVED_TERMINAL_CI_HEAD=1bb67fb722a23b0fb6a603dce07624cd07b3b38c
S1_06_ARCHIVED_TERMINAL_CI_EVIDENCE_ID=EV-20261202-020
S1_06_BOUND_MEDIA_PRESENCE_LOCAL_EVIDENCE_ID=EV-20261202-021
S1_06_BOUND_MEDIA_PRESENCE_CI_HEAD=99dfcc6d30c8d0f0a91a8757f1226b7211367043
S1_06_BOUND_MEDIA_PRESENCE_CI_EVIDENCE_ID=EV-20261202-022
S1_06_SCOPED_RECOVERY_UNMOUNT_LOCAL_EVIDENCE_ID=EV-20261202-023
S1_06_SCOPED_RECOVERY_UNMOUNT_CI_HEAD=cd6746e3744ebc751701d5b09734c0178fef555b
S1_06_SCOPED_RECOVERY_UNMOUNT_CI_EVIDENCE_ID=EV-20261202-025
S1_06_VISIBLE_MOUNTS_LOCAL_EVIDENCE_ID=EV-20261202-026
S1_06_VISIBLE_MOUNTS_CI_HEAD=e0e8e79f7eca43266faca9bc4dfeea52e3f64e91
S1_06_VISIBLE_MOUNTS_CI_EVIDENCE_ID=EV-20261202-027
S1_06_EXECUTOR_MEDIA_LOCK_LOCAL_EVIDENCE_ID=EV-20261202-028
S1_06_EXECUTOR_MEDIA_LOCK_CI_HEAD=7aeb196fdea5f5461e9a2d2a0c180c0616034712
S1_06_EXECUTOR_MEDIA_LOCK_CI_EVIDENCE_ID=EV-20261202-029
S1_06_PRODUCT_MAINTENANCE_LOCAL_EVIDENCE_ID=EV-20261202-030
S1_06_SOFTWARE_EXIT_STOP_EVIDENCE_ID=EV-20261202-031
S1_06_PRODUCT_MAINTENANCE_CI_HEAD=a224592196081de22041bba88ebabb43fc1b409d
S1_06_PRODUCT_MAINTENANCE_CI_EVIDENCE_ID=EV-20261202-032
S1_06_SOFTWARE_EXIT_LOCAL_EVIDENCE_ID=EV-20261202-033
S1_06_SOFTWARE_EXIT_CI_HEAD=b5b9c76726bf80bf71a559ec69ea500c07b9a3bd
S1_06_SOFTWARE_EXIT_CI_EVIDENCE_ID=EV-20261202-034
S1_06_PHYSICAL_STOP_EVIDENCE_ID=EV-20261202-035
S1_06_PHYSICAL_ACCEPTANCE=PASS_SPARE_T1
S1_06_SAFE_EJECT_STOP_EVIDENCE_ID=EV-20261202-024
S1_RESUME_REVIEW_EVIDENCE_IDS=EV-20261202-004,EV-20261202-005,EV-20261202-006,EV-20261202-007,EV-20261202-008
S1_02_D1_D2_CI_EVIDENCE_IDS=EV-20261201-002,EV-20261201-003,EV-20261201-004
CURRENT_TASK_ID=S1-06
NEXT_TASK_ID=S1-07
S1_01_VALIDATED_HEAD=8e6690c5cb55a866925dcc9c0297e7da1d8e9883
S1_01_VALIDATED_TREE=9dc22f2d2f30e53a5175258a4517a8d5a7166eeb
TASK_ALIGNMENT=PASS
MOTA_EXECUTION=STOPPED_HISTORICAL_ONLY
PRODUCT_SOURCE_MUTATION_IN_S1_01=false
T1_ACCESS=false
T1_MUTATION=false
BOARD_ACCESS=false
MERGE=false
RELEASE=false
~~~

产品架构唯一权威为 [T1 Core Stack OTA V1.4.1](N3W_T1_CORE_STACK_OTA_PRODUCT_ARCHITECTURE_V1.4.1_20261130.md)，固定提交 efd9865e34d16a748b079d99735e72054912a9e0。V1.4 是历史版本；本计划文件路径保留 PR #10 的原路径以延续链接，适用架构为 V1.4.1。

V1.4.1 附录中的 SOURCE_BASELINE=f553c174a43f032bed00396e113a0598dc572cc8 仅表示历史 MOTA 文档谱系，不代表可执行产品源码。MOTA 实施停止；S1-02 D3 基于 PR #12 的 d5a13706937c2afdfb9d3fefbe19ff1e88950b46 / tree b176bda5caf4e767afd327f528cb3856a640d6f5 实现，完成源码为 5075008387c19ab52b0dc4b066800e3906ce4666 / tree 58d1501aacc1cf92d692ea47206a4dc3927df779。

固定依据：
- [V1.4.1 架构定稿](https://github.com/chrenguo-stack/HomeAssistant_Anti/blob/efd9865e34d16a748b079d99735e72054912a9e0/docs/development/N3W_T1_CORE_STACK_OTA_PRODUCT_ARCHITECTURE_V1.4.1_20261130.md)
- [三组件现状审计](https://github.com/chrenguo-stack/HomeAssistant_Anti/blob/dacd9adad33a1f150b0caa2816af1e07a204d509/docs/development/N3W_T1_V1_4_1_COMPONENT_IMPLEMENTATION_GAP_AUDIT_20261130.md)
- [独立复核与后续任务计划](https://github.com/chrenguo-stack/HomeAssistant_Anti/blob/1c872e0794f7af65420d79477da090c7af61271c/docs/development/N3W_T1_V1_4_1_COMPONENT_AUDIT_REVIEW_AND_TASK_PLAN_20261130.md)

固定历史证据：
- HA R8/A2：归档 676985216d6b653ff790d9f1109d0bc48ef15bf2；产品源码 8bf8a94c071a0db2f6f9f2c12d2f5100b3dadd85。
- Broker BOTA-09.2：归档 bf98149da1c4d7cf997c87525fb76e7859825b15；产品源码 dc64425087557fa3d6c3d9e099aa6ba9b8fa980b。
- PR #12 是唯一活动实施候选。PR #8/#10/#13/#14 保留为 OPEN/DRAFT 历史或被取代的指针；不因本轮改写历史分支。

## 2. 执行与协作方式

GitHub 是持久工程工作区。源码、测试、阶段计划、状态、失败护栏和交接均以精确 commit/tree/blob 为准；Mac 本地工作区不是纯远端审计、文档修改或 GitHub Actions CI 的前置条件。仅当任务明确依赖本地环境、未归档文件或真实设备时才要求本地操作。

本轮复用 PR #12 的 clean-successor 分支。S1-01 只同步架构、计划、Current State、State Index、handoff 和证据索引，不修改产品源码、产品测试或 CI workflow。S1-02 改码前的历史起点为 a93987d / 7eafb419。D1/D2 已提交并归档，D3 从 d5a1370 / b176bda 继续并完成共用合同。实施分支保留后续交接和归档历史。

常规顺序：fresh rebind → 小范围源码/文档检查 → 有界提交 → 重新读取提交与 diff → GitHub Actions CI → focused review → 归档。每个精确 CI head 最多主动检查三次；仍 pending 时停止轮询并提供链接。PR #12 旧 head 已达到三次检查上限，本计划只沿用 2026-11-30T09:01:27Z 的最后记录，不再次轮询该 SHA。新文档提交产生的新 CI 按仓库规则检查。

CI 绿灯不替代源码审查、实验室验证或实机证据。重要合并、main 写入、T1/实机、凭据、部署和发布仍遵守各自授权边界。不得提交秘密、私人运行地址、原始凭据或私有设备身份材料。

## 3. 范围

### IN_SCOPE
- V1.4.1 唯一 OTA 架构权威与 S1 master plan / Current State / State Index / handoff 绑定。
- 复核 main、HA R8、Broker BOTA-09.2、Manager Generic V2 的源码谱系、构建与打包入口、关键测试和历史证据适用范围。
- 单组件签名准入、旧写入口治理、共享互斥、独立终态、自动恢复、Manager 单组件恢复、HA/Broker 定向补缺。
- 统一产品更新入口与只读状态；适用的安全检查、定向回归、构建与实验室验证。
- 保留已通过且未受改动影响的 HA/Broker 证据，不无条件重跑全部历史测试。

### OUT_OF_SCOPE
- 恢复 MOTA 多组件协调器、联合回滚、跨组件延迟提交、自动批量安装、固定升级顺序或第五个总账本。
- S2 Updater 自更新实现；S3 R9 产品验收；S4 R10 main 合并与发布准备。
- 板端固件修改、生产 T1、真实 USB 格式化、生产凭据操作、生产部署及无关重构。
- 不把 SIGKILL/systemctl reboot 证据描述为真实断电证明。

## 4. 固定谱系核查结论与执行候选绑定

### 4.1 远端固定引用
- main：36f9f344e7b2783cd65bad3add4b08abcd7dff78。
- V1.4.1 架构分支：docs/n3w-t1-ota-v1-4-1-20261130，固定提交 efd9865e34d16a748b079d99735e72054912a9e0。
- 三组件审计分支：review/n3w-t1-v1-4-1-component-audit-20261130，固定提交 dacd9adad33a1f150b0caa2816af1e07a204d509。
- 独立复核分支：review/n3w-t1-v141-audit-followup-plan-20261130，固定提交 1c872e0794f7af65420d79477da090c7af61271c。
- PR #8：V1.4 前版架构，OPEN/DRAFT/未合并，已被 V1.4.1 取代。
- PR #10：原 V1.4 S1 计划，OPEN/DRAFT/未合并；本分支同路径计划已升级为 V1.4.1 适用的 1.1 版。
- PR #12：OPEN/DRAFT/唯一活动实施候选；起始 head a93987d29254470770949f13c435382611190f48，tree 7eafb4196b783b1aed9aae6db2707230f00e4560。
- PR #13：OPEN/DRAFT/旧 V1.4 mini-handoff；EV-20261130-001、EV-20261130-002 已从该分支导入本分支证据索引，新 V1.4.1 S1-01 handoff 取代其续接指针。
- PR #14：OPEN/DRAFT/旧 V1.4 架构复核交接，作为历史记录保留，不作为当前权威。

### 4.2 HA R8 与 Broker BOTA-09.2 的树谱系
- HA R8 产品源码提交 8bf8a94c071a0db2f6f9f2c12d2f5100b3dadd85，tree a931dac178c89bab11d5aed12b53035d2e0dba4e；归档提交 676985216d6b653ff790d9f1109d0bc48ef15bf2，tree 7be2298d67b0c273ad035789fb8b2a1cd0f99814。归档与源码树差异 8 个 blob 路径，其中 2 个非 docs 路径是 R8V13-13 executor 测试和 KF159 PYZ 执行包；归档不能替代产品源码头。
- Broker BOTA-09.2 产品源码提交 dc64425087557fa3d6c3d9e099aa6ba9b8fa980b，tree d0edfce345776dcf28a5a15645790fd9ee5b30d7；归档提交 bf98149da1c4d7cf997c87525fb76e7859825b15，tree 135cc7536c8703c07e7bd23275550f863019d93f。两者树差异为 6 个 docs blob，产品源码一致。
- HA R8 产品源码树到 Broker BOTA-09.2 产品源码树的比较为 63 个 blob 路径差异，其中 37 个非 docs 路径。包括 Broker engine/acceptance/backup/state、Broker systemd drop-ins 与 manifest、BOTA07/08 测试及执行包，以及共享 updater、HA recovery、monitoring/data evidence、host runtime binding 的整合变化。此差异是 Broker 分支承载的实际产品整合，不是 HA R8 原样复制；HA R8 历史证据不能自动证明这些变化。

### 4.3 PR #12 候选树和实际产品源码
- 中间整合候选：commit f4c8baa21a1432b7bd964ed320240edf6e55596a / tree abc6848e38c34901ebd4339e4d2c7d1514b4df91。
- 唯一实施候选 PR #12：commit a93987d29254470770949f13c435382611190f48 / tree 7eafb4196b783b1aed9aae6db2707230f00e4560。与中间候选相比只有 Manager A-to-B 与 HA target-binding 两个 workflow blob 变化；产品 updater 源码未改变。
- PR #12 候选与 Broker BOTA-09.2 产品源码树比较为 31 个 blob 路径差异，其中 10 个非 docs 路径全部属于 main 的治理、安全、证据工具或 CI：PR 模板、Manager/HA 两个 workflow、public-repository-safety workflow、AGENTS、test-evidence gate/recorder/validator 及其测试。未发现产品 updater、Manager runtime、HA recovery、Broker engine、systemd、升级 manifest 或对应产品测试的未分类漂移。
- 关键产品源码 blob 在 Broker 产品树与 PR #12 候选树一致：tools/n3w_t1_core_updater.py、v2.py、v2_common.py、v2_state.py、host.py、broker.py、broker_acceptance.py、broker_backup.py、broker_state.py、ha_recovery_deploy.py、ha_recovery_startup.py；Broker engine 测试和 A2 测试 blob 也一致。
- 因此 PR #12 是可复用的唯一实施分支；S1 实际执行源码起点精确绑定 a93987d / 7eafb419。这仅表示 S1 实施基线，不表示 V1.4.1 产品验收、生产批准或发布。

### 4.4 构建、打包、测试和证据适用范围

**Manager Generic V2**
- 代码入口包括 tools/n3w_t1_core_updater.py、v2.py、v2_common.py、v2_state.py、host.py；KF-144 目标为 infra/n3w-t1/upgrades/manager-1cae18039eee-kf144.json，mutation_profile=IMAGE_ONLY_V1，目标镜像 local/greenhouse-manager:fresh-1cae18039eee，前代 local/greenhouse-manager:fresh-44e7d7472714，目标 tar SHA256 bbce0ee5c399b2fbc315dcf34affb6391f54864144faba4f9efb983b160c8734。
- KF-144 精确上游来源为 chrenguo-stack/HomeAssistant run 45173188918、artifact 14818431290、digest 06baebb16e78f2d919e87cf4fd8bfadae43a59b78970151262fc4ef2d6edc4d4，名称 n3w-t1-fresh-exact-arm64-1cae18039eeedb7f6dea2e3e352df26dd488a30e；本轮只读确认该 artifact 存在且未过期。
- KF-144 compatibility review canonical SHA256 5046d2e180db6a0c620cfc91a58577d80a9fac2199b7155ff20015ca61caae03；声明 database_migration_required=false、config_migration_required=false、peer/persistent schema compatible、rollback compatible。目标和兼容材料仍须在 S1-02/后续验证中按实际影响复核。
- Manager A-to-B workflow 的 KF-144 job 从精确上游工件构建 Manager-only package 和 t1-core-updater.pyz；模块清单及 PYZ 包含共享 V2、portable identity 和 Broker engine/acceptance/backup/state 四个模块，不打包 HA/Broker 镜像，不包含秘密，不访问 T1。该 workflow 另有旧 exact-manager-slice job，使用 manager-5b32 manifest、run 41826182757、artifact 13319777217；它与 KF-144 的 run/artifact 45173188918/14818431290 不可混淆。
- Manager A-to-B source job 执行 updater 模块 py_compile，并运行 legacy/A2、HA USB R1/R2、动态容量、current authority、fresh bootstrap 测试；pre-u1-v2-simulation 单独运行 tests/tools/test_n3w_t1_core_updater_u1_pre_u1_simulation.py。HA R8 的 35 passed 来自 host/greenhouse-manager/tests/runtime/test_t1_ota_manager.py 和 test_t1_ota_ipc.py，验证 Manager/HA 控制面与 IPC，不是 Generic V2 Manager 自身完整升级闭环。
- PR #12 旧 head 的 Manager A-to-B package workflow 最后记录仍 pending；KF-144 package/target-binding CI 不能宣称已终验。S1-02 首个相关源码提交必须在新 head 触发并关闭该 workflow。EV-20261130-002 中两个失败 package artifacts 禁止复用。

**Home Assistant**
- target manifest infra/n3w-t1/upgrades/homeassistant-2026.10.4.json 绑定 image local/n3w-homeassistant:2026.10.4-5881590f、archive SHA256 eba1da958fc9c759c30d1cb34445c364e895bcd8d5e6c0d8392ab6849ece9973、upstream run 41976542377、artifact 13391983948、digest df95749cec1e48796d2cf3241d19739601fe7be78c48638284d10eec786e4fd2；本轮只读确认工件存在且未过期。
- target-binding workflow 验证精确 artifact identity、target/compatibility/portable image binding、Docker image-ID release semantics，构建 ha-recovery.pyz 并归档安装 manifest；受影响测试包括 HA target-binding 测试和 CI contract test。旧 PR #12 head 的 HA target-binding workflow 仍 pending，不能宣称 package 终验通过。
- HA R8/A2 历史证据：在固定 R8 archive 上 HA updater 408 passed/1 skipped；Manager/HA 控制面 35 passed；recovery PYZ SHA256 a9339b217b72d537d5895cc90c06fe0a8fe6f40476abf790ae5e174cbe1c8e15。这些结果只适用于对应固定源码与 R8 场景。

**Broker**
- 产品入口为 tools/n3w_t1_core_updater_broker*.py；关键测试为 tests/tools/test_n3w_t1_core_updater_broker*.py。
- BOTA-09.2 固定源码 dc64425087557fa3d6c3d9e099aa6ba9b8fa980b 的回归为 471 passed、2 skipped、1 deselected，9 unittest passed；PYZ SHA256 b314e96c91742e3524ed5fe322722bab0014ef0fdbbc691fb1287c81ecd42733，manifest SHA256 5617fdc1cf4a9ee7d14968b07a82a0a86da8dce686e16398e2120407d5d99801。
- 证据范围为备用 T1 的 scoped lab acceptance CLOSED_PASS_SCOPED_LAB；远端 Broker GitHub workflow 仍为 DEFERRED_NOT_PASS，不能提升为生产发布验收。

### 4.5 PR #12 CI 与证据债务
- PR #13 handoff 记录的旧精确 head a93987d29254470770949f13c435382611190f48：23 success、4 pending、4 skipped、0 failure；最后观察时间 2026-11-30T09:01:27Z。三次轮询上限已到，不再轮询该 SHA。
- 旧 head 的 S1 相关 pending 为 Manager A-to-B package workflow 和 HA 2026.10.4 target-binding workflow；C-07 node retirement 与 M2 node-auth board lab pending 不属于 S1 OTA 产品验证。
- EV-20261130-001 记录上游 artifact API 曾查询错误仓库；EV-20261130-002 记录 Manager PYZ 初始漏打包四个 Broker 模块。后续 workflow 已修正上游仓库和模块闭包；旧失败 package artifacts 不得复用。
- 相关旧失败/最后观察 run：Manager artifact lookup 46379413037、HA target binding 46379413219、Manager package import closure 46380063125；旧 head 最后观察 Manager 46380756644、HA 46380757135。不得对旧 SHA 重新轮询。

### 4.5.1 S1-01 新验证 head 的 CI 终态
验证 head 为 commit 8e6690c5cb55a866925dcc9c0297e7da1d8e9883 / tree 9dc22f2d2f30e53a5175258a4517a8d5a7166eeb。该 head 相对 a93987d 只含文档/证据索引修复，产品源码未变。S1 相关新 CI 终态如下：
- Manager A-to-B run 46459920379：PASS；source job 290 passed；exact-manager-slice PASS；KF-144 successor package PASS；pre-U1 V2 simulation 1 passed。
- KF-144 Manager package artifact 15398266883，digest SHA256 162480dae2ebc5a80655b8fb8ecab0bea0fd0e38393bac852b5dbdd2acc51d05；target image ID sha256:9547078268e5f2550b46583abbd87d9f0a6bbaa727a0af2c19379ca906954867；target tar SHA256 bbce0ee5c399b2fbc315dcf34affb6391f54864144faba4f9efb983b160c8734；updater PYZ SHA256 a13f115ee086a943083e009315a84c22f529dbbb62f905e7c116b536c82dfb9a。该包经过上传、重新下载、ZIP 完整性、PYZ 摘要与 --help 执行验证。
- 独立旧 exact-manager-slice package artifact 15397414486，digest SHA256 0e3e5c292266a19fef128207ef3fec2b9e3613fed0515f5f46d8e31ca28b7277；它绑定 manager-5b32 旧目标，不得与 KF-144 新目标包混淆。
- HA target-binding run 46459920621：PASS；精确上游 artifact 13391983948 / digest df95749cec1e48796d2cf3241d19739601fe7be78c48638284d10eec786e4fd2；目标 archive SHA256 eba1da958fc9c759c30d1cb34445c364e895bcd8d5e6c0d8392ab6849ece9973、835309535 bytes；签名分发冻结 HA archive 测试 1 passed；HA recovery artifact 15398131129，digest SHA256 4d03156fa1a38d60181334d0e2a54a82d850b08c4c68b85062a709678a4ae382。
- HA exact artifact CI run 46459920563：PASS。
- Current Authority run 46459920443：PASS；一致性报告 PASS，回归测试 15 passed，accepted live authority contract PASS。
- Public repository safety run 46459920556：PASS；Fast source/exact closure run 46459920425：PASS；T1 deployment gate run 46459920517：PASS。
- 两次文档索引回归已记录并修复：EV-20261130-003（遗漏 historical clean reference）和 EV-20261130-004（未保留精确大小写的 Live upgrade accepted 测试替换标记）；最终验证记录为 EV-20261130-005。
- 这些新 head 包验证只证明现有 a939 产品源码基线的构建/打包/入口和 CI 合同；不代表 V1.4.1 功能验收或生产发布。S1-02 首个相关源码变更仍须重新触发 Manager A-to-B 与 HA target-binding。

本轮文档提交的 CI 证明文档、安全、Current Authority 与候选构建包检查通过；不替代 S1-02 源码改造后的新 head package CI。

### 4.6 MOTA
MOTA 实施保持 STOPPED_HISTORICAL_ONLY。f553c174a43f032bed00396e113a0598dc572cc8 相对 Broker archive 的 blob 树差异只有四份 MOTA 设计与计划文档，非 docs 源码差异为零；未发现可执行协调器。保留历史提交和文档，不恢复实现、不合并、不删除、不重写。

## 5. 完整任务链

~~~text
TASK_CHAIN=
S1-01 归档与源谱系绑定
→ S1-02 单组件签名准入和旧写入口收敛
→ S1-03 全局互斥、独立终态与启动保护
→ S1-04 Manager 单组件恢复补缺
→ S1-05 HA/Broker 定向契约补缺
→ S1-06 统一产品入口与只读状态
→ S1-07 精确候选与实验室回归
→ S1-08 阶段验收与证据归档
INITIAL_TASK=S1-01
TASK_CHAIN_MUTATION_ALLOWED=false
~~~

### S1-01 — 归档与源谱系绑定

~~~text
TASK_ID=S1-01
TASK_STATUS=COMPLETE_BASELINE_CONVERGENCE_ONLY
GOAL=建立 V1.4.1 唯一权威、活动 master plan 与可执行精确源码基线
PRECONDITIONS=V1.4.1 架构、三组件审计、独立复核及 HA/Broker 固定历史证据已重新绑定
ACTIONS=同步 V1.4.1 架构、S1 主计划、Current State、State Index 和 handoff；核对 main/HA R8/Broker/MOTA 文件树；复核 PR #12 候选与构建打包入口、关键测试及证据范围；导入 PR #13 的结构化 CI 根因记录；明确唯一实施分支和执行源码 commit/tree
EXIT_CRITERIA=唯一实施分支与 V1.4.1 架构/计划/状态/交接一致；执行源码 commit/tree 精确绑定；HA/Broker/Manager 源码差异和证据范围已分类；无未分类产品源码漂移；适用文档/安全/当前权威检查通过；旧产品 CI pending 被准确记录且不冒充 PASS；MOTA 明确停止
EVIDENCE=固定 refs、Git tree/blob 比较、PR #12、PR #13、EV-20261130-001～005、文档/安全/Current Authority CI、Manager/HA package CI、候选 commit/tree、差异和适用范围记录
NEXT_TASK=S1-02
STOP_BOUNDARY=本任务不修改产品源码/测试/workflow；不合并 main/PR #7/#8/#10；不访问 T1/板卡；产品 package pending 不得被描述为通过
~~~

### S1-02 — 单组件签名准入和旧写入口收敛

~~~text
TASK_ID=S1-02
TASK_STATUS=COMPLETE_SOURCE_LOCAL_AND_CI
CURRENT_SUBSTEP=EXIT_COMPLETE
GOAL=所有产品写入口都只能执行一个经签名及批准组合验证的组件目标
PRECONDITIONS=S1-01 完成；D1/D2 精确 CI 已归档；计划、状态、索引和 PR 对齐后从 d5a13706937c2afdfb9d3fefbe19ff1e88950b46 / tree b176bda5caf4e767afd327f528cb3856a640d6f5 实施 D3
ACTIONS=复用现有签名发布、组合身份、ComponentTarget 与 HA 专用限制；PREPARE/INSTALL 双重本地重核；约束旧 Generic V2/legacy 直接 apply 旁路；核验包和部署入口可达性；首个相关源码提交重新触发 Manager A-to-B 与 HA target-binding CI
INSTALL_RECHECK=INSTALL 时重新验证本地缓存的签名索引/发布包、组件与组合身份、当前前代及 peer 身份、兼容性、执行器版本、授权、恢复材料和容量；全部必要可信材料本地存在且重核通过时允许离线安装，不额外要求联网刷新索引；缺失/过期/不匹配时必须在停服前拒绝
EXIT_CRITERIA=三种单组件正例通过；零差异、合同单独变化、多组件变化、错组合/错工件/不可信签名/同名冲突均在停服前拒绝；离线 INSTALL 重核通过；无旧产品写入口旁路；两个相关 package workflow 在新源码 head 上真实通过
EVIDENCE=EV-20261201-002（D1/D2 最终 CI）；EV-20261201-003、EV-20261201-004（中间失败）；EV-20261201-007、EV-20261201-008（D3 合同与本地重核）；EV-20261201-009（D3 精确 PR head CI）；EV-20261201-010～014（产品入口接入与本地验证）；EV-20261201-015（精确 package CI 与出口验收）
NEXT_TASK=S1-03
STOP_BOUNDARY=不得放宽 V1.4.1 兼容策略或允许多组件；不得复用 EV-20261130-002 所记录的失败 package artifact
~~~

D3 共用合同与宿主重核 API 已提交。详见 [单组件签名发布合同](N3W_T1_OTA_V1_4_1_S1_02_SIGNED_RELEASE_CONTRACT.md)。Manager、Broker、HA 产品入口接入源码为 bf590cb1d54bbcaa45862de82c8f9b49267d9c5b，tree 6259c66b190b78bfb638b3b38dbb4c6e5f63108d。三条离线路径和停服前拒绝已通过本地模拟，9b3abb54aa19ad44a674b9d687d084d10b4d3386 的 Manager A-to-B 和 HA target-binding 通过。S1-02 源级出口完成，按指令进入 S1-03。

### S1-03 — 全局互斥、独立终态与启动保护

~~~text
TASK_ID=S1-03
TASK_STATUS=COMPLETE_SOURCE_LOCAL_AND_CI
D4_EVIDENCE=EV-20261201-016
D5_EVIDENCE=EV-20261201-017
LOCAL_EVIDENCE=EV-20261201-020
CI_EVIDENCE=EV-20261201-021
CI_STATUS=MANAGER_AND_HA_EXACT_BINDING_PASS
GOAL=复用各组件账本与共享锁，保证事务互斥、独立提交和恢复
PRECONDITIONS=S1-02 入口合同成立
ACTIONS=统一活动事务判定和锁内认领；修复 legacy prepare_new 检查；保护已提交终态；禁止常规已提交事务回滚；复用 HA 活进程许可思想补 Broker 启动许可；保留 U3 容量特例及 BOTA-09.2 启动路径
COMMITTED_PROTECTION=一旦事务进入 COMMITTED，后续进程退出、状态查询失败或 UI 断连均不得把它降级为可回滚；恢复只能安全收尾，不得回滚已提交组件
CROSS_COMPONENT_ISOLATION=A 成功提交后 B 失败，只允许 B 回滚到 B 的前代；必须保留 A 已提交版本及 A 成功后产生的新数据，禁止回滚 A 或恢复 A 的旧数据快照
EXIT_CRITERIA=并发/重复请求仅一笔活动；损坏未知记录 fail-closed；COMMITTED 不可回滚；A 成功/B 失败保留 A 版本和新数据；SIGKILL 残留许可不能启动错误身份；不新增第五账本
EVIDENCE=锁/账本/并发/终态保护/双组件顺序失败/进程许可/旧记录兼容定向测试
NEXT_TASK=S1-04
STOP_BOUNDARY=不清除未知账本或重置生产状态；不恢复 MOTA 联合事务
~~~

### S1-04 — Manager 单组件恢复补缺

~~~text
TASK_ID=S1-04
TASK_STATUS=COMPLETE_SOURCE_LOCAL_AND_CI
DATA_SCOPE_EVIDENCE=EV-20261201-022,EV-20261201-024
BACKUP_PRIMITIVE_EVIDENCE=EV-20261201-023
BACKUP_LOCAL_EVIDENCE=EV-20261201-026
BACKUP_CI_STATUS=MANAGER_AND_HA_EXACT_BINDING_PASS
BACKUP_CI_EVIDENCE=EV-20261201-027
BOOT_RECOVERY_LOCAL_EVIDENCE=EV-20261201-028
BOOT_RECOVERY_CI_STATUS=MANAGER_AND_HA_EXACT_BINDING_PASS
BOOT_RECOVERY_CI_EVIDENCE=EV-20261201-029
GOAL=Manager 本机更新失败后可自动恢复到本笔前健康状态
PRECONDITIONS=S1-03 共享事务合同稳定
ACTIONS=复用 Generic V2 与 A1/adapter；核实真实数据写入者、挂载、数据库伴随文件和容量；建立最小静止备份/恢复点及持久恢复责任；复用幂等启动恢复分派；补齐旧版恢复后的持续健康证据重核
CONTINUOUS_PREDECESSOR_CHECK=恢复旧版后如业务证据暂不可用，保持恢复待验证状态并按周期继续取证；跨进程重启继续，不设累计总次数/固定时间上限；等待期间不得重复停服、目录切换、恢复数据或重放授权；证据恢复并证明前代健康后才写入终态
EXIT_CRITERIA=正常更新、目标失败、数据变更回滚、容量不足及关键中断恢复均有确定性实验室证据；不恢复未更新组件身份；旧版健康补验持续到证据可用；未恢复不报告最终 FAILURE
EVIDENCE=Manager/Generic V2、数据静止与伴随文件、启动恢复、跨重启持续补验、隔离 Linux/Docker 测试
NEXT_TASK=S1-05
STOP_BOUNDARY=不得引入强制 USB 或平行恢复平台
~~~

### S1-05 — HA/Broker 定向契约补缺

~~~text
TASK_ID=S1-05
TASK_STATUS=COMPLETE_SOURCE_LOCAL_AND_CI
BROKER_PREPARE_LOCAL_EVIDENCE=EV-20261201-030
BROKER_PREPARE_CI_STATUS=MANAGER_AND_HA_EXACT_BINDING_PASS
BROKER_PREPARE_CI_EVIDENCE=EV-20261201-031
BROKER_ACCEPTANCE_LOCAL_EVIDENCE=EV-20261201-032
BROKER_ACCEPTANCE_CI_STATUS=MANAGER_AND_HA_EXACT_BINDING_PASS
BROKER_ACCEPTANCE_CI_EVIDENCE=EV-20261201-033
BROKER_PREDECESSOR_LOCAL_EVIDENCE=EV-20261201-034
BROKER_PREDECESSOR_CI_STATUS=MANAGER_AND_HA_EXACT_BINDING_PASS
BROKER_PREDECESSOR_CI_EVIDENCE=EV-20261201-035
BROKER_FORMAL_LOCAL_EVIDENCE=EV-20261201-036,EV-20261201-037
BROKER_FORMAL_CI_STATUS=ISOLATED_RUNTIME_AND_EXACT_PACKAGES_PASS
BROKER_FORMAL_CI_EVIDENCE=EV-20261201-038
HA_OFFLINE_AND_PREDECESSOR_LOCAL_EVIDENCE=EV-20261201-039
HA_OFFLINE_AND_PREDECESSOR_CI_STATUS=MANAGER_AND_HA_EXACT_BINDING_PASS
HA_OFFLINE_AND_PREDECESSOR_CI_EVIDENCE=EV-20261201-040
PRIOR_SOURCE_EXIT_REVIEW=PASS
SOURCE_EXIT_EVIDENCE=EV-20261202-003
RESUME_REVIEW_FINDING_EVIDENCE=EV-20261202-008
BROKER_B4_LOCAL_EVIDENCE=EV-20261202-009
BROKER_B4_CI_EVIDENCE=EV-20261202-010
BROKER_B4_EXIT_REVIEW=PASS
BROKER_B4_EXIT_EVIDENCE=EV-20261202-011
PREVIOUS_SOURCE_EXIT_EVIDENCE=EV-20261201-041
PREVIOUS_SOURCE_EXIT_BLOCKERS=BROKER_QUIET_MONITORING_FALLBACK,BROKER_TRANSIENT_HTTP_VERDICT,HA_SELF_TEST_WITH_NATURAL_EVIDENCE
MONITORING_ACCEPTANCE_LOCAL_EVIDENCE=EV-20261202-001
MONITORING_ACCEPTANCE_CI_STATUS=ISOLATED_RUNTIME_AND_EXACT_PACKAGES_PASS
MONITORING_ACCEPTANCE_CI_EVIDENCE=EV-20261202-002
STOP=RELEASED_TO_S1_06
GOAL=保留独立引擎，只修复 V1.4.1 下的真实差距
PRECONDITIONS=S1-03/04 稳定
ACTIONS=保留 HA USB、签名、恢复、pre-R9 自然证据和无 sidecar 修复；修复 Broker 准备拒绝与安装失败语义、持久三值验收、完整组合重核、启动许可及用户数据保护；补齐 HA INSTALL 离线重核和旧版恢复持续补验；按实际影响补回归
BROKER_PREPARE_SEMANTICS=准备阶段拒绝必须明确标为 PREPARE_REJECTED，不得伪装成安装失败/ROLLED_BACK，不创建已接受安装事务、不停正式服务、不消费安装授权；只有 INSTALL 已被接受后发生的执行故障才进入安装失败与恢复路径
THREE_VALUE_ACCEPTANCE=区分 PASS、PROVEN_FAIL、EVIDENCE_UNAVAILABLE；证据暂不可用不等于失败，也不允许无限期伪装为成功
PROBE_NON_INTERFERENCE=优先使用自然正式收数消息作为健康证据；必要探针必须使用隔离身份/通道，不得与正式采集 client_id 冲突、驱逐正式连接、写入 retained 状态或污染 HA Recorder/历史曲线
CONTINUOUS_RECOVERY=旧版恢复后继续进行周期性健康补验；跨进程重启持续；等待期间不重复停服/恢复/目录切换/授权消费；不设置固定累计次数或刚性时限
OFFLINE_INSTALL=INSTALL 重新验证本地可信材料及组件/前代/peer/执行器/授权/恢复点/容量；材料齐全且通过时允许离线开始；材料缺失或不匹配时停服前拒绝
EXIT_CRITERIA=单组件更新/回滚符合 V1.4.1；Broker prepare reject 与 accepted-install failure 可区分；PASS/PROVEN_FAIL/EVIDENCE_UNAVAILABLE 语义闭合；探针不干扰正式收数；HA/Broker 离线 INSTALL 重核通过；旧版恢复持续补验；不撤销此前已提交事务；历史 BOTA-09.2/HA R8 证据仅按其范围继承
EVIDENCE=受影响 HA/Broker 测试、精确包绑定、探针非干扰测试、跨重启持续补验和历史回归
NEXT_TASK=S1-06
STOP_BOUNDARY=真实 USB、重启、断电、部署需要单独授权
~~~

续接复核的 Broker B4 前代身份阻塞 EV-20261202-008 已经修复。在持久化回滚终态前校验精确前代和同伴身份。源码、精确 CI 和出口复核证据为 EV-20261202-009、EV-20261202-010、EV-20261202-011。S1-05 出口通过，可进入 S1-06。[修复和复核](../test-evidence/t1-ota-v1.4-s1/20261202-S1-05-broker-b4-recovery.md)

### S1-06 — 统一产品入口与只读状态

~~~text
TASK_ID=S1-06
TASK_STATUS=COMPLETE_SCOPED_LAB
CURRENT_SUBSTEP=EXIT_PASS_SPARE_T1
THREE_COMPONENT_REVIEW=PASS
THREE_COMPONENT_REVIEW_EVIDENCE=EV-20261203-075,EV-20261203-076
HA_BOUND_USB_EJECT=PASS_SPARE_T1
HA_BOUND_USB_EJECT_EVIDENCE=EV-20261203-077,EV-20261204-001,EV-20261204-002
TRUSTED_HTTPS_DISTRIBUTION=PASS_SPARE_T1
TRUSTED_HTTPS_DISTRIBUTION_EVIDENCE=EV-20261204-009,EV-20261204-012,EV-20261204-013
ENTRY_EVIDENCE=EV-20261202-012
HOST_READ_ONLY_STATUS_EVIDENCE=EV-20261202-015,EV-20261202-016
MANAGER_HA_READ_ONLY_STATUS_EVIDENCE=EV-20261202-017,EV-20261202-018
ARCHIVED_TERMINAL_STATUS_EVIDENCE=EV-20261202-019,EV-20261202-020
BOUND_MEDIA_PRESENCE_EVIDENCE=EV-20261202-021,EV-20261202-022
SCOPED_RECOVERY_UNMOUNT_EVIDENCE=EV-20261202-023,EV-20261202-025
VISIBLE_MOUNTS_EVIDENCE=EV-20261202-026,EV-20261202-027
EXECUTOR_MEDIA_LOCK_EVIDENCE=EV-20261202-028,EV-20261202-029
PRODUCT_MAINTENANCE_EVIDENCE=EV-20261202-030,EV-20261202-032
SOFTWARE_EXIT_HISTORICAL_STOP_EVIDENCE=EV-20261202-031
SOFTWARE_EXIT_EVIDENCE=EV-20261202-033,EV-20261202-034
PHYSICAL_STOP_EVIDENCE=EV-20261202-035
SAFE_EJECT_STOP_EVIDENCE=EV-20261202-024
GOAL=一个入口选择单组件并点击一次升级，宿主自动执行，显示准确状态
PRECONDITIONS=S1-02～05 执行器稳定
ACTIONS=复用现有 Manager/host IPC/HA update；增加组件选择、检查、准备、安装、只读状态；保持权限边界和旧 HA schema；重复请求不重复安装；前端失联不影响恢复
EXIT_CRITERIA=一次只选一项；只读状态无副作用；不同组件终态不混淆；USB/维护停机/恢复状态准确显示；状态查询不推进事务或制造业务证据；可信候选自动获取并准备，用户一次确认后宿主完成整笔升级与必要恢复
EVIDENCE=IPC、Manager、前端和宿主隔离测试
NEXT_TASK=S1-07
STOP_BOUNDARY=不新增第二套 OTA 平台或特权控制器
~~~

S1-05 出口归档后已进入 S1-06。已复核现有入口权限、HA 旧 schema、重复请求、USB、维护停机与宿主恢复，63 项控制面和 38 项宿主恢复测试通过。统一产品能力待按本节实现。[进场基线](../test-evidence/t1-ota-v1.4-s1/20261202-S1-06-entry-baseline.md)

宿主统一只读状态已接入现有 HA Unix IPC 和本机恢复包命令。本地回归和精确 CI 通过。[只读状态合同](N3W_T1_OTA_V1_4_1_S1_06_READ_ONLY_STATUS_CONTRACT.md) · [验证](../test-evidence/t1-ota-v1.4-s1/20261202-S1-06-host-read-only-status.md)

Manager 已读取宿主状态，并通过现有 HA Update 属性发布带 UTC 采样时间的三组件状态。本地回归和适用 CI 通过。[验证](../test-evidence/t1-ota-v1.4-s1/20261202-S1-06-manager-ha-read-only-status.md)

宿主、Manager 和 HA Update 已能读取三组件可验证的归档终态，原 /1 协议继续可用。当前账本、运行版本、恢复责任和介质状态独立呈现。[验证](../test-evidence/t1-ota-v1.4-s1/20261202-S1-06-archived-terminal-status.md)

宿主、Manager 和 HA Update 已能区分 HA 账本绑定和设备清单观测，旧协议继续可用。观察到绑定介质或业务终态时，可拔盘状态继续要求独立卸载证据。[验证](../test-evidence/t1-ota-v1.4-s1/20261202-S1-06-bound-media-presence.md)

恢复进程的临时只读挂载已在事务锁内确认身份及卸载。整盘可拔证据停在外部挂载归属、跨命名空间卸载及无后续使用者的证明，状态继续显示 EJECT_NOT_VERIFIED。统一组件入口留在 S1-06。[通过范围与停止证据](../test-evidence/t1-ota-v1.4-s1/20261202-S1-06-scoped-recovery-unmount.md)

状态 /4 已能报告绑定盘及清单中的子设备在宿主可见进程命名空间中是否出现匹配挂载。未观察到挂载仍保留 EJECT_NOT_VERIFIED，整盘可拔停止证据 EV-20261202-024 继续适用。[验证](../test-evidence/t1-ota-v1.4-s1/20261202-S1-06-bound-media-visible-mounts.md)

HA 安装预检、容量重测和验收重试已在访问介质前取得事务锁并重核账本。外部挂载与介质使用者仍需独立证据，整盘可拔停止证据 EV-20261202-024 继续适用。[验证](../test-evidence/t1-ota-v1.4-s1/20261202-S1-06-ha-executor-media-lock.md)

恢复包已提供三组件共用的宿主维护命令，HA 已具备系统更新只读状态卡。该次归档记录了普通用户端的 Manager/Broker 受限操作与整盘拔除的两项软件缺口。[通过范围及停止证据](../test-evidence/t1-ota-v1.4-s1/20261202-S1-06-product-maintenance-entry.md)

原分步控制和整盘拔除凭据两项缺口已完成隔离及 CI 验证。普通用户可在 HA 中对宿主批准的 Manager 或 Broker 候选分步推进单组件更新，原有宿主定时器继续负责执行和恢复。整盘独占、刷盘、USB 移除并复核设备消失后，宿主才保存绑定凭据并允许前端显示可拔。当时按分步操作口径归档软件出口，停止于实机验收前，S1-07 尚未进入。[软件出口与停止证据](../test-evidence/t1-ota-v1.4-s1/20261202-S1-06-software-exit.md)

按用户明确的一次点击验收口径重新打开 S1-06 软件出口。先补齐可信候选自动获取和准备，以及一次确认触发整笔升级。`EV-20261203-001` 已定位两处缺口。入口修复及隔离闭环通过后，对照 V1.3 已验收框架和 V1.4.1 合同，整体复核三组件 OTA 及 S1-01 至 S1-06 的复用、必要适配和证据。整体复核通过并归档后才安排获准的实机验收。[新会话交接](N3W_T1_OTA_V1_4_1_S1_06_ONE_CLICK_NEW_CHAT_HANDOFF_20261203.md)

#### 2026-12-03 收口执行顺序

按操作员指示，先推进三组件整体复核与 HA 绑定 USB 安全拔除实机验收。可信 HTTPS 渠道自动分发暂挂起，恢复时沿用真实可信来源、宿主自动获取与准备的原验收条件。S1-06 保持进行中，S1-07 等待阶段出口。Manager 和 Broker 在备用 T1 上的一键提交已归档，修复后 Broker 复测及原测试公钥恢复见 `EV-20261203-073` 和 `EV-20261203-074`。[一键实机证据](../test-evidence/t1-ota-v1.4-s1/20261203-S1-06-one-click-entry.md)

2026-12-04 完成三组件源码复核及适用 CI 核对。备用 T1 的 HA 绑定 USB 在宿主确认安全弹出后，HA 页面显示「USB 可安全拔除」，操作员确认实际拔下。实际可信 HTTPS 自动获取、准备和一键升级链路继续挂起。S1-06 整体留在原出口，S1-07 未启动。[复核与实机验收](../test-evidence/t1-ota-v1.4-s1/20261203-S1-06-three-component-and-usb-review.md)

2026-12-04 随后恢复可信 HTTPS 验收。备用 T1 在序号 `5` 渠道验证正确及错误签名，原生定时器自动下载、验签并准备 Manager `fresh-051ee767a901`。HA 一次「升级」使该事务到达 `COMMITTED_HEALTHY`，HA 与 Broker 的运行镜像身份与前代一致。结合已归档的三组件源码、只读状态、本地一键与 USB 验收，S1-06 备用 T1 出口通过。S1-07 为下一任务，尚未启动。 [真实 HTTPS 与一键终态](../test-evidence/t1-ota-v1.4-s1/20261204-S1-06-manager-https-channel-verification.md)

### S1-07 — 精确候选与实验室回归

~~~text
TASK_ID=S1-07
TASK_STATUS=NOT_STARTED
GOAL=绑定源码、运行包、测试和支持迁移范围
PRECONDITIONS=S1-02～06 完成
ACTIONS=独立源码复核、安全扫描、包入口检查；精确构建 PYZ/镜像/单元；实验室覆盖三组件独立更新/回滚、中断、A 成功 B 失败、数据保护、离线 INSTALL、Broker 准备拒绝/安装失败、探针非干扰、旧版恢复持续补验和兼容性；归档 CI 与证据
EXIT_CRITERIA=适用 CI/测试/构建真实通过；已知故障护栏无退化；未执行/跳过/待实机明确标记发布阻断；COMMITTED 事务不可回滚；A 成功后 B 失败不丢失 A 版本和新数据
EVIDENCE=source/tree、artifact SHA、manifest、CI、测试索引、跨组件隔离与恢复证据
NEXT_TASK=S1-08
STOP_BOUNDARY=CI pending 最多检查三次；无实机授权不伪造物理 PASS
~~~

### S1-08 — 阶段验收与证据归档

~~~text
TASK_ID=S1-08
TASK_STATUS=NOT_STARTED
GOAL=S1 独立闭环并为 S2 提供精确输入
PRECONDITIONS=S1-07 候选与验证闭环
ACTIONS=复核 V1.4.1 合同、差距处置、三组件独立终态/恢复、迁移兼容和证据边界；更新 Current State/Index/KF/测试索引；整理 S2 接口但不实施自更新
EXIT_CRITERIA=无未解决源级阻断；未授权/缺环境的物理和发布债务显式阻断；无关键知识仅存聊天；下一阶段只指向 S2
EVIDENCE=S1 closure、精确候选、测试/构建/CI/证据索引
NEXT_TASK=S2
STOP_BOUNDARY=不提前执行 S2、S3/R9 或 S4/R10
~~~

## 5.1 V1.4.1 独立复核验收补充（保留原 S1-01～S1-08 编号）

| 条件 | 归属任务 | 必须证明的结果 |
|---|---|---|
| Broker 准备拒绝与安装失败分离 | S1-05 | PREPARE_REJECTED 不等于 ROLLED_BACK；准备拒绝不停止服务、不消费 INSTALL 授权；接受 INSTALL 后的故障才进入恢复事务 |
| 旧版恢复后的持续补验 | S1-04、S1-05、S1-07 | 证据不可用时保持待验证；跨进程重启继续周期取证；无累计总次数和固定超时；等待时不重复停服、恢复或重放授权；证据恢复并证明前代健康后再终态化 |
| 探针不干扰正式收数 | S1-05、S1-07 | 自然正式消息优先；探针身份隔离；不驱逐正式 client、不写 retained、不污染 HA Recorder/历史曲线 |
| 离线 INSTALL 重核 | S1-02、S1-05 | INSTALL 时重新验证本地签名材料、目标身份、前代/peer、兼容性、执行器、授权、恢复点和容量；材料本地齐全且通过时允许离线安装；不通过时停服前拒绝 |
| 已提交事务保护 | S1-03、S1-07 | COMMITTED 不得回滚；进程退出、状态读取失败或 UI 断连不得降级为可回滚 |
| A 成功后 B 失败 | S1-03、S1-07 | 只回滚 B；保留 A 已提交版本和 A 成功后产生的新数据，不恢复 A 的旧快照 |

## 6. 阶段退出条件

- 所有产品写入口均执行一次单组件批准迁移；PREPARE 与 INSTALL 均重新核验本地可信材料。
- 全局互斥覆盖现有组件账本；独立终态和自动恢复无跨事务撤销；COMMITTED 事务不可回滚。
- A 成功后 B 失败只回滚 B，保留 A 的版本和新数据。
- Manager、Broker、HA 适用独立更新/回滚/中断和兼容回归闭合；Broker prepare rejection 与 accepted-install failure 分离。
- 旧版恢复后的健康补验跨进程重启持续进行，不设置累计总次数或刚性超时；等待期间不重复执行破坏性恢复动作。
- 探针不干扰正式收数；离线 INSTALL 本地重核完整；三值验收不把证据缺失当作成功或失败。
- 统一入口、只读状态、数据保护和 HA USB 合同符合 V1.4.1。
- 适用安全扫描、源码复核、实验室验证和证据归档真实完成；CI pending/skip/deselect 不能冒充 PASS。
- 未授权/未执行的实机和发布路径显式列为阻断，不冒充 PASS。
- 关键知识均归档；下一阶段只指向 S2。

S1 源码/实验室闭环与生产发布就绪分开。源级安全、自动恢复或必要实验室验证未闭合时，不得将 S1 标记 CLOSED.

## 7. 任务链变更记录

| Revision | Commit | Change | Reason | Current State synchronized |
|---|---|---|---|---|
| 1.0 | 661f8051e6caf4aa7c8604a1a8e67b7e89c87308 | 建立正式活动任务链；取消本地仓库作为前置条件；以 GitHub 远端固定 refs 为证据 | 统一 GitHub 协作与 CI 流程，不把本地副本状态误当产品权威 | yes |
| 1.1 | S1-01 首轮文档归档 | 升级至 V1.4.1；固定唯一执行源码 commit/tree；分类 HA/Broker/Manager 源码与证据；写回六项独立复核验收条件 | V1.4.1 架构定稿及三组件差异复核完成 | yes；后续 CI 证据见 1.2 |
| 1.2 | 2026-12-01 S1-01 归档收敛 | 修正 §7/§8 旧状态；区分 HA exact-artifact skipped 与 exact-binding PASS；补充最终归档 CI 证据；将 PR #14 标记为历史交接；同步 Current State、State Index、上下文及 handoff | 最终复核发现状态残留与 CI job 归因不准确；产品源码未变 | yes |
| 1.3 | 2026-12-01 S1-02 D3 恢复 | 归档 D1/D2 CI，绑定 D3 源码及状态 | D1/D2 已提交，D3 待执行 | yes |
| 1.4 | 2026-12-01 S1-02 D3 提交 | 绑定三组件签名合同、本地重核和测试 | D3 合同完成，S1-02 出口待验收 | yes |
| 1.5 | 2026-12-01 S1-02 产品入口接入 | 绑定三组件 INSTALL、旧写入口回归与出口证据 | 本地与精确 package CI 通过 | yes |
| 1.6 | 2026-12-01 S1-03 启动 | S1-02 完成后进入 S1-03，记录 D4 本地验证 | 继续 D5 与事务协调 | yes |
| 1.7 | 2026-12-01 S1-03 本地验证 | 绑定 D5 和四账本共享事务验证 | 等待精确 CI | yes |
| 1.8 | 2026-12-01 S1-03 出口 | 归档精确 CI 并完成 S1-03 | S1-04 等待下一步指令 | yes |
| 1.9 | 2026-12-01 S1-04 启动 | 绑定 Manager 挂载与写入者校验 | 继续静止备份和动态容量 | yes |
| 1.10 | 2026-12-01 S1-04 数据范围验证 | 归档精确 CI 和静止加密备份原语试验 | 继续备份接入和容量检查 | yes |
| 1.11 | 2026-12-01 S1-04 静止备份本地验证 | 归档动态容量检查、独立恢复和启动许可 | 等待精确 CI | yes |
| 1.12 | 2026-12-01 S1-04 静止备份精确 CI | 归档 Manager 与 HA 精确包结果 | 继续开机接管与旧版补验 | yes |
| 1.13 | 2026-12-01 S1-04 接管与补验 | 开机、定时接管及旧版持续补验通过本地回归 | 等待精确包 CI | yes |
| 1.14 | 2026-12-01 S1-04 出口 | 归档开机接管和持续补验的精确包 CI | S1-05 等下一步指令 | yes |
| 1.15 | 2026-12-01 S1-05 启动 | 归档 Broker 准备拒绝与安装失败的独立语义 | 等待精确包 CI | yes |
| 1.16 | 2026-12-01 S1-05 准备拒绝精确 CI | 绑定 Manager、HA 精确包回归 | 继续三值验收及组合重核 | yes |
| 1.17 | 2026-12-01 S1-05 Broker 验收与重核 | 归档持久三值验收和离线组合重核本地回归 | 等待精确包 CI | yes |
| 1.18 | 2026-12-01 S1-05 Broker 验收精确 CI | 绑定 Manager、HA 精确包回归 | Broker 前代持续补验 | yes |
| 1.19 | 2026-12-01 S1-05 Broker 前代补验 | 归档跨进程与模拟开机的补验回归 | 等待精确包 CI | yes |
| 1.20 | 2026-12-01 S1-05 Broker 前代补验精确 CI | 绑定 Manager、HA 精确包回归 | 正式消息链路与探针非干扰 | yes |
| 1.21 | 2026-12-01 S1-05 正式 MQTT 和探针 | 归档源码回归和本地隔离阻塞 | 等待隔离运行与精确包 CI | yes |
| 1.22 | 2026-12-01 S1-05 正式 MQTT 隔离 CI | 归档自然链路、探针非干扰和精确包结果 | HA 离线重核与持续补验 | yes |
| 1.23 | 2026-12-01 S1-05 HA 离线重核与补验 | 归档源码和跨进程恢复回归 | 等待精确包 CI | yes |
| 1.24 | 2026-12-01 S1-05 HA 精确包 CI | 绑定 HA 离线 INSTALL 与跨进程健康补验 | S1-05 源码级出口复核 | yes |
| 1.25 | 2026-12-01 S1-05 源码级出口复核 | 归档静默取证、启动期证据和自然优先三处差异 | S1-05 内修补后复核 | yes |
| 1.26 | 2026-12-02 S1-05 三处验收修复 | 归档本地回归 | 等待精确包与隔离 MQTT CI | yes |
| 1.27 | 2026-12-02 S1-05 出口重新复核 | 归档正式 MQTT、精确包与复核证据 | S1-06 等待下一步指令 | yes |
| 1.28 | 2026-12-02 续接复核 | 归档 S1-01～S1-04 通过及 Broker B4 前代身份阻塞 | 保持 S1-05，S1-06 未开始 | yes |
| 1.29 | 2026-12-02 Broker B4 修复复核 | 归档精确前代确认、精确 CI 和复核 | S1-05 出口通过，可进入 S1-06 | yes |
| 1.30 | 2026-12-02 S1-06 进场 | 归档现有入口和只读状态基线 | S1-06 进行中，S1-07 未开始 | yes |
| 1.31 | 2026-12-02 S1-06 宿主只读状态 | 绑定三组件状态投影、IPC、恢复包及 CI | S1-06 继续 | yes |
| 1.32 | 2026-12-02 S1-06 Manager 与 HA Update 只读状态 | 绑定套接字消费、保留属性与 CI | S1-06 继续 | yes |
| 1.33 | 2026-12-02 S1-06 历史终态回读 | 绑定状态协议 /2、只读归档和 CI | S1-06 继续 | yes |
| 1.34 | 2026-12-02 S1-06 绑定介质在位 | 绑定状态协议 /3、缓存观测和 CI | S1-06 继续 | yes |
| 1.35 | 2026-12-02 S1-06 恢复临时卸载复核 | 绑定通过范围与整盘可拔证据缺口 | 停在安全卸载证据 | yes |
| 1.36 | 2026-12-02 S1-06 绑定盘可见挂载 | 绑定状态协议 /4 与跨命名空间模拟 | 停在安全卸载证据 | yes |
| 1.37 | 2026-12-02 S1-06 OTA 介质访问加锁 | 绑定安装预检、容量重测与验收重试 | 停在安全卸载证据 | yes |
| 1.38 | 2026-12-02 S1-06 统一宿主维护入口 | 绑定三组件路由、只读状态卡及软件停止证据 | 停在 S1-06 软件出口 | yes |
| 1.39 | 2026-12-02 S1-06 软件出口 | 绑定普通用户双组件操作、整盘拔除凭据与精确 CI | 停在实机前 | yes |
| 1.40 | 2026-12-03 S1-06 一次点击复核 | 按用户确认的产品口径补齐自动分发与一次点击 | 保持 S1-06，停在软件闭环前 | yes |
| 1.41 | 2026-12-03 新会话交接 | 明确复用 V1.3 框架和实机前整体复核 | 入口修复 → 整体复核 → 实机验证 | yes |
| 1.42 | 2026-12-03 S1-06 收口顺序 | 先复核三组件并验收绑定 USB 拔除，可信渠道自动分发暂挂起 | 操作员调整本步执行顺序，退出条件继续适用 | yes |
| 1.43 | 2026-12-04 S1-06 两项验收 | 归档三组件复核和 HA 绑定 USB 实机验收 | 可信 HTTPS 自动分发继续挂起，等待 S1-06 出口 | yes |
| 1.44 | 2026-12-04 S1-06 可信 HTTPS 实机出口 | 归档真实签名、自动准备及 HA 一键健康提交 | 备用 T1 的 S1-06 出口通过，可进入 S1-07 | yes |

## 8. Current State / Handoff 绑定

Current State、State Index 和本计划使用相同 V1.4.1 架构提交、S1 计划 blob、唯一实施分支、执行源码 commit/tree、历史证据范围和新 head CI 结果。handoff 指向同一分支与本计划；恢复会话时先重新读取 PR #12 最新 head，不把文档归档提交误作产品源码提交。

~~~text
MASTER_TASK_DOCUMENT=docs/development/N3W_T1_SINGLE_COMPONENT_OTA_V1_4_S1_STAGE_EXECUTION_PLAN_20261130.md
MASTER_TASK_DOCUMENT_SHA=SEE_CURRENT_STATE_EXACT_BLOB_BINDING
ARCHITECTURE_HEAD=efd9865e34d16a748b079d99735e72054912a9e0
IMPLEMENTATION_BRANCH=integrate/n3w-t1-ota-v1-4-s1-clean-successor-20261130
IMPLEMENTATION_PR=12
IMPLEMENTATION_BRANCH_HEAD=FRESH_REBIND_REQUIRED
ACTIVE_EXECUTION_SOURCE_HEAD=0a70f10298f5ed333744d45dabfc0615bba74db7
ACTIVE_EXECUTION_SOURCE_TREE=0274ea33cf795a7b8201430d09003ca50d3c42ea
S1_01_VALIDATED_SOURCE_HEAD=8e6690c5cb55a866925dcc9c0297e7da1d8e9883
S1_01_VALIDATED_SOURCE_TREE=9dc22f2d2f30e53a5175258a4517a8d5a7166eeb
S1_01_ARCHIVE_VERIFICATION_BASE_HEAD=b0a2c17ea914053f30ef87ae5e75a49f0a4be997
S1_01_ARCHIVE_VERIFICATION_BASE_TREE=92e5467f99b3dc3b77605cdafbf09567d6f0562f
S1_01_CI_STATUS=ALL_S1_RELEVANT_PASS_ON_8E6690C5
S1_01_ARCHIVE_CI_STATUS=ALL_S1_RELEVANT_PASS_WITH_HA_EXACT_BINDING
S1_01_ARCHIVE_CI_RUN_IDS=46536225842,46536226257,46536225908,46536226090,46536226045,46536225986,46536226265,46536669980
S1_01_HA_EXACT_ARTIFACT_JOB=SKIPPED_NOT_PASS_RUN_46536225908
S1_01_HA_EXACT_BINDING_JOB=PASS_RUN_46536226257
S1_01_EVIDENCE_ID=EV-20261201-001
CURRENT_TASK_ID=S1-06
NEXT_TASK_ID=S1-07
TASK_CHAIN_STATUS=ALIGNED
S1_01_STATUS=COMPLETE_BASELINE_CONVERGENCE_ONLY
S1_02_STATUS=COMPLETE_SOURCE_LOCAL_AND_CI
CURRENT_SUBSTEP=S1_06_EXIT_PASS_SPARE_T1
S1_02_D1_STATUS=COMPLETE_COMMITTED
S1_02_D2_STATUS=COMPLETE_COMMITTED
S1_02_D3_STATUS=COMPLETE_SHARED_CONTRACT_LOCAL_AND_CI_PASS
S1_02_D3_LOCAL_EVIDENCE_IDS=EV-20261201-007,EV-20261201-008
S1_02_D3_CI_STATUS=MANAGER_AND_HA_EXACT_BINDING_PASS
S1_02_D3_CI_HEAD=3370116c148cafe7ea844c1670531db00f86af56
S1_02_D3_CI_EVIDENCE_ID=EV-20261201-009
S1_02_PRODUCT_INSTALL_LOCAL_STATUS=PASS
S1_02_PRODUCT_INSTALL_LOCAL_EVIDENCE_ID=EV-20261201-014
S1_02_PRODUCT_INSTALL_CI_STATUS=MANAGER_AND_HA_EXACT_BINDING_PASS
S1_02_PRODUCT_INSTALL_CI_HEAD=9b3abb54aa19ad44a674b9d687d084d10b4d3386
S1_02_PRODUCT_INSTALL_CI_EVIDENCE_ID=EV-20261201-015
S1_02_STOP=RELEASED_TO_S1_03
S1_03_STATUS=COMPLETE_SOURCE_LOCAL_AND_CI
S1_03_D4_EVIDENCE_ID=EV-20261201-016
S1_03_D5_EVIDENCE_ID=EV-20261201-017
S1_03_LOCAL_EVIDENCE_ID=EV-20261201-020
S1_03_CI_STATUS=MANAGER_AND_HA_EXACT_BINDING_PASS
S1_03_CI_HEAD=7f8071bb30ee5a5753f2ff07cebcb2509b686827
S1_03_CI_RUN_IDS=46603214342,46603214359
S1_03_CI_EVIDENCE_ID=EV-20261201-021
S1_03_STOP=RELEASED_TO_S1_04
S1_04_STATUS=COMPLETE_SOURCE_LOCAL_AND_CI
S1_04_DATA_SCOPE_EVIDENCE_ID=EV-20261201-022
S1_04_BACKUP_PRIMITIVE_EVIDENCE_ID=EV-20261201-023
S1_04_DATA_SCOPE_CI_EVIDENCE_ID=EV-20261201-024
S1_04_DATA_SCOPE_CI_HEAD=ffe7c71dc7c089c7ddf54028fae9157f2df386a9
S1_04_BACKUP_LOCAL_EVIDENCE_ID=EV-20261201-026
S1_04_BACKUP_CI_STATUS=MANAGER_AND_HA_EXACT_BINDING_PASS
S1_04_BACKUP_CI_HEAD=76960bed8a1d1bbf7597b108cffa941ca3d931da
S1_04_BACKUP_CI_EVIDENCE_ID=EV-20261201-027
S1_04_BOOT_RECOVERY_LOCAL_EVIDENCE_ID=EV-20261201-028
S1_04_BOOT_RECOVERY_CI_STATUS=MANAGER_AND_HA_EXACT_BINDING_PASS
S1_04_BOOT_RECOVERY_CI_HEAD=4c1067203b68437db5e3180f5f717647ae007b4c
S1_04_BOOT_RECOVERY_CI_EVIDENCE_ID=EV-20261201-029
S1_04_STOP=RELEASED_TO_S1_05
S1_05_STATUS=COMPLETE_SOURCE_LOCAL_AND_CI
S1_05_BROKER_PREPARE_LOCAL_EVIDENCE_ID=EV-20261201-030
S1_05_BROKER_PREPARE_CI_STATUS=MANAGER_AND_HA_EXACT_BINDING_PASS
S1_05_BROKER_PREPARE_CI_HEAD=983583df1d5933c1803f612c2cb7ec2f7ecc63c1
S1_05_BROKER_PREPARE_CI_EVIDENCE_ID=EV-20261201-031
S1_05_BROKER_ACCEPTANCE_LOCAL_EVIDENCE_ID=EV-20261201-032
S1_05_BROKER_ACCEPTANCE_CI_STATUS=MANAGER_AND_HA_EXACT_BINDING_PASS
S1_05_BROKER_ACCEPTANCE_CI_HEAD=98128090b65c8c838cebae25a85bb6ddee713936
S1_05_BROKER_ACCEPTANCE_CI_EVIDENCE_ID=EV-20261201-033
S1_05_BROKER_PREDECESSOR_LOCAL_EVIDENCE_ID=EV-20261201-034
S1_05_BROKER_PREDECESSOR_CI_STATUS=MANAGER_AND_HA_EXACT_BINDING_PASS
S1_05_BROKER_PREDECESSOR_CI_HEAD=faec745e2d587c007030197121d347b652d9db8c
S1_05_BROKER_PREDECESSOR_CI_EVIDENCE_ID=EV-20261201-035
S1_05_BROKER_FORMAL_LOCAL_EVIDENCE_IDS=EV-20261201-036,EV-20261201-037
S1_05_BROKER_FORMAL_CI_STATUS=ISOLATED_RUNTIME_AND_EXACT_PACKAGES_PASS
S1_05_BROKER_FORMAL_CI_HEAD=a581c530810d34c48d016ad385a31782e34c0b8d
S1_05_BROKER_FORMAL_CI_EVIDENCE_ID=EV-20261201-038
S1_05_HA_OFFLINE_AND_PREDECESSOR_LOCAL_EVIDENCE_ID=EV-20261201-039
S1_05_HA_OFFLINE_AND_PREDECESSOR_CI_STATUS=MANAGER_AND_HA_EXACT_BINDING_PASS
S1_05_HA_OFFLINE_AND_PREDECESSOR_CI_HEAD=9e2dd5abb51ec8e2f15a4c833d461f2f73aca26e
S1_05_HA_OFFLINE_AND_PREDECESSOR_CI_EVIDENCE_ID=EV-20261201-040
S1_05_PREVIOUS_SOURCE_EXIT_EVIDENCE_ID=EV-20261201-041
S1_05_PREVIOUS_SOURCE_EXIT_BLOCKERS=BROKER_QUIET_MONITORING_FALLBACK,BROKER_TRANSIENT_HTTP_VERDICT,HA_SELF_TEST_WITH_NATURAL_EVIDENCE
S1_05_MONITORING_ACCEPTANCE_LOCAL_EVIDENCE_ID=EV-20261202-001
S1_05_MONITORING_ACCEPTANCE_CI_STATUS=ISOLATED_RUNTIME_AND_EXACT_PACKAGES_PASS
S1_05_MONITORING_ACCEPTANCE_CI_HEAD=00524d56062bef4f71ba217a29676849913712d9
S1_05_MONITORING_ACCEPTANCE_CI_EVIDENCE_ID=EV-20261202-002
S1_05_PRIOR_SOURCE_EXIT_EVIDENCE_ID=EV-20261202-003
S1_05_BROKER_B4_LOCAL_EVIDENCE_ID=EV-20261202-009
S1_05_BROKER_B4_CI_HEAD=c02ec3d469d33374ad4e3e46ccc2515a0d036c92
S1_05_BROKER_B4_CI_EVIDENCE_ID=EV-20261202-010
S1_05_SOURCE_EXIT_EVIDENCE_ID=EV-20261202-011
S1_05_STOP=RELEASED_TO_S1_06
S1_06_STATUS=COMPLETE_SCOPED_LAB
S1_06_ONE_CLICK_REVIEW_EVIDENCE_ID=EV-20261203-001
S1_06_ENTRY_EVIDENCE_ID=EV-20261202-012
S1_06_HOST_STATUS_LOCAL_EVIDENCE_ID=EV-20261202-015
S1_06_HOST_STATUS_CI_HEAD=0c438ec50e1ea19b0879385ef9a7f08d2185884b
S1_06_HOST_STATUS_CI_EVIDENCE_ID=EV-20261202-016
S1_06_MANAGER_HA_STATUS_LOCAL_EVIDENCE_ID=EV-20261202-017
S1_06_MANAGER_HA_STATUS_CI_HEAD=6cb7cd97e1db0884f2a83ec4f1017979bf6f6ba6
S1_06_MANAGER_HA_STATUS_CI_EVIDENCE_ID=EV-20261202-018
S1_06_ARCHIVED_TERMINAL_LOCAL_EVIDENCE_ID=EV-20261202-019
S1_06_ARCHIVED_TERMINAL_CI_HEAD=1bb67fb722a23b0fb6a603dce07624cd07b3b38c
S1_06_ARCHIVED_TERMINAL_CI_EVIDENCE_ID=EV-20261202-020
S1_06_BOUND_MEDIA_PRESENCE_LOCAL_EVIDENCE_ID=EV-20261202-021
S1_06_BOUND_MEDIA_PRESENCE_CI_HEAD=99dfcc6d30c8d0f0a91a8757f1226b7211367043
S1_06_BOUND_MEDIA_PRESENCE_CI_EVIDENCE_ID=EV-20261202-022
S1_06_SCOPED_RECOVERY_UNMOUNT_LOCAL_EVIDENCE_ID=EV-20261202-023
S1_06_SCOPED_RECOVERY_UNMOUNT_CI_HEAD=cd6746e3744ebc751701d5b09734c0178fef555b
S1_06_SCOPED_RECOVERY_UNMOUNT_CI_EVIDENCE_ID=EV-20261202-025
S1_06_VISIBLE_MOUNTS_LOCAL_EVIDENCE_ID=EV-20261202-026
S1_06_VISIBLE_MOUNTS_CI_HEAD=e0e8e79f7eca43266faca9bc4dfeea52e3f64e91
S1_06_VISIBLE_MOUNTS_CI_EVIDENCE_ID=EV-20261202-027
S1_06_EXECUTOR_MEDIA_LOCK_LOCAL_EVIDENCE_ID=EV-20261202-028
S1_06_EXECUTOR_MEDIA_LOCK_CI_HEAD=7aeb196fdea5f5461e9a2d2a0c180c0616034712
S1_06_EXECUTOR_MEDIA_LOCK_CI_EVIDENCE_ID=EV-20261202-029
S1_06_PRODUCT_MAINTENANCE_LOCAL_EVIDENCE_ID=EV-20261202-030
S1_06_SOFTWARE_EXIT_STOP_EVIDENCE_ID=EV-20261202-031
S1_06_PRODUCT_MAINTENANCE_CI_HEAD=a224592196081de22041bba88ebabb43fc1b409d
S1_06_PRODUCT_MAINTENANCE_CI_EVIDENCE_ID=EV-20261202-032
S1_06_SOFTWARE_EXIT_LOCAL_EVIDENCE_ID=EV-20261202-033
S1_06_SOFTWARE_EXIT_CI_HEAD=b5b9c76726bf80bf71a559ec69ea500c07b9a3bd
S1_06_SOFTWARE_EXIT_CI_EVIDENCE_ID=EV-20261202-034
S1_06_PHYSICAL_STOP_EVIDENCE_ID=EV-20261202-035
S1_06_PHYSICAL_ACCEPTANCE=PASS_SPARE_T1
S1_06_SAFE_EJECT_STOP_EVIDENCE_ID=EV-20261202-024
S1_RESUME_REVIEW_EVIDENCE_IDS=EV-20261202-004,EV-20261202-005,EV-20261202-006,EV-20261202-007,EV-20261202-008
S1_02_D1_D2_CI_EVIDENCE_IDS=EV-20261201-002,EV-20261201-003,EV-20261201-004
PR14_STATUS=SUPERSEDED_HISTORICAL_ONLY_OPEN_DRAFT
PR14_SUPERSEDED_BY=PR12_V1_4_1_S1
PR14_MERGE_AUTHORIZATION=NOT_GRANTED
MOTA_EXECUTION=STOPPED_HISTORICAL_ONLY
ARCHITECTURE_MERGED_TO_MAIN=false
PR8_MERGE_AUTHORIZATION=NOT_GRANTED
T1_ACCESS=false
T1_MUTATION=false
BOARD_ACCESS=false
PRODUCT_SOURCE_MUTATION=true
MERGE=false
RELEASE=false
~~~

### S1-06 Broker 启动许可设计约束与后续源码整合

备用 T1 的定向实机验收发现，Broker 单元与应用单元顺序消费同一张一次性许可时，Broker 会先用掉这张许可，导致 Manager 和 Home Assistant 的联合启动被 `ExecCondition` 拒绝。后续产品源码应按独立启动、独立验收的 systemd 单元划分许可。当前设计为两张，由恢复程序发放并绑定事务、阶段、镜像与启动角色。一张仅供 Broker 消费，另一张仅供当前联合启动的 Manager 和 Home Assistant 消费。只有将这两个应用拆成独立启动和独立恢复的单元时，再分别定义应用侧许可。操作员批准仍绑定同一次 Broker OTA。恢复时，如果旧 Broker 与数据绑定已通过核对且 Broker 正常运行，只补发应用启动许可，应用启动后再据实完成回退验证。

修复已在 [Broker 启动许可评审分支](https://github.com/chrenguo-stack/HomeAssistant_Anti/tree/review/n3w-t1-ota-broker-activation-gate-20261203) 完成隔离验证。纳入 PR #12 产品源码前，在备用 T1 分别验证旧版回退收尾和修复后目标端的一键升级，并运行整合后精确提交的 CI。安装器须以实际前代 PYZ 的方法集合完成预检，覆盖前代、替换及新版启动之间的过渡。实机证据见 [S1-06 Broker 回退记录](../test-evidence/t1-ota-v1.4-s1/20261203-S1-06-one-click-entry.md)。

已完成旧版回退收尾的实机验证。备用 T1 安装 R2 后，本轮 Broker 事务进入 `B10B_ROLLED_BACK`，三个运行身份、HA HTTP 和 MQTT 认证恢复到验收前的组合，见 `EV-20261203-059`。目标端的修复版 Broker 一键验收、产品源码整合和对应提交的 CI 仍待完成。

新对话使用 [Broker 复测与整合 CI 交接](N3W_T1_OTA_V1_4_1_S1_06_BROKER_RETEST_NEW_CHAT_HANDOFF_20261203.md)。
