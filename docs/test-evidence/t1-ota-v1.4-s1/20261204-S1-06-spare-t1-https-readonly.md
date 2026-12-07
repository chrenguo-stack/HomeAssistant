# S1-06 备用 T1 只读基线与 HTTPS 下载探测

2026-12-04（新加坡时间）。从固定交接继续。证据 `EV-20261204-004` 来自操作员回传的两次备用 T1 终端输出。 [续接交接](../../development/N3W_T1_OTA_V1_4_1_S1_06_MINIMAL_HTTPS_NEW_CHAT_HANDOFF_20261204.md)

## 只读基线

备用 T1 身份校验通过。三组件均为 `linux/arm64`，镜像绑定均为 `dynamic`。两项宿主 OTA 单元 `n3w-t1-ha-ota-ipc.socket` 和 `n3w-t1-ha-recovery-retry.timer` 均为 `active`。活动组件为 `null`，待处理产品意图为 `false`。

| 组件 | 运行版本 | Docker 运行镜像 ID |
| --- | --- | --- |
| Manager | `fresh-592bdeb15b49` | `sha256:6bfc30dcb0715be5c7df5b31aa7abaa61f1195c7b8dbb21729acf9781904a628` |
| Home Assistant | `2026.10.4-5881590f` | `sha256:31bc185bfa185ed3dddce2f5bab867eb7d4ae96302bfd8b7f839fb0a9d5b7365` |
| Broker | `2.1.2-3184566d` | `sha256:df265f1e2b2e3dc35d5eb194e698c598e01c5ebca370da307b34332f9bf0a563` |

- 已接受 release ID 为 `5b045ecae6f783a6b7d5271d03bd1796e008fe6beb5653668ab90e0958887457`。用归档的同 ID 组合记录与实测运行身份复算，得到相同运行绑定 SHA-256 `f9c774ac3dabdb81712e4ef777940c8048fa86fffacf567eaa25b2444d8cece2`。
- 已装 R2 PYZ SHA-256 为 `5be82d4e9868fbcfc7ef63c991c06152c43ae6e227b4ce9dc036d25f3e756c28`。原测试公钥 SPKI SHA-256 为 `587590500cfcc04f16ba8e72b02fdcbd225a8af6cfbe3fbfb07555d3f08d4352`。
- 现行信任策略最低序号为 `1`。Manager 缓存与 V2 账本为 `2`，Broker 缓存与账本为 `4`。实测高水位为 `4`。

## 真实 HTTPS 小文件

操作员在独立测试目录 `/host/s1-06-test/` 放置 `probe.txt`，正文为 `S1-06 HTTPS probe` 加 LF。备用 T1 用实装 R2 内的 `_https_response` 从 `ota.hahub.top` 获取 `/host/s1-06-test/probe.txt`。该客户端使用系统 CA 校验 TLS，要求直接返回 HTTP 200 和原始字节。备用 T1 逐字节比对结果为 `HTTPS=200 bytes=18 内容匹配`。探测文件预期字节的 SHA-256 为 `168864b0cd700cf9d7985c3e88ee65ae53e94bd933b5275207529e93894a1e02`。

## 后续候选绑定

候选为 PR #12 `051ee767a901b52131386470ed8d5fa96a82d2f7` 的 `fresh-051ee767a901`，原生 ARM64 工件 `15733014507`。CI 回下载复核的 TAR 为 62,982,656 字节，SHA-256 为 `a1f74c7c21bec398fa63493182d61321f1548381d803fc7d3884a641fd7e24d8`。现运行与候选来源的 Manager Docker 构建上下文 Git tree 相同，为 `4f4d552de31fcedf2cf277d63225b32968d9b6d1`。候选草稿将组合版本设为 `0.0.6`，其 release ID 为 `9368976c0ff9692e63859f365d2bde3782c29700e03f1b295bbda6b6aff2e29d`。验证器确认仅 Manager 升级，两项同伴和运行合同保持原值。暂拟序号 `5`，待发布前重核。 [候选工件](https://github.com/chrenguo-stack/HomeAssistant_Anti/actions/runs/47130926214/artifacts/15733014507)

本条通过范围为现场基线和小文件下载。原始 ZIP 的独立复算、离线签名、公钥登记、签名候选自动准备和 HA 一键安装均为后续步骤。Cloud 代理拦截了 GitHub Actions 工件存储重定向，源 ZIP 应在有 GitHub 下载权限的一侧核验。 [离线签名操作](../../development/N3W_T1_OTA_HOST_SIGNER_ENROLLMENT.md)
