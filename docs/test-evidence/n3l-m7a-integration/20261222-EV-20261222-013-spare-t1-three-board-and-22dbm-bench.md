# N3-L M7-A-04 独立备用 T1 三板实机联调、22 dBm 轨压复测与 KF-188 闭环报告（EV-20261222-013）

- **日期**：2026-12-22
- **基线提交**：`main` @ `ebbaca8f1ac456b7405db9e2acc38b59d97e0e88`（已合入 M7-A-01 #841、KF-187/184 #842、M7-A-02 #843、M7-A-03 #844、M7-A-04 云端预检 #845）
- **公开核心仓基线**：`chrenguo-stack/Greenhouse-LoRa-Core` @ `c91725146e17512f1935976b46412a7cd88b371f`（Q-V1.2，零改动）
- **实机环境（已脱敏）**：
  - 3 块 ESP32-C6 + EWM22M-400T22S（全部已确认接牢 50 Ω 433 MHz IPEX 天线，`net_id=0x42`, `channel=23`）：
    - 板 A：主网关 `gw_n3l_01`（`0x0001`, `standby_gateway=false`, `fw_version=n3l-m7a04`）
    - 板 B：备网关 `gw_n3l_02`（`0x0003`, `standby_gateway=true`, `fw_version=n3l-m7a04`）
    - 板 C：市电控制节点 `n3l_ctrl_01`（`0x0002`, `control_mains`，先后测试 `10 dBm` 联调与 `22 dBm` 纯电池满功率轨压复测）
  - 独立备用 T1（ARM64 / `aarch64`）：在临时隔离目录 `/tmp/n3l_m7a04_lab`、隔离网络 `n3l-m7a04-lab-net` 与隔离端口 `:11883` 启动隔离 Mosquitto 2.1.4 Dynamic Security（`allow_anonymous false`、`global_plugin /usr/lib/mosquitto_dynamic_security.so`）与隔离 `greenhouse-manager`（`GH_SYSTEM_ID=gh_m7a04_lab`，显式开启 `GREENHOUSE_N3L_ENABLED=true`、`GREENHOUSE_N3L_HA_DIAGNOSTICS_ENABLED=true`、`GREENHOUSE_N3L_HA_CONTROL_ENABLED=true`，保持 `GREENHOUSE_N3L_HA_RELAY_CONTROL_ENABLED=false`）。
  - 备用 T1 上既有 `n3wfc4-*` 容器、生产 T1、线上 Mosquitto/ACL 与 `firmware/esphome_rc/f1_0_rc2/` **全程零触碰**。

---

## 1. Step 4 · 独立备用 T1 三板全栈整机联调结果（PASS）

| 序号 | 验收项 | 结果 | 关键实测观测指标 |
| --- | --- | --- | --- |
| 1 | **双网关 Mosquitto 2.1.4 DynSec 并发在线与 KF-185 实机复验** | **PASS** | `gw_n3l_01`（`ghg_gw_n3l_01`）与 `gw_n3l_02`（`ghg_gw_n3l_02`）并发在线且 `radio_healthy=true, lease_state=active, fw_version=n3l-m7a04`；重刷前旧固件的 MAC 后缀客户端 ID 被 Mosquitto 2.1.4 DynSec 严格拒绝（`disconnected: not authorised`），实机正/负对照双通过 |
| 2 | **实机密文 `TELEM` + HA 发现 + 零密钥泄露** | **PASS** | 板 C 密文 `TELEM`（`boot_000000000000000b`）经活动网关转发并解密验签，发布规范 `gh.telemetry/1` 与 HA MQTT Discovery，诊断与发现负载零密钥字段泄露 |
| 3 | **两级受控下行与协议安全防线** | **PASS** | ① `relay_set` 在 `GREENHOUSE_N3L_HA_RELAY_CONTROL_ENABLED=false` 时被拦截（`code=relay_control_disabled`，零射频发射）；<br>② `QoS-0` 控制帧被拒收（`code=n3l_control_qos_invalid`）；<br>③ 越过板 C 留存自 M6 的 NVS 防重放高水位：`cmd_id=2, 5, 6` 均实机回传密文 `CMD_ACK(reject_replay)`（往返 `1.26 s`）；<br>④ `cmd_id=8` 在途期间触发保护性切备（`gw_n3l_02 → gw_n3l_01, pv 6 → 7`），Manager 原子落库标记 `superseded`（KF-187）；<br>⑤ `TS1` 实机验证 60 s 防风暴冷却（`ts1_cooldown_active`），冷却后 `sync_seq=4` 校时成功；<br>⑥ `cmd_id=11`（`noop_ping`）经 `gw_n3l_01` 实机返回 **`exec_ok`** |
| 4 | **物理热拔活动网关切备 + 切备后即刻可控 + HA 离线感知** | **PASS** | 物理拔断 `gw_n3l_01` 供电后 **`5.48 s`** 完成 `HANDOVER` 至 `gw_n3l_02`（`pv 7 → 8`，远优于 `≤ 30 s` SLA）；切备后首条 `noop_ping`（`cmd_id=12`）即刻经 `gw_n3l_02` 返回 **`exec_ok`**；HA 网关诊断面于 **`42.0 s`** 自动将 `gw_n3l_01` 标记为 `online=false` |

---

## 2. Step 5 · `22 dBm` 满功率瞬态轨压复测（纯电池，15 分钟）

> **硬件安全红线**：测试前确认板 C 已接牢 50 Ω 433 MHz IPEX 天线，刷写临时 `tx_power_dbm: 22`（`control_mains`，每 8 s 探针 + 每 30 s 遥测 + 3 次 `noop_ping`），拔掉 USB 改为**纯电池供电**连续运行 15 分钟（`864.2 s` 有效实时窗口）。

