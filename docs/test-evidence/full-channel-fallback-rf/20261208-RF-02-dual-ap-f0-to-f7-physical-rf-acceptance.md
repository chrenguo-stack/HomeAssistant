# Full-Channel Fallback 双 AP 物理 RF 验收 — RF-02 F0–F7 实机射频验收与 F6 缺陷记录

- 日期：2026-12-08（UTC）
- 证据编号：`EV-20261208-002`
- 验收分支：`test/n3w-full-channel-fallback-dual-ap-rf-acceptance-20261207`
- 基准源码（`main`）：`fbf035544c55dec75ce83a24535c0f955f5946cf`
- 固件制品：Artifact `16061525800`（`firmware.factory.bin` SHA-256 `8a599a2b95324253e13f1b26dca96f2020ff5c045011e260292641facb645870`，`-1.00V` bench 绕过，`PRODUCTION_ELIGIBLE=false`）
- 观测方式：全程通过备用 T1 只读查询 `/var/lib/greenhouse-manager/n3w/replay.sqlite3?mode=ro`（`n3w_canonical_cursors`）与 3 个容器 `RestartCount`；`F0–F3` 全程未打开 Mac USB 串口，规避 `rst:0x15` 误重启。

## 1. 总体结论（`7 PASS / 1 FAIL` → 本轮整体验收判定 `FAIL`）

- **全信道回退核心链路（`F0`、`F1`、`F2`、`F3`、`F4`、`F5`、`F7`）7/7 全部 PASS**：非 1/6/11 双 AP（Ch 3 ↔ Ch 8）同启动热切换、5 分钟跨 120s 探测稳态、零丢包自动回切 Direct、冷启动首包直达全信道发现、4 分钟全失联 `NO_RELAY` 恢复、以及活跃中继掉电自动切换备用中继均达到甚至大幅优于目标阈值，容器全程零重启。
- **双中继强弱 RSSI 优选（`F6`）连续 3 轮复测 `FAIL (3/3)`**：在 `Board-C` 距 `Board-A` 近距无遮挡（50 cm 及 5 cm）、`Board-B` 隔墙的条件下，3 轮（热切换、5 cm 冷重启、50 cm 冷重启）全部落回平局哈希赢家 `Board-B`，未翻转为更强的 `Board-C`；经 `F6-DIAG` 隔离排查已排除板卡摆反、5 cm 饱和与 `Board-C` 中继故障。

## 2. 逐项实测结果汇总

角色映射（已脱敏）：
- `Board-A (Leaf)`：归属 `AP1`（固定 Ch 3）
- `Board-B (Relay-B)`：归属 `AP2`（固定 Ch 8）；与 `Board-A` 的 3 dB 哈希平局摘要（`N3W-GWSEL-V1`）前缀 `d0a3...`（平局优先）
- `Board-C (Relay-C)`：归属 `AP2`（固定 Ch 8）；与 `Board-A` 的 3 dB 哈希平局摘要前缀 `e5f0...`

| 阶段 | 结果 | 时间窗口（UTC） | 关键实测指标 | 容器重启 |
|---|---|---|---|---|
| **F0** 双 AP Direct 基线（≥3 min） | **PASS** | `09:04:29Z → 09:08:28Z`（4 min） | 3 板全 `direct`；`boot` 全不变（`A:3, B:3, C:1`）；`seq` 各自 +4（`A:67→71, B:69→73, C:2→6`） | `0/0/0` |
| **F1** 断 AP1 同启动热切（Ch 3→Ch 8，≤300s） | **PASS** | `09:11:25Z` 断 AP1 → `09:13:56.379Z` 命中 | **+151s** 切到 `src=relay`（`gw=Board-B`）；同 `boot=3` 零重启；连收 `seq=77, 78`；B/C 稳态 `direct` | `0/0/0` |
| **F2** 5 min Relay 稳态（跨 120s 探测） | **PASS** | `09:19:38Z → 09:24:43Z`（自 `09:13:56Z` 起连续 10 min） | 专用 5 min 窗口内 **5/5 零丢包**（`seq=82→87`，精确 60.0s 周期）；零切网关；同 `boot=3` 零重启 | `0/0/0` |
| **F3** 恢复 AP1 同启动回切 Direct（≤180s） | **PASS** | `09:26:57Z` 恢复 AP1 → `09:28:48.318Z` 命中 | **+111s**（含路由器开机）自动回切 `src=direct`；**零丢包**（`seq=90[relay]→91[relay]→92[direct]→93[direct]`）；`F0→F1→F2→F3` 全程同 `boot=3` 零重启 | `0/0/0` |
| **F4** 断 AP1 + 冷重启全信道发现（≤150s） | **PASS** | `09:33:24Z` 冷启 → `09:34:24.774Z` 命中 | **+60.7s** 冷启动首包 `seq=0` 直接命中 Ch 8 Relay（`boot=4, gw=Board-B`），连收 `seq=0, 1` 零丢失 | `0/0/0` |
| **F7** 杀活跃中继 B → 自动切备用中继 C | **PASS** | `09:38:58Z` 拔 B → `09:41:24.805Z` 命中 | **+147s** 自动切至 `gw=Board-C`；同 `boot=4` 零重启；连收 `seq=7, 8`（60.0s 周期） | `0/0/0` |
| **F5** 全失联 `NO_RELAY` 4 min → 恢复 Direct | **PASS** | `09:52:01Z` 拔 C（AP1+B+C 全断）→ `09:56:02Z`（240s）恢复 AP1 → `09:57:08.197Z` 命中 | 240s 全失联期间零异常；AP1 恢复后 **+66s**（含路由器开机）自动回切 `src=direct`（`seq=22, 23`）；`F4→F7→F5` 全程同 `boot=4` 零重启 | `0/0/0` |
| **F6** 双中继强弱 RSSI 优选（C 强 vs B 弱） | **FAIL (3/3)** | `10:07:08Z`（F6）、`10:14:38Z`（F6-R2）、`10:20:09Z`（F6-DIAG）、`10:27:31Z`（F6-R3） | 3 轮均在 B/C 同时 `direct` 在线下选了隔墙的 `Board-B`，未翻转为近距无遮挡的 `Board-C`（详见第 3 节） | `0/0/0` |

