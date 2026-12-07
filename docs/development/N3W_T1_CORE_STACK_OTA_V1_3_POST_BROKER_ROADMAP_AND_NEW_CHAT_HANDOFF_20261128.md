# N3-W T1 Core Stack OTA V1.3 — Post-Broker 后续任务编排与新对话交接文档 (2026-11-28)

> 上位产品架构权威：`docs/development/N3W_T1_CORE_STACK_OTA_PRODUCT_ARCHITECTURE_V1.3_20261123.md`
> 历史阶段闭环权威：
> - Home Assistant V1.3 物理验收：`docs/development/N3W_T1_OTA_V1_3_R8V13_14_FINAL_ACCEPTANCE_CLOSURE_20261127.md`（`CLOSED_PASS`）
> - Broker（Mosquitto）V1.3 物理验收：`docs/development/N3W_T1_BROKER_OTA_V1_3_BOTA09_FINAL_ACCEPTANCE_CLOSURE_20261127.md`（`CLOSED_PASS`）

```text
HANDOFF_SCHEMA=gh.n3w-t1-ota-v1-3-roadmap-handoff/1
HANDOFF_DATE=2026-11-28
TARGET_REPOSITORY=chrenguo-stack/HomeAssistant_Anti
BASE_BRANCH=feat/t1-broker-ota-v1-3-20261127
BOTA08_LIVE_TESTED_PRODUCT_HEAD=626f6c80a650ba58f96d69a510a03090df7ae8d8
CONVERGED_PRODUCT_SOURCE_HEAD=d679188b707c3c7af10f5382176cef98da4ff1f8
LIVE_TESTED_RECOVERY_PYZ_SHA256=6d49417ee2917cfc17c85ef3032e1ae4dfbd17e2d95751bead970bb4fca94686
BOTA091_CANDIDATE_PYZ_SHA256=3dbd3dde031c3192efa4e2bd0ff9c91b317e4ca246f99fad7491ae60f1a8abab
BOTA091_CANDIDATE_PYZ_SIZE=628904
BOTA091_CANDIDATE_MANIFEST_SHA256=d71c03d99e87c84b18a9e3b9fa3773be852f5d138c2074e6af0b5b59d8341eb9
BOTA091_LOCAL_CI=432_PASSED_2_SKIPPED_0_FAILED

HA_PRE_R9_HARDENING_REPORT=docs/development/N3W_T1_OTA_V1_3_R8_BASELINE_67698521_A2_VERIFICATION_AND_PRE_R9_HARDENING_20261128.md
HA_PRE_R9_HARDENED_SOURCE_HEAD=fe7b56d
HA_PRE_R9_CANDIDATE_PYZ_SHA256=72a9887c082930a011f06e2d85a15dc3bbe2c0a9374ac85801f10461fa4ca25c
HA_PRE_R9_CANDIDATE_PYZ_SIZE=630539
HA_PRE_R9_CANDIDATE_MANIFEST_SHA256=ec5803c85191b86549867ecffcb13669fb8ad75452f7854da0f93f945f152705
HA_PRE_R9_LOCAL_CI=448_PASSED_2_SKIPPED_1_ENV_ONLY_U1_PACKAGE_DIR
MOTA01_START_FROM=HA_PRE_R9_HARDENED_SOURCE_HEAD_OR_LATER

COMPLETED_COMPONENTS=MANAGER_V2,HOMEASSISTANT_V1_3,BROKER_V1_3
RECOMMENDED_NEXT_STAGE_ID=N3W_T1_CORE_STACK_OTA_V1_3_MULTI_COMPONENT_OTA
RECOMMENDED_NEXT_TASK_ID=MOTA-01
RECOMMENDED_NEW_BRANCH=feat/t1-multi-component-ota-v1-3-20261128

UNARCHIVED_CRITICAL_RESULT_COUNT=0
LIVE_T1_MUTATION_AUTHORIZED=false
PRODUCTION_ROLLOUT_AUTHORIZED=false
CANONICAL_REPO_MUTATION_ALLOWED=false
```

---

## 1. 当前全局达成基线（截至 `9743f2e`）

