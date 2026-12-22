# T1-05 · N3-W Home Assistant 专项复核

2026-12-22 UTC · REVIEW_ONLY · 退役验收仍有缺口。仅在云端隔离环境执行，未触碰现场设备、凭据或生产配置，未合并修复。

## 基线与方法

- 发布候选 2574a367174126c79046ae30d078fdb2a92c6fea，主仓 ebbaca8f1ac456b7405db9e2acc38b59d97e0e88。沿用 [T1-04](20261222-t1-04-manager.md) 审阅记录。两版的 ha_discovery.py、ha_update.py、ingest.py 及 HA 引导组件内容一致。
- [部署锁文件](../../../infra/n3w-t1/production/image-lock.json) 的基准为 linux/arm64 2026.10.0。云端完整镜像解压超过磁盘容量，改用 PyPI Home Assistant Core 2026.10.0、Python 3.14.10、独立 Mosquitto 2.1.2、临时 Recorder SQLite，运行于 x86_64。协议交互、注册表及历史写入均使用真实组件。摄像头模块提示缺少 libturbojpeg，本次不涉及图像。
- [生产配置](../../../infra/n3w-t1/production/homeassistant-configuration.yaml) 使用 default_config 和 n3w_mqtt_bootstrap。实验改为精简配置，保留引导组件，临时副本只替换测试口令文件路径，加入观察组件，通过 HA 注册表 API 修改一个显示名。逐条发送 Manager 构建的 QoS 1 保留消息。模拟节点和消息交错，未运行整个 Manager 服务、生产 ACL、USB 流程或真实 OTA。未覆盖 2026.10.4、ARM64、界面渲染或断电。
- 两版各 96 项定向测试通过。覆盖引导配置创建、已有条目不匹配或禁用时拒绝、文件权限、自动发现、更新入口、退役、历史投影异常及 OTA 数据和监控证据。两套测试存在重叠。

## 正常路径

1. 引导组件首次报告 created，重启后 existing_match。单温度样本产生 6 个实体，包含温度、固件、节点标识、供电、低电量和连接状态，归属同一设备。
2. 向 Manager 传入模拟时钟，越过默认 180 秒阈值。HA 温度从 25.0 变为 unavailable，连接从 on 变为 off。第二条读数使其恢复到 26.5 和 on。未测墙钟调度延迟。
3. HA 进程重启后无需新样本，读数恢复为 26.5。逐项比较实体 ID、实体注册记录 ID、设备 ID、MQTT 配置条目 ID 和显示名，均保持一致，用户改名 Bed A 保留。只读查询 Recorder，确认停报前、停报和恢复读数均在。未验证长期统计或备份还原。
4. HA 在线并完成发现时，按顺序清理五个主题，测得 MQTT 实体数从 6 降为 0。仅统计本实验的活动实体注册条目，不代表历史行或设备注册表被删除。
5. 通过真实 MQTT 发现发布测试投影。DISCOVERED 时有更新实体、系统状态和准备按钮，READY_TO_INSTALL 时准备按钮撤下，剩 2 项。更新实体为 on。夹具未提供完整产品事务快照，系统状态按 ha_update.py 的保护逻辑显示“状态不可用”。未点击按钮或发送安装指令。

## 退役异常及验收建议

|场景|Broker 与 HA 的处理|实测结果|
|---|---|---|
|正常在线|HA 已加载设备配置，收到全部删除消息|6 → 0|
|KF-192，建议 P1|先删除设备发现配置，插入旧回调的遥测、可用性和两条发现消息，再清理其余四个主题|留下 5 项，连接实体消失。重启后仍为 5 项，温度不可用。待 HA 完成发现后重发完整清理，降为 0|
|KF-195，建议 P2|HA 正常停止，期间清空五个主题，再启动 HA|新订阅未读到保留消息。HA 仍有 6 项，全部不可用。再次发清理消息后观察 4 秒仍有 6 项|

**KF-192** 的消息顺序来自上批并发复现。本轮在空白的活动实体列表上回放该顺序，验证 HA 消费结果。5 项对应单温度夹具的一个传感器与四项诊断，现场数量取决于测量字段。应先在 Manager 阻断退役前已受理的旧发布，再做最终清理。验收同时检查 Broker 新订阅与 HA 实体列表，重启后复查。

**KF-195** 即使没有旧回调也能触发。MQTT 空保留消息会删除 Broker 中的值，离线客户端重连时收不到这次删除事件。HA Core 2026.10.0 的 components/mqtt/discovery.py 第 245–295 行通过当前进程已发现的组件生成清理映射。实测再次发送空配置时日志提示找不到可清理的设备组件。历史保存符合 [C-07](../../development/c07-node-retirement.md) 的策略，风险在于当前实体列表仍有失效项。未证明永久残留、凭据恢复或节点仍可上报。

建议为离线退役增加待核对记录。HA 上线后用受支持的注册表接口核对已永久退役的标识，精确处理残留实体，保留历史和新配对设备。避免直接编辑 .storage。测试脚本只在临时夹具内恢复虚拟样本以便重置对照，禁止用此方法恢复生产退役节点。

## 复验与证据

每版使用全新且仅供实验的本机 Broker，关闭持久化，回环 1883，用户 lab，测试口令由 T105_FIXTURE 提供，禁止连接已部署环境。使用仓库 Manager 测试虚拟环境，将 T105_HASS 指向独立 HA Core 虚拟环境中的 hass（预装 MQTT、Recorder、History、前端等依赖），CHECK 指向 [check_ha.py](check_ha.py) 的绝对路径。

```bash
umask 022; python -m pytest -q --tb=short tests/tools/test_n3w_ha_mqtt_bootstrap_component.py tests/tools/test_n3w_t1_core_updater_ha_{data_evidence,monitoring_evidence,storage_policy_review}.py host/greenhouse-manager/tests/runtime/test_{ha_discovery,ha_update,node_retirement_runtime,history_projection_fault_matrix,mqtt_history_service}.py
PYTHONPATH=host/greenhouse-manager/tests/runtime python "$CHECK"
```

脚本断言复现现有异常，正常退出表示复现成功。整改后应将两处残留断言改为零实体。实验调试中补齐了 Core 依赖、修正 Recorder 同名列查询，并在重启后留出发现加载时间。主仓实验检查新连接未收到保留消息，候选版增加五条订阅均获确认的断言。

|版本|定向测试 PASS|隔离集成 FAIL（退役目标未满足）|
|---|---|---|
|候选|EV-20261222-027|EV-20261222-029|
|主仓|EV-20261222-028|EV-20261222-030|

TEST_EVIDENCE_IDS=EV-20261222-027,EV-20261222-028,EV-20261222-029,EV-20261222-030
