# [AGY] KF-199 最小隔离可行性试验报告

2026-12-24 · 执行体：`[AGY]`（Antigravity） · 基线产品代码：`ded732f921ac992e6a3686ae464fba1df9fb4acf`（`FIX-C` / `#853`） · 依据：[REMEDIATION_V3.md §2 KF-199](../n3w-t1-review/REMEDIATION_V3.md)

**状态：`FEASIBILITY_ONLY`（零产品代码修改）**。本报告仅在隔离临时目录（`/dev/shm`）用真实子进程、真实文件锁和真实 Unix 域套接字验证执行权交接边界，未修改 `tools/`、`host/`、`infra/`，未触碰任何已有 PR 分支、Docker 或物理 T1。

**环境**：Linux `6.18.65 x86_64` · Python `3.12.16` · `umask 022`。

---

## 1. 角色与执行权矩阵

| 角色 | 现行 V2.0（`ded732f`） | 方案 A 原型（激活者独占试运行） |
|---|---|---|
| 激活者（`activate_trial`） | 持 `updater-controller.lock` + `updater-switch.lock`，写 `SWITCHING` 后调用 `systemctl restart` | **唯一**允许启动候选试运行的角色：持双锁直接 `fork` → `PR_SET_PDEATHSIG(SIGKILL)` → `getppid()` 校验 → `NO_NEW_PRIVS` → `execve` 候选 |
| 独立 IPC 启动器（`bootstrap --serve-ipc`） | 看到 `SWITCHING` 且 `updater-switch.lock` 忙时写入 `VERIFYING` 并 `execv` 候选（**存在 TOCTOU**） | **仅允许**启动 `accepted` 已接纳槽（遇到未完试运行标记 `RESTORING`），**永不**凭锁忙启动候选 |
| 恢复者（`resume_recovery`） | 持 `updater-controller.lock`（不持切换锁），只拉起 `accepted` | 维持不变，永远只启动 `accepted` |
| 启动守卫/自检（`_GUARD_PROBES`） | 仅只读探针或终态校验，无业务执行权 | 维持不变，无候选试运行执行权 |

---

## 2. 实测结果总表（真实子进程 + 落盘执行标记）

实验脚本：[experiment_kf199_feasibility.py](experiment_kf199_feasibility.py)。每次候选/前代 `.pyz` 被实际执行时均向独立日志文件追加一行并 `fsync`，排除纯 stdout 误判。

### 实验 1：现行 V2.0 基线（未改动的 `tools/n3w_t1_core_updater_bootstrap.py`）

| 切点 | 激活者动作 | 候选执行次数 | 前代执行次数 | 终态 | 是否满足 V3.0 |
|---|---|---:|---:|---|---|
| `normal` | 正常持双锁 | 1（二次启动=前代） | 1 | `VERIFYING` | ✅ |
| `recovery_lock` | 恢复者仅持 `controller` 锁 | 0 | 1 | `RESTORING` | ✅ |
| `before` | 探锁前 `SIGKILL` | 0 | 1 | `RESTORING` | ✅ |
| `after` | 探锁后 `SIGKILL` | **1** | 0 | `VERIFYING` | ❌ |
| `written` | 写 `VERIFYING` 后 `SIGKILL` | **1** | 0 | `VERIFYING` | ❌ |
| `exec` | `execv` 前 `SIGKILL` | **1** | 0 | `VERIFYING` | ❌ |
| `fork` | 激活者 fork 未 exec 子进程后 `SIGKILL` | **1** | 0 | `VERIFYING` | ❌ |

### 实验 2：`os.register_at_fork` 关锁 + `execv` 前极限复查（证实独立拉起模型的 POSIX 不可行性）

| 切点 | 措施 | 候选执行次数 | 前代执行次数 | 退出码 / 终态 | 是否满足 V3.0 |
|---|---|---:|---:|---|---|
| `fork_atfork` | 子进程 `after_in_child` 显式关锁 | **0** | 1 | `0` / `RESTORING` | ✅（`fork` 可修） |
| `after` | `execv` 前再探一次锁 | 0 | 0（示例桩直接拒启） | `1` / `VERIFYING` | 部分（拒启） |
| `written` | `execv` 前再探一次锁 | 0 | 0（示例桩直接拒启） | `1` / `VERIFYING` | 部分（拒启） |
| `exec` | 最后一次探锁后、`execve` 前 `SIGKILL` | **1** | 0 | `0` / `VERIFYING` | ❌（**无法消除**） |