### 1.1 四组件 OTA 能力盘点（对照 V1.3 架构）
| 能力域 | V1.3 架构要求 | 当前状态 | 关键证据 / 缺口 |
|---|---|---|---|
| **Manager 单组件 OTA** | 复用 Generic V2 切换与回滚 | **已完成并验收** | `tools/n3w_t1_core_updater_v2.py`、`n3w_t1_core_updater_host.py`；408+ 回归零退化 |
| **Home Assistant 单组件 OTA** | 16GB/14GiB U 盘 + 动态逐动作容量 + 首次停服接管 + 受保护数据恢复 + 断电/重启续办 | **CLOSED_PASS** (`R8V13-14`) | `67698521...`，`KF-155`–`KF-159 GUARDED` |
| **Broker（Mosquitto）单组件 OTA** | 本机 `/` 动态容量 + `/var/lib/n3wfc4-broker` 原子恢复 + V1.3 §6 安全与业务验收 + 断电/重启续办 | **CLOSED_PASS** (`BOTA-09`) | `626f6c80...` / `9743f2e`，9 笔真机事务 + 2 次真实重启，`KF-160 GUARDED` |
| **多组件整套提交（Stack Release）** | 单个系统更新入口；仅替换变更组件；逐组件切换、整套通过后一次提交；中途失败按依赖逆序回滚全部已动组件 | **待开发（下一阶段 S1）** | 已有规划器 `tools/n3w_t1_core_stack_release.py`（`build_upgrade_plan`），尚缺统一多组件事务引擎、跨组件回滚、按影响整套验收与统一 IPC 投影 |
| **`T1_Core_Updater` 签名自更新与 checker 升级** | Ed25519 签名交付执行器/规则更新；无活动事务才允许更新；切换前样本自检；保留上一可用版自动回退 | **待开发（阶段 S2）** | 已有 HA-only 签名分发校验 `tools/n3w_t1_core_updater_signed_release.py` 与 `infra/n3w-t1/updater-releases/README.md`，尚缺执行器自身安装/自检/回退闭环 |
| **R9 普通用户端到端产品验收** | 统一 UI 入口、停机与 U 盘提示、停服期只读进度存活、严格双终态（成功/失败已恢复）、单独拔盘提示、成对故障注入 | **待验收（阶段 S3）** | 依赖 S1 + S2 合并到同一候选包后在备用 T1 从产品入口整机验收 |
| **R10 合并正式主仓库与发布准备** | 合并至 `chrenguo-stack/HomeAssistant` `main`、刷新生产权威清单与签名发布工件 | **待授权（阶段 S4）** | 严格在 R9 `CLOSED_PASS` 并获独立合并/发布授权后执行 |

### 1.2 备用 T1 当前实机健康基线（严禁在无授权时修改）
- **主机标识**：备机 SSH 目标通过环境变量 `N3W_T1_SSH_TARGET` 注入（文档不落库私网 IP），Ed25519 指纹固定 `SHA256:LmyuK0O6XX0IGPpTtBdaa/WEQgd7Msr0Swv4hubkqQE`。
- **实时控制面**：
  - `/opt/n3w-t1-core-updater/ha-recovery.pyz`：`6d49417ee2917cfc17c85ef3032e1ae4dfbd17e2d95751bead970bb4fca94686`（`623,157` B，与仓库 `626f6c80...` 确定性重建字节级一致）。
  - 全部 10 份非 pyz HA 控制面文件与 R8V13-14 字节一致；2 份 Broker systemd drop-in 已安装（`505345c5...`、`a2b1c312...`）。
- **实时三组件栈**：
  - Broker：`local/n3w-mosquitto:2.1.4-5d96ab48`（`sha256:77c0c69f...`，`dynamic`；本地镜像库同时缓存前代 `2.1.2-3184566d`）。
  - Manager：`local/greenhouse-manager:fresh-1cae18039eee`（`dynamic`）。
  - Home Assistant：`local/n3w-homeassistant:2026.10.4-5881590f`（`dynamic`）。
