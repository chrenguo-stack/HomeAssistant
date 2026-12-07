# S1-06 三组件整体复核与 HA 绑定 USB 验收

2026-12-03（新加坡时间）。可信 HTTPS 渠道自动分发按操作员指示挂起，恢复时继续采用主计划原验收条件。本次复核以 PR #12 的 `0a70f10298f5ed333744d45dabfc0615bba74db7`、tree `0274ea33cf795a7b8201430d09003ca50d3c42ea` 为起点。源码修补为 `051ee767a901b52131386470ed8d5fa96a82d2f7`、tree `bdebd96a2dbdf603f1b6eceebc2f5835071a1d6a`。[阶段计划](../../development/N3W_T1_SINGLE_COMPONENT_OTA_V1_4_S1_STAGE_EXECUTION_PLAN_20261130.md#s1-06--统一产品入口与只读状态)

| 复核项 | 沿用或适配 | 证据与结论 |
| --- | --- | --- |
| Manager 单组件、数据保护、启动及回退 | Generic V2 保存前代数据和镜像，既有宿主定时器续办。统一入口通过 IPC 和持久意图交给宿主，授权绑定单次事务。 | `EV-20261203-037` 绑定备用机 Manager 一键提交，S1-04 归档和本轮 `manager_data`、签名合同回归覆盖数据保护与失败恢复。 |
| Broker 单组件、安装拒绝、启动与恢复 | 沿用 BOTA-09.2 `dc64425087557fa3d6c3d9e099aa6ba9b8fa980b` 的 Broker 引擎和启动分派。V1.4.1 增加精确前代、三值验收、离线重核及 Broker、应用服务各自的一次性启动许可。 | `EV-20261203-059` 绑定 R2 实机回退，`EV-20261203-073`、`EV-20261203-074` 绑定目标提交及信任恢复。最新适用引擎和单组件合同回归通过。 |
| HA USB、数据、授权与重入 | 沿用 R8 `8bf8a94c071a0db2f6f9f2c12d2f5100b3dadd85` 的 HA 引擎、绑定 USB、数据恢复及兼容 IPC。V1.4.1 核对三组件签名组合、释放后的前代补验及可验证安全拔除状态。 | [R8 历史实机验收](../../development/N3W_T1_OTA_V1_3_R8V13_14_FINAL_ACCEPTANCE_CLOSURE_20261127.md) 可定位历史升级、回滚和重启。新版 HA USB 执行器、IPC、验包和拔除护栏回归通过，实机拔除仍待本节验收。 |
| HA 提交后的后续单组件前代 | U13A 账本可提交，但原 Worker 只投影 Manager/Broker 接受组合。旧提交定向回归实证 HA 成功后下一笔会读取旧前代。修复在安装后或重试定时器中，用已提交签名 pin、原清单摘要、目标和实测三个镜像补记接受组合，旧格式保持兼容。 | 旧提交复现，5 个专项用例通过。包含延迟补记、阻止覆盖待投影的终态、同伴漂移拒绝、保留后续组合和旧记录兼容。全套 366 项定向通过。`EV-20261203-075`。 |
| 共享锁、只读状态和终态隔离 | 沿用宿主全局锁及各组件原事务账本。状态读数与接受组合修补分离，只有安装或恢复重试路径写接受组合。 | 三组件共享签名、IPC、重复提交、旧协议及真实恢复包入口通过定向验证。新提交精确 CI 待查。 |

新恢复 PYZ SHA-256 为 `289ad52f0466f22214cb7464a5b721782ee99e51bf2a4def62c8e62f8f1a2aba`，manifest SHA-256 为 `bbf8a3b85b4866147acf5584a7a5bb53c628e2054db6bb4d4d3f8c8d73f1d711`。对照备用 T1 实装的 R2 PYZ，只发现四个预期源码文件变化。整盘拔除实现、USB 观测、状态投影和命令分派在两版中逐字节一致。本轮单独拔除实机验证可沿用已装 R2 的对应代码，需核对当前 HA 终态账本、原绑定介质、无挂载及新旧执行器身份。

