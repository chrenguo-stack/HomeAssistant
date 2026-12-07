# S1-06 备用 T1 真实 HTTPS 发布验签与自动准备入口

2026-12-04（新加坡时间）。Mac 正式签包为 `EV-20261204-008`。操作员上传候选和索引后，备用 T1 的已装 R2 HTTPS 客户端从 `/host/s1-06-test/` 直接读取索引、清单、两份签名与兼容性文件。索引和清单摘要与签包回执匹配，签名和兼容性验证通过。备用 T1 用同一数据和被改动一个字节的清单签名复测，验签器返回 `signed_release_signature_invalid`。镜像 URL 直接响应 HTTP 200。现场结果 `CHANNEL_VERIFY=PASS sequence=5 archive_http=200 bad_signature=REJECTED`，证据 `EV-20261204-009`。 [签包回执](20261204-S1-06-manager-mac-signing-preparation.md)

下一步从 Mac 将固定提交的 [宿主准备命令](../../../tools/execution_packages/n3w/t1_ota_s1_06/manager-https-sequence-5/prepare_on_spare_t1.py) 送入现有备用 T1 终端。命令绑定 SSH 主机指纹、R2 摘要、空闲事务、前代组合和实测运行绑定。它重核已发布签名、序号及兼容性，复查原高水位 `4`，并确认 Manager 恢复门禁。原信任和原 Manager 批准作为私有文件备份在 OTA 状态根下的 `s1-06-manager-https-seq5-predecessor/`。在现有 worker 与事务锁内登记最低序号 `5` 的测试信任及单一候选批准，一并读回确认。原生定时器负责下载、验证和暂存 TAR。命令只观测匹配的 `UPGRADE` offer 和已准备 TAR 摘要，实际安装由操作员在 HA 点击触发。

使用逐字节复现的 R2 PYZ 验证事务锁、受保护的权威文件和原批准读取器。隔离测试注入批准写入失败，确认原文件恢复，固定备份保持可读。重试成功，同一输入再次执行仅复用登记结果。测试使用模拟运行前代。证据 `EV-20261204-010`。备用 T1 的正式信任登记、定时器下载及准备、HA 一键安装和健康验收仍待执行。

## 宿主登记已完成，自动准备待诊断

备用 T1 回传 `HTTPS_APPROVAL_ACTIVE`，原测试信任和原 Manager 批准已备份在 OTA 状态根下的 `s1-06-manager-https-seq5-predecessor/`。入口随后在 120 秒的观测窗口内返回 `HTTPS_AUTO_PREPARE=PENDING`。此结果确认受保护的登记及批准已经写入和读回。定时器是否到达候选处理、TAR 当前状态和拒绝原因仍待取证。HA 升级尚未触发。证据 `EV-20261204-011`。

诊断顺序为现有定时器及服务日志、实机准备状态和已登记的批准。如果现场仍空闲，且缓存中尚无确切候选，可在同一文件系统的私有临时目录使用已装 R2 的 `_refresh` 单独运行一次准备逻辑，显式返回原定时器吞掉的候选异常。该诊断与真实候选目录及 OTA 账本隔离，结果不能记作定时器自动准备通过。

## 原生定时器自动准备通过

后续只读诊断在正式 Manager 缓存中找到绑定清单 `8fa38363cc0f905af9b9c3dbc5ffd21950ded55b8d8839cbe18696d454db6d19`。产品读取器重新验证已准备签名和候选身份，正式 TAR SHA-256 与签名目标匹配。已就绪的 Manager 目标为 `fresh-051ee767a901`，下一动作 `UPGRADE`，offer ID `78fb212603942a5f58d3c8504d50d83ed7470c52c248de0e7f12afcd334e5e3d`。诊断走 `LIVE_READY` 分支。此前的原生定时器已多次运行并正常退出，活动事务为空、待处理意图为否。

这次回执确认真实 HTTPS 渠道的自动下载、验签和准备已经完成。首次 120 秒观测返回 `PENDING`，后续观测到候选就绪，具体耗时未记录。下一步在备用 T1 的 HA 对该 Manager 候选点一次「升级」，以意图、事务、已接受组合、实测镜像身份及健康收口。证据 `EV-20261204-012`。

## HA 一键升级及终态

操作员执行 HA 的 Manager「升级」后回传同一 offer 的宿主只读结果 `QUEUED → RUNNING → COMMITTED`。`COMMITTED_HEALTHY` 的七项校验全为真，确认实际 `UPGRADE` 意图只消费一次安装授权，序号 `5` 的清单及发布组合已接受，Manager 运行身份与事务账本一致，HA 和 Broker 运行身份与升级前相同，OTA 恢复到空闲。Manager 和 HA 的 MQTT 认证均为 `true`。HA 本机未认证 HTTP 请求返回预期的 `401`。证据 `EV-20261204-013`。

| 结果 | 精确值 |
| --- | --- |
| Manager 版本迁移 | `fresh-592bdeb15b49` → `fresh-051ee767a901` |
| 事务 SHA-256 | `9c8417fb5a4f130becc78db3bb283265a05dc10db374b6c57feb2f27edc700bb` |
| 已接受组合 | `0.0.6` / `9368976c0ff9692e63859f365d2bde3782c29700e03f1b295bbda6b6aff2e29d` |
| 运行绑定 SHA-256 | `c02ebafb652a7d8ba57810bfd545dcffcd96bf64d2a4380da7e7ac53d7d0aaf7` |
| Manager 实机 Docker ID | `sha256:5bedcb1407201e1a566948f218da8c611e64638adf1cbb8a4e78ec9d05625928` |
| HA 实机 Docker ID | `sha256:31bc185bfa185ed3dddce2f5bab867eb7d4ae96302bfd8b7f839fb0a9d5b7365` |
| Broker 实机 Docker ID | `sha256:df265f1e2b2e3dc35d5eb194e698c598e01c5ebca370da307b34332f9bf0a563` |

用通过签名验证的候选组合和三项实测 Docker ID 独立复算运行绑定，结果一致。CI 构建时的 Docker ID `sha256:044590a75c8e307aae23af8ed8c5fa7b33f1e3ce32550a9f566dc4fa80007d83` 与备用 T1 实机记录分别保留。R2 装载校验通过平台、配置语义与 rootfs diff ID 绑定同一已验签 TAR，并把本机观察到的运行 ID 纳入事务及接受组合复核。HA 页面结果文字未随这次终态回执提供，终态依据为宿主记录。

## S1-06 出口复核

三组件源码与适用 CI、USB 安全拔除、现有只读状态和此前 Manager/Broker 本地一键入口证据仍适用于阶段出口。真实渠道覆盖了备用 T1 的 HTTPS、签名及错误签名拒绝、原生定时器自动准备和 HA 一次触发的 Manager 健康提交。S1-06 在备用 T1 的验收范围内通过，可进入 S1-07。S1-07 尚未启动。测试信任采用最低索引序号 `5`，原信任和批准的受保护备份保存在备用 T1 的 OTA 状态根下，供后续实验室维护使用。 [三组件复核与 USB 验收](20261203-S1-06-three-component-and-usb-review.md) · [本地一键实机证据](20261203-S1-06-one-click-entry.md)
