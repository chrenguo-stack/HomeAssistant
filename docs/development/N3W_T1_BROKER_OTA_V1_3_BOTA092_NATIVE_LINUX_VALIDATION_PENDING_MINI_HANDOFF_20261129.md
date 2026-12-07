# N3-W BOTA-09.2 源码修复已提交 → 原生 Linux 回归验证待执行 Mini Handoff

`MINI_HANDOFF_TEMPLATE_VERSION=1.2`
`HANDOFF_DATE=2026-11-29`

模板权威：chrenguo-stack/HomeAssistant main bf78ed80ac9586c702c045d953205c1a7082f627，docs/development/templates/mini-handoff-template.md，blob 3d57e9a2283acda660357d89c82de623cee4d972。本次只读引用该模板，全部写入均在 Anti 活动分支。

## 1. 当前任务与停点

- 当前任务：BOTA-09.2，修复 BOTA-09.1 轻量实机复验发现的 Broker-only 开机恢复分发遗漏。
- 已完成到：BOTA-09.1 确定性候选包 13/13 校验、受控部署、真实重启和终态保护/系统健康验证；无 HA 账本时启动服务输出 NO_PRE_CUTOVER_RECOVERY，未进入 Broker 分发，定时重试仅证明启动，未证明完成。HA 原账本已恢复，实机 HEALTHY。BOTA-09.2 源码及回归测试已提交，差异复核通过。
- 当前状态：等待用户执行原生 Linux 测试。MacPorts、Colima 和 Docker daemon 已安装并运行；Docker Hub 下载连接不通。Colima Ubuntu 24.04 AMD64 原生 Python 3.12.3 可用，依赖准备由用户报告 PASS。重复执行旧 Docker 指令在拉取 python:3.11 时失败，未进入 pytest。新指令已归档但尚无执行结果。
- 当前停点：S4 原生 Linux RED/GREEN、回归测试及确定性候选包构建之前。严禁把源码提交、环境准备或旧 BOTA-09.1 CI 视为 BOTA-09.2 测试通过。

## 2. GitHub 续接入口

- 仓库：chrenguo-stack/HomeAssistant_Anti；活动分支：feat/t1-broker-ota-v1-3-20261127；PR：未绑定。
- 当前 head（交接前状态对齐提交）：fbaec88fc600799ee477917174330f4f4b3f92da；本 handoff 文件的提交是后续仅文档归档，fresh rebind 时核查其父提交和差异。Anti main 已读：36f9f344e7b2783cd65bad3add4b08abcd7dff78。
- Master Task Document：docs/development/N3W_T1_BROKER_OTA_V1_3_STAGE_EXECUTION_PLAN_20261127.md
- Master Task Document SHA（blob）：bf3dd4673027a407baea808c0304be4e71bdf008
- Current Stage / Task：N3W_T1_CORE_STACK_OTA_V1_3_BROKER_OTA / BOTA-09.2 / S4_NATIVE_LINUX_VALIDATION。依据 master plan 第 7 节补充任务；原 BOTA-01～09 历史闭环不重写。
- Next Task Chain：S4 原生 Linux 回归及 exact build → S5 部署准备、只读基线、独立授权后受控部署 → S6 独立授权后 active Broker-only 中断/重启恢复验证 → S7 最终验收与归档。禁止自动推进 MOTA、Updater 自更新、R9、R10。
- Current State：docs/development/N3W_CURRENT_STATE.md
- State Index：docs/development/N3W_CURRENT_STATE_INDEX.md
- 相关证据：
  - docs/development/KNOWN_FAILURES_AND_REGRESSION_GUARDS.md（新增 BOTA-09.2 开机分发 OPEN 记录及本地网络环境记录；未擅自分配新数字 KF 编号）。
  - docs/development/N3W_T1_BROKER_OTA_V1_3_BOTA091_LIVE_REVERIFY_PROGRESS_20261129.md，证据提交 01a3191ef1b2ba5f461fadbf5cb13b8ca986677a。
  - docs/development/N3W_T1_BROKER_OTA_V1_3_BOTA092_STARTUP_DISPATCH_REPAIR_PROGRESS_20261129.md。
  - docs/development/N3W_T1_BOTA092_NATIVE_LINUX_VALIDATION_ENTRY_20261129.md，blob 6b66e225ba46f0a78f83058d0010e59928928ad3，完整可复制 Mac Terminal 命令。
  - RED test-only head f860da6821398647670a7fc928044c61a0086bcb；GREEN source head bd16b73e02b8252f4d5291a2a78af202da3b8b48。两者不可混用。GREEN 保留此前两项 HA pre-R9 evidence 加固。
