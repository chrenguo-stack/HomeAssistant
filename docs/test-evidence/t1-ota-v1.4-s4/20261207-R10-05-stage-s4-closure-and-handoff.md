# R10-05 · Stage S4 最终闭环与交接报告（V1.4.1 发布准备完成）

2026-12-07（新加坡时间）。本报告完成 **T1 Core Stack OTA V1.4.1 Stage S4（`R10-01`–`R10-05`）** 最终收口归档，正式宣告 V1.4.1 单组件 OTA、签名 Updater 独立槽位与全链路发布准备阶段闭环完成。

> **核心安全边界（严格维持）**：
> - 现行生产权威清单 `infra/n3w-t1/production/t1-core-stack-current.json`（blob `07ceb3b352f21d925127caa71304cc3b29827fdb`）**全程零改动**；
> - 未生成生产私钥、未向任何生产发布通道上传文件、未触碰生产 T1；
> - `PRODUCTION_ROLLOUT_AUTHORIZED=false`；后续任何面向生产 T1 的动作必须另行获得用户独立授权并开启独立生产上线阶段。

---

## 1. Stage S4（`R10-01`–`R10-05`）全链闭环总账

| 子任务 | 结论 | 关键产出 / 验证锚点 | 证据 ID |
| --- | --- | --- | --- |
| `R10-01` | PASS | 全链 337 条台账零错、授权零可重放、公仓安全扫描、2542 项产品回归、确定性双构建通过；检出 5 项合并前债务清单 | `EV-20261207-007` |
| `R10-02` | PASS | 洁净分支 `release/n3w-t1-ota-v1-4-1-r10-02-20261207` 剥离 124 个备用机专属文件、保留独立状态页 opt-in、修复 2 条 404 PR CI 与 84 workflow 计数；本地等价全绿；正式主仓 PR #828（**44/44 全绿**）合并入 `main`（`2574a367174126c79046ae30d078fdb2a92c6fea`，树 `a5558a7f` 零漂移） | `EV-20261207-008` |
| `R10-03`（CI 与工件） | PASS | 正式主仓 `main`（`2574a367`）全部 **18 / 18** 条合并后工作流通过，绑定 4 项新 ARM64 正式工件（三镜像 `16026457151`、Manager 候选 `16026690159`、全新部署载荷 `16025617038`、同树恢复包 `16024420424`） | `EV-20261207-009` |
| `R10-03`（`KF-175` 实机） | PASS | 备用 T1 使用正式主仓 `main` 工件 `16026690159` 经真实 HA 页面一键完成 Manager `0.0.7 → 0.0.8`（`fresh-2574a3671741`）升级并提交健康（`R10_03_KF175_COMMITTED_HEALTHY`，同伴 HA/Broker 零漂移）；现场确认 HA「系统更新状态」仅显示当前 Manager 升级结果，`KF-175` 正式关闭为 `GUARDED` | `EV-20261207-010` |
| `R10-04` | PASS | 冻结机器可读发布准备清单 [r10-04-release-package-readiness.json](artifacts/r10-04-release-package-readiness.json) 与生产迁入 4 道独立门禁；生产权威零改动 | `EV-20261207-011` |
| `R10-05` | PASS | Stage S4 最终结项、全四阶段总账核验、两仓/历史 Draft PR 收尾清单与生产上线前置入口交接 | `EV-20261207-012` |

---

## 2. V1.4.1 四阶段总览与缺陷清零情况

| 阶段 | 范围 | 结项状态 | 结项证据 |
| --- | --- | --- | --- |
| Stage S1（`S1-01`–`S1-08`） | 单组件 OTA 协议、隔离实验室、真实 HTTPS 与 USB 验收 | `CLOSED_PASS_SCOPED_LAB` | `EV-20261204-043` |
| Stage S2（`UOTA-01`–`UOTA-07`） | 签名 Updater 独立槽位、启动器与备用 T1 首次迁入/签名试运行 | `CLOSED_PASS_SCOPED_LIVE_AND_ISOLATED` | `EV-20261205-037` |
| Stage S3（`R9-01`–`R9-06`） | 真实 HA 一键维护入口、统一状态回读与备用 T1 新底座联调 | `CLOSED_PASS_SCOPED_LIVE_AND_ISOLATED` | `EV-20261207-006` |
| Stage S4（`R10-01`–`R10-05`） | 洁净主仓合并（PR #828）、`main` CI 18/18、`KF-175` 实机闭环与发布准备 | `CLOSED_PASS_RELEASE_PREP_COMPLETE` | `EV-20261207-012` |

