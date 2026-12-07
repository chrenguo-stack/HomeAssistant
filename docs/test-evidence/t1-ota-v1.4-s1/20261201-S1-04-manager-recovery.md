# S1-04 Manager 数据范围与恢复

S1-03 出口由 EV-20261201-021 验证。S1-04 从 PR #12 的 `dcf563dc50f3c7d39f0285656255be45d8fb20d0` 开始。本检查点涵盖 Manager 安装认领之前的数据与写入者校验。

## 已核对的数据与写入者

- 生产 Compose 源文件中的 Manager 有两个可写 bind mount，分别是 `/var/lib/greenhouse-manager/manager` 和 `/var/lib/greenhouse-manager/n3w`。前者容纳配对与历史共用的 SQLite 库，后者容纳回放、Relay 授权、信任与凭据生命周期数据库，以及 Relay 密钥目录。信任和凭据生命周期数据库的默认路径由 Manager 的 Settings 提供。静止备份需要纳入这些目录中的 SQLite 伴随文件与密钥资料。
- Manager 与 HA 由同一个 systemd 应用服务停启。HA 使用自己的持久目录。Broker 由独立服务管理。Manager 恢复需要保留两个 peer 的镜像身份和各自数据。
- 认领前对照渲染后的 Compose 和运行中 Manager 的持久路径、可写 bind mount、只读容器根文件系统和重启策略。运行中的其他 Docker 容器若通过可写挂载覆盖 Manager 数据目录、子目录或上级路径，拒绝认领。只读观察挂载仍可用。此校验覆盖 Docker 挂载，宿主侧写入约束与停服后复核属于后续恢复实现。

## 本地验证

源码提交 `573e71ac688093520fd000fa7b209e92ab304ddd`，tree `0811b704ab474dfebfa73fa41c92be73f125bf2d`。

- 7 项定向用例通过。合法布局从 Generic V2 plan 入口通过。挂载遮挡、额外可写挂载、运行中来源或数据库路径漂移、第二个可写容器和自动重启，从 Generic V2 apply 入口在任何账本认领与停服前被拒绝。
- 从 Manager 和 HA 工作流收集的本地源码回归共 27 个测试文件，595 项通过。冻结 HA 工件用例在本地跳过，由 GitHub Actions 提供工件。
- 使用合成环境值运行 Docker Compose v2.40.3 的 `config`，确认当前 Manager 布局可被新校验识别。该命令仅渲染配置。

EV-20261201-022 记录此检查点。下一步是用静止和动态容量证据建立恢复点，将备份发布和恢复进度写入现有 Generic V2 账本，然后接入开机和定时补验。S1-04 出口尚未验收。

## 静止备份原语试验

试验沿用现有 `ProtectedHaDataBackup` 的加密、认证与暂存恢复实现。在本地临时目录使用合成系统根密钥和两笔按目录角色派生的事务标识。分别创建 `manager-state.sqlite3` 和 `replay.sqlite3`。启用 `journal_mode=wal`，禁用自动 checkpoint，提交记录后直接退出合成写入进程，留下实际 WAL 与 SHM。第二个目录另有合成 Relay 密钥文件。

- 对两个目录分别执行计数、加密落盘和认证暂存恢复。实写归档大小均等于回报的计数字节数。主库、WAL、SHM 和嵌套文件的内容逐字节匹配。对暂存树的副本打开 SQLite，读到了最后一条 WAL 提交记录。
- 复用范围包括静止流计数和 SQLite 私有核验副本。核验副本、加密归档和恢复暂存分别占空间，后续容量检查要覆盖各自所在文件系统。
- S1-04 仍需接入 Generic V2，在停服后复核静止状态，按实际空间建立恢复点，在账本中记录多目录恢复进度，并验证开机接管与前代补验。试验对应 EV-20261201-023。

## GitHub Actions 检查点

验证 head `ffe7c71dc7c089c7ddf54028fae9157f2df386a9`，tree `abd48824b6e5dc186697ac057974b7b39f22773a`。源码、测试和 CI 配置与本地验证提交 `573e71ac` 一致。

