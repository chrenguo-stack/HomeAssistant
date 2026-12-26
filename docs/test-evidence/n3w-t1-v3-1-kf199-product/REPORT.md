# KF-199 方案 C 最小产品实现验收与归档报告（[AGY] 工程自检）

- **执行体**：Antigravity (`Executed-by: Antigravity`)
- **日期**：2026-12-25
- **分支与基线**：
  - 开发分支：`feat/n3w-t1-v3-1-kf199-option-c`
  - 父提交（干净 FIX-D 产品基线）：`8969e5998e52eb9b57f78d044e8c5fd7403b32d5`（`feat/n3w-t1-fix-d`，产品源码等价于 `feat/n3w-t1-fix-c` `ded732f921ac992e6a3686ae464fba1df9fb4acf`，主干共同祖先 `main` `b9df0c826b0b2c2c2d3ec55d7a71637b874a510b`）
  - 可独立回退产品实现提交：`120afd6a556f2a3e741809f4d6e6b8a650fd531c`
  - 隔离验证参考边界：零代码依赖、零合入 `exp/n3w-t1-v3-1-kf199-option-c-feasibility`（`3fdde495`）或 `review/n3w-t1-remediation-v3-1-ded732f9`（`63aa8539`）；仅以纯追加方式引入 `REMEDIATION_V3_1.md` 原文并追加 §6 A2 增补条款。
- **门禁状态**：`KF_199=OPEN` · `PHYSICAL_USE_READY=false` · `MERGE_ALLOWED=false` · `PRODUCTION_AUTHORITY=false` · `TEST_EVIDENCE_IDS=EV-20261225-010,EV-20261225-011,EV-20261225-012`

## 1. 改动范围与极简架构核对

本轮严格限定为 **KF-199 方案 C 最小产品改动**，未修改其余 12 项整改（KF-197/192/190/189/191/194/201/195/196/193/200/198）及 Manager/Updater 职责边界：

| 文件 | 变更内容 |
|---|---|
| `tools/n3w_t1_core_updater_bootstrap.py` | 3 个派生逻辑状态（`NORMAL` / `PENDING_TRIAL` / `TRIAL_AWAITING_DECISION`，v2 记录不存阶段字段；显式识别旧 v1 记录且未完旧事务只安全恢复不转换）；2 类锁（`maintenance_lock -> state_dir_lock` 固定取锁顺序，移除 Switch 锁与长期 Controller 锁）；唯一已持锁签票核心 `_issue_trial_locked`（由 `issue_trial`、`issue_trial_systemd_guarded`、`arm_prepared_trial` 共同调用）；FIX-01 单次 `dir_fsync` `EIO` 锁内补偿吊销；FIX-02 A2 双重持久化故障保留两层错误并设置 `restart_forbidden=True`；FIX-03 默认 60s / 上限 300s / 授权到期截断 / 事务号 / 水位与授权消费防重放；FIX-04 `systemd` 作业与 `(ActiveState, SubState, MainPID)` 白名单校验 + 进程内 `state_dir_lock` 期间硬拦截 `systemctl` |
| `tools/n3w_t1_core_updater_self_update.py` | `arm_local_updater_trial` 单次连续持维护锁完成锁外 `systemd` 切换状态查询与锁内签票，统一路由至 `_issue_trial_locked` |
| `tools/n3w_t1_core_updater_v2_state.py` | `V2StateStore.lock()` 接入 `state_dir_lock_guard()`，阻断在状态目录锁内任何 `systemctl` 调用 |
| `tools/n3w_t1_core_updater_ha_ipc.py` | 主业务循环内发送 `READY=1` / `WATCHDOG=1`（无独立心跳线程），未转正试运行超期主动返回非零退出码 `75`，未设 `NOTIFY_SOCKET` 时保持 `Type=exec` 静默兼容；Socket Activation 模式下写入前锁外核验官方 `MainPID`+`fd/3`+cgroup、锁内纯本地 `/proc` 快速复核 |
| `tools/n3w_t1_core_updater_ha_recovery_deploy.py` | `BOOTSTRAP_UNITS` 纳入单实例 `n3w-t1-updater-activate.service`（按需触发不自动 enable），出厂登记写入 Option C v2 空闲记录，`arm-updater-trial` CLI 开启 `check_systemd=True` |
| `infra/n3w-t1/systemd/n3w-t1-updater-activate.service` | 新增单实例 `Type=oneshot` + `KillMode=control-group` 激活控制器单元 |
| `infra/n3w-t1/systemd/n3w-t1-updater-recovery.service` | 保持独立不依赖维护锁，补齐 `TimeoutStopSec=15s` 与 `KillMode=control-group` |
| `infra/n3w-t1/systemd/n3w-t1-ha-ota-ipc.service` | Stage-1 保持 `Type=exec` 滚动回退兼容，配置显式启动限流（`StartLimitIntervalSec=60s`、`StartLimitBurst=5`）、`RestartSec=1s` 与 `KillMode=control-group` |

## 2. FIX-01 ～ FIX-05 与 10 项独立复核反例映射结果

