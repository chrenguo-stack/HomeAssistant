# 温室环境监测系统 · N3-L M6 产品集成收口与三板联调清单（V1.0）

- **日期**：2026-12-21
- **执行体**：Antigravity（`[AGY]` 独立分支线，遵循方案 A 署名规范）
- **分支与 PR**：`feature/n3l-m6-integration`（Draft PR #840，基于 PR #839 `feature/n3l-m5-bench-esphome`，**不合入 `main`**）
- **公开核心仓基线**：`chrenguo-stack/Greenhouse-LoRa-Core` PR #49 `docs/m5-two-board-bench-progress`（`563ab22c550ef457c48c30e5567cbe4c441b91c3`，**零改动，原样保留 Codex #1～#43 与 `Q-V1.1`**）

---

## 1. M6 交付总账（M6-01 ～ M6-08 + 周审闭环）

| 工作包 | 核心交付 | 状态 | 关键验证 |
| --- | --- | --- | --- |
| **M6-01** 核心引用与契约冻结 | `protocols/lora/{core-pin.json,gh-n3l-wire-v1.md,gh-n3l-mqtt-v1.md,n3l-v1-test-vectors.json,schemas/*.schema.json}` + `greenhouse_n3l_core/` | **已完成** | `EV-20261217-006`，`core-pin.json` SHA-256 逐字节匹配 |
| **M6-02 / 03** C6 节点生命周期与轻遥测 | `greenhouse_n3l_node/` + `n3l/node_{control_mains,sensor_battery}.yml`（Mode 0/Mode 3、抖动遥测、7 路可选环境传感器 `encode_env_metrics()`） | **已完成** | C++17 ASan/UBSan 7 套件通过，负温/故障清洗通过 |
| **M6-04** C6 网关与 T1 Manager 桥接 | `greenhouse_n3l_gateway/` + `n3l/gateway_mains.yml` + `runtime/n3l_{wire,router,ingress,store}.py` + `n3l_enabled: false` 安全开关 | **已完成** | 正式入口 `build_manager_mqtt_service` 自动装配验证通过 |
| **M6-05** 主备接替与单活路径 | 控制节点 `<= 30 s` / 电池节点切备同唤醒补发首帧新遥测 `<= 120 s`、备网关静默、恢复不抢回 | **已完成** | C++ 模拟时钟回归 + 跨语言 E2E 通过 |
| **M6-06** 授权控制与 `TS1` 授时 | `D2+H1+R1` 防重放、冷启动拒控自动补发 `TS1`、网关 SNTP 未同步拒发 `cmd_req`（`clock_unsynced`）、`RELAY_SET` 默认拒控 | **已完成** | C++ 节点/网关 + Python Manager 全矩阵通过 |
| **M6-07** 持久恢复（节点 NVS + T1 SQLite） | 节点双槽 CRC32 + 写后回读 NVS（零 `nvs_flash_erase()`）+ T1 事务型 SQLite（`n3l_store.py` WAL / `BEGIN IMMEDIATE` / `0o600`） | **已完成** | 掉电/损坏/重启/溢出/故障注入全绿 |
| **M6-08** 诊断、兼容矩阵、A9 与收口 | `diagnostics_snapshot()`（脱敏零密钥）、ADR-0012 六路径全覆盖、A9 升级/回退保留高水位、模块生命周期可达性校验、三板联调清单 | **已完成（主机/仿真界闭环）** | `test_n3l_m6_08_closeout.py` + ESPHome 生成树预检通过 |

---

## 2. 版本兼容矩阵（M6 冻结基线）

