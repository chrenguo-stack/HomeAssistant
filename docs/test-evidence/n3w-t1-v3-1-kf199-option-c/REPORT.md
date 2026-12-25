# [AGY] KF-199 方案 C 最小隔离可行性试验报告（C-01 ~ C-03）

- 日期：2026-12-25 UTC
- 状态：`STATUS=FEASIBILITY_ONLY` · `PHYSICAL_USE_READY=false` · `PRODUCTION_AUTHORITY=false`
- 编制：[AGY]（等待 [GPT] 独立复核与用户下一步指令，**未修改任何产品代码，未合并，未关闭 KF-199**）
- 依据基线：`review/n3w-t1-remediation-v3-1-ded732f9`（提交 `63aa8539e8164ee3549f3989febb0b76e08291ca`）· [REMEDIATION_V3_1.md](../n3w-t1-review/REMEDIATION_V3_1.md)
- 实验分支：`exp/n3w-t1-v3-1-kf199-option-c-feasibility`
- 运行环境：隔离云端容器 · `Linux 6.18.65 x86_64` · `Python 3.12.16`（仅使用 Python 标准库）

---

## 1. 结论摘要

**C-01、C-02、C-03 共 14 项子用例全部通过（总耗时 18.688 秒）**。隔离原型证实 V3.1 方案 C 在“3 个推导状态 + 2 类锁 + 无新增常驻服务”的极简约束下，可以在 Linux 真实子进程、真实 `fcntl.flock` 文件锁与真实 Unix 域套接字环境中满足以下核心不变量：

1. **C-01（一次性试用票与持久化一致性）**：8 进程并发竞争同一张有效试用票，候选程序严格启动 **1 次**；注入 `write` / `file_fsync` / `replace` / `dir_fsync` 落盘失败及消费后执行前崩溃，候选启动均为 **0 次**；无票、过期、已消费、跨开机、13 类损坏/篡改场景均稳定拒绝且候选启动 **0 次**；防降级水位回退后保持不降、授权不可复用、摘要校验有效。
2. **C-02（转正、回退并发及异常恢复）**：10 轮真实多进程转正/回退抢锁竞态均严格至多产生 **1 个**有效结论（`commit_wins=6, recover_wins=4, dual_winners=0`）；转正临界点候选被 `SIGKILL` 或进程替换均拒绝转正，原子替换后崩溃则保留已接纳正式版不自动降级；激活者 `SIGKILL` 死亡后可由外部恢复自动回退，`SIGSTOP` 冻结后跨新事务 `SIGCONT` 复活的旧控制器无法转正或干扰新事务；回退 4 步逐点注入中断均保留 `trial` 锁死写入且可安全续办，已健康运行的正式版不反复重启；`.maintenance.lock` 被外部进程长期占锁时恢复流程在 `0.185s` 内完成且不阻塞，状态目录锁卡死时受有界超时保护且外部 `SIGKILL` 后立即可恢复；正式版连续 3 次启动失败不篡改状态、不降水位、不破坏上一版恢复材料。
3. **C-03（只读白名单、无缝转正及业务升级互斥）**：试用期间 4 个只读接口全部可用，Manager/Broker/HA 升级、删备份、未知命令与直连 CLI 写入全部拒绝；激活者 `SIGKILL` 且 `.maintenance.lock` 确认空闲后，只要硬盘仍存 `trial`，业务数据/事务/授权/备份 **0 变更**；转正清除 `trial` 后同一 Linux 进程（同 PID、同 `/proc/<pid>/stat` 启动时间戳、**0 次二次重启**）实时开放业务写入且重复提交不重复入账，残留 `1.0.0` 旧进程与非 `accepted` 的 `1.2.0` 进程均拒绝写入，硬盘记录实时损坏立即 fail-closed；12 轮多进程并发抢注业务升级与自更新签票均严格互斥（`business_wins=7, self_update_wins=5, coexistence_collisions=0`），锁序严格为 `maintenance_lock -> state_dir_lock`。

---

## 2. V3.1 禁止工程扩张核对

| V3.1 硬约束 | 本次隔离原型实现方式 | 核对结果 |
|---|---|---|
| 仅 3 个逻辑状态（推导得出，无独立状态字符串） | 仅持久化 `accepted` 与可空 `trial`（含 `remaining_attempts ∈ {0, 1}`），`derive_state()` 纯函数推导 `NORMAL` / `PENDING_TRIAL` / `TRIAL_AWAITING_DECISION`；JSON 中出现 `phase` 等多余键直接 fail-closed 拒绝 | 符合（C-01.1 / C-01.3 已实测断言） |
| 仅 2 类锁（禁止 Switch 锁、长期 Controller 锁、第三类锁） | 仅使用 `.maintenance.lock`（维护锁）与状态目录 fd `fcntl.flock`（状态目录锁） | 符合（代码无第三类锁） |
| 双锁固定顺序 + 目录锁短时持有 | `ordered_locks()` 固定先维护锁、后状态目录锁、反序释放；状态目录锁内仅做本地文件读改写与 `/proc` 快速复核，绝不等待进程重启、IPC 或健康探测 | 符合（C-03.3 已采集锁序轨迹） |
| 禁止复杂 systemd 模拟框架 | 直接使用真实 Linux 子进程（`subprocess.Popen`）、真实 `fcntl.flock`、真实 `AF_UNIX` 套接字、真实 `SIGKILL`/`SIGSTOP`/`SIGCONT` 与原子落盘（临时文件 → `fsync` → `os.replace` → 目录 `fsync`） | 符合 |
| 禁止正式版自动降级 / 独立看门狗 / 专用数据库 / 顺带重构 | 零新增常驻进程、零数据库、零自动降级状态机、零产品源码修改 | 符合 |

---

## 3. 一键复跑命令与脚本清单

- 原型实现：`docs/test-evidence/n3w-t1-v3-1-kf199-option-c/option_c_prototype.py`
- 一键实验脚本：`docs/test-evidence/n3w-t1-v3-1-kf199-option-c/run_feasibility.py`

复跑命令（在仓库根目录执行）：

```bash
python3 docs/test-evidence/n3w-t1-v3-1-kf199-option-c/run_feasibility.py --json
```

验证测试证据台账与公开仓库安全：

```bash
python3 tools/validate_test_evidence.py
python3 tools/check_public_repository_safety.py
```

---

## 4. 分组实验明细与实测结果

### 4.1 C-01：一次性试用票及持久化一致性（4/4 PASS）

