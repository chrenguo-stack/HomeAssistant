# PR #12 · S1-01 至 S1-05 续接复核

2026-12-02（新加坡时间）。结论为 **S1-01～S1-04 PASS，S1-05 阻塞，S1-06 未开始**。

## 远端与证据绑定

- [PR #12](https://github.com/chrenguo-stack/HomeAssistant_Anti/pull/12) 为 Open / Draft / 未合并，目标为 `main`。复核时实施分支和 `refs/pull/12/head` 均为 `905d30a5f9d8d45aa4027f76e651e0557c19b14b`，tree `2d4978d3c9570daa448778d90f4986c1d2413d07`。远端 main 为 `92e90cb2a71e30a7d429538009fce5984a324c4c`，共同祖先与 PR 接口 base 均为 `36f9f344e7b2783cd65bad3add4b08abcd7dff78`。main 自共同祖先只更新了 `AGENTS.md` 与本地任务拆分规则，复核在云端 Linux 进行。
- 交接 blob `e0a7d9bd6cb1452f042af9a1fec219b13ac3aa2a`，复核使用的 1.27 版主计划 blob `85c803d1f61a341dc8338de1073aa7e1000e5420`，Current State / State Index blobs `ad2ee7a93c7ac3433c65f828469293ab9d508cbd` / `9d5f262e010658ed8eb4dcc052b13856894bf6b7`。产品源码 `7b5ed80b5ec7017610de840bdeeccf68bd8c8515` / tree `46b32eeda0a60a5b6ccc0fc03a433a71cf843ba1`，精确 CI `00524d56062bef4f71ba217a29676849913712d9` / tree `50f8b84f96bb742b26247c249d1a187a76c5fbe9`。两者与复核 checkout 的产品、测试、workflow 和打包输入一致。交接列出的 34 条证据均有记录，提交均为复核 head 的祖先，台账中已声明的源码树均匹配。
- S1-05 的 [Manager 四项作业](https://github.com/chrenguo-stack/HomeAssistant_Anti/actions/runs/46687689006)、[HA source 和 exact-binding](https://github.com/chrenguo-stack/HomeAssistant_Anti/actions/runs/46687688722)、[隔离 MQTT](https://github.com/chrenguo-stack/HomeAssistant_Anti/actions/runs/46687688632) 通过。Manager KF-144、独立 Manager slice 与 HA recovery 三个 artifact ID 和 SHA-256 与 EV-20261202-002 一致。HA 独立 [exact-artifact](https://github.com/chrenguo-stack/HomeAssistant_Anti/actions/runs/46687688377) 跳过，冻结归档检查在 exact-binding 通过。
- [H0/H1](https://github.com/chrenguo-stack/HomeAssistant_Anti/actions/runs/46687688483) 的 151 项测试通过，评审包生成失败。以当前远端 main 复跑工作流的 `git merge-base --is-ancestor` 前置条件，结果为 1。原运行日志缺少当时解析的 base SHA，保留此限制。S1 主计划未把 H0/H1 评审包列为进场依赖。GitHub 公开规则页无 ruleset，公开分支页显示 main 无经典分支保护。保留工作流失败，S1-05 停点由下述 Broker 恢复故障决定。

## 逐项结论

在干净的 `905d30a` checkout 使用云端 Python 3.12、pytest 8.4.2 和合成夹具复核。测试只使用隔离本地路径。历史 STOP、跳过和精确工件结果保留原范围。

| 任务 | 本轮结论 | 依据 |
| --- | --- | --- |
| S1-01 | PASS | 活动架构 `efd9865e` / blob `88d1443c`、唯一实施分支、main 中的当前生产权威文件以及 HA R8、BOTA-09.2、MOTA 分别绑定。Broker 产品源码至 S1 候选的 10 个非文档路径均为治理、工具或 CI。18 项权威和 CI 策略回归及仓库安全扫描通过。三组 HA 作业归因与 EV-20261201-001 一致，exact-artifact 跳过、exact-binding 通过。EV-20261202-004。 |
| S1-02 | PASS | D1 禁止 Legacy 新 plan/apply，D2 Generic V2 限 Manager，D3 共用签名校验和三组件离线入口在停服前拒绝缺失、篡改及组合漂移。102 通过、1 冻结归档用例本地跳过。EV-20261201-015 的 Manager 四个作业及 HA exact-binding 通过，后者覆盖冻结归档。EV-20261202-005。 |
| S1-03 | PASS | 共享目录锁覆盖四份账本。D4 的已提交保护、D5 的活进程单次启动许可、账本异常拒绝及 Manager 提交后 Broker 失败保留新数据，经 43 项定向测试核对。精确 CI 与 EV-20261201-021 一致。EV-20261202-006。 |
| S1-04 | PASS | 两个 Manager 数据根及写入者的约束、静止备份、实测容量、自动接管和跨执行器补验经 23 项定向测试核对。验证覆盖恢复后新写入的数据。精确 CI 与 EV-20261201-029 一致。EV-20261202-007。 |
| S1-05 | FAIL | 原有 284 项定向用例通过，涵盖 PREPARE 拒绝、离线重核、持久静默资格、503 与 peer 漂移判定、自然收据优先和前代持续补验。新取样发现 B4 恢复可错误确认前代，1 个对照通过、2 个漂移用例失败。EV-20261202-008。 |

## S1-05 阻塞：B4 恢复可能错误确认健康前代

[B4 恢复分支](../../../tools/n3w_t1_core_updater_broker.py#L1035) 在已接受 INSTALL、尚未停服的中断恢复中，按应用运行、整体 `HEALTHY`、Broker 镜像引用和自然收据直接写入 `B10B_ROLLED_BACK`。整体健康只检查监听、MQTT 和 HTTP。它未在此分支核对持久记录中的 Broker 镜像 ID 或同伴运行身份。普通的 [B9 前代补验](../../../tools/n3w_t1_core_updater_broker.py#L973) 已有这些身份检查。V1.4.1 §1、§5.2、§6.4 要求持久终态对应实际已验证的健康前代。

复核复用 [现有 B4 测试夹具](../../../tests/tools/test_n3w_t1_core_updater_broker_engine.py#L1552)。从合成 B3 准备结果写入合法 B4 接受记录和自然监控基线，模拟进程交接。三个样本保持服务运行、自然收据合格和镜像引用一致。对照保留全部镜像 ID，回到 `ROLLED_BACK`。两个独立样本分别令观察到的前代 Broker 或同伴 Manager 的镜像 ID 不同于账本。使用新恢复引擎调用 `advance_or_recover(pending_only=True)`，两个样本均持久化 `B10B_ROLLED_BACK / recovery_required=false`。三组均没有调用停服或激活。漂移样本预期保留恢复责任。此缺口可提前解除全局活动事务阻挡，因此阻塞 S1-05 复核出口。

恢复 S1-05 需要前代精确绑定核对，确保已知身份漂移和证据暂缺保持未终态，并保留已运行服务、数据和既有授权状态。以 B4 正常对照、Broker 与 peer 漂移、自然/等效取证及恢复补验为回归边界，重做适用的精确检查后再复核。S1-06 未开始。

本次只进行源码、云端隔离测试、GitHub CI 查询与证据归档。没有 T1、板卡、物理 USB、生产环境、真实重启或断电操作。没有合并与发布。