| 层级 | 组件 / 契约 | 锁定版本 / Schema | 兼容与回退策略 |
| --- | --- | --- | --- |
| 公开核心驱动 | `Greenhouse-LoRa-Core` (`ewm22m.{hpp,cpp}`) | `563ab22` (`Q-V1.2`) | `protocols/lora/core-pin.json` SHA-256 强制校验；M5 铁律（`CRYPT_H/L=0`、开机 Mode 2 `C2` 重配、10 dBm 默认、禁 Mode 1 WOR） |
| 空中线协议 | `gh-n3l-wire-v1.md` | `wire_version = 1`（7 帧型，<= 128 B） | `node_root_key` 与 `cluster_link_key` 严格域隔离；未知帧型/版本/越界字段 fail-closed |
| 网关↔T1 MQTT | `gh-n3l-mqtt-v1.md` | `gh.lora.frame/1`、`gh.lora.tx/1`、`gh.lora.gw-status/1` | 严格 Draft 2020-12 JSON Schema（`additionalProperties: false`）；复用 `N3wCanonicalIngressCoordinator` 写入 `gh.telemetry/1` |
| 节点 NVS 存储 | `greenhouse_n3l_core/n3l_state_store` | 命名空间 `n3l_state`，双槽 `s0`/`s1`，`schema_ver = 1`（38 B + IEEE CRC32） | **A9 同版/小版升级与回退**：保留 `boot_id`/`cmd_hw`/`sync_seq`/`path_ver`/`active_gw` 且单调递增；**遇未知 `schema_ver > 1` 或 CRC 损坏**：fail-closed 拒启，绝不擦除共享 NVS |
| T1 SQLite 存储 | `runtime/n3l_store.py` | 5 张独立表（`n3l_gateway_leases`/`n3l_nodes`/`n3l_routes`/`n3l_sequences`/`n3l_commands`） | 与既有 `replay_registry` 物理分表；**A9 增量列升级后回退**可安全读取并严格延续 `cmd_id`/`sync_seq`/`path_version` 高水位；`MAX_UINT32` 返回 `sequence_exhausted` |
| T1 诊断输出 | `N3lRouter` / `N3lIngressCoordinator` | `gh.n3l.diagnostics/1`（只读脱敏快照） | 汇总 15 项计数器（含 `storage_errors`/`sequence_exhausted`）与网关/节点路由高水位；强制不含 `node_root_key` 或 `cluster_link_key` |
| ESPHome 工具链 | `firmware/esphome_rc/n3l/*.yml` | `esphome >= 2026.4.3` + `ESP-IDF 5.5.4` (`ESP32C6`) | 统一 `system_id=gh_lab_01`、`net_id=0x42`、`channel=23`、`tx_power_dbm=10`、`!secret` 凭据占位 |

---

## 3. 模块生命周期与安全隔离核对

- **入口可达性（`module-lifecycle-rules.md`）**：从 `pyproject.toml` 正式入口 `greenhouse-manager`（`runtime/app.py:main` → `n3w_manager_runtime_wiring.py:build_manager_mqtt_service` → `mqtt_service.py:ManagerMqttService`）可传递到达全部 4 个新增模块（`n3l_wire`、`n3l_store`、`n3l_router`、`n3l_ingress`），**零孤立模块**。
- **依赖方向**：`runtime/n3l_*.py` 零反向依赖 `ops/` 或 `bootstrap/`；`protocols/lora/` 仅含 7 个冻结契约文件。
- **默认开关与回退隔离**：`Settings.n3l_enabled`（`GREENHOUSE_N3L_ENABLED`）默认 **`False`**；对既有 N3-W 主链路、`f1_0_rc2/`、`board_lab/n3l_m5_bench/`、`dynsec_plan.py`、`Greenhouse-LoRa-Core` 与 `main` 均保持**零改动**。

---

## 4. 物理边界交接：Mac 编译预检 + 3 板与测试 T1 实机清单

> **安全红线**：
> 1. 严禁在未接 50 Ω 433 MHz IPEX 天线的情况下给任意 EWM22M 板上电或发射。
> 2. 严禁修改生产 T1、线上 Mosquitto 匿名/ACL 策略或 `f1_0_rc2/` 产线配置；仅可使用**备用/测试 T1** 与本地隔离 Broker。
> 3. `secrets.yaml` 与 `.key` 文件仅留本机临时测试目录，严禁提交进 Git。

### 4.1 用户 Mac 一键 ESPHome 配置校验与实机编译预检

在已安装 `esphome==2026.4.3`（锁 `smp==4.1.0` + `cbor2==5.7.1`）的 Mac 上，于仓库根目录执行（使用临时脱敏 `secrets.yaml`，不污染仓库）：

