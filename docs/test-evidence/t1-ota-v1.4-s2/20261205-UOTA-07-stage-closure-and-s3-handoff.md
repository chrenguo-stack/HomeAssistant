# UOTA-07 · S2 收口与 S3 交接

2026-12-05（新加坡时间）。S2 按 v1.2 计划完成限定范围验收。冻结候选 `0.2.0` 已在备用 T1 完成独立签名试运行，实际 IPC 和已安装水位均与候选匹配。受控失败和中断恢复通过精确断网回归。实机故障和生产发布的适用限制随交接保留。 [S2 执行计划](../../development/N3W_T1_UPDATER_SIGNED_SELF_UPDATE_S2_STAGE_EXECUTION_PLAN_20261204.md) · [UOTA-06 现场验收](20261205-UOTA-06-spare-signed-trial-accepted.md)

## 工件绑定

| 项目 | 源码与构建 | 精确工件与用途 |
| --- | --- | --- |
| 现场 R2 | `0a70f10298f5ed333744d45dabfc0615bba74db7`，按原版本构建器重建 | PYZ `5be82d4e9868fbcfc7ef63c991c06152c43ae6e227b4ce9dc036d25f3e756c28`。首次迁移原件与恢复目标。实机 12 个配套文件均匹配。 |
| 兼容前代 `0.1.0` | `b56285dc6229dc8a8e21b10326e2c68db9e85e04`，迁移构建器调用普通恢复构建器 | Actions `15907502860` 内的 `bridge.zip` 为 `f67895ae80b4b8eaf79cc2d8f3d55d42a3062c0598ad44cb2085b6c43ab8b55c`，PYZ `4ee7ae91f7d08012d9f164e7982da1403d57354e8b40b5da2b87f6553e628c4c`。首次迁移的实装目标及试运行独立回退目标。 |
| 首次迁移执行器 | 同一 `b56285dc6229dc8a8e21b10326e2c68db9e85e04`，使用 `experiments/n3w_t1_updater/build_migration.py` 生成确定性包 | Actions `15907502860`，执行器 PYZ `77d2a55556f080685d4df24f0f0adce044474be39577c90b2ae88df16de6c697`，迁移 ZIP `c4f6ee067c7b16d0fbb8c092ece2c545364e9d24283dee0b39478c7874967b12`。执行独立底座安装、R2 保全、前代接管与首次迁移恢复。 |
| 独立底座 | `80e45af247bf260c2bd54e51acb7689a93d7bdeb`，恢复构建器的 `--updater-bootstrap` 单独构建 | Actions `15860198124` 内的 `bootstrap.zip` 为 `83a469085a263adbba3f178932e3ade4fbafd26609f7b9ccf8aabb77fee9a9c2`，固定入口 PYZ `5be405c104cd1c72aaf21ab788666ceec77b10eca15fbe29d8776bb2e8b09e26`。由首次迁移单独安装，持有固定入口和独立恢复 service/timer。 |
| 冻结候选 `0.2.0` | 同一 `80e45af247bf260c2bd54e51acb7689a93d7bdeb`，tree `10c01f2a890de26def8cee35bc26430c8458384d`，普通恢复构建器 | Actions `15860198124`，内层 `recovery.zip` 为 `a68b2f6a572b8287a07318e18fb69a3633ed70e66528c40bc5d6975aa2820f1b`，PYZ `3f3d275d7e2839fe29d06ce4b69603d2a60339ad0768fce4357cb32d3db8fa05`。沿用 UOTA-05 原始封存。 |

收口复算下载的 GitHub 原始 ZIP，在精确迁移源提交上使用独立读取器核对内层工件、12 个配套文件和实验验签。复算的绑定 JSON 与独立 Runner 证据一致，16 条场景终态均通过。备用机实际试运行回执的候选、已装水位、签名清单、一笔授权和开机身份均通过交叉核对。 [候选构建与验签](20261205-UOTA-05-exact-candidate-review.md) · [修复构建与独立 Runner](20261205-UOTA-06-migration-probe-startup-repair.md)

