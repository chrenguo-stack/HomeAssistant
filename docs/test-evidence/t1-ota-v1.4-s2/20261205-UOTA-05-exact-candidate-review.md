# UOTA-05 · Updater 精确候选与复核

2026-12-05（新加坡时间）。UOTA-04 入口归档 `e1cdc4f719956e148014f3cbcd4eb34ba27ee840`，候选源码 `80e45af247bf260c2bd54e51acb7689a93d7bdeb`，tree `10c01f2a890de26def8cee35bc26430c8458384d`。远端 main 为 `92e90cb2a71e30a7d429538009fce5984a324c4c`。S1 PR #12 保持开放草稿，head `a8fb3516e555db58ec5069eae4cac3ad481461e3`，base `36f9f344e7b2783cd65bad3add4b08abcd7dff78`。 [S2 执行计划 v1.2](../../development/N3W_T1_UPDATER_SIGNED_SELF_UPDATE_S2_STAGE_EXECUTION_PLAN_20261204.md#uota-05--精确-ci-与复核)

## 源码复核

| 路径 | 复核结果 |
| --- | --- |
| Updater 和业务签名 | 签名清单绑定前代 PYZ、候选精确摘要、检查器、原始载荷和兼容能力。业务信任与 Updater 使用不同的公钥。复核补齐业务信任文件的来源和最低序列校验，无效业务策略会被拒绝。 |
| 独立底座与包成员 | 普通恢复包明确为 13 个载荷加一份清单。12 个非 PYZ 载荷沿用精确前代文件。独立底座、独立恢复 service 和 timer 使用单独的归档及清单，受到初装绑定。 |
| 持久水位与槽位 | 授权绑定清单和前代。候选槽位只有同步目录后才可写入认领记录。复核补齐上次改名可见、目录同步失败时的重试。高水位在候选运行前落盘，旧版不重复接受。 |
| 切换、回退与旧协议 | 固定入口持有切换责任。候选与前代必须通过槽位身份、守卫、只读业务状态和旧 IPC 回执检查。已经发布但尚不能确认持久的终态返回失败。旧 Manager 业务账本保持原字节。 |
| 实机前代 | 隔离漂移检查的精确前代为 `a69df434ad706eabfb69784292d391d8ff76eb8f`（PYZ `7108e9b7c6a7017d38f18e1cc9645f9fd5d26bf83b8081e585253043fe606663`）。按原构建器重建归档 R2 `0a70f10298f5ed333744d45dabfc0615bba74db7`（PYZ `5be82d4e9868fbcfc7ef63c991c06152c43ae6e227b4ce9dc036d25f3e756c28`），其 Manager 恢复能力存在，试运行准备和 Manager 目标验收能力均返回参数不支持。UOTA-06 必须先核对实装字节和能力。若一致，直升写入保持阻塞，先另行绑定受控迁移路径。 |

前代按各自源码中的构建器重建。当前构建器包含新增模块，直接让它读取旧树会生成不同的前代 PYZ，回验器会拒绝该混绑。两个实验签名密钥仅在临时目录生成，归档包含公开验证数据，签名用途为 `ephemeral-ci-only`，有效期一小时。

## 本地复核

- 206 项定向检查通过，包含签名、切换、注册信任和业务合同。另有 1 项冻结 HA 工件用例交给同提交 HA 专用作业。
- 候选的六个断网容器场景通过，使用真实进程、继承的 Unix 监听 FD 和 Manager 的旧 IPC 回执。四个相关 systemd 单元完成语法核验。
- 普通候选和独立底座各重建两次，目录内容及确定性 ZIP 分别一致。本地合成传输 ZIP 验证仅用于复测工作流工具，使用占位 ID，GitHub 原件使用独立 Runner 和实际工件 ID 回验。

## GitHub Actions 和工件

