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
