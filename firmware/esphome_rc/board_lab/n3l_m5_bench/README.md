# N3-L M5 实板台架固件（ESPHome · Q-V1.2）

隔离于 `board_lab`，不修改正式 `f1_0_rc2` 生产固件与 `firmware/esphome_rc/components/`。默认绑定出货板 `ESP32-C6-WROOM-1 + EWM22M-400T22S` 引脚（`UART1 TX=GPIO19, RX=GPIO18, M0=GPIO10, M1=GPIO11, AUX=GPIO20, PWR_ST=GPIO0, VBAT_ADC=GPIO1`，日志走 `USB_SERIAL_JTAG`）。

## 安全红线（B1）

- **未接 50 Ω 433 MHz IPEX 天线前，绝对禁止烧录 `b4_*` / `b6_*` 发射固件**。
- 无天线时只允许烧录 **`b3_no_tx_probe.yml`**（`tx_enabled: false`，配置校验与 C++ 运行时双重锁死，绝不切入 Mode 0、绝不发射）。
- 上电前/中若发现 5V 或 3.3V 轨压异常跌落、异常发热或看门狗连环复位，立即断电停止。

## 阶段一：无天线安全自检（今天即可执行 · B2 + B3）

在 Mac 终端拉取本分支后，插上 1 块 ESP32-C6 + EWM22M-400T22S 板子执行：

```bash
esphome run firmware/esphome_rc/board_lab/n3l_m5_bench/b3_no_tx_probe.yml
```

合格串口日志应看到：
1. `[M5-B3] PID: ...` 与 `[M5-B3] Raw regs 00..06: ...` / `Decoded: ...`（证明 UART1 9600 8N1、GPIO10/11/18/19/20 接线与 AUX 正常）；
2. `[M5-B3] No-antenna interlock check (Mode 0 attempt): TX_BLOCKED_NO_ANTENNA`；
3. `[M5-B3] PASS: mode2_read=OK mode3_sleep=OK tx_blocked=true (safe without antenna)`；
4. 每 10 秒打印 `heartbeat mode=SLEEP_3` 与 `M5 Bench Battery Voltage`（同时用万用表核对 B2 5V/3.3V 轨压与休眠底流）。

## 阶段二：433 MHz 50 Ω 天线装好后双板实测（B4 + B5 + B6）

确认两块板均已拧紧 **433 MHz 50 Ω IPEX 天线** 后，默认参数为 **433.125 MHz（ch=23）、10 dBm 最低台架功率、38400 8N1、2.4 kbps、240 B、定点模式、LBT 开、中继关**（全部使用 `C2` 临时寄存器写入，不磨损模组 EEPROM）：

- **Board 1（网关，Mode 0 常听）**：
  ```bash
  esphome run firmware/esphome_rc/board_lab/n3l_m5_bench/b4_gateway_433.yml
  ```
- **Board 2（B4/B5 市电控制节点，Mode 0 常听 + 冷启动拒控 + `TS1` 授时 + NVS 高水位防重做）**：
  ```bash
  esphome run firmware/esphome_rc/board_lab/n3l_m5_bench/b4_node_control_433.yml
  ```
  - 观察：Board 2 上电发启动通知 → Board 1 先发 1 条授前试探控制 → Board 2 打印 `REJECT cmd_id=... reason=CLOCK_UNSYNCED`（验证 B5 冷启动拒控）→ Board 1 发 `TS1` → Board 2 打印 `TS1 SYNC OK` → 后续控制 `EXEC_OK` 并每 5 条打印 `P50/P95/P99 RTT` + 重复重放拦截 `REPLAY GUARD blocked`；拔插 Board 2 电源可复验断电重授时与 NVS 跨重启防重做。
- **Board 2（B6 电池监测节点，每 60 s 发 1 帧单帧采样后立即进 Mode 3 休眠）**：
  ```bash
  esphome run firmware/esphome_rc/board_lab/n3l_m5_bench/b6_node_sensor_433.yml
  ```
  - 配合万用表电流/电压档实测整机休眠与发送态电流及 48～72 h 电池电压曲线。

## 阶段三：三板双网关主备接替（M5-04 · 控制 ≤ 30 s / 监测 ≤ 120 s）

确认 **3 块板均已拧紧 433 MHz 50 Ω IPEX 天线** 后：
- **Board 1（主网关 `0x0001`）**：`b4_gateway_433.yml`
- **Board 2（备网关 `0x0003`，`standby_gateway: true`，主网关在线时严格静默零发包）**：`b4_gateway_backup_433.yml`
- **Board 3（市电控制节点 `0x0002`，主 `0x0001` / 备 `0x0003`）**：`b4_node_control_433.yml`（测完 ≤ 30 s 控制切备后，可刷 `b6_node_sensor_433.yml` 测 ≤ 120 s 监测切备）

观察流程：三板上电稳定后（备网关打印 `STANDBY (silent)`），直接**拔掉主网关 Board 1 电源** → 控制节点在 ~18 s 内自动打印 `NODE SWITCH active_gw 0x0001 -> 0x0003` → 备网关立刻 `ACTIVATED by handover` 并在 ≤ 30 s 内确认首条新控制命令 `EXEC_OK` + 验证跨网关防重放 `REPLAY_GUARD_OK`。

