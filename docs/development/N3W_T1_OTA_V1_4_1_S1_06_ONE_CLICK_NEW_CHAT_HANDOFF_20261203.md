# N3-W T1 OTA V1.4.1 · S1-06 入口修复、整体复核与实机验证交接

2026-12-03（新加坡时间）。**新对话按顺序推进：先修复自动分发和一次点击入口，再对 V1.4.1 的整条 OTA 链路做整体复核，最后进入获准的实机验证。** 复用 V1.3 已验证的代码框架，改动限于 V1.4.1 新要求所需的适配。

## 任务坐标

| 项目 | 交接快照 |
| --- | --- |
| 仓库及 PR | [`chrenguo-stack/HomeAssistant_Anti` 草稿 PR #12](https://github.com/chrenguo-stack/HomeAssistant_Anti/pull/12) |
| 唯一实施分支 | `integrate/n3w-t1-ota-v1-4-s1-clean-successor-20261130` |
| 归档前远端 main | `92e90cb2a71e30a7d429538009fce5984a324c4c` |
| 本次修订前实施分支与 PR head | `b0307f10e17ecc1e007044a0d9cace291869421e` |
| 原 S1-06 实现源码及 tree | `b5b9c76726bf80bf71a559ec69ea500c07b9a3bd` / `17f0f3b52730a02e968fc6189aaf6b20460201f2` |
| 当前任务 | S1-06 软件补齐。S1-01 至 S1-05 已完成源码复核。S1-07 未开始。 |
| 主计划版本与 blob | `1.41` / `9f95e654441d0389d24f246a98617ea7b670dae8` |
| 证据 | `EV-20261202-033` 至 `EV-20261202-035` 记录分步控制、宿主恢复和实机前停点。`EV-20261203-001` 记录自动分发及一次点击缺口。 |

进场先读 `AGENTS.md`、[V1.4.1 架构](N3W_T1_CORE_STACK_OTA_PRODUCT_ARCHITECTURE_V1.4.1_20261130.md) 第 1、2.5、3、8 节、[S1 主计划](N3W_T1_SINGLE_COMPONENT_OTA_V1_4_S1_STAGE_EXECUTION_PLAN_20261130.md#s1-06--统一产品入口与只读状态)、[Current State](N3W_CURRENT_STATE.md)、[State Index](N3W_CURRENT_STATE_INDEX.md) 和 [S1-06 证据](../test-evidence/t1-ota-v1.4-s1/20261202-S1-06-software-exit.md)。重新核对远端 main、PR、实施分支及源码与工件绑定。入口修复后的整体验证是独立任务，沿用 S1 编号和后续阶段顺序。

## 已确认的两处软件缺口

| 缺口 | 当前行为 | 需要实现的产品行为 |
| --- | --- | --- |
| Manager 签名候选自动获取和准备 | 已检入的 HTTPS 下载及物化路径只适用于 HA。Manager 和 Broker 的新入口读取宿主已准备好的本地签名缓存及批准记录。 | 复用现有受信任发布和分发机制。宿主自动发现、获取、核验和准备适用候选，并按现有权限与事务约束建立安装所需的本地授权记录。普通用户无需操作发布元数据、上传 tar 或填写授权 ID。 |
| 一次确认触发整笔单组件升级 | HA 依次提供「检查」「准备」「安装」。后台定时器接管的是已提交的一个动作，需要后续界面动作才能推进。 | 用户选定一个可用组件后点击一次「升级」。后台完成必要检查、准备、安装、健康验收及恢复，界面只读展示真实进度与终态。切换页面、前端断开或重复投递不会要求再次确认或启动第二笔安装。 |

先用 Manager 验证从发布输入到 HA 一次点击的完整链路。复核共用入口中的 Broker 同类行为，覆盖拟开放的 Manager/Broker 单组件升级，同时保留现有 HA 入口、状态合同和绑定 USB 提示。复用 `T1_Core_Updater`、现有签名校验、事务锁、单组件执行器及恢复定时器。每笔仍只允许一个批准组件变化。发布授权、精确前代、兼容性及恢复门禁继续有效。

## 复用基线、源码入口与工件绑定

评估改动前，先定位现成的实现、调用方及验证证据。整体复核逐条对照以下基线：

| 组件 | 优先沿用的代码和证据 |
| --- | --- |
| HA | 沿用 V1.3 的签名下载、候选物化、宿主 IPC、安装执行器、绑定 USB 机制及定时恢复。R8 已在备用 T1 验证正常升级、自动回滚和实机重启续办，精确产品源码为 `8bf8a94c071a0db2f6f9f2c12d2f5100b3dadd85`。该轮实机试验分别批准准备和安装，安装请求交给宿主后自动执行。新的一次点击入口须单独验证。[R8 验收](N3W_T1_OTA_V1_3_R8V13_14_FINAL_ACCEPTANCE_CLOSURE_20261127.md) · [正常升级记录](N3W_T1_OTA_V1_3_R8V13_09_TX_B_U13A_COMMITTED_CLOSURE_20261126.md) |
| Broker | 沿用 `BrokerOtaEngine` 的准备、安装、状态及恢复。BOTA-08 的实机验收覆盖正常提交、回滚、容量和真实重启，BOTA-09.2 归档限定实验室验收范围。[Broker 验收](N3W_T1_BROKER_OTA_V1_3_BOTA09_FINAL_ACCEPTANCE_CLOSURE_20261127.md) |
| Manager | 沿用 Generic V2 的 `plan()`、`apply()` 和宿主恢复。保留已验证的保护数据、前代启动及健康补验。现有 Manager A-to-B 工件仅证明各自绑定的历史目标。[Manager 恢复证据](../test-evidence/t1-ota-v1.4-s1/20261201-S1-04-manager-recovery.md) |

把适配集中在可信发布与候选准备、单组件准入、统一产品入口和只读状态。安装、备份、服务切换、业务验收、回滚和断电恢复沿用原引擎。对确因 V1.4.1 合同需要修改的底层实现，逐项记录变更理由及被影响的回归证据。

- 分发和准入。 [`n3w_t1_core_updater_signed_release.py`](../../tools/n3w_t1_core_updater_signed_release.py) 与 [`n3w_t1_core_updater_ha_recovery_deploy.py`](../../tools/n3w_t1_core_updater_ha_recovery_deploy.py) 提供现有 HA 下载和物化路径。[单组件签名合同](N3W_T1_OTA_V1_4_1_S1_02_SIGNED_RELEASE_CONTRACT.md) 及 [`n3w_t1_core_updater_release_contract.py`](../../tools/n3w_t1_core_updater_release_contract.py) 提供共用签名准入。
- 界面和执行。 [`ha_update.py`](../../host/greenhouse-manager/src/greenhouse_manager/runtime/ha_update.py) 发布阶段按钮，[`t1_ota_manager.py`](../../host/greenhouse-manager/src/greenhouse_manager/runtime/t1_ota_manager.py) 及 [`t1_ota_ipc.py`](../../host/greenhouse-manager/src/greenhouse_manager/runtime/t1_ota_ipc.py) 转发受限意图，[`n3w_t1_core_updater_product_intent.py`](../../tools/n3w_t1_core_updater_product_intent.py) 和 [`n3w_t1_core_updater_ha_recovery_startup.py`](../../tools/n3w_t1_core_updater_ha_recovery_startup.py) 负责宿主排队和执行。现有[隔离测试](../../tests/tools/test_n3w_t1_core_updater_release_contract.py) 分别提交三个动作，用合成签名及授权验证分步路径。
- 用户报告的 Mac 上的 `manager-arm64.tar` 为 `linux/arm64`，标签 `local/greenhouse-manager:fresh-b5b9c76726bf`，归档 SHA-256 `6daf102e425b3194b13562ddb7d42803438230d8bb1a604fcef338570cbe5538`，镜像清单 `sha256:1bb0b7e5471954941682f4d727937bc5c82996c9e7826a77cd9a800e08d158bd`。云端留存归档实测 SHA-256 `bdb8433576126504e1c5661b61ae9729eeb94fe950be9fdd050d9ee8ee41bd36`。两份归档各有独立身份，未找到 `6daf102e…` 的签名发布记录。历史 Manager A-to-B CI 工件也绑定其他目标。测试修复版时，以实际修复源码、已验证构建和新发布绑定为准，保留旧包记录供追溯。[工件复核](../test-evidence/t1-ota-v1.4-s1/20261202-S1-06-software-exit.md#一次点击与自动分发复核--ev-20261203-001)

## 下一对话任务与进场条件

### 1. 修复入口并验证软件闭环

1. 追踪项目已有的构建、签名发布、可信来源和宿主准备接线，确认哪些可复用。若外部测试渠道、签名授权或工件身份仍缺材料，归档具体缺项和证据。使用隔离签名样本继续可完成的软件验证。
2. 小步补齐共用入口。先在隔离环境验证从可信来源到宿主候选自动就绪，再用同一候选验证普通用户一次点击后自动执行。状态查询保持只读，安装授权保持宿主控制并绑定准确事务。过程中的必要介质条件按现有合同提示。
3. 归档成功与拒绝路径。成功路径从唯一签名候选出发，验证一次请求、唯一事务、目标组件变更、同伴镜像身份保留及健康后持久提交。拒绝路径验证错误签名、摘要不符、前代不匹配、无有效授权和活动事务均在危险写入前被拦截。验证重复点击、界面断开、执行中断、自动续办和自动恢复前代。历史分步测试或手工预置宿主候选只能说明其各自覆盖范围。
4. 运行受影响测试、隔离端到端及适用的精确 GitHub CI。把源码提交、Manager 镜像、匹配的恢复包、归档及签名候选摘要、测试结果绑定并归档。任何自动链路缺口未补齐时，保留 S1-06 阻塞和证据。入口通过后才进入整体复核。

### 2. 对 V1.4.1 整条 OTA 链路做整体复核

- 以修复后的 PR 精确提交为对象，对照 V1.3 已验收源码、S1-01 至 S1-06 的归档和 V1.4.1 架构。逐项标明沿用的 V1.3 实现、V1.4.1 必要适配和发现的偏离，附源码位置及证据。确认一笔事务只改变一个组件，沿用同一宿主执行器和全局互斥。
- 覆盖 HA、Manager、Broker 从发布来源、签名和前代组合校验，到准备、授权、安装、健康验收、数据保护、自动回滚、重启接管和只读终态的完整链路。核对既有 HA 绑定 USB 行为、独立组件兼容性、并发拒绝和旧协议。检查入口修复是否改变已验收的底层行为或绕过安全门禁。
- 按实际差异判定证据能否复用。清楚标明旧实机证据绑定的源码、工件和场景，补齐受影响的隔离回归及精确 CI。以表格归档「检查项、复用代码或必要适配、证据、PASS 或阻塞」。发现偏离时先针对性修复并复核；仍有阻塞则停在该项。

### 3. 进入获准的实机验证

入口软件闭环和整体复核均通过并归档后，依据精确候选、匹配恢复包和测试 T1 基线安排实机验收，使用同一流程验证一次点击、宿主接管和真实终态。取得对应授权前停在实机前。访问 T1、板卡、USB、生产环境、合并和正式发布不在本交接归档操作范围内。

~~~text
TEAM_SHARED_WORKSPACE=GITHUB
IMPORTANT_CHAT_ONLY_ARTIFACT_COUNT=0
TEAM_SHARE_COMPLETENESS=PASS
TEST_EVIDENCE_IDS=EV-20261203-001
~~~
