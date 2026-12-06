# R9-05 · 备用 T1 Manager 首轮正常升级

2026-12-06（新加坡时间），用户批准首轮正常升级，授权编号为 `R9-05-SPARE-MANAGER-SEQ6-NORMAL-ONE-CLICK`。仅使用 R9-04 已确认的同一台备用 T1、S1 测试通道序号 `6` 和 Manager 单组件候选 `0.0.6 → 0.0.7`。签名有效至 **2026-12-07 15:55:14（新加坡时间）**。现场登记与安装待原 Mac 和真实 HA 入口执行。 [首轮授权范围](../../development/N3W_T1_OTA_V1_4_1_R9_05_MANAGER_TRIAL_SCOPE_20261206.md) · [冻结候选](artifacts/r9-03-signing/manager-candidate-freeze.json) · [备用机只读证据](20261206-R9-04-spare-read-only-preflight.md)

## 1. 原 Mac 登记并等候候选就绪

在原 Mac 的 `HomeAssistant_Anti` 仓库目录粘贴整段命令，使用上次的备用 T1 SSH 地址或别名。入口重新核对现场设备、前代和线上签名。通过后只登记本轮 Manager 批准，原有过期批准保留受保护的备份。现有定时器下载和验签。命令最多观察 15 分钟，等候完整 TAR 的大小和摘要复查通过。 [固定入口](https://github.com/chrenguo-stack/HomeAssistant_Anti/blob/31636b7a9e438bbf061be7bf15a0b410967ef027/experiments/n3w_t1_updater/run_spare_r9_05_manager_trial.py)

```bash
(
  set -euo pipefail
  pin='31636b7a9e438bbf061be7bf15a0b410967ef027'
  mode='prepare'
  runner='experiments/n3w_t1_updater/run_r9_05_spare_manager_trial.sh'
  stage=$(mktemp -d)
  trap 'rm -rf -- "$stage"' EXIT
  git fetch 'https://github.com/chrenguo-stack/HomeAssistant_Anti.git' "$pin"
  test "$(git rev-parse FETCH_HEAD)" = "$pin"
  git archive "$pin" -- "$runner" | tar -x -C "$stage"
  bash "$stage/$runner" "$pin" "$mode"
)
```

`R9_05_READY_FOR_ONE_HA_CLICK` 表示确切候选已准备，可以进行步骤 2。若返回 `R9_05_PREPARING`，把上面命令的 `mode='prepare'` 改成 `mode='status'` 重新只读查询。出现 `STOP` 时回传最后一行 JSON，等待核对。

## 2. 从真实 HA 入口做一次升级

点击前保持 T1 供电和局域网连接。Manager 相关功能可能短时不可用，等待宿主自动完成升级或恢复旧版。请记录点击时间。到备用 T1 的 HA 设备页，确认 Manager 目标为 `fresh-dc1b3bde17ff`，点击一次「升级」。恢复可用后查看「系统更新状态」，记录页面的终态、实际运行版本和耗时。

## 3. 回传宿主和 HA 两份结果

在同一 Mac 重新运行步骤 1 的命令，使用 `mode='status'`。该模式只读。`R9_05_COMMITTED_HEALTHY` 表示宿主已验证目标组合和业务健康。`R9_05_ROLLED_BACK_HEALTHY` 表示已经健康地恢复原组合。途中若显示 `R9_05_QUEUED` 或 `R9_05_RUNNING`，等候同一笔事务并继续只读查询。回传最后一行 JSON，以及 HA 终态截图或页面原文、点击时间和恢复耗时。

## 隔离验证与下一步任务计划

冻结 Updater 的相关回归共 126 项通过。登记保护、写后回读失败恢复、只登记一次、准确镜像准备和宿主终态对照均在隔离目录中验证。Mac 命令用 SSH 替身验证固定入口。云端没有备用 T1 的 SSH 入口，线上真实候选登记及安装结果待现场回执。

现场回执到齐后，核对同一请求、宿主事务、实际 Manager 版本、同伴组件及 HA 展示并归档。人为故障注入及断电断网属于后续独立验收。

`TEST_EVIDENCE_IDS=EV-20261206-029,EV-20261206-030`
