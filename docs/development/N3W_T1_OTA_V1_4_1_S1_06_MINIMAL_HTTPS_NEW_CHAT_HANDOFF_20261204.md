# N3-W OTA V1.4.1 S1-06 最小 HTTPS 自动分发交接

2026-12-04（新加坡时间）。本交接用于下一个会话开始备用 T1 联调。当前挂起点为可信 HTTPS 自动分发。

## 1. 任务与停点

- 三组件源码复核和适用 CI 已收口。备用 T1 已完成 HA 绑定 USB 的宿主弹出、HA 页面提示和实物拔除。此前 Manager 和 Broker 的本地交付一键升级均已通过，Broker 复测结束后恢复了原测试信任。见 `EV-20261203-037`、`EV-20261203-073` 至 `074`、`EV-20261203-075` 至 `076` 及 `EV-20261204-001` 至 `002`。[三组件复核与 USB 实机](../test-evidence/t1-ota-v1.4-s1/20261203-S1-06-three-component-and-usb-review.md) · [Manager/Broker 一键实机](../test-evidence/t1-ota-v1.4-s1/20261203-S1-06-one-click-entry.md)
- 主机 `https://ota.hahub.top/host/` 与节点 `https://ota.hahub.top/node/` 的静态文件分发底层已由用户搭建。主机测试路径拟用 `/host/s1-06-test/`，待确认可独立上传并从备用 T1 读取。旧云端工作区得到的是代理 CONNECT 403。服务器和备用 T1 的实际连通性仍待现场确认。
- 首次公钥登记和离线签包已完成工具与操作准备。隔离测试生成了完整发布目录，并验证了签名、镜像内容与拒绝条件。真实发布签名方待建立，当前索引和签名待生成及发布。证据 `EV-20261204-003`。[公钥登记与离线签名手册](N3W_T1_OTA_HOST_SIGNER_ENROLLMENT.md) · [离线签包工具](../../tools/execution_packages/n3w/t1_ota_s1_06/build_host_ota_channel.py)

## 2. 已确认的最小方案

| 环节 | 执行方式 |
| --- | --- |
| 发布信任 | 由发布方保管一把 Ed25519 私钥。适用的 T1 共用同一份公钥，刷机、初始化或可信维护时登记。换钥按低频维护处理。 |
| 构建与签名 | 云端 CI 构建精确 ARM64 镜像。签名方用原有 V1.4.1 格式签 `index.json` 和发布清单。证据绑定候选、实际前代、兼容性、镜像大小和 SHA-256。 |
| 服务器 | 静态 HTTPS 原样提供索引、签名、清单、兼容性文件与镜像。先上传候选工件，再发布索引和索引签名。节点后续按自己的更新器合同接入。 |
| T1 与 HA | 宿主按本地批准的清单摘要定位签名候选，从 HTTPS 下载、验签、校验镜像并自动准备。操作员在 HA 点一次「升级」。宿主完成单组件安装、验收及必要恢复。 |

## 3. GitHub 续接入口

