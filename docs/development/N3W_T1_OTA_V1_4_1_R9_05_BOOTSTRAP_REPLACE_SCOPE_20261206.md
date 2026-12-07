# R9-05 · 备用 T1 固定启动器与绑定清单受控更换审批范围

状态为**已执行、现场复核通过并消费授权**（2026-12-06T23:56:05Z / 2026-12-07 07:56:05 新加坡时间）。授权编号为 `R9-05-SPARE-BOOTSTRAP-LOCK-REPAIR-REPLACE`（不可重放）。该授权仅覆盖同一台备用 T1 上受控更换修复版固定启动器与配套绑定清单，并完成备份、读回、持锁/解锁恢复保护及自更新绑定复核；现场回执已归档，R9-05 恢复就绪。 [现场回执](../test-evidence/t1-ota-v1.4-s3/artifacts/r9-03-signing/r9-05-spare-bootstrap-replace-live.json) · [修复与验收记录](../test-evidence/t1-ota-v1.4-s3/20261206-R9-05-updater-guard-lock-repair.md) · [R9-05 首轮范围](N3W_T1_OTA_V1_4_1_R9_05_MANAGER_TRIAL_SCOPE_20261206.md)

## 绑定条件

| 项目 | 批准范围 |
| --- | --- |
| 设备 | R9-04 与 UOTA-06 身份匹配的同一台备用 T1（`SHA256:LmyuK0O6XX0IGPpTtBdaa/WEQgd7Msr0Swv4hubkqQE`） |
| 替换前基线 | 固定入口 `5be405c104cd1c72aaf21ab788666ceec77b10eca15fbe29d8776bb2e8b09e26`（`0644`），`updater-bootstrap.json` `65dd3db1ca66434ecf8fbfd9898841d9f758567a2799724d2455c935072e3bf5`（`0600`），源提交 `80e45af247bf260c2bd54e51acb7689a93d7bdeb` |
| 替换目标 | 固定入口 `5d021fdcde835d8e24cff667c3cf9a25245f81c3c60d62f4f87c36430f4fdf47`（`0644`），`updater-bootstrap.json` `a352a356d7afb8f227f2e210b6a93d0689d0da86c439b870c779e81875dd8179`（`0600`），修复源码 `d9780d30e128bb0cfbd7258f1c3147d450fc92f3` |
| 保持不变 | 已接纳 Updater `0.2.0` 槽位 `3f3d275d7e2839fe29d06ce4b69603d2a60339ad0768fce4357cb32d3db8fa05`、`n3w-t1-updater-recovery.{service,timer}` 单元字节与运行态、业务容器与已接纳组合 `0.0.6`、R9-05 批准与通道信任配置 |
| 备份与回退 | 写入前先在受保护目录 `/var/lib/n3w-t1-core-updater/bootstrap-repair-backup-r9-05/`（`0700`）保全并复核旧入口与旧清单（`0600`）；任一写后或恢复保护校验失败自动回退到旧绑定；另提供独立 `rollback` 模式显式恢复 |

## 现场核验要求

1. 更换前核对设备身份、已接纳 `0.2.0` 槽位、恢复服务/定时器字节与状态、Updater 及业务事务空闲，并先备份和复读验证旧文件。
2. 原子替换 `/opt/n3w-t1-core-updater/ha-recovery.pyz` 与 `/var/lib/n3w-t1-core-updater/updater-bootstrap.json`，通过已接纳槽位的 `_verify_bootstrap_enrollment` 复核。
3. 在持有真实业务目录锁期间验证 `require_manager_recovery_guard`、两项能力检查和三项启动保护检查全部通过，同时非保护命令（`--product-status`）仍被拒绝。
4. 释放锁后验证固定入口与 `0.2.0` 槽位在能力、状态和启动保护上结果一致，且业务容器、账本、恢复单元与 `boot_id` 未变化。
