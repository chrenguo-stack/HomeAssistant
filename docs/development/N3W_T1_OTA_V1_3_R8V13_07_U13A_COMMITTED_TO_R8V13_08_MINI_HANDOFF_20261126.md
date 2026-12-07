# N3-W T1 OTA V1.3 R8V13-07 U13A_COMMITTED → R8V13-08 Mini Handoff

`MINI_HANDOFF_TEMPLATE_VERSION=1.2`
`HANDOFF_DATE=2026-11-26`

## 1. 当前任务与停点

- **当前任务**：`R8V13-07`（事务 A：`2026.10.4 → 2026.10.0` INSTALL/cutover）已完成 U11 pending-acceptance 重入双重 Bug（`KF-155`）源码修复、端到端回归测试、备用 T1 受控替换 `ha-recovery.pyz` 及自然 Attempt 2 验收，事务 A 已安全到达终态 `U13A_COMMITTED`。
- **已完成到**：
  - 在唯一授权仓库 `chrenguo-stack/HomeAssistant_Anti` 基于 `review/t1-ota-r8-existing-tx-predecessor-prep-20261123`（`b42fd47125f4641827f3ac9dd90ce6f98b476693`）创建独立修复分支 `fix/r8v13-07-u11-pending-acceptance-reentry-20261126`；
  - 完成 `KF-155` 双重 Bug 最小源码修复（`c47d24294306be1b121aaadaf7c03f3d144e46b4`）：`tools/n3w_t1_core_updater_ha_usb.py` 新增 `_pending_target_acceptance_reentry()` 放行合法 U11 timer 重入，同时在 `_resume_ha_data_rollback()` 写 `recovery_required=True` 前剥离 `retry_after_unix`；
  - 完成先 RED 后 GREEN 的永久端到端回归测试（直接覆盖真实 `main(pending_only=True)` 与 `main(pending_only=False)` 串联路径）：U11 专项 12/12 PASS、HA target-binding CI 全套 336 PASS / 1 expected SKIP、R8 focused CI 全套 201 PASS、受控替换执行器 7/7 PASS、ruff / py_compile / `systemd-analyze verify` / `check_public_repository_safety.py` 全过；
  - 构建并双构建核验候选 `ha-recovery.pyz`（`507b23c92fcd853fa06340c713e247da28bcce5c572e466bae8ba3bcff029bd0`，502850 bytes，与 live 基线 `80711010...` 相比 10/10 非 pyz 负载逐字节一致）；
  - 通过受控执行器 `tools/execution_packages/n3w/t1_ota_r8v13_07/N3W_T1_R8V13_07_U11_REENTRY_PYZ_REPLACEMENT_20261126.py`（`25bd01ad...`，SHA256 `d93f6782...`）在备用 T1 完成：
    1. `--mode readonly-rebind`：`RESULT=R8V13_07_U11_PYZ_REPLACEMENT_READONLY_REBIND_PASS`；
    2. `--mode replace`：`RESULT=R8V13_07_U11_PYZ_REPLACEMENT_PASS`（仅原子替换 `ha-recovery.pyz` 为 `507b23c9...`，容器未动、无重启、无授权重放）；
    3. 自然 30 秒 timer 触发 Attempt 2 后 `--mode observe`：`RESULT=R8V13_07_U11_OBSERVE_PASS`，事务 `86b2fb28...` 推进至 `TX_STATUS=COMMITTED` / `TX_PHASE=U13A_COMMITTED`（`TX_FILE_SHA256=7de77da1a77b68d2cebd2e4fb66cfd437af454daed6af8e7310307b9bffbb94c`、`TX_ATTEMPTS=2`、`monitoring_path=PASS`、`protected_data=PASS`、`TX_RECEIPT_PRESENT=true`、`TX_RETRY_AFTER_UNIX=null`、`TX_RECOVERY_REQUIRED=false`、HA 运行 `local/n3w-homeassistant:2026.10.0-0c73235a` / `sha256:c261fa53f305...`）；
  - `KF-155` 已更新为 `GUARDED` 并完成脱敏实机闭环文档归档（`5a6f1ea88f1776228db91aafa6216f85634861ef`）。
- **当前状态**：`R8V13-07` 实机已达 `U13A_COMMITTED`，本轮按用户指令暂停推进，交由新会话衔接。
- **当前停点**：停在 `R8V13-07` 实机闭环归档点；尚未执行 `R8V13-08`（`exact 2026.10.0` 健康前驱基线完整只读确认），尚未同步更新 `N3W_CURRENT_STATE.md` / `STAGE_EXECUTION_PLAN_TEMPLATE.md` 的节点状态字段，尚未合入基线分支。

