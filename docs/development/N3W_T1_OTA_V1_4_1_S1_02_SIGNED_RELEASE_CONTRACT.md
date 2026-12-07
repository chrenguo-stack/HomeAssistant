# V1.4.1 S1-02 D3 单组件签名发布合同

本合同适用于 Manager、Broker 和 Home Assistant。使用现有 [组合发布身份](../../tools/n3w_t1_core_stack_release.py) 和 [便携镜像校验](../../tools/n3w_t1_portable_image_identity.py)。已有 HA 签名发布格式及 HA 专用候选、准备和恢复判定继续使用原 schema。

## 签名数据

| 文件 | Schema 和约束 |
| --- | --- |
| 签名索引 | `gh.n3w-t1-ota-single-component-index/1`，字段为 `sequence`、`expires_at_unix`、`entries`。序号为正整数，必须达到宿主本地信任策略下限。每个条目包含 `component`、`release_id`、`release_path`、`release_sha256`。路径和清单摘要各自唯一。同一索引可公布多个独立迁移。 |
| 签名发布清单 | `gh.n3w-t1-ota-single-component-release/1`，字段为 `component`、`expires_at_unix`、`predecessor`、`predecessor_runtime_image_ids`、`target`、`archive`、`compatibility_sha256`、`minimum_updater_version`、`required_updater_capabilities`。两份组合身份均使用现有 stack release schema。索引条目的组件、目标 release ID 和清单原始字节 SHA-256 必须匹配。 |
| 目标工件 | `archive` 包含 `path`、`size_bytes`、`sha256`、`platform`。路径为限定相对路径。平台为 `linux/arm64`。目标组合以 `tar_sha256` 绑定工件，归档内容必须通过便携镜像校验并只能载入目标镜像引用。 |
| 兼容性复核 | `compatibility_sha256` 绑定由宿主独立验证的本地复核材料，覆盖前代到目标的兼容性及目标到前代的回滚。宿主当前 Updater 版本和能力必须满足清单声明。 |

索引和清单均使用现有信任策略的 Ed25519 公钥验证独立签名。签名覆盖原始字节。拒绝过期、重复字段、未知字段、非预期 schema 和未经签名索引绑定的清单。产品分发沿用受限 HTTPS 来源，缓存重核按本地签名材料进行。

前代与目标组合必须恰有一个组件发生变化，另两个组件记录完全相同。本合同要求当前执行原语保持运行合同一致。零差异、合同单独变化、多组件变化、同一镜像引用指向不同内容均拒绝。

## 本地重核

准备时保留签名索引与清单原始字节及各自签名，并用 `ReleasePin` 绑定索引序号、索引 SHA-256、目标 release ID 和发布清单 SHA-256。安装适配器在本笔事务锁内调用 `recheck_component_install`。本地材料齐全时可离线重核。

- 宿主使用当前本地信任根、有效索引序号下限、实际 Updater 版本和能力重新验签，核对准备时的发布绑定。
- 宿主从实际健康前代和接受记录核对组合。运行事实采用规范 JSON SHA-256，根字段为 `release_id`、`runtime_contract`、`components`，每个组件包含 `reference`、`runtime_id` 和 `platform`。目标前代与两个 peer 都必须和签名组合匹配。
- 宿主按组件规则独立核实兼容性、可信恢复材料和当前容量。调用方传入的事实必须来自宿主测量及本地可信记录。
- 使用同一个本地流重新校验目标工件的长度、摘要、镜像引用和平台。最后检查事务、发布绑定、安装意图 SHA-256、未消费状态和有效期。失败时直接返回，调用方在成功返回后才可消费意图或停服。

`t1-core-updater check-component-release` 是工程侧只读入口，使用显式选择的信任策略，从缓存目录读取 `index.json`、`index.json.sig`、`release.json`、`release.json.sig`，并校验指定镜像归档。它返回经过校验的工件和发布身份。组件引擎接入时仍须提供本地事务、运行事实、兼容性、恢复和容量证据。

## 回归覆盖

- 三组件合成签名清单使用相同入口。有效本地材料在网络调用被禁用时仍可重核。
- 签名、索引绑定、过期、组件差异、同名镜像、工件、实际前代与 peer、Updater、授权、恢复和容量各有拒绝用例。
- HA 旧格式继续经过现有验证、候选暂存和安装意图回归。Manager 和 HA 工程包包含共用验证依赖。

## Manager 产品入口

Manager 的 Generic V2 `apply` 在原事务锁内读取宿主准备材料，重新核对前代、签名、归档、兼容性和一次性授权后才写入 APPLYING。工程侧 `plan` 仍是只读检查。产品安装使用状态目录 `signed-releases/manager/archive.tar`，授权由受信任的宿主准备方单独提供。

| 位置 | 受保护的输入 |
| --- | --- |
| `signed-releases/` | `trust.json` 使用现有信任 schema，`accepted-release.json` 使用现有组合发布 schema，记录宿主已接纳的前代组合。 |
| `signed-releases/manager/` | 原始签名索引、签名清单、单镜像归档和现有兼容性复核格式的 `compatibility.json`。 |
| `prepared.json` | `gh.n3w-t1-ota-prepared-component-release/1`。字段 `release` 为四字段发布绑定，`target_sha256` 和 `baseline_sha256` 为准备时采用的规范目标与基线摘要。其规范摘要作为 Manager 事务身份。 |
| `install-authorization.json` | `gh.n3w-t1-ota-install-authorization/1`。字段 `transaction_id`、`release`、`intent_sha256` 和 `expires_at_unix` 绑定一次安装。持久事务和历史保留已消费授权摘要。 |

准备方使用同一宿主锁更新材料，目录和文件仅允许宿主所有者访问。实际运行组合和服务所有权由宿主观测核对。Manager 的恢复准入要求精确前代镜像仍可用且绑定为动态，兼容性证据必须证明镜像回退无需数据库、配置或运行模板迁移。需要载入目标镜像时，使用 Docker 存储的实测可用空间核对归档和层大小。

## Broker 产品入口

Broker 使用同一准备材料布局，组件目录为 `signed-releases/broker/`。 `broker-prepare` 在写入事务和载入镜像前验证签名、当前组合、兼容性、归档和镜像空间，并在 B3 事务保留准备记录摘要及发布绑定。 `broker-install` 在原事务锁内读取 B3 记录，重核同一组材料和已载入镜像身份，然后验证绑定到 Broker 事务 ID 的授权。需要先以当前文件度量确认备份空间。停服后仍按原恢复流程创建并验证一致性备份。

## HA 产品入口

HA 的工作器从宿主受保护的 `signed-releases/homeassistant/` 读取共同签名索引、清单、准备记录和兼容性复核。准备记录的基线摘要取现有 HA 账本 `current_image_identity` 的规范 JSON SHA-256。工作器也核对原 HA 已批准清单的账本摘要、发布 ID、候选镜像和归档大小。准备成功后，发布绑定写入原 HA 事务，原有安装授权继续绑定该事务及其准备材料。

安装时使用原文件系统的已认证目标归档流重核签名。HA 已有检查提供精确运行组合、前代归档、容量与安装授权，随后按原有备份与恢复流程切换。已经进入恢复流程的历史账本继续使用其原有恢复材料。
