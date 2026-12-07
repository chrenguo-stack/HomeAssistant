# S1-08 Manager 新版补验修复复核

2026-12-04（新加坡时间）。按主计划 v1.44 和 V1.4.1 §5.2 重验 S1-08 的 Manager 新版取证阻断。旧候选 `051ee767a901b52131386470ed8d5fa96a82d2f7` 上，临时读不到一个 A1 样本就回滚旧版。回归先在旧源码上证实连续补验、耗尽预算和持久记录的三项期望均未满足。 [原复现 EV-20261204-028](20261204-S1-08-stage-acceptance.md) · [V1.4.1 验收合同](https://github.com/chrenguo-stack/HomeAssistant_Anti/blob/efd9865e34d16a748b079d99735e72054912a9e0/docs/development/N3W_T1_CORE_STACK_OTA_PRODUCT_ARCHITECTURE_V1.4.1_20261130.md#52-验收三值裁决)

## 变更与验证范围

- PR #12 修复候选 `36e44d85cee08cc7423ca54e35cef0c05fcd1b35`，tree `65918b1f9f7a60795f07814a5fd91f1c9f1bdef7`。变更涉及四个宿主执行模块及四个回归文件。Manager、HA 与 Broker 镜像构建目录、构建工作流、部署配置、systemd 单元和各迁移清单在此差异中相同。当前包中的恢复 PYZ 需要按新源码取证。 [源差异](https://github.com/chrenguo-stack/HomeAssistant_Anti/compare/051ee767a901b52131386470ed8d5fa96a82d2f7...36e44d85cee08cc7423ca54e35cef0c05fcd1b35)
- Manager 正常启动新版后在现有账本 `VERIFYING` 阶段记录取证结果和预算。每轮取证前持久认领尝试次数。临时缺证据时保留新版、事务、同伴边界和恢复点，现有宿主定时器接续，最多 3 轮，间隔至少 30 秒。明确故障或预算耗尽后进入受控恢复，由前代独立补验继续负责证实回滚健康。提交后依照原有账本保护及签名发布投影登记事实。
- 恢复包新增只读能力入口 `MANAGER_TARGET_ACCEPTANCE_V1`，Manager 写入口在消费授权之前核对已装载的宿主保护支持补验。已有 `MANAGER_RECOVERY_GUARD_V2` 查询语义保留。旧账本缺少新版预算时继续走原有恢复路径。断电后的宿主生命周期继续受既有应用启动许可约束。
- 精确源码本地恢复包构建两次，输出逐字节相同。manifest SHA-256 `8412d3465506d92e3f3dd754f40d206dbcac606ac775348f1c719cc019b92cac`，PYZ SHA-256 `3130d35a65675e64b4d946ea11ecfc443a67425bfc96ac4ceb655906abfdb4d2`。两个包入口能力查询和五个 systemd 单元通过隔离验证，公共仓库安全扫描通过。

## 本地复核

- 最终源码以相对 `PYTHONPATH=tools` 运行 227 项定向回归通过，1 项 CI 环境专用的 Compose 用例未选择。覆盖一次缺证据后宿主定时器提交、按持久预算补验、取证过程中断、预算耗尽、证实故障、已提交保护、旧版恢复和已签名产品一键补验后写入新接受组合。历史 HA P3 模拟入口继续覆盖旧模板及回滚。
- 直接混跑源码套件时，基线和新候选均复现同样 10 项 Broker 签名验证 fixture 失败。顺序敏感的混跑结果分别为旧候选 742 PASS / 10 FAIL，首版修复候选 747 PASS / 10 FAIL，两组另有 2 项跳过、2 项未选。签名合同独立运行 97 项通过；各适用回归组及 CI 以实际结果归档。

- 首版修复 `a6a3da32` 的 HA 精确 CI 检出历史只读包加载失败，导致该轮 exact-binding 跳过。该入口使用历史自包含模块集合，Manager 数据依赖放在通用引擎的顶层导入会使历史包缺模块。用 CI 的相对 PYTHONPATH 在本地复现后，将导入下沉到 Manager 新版补验调用点。最终提交上的历史只读自包含包恢复通过。 [首版失败的 HA source 作业](https://github.com/chrenguo-stack/HomeAssistant_Anti/actions/runs/47312729878/job/144971904948)

- 最终候选分组执行，签名合同组 97 项通过，其余 OTA 引擎与 Manager 控制面组 660 项通过，共 757 项通过。两项本地跳过由 Docker image-ID 和冻结 HA exact-binding CI 负责。两项本地未选为旧 pre-U1 精确工件和需要指定 Docker 路径的 Compose 测试。
- 两次恢复包构建复核了同一组 13 个 payload 文件。相对前代仅 `ha-recovery.pyz` 字节变化，PYZ 内只有本轮四个宿主运行模块变化。镜像构建目录及生产配置、迁移清单的 Git trees 相同。历史四 ZIP 的原件校验继续绑定原组合，更新后的恢复包单独绑定新源码。

## 精确回下载

最终候选的恢复安装 ZIP 为 `15829639316`（182,512 字节），原始 ZIP SHA-256 `5f4c1c632558f09fb05b590bbbc08685b8b1c1a918e65194c804a307efa6d6a8`。通过 GitHub 连接器回下载原件，独立复算 ZIP、manifest 及全部 13 个成员的 SHA-256，成员集合及 CRC 通过。安装清单和全部 13 个文件均与本地双次重建逐字节一致。 [新恢复 ZIP](https://github.com/chrenguo-stack/HomeAssistant_Anti/actions/runs/47313492133/artifacts/15829639316)

## 修复候选 CI 与验收停点

PR #12 仍为开放草稿，远端 PR head 与实施分支均为 `36e44d85cee08cc7423ca54e35cef0c05fcd1b35`。PR base 为 `36f9f344e7b2783cd65bad3add4b08abcd7dff78`，远端 main 为 `92e90cb2a71e30a7d429538009fce5984a324c4c`。 [PR #12](https://github.com/chrenguo-stack/HomeAssistant_Anti/pull/12)

| 同 head 检查 | 观察结果 |
| --- | --- |
| HA 目标绑定 | `source` 与 `exact-binding` 均通过。上传恢复 ZIP 由本工作环境独立逐字节复核。 [源码](https://github.com/chrenguo-stack/HomeAssistant_Anti/actions/runs/47313492133/job/144974519073) · [精确绑定](https://github.com/chrenguo-stack/HomeAssistant_Anti/actions/runs/47313492133/job/144975017444) |
| 三服务隔离 MQTT | 通过。 [隔离 CI](https://github.com/chrenguo-stack/HomeAssistant_Anti/actions/runs/47313492094/job/144974518358) |
| 原生 ARM64 三镜像与 Manager OTA 验证文件 | `exact-three-image` 内的 Manager OTA 文件上传、回下载与复核通过。独立 `verify-uploaded-artifact` 作业回下载三镜像包并通过精确绑定校验。GitHub 元数据绑定新 Manager ZIP `15830825166` 与新三镜像 ZIP `15829742621`。回下载证明来自 CI。 [原生构建](https://github.com/chrenguo-stack/HomeAssistant_Anti/actions/runs/47313492261/job/144974544154) · [回下载验证](https://github.com/chrenguo-stack/HomeAssistant_Anti/actions/runs/47313492261/job/144976786247) |
| 快速检查 | 公共仓库安全、当前权威、精确 CI 合同与部署门禁均通过。 [安全](https://github.com/chrenguo-stack/HomeAssistant_Anti/actions/runs/47313492566) · [权威](https://github.com/chrenguo-stack/HomeAssistant_Anti/actions/runs/47313492033) · [合同](https://github.com/chrenguo-stack/HomeAssistant_Anti/actions/runs/47313492339) · [门禁](https://github.com/chrenguo-stack/HomeAssistant_Anti/actions/runs/47313492317) |
| HA 独立精确工件工作流 | `source` 通过，`exact-artifact` 跳过。冻结 HA 工件由上列同提交目标绑定作业覆盖。 [独立工件 CI](https://github.com/chrenguo-stack/HomeAssistant_Anti/actions/runs/47313492470) |
| Manager A→B 与全新安装部署载荷 | 第三次主动检查时两项仍运行中。 [Manager A→B](https://github.com/chrenguo-stack/HomeAssistant_Anti/actions/runs/47313492139) · [部署载荷](https://github.com/chrenguo-stack/HomeAssistant_Anti/actions/runs/47313492061) |

`S1_08_STATUS=IN_PROGRESS_MANAGER_REPAIR_EXACT_CI`。按 v1.44 达到精确候选主动检查上限并归档停点。后续收口需要两项待确认作业的终态证据，并将结论绑定到本提交及对应工件。S2 入口仍受阶段验收约束。此轮验证覆盖源码、模拟、精确包和隔离实验室。备用 T1 上安装新恢复包及实机补验、实际断电、现场签名发布和部署仍待各自验收与授权。

## 精确 CI 终态复核

对 `36e44d85cee0`，全新安装载荷完成构建、上传、回下载及绑定校验。工件 `15830480620` 绑定同一提交。Manager A→B 的源码、Manager 精确包、KF-144 包均通过，冻结 Pre-U1 事务模拟有 1 项失败。该模拟对象 `ReferenceV2Host` 缺少 `manager_recovery_boot_identity()`，在进入新版 Manager 补验前触发 `AttributeError`。模拟没有完成 A→B 提交和提交后保护的断言。 [部署载荷](https://github.com/chrenguo-stack/HomeAssistant_Anti/actions/runs/47313492061/job/144974679161) · [Pre-U1 失败作业](https://github.com/chrenguo-stack/HomeAssistant_Anti/actions/runs/47313492139/job/144976797258)

该轮的 Manager-only ZIP 为 `15831000593`，GitHub 元数据 SHA-256 为 `fc71ff85c5cd32ee6e74ce8da022db412df3bc6ddba5fa3469e99b6613e7bb58`。GitHub Runner 已回下载验证。云工作区使用 GitHub CLI 回下载时收到存储端点 403，保留由 GitHub Runner 使用精确 ZIP 复测的路径。S1-08 阶段出口等待 Pre-U1 通过。

## Pre-U1 模拟宿主补齐

候选 `a8fb3516e555db58ec5069eae4cac3ad481461e3`，tree `ed02b7e41c34b71d94b53659dcb932226d1bed42`。只改 Pre-U1 测试。模拟宿主返回同一次开机的稳定身份，测试继续校验冻结基线、目标、TAR 摘要和原事务断言，并新增验证账本持久保存首次取证通过。 [候选差异](https://github.com/chrenguo-stack/HomeAssistant_Anti/compare/36e44d85cee08cc7423ca54e35cef0c05fcd1b35...a8fb3516e555db58ec5069eae4cac3ad481461e3)

云工作区用本地临时合成 TAR 及与该 TAR 一致的临时目标清单，执行相同模拟函数。修复前复现缺少宿主接口的错误，修复后走完 A→B、账本和提交后回滚保护。另有 Manager、共享事务和恢复定向用例 78 项通过。原始冻结 ZIP 的测试使用 GitHub Runner。仓库的冻结参考、正式清单、工作流与运行时代码未改。

从新提交本地构建恢复包，13 个 payload 字节与 `36e44d85cee0` 相同。manifest 仅 `source_head` 字段更新。新 manifest SHA-256 `c6a82fd15cd676d5c688e8deb4c7b4abe04dbb4e9396cd25bb2a108bc1ae43b3`，PYZ SHA-256 `3130d35a65675e64b4d946ea11ecfc443a67425bfc96ac4ceb655906abfdb4d2`，能力查询返回 `MANAGER_TARGET_ACCEPTANCE_V1`。

## 新候选精确工件和关门复核

- Manager A→B 的源码、Manager 精确包、KF-144 精确包和冻结 Pre-U1 四个 CI 作业均通过。同一 run 下载 Manager-only ZIP `15830168737`，执行冻结的事务模拟并通过。该 ZIP 的 GitHub 元数据 SHA-256 为 `8f57243168f2d0c4861352e195e284875b862a53886081ab513d5e8501edd7c4`，包的回下载验证与冻结模拟均在 GitHub Runner 完成。 [Manager 包校验](https://github.com/chrenguo-stack/HomeAssistant_Anti/actions/runs/47316242526/job/144984764196) · [Pre-U1 模拟](https://github.com/chrenguo-stack/HomeAssistant_Anti/actions/runs/47316242526/job/144985561395)
- HA 精确目标绑定与三服务 MQTT 隔离在 `a8fb3516e555` 通过。通过连接器独立取回恢复 ZIP `15831571077`，182,512 字节，原始 SHA-256 为 `8fb5dc05a8e7fce473d4215d33e04e9a7976bd4342768860244e1385b55a4811`。成员集合、CRC、清单和 13 个 payload 的哈希通过，清单及文件逐字节匹配本地精确构建。独立 HA 精确工件工作流的 `exact-artifact` 作业跳过，冻结工件由同提交的 `exact-binding` 覆盖。 [HA 精确绑定](https://github.com/chrenguo-stack/HomeAssistant_Anti/actions/runs/47316242347/job/144984539092) · [恢复 ZIP](https://github.com/chrenguo-stack/HomeAssistant_Anti/actions/runs/47316242347/artifacts/15831571077) · [三服务隔离](https://github.com/chrenguo-stack/HomeAssistant_Anti/actions/runs/47316242336/job/144983928877)

- 全新安装载荷 CI 完成构建、上传、回下载和绑定校验。工件 `15831711871` 的 GitHub 元数据 SHA-256 为 `4bf46cbe26823fa1fec664a966576436f28d6fdbbb7fcbd729db80f1f4721902`。当前权威、安全扫描、快速源码与精确 CI 合同、部署门禁均通过。 [部署载荷](https://github.com/chrenguo-stack/HomeAssistant_Anti/actions/runs/47316242353/job/144983930145)
- 2026-12-04 18:36（新加坡时间）第三次主动检查，尚待本轮原生 ARM64 三镜像与工件校验的终态。未观察到同 head CI 失败。M2 节点板卡实验室属于其他验收范围。 [原生 ARM64](https://github.com/chrenguo-stack/HomeAssistant_Anti/actions/runs/47316242438)

`S1_08_STATUS=IN_PROGRESS_MANAGER_REPAIR_EXACT_CI`。Pre-U1 阻断已解除，S1-08 出口仍等待新候选原生 ARM64 精确作业的终态证据。S2 仍为下一阶段。备用 T1 新恢复包安装、真机补验及实际断电场景、签名发布和现场部署各自保留验收与授权门禁。

后续同提交 ARM64 构建和上传后回验均已通过，终态为 `EV-20261204-041`。S1-08 正式出口及 S2 交接见 [收口 EV-20261204-043](20261204-S1-08-closure-and-S2-handoff.md)。

`TEST_EVIDENCE_IDS=EV-20261204-029,EV-20261204-030,EV-20261204-031,EV-20261204-032,EV-20261204-033,EV-20261204-034,EV-20261204-035,EV-20261204-036,EV-20261204-037,EV-20261204-038,EV-20261204-039,EV-20261204-040,EV-20261204-041,EV-20261204-043`
