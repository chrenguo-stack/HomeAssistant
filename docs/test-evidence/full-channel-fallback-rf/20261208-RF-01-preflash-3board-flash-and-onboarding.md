# Full-Channel Fallback 双 AP 物理 RF 验收 — RF-01 烧录前校验、3 板烧录与入网记录（含实机缺陷 #1）

- 日期：2026-12-08（UTC）
- 证据编号：`EV-20261208-001`
- 验收分支：`test/n3w-full-channel-fallback-dual-ap-rf-acceptance-20261207`
- 基准源码（`main`）：`fbf035544c55dec75ce83a24535c0f955f5946cf`
- 关联上游构建证据：`EV-20261207-013`（GitHub Actions Run `47821125880` / Artifact `16061525800`）

## 1. Mac 侧下载与烧录前置门禁校验（`PREFLASH_VERIFY=PASS`）

在用户 Mac 侧通过 `gh run download 47821125880` 拉取统一固件制品后，于 USB 烧录前完成全部离线校验：

```text
ARTIFACT_ID=16061525800
SOURCE_HEAD=fbf035544c55dec75ce83a24535c0f955f5946cf
ESPHOME_VERSION=2026.4.3
FACTORY_BIN_SIZE_BYTES=1532256
FACTORY_BIN_SHA256=8a599a2b95324253e13f1b26dca96f2020ff5c045011e260292641facb645870
OTA_BIN_SIZE_BYTES=1466720
OTA_BIN_SHA256=295bd363ab623dafd5c2a54d337db4b22560bcf702040702ed54fb1325a55bc2
DEHARNESS_FORBIDDEN_STRINGS=0/12
DEHARNESS_POSITIVE_MARKERS=4/4
BATTERY_LOW_THRESHOLD=-1.00V
PRODUCTION_ELIGIBLE=false
PREFLASH_VERIFY=PASS
```

## 2. 3 块 ESP32-C6 擦写、双 AP 拓扑与备用 T1 入网

1. **烧录工具与方式**：Mac 侧 `~/.esptool-venv` 安装 `esptool==4.14.0`；3 块 ESP32-C6（`Board-A [Leaf]`、`Board-B [Relay-B]`、`Board-C [Relay-C]`）逐块执行全片 `erase_flash` 与 `write_flash --verify 0x0` 写入同一份 `firmware.factory.bin`（SHA-256 `8a599a2b...`），全部校验通过。
2. **双 AP 非 1/6/11 固定信道物理拓扑**：
   - 上游网关为单一 DHCP 服务器（`AP0`）。
   - `AP1`：有线中继 / AP 模式，独立 2.4 GHz SSID，**固定信道 Ch 3**（关闭自动信道），承载 **`Board-A (Leaf)`**。
   - `AP2`：LAN-to-LAN 桥接且关闭 DHCP，独立 2.4 GHz SSID，**固定信道 Ch 8**（关闭自动信道），承载 **`Board-B (Relay-B)`** 与 **`Board-C (Relay-C)`**。
   - 排障记录：首次更改 `AP2` 工作模式后出现 46s Wi-Fi DHCP 超时（`tcpdump` 抓到 `DHCP Discover` 无 `Offer`），3 台路由器断电重启后彻底恢复单 DHCP 正常下发。
3. **备用 T1 状态重置与首次注册**：
   - 范围严格限定在用户授权的**备用 T1**（未触碰生产 T1 或生产授权清单）。
   - 首次扫码注册遇 `E05 注册超时`：经只读核查备用 T1 SQLite 与源码 `registration.py` / `n3w_simplified_pairing_endpoint.py`，确认为备用 T1 遗留的旧测试板注册记录触发了 `repair_intent_required`（HTTP 409）。
   - 经用户明确授权后，在停止 `n3wfc4-manager-1` 状态下原地清空 4 个业务库的旧节点数据表及 `relay-keys/` 内 2 个旧密钥文件（完整保留表结构、`*_meta`、`system-peer-trust.sqlite3` 及 `0600` / `uid 999` 权限），`PRAGMA quick_check=ok` 后重启 Manager，`47110/47111` 监听正常，3 块板均完成扫码首次注册。

## 3. 入网过程发现的真实产品固件缺陷 #1（`boot_session` 延迟落盘锁死）

### 3.1 实机复现现象

`Board-C` 完成首次注册后（LCD 已显示「已联机注册」，且 Broker 日志确认其已通过 TLS + DynSec 成功连接 MQTT），持续不产生任何遥测上报；即便完整断电重启后仍持续无上报。抓取 `Board-C` 75 秒串口日志在首个 60 秒遥测周期复现致命报错：

```text
[ 60.2s] [E][n3w_boot_session:508]: Provisioned identity has no durable boot-session counter
[ 60.2s] [E][component:284]: greenhouse_n3w_core was marked as failed
[ 60.2s] [E][component:405]: greenhouse_n3w_core set Error flag: unspecified
```

### 3.2 源码根因

在 `firmware/esphome_rc/components/greenhouse_n3w_core/greenhouse_n3w_core.h`（`begin_boot_session_if_needed_()`，约 L498–L524）：
- 首次注册提交只持久化了 `peer` 与 `broker` 身份凭据，并未同步初始化 NVS 中的持久化 `boot_session` 计数器；
- 计数器初始化被延迟到 60 秒后第一次执行 `publish_n3w_telemetry` → `take_telemetry_identity()` 时才写入；
- 若设备在首次注册完成后的 **60 秒内**断电或重启，下次启动因 NVS 已存在已注册身份，导致 `fresh_identity_candidate_ = false`，随后 `begin_boot_session_if_needed_()` 读到 `StoreStatus::MISSING` 即触发防回滚 fail-closed，永久标记组件失败并锁死遥测（直到全片擦除重注）。

### 3.3 实机反向验证与临时规避

- 仅定向移除备用 T1 上 `Board-C` 的单条记录与 1 个密钥文件，对 `Board-C` 执行擦除重刷并重新扫码注册；
- 注册显示「已联机注册」后保持原地不断电静置 >75 秒，备用 T1 立刻收到 `boot=0000000000000001, seq=0..2, src=direct`；
- 后续在 `F5`/`F6` 中对 `Board-C` 断电再上电，`boot` 正常递增至 `0000000000000002` 并持续上报，100% 反向证实根因。
- **后续动作**：单开固件修复 PR，将初始 `boot_session` 持久化下界提前到首次注册凭据提交（或 `runtime_ready_` 启动）时同步落盘，彻底消除注册后 60 秒内断电变砖风险。

## 4. 本阶段未覆盖项（`NOT_PROVEN`）

- 本记录仅覆盖烧录前验证、3 板烧录、双 AP 入网及缺陷 #1 定位；`F0–F7` 射频验收结果单列记录于 `EV-20261208-002`。
- 当前构建保留 `-1.00V` USB 裸板低电绕过，不可直接用于生产发布。
