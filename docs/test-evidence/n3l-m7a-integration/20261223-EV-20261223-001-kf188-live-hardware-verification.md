# N3-L KF-188 固件实机复验报告（EV-20261223-001）

- **日期**：2026-12-23
- **分支 / 基线**：`fix/n3l-kf188-battery-cycle`（基于 `main` @ `9a4a7e8a717e51f4621eae4082701d5bcd6e1353`，PR #846）
- **验证提交**：`a60a7ed`（含 `43788ea` 电池节点单唤醒两段恢复与错峰回包修复 + `a60a7ed` ESP-IDF `EspIdfEwmPort::read` 帧尾即时返回修复）
- **公开核心仓基线**：`chrenguo-stack/Greenhouse-LoRa-Core` @ `c91725146e17512f1935976b46412a7cd88b371f`（Q-V1.2，零改动）
- **实机环境（已脱敏）**：
  - 3 块 ESP32-C6 + EWM22M-400T22S（均接 50 Ω 433 MHz IPEX 天线，`net_id=0x42`, `channel=23`, `tx_power_dbm=10`）：
    - 板 A：主网关 `gw_n3l_01`（`0x0001`, `standby_gateway=false`, `fw_version=n3l-m7a04`）
    - 板 B：备网关 `gw_n3l_02`（`0x0003`, `standby_gateway=true`, `fw_version=n3l-m7a04-kf188`，含 PR #846 KF-188 网关侧修复）
    - 板 C：电池监测节点 `n3l_sens_01`（`0x0004`, `sensor_battery`, Mode 3 深睡 / 45 s ± 5 s 唤醒，`fix/n3l-kf188-battery-cycle` @ `a60a7ed`，纯电池供电）
  - 独立备用 T1（ARM64 / `aarch64`）：隔离目录 `/tmp/n3l_m7a04_lab`、隔离网络 `n3l-m7a04-lab-net`、隔离端口 `:11883`，运行隔离 Mosquitto 2.1.4 Dynamic Security 与隔离 `greenhouse-manager`；既有 `n3wfc4-*` 容器与生产 T1 **全程零触碰**。

---

## 1. 复验过程顺藤摸瓜发现并根治的 3 个真缺陷

在对 `sensor_battery` 角色执行 KF-188 实机热重启复验时，先后暴露并闭环了 3 个仅在真实硬件/空口时序下触发的底层问题：

1. **电池节点两段探测过早判超时（`n3l_node.cpp:run_battery_cycle`）**：收到备网关 `PROBE_PONG(accepting=0)` 后 `handle_probe_pong()` 立即发出广播发现 `PROBE_PING`，但下一行紧接着把新发出的广播探针直接判超时清掉并进入休眠。已修正为仅对未被切换为发现阶段的原探针执行超时处理。
2. **双网关错峰回包截断（`n3l_node.cpp:drain_rx_and_process`）**：广播发现期间若重启后的原网关先回包（设置 `recovered_active_gw_seen_=true`），次轮读串口使用 `timeout=0` 立即退出，错失晚几十毫秒到达的备网关 `PROBE_PONG`。已增加有界跟进等待（上限 `800 ms`），并在单网关重激活后同步触发同唤醒即时补发 `TELEM`。
3. **ESP-IDF `uart_read_bytes` 满缓冲区死等触发 5 s 看门狗（`n3l_node.cpp:EspIdfEwmPort::read`）**：`uart_read_bytes(port, buf, 128, 2000ms)` 因 40 字节 `PROBE_PONG` 永远填不满 128 字节而每次都阻塞满 `2000 ms`；在 KF-188 两段探测时单次 `loop()` 累计阻塞 `~5.3 s`，实机观测到 `boot_id` 连续从 `23` 跳升至 `27`（4 次 5 s TWDT 复位）。改为 20 ms 切片读取并在收完当前帧（20 ms 串口空闲间隔）后立刻返回，两段恢复总阻塞降至 `~1.4 s` 且正常唤醒 RX 耗时下降约 10 倍。

---

## 2. KF-188 实机三步验收结果（ALL PASS）

| 阶段 | 测试场景 | 实测结果 | 关键实测观测指标 |
| --- | --- | --- | --- |
| **Step 1** | 拔断主网关 `gw_n3l_01`，使电池节点绑定至 `gw_n3l_02`（`n3l-m7a04-kf188`） | **PASS** | `n3l_sens_01` 绑定至 `gw_n3l_02`（`pv=15`, `boot=27`, `seq=2`, `gw2_children=1`） |
| **Step 2** | **单网关 KF-188 热重启自愈**：保持板 A 拔电，热拔插板 B（`gw_n3l_02` 断电 3 s 后重上电，`active_children_count` 清零为 `0`） | **PASS** | 首个唤醒周期 **`t + 39.3 s`** 自动向 `gw_n3l_02` 补发单调 `HANDOVER`（`pv 15 → 16`），`gw_n3l_02` 活动子节点自动从 `0 → 1`，同唤醒立即补发密文 `TELEM`（`seq=4`, `vbat_adc=2.032 V`）；**`boot=27` 零看门狗复位** |
| **Step 3** | **双网关 KF-188 热重启自动脱黑洞**（精确复现 Step 5 故障）：插回板 A（双网关在线、`n3l_sens_01` 仍在 `gw_n3l_02, pv=16`），再次热拔插板 B（`gw_n3l_02` 重启为 `children=0`） | **PASS** | 首个唤醒周期 **`t + 50.4 s`** 收到 `gw_n3l_02` 的 `accepting=0` 后立即广播发现并切回 `gw_n3l_01`（`pv 16 → 17`），同唤醒立即补发密文 `TELEM`（`seq=7`, `vbat_adc=2.033 V`）；**`boot=27` 零看门狗复位** |

---

## 3. 云端回归验证摘要

- C++17 Host + `-Wall -Wextra -Werror` + **ASan/UBSan/LSan**：`test_greenhouse_n3l_core`、`test_greenhouse_n3l_gateway`、`test_greenhouse_n3l_node`（**9/9 套件**，含新增 `test_kf188_battery_cycle_reboot_recovery` 真实错峰回包 TDD 负对照）全量 **PASS**。
- Python N3-L 回归（`43 passed`）、`check_public_repository_safety.py` 与 `validate_test_evidence.py` 全量 **PASS**。
- 剩余挂起项：仅剩 Step 6（`48～72 h` 电池节点深睡续航曲线 / M5-05），待备用 T1 连续稳定运行窗口以安全 `10 dBm` 补齐。

Executed-by: Antigravity