- **实时状态与数据不变量**：
  - `broker-upgrade.json`：终态 `B10A_COMMITTED`（Tx `3e183a90...`，SHA256 `066c1a82...`，跨重启不重放）。
  - `homeassistant-usb-upgrade.json`：终态 `U13B_ROLLED_BACK`（SHA256 `f99faf6d...`，零触碰）。
  - `/var/lib/n3wfc4-broker/dynamic-security.json`：SHA256 `b319d002...`（语义摘要 `38c3c8d2...`）。
  - Docker volumes 数量：`0`；三项 `ExecCondition` 守卫均返回 `0`；`homeassistant_http_status=401`、`mqtt_authenticated={homeassistant:true, manager:true}`。

---

## 2. 总体后续路线编排（S1 → S2 → S3 → S4）

按 `T1_Core_Stack OTA 架构设计方案 V1.3`（第 2、3、5、6、7、8、9 节及附录 A）的依赖关系，后续分为 **4 个严格边界清晰、顺序推进的独立阶段**：

```text
[已完成] Manager V2 + HA V1.3 (R8) + Broker V1.3 (BOTA-09)
   │
   ▼
[Stage S1] 多组件整套提交 OTA（MOTA-01 ~ MOTA-09）
   │  把已验收的 Broker / Manager / HA 三套单组件能力编排进统一 Stack Release 事务：
   │  - 逐组件切换、整套验收后一次提交、任一环节失败按依赖逆序回滚全部已动组件
   │  - 顺带收敛全新出厂设备的 recovery startup/retry ConditionPathExists=| 触发条件
   │  - 统一本地受限 IPC 与脱敏只读状态投影（严格执行 V1.3 §5.1 解耦与双终态）
   ▼
[Stage S2] T1_Core_Updater 签名自更新与 checker 升级链路（UOTA-01 ~ UOTA-07）
   │  落实 V1.3 §7 前置交付项：
   │  - Ed25519 签名执行器更新包（ha-recovery.pyz + systemd 单元 + checker_version）
   │  - 仅空闲态准入、切换前正/负/旧账本样本自检、保留上一可用版自动回退
   ▼
[Stage S3] R9 普通用户端到端产品验收（R9-01 ~ R9-06）
   │  基于 S1 + S2 同一签名发布候选包，在备用 T1 上从真实用户 UI 入口验收：
   │  - 单一“系统更新”入口、停机与 U 盘引导、停服期本地只读状态存活
   │  - 真实进度展示、双终态合同（“升级成功” / “升级失败，系统已自动恢复原版本”）+ 独立拔盘提示
   │  - 重复点击、关页/断网、以及 V1.3 §9 成对故障注入（观察链路坏 vs 业务坏）
   ▼
[Stage S4] R10 合并至正式主仓库与发布准备（R10-01 ~ R10-05）
      独立授权后合并至 chrenguo-stack/HomeAssistant main、全量复核、
      刷新 infra/n3w-t1/production/t1-core-stack-current.json 与发布工件
```

> **为什么 S1 必须先于 S2，S2 必须先于 S3（R9）？**
> 1. **S1 → S2**：多组件协调器会引入新的状态机、IPC 协议与 `ConditionPathExists=|` systemd 单元变更；先完成 S1 再做 S2，执行器自更新的“自检样本集”就能直接覆盖 Manager/HA/Broker/Stack 全量账本格式与单位校验，避免做两次打包与兼容迁移。
> 2. **S2 → S3（R9）**：V1.3 §7 明确要求“若设备尚无签名交付能力，将执行器的签名交付列为开放相应版本 OTA 的前置实现项”，且 R9 要求用**同一候选包**汇总全链路产品验收。

---

## 3. 下一阶段详细编排：Stage S1 — 多组件整套提交 OTA（`MOTA-01`–`MOTA-09`）

