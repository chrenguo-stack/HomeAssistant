# T1-FIX-A 出厂部署与 OTA 权限验收记录

2026-12-23 · [草稿 PR #848](https://github.com/chrenguo-stack/HomeAssistant/pull/848) · 仅供审阅，未合并、部署或发布

**结论**　KF-201、KF-190 已实现并完成下列隔离验证，两项 P1 仍开放。正式出厂、存量批量迁移和实机冷启动均未签收。未使用生产身份或授权。B 批未开始。

## 追加兼容复验 · 9f1d240b

以下为最新结论，后文保留 f77ef95b 的原始失败及处置依据。两项兼容问题已做代码级整改，仍不授权上线。EV-20261223-024 至 027 见台账。

- 06bfc3de 分开验证旧版和当前文件。以 e8b2669d 复核两个旧文件、冻结执行器与原始 SHA，独立绑定当前文件，并证明旧执行器拒绝当前输入。生产模板与相关 144 项通过。[当前 ARM64 Manager](https://github.com/chrenguo-stack/HomeAssistant/actions/runs/51333828171)使用本提交构建的镜像 ID 运行准备和审计。[旧授权隔离](https://github.com/chrenguo-stack/HomeAssistant/actions/runs/51333828210)通过。PR 和主仓不再自动组装旧 LIVE_APPLY 包。手动旧版复验仍需要完全相符的源文件和工件 11665219740，该工件 API 返回 404，历史生产镜像未重新签收。
- 9f1d240b 保留双目录事务格式。新模板检查 N3-L 两个数据库路径、精确挂载、运行模式及其他写入者。三目录使用新版本记录，要求已接纳恢复程序声明对应能力。沿用停写、容量预留、加密备份与逐目录恢复。若 N3-L 数据库、日志或 WAL 字节变化则停止自动回退，保留当前数据并报告需要复核，避免降低防重放和发送序号。即使仅 SQLite 检查点变化也可能触发保护。启用 N3-L 的繁忙系统须另验该边界。禁止在三目录事务未结束时降级恢复程序。
- 21 项 N3-L 隔离测试含第三次目录交换中断、缺件拒绝和序号保护。另有 4 项能力与真实模板测试。扩大回归 1056 通过、2 跳过、1 排除，交付回归 573 通过、1 跳过。临时双公钥构建两次一致，恢复 PYZ 的能力查询通过。固定启动器未变。

## 基线与提交

主仓 b9df0c826b0b2c2c2d3ec55d7a71637b874a510b 是 [定稿 03bd06e1](../n3w-t1-review/REMEDIATION.md) 的祖先。复核归档仅新增文档、登记项和 42 条证据，合计 417 条。保留 N3-L 的 KF-188、EV-20261222-011 至 013 和 EV-20261223-001。T1 沿用 KF-201 和 EV-20261222-053 至 055。合入前重新核对占号。

产品候选 [f77ef95b](https://github.com/chrenguo-stack/HomeAssistant/tree/f77ef95bdd338afa1ba0415f6ae9b27438ba83a1)。精确构建须绑定实际源提交。隔离测试覆盖部分出厂链路，生产 Manager 状态绑定失败，另有可写目录超出备份范围，暂缓交付。

|问题|提交与实现|验证边界|
|---|---|---|
|KF-190|9a173e11、c00e25d1、30ffb227、8d2f7855。11 条发现和清理主题，Manager 增加同系统控制订阅、接收和退订，HA 仅新增本系统命令发布。S20 逐项比对保留，Manager 31 条，HA 10 条。|真实 Mosquitto 2.1.2、临时 CA、一次性身份、真实 Unix Socket 和宿主队列。HA 使用 MQTT 客户端，Manager 业务处理使用真实代码和模拟外层服务，未运行完整 HA。|
|KF-201|d79a1d9e、2d46e1bf、6a801d69、872eda2d、f77ef95b。F3 构建两种 PYZ，F5 预检在 SSH 前拒绝缺策略或程序错配。F4 使用独立装配动作，接纳槽、独立信任、单元、权限回读和运行自检均受检查。|空目录与真实 Compose、Manager 配置和实例。模拟系统架构、systemd、宿主运行时、UID 999 探测及 HA 自检。未执行完整 F5 实机事务。|

出厂审批计划新增 F4_OTA_ASSEMBLY，使用现有 run ID 派生独立动作编号。原启用证书定时器步骤仍仅启用。新版交付需要装配回读才可进入重启。受控重启期间只允许原 Compose 或交付绑定的候选，保留所有权、模式及其他文件校验。重启验收增加只读挂载与容器内服务身份查询。旧计划不可当作新授权重放。

正式构建由交付方提供 N3W_T1_FACTORY_PUBLIC_POLICY，字段为 updater_version、updater_trust、business_trust。复用两个独立的公钥策略、可信分发地址与最低索引水位。严禁传入私钥。未提供时只生成审阅材料，F5 在变更前停止。已登记主机核对原启动器、接纳槽、双信任及空闲状态。无法匹配时停止，禁止覆盖原身份或降水位。存量版本组合、临时辅助镜像可用性和故障迁移尚须实机核验。

临时辅助容器只读取管理员口令和 CA。原角色增量同步后读回，验证失败尝试撤回本次新增项。Manager 在 IPC 目录存在 factory-pending 时拒绝命令并清空发现，监控自检仍可运行。MQTT 5 保留消息由 Manager 拒绝入队，DynSec 主题 ACL 不区分 RETAIN 位。断电导致临时标记消失、Broker 不可用时撤权未完成、旧版 Manager 不识别标记等情形，均须另行验证。

## 影响签收的兼容问题

1. [生产 Manager 状态绑定](https://github.com/chrenguo-stack/HomeAssistant/actions/runs/51322505969/job/158549002256)未通过。在独立的 b9df0c82 归档中单跑 tests/tools/test_n3w_t1_production_stack_staging.py::test_frozen_source_hashes_match_repository 同样失败。e25921ee 引入 N3-L 后，production/docker-compose.yml 与 n3w_t1_clean_product_deployment_gate.py 的摘要分别由 cba9c32b、c423684f 变为 62158e4d、37c3043e。旧执行包的授权范围未变。本次未重写冻结摘要。建议新版本单独评审和绑定，禁止复用旧授权。
2. 将主仓和候选的 docker-compose.fresh.yml 分别用 Docker Compose 全 profile 渲染，把 Manager volumes 传入 n3w_t1_core_updater_host._validate_manager_data_mounts(runtime=False)，两者均触发 manager_data_writable_mount_unscoped。即使 N3-L 功能默认为关闭，/var/lib/greenhouse-manager/n3l 仍可写。Manager 变更前检查与 Broker 监控使用同一校验。F4 只验证交付模板和容器挂载相符，不授予 Updater 更广的数据变更范围。建议先评审 N3-L 数据归属、停写、备份范围和一致回退，分别验证启用、禁用与存量迁移，保留对未知可写目录的拒绝。未解决前不得承诺这两类升级。
3. 正式策略变量的仓库查询返回 403，不能由构建成功推定生产策略已绑定。合成密钥只验证构建与拒绝逻辑。空白机、存量机均未签收。未触碰生产设备、实际密钥或生产发布设置。

## 测试证据

以下编号统一使用 EV-20261223- 前缀，详见[台账](../index.jsonl)。各轮覆盖重叠，不累计计数。

|编号|结果与适用范围|
|---|---|
|002、003|在 03bd06e1 运行历史 3b3c5b64 的 check_fresh_ota.py 和 check_broker.py。基础模板 0/3，对照 3/3。历史六项 MQTT 5 返回 135。临时 TLS 目录调整为容器可遍历。|
|004、008|真实 TLS 角色和回执。11 条发布及空载荷清理，拒绝跨系统、无关节点、伪造状态和未知发现。撤销部分权限后注入验证异常，回读还原，再次同步。实际重启 Broker。合成签名 CHECK 进入 QUEUED，未执行升级。|
|005、006、007|初轮 401 通过，1 项 Docker 路径失败。仅在测试进程将 /usr/bin/docker compose 映射到 /usr/local/bin/docker compose。扩大回归 1030 通过，跳过 Docker 专用释放、冻结 HA 包，缺 U1_MANAGER_PACKAGE_DIR 排除 1 项历史精确输入。容器构建首次受 CA 链阻塞，临时 BuildKit 挂载云端 CA 后成功，保留 TLS 校验。|
|009、011、015|全量 Manager 初测 1669 通过、8 项 S20 失败。修复后 1677 通过，新增入口保护后最终 1678 通过，Ruff 通过。按 Stage2C2 CI 编译 C++ 模拟节点。|
|010|6a801d69 的 Actions 25 项失败、3 项跳过。[快速门](https://github.com/chrenguo-stack/HomeAssistant/actions/runs/51262093111)、[Manager](https://github.com/chrenguo-stack/HomeAssistant/actions/runs/51262092221)、[F4](https://github.com/chrenguo-stack/HomeAssistant/actions/runs/51262093130) 的注释均指向账户付款或支出限额导致作业未启动。未变更付费设置，未启用重型门。|
|012、014|交付、权限和相关回归各 573 通过、1 项专用 sshd 跳过。最终在 8d2f7855 复验。模拟失去成功回复、授权防重放、三处登记中断、监控失败恢复原配置、重装、版本上限和缺槽拒绝。CI 策略检查 84 项工作流无错误。|
|013|同一候选、合成双公钥、测试版本 0.2.0 与 AMD64 镜像 ID 两次独立构建，清单一致，恢复程序能力入口实际执行。只验证构建器，非 ARM64 产物。|
|016|80f3a879 远端恢复运行。[ARM64](https://github.com/chrenguo-stack/HomeAssistant/actions/runs/51263541600)、[出厂包](https://github.com/chrenguo-stack/HomeAssistant/actions/runs/51263541584)、Manager、S20、HA、F4、F5 通过，状态绑定失败。|
|017、018|F4 对真实 Compose 转换的 inspect 测试数据报 manager_mount_contract_invalid。f77ef95b 按新出厂契约精确检查 N3-L 数据、可信局域网与注册 TLS 三个挂载。装配前后验证通过，逐项反转 Manager 读写属性均被拒绝。重建两次合成包一致，Ruff 通过。|
|019、020|f77ef95b 关联回归 573 通过，专用 SSH 跳过。两个基线兼容问题复现，见上。|
|021、022|在测试期间追加台账，历史授权校验先报 tracked_worktree_dirty，1032 通过、1 失败。用 git worktree add --detach 新建同提交干净目录复跑，1033 通过，2 跳过、1 排除。HA Docker 释放和冻结归档由 [HA 目标绑定](https://github.com/chrenguo-stack/HomeAssistant/actions/runs/51322506226)验证，U1 专用输入由 [Manager A/B](https://github.com/chrenguo-stack/HomeAssistant/actions/runs/51322505962)验证。|
|023|f77ef95b 于 11:44 UTC 的远端快照，27 个工作流通过，生产 Manager 状态绑定失败，[M2 节点认证实验](https://github.com/chrenguo-stack/HomeAssistant/actions/runs/51322506191)仍运行。已通过 [Manager](https://github.com/chrenguo-stack/HomeAssistant/actions/runs/51322506094)、[S20](https://github.com/chrenguo-stack/HomeAssistant/actions/runs/51322506247)、[F4](https://github.com/chrenguo-stack/HomeAssistant/actions/runs/51322506168)、[F5](https://github.com/chrenguo-stack/HomeAssistant/actions/runs/51322505842)、[HA 隔离](https://github.com/chrenguo-stack/HomeAssistant/actions/runs/51322505876)及下列构建。达到三次查询上限，后续复核时按运行链接补记，未计为全绿。|

## GitHub 隔离构建

下表为 f77ef95b 的 Actions 工件元数据，摘要来自 GitHub。限期保存，未进行本地整包复算。禁止据此部署。

|工件|工件 ID|SHA-256|
|---|---|---|
|[出厂包](https://github.com/chrenguo-stack/HomeAssistant/actions/runs/51322506179)|17656709679|1c7ffac3c9baaace172e24d4b5433e28675ce6a08ddbe494e6c8a19782a4425c|
|[ARM64](https://github.com/chrenguo-stack/HomeAssistant/actions/runs/51322505845)|17656654335|1c2fce7f4ad53baae571422d45ce6fb7b2e5741706f650a1d8bf1414c046b84b|
|Manager OTA 候选|17659065485|69ae98743b698361f6015f402ed9a4feb24200ef8d6b73935f9d2d2dca283ac4|
|[F4 控制包](https://github.com/chrenguo-stack/HomeAssistant/actions/runs/51322505865)|17657008491|0e0d57f64571ac5d6d33c39177bc65d8e43cd3c506db95f8f876a4cf9a913217|
|F4 重启后控制包|17659040077|6abf43409fc50a808732d30fc792dbd40ba6bb7eb0ae06710d8ca6f3095aa9c5|

## 隔离工件 SHA-256

|工件|摘要|
|---|---|
|Manager AMD64 测试镜像|89d6e971168a0eda2c535250516d04e2898ff6b833e25fb7a0e81baf47277ea9|
|Mosquitto 2.1.2 Alpine AMD64|ceaa1d541610ed761c1399787c4108d4cfa6eec6a28bdefe4d169c9d675d18ee|
|8d2f7855 测试装配清单|45eba32d99bc298bd0c3edb5f89bb8b4c0a06a0a736419c41d78c22044015109|
|f77ef95b 测试装配清单|d0b738271576c4a2d3e9a8911f1429793f03ccd22a73f9f265267995349e3e97|
|recovery.pyz|a93944c4b68d14d71945df62930dd2422b025a3d86d134fa4e2108e649a0f624|
|launcher.pyz（与原复现一致）|5d021fdcde835d8e24cff667c3cf9a25245f81c3c60d62f4f87c36430f4fdf47|

## 复验与回退

Python 3.12、umask 022、项目 dev 和 pairing 依赖、Jinja2、Docker Compose、OpenSSL。仓库根目录以 PYTHONPATH=.:tools:tests/tools 运行 pytest。联测使用 T1_BROKER_LAB=1 和 T1_MANAGER_LAB 指向本次隔离 Manager 镜像。测试辅助容器按云端文件所有者 UID 读取临时 0600 口令。保持正式宿主权限要求。

- 重点入口为 tests/tools/test_n3w_t1_broker_ota.py、test_n3w_t1_core_updater_ha_recovery_deploy.py、test_n3w_t1_f4_activation_host.py、test_n3w_t1_production_v2.py 及 Manager 的 test_service_identity_plan.py、test_mqtt_service.py。
- 未部署时可撤回本分支候选。拆分回退时先撤出厂激活依赖，再撤服务角色变更，保留历史证据。运行时自检失败由既有激活器恢复 Compose 和环境文件，权限同步异常只回退新增项，保留已登记启动器、信任、版本上限和设备数据。
- 后续签收需解决两项兼容问题、完成正式输入绑定及工件复验，另获实机授权后分别验证空白机、存量机和故障恢复。未进行任何实际设备操作、发布、合并或生产授权消费。
