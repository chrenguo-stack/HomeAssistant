# Full-Channel Fallback 双 AP 物理缺陷闭环报告（`KF-176` + `KF-177`）

- 日期：2026-12-08（UTC）
- 分支：`fix/n3w-boot-session-and-f6-rssi-selection-20261208`（PR #830）
- 基准 `main`：`fbf035544c55dec75ce83a24535c0f955f5946cf`
- 关联缺陷：`KF-176`（`GUARDED`）、`KF-177`（`GUARDED`）
- 证据链：`EV-20261208-003` ～ `EV-20261208-009`
- 范围声明：严格排除 Node OTA；全程仅使用用户授权的**备用 T1** 与 3 块测试 ESP32-C6，**未触碰生产 T1 或生产授权清单**；当前构建沿用 `-1.00V` 裸板低电绕过（`PRODUCTION_ELIGIBLE=false`）。

---

## 1. 缺陷 #1（`KF-176`）：首次注册 <60 秒断电 `boot_session` 永久锁死遥测

- **根因**：`SimplePairingClient::finalize_committed_()` 仅提交 `peer`/`broker` 凭据并清除 `ack_store_`，未同步持久化初始 `boot_session=0` 下界；计数器首次落盘被延迟到 60 秒后首个遥测周期。若在首次注册完成后的 60 秒内断电重启，下次启动 `fresh_identity_candidate_=false` 且 NVS 缺计数器，触发防回滚 fail-closed 永久锁死遥测。
- **修复（提交 `3608faa8`）**：
  - 在 `n3w_core.h/.cpp` 新增 `ensure_initial_boot_session_floor(BootSessionStore *)` 与 `BootSessionManager::begin_provisioned(...)`：仅当计数器 `MISSING` 时原子写入并回读校验 `0` 下界；已有合法下界（如修复恢复场景）保持不被降级；遇到 `CORRUPT`/`IO_ERROR`/回验失败则 fail-closed；
  - 在 `SimplePairingClient::finalize_committed_()` 中将 `ensure_initial_boot_session_floor()` 严格置于擦除 `setup_secret_store_` / `pairing_intent_store_` / `ack_store_` 之前；
  - 补齐 C++ 主机单测（`test_boot_session_first_registration_and_fail_closed`）与 Python 契约测试（`test_boot_session_pairing_commit_contract.py`）。
- **实机回归（`EV-20261208-004`，精准制品 `16161375680` / `a4ded3c2...`）**：
  - Mac 离线校验 `PREFLASH_VERIFY=PASS`（`0/12` 禁用桩、`4/4` 正向标记）；
  - `Board-A` 擦除重刷并在备用 T1 定向清理其旧记录后重新扫码注册，LCD 显示「已联机注册」后 **15–20 秒内（`<60s`）** 断电重启并静置 75 秒；
  - 备用 T1 只读核验 `DEFECT1_BOOT_SESSION_LIVE=PASS`：`Board-A` 正常上报 `boot_session_hex=0000000000000001`、`seq=8`、`last_source=direct`，两块中继在线，容器重启 `0/0/0`。

---

## 2. 缺陷 #2（`KF-177`）：双中继强弱 RSSI 优选（`F6`）根因定位、修复与全套回归

### 2.1 实板串口坐实根因（`EV-20261208-005`）

提交 `3608faa8` 在不破坏 R4 生产去桩门禁的前提下，为 `EspNowDriver::recv_cb_` 与 `SimpleProductRuntime`/`SimpleProductComponent` 增加 `rx_ctrl`/`rssi`、候选采集、选型打分与 challenge 超时日志。在 `Board-A` 抓取 85 秒冷启动串口日志确认：

1. **ESP32-C6 独立 ESP-NOW `rx_ctrl->rssi` 完全健康**：8/8 包 `rx_ctrl=1`，真实动态 `rssi=-70 ~ -79 dBm`；
2. **现场跨信道根因**：隔墙的 `Board-B` 当时实际关联在 `AP0` 的 **Ch 6**（`pkt_ch=6 rx_ch=6 avg_rssi=-72 dBm`），而近距 50 cm 的 `Board-C` 工作在 `AP2` 的 **Ch 8**；
3. **跨阶段短路机制**：`Board-A` 进入 `DISCOVERY` 先跑 Stage 1 `FAST`（仅 `1/6/11`），在 Ch 6 收到 `-72 dBm` 的 `Board-B` 后即以 `[1/1]` 冻结采纳，从未进入 Stage 2 全信道扫描去监听 Ch 8 上的强信号 `Board-C`。