### 3.1 阶段目标与架构硬约束
- **分支策略**：从当前 `feat/t1-broker-ota-v1-3-20261127`（含 `BOTA-09.1` 加固基线 `d679188`）切出新分支 `feat/t1-multi-component-ota-v1-3-20261128`（仅在 `chrenguo-stack/HomeAssistant_Anti` 操作）。
- **核心设计硬约束（源自 V1.3 §2–§6 & 既有实机经验）**：
  1. **不重写、不退化既有三套单组件原语**：复用 `BrokerOtaEngine`、`LocalHost`（Manager Generic V2）、`HaUsbOta`（`U0`–`U13`）与 `tools/n3w_t1_core_stack_release.py`（`build_upgrade_plan`）；保持既有 432+ 回归测试零失败。
  2. **按组件组合精准选择介质策略（V1.3 §2 & §4）**：
     - 仅含 `Broker + Manager`（不含 HA 镜像变更）：纯本机 `/` 动态逐动作容量准入，**不要求插 U 盘**。
     - 包含 `HA` 镜像变更（`Broker + HA`、`Manager + HA`、`Broker + Manager + HA`）：强制绑定 16GB/14GiB U 盘 + 动态逐动作容量准入，且在释放内部旧 HA 镜像前确保已动非 HA 组件与 HA 备份恢复点均已成立。
  3. **固定安装与回滚依赖顺序**：
     - 安装顺序：`broker` → `manager` → `homeassistant`（仅切换 `build_upgrade_plan` 计算出的变更组件；未变组件严格只核对不重启/不改镜像，除非因依赖停启）。
     - 回滚顺序：按已动集合严格逆序恢复（`homeassistant` → `manager` → `broker`），确保每一步数据与镜像回滚均在对应写入方静止后执行，且幂等可承受 `SIGKILL` / 真实 `reboot`。
  4. **单次原子整套提交（V1.3 §2 & §6）**：
     - 单个组件切换成功仅记录阶段进展，**不得提前提交**；只有整套变更组件完成切换并通过 V1.3 §6“三问”按影响整套验收（装对了吗 / 动过的功能恢复了吗 / 碰过的数据还在吗）后，才原子写入整套 `COMMITTED` 终态。
     - 任一后续组件失败（如 `Broker` 已切到新版，随后 `Manager` 或 `HA` 验收失败），必须自动回滚全部已动组件至升级前完整兼容组合，最终仅暴露 `ROLLED_BACK`（对外 `FAILURE`）。
  5. **跨组件互斥与单一事实源**：
     - 统一宿主锁保护 `stack-upgrade.json`、`broker-upgrade.json`、`homeassistant-usb-upgrade.json` 与 V2 Manager 状态，禁止并发事务（HA↔Broker 双向互斥已在 `BOTA-09.1` `d679188` 闭环，S1 补充 `stack-upgrade.json`）。
     - `infra/n3w-t1/systemd/n3w-t1-ha-recovery-startup.service` 与 `n3w-t1-ha-recovery-retry.service` 已在 `BOTA-09.1`（`d679188`）完成 `ConditionPathExists=|` 覆盖 `homeassistant-usb-upgrade.json` 与 `broker-upgrade.json`；S1 仅需追加 `ConditionPathExists=|/var/lib/n3w-t1-core-updater/stack-upgrade.json`。
  6. **恢复与观察强制解耦（V1.3 §5.1）**：
     - 扩展 `tools/n3w_t1_core_updater_ha_ipc.py` 与 `host/greenhouse-manager/src/greenhouse_manager/runtime/t1_ota_ipc.py` 的只读公开状态投影：先返回核心 `phase`/`status` 与已动组件进度，附加字段失败时仅标 `status_detail_degraded=true`，绝不覆写核心恢复状态。

