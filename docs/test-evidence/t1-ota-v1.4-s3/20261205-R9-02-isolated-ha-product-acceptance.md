# R9-02 · 隔离 HA 控件验收与精确工件阻塞

2026-12-05（新加坡时间）。结论为真实 HA 控件与隔离宿主夹具验收部分通过，精确三组件替换仍待验证。R9-02 保持在验收阶段，R9-03 候选冻结未启动。备用 T1、物理 U 盘和生产运行环境没有参与本轮。 [R9-02 交接](../../development/N3W_T1_OTA_V1_4_1_R9_02_HANDOFF_20261205.md)

## 源码与工件

| 对象 | 核验 |
| --- | --- |
| 远端分支 | 开工时 R9 分支为 `112a1636cf231c74243649412dd8fc54fb9cba68`（tree `a18aad15b583daae4f0b39696bd733b9446f8f6b`），`main` 为 `92e90cb2a71e30a7d429538009fce5984a324c4c`，S2 执行分支为 `4bfc4cf185c79953be1287235b90041fc85839c2`。 |
| R9-01 | 验收归档 `9a2a13ba336dd4168f1b7af2d403bd08a34a28b2` / tree `21bd093905f9521444c99891290c693865ba2fd9`。已测源码 `add51b6e836cd0b5f5f175877833a00ffda16380` / tree `3675bc1250b2137175180958f60dfde893b0a8bf`。开工头相对已测源码只增加交接和验收文档。 |
| R9-02 修复源码 | `323baf0a0916d5f3fe72af2b566ce7ba792bd6b4` / tree `f568a9e070c2cd411e81e6b2604e74fdc5dd6c89`。更新 HA 状态提示和对应回归。 |
| 冻结 Updater 0.2.0 | 工件 `15860198124`，源 `80e45af247bf260c2bd54e51acb7689a93d7bdeb` / tree `10c01f2a890de26def8cee35bc26430c8458384d`。复算传输 ZIP `1871eaf5b1ea3a52d2ecf2e85a4210b812ed6759f5a42dfc58e9d17a94c431ce`、内层 `recovery.zip` `a68b2f6a572b8287a07318e18fb69a3633ed70e66528c40bc5d6975aa2820f1b` 和实际 PYZ `3f3d275d7e2839fe29d06ce4b69603d2a60339ad0768fce4357cb32d3db8fa05`。CRC、13 个载荷及全部清单摘要均匹配。 |
| 前代和底座 | 修复工件 `15907502860` 内桥接 0.1.0 的 PYZ `4ee7ae91f7d08012d9f164e7982da1403d57354e8b40b5da2b87f6553e628c4c`。独立底座 ZIP `83a469085a263adbba3f178932e3ade4fbafd26609f7b9ccf8aabb77fee9a9c2`。独立回验工件 `15907208386` 的传输 ZIP 与 16 份历史场景文件均可读。本轮复算字节，历史迁移结果沿用 S2 记录。 |