| 子用例 | 注入故障 / 测试操作 | 实测关键计数与错误码 | 判定 |
|---|---|---|---|
| `C-01.1_concurrent_8proc_consume` | 签发 1 张 `1.1.0` 有效票，8 个真实 Linux 子进程在统一 barrier 并发调用 `consume_for_ipc_launch` | `candidate_starts=1`，`accepted_selections=7`，消费后 `remaining_attempts_after=0`，记录无 `phase`/`state` 键 | PASS |
| `C-01.2_persist_before_exec_and_faults` | 1）签票阶段注入 `write`/`file_fsync`/`replace` 失败；2）3 次只读探针确认不耗票；3）消费阶段注入 `write`/`file_fsync`/`replace`/`dir_fsync` 失败；4）消费落盘后执行前崩溃并再次重启 | 全部故障路径候选启动 `candidate_starts_across_all_faults=0`；`dir_fsync` 失败后磁盘已置 0，后续重启仅拉起 `accepted`；消费后执行前崩溃再重启不补票，候选启动 0 次 | PASS |
| `C-01.3_invalid_stale_crossboot_corrupt_matrix` | 依次覆盖无票、过期票、已消费票、跨 `boot_id`、损坏 JSON、缺失文件、重复键、`remaining=2`、`remaining=true`、注入 `phase` 字段、权限 `0644`、符号链接、签票后篡改候选文件共 13 类场景 | `scenarios_verified=13`，所有场景候选启动 `candidate_starts=0`；过期与跨开机自动撤销次数至 0 并选 `accepted`；全部损坏/篡改场景 fail-closed 报错，未误判为无票 | PASS |
| `C-01.4_watermark_auth_digest_guards` | 试用 `1.1.0` 并回退至 `1.0.0` 后，分别尝试重放 `1.1.0`、降级 `1.0.5`、复用旧授权签发 `1.2.0`、错配 `1.2.0` 摘要 | 回退后 `watermark_after_rollback="1.1.0"`；4 项分别被 `updater_release_replay_or_downgrade`、`updater_authorization_replayed`、`updater_slot_digest_mismatch` 拦截 | PASS |

### 4.2 C-02：转正、回退并发及异常恢复（7/7 PASS）

| 子用例 | 注入故障 / 测试操作 | 实测关键计数与错误码 | 判定 |
|---|---|---|---|
| `C-02.1_commit_vs_rollback_lock_race` | 1）确定性双向顺序（转正先赢 / 提前回退先赢）；2）10 轮 2 个真实子进程在 barrier 并发抢状态目录锁（`commit-worker` vs `recover-step1-worker`） | 2 种确定性顺序全通过；10 轮多进程竞态 `commit_wins=6`，`recover_wins=4`，`dual_winners=0`，每轮均至多 1 个有效结论且可收口至一致状态 | PASS |
| `C-02.2_commit_critical_point_crashes` | 1）转正写盘前 `SIGKILL` 候选；2）转正前服务进程被替换为 `1.0.0`；3）原子 `os.replace` 公布 `accepted=1.1.0, trial=None` 后立即 `SIGKILL` 候选 | 写盘前崩溃拒绝（`updater_proc_missing`）并回退至 `1.0.0`；进程替换拒绝（`updater_proc_missing`）；原子替换后崩溃保留 `accepted=1.1.0`，恢复返回 `already_normal` 不自动降级 | PASS |
| `C-02.3_activator_death_and_sigstop_resurrection` | 1）激活者签票后被 `SIGKILL`，待超期由外部恢复接管；2）激活者 1 校验 `tx1` 后被 `SIGSTOP` 冻结，`tx1` 回退并启动新事务 `tx2(1.2.0)` 后对激活者 1 发 `SIGCONT` 尝试旧转正与旧回退 | 死亡激活者超期后恢复成功；复活旧控制器转正被拒（`updater_commit_tx_mismatch`）、旧回退被忽略（`stale_tx_ignored`），`tx2` 零干扰并成功转正为 `1.2.0` | PASS |
| `C-02.4_four_step_recovery_interrupt_resume` | 在回退第 1、2、3 步后及第 4 步写盘时逐点注入中断；每次中断后检查硬盘 `trial` 并尝试业务写入；最终无故障续办 | 4 个中断点 `trial_present=true` 且业务写入均被拒（`updater_trial_readonly_active`）；最终续办检测到 `1.0.0` 已健康运行，`redundant_restart_on_healthy_accepted=false`，清票后业务写入恢复成功 | PASS |
| `C-02.5_maint_lock_nonblocking_and_wedged_lock_kill` | 1）独立子进程永久占用 `.maintenance.lock`，期间执行 `recover_trial(force=True)`；2）独立子进程永久占用状态目录锁，验证恢复有界超时退出，随后外部 `SIGKILL` 卡死进程并重试恢复 | 维护锁被占期间恢复耗时 `0.185s` 顺利完成；目录锁被占时按超时返回 `state_dir_lock_busy` 不死等，外部 `SIGKILL` 释放内核 `flock` 后重试恢复成功 | PASS |
| `C-02.6_accepted_consecutive_crash_no_autodowngrade` | 转正为 `1.1.0` 后，通过环境变量触发 `accepted` 连续 3 次启动崩溃（不篡改二进制摘要），核对状态文件、水位与 `1.0.0` 恢复材料 | `consecutive_crash_attempts=3`，状态文件字节 100% 不变，`accepted_remains="1.1.0"`，`watermark_remains="1.1.0"`，`trial=null`，`1.0.0` 槽与恢复材料 SHA256 100% 完好 | PASS |
| `C-02.7_consumed_gap_and_late_restart_safety` | 1）消费置 0 后未启动候选的间隙中模拟 `accepted` 启动失败，验证恢复不提前清票；2）验证回退后迟到重启不复活 `tx1`，且 `tx2` 遇抢跑重启 + 激活者迟到重启总候选启动仍严格为 1 次 | 间隙恢复失败返回 `updater_service_exited_early` 且保留 `trial` 至正式版健康；`late_restart_tx1_resurrections=0`，`stray_plus_activator_restart_tx2_starts=1` | PASS |

### 4.3 C-03：只读白名单、动态转正及业务升级互斥（3/3 PASS）

| 子用例 | 注入故障 / 测试操作 | 实测关键计数与错误码 | 判定 |
|---|---|---|---|
| `C-03.1_readonly_whitelist_and_zero_mutation_after_activator_death` | 签票启动 `1.1.0` 候选后 `SIGKILL` 激活者，确认 `.maintenance.lock` 空闲；遍历 4 个只读接口、Manager/Broker/HA 升级、删备份、未知命令与直连 CLI 写入，比对全部业务文件/事务/授权/备份 SHA256 | `maintenance_lock_free_after_death=true`；4 个只读接口全部通过；5 个业务写/直连写均返回 `updater_trial_readonly_active`，未知命令返回 `operation_not_allowed`；`business_files_mutated=0` | PASS |
| `C-03.2_seamless_promotion_and_residual_process_denial` | 不重启服务直接 `commit_trial`，验证被拒写请求未延迟执行；向同一套接字发合法写请求与重复写请求；拉起残留 `1.0.0` 进程与非 `accepted` `1.2.0` 进程发写请求；最后实时破坏磁盘状态文件再向已转正 `1.1.0` 发写请求 | `same_pid_before_and_after_commit=true`，`same_start_time_ticks=true`，`second_restarts=0`，合法写入受理 1 次且重复提交被拒；残留 `1.0.0` 与非 `accepted` `1.2.0` 均被拒（`updater_process_not_accepted`）；磁盘实时损坏后已转正进程立即拒写（`updater_state_corrupt`） | PASS |
| `C-03.3_business_upgrade_vs_self_update_mutex` | 1）采集双锁顺序轨迹；2）双向确定性顺序互斥；3）12 轮真实多进程并发抢注业务升级与自更新签票 | `lock_order_verified="maintenance_lock -> state_dir_lock"`；12 轮并发 `business_wins=7`，`self_update_wins=5`，`coexistence_collisions=0`（磁盘从未同时出现活跃业务事务与活跃 `trial`） | PASS |

