# R9-02 · 精确输入恢复与原生 ARM64 复验

2026-12-05（新加坡时间）。本轮从 R9-02 归档头 `f252bff612a71672c33bd3378951403ba7e89c94` 继续，Manager 和独立状态页仍使用已测源 `323baf0a0916d5f3fe72af2b566ce7ba792bd6b4`，宿主分派和签名校验绑定 Updater 0.2.0 工件 `15860198124`，PYZ SHA-256 `3f3d275d7e2839fe29d06ce4b69603d2a60339ad0768fce4357cb32d3db8fa05`。 [初始 R9-02 证据](20261205-R9-02-isolated-ha-product-acceptance.md)

## 取得的输入

| 对象 | 当前验证事实 |
| --- | --- |
| Manager 目标 | 将冻结 GitHub Actions ZIP `15830168737` 的原字节经同仓库隔离验证作业分段传输，执行机重新拼成 63,450,973 字节。ZIP SHA-256 `8f57243168f2d0c4861352e195e284875b862a53886081ab513d5e8501edd7c4` 和 CRC 均通过。目标 `fresh-5b32e1ae8210`，内层 TAR SHA-256 `2de1705096b9dfcecbc260f5acb95898b4df059510b7bc4ae6ea6b60debb23fa`，ARM64 config ID `sha256:80d34358094638ce9c8ce5fb2635fe0a5c75ee7cc5e8c628b38ab223134e585f`。已用原件在当前源上复跑 Pre-U1，1 项通过。 [恢复作业](https://github.com/chrenguo-stack/HomeAssistant_Anti/actions/runs/47502963573/job/145620879853) |
| HA 目标 | 原 Actions ZIP `13391983948` 当前返回 404，原 run 工件列表为空。按 GHCR 固定 ARM64 manifest `sha256:5881590fca108a6e6b5eb9fff1718baeddda9d6dd5b52d1594e3386fe33b4d66` 取回相同 OCI 镜像。config `sha256:59160fc724d82aa83186f577f46aa8c8abe40af4052502eb32b621943582a5f6` 与归档一致，22 层的压缩摘要和解压后的 diff ID 均回验，rootfs diff IDs SHA-256 `971b2515c2e33e9b661f40f87494519dd5d4db945a35384709c694ecc93f60c9`。 [上游原 run](https://github.com/chrenguo-stack/HomeAssistant/actions/runs/41976542377) · [镜像身份](artifacts/r9-02-exact-inputs/ha-portable-identity.json) |
| HA 传输 | 冻结校验器返回 `oci_layer_media_type_unsupported` 时，拒绝直接接纳 zstd OCI 布局。保持镜像 config 和解压层字节，重封装为 Docker save tar.gz，832,049,626 字节，SHA-256 `3c9105d222a280a50fbbf99901e4383e593cb91ed3b9dd67aa39f0e7268a8782`。现有单标签装载校验器通过，实验签名绑定此新传输摘要。原传输 tar.gz 的 SHA-256 仍为 `eba1da958fc9c759c30d1cb34445c364e895bcd8d5e6c0d8392ab6849ece9973`。 [重封装方法](artifacts/r9-02-exact-inputs/README.md) |
| 冻结 Manager 前代 A | Manager B 冻结包指定 `fresh-b863ddd95909`（原工件 `13206763644`，内层 TAR SHA-256 `ea158fbefe81084989941b951e0f5c8c65f630748c72bef3f8d03a1c453c328f`）。原仓库和迁移仓库的工件 API 均返回 404。历史源码的构建用浮动 `python:3.11-slim` 和 pip 解析，源码提交可以用于新构建，原镜像身份需要额外证据。 [前代绑定](../../../infra/n3w-t1/upgrades/manager-b863ddd95909.json) |

## 真实 HA 控件复验

- Manager 使用恢复原件内的真实 ARM64 TAR 和隔离实验签名。从 HA 设备页双击实际候选 `fresh-5b32e1ae8210`，两个 QoS 1 请求进入同一笔事务。首个 IPC 回执丢失，第二次被同笔接纳。观察链路停止后宿主夹具完成提交，独立状态页回读成功。宿主 IPC 停止时返回 503，恢复后与 HA 设备页的成功终态一致。前代运行身份和镜像变更以隔离夹具提供。
- HA 使用重封装的真实镜像字节。冻结宿主经实验签名和已校验档案生成状态 pin，真实 HA 控件经正常 MQTT 与 Unix IPC 产生 `PREPARE` 和 `INSTALL`。同一笔账本从 U1、U4 到 U5 保留新 TAR 摘要及长度，截止到宿主重校验请求。USB 供给和前代运行身份来自夹具。
- 浏览器阶段延续回环实验服务和模拟宿主运行身份。Raw zstd、正常传输、用户控件和原生镜像运行各自绑定证据。 [脱敏事件](artifacts/r9-02-exact-inputs/browser-events.jsonl)

## 原生 ARM64 运行

使用 GitHub 托管 Ubuntu ARM64 Runner 补足当前 Cloud 的 amd64 和 Docker 存储条件。冻结 Manager TAR 原字节成功 `docker load`，config ID 匹配且镜像内命令可执行。按不可变摘要拉取的 HA 目标和 Broker 目标，其 ARM64 config ID 均匹配归档。

同一专用网络和配置挂载内，由真实 Docker 运行 HA 前代 `2026.10.0-0c73235a`，切换至 `2026.10.4-5881590f`，再恢复至前代。每一步对照实际运行镜像 ID，Manager 和 Broker 的容器身份保持一致。HA 恢复后，MQTT 配置条目 ID、两条 Recorder 读数（24.5 和 25.5）及监测自检均通过。Manager 业务进程用 R9 源码构建的实验镜像，Broker 运行冻结 2.1.4 镜像。此项由直接 Docker 夹具触发。浏览器签名和 U5 准入在前一节独立验证。 [原生 ARM64 作业](https://github.com/chrenguo-stack/HomeAssistant_Anti/actions/runs/47503470788/job/145622440361) · [验证源码](https://github.com/chrenguo-stack/HomeAssistant_Anti/commit/eb0eb8f5512e7dd97b1b925eeca2dad8aa32ac1a)

## 余项

精确 Manager A→B、B 之后下一组件故障及回退的数据连续性仍待真实控件发起的完整宿主验收。继续输入为可按冻结摘要回验的 Manager A 镜像，或经过确认的等价前代组合。R9-03 统一候选冻结保持暂停。

`TEST_EVIDENCE_IDS=EV-20261205-047,EV-20261205-048,EV-20261205-049,EV-20261205-050,EV-20261205-051`
