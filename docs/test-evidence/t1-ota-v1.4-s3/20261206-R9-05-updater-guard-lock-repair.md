# R9-05 · Updater 固定入口恢复锁修复

2026-12-06（新加坡时间），用户确认独立进行源码修复与隔离验证。实机部署仍需独立授权。R9-05 在登记 Manager 序号 `6` 前停止，现场 Updater `0.2.0` 的固定入口在业务目录锁已由父进程占用时无法完成能力检查。原冻结工件在隔离环境复现了该冲突。 [原现场回执与复现](20261206-R9-05-spare-manager-normal-trial.md#当前阻塞updater-恢复检查与业务事务争用同一把锁)

## 修复范围

固定入口正常尝试获取现有目录锁。仅在锁已占用且命令属于现有的恢复能力或服务启动检查时，使用受保护的终态记录核对已接纳槽位。验证安装记录和 PYZ 摘要后复读记录确认一致，然后执行原检查。遇到 Updater 非终态、未完成的首次迁移、记录变化或槽位摘要不符时停止。其他命令继续走原有加锁和恢复流程。Manager 目标与回滚启动仍需匹配运行绑定并消费原有一次性启动许可。 [修复源码](https://github.com/chrenguo-stack/HomeAssistant_Anti/blob/d9780d30e128bb0cfbd7258f1c3147d450fc92f3/tools/n3w_t1_core_updater_bootstrap.py)

| 候选绑定 | 值 |
| --- | --- |
| 源码 | `d9780d30e128bb0cfbd7258f1c3147d450fc92f3` |
| 固定入口 PYZ SHA-256 | `5d021fdcde835d8e24cff667c3cf9a25245f81c3c60d62f4f87c36430f4fdf47` |
| 配套安装清单 SHA-256 | `a352a356d7afb8f227f2e210b6a93d0689d0da86c439b870c779e81875dd8179` |
| 核对过的 `0.2.0` 槽位 | `3f3d275d7e2839fe29d06ce4b69603d2a60339ad0768fce4357cb32d3db8fa05` |

候选只改变独立启动器包中的入口代码和配套清单。已与原工件核对恢复 service、timer 及启动器内维护事务模块的字节。现场更换必须同时维护 `updater-bootstrap.json` 中的包绑定，以便后续 Updater 自更新继续核对固定入口。

## 隔离验证

本地 224 项相关回归通过。独立 GitHub Linux Runner 的 266 项 Updater 和恢复契约回归通过。Runner 以精确源码重复构建固定入口，随后由真实 systemd 255 为临时服务执行 `ExecCondition`。夹具使用原 Manager 启动许可代码和模拟的容器镜像身份，临时服务以写入验收标记证明 `ExecStart` 是否获准执行。 [独立验证作业](https://github.com/chrenguo-stack/HomeAssistant_Anti/actions/runs/47662251158/job/146122202832) · [结果 JSON](artifacts/r9-03-signing/r9-05-updater-guard-lock-repair-systemd.json)

| 持有业务锁时的条件 | systemd 结果 |
| --- | --- |
| 原固定入口，Manager 目标许可有效 | 启动跳过，许可未消费 |
| 修复入口，目标镜像与许可相符 | 执行 `ExecStart`，一次性许可已消费 |
| 修复入口，回滚镜像与已发布的恢复结果相符 | 执行 `ExecStart`，一次性许可已消费 |
| 修复入口，缺少许可、镜像身份不符或 Updater 正在试运行 | 启动跳过 |

Runner 登记的 ZIP 工件为 `15992936516`，摘要为 `e1333c73533c0b425bebe0e1a20e29eca6b11e7aebd768eaf8f23f5641636de0`。Cloud 的归档回下载失败，已通过 Runner 正式作业记录核对入口 SHA-256，与本地从同一源码重建的候选一致。早期 CI 试跑修正了验收夹具的 Python 和 systemd 跳过态断言，最终作业验证同一修复源码。 [最终 Runner 工件](https://github.com/chrenguo-stack/HomeAssistant_Anti/actions/runs/47662251158/artifacts/15992936516)

## 备用 T1 受控更换与现场复核（已单独批准）

2026-12-07（新加坡时间），用户单独批准在同一台备用 T1 受控更换固定启动器及配套 `updater-bootstrap.json`，授权编号 `R9-05-SPARE-BOOTSTRAP-LOCK-REPAIR-REPLACE`。本步不触发 R9-05 Manager 登记或安装。 [单独审批范围](../../development/N3W_T1_OTA_V1_4_1_R9_05_BOOTSTRAP_REPLACE_SCOPE_20261206.md) · [固定更换入口](https://github.com/chrenguo-stack/HomeAssistant_Anti/blob/e74401fcfce71df91915f75ba38e89be9a99c78a/experiments/n3w_t1_updater/replace_spare_updater_bootstrap.py)

在原 Mac 的 `HomeAssistant_Anti` 仓库目录执行以下整段命令（`zsh`/`bash` 通用，输入同一台备用 T1 的 SSH 目标或别名）。脚本先在本地从固定提交重建并核对新入口与新清单摘要，再到备用机核对设备身份、旧入口、已接纳 `0.2.0` 槽位、恢复服务与事务空闲，先备份并验证旧文件，再原子替换并现场复核持锁/解锁恢复保护与自更新绑定；任一校验失败自动回退旧入口。

```bash
(
  set -euo pipefail
  pin='e74401fcfce71df91915f75ba38e89be9a99c78a'
  mode='apply'
  runner='experiments/n3w_t1_updater/run_spare_bootstrap_lock_repair.sh'
  stage=$(mktemp -d)
  trap 'rm -rf -- "$stage"' EXIT
  git -c http.version=HTTP/1.1 fetch 'https://github.com/chrenguo-stack/HomeAssistant_Anti.git' "$pin"
  test "$(git rev-parse FETCH_HEAD)" = "$pin"
  git archive "$pin" -- "$runner" | tar -x -C "$stage"
  bash "$stage/$runner" "$pin" "$mode"
)
```

- 预期成功标志：最后一行 JSON 返回 `"status": "SPARE_BOOTSTRAP_REPLACED_AND_VERIFIED"`、`"fixed_entry_sha256": "5d021fdcde835d8e24cff667c3cf9a25245f81c3c60d62f4f87c36430f4fdf47"`、`"bootstrap_manifest_sha256": "a352a356d7afb8f227f2e210b6a93d0689d0da86c439b870c779e81875dd8179"`、`"enrollment_verified": true`，且 `locked_verification.manager_recovery_guard` 为 `"PASS"`。
- 显式只读查询或回退：把上面命令的 `mode='apply'` 改为 `mode='status'`（只读）或 `mode='rollback'`（从受保护备份恢复旧启动器与旧清单）。
- 现场复核通过并归档后，再恢复 R9-05 的 Manager 单组件正常升级范围。

L1 云端 VM 已完成真实旧/新 PYZ 与真实目录锁端到端替换、自动回退、显式回退、幂等复核、负面拒绝及 `bash`/`zsh` 入口演练，共 145 项相关回归及公共仓库安全扫描通过。

## 现场执行与复核通过

2026-12-06T23:54:28Z～23:56:05Z（2026-12-07 07:54～07:56 新加坡时间），同一台备用 T1（`spare_identity: MATCH`）完成受控更换与现场复核，返回 `SPARE_BOOTSTRAP_REPLACED_AND_VERIFIED`，单独授权 `R9-05-SPARE-BOOTSTRAP-LOCK-REPAIR-REPLACE` 已消费。 [现场回执 JSON](artifacts/r9-03-signing/r9-05-spare-bootstrap-replace-live.json)

| 现场复核项 | 结果 |
| --- | --- |
| 旧文件备份与回退包校验 | `/var/lib/n3w-t1-core-updater/bootstrap-repair-backup-r9-05` 已保全旧入口 `5be405c1...` 与旧清单 `65dd3db1...`，`restore_bundle_verified: true` |
| 新固定入口与绑定清单 | `5d021fdcde835d8e24cff667c3cf9a25245f81c3c60d62f4f87c36430f4fdf47` / `a352a356d7afb8f227f2e210b6a93d0689d0da86c439b870c779e81875dd8179`，`enrollment_verified: true` |
| 持业务锁恢复保护检查 | `require_manager_recovery_guard: PASS`，2 项能力检查与 3 项启动保护均 `PASS`；非保护命令 `--product-status` 仍返回 `updater_bootstrap_io_unavailable` |
| 解锁与槽位一致性 | 固定入口与已接纳 `0.2.0` 槽位（`3f3d275d...`）`slot_parity: MATCH`，IPC 进程槽位匹配，恢复单元未漂移 |
| 业务与运行基线 | 组合 `0.0.6`、三组件运行镜像 ID、事务账本与 `boot_id` 变更前后完全一致 |

R9-05 登记脚本基线已更新绑定至修复版固定启动器 `5d021fdcde...`，恢复按原授权 `R9-05-SPARE-MANAGER-SEQ6-NORMAL-ONE-CLICK` 执行 Manager `0.0.6 → 0.0.7` 正常升级。 [R9-05 现场命令](20261206-R9-05-spare-manager-normal-trial.md)

`TEST_EVIDENCE_IDS=EV-20261206-039,EV-20261206-040,EV-20261206-041,EV-20261206-042,EV-20261207-001`
