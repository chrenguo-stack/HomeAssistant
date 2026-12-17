# gh-n3l-wire-v1：N3-L LoRa 空口二进制线协议契约

- **状态**：M6-01 冻结（Wave 0，非生产分支 `feature/n3l-m6-integration`）
- **基线依赖**：`Greenhouse-LoRa-Core` `563ab22c550ef457c48c30e5567cbe4c441b91c3`（Q-V1.2）
- **架构依据**：`docs/adr/0012-n3l-registration-gateway-and-routing.md`
- **固定测试向量**：`protocols/lora/n3l-v1-test-vectors.json`

---

## 1. 通用帧结构（所有帧严格 ≤ 128 字节，大端字节序）

EWM22M 定点传输前导（`target_hi, target_lo, channel`，3 B）由无线驱动在 UART 发送层附加，不包含在下述逻辑帧字节内。

| 偏移 | 长度 | 字段 | 说明 |
| ---: | ---: | --- | --- |
| `0..1` | 2 B | `magic` | 固定 `0x4E, 0x33`（ASCII `"N3"`） |
| `2` | 1 B | `version` | 固定 `0x01` |
| `3` | 1 B | `frame_type` | `0x01..0x07`，见第 2 节 |
| `4` | 1 B | `flags` | 位图；未定义位必须为 `0`（接收端拒绝非零未知位） |
| `5` | 1 B | `payload_len` | 载荷字节数 `0..92`；整帧长度 `= 20 + payload_len + 16 <= 128` |
| `6..7` | 2 B | `src_short` | 发送方 16 位短地址，`0x0001..0xFFFE`（`0x0000`/`0xFFFF` 保留） |
| `8..9` | 2 B | `dst_short` | 接收方 16 位短地址，`0x0001..0xFFFE`；仅 `PROBE_PING (0x05)` 允许 `0xFFFF` |
| `10..11` | 2 B | `key_epoch` | 密钥代次 `>= 1` |
| `12..15` | 4 B | `boot_id` | 节点持久单调启动计数 `>= 1`（存于 NVS `n3l_state`） |
| `16..19` | 4 B | `seq` | 帧序号：遥测=`sample_seq`，控制=`cmd_id`，授时=`sync_seq`，探测/交接=`probe_seq` |
| `20..20+L-1` | `L` B | `payload` | `0x01..0x03` 为 AES-256-GCM 密文；`0x04..0x07` 为明文 |
| `20+L..35+L` | 16 B | `tag` | `0x01..0x03` 为 GCM 16 B 认证标签；`0x04..0x07` 为 HMAC-SHA256 前 16 B |

流式解析器必须基于 `magic + version + frame_type + payload_len` 做边界扫描，不能假设一次 UART 读取等于一个完整帧，且任何校验失败必须保持输出对象不变（fail-closed）。

---

## 2. 密钥隔离与派生规则（ADR-0012 #3 / #6）

1. **端到端应用根密钥 `node_root_key`（32 B）**：每节点独立配发，仅节点与 T1 持有；网关**严禁**持有任何子节点的 `node_root_key`，因此网关无法伪造遥测、控制指令、执行回执或 `TS1` 授时。
2. **单跳链路根密钥 `cluster_link_key`（32 B）**：同系统已授权网关、节点与 T1 共用，仅用于 `PROBE_PING / PROBE_PONG / HANDOVER`，与 MQTT/Wi-Fi 凭据和 `node_root_key` 彻底隔离。
3. **子密钥派生（HMAC-SHA256，输出 32 B）**：

```text
subkey = HMAC_SHA256(
    root_key,
    "N3L-V1|" || purpose || "|" || system_id || "|" || be16(scope_short) || be16(key_epoch)
)
```

