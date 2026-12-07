# N3-W T1 OTA V1.4.1 · S1-08 收口与 S2 交接

2026-12-04（新加坡时间）。按主计划 v1.44 完成 S1-08 源码与限定实验室验收。S1-01 至 S1-07 按各自证据范围收口。最终实施候选为 PR #12 开放草稿的 `a8fb3516e555db58ec5069eae4cac3ad481461e3`，tree `ed02b7e41c34b71d94b53659dcb932226d1bed42`。下一阶段为独立的 S2 Updater 签名自更新，当前为未启动。 [整体复核](20261204-S1-task-chain-review.md) · [PR #12](https://github.com/chrenguo-stack/HomeAssistant_Anti/pull/12)

## S1-08 验收结论

| 主计划退出条件 | 收口依据 |
| --- | --- |
| 无未解决的源码与必要实验室阻断 | Manager 新版缺证补验、持久预算、受控恢复和提交保护已验证。最终候选的冻结 Pre-U1、HA 精确绑定、三服务隔离、全新安装载荷、原生 ARM64 构建和上传后回验均通过。独立 HA `exact-artifact` 作业为跳过，冻结 HA 目标由同提交 `exact-binding` 验证。 [修复回归](20261204-S1-08-manager-target-acceptance-remediation.md) · [ARM64 构建](https://github.com/chrenguo-stack/HomeAssistant_Anti/actions/runs/47316242438/job/144983929467) · [ARM64 回验](https://github.com/chrenguo-stack/HomeAssistant_Anti/actions/runs/47316242438/job/144985887844) |
| 实机和发布债务有明确停点 | 新恢复包的实际装载、慢设备与大数据条件下的补验、实际断电、适用 USB/板卡、现场高水位与批准签名、生产部署和正式发布各自保留验收及授权要求。S1-06 备用 T1 的 R2 `0a70f10298f5` 和当时 Manager/HA/Broker 组合依原范围使用。 [S1-06 备用机证据](20261204-S1-06-manager-https-channel-verification.md) · [迁移与发布边界](20261204-S1-08-stage-acceptance.md#迁移证据与发布边界) |
| 结论及下一阶段可从仓库重建 | Current State 与 Index 指向相同的关闭坐标和最终候选。台账保留先前待确认的 `EV-20261204-040`，由终态 `EV-20261204-041` 补齐。S1 任务顺序及唯一下一阶段 S2 沿用 v1.44。 [Current State](../../development/N3W_CURRENT_STATE.md) · [State Index](../../development/N3W_CURRENT_STATE_INDEX.md) |

~~~text
MASTER_TASK_DOCUMENT=docs/development/N3W_T1_SINGLE_COMPONENT_OTA_V1_4_S1_STAGE_EXECUTION_PLAN_20261130.md
MASTER_TASK_DOCUMENT_SHA=fb565e7626a59b7e51f361fdd79d04eed58eae89
CURRENT_TASK_ID=S1-08
S1_08_STATUS=COMPLETE_SCOPED_LAB
S1_STAGE_STATUS=CLOSED_PASS_SCOPED_LAB
S1_PRODUCTION_RELEASE_READY=false
NEXT_TASK_ID=S2
NEXT_TASK_BLOCKED=false
S2_STATUS=NOT_STARTED
TASK_CHAIN_MUTATION_ALLOWED=false
TASK_ALIGNMENT=PASS
~~~

## S2 精确输入

- 产品权威为 V1.4.1 §7 与 §9.2，架构 blob `88d1443ca95384d5277a8491c5c7d81af6e94e34`。以本记录绑定的实施提交与 tree 作为进入 S2 前的核对点。开工时重新核对远端实施分支、PR head、当前宿主装载版本与能力，再按源码差距建立并绑定独立 S2 主计划。 [架构 §7](https://github.com/chrenguo-stack/HomeAssistant_Anti/blob/efd9865e34d16a748b079d99735e72054912a9e0/docs/development/N3W_T1_CORE_STACK_OTA_PRODUCT_ARCHITECTURE_V1.4.1_20261130.md#7-checker-与-updater-自更新)
- 恢复 ZIP `15831571077`，SHA-256 `8fb5dc05a8e7fce473d4215d33e04e9a7976bd4342768860244e1385b55a4811`。`manifest.json` SHA-256 `c6a82fd15cd676d5c688e8deb4c7b4abe04dbb4e9396cd25bb2a108bc1ae43b3`，`ha-recovery.pyz` SHA-256 `3130d35a65675e64b4d946ea11ecfc443a67425bfc96ac4ceb655906abfdb4d2`。本轮重新核验原始 ZIP、CRC、清单和 13 个 payload，逐字节匹配精确构建，并从该本地 PYZ 读到 `MANAGER_RECOVERY_GUARD_V2` 与 `MANAGER_TARGET_ACCEPTANCE_V1`。宿主实际装载能力须在适用现场入口只读复核。原生三镜像 `15831092108`、同 run Manager OTA `15831119226`、全新安装载荷 `15831711871` 各自沿用自己的 ID 与摘要。 [恢复包](https://github.com/chrenguo-stack/HomeAssistant_Anti/actions/runs/47316242347/artifacts/15831571077) · [最终工件表](20261204-S1-task-chain-review.md#终态工件绑定)

以下 systemd 单元与 drop-in 的摘要来自同一恢复清单。

| 文件 | SHA-256 |
| --- | --- |
| n3w-t1-ha-recovery-startup.service | `228ed9e8d5dea24f2a8b22e2be3f23b348156cded5ae78402ce362f9ee1957c1` |
| n3w-t1-ha-recovery-retry.service | `9dfc2f62e243eac5406c1ed9832b6c511ec397340030b4638c4678472f5a017a` |
| n3w-t1-ha-recovery-retry.timer | `28463790f935361a0b53935a2ef68620178c2b90cfbfafa209bbea1024660f8f` |
| n3w-t1-ha-ota-ipc.service | `101ae89088bf5749e3ec97e853e5c994f2622ac3b72826aba65d89c52a3c4538` |
| n3w-t1-ha-ota-ipc.socket | `3fe49568640fcd84b53e0b20b1c225b678855fbd28993adabab0fb9048cd5c49` |
| ota-broker-activation-recovery.conf | `505345c5749906919542df4746c19a4c74f3ba6ddd9ace91e53ce32ca299bfdc` |
| ota-broker-cert-lifecycle-recovery.conf | `a2b1c31276986d1bfb6f46e6e016663cf95fdf7ad30558c5444f53d187954e20` |
| ota-ha-recovery.conf | `56122da602fb46af0b3fba6b839dab9cd7ac54905b163a6ed18e124fc14910e2` |

| 接口 | S2 接续约束 |
| --- | --- |
| 宿主维护互斥和组件账本 | 复用现有共享锁、活动事务检测及各组件账本，独立 Updater 写事务须等待业务 OTA 和其他维护恢复责任结束。 [现有事务合同](20261201-S1-03-transactions.md) |
| 宿主恢复与启动许可 | 复用启动服务、重试定时器、`--resume-pending` 和 `--check-application-start`，保留旧账本读取、持久终态、启动许可及独立恢复能力。 [恢复分派源码](https://github.com/chrenguo-stack/HomeAssistant_Anti/blob/a8fb3516e555db58ec5069eae4cac3ad481461e3/tools/n3w_t1_core_updater_ha_recovery_startup.py) |
| 只读状态与 checker | 复用现有脱敏 Unix IPC 和宿主状态。附加 checker 或协议字段异常时保留核心 phase。checker 随签名执行器发布，正在处理的事务继续沿用已绑定的规则。 [只读状态合同](../../development/N3W_T1_OTA_V1_4_1_S1_06_READ_ONLY_STATUS_CONTRACT.md) |
| 版本、能力及签名发布 | 复用 Updater 独立 SemVer、append-only 发布归档，以及业务签名包中的 `minimum_updater_version` 和 `required_updater_capabilities`。S2 启动后验证精确包、启动自检、可启动前代、旧格式兼容和成功/失败/中断恢复。业务 OTA 在独立 Updater 更新完成后重新准备。 [发布归档合同](../../../infra/n3w-t1/updater-releases/README.md) · [签名合同](../../development/N3W_T1_OTA_V1_4_1_S1_02_SIGNED_RELEASE_CONTRACT.md) |

`TEST_EVIDENCE_IDS=EV-20261204-041,EV-20261204-042,EV-20261204-043`
