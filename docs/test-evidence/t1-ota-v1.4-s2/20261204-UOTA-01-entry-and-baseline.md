# S2 · UOTA-01 进场复核与基线

2026-12-04（新加坡时间）。S2 已进入，UOTA-01 的源码与隔离基线核对完成。下一任务为 UOTA-02。 [S2 执行计划](../../development/N3W_T1_UPDATER_SIGNED_SELF_UPDATE_S2_STAGE_EXECUTION_PLAN_20261204.md)

## 精确基线

- PR #12 与 S1 实施分支同指向 `a8fb3516e555db58ec5069eae4cac3ad481461e3`，tree `ed02b7e41c34b71d94b53659dcb932226d1bed42`。PR 是开放草稿，API base `36f9f344e7b2783cd65bad3add4b08abcd7dff78`，远端 main `92e90cb2a71e30a7d429538009fce5984a324c4c`。S2 以此精确源码建立独立分支，汇合 S1 收口归档 `2b42a294161e8ba0bdd7c2579bb4fdf7c89d683f` 的文档及台账，确认相对 S1 实施基线的非文档路径字节一致。 [PR #12](https://github.com/chrenguo-stack/HomeAssistant_Anti/pull/12) · [S1 收口与交接](https://github.com/chrenguo-stack/HomeAssistant_Anti/blob/2b42a294161e8ba0bdd7c2579bb4fdf7c89d683f/docs/test-evidence/t1-ota-v1.4-s1/20261204-S1-08-closure-and-S2-handoff.md)
- 归档恢复 ZIP `15831571077` 再次通过原始 SHA-256、CRC 和清单内 13 个 payload 复算。SHA-256 `8fb5dc05a8e7fce473d4215d33e04e9a7976bd4342768860244e1385b55a4811`，`manifest.json` `c6a82fd15cd676d5c688e8deb4c7b4abe04dbb4e9396cd25bb2a108bc1ae43b3`，PYZ `3130d35a65675e64b4d946ea11ecfc443a67425bfc96ac4ceb655906abfdb4d2`。本地隔离执行能力查询返回 `MANAGER_RECOVERY_GUARD_V2` 与 `MANAGER_TARGET_ACCEPTANCE_V1`。备用 T1 的实际装载身份与能力留待 UOTA-06 只读预检。 [恢复包](https://github.com/chrenguo-stack/HomeAssistant_Anti/actions/runs/47316242347/artifacts/15831571077)

## 可复用接口与缺口

| 接口 | 已核对事实与 S2 工作 |
| --- | --- |
| 恢复安装包 | `build` 生成绑定 Git head 与 13 个文件摘要的包。安装器 `install` 持共享锁、检查空闲并校验 `manifest` 摘要和字节，`_validate_path` 拒绝不同字节的现有文件。它提供精确安装和只读入口。S2 需要签名准入、候选试运行、已装版本切换和可验证前代回退。 [安装源码](https://github.com/chrenguo-stack/HomeAssistant_Anti/blob/a8fb3516e555db58ec5069eae4cac3ad481461e3/tools/n3w_t1_core_updater_ha_recovery_deploy.py) |
| 信任与身份 | 现有 Ed25519 验证和本地持有文件的校验可复用。现有 `minimum_updater_version` 与 `required_updater_capabilities` 用于业务包准入。Updater 归档目录当前只有合同说明。UOTA-02 须定义可验签的 Updater 身份、工件与 checker 的字节绑定、旧版兼容及其本地信任范围。 [验签与版本准入](https://github.com/chrenguo-stack/HomeAssistant_Anti/blob/a8fb3516e555db58ec5069eae4cac3ad481461e3/tools/n3w_t1_core_updater_release_contract.py) · [归档合同](../../../infra/n3w-t1/updater-releases/README.md) |
| 共享锁与维护事务 | `V2StateStore.lock` 对宿主事务根目录加锁并检查四类账本。`n3w_t1_maintenance_transaction.py` 已有维护绑定、授权认领、操作恢复及持久原语。UOTA-03 需验证这些原语对宿主切换的适用性，并让持久 Updater 维护责任参与业务的空闲判定。 [共享锁](https://github.com/chrenguo-stack/HomeAssistant_Anti/blob/a8fb3516e555db58ec5069eae4cac3ad481461e3/tools/n3w_t1_core_updater_v2_state.py) · [维护事务](https://github.com/chrenguo-stack/HomeAssistant_Anti/blob/a8fb3516e555db58ec5069eae4cac3ad481461e3/tools/n3w_t1_maintenance_transaction.py) |
| 启动、只读状态与恢复 | 当前启动 guard、恢复定时器、Unix IPC 与脱敏状态保持为兼容基线。UOTA-03/04 要证明候选损坏或不能启动时，已有可信入口仍能读取维护记录、启用并验证前代，同时保留核心业务阶段。 [恢复启动](https://github.com/chrenguo-stack/HomeAssistant_Anti/blob/a8fb3516e555db58ec5069eae4cac3ad481461e3/tools/n3w_t1_core_updater_ha_recovery_startup.py) · [只读状态](../../development/N3W_T1_OTA_V1_4_1_S1_06_READ_ONLY_STATUS_CONTRACT.md) |

## 隔离基线检查

- 维护事务与恢复安装组在精确 S1 源码上首次运行 100 项通过、1 项失败。唯一失败用例的 Compose 渲染硬编码 `/usr/bin/docker`，本云实例使用 `/usr/local/bin/docker`。同一用例仅在测试进程重定向 Compose 渲染调用的 CLI 路径后通过，运行的是实有 Docker Compose 的 `config`，未启动容器。源码及主机安装路径保持原值。 `EV-20261204-044`
- 共用签名合同独立运行 97 项通过。原安装组 100 项、单项 Compose 目录适配复测和签名合同共覆盖 198 个通过用例，其中 Compose 通过依赖上述本地测试适配。S1 的适用 CI 和实机证据继续绑定原候选及原场景。 `EV-20261204-045`

本轮完成 S2 主计划和只读 UOTA-01。UOTA-02 将从专用签名包格式、本地信任约束和验证测试开始。实机 Updater 装载、签名发布和产品自更新行为由后续任务取证。

`TEST_EVIDENCE_IDS=EV-20261204-044,EV-20261204-045`
