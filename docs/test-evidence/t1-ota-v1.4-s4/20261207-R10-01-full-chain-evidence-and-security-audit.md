# R10-01 · 全链证据、源码安全与合并前债务审查报告

2026-12-07（新加坡时间）。对 **T1 Core Stack OTA V1.4.1** 全链证据（S1 → S2 → S3）、当前开发分支源码与安全边界、`chrenguo-stack/HomeAssistant_Anti` 与正式主仓 `chrenguo-stack/HomeAssistant` 的差异及 CI/工件债务执行独立只读审计。本任务**未改动**任何产品源码、CI、生产权威清单或正式主仓（`R10_02_MERGE_AUTHORIZED=false`）。

- **审查对象提交**：`cb0344c6b838195d69cf9b790fc8b4ae70ccf546`（树 `847d288a71031256e1d93e4b9411ea951c9c3814`，分支 `feature/n3w-t1-ota-r9-01-20261205`）
- **开发仓 `origin/main`**：`92e90cb`（共同祖先 `36f9f34`，仅落后 1 个文档提交 `92e90cb`，`git merge-tree` 验证**零冲突**）
- **正式主仓 `chrenguo-stack/HomeAssistant` `main`（只读核对）**：`bf78ed80ac9586c702c045d953205c1a7082f627`（为 `HomeAssistant_Anti/main` 直接祖先，落后 PR #2/#3/#4/#5/#15 及本轮 OTA 分支）

## 1. 全链证据与安全审查结论（PASS 项）

| 审查维度 | 结果 | 精确核对事实 |
| --- | --- | --- |
| 证据台账完整性 | **PASS** | `docs/test-evidence/index.jsonl` 共 337 条记录，`tools/validate_test_evidence.py` 返回 `0` 错；S1（198 条）、S2（49 条）、S3（87 条）所有 `detail_doc` 存在且无断链。 |
| 实机授权生命周期 | **PASS** | S1/S2/S3 所有 `t1_live_mutation` 授权均已收敛为 `consumed` 且 `replay_permitted=false`（含 `R9-05-SPARE-BOOTSTRAP-LOCK-REPAIR-REPLACE`、`R9-05-SPARE-MANAGER-SEQ6-NORMAL-ONE-CLICK`）；3 条历史 `granted` 记录均为离线签包/只读回执/已由后续 `consumed` 覆盖的中间记录且 `replay_permitted=false`。 |
| 生产权威清单保护 | **PASS** | `infra/n3w-t1/production/t1-core-stack-current.json` 在 `HEAD`、`HomeAssistant_Anti/main` 与 `chrenguo-stack/HomeAssistant/main` 三处 blob 逐字节一致（`07ceb3b352f21d925127caa71304cc3b29827fdb`，4,504 B），未发生任何变更。 |
| 公仓安全扫描与敏感文件 | **PASS** | `tools/check_public_repository_safety.py` 返回 `passed`；全 449 文件 diff 中无 `.key`/`.pem`/`.tar`/`.zip`/`.pyz`/`.bak` 等二进制或凭据文件；核心产品目录无私网 IP 或密钥泄漏。 |
| `host/greenhouse-manager` 代码质量与回归 | **PASS** | `ruff check .` 0 错；全量回归 **1587 passed, 2 skipped, 0 failed**；`runtime/` 对 `ops/` 与 `bootstrap/` 零反向依赖（符合 `module-lifecycle-rules.md`）。 |
| 产品 OTA 工具与门禁全量回归 | **PASS（1 项 CI 环境注入）** | `tests/tools/test_n3w_t1_core_updater*.py`、`test_n3w_t1_core_stack*.py`、`test_n3w_t1_portable_image_identity.py`、`test_n3w_t1_r9_*.py`、`tools/tests/test_*.py` 共 **955 passed, 2 skipped**；仅 `test_u1_v2_exact_package_against_frozen_pre_u1_reference` 因本地未注入 `U1_MANAGER_PACKAGE_DIR` 未执行（预期 CI 注入项），0 项代码退化。 |
| 确定性双构建字节核对 | **PASS** | 在 `cb0344c` 上两次独立构建均逐字节一致：固定启动器 `ha-recovery.pyz` 为 `5d021fdcde835d8e24cff667c3cf9a25245f81c3c60d62f4f87c36430f4fdf47`（63,893 B，与备用 T1 实装逐字节相同）；完整恢复执行器 `ha-recovery.pyz`（含 `c4d1ba1` `/5` 协议修复）为 `fc40fd3a10e219789c1e0c5bfb6396d7f4c60f80f95b9794ae62f80b5c66f151`（978,281 B），确认不含备用机专用迁移脚本 `n3w_t1_core_updater_migration.py`。 |
| 新增 systemd 与 HA 监控组件 | **PASS** | 新增 systemd 单元均启用 `python3 -I`、`NoNewPrivileges=yes`、`PrivateMounts=yes`、`SocketMode=0660`、`SocketGroup=999` 与三项 `ExecCondition` 守卫；`n3w_ota_monitoring` 仅监听明确 schema 并原子写入 `/dev/shm/n3w-ota-monitoring.json`。 |
| 分支谱系收敛 | **PASS** | `S1` 收口头 `a8fb3516` 与 `S2` 收口头 `80e45af2` 均为当前 `HEAD` 祖先，历史仅含 1 个显式阶段合并提交（`73f0f18`）。 |