- CI/artifact：BOTA-09.2 LOCAL_CI=PENDING；GitHub workflow 状态未验证，未手动触发；新候选包不存在，SHA 待实际构建，不能引用旧包冒充。
- 新会话执行前 fresh rebind main、活动分支、source heads、master plan 及原生 Linux 入口；如不一致，先恢复任务坐标。

## 3. 下一步

- 下一动作：在本地 Anti 仓库中，执行已归档原生 Linux 验证入口。使用 Colima guest 的 Python 3.12.3 和原生 Linux 临时目录；直接从本地 Git 对象获取冻结的 RED/GREEN 提交。不要再执行 docker run python:3.11，不升级 Mac Python，不重新安装 Colima。
- 验证：RED 旧缺陷必须因预期 dispatch 断言失败（非环境错误）；GREEN focused 测试通过；适用 updater/Broker 回归通过；安全检查、编译、两次确定性构建及 13 文件哈希校验；与实际部署 BOTA-09.1 原包核对，预期仅 PYZ 变化。历史 U1 外部包依赖测试明确排除；Docker 集成及其他 CI skip 不冒充 PASS。回传测试数量、失败/skip 原因、SOURCE_HEAD、PYZ_SHA256、PYZ_SIZE、MANIFEST_SHA256、BUNDLE_DIR 和最终 RESULT。
- 允许范围：原生 Linux 本地模拟、测试、局部明确缺陷修复、构建及 Anti 归档；本次交接不执行这些动作。
- 暂停边界：S4 未过不得部署。S5 实机写入前需新候选包、fresh read-only 基线及明确授权；S6 真实中断/reboot 需明确授权，不得伪造活动账本或重放终态交易。禁止主仓写入、生产 T1、USB 格式化/删除、merge、release 和 MOTA。
- 用户操作：从 GitHub 入口复制原生 Linux 指令在 Mac Terminal 执行并返回完整输出。Mac zsh 粘贴命令不包含注释行。若 Colima mount/git safe.directory/pytest 依赖或外部环境异常，先报告具体失败而非重复安装。必要时用 git -c http.version=HTTP/1.1 fetch origin <branch>。
- 保留本地旧候选包及所有日志，不删除工作区。原始现场文件未由助手直接检查，需新会话核实本地 git status 与相关日志；不得声称用户工作树已清洁。

## 3A. 条件补充信息

```text
TARGET=local Anti checkout + Colima native guest; future spare T1 (ED25519 fingerprint SHA256:LmyuK0O6XX0IGPpTtBdaa/WEQgd7Msr0Swv4hubkqQE; LAN target supplied privately)
MUTATION_OR_RECOVERY_ACTION=NONE on T1 during S4
PRE_ACTION_BASELINE=last observed spare T1 HEALTHY; boot 469a56ca-40bf-47bc-a47d-d09ecda7ede4; broker 2.1.4-5d96ab48; HA 2026.10.4-5881590f; manager fresh-1cae18039eee; zero Docker volumes; MQTT manager/HA authenticated; HA HTTP 401; all 3 guards passed

AUTHORIZATION_SOURCE=user entered BOTA-09.2; no new T1 write/reboot authorization
AUTHORIZATION_SCOPE=local source/test/build/archive only; later live action requires explicit approval
AUTHORIZATION_STATE=N/A
AUTHORIZATION_REPLAY_ALLOWED=false

EXACT_SOURCE_HEAD=bd16b73e02b8252f4d5291a2a78af202da3b8b48
EXACT_ARTIFACT=BOTA-09.2 pending; BOTA-09.1 live source d679188b707c3c7af10f5382176cef98da4ff1f8 PYZ 3dbd3dde031c3192efa4e2bd0ff9c91b317e4ca246f99fad7491ae60f1a8abab size 628904 manifest d71c03d99e87c84b18a9e3b9fa3773be852f5d138c2074e6af0b5b59d8341eb9
EXACT_TRANSACTION=Broker 3e183a90de14990b71bfd6a6098bf9cc696a1aac791fd57614bab88b0d5596d5 / B10A_COMMITTED / file 066c1a823f2974966fd7af9bed63816873bec1d3db1512e9701ba776c4feb6cc; HA U13B_ROLLED_BACK / file f99faf6ddf1858649ed52cb5b9a940a691001487fe4b56681cd5b02daa2ba2ba
EXACT_RUNTIME_AUTHORITY=last observed BOTA-09.1 live PYZ; DynSec b319d0027f67b9d5cf4c06fc4aed3eec45df6a1e11f286f724027cedcfa889cb
LAST_SUCCESSFUL_STEP=source repair committed; native guest Python/dependencies operator reported available; BOTA-09.1 physical healthy result archived
ACTUAL_CHANGES_ALREADY_MADE=BOTA-09.1 three changed control-plane files deployed, reboot completed and HA ledger restored; BOTA-09.2 no further T1 changes; local VM resolver modified for diagnosis, network not proven fixed
ROLLBACK_OR_RECOVERY_ENTRY=no active recovery; prior control-plane files preserved on spare T1 in private predecessor backup from P3B; no rollback needed based on last health, fresh verify before any later mutation
FRESH_REBIND_REQUIRED=true
STOP_CONDITION=S4 failure or source/artifact/environment drift; otherwise stop before S5 T1 writes until explicit authorization
```

