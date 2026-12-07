# PR #12 · S1-06 统一产品入口与只读状态进场复核

2026-12-02（新加坡时间）。从已远端归档的 S1-05 出口 `f953cf4ff932166b2bb90a79d035fadf7f74be08` / tree `f511430a2ad6eaa85bb7713a7f849b7d9c323010` 进入。产品源码仍绑定 `d968888173092e1e4dd06ec4214fbb818ec9f1fc`。S1-01 至 S1-05 的进场条件由 EV-20261202-004～007 和 [S1-05 出口 EV-20261202-011](20261202-S1-05-broker-b4-recovery.md#s1-05-出口复核)覆盖。本步完成入口基线复核，S1-06 为进行中。

| 入口或合同 | 当前证据 | S1-06 剩余工作 |
| --- | --- | --- |
| Manager | [Generic V2](../../../tools/n3w_t1_core_updater_v2.py) 经宿主 `plan/apply` 与持久账本执行。INSTALL 在锁内重核本地签名、授权和恢复条件。Manager 容器使用 UID 999，控制面只送受限意图。 | 在产品层连接 Manager 组件的检查、准备与安装。工程状态输出含完整账本，面向用户需使用字段白名单投影。 |
| Broker | [Broker 引擎](../../../tools/n3w_t1_core_updater_broker.py) 的 PREPARE、INSTALL、状态及恢复独立。B3 表示准备完成，PREPARE_REJECTED 与接受安装后的回滚分开。 | 把 Broker 接入统一选择及宿主许可。准备拒绝、恢复待补验与已恢复终态应各自显示。 |
| Home Assistant | [宿主 IPC](../../../tools/n3w_t1_core_updater_ha_ipc.py) 校验 Unix peer UID 及精确请求字段。现有 `status` 保持响应 /1，`status_with_version` 使用响应 /2。[Manager bridge](../../../host/greenhouse-manager/src/greenhouse_manager/runtime/t1_ota_ipc.py) 只对旧宿主明确的未知操作回退。HA Update 的检查、准备、安装继续按自身发布和事务绑定。 | 保留 HA 协议和字段语义。统一状态应从实际活动组件取值，同时支持查询该组件最近有效结果及当前版本。 |
| 重复请求与未知结果 | HA 的 INSTALL 只接受匹配的 U4，转换到 U5 后重复调用不会再次推进；现有宿主共享锁和一次性授权也保护 Manager 和 Broker。现有 UI/IPC 可拒绝重复请求。 | 为统一入口约定同一意图的可重复确认和超时查询。未知结果先读取宿主状态；重发、拒绝及已接受回执用明确、可区分的响应表达。 |
| USB、维护与恢复 | HA 账本可区分 USB 资格、容量等待、安装和恢复。Manager 和 Broker 走本机恢复资料。Manager 与 HA 共用应用服务，Broker 有独立服务，Broker 安装会停启相关应用。 | 汇总时以宿主事实区分实际维护停机、未完成恢复、等待原盘、是否可拔盘及不适用。媒体状态和事务终态分别取证。 |
| 前端断开与只读状态 | [宿主启动与定时入口](../../../tools/n3w_t1_core_updater_ha_recovery_startup.py) 从各组件账本独立接管，不等待 Manager、HA 前端或状态查询。HA IPC 状态只读 HA 账本，Manager/HA 产品状态目前主要经 Manager MQTT 发布。 | 先实现脱敏的宿主统一只读投影，并提供维护期间的独立读入口。查询无账本推进、装载介质、停启服务或主动业务探针。损坏或不可读记录显示未知。 |

## 基线验证

使用云端 Debian 13、Python 3.12.14、pytest 8.4.2，对 `f953cf4` 执行隔离测试。工具侧 HA IPC 加 Manager runtime 的 IPC、OTA Manager、装配、HA Update 和 MQTT 控制面测试，**63 通过**。Broker、Manager、HA 宿主启动、定时接管、B4 和旧启动优先级的定向测试，**38 通过**。测试使用临时 Unix 套接字、合成账本、模拟主机服务与合成介质状态。证据 EV-20261202-012。

进场复核归档现有边界，统一投影、维护期间独立读入口及三组件产品控制面仍待实现。任务停在 S1-06，S1-07 未开始。未访问物理 T1、板卡、USB 或生产环境，未合并或发布。
