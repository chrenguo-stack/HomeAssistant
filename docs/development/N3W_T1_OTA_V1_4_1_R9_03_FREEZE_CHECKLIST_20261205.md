# N3-W T1 OTA V1.4.1 · R9-03 统一候选冻结清单

统一候选待正式冻结。2026-12-06（新加坡时间），用户批准以升级前告知、宿主自动恢复和 HA 恢复后查结果作为本轮交付范围。以下验收取代 V1.4.1 §8 中本轮独立状态入口的交付要求。R9-02 收口提交 `5cbd738a9d18fc9c02bf983839cdcb16fc0c3342` / tree `5639ba598fb808d5ab9dfba4ebf0fb42948bd9f9`。 [R9-02 隔离收口](../test-evidence/t1-ota-v1.4-s3/20261205-R9-02-confirmed-baseline-host-rollback.md) · [V1.4.1 架构与门禁](N3W_T1_CORE_STACK_OTA_PRODUCT_ARCHITECTURE_V1.4.1_20261130.md)

## 候选身份

| 组件 | 候选绑定 | 冻结前工作 |
| --- | --- | --- |
| Manager | `fresh-dc1b3bde17ff`，工件 `15944516210`，ZIP `9115802ff9a2d69789796aa640c07fd9fde5af5cb9f65eb3e56591f2e44f8193`，TAR `2a13b87995924a8d2f105dfe67042ce6bf47eee3f0fad26b0a939361bb586976`，config ID `sha256:45143264ec71d9e6064074ee0d21cba6e41c9d540eab03a4b66c60f78b988602` | 源码 `dc1b3bde17ffb7f15f0695194b0e40afe0f16498`，本地真实 HA 用户路径、原生 ARM64 回归和独立工件回验通过。正式验签已绑定备用机实测前代和 Manager 单组件计划。 [原生构建](https://github.com/chrenguo-stack/HomeAssistant_Anti/actions/runs/47547284440) · [HA 恢复结果](../test-evidence/t1-ota-v1.4-s3/20261206-R9-03-maintenance-journey.md) |
| Home Assistant | `2026.10.4-5881590f`，OCI manifest `sha256:5881590fca108a6e6b5eb9fff1718baeddda9d6dd5b52d1594e3386fe33b4d66`，config ID `sha256:59160fc724d82aa83186f577f46aa8c8abe40af4052502eb32b621943582a5f6`。现验重封装 TAR.GZ `3c9105d222a280a50fbbf99901e4383e593cb91ed3b9dd67aa39f0e7268a8782` | 原 Actions ZIP `13391983948` 已不可取。将通过冻结装载器的传输字节作为新绑定，按批准前代和兼容组合作正式验签。 [HA 传输复验](../test-evidence/t1-ota-v1.4-s3/20261205-R9-02-exact-input-recovery.md) |
| Broker | `2.1.4-5d96ab48`，OCI manifest `sha256:5d96ab48dab65f1198659af538139d999ab474dd78ee1c231ffff0f4d52552e0`，config ID `sha256:7242e9c4722390ce92de3f4a9fb4f21ae8b2d4ed27783f4613d431d128f3af3f`，TAR `e20fd5e3abbc9715d82a8f5d3821e746d71ef1b530e3b146053423e8bb133a8c` | 固定导出器重建的 27,893,760 字节与旧摘要逐字节匹配。按拟开放的 Manager/HA 同伴组合闭合兼容证据。 [Broker 目标清单](../../infra/n3w-t1/upgrades/broker-2.1.4.json) |
| Updater | `0.2.0`，工件 `15860198124`，外层 ZIP `1871eaf5b1ea3a52d2ecf2e85a4210b812ed6759f5a42dfc58e9d17a94c431ce`，PYZ `3f3d275d7e2839fe29d06ce4b69603d2a60339ad0768fce4357cb32d3db8fa05` | 同时绑定恢复 ZIP 与独立底座 ZIP。签名复核按独立更新轴和批准信任根办理。 [独立验签证据](../test-evidence/t1-ota-v1.4-s2/20261205-UOTA-05-exact-candidate-review.md) |

独立「OTA 进程状态页」原型及宿主包工件 `15932247644` 保留为历史证据。基础版使用现有 HA 设备页和宿主 Updater，部署输入仅需 OTA 下载通道及既有设备能力。 [状态页原型验收](../test-evidence/t1-ota-v1.4-s3/20261205-R9-03-status-product-delivery.md)

历史 Manager A 重建镜像 `r9-02-a-b863ddd95909` 的用户确认范围为 R9-02 隔离前代。当前仓库生产参考组合为 Manager `fresh-5b32e1ae8210`、HA `2026.10.0-0c73235a`、Broker `2.1.2-3184566d`。备用 T1 历史记录采用另一产品组合，在 R9-04 以只读现场采样确认实际组合。 [当前生产权威](../../infra/n3w-t1/production/t1-core-stack-current.json) · [备用 T1 历史记录](../test-evidence/t1-ota-v1.4-s2/20261205-UOTA-06-spare-signed-trial-accepted.md)

2026-12-06 的签名前复核确认，冻结 Updater 会拒绝直接使用仓库参考发布的历史 Compose 路径。正式绑定以获准的实际前代读回、已确认的 S1 测试下载通道和原受控签名入口为准。 [签名前审计](../test-evidence/t1-ota-v1.4-s3/20261206-R9-03-signing-input-audit.md)

上一批精确工件已完成离线签名与回下载验签演练。新版 Manager 使用本轮精确工件重新绑定并验证；HA、Broker、Updater 先核对历史工件绑定及其适用的前代和同伴组合。 [离线演练结果](../test-evidence/t1-ota-v1.4-s3/20261206-R9-03-signing-input-audit.md#精确候选离线签名与回验演练)

## 冻结门禁

- [ ] 统一包含冻结工件、签名索引、每个获准的单组件迁移及确切前代。每条迁移声明另外两个组件的身份、兼容性及失败回退边界。实机预检使用同一套可核验输入。
- [ ] 核对 HA 新传输的正式签名绑定，以及 Manager 和 Broker 的批准迁移和回退清单。独立回下载复算 ZIP 与内部载荷，通过与设备信任根一致的验签。
- [ ] 用户在任何安装请求之前看到目标组件、可能暂停的服务、保持供电和保留必要 U 盘的提示。仍运行历史 Manager 的首次升级，随同该次获准安装提供并核对同一份升级前指引；之后通过 HA 现有更新入口展示。
- [ ] 从真实 HA 控件发出一次获准安装。以状态读回和持久账本分别核实正常提交、自动恢复旧版，以及 HA 恢复后显示的组件终态和实际运行版本。状态未知和等待原 U 盘期间继续显示相应进展，不能提前显示已恢复。原 U 盘安全拔除仍以宿主确认结果为准。
- [ ] 为获准迁移提供维护指引。升级后等待服务自行恢复，然后从 T1 设备页打开「系统更新状态」。等待时间以代表性实测为依据，超过窗口后检查 T1 供电和局域网，保留原 U 盘并联系维护人员。宿主事务记录决定结果。
- [ ] 准备同一冻结候选的 R9-04 备用 T1 只读检查输入。实机写入、故障注入与发布仍在各自授权阶段执行。

## 正式冻结前的输入复核

备用 T1 已通过正式序号 `6` 的完整现场 HTTPS 回读，已登记新业务公钥和下限 `6`。验收前代仍为组合 `0.0.6`，现行 Updater 仍为 `0.2.0`。本轮签名清单绑定 Manager `fresh-dc1b3bde17ff` 单组件目标组合 `0.0.7`。 [现场回读](../test-evidence/t1-ota-v1.4-s3/20261206-R9-03-s1-publication-and-spare-trust-cutover.md) · [独立验签](../test-evidence/t1-ota-v1.4-s3/20261206-R9-03-replacement-manager-signing-handoff.md)

| 核对项 | 结果 |
| --- | --- |
| 本轮 Manager 的冻结输入 | 精确 ARM64 工件、实测前代、兼容性、正式签名、测试通道及新业务信任均已对齐。 |
| HA、Broker 和 Updater | 序号 `6` 只签发 Manager。签名清单沿用实际前代的 HA、Broker 与运行绑定。Updater 作为独立执行底座。 |
| 用户侧现场验收 | 当前通过隔离 HA 控件的提示、正常提交和回滚结果复验。备用 T1 的首次升级前提示、真实 HA 安装及自动恢复仍须在相应实机验收阶段核对。 |
| R9-04 输入 | 使用同一份序号 `6` 候选和业务公钥，复核已接纳组合、三个实际镜像身份、信任状态及签名有效期。当前现场回执作为比对基线。 |

沿用同一台备用 T1、S1 测试下载通道及原受控签名入口。优先以 Manager 单组件候选做核对。在同一份现行快照内核对已接纳 Stack release ID、三个实际 Docker 镜像 ID、Compose 路径及绑定模式、业务通道当前索引高水位和设备信任指纹。用设备的实际前代生成候选兼容性材料，然后提交相应单组件范围与签名。历史 S1/S2 回执用于复核和预填。HA、Broker 及 Updater 是否有适用迁移，以实际前代和已批准范围为准。
