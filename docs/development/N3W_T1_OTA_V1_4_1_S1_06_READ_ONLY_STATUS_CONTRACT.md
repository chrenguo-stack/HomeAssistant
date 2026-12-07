# S1-06 宿主 OTA 只读状态合同

`gh.n3w-t1-ota-status-request/1` 支持精确的 `schema` 和 `operation` 两字段，操作值为 `status`。通过现有 Unix 套接字读取，沿用 Manager peer UID 校验。宿主操作员可在有权限的本机 shell 使用 `ha-recovery.pyz --product-status` 读取同一份 JSON，应用服务停机期间仍可调用。HA 旧 `status` 和 `status_with_version` 的请求和响应继续按原 schema 工作。

## 响应 `gh.n3w-t1-ota-status/1`

| 字段 | 含义 |
| --- | --- |
| `transaction_state_available` | 四份现用账本可读取、通过验证，并且容器取样前后的账本快照一致。为 `false` 时，事务状态未知。 |
| `active_component` | 当前唯一活动账本的组件。为 `null` 时，结合 `transaction_state_available` 判读空闲或未知。 |
| `components` | `manager`、`homeassistant`、`broker` 各自的记录。活动组件和其他组件的终态独立展示。 |

每个组件记录包含以下字段。

- `transaction_status` 与 `phase` 来自该组件的现用账本。空账本显示 `IDLE`，账本不可用时显示 `UNKNOWN`。`COMMITTED`、`ROLLED_BACK` 和 Broker 的 `PREPARE_REJECTED` 是各自的持久终态，优先于阶段标签。
- `recovery_required` 表示宿主承担恢复责任。为 `null` 时缺少可验证的账本状态。恢复责任与实际容器停机是独立事实。
- `running` 由一次有时限的本机 Docker 运行容器列表取得。一笔匹配容器为 `true`，列表明确无匹配为 `false`，重复匹配或观测失败为 `null`。Compose 一次性容器不计入服务状态。
- `running_image_tag` 是运行列表中归属该组件且符合本地产品镜像命名的标签。无法验证标签时为 `null`。终态记录中的目标或前代标签不会用于填补这个字段。
- `media_state` 对 Manager 和 Broker 为 `NOT_APPLICABLE`。HA 依账本显示 `NOT_REQUESTED`、`AWAITING_BINDING`、`BINDING_RECORDED`、`CAPACITY_BLOCKED`、`EJECT_NOT_VERIFIED` 或 `UNKNOWN`。已记录绑定不表示介质当前在位。终态后仍需取得明确卸载证据才可提示拔盘。

只读投影只输出上述字段，不公开原始账本、主机路径、授权、USB 身份或内部摘要。查询不创建或推进事务，不获取写锁，不执行挂载或业务健康探针。启动与定时恢复仍由宿主执行器推进。

## Manager 与 HA Update

Manager 通过现有本机套接字读取产品状态，校验响应 schema、三组件字段和活动组件一致性，再把状态作为 `product_ota_status` 发布到现有 HA Update JSON 属性主题。该属性携带宿主响应中的字段，另含 Manager 验证时记录的 UTC `observed_at`。MQTT 保留的是带时间的快照。在 Manager 或 HA 停机时，宿主仍可通过 `--product-status` 读取状态。

宿主版本不支持该协议、请求失败或响应无效时，Manager 发布 `product_ota_status: null`，覆盖该设备原有的保留快照。宿主能返回有效响应但账本不可用时，Manager 保留 `transaction_state_available: false` 与仍可观测的运行信息。HA Update 原有状态、准备和安装判定继续使用旧 HA 协议，现有 MQTT 命令主题不变。

## 归档终态

`gh.n3w-t1-ota-status-request/2` 仍只接受 `status`。对应响应 `gh.n3w-t1-ota-status/2` 在每个组件下追加 `archive_state_available` 和 `archived_terminal`。维护人员可用 `ha-recovery.pyz --product-status-with-history` 读取同一响应。原 `--product-status` 及 /1 请求保留原字段。Manager 优先请求 /2，收到旧宿主明确拒绝该请求格式时回退 /1。