---

## 5. 实施阶段可复用的关键边界观察（供 [GPT] 独立复核）

1. **`dir_fsync` 失败断点**：在消费阶段若 `os.replace` 已生效但父目录 `fsync` 失败，直接中止拉起候选（候选启动 0 次）是严格安全的；下一次启动或恢复会在目录锁内重读 `remaining_attempts=0` 并补做 `os.fsync(dir_fd)`，确保既不丢状态也不出现二次试用。
2. **主动提前回退截止时间收紧**：在整秒单调时钟下，将 `deadline_monotonic` 收紧为 `min(deadline_monotonic, max(1, now - 1))` 可确保同一秒内并发到达的旧激活者 `now >= deadline_monotonic` 立即生效，无需等待跨秒边界。
3. **单权威文件消除多文件裂脑**：将 `accepted`、`trial`、`highest_accepted_version` 与 `consumed_authorizations` 纳入同一权威状态文件原子发布，在逻辑层消除了多文件更新间的中间断点；后续落地到现有产品文件布局（`updater-activation.json` / `updater-installed.json`）时，需明确保留单文件合并或严格定义双文件写入顺序与每个断点的读回规则（对应 V3.1 §2.3 持久化规则）。

---

## 6. 未证明范围（`not_proven`，严格诚实边界）

本次隔离可行性试验**仅证明**方案 C 在临时目录、真实 Linux 子进程、`fcntl.flock`、`AF_UNIX` 套接字上的状态/锁/权限/并发逻辑可行，**尚未证明**以下范围（均留待经独立授权后的实机阶段 `T1-C01 ~ T1-C05` 或后续产品实现回归验证）：

1. **真实 systemd 调度与作业串行行为**：未验证真实 `systemd` 单元调度、`systemctl restart` 作业排队、socket activation (`LISTEN_FDS` / `fd/3`)、以及 `n3w-t1-updater-recovery.timer` 真实定时触发与限速行为。
2. **真实 `Type=notify` 与 `WatchdogSec`**：未验证 `sd_notify(READY=1 / WATCHDOG=1)` 协议、主循环真实卡死时的 systemd 看门狗击杀及真实启动/恢复耗时分布。
3. **真实物理断电与块设备落盘语义**：本次仅在应用层注入 `write`/`fsync`/`replace`/`dir_fsync` `OSError` 与进程 `SIGKILL`，未验证 ARM64 备用 T1 真实断电下的文件系统日志、写缓存与 eMMC/SD 持久性。
4. **ARM64 备用 T1 实机与产品打包兼容**：未在 ARM64 实机运行真实 `tools/n3w_t1_core_updater_bootstrap.py`、`ha-recovery.pyz`、`SO_PEERCRED` (`uid=999`)、真实 `Manager`/`Broker`/`HA` 容器、以及存量 9 阶段旧记录向方案 C 的两步兼容迁移。
5. **产品源码改动与全量回归**：本次遵循 `FEASIBILITY_ONLY` 红线未修改任何产品代码，**不构成 KF-199 已修复、已签收或可合并依据**。

---

## 7. 归档与证据索引

- `TEST_EVIDENCE_IDS=EV-20261225-001,EV-20261225-002,EV-20261225-003`
- `option_c_prototype.py` SHA256：`ab690dc933b2ef0cbd9c800682ac1c942f5c8c3dc89db1a27b0861c9f815bc52`
- `run_feasibility.py` SHA256：`07f3b6edc5608aa5371b1aedf7d5de41f10fdc1dd8cb5274013d68cca7a8e6db`
- 下一步边界：等待 [GPT] 独立复核及用户决定，暂不修改产品代码、不合并分支、不开展实机变更。

---

## 8. 第二轮独立复核定向修复与边界回归（基于 `2bda3c0` 追加）

- 日期：2026-12-25 UTC
- 父提交：`2bda3c0eb38d0edc73b385f03ded1b8ee8c5e5d1`（保留第一轮 14/14 全部记录与历史证据）
- 状态：`STATUS=FEASIBILITY_ONLY` · `PRODUCT_IMPLEMENTATION=HOLD` · `MERGE_ALLOWED=false` · `PHYSICAL_USE_READY=false`
- 护栏核对：仍严格保持 **3 个派生逻辑状态**（无持久化 `phase`/`state` 字段）+ **2 类锁**（仅 `.maintenance.lock` 与 `state_dir_lock`，固定顺序 `maintenance_lock -> state_dir_lock`），**零新增第三把锁、零长持有 Controller 锁、零复杂 `systemd` 模拟框架、零产品代码改动**。

### 8.1 R-01 ~ R-04 修复前复现、根因、最小修法与修复后对照

修复前在未改动的 `2bda3c0` 上执行独立负对照复现（证据 `EV-20261225-004`），4 项缺陷均 100% 稳定复现；完成最小定向修复后全部消除并纳入永久回归用例（证据 `EV-20261225-005`）：