| 门禁 | 覆盖测试与原始结果 | 结论 |
|---|---|---|
| **FIX-01** | `test_fix01_single_continuous_maintenance_lock_and_lock_order_enforced`、`test_fix01_arm_prepared_trial_shares_same_core_for_ttl_and_eio`、`PROD-SYS-05`、`PROD-SYS-06`（`frozen_eio`/`guarded_eio`）：所有签票入口共用 `_issue_trial_locked`，维护锁连续获取 1 次，逆序取锁报 `updater_lock_order_violation`，单次 `dir_fsync` `EIO` 锁内补偿吊销至 `remaining_attempts=0`，下一次启动仅选 `accepted`（候选启动 0 次） | **PASS** |
| **FIX-02 (A2)** | `test_fix02_a2_dual_persistence_fault_and_storage_recovery_lifecycle[False/True]`、`PROD-SYS-06`（`a2_dual_fault`）：双故障抛出 `updater_persist_uncertain_dir_fsync_and_revoke_failed`（保留两层错误、`persistence_uncertain=True`、`restart_forbidden=True`、主动重启 0 次）；持续故障下候选启动 0 次、业务写入 0 次；存储恢复后独立正式 IPC 锁内复核全量绑定并持久消费 `1→0`，原期限内最多一次只读试用，未转正到期独立恢复且水位不降、授权不可重放 | **PASS** |
| **FIX-03** | `test_fix03_ttl_defaults_bounds_expiry_clamping_and_tx_validation`：产品默认 TTL 为 60s、上限 300s，拒绝 `0/-5/301/True/False/"60"/60.5` 及非法事务号，授权剩余更短时按较短值截断 | **PASS** |
| **FIX-04** | `test_fix04_strict_systemd_state_and_pid_whitelist`、`test_fix04_zero_systemctl_calls_allowed_inside_state_dir_lock`、`PROD-SYS-07`：严格校验 `list-jobs`、`show`、`MainPID` 与 `(ActiveState, SubState)` 白名单，锁内调用 `systemctl` 硬阻断（`audit_systemctl_calls_inside_state_dir_lock=0`） | **PASS** |
| **FIX-05 (10+1)** | `test_fix05_all_ten_independent_review_cases_pass_on_product` + `PROD-SYS-06`：历史实验 `3fdde495` 独立复核 5/10 项 `ok=false` 已原样归档至 `historical_independent_review_3fdde495.json`（`EV-20261225-010`）；产品双入口（`issue_trial` 与 `issue_trial_systemd_guarded`）10/10 项 + `a2_dual_fault` 全部 `ok=true` | **PASS** |

## 3. 产品级软件回归与真实 `systemd 255` 隔离验证结果

### 3.1 Python / 契约 / 打包回归（提交 `120afd6a556f2a3e741809f4d6e6b8a650fd531c`，`EV-20261225-011`）

- 6 套核心/契约/FIX-01～05/IPC/A2 套件（`test_n3w_t1_kf199_option_c_product.py`、`test_n3w_t1_core_updater_bootstrap.py`、`test_n3w_t1_core_updater_ha_ipc.py`、`test_n3w_t1_core_updater_a2.py`、`test_n3w_t1_core_updater_release_contract.py`、`test_n3w_t1_core_updater_signed_release.py`）：**353 passed, 1 skipped**
- 2 套自更新与出厂打包套件（`test_n3w_t1_core_updater_self_update.py`、`test_n3w_t1_core_updater_ha_recovery_deploy.py`，排除依赖 `paho` 的 2 项 Manager compose 用例）：**104 passed, 2 deselected**
- 2 套核心引擎与 Broker 套件（`test_n3w_t1_core_updater.py`、`test_n3w_t1_core_updater_broker_engine.py`）：**129 passed**
- **合计（10 套不重叠）**：**586 passed, 1 skipped, 2 deselected（本地无 `paho`）, 0 failed**。

### 3.2 真实 `systemd 255` 隔离产品接入验证（`verify_kf199_option_c_systemd.py`，`EV-20261225-012`）

原始脱敏证据文件：`docs/test-evidence/n3w-t1-v3-1-kf199-product/SYSTEMD_PRODUCT_EVIDENCE.json`（退出码 `0`，**10/10 PASS**）：

| 用例 | 对应目标 | 真实 `systemd 255` 关键观测 | 结果 |
|---|---|---|---|
| `PROD-SYS-01` | `SYS-F01` 冻结旧激活器清场 | `SIGSTOP` 冻结激活器被 `KillMode=control-group` 彻底终止（`alive=false`, `Result=signal`），`tx2(1.2.0)` 转正 | **PASS** |
| `PROD-SYS-02` | `SYS-F02` 在途 `restart` 排空 | 在途重启被拒（`updater_service_switch_in_progress`），排空后签票成功 | **PASS** |
| `PROD-SYS-03` | `SYS-F03` 异常退出后即时新事务 | 非零退出（`Result=exit-code`）后立即发起 `tx3(1.3.0)` 并转正 | **PASS** |
| `PROD-SYS-04` | `SYS-F04` 定时恢复与维护锁卡死独立恢复 | 到期前定时触发不误杀活票；激活器持 `.maintenance.lock` 卡死时，独立 `recovery.timer` 在 `3.928s` 内自动恢复 `1.0.0` | **PASS** |
| `PROD-SYS-05` | `SYS-F05` 单次连续维护锁无空窗 | `maint_lock_acquisitions=1`，严格满足 `maintenance_lock -> systemd_check -> state_dir_lock -> write_ticket` | **PASS** |
| `PROD-SYS-06` | `SYS-F06` + `FIX-04/05` + `A2` | 10 项独立复核反例 + `a2_dual_fault` 合计 11/11 全过 | **PASS** |
| `PROD-SYS-07` | `SYS-F07` 官方 `MainPID` 准入与锁内 0 `systemctl` | 官方 `MainPID=40078` 写放行，伪造实例拒写（`updater_ipc_not_official_instance`），`audit_systemctl_calls_inside_state_dir_lock=0` | **PASS** |
| `PROD-SYS-08` | `SYS-F08` 启动限流正反双面验证 | 候选 `1.1.0` 闪退自动恢复 `1.0.0` 未误触限流；持续崩溃循环触发限流（`ActiveState=failed`, `NRestarts=5`）且状态文件字节不变 | **PASS** |
| `PROD-SYS-09` | `SYS-F09` 切换窗口期写入零副作用 | 12/12 写请求全部拒绝（`updater_maintenance_active=12`, `accepted_writes=0`），只读 `status` 可用，零业务文件变更 | **PASS** |
| `PROD-SYS-10` | `Type=notify` + 看门狗 + 超期退出 + `Type=exec` 回退兼容 | `READY=1` 与主循环 `WATCHDOG=1` 稳定存活 >2.8s（超越 `WatchdogSec=2s`）；阻塞主循环被 `systemd` 看门狗击杀；未转正试运行到期主动返回 `status=75` 并自动恢复 `1.0.0`；切换回 `Type=exec` 运行旧版无通知槽 `0.9.0` 正常就绪 | **PASS** |

