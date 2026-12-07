# R9-02 · 已确认隔离基线与冻结宿主回退

2026-12-05（新加坡时间）。用户确认沿用重建 Manager A 作为 R9-02 隔离验收基线，并补验实际 HA 用户控件到冻结宿主回退的链路。本轮集成起点 `3ed9b067238ca9505962bcd995b7fd84a28a11e9`，被测产品源码 `323baf0a0916d5f3fe72af2b566ce7ba792bd6b4` / tree `f568a9e070c2cd411e81e6b2604e74fdc5dd6c89`。 [重建绑定与前轮结果](20261205-R9-02-rebuilt-manager-predecessor.md)

| 输入 | 绑定 |
| --- | --- |
| 重建 Manager A | Actions `15928338545`，ARM64 config ID `sha256:1db20157f0e1a86e03c4404951ce3e851c9800fb66dbd28d3a37c5769d5f5b67` |
| Manager B | 冻结 Actions `15830168737`，ARM64 config ID `sha256:80d34358094638ce9c8ce5fb2635fe0a5c75ee7cc5e8c628b38ab223134e585f` |
| Updater 0.2.0 | 冻结 Actions `15860198124`，PYZ SHA-256 `3f3d275d7e2839fe29d06ce4b69603d2a60339ad0768fce4357cb32d3db8fa05` |
| HA 控件和 MQTT | 原生 ARM64 HA 2026.10.0 与 Mosquitto 2.1.2，在一次性 Docker 网络内提供真实页面与 MQTT |
| 宿主回退的隔离边界 | 冻结 Updater 的签名校验、准备与安装授权、持久账本、真实文件加密备份与恢复、SQLite 证据核对。USB 盘身份、HA 候选归档及系统编排用隔离夹具提供。上轮已有 HA 实体镜像的原生 Docker 切换与启动故障恢复证据。 |

本地预检将两次 IPC 请求送入冻结宿主，持久终态为 `U13B_ROLLED_BACK`，数据恢复为 `PUBLISHED`。预检用直接 IPC，真实浏览器入口由原生验证绑定。

对同一冻结 PYZ 运行现有 HA IPC、USB R2、受保护数据与监控证据套件，217 项通过。预检首次暴露实验容量桩缺少文件系统 ID，补齐实测文件系统 ID 后，冻结恢复 worker 完成回退。生产源码树沿用既有验收提交。

首两轮原生运行均完成 Manager A→B，随后在 HA 签名夹具创建已存在的 `signed-releases` 目录时失败。复跑沿用 Manager B 提交后写入的已接纳发布记录，以同一个隔离签名密钥准备 HA 候选，并只发布 HA 组件的签名目录。本地预检已用承接签名组合通过。 [首轮作业](https://github.com/chrenguo-stack/HomeAssistant_Anti/actions/runs/47514343841/job/145656413648) · [第二轮作业](https://github.com/chrenguo-stack/HomeAssistant_Anti/actions/runs/47514410238/job/145656619203) · [夹具修正](https://github.com/chrenguo-stack/HomeAssistant_Anti/commit/1656a1cd513f0ce49d7765540796dd8e0e7702f7)

对调整后的签名测试夹具回归现有冻结签名合约，97 项通过。

第三轮成功承接 Manager B 的已接纳签名发布，但隔离 HA 候选描述缺少两个源码提交字段，设备页未显示准备按钮。夹具从冻结 HA 目标补入源码绑定，在发布前运行 Manager 的 manifest 校验，并在本地重跑冻结回退预检。 [第三轮作业](https://github.com/chrenguo-stack/HomeAssistant_Anti/actions/runs/47514705899/job/145657572929)

## 原生 ARM64 结果

1. 从真实 HA 设备页提交 Manager 升级。原生 Manager 从已确认的重建 A 切到冻结 B，HA 显示成功。B 保留旧登记，并写入新登记。此时已接纳发布记录包含 B。
2. 以这份记录作为后续 HA 签名候选的前代。真实 HA 分别发出一次准备和安装请求，经 MQTT、Manager 和 Unix IPC 进入同一笔 HA 账本。冻结 worker 校验准备与安装授权，流式验证夹具镜像档案，完成受保护数据备份，并在试运行的 Recorder 数据缺损被证实后自动回退。
3. 冻结 worker 恢复前代，重新核验保护数据并落盘为 `U13B_ROLLED_BACK`，恢复目录记录为 `PUBLISHED`。真实 HA 与独立状态页均显示“升级失败，已恢复升级前的版本”。安装重试返回无待处理请求，状态读回未改写账本。
4. Manager B 的已接纳发布记录和升级账本逐字节一致，两条登记保留。原生 Manager B 和 Broker 的镜像身份复核通过。

作业 `145658866734`（运行 `47515134270`）成功，验证提交 `43735060eec716350262ed2847f65beea7b08d33` / tree `a21ef59ee7086f2119112f266d65ad65474873fa`，证据 ZIP `15930517964` SHA-256 `67d77ea87e82ba183b273f69e14141f036e8ea4751c3be96e9ec607f723714d8`。 [原生作业](https://github.com/chrenguo-stack/HomeAssistant_Anti/actions/runs/47515134270/job/145658866734) · [脱敏事件](artifacts/r9-02-host-rollback/native-events.jsonl)

## 停点与下一步

R9-02 在确认的重建基线和隔离范围内收口。宿主回退使用夹具镜像归档、USB 身份和系统编排，实际 HA 镜像原生切换旁证见前轮。历史 Manager A 原工件身份、正式宿主、实体 USB 及实机回退由各自范围的后续验证覆盖。停在 R9-03 候选冻结前。下一步为 R9-03 核对 Manager、HA、Broker 与 Updater 的候选绑定，以及独立状态入口的交付条件。

`TEST_EVIDENCE_IDS=EV-20261205-059,EV-20261205-060,EV-20261205-061,EV-20261205-062,EV-20261205-063,EV-20261205-064`
