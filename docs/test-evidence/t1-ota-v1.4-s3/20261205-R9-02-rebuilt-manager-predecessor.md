# R9-02 · Manager 前代重建与隔离复验

2026-12-05（新加坡时间）。集成起点 `8d84c1946c202b9572a2ffeeeaa899d80be46437`，验收产品源码 `323baf0a0916d5f3fe72af2b566ce7ba792bd6b4` / tree `f568a9e070c2cd411e81e6b2604e74fdc5dd6c89`。重建与复验在同仓库隔离验证分支的托管 Ubuntu ARM64 Runner 执行。 [前轮精确输入补验](20261205-R9-02-exact-input-recovery.md)

## 重建结果

历史 Actions 作业记录了 30 天保留期，原 run 的工件列表已为空，原工件 `13206763644` 下载返回 404，符合保留期清理。按历史源码 `b863ddd959090ca139af76bd68dbef31d773e6de`、原日志中的 `python:3.11-slim` 镜像摘要和 12 项运行依赖版本重建，固定 pip 26.3。历史日志缺少构建工具版本，本次固定 setuptools 80.9.0、wheel 0.45.1。原生 ARM64 构建、镜像内 CLI `--help` 和 `pip check` 通过。 [历史构建](https://github.com/chrenguo-stack/HomeAssistant_Anti/actions/runs/41583719655/job/125744200737) · [重建作业](https://github.com/chrenguo-stack/HomeAssistant_Anti/actions/runs/47511233748/job/145646728670) · [重建方法与依赖版本](https://github.com/chrenguo-stack/HomeAssistant_Anti/blob/b7667028fe1fb18c068403b8560e1f34e062ca6c/.github/workflows/n3w-t1-r9-02-rebuild-manager-a.yml)

| 对象 | 镜像 config ID | Docker TAR SHA-256 |
| --- | --- | --- |
| 历史 A `fresh-b863ddd95909` | 构建 `sha256:9ff3b651ba0fc5879de76a91875356c522cc5809ea9f242fa11ec2fa192e4036`，历史载入运行 `sha256:7c6133d87b9d378acc06ab20813b95d2e27d952f958f3ad33c7de3a4f6e9205e` | `ea158fbefe81084989941b951e0f5c8c65f630748c72bef3f8d03a1c453c328f` |
| 实验重建 A `r9-02-a-b863ddd95909` | `sha256:1db20157f0e1a86e03c4404951ce3e851c9800fb66dbd28d3a37c5769d5f5b67` | `cbe01c8f4348b2d31aacae37d3e51cbd8fa66d15e358d392f8588c1148e82d4b` |
| 冻结目标 B `fresh-5b32e1ae8210` | `sha256:80d34358094638ce9c8ce5fb2635fe0a5c75ee7cc5e8c628b38ab223134e585f` | `2de1705096b9dfcecbc260f5acb95898b4df059510b7bc4ae6ea6b60debb23fa` |

重建 A 解压后 TAR 为 218,916,864 字节。Actions ZIP `15928338545` SHA-256 `52d9742760ccdaf55451e88d8f8b9810ed665600ff54312e42d85bae6aef6910`，配置和 TAR 两项均与历史记录不同。ZIP 具 30 天保留期。重建方法和镜像身份列表按 Git 提交保存，后续新构建需单独核验和绑定。 [重建镜像身份](artifacts/r9-02-manager-rebuild/rebuilt-manager-a-binding.json) · [临时重建工件](https://github.com/chrenguo-stack/HomeAssistant_Anti/actions/runs/47511233748/artifacts/15928338545)

## 隔离运行范围

实验前代、冻结目标、HA 和 Broker 在一次性 Docker 网络运行。R9 产品控制桥接使用已经验收的源码，向冻结 Updater `0.2.0` 的 Unix IPC 提交用户请求。Manager 容器切换使用实际 Docker 运行；宿主策略、生产服务编排和 Manager 数据备份使用隔离适配器。后续 HA 启动故障和恢复由 Docker 测试夹具驱动。

首轮运行复核了 A、B 与冻结 Updater 的工件身份。HA 容器启动时 HTTP 连接被重置，测试在到达浏览器前退出。复验脚本在限定的启动等待窗口内重试连接，再核对启动结果。 [首轮原生作业](https://github.com/chrenguo-stack/HomeAssistant_Anti/actions/runs/47511574577/job/145647811101)

第二轮启动了 HA 和重建 A，A 连接 Broker 并写入基线登记。冻结签名合约拒绝 Broker 的注册表引用 `broker_image_namespace_invalid`。隔离工作流修正为同一镜像的 `local/n3w-mosquitto:2.1.2-3184566d` 本地标签，冻结 Updater 的本地签名试验随后返回 `PRODUCT_INTENT_CANDIDATE_READY`。 [第二轮原生作业](https://github.com/chrenguo-stack/HomeAssistant_Anti/actions/runs/47511836587/job/145648654883) · [绑定修正](https://github.com/chrenguo-stack/HomeAssistant_Anti/commit/660e506d57caef5b14737556b36c53095a0e618c)

## 原生 ARM64 补验结果

| 场景 | 结果 |
| --- | --- |
| 真实 HA 控件发起 Manager A→B | Chromium 从 HA 2026.10.0 的 N3-W T1 设备页点击“升级 Manager”。产品桥接经 MQTT QoS 1（非保留）提交一次 Unix IPC，冻结 Updater 生成一笔 `QUEUED` 事务。真实 Manager 容器由重建 A 切换至冻结 B，账本 `COMMITTED`，设备页显示“Manager 升级成功”。两端镜像 ID 回验匹配，HA 和 Broker 的容器及镜像身份一致。新 B 读到 A 的登记并写入一条新登记。 |
| B 已提交后，HA 候选启动失败并恢复 | 通过隔离 Docker 夹具令 HA 2026.10.4 候选退出，再用原配置恢复 2026.10.0。失败和恢复的实际镜像 ID、恢复后的 HTTP 就绪和 MQTT 配置条目 ID 均回验。Manager B 与 Broker 的容器未替换，Manager 账本字节和两条登记均保留。 |

运行 `47511967877` / 作业 `145649085695` 成功，验证提交 `660e506d57caef5b14737556b36c53095a0e618c` / tree `19dec70b435da3c697dd2dbeef82b7193c6829ea`。小型证据 ZIP `15929243494` 的 SHA-256 为 `07e2e2b0a3d674b61a3d81167abdd7b31fef2aa30f3df8713ab67165d0fe8b24`。 [原生作业](https://github.com/chrenguo-stack/HomeAssistant_Anti/actions/runs/47511967877/job/145649085695) · [脱敏事件](artifacts/r9-02-manager-rebuild/native-events.jsonl)

## 停点

已完成重建前代组合的隔离补验。历史冻结 A 的原始字节身份仍缺失。第二组件故障覆盖了隔离 Docker 回退及已提交 Manager 的连续性，正式宿主 HA 回退、实际 USB 和 T1 现场路径仍待验。R9-03 候选冻结暂停。

`TEST_EVIDENCE_IDS=EV-20261205-052,EV-20261205-053,EV-20261205-054,EV-20261205-055,EV-20261205-056,EV-20261205-057,EV-20261205-058`