- **清理前后核查**：
  - 清理前：`/run/systemd/system/` 含 5 个 `n3w-kf199-prodtest-*` 临时单元，`/tmp/n3w-kf199-prodtest` 存在。
  - 清理后：`unit_files_remaining=[]`、`loaded_units_remaining=[]`、`work_root_exists=false`、`daemon_reload_rc=0`、`cleanup_ok=true`。

## 4. 未证明范围、剩余风险与备用 T1 `T1-C01 ～ T1-C05` 准备方案（待单独授权）

- **本轮未证明范围（单列）**：
  1. 真实 ARM64 备用 T1 硬件与 `SO_PEERCRED (uid=999)` 跨容器真实 Manager/Broker/HA 联调；
  2. 物理断电在真实 eMMC/文件系统块层的 `fsync` 耐久行为（`T1-C04`）；
  3. 实机冷启动、存量 9 阶段记录真实迁移、两步从 `Type=exec` 切换至 `Type=notify` + `WatchdogSec` 以及实机超时/限流参数最终定值（`T1-C05`）；
  4. 依赖 `paho-mqtt` 的 2 项 `test_empty_factory_composes_and_retries_with_real_manager` 用例（本云端系统 `pipx pytest` 环境未装 `paho`，需由 GitHub CI 或完整 `.venv` 覆盖）。
- **备用 T1 `T1-C01 ～ T1-C05` 执行前置准备（等待单独授权，本轮未触碰实机）**：
  - `T1-C01`：备用机登记正式包与固定启动器，实测一次试运行、同进程转正与业务读回；
  - `T1-C02`：注入候选闪退、主循环卡死及连续崩溃，实测实机通知/看门狗/启动限流实际耗时分布以定值；
  - `T1-C03`：实测激活器被杀/持锁卡死后 `n3w-t1-updater-recovery.timer` 独立恢复；
  - `T1-C04`：签票、消费、转正、撤权及清票 5 个落盘断点物理断电与冷启续办；
  - `T1-C05`：新装、存量两步 `Type=exec -> Type=notify` 迁移与旧版回退兼容性及 Manager/Broker/HA 回归。

---

## 5. 第一轮定向修复与正式入口复验（`PROD-FIX-01` ～ `PROD-FIX-06`，`[AGY]` 工程自检）

- **承接复核结论**：针对 `37f3af96d9a9b2903de0f3461aac0b8816c69213` 的独立复核结论（`CHANGES_REQUIRED`，4 P0 + 2 P1），基于分支 `feat/n3w-t1-v3-1-kf199-option-c` 追加可独立回退的产品修复提交 `694d60a2cafb6dfc5fa6c5985b49e9b724eea5ec`（Tree SHA：`1caa03b4bbf14ce02c7be199371cb4039fb5d65f`）。
- **新增证据 ID**：`EV-20261225-013`（`37f3af96` 原始 7/7 红灯基线复现，`outcome=FAIL`）、`EV-20261225-014`（完整依赖 `.venv` 全量 10 套 610 passed / 1 skipped / 0 failed + 7 项独立复核测试连续 2 轮 7/7 PASS）、`EV-20261225-015`（真实 `systemd 255` 正式 CLI 入口 `PROD-SYS-01～13` 13/13 PASS、锁内 `systemctl=0`、`cleanup_ok=true`）。
- **门禁状态保持不变**：`KF_199=OPEN` · `PHYSICAL_USE_READY=false` · `MERGE_ALLOWED=false` · `PRODUCTION_AUTHORITY=false`。

### 5.1 先红后绿基线复现与 `PROD-FIX-01` ～ `PROD-FIX-06` 修复清单

原始红灯复现留档：`red_repro_review_37f3af96.txt`（未改产品代码在 `37f3af96` 上复现 7/7 FAIL，exit code 1）；修复后两轮绿灯与全量回归留档：`green_regression_694d60a2.txt`（Commit A `694d60a2` 连续两轮 7/7 PASS）。

