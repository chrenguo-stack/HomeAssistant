# PR #12 · S1-06 HA 执行器介质访问加锁

2026-12-02（新加坡时间）。源码 `5169ab4873e67c29bd06d46e1fd3eff3c4999cf3`，tree `0e086acc618d8952b394e8975657bc634f9fa8d0`。续接草稿 PR 基线 `a867dd80a8c6a8de0c3bba52143b53789c8bbd6e`，基线 27 个工作流通过、2 个按条件跳过。

- 安装工作者在同一事务锁内核对选中的请求、读取安装授权并解析介质，在现有锁作用域内完成恢复点和安装。事务终态、请求替换和锁竞争阻止陈旧介质访问。
- U3 容量重测在锁下核对账本快照后查找介质、测容量和清除阻塞。U11 验收重试在锁下重新核对事务 ID 和重试时间，只有有效且到期的任务才解析介质。
- 这三处与已有准备、恢复及临时挂载卸载复用现有事务锁。该锁只约束 OTA 执行器。外部挂载归属、其它介质使用者及整盘安全卸载仍需独立证据，停止记录 EV-20261202-024 继续适用。[状态合同](../../development/N3W_T1_OTA_V1_4_1_S1_06_READ_ONLY_STATUS_CONTRACT.md)

## 本地验证 · EV-20261202-028

- 139 项定向回归通过。首轮两项模拟夹具因容量锁桩放到同文件的另一项测试，以及遗漏更新一个验收重试模拟签名失败，修正夹具后全量复跑通过。覆盖安装介质解析已持锁、接管或终态跳过陈旧介质访问、容量事务变化、验收重试推迟和互斥。
- Manager A-to-B 与 HA target-binding 源码测试、HA 精确工件合同和验收定时器回归共 30 个文件，706 项通过、1 项跳过。冻结 HA 归档由精确 CI 提供。本地 Compose config 测试仅在测试进程内映射客户端路径。
- Python 语法检查、公共仓库安全、证据台账、CI 策略和 Git 差异检查通过。精确源码恢复包 manifest SHA-256 为 `9c692ae93457febd6e78d9f0a16c260bae15c4a870094bd0a6fe2cfb8691a704`，PYZ SHA-256 为 `8e376dc1af742ab5a1f7217d556da716b02f9145b8ed7c7750055d983a9db0c9`。隔离包内使用模拟账本证实，只有相同的活动安装事务能在锁内进入介质解析。

模拟验证覆盖 OTA 执行器入口。整盘可拔仍显示 `EJECT_NOT_VERIFIED`。本轮未访问真实 T1、板卡、USB 或生产环境，未合并或发布。

## GitHub Actions · EV-20261202-029

验证 head `7aeb196fdea5f5461e9a2d2a0c180c0616034712`，tree `b97f8d08c93b526152a2580cf1f7e22e7602a5d6`。与源码提交之间的差异为本记录和证据台账。该 head 的 27 个工作流通过、2 个按条件跳过，全部结束。

| 验证 | 作业结论与工件 |
| --- | --- |
| [HA target-binding](https://github.com/chrenguo-stack/HomeAssistant_Anti/actions/runs/46828403379) | source `143279115045` 与 exact-binding `143279602578` 通过。恢复包工件 `15579675467`，SHA-256 `65e7b34266d507493c9f7261ec0092807c2709e7c2c4d09c9315810869ccaa2d`。 |
| [Manager A-to-B](https://github.com/chrenguo-stack/HomeAssistant_Anti/actions/runs/46828403346) | source `143279116213`、KF-144 `143279588568`、exact-manager-slice `143279588681` 与 pre-U1 simulation `143280271564` 通过。KF-144 工件 `15579485445`，SHA-256 `0f5198ae2ecf98a5392aac1cb5fc230a092b01286f0334ae38f4469299f1aa6f`。旧目标 slice `15579471927`，SHA-256 `09ba6609e5d9c0c1caf7d316f898feeba4f68850d21be7b2b9c675bfdd2605ce`。 |
| [隔离 MQTT](https://github.com/chrenguo-stack/HomeAssistant_Anti/actions/runs/46828403568) | isolated-runtime `143279116815` 通过。 |
| [独立 HA exact-artifact](https://github.com/chrenguo-stack/HomeAssistant_Anti/actions/runs/46828403450) | source `143279115085` 通过。exact-artifact `143279246334` 按冻结目标条件跳过。 |
| [H0/H1](https://github.com/chrenguo-stack/HomeAssistant_Anti/actions/runs/46828403321) | focused-contract `143279114857` 通过。 |

[公共仓库安全](https://github.com/chrenguo-stack/HomeAssistant_Anti/actions/runs/46828403552)、[当前权威](https://github.com/chrenguo-stack/HomeAssistant_Anti/actions/runs/46828403302)和[快速源码与精确闭环](https://github.com/chrenguo-stack/HomeAssistant_Anti/actions/runs/46828403508)通过。整盘可拔停止证据继续适用。
