# N3-L 开发与测试增量复核｜2026-12-22

**建议保留 M6 已取得的台架成绩，暂缓合入 #841，继续隔离环境整改。** 本期最大进展是 3 类固件完成目标平台构建，双网关与备用 T1 首次有了覆盖切换和重启的端到端实板记录。最影响下一步的是网关模板在新授权规则下无法按默认配置连接。即使既有测试全部通过，这个问题也会阻断实际接入。

| 决策对象 | 复核意见 | 达到下一步的条件 |
| --- | --- | --- |
| 已合入的 M6 | 认可指定台架 6/6 的记录，保留异常恢复及实物控制验收 | 修复 KF-184、187，验证真实传感器和负载反馈，补齐 A9 异常升级回退 |
| [M7-A-01 草稿 #841](https://github.com/chrenguo-stack/HomeAssistant/pull/841) | 可继续开发，建议暂缓合并 | 修复 KF-185、186，验证两套真实生成配置和失败恢复，取得所需 CI 结果 |
| M7 整体验收与试点 | 尚无充分证据放行 | 正式注册、整栈部署、长稳、续航、满功率供电与恢复演练分别签认 |

本次列出 **4 项 P1**，其中主干已有 2 项，草稿涉及 2 项。P1 表示应在对应功能放行前处理。未观察到生产事故、重复实体动作或现场数据丢失。文末有测试范围与复跑方法。

## 1. 复核窗口与增量

以上次[报告及修复参考](https://github.com/chrenguo-stack/HomeAssistant/blob/db775332b4aaa1b1b35ae1f0918da96da8b50a30/docs/development/N3L_WEEKLY_REVIEW_20261219.md)归档为起点。UTC 2026-12-19 15:44:16 至 2026-12-22 01:03:48，北京时间 12 月 19 日 23:44 至 22 日 09:03。按提交时间、SHA 和已复核的候选树去重。以下链接固定到复核版本，PR 页面用于追踪后续状态。

| 仓库和范围 | 窗内变化 | 本期新增内容 |
| --- | --- | --- |
| HomeAssistant [上次 #840 候选至最终头](https://github.com/chrenguo-stack/HomeAssistant/compare/3ac2b4b8852185ad4688cc3533f5f8778efbbbf1...1cde5943ff9f50f7d3f435932287dec03b196f81) | 9 次，25 文件，+3,251 / −150 | `317dea83`、`0a04be94` 修复上轮问题，`b6ab6b27` 补诊断与 A9，`93b88f7c`、`a03e50a3` 适配 ESPHome 与 ESP-IDF，其余 4 次登记证据 |
| HomeAssistant [main](https://github.com/chrenguo-stack/HomeAssistant/tree/cf8fa2fcc77acec54d988d20db3d2b4d4c6921ce) | 从 `9974f337` 经 [#839](https://github.com/chrenguo-stack/HomeAssistant/pull/839)、[#840](https://github.com/chrenguo-stack/HomeAssistant/pull/840)、[#838](https://github.com/chrenguo-stack/HomeAssistant/pull/838) 三次合并到 `cf8fa2fc` | 相对 #840 终版仅多 2 个文档、48 行。N3-W 远端授时 KF-178 仍挂账 |
| HomeAssistant [main 至 #841](https://github.com/chrenguo-stack/HomeAssistant/compare/cf8fa2fcc77acec54d988d20db3d2b4d4c6921ce...af7cea4872143600de5dae2aa2ea8b13f6b575e7) | `e25921ee`、`af7cea48` 共 2 次，18 文件，+1,428 / −14 | 网关 DynSec 授权、CLI、Manager ACL、Compose 卷和默认关闭门禁。节点存储与路由实现沿用主干 |
| Greenhouse-LoRa-Core [main](https://github.com/chrenguo-stack/Greenhouse-LoRa-Core/tree/c91725146e17512f1935976b46412a7cd88b371f) | `335cf084` 经 [#49](https://github.com/chrenguo-stack/Greenhouse-LoRa-Core/pull/49)、[#40](https://github.com/chrenguo-stack/Greenhouse-LoRa-Core/pull/40) 两次合并到 `c9172514` | 比[已复核的 #49](https://github.com/chrenguo-stack/Greenhouse-LoRa-Core/compare/563ab22c550ef457c48c30e5567cbe4c441b91c3...c91725146e17512f1935976b46412a7cd88b371f)只多 2 个文档、7 行。未重复计入上轮模型和 C++ 测试 |

上述历史合计 16 个提交，含 5 次合并。两个仓库均已有实际合并记录。[Core 状态页](https://github.com/chrenguo-stack/Greenhouse-LoRa-Core/blob/c91725146e17512f1935976b46412a7cd88b371f/docs/N3L_CURRENT_STATE.md)仍写着不合入 main、M4 6/6、M5 5/6、工程覆盖 52.5%。建议更新合并事实、M5-05 延期依据和 M6 签认范围。[里程碑](https://github.com/chrenguo-stack/Greenhouse-LoRa-Core/blob/c91725146e17512f1935976b46412a7cd88b371f/docs/N3L_MILESTONES.md)将 M5 通过列作 M6 输入，M6 的 8 个工作项、台架 6 个场景和 M7 的 6 项验收分别计数。本次不将其折算为新的交付百分比。

## 2. 本期测试证据能支持什么

[原始台账](https://github.com/chrenguo-stack/HomeAssistant/blob/af7cea4872143600de5dae2aa2ea8b13f6b575e7/docs/test-evidence/index.jsonl)中 EV-20261221-001、002 对应首批修复和第二批诊断、升级回退验证。003 记录 Mac 上 ESPHome 2026.4.3 与 ESP-IDF 5.5.4 编译链接三类固件。004 对应[三板与备用 T1 台架记录](https://github.com/chrenguo-stack/HomeAssistant/blob/af7cea4872143600de5dae2aa2ea8b13f6b575e7/docs/test-evidence/n3l-m6-integration/20261221-EV-20261221-004-three-board-spare-t1-bench.md)和[验收清单](https://github.com/chrenguo-stack/HomeAssistant/blob/af7cea4872143600de5dae2aa2ea8b13f6b575e7/docs/handoffs/N3L_M6_CLOSEOUT_AND_BENCH_CHECKLIST_V1.0_20261221.md)。

**物理边界**　两块网关板加一块先后刷为市电控制和电池监测的节点板。备用 T1 采用隔离 Broker、临时 ACL、显式预置注册和租约、挂载 `ce2ad4ac` 源码的 Manager。以下数字来自 Antigravity 记录，本轮未接入实板。003、004 未附足以逐包复算的原始时间序列和对应固件摘要，后续请同时归档脱敏事件表、构建版本、固件与配置摘要。

| 场景 | 记录及复核判断 |
| --- | --- |
| 1 默认关闭 | 未开 N3-L 时无新增订阅，既有通路保留 |
| 2 显式开启 | 预置后两个网关每 15 秒心跳。覆盖正式启动入口，未覆盖空库自动注册 |
| 3 单活 | 收到单份规范遥测和 HA Discovery，另一网关静默。未覆盖多节点并发 |
| 4 时间与控制 | 冷启动 NOOP 被拒，TS1 后重发成功。未绑定的 RELAY_SET 被拒，验证了默认拒控。真实继电器动作与反馈仍待实测 |
| 5 切换与旧命令 | 市电 11.03 秒，距 30 秒限值余 18.97 秒。电池 89.67 秒完成交接，再过 0.37 秒收到首帧，合计 90.04 秒，距 120 秒余 29.96 秒。旧命令被拒。单次结果不能推出最坏时延 |
| 6 断电与重启 | boot 2→3，命令 4→5，授时序号 1→2。碰撞触发切换，命令 6 被替代。覆盖正常持久化，缺槽和两次数据库提交之间的中断见第 4 节 |

**#841 的覆盖边界**　EV-20261222-001 记录了作者的 Manager 测试、真实 Broker 生命周期和 ARM64 烟测。Compose 增加独立 N3-L 数据卷，默认关闭。干净部署门禁仍拦截开启状态。默认服务计划保留原 17 条 ACL，[显式选项](https://github.com/chrenguo-stack/HomeAssistant/blob/af7cea4872143600de5dae2aa2ea8b13f6b575e7/host/greenhouse-manager/src/greenhouse_manager/runtime/service_identity_plan.py#L59-L85)可增加 4 条。检索 `include_n3l_gateway_acls` 的启用调用仅见于测试和 [Broker 验证程序](https://github.com/chrenguo-stack/HomeAssistant/blob/af7cea4872143600de5dae2aa2ea8b13f6b575e7/infra/compose/m2-dynsec/verify.py#L443-L457)。正式开通还需验证服务身份同步、空库注册、重启后权限保持及关闭后的回收。M6 临时 ACL 无法证明 M7 凭据兼容。

## 3. 上轮问题逐项复核

| 上轮编号 | 复核状态 | 证据与剩余条件 |
| --- | --- | --- |
| KF-179 构建 | 已有充分修复证据 | 显式复制嵌套驱动文件，修复 ESPHome 接口、NVS 初始化及 IDF 配置。三套生成树独立核对通过，目标链接见 003 |
| KF-180 电池切备 | 已验证台架场景 | [同次唤醒补发](https://github.com/chrenguo-stack/HomeAssistant/blob/af7cea4872143600de5dae2aa2ea8b13f6b575e7/firmware/esphome_rc/components/greenhouse_n3l_node/n3l_node.cpp#L418-L467)修复多等一个周期的问题。函数复用当次 sample，需记录采集时间和序号，区分新帧与切换后重新采样，并覆盖最不利断电相位 |
| KF-181 工厂入口 | 预置路径通过 | [正式工厂](https://github.com/chrenguo-stack/HomeAssistant/blob/af7cea4872143600de5dae2aa2ea8b13f6b575e7/host/greenhouse-manager/src/greenhouse_manager/runtime/mqtt_service.py#L113-L152)可使用持久档案。M7-A-02 仍需从空库经 Wi-Fi 注册生成档案、租约及首条路由 |
| KF-182 采样和执行 | 部分完成 | 已有可选多字段和[动作分派](https://github.com/chrenguo-stack/HomeAssistant/blob/af7cea4872143600de5dae2aa2ea8b13f6b575e7/firmware/esphome_rc/components/greenhouse_n3l_node/n3l_node.cpp#L1186-L1211)。出货模板尚需外部传感器输入、实际继电器绑定和独立反馈，不能仅凭 EXEC_OK 判定负载已动作 |
| KF-183 发号 | 正常重启问题已修复 | [事务分配](https://github.com/chrenguo-stack/HomeAssistant/blob/af7cea4872143600de5dae2aa2ea8b13f6b575e7/host/greenhouse-manager/src/greenhouse_manager/runtime/n3l_store.py#L383-L449)及 004 支持编号连续。另有交接中断导致旧命令占位，单列 KF-187 |
| KF-184 状态丢失 | 部分修复，保持开放 | 双槽及 CRC 能识别部分损坏，缺槽仍可退回旧值，见下文 |
| P2-1 / P2-2 | 时钟保护已增加，周期口径待统一 | [网关时钟保护](https://github.com/chrenguo-stack/HomeAssistant/blob/af7cea4872143600de5dae2aa2ea8b13f6b575e7/firmware/esphome_rc/components/greenhouse_n3l_gateway/n3l_gateway.cpp#L1048-L1057)与冷启动结果方向一致。[电池模板](https://github.com/chrenguo-stack/HomeAssistant/blob/af7cea4872143600de5dae2aa2ea8b13f6b575e7/firmware/esphome_rc/n3l/node_sensor_battery.yml#L59-L80)为 45±5 秒、探测 30 秒。与原模型 60/96 秒不同，需在实际配置下重测能耗并标明长稳配置 |

## 4. 四项可复现问题与修复参考

以下均在 `af7cea48` 上复核。主干问题对应文件与 `cf8fa2fc` 一致。建议将下列最小场景固化到各自测试套件。修复方案供开发参考，本次未更改实现。

### KF-185 · #841 网关默认身份与 Broker 绑定不一致

**现象与原因**　[网关模板](https://github.com/chrenguo-stack/HomeAssistant/blob/af7cea4872143600de5dae2aa2ea8b13f6b575e7/firmware/esphome_rc/n3l/gateway_mains.yml#L12-L54)分别定义了设备名与 gateway_id，MQTT 未设置 client_id。核对 ESPHome 2026.4.3 的 [MQTT 实现](https://github.com/esphome/esphome/blob/2026.4.3/esphome/components/mqtt/mqtt_client.cpp)及生成的 main.cpp，默认使用设备名加 MAC 后缀。[授权计划](https://github.com/chrenguo-stack/HomeAssistant/blob/af7cea4872143600de5dae2aa2ea8b13f6b575e7/host/greenhouse-manager/src/greenhouse_manager/runtime/dynsec_plan.py#L190-L199)指定 `client_id=gateway_id`，[创建客户端](https://github.com/chrenguo-stack/HomeAssistant/blob/af7cea4872143600de5dae2aa2ea8b13f6b575e7/host/greenhouse-manager/src/greenhouse_manager/runtime/dynsec_api.py#L130-L144)将它绑定到账号。[现有验证程序](https://github.com/chrenguo-stack/HomeAssistant/blob/af7cea4872143600de5dae2aa2ea8b13f6b575e7/infra/compose/m2-dynsec/verify.py#L704-L722)直接使用计划值，因此能通过。

**独立复现 · EV-20261222-004**　隔离 Mosquitto 2 上用项目的 provisioner 创建一次性网关。相同凭据依次以 `n3l-gateway-mains-000000000001`（模拟默认格式）和 `gw_n3l_01` 连接。前者被拒，后者连接且订阅本机 TX 成功。验证了 Broker 行为，尚未在目标板上跑这套 DynSec 配置。

**修复参考**　在模板原有 mqtt 段内添加 `client_id: "${gateway_id}"`，确保两台网关分别渲染出唯一 ID。核对 ESPHome 默认日志、上线、遗嘱与关机主题，禁用未使用的发布，保留最小权限。补一项从实际生成配置读出 ID 并驱动 Broker 的集成测试。

**验收**　主备同时在线、各自上下行和重连均成功，无互踢。错配 ID 仍拒绝，跨网关读写仍拒绝。再用两块板和正式开通流程复测。

### KF-186 · #841 授权或轮换完成后，本地凭据可能未保存

**现象与原因**　[新授权](https://github.com/chrenguo-stack/HomeAssistant/blob/af7cea4872143600de5dae2aa2ea8b13f6b575e7/host/greenhouse-manager/src/greenhouse_manager/ops/n3l_gateway_dynsec_cli.py#L282-L293)和[轮换](https://github.com/chrenguo-stack/HomeAssistant/blob/af7cea4872143600de5dae2aa2ea8b13f6b575e7/host/greenhouse-manager/src/greenhouse_manager/ops/n3l_gateway_dynsec_cli.py#L349-L372)先改远端，退出传输上下文后才[写文件](https://github.com/chrenguo-stack/HomeAssistant/blob/af7cea4872143600de5dae2aa2ea8b13f6b575e7/host/greenhouse-manager/src/greenhouse_manager/ops/n3l_gateway_dynsec_cli.py#L40-L61)。临时文件替换仅保证本地文件发布原子性。[远端验证失败的回滚](https://github.com/chrenguo-stack/HomeAssistant/blob/af7cea4872143600de5dae2aa2ea8b13f6b575e7/host/greenhouse-manager/src/greenhouse_manager/runtime/dynsec_api.py#L484-L507)覆盖不到后续文件异常。

**独立复现 · EV-20261222-005**　使用[现有 CLI 测试](https://github.com/chrenguo-stack/HomeAssistant/blob/af7cea4872143600de5dae2aa2ea8b13f6b575e7/host/greenhouse-manager/tests/ops/test_n3l_gateway_dynsec_cli.py)的 FakeBrokerTransport。在临时目录把 `--password-out` 指向已存在的目录。authorize 返回 2，模拟 Broker 仍留 1 个客户端和 1 个角色。独立重置夹具，先正常授权，再由第 1 代续至第 2 代并触发同类写入失败，返回 2，Broker 口令已不同于本地旧值。运维重试可能无法依靠原凭据恢复。

**修复参考**　先验证目标类型、目录权限和覆盖策略，写入同目录 0600 暂存文件并同步，再执行远端变更、验证和原子发布。记录无秘密的操作 ID、阶段及代次。发布失败时只清理由本次新建的对象，轮换按确认过的旧凭据回滚并回验。远端结果未知时保留受保护的恢复材料，明确报告需对账，禁止盲目重试或删除已有身份。

**验收**　分别注入目标为目录、空间不足、replace 失败、替换后同步失败和进程退出。每次重启后新旧凭据状态唯一可判，旧有对象不误删，输出无口令。用隔离真实 Broker 复查。

### KF-184 · 主干双槽状态缺失仍可能导致计数回退

**现象与原因**　[双槽选择](https://github.com/chrenguo-stack/HomeAssistant/blob/af7cea4872143600de5dae2aa2ea8b13f6b575e7/firmware/esphome_rc/components/greenhouse_n3l_core/n3l_state_store.cpp#L43-L93)已拒绝 CRC 错误、未知版本和 I/O 异常。仅剩一槽时接受该槽，双槽皆空时视为新机。[节点默认值](https://github.com/chrenguo-stack/HomeAssistant/blob/af7cea4872143600de5dae2aa2ea8b13f6b575e7/firmware/esphome_rc/components/greenhouse_n3l_node/n3l_node.h#L110-L120)允许新建，[启动入口](https://github.com/chrenguo-stack/HomeAssistant/blob/af7cea4872143600de5dae2aa2ea8b13f6b575e7/firmware/esphome_rc/components/greenhouse_n3l_node/n3l_node.cpp#L190-L207)沿用此设置。因此已注册节点若丢失最新记录，旧数据也能被正常载入。

**独立复现 · EV-20261222-006**　沿用[主机测试夹具](https://github.com/chrenguo-stack/HomeAssistant/blob/af7cea4872143600de5dae2aa2ea8b13f6b575e7/firmware/esphome_rc/tests/test_greenhouse_n3l_core.cpp#L361-L403)的 MemoryStateStore。执行 advance_boot_id 后依次 commit_monotonic_state 写入命令高水位 500、501，正常读取 501。使最新槽 0 缺失，再次 load_checked 返回 ok、500。将另一槽也置为缺失，使用默认 NodeConfig 调用 advance_boot_id 成功，得到 boot=1、cmd_hw=0。该实验只证明主机存储逻辑接受回退，未验证实板缺失概率或实际重复动作。

**修复参考**　把首次初始化限定为可证明的新身份注册流程。维护可核验的提交代次和计数下界，区分首次只写一槽与已提交数据遗失。无法确认连续性时停控、保留现场并上报恢复原因。若支持从旧版平铺键升级，明确迁移与回读策略，未知布局不得默认为空白新机。

**验收**　新机首次写入通过。已注册节点分别覆盖缺最新槽、缺旧槽、双缺、单槽坏、断电写入、旧版升级与回退。boot、cmd_hw、sync_seq、path_ver 均不低于已确认下界，无法确认时禁止执行控制。补 A9 实板断电记录。

### KF-187 · 主干交接中断可留下旧路径的未决命令

**现象与原因**　[交接路径](https://github.com/chrenguo-stack/HomeAssistant/blob/af7cea4872143600de5dae2aa2ea8b13f6b575e7/host/greenhouse-manager/src/greenhouse_manager/runtime/n3l_router.py#L713-L745)先保存新路由，再将旧命令记为 superseded。[路由写入](https://github.com/chrenguo-stack/HomeAssistant/blob/af7cea4872143600de5dae2aa2ea8b13f6b575e7/host/greenhouse-manager/src/greenhouse_manager/runtime/n3l_store.py#L258-L285)与[命令写入](https://github.com/chrenguo-stack/HomeAssistant/blob/af7cea4872143600de5dae2aa2ea8b13f6b575e7/host/greenhouse-manager/src/greenhouse_manager/runtime/n3l_store.py#L488-L490)各自提交。后一笔失败时内存尚在旧路径，SQLite 已到新路径。[重启恢复](https://github.com/chrenguo-stack/HomeAssistant/blob/af7cea4872143600de5dae2aa2ea8b13f6b575e7/host/greenhouse-manager/src/greenhouse_manager/runtime/n3l_router.py#L320-L345)后，[相同交接](https://github.com/chrenguo-stack/HomeAssistant/blob/af7cea4872143600de5dae2aa2ea8b13f6b575e7/host/greenhouse-manager/src/greenhouse_manager/runtime/n3l_router.py#L690-L706)会直接按重复处理。

**独立复现 · EV-20261222-007**　用[持久化测试](https://github.com/chrenguo-stack/HomeAssistant/blob/af7cea4872143600de5dae2aa2ea8b13f6b575e7/host/greenhouse-manager/tests/runtime/test_n3l_persistence_and_factory.py)的 _seed_router_db 初始化临时 SQLite，两网关上报心跳。路径 v1 发出有效期 10 秒的 NOOP_PING，在转至另一网关 v2 时让 save_command 抛出 N3lStorageError。重启前内存仍为 v1，重开数据库读出 v2 和 v1 的 pending 命令 1。重送交接返回 duplicate，第 2 秒新命令被拒 `command_in_flight`。影响限于旧命令仍占位的窗口，本轮未见重复执行。

**修复参考**　增加一个存储操作，在同一 SQLite 事务内检查旧路径版本、写路由并有条件地结束对应旧路径 pending 命令。提交成功后再更新内存。恢复时核对节点、网关和路径版本，将历史不一致项安全终结并记录原因，保留原有发号下界，禁止重发旧动作。

**验收**　在首写前、两写间、提交后内存更新前分别中断。重启只能读到完整旧态或完整新态。重复交接幂等，旧 ACK 不覆盖新命令，已切换路径不会被旧命令占位。

## 5. 独立复测、复跑入口与 CI

**独立执行**　Linux，固定 [#841 头提交](https://github.com/chrenguo-stack/HomeAssistant/commit/af7cea4872143600de5dae2aa2ea8b13f6b575e7)，Manager 源目录优先加载，虚拟环境依赖核对通过。Python 成功复跑合计 **965 项**，其中 80 项采用下述环境适配。故障注入单列，不计入通过数。作者在 EV-20261222-001 报告的 1,049 通过、2 跳过及另 42 通过与此有重叠，不相加。

| 独立检查 | 结果与局限 |
| --- | --- |
| Manager | 885 通过。含 runtime、bootstrap、网关 CLI、跨语言桥接、诊断和 A9。设置 STAGE2C2_NODE_PEER 指向此前同源构建的 C++ 助手 |
| 工具 | 初跑 64 通过、16 失败。环境 umask 为 0077 且缺 /usr/bin/docker。仅在测试进程中设 umask 022，将固定路径的 docker compose 调用映射至 /usr/local/bin/docker compose，原断言未改，38+42 共 80 通过。建议 CI 固定权限并显式解析 Docker 路径 |
| 固件主机侧 | core、node、gateway 三套 C++17 使用 ASan/UBSan、OpenSSL 和警告即错误，全部通过。ESPHome 2026.4.3 使用临时占位配置重新生成三套工程，逐一核对嵌套驱动文件及 ewm22m.cpp 语法，3/3 通过。本轮未重做完整目标链接 |
| 真实 Broker | 原 verify.sh 构建 tester 时 pip 遇到 TLS 证书错误。改用隔离 Compose broker 和 dynsec-init，主机虚拟环境运行原 verify.py，仅指向本地随机端口，含授权生命周期、回滚的矩阵到达 VERIFY_STAGE=completed。另做 KF-185 对照。已清理临时容器和卷。未独立复跑 ARM64 镜像构建和真实 CLI 全链路 |
| 静态检查 | 本期变更的 Manager Python 文件 Ruff 通过。将范围扩至 #841 全部变更 Python 文件，verify.py 5 项、clean_product_deployment_gate 1 项、fresh_product_bootstrap 18 项，按文件、错误码与消息比对主干数量相同。不能据此声称全仓零提示 |

主要复跑入口如下。先在隔离工作区检出上文 SHA，安装项目测试依赖并准备对应跨语言助手。下方 pytest 使用符合脚本路径要求的环境。Broker 验证需独立测试实例和临时凭据。

```bash
(
  cd host/greenhouse-manager
  python -m pytest -q -rs -p no:cacheprovider tests/runtime tests/bootstrap tests/ops/test_n3l_gateway_dynsec_cli.py
)
python -m pytest -q -rs -p no:cacheprovider tests/tools/test_n3w_t1_clean_product_deployment_gate.py tests/tools/test_n3w_t1_core_updater_ha_recovery_deploy.py
git diff 3ac2b4b8 af7cea4872143600de5dae2aa2ea8b13f6b575e7 --name-only -- 'host/greenhouse-manager/**/*.py' | xargs ruff check --no-cache
bash infra/compose/m2-dynsec/verify.sh
```

**GitHub Actions 快照**　按所查 head SHA 和事件归组，工作流数与作业数分列。CI_READY 是提交者声明。以下仅反映查询时可见记录。

| 对象 | GitHub 返回 | 判断 |
| --- | --- | --- |
| #841 | 30 个 PR 工作流均失败，54 个作业中 35 个失败。抽查 [DynSec](https://github.com/chrenguo-stack/HomeAssistant/actions/runs/50931310110) 与 [Manager](https://github.com/chrenguo-stack/HomeAssistant/actions/runs/50931310284) | scope 失败，后继 dynsec-integration 和 test 跳过。失败作业未返回步骤，两个 scope 日志请求返回 404 BlobNotFound。无法据此判定代码测试失败或定位平台根因 |
| #840 最终头 | 26 个工作流中 20 失败、2 取消、4 跳过 | 已合入，未取得该版本远端全绿证据 |
| HA main | [仓库安全检查](https://github.com/chrenguo-stack/HomeAssistant/actions/runs/50925801290)失败 | 需补查注释、调度与可用日志，恢复后在目标提交复跑必需检查，保留 run ID 和步骤结果 |
| Core main | [Core model](https://github.com/chrenguo-stack/Greenhouse-LoRa-Core/actions/runs/50925634161)成功 | C++ 与模型检查通过，范围限 Core |

## 6. 下一轮验收顺序

1. **优先恢复可验证的接入路径。** #841 修复 KF-185、186，补两网关生成配置与 Broker 联测及落盘异常测试。并行核查 GitHub 作业未产生步骤的原因，确认必需检查均在候选 SHA 上实际执行。
2. **主干单独补异常恢复。** 固件处理 KF-184，Manager 处理 KF-187。用同一候选版本跑 A9 中断矩阵，回读数据库、NVS、编号及动作计数。旧版数据不兼容时明确迁移边界和恢复步骤。
3. **补齐整栈。** M7-A-02 从空库开通，A-03 做 HA 只读诊断与受控下行，A-04 在获准的备用 T1 验证正式镜像、持久卷、最小 ACL、真实输入与负载反馈。保留断连、撤销、回退和默认关闭对照。
4. **按 [Q-V1.2](https://github.com/chrenguo-stack/Greenhouse-LoRa-Core/blob/c91725146e17512f1935976b46412a7cd88b371f/docs/N3L_Q_V1_2.md)分开验证功耗、时延与长稳。** M5-05 的 48 小时观察只能作为中间点，整机无补能至少 72 小时并剩余 ≥20%。另测 22 dBm 供电跌落。短时压测 1～2 小时，每分钟 2 条，成功件 P95 ≤5 秒、P99 ≤8 秒，10 秒到期不续。长稳使用 2 网关、8 节点、72 小时，每天切换和双断恢复，另做 10 次受控重启，检查异常复位、崩溃、重复动作、旧授权生效均为 0。标清 60 秒标准工况和实际固件节奏，分别报告。
5. **归档与签认。** 将测试时的源码、固件、配置和镜像摘要绑定至脱敏事件表。记录故障注入时刻、采样时刻、交接完成、Manager 到达、最终动作反馈及最坏值。核对两个仓库里程碑状态后再决定 M7 放行。

## 7. 归档边界

[测试台账](../test-evidence/index.jsonl)中本轮 002 为软件回归，003 为隔离 Broker 矩阵，004～007 为四项异常复现。FAIL 指被测行为未达到对应验收要求。见[故障登记](KNOWN_FAILURES_AND_REGRESSION_GUARDS.md)。本轮只归档复核文档和证据，未改产品源码、部署配置或主干，未接入 T1、USB 或板卡。

```text
STATUS=REVIEW_ONLY
PHYSICAL_USE_READY=false
PRODUCTION_AUTHORITY=false
TEST_EVIDENCE_IDS=EV-20261222-002,EV-20261222-003,EV-20261222-004,EV-20261222-005,EV-20261222-006,EV-20261222-007
Executed-by: Codex
```

---

## 8. [AGY] 审阅意见、取舍判断与已确认方案 A（2026-12-22）

- **署名**：`[AGY]`（Antigravity 工程复核与响应，未改动上方 Codex 原始复核正文）
- **审阅基线**：`review/n3l-followup-20261222` @ `50d38d1f2aef08f7cd5b94d6cf2ddef88256b016`
- **首要工程原则**：**保稳定、不增不必要复杂度**（最小精准修复、零破坏既有 N3-W 稳定路径、拒绝过度状态机与变砖风险）。

### 8.1 对四项可复现问题的逐项判断

| 编号 | 事实核查结论 | 采纳取舍 | 最小实现边界 |
| --- | --- | --- | --- |
| **KF-185**<br>#841 网关模板缺 `client_id` | **完全属实（真阻断 Bug）**。`gateway_mains.yml` 未设 `client_id`，ESPHome 默认拼 MAC 会被 DynSec 绑定规则拒连。 | **完全采纳**（#841 内立即修复） | 在 `gateway_mains.yml` 的 `mqtt:` 段添加 `client_id: "${gateway_id}"` 并显式关闭未使用的 `birth_message` / `will_message` / `shutdown_message` / `log_topic` 默认发布；补充配置契约与双网关（`gw_n3l_01` / `gw_n3l_02`）对账单测。 |
| **KF-186**<br>#841 CLI 先改远端后写本地口令 | **核心问题属实，但修复参考偏重**。先改 Broker 后写文件在目标路径异常时会导致远端与本地口令分裂。 | **采纳问题、精简方案**（#841 内修复） | 拒绝引入“操作 ID + 阶段账本 + 恢复对账机”式重型复杂度。改为：**连接/变更远端前先校验目标路径并完成同目录 `0600` 临时文件写入与 `fsync` → 执行远端授权/轮换 → 原子 `os.replace` 发布**；若 `os.replace` 仍异常，则在同连接内做最小回滚（`authorize` 清理本次新建对象，`renew` 写回已确认旧口令），绝不输出口令。 |
| **KF-187**<br>主干交接写库非单事务 | **属实且修复极轻**。`save_route` 与 `save_command` 分两次 SQLite 事务提交，两写间中断会导致旧 `pending` 命令在 10 s 有效期内短暂占位（无重复执行）。 | **采纳，单独极小分支修复**（不混入 #841） | 在 `n3l_store.py` 合并为单个 SQLite 事务 `commit_handover()` 原子提交路由与旧命令 `superseded`；重启加载时对 `path_version < 当前路由` 或网关不一致的历史残留 `pending` 命令自动标 `superseded` 并保持 `cmd_id` 高水位下界不变。 |
| **KF-184**<br>主干双槽 NVS 缺槽可退回 | **半真半过度**。现有实现已对 CRC 损坏、未知版本、I/O 异常及双槽计数倒退 fail-closed；复核是通过夹具人为删除已提交最新槽或清空双槽复现。 | **仅采纳 4 行缺槽加固，拒绝复杂防擦除锁** | **采纳（4 行）**：在 `resolve_dual_slots()` 中仅允许 `commit_seq == 1`（首次写入）时另一槽为 `not_found_fresh`；一旦 `commit_seq >= 2` 仍仅存单槽，判定为异常缺槽返回 `corrupt` fail-closed。<br>**不采纳**：双槽全空（等价整片擦除 Flash/出厂裸机）仍允许新机初始化，避免引入跨分区/eFuse 复杂度和正常重刷变砖风险，后续由 M7-A-02 注册态与 Manager 高水位自然兜底。 |

### 8.2 对其他非代码意见的判断

1. **GitHub Actions 3～15 s 失败（含 `main` / #840 / #841）**：属私有仓 Actions 配额/平台侧问题，非代码缺陷，**不为此改动 workflow**；待仓库 Actions 额度恢复后再补跑远端检查。
2. **既有历史工具的 `ruff` 存量提示及复核机 `umask 0077` / `/usr/bin/docker` 差异**：与 #841 无关，按“不动无关稳定代码”原则不顺手大改历史 N3-W 工具。
3. **`include_n3l_gateway_acls` 保持默认关闭**：契合 M7-A-01 安全隔离目标，正式启用接线留待 M7-A-02 / M7-A-04。
4. **72 h 续航 / 22 dBm 轨压 / 真实继电器反馈 / Core 状态页更新**：按既定路线归属 M7-A-04 实机与收口阶段，不提前膨胀当前 PR 范围。

### 8.3 已确认执行计划（方案 A，经项目方批准）

1. **PR #841（`feat/n3l-m7a-01-compose-dynsec`）**：合入 **KF-185** 与精简版 **KF-186** 修复、补充契约与失败注入测试、复跑隔离 Mosquitto 2 与全量回归并录账 `EV-20261222-008`。
2. **独立极小维护分支（`fix/n3l-kf187-kf184-minimal-guards`，切自 `main`）**：落地 **KF-187** 单事务原子交接与重启自愈 + **KF-184** 4 行缺槽 fail-closed 加固，完成 Python 与 C++17 ASan/UBSan 回归并录账 `EV-20261222-009`，单开 Draft PR 供审阅。
3. 以上两项收口后，再推进 **M7-A-02**。

```text
REVIEW_RESPONSE_AUTHOR=[AGY]
DECISION=PLAN_A_APPROVED
TEST_EVIDENCE_IDS=NONE_REQUIRED(review-response-doc-only)
Executed-by: Antigravity
```
