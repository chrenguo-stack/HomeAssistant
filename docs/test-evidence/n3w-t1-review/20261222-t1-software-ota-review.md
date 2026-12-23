> **历史复核与审议原文** · [V2.0 定稿与编号对照](REMEDIATION.md)优先。下文 T1 出厂装配旧号 KF-188 现为 KF-201。T1 原 EV-20261222-011、012、013 依次映射至 053、054、055。N3-L 记录不变。

# N3-W · T1 软件环境与 OTA 专项复核

2026-12-22　｜　首批 T1-01 及关联模块的云端回归　｜　REVIEW_ONLY

**结论：全新安装的基础服务配置通过部署检查，但按 R10-04 路线 A 还不能证明交付后即可使用系统 OTA。** 建议在交付清单中暂停这一项承诺，保留已通过的备机升级结论。已安装设备有独立迁移历史，本报告没有采集任何现场状态。

## 1. 出厂流程缺口 · KF-188，建议 P1，开放

[路线 A 第 34 行](../t1-ota-v1.4-s4/20261207-R10-04-release-package-and-authority-prep.md#L34)将部署载荷和三镜像包列为完整输入，称其中已含 V1.4.1 恢复底座。沿正式候选追踪发现以下差异。

1. [出厂打包](../../../.github/workflows/n3w-t1-fresh-bootstrap-deployable-payload-ci.yml#L145-L176)复制基础 Compose、HA 的 MQTT 初始化组件及基础服务。[三镜像回读](../../../.github/workflows/n3w-t1-fresh-install-exact-arm64-ci.yml#L386-L392)只接受三份镜像和 binding.json。复核 F3 部署、首次配备、F4 激活及 F5 V2 装配入口，未找到补装 OTA 恢复包和登记固定启动器的步骤。
2. [恢复构建器](../../../tools/n3w_t1_core_updater_ha_recovery_deploy.py#L129-L184)另行加入 OTA 启用变量、宿主通信目录和 HA 监控配置。[固定启动器](../../../tools/n3w_t1_core_updater_ha_recovery_deploy.py#L926-L932)又需独立构建。普通恢复包和启动器都使用文件名 `ha-recovery.pyz`，用途和摘要不同，不能按文件名互换。[恢复包 CI](../../../.github/workflows/n3w-t1-core-updater-homeassistant-target-binding-ci.yml#L160-L176)使用默认构建，未传入 `--updater-bootstrap`。
3. Manager 在 [配置读取处](../../../host/greenhouse-manager/src/greenhouse_manager/runtime/config.py#L333-L336)默认关闭系统 OTA。[运行入口](../../../host/greenhouse-manager/src/greenhouse_manager/runtime/n3w_manager_runtime_wiring.py#L586-L595)在未启用时直接返回空值。基础服务可用与完整 OTA 接入需分别验收。

### 独立复现

[复现脚本](https://github.com/chrenguo-stack/HomeAssistant/blob/3b3c5b64424abb407e8d87b1ccfd485b7c38a3ea/docs/test-evidence/n3w-t1-review/check_fresh_ota.py)使用对应提交的构建器、Compose v2.40.3、配置读取器和 Manager 实例构建函数。使用合成身份，替代私密文件读取，不连接任何设备。对照组由同一份源码的普通恢复构建器生成，并通过既有配置差异校验。

| 输入 | 基础部署检查 | Manager OTA 实例 | 宿主通信挂载 | HA 监控挂载 |
|---|---|---|---|---|
| 2574a367 全新安装 | 通过 | 无 | 无 | 无 |
| 2574a367 独立恢复配置 | 不适用 | 有 | 有 | 有 |
| 21fe9a65 全新安装 | 通过 | 无 | 无 | 无 |
| 21fe9a65 独立恢复配置 | 不适用 | 有 | 有 | 有 |

在目标检出目录激活对应虚拟环境，运行 `python <复现脚本路径>`，脚本路径指向审阅分支中的文件。两版均返回 1，表示基础模板单独使用时缺少接入条件。该检查没有启动容器，也没有推断任何实机一定故障。若出厂线另有独立步骤，应核对其版本、物料、日志和验收回执。

**建议整改与关闭条件**

- 明确全新安装由哪个步骤完成宿主恢复文件、固定启动器、已接纳槽位、独立信任配置、初始版本记录、IPC 和 HA 入口的安装。缺任一必要项时不能报告完整 OTA 已就绪。保留普通部署场景的默认关闭行为。
- 增加两组对照。缺少 OTA 安装步骤时，出厂检查应明确报缺项。完整安装后，核对真实监听、服务开机启用、Manager 对接、HA 更新状态及重启后恢复。
- 在干净备用 T1 按完整交付清单从零安装，使用隔离测试通道完成一次单组件升级，核对另外两组件、设备绑定、历史数据和升级后版本。既有备机的手动迁入记录不能代替此项。

## 2. 软件环境与版本

| 层次 | 可验证记录 | 复核限制 |
|---|---|---|
| 全新主机 | [宿主检查器](../../../tools/n3w_t1_fresh_host_baseline.py#L14-L18)要求 Ubuntu 26.04 resolute、ARM64、docker.io、docker-compose-v2 | 实际内核、软件包版本、存储余量待设备回读 |
| [生产清单](../../../infra/n3w-t1/production/t1-core-stack-current.json) | Manager fresh-5b32e1ae8210，HA 2026.10.0，Mosquitto 2.1.2。清单检查通过，两版 Git blob 均为 `07ceb3b352f21d925127caa71304cc3b29827fdb` | 历史记录为已接受，无法据此认定生产已迁入 V1.4.1 |
| [发布候选](../t1-ota-v1.4-s4/artifacts/r10-04-release-package-readiness.json) | `2574a367174126c79046ae30d078fdb2a92c6fea`。Manager fresh-2574a3671741，出厂 HA 2026.10.0，Broker 2.1.2 | 与备用机的 HA 版本不同 |
| [备用机验收](../t1-ota-v1.4-s4/20261207-R10-03-kf175-spare-manager-live-closure.md) | 已迁入的备用 T1，组合 0.0.8，Manager fresh-2574a3671741，HA 2026.10.4，Broker 2.1.2，Updater 0.2.0 | 证明该组合下 Manager 正常升级，未覆盖初装 |
| 当前主仓 | `21fe9a656f083038f0fe32c8c91643125f3fdb93`。新增 N3-L 配置、数据目录与权限准备，默认关闭 | 现行部署检查要求 N3-L 变量和目录挂载，旧模板不能直接套用新检查器。旧版升级前须验证迁移路径 |

四项 GitHub Actions 工件 16026457151、16026690159、16025617038、16024420424 的名称、大小、摘要及过期时间与发布清单逐项一致。查询时均未过期，记录到期日为 2027-01-06 UTC。此项核查基于 Actions 元数据。历史 [PR #837](https://github.com/chrenguo-stack/HomeAssistant/pull/837) 报告两项私有副本回读，四项私有副本的完整性未由本次独立确认。

本地从两个提交分别重建，普通恢复执行程序 SHA-256 均为 `fc40fd3a10e219789c1e0c5bfb6396d7f4c60f80f95b9794ae62f80b5c66f151`，固定启动器均为 `5d021fdcde835d8e24cff667c3cf9a25245f81c3c60d62f4f87c36430f4fdf47`。两者与 R10-04 记录一致。备机实测的 [0.2.0 槽位](../t1-ota-v1.4-s2/20261205-UOTA-07-stage-closure-and-s3-handoff.md) 摘要以 `3f3d275d` 开头，不能把它的实机结果直接转用到 `fc40fd3a` 候选。

## 3. 云端测试与证据限制

环境为 x86_64、Python 3.12.14、pytest 8.4.2、cryptography 49.0.0。两个独立检出目录分别安装对应版本的 Manager 与模拟器。测试数分组展示，有重合的组不累加。

| 项目 | 初次结果 | 复核处理与结论 |
|---|---|---|
| 发布候选 T1 工具组 | 1,423 通过，23 失败，2 跳过 | 22 项位于恢复部署套件，该套件独立重跑 42/42 通过。余 1 项缺历史 U1 包，2 项为 CI 专用 |
| 主仓 T1 工具组 | 1,429 通过，23 失败，2 跳过 | 与候选相同的失败分布及重跑结果 |
| 主仓 Manager 全套 | 1,648 通过，2 失败，2 跳过 | 恢复预期目录权限测试条件，补 Jinja2 及按项目 CI 编译的 C++ 节点进程后，全套 1,652 通过 |
| 主仓服务、Broker 和 HA 补充组 | 241 通过，3 跳过 | 3 项需独立 Broker。指定 ARM64 镜像在无 ARM 模拟器的云端启动时报格式错误，改用同版本 AMD64 镜像验证，3 项通过 |
| systemd 文件 | 系统模式受运行目录权限限制 | 7 个 OTA 单元通过 systemd 257 用户模式静态检查，使用模拟 Docker 依赖。未验证系统模式启动与重启 |
| 出厂 OTA 对照 | 两个版本的基础模板均不满足 | 见 KF-188。两次独立构建与配置对照均可复现 |

### 测试复现条件

- 目录测试初次使用云端默认 `umask 077`，导致预期公开的测试目录过严。复验进程单独使用 `022`。恢复部署测试中把子进程 `/usr/bin/docker compose ... config` 的可执行路径映射到云端实际安装的 `/usr/local/bin/docker`，使用真实 Compose，不替换渲染结果。未修改被测源码或系统路径。
- 两版各缺 `U1_MANAGER_PACKAGE_DIR` 所需的历史精确包，历史 run 41854863798 查询未列出可用工件。单独回归的 42 项未包含此项。跳过的两项为真实 Docker 镜像释放 CI 测试和冻结 HA 镜像绑定。未经本轮验证的历史工件不计通过。
- Broker 测试仅在云端回环地址运行，使用一次性测试数据。AMD64 镜像 ID 为 `sha256:ceaa1d541610ed761c1399787c4108d4cfa6eec6a28bdefe4d169c9d675d18ee`。未验证目标 ARM64 镜像。未启用任何生产服务。
- 四个 Actions ZIP 未在云端逐包解压复算。恢复包命令行下载受重定向访问限制，GitHub 连接器可获取文件引用。上文给出的程序摘要由本地源代码重建所得。

以下为测试选集，按 Bash 展开。复验另用上文的环境配置。

```bash
python -m pytest -q tests/tools/test_n3w_t1_{fresh_*,f4_*,f5_*,production_v2*,device_provisioning_host,core_stack_*,clean_product_deployment_gate,broker_authenticated_readiness,core_updater*,maintenance_*,post_reboot_acceptance,ota_*,portable_image_identity}.py
python -m pytest -q tests/tools/test_n3w_t1_core_updater_ha_recovery_deploy.py
python -m pytest -q host/greenhouse-manager/tests
python -m pytest -q tests/tools/test_n3w_{broker_*,registration_ingress_guard,trusted_product_lan_authority,ha_mqtt_bootstrap_component,t1_mqtt_nondisruptive_integration,t1_production_marker,t1_post_reboot_acceptance,t1_clean_reference_r2a,t1_maintenance_activation_gate}.py
```

## 4. 后续模块与验收顺序

| 批次 | 本次已核实 | 余项与通过条件 |
|---|---|---|
| T1-02 启动 | Broker 由 systemd 拉起。Manager 和 HA 共用一个 Compose 进程，等待 Broker 认证就绪，任一容器退出会带动同组重启 | 在隔离环境检验单组件退出、Docker 重启、依赖延迟后的恢复时间。验证保护条件拒绝启动后的续办 |
| T1-03 Broker | 1883 映射宿主回环，8883 使用 TLS 并依赖入口保护。禁用匿名连接，证书检查按日调度 | 在 ARM64 复验健康探测不挤掉原连接、证书续期、重启后的权限与连接恢复 |
| T1-04 至 05 | Manager 测试及 HA 配置对照完成，备机已有正常升级记录 | 故障注入前后比较持久数据、设备身份、HA 用户配置、更新状态及可用性 |
| T1-06 至 07 | 单组件入口及兼容性检查、Manager/Broker/HA 分支、HA 专用 USB 流程完成首轮回归 | 逐一绑定目标及实际前代，验证目标唯一变化，另外两组件身份不变。HA 单独验证原 USB、容量和安全拔除 |
| T1-08 至 09 | 启动器及自更新测试覆盖试运行、旧槽回退、重启续办。已有[新旧底座证据边界](../t1-ota-v1.4-s3/20261207-R9-06-stage-closure-and-release-scope.md#L29-L50) | 优先验证新底座重复点击、可控失败回滚、断电恢复。逐项核对事务终态、实际版本和数据一致性 |
| T1-10 交付 | 已确认路线 A 的说明与可复现配置不一致 | 先补齐出厂清单和独立装配证据，再分别验证全新安装、存量迁移、恢复演练与长期资源占用 |

**操作范围**　只做仓库与云端隔离核验。没有连接 T1、USB 或节点，没有修改产品逻辑、生产清单、签名材料或发布通道。未安排自动实机操作，任何设备动作均需按具体对象和范围独立授权。

**证据**　EV-20261222-011 至 EV-20261222-015。KF-188 保持开放。

---

## 拟议修复方案

[返回八批整改计划](https://github.com/chrenguo-stack/HomeAssistant/blob/34555a8da630ad53d6dae5d833e827ec718814b1/docs/test-evidence/n3w-t1-review/REMEDIATION.md) · 待评审。本节为后续设计，未实施或验收。

### T1-R01 · KF-188 · 将基础部署和完整 OTA 验收分开

**改动位置** 拟同步修订 R10-04 路线 A、出厂载荷与三镜像工作流、F4/F5 装配步骤、n3w_t1_clean_product_deployment_gate.py 和 n3w_t1_core_updater_ha_recovery_deploy.py。保留基础模板及默认关闭行为，单列要求 OTA 的完整交付检查。历史发布说明作为原始证据保留，另发勘误。

1. 为每批工件列出来源提交、平台、版本、角色、目标路径及摘要。分别绑定普通恢复程序、固定启动器、初始已接纳槽、服务单元、非私密信任材料及镜像。禁止按同名 PYZ 覆盖。安装前校验目标架构、身份、文件权限、可用空间及未结事务。已有登记的主机转入存量迁移流程。
2. 在临时目录验证全部输入，记录上一次配置与服务启用状态。安装并登记启动器和初始槽，读回核对后启动宿主通信。复用恢复配置生成逻辑，逐项确认 Manager 能构造 OTA 实例、通信目录挂载正确且以服务身份可查询、HA 监控挂载有效。缺一项时只报告基础部署状态。
3. 联合 [KF-190](20261222-t1-03-broker.md) 按设备身份配置服务角色，读回权限后才发布操作入口。对每一步持久记录成功条件。重跑同一批次时复用一致结果，遇到冲突停止并列出差异，不重置身份或覆盖已有信任。
4. 分别记录配置验证、运行验证与设备验收。检查清单须列出各组件实际镜像 ID、已选槽摘要、IPC 查询结果、HA 发现及一次命令回执。新装不可依赖备机遗留目录或手工账号。

**回归与回退** 保留原始 check_fresh_ota.py 作基础对照，另测完整装配结果 3/3。逐项缺件、交换两个 PYZ、挂载不可读、初次登记中断、重复执行、重启后恢复均需覆盖。失败时先撤下操作入口，撤销本次新增授权，恢复已验证的原配置。保留事务记录和版本上限。空白机无可恢复配置时停止激活并报告具体缺项。

---

## 审议意见 [AGY]

2026-12-23 · REVIEW_ONLY · 原则：**保稳定、不增加不必要的系统复杂度**。

1. **同意复核结论**：按现有基础 Compose 模板和三镜像回读流程，全新安装确实默认关闭 OTA 且缺少宿主恢复挂载，当前必须暂停“全新安装开箱即具备完整 OTA”的对外承诺，保留既有备机升级验收结论。
2. **对 T1-R01 方案的瘦身建议**：
   - **从文件名根除同名 PYZ 互换风险**：普通恢复程序与固定启动器目前共用文件名 `ha-recovery.pyz` 是最易引发人为误操作的根源。建议直接把固定启动器在构建与打包阶段命名为不同文件名（如 `ha-recovery-bootstrap.pyz`），而非保留同名再靠复杂运行时元数据包来兜底防呆。
   - **按“T1 出厂必然标配 OTA”收口装配路径**：明确 T1 正式出厂交付默认包含 OTA 底座，直接复用现有 `n3w_t1_core_updater_ha_recovery_deploy.py` 将配置与启动器衔接为标准出厂装配流程（仅在 Manager 纯开发/单测默认配置保留显式开关），不要另起一套全新的多工件安装编排框架。
   - **回退保持克制**：空白机 OTA 装配尚未完成时若失败，直接停止并报告缺项即可，不启用 OTA 服务，不必为首次空白装机设计复杂的“半安装回滚引擎”。
3. **编号冲突提醒**：`main` 分支（PR #846 / #847）已将 `KF-188` 分配给 N3-L 备网关重启路由黑洞并已实机闭环，本报告使用的 `KF-188` 及 `EV-20261222-011/012` 在合入主干前需统一消歧。

—— **[AGY]**
