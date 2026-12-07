# S1-05 HA/Broker 定向契约验证

S1-04 源码级出口证据为 EV-20261201-029。S1-05 从 PR #12 的 `15aa8300f01cfc2de6a305fa4b4a78fea66153c2` 接续。

## Broker 准备拒绝与已接受的安装失败

源码 `f09f8e1aec251f1f91208f83f1796dd5acc3864f`，tree `f346b55bb66cb53dede92cf3cd33c96780f1f85b`。

- Broker 的 PREPARE 结果和状态区分 `B2R_PREPARE_REJECTED` 与 `B10B_ROLLED_BACK`。容量不足、摘要不匹配、装载出错，以及 B1/B2 中断都产生前者。准备未认领即遇到无效清单、本地签名拒绝或锁忙时，调用返回 `PREPARE_REJECTED`，无需新建账本记录。CLI 返回非零退出码，脱敏原因保存在响应中。
- 已持久化的准备拒绝记录不含 INSTALL 授权，也没有停服、恢复数据或目标写入。共享锁将该 Broker 记录判为已结束的准备。之后的新准备会归档原记录并获得新的事务标识。已有合法历史回滚记录继续可读。
- INSTALL 阶段的恢复要求账本已记录授权认领、消费和有效摘要。安装接受后，停服后的空间不足仍恢复旧版并写 `ROLLED_BACK`。伪造阶段但缺少持久授权摘要的记录不会触发恢复写入。
- 启动与定时接管保留原有 HA/Broker 分派。后续检查点处理持久三值验收、组合重核，以及相应的持续补验。此检查点使用隔离宿主模拟。

126 项 Broker 与签名定向测试通过。初次定向回归有 1 项断言需要与已有 `signed_release_` 错误码前缀对齐。最终完整源码回归涵盖 28 个文件，618 项通过、1 项冻结 HA 工件用例在本地跳过。证据为 EV-20261201-030。

## Broker 准备拒绝的精确包 CI

验证 head `983583df1d5933c1803f612c2cb7ec2f7ecc63c1`，tree `e4696f249e894c23008d0aadf34ee68c8974f390`。源码和测试与本地通过的 `f09f8e1aec251f1f91208f83f1796dd5acc3864f` 一致。