| 修复项 | 级别 | 产品改动定位（文件 / 函数 / 行号） | 红灯基线（`37f3af96`） | 绿灯复验（`694d60a2`） |
|---|---|---|---|---|
| **PROD-FIX-01** | P0 | `tools/n3w_t1_core_updater_bootstrap.py`：`_require_controller_unit`（L1934）、`delegate_controlled_unit`（L1945）、`HostRuntime.trigger_recovery_unit`（L2144）、`controlled_restart_ipc`（L2158）、`_revoke_failed_activation_for_recovery`（L2300）、`_finish_recovery`（L2318）、`activate_trial`（L2439）、`resume_recovery`（L2581）、`main`（L2616）；`infra/n3w-t1/systemd/n3w-t1-updater-activate.service`（增加 `OnFailure=n3w-t1-updater-recovery.service`） | `test_inactive_controller_cgroup` FAIL（非归属控制器到达 `restart_ipc`） | 7/7 + `PROD-SYS-11`/`13` PASS（默认强制校验期望单元 cgroup；激活失败仅锁内吊销 Step 1 并委托独立 `recovery.service` 在自身 cgroup 执行 Steps 2-4） |
| **PROD-FIX-02** | P0 | `tools/n3w_t1_core_updater_bootstrap.py`：`_verify_formal_ipc_launch_context`（L1963）、`main`（L2616，消费前前置校验 `LISTEN_PID`/`LISTEN_FDS`/`fd/3` 监听 UNIX 套接字及 `ipc_unit` cgroup，无调试后门） | `test_non_socket_launch` FAIL（无 socket activation 仍消费 `1→0` 并尝试 `execve`） | 7/7 + `PROD-SYS-12` PASS（报错 `updater_ipc_socket_activation_required`，`remaining_attempts=1`、候选启动 0 次） |
| **PROD-FIX-03** | P0 | `tools/n3w_t1_core_updater_bootstrap.py`：`_read_trial_authorization_locked`（L680）、`_ensure_trial_authorization_binding_locked`（L719）、`_verify_trial_authorization_binding_locked`（L775）、`_cleanup_trial_authorization_locked`（L801）、`_issue_trial_locked`（L1095）、`select_updater_with_context`（L1513）、转正/回退终态后清理授权文件；升级 `test_fix02` 移除手工回写并接入真实重启计数 | `test_a2_changed_authority` FAIL（篡改原授权 `manifest_sha256` 后仍选候选） | 7/7 + `test_prod_fix03`（6 组正负对照）+ `test_fix02` PASS（自然 `['dir','file']` 双故障保留票据，存储恢复端到端重核原授权与清单绑定） |
| **PROD-FIX-04** | P0 | `tools/n3w_t1_core_updater_bootstrap.py`：`_issue_trial_locked`（L1095 验权即锚定绝对单调/墙钟上限，水位后落盘前复核）、`select_updater_with_context`（L1513 重校验前置至写 `1→0` 前，写前与落盘后双次复核单调时钟且越界绝不补票）、`main`（L2616 `execve` 前最终复核） | `test_expiry_during_watermark` 与 `test_consume_expiry_during_checks` FAIL | 7/7 + `test_prod_fix04`（含写前、落盘后、`execve` 前三点越界）PASS（0 候选启动、绝不恢复已消费次数） |
| **PROD-FIX-05** | P1 | `tools/n3w_t1_core_updater_bootstrap.py`：`registered_maintenance_idle`（L273，缺维护目录直接 fail-closed 报 `updater_registered_maintenance_missing`，运行时绝不自动 `mkdir`）；`tools/n3w_t1_core_updater_ha_recovery_deploy.py`：`_enroll_factory`（L930 创建维护目录）、`install_factory`（L1043 仅空白主机首次登记允许缺失） | `test_missing_maintenance` FAIL（缺目录静默 `yield` 无锁放行） | 7/7 + `test_prod_fix05` PASS（明确拒绝、不建目录、0 签票） |
| **PROD-FIX-06** | P1 | `tools/n3w_t1_core_updater_self_update.py`：`arm_local_updater_trial`（L305，外层单次连续 `maintenance_lock`，将 OpenSSL 验签、归档检查、非 pyz 校验与候选暂存移出 `store.lock()`，末尾毫秒级 `store.lock()` 短锁复核后原子签票） | `test_preflight_lock` FAIL（OpenSSL 验签时持有 `state_dir_lock`） | 7/7 + `test_prod_fix06`（慢验签期间并发独立恢复线程立即获取 `state_dir_lock`）PASS |

### 5.2 完整依赖 10 套软件回归与 Docker 路径兼容修复（Commit A `694d60a2`，`EV-20261225-014`）

- 将 `tools/n3w_t1_core_updater_ha_recovery_deploy.py` 中的 `/usr/bin/docker` 提取为模块常量 `DOCKER_BIN`（L333），并在 `tests/tools/test_n3w_t1_core_updater_ha_recovery_deploy.py` 的 `test_runtime_candidate_preserves_production_hybrid_binding_contract` 中通过 `shutil.which("docker")` 注入，消除跨环境路径硬编码。
- 在完整依赖 `.venv`（含 `pytest`、`paho-mqtt`、`jsonschema`、`cryptography`、`pyyaml`）与 `umask 022` 下执行全部 10 套不重叠 updater 套件（0 deselected）：**610 passed, 1 skipped（缺少外部冻结 HA 归档）, 0 failed**；原被排除的 2 项 `test_empty_factory_composes_and_retries_with_real_manager[False/True]` 与 `test_runtime_candidate_preserves_production_hybrid_binding_contract` 全部 **PASS**。
- 独立复核脚本 `test_kf199_product_review.py` 在 Commit A 上连续执行两轮：**Round 1: 7 passed (1.01s)**、**Round 2: 7 passed (1.37s)**。

