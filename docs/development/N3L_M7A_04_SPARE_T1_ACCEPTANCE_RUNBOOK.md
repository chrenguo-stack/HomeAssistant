# N3-L M7-A-04 · 独立备用 T1 同构整机验收、22 dBm 轨压复测与 48～72 h 续航执行手册

- **阶段**：M7-A-04（衔接已合入 `main` 的 M7-A-01 #841、KF-187/184 #842、M7-A-02 #843、M7-A-03 #844）
- **硬安全红线**：
  1. **严禁触碰生产 T1、线上 Mosquitto/ACL 与 `firmware/esphome_rc/f1_0_rc2/`**。
  2. **仅使用独立备用 T1**（独立目录 `/tmp/n3l_m7a04_lab`、独立网络 `n3l-m7a04-lab-net`、独立端口 `:11883`），不得干扰其上既有 `n3wfc4-*` 容器。
  3. **天线红线**：任何板子调至 `tx_power_dbm: "22"` 或通电发射前，必须逐板核对 **50 Ω 433 MHz IPEX 天线已拧紧/扣牢**，禁止空载满功率发射。
  4. 临时密钥、Wi-Fi/MQTT 凭据与测试日志仅留在 `/tmp/n3l_m7a04_lab`，严禁提交进 Git。

---

## 0. 云端预检（已在云端 VM 跑通）

在 Mac 上执行同构实机验收前，可先在本地或备用 T1 上用隔离容器复现全栈 M7-A-01 + M7-A-02 + M7-A-03 闭环：

```bash
.venv/bin/python tools/n3l_m7a04_acceptance.py cloud-e2e
```

预期输出 `{"status":"PASS", ...}`，验证真实 Mosquitto 2 Dynamic Security 下：
- `greenhouse-manager` 与 `homeassistant` 最小权限服务角色；
- 空库 Wi-Fi 首次注册自动签发 LoRa 短地址/根密钥与 `gw_n3l_*` 租约/DynSec；
- 网关心跳 + 密文 `TELEM` 归一化 + HA 只读诊断；
- 受控下行 `relay_set` 默认拒绝、`noop_ping` 下发与 `CMD_ACK(EXEC_OK)` 状态回写；
- 退役联动撤销 `gw_n3l_*` DynSec、发布 HA 墓碑并保留 `cmd_id` 高水位。

---

## 1. 独立备用 T1 三板整机实测（Mac 局域网执行）

### 1.1 复刷三块 ESP32-C6 测试板（纳入 KF-185 与 KF-184 修复）

1. **板 A（主网关 `gw_n3l_01`）与板 B（备网关 `gw_n3l_02`）**：
   - 使用 `firmware/esphome_rc/n3l/gateway_mains.yml`（已含 KF-185：`client_id: "${gateway_id}"` 且关闭默认 `topic_prefix/log_topic/birth/will/shutdown`）。
   - 用 `greenhouse-manager-n3l-gateway-dynsec authorize` 为 `gw_n3l_01` 与 `gw_n3l_02` 分别签发独立凭据，填入临时 `/tmp/n3l_m7a04_lab/secrets_*.yaml` 后刷机。
   - **验收点**：双网关并发在线不互踢；断开任一网关 >45 s 后，HA 诊断实体 `网关在线状态` 自动翻为 `OFF`。
2. **板 C（市电控制节点 `node_control_mains.yml` / 电池监测节点 `node_sensor_battery.yml`）**：
   - 已含 KF-184 双槽缺失 fail-closed 保护。
   - 确认 `GREENHOUSE_N3L_HA_DIAGNOSTICS_ENABLED=true`、`GREENHOUSE_N3L_HA_CONTROL_ENABLED=true`、`GREENHOUSE_N3L_HA_RELAY_CONTROL_ENABLED=false` 时：
     - HA 侧可见只读网关与节点诊断，零密钥泄漏；
     - 从 HA 触发 `noop_ping` 与 `time_sync` 正常下发并回写 `last_cmd_status=exec_ok`；
     - 注入 `relay_set` 或 `retain=true` 控制帧均被拒绝且零射频发射；
     - 执行 `node_retirement_cli.py retire --n3l-state-db ...` 后，节点/网关立即被拒收且 HA 实体通过空载荷墓碑清空。