| 编号与级别 | `2bda3c0` 修复前复现结果（负对照） | 根因 | V3.1 护栏内最小修法 | 修复后验证结果 |
|---|---|---|---|---|
| **R-01（P0）** | 旧恢复任务 A 在 Step 1 释放目录锁后暂停，恢复 B 清票且新事务 `tx2` 启动候选 `1.2.0`；A 恢复 Step 2 误杀 `tx2` 候选进程（`tx2_candidate_still_alive=false`），服务被盲重启回 `1.0.0`，直到 Step 4 才报 `updater_recovery_tx_replaced` | `recover_trial()` Step 2 未按事务号二次校验磁盘状态，且直接调用盲停 `stop_current()` + `start_via_launcher()` | 1）明确真实 T1 上恢复入口单实例串行由 `systemd` `Type=oneshot`（`n3w-t1-updater-recovery.service`）及 CLI 经 `systemctl start` 保证，不新增第三把锁；2）Step 2 动作前在短目录锁内重核 `trial.transaction_id == target_tx_id`；3）新增 `stop_verified_target()` 仅在运行进程的 `--trial-tx-id` 与版本匹配本恢复事务时才发停止信号，遇到外事务目标直接返回 `stale_tx_target_mismatch`；4）Step 2 拉起 `accepted` 前再次传入 `require_revoked_trial_tx_id=target_tx_id` 且拒绝覆盖已存活外事务进程 | **PASS（`C-02.8` / `C-02.9`）**：Step 2 前暂停返回 `stale_tx_ignored`，停目标前暂停返回 `stale_tx_target_mismatch`；`tx2_candidate_killed_count=0`，`tx2` 正常转正为 `1.2.0`，交错恢复 `double_consume_count=0` |
| **R-02（P0）** | 票据 `ttl=1s`，另一进程占用目录锁 1.8s；`consume_for_ipc_launch()` 在 `call_monotonic=2892` 发起调用，拿锁后已是 `after_lock_monotonic=2894 >= deadline(2893)`，仍误判未过期并放行 `selected_role="candidate", consumed_ticket=true` | `consume_for_ipc_launch()` 与 `recover_trial()` 在获取 `state_dir_lock` 前读取了 `time.monotonic()` 与 `boot_id`，等锁期间时间推进导致锁内使用过期时间戳 | 全量审计并修正 `consume_for_ipc_launch()`、`recover_trial()`（Step 1 & Step 4）、`commit_trial()` 及测试 worker，统一改为**获取 `state_dir_lock` 并读取状态记录之后在锁内重新读取 `time.monotonic()` 与 `boot_id`** | **PASS（`C-01.5`）**：等锁期间过期的票据（`call=3451 -> after_lock=3453`）在锁内立即识别过期并撤销，`selected_role="accepted"`，`candidate_starts=0`，`revoked_stale_ticket=true` |
| **R-03（P1）** | 官方 `1.0.0` 在 `ha-ota.sock` 运行，同版本同 `.pyz` SHA-256 的第二实例在非官方套接字 `unofficial-second-100.sock` 收到 `submit_manager_upgrade`，返回 `accepted=true, code="registered"` 越权入账 | `check_realtime_write_admission()` 仅校验磁盘 `accepted` 版本与脚本 SHA-256，未校验当前进程是否为唯一官方监听 IPC 实例，也未区分 IPC 与主机直连 CLI 通道 | 1）显式区分 `channel="ipc"` 与 `channel="cli"`；2）IPC 写准入除版本 + SHA-256 外，实时校验运行进程为唯一官方服务实例（匹配运行时监督元数据 `official-service.json` 的 `MainPID` + `/proc/<pid>/stat` 启动时间 + 官方监听套接字 `/proc/net/unix` inode + 磁盘 `ha-ota.sock` 实时 `(st_dev, st_ino)`）；3）主机直连 CLI 需显式 `channel="cli"` 且 `cli_explicit_host_call=True`，仍受 `ordered_locks` 与 `trial is None` 约束 | **PASS（`C-03.4` / `C-03.5`）**：同版同 SHA-256 第二实例 4 类写操作全部拒写（`second_instance_writes_allowed=0`，`updater_ipc_not_official_instance`）；官方监听切换或停服后，残留同版旧实例立即拒写，新官方实例正常放行，合法显式 CLI 在 NORMAL 放行且在 TRIAL 拒绝 |
| **R-04（黄灯）** | `issue_trial(fail_stage="dir_fsync")` 抛出 `updater_persist_failed_dir_fsync`，但 `os.replace` 已写入 `remaining_attempts=1`，随后 `consume_for_ipc_launch()` 静默消费并启动候选（`selected_role="candidate"`） | `os.replace` 成功后 `dir_fsync` 失败仅抛错，未对已可见但不确定耐久的票据执行确定性兜底，也未在写准入前强制目录同步屏障 | 1）`issue_trial()` 遇 `dir_fsync` 失败时仍在 `state_dir_lock` 内立即就地吊销（`remaining_attempts=0, deadline<=now-1`，保持水位不降、授权已消费）再向上报错；2）`consume_for_ipc_launch()`、`recover_trial()` 与 `check_realtime_write_admission()` 在锁内放行前强制执行 `os.fsync(dir_fd)` 耐久屏障，同步失败即 fail-closed 拒写（`updater_state_dir_sync_failed`） | **PASS（`C-01.6` / `C-02.10`）**：发票 `dir_fsync` 失败后候选启动 `0` 次且恢复前阻断写入、授权不可复用；`revoke`/`promote`/`clear` 全部 12 个持久化切点（`write`/`file_fsync`/`replace`/`dir_fsync`）`dirty_writes_allowed=0`，状态保持单调一致 |

> **实施期额外内核发现（供 [GPT] 复核与产品落地参考）**：在 `C-02.4` / `C-03` 实测中发现，Linux `/proc/net/unix` 在服务进程正处理已接受连接（`conn`）期间，会同时出现监听套接字（`Flags=00010000, Type=0001, St=01`）与已连接子套接字（`Flags=00000000, Type=0001, St=03`）且共享同一套接字路径字符串。因此校验监听 inode 时必须显式过滤 `Flags == "00010000" and Type == "0001" and St == "01"`，避免误匹配到短暂连接 fd。

### 8.2 第二轮 21/21 全量回归命令与结果摘要

复跑命令（仓库根目录）：

```bash
python3 docs/test-evidence/n3w-t1-v3-1-kf199-option-c/run_feasibility.py --json
```

连续两轮全量实测结果：**21/21 PASS**（第 1 次 `29.525s`，第 2 次 `29.123s`，零失败、零抖动）：
- **C-01（6/6 PASS）**：原有 `C-01.1` ~ `C-01.4` 全部 PASS + 新增 `C-01.5`、`C-01.6` PASS；
- **C-02（10/10 PASS）**：原有 `C-02.1` ~ `C-02.7` 全部 PASS（10 轮多进程抢锁 5:5，`dual_winners=0`）+ 新增 `C-02.8`、`C-02.9`、`C-02.10` PASS；
- **C-03（5/5 PASS）**：原有 `C-03.1` ~ `C-03.3` 全部 PASS（12 轮多进程互斥 `coexistence_collisions=0`）+ 新增 `C-03.4`、`C-03.5` PASS。

新增 7 项回归用例明细：

| 新增用例 | 对应缺陷 | 实测关键指标与输出摘要 | 判定 |
|---|---|---|---|
| `C-01.5_ticket_expires_while_waiting_for_state_dir_lock` | R-02 | `call_monotonic=3451`, `after_lock_monotonic=3453`, `selected_role="accepted"`, `candidate_starts=0`, `revoked_stale_ticket=true` | PASS |
| `C-01.6_issue_dir_fsync_failure_deterministic_revoke` | R-04 | `issue_error="updater_persist_failed_dir_fsync"`, `candidate_starts=0`, `write_blocked_before_recovery="updater_trial_readonly_active"`, `watermark_preserved="1.1.0"`, `auth_replay_rejected="updater_authorization_replayed"` | PASS |
| `C-02.8_stale_recovery_paused_across_tx2_protects_new_candidate` | R-01 | `pause_before_step2_outcome="stale_tx_ignored"`, `pause_before_stop_target_outcome="stale_tx_target_mismatch"`, `tx2_candidate_killed_count=0`, `tx2_committed_cleanly=true` | PASS |
| `C-02.9_interleaved_recoveries_and_late_restarts_no_interference` | R-01 | `late_tx1_recovery_outcome="stale_tx_ignored"`, `tx2_candidate_starts=1`, `double_consume_count=0`, `tx2_final_accepted="1.2.0"` | PASS |
| `C-02.10_all_persistence_cutpoints_promote_revoke_clear` | R-04 | `cutpoints_verified=12`（`revoke`/`promote`/`clear` × `write`/`file_fsync`/`replace`/`dir_fsync`）, `dirty_writes_allowed=0`，未同步目录遇写返回 `updater_state_dir_sync_failed`，同步后单调放行 | PASS |
| `C-03.4_same_version_same_sha256_second_instance_denied` | R-03 | `second_instance_writes_allowed=0`（4 类写操作均为 `updater_ipc_not_official_instance`），直连伪 IPC 拒写、未显式声明 CLI 拒写、合法显式主机 CLI 在 NORMAL 放行 | PASS |
| `C-03.5_official_listener_switch_and_residual_same_version_denied` | R-03 | 同版同 SHA-256 残留旧实例 A 在新官方实例 B 接管后及 B 停止后均拒写（`updater_ipc_not_official_instance`），新官方实例 B 写请求正常通过 | PASS |