## 2. 合并至正式主仓前必须处理的 5 项阻断 / 债务清单

| 编号 | 类别 | 具体发现与证据 | R10-02 前建议处置 |
| --- | --- | --- | --- |
| **B1** | **CI 过期工件阻断（高）** | 只读查询正式主仓 API 证实：`.github/workflows/n3w-t1-core-updater-manager-a-to-b-ci.yml` 引用的历史工件 `13319777217` 返回 **HTTP 404**（另一工件 `14818431290` 将于 `2026-12-23T12:25:27Z` 过期）；`.github/workflows/n3w-t1-core-updater-homeassistant-target-binding-ci.yml` 引用的 `13391983948` 返回 **HTTP 404**。两条 workflow 均绑定 `pull_request`，直接提 PR 必红灯。 | 在 `R10-02` 合并前收敛这两条历史工件绑定 workflow（改为不依赖已过期历史 artifact ID 的自包含/当前构建校验，或将其历史绑定作业降级为显式手动触发）。 |
| **B2** | **CI 策略测试计数漂移（中）** | `tools/n3w_ci_policy_check.py` 本身返回 `CI_POLICY_ALIGNMENT=PASS`（0 errors，`workflow_count=87`），但 `tests/tools/test_n3w_ci_policy_check.py:18` 仍硬编码 `85`，导致该单测失败。 | 在 `R10-02` 确定最终合并进正式主仓的 workflow 集合后，同步更新 `N3W_CI_POLICY_MANIFEST_V1.json` 与 `test_n3w_ci_policy_check.py` 断言。 |
| **B3** | **正式合并范围剥离备用机专用代码（高）** | 全差异 449 文件中混有非通用备用机资产：① `experiments/n3w_t1_updater/`（19 文件）；② `tools/execution_packages/n3w/`（50 文件，硬编码 `HomeAssistant_Anti`、备用机指纹和历史提交，如 `test_n3w_t1_broker_ota_bota08_batch1.py` 依赖 `git show 626f6c80:...`）；③ `tools/n3w_t1_core_updater_migration.py`（硬编码 `SPARE_FINGERPRINT` 与 `FROZEN_ARTIFACT=15860198124`，未打入 `ha-recovery.pyz`）；④ 3 条分支专用审查 workflow（`n3w-t1-updater-migration-ci.yml`、`n3w-t1-updater-exact-candidate-ci.yml`、`n3w-t1-ota-r8-spare-preflight-ci.yml`）。另有独立状态页原型（`t1_ota_status_page.py`、`n3w_t1_ota_status_package.py`、`n3w-t1-ota-status.service`），默认未启用，需确认保留为 opt-in 还是移出。 | 正式主仓 PR 采用**洁净产品范围切片**，只合并通用产品源码、systemd 单元、`n3w_ota_monitoring`、核心回归测试、必要 CI 与核心设计/证据索引；备用机实验脚本与历史执行包留在 `HomeAssistant_Anti` 归档。 |
| **B4** | **实机复核与遗留 Open 项（中）** | ① `KF-175`（OPEN）：`c4d1ba1` 单笔事务 HA 状态隔离与 `/5` 协议仅完成源码与 1712 项回归及 Jinja2 沙箱验证，尚未随新 ARM64 镜像在备用 T1 实机确认；② 新底座（`0.2.0` + 修复版固定启动器）真机断电/强制故障回滚/重复点击按用户 S3 方案 A 保持“新底座未实机复跑”边界；③ `HomeAssistant_Anti` 存在 9 个历史未关 PR（含 PR #12），`HomeAssistant` 存在 10 个历史 R4/R8/BOTA Draft PR（#815–#824）。 | 明确由用户拍板：在 `R10-02` 合并正式主仓后统一由正式仓库 Actions 构建含 `c4d1ba1` 的新 ARM64 候选镜像并在备用 T1 实机验证 `KF-175`（再进 `R10-04` 发布包准备），并关闭/标注过时 Draft PR。 |
| **B5** | **正式主仓写权限与操作入口（高）** | 当前云端工作区仅挂载 `chrenguo-stack/HomeAssistant_Anti`，未挂载 `chrenguo-stack/HomeAssistant`（仅公开只读，且 `R10-02` 合并正式主仓须独立授权）。另在 `HomeAssistant_Anti` 合并进 `main` 时需带入 `92e90cb` 并确认 `HomeAssistant_Anti` 相对 `HomeAssistant` 多出的证据门禁提交（PR #2/#3/#4/#5/#15）是否一并同步到正式主仓。 | 先经用户拍板合并策略（先在 `HomeAssistant_Anti` 整理洁净整合分支并修齐 B1/B2/B3；进入正式主仓 `R10-02` 前另行授权并挂载目标仓库或由用户在 Mac 侧发起 PR）。 |