### 实验 3：方案 A 原型（`bootstrap --serve-ipc` 只认已接纳槽 + 激活者独占 `PR_SET_PDEATHSIG` 试运行子进程）

**3a. 独立 IPC 启动器（只认已接纳槽）：**

| 切点 | 候选执行次数 | 前代执行次数 | 终态 | 是否满足 V3.0 |
|---|---:|---:|---|---|
| `indep_recovery_lock` | 0 | 1 | `RESTORING` | ✅ |
| `indep_normal` | 0 | 1 | `RESTORING` | ✅ |
| `indep_after_kill` | 0 | 1 | `RESTORING` | ✅ |
| `indep_fork` | 0 | 1 | `RESTORING` | ✅ |

**3b. 激活者独占试运行子进程（真实 Unix 域套接字 `fd 3` + `LISTEN_PID`/`LISTEN_FDS`）：**

| 场景 | 激活者退出码 | 子进程退出码 | 候选执行次数 | 是否满足 V3.0 |
|---|---:|---|---:|---|
| `before_fork`（fork 前 `SIGKILL`） | `-9` | 未创建 | **0** | ✅ |
| `after_fork_before_prctl`（fork 后、`prctl` 前父死） | `-9` | `127`（`getppid()` 拦截） | **0** | ✅ |
| `after_prctl_before_exec`（`prctl` 后、`execve` 前父死） | `-9` | **`-9`**（内核立即强杀） | **0** | ✅ |
| `while_candidate_running`（服务 1 次 status 后父死） | `-9` | **`-9`**（内核立即强杀，无孤儿） | 1 | ✅ |
| `normal_trial`（正常握手 + 返回 `status` JSON） | `0` | `0` | 1 | ✅ |

---

## 3. 启动动作与进程死亡的先后保证分析

1. **为什么现行“systemd 独立拉起 IPC”不可能彻底消除间隙？**
   - `os.register_at_fork` 可以彻底关掉纯 `fork` 继承锁 FD 的漏洞（实验 2 中 `fork_atfork` 已验证 `0` 误启）。
   - 但在 POSIX / Linux 上，**没有原子系统调用**能让进程 B 一边检查进程 A 的 `flock`、一边保证 A 存活直到 B 完成 `execve`。实验 2 的 `exec` 切点证明：即使把检查贴到 `orig_execv` 前一行，只要 A 在“最后一次检查结束 → `execve` 进内核”之间被 `SIGKILL`，B 依然会执行候选。
2. **为什么方案 A（父进程独占试运行 + `PR_SET_PDEATHSIG(SIGKILL)`）可行？**
   - 独立启动器彻底失去“启动候选”的权限，任何外部拉起/重启/恢复永远只跑 `accepted`。
   - 只有持有双锁的激活者自己 `fork` 试运行子进程；子进程在 `execve` 前依次完成：关锁 FD → `prctl(PR_SET_PDEATHSIG, SIGKILL)` → 复核 `getppid() == parent_pid` → `prctl(PR_SET_NO_NEW_PRIVS, 1)` → 绑定监听套接字 `fd 3` → `execve`。
   - 诚实边界：在 Linux 上，`PR_SET_PDEATHSIG` 绑定的是 `fork` 它的线程/进程；在 SMP 多核下父进程 `SIGKILL` 与内核投递子进程 `SIGKILL` 之间仍有微秒级调度异步，但在 `execve` 前已经挂好死亡信号且正常路径需单线程激活者，不产生可持续存活的孤儿候选。若以后正式实现，须在激活者侧**明确确保单线程执行 `fork`** 并验证 `NoNewPrivileges` 与现网 unit 权限一致。

---

## 4. 提交另审的两条最小路径（不预设结论，待用户拍板）

### 方案 A：改为“激活者独占 `PR_SET_PDEATHSIG` 试运行 + `bootstrap --serve-ipc` 只认已接纳槽”
- **优点**：
  - 零新增常驻守护进程、不改 systemd unit 文件；
  - 彻底封死独立 IPC 启动器误选候选的 TOCTOU 窗口；
  - 激活者崩溃后内核立即强杀试运行子进程，不留孤儿。
