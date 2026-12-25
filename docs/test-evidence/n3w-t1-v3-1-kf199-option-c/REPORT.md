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