### 3.2 `MOTA-01`–`MOTA-09` 任务链草案（新对话首步正式立项）
| 任务节点 | 核心内容 | 停机 / 授权边界 |
|---|---|---|
| **`MOTA-01`** | 只读审计现有 `n3w_t1_core_stack_release.py`、V2/HA/Broker 状态机、IPC 与 systemd 单元；产出《多组件整套提交 OTA 详细设计文档》与《S1 阶段执行计划》 | **纯文档/设计**；推送后停机请用户审阅确认方案再动代码 |
| **`MOTA-02`** | 实现 `stack-upgrade.json` 持久状态机、跨组件统一事务锁、systemd `ConditionPathExists=|` 触发修复与多组件动态容量准入 | 仅本地源码与单测，不触碰 T1 |
| **`MOTA-03`** | 实现多组件协调引擎（`Broker + Manager` 纯本机路径 + 含 `HA` 绑定 U 盘路径）：按依赖顺序逐组件切换、逆序全量回滚、与宿主开机/定时恢复引擎接入 | 仅本地源码与单测，不触碰 T1 |
| **`MOTA-04`** | 实现 V1.3 §6 多组件按影响整套验收器（统一身份/单实例、端到端 `Manager -> Broker -> HA` 业务链路与数据连续性）+ 统一 IPC / 脱敏状态投影（满足 §5.1 解耦） | 仅本地源码与单测，不触碰 T1 |
| **`MOTA-05`** | 确定性中断/崩溃/重启模拟矩阵：组件 1 成功 + 组件 2 失败全回滚、组件间 `SIGKILL`、跨 `reboot` 恢复、观察链路故障 vs 业务故障成对注入、终态不可重放 | 仅本地模拟与 Docker 集成测试，不触碰 T1 |
| **`MOTA-06`** | 本地全量等价 CI（含既有 HA/Broker/Manager 全量回归）、独立源码复核、确定性 `ha-recovery.pyz` 与 systemd 候选包构建 | **硬停机边界**：进入备用 T1 只读预检前须请求用户明确授权 |
| **`MOTA-07`** | 备用 T1 严格只读预检（`T1_MUTATION=false`），冻结 `Broker + Manager` 与（如纳入）`Broker + Manager + HA` 组合候选清单 | **硬停机边界**：预检 PASS 后须请求独立实机写入授权 |
| **`MOTA-08`** | 备用 T1 分批实机物理验收：Batch 1 正常 `Broker + Manager` 整套提交；Batch 2 “前项成功、末项故障注入”跨组件全量回滚；Batch 3 跨组件边界 `SIGKILL` + 真实 `systemctl reboot` 续办（及按授权扩展含 HA 组合） | 分批授权、逐批归档至 `UNARCHIVED_CRITICAL_RESULT_COUNT=0` |
| **`MOTA-09`** | 独立追溯审计、输出 S1 最终验收结论、同步 `N3W_CURRENT_STATE.md` 并关闭 S1 阶段 | **阶段闭环停机**，不自动进入 S2 (`UOTA`) / S3 (`R9`) / S4 (`R10`) |

---

## 4. 下游阶段概览（供全局对齐，不提前展开实现）

- **Stage S2（`UOTA-01`–`UOTA-07`）— `T1_Core_Updater` 签名自更新**：
  - `UOTA-01` 架构设计与计划 → `UOTA-02` 签名包格式与本地信任根校验 → `UOTA-03` 空闲准入 + 样本自检 + 原子替换/自动回退引擎 → `UOTA-04` 中断/坏包/旧格式账本模拟矩阵 → `UOTA-05` 本地全量 CI 与复核 → `UOTA-06` 备用 T1 只读预检与实机自更新/坏包回退验收（独立授权） → `UOTA-07` 阶段闭环。
- **Stage S3（`R9-01`–`R9-06`）— R9 普通用户产品级验收**：
  - `R9-01` 用户侧 UI/只读本地状态入口缺口审计与补齐 → `R9-02` 本地端到端与成对故障注入测试 → `R9-03` 统一签名发布候选包冻结 → `R9-04` 备用 T1 只读预检 → `R9-05` 从真实用户 UI 入口在备用 T1 完成代表性成功/真实回滚/断电断网/重复点击验收（独立授权） → `R9-06` R9 产品验收结论与发布范围清单闭环。
- **Stage S4（`R10-01`–`R10-05`）— R10 合并与发布准备**：
  - `R10-01` 全链证据与安全审查 → `R10-02` PR 与正式仓库 `chrenguo-stack/HomeAssistant` 合并（独立授权） → `R10-03` 合并后 `main` CI 与工件核对 → `R10-04` 生产权威清单与发布包准备 → `R10-05` 发布准备闭环（生产推送另行授权）。

---

## 5. 新对话必知运行约束与环境事实（防踩坑备忘）

