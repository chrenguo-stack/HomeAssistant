# ESP32-C6 温室节点固件变更日志（CHANGELOG）

本文件记录 `firmware/esphome_rc/f1_0_rc2/` 下正式节点固件（当前主入口：`greenhouse_c6_node.yml`）的版本演进与关键行为变化。
详细的实板取证、CI 产物 SHA-256 与回归结论以 [docs/test-evidence/index.jsonl](../../../docs/test-evidence/index.jsonl) 为准。

---

## `F1.0-RC2-N3W-TARGET-0.3`（2026-12-09，`fw_build_seq = 3`）

### 节点 OTA V1（阶段 2：ESP32-C6 节点端签名 OTA 引擎）
1. **纯 C++ Ed25519 验签与严格清单校验**（`n3w_node_ota_ed25519.{h,cpp}`、`n3w_node_ota_core.{h,cpp}`）
   - 内置 RFC 8032 Ed25519 验签（严格拒绝非规范 `S >= L`、非规范点编码与全零公钥；未配置 `node_ota_public_key_hex` 时默认 fail-closed 拒绝刷写）。
   - 严格 JSON 解析器拒绝重复键与未知字段，完整执行 `hardware_model` 双重匹配、`fw_build_seq` 单调代次递增、`minimum_from_seq` 过渡约束、`ALREADY_INSTALLED` 防重复安装与 `job_id` 去重。
2. **双槽流式刷写、硬件安全护栏与自动回滚**（`n3w_node_ota_esp32.{h,cpp}`、`packages/core.yml`、`packages/n3w_product_transport.yml`）
   - 启用 `CONFIG_BOOTLOADER_APP_ROLLBACK_ENABLE=y` 与公共 CA 证书束（`CONFIG_MBEDTLS_CERTIFICATE_BUNDLE=y`）。
   - 独立 FreeRTOS 后台流式写入 4 KB 分块至备用 OTA 分区，实时校验首字节 `0xE9`、精确大小与 SHA-256；校验通过才切换启动分区并重启。
   - 刷写前在主循环自动熄灭 `GPIO6` 状态灯并触发 `soil_power_down`（RS485 UART 高阻 + `GPIO15` 断电）；电池供电低电或 `< 3.40V` 时拒绝刷写并回报 `low_battery`。
   - 新固件重启后经健康检查确认提交（MQTT 触发升级要求重连 T1，超时 120s 自动回滚；回滚后自动向 T1 上报 `ROLLED_BACK`）。
3. **方案 A + B 双路径入口与离线维护模式**（`n3w_registration_portal.{h,cpp}`、`packages/display.yml`、`n3w_simple_product_component_ota.cpp`）
   - 方案 A（有 T1）：复用现有 MQTT ACL 订阅 `gh/v1/<system_id>/out/node/<node_id>/ota/command` 并上报 `.../ingress/node/<node_id>/ota/status`，全自动衔接 T1 局域网 HTTPS 流式拉取。
   - 方案 B（无 T1 / 脱离 T1）：未注册节点 `47113` 门户新增「固件更新」卡片（在线拉取 `https://ota.hahub.top/node/` + 本地签名包分步流式上传兜底）；已注册节点连上 Wi-Fi 但连续 ≥ 60 秒连不上 T1（无 MQTT 且无可用中继）时自动切入受限离线维护模式并在 LCD 第 5 页显示「离线维护 / 扫码升级」二维码（禁用所有注册与凭据修改接口，连回 T1 后自动关闭）。

---

## `F1.0-RC2-N3W-TARGET-0.2`（2026-12-08）

### 命名与版本管理
- 主力节点固件入口由 `f1_0_rc2_n3w_target.yml` 重命名为更直观的 `greenhouse_c6_node.yml`（同步更新 CI、合同测试与构建文档）。
- 递增 `project_version` 至 `F1.0-RC2-N3W-TARGET-0.2`，新增本 `CHANGELOG.md`。

### 功耗优化（不关闭 Wi-Fi，保证任意节点随时可承担中继）
1. **CPU 主频降频与日志降噪**（`packages/core.yml`）
   - ESP32-C6 主核主频由默认 `160MHz` 下调至 `80MHz`（满足 Wi-Fi/ESP-NOW 最低频要求且不影响中继监听）。
   - `logger` 默认级别由 `DEBUG` 降为 `INFO`，移除 Modbus 调试刷屏日志。
