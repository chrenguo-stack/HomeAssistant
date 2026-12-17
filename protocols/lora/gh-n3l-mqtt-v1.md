# gh-n3l-mqtt-v1：N3-L 网关 ↔ T1 MQTT 与注册兼容契约

- **状态**：M6-01 冻结（Wave 0，非生产分支 `feature/n3l-m6-integration`）
- **上游协议**：`protocols/mqtt/gh-mqtt-v1.md`、`docs/adr/0012-n3l-registration-gateway-and-routing.md`
- **关联 Schema**：
  - `protocols/lora/schemas/gh.lora.frame-1.schema.json`
  - `protocols/lora/schemas/gh.lora.tx-1.schema.json`
  - `protocols/lora/schemas/gh.lora.gw-status-1.schema.json`

---

## 1. Topic 映射与安全开关

所有 N3-L 主题沿用 `gh/v1/<system_id>/` 根路径；`greenhouse-manager` 中 N3-L 集成路径默认由显式配置开关 **`n3l_enabled: false`** 隔离，关闭时不订阅、不注册新路由、不改变任何既有 N3-W 路径。

| 方向 | Topic | Schema | QoS / Retain | 说明 |
| --- | --- | --- | --- | --- |
| 网关 → T1 | `gh/v1/<sid>/ingress/gateway/<gw_id>/<node_id>/frame` | `gh.lora.frame/1` | QoS 1 / false | 透明封装子节点原始 LoRa 帧（`TELEM`、`CMD_ACK`、`HANDOVER`）。与 N3-W `gh.relay/2` 通过 `schema` 字段分流 |
| 网关 → T1 | `gh/v1/<sid>/ingress/gateway/<gw_id>/status` | `gh.lora.gw-status/1` | QoS 1 / false | 网关 15 s 心跳、45 s 失联判定、在线与供电状态、当前服务子节点数 |
| T1 → 网关 | `gh/v1/<sid>/out/gateway/<gw_id>/tx` | `gh.lora.tx/1` | QoS 1 / false | T1 定向下发单条 LoRa 帧（`CMD_REQ`、`TS1`、`HANDOVER`），携带 `path_version` 与 `expires_at_s` |
| T1 → HA | `gh/v1/<sid>/state/<node_id>/telemetry` | `gh.telemetry/1` | QoS 1 / true | **完全复用**既有规范状态主题与 `N3wCanonicalIngressCoordinator`，HA 零新增实体 |

---

## 2. 网关准入与单活路径约束（ADR-0012 #3 / #4 / #5）

1. **不动既有 N3-W `dynsec_plan.py` 回归基线**：N3-L 网关权限除 Broker ACL 外，由 Manager 在**应用层强制核验**独立网关租约表（`gateway_id`、`system_id`、有效期 `expires_at`、撤销标记）。未授权、租约过期、已退役或归属不匹配的网关上报一律直接拒绝并计数。
2. **双层校验**：
   - 外层：校验 Topic `system_id` / `gateway_id` / `node_id` 与 JSON 载荷一致，且网关持有有效转发租约。
   - 内层：按目标节点的 `node_root_key` 解密/验签 `frame_b64`；校验 `src_short` 匹配该 `node_id` 的唯一短地址映射。
3. **遥测多入口最新有效胜出**：`TELEM` 解密映射为 `gh.telemetry/1` 后进入 `N3wCanonicalIngressCoordinator`，严格按 `(node_id, boot_id, seq)` 判定新旧；不因 `path_version` 阻断有效延迟遥测，重复帧不重复入库或触发 HA 自动化。
4. **控制单发与 `CLOCK_UNSYNCED` 自动自愈**：
   - 每个子节点同一时刻至多 1 条已提交活动路径（`active_gateway_id` + 单调 `path_version`）和 1 条未决控制。
   - 仅当前 `active_gateway_id` 且当前 `path_version` 的下行任务可发布到 `out/gateway/<gw_id>/tx`；网关收到过期或旧代次任务必须本地丢弃不发射。
   - 当 T1 收到 `CMD_ACK(REJECT_CLOCK_UNSYNCED)` 时，记录拒控并自动向当前活动网关下发最新签名 `TS1`（遵循最小补发间隔保护，防止风暴）。

---

## 3. 注册档案向后兼容扩展（ADR-0012 #1 / #2）

LoRa 节点与 Wi-Fi 节点共用既有 Wi-Fi 直连首次注册流程，**严禁经 LoRa 代理注册**。节点档案仅增量追加以下可选字段（旧 N3-W 节点缺省视为 `transport="wifi"`）：

| 字段 | 类型 | 约束与默认值 |
| --- | --- | --- |
| `transport` | `string` | `"wifi"`（默认）或 `"lora"` |
| `lora_short_addr` | `integer` | `1..65534`（`0x0001..0xFFFE`），同 `system_id` 内唯一；`transport="lora"` 时必填 |
| `lora_role` | `string` | `"sensor_battery"` / `"control_mains"` / `"mixed_mains"` / `"gateway_mains"` |
| `lora_key_epoch` | `integer` | `>= 1`，与节点 NVS `n3l_state.key_epoch` 一致 |

---

## 4. 组件目录与 Wave 1 互斥写域边界

遵循 `docs/development/module-lifecycle-rules.md`，零改动 `firmware/esphome_rc/f1_0_rc2/` 与 `board_lab/n3l_m5_bench/`：

| 目录 / 模块 | 阶段与所有权 | 职责边界 |
| --- | --- | --- |
| `protocols/lora/` | Wave 0 冻结（后续只读） | 契约文档、JSON Schema、跨语言固定测试向量、`core-pin.json` |
| `firmware/esphome_rc/components/greenhouse_n3l_core/` | Wave 0 冻结接口（Worker A/B 只读依赖） | 同步 `Ewm22mDriver`、`CryptoBackend` 抽象、线协议编解码、`NodeClock`、`NvsStateStore` 接口与主机 C++ 测试 |
| `firmware/esphome_rc/components/greenhouse_n3l_node/` + `firmware/esphome_rc/n3l/node_*.yml` | Wave 1 Worker A 独占 | Mode 0 市电控制/混合与 Mode 3 电池监测节点状态机、随机抖动上报、探针与切备、NVS 恢复 |
| `firmware/esphome_rc/components/greenhouse_n3l_gateway/` + `firmware/esphome_rc/n3l/gateway_*.yml` | Wave 1 Worker B 独占 | LoRa↔MQTT 透明桥接、备网关静默、下行过期/代次拦截、心跳与 `CLOCK_UNSYNCED` 自愈协作 |
| `host/greenhouse-manager/src/greenhouse_manager/runtime/n3l_*.py` + 对应 `schemas/` & `tests/` | Wave 1 Worker C 独占 | Python 线协议编解码、网关租约与单活路由、授权控制与 `TS1` 签发、`n3l_enabled` 开关接线 |