`archived_terminal` 仅包含 `transaction_status` 与 `phase`。宿主从既有归档中按文件名记录的归档顺序选择最近有效结果，校验私有目录、文件元数据、归档摘要和适用的事务格式。归档中的活动准备记录跳过。同一秒内的归档结果冲突、最新候选损坏或扫描未完成时，受影响组件的 `archive_state_available` 为 `false`，结果为 `null`。已完成查找且没有终态时，标志为 `true`，结果为 `null`。查找采用有时限的只读扫描，单份归档读取上限为 1 MiB。

当前账本字段、运行容器信息、恢复责任和介质状态仍由各自来源确定。归档结果独立呈现，即使其它组件处于活动状态。Broker 归档中的 `PREPARE_REJECTED` 表示准备被拒绝。

## 绑定介质的在位观测

`gh.n3w-t1-ota-status-request/3` 接受同样的 `status` 请求，响应 `gh.n3w-t1-ota-status/3` 在 /2 基础上为每个组件增加 `bound_media_presence`。宿主维护命令为 `ha-recovery.pyz --product-status-with-media`。Manager 优先请求 /3，旧宿主明确拒绝请求格式时依序回退 /2、/1。已有两项宿主命令和旧协议保留原字段。

| 值 | 可验证含义 |
| --- | --- |
| `NOT_APPLICABLE` | Manager 和 Broker 更新不使用绑定介质。 |
| `NOT_BOUND` | 已验证当前 HA 状态，没有已绑定文件系统。 |
| `OBSERVED` | 当前 HA 账本的文件系统 UUID 唯一匹配主机设备拓扑和已初始化的 udev 缓存；匹配的是 USB 上的 ext4 文件系统，且设备节点与设备号一致。 |
| `NOT_OBSERVED` | 本次清单和缓存中没有找到匹配的绑定文件系统。 |
| `UNKNOWN` | 当前账本不可确认、读数期间账本改变，或设备清单及缓存无法提供可信结果，例如超时、多个匹配、匹配内部存储或设备标识变化。 |

仅有可核验的 HA 绑定时才查询设备清单。查询使用 `lsblk` 的拓扑字段和 `udevadm info` 的缓存属性，总预算为 250 毫秒。匹配后核对设备节点元数据，不打开块设备或介质文件。USB UUID、设备号、路径和 udev 原始属性均不会发布。在位观测只描述本次读取，安装与恢复仍走其现有的原盘和工件核验。

## 恢复进程的临时挂载卸载

恢复进程只在与宿主初始挂载命名空间隔离时创建临时只读挂载。直接在宿主挂载命名空间运行恢复命令且原盘没有挂载时，返回等待介质，交由隔离的定时恢复服务处理。创建临时挂载后，先从内核挂载表确认目标、挂载 ID、设备号、文件系统和只读选项，再读恢复材料。退出时在同一个事务锁下重核挂载身份，常规卸载后确认该挂载 ID 与目标均已消失。挂载变化、卸载失败或读数不完整会报告收尾待复核。已持久化的业务终态继续保留。

上述确认只覆盖恢复进程自己的挂载视图。准备和安装沿用外部已有挂载，账本没有记录该挂载的管理归属。整盘安全拔除需要覆盖外部挂载、其它挂载视图及后续使用者，并取得与事务和原盘绑定的卸载凭据。旧状态响应的 HA 终态仍返回 `EJECT_NOT_VERIFIED`。独立的产品面板读取[绑定整盘释放凭据](N3W_T1_OTA_V1_4_1_S1_06_PRODUCT_ACTION_AND_EJECT_CONTRACT.md)。

## 绑定盘可见挂载

