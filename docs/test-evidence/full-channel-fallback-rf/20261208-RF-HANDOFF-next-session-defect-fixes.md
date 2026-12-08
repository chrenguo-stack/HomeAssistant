# Full-Channel Fallback 双 AP 物理 RF 验收 — 跨对话交接文档（转入两项真机缺陷修复）

- 交接日期：2026-12-08（UTC）
- 已归档验收分支：`test/n3w-full-channel-fallback-dual-ap-rf-acceptance-20261207`
- 基准 `main` 提交：`fbf035544c55dec75ce83a24535c0f955f5946cf`（未改动）
- 关联证据编号：`EV-20261207-013`（RF-00 统一构建）、`EV-20261208-001`（RF-01 烧录前校验与 3 板入网 + 缺陷 #1）、`EV-20261208-002`（RF-02 F0–F7 实机射频验收 7 PASS / 1 FAIL + 缺陷 #2）
- 遗留未归档关键知识：`UNARCHIVED_CRITICAL_KNOWLEDGE=0`

## 1. 上一轮结论速览

在精确 `main`（`fbf03554`）统一固件制品（GitHub Actions Run `47821125880` / Artifact `16061525800`，ESPHome `2026.4.3`，`firmware.factory.bin` SHA-256 `8a599a2b95324253e13f1b26dca96f2020ff5c045011e260292641facb645870`，保留 `-1.00V` bench 低电绕过，`PRODUCTION_ELIGIBLE=false`）上完成了 3 块 ESP32-C6、双非 1/6/11 信道 AP（AP1 固定 Ch 3 / AP2 固定 Ch 8）对接备用 T1 的全量 `F0–F7` 实机验收：

- **7/8 阶段实测 PASS**：
  - `F0`（4 min 双 AP Direct 基线）：PASS（零重启、容器 `0/0/0` 重启）
  - `F1`（断 AP1 同启动 Ch 3→Ch 8 热切 Relay）：PASS（`+151s ≤ 300s`，同启动零重启）
  - `F2`（5 min Relay 稳态跨 120s 探测）：PASS（5/5 零丢包，每 60.0s 精准一包，零切网关）
  - `F3`（恢复 AP1 同启动自动回切 Direct）：PASS（`+111s`，零丢包，`F0→F3` 全程同启动）
  - `F4`（断 AP1 + 冷重启全信道发现）：PASS（`+60.7s`，冷启首包 `seq=0` 直达零丢失）
  - `F5`（AP1+B+C 全失联 240s 后恢复 AP1）：PASS（`+66s` 同启动自动恢复 Direct）
  - `F7`（拔掉活跃中继 B 自动切换备用中继 C）：PASS（`+147s` 同启动切至 C）
- **1/8 阶段实测 FAIL**：
  - `F6`（双中继强弱 RSSI 优选）：**3/3 FAIL**（`Board-C` 50 cm / 5 cm 无遮挡连输 3 次给隔墙的 `Board-B`）
- **额外确认 1 个严重产品缺陷**：
  - 首次注册完成后 **< 60 秒内断电/重启** 会因 `boot_session` 延迟落盘永久锁死遥测。

详细记录见：
- `docs/test-evidence/full-channel-fallback-rf/20261207-RF-00-exact-firmware-build-and-binding.md`
- `docs/test-evidence/full-channel-fallback-rf/20261208-RF-01-preflash-3board-flash-and-onboarding.md`
- `docs/test-evidence/full-channel-fallback-rf/20261208-RF-02-dual-ap-f0-to-f7-physical-rf-acceptance.md`

## 2. 新对话任务目标（基于 `main` 新开独立修复分支）

用户已明确批准：**基于 `main`（`fbf03554`）新开一个独立修复分支**（如 `fix/n3w-boot-session-and-f6-rssi-selection-20261208`），依次完成以下两项真机缺陷的根因修复、主机单测/契约测试、CI 构建与实机回归验收：

### 任务 A：修复缺陷 #1 — 首次注册后 <60 秒断电永久锁死遥测（`boot_session` 延迟落盘）

- **源码位置**：`firmware/esphome_rc/components/greenhouse_n3w_core/greenhouse_n3w_core.h`（`begin_boot_session_if_needed_()`，约 L498–L524）及首次注册落盘路径（`n3w_simple_product_component.cpp`）。
- **已坐实根因**：
  - 首次注册成功写入 `peer` + `broker` NVS 凭据后，并未同步写入 `boot_session_store_` 初始下界；
  - 计数器初始化拖到 60 秒后第一次 `publish_n3w_telemetry` → `take_telemetry_identity()` 才执行；
  - 注册后 <60 秒断电重启时，`fresh_identity_candidate_` 已变为 `false`，读到 `StoreStatus::MISSING` 后触发防回滚 fail-closed：
    `[E][n3w_boot_session:508]: Provisioned identity has no durable boot-session counter` → `greenhouse_n3w_core was marked as failed`，永久拒发遥测。
