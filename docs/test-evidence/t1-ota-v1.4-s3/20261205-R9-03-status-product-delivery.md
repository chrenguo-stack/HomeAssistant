# R9-03 · 独立状态页产品包与新版 Manager

2026-12-05（新加坡时间）。从候选准备归档 `497d545df43a48e774fc8f6951f1b4ed9837ae42` 继续。产品源码 `c79e0b9bf3f0e4a08bd9121bdc9e6003fb7a587f` / tree `dd1a10921b98aea4930c1d0bca6d5cff9f61bd77`。 [冻结清单](../../development/N3W_T1_OTA_V1_4_1_R9_03_FREEZE_CHECKLIST_20261205.md)

状态页现在有独立宿主 Debian 包、持久 systemd 单元及用户网址配置。只读页面沿用已验收的冻结 IPC；服务监听回环。配置 HTTPS 入口后，服务将地址写入 Manager 的现有只读挂载，HA 的设备配置链接和 HA 更新摘要在提交升级以前发布。 [交付配置](../../development/N3W_T1_OTA_STATUS_DEPLOYMENT.md)

## 回验证据

- 同一源码两次构建的 Debian 包逐字节一致，在原生 ARM64 Runner 实际安装并启用包内 systemd 单元。测试验证正常 HTTPS 访问、401 拒绝未认证、405 拒绝 POST、404 未知路径以及 400 拒绝错误 Host。停三项业务试验进程仍返回 200，宿主 IPC 断开时返回 503、恢复后同一网址回复 200。状态进程退出后 systemd 重启成功。无效配置撤销宿主发布文件。站点 TLS 和认证用测试网关，业务状态由独立试验进程提供。 [包验收作业](https://github.com/chrenguo-stack/HomeAssistant_Anti/actions/runs/47519471505/job/145672343613)
- 经独立下载通道回下载宿主包 ZIP `15932247644`，复算 ZIP 和 `.deb` 全部摘要，ZIP CRC 通过。独立解包后用系统 Python `-I` 启动入口帮助命令通过。 [宿主包 ZIP](https://github.com/chrenguo-stack/HomeAssistant_Anti/actions/runs/47519471505/artifacts/15932247644)
- 新 Manager `fresh-c79e0b9bf3f0` 从精确源码子树在原生 ARM64 构建。CLI、`pip check` 和 Ruff 通过，完整回归 1579 项通过、1 项跳过。初跑在只提取 Manager 子树的测试目录缺少仓库级测试依赖，在收集阶段失败；改在子树摘要相同的完整源码树运行。 [失败作业](https://github.com/chrenguo-stack/HomeAssistant_Anti/actions/runs/47519438547/job/145672242906) · [通过作业](https://github.com/chrenguo-stack/HomeAssistant_Anti/actions/runs/47519471505/job/145672343455) · [候选摘要](artifacts/r9-03/status-delivery-binding.json)

## 正式冻结前

部署方需给出已批准的独立 HTTPS 根网址和认证策略。正式签名沿用受控签名端并使用设备对应的业务信任根及独立 Updater 信任根。签名材料需要已批准的单组件前代组合、正式通道及索引序号、有效期和精确候选摘要；归档只接收签名、公钥与验收凭据。S1-06 历史业务签名与 UOTA-06 历史试运行签名各自有既有范围和有效期。 [既有业务签名入口](../t1-ota-v1.4-s1/20261204-S1-06-manager-mac-signing-preparation.md) · [Updater 现场签名复验](../t1-ota-v1.4-s2/20261205-UOTA-06-spare-field-signature-verification.md)

精确候选浏览器首轮已加载并核对镜像与冻结 Updater，测试覆盖脚本在两个相似的设备页访问点中未能唯一定位第一个入口，执行停在 HA 启动前。复跑将核验定位到首次设备页访问，并要求最终结果同时具备升级前链接与实际 Manager 提交。 [浏览器首轮](https://github.com/chrenguo-stack/HomeAssistant_Anti/actions/runs/47519629702/job/145672833476)

原生复跑按 ZIP/TAR 摘要和 Docker config ID 重读前代及新候选。真实 HA 设备页在点击任何升级控件前显示配置的独立 HTTPS 链接。一次 Manager 操作经 MQTT 和冻结 Updater 到达 `COMMITTED`，原 HA/Broker 运行身份和登记延续，新登记可写。随后 Docker 场景注入 HA 候选启动失败并恢复前代，新 Manager 提交及登记保留。此会话中的浏览器链接使用实验网址，宿主包网络验收在独立实验网关运行。 [原生 HA 与新版候选作业](https://github.com/chrenguo-stack/HomeAssistant_Anti/actions/runs/47538552943/job/145731381765) · [脱敏事件](artifacts/r9-03/status-delivery-native-events.jsonl)

完成产品宿主包与新版 Manager 的隔离交付验收。当前环境缺少部署方批准的正式站点配置和受控签名入口，正式冻结仍待这两项输入及批准前代的发布绑定。R9-04 只读预检继续处于冻结之后。

`TEST_EVIDENCE_IDS=EV-20261205-072,EV-20261205-073,EV-20261205-074,EV-20261205-075,EV-20261205-076,EV-20261205-077`
