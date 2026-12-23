> **历史复核与审议原文** · [V2.0 定稿与编号对照](REMEDIATION.md)优先。下文 T1 出厂装配旧号 KF-188 现为 KF-201。T1 原 EV-20261222-011、012、013 依次映射至 053、054、055。N3-L 记录不变。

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

每版使用全新且仅供实验的本机 Broker，关闭持久化，回环 1883，用户 lab，测试口令由 T105_FIXTURE 提供，禁止连接已部署环境。使用仓库 Manager 测试虚拟环境，将 T105_HASS 指向独立 HA Core 虚拟环境中的 hass（预装 MQTT、Recorder、History、前端等依赖），CHECK 指向 [check_ha.py](https://github.com/chrenguo-stack/HomeAssistant/blob/34555a8da630ad53d6dae5d833e827ec718814b1/docs/test-evidence/n3w-t1-review/check_ha.py) 的绝对路径。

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

---

## 拟议修复方案

[返回八批整改计划](https://github.com/chrenguo-stack/HomeAssistant/blob/34555a8da630ad53d6dae5d833e827ec718814b1/docs/test-evidence/n3w-t1-review/REMEDIATION.md) · 待评审。本节为后续设计，未实施或验收。

### T1-R04 · KF-192、KF-195 · HA 注册表核对

**职责** [Manager](20261222-t1-04-manager.md) 管理退役意图、凭据撤销和 Broker 清理。拟通过 HA 支持的接口在 HA 侧核验设备与实体归属。先在目标版本验证接口可用性、所需权限和历史保留行为。不能安全处理时保留待人工核对项，不直接写入 .storage。

1. 在删除发现配置前保留最小映射，包括系统、永久退役标识、配对代次、MQTT 配置条目、设备标识及属于该节点的实体唯一 ID。处理旧记录时缺证据不得按显示名、实体名前缀或不可用状态推测归属。
2. HA 完成 MQTT 集成加载后重新取得待办清单。逐条核对最新配对关系及设备关联。重放空配置只作在线清理手段。若注册表有残留，使用经验证的接口精确移除属于旧代次的 MQTT 实体。共享设备、其他集成和重新配对条目不得删除。
3. 操作前后二次确认归属和实际列表。接口不可用、身份不唯一、版本变化或请求超时则暂停该项。对已不存在的旧实体按幂等完成处理。返回任务标识与代次，Manager 仅接受对应待办的确认。重启后复查并单独验证历史可查询。

**回归** 复用本报告单温度节点，在线 6→0 为对照。交错发布残留 5 项及离线残留 6 项均应在核对完成后降至 0，再重启仍为 0。另测同名不同设备、用户重命名、共享设备、新配对抢先、接口权限不足和重复任务。分别记录实体、设备、历史三类结果。出现越界匹配时停用自动清理，保留待办及变更前映射，禁止向 Broker 回灌退役发现消息。

---

## 审议意见 [AGY]

2026-12-23 · REVIEW_ONLY · 原则：**保稳定、不增加不必要的系统复杂度**。

1. **KF-192（交错残留 5 项）**：同意从源头（Manager 侧节点互斥与发前复检）根治，不需在 HA 侧新增额外逻辑。源头阻断旧回调后，在线 HA 即可稳定完成 `6 → 0` 清理。
2. **KF-195（HA 离线期间退役残留不可用实体）：强烈反对新增 HA 注册表自动清理代理**
   - **本质判断**：空保留消息清除 Broker 主题后，离线重启的 HA 保留 6 个 `unavailable` 实体，这是 Home Assistant Core MQTT Discovery 的原生机制特性，而非安全漏洞——此时节点凭据已撤销、Broker 无残留、无法继续上报、Recorder 历史按 C-07 完整保留。
   - **复杂度与风险失衡**：拟议方案计划让 Manager 持久化待删实体唯一 ID 映射、再由外部组件/接口调用 HA 注册表管理 API 逐条删实体、二次校验归属并回传确认。这将**首次在系统内打开自动写 HA 注册表的特权控制面**，引入长期 Token 管理、HA 大版本 API 变动兼容及误删用户自定义/重配对实体的严重风险，得不偿失。
   - **推荐处理方式**：不开发 HA 注册表自动删实体功能；在退役操作规范中明确“退役操作应在 HA 在线时执行；若偶发 HA 离线导致界面残留不可用设备，由管理员在 HA 设备页手动删除即可（历史数据自动保留）”，以文档与操作规程结案。

—— **[AGY]**
