# N3-W T1 OTA V1.3 R8V13-08 PASS → R8V13-09 Mini Handoff

`MINI_HANDOFF_TEMPLATE_VERSION=1.2`
`HANDOFF_DATE=2026-11-26`

## 1. 当前任务与停点

- **当前任务**：`R8V13-08`（exact `2026.10.0` 健康前驱基线只读确认）已全部 `PASS` 并完成归档；`R8V13-07`（事务 A：`86b2fb28...` / `U13A_COMMITTED`）与 `R8V13-08` 状态已同步写入 `STAGE_EXECUTION_PLAN_TEMPLATE.md`、`N3W_CURRENT_STATE.md` 和 `N3W_CURRENT_STATE_INDEX.md`。
- **已完成到**：
  - 在唯一授权仓库 `chrenguo-stack/HomeAssistant_Anti` 的分支 `fix/r8v13-07-u11-pending-acceptance-reentry-20261126` 上新增纯只读验收脚本 `tools/execution_packages/n3w/t1_ota_r8v13_08/N3W_T1_R8V13_08_EXACT_2026_10_0_READONLY_BASELINE_CONFIRM_20261126.py`（提交 `64560d00...`，SHA256 `7d47873d...`，Python 3.9 标准库兼容）及 5 项单测（5/5 PASS，`ruff`、`py_compile`、Python 3.9 AST、`check_public_repository_safety.py` 全过）；
  - 由用户在本地 Mac 针对备用 T1 执行纯只读核验，返回 `RESULT=R8V13_08_EXACT_2026_10_0_READONLY_BASELINE_PASS`、`HEALTHY_EXACT_2026_10_0_BASELINE=true`、`T1_MUTATION=false`、`TRANSACTION_A_TERMINAL_NO_REPLAY=true`、`R8V13_09_AUTO_ADVANCE=false`：
    - 宿主指纹 `SHA256:LmyuK0O6XX0IGPpTtBdaa/WEQgd7Msr0Swv4hubkqQE`，live `ha-recovery.pyz` `507b23c9...`（502850 bytes），10/10 非 pyz 控制面文件逐字节一致；
    - 事务 A `86b2fb28...`（`TX_FILE_SHA256=7de77da1...`）保持终态 `COMMITTED / U13A_COMMITTED`、`recovery_required=false`、`attempts=2`，`--check-application-start` 放行，历史 prepare/install/release_pin 均已过期且仅绑定终态事务 A；
    - HA 运行 `local/n3w-homeassistant:2026.10.0-0c73235a`（`sha256:c261fa53f305...`），portable identity `VERIFIED`（`config_digest=sha256:b0e1ee82...`），Compose/env 已收敛到 `GH_N3W_T1_OTA_INSTALLED_VERSION=2026.10.0`（`LIVE_2026_10_0_LAUNCH_SHA256=6df314ff...`），旧 `2026.10.4` 镜像不在本机（`OLD_2026_10_4_IMAGE_PRESENT=false`）；
    - Manager（`local/greenhouse-manager:fresh-1cae18039eee`）、Broker（`local/n3w-mosquitto:2.1.2-3184566d`）、全部核心与 updater systemd 单元（`SYSTEM_STATE=running`、`FAILED_UNITS=[]`）、监听端口（`tcp_8883=1, tcp_47110=1, udp_47111=1, tcp_47112=0`）全绿；
    - 受保护数据基线比对 `PASS`、fresh `2026.10.0` 样本（history + pairing）可读（`1425c9d3...`）、正式 Manager → Broker → HA 自检 `PASS`（`c6e5fd6c...`）；
    - 绑定 USB `b72ac2fc-79a0-4fb8-888e-f35b0114f959`（`/dev/sda1` → `/mnt/n3w-ha-r8-predecessor`）可用 18,336,690,176 bytes（~17.08 GiB），事务 A 目录完好保留；根分区 `/` 可用 4,676,640,768 bytes（~4.36 GiB）。
- **当前状态**：`R8V13-08` 已闭环 `PASS`，备用 T1 处于健康、干净的 exact `2026.10.0` 前驱基线。
- **当前停点**：停在 `R8V13-09` 实机授权边界前；尚未进入 `R8V13-09`，未创建事务 B，未签发 `2026.10.4` release authority / prepare / install 授权。

## 2. GitHub 续接入口

