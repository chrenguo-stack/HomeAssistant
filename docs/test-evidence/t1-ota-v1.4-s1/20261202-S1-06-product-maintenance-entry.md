# PR #12 · S1-06 统一宿主维护入口与实机前复核

2026-12-02（新加坡时间）。源码 `849bb16f7579c4707d42d46cc449f923fe9addd4`，tree `2575692f63922e82128eafa18aaa18b0a00413e5`。续接草稿 PR 基线 `0492b2cce31bb1f99bf88103516f441b52d8ee2b`，27 个工作流通过、2 个按条件跳过。

## 本地通过 · EV-20261202-030

恢复包通过 `product-update <component> <action>` 统一宿主维护入口。一次只选 Manager、HA 或 Broker 中的一项，操作为检查、准备、安装或状态。Manager 保留已有保护目录和授权校验，安装重新核对发布 ID。Broker 检查和准备共用准入逻辑，安装在锁内核对准备事务 ID。HA 使用签名 pin 和已有持久意图，后续授权及介质要求沿用原有流程。HA 设备页增加三组件只读「系统更新状态」，复用现有 MQTT 属性主题。[状态与维护合同](../../development/N3W_T1_OTA_V1_4_1_S1_06_READ_ONLY_STATUS_CONTRACT.md)

- 宿主回归 721 项通过、1 项跳过。含 12 项入口路由矩阵，以及跨组件拒绝、Manager 发布 ID 与 Broker 事务 ID 更换拒绝。拒绝时不认领安装授权或停止服务。初轮 Broker 合成夹具缺少签名返回值，已按产品检查合同补齐。恢复包回归改为使用已提交源码，Compose config 测试在进程内映射客户端路径，精确源码复跑通过。
- Manager 回归 1559 项通过、1 项跳过。临时隔离安装 Jinja2 3.1.6，实际渲染四种合成 MQTT 负载，检查活动组件、空闲和不可用标签及属性。普通用户状态卡沿用现有数据主题与权限。
- 公共仓库安全、证据台账、CI 策略和 Python 静态检查通过。精确源码构建了 `ha-recovery.pyz`，从隔离 Python 验证统一入口在包内可达。manifest SHA-256 `afa35dbb9e013fe42895e5ae9f1861dfa2afcfb7d2bf1e4acf8389f1df785726`，PYZ SHA-256 `368808902f670fe8afe8c4bf5ca9d4d089755755efb4e6013b4f9e484d9d64a5`。

## 实机前停止 · EV-20261202-031

| S1-06 项 | 已有证据 | 缺口 |
| --- | --- | --- |
| 统一组件选择、检查、准备和安装 | 宿主维护入口的三组件路由及已有执行器回归；HA 普通用户只能使用旧 HA 控制。 | 普通用户端还缺 Manager 和 Broker 的批准候选呈现及受限意图投递。二者安装需要宿主保护目录中与所选发布或事务绑定的授权，现有 HA Manager peer 权限不能代理 root 维护命令。 |
| 只读状态与恢复独立 | 产品状态 /1 至 /4，HA 三组件状态卡，旧 HA IPC、事务锁与定时恢复回归。 | 真实 HA 界面和实际设备上的恢复仍需单独验证。 |
| 介质安全结束 | OTA 自有挂载卸载、可见挂载、旧任务介质访问加锁均有模拟证据。 | 整盘可拔仍缺外部挂载归属、卸载与后续读写停止的可信证据。既有 `EJECT_NOT_VERIFIED` 继续适用。 |

这两项软件缺口使 S1-06 尚未达到出口。保留 EV-20261202-024 的安全卸载停止证据。不开始 S1-07 或任何实机执行。本轮未访问 T1、板卡、USB 或生产环境，未合并或发布。

## GitHub Actions · EV-20261202-032

验证 head `a224592196081de22041bba88ebabb43fc1b409d`，tree `c983539889121bd7c26face271128c54ecc0118e`。与源码提交之间的差异为本记录和证据台账。第三次复核时 26 个工作流通过、2 个跳过、1 个运行中，无失败。远端结果记录为 `PARTIAL`。

| 验证 | 作业结论与工件 |
| --- | --- |
| [greenhouse-manager CI](https://github.com/chrenguo-stack/HomeAssistant_Anti/actions/runs/46836863540) | scope `143307346612` 与 test `143307444566` 通过。固件跨语言作业按改动范围跳过。 |
| [HA target-binding](https://github.com/chrenguo-stack/HomeAssistant_Anti/actions/runs/46836863500) | source `143307346645` 和 exact-binding `143310232333` 通过。恢复包工件 `15583501050`，SHA-256 `54c5dac8b435b60fa061f7cd45c32a60c3389bff148aa34091e312c7fe6473c9`。 |
| [Manager A-to-B](https://github.com/chrenguo-stack/HomeAssistant_Anti/actions/runs/46836863615) | source `143307348565`、exact-manager-slice `143307931512` 和 pre-U1 simulation `143308525720` 通过。旧目标 slice 工件 `15583216669`，SHA-256 `a57969333d347710488c416070820afdd37830d066a9aa28d94387ce10200349`。KF-144 `143307931336` 仍在运行。 |
| [隔离 MQTT](https://github.com/chrenguo-stack/HomeAssistant_Anti/actions/runs/46836863464) | isolated-runtime `143307345913` 通过。 |
| [独立 HA exact-artifact](https://github.com/chrenguo-stack/HomeAssistant_Anti/actions/runs/46836863445) | source `143307349592` 通过。exact-artifact `143307595753` 按冻结目标条件跳过。 |
| [H0/H1](https://github.com/chrenguo-stack/HomeAssistant_Anti/actions/runs/46836863551) | focused-contract `143307347579` 通过。 |

[公共仓库安全](https://github.com/chrenguo-stack/HomeAssistant_Anti/actions/runs/46836863489)、[当前权威](https://github.com/chrenguo-stack/HomeAssistant_Anti/actions/runs/46836863552)和[快速源码与精确闭环](https://github.com/chrenguo-stack/HomeAssistant_Anti/actions/runs/46836863335)通过。