## 2. GitHub 续接入口

- **唯一授权仓库**：`chrenguo-stack/HomeAssistant_Anti`（私有；**严禁读写或触碰 `chrenguo-stack/HomeAssistant` 原仓**）
- **当前活动修复分支**：`fix/r8v13-07-u11-pending-acceptance-reentry-20261126`
- **基线来源分支 / SHA**：`review/t1-ota-r8-existing-tx-predecessor-prep-20261123` @ `b42fd47125f4641827f3ac9dd90ce6f98b476693`
- **关键提交链（位于 `fix/r8v13-07-u11-pending-acceptance-reentry-20261126`）**：
  - 源码修复 + E2E 回归：`c47d24294306be1b121aaadaf7c03f3d144e46b4`
  - 受控替换执行器（Python 3.9 兼容 + SSH base64）：`25bd01ad36f99475e39abb1bddc8625e6a8d27cc`
  - `KF-155 GUARDED` + 实机 `U13A_COMMITTED` 闭环归档：`5a6f1ea88f1776228db91aafa6216f85634861ef`
- **Master Task Document**：`docs/development/templates/STAGE_EXECUTION_PLAN_TEMPLATE.md`
- **Master Task Document SHA**：`434224b8491b7d4521ca7489c1e5a9ffd800af8a`
- **Current Stage / Task**：`N3W_T1_CORE_STACK_OTA_V1_3_R8_PHYSICAL_ACCEPTANCE / R8V13-07 (U13A_COMMITTED; ready for R8V13-08)`
- **后续完整任务链**（严格冻结，不得擅自重排或跳过）：
  - `R8V13-08`：exact 2026.10.0 健康前驱基线确认（只读核对 HA exact ref/portable identity、Manager/Broker peer health、HA data/monitoring/protected state、transaction terminal）
  - `→ R8V13-09`：事务 B fresh R8：`2026.10.0 → 2026.10.4` 正常成功路径
  - `→ R8V13-10`：动态容量不足 fault injection（target / predecessor export / protected-data backup / 停服后内部空间不足）
  - `→ R8V13-11`：恢复 / 真实故障 fault injection（archive/identity drift、target load/start failure、业务验收失败、protected-data rollback、recovery-health failure）
  - `→ R8V13-12`：完整 U13B rollback 验收
  - `→ R8V13-13`：关键中断 / 断电续办验收（含 `KF-155` Bug 2 `pending_only=False` U11 断电接管实机验收）
  - `→ R8V13-14`：R8 V1.3 最终验收结论
- **相关文档与证据**：
  - 产品架构：`docs/development/N3W_T1_CORE_STACK_OTA_PRODUCT_ARCHITECTURE_V1.3_20261123.md`
  - 已知故障：`docs/development/KNOWN_FAILURES_AND_REGRESSION_GUARDS.md`（见 `KF-155`）
  - 本次根因与实机闭环文档：`docs/development/N3W_T1_OTA_V1_3_R8V13_07_U11_PENDING_ACCEPTANCE_REENTRY_DUAL_BUG_ROOT_CAUSE_AND_SOURCE_REPAIR_20261126.md`
  - 当前状态与索引：`docs/development/N3W_CURRENT_STATE.md`、`docs/development/N3W_CURRENT_STATE_INDEX.md`（待新会话结合 `R8V13-08` 实机只读确认一并刷新）
  - 受控替换与观测执行器：`tools/execution_packages/n3w/t1_ota_r8v13_07/N3W_T1_R8V13_07_U11_REENTRY_PYZ_REPLACEMENT_20261126.py`

新会话不得仅凭本 handoff 假定备用 T1 运行态仍与停点一致；进入 `R8V13-08` 前必须做 fresh read-only rebind。

## 3. 下一步

