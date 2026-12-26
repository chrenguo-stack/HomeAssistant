### 2026-12-26 — KF-199 方案 C 最小产品实现 Round 2.1 极小外科补丁 `P1-R2-01`（OPEN：唯一终审 P1 阻塞收敛，双轮 627/628 全量回归与真实 systemd 255 13/13 复验通过，待终审放行与备用 T1 实机授权）

- **承接与补丁提交**：严格基于 `feat/n3w-t1-v3-1-kf199-option-c`（前序 HEAD `539137a6`）追加极小外科补丁提交 `7018878a2177b0a78b6cf610ba7961c39f166601`（Tree `554cd19820bf4b7ca94001fbee244d31a2e11f83`），硬冻结改动范围仅 2 个文件（`tools/n3w_t1_core_updater_bootstrap.py` 与 `tests/tools/test_n3w_t1_kf199_option_c_product.py`），未触碰 5 项冻结 P2 及其余 7 个核心文件/单元模板；为 `_write_record_staged()` 扩展 `pre_replace_check` 并在 `activate_trial()` 终态发布前接入亚毫秒纯内存/内核复核（复用已校验 `candidate_path`，不重做 `.pyz` 哈希），阻断终态临时文件 `fsync` 跨期或候选退出 `75` 后的迟到 `os.replace()` 发布，并保留替换后 `dir_fsync` 失败语义。
- **证据与门禁**：[产品验证报告（含 §7 Round 2.1 外科补丁）](../test-evidence/n3w-t1-v3-1-kf199-product/REPORT.md) · 证据 ID：`EV-20261226-004`（`539137a6` 2/2 红灯基线复现）、`EV-20261226-005`（独立复核脚本 20/20 + 4 项 `P1-R2-01` 专项 + 完整 `.venv` 10 套连续两轮 627 passed / 1 skipped / 0 failed）、`EV-20261226-006`（真实 `systemd 255` 正式入口 13/13 PASS、全轮累计锁内 `systemctl=0/151`、`cleanup_ok=true`、8/8 SHA-256 一致且 7 个未改文件与 `f2b7c474` 相同）。继续保持 `KF_199=OPEN`、`PHYSICAL_USE_READY=false`、`MERGE_ALLOWED=false`、`PRODUCTION_AUTHORITY=false`。

### 2026-12-26 — KF-199 方案 C 最小产品实现第二轮定向收口 `R2-01～06`（OPEN：0 P0 / 3 P1 / 3 P2 及格式告警全部收敛，全量 10 套双轮回归与真实 systemd 255 13/13 累计审计通过，仍待终审与备用 T1 实机授权）

- **承接与收口提交**：严格基于 `feat/n3w-t1-v3-1-kf199-option-c`（前序 HEAD `ed910ac5`）追加可独立回退的产品收口提交 `f2b7c4745e2b4733dd5eb129c3b340cfd355039e`（Tree `7bce8d1dc19c6c66a26b67da08283a5fa04c3338`），维持极简架构（3 派生状态、2 类锁、唯一 `_issue_trial_locked`），未改 `install()`、`install_factory()`、`arm_local_updater_trial()`、`.github/workflows/` 或 V3.1 历史原文与 §6 A2；完成 `R2-01`（`systemctl` 控制超时统一转 `BootstrapError` 触发短锁撤权与委托恢复 + Step 2 锁外检测迟到作业/过渡态不跳过同步重启）、`R2-02`（正式 socket 路径存在/非符号链接/`S_ISSOCK`/权限与 `/proc/net/unix` 唯一绑定校验）、`R2-03`（区分预置 4 字段严格校验与程序化 `auto_generated: true` 孤儿安全清理，保护外部预置与已替换 A2 记录）、`R2-04`（`main()` 最终单调复核紧邻 `os.execve()` + `ha_ipc.py` 入口在 `READY=1`/`WATCHDOG=1` 前拦截超期并返退出码 `75`）、`R2-05`（真实 `systemd 255` 全轮累计锁内 `systemctl` 审计、`PROD-SYS-11` 精确错误码、`PROD-SYS-06` 自然 `['dir','file']` 双故障及 `PROD-SYS-13` 主动委托 + `OnFailure` 幂等实测）及 `R2-06`（`git diff --check 8969e599..HEAD` 零告警）。
- **证据与门禁**：[产品验证报告（含 §6 第二轮定向收口）](../test-evidence/n3w-t1-v3-1-kf199-product/REPORT.md) · 证据 ID：`EV-20261226-001`（`ed910ac5` 红灯基线复现）、`EV-20261226-002`（完整 `.venv` 10 套回归连续两轮 623 passed / 1 skipped / 0 failed + 7 项独立复核两轮 7/7 + `R2-01`～`R2-04` 13/13 PASS）、`EV-20261226-003`（真实 `systemd 255` 正式入口 13/13 PASS、全轮累计锁内 `systemctl=0/151`、`PROD-SYS-13` `recovery_executions=2`/`recovery_ipc_restarts=1`/终态 SHA-256 幂等、`cleanup_ok=true`）。继续保持 `KF_199=OPEN`、`PHYSICAL_USE_READY=false`、`MERGE_ALLOWED=false`、`PRODUCTION_AUTHORITY=false`。

### 2026-12-25 — KF-199 方案 C 最小产品实现第一轮定向修复 `PROD-FIX-01～06`（OPEN：4 P0 + 2 P1 全部收敛，完整依赖 10 套回归与真实 systemd 255 正式入口 13/13 复验通过，仍待独立复核与备用 T1 实机授权）

- **承接与修复提交**：严格基于 `feat/n3w-t1-v3-1-kf199-option-c`（前序 HEAD `37f3af96`）追加独立产品修复提交 `694d60a2cafb6dfc5fa6c5985b49e9b724eea5ec`（Tree `1caa03b4bbf14ce02c7be199371cb4039fb5d65f`），保留极简架构（3 派生状态、2 类锁、唯一 `_issue_trial_locked`），完成 `PROD-FIX-01`（控制器 cgroup 强制校验 + 激活失败委托独立 `recovery.service` + `OnFailure`）、`PROD-FIX-02`（消费前强制 socket activation 校验）、`PROD-FIX-03`（原授权持久化绑定与 A2 恢复端到端重核，升级 `test_fix02`）、`PROD-FIX-04`（绝对单调截止锚定与写前/落盘后/`execve` 前复核）、`PROD-FIX-05`（缺维护锁目录 fail-closed）、`PROD-FIX-06`（OpenSSL 验签与暂存移出 `state_dir_lock` 短锁）及 `shutil.which("docker")` 兼容修复。
- **证据与门禁**：[产品验证报告（含 §5 第一轮定向修复）](../test-evidence/n3w-t1-v3-1-kf199-product/REPORT.md) · 证据 ID：`EV-20261225-013`（`37f3af96` 7/7 红灯基线复现）、`EV-20261225-014`（完整 `.venv` 含 `paho-mqtt`/`jsonschema` 10 套回归 610 passed / 1 skipped / 0 failed + 7 项独立复核连续两轮 7/7 PASS）、`EV-20261225-015`（真实 `systemd 255` 正式 CLI 入口 `PROD-SYS-01～13` 13/13 PASS、锁内 `systemctl=0`、`cleanup_ok=true`）。继续保持 `KF_199=OPEN`、`PHYSICAL_USE_READY=false`、`MERGE_ALLOWED=false`、`PRODUCTION_AUTHORITY=false`。

### 2026-12-25 — KF-199 方案 C 最小产品实现（OPEN：云端产品回归与真实 systemd 255 隔离验证通过，待独立复核与备用 T1 `T1-C01～T1-C05` 实机授权）

- **路线与范围**：用户正式批准路线 1 与 A2 授权语义；从干净 FIX-D 基线（`8969e599`）另开分支 `feat/n3w-t1-v3-1-kf199-option-c`，可独立回退产品提交 `120afd6a556f2a3e741809f4d6e6b8a650fd531c` 仅实施 KF-199 最小产品改动（3 派生状态、2 类锁、唯一签票核心 `_issue_trial_locked`、FIX-01～FIX-05、A2 双故障语义、主循环 `sd_notify`/看门狗与 `Type=exec` 回退兼容），未触碰其余 12 项整改。
- **证据与门禁**：[V3.1 方案与 A2 增补](../test-evidence/n3w-t1-review/REMEDIATION_V3_1.md) · [产品验证报告](../test-evidence/n3w-t1-v3-1-kf199-product/REPORT.md) · 证据 ID：`EV-20261225-010`（保留 `3fdde495` 历史独立复核 5/10 失败反例）、`EV-20261225-011`（10 套产品回归 586 passed / 0 failed）、`EV-20261225-012`（真实 `systemd 255` 隔离 `PROD-SYS-01～10` 10/10 PASS 与零残留清理）。保持 `KF_199=OPEN`、`PHYSICAL_USE_READY=false`、`MERGE_ALLOWED=false`、`PRODUCTION_AUTHORITY=false`。

### 2026-12-23 — N3-W T1 整改方案 V2.0（13 项：云端整改与联合回归完成，待备用 T1 实机签收）

[方案定稿与历史编号映射](../test-evidence/n3w-t1-review/REMEDIATION.md) · [云端联合验收与备用 T1 交接报告](../test-evidence/n3w-t1-fix-d/ACCEPTANCE_AND_LIVE_HANDOFF.md)。云端证据：`EV-20261223-002`（`#850`）、`003`（`#851`）、`004`（`#852`）、`005`（`#853`）、`006`（`T1-FIX-D`）；以下原始复核证据后缀统一省略 `EV-20261222-`，均保留追溯且不作为整改通过证据。未过备用 T1 实机的 P1 项不提前关闭。

- KF-201（P1 · 隔离通过待实机 · `#850`/`#851`）[出厂装配](../test-evidence/n3w-t1-review/20261222-t1-software-ota-review.md) · 051、052、053、054
- KF-190（P1 · 隔离通过待实机 · `#851`）[默认角色最小授权](../test-evidence/n3w-t1-review/20261222-t1-03-broker.md) · 021、022
- KF-199（P1 · 隔离通过待实机 · `#852`）[激活期间专用锁](../test-evidence/n3w-t1-review/20261222-t1-08-updater.md) · 043、044
- KF-200（P3 · 云端边界回归通过待实机合拢 · `#852`）[终态与程序可用性分离](../test-evidence/n3w-t1-review/20261222-t1-08-updater.md) · 043、044、047、048
- KF-189（P1 · 隔离通过待实机 · `#852`）[网络保护后的按需恢复](../test-evidence/n3w-t1-review/20261222-t1-02-startup-recovery.md) · 017
- KF-191（P1 · 隔离通过待实机 · `#852`）[证书续签与回退](../test-evidence/n3w-t1-review/20261222-t1-03-broker.md) · 021、022
- KF-192（P1 · 隔离通过待实机 · `#853`）[节点退役与并发发布](../test-evidence/n3w-t1-review/20261222-t1-04-manager.md) · 025、026、029、030
- KF-193（P2 · 评审接受限制 · `#853`）[周期遥测尽力交付](../test-evidence/n3w-t1-review/20261222-t1-04-manager.md) · 025、026
- KF-194（P2 · 隔离通过待实机 · `#853`）[自动限制去重明细](../test-evidence/n3w-t1-review/20261222-t1-04-manager.md) · 025、026
- KF-195（P2 · 评审接受限制 · `#853`）[HA 离线退役](../test-evidence/n3w-t1-review/20261222-t1-05-home-assistant.md) · 029、030
- KF-196（P3 · 云端边界回归通过待实机合拢 · `#853`）[升级按钮](../test-evidence/n3w-t1-review/20261222-t1-06-ota.md) · 033、034
- KF-197（P2 · 隔离通过待实机 · `#853`）[历史数据保护](../test-evidence/n3w-t1-review/20261222-t1-07-ha-usb.md) · 039、040
- KF-198（P3 · 云端边界回归通过待实机合拢 · `#853`）[USB 容量记录](../test-evidence/n3w-t1-review/20261222-t1-07-ha-usb.md) · 039、040

### 2026-12-14 — KF-178 N3-W 远端 ESP-NOW 子节点无无线授时导致 LCD 右下角常显 `--:--` 及午夜 DLI 不清零（OPEN / DEFERRED：登记留档，待 N3-L 完成后补充开发）

- 源码核实：出货板无带纽扣电池独立外置 RTC，现行 N3-W 远端 ESP-NOW 子节点仅单向上报 `uptime_ms`（由 T1 Manager 打 `received_at`），未实现经中继下发无线授时。
- 实际影响：① [display.yml](../../firmware/esphome_rc/f1_0_rc2/packages/display.yml#L342-L347) 因 `system_time` 无 SNTP 同步，LCD 右下角持续显示 `--:--`；② [core.yml](../../firmware/esphome_rc/f1_0_rc2/packages/core.yml#L132-L144) 依赖午夜 `00:00:00` 触发的「今日累积光照（DLI）清零与较昨日对比」永不触发；③ 未来扩展远端双向控制时同样缺少绝对时间校准。
- 处置与排期：按项目负责人决策先开分支标记留档，不打断当前 N3-L 主线，待 N3-L 完成后复用 T1 经中继/网关下发认证授时的设计统一补充开发（详见 [N3W_REMOTE_NODE_TIME_SYNC_DEFERRED_20261214.md](N3W_REMOTE_NODE_TIME_SYNC_DEFERRED_20261214.md)，`TEST_EVIDENCE_IDS=NONE_REQUIRED(design-and-backlog-doc-only)`）。

### 2026-12-08 — KF-177 双中继强弱 RSSI 优选（F6）在 ESP32-C6 双 AP 实机上连续 3/3 失效（GUARDED：已坐实根因、落地跨阶段弱信号补扫修复并通过实板全套回归）

- 在精确 `main`（`fbf03554`）双 AP（Ch 3 / Ch 8）3 板物理 RF 验收中，`Board-C` 距 `Board-A` 近距无遮挡（50 cm 与 5 cm）、`Board-B` 隔墙条件下，`F6`（含热切换与冷重启）连续 3/3 选出 `Board-B`；`F6-DIAG` 已排除板卡拿反、5 cm 近场饱和与 `Board-C` 中继故障。
- 通过 `3608faa8`（PR #830）新增生产安全观测日志在 `Board-A` 抓 85 秒冷启动串口，**100% 坐实根因**：
  1. ESP32-C6 独立 ESP-NOW 下 `info->rx_ctrl` 与 `rssi` **完全正常**（8/8 包 `rx_ctrl=1`，真实动态 `rssi=-70 ~ -79 dBm`），排除芯片/驱动 RSSI 失效；
  2. 隔墙的 `Board-B` 当时实际连接在 `AP0` 的 **Ch 6**（`pkt_ch=6 rx_ch=6 avg_rssi=-72 dBm`），而近距无遮挡的 `Board-C` 工作在 `AP2` 的 **Ch 8**；
  3. 原实现在 Stage 1 `FAST` 扫描（`1/6/11`）只要收到任意候选即短路冻结，导致 Ch 6 的弱信号中继（`-72 dBm`）阻断了 Stage 2 全信道扫描，从未监听 Ch 8 上的强信号中继（`-38 dBm`）。
- 修复提交 `a516898` / `4424354`（PR #830，方案 B）在 `SimpleProductPolicy` 新增 `fast_accept_min_rssi_dbm{-70}`：Stage 1 窗口结束时若最强候选均值 `< -70 dBm` 且法规域存在非 `1/6/11` 信道，自动保留已有候选并升级执行 Stage 2 `FULL` 扫描合并择优（`>= -70 dBm` 仍保持快切，全扫无更强候选时照常回落采纳保留候选），并补齐 5 项 C++ 单测、Python 契约测试与 R4 去桩门禁（`48069998182` / `48069998323` / `48069998391` 全绿）。
- 精准固件制品 `16173050264`（`4424354`）实板闭环回归全部通过（全程容器 `0/0/0` 重启，未碰生产 T1）：
  1. **跨阶段方案 B 实测**：`-70 dBm` 精确边界留在 Stage 1，移远至 `-72 dBm`（Ch 6）精准触发升级全扫，拦截 Ch 7/Ch 9 邻道泄漏（`reason=6`），在 Ch 8 采到 `Board-C`（`-38 dBm`）并选中上报（`EV-20261208-007`）；
  2. **同信道 Ch 8 对抗哈希 `F6`**：将 `Board-B` 擦刷并迁至 `AP2`（Ch 8）后，Stage 1 0 候选进入 Stage 2，Ch 8 同驻留窗采到先到且赢哈希的 `Board-B(HashWin, -71 dBm)` 与后到输哈希的 `Board-C(HashLose, -41 dBm)`，强信号 `Board-C(HashLose)` 凭 RSSI 胜出并上报 `boot=6, seq=0`（`EV-20261208-008`）；
  3. **同启动 `F7` + `F3` 抽检**：拔除活跃中继 `Board-C` 后同启动 `boot=6` 无缝切至备用中继 `Board-B`（`seq=8→14`，`Board-C` 插回后稳态零抖动）；恢复 `AP1` 后同启动 `boot=6` 自动回切 `src=direct`（`seq=22`）。 [EV-20261208-003](../test-evidence/index.jsonl) · [EV-20261208-005](../test-evidence/index.jsonl) · [EV-20261208-006](../test-evidence/index.jsonl) · [EV-20261208-007](../test-evidence/index.jsonl) · [EV-20261208-008](../test-evidence/index.jsonl) · [EV-20261208-009](../test-evidence/full-channel-fallback-rf/20261208-RF-03-kf176-kf177-defect-fixes-and-physical-regression.md)

### 2026-12-08 — KF-176 首次注册后 <60 秒内断电因 boot_session 延迟落盘导致永久 fail-closed 锁死遥测（GUARDED：源码、主机单测与实板 <60s 断电重启实机回归通过）

- 在 3 板入网实机测试中，首次扫码注册完成（LCD 显示「已联机注册」）后若在首个 60 秒遥测周期前断电重启，下次启动会因 `fresh_identity_candidate_=false` 且 NVS 尚无 `boot_state` 而触发 `[E][n3w_boot_session:508]: Provisioned identity has no durable boot-session counter` → `greenhouse_n3w_core was marked as failed`，永久拒发遥测直至擦除重注。
- 根因是 `SimplePairingClient::finalize_committed_()` 仅提交 `peer`/`broker` 并擦除 `ack_store_`，未同步持久化初始 `boot_session=0` 下界，计数器落盘被推迟到 60 秒后首次 `take_telemetry_identity()`。
- 修复提交 `3608faa8`（PR #830）新增 `ensure_initial_boot_session_floor()` 与 `BootSessionManager::begin_provisioned()`，在 `SimplePairingClient::finalize_committed_()` 清除 `setup_secret_store_`/`pairing_intent_store_`/`ack_store_` 之前先原子持久化并回验初始 `0` 下界（保留已有恢复下界不被降低，同时维持已持久化身份缺计数器时的防回滚 fail-closed）。已通过主机 C++ 单测、契约测试、R4 去桩构建（`48045440792`）与精准工件（`16161375680` / `a4ded3c2...`）实机回归：`Board-A` 擦除刷机并定向清除备用 T1 旧记录后首次扫码注册，在 LCD 显示「已联机注册」后 15–20 秒内拔电重启并静置 75 秒，备用 T1 只读核验 `DEFECT1_BOOT_SESSION_LIVE=PASS`（`boot_session_hex=0000000000000001`, `seq=8`, `last_source=direct`, `restarts=0/0/0`）。 [EV-20261208-003](../test-evidence/index.jsonl) · [EV-20261208-004](../test-evidence/index.jsonl)

### 2026-12-07 — KF-175 HA「系统更新状态」在单笔单组件 OTA 事务中混杂其他组件历史终态与 USB 拔除提示（GUARDED：源码回归与备用 T1 实机闭环通过）

- 备用 T1 R9-05 实机升级 Manager 时，HA「系统更新状态」同时把 12-03 HA 历史回滚（「Home Assistant 升级失败，已恢复升级前的版本」及「USB 可安全拔除」）和 Broker 历史提交拼进同一行，严重误导用户。
- 根因是 `HomeAssistantUpdateSurface._product_message` 遍历拼接了全部三组件账本，`value_template` 未将 `USB 可安全拔除` 限定在 Home Assistant 焦点组件，且旧宿主状态协议 `/4` 未暴露 `latest_component`。
- 修复提交 `c4d1ba1`（已随 PR #828 合并至正式主仓 `2574a367`）改为单笔事务单组件焦点展示、仅焦点为 `Home Assistant ` 时附加 `USB 可安全拔除`，并新增向后兼容 `/5` 协议（`latest_component`，对 `0.2.0` 旧宿主自动回退 `/4`～`/1`）；除 1712 项回归与真实 Jinja2 3.1.6 沙箱通过外，已使用正式主仓 ARM64 工件 `16026690159` 在备用 T1 完成 `0.0.7 → 0.0.8` 实机一键升级（`R10_03_KF175_COMMITTED_HEALTHY`），现场确认页面仅显示 `Manager 升级成功（当前运行 fresh-2574a3671741）`，零 HA/Broker/USB 混杂。 [EV-20261207-005](../test-evidence/t1-ota-v1.4-s3/20261207-R9-05-single-transaction-status-isolation.md) · [EV-20261207-010](../test-evidence/t1-ota-v1.4-s4/20261207-R10-03-kf175-spare-manager-live-closure.md)

### 2026-12-07 — KF-174 R9-05 只读状态回读脚本误把 frontend.json 摘要与审批 offer_id 直接比对导致假阴性 STOP（GUARDED）

- R9-05 实机 Manager 一键升级成功后，`mode='status'` 返回 `STOP / unexpected_manager_intent`。根因是 `run_spare_r9_05_manager_trial.py` 把意图账本里的 `entry["digest"]`（实际为 `signed-releases/manager/frontend.json` SHA-256）误与审批文件摘要 `offer_id` 直接比对，且旧单测用 `digest=offer_id` 遮蔽了该差异。
- 修复提交 `9aeefa8` 改为读取并校验 `frontend.json` 的 `schema`/`offer_id`/`approval_sha256`/`release_id`/`target` 及其精确摘要，补齐真实 `frontend.json` 回归并在备用 T1 实机回读通过 `R9_05_COMMITTED_HEALTHY`。 [EV-20261207-002～004](../test-evidence/t1-ota-v1.4-s3/20261206-R9-05-spare-manager-normal-trial.md)

### 2026-12-07 — KF-173 Updater 固定启动器与业务事务争用同一状态目录锁阻断恢复保护与 systemd 启动检查（GUARDED）

- 备用 T1 R9-05 登记序号 `6` 时在 `require_manager_recovery_guard` 报 `manager_recovery_guard_not_available`；隔离复现确认父进程持有 `/var/lib/n3w-t1-core-updater` 业务目录锁时，旧固定启动器执行能力检查和 `ExecCondition` `--check-application-start` 均因非阻塞加锁失败返回 `updater_bootstrap_io_unavailable`。
- 修复提交 `d9780d3` 仅对白名单只读保护命令在锁争用时校验受保护终态记录与已接纳槽位摘要并复读一致后执行，非保护命令与 Updater 非终态仍拒绝；通过隔离 Linux 真实 systemd 255 验收、备用 T1 受控备份更换现场持锁复核及 R9-05 实机一键升级提交健康。 [EV-20261206-038～042、EV-20261207-004](../test-evidence/t1-ota-v1.4-s3/20261206-R9-05-updater-guard-lock-repair.md)

### 2026-12-06 — KF-172 Mac 离线签包重复提示加密私钥口令（隔离回归通过）

- 原入口用独立 OpenSSL 进程校验公钥、签索引和签清单，每次单独提示口令。操作员在公钥校验通过后，第一次签名的独立解锁报 `bad decrypt`，没有生成可回传签包。
- 新入口在签名前只读一次终端口令，以标准输入交给 OpenSSL 核对本机公钥并分别签两份文件。回归覆盖真实加密钥的单次提示、错误口令、错误公钥和安全终端不可用。正式 Mac 重跑待回件。 [EV-20261206-014、015](../test-evidence/t1-ota-v1.4-s3/20261206-R9-03-replacement-manager-signing-handoff.md)

### 2026-12-05 — KF-171 HA 的上游 zstd OCI 布局超出冻结装载格式（实验传输已验证）

- GHCR HA 2026.10.4 ARM64 的 22 个层使用 zstd。冻结装载校验拒绝该 OCI 传输。按原 config 和每层 diff ID 重封装为 Docker save tar.gz 后，单标签校验及实验签名准入通过。新传输使用自己的 SHA-256。 [EV-20261205-048、049](../test-evidence/t1-ota-v1.4-s3/20261205-R9-02-exact-input-recovery.md)

### 2026-12-05 — KF-169 HA 原盘恢复被显示为普通升级（隔离浏览器回归通过）

- 冻结 HA USB 账本在 U11 保留 `ACTIVE` 并设置 `recovery_required=true`。旧状态卡和独立页遗漏这一组合，原盘缺失时显示“升级进行中”。
- 从真实 HA 控件发起后，以冻结 Updater 的同笔夹具账本复现。修复依据宿主恢复标志和观察到的原盘状态显示提示。增加缺盘、原盘已见与正常 U11 的回归。 [EV-20261205-044、045](../test-evidence/t1-ota-v1.4-s3/20261205-R9-02-isolated-ha-product-acceptance.md)

### 2026-12-05 — KF-170 Cloud Docker 的 vfs 存储限制阻断 HA 镜像解包（环境约束）

- 在隔离 Cloud Linux 拉取 HA 2026.10.4 时，层下载后在解包阶段返回 `no space left on device`。采用同版本 HA Core 的原生前端验证产品控件，镜像切换仍需精确业务工件和足够的容器存储。 [EV-20261205-046](../test-evidence/t1-ota-v1.4-s3/20261205-R9-02-isolated-ha-product-acceptance.md)

### 2026-12-05 — KF-168 统一状态卡漏报 HA 终态并可显示过期状态（本地回归通过）

- 原卡片只按 Manager 和 Broker 汇总空闲时的终态。HA 已提交或已恢复时可能没有相应结果。MQTT 保留快照再次送达时，单靠接收时限也可能显示陈旧结果。
- 统一状态使用三个组件的宿主终态、活动事务和实际观察时间。恢复仍在进行时显示恢复，过期或不可读的快照显示状态不可用。U 盘安全拔除还需时限内的独立凭据。 [R9-01 回归](../test-evidence/t1-ota-v1.4-s3/20261205-R9-01-product-entry-and-local-status.md)

### 2026-12-05 — KF-167 备用 T1 迁移探针加载完整模块超过时限（备用 T1 首次迁移通过）

- 精确迁移执行器在备用机 `plan` 阶段返回 `updater_ipc_health_unverified`，授权未进入认领。现场原因需要单独核对进程身份、监听 FD、Manager UID 状态回执和暂存执行器权限。
- 已用归档 R2 隔离验证只读分项收集。先取得现场回执，再决定是否修复执行器或现场准备。 [现场停止与取证](../test-evidence/t1-ota-v1.4-s2/20261205-UOTA-06-spare-ipc-preflight-stop.md)

- 后续同一开机周期的实机采样通过全部 IPC 判据，R2 仍实装，首次迁移认领日志缺席。聚合失败的原因未复现，保留完整 `plan` 重试门禁。 [备用机回执](../test-evidence/t1-ota-v1.4-s2/20261205-UOTA-06-spare-ipc-preflight-stop.md#后续备用机只读回执)

- 完整 `plan` 使用同一精确工件和 root 非 PTY SSH 仍复现汇总错误。现有迁移执行器保持原准入判据，下一条现场诊断捕获完整计划内的实际 IPC 子错误。 [复测停止](../test-evidence/t1-ota-v1.4-s2/20261205-UOTA-06-spare-ipc-preflight-stop.md#完整预检再次停止)

- 完整预检的现场诊断定位到已校验暂存执行器的探针子进程连续三次超过 4 秒等待上限。独立采集曾使用 6 秒上限。后续按导入、状态读取和共享锁上下文计时。 [现场探针超时](../test-evidence/t1-ota-v1.4-s2/20261205-UOTA-06-spare-ipc-preflight-stop.md#完整预检内的探针子进程超时)

- 备用机在同一 IPC 进程下确认完整导入用时 4,178 毫秒，仅加载底座的完整探针耗时 861 毫秒。将探针分流提前到迁移 ZIP 入口，保留既有 UID、状态校验和 4 秒门限。 [现场分段计时](../test-evidence/t1-ota-v1.4-s2/20261205-UOTA-06-spare-ipc-preflight-stop.md#备用机计时确认导入开销)

- `b56285dc` 修复完成精确构建和独立 Runner 回归，现场使用新清单重新执行只读计划。 [修复及工件](../test-evidence/t1-ota-v1.4-s2/20261205-UOTA-06-migration-probe-startup-repair.md)

- 修复工件 `15907502860` 在同一备用机通过完整只读 `plan`，以新清单重新绑定已获批准的首次迁移。 [新版现场回执](../test-evidence/t1-ota-v1.4-s2/20261205-UOTA-06-spare-repaired-migration-plan-pass.md)

- 备用 T1 使用修复工件完成首次迁移。现场 R2 固定入口预检、IPC 接管和原件保全均通过。 [实机迁移](../test-evidence/t1-ota-v1.4-s2/20261205-UOTA-06-spare-first-migration-accepted.md)

### 2026-12-05 — KF-166 迁移探针在严格 umask 下无法读取公开执行器（隔离回归通过，现场修复工件通过）

- 构建目录和执行器继承 `077` umask 时，Manager UID 无法执行旧 IPC 回执探针，迁移预检会停止。
- 构建器明确设置公开工件目录为 `0755`、执行器为 `0644`。迁移授权仍走受保护的独立文件。隔离验证使用真实降权探针。 [精确迁移复核](../test-evidence/t1-ota-v1.4-s2/20261205-UOTA-06-exact-migration-review.md)

- 最终现场工件通过旧 IPC 探针并完成迁移。严格 umask 故障复现保留隔离证据。 [实机迁移](../test-evidence/t1-ota-v1.4-s2/20261205-UOTA-06-spare-first-migration-accepted.md)

### 2026-12-05 — KF-165 UOTA-05 的 Manager A→B 原上游 ZIP 缺失

- 同提交的 Manager 源码和 KF-144 通过。原 Manager 精确包作业指定 `13319777217`，上游 API 返回 404，依赖该 ZIP 的 Pre-U1 跳过。
- 邻接验证明确绑定 S1 收口采用的 Manager 切片 `15830168737`。核对源 run、源提交、原始 ZIP 摘要与大小，再用同一 S2 候选执行冻结模拟。旧上游工件缺失单独记录。 [UOTA-05 验证](../test-evidence/t1-ota-v1.4-s2/20261205-UOTA-05-exact-candidate-review.md)

- R9-02 可读取 S1 替代切片 `15830168737` 的元数据。执行机的文件传输大小和出站策略阻断本轮精确 ZIP 复核。 [EV-20261205-046](../test-evidence/t1-ota-v1.4-s3/20261205-R9-02-isolated-ha-product-acceptance.md)
- R9-02 续验已复算 S1 替代切片原字节。该包指定的前代 Manager A 工件 `13206763644` 在原仓库及迁移仓库均返回 404。保持按前代运行身份核验的门禁。 [EV-20261205-047、051](../test-evidence/t1-ota-v1.4-s3/20261205-R9-02-exact-input-recovery.md)
- R9-02 按历史源码、基础镜像摘要及已知依赖重建了隔离前代 A。重建 config ID 和 TAR 摘要均与历史值不同。已将构建方法和新旧身份一并归档，后续实验使用自己的摘要绑定。 [EV-20261205-052](../test-evidence/t1-ota-v1.4-s3/20261205-R9-02-rebuilt-manager-predecessor.md)

### 2026-12-05 — KF-162 Updater 重试可能使用尚未同步的候选槽位

- 发布候选目录后注入其父目录同步失败。原实现第二次调用只检查可见文件是否相同，继而认领授权并抬升水位。
- 重试校验槽位字节后再次同步发布目录。目录持续同步失败时，激活记录和已安装水位逐字节保留。恢复可同步后才允许试运行。 [UOTA-05 复核](../test-evidence/t1-ota-v1.4-s2/20261205-UOTA-05-exact-candidate-review.md)

### 2026-12-05 — KF-163 Updater 原业务信任策略只校验了公钥

- 不同的公钥可与无效的业务发行来源或序列一起通过 Updater 准入。当前准入复用既有业务发行策略的只读验证器，对来源、序列、文件权限和公钥验证均保持拒绝语义。 [UOTA-05 复核](../test-evidence/t1-ota-v1.4-s2/20261205-UOTA-05-exact-candidate-review.md)

### 2026-12-05 — KF-164 备用 T1 实装 R2 Updater 缺少直升与自动回退验收能力

- 使用 R2 原构建器重建已记载基线。旧版拥有 Manager 恢复能力，缺少试运行准备子命令和 Manager 目标验收能力。当前 UOTA-05 隔离试运行绑定有上述能力的前代。UOTA-06 必须先只读复核实装字节与能力。实装若与所重建 R2 同一能力，停止直升并另行绑定可验证的迁移方案和授权。 [UOTA-05 复核](../test-evidence/t1-ota-v1.4-s2/20261205-UOTA-05-exact-candidate-review.md)
- UOTA-06 操作员回执确认备用机实装与归档 R2 同一 SHA-256。最终启动器的健康检查在 R2 的目标验收能力上停止，自动回退也使用同一检查。首次迁移需保全 R2，再另行验证兼容前代。 [现场回执](../test-evidence/t1-ota-v1.4-s2/20261205-UOTA-06-r2-receipt-and-migration-gate.md)
- 同一开机周期复核 12 个现场非 PYZ 文件均匹配。隔离复测 UOTA-04 的准备入口仍未满足 UOTA-05 的三项目录持久化和信任拒绝检查，不能直接将该入口作为现场桥接准备路径。 [比对与迁移范围](../test-evidence/t1-ota-v1.4-s2/20261205-UOTA-06-spare-payload-match-and-migration-scope.md)

- 备用 T1 已使用受控迁移路径切换至兼容前代 `0.1.0`，R2 原件完整保留。该实装前代随后用独立签名和单笔授权接通冻结候选 `0.2.0`，实机提交及实际 IPC 回读通过。现场试运行故障回退仍待单独验收。 [实机迁移与试运行签名绑定](../test-evidence/t1-ota-v1.4-s2/20261205-UOTA-06-spare-first-migration-accepted.md) · [签名试运行现场验收](../test-evidence/t1-ota-v1.4-s2/20261205-UOTA-06-spare-signed-trial-accepted.md)

### 2026-12-05 — KF-160 Updater 终态目录未同步时误报成功（隔离故障回归通过）

- 在终态重命名之后注入目录同步失败。旧切换入口可看到 `COMMITTED` 并返回成功，后续恢复也可能直接返回可见的终态。
- 已有事务的终态需要在共享锁内确认目录同步。持续失败时切换、恢复和新业务写入均返回失败。同步恢复后可重读同一终态，保持槽位和水位，不重复启动 IPC。 [复现与回归](../test-evidence/t1-ota-v1.4-s2/20261205-UOTA-04-interruption-and-compatibility.md)

### 2026-12-05 — KF-161 Updater 健康回执接受未知或非空闲状态（隔离故障回归通过）

- 旧启动器把缺少 `active_component` 的产品状态视为空闲，也会接受未知的旧版 IPC 阶段。故障样本包括缺字段、活动状态、畸形错误码和无法解析的响应。
- 候选及前代先确认完整、有效的空闲业务状态，再运行启动守卫。IPC 回执只接受该版本协议中的空闲或终态，旧账本仍保留原有终态。 [复现与回归](../test-evidence/t1-ota-v1.4-s2/20261205-UOTA-04-interruption-and-compatibility.md)

- 备用 T1 正常试运行的终态及实际 IPC 回读通过。KF-160 至 KF-163 的落盘失败和异常状态注入保持精确隔离验收范围。 [S2 收口与发布边界](../test-evidence/t1-ota-v1.4-s2/20261205-UOTA-07-stage-closure-and-s3-handoff.md)

### 2026-12-04 — S1-08 Manager 新版临时取证缺失立即回滚（源码与实验室验收通过）

- 精确候选 `051ee767a901` 上，Manager 新版运行时首次 A1 取证发生临时读取错误。Generic V2 的异常路径立即停服、恢复并启动前代；对照正常提交。
- V1.4.1 §5.2 的要求是新版暂缺必检证据时保留新版运行及恢复点，在同一事务内按持久预算补验。前代健康持续补验维持独立，补验期间保持既有事务和授权约束。原候选的该问题阻塞了 S1 阶段验收。 [复现与验收 EV-20261204-028](../test-evidence/t1-ota-v1.4-s1/20261204-S1-08-stage-acceptance.md)

- 修复候选 `36e44d85cee0` 的回归护栏覆盖暂缺证据继续运行、跨进程沿用预算、补验通过只提交一次、明确故障和耗尽预算后受控恢复。新恢复 ZIP 已独立复算。最终候选 `a8fb3516e555` 的 Manager A→B、全新安装载荷和同提交原生 ARM64 回验均通过。实机验证仍待单独验收。 [S1-08 收口 EV-20261204-043](../test-evidence/t1-ota-v1.4-s1/20261204-S1-08-closure-and-S2-handoff.md) [修复与重验 EV-20261204-032～034](../test-evidence/t1-ota-v1.4-s1/20261204-S1-08-manager-target-acceptance-remediation.md)

### 2026-12-04 — 冻结 Pre-U1 Manager 模拟缺少宿主开机身份接口（精确模拟已通过）

- 候选 `36e44d85cee0` 的 Manager A→B 精确包通过校验，冻结模拟在新版验收采集宿主开机身份时触发 `AttributeError`。候选 `a8fb3516e555` 修复模拟宿主，保留冻结清单、归档哈希与事务保护断言，并验证首次验收持久化。GitHub 用同一流水线下载的精确包通过冻结模拟。 [EV-20261204-036、038](../test-evidence/t1-ota-v1.4-s1/20261204-S1-08-manager-target-acceptance-remediation.md#精确-ci-终态复核)

### 2026-12-04 — S1-07 云环境工件下载与隔离试验条件（OPEN）

- Actions API 可读工件元数据。直接下载在 GitHub Actions 存储重定向处返回 403。环境授权确认未完成。校验原始 ZIP 时继续使用冻结 ID 和摘要。 S1-07 四份原件已完成复算，余下三份由只读 GitHub Actions 作业取回并通过字节校验（`EV-20261204-026`）。云实例代理限制仍记为环境问题。
- 本机 Buildx docker driver 的 TAR 导出和 ARM64 运行不足，HA 拉取触发 Docker VFS 存储上限。保持原生 ARM64 构建、工件回下载和同 head 的三服务隔离 CI 证据绑定。恢复包和 Broker TAR 可用确定性入口在云端重建。
- 本地 pytest 按仓库要求设 `umask 022`，完整 Manager 套件的 replica fixture 须使用系统临时目录。保留目录权限和运行入口护栏。 [S1-07 环境与回归记录](../test-evidence/t1-ota-v1.4-s1/20261204-S1-07-exact-candidate-and-lab.md)

### 2026-12-03 — HA 提交后已接受组合仍为旧基线

- 已验签的 HA 事务可以到达 U13A，但原 Worker 只为 Manager 和 Broker 更新 `accepted-release.json`。后续组件按实测 HA 校验前代时拒绝旧组合。
- 定向回归在旧整合提交复现此差异。修复以受保护的 HA 提交账本、原清单摘要和实测三组件身份为依据，在安装后或重试定时器中补记组合。待补记时拒绝覆盖当前 HA 终态。回归覆盖正常补记、重复运行、同伴漂移、保留后续已接受组合及旧签名格式兼容。

### 2026-12-04 — S1-06 Mac 离线签包输入路径被拒绝

- 公钥和原生 Manager ZIP、清单、TAR 校验通过后，签包在开始签名之前返回 `ha_ota_ipc_release_input_unavailable`。Mac 入口把临时目录的 `/var/folders/…` 别名传给了要求真实路径的输入读取器。
- Mac 入口创建私有临时目录后将其解析为真实路径，输入读取器继续检查路径、权限和所有权。隔离回归先复现原报错，再通过原读取器读取信任文件和发布清单。Mac 正式签包复验待完成。见 `EV-20261204-006`、`EV-20261204-007`。 [签包准备及复测](../test-evidence/t1-ota-v1.4-s1/20261204-S1-06-manager-mac-signing-preparation.md)

### 2026-12-02 — H0/H1 评审包在目标分支流程文档前进后失败

- PR #12 的 151 项定向测试通过。旧评审包步骤把目标分支 tip 当作 PR 源码的祖先，目标分支新增两份流程文档变更后步骤退出 1。
- 修复后明确检出精确 PR head，记录目标分支和补丁起点，只有两份指定开发流程文档的基线净差异可通过。源码漂移与检出 SHA 错误继续拒绝。EV-20261202-013、EV-20261202-014 绑定本地回归、GitHub 通过及上传工件。详见[评审包修复](../test-evidence/20261202-pr12-h0h1-review-bundle.md)。

### 2026-12-02 — S1-05 Broker B4 前代身份漏验（源码已修复）

- 已接受 INSTALL 且尚未停服的 B4 中断后，快速终态路径使用整体业务健康、Broker 镜像引用和自然收据，未核对持久的前代 Broker 镜像 ID 及同伴运行身份。
- EV-20261202-008 的两个合成漂移样本均错误落盘 `B10B_ROLLED_BACK` 并清除恢复责任。对照在身份一致时正常终态化。详见[续接复核](../test-evidence/t1-ota-v1.4-s1/20261202-S1-01-to-S1-05-resume-review.md)。
- 回归条件是只有经过精确身份及健康核对的前代才允许回滚终态。漂移或缺证据时保持恢复责任，避免重启已运行服务、恢复数据或重放授权。d96888817 复用 B9 前代核验并禁止 B4 直达 B10B。EV-20261202-009、EV-20261202-010、EV-20261202-011 归档源码回归、精确 CI 与出口复核。实机证据待后续阶段。[修复和复核](../test-evidence/t1-ota-v1.4-s1/20261202-S1-05-broker-b4-recovery.md)

### 2026-11-29 — BOTA-09.2 Broker-only startup dispatch gap (GUARDED_SCOPED_LAB)

- Evidence: BOTA-09.1 exact candidate d679188b707c3c7af10f5382176cef98da4ff1f8, real reboot with terminal HA ledger temporarily absent. Both systemd conditions matched; startup exited 0 and emitted NO_PRE_CUTOVER_RECOVERY. Broker terminal ledger unchanged and stack HEALTHY. Retry only shown starting; active recovery not proven.
- Root cause: non-pending HA resume returns NO_PRE_CUTOVER_RECOVERY; startup only dispatched Broker on NO_PENDING_RECOVERY.
- Repair head bd16b73e02b8252f4d5291a2a78af202da3b8b48; regression head f860da6821398647670a7fc928044c61a0086bcb. Actual default and retry CLI regression with B7 interruption, no-work and terminal immutability, HA priority. RED reproduced original defect, GREEN 12/12 passed, corrected native applicable full regression 459 passed, 2 skipped, 1 deselected, plus 9 tool unit tests passed. Exact new candidate bound. Physical closure verified on successor dc64425087557fa3d6c3d9e099aa6ba9b8fa980b; attempt02 startup direct recovery PASS with absent HA ledger and same transaction. See S7 report; scope limited to tested scenario.
- Evidence: docs/development/N3W_T1_BROKER_OTA_V1_3_BOTA092_STARTUP_DISPATCH_REPAIR_PROGRESS_20261129.md. No new numeric KF ID assigned pending shared registry reconciliation.

### 2026-11-29 — BOTA-09.2 boot-global health gate false failure (GUARDED_SCOPED_LAB)

- Attempt01 startup and first retry failed before global systemd boot completion; second retry completed and restored health. Historical exact exception masked as UpdaterError; structural starting-state rejection independently reproduced.
- Repair dc64425087557fa3d6c3d9e099aa6ba9b8fa980b permits starting only for Broker recovery dispatch, keeps critical component gates and strict normal admission. RED 6 expected failures; GREEN 26 focused, 471 full applicable passes. New exact PYZ b314e96c91742e3524ed5fe322722bab0014ef0fdbbc691fb1287c81ecd42733 deployed and Attempt02 startup direct B7 recovery PASS. Do not restore global boot-completion dependency or drop component-specific gates; preserve HA precedence and terminal immutability.
- Evidence: docs/development/N3W_T1_BOTA092_S6_ATTEMPT02_AND_S7_FINAL_CLOSURE_20261129.md. No numeric KF ID assigned pending shared registry reconciliation. Deferred remote CI/external-input tests not passed; scoped lab guard closure only.

### 2026-11-29 — Local Colima Docker Hub network blockage (environment, OPEN)

- MacPorts/Colima restored after Intel macOS reinstall; VM and daemon work. Docker Hub image pull failed before pytest. Guest Python 3.12.3 and dependency preparation operator-reported PASS.
- Workaround: native guest Linux filesystem test entry docs/development/N3W_T1_BOTA092_NATIVE_LINUX_VALIDATION_ENTRY_20261129.md. No Docker Hub dependency for focused simulated rollback or bundle build; Docker integration gate not replaced. Network root cause and persistent DNS repair not established. Do not retry obsolete Docker test or upgrade Mac Python to address this error.

### 2026-11-29 — Native Linux regression execution environment (WORKAROUND_VERIFIED)

- Attempt 01: 47 failed (42 permission-admission related, 3 history related, 2 missing origin). Retry with full local Git history, verified Anti origin and shell-local umask 022: 459 passed, zero failures, no product source change. Two skips and historical U1 deselection remain explicitly recorded. Exact original umask not returned; Docker Hub connectivity remains OPEN.
- Guard: native checkout must have full history, verified origin, correct fixture ownership and no group/other write permissions; preserve product security checks. Evidence and candidate: docs/development/N3W_T1_BOTA092_NATIVE_LINUX_VALIDATION_PASS_CANDIDATE_BINDING_20261129.md.

### 2026-11-22 T1 OTA V1.2 R7 · 已初始化主机仍被要求保留出厂镜像

- **现象**：备用 T1 使用 PR #815 的 `84da7cd68e2f` 观察包执行 R7 只读预检。`n3wfc4-provision-resume.service` 返回 2，日志归类为 Docker 找不到出厂 Home Assistant 镜像。现场复查也找不到出厂 Manager 镜像，出厂 Broker 镜像仍可查询。HA HTTP 与两项 MQTT 认证探测已有响应，完整运行基线停在 `relevant_failed_units`。
- **根因**：初始化宿主入口在选择设备状态分支前就检查三份出厂镜像，导致已完成初始化的设备在正常校验路径上依赖出厂镜像库存。
- **防回归**：在首次初始化预检和续跑已有初始化事务时检查出厂镜像，完成状态继续验证出厂清单、完成记录与当前设备身份。宿主入口回归覆盖已完成设备的状态、校验和开机路径、未初始化开机不触发初始化，以及缺镜像时首次和续跑路径在更改事务前退出。R7 实机复验待完成。

### 2026-11-21 T1 OTA V1.2 R6 · QEMU 回执进程身份校验

- **现象**：ARM64 运行 `44922270584` 中，HA 订阅成功，Broker 接收并转发自检消息，升级器仍等不到有效回执。
- **已复现的源码路径**：QEMU 10.2.3 会为进程自身模拟 `/proc/self/stat`，其中的启动时间取自模拟器初始化。另一个进程从内核读取该 PID 的启动时间时，两值可能不同，导致活进程的回执被拒绝。
- **防回归**：写入和校验都读取同一内核任务路径的进程启动时间，保留活进程绑定。测试模拟启动时间差并核对匹配接受、错误启动时间拒绝。CI 在联调失败时报告回执读取状态。

### 2026-11-21 T1 OTA V1.2 R6 · HA 首次回执订阅次序

- **现象**：PR #815 的 ARM64 运行 `44920633239` 中，Manager 持续运行，HA 完成 MQTT 配置，但首个维护自检回执超时。
- **已复现的源码路径**：HA 2026.10.0 在没有启用的 MQTT 配置条目时立即返回不可用。回执组件只声明依赖 MQTT 集成时，可能在 N3-W MQTT 引导创建条目前尝试订阅，随后结束后台订阅任务。
- **防回归**：回执组件声明依赖 N3-W MQTT 引导，由 HA 保证先完成配置引导。包测试核对依赖已写入清单。隔离联调继续检查首次启动与重建后的独立回执，失败时记录三个容器的脱敏日志。

### 2026-11-21 T1 OTA V1.2 R6 · 隔离 Manager 配对控制套接字目录权限

- **现象**：PR #815 隔离 ARM64 运行 `44919242572` 中，HA 完成 MQTT 注册后，Manager 在首个维护自检回执前以退出码 1 结束。清理容器前未采集 Manager 日志。
- **根因**：隔离测试用 `mkdir(parents=True, mode=0o700)` 创建状态子目录，套接字父目录仍按默认权限创建。在 `umask 022` 下，用实际 Manager 路径校验器复现 `pairing_control_socket_parent_invalid`。
- **防回归**：显式以 `0700` 创建测试根目录，继续使用实际 Manager 校验器。Manager 退出或等待回执超时时，测试先记录容器状态和脱敏日志，再清理容器。

### 2026-11-21 T1 OTA V1.2 R6 · Manager startup with OTA enabled

- **现象**：候选启用 OTA 后，Manager 的 N3-W 简化服务初始化抛出 `GH_N3W_T1_OTA_ENABLED requires GH_N3W_RUNTIME_ENABLED`。
- **根因**：外层已按完整 N3-W 配置创建 OTA 桥接。构造内部基础服务时关闭了 N3-W 模式，却沿用了只在完整配置中有效的 OTA 开关。
- **防回归**：内部基础服务关闭两个开关，继续接收外层创建的桥接。隔离 ARM64 检查创建空节点状态，经正常 Manager 选择器启动，再用候选 HA 回执组件验证维护自检及 HA 重建后的新回执。此处为隔离回归，实机另行验收。

### 2026-11-05 KF-142 — P5 host-side ad-hoc SSH reuse causes repeated authentication and pre-claim staging STOP

| ID | 范围 | 现场现象 | 根因 | 修复方向 | 状态 |
|---|---|---|---|---|
| KF-142 | T1 Core Updater / Home Assistant P5 host-side staging transport | Attempt 01 在独立 `scp` staging 路径返回 `command_failed:scp:1`；Attempt 02 改为 SSH stdin streaming 后，在同一无 reboot 执行中再次出现第二次密码提示并返回 `command_failed:ssh-stream:255`。两次均为 `apply_invoked=false`、`authorization_claimed=false`、`authorization_consumed=false`、`t1_mutation=false` | P5 executor 自建 `ControlMaster=auto/ControlPersist` 连接管理，绕开项目已冻结并已有 real-sshd 回归覆盖的 `n3w_t1_ssh_transport.SSHTransport`；因此 child transport 没有被统一的“显式 master + child 禁止认证回退 + master-loss fail-closed”合同约束。Attempt 02 的第二次密码提示直接证明同一 epoch 的单次认证合同未满足；exit 255 的更窄网络/sshd 原因不从清洗后的 stderr 猜测 | P5 改为复用统一 `SSHTransport.start_epoch()`；host key 由本地 trusted known_hosts + expected SHA256 显式绑定；所有 child ssh/stream 使用同一个 control socket，强制 `ControlMaster=no`、`BatchMode=yes`、禁止 password/kbdinteractive/pubkey fallback、`ProxyCommand=/usr/bin/false`；将 `tools/n3w_t1_ssh_transport.py` 加入 P5 source binding；补 P5 focused regression tests | SOURCE_REPAIR_R2_CLOSED_PASS_SSH_HOST_KEY_PREFLIGHT_PENDING |

Guards:
- 同一 SSH epoch 内，除了 `SSHTransport.start_epoch()` 的一次交互式认证外，P5 child transport 不得再次提示密码。
- P5 不得自建第二套 ControlMaster/ControlPersist 状态机。
- child transport 必须在 master 丢失时 STOP，禁止静默重新认证后继续 mutation。
- P5 exact source 必须绑定 `tools/n3w_t1_ssh_transport.py`。
- large artifact 继续使用 stdin streaming；不得为了绕过连接复用问题重新引入独立 `scp` staging。
- pre-claim transport failure 不消费 one-shot apply authorization；claim/apply 开始后禁止 replay。

Evidence:
- Attempt 01: `command_failed:scp:1`, pre-claim/pre-apply STOP.
- Attempt 02: `command_failed:ssh-stream:255`, second password prompt observed in same no-reboot epoch, pre-claim/pre-apply STOP.
- Attempt 02 private evidence root remains operator-local and is not archived publicly.
- R2 repair executable source head: `bdf86c75e882e25d642221c9bb88e883abfe249d`.
- R2 authorization manifest blob: `42bfa90650d42bc2efd425abb93551115a6c02ca`.
- R2 exact executable source head `bdf86c75e882e25d642221c9bb88e883abfe249d` is source-closed by latest docs-aligned PR head `94cd4b00089086e8fc1425142e4fddb21bdb616e` with 15/15 workflows SUCCESS and zero failures.
- `bdf86c75...` -> `94cd4b00...` is docs-only; executable blob remains `b8d40093fe9a000a1b771dde8be0911c9e528292`.
- The existing one-shot HA authorization remains granted, unclaimed and unconsumed.
- Next route is read-only SSH host-key binding preflight. Attempt 03 is not authorized to start from stale commands and must use the R2 CLI inputs `--known-hosts` and `--expected-host-key-sha256`.


Relationship to earlier failures:
- KF-115 remains a different root cause: SCP direct-final-path publication race.
- Golden Master R2C's SSH-stdin/no-scp path is supporting precedent, but KF-142 is specifically the P5 host-side SSH epoch/reuse regression.

### 2026-11-04 KF-141 — T1 Core Updater soft-health convergence can inflate a restart race into FAILED_EMERGENCY

| ID | 范围 | 现场现象 | 根因 | 修复方向 | 状态 |
|---|---|---|---|---|---|
| KF-141 | T1_Core_Updater U1 Manager A→B V2 apply / automatic rollback / runtime classification | U1 B10 R3 fresh plan PASS 后首次真实 apply 进入 mutation；apply 返回 `automatic_rollback_failed`，事务进入 `FAILED_EMERGENCY` / `recovery_required=true`；post inspect 返回 `mqtt_current_authentication_missing`。授权已消费且禁止 replay | `start_services()/wait_services()` 与 `inspect_v2()` 对“ready”定义分裂：前者在服务/容器/listener 收敛后返回，后者立即额外要求 Manager + HA 当前 MQTT 认证和 HA HTTP；同一瞬时软健康窗口又被 automatic rollback 复用，可能把普通启动收敛延迟连续放大成 apply FAIL + rollback FAIL。进一步复核确认 `inspect_v2()` 同时承担结构观测和软健康 gate，导致软健康未收敛时结构状态不可用于 recovery；transaction 还只记录异常类名，丢失精确错误码 | 分离 structural observation 与 convergence validation；apply/rollback 共用同一 bounded canonical convergence wait；增加 read-only `runtime-state` 分类；predecessor 已运行但软健康 CONVERGING 时只等待、禁止先重启；`FAILED_EMERGENCY` 保留给 bounded convergence expiry / hard unresolved；transaction 保存脱敏 `apply_error_code` / `rollback_error_code` / last runtime class + health state；补时间序列 LocalHost tests | CLOSED_PASS |

R3 evidence authority:
- exact executor head `459e240c351ca04c01b94e1ed9ddeb8f21315f0c`;
- one-shot authorization `N3W_T1_CORE_UPDATER_MANAGER_A_TO_B_LIVE_APPLY_U1_V2_20261104_02` is consumed and replay-forbidden;
- target archive was verified before mutation;
- durable V2 transaction records `FAILED_EMERGENCY` and `recovery_required=true`;
- no second apply and no executor-driven automatic rollback occurred.

Exact repaired package closure authority:
`docs/development/N3W_T1_CORE_UPDATER_U1_R3_KF141_EXACT_PACKAGE_CLOSURE_AND_READONLY_RUNTIME_STATE_PREEXECUTION_20261104.md`.

Transaction reconciliation closure authority:
`docs/development/N3W_T1_CORE_UPDATER_U1_R3_KF141_TRANSACTION_METADATA_RECONCILIATION_CLOSURE_20261105.md`.

Post-reconciliation disposition authority:
`docs/development/N3W_T1_CORE_UPDATER_U1_R3_KF141_POST_RECONCILIATION_DISPOSITION_20261105.md`.

R4 real repaired A->B live reapply closure authority:
`docs/development/N3W_T1_CORE_UPDATER_U1_R4_MANAGER_A_TO_B_LIVE_REAPPLY_CLOSURE_20261105.md`.

Final KF-141 disposition:
- exact repaired updater package CLOSED_PASS;
- real predecessor-healthy transaction reconciliation CLOSED_PASS;
- fresh real A->B reapply CLOSED_PASS;
- transaction COMMITTED and recovery_required=false;
- Manager B TARGET_BOUND_RUNNING / HEALTHY;
- Home Assistant and Broker unchanged;
- no second apply or explicit rollback;
- KF-141 is CLOSED_PASS.
- Repository canonical current-stack authority promotion is separate post-acceptance housekeeping and does not reopen KF-141.

Current disposition:
- real T1 runs accepted Manager B `local/greenhouse-manager:fresh-5b32e1ae8210`;
- durable transaction is terminal `COMMITTED` and `recovery_required=false`;
- runtime is `TARGET_BOUND_RUNNING / HEALTHY`;
- Home Assistant and Broker bindings remain unchanged;
- KF-141 is CLOSED_PASS;
- repository canonical current-stack authority promotion and PR #777 merge decision remain pending as a separate post-acceptance gate.

Current source-repair design authority:
`docs/development/N3W_T1_CORE_UPDATER_U1_R3_READINESS_RECOVERY_ARCHITECTURE_REPAIR_DESIGN_20261104.md`.

Guards:
- no new live apply until KF-141 source closure plus fresh read-only live classification/reconciliation;
- no replay of the consumed U1 authorization;
- no blind explicit rollback;
- no manual transaction deletion/edit;
- runtime classification must come from fresh facts, not a stale transaction phase;
- SOFT_RUNTIME_CHECK is required when converged, not on the first instantaneous post-start read.

### 2026-11-03 KF-140 closure — CLOSED_FALSE_POSITIVE

The apparent post-registration Direct telemetry failure was an acceptance-harness false negative, not a product defect. The harness searched legacy/non-applicable Manager strings (`Accepted telemetry node=` / `Rejected telemetry node=`) while the deployed simplified N3-W path logs `Accepted simplified N3-W telemetry source=direct ...`, `Rejected simplified N3-W ingress source=direct ...`, and duplicate status separately. Corrected read-only evidence proves Manager accepted seq 71 through 101 consecutively with zero rejects and zero duplicates; fresh board API capture independently observed seq 100/101 Direct submissions. Each seq 100/101 Manager-accept event was time-correlated to +1097 bytes / +2 data segments on the unique Broker-to-Home-Assistant 1883 socket with a zero-byte pre-event baseline.

Guard: runtime delivery tests must bind their log oracle to the exact deployed Manager source; a zero match against stale text must never be promoted to product failure without raw-window review. For Home Assistant entities whose state value may remain constant, do not require `last_updated` to change as the sole fresh-receipt oracle; use a node-event-bound transport/runtime signal. No firmware, Broker, Manager, DynSec, credential, or HA source repair is associated with KF-140.

### 2026-11-03 KF-139 closure — CLOSED_PASS

Real-T1 closure is complete. The exact repaired Manager `local/greenhouse-manager:fresh-b863ddd95909` was first validated in an isolated real-T1 ARM64/Docker probe: `CredentialLifecycleStore` created `credential-lifecycle.sqlite3` as 0600/999:999 even under `umask 000`, and the existing private-database gate passed. The exact Manager was then deployed through the production updater with Broker continuity preserved and Home Assistant image unchanged. The live empty credential DB was preserved for forensic evidence, then repaired 0644 -> 0600; the live private gate passed.

A single post-repair first-registration attempt then completed `COMMITTED / TERMINAL / COMPLETE` with a non-empty node ID, registrations=1, node_id_leases=1, pairing_sessions=1, registration_events=2, credential-lifecycle assignments=1, active credential generation=1, pairing window CLOSED with `close_reason=committed`, and final 47112 CLOSED. Both historical failed attempts remain `EXPIRED / TERMINAL / COMPLETE` replay tombstones and unresolved count is 0.

Guard: new credential lifecycle DBs must be created privately before SQLite opens them; existing unsafe DBs must not be silently normalized by source code and must continue to fail the private gate. A live incident repair may correct an already-proven empty product-created DB only under an explicit live-mutation gate with forensic backup and post-repair validation. The subsequent authorized stacked convergence upgrades canonical current-stack authority to schema v2 and binds the repository to the same b863 repaired Manager; historical Clean Reference A remains immutable and the immediate predecessor for this repair is Manager B 3539.

### 2026-11-03 KF-139 — credential lifecycle DB mode 0644 blocks R3 47112 first-registration window

| ID | 范围 | 现场现象 | 根因 | 修复方向 | 状态 |
|---|---|---|---|---|---|
| KF-139 | N3-W R3 first registration / Manager B dynamic 47112 pairing window | exact Manager B 收到首次注册 confirm，新增第二条 `ACTIVE / BOOTSTRAP_ACCEPTED / NONE` first-registration attempt；47110/47111 正常，47112 未建立；pairing-window controller 保存 `open_failure / SimplifiedProductRuntimeError`；现场 `credential-lifecycle.sqlite3` 为 0644 | Manager registration startup 通过 `CredentialLifecycleStore` 直接 `sqlite3.connect()` 创建 credential DB，可能按 umask 生成 0644；随后 47112 composition 的 `_ensure_private_database()` 又强制既有 DB 必须无 group/other 权限，导致同一运行路径前后合同冲突并返回 E02 | 新 DB 在 SQLite 打开前以 0600 原子创建并显式 fchmod 0600；既有异常文件不自动 chmod，继续由 pairing private gate fail-closed；补 Manager-style 创建→pairing private gate 和既有 0644 fail-closed 回归测试。现有真实 T1 的 0644 文件不在 source-repair gate 内修改 | SOURCE_REPAIR_IN_PROGRESS |

### 2026-11-03 KF-138 closure — CLOSED_PASS

Manager B semantic-zero-node recheck PASS. The prior STOP was caused by an over-strict acceptance oracle that required the historical first-registration ledger to be empty. The retained row is `EXPIRED / TERMINAL / COMPLETE`, unresolved count is 0, and current registration, node lease, credential, pairing-session, replay and relay-active state are all zero. Terminal COMPLETE rows remain replay tombstones and must not be deleted. Manager B runtime, Home Assistant continuity, Broker continuity, listener contract and systemd health all PASS.

### 2026-11-03 KF-137 live closure — CLOSED_PASS

The repaired updater completed the real Manager A-to-B apply with transaction `COMMITTED / COMMITTED`, `recovery_required=false`, exact Manager B runtime binding, unchanged Home Assistant image, unchanged Broker runtime and exact listener contract. The repaired stop-state handling is therefore source- and live-validated.
### 2026-11-03 KF-138 — Manager B post-upgrade acceptance falsely equated zero-node with empty historical ledger

| ID | 范围 | 现场现象 | 根因 | 修复方向 | 状态 |
|---|---|---|---|---|---|
| KF-138 | T1 Core Stack Manager B post-upgrade read-only acceptance | repaired A→B apply 已 PASS；3 次 status/inspect、COMMITTED transaction、Manager B、HA/Broker continuity、listener、systemd failed units、pairing window 均已通过，但验收脚本在 `business_counts == all-zero` 处 STOP。只读分类随后证明唯一非零项为 `first_registration_attempts=1`，且该行是 `EXPIRED / TERMINAL / COMPLETE`；registrations、node leases、credentials、pairing sessions、replay、relay authorization 全为 0 | 验收脚本把“当前 zero-node / 无未解决 first registration”错误收紧成“历史 ledger 必须完全空”。项目 ADR/source 明确 terminal first-registration rows 是 durable replay tombstones，不应垃圾回收；源码的 unresolved 判据只把 ACTIVE 或 terminal cleanup 未 COMPLETE 视为阻断 | post-upgrade acceptance 改为 semantic zero-node：允许任意 terminal+cleanup COMPLETE tombstone；要求 unresolved_count=0，并继续要求 registrations/node leases/credentials/pairing sessions/replay/relay active state 全为 0、47112 CLOSED、Manager B/HA/Broker/runtime contract 稳定 | ACCEPTANCE_HARNESS_REPAIR_IN_PROGRESS |

禁止为满足验收而删除该 tombstone。若 tombstone 是 `EXPIRED|RESTART_INVALIDATED` 且 `TERMINAL / COMPLETE`，它属于防重放历史证据；只有 ACTIVE、cleanup 非 COMPLETE、或出现当前 node/credential/lease 等业务对象才阻断 zero-node R3 入口。

### 2026-11-03 KF-137 source repair closure — CLOSED_PASS / exact repaired package ready

PR #761 exact head `06866acc9ff8f1e9acb7c3e23097a53031e9b313` passed 13/13 workflow CI and merged as `2e3f1c72e5ac17a9c8a1ecb378148a0d6d2d8c29`. The repair accepts `inactive|failed` only as stable non-active states after successful `systemctl stop`; Manager and Home Assistant running-container counts must still both be zero, while `active` remains fail-closed. Exact repaired updater package run `41561467986`, artifact `13196564439`, digest `sha256:e656223c776cc9f2f9fe0c334f2ae8d65bd26681617b0d6a0d82394f8833ac8c`, pyz SHA256 `6222ab4bdcb53e0b612777a585111f5ab2ab114a1c52a4997252937ef27033cc`. Source repair is CLOSED_PASS; live repaired apply remains separately authorized/accepted.

### 2026-11-03 KF-137 — T1_Core_Updater stop-services rejects valid failed/non-active systemd state

| ID | 范围 | 现场现象 | 根因 | 修复方向 | 状态 |
|---|---|---|---|---|---|
| KF-137 | T1_Core_Updater Manager A→B application service stop boundary | 新 one-shot A→B apply 通过 fresh pre-gate 后在 `stop_services()` 返回 `services_not_inactive`；授权已消费。Updater 随后自动回滚，事务终态 `ROLLED_BACK / ROLLBACK_COMPLETE`、`recovery_required=false`，Manager A 恢复健康。Manager/HA 容器 ID 未变，但 `started_at` 刷新，证明 stop/start 实际发生 | `LocalHost._systemctl()` 已把 `failed` 识别为合法稳定的非活动状态，现有 F4 生命周期代码也把 `inactive|failed` 都视为 stopped；但 `stop_services()` 额外只接受 `inactive`，因此 systemd 在前台 Compose 退出语义下落到 `failed` 时产生 false-STOP | stop 后接受 `inactive|failed`，但继续强制验证 Manager 和 Home Assistant 运行容器数都为 0；`active` 仍 fail closed；补 3 个 focused regression tests 固定三类行为 | SOURCE_REPAIR_IN_PROGRESS |

本次失败不是当前产品停机：自动回滚后 Manager A、Home Assistant、Broker 与 listener contract 均恢复健康，Broker identity 未变，`recovery_required=false`。本次 apply 授权已消费，禁止 replay；source repair 与 exact repaired updater artifact 闭环后必须重新做 fresh read-only preauthorization，并申请新的 apply 授权。

### 2026-11-03 KF-136 live V2 reconciliation — CLOSED_PASS

The separately authorized exact Updater V2 recovery was executed against a fresh `PREDECESSOR_HEALTHY` baseline. It recovered the durable transaction from `FAILED_EMERGENCY / ROLLBACK_FAILED` to terminal `ROLLED_BACK / RECOVERY_COMPLETE_FAILED_EMERGENCY` with `recovery_required=false`. The updater returned `t1_mutation=false`; Manager binding, Manager/HA/Broker runtime identities, restart counts and listener contract remained unchanged. No service restart, A-to-B apply, manual transaction edit/delete, host mutation or Board access occurred.

KF-136 source repair and live reconciliation are now CLOSED_PASS. The guard remains: any future nonterminal updater transaction must be reconciled from fresh runtime facts; if predecessor is already strictly healthy, closure must not restart services or rewrite the Manager binding. A later Manager A-to-B acceptance remains separate and still covers the KF-135 post-start readiness path.

### 2026-11-03 KF-136 live V2 reconciliation preflight — CLOSED_PASS / authorization pending

Fresh real-T1 execution of the exact V2 updater package returned status PASS and inspect PASS with mutation=false. The stale R2 transaction remains `FAILED_EMERGENCY / ROLLBACK_FAILED` and `recovery_required=true`, while the actual runtime is strictly `PREDECESSOR_HEALTHY`: Manager A exact runtime identity PASS, Home Assistant continuity PASS, Broker continuity PASS, listener contract PASS, and all three restart counts remain 0. This is the exact V2 no-runtime-mutation reconciliation case. No rollback/recovery command has been executed yet. Next gate is a separate explicit authorization for transaction reconciliation; expected result is terminal `ROLLED_BACK` with `t1_mutation=false`.

### 2026-11-03 Updater V2 source/package closure — PR #754

PR #754 reviewed head `43de966c70d527433a915f40b9b630227531580a` merged as `24fbc6cdf9b05796487459ad7cae038c0bdc7d5a` with zero tree drift. Exact-head CI passed 13/13; updater tests passed 41/41. Exact Manager-only updater package run `41544508199`, artifact `13187736541`, artifact digest `sha256:e09fb86c8444e0510b0200e759551d3571496064c743b4171992d46ab73babb9`, updater pyz SHA256 `e92c093c7028d57ddc1e2c9c1eeb3fb97a0791a27b262b472c75482eaa3026bf`. Upload/redownload package binding and pyz execution both PASS. Manager tar remains unchanged and Manager was not rebuilt. KF-135/KF-136 source-level V2 repair is closed; live R2 transaction reconciliation and later A->B acceptance remain separate gates.

### 2026-11-03 KF-135 — T1_Core_Updater post-start listener readiness race can false-FAIL apply and rollback

| ID | 范围 | 现场现象 | 根因 | 修复方向 | 状态 |
|---|---|---|---|---|---|
| KF-135 | T1_Core_Updater Manager A→B service restart / post-start verification | R2 apply 在服务重启后返回 `automatic_rollback_failed`；随后事务被记为 `FAILED_EMERGENCY / ROLLBACK_FAILED`，但只读取证证明 Manager A、HA、Broker 实际均已恢复健康，8 次连续 listener snapshot 均为 8883=1 / 47110=1 / 47111=1 / 47112=0 | `wait_services()` 只等 services unit active + Manager/HA 容器出现；严格 `inspect()` 紧接着要求所有 listener 已经收敛。现场日志显示容器约 00:00:53 出现，而 greenhouse-manager 到约 00:01:05 才开始 runtime、00:01:06 才完成订阅，因此存在明确启动就绪空窗；automatic rollback 重启后重复同一路径 | `start_services()` 的 readiness 必须同时等待严格 listener contract；`inspect()` 继续保持同一严格合同，禁止降低最终验收标准 | SOURCE_V2_CLOSED_LIVE_ACCEPTANCE_PENDING |

### 2026-11-03 KF-136 — T1_Core_Updater FAILED_EMERGENCY transaction has no supported closure path after runtime already recovered

| ID | 范围 | 现场现象 | 根因 | 修复方向 | 状态 |
|---|---|---|---|---|---|
| KF-136 | T1_Core_Updater non-terminal transaction recovery | R2 现场已经恢复到 predecessor A，但 transaction 仍为 `FAILED_EMERGENCY / ROLLBACK_FAILED` 且 `recovery_required=true`；进一步复核还发现进程若死在显式 rollback 写入 `ROLLING_BACK` 后，同样会形成恢复死角 | 旧 rollback 入口只接受 COMMITTED/APPLYING，并把 transaction phase 当成主要恢复依据；FAILED_EMERGENCY 与 ROLLING_BACK 都可能成为非终态死角 | V2 显式 rollback/recovery 接受 APPLYING、ROLLING_BACK、FAILED_EMERGENCY；先读取当前 binding/runtime。若 predecessor A 已严格健康，则无服务重启收口为 ROLLED_BACK；若 target B 或应用停机态仍存在，则在 rollback confirmation 下恢复 predecessor；未知 binding/runtime 在任何服务 mutation 前 fail closed；任何非终态都不得 silent commit target | SOURCE_V2_CLOSED_LIVE_RECONCILIATION_PENDING |

### 2026-11-02 KF-106 recurrence live revalidation — CLOSED_PASS

Real-T1 replacement-updater revalidation is now PASS. The package binding, updater status and inspect all passed read-only. The old R1 transaction remains terminal `ROLLED_BACK / ROLLBACK_COMPLETE_PRESTOP`, `recovery_required=false`, and its authorization is consumed/no-replay. Most importantly, `plan --manager-tar` returned `manager_tar_verified=true` and `target_image_prestate=PRESENT_AND_EXACT`, proving that the Manager B image loaded during R1 is portable-identical to the exact tar even though Docker 29/containerd may expose a different local runtime `.Id`. Manager A remains live and Manager/HA/Broker restart counts remain 0. KF-106 recurrence source repair and live portable-identity revalidation are CLOSED_PASS; the remaining work is a separately authorized Manager A→B R2 live apply and post-upgrade acceptance.

### 2026-11-02 KF-106 recurrence closure — T1_Core_Updater portable identity source repair PASS

PR #750 exact head `667299b6053822ce56c2b27adb8c3c61cca12542` repaired the Manager A→B updater path to use the existing portable image identity authority instead of requiring build-side Docker `.Id` to equal the T1 Docker 29/containerd runtime `.Id`. Exact tar SHA256, RootFS diff IDs and normalized config semantics remain mandatory; the verified T1-local runtime image ID is stored in the transaction for post-start verification and explicit rollback. Interrupted APPLYING transactions remain recoverable without the new field. Dedicated tests are 24 PASS; PR CI is 14/14 PASS; merge commit is `c80bd9f1374ca33926cc76acbc2f2e2da1ebb67b`. Replacement updater artifact is run `41465742145`, artifact `13151876743`, digest `sha256:42d8580c0e8e2f04363a49e4166ef4b8de0729fa4f25c05703594a2b9ad04b1c`, pyz SHA256 `69227fdb2d4778f53513ace1d9065848d7e2ad771c8291f52f0375a99a65c592`. Source repair is CLOSED_PASS; live revalidation remains pending. The failed R1 authorization is consumed/no-replay.

### 2026-11-02 KF-134 — new T1 updater/authority workflows omitted from policy and fast-source trigger coverage

| ID | 范围 | 现场现象 | 根因 | 修复方向 | 状态 |
|---|---|---|---|---|---|
| KF-134 | GitHub Actions governance / exact-head CI authority | 新增的 `n3w-t1-core-updater-manager-a-to-b-ci.yml` 与 `n3w-t1-core-stack-current-authority-ci.yml` 最初未进入统一 policy registration，也未被 fast-source self-trigger 路径覆盖；因此普通绿灯可能遗漏这两条新 authority workflow | workflow inventory、policy registration、concurrency/cancel/timeout 与 source-change trigger 集合没有原子更新；latest-head 证明可能 false-PASS | 把两条 workflow 纳入 policy、并发与 timeout 合同，并补齐 fast-source self-trigger；每次 stacked merge 或 docs/source head 变化后只接受新 exact head 的 fresh CI | CLOSED_PASS_SOURCE_GUARD_ACTIVE |

### 2026-11-02 KF-133 — updater confirmation 之后才允许创建状态目录或持锁

| ID | 范围 | 现场现象 | 根因 | 修复方向 | 状态 |
|---|---|---|---|---|---|
| KF-133 | T1_Core_Updater Manager A-to-B operator confirmation | 独立复核发现首版 updater 在用户确认前调用 `StateStore.lock()`，可能提前创建状态目录；虽然未部署产品，但已违反 confirmation-before-mutation 合同 | 状态锁被当作只读准备步骤，但其实现具有文件系统写副作用 | 把确认提示和精确输入验证移动到任何 `StateStore` 创建、目录创建、锁定或 ledger 写入之前；source tests 固定 confirmation 前零 mutation | CLOSED_PASS_PR748 |

### 2026-11-02 KF-132 — post-boot whole-image verify 把 `otadata` 正常变化误判为固件损坏

| ID | 范围 | 现场现象 | 根因 | 修复方向 | 状态 |
|---|---|---|---|---|---|
| KF-132 | ESP32-C6 8MB exact factory erase/write and post-boot verification | 写入阶段内部 hash verify PASS，但首次启动后的 whole-image `verify-flash` FAIL；逐分区只读比较显示仅 `otadata` 变化 12 bytes，immutable region drift=0；第二块独立板复现相同结果 | 首次启动会合法更新 OTA selection metadata；post-boot whole-image byte equality 错把 runtime-owned mutable partition 当成 immutable firmware | 写入阶段内部 hash verify 作为写入 oracle；启动后按 partition 分类，只要求 immutable regions 完全一致；`otadata` 单独记录；禁止据此自动重刷 | CLOSED_PASS_PHYSICAL_REPRODUCED |

### 2026-10-29 KF-131 — first-registration ledger 时间精度不一致导致 E03

| ID | 范围 | 现场现象 | 根因 | 修复方向 | 状态 |
|---|---|---|---|---|---|
| KF-131 | N3-W R10 scan-triggered first registration / 47110 transaction / 47112 identity-bound window | E6 clean baseline 为 attempt_count=0。E7 首次注册返回 E03；新增唯一 attempt 为 `ACTIVE / BOOTSTRAP_ACCEPTED`，pairing window CLOSED，TCP 47112=0。安全日志先给出 `durable_deadline_mismatch`，下一次给出 `active_intent_missing` | `open_first_registration()` 中的 in-memory timestamp 保留微秒，而 durable ledger canonicalize 为毫秒；创建 ACTIVE row 后直接 equality 比较，因此合法值被判 mismatch，随后清理路径留下与 RAM intent 不一致的 ACTIVE 状态 | PR #747 统一 canonical timestamp 比较和 ACTIVE/intent/window 事务边界；补 precision、durable deadline、intent activation 与 cleanup regression tests；禁止把旧 Manager 作为根因，因为现场 byte binding 已证明它含先前 KF-131 repair | SOURCE_REPAIR_CLOSED_PASS_REPOSITORY_SUCCESSOR_READY_LIVE_MANAGER_A_TO_B_PENDING |

Final repair authority is PR #747 head `2bf8ff0a60fa3958cabb44bf8763ebb95fc6b006`, with 15/15 workflows successful and exact Manager artifact id `13122488789`. It merged into PR #705 as `b4536167aac9bede5e2268af854ab45edf7a0042`. The exact first E03 trigger is now proven; the earlier statement that it was unproven is superseded. Repository successor Manager B is ready through the canonical stack manifest, but the real T1 still runs historical Manager A and no live A-to-B mutation occurred.

### 2026-10-24 KF-130 — post-reboot readiness 未等待 Home Assistant MQTT 会话导致 false FAIL

| ID | 范围 | 现场现象 | 根因 | 修复方向 | 状态 |
|---|---|---|---|---|---|
| KF-130 | T1 F5 V2 post-reboot readiness / acceptance | fresh-Armbian exact-release run 已通过 F3/F4、受控重启、SSH epoch 2 和 POST_REBOOT_READINESS，却立即以 `homeassistant_mqtt_socket_missing` 在 POST_REBOOT_ACCEPTANCE 终止；随后两次相隔 15 秒的只读 snapshot 均 PASS，三个容器 restart_count=0，HA 当前认证证据与 1883 established socket 均稳定为 1 | KF-125 readiness 只等待 systemd/unit/certificate/runtime service set，不等待运行期 MQTT session 收敛；HA HTTP/service ready 可早于 MQTT integration 建链，严格 verifier 的一次性 socket 检查因此可能抢跑 | 扩展现有只读 readiness：Manager socket 0=WAIT、1=READY、>1=FAIL；HA socket 0=WAIT、>=1=READY。继续使用 container-local socket authority；严格 verifier、外部探测、90 秒 observation 与 marker 语义不变 | SOURCE_REPAIR_CLOSED_PASS_PENDING_MERGE |

现场失败 run 已冻结且不可 replay；公开绑定使用 `run_id_sha256=e1d2155f11f1c30adfbf97327a51ecdad3e8de47e58f4fd22ed2de64c3a0bc12`。失败现场 `evidence_complete=true`、`reflash_required=true`。后续 snapshot PASS 只能证明 persistent runtime failure 不成立，不能把原 run 改写为 PASS。源码/测试 authority=`d63cba066201df355bf9ceb0fbb330c00dfee24d`，tree=`58feb07d69aea49003f5549c5a184367f6423709`；14/14 workflows SUCCESS，F4 focused tests 167 passed，F5 V2 R3 focused tests 202 passed。独立 closure review 未发现新的 false-PASS 路径，`NEW_SOURCE_BLOCKER_COUNT=0`。Authority: `docs/development/N3W_T1_F5_V2_POST_REBOOT_HA_MQTT_READINESS_RACE_SOURCE_REPAIR_20261024.md`.

### 2026-10-22 KF-122 / KF-124 / KF-125 / KF-126 / KF-127 / KF-128 — fresh exact-release live revalidation closure

~~~text
SOURCE_HEAD=4733c09ab7653bacca6e197e63a583f500b45845
SOURCE_TREE=9ca2927c02e15ae4a0f18c475486e7bbf7206bc9

RUN_ID_RAW_PUBLICATION=false
RUN_ID_SHA256=e56b8a1a086f9ce5b196a5a97a7faff2d645ccf64b4254dd2c3150a1fe91d761
PLAN_SHA256=a11003bfb742612ab5a4f1652950c40a5c2d8fc50b445c30a5cd4326ad1afcba

STANDARD_FRESH_ARMBIAN_QUALIFICATION=PASS
OLD_BOOT_SSH_DOWN=PASS
SSH_EPOCH_2=PASS
POST_REBOOT_READINESS=PASS
POST_REBOOT_ACCEPTANCE=PASS
MARKER_ACCEPTED=PASS

PRODUCTION_RESULT_STATUS=PASS
T1_PRODUCTION_READY=true
REFLASH_REQUIRED=false
TERMINAL_STAGE=COMPLETE

KF_122=CLOSED_PASS_LIVE_REVALIDATED
KF_124=CLOSED_PASS_LIVE_REVALIDATED
KF_125=CLOSED_PASS_LIVE_REVALIDATED
KF_126=CLOSED_PASS_LIVE_REVALIDATED
KF_127=CLOSED_PASS_LIVE_REVALIDATED
KF_128=CLOSED_PASS_LIVE_REVALIDATED
~~~

本轮使用 PR #650 合入后的 fresh exact-main release，并在重新通过 Standard Fresh
Armbian 只读资格检查后创建全新 production run。完整真实 T1-B 路径最终
`marker_state=ACCEPTED`、`device_acceptance=PASS`、`T1_PRODUCTION_READY=true`。

其中 KF-124 的 operator arming、KF-126 的 old-boot SSH-down 边界、KF-125/KF-127 的
readiness 路径以及 KF-122/KF-128 的严格 post-reboot acceptance/runtime evidence
路径都进入了本次成功 full run。对 KF-127 等问题，不宣称本次 boot 一定实际触发了
每一个 synthetic partial-evidence 分支；这些强制边界仍由已复核的 source regression
tests 覆盖。live-revalidation obligation 的关闭依据是 repaired exact-release full run
端到端完成，而不是声称所有负向分支都在现场重现。

历史失败 run 保持 terminal/no-replay，不因本次成功而删除或改写历史证据。

Authority:
`docs/development/N3W_T1_B_F5_V2_REAL_PRODUCTION_ACCEPTANCE_CLOSURE_20261022.md`.

### 2026-10-22 KF-128 — runtime snapshot 把历史 Broker 事件误当当前连接与连续性状态

| ID | 范围 | 问题 | 根因与修复保护 | 状态 |
| --- | --- | --- | --- | --- |
| KF-128 | T1 F4/F5 V2 runtime snapshot / post-reboot acceptance | T1-B 已由完整 F4 post-reboot verifier 证明实际部署与当前运行健康，但独立 `--snapshot` 因 Manager 正确认证连接之后约 124 微秒的一条其他 exact-client Broker 事件而返回 `broker_authenticated_connection_state_invalid`；同时 `broker_events_sha256` 被纳入整份 snapshot exact equality，正常历史日志增长也可触发 `runtime_continuity_changed`。R1 独立复核发现“历史认证 + 新 TCP socket”可 false-PASS；R2 独立复核又确认生产锁定 Mosquitto 2.1.2 的真实断线格式为 `Client <id> [addr:port] disconnected...`，而 R2 regex 仍主要匹配旧格式，因此真实终止事件可能未被识别 | R3 直接绑定 Mosquitto 2.1.2 上游 tag `v2.1.2` / commit `99fa50f30e325609394c324c8ff71cfbbe95d8ab` 的真实生命周期格式：`Client <id> [addr:port] disconnected.` 与 `Client <id> [addr:port] disconnected: <reason>` 都会使当前认证证明失效；后续 exact authenticated CONNECT 才恢复。R2 的 socket-before/log/socket-after 稳定夹取、wrong username fail-closed、Manager 恰好 1 条 8883、Home Assistant 至少 1 条 1883、schema /2 与 90 秒 continuity 投影继续保持 | CLOSED_PASS_LIVE_REVALIDATED |

KF-128 与 KF-127 分离开发、独立复核；两条 source repair 现均已合入 main。整个源码闭环不修改失败 production run、不 replay marker、不访问 T1。R1 review comment `6332619236` 冻结 session-correlation false-PASS；R2 exact head `170dc15b7be0299da046045cbf5fa054d06affa4` 虽 14/14 CI PASS，但独立上游版本复核发现 Mosquitto 2.1.2 真实 disconnect 格式未被 regex 覆盖，因此 R2 不能关闭 blocker。R3 final reviewed code head `07159cd750e7817dd7f6df23f47086a69812ebfe` 已按 exact upstream 2.1.2 格式修补；PR #643 final head `97fc2aa956d8664b960eef06a89e4c9e83f2ff33` 14/14 CI PASS，并以 merge commit `979683e29f7fba336e05467d695b21d6b22e027d` 合入 main；merge tree `f9e1a50ab48ce8e75b3407340f21ab90c2878975` 与 final PR tree 完全一致。KF-128 source closure 完成，后续仅待 fresh exact-main release + separately authorized live revalidation。Authority: `docs/development/N3W_T1_F4_RUNTIME_SNAPSHOT_EVIDENCE_CONTRACT_SOURCE_REPAIR_20261022.md`。

### 2026-10-22 KF-127 — systemd starting 期间 partial unit evidence 被误判为 verify fail

| ID | 范围 | 问题 | 根因与修复保护 | 状态 |
| --- | --- | --- | --- | --- |
| KF-127 | T1 F5 V2 post-reboot readiness | real-T1 run 已跨过 KF-126 reboot boundary，但在 `POST_REBOOT_READINESS` 以 `readiness_unit_evidence_invalid` 终止；冻结取证同时显示 `systemd=starting` | readiness 虽设计了 `systemd=starting -> WAIT`，但旧实现先要求每个 unit 的 `systemctl show` 立即给全四个字段，启动早期 partial evidence 会在 WAIT 分支之前硬失败；同时它把 service-only `ExecMainStatus` 错误强加给 `CERT_TIMER`。修复改为 service/timer 分类型字段合同，并在 starting/initializing 阶段允许正常 partial evidence WAIT；明确 failed/exit-code 仍立即 FAIL；systemd running/degraded 后仍按对应 unit 类型严格校验完整性 | CLOSED_PASS_LIVE_REVALIDATED |

原 PR #642 head `65864bcdea4083281e0b64c940dfc2e894bf4a2d` 已独立 A1-A8 复核 PASS、14/14 CI PASS。KF-128/PR #643 与 PR #644 状态收口进入 main 后，PR #642 以无 force merge/rebind commit `693bdfe98f16dbb55796203b30f443d02e2025e5` 对齐新 main；fresh source review 仍为 0 blocker，fresh exact-head CI 14/14 PASS。PR #642 随后以 merge commit `116e247af33af3e0e97e1e3696fdc5e59e925249` 合入 main，merge tree `c126faf04028914c0eb5c1d8015651f826c0f5dc` 与 reviewed/rebound head tree 完全一致。KF-127 source closure 完成，失败 run 继续 terminal/no-replay；后续仅待 fresh exact-main release + local validation + separately authorized live revalidation。Authority: `docs/development/N3W_T1_F5_V2_READINESS_PARTIAL_UNIT_EVIDENCE_SOURCE_REPAIR_20261022.md`。

### 2026-10-21 KF-126 — F5 V2 重启旧 boot 的 SSH 尾部被误判为新 boot 就绪

| ID | 范围 | 问题 | 根因与修复保护 | 状态 |
| --- | --- | --- | --- | --- |
| KF-126 | T1 F5 V2 reboot / SSH epoch boundary | fresh exact-main real-T1 production 在 planned reboot 后进入 `POST_REBOOT_READINESS`，冻结错误码为 `reboot_not_observed`；取证同时显示 systemd 仍处于 `stopping`。这证明 executor 在旧 boot 尚未彻底退出时，已经把 TCP/22 可连误当成“重启后 SSH 已恢复” | `systemctl reboot` 后不能只等旧 ControlMaster 断开。修复要求在进入 `REBOOT_PENDING` 前同时满足旧 ControlMaster 已断和 TCP/22 连续两次不可达；TCP down 可先出现，但一旦 TCP 恢复就清零历史 down 证据，只有当前仍成立的 down streak 才能与 ControlMaster disconnect 组合，之后才允许进入 post-reboot TCP/22 up wait、SSH epoch #2、readiness。target-side `reboot_not_observed` 硬保护保持不变；不增加第三 SSH epoch、第二次 production approval 或固定盲等 | CLOSED_PASS_LIVE_REVALIDATED |

现场失败 run 不公开原始 RUN_ID；公开绑定为 `run_id_sha256=67fc973c09c1d7335197c64291454ff636643e4507dc3e177484b6c8b77a2569`。Final result 为 `terminal_stage=POST_REBOOT_READINESS`、`marker_state=STARTED`、`device_acceptance=FAIL`、`reflash_required=true`；冻结取证 `unavailable_count=0`，四类 probe 全部 OBSERVED，systemd 为 `stopping`。失败 run 永不 replay；T1-B 仍是 `REFLASH_REQUIRED`，但 reflash 延后到 source repair review/merge、新 exact release、本地验证之后。Independent exact-head review closed A1-A10 PASS with zero open source blockers; final exact-head CI is 12/12 PASS, including F5 V2 source CI and public repository safety. PR #641 remains draft/mergeable and unmerged. Authority: `docs/development/N3W_T1_F5_V2_POST_REBOOT_SSH_BOOT_EPOCH_RACE_SOURCE_REPAIR_20261021.md`; review evidence: PR #641 comment `6320440653`。

### 2026-10-21 KF-125 — F5 V2 重启后 SSH 就绪早于产品就绪导致 false FAIL

| ID | 范围 | 问题 | 根因与修复保护 | 状态 |
| --- | --- | --- | --- | --- |
| KF-125 | T1 F5 V2 post-reboot readiness | real-T1 run `15212aa9...` 在 controlled reboot 与 SSH epoch #2 均 PASS 后立即进入最终验收；此时 systemd/产品服务仍在正常启动，严格 verifier 可在现有 90 秒稳定观察开始之前先 fail-fast，导致 STARTED run 被终止为 reflash-required | TCP/22/SSH readiness 不是 product readiness。增加独立、只读、bounded 的 `POST_REBOOT_READINESS`：300 s 上限、2 s poll；正常 starting/activating 只 WAIT，required-unit 明确失败/绑定漂移/异常服务集立即 FAIL；READY 后仍完整执行原 target verifier、外部探测和原有 90 秒连续观察。错误码链路只允许仓库定义或显式脱敏后的错误码，禁止 raw stderr/未知 token 进入 frozen evidence | CLOSED_PASS_LIVE_REVALIDATED |

现场证据：SSH active 后 broker/services activation 分别晚约 4.50 s / 8.63 s；post-reboot acceptance 开始后 broker/manager/Home Assistant 容器分别晚约 7.79 s / 12.04 s / 12.05 s 才启动。稍后只读检查为 systemd running、无 failed unit、无 pending job、三个容器 restart_count 均为 0，因此 persistent runtime failure 无证据支持。失败 run 永不 replay，不做 target-local fix-forward；failed T1 仍须在新的 exact release 完成本地验证后再 reflash。Final repaired source `a904244a6ab27d728092f90d145f0e9547a9c5a9` / tree `dd7e1e3a6ee1401bcede7c03bddde10fb4954854` passed independent A1-A10 review with zero new blockers. PR #637 final head `593026795e8b186830b86e8a75d465359c0a1c66` passed 14/14 workflows and merged as `4ee659211b68138d0780a13a9eea32a347a2e71c`; merge tree `733d7225ced9c0d2a8cae0864e67dba3d27b98fa` equals the final PR head tree. A7 sanitizes `command_failed` before code preservation and rejects repository-unknown syntactically-safe tokens at target/executor/frozen-evidence boundaries. Source repair is now in main, but KF-125 remains live-revalidation-pending until a fresh exact-main release completes a separately authorized real-T1 run. No T1/board access, target mutation, reflash or production execution occurred in merge/alignment. Authority: N3W_T1_F5_V2_POST_REBOOT_READINESS_RACE_SOURCE_REPAIR_DESIGN_20261021.md and N3W_T1_F5_V2_PR637_POSTMERGE_STATE_ALIGNMENT_20261021.md; independent closure evidence: PR #637 comments `6314936221` and `6314967249`.

### 2026-10-21 KF-124 — F5 V2 长耗时生产缺少 reboot 前 operator arming

| ID | 范围 | 问题 | 根因与修复保护 | 状态 |
| --- | --- | --- | --- | --- |
| KF-124 | T1 F5 V2 production operator presence | real-T1 run 在 HOST_BASELINE/F3/F4 长时间无反馈后进入 planned reboot；管理员当时已离开屏幕，重启后的第二 SSH epoch 密码提示无人输入，180 秒后 timeout。run 已越过 STARTED，因此被正确终止为 reflash-required | 长耗时阶段与 post-reboot 人工认证之间缺少明确 operator-presence 边界。修复增加机器可读阶段进度；reboot-control staging/install/verify 可无人值守完成，但在一次性 reboot claim/reboot 前增加无超时、run-bound 的 operator arming；错误 arming 文本继续等待；arming 不是第二次 production approval；planned reboot 后明确输出 SSH_EPOCH_2 PASSWORD_REQUIRED。失败 run 不 replay，failed target 仍须 reflash 后新 run | CLOSED_PASS_LIVE_REVALIDATED |

现场失败 run：`c715fdee2bbd55c4ed7e3d8d0dd2e1cd2d147651e5ba8390ab4e696dc9a43519`。失败后使用同一 SSHTransport 的独立只读诊断 PASS，host key 和 root password authentication 均正常，因此不把该 run 归因于 persistent target SSH defect。Authority: `N3W_T1_F5_V2_OPERATOR_PRESENCE_AND_PROGRESS_SOURCE_REPAIR_20261021.md`。

PR #634 merged as `1b881ff052ebdace68a901fe41e96cee3b33e98d`; merge tree equals reviewed head tree `2dc95ef325aec6f2aec9a25b9b36cca7d89c9a2a`. Source guard is now in main. KF-124 stays live-revalidation-pending until a fresh exact-main release completes the repaired arming boundary and post-reboot acceptance on a reflashed T1.

### 2026-10-20 KF-122 — F5 V2 重启后验收可能扰动生产 MQTT 连接

| ID | 范围 | 问题 | 根因与修复保护 | 状态 |
| --- | --- | --- | --- | --- |
| KF-122 | T1 F5 V2 post-reboot acceptance | Mac 正向探测在 TLS/认证成功后可用同 ClientID 接管生产连接；旧 CA 错配又可能使流程更早失败；首尾 restart count 不能证明稳定 | Broker CA 与 system CA 分离；移除生产密码导出/生产身份登录，保留严格随机非生产负向探测；目标只读认证组合证据、连接/事件指纹、90 秒连续采样及 fail-closed 覆盖检查；acceptance `/2` 分离证据语义。本地 source tests PASS；`c3381796` 隔离 Broker CI 3/3 PASS，F5/F4/control package/public safety PASS；两条重型打包 CI 待完成，实机未执行 | CLOSED_PASS_LIVE_REVALIDATED |

不宣称已在真实 T1 发生接管，也不把缺日志直接判为产品故障。不能通过改 Clean Start/Session Expiry、换 listener、事后等待或只看容器重启数掩盖问题。修复范围与证据：`N3W_T1_F5_V2_NONDISRUPTIVE_POST_REBOOT_ACCEPTANCE_SOURCE_REPAIR_20261020.md`。只有新精确发布包后续实机验收才可支持关闭 live 部分。

### 2026-10-17 F4 repository integration post-merge alignment

~~~text
PR608_MERGED=true
PR608_MERGE_COMMIT=f62752b32dff991f3de1490b85b33533237d1b59
F4_PRODUCT_IN_MAIN=true
KF_121_DURABLE_LEDGER_BLOCKER=CLOSED_PASS
NEW_FAILURE_OPENED_BY_MERGE=false
ALIGNMENT_SCOPE=DOCS_ONLY
~~~

No new known failure was opened by the clean F4 merge. KF-121 remains closed. Repository-integration closure is
considered final when the corresponding post-merge alignment payload is reachable from main.

Authority: `docs/development/N3W_T1_F4_POSTMERGE_STATE_ALIGNMENT_20261017.md`.

### 2026-10-17 KF-121 durable reboot ledger final closure

~~~text
LIVE_REBOOT_ACCEPTANCE=PASS
POST_REBOOT_ACCEPTANCE=PASS
DURABLE_REBOOT_CLAIM_STAGE=REBOOT_ACCEPTED
ACCEPTED_CLAIM_SHA256=48bb962b2d979f0e6f80a36bfc4f33aff6eca77e1b3a655f5773a9c4ebb879e9
PRE_ACCEPTANCE_CLAIM_SHA256=61429105bc05f135f3d0b8be338d74899b2466cb65fa896be4254d37a54c5028
ACCEPTANCE_REPORT_SHA256=ecb7bca66f27a9372b23ed928407de7a2e9d6ec957fcc5a0c1e0245dce40fecf
TERMINAL_VERIFY=PASS
REBOOT_AUTHORIZATION=CONSUMED_NO_REPLAY
F4_TRANSACTION_UNCHANGED=true
INSTALLED_CONTROL_UNCHANGED=true
BOARD_ACCESS=false
~~~

The previously open KF-121 target-local durable-ledger blocker is closed. The exact reviewed finalizer persisted the
accepted terminal state and the independent read-only terminal verifier confirmed the accepted claim, prior pending
hash chain, acceptance report, finalizer identity and consumed/no-replay authorization state.

Status: CLOSED_PASS_DURABLE_REBOOT_ACCEPTED.

Authority: `docs/development/N3W_T1_F4_REBOOT_ACCEPTANCE_DURABLE_CLOSURE_LEDGER_FINALIZATION_LIVE_AND_TERMINAL_VERIFY_CLOSURE_20261017.md`.

### 2026-10-16 KF-121 post-reboot binding focused source review closure

~~~text
SOURCE_REVIEW_RESULT=CLOSED_PASS
SOURCE_REVIEW_HEAD=19bd98386c4828c0768f2f3936429db8c7a59adf
SOURCE_REVIEW_CI=PASS:13/13
POSTREBOOT_BINDING_SOURCE_BLOCKER=NONE_OPEN
NEW_KF_ROOT_CAUSE_PROVEN=false
REAL_T1_DURABLE_REBOOT_CLAIM=REBOOT_PENDING
FINALIZER_EXECUTED_ON_REAL_T1=false
T1_MUTATION=false
~~~

Focused review confirmed the repaired split: post-reboot finalization/terminal verification use immutable installed
material binding, while pre-reboot callers retain the stronger runtime/timer/snapshot checks. The finalizer is
self-bound to an exact staged package, performs one atomic terminal ledger replacement only after fresh acceptance,
and preserves the consumed/no-replay reboot authority plus the pending-claim hash chain. Certificate-status evidence
is carried through the fresh reboot report and its canonical hash.

Status: SOURCE_REVIEW_CLOSED_PASS; the source blocker is closed, but target-local durable finalization is a later,
separately authorized gate and has not run.

Authority: `docs/development/N3W_T1_F4_REBOOT_ACCEPTANCE_DURABLE_CLOSURE_POSTREBOOT_BINDING_SOURCE_REVIEW_CLOSURE_20261016.md`.

### 2026-10-16 KF-121 sync audit corrected terminal-verifier binding and fixtures

~~~text
PRE_REPAIR_GITHUB_SYNC=PARTIAL
CI_217=FAIL:133_PASS_2_FAIL
TERMINAL_VERIFY_PRE_REBOOT_HELPER_REUSE=FOUND_AND_REPAIRED
TEST_FIXTURE_FAILURES=REPAIRED
PRODUCTION_ROOT_OWNERSHIP_CHECK_WEAKENED=false
T1_MUTATION=false
~~~

Fresh source review during the synchronization audit corrected the earlier "fixture-only" classification. The
accepted-state verifier still reached the pre-reboot helper, so source repair was required in addition to fixture
repair. The terminal verifier now uses exact immutable installed-control binding only; the dedicated reboot verifier
remains the live post-reboot acceptance authority. Tests explicitly guard against reintroducing the pre-reboot helper.

Status: SOURCE_AND_FIXTURE_REPAIR_CI_PENDING.

Authority: `docs/development/N3W_T1_F4_REBOOT_ACCEPTANCE_DURABLE_CLOSURE_POSTREBOOT_BINDING_SYNC_AND_FIXTURE_REPAIR_20261016.md`.

### 2026-10-16 KF-121 post-reboot binding CI test-fixture repair

~~~text
CI_215=FAIL
FAILURE_CLASS=TEST_FIXTURE
PRODUCT_SOURCE_DEFECT_PROVEN=false
PRODUCTION_SOURCE_CHANGED=false
TEST_FIX=COMMITTED_CI_PENDING
T1_MUTATION=false
~~~

The failed focused tests did not establish a new product-source defect. They used stale mocks for the helper renamed
by the post-reboot binding repair and attempted to run production root-owned-record metadata checks on non-root CI
temporary files. The test seam has been corrected without weakening production ownership checks.

Authority: `docs/development/N3W_T1_F4_REBOOT_ACCEPTANCE_DURABLE_CLOSURE_POSTREBOOT_BINDING_CI_TEST_FIX_20261016.md`.

### 2026-10-16 KF-121 post-reboot binding repair implemented

~~~text
A3_PRE_REBOOT_HELPER_REUSE=REPAIRED
IMMUTABLE_BINDING_SPLIT=true
POSTREBOOT_TIMER_ACTIVE_ALLOWED=true
POSTREBOOT_RUNTIME_STARTED_AT_CHANGE_ALLOWED=true
PRE_REBOOT_PROTECTIONS_PRESERVED=true
T1_MUTATION=false
~~~

The durable-closure finalizer no longer applies pre-reboot runtime invariants to an already rebooted device. Exact
installed material and frozen transaction hashes remain fail-closed, while post-reboot liveness/identity acceptance
continues to come from the dedicated read-only reboot verifier.

Status: SOURCE_REPAIR_IMPLEMENTED_CI_PENDING.

Authority: `docs/development/N3W_T1_F4_REBOOT_ACCEPTANCE_DURABLE_CLOSURE_POSTREBOOT_BINDING_SOURCE_REPAIR_PROGRESS_20261016.md`.

### 2026-10-16 KF-121 durable-closure finalizer executor-binding repair

~~~text
FIRST_REPAIR_CI=PASS:13/13
FOCUSED_REVIEW=FOUND_A2_EXECUTOR_DEPLOYMENT_BINDING_BLOCKER
A2=REPAIRED_SOURCE_CI_PENDING
FINALIZER_EXECUTION=EXACT_STAGED_ARTIFACT_SELF_BOUND
INSTALLED_CONTROL_REPLACEMENT_REQUIRED=false
T1_MUTATION=false
~~~

The first ledger-finalization implementation was logically correct but not safely deployable: it treated the new
finalizer source as if it were already installed on the T1. The corrected design keeps the installed control exact
and unchanged, and requires the new finalizer to prove its own exact staged-artifact identity before it may mutate
only the reboot ledger.

Status: SOURCE_REVIEW_REPAIR_CI_PENDING.

Authority: `docs/development/N3W_T1_F4_REBOOT_ACCEPTANCE_DURABLE_CLOSURE_SOURCE_REVIEW_REPAIR_20261016.md`.

### 2026-10-16 KF-121 durable reboot-acceptance closure source repair implemented

~~~text
SOURCE_REPAIR=IMPLEMENTED_CI_PENDING
LIVE_REBOOT_ACCEPTANCE_REMAINS=PASS
REBOOT_VERIFIER_READ_ONLY=true
FINALIZE_REBOOT_ACCEPTANCE_ADDED=true
VERIFY_REBOOT_ACCEPTED_ADDED=true
PENDING_CLAIM_HASH_CHAIN_PRESERVED=true
AUTHORIZATION_REPLAY_ALLOWED=false
T1_MUTATION=false
~~~

The open durable-closure blocker now has a source implementation. The repair separates immutable product material
from mutable device transaction state: no installed-product/F4-transaction hash is rewritten merely to close the
reboot ledger. Instead the exact pending record is hash-bound, acceptance is re-proven through the existing read-only
verifier, and a repository-owned atomic transition persists the terminal accepted state with a chained reference to
the prior pending claim.

Status: SOURCE_REPAIR_IMPLEMENTED_CI_PENDING. Do not execute the new finalizer on the real T1 until exact-head CI,
focused review and an exact repaired artifact/preauthorization gate pass.

Authority: `docs/development/N3W_T1_F4_REBOOT_ACCEPTANCE_DURABLE_CLOSURE_SOURCE_REPAIR_PROGRESS_20261016.md`.

### 2026-10-16 KF-121 reboot acceptance durable-closure blocker

~~~text
LIVE_REBOOT_ACCEPTANCE=PASS:REBOOT_ACCEPTED
DURABLE_REBOOT_CLAIM_STAGE=REBOOT_PENDING
DURABLE_REBOOT_ACCEPTANCE_PASSED=false
READONLY_VERIFIER_PERSISTS_ACCEPTANCE=false
FINALIZE_REBOOT_ACCEPTANCE_COMMAND_PRESENT=false
PR605_MERGE_READY=false
~~~

The live reboot itself is not failed or reopened. The blocker is that successful post-reboot acceptance has no
target-local terminal state transition. The consumed authorization record remains durably pending even though the
read-only verifier proved acceptance. The source-preparation contract required a read-only verifier plus closure of
the reboot transaction; external GitHub evidence alone does not satisfy the target-local terminal-state half of that
contract.

Guard: do not replay the consumed reboot authorization, delete or hand-edit the reboot claim, or treat
`REBOOT_PENDING` as equivalent to a durable accepted terminal state. Repair source first with a fail-closed
repository-owned finalization path and independent terminal-state verification.

Status: LIVE_REBOOT_ACCEPTED_SOURCE_DURABLE_CLOSURE_OPEN_BLOCKER.

Authority: `docs/development/N3W_T1_F4_REBOOT_SUCCESSOR_FINAL_CLOSURE_AND_PR605_PREMERGE_REVIEW_20261016.md`.

### 2026-10-16 KF-121 reboot successor live acceptance closure

~~~text
REBOOT_SUCCESSOR_LIVE=CLOSED_PASS
POST_REBOOT_ACCEPTANCE=REBOOT_ACCEPTED
BOOT_ID_CHANGED=true
F4_TRANSACTION_UNCHANGED=true
PROVISION_RESUME_VERIFIED=true
BROKER_SERVICES_PERSISTENCE_VERIFIED=true
CERTIFICATE_TIMER_RUNTIME_VERIFIED=true
CERTIFICATE_IDENTITY_UNCHANGED=true
MANAGER_RUNTIME_STABILITY_VERIFIED=true
HOMEASSISTANT_MQTT_INTEGRATION_NOT_DUPLICATED=true
MANAGER_BUSINESS_STATE_FRESH=true
REBOOT_AUTHORIZATION=CONSUMED_NO_REPLAY
BOARD_ACCESS=false
~~~

The KF-121 reboot-successor boundary is now live-revalidated on the real T1. The authorized reboot was proven by a
new boot identity, and the complete post-reboot persistence/runtime acceptance contract passed. The earlier
CONTROL_APPLYING guard defect and its recovery path are both closed for this bounded F4 sequence.

The post-reboot verifier is read-only, so the durable reboot authorization record remains `REBOOT_PENDING`; the
separate acceptance output is the evidence that closes this one-shot acceptance. Never replay the consumed reboot
authorization.

Status: CLOSED_PASS_LIVE_REVALIDATED_FIRST_REBOOT_ACCEPTED.

Authority: `docs/development/N3W_T1_F4_REBOOT_SUCCESSOR_LIVE_AND_POSTREBOOT_ACCEPTANCE_CLOSURE_20261016.md`.

### 2026-10-16 KF-121 CONTROL_APPLYING recovery live closure

~~~text
CONTROL_APPLYING_RECOVERY_LIVE=CLOSED_PASS
POSTEXECUTION_READONLY=CLOSED_PASS
INSTALL_CLAIM_STAGE=CONTROL_READY
RECOVERY_CLAIM_STAGE=RECOVERY_VERIFIED
RECOVERY_AUTHORIZATION=CONSUMED_NO_REPLAY
REBOOT_CLAIM_PRESENT=false
REBOOT_EXECUTED=false
BOARD_ACCESS=false
~~~

The KF-121 CONTROL_APPLYING continuation path is now source-reviewed, exact-artifact bound, live-revalidated and
independently verified after execution. The repaired control material is exact, the original failed install claim is
durably linked to the recovery record, and all F4 runtime/certificate/boot identities stayed unchanged.

Status: GUARDED_RECOVERY_CLOSED_PASS_REBOOT_SUCCESSOR_PENDING. The prior CONTROL_APPLYING recovery blocker is closed;
the broader F4 reboot successor still requires its own explicit one-shot reboot authorization and post-reboot
acceptance.

Authority: `docs/development/N3W_T1_F4_REBOOT_SUCCESSOR_CONTROL_APPLYING_RECOVERY_POSTEXECUTION_READONLY_CLOSURE_20261016.md`.

### 2026-10-16 KF-121 CONTROL_APPLYING recovery artifact/preauth closure

~~~text
RECOVERY_SOURCE_REPAIR=CLOSED_PASS
RECOVERY_EXACT_ARTIFACT=PASS
READONLY_PREAUTH=PASS
REAL_T1_INSTALL_CLAIM=CONTROL_APPLYING
ORIGINAL_INSTALL_AUTHORIZATION=CONSUMED_NO_REPLAY
RECOVERY_CLAIM_PRESENT=false
REBOOT_CLAIM_PRESENT=false
LIVE_RECOVERY_EXECUTED=false
~~~

The KF-121 recovery path now has both a reviewed source implementation and an exact recovery artifact. Fresh
read-only evidence proves that the real T1 still matches the frozen postclaim baseline and is eligible to request a
separate live recovery authorization. This is not live recovery acceptance: the proposed recovery authorization
remains ungranted/unclaimed/unconsumed, and the real claim remains `CONTROL_APPLYING`.

Status: GUARDED_SOURCE_AND_PREAUTH_CLOSED_PASS_LIVE_RECOVERY_PENDING.

Authority: `docs/development/N3W_T1_F4_REBOOT_SUCCESSOR_CONTROL_APPLYING_RECOVERY_ARTIFACT_AND_READONLY_PREAUTH_CLOSURE_20261016.md`.

### 2026-10-16 KF-121 CONTROL_APPLYING recovery source closure

~~~text
SOURCE_REPAIR_RESULT=CLOSED_PASS
PR=605
SOURCE_REVIEW_HEAD=da64d1cdfbe7e198abc1d536014769f56471d0cb
GITHUB_CI=PASS:13/13
ORIGINAL_INSTALL_AUTHORIZATION_REPLAY_ALLOWED=false
RECOVERY_APPLYING_DURABILITY_READBACK=PASS
CONTROL_READY_AFTER_FULL_VERIFICATION_ONLY=true
REAL_T1_RECOVERY_EXECUTED=false
~~~

The original KF-121 guard-schema root cause is now source-guarded by a dedicated, exact-package,
fail-closed `CONTROL_APPLYING` recovery path. The recovery contract binds the historical install
claim and installed bytes, the repaired package, F4 transaction, runtime identity, certificate
identity, certificate status and boot identity. A fresh recovery authorization must be durably
claimed and consumed before any later live replacement; `RECOVERY_APPLYING` must be read back
before the first target replacement, and `CONTROL_READY` may be persisted only after full
verification and durable `RECOVERY_VERIFIED`.

Status: GUARDED_SOURCE_CLOSED_PASS_LIVE_RECOVERY_PENDING. This does not mean the real T1 has been
recovered. The last proven T1 claim remains `CONTROL_APPLYING`, and live recovery requires a new
artifact/read-only preauthorization stage followed by a separately authorized live gate.

Authority: `docs/development/N3W_T1_F4_REBOOT_SUCCESSOR_CONTROL_APPLYING_RECOVERY_SOURCE_REPAIR_CLOSURE_20261016.md`.

### 2026-10-16 KF-121 reboot successor control install postclaim guard failure

~~~text
INSTALL_CLAIM_STAGE=CONTROL_APPLYING
CONTROL_REPAIR_AUTHORIZATION_CONSUMED=true
CONTROL_REPAIR_AUTHORIZATION_REPLAY_ALLOWED=false
ORIGINAL_SUCCESSOR_FILES_INSTALLED=true
SUCCESSOR_DROPIN_LOADED=true
BROKEN_RUNTIME_GUARD_REPRODUCED=true
REBOOT_AUTHORIZATION_CLAIMED=false
REBOOT_EXECUTED=false
~~~

The successor runtime guard required `runtime.get("board_access") is False`, but the frozen F4
`_runtime_activity()` contract has no `board_access` member. The healthy runtime was therefore rejected after the
one-shot install authorization had been consumed and all control files were installed. Never replay that
authorization, rerun the original installer, manually replace targets, trigger certificate lifecycle, or reboot.
PR #605 guards the schema mismatch, but the installed authority cannot resume `CONTROL_APPLYING`; recovery requires
a dedicated exact-package continuation contract, regression tests, a fresh independent recovery authorization and
post-write verification before `CONTROL_READY` may be persisted. Status: SOURCE_RECOVERY_GUARDED; live recovery remains pending. Authority:
`docs/development/N3W_T1_F4_REBOOT_SUCCESSOR_CONTROL_INSTALL_POSTCLAIM_FAILURE_FORENSIC_20261016.md`.

### 2026-10-16 KF-121 reboot authority gap

~~~text
PRE_REBOOT_READY=true
REBOOT_SOURCE_OWNER_PRESENT=false
REBOOT_AUTHORIZATION_DURABLE_CLAIM_PRESENT=false
CERTIFICATE_STATUS_RUNTIME_EVOLUTION_GUARD_READY=false
RAW_SYSTEMCTL_REBOOT_FORBIDDEN=true
LIVE_REBOOT_AUTHORIZATION_READY=false
~~~

Guard: do not reboot the fresh F4 T1 from an ad-hoc shell. The reboot gate must first gain repository-owned one-shot authorization claim/consumption and post-reboot recovery verification. Also do not accept the current certificate eligibility hash rule as production-complete: lifecycle status legitimately changes on each scheduled check, so repeated lifecycle execution must remain authorized without accepting arbitrary status tamper. The consumed activation/runtime/persistence/certificate authorizations must not be reused.

### 2026-10-16 KF-121 pre-reboot readiness postexecution closure

~~~text
PRE_REBOOT_READY_POSTEXECUTION_READONLY=CLOSED_PASS
POST_STAGE=PERSISTENCE_ENABLED
PRE_REBOOT_READY=true
CERTIFICATE_PHASE_ELIGIBILITY=PASS
TRANSACTION_UNCHANGED=true
RUNTIME_ACCEPTANCE_REPORT_UNCHANGED=true
CERTIFICATE_STATUS_UNCHANGED=true
RUNTIME_IDENTITY_UNCHANGED=true
CERTIFICATE_IDENTITY_UNCHANGED=true
~~~

Guard: PRE_REBOOT_READY is now independently verified, but it does not authorize reboot. Reboot must be a separate explicit one-shot live gate. After reboot, acceptance must prove persisted Broker, Services and certificate lifecycle behavior before any further board or production work.

### 2026-10-16 KF-121 certificate timer enablement successor closure

~~~text
CERTIFICATE_TIMER_ENABLEMENT_SUCCESSOR=CLOSED_PASS
POST_STAGE=PERSISTENCE_ENABLED
CERTIFICATE_TIMER_ENABLED=true
CERTIFICATE_TIMER_ACTIVE_BEFORE_REBOOT=false
CERTIFICATE_SERVICE_ACTIVE=false
PRE_REBOOT_READY=true
RUNTIME_IDENTITY_UNCHANGED=true
CERTIFICATE_IDENTITY_UNCHANGED=true
~~~

Guard: the certificate-timer authorization is consumed and must never be replayed. PRE_REBOOT_READY does not authorize reboot. Reboot remains a separate explicit live gate and must independently prove the full persisted recovery contract after boot. Board access also remains out of scope.

### 2026-10-16 KF-121 certificate first audit postexecution closure

~~~text
CERTIFICATE_FIRST_AUDIT_POSTEXECUTION_READONLY=CLOSED_PASS
POST_STAGE=PERSISTENCE_ENABLED
TRANSACTION_UNCHANGED=true
RUNTIME_ACCEPTANCE_REPORT_UNCHANGED=true
CERTIFICATE_STATUS_UNCHANGED=true
RUNTIME_IDENTITY_UNCHANGED=true
CERTIFICATE_IDENTITY_UNCHANGED=true
CERTIFICATE_TIMER_ENABLED=false
PRE_REBOOT_READY=false
~~~

Guard: the first certificate audit is durably closed, but certificate timer enablement remains a separate one-shot live gate. Do not replay the consumed audit authorization. Timer enablement must not start the timer before reboot, mutate certificate material, restart the runtime, reboot, or access boards.

### 2026-10-16 KF-121 certificate first audit successor closure

~~~text
CERTIFICATE_FIRST_AUDIT_SUCCESSOR=CLOSED_PASS
POST_STAGE=PERSISTENCE_ENABLED
CERTIFICATE_FIRST_AUDIT_PASSED=true
CERTIFICATE_SERVER_STATE=HEALTHY
CERTIFICATE_CA_STATE=HEALTHY
CERTIFICATE_SYSTEM_CA_STATE=HEALTHY
CERTIFICATE_IDENTITY_UNCHANGED=true
CERTIFICATE_TIMER_ENABLED=false
PRE_REBOOT_READY=false
~~~

Guard: the certificate-audit authorization is consumed and must never be replayed. A successful first audit does not authorize certificate timer enablement, reboot, or board work. The timer remains a separate later gate.

### 2026-10-16 KF-121 persistence postexecution closure

~~~text
PERSISTENCE_POSTEXECUTION_READONLY=CLOSED_PASS
POST_STAGE=PERSISTENCE_ENABLED
TRANSACTION_UNCHANGED=true
RUNTIME_ACCEPTANCE_REPORT_UNCHANGED=true
CERTIFICATE_STATUS_ROOT_EMPTY=true
CERTIFICATE_TIMER_ENABLED=false
~~~

Guard: persistence is durably closed at PERSISTENCE_ENABLED. The first certificate audit remains a separate later live gate. It may write only the bounded lifecycle status/lock authority; it must not replace certificate/key material, enable the certificate timer, reboot, or access boards.

### 2026-10-16 KF-121 persistence enablement successor closure

~~~text
PERSISTENCE_ENABLEMENT_SUCCESSOR=CLOSED_PASS
POST_STAGE=PERSISTENCE_ENABLED
BROKER_SERVICES_PERSISTENCE_ENABLED=true
CERTIFICATE_TIMER_ENABLED=false
RUNTIME_ACCEPTANCE_PASSED=true
~~~

Guard: the persistence authorization is consumed and must never be replayed. Broker/Services persistence is now enabled, but certificate audit/timer, reboot, and board work remain separate later gates. Do not use the historical combined activation helper that would enable the certificate timer in the same operation.

### 2026-10-16 KF-121 successor runtime acceptance postexecution closure

~~~text
SUCCESSOR_RUNTIME_ACCEPTANCE_POSTEXECUTION_READONLY=CLOSED_PASS
POST_STAGE=RUNTIME_ACCEPTED
TRANSACTION_UNCHANGED=true
RUNTIME_ACCEPTANCE_REPORT_UNCHANGED=true
RUNTIME_ACCEPTANCE_PASSED=true
PERSISTENCE_ENABLED=false
CERTIFICATE_TIMER_ENABLED=false
~~~

Guard: runtime acceptance is durably closed at RUNTIME_ACCEPTED. Do not replay either consumed runtime-acceptance authorization. The next route may enable Broker/Services persistence only after a new explicit one-shot authorization; it must not enable the certificate timer, reboot, or touch boards.

### 2026-10-16 KF-121 successor runtime acceptance live closure

~~~text
SUCCESSOR_RUNTIME_ACCEPTANCE=CLOSED_PASS
POST_STAGE=RUNTIME_ACCEPTED
RUNTIME_ACCEPTANCE_AUTHORIZATION_CONSUMED=true
RUNTIME_ACCEPTANCE_AUTHORIZATION_REPLAY_ALLOWED=false
RUNTIME_ACCEPTANCE_PASSED=true
MANAGER_AUTHENTICATED_CONNECTION=true
HOMEASSISTANT_AUTHENTICATED_CONNECTION=true
HOMEASSISTANT_HTTP_READY=true
PERSISTENCE_ENABLED=false
CERTIFICATE_TIMER_ENABLED=false
~~~

Guard: the successor runtime-acceptance authorization is consumed and must never be replayed. Runtime acceptance now passes, but this does not authorize persistence, certificate lifecycle, reboot, or board work. Those remain separate later gates.

### 2026-10-16 KF-121 successor activation postexecution closure

~~~text
SUCCESSOR_ACTIVATION_POSTEXECUTION_READONLY=CLOSED_PASS
POST_STAGE=RUNTIME_STARTED
TRANSACTION_UNCHANGED=true
RUNNING_SERVICES=[broker,homeassistant,manager]
RUNTIME_ACCEPTANCE_REQUIRED=true
RUNTIME_ACCEPTANCE_PASSED=false
PERSISTENCE_ENABLED=false
CERTIFICATE_TIMER_ENABLED=false
~~~

Guard: the successor activation authorization is consumed and must never be replayed. The activation read-only closure does not count as runtime acceptance. Do not advance to persistence, certificate lifecycle, reboot, or board work before the later runtime-acceptance route is explicitly opened and passes.

### 2026-10-16 KF-121 successor activation live revalidation

~~~text
SUCCESSOR_ACTIVATION_LIVE=CLOSED_PASS
POST_STAGE=RUNTIME_STARTED
ACTIVATION_AUTHORIZATION_CONSUMED=true
ACTIVATION_AUTHORIZATION_REPLAY_ALLOWED=false
BROKER_READY=true
RUNNING_SERVICES=[broker,homeassistant,manager]
RUNTIME_ACCEPTANCE_REQUIRED=true
RUNTIME_ACCEPTANCE_PASSED=false
PERSISTENCE_ENABLED=false
CERTIFICATE_TIMER_ENABLED=false
~~~

KF-121's successor activation leg is now live-revalidated. This does not close the later runtime-acceptance leg. Regression guard: never replay the consumed successor activation authorization, do not treat the activation-only listener observation as full runtime acceptance, and do not enter runtime acceptance, persistence, certificate timer, or reboot without their required later gate/authorization.

### 2026-10-16 KF-121 PREPARED authorization-history null blocker closure

~~~text
NULL_HISTORY_BLOCKER=CLOSED_PASS
POSTEXECUTION_READONLY_RESULT=PASS
SUCCESSOR_ACTIVATION_PATH_READABLE=true
PROSPECTIVE_SUCCESSOR_ACTIVATION_AUTHORIZATION_COLLISION=false
~~~

The real T1 now carries a valid empty runtime-acceptance authorization history and the normal activation eligibility path reads the repaired PREPARED transaction successfully.

Regression guard: do not replay the consumed history-repair authorization. Successor activation must use a new distinct one-shot authorization, and successor runtime acceptance remains a later separate gate.

### 2026-10-16 KF-121 PREPARED null-history repair result

~~~text
KF-121_POST_RECOVERY_HISTORY_BLOCKER=REPAIRED_PENDING_POSTEXECUTION_READONLY_CLOSURE
NULL_HISTORY_REPAIR_EXECUTION=PASS
RUNTIME_ACCEPTANCE_AUTHORIZATION_HISTORY=[]
REPAIR_AUTHORIZATION_CONSUMED=true
SUCCESSOR_ACTIVATION_EXECUTED=false
SUCCESSOR_RUNTIME_ACCEPTANCE_EXECUTED=false
~~~

Regression guard: the consumed null-history repair authorization must never be replayed. Keep successor activation and successor runtime acceptance as distinct later one-shot gates.

### 2026-10-16 KF-121 PREPARED null-history staging closure

~~~text
KF-121_POST_RECOVERY_HISTORY_BLOCKER=OPEN_PENDING_LIVE_REPAIR
EXACT_HISTORY_REPAIR_ARTIFACT_STAGING=PASS
REPAIR_COMMAND_EXECUTED=false
REPAIR_AUTHORIZATION_GRANTED=false
~~~

Regression guard: exact staging is not the repair. Do not manually edit the transaction, do not reuse any prior F4 authorization, and do not execute the staged repair launcher until a new explicit one-shot repair authorization is granted. The live repair must remain at PREPARED and must not start the product runtime.

### 2026-10-16 KF-121 PREPARED null-history repair source closure

~~~text
KF-121_POST_RECOVERY_HISTORY_BLOCKER=OPEN_PENDING_LIVE_REPAIR
SOURCE_REPAIR=PASS
SOURCE_HEAD=72b796671e25c30f0d154788e2a4374f030eb7d1
SOURCE_CI=13_OF_13_PASS
EXACT_ARTIFACT_BOUND=true
ALLOWED_PACKAGE_DELTA=LAUNCHER_ONLY
LIVE_REPAIR_EXECUTED=false
~~~

Regression guard: do not use the superseded candidate artifact, do not weaken generic malformed-history rejection,
and do not manually edit the transaction. The live repair must use the exact successor package, a distinct one-shot
repair authorization, normalize only the known null history field, and remain at PREPARED.

## 2026-10-15 — KF-116 F3 public-only candidate-root creation guard

```text
KF-116_STATUS=CLOSED_PASS_LIVE_REVALIDATED
DOMAIN=PHYSICAL_HARNESS
LIVE_RESULT=STOP_PARTIAL
FAILED_STAGE=public_runtime
FAILURE_CODE=adapter_failure
R3_AUTHORIZATION_CLAIMED=true
R3_AUTHORIZATION_CONSUMED=true
R3_AUTHORIZATION_REPLAY_PERMITTED=false
CLEANUP_RESULT=PASS
REMOTE_PAYLOAD_PRESERVED=true

ROOT_CAUSE=PUBLIC_ONLY_ORCHESTRATION_REQUIRES_FRESH_NONEXISTENT_CANDIDATE_ROOT_BUT_LIVE_STAGE_PUBLIC_RUNTIME_CALLS_CANDIDATE_ROOT_STAGE_MKDIR_WITHOUT_CREATING_PARENT
TEST_GAP=FAKE_ORCHESTRATION_ADAPTERS_PLUS_NO_LIVE_ADAPTER_PUBLIC_RUNTIME_NONEXISTENT_ROOT_TEST
REPAIRED_SOURCE_HEAD=6ac82ae0872b05644e59470ffef7307dad14d359
REPAIRED_SOURCE_CI=15_SUCCESS_0_FAILURE_0_PENDING
R4_EXACT_ARTIFACT_ID=11942497052
R4_EXACT_ARTIFACT_DIGEST=sha256:1a8813b788fc4d597acfaafee417daa4bf6fc4bd3ea547d22dd1d689c462c4af
R4_PREAUTH_RESULT=CLOSED_PASS
R4_LEDGER_PRESENT=true
R4_AUTHORIZATION_GRANTED=true
R4_AUTHORIZATION_CLAIMED=true
R4_AUTHORIZATION_CONSUMED=true
R4_AUTHORIZATION_REPLAY_PERMITTED=false
R4_LIVE_REVALIDATION=PASS:PUBLIC_PRODUCT_STAGED_AND_HOST_WRAPPER_PASS
R4_REMOTE_PAYLOAD_REMOVED=true
R4_PRODUCTION_SERVICE_START=false
R4_BOARD_ACCESS=false
NEXT_ONE_GATE=NONE:R4_CLOSURE_STOP
```

Guard: the public-only staging path must atomically create its exact fresh candidate root before creating the
`stage` child, while rejecting a pre-existing or symlink candidate root. The existing `reuse_stage=True`
path must continue to require an already-valid stage created by the instance path. Add a real live-adapter
regression test for a non-existent public-only candidate root and a negative existing/symlink-root case.

R3 is permanently consumed and must not be replayed. R4 completed the repaired live path successfully and its
one-shot authorization is now also permanently consumed/no-replay. Future explicit provisioning or F4 work
requires a separate gate and must not reuse R4.

Authorities:
- `docs/development/N3W_T1_F3_R3_PUBLIC_RUNTIME_CANDIDATE_ROOT_FAILURE_20261015.md`
- `docs/development/N3W_T1_F3_PUBLIC_RUNTIME_CANDIDATE_ROOT_R4_SOURCE_REPAIR_CLOSURE_20261015.md`
- `docs/development/N3W_T1_F3_R4_LIVE_APPLY_CLOSURE_20261015.md`.

## 2026-10-14 — KF-115 F3 image-tar atomic publish guard

```text
KF-115_STATUS=CLOSED_PASS_LIVE_REVALIDATED
DOMAIN=PHYSICAL_HARNESS
LIVE_RESULT=STOP_PARTIAL
FAILED_STAGE=load_images
FAILURE_CODE=image_tar_binding_invalid
R2_AUTHORIZATION_CLAIMED=true
R2_AUTHORIZATION_CONSUMED=true
R2_AUTHORIZATION_REPLAY_PERMITTED=false

ROOT_CAUSE=SCP_WROTE_IMAGE_TAR_DIRECTLY_TO_FINAL_INCOMING_PATH_WHILE_REMOTE_INSTALLER_USED_FINAL_PATH_EXISTENCE_AS_TRANSFER_COMPLETE_SIGNAL
REPAIR=TRANSFER_TO_SIBLING_TEMP_PART_VERIFY_SIZE_AND_SHA256_THEN_ATOMIC_RENAME_TO_FINAL_PATH
REPAIRED_SOURCE_HEAD=4887a76ef61d176b38e3656a9b04f7e0f13bce2f
REPAIRED_SOURCE_CI=15_SUCCESS_0_FAILURE_0_PENDING
R3_EXACT_ARTIFACT_ID=11908830316
R3_EXACT_ARTIFACT_DIGEST=sha256:d10432c4c6caa8e7ce50ce4cf672ac966e3a190e3f0ddbd79866a1f26a878263
R3_LIVE_REVALIDATION=PASS:ALL_THREE_IMAGES_REQUESTED_LOADED_AND_STAGED_TARS_DELETED
R3_PREAUTH_CAPACITY=PASS_AFTER_CONTROLLED_R2_PRESERVED_PAYLOAD_CLEANUP
R3_PREAUTH_LOCAL_EXECUTION_BINDING=PASS
```

Guard: the host transport must never expose the final `incoming/*.tar` pathname while bytes are still being
written. Transfer to a separate sibling temp path, verify exact size and SHA-256 there, require same-filesystem
atomic publication, and only then rename to the final image path. Do not replace this with sleeps or weaken the
remote installer binding check. Any claimed authorization remains consumed/no-replay after failure.

Authority:
`docs/development/N3W_T1_F3_IMAGE_TAR_ATOMIC_PUBLISH_R3_SOURCE_REPAIR_20261014.md`.

## 2026-10-14 — KF-114 F3 claim-marker payload inventory guard

```text
KF-114_STATUS=CLOSED_PASS_LIVE_REVALIDATED
DOMAIN=PHYSICAL_HARNESS
FIRST_LIVE_RESULT=STOP_PARTIAL
FIRST_LIVE_REASON=payload_file_set_invalid
OLD_AUTHORIZATION_CLAIMED=true
OLD_AUTHORIZATION_CONSUMED=true
OLD_AUTHORIZATION_REPLAY_PERMITTED=false

ROOT_CAUSE=POST_CLAIM_EXECUTE_APPLY_RELOADED_STRICT_PAYLOAD_INVENTORY_AND_TREATED_ITS_OWN_ROOT_LEVEL_.authorization-claimed_MARKER_AS_UNEXPECTED_PAYLOAD_FILE

REPAIRED_SOURCE_HEAD=2615cfa07205cc12c82159bf087d36a7f930c2bb
REPAIRED_SOURCE_CI=14_SUCCESS_0_FAILURE_0_PENDING
REPAIRED_EXACT_ARTIFACT_ID=11897938768
REPAIRED_EXACT_ARTIFACT_DIGEST=sha256:381bd702ac89ec91aa59661e6058569027870e8ab3324f3fa7f8e214edd4262a
R2_READONLY_PREFLIGHT=PASS
R2_LIVE_REVALIDATION=PASS:CLAIM_MARKER_PATH_ADVANCED_TO_IMAGE_REQUESTED
```

Guard: split claim -> apply must allow only the exact root-level `.authorization-claimed` control marker to
exist outside the immutable payload manifest file set after durable claim. Every other unexpected payload file
remains a hard failure. The marker is not trusted merely because it is excluded from payload inventory:
`_authorization_record_matches()` must still bind the marker, durable ledger, source head and exact payload
manifest SHA. A claimed authorization is consumed even when apply fails and must never be replayed. The
original F3 authorization is permanently consumed; the R2 successor authorization remains ungranted until a
fresh explicit live decision.

Authority:
`docs/development/N3W_T1_F3_CLAIM_MARKER_PAYLOAD_SET_FAILURE_R2_SOURCE_REPAIR_20261014.md`.

## 2026-10-14 — KF-113 per-device fresh-route active-path guard after F0

```text
F0_RESULT=CLOSED_PASS_SOURCE_DESIGN
GOLDEN_MASTER_SOURCE_RETAINED_AS_HISTORY=true
GOLDEN_MASTER_SOURCE_ALLOWED_IN_ACTIVE_FRESH_PAYLOAD=false
SEALED_IMAGE_CLONE_READBACK_ALLOWED_IN_FRESH_PROVISION_PRECHECK=false
ALL_THREE_IMAGE_TARS_MATERIALIZED_TOGETHER=false
F3_ENABLE_PRODUCTION_ACTIVATION_UNITS=false
MIN_POST_PEAK_FREE_BYTES_POLICY=KEEP_EXISTING_5_GIB
```

Guard: ADR-0010 does not make retired Golden Master/Seal/clone source illegal to retain, but that
source must not remain in the active per-device fresh artifact, import/call path or provisioning
precondition. F3 must finish with Broker/Manager/Home Assistant stopped and must not enable their
activation units. The 5 GiB capacity reserve remains unchanged until a separate evidence-backed
decision changes it. F1 must use exact one-image-at-a-time delivery with fail-closed per-image
capacity checks and an externally inspectable capacity sidecar.

## 2026-10-14 — KF-113 Golden Master clone route retired by product decision

```text
GOLDEN_MASTER_BUILD_FOR_CLONING=RETIRED_BY_PRODUCT_DECISION
R2C_TARGET_ARMBIAN_SEAL_ADAPTER=RETIRED_BY_PRODUCT_DECISION
R2C_TARGET_ARMBIAN_READONLY_EVIDENCE=RETIRED_BY_PRODUCT_DECISION
R2C_PROBE_EXECUTOR=RETIRED_BY_PRODUCT_DECISION
FINAL_SEAL=RETIRED_BY_PRODUCT_DECISION
DISK_IMAGE_CAPTURE=RETIRED_BY_PRODUCT_DECISION
CLONE_WRITE_AND_BOOT_GATES=RETIRED_BY_PRODUCT_DECISION
R2C_PROBE_EXECUTOR_SOURCE_DISPOSITION=ARCHIVED_DIAGNOSTIC_REFERENCE
HISTORICAL_EVIDENCE=RETAIN
REENTRY_REQUIRES_NEW_PRODUCT_OWNER_DECISION=true
```

Guard: do not continue R2C, Seal, disk capture or clone acceptance merely because their source
exists or historical handoffs name them as next gates. Current authority is ADR-0010. All
historical one-shot authorization remains consumed/non-replayable. Per-device fresh Armbian
does not waive product identity, secret, TLS, ACL, rollback or acceptance requirements.

The historical R8 transport capacity failure is active input again, not a reason to lower the
5 GiB reserve without evidence. Select and test a lower-peak exact image-delivery contract before
live deployment.

## 2026-10-13 — KF-113 R2A/R2B source closure guard

```text
R2A_SOURCE_REPAIR=CLOSED_SOURCE
R2B_HOST_INDEPENDENT_SOURCE_REPAIR=CLOSED_SOURCE
R2C_TARGET_ARMBIAN_SEAL_ADAPTER=NOT_ENTERED
OS_IDENTITY_SEMANTICS_PROVEN=false
CONTROLLED_CLONE_BOOT_EVIDENCE_REQUIRED=true
DISK_CAPTURE_READY=false
```

Guard: R2A/R2B source closure must never be promoted to target-Armbian Seal correctness,
disk-capture readiness or clone uniqueness. Those claims require R2C/R4 evidence.

## 2026-10-13 — KF-113 pre/post Seal immutable-release continuity guard

POST_SEAL_SOURCE_HEAD_CONTINUITY_REQUIRED=true
POST_SEAL_RELEASE_MANIFEST_SHA256_CONTINUITY_REQUIRED=true
POST_SEAL_IMAGE_LOCK_SHA256_CONTINUITY_REQUIRED=true
PUBLIC_AUDIT_SHA256_CONTINUITY_REQUIRED=false:SEAL_AUTH_LEDGER_CAN_CHANGE_AFTER_CLAIM
SEAL_RECORD_WRITE_ON_RELEASE_DRIFT=false

Guard: identity neutralization may change only target OS-identity state allowed by R2C. It must not silently move Seal to another source/release/image-lock.

## 2026-10-13 — KF-113 Seal record/source-order guard

```text
SEAL_RECORD_SOURCE_HEAD_REQUIRED=true
SEAL_PUBLIC_SOURCE_HEAD_FORMAT=40_HEX
FINAL_SEAL_AUDIT_ORDER=INSTANCE_ABSENCE_THEN_PUBLIC_BINDING_THEN_QUIESCENCE_THEN_OS_IDENTITY
R2C_TARGET_IDENTITY_ADAPTER=NOT_ENTERED
```

Guard: a Seal record that does not bind the exact source HEAD is incomplete provenance.
After identity neutralization, the final reusable audit must prove instance/no-secret
absence before public-release binding and capture quiescence.

## 2026-10-13 — KF-113 R2A/R2B exact-release and CI-process guards

```text
EXTERNAL_RELEASE_MANIFEST_SHA_REQUIRED=true
RELEASE_SCHEMA_EXTRA_FIELDS_REJECTED=true
RELEASE_BOARD_ACCESS_MUST_BE_FALSE=true
PUBLIC_EXTERNAL_MODE_POLICY=guard_binary_0755,guard_unit_0644
CI_POLL_MAX=3
CI_PENDING_DIRECT_LINKS_REQUIRED=true
CI_ALL_GREEN_CONTINUE_REQUIRED_REVIEW=true
SAME_GATE_LOW_RISK_REPAIR_CONTINUE=true
R2C_TARGET_IDENTITY_ADAPTER=NOT_ENTERED
```

Guard: Seal must not call a self-declared release manifest “exact” without an external
expected SHA-256 from the Build result. Green CI must flow directly into the required
focused review, but same-gate automation must stop before any scope expansion or live
mutation.

## 2026-10-13 — KF-113 R2A/R2B final closure blocker repair guard

```text
KF-113_R2A_R2B_FINAL_CLOSURE_BLOCKERS=REPAIRED_SOURCE_CI_PENDING
A1_ROOT_SYMLINK_FAIL_CLOSED=REPAIRED_SOURCE
A2_POSITIVE_PRODUCT_NAMESPACE_AND_FORBIDDEN_INVENTORY=REPAIRED_SOURCE
A3_GOLDEN_MASTER_AUTH_LEDGER=CLASSIFIED_NONSECRET_NO_REPLAY_PROVENANCE
A4_FAULT_INJECTION_GAPS=REPAIRED_SOURCE

R2C_TARGET_IDENTITY_ADAPTER=NOT_ENTERED
OS_IDENTITY_SEMANTICS_PROVEN=false
CONTROLLED_CLONE_BOOT_EVIDENCE_REQUIRED=true
```

Guard: a green CI result alone must not promote R2A/R2B to closure. Final source closure
still requires exact-head CI plus focused review. The retained Golden Master
authorization ledger is allowed only when it contains the exact release-bound BUILD
record and, later, at most the matching SEAL record; any unknown entry fails closed.
Real machine-id/SSH/NetworkManager/journal/random-seed mutation remains forbidden until
the separately authorized R2C target-Armbian evidence gate closes.

Authority: `docs/development/N3W_T1_GOLDEN_MASTER_R2A_R2B_FINAL_CLOSURE_BLOCKERS_SOURCE_REPAIR_20261013.md`.

## 2026-10-13 — KF-113 target-Armbian live evidence captured / clone-uniqueness guard remains

```text
KF-113_TARGET_ARMBIAN_CURRENT_HOST_EVIDENCE=CLOSED_PASS
EXECUTION_SOURCE_HEAD=9155855a71f4750ebf7a7b22d9b4e000627e2f98
TARGET_ARMBIAN=26.05.0
TARGET_BOARD=S912-Phicomm-T1

MACHINE_ID_CURRENT_STATE=POPULATED_SYNCHRONIZED
SSH_HOST_KEYS_CURRENT_STATE=POPULATED
NETWORKMANAGER_PROFILE_COUNT_IN_ETC_SYSTEM_CONNECTIONS=0

SYSTEMD_SSH_FIRSTBOOT_KEYGEN_MECHANISM=PRESENT
SYSTEMD_MACHINE_ID_COMMIT_MECHANISM=PRESENT_MOUNTPOINT_GATED
ARMBIAN_FIRSTRUN_MECHANISM=PRESENT_BODY_NOT_CAPTURED

OS_IDENTITY_SEMANTICS_PROVEN=false
CONTROLLED_CLONE_BOOT_EVIDENCE_REQUIRED=true
KF-113_CLONE_UNIQUENESS_GUARD=ACTIVE
```

Guard: exact target evidence now proves the current host state and the presence of relevant first-boot mechanisms, but not clone-time uniqueness. Do not capture a final Golden Master with populated machine-id or populated SSH host keys. Do not treat generic Linux behavior, `armbian-firstrun`, or an empty `/etc/NetworkManager/system-connections` directory as proof that clones will receive unique OS/network identity. R2 Seal source design must define an explicit identity-neutral final state and fail closed on unknown identity-bearing network state; R4 must prove uniqueness on controlled clone boots before factory acceptance.

## 2026-10-13 — KF-113 P2B read-only evidence executor closure

```text
EXECUTION_SOURCE_HEAD=9155855a71f4750ebf7a7b22d9b4e000627e2f98
CI=26/26 PASS
A1_REMOTE_PYTHON_BYTECODE_WRITE=CLOSED
A2_EXACT_EXECUTOR_SOURCE_AUTHORITY=CLOSED
A3_TRANSPORT_FAILURE_CLASSIFICATION=CLOSED
A4_PRIVATE_EVIDENCE_AUTHORITY=CLOSED
P2B_READONLY_EVIDENCE_EXECUTOR_SOURCE=CLOSED_PASS
```

Guard: T1 evidence execution must use the exact reviewed source head, explicit read-only authorization, streamed no-copy probe transport, private local evidence, and fail-closed transport classification. This closure does not authorize writable OS-identity repair.

## 2026-10-13 — KF-113 P2B target-Armbian evidence boundary

```text
KF-113_P2B_PROBE_SOURCE=CLOSED_PASS
SOURCE=a43c5750a8051946a9f08e3b3b2af3c5d7b9de69
CI=26/26 PASS
OS_IDENTITY_SEMANTICS_PROVEN=false
REAL_OS_IDENTITY_MUTATION_ADAPTER_FROZEN=false
TARGET_ARMBIAN_READONLY_EVIDENCE_REQUIRED=true
```

Guard: never implement clone-time machine-id/SSH/NetworkManager mutation from generic Linux assumptions. Freeze the writable adapter only from exact target-Armbian evidence.

## 2026-10-13 — KF-113 P2A boot/activation policy closure

```text
KF-113_P2A_STATUS=CLOSED_PASS
SOURCE=a971067d8b11677253c930d8975960de58473a58
CI=25/25 PASS
BOOT_STARTS_NEW_PROVISIONING=false
FACTORY_ACCEPTANCE_GATE=SOURCE_POLICY_CLOSED
FACTORY_MARKER_TOCTOU=CLOSED
PRODUCTION_SERVICE_START=false
P2B_REMAINS_OPEN=true
```

P2A does not close the target-Armbian OS-host identity, deployable host CLI, clone-evidence, golden install, factory-marker creation, or production activation-owner work.

> **KF-113 P1 INDEPENDENT SOURCE REVIEW CLOSED_PASS / SINGLE-INITIALIZER CLOSED（2026-10-13）**：exact review head `e464c103c9c5cbc2aa2d57d9e853d9e85e73596d` closes the previously discovered concurrency blocker. A persistent private lock inode plus `flock(LOCK_EX|LOCK_NB)` now serializes both explicit start and existing-transaction resume for the entire transaction engine; a competing initializer fails before adapter mutation, failed execution releases the kernel lock without losing the durable transaction, and unsafe lock metadata/symlink paths fail closed. This prevents two stale transaction copies from independently advancing and later regressing durable stage state. P1 authority split, UNPROVISIONED no-auto-start, completed current-host binding and explicit CLI confirmation remain correct. Exact-head workflows: 25 completed / 25 SUCCESS / 0 failure. A1/A2/A3/A4=CLOSED_SOURCE; P1 blocker count=0; source-only P2 may proceed. Existing production activation units/dispatcher are still not approved as the UNPROVISIONED golden-image boot chain. Authority=`docs/development/N3W_T1_EXPLICIT_DEVICE_PROVISIONING_SINGLE_INITIALIZER_REPAIR_INDEPENDENT_SOURCE_REVIEW_20261013.md`.

> **KF-113 P1 SOURCE IMPLEMENTED / CI PASS / REVIEW PENDING（2026-10-13）**：exact P1 source `e906d3d836fefe2bc2cafc0ff7877232974b5211` splits read-only inspect, explicit start, existing-transaction resume and DEVICE_READY verify authorities. UNPROVISIONED legacy wrapper now fails with `explicit_provisioning_start_required`; completed verify rechecks current live host binding; start requires exact operator confirmation and clone-readback evidence; resume cannot create a transaction. Final required CI all PASS. An intermediate H0/H1 failure at `46e70ffc...` was Ruff SIM102 before tests and was repaired by logic-equivalent style cleanup; it is not a product failure. Status remains `IMPLEMENTED_PENDING_INDEPENDENT_SOURCE_REVIEW`: do not mark A4 CLOSED or enter P2 until the independent review of exact P1 source completes. Existing activation units/NetworkManager dispatcher remain untouched and are still forbidden as an UNPROVISIONED golden-image auto-start chain pending P2. Authority=`docs/development/N3W_T1_EXPLICIT_DEVICE_PROVISIONING_COMMAND_AUTHORITY_SPLIT_SOURCE_REPAIR_P1_PROGRESS_ALIGNMENT_20261013.md`。

> **KF-113 EXPLICIT PROVISIONING SOURCE DESIGN — P1 READY（2026-10-13）**：read-only exact-source review confirms current R1 `run_device_firstboot()` still conflates new-transaction creation, resume and complete fast-path. Correct successor contract is four-way authority: read-only inspect, explicit start (唯一可创建新 transaction), resume (existing INITIALIZING only), verify DEVICE_READY (current live host binding required). Current `greenhouse-init` remains low-level system identity CLI and must not become the product-wide provisioning authority. Existing broker/services activation units, NetworkManager dispatcher and persistence installer can auto-enter production activation when installed/enabled, so they must not be used unchanged as the UNPROVISIONED golden-image boot chain; preserve existing runtime semantics until a separate P2 activation package. status=SOURCE_REPAIR_DESIGN_PASS_P1_READY; source/live/T1 mutation=false. Authority=`docs/development/N3W_T1_EXPLICIT_DEVICE_PROVISIONING_COMMAND_AND_BOOT_DECOUPLING_SOURCE_REPAIR_DESIGN_20261013.md`。

> **KF-113 ARCHITECTURE_REFINED — EXPLICIT PROVISIONING REQUIRED（2026-10-13）**：R1 focused review 后的 completed-host-binding blocker 保留，但上游触发模型已修订：普通 boot 不再有资格开始全新产品初始化；新的唯一正常入口是显式 provisioning command。UNPROVISIONED boot 只允许受限 audit，不能生成 SYSTEM_ID/CA/credential/DynSec/业务状态；INITIALIZING 才允许 reboot auto-resume；DEVICE_READY boot 必须 verify current live host identity 并禁止重新 provision。Provisioning completion 不自动激活生产服务，FACTORY_ACCEPTED 后才具备 activation 资格。该设计避免母盘/clone 因普通开机误触发产品实例化，但不替代目标 Armbian 的 OS first-boot identity evidence；FINAL_SEAL 后当前仍要求 shutdown→offline capture。status=EXPLICIT_PROVISIONING_DESIGN_FROZEN_SOURCE_PENDING；source/live/T1 mutation=false。Authority=`docs/development/N3W_T1_EXPLICIT_DEVICE_PROVISIONING_COMMAND_AND_BOOT_DECOUPLING_DESIGN_FREEZE_20261013.md`。

> **KF-113 R1 FOCUSED_CLOSURE_REVIEW — ONE BLOCKER REMAINS（2026-10-13）**：A1 legacy commit compatibility, A2 firstboot authority owner/mode validation, and A3 secure atomic record writes are CLOSED. A4 is PARTIAL: active/resumed transaction candidate/host/SYSTEM_ID binding is fail-closed, but completed-state fast-path accepts mutually consistent `transaction.json` and `FIRSTBOOT_COMPLETE.json` before proving the current host identity still matches the persisted host binding. An initialized disk moved to another host can therefore be accepted as already complete by this contract. This does not invalidate the sealed-master production route, but it leaves the durable transaction host-binding contract incomplete. status=R1_ONE_FOCUSED_BLOCKER_REMAINS; NEW_R1_BLOCKER_COUNT=1; R2=HOLD. Authority=`docs/development/N3W_T1_GOLDEN_MASTER_FIRSTBOOT_SOURCE_DECOMPOSITION_REPAIR_R1_REVIEW_BLOCKERS_FOCUSED_CLOSURE_REVIEW_20261013.md`.

> **KF-113 R1 REVIEW_BLOCKERS_REPAIR_IMPLEMENTED / CI_PENDING（2026-10-12）**：independent R1 review found four focused blockers: A1 legacy commit no longer preflighted all final targets before first rename; A2 firstboot durable authority trusted mode without owner binding; A3 atomic transaction temp path lacked exclusive/nofollow creation; A4 candidate/host/complete SYSTEM_ID-hash binding was incomplete. Exact source head `3dbd9723063e1f5f14605b1bcf13bee4c54c84ab` repairs all four at source level and adds regressions. Legacy R8 `fresh_installer.py`, staging-host transport, F5 and _08 semantics remain unchanged. Real machine-id/SSH adapter, Seal and clone/factory acceptance remain later blockers. status=R1_REVIEW_BLOCKERS_REPAIRED_SOURCE_CI_PENDING; no T1/R3/board/live mutation. Authority=`docs/development/N3W_T1_GOLDEN_MASTER_FIRSTBOOT_SOURCE_DECOMPOSITION_REPAIR_R1_REVIEW_BLOCKERS_REPAIR_PROGRESS_20261012.md`.

> **KF-113 R1 SOURCE_REPAIR_IMPLEMENTED / FOCUSED_CI_PASS（2026-10-12）**：R1 head `90275626...` separates public master assets from per-device instance assets in staging, commit/cleanup ownership and stopped postcheck, while keeping legacy `fresh_installer.py`, staging-host transport, _08 and F5 contracts unchanged. Pure `golden_master_installer` and durable `device_firstboot` contracts were added; firstboot release/host/SYSTEM_ID binding and marker-last completion are fail-closed, but real Armbian OS-identity mutation is intentionally not implemented. Exact-head H0/H1, greenhouse-manager, deployment-gate and public-safety workflows PASS; fresh deployable source-contract step PASS; extended ARM64/artifact workflows pending. SB1–SB3=CLOSED_SOURCE; SB4=PARTIAL_CONTRACT_IMPLEMENTED; SB5 Seal, SB6 OS identity adapter, SB7 factory/clone harness remain OPEN. status=R1_IMPLEMENTED_FOCUSED_CI_PASS_EXTENDED_CI_PENDING; no T1/R3/board/live mutation and _08 NOT_GRANTED. Authority=`docs/development/N3W_T1_GOLDEN_MASTER_FIRSTBOOT_SOURCE_DECOMPOSITION_REPAIR_R1_PROGRESS_20261012.md`.

> **KF-113 SOURCE_DECOMPOSITION_DESIGN_CLOSED / R1_PENDING（2026-10-12）**：ADR-0009 architecture blockers are closed at design level. Exact source review at `5ed613...` confirmed implementation seams: SB1 mixed public/instance `stage_runtime`; SB2 mixed final commit/cleanup ownership; SB3 mixed master/instance stopped-postcheck; SB4 no durable product firstboot transaction; SB5 no Seal implementation; SB6 no clone OS-identity adapter; SB7 no factory/cross-clone uniqueness harness. Existing `system_init`, fresh state, Broker materials/DynSec and ADR-0004 restore components remain reuse authorities. Repair is deliberately staged: R1 closes SB1–SB3 and adds SB4 pure contract skeleton while preserving legacy R8 orchestration/report semantics; R2 master-build/Seal; R3 OS-identity + per-device firstboot; R4 factory/clone harness. No source/T1/live mutation occurred in the design gate. status=SOURCE_DECOMPOSITION_DESIGN_CLOSED_R1_PENDING; authority=`docs/development/N3W_T1_GOLDEN_MASTER_FIRSTBOOT_SOURCE_DECOMPOSITION_AND_REPAIR_DESIGN_20261012.md`.

> **KF-113 OPEN_SOURCE_DESIGN — R8 single-host fresh bootstrap lacked golden-master / Seal / per-device-firstboot lifecycle separation（2026-10-12）**：independent architecture review confirmed the formal project route is common/golden image + per-device initialization (V0.7/V0.5 H0/H1, ADR-0004, approved S1 plan). Current R8 is valid as a bounded single-host fresh installer but cannot be treated as a clonable master because it combines public software load with generation of SYSTEM_ID/MANAGER_ID, CA/TLS private keys, MQTT service credentials and DynSec, while clone OS identity/SSH-host-key lifecycle is outside its contract. ADR-0009 now closes AB1–AB5 at DESIGN level: build/Seal/capture/firstboot/factory/onboarding boundaries, clone-vs-restore semantics, power-loss transaction requirements and capacity-contract split are frozen. Product/source implementation and A/B clone live acceptance remain open. `STREAMING_SOURCE_REPAIR_NOW=HOLD`; R3 untouched; _08 NOT_GRANTED. DOMAIN=INFRASTRUCTURE; status=OPEN_SOURCE_DESIGN; authority=`docs/adr/0009-t1-golden-master-firstboot-production-lifecycle.md`.

> **KF-112 RECLASSIFIED / HOLD — R8 fresh-install staging capacity is not the normal clone-production capacity contract（2026-10-12）**：exact R8 current transport still fails its own admission on the observed T1, and the streaming model reduces but does not eliminate that single-host install-space deficit under the historical fixed 5 GiB reserve. ADR-0009 splits `MASTER_BUILD_WORKSPACE_REQUIREMENT`, `PRODUCT_RUNTIME_MIN_FREE_REQUIREMENT`, and `UPGRADE_ROLLBACK_WORKSPACE_REQUIREMENT`. Therefore streaming is no longer the immediate production source-repair gate; implement it only if the controlled master-build environment remains space-blocked after the new lifecycle design. Do not lower 5 GiB merely to force PASS; do not claim it as product runtime minimum. Original capacity evidence remains valid for R8 single-host fresh install.

> **KF-112 OPEN_DESIGN — fresh bootstrap capacity gate blocked by full image-tar materialization + fixed reserve（2026-10-12）**：fresh minimal-host T1 has 9,229,160,448 free bytes on the single ext4 filesystem; exact R8 artifact/manifest integrity PASS, but current transport model requires 12,671,384,447 bytes because it fully expands the 2,535,561,761-byte payload, counts containerd content+snapshot growth and additionally requires a fixed 5 GiB post-peak reserve. Current design does not prove 5 GiB is a measured hardware minimum. Remediation design keeps the reserve unchanged first, removes duplicate `/var/tmp` image-tar materialization by streaming exact image members from the verified compressed archive into Docker after the one-shot claim, and adds dynamic per-image capacity rechecks. R3 retained evidence is not deleted in this gate. DOMAIN=INFRASTRUCTURE; status=OPEN_DESIGN; authority=docs/development/N3W_T1_FRESH_BOOTSTRAP_R8_STORAGE_CAPACITY_REMEDIATION_DESIGN_20261012.md.

> **2026-10-12 KF-111 R8 F5 independent source closure**：F5=CLOSED; direct external containerd config-root and non-empty imports generated-probe execution regressions PASS, imports rejection occurs before image-store root/capacity authority resolution, payload transfer and one-shot claim. DOWNSTREAM_SOURCE_BLOCKER=NO; exact tested head 5ed613673ec1ead29a1153d0e3916bdd3539a3fb CI 25/25 PASS. Replacement artifact #11746610745 uploaded/downloaded integrity-bound by CI. KF-111 R8 F5 source status=CLOSED_SOURCE_PENDING_FRESH_T1_LIVE_REVALIDATION; not a live acceptance. _03 consumed/no-replay; _04/_05/_06/_07 superseded-ungranted; _08 NOT_GRANTED; retained R3 payload preserved, no T1 access or production mutation.

> **2026-10-12 KF-111 R8 update**：Astra R3 found the remaining F5 false-PASS path: external containerd primary TOML could contain non-empty imports overriding root, while the host capacity probe treated only the primary file as effective authority. Source repair at 0957958c535d67c29cec411df98829d00e7a9028 now rejects non-empty imports before payload transfer/authorization claim. Generated-probe execution tests cover direct root resolution and imports rejection; after two test-fixture-only corrections, exact head 5ed613673ec1ead29a1153d0e3916bdd3539a3fb is 25/25 CI PASS. D1/A8 remain CLOSED. KF-111 status=SOURCE_REPAIR_CI_GREEN_PENDING_FINAL_INDEPENDENT_REVIEW; no T1/live/board mutation and _08 remains NOT_GRANTED.

> **2026-10-12 KF-111 Astra R2 update**：R2 closure review closed prior F1/F2/F3/F4/F6 but found F5 storage-authority blocker and D1 postcheck state-owner mismatch. Repair head 41d05b99... removes DockerRootDir/containerd guessing, distinguishes classic/external/embedded containerd, binds external Docker↔containerd socket authority and effective containerd root, and fail-closes when unresolved. stopped_postcheck now audits Manager/N3W state as runtime UID/GID 999 via direct child mounts while root-only identity/DynSec/credential checks remain isolated. A8 timeout fallback coverage was added. Status remains OPEN_SOURCE_REPAIR_CI_PENDING; _07 NOT_GRANTED.

> **2026-10-12 KF-111 Astra expansion**：independent review identified six blockers before the next one-shot apply: incomplete cross-store config/artifact binding; DynSec anonymous log-volume leakage; staged mutation of the credential bundle; payload-local-only authorization claim; Docker-28-only capacity model; and generic postclaim failure reporting. Product source 3e88e41a... contains repairs for all six, plus an integrity-preserving repository-owned artifact download fallback. Status remains OPEN_SOURCE_REPAIR_CI_PENDING until exact CI, replacement artifact binding, read-only T1 preflight and a new independent review close the findings. _04 is superseded without grant; _05 remains NOT_GRANTED.

> **KF-111 OPEN_SOURCE_REPAIR_CI_PENDING — fresh bootstrap Docker 28→29 cross-image-store runtime ID representation regression（2026-10-12）**：R3 exact artifact 在真实 T1 通过 outer ZIP SHA、outer file-set、payload/manifest checks 后 durable claim；随后 fresh installer 返回 `fresh_install_failed` 并成功 cleanup 到 minimal baseline。retained payload 的三个 image tar 均仍在；后续 Docker events 证明 Home Assistant load 实际成功，runtime ID=`sha256:c261fa53...`，而 artifact/CI build/config ID=`sha256:b0e1ee82...`，随后 cleanup untag/delete。CI Docker 28.0.4、T1 Docker 29.7.1；根因是 fresh bootstrap 把 `.Id` 当跨 image-store 唯一 identity，违反仓库既有 KF-098 cross-store contract。repair 改为 exact tar + arm64/linux + artifact-owned RootFS layer fingerprint，并在 stopped postcheck 复验。Authorization `_03` consumed/no-replay；successor `_04` NOT_GRANTED。Authority: `docs/development/N3W_T1_FRESH_BOOTSTRAP_R3_POSTCLAIM_FIRST_IMAGE_LOAD_FORENSIC_20261012.md`.

> **KF-110 GUARDED_SOURCE / LIVE_REVALIDATED — fresh bootstrap deployable payload manifest freeze 后被 rehearsal bytecode 污染（2026-10-12）**：replacement artifact #11726716679 在真实 T1 解包后由 bootstrap 正确报 `payload_file_set_invalid`，且发生在 authorization claim 前；host wrapper 证明 staging cleanup 成功。根因是 deployable workflow 在 manifest `files` inventory 生成后，从 payload tree 通过 importlib 执行 rehearsal，可能创建 `__pycache__/*.pyc`，随后 archive 整个 payload tree；post-upload binding 未重新比较完整文件集。repair：rehearsal 设置 `PYTHONDONTWRITEBYTECODE=1`，并在打包前再次运行 bootstrap self-check、显式拒绝 payload pycache regular files，同时加入 workflow contract regression。replacement source `1f191b26...` exact-head 25/25 PASS；artifact #11729783144 post-upload re-download binding PASS；真实 T1 minimal baseline 与 replacement capacity preflight 均 PASS。R3 真实 one-shot apply 已通过 repaired payload file-set path、完成 durable claim 并进入 image load，因此 LIVE_REVALIDATION 已成立；该 R3 authorization 随后在 KF-111 域 consumed/no-replay。Authority: `docs/development/N3W_T1_MINIMAL_HOST_FRESH_PRODUCT_BOOTSTRAP_PAYLOAD_FILE_SET_INVALID_SOURCE_REPAIR_20261012.md`.

> **KF-109 GUARDED_SOURCE / LIVE_REVALIDATED — fresh bootstrap remote payload extractor emitted syntactically invalid `python3 -c` program（2026-10-12）**：首次 minimal-host fresh bootstrap live apply 在 claim 前停止。host wrapper 已传输 payload 到 own remote staging，但 generated Python 把 compound `def`（后续还有 `with`）放在 semicolon 后，remote Python 直接 SyntaxError；因此 authorization 未 claim/consume、Docker/product mutation 未发生、production service 未启动，remote staging residue 保留。既有 host-wrapper CI 将 `_remote_prepare_payload` mock 掉，未覆盖 generated script syntax。repair 改为 multiline remote Python，并新增 exact generated-program compile/execute 与 symlink rejection regression。replacement source `9b12116e...` exact-head 25/25 PASS；artifact #11726716679 post-upload re-download binding PASS；旧 preclaim staging residue 精确清理后 minimal baseline 与 replacement capacity preflight 均 PASS。旧 artifact/grant 因 executable wrapper 漂移被 supersede；successor authorization `N3W_T1_MINIMAL_HOST_FRESH_PRODUCT_BOOTSTRAP_LIVE_APPLY_20261012_02` 未授权。上一轮 R2 真实 apply 已成功完成 repaired remote extraction 并启动 bootstrap，随后由更内层的 payload file-set gate 以 `payload_file_set_invalid` 安全停止，因此 extractor live revalidation 已成立。Authority: `docs/development/N3W_T1_MINIMAL_HOST_FRESH_PRODUCT_BOOTSTRAP_PRECLAIM_REMOTE_EXTRACT_SOURCE_REPAIR_20261012.md`.

> **KF-108 GUARDED_SOURCE / LIVE_REVALIDATION_PENDING — fresh bootstrap host wrapper post-start authorization state could be falsely reset to preflight/unconsumed (2026-10-12)**：final source/execution-path review 发现，fresh bootstrap host wrapper 在 remote apply 已启动后，如果 authorization marker probe 抛出 transport/SSH exception，或 remote executor 已 PASS、最终 remote payload cleanup 抛出 exception，旧 generic outer handler 会输出 preflight STOP，并把 `authorization_claimed=false`、`authorization_consumed=false`、`docker_mutation=false` 写死；这会破坏 UNKNOWN propagation / one-shot no-replay 语义。修复后 wrapper 显式跟踪 remote apply start / claim observation / payload transfer state：remote apply 启动后无法证明未 claim 时必须 `STOP_UNKNOWN` 或 `STOP_PARTIAL`，统一 `authorization_consumed=true` + `replay_allowed=false`；executor 已 PASS 但仅最后清理失败时输出 `STOP_POSTSUCCESS_CLEANUP` 并保留 apply PASS 与 consumed/no-replay；真正 preclaim failure 才允许 unconsumed。regression 覆盖 marker-probe failure（已见 claim / 未见 claim）、post-success cleanup failure、true preclaim cleanup failure。product-source `2118eb09524ef4c475b381c17b7740c202388446` exact-head 25/25 workflow PASS，fresh deployable source-contract focused suite `51 passed`；真实 T1 未访问，因此 live revalidation 仍 pending。Authority: `docs/development/N3W_T1_MINIMAL_HOST_FRESH_PRODUCT_BOOTSTRAP_A4_AUTHORIZATION_STATE_AND_FINAL_REVIEW_CLOSURE_20261012.md`.

> **KF-107 GUARDED_SOURCE / ARTIFACT_AND_LIVE_REVALIDATION_PENDING — one-shot production staging depended on live external image pull (2026-10-11)**：authorization `..._02` 在 post-claim critical section 内执行 exact Home Assistant registry pull，1200 s TimeoutExpired 后 structured STOP；rollback `status=PASS/errors=[]`，未启动生产服务，`..._02` 永久 consumed/no-replay。底层网络超时根因仍为 TBD，但已确认的基础设施缺陷是 live one-shot apply 不应依赖外部 registry。offline payload R1 CI 又证明 legacy Docker save/load 不保留原 registry digest-qualified 可寻址引用。现有 repair 已收敛为：CI 从 exact digest-qualified upstream ref 拉取并验证 HA/Broker，绑定 deterministic local runtime tag，save/remove/load 后按 local tag + exact config/platform 重验；production Compose 使用 local immutable tag + `pull_policy: never`；image-lock 保留 upstream source ref + ARM64 manifest digest provenance；T1 apply 只允许 local `docker load`。exact product-source head `cb4131e47727d0cf7421133000c3a421c860a99b` 的 deployment gate #361、staging payload #78、production image binding #245、Manager state binding #101、public safety #4083 均 PASS。source/CI repair 因而已 guarded；Run #78 exact artifact / 三镜像 tar / payload size+SHA256 binding 尚未执行，之后仍需 fresh T1 preflight 与新的 explicit `..._03` authorization。Authority: `docs/development/N3W_T1_PRODUCTION_STACK_STAGING_LIVE_APPLY_PROGRESS_20261011.md`.

> **KF-106 GUARDED / LIVE REVALIDATION PENDING — Docker classic/containerd image identity oracle mismatch (2026-10-11)**：production staging one-shot apply 在 fresh preflight 与 state-root prepare PASS 后，exact Manager tar 已成功 `docker load`，但旧 executor 因只接受 classic config-digest image ID 而以 `image_binding_drift` STOP；rollback status=PASS/errors=[]，生产基线恢复，原授权永久 consumed/no-replay。source repair 现严格接受两种 exact storage-model 语义：classic store 的 config digest 或 containerd store 的 OCI target digest；Descriptor 若存在必须 exact，platform 仍必须 linux/arm64，其他值 fail-closed。Manager state binding CI run `38129756566` PASS，staging payload/host-wrapper CI run `38129756547` PASS，并显式绑定 frozen Manager config digest `ef0f28c2...` 与 OCI target digest `abd9560c...`。successor live authorization 尚未授予，live revalidation pending。Authority: `docs/development/N3W_T1_PRODUCTION_STACK_STAGING_LIVE_APPLY_PROGRESS_20261011.md`.

> **KF-078 UPDATE — repository-owned staging host wrapper source CI PASS (2026-10-11)**：上一轮 consumed staging apply 后的 Mac 外层命令因 zsh 不支持 Bash-only `PIPESTATUS[0]` 报错；该错误发生在 executor rollback PASS 之后。现已新增 repository-versioned Python host wrapper，使用 subprocess 参数数组、`ssh -n`、直接 return-code 捕获、双端 payload hash 校验、apply 前 one-shot claim 事件与失败证据保留；staging payload CI run `38129756547` 已覆盖并 PASS。successor live execution 仍需新 payload + fresh T1 preflight + 新授权。

> **KF-105 CLOSED/GUARDED — production staging H0/H1 provenance fingerprint width mismatch (2026-10-11)**：首轮 exact T1 preflight 在任何 mutation 前以 `manager_database_provenance_drift` 安全 STOP；根因确认是 staging executor / Manager-state preparer / synthetic CI fixture 错把 H0/H1 24-char SYSTEM_ID fingerprint 当完整 64-char SHA-256。修复后完整 64-char SHA 继续作为 public-safe SYSTEM_ID authority，provenance 严格使用其前 24 字符；Manager state binding CI run `38127849143` PASS，replacement payload CI run `38127849103` PASS，replacement fresh T1 preflight PASS，且 container/volume/network/listener/guard/DynSec/secret/identity/Manager DB 基线全部保持，authorization 仍未 claim/consume。状态 GUARDED。Authority: `docs/development/N3W_T1_PRODUCTION_STACK_STAGING_LIVE_APPLY_PROGRESS_20261011.md`.

> **KF-104 CLOSED / GUARDED — production Manager runtime state binding mismatch (2026-10-11)**：S20 后 fresh read-only evidence 证明 portable Manager DB 为 `manager/manager-state.sqlite3` 且业务表全空、provenance=1；旧 production Compose 却启用 N3-W runtime 而未显式绑定 pairing DB，并依赖不存在的 replay/relay-authorization/relay-keys 默认路径。修复后 Compose 显式绑定 portable Manager DB，把 replay/relay-authorization/relay-keys 冻结在独立 `n3w/` state root，并把 Manager writable mount 收窄到 `manager/` + `n3w/`，不再把 bootstrap identity/private-key root 整体 RW 暴露给 Manager。Dedicated CI run 38124163390 PASS：exact frozen ARM64 Manager artifact load PASS、state prepare/audit PASS、Manager DB 未改变、业务行保持 0、replay/relay/key state 为空、Docker volume set unchanged、T1/board access false。live T1 staging 仍需新授权；禁止以 source closure 代替 live activation acceptance。Authority: `docs/development/N3W_T1_PRODUCTION_STACK_MANAGER_STATE_BINDING_SOURCE_REPAIR_PROGRESS_20261011.md`.

> **KF-103 CLOSED/GUARDED — 2026-10-11**：R5 live transaction 与独立 post-apply read-only audit 均 PASS。三服务身份/凭据已正式落地，transaction Broker 退出后 Docker 仍保持 0 containers / frozen 45-volume set，host MQTT listeners 0，R1-R5 evidence exact。R4 匿名 volume 与 admin-readiness TLS 两个 harness 子问题均已修复并由 CI + real R5 acceptance 覆盖。R5 authorization 已消费且禁止 replay。后续任何生产 Broker/Manager/HA activation 属新阶段、新授权，不再归入 KF-103 重放。

> **KF-103 UPDATE — R5 fresh T1 read-only preclaim PASS (2026-10-11)**：memory-only streamed exact executor + four frozen dependencies 已在 clean T1 上通过 read-only preclaim。现场继续保持 0 containers / frozen 45-volume set、project networks empty、MQTT host listeners 0、DynSec baseline exact、target service identities absent、R1-R4 snapshots exact、R5 rollback snapshot absent、production service secret destination absent；Broker TLS path + `armbian` server-name contract和 exact local arm64 image 均验证通过。authorization 仍未 claim/consume，live mutation=false。KF-103 source/harness blockers 现已达到可请求 R5 one-shot live apply authorization 的条件，但 preclaim PASS 本身不构成授权。Authority: `docs/development/N3W_T1_S20_R5_FRESH_T1_READONLY_PRECLAIM_CLOSURE_20261011.md`.

> **KF-078 UPDATE — clean-T1 streamed Python executor dependency transport (2026-10-11)**：R5 fresh read-only preclaim 首次 transport 错把 `/opt/HomeAssistant/host/greenhouse-manager/src` 当成 clean T1 已存在 package tree，导致 top-level streamed executor 在 import-time 以 `ModuleNotFoundError: greenhouse_manager` 停止；executor main 未进入、authorization 未 claim/consume、无 live mutation。后续 streamed Python executor 必须把 exact executor 及其 frozen project dependencies 作为同一 source-authority bundle 传输，并在 remote Python memory 中建立 package/module namespace；不得把不存在的 repository checkout 当运行时前置条件。当前 R5 retry 采用 memory-only dependency bundle，保持 read-only gate。

> **KF-103 UPDATE — admin-readiness TLS source repair CLOSED/GUARDED (2026-10-11)**：corrected S20 run `38102338780` 的 source / volume-lifecycle / tls-readiness 三个 job 全部 PASS；source focused pytest `74 passed`。isolated TLS 运行证明 `armbian:8883` + exact CA + `--network none` + `--add-host armbian:127.0.0.1` 能完成 DynSec `listClients` readiness，同时错误 hostname `127.0.0.1` 被 TLS hostname verification 拒绝；未增加 plaintext listener、未使用 `--insecure`，volume set 不变。因此 KF-103 的 admin-readiness TLS source 子问题现已 GUARDED；下一步仅 fresh T1 read-only preclaim，R5 live apply 仍需独立一次性授权。Authority: `docs/development/N3W_T1_S20_R5_ADMIN_READINESS_TLS_TRANSPORT_SOURCE_REPAIR_CLOSURE_20261011.md`.

> **KF-103 UPDATE — admin-readiness TLS source repair implemented / corrected CI pending (2026-10-11)**：R5 source 已将 transaction client/admin/anonymous probe 统一绑定到 exact TLS transport `armbian:8883` + mounted CA，transaction Broker 保持 `--network none` 并仅通过 `--add-host armbian:127.0.0.1` 在容器内 loopback 解析证书名；不使用 `--insecure`，不增加 plaintext 1883 listener。R1-R4 authorization 仍永久 consumed/no-replay；R5 使用独立 prospective authorization 与独立 rollback snapshot，当前仅 source repair，live apply 未授权。首个 TLS-isolated CI failure 已确认是 fixture 权限顺序问题（chown 后非 sudo chmod），未启动 Broker、未触达 TLS readiness；已修复，fresh run `38102338780` pending review。R4 anonymous-volume 子问题继续 GUARDED。Authority: `docs/development/N3W_T1_S20_R5_ADMIN_READINESS_TLS_TRANSPORT_SOURCE_REPAIR_PROGRESS_20261011.md`.

> **KF-103 UPDATE — R4 volume drift recovered; anonymous-log-volume recurrence CLOSED/GUARDED (2026-10-11)**：bounded recovery 已唯一删除 proven R4 orphan `a16dba0851cd3fee17660cf65029622951c7b7d99cbe066b9d177605b62db2e7`，postcheck 精确恢复 frozen 45-volume set SHA `20fc845741d31da34f1d1e563e5057c78ec5dc7c4cfd3a495a5f3a4f2bfd011b`，且 DynSec/Broker config/network/guard/listener 基线保持。recurrence root 已修：transaction Broker 显式 `--tmpfs /mosquitto/log` 覆盖 exact Mosquitto image-declared log volume；corrected `N3W T1 S20 real service handoff CI` run `38101584262` 的 source job 与 volume-lifecycle job 均 PASS，focused suite `70 passed`，Docker-isolated proof 输出 `TRANSACTION_BROKER_VOLUME_SET_UNCHANGED=true`。注意：KF-103 的 admin-readiness TLS transport 子问题仍 OPEN，R5 未进入。Authority: `docs/development/N3W_T1_S20_TRANSACTION_BROKER_LOG_VOLUME_LEAK_SOURCE_REPAIR_CLOSURE_20261011.md`.

> **KF-103 UPDATE — R4 orphan volume provenance CLOSED (2026-10-11)**：read-only attribution 已直接证明新增匿名 volume `a16dba0851cd3fee17660cf65029622951c7b7d99cbe066b9d177605b62db2e7` 由 R4 temporary Broker container 创建并挂载到 `/mosquitto/log`，container destroy 时已 unmount，当前 container count=0。exact Mosquitto image 同时声明 `/mosquitto/data`、`/mosquitto/log`，而 R4 executor 仅 bind `/mosquitto/data`，因此 anonymous log volume lifecycle 是 confirmed harness defect，不再是 inference。删除仍需新的 exact one-volume bounded authorization；在恢复 frozen 45-volume set 前继续禁止 production service start、R5 apply 和 PR merge。Authority: `docs/development/N3W_T1_S20_R4_EXTRA_DOCKER_VOLUME_READONLY_ATTRIBUTION_CLOSURE_20261011.md`.

> **KF-103 — S20 临时 Broker readiness transport 与 Docker volume lifecycle guard（2026-10-11）**：R4 修复 TLS mount target 后，临时 Mosquitto 已成功 create/start 并存活约 21 s；但 executor 的 admin client config 固定连接 `127.0.0.1:1883`，而 exact live `/etc/n3wfc4/mosquitto.conf` 只提供 TLS `listener 8883`，导致全部 `mosquitto_rr` readiness probe exitCode=1，未进入 createRole/createClient。R4 rollback 已恢复 DynSec、secret、container、listener、network 等 transaction state，但 Docker volume inventory 从 frozen 45 / set SHA `20fc8457...` 漂移到 46 / set SHA `918671f5...`，因此 `_rollback_postcheck` 在 volume-set gate 处报 `rollback_incomplete_manual_recovery_required`。后续临时 Broker readiness 必须绑定 exact Broker listener/TLS/CA/server-name contract，禁止硬编码不存在的 plaintext listener；transaction 前后必须逐项核对所有 Docker artifact，包括 anonymous volumes；rollback volume mismatch 必须输出 exact unexpected volume identity；claimed authorization 永久禁止 replay；在 volume baseline 恢复并独立闭环前，禁止 production service start、下一次 live apply 或 PR merge。Authority: `docs/development/N3W_T1_S20_R4_READINESS_AND_ROLLBACK_VOLUME_DRIFT_PROGRESS_ALIGNMENT_20261011.md`。

# KNOWN_FAILURES_AND_REGRESSION_GUARDS

> **KF-106 RECURRENCE / UPDATER SOURCE REPAIR IN PROGRESS（2026-11-02）**：T1_Core_Updater Manager A→B 首次 live apply 在 exact tar SHA、predecessor、listener、transaction 和 `plan --manager-tar` 全部 PASS 后，target image load 成功，但 updater 重新以 build-side `.Id == T1 runtime .Id` 作为 exact binding，触发 `target_image_binding_invalid`。失败发生在 services stop 之前；transaction 自动闭环为 `ROLLED_BACK / ROLLBACK_COMPLETE_PRESTOP`，Manager/HA/Broker restart count 均保持 0，运行基线未改变。该 live authorization 已 consumed/no-replay。根因属于既有 KF-106 cross-store identity oracle 类，不新增 KF 编号。修复复用 `n3w_t1_portable_image_identity.py` 的 exact tar → RootFS diff-id + config-semantics portable binding，并同时修正 apply、post-start verification、preexisting-target plan 与 explicit rollback 的 runtime-ID 语义。真实 retry 需新 exact updater package、fresh read-only T1 portable preflight 和新的 explicit authorization；当前禁止直接重放。


> 目的：快速定位并闪避本项目已经实际发生过的问题。  
> 本文件是索引，不替代交接文档、CI、decision/status 文档或 private evidence。

## 使用规则

1. 新会话、新 successor、重要诊断或物理执行前，先阅读本文件。
2. 后续遇到新的实际问题时，除完成对应代码/文档归档提交外，必须在本文件追加一条“现象—根因—修复/闪避”记录。
3. 根因尚未确认时写 `TBD`，不得把推测写成已知根因。
4. 相同根因的重复失败合并到同一条，不按每次 authorization/timeout 机械新增。
5. 能转成 CI、单元测试、执行器断言或 preflight gate 的问题，必须优先形成机器可检查的 regression guard。
6. `CONSUMED_FAILED` 的物理授权永久不可重放；新物理执行必须使用新的唯一授权。

状态：`OPEN` = 尚未根治；`GUARDED` = 已修复且有回归保护；`RESOLVED` = 已修复，但主要依靠流程/环境约束。

`DOMAIN` 是当前问题的 primary classification，只能取：`PRODUCT`、
`SECURITY`、`PHYSICAL_HARNESS`、`INFRASTRUCTURE`、`CI`。问题发生在 FC4
流程中本身不构成 `PRODUCT` 分类。

### 当前 N3-W pairing/recovery primary DOMAIN

| ID | DOMAIN | 说明 |
|---|---|---|
| KF-044 | PHYSICAL_HARNESS | handoff/pending-window 执行时序 |
| KF-045 | PHYSICAL_HARNESS | recovery DB 路径域执行器 |
| KF-046 | PHYSICAL_HARNESS | AP/串口诊断 oracle 与 redaction |
| KF-047 | INFRASTRUCTURE | exact-image entrypoint/argv |
| KF-048 | INFRASTRUCTURE | container UID 与 private-state mount |
| KF-049 | SECURITY | 公共仓库身份信息暴露防护 |
| KF-050 | PRODUCT | BOOT session monotonic replay correctness |
| KF-051 | PRODUCT | 已退休的 pairing/session 与 MQTT credential / N3-W application-key lifecycle 耦合；V2 regression 禁止恢复 |
| KF-052 | PRODUCT | repair rollback 必须保持 stable NODE_ID |
| KF-053 | INFRASTRUCTURE | ARM64 architecture-family normalization |
| KF-054 | PHYSICAL_HARNESS | executor shell helper portability |
| KF-055 | PHYSICAL_HARNESS | executor parser portability |
| KF-056 | CI | offline build dependency/bundle scope |
| KF-057 | PHYSICAL_HARNESS | flash/boot/serial/NVS/readback-window oracle separation |
| KF-058 | PHYSICAL_HARNESS | LAN diagnosis / network-namespace fact authority |
| KF-059 | SECURITY | exact-target DynSec identity recovery |
| KF-060 | SECURITY | DynSec destructive rollback ownership |
| KF-061 | PRODUCT | pairing pending/session TTL wiring 与 completion budget |
| KF-062 | PHYSICAL_HARNESS | Manager snapshot SSH transport adapter |
| KF-063 | PHYSICAL_HARNESS | successor session observation race |
| KF-064 | PHYSICAL_HARNESS | physical serial capture Python / pyserial runtime dependency |
| KF-065 | PHYSICAL_HARNESS | LAB-only filesystem handoff ownership/readability contract |
| KF-066 | SECURITY | durable `repair_authorized` correctness residue |
| KF-067 | PRODUCT | Manager 本地 UDS framing / response-schema uniqueness |
| KF-069 | SECURITY | active DynSec authority lineage regression / stale predecessor snapshot |
| KF-070 | PHYSICAL_HARNESS | Manager recreate authority / Docker lifecycle / readiness acceptance oracle |
| KF-071 | PHYSICAL_HARNESS | current-runtime / current-endpoint authority discriminator |
| KF-072 | PHYSICAL_HARNESS | UNKNOWN propagation / unobserved fact serialization |
| KF-075 | PRODUCT | existing-identity MQTT credential recovery product-path gap |
| KF-076 | INFRASTRUCTURE | GitHub connector PR state transition / post-merge workflow authority |
| KF-108 | SECURITY | fresh bootstrap one-shot authorization UNKNOWN propagation / no-replay state reporting |
| KF-109 | PHYSICAL_HARNESS | fresh bootstrap remote payload extractor generated-script syntax / execution coverage |
| KF-110 | PHYSICAL_HARNESS | fresh bootstrap post-manifest payload-tree bytecode contamination / final file-set gate |
| KF-111 | PRODUCT | fresh bootstrap Docker 28→29 cross-image-store runtime ID representation / portable RootFS binding |
| KF-114 | PHYSICAL_HARNESS | fresh bootstrap split claim→apply durable claim marker / strict payload file-set inventory boundary |
| KF-077 | INFRASTRUCTURE | Git blob proof oracle / canonical blob framing |
| KF-078 | PHYSICAL_HARNESS | executor stdin / TTY / shell-portability / transport-framing contract；2026-09-26 B1 live staging recurrence |
| KF-079 | INFRASTRUCTURE | T1 GitHub dependency / offline source authority |
| KF-080 | INFRASTRUCTURE | durable source artifact lifecycle / provenance-aware replacement |
| KF-081 | INFRASTRUCTURE | Git bundle CLI repository-context semantic precondition |
| KF-082 | PHYSICAL_HARNESS | R2B recovery executor normalized-pass / post-closure serial quiescence oracle |
| KF-083 | SECURITY | Board runtime stale predecessor-system namespace residue |
| KF-084 | INFRASTRUCTURE | exact firmware rebuild byte non-reproducibility |
| KF-085 | PHYSICAL_HARNESS | running Broker single-file bind-mount live authority / writeability oracle |
| KF-086 | PHYSICAL_HARNESS | Manager state authority / schema / public-safe identity oracle |
| KF-087 | INFRASTRUCTURE | physical firmware source→fresh artifact→board binding |
| KF-088 | PHYSICAL_HARNESS | controlled RESET transient GPIO9-low / ROM Download Mode |
| KF-089 | PRODUCT | provisioned cold-boot Relay runtime blocked by Wi-Fi startup gate; downstream Manager Relay receive ACL contract missing |
| KF-090 | PHYSICAL_HARNESS | board-targeted mutation physical-target confirmation / fresh silicon identity authority |
| KF-092 | PRODUCT | Relay MAC delivery feedback source disconnected from LocalPathController hysteresis; project route status CLOSED_PASS |
| KF-093 | PRODUCT | Direct loss could block ESPHome main loop through synchronous MQTT/log forwarding and trigger TASK_WDT |
| KF-094 | PRODUCT | ESPHome Wi-Fi reconnect/scanning and N3-W Relay/Discovery concurrently controlled the single ESP32-C6 radio channel |
| KF-095 | PRODUCT | Direct failback could commit logical DIRECT before concrete radio restore; post-Accept Relay channel fixation ordering incomplete |
| KF-096 | PRODUCT | Current exact PR #437 candidate `4270f24a92a87dd5239d781ebba624c2f34b7fc2` closes the Direct recovery / failback liveness route across two independent same-boot physical round trips. Both Direct -> Relay transitions functionally passed but showed repeatable boundary loss (run 1: seq 73; run 2: seq 815-817), which is allowed by the accepted Option-B latest-state/one-real-attempt/no-application-resend contract and explicitly means zero-loss is not guaranteed. Both 600 s Relay windows retained every durable sequence and both Relay -> Direct failbacks had zero missing sequences; Manager remained stable. Status GUARDED |
| KF-097 | INFRASTRUCTURE | T1 Broker fixed-LAN-IP publication and incomplete wildcard ingress/lifecycle coverage; PR #478 source/live closure PASS, status GUARDED |
| KF-098 | PRODUCT | N3-W simplified pairing discovery / T1 LAN migration：source repair + exact T1 live cutover + real Board discovery/HTTP acceptance PASS；project route CLOSED_PASS，known-failure status GUARDED |
| KF-099 | PRODUCT | simplified pairing client incorrectly advanced `rejected + continue` hello results into `/v2/pairing/begin`; PR #500 source repair merged at `c578bcb2e31f50771b6b08c231704da6bf36b729` with 14/14 CI PASS; exact repaired firmware was written to Board B and a 90 s passive validation observed 18 rejected hello retries on one pairing_id, 18 distinct nonces, 18 `repair_intent_required` results, zero `/begin`, complete client capture, and unchanged registration/credential state; status GUARDED |
| KF-100 | INFRASTRUCTURE | T1 Broker TLS server certificate had finite lifetime but no expiry lifecycle owner, automatic same-CA renewal path, durable status, or scheduled runtime owner. PR #506 added lifecycle audit/renewal/rollback + daily persistent timer; CA signing authority, deployment preflight, exact installation, first audit, timer enablement and current-boot activation all passed. The first autonomous scheduled firing completed successfully at 2026-09-30 00:51:14 CST with durable HEALTHY status and Broker/TLS continuity. A later isolated T1 short-lived-certificate lab exercised the exact installed lifecycle tool end-to-end: real renewal changed the test certificate while preserving the test server key/CA and serving the new certificate over live TLS; a forced post-renew mismatch triggered renewal_failed_rolled_back, restored the original certificate, and live TLS returned to that original identity. Production Broker/certificate/status/timer remained unchanged throughout. FC4 CA age-based rollover is CLOSED_NOT_PLANNED because the current product generation is expected to retire before the CA expires in 2036; expiry monitoring remains active and exceptional CA loss/exposure/compromise forces reopening. Route CLOSED_PASS; status GUARDED |

| KF-101 | PHYSICAL_HARNESS | T1 S0 Docker inspect Go-template metadata probe produced 6/6 INSPECT_FAILED, hiding exact mount/source authority; stderr unavailable; root TBD, no product defect proven |
| KF-102 | PHYSICAL_HARNESS | T1 S19-R4 isolated MQTT acceptance fixture used DynSec admin to publish node ingress despite absent ordinary-topic send permission; later proper node identity R5 PASS; stage-safe failure reporting required |
| KF-103 | PHYSICAL_HARNESS | T1 S20-R4 temporary Broker transaction harness：anonymous `/mosquitto/log` volume leak 已修复并有 Docker lifecycle CI 防回退；admin readiness 仍错误指向 plaintext `127.0.0.1:1883`，而 exact Broker 仅有 TLS `8883`，因此该子问题继续 OPEN |
| KF-105 | PHYSICAL_HARNESS | production staging preflight 曾把 H0/H1 provenance 的 24-char SYSTEM_ID fingerprint 误当完整 64-char SHA-256；首轮 exact T1 preflight 在 mutation 前安全 STOP；source repair + dedicated CI + replacement payload + fresh T1 preflight 均 PASS |
| KF-106 | INFRASTRUCTURE | production staging exact-image oracle 曾只接受 classic Docker config-digest image ID，未覆盖 containerd target/manifest digest；one-shot apply fail-closed 且 rollback PASS；cross-store exact identity source repair + dedicated CI 已 PASS，successor live revalidation pending |
| KF-107 | INFRASTRUCTURE | one-shot staging post-claim critical section 曾直接从外部 registry pull HA/Broker；HA exact pull 1200 s timeout 后 rollback PASS；source repair 改为 payload CI 冻结三镜像 tar、T1 local load，network root cause TBD |

`KF-061`～`KF-065` 的下方条目只保留 secret-safe 事故摘要和回归规则；raw handoff、Setup Secret、板卡身份、私有路径与其他 private evidence 继续只存在于 private evidence。`KF-068` 的历史文档 PR #340 已关闭未合并，当前不再占用编号；`KF-075` 由 PR #350 分配给 existing-identity MQTT credential recovery 产品路径缺口；`KF-076` 已用于 GitHub connector authority；`KF-077`～`KF-081` 用于 R2B KF-075 Manager deployment 期间发现并闭环的 executor/source-authority 基础设施问题；`KF-082` 用于 Board B live credential recovery / post-closure 阶段发现并闭环的 executor/oracle 归一化问题；`KF-083`/`KF-084` 由 2026-09-03 Board A R2 runtime-liveness closeout 分配；`KF-085`/`KF-086` 由 2026-09-04 R2B verification-harness closeout/audit 分配；`KF-087`～`KF-089` 由 2026-09-04 Board B real-world failover disposition 分配，并于 2026-09-06 折叠进中央索引；`KF-090` 于 2026-09-08 分配给 physical-target confirmation / fresh-silicon-identity guard；`KF-092` 于 2026-09-15 的 Relay MAC delivery feedback 修复路线冻结为 CLOSED_PASS；`KF-093`～`KF-095` 于 2026-09-17～18 的 Direct/Relay failover 取证与 PR #423/#424/#425 修复路线分配；`KF-096` 于 2026-09-18 的 PR #425 实机 Relay 稳态复验中分配给周期性 Direct-recovery probe telemetry blackout；`KF-097` 于 2026-09-25 分配给 T1 Broker 固定 LAN IPv4 publication 导致的换网启动失败。`KF-078` 于 2026-09-26 B1 live exact-source staging 中确认复发：多轮临时 Mac→SSH shell 执行器在 mutation 前因 stdin owner、shell word-splitting、`pipefail`、target 注入和 phase framing 缺陷提前退出；因此由 `GUARDED` 重新置为 `OPEN`，不新增重复 KF 编号。完成 repository-versioned live executor 与实际 Mac/SSH regression 后再评估关闭。 `KF-091` 当前未分配。开放文档 PR 的编号冲突必须在各自 merge 前独立协调。

该表是 primary `DOMAIN` authority；下方历史索引保持原事实文字不变。

## 2026-10-10 KF-101（OPEN；已停止危险推断）

| ID | 阶段 / 模块 | 现象 | 根因 | 修复 / 闪避规则 | 状态 |
|---|---|---|---|---|---|
| KF-101 | N3W T1 软件清洁重装 S0 容器数据归属只读取证 | 6 个 Docker 容器详情全部 `INSPECT_FAILED`；容器名称、网络、46 个卷列表成功，实际 Mount Source/卷归属均未获取；不能产生精确删除清单 | TBD；`docker inspect --format` 的实际 stderr 未被本地输出收集，可能为模板兼容/缺字段等，不得猜根因 | 使用 `docker inspect --type container <exact-id>` 的 JSON → T1 上已安装 Python 白名单提取，记录每容器返回码并证明 name/full ID/挂载/Compose/volume/单位路径映射；任何失败 STOP、不得删除/复用原名单；参考 `docs/development/N3W_T1_SOFTWARE_OWNERSHIP_S0_R2_EXACT_DOCKER_JSON_AND_MOUNT_READONLY_RUNBOOK_20261010.md` | OPEN |

## 2026-10-10 KF-102（RESOLVED；隔离 Broker 权限测试发送身份错误）

| ID | 阶段 / 模块 | 现象 | 根因 | 修复 / 回归规则 | 状态 |
|---|---|---|---|---|---|
| KF-102 | N3W T1 S19 isolated DynSec MQTT acceptance / harness | R4 首条 Manager ingress 投递 FAIL，R2 早期整体失败缺乏阶段定位；不能由“Manager 没收到”归咎产品 ACL | **R4 的测试夹具明确使用临时 DynSec 管理员向普通节点入口 Topic 发布，而 admin 没有 `publishClientSend` 授权**（R4-R1 只读候选 ACL 确认）；该旧测试确切 PUBACK 错误码未记录，R2 具体失败步骤仍 UNKNOWN | R5 使用 main 产品 `dynsec_plan.py` 构造独立 throwaway 节点发送，真实节点→Manager→HA 投递 PASS；R6A/R6B 正负例 PASS。今后发布测试必须采用原产品合法 publisher，不通过扩大管理员权限“修复”；失败门报告阶段和 MQTT5 权限 reason，不能仅看超时/无消息。旧 R2/R4 记录保留 | RESOLVED |

## 2026-10-11 KF-103（OPEN；volume lifecycle 子问题 GUARDED，admin-readiness transport 子问题待修）

| ID | 阶段 / 模块 | 现象 | 根因 | 修复 / 回归规则 | 状态 |
|---|---|---|---|---|---|
| KF-103 | N3W T1 S20 R4 temporary Broker readiness / rollback harness | R4 临时 Broker 已成功 create/start，但 admin readiness 反复失败；rollback 后 Docker volume inventory 从 frozen 45 漂移到 46，留下一个匿名 volume | 两个独立 harness 缺陷：① client config 固定 plaintext `127.0.0.1:1883`，与 exact Broker TLS-only `8883` 不一致；② exact Mosquitto image 声明 `/mosquitto/log`，R4 executor 原先未覆盖该路径，Docker 自动创建匿名 volume | volume 子问题已 CLOSED/GUARDED：唯一 orphan 已 bounded recovery 删除并恢复 exact 45-volume set；source 改为 `--tmpfs /mosquitto/log`；corrected run `38101584262` source + Docker lifecycle 均 PASS，`70 passed` 且 `TRANSACTION_BROKER_VOLUME_SET_UNCHANGED=true`。admin-readiness TLS transport 仍须后续独立修复；在此之前不得宣称整个 KF-103 已关闭 | OPEN |

## 快速索引

| ID | 阶段 / 模块 | 现象 | 根因 | 修复 / 闪避规则 | 状态 |
|---|---|---|---|---|---|
| KF-001 | H3/N2 Stage 2D-1 | ESPHome 实验主机名过长导致完整 RC2 配置失败 | 名称长度超过 ESPHome 约束 | 编译前做节点名长度门禁；测试名保持短且确定 | GUARDED |
| KF-002 | H3/N2 Stage 2C-2 | RAM-only 门禁把后继 NVS 代码误判为当前阶段越界 | 扫描整个共享组件目录，scope 过宽 | 阶段门禁必须使用明确 source allowlist，不得递归扫描共享目录全部内容 | GUARDED |
| KF-003 | H3/N2 Stage 2D-9R | `IMMUTABLE_PAYLOAD_INVALID`，物理授权被消费失败 | shell launcher 与 Python wrapper 对 immutable payload handoff 语义不一致 | shell→wrapper 必须做真实集成测试；冻结 payload 合同只保留一个 authority | GUARDED |
| KF-004 | M2 source fetch | 出现 `bound_repository_fetch_failed`，无法取得 exact commit | 临时网络/仓库获取失败，不是 source regression | fetch failure 与代码故障分开分类；先独立验证 exact SHA 可获取，禁止为网络失败修改源码 | RESOLVED |
| KF-005 | M2 Manager runtime probe | 健康 Manager 被 probe 误判并触发回滚 | 节点约 60s 上报，而 probe 只等待约 35s | telemetry probe 窗口必须覆盖真实发布周期并留裕量；当前采用更长观察窗 | GUARDED |
| KF-006 | M2 V60 tooling | `base_patch_binding_invalid` | 工具假定源码包固定目录布局 | 基础源码按内容 / blob 定位，不依赖归档目录名称或层级 | GUARDED |
| KF-007 | M2 V66 tooling | `embedded_patch_set_invalid` | 脚本硬编码 patch 数量，与实际冻结集合不一致 | 禁止 magic count；从冻结 patch 集合本身计算并精确比较 | GUARDED |
| KF-008 | H0/H1 backup V1 | secret-output guard 假阳性 | 使用过宽 substring 匹配 | secret guard 使用结构化字段/精确模式；禁止无边界字符串搜索 | GUARDED |
| KF-009 | H0/H1 backup V2 | 找不到 / 误定位 `dynamic-security.json` | 按 Mosquitto config mount 推测路径，实际文件位于 data mount | 运行时路径必须从实际 container mounts/bindings 解析，不凭经验推断 | GUARDED |
| KF-010 | N3-W P5 M01 / R2A Board A runtime liveness | physical/test oracle 报失败或缺少 `Accepted simplified N3-W telemetry` INFO 行，但后续 canonical/live evidence 证明 Direct 产品路径实际已接受并产生 canonical/availability 输出 | 测试 / 日志 oracle 假阴性；单一日志缺失不能冒充产品失败 | oracle failure 与 product failure 分离；优先交叉验证 Broker fan-out、Replay commit、canonical cursor、canonical telemetry/availability publish。R35 以 9/9 Direct→canonical 相关周期证明 accepted pipeline，缺失 INFO 行仅归类 oracle defect | GUARDED |
| KF-011 | N3-W P5 M02 | Relay ingress 全部 `aead_backend_unavailable` | production Manager runtime 缺少 `cryptography` | 依赖必须在最终 production image/runtime 内验证；不能仅依赖开发环境或普通 CI | GUARDED |
| KF-012 | N3-W P5 Broker | Broker 实际可运行却被 healthcheck 判 unhealthy | Compose healthcheck shell quoting 错误 | healthcheck 必须有实际容器 runtime regression；复杂 quoting 不靠静态目测 | GUARDED |
| KF-013 | N3-W P5 Manager state | Manager 无法正常访问 `/state` | state tree 为 root/0700，与容器 uid/gid=999 不匹配 | Manager 启动前校验 state tree owner/mode 与容器运行 UID/GID | GUARDED |
| KF-014 | Phase 4 R3/R4 firmware | A 配对后两次 `MANAGER_INGRESS_TIMEOUT`；R4 serial 明确 `Simplified N3-W runtime start failed error=3`，runtime/telemetry 均未 active | connected STA channel mutation 未被 R3 修复完整消除；R4 证明 `runtime_.start -> port_->set_radio_channel -> radio_.set_channel -> esp_wifi_set_channel` 的间接路径仍存在，`error=3` 对应 `RADIO_FAILED` | connected STA 下，相同已占用 channel 的请求必须视为 no-op success；不同 channel 必须拒绝；仅 STA 未连接时允许 driver 改 channel。该修复已由后继 Phase 4 R5 冻结 evidence 验证，并由 source/runtime regression 覆盖；不得重放 R3/R4 | GUARDED |
| KF-015 | Phase 4 CI | M2 board-lab 首次 full RC2 compile 失败，相同 exact HEAD rerun PASS | 瞬态 runner/dependency failure | identical-head rerun PASS 后归类 transient；禁止无依据做 speculative source change | GUARDED |
| KF-016 | Assistant / diagnostic tooling | R4 postfail triage 扫描 1131 个文件，混入 `.venv/`、`source/`、`.pyc`，污染 runtime evidence | 使用宽泛 recursive scan，而非 runtime evidence allowlist | runtime triage 只读明确 evidence allowlist；永久排除 `.venv/`、`source/`、`build/`、`.git/`、`__pycache__/`、`*.pyc`；异常文件数直接 STOP | GUARDED |
| KF-017 | Phase 4 R4 physical E2E | A clean/pairing 后再次 `MANAGER_INGRESS_TIMEOUT`，B 尚未进入 | 已确认属于 KF-014：间接 connected-STA channel mutation 使 `SimpleProductRuntime::start()` 返回 `RADIO_FAILED`；Broker TLS/node session 已成功，不是当前阻塞点 | R4=`CONSUMED_FAILED`、永久禁止重放；后继 R5 已在新授权/新 exact-head 下完成 clean two-board E2E，原阻塞链关闭；继续由 KF-014 regression guard 防回退 | GUARDED |
| KF-018 | F1.0 / RS485 soil hardware | 土壤传感器一度无读数 | PCB 电阻虚焊，非固件问题 | 通讯异常先做供电/焊点/电阻/物理链路检查；硬件缺陷未排除前不得过早改协议代码 | RESOLVED |
| KF-019 | Assistant / GitHub source editing | source-only 修复时曾用不完整文件视图做整文件替换，短暂引入与目标无关的 HTTP/pairing source drift；随后通过 exact-base compare 检出并恢复 | 将局部修复错误实现为整文件替换，且未先验证 replacement 内容与 exact base 的完整差异 | 修改前读取 exact-base blob；提交后立即执行 `base..head` changed-file/hunk allowlist；出现任何非目标 hunk 立即恢复。禁止用截断/局部视图重建整个源码文件 | GUARDED |
| KF-020 | N3-W Phase 5-B source contract | active-header slicing 出现 false failure | 用第一个 legacy `#ifdef` 作为 active/legacy 分界，实际命中了错误的条件编译块 | source contract 必须精确定位最终 legacy include gate，再切分 active surface；禁止依赖“第一个 `#ifdef`”之类位置假设 | GUARDED |
| KF-021 | N3-W Phase 5-B legacy radio packaging | frozen S5 legacy radio compile/package boundary 多次因 build flag / external-component packaging 规则失配而失败 | ESPHome 2026.4.3 不支持 `esphome.build_flags`；正确入口为 `platformio_options.build_flags`；`.inc` 不随 external component source packaging 携带，而普通 `.h` 又会泄漏到 active compile | legacy radio 只允许通过独立 opt-in legacy component / explicit build gate 注入；normal RC2 不得定义 legacy radio macro | GUARDED |
| KF-022 | N3-W Phase 5-D/E CI | source authority 已退休后，仓库仍残留绑定旧 exact-base / finite grant / S5 successor 的 live workflows，产生无意义 skip/failure 并继续宣示旧架构 | CI 生命周期未与产品架构退休同步；历史验证 workflow 被长期当成当前 CI | P5-E 仅保留当前产品 regression CI；旧 successor/S2/S3/S5/P5 live workflows 已统一退休，历史事实由 Git history/交接/evidence 保留；P5-E absence guard 阻止重新引入 | GUARDED |
| KF-023 | N3-W Phase 5-D/E firmware | normal RC2 已不使用旧 product runtime，但 `greenhouse_n3w_product_core` / `greenhouse_n3w_product_runtime` 仍以 canonical-looking 名称存在，并被旧 CI 消费 | P5-C/P5-D 为迁移和旧测试保留了实现，live CI 退休晚于 active runtime promotion | exact-current reference scan 后已删除 canonical-looking retired product runtime 及其 S2/S3 tests；P5-E absence guard 要求 normal RC2/current runtime 不得重新引用或恢复这些目录 | GUARDED |
| KF-024 | N3-W Phase 5-D registration | 简化后仍曾保留 operator-supplied `registration approve --node-id`，与自动 NODE_ID 产品合同冲突 | registration CLI 沿用了旧管理员指定 NODE_ID 接口 | `approve` 改为 `AutomaticNodeIdApprover` 自动生成 opaque NODE_ID；P5-E regression guard 明确断言 approve 无 `--node-id` 并拒绝该参数 | GUARDED |
| KF-025 | C-06 regression CI | 有用的 C-06 host regression 曾被旧 lineage/exact-main gate 阻塞，导致当前代码变化时产生与功能无关的失败 | regression coverage 与一次性历史 lineage/evidence 合同耦合 | C06-B1/B2B/history workflow 已收敛为 current host regression，移除旧 lineage authority / 重复 isolated evidence workflow | GUARDED |
| KF-026 | N3-W Phase 5-E regression guard | 新增 simplification guard 后，greenhouse-manager CI 连续在 Ruff `I001`/`SIM300` 停止，pytest 未执行 | 手写新测试未先完全匹配仓库 Ruff import-block 与 SIM 规则；第一次修正又误解了 Ruff 对 import block 后空行的要求 | 以 exact CI Ruff 输出为唯一格式 authority，逐项修正且每个新 HEAD 只做一次 focused validation；最终 `greenhouse-manager CI/test` 的 Lint+Test 已 PASS | GUARDED |

| KF-027 | FC4 S4A local CI parity | 3 个 T1 CLI 子进程测试本地 full pytest 报 `ModuleNotFoundError: greenhouse_manager` | 主 pytest 使用 validation venv，但继承 PATH 中 `python3` 落到系统解释器 | 本地 CI parity 将 validation venv/bin 置于 PATH 首位；targeted + full pytest 共同保护 | GUARDED |
| KF-028 | FC4 S4A / node MQTT isolated lab | macOS 上 `/tmp` safety test 错误落到 `workspace must be empty` | `/tmp` resolve 为 `/private/tmp` 后与未 canonicalize 的 `Path("/tmp")` 比较 | 安全 guard 两侧统一 canonicalize，Linux/macOS 保持相同拒绝语义 | GUARDED |
| KF-029 | FC4 S4A / N3-W Manager selector | 旧 Phase5A selector test 触发 `AttributeError: n3w_product_pairing_enabled` | successor Settings 新增字段，旧 SimpleNamespace test double 未同步默认 false 合同 | test double 显式加入 `n3w_product_pairing_enabled=False`；production selector 不静默 getattr 降级 | GUARDED |
| KF-030 | FC4 S4A / pytest | `PytestReturnNotNoneWarning`，`test_settings` 返回 `PairingRuntimeSettings` | 测试 helper 使用 `test_` 名称，被 pytest 误收集为独立测试 | 重命名 `_pairing_runtime_settings`；full pytest 不得再出现该 warning | GUARDED |
| KF-031 | Assistant / FC4 S4A executor | repair executor 曾因 stdin collision 与 literal precondition mismatch 在写入前停止 | stdin 同时承载脚本/Ruff JSON；整段字符串匹配对源码 空白结构过敏 | 工具输出独立 subprocess capture；源码转换优先 AST/source-bound；写前 fail-closed | GUARDED |
| KF-032 | Assistant / FC4 S4B version archive | `VERSION_OCCURRENCE_SCOPE_DRIFT` 在 mutation 前停止 | 执行器把所有 `0.4.98` 字面量误当成当前 package version，未区分 H0/H1 冻结迁移合同和 provenance | 版本 bump 使用语义 allowlist：仅 package declaration 和 package-version regression 更新；历史合同版本必须精确保留 | GUARDED |
| KF-033 | FC4 Final Physical Acceptance / Manager startup | production-equivalent 配置启用 N3-W product pairing 时，simplified Manager 构造阶段触发 `GH_N3W_PRODUCT_PAIRING_ENABLED requires GH_N3W_RUNTIME_ENABLED` | 基类内部 `source_settings` projection 关闭 `n3w_runtime_enabled` 后，未同步关闭仅由外层 final-product composition 管理的 `n3w_product_pairing_enabled`，导致内部配置自相矛盾 | 保留 Phase 4 one-line runtime-disable source marker；对内部 projection 独立关闭 `n3w_product_pairing_enabled` 和 legacy `pairing_intake_enabled`；增加真实 constructor regression，断言三项内部标志均为 false | GUARDED |
| KF-034 | FC4 final-product pairing / Docker UDP publication | 实板已连接 LAN，但 registration 始终为空；同一 Manager `47111/udp` 单播发现成功、`255.255.255.255` limited broadcast 超时；把 publication 从单一 LAN IP 改为 `0.0.0.0` 后仍超时 | 设备固定发送 limited broadcast；Docker bridge / port-publication path 未把该广播传递给 Manager | 禁止用 Docker `ports` publication 承载 host-network Manager；当前部署门禁要求 Manager 使用 host network 且完全没有任何 `ports` 映射。进入 live 修复前还必须单独证明 Broker/TLS 连续性；也可后续实现并审计专用 host-side broadcast relay。部署前必须用 `tools/n3w_pairing_deployment_gate.py` 校验 rendered Compose JSON；失败的物理授权不得重放 | OPEN |
| KF-035 | FC4 host-network Manager / Broker TLS continuity | Manager 切换 host network 后持续以 `Network is unreachable` 重启；同一 Manager image 的 host-network runtime 与宿主机对 Broker hostname 的 loopback 解析不一致，使用错误的 loopback bind address 会导致 8883 不可达 | 把宿主机解析结果错误当作容器内 host-network 解析 authority，没有在同一 image/network namespace 中做 `getaddrinfo()` binding | exact Manager image + host network 的 Broker endpoint 解析和 TCP+TLS server-name 实测仍必须来自 Manager 自身 network namespace；Broker 的完整 network attachment set 与 recreate/reboot 后 runtime mapping 仍须验证。历史“8883 精确绑定 resolved loopback host_ip”规则由 KF-097 对生产部署明确取代：外部 TLS publication 改为 IPv4 wildcard，Manager loopback 连续性改由 post-recreate exact runtime probe 证明，禁止再次用具体 LAN/loopback host_ip 作为 publication authority。双网络 Broker topology 保持。 | GUARDED |
| KF-036 | FC4 first registration / expired pairing recovery | 广播链修复后 Manager 已有同一 hardware/pairing ID 的 `expired` session，重复 hello 被 replay guard 拒绝；仅重置板卡又会因 Manager current registration 保留相同 epoch 而触发 `generation_rollback` | pending TTL 已过、节点仍持有原 Setup Secret/派生 pairing ID；同时原 registration API/CLI 缺少“放弃 expired 且从未批准的首次注册”这一安全恢复操作 | 新增 `abandon-expired-first`：除人工确认外，还必须通过 Docker inspect 机器证明 exact Manager 容器为 exited/PID 0，且 registration/credential 两个宿主机数据库参数与容器 bind mount 精确对应；随后使用只读 credential history fail-closed 校验，只解除 expired/unapproved/no-credential registration 的 current 指针，永久保留旧 session/event 为 replay tombstone。拒绝运行中/身份不符的 Manager、数据库 binding 不符、pending、历史 NODE_ID/lease、任何凭据历史和缺失/不安全数据库。回归证明旧 identity 仍被拒绝，而同硬件的新 pairing identity/同 epoch 可重新进入 pending。F4:5C live successor 已证明新 identity epoch 1 可完成 approved、credential assignment、telemetry 与 HA discovery，同时旧墓碑永久保留 | GUARDED |
| KF-037 | FC4 private-state materialization / host ownership | 容器内已证明运行身份为 `999:999`，但宿主机 `install -o 999 -g 999` 报 `invalid user: '999'`，授权在创建 private root 后消费失败 | 当前宿主 `install` 把 numeric owner 参数交给 NSS 名称解析；UID 999 没有 passwd entry，且容器 numeric UID/GID 本来就不等于宿主账户名 | 宿主目录先以 root owner 和精确 mode 创建，再使用 numeric `chown 999:999`；preclaim 分开验证容器运行 UID/GID 与宿主 NSS，不得把两者混为同一 identity authority。旧授权永久不可重放；后继授权显式接纳 partial state | OPEN |
| KF-038 | FC4 simplified pairing / health preclaim | P2B3D preclaim 把健康的 simplified endpoint 误判为失败：执行器期待 `gh.pair.health/1`，实际返回 `gh.pair.simple-health/1` | 执行器沿用 legacy/base pairing endpoint 的 schema，没有按 final-product endpoint composition 选择 health contract | simplified endpoint 必须精确返回 `gh.pair.simple-health/1`；legacy endpoint 保持 `gh.pair.health/1`。新增真实 simplified endpoint HTTP regression，live preclaim 必须绑定所部署 composition 的精确 schema | GUARDED |
| KF-039 | Development artifact archive / handoff | 多个有价值的 FC4 现场结果、临时 helper、私有 evidence hash 和板卡 readback 只留在临时目录或会话；下一物理边界前审计发现 6 组关键知识未归档 | 归档被推迟到开发/现场链结束后，且缺少每个 boundary 的强制 local sweep、公开/私有分类和 remote exact-binding 闭环 | 新增 repository-wide development artifact archive rules、AGENTS 强制入口、机器可读 sanitized manifest 和 manifest regression；`UNARCHIVED_CRITICAL_RESULT_COUNT != 0` 时只允许 archive recovery，不得开始新开发或物理边界 | GUARDED |
| KF-040 | FC4 KF-036 live executor / container stdin and DB path binding | 授权 claim、Manager 停止和私有 DB 备份完成后，isolated Manager-image recovery 返回 exit 0 但 result 为 0 bytes，JSON oracle 失败；postfail audit 证明两个 DB hash 均未变化、expired current pointer 仍在、Manager 已恢复健康 | executor 用 `python -` 从 stdin 读取程序，却漏加 `docker run -i/--interactive`，容器 stdin 被关闭后 Python 读取 EOF 并空执行；同时首次 preclaim 误用通用 registration DB 默认路径，而 FC4 实际路径多一层 `manager/` | 原授权永久禁止重放。successor 必须接纳 unchanged DB hashes 和 partial private evidence，使用 fresh evidence namespace；精确传入 FC4 registration/credential container paths；stdin 程序必须以 `--interactive` 传输；result 非空检查必须先于 JSON parse。机器可读 archive manifest regression 固定上述合同 | GUARDED |
| KF-041 | FC4 KF-036 successor / replay-tombstone terminal oracle | successor 使用 `--interactive` 后 recovery CLI 成功、current registration 已释放且审计事件已追加，但执行器因 pairing session 的 `reason` 仍为 `expired` 而停止 | 执行器错误地要求 recovery 改写 immutable replay tombstone 的 reason；产品合同实际要求旧 session 保持 `state=expired, reason=expired`，并由新事件 `expired_first_registration_abandoned / expired_first_pairing_recovery` 记录恢复原因 | 将“墓碑状态/原始原因保持不变”和“恢复动作写入独立审计事件”作为两个正交 postcondition；不得为满足 oracle 改写旧 pairing session。successor 授权永久不可重放；后续只接纳已成功的 DB 终态并补闭合证据。真实 registry regression 同时断言 tombstone reason 与 recovery-event reason | GUARDED |
| KF-042 | FC4 F4:5C pairing-state reset / post-erase NVS oracle | exact NVS region 已成功擦除，但执行器随后 hard reset、重新连接并读回时发现非 `0xFF` 字节，因而在捕获新 handoff 前停止 | `erase-region --after hard-reset` 先启动产品应用；应用在后续 `read-flash` 建链前已初始化 NVS 并生成新的 pairing identity，所以“首次启动后的 NVS 必须全 FF”不是有效擦除证明 | 擦除证明若需要全 FF，必须在应用启动前以 `--after no-reset` 留在 stub/ROM 上下文中读回；一旦应用已启动，则改用“旧 NVS 私有备份完整 + 新 identity 与旧 identity 不同 + 应用未重写 + T1 仍无 current registration”的状态转换证明。已消费授权禁止再次擦除；successor 只接纳新 identity、捕获私有 handoff并恢复 E2E | OPEN |
| KF-043 | FC4 sequential USB Setup Secret capture | F3:50 preclaim 发现先前一次性捕获 helper 将 F4:5C 的 `/dev/cu.usbmodem14201` 和临时输出路径硬编码；若直接复用会打开错误串口或把私密 handoff 写入错误 namespace | 现场 helper 没有进入正式入口、没有把串口和两层板卡身份作为必填执行参数，也没有跨板回归保护 | 用正式 `greenhouse-manager-n3w-setup-secret-capture` 入口替代临时 helper；强制传入串口、expected hardware ID、expected pairing-ID SHA-256 和绝对输出路径；串口打开前验证私有父目录，输出仅允许 mode-0600 独占创建，任何 identity mismatch 均停止且不写文件，stdout 永不输出 pairing ID 或 Setup Secret；CLI 调用链 regression 覆盖成功、错配、不安全目录和禁止覆盖 | GUARDED |
| KF-044 | FC4 sequential handoff delivery / pending TTL | F3:50 多次 live handoff 在传输前 fail-closed；本轮 Epoch6 又因 helper 已产生 pending 后等待新的敏感传输授权而耗尽固定 TTL，私密 handoff未传输 | pending TTL 从首次 hello 固定计算且不因后续 hello 延长；在新 identity 已启动后再做诊断、归档或等待授权，无法保证 transfer、predelivery 和消费余量 | 保留正式双 gate；产生新 identity 前必须完成 source/evidence 归档、敏感传输授权和执行器预置，由执行器监视 exact pending 后立即执行 `pretransfer`、0600 传输、owner/mode 校验、`predelivery` 与原子投递。Epoch7 以 100/98 秒余量通过两 gate并被 inbox 消费；任何余量不足继续 fail-closed | GUARDED |
| KF-045 | FC4 isolated recovery / Manager DB path domains | F3:50 isolated recovery 曾把 Manager container destination 与 host Source path 混用；R2A R29B 又直接在 T1 host 用 Manager 环境变量中的 container SQLite path 打开 DB，得到 `unable to open database file` | container path 与 host path 属于不同 authority domain；环境变量给出的 Manager DB path 不自动存在于 T1 host，host mount Source 也不能冒充 container destination | 写库型 isolated recovery 显式同时绑定 host-source 与 container-destination；运行中 Manager 的只读 DB 查询优先在 exact Manager container 内使用 SQLite `mode=ro` + `PRAGMA query_only=ON`，或先经 Docker mount 做唯一、显式 path translation。R29C 修正后 registration/lifecycle binding PASS | GUARDED |
| KF-046 | FC4 N3-W setup AP discovery / secret-safe serial diagnosis | F3:50 scoped pairing-NVS reset 后操作者按板卡尾号寻找 Wi-Fi，未发现配置热点；诊断过滤器只屏蔽 `GHN3W2` payload，却让另一条含 raw pairing ID 的普通状态日志进入受控工具输出 | exact scoped erase 只覆盖产品配对 NVS；ESPHome Wi-Fi 凭据仍有效，板卡自动连回已保存 STA，因此 fallback AP 按设计不广播。若真正进入 fallback，绑定固件使用通用 SSID `Greenhouse N3-W Setup` 而非 MAC 尾号，`ap_timeout=90s` 表示已有 STA 连不上时延迟启动。串口还存在不带 `GHN3W2` 前缀但含 `pairing_id=` 的身份行 | NVS reset 后先用 secret-safe 状态证明 STA 是否已连接；已连接则禁止要求操作者寻找 AP。只有未连接且 exact fallback marker/SSID 已绑定时才进入 AP 配置。任何串口诊断整行拒绝 `GHN3W2`、`pairing_id=`、setup-secret/password/PSK 类字段，仅发布哈希和长度；补 negative redaction regression 前保持 OPEN | OPEN |
| KF-047 | FC4 exact Manager image / one-shot recovery argv | 第二 expired tombstone successor 已停止 Manager、完成 inspect 与两库备份，但 recovery result 为 0 bytes、stderr 为 greenhouse-manager 对 `python -m ...` 的 `unrecognized arguments`，RC=2 | exact Manager image 自带 `ENTRYPOINT=greenhouse-manager`；executor 直接在 image 名后追加 `python -m ...`，这些 token 成为既有 entrypoint 的参数，而不是新进程。未在停服前 dry-run 证明 one-shot argv/entrypoint | 新增正式 `greenhouse-manager-n3w-exact-image-one-shot`：先精确验证 image ID 与 product Entrypoint，再以 network-none/read-only/cap-drop/no-new-privileges 和显式 `--entrypoint python` 执行 recovery module `--help`；正式 run 使用 exact image ID、同绝对 state-root mount 和 argv tuple，拒绝 tag/entrypoint 漂移、preflight 失败、空 result。定向与 full Manager 回归已通过；仍须 live successor 接纳 unchanged DB/evidence | OPEN |
| KF-048 | FC4 exact-image one-shot / private-state mount authority | KF-047 live successor 的 entrypoint preflight 成功，但 formal runner 在写库前泛化失败；两库未变、第二 tombstone 保留。exact-image read-only probe 证明 UID/GID 999 无法读取 inspect 或两库 | runner 把整个 `0700 root:root` FC4 private root 挂载为 state root，容器身份 999 无法穿越；inspect 又是 `0600 root:root`。registration/credential 实际父目录为 `0700 999:999`，应分别最小挂载。outer runner 还吞掉 inner secret-safe 错误码并错误宣称 `RECOVERY_STARTED=false` | 禁止以 root 绕过。runner 必须解析并验证 exact registration/credential/inspect 路径，分别将两个 DB 父目录同绝对路径 RW 挂载、inspect 文件 RO 挂载并要求其 owner 为 exact runtime UID/GID；停服前用相同 image/UID 做 read/write/private-inspect probe。inner 已启动后的 sanitized failure code 必须保留，outer 不得宣称未启动。补 broad-root 0700、wrong owner、mount allowlist、inner failure propagation 回归后再 live | OPEN |

| KF-049 | FC4 development archive / public-repository safety | current exact-head manual audit 在 public-repository safety 首项即失败，三个公共归档/测试文件共命中 14 个 MAC-shaped board identifiers | 归档材料虽然已隔离 Setup Secret 和 raw readback，却仍把板卡 MAC / USB serial 当作可公开 provenance；manifest regression 还直接固定原始值 | 公共归档仅保留 normalized-lowercase identifier 的 SHA-256 与 raw_exposed=false；原始身份只保留在既有 private evidence；继续以 check_public_repository_safety.py 作为 fail-closed regression guard | GUARDED |
| KF-050 | FC4 boot-session contract / Phase4 generic telemetry | 同一 F3:50 合法重启后 Direct telemetry 被 Manager 持续 `stale_boot_session` 拒绝；R3-E2 窗口 39/39 Direct rejection 均为该码 | Phase4 generic harness 每次 runtime 启动随机生成 64-bit `boot_id`，但正式协议和 Manager replay registry要求该值是节点身份生命周期内持久化单调 session counter；随机值可能低于 durable high-water | 复用 `BootSessionManager` + `NvsBootSessionStore`，由 product component 分配并持久化 `boot_id + seq`；删除 harness random boot/static seq；fresh identity 才允许建立 floor=0，既有 provisioned identity 缺失/corrupt counter 必须 fail closed；Manager high-water 语义不得放宽；Phase4 source/ESP32 compile regression 持续保护 | GUARDED |
| KF-051 | FC4 boot-session repair recovery / pairing-key epoch | BSR-R0/R1 已取得稳定 replay high-water；epoch2 recovery 已落地 durable floor/epoch，但 epoch2 session 过期后不能合法重开；若直接进入 epoch3，旧 Manager `MAX(key_epoch)+1` 又会从现有 key1 只生成 key2，固件按 `credential_generation==pairing_epoch` 且 `key_epoch>=pairing_epoch` 的合同拒绝该 bundle | replay 不确定恢复要求新 key epoch + 高于 high-water 的 session floor；同时旧 recovery surface 不能把既有 durable epoch2 单调推进为 epoch3，Manager key allocator 又把 key epoch 独立绑定到表内 MAX+1，而不是当前 repair pairing generation | PR #331 source guard：firmware 新增 restart-safe `current+1` pairing-epoch successor helper；Manager pairing credential generation 精确绑定 pairing epoch，并为 production key store 按 exact target epoch 单调 stage，允许 key1→key3 且不制造 key2；同 epoch replay/generation rollback、epoch3 successor、key1→key3/no-key2、non-monotonic reject 均有 regression；Manager replay high-water 不得清零/放宽，旧 key epoch 不得复用 | GUARDED |
| KF-052 | FC4 epoch3 repair pairing / inherited NODE_ID rollback | repair pairing 复用既有稳定 NODE_ID 时，只要 credential stage/assembly/commit 后续失败，通用 `rollback_automatic_approval()` 会把这个既有 NODE_ID 当成“本轮新自动分配”处理：关闭 assignment history、把 ACTIVE lease 退役并将 registration NODE_ID 清空 | automatic approval 路径能复用已有 NODE_ID，但 rollback API 没有记录该 NODE_ID 是 inherited 还是 newly allocated，失败语义因此错误复用了 first-registration 的永久保留/退役规则 | PR #331 source guard：pairing session 在 approval 前冻结 `inherited_node_id`；repair rollback 必须证明 registration binding、ACTIVE lease 和 open assignment history 均仍绑定该 NODE_ID，仅把 pairing session 恢复 PENDING并写独立 audit event，不退役 lease、不关闭 history、不清 NODE_ID；fresh first-registration 继续走原 rollback。真实 epoch3 stage-failure regression 精确验证 NODE_ID/lease/history 全部保持 | GUARDED |
| KF-053 | FC4 BSR-R2 Manager exact-image materialization / architecture oracle | R1 pre-materialization 已证明 Spare T1 host 与 Docker server 都是 ARM64，但两者均返回 `aarch64`，执行器却只接受字面值 `arm64`，因此在 source transfer / build 前错误停止 | 把 Linux kernel / Docker server / OCI image 对同一 ARM64 架构族的不同合法字符串表示混成单一字面值 authority；host/server 常见 `aarch64`，OCI image metadata 常见 `arm64` | host/kernel/Docker server gate 必须先把 `arm64|aarch64` 归一为 ARM64 family，再做平台判定；candidate image metadata 与 revision 继续独立精确绑定。R2 已用该规则完成 native ARM64 build、source→image SHA256 binding，并证明 active FC4 stack/container/restart count/compose 全部未变 | GUARDED |
| KF-054 | FC4 BSR-R2 Manager cutover preclaim / macOS zsh shell helper | R1 在 repository/Manager subtree exact rebind 已 PASS 后，`source_sha()` 内同时出现 `command not found: git/shasum/awk`，在任何 T1 SSH、runtime mutation 或 cutover claim 前停止 | macOS zsh 中 `path` 是与 `PATH` 联动的特殊数组参数；helper 使用 `local path="$2"` 后污染函数作用域的命令搜索路径，导致后续外部命令不可解析 | 跨 shell executor 禁止把 `path` 等 shell 特殊参数作为普通局部变量；helper 改用 `source_file`，并将正式执行主体显式置于 `/bin/bash`，增加 local tooling preflight + helper smoke test。R2 已证明 source hash、candidate binding、Spare T1 read-only semantic audit 全部 PASS | GUARDED |
| KF-055 | FC4 F350 helper materialization / macOS awk parser | selected-bundle design 已完成 authority helper blob 绑定，但从 YAML 提取 `esphome.name` 的多行 awk 在 macOS parser 上语法错误，materialization 在复制和构建前停止 | executor 把带复杂 quoting/状态逻辑的 YAML 提取嵌入 awk，且未先做 macOS/BSD awk smoke test | exact authority YAML 的只读字段提取改用 Python，并要求唯一 `esphome.name`；先绑定 blob、再扫描 same-name build。禁止重放旧 awk executor；本轮安全提取 `gh-n3w-repair-epoch-successor` 并证明无 surviving same-name bundle | RESOLVED |
| KF-056 | FC4 F350 offline build / managed component bundle scope | offline Control-A 曾被宽分类器误报为 esptool/CPP failure；真实阻塞先后是 executor 触发 Python dependency install，以及缺少 lock 时 IDF Component Manager 尝试访问 registry。后续产品 manifest 又证明 helper-only bundle 缺少 mDNS/multipart-parser | failure classifier 在编译器未启动前匹配过宽；同时把“同 ESP32-C6/IDF”误当成 managed-component 集合可互换，未以当前 generated manifest 绑定 bundle scope | 按首个真实失败阶段分类，并在任何复制/build 前生成当前 `src/idf_component.yml`，精确比较 direct dependency 名称/版本、IDF、target、lock 和 managed-component tree；helper bundle 只允许服务 helper。注入完整 exact-bound lock/components 后以 `PLATFORMIO_OFFLINE=1` 和网络 fail-closed 构建 | GUARDED |
| KF-057 | FC4 F350 / R2A ESP32-C6 flash-readback oracle | helper app0 写入/readback、boot execution、serial marker、durable NVS 曾被混成单一 oracle；R2A exact-app 取证又出现 `1109232`-byte historical readback window 与 `1108896`-byte exact ESP image 长度不同，末尾 `336` bytes 为 `0xFF` padding | readback window、exact application image、ROM/stub handoff、application boot 和 durable NVS 是不同 evidence domain；把 window length 当 image length或把 readback PASS 当 boot PASS都会制造假结论 | firmware image hash/size 只对 exact image bytes判定；额外 readback padding独立检查并明确标注，不得并入 image size。ESP32-C6 boot 仍要求明确启动动作 + 连续串口观察 + 后续只读语义取证；R20/R20F 将 exact historical image固定为 `1108896` bytes，window尾部 `336` bytes单独验证为 erased padding | GUARDED |
| KF-058 | FC4 F350 / R2A network-fact and socket authority | LAN diagnosis 曾在缺少 topology authority 时误推 Wi-Fi 断开；R2A R33 又从 Broker netns/peer-IP 推断 Manager MQTT socket，得到 0/6 false negative，而 application canonical cursor 仍持续 `source=direct` 前进 | 网络事实与 socket事实被从错误 namespace / 非 authoritative endpoint 推断；单一 discovery 或 peer-IP 推测不能替代目标进程自身 network namespace 的实际 socket authority | 网络 RCA 先绑定 topology；socket classifier 必须进入被判定进程自己的 netns，并把连接与该进程实际配置、解析出的 peer endpoint 精确匹配。R34 在 Manager netns 得到 8/8 exact Broker socket stable，纠正 R33 假阴性 | RESOLVED |
| KF-059 | FC4 F350 repair approval / DynSec target identity recovery | Epoch5 handoff 已通过两次 TTL gate 并被 inbox 原子消费，但 automatic approval 在 DynSec 目标身份冲突处业务层 fail-closed；没有提交有效 credential，事后目标 client 存在而 role 缺失 | 现场 exact target identity 已进入非对称状态；该状态由 pre-existing 对象与 KF-060 rollback ownership 缺陷共同形成的精确前序只能依据现有 source/evidence 推断，不能称为已证明的 state-preserving rollback | 冲突后先保存私有 DynSec 备份，再停用 exact Manager并通过同一 production provisioner 的 `deprovision` 语义最小删除 exact target client/role，禁止清空 DynSec 或触碰非目标身份。Epoch7 已证明 target client/role 重新创建且 credential generation 7 active；现场恢复闭环；后续 source defect 已由 KF-060 的独立 source/test 修复闭环 | RESOLVED |
| KF-060 | Manager DynSec provisioning rollback ownership | exact Manager `DynsecProvisioner.provision()` 曾在 `createRole`/`createClient` 成功返回前设置 `role_started`/`client_started`；若 create 因 pre-existing 对象冲突，异常路径可能删除并非本事务创建的 target 对象。Epoch5 的 `client present / role absent` 与该路径高度吻合 | rollback ownership 曾以“尝试已开始”代替“本事务已成功创建”；因此业务层虽 fail-closed，DynSec rollback 未证明 state-preserving，可能删除 pre-existing role/client | PR #333 已合并 source/test 修复：仅在 create 成功后设置 `role_created`/`client_created`；post-publish 不确定结果使用 `DynsecOutcomeUncertain` 并先 inventory/reconcile，禁止无所有权证明的 destructive rollback。六类 regression 覆盖 pre-existing role/client、仅新 role、旧 role collision、clean target，以及 uncertain applied/not-applied client。exact rebind HEAD `3e38cf74b976e9810a4b87c25dc5364b1d8030c7` 的 13 个 PR workflow 全部 PASS，source merge commit=`18d7975da2fbe60d1b22c2ce7970aba80b13c3ab` | GUARDED |
| KF-061 | FC4 Board-B pairing TTL / completion budget | pending/session TTL wiring 与执行预算曾未形成独立、可证明合同，successor handoff 可能在 pretransfer/predelivery 前因窗口耗尽而 fail-closed | simplified composition 曾让 session TTL 继承 pending 语义，执行器又缺少统一的 admission/ACK completion budget | 已建立独立 pending/session TTL wiring、bounded ACK/deadline 与 timing regression；PR #336 进一步规定 timing floors/successor generation 不再作为 normal product recovery authority，pairing retry 使用 fresh random pairing transaction | GUARDED |
| KF-062 | FC4 Board-B Manager snapshot transport | fresh handoff 后 executor 的 Manager snapshot 子命令在 TTL 计算前失败；旧 adapter 通过 SSH 尾部参数传递多行 Python，远端 command boundary 未被正式 preflight 证明 | 把多行 Python 同时交给 SSH/remote shell/`python -c` 参数解析，transport framing/quoting 不是单一 authority | 正式 adapter 改为 `docker exec -i ... python -` 通过 stdin 传输；runtime DB path、SQLite `mode=ro`/`query_only`、schema、唯一 target/session 与 exact `_snapshot()` parser 必须在 physical claim 前用同一正式命令 PASS | GUARDED |
| KF-063 | FC4 Board-B successor observation | fresh successor handoff 已产生，但第一次 Manager snapshot 仍可能看到 predecessor epoch；旧 executor 将单次旧 epoch 直接判为 mismatch 并消费了 successor physical epoch | Manager session persistence/observer 可见性存在短暂 race，而 executor 缺少 bounded successor-session convergence oracle | 使用同一 KF-062 snapshot adapter 做 identity/hash-bound、monotonic-deadline、TTL-aware bounded polling；仅 predecessor 可作为 transient，wrong hash/NODE_ID/higher epoch/terminal/expiry/deadline 立即 fail-closed；禁止固定 `sleep` 代替 oracle | GUARDED |
| KF-064 | FC4 Board-B serial capture runtime | successor helper 已完成 app0 write/readback 后，helper boot 前 private serial collector 启动失败，正式 capture Python 缺少 `pyserial` | physical preflight 只证明 flash/readback 路径，没有绑定未来正式 capture interpreter 及其 runtime dependency | 固定 absolute capture interpreter；在任何 helper write/claim 前用同一 interpreter 验证 `import serial`、capture script hash 与 off-board PTY capture/timeout/cleanup contract；完整 product-restore flash/readback fallback 也必须 preflight | GUARDED |
| KF-065 | FC4 Board-B filesystem handoff ownership | LAB recovery flow 的 handoff 已通过 timing gate 并原子投递，但 `0600` 文件 owner 未绑定 Manager runtime identity，Manager 无法读取，pairing 停在 pending | delivery contract 只覆盖 mode/atomicity，未覆盖 final owner/readability；root 创建的 private file 与非 root Manager runtime identity 不一致 | PR #336 已把 filesystem Setup Secret inbox 从 normal product architecture 退休为 `LAB_ONLY`，正式产品入口改为 Manager-owned local UDS；LAB path 若保留，必须在 delivery 前绑定 Manager UID/GID、`0600`、same-filesystem atomic rename 与 post-rename readability，禁止用 `0644/0666` 降低保密性规避 | RESOLVED |

| KF-066 | PR #336 C3/C7 repair authorization | 旧数据库中的 durable `repair_authorized=1` 可能继续被 active recovery path 当作 repair correctness authority | 历史持久化兼容字段与当前一次性人工 repair intent 的 authority 边界未完全分离 | active product path 只接受内存态、one-shot、`TTL <= 120s`、`hardware_id + pairing_id` 精确绑定且 Manager restart 失效的 `RepairIntent`；删除 durable bit 的 correctness fallback；fresh unauthorized pairing 不改变 durable state；focused/full regression 禁止恢复 durable authority | GUARDED |
| KF-067 | PR #336 C6/C7 Manager local pairing RPC | Unix stream `recv()` 边界可能被误当作 message boundary；repair downstream exception 又可能返回 Setup Secret import schema，导致 request/response contract 非唯一 | local RPC framing 与 operation-specific response schema 没有形成单一严格 authority | request/response 均限制为 4096 bytes；首个 LF 定义 frame，随后继续读到 EOF 并拒绝 trailing non-whitespace；client send 后执行 `SHUT_WR`；严格校验 response schema；repair exception 始终返回 repair response schema；focused regression 固定这些合同 | GUARDED |
| KF-069 | FC4 R2C4E R6 DynSec active authority | running FC4 Broker 的 active persisted DynSec 被只读解析为已知 2026-08-24 predecessor snapshot；当前 Manager/Provisioning identity 均不在该 active persisted state，Broker 对当前 Manager client-id 的最近可观察判决为 `Not authorized` | active DynSec authority lineage 回退到了 pre-reconciliation state；已证明 product authorization state stale，但更低层究竟是 host-source locator 回退还是 intended source object 被旧内容覆盖仍为 UNKNOWN | mutation 前必须从 running Broker effective config + mount 绑定唯一 active DynSec source；禁止把 `changeIndex` 差异当作纯 metadata 自动接受，也禁止盲目整文件 rewind。bounded repair preclaim 只恢复当前 Manager/Provisioning 所需身份与 role binding、保留其他 identities/ACLs，修复后证明两类 MQTT auth 并冻结新 active baseline | OPEN |
| KF-070 | Manager live recreate / cutover acceptance oracle | 历史 candidate cutover 曾错误要求跨 container `RestartCount 0 -> 1`；2026-09-28 KF-098 live cutover 又暴露三类同域问题：live Manager 有 6 个实际 bind mount，而 current Compose 仅表达 3 个，不能作为 recreate authority；Docker 对默认值存在 `Dns=[]/null`、`OomKillDisable=null/false` 等等价表示差异；candidate postcheck 先立即检查 TCP/47112、再等待 health，触发 readiness race 并自动 rollback | 把 Compose、container lifecycle 元数据和应用 readiness 当成可直接逐字比较的单一 authority；跨 recreate 的 `RestartCount/StartedAt` 也不能按同一 container 语义解释 | recreate 必须由 running container inspect 冻结实际 runtime contract；只归一已证明等价的 Docker 默认表示，其他 drift fail-closed；跨 recreate 使用 container identity + exact target image/runtime contract，不要求 `RestartCount +1`；rollback 后 snapshot 只允许严格验证的 lifecycle reacquire；candidate/rollback 均先等待 bounded health，再检查 47112/47111 listener。PR #493～#496 已把这些规则写入 repository-versioned KF-098 executor，最终 exact cutover PASS | GUARDED |
| KF-098 | N3-W simplified pairing discovery / T1 LAN migration | 未配对节点的 UDP/47111 discovery 已到达 T1，旧 Manager 也正常回包，但 response 中的 `candidate.host` 来自持久化 predecessor LAN IPv4，Board 因此未向当前 T1 发起 HTTP/47112 | `GH_N3W_PAIRING_ADVERTISED_HOST` 作为 durable concrete IPv4 长期保存在 live `manager.env`/旧 Manager runtime，Manager 对 discovery 重复返回旧地址 | `auto` 动态路由选择设计、source repair、exact Manager artifact、T1 live cutover 和真实 Board acceptance 全部 PASS。实机闭环证明：Board discovery 到达 T1；response host 精确等于当前 route-selected T1 IPv4 且与 predecessor stale value 不同；Board 随即向当前 T1 发起 TCP/47112 并完成连接；Manager 返回 `gh.pair.simple-hello-result/1`、`status=rejected`、`reason=repair_intent_required`、`transaction_disposition=continue`，随后 `/v2/pairing/begin` 被 403 拒绝，符合“已有 identity 未获 fresh one-shot repair intent 时不得覆盖 durable state”的安全边界。identity repair 继续作为后续独立 gate，不再阻塞 KF-098。 | GUARDED |
| KF-099 | N3-W simplified pairing rejected-hello control flow | 真实 Board 在 hello 得到 `status=rejected`、`reason=repair_intent_required`、`transaction_disposition=continue` 后仍立即请求 `/v2/pairing/begin`，Manager 随后 403 `setup_secret_unavailable` | Board client 把所有 wire-level `continue` 都等同为“立即继续 begin”，没有同时区分 hello `status`；因此被拒绝但可重试的 transaction 被错误推进到 begin | PR #500 已合并（merge `c578bcb2e31f50771b6b08c231704da6bf36b729`，14/14 CI PASS），将本地 hello 结果拆为 `PROCEED/WAIT/RENEW`：非 rejected 的 continue 才能进入 begin；`rejected + continue` 保留 pairing_id、返回 NOT_READY 并进入既有 bounded retry；terminal expired/replay 仍 renew。exact repaired firmware 已写入 Board B；90 s 实机被动验证观察到 18 次目标 hello、18 个不同 nonce、单一 pairing_id、18 次 `repair_intent_required`、零 `/v2/pairing/begin`，且 client capture 完整、Manager 连续、registration/credential target state 前后不变。未授权 repair；Manager one-shot repair security boundary 不变。 | GUARDED |
| KF-100 | T1 Broker certificate lifecycle | 当前生产 Broker TLS server certificate 有固定寿命，原系统没有定期检查、自动同 CA 续签、single-file bind 生效验证和失败回退 owner | 证书生成/部署与后续生命周期分离，原有 systemd 未建立证书生命周期状态机 | PR #506 建立 expiry audit、60 天续签窗口、同 FC4 CA + 同 server key 的 V1 续签、失败恢复旧证书并验证；随后完成 CA 私钥 authority、生产预检、exact 安装、first audit、timer enablement、current-boot activation。2026-09-30 首次真实 scheduled trigger 于 00:51:14 CST 成功，00:51:15 CST durable status 刷新，server/FC4 CA/System CA 均 HEALTHY，renewal_attempted=false，Broker/TLS/cert/key 连续性保持，下一次 timer 已调度。真实 leaf renewal 已由 2026-09-30 隔离 T1 短寿命证书实验完成；FC4 CA 年龄到期换代按产品生命周期决策 CLOSED_NOT_PLANNED，仍保留到期监控与 CA 丢失/泄露/疑似失陷等异常事件的重新开启条件；System CA 仍为独立生命周期域。 | GUARDED |
| KF-071 | FC4 R2C4E R6 / R2B / R2A current-runtime and endpoint authority classifier | read-only R6B 曾把 stopped historical rollback Manager 当 current；R2B V4 曾用静态 runtime comparator / 不完整 mounts；R2A R29 又按 image/command 是否含 `mosquitto` 猜 current Broker，因 candidate count 假阻塞 | authority classifier 过度依赖名称、镜像文本、冻结旧常量或不完整 mount scope，没有从 current runtime 自身配置和实际 network binding 建立唯一 authority | current Manager 继续绑定 exact successor + running state + revision + rootfs mode + Compose identity + volumes/secrets；current Broker 由 live Manager 的 MQTT host/port → Manager-netns DNS → Docker network IP/alias → listener corroboration 绑定，禁止按 image/container 名 heuristics 选择。R29C/R30 用该规则得到唯一 Broker authority | OPEN |
| KF-072 | FC4 R2C4E R6 / R2B evidence and execution-state serialization | authority 不可达时曾把未观测事实写成 `false`；R2B `-03` 又在执行通道 safety guard 阻断后拿不到 V4 stdout/stderr，无法证明脚本是否实际开始 | executor/oracle 把 evidence absence 折叠成 boolean negative；execution channel 又缺少独立 exactly-once transport claim 和 durable completion evidence | 强制 observed-true / observed-false / UNKNOWN-or-UNPROVEN 三态；执行是否启动不可证明时必须保持 UNKNOWN；live executor 外层使用原子 transport-side claim、durable stdout/stderr 与 exit-code，claim 一旦存在即永久禁止同 authorization 重放，只允许只读恢复状态/日志；UNKNOWN 永远不得满足 PASS gate | OPEN |


| KF-073 | FC4 Board-C setup-secret capture executor | Opening pySerial directly can toggle RTS/DTR and reset an ESP32-C6 during first-registration capture | pySerial applies control-line state during constructor/open; prior test doubles did not model line transitions | Construct the serial object closed, set `rtscts=false`, `dsrdtr=false`, DTR/RTS deasserted before a single open; require explicit live-risk acknowledgement; never claim no-reset proof; regression tests assert pre-open state, zero-open fail-closed guards, and at-most-one open | SOURCE_GUARDED_PHYSICAL_VALIDATION_PENDING |


| KF-074 | PHYSICAL_HARNESS | FC4 Board-C P9 Setup-Secret physical recapture consumed by HARDWARE_ID_BINDING_MISMATCH | Capture supplied `--expected-hardware-id` from an independent static literal instead of the R4 automatic-approval rollback tombstone-derived durable Board-C authority; pairing hash lineage was correct and product identity drift was not proven | Board-C P9 uses one source-owned durable hardware authority for passive USB equality and downstream capture; independent/static overrides are rejected; authority or USB mismatch stops before CLAIM/serial open; durable-to-capture and pairing continuity are regression-tested; raw identities remain private and consumed authorization is non-replayable | GUARDED |
| KF-075 | N3-W R2B existing-identity MQTT credential recovery | 已注册节点板端 durable credential state 丢失后，Manager 仍保留 stable NODE_ID + active MQTT credential，但 ordinary pairing 只能停在 `credential_recovery_required`，缺少产品级 recovery 入口 | MQTT credential recovery lifecycle 已存在但未接入 Manager-owned pairing authorization/provisioning 产品路径 | PR #350：新增 exact hardware+pairing bounded credential-recovery authorization；保留 stable NODE_ID；仅 stage `active+1` MQTT generation；复用 active N3-W application key；recovery 只能读取既有 SYSTEM_PEER_KEY，不得创建/旋转；Board durable persist + final receipt 前不得改 Broker；receipt 后仅替换既有 client password；partial external commit 必须 fail-closed/reconcile；focused/full CI guard。2026-09-02 Board B live recovery 已以独立授权完成 generation 1→2，application-key epoch 1 与 peer-trust generation 1 保持，Broker `changeIndex` 30→31 且非目标状态不变；post-closure Manager/Broker audit 与 Direct telemetry / pairing-quiescence adjudication PASS | GUARDED |
| KF-076 | Assistant / GitHub connector authority | `Ready for review` 自动转换因 connector 查询不存在的 `Repository.fullDatabaseId` 字段失败；用户手动转换后 read-back 正常；PR #350 merge 后 commit-workflow wrapper 又返回空集合，而同一 merge SHA 的 push workflow/check-runs 实际存在并运行 | connector response GraphQL schema 与 wrapper event scope 不完整：前者引用当前 GitHub schema 不支持的字段，后者只覆盖 pull-request-triggered runs，不能作为 post-merge workflow 唯一 authority | connector mutation 返回错误后必须重新 read-back `draft/state/merged/head_sha`；post-merge CI 必须读取 merge SHA 的 push workflow/check-runs，禁止把 PR-only wrapper 空结果解释为“没有 CI”；tooling failure 与 repository/source/CI/product failure 分开分类 | OPEN |
| KF-077 | R2B KF-075 candidate/live Git blob proof | exact source 与 candidate 实际正确，但 V4 自定义 blob proof 把 KF-075 module 判为 SHA mismatch 并在 build 后、cutover 前停止 | 自定义 Git blob SHA-1 framing 使用了 literal `\\0` 字节序列而不是 Git 对象头所需的 NUL (`\0`) | source/candidate/live proof 优先使用 `git rev-parse` / `git hash-object`；必须自行计算时只允许 `sha1(b"blob "+len+b"\0"+content)` 的 canonical framing，并先跑已知向量 self-test；修复后的 candidate/live proof 与 V5 deployment 均 PASS | GUARDED |
| KF-078 | Mac/T1 live deployment executor transport | 2026-09-26 B1 exact-source staging 多轮 host-only 执行器提前退出：多行路径依赖 word-splitting 导致 git archive 空包且缺少 pipefail；交互 T1 target 未可靠绑定并出现本机代理 127.0.0.1:7890；外层 bash heredoc 与内部 SSH 共用 stdin，SSH 消耗后续脚本；随后 extensionless executable 的 importlib spec 无 loader。2026-11-26 R8V13-07 U4 Pin Refresh 又出现 streamed Python executor 缺少产品模块导入路径，首个 import 报 ModuleNotFoundError: n3w_t1_core_updater_ha_ipc；失败发生在 Release Pin 原子写入及 INSTALL intent 之前 | live executor 的 stdin owner、shell 方言、路径解析、Python loader 和产品依赖路径没有统一、可机器验证的执行合同；本次 U4 executor 虽已验证 live recovery pyz SHA，却未在导入产品模块前将该 pyz 加入 sys.path | live deployment 使用 repository-versioned executor 或短阶段命令；固定 /bin/bash + set -euo pipefail；路径集合用数组；SSH stdin owner 明确；T1 target 先做 host identity preflight；source staging 先核对 exact HEAD/tree/blob，再逐文件 hash readback；extensionless executable 使用已验证的 runpy.run_path()/SourceFileLoader。对 recovery pyz：必须先核对 exact SHA，再将该 pyz 加入 sys.path，之后才允许导入产品模块；U4 Pin Refresh 与 Install Reentry 回归均断言 hash-check → path-insert → first-import 顺序，并纳入 R8 focused CI。U4 修复已 CI PASS，Install Reentry 次序补强随本次 CI 验证；physical retry 尚未执行，KF 继续 OPEN，直到可重复的 Mac→SSH/runtime regression 与实机复验闭环 | OPEN |
| KF-079 | R2B V4/V5 source authority transport | V4 `-04` 在 PRECLAIM 因 T1→GitHub TLS 失败停止，且现场 T1 长期难以稳定访问 GitHub | live deployment 把 exact source authority 建立在 T1→GitHub 网络可达性上，网络故障被放在 critical execution path | Mac materialize frozen exact HEAD/tree/blob 后生成固定 SHA/size 的 durable Git bundle，经 direct-LAN 推送 T1；T1 只用本地 bundle 完成 SHA/size、bundle、HEAD/tree/blob 离线证明；V5 删除 GitHub source dependency，最终 Manager deployment PASS | GUARDED |
| KF-080 | R2B source-authority artifact lifecycle | 第一份已验证 bundle 位于 cleanup-controlled temp dir，阶段退出后消失；重新 durable materialize 后，T1 final path 又被第一份历史 bundle 占用 | authoritative artifact 生命周期未与 temporary workspace 隔离，且 final path 缺少 provenance-aware existing-artifact classifier | source authority 必须直接写入 durable root，并在 temp cleanup 后再次证明 SHA/size；远端 final/incoming artifact 先只读分类，unknown mismatch 禁止覆盖；只有精确命中已冻结 historical SHA/size 才允许原子归档，再以 incoming→SHA/size→promote 流程替换；历史归档与新 durable artifact 都做 post-cleanup binding | GUARDED |
| KF-081 | R2B V5 offline bundle PRECLAIM | V5 第一版虽通过 transformer、字符串 guard 与 `bash -n`，但 `git bundle verify` 在普通目录调用会报 `need a repository to verify a bundle` | static syntax/text checks 没有覆盖 Git CLI 的 repository-context 运行语义前置条件 | 使用临时 bare repository 执行 `git -C <verify-root> bundle verify <bundle>`；transformer self-test 必须真实创建 temporary repo/bundle 验证 CLI semantics，不能只检查字符串；V5（第二版）修复后固定 SHA 部署并完整 PASS | GUARDED |
| KF-082 | R2B Board B recovery executor / post-closure oracle | live mutation executor 的前三个 revision 均在 claim 前假阻塞：先把 generation-1 Broker reconstruction plan SHA 错当 generation-2 recovery plan authority，随后对已归一化 PASS 布尔再次反转，并把期望为 false 的 raw `retired/repair_authorized` 状态直接送入 `all(true)`；首个 post-closure verifier 又把整个串口窗口中任意 pairing marker 直接当成 current live pairing | executor 混淆 historical/fresh generation authority、raw-state 与 normalized-PASS 语义，并使用无 stabilization 的 whole-window serial absence oracle | generation-2 recovery plan 只绑定 fresh generation/identity/ACL 语义；每个 precondition 先归一为正向 PASS 布尔再只做一次 conjunction，并对实际 observed pre-state 做 synthetic dry-run；claim 前失败不得消费授权。post-closure 串口必须先 stabilization/drain，再用独立 authoritative quiescence window，同时要求 Direct telemetry 连续成功；V1R4 recovery 与后续 20s+50s adjudication 均 PASS | GUARDED |
| KF-083 | R2A Board A runtime system namespace | stable NODE_ID 与 transport/auth 正常，但 Board A 以 predecessor system namespace 发布 QoS1 telemetry；current Broker/DynSec 只允许 current namespace，因此旧 namespace publish 被拒绝 | Board runtime state 持久化了 stale previous-system namespace；不是 current NODE_ID 错误、不是 Manager current system_id 错误，也未证明为固件/产品回归 | 禁止通过放宽旧 namespace ACL 或修改 Manager system identity规避。执行 scoped Board runtime peer/broker state invalidation、恢复 exact product app，再走 normal fresh pairing bootstrap + existing-identity credential recovery；随后必须以 current-system QoS1 PUBACK、Broker→Manager fan-out、canonical telemetry/availability 输出闭环。Board A 已以 9/9 current QoS1 + 9/9 Direct→canonical 周期物理复验 PASS；`PRODUCT_REGRESSION_PROVEN=false` | RESOLVED |
| KF-084 | R2A exact product firmware rebuild reproducibility | 同一冻结 Board firmware source 的独立 rebuild 产生不同 SHA-256，且均不等于历史已验证 exact physical artifact；历史 exact artifact仍可通过 readback 精确绑定 | TBD；已观察到 build byte non-reproducibility，但尚未证明具体 toolchain/timestamp/archive/order 或其他非确定性来源 | historical exact physical artifact与重新构建 artifact 必须分开记 authority；不得用“同 source rebuild”替换 historical exact artifact。后续需要冻结 toolchain/provenance，并增加 two-clean-build byte reproducibility gate；在根因和机器 guard闭环前保持 OPEN | OPEN |
| KF-085 | R2B Board B Broker observability | host-side candidate config could be visible at Docker-inspect source pathname while the running Broker still saw another bound inode; a later exact-container write was rejected even though `test -w` returned success | executor treated Docker inspect source pathname identity and pathname permission tests as sufficient mutation authority for a running single-file bind mount; read-only audit proved host pathname vs live mount inode split and `Mounts[].RW=false` / live `ro` mount | classify authority with Docker inspect + running process mount namespace + container-visible dev/inode/hash; never rename/replace a host pathname already bind-mounted into a running container; require mount `RW=true` and live mount options before write; `test -w` is auxiliary only; if live mount is RO, use read-only evidence or separately authorized staging/recreate; observability failure must not be promoted to product failure | RESOLVED |
| KF-086 | R2B Manager state read-only verification | verifier enumerated/guessed SQLite authority, could require `credential_assignments` from the pairing DB, and could demand raw private identity even when frozen public-safe hashes plus unique live registration/credential bindings were sufficient | verifier did not bind live Manager Settings and owner-specific DB/lifecycle authority before schema/identity checks; pairing/registration and credential lifecycle were conflated | bind exact running Manager first; resolve configured pairing DB and `GH_N3W_CREDENTIAL_LIFECYCLE_DB_PATH` separately; validate each schema against its owning component; never require `credential_assignments` in pairing DB; use exact-container read-only SQLite or proven path translation; prefer frozen SHA-256 identity authority when it proves the required continuity/uniqueness; ambiguity/hash mismatch stays fail-closed; harness-oracle failure is not product failure | RESOLVED |
| KF-087 | N3-W Board B real-world failover / physical firmware binding | `esphome upload` 完成，但实板仍运行 predecessor 诊断格式，未体现 exact source HEAD 已存在的新字段 | 物理上传路径没有建立 exact source→fresh build artifact→flashed board 绑定；现场行为与 stale worktree build artifact 一致 | 物理 gate 固定 `SOURCE_SHA → fresh disposable build → binary semantic markers → ELF/BIN SHA256 → 从同一 artifact 上传 → post-flash runtime marker`；不得把 `upload PASS` 当作 source-to-board 证明 | RESOLVED |
| KF-088 | N3-W Board B real-world failover / reset harness | 一次受控 RESET/EN 后 USB 重新枚举、应用 telemetry/日志消失，但 ROM 通信可用；strap 证明 reset 窗口 GPIO9 曾采样为 LOW，随后恢复 HIGH | TBD；已证明根因类别为 reset 窗口 GPIO9 瞬时 LOW，但尚不能唯一归因于按钮、USB host、自动下载电路、外部负载、上拉或固件 | 不把该 controlled-reset procedure 当作通用产品 reboot oracle；严格区分 ROM Download Mode 与应用/Wi-Fi/MQTT 故障；状态保留时优先 no-reset/no-stub ROM read 判别；正常 full power-cycle 已证明可恢复 | OPEN |
| KF-090 | N3-W physical target binding / board-targeted mutation | Board-targeted schema-v4 deployment initially stopped before mutation because the executor compared the operator-confirmed physical target against an inverted historical A/B identity mapping | Historical A/B identity mapping authority was wrong; USB port/history cannot establish current board identity | Any board-targeted mutation must first stop for explicit operator target/connection confirmation; pending human action is `STOP_PENDING_OPERATOR`, not FAIL; after confirmation perform fresh ROM silicon identity verification before any write; USB port is locator only; any identity mismatch stops before mutation | GUARDED |
| KF-089 | N3-W provisioned cold-boot Relay / Manager Relay ingress | 已配网节点在 Wi-Fi 不可用条件下冷启动时最初无法启动 Relay-capable runtime；修复 startup gate 后，板侧 Relay 链已证明，但 T1 Manager 仍未接受 Relay telemetry | 同一产品路线存在两个已证明的顺序缺陷：① startup gate 在 ESP-NOW/runtime 启动前要求 `wifi_connected()`；② Manager Dynamic Security source/live role 在 default subscribe/client-receive deny 下缺少 exact Relay ingress 的 `subscribePattern`、`publishClientReceive`、`unsubscribePattern` allow | startup-gate source repair 已合并并物理证明；PR #400 exact least-privilege ACL source contract + ID24 live ACL repair PASS；ID25 单次 Manager restart 后 Direct/Relay subscription request 均观察到且 DynSec 不变；ID26 以 10s Board-B-off 零基线 + 384s 单次 fresh Relay window 得到 38 accepted / 0 rejected / 0 duplicate / 1 unique route，`KF089_END_TO_END_RELAY_TELEMETRY=PROVEN`。禁止 broad `ingress/gateway/#` grant；full custom radio ownership 继续 deferred | GUARDED |
| KF-092 | N3-W Relay MAC delivery feedback / path hysteresis | Relay encrypted-unicast 的异步 MAC delivery completion 一度没有正确进入 `LocalPathController` 的 Relay failure hysteresis，可能让路径状态与真实链路结果脱节 | delivery feedback source 与 path controller 状态机断链 | PR #411/#410-412 路线完成 source repair、host/CI/physical closure；只有当前 authenticated Relay destination 的真实 async completion 才改变 hysteresis，同步 `esp_now_send()==ESP_OK` 仅表示 submit accepted。项目 route status 保持 `CLOSED_PASS`，不得因后续 latency/radio ownership 问题重开 | GUARDED |
| KF-093 | N3-W Direct -> Relay transition / watchdog | Direct Wi-Fi 消失时曾在 telemetry 返回后约网络 timeout 窗口触发 `TASK_WDT`，污染 failover 时延与 same-boot 证据 | physical harness 使用同步 ESP-IDF MQTT publish，且 INFO log 默认转发 MQTT；Wi-Fi 消失时日志路径可同步阻塞 ESPHome main loop | PR #421 增加 RTC breadcrumb；source forensic 证明同步 MQTT/log 路径；PR #423 设置 `idf_send_async: true` + `log_topic: null`；fresh physical retest 证明 `TASK_WDT_REPRODUCED=false`、same-boot Direct -> Relay 成立。CI 持续检查 watchdog breadcrumb 与 harness MQTT contract | GUARDED |
| KF-094 | N3-W single-radio Direct/Relay failover | same-boot Direct -> Relay 曾出现约 110 s Manager-visible blackout；Relay encrypted unicast 捕获 `current_channel=5`、`peer_channel=11`、raw `12397/ESP_ERR_ESPNOW_CHAN`，两次失败后触发 Relay -> Discovery | ESPHome Wi-Fi STA reconnect/scanning 与 N3-W Relay/Discovery 同时拥有同一 ESP32-C6 2.4 GHz radio 的信道控制权 | PR #422 增加 current/peer channel observability；PR #424 引入 `DIRECT_WIFI/RELAY_ESPNOW/DIRECT_PROBE` ownership；PR #425 exact artifact 已上板，fresh same-boot Direct -> Relay 功能 PASS，Manager-visible 初始 gap 降至约 30.034 s、无非预期重启。该物理窗未包含 post-fix `n3w_u` / current-peer-channel oracle，因此不能宣称历史 `ESP_ERR_ESPNOW_CHAN` 已被物理证明彻底消失；在补足低层 oracle / 完整往返验收前保持 OPEN | OPEN |
| KF-095 | N3-W Direct failback / post-Accept channel commit | PR #424 review 发现：Direct recovery 可能先把逻辑 path 切为 `DIRECT`，随后 concrete channel restore 失败，留下 `DIRECT + DIRECT_PROBE` 并持续拒绝 telemetry；同时 Accept 后进入 RelayActive 前缺少明确 Relay channel fixation ordering | logical state commit 早于 concrete radio restore；Challenge/Accept 后 channel/peer/state commit 顺序不够事务化 | PR #425 改为 concrete Direct restore 成功后才 commit `DIRECT`，失败时保留 Relay/Discovery 并重置 recovery hysteresis；Challenge 使用已独占固定信道；Accept 后先 set Relay channel，再 install encrypted peer，再 commit RelayActive。host/source contract、ESP32-C6 builds、post-merge CI PASS；exact artifact 已部署且 Direct -> Relay same-boot / Relay acceptance PASS。Relay -> Direct failback 尚未执行，因此完整往返物理闭环仍待后续 gate | GUARDED |
| KF-096 | N3-W Relay steady-state / Direct recovery / failback liveness | 历史 PR #425/早期 PR #437 路线曾出现周期性 Direct-recovery probe 黑窗，后续 exact artifact 又暴露 NO_RELAY Wi-Fi 恢复窗口不足：ESPHome 2026.4.3 合法路径可顺序消耗 31 s scan + 46 s connect，而旧 N3-W ownership deadline 会提前打断恢复 | N3-W 恢复调度与业务 telemetry 共用单射频；旧 NO_RELAY budget 不覆盖完整上游 reconnect fallback，同时健康 Relay 又不能无限延长 Direct 探测占用 | 当前 exact candidate `4270f24a92a87dd5239d781ebba624c2f34b7fc2` 使用 NO_RELAY Wi-Fi=85 s、NO_RELAY absolute=120 s、MQTT=25 s、confirm=5 s，HEALTHY_RELAY absolute 保持 30 s；Option B bounded FIFO 在无真实业务传输机会时暂存 telemetry，Relay 单播保持 MAC completion ownership。11/11 CI PASS；artifact `10619047221` 已独立绑定并部署。两轮 same-boot 实机均完成 Direct -> Relay -> 600 s Relay -> Direct：两轮 Relay 600 s 均 missing=0，最大间隔分别 32.584 s / 32.451 s 且随后有序补发；两轮 Relay -> Direct 均 missing=0；两轮 Direct -> Relay 分别缺失 seq 73 与 seq 815-817，证明边界损失是可重复产品特征，但按当前 latest-state/one-attempt 契约允许。 | GUARDED |
| KF-097 | T1 Broker / customer-LAN portability | T1 换网后 Broker 因具体 LAN IPv4 publication 无法启动；wildcard 修复后又发现 host-local Docker source 可绕过仅位于 `DOCKER-USER` 的 guard；reboot preparation 进一步发现 guard/activation 虽 active 但未 enabled | 依次确认三类根因：① publication 绑定具体 LAN IPv4；② `DOCKER-USER` 只覆盖 forwarded/DNAT path，host-local `INPUT`/`docker-proxy` path 未覆盖；③ systemd unit 安装流程缺少持久化 `enable` 步骤 | PR #475 冻结 IPv4 wildcard publication；PR #478 R5 使用 DOCKER-USER + INPUT 双第一位 anchor 和共享 fail-closed chain，loopback 常驻允许、eth0 只允许 NetworkManager 当前唯一 subnet，其余 DROP；focused R2 source review PASS。T1 已完成 R4→R5 migration、Manager loopback TLS、trusted-LAN 正向、Docker-bridge host-local 非可信负向、reload 幂等/foreign-state preservation、真实 NetworkManager reapply、真实 link down/up fail-closed/restoration。systemd persistence installer 已进入仓库并由 regression 禁止 `enable --now`/start/stop/restart 副作用；真实 host reboot 已证明 Docker→guard→activation 顺序、dispatcher 执行、Broker/Manager/8883 恢复。PR #478 final source/live closure PASS，blocker=0。external-untrusted-eth0 physical negative 仍 NOT_PROVEN；B2 stable hostname/TLS identity 与 B3 已配网节点 literal-IP migration 独立保持 OPEN/out-of-scope | GUARDED |

| KF-143 | T1 Core Stack OTA V1.3 / Home Assistant U3→U4 predecessor material binding | production PREPARE 创建的 `current_image_identity` 只有 `runtime_image_id + platform`，但 U4 `prepared_image_materials()` 旧校验无条件要求不存在的 `portable_identity_sha256`，导致 exact schema-v2 authority 可成功签发而 `--resume-pending` 在 U3 返回 `RECOVERY_STARTUP_NEEDS_REVIEW`，无法持久化 U4 | admission 与 U4 transaction validator 的 identity 合同不一致；旧 validator 把可选、未由 production admission 保存的 portable identity 当成必填历史 authority | PR #824 source fix `a758239642f7cd54296548ae8b07a0d8cdc5f479` 改为“字段存在才强制精确匹配”，缺失时仍以刚完整解析并与 live predecessor 验证的 archive identity 为准；回归 `c702dda43780892d477bc1a10141d98abc0d8229` 同时覆盖 production-shaped identity 与显式 mismatch fail-closed；19 applicable CI SUCCESS、2 expected SKIPPED，exact recovery artifact `14795440698` 已闭合。live updater patch `N3W_T1_V1_3_U4_IDENTITY_PATCH_20261123_01` PASS 后，fresh schema-v2 acceptance `N3W_T1_V1_3_SCHEMA_V2_PREPARE_U3_TO_U4_20261123_02` 在同一事务上成功返回 `READY_TO_INSTALL` 并持久化 ACTIVE `U4_READY_TO_INSTALL`；target/predecessor prepared materials 均 exact，target 10.0 未加载、无 install authority、HA/Manager/Broker 健康。该缺陷的 source/test/package/live 路线已闭环；后续 R8 正常/回滚/断电代表性验收继续覆盖此合同，失败时应新建 KF，不重开已证实的原缺陷 | GUARDED |
| KF-144 | T1 Core Stack OTA V1.3 / Home Assistant predecessor acceptance observer activation | R8 spare T1 在 U5 schema-v3 install revalidation 中出现 `ha_usb_predecessor_acceptance_baseline_unavailable`；live 诊断证明 HA monitoring 未激活、legacy Manager 无 self-test publisher、自然 replay 遥测陈旧，导致 acceptance baseline 结构性不可达 | recovery package 只生成 candidate monitoring 资产但旧流程没有在业务 HA 事务前激活；旧 check 还允许 `natural_only` false-ready | source repair `1fbe674e...` + 22/22 CI SUCCESS；live repair gate `N3W_T1_V1_3_KF144_LIVE_REPAIR_20261123_01` 已完成 A→D：repaired updater patch PASS、旧 U4 failure 安全退休为 ROLLED_BACK、Manager successor Generic V2 COMMITTED/HEALTHY、candidate monitoring activation PASS、正式 Manager→Broker→HA self-test PASS，proof SHA256=`5a0ea713...`；HA/Broker image identity 保持冻结值，fresh HA PREPARE 尚未执行 | GUARDED |
| KF-145 | T1 Core Stack OTA V1.3 / KF-144 live-repair operator executor Phase B ordering | 首次 live-repair executor 在 Phase A patch 后保持 recovery retry timer inactive，导致 `--retire-precutover-failure` 在进入事务退休前返回 `PRE_CUTOVER_FAILURE_NOT_RETIRED` | retirement 的 `capture_start_binding() → require_recovery_install()` 明确要求 recovery retry timer enabled+active；属于 executor 顺序冲突而非产品事务漂移 | bounded resume 在原授权下先重新证明 post-Phase-A exact state，再保持 timer/socket armed 执行 retirement；Phase B 最终 PASS，旧 U4 事务安全变为 ROLLED_BACK，install authority 删除；后续 executor 固定 retirement 前 control plane armed | GUARDED |
| KF-146 | T1 Core Stack OTA V1.3 / KF-144 live-repair Manager post-apply image-ID oracle | Generic V2 Manager apply 已 PASS/COMMITTED，但 private resume executor 错把 package config digest `954707...` 当作必须等于 Docker host-local Id，因现场 runtime Id `c4bcb...` 不同而 false STOP | 产品正式合同使用 portable image identity（exact archive/tag/platform + config semantics + rootfs diff IDs）；回归 `test_classic_archive_accepts_different_host_local_dot_id` 明确允许 host-local Id 不同 | fresh read-only closure 已证明 transaction COMMITTED、runtime_class=TARGET_BOUND_RUNNING、health_state=HEALTHY、exact tar portable identity VERIFIED 且 verifier runtime Id 与 transaction/live runtime 都为 `c4bcb...`；Phase C 未重放，后续 executor 禁止 config-digest==runtime-Id oracle | GUARDED |
| KF-147 | T1 Core Stack OTA V1.3 / candidate activation package-entry executor misuse | Phase C closure PASS 后，Phase D preflight 从 installed `/opt/.../ha-recovery.pyz` 启动，`_verified_package()` 因父目录不是完整 recovery artifact package 而返回 `ha_recovery_install_file_set_invalid` | candidate activation CLI 将 executing pyz parent 作为 package root，必须从 exact staged recovery artifact 目录执行；installed runtime pyz 只适用于普通 recovery CLI，不满足 package-aware action 文件集合同 | Phase-D resume 改用 preserved exact staged package entrypoint，重新证明 Phase C closure 和 staged manifest `ef8e040f...` 后，candidate preflight PASS、candidate runtime activation PASS、Manager→Broker→HA self-test PASS，proof SHA256=`5a0ea713...`；remote staging 成功清理 | GUARDED |
| KF-148 | T1 Core Stack OTA V1.3 / fresh PREPARE post-activation runtime oracle misuse | fresh 10.4→10.0 PREPARE-only executor stopped in read-only preflight with `ha_recovery_candidate_compose_template_drift` before candidate materialization or fresh transaction creation | executor called `check_candidate_activation()` even though Phase D had already activated the candidate compose. That function intentionally accepts only the ordinary pre-activation Compose template and rejects any existing `GH_N3W_T1_OTA_*` manager settings. An already-active candidate runtime therefore cannot be re-validated with the pre-activation generator | no product/USB/transaction mutation occurred. Future post-activation preflight must prove exact active candidate compose/env/monitoring payload, frozen runtime image identities, Manager self-test capability and a fresh Manager→Broker→HA monitoring self-test. Do not re-run candidate activation and do not replay the failed executor | EXECUTOR_POST_ACTIVATION_ORACLE_REPAIR_READY_FRESH_PREPARE_PENDING |
| KF-149 | T1 Core Stack OTA V1.3 / fresh PREPARE active Compose path oracle misuse | Resume 02 stopped in post-activation read-only preflight with `active_candidate_compose_not_exact` and `active_sha256=null` before candidate materialization or fresh transaction creation | private executor hard-coded `/opt/HomeAssistant/infra/n3w-t1/production/docker-compose.fresh.yml` as the live Compose path, but product source authority imports `COMPOSE=Path("/etc/n3wfc4/docker-compose.yml")` from `n3w_t1_core_updater_common.py`; the former is source-template ancestry, not the active runtime file | no product/USB/transaction mutation occurred. Resume must validate the exact candidate payload against `/etc/n3wfc4/docker-compose.yml`; manager terminal-state verification must use the product V2 reader/semantic fields rather than an unproven canonical-hash oracle. Do not replay Resume 02 | EXECUTOR_ACTIVE_COMPOSE_PATH_REPAIR_READY_FRESH_PREPARE_PENDING |
| KF-150 | T1 Core Stack OTA V1.3 / fresh PREPARE post-activation candidate byte-equality oracle misuse | Resume 03 used the correct active Compose path but stopped read-only with `active_candidate_compose_not_exact`: live SHA `6cd522b5...` vs package candidate SHA `c6381d8c...` | product `activate_candidate_runtime()` does not copy package `ha-ota-candidate.compose.yml` into the live path. It reads the then-current active Compose, computes `_candidate_compose(original)`, writes that derived payload, then validates rendered runtime semantics. The recovery package candidate was built from repository `BASE_COMPOSE`, so byte equality with the post-Manager-successor live candidate is not a product contract | no fresh materialization/transaction/USB mutation occurred. Post-activation preflight must validate the rendered candidate semantic delta, exact runtime images/version binding and fresh Manager→Broker→HA self-test; capture the current live Compose SHA only as an immutability witness through PREPARE. Do not replay Resume 03 | EXECUTOR_POST_ACTIVATION_SEMANTIC_ORACLE_REPAIR_READY_FRESH_PREPARE_PENDING |
| KF-151 | T1 Core Stack OTA V1.3 / fresh PREPARE Manager transaction field-path + diagnostic collision | Resume 04 reached the Manager terminal-state preflight but the private executor checked nonexistent top-level `g["target_image_ref"]`; the resulting STOP then crashed because diagnostic `status=` collided with `emit(phase,status,...)`, producing `TypeError: emit() got multiple values for argument 'status'` | Generic V2 source stores the target as nested `tx["target"]=target.public()`; the correct field is `tx["target"]["target_image_ref"]`. The product transaction was not mutated by this read-only check. Diagnostic emission must namespace arbitrary details so field names cannot collide with protocol keys | Resume 05 corrected the nested target lookup and collision-safe diagnostics, then completed post-activation preflight, fresh candidate materialization, fresh U1, prepare authority, U2/U3 and exact U4 with target/predecessor verified+fsynced, no install authority, no 10.0 image load and runtime unchanged. Resume 04 remains replay-forbidden | GUARDED |
| KF-152 | T1 HA OTA V1.3 / R8V13-07 U8 release and rollback image-reference guard | Real spare T1 reached U8 then restored 10.4 without claim/consume; observed exact single tag plus same-repository RepoDigest; original failure reason was masked by generic interruption | Old capture_predecessor_release and capture_rollback_target rejected all nonempty RepoDigests. This is a confirmed incompatible predicate and matches the historical failure boundary; the sole first historical exception was not retained, so it is not claimed as the uniquely proven trigger | Product repair `6b6c735ae...` permits valid same-repository digest aliases while preserving exact tag/runtime identity, foreign-reference rejection, container-user checks and non-force deletion; bidirectional simulated regression plus negative ownership cases PASS. Real Docker Engine proof at integration head `71260221...` executes exact `docker image rm --no-prune <image-id>` semantics with nonempty same-repository RepoDigest and PASSes. CI closure head `9339ab22...` is 22/22 SUCCESS; exact recovery artifact `14885876408`, digest `23289a67...`, manifest `6792c681...`, pyz `d3e844a0...`. Historical terminal transaction is replay-forbidden; fresh R8V13-07 physical reacceptance is downstream acceptance, and any distinct new defect must receive a new KF | GUARDED |
| KF-153 | T1 HA OTA V1.3 / R8V13-07 U8 Compose residue replace-label false drift | Fresh physical transaction `afbfeeb8...` passed U5 authority issuance and reached U8, then stopped with `ha_usb_release_predecessor_container_drift`; product pre-cutover recovery restored exact 10.4 and terminalized `ROLLED_BACK` with `recovery_required=false`, authorization still unclaimed/unconsumed | Read-only forensic proved the same Home Assistant container object was stopped then restarted: exact predecessor image ref/runtime ID, exact launch SHA and protected mounts all PASS, target absent, but Docker Compose supplied normal metadata `com.docker.compose.replace=homeassistant-1`. `capture_predecessor_release()` and rollback-target release incorrectly treated any nonempty replace label as ownership drift even though stronger exact identity/user/mount/quiesce checks already establish safety | Source repair head `90ce32ce4b6c329fd38c2771e352d129d6d00a86` removes only the replace-label predicate from predecessor-release and rollback-target residue admission while preserving single-residue, SHA256 container ID, allowed state, exact image ref/runtime ID, protected mounts, exact ancestor-user set and quiesce checks. HA source job: 327 PASS / 1 SKIP; real Docker release integration: 1 PASS. Exact recovery artifact run `45357836296`, artifact `14902399722`, ZIP digest `c19280ac...`, manifest `90e83d4c...`, pyz `5208dadc...`. R8V13-07 remains NOT_PASS; R8V13-08 BLOCKED; historical failed transaction/continuation no-replay; real-T1 read-only preflight PASS; pyz-only live-patch executor `1e6184ff...` has 23 focused tests PASS and all exact-head workflows SUCCESS; repaired pyz deployed on the spare T1 under the bounded gate; embedded post-patch closure proved exact new pyz, unchanged terminal transaction/application runtime, exact predecessor binding and target 10.0 absence. Fresh R8V13-07 physical reacceptance remains downstream acceptance | GUARDED |
| KF-154 | T1 HA OTA V1.3 / R8V13-07 fresh read-only rebind stale-authority expiry false blocker | Fresh rebind V1 stopped after healthy runtime/self-test because an active `ha-prepare-authority.json` was bound to the already terminal/no-replay transaction `afbfeeb8...` | Rebind incorrectly required all prepare/install/release authority files to be expired. Product semantics distinguish them: prepare/install authorities are transaction-bound and a fresh transaction gets a different binding that safely replaces the old file; the release pin is release-level authority and an active valid pin is required by fresh PREPARE admission. Exact KF-153 source and current branch have byte-identical authority/state implementation | Preserve V1 STOP as evidence; do not delete or wait out the old authority. V2 rebind classifies exact old-terminal prepare/install authorities as `ACTIVE_OLD_TERMINAL_SAFE_REPLACEABLE`, independently validates an active release pin through `LocalApprovedHaRelease`, reports refresh-required if absent/expired, and continues USB/capacity evidence collection. No product/T1 mutation is performed | GUARDED |
| KF-155 | T1 HA OTA V1.3 / R8V13-07 U11 pending-acceptance timer reentry & boot-takeover dual bug | Fresh transaction A (`86b2fb28...`) completed U5→U11 cutover and started `2026.10.0` (`c261fa53f305`) cleanly; after Attempt 1 recorded `EVIDENCE_UNAVAILABLE` + `retry_after_unix`, every `--resume-pending` timer tick failed with `RC=1` / `RECOVERY_STARTUP_NEEDS_REVIEW` / `ha_usb_target_acceptance_invalid` while the on-disk transaction remained valid | Dual product bug + test blind spot: (1) `resume_host_recovery(..., pending_only=True)` in `tools/n3w_t1_core_updater_ha_usb.py` evaluated `ha_data_rollback_required(current)` (true for U11 `WRITES_POSSIBLE`) without distinguishing a valid U11 pending-acceptance wait state (`retry_after_unix` present, `0 < attempts < HA_ACCEPTANCE_ATTEMPTS`, `recovery_required=False`, `failure_code=None`, no `ha_data_restore`, `destructive_cutover_allowed`), preempting `_dispatch_pending_candidate()` into `_resume_ha_data_rollback()`; (2) `_resume_ha_data_rollback()` set `recovery_required=True` without stripping `target_acceptance["retry_after_unix"]`, violating `_validate_target_acceptance()` (which also breaks real boot/power-loss takeover under `pending_only=False`); (3) prior tests bypassed `main(pending_only=True/False)` | Source repair `c47d24294306be1b121aaadaf7c03f3d144e46b4` adds `_pending_target_acceptance_reentry()` in `resume_host_recovery(..., pending_only=True)` (preserving fail-closed rollback for `pending_only=False`, `after_target_observed`, `recovery_required=True`, `failure_code`, and `ha_data_restore`) and strips `retry_after_unix` in `_resume_ha_data_rollback()` before setting `recovery_required=True`. RED→GREEN E2E tests cover real `main(pending_only=True/False)`. Controlled spare-T1 pyz-only replacement executor `25bd01ad...` (`d93f6782...`) passed read-only rebind (`80711010...`, 10/10 non-pyz exact), atomically replaced only `/opt/n3w-t1-core-updater/ha-recovery.pyz` to `507b23c92fcd853fa06340c713e247da28bcce5c572e466bae8ba3bcff029bd0` without touching containers/tx/reboot/install-replay, and natural 30s timer Attempt 2 observed `monitoring_path=PASS`, `protected_data=PASS`, `receipt=true`, `retry_after_unix=null`, advancing transaction `86b2fb28...` (`TX_FILE_SHA256=7de77da1a77b68d2cebd2e4fb66cfd437af454daed6af8e7310307b9bffbb94c`) to terminal `U13A_COMMITTED` with HA `2026.10.0-0c73235a` running cleanly. `R8V13-08` read-only 2026.10.0 baseline confirmation and `R8V13-13` physical power-loss acceptance remain separate downstream gates | GUARDED |
| KF-156 | T1 HA OTA V1.3 / R8V13-09 gzipped `.tar.gz` target `SafeTar` $O(N^2)$ rewind & install timeout | Fresh Transaction B (`c6f8f9a0...`, `2026.10.0 -> 2026.10.4` using real production `835,309,535`-byte `.tar.gz` target) reached `U10` at ~28 min (`08:45:03`), then timed out at `2400s` (`~08:57`) during `load_target_after_release` before `target_load_identity` was written; `n3w-t1-ha-recovery-retry.service` acquired `store.lock()` at `08:57:32` and cleanly rolled back to `U13B_ROLLED_BACK` (`ab3ae24f...`, healthy `2026.10.0`, 0 OOM) | `SafeTar` in `tools/n3w_t1_portable_image_identity.py` scans all tar members to EOF and then `_parse_oci()` calls `hash_and_size()` and `diff_id_and_size()` separately per layer; on `gzip.GzipFile`, every backward seek rewinds to byte 0 and re-decompresses the entire `.tar.gz` prefix through `_AuthenticatedArchiveReader` (~13–14 min/pass on T1 ARM). `install_requested()` calls `_authenticate_image("target.tar")` twice (`U5` + `U10`), pushing total real-target install duration to ~50+ min, exceeding both the R8V13-09 executor `timeout=2400` (40 min) and product `n3w-t1-ha-recovery-retry.service` `TimeoutStartSec=45min` (2700s). Transaction A had hidden this because its target was uncompressed `.tar` | Terminal Attempt 01 (`c6f8f9a0...`) is no-replay and archived. Source repair `b5dafbd4c28e3647a52e9af4b9f3142ea57cb6a5` converts `SafeTar` to single-pass `mode="r|*"` streaming with bounded `_GzipStreamHasher` (RED→GREEN: 0 backward seeks, `total_bytes_read <= archive_size`, 398 passed / 1 skipped). Controlled pyz-only replacement (`73482212...`) deployed `0357cdd27139aad8fbb768d59e69ae5b6ec45cacc2a0b7603ff0c7a3140c28c3` (10/10 non-pyz exact). Fresh Transaction B Attempt 02 (`f16cc8ee...`, `24008b66...`, delegated to product `n3w-t1-ha-recovery-retry.service`) proved live speedup: PREPARE `U0 -> U4` dropped to `1061s` (~17.7 min), and full `U5 -> U13A_COMMITTED` completed in `1470s` (~24.5 min total, `U5->U6` in `340s` vs ~22 min prior), well within product `TimeoutStartSec=45min`, with healthy verified `2026.10.4-5881590f` (`R8V13-09` CLOSED_PASS) | GUARDED |
| KF-157 | T1 HA OTA V1.3 / R8V13-09 `install_recovery_point` stale snapshot clobbers `protected_data_backup` `usb_capacity_events` | Both Transaction A (`86b2fb28...`) and Transaction B (`c6f8f9a0...`) created `ha-backup` on USB during `U7`, yet persisted `usb_capacity_events` contained only 2 entries (`target_archive` and `predecessor_archive`) with `protected_data_backup` missing | In `HaPredecessorRecovery.install_recovery_point()` (`tools/n3w_t1_core_updater_ha_usb.py`), `backups.create_consistent_backup()` writes the `"protected_data_backup"` capacity event into `self.store`, then `record_recovery_admission(stopped, ...)` reuses the pre-backup local variable `stopped` and writes it back to `self.store`, overwriting and erasing the newly recorded 3rd capacity event | Source repair `b5dafbd4c28e3647a52e9af4b9f3142ea57cb6a5` reloads the post-backup transaction from `self.store` (validating tx ID, `ACTIVE`, `U7`, `recovery_required=False`) before `record_recovery_admission()`, with RED→GREEN test proving all 3 V1.3 `usb_capacity_events` survive. Live pyz `0357cdd2...` verified on fresh Transaction B Attempt 02 (`f16cc8ee...`, `24008b66...`, `U13A_COMMITTED`): `USB_CAPACITY_EVENT_OPERATIONS=["target_archive", "predecessor_archive", "protected_data_backup"]` (`protected_data_backup` `actual_written_bytes=2092449`, `required_bytes=2113536`, `capacity_pass=true`) persisted cleanly through commit | GUARDED |
| KF-158 | T1 HA OTA V1.3 / R8V13-10 `U1->U2` media-bind check preempts `U3` `target_archive` dynamic capacity admission | During R8V13-10 pre-execution source review, a qualified 16GB+ USB with current free space `< target_archive_size` fails in `U1` with `ha_usb_capacity_not_verified`, leaving the transaction stuck in `ACTIVE / U1_PREPARE_REQUESTED` with `failure_code=null`, empty `usb_capacity_events`, no IPC `ha_usb_target_space_insufficient` error, repeated timer errors instead of `PREPARE_WAITING_FOR_USB_SPACE`, and blocking `replaceable_capacity_blocked_preparation()` (which requires `U3`) when the operator tries to switch to a larger USB | `LocalHaPredecessorRuntime.prepare_requested()` (and `issue_authority("prepare")`) in `tools/n3w_t1_core_updater_ha_recovery_startup.py` passed `document["target_archive_size"]` to `measure_preparation_capacity()` during `U1 -> U2` media qualification instead of `0` (Layer-1 14 GiB floor only), preempting Layer-2 per-operation dynamic capacity admission in `U3` `_prepare_archive()` | Source repair `ac2b183bc7fea636e5f65a2cd53d6d5971805e43` passes `required=0` during `U1` media qualification (RED→GREEN in `tests/tools/test_n3w_t1_ota_v1_3_dynamic_usb_capacity.py`), deployed via controlled single-file pyz replacement (`26afb32ebc02d929818f2263d7b624f294c892692913f2de8cf732980911d3dd`, `R8V13_10_KF158_PYZ_REPLACEMENT_PASS`). Live-verified on spare T1 in `R8V13-10` (`Tx C1` `454288a1...` & `Tx C2` `639141c6...`): qualified 16GB USB with short free space entered `U3`, recorded `target_archive / capacity_pass=false / actual_written_bytes=null`, set `failure_code=ha_usb_target_space_insufficient`, reported `error_code=ha_usb_target_space_insufficient` via `HaUsbIpcExecutor.status()`, returned `PREPARE_WAITING_FOR_USB_SPACE` with zero repeat writes, resumed in same tx on `Tx C1` after freeing space, and allowed fresh-PREPARE replacement on `Tx C2 -> Tx C3` (`R8V13-10` CLOSED_PASS) | GUARDED |
| KF-159 | T1 HA OTA V1.3 / R8V13-13 post-reboot `ro,noload` USB rollback fails in `verify_rollback_materials` with `ha_usb_original_mount_not_writable` | During R8V13-13 real host reboot #2 (`Tx E4` `6d0f36d1...` in `U11 WRITES_POSSIBLE`, `POST_REBOOT_2_HOST_USB_MOUNTED=false`), `n3w-t1-ha-recovery-retry.service` (`PrivateMounts=yes`) mounted the bound USB read-only (`ro,noload`), hashed `predecessor.tar` (~90s), and then exited `status=1/FAILURE` with `{"failure_reason": "ha_usb_original_mount_not_writable"}` / `{"status": "RECOVERY_STARTUP_NEEDS_REVIEW"}` in an infinite 90s retry loop, leaving HA permanently down (`n3wfc4-services-activation.service=inactive`) unless the USB was manually mounted `rw` | `HaMountedBackupProvider.verify_rollback_materials(data_restore=True)` in `tools/n3w_t1_core_updater_ha_mounted_media.py` used `allow_read_only=True` for `predecessor.tar`, `_load_bound_image()`, and `_extract_restore()`, but called `self.verify_backup(record)` which opened `_backup_directory(current)` with default `allow_read_only=False`, contradicting `mount_original_for_recovery()`'s intentional `ro,noload` mount | Source repair `8bf8a94c071a0db2f6f9f2c12d2f5100b3dadd85` adds `allow_read_only: bool = False` to `HaMountedBackupProvider.verify_backup()` and passes `allow_read_only=True` from `verify_rollback_materials(data_restore=True)` while preserving default `rw` enforcement on forward-install `U7`/`U8` `verify_backup()` calls (RED→GREEN in `tests/tools/test_n3w_t1_ota_r8v13_13_kf159_ro_rollback_verify.py`, 224 passed / 0 failed across HA updater suites). Deterministically built (`a9339b217b72d537d5895cc90c06fe0a8fe6f40476abf790ae5e174cbe1c8e15`, `509,280` bytes, 10/10 non-pyz exact) and deployed via controlled single-file replacement (`de7748da...`, `KF159_PYZ_REPLACEMENT_PASS=true`). Live-verified on spare T1 post-Reboot-#2 `Tx E4` (`6d0f36d1...`, `f99faf6d...`) with `POST_REBOOT_2_HOST_USB_MOUNTED=false`: `retry.service` (`PrivateMounts=yes`, `ro,noload`) autonomously released `2026.10.0`, swapped HA data (`inode 92 -> 32`, canary removed), reloaded exact `2026.10.4-5881590f` (`6502b8cd...`), survived Boundary 4 secondary `SIGKILL` (`final_inode=32`), and committed durable `U13B_ROLLED_BACK` (`PROTECTED_DATA_COMPARE=PASS`, `SELF_TEST=7f9037be...`, `BOOT_GUARD_CHECK=PASS`, `R8V13-13` CLOSED_PASS) | GUARDED |


## 固定回归规则

**Single-radio ownership / failback transaction guard**：Relay/Discovery 拥有无线电时，ESPHome Wi-Fi 自动 reconnect/scanning 不得同时拥有信道控制；进入 `RelayActive` 前必须先固定 Relay channel、再安装 encrypted peer、最后提交逻辑状态。Direct recovery 必须先完成 concrete radio/channel restore，再提交 `DIRECT`；restore 失败必须保留可恢复的 Relay/Discovery 状态，禁止留下 `DIRECT + DIRECT_PROBE` no-send 组合。物理验收必须覆盖重复 probe 失败、Relay 恢复、Direct 恢复和再次 Direct -> Relay。

**Relay recovery-probe continuity guard**：Direct recovery 探测不得通过周期性静默丢弃业务 telemetry 来换取 failback 响应速度。任何 `DIRECT_PROBE` / `RELAY_RESTORE` 设计必须明确处理 probe 期间产生的 telemetry，并区分 `SUBMITTED / BUFFERED / REJECTED`，禁止把“已缓存”冒充“已提交”。Relay encrypted unicast 必须等待 concrete send completion 再提交下一笔或切换 radio ownership；scan 后恢复 Relay 必须通过真实 channel readback 才能视为成功。host/source regression 只能证明源码约束，不能替代物理验收；物理验收必须同时报告 failback discovery latency、Relay continuity、序列完整性和 post-fix current/peer-channel oracle，四者不得互相替代。

**KF-096 stale-hint / callback-exit guard**：Direct AP BSSID hint 只能是 recovery hint，普通扫描连接产生的 IDF runtime `bssid_set` 不得冒充用户显式 BSSID 配置；显式 lock authority 必须来自配置来源。unicast completion wait 与 Relay restore/callback-quiesce wait 必须都有总期限，25 ms 轮询只允许作为 retry cadence，不能成为无限等待。若 ESP-NOW teardown 不能确认成功，禁止同 boot 重新初始化 driver；missing-completion 异常路径不得依赖固定延迟猜测旧 event source 已排空，应使用可证明的停止边界或 fresh-boot boundary。上述 source/host guards 通过后仍不能替代实机 continuity / failback / channel-error acceptance。

**KF-097 LAN-IP-independent Broker binding guard**：生产 T1 的 LAN IPv4 由用户网络决定，不能成为 Docker Broker publication 的 source authority。TLS 8883 publication 必须使用显式 `host_ip=0.0.0.0` IPv4 wildcard 语义，禁止隐式 wildcard、IPv6 wildcard、安装现场/测试现场/DHCP 当前值和任何额外覆盖 host TCP/8883 的 publication；整个 rendered Compose 中 host TCP/8883 只能由冻结 Broker service 占用。Broker service network keys 必须与 rendered top-level effective Docker network names 一一同名映射为 `n3wfc4-private` 和 `n3wfc4-services`，禁止交换、改名或缺失。Compose project identity 必须显式冻结为 `n3wfc4` 并由 deployment gate 验证。R5 wildcard ingress 同时覆盖两类 packet path：`DOCKER-USER` 中 conntrack ORIGINAL/original-destination TCP/8883 的 forwarded/DNAT path，以及 filter `INPUT` 中 host TCP destination 8883 的 host-local listener path；两者跳入同一项目自有 chain。该 chain 固定允许 `lo + 127.0.0.0/8`，customer-LAN 只允许 NetworkManager 当前 `eth0` 唯一有效 IPv4 subnet，其余来源 DROP；0 个、多个、无效或不可读取 subnet 时收敛为 loopback-only + DROP。项目不得 flush `INPUT`、`DOCKER-USER`、filter table、Docker-owned chain 或 foreign rule；两个 owned anchor 必须唯一且位于各自 hook 第一条，刷新只改写项目自有 chain。R4→R5 migration 必须先安装含 loopback allow 的 R5 chain，再插入 INPUT anchor。启动顺序固定 Docker→fail-closed guard→Broker activation，Broker restart policy 为 `no`；两个 R5 systemd unit 必须同时 `enabled`，仅 `active` 不足以证明 reboot persistence；持久化安装禁止 `enable --now` 和 start/stop/restart 副作用。NetworkManager 事件只触发 bounded guard refresh。PR #478 已完成 source review、live firewall、reload、real reapply、real link down/up、fail-closed/restoration 和 real host reboot persistence acceptance，当前 KF-097 状态为 GUARDED。若没有第二物理外部网段，不得宣称已物理证明 external-untrusted-eth0 negative；节点侧 stable Broker hostname/TLS identity 与既有节点 literal Broker IP migration 继续作为独立 B2/B3 gate。

**KF-096 Wi-Fi recovery budget integration guard**：N3-W 自己的 Wi-Fi ownership/recovery deadline 不得早于当前 ESPHome 版本允许的完整合法 reconnect fallback。ESPHome 2026.4.3 的 normal non-fast-connect 路径可先消耗最长 31 s scan fallback，再进入最长 46 s connection fallback；NO_RELAY 场景必须给这两个阶段和调度留足窗口。HEALTHY_RELAY 场景已有工作的 Relay transport，不能为了 Direct failback 把单射频独占窗口无界或不必要地扩大；当前 hard ceiling 保持 30 s。host test 必须模拟顺序 scan+connect，而不是直接在 46 s 注入 `wifi_ready=true`。源码/CI PASS 仍不能替代新 exact artifact 的实机验证。

**KF-084 / frozen artifact guard for PR #428 / successor artifact guard for PR #431**：PR #428 run `35309484471` 的 hashes 仅保留为 historical evidence，不再具备部署资格。PR #431 当前唯一 bound physical candidate 为 run `35339630187` / artifact `10544254111`，application SHA256=`c6cdab938a58ac1bc29f3a04a69d157acc23625ab239f8a644841de241af3730`、otadata SHA256=`7d2c7ac4888bfd75cd5f56e8d61f69595121183afc81556c876732fd3782c62f`、archive SHA256=`94ff922ce50314ed6f3275376eb5b1e71ae27f27f6edd16f9dd0743259dd13b6`。任何后续 documentation-only main advancement、同-source rebuild 或 PR #428 binary 都不得自动继承该 physical-candidate 身份。

**Physical target confirmation before board mutation**：任何 board-targeted Flash/NVS/otadata/firmware mutation 前，executor 必须先取得明确的 operator target/connection confirmation，再访问板卡；human action 必须停在 `STOP_PENDING_OPERATOR`。确认后仍必须独立完成 fresh silicon identity verification，且 identity 必须与目标匹配后才可写入。USB port number 只能作为 locator，不能作为 identity authority。

以下规则适用于所有后续阶段：

- **Evidence scope**：运行时结论只来自明确 runtime evidence；源码、CI、venv、build 输出不能冒充现场证据。
- **Exact binding**：物理执行前必须重新绑定 exact HEAD / tree / artifact hash；文档提交导致 HEAD 改变时，不得自动继承旧 artifact 的 exact-head 资格。
- **Repository/product-source authority split**：物理验收期间 repository `main` tip 与 frozen product-source authority 必须分别记录。documentation-only `main` advancement 不得自动重定义已部署/冻结产品 revision；冻结产品 revision 也不得被误报为当前 repository `main`。
- **Claim boundary**：`AUTHORIZATION_CLAIMED=true` 后任何失败都 fail-closed；同一 authorization 永久不可重放。
- **Failure classification**：网络获取失败、CI 瞬态失败、测试 oracle 失败、产品真实故障必须分别分类。
- **ESP-NOW completion semantics**：Schema v4 的 `relay_telemetry_success` 与 `esp_now_send(...) == ESP_OK` 只表示同步 TX submit accepted，不得解释为无线 delivery confirmed；Schema v5 必须使用 `unicast_completion_*` 诊断字段判断异步完成。
- **Ingress negative evidence**：Broker/Manager 没有逐帧日志时，absence of log 不等于 no publish/no receive；必须将 downstream 结论保持为 `NOT_PROVEN`，除非存在独立正向或负向证据。
- **Relay receive ACL least privilege**：Manager service identity role 对 Relay ingress 只允许 exact `gh/v1/<sid>/ingress/gateway/+/+/frame` 的 `subscribePattern` / `publishClientReceive` / `unsubscribePattern`；default deny 必须保持，禁止用 `ingress/gateway/#` broad allow 规避。
- **Relay end-to-end attribution**：不能用历史 Manager 日志或仅有 board-side submit 作为 E2E PASS。fresh revalidation 必须使用 clean pre-window baseline + bounded single-sender Relay window，或等强度 attribution oracle，并同时证明 Manager/Broker runtime 与 repaired DynSec contract 在窗口前后稳定。
- **USB identity boundary**：USB port 只能作为 locator，不能作为 board identity；任何 board mutation 前必须重新取得 operator target confirmation 并完成 fresh ROM silicon identity binding。
- **NVS stub evidence boundary**：default-stub readback success 不证明此前 no-stub readback failure 的根因；两条路径必须独立记录，根因未证明时保持 `NOT_PROVEN`。
- **GitHub connector authority**：PR state mutation / workflow wrapper 不是 GitHub state 的唯一 authority；mutation 返回错误后必须 read-back `draft/state/merged/head_sha`；post-merge CI 必须以 merge SHA 的 push workflow/check-runs 复核，禁止把 PR-only wrapper 的空结果解释为“没有 CI”；connector/tooling failure 与 repository/source/CI/product failure 分开分类。
- **Single authority**：文件路径、payload、credential、canonical state 等关键事实不得由多个位置各自猜测。
- **Cross-session exact-target authority**：跨会话执行应在受控 private evidence 中保留 exact locator provenance、host-key binding 和 public-safe machine-binding hash；descriptor 缺失时只允许从已冻结历史 evidence 恢复，目标不唯一必须 fail-closed，禁止用 LAN 扫描替代 authority。
- **Runtime authority discriminator**：preserved rollback artifact 与 current runtime 共存时，禁止仅按 container name 选择 current Manager；必须绑定 exact successor、running state、revision、rootfs mode 与 Compose identity；precutover runtime contract 必须动态冻结并用于 postcutover/rollback continuity；container Compose config-hash 必须与 rendered Compose hash 一致，mount authority 必须覆盖 volumes 与 Compose secrets。
- **Single-file bind-mount live authority**：Docker inspect 的 `Mounts[].Source` pathname 本身不能证明 running container 当前绑定的对象。单文件 bind mount 若经历 host-side rename/replace，应使用 running process mount namespace + container-visible dev/inode/hash 做 current-authority 分类；任何 mounted-file write 前必须证明 `Mounts[].RW=true` 且 live mount options 可写，`test -w` 仅作辅助。live mount 为 RO 时停止 observability mutation，改用只读证据或另行授权的 staging/recreate。
- **Manager state schema / public-safe identity authority**：只读状态验证先绑定 exact running Manager 与 live Settings，再分别解析 pairing/registration DB 与 `GH_N3W_CREDENTIAL_LIFECYCLE_DB_PATH`；schema/table 只由其 lifecycle owner 解释，禁止要求 `credential_assignments` 出现在 pairing DB。运行中 SQLite 优先在 exact Manager container 内 `mode=ro` + `PRAGMA query_only=ON`，或使用已证明唯一的 path translation。若 gate 只要求 continuity/uniqueness 且已有冻结 SHA-256 identity authority，应使用 hash 绑定而非搜索 raw private identity；任何 ambiguity/hash mismatch 均 fail-closed，harness assumption failure 不得升级为产品故障。
- **Unknown propagation**：authority 不可达、未检查或执行是否启动不可证明时必须输出 `UNKNOWN` / `UNPROVEN` / `NOT_OBSERVED`；不得把 evidence absence 序列化为 `false`。live mutation 外层 claim 一旦存在即禁止重放，只允许读取 durable state/log/exit-code；UNKNOWN 不得满足 PASS。
- **Executor PASS normalization**：每个 precondition 必须先把 raw state 归一为“该条件是否 PASS”的正向布尔，再只做一次 conjunction；期望 raw=false 的状态不得直接作为失败布尔，也不得对已归一化值再次反转。generation-specific recovery authority 必须来自 fresh target generation，不得复用 predecessor/reconstruction plan hash；交付前必须用实际 observed-prestate 形状做 synthetic eligibility dry-run。
- **Post-closure serial quiescence**：whole-window 中曾出现 pairing marker 不能单独证明 current live pairing，尤其在并发 Direct runtime evidence 健康时；只读判定必须先经过 stabilization/drain window，再在独立 authoritative window 要求 pairing quiescence并同时证明 telemetry 连续递增且 accepted。
- **Git object proof**：Git blob/tree/commit authority 优先使用 Git-native `rev-parse` / `hash-object`；自行实现对象哈希时必须使用 canonical object framing 与已知向量 self-test，禁止用未经验证的自定义 `\\0`/NUL 处理。
- **Executor stdin/TTY/shell-portability contract**：跨 Mac/Codex/SSH executor 必须显式声明 stdin owner、TTY owner、shell 方言和变量传递方式。2026-09-26 B1 live staging 已证明，外层 `bash <<EOF` 中调用未加 `-n` 的普通 `ssh` 会消费剩余 heredoc，使执行器在第一个远端检查后静默结束；因此无需 stdin 的 SSH 一律使用 `ssh -n`，需要传文件/heredoc 的 SSH 必须是该进程唯一 stdin owner，禁止把“承载执行器本身的 heredoc”与“给 SSH 的 stdin”复用。正式执行主体固定 `/bin/bash` 并使用 `set -euo pipefail`；路径/文件集合使用数组，禁止依赖 bash/zsh 不同的隐式 word-splitting；任何 pipeline 的上游失败都必须传播；T1 target 在首次 SSH 前必须做非空校验和 exact host identity preflight，不能依赖临时 `read` 的隐式输入来源。live deployment 优先使用 repository-versioned executor 或短阶段命令，每个 phase 在 mutation 前设置明确 STOP；source materialization 必须验证 exact HEAD/tree/blob、文件计数和本地/远端 hash。Python helper 若需要读取无 `.py` 后缀的已安装可执行文件，不得直接假设 `importlib.util.spec_from_file_location()` 会得到有效 loader；必须使用已验证的 `runpy.run_path()`、显式 `SourceFileLoader`，或避免动态导入。`bash -n` 之外还必须在实际 Mac shell + SSH 调用形态上做 synthetic/runtime smoke test。当前同类问题已复发，KF-078 保持 OPEN，直到上述执行合同进入可重复的版本化 executor/regression。
- **Offline source authority**：当目标 T1 对 GitHub 网络不可靠时，source authority 不得依赖 T1→GitHub；由可联网 host materialize exact HEAD/tree/blob，生成固定 SHA/size 的 Git bundle并传入 T1，T1 仅使用本地 bundle 做离线验证和 build source materialization。
- **Durable source artifact lifecycle**：source-authority artifact 必须与 temp cleanup 生命周期隔离并做 post-cleanup hash/size proof；final path 已有文件时先做 provenance classifier，unknown mismatch 禁止覆盖，仅 exact-known historical artifact 可归档后替换；新文件使用 incoming→verify→atomic promote。
- **Git CLI semantic preflight**：静态字符串检查和 shell syntax 不足以证明 CLI 可运行；对 `git bundle verify` 等有 repository-context 前置条件的命令，必须在真实 temporary repository 中运行 semantic self-test，并让正式 executor 使用同一调用形态。
- **Host-first diagnosis**：能够通过 host-only/private evidence 定位的问题，不先增加板卡写操作或新的物理授权。
- **No speculative fix**：根因未证实前，不以“试试看”的方式修改生产路径或物理固件。
- **Exact-base source edit**：源码局部修复必须以 exact-base blob 为输入；提交后必须做 changed-file/hunk allowlist；出现任何非目标 hunk 立即恢复。禁止用截断/局部视图重建整个源码文件。
- **Architecture retirement**：产品 authority 退休时，source / test / workflow / admin / config 必须同阶段收口；禁止 live CI 长期宣示已退休产品语义。
- **Pairing/security lifecycle separation**：pairing/session retry 与 ordinary repair 不得推进 MQTT credential generation、N3-W application-key generation 或 `SYSTEM_PEER_KEY` lifecycle；first-registration issuer 只负责组合初始 credential/key，不得成为 rotation API；pairing epoch 不得重新进入上述 lifecycle correctness。
- **Existing-identity credential recovery**：只有独立、exact hardware+pairing、bounded 的显式 security authorization 才能进入 credential recovery；必须保留 stable NODE_ID，仅推进 MQTT credential generation，复用 active N3-W application key 与既有 SYSTEM_PEER_KEY，禁止在 recovery 中创建/旋转 peer trust；Board durable persist/final receipt 前不得修改 Broker，外部 Broker password 已改变但本地 lifecycle 尚未 commit 时必须 fail-closed 并进入 reconciliation，禁止冒充 rollback/success。若节点身份正确但 runtime system namespace 已证明 stale，禁止扩大 predecessor ACL；使用 scoped runtime-state invalidation 后再走正常 product recovery，并以 current-system QoS1 + canonical output 做 closure。
- **Historical quarantine**：历史兼容实现若必须保留，名称和引用必须显式表明 `_legacy` / `s5` / lab / historical 身份；normal product runtime 不得导入。
- **Automatic NODE_ID**：正常 registration approve 不允许操作者输入 NODE_ID；NODE_ID 由 Manager 自动分配且退役后不复用。
- **Architecture-family normalization**：host/kernel/Docker server 的架构 preflight 必须先归一等价别名（当前 `arm64` / `aarch64`）再比较；artifact/image metadata 与 exact revision 作为独立 authority 校验，禁止把别名差异误判为平台不兼容。
- **Shell-special-parameter hygiene**：跨 bash/zsh 的执行器不得用 `path` 等 shell 特殊参数名承载普通局部变量；正式 successor 应显式选择解释器并在任何远端或 mutation 前执行本地命令解析与 helper smoke test。
- **Portable parser boundary**：macOS host executor 不得用未经 smoke test 的复杂 awk quoting 解析 YAML；只读提取必须验证唯一作用域和 exact source binding，parser failure 与 source drift 分开分类。
- **Offline bundle scope**：离线 lock/managed-components 只能在 current generated manifest 的 direct dependencies、版本、IDF target 和组件树全部 exact-compatible 后复用；helper bundle 不自动兼容 product build。
- **ESP32-C6 boot proof**：flash readback、ROM/stub handoff、串口 marker 和 durable NVS 是四个独立 oracle；只有明确启动动作、连续观察窗和后续只读语义取证的组合才能证明 application boot。readback window size 与 exact application image size必须分离，尾部 erased padding只作为独立 oracle。
- **Network-fact authority**：网络诊断前先取得操作者/路由器提供的拓扑与地址事实；Manager discovery 缺失、单一广播超时或串口未见 connected marker，均不得单独分类为 Wi-Fi 断开。socket/session 判断必须在被判定进程的 network namespace 内、对其实际配置解析出的 peer endpoint 做 exact match；禁止跨 namespace 用 peer-IP 猜测。
- **Pending-window readiness**：会产生新 pairing identity 的物理 Gate 只能在敏感传输授权、TTL 双 gate、远端 0600 staging 和原子消费执行器全部预置后开始。
- **DynSec exact-target recovery**：DynSec provisioning 冲突只允许在私有备份后，通过 production provisioner 的 exact-target deprovision 语义恢复；不得用全局清空、手改无关身份或放宽冲突检查换取通过。
- **DynSec rollback ownership**：provision rollback 只能删除已证明由本事务成功创建的对象；“create 已尝试”不等于“对象归本事务所有”。不确定返回必须 inventory/reconcile，禁止直接删除 exact target。
- **DynSec active-authority lineage**：当前 DynSec authority 必须从 running Broker effective config + mount 唯一解析；若 active persisted object 命中已知 predecessor snapshot 或缺失当前 service identities，必须先做 bounded authority reconciliation，禁止将其降级为纯 `changeIndex` metadata drift，也禁止盲目恢复整份历史文件。
- **Physical-harness preclaim completeness**：任何 successor/helper physical claim 前必须使用正式执行路径证明 snapshot transport、bounded successor observation、exact serial-capture interpreter/import、product-restore write/readback fallback 和必要的权限/ownership contract；host-only failure 必须停在 claim/mutation 之前。
- **LAB inbox ownership**：filesystem handoff 仅允许作为 `LAB_ONLY` compatibility path；若使用，final file 必须保持 `0600` 且 owner/group 精确绑定 Manager runtime identity，并在 atomic rename 前后证明 Manager-readable 与非 world-readable。normal product pairing不得重新依赖 filesystem inbox。
- **Container recreate oracle**：Compose recreate 不得用跨 container 的 `RestartCount` delta 证明次数；使用 container identity change、target create/start count 与 non-target invariants 作为 authority。
- **Exact firmware reproducibility**：historical physical artifact 与 source rebuild 是独立 authority；同 source 不代表 byte-identical。需要可复现 artifact 时必须冻结 toolchain/provenance 并执行至少 two-clean-build byte equality gate；不一致时保持 OPEN/TBD，禁止用任一 rebuild 覆盖已验证 historical exact artifact。

| KF-129 | N3-W T1 first-pair onboarding / PR #664 | 首次配对工具用独立 `docker compose ... --force-recreate manager` 临时开启 pairing；真实 T1 上旧 Manager 停止后，生产 `n3wfc4-services-activation.service` 的 `--abort-on-container-exit manager homeassistant` 立即终止服务组并主动停止 Home Assistant；后续旧 staged watchdog 又因 parser 不接受 recovery-pending 状态而循环失败 | PR #664 错误假设“Manager 可脱离现有 systemd/foreground Compose supervision 单独 recreate 且 HA 连续不变”；F4 现有共同生命周期本身是已测试的生产合同，但后来的 onboarding 没有重新核对该 ownership。另有独立 parser/state-list 缺口导致 recovery-pending watchdog 无法执行 | 正常路径 Compose override / Manager recreate 已淘汰；Manager 进程内动态 pairing-window controller 已完成 source repair：生产 pairing 默认关闭，临时 runtime-only locator，local-only control socket，Manager 自身 180–600s timeout 为第一层 fail-closed，host watchdog 仅作二层 reconciliation；partial-start cleanup、真实 timeout 后 UDP/TCP/Unix 资源关闭、pairing close 不停止正常 Manager/MQTT、Broker/Manager/HA continuity、legacy consumed authorization non-replayable 与 false-PASS 防护已有回归。exact source/test head `aeae6eee6577e61a8b84c0b63b6a57e4863657bf` 独立复核 PASS，17/17 workflow SUCCESS。source/CI 部分 CLOSED_PASS；仍需 exact-image 与真实 T1/live acceptance 后才能关闭本项 | OPEN |

## 维护模板

新增问题时复制下面 1 条即可，不需要长篇事故报告：

```text
| KF-XXX | 阶段/模块 | 现象 | 根因（未知写 TBD） | 修复 / 闪避 / regression guard | OPEN/GUARDED/RESOLVED |
```

详细证据继续放在对应 PR、交接文档、decision/status 文档、CI 或 private evidence 中。