### 8.3 更新后的未证明范围（`not_proven`，留待 T1 真实 `systemd` 与实机验证）

在保留第 6 节全部未证明范围的基础上，针对第二轮定向修复补充以下必须由 **T1 真实 `systemd` 环境（`T1-C01 ~ T1-C05`）** 证实的硬边界：

1. **脱离真实 `systemd` 时的用户态 check-to-`kill()` 极窄窗口（R-01 边界）**：本原型在用户态通过短目录锁重核与 `/proc/<pid>/stat` + `--trial-tx-id` 核验后发信号，不引入第三把锁或假 `systemd` 模拟器；进程若在“检查通过”与“内核送达 `SIGTERM`/`SIGKILL`”之间的微秒级窗口被内核挂起，其最终原子串行保障依赖真实 `systemd` 的 `Type=oneshot` 恢复单元单实例串行（`n3w-t1-updater-recovery.service`）及 `systemctl start/restart` 作业队列序列化，本隔离原型**未证明**真实 `systemd` 作业排队与单实例调度原子性。
2. **真实 `systemd` 主进程身份源与 socket activation（R-03 边界）**：本原型使用 `run_root/official-service.json` 模拟宿主服务监督器提供的 `MainPID` 与官方套接字元数据；真实 T1 上需对接 `systemctl show -p MainPID --value n3w-t1-ha-ota-ipc.service`、`LISTEN_FDS`/`fd/3` socket activation 与 `SO_PEERCRED` (`uid=999`)，尚待实机验证。
3. **真实物理断电与块层 `dir_fsync` 恢复语义（R-04 边界）**：应用层注入 `OSError` 无法替代真实 ARM64 T1 断电下的文件系统日志与 eMMC/SD 写缓存行为；若真实磁盘发生持久性硬件只读/EIO 导致 `issue_trial` 就地吊销也无法写入，须结合实机 `T1-C04` 断电与只读文件系统故障验证。
4. **其余既有未证明项仍适用**：`Type=notify` 与 `WatchdogSec`、真实 30s/60s 定时器耗时分布、ARM64 备用 T1 实机兼容、真实产品 `bootstrap`/`ha-recovery.pyz` 与存量 9 阶段记录迁移、以及产品源码集成回归。

### 8.4 第二轮归档与证据索引

- `TEST_EVIDENCE_IDS=EV-20261225-004,EV-20261225-005`（连同第一轮共 `EV-20261225-001` ~ `EV-20261225-005`）
- 第二轮 `option_c_prototype.py` SHA256：`6d94033f65e5e8e89409b9a9590b09dc58a681525407ef4d08026c7b488fb528`
- 第二轮 `run_feasibility.py` SHA256：`5784a10f0ac8cfc1e38da3175e1c9c88a570d9de47086fb3035e3adcb9d7a9cd`
- 当前门禁状态：`PRODUCT_IMPLEMENTATION=HOLD` · `MERGE_ALLOWED=false`（等待 [GPT] 第二轮独立复核及用户下一步指令）

---

## 9. 第三轮极简收口与真实 `systemd`（PID 1）可行性验证（基于 `1a0879b` 追加）

- 日期：2026-12-25 UTC
- 父提交：`1a0879b1406833f6913724966d16caee32a3d2bb`（完整保留第一轮 14/14 与第二轮 21/21 全部记录与证据）
- 状态：`STATUS=FEASIBILITY_ONLY` · `PYTHON_PROTOTYPE_FROZEN=true` · `PRODUCT_IMPLEMENTATION=HOLD` · `PHYSICAL_USE_READY=false` · `MERGE_ALLOWED=false`
- 护栏核对：Python 原型在此正式封板，仍严格保持 **3 个派生逻辑状态 + 2 类锁**（维护锁 -> 状态目录锁），**零产品代码改动、零第三类锁、零长期 Controller 锁、零假 `systemd` 模拟器**。

### 9.1 第一部分：Python 隔离原型最终收口（`1a0879b` 负对照 -> 极简收口）

先在未改动的 `1a0879b` 上复现 R-04A、R-04B、R-01A、R-01B 四个反例（负对照证据 `EV-20261225-006`），随后仅对 `option_c_prototype.py` 做最小收口（**`+74 / -12` 行**），并在 `run_feasibility.py` 新增 4 项用例（**`+369 / -12` 行**，共 25 项，按实测如实标注状态，不凑全绿；证据 `EV-20261225-007`）：

| 编号 / 用例 | `1a0879b` 修复前复现结果 | 本轮最小收口处理 | 实测结果与诚实状态 |
|---|---|---|---|
| **R-04A / `C-01.7`** | 不传 `fail_stage`、在 `os.fsync(dir_fd)` 注入真实 `EIO`：`issue_trial` 误报 `updater_persist_failed_io`，未触发就地吊销，后续消费放行 `candidate` | `atomic_write_json()` 内部按实际执行阶段变量 `stage`（`write`/`file_fsync`/`replace`/`dir_fsync`）分类错误，彻底与测试标签 `fail_stage` 解耦 | **`PASS`**：无 `fail_stage` 注入真实 `dir_fsync` `EIO` 准确返回 `updater_persist_failed_dir_fsync`（`stage="dir_fsync"`），触发就地吊销（`remaining=0`），候选启动 `0` 次 |
| **R-04B / `C-01.8`** | `dir_fsync` 失败且补偿吊销 `write` 失败：`except OptionCError: pass` 静默吞错，仅抛出 `dir_fsync` 错误，磁盘留存 `remaining=1` | 删除静默吞错，双故障时显式抛出 `updater_persist_uncertain_dir_fsync_and_revoke_failed`（完整保留 `primary_error`、`compensating_error` 并置 `allow_service_restart=false`），禁止激活流程继续主动重启服务；**不引入 2PC 或第三把锁** | **`DESIGN_DECISION_REQUIRED`**：子项 1（补偿成功，候选启动 `0`）、子项 2（双故障明确报错、主动重启 `0`）、子项 3（存储持续 `EIO` 被消费前 `dir_fsync` 屏障拦截、候选启动 `0`）均 **`PASS`**；子项 4（双故障后存储自愈且磁盘留存已替换完整 `remaining=1` 票据时，若外部发生无关重启会消费该唯一只读试用机会）如实标记 **`DESIGN_DECISION_REQUIRED`**，待人工/评审决策是否接受或定义 V3.1 策略 |
| **R-01A / `C-02.11`** | 旧恢复任务在 `tx1` 进程退出后、清理 `socket_path` 前暂停，跨 `tx2` 复苏后无条件 `unlink()` 删掉 `tx2` 监听套接字（`tx2_ipc_health_ok=false`） | 新增 `_unlink_socket_if_owned()`，在 `stop_current()` 与 `stop_verified_target()` 中仅当 `official-service.json` 仍归属已停止旧 PID 且套接字 `(st_dev, st_ino)` 未变时才清理路径 | **`PASS`**：跨 `tx2` 复苏后 `tx2` 新候选进程存活、套接字 inode 未变、正式 IPC 健康与转正后业务写入均正常 |
| **R-01B / `C-02.12`** | 旧恢复任务拿到 `consume_for_ipc_launch` 最终启动决定后暂停，跨 `tx2` 复苏后迟到拉起旧 `1.0.0` 进程覆盖 `tx2` 的 `1.2.0` 监听套接字 | **遵守护栏不在 Python 原型中编造假 `systemd` 作业调度器**，保留该反例记录并移交真实 `systemd` Socket Activation（`SYS-04`）验证 | **`NOT_PROVEN`**（Python 原型反例已复现留痕，移交真实 `systemd` `SYS-04`） |

