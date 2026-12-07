# R10-04 · 正式发布包与生产权威清单准备报告

2026-12-07（新加坡时间）。基于已合并的正式主仓 `chrenguo-stack/HomeAssistant` `main`（`2574a367174126c79046ae30d078fdb2a92c6fea`）、全量 18/18 `main` CI 绿灯工件及备用 T1 `KF-175` 实机闭环结果（`EV-20261207-010`），完成 **V1.4.1 发布包清单与生产上线前准备工作**。

> **安全边界**：本任务**严格未修改**生产权威清单 `infra/n3w-t1/production/t1-core-stack-current.json`（blob `07ceb3b352f21d925127caa71304cc3b29827fdb`），未生成生产私钥，未触碰生产 T1，未向任何生产发布渠道上传文件（`PRODUCTION_ROLLOUT_AUTHORIZED=false`）。

## 1. 现行生产权威基线 vs 正式主仓 `main` 发布候选对照

| 维度 | 现行生产权威（未变动） | 正式主仓 `main`（`2574a367`）V1.4.1 发布候选 |
| --- | --- | --- |
| 权威文件 / 源提交 | `infra/n3w-t1/production/t1-core-stack-current.json`（`5b32e1ae8210`） | `chrenguo-stack/HomeAssistant` `main` `2574a367174126c79046ae30d078fdb2a92c6fea`（树 `a5558a7f`） |
| Manager 镜像 | `local/greenhouse-manager:fresh-5b32e1ae8210` | `local/greenhouse-manager:fresh-2574a3671741`（工件 `16026690159`，TAR `7be5111d...`，63,017,984 B） |
| Home Assistant 镜像 | `local/n3w-homeassistant:2026.10.0-0c73235a` | 保持既有单组件发布策略（按需经独立批准单组件升级） |
| Broker 镜像 | `local/n3w-mosquitto:2.1.2-3184566d` | 保持既有单组件发布策略（按需经独立批准单组件升级） |
| 宿主 Updater 底座 | 旧基线（未部署 V1.4.1 独立槽位与签名信任） | 固定启动器 `5d021fdcde...`（63,893 B，含 `KF-173` 锁修复） + 槽位执行器 `fc40fd3a...`（978,281 B，含 `/5` 协议），恢复包 `16024420424` |
| 状态与 UX | 无 V1.4.1 统一状态与单笔事务隔离 | `KF-175` 已在备用 T1 实机闭环（页面仅显示当前单笔组件结果，零 HA/Broker/USB 混杂） |

完整机器可读发布准备清单：[r10-04-release-package-readiness.json](artifacts/r10-04-release-package-readiness.json)

## 2. 四项正式主仓发布工件与转存提醒

| 工件 | Artifact ID | 大小 | SHA-256 摘要 | Actions 到期（UTC） |
| --- | --- | --- | --- | --- |
| 原生 ARM64 三镜像完整包 | `16026457151` | 2.54 GB | `sha256:6ebeaed9...` | `2027-01-06T03:23:01Z` |
| Manager 单组件 OTA 候选包（备用 T1 已实机验证） | `16026690159` | 62.7 MB | `sha256:7aefb075...` | `2027-01-06T03:20:34Z` |
| 全新出厂部署可交付载荷 | `16025617038` | 2.54 GB | `sha256:883b5a14...` | `2027-01-06T03:15:23Z` |
| 宿主恢复安装包（同树 `a5558a7f`） | `16024420424` | 201 KB | `sha256:056c5aba...` | `2027-01-06T02:34:47Z` |

> **防过期提醒**：上述 GitHub Actions 工件保留 30 天（`2027-01-06` 过期）。正式发布前或跨月保存前，请下载到本地受控归档盘或转为正式 Release 资产并核对上述 SHA-256。

## 3. 两类目标设备交付路线与生产权威刷新规则

### 路线 A：全新出厂 / 首次初始化 T1
直接使用 `main`（`2574a367`）产出的 `16025617038`（可交付载荷）+ `16026457151`（三镜像包）完成全新安装，天然包含 Manager `fresh-2574a3671741` 与 V1.4.1 恢复底座。

### 路线 B：现有生产 T1 受控迁入 V1.4.1（须按顺序逐项独立授权）
1. **生产密钥与通道隔离**：在离线签名机按 [N3W_T1_OTA_HOST_SIGNER_ENROLLMENT.md](../../development/N3W_T1_OTA_HOST_SIGNER_ENROLLMENT.md) 生成**独立生产业务 Ed25519 私钥**与**独立生产 Updater Ed25519 私钥**（严禁复用测试密钥 `4cfe5eeb...` 或测试目录 `/host/s1-06-test/`），启用独立生产 HTTPS 静态路径。
2. **生产 T1 严格只读预检**：独立授权采样生产 T1 当前运行镜像、Compose 模板、磁盘与空闲状态，核对与 `t1-core-stack-current.json` 一致。
3. **首次受控安装 V1.4.1 槽位底座与生产信任**：独立授权在生产 T1 备份旧入口并安装固定启动器（`5d021fdcde...`）、槽位执行器（`fc40fd3a...`）、systemd 单元及生产 `trust.json` / `accepted-release.json`。
4. **单组件受控升级 & 事后刷新生产权威清单**：先单组件升级 Manager（`5b32e1ae8210 → 2574a3671741`），**仅在生产 T1 实机 `COMMITTED_HEALTHY` 验收通过并归档后**，才另行提交 PR 更新 `infra/n3w-t1/production/t1-core-stack-current.json` 指向生产新权威。

## 4. 显式记录的发布边界（带入 `R10-05` 最终收口）

1. **新底座未实机重跑项**：新底座（Updater `0.2.0` + 修复版固定启动器）上的真实断电、强制故障回滚与重复点击由隔离 Linux 真实 systemd 255、隔离 HA 与旧底座历史真机覆盖，未在新底座真机重跑；若正式生产上线前要求补跑，可在备用 T1 另行授权补验。
2. **独立状态页**：保留为默认关闭的 opt-in 原型（`n3w-t1-ota-status.service` 未默认启用）。
3. **仓库收尾项**：待用户在 `R10-05` 确认是否同步本轮文档证据回正式主仓 `main`、同步 `HomeAssistant_Anti/main` 及关闭正式主仓历史旧 Draft PR `#815`–`#824`。

`TEST_EVIDENCE_IDS=EV-20261207-009,EV-20261207-010,EV-20261207-011`