| `frame_type` | 名称 | 根密钥 | `purpose` | `scope_short` | 保护方式 |
| --- | --- | --- | --- | --- | --- |
| `0x01` | `TELEM` | `node_root_key` | `"telem"` | `src_short`（节点） | AES-256-GCM (16 B tag) |
| `0x02` | `CMD_REQ` | `node_root_key` | `"cmd_req"` | `dst_short`（节点） | AES-256-GCM (16 B tag) |
| `0x03` | `CMD_ACK` | `node_root_key` | `"cmd_ack"` | `src_short`（节点） | AES-256-GCM (16 B tag) |
| `0x04` | `TIME_SYNC` | `node_root_key` | `"ts1"` | `dst_short`（节点） | HMAC-SHA256 前 16 B |
| `0x05` | `PROBE_PING` | `cluster_link_key` | `"link"` | `0x0000` | HMAC-SHA256 前 16 B |
| `0x06` | `PROBE_PONG` | `cluster_link_key` | `"link"` | `0x0000` | HMAC-SHA256 前 16 B |
| `0x07` | `HANDOVER` | `cluster_link_key` | `"link"` | `0x0000` | HMAC-SHA256 前 16 B |

4. **AES-256-GCM 参数**：
   - `nonce`（12 B）= `frame_type(1B) || 0x00(1B) || be16(key_epoch) || be32(boot_id) || be32(seq)`
   - `aad`（20 B）= `header[0..20)`
   - 必须完整验证 16 B tag 后才暴露明文。
5. **HMAC-SHA256 参数**：
   - `tag`（16 B）= `HMAC_SHA256(subkey, header[0..20) || payload)[0..16)`，使用常量时间比较。

---

## 3. 各帧载荷定义

### 3.1 `0x01 TELEM`（单帧轻量遥测，无逐帧 ACK）
- `flags`：`bit0 = clock_valid`，`bit1 = mains_powered`，其余位为 `0`。
- 明文结构：
  - `uptime_s` (`u32_be`, 4 B)
  - `sampled_unix_s` (`u32_be`, 4 B；`clock_valid=0` 时必须为 `0`)
  - `vbat_mv` (`u16_be`, 2 B；未知为 `0`)
  - `battery_pct` (`u8`, 1 B；`0..100`，未知为 `255`)
  - `presence_mask` (`u16_be`, 2 B；仅允许位 `0..6`)
  - 按升序遍历 `presence_mask` 置位项，每项 5 B：`quality (u8)` + `raw_i32 (i32_be)`。

| 位 | 映射 `gh.telemetry/1` 字段 | 缩放因子（`value = raw / scale`） | `quality != 0` 时 `raw` |
| --: | --- | ---: | --- |
| 0 | `air_temperature_c` | `100` | 必须为 `0` |
| 1 | `air_humidity_pct` | `100` | 必须为 `0` |
| 2 | `co2_ppm` | `1` | 必须为 `0` |
| 3 | `illuminance_lx` | `1` | 必须为 `0` |
| 4 | `soil_temperature_c` | `100` | 必须为 `0` |
| 5 | `soil_moisture_pct` | `100` | 必须为 `0` |
| 6 | `soil_ec_us_cm` | `1` | 必须为 `0` |

`quality` 枚举：`0=ok`、`1=warming`、`2=stale`、`3=fault`、`4=not_present`。T1 解码后 `quality != 0` 的测量值在 `gh.telemetry/1` 中映射为 `null`。

### 3.2 `0x02 CMD_REQ`（授权控制下行，Q-V1.2 D2+H1+R1）
- `seq` 为全节点单调递增的 `cmd_id`（`>= 1`），严禁回绕或复用。
- 明文结构：
  - `path_version` (`u32_be`, 4 B，`>= 1`)
  - `issued_unix_s` (`u32_be`, 4 B)
  - `expires_unix_s` (`u32_be`, 4 B；必须满足 `0 < expires_unix_s - issued_unix_s <= 10`)
  - `action_code` (`u16_be`, 2 B；`0x0001 = NOOP_PING`，`0x0010 = RELAY_SET`)
  - `arg_len` (`u8`, 1 B，`0..32`)
  - `arg_bytes` (`arg_len` B)