### 5.3 真实 `systemd 255` 正式入口复验（Commit A `694d60a2`，`EV-20261225-015`）

- 更新 `tests/tools/verify_kf199_option_c_systemd.py`：移除绕开正式入口的 `_helper_*` 快捷路径，隔离单元直接由 `infra/n3w-t1/systemd/n3w-t1-*` 正式模板派生，所有 IPC / 激活 / 恢复服务统一执行正式 `boot.main(...)` 入口（`official_entry_used=true`）。
- 原始证据文件：`SYSTEMD_PRODUCT_EVIDENCE.json`（退出码 `0`，**13/13 PASS**）：
  - `PROD-SYS-01` ～ `PROD-SYS-10`：全部 **PASS**（含 `PROD-SYS-01`/`04` 验证终态自动清理 `updater-trial-authorization.json`）。
  - `PROD-SYS-11`（新增负向）：直接 CLI 与异单元 `systemd-run --unit=n3w-kf199-prodtest-foreign.service` 调用 `--activate-updater-trial` / `--recover-updater` / `--resume-updater-recovery` 6/6 全部拒斥（`updater_controller_unit_mismatch`），0 次 IPC 重启，状态文件字节零变更 -> **PASS**。
  - `PROD-SYS-12`（新增负向）：缺失 socket activation 直接调用正式 `boot.main(["--serve-ipc"])` 拒斥（`updater_ipc_socket_activation_required`），`remaining_attempts` 保持 `1`，候选启动 `0` 次 -> **PASS**。
  - `PROD-SYS-13`（新增委托）：真实 `activate.service` 内候选校验失败后，在短锁内吊销 Step 1 并经 `trigger_recovery_unit()` 正常委托独立 `recovery.service` 在其自身 cgroup 完成 Steps 2–4（`recovery_unit_result.Result=success`、`ExecMainStatus=0`、`final_accepted_version=1.0.0`、`watermark_preserved=1.1.0`、`grant_cleaned=true`、`ipc_healthy=true`）-> **PASS**。
- 锁内 `systemctl` 审计实测：**`audit_systemctl_calls_inside_state_dir_lock=0`**；清理前后核查：**`cleanup_ok=true`**（`unit_files_remaining=[]`、`loaded_units_remaining=[]`、`work_root_exists=false`）；`product_sha256` 完整绑定 Commit A 全部 5 个产品 Python 模块及 3 个正式 systemd 单元模板。

### 5.4 `.github/workflows/` 触发策略只读核查结论

对 `.github/workflows/` 下全部 84 个工作流只读排查（未改动任何工作流文件）：涉及 updater / bootstrap / 安全门禁的 6 个工作流（`n3w-t1-core-updater-homeassistant-target-binding-ci.yml`、`n3w-t1-core-updater-manager-a-to-b-ci.yml`、`n3w-t1-fresh-bootstrap-deployable-payload-ci.yml`、`n3w-t1-fresh-install-exact-arm64-ci.yml`、`n3w-t1-ha-bootstrap-isolated-ci.yml`、`public-repository-safety-ci.yml`）仅在 `pull_request`、`workflow_dispatch`、`workflow_call` 或 `push: branches: [main]` 时触发，未对 `feat/*` 分支直接 push 开放触发；因此在未开 PR 的情况下直接推送 `feat/n3w-t1-v3-1-kf199-option-c` 不触发 GitHub Actions 属于仓库既有策略行为。

---

## 6. 第二轮定向收口与入口级终审复验（`R2-01` ～ `R2-06`，`[AGY]` 工程自检）

- **承接复核结论**：针对 `ed910ac54f1a5be6cc85cfe6a0e8f2ce6dab7f45` 双模型交叉复核结论（`CHANGES_REQUIRED`，0 P0 / 3 P1 / 3 P2 及格式清理）与补充的 `ha_ipc.py` 超期入口反例，基于 `feat/n3w-t1-v3-1-kf199-option-c` 追加可独立回退的产品收口提交 `f2b7c4745e2b4733dd5eb129c3b340cfd355039e`（Tree SHA：`7bce8d1dc19c6c66a26b67da08283a5fa04c3338`），严守极简架构红线（3 派生逻辑状态、2 类锁、0 新增常驻进程/数据库、唯一 `_issue_trial_locked`），零修改 `install()`、`install_factory()`、`arm_local_updater_trial()`、`.github/workflows/` 及 `REMEDIATION_V3_1.md` 历史原文与 §6 A2。
- **新增证据 ID**：`EV-20261226-001`（`ed910ac5` 红灯基线复现，`outcome=FAIL`）、`EV-20261226-002`（`f2b7c474` 完整依赖 `.venv` 10 套回归连续两轮 623 passed / 1 skipped / 0 failed + 7 项独立复核连续两轮 7/7 PASS + `R2-01`～`R2-04` 13/13 PASS）、`EV-20261226-003`（`f2b7c474` 真实 `systemd 255` 正式入口 13/13 PASS、全轮累计锁内 `systemctl=0/151`、`OnFailure` 幂等实测、`cleanup_ok=true`）。
- **门禁状态保持不变**：`KF_199=OPEN` · `PHYSICAL_USE_READY=false` · `MERGE_ALLOWED=false` · `PRODUCTION_AUTHORITY=false`。