- **代价与影响（必须提前说明）**：
  - 需改动固定启动器 `tools/n3w_t1_core_updater_bootstrap.py`，**必须走固定启动器独立打包与存量迁移**，不能随普通 OTA 顺带替换；
  - 试运行期间需临时占用或隔离试运行套接字；验证通过落盘 `COMMITTED` 后仍需一次 `systemctl restart n3w-t1-ha-ota-ipc.service` 由 systemd 正式接管（若正式接管失败，则回退 `accepted`）。

### 方案 B：按 V3.0 保底条款，暂缓 Updater 候选自更新签收
- **优点**：
  - 零固定启动器结构迁移风险；Manager、Broker、HA 三个业务组件的正常 OTA 与恢复不受影响；
  - 可先把 `KF-197`、`KF-192`、`KF-190`、`KF-189`、`KF-191`、`KF-194`、`KF-201`、`KF-196`、`KF-195` 收口；
  - Updater 侧仅加最小止血（如 `os.register_at_fork` 关锁，或直接禁用 `bootstrap --serve-ipc` 切换候选），等独立完成固定启动器迁移评审后再恢复自更新签收。
- **代价**：
  - 本轮交付不包含 Updater 自身在线升级签收。

---

## 5. 复现命令与未证明范围

```bash
umask 022
PYTHONPATH=tools python3 docs/test-evidence/n3w-t1-v3-kf199-feasibility/experiment_kf199_feasibility.py
```

**未证明范围（`not_proven`）**：本试验未启动真实 systemd 单元或 `n3w-t1-ha-ota-ipc.socket` 交接，未验证正式 `ha-recovery.pyz` 试运行、真实权限切换、ARM64 内核或存量主机固定启动器迁移，也未修改任何产品代码。

---

## 6. 用户决定：方案 B 及明确保底措施（[AGY] 追加，2026-12-24）

> 本节为追加条目，不改写第 1–5 节及其他执行体记录。KF-199 状态：**仍为 open（暂缓 Updater 自更新签收）**，不是已关闭。

### 6.1 用户决定原文要点

用户选择 **方案 B**，并明确：仅宣布“暂缓签收”不够——只要代码仍允许进入有风险的自更新流程，问题仍可能发生。保底措施要求：

1. 在进入自更新**准备**和**激活**流程前，阻断新的试运行；
2. 保留已有事务的安全恢复能力；
3. 保留已接纳程序（accepted slot）的完整性检查；
4. 不影响 Manager、Broker、HA 的正常升级入口，并通过回归验证；
5. 不删除旧版本及恢复材料；
6. 不要求普通用户修改配置。

优先从**正式发布**和**自更新准入入口**实施限制，避免为暂停自更新而引入复杂的固定启动器迁移；对已有设备，需核实是否存在其他可触发入口。

### 6.2 关于 `os.register_at_fork` 的定性

第 2 节 Exp1/Exp2 已证明：`os.register_at_fork` 只消除 **fork 切点**，对 **exec 切点**（POSIX 检查-执行 TOCTOU）无效，候选仍会被误执行。**单独增加 `os.register_at_fork` 只能解决部分异常场景，不能作为 KF-199 的完整修复，也不得据此关闭 KF-199。**

### 6.3 触发入口审计（只读，基于当前分支源码）