### 3.3 `0x03 CMD_ACK`（控制执行回执）
- `seq` 回填对应 `CMD_REQ.cmd_id`。
- 明文结构（固定 17 B）：
  - `path_version` (`u32_be`, 4 B)
  - `status_code` (`u8`, 1 B：`0=EXEC_OK`, `1=REJECT_CLOCK_UNSYNCED`, `2=REJECT_REPLAY`, `3=REJECT_EXPIRED`, `4=REJECT_STALE_PATH`, `5=REJECT_INVALID_ACTION`, `6=EXEC_FAILED`)
  - `executed_unix_s` (`u32_be`, 4 B；未执行时为 `0`)
  - `cmd_high_water` (`u32_be`, 4 B；节点已落盘 NVS `cmd_hw`)
  - `effect_count` (`u32_be`, 4 B；节点累计有效执行次数)

### 3.4 `0x04 TIME_SYNC`（`TS1` 认证授时，fail-closed）
- `boot_id` 绑定目标节点当前 `boot_id`；`seq` 为单调递增 `sync_seq`（`>= 1`）。
- 明文结构（固定 18 B）：
  - `path_version` (`u32_be`, 4 B，`>= 1`)
  - `unix_s` (`u64_be`, 8 B)
  - `error_s` (`u16_be`, 2 B；必须 `<= 5`)
  - `max_age_s` (`u32_be`, 4 B；须在 `60..21600`，默认 `21600` = 6 h)
- 节点冷启动/掉电重启后时钟强制归零（未同步状态），未通过有效 `TS1` 同步或超过 `max_age_s` 时，对任何 `CMD_REQ` 必须返回 `REJECT_CLOCK_UNSYNCED`（绝不执行动作）。

### 3.5 `0x05 PROBE_PING`、`0x06 PROBE_PONG`、`0x07 HANDOVER`
- `PROBE_PING`（9 B）：`path_version (u32_be)` + `nonce_u32 (u32_be)` + `role_code (u8: 1=sensor_battery, 2=control_mains, 3=mixed_mains)`
- `PROBE_PONG`（10 B）：`path_version (u32_be)` + `echo_nonce_u32 (u32_be)` + `gw_status_flags (u8: bit0=mqtt_up, bit1=accepting, bit2=mains)` + `load_pct (u8: 0..100)`
- `HANDOVER`（7 B）：`new_path_version (u32_be)` + `prev_gw_short (u16_be)` + `reason_code (u8: 1=initial_bind, 2=primary_timeout, 3=control_failover, 4=t1_directed)`

---

## 4. 节点 NVS 独立键空间（`n3l_state`）

严禁复用 N3-W 配对命名空间或 M5 台架命名空间 `n3l_m5_b5`。M6 产品组件使用独立 NVS 命名空间 **`n3l_state`**：

| 键名 | 类型 | 语义与恢复规则 |
| --- | --- | --- |
| `schema_ver` | `u16` | 当前固定 `1`；升级/回退不擦除既有高水位键 |
| `boot_id` | `u32` | 每次冷启动自增并落盘（初始 `1`） |
| `cmd_hw` | `u32` | 已受理/执行控制高水位；任何 `cmd_id <= cmd_hw` 必判 `REJECT_REPLAY` |
| `sync_seq` | `u32` | 最近一次有效 `TS1` 序号；重放旧 `sync_seq` 必拒 |
| `path_ver` | `u32` | 当前已确认活动路径代次；旧代次下行必判 `REJECT_STALE_PATH` |
| `active_gw` | `u16` | 当前活动网关短地址（`0x0000` 表示未绑定） |
| `backup_gw` | `u16` | 候选备网关短地址（可选，`0x0000` 表示无） |
| `key_epoch` | `u16` | 当前生效 LoRa 密钥代次 |
