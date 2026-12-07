# N3-W T1 OTA V1.4.1 · S1 任务链整体复核

2026-12-04（新加坡时间）。S1-01 至 S1-07 已按各自范围完成。S1-08 上次等待的 ARM64 精确 CI 已通过。逐项复核后，现有证据足以提交源码与实验室阶段的收口记录。正式标记收口前，需对齐 Current State、State Index 和最终工件索引。本轮归档复核证据，阶段坐标仍为 S1-08。

## 权威与候选

- V1.4.1 架构 commit `efd9865e34d16a748b079d99735e72054912a9e0`，blob `88d1443ca95384d5277a8491c5c7d81af6e94e34`。主计划 v1.44，blob `fb565e7626a59b7e51f361fdd79d04eed58eae89`，任务链仍为 S1-01 → S1-02 → S1-03 → S1-04 → S1-05 → S1-06 → S1-07 → S1-08，下一阶段指向 S2。 [V1.4.1 架构](https://github.com/chrenguo-stack/HomeAssistant_Anti/blob/efd9865e34d16a748b079d99735e72054912a9e0/docs/development/N3W_T1_CORE_STACK_OTA_PRODUCT_ARCHITECTURE_V1.4.1_20261130.md) · [固定主计划](https://github.com/chrenguo-stack/HomeAssistant_Anti/blob/985ee365a493e3f06e02cf159384fb187469f9f6/docs/development/N3W_T1_SINGLE_COMPONENT_OTA_V1_4_S1_STAGE_EXECUTION_PLAN_20261130.md#5-完整任务链)
- PR #12 为开放草稿。PR head 与远端实施分支同为 `a8fb3516e555db58ec5069eae4cac3ad481461e3`，tree `ed02b7e41c34b71d94b53659dcb932226d1bed42`。PR API base 与本地复算合并基点均为 `36f9f344e7b2783cd65bad3add4b08abcd7dff78`。远端 main `92e90cb2a71e30a7d429538009fce5984a324c4c` 相对基点只有 `AGENTS.md` 和开发拆分规则变更。生产权威 manifest blob 为 `07ceb3b352f21d925127caa71304cc3b29827fdb`。 [PR #12](https://github.com/chrenguo-stack/HomeAssistant_Anti/pull/12) · [base 与 main 差异](https://github.com/chrenguo-stack/HomeAssistant_Anti/compare/36f9f344e7b2783cd65bad3add4b08abcd7dff78...92e90cb2a71e30a7d429538009fce5984a324c4c)
- 原 S1-07 候选 `051ee767a901` 是当前候选的祖先。两者之间的九个变更路径为四个宿主运行模块和五个测试文件。镜像构建目录、部署配置、迁移清单及 workflow 无差异。新候选的恢复包、工件和 CI 均使用自己的精确绑定。最后一步 `36e44d85cee0 → a8fb3516e555` 只改冻结 Pre-U1 测试。 [源码差异](https://github.com/chrenguo-stack/HomeAssistant_Anti/compare/051ee767a901b52131386470ed8d5fa96a82d2f7...a8fb3516e555db58ec5069eae4cac3ad481461e3)

## 逐项复核

| 任务 | 验收范围与观察结果 | 主要证据 |
| --- | --- | --- |
| S1-01 归档与源谱系 | 来源、唯一实施分支、当前生产权威和历史 HA/Broker 证据已绑定。MOTA 保持历史停止。基线 CI 明确区分 HA exact-binding 通过与单列 exact-artifact 跳过。 | `EV-20261130-005`、`EV-20261201-001`。 [早期独立复核](20261202-S1-01-to-S1-05-resume-review.md) |
| S1-02 单组件签名准入 | Manager、HA、Broker 只接受允许的单组件组合。离线 INSTALL 重核、错签名及组合漂移停服前拒绝、旧写入口约束已覆盖。 | `EV-20261201-014/015`。 [入口和精确 CI](20261201-S1-02-product-install.md) |
| S1-03 全局互斥与独立终态 | 四账本共享互斥、异常拒绝、已提交保护及活进程启动许可已覆盖。A 成功后 B 失败只恢复 B，A 的版本、账本与新数据保留。 | `EV-20261201-016/017/020/021`。 [事务复核](20261201-S1-03-transactions.md) |
| S1-04 Manager 恢复 | 两个数据根的静止备份、容量与幂等恢复、开机/定时接管及前代持续健康取证已覆盖。前代补验继续独立运作。 | `EV-20261201-026/028/029`。 [Manager 恢复](20261201-S1-04-manager-recovery.md) |
| S1-05 HA/Broker 合同 | Broker PREPARE 拒绝与已接受 INSTALL 后故障分开，B4/B9 检查精确前代及同伴，三值验收和自然 MQTT/探针隔离通过。HA 离线 INSTALL、原盘绑定及前代持续补验通过。 | `EV-20261201-038/040`、`EV-20261202-009/010/011`。 [HA/Broker 定向回归](20261201-S1-05-ha-broker-contract.md) · [Broker B4 修复](20261202-S1-05-broker-b4-recovery.md) |
| S1-06 统一入口与只读状态 | 备用 T1 的 Manager 测试渠道实际走过 HTTPS、验签、自动准备和 HA 一键健康提交。Broker 一键另有备用机回执，HA 原绑定 USB 已实测安全拔除。只读状态与提交组合投影经源码及隔离回归。实机证据适用于记录中的 R2 宿主、目标和同伴。 | `EV-20261203-073/075`、`EV-20261204-001/002/009/012/013`。 [HTTPS 与回执](20261204-S1-06-manager-https-channel-verification.md) · [USB 与三组件](20261203-S1-06-three-component-and-usb-review.md) |
| S1-07 精确候选与实验室 | 原候选 `051ee767a901` 的四份冻结原始 ZIP 完成逐字节校验。恢复 ZIP 在云工作区独立验证，其余三个由只读 Actions 验证。三组件回归和已提交保护证据保留原范围。本地历史探路失败、跳过和 CI 替代覆盖有独立记录。 | `EV-20261204-023/026`。 [候选与原件复算](20261204-S1-07-exact-candidate-and-lab.md#原始-zip-复算闭环与-s1-07-实验室验收) |
| S1-08 阶段验收 | 原候选的 Manager 临时缺证立即回滚已修复。新版试运行沿用持久有限预算，明确故障或耗尽进入受控恢复。冻结 Pre-U1 回归、HA 精确绑定、三服务隔离、全新安装载荷和原生 ARM64 同 head CI 均通过。正式状态与索引待同步。 | `EV-20261204-028/032/036/038/039/041`。 [修复与重验](20261204-S1-08-manager-target-acceptance-remediation.md) · [ARM64 回验](https://github.com/chrenguo-stack/HomeAssistant_Anti/actions/runs/47316242438/job/144985887844) |

## 终态工件绑定

| 对象 | 工件 ID 与验证边界 |
| --- | --- |
| 原生 ARM64 三镜像 | `15831092108`，2,539,094,486 字节，GitHub ZIP 摘要 `d97d22a42304d0be0684f3011593aae3fa66b31eae9e87ffa30c479087faf2c7`。`exact-three-image` 和独立 `verify-uploaded-artifact` 作业成功。 [构建](https://github.com/chrenguo-stack/HomeAssistant_Anti/actions/runs/47316242438/job/144983929467) · [工件](https://github.com/chrenguo-stack/HomeAssistant_Anti/actions/runs/47316242438/artifacts/15831092108) |
| 同 run Manager OTA 验证包 | `15831119226`，62,684,185 字节，GitHub ZIP 摘要 `13ed04dcf2513ad6a22fa98a82c0f28393820aa0b3f29daa1b7380816383dbac`。构建作业内上传、回下载并校验。 [工件](https://github.com/chrenguo-stack/HomeAssistant_Anti/actions/runs/47316242438/artifacts/15831119226) |
| 冻结 Pre-U1 Manager-only 包 | `15830168737`，GitHub ZIP 摘要 `8f57243168f2d0c4861352e195e284875b862a53886081ab513d5e8501edd7c4`。同一流水线回验并执行冻结事务模拟。 [模拟](https://github.com/chrenguo-stack/HomeAssistant_Anti/actions/runs/47316242526/job/144985561395) |
| HA 恢复包 | `15831571077`，云工作区独立复算 ZIP SHA-256 `8fb5dc05a8e7fce473d4215d33e04e9a7976bd4342768860244e1385b55a4811`。manifest `c6a82fd15cd676d5c688e8deb4c7b4abe04dbb4e9396cd25bb2a108bc1ae43b3`，PYZ `3130d35a65675e64b4d946ea11ecfc443a67425bfc96ac4ceb655906abfdb4d2`，清单和 13 个 payload 与本地精确构建逐字节匹配。 [恢复工件](https://github.com/chrenguo-stack/HomeAssistant_Anti/actions/runs/47316242347/artifacts/15831571077) |
| 全新安装载荷 | `15831711871`，GitHub ZIP 摘要 `4bf46cbe26823fa1fec664a966576436f28d6fdbbb7fcbd729db80f1f4721902`，GitHub Runner 上传后回验通过。 [部署载荷](https://github.com/chrenguo-stack/HomeAssistant_Anti/actions/runs/47316242353/job/144983930145) |

旧候选四份原始 ZIP 的字节校验、备用 T1 的实测和本轮工件的 CI 回验分别保留其来源。本轮正式验收仍需保留实机、发布和授权的边界。S1-07 的操作员本地编号 `EV-20261204-022` 在仓库台账中未找到，同一原件的独立复算已归档为 `EV-20261204-023`，四件结果由 `EV-20261204-026` 汇总。

## 正式收口前的状态对齐

1. Current State 的 `IMPLEMENTATION_BRANCH_HEAD` 仍为 `36e44d85`，`CURRENT_SUBSTEP` 仍指向 S1-06。State Index 的 “Latest completed task” 也仍为 S1-06，当前最近完成的任务为 S1-07。正式更新时一并同步 `a8fb3516`、tree、ARM64 终态和本次证据 IDs。历史 S1-06 实装 R2 的 `ACTIVE_EXECUTION_SOURCE_ROLE=SPARE_T1_R2_RECOVERY` 及其提交需保留明确的实机角色。 [Current State 快照](https://github.com/chrenguo-stack/HomeAssistant_Anti/blob/985ee365a493e3f06e02cf159384fb187469f9f6/docs/development/N3W_CURRENT_STATE.md) · [State Index 快照](https://github.com/chrenguo-stack/HomeAssistant_Anti/blob/985ee365a493e3f06e02cf159384fb187469f9f6/docs/development/N3W_CURRENT_STATE_INDEX.md)
2. 用本次 ARM64 终态补上 `EV-20261204-040` 的时点待确认项，保留历史 STOP 原记录。正式收口记录应给 S2 绑定精确候选、恢复 manifest/PYZ/units、宿主能力和现有互斥、状态、恢复及启动许可接口。实际装载的新 Updater 版本与能力证据须在适用实机阶段取得。 [阶段验收与 S2 输入](20261204-S1-08-stage-acceptance.md#s2-后续输入)
3. 新恢复包在备用 T1 的实际装载和试运行补验、代表性慢设备及大数据、实际断电、现场高水位与当前批准签名、适用 USB/板卡和生产部署授权保持各自门禁。本轮范围为已归档的源码、构建、CI、模拟及隔离证据复核。

`TEST_EVIDENCE_IDS=EV-20261204-041,EV-20261204-042`