## 3. 洁净产品合并清单建议（供 R10-02 拍板）

1. **建议纳入正式主仓 PR 的核心集合**
   - `host/greenhouse-manager/`（14 文件，含 `c4d1ba1` 单笔事务状态隔离修复；`ruff` 与 1587 单测全绿）
   - `tools/` 下 19 个新入包模块 + 已更新核心 OTA 模块 + `tools/n3w_t1_device_provisioning_host.py`（不含 `tools/execution_packages/` 与 `tools/n3w_t1_core_updater_migration.py`）
   - `infra/n3w-t1/systemd/`、`infra/n3w-t1/homeassistant/custom_components/n3w_ota_monitoring/`、`infra/n3w-t1/updater-releases/README.md`（不改动 `infra/n3w-t1/production/`）
   - 对应的核心产品回归测试（`tests/tools/test_n3w_t1_core_updater*.py`、`test_n3w_t1_core_stack*.py`、`test_n3w_t1_portable_image_identity.py`、`test_n3w_t1_device_provisioning_host.py`、`test_n3w_t1_ota_v1_3_dynamic_usb_capacity.py`）与修好 B1/B2 后的正式 CI workflow
   - 证据台账与防遗漏门禁工具（`docs/test-evidence/`、`tools/record_test_evidence.py`、`tools/validate_test_evidence.py`、`tools/check_pr_test_evidence_gate.py`、`tools/check_public_repository_safety.py` 及相关单测）与权威架构/状态文档
2. **建议保留在 `HomeAssistant_Anti` 归档、不合入正式主仓的集合**
   - `experiments/n3w_t1_updater/`（19 文件）
   - `tools/execution_packages/n3w/`（50 文件）及其对应的历史执行包单测
   - `tools/n3w_t1_core_updater_migration.py`（含备用机固定指纹）
   - 3 条历史分支专用审查 workflow（`n3w-t1-updater-migration-ci.yml`、`n3w-t1-updater-exact-candidate-ci.yml`、`n3w-t1-ota-r8-spare-preflight-ci.yml`）
   - 独立状态页原型（`t1_ota_status_page.py`、`n3w_t1_ota_status_package.py`、`n3w-t1-ota-status.service`）：**待用户拍板**保留为 opt-in 或一并留在开发仓。

## 4. 停止边界

`R10-01` 只读审查已闭环，未修改产品源码、未触碰正式主仓 `chrenguo-stack/HomeAssistant`、未改动生产权威清单。等待用户确认 B1～B5 的处置方案并授权启动 `R10-02`（或先在 `HomeAssistant_Anti` 准备洁净合并分支并修复 B1/B2/B3）。

`TEST_EVIDENCE_IDS=EV-20261207-007`