- **唯一授权仓库**：`chrenguo-stack/HomeAssistant_Anti`（私有；**严禁读写或触碰 `chrenguo-stack/HomeAssistant` 原仓**）
- **当前活动分支**：`fix/r8v13-07-u11-pending-acceptance-reentry-20261126`
- **关键提交链**：
  - `KF-155` 源码修复 + E2E 回归：`c47d24294306be1b121aaadaf7c03f3d144e46b4`
  - `R8V13-07` 受控 pyz 替换执行器：`25bd01ad36f99475e39abb1bddc8625e6a8d27cc`
  - `R8V13-07` `U13A_COMMITTED` + `KF-155 GUARDED` 归档：`5a6f1ea88f1776228db91aafa6216f85634861ef`
  - `R8V13-08` 纯只读基线确认脚本与单测：`64560d004757beb578d218a4cacdf977cabfbf18`（SHA256 `7d47873d...`）
- **Master Task Document**：`docs/development/templates/STAGE_EXECUTION_PLAN_TEMPLATE.md`
- **Master Task Document SHA**：`6c1e8194fce1562dd2ed88ac372fa8187ffce750`
- **Current Stage / Task**：`N3W_T1_CORE_STACK_OTA_V1_3_R8_PHYSICAL_ACCEPTANCE / R8V13-08 (PASS) → ready for R8V13-09`
- **后续完整任务链**（严格冻结，不得擅自重排或跳过）：
  - `R8V13-09`：事务 B fresh R8：`2026.10.0 → 2026.10.4` 正常成功路径
  - `→ R8V13-10`：动态容量不足 fault injection（target / predecessor export / protected-data backup / 停服后内部空间不足）
  - `→ R8V13-11`：恢复 / 真实故障 fault injection（archive/identity drift、target load/start failure、业务验收失败、protected-data rollback、recovery-health failure）
  - `→ R8V13-12`：完整 U13B rollback 验收
  - `→ R8V13-13`：关键中断 / 断电续办验收（含 `KF-155` Bug 2 `pending_only=False` U11 断电接管实机验收）
  - `→ R8V13-14`：R8 V1.3 最终验收结论
- **相关文档与证据**：
  - 产品架构：`docs/development/N3W_T1_CORE_STACK_OTA_PRODUCT_ARCHITECTURE_V1.3_20261123.md`
  - 已知故障：`docs/development/KNOWN_FAILURES_AND_REGRESSION_GUARDS.md`（见 `KF-155`）
  - `R8V13-07` 闭环记录：`docs/development/N3W_T1_OTA_V1_3_R8V13_07_U11_PENDING_ACCEPTANCE_REENTRY_DUAL_BUG_ROOT_CAUSE_AND_SOURCE_REPAIR_20261126.md`
  - `R8V13-08` 闭环记录：`docs/development/N3W_T1_OTA_V1_3_R8V13_08_EXACT_2026_10_0_READONLY_BASELINE_CLOSURE_20261126.md`
  - 当前状态与索引：`docs/development/N3W_CURRENT_STATE.md`、`docs/development/N3W_CURRENT_STATE_INDEX.md`

新会话进入 `R8V13-09` 前必须先做 fresh read-only rebind，不得仅凭本 handoff 假定备用 T1 状态未变化。

## 3. 下一步

- **下一动作（`R8V13-09` — 事务 B fresh R8：`2026.10.0 → 2026.10.4` 正常成功路径）**：
  1. 在 `chrenguo-stack/HomeAssistant_Anti` fresh rebind 分支、Master Task Document（`6c1e8194...`）与 `R8V13-08` 闭环证据；
  2. 先做纯只读核验与方案准备：核对 exact `2026.10.4-5881590f` 目标 archive 来源（注意事务 A 留存在绑定 USB `N3W-OTA/86b2fb28.../predecessor.tar` 的 exact `2026.10.4` 归档及签名发布清单/release authority 输入）、动态容量预算（当前 USB 剩余 ~17.08 GiB、根分区剩余 ~4.36 GiB），并分界规划 `R8V13-09` 的 PREPARE（U0→U4）与 INSTALL/cutover（U5→U13A）；
  3. 取得用户针对 `R8V13-09` 的独立明确实机授权后，再按单步边界执行 fresh 事务 B。
- **允许范围**：
  - 仅操作 `chrenguo-stack/HomeAssistant_Anti`；
  - `R8V13-09` 的只读预检、执行脚本/单测准备与文档归档；
  - 取得用户显式实机授权后执行 `R8V13-09` 事务 B。