- Manager source、exact-manager-slice、KF-144 successor package 和 pre-U1 V2 simulation 均通过。[Manager A-to-B](https://github.com/chrenguo-stack/HomeAssistant_Anti/actions/runs/46606492511)
- HA source 和 exact-binding 均通过。后者验证了冻结 HA 归档。[HA target-binding](https://github.com/chrenguo-stack/HomeAssistant_Anti/actions/runs/46606492595)
- 独立 HA exact-artifact 作业跳过。当前权威、仓库安全、快速源码/精确闭环及 T1 部署门禁检查均通过。作业与工件摘要归档为 EV-20261201-024。[独立 HA exact-artifact](https://github.com/chrenguo-stack/HomeAssistant_Anti/actions/runs/46606492262)

## Manager 静止备份接入与本机恢复

源码 `949e41267c9423bb58c298d14b28ad3d3ddad42f`，tree `f8c8ff08de6f8997f6732ac932a06c4afbe19873`。Manager INSTALL 先核对已加载的启动条件及包能力，再认领现有 Generic V2 事务。安装停止 Manager/HA 的共享服务后核对停服和 Docker 写入者，以本笔事务和目录角色为两份加密归档绑定身份。生产路径沿用宿主系统根密钥。

- 计数使用与加密写入相同的归档流。SQLite 核验副本、加密输出、前代恢复暂存分别检查实际可用空间，并核对共用文件系统上的空间重叠。备份完成后核对归档实写大小、认证摘要与绑定目录。两个恢复点进入同一账本后，才允许发布目标绑定并启动新版。
- Manager 事务的服务启动条件需要持有进程提供一次性许可，同时验证阶段、镜像引用和本机镜像 ID。缺席或错误许可会阻止启动。已准备的临时归档或残留许可本身不能授权继续。
- 只要新版尚未写入，空间不足和备份中断路径使用原数据启动旧版。测试从备份中断后的持久记录通过显式 `rollback` 继续，旧版健康验证后才写 `ROLLED_BACK`。
- 新版写入后失败，先停止必要服务，再用已认证备份恢复两个 Manager 目录。逐目录持久保存暂存 inode 和发布进度，故障注入中断于交换后、发布记录写入前。恢复据实认领已发布目录，避免重复交换。恢复后的 SQLite 主库、WAL、SHM 和最后一笔记录均通过读回；HA/Broker 保留原镜像身份。
- 改写过的加密归档会拒绝恢复。旧版无法安全启动时事务保持待恢复状态。加密归档和换出的失败目标数据保留在本笔私有目录。
- 完整回归覆盖 28 个源测试文件，共 605 项通过。冻结 HA 工件用例本地跳过。另对源码构建的恢复 pyz 运行 `--manager-recovery-capability`，确认归档中可加载 Manager 启动守卫。初次完整回归在 `1123513a` 通过 602 项，3 个历史 HA 模拟失败，1 项跳过。根因是通过测试入口运行的历史 HA Generic V2 路径调用了新的 Manager 备份钩子。修正后，Manager 与历史 HA 的 14 项定向场景通过。

EV-20261201-025 和 EV-20261201-026 分别记录初次回归和修正后回归。当前仍需完成开机、定时的自动接管和前代健康证据持续补验。所有数据与中断场景均来自隔离宿主模拟。

## 静止备份的精确包 CI

验证 head `76960bed8a1d1bbf7597b108cffa941ca3d931da`，tree `9c51cdcedb294db87add5f76f3169b24c6386709`。源码、测试与工作流对应 `949e41267c9423bb58c298d14b28ad3d3ddad42f`。本地另按 Manager 工作流的两种模块清单构建 pyz，验证两个独立包均可加载 Manager 数据恢复模块。

- Manager 的 source、exact-manager-slice、KF-144 successor package 和 pre-U1 V2 simulation 均通过。[Manager A-to-B](https://github.com/chrenguo-stack/HomeAssistant_Anti/actions/runs/46610351231)
- HA 的 source 和 exact-binding 均通过，后者验证了冻结 HA 工件。独立 HA exact-artifact 作业跳过。[HA target-binding](https://github.com/chrenguo-stack/HomeAssistant_Anti/actions/runs/46610351299) · [独立 HA exact-artifact](https://github.com/chrenguo-stack/HomeAssistant_Anti/actions/runs/46610351034)
- 当前权威、仓库安全、快速源码与精确闭环、部署门禁检查通过。结果与工件摘要归档为 EV-20261201-027。

S1-04 当前进入开机、定时接管和旧版健康补验的实现步骤。

## Manager 开机与定时接管和旧版健康补验

实现源码 `62436b85edf59444712b4a4e73381a99fc2c7bd2`，tree `5ebdcb690cc6137d5f682a42f6ae35564c9dc2af`。现有恢复包、开机服务及 30 秒定时器处理同一份 Generic V2 活动记录。接管入口取现有目录锁后重读活动事务。新 Manager 安装认领前要求启动条件匹配、精确恢复包已加载、开机恢复和定时器已启用。

- 开机与定时入口分别覆盖备份中断后的接管。安装进程仍持锁时，接管不会启动服务。安装进程退出后，安全启动旧版并验证，已消费授权保持原样。
- Manager 目标失败后，旧版启动和证据验证分别执行。旧版数据目录与运行身份已确认但 MQTT 证据暂缺时，状态为 `ROLLING_BACK / PREDECESSOR_HEALTH_PENDING`。现有版本、挂载、镜像身份、MQTT、HTTP 和 A1 检查全通过后，才写 `ROLLED_BACK`。
- 连续 12 次定时分派均通过。每次新建执行器复用同一持久事务，证据相同期间没有反复写账本、停服、切换绑定、恢复目录或重放授权。证据可用后，下一轮自动终态化。旧版恢复后产生的新数据不被覆盖。
- 模拟恢复进程在旧版启动后、健康待验证阶段落盘前退出。后续执行器识别已运行的旧版，只补查证据。模拟主机重启时，允许本次启动的一次旧版启动，已发布的数据恢复保持有效。相同 boot 内确认已启动的旧版后来停止时，报告需要核对，定时补验不循环重启。
- 对合成启动许可持有进程执行实际 SIGKILL。普通文件仍可见，启动条件拒绝失去内核锁的许可，开机分派恢复正确旧版。实际目录交换、恢复点复核和 SQLite 读回均在隔离文件系统执行。
- 可确认的镜像或受保护数据漂移报告 `PROVEN_FAIL` 并保持恢复责任。暂缺证据报告 `EVIDENCE_UNAVAILABLE`。既有 HA、Broker 分派和历史事务回归通过。

完整本地回归为 28 个测试文件、611 项通过、1 项冻结 HA 工件用例跳过。自包含恢复包的本地模拟安装验证两条 systemd 单元包含 Manager 账本条件，隔离的 pyz 可读取 Manager 恢复能力。辅助 `systemd-analyze verify` 因 Cloud 的 `/run` 只读在解析前退出。验证范围为主机源级、隔离文件系统和 systemd 分派模拟。EV-20261201-028 记录此检查点。

## S1-04 精确包 CI 与源码级出口

验证 head `4c1067203b68437db5e3180f5f717647ae007b4c`，tree `25131615265f4242b44f30c1010235b70796ec58`。源码、测试和工作流与本地通过的 `62436b85edf59444712b4a4e73381a99fc2c7bd2` 一致。

- Manager 的 source、exact-manager-slice、KF-144 successor package 和 pre-U1 V2 simulation 均通过。[Manager A-to-B](https://github.com/chrenguo-stack/HomeAssistant_Anti/actions/runs/46650231021)
- HA 的 source 和 exact-binding 均通过，后者验证了冻结 HA 归档。独立 HA exact-artifact 作业跳过。[HA target-binding](https://github.com/chrenguo-stack/HomeAssistant_Anti/actions/runs/46650231355) · [独立 HA exact-artifact](https://github.com/chrenguo-stack/HomeAssistant_Anti/actions/runs/46650232059)
- 当前权威、仓库安全、快速源码/精确闭环与部署门禁均通过。另在隔离临时目录使用 `systemd-analyze --user verify` 成功解析两个服务和定时器，依赖使用合成单元。作业与工件摘要归档为 EV-20261201-029。

S1-04 的源码和隔离回归出口完成。S1-05 等下一步指令。
