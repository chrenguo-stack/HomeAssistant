# S1-08 阶段验收：Manager 新版取证阻断

2026-12-04（新加坡时间）。S1-08 已执行阶段复核，状态为 `IN_PROGRESS_BLOCKED_MANAGER_TARGET_ACCEPTANCE`。V1.4.1 §5.2 要求新版暂缺必检证据时保留服务及恢复点，持久记录有限补验预算。精确候选上的 Manager 在一次临时取证缺失后立即回退，S1 阶段出口和 S2 入口保持关闭。 [V1.4.1 合同 §5.2](https://github.com/chrenguo-stack/HomeAssistant_Anti/blob/efd9865e34d16a748b079d99735e72054912a9e0/docs/development/N3W_T1_CORE_STACK_OTA_PRODUCT_ARCHITECTURE_V1.4.1_20261130.md#52-验收三值裁决) · [主计划 v1.44](../../development/N3W_T1_SINGLE_COMPONENT_OTA_V1_4_S1_STAGE_EXECUTION_PLAN_20261130.md#s1-08--阶段验收与证据归档)

后续修复候选及最新验收停点见 [Manager 新版补验修复复核](20261204-S1-08-manager-target-acceptance-remediation.md)。

## 复核输入

- PR #12 为 OPEN/DRAFT。远端实施分支与 PR head 同为 `051ee767a901b52131386470ed8d5fa96a82d2f7`，tree `bdebd96a2dbdf603f1b6eceebc2f5835071a1d6a`。API base 为 `36f9f344e7b2783cd65bad3add4b08abcd7dff78`，远端 main 为 `92e90cb2a71e30a7d429538009fce5984a324c4c`。 [PR #12](https://github.com/chrenguo-stack/HomeAssistant_Anti/pull/12)
- 主计划 blob `fb565e7626a59b7e51f361fdd79d04eed58eae89`，架构 blob `88d1443ca95384d5277a8491c5c7d81af6e94e34`，共同签名合同 blob `1b2c69bc4e1a2a04855eca250c6edae5624936a6`。S1-07 固定归档 `d2da48564483c48451794d241ce7b3e731207269` 记录实验室结果与四个原始 ZIP 的字节复算。 [签名合同](../../development/N3W_T1_OTA_V1_4_1_S1_02_SIGNED_RELEASE_CONTRACT.md) · [S1-07 复算与候选](20261204-S1-07-exact-candidate-and-lab.md)
- 三组件差距按原 D1–D10 审计和独立复核逐项检查。D6 复核覆盖新版验收和旧版恢复后的健康取证。 [差距审计](https://github.com/chrenguo-stack/HomeAssistant_Anti/blob/dacd9adad33a1f150b0caa2816af1e07a204d509/docs/development/N3W_T1_V1_4_1_COMPONENT_IMPLEMENTATION_GAP_AUDIT_20261130.md) · [独立复核](https://github.com/chrenguo-stack/HomeAssistant_Anti/blob/1c872e0794f7af65420d79477da090c7af61271c/docs/development/N3W_T1_V1_4_1_COMPONENT_AUDIT_REVIEW_AND_TASK_PLAN_20261130.md)

## Manager 新版取证阻断（审计 D6）

Manager 正常启动新版后，Generic V2 读取运行身份、同伴和运行合同，再调用 `policy.capture()` 取业务和数据证据。目标取证发生异常时，安装异常路径写入失败原因并立即进入 `_resume_manager_locked`。当新版仍在运行且具备可验证的前代恢复点时，该路径再次停服、恢复备份并启动前代。Manager 前代持续补验已有持久三值裁决，覆盖的是恢复后的前代。 [目标验收和异常路由](https://github.com/chrenguo-stack/HomeAssistant_Anti/blob/051ee767a901b52131386470ed8d5fa96a82d2f7/tools/n3w_t1_core_updater_v2.py#L564) · [前代补验与恢复](https://github.com/chrenguo-stack/HomeAssistant_Anti/blob/051ee767a901b52131386470ed8d5fa96a82d2f7/tools/n3w_t1_core_updater_v2.py#L688)

在精确候选上用现有 Manager 双数据根、启动许可和恢复 fixture 做了两个独立控制。对照以同一个旧版/新版组合直接提交。故障例仅在新版已运行后，让 A1 取证第一次返回临时 `OSError`，后续调用恢复正常，同时保留正常的运行身份、同伴及恢复点。观察结果为 `ROLLED_BACK`，新版启动 1 次，前代启动 1 次，停服 2 次，授权仍为已消费。回滚后前代取证为 PASS。两个诊断断言通过，合同判定为 FAIL，结果绑定 `EV-20261204-028`。 [复现所用 fixture](https://github.com/chrenguo-stack/HomeAssistant_Anti/blob/051ee767a901b52131386470ed8d5fa96a82d2f7/tests/tools/test_n3w_t1_core_updater_manager_data.py#L57)

后续验收需要覆盖新版首次缺证据后继续运行、跨进程继续且预算保持、证据恢复后只提交一次、明确业务失败及预算耗尽分别进入受控恢复。回归同时覆盖原有前代持续补验、已提交保护和一次性授权。在新候选上按受影响路径重新绑定构建、包及适用 CI，再回到 S1-08 验收。

## 阶段判据与已复核证据

| 判据 | 验收结果及边界 |
| --- | --- |
| D1/D2/D8 单组件准入与旧入口 | PASS（源码及隔离）。三条路径均使用共同签名合同，在同宿主锁内绑定授权、实际前代和 peers，再核验归档、恢复及容量。旧账本恢复和只读解析保留。 [S1-02 EV-20261201-014/015](20261201-S1-02-product-install.md) |
| D4/D5 互斥、独立终态、当前进程启动许可 | PASS（源码及隔离）。四账本仲裁、持久 COMMITTED 保护、Broker 活进程启动许可通过适用回归。A 已提交后 B 失败的用例覆盖 Manager 已提交镜像、原账本及后续新数据保留。 [S1-03 EV-20261201-020/021](20261201-S1-03-transactions.md) · [S1-07 组件回归](20261204-S1-07-exact-candidate-and-lab.md#独立复核与隔离回归) |
| D3/D6/D10 Manager 数据保护与健康补验 | 数据保护、开机和定时恢复、前代持续取证 PASS。新版暂缺健康证据的补验 FAIL，见上节。迁移限已绑定的 `IMAGE_ONLY_V1` 和给定前代，无数据库/配置迁移。 [S1-04 EV-20261201-026/028/029](20261201-S1-04-manager-recovery.md) |
| D7 Broker 与 HA 定向回归 | PASS（源码及隔离）。Broker PREPARE 拒绝与 accepted INSTALL 后的恢复分开，B4/B9 使用确切前代验证。HA 离线重核、原盘绑定、COMMITTED 后接受组合补记和前代补验已绑定。真实三服务自然消息与探针非干扰有独立 CI。 [Broker B4 EV-20261202-009/010](20261202-S1-05-broker-b4-recovery.md) · [MQTT 隔离复跑](https://github.com/chrenguo-stack/HomeAssistant_Anti/actions/runs/47130925818/job/144849387470) |
| D9 统一入口、状态与 HA USB | PASS（已验证范围）。单组件受限 IPC 和只读状态通过回归。S1-06 备用机 USB 证据覆盖指定盘安全弹出和拔除，实装 R2 和当前候选的 PYZ 谱系分别保留。Manager 的真实 HTTPS 与一次升级仅对应当时运行组合。 [S1-06 USB 与候选复核](20261203-S1-06-three-component-and-usb-review.md) · [S1-06 HTTPS 备机回执](20261204-S1-06-manager-https-channel-verification.md) |
| 工件、CI 与本轮回归 | 原始 ZIP 4/4，精确 ARM64 及冻结 HA target-binding CI 通过。S1-08 独立重跑 440 PASS、1 SKIPPED，跳过的是需要冻结 HA 文件的 CI fixture，由同一 head 的 exact-binding CI 覆盖。公共仓库安全扫描通过。阶段验收仍受 Manager 新版取证阻断。 [S1-07 工件复算](20261204-S1-07-exact-candidate-and-lab.md#原始-zip-复算闭环与-s1-07-实验室验收) · [HA exact-binding](https://github.com/chrenguo-stack/HomeAssistant_Anti/actions/runs/47130926045/job/144340864869) |

## 迁移证据与发布边界

| 组件 | 已绑定的迁移和证据 |
| --- | --- |
| Manager | 历史 KF-144 `fresh-44e7d7472714 → fresh-1cae18039eee` 为固定兼容和包回归。S1-06 备用机实测 `fresh-592bdeb15b49 → fresh-051ee767a901`，当时 HA/Broker 同伴与现有 R2 宿主已记录。新版取证阻断适用于本阶段精确候选的新版健康取证。 |
| HA | `2026.10.0-0c73235a → 2026.10.4-5881590f` 的目标、归档、回退兼容和实验室证据已固定。R8/A2 的实机证明沿用其测试范围。HA 2026.11.0 的实体注册表语义迁移仍未纳入此合同。 |
| Broker | `2.1.2-3184566d → 2.1.4-5d96ab48` 的 ARM64 TAR 与镜像配置已复算，可回退前代。BOTA-09.2 保留历史备用机范围；本阶段增加源码、包和隔离回归。 |

发布门仍包括现场新鲜高水位、有效签名和本次批准发布、前代/peer 身份、恢复入口及授权，另含候选等价实机行为、代表性慢设备/大数据和实际断电，适用时验证真实 USB、安全弹出及板卡链路。先前备用机回执及模拟进程中断按各自范围使用。主计划的慢工况和正式发布能力继续在相应阶段取得证据。

## S2 后续输入

S2 的唯一入口为主计划 S1 阶段验收关闭。交付输入为此候选和后续修复后的重新绑定，包含：

- 现有宿主维护互斥与组件账本、恢复分派、系统启动 guard 和只读状态。用它们判断业务 OTA、恢复或其他维护责任是否活动，以及是否允许进入独立 Updater 维护。
- 当前恢复包 manifest、PYZ 和 systemd 单元的冻结摘要，以及实际装载的 Updater 版本/能力证据。利用签名业务清单的 `minimum_updater_version` 与 `required_updater_capabilities` 表达兼容条件。
- 独立 SemVer 和 append-only 的 Updater release archive 合同。保存前代可启动包，验证签名、精确包、自检、失败回退和旧 schema 读取；为正常、损坏及旧格式准备 S2 回归。普通业务 OTA 在 Updater 自更新验收完成后重新准备。
- checker 随签名宿主包更新，读取异常时核心 phase 保留；任何受限在途修复走独立审核。正式自更新的实现与验证在 S2 执行。 [架构 §7](https://github.com/chrenguo-stack/HomeAssistant_Anti/blob/efd9865e34d16a748b079d99735e72054912a9e0/docs/development/N3W_T1_CORE_STACK_OTA_PRODUCT_ARCHITECTURE_V1.4.1_20261130.md#7-checker-与-updater-自更新) · [Updater 包归档合同](../../../infra/n3w-t1/updater-releases/README.md)

`TEST_EVIDENCE_IDS=EV-20261204-027,EV-20261204-028`