| 项目 | 精确坐标 |
| --- | --- |
| 项目与产品源码 | [HomeAssistant_Anti PR #12](https://github.com/chrenguo-stack/HomeAssistant_Anti/pull/12)，草稿，实施分支 `integrate/n3w-t1-ota-v1-4-s1-clean-successor-20261130`。交接时 PR head `051ee767a901b52131386470ed8d5fa96a82d2f7`，main `92e90cb2a71e30a7d429538009fce5984a324c4c`。 |
| 证据归档 | `archive/n3w-t1-ota-s1-06-592bdeb1-20261203`。签名准备归档提交 `4ef22e7873c4cd325f7b104a7a144d038cd50700`，本交接随后的文档提交可从固定 GitHub 链接取得。 |
| 阶段计划 | [S1 执行计划 v1.43 的 S1-06](N3W_T1_SINGLE_COMPONENT_OTA_V1_4_S1_STAGE_EXECUTION_PLAN_20261130.md#s1-06--统一产品入口与只读状态)，blob `562cfd5dde6a8f4b63d2c973b8d4c0d311027736`。[Current State](N3W_CURRENT_STATE.md) · [State Index](N3W_CURRENT_STATE_INDEX.md) |
| 任务链 | `N3W_T1_CORE_STACK_OTA_V1_4_S1_SINGLE_COMPONENT_CONVERGENCE`，当前 `S1-06`。可信渠道实机出口通过后进入 `S1-07`，再到 `S1-08`。 |
| 建议的首笔候选 | [Manager 原生 ARM64 工件 15733014507](https://github.com/chrenguo-stack/HomeAssistant_Anti/actions/runs/47130926214/artifacts/15733014507)，构建来源等于上述 PR head，工件 ZIP SHA-256 `5929b89197feb402961d092ddaa15b57fb8dedb65171be4715a0716a71d49a15`。取回时再核对 ZIP、清单与 TAR。 |

## 4. 新会话第一步

1. 核对 PR #12 head、阶段计划和工件身份。请操作员确认测试目录并提供一个可直接下载的小文件，先从备用 T1 做只读 HTTPS 验证。同步确认离线签名机是否已生成公钥，向签名方取得公钥 DER 的 Base64 和独立核对的 SHA-256 指纹。私钥和口令由签名方保管。
2. 只读重新核对备用 T1 身份、三组件镜像和已接受组合、现有信任指纹和索引高水位、恢复包摘要、活动事务和待处理意图。首次签包序号须高于实测高水位并满足本机最低策略。最新历史样本的组合 release ID 为 `5b045ecae6f783a6b7d5271d03bd1796e008fe6beb5653668ab90e0958887457`。当时运行 Manager `fresh-592bdeb15b49`、HA `2026.10.4-5881590f`、Broker `2.1.2-3184566d`，装的是 R2 恢复包，SHA-256 `5be82d4e9868fbcfc7ef63c991c06152c43ae6e227b4ce9dc036d25f3e756c28`。现场复测后再确定实际前代与待用恢复包。
3. 前代、候选、签名公钥、测试目录和授权均就绪后，才进入签名发布、备用机信任登记及宿主批准。对登记前信任做受保护备份，并留存原宿主恢复入口。以前的 Manager、Broker 和 HA USB 授权均属于已完成的操作。本轮尚无发布、备用 T1 写入或安装授权。
4. 实机验收先证明宿主从真实可信 HTTPS 地址自动获取、验签并准备候选，再由操作员在 HA 点一次。核对单组件终态与实际健康，覆盖错误签名或错误包在安装前被拒绝。现有宿主回滚和恢复继续按本地执行合同处理。归档真实渠道与实机证据后复核 S1-06 出口。

**暂停条件**：只读核对遇到目标、前代、工件或信任漂移时，先查明并重新绑定。签名、发布、登记或安装缺少所需材料或授权时，停在相应写入前。正式设备与 `/node/` 各按自己的任务和授权推进。

## 5. 新会话启动语

> 请按这份交接继续 N3-W OTA V1.4.1 S1-06。采用已确认的最小 HTTPS 分发方案，先核对 PR #12 和备用 T1 的只读基线、测试目录和公钥登记准备。首笔候选用 Manager，目标是验证宿主实际从可信服务器自动下载、验签并准备，然后在 HA 一键升级。

```text
MINI_HANDOFF_TEMPLATE_VERSION=1.2
MINI_HANDOFF_COMPLETE=PASS
GITHUB_STATE_ALIGNED=true
IMPORTANT_CHAT_ONLY_ARTIFACT_COUNT=0
UNARCHIVED_CRITICAL_RESULT_COUNT=0
FRESH_REBIND_REQUIRED=true
MASTER_TASK_DOCUMENT_BOUND=true
TASK_ALIGNMENT=PASS
NEXT_ACTION_EXPLICIT=true
NEXT_TASK_CHAIN_EXPLICIT=true
STOP_BOUNDARY_EXPLICIT=true
```