### 6.1 先红后绿基线复现与 `R2-01` ～ `R2-06` 收口清单

原始红灯复现留档：`red_repro_r2_ed910ac5.txt`（未改产品代码在 `ed910ac5` 上复现全部 11 项观察 + `ha_ipc.py` 启用/未启用看门狗超期入口仍发 `READY=1`/`WATCHDOG=1`）；收口后双轮全量回归留档：`green_regression_r2_f2b7c474.txt`。

| 收口项 | 级别 | 产品改动定位（文件 / 函数 / 行号） | 红灯基线（`ed910ac5`） | 绿灯复验（`f2b7c474`） |
|---|---|---|---|---|
| **R2-01** | P1 | `tools/n3w_t1_core_updater_bootstrap.py`：`_run_systemctl_control`（L2001–2021）、`delegate_controlled_unit`（L2024–2041）、`HostRuntime.restart_ipc`（L2271–2290）、`trigger_recovery_unit`（L2292–2305）、`ipc_has_inflight_job_or_transition`（L2307–2340）、`_running_identity`（L2383–2402）、`_finish_recovery`（L2503–2629，Step 2 锁外检测未完作业/过渡态时绝不跳过 `controlled_restart_ipc`） | `socket start TimeoutExpired` 穿透 `activate_trial`，`delegate calls 0`，`OnFailure` 遗留 `PENDING_TRIAL(1)` 选出候选 | `test_r2_01_*`（4 组单测）PASS：超时统一转为 `updater_runtime_command_timeout`，执行短锁撤权并委托 `recovery.service`；在途作业/过渡态不跳过同步重启，保留 `query_systemd_switch_state` 原 `updater_systemd_query_timeout` 语义 |
| **R2-02** | P2 | `tools/n3w_t1_core_updater_bootstrap.py`：`_verify_formal_ipc_launch_context`（L2044–2187，消费前增加监听路径 `lstat`/防符号链接/`S_ISSOCK`/属主与权限/父目录校验及 `/proc/net/unix` `St=01` 唯一 inode 绑定校验，兼容 `SocketGroup=0/999`，不比较 sockfs/fs inode、不发起主动 `connect()`） | 监听后删除路径保留 `fd/3` 仍消费票据（`remaining=0`）并执行 `execve` | `test_r2_02_*`（2 组负向：删路径保留 `fd/3`、删后同路径重建新套接字）PASS：`remaining_attempts=1`、候选启动 `0` 次 |
| **R2-03** | P1/P2 | `tools/n3w_t1_core_updater_bootstrap.py`：`_ensure_trial_authorization_binding_locked`（L730–805）、`_issue_trial_locked`（L1128–1323）、`arm_prepared_trial`（L1326–1367，强制 `require_existing_authorization=True` 与严格 4 字段）、`issue_trial`（L1370–1450）、`issue_trial_systemd_guarded`（L1453–1507，显式 `False` 时写 `auto_generated: true`、替换前异常锁内清理并保留水位、`SIGKILL` 后安全清理自动生成孤儿、绝不触碰外部预置文件或已替换 A2 记录） | 预置授权消失被自动重建且放行候选；程序化中止后残留授权阻塞下次 `1.2.0` 签票 | `test_r2_03_*`（4 组单测含预置缺失/异常中止/`SIGKILL` 孤儿/外部预置不误删与 A2 双故障回归）PASS |
| **R2-04** | P1 | `tools/n3w_t1_core_updater_bootstrap.py`：`main`（L2877–2882，最终单调时钟复核移至 `os.environ.copy()` 与 `exec_argv` 构造完毕后紧邻 `os.execve()`，超期拒启且绝不补票）；`tools/n3w_t1_core_updater_ha_ipc.py`：`UnixSocketHaOtaServer._serve`（L842–896，在首次发送 `READY=1`/`WATCHDOG=1` 及接收业务前先执行 `_trial_expired_without_commit()` L819–840） | `main()` 构造环境间隙超期仍 `execve`；`ha_ipc.py` 入口超期 1s 仍先发 `READY_COUNT=1`（`watchdog=True` 时 `WATCHDOG_COUNT=1`） | `test_r2_04_*`（3 组单测，同时覆盖 `watchdog=False/True`）PASS：`READY_COUNT==0`、`WATCHDOG_COUNT==0`、`BUSINESS_DISPATCH_COUNT==0`、`EXIT_CODE==75`、`REMAINING_ATTEMPTS==0` |
| **R2-05** | P2 | `tests/tools/verify_kf199_option_c_systemd.py`：`run_all_scenarios`（`PROD-SYS-06` L865 对齐自然 `['dir','file']` 双故障；`PROD-SYS-11` L1120 精确断言异单元 `updater_controller_unit_mismatch`；`PROD-SYS-13` L1221 实测主动委托 + `OnFailure` 幂等；L1215–1264 全轮累计锁内 `systemctl` 审计） | 仅单场景审计；`PROD-SYS-11` 未精确匹配错误码；`PROD-SYS-06` 双故障使用手工构造 | 真实 `systemd 255` 13/13 PASS：全轮累计 `systemctl` 锁内 `0/151`（`forbidden=0`）；`PROD-SYS-11` 6/6 精确匹配 `updater_controller_unit_mismatch`；`PROD-SYS-13` `recovery_executions=2`、`recovery_ipc_restarts=1`、终态 SHA-256 幂等 `true` |
| **R2-06** | 低风险 | `tests/tools/test_n3w_t1_kf199_option_c_product.py`（Commit A 清除文件末尾多余空行）；`docs/test-evidence/n3w-t1-v3-1-kf199-product/REPORT.md`（Commit B 清除文件末尾多余空行） | `git diff --check 8969e599..ed910ac5` 报 2 处 EOF 多余空行 | `git diff --check 8969e599..HEAD` **零告警** |