| 入口 | 位置 | 作用 | 是否固定启动器 | 计划处置 |
| --- | --- | --- | --- | --- |
| `ha-recovery.pyz arm-updater-trial --package` | `tools/n3w_t1_core_updater_ha_recovery_deploy.py` `bundle_main()` ~L1104–1118 | 自更新**准备**唯一 CLI 入口 | 否（随普通 OTA 更新） | **阻断**：返回稳定错误码，不暂存、不消费授权 |
| `arm_local_updater_trial()` | `tools/n3w_t1_core_updater_self_update.py` L305 | 暂存候选 PYZ，读取 `updater-trial-authorization.json`，调用 `arm_prepared_trial` | 否 | **阻断（主闸门）**：函数入口最先拒绝，早于任何文件写入与授权读取 |
| `arm_prepared_trial()` | `tools/n3w_t1_core_updater_bootstrap.py` L422 | 写 `ARMING`→`TRIAL` | 是 | 不改（仅被上述入口调用，源码内无其他调用方） |
| `--activate-updater-trial` / `activate_trial()` | bootstrap L33、L726、L804 | 自更新**激活** | 是 | 不改；无 systemd unit 调用；依赖已 armed 的 `TRIAL`，上游被阻断后无新 `TRIAL` 可激活 |
| `select_updater(ipc=True)` 候选分支 | bootstrap L458–484 | `SWITCHING` 且许可占用时选候选（KF-199 窗口所在） | 是 | 不改；无新 `TRIAL`/`SWITCHING` 则不可达 |
| `check-updater-release` / `archive-updater-release` | ha_recovery_deploy L1104；`tools/n3w_t1_core_updater.py` L96–118 | 只读校验/归档 | 否 | 保留（不进入试运行），输出中标注“自更新暂停，不可准入” |
| `--resume-updater-recovery`（30 s timer）、`resume_recovery`、`_verified_pyz`/accepted 校验 | bootstrap | 恢复与完整性检查 | 是 | **保持不变**（满足要求 2、3） |
| `ha-recovery.pyz --serve-ipc`、`product-update` | `n3w-t1-ha-ota-ipc.service`；`tools/n3w_t1_core_updater_product_entry.py` | Manager/Broker/HA 正常 OTA | 否 | 不改；回归验证（要求 4） |
| 正式发布流水线 | `.github/workflows/n3w-t1-core-updater-{homeassistant-target-binding,manager-a-to-b}-ci.yml`；`tools/n3w_t1_core_updater_signed_release.py`、`tools/n3w_t1_core_stack_release.py` | CI 均为 `contents: read`，不发布/签名 Updater 自更新包；Stack 发布不包含 Updater 自更新包；`infra/n3w-t1/updater-releases/` 仅有 README，`CURRENT_UPDATER_PRODUCTION_1_0_RELEASED=false` | — | 在 README 增加“KF-199 暂停期间不发布、不签发 Updater 自更新包与 `updater-trial-authorization.json`”的发布约束 |

审计结论：源码中能**新建**试运行的唯一路径是 `arm-updater-trial → arm_local_updater_trial → arm_prepared_trial`，且还需受保护的 `updater-trial-authorization.json`（普通用户无法产生）。在非固定启动器的准入入口加闸即可阻断新试运行，无需迁移固定启动器。

### 6.4 已有设备残余风险与核实方法

- 已部署设备上的固定启动器仍包含 `activate_trial`/候选选择代码，但它们只能作用于**已 armed 的 `TRIAL`**。`arm_prepared_trial` 的试运行寿命为 `min(300, expiry - now)` 秒，`_require_trial` 还校验同一 boot 与截止时间；超时或重启后由 30 s 恢复定时器回到 accepted slot。
- 因此存量残余仅限“闸门上线前已 armed、且仍在 ≤300 s 同一 boot 内”的事务。核实方法（只读，待用户在 Mac 侧备机执行，不在云端伪造）：确认 `updater-activation.json` 处于终态（`COMMITTED`/`ROLLED_BACK`），且不存在 `ARMING`/`TRIAL`/`SWITCHING`/`RESTORING`；同时确认设备上不存在有效期内的 `updater-trial-authorization.json`。
- 对存量设备不删除、不改写任何 release 目录或恢复材料（要求 5）；无需用户改配置（要求 6）。

### 6.5 最小实现与回归计划（待用户确认后实施）

1. 先写失败用例：`arm-updater-trial` 与 `arm_local_updater_trial` 被拒绝并返回 `updater_self_update_suspended_kf199`；断言不创建 slot 目录、不读取/消费授权、activation 记录不变。
2. 正对照：已有 `TRIAL`/`ARMING` 场景下 `resume_recovery` 仍能恢复到 accepted；accepted 完整性篡改仍被拒绝；release 与恢复材料未被删除。
3. 最小实现：在 `arm_local_updater_trial` 入口与 `bundle_main arm-updater-trial` 分支加硬闸门（常量开关，非用户配置），`check-updater-release` 输出加 `admissible=false` 标注；README 追加发布约束。**不改固定启动器。**
4. 全量回归：bootstrap / self_update / ha_recovery_deploy / ha_ipc / product_entry / Manager / Broker / HA OTA 相关测试，`/dev/shm` basetemp、`umask 022`，并记录证据。
5. 保留第 2 节失败负对照；KF-199 维持 open，直至固定启动器方案（方案 A 或等价）经独立评审与存量迁移验收后再恢复自更新签收。

`TEST_EVIDENCE_IDS=NONE_REQUIRED(report-append-only; no tests executed in this append)`
