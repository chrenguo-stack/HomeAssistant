# R9-05 · 首轮 Manager 实机验收审批范围

状态为**已执行、实机一键升级提交健康并消费授权**（2026-12-07 08:57 新加坡时间发起宿主事务，约 5～6 分钟恢复可用，终态 `R9_05_COMMITTED_HEALTHY`）。授权编号为 `R9-05-SPARE-MANAGER-SEQ6-NORMAL-ONE-CLICK`（不可重放）。同一台备用 T1 已完成 `0.0.6 → 0.0.7`（`fresh-051ee767a901 → fresh-dc1b3bde17ff`）升级，同伴组件保持原镜像且业务健康。 [R9-05 现场终态回执](../test-evidence/t1-ota-v1.4-s3/artifacts/r9-03-signing/r9-05-spare-manager-committed-healthy-live.json) · [R9-05 验收记录](../test-evidence/t1-ota-v1.4-s3/20261206-R9-05-spare-manager-normal-trial.md) · [R9-03 冻结输入](../test-evidence/t1-ota-v1.4-s3/artifacts/r9-03-signing/manager-candidate-freeze.json)

## 绑定条件

| 项目 | 批准范围 |
| --- | --- |
| 设备 | R9-04 中身份匹配的备用 T1 |
| 迁移 | 组合 `0.0.6 → 0.0.7`，Manager `fresh-051ee767a901 → fresh-dc1b3bde17ff` |
| 签名候选 | S1 测试通道序号 `6`，原 ARM64 工件 `15944516210` |
| 设备改变 | 一份绑定确切索引、清单、镜像和实测前代的 Manager 候选批准，及一次经 HA 发起的 Manager 安装。允许宿主按既有流程自动恢复。 |
| 有效期 | 候选签名有效至 2026-12-07 15:55:14（新加坡时间）。执行前重新确认签名、前代、设备身份和事务空闲。 |

首轮预期 HA、Broker 和独立 Updater 保持当前身份。故障注入、主动断电或断网、重复点击和再次安装属于后续独立验收。首轮若出现异常，等宿主给出结果，归档现场结果后再决定后续操作。前代或通道发生变化、签名过期或已有活动事务时，在触发安装前停止。

## 验收证据

1. 在点击「升级」前给出一次维护说明。Manager 相关更新操作可能短时不可用。保持供电和局域网连接，等待宿主恢复后再到 T1 设备页查看「系统更新状态」。旧版 Manager 尚无本轮完整提示，由操作员补齐首次升级前告知。
2. 观察现有宿主定时器准备准确候选。准备完成后，由操作员在真实 HA 的 T1 设备页点击一次 Manager「升级」，记录点击时间、同一更新意图和宿主事务结果。
3. 成功时核对宿主健康提交、已接纳组合 `0.0.7`、运行中的目标 Manager、其余组件及业务链路，以及 HA 展示的终态和实际运行版本。记录从点击到恢复可用的实际耗时。若宿主自动恢复到原版本，保留持久账本、实际组合和 HA 状态，按回滚结果归档。

专用现场命令已复核，待在原 Mac 和真实 HA 入口执行。R9-04 预检回执提供前代证据，现场执行以当时的实测结果为准。 [R9-05 现场命令](../test-evidence/t1-ota-v1.4-s3/20261206-R9-05-spare-manager-normal-trial.md) · [S1 同一真实入口历史验收](../test-evidence/t1-ota-v1.4-s1/20261204-S1-06-manager-https-channel-verification.md) · [维护提示及用户结果隔离验收](../test-evidence/t1-ota-v1.4-s3/20261206-R9-03-maintenance-journey.md)
