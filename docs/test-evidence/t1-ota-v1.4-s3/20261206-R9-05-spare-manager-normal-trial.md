# R9-05 · 备用 T1 Manager 首轮正常升级

2026-12-06（新加坡时间），用户批准首轮正常升级，授权编号为 `R9-05-SPARE-MANAGER-SEQ6-NORMAL-ONE-CLICK`。仅使用 R9-04 已确认的同一台备用 T1、S1 测试通道序号 `6` 和 Manager 单组件候选 `0.0.6 → 0.0.7`。签名有效至 **2026-12-07 15:55:14（新加坡时间）**。现场登记与安装待原 Mac 和真实 HA 入口执行。 [首轮授权范围](../../development/N3W_T1_OTA_V1_4_1_R9_05_MANAGER_TRIAL_SCOPE_20261206.md) · [冻结候选](artifacts/r9-03-signing/manager-candidate-freeze.json) · [备用机只读证据](20261206-R9-04-spare-read-only-preflight.md)

## 当前阻塞：Updater 恢复检查与业务事务争用同一把锁

2026-12-06 22:26（新加坡时间），现场重新登记时在恢复保护检查返回 `manager_recovery_guard_not_available`。回执确认同一备用机和冻结 Updater `0.2.0`。按固定入口的执行顺序，恢复保护检查在新批准写入之前。暂停继续登记和安装。 [现场回执与复现实测](artifacts/r9-03-signing/r9-05-manager-recovery-guard-lock.json)

隔离环境从工件 `15860198124` 提取与现场摘要一致的固定启动器和 Updater 槽位，使用临时的已提交启动记录和两个独立进程。固定入口未遇锁时返回 `MANAGER_TARGET_ACCEPTANCE_V1`。当父进程持有业务事务的状态目录锁时，同一入口执行能力检查和 systemd 的 `--check-application-start` 均返回 `updater_bootstrap_io_unavailable`。同一槽位自身的能力检查在隔离对照中通过，固定入口也在父进程释放锁后恢复成功。

冻结的正常 Manager 安装在持有业务锁时调用同一恢复保护检查。后续正常激活和回退还会在锁内通过 systemd 启动应用服务，该服务的 `ExecCondition` 也经过固定入口。因此不能用移动登记脚本里的检查来完成本轮验收。修复和验证对象是 Updater 固定入口与业务事务的锁配合。