`gh.n3w-t1-ota-status-request/4` 仍只接受 `status`。响应 `gh.n3w-t1-ota-status/4` 在 /3 基础上增加每组件的 `bound_media_mounts`。维护命令为 `ha-recovery.pyz --product-status-with-mounts`。Manager 在旧宿主明确拒绝请求格式时依次回退 /3、/2、/1。

宿主先完成 /3 的绑定盘匹配，再取设备清单中该物理盘及其列出的子设备号。以 150 毫秒预算抽样 `/proc/<pid>/mountinfo`，每份挂载表最多读 512 KiB，同一可见挂载命名空间只计一次。读取前后的命名空间标识需要一致。查询不打开设备、访问介质文件或读进程打开的文件描述符。

- `MOUNT_SEEN` 表示在当次读取的可见命名空间发现匹配设备号的挂载，包括同盘其它分区。
- `NO_MOUNT_SEEN` 表示当次已读取的可见命名空间中没有匹配挂载。这项观测不证明不可见或暂时没有进程的命名空间状态，也不证明后续没有读写者。
- `UNKNOWN` 表示盘未能匹配或挂载表读数不完整，例如命名空间变化、权限不足、格式错误或超时。无绑定时返回 `NOT_BOUND`，Manager 与 Broker 返回 `NOT_APPLICABLE`。

只发布枚举值。状态 /4 的挂载采样保留 `EJECT_NOT_VERIFIED`。整盘释放由宿主单独核验并记录。

## HA OTA 执行器的介质访问边界

安装预检在现有事务锁下重读安装请求与事务 ID，之后才读安装授权、查找原盘并构建介质提供方。容量等待的定时重测先在锁下核对选中的 U3 账本，再测容量及写入结果。U11 验收重试在锁下再次确认事务 ID 和重试时间，之后才解析原盘挂载。旧的定时任务遇到终态、新事务或仍在等待的重试时，不进入该笔介质访问。

这些约束覆盖 OTA 执行器的三个入口。外部进程的挂载归属及后续读写仍需要独立证据，公开介质状态继续使用现有合同。

## 宿主统一维护入口

恢复包的 `product-update <component> <action>` 命令一次接收一个组件。组件为 `manager`、`homeassistant` 或 `broker`。操作为 `check`、`prepare`、`install` 或 `status`。命令需要宿主 root，响应为 `gh.n3w-t1-ota-product-action/1`。

| 组件 | 检查和准备 | 安装 |
| --- | --- | --- |
| Manager | 显式目标及基线清单。检查保护目录中的本地签名发布、兼容性和镜像归档；准备复核已供应的本地材料。 | 同一目标和基线，附检查返回的发布 ID、现有授权 ID 及确认值。执行器在事务锁下核对发布 ID 后才进入已有安装逻辑。 |
| Home Assistant | 显式发布 ID。检查宿主签名 pin 和运行前代，准备通过已有 HA 持久意图。 | 显式发布 ID 及确认值，记录已有 HA 安装意图。输出的 `INTENT_ACCEPTED` 表示已提交给宿主流程，已有介质准备及主机安装授权仍必需。 |
| Broker | 显式目标及基线清单。检查复用准备的只读兼容性与签名验证，准备进入已有 Broker 暂存路径。 | 以准备返回的事务 ID、现有授权 ID 和确认值选择本笔事务；执行器在事务锁下拒绝已更换的事务。 |

三个组件的状态命令使用产品状态 /4，保留系统当前活动组件。HA 设备页的「系统更新状态」使用现有 MQTT 属性发布相同的只读三组件快照，旧 HA 准备和安装入口继续使用既有权限。宿主签名保护目录、显式授权、事务互斥和现有恢复执行器继续承担准入及恢复。普通用户的 Manager 与 Broker 候选和意图、以及独立的 USB 凭据投影，见[产品操作与拔除合同](N3W_T1_OTA_V1_4_1_S1_06_PRODUCT_ACTION_AND_EJECT_CONTRACT.md)。
