# PR #12 · S1-06 绑定介质在位观测

2026-12-02（上海时间）。源码 `e0ed40a9a6258d38ee4d787b912a438fe1e1257a`，tree `c59b1495793fd8b2940c86309a6533ff1e1cbd22`。续接草稿 PR 基线 `4c0e391a1110943c4571114c4e005955e49fe80f`，该基线 27 个工作流通过、2 个按条件跳过。

宿主和 HA Update 的 /3 状态把绑定事实与当次设备清单观测分开。仅在当前 HA 账本有可核验绑定时查询，使用设备拓扑、已初始化的 udev 缓存和设备节点元数据。查询不打开块设备，不访问介质文件。设备观测失败时仍保留可独立验证的账本和运行状态。账本改变时撤回当次事务与介质观测。原 /1、/2 请求和维护命令保留原有字段。

本步直接复用旧路径的 USB 拓扑唯一性与内部存储排除规则。安装、挂载、卸载、恢复及授权路径的行为未改变。既有临时恢复卸载不产生事务绑定的持久卸载凭据，HA 终态仍为 `EJECT_NOT_VERIFIED`。[状态合同](../../development/N3W_T1_OTA_V1_4_1_S1_06_READ_ONLY_STATUS_CONTRACT.md)

## 本地验证 · EV-20261202-021

- 精确源码的 102 项定向用例通过，覆盖无绑定、唯一匹配、未观测、重复 UUID、缓存未就绪、超时、内部存储、设备号变化与账本并发变化。验证 UUID、设备路径和 udev 原始值未发布，写锁持有时查询仍可读取，终态与在位同时成立也不显示可拔盘。
- Manager 全量回归 1556 项通过、1 项跳过。去重后的 Manager 与 HA 源码测试清单以及 HA 精确工件合同共 29 个文件，681 项通过、1 项跳过。冻结 HA 归档由精确 CI 提供。本地 Compose config 测试仅在测试进程内映射客户端路径。
- Manager Ruff、Python 语法检查、公共仓库安全、证据台账验证、CI 策略与 Git 差异检查通过。精确源码恢复包的 manifest SHA-256 为 `c6b7a8af950cffb620e9f342f7d3a2b55832e879784b93d9b404a53dd223f1ea`，PYZ SHA-256 为 `e990af41df59d25cc3da0e285dd3e09a903a0438c34689885857803a58fc9ba4`。隔离 Python 进程以合成绑定与设备观测执行 `--product-status-with-media` 成功。

范围为源码、临时账本、模拟的设备查询响应与 MQTT、隔离恢复包。真实设备的在位观测、真实 HA 界面、独立安全卸载凭据和统一产品入口仍在 S1-06。未访问 T1、板卡、USB 或生产环境，未合并或发布。

## GitHub Actions · EV-20261202-022

验证 head `99dfcc6d30c8d0f0a91a8757f1226b7211367043`，tree `57c6b6a7cd116b89c368c38b7e796c64607c8b43`。与源码提交之间的差异为本记录和证据台账。

| 验证 | 作业结论与工件 |
| --- | --- |
| [greenhouse-manager CI](https://github.com/chrenguo-stack/HomeAssistant_Anti/actions/runs/46810796719) | scope `143220190766` 与 test `143220251648` 通过。跨语言固件作业按改动范围跳过。 |
| [HA target-binding](https://github.com/chrenguo-stack/HomeAssistant_Anti/actions/runs/46810796329) | source `143220189775` 与 exact-binding `143220609062` 通过。恢复包工件 `15570901617`，SHA-256 `193950e6a2e909b00e0e237beb092fe6c31db1e303d3a802d791b8151c7d867b`。 |
| [Manager A-to-B](https://github.com/chrenguo-stack/HomeAssistant_Anti/actions/runs/46810796709) | source `143220191008`、KF-144 `143220704912`、exact-manager-slice `143220704929` 与 pre-U1 simulation `143221309493` 通过。KF-144 工件 `15570737251`，SHA-256 `3f9bd356d6eac7c9927ee957bdb445798cf4dae9b78ab3c08ba1801d4d94523f`。旧目标 slice `15570744007`，SHA-256 `2ebce228e4041ba70d239bc0c29d7e8ec7668e065d4cc52904d9afdcff8c982b`。 |
| [隔离 MQTT](https://github.com/chrenguo-stack/HomeAssistant_Anti/actions/runs/46810796682) | isolated-runtime `143220191472` 通过。 |
| [独立 HA exact-artifact](https://github.com/chrenguo-stack/HomeAssistant_Anti/actions/runs/46810796677) | source `143220190591` 通过。exact-artifact `143220304160` 按冻结目标条件跳过。 |
| [H0/H1](https://github.com/chrenguo-stack/HomeAssistant_Anti/actions/runs/46810796595) | focused-contract `143220190271` 通过。 |

[公共仓库安全](https://github.com/chrenguo-stack/HomeAssistant_Anti/actions/runs/46810796743)、[当前权威](https://github.com/chrenguo-stack/HomeAssistant_Anti/actions/runs/46810796532)和[快速源码与精确闭环](https://github.com/chrenguo-stack/HomeAssistant_Anti/actions/runs/46810796435)通过。

第三次复核时，26 个工作流通过、2 个按条件跳过，未观察到失败。[M2 实验室 CI](https://github.com/chrenguo-stack/HomeAssistant_Anti/actions/runs/46810796306)仍在运行。绑定介质在位观测的适用验证已通过，安全卸载取证与统一入口继续留在 S1-06。