## 4. 新会话启动语

```text
继续 N3-W 当前任务。全程简体中文，开发写入仅限 chrenguo-stack/HomeAssistant_Anti。
先读取（活动分支）：
- AGENTS.md
- docs/development/N3W_T1_BROKER_OTA_V1_3_STAGE_EXECUTION_PLAN_20261127.md（第 7 节）
- docs/development/N3W_CURRENT_STATE.md
- docs/development/N3W_CURRENT_STATE_INDEX.md
- docs/development/KNOWN_FAILURES_AND_REGRESSION_GUARDS.md
- docs/development/N3W_T1_BROKER_OTA_V1_3_BOTA091_LIVE_REVERIFY_PROGRESS_20261129.md
- docs/development/N3W_T1_BROKER_OTA_V1_3_BOTA092_STARTUP_DISPATCH_REPAIR_PROGRESS_20261129.md
- docs/development/N3W_T1_BOTA092_NATIVE_LINUX_VALIDATION_ENTRY_20261129.md
- 本 mini handoff

fresh rebind：
- Anti repository main
- feat/t1-broker-ota-v1-3-20261127（状态对齐 fbaec88fc600799ee477917174330f4f4b3f92da，之后仅交接归档）
- RED f860da6821398647670a7fc928044c61a0086bcb
- GREEN bd16b73e02b8252f4d5291a2a78af202da3b8b48
- master plan blob bf3dd4673027a407baea808c0304be4e71bdf008
- 本地 Colima guest Python 3.12.3、依赖、Git 对象、旧包；不访问 Docker Hub

当前停点：BOTA-09.2 源码与回归测试已提交，S4 新版原生 Linux 验证尚未执行。上一次旧 Docker 指令在镜像下载阶段失败，不是产品测试失败。备用 T1 上次观测 HEALTHY，仍为 BOTA-09.1 候选。

当前任务：BOTA-09.2 / S4_NATIVE_LINUX_VALIDATION。
下一任务链：S4 RED/GREEN + 回归 + exact build → S5 部署准备和授权后部署 → S6 授权后真实 Broker-only 中断/重启恢复 → S7 验收归档。

直接恢复原生 Linux 测试入口，不重复恢复 Mac 开发环境。
按现有授权边界继续；如发现 source/runtime/authorization/evidence drift，停止受影响操作并重新判定。未经明确授权不得 T1 写入、reboot、USB 操作、merge、release、生产部署或 MOTA。
```

## 5. mini handoff 完整性检查

```text
MINI_HANDOFF_TEMPLATE_VERSION=1.2
MINI_HANDOFF_COMPLETE=PASS
TEAM_SHARED_WORKSPACE=GITHUB
GITHUB_STATE_ALIGNED=true
IMPORTANT_CHAT_ONLY_ARTIFACT_COUNT=0
UNARCHIVED_CRITICAL_RESULT_COUNT=0
LOCAL_PRIVATE_ARTIFACT_AUDIT=NOT_PERFORMED
LOCAL_WORKTREE_CLEAN=NOT_VERIFIED
PRIVATE_RAW_LOG_DIGEST=NOT_VERIFIED
REPOSITORY_SAFETY_CHECK=NOT_RUN_ON_ALIGNMENT_COMMIT
LIVE_OR_PHYSICAL_MUTATION_PENDING=true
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

Counts apply to reported conversation facts and known reusable outputs now archived; no claim of direct audit of private Mac logs or filesystem. Current live state is last observed, not freshly measured. S4 can be resumed within local authorization; live execution remains blocked until separately authorized. Repository safety scan is pending local validation; no private LAN address, account-home absolute path or credentials added.