- **V1.4.1 新增已知故障项全部收口为 `GUARDED`**：`KF-173`（固定启动器锁争用修复并实机验证）、`KF-174`（只读状态脚本摘要字段误比对修复）、`KF-175`（单笔事务状态隔离修复并经主仓新镜像实机验证）。当前无未关闭的 V1.4.1 阻断项。
- **备用 T1 当前已接受基线**（`SHA256:LmyuK0O6XX0IGPpTtBdaa/WEQgd7Msr0Swv4hubkqQE`）：栈版本 `0.0.8`，Manager `local/greenhouse-manager:fresh-2574a3671741`，HA `2026.10.4-5881590f`，Broker `2.1.2-3184566d`，Updater `0.2.0`（`3f3d275d...`），固定启动器 `5d021fdcde...`，已消费实机授权不可重放。

---

## 3. 明确保留的已知边界与后续提醒

1. **新底座未实机重跑项**：新底座（Updater `0.2.0` + 修复版固定启动器 `5d021fdcde...`）上的实机断电、强制故障回滚与重复点击由隔离 Linux 真实 systemd 255、隔离 HA 与旧底座历史实机覆盖，未在新底座真机重跑；若正式生产上线前要求补跑，可在备用 T1 另行授权执行。
2. **独立状态页**：保留为默认关闭的 opt-in 原型（`n3w-t1-ota-status.service` 未默认启用）。
3. **主仓 CI 工件 30 天保留期**：正式主仓 `main`（`2574a367`）的 4 项 ARM64 工件（`16026457151`、`16026690159`、`16025617038`、`16024420424`）将于 **`2027-01-06`（UTC）** 自动过期，长期留存前请下载离线归档或转为 GitHub Release 资产并核对 [r10-04-release-package-readiness.json](artifacts/r10-04-release-package-readiness.json) 中的 SHA-256。

---

## 4. 两仓现状与可选收尾交接（由用户在本地 Mac 按需执行）

| 仓库 / 对象 | 当前状态 | 建议可选收尾动作 |
| --- | --- | --- |
| 正式主仓 `chrenguo-stack/HomeAssistant` `main` | `2574a367174126c79046ae30d078fdb2a92c6fea`（已含完整 V1.4.1 产品代码、CI 与文档至 `R10-02`） | 可选：将本分支新增的 `R10-03`–`R10-05` 仅文档与证据台账提交以轻量 docs PR 合入主仓 `main` |
| 开发镜像仓 `chrenguo-stack/HomeAssistant_Anti` | `release/n3w-t1-ota-v1-4-1-r10-02-20261207` 含完整 S4 归档；`feature/n3w-t1-ota-r9-01-20261205` 与 `exec/n3w-t1-r10-03-kf175-spare-live-20261207` 保留历史存档；`origin/main` 停在 `92e90cb` | 可选：待主仓同步完成后将 `HomeAssistant_Anti/main` 快进对齐主仓 `main` |
| 历史旧 Draft PR | 正式主仓 `#815`–`#824`（及更早历史草稿）、镜像仓 `#8`/`#9`/`#10`/`#12`/`#13`/`#14` 已被 PR #828 完整替代 | 可选：由用户按需关闭历史草稿 PR（保留分支历史可追溯） |

---

## 5. 下一阶段唯一合法入口（生产上线独立授权）

本阶段（Stage S4 / `R10-05`）到此正式闭环。后续若决定向生产 T1 推送 V1.4.1，必须以独立授权开启新阶段并严格遵循 [20261207-R10-04-release-package-and-authority-prep.md](20261207-R10-04-release-package-and-authority-prep.md) 第 3 节的 4 道顺序门禁：
1. 生成独立生产双 Ed25519 密钥并启用独立生产 HTTPS 通道（严禁复用测试密钥或测试通道）；
2. 生产 T1 严格只读预检；
3. 生产 T1 受控迁入 V1.4.1 槽位底座与生产信任；
4. 生产 T1 单组件 Manager 升级验收 `COMMITTED_HEALTHY` 后，再另行提交 PR 刷新 `infra/n3w-t1/production/t1-core-stack-current.json`。

`TEST_EVIDENCE_IDS=EV-20261207-007,EV-20261207-008,EV-20261207-009,EV-20261207-010,EV-20261207-011,EV-20261207-012`
