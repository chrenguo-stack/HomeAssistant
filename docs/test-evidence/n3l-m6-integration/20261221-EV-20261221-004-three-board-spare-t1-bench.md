# N3-L M6 三板 ESP32-C6 + 备用 T1 实机联调验收报告（EV-20261221-004）

- **日期**：2026-12-21
- **分支 / 基线提交**：`feature/n3l-m6-integration` @ `ce2ad4ac53eb86ec562d293676e4cd6c9724af34`（Draft PR #840，基于 PR #839；**不合入 `main`**）
- **公开核心仓基线**：`chrenguo-stack/Greenhouse-LoRa-Core` PR #49 @ `563ab22`（Q-V1.2，零改动）
- **实机环境（已脱敏）**：
  - 3 块 ESP32-C6 + EWM22M-400T22S（均接 50 Ω 433 MHz IPEX 天线，`net_id=0x42`, `channel=23`, `tx_power_dbm=10`）
  - 板 A：主网关 `gw_n3l_01`（`0x0001`, `standby_gateway=false`）；板 B：备网关 `gw_n3l_02`（`0x0003`, `standby_gateway=true`）；板 C：依次刷写市电控制节点 `n3l_ctrl_01`（`0x0002`, `control_mains`）与电池监测节点 `n3l_sens_01`（`0x0004`, `sensor_battery`）
  - 独立备用 T1（ARM64 / `aarch64`，Docker 29.1.3）：完全在临时目录 `/tmp/n3l_m6_lab` 独立网络 `n3l-m6-lab-net` 与独立端口 `:11883` 启动隔离 Mosquitto（`local/n3w-mosquitto:2.1.2-3184566d`，`allow_anonymous false` + 独立账号密码 + 最小权限 ACL）与隔离 Manager（`local/greenhouse-manager:fresh-2574a3671741` 挂载 `ce2ad4ac` 源码）；既有 `n3wfc4-*` 容器与生产 T1 **零触碰**
  - 临时 `secrets.yaml`、临时网关 `authorized_children` 配置与临时密钥仅存在于本机 `/tmp` 目录，未进入 Git 工作区

---

## 6/6 实机验收总表（对应清单 §4.2）

| 序号 | 验收项 | 实测结果 | 关键观测指标 |
| --- | --- | --- | --- |
| 1 | **默认关闭安全开关** | **PASS** | 不设 `GREENHOUSE_N3L_ENABLED` 启动 Manager：仅订阅既有 `ingress/node/+/telemetry` 与 `state/+/telemetry`，N3-L 主题零订阅；既有 `n3wfc4-*` 容器零受影响 |
| 2 | **正式入口启用 N3-L 与双网关上线** | **PASS** | `GREENHOUSE_N3L_ENABLED=true` 启动后新增订阅 `ingress/gateway/+/+/frame` 与 `ingress/gateway/+/status`；预置租约与节点落库（`gw_n3l_01`/`gw_n3l_02`/`n3l_ctrl_01`/`n3l_sens_01`）；双网关 15 s 心跳上线且 `radio_healthy=true` |
| 3 | **单活遥测 + 另一网关静默** | **PASS** | 节点密文 `TELEM` 经活动网关上传并解密验签，发布唯一 1 份规范遥测 `gh.telemetry/1` 与 HA Discovery（30 s ± 4 s 抖动）；另一网关在线期间保持静默、零重复遥测、恢复上线不抢回 |
| 4 | **SNTP、冷启动拒控自愈与默认拒控** | **PASS** | 冷启动下发 `cmd_id=1 (NOOP_PING)` 返回 `REJECT_CLOCK_UNSYNCED`（`cmd_hw=0`）并触发 Manager 自动签发 `TS1`（`ts1_issued=1, sync_seq=1`）；3 s 后重发 `cmd_id=2 (NOOP_PING)` 返回 `EXEC_OK`（`cmd_hw=2, effect_count=1`）；下发 `cmd_id=3 (RELAY_SET)` 返回 `REJECT_INVALID_ACTION`（未绑定继电器默认 fail-closed 拒控，零副作用） |
| 5 | **拔断网关切备与跨网关防重放** | **PASS** | ① **市电控制节点 (`n3l_ctrl_01`)**：拔断活动网关供电后 **`11.03 s`** 完成 `HANDOVER`（`gw_n3l_02 -> gw_n3l_01, path_version 2 -> 3`，SLA `<= 30 s`），新网关立即执行 `cmd_id=4` 返回 `EXEC_OK`（`cmd_hw=4, effect_count=2`）；经新网关重放旧 `cmd_id=2`（带新 `path_version=3` 与合法 10 s 时间窗）严格返回 **`REJECT_REPLAY`**（`effect_count=2` 零递增）。<br>② **电池监测节点 (`n3l_sens_01`, Mode 3/Mode 0)**：拔断活动网关后 **`89.67 s`** 完成 `HANDOVER`（`path_version=5`），同唤醒 **`0.37 s`** 后补发首帧新遥测 `gh.telemetry/1`（`boot_0000000000000007, seq=5`），端到端总耗时 **`90.04 s`**（SLA `<= 120 s`） |
| 6 | **重启与高水位持久化** | **PASS** | 节点物理拔电池断电重启 + 备用 T1 重启 Manager：SQLite 精确恢复 `active_gw=gw_n3l_01, pv=3, cmd_hw=4, sync_seq=1`；节点 NVS 精确延续 `boot_id: 2 -> 3`、`active_gw=gw_n3l_01`、`pv=3` 与 `cmd_hw=4`；重启后重放旧 `cmd_id=4` 命中 NVS 高水位返回 **`REJECT_REPLAY`**；新命令严格顺延 `cmd_id=5` 并触发 `TS1(sync_seq=2)`。期间密集收发与 8 s 探针发生半双工碰撞并触发保护性切备（`pv 3 -> 4`），在途 `cmd_id=6` 被 Manager 自动标记为 `superseded`，验证了单活路径隔离 |

---

## 仍未覆盖项（延续挂账，不阻塞 M6 收口）

1. `M5-05` 电池节点 48～72 h 完整深睡续航曲线与静态电流测量（留待低功耗验证窗口）。
2. `22 dBm` 满功率发射瞬态轨压复测（转入 M7 硬件/功耗验收）。
3. 生产 T1 任何配置/容器/ACL 变更与分支合入 `main` 授权（`R09` 继续保持开放）。

Executed-by: Antigravity
