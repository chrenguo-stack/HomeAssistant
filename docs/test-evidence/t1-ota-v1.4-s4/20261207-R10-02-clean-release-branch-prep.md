# R10-02 · 洁净发布合并分支整理、CI 债务修复与正式主仓 PR 准备

2026-12-07（新加坡时间）。按用户对 `R10-01` 审查清单的三项拍板，在 `chrenguo-stack/HomeAssistant_Anti` 新建洁净发布分支 `release/n3w-t1-ota-v1-4-1-r10-02-20261207`，保留完整历史归档分支 `feature/n3w-t1-ota-r9-01-20261205` 不动；本步**未触碰**正式主仓 `chrenguo-stack/HomeAssistant` 或生产权威清单（正式主仓推送与开 PR 由用户在本地 Mac 复核后执行）。

- **洁净代码整理提交**：`a5325a231118c929e376eae1bb6b02e8003027a0`（树 `e148df3697600ce576cbbbe877d63c5bf55aa652`）
- **合并基线**：已无冲突合入 `HomeAssistant_Anti/main`（`92e90cb`），共同承载正式主仓 `chrenguo-stack/HomeAssistant/main`（`bf78ed80`）之后的证据门禁基建与 V1.4.1 S1/S2/S3 产品 OTA 实现。
- **生产权威清单**：`infra/n3w-t1/production/t1-core-stack-current.json` 保持 blob `07ceb3b352f21d925127caa71304cc3b29827fdb`，零改动。

## 1. 洁净切片与 CI 债务修复清单

| 项目 | 处理结果 | 说明 |
| --- | --- | --- |
| 剥离备用机专属资产（124 文件） | **DONE** | 移除 `experiments/n3w_t1_updater/`（19 文件）、`tools/n3w_t1_core_updater_migration.py`（硬编码备用机指纹）、50 个新增历史 R8/BOTA 执行包、51 个备用机专属单测及 3 条分支专用旧 workflow（`n3w-t1-updater-exact-candidate-ci.yml`、`n3w-t1-updater-migration-ci.yml`、`n3w-t1-ota-r8-spare-preflight-ci.yml`）；原件均完整保留在 `feature/n3w-t1-ota-r9-01-20261205`。 |
| 保留独立状态页原型 | **DONE（opt-in）** | 按用户确认保留 `host/greenhouse-manager/src/greenhouse_manager/runtime/t1_ota_status_page.py`、`tools/n3w_t1_ota_status_package.py` 与 `infra/n3w-t1/systemd/n3w-t1-ota-status.service`（默认不启用）。 |
| 修复 2 条 404 过期工件 PR CI | **DONE** | `n3w-t1-core-updater-homeassistant-target-binding-ci.yml` 与 `n3w-t1-core-updater-manager-a-to-b-ci.yml` 的 `source` 作业保持在每次 `pull_request` 全量运行（且后者扩展纳入 S2/S3 产品测试 `bootstrap`/`self_update`/`ha_ipc`/`broker_compatibility`）；历史过期上游工件作业（`13391983948` / `13319777217` / `14818431290`）改为仅在 `workflow_dispatch` 显式勾选 `verify_historical_artifact(s)=true` 时运行，默认不阻断 PR。 |
| 校准 CI 策略清单与单测计数 | **DONE** | `docs/development/N3W_CI_POLICY_MANIFEST_V1.json` 与 `tests/tools/test_n3w_ci_policy_check.py` 同步回到 `84` 个 workflow（与 `HomeAssistant` / `HomeAssistant_Anti` `main` 一致）。 |

## 2. 本洁净分支全量验证结果（全部 PASS）

| 检查项 | 结果 | 精确数据 |
| --- | --- | --- |
| Manager A-to-B CI `source` 作业等价实跑 | **PASS** | `py_compile`（27 模块）+ **711 passed, 0 failed, 0 skipped** + 禁用模式检查通过 |
| HA Target Binding CI `source` 作业等价实跑 | **PASS** | 20 个测试文件含干净工作树复跑共 **433 passed, 1 skipped, 0 failed**；`ha-recovery.pyz` 构建 + `systemd-analyze verify` **PASS** |
| `host/greenhouse-manager` CI 等价实跑 | **PASS** | `ruff check .` 0 错 + **1587 passed, 2 skipped, 0 failed** |
| CI 策略、YAML、快门与安全门禁 | **PASS** | `YAML_PARSE=PASS`、`CI_POLICY_ALIGNMENT=PASS`（84 workflows, 0 errors）、41 项策略/契约/证据/安全单测全通过 |
| 代码与 CI 洁净度扫描 | **PASS** | `host/`、`tools/`、`infra/`、`tests/`、`.github/` 中零残留 `experiments/n3w_t1_updater`、`n3w_t1_core_updater_migration`、`HomeAssistant_Anti`、`LmyuK0O6XX0IGPpTtBdaa` |
| 权威清单、台账与公仓安全扫描 | **PASS** | `n3w_t1_core_stack_current_authority_check.py` PASS、`validate_test_evidence.py` PASS、`check_public_repository_safety.py` PASS |

## 3. 正式主仓 PR 待办边界（随 PR 显式声明，进入 R10-03/04）

- `KF-175`（`c4d1ba1` 单笔事务 HA 状态隔离与 `/5` `latest_component` 协议）已随本分支纳入，待正式主仓合并并在 `R10-03` 产出新 ARM64 镜像后于备用 T1 实机复核页面显示。
- 新底座（Updater `0.2.0` + 修复版固定启动器）的真机断电/强制故障回滚/重复点击按用户 S3 方案 A 保持“新底座未实机复跑”明确边界，供 `R10-04`/`R10-05` 生产放行前评审。
- 本 PR 不改动 `infra/n3w-t1/production/t1-core-stack-current.json`，不构成生产发布或生产 T1 变更授权。

`TEST_EVIDENCE_IDS=EV-20261207-006,EV-20261207-007,EV-20261207-008`
