# PR #12 · S1-06 产品操作与整盘拔除软件出口

日期 2026-12-02（新加坡时间）。远端 `main` 为 `92e90cb2a71e30a7d429538009fce5984a324c4c`。本轮从实施分支及开放草稿 PR #12 的 `34f15a352c7e2dfb4ffaa451ceafc19603538877` 续接。两项修复的精确源码为 `b5b9c76726bf80bf71a559ec69ea500c07b9a3bd`，tree 为 `17f0f3b52730a02e968fc6189aaf6b20460201f2`。

## 本地隔离验证 · EV-20261202-033

| 缺口 | 结果 |
| --- | --- |
| 普通用户的 Manager 与 Broker 操作 | HA 显示宿主批准候选的当前单项动作。经现有 Manager MQTT 和 Unix IPC 提交后，由宿主事务锁持久化，原有恢复定时器在没有前端连接时继续执行。两组件分别用合成签名发布完成 CHECK → PREPARE → INSTALL 与 COMMITTED，确认仍需各自绑定的一次性宿主授权。无效签名、路径注入、错绑授权、重复投递、换候选和中断重放均被拦截。 |
| 整盘安全拔除凭据 | 在合成 USB 拓扑与设备接口上验证终态绑定、全盘内核独占、同代文件系统核验、刷盘、USB 对象移除和消失后二次观察。错误事务、共享 USB 设备、外部或无法确认的挂载、设备忙、刷盘失败、代次变化、移除失败以及任一设备对象仍存在的路径均未签发凭据。读取拒绝跨启动和设备重现后的旧凭据。 |

- 宿主的 28 个源代码回归套件共 731 项通过、1 项跳过。使用本地容器客户端渲染合成 Compose 配置。精确源码的补充 IPC、签名候选及拔除回归 99 项通过。
- Manager 全量 1563 项通过、1 项跳过，Ruff 通过。用 Jinja2 3.1.6 渲染五种合成负载，覆盖新鲜、过期和缺失凭据，以及其它组件正在执行时的只读状态。
- 本地精确恢复包的 manifest SHA-256 为 `df031346ea89dba74ac9ab083c691e88377234fe3a231ff681424d616b0f9a6f`，PYZ SHA-256 为 `a430cd5bbe25ff95e21226ad063c2649be512de08560ffeec5556650a643fc21`。隔离 Python 可调用拔除命令帮助，包内包含意图与拔除模块，恢复重试单元可由意图账本触发。

[产品操作与拔除合同](../../development/N3W_T1_OTA_V1_4_1_S1_06_PRODUCT_ACTION_AND_EJECT_CONTRACT.md)

## 精确 GitHub Actions · EV-20261202-034

2026-12-02 19:03（新加坡时间）第三次复查，源码提交 `b5b9c76726bf80bf71a559ec69ea500c07b9a3bd` 的 27 个工作流通过、2 个按条件跳过，失败和待完成均为 0。