### 实测汇总数据

| 指标 | 实测值 | 门槛 / 参考 | 判定 |
| --- | --- | --- | --- |
| 有效采样数 / 窗口时长 | `26` 条（`seq=65..93`，`864.2 s`） | `>= 12 min` | 覆盖完整 |
| Brownout / 意外重启（`boot_id_changes`） | **`0`**（稳定 `boot_000000000000000e`） | `0` | **PASS** |
| EWM22M 供电轨实测（仪表观测） | 恒定 **`4.95 V`** | 稳定无塌陷 | **PASS** |
| 电池静态 ADC / 换算 VBAT（1:2 分压） | `2043–2046 mV`（≈ **`4.09 V`**，满电） | — | — |
| **发射瞬态谷值 ADC / 换算 VBAT** | **`1679 mV`（≈ `3.358 V`，瞬态压降 `−728 mV`）**；另捕获 `1688 mV`（`3.376 V`）、`1685 mV`（`3.370 V`） | `VBAT >= 3.30 V`（全电量区间裕量） | **风险触发（裕量仅 58 mV）** |
| 有效 PDR（去重） | **`86.67%`**（按序号 `26/29 = 89.7%`，最大间隔 `66.9 s`） | `>= 95%` | **FAIL（低于门槛）** |

### 工程拍板结论

1. 满电（`~4.09 V`）条件下虽然未触发 Brownout 复位且 EWM22M 5 V 升压轨稳在 `4.95 V`，但电池端在 `22 dBm` 发射瞬间出现了高达 **`−728 mV`** 的瞬态压降（最低拉至 `~3.358 V`，距 `3.30 V` 底线仅剩 `58 mV`）。一旦锂电池放电进入中段（`~3.80 V`），同等压降必然拉穿 `3.30 V` 触发欠压复位；同时近距 `22 dBm` 下 PDR 跌至 `86.7%`（低于 `95%` 门槛）。
2. **明确结论**：**当前硬件维持默认 `10 dBm` 发射功率，不放开 `22 dBm` 商用默认值**；待后续硬件改版加强电池端低 ESR 储能电容后再复测 `22 dBm`。

---

## 3. 实机发现并同步闭环的问题

### 3.1 KF-188（实机发现并已代码闭环）：备网关重启后单播 `PROBE_PING` 路由黑洞

- **实机现象**：`n3l_ctrl_01` 切备至 `gw_n3l_02`（`standby_gateway=true, pv=8`）后，若 `gw_n3l_02` 重启导致内存活动子节点表清空（`active_children_count=0`），`gw_n3l_02` 仍对 `n3l_ctrl_01` 发来的**单播** `PROBE_PING` 回复含 `kProbePongFlagAccepting` 的“健康 `PROBE_PONG`”，导致节点以为链路健康不发 `HANDOVER`，随后所有上行 `TELEM` 被 `gw_n3l_02` 静默丢弃、所有下行命令被 `not_active_child` 丢弃（`dropped_frames=3`），形成永久黑洞；拔断 `gw_n3l_02` 后 `22 s` 节点切回 `gw_n3l_01` 立即恢复。
- **最小闭环修复（零线格式变更、零 `Greenhouse-LoRa-Core` 变更）**：
  1. `firmware/esphome_rc/components/greenhouse_n3l_gateway/n3l_gateway.cpp`（`handle_probe_ping`）：当收到发给本网关的**单播** `PROBE_PING` 且该子节点当前不在本网关活动表中时，清除 `kProbePongFlagAccepting` 标志位（广播发现探针仍按容量回复完整健康标志），促使节点零等待进入广播发现并切备/重激活。
  2. `firmware/esphome_rc/components/greenhouse_n3l_node/n3l_node.cpp`（`handle_probe_timeout`）：单网关场景下若广播发现仅收到原活动网关恢复应答，超时后主动补发单调递增 `HANDOVER(path_ver + 1)` 激活重启后的原网关并同步 T1 路由表。
- **验证**：新增 `test_kf188_unicast_probe_to_rebooted_inactive_gateway`（网关侧）与 `test_kf188_gateway_reboot_recovery_dual_and_single_gateway`（节点单/双网关双路径），均经先验失败负对照验证后，在 `-Wall -Wextra -Werror` 与 **ASan + UBSan** 下全量通过。

### 3.2 `tools/n3l_m7a04_acceptance.py` 实机工具修正

- `EnduranceAccumulator.add_document()` 改为优先读取规范 `gh.telemetry/1` 的 `power.battery_v` / `power.battery_pct`（兼容回退 `measurements`）；
- `monitor-endurance` 新增可选 `--client-id` 参数以兼容 Mosquitto DynSec 绑定 `clientid`，并在实时采集中忽略初始历史 retained 消息。

---

## 4. 挂起与未验证项（显式留痕）

1. **Step 6 · `48～72 h` 电池节点深睡续航曲线（M5-05 挂账）**：因近期备用 T1 存在重启计划，本次主动挂起，待备用 T1 连续稳定运行窗口再以安全默认 `10 dBm` 补齐 `48～72 h` 实机曲线并关闭 M5-05。
2. **KF-188 固件侧实机复刷验证**：代码与 C++17 ASan/UBSan 回归已通过，待下次刷机窗口复刷备网关并复验热重启自动脱黑洞。
3. **生产 T1 任何变更与分支合入 `main`**：仍处于冻结未授权状态。

Executed-by: Antigravity