[工件复算输出](artifacts/r9-02/artifact-verification.jsonl) · [冻结 Updater 的 Actions run](https://github.com/chrenguo-stack/HomeAssistant_Anti/actions/runs/47374589266) · [首次迁移及独立回验](https://github.com/chrenguo-stack/HomeAssistant_Anti/actions/runs/47463669626)

## 执行层与观察

实际环境为 Debian 13 amd64、Python 3.12.14 Manager、Home Assistant Core 2026.10.4（独立 Python 3.14.10、HA 前端 20260930.5）、Chromium 156、Mosquitto 2.1.4，Broker 镜像 digest 为 `sha256:fa12172a051310efe5bcb7a6a11b77bd5faacb82cbacd7742aa758bf024fd8e4`。HA 容器拉取到解包时，受管 Docker `vfs` 存储返回 `no space left on device`，改用原生 HA 服务，HTTP 与 MQTT 仅绑定回环。浏览器登录后打开 MQTT 发现的真实 N3-W T1 设备页，点击原生按钮或更新实体。MQTT 观察者只订阅控制主题。Manager 通过权限检查的 Linux Unix socket 调用冻结 PYZ 中的分派器。独立状态页另起进程，首选状态协议 /4，另外读取 /2 历史和兼容 HA /1。

业务完成判据来自隔离账本、合成已签名业务包、镜像绑定夹具及临时备份文件。独立状态页同时从实验进程和回环 TCP 观察真实连接可用性。运行镜像标签由夹具给出。Broker 的恢复 I/O 与前代健康采样、HA USB 设备与内核拔除采样、发行端的 HTTPS 传输使用交接已有夹具。 [复现入口](artifacts/r9-02/README.md)

## 成对结果

| 对照 | 观察 |
| --- | --- |
| 关闭页面、停止 Manager 与 MQTT vs. 宿主恢复失败 | Manager 请求持久入队后，关闭页面并停止两个实际服务，独立页仍读到 200，宿主完成提交；断开宿主 IPC 返回 503，恢复 IPC 后可读。Broker 注入恢复写入失败时，真实 HA 状态卡显示“Broker 正在恢复”，B9 保留恢复责任。恢复 I/O 后，在前代健康证据为 `EVIDENCE_UNAVAILABLE` 时仍待恢复，收到 `PASS` 后才显示“升级失败，已恢复升级前的版本”。 |
| 旧 HA 终态 vs. 当前 Broker | Broker 活动时状态卡优先显示 Broker。分别回读 HA /1 的 `ROLLED_BACK` 和 /2 归档终态，核对旧 HA 账本字节。 |
| 双击、回执丢失 vs. 已提交 | Manager 的两次实际点击从两个 MQTT QoS 1 投递进入同一事务。首个 IPC 回执在持久化后被丢弃，第二次读取同一笔；授权单次消费，最终运行绑定只变更 Manager。另一次在宿主授权前中断，页面显示“正在处理”，此时尚未认领或变更业务，正常宿主重试推进原事务。重复读取状态前后账本字节一致。 |
| HA 缺盘或错盘 vs. 原盘返回 | 真实的“准备 Home Assistant 升级”和更新控件提交 U1、U5，准备完成和安装影响提示可见。以冻结代码推进同一笔合成事务，缺盘等待，错盘因 UUID 不符被拒。原盘返回后允许同笔回退，并核对合成前代镜像和数据。安全拔除由单独回执控制，重新接入后撤回可拔提示。 |
| A 提交后 B 使用新组合 vs. B 回退 | 已有宿主连续迁移夹具先提交 Manager，再以含新 Manager 的组合准备 Broker，模拟 Broker 失败和恢复。回读相同的 Manager 运行身份、提交账本及升级后新增数据。此项的连续变更在宿主夹具层完成。 |

### KF-169

真实 HA U11 账本在恢复阶段可保持 `ACTIVE` 并设置 `recovery_required=true`；旧提示只根据状态枚举，错误显示“升级进行中”。修复让 HA 状态卡和独立页共同采用已绑定介质的恢复标志。两条定向回归先失败，修复后通过。原盘还未观测到时提示插回原盘，原盘重新可见后显示“正在恢复”，正常 U11 继续显示“升级进行中”。 [修复提交](https://github.com/chrenguo-stack/HomeAssistant_Anti/commit/323baf0a0916d5f3fe72af2b566ce7ba792bd6b4)

Manager 开工定向 44 项通过，修复后定向 46 项通过。修复后 Manager 全套 1578 项通过、1 项条件跳过（Stage 2C-2 C++ 节点对端未构建）。宿主定向 429 项通过，其中连续迁移、原盘校验和安全拔除回执 9 项另选重跑通过。 [脱敏浏览器事件](artifacts/r9-02/browser-events.jsonl)

## 精确验收待续

- S1 Manager 切片 `15830168737` 的元数据和远端摘要可读（63,450,973 字节，`8f57243168f2d0c4861352e195e284875b862a53886081ab513d5e8501edd7c4`）。连接器到执行机传输上限为 32 MiB。GitHub CLI 的重定向主机收到受管出站策略 403。当前运行时的域名变更确认未完成，设置未生效。 [S1 工件 run](https://github.com/chrenguo-stack/HomeAssistant_Anti/actions/runs/47316242526)
- HA 的精确 ARM64 工件 `13391983948` 当前 API 返回 404，能读取的原成功运行对应工件列表为空。需要取得保存的原件并按归档摘要复算，或另行确认可作为验收输入的等价工件。 [HA 原运行](https://github.com/chrenguo-stack/HomeAssistant/actions/runs/41976542377) · [源和摘要绑定](../../../.github/workflows/n3w-t1-core-updater-homeassistant-target-binding-ci.yml)
- 真实三组件镜像替换与运行身份回验、物理原盘恢复及正常接口下的连续单组件迁移仍待精确环境。R9-03 候选冻结门保持关闭。

`TEST_EVIDENCE_IDS=EV-20261205-042,EV-20261205-043,EV-20261205-044,EV-20261205-045,EV-20261205-046`