2. **消除 LCD 1 Hz 高频刷屏**（`packages/display.yml`、`packages/control.yml`）
   - 底部时钟由 `%H:%M:%S` 改为 `%H:%M`，移除 `update_interval: 1s`，改为仅在开机、每 4 秒翻页、配网二维码变化及进入低电时按需触发 `component.update: lcd`。
   - 低电保护画面改为静态绘制一次后停刷（不再 1 Hz 闪烁）。
3. **传感器采样对齐 60s 与事件驱动派生计算**（`greenhouse_c6_node.yml`、`packages/sensors.yml`、`packages/control.yml`）
   - SCD30（在 `greenhouse_c6_node.yml` 覆盖为 `60s`，保留 `f1_0_rc2.yml` 离线基线 `30s` 默认值）、SHT30、BH1750、电池 ADC 采样周期统一对齐到 `60s`（与 `n3w_telemetry_interval: 60s` 一致）。
   - VPD、露点、绝对湿度、PPFD 由独立 `30s` 轮询改为随 SHT30 / BH1750 `on_value` 触发计算。
   - 状态 LED（`GPIO6`）改为仅在主电供电（`main_power == ON`）时常亮，切换电池供电时自动熄灭省电。
   - RS485 土壤传感器读取仍保留 `20min` 间歇供电、UART 高阻防倒灌与 `delay: 8s` 重试兜底窗口不变。
4. **减少已配网节点空转轮询**（`packages/n3w_product_transport.yml`）
   - 注册显示同步周期由 `1s` 调整为 `4s`，节点完成配网（`provisioned == true`）并同步一次后立即短路返回。
5. **低电保护真休眠 + 主电安全护栏**（`low_battery_sleep.h`、`packages/control.yml`、`packages/sensors.yml`、`packages/core.yml`）
   - 新增安全护栏：只有在 `main_power == OFF`（`GPIO0` 为低电平）时才允许累计低电次数并进入低电深睡，主电在位时拒绝休眠。
   - 进入 `enter_low_battery` 后依次熄灯、RS485 断电高阻、静态绘制一次低电提示屏、发送 I²C `0x0104` 停止 SCD30 连续测量、关闭 ESP-NOW 与 Wi-Fi，随后进入 ESP32-C6 Deep Sleep（`GPIO0` 主电上升沿 EXT1 唤醒 + `300s` 定时唤醒）。
   - 定时唤醒后在 `on_boot priority: 800`（Wi-Fi 启动前）快检 `GPIO0` 与 `GPIO1` 电池电压，未达到 `3.50V` 恢复阈值时直接回睡，避免夜间反复拉起射频。
   - **台架声明**：`greenhouse_c6_node.yml` 仍保留 `battery_low_threshold: "-1.00"` 裸板台架绕过（`PRODUCTION_ELIGIBLE=false`），整机量产前需删除该覆盖恢复 `f1_0_rc2.yml` 默认的 `3.00V`。

---

## `F1.0-RC2-N3W-TARGET-0.1`（历史演进，2026-09 ~ 2026-12）

- **2026-12-08（PR #830）**：修复 KF-176（配对提交时持久化 `boot_session` 下限）与 KF-177（弱 RSSI `< -70 dBm` FAST 发现升级为保留候选的 FULL 全信道扫描），新增 F6 RSSI 观测并完成 3 板实机回归（`EV-20261208-007` ~ `EV-20261208-009`）。
- **2026-11-03**：为 R3 无电池裸板 USB 首配测试在目标文件中加入临时 `battery_low_threshold: "-1.00"` 绕过。
- **2026-09 ~ 2026-10**：收敛 N3-W 生产运行态去实验代码（`GH_N3W_PRODUCTION_DEHARNESS=1`）、Broker 热切换回退、扫码触发首次联机注册门户、多中继按 RSSI 选路与全信道回退。

---

## `F1.0-RC2-N0.3`（离线整机基线，`f1_0_rc2.yml`）

- 整合 ESP32-C6-WROOM-1 整机硬件驱动（SCD30、SHT30、BH1750、RS485 土壤三合一、LCD12864 五页界面、TPS2116 主电检测、电池 ADC）。
- 修复 RS485 断电后 UART TX/RX 幻象供电倒灌问题（`soil_uart_guard.h` 高阻隔离时序）与 `GPIO6` 状态灯策略。