**第一部分 25 项状态总表**（运行命令：`python3 docs/test-evidence/n3w-t1-v3-1-kf199-option-c/run_feasibility.py --json`，总耗时 `32.972s`）：
- 原有 21 项回归（`C-01.1`~`C-01.6`、`C-02.1`~`C-02.10`、`C-03.1`~`C-03.5`）：**21/21 `PASS`**
- 新增 4 项收口：`C-01.7` **`PASS`**、`C-01.8` **`DESIGN_DECISION_REQUIRED`**、`C-02.11` **`PASS`**、`C-02.12` **`NOT_PROVEN`**
- 合计：**23 `PASS` / 0 `FAIL` / 1 `DESIGN_DECISION_REQUIRED` / 1 `NOT_PROVEN`**（原型代码到此封板）。

### 9.2 第二部分：真实 `systemd`（PID 1）环境核查与 `SYS-01 ~ SYS-05` 实测

#### 环境只读核查结果
- `PID 1` 进程：`/sbin/init`（`comm=systemd`）
- `systemd` 版本：`systemd 255 (255.4-1ubuntu8.18)`
- `/run/systemd/system`：存在（`systemctl is-system-running` = `running`）
- 隔离运行权限：具备通过 `sudo` 在 `/run/systemd/system/` 创建并清理 `n3w-kf199-exp-*` 临时运行期单元的权限（**绝不触碰 `/etc/systemd/system`、任何产品单元或生产路径**）

#### 归档的轻量 `systemd` 验证脚本（`systemd_exp/`）
- `docs/test-evidence/n3w-t1-v3-1-kf199-option-c/systemd_exp/cleanup_systemd_exp.sh`（27 行）：完整停止、移除 `n3w-kf199-exp-*` 运行期单元、`daemon-reload` 并删除 `/tmp/n3w-kf199-exp`
- `docs/test-evidence/n3w-t1-v3-1-kf199-option-c/systemd_exp/systemd_ipc_slot.py`（265 行）：基于 `LISTEN_PID`/`LISTEN_FDS=1`/`fd/3` Socket Activation 的极简启动器与 `oneshot` 恢复入口（直接复用 `option_c_prototype.py`）
- `docs/test-evidence/n3w-t1-v3-1-kf199-option-c/systemd_exp/run_systemd_feasibility.py`（540 行）：安装 4 个临时运行期单元、执行 `SYS-01 ~ SYS-05` 并在 `finally` 中自动清理

复跑命令：

```bash
python3 docs/test-evidence/n3w-t1-v3-1-kf199-option-c/systemd_exp/run_systemd_feasibility.py
```

#### `SYS-01 ~ SYS-05` 真实 `systemd 255` 实测结果（证据 `EV-20261225-008`）

| 编号 | 验证目标 | 真实 `systemd 255` 原始观测结果 | 诚实状态 |
|---|---|---|---|
| **`SYS-01`** | 恢复单元 `Type=oneshot` 单实例串行 + 定时与人工 CLI 统一入口 | 4 路并发 `systemctl start n3w-kf199-exp-recovery.service` 合并串行执行，再叠加 `n3w-kf199-exp-recovery.timer`（`Triggers=n3w-kf199-exp-recovery.service`）：共 2 次串行运行，`max_concurrent_overlap=1`（重叠 `0`） | **`PASS`** |
| **`SYS-02`** | 已发出的迟到 `restart` 作业跨事务是否干扰新事务 | 在 `tx2` 候选 `1.2.0`（`MainPID=32404`）健康运行期间，未终止的旧事务迟到发出 `systemctl restart n3w-kf199-exp-ipc.service`：**真实 `systemd 255` 无条件终止了 `tx2` 的 `1.2.0` 进程**并重启回 `accepted 1.0.0`（`MainPID=32410`）。安全性底线未破（`1.2.0` 启动 `1` 次、脏写 `0` 次），但严格“旧请求不切断新事务”不满足 | **`FAIL`**（真实反例已留痕；需决策是否将激活控制器本身纳入单实例 `systemd Type=oneshot` 单元由 cgroup 强杀兜底，或在 V3.1 中明确允许该场景安全回退） |
| **`SYS-03`** | 上一轮服务切换未结束时阻止下一轮签票 | 注入 `1.2s` 慢停期间观测到真实状态 `ActiveState=deactivating`、`SubState=stop-sigterm`、`pending_jobs_observed=1`，`issue_trial` 被可靠拒绝（`updater_service_switch_in_progress`）；切换完成后签票成功 | **`PASS`** |
| **`SYS-04`** | `systemd` Socket Activation 与监听入口所有权（验证 R-01A / R-01B） | `n3w-kf199-exp-ipc.socket` 全程独占套接字 inode `52314` 及文件系统 `(st_dev, st_ino)`，跨 `1.0.0 -> 1.1.0 -> 1.0.0` 重启 100% 不变；脱离 `systemd` 的裸进程无 `LISTEN_FDS=1` 直接退出（`rc=2`，`ha_ota_ipc_socket_activation_required`），根除 R-01A 与裸进程 R-01B 接管 | **`PASS`** |
| **`SYS-05`** | `MainPID`、实际程序身份与正式监听身份一致核验及失效拒写 | 真实 `systemctl show -p MainPID --value`（`32410`）+ `/proc/<MainPID>/fd/3` inode + SHA-256 放行官方 `1.0.0` 写入；同版同 SHA-256 的第二进程及停服后（`MainPID=0`）均立即拒写（`updater_ipc_not_official_instance`） | **`PASS`** |