### 6.2 全量 10 套软件回归双轮汇总（Commit A `f2b7c474`，`EV-20261226-002`）

- 完整依赖 `.venv`（`pytest`、`paho-mqtt`、`jsonschema`、`cryptography`、`pyyaml`，`umask 022`，`0 deselected`）：
  - **Round 1**：**623 passed, 1 skipped（外部冻结 HA 归档）, 0 failed**（`84.15s`）
  - **Round 2**：**623 passed, 1 skipped（外部冻结 HA 归档）, 0 failed**（`80.55s`）
- 7 项独立复核脚本 `test_kf199_product_review.py` 连续两轮：**Round 1: 7 passed (1.03s)**、**Round 2: 7 passed (1.00s)**。
- 本轮专项 `R2-01` ～ `R2-04`（`-k test_r2_`）：**13 passed (1.66s)**；Manager compose (`paho-mqtt`) 与 Docker hybrid binding 3 项用例：**3 passed (7.48s)**。

### 6.3 真实 `systemd 255` 正式入口全量复验（Commit A `f2b7c474`，`EV-20261226-003`）

- 原始证据：`SYSTEMD_PRODUCT_EVIDENCE.json`（`systemd 255 (255.4-1ubuntu8.18)`，`official_entry_used=true`，`overall_pass=true`，**13/13 PASS**）：
  - **全轮累计锁内审计**：`cumulative_audit.total_systemctl_calls=151`、`systemctl_calls_inside_state_dir_lock=0`、`forbidden_systemctl_events=0`。
  - **`PROD-SYS-06`**：11/11 PASS，其中 `a2_dual_fault` 自然 `faults=["dir", "file"]` 触发 `updater_persist_uncertain_dir_fsync_and_revoke_failed` 且磁盘自然保持 `remaining=1`。
  - **`PROD-SYS-11`**：6/6 PASS，直接 CLI 与异单元 `systemd-run` 均精确输出 `updater_controller_unit_mismatch`，0 次 IPC 重启，状态字节零变更。
  - **`PROD-SYS-13`（主动委托 + `OnFailure` 真实叠加幂等实测）**：`original_transaction_id="tx-prodsys13-deleg"`、`activate_unit_rc=1`、`recovery_executions=2`（第 1 次由主动委托触发、`ipc_restarts=1` 将版本回切 `1.0.0`；第 2 次由 `OnFailure=recovery.service` 触发、`ipc_restarts=0` 且 `activation.json`/`installed.json` 前后 SHA-256 完全一致）、`recovery_ipc_restarts=1`、`terminal_state_sha256_idempotent_across_onfailure=true`、`watermark_preserved="1.1.0"`、`grant_cleaned=true`、`ipc_healthy=true`。
  - **隔离清理与 SHA-256 绑定**：`cleanup_ok=true`（`unit_files_remaining=[]`、`loaded_units_remaining=[]`、`work_root_exists=false`、`daemon_reload_rc=0`）；`product_sha256` 全部 8 个产品模块与正式单元模板（含本轮修改的 `n3w_t1_core_updater_bootstrap.py` 与 `n3w_t1_core_updater_ha_ipc.py`）与 Commit A `f2b7c474` **8/8 100% 一致**。

---

## 7. Round 2.1 极小外科补丁与终审复验（唯一阻塞项 `P1-R2-01`，`[AGY]` 工程自检）

- **承接复核结论**：针对 `539137a66c706e45845ceeec12393009c6ccadbd` 独立终审结论（`R2-01` ～ `R2-06` 全部 PASS，仅 1 项 P1 阻塞项 `P1-R2-01`：终态转正临时文件 `fsync` 期间跨过单调截止点或候选子进程已以退出码 `75` 退出后，控制器仍执行 `os.replace()` 发布 `COMMITTED`），严格在 `feat/n3w-t1-v3-1-kf199-option-c` 上追加可独立回退的极小外科补丁 Commit A `7018878a2177b0a78b6cf610ba7961c39f166601`（Tree SHA：`554cd19820bf4b7ca94001fbee244d31a2e11f83`）。
- **硬冻结范围核证**：Commit A 仅修改 **2 个文件**（`tools/n3w_t1_core_updater_bootstrap.py` 与 `tests/tools/test_n3w_t1_kf199_option_c_product.py`），未触碰 5 项冻结 P2（`P2-R2-01` ～ `P2-R2-05`），零改动 `ha_ipc.py`、`self_update.py`、`ha_recovery_deploy.py`、`v2_state.py`、3 个 systemd 单元模板、`.github/workflows/`、`verify_kf199_option_c_systemd.py` 及 `REMEDIATION_V3_1.md`。
- **新增证据 ID**：`EV-20261226-004`（`539137a6` 原始 2/2 红灯基线复现，`outcome=FAIL`）、`EV-20261226-005`（`7018878a` 独立复核脚本 `20 passed` + 4 项 `P1-R2-01` 专项全过 + 连续两轮完整 10 套 627 passed / 1 skipped / 0 failed）、`EV-20261226-006`（`7018878a` 真实 `systemd 255` 正式入口 13/13 PASS、全轮累计锁内 `systemctl=0/151`、`cleanup_ok=true`、8 文件 SHA-256 100% 绑定且其余 7 个未改文件与 `f2b7c474` 完全一致）。
- **门禁状态保持不变**：`KF_199=OPEN` · `PHYSICAL_USE_READY=false` · `MERGE_ALLOWED=false` · `PRODUCTION_AUTHORITY=false`。

