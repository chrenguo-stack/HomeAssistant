# S1-05 监控证据与三值验收修复

日期 2026-12-02。产品源码为 `7b5ed80b5ec7017610de840bdeeccf68bd8c8515`，tree 为 `46b32eeda0a60a5b6ccc0fc03a433a71cf843ba1`。范围限于 PR #12 的 S1-05。[原出口复核](20261201-S1-05-ha-broker-contract.md#s1-05-源码级出口复核)记录于 EV-20261201-041。

## 本地修复及回归

| 复核差异 | 修复与测试结果 |
|---|---|
| Broker 静默取证 | 自然收据优先。没有合格自然收据时，停服前通过现有 Manager → Broker → HA 维护通道取得挑战收据。方法与摘要随 B4 安装接受记录共同持久化。两种证据均缺失时停在 B3，授权未消费。 |
| 目标验收与旧版补验 | 新进程仅在停服前已确认等效自检时允许回退到该方法。依然优先读自然收据。测试覆盖目标续验、自然流量恢复和旧版持续补验，确认不重放停服或恢复，也保留恢复后新写入的数据。已有 Broker 事务未记录自检资格时继续使用被动证据。 |
| Broker 判定 HA 启动期 503 | 仅有 503 时保持 `EVIDENCE_UNAVAILABLE`。单独可证实的 peer 身份漂移仍产生 `PROVEN_FAIL`。 |
| HA 自然收据后的主动自检 | 停服前自然证据合格时不请求自检。静默时仅接受实际通过的自检。测试保留旧事务中已记录的有效备用资格。 |

定向回归 284 项通过。完整源码回归覆盖 29 个文件，656 项通过，1 项冻结 HA 工件用例在本地跳过。锁定源码构建的恢复 pyz 已通过独立 Python 入口检查。第一次定向运行使用旧测试夹具，Broker 假宿主尚不接受新增参数，HA 夹具仍要求已有自然证据时生成备用摘要。夹具对齐后定向与完整源码回归均通过。证据为 EV-20261202-001。

隔离 Docker 正式 MQTT 链路和精确包 CI 待完成。真实 T1、板卡、USB、重启、断电和生产发布需单独授权。

## 精确包与隔离 MQTT CI

验证 head `00524d56062bef4f71ba217a29676849913712d9`，tree `50f8b84f96bb742b26247c249d1a187a76c5fbe9`。此 head 与产品提交的软件、测试、工作流和部署文件一致。

- 隔离 Manager、Mosquitto 2.1.4 和 HA 2026.10.0 通过。没有节点收数时，Broker 产品观察器的被动取证缺证，正式通道上的等效自检通过，且正式连接计数保持。随后自然消息通过并取得独立摘要。封装的 Broker 探针运行期间，正式连接、retained 遥测和 Recorder 历史保持，后续自然遥测继续到达。[隔离 MQTT](https://github.com/chrenguo-stack/HomeAssistant_Anti/actions/runs/46687688632)
- Manager 源码、exact-manager-slice、KF-144 后继包与 pre-U1 V2 simulation 通过。[Manager A-to-B](https://github.com/chrenguo-stack/HomeAssistant_Anti/actions/runs/46687689006)
- HA 源码和 exact-binding 通过。exact-binding 验证了冻结 HA 归档。独立 HA exact-artifact 作业跳过。[HA target-binding](https://github.com/chrenguo-stack/HomeAssistant_Anti/actions/runs/46687688722) · [独立 HA workflow](https://github.com/chrenguo-stack/HomeAssistant_Anti/actions/runs/46687688377)
- 当前权威、仓库安全、源码与精确闭环、部署门禁、Broker 入口检查通过。作业和工件摘要见 EV-20261202-002。
- 同一 head 的 H0/H1 工作流已通过 151 项定向测试，其评审包打包步骤退出 1。此次修复未改动 H0/H1 实现、测试或工作流。本条保留该分支检查结果，S1-05 证据依照主计划中的验收范围。[H0/H1 workflow](https://github.com/chrenguo-stack/HomeAssistant_Anti/actions/runs/46687688483)

## S1-05 源码级出口重新复核

结论为 **PASS**。复核绑定产品 `7b5ed80b5ec7017610de840bdeeccf68bd8c8515`、CI head `00524d56062bef4f71ba217a29676849913712d9` 和 V1.4.1 架构 `efd9865e34d16a748b079d99735e72054912a9e0`。架构 blob 一致，产品与 CI head 的变更只涉及证据和状态文档。复核校对 14 条既有及本地修复证据，并复跑 122 项关键用例。

| 主计划出口条件 | 复核结果 |
|---|---|
| Broker 拒绝与已接受安装失败分离 | 缺材料或两种必要证据均缺的准入停在停服前，授权未消费。已经接受的事务才进入恢复。 |
| 三值验收及终态保护 | 503 返回 `EVIDENCE_UNAVAILABLE`，沿用持久化新版补验边界。可证实的 peer 身份漂移仍为 `PROVEN_FAIL`。既有提交状态及其他组件数据保留。 |
| Broker 和 HA 离线 INSTALL | 本地签名材料、目标/前代/peer/执行器身份、恢复点、授权、容量的适用重核均保留。材料完整时离线进入，已知漂移在相应破坏性边界前拒绝。 |
| 正式收数和探针 | HA 与 Broker 有合格自然证据时无主动取证消息。静默时通过停服前验证的等效通道取得非 retained 收据。隔离链路通过正式连接、retained 状态和 Recorder 检查。 |
| 旧版持续补验 | 资格与检查点跨进程保留。静默补验仍可收集有效证据，不重放恢复或授权，也不抹掉前代恢复后新写入的数据。 |

历史 BOTA-09.2 与 HA R8 按其原试验范围引用。该结果只覆盖 OTA 验收的自然观察、正式维护消息和隔离身份探针。系统服务启动前的独立就绪检查在已有正式会话条件下的行为沿用上次复核的范围边界。实机、物理 USB、实际重启与断电、合并和发布均未执行。S1-05 从源码复核出口结束，等待指令后进入 S1-06。

复核证据为 EV-20261202-003。