- **清理验证**：`cleanup_rc=0`、`remaining_exp_units=""`、`exp_tmp_removed=true`（零残留临时单元与临时目录）。
- **额外实测发现（供 T1 落地参考）**：在连续 4 秒内执行 5 次服务重启时，真实 `systemd 255` 默认 `StartLimitBurst=5 / StartLimitIntervalSec=10s` 触发了 `Failed with result 'start-limit-hit'`；产品实施阶段（`T1-C02`）须结合真实试用/回退频率校准 `StartLimitBurst`，避免正常连续演练或快速回退误触限速锁死。

### 9.3 第三轮改动行数统计与证据索引

- 本轮原型改动行数：`option_c_prototype.py` **`+74 / -12`** 行（正式封板）；`run_feasibility.py` **`+369 / -12`** 行；新增轻量 `systemd_exp/` 3 个文件共 `832` 行（含清理脚本 27 行）。
- `TEST_EVIDENCE_IDS=EV-20261225-006,EV-20261225-007,EV-20261225-008`（全周期累计 `EV-20261225-001` ~ `EV-20261225-008`）
- 封板文件 SHA256：
  - `option_c_prototype.py`: `50c4af1b1e11f8a41acdcf4b75ea03ea11458b12d7a7bfcdc7d94b3662c5c46e`
  - `run_feasibility.py`: `647ccf268025a9c4f19b006af1b8c8d0215c7de01e2ed36a10d5b9eb8985700e`
  - `systemd_exp/systemd_ipc_slot.py`: `25fb8ba366c0ad8431f0e471236cc6456413e70a16be361719911a85ccef9482`
  - `systemd_exp/run_systemd_feasibility.py`: `93e71d3924238c15832221f7f80164ca5f3ea648c14ab11446c5c1622e3a3754`
- **待拍板与移交项**：
  1. **`C-01.8`（`DESIGN_DECISION_REQUIRED`）**：双持久化故障后若存储自愈、磁盘留存已替换完整 `remaining=1` 票据的极窄窗口，确认 V3.1 是否接受“不引入 2PC/第三把锁，且不主动重启，仅在外部无关重启时最多只读试用 1 次”的边界，或给出替代决策。
  2. **`SYS-02`（`FAIL` 真实反例）**：未终止旧激活控制器迟到发出 `systemctl restart` 会安全回退并切断新事务 `tx2` 候选；建议评审是否将激活控制器本身纳入单实例 `systemd Type=oneshot` 单元（由 `systemd` cgroup 在超期/启动下轮前强制终止旧控制器）以零新增锁解决该反例，或明确接受安全回退。
  3. **仍待实机 `T1-C01 ~ T1-C05` 验证项**：`Type=notify` 与 `WatchdogSec`、真实物理断电块层落盘、ARM64 备用 T1 实机、`SO_PEERCRED` (`uid=999`)、真实 `Manager`/`Broker`/`HA` 容器及存量 9 阶段迁移。
- **当前门禁状态**：`PRODUCT_IMPLEMENTATION=HOLD` · `PHYSICAL_USE_READY=false` · `MERGE_ALLOWED=false`（等待第三轮复核与设计拍板）。

---

## 10. 最终轮真实 `systemd` 控制权与接入边界专项验证（`SYS-F01 ~ SYS-F09`，基于 `38de7fc` 追加）

- 日期：2026-12-25 UTC
- 父提交：`38de7fc3176094eaabae91dcfb26c6f82a4e1f85`（完整保留第一至第三轮全部历史记录，未改写旧章节）
- 状态：`STATUS=FEASIBILITY_ONLY` · `PYTHON_PROTOTYPE_FROZEN=true` · `PRODUCT_IMPLEMENTATION=HOLD_UNTIL_FINAL_REVIEW` · `KF_199=OPEN` · `PHYSICAL_USE_READY=false` · `MERGE_ALLOWED=false` · `PRODUCTION_AUTHORITY=false`
- 护栏核对：`option_c_prototype.py` 与 `run_feasibility.py` 保持零修改（正式封板）；零产品代码修改；仍仅 3 个派生逻辑状态 + 2 类锁（`维护锁 -> 状态目录锁`）；零第三类锁、零新增常驻守护进程、零数据库、无自动降级状态机。

### 10.1 宿主环境与三道防线控制模型

- **宿主环境**：`Ubuntu 24.04.5 LTS` · `Linux 6.18.65 x86_64` · `Python 3.12.16` · `systemd 255 (255.4-1ubuntu8.18)`（unified cgroup v2）· `PID 1 = systemd /sbin/init` · `systemctl is-system-running = running`。
- **临时运行期隔离单元**（全部仅位于 `/run/systemd/system/n3w-kf199-exp-*`，数据仅在 `/tmp/n3w-kf199-exp`；完整脱敏单元全文已落盘至 [systemd_exp/FINAL_EVIDENCE.json](systemd_exp/FINAL_EVIDENCE.json)）：
  - `n3w-kf199-exp-activate.service`（单实例 `Type=oneshot`、`TimeoutStartSec=5s`、`TimeoutStopSec=2s`、`KillMode=control-group`）；
  - `n3w-kf199-exp-recovery.service` + `n3w-kf199-exp-recovery.timer`（独立 `Type=oneshot`、`KillMode=control-group`，不依赖激活单元，绝不请求 `.maintenance.lock`）；
  - `n3w-kf199-exp-ipc.socket` + `n3w-kf199-exp-ipc.service`（`systemd` Socket Activation、`StartLimitIntervalSec=30s`、`StartLimitBurst=6`、`Restart=on-failure`、`RestartSec=100ms`）。
- **三项关键避坑落地**：
  1. **零 `flock` 自死锁与无空窗准入**：`systemd_control.py` 的 `issue_trial_systemd_guarded()` 单次连续持有 `.maintenance.lock` 完成 `list-jobs`/`show` 核查与状态目录锁写票，不二次重入 `proto.issue_trial()`。
  2. **零锁内 `systemctl` 调用**：`audited_state_dir_lock()` 与 `run_systemctl()` 通过进程内锁标志与审计日志 `lock-audit.jsonl` 硬性阻断任何在 `state_dir_lock` 内调用 `systemctl` 的路径（`SYS-F07` 实测 `audit_systemctl_calls_inside_state_dir_lock=0`）。
  3. **保留并校准启动限流**：明确启用 `StartLimitIntervalSec=30s / StartLimitBurst=6`（严禁设为 `0` 关闭限流），正反向双面实测验证。

### 10.2 `SYS-F01 ~ SYS-F09` 实测结果总表（9/9 `PASS`，退出码 `0`）

一键复跑命令：

```bash
python3 docs/test-evidence/n3w-t1-v3-1-kf199-option-c/systemd_exp/run_systemd_final.py --write-evidence
```