- **下一动作（`R8V13-08` — 纯只读，零实机写入）**：
  1. 在 `chrenguo-stack/HomeAssistant_Anti` fresh rebind `fix/r8v13-07-u11-pending-acceptance-reentry-20261126`、Master Task Document（`434224b8...`）、`KF-155` 与实机闭环记录；
  2. 准备并执行 `R8V13-08` 备用 T1 只读前驱基线确认，逐项核验：
     - HA 运行精确身份（`local/n3w-homeassistant:2026.10.0-0c73235a` / `sha256:c261fa53f30508951833492ba2a19af6cfbb6aa8f2806b531d8f5c6599265306` 及 portable identity）；
     - Manager（`local/greenhouse-manager:fresh-1cae18039eee`）与 Broker（`local/n3w-mosquitto:2.1.2-3184566d`）及全部核心 systemd 单元健康；
     - HA 受保护数据（history / pairing）、正式 Manager → Broker → HA monitoring self-test 与运行挂载一致；
     - 事务 A（`86b2fb28...`，`TX_FILE_SHA256=7de77da1...`）保持 `COMMITTED / U13A_COMMITTED`、`recovery_required=false`，live `ha-recovery.pyz` 为 `507b23c9...`，绑定 USB UUID `b72ac2fc-79a0-4fb8-888e-f35b0114f959` 与剩余空间现状；
     - 核对 `/etc/n3wfc4/docker-compose.yml` 与 `/etc/n3wfc4/docker-compose.env` 已收敛到 `2026.10.0`（且旧 `2026.10.4` 镜像不在本机运行）。
  3. `R8V13-08` 全部只读核验 `PASS` 后，归档 `R8V13-08` 只读验收结论并同步更新 `N3W_CURRENT_STATE.md` / `STAGE_EXECUTION_PLAN_TEMPLATE.md`（若用户同意，同步收敛分支），然后停在 `R8V13-09` 实机授权边界前。
- **允许范围**：
  - 仅操作 `chrenguo-stack/HomeAssistant_Anti`；
  - 编写/测试 `R8V13-08` 纯只读验收脚本与文档归档；
  - 由用户在本地 Mac Terminal 执行针对备用 T1 的只读核验命令。
- **暂停边界 / 严格禁止**：
  - 严禁读写或触碰 `chrenguo-stack/HomeAssistant` 原仓；
  - 严禁未经单独授权进入 `R8V13-09`（创建/准备/安装事务 B）；
  - 严禁复活或重放终态事务 A（`86b2fb28...`）或已消费的 INSTALL 授权；
  - 严禁 Broker OTA、PR merge、release、生产发布或重启备用 T1。
- **本地 Mac 执行环境约束（必须继承）**：
  - Mac Terminal 为 macOS 默认 zsh（未开 `INTERACTIVE_COMMENTS`），**给用户粘贴的命令代码块严禁包含 `#` 注释行**；
  - 用户本机 Mac 仅安装 Apple 自带 `/usr/bin/python3`（Python 3.9），任何在 Mac 本地运行的执行脚本必须仅使用 Python 3.9 标准库语法（不得在本地导入含 `dataclass(slots=True)` 等 3.10+ 特性的模块）；
  - 备用 T1 通过 SSH 密码登录（支持 `ssh -MNf -S <ctl>` 复用连接）；GitHub HTTPS 如遇偶发 HTTP/2 帧错误可加 `git -c http.version=HTTP/1.1`。

## 3A. 条件补充信息

