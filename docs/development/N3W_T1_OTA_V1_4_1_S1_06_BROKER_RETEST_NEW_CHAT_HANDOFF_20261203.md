# N3-W T1 OTA V1.4.1 Broker 复测与整合 CI 交接

2026-12-03（新加坡时间）。下一对话完成两项核验。**冻结包含修复的整合提交并核对该提交的 CI。随后在同一台备用 T1 上重新通过 HA 点击一次 Broker 升级，确认目标提交与应用恢复。** 本次备用 T1 已完整回退到旧版组合，可以从健康基线重新进场。

## 仓库与源码

| 项目 | 当前记录 |
| --- | --- |
| 仓库及产品 PR | [`chrenguo-stack/HomeAssistant_Anti` 草稿 PR #12](https://github.com/chrenguo-stack/HomeAssistant_Anti/pull/12) |
| 实施分支及当前 PR head | `integrate/n3w-t1-ota-v1-4-s1-clean-successor-20261130`，`592bdeb15b49d45c8181e84972dae7587dad2a75` |
| 独立修复评审分支 | `review/n3w-t1-ota-broker-activation-gate-20261203`，`0a70f10298f5ed333744d45dabfc0615bba74db7`。[修复提交](https://github.com/chrenguo-stack/HomeAssistant_Anti/commit/0a70f10298f5ed333744d45dabfc0615bba74db7) |
| 证据归档分支 | `archive/n3w-t1-ota-s1-06-592bdeb1-20261203`，已归档实机终态的提交为 `bd32ee5ee1277794ec73e18418a90a19b2e52e17` |
| 整合与 CI 状态 | 最后核对时，PR head 仍为 `592bdeb1…`。修复评审提交有 230 项本地测试通过，GitHub Actions 按该 SHA 查询结果为 0 条。包含修复的产品整合提交及可归属的 CI 结果待确认。 |
| 最早入口交接 | [S1-06 一键入口与整体复核交接](N3W_T1_OTA_V1_4_1_S1_06_ONE_CLICK_NEW_CHAT_HANDOFF_20261203.md) · [后续源码整合约束](N3W_T1_SINGLE_COMPONENT_OTA_V1_4_S1_STAGE_EXECUTION_PLAN_20261130.md#s1-06-broker-启动许可设计约束与后续源码整合) |

进场先读仓库 `AGENTS.md`、S1-06 设计与下方实机证据，再重新读取远端分支及 PR 的实际 SHA。交接时 PR 仍为草稿。本次交接包含复测和 CI 核对工作，正式合并或发布按原项目授权流程办理。

## 上一轮通过项与缺口

- 最终 Manager `fresh-592bdeb15b49` 已在备用 T1 经 HA 一键提交。Broker 和 HA 的运行镜像保持验收前身份。证据 `EV-20261203-037`。
- 第一次 Broker 一键从 `2.1.4` 尝试切换至已知较早的 `2.1.2`。签名通过、按钮可见且宿主接收了单次请求。目标在 B8 三次验收中未取得运行证据，最终进入 B9。证据 `EV-20261203-047`、`EV-20261203-048`、`EV-20261203-050` 至 `EV-20261203-054`。
- 故障发生在宿主启动顺序。旧恢复程序让 Broker 与应用服务共用一张一次性许可。Broker 启动先消费该许可，启动 Manager 和 HA 的 systemd 条件随后拒绝。修复后按两个独立启动单元发放两张短时许可，各自绑定本次事务、阶段、镜像和消费者。Manager 与 HA 仍由同一应用服务启动，用户仍只点击一次。已恢复的旧 Broker 运行正常且数据、绑定及同伴镜像核对通过时，回退分支只补发应用许可。
- 备用 T1 已装 R2 恢复程序，原恢复文件已备份。R2 修复了首版安装器对前代 PYZ 接口的调用错误，安装测试通过实际前代 PYZ 执行。实装 PYZ SHA-256 为 `5be82d4e9868fbcfc7ef63c991c06152c43ae6e227b4ce9dc036d25f3e756c28`。本轮事务已到 `B10B_ROLLED_BACK`、`COMPLETED`，旧版验收 `PASS`。证据 `EV-20261203-055` 至 `EV-20261203-059`。
- R2 已验证**阻断点修复后完成回退**。使用新双许可走完整目标端启动、验收和 `B10A_COMMITTED`，仍是下一轮实机任务。[完整实机证据](../test-evidence/t1-ota-v1.4-s1/20261203-S1-06-one-click-entry.md)

## 备用 T1 最后实测基线

| 项目 | 实测值 |
| --- | --- |
| Broker | `local/n3w-mosquitto:2.1.4-5d96ab48`，`sha256:77c0c69f40d3e57b7f4d964188e4fa8b280af80a7894fbdb3cfeb4b5e7f5657b` |
| Manager | `local/greenhouse-manager:fresh-592bdeb15b49`，`sha256:6bfc30dcb0715be5c7df5b31aa7abaa61f1195c7b8dbb21729acf9781904a628` |
| Home Assistant | `local/n3w-homeassistant:2026.10.4-5881590f`，`sha256:31bc185bfa185ed3dddce2f5bab867eb7d4ae96302bfd8b7f839fb0a9d5b7365` |
| 已接受发布 | `e7099fd45db5e7cb646ecf454dc1a572517ccea7c26fcb2326984675a8b9d775` |
| 上次 Broker 事务终态 | `7763780392ab709cc4e8de912ca22193c4dfee428a61226f00f7fc5d1784990f`，`B10B_ROLLED_BACK`，应用 `running / HEALTHY` |
| 健康检查 | HA 本机未认证请求返回 `401`，Manager 和 HA 的 MQTT 认证均为 `true` |

## 任务一　产品源码整合和精确 CI

1. 核对最新 PR head 与评审提交差异。基于当时的产品实施分支整合评审修复，记录源 SHA、整合后的 head SHA 和恢复 PYZ SHA-256。原修复变更集中于 Broker 引擎、Broker 账本、恢复程序入口和宿主交互四个模块，以及 Broker 回归测试。保留 Manager 与 HA 原有启动检查、全局事务锁、签名准入和前代恢复验证。
2. 在整合提交上重跑受影响的 Broker 引擎、HA IPC、签名发布契约测试。复核用实际旧 PYZ 执行 R2 安装预检的兼容性回归，并构建整合提交对应的恢复制品。若产出的恢复 PYZ 与 T1 上 R2 哈希一致，记录字节等价并沿用。若有差异，先核对模块差异与适配，并将实际部署的恢复程序身份纳入复测证据。
3. 检查 PR 所需作业、受影响的 OTA 和恢复构建作业，以及本次实际使用的 ARM64 工件绑定。在 GitHub 记录工作流名、run ID、head SHA、作业结论、工件 ID 和摘要。跳过、取消或只运行范围检查的作业，按实际覆盖范围记录。原 PR head 的通过记录用作历史基线；整合后的 CI 结论绑定新 head。
4. 可用下列只读命令核对 GitHub。从当前确切 head 发起的运行完成后逐项回验。若作业使用 PR 合并测试提交，核实它对应同一个源 head 与基线，再记录两者绑定。

```bash
repo=chrenguo-stack/HomeAssistant_Anti
gh pr view 12 --repo "$repo" --json headRefName,headRefOid,baseRefName,isDraft,statusCheckRollup
sha=$(gh pr view 12 --repo "$repo" --json headRefOid --jq .headRefOid)
gh api "repos/$repo/actions/runs?head_sha=$sha" --paginate \
  --jq '.workflow_runs[] | {id,name,event,head_sha,status,conclusion,html_url}'
gh pr checks 12 --repo "$repo"
```

## 任务二　备用 T1 Broker 一键复测

1. 先只读核对 T1 当前恢复程序哈希、三组件运行身份、MQTT 和 HA HTTP、已接受组合、活动事务和已排队意图、磁盘余量、Broker 按钮权限。若设备状态与上表不同，以新的实测决定候选绑定。旧的探针和发布脚本有固定的旧 PYZ 哈希、offer 和账本前置条件，需适配当前修复版及新事务。已上传的 R2 `--status` 只跟踪上轮已回退的事务。
2. 沿用用户选定的 V1.3 式本地交付，在云端制作可直接下载并上传 T1 的完整签名 ZIP。目标可以复用精确的 ARM64 Broker `local/n3w-mosquitto:2.1.2-3184566d`，源 TAR SHA-256 为 `5992cfb4105f31eb80c9f220bc1ae2c6ab6506b8f4b685ccfb74df17865879b6`，T1 目标运行身份为 `sha256:df265f1e2b2e3dc35d5eb194e698c598e01c5ebca370da307b34332f9bf0a563`。复用前复核确切字节、可用性和与当前组合的兼容绑定。[ARM64 导出及回验](https://github.com/chrenguo-stack/HomeAssistant_Anti/actions/runs/47063575480)
3. 上轮 offer `f3ade8ef310826f7c73cffac5085bf8addfc08bd0b132ada0891be377b63c649` 已使用，初次包的签名有效期至 2026-12-05 10:41:54（新加坡时间）。复测需形成新的有效发布清单和独立的 offer、事务，复核本机信任配置与真实索引序号。以对应授权为这次复测签发、发布候选并进行实机操作。保留上轮 offer 与账本历史。原先为首轮 Broker 定制的发布工具会拒绝存在并已消费的候选，需通过受支持的候选替换入口或补齐候选更新代码与隔离回归。
4. 给用户固定提交地址的完整 ZIP、SHA-256 和分步 Mac 指令。从实际下载入口重新取包、验签和核对成员。保留 Raw 及已实测的备用下载路径。Mac 只承担下载、校验、上传和读取状态。所有构建由云端完成。先验签与核对候选，再在 HA 的 N3-W T1 设备页确认目标按钮，随后由用户点击一次。
5. 终态按**新** offer 与事务核验。通过条件为 `B10A_COMMITTED / COMMITTED`、目标 Broker 运行身份正确、Manager 与 HA 保持读到的基线身份、两者 MQTT 认证均成功、HA HTTP 恢复、已接受发布更新到这次签名发布，并核对 HA 状态与宿主账本。若失败，保留失败码、验收报告和回退证据，直到确认备用 T1 健康或归档具体阻塞。

## 最近证据与新对话入口

归档 `EV-20261203-037` 记录最终 Manager 一键通过，`EV-20261203-040` 记录 Broker ARM64 TAR，`EV-20261203-055` 记录双许可源码与本地回归，`EV-20261203-057` 至 `EV-20261203-059` 记录 R2 兼容性、安装和实机回退终态。待补新整合提交的 CI 及修复后 Broker 目标**提交成功**的实机证据。[证据索引](../test-evidence/index.jsonl) · [S1-06 完整实机记录](../test-evidence/t1-ota-v1.4-s1/20261203-S1-06-one-click-entry.md)
