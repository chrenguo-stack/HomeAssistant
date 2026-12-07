# R10-03 · 正式主仓 PR #828 合并后 `main` CI 与工件核对报告

2026-12-07（新加坡时间）。已核对正式主仓 `chrenguo-stack/HomeAssistant` PR #828 的合并提交、合并后 `main` 全量 GitHub Actions（**18 / 18 SUCCESS**）及新产出的原生 ARM64 正式工件绑定。本步骤严格只读核对正式主仓，未改动生产权威清单 `infra/n3w-t1/production/t1-core-stack-current.json`（`PRODUCTION_ROLLOUT_AUTHORIZED=false`）。

## 1. PR #828 与正式主仓 `main` 精确绑定

| 项目 | 精确值 |
| --- | --- |
| 正式主仓与 PR | `chrenguo-stack/HomeAssistant` PR #828（状态 `MERGED`，合并时间 `2026-12-07T03:09:26Z`） |
| PR 检查汇总（合并前） | **44 SUCCESS / 6 SKIPPED / 0 FAILURE**（`mergeStateStatus: CLEAN`） |
| `main` 合并提交 SHA | `2574a367174126c79046ae30d078fdb2a92c6fea` |
| 合并双亲提交 | `bf78ed80ac9586c702c045d953205c1a7082f627`（旧 `main`） + `8c6815af9aca9413241b0ad1a55fcc34af5ce94c`（PR #828 头） |
| 合并后树哈希 | `a5558a7fefd4a384de69f879adc1086622ac9eb3`（与 `8c6815a^{tree}` **逐字节一致**，零合并漂移） |
| 生产权威清单 blob | `07ceb3b352f21d925127caa71304cc3b29827fdb`（4,504 B，零改动） |

## 2. 合并后 `main` 全量 CI 结果（18 / 18 SUCCESS）

- 全部 18 条 `main` 流水线均为 `success`：
  - `greenhouse-manager CI`（`47740414890`，含完整单测、`n3w-phase3-cross-language` 与 ESP32-C6 编译）
  - `N3W T1 fresh install exact ARM64 CI`（`47740414875`，attempt 2：`exact-three-image` `146373703979` + `verify-uploaded-artifact` `146375272679` 均 `success`；注：attempt 1 曾因 GitHub 同 job 上传后即时回下载索引延迟报 `No artifacts found for ID: 16025392777`，经用户重跑失败作业一次通过）
  - `N3W T1 fresh bootstrap deployable payload CI`（`47740414907`）
  - `N3W T1 HA bootstrap isolated CI`（`47740414915`）
  - `Public repository safety CI`（`47740414910`）
  - `N3W CI fast source and exact closure contract`（`47740414916`）
  - `M2 Dynamic Security CI`（`47740414929`）、`M0 vertical slice CI`（`47740414906`）、`N3W Broker ingress guard CI`（`47740414901`）、`N3W T1 deployment gate CI`（`47740414918`）、`N3W T1 explicit provisioning source CI`（`47740414925`）、`N3W T1 first-pairing onboarding CI`（`47740414939`）、`N3W T1 Clean Reference R2A activation CI`（`47740414883`）、`H3 N2 Stage2B3 Pairing Runtime CI`（`47740415013`）、`C-06 history replay host-only CI`（`47740414928`）、`C06-B1 history projection host-only CI`（`47740414884`）、`C-07 node retirement CI`（`47740414935`）、`Dependency Graph`（`47740422001`）

## 3. 正式主仓 `main`（`2574a367`）已核验新工件清单（均含 `c4d1ba1` 单笔状态隔离修复）

| 工件用途 | Run ID | Artifact ID | 名称 | 大小（B） | SHA-256 摘要 | 到期时间（UTC） |
| --- | --- | --- | --- | --- | --- | --- |
| 原生 ARM64 三镜像完整包 | `47740414875` (attempt 2) | `16026457151` | `n3w-t1-fresh-exact-arm64-2574a367174126c79046ae30d078fdb2a92c6fea` | `2,539,129,814` | `sha256:6ebeaed957c3e48df0e60973818aec5e50e223376e216eb947dca92a67ce8317` | `2027-01-06T03:23:01Z` |
| Manager 单组件 OTA 候选包（已通过回下载与 SHA256SUMS 校验） | `47740414875` (attempt 2) | `16026690159` | `n3w-t1-manager-ota-candidate-2574a367174126c79046ae30d078fdb2a92c6fea` | `62,739,450` | `sha256:7aefb0752c725ff94e2be5f61ae2875167375d78680891249fd623bcaefec9fe` | `2027-01-06T03:20:34Z` |
| 全新部署可交付载荷 | `47740414907` | `16025617038` | `n3w-t1-fresh-bootstrap-deployable-2574a367174126c79046ae30d078fdb2a92c6fea` | `2,537,769,167` | `sha256:883b5a14ed2b564cc28c6eb5d8fd06af71a54fd5c22d875b0edfa435b7193e80` | `2027-01-06T03:15:23Z` |
| 宿主恢复安装包（同树 `a5558a7f`，PR #828 产出） | `47736427530` | `16024420424` | `n3w-t1-ha-recovery-install-8c6815af9aca9413241b0ad1a55fcc34af5ce94c` | `200,958` | `sha256:056c5aba8a8fe40cf2d152c140d387944dad6b6c63f99884c500acdb699f7780` | `2027-01-06T02:34:47Z` |

*(注：Run `47740414875` attempt 1 遗留的 `16025392777` 未经第 12 步回下载复核，后续统一使用 attempt 2 已复核的 `16026690159` 与 `16026457151`。)*

## 4. 下游交接边界（`R10-04` 生产权威清单与发布包准备）

- `R10-03` 已闭环，停在 `R10-04` 启动前，等待用户拍板两项推进策略：
  1. **是否先用新 `main` 工件（`16026690159` + `16024420424`）在备用 T1 上做一次简短实机升级复核关闭 `KF-175`**（验证 HA「系统更新状态」单笔事务隔离不再混杂历史组件），还是直接进入 `R10-04` 整理发布清单与签名准备方案？
  2. **清理遗留旧 Draft PR**：正式主仓 `#815`–`#824` 与开发仓历史旧 PR 是否一并关闭/整理。

`TEST_EVIDENCE_IDS=EV-20261207-008,EV-20261207-009`