- **暂停边界 / 严格禁止**：
  - 严禁读写或触碰 `chrenguo-stack/HomeAssistant` 原仓；
  - 严禁复活或重放终态事务 A（`86b2fb28...`）或任何已消费/过期的授权；
  - 严禁未经用户显式授权向备用 T1 写入或发起 `R8V13-09` 事务 B；
  - 严禁删除 U 盘历史文件、严禁 Broker OTA、PR merge、release 或生产发布。
- **本地 Mac 执行环境约束（必须继承）**：
  - Mac Terminal 为 macOS 默认 zsh（未开 `INTERACTIVE_COMMENTS`），**给用户粘贴的命令代码块严禁包含 `#` 注释行**；
  - 用户本机 Mac 仅安装 Apple 自带 `/usr/bin/python3`（Python 3.9），任何在 Mac 本地运行的执行脚本必须仅使用 Python 3.9 标准库语法；
  - GitHub HTTPS 如遇偶发 HTTP/2 帧错误，使用 `git -c http.version=HTTP/1.1`；提醒用户在 `HomeAssistant_Anti` 目录执行而非原仓目录。

## 3A. 条件补充信息

```text
TARGET=spare T1 (SSH ED25519 fingerprint SHA256:LmyuK0O6XX0IGPpTtBdaa/WEQgd7Msr0Swv4hubkqQE; LAN address supplied privately via N3W_T1_SSH_TARGET); bound USB UUID b72ac2fc-79a0-4fb8-888e-f35b0114f959 (/dev/sda1 -> /mnt/n3w-ha-r8-predecessor)
MUTATION_OR_RECOVERY_ACTION=NONE (R8V13-08 closed read-only PASS; no R8V13-09 mutation authorized yet)
PRE_ACTION_BASELINE=CONFIRMED_2026_11_26_READONLY (HA local/n3w-homeassistant:2026.10.0-0c73235a sha256:c261fa53f30508951833492ba2a19af6cfbb6aa8f2806b531d8f5c6599265306 portable VERIFIED; old 2026.10.4 image absent; Manager local/greenhouse-manager:fresh-1cae18039eee; Broker local/n3w-mosquitto:2.1.2-3184566d; live ha-recovery.pyz 507b23c92fcd853fa06340c713e247da28bcce5c572e466bae8ba3bcff029bd0; LIVE_2026_10_0_LAUNCH_SHA256=6df314ff886a9960c1ee9c52928391d4d36cc288242425bccb16ad1c00c8209d; tx A 86b2fb28... COMMITTED/U13A_COMMITTED file sha256 7de77da1a77b68d2cebd2e4fb66cfd437af454daed6af8e7310307b9bffbb94c; USB free 18336690176 bytes; root free 4676640768 bytes)

AUTHORIZATION_SOURCE=none for T1 writes (all prior transaction A authorities expired; no active R8V13-09 write authorization)
AUTHORIZATION_SCOPE=R8V13-09 readonly prep/design only until explicit user authorization
AUTHORIZATION_STATE=NONE_FOR_MUTATION
AUTHORIZATION_REPLAY_ALLOWED=false

EXACT_SOURCE_HEAD=c47d24294306be1b121aaadaf7c03f3d144e46b4 (product source) / 64560d004757beb578d218a4cacdf977cabfbf18 (R8V13-08 readonly executor)
EXACT_ARTIFACT=live ha-recovery.pyz sha256 507b23c92fcd853fa06340c713e247da28bcce5c572e466bae8ba3bcff029bd0 (502850 bytes; 10/10 non-pyz exact)
EXACT_TRANSACTION=86b2fb28429672f6bd27269a62549d774e50814e1e428d6a79a8de531eb0cea0 / COMMITTED / U13A_COMMITTED / file sha256 7de77da1a77b68d2cebd2e4fb66cfd437af454daed6af8e7310307b9bffbb94c (TERMINAL, NO REPLAY)
EXACT_RUNTIME_AUTHORITY=live repaired ha-recovery.pyz 507b23c9...; HA running exact 2026.10.0-0c73235a; self-test PASS (c6e5fd6c...); protected data PASS (1425c9d3...)

LAST_SUCCESSFUL_STEP=R8V13-08 strictly read-only exact 2026.10.0 baseline confirmation PASS + Master Plan / Current State / Index synchronized
ACTUAL_CHANGES_ALREADY_MADE=zero mutations on spare T1 during R8V13-08 (T1_MUTATION=false)
ROLLBACK_OR_RECOVERY_ENTRY=no recovery in progress; spare T1 running healthy exact 2026.10.0

FRESH_REBIND_REQUIRED=true
STOP_CONDITION=stop before any R8V13-09 T1 mutation until exact 2026.10.4 release authority is verified and explicit user authorization is granted
```

