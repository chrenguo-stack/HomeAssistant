# N3-W T1 OTA V1.4.1 · S1-06 收口至 S1-07 新会话交接

`MINI_HANDOFF_TEMPLATE_VERSION=1.2` · 2026-12-04（新加坡时间）

**S1-06 已在备用 T1 范围内收口。新会话复核 GitHub 坐标后进入 S1-07「精确候选与实验室回归」。** 本轮止于交接归档，S1-07 的执行状态仍为 `NOT_STARTED`。

## 1. 任务权威与 GitHub 坐标

| 对象 | 交接时核实的坐标 |
| --- | --- |
| 仓库与产品实施 | `chrenguo-stack/HomeAssistant_Anti`，[PR #12](https://github.com/chrenguo-stack/HomeAssistant_Anti/pull/12) 为 OPEN/DRAFT，实施分支 `integrate/n3w-t1-ota-v1-4-s1-clean-successor-20261130` |
| 产品源码 head / tree | `051ee767a901b52131386470ed8d5fa96a82d2f7` / `bdebd96a2dbdf603f1b6eceebc2f5835071a1d6a` |
| 远端 main / PR API base SHA | `92e90cb2a71e30a7d429538009fce5984a324c4c` / `36f9f344e7b2783cd65bad3add4b08abcd7dff78`。续接时各自复核。 |
| S1-06 收口证据 | `archive/n3w-t1-ota-s1-06-592bdeb1-20261203`，固定收口提交 `aae9f61c0dd6e34e878fea66c570c77e52cd0d1a` |
| 主计划 | [S1 阶段执行计划 v1.44，S1-07](N3W_T1_SINGLE_COMPONENT_OTA_V1_4_S1_STAGE_EXECUTION_PLAN_20261130.md#s1-07--精确候选与实验室回归)，blob `fb565e7626a59b7e51f361fdd79d04eed58eae89`。第 5.1 节和第 6 节提供补充验收判据。 |
| 状态与规则 | [Current State](N3W_CURRENT_STATE.md) · [State Index](N3W_CURRENT_STATE_INDEX.md) · [AGENTS.md](../../AGENTS.md) · [CI 策略](N3W_CI_POLICY_MANIFEST_V1.json) · [已知故障与回归护栏](KNOWN_FAILURES_AND_REGRESSION_GUARDS.md) |
| 产品合同 | [V1.4.1 架构](https://github.com/chrenguo-stack/HomeAssistant_Anti/blob/efd9865e34d16a748b079d99735e72054912a9e0/docs/development/N3W_T1_CORE_STACK_OTA_PRODUCT_ARCHITECTURE_V1.4.1_20261130.md) · [S1-02 签名准入](N3W_T1_OTA_V1_4_1_S1_02_SIGNED_RELEASE_CONTRACT.md) |

```text
MASTER_TASK_DOCUMENT=docs/development/N3W_T1_SINGLE_COMPONENT_OTA_V1_4_S1_STAGE_EXECUTION_PLAN_20261130.md
MASTER_TASK_DOCUMENT_VERSION=1.44
MASTER_TASK_DOCUMENT_SHA=fb565e7626a59b7e51f361fdd79d04eed58eae89
CURRENT_STAGE=N3W_T1_CORE_STACK_OTA_V1_4_S1_SINGLE_COMPONENT_CONVERGENCE
CURRENT_TASK_ID=S1-06
S1_06_STATUS=COMPLETE_SCOPED_LAB
NEXT_TASK_ID=S1-07
S1_07_STATUS=NOT_STARTED
NEXT_TASK_CHAIN=S1-07 -> S1-08 -> S2
```

## 2. S1-06 收口证据与实机基线

- `EV-20261203-075`、`EV-20261203-076` 完成三组件源码复核和适用 CI。`EV-20261204-001`、`EV-20261204-002` 覆盖 HA 绑定 USB 宿主安全弹出、页面提示及实际拔除。此前 Manager/Broker 本地一键证据为 `EV-20261203-037`、`EV-20261203-073`、`EV-20261203-074`。 [三组件与 USB](../test-evidence/t1-ota-v1.4-s1/20261203-S1-06-three-component-and-usb-review.md) · [本地一键](../test-evidence/t1-ota-v1.4-s1/20261203-S1-06-one-click-entry.md)
- `EV-20261204-004` 是备用 T1 只读基线和真实 HTTPS 小文件验证，`EV-20261204-008` 是正式 Mac 签包。`EV-20261204-009` 验证已发布签名且改动签名被拒绝，`EV-20261204-012` 验证宿主原定时器自动下载验签并产生 `UPGRADE`，`EV-20261204-013` 验证 HA 一次升级到 `COMMITTED_HEALTHY`。本次终态依据宿主回执，页面结果文案未单独提供。 [签包证据](../test-evidence/t1-ota-v1.4-s1/20261204-S1-06-manager-mac-signing-preparation.md) · [真实渠道与终态](../test-evidence/t1-ota-v1.4-s1/20261204-S1-06-manager-https-channel-verification.md) · [证据台账](../test-evidence/index.jsonl)
- S1-06 终态快照为 Manager `fresh-051ee767a901`、HA `2026.10.4-5881590f`、Broker `2.1.2-3184566d`，OTA 空闲。已接受组合 `0.0.6` 的 release ID 为 `9368976c0ff9692e63859f365d2bde3782c29700e03f1b295bbda6b6aff2e29d`，运行绑定 SHA-256 为 `c02ebafb652a7d8ba57810bfd545dcffcd96bf64d2a4380da7e7ac53d7d0aaf7`。事务 `9c8417fb5a4f130becc78db3bb283265a05dc10db374b6c57feb2f27edc700bb` 已提交，安装授权已消费且禁重放。 [宿主回执与实测镜像 ID](../test-evidence/t1-ota-v1.4-s1/20261204-S1-06-manager-https-channel-verification.md#ha-一键升级及终态)
- 备用 T1 实装的是 `0a70f10298f5ed333744d45dabfc0615bba74db7` 的 R2 恢复 PYZ，SHA-256 `5be82d4e9868fbcfc7ef63c991c06152c43ae6e227b4ce9dc036d25f3e756c28`。宿主原信任和原 Manager 批准备份在 OTA 状态根的 `s1-06-manager-https-seq5-predecessor/`。测试信任登记的最低索引序号为 `5`。序号 `5` 发布的有效期至 **2026-12-05 10:52:34（新加坡时间）**，仅供还原 S1-06 证据。后续实机候选须现场重核高水位、信任、已接受组合、恢复入口和授权。 [测试渠道与信任登记](../test-evidence/t1-ota-v1.4-s1/20261204-S1-06-manager-https-channel-verification.md)

## 3. 精确候选与 CI 入口

以下已有工件均来自 `051ee767a901b52131386470ed8d5fa96a82d2f7`。S1-07 以主计划要求的配置、工件和适用检查为准，逐项判定是否可以复用。

| 入口 | 已有绑定 |
| --- | --- |
| [原生 ARM64 构建和回下载](https://github.com/chrenguo-stack/HomeAssistant_Anti/actions/runs/47130926214) | `exact-three-image`、`verify-uploaded-artifact` 成功。[Manager ZIP 15733014507](https://github.com/chrenguo-stack/HomeAssistant_Anti/actions/runs/47130926214/artifacts/15733014507) SHA-256 `5929b89197feb402961d092ddaa15b57fb8dedb65171be4715a0716a71d49a15`，TAR SHA-256 `a1f74c7c21bec398fa63493182d61321f1548381d803fc7d3884a641fd7e24d8`。[三镜像 ZIP 15737700183](https://github.com/chrenguo-stack/HomeAssistant_Anti/actions/runs/47130926214/artifacts/15737700183) SHA-256 `91dfa9ad12966babf06bab01b16aa5215961cb858d20ce35dd2bc0ea24cd63ba`。 |
| [精确恢复包 15734243362](https://github.com/chrenguo-stack/HomeAssistant_Anti/actions/runs/47130926045/artifacts/15734243362) | `source`、`exact-binding` 成功。ZIP SHA-256 `eb45cabfb0befe4a3e8a8302f378523e16290d856ec2d1dc59e49e6dd802f4dd`，manifest `bbf8a3b85b4866147acf5584a7a5bb53c628e2054db6bb4d4d3f8c8d73f1d711`，PYZ `289ad52f0466f22214cb7464a5b721782ee99e51bf2a4def62c8e62f8f1a2aba`。备用机实装 R2 见上节。 |
| 历史快照中仍运行的两项 CI | 本轮查询已见 [Fresh bootstrap](https://github.com/chrenguo-stack/HomeAssistant_Anti/actions/runs/47130926112) 的 `deployable-payload` 成功，[M2 node auth board lab](https://github.com/chrenguo-stack/HomeAssistant_Anti/actions/runs/47130925929) 的 `scope`、`validate`、`esp32-c6-board-targets` 成功。证据级别为 GitHub 作业结果。 |

云工作区此前能读工件元数据，直取 Manager 原始 ZIP 时遇到代理拒绝 GitHub 存储重定向。S1-06 已由操作员在 Mac 复算原始 ZIP、清单与 TAR。新会话按当前环境核对下载路径，必要时从有权限的一侧取得并校验原件。 [签包与工件校验证据](../test-evidence/t1-ota-v1.4-s1/20261204-S1-06-manager-mac-signing-preparation.md)

## 4. S1-07 开工顺序和退出判据

1. **先做只读重新绑定。** 读取本交接、主计划 v1.44、Current State、State Index，以及实施分支和当前 main 的适用仓库规则。刷新远端 main、PR #12、实施分支、head/tree、适用 CI 与工件状态。若源码或输入漂移，确定受影响证据和最小补查范围。核对 S1-06 收口后，按计划将会话执行坐标推进到 S1-07。
2. **交付一份精确候选与证据表。** 首轮绑定源码、构建配置、工具链、PYZ、ARM64 镜像、systemd 单元、发布清单、工件摘要、CI run/job、支持的前代及迁移范围。完成独立源码复核、安全扫描和包入口检查。现有证据在完整绑定成立时复用，随后补齐受影响项。
3. **完成隔离回归。** 覆盖三组件各自升级、回滚、中断与数据保护，离线 INSTALL 的本地重核，Broker PREPARE 拒绝与已接受 INSTALL 后失败，探针非干扰，旧版恢复后跨进程持续补验，以及兼容性。单列 `COMMITTED` 事务不可回滚和「A 成功后 B 失败只回滚 B，保留 A 的版本和新数据」。
4. **归档并按主计划验收。** 适用 CI、测试和构建的真实结果、已知故障护栏、未执行或跳过项及发布阻断逐项留证。同一批 CI 未出终态时按 S1-07 规定最多检查三次。S1-07 判据满足后交给 S1-08。

当前请求覆盖新会话的 S1-07 源码复核、隔离测试、精确构建、适用 CI 和归档。首步无需操作员动手。实机访问或写入、USB、板卡、生产发布和合并均以各自后续授权为准。需要新增实机证据时先核实目标及恢复依据，并明确授权范围。S1-06 已消费的一次安装留作历史证据。

## 5. 新会话启动语

> 按本交接继续 N3-W T1 OTA V1.4.1。S1-06 已在备用 T1 收口。请先读主计划 v1.44、归档状态和适用仓库规则，只读核对 main、PR #12 head/tree、适用 CI 和精确工件，再进入 S1-07「精确候选与实验室回归」。先交付候选与证据绑定表，随后沿主计划完成独立复核、精确构建和隔离回归。S1-07 通过后归档并交接 S1-08。实机与发布按各自授权推进。

```text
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