```text
TARGET=spare T1 (SSH ED25519 fingerprint SHA256:LmyuK0O6XX0IGPpTtBdaa/WEQgd7Msr0Swv4hubkqQE; LAN address supplied privately via N3W_T1_SSH_TARGET); bound USB UUID b72ac2fc-79a0-4fb8-888e-f35b0114f959
MUTATION_OR_RECOVERY_ACTION=NONE (R8V13-08 is read-only baseline confirmation only; no T1 mutation authorized)
PRE_ACTION_BASELINE=UNKNOWN_FRESH (last observed 2026-11-26: HA local/n3w-homeassistant:2026.10.0-0c73235a sha256:c261fa53f30508951833492ba2a19af6cfbb6aa8f2806b531d8f5c6599265306 running; Manager local/greenhouse-manager:fresh-1cae18039eee; Broker local/n3w-mosquitto:2.1.2-3184566d; live ha-recovery.pyz 507b23c92fcd853fa06340c713e247da28bcce5c572e466bae8ba3bcff029bd0; tx 86b2fb28... COMMITTED/U13A_COMMITTED file sha256 7de77da1a77b68d2cebd2e4fb66cfd437af454daed6af8e7310307b9bffbb94c)

AUTHORIZATION_SOURCE=none for T1 writes (previous U11 pyz replacement authorization was consumed cleanly; no active write authorization carried forward)
AUTHORIZATION_SCOPE=R8V13-08 read-only verification and HomeAssistant_Anti archive/prep only
AUTHORIZATION_STATE=NONE_FOR_MUTATION
AUTHORIZATION_REPLAY_ALLOWED=false

EXACT_SOURCE_HEAD=c47d24294306be1b121aaadaf7c03f3d144e46b4 (product source repair) / 5a6f1ea88f1776228db91aafa6216f85634861ef (archive closure before this handoff)
EXACT_ARTIFACT=live ha-recovery.pyz sha256 507b23c92fcd853fa06340c713e247da28bcce5c572e466bae8ba3bcff029bd0 (502850 bytes; manifest 48d4ccd69f512bd21b5a7600cba583e035433113006d7280f0251f83c31e596a; 10/10 non-pyz byte-identical)
EXACT_TRANSACTION=86b2fb28429672f6bd27269a62549d774e50814e1e428d6a79a8de531eb0cea0 / COMMITTED / U13A_COMMITTED / file sha256 7de77da1a77b68d2cebd2e4fb66cfd437af454daed6af8e7310307b9bffbb94c / attempts=2 / monitoring_path=PASS / protected_data=PASS / receipt=true (TERMINAL, NO REPLAY)
EXACT_RUNTIME_AUTHORITY=live repaired ha-recovery.pyz 507b23c92fcd853fa06340c713e247da28bcce5c572e466bae8ba3bcff029bd0; HA running 2026.10.0-0c73235a

LAST_SUCCESSFUL_STEP=R8V13-07 U11 pyz controlled replacement PASS + natural timer Attempt 2 U13A_COMMITTED PASS + KF-155 GUARDED archived on HomeAssistant_Anti
ACTUAL_CHANGES_ALREADY_MADE=only /opt/n3w-t1-core-updater/ha-recovery.pyz replaced from 80711010... to 507b23c9... on spare T1; natural timer completed U11->U13A_COMMITTED; zero manual tx edit, zero reboot, zero container restart
ROLLBACK_OR_RECOVERY_ENTRY=transaction A is cleanly committed (U13A_COMMITTED) and HA 2026.10.0 is running healthy; no recovery in progress

FRESH_REBIND_REQUIRED=true
STOP_CONDITION=if R8V13-08 finds any 2026.10.0 baseline / data / monitoring / peer-health / transaction drift, stop and diagnose before R8V13-09; if R8V13-08 PASS, stop before R8V13-09 fresh transaction B authorization
```

## 4. 新会话启动语

```text
全程使用简体中文。唯一授权开发仓库为 chrenguo-stack/HomeAssistant_Anti，严格禁止读写或触碰 chrenguo-stack/HomeAssistant 原仓。

先读取：
- AGENTS.md
- docs/development/templates/STAGE_EXECUTION_PLAN_TEMPLATE.md
- docs/development/N3W_T1_CORE_STACK_OTA_PRODUCT_ARCHITECTURE_V1.3_20261123.md
- docs/development/KNOWN_FAILURES_AND_REGRESSION_GUARDS.md（关注 KF-155）
- docs/development/N3W_T1_OTA_V1_3_R8V13_07_U11_PENDING_ACCEPTANCE_REENTRY_DUAL_BUG_ROOT_CAUSE_AND_SOURCE_REPAIR_20261126.md
- docs/development/N3W_T1_OTA_V1_3_R8V13_07_U13A_COMMITTED_TO_R8V13_08_MINI_HANDOFF_20261126.md

fresh rebind：
- repository chrenguo-stack/HomeAssistant_Anti
- branch fix/r8v13-07-u11-pending-acceptance-reentry-20261126
- live spare-T1 terminal transaction 86b2fb28... (U13A_COMMITTED / 7de77da1...), live ha-recovery.pyz (507b23c9...), HA 2026.10.0 / Manager / Broker / protected data / monitoring / USB state

当前停点：
R8V13-07 事务 A 已在备用 T1 通过 KF-155 修复后自然完成 U13A_COMMITTED 实机闭环并归档；尚未开始 R8V13-08。

当前任务 → 下一任务链：
R8V13-08（exact 2026.10.0 健康前驱基线只读确认）
→ R8V13-09（事务 B fresh R8：2026.10.0 → 2026.10.4 正常成功路径）
→ R8V13-10（动态容量不足 fault injection）
→ R8V13-11（恢复 / 真实故障 fault injection）
→ R8V13-12（完整 U13B rollback 验收）
→ R8V13-13（关键中断 / 断电续办验收）
→ R8V13-14（R8 V1.3 最终验收结论）

本轮操作约束：
- 给用户粘贴到 Mac Terminal（zsh）的命令严禁带 # 注释行；
- 本地 Mac 仅含 Python 3.9，本机运行脚本须兼容 Python 3.9 标准库；
- 仅执行 R8V13-08 只读核验与状态/证据归档，不得提前进入 R8V13-09、不得重放事务 A、不得做 Broker OTA / merge / release。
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
