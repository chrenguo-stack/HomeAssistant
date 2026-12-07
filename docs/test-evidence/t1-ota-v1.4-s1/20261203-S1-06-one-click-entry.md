# S1-06 签名候选自动准备与一次点击

2026-12-03（新加坡时间）。本页归档 [PR #12](https://github.com/chrenguo-stack/HomeAssistant_Anti/pull/12) 的软件验证。实施源码为 `1970009891f639d7e6221dcce5809001e2c8acd1`，tree 为 `cbbc20a6994348e6d8d6af2bd92a602ed88c3219`。进场时远端 main 为 `92e90cb2a71e30a7d429538009fce5984a324c4c`，PR 和实施分支均为交接提交 `04ba698476d7c88719fe9d73ee338fc8aae2affd`。

| 项目 | 已验证行为 |
| --- | --- |
| 发布到宿主 | 复用 V1.3 HTTPS 传输约束和 S1-02 Ed25519 单组件合同。宿主按独立批准的清单摘要定位发布，核对已接受及实测前代，验证兼容性、容量、包大小、SHA-256 和便携镜像身份，落盘后才发布可用候选。测试从无候选、无事务账本的目录开始。 |
| 一次点击 | HA 为 Manager 和 Broker 各发布一个「升级」入口，撤去旧分步按钮。从现有 IPC 投递一次，后台获取事务授权并调用原单组件执行器。已缓存的候选断网仍可执行。重复投递返回同一意图的接收结果。 |
| 拒绝 | 无效签名、包摘要不符和前代不匹配均未发布候选。已存在活动事务时拒绝新意图。批准撤回后拦截安装，Broker 已准备的精确 B3 会被标记为准备拒绝，仍保留前代。 |
| 中断和结果 | Manager 在授权前、授权消费后及提交后分别模拟中断。宿主自动续办或恢复前代，已提交事务不重放。Broker 在持久 B3 后续办同一事务。两组件分别验证健康提交和自动回滚，其他组件镜像 ID 保持一致。提交后的组合投影来自原账本和实际三组件身份。 |
| 兼容与打包 | 旧 IPC 分步兼容测试、HA 签名下载、绑定 USB、宿主恢复和只读状态参与回归。恢复包中的定时单元可在只有批准文件时启动。 |

隔离用例使用临时 Ed25519 密钥、合成 ARM64 镜像归档、模拟 HTTPS 响应及宿主适配器。没有访问实机、USB 或生产环境。

## 本地检查

- 宿主定向回归 460 通过、1 跳过。组装测试在实现提交后运行。Cloud VM 的 Docker CLI 位于 `/usr/local/bin/docker`，测试适配到已管理的本机 socket。HA 目录权限测试按 CI 的 `umask 022` 运行。
- Manager 全量 1563 通过、1 跳过。Ruff、受影响 Python 模块编译、`git diff --check` 和公开仓库扫描通过。
- 14 个入口场景包含正常、回滚、各阶段中断、权限撤回、并发和拒绝，覆盖 Manager/Broker，并以原执行器账本验证终态。

## HA 系统更新卡

入口复核发现原卡片在事务终止后只显示「空闲」。本次补齐排队、升级、恢复、成功、已回滚和未启动等文案，读取原宿主状态及意图结果。结果待核对有独立文案。已确认的拔盘提示继续按观测时间到期，状态卡无控制主题。

`EV-20261203-003` 绑定显示修复源码 `ca9e3b3bab1f416f4de5a460b01f62daaed2065d`，tree `1b2c8f45fe932f10186b651f1db30d6e9a41841f`。Manager 全量 1571 通过、1 跳过。Ruff 通过。使用 Jinja2 3.1.6 实际渲染八种消息，覆盖接口不可用、终态、排队、恢复、可拔确认及过时确认。

## 源码与工件绑定

| 工件 | 经核对的绑定 |
| --- | --- |
| 本地恢复包 | 以上源码提交。manifest SHA-256 `a1fbeabe06f4dca9b9b0ea6f2b53ff6eb18c4f4258595ec7152868f00407d452`，`ha-recovery.pyz` SHA-256 `8de14e2e5a63ce382dfa340e6c3d2196e36a16a64604a50a05dd6301aa50eb99`。隔离 Python 启动检查与定时单元检查通过。 |
| 修复版 Manager 镜像 | 待当前实现对应的精确 ARM64 CI 产出。历史 Manager A-to-B 的目标仍属于各自的旧输入。 |
| 测试渠道和设备批准 | GitHub Releases 查询为空。尚缺可信测试发布入口、与实际修复版 Manager 或 Broker 归档绑定的签名清单，以及对应测试 T1 前代和宿主批准记录。合同中规定的宿主本地批准由发布方提供，普通用户仅执行一次「升级」。 |

入口的隔离验证记录为 `EV-20261203-002`。S1-06 软件出口需补齐精确 GitHub CI、工件与渠道绑定，随后按交接要求做三组件整体复核。实机验证需要以整体复核通过和对应测试授权为前提。

## 精确 CI 与测试渠道停点

精确候选提交为 `ea6023e2ca7cfe4ce76bb8fc530a46e0b3ecf897`，tree 为 `70c296d0c645224872d488e6fe62f0a0ae4bfdb6`。草稿 PR 保留在该提交，本节另行归档，避免中断以该提交运行的构建。

| 检查 | 已核对结果 |
| --- | --- |
| 回环 HTTPS | 用真实本机 TLS 连接读取受信任 CA 和签名样本，验证精确归档。拒绝不受信任证书及 HTTP 重定向。在同一进程临时设置监听端口。证书、私钥和样本均为隔离试验输入。 |
| [HA 恢复包](https://github.com/chrenguo-stack/HomeAssistant_Anti/actions/runs/46998682005) | `source` 和 `exact-binding` 成功。独立下载 [工件 15668197273](https://github.com/chrenguo-stack/HomeAssistant_Anti/actions/runs/46998682005/artifacts/15668197273)，复算 ZIP、manifest、PYZ 和 13 个包内文件摘要，核对精确源码与定时器条件。隔离 Python 能报告 Manager 恢复能力。 |
| [Manager CI](https://github.com/chrenguo-stack/HomeAssistant_Anti/actions/runs/46998681964) | 当前候选的常规 Manager CI 已通过。公开仓库扫描和 Fast Source / Exact Closure 合同检查通过。 |
| [Manager A-to-B](https://github.com/chrenguo-stack/HomeAssistant_Anti/actions/runs/46998681846) | 源码、旧目标 slice 和 KF-144 工件步骤已通过。最后核对时 `pre-u1-v2-simulation` 正在执行。旧镜像仍按原工件绑定。 |
| [精确 ARM64 构建](https://github.com/chrenguo-stack/HomeAssistant_Anti/actions/runs/46998769731) | 当前 Manager 镜像构建和镜像内构造器验证已通过。最后核对时在解析外部 ARM64 同伴镜像，三镜像归档上传仍在等待。 |

恢复包 ZIP SHA-256 为 `ea102ac8ea3f91c89db2465b24bb2764d040c5eeea813c3c567069c038e71aff`。manifest SHA-256 为 `0d0fef682a6752d25a026bf55162b8ea6027f50453449c1ffb27cdcc6481be99`。PYZ SHA-256 为 `8de14e2e5a63ce382dfa340e6c3d2196e36a16a64604a50a05dd6301aa50eb99`。

本次停在 S1-06 精确候选与测试渠道绑定。仍需当前 Manager 镜像归档及其身份、用于真实候选的可信测试渠道、签名清单和宿主批准所用的测试前代基线。完成后依交接顺序开展三组件整体复核，再进入对应授权的 T1 验收。S1-07 尚未开始。

`TEST_EVIDENCE_IDS=EV-20261203-002,EV-20261203-003,EV-20261203-004,EV-20261203-005,EV-20261203-006`

## CI 产物交付恢复

上次 [精确 ARM64 CI](https://github.com/chrenguo-stack/HomeAssistant_Anti/actions/runs/46998769731) 最终在 HA MQTT 启动测试中失败。HA 容器退出码为 135，未报告 OOM，Manager 构建和镜像内构造器检查已通过。由于全套上传在 HA 测试之后，运行没有可下载工件。Manager A-to-B 的四个作业已通过。详见 `EV-20261203-007`。

修订在原生 ARM64 上执行同一完整三组件检查。Manager 镜像和同一源码生成的恢复包组成独立验证工件，在外部镜像和 HA 检查之前上传。CI 回下载比对镜像大小、摘要、全包 SHA-256、恢复清单源码字段，并执行只读恢复能力探测。工件保留 30 天。单组件资料包为验证准备输入，进入指定 T1 前还需匹配的签名发布与前代批准。工作流与本地合同测试证据为 `EV-20261203-008`。

## 已回下载的 Manager 验证文件

[下载 ZIP](https://github.com/chrenguo-stack/HomeAssistant_Anti/actions/runs/47000671087/artifacts/15669841047) · [Actions 运行备选入口](https://github.com/chrenguo-stack/HomeAssistant_Anti/actions/runs/47000671087)。GitHub 工件 15669841047 绑定源码 `592bdeb15b49d45c8181e84972dae7587dad2a75`，大小 62,682,077 字节，保留至新加坡时间 2027-01-02 08:09。使用已登录的 GitHub 下载。

| 项目 | 校验值 |
| --- | --- |
| ZIP SHA-256 | `7ecfb55c8b94e3a0b9d5688945c6ce483f63aeafdb4fa1892dd43eea6fdf3a72` |
| `manager-arm64.tar` SHA-256 | `bdce6ec84e1e81d3ba48d9d34445712fc125d9c6ee6c663188be98a10ec0294e` |
| Manager 镜像 | `local/greenhouse-manager:fresh-592bdeb15b49`，`linux/arm64`，镜像 ID `sha256:108bef2380f4ba27ce9a4134d79bc64554ed7a2681fc6dadfa3e2ead946e39f1` |
| `recovery/manifest.json` SHA-256 | `4d8241d71c1b5637c84b19425d001d61a42dffdca6f58b78183b4e27f805e6e8` |

ZIP 中含 `manager-arm64.tar`、`recovery/`、`binding.json` 和 `SHA256SUMS`。原生 ARM64 CI 从工件存储回下载并核对了全部校验值、两个包的源码绑定和恢复入口。GitHub 连接器另一次完整获取成功。本云端 CLI 的 Azure 下载重定向被拦截。交付采用有保留期的 GitHub 工件页及运行页链接。证据 `EV-20261203-009`。

## 三组件复核进展

源码对照使用 HA R8 精确提交 `8bf8a94c071a0db2f6f9f2c12d2f5100b3dadd85`、Broker BOTA09 精确提交 `dc64425087557fa3d6c3d9e099aa6ba9b8fa980b`。当前候选的 Manager、Broker、HA USB、IPC 和单组件签名合同定向回归共 399 项通过。

| 核对项 | 已核对的范围 |
| --- | --- |
| Manager | 普通用户动作通过现有 IPC、持久意图和事务锁分派到 Generic V2。安装时重核归档、前代和一次性授权。故障回滚、中断后终态对齐和重复投递参与回归。 |
| Broker | 复用原状态账本、安装健康检查与自恢复执行器。S1 的签名校验、准备拒绝、故障恢复和 A 成功后 B 失败保持 A 版本及新数据参与回归。 |
| HA | 保留 R8 的 USB、持久恢复和 `allow_read_only=True` 回滚护栏。旧 IPC 形态、介质绑定及宿主签名离线复核参与回归。后续组件需要与实测 HA 对应的已接受组合。源码中自动写入该组合的入口为 Manager/Broker 产品 Worker。用隔离样本复现旧组合记录被拒绝。连续迁移前必须核对可信记录如何随 HA 切换更新。 |
| 当前精确工件 | Manager 验证包已回下载核对。最后检查时完整原生 ARM64 流水线在拉取同伴镜像，Manager A-to-B 仍在执行。全链路结论待补充。 |

本 ZIP 用于验证准备。实机前须获得符合现有信任策略的签名发布、测试前代批准和具体备用 T1 基线。还需核对备用 T1 的当前 Manager 是否已提供一键控件。测试签名、设备基线与回滚材料齐备后，操作员使用交付文件即可开始获准的设备阶段。证据 `EV-20261203-010`。

## 原生 ARM64 CI 终态与备用 T1 操作手册

PR #12 的精确提交 `592bdeb15b49d45c8181e84972dae7587dad2a75` 的 29 个工作流均成功。原生 ARM64 三组件运行及上传后重核、Manager A-to-B 四项作业、HA 恢复包精确绑定均通过。原生三镜像工件 15669262507 的 ZIP SHA-256 为 `9f86b7ca118eda6ca8be2998cebfdc0890d266bf926acf220ddedc9219dc0969`。另从 GitHub 独立下载恢复工件 15670036644，核对 ZIP、manifest、13 个文件、源码字段和 Manager 恢复能力入口。证据 `EV-20261203-011`。[原生 ARM64 CI](https://github.com/chrenguo-stack/HomeAssistant_Anti/actions/runs/47000671087)

[备用 T1 实机操作手册](20261203-S1-06-spare-t1-manager-runbook.md) 提供下载、校验、上传、只读预检、授权后宿主安装与激活、签名候选、一次确认和终态验收。已核验七段 Shell 和 Python 只读探针语法。前代和签名尚未绑定，当前可执行至备用 T1 只读预检，实机写入待具体绑定后的授权。证据 `EV-20261203-012`。

## 备用 T1 只读预检与一键前代

操作员核对的 ZIP 和清单所列全部文件校验通过。备用 T1 为 ARM64，三组件使用动态绑定，无活动事务和已排队意图。Manager 账本为 COMMITTED，Broker 和 HA 为 ROLLED_BACK，两项 OTA 运行单元均 active。当前运行组合如下。

| 组件 | 当前镜像 | 实测镜像 ID |
| --- | --- | --- |
| Manager | `local/greenhouse-manager:fresh-1cae18039eee` | `sha256:c4bcb441de0554ebb20e3feb2b98a65cc435750539a2c951eb7be710ff191221` |
| Home Assistant | `local/n3w-homeassistant:2026.10.4-5881590f` | `sha256:31bc185bfa185ed3dddce2f5bab867eb7d4ae96302bfd8b7f839fb0a9d5b7365` |
| Broker | `local/n3w-mosquitto:2.1.4-5d96ab48` | `sha256:77c0c69f40d3e57b7f4d964188e4fa8b280af80a7894fbdb3cfeb4b5e7f5657b` |

当前 `ha-recovery.pyz`、启动服务、重试服务及定时器与目标包存在差异。其余九项匹配。现有安装器会拒绝覆盖不同文件，因此需以四个实测前代摘要绑定受控替换和回退。宿主的信任策略、已接受组合和 Manager 产品批准文件均缺失。

精确前代 Manager 源码 `1cae18039eee` 无 `UPGRADE` 入口，直接从此版本无法验证 HA 的一次点击。已找到包含 `UPGRADE` 的中间 Manager `local/greenhouse-manager:fresh-025556e355aa`。它与最终目标的 HA 状态显示源码和镜像 ID均有差异。原生产品入口验证仍应由该中间 Manager 对最终目标发起。原始精确构建的两项作业均通过，工件 15667144423 中 Manager tar SHA-256 为 `51bbd6367f5b9266036ffda6b3936d9f329c866f8058aad64f4775b0e98e9de2`，大小 62,977,536 字节，镜像 ID 为 `sha256:bc6d365ba11df8958c19f2b4b053c575b2fe3066bbea7d1f8c708317fd51bfad`。证据 `EV-20261203-013`。[原工件 CI](https://github.com/chrenguo-stack/HomeAssistant_Anti/actions/runs/46995665215)

### 中间 Manager 下载包

[下载中间 Manager ZIP](https://github.com/chrenguo-stack/HomeAssistant_Anti/actions/runs/47008340676/artifacts/15672692977) · [Actions 备选下载入口](https://github.com/chrenguo-stack/HomeAssistant_Anti/actions/runs/47008340676)。ZIP 大小 62,497,672 字节，SHA-256 `77b99ec4343bfc941b3783f7f0723860cbc509907846db76a06dfcf6d44833d4`，保留至新加坡时间 2027-01-02 09:04。

打包工作流重用 025556e3 已有精确工件。原始 Manager tar 的 62,977,536 字节、SHA-256、单一镜像标签、ARM64 平台和配置摘要全部通过校验。压缩包上传后回下载校验成功，另一次通过 GitHub 连接器获取成功。该压缩包是备用 T1 的中间镜像材料，安装前仍需具体设备的包和授权绑定。证据 `EV-20261203-014`。

### V1.3 测试方式与恢复程序受控替换

按操作员提出的 V1.3 测试方式组织。沿用 R8/BOTA 的本地交付、实机前代复核、分阶段批准、原件备份、确切范围替换和终态取证。R8 的本地物化记录证明了该实验室交付方式。V1.4.1 的 Manager 一键验收继续使用自身的可信 HTTPS 和签名准入，旧版物化与授权记录仅作参考。实机流程先在授权后替换宿主恢复程序并用受控维护入口引入中间 Manager，核对健康提交及已接受组合。随后使用绑定到中间 Manager 的新签名候选，由 HA 对最终目标发起一次「升级」。测试发布方、有效期、实际前代和单次写入授权须独立核定。[V1.3 R8 准备证据](../../development/N3W_T1_OTA_V1_3_R8V13_07_NEW_FRESH_TRANSACTION_A_PREPARE_PREEXECUTION_20261124.md) · [BOTA 受控替换](../../development/N3W_T1_BOTA092_S5_DEPLOYMENT_CLOSURE_20261129.md)

从历史 BOTA09.2 精确源码 `dc644250` 重建的恢复包复现归档 manifest SHA-256 `5617fdc1cf4a9ee7d14968b07a82a0a86da8dce686e16398e2120407d5d99801`。目标 `592bdeb1` 重建复现 `4d8241d71c1b5637c84b19425d001d61a42dffdca6f58b78183b4e27f805e6e8`。两包相差的四项与本次预检报告的文件名一致，前代的实际字节仍需以备用 T1 四行摘要确认。证据 `EV-20261203-015`。

| 文件 | BOTA09.2 历史参考 SHA-256 | 目标 SHA-256 |
| --- | --- | --- |
| `ha-recovery.pyz` | `b314e96c91742e3524ed5fe322722bab0014ef0fdbbc691fb1287c81ecd42733` | `8de14e2e5a63ce382dfa340e6c3d2196e36a16a64604a50a05dd6301aa50eb99` |
| `n3w-t1-ha-recovery-startup.service` | `523369521961bdd392c9f0f4c08633967a1ef0c3d99c149c3f332af1db4e6be3` | `228ed9e8d5dea24f2a8b22e2be3f23b348156cded5ae78402ce362f9ee1957c1` |
| `n3w-t1-ha-recovery-retry.service` | `8d71ec96b0b25a0236830d1bc14a10ba1d8aa433ea146aa9f365a46f35f6112c` | `9dfc2f62e243eac5406c1ed9832b6c511ec397340030b4638c4678472f5a017a` |
| `n3w-t1-ha-recovery-retry.timer` | `98aa71efe365c5ca87cbe52a587a2e156bb53d41ae9bc9162744028149650b41` | `28463790f935361a0b53935a2ef68620178c2b90cfbfafa209bbea1024660f8f` |

### 四文件受控替换工具

依据 V1.3 的校验、锁定、备份、暂停 OTA 控制、逐项原子替换和恢复控制的顺序，已准备备用 T1 专用执行器。默认提供 `check` 路径；写入和恢复入口均要求有效、明确作用域的现场授权文件。只读检查固定备用 T1 的 SSH 公钥指纹、三组件运行合约和两份精确恢复清单。5 项隔离测试通过，覆盖完整替换和恢复、前代漂移、写入失败自动回退、禁止未知内容写入以及中断后的新旧混合恢复。解释器加载真实目标恢复包的 13 个文件通过。未在现场运行写入。证据 `EV-20261203-016`。[操作手册](20261203-S1-06-spare-t1-manager-runbook.md)

### 备用 T1 四文件现场前代绑定

操作员确认替换工具 SHA-256 校验通过，并回传 `PREDECESSOR_MATCH`。13 个实装文件的摘要均与预计前代相同。待替换四项的实装摘要与 BOTA09.2 参考表完全一致，其余九项同时与目标相符。OTA IPC socket 和重试 timer 为 active，启动恢复 service 为 inactive。只读检查通过了备用 T1 主机指纹、动态绑定的三组件健康前代、无活动或排队事务及未配置签名授权的条件。

证据 `EV-20261203-017`。当前可进入仅限四个恢复文件的授权。该操作包含原件备份、暂停并恢复 OTA 控制单元及失败回退。中间 Manager 导入、测试签名配置和最终 HA 一键验收属于后续现场步骤。

### 备用 T1 宿主恢复组件替换完成

用户授权仅替换四个恢复文件、暂停并恢复 OTA 控制及失败时回退原件。操作员回传 `APPLIED`，保留原件备份 `/var/lib/n3w-t1-core-updater/s1-06-recovery-predecessor-592bdeb1`。四行实装文件 SHA-256 分别匹配上表目标。OTA IPC socket 和重试 timer 均输出 `active`。执行器在控制恢复前通过三组件原运行基线复核。本次更换仅覆盖宿主恢复程序和三个配套单元，业务镜像变更数为零。

授权已随本次操作完成。接着核验中间 Manager 的签名发布、当前设备 A1 基线和受控维护安装。中间 Manager 健康提交并确认接受组合后，才进行最终 Manager 的 HA 一键验证。证据 `EV-20261203-018`。

### 中间 Manager 签名前复核

备用 T1 现行 Manager 的 Docker 运行 ID `c4bcb441…` 与 V1.3 KF-144 的已验证运行身份一致。KF-144 亦保存了该镜像的归档配置摘要 `95470782…`，两者分别绑定到运行观察和 Docker 归档。签名发布应绑定本次实测前代 Docker ID。中间 Manager 导入后须记录实际运行 ID，再为最终 Manager 签署以前者为前代的发布清单。[KF-144 实机记录](../../development/N3W_T1_OTA_V1_3_KF144_LIVE_REPAIR_PREEXECUTION_PACKAGE_20261123.md)

只读源码对比确认当前 Manager 到中间 Manager 的直接 Manager 源码改动集中在 HA 升级状态、MQTT 入口、OTA IPC 和运行接线。中间镜像原有原生 CI 的 HA/Broker 版本与备用 T1 有差异。实机仍需核对现有同伴服务、持久状态和回滚前代。中间候选可按 V1.3 的本地交付方式提供签名材料，Manager 宿主维护入口在本地校验签名、目标归档、受保护的前代记录和有效的单次授权。最终 HA 一键阶段的自动分发使用受信任的 HTTPS 来源，现行 Updater 只接受标准 HTTPS 端口及直接成功响应。[签名准入合同](../../development/N3W_T1_OTA_V1_4_1_S1_02_SIGNED_RELEASE_CONTRACT.md)

已修复操作手册中早期 zsh 修改引入的命令截断与重复段落。用 Bash 解析手册内八段 Shell，用 zsh 检验上传命令及四组模拟输入，包括带空格的 ZIP 路径和拒绝无效 SSH 目标。测试未接触实机。证据 `EV-20261203-019`。

### 本地交付与已有测试签名方

操作员选择沿用 V1.3 本地交付，先验证备用 T1 上的代码和 Manager 一键事务。独立测试预置经签名的缓存及宿主批准，禁用 HTTPS 获取。相同的产品 IPC、恢复定时器入口和 Manager 执行器在合成镜像与隔离状态上通过三种情况。一键成功提交并更新已接受组合。激活失败自动回滚，保留原组合。安装前撤销批准时拒绝停服。三种情况均核对 HA 与 Broker 镜像身份保持一致。

只读预检脚本通过五项隔离测试，覆盖逐项前代身份漂移、先验归档摘要再解析以及空闲宿主检查和脱敏输出。还用 SHA-256 绑定的 `592bdeb1` 恢复 PYZ 验证实际运行导入。本次共 99 项通过。备用 T1 未运行本次预检或 Manager 安装。两个已有 CI 工件仍可通过已登录的 GitHub 工件页取得。中间包同时通过 GitHub 连接器取回，云端 CLI 的临时重定向返回 403，证据采用之前打包作业的回下载校验与本次独立工件获取。证据 `EV-20261203-020`。[本地实机手册](20261203-S1-06-spare-t1-manager-runbook.md#本地交付验证)

操作员指定使用 V1.3 已有的测试签名方。R8 实机记录提供了本地交付与分阶段授权证据，仓库中的 V1.3 Ed25519 CI 代码生成即时合成密钥。R8 收尾把正式签名构建留为后续事项。已检查仓库发布清单、工作流和 GitHub Release，未取得对应可复用的 V1.3 发布公钥、签名服务或已签 Manager 包。备用 T1 的读数也没有显示已配置的 OTA 签名信任。继续使用同一签名方需要其可核验的公开公钥或信任配置和本轮签名材料。证据 `EV-20261203-021`。

#### 供原测试签名方使用的候选绑定

| 候选 | 源码 | ARM64 归档字节 | 归档 SHA-256 |
| --- | --- | ---: | --- |
| 中间 Manager `fresh-025556e355aa` | `025556e355aa025eb5de7a4f4b63ccbf1724af17` | 62,977,536 | `51bbd6367f5b9266036ffda6b3936d9f329c866f8058aad64f4775b0e98e9de2` |
| 最终 Manager `fresh-592bdeb15b49` | `592bdeb15b49d45c8181e84972dae7587dad2a75` | 62,982,656 | `bdce6ec84e1e81d3ba48d9d34445712fc125d9c6ee6c663188be98a10ec0294e` |

- 首笔清单使用“备用 T1 只读预检与一键前代”表的三组件运行 ID，并在现场重核。两份组合的 HA 与 Broker 记录和运行合同须逐项相同。
- 第二笔的 Manager 前代使用首笔提交后的 Docker 实测运行 ID。中间归档配置摘要只用于归档校验。随第二笔保留两项同伴身份与首笔实际接受的组合。
- 签名方按 V1.4.1 单组件合同交付签名索引、签名清单、各自的 Ed25519 分离签名及匹配的兼容性附件，并提供已核验的测试公钥与有效序号策略。合作方无需传送私钥或备用 T1 现场基线原文。私有宿主批准由经过授权的设备管理路径单独绑定。

[中间镜像工件](https://github.com/chrenguo-stack/HomeAssistant_Anti/actions/runs/47008340676/artifacts/15672692977) · [最终镜像工件](https://github.com/chrenguo-stack/HomeAssistant_Anti/actions/runs/47000671087/artifacts/15669841047) · [单组件签名合同](../../development/N3W_T1_OTA_V1_4_1_S1_02_SIGNED_RELEASE_CONTRACT.md)

### 中间 Manager 本地交付实机预检通过

操作员在 Mac 确认中间 Manager ZIP 的 SHA-256 校验通过，将 ZIP 和固定提交的预检脚本上传到备用 T1，并回传 `PREFLIGHT_PASS`。脚本核对了备用 T1 身份、与已确认前代一致的三组件运行组合、当前账本空闲、无排队 OTA 意图、恢复入口和 Manager 数据使用权。候选归档通过校验且尚未载入 Docker。

| 实测项 | 值 |
| --- | --- |
| 备用 T1 现场基线摘要 | `ea545b888985848485bfd2dfe1f2a35b5eee2e60faac0d1d3c07a03a27cfd892` |
| 中间 Manager 归档 SHA-256 | `51bbd6367f5b9266036ffda6b3936d9f329c866f8058aad64f4775b0e98e9de2` |
| Docker 可用空间 | 4,274,892,800 字节 |
| 镜像加载空间要求 | 213,077,504 字节 |
| 本地 OTA 状态目录所在分区可用空间 | 4,274,892,800 字节 |

本次实机执行只读，档案留在暂存目录。预检空间结果覆盖镜像下载缓存和加载初检，安装时仍由原入口重核当前空间、备份和恢复条件。该次预检提供基线摘要，原始基线保留在 T1。下一步需要原测试签名方的可核验入口以及本次中间 Manager 的签名发布材料。然后在备用 T1 上配置受保护的信任与本地候选，核对相同前代后再进入明确授权的安装。证据 `EV-20261203-022`。

### 中间 Manager 离线测试签名包

操作员授权为本轮离线试验生成专用短期 Ed25519 密钥。已签署中间 Manager 的发布清单和索引，限定在备用 T1 的前代组合与已经预检的精确镜像。测试索引序号为 1，组合版本 `0.0.1` 与 `0.0.2` 为本次实验室元数据标识。测试签名到期时间为新加坡时间 2026-12-05 10:41:54。公钥以 SPKI DER 装入测试信任配置。签名私钥在受限工作区，ZIP 十个文件仅含签名、公钥、发布元数据和只读核验工具。

| 项目 | 值 |
| --- | --- |
| 签名 ZIP SHA-256 | `68dc21a9c4a59e4089a865ddedaab3bfec75238c96f211f6b683dfd1248a96ad` |
| 公钥 SPKI SHA-256 | `587590500cfcc04f16ba8e72b02fdcbd225a8af6cfbe3fbfb07555d3f08d4352` |
| 发布清单 SHA-256 | `dfbfa56d2884f13d16b20d9d2284216eeabe738ed7567a0f64e67996edb3c64a` |
| 中间 Manager 组合发布 ID | `0f4787b04728b25dd74ca2599a34bd4080baa2069b2b2a76ff889536230c38c1` |

现行 Manager 到中间 Manager 的精确构建上下文对比显示，业务改动集中在 OTA 状态、IPC、MQTT 状态投影和模块接线，持久层、迁移文件、依赖声明与 Dockerfile 一致。分发件使用原有 ARM64 CI 校验过的中间镜像。备用 T1 实机同伴组合的最终兼容性由安装后业务与健康验收判定。

中间 Manager 精确源码的五组目标回归 72 项通过。现行 Updater 的本地准入及预检回归 99 项通过。使用匹配的恢复 PYZ 核对实际签名 ZIP 的签名、单组件组合和兼容性绑定，模拟宿主与归档流，并确认错误签名及基线漂移拒绝。前次只读预检已有该真实归档校验。签名 ZIP 上机后再次从同一真实 TAR 验签验包。这一边界完成签名和待验证交付，未执行备用 T1 安装。证据 `EV-20261203-023`。[签名 ZIP](../../../tools/execution_packages/n3w/t1_ota_s1_06/s1-06-manager-offline-025556e355aa.zip)

### 备用 T1 中间 Manager 实机验签通过

操作员回传 `SIGNED_RELEASE_VERIFIED`。现场基线 SHA-256 与 EV-20261203-022 一致，实机从同一已上传 TAR 独立核对了发布签名和归档。清单摘要、发布 ID、公钥 SPKI SHA-256、到期时间和目标镜像均与上表签名包一致。Docker 可用空间 4,274,782,208 字节，镜像加载要求 213,077,504 字节。目标仍未载入，`mutation=false`。签名材料留在备用 T1 私有暂存目录。下一步仅在授权后将测试信任与一次性安装材料写入宿主受保护目录，通过既有 Manager 引擎安装和验证。证据 `EV-20261203-024`。

### 中间 Manager 一次性安装入口准备

专用入口核对备用 T1 主机指纹、已部署恢复程序的 SHA-256、验签 ZIP、精确镜像及基线。新签名缓存先在宿主私有目录完整校验，再在现行事务锁内原子放入。一次性批准绑定签名发布、基线和测试事务，有效期最多 30 分钟并受发布到期时间约束。既有 Manager 执行器负责备份、短暂停服、替换、健康检查和自动回滚。脚本只在既有账本记录 `COMMITTED` 且实测镜像与同伴身份匹配时，更新下一阶段的已接受组合。已提交或已回滚的重复调用只核对该笔终态。

新增五个隔离场景覆盖提交、自动回滚回执、错误归档拒绝写入、保留已有其他信任、安装前中断后的原授权缓存重核；现有本地验签和预检回归合计 104 项通过。已核对安装入口可从固定签名 ZIP 和与备用 T1 相同的恢复 PYZ 导入实际模块。设备授权与执行待完成。证据 `EV-20261203-025`。[备用 T1 专用安装入口](../../../tools/execution_packages/n3w/t1_ota_s1_06/install_spare_manager_bridge.py)

### 中间 Manager 实机安装提交

操作员明确授权本次备用 T1 写入测试信任、安装中间 Manager 和失败回滚。实机返回 `COMMITTED`，事务摘要 `6d08f04971ce7a20e775c254e94a43443b1df2072104f3f96da8024b38f56325`。已接受组合与本次签名发布 ID 一致，均为 `0f4787b04728b25dd74ca2599a34bd4080baa2069b2b2a76ff889536230c38c1`。

| 组件 | 现场运行镜像 ID |
| --- | --- |
| Manager `fresh-025556e355aa` | `sha256:3c05969fa85ea138e9e6abc1e4bebb23616b98d68005d23780e397b9c73ab98a` |
| Home Assistant | `sha256:31bc185bfa185ed3dddce2f5bab867eb7d4ae96302bfd8b7f839fb0a9d5b7365` |
| Broker | `sha256:77c0c69f40d3e57b7f4d964188e4fa8b280af80a7894fbdb3cfeb4b5e7f5657b` |

HA 和 Broker 运行 ID 与原基线一致。Manager 的现场 Docker ID 和中间 TAR 的归档配置摘要分别保留。最终候选签名前代以本表现场运行 ID 和已接受组合为准。安装授权已消费。下一笔最终候选的宿主批准和 HA 一键验收独立进行。证据 `EV-20261203-026`。

### 最终 Manager 离线一键候选

最终候选以已提交的中间 Manager 实机 Docker ID `3c05969fa85e…`、实机同伴 ID 和已接受组合为前代。复用本轮 Ed25519 公钥与目标 ARM64 制品，只更换 Manager 镜像。测试索引序号为 2，实验室目标组合版本为 `0.0.3`，到期时间为新加坡时间 2026-12-05 10:41:54。

| 绑定 | 值 |
| --- | --- |
| 最终离线签名 ZIP SHA-256 | `5c9547c4e2ffcd81e38005cb04b8df16ef8c9ef52e7ee51316b104bca1218dc9` |
| 最终签名清单 SHA-256 | `d057733b70e4a49bbdb1f3bb90947e691cafed9a2877338ed2f602217e53dc06` |
| 最终组合发布 ID | `e7099fd45db5e7cb646ecf454dc1a572517ccea7c26fcb2326984675a8b9d775` |

暂存工具复用现有测试信任和产品校验，检查上一笔提交、运行组合、目标签名、实际 TAR 和恢复保护。它把批准、缓存和可见候选作为一个目录在宿主锁内原子发布，保留原目录。发布只使现有产品入口显示 `UPGRADE`，后续执行由用户在 HA 发起。四项新增隔离测试覆盖一键候选可见、重复暂存、运行漂移和坏归档拒绝及候选验证失败回退。相关套件共 108 项通过。已确认工具依赖能从备用 T1 的同版恢复 PYZ 导入。真实设备上待独立授权后暂存及触发。证据 `EV-20261203-027`。[最终离线签名 ZIP](../../../tools/execution_packages/n3w/t1_ota_s1_06/s1-06-manager-offline-592bdeb15b49.zip)

### 最终 Manager 候选在备用 T1 就绪

操作员明确授权备用 T1 最终 Manager 一键测试，执行签名候选暂存，回传 `READY_FOR_HA_UPGRADE` 和 `next_action=UPGRADE`。目标镜像、清单摘要、签名发布 ID 和到期时间均与已归档候选绑定一致。宿主 offer ID 为 `04035b40c46886db1e3593c8c60c42ce6adbd7b7921abbf5811f5656f6296938`。已完成实机候选验签、镜像 TAR 校验和产品入口候选发布。下一步在该备用 T1 的 HA 设备页点一次「升级 Manager fresh-592bdeb15b49」，以现场终态闭环。证据 `EV-20261203-028`。

### 最终 Manager 按钮现场未显示

在宿主返回绑定的 `READY_FOR_HA_UPGRADE` 后，操作员在 HA 的 N3-W T1 设备页未看到「升级 Manager fresh-592bdeb15b49」。MQTT Info 显示原有实体 `update.n3_w_t1_home_assistant` 的发现主题和状态、属性订阅。已知现场读数尚无法定位 Manager 的候选读取、MQTT 发现或 HA 实体注册哪一步受阻。操作员未报告点击升级或新事务。保留现场候选，下一步只读核对当前宿主和 HA 的发现链。证据 `EV-20261203-029`。

### 备用 T1 按钮发现只读诊断

已准备只读探针。它核对宿主候选和该次按钮请求状态，在 Manager 容器内通过现有 Unix 套接字读取产品候选，并用实际中间 Manager 代码推导发现按钮。它还核对 Broker 当前日志中的同主题拒绝记录、持久 DynSec 匹配的发布规则和 HA 设备实体注册状态。输出省去 MQTT 身份、凭据和日志原文。

精确中间 Manager 源码上确认探针正确区分目标按钮与 IPC 不可用。合成 DynSec 数据确认输出只保留匹配的发布规则。探针尚未在备用 T1 上运行。证据 `EV-20261203-030`。[只读诊断脚本](../../../tools/execution_packages/n3w/t1_ota_s1_06/diagnose_spare_manager_ha_button.py)

### 实机确认 Manager 按钮发现的 ACL 缺项

操作员返回只读探针结果。宿主在同一 offer ID 上返回 `next_action=UPGRADE`，意图账本尚无该请求。运行的中间 Manager 容器使用 UID 999，通过原 IPC 得到同一候选，能生成「升级 Manager fresh-592bdeb15b49」，发现前缀和 OTA 均启用。但备用 T1 Broker 持久 DynSec 上该 Manager 的默认发布权限为拒绝，且 `homeassistant/button/n3w_t1_manager_upgrade/config` 没有匹配规则。HA 实体注册中无该按钮。Broker 最近 15 行没有记录该主题的拒绝，根因判定依据为已匹配现场账户的权限缺项及读数对应的发现链，实机修复后还要验证按钮实际出现。一键升级尚未触发。下一步核对同一 OTA 控制主题的两个角色，只补实际缺失的权限。证据 `EV-20261203-031`。

### 备用 T1 MQTT 权限核对和修复准备

已准备两份工具。只读工具核对这次候选、Manager 和 HA 的精确身份、两个发现主题和当前 OTA 命令主题的发布、接收和订阅权限。它只回显规则状态与独占角色检查结果。修复工具拟通过部署已有的预配账号和 Mosquitto DynSec 管理接口来补缺项。它要求目标角色由各自账号独占，默认拒绝保持有效，明确拒绝或冲突须停止。它在宿主原 OTA 锁内保存受保护的原配置，逐项核对回读，只回退由本次实际新增的规则。若确实补了 Manager 的命令订阅权限，由下一步单独确认连接是否需要重新建立。

四项隔离测试覆盖精确范围、正常补齐、响应不确定后回退和并发规则变化时保留对方修改。Mosquitto 2.1.4 隔离 TLS 环境使用真实 DynSec 控制接口验证精确添加、持久回读及撤销。该版本每次写入自动改变 `changeIndex`，验证保留其他字段的比较。工具尚未在备用 T1 修改 MQTT 权限。证据 `EV-20261203-032`。[只读核对](../../../tools/execution_packages/n3w/t1_ota_s1_06/check_spare_ota_mqtt_permissions.py) · [授权后修复入口](../../../tools/execution_packages/n3w/t1_ota_s1_06/repair_spare_ota_mqtt_permissions.py)

### 备用 T1 确认仅缺两条 Manager 发现权限

现场只读确认 HA 能接收按钮和状态的发现消息、能向当前 OTA 命令主题发布，Manager 能订阅并接收当前 OTA 命令。现有 Manager 与 HA 各自有独占角色，容器内有现有预配账号配置。缺项仅为 Manager 对 `homeassistant/button/n3w_t1_manager_upgrade/config` 和 `homeassistant/sensor/n3w_t1_system_ota/config` 的精确发布权限。证据 `EV-20261203-033`。

修复工具已将写入范围收紧为上述两条 `publishClientSend`。命令权限出现新缺项时停止。隔离 Mosquitto 2.1.4 测试观察到 DynSec 更新会短暂断开角色所属的 MQTT 客户端；工具等待原服务重新连通，并核对三组件运行身份。六项工具测试含范围拒绝和暂时性断连恢复。已打包两份工具，待设备 MQTT 权限的独立授权后执行。证据 `EV-20261203-034`。[下载修复工具包](../../../tools/execution_packages/n3w/t1_ota_s1_06/s1-06-spare-ota-mqtt-discovery-repair.zip)

### 备用 T1 两条发现权限已修复

操作员明确授权补齐两条确切发布权限。实机返回 `MQTT_PERMISSIONS_REPAIRED`。添加的两条均为 `publishClientSend`，主题精确等于 Manager 升级按钮与系统更新状态的发现主题。无新增命令订阅权限。修复工具回读原有默认权限、账户与无关规则，并确认三个服务的运行镜像身份和健康。原配置以 root 私有权限备份在备用 T1 的 OTA 状态目录。备份 SHA-256 为 `b319d0027f67b9d5cf4c06fc4aed3eec45df6a1e11f286f724027cedcfa889cb`。此次权限修改授权已消费。下一步确认 HA 注册按钮并由用户发起一次已单独授权的一键升级。证据 `EV-20261203-035`。

### 最终 Manager 一键实机终态核验

已准备只读核验工具。它只认本次已就绪的 Manager offer ID，不把先前的中间镜像提交当作最终结果。对提交、回滚分别核对用户入口意图、匹配的执行器账本、签名发布、已接受组合、三个实测运行身份及 HA/MQTT 服务健康。测试用已签最终清单及隔离终态通过，包含无请求、排队、运行、拒绝、健康提交、回滚和同伴镜像漂移拒绝。目前等用户在 HA 点一次目标按钮并回传现场结果。证据 `EV-20261203-036`。[只读终态核验工具](../../../tools/execution_packages/n3w/t1_ota_s1_06/verify_spare_manager_one_click.py)

### 备用 T1 最终 Manager HA 一键升级验收通过

操作员在 HA 发起指定 Manager 的一次升级，回传页面「Manager 升级成功」和独立的宿主只读终态。该按钮请求的动作是 `UPGRADE`，offer ID 与实机就绪记录一致。本次设备授权已消费。

| 核验项 | 实测结果 |
| --- | --- |
| 最终事务 | `COMMITTED` |
| 事务摘要 | `35592becd2acbab3c942505c53e5868712d70e3a7bcd95c163441984c980a746` |
| 签名发布和当前已接受发布 | `e7099fd45db5e7cb646ecf454dc1a572517ccea7c26fcb2326984675a8b9d775` |
| Manager 运行镜像 | `local/greenhouse-manager:fresh-592bdeb15b49` |
| Manager 实机 Docker 运行 ID | `sha256:6bfc30dcb0715be5c7df5b31aa7abaa61f1195c7b8dbb21729acf9781904a628` |
| Home Assistant 运行 ID | `sha256:31bc185bfa185ed3dddce2f5bab867eb7d4ae96302bfd8b7f839fb0a9d5b7365` |
| Broker 运行 ID | `sha256:77c0c69f40d3e57b7f4d964188e4fa8b280af80a7894fbdb3cfeb4b5e7f5657b` |
| 已认证 MQTT 会话 | Manager 与 HA 均为 `true` |
| HA 未认证 HTTP 健康探测 | `401`，符合宿主监听健康判定 |

HA 同时显示「Broker 升级失败，已恢复升级前的版本」。初次现场预检时 Broker 账本已是 `ROLLED_BACK`。现有状态卡在没有活动事务时拼接各组件各自最近一次的结果，导致旧 Broker 终态与本次 Manager 终态并排显示。Broker 和 HA 的运行 ID 全程与本次升级前一致。本轮实机通过的是本地离线交付、HA 发起 Manager 单组件升级、宿主健康提交和接受组合回写。证据 `EV-20261203-037`。[状态卡生成逻辑](../../../host/greenhouse-manager/src/greenhouse_manager/runtime/ha_update.py#L219-L243)

### Broker V1.4.1 定向实机验收进场

操作员要求按步骤启动 Broker 独立实机验收。当前设备上一笔已接受发布来自 Manager 一键升级。第一步只核对三组件现场身份、Broker 升级保护、宿主空闲及剩余容量。检查备用 T1 历史 `2.1.2-3184566d` 镜像和对应 TAR 能否作为本地候选输入。V1.3 BOTA-08 已分别验收同一备用 T1 上的 `2.1.4` 到 `2.1.2` 和反向迁移。该记录约束当时执行器和同伴组合。正式选定本次实验室候选前仍需复核当前已接受组合、精确归档及 V1.4.1 准入。现有原生 ARM64 CI 工件 15667144423 还包含绑定源码的 Broker `2.1.2` TAR，作为历史归档不可用时的制品来源。

只读脚本通过隔离测试，覆盖归档缺失、匹配、变化以及拒绝现场 Manager 身份变化，依赖从备用 T1 同版恢复 PYZ 导入。尚未在备用 T1 执行此次 Broker 预检或写入。证据 `EV-20261203-038`。[V1.3 双向现场记录](../../development/N3W_T1_BROKER_OTA_V1_3_BOTA08_BATCH3_SIGKILL_AND_REBOOT_CLOSURE_20261127.md#L78-L87) · [只读脚本](../../../tools/execution_packages/n3w/t1_ota_s1_06/check_spare_broker_upgrade_baseline.py)

### 备用 T1 Broker 实机基线通过

操作员返回 `BROKER_PREFLIGHT_PASS`。当前 Broker 为 `2.1.4-5d96ab48`，Broker 上一笔仍为历史 `ROLLED_BACK`。最终 Manager 和 Home Assistant 的运行身份与上次已接受组合相符，两个服务的 MQTT 会话均通过认证，HA HTTP 健康探测返回 `401`。Docker 与状态目录各报告 3,763,613,696 字节可用。当前组合摘要为 `04fd66671b29988729997c968c1b06676a1913aa9a07d91e1479e04fa31b2e39`，基线摘要为 `071c486049961870e4637c552f3e428aa0798bd2bc1ebed0619ae3ba4a621224`。

机内留存的 `2.1.2-3184566d` TAR 长 27,549,696 字节，SHA-256 为 `7ff611dfa337e156b5f9e9818b4572f1f6a7dc3a1e766ec628be6cc24160fb96`，与历史记录相符。目标标签仍可解析到 Docker 运行 ID `sha256:df265f1e2b2e3dc35d5eb194e698c598e01c5ebca370da307b34332f9bf0a563`。本次采样只读，下一步核对候选镜像内容和 Broker 发现权限。证据 `EV-20261203-039`。

### Broker 2.1.2 原生 ARM64 候选制品回验

CI 从原生 ARM64 运行 `46995665215` 的已验证制品 `15667144423` 中导出 Broker 单组件 TAR。导出任务依据原工件、源提交、Broker 上游清单、架构和配置身份核对输入，发布后重新下载并校验。运行 `47063575480` 通过。导出 ZIP 工件 ID 为 `15698835812`，SHA-256 为 `9533148f10aa150585df9aafef6db1a29f88e5b637adeadddfff61e41bc4be0b`。另行取回交付 ZIP 并校验外层和所有成员。TAR SHA-256 为 `5992cfb4105f31eb80c9f220bc1ae2c6ab6506b8f4b685ccfb74df17865879b6`，大小为 27,556,352 字节；其 OCI 布局清单摘要与实机已缓存镜像报告的身份 `sha256:df265f1e2b2e3dc35d5eb194e698c598e01c5ebca370da307b34332f9bf0a563` 一致。测试签名使用此 CI TAR 的确切字节。范围是备用 T1 上为验证 Broker V1.4.1 一键事务，执行 `2.1.4` 到已知较早镜像 `2.1.2` 的受控切换。证据 `EV-20261203-040`。[CI 导出与回验](https://github.com/chrenguo-stack/HomeAssistant_Anti/actions/runs/47063575480)

### Broker 按钮和缓存候选只读核对准备

MQTT 权限诊断新增 `--broker`，绑定当前已接受组合和运行摘要，验证机内历史 TAR 与缓存镜像内容，并只读取 Broker 按钮、状态与共享命令主题的权限。七项隔离测试覆盖原 Manager 行为和一个针对 Broker 的回归场景，其中 Manager 自身升级按钮获准发布，Broker 按钮仍可被准确识别为缺项。Broker 模式输出省去现场 MQTT 主题的系统 ID。本步骤没有在备用 T1 执行；现场诊断若确认缺少权限，按结果限定下一步操作。证据 `EV-20261203-041`。[诊断脚本](../../../tools/execution_packages/n3w/t1_ota_s1_06/check_spare_ota_mqtt_permissions.py)

### 实机确认 Broker 按钮仅缺一条发布权限

操作员在备用 T1 回传 `BROKER_READ_ONLY`。历史 TAR 与缓存的 `2.1.2-3184566d` 镜像身份验证通过。Manager 与 Home Assistant 各自使用独占 DynSec 角色，预配账号配置存在。HA 可接收 Broker 按钮和系统状态发现消息，可以发布 OTA 命令；Manager 能订阅并接收 OTA 命令，已能发布系统状态发现消息。唯一缺项是 Manager 通过 `publishClientSend` 发布 `homeassistant/button/n3w_t1_broker_upgrade/config`。本步只读，权限修复与 Broker 候选发布尚未执行。证据 `EV-20261203-042`。

### 备用 T1 Broker 按钮权限修复工具准备

操作员授权只补 Broker 按钮发现权限。修复入口使用独立的确认值，检查当前已接受组合、缓存镜像、宿主 OTA 锁和 Broker 证书任务是否空闲。备用 T1 上实际记录的缺项才可通过预配权限写入，先备份 DynSec 原配置，回读确认唯一变更，等待 MQTT 恢复及核对三组件运行镜像。若回读或健康检查失败，尝试只撤销本次新增规则。11 项隔离测试通过，覆盖 Manager 原路径、Broker 精确范围、响应不确定后的撤销及保留并发修改。工具包已校验，现场权限尚待操作员执行。证据 `EV-20261203-043`。[修复工具包](../../../tools/execution_packages/n3w/t1_ota_s1_06/s1-06-spare-broker-mqtt-discovery-repair.zip)

### 备用 T1 已补齐 Broker 按钮发现权限

操作员按授权执行后回传 `MQTT_PERMISSIONS_REPAIRED`。只新增一条 `publishClientSend` 权限，作用于 `homeassistant/button/n3w_t1_broker_upgrade/config`。工具回读变更并通过 MQTT 和三组件运行身份检查。命令订阅无需重新建立。原 DynSec 配置的私有备份 SHA-256 为 `dc558422269242f74e3c33a4c1df2fa7237250266a20328a4cbfe2cdba614732`。授权已消费。后续待签名候选交付、实机就绪和 HA 一键验证。证据 `EV-20261203-044`。

### Broker 签名交付和单组件候选发布隔离验证

已准备打包入口、备用 T1 签名候选核验和经授权发布工具。打包入口绑定已接受 Manager 组合、唯一的 Broker 2.1.2 CI TAR、索引序号 3 和实验室短时效。候选校验复用设备上的 Broker 引擎，调用原 `check_candidate`，对发布包进行验签、镜像内容与空间校验，并确认现有组件和 Broker 前置条件。队列保持空闲。发布模式在原 OTA 锁内原子切换完整发布目录，保留此前的已接受发布、信任和 Manager 候选；若新 offer 不能显示为 `UPGRADE`，恢复原目录。

以独立临时夹具密钥对精确 CI TAR 验证核验、损坏拒绝、发布失败时还原及成功后重复调用。产品接口读取正确的 Broker offer，Manager 原制品逐字节保留。Manager 发布工具和产品发布契约的 98 项现有测试全过。待操作员确认已有备用 T1 测试密钥可用于这一个 Broker 包，届时再生成可实机验签的 ZIP。证据 `EV-20261203-045`。[打包入口](../../../tools/execution_packages/n3w/t1_ota_s1_06/build_spare_broker_bundle.py) · [实机候选工具](../../../tools/execution_packages/n3w/t1_ota_s1_06/stage_spare_broker_offer.py) · [隔离验证](../../../tools/execution_packages/n3w/t1_ota_s1_06/verify_spare_broker_offer_fixture.py)

### 备用 T1 Broker 签名 OTA ZIP 已交付并回验

操作员授权用备用 T1 已信任的短期 Ed25519 测试签名方签发本轮 Broker 2.1.2 一个本地包。签名仅包含此候选及索引，序号 3，组合版本 `0.0.4`，到期于 2026-12-05 10:41:54 新加坡时间。发布 ID 为 `bd68bbf0d165d5f995d019d66448a19a6d1b03f7c85c8d581a2ccc82d6468075`，清单 SHA-256 为 `7f322c2451a6b048dce933a6e0c22d9b6ed568f1854a252e3e52e5f9d81cc229`。签名授权已消费。

从实际交付地址重新下载完整 ZIP 并核对 SHA-256 `3185acdcae7fdad26ffbe6f2283184f7b657dad43d4c6a4b57da91f430a92d21` 和归档成员。用本轮 Manager 已归档的测试公钥验签，验证 Broker ARM64 TAR 内容、已接受前置组合、单组件边界及兼容性证据绑定。现场下一步上传 ZIP 到备用 T1 并执行 `--check`，获取该设备的签名及候选检查结果。此证据未触发现场发布或升级。证据 `EV-20261203-046`。[完整 OTA ZIP](https://raw.githubusercontent.com/chrenguo-stack/HomeAssistant_Anti/b287e8f28608a09e41495845edbd53a45b674baa/tools/execution_packages/n3w/t1_ota_s1_06/n3w-t1-broker-ota-2.1.2-3184566d-signed.zip)

### 备用 T1 Broker 2.1.2 候选实机验签通过

操作员上传已校验的完整 ZIP 后，在备用 T1 执行只检查候选的入口，回传 `SIGNED_BROKER_RELEASE_VERIFIED`。组件为 `broker`，目标 `local/n3w-mosquitto:2.1.2-3184566d`，发布 ID `bd68bbf0d165d5f995d019d66448a19a6d1b03f7c85c8d581a2ccc82d6468075`、清单 SHA-256 `7f322c2451a6b048dce933a6e0c22d9b6ed568f1854a252e3e52e5f9d81cc229` 和到期时间均与已归档的签名 ZIP 相符。现场沿用备用 T1 已安装的测试信任与 Broker 候选校验。本次只检查候选，没有发布 HA offer 或触发组件安装。证据 `EV-20261203-047`。

### 备用 T1 Broker 一键候选发布且 HA 按钮已出现

操作员授权发布已验签的 Broker 按钮，执行后回传 `READY_FOR_HA_UPGRADE`、`next_action=UPGRADE`，并确认 HA 的 N3-W T1 设备页出现升级按钮。新 offer ID 为 `f3ade8ef310826f7c73cffac5085bf8addfc08bd0b132ada0891be377b63c649`，目标镜像、清单、发布 ID 和有效期与已验签候选一致。发布授权已消费。当前已验证本地离线候选向 HA 的发现链，等待操作员点击与发布组合终态核验。证据 `EV-20261203-048`。

### Broker 一键实机终态核验准备

只读终态工具新增 Broker 模式。它仅跟踪本轮 Broker offer，验证操作是 `UPGRADE`，再依据本次请求绑定匹配 Broker 专用账本。旧 `ROLLED_BACK` 不可作为本次结果。提交需分别确认 `B10A_COMMITTED`、Broker 目标验收 `PASS`、精确目标运行镜像、已接受组合和两个同伴运行镜像。回退需确认 `B10B_ROLLED_BACK`、升级前运行组合已恢复。两个终态都需确认 HA 与 Manager 重新认证连接 MQTT 和 HA HTTP 健康。

68 项工具与现有 IPC 测试已通过，覆盖旧回退忽略、排队、真实签名清单绑定的提交及回退样本、MQTT 健康缺失和同伴镜像变化拒绝。待现场操作员点击一次并核验。证据 `EV-20261203-049`。[只读终态工具](../../../tools/execution_packages/n3w/t1_ota_s1_06/verify_spare_manager_one_click.py)

### HA 发起本轮 Broker 升级，处于目标验收阶段

操作员点击备用 T1 的 Broker 升级按钮，返回本轮 offer `f3ade8ef310826f7c73cffac5085bf8addfc08bd0b132ada0891be377b63c649` 对应的 `UPGRADE`。事务 `7763780392ab709cc4e8de912ca22193c4dfee428a61226f00f7fc5d1784990f` 已进入 `B8_TARGET_ACCEPTANCE`、`RECOVERING`，计数 2，故障码为空。此阶段已越过安装授权消费并启动候选服务的步骤。操作员同时报告 HA 网页不可访问。本次采样未证明候选验收通过或回退完成，需采集本轮验收检查分类、本机 HTTP 和恢复定时器的状态。证据 `EV-20261203-050`。

### Broker 验收等待时的只读诊断

已扩充只读探针，针对本轮事务展示最近一次验收结果、经过过滤的检查名、重试预算和距离下一次允许验收的时间，并读取 HA 本机 HTTP、容器状态、服务和 OTA 定时器状态。依据精确恢复版本，Broker 在证据不足时按默认三次预算、300 秒重试间隔前进，预算耗尽后走原自动回退路径。当前页面不可达的具体原因仍需现场诊断。本次 70 项工具与 IPC 测试通过，覆盖重试时间和检查名输出范围。证据 `EV-20261203-051`。[进度探针](../../../tools/execution_packages/n3w/t1_ota_s1_06/verify_spare_manager_one_click.py)

### Mac 下载诊断脚本超时

操作员报告 Mac 的 `curl (56)` 接收超时。命令在 SSH 前退出，本次没有取得实机新样本。独立环境从同一固定源码地址成功重取并核对 SHA-256，Mac 侧超时原因未定。改用通过 SSH 标准输入运行的 Python 诊断，复用 T1 的精确恢复 PYZ，固定本轮 Broker 事务摘要，直接读取账本、最近验收检查、本机 HA HTTP 和终态运行情况。无需新的网络下载。证据 `EV-20261203-052`。

### Broker 目标准入用尽三次预算，自动回退进行中

备用 T1 返回同一事务 `7763780392ab709cc4e8de912ca22193c4dfee428a61226f00f7fc5d1784990f` 的 `B9_ROLLING_BACK`、`VERIFYING_PREDECESSOR` 和 `RECOVERING`。目标 `2.1.2` 三次预算耗尽，最后一份验收报告是 `EVIDENCE_UNAVAILABLE`，检查码为 `broker_target_runtime_unavailable`，主故障码为 `broker_target_evidence_budget_exhausted`。HA 在本机 `127.0.0.1:8123` 也无 HTTP 响应。现场已进入旧版本健康验证阶段，尚无 `B10B_ROLLED_BACK` 终态证据。下一次只读采集回退账本的 `predecessor_health`、systemd 单元状态、实际容器及本机 HTTP。证据 `EV-20261203-053`。

### Broker 已恢复旧镜像，应用启动门禁阻断回退收尾

备用 T1 本轮事务仍为 `B9_ROLLING_BACK / VERIFYING_PREDECESSOR`。旧版 Broker `2.1.4-5d96ab48` 已运行，Broker activation unit 为 `active/running`。Manager 和 HA 容器仍为 `Exited (137)`，应用 activation unit 为 `inactive`、`Result=exec-condition`。HA 本机无 HTTP 响应。回退账本报告 `PROVEN_FAIL: broker_predecessor_stopped_after_start`。OTA 重试定时器仍为 `active/waiting`。证据 `EV-20261203-054`。

### 修复 Broker 与应用服务共用一次性启动许可

原恢复程序把 Broker 与应用服务的 `ExecCondition` 都交给同一会消费启动许可的函数。顺序启动时 Broker 首先消费并移除该许可，导致 Manager/HA 的条件检查返回拒绝。隔离测试通过真实恢复 CLI 分支复现先后顺序并验证分开的许可。修复将许可与同一事务、镜像和对应启动角色绑定，保留 Manager、HA 和 Broker 原有检查。已经回退到旧 Broker、同一引导中由 `ExecCondition` 拒绝应用启动的 B9 事务，允许恢复器在核对数据、绑定及同伴镜像后只补启动一次应用服务。无需重启 Broker，也无需人工改事务账本。

评审源码 `0a70f10298f5ed333744d45dabfc0615bba74db7`，230 项 Broker、IPC 与签名契约测试通过。新 PYZ 仅有四个预期模块变化，其他恢复工件字节一致。安装器经过精确文件的隔离验证，会拒绝错误状态、备份原 PYZ 并原子替换。修复包已经通过 Raw 和 GitHub API 两条路径的下载 SHA-256 回验。操作员明确授权此次备用 T1 恢复程序替换与仅恢复应用服务，等待操作员执行与实机终态。证据 `EV-20261203-055`。[源码修复](https://github.com/chrenguo-stack/HomeAssistant_Anti/commit/0a70f10298f5ed333744d45dabfc0615bba74db7) · [恢复包](https://raw.githubusercontent.com/chrenguo-stack/HomeAssistant_Anti/d75d4020b8c2c014f7108e1b7c7a30a65f11aabd/tools/execution_packages/n3w/t1_ota_s1_06/n3w-t1-spare-broker-rollback-recovery.zip)

### 首版恢复包安装器在前代兼容预检停止

备用 T1 已通过 ZIP SHA-256 并解包。安装器在前代恢复 PYZ 中加载 `LocalHost` 后调用了仅在新 PYZ 存在的 `broker_peer_start_condition_failed`，产生 `AttributeError`。停止位置在恢复文件备份和替换之前。原因是先前的安装测试为夹具补了这项方法，未验证真实前代的接口。应直接从 systemd 读取相同的 `Result` 值，以实际前代 PYZ 阶段验证更正后的安装与拒绝路径。证据 `EV-20261203-056`。

### 前代 PYZ 兼容修复包重新交付

新安装器直接查询应用 systemd 单元的 `Result`，以 `exec-condition` 为确切前提。已在隔离环境从备用 T1 实测前代 SHA-256 `8de14e2e5a63ce382dfa340e6c3d2196e36a16a64604a50a05dd6301aa50eb99` 的实际 PYZ 导入 `LocalHost`，验证错误单元状态时拒绝且前代文件仍完整，正确单元状态时备份原件、保持文件模式并原子替换。新版恢复 PYZ 仍为 `5be82d4e9868fbcfc7ef63c991c06152c43ae6e227b4ce9dc036d25f3e756c28`。更新后的 ZIP SHA-256 `a2f6cc7d7417b8a9ebcd60fbffb8d3552746aec7d779ce3a24c630877b8ae95c` 已从固定 Raw 和 API 地址分别回验。操作员此前授予的原恢复操作授权继续适用。证据 `EV-20261203-057`。[更新后的恢复包](https://raw.githubusercontent.com/chrenguo-stack/HomeAssistant_Anti/24e13ee5f04f3e7b70579cef751fd98d0a840ef9/tools/execution_packages/n3w/t1_ota_s1_06/n3w-t1-spare-broker-rollback-recovery-r2.zip)

### R2 恢复程序已在备用 T1 安装，已排队恢复

操作员回传原授权范围内的 `RECOVERY_PATCH_INSTALLED`、`retry_requested=true`，实装 PYZ SHA-256 为 `5be82d4e9868fbcfc7ef63c991c06152c43ae6e227b4ce9dc036d25f3e756c28`，与 R2 包一致。安装器已在 OTA 私有状态目录备份原恢复文件，并将重试请求提交给已有的恢复 unit。授权已消费。此读数证明修复程序已替换、重试请求已被接受，待用已上传工具的 `--status` 检查 Broker 回退账本、三个运行镜像、HA HTTP 和两个应用的 MQTT 认证。证据 `EV-20261203-058`。

### R2 后备用 T1 的 Broker 回退实机闭环

操作员回传事务 `7763780392ab709cc4e8de912ca22193c4dfee428a61226f00f7fc5d1784990f` 的 `B10B_ROLLED_BACK`、`COMPLETED`、`predecessor_health=PASS`，应用系统状态为 `running / HEALTHY`。Broker 恢复到 `2.1.4-5d96ab48`，运行 ID `sha256:77c0c69f40d3e57b7f4d964188e4fa8b280af80a7894fbdb3cfeb4b5e7f5657b`。Manager `fresh-592bdeb15b49` 和 HA `2026.10.4-5881590f` 的两个精确运行 ID 与实机基线一致。Manager 与 HA 的 MQTT 认证均通过，HA 本机未认证 HTTP 探测为 `401`，已接受发布仍为验收前的 `e7099fd45db5e7cb646ecf454dc1a572517ccea7c26fcb2326984675a8b9d775`。证据 `EV-20261203-059`。

结论范围为已授权安装 R2 后，现有系统从本轮 B9 阻断点完成回退并恢复应用服务。首次 Broker `2.1.2` 定向升级结果为未提交，目标端使用独立启动许可的正常一键路径仍需实机重测。源码处于评审分支，后续产品整合和该整合提交的 CI 待验证。

### R2 后备用 T1 的 Broker 一键升级复测通过

PR #12 整合提交 `0a70f10298f5ed333744d45dabfc0615bba74db7` 的 29 个工作流均成功。原生 ARM64 三组件构建及回下载验证通过，整合提交构建的恢复 PYZ 与备用 T1 已安装的 R2 逐字节相同。独立 HA 重建作业按冻结工件策略跳过，HA 绑定作业验证了冻结归档。证据 `EV-20261203-060`、`EV-20261203-063`。[ARM64 CI](https://github.com/chrenguo-stack/HomeAssistant_Anti/actions/runs/47103204560) · [恢复包 CI](https://github.com/chrenguo-stack/HomeAssistant_Anti/actions/runs/47103204194)

从健康的 Broker `2.1.4-5d96ab48` 基线开始，备用 T1 通过序号 4 的离线签名包验包与候选发布。云端交付的 Broker ARM64 TAR 与原生 CI 导出一致。操作员通过 HA 对本轮新 offer `8fb8918047912702f9eee0b1a83add458839b6ae8db7891e3a2713ea0c2f19c8` 发起一次 `UPGRADE`。事务 `52d5f3ebd7872df8ed1975326e9fc7bbaa17d167930ee9be9e6a6dd6745e7706` 到达 `B10A_COMMITTED / COMMITTED`，第 2 次验收为 `PASS`，无失败检查项。备用机接受发布 `5b045ecae6f783a6b7d5271d03bd1796e008fe6beb5653668ab90e0958887457`，与实际尝试发布一致。证据 `EV-20261203-064`、`EV-20261203-070` 至 `EV-20261203-073`。[固定提交的完整签名 OTA ZIP](https://raw.githubusercontent.com/chrenguo-stack/HomeAssistant_Anti/96792b64aa1ae68107d51e1461e1492dc37961a4/tools/execution_packages/n3w/t1_ota_s1_06/N3W-T1-Broker-2.1.2-retest-seq4-compressed.zip)

原测试信任已恢复，公钥 SPKI SHA-256 回读为 `587590500cfcc04f16ba8e72b02fdcbd225a8af6cfbe3fbfb07555d3f08d4352`。恢复后复查仍是同一笔 `COMMITTED`，Broker 运行 `2.1.2-3184566d`，运行 ID 为 `sha256:df265f1e2b2e3dc35d5eb194e698c598e01c5ebca370da307b34332f9bf0a563`。Manager 和 HA 的镜像身份与预检一致，两项 MQTT 认证为 `true`，HA 本机未认证 HTTP 为 `401`。证据 `EV-20261203-074`。实机结论适用于本次备用 T1、R2 和该签名候选；生产发布与其他设备验收保持各自的授权和验证范围。