## USB 实机步骤

1. 从获准的备用机通道读取 R2 哈希、HA 事务、恢复责任、活动 OTA、原绑定 USB 是否在场、整盘可见挂载及拔除状态。保留事务摘要，私有设备值留在本机。
2. 仅在同一终态无恢复责任、唯一原绑定盘与文件系统匹配、无外部挂载时，使用精确事务摘要调用 `product-update homeassistant eject`。现有宿主入口负责内核整盘独占、刷盘、USB 移除和解绑取证。
3. 回读 `SAFE_TO_REMOVE`、同一终态和凭据，并核对 HA 状态页提示。与实测不一致时保留工具错误与只读样本，依原门禁诊断。物理拔盘由现场操作员在系统确认后处理。

## 修补提交的 CI 复核

`051ee767a901b52131386470ed8d5fa96a82d2f7` 最后一轮核对为 27 个工作流成功、2 个运行中。HA 恢复包 `source`、`exact-binding`，Manager A-to-B 四项，原生 ARM64 三组件构建和工件回下载，以及隔离 MQTT 均通过。复核从 GitHub 独立下载 HA 恢复工件 `15734243362`，验证外层 ZIP、源 SHA、13 个文件和与云端构建逐字节相同的恢复 PYZ。Fresh bootstrap deployable payload `47130926112`、M2 node auth board lab `47130925929` 在该快照仍运行。证据 `EV-20261203-076`。[HA 恢复包 CI](https://github.com/chrenguo-stack/HomeAssistant_Anti/actions/runs/47130926045) · [ARM64 CI](https://github.com/chrenguo-stack/HomeAssistant_Anti/actions/runs/47130926214) · [Manager CI](https://github.com/chrenguo-stack/HomeAssistant_Anti/actions/runs/47130925799)

实机验收先通过只读输出重新绑定备用 T1 的原盘和 HA 终态。现场拔除使用已装 R2 的验收入口，新提交的试验包未部署。

### 备用 T1 绑定 USB 拔除前预检

操作员回传的 R2 恢复包哈希匹配。当前 HA 事务 `6d0f36d1dfa8584477f2046bad5cb3ccf5458fea75b27da34a49c71e3758f102` 已到 `U13B_ROLLED_BACK / ROLLED_BACK`，恢复责任为 false，HA 正运行 `2026.10.4-5881590f`。既有 `U13A_COMMITTED` 是归档终态。T1 无活动账本或待处理意图，现行事务的绑定 USB 为 `OBSERVED`、`NO_MOUNT_SEEN`，拔除状态为 `EJECT_NOT_VERIFIED`。可进入绑定当前事务的宿主拔除入口，由入口独立核实整盘独占、刷盘和移除。证据 `EV-20261203-077`。

### 备用 T1 宿主安全弹出通过

2026-12-04（新加坡时间），操作员回传当前 HA 事务的弹出结果和随后执行的独立状态查询。弹出返回 `SAFE_TO_REMOVE`。只读状态确认 `usb_eject_state` 与 `media_state` 均为 `SAFE_TO_REMOVE`，绑定介质为 `NOT_OBSERVED`。设备解除后，挂载观测字段返回 `UNKNOWN`。当前账本仍为 `U13B_ROLLED_BACK / ROLLED_BACK`，`active_component=null`、`recovery_required=false`，HA 继续运行 `2026.10.4-5881590f`。独立归档终态仍为 `U13A_COMMITTED / COMMITTED`。

宿主整盘安全弹出通过，授权操作已执行。证据 `EV-20261204-001`。

### HA 页面与物理拔除通过

操作员确认在 HA「系统更新状态」看到「USB 可安全拔除」，随后从备用 T1 实际拔下绑定 USB。证据 `EV-20261204-002`。三组件源码复核与 HA 绑定 USB 实机验收均已收口。真实可信 HTTPS 渠道自动分发仍按操作员指示挂起，S1-06 整体出口待完成。