- **修复要求**：
  1. 在首次注册凭据原子提交成功时（或进入 `runtime_ready_` 启动前且已持有有效身份的首次初始化阶段，同时保持真正的防回滚安全语义：已运行过但计数器被擦除仍必须 fail-closed），同步持久化初始 `boot_session` 下界；
  2. 补充主机单测与契约测试，覆盖「注册成功 → 未发任何遥测即重启 → 下次启动正常生成 `boot_0000000000000001` / `boot_0000000000000002` 并上报」以及「已持久化身份但无计数器且非首次提交仍 fail-closed」两个分支；
  3. 实机回归验证：1 块板擦除重注，LCD 显示「已联机注册」后 **15–20 秒内**直接拔电重启，确认重新上电后正常上报遥测不再锁死。

### 任务 B：定位并修复缺陷 #2 — `F6` 双中继强弱 RSSI 优选 3/3 失效

- **涉及源码**：
  - `firmware/esphome_rc/components/greenhouse_n3w_core/n3w_espnow_driver.cpp`（L578–L589，`info->rx_ctrl->rssi` 读取与诊断日志）
  - `firmware/esphome_rc/components/greenhouse_n3w_core/n3w_simple_product_component.cpp`（L2147–L2152, L2228–L2250）
  - `firmware/esphome_rc/components/greenhouse_n3w_core/n3w_simple_product_runtime.cpp`（L810–L1024，`handle_discovery_()`、`add_or_update_gateway_candidate_()`、`select_next_gateway_candidate_()`）
- **已知实机事实（无须重复排查）**：
  - 3 dB 平局哈希 `N3W-GWSEL-V1` 顺序为 `Board-B < Board-C`；
  - `F6-DIAG` 已 100% 排除「板卡拿反」和「`Board-C` 中继功能失效」；
  - `F6-R3`（`Board-C` 距 `Board-A` 50 cm 线性区无遮挡，`Board-B` 隔墙）仍选中 `Board-B`，已排除 5 cm 贴脸饱和；
  - `select_next_gateway_candidate_()` 排名比较符号经静态核对无误。
- **建议第一步排查方式**：
  1. 先查清 ESP32-C6（ESP-IDF 5.x + `CONFIG_SOC_WIFI_HE_SUPPORT`）在独立 ESP-NOW 接收回调 `recv_cb_` 中 `info->rx_ctrl->rssi` 的真实读数、以及 `Board-A` 在 Ch 8 2250ms 停留窗口内是否确实同时收到 `Board-B` 与 `Board-C` 的广播候选及各自实测 `rssi_dbm`（可通过受控诊断构建或在 `F6` 排查分支打印接收 `rssi` / 候选数验证，最终生产合并前须继续通过 R4 去桩检查）；
  2. 坐实根因并修复后，补充主机单测与契约测试；
  3. 实机回归验收：3 板重测 **F6（C 强 vs B 弱 → 必须翻转选 C）** + **F7（杀掉活跃中继自动切备用中继）** + **抽验 F1/F3 核心链路无回归**。

## 3. 环境现状与必须遵守的硬约束

1. **物理硬件现状**：
   - 3 块 ESP32-C6（`Board-A` 连 AP1 Ch 3，`Board-B`/`Board-C` 连 AP2 Ch 8）均已在备用 T1 注册上线；若需复测注册缺陷，只需在备用 T1 停 `n3wfc4-manager-1` 后定向删除单板 SQLite 记录（保留表结构、`*_meta`、`system-peer-trust.sqlite3` 及 `0600` / `uid 999` 权限）。
   - Mac 端已安装 `~/.esptool-venv`（`esptool==4.14.0`）。
   - **硬件特性**：macOS 打开 `/dev/cu.usbmodem*` 会触发 ESP32-C6 `rst:0x15` 复位，因此同启动测试期间严禁在 Mac 开串口，统一通过备用 T1 只读查询 `/var/lib/greenhouse-manager/n3w/replay.sqlite3?mode=ro`（`n3w_canonical_cursors`）观测。
2. **云端 VM 沙箱边界**：
   - 云端 VM 可执行 `pytest`、Git/GitHub API 与触发 GitHub Actions，但无法直连下载 Actions Artifact ZIP（Azure Blob 被阻断）及离线 apt；制品下载、烧录前验证和 USB 烧录继续由用户 Mac 执行。
3. **安全与分支隔离边界**：
   - **严禁触碰生产 T1 或修改生产授权清单**；所有实机操作仅限用户授权的备用 T1 与 3 块测试板。
   - **Node OTA 严格隔离**：本修复分支不得混入 Node OTA 改动，待 F6 + `boot_session` 实机回归闭环后再单开 Node OTA 分支。
   - **生产固件门槛**：当前 `f1_0_rc2_n3w_target.yml` 仍保留 `battery_low_threshold: "-1.00"`（bench 绕过，`PRODUCTION_ELIGIBLE=false`）；任何正式生产发布前必须单独恢复 `3.00V` 并重建验证。
   - **公共仓库脱敏红线**：禁止提交任何原始 MAC、私网 IP、家庭 SSID、`hardware_id`、`pairing_id`、`system_id`、`node_id`、凭据或 `.bin` 文件；每次重要测试边界（含 PASS/FAIL/STOP）必须通过 `tools/record_test_evidence.py` 记入 `docs/test-evidence/index.jsonl` 并通过 `tools/validate_test_evidence.py` 与 `tools/check_public_repository_safety.py`。