### 2.2 跨阶段弱信号补扫修复（方案 B，提交 `a516898` / `4424354`）

- 在 `SimpleProductPolicy` 新增 `fast_accept_min_rssi_dbm{-70}`（范围校验 `[-127, 0]`）；
- 当 Stage 1 `FAST` 采集窗口结束且最强候选精确均值 `< -70 dBm`（整数交叉相乘无截断误差），且法规域内存在非 `1/6/11` 信道时，记录生产安全观测日志 `N3-W Discovery fast-stage weak RSSI escalating to full scan` 并通过 `start_full_scan_(now, /*preserve_selection=*/true)` 保留已有弱候选、升级进入 Stage 2 全信道扫描合并择优；
- 强于或等于 `-70 dBm` 时保持 6.5 秒快速切入；全信道未发现更强中继时照常回落采纳保留的 Stage 1 候选；
- 补齐 5 项 C++ 单测与 Python 契约测试，CI 全量门禁与精准制品 `16173050264`（`4424354`，`esphome==2026.4.3`）全部通过（`EV-20261208-006`）。

### 2.3 实机物理回归矩阵（精准制品 `16173050264` / `4424354`）

| 测试项 | 物理条件 | 关键实测结果 | 证据 ID |
| --- | --- | --- | --- |
| **Mac 离线前置校验** | 制品 `16173050264`（`4424354`） | `FACTORY_BIN_SHA256=e1e89277...`、`OTA_BIN_SHA256=fa6126e7...`、`OTA0_OFFSET=0x10000`、`0/12` 禁用桩、`4/4` 正向标记、`PREFLASH_VERIFY=PASS` | `EV-20261208-007` |
| **跨阶段方案 B 边界与升级** | `Board-B` 在 Ch 6 隔墙 vs `Board-C` 在 Ch 8 50 cm 无遮挡，`AP1` 断电 | `-70 dBm` 精确边界留在 Stage 1；移远至 `-72 dBm` 在 `24.0s` 触发升级全扫，保留 `Board-B`（4 样本均值 `-72 dBm`），拦截 Ch 7/9 邻道泄漏（`reason=6`），Ch 8 采到 `Board-C`（`-38 dBm`），`[2/2]` 选中 `Board-C` 并上报 `boot=5, seq=0..1`，`restarts=0/0/0` | `EV-20261208-007` |
| **同信道 Ch 8 对抗哈希 `F6`** | `Board-B` 擦刷并迁至 `AP2`（Ch 8）隔墙（`HashWin`）vs `Board-C` 在 Ch 8 50 cm（`HashLose`），`AP1` 断电 | Stage 1 0 候选进入 Stage 2；Ch 8 同驻留窗采到先到且赢哈希的 `Board-B(HashWin, -71 dBm, 2 samples)` 与后到输哈希的 `Board-C(HashLose, -41 dBm, 1 sample)`；`[2/2]` 选中 **`Board-C(HashLose)`**，上报 `boot=6, seq=0`，`F6_SAME_CHANNEL_CH8_LIVE=PASS`，`restarts=0/0/0` | `EV-20261208-008` |
| **同启动 `F7` 活跃中继掉电切换** | 保持 `Board-A` 同启动 `boot=6` 与 `AP1` 断电，拔掉活跃中继 `Board-C` | 无缝切至备用中继 `gw=Board-B(HashWin)`（`seq=8→14`），`Board-C` 重新通电后（`boot=3, seq=1..3`）保持稳态零抖动，`STATUS_VERDICT=F7_FAILOVER_TO_BOARD_B_PASS`，`restarts=0/0/0` | `EV-20261208-009` |
| **同启动 `F3` Direct 回切** | 保持 `Board-A` 同启动 `boot=6`，恢复 `AP1`（Ch 3）通电 | 在冷启后退避探测周期触发自动回切 `src=direct, gw=none`（`boot=6, seq=22`），三板均稳态 `direct`，`STATUS_VERDICT=F3_DIRECT_FAILBACK_PASS`，`restarts=0/0/0` | `EV-20261208-009` |

---

## 3. 明确未证明项（`NOT_PROVEN`）

1. 本分支固件仍保留 `-1.00V` 裸板低电绕过（`PRODUCTION_ELIGIBLE=false`），正式发布前需单独恢复 `3.00V` 生产阈值并按发布流程出包；
2. 生产 T1 与生产授权清单全程未触碰；
3. Node OTA 不在本分支范围。