- Manager 的 source、exact-manager-slice、KF-144 successor package 和 pre-U1 V2 simulation 均通过。[Manager A-to-B](https://github.com/chrenguo-stack/HomeAssistant_Anti/actions/runs/46655725764)
- HA 的 source 和 exact-binding 均通过，冻结工件用例在 exact-binding 中通过。独立 HA exact-artifact 作业跳过。[HA target-binding](https://github.com/chrenguo-stack/HomeAssistant_Anti/actions/runs/46655726090) · [独立 HA exact-artifact](https://github.com/chrenguo-stack/HomeAssistant_Anti/actions/runs/46655726002)
- 当前权威、仓库安全、快速源码与精确闭环、部署门禁检查通过。本地从两种 Manager CI 模块清单构建的独立 pyz 都验证了 Broker 无效清单返回 `PREPARE_REJECTED`。作业编号和工件摘要由 EV-20261201-031 归档。

S1-05 接续 Broker 持久三值验收和安装前的完整组合重核。

## Broker 三值验收与停服前组合重核

源码 `7a90a046b2260e81ec3140f42c37d9cbcec3f747`，tree `5566b5f339ad1ecd0710ab596e009c7581f64eb9`。定向回归 147 项通过。完整源码回归覆盖 29 个文件，639 项通过，1 项冻结 HA 工件用例在本地跳过。证据为 EV-20261201-032。

- B8 每次先持久化尝试次数和下一次允许时间。三次默认尝试的间隔为 300 秒，保留原有约十分钟的启动就绪窗口。目标证据暂不可用时保留当前运行和数据，由恢复入口继续取证。明确失败或耗尽目标验收预算时恢复旧版。通过结果与 COMMITTED 原子写入。
- 正向 MQTT 验收读取正式 Manager 和 HA 的当前认证连接证据。TLS/SNI、匿名访问和无效认证使用独立标识的只读 CONNECT 探针。TCP/TLS 测试覆盖隔离客户端 ID、缺少正式连接、证据不足时仍以明确漂移为准，及验收报告不含凭据。正式消息从 Manager 经 Broker 到 HA 的端到端收数仍待验。
- INSTALL 核对当前 Broker 前代和 peer 的镜像 ID、运行契约、平台、绑定方式、A1 硬约束及卷清单，并确认恢复分派已就绪。之后重新验证本地签名材料、目标、授权、兼容性、恢复点和备份容量。模拟签名用例禁用网络，逐项验证漂移或材料缺失在停服和消费授权之前拒绝。
- 测试覆盖跨进程续验、取证进程中断时尝试不会重置、旧版恢复后既有目标写入按恢复契约处理，以及已提交组件及其数据保护。本地用例使用模拟宿主和本机回环协议夹具。

精确包 CI 待验证。此检查点尚未覆盖 Broker 旧版启动后的持续补验、HA 的剩余 S1-05 条目和真实设备。

## Broker 三值验收和组合重核的精确包 CI

验证 head `98128090b65c8c838cebae25a85bb6ddee713936`，tree `aa802ad7a70f48aaa6a09f60c30e826a49c92248`。产品源码、测试和工作流与本地通过的 `7a90a046b2260e81ec3140f42c37d9cbcec3f747` 一致。

- Manager source、exact-manager-slice、KF-144 successor package 和 pre-U1 V2 simulation 通过。[Manager A-to-B](https://github.com/chrenguo-stack/HomeAssistant_Anti/actions/runs/46662421655)
- HA source 和 exact-binding 通过，冻结工件用例在 exact-binding 中执行。独立 HA exact-artifact 作业跳过。[HA target-binding](https://github.com/chrenguo-stack/HomeAssistant_Anti/actions/runs/46662421558) · [独立 HA exact-artifact](https://github.com/chrenguo-stack/HomeAssistant_Anti/actions/runs/46662421519)
- 当前权威、仓库安全、快速源码与精确闭环、部署门禁通过。运行编号、作业编号和工件摘要归档在 EV-20261201-033。

S1-05 下一步是 Broker 恢复前代之后的持续补验。正式消息的端到端收数、剩余 HA 工作和实机流程仍待验。

## Broker 回滚后的前代持续补验

源码 `dadbeedb10f4cc32ae0a689dbef624dce20036b9`，tree `f9864248924f2c2ab1999b16f740014660dbd7ec`。定向回归 154 项通过。完整源码回归覆盖 29 个文件，646 项通过，1 项冻结 HA 工件用例在本地跳过。证据为 EV-20261201-034。

- B9 在镜像绑定和数据恢复完成后持久化启动及验收检查点。定时或开机入口从该检查点继续。证据暂缺保持 `RECOVERING`，补验无累计次数或固定时限，期间保留现有服务、恢复目录和已消费授权。
- 旧版正在运行时可在新进程中只读取证。模拟启动调用完成后进程中断、连续 12 次定时取证失败、旧版恢复后产生新数据及历史 B9 账本，均验证了停服和恢复不重放，当前数据目录及新数据保留。
- 同一启动周期已启动后又停止时保持待复核。模拟主机重启后，确认恢复目录与前代身份后，使用现有一次性启动许可启动已经恢复的前代。数据根目录替换、peer 运行漂移，或部分启动时发现 Broker 身份不符，均阻止验收完成及补验路径的系统变更。
- 当前代运行身份、peer 和健康证据通过时，原子保存 `ROLLED_BACK` 与 `PASS`。此阶段测试使用模拟宿主和实际恢复 CLI 分派，精确包 CI 待验证。

首次定向运行的两处既有模拟断言需要对齐。一处将健康缺失持续注入到回滚后的观测，另一处在停止状态将 legacy-static 错报成 dynamic。修正夹具后定向及完整源码回归通过。正式消息端到端收数、剩余 HA 条目和物理设备流程仍待验。

## Broker 回滚后持续补验的精确包 CI

验证 head `faec745e2d587c007030197121d347b652d9db8c`，tree `bd08131b140ec5edcf74f0d111f3a5d4b237dcc1`。产品源码、测试和工作流与本地通过的 `dadbeedb10f4cc32ae0a689dbef624dce20036b9` 一致。

- Manager 的 source、exact-manager-slice、KF-144 successor package 和 pre-U1 V2 simulation 通过。[Manager A-to-B](https://github.com/chrenguo-stack/HomeAssistant_Anti/actions/runs/46666316504)
- HA 的 source 和 exact-binding 通过，冻结工件用例在 exact-binding 中执行。独立 HA exact-artifact 作业跳过。[HA target-binding](https://github.com/chrenguo-stack/HomeAssistant_Anti/actions/runs/46666317944) · [独立 HA exact-artifact](https://github.com/chrenguo-stack/HomeAssistant_Anti/actions/runs/46666317262)
- 当前权威、仓库安全、快速源码与精确闭环、部署门禁和 Broker ingress guard 通过。作业编号和工件摘要由 EV-20261201-035 归档。

S1-05 接续正式消息链路与探针非干扰的源码级验证。物理重启及剩余 HA 条目仍待验。

## Broker 正式 MQTT 消息和 OTA 探针非干扰

源码 `58c91a92476499850a75c9194774ddb699faf76d`，tree `52766f6c1467b5bfd31758375235c65cabd0b3c6`。定向回归 186 项通过。完整源码回归覆盖 29 个文件，649 项通过，1 项冻结 HA 工件用例在本地跳过。源码回归 head 为 `3e2a66a0af5381ddbb7a05475ee1af997a7786a9`，之后仅修改隔离测试和工作流，产品源码及相关源码回归测试一致。

- Broker 使用现有 HA 只读监控收据，匹配 Manager 回放库的节点、启动会话、序列和时间。取证只接受绑定的 Manager、Broker、HA 实例都启动之后的新鲜消息。留存验收摘要，读取时无需以正式身份建立新连接。
- 启动 INSTALL 前要求前代有自然遥测证据，缺证据时保留 B3 和未消费授权。目标侧只有其他验收通过且自然消息收据匹配才提交。恢复前代后，缺自然证据时继续补验，保留服务和数据。
- 隔离运行用正式应用代码、回环 Mosquitto 和 HA Recorder 夹具，对比两条正式遥测、两端连接事件、retained 消息和 Recorder 记录。OTA TLS/SNI 和负向认证探针每次使用独立标识，仅发送 CONNECT 所需流量。独立启动就绪程序的历史身份策略未纳入本次 OTA 探针结论。

本地首次隔离运行因测试 CA 权限停止，随后固定公有测试证书的读取权限。第二次运行已通过 Broker 认证就绪，宿主 Docker 在启动 HA 网络检查容器时超时。隔离环境故障归档为 EV-20261201-036，源码结果归档为 EV-20261201-037。完整三服务通过及 Recorder 证据以隔离运行 CI 为准。

## Broker 正式 MQTT 和探针非干扰的隔离运行与精确包 CI

验证 head `a581c530810d34c48d016ad385a31782e34c0b8d`，tree `15568ac663a09de681d6eff48aaba5ffc173d68c`。产品源码、测试和工作流与 `58c91a92476499850a75c9194774ddb699faf76d` 一致。

- 隔离三服务运行通过。真实 Manager 通过 TLS 将模拟节点输入转发到真实 Mosquitto 2.1.4，HA 2026.10.0 通过正式连接收到自然遥测。HA 收据与 Manager 回放游标匹配，并在 Recorder 中观察到同一传感器的 24.5 和 25.5 两条记录。[隔离运行 CI](https://github.com/chrenguo-stack/HomeAssistant_Anti/actions/runs/46673148556)
- 四种 OTA 探针各运行三次。正式 Manager 与 HA 的连接和断开计数保持一致，既有 retained 样本及 Recorder 历史在探针运行后保持原值。后续正式遥测仍按预期更新 retained 与历史。Broker 未记录探针 PUBLISH 或 SUBSCRIBE。
- Manager 四个精确包相关作业和 HA source、exact-binding 均通过。冻结 HA 工件在 exact-binding 中验证，独立 HA exact-artifact 跳过。[Manager A-to-B](https://github.com/chrenguo-stack/HomeAssistant_Anti/actions/runs/46673148613) · [HA target-binding](https://github.com/chrenguo-stack/HomeAssistant_Anti/actions/runs/46673148773)
- 本地重试在已加载 HA 镜像后仍超时于独立的 HA 共享网络容器预检，停止该节点的本地重试。完整结论以 GitHub 隔离运行和精确包记录为准。独立系统启动就绪程序仍使用 HA 配置的客户端 ID，其就绪探测在 HA 启动前执行，当前非干扰结论覆盖已有正式会话时运行的 OTA 验收探针。

本轮未接入 T1、板卡或 USB。S1-05 的下一项为 HA 离线 INSTALL 重核及恢复后持续补验。

## HA 离线 INSTALL 重核和回滚后持续补验

源码 `4e03b72598009ba2646306fea5698c19133ba6c6`，tree `18dbbba7d77f96cd5fe10444ff6ab5f96cb7b4c3`。定向回归 237 项通过。完整源码回归覆盖 29 个文件，651 项通过，1 项冻结 HA 工件用例在本地跳过。证据为 EV-20261201-039。

- INSTALL 沿用本地受保护签名材料、原始恢复介质身份、目标及前代归档、备份和容量检查。停服前最后一次边界再次核对本地签名与过期时间、安装授权、三组件当前身份以及恢复执行器。发现签名或 peer 漂移时退回 U4，未停服、未认领授权。
- 写入已验证备份后，在消费授权、释放前代镜像前再次读取本地签名与有效期。使用测试签名包并禁用网络连接验证了成功安装，以及停服后签名变化时恢复前代且授权保持未消费。此处保护要求同样适用于只容纳一个 HA 镜像的容量模式。
- 镜像、绑定与数据已恢复后，HA 持久化健康补验检查点。启动和定时分派跨进程复用此检查点，无累计次数或固定时限。测试连续 12 次缺证据、模拟重启、原始介质不可用，以及旧镜像仍在而释放中断。持续补验不重放停服、数据交换、还原介质、镜像加载或授权。
- 已发布恢复目录的身份和现有新数据保持。缺少运行、监控或受保护数据证据时保持待补验。已明确的受保护数据漂移进入待复核。确认旧版健康后才终态化。
- 从锁定源码构建的隔离恢复 pyz 核对了 INSTALL、开机守卫与定时接管三个命令入口。

一次中间定向回归发现测试夹具未接受已有的空故障参数。修正后定向与完整源码回归通过。精确包 CI 待校验。测试使用隔离模拟介质和宿主，物理 T1、板卡、USB 及断电流程仍待验。

## HA 离线重核和旧版补验的精确包 CI

验证 head `9e2dd5abb51ec8e2f15a4c833d461f2f73aca26e`，tree `4e4248337b5351b479a21d0398fd87e05d4fb91f`。此验证 head 的源码、测试和工作流与 `4e03b72598009ba2646306fea5698c19133ba6c6` 一致。

- HA source 与 exact-binding 通过，冻结 HA 工件由 exact-binding 验证，独立 HA exact-artifact 作业跳过。[HA target-binding](https://github.com/chrenguo-stack/HomeAssistant_Anti/actions/runs/46677824705)
- Manager source、exact-manager-slice、KF-144 successor package 和 pre-U1 V2 simulation 通过。[Manager A-to-B](https://github.com/chrenguo-stack/HomeAssistant_Anti/actions/runs/46677824547)
- 正式 MQTT 隔离三服务复验、当前权威、仓库安全、快速源码和精确闭环、部署门禁和 Broker 入口检查通过。作业和工件摘要归档为 EV-20261201-040。[MQTT 隔离运行](https://github.com/chrenguo-stack/HomeAssistant_Anti/actions/runs/46677824668)

后续在 S1-05 核对源码级出口条件和证据。物理介质、真实重启及断电仍待单独验证。

## S1-05 源码级出口复核

结论为 **BLOCKED**。复核绑定 PR #12 的 `5b43ef02871a884fc7b945d0eb9bbf2b84ac6091` 和 tree `b0b20f18acbf00ef5a4ba8be540042d5d9170591`。计划 1.24 引用的 V1.4.1 架构 `efd9865e34d16a748b079d99735e72054912a9e0` 与实施分支的架构文件 blob 一致。产品源码 `4e03b72598009ba2646306fea5698c19133ba6c6`、已通过精确包 CI 的 `9e2dd5abb51ec8e2f15a4c833d461f2f73aca26e` 和复核 head 的代码、测试、工作流及部署文件一致。

| 出口条件 | 复核结果 | 证据 |
|---|---|---|
| Broker 准备拒绝与已接受安装失败分离 | 已覆盖。准备拒绝保持未接受、未停服、未消费授权 | EV-20261201-030、EV-20261201-031 |
| 三值验收、跨进程预算与已提交终态保护 | 持久状态、目标预算、明确失败回滚和已提交事务保护已覆盖。启动期 HTTP 分类仍挡出口 | EV-20261201-032、EV-20261201-033、EV-20261201-041 |
| Broker 和 HA 离线重核 | 本机签名、目标、前代与其他组件身份、执行器、授权、恢复点与容量已有定向证据。完整材料可离线准入，已知漂移在相应破坏性边界前拒绝 | EV-20261201-032、EV-20261201-033、EV-20261201-039、EV-20261201-040 |
| 旧版持续补验及已提交数据保护 | 定时与启动分派可跨进程续验。既有恢复点、授权和旧版新数据保留。Broker 静默时的业务等效证据仍未接入 | EV-20261201-029、EV-20261201-034、EV-20261201-035、EV-20261201-039、EV-20261201-040 |
| 自然收数和探针非干扰 | 隔离三服务证明 Broker OTA 探针未改写 retained 和 Recorder，正式连接保持。静默替代及自然证据优先规则仍挡出口 | EV-20261201-036～EV-20261201-038、EV-20261201-041 |

复核命中三处架构差异。

1. **Broker 静默取证**。V1.4.1 §6.2、§6.3 要求静默时采用停服前已确认可用的等效自检。`LocalHost.observe_broker_monitoring` 只读自然收据，`BrokerOtaEngine` 在准入、目标验收与旧版补验均无等效分支。定向用例证明，缺自然收据时 INSTALL 停在 B3 且授权未消费，目标返回 `EVIDENCE_UNAVAILABLE`，已恢复的前代继续补验。现有安全拒绝保留，静默环境尚缺产品路径。
2. **Broker 启动期 HTTP 分类**。V1.4.1 §5 的三值验收要求排除尚未就绪。用完整的其他有效证据调用 `evaluate_broker_acceptance`，HTTP 未响应给出 `EVIDENCE_UNAVAILABLE`，响应 503 则立即给出 `PROVEN_FAIL`，唯一失败项为 `application_and_peer_continuity`。此复现使用模拟 HTTP 返回值。暂时不可用需保留目标补验预算，独立身份漂移仍须保留明确失败。
3. **HA 自然证据后的主动自检**。V1.4.1 §6.3 规定已有合格自然证据时不追加发包。`LocalHaAcceptanceObserver.capture_baseline` 在自然摘要已合格并提供自检执行器时仍调用一次主动自检。定向用例及合格摘要的独立复现都确认此调用。现有 HA 静默等效路径和自然优先的运行时取证继续作为回归基线。

复跑 92 项定向测试通过，114 项依选择表达式未选中。12 条证据 EV-20261201-029～EV-20261201-040 的提交、树和已记录的作业范围已校对。冻结 HA 工件由 target-binding 验证，独立 exact-artifact 作业仍记为跳过。BOTA-09.2 与 HA R8 仅承接其历史版本和授权范围内的物理及恢复证据。现有隔离结果覆盖 OTA 验收探针。系统服务启动前的历史就绪辅助程序仍从 HA 配置读取客户端 ID，其在已有正式会话时的行为超出该隔离结论。

本次复核记录为 EV-20261201-041。继续在 S1-05 修补证据及验收差异，之后重新执行源码级出口复核。物理介质、重启、断电和生产发布保持单独授权状态。