## 验收范围

| 判据 | 证据与结果 |
| --- | --- |
| 正常迁移与签名试运行 | `EV-20261205-033` 实机首次迁移提交，固定入口、桥接槽位和 R2 原件回读匹配。`EV-20261205-036` 实机坏签名拒绝、正常签名试运行提交、实际 IPC 和业务基线回读匹配。两笔一次性授权分别消费。 |
| 安装、包成员与密钥边界 | `EV-20261205-008`、`EV-20261205-031` 和 `EV-20261205-035` 证明独立底座单独安装、普通 ZIP 保持 13 个载荷加清单、与业务共用公钥和无效业务信任策略会被拒绝。 |
| 首次迁移中断恢复 | `EV-20261205-030`、`EV-20261205-031` 覆盖备份、认领、槽位、固定入口、IPC 接管、恢复单元、回退途中、目录同步失败和重试。隔离环境中可核对 R2 原件、旧 IPC 与服务回归；未通过预检时保留原状。 |
| 试运行中断与独立回退 | 同一断网矩阵覆盖候选不能启动、认领后中断和试运行中断。独立入口恢复及验证 `0.1.0`，保留候选水位和一次性认领。R2 原件另行保全。旧账本、终态持久化及回执验证沿用 `EV-20261205-003` 和精确候选回归。 |
| 三组件与版本能力 | `EV-20261205-004` 至 `EV-20261205-009` 覆盖精确 HA 业务合同、替代冻结 Manager Pre-U1 切片、Broker 和三服务隔离 MQTT 回归。原 Manager 上游工件缺失保留 `KF-165`。现场只验证了 Updater 维护前后业务基线匹配。 |

签名交付声明六项能力 `HA_IMAGE_UPGRADE_V1`、`MANAGER_RECOVERY_GUARD_V2`、`MANAGER_TARGET_ACCEPTANCE_V1`、`SINGLE_COMPONENT_RELEASE_V1`、`STACK_RELEASE_V1`、`STACK_ROLLBACK_V1`。Updater 独立版本为 `0.2.0`，候选内 checker 版本为 `0.1.0`。业务发布继续核对其自身清单的最低支持版本、能力、实际前代和单组件变更约束。业务包要求更高版本时，先在空闲状态独立升级 Updater，再重新检查和准备业务包。在途修复适用专项签名、审核和恢复流程。 [固定签名字段与支持的 schema](20261205-UOTA-06-spare-first-migration-accepted.md#冻结候选签名输入) · [V1.4.1 §7](../../development/N3W_T1_CORE_STACK_OTA_PRODUCT_ARCHITECTURE_V1.4.1_20261130.md#7-checker-与-updater-自更新)

## S3 输入及发布边界

- 下一任务为 `R9-01`，从普通用户 UI 和只读本地状态入口的缺口审计接手。以本表的冻结 Updater 和已归档 S1 组件为输入，后续在 `R9-03` 冻结统一候选。当前接手点停在 R9 前。
- 备用机已接受版本水位为 `0.2.0`。同版候选及已消费授权禁止重放。实机强制失败回退、真实重启和断电仍为发布阻断，需单独批准及另行绑定可执行的演练输入。三个组件的现场用户产品流程按 R9 独立验收。
- 备用机现场签名仅用于本次试运行。签名清单、签名及公钥已按原始字节补归档并通过独立复验。 [原件复验 EV-20261205-038](20261205-UOTA-06-spare-field-signature-verification.md)正式 Updater 签名和发布、生产部署及正式合并仍各受其授权与证据约束。精确源码仍指向冻结提交，现场证据保存在执行分支，集成分支保留交接点。

[S3 R9 任务顺序](../../development/N3W_T1_CORE_STACK_OTA_V1_3_POST_BROKER_ROADMAP_AND_NEW_CHAT_HANDOFF_20261128.md#4-下游阶段概览供全局对齐不提前展开实现)

`TEST_EVIDENCE_IDS=EV-20261205-036,EV-20261205-037`