> 说明：执行顺序为 `F0 → F1 → F2 → F3 → F4 → F7 → F5 → F6`，在 `F4` 之后紧接 `F7` 与 `F5` 以复用 `AP1` 断电态，避免无意义重复开关路由器。

## 3. F6 失败详情与隔离排查证据（实机缺陷 #2）

1. **平局哈希顺序**：按 `n3w_simple_product_runtime.cpp` 中 `gateway_selection_digest("N3W-GWSEL-V1", child, relay)` 计算，对于 `Board-A`，`Board-B` 摘要前缀 `d0a3...` 小于 `Board-C` 摘要前缀 `e5f0...`。因此任何落入 `≤ 3 dB` 平局带的比较都会确定性选出 `Board-B`。
2. **三轮复现 + 单步隔离**：
   - **`F6`（`10:07:08Z`，热切换）**：`Board-C` 近距无遮挡、`Board-B` 隔墙，双方均持续 `direct`（`C: seq 1→5`, `B: seq 1→4`）；断 AP1 后 `+150s` 选中 **`Board-B`**（`boot=4, seq=35, 36`）。
   - **`F6-R2`（`10:14:38Z`，冷重启 `boot=5`，C=5 cm vs B=隔墙）**：双方均持续 `direct`（`C: seq 9→11`, `B: seq 9→11`）；冷重启 `+60s` 选中 **`Board-B`**（`boot=5, seq=0, 1`）。
   - **`F6-DIAG`（`10:20:09Z`，隔离验证）**：保持 AP1 断电，拔掉物理上位于隔墙位置的板子 → 确认停止上报的是 **`Board-B`**（停在 `seq=14, 10:19:30Z`），而 **`Board-C`** 继续每 60s `direct` 上报（`seq=14→18`）；随后 `Board-A` 于 `10:23:37.693Z` 成功切换至 **`gw=Board-C`**（`boot=5, seq=8→11`）。**结论：100% 排除板卡拿反，也 100% 排除 `Board-C` 中继功能失效。**
   - **`F6-R3`（`10:27:31Z`，冷重启 `boot=6`，C=50 cm 线性区 vs B=隔墙）**：将 `Board-C` 拉开至 50 cm 排除 5 cm 近场饱和，重新插回隔墙的 `Board-B`，双方均持续 `direct`（`B: boot=5 seq 0→2`, `C: boot=2 seq 22→24`）；冷重启 `+62s` 依然选中 **`Board-B`**（`boot=6, seq=0, 1`）。
3. **当前边界与根因假设**：
   - `select_next_gateway_candidate_()`（`n3w_simple_product_runtime.cpp:965-1024`）排序符号与 3 dB 带计算经源码核对无误；
   - 当前 R4 去桩生产固件的 `n3w_espnow_driver.cpp:586` 仅打印 `size` 和 `channel`，未输出 `rx_ctrl->rssi`，因此本轮无法直接读取板端实际测得的 `rssi_dbm` 数值；
   - 高度怀疑 **ESP32-C6 在未关联 Wi-Fi 的独立 ESP-NOW 模式下 `info->rx_ctrl->rssi` 返回异常/恒定值（或两板实测差值落入 ≤3 dB）**，或全信道 2.25s 停留窗口下候选采集存在系统性偏差，需下一轮独立修复分支加诊断输出直接读出实测 `rssi_dbm` 坐实并修复。

## 4. 明确未证明项（`NOT_PROVEN`）与后续修复计划

1. **未证明项**：
   - Multi-Relay V1 强弱信号 RSSI 优选在 ESP32-C6 真机上的有效性（`F6 FAIL`）；
   - `Board-A` 实际观测到的 `Board-B` / `Board-C` ESP-NOW `rx_ctrl->rssi` 原始 dBm 值；
   - `battery_low_threshold: "3.00"` 恢复后的生产固件构建与回归（当前 `-1.00V` 仅限 bench，不可发布）；
   - 生产 T1 未被触碰，生产发布授权未申请。
2. **后续独立修复分支（与未来 Node OTA 分支严格隔离）**：
   - 修复缺陷 #1（`EV-20261208-001`）：首次注册凭据提交时同步持久化初始 `boot_session` 下界；
   - 定位并修复缺陷 #2（`F6`）：获取 ESP32-C6 独立 ESP-NOW `rx_ctrl->rssi` 实值并修复强弱优选，随后复测 `F6` + `F7` 与 `boot_session` 60 秒内断电回归。