---

## 2. 22 dBm 满功率瞬态轨压复测（15 分钟）

> **前置检查**：逐板再次确认 **50 Ω 433 MHz IPEX 天线已牢固连接**，电池供电板接满电锂电（>= 3.9 V）或实测电源轨，接入示波器/万用表监控 3.3 V 轨与 VBAT。

1. 临时以 `-s tx_power_dbm=22` 编译刷写板 C（先测市电供电，再测电池供电）。
2. 启动读只读遥测记录器捕获 15 分钟密集发射窗口：

```bash
.venv/bin/python tools/n3l_m7a04_acceptance.py monitor-endurance \
  --host <SPARE_T1_IP> --port 11883 \
  --username ghs_<SID>_homeassistant --password-file /tmp/n3l_m7a04_lab/ha.pass \
  --client-id gh-homeassistant-<SID> \
  --system-id <SID> --node-id <NODE_ID> \
  --duration-s 900 --expected-period-s 45 \
  --output-csv /tmp/n3l_m7a04_lab/droop_22dbm.csv \
  --output-json /tmp/n3l_m7a04_lab/droop_22dbm.json
```

3. 运行客观门禁判定（`min_duration_h=0.2`, `min_vbat_mv=3300`, `max_boot_changes=0`）：

```bash
.venv/bin/python tools/n3l_m7a04_acceptance.py evaluate-endurance \
  /tmp/n3l_m7a04_lab/droop_22dbm.json \
  --min-duration-h 0.2 --min-vbat-mv 3300 --min-pdr 0.95 --max-boot-changes 0
```

4. **硬件实测通过门槛**：
   - `boot_id_changes == 0`（零 Brownout 复位）；
   - 示波器实测 3.3 V 轨瞬态谷值 `>= 3.00 V`，电池 `VBAT >= 3.30 V`；
   - `AUX` 引脚无超时卡死，串口日志零 `N3L` 校验/解密异常。
   - **若出现 Brownout 或 3.3 V 谷值 < 3.00 V**：立即回退 `tx_power_dbm: "10"`（或按硬件整改补加电源端 470 µF 低 ESR 电容后复测），不得强行放行 22 dBm。

---

## 3. 48～72 h 电池节点深睡续航曲线实测（关闭 M5-05 挂账）

1. 板 C 刷写 `node_sensor_battery.yml`（默认 `tx_power_dbm: 10`，或经第 2 节通过后的目标功率），纯电池供电放置于稳定覆盖区。
2. 在 Mac 或备用 T1 上启动 48～72 h 后台只读采集（示例 48 h = `172800` s）：

```bash
.venv/bin/python tools/n3l_m7a04_acceptance.py monitor-endurance \
  --host <SPARE_T1_IP> --port 11883 \
  --username ghs_<SID>_homeassistant --password-file /tmp/n3l_m7a04_lab/ha.pass \
  --client-id gh-homeassistant-<SID> \
  --system-id <SID> --node-id <SENSOR_NODE_ID> \
  --duration-s 172800 --expected-period-s 45 \
  --output-csv /tmp/n3l_m7a04_lab/endurance_48h.csv \
  --output-json /tmp/n3l_m7a04_lab/endurance_48h.json
```

3. 结束后运行客观门禁判定：

```bash
.venv/bin/python tools/n3l_m7a04_acceptance.py evaluate-endurance \
  /tmp/n3l_m7a04_lab/endurance_48h.json \
  --min-duration-h 48.0 --min-vbat-mv 3300 --min-pdr 0.98 --max-boot-changes 0 --max-gap-s 300
```

4. **收口归档**：
   - 将脱敏后的汇总 JSON 数值与实测结论写入 `docs/test-evidence/n3l-m7a-integration/` 详报，并通过 `tools/record_test_evidence.py` 录账 `docs/test-evidence/index.jsonl`。
   - 清理 `/tmp/n3l_m7a04_lab` 隔离容器与临时密钥文件，复核备用 T1 上原有 `n3wfc4-*` 容器与生产 T1 零变更。

Executed-by: Antigravity
