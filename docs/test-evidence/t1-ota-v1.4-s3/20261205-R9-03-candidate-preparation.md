# R9-03 · 候选身份和独立状态页预验

2026-12-05（新加坡时间）。从 R9-02 收口 `5cbd738a9d18fc9c02bf983839cdcb16fc0c3342` 进入。只在隔离执行环境准备 R9-03 候选。 [统一候选冻结清单](../../development/N3W_T1_OTA_V1_4_1_R9_03_FREEZE_CHECKLIST_20261205.md)

## 四组件身份

- Manager 的历史 `fresh-5b32e1ae8210` 是录入权威的前代镜像，其源码早于 R9 状态页和 HA 提示修复。新候选从精确提交 `323baf0a0916d5f3fe72af2b566ce7ba792bd6b4` 构建，构建上下文使用记录的不可变 Python 基础镜像。两次初跑以 Manager 子目录为构建上下文，定向测试运行时遗漏仓库的 HA 目标夹具，4 项失败。将该夹具从同一提交提取后，原生 ARM64 镜像、非 root 入口、`pip check` 与状态页 CLI 检查均通过。Ruff 和 46 项定向测试通过。选定原始 ZIP 为 `15931945546`，构建执行档案保留期为 30 天。 [失败 1](https://github.com/chrenguo-stack/HomeAssistant_Anti/actions/runs/47517525333/job/145666281953) · [失败 2](https://github.com/chrenguo-stack/HomeAssistant_Anti/actions/runs/47517642092) · [选定构建](https://github.com/chrenguo-stack/HomeAssistant_Anti/actions/runs/47517690743/job/145666793994) · [候选绑定](artifacts/r9-03/manager-candidate-binding.json)
- 复算 HA 的 832,049,626 字节已验传输，SHA-256 `3c9105d222a280a50fbbf99901e4383e593cb91ed3b9dd67aa39f0e7268a8782`。采用 OCI 固定摘要独立复算 HA 和 Broker 的 manifest，并核对 config 摘要。Broker 从固定 OCI 摘要恢复，验证三层的压缩与解压摘要，使用提交 `bc6126c700c35686735a9024c31cb601a8922034` 的导出器产生 27,893,760 字节 TAR，SHA-256 与冻结目标完全一致。冻结 portable archive 校验通过。 [OCI 复核](https://github.com/chrenguo-stack/HomeAssistant_Anti/actions/runs/47517690743/job/145666793767)
- 同一作业独立下载 Updater `15860198124` 原始外层 ZIP，回验 SHA-256 与 CRC。恢复包、独立底座、PYZ 和全部载荷清单匹配。R9-02 用的历史 Manager 原 ZIP 和 TAR 在执行目录也已重新复算。 [Updater 字节复核](https://github.com/chrenguo-stack/HomeAssistant_Anti/actions/runs/47517690743/job/145666793767)

## 独立状态页

在原生 ARM64 Linux 的独立网络命名空间，以普通用户客户端经测试 TLS 和认证代理访问回环状态服务器。状态服务器由独立 systemd 单元监督，以冻结 IPC 要求的实验 peer UID 连接，连到冻结 Updater 的真实 IPC 读取逻辑。三个业务服务状况由可独立停机的特定试验进程提供。

| 检查 | 结果 |
| --- | --- |
| 网络入口与访问边界 | 正常授权 GET 返回 200。未授权返回 401，POST 返回 405，未知路径返回 404，错误 Host 返回 400。 |
| 应用停止 | 停止三项试验服务后，同一状态进程及网址仍返回 200，显示服务暂不可用。 |
| Updater IPC 中断及返回 | 同一状态进程在中断时返回 503，显示状态不可用。IPC 返回后原网址恢复为 200。 |
| 状态页本身终止 | systemd 产生新进程，原网址恢复为 200。 |

首轮实验机缺少可由 systemd 解析的 UID 999 用户，且实验套接字父目录所有者不符合冻结 IPC 的约束。改为在一次性实验环境中使用显式 UID/GID 降权并建立 root 所有的套接字目录后通过。测试 TLS、认证、状态进程和三个服务状态都限定于实验环境。生产接入配置与升级前向用户交付的稳定网址仍需冻结。 [首轮作业](https://github.com/chrenguo-stack/HomeAssistant_Anti/actions/runs/47517642241/job/145666640664) · [隔离状态页作业](https://github.com/chrenguo-stack/HomeAssistant_Anti/actions/runs/47517777633/job/145667061408)

## 新 Manager 精确镜像与前代组合

原生验收作业回下载选定的 `15931945546` 与前代原 ZIP，逐字节回验 ZIP、内部 TAR 和实际 Docker 镜像 ID。在记录的当前仓库组合内，从真实 HA 控件经 MQTT 和冻结 Updater 安装新 Manager。一次请求到达 `COMMITTED`，HA 与 Broker 保留原身份，旧登记保留并写入一条新登记。然后在同一隔离网络内由 Docker 夹具触发新 HA 启动失败并恢复前代，已提交的 Manager 和新登记均保留。隔离签名、宿主适配器及后续 HA Docker 回退属于本作业的测试边界。 [精确镜像原生验收](https://github.com/chrenguo-stack/HomeAssistant_Anti/actions/runs/47517900373/job/145667448679) · [脱敏事件](artifacts/r9-03/manager-native-events.jsonl)

统一冻结清单已归档。正式签名、各拟开放前代迁移的发布绑定，以及升级前的产品状态页网址与部署单元是剩余门禁。R9-03 仍待冻结，R9-04 保持暂停。

`TEST_EVIDENCE_IDS=EV-20261205-065,EV-20261205-066,EV-20261205-067,EV-20261205-068,EV-20261205-069,EV-20261205-070,EV-20261205-071`
