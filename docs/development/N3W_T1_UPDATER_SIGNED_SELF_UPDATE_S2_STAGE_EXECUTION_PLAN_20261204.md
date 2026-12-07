# N3-W T1 OTA V1.4.1 · S2 Updater 签名自更新执行计划

2026-12-04（新加坡时间）。V1.4.1 §7 与 §9.2 是产品权威。S2 沿用原路线图的 UOTA-01 至 UOTA-07 编号和顺序。 [V1.4.1 架构](https://github.com/chrenguo-stack/HomeAssistant_Anti/blob/efd9865e34d16a748b079d99735e72054912a9e0/docs/development/N3W_T1_CORE_STACK_OTA_PRODUCT_ARCHITECTURE_V1.4.1_20261130.md#7-checker-与-updater-自更新) · [原 S2 路线](N3W_T1_CORE_STACK_OTA_V1_3_POST_BROKER_ROADMAP_AND_NEW_CHAT_HANDOFF_20261128.md#4-下游阶段概览供全局对齐不提前展开实现)

~~~text
PLAN_ID=N3W_T1_UPDATER_SIGNED_SELF_UPDATE_S2
PLAN_VERSION=1.2
PLAN_STATUS=ACTIVE
LONG_TERM_GOAL=安全交付可恢复的 T1 单组件 OTA
STAGE_GOAL=交付可验签、可自检、可恢复前代的独立 Updater 维护事务
IN_SCOPE=签名包与本地信任、空闲互斥、自检切换、可启动前代和中断恢复、旧账本与状态兼容、隔离回归和获授权备用 T1 验收
OUT_OF_SCOPE=MOTA、业务组件联合切换、S3/R9 用户产品验收、S4/R10 合并与发布、生产授权或写入
TASK_CHAIN=UOTA-01 -> UOTA-02 -> UOTA-03 -> UOTA-04 -> UOTA-05 -> UOTA-06 -> UOTA-07
INITIAL_TASK=UOTA-01
STAGE_EXIT_CRITERIA=同一候选的签名交付与签名拒绝、成功切换、受控失败和中断恢复、前代可启动、三组件业务 OTA 和旧账本兼容均有适用验证；实机与发布限制明确；证据归档并指向 S3
TASK_CHAIN_MUTATION_ALLOWED=false
~~~

## 进入基线与设计约束

- S1 收口归档 `2b42a294161e8ba0bdd7c2579bb4fdf7c89d683f`，证据 `EV-20261204-043`。S2 独立分支 `integrate/n3w-t1-updater-self-update-s2-20261204` 从 PR #12 的精确实现 `a8fb3516e555db58ec5069eae4cac3ad481461e3` / tree `ed02b7e41c34b71d94b53659dcb932226d1bed42` 建立，并导入 S1 归档文档和台账。 [S1 收口](../test-evidence/t1-ota-v1.4-s1/20261204-S1-08-closure-and-S2-handoff.md)
- 复用已验证的 Ed25519 和本地文件读取原语，定义 Updater 专用包身份和验签入口。准入须绑定本地信任授权、独立 SemVer、精确源码与工件、全部 payload 摘要、checker 版本和兼容声明。正式归档按追加规则保存。业务 Stack 发布清单的验签成功仅证明其原合同，Updater 的宿主写权限需要独立匹配的授权。 [Updater 发布归档合同](../../infra/n3w-t1/updater-releases/README.md)
- 复用共享宿主锁和活动责任检查，覆盖认领前与切换前的重核。复核现有维护事务记录的适用性，使活动 Updater 维护在进程退出后仍阻止业务 OTA 启动。复用持久化、补验和恢复入口，不加入多组件协调器。以当前状态、授权、实测前代身份及可启动前代共同决定动作。
- 切换前在隔离环境验证候选、systemd 配套、正常/损坏/旧格式账本和现有只读协议。持久记录试运行责任后才允许切换，只有实际装载和自检通过才提交。切换、重启和回退路径必须保有能够独立读到维护记录、找到并启用前代的可信入口，覆盖候选根本无法启动的情况。确有活动恢复责任时继续阻止新写入。
- checker/status 附加判定失败时保留核心阶段。业务 OTA 的现有签名版本/能力条件保持有效，升级 Updater 后重新准备业务包。V1.4.1 §7 的受限在途修复须走独立签名、兼容性审查和受控恢复，常规入口遇到在途责任应拒绝。正式的实机自更新、故障注入、生产部署及发布需要各自授权。

UOTA-03 实施按 [UOTA-01 架构冻结](N3W_T1_UPDATER_SELF_UPDATE_UOTA_01_DESIGN_20261204.md)。冻结内容包括独立回退入口、首次迁移、双向互斥、文件与 IPC 边界及签名密钥隔离。

## 任务链

### UOTA-01 · 架构设计与计划

~~~text
TASK_ID=UOTA-01
GOAL=绑定 S1 精确候选、恢复包和已知宿主接口，冻结 S2 任务链以及独立切换、回退和互斥设计
PRECONDITIONS=S1-08 源码与实验室收口已归档
ACTIONS=只读复核 PR/分支、源树、工件、签名、互斥、账本、systemd 和恢复路径；复核现有安装器的保护及可复用原语；建立本计划和状态坐标
EXIT_CRITERIA=计划和状态对齐；精确基线、可复用逻辑和源码差距有证据；宿主实际装载和验收债务可追溯
EVIDENCE=UOTA-01 进场复核、基线测试和 v1.2 架构冻结台账
NEXT_TASK=UOTA-02
STOP_BOUNDARY=本任务只读核对源码及本地隔离测试，产品源码和实机运行状态无写入
~~~

### UOTA-02 · 签名包格式与本地信任根校验

~~~text
TASK_ID=UOTA-02
GOAL=把 Updater 候选字节、授权和兼容约束变成可独立验证的本地输入
PRECONDITIONS=UOTA-01 设计及基线已归档
ACTIONS=定义并实现独立 SemVer、追加式发布归档、严格清单和 Ed25519 验证；绑定候选 ZIP、PYZ、units、checker、schema、前代兼容性及信任策略；复用现有可信交付和验签原语
EXIT_CRITERIA=本地正例可验；篡改、错签、不可信签名、重放或降级、包与清单不匹配在任何宿主切换前被拒绝；验证入口与后续执行入口可对接
EVIDENCE=精确包合同、隔离签名样本、包字节摘要及定向测试
NEXT_TASK=UOTA-03
STOP_BOUNDARY=实验测试签名仅在隔离环境使用，正式签名及安装分别按授权
~~~

### UOTA-03 · 空闲准入、自检、原子切换与自动回退

~~~text
TASK_ID=UOTA-03
GOAL=由一个独立维护事务切换 Updater，并保住可验证和可启动的前代
PRECONDITIONS=UOTA-01 架构冻结已归档，UOTA-02 签名包和本地验证成立；试运行接通前证明独立底座、同公钥拒绝及水位已持久化
ACTIONS=集成共享互斥和持久维护责任；在候选启用前自检；以可恢复的持久顺序切换；核对真实装载与状态后提交；失败由可靠恢复入口启用并验证前代
EXIT_CRITERIA=活跃事务和坏账本 fail closed；一次授权只执行一个切换；候选启动前失败、启动失败及提交前中断可恢复；前代健康确认后才解除恢复责任；业务账本不被清除或误报
EVIDENCE=共享互斥、进程交接、前代保留、启动和回退单元/隔离证据
NEXT_TASK=UOTA-04
STOP_BOUNDARY=常规路径只处理独立 Updater 维护，不通过该路径执行在途修复
~~~

### UOTA-04 · 中断、坏包与旧账本模拟

~~~text
TASK_ID=UOTA-04
GOAL=验证可重入的中断恢复和旧版兼容边界
PRECONDITIONS=UOTA-03 定向回归通过
ACTIONS=在隔离环境模拟包错误、写入与切换中断、启动与自检失败、重启后的责任接续、重复请求、旧账本和状态解析异常；验证正常候选提交与业务重新准备
EXIT_CRITERIA=各中断点均能恢复已知安全状态或保留待恢复责任；已提交受保护；无虚构成功、授权重放或二次业务升级；S1 三组件关键回归通过
EVIDENCE=正负样本、故障矩阵、老版本状态与核心阶段兼容记录
NEXT_TASK=UOTA-05
STOP_BOUNDARY=模拟证据保留其隔离范围，真实宿主状态由后续验证取得
~~~

### UOTA-05 · 精确 CI 与复核

~~~text
TASK_ID=UOTA-05
GOAL=绑定签名候选、精确构建、适用 CI、回下载与源码复核
PRECONDITIONS=UOTA-04 适用模拟完成
ACTIONS=复核签名信任、切换恢复和兼容接口；运行仓库安全、源码和隔离回归；生成并回下载验证同一候选；按影响范围重验 S1 接口与三组件连通性
EXIT_CRITERIA=候选 commit/tree、工件 ID/摘要、测试和 CI 绑定一致；适用验证通过；跳过、环境和发布债务明示
EVIDENCE=独立复核记录、CI 作业、精确工件及台账
NEXT_TASK=UOTA-06
STOP_BOUNDARY=保留仓库的精确 CI 轮询边界；生产签名、合并与部署需要独立授权
~~~

### UOTA-06 · 备用 T1 预检及授权实机验收

~~~text
TASK_ID=UOTA-06
GOAL=在同一备用宿主核对最终候选的成功、失败与恢复边界
PRECONDITIONS=UOTA-05 候选已冻结；具备可用备用宿主和本轮适用授权
ACTIONS=先只读核对实际 Updater 版本、工件与能力、服务和活动责任；验证第一次切换与实际装载状态，验证坏包拒绝、可控失败回退与获准的中断场景；回读业务状态
EXIT_CRITERIA=实机事件与发布候选、前代和实际装载精确绑定；授权会在对应动作中一次消费；未授权或缺环境的场景明确保留为未验收和发布阻断
EVIDENCE=只读基线、独立授权、成功和失败回执、恢复后状态
NEXT_TASK=UOTA-07
STOP_BOUNDARY=只读预检与实机变更分开授权；未获准时停在实机写入前
~~~

### UOTA-07 · 收口与 S3 输入

~~~text
TASK_ID=UOTA-07
GOAL=复核 S2 受信自更新闭环，交接同一候选和适用边界
PRECONDITIONS=UOTA-05 候选证据和 UOTA-06 实际验收状态已归档
ACTIONS=复核正常、错误、中断及回退证据；核对业务升级前置条件与能力；更新 Current State、Index、KF 和台账；整理 S3 输入
EXIT_CRITERIA=签名和恢复的技术阻断已关闭；实机及发布债务可追溯；候选与已验收结论准确；下一阶段指向 S3
EVIDENCE=阶段收口、精确工件、版本能力和发布边界
NEXT_TASK=S3
STOP_BOUNDARY=不提前执行 R9 或 R10
~~~