Updater 恢复锁已单独修复并完成真实 systemd 隔离验证；2026-12-07 07:56（新加坡时间）经单独授权 `R9-05-SPARE-BOOTSTRAP-LOCK-REPAIR-REPLACE` 已在同一台备用 T1 完成受控更换与现场复核（`SPARE_BOOTSTRAP_REPLACED_AND_VERIFIED`），持业务锁恢复保护检查实测 `PASS`，旧启动器已备份。现恢复按原授权 `R9-05-SPARE-MANAGER-SEQ6-NORMAL-ONE-CLICK` 执行步骤 1（序号 `6` 签名有效至 2026-12-07 15:55:14 新加坡时间）。 [修复与现场复核证据](20261206-R9-05-updater-guard-lock-repair.md#现场执行与复核通过)

操作员报告准备命令返回 `R9_05_READY_FOR_ONE_HA_CLICK`，进入 HA 后未看到目标 `fresh-dc1b3bde17ff`。当前 Manager 源码从宿主读到 `UPGRADE` 候选后，通过 MQTT 发现发布名为「升级 Manager fresh-dc1b3bde17ff」的按钮，归在 N3-W T1 设备页的控件中。现场先走只读诊断，等核实按钮再继续。 [当前 Manager 按钮源码](https://github.com/chrenguo-stack/HomeAssistant_Anti/blob/051ee767a901b52131386470ed8d5fa96a82d2f7/host/greenhouse-manager/src/greenhouse_manager/runtime/ha_update.py#L192) · [S1 同类现象的现场证据](../t1-ota-v1.4-s1/20261203-S1-06-one-click-entry.md#实机确认-manager-按钮发现的-acl-缺项)

## HA 没看到目标按钮时的只读诊断

首次现场诊断于 2026-12-06 22:14（新加坡时间）确认设备身份和 Updater 后，返回 `registered_manager_approval_differs`。旧版诊断在检查 Manager 或 HA 之前停止，未定位是清单、到期时间还是目标资料差异。新版只读诊断列出不匹配项，并继续读候选缓存、Manager IPC 和 HA 实体。安装入口仍要求批准记录精确匹配。 [首次诊断回执](artifacts/r9-03-signing/r9-05-ha-diagnostic-approval-stop.json)

在原 Mac 仓库执行以下命令，使用同一台备用 T1 的 SSH 目标。它读取本地批准和候选缓存、宿主候选与 Manager 容器的 IPC 投影，以及该发现主题的持久 MQTT 发布规则、近期拒绝计数和 HA 实体注册信息。回传最后一行 JSON。 [诊断源码](https://github.com/chrenguo-stack/HomeAssistant_Anti/blob/afe8cefd2e3a11ac0b1d3d9b4186d168cec0e228/experiments/n3w_t1_updater/run_spare_r9_05_manager_trial.py)

```bash
(
  set -euo pipefail
  pin='afe8cefd2e3a11ac0b1d3d9b4186d168cec0e228'
  runner='experiments/n3w_t1_updater/run_r9_05_spare_manager_trial.sh'
  stage=$(mktemp -d)
  trap 'rm -rf -- "$stage"' EXIT
  git fetch 'https://github.com/chrenguo-stack/HomeAssistant_Anti.git' "$pin"
  test "$(git rev-parse FETCH_HEAD)" = "$pin"
  git archive "$pin" -- "$runner" | tar -x -C "$stage"
  bash "$stage/$runner" "$pin" diagnose
)
```

新版诊断的隔离回归覆盖旧批准或批准文件缺失时继续只读诊断，同时拒绝用不匹配的批准读取试验安装状态。备用机当前 Manager 的精确源码已用只读 IPC 夹具确认按钮名称。

2026-12-06 22:19（新加坡时间），新版现场诊断确认备用机上的批准记录、待用清单和候选缓存都指向已过期的序号 `5`，目标仍是当前运行的 `fresh-051ee767a901`。原批准和候选摘要与已归档的 S1 实机升级一致。宿主当前没有可呈现的新候选，Manager 的 IPC 同样没有候选，因此没有生成升级按钮。Broker 当前已匹配该发现主题的允许规则，近期日志中的对应发布拒绝为 0。 [现场回执](artifacts/r9-03-signing/r9-05-ha-diagnostic-seq5-readback.json) · [原序号 5 验收](../t1-ota-v1.4-s1/20261204-S1-06-manager-https-channel-verification.md)

按原 R9-05 授权重新执行步骤 1，备份过期批准并登记冻结序号 `6`。现有定时器负责从线上签名资源准备候选。本次就绪回执同时报告索引序号、目标清单和发布 ID。若宿主已有本轮候选的事务记录，入口会停止再次登记。收到此前就绪提示后为何现场仍读到旧记录，现有证据未能还原。

## 1. 原 Mac 登记并等候候选就绪

在原 Mac 的 `HomeAssistant_Anti` 仓库目录粘贴整段命令，使用上次的备用 T1 SSH 地址或别名。入口重新核对现场设备（绑定已现场复核的修复版固定启动器 `5d021fdcde...`）、前代和线上签名。通过后只登记本轮 Manager 批准，原有过期批准保留受保护的备份。现有定时器下载和验签。命令最多观察 15 分钟，等候完整 TAR 的大小和摘要复查通过。 [固定入口](https://github.com/chrenguo-stack/HomeAssistant_Anti/blob/b16e71e4469e0c6a54652be57ee8f2891c063323/experiments/n3w_t1_updater/run_spare_r9_05_manager_trial.py)

```bash
(
  set -euo pipefail
  pin='b16e71e4469e0c6a54652be57ee8f2891c063323'
  mode='prepare'
  runner='experiments/n3w_t1_updater/run_r9_05_spare_manager_trial.sh'
  stage=$(mktemp -d)
  trap 'rm -rf -- "$stage"' EXIT
  git -c http.version=HTTP/1.1 fetch 'https://github.com/chrenguo-stack/HomeAssistant_Anti.git' "$pin"
  test "$(git rev-parse FETCH_HEAD)" = "$pin"
  git archive "$pin" -- "$runner" | tar -x -C "$stage"
  bash "$stage/$runner" "$pin" "$mode"
)
```

看到 `R9_05_READY_FOR_ONE_HA_CLICK`、`prepared_index_sequence: 6` 且 `candidate_image` 为 `local/greenhouse-manager:fresh-dc1b3bde17ff` 后，继续到步骤 2 核对 HA 按钮。若返回 `R9_05_PREPARING`，把上面命令的 `mode='prepare'` 改成 `mode='status'` 重新只读查询。若出现 `STOP` 或该按钮仍不显示，回传最后一行 JSON。

## 2. 从真实 HA 入口做一次升级

点击前保持 T1 供电和局域网连接。Manager 相关功能可能短时不可用，等待宿主自动完成升级或恢复旧版。请记录点击时间。到备用 T1 的 HA 设备页，确认 Manager 目标为 `fresh-dc1b3bde17ff`，点击一次「升级」。恢复可用后查看「系统更新状态」，记录页面的终态、实际运行版本和耗时。

## 3. 回传宿主和 HA 两份结果

2026-12-07 09:00（新加坡时间），操作员在真实 HA 完成点击后，HA「系统更新状态」已从「Manager 正在处理」更新为「Manager 升级成功（当前运行 `fresh-dc1b3bde17ff`）」。同轮旧版 `mode='status'` 返回 `STOP / unexpected_manager_intent`，根因是旧版回读脚本误把账本里的 `entry["digest"]`（即 `signed-releases/manager/frontend.json` 的 SHA-256）与审批摘要 `offer_id`（`manager-product-approval.json` 的 SHA-256）直接比对。已修正为核对 `frontend.json` 的 `offer_id`、`approval_sha256`、`release_id`、`target` 及其精确摘要后再与 `entry["digest"]` 比对，23 项相关回归通过。 [假阴性回执与 HA 现象](artifacts/r9-03-signing/r9-05-status-false-oracle-stop.json) · [修正后的只读回读入口](https://github.com/chrenguo-stack/HomeAssistant_Anti/blob/9aeefa848e4df7480168f8a136a8550e8cbf1a82/experiments/n3w_t1_updater/run_spare_r9_05_manager_trial.py)

在原 Mac 执行以下只读查询命令（`mode='status'`），取回宿主完整终态 JSON（`R9_05_COMMITTED_HEALTHY` 或 `R9_05_ROLLED_BACK_HEALTHY`），并一并补充点击时间与恢复耗时以便最终归档：

```bash
(
  set -euo pipefail
  pin='9aeefa848e4df7480168f8a136a8550e8cbf1a82'
  mode='status'
  runner='experiments/n3w_t1_updater/run_r9_05_spare_manager_trial.sh'
  stage=$(mktemp -d)
  trap 'rm -rf -- "$stage"' EXIT
  git -c http.version=HTTP/1.1 fetch 'https://github.com/chrenguo-stack/HomeAssistant_Anti.git' "$pin"
  test "$(git rev-parse FETCH_HEAD)" = "$pin"
  git archive "$pin" -- "$runner" | tar -x -C "$stage"
  bash "$stage/$runner" "$pin" "$mode"
)
```

## 4. 首轮实机验收通过（`R9_05_COMMITTED_HEALTHY`）

2026-12-07 08:57:04（新加坡时间，Unix `1796605024`）宿主在备用 T1 启动同一笔序号 `6` Manager 升级事务，操作员观察恢复耗时约 **5～6 分钟**（未单独记录点击秒级时间）。2026-12-07 09:05（新加坡时间）只读回读返回 `R9_05_COMMITTED_HEALTHY`，与 HA 页面展示完全一致；首轮授权 `R9-05-SPARE-MANAGER-SEQ6-NORMAL-ONE-CLICK` 已消费。 [现场终态回执 JSON](artifacts/r9-03-signing/r9-05-spare-manager-committed-healthy-live.json)

| 验收项 | 现场实测结果 |
| --- | --- |
| 设备与引导基线 | 同一台备用 T1（`spare_identity: MATCH`），`boot_id` 未变，修复版固定入口 `5d021fdcde...`，Updater `0.2.0` 槽位 `3f3d275d...`（`COMMITTED`） |
| 意图与宿主事务绑定 | `offer_id`: `0f0143ff52e9...`，`frontend_offer_digest`: `27da0a4568be...`，`transaction_id_sha256`: `ea2a0632aca3...`，`intent_state: COMMITTED` |
| 组合与目标 Manager | `stack_version: 0.0.7`，`accepted_release_id: 14e9aef6b781...`，运行镜像 `local/greenhouse-manager:fresh-dc1b3bde17ff`（`sha256:876ce948...`） |
| 同伴组件零漂移 | HA `2026.10.4-5881590f`（`sha256:31bc185b...`）与 Broker `2.1.2-3184566d`（`sha256:df265f1e...`）镜像 ID 与 R9-04 预检完全一致 |
| 业务与用户侧状态 | `mqtt_authenticated: {homeassistant: true, manager: true}`，`homeassistant_http_status: 401`；HA 页面自动从「Manager 正在处理」转为「Manager 升级成功（当前运行 `fresh-dc1b3bde17ff`）」 |
| 新前代运行绑定 | `runtime_binding_sha256`: `a950a5f58841251eef8fe4773722308872d77f447a07413d85dd6d822a6b3f7e`（后续 R9-05 场景基准） |

## 隔离验证与下一步任务计划

首轮正常升级（`0.0.6 → 0.0.7`）已完成实机端到端验收并归档。R9-05 其余实机代表性场景（真实故障回滚、断电/断网中断恢复、重复点击防重入）以及进入 R9-06 产品验收结论收口，均需用户拍板范围并按需单独授权。

`TEST_EVIDENCE_IDS=EV-20261206-029,EV-20261206-030,EV-20261206-031,EV-20261206-032,EV-20261206-033,EV-20261206-034,EV-20261206-035,EV-20261206-036,EV-20261206-037,EV-20261206-038,EV-20261206-042,EV-20261207-001,EV-20261207-002,EV-20261207-003,EV-20261207-004`