| 检查 | 同提交作业 |
| --- | --- |
| Updater 源码和精确构建 | 通过。 [构建作业 145186202837](https://github.com/chrenguo-stack/HomeAssistant_Anti/actions/runs/47374589266/job/145186202837) |
| Updater 原始 ZIP 回下载和独立签名隔离核验 | 通过。 [回验作业 145187218419](https://github.com/chrenguo-stack/HomeAssistant_Anti/actions/runs/47374589266/job/145187218419) |
| 冻结 HA 工件和签名业务合同 | 通过。同提交下载并检验冻结工件 `13391983948`，覆盖本地需要工件的签名测试。 [HA 精确绑定 145187137336](https://github.com/chrenguo-stack/HomeAssistant_Anti/actions/runs/47374660380/job/145187137336) |
| Manager A→B 原工作流 | 源码、KF-144 精确兼容作业通过。A→B 精确包作业未能取得旧上游工件 `13319777217`，同一 run 的冻结 Pre-U1 显示跳过。直接从原仓库查询该工件得 404，原始 run 的工件列表为空。 [源码](https://github.com/chrenguo-stack/HomeAssistant_Anti/actions/runs/47374660411/job/145186472713) · [KF-144](https://github.com/chrenguo-stack/HomeAssistant_Anti/actions/runs/47374660411/job/145187387391) · [精确包作业](https://github.com/chrenguo-stack/HomeAssistant_Anti/actions/runs/47374660411/job/145187387531) · [跳过的 Pre-U1](https://github.com/chrenguo-stack/HomeAssistant_Anti/actions/runs/47374660411/job/145187603373) |
| 冻结 Manager Pre-U1 补验 | 通过。Runner 核对 S1 切片的源 run、提交、外层长度和 SHA-256，再用同一 S2 候选执行冻结事务模拟。 [补验作业 145190976640](https://github.com/chrenguo-stack/HomeAssistant_Anti/actions/runs/47375956266/job/145190976640) |
| S1 三服务连通性 | 通过。在同一候选源码上重建恢复包，运行真实 Manager、HA 与 Broker 的隔离 MQTT 测试，重验自然消息和取证探针互不干扰。 [隔离作业 145190977449](https://github.com/chrenguo-stack/HomeAssistant_Anti/actions/runs/47375956266/job/145190977449) |

云实例另经 GitHub 连接器回下载两份原始 ZIP，复算外层和内层 SHA-256，核对 CRC、成员清单及全部 payload，与本地重建的内层候选和底座逐字节比对。用回执内的实验公钥独立验证签名。

| 工件 | 绑定 |
| --- | --- |
| Actions 候选原始 ZIP | `15860198124`，211,214 字节，`1871eaf5b1ea3a52d2ecf2e85a4210b812ed6759f5a42dfc58e9d17a94c431ce`。 [原件](https://github.com/chrenguo-stack/HomeAssistant_Anti/actions/runs/47374589266/artifacts/15860198124) |
| Actions 独立验签回执 ZIP | `15861921743`，2,093 字节，`3ff36406e366795fc319c049674014f0ca7c199894236e69811806d75618702e`。 [回执](https://github.com/chrenguo-stack/HomeAssistant_Anti/actions/runs/47374589266/artifacts/15861921743) |
| 同提交 HA 恢复安装 ZIP | `15860657560`，199,799 字节，`b108c4199d60c76c06d59aac3003cc593c505175aab3fcd95fd5b07b36d57695`。经连接器取回原始 ZIP，13 个载荷和清单匹配本地重建。 [HA 恢复安装包](https://github.com/chrenguo-stack/HomeAssistant_Anti/actions/runs/47374660380/artifacts/15860657560) |
| 普通恢复内层 ZIP | `a68b2f6a572b8287a07318e18fb69a3633ed70e66528c40bc5d6975aa2820f1b` |
| 普通恢复清单 | `814cdeb50697cb488f3b47bb3e4903d3729bf9b05e7d36c5440b98754f31d6cf` |
| 候选 PYZ | `3f3d275d7e2839fe29d06ce4b69603d2a60339ad0768fce4357cb32d3db8fa05` |
| 独立底座内层 ZIP | `83a469085a263adbba3f178932e3ade4fbafd26609f7b9ccf8aabb77fee9a9c2` |
| 独立底座清单 | `65dd3db1ca66434ecf8fbfd9898841d9f758567a2799724d2455c935072e3bf5` |
| 固定入口 PYZ | `5be405c104cd1c72aaf21ab788666ceec77b10eca15fbe29d8776bb2e8b09e26` |
| 实验签名清单 | `329f2904a9465b687b928db2cea77fb1763aa4684d3ce09180350efd3be60750`。独立签名仅绑定实验试运行，生产签名与授权留给发布流程。 |

候选源树的 Manager 客户端、HA 自定义组件和生产三服务配置与 S1 收口源码无差异。补跑使用验证提交 `b57003f2d0e45a8e879de67e9cdd55d5b6786022`，其工作流显式检出候选 `80e45af247bf260c2bd54e51acb7689a93d7bdeb` 并逐项核对 tree。Manager 使用 S1 收口采用的冻结切片 `15830168737`，按原始长度、SHA-256 和 S1 源 run 复验。首次验证提交把 Manager 临时目录设在不支持 runner 上下文的作业环境中，GitHub 未启动作业。已将目录设置移到实际运行的步骤。 [首次补跑](https://github.com/chrenguo-stack/HomeAssistant_Anti/actions/runs/47375713774)

UOTA-05 的候选证据收口，原 Manager 上游 ZIP 缺失保留在台账。UOTA-06 可进入只读预检。实际写入、签名与授权需要绑定现场前代、受控迁移路径和精确候选。

`TEST_EVIDENCE_IDS=EV-20261205-004,EV-20261205-005,EV-20261205-006,EV-20261205-007,EV-20261205-008,EV-20261205-009`