## 4. 新会话启动语

```text
全程使用简体中文。唯一授权开发仓库为 chrenguo-stack/HomeAssistant_Anti，严格禁止读写或触碰 chrenguo-stack/HomeAssistant 原仓。

先读取：
- AGENTS.md
- docs/development/templates/STAGE_EXECUTION_PLAN_TEMPLATE.md
- docs/development/N3W_T1_CORE_STACK_OTA_PRODUCT_ARCHITECTURE_V1.3_20261123.md
- docs/development/KNOWN_FAILURES_AND_REGRESSION_GUARDS.md（关注 KF-155）
- docs/development/N3W_T1_OTA_V1_3_R8V13_08_EXACT_2026_10_0_READONLY_BASELINE_CLOSURE_20261126.md
- docs/development/N3W_T1_OTA_V1_3_R8V13_08_PASS_TO_R8V13_09_MINI_HANDOFF_20261126.md

fresh rebind：
- repository chrenguo-stack/HomeAssistant_Anti
- branch fix/r8v13-07-u11-pending-acceptance-reentry-20261126
- spare-T1 confirmed exact 2026.10.0 baseline (LIVE_2026_10_0_LAUNCH_SHA256=6df314ff..., live ha-recovery.pyz 507b23c9..., terminal tx A 86b2fb28... U13A_COMMITTED / 7de77da1..., USB free ~17.08 GiB, root free ~4.36 GiB)

当前停点：
R8V13-07（U13A_COMMITTED）与 R8V13-08（exact 2026.10.0 健康前驱基线只读确认）均已 PASS 并归档；尚未开始 R8V13-09。

当前任务 → 下一任务链：
R8V13-09（事务 B fresh R8：2026.10.0 → 2026.10.4 正常成功路径）
→ R8V13-10（动态容量不足 fault injection）
→ R8V13-11（恢复 / 真实故障 fault injection）
→ R8V13-12（完整 U13B rollback 验收）
→ R8V13-13（关键中断 / 断电续办验收）
→ R8V13-14（R8 V1.3 最终验收结论）

本轮操作约束：
- 给用户粘贴到 Mac Terminal（zsh）的命令严禁带 # 注释行；
- 本地 Mac 仅含 Python 3.9，本机运行脚本须兼容 Python 3.9 标准库；
- 严禁重放终态事务 A、严禁未授权对备用 T1 写入、严禁删除 U 盘历史文件、严禁 Broker OTA / merge / release；
- 先完成 R8V13-09 的只读核验、2026.10.4 exact release authority 检查与执行边界方案，经用户明确授权后再推进事务 B。
```

## 5. mini handoff 完整性检查

```text
MINI_HANDOFF_TEMPLATE_VERSION=1.2
MINI_HANDOFF_COMPLETE=PASS

TEAM_SHARED_WORKSPACE=GITHUB
GITHUB_STATE_ALIGNED=true
IMPORTANT_CHAT_ONLY_ARTIFACT_COUNT=0
UNARCHIVED_CRITICAL_RESULT_COUNT=0

LIVE_OR_PHYSICAL_MUTATION_PENDING=false
PRODUCTION_RECOVERY_IN_PROGRESS=false
UNCONSUMED_ONE_SHOT_AUTHORIZATION=false
ROLLBACK_STATE_AMBIGUOUS=false
CURRENT_STATE_AMBIGUOUS=false

SUPPLEMENT_REQUIRED=true
SUPPLEMENT_COMPLETE=true
FORMAL_HANDOFF_RECOMMENDED=false

FRESH_REBIND_REQUIRED=true
MASTER_TASK_DOCUMENT_BOUND=true
TASK_ALIGNMENT=PASS
NEXT_ACTION_EXPLICIT=true
NEXT_TASK_CHAIN_EXPLICIT=true
STOP_BOUNDARY_EXPLICIT=true
```