| 用例 | 验证目标 | 真实 `systemd 255` 关键原始观测 | 状态 |
|---|---|---|---|
| **`SYS-F01`** | 冻结旧激活器防迟到干扰 | 旧激活器 `pid=39453` 在 `restart` 前被 `SIGSTOP` 冻结，停止 `activate.service` 后 `KillMode=control-group` 彻底清理进程（`alive=false`, `Result=signal`）；随后 `tx2(1.2.0)` 顺利转正（`tx2_ipc_pid=39476`），零干扰 | **`PASS`** |
| **`SYS-F02`** | 已提交未完成旧 `restart` 任务排空 | 捕获真实活跃 `systemd` 作业 `job_id=7094`（`type=restart, state=running, unit=n3w-kf199-exp-ipc.service`）及 `ActiveState=deactivating, SubState=stop-sigterm, MainPID=39495`；期间签发 `tx2` 被拒（`updater_service_switch_in_progress`），排空后 `tx-f02-after-drain` 签发成功 | **`PASS`** |
| **`SYS-F03`** | 旧激活器正常/异常退出后即时新事务 | 旧激活器正常退出（未提交回滚）及异常非零退出（`rc=1, Result=exit-code`）并清场后，立即发起 `tx3(1.3.0)` 无残留干扰并顺利转正（`tx3_ipc_pid=39570`） | **`PASS`** |
| **`SYS-F04`** | 激活与恢复并发控制及卡死独立恢复 | 并发触发 `activate` 与 `recovery` 无死锁、收口至一致 `1.0.0`；当 `activate.service` 处于 `ActiveState=activating` 且长期占用 `.maintenance.lock` 卡死时，独立 `recovery.service` 在 **`0.563s`** 内完成回滚并清票 | **`PASS`** |
| **`SYS-F05`** | 维护锁连续准入无空窗且无 `flock` 自死锁 | 完整锁序轨迹为 `acquire:maintenance_lock -> systemd_check:start -> systemd_check:ok -> acquire:state_dir_lock -> write_ticket:ok -> release:state_dir_lock -> release:maintenance_lock`（`maint_lock_acquisitions=1`）；窗口期抢锁的业务写进程被序列化阻塞 `0.244s` 后返回 `updater_trial_readonly_active` | **`PASS`** |
| **`SYS-F06`** | 查询异常 Fail-Closed | `list-jobs` `rc=1`（`updater_systemd_query_failed`）、超时（`updater_systemd_query_timeout`）、畸形输出与 `show` 畸形输出（`updater_systemd_query_malformed`）全部严格拒绝签票（`trial_created_count=0`） | **`PASS`** |
| **`SYS-F07`** | `MainPID`/监听身份校验 + 零锁内 `systemctl` | 官方 `MainPID=39735` 写放行，同版同 SHA-256 伪造实例在切换前、切换至 `MainPID=39744` 后及停服（`MainPID=0`）后均拒写（`updater_ipc_not_official_instance`）；审计日志 `audit_state_dir_lock_entries=1`、`audit_total_systemctl_calls=4`、**`audit_systemctl_calls_inside_state_dir_lock=0`** | **`PASS`** |
| **`SYS-F08`** | 启动限流校准正/反向双面验证 | 配置确认 `StartLimitIntervalUSec=30s`、`StartLimitBurst=6`、`Restart=on-failure`。**正向**：正常启动 -> 试用 `1.1.0` 崩溃 -> 自动回滚 `1.0.0` 稳定运行（`ActiveState=active, SubState=running, Result=success, NRestarts=1`），未误触限流；**反向**：注入持续崩溃循环触发 `systemd` 限流日志 `Start request repeated too quickly.` 并置 `ActiveState=failed`（`NRestarts=3`）、紧随手动启动返回 `rc=1` 被拦截，且 `updater-state.json` 字节 100% 不变 | **`PASS`** |
| **`SYS-F09`** | 切换窗口期持续业务写入零副作用 | 试用与切换窗口期持续发起 21 次业务写/删备份请求（Manager/Broker/HA 升级与 `delete_backup`）：**`accepted=0, rejected=21`**（`updater_trial_readonly_active=20`、`updater_ipc_not_official_instance=1`）；4 个业务/事务/授权/备份文件前后 SHA-256 100% 一致（`mutated_files_count=0`） | **`PASS`** |

### 10.3 原始证据、清理核查与 §9.3 勘误说明

- **完整脱敏原始证据**：[systemd_exp/FINAL_EVIDENCE.json](systemd_exp/FINAL_EVIDENCE.json)（SHA256：`7359ca56a10dca3c6bd227f31663f10b8acdb3b46018bfa0231349c48d086eb8`，含宿主环境、5 个临时单元定义、全部脚本 SHA256、9 项原始 JSON、`journalctl` 摘录及清理前后核查）。
- **本轮脚本 SHA256**：
  - `systemd_exp/systemd_control.py`: `d649674cf9ceafda48d741c7138792afc8ecc595103cffb119ebc48d6e05ee81`
  - `systemd_exp/run_systemd_final.py`: `d65a18a5b367ca8e419e5f53cacc455803784f75f0f69221de2f95cd96f72c50`
  - `systemd_exp/cleanup_systemd_exp.sh`: `3a05d5de796bd2e74114e37abb6f83d744026c57fcdf69b0b6f1881e9f23a872`
  - 封板原型校验未变：`option_c_prototype.py` = `50c4af1b1e11f8a41acdcf4b75ea03ea11458b12d7a7bfcdc7d94b3662c5c46e`
- **环境清理核查**：`cleanup_rc=0`、`cleanup_stdout="CLEANUP_COMPLETE=true"`、`/run/systemd/system/n3w-kf199-exp-*` 清空（0 个残留文件）、`systemctl list-units --all 'n3w-kf199-exp*'` 为空、`/tmp/n3w-kf199-exp` 已删除（`cleanup_ok=true`）。
- **§9.3 行数统计笔误勘误（不修改旧章节）**：核对 `git show --numstat 38de7fc` 确认，第三轮（`38de7fc`）实际变更行数为 `option_c_prototype.py` **`+67 / -7`**（共 74 行变更，原 §9.3 误记为 `+74 / -12`）、`run_feasibility.py` **`+364 / -5`**（共 369 行变更，原 §9.3 误记为 `+369 / -12`；原 `-12` 实为两文件删除行之和 `7 + 5`）。特此追加勘误留痕。
- **仍留待实机 `T1-C01 ~ T1-C05` 验证的 `not_proven` 边界**：`Type=notify` 与 `WatchdogSec`、真实 ARM64 备用 T1 硬件与物理断电块层耐久、`SO_PEERCRED` (`uid=999`)、真实 `Manager`/`Broker`/`HA` 容器及存量 9 阶段记录迁移、以及产品源码集成。
- **测试证据与门禁**：`TEST_EVIDENCE_IDS=EV-20261225-009`（全阶段累计 `EV-20261225-001` ~ `EV-20261225-009`）· `PRODUCT_IMPLEMENTATION=HOLD_UNTIL_FINAL_REVIEW` · `KF_199=OPEN` · `PHYSICAL_USE_READY=false` · `MERGE_ALLOWED=false` · `PRODUCTION_AUTHORITY=false`。
