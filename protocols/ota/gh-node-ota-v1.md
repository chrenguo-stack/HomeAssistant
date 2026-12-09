# 节点 OTA 签名发布与控制协议规范（V1）

- 状态：冻结合同（阶段 1）
- 适用范围：ESP32-C6 监测节点（Wi-Fi 版 / 后续 LoRa 版）、`greenhouse-manager`、离线签名工具、Home Assistant `update` 实体
- 分发目录：`https://ota.hahub.top/node/`（静态只读 HTTPS）

## 1. 总体架构（方案 A + B 融合）

所有节点固件发布均使用同一套离线 Ed25519 签名渠道，支持两种接入场景：

1. **有 T1 主机（方案 A：主机推送指令 + 局域网缓存拉取）**
   - T1 主机定期或按需从 `https://ota.hahub.top/node/` 拉取并验签发布包至本地只读缓存；
   - Manager 按节点 `hardware_model` 与 `fw_build_seq` 匹配升级资格，在 Home Assistant 为每台节点呈现独立 `update` 实体；
   - 用户点击升级后，Manager 通过现有 MQTT 下行通道推一条非保留指令，节点立刻从 T1 局域网 HTTPS 流式拉取 `.bin` 并安装重启；
   - 发布包为全局只读缓存，节点进度按 `node_id` 独立跟踪，天然支持分批灰度升级与新入网旧版本节点后续升级；默认全局并发上限为 `1`（逐台滚动，防中继雪崩）。
2. **无 T1 单机 / 脱离 T1 维护（方案 B：手机扫码本地门户在线拉取 + 本地上传兜底）**
   - 未注册节点（`provisioned == false`）连上 Wi-Fi 后，LCD 第 5 页二维码打开本地 `47113` 设备管理页，提供「连接主机」与「固件更新」；
   - 已注册节点（`provisioned == true`）正常连着 T1 时关闭 `47113` 门户；当连上 Wi-Fi 但连续 ≥ 60 秒连不上 T1（无 MQTT 且无可用中继）时，自动进入受限「离线维护模式」并切出维护二维码，仅允许查看状态与在线/本地刷写带官方 Ed25519 签名的固件（严禁读取凭据或解绑身份）。
3. **V1 范围声明**
   - V1 聚焦 Wi-Fi 直连节点 OTA；纯 ESP-NOW 盲区子节点在 HA 标示“需直连 Wi-Fi 升级”，经中继分片转发留待 V2。

## 2. 硬件匹配与版本比较规则

- **硬件型号匹配**：`hardware_model`（如 `greenhouse-wifi-c6`、`greenhouse-lora-c6`）必须由 Manager 侧与节点端双重严格匹配，绝不跨型号刷写。
- **双字段版本标识**：
  - `fw_version`：展示用版本名（1–64 字符，如 `F1.0-RC2-N3W-TARGET-0.3`、`1.0.0`）；
  - `fw_build_seq`：严格单调递增的正整数代次号（`1, 2, 3...`），避免字符串字典序误判；老固件未上报时按 `0` 兼容处理。
- **升级资格判定**：
  - `node.hardware_model != release.hardware_model` → `HARDWARE_MODEL_MISMATCH`（拒绝）；
  - `node.fw_build_seq < release.minimum_from_seq` → `INCOMPATIBLE_SOURCE_SEQ`（拒绝，需先升级过渡版）；
  - `node.fw_build_seq > release.fw_build_seq` → `DOWNGRADE_REJECTED`（拒绝降级）；
  - `node.fw_build_seq == release.fw_build_seq` 且 `node.fw_version == release.fw_version` → `ALREADY_UP_TO_DATE`（已是最新，不重复安装）；
  - `node.fw_build_seq < release.fw_build_seq` → `UPGRADE_AVAILABLE`（允许升级）。

## 3. 签名渠道目录结构（`/node/`）

```text
https://ota.hahub.top/node/
├── index.json                           # gh.node-ota.index/1（≤ 16 KB）
├── index.json.sig                       # 64 字节原始 Ed25519 签名（覆盖 index.json 原始字节）
└── releases/
    └── <release_sha256>/
        ├── release.json                 # gh.node-ota.release/1（≤ 32 KB）
        ├── release.json.sig             # 64 字节原始 Ed25519 签名（覆盖 release.json 原始字节）
        └── firmware.ota.bin             # ESP32-C6 OTA 镜像（首字节 0xE9，64 KB ~ 4 MB）
```

### 验签与安全硬约束
1. 使用 **Ed25519**（与主机 OTA V1.4.1 共用 OpenSSL 离线签名范式，但使用独立节点签名密钥对）。
2. 公钥信任文件（`gh.node-ota.trust/1`）以 44 字节 SPKI DER（Base64）保存；节点固件同时内置其 32 字节原始公钥做最终验签。
3. JSON 解析严格拒绝重复字段、未知字段、非预期 schema、非法相对路径（如 `..`、绝对路径）与已过期文档（`expires_at_unix <= now`）。
4. 渠道索引 `sequence` 必须满足 `sequence >= trust.minimum_index_sequence` 且不低于已观测高水位（防渠道回退）。
5. `index.json` 条目通过 `release_sha256`、`hardware_model`、`fw_version`、`fw_build_seq` 强绑定到 `release.json`；`release.json` 通过 `firmware.sha256`、`firmware.size_bytes`、`firmware.format` 强绑定到 `firmware.ota.bin`。

## 4. MQTT 控制与状态主题（零新增 ACL）

节点现有 Mosquitto Dynamic Security ACL 已允许：
- 订阅：`gh/v1/<system_id>/out/node/<node_id>/#`
- 发布：`gh/v1/<system_id>/ingress/node/<node_id>/#`

本协议直接复用上述权限边界：

| 方向 | 主题 | Schema | QoS / Retain |
| --- | --- | --- | --- |
| Manager → 节点 | `gh/v1/<system_id>/out/node/<node_id>/ota/command` | `gh.node-ota.command/1` | QoS 1，`retain=false` |
| 节点 → Manager | `gh/v1/<system_id>/ingress/node/<node_id>/ota/status` | `gh.node-ota.status/1` | QoS 1，`retain=false` |

### 防重复与防变砖护栏
- 控制消息强制 `retain=false`，并携带一次性 `job_id` 与短时 `expires_at_unix`；
- 节点收到同版本/旧版本指令直接回报 `ALREADY_INSTALLED`（不擦写 Flash）；
- 节点低电保护或无主电低电量时拒绝刷写并回报 `REJECTED`（`error_code: "low_battery"`）；
- 刷写前自动熄灭状态灯并将 RS485 UART 切高阻断电；
- 固件强制开启 `CONFIG_BOOTLOADER_APP_ROLLBACK_ENABLE=y`，新固件启动健康检查通过后确认提交，否则 Bootloader 自动回滚到上一分区。

## 5. Schema 清单

- [gh.node-ota.trust-1.schema.json](schemas/gh.node-ota.trust-1.schema.json)
- [gh.node-ota.index-1.schema.json](schemas/gh.node-ota.index-1.schema.json)
- [gh.node-ota.release-1.schema.json](schemas/gh.node-ota.release-1.schema.json)
- [gh.node-ota.command-1.schema.json](schemas/gh.node-ota.command-1.schema.json)
- [gh.node-ota.status-1.schema.json](schemas/gh.node-ota.status-1.schema.json)