### 7.1 `P1-R2-01` 精确改动点与先红后绿实测对照

原始红灯复现留档：`red_repro_r2_1_539137a6.txt`；修复后绿灯全量回归留档：`green_regression_r2_1_7018878a.txt`。

- **核心修补位置**（`tools/n3w_t1_core_updater_bootstrap.py`）：
  1. `_write_record_staged`（L991–1043，哨兵 `_WRITE_RECORD_STAGED_IMPL` L1046）：新增默认 `None` 的可选参数 `pre_replace_check: Callable[[], None] | None = None`，在临时文件写入、`flush()`、`os.fsync(stream.fileno())` 并关闭 fd 之后、紧邻 `os.replace()` 之前（L1011–1012）调用；抛错时 `replaced=False`，`finally` 自动清理未发布临时文件且不触碰原 `ACTIVATION_RECORD`，其余写盘路径保持 `pre_replace_check=None`。
  2. `activate_trial`（L2644–2815）内联纯内存/内核回调 `_pre_commit_replace_check`（L2767–2772）：仅在发布终态 `committed` 记录调用 `_write_record_staged(..., pre_replace_check=_pre_commit_replace_check)` 时依次核验 `runtime.require_same_process(candidate_path, identity)` 与 `_trial_live_v2(cur_trial, boot_sha256, now)`。**严禁且未重做 `_verified_pyz()` 全盘哈希**（复用已核验 `candidate_path`，并经 `test_p1_r2_01_normal_commit_before_deadline_succeeds_without_rehash` 断言 `rehash_during_staged == []`）；同时保留对既有测试 4 参数桩的兼容快路径与 `os.replace()` 后 `dir_fsync` 失败不回滚掩盖的既有语义。
- **先红后绿对照**：
  - **红灯基线（`539137a6`）**：`commit_boundary.py::test_no_late_publication[terminal]` FAIL（`deadline+0.151s` 仍执行终态 `os.replace()` 发布 `COMMITTED` `1.1.0`，`delegations=0`）；`process_boundary.py::test_expired_child_cannot_be_promoted` FAIL（真实候选子进程以 `75` 退出后 `deadline+0.070s` 仍发布 `COMMITTED` `1.1.0`，`recovery calls=0`）。
  - **绿灯复验（`7018878a`）**：
    - 独立复核脚本（`commit_boundary.py` + `process_boundary.py` + `guard_control.py` + `independent.py`）：**20 passed in 11.12s**（`stall=terminal` 与 `process_boundary.py` 均 `0` 次终态替换、保留 `accepted=1.0.0`、`remaining=0`、触发 `recovery` 委托 `1` 次、下次选 `1.0.0`）。
    - 新增 4 组正式回归（`tests/tools/test_n3w_t1_kf199_option_c_product.py -k test_p1_r2_01_`）：**4 passed in 6.05s**（① 截止前正常转正且 0 次 `.pyz` 重哈希；② 终态临时文件 `fsync` 跨期阻断替换、清理临时文件、保水位 `1.1.0` 与消费历史并回退 `1.0.0`；③ 真实 `UnixSocketHaOtaServer` 候选子进程退出 `75` 期间阻断转正并触发恢复；④ 替换成功后父目录 `dir_fsync` 失败仍抛 `updater_persist_failed_dir_fsync` 且不误触发回滚掩盖）。

### 7.2 双轮全量 10 套软件回归与真实 `systemd 255` 摘要刷新（Commit A `7018878a`）

- **全量 10 套不重叠 updater 回归（完整依赖 `.venv`，`umask 022`，`0 deselected`）**：
  - **Round 1**：**627 passed, 1 skipped（外部冻结 HA 归档）, 0 failed**（`106.00s`）
  - **Round 2**：**627 passed, 1 skipped（外部冻结 HA 归档）, 0 failed**（`98.82s`）
- **真实 `systemd 255` 正式入口复验（`SYSTEMD_PRODUCT_EVIDENCE.json`，`EV-20261226-006`）**：
  - **13/13 PASS**（`official_entry_used=true`、`overall_pass=true`）；
  - 全轮累计锁内审计：`total_systemctl_calls=151`、`systemctl_calls_inside_state_dir_lock=0`、`forbidden_systemctl_events=0`；
  - `PROD-SYS-13`：`recovery_executions=2`、`recovery_ipc_restarts=1`、`terminal_state_sha256_idempotent_across_onfailure=true`；
  - 隔离清理：`cleanup_ok=true`（0 残留单元、0 残留目录、`daemon_reload_rc=0`）；
  - 8 文件 SHA-256 绑定：**8/8 与 Commit A `7018878a` 100% 一致**（仅 `tools/n3w_t1_core_updater_bootstrap.py` 刷新为 `35f89a9a65220c966f646ca302a44a662a0404a07b8b87b13c79fc0df716933c`，其余 7 个未改文件/模板 SHA-256 与 `f2b7c474` 完全相同）。
