# 温室环境监测系统｜N3-L 一周开发与独立复核报告

**2026-12-19 · Codex 工程复核 · 供项目负责人和开发团队审阅**

> **建议保留 #840 草稿，继续无板修复，暂缓 M6 实板联调及合并。** 本周最有价值的交付是跨批次无线模组适配、三板切备记录，以及能够跨 C++ 和 Python 重放的主机测试。复核发现，M6 产品模板缺少构建所需的头文件，实际启动链没有加载测试中预置的注册信息，电池节点向备网关发送首条新采样也已超时。三项都有可复查的观测结果。

`STATUS=REVIEW_ONLY` · `PHYSICAL_USE_READY=false` · `PRODUCTION_AUTHORITY=false`

[直接查看六项修复参考与回归用例](#7-修复参考)

## 1. 本周完成到了哪一步

| 交付 | 复核判断 | 管理含义 |
| --- | --- | --- |
| Core M4 | Q-V1.2 无板阶段 6/6 的主机依据可重现。Q-V1.1 原线保留 5/6 暂缓结论 | 按版本分别看待验收，保留原负对照 |
| M5 台架 | 仓库记载 5/6。三板市电切备 19.80 秒，电池切备按唤醒周期估算上界 63.3 秒 | 认可为隔离台架的历史证据。整机电池试验仍延期 |
| M6 产品 | 契约、主机状态机和模拟链路有实质进展。实际构建、注册、传感器、控制及恢复仍有缺口 | 先解决下文 6 项 P1，再评审 M6-08。暂不新增完成分 |
| N3-W | #838 记录远端授时欠项，固件逻辑未变 | 保持 KF-178 延后，避免与 N3-L 的 TS1 成果混算 |

按[总体规划权重](https://github.com/chrenguo-stack/Greenhouse-LoRa-Core/blob/563ab22c550ef457c48c30e5567cbe4c441b91c3/docs/N3L_MASTER_PLAN.md#L20-L33)，M1～M4 合计 40%，M5 占 15%，故 **40% + 15% × 5/6 = 52.5%**。这是 [Core 分支登记值](https://github.com/chrenguo-stack/Greenhouse-LoRa-Core/blob/563ab22c550ef457c48c30e5567cbe4c441b91c3/docs/N3L_CURRENT_STATE.md)，只表达工程工作包进度。#840 写到 M6-07，仍须逐项满足退出条件。该比例不能预测交付日期或现场可靠性。

## 2. 审查范围与去重

冻结窗口为 **2026-12-12 14:36 至 12-19 14:36 UTC**，北京时间两端均为 22:36，连续 168 小时。按 GitHub PR 更新时间筛选，按 Git 提交者时间和 SHA 核对。检查两仓主线、窗口内 PR 的头提交与 Actions，并检查 Core 全部分支。产品仓聚焦主线及这些 PR 的分支，不计未提 PR 的其他私有分支、设备本地变更或聊天记录。独立 Issue 同窗查询未见更新。附录列出全部 40 个 PR 的固定版本与运行记录。

| 仓库 | main 快照 | 窗口内 PR | 去重结果 |
| --- | --- | ---: | --- |
| 私有 [HomeAssistant](https://github.com/chrenguo-stack/HomeAssistant/tree/9974f3375098108eb032a5eda3ce6ccfd1ad33b2) | `9974f337`，窗内 0 提交 | 3 个开放，含 1 个草稿 | #838 独立 1 次，#839 13 次，#840 追加 4 次，共 18 次 |
| 公开 [Greenhouse-LoRa-Core](https://github.com/chrenguo-stack/Greenhouse-LoRa-Core/tree/335cf084c0813a841651e89323bfac3a4a8963a2) | `335cf084`，窗内 0 提交 | 37 个开放 | 全部分支共 99 次。#49 祖先链含窗内 95 次，其余 4 次来自交接和协作文档旁支 |

- 共 **117 个不同提交**，两仓在窗口内均无合并。标题带 `[AGY]` 的 PR 有 10 个（Core #40、#44～49 及产品 #838～840）。按 `Executed-by: Antigravity` 尾标仅计 33 次（Core 16，产品 17），#838 标题有标识但提交无此尾标。剩余贡献按历史保留，不推定执行人。
- Core 的[周内候选差异](https://github.com/chrenguo-stack/Greenhouse-LoRa-Core/compare/fb4657694af2807af2ea950de51c5fcfbc76b5ab...563ab22c550ef457c48c30e5567cbe4c441b91c3)为 138 个文件，+13,555 / −7。#43 是 #49 的祖先，[#43 至 #49](https://github.com/chrenguo-stack/Greenhouse-LoRa-Core/compare/04307e69e38434bd9aea14515908edea4e06c92c...563ab22c550ef457c48c30e5567cbe4c441b91c3) 增加 15 次提交，23 个文件，+2,447 / −4。#49 对 main 的 109 次提交包含窗口前历史。#21、#40 和 `docs/core-01-handoff` 的原提交未全部进入 #49，部分内容已在后续文档中承接。R09 集成前需核对内容，避免按编号逐个合并。
- 产品 [#839 增量](https://github.com/chrenguo-stack/HomeAssistant/compare/9974f3375098108eb032a5eda3ce6ccfd1ad33b2...d03b7d78b33ffa782528e574377c78c065cb5109) 13 个文件、+1,871 行。[#840 增量](https://github.com/chrenguo-stack/HomeAssistant/compare/d03b7d78b33ffa782528e574377c78c065cb5109...3ac2b4b8852185ad4688cc3533f5f8778efbbbf1) 44 个文件、+13,435 行，基线正是 #839。两段合计 56 个路径、+15,306 行，共用证据索引。#840 未触及 `f1_0_rc2/`、M5 台架目录和 `dynsec_plan.py`。[#838](https://github.com/chrenguo-stack/HomeAssistant/pull/838/files) 独立增加 2 个文档、48 行。#835～837 和 Core #12 早于起点，不计入。
- 方法覆盖全部 PR 元数据、各头提交的 CI、累计差异与关键路径源码，逐段抽查核心逻辑和测试断言。没有逐行审计 117 次提交的每个中间版本。线下实测采用已提交的脱敏记录，未连接 T1、USB、实板或生产服务。

## 3. 从模拟到实板的证据链

### Core 设计演进

| 阶段 | 产生的证据 | 复核意见 |
| --- | --- | --- |
| #13～19 | 模拟收尾、C++17 核心、编解码、选路、事务、跨语言差异测试 | 主机可独立构建。保留了旧路径、重复消息和中断恢复对照 |
| #20～30 | 总计划、ACK 分发、时钟与计数、采样兼容、混合负载、转发来源与撤销 | 前期评审暴露资源和接替预算不足。后续阶段持续保留反例 |
| #31～39 | 持久采样、存储成本、唤醒等待、节点规模从高负载组收敛到双网关八节点、按角色核算 | [Q-V1.1 复审](https://github.com/chrenguo-stack/Greenhouse-LoRa-Core/blob/563ab22c550ef457c48c30e5567cbe4c441b91c3/docs/DESIGN_06_Q11_REVIEW.md) 的暂缓有依据。传输加倍时电池通信 1.346 Wh/日，超过原参考值 |
| #40～43 | 执行体归属、双端撤销、持久接收确认、回执窗口 | 可选高可靠采样路径仍可回归。控制侧的唯一确认、到期和撤销约束继续有效 |
| #44～47 | CR-02、TS1、轻量采样和分角色供电、[无板出口复审](https://github.com/chrenguo-stack/Greenhouse-LoRa-Core/blob/563ab22c550ef457c48c30e5567cbe4c441b91c3/docs/DESIGN_06_QV12_REVIEW.md) | Q-V1.2 允许周期采样偶发缺失，保留对控制动作的严格要求。控制节点市电常听，纯监测节点使用无线模组休眠 |
| #48～49 | EWM22M 驱动、三板证据、跨批次参数清零 | [上游实现](https://github.com/chrenguo-stack/Greenhouse-LoRa-Core/blob/563ab22c550ef457c48c30e5567cbe4c441b91c3/src/ewm22m.cpp#L200-L214)及单测已核对。产品 [core-pin](https://github.com/chrenguo-stack/HomeAssistant/blob/3ac2b4b8852185ad4688cc3533f5f8778efbbbf1/protocols/lora/core-pin.json) 只锁定并同步驱动两文件，其他主机模型需在产品端重新证明 |

[Q-V1.2 主机结果表](https://github.com/chrenguo-stack/Greenhouse-LoRa-Core/blob/563ab22c550ef457c48c30e5567cbe4c441b91c3/docs/DESIGN_06_QV12_RESULTS.csv)显示，2 小时压测每组 240 条控制，传输加倍时 P95 为 2.90 秒、P99 为 5.75 秒。72 小时模拟在线样本 33,968/34,320（98.97%），控制确认 426/432（98.61%），未知与过期各 3 条（各 0.69%）。未知率距 0.75% 上限仅约 0.06 个百分点，多 1 条即超标。持久提交由旧对照 155,614 降至 1,302，两组控制负载也从 8,640 改为 432，不能把全部下降归因于单一算法优化。

### M5 台架与 N3-W 旁线

依据[台架记录](https://github.com/chrenguo-stack/Greenhouse-LoRa-Core/blob/563ab22c550ef457c48c30e5567cbe4c441b91c3/docs/M5_BENCH_PLAN.md)、[产品交接](https://github.com/chrenguo-stack/HomeAssistant/blob/d03b7d78b33ffa782528e574377c78c065cb5109/docs/handoffs/N3L_M5_TO_M6_HANDOFF_V1.0_20261217.md)及[原始证据索引](https://github.com/chrenguo-stack/HomeAssistant/blob/3ac2b4b8852185ad4688cc3533f5f8778efbbbf1/docs/test-evidence/index.jsonl)。#49 正文仍写两板 3/6、47.5%，#839 正文列四套模板。最终提交和证据已更新为三板、5/6 和五个 YAML，含备用网关。以固定版本为准。

| 证据 | 可以支持 | 尚不能支持 |
| --- | --- | --- |
| EV-20261214-001、EV-20261217-001/003 | 无天线禁发、Mode 2 读写、Mode 3 休眠 ≥490 秒。电压读数 3.29 V / 4.68 V | 万用表读数无法覆盖高功率瞬态压降。保持 10 dBm，22 dBm 留待 M7 |
| EV-20261217-001/002 | 稳态 16/16。110 分钟压力窗口 649/663，少 14 条，约 97.89%。315 条已确认控制的 P50/P95/P99 为 816/832/2,784 ms | 压力窗口低于 98% 数值线约 0.11 个百分点，负载不同，不能直接判正常在线达标或失败。缺全部发起数和分类分母，无法从 315 条推出确认率 |
| EV-20261217-004/005 | 市电拔主后 18 秒切换、19.80 秒确认。电池唤醒后 3.3 秒内送达，按最坏再等 60 秒推算 ≤63.3 秒，后续 4/4 | 单次三板演示无法替代双网关八节点、不同故障相位和双断恢复统计 |
| EV-20261217-001/002/004 | 冷启动拒控、授时恢复、跨重启保留命令高水位、跨网关旧号未重复执行 | M6 使用不同代码和存储实现。未证明产品升级回退、命令未决恢复或实际执行器效果 |

**M5-05 仍未完成。** 3/3 唤醒冒烟只能证明短时收发。依据 [Q4](https://github.com/chrenguo-stack/Greenhouse-LoRa-Core/blob/563ab22c550ef457c48c30e5567cbe4c441b91c3/docs/N3L_Q_V1_2.md)，整机无补能至少 72 小时、余量至少 20%，需包含传感器、显示和 MCU。记录里的 48～72 小时安排不能把 48 小时当作通过条件。#838 所述的 N3-W [时间无效占位](https://github.com/chrenguo-stack/HomeAssistant/blob/caffa7efb0b0b345477832111c3763aeddcc485e/firmware/esphome_rc/f1_0_rc2/packages/display.yml#L342-L347)和[午夜 DLI 归零依赖](https://github.com/chrenguo-stack/HomeAssistant/blob/caffa7efb0b0b345477832111c3763aeddcc485e/firmware/esphome_rc/f1_0_rc2/packages/core.yml#L132-L144)与源码一致，仍需单独完成远端授时与跨日验收。

## 4. M6 独立审查发现

按[项目风险等级](https://github.com/chrenguo-stack/Greenhouse-LoRa-Core/blob/563ab22c550ef457c48c30e5567cbe4c441b91c3/docs/N3L_RISK_REGISTER.md)使用 P1 表示阻塞相应阶段出口，P2 表示须在后续目标前关闭。以下是候选分支缺陷或交付缺口。没有证据表明现场发生了误动作。`GREENHOUSE_N3L_ENABLED` [默认关闭](https://github.com/chrenguo-stack/HomeAssistant/blob/3ac2b4b8852185ad4688cc3533f5f8778efbbbf1/host/greenhouse-manager/src/greenhouse_manager/runtime/config.py#L369-L376)，建议保持。

| 优先级 | 编号 | 受影响交付 | 证据性质 |
| --- | --- | --- | --- |
| P1 | KF-179 | M6-01 / 08 三个固件的源文件打包 | 三套生成树均复现 |
| P1 | KF-180 | M6-05 电池切备超过 120 秒 | 原测试增加计时输出复现 |
| P1 | KF-181 | M6-02 / 04 注册、租约、初始路由 | 工厂入口与测试入口对照，辅以源码 |
| P1 | KF-182 | M6-03 / 06 实际采样和执行器 | 组件、模板及桥接程序对照 |
| P1 | KF-183 | M6-06 / 07 Manager 重启后的编号连续性 | 两次重建路由器复现，拒绝行为由源码推导 |
| P1 | KF-184 | M6-07 / 08 节点存储异常与回退 | 静态确认异常分支，未实机注入 |

### KF-179 · 配置和代码生成通过，驱动头文件未进入生成树

ESPHome 2026.4.3 对 `gateway_mains.yml`、`node_control_mains.yml`、`node_sensor_battery.yml` 均能完成配置校验和代码生成。逐一检查三个全新生成目录，均存在 [ewm22m.cpp](https://github.com/chrenguo-stack/HomeAssistant/blob/3ac2b4b8852185ad4688cc3533f5f8778efbbbf1/firmware/esphome_rc/components/greenhouse_n3l_core/ewm22m.cpp#L1)，均缺少 [greenhouse_lora/ewm22m.hpp](https://github.com/chrenguo-stack/HomeAssistant/blob/3ac2b4b8852185ad4688cc3533f5f8778efbbbf1/firmware/esphome_rc/components/greenhouse_n3l_core/greenhouse_lora/ewm22m.hpp)。只使用生成树预处理，全部在第一行报告 `No such file or directory`。[主机桥接编译](https://github.com/chrenguo-stack/HomeAssistant/blob/3ac2b4b8852185ad4688cc3533f5f8778efbbbf1/host/greenhouse-manager/tests/runtime/test_n3l_cross_lang_e2e.py#L20-L53)直接包含仓库组件目录，因此看不到该问题。

**固件负责人**应在保留上游摘要校验的前提下显式打包嵌套头文件，检查节点和网关的引用路径。验收应从全新生成目录构建三个 ESP32-C6 目标，保存实际编译结果和产物摘要。此次预处理已定位缺件，没有运行完整 ESP-IDF 交叉编译。

### KF-180 · 电池切备测到了交接，遗漏了第一条新样本

[Q3](https://github.com/chrenguo-stack/Greenhouse-LoRa-Core/blob/563ab22c550ef457c48c30e5567cbe4c441b91c3/docs/N3L_Q_V1_2.md)规定 120 秒内由备用路径首次送达新采样。[M5 台架](https://github.com/chrenguo-stack/HomeAssistant/blob/d03b7d78b33ffa782528e574377c78c065cb5109/firmware/esphome_rc/board_lab/n3l_m5_bench/components/n3l_ewm22m_bench/n3l_ewm22m_bench.cpp#L760-L799)确认备网关后立即发新样本。[M6 电池周期](https://github.com/chrenguo-stack/HomeAssistant/blob/3ac2b4b8852185ad4688cc3533f5f8778efbbbf1/firmware/esphome_rc/components/greenhouse_n3l_node/n3l_node.cpp#L407-L435)先发采样再探测，切换后直接结束本轮。现有[时限断言](https://github.com/chrenguo-stack/HomeAssistant/blob/3ac2b4b8852185ad4688cc3533f5f8778efbbbf1/firmware/esphome_rc/tests/test_greenhouse_n3l_node.cpp#L565-L590)只检查 `w2 + 4000`。用原模拟输入记录的三个调度时点如下。

| 主网关从 0 秒不可用 | 观测时点 | 此时发生的事 |
| --- | ---: | --- |
| 第一次唤醒 | 48.384 秒 | 向旧网关发送，首次探测未响应 |
| 第二次唤醒 | 94.466 秒 | 采样仍指向旧网关，第二次超时后完成交接。原断言以 98.466 秒通过 |
| 第三次唤醒 | **136.950 秒** | 首次向备网关发送新采样，单发起时间就超过上限 **16.950 秒** |

这些数值是主机逻辑时钟，未含空口和接收耗时。Core 的[切路新样本对照](https://github.com/chrenguo-stack/Greenhouse-LoRa-Core/blob/563ab22c550ef457c48c30e5567cbe4c441b91c3/tests/cpp/qv12_baseline.py#L181-L216)已检查送达，M6 测试没有沿用。**节点和网关负责人**应在交接后立即生成并发送新采样，或证明其他调度满足截止时间。回归断言应记录备网关首次有效接收和 Manager 首次接纳，覆盖不同故障相位、抖动、忙信道及连续丢包，同时检查能耗。

### KF-181 · 测试预装了产品启动时缺失的注册信息

- **Manager** 的[服务工厂](https://github.com/chrenguo-stack/HomeAssistant/blob/3ac2b4b8852185ad4688cc3533f5f8778efbbbf1/host/greenhouse-manager/src/greenhouse_manager/runtime/n3w_manager_runtime_wiring.py#L638-L663)和[默认构造路径](https://github.com/chrenguo-stack/HomeAssistant/blob/3ac2b4b8852185ad4688cc3533f5f8778efbbbf1/host/greenhouse-manager/src/greenhouse_manager/runtime/mqtt_service.py#L94-L108)在仅开启 N3-L 时创建空路由器。用仓库测试心跳调用该入口得到 `gateway_not_licensed`。相同心跳交给[预装租约、节点和规范入口的测试对象](https://github.com/chrenguo-stack/HomeAssistant/blob/3ac2b4b8852185ad4688cc3533f5f8778efbbbf1/host/greenhouse-manager/tests/runtime/test_n3l_manager_integration.py#L132-L177)得到 `accepted`。拒绝未登记网关符合预期，缺口在于没有从实际注册档案恢复租约和路由。
- **节点** 的[配置对象](https://github.com/chrenguo-stack/HomeAssistant/blob/3ac2b4b8852185ad4688cc3533f5f8778efbbbf1/firmware/esphome_rc/components/greenhouse_n3l_node/n3l_node.h#L69-L81)默认初始化两项密钥材料。[配置生成](https://github.com/chrenguo-stack/HomeAssistant/blob/3ac2b4b8852185ad4688cc3533f5f8778efbbbf1/firmware/esphome_rc/components/greenhouse_n3l_node/__init__.py#L88-L124)和[启动流程](https://github.com/chrenguo-stack/HomeAssistant/blob/3ac2b4b8852185ad4688cc3533f5f8778efbbbf1/firmware/esphome_rc/components/greenhouse_n3l_node/n3l_node.cpp#L1014-L1032)未见已注册材料加载，[校验](https://github.com/chrenguo-stack/HomeAssistant/blob/3ac2b4b8852185ad4688cc3533f5f8778efbbbf1/firmware/esphome_rc/components/greenhouse_n3l_node/n3l_node.cpp#L83-L103)也未要求已完成注册。两个节点模板默认系统域和无线网络号与网关模板不同。
- **网关** [只转发活动子节点的上行](https://github.com/chrenguo-stack/HomeAssistant/blob/3ac2b4b8852185ad4688cc3533f5f8778efbbbf1/firmware/esphome_rc/components/greenhouse_n3l_gateway/n3l_gateway.cpp#L981-L997)。[测试桥](https://github.com/chrenguo-stack/HomeAssistant/blob/3ac2b4b8852185ad4688cc3533f5f8778efbbbf1/firmware/esphome_rc/tests/n3l_cross_lang_bridge.cpp#L184-L204)显式登记主备子节点，固件启动没有等价预装。节点[已有默认主地址](https://github.com/chrenguo-stack/HomeAssistant/blob/3ac2b4b8852185ad4688cc3533f5f8778efbbbf1/firmware/esphome_rc/components/greenhouse_n3l_node/n3l_node.cpp#L186-L219)也不能证明网关已建表。

**注册、固件和 Manager 负责人**应按[注册契约](https://github.com/chrenguo-stack/HomeAssistant/blob/3ac2b4b8852185ad4688cc3533f5f8778efbbbf1/protocols/lora/gh-n3l-mqtt-v1.md#L39-L50)接入已有直连注册流程。未配置时明确停用并告警，禁止用宽松默认值绕过准入。验收从空状态开始，通过正式入口完成配置、初次上线和重启恢复，验证合法遥测可入库，撤销、过期和跨域输入仍被拒绝。

### KF-182 · 示例中的温湿度和动作来自测试程序

[节点 build_sample](https://github.com/chrenguo-stack/HomeAssistant/blob/3ac2b4b8852185ad4688cc3533f5f8778efbbbf1/firmware/esphome_rc/components/greenhouse_n3l_node/n3l_node.cpp#L1034-L1051)仅填供电状态和电压，未接入环境指标。[启动逻辑](https://github.com/chrenguo-stack/HomeAssistant/blob/3ac2b4b8852185ad4688cc3533f5f8778efbbbf1/firmware/esphome_rc/components/greenhouse_n3l_node/n3l_node.cpp#L1014-L1032)没有安装实际动作回调。[无处理器时](https://github.com/chrenguo-stack/HomeAssistant/blob/3ac2b4b8852185ad4688cc3533f5f8778efbbbf1/firmware/esphome_rc/components/greenhouse_n3l_node/n3l_node.cpp#L728-L743)会拒绝继电器设置。当前拒控行为应保留。[E2E 桥](https://github.com/chrenguo-stack/HomeAssistant/blob/3ac2b4b8852185ad4688cc3533f5f8778efbbbf1/firmware/esphome_rc/tests/n3l_cross_lang_bridge.cpp#L187-L246)自行提供环境值和回调，验证了消息路径，尚未验证实物采样和执行。

**产品固件负责人**应接入实际传感器和明确授权的动作接口。先以可观测的模拟负载验证读数、单位、缺测质量、动作反馈和失败状态。实物验收另行授权。无处理器、无时间或无权限时不得将请求报告为执行成功。

### KF-183 · Manager 重建后从 1 重新发号

[路由器初始化](https://github.com/chrenguo-stack/HomeAssistant/blob/3ac2b4b8852185ad4688cc3533f5f8778efbbbf1/host/greenhouse-manager/src/greenhouse_manager/runtime/n3l_router.py#L228-L246)在内存维护编号和未决记录。[命令号](https://github.com/chrenguo-stack/HomeAssistant/blob/3ac2b4b8852185ad4688cc3533f5f8778efbbbf1/host/greenhouse-manager/src/greenhouse_manager/runtime/n3l_router.py#L743-L745)和[授时序号](https://github.com/chrenguo-stack/HomeAssistant/blob/3ac2b4b8852185ad4688cc3533f5f8778efbbbf1/host/greenhouse-manager/src/greenhouse_manager/runtime/n3l_router.py#L972-L974)均从空字典递增。保持相同模拟设备、启动号、路径和回放数据库，第一次得到两组 `1, 2`，重建协调器并重新注入相同注册数据后，两组均再次得到 `1, 2`。

正常保存过更大序号的节点会按[命令高水位](https://github.com/chrenguo-stack/HomeAssistant/blob/3ac2b4b8852185ad4688cc3533f5f8778efbbbf1/firmware/esphome_rc/components/greenhouse_n3l_node/n3l_node.cpp#L697-L702)和[时钟序号](https://github.com/chrenguo-stack/HomeAssistant/blob/3ac2b4b8852185ad4688cc3533f5f8778efbbbf1/firmware/esphome_rc/components/greenhouse_n3l_core/n3l_clock.cpp#L24-L37)拒收旧号。此处复现了发号重置，尚未测量实板拒收持续时间。**Manager 负责人**应持久化或原子预留序号，重启后恢复未决状态，保证每个编号归属唯一，迟到回执不能确认新的请求。验收需分别重启 Manager、节点及两端，验证首次新编号高于旧值、未决动作不自动重做。

### KF-184 · 节点存储异常可能使历史状态丢失

[ESP NVS 读取实现](https://github.com/chrenguo-stack/HomeAssistant/blob/3ac2b4b8852185ad4688cc3533f5f8778efbbbf1/firmware/esphome_rc/components/greenhouse_n3l_core/n3l_state_store.cpp#L66-L101)在无可用页或遇到新版本时调用分区擦除，随后重新初始化。多项读取忽略返回值，缺键或字段不兼容可能沿用默认值。该行为会影响命令高水位和启动计数，也可能影响同分区其他命名空间。正常路径的[先提交再执行](https://github.com/chrenguo-stack/HomeAssistant/blob/3ac2b4b8852185ad4688cc3533f5f8778efbbbf1/firmware/esphome_rc/components/greenhouse_n3l_node/n3l_node.cpp#L745-L768)值得保留，但不足以证明异常恢复可靠。

**固件存储负责人**应区分全新未注册设备、已注册状态损坏和不支持的版本。异常时停止控制并保留可恢复数据，禁止组件自行擦除共享分区。先用存储替身覆盖缺键、满盘、版本不兼容及各写入中断点，再按 A9 验证升级和回退中计数不倒退、其他命名空间不变。

### 后续 P2 与记录质量

1. [网关时钟](https://github.com/chrenguo-stack/HomeAssistant/blob/3ac2b4b8852185ad4688cc3533f5f8778efbbbf1/firmware/esphome_rc/components/greenhouse_n3l_gateway/n3l_gateway.cpp#L1185-L1188)取系统时间，[入队](https://github.com/chrenguo-stack/HomeAssistant/blob/3ac2b4b8852185ad4688cc3533f5f8778efbbbf1/firmware/esphome_rc/components/greenhouse_n3l_gateway/n3l_gateway.cpp#L624-L633)和[出队](https://github.com/chrenguo-stack/HomeAssistant/blob/3ac2b4b8852185ad4688cc3533f5f8778efbbbf1/firmware/esphome_rc/components/greenhouse_n3l_gateway/n3l_gateway.cpp#L1034-L1055)据此判断过期。[模板](https://github.com/chrenguo-stack/HomeAssistant/blob/3ac2b4b8852185ad4688cc3533f5f8778efbbbf1/firmware/esphome_rc/n3l/gateway_mains.yml)没有显式时间源。联调前验证冷启动、校时前后和离线恢复时的过期拦截，不能单靠测试注入的 Unix 时间。此项未观察到实机过期动作。
2. [电池模板](https://github.com/chrenguo-stack/HomeAssistant/blob/3ac2b4b8852185ad4688cc3533f5f8778efbbbf1/firmware/esphome_rc/n3l/node_sensor_battery.yml#L74-L78)为 45±5 秒采样、30 秒探测，Core 模型按 60 秒采样、96 秒探测估算。M6 可在每次唤醒时达到探测条件。需要以最终参数重算信道与电量。无线模组休眠占比不能作为整机续航结论。
3. M5 记录所称“20×”未给出统一参照。[台架采样](https://github.com/chrenguo-stack/HomeAssistant/blob/d03b7d78b33ffa782528e574377c78c065cb5109/firmware/esphome_rc/board_lab/n3l_m5_bench/b4_node_control_433.yml#L49)为 10 秒，相对 60 秒为 6 倍。[控制间隔](https://github.com/chrenguo-stack/HomeAssistant/blob/d03b7d78b33ffa782528e574377c78c065cb5109/firmware/esphome_rc/board_lab/n3l_m5_bench/b4_gateway_433.yml#L48)为 17.3 秒。建议分列采样率、控制率、成功数和总请求数。后续实测补充脱敏的固件摘要和原始证据摘要。既有 EV-20261217-001～005 的 `artifact_refs` 为空，无法仅靠索引重建逐帧分布。
4. 历史差异检查发现三处文件尾多余空行，分别为 Core `docs/M5_BENCH_PLAN.md`、产品台架 `README.md` 和 Manager `topics.py`。低优先级，未在本次文档归档中修改。

## 5. GitHub 检查与独立复测

### 远端 Actions

以每个 PR 的 head SHA 查询 `pull_request` 事件。下表统计运行次数，含同一 SHA 多次触发。它不代表分支保护所需检查数。

| 范围 | 成功 | 失败 | 跳过 | 解释 |
| --- | ---: | ---: | ---: | --- |
| Core #13～49 | 35 | 0 | 0 | #21、#22 无对应运行，基线为 `design/protocol-01-review`，[工作流](https://github.com/chrenguo-stack/Greenhouse-LoRa-Core/blob/563ab22c550ef457c48c30e5567cbe4c441b91c3/.github/workflows/core.yml)仅匹配面向 main 的 PR。#49 [cpp、model 两项成功](https://github.com/chrenguo-stack/Greenhouse-LoRa-Core/actions/runs/50072856088) |
| 产品 #838 | 0 | 11 | 0 | [内容安全](https://github.com/chrenguo-stack/HomeAssistant/actions/runs/49201334283)及 10 个 scope 作业失败 |
| 产品 #839 | 0 | 11 | 0 | [内容安全](https://github.com/chrenguo-stack/HomeAssistant/actions/runs/50075605406)及 10 个 scope 作业失败 |
| 产品 #840 | 0 | 16 | 4 | [Manager](https://github.com/chrenguo-stack/HomeAssistant/actions/runs/50086750026) 的 scope 失败，test 和 n3w-phase3-cross-language 跳过。[内容安全](https://github.com/chrenguo-stack/HomeAssistant/actions/runs/50086835673)失败。4 次跳过来自两种交付类工作流 |

**产品仓 CI 未通过。** 查询 38 次失败运行的作业摘要，38 个失败作业均未返回执行步骤。另有 42 个下游作业跳过，与上表工作流级跳过分开统计。抽取 #840 的 [scope](https://github.com/chrenguo-stack/HomeAssistant/actions/runs/50086750026/job/154421800177) 和 [tracked-content-safety](https://github.com/chrenguo-stack/HomeAssistant/actions/runs/50086835673/job/154422109857) 步骤均为空，日志接口均返回 404 BlobNotFound。证据不足以将失败归因于源码、账户额度或运行器。应先查具体运行的 Annotations、组织限制与执行资源，再对修订 SHA 验证。未重跑远端任务，未取得分支保护清单。

[当前清单](https://github.com/chrenguo-stack/HomeAssistant/blob/3ac2b4b8852185ad4688cc3533f5f8778efbbbf1/docs/development/N3W_CI_POLICY_MANIFEST_V1.json)中 Manager 与内容安全均为 FAST，草稿策略为 run。现有 [Manager 路径选择](https://github.com/chrenguo-stack/HomeAssistant/blob/3ac2b4b8852185ad4688cc3533f5f8778efbbbf1/.github/workflows/greenhouse-manager-ci.yml#L45-L56)会匹配本次 Manager 代码，单独变更 LoRa 协议或 N3-L 固件时可能遗漏。建议纳入契约一致性、三套主机测试、三个干净固件构建和电池首次送达断言。

### 本轮云端复测

| 测试及绑定 | 结果 | 证据编号 |
| --- | --- | --- |
| Core #49，独立 Python 与 CMake Debug / C++17 | unittest 177/177、CTest 56/56，包括 qv12.baseline、design.time_sync、m5.ewm22m | EV-20261219-001 |
| 产品 #840，M5 台架目录与 #839 相同 | 五套配置和生成均成功。隔离副本将 no_tx_probe 的发射开关置为 true，配置校验按预期拒绝，未烧录 | EV-20261219-002 |
| 产品 #840，主机契约与集成 | 两个驱动文件逐字节及 SHA-256 一致，三份 JSON Schema 两侧逐字节一致。core、node、gateway 三套 C++17 ASan/UBSan 通过。Manager runtime 去重后 761/761 通过，含跨语言 E2E | EV-20261219-003 |
| ESPHome 产品三目标生成树 | 配置 3/3、生成 3/3，驱动预处理 0/3 | EV-20261219-004 |
| 电池切备时间复核 | 原测试通过，首次发送时已超过 Q3 送达时限 | EV-20261219-005 |
| 正式服务入口与重建对照 | 默认心跳未获许可，预装后可收。重建后命令及授时编号重新从 1 开始。采样、回调和 NVS 为静态复核 | EV-20261219-006 |

本次使用 Linux、Python 3.12.14、G++ 14.2.0、CMake 3.31.10。云端未预装项目虚拟环境，按 Manager 的 dev、pairing、bootstrap、physical-handoff 依赖创建隔离环境，ESPHome 2026.4.3 单独安装。首次 N3-L 和 N3-W 规范入口子集 16 项通过。随后跑完整 runtime 时排除已通过的跨语言桥，758 项通过、2 项跳过。补装 Jinja2 并按 [Stage 2C-2 工作流](https://github.com/chrenguo-stack/HomeAssistant/blob/3ac2b4b8852185ad4688cc3533f5f8778efbbbf1/.github/workflows/h3-n2-stage2c2-node-secure-transport-ci.yml#L46-L90)编译 C++ 对端后，单独补跑两项均通过。去重计数为 758 + 2 + 1，未把子集 16 项再次相加。#840 正文所列 57 项保留为原作者记录。

**复核入口**（全部在隔离主机执行，使用模拟输入）

1. 在 Core 固定提交运行 `python -m unittest discover -s tests -v`，用 `cmake -S . -B build -DCMAKE_BUILD_TYPE=Debug -DCMAKE_CXX_STANDARD=17` 配置，执行 `cmake --build build --parallel 3` 和 `ctest --test-dir build --output-on-failure --no-tests=error`。
2. 在产品仓 `host/greenhouse-manager` 运行 `python -m pytest -q tests/runtime`。C++ 独立套件使用 `-std=c++17 -O1 -Wall -Wextra -Werror -fsanitize=address,undefined -DN3L_USE_OPENSSL`，编译 core 下全部 cpp、对应组件及 `test_greenhouse_n3l_{core,node,gateway}.cpp`，链接 libcrypto，仓库根目录执行。
3. 按 YAML 目录相对位置复制组件到隔离目录，给网关填入离线占位配置。对每个目标运行 `esphome config <文件>` 与 `esphome compile --only-generate <文件>`。在生成项目的 src 根目录运行 `g++ -E -I. esphome/components/greenhouse_n3l_core/ewm22m.cpp -o /dev/null`，不添加仓库源树的头文件路径。
4. 在独立副本 `test_m6_05_battery_failover_within_120s` 第 584 行之后仅打印 `w1, w2, w3`。沿用原目标地址断言，分别核对首次发往 GW2 的 TELEM 和 HANDOVER。计时观测采用相同 C++17 参数但不带消毒器。
5. 复用 `test_n3l_manager_integration.py` 的 `_status_topic` 与 `_gw_status_payload`。模拟 MQTT 客户端，使用 `build_manager_mqtt_service(Settings(system_id=SYSTEM_ID, n3l_enabled=True))` 和 `_build_coordinator` 对照。两次在同目录重建后分别设置相同主路径版本 1，按 BASE_TIME 和 +12 秒调用 `build_command_publish`（10 秒窗口）与 `issue_time_sync`，比较返回序号。未将测试消息发往外部。

## 6. 建议的修复与验收顺序

| 顺序 | 负责人及动作 | 关闭条件 |
| --- | --- | --- |
| 1 | 固件负责人修复 KF-179，CI 维护者并行查 38 次失败的公共原因 | 三个干净目标编译通过，所需检查对应同一新 SHA，有实际步骤与日志 |
| 2 | 节点及网关修复 KF-180，产品和 Manager 补齐 KF-181、182 | 无预置测试对象的启动流程可接收有效心跳与首样，切备首样 ≤120 秒，市电备用就绪 ≤30 秒，动作可观察且失败可区分 |
| 3 | Manager 和存储负责人联测 KF-183、184 | 重启不复用编号，未决不重做，缺键及版本异常安全停控，A9 升级回退保存高水位 |
| 4 | 集成负责人复核 M6-08 后准备实板验收 | 先核固件摘要、设备身份、恢复方案与单独授权。M5-05 延期继续保留。M7 再覆盖双网关八节点、72 小时稳定性、每日切换与双断、10 次受控重启 |
| 5 | 维护者单独审阅 R09 和两仓集成顺序 | 核对旁支、合并候选树、对外资料边界及回退。合并、现场验证和发布均需另行决策 |

**本次归档范围**为本报告、[已知问题 KF-179～184](KNOWN_FAILURES_AND_REGRESSION_GUARDS.md)和[结构化复测证据](../test-evidence/index.jsonl)。归档分支以 #840 为父提交，仅供审阅，不应将其整体合入 main。未修改实现、上游 PR、工作流或生产授权。没有新采集的实机原始数据。

## 7. 修复参考

**适用版本**为 [#840 的 3ac2b4b8](https://github.com/chrenguo-stack/HomeAssistant/commit/3ac2b4b8852185ad4688cc3533f5f8778efbbbf1)。以下是供开发者采用的建议。KF-179 的打包方案已做隔离验证，其余五项给出实现思路和验收用例。六项均保持 OPEN。建议每项先在原版上保留失败用例，再用同一输入验证修订版。第 4 节的原始观测结果保持不变。

### KF-179 · 将嵌套头文件显式加入生成项目

ESPHome 2026.4.3 的 `loader.py` 只枚举组件包的直接文件。`writer.py` 同步组件源文件之后，ESP32 平台还会复制显式登记的附加文件。利用这一顺序，可以保留驱动原有的目录结构和两个上游文件的内容。

**参考改法**　将 [greenhouse_n3l_core/__init__.py](https://github.com/chrenguo-stack/HomeAssistant/blob/3ac2b4b8852185ad4688cc3533f5f8778efbbbf1/firmware/esphome_rc/components/greenhouse_n3l_core/__init__.py) 中的导入和 `to_code` 调整如下。第一参数相对生成项目根目录，因此包含 `src/`。第二参数从组件文件自身定位，避免依赖构建机目录。

```python
from __future__ import annotations

from pathlib import Path

import esphome.config_validation as cv
from esphome.components.esp32 import add_extra_build_file, include_builtin_idf_component

DEPENDENCIES = ["esp32"]
CONFIG_SCHEMA = cv.Schema({})


async def to_code(config: dict) -> None:
    include_builtin_idf_component("mbedtls")
    include_builtin_idf_component("nvs_flash")
    include_builtin_idf_component("driver")
    include_builtin_idf_component("esp_timer")
    add_extra_build_file(
        "src/esphome/components/greenhouse_n3l_core/greenhouse_lora/ewm22m.hpp",
        Path(__file__).parent / "greenhouse_lora" / "ewm22m.hpp",
    )
```

**隔离验证**　只在临时副本修改以上文件。对网关、市电节点、电池节点分别从空构建目录开始，连续两轮执行 `esphome compile --only-generate <配置文件>`。每轮都用 `cmp` 对比生成树和源树的驱动头文件、实现文件，并在各自生成的 `src` 下执行以下检查。

```sh
g++ -std=c++17 -I. -fsyntax-only esphome/components/greenhouse_n3l_core/ewm22m.cpp
```

首次 3/3、再次 3/3 均通过，驱动两文件与 [core-pin.json](https://github.com/chrenguo-stack/HomeAssistant/blob/3ac2b4b8852185ad4688cc3533f5f8778efbbbf1/protocols/lora/core-pin.json) 一致。对照为第 5 节原版缺件结果。记录见 [EV-20261219-007](../test-evidence/index.jsonl)。此检查只覆盖生成树中的驱动，下一步应在固定工具链下完整编译三个目标，检查链接结果和固件摘要。不要用仓库源目录的额外 `-I` 掩盖生成树缺件。

### KF-180 · 把首次新样本发送放回切换当次唤醒

**修改位置**　[run_battery_cycle](https://github.com/chrenguo-stack/HomeAssistant/blob/3ac2b4b8852185ad4688cc3533f5f8778efbbbf1/firmware/esphome_rc/components/greenhouse_n3l_node/n3l_node.cpp#L373-L436)、[commit_handover](https://github.com/chrenguo-stack/HomeAssistant/blob/3ac2b4b8852185ad4688cc3533f5f8778efbbbf1/firmware/esphome_rc/components/greenhouse_n3l_node/n3l_node.cpp#L490-L548) 和 [探测响应处理](https://github.com/chrenguo-stack/HomeAssistant/blob/3ac2b4b8852185ad4688cc3533f5f8778efbbbf1/firmware/esphome_rc/components/greenhouse_n3l_node/n3l_node.cpp#L818-L840)。

1. 在本轮探测前记录是否已向旧网关发送、原活动网关和路径版本。把 `commit_handover` 的实际返回值传给本轮调用者。当前函数先保存路径、后发送交接帧，单看 `active_gw` 已变化会误把发送失败当成成功。
2. 从已绑定主网关切换且交接帧成功发出后，在 `BatterySleepGuard` 退出前重新取样，使用当前单调时间和新采样序号向新网关发送一次。可增加由组件提供的采样回调，避免把同一份旧读数改序号后重复上报。初始发现或本轮已向新网关发过样本时跳过该分支。
3. 交接或新样本发送失败时保留明确的失败状态，安排有上限的恢复尝试。禁止无限等待，禁止回退已保存的路径版本。每条退出路径检查无线模组能否回到 Mode 3。

**回归用例**　扩展 [test_m6_05_battery_failover_within_120s](https://github.com/chrenguo-stack/HomeAssistant/blob/3ac2b4b8852185ad4688cc3533f5f8778efbbbf1/firmware/esphome_rc/tests/test_greenhouse_n3l_node.cpp#L527-L590)，保留原 136.950 秒反例。先断言第二次唤醒出现 `HANDOVER → 新 TELEM`，再由网关和 Manager 分别记录首次有效接收及接纳时点。统一以主网关失效为零点，按 Q3 核对备网关首样送达 ≤120 秒，同时报告到 Manager 的总耗时。[现有模拟串口](https://github.com/chrenguo-stack/HomeAssistant/blob/3ac2b4b8852185ad4688cc3533f5f8778efbbbf1/firmware/esphome_rc/tests/test_greenhouse_n3l_node.cpp#L86-L108)读空时不会扣除超时，需让模拟时钟计入探测、忙等待和传输耗时。另测丢交接帧、首样失败和跨周期抖动，记录新增唤醒时长。

### KF-181 · 从正式注册档案恢复三端状态

**建议入口**　沿用 [Wi-Fi 直连注册约定](https://github.com/chrenguo-stack/HomeAssistant/blob/3ac2b4b8852185ad4688cc3533f5f8778efbbbf1/protocols/lora/gh-n3l-mqtt-v1.md#L39-L50)。同一份已验证的注册结果分别提供三端所需字段，先检查系统域、网络号、角色、短地址唯一性和配置版本。

| 位置 | 建议接入方式 | 失败时的行为 |
| --- | --- | --- |
| [Manager 工厂](https://github.com/chrenguo-stack/HomeAssistant/blob/3ac2b4b8852185ad4688cc3533f5f8778efbbbf1/host/greenhouse-manager/src/greenhouse_manager/runtime/n3w_manager_runtime_wiring.py#L638-L663) | 功能开启时构建协调器，加载网关租约、节点档案和规范遥测入口。依次调用 `register_gateway_lease`、`register_node`，再按已确认路径调用 [bind_node_path](https://github.com/chrenguo-stack/HomeAssistant/blob/3ac2b4b8852185ad4688cc3533f5f8778efbbbf1/host/greenhouse-manager/src/greenhouse_manager/runtime/n3l_router.py#L493-L520)。将完整对象传给服务 | 缺失或过期租约保持拒绝。已恢复相同路径时不重复绑定，旧版本不得覆盖当前路径。关闭开关时维持 N3-W 原有行为 |
| [节点启动](https://github.com/chrenguo-stack/HomeAssistant/blob/3ac2b4b8852185ad4688cc3533f5f8778efbbbf1/firmware/esphome_rc/components/greenhouse_n3l_node/n3l_node.cpp#L1014-L1032) | 在构造 `N3lNode` 前完成受保护配置加载和有效性检查，区分未注册、已注册、已撤销 | 对不完整配置停止业务收发并提供可诊断原因。不得将测试材料写入模板或日志 |
| [网关子节点表](https://github.com/chrenguo-stack/HomeAssistant/blob/3ac2b4b8852185ad4688cc3533f5f8778efbbbf1/firmware/esphome_rc/components/greenhouse_n3l_gateway/n3l_gateway.cpp#L691-L730) | 按已授权映射调用 `register_child`，设置主网关活动、备网关待命。切换与撤销时同步表项和队列 | 旧路径不得重新激活。撤销时调用 `deactivate_child` 并确认排队下行清除。网关不保存节点根密钥 |

**回归用例**　以 [现有 MQTT 测试](https://github.com/chrenguo-stack/HomeAssistant/blob/3ac2b4b8852185ad4688cc3533f5f8778efbbbf1/host/greenhouse-manager/tests/runtime/test_n3l_manager_integration.py#L1056-L1097)为对照，新用例只模拟外部 MQTT 和登记存储，通过正式工厂启动，不直接注入组装完成的协调器。按未注册拒收、登记后接纳、重启恢复、切备、撤销后再次拒收的顺序执行。每个阶段核对活动路径数最多为 1，重复遥测只生成一条规范记录。

### KF-182 · 验证真实读数和动作结果

**采样**　在 [节点组件配置](https://github.com/chrenguo-stack/HomeAssistant/blob/3ac2b4b8852185ad4688cc3533f5f8778efbbbf1/firmware/esphome_rc/components/greenhouse_n3l_node/__init__.py#L88-L124)沿用现有传感器 ID 绑定方式，在 `build_sample` 中读取值、有效性和样本年龄。按[遥测字段表](https://github.com/chrenguo-stack/HomeAssistant/blob/3ac2b4b8852185ad4688cc3533f5f8778efbbbf1/protocols/lora/gh-n3l-wire-v1.md#L67-L87)生成指标，并通过 [Manager 解码](https://github.com/chrenguo-stack/HomeAssistant/blob/3ac2b4b8852185ad4688cc3533f5f8778efbbbf1/host/greenhouse-manager/src/greenhouse_manager/runtime/n3l_wire.py#L867-L895)逐项核对。

| 测试输入 | 节点期望 | Manager 期望 |
| --- | --- | --- |
| 温度 23.45 °C、湿度 61% | 位 0、1 置位，质量正常，原始值分别为 2345、6100 | 23.45、61，单位和字段正确 |
| 温度 −2.50 °C | 有符号原始值 −250 | 保留负号，不能截断为 0 |
| 已配置传感器预热、过期或故障 | 对应质量码为 1、2、3，原始值为 0 | 值为 `null` 且保留质量，不能显示为真实零值 |

**执行器**　只有控制或混合角色且存在已授权的执行接口时才安装 `set_command_handler`。先核对动作、参数长度、目标通道和允许状态，再沿用[先持久化再调用](https://github.com/chrenguo-stack/HomeAssistant/blob/3ac2b4b8852185ad4688cc3533f5f8778efbbbf1/firmware/esphome_rc/components/greenhouse_n3l_node/n3l_node.cpp#L728-L771)的顺序。协议只给出通用参数范围，通道语义需服从实际设备定义。回调按执行结果返回状态，失败或结果不明不能报告 `EXEC_OK`。

**回归用例**　模拟执行器记录实际调用次数。合法动作一次，重复命令不再调用。未授时、角色不符、参数无效、无回调或持久化失败均为零次。另测回调失败和执行后丢回执，检查不会自动重复动作。实物负载验证需另获授权。

### KF-183 · 持久化发号与未决命令

**修改位置**　[dispatch_command](https://github.com/chrenguo-stack/HomeAssistant/blob/3ac2b4b8852185ad4688cc3533f5f8778efbbbf1/host/greenhouse-manager/src/greenhouse_manager/runtime/n3l_router.py#L667-L747)、[issue_time_sync](https://github.com/chrenguo-stack/HomeAssistant/blob/3ac2b4b8852185ad4688cc3533f5f8778efbbbf1/host/greenhouse-manager/src/greenhouse_manager/runtime/n3l_router.py#L928-L974) 与 [handle_cmd_ack](https://github.com/chrenguo-stack/HomeAssistant/blob/3ac2b4b8852185ad4688cc3533f5f8778efbbbf1/host/greenhouse-manager/src/greenhouse_manager/runtime/n3l_router.py#L812-L898)。可参考 [ReplayRegistry.transaction](https://github.com/chrenguo-stack/HomeAssistant/blob/3ac2b4b8852185ad4688cc3533f5f8778efbbbf1/host/greenhouse-manager/src/greenhouse_manager/runtime/replay_registry.py#L294-L327) 的事务与异常回滚模式，为下行编号独立建表，避免与上行遥测去重混用。

**建议事务顺序**　按 `(system_id, node_id, 编号用途)` 区分命令和授时计数。按节点连续递增，不能因换网关、换路径或节点重启而清零。

```text
开始写事务并串行化同一节点的分配请求
  检查授权、路由、未决状态和计数上限
  分配下一编号并持久化高水位
  若为控制命令，同时保存编号、目标启动号、路径、原到期时间与未决状态
提交成功后才允许发布
收到回执后核对原请求归属，原子更新终态
```

首次迁移缺少可信历史下界时暂停发号，先核对存量状态。数据库不可用、提交失败或编号耗尽时停止发送并告警。提交后若进程中断，可保留未用编号的空档。重启时按原截止时间处理未决记录，不延长 10 秒窗口，不自动重发结果未知的控制动作。

**回归用例**　用同一数据库发出两组 `1, 2` 后重建服务，两种用途下一编号均应大于 2。再测并发分配、提交前中断、提交后发布前中断、已发布未收回执、旧回执迟到和接近 `uint32` 上限。逐项断言不复用、无重复动作、无错误确认。

### KF-184 · 保留异常存储，阻止计数倒退

**修改位置**　[StateStore 接口](https://github.com/chrenguo-stack/HomeAssistant/blob/3ac2b4b8852185ad4688cc3533f5f8778efbbbf1/firmware/esphome_rc/components/greenhouse_n3l_core/n3l_state_store.h#L10-L31)、[启动计数与单调检查](https://github.com/chrenguo-stack/HomeAssistant/blob/3ac2b4b8852185ad4688cc3533f5f8778efbbbf1/firmware/esphome_rc/components/greenhouse_n3l_core/n3l_state_store.cpp#L12-L41)、[ESP NVS 读写](https://github.com/chrenguo-stack/HomeAssistant/blob/3ac2b4b8852185ad4688cc3533f5f8778efbbbf1/firmware/esphome_rc/components/greenhouse_n3l_core/n3l_state_store.cpp#L66-L121)。建议让加载结果明确区分首次初始化、有效、损坏、不兼容及 I/O 错误，避免调用方把缺失和零值混在一起。

| 条件 | 参考处理 | 验收观察 |
| --- | --- | --- |
| 命名空间不存在 | 仅在独立注册状态也确认设备全新时允许初始化 | 已登记设备缺状态时不发业务帧、不执行控制 |
| 字段缺失、类型错误、格式更新或空间不足 | 检查每次读取的返回值和版本，在完整验证前不覆盖版本字段。移除组件级自动整分区擦除 | 返回可区分的诊断原因，原始数据和其他命名空间不变 |
| 保存中断或读回不一致 | 将关联状态作为一份带版本和代次的完整记录写入，提交后校验再启用。必要时使用双槽保存迁移前记录 | 不接受字段混合的快照。无法证明高水位未倒退时停控，不能直接选取较旧副本 |
| 升级、回退或更换配置 | 在写入新格式前校验兼容性，核对 `boot_id`、`cmd_hw`、`sync_seq`、`path_ver` 和 `key_epoch` | 旧固件读不懂新格式时保留数据并停止控制，禁止重置为默认值 |

**回归用例**　用可注入读写错误的存储替身扩展 [冷启动恢复测试](https://github.com/chrenguo-stack/HomeAssistant/blob/3ac2b4b8852185ad4688cc3533f5f8778efbbbf1/firmware/esphome_rc/tests/test_greenhouse_n3l_node.cpp#L837-L902)。在加载、写入、提交、读回和动作回执前分别中断并重启。每次比对高水位、动作次数和无关命名空间的哨兵值。模拟通过后再单独安排 A9 实板升级与回退。

### CI 与后续验收

- **先定位原失败。** 对第 5 节两项空步骤作业，先查 GitHub Annotations、运行器分配及组织策略。日志缺失时保留“原因未证实”，不要据此修改业务逻辑。
- **补路径覆盖。** 在 [Manager 工作流](https://github.com/chrenguo-stack/HomeAssistant/blob/3ac2b4b8852185ad4688cc3533f5f8778efbbbf1/.github/workflows/greenhouse-manager-ci.yml#L24-L56)及相关固件工作流中分别检查触发器和作业内路径判断。用仅改 `protocols/lora/`、仅改 `greenhouse_n3l_*`、仅改 `n3l/*.yml` 的三个最小差异核对测试选择。至少确保对应契约、主机测试或目标构建会被选中。
- **补时间与耗电对照。** 网关校时前暂停依赖绝对截止时间的下行，恢复后重新判定排队项。对照测试冷启动、时钟跳变和断网重连。记录实用配置中的采样间隔、探测次数、唤醒时长与送达分母，再评估切备改善的电量成本。
- **关闭问题时记录版本。** 每项保留修复提交、失败对照、新版执行结果、未覆盖场景与证据 ID。若需撤回候选版本，先停用 N3-L，保留注册与高水位数据，确认旧版本可安全读取后再回退。

## 附录｜40 个 PR 与固定版本

以下链接分别指向 PR、审查时的固定提交和该 SHA 的 Actions。产品仓展示失败代表运行，其余运行按第 5 节汇总。累计 PR 的文件数不相加。

| 仓库与 PR | 标题 | 头提交 | Actions |
| --- | --- | --- | --- |
| [HA #838](https://github.com/chrenguo-stack/HomeAssistant/pull/838) | AGY · docs(n3w): 登记 KF-178 远端 ESP-NOW 节点无无线授时待办（待 N3-L 后补充） | [caffa7ef](https://github.com/chrenguo-stack/HomeAssistant/commit/caffa7efb0b0b345477832111c3763aeddcc485e) | [失败](https://github.com/chrenguo-stack/HomeAssistant/actions/runs/49201334283) |
| [HA #839](https://github.com/chrenguo-stack/HomeAssistant/pull/839) | AGY · N3-L M5 · ESPHome 实板台架固件（无天线 B2/B3 安全版 + 433MHz 双板 B4/B5/B6） | [d03b7d78](https://github.com/chrenguo-stack/HomeAssistant/commit/d03b7d78b33ffa782528e574377c78c065cb5109) | [失败](https://github.com/chrenguo-stack/HomeAssistant/actions/runs/50075605406) |
| [HA #840](https://github.com/chrenguo-stack/HomeAssistant/pull/840) | AGY · N3-L M6 · 产品侧集成（Wave 0 + Wave 1：M6-01～M6-07 与跨语言 E2E 通过） | [3ac2b4b8](https://github.com/chrenguo-stack/HomeAssistant/commit/3ac2b4b8852185ad4688cc3533f5f8778efbbbf1) | [失败](https://github.com/chrenguo-stack/HomeAssistant/actions/runs/50086835673) |
| [Core #13](https://github.com/chrenguo-stack/Greenhouse-LoRa-Core/pull/13) | SIM-13 · 多网关状态分歧、旧路径失效与节点重启 | [0e518cf7](https://github.com/chrenguo-stack/Greenhouse-LoRa-Core/commit/0e518cf7ff7c2c7dd7af82719891ac5fac774e5c) | [通过](https://github.com/chrenguo-stack/Greenhouse-LoRa-Core/actions/runs/48986748042) |
| [Core #14](https://github.com/chrenguo-stack/Greenhouse-LoRa-Core/pull/14) | SIM-14 · 综合回归、路径与去重顺序验证及 C++ 核心准入复审 | [f9359724](https://github.com/chrenguo-stack/Greenhouse-LoRa-Core/commit/f9359724d82418aba3f0b1dcbc309cfb9b9d20aa) | [通过](https://github.com/chrenguo-stack/Greenhouse-LoRa-Core/actions/runs/48987511733) |
| [Core #15](https://github.com/chrenguo-stack/Greenhouse-LoRa-Core/pull/15) | CORE-01 · N3-L C++17 通信核心工程、公共接口与主机测试框架 | [777378f3](https://github.com/chrenguo-stack/Greenhouse-LoRa-Core/commit/777378f35b3b64489d915d5bfd89574695614324) | [通过](https://github.com/chrenguo-stack/Greenhouse-LoRa-Core/actions/runs/48989316282) |
| [Core #16](https://github.com/chrenguo-stack/Greenhouse-LoRa-Core/pull/16) | CORE-02 · N3-L v1 帧编解码、字节流恢复和共享去重窗口 | [d191ff7d](https://github.com/chrenguo-stack/Greenhouse-LoRa-Core/commit/d191ff7d9d916725dc4eb6f03e9ed1a89aa9f381) | [通过](https://github.com/chrenguo-stack/Greenhouse-LoRa-Core/actions/runs/48989889981) |
| [Core #17](https://github.com/chrenguo-stack/Greenhouse-LoRa-Core/pull/17) | CORE-03 · N3-L 节点选路、健康评估、故障接替及路径版本控制 | [992ced9d](https://github.com/chrenguo-stack/Greenhouse-LoRa-Core/commit/992ced9da794554c6b86fc415b3dc45219348279) | [通过](https://github.com/chrenguo-stack/Greenhouse-LoRa-Core/actions/runs/48991169805) |
| [Core #18](https://github.com/chrenguo-stack/Greenhouse-LoRa-Core/pull/18) | CORE-04 · N3-L 有界上报、断连补发、命令事务及模拟恢复 | [d9824e21](https://github.com/chrenguo-stack/Greenhouse-LoRa-Core/commit/d9824e21076a100d778d065e0c25e6a39eba10b4) | [通过](https://github.com/chrenguo-stack/Greenhouse-LoRa-Core/actions/runs/48992749466) |
| [Core #19](https://github.com/chrenguo-stack/Greenhouse-LoRa-Core/pull/19) | CORE-05 · N3-L 跨语言差异测试、队列统计修正与硬件前置条件复审 | [e56bf7eb](https://github.com/chrenguo-stack/Greenhouse-LoRa-Core/commit/e56bf7ebe43f2d9903673de3bcdb8f454ad4b4c7) | [通过](https://github.com/chrenguo-stack/Greenhouse-LoRa-Core/actions/runs/48994171325) |
| [Core #20](https://github.com/chrenguo-stack/Greenhouse-LoRa-Core/pull/20) | DESIGN-01 · N3-L 协议与工程设计专项评审、回执分发反例和混合负载预算 | [232110d7](https://github.com/chrenguo-stack/Greenhouse-LoRa-Core/commit/232110d7132814ad80a5d6957f3a572eb92d7bd8) | [通过](https://github.com/chrenguo-stack/Greenhouse-LoRa-Core/actions/runs/48995237005) |
| [Core #21](https://github.com/chrenguo-stack/Greenhouse-LoRa-Core/pull/21) | docs · N3-L M4 / DESIGN-02 新对话开发交接 V1.1 | [1a2c58d3](https://github.com/chrenguo-stack/Greenhouse-LoRa-Core/commit/1a2c58d346bece97af0aed16c31278c7bd8b9793) | 未触发 |
| [Core #22](https://github.com/chrenguo-stack/Greenhouse-LoRa-Core/pull/22) | N3-L · 总体开发计划 V1.0 与开发基线审计 | [ced9e567](https://github.com/chrenguo-stack/Greenhouse-LoRa-Core/commit/ced9e567640a0f615ad187d90e002fd6e79eebe5) | 未触发 |
| [Core #23](https://github.com/chrenguo-stack/Greenhouse-LoRa-Core/pull/23) | M4 / DESIGN-02 · 有界 ACK 唯一分发与认证路径主机验证 | [3d0d2d2f](https://github.com/chrenguo-stack/Greenhouse-LoRa-Core/commit/3d0d2d2fee86edb33e9c19459489e3a96f215816) | [通过](https://github.com/chrenguo-stack/Greenhouse-LoRa-Core/actions/runs/49049040227) |
| [Core #24](https://github.com/chrenguo-stack/Greenhouse-LoRa-Core/pull/24) | M4 / DESIGN-03 · 可信时间、计数预留与主机进程恢复验证 | [820ec330](https://github.com/chrenguo-stack/Greenhouse-LoRa-Core/commit/820ec33068d89721de7b2f5f1c62f3c62a168cf9) | [通过](https://github.com/chrenguo-stack/Greenhouse-LoRa-Core/actions/runs/49049833450) |
| [Core #25](https://github.com/chrenguo-stack/Greenhouse-LoRa-Core/pull/25) | M4 / DESIGN-04 · 采样字典、认证封装与兼容性主机验证 | [50d97f64](https://github.com/chrenguo-stack/Greenhouse-LoRa-Core/commit/50d97f6468ca8ddc9fa97b4c5c95852b0b042a14) | [通过](https://github.com/chrenguo-stack/Greenhouse-LoRa-Core/actions/runs/49051739815) |
| [Core #26](https://github.com/chrenguo-stack/Greenhouse-LoRa-Core/pull/26) | M4 / DESIGN-05 · 混合负载逐编号核账与主机资源预算 | [653ad9a2](https://github.com/chrenguo-stack/Greenhouse-LoRa-Core/commit/653ad9a22580d7281a65f2f8225f3ef93f440c42) | [通过](https://github.com/chrenguo-stack/Greenhouse-LoRa-Core/actions/runs/49053178746) |
| [Core #27](https://github.com/chrenguo-stack/Greenhouse-LoRa-Core/pull/27) | M4 / DESIGN-06 · 首版目标、混合负载复测与无板出口暂缓评审 | [04c9d620](https://github.com/chrenguo-stack/Greenhouse-LoRa-Core/commit/04c9d6200bcb5236bef706489985818e162a985f) | [通过](https://github.com/chrenguo-stack/Greenhouse-LoRa-Core/actions/runs/49085558626) |
| [Core #28](https://github.com/chrenguo-stack/Greenhouse-LoRa-Core/pull/28) | M4 / DESIGN-02 整改 · 验证网关转发凭据与撤销后重开 | [02bb4f58](https://github.com/chrenguo-stack/Greenhouse-LoRa-Core/commit/02bb4f584ce4bc25c22be689eab2ad9a83653b4c) | [通过](https://github.com/chrenguo-stack/Greenhouse-LoRa-Core/actions/runs/49087588641) |
| [Core #29](https://github.com/chrenguo-stack/Greenhouse-LoRa-Core/pull/29) | M4 / DESIGN-05 整改 · 复核网关来源证明的时延与补发开销 | [7759d53b](https://github.com/chrenguo-stack/Greenhouse-LoRa-Core/commit/7759d53bea6ca7381b46886534b3ce45e6cda8cd) | [通过](https://github.com/chrenguo-stack/Greenhouse-LoRa-Core/actions/runs/49087915114) |
| [Core #30](https://github.com/chrenguo-stack/Greenhouse-LoRa-Core/pull/30) | M4 / DESIGN-06 复审 · 在途撤销与 A1～A8 证据更新 | [1b92e2e3](https://github.com/chrenguo-stack/Greenhouse-LoRa-Core/commit/1b92e2e3408bdb5c8a4843158edbced1f79e8f93) | [通过](https://github.com/chrenguo-stack/Greenhouse-LoRa-Core/actions/runs/49088193068) |
| [Core #31](https://github.com/chrenguo-stack/Greenhouse-LoRa-Core/pull/31) | M4 / DESIGN-04 整改 · 采样批号跨重启连续性与报文容量核验 | [62725f69](https://github.com/chrenguo-stack/Greenhouse-LoRa-Core/commit/62725f6972b74b393ee8f465fa38ea24d8651244) | [通过](https://github.com/chrenguo-stack/Greenhouse-LoRa-Core/actions/runs/49089545157) |
| [Core #32](https://github.com/chrenguo-stack/Greenhouse-LoRa-Core/pull/32) | M4 / DESIGN-05 整改 · R06 存储等待、写入成本与系统资源预算 | [e18f59dc](https://github.com/chrenguo-stack/Greenhouse-LoRa-Core/commit/e18f59dcea529eeb0257819ac2ed07521f0d675a) | [通过](https://github.com/chrenguo-stack/Greenhouse-LoRa-Core/actions/runs/49090502922) |
| [Core #33](https://github.com/chrenguo-stack/Greenhouse-LoRa-Core/pull/33) | M4 / DESIGN-05 整改 · 节点唤醒与网关故障发现等待 | [ca67733a](https://github.com/chrenguo-stack/Greenhouse-LoRa-Core/commit/ca67733adc0ecfdaec13e799bd1b0b14e7ce2578) | [通过](https://github.com/chrenguo-stack/Greenhouse-LoRa-Core/actions/runs/49116287386) |
| [Core #34](https://github.com/chrenguo-stack/Greenhouse-LoRa-Core/pull/34) | M4 / DESIGN-05 整改 · 网关接替排队与双向探测成本 | [7f3d7f4d](https://github.com/chrenguo-stack/Greenhouse-LoRa-Core/commit/7f3d7f4d54fd6075085066cd783d8c2331a04b02) | [通过](https://github.com/chrenguo-stack/Greenhouse-LoRa-Core/actions/runs/49117460327) |
| [Core #35](https://github.com/chrenguo-stack/Greenhouse-LoRa-Core/pull/35) | M4 / DESIGN-05 · CR-01 首版采用双网关八节点，保留高负载验收 | [112a3a14](https://github.com/chrenguo-stack/Greenhouse-LoRa-Core/commit/112a3a1424398b92d27cfaa3e0059ac85a0f3dc1) | [通过](https://github.com/chrenguo-stack/Greenhouse-LoRa-Core/actions/runs/49119614628) |
| [Core #36](https://github.com/chrenguo-stack/Greenhouse-LoRa-Core/pull/36) | M4 / DESIGN-05 · 双网关八节点业务回执复用与健康探测预算 | [e39b2e8b](https://github.com/chrenguo-stack/Greenhouse-LoRa-Core/commit/e39b2e8bf27f3408cd5c57f40472aa4575c5f7c3) | [通过](https://github.com/chrenguo-stack/Greenhouse-LoRa-Core/actions/runs/49121528791) |
| [Core #37](https://github.com/chrenguo-stack/Greenhouse-LoRa-Core/pull/37) | M4 / DESIGN-05 · 按控制节点与采集节点分别核算采样长度和功耗 | [02df18a3](https://github.com/chrenguo-stack/Greenhouse-LoRa-Core/commit/02df18a30129d607aec4521281c1da09966b9dc4) | [通过](https://github.com/chrenguo-stack/Greenhouse-LoRa-Core/actions/runs/49123669249) |
| [Core #38](https://github.com/chrenguo-stack/Greenhouse-LoRa-Core/pull/38) | M4 / DESIGN-05 · 三类节点分次探测与实测准备 | [6d055f2f](https://github.com/chrenguo-stack/Greenhouse-LoRa-Core/commit/6d055f2fa84436d0d2b7cf4f826eef502e3c9b0f) | [通过](https://github.com/chrenguo-stack/Greenhouse-LoRa-Core/actions/runs/49124616391) |
| [Core #39](https://github.com/chrenguo-stack/Greenhouse-LoRa-Core/pull/39) | M4 / DESIGN-06 · Q-V1.1 无板收口复审，出口暂缓 | [a51ab9b7](https://github.com/chrenguo-stack/Greenhouse-LoRa-Core/commit/a51ab9b79203ed2ec3598f3ab94e4b828b96b043) | [通过](https://github.com/chrenguo-stack/Greenhouse-LoRa-Core/actions/runs/49126788593) |
| [Core #40](https://github.com/chrenguo-stack/Greenhouse-LoRa-Core/pull/40) | AGY · docs · 固定多执行体协作与区分规范（方案 A） | [c51773ef](https://github.com/chrenguo-stack/Greenhouse-LoRa-Core/commit/c51773ef8f87ddd4c4b11b545a43236051376774) | [通过](https://github.com/chrenguo-stack/Greenhouse-LoRa-Core/actions/runs/49135585699) |
| [Core #41](https://github.com/chrenguo-stack/Greenhouse-LoRa-Core/pull/41) | M4 / DESIGN-02 · R02 双端撤销与离线在途命令失效 | [e4b902aa](https://github.com/chrenguo-stack/Greenhouse-LoRa-Core/commit/e4b902aad7aa496a6d740b905aaff3d79a539ac0) | [通过](https://github.com/chrenguo-stack/Greenhouse-LoRa-Core/actions/runs/49174248134) |
| [Core #42](https://github.com/chrenguo-stack/Greenhouse-LoRa-Core/pull/42) | M4 / DESIGN-04 · R05 采样持久接收确认与安全清账 | [9c4a1de4](https://github.com/chrenguo-stack/Greenhouse-LoRa-Core/commit/9c4a1de44dafc8b02ddce7a1b42e3d54e09d05a5) | [通过](https://github.com/chrenguo-stack/Greenhouse-LoRa-Core/actions/runs/49176762049) |
| [Core #43](https://github.com/chrenguo-stack/Greenhouse-LoRa-Core/pull/43) | M4 / DESIGN-05 · R06 确认回传、静默检查与集中控制复验 | [04307e69](https://github.com/chrenguo-stack/Greenhouse-LoRa-Core/commit/04307e69e38434bd9aea14515908edea4e06c92c) | [通过](https://github.com/chrenguo-stack/Greenhouse-LoRa-Core/actions/runs/49182177920) |
| [Core #44](https://github.com/chrenguo-stack/Greenhouse-LoRa-Core/pull/44) | AGY · docs · CR-02 / Q-V1.2 采样对齐 N3-W 轻量模式与控制节点市电供电变更 | [2bb05652](https://github.com/chrenguo-stack/Greenhouse-LoRa-Core/commit/2bb05652694a49751d7f52e499930eb16f92f3e9) | [通过](https://github.com/chrenguo-stack/Greenhouse-LoRa-Core/actions/runs/49199814052) |
| [Core #45](https://github.com/chrenguo-stack/Greenhouse-LoRa-Core/pull/45) | AGY · M4 / DESIGN-03 · 无 RTC 远端控制节点认证授时（TS1） | [614c2bd1](https://github.com/chrenguo-stack/Greenhouse-LoRa-Core/commit/614c2bd1976dac6ad50a546b24c4ba14833d6baf) | [通过](https://github.com/chrenguo-stack/Greenhouse-LoRa-Core/actions/runs/49203312060) |
| [Core #46](https://github.com/chrenguo-stack/Greenhouse-LoRa-Core/pull/46) | AGY · M4 / DESIGN-05 · Q-V1.2 轻量采样、Mode 0/3 分家与拆分长稳主机对照 | [81293614](https://github.com/chrenguo-stack/Greenhouse-LoRa-Core/commit/81293614e81a0a61ceb49ca79bf6ab36b00449cb) | [通过](https://github.com/chrenguo-stack/Greenhouse-LoRa-Core/actions/runs/49204251073) |
| [Core #47](https://github.com/chrenguo-stack/Greenhouse-LoRa-Core/pull/47) | AGY · M4 / DESIGN-06 · Q-V1.2 无板收口复审（独立分支 M4 出口通过） | [9e0349a2](https://github.com/chrenguo-stack/Greenhouse-LoRa-Core/commit/9e0349a29cd8681a96cb176a21e5381f17739bff) | [通过](https://github.com/chrenguo-stack/Greenhouse-LoRa-Core/actions/runs/49209293728) |
| [Core #48](https://github.com/chrenguo-stack/Greenhouse-LoRa-Core/pull/48) | AGY · M5 / M5-01·03 · 实板台架授权登记与通用 EWM22M UART/AUX 驱动 | [2696fa60](https://github.com/chrenguo-stack/Greenhouse-LoRa-Core/commit/2696fa6018901cf1ffc28ebd844b6902911ceb1e) | [通过](https://github.com/chrenguo-stack/Greenhouse-LoRa-Core/actions/runs/49211948150) |
| [Core #49](https://github.com/chrenguo-stack/Greenhouse-LoRa-Core/pull/49) | AGY · M5 · 三板 433MHz 实板收口与 CRYPT 跨批次修复（M5 5/6 · 52.5%） | [563ab22c](https://github.com/chrenguo-stack/Greenhouse-LoRa-Core/commit/563ab22c550ef457c48c30e5567cbe4c441b91c3) | [通过](https://github.com/chrenguo-stack/Greenhouse-LoRa-Core/actions/runs/50072856088) |