```bash
git fetch origin feature/n3l-m6-integration && git checkout feature/n3l-m6-integration && \
python3 -c 'from pathlib import Path; s = Path("firmware/esphome_rc/n3l/secrets.yaml"); s.exists() or s.write_text("wifi_ssid: \"LAB_TEST_SSID\"\nwifi_password: \"LAB_TEST_PASSWORD\"\nmqtt_broker: \"127.0.0.1\"\nmqtt_port: 1883\nmqtt_username: \"lab_gw\"\nmqtt_password: \"lab_gw_password\"\nn3l_cluster_link_key_hex: \"a0a1a2a3a4a5a6a7a8a9aaabacadaeafb0b1b2b3b4b5b6b7b8b9babbbcbdbebf\"\nn3l_node_root_key_hex: \"000102030405060708090a0b0c0d0e0f101112131415161718191a1b1c1d1e1f\"\n", encoding="utf-8")' && \
esphome config firmware/esphome_rc/n3l/gateway_mains.yml && \
esphome config firmware/esphome_rc/n3l/node_control_mains.yml && \
esphome config firmware/esphome_rc/n3l/node_sensor_battery.yml && \
esphome compile firmware/esphome_rc/n3l/gateway_mains.yml && \
esphome compile firmware/esphome_rc/n3l/node_control_mains.yml && \
esphome compile firmware/esphome_rc/n3l/node_sensor_battery.yml
```

*(验证结束后删除本机临时文件 `rm -f firmware/esphome_rc/n3l/secrets.yaml`)*

### 4.2 三板（主网关 + 备网关 + 节点）接入备用/测试 T1 验收步骤

| 序号 | 验收项 | 通过判据 |
| --- | --- | --- |
| 1 | **默认关闭安全开关** | 备用 T1 在不设 `GREENHOUSE_N3L_ENABLED` 时启动 Manager，既有 N3-W 节点正常，N3-L 主题零订阅 |
| 2 | **正式入口启用 N3-L** | 备用 T1 配置 `GREENHOUSE_N3L_ENABLED=true`、`GREENHOUSE_N3L_STATE_DB_PATH`、`GREENHOUSE_N3L_CLUSTER_LINK_KEY_FILE`（`0o600`），预置主/备网关租约与节点记录后启动，观察 `gw_n3l_01`/`gw_n3l_02` 心跳上线 |
| 3 | **主网关遥测 + 备网关静默** | 节点上电经主网关上传 `TELEM`，HA 仅产生 1 份规范遥测（零重复实体），备网关串口日志无多余 RF/MQTT 转发 |
| 4 | **SNTP 与冷启动拒控自愈** | 节点冷启动后下发 `NOOP_PING` 先返回 `reject_clock_unsynced`，Manager 自动下发 `TS1`，重发后返回 `exec_ok` |
| 5 | **拔主切备与跨网关防重放** | 拔断主网关供电：市电控制节点 `<= 30 s` 切至备网关并执行新命令；电池节点 `<= 120 s` 切备并送达首帧新遥测；重放旧 `cmd_id` 返回 `reject_replay` |
| 6 | **重启与 A9 高水位持久化** | 节点物理断电重上电 + 备用 T1 重启 Manager：主备路由、`cmd_hw`/`sync_seq` 严格延续不回零，旧命令仍拒收 |

---

## 5. 延续挂账项（不阻塞 M6 软硬件收口，后续阶段推进）

1. **`M5-05` 电池深睡完整续航曲线（48～72 h + 静态电流）**：暂缓至低功耗验证窗口补齐。
2. **`22 dBm` 满功率发射瞬态轨压复测（含锂电池升压）**：转入 M7 硬件/功耗验收复测 `5V_RAIL-B` 压降。
3. **`KF-178`（N3-W ESP-NOW 远端节点授时）**：挂账在 PR #838，待 N3-L 主线落地后补齐。
4. **`R09`（`Greenhouse-LoRa-Core` 与 `HomeAssistant` 分支合入 `main` 授权）**：继续保持开放，等待项目负责人统一拍板。
