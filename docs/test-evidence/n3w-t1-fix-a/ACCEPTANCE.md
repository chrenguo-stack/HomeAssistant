# T1-FIX-A 出厂部署与 OTA 权限验收记录

2026-12-23 · [草稿 PR #848](https://github.com/chrenguo-stack/HomeAssistant/pull/848) · 仅供审阅，未合并、部署或发布

**结论**　KF-201、KF-190 已实现并完成下列隔离验证，两项 P1 仍开放。正式出厂、存量批量迁移和实机冷启动均未签收。未使用生产身份或授权。B 批未开始。

## 基线与提交

主仓 b9df0c826b0b2c2c2d3ec55d7a71637b874a510b 是 [定稿 03bd06e1](../n3w-t1-review/REMEDIATION.md) 的祖先。复核归档仅新增文档、登记项和 42 条证据，合计 417 条。保留 N3-L 的 KF-188、EV-20261222-011 至 013 和 EV-20261223-001。T1 沿用 KF-201 和 EV-20261222-053 至 055。合入前重新核对占号。

产品候选 [8d2f7855460445fce1c15e1219cbf3e8e5b4e836](https://github.com/chrenguo-stack/HomeAssistant/tree/8d2f7855460445fce1c15e1219cbf3e8e5b4e836)。后续仅文档和台账。精确构建须重新绑定实际源提交。

|问题|提交与实现|验证边界|
|---|---|---|
|KF-190|9a173e11、c00e25d1、30ffb227、8d2f7855。11 条发现和清理主题，Manager 增加同系统控制订阅、接收和退订，HA 仅新增本系统命令发布。S20 逐项比对保留，Manager 31 条，HA 10 条。|真实 Mosquitto 2.1.2、临时 CA、一次性身份、真实 Unix Socket 和宿主队列。HA 使用 MQTT 客户端，Manager 业务处理使用真实代码和模拟外层服务，未运行完整 HA。|
|KF-201|d79a1d9e、2d46e1bf、6a801d69、872eda2d。F3 构建两种 PYZ，F5 预检在 SSH 前拒绝缺策略或程序错配。F4 使用独立装配动作，接纳槽、独立信任、单元、权限回读和运行自检均受检查。|空目录与真实 Compose、Manager 配置和实例。模拟系统架构、systemd、宿主运行时、UID 999 探测及 HA 自检。未执行完整 F5 实机事务。|

出厂审批计划新增 F4_OTA_ASSEMBLY，使用现有 run ID 派生独立动作编号。原启用证书定时器步骤仍仅启用。新版交付需要装配回读才可进入重启。受控重启期间只允许原 Compose 或交付绑定的候选，保留所有权、模式及其他文件校验。重启验收增加只读挂载与容器内服务身份查询。旧计划不可当作新授权重放。

正式构建由交付方提供 N3W_T1_FACTORY_PUBLIC_POLICY，字段为 updater_version、updater_trust、business_trust。复用两个独立的公钥策略、可信分发地址与最低索引水位。严禁传入私钥。未提供时只生成审阅材料，F5 在变更前停止。已登记主机核对原启动器、接纳槽、双信任及空闲状态。无法匹配时停止，禁止覆盖原身份或降水位。存量版本组合、临时辅助镜像可用性和故障迁移尚须实机核验。

临时辅助容器只读取管理员口令和 CA。原角色增量同步后读回，验证失败尝试撤回本次新增项。Manager 在 IPC 目录存在 factory-pending 时拒绝命令并清空发现，监控自检仍可运行。MQTT 5 保留消息由 Manager 拒绝入队，DynSec 主题 ACL 不区分 RETAIN 位。断电导致临时标记消失、Broker 不可用时撤权未完成、旧版 Manager 不识别标记等情形，均须另行验证。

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

## 隔离工件 SHA-256

|工件|摘要|
|---|---|
|Manager AMD64 测试镜像|89d6e971168a0eda2c535250516d04e2898ff6b833e25fb7a0e81baf47277ea9|
|Mosquitto 2.1.2 Alpine AMD64|ceaa1d541610ed761c1399787c4108d4cfa6eec6a28bdefe4d169c9d675d18ee|
|测试装配清单|45eba32d99bc298bd0c3edb5f89bb8b4c0a06a0a736419c41d78c22044015109|
|recovery.pyz|a93944c4b68d14d71945df62930dd2422b025a3d86d134fa4e2108e649a0f624|
|launcher.pyz（与原复现一致）|5d021fdcde835d8e24cff667c3cf9a25245f81c3c60d62f4f87c36430f4fdf47|

## 复验与回退

Python 3.12、umask 022、项目 dev 和 pairing 依赖、Jinja2、Docker Compose、OpenSSL。仓库根目录以 PYTHONPATH=.:tools:tests/tools 运行 pytest。联测使用 T1_BROKER_LAB=1 和 T1_MANAGER_LAB 指向本次隔离 Manager 镜像。测试辅助容器按云端文件所有者 UID 读取临时 0600 口令。保持正式宿主权限要求。

- 重点入口为 tests/tools/test_n3w_t1_broker_ota.py、test_n3w_t1_core_updater_ha_recovery_deploy.py、test_n3w_t1_f4_activation_host.py、test_n3w_t1_production_v2.py 及 Manager 的 test_service_identity_plan.py、test_mqtt_service.py。
- 未部署时可撤回本分支候选。拆分回退时先撤出厂激活依赖，再撤服务角色变更，保留历史证据。运行时自检失败由既有激活器恢复 Compose 和环境文件，权限同步异常只回退新增项，保留已登记启动器、信任、版本上限和设备数据。
- 后续签收需恢复 GitHub Actions、完成正式输入绑定及 ARM64 构建，另获实机授权后分别验证空白机、存量机和故障恢复。未进行任何实际设备操作、发布、合并或生产授权消费。