1. **仓库硬红线**：
   - 仅在 `chrenguo-stack/HomeAssistant_Anti` 工作；**严禁**触碰正式仓库 `chrenguo-stack/HomeAssistant`（直至 R10 独立授权）。
   - 任何提交前必跑 `python3 tools/check_public_repository_safety.py`，严禁在仓库文档或脚本中出现私网 LAN IP、MAC 地址、密码或凭据。
   - 每个有意义的开发/验证/实机边界必须归档推送到 GitHub（`UNARCHIVED_CRITICAL_RESULT_COUNT=0`）后才能开始下一边界。
2. **用户 Mac 执行环境（已实测）**：
   - macOS 12.7.6 Intel x86_64，`zsh` 终端：**给用户粘贴的 zsh 命令严禁包含 `#` 注释行**。
   - Mac 仅装有系统 **Python 3.9**（LibreSSL 2.8.3），**无 Docker**，无 `~/.venvs/greenhouse-homeassistant-dev`：因此 Mac 侧驱动脚本必须**纯 Python 3.9 stdlib**（禁止在 Mac 端 `import` `tools/` 下含 `@dataclass(slots=True)` 的模块），外部 HTTPS 拉取优先用 `curl --http1.1`，GitHub 拉取用 `git -c http.version=HTTP/1.1 fetch/pull`。
   - 备机 SSH 为交互式密码登录，Mac 侧优先用 SSH ControlMaster 复用连接减少输密码次数；跨 `reboot` 场景使用分段断点续跑（如 `--start-phase b/c`）与长超时。
3. **云端 VM 测试环境（已实测）**：
   - 运行 `pytest` 必须带 `TMPDIR=/dev/shm` 与 `--basetemp=/dev/shm/...`（如 `TMPDIR=/dev/shm PYTHONPATH=tools pytest -q --basetemp=/dev/shm/pytest-...`）。
   - `HomeAssistant_Anti` 仓库的 GitHub Actions 处于禁用状态，依赖本地全量等价 CI 与 VM 内置 Docker（29.10.0）隔离集成测试。
4. **实机已验证教训（避免重踩）**：
   - `BrokerOtaEngine._public_result()` 对外字段名为 `error_code`，落盘 `broker-upgrade.json` 为 `failure_code`。
   - `BrokerStateStore._check_no_secrets` 禁止任何 key 含 `password`/`secret`/`token` 等敏感片段（`KF-160`）。
   - `B8` 验收探针使用 HA/Manager 绑定 `client_id` 探测后会短暂触发 HA/Manager MQTT 重连，连续触发下一笔事务前必须先 `real_host.wait_services()`。
   - `n3w-t1-ha-recovery-retry.timer` 每 30 秒触发一次（`:00,:30`），做受控 `SIGKILL`/重启前暂停测试时注意与定时器的竞态隔离（仅临时 `stop`，绝不 `disable`）。

---

## 6. 新对话直接开跑提示词（可直接复制发送）

```text
请先阅读仓库 chrenguo-stack/HomeAssistant_Anti 分支 feat/t1-broker-ota-v1-3-20261127 上的交接文档：
- docs/development/N3W_T1_CORE_STACK_OTA_V1_3_POST_BROKER_ROADMAP_AND_NEW_CHAT_HANDOFF_20261128.md
- docs/development/N3W_T1_CORE_STACK_OTA_PRODUCT_ARCHITECTURE_V1.3_20261123.md
- docs/development/N3W_CURRENT_STATE.md

请按交接文档中的 Stage S1 编排，从 feat/t1-broker-ota-v1-3-20261127 切出新分支 feat/t1-multi-component-ota-v1-3-20261128，启动 MOTA-01：
1. 只读审计现有 tools/n3w_t1_core_stack_release.py、Manager/HA/Broker 状态机、IPC 与 systemd 恢复触发单元；
2. 输出《T1_Core_Stack OTA V1.3 多组件整套提交详细设计文档》和《Stage S1 阶段执行计划（MOTA-01~MOTA-09）》，推送到 HomeAssistant_Anti 后停机让我审阅确认方案，再开始写代码。
注意：本步仅做只读审计与设计文档，不修改产品源码，不触碰备用 T1。
```