| 验证 | 作业及工件 |
| --- | --- |
| [greenhouse-manager CI](https://github.com/chrenguo-stack/HomeAssistant_Anti/actions/runs/46866156669) | scope `143407970208` 与 test `143408099411` 通过。固件跨语言作业按范围跳过。 |
| [HA target-binding](https://github.com/chrenguo-stack/HomeAssistant_Anti/actions/runs/46866156646) | source `143407969298` 和 exact-binding `143408672338` 通过。GitHub 工件 `15596546350`，ZIP SHA-256 `9113358c7925e021d7c4343cae52e8696a5de72a05ca1b59eccf8e73f00e629b`。 |
| [Manager A-to-B](https://github.com/chrenguo-stack/HomeAssistant_Anti/actions/runs/46866156634) | source `143407970489`、exact-manager-slice `143408796423`、KF-144 `143408796369` 与 pre-U1 simulation `143409763246` 均通过。KF-144 工件 `15596800490`，历史目标 slice 工件 `15595358786`。 |
| [独立 HA exact-artifact](https://github.com/chrenguo-stack/HomeAssistant_Anti/actions/runs/46866156631) | source `143407970674` 通过，冻结目标 exact-artifact `143408165695` 按条件跳过。 |
| 基线与安全 | [当前权威](https://github.com/chrenguo-stack/HomeAssistant_Anti/actions/runs/46866156137)、[公共仓库安全](https://github.com/chrenguo-stack/HomeAssistant_Anti/actions/runs/46866156099)及[快速源码与精确闭环](https://github.com/chrenguo-stack/HomeAssistant_Anti/actions/runs/46866156599)通过。 |

远端 ZIP 下载返回 HTTP 403。归档中的远端 ZIP 摘要来自 GitHub 工件元数据。本地恢复包摘要来自精确源提交的独立构建。

## 实机前停止 · EV-20261202-035

S1-06 的两项软件缺口均闭合。实机 T1 内核及 USB 桥的刷盘与移除行为、真实 HA 用户操作仍待单独验收。停止在 S1-06，S1-07 未开始。本轮没有访问 T1、板卡、USB 或生产环境，没有合并或发布。

## 一次点击与自动分发复核 · EV-20261203-001

复核时 PR #12 仍是开放草稿，实施分支及 PR head 都是 `1260c0523a5c9f7b149a58c5fd3698291605773e`，远端 `main` 为 `92e90cb2a71e30a7d429538009fce5984a324c4c`。按 [V1.4.1 架构](../../development/N3W_T1_CORE_STACK_OTA_PRODUCT_ARCHITECTURE_V1.4.1_20261130.md) 第 1、2.5、3、8 节和用户明确的验收口径，发布方通过受信任 HTTPS 渠道交付签名候选，用户选择一个组件并确认升级一次，宿主负责准备、安装、验收与恢复。

| 核对项 | 结果 |
| --- | --- |
| 候选字节身份 | 用户终端报告 `linux/arm64`、源码 `b5b9c76726bf80bf71a559ec69ea500c07b9a3bd`、归档 SHA-256 `6daf102e425b3194b13562ddb7d42803438230d8bb1a604fcef338570cbe5538`、镜像清单 `sha256:1bb0b7e5471954941682f4d727937bc5c82996c9e7826a77cd9a800e08d158bd`。云端留存归档实测为 `bdb8433576126504e1c5661b61ae9729eeb94fe950be9fdd050d9ee8ee41bd36`，镜像清单为 `sha256:91fa25a0eb3f97a3479e51c0398e163c561653a94b9ec9d11ddba48afe8de297`。两份归档的源码标签相同，归档和清单身份均不同。此处的 `6daf102e…` 取自用户报告。 |
| 现有 CI 产物 | [Manager A-to-B](https://github.com/chrenguo-stack/HomeAssistant_Anti/actions/runs/46866156634) 产出绑定历史目标 `5b32e1ae…`（tar `2de17050…`）和 `1cae1803…`（tar `bbce0ee5…`）的工件。[精确 ARM64 构建](https://github.com/chrenguo-stack/HomeAssistant_Anti/actions/runs/46866156097) 在 `b5b9c767…` 上跳过，产物数为零。F5 精确生产构建要求已合并的 `main` 及其精确输入。 |
| 签名与分发 | 现有 `materialize-signed-candidate` 的 HTTPS 下载实现限定为 HA。Manager 与 Broker 的 `ProductIntents._offer` 只读宿主私有的 `frontend.json` 和已备好的签名缓存。本次未找到 `6daf102e…` 对应的签名清单、可信测试渠道条目或将其自动写入该缓存的接线。独立的发布服务及真实宿主信任策略未核验。 |
| 一次点击 | S1-06 的 HA 界面按状态依次提供 `CHECK`、`PREPARE`、`INSTALL`，其隔离测试分别提交三个请求，并在安装前写入配套的宿主授权。恢复定时器自动执行已排队的单个动作。该证据验证分步控制及后台恢复，产品一次点击闭环仍待补齐。 |

本轮停在自动分发和产品入口的源码复核。后续验收以同一份可追溯的签名归档为输入，覆盖可信渠道发现、宿主自动准备、用户一次确认、安装与终态。手工预置材料只适用于隔离测试。本轮未构建、签发或分发候选，未执行生产或实机操作。
