# S1-07 精确候选与实验室回归

2026-12-04（新加坡时间）。执行依据为主计划 v1.44 §5 S1-07、§5.1、§6，Git blob `fb565e7626a59b7e51f361fdd79d04eed58eae89`。记录范围为源码复核、非生产工件构建和隔离回归。

## 候选与证据绑定

| 对象 | 精确绑定 | 证据及复用范围 |
| --- | --- | --- |
| 实施候选 | PR #12 OPEN/DRAFT，`integrate/n3w-t1-ota-v1-4-s1-clean-successor-20261130`，commit `051ee767a901b52131386470ed8d5fa96a82d2f7` / tree `bdebd96a2dbdf603f1b6eceebc2f5835071a1d6a` | 本地干净检出、远端分支及 PR API 相符。 [PR #12](https://github.com/chrenguo-stack/HomeAssistant_Anti/pull/12) |
| PR API base 与远端 main | API base `36f9f344e7b2783cd65bad3add4b08abcd7dff78`。远端 main `92e90cb2a71e30a7d429538009fce5984a324c4c` | 两者仅差 `AGENTS.md` 和 `docs/development/local-ai-task-splitting-rules.md`。复核两边适用规则，源码和构建输入无此次 main 漂移。 [Git 比较](https://github.com/chrenguo-stack/HomeAssistant_Anti/compare/36f9f344e7b2783cd65bad3add4b08abcd7dff78...92e90cb2a71e30a7d429538009fce5984a324c4c) |
| S1-06 收口 | 固定证据提交 `aae9f61c0dd6e34e878fea66c570c77e52cd0d1a`，交接 `1ad184400add19cc0aced8556c2a66a25e1a3845` | 备用 T1 实测 Manager `fresh-051ee767a901` / HA `2026.10.4-5881590f` / Broker `2.1.2-3184566d`，宿主实装 R2 PYZ 来自 `0a70f10298f5ed333744d45dabfc0615bba74db7`，摘要 `5be82d4e9868fbcfc7ef63c991c06152c43ae6e227b4ce9dc036d25f3e756c28`。产品 head 含之后的 HA 提交接受组合修复，实测范围限 S1-06。 [收口证据](https://github.com/chrenguo-stack/HomeAssistant_Anti/blob/aae9f61c0dd6e34e878fea66c570c77e52cd0d1a/docs/test-evidence/t1-ota-v1.4-s1/20261204-S1-06-manager-https-channel-verification.md) |
| Manager 构建配置 | Dockerfile blob `6486ff5fbcc23536676a48f36d67e4e0d364900a`，pyproject `48c271cdeb7ba7a8b25f8fd2807d845f42c2c069`，fresh workflow `5d05059548b434f8aa073001ada3aaf148fa96fe`，Compose `8c469fd0d2fcaea52733d68c5799e95bf5001ecf`，image lock `38199c3ada6ec5acdb381055bf91049c05fa498d` | 原生 Ubuntu 24.04 ARM64、CPython 3.11.18、Docker 28.0.4、Buildx 0.39.1、构建解析的 `python:3.11-slim` digest `sha256:7032841967d07aa3353905945dc186901c89b6b319c61425f4439f677a4a8a34`、pip 26.3。已归档产物以字节绑定，基础镜像标签及依赖解析有浮动。 [原生构建作业](https://github.com/chrenguo-stack/HomeAssistant_Anti/actions/runs/47130926214/job/144340074710) |
| Manager ARM64 OTA | `fresh-051ee767a901`，CI Docker ID `sha256:044590a75c8e307aae23af8ed8c5fa7b33f1e3ce32550a9f566dc4fa80007d83`，ZIP `15733014507` SHA-256 `5929b89197feb402961d092ddaa15b57fb8dedb65171be4715a0716a71d49a15`，TAR `a1f74c7c21bec398fa63493182d61321f1548381d803fc7d3884a641fd7e24d8`（62,982,656 字节） | 同一构建作业内回下载校验 TAR、恢复清单和入口成功，S1-06 Mac 独立复算。仓库冻结兼容例 `fresh-44e7d7472714 → fresh-1cae18039eee` 属 KF-144。S1-06 只证明 `fresh-592bdeb15b49 → fresh-051ee767a901` 的指定前代及同伴。 [Manager 工件](https://github.com/chrenguo-stack/HomeAssistant_Anti/actions/runs/47130926214/artifacts/15733014507) · [KF-144 CI](https://github.com/chrenguo-stack/HomeAssistant_Anti/actions/runs/47130925799) |
| 三镜像前代材料 | `15737700183` ZIP `91dfa9ad12966babf06bab01b16aa5215961cb858d20ce35dd2bc0ea24cd63ba`，Manager 同上，HA 2026.10.0 TAR `cde455030ef0e6894b398691b5ed0e799083e4fa7eae6c127c8700595cf785f8`，Broker 2.1.2 TAR `159ee5d613b071c5a453bf9b6c93d1e772b611a17f4743b3fdd2abb7b9ca6ab8` | CI `verify-uploaded-artifact` 回下载通过。HA、Broker 均为迁移前代镜像。Fresh bootstrap `15734849855` ZIP `5531fa7e2bd34fbf83c7c8834bafb885852be66991a860111fcc2d3b62822b1e` 的 Manager CI ID 为 `sha256:025cea458dc52f26a384bc454261cd4a256d1a4448bb770fd174a9bb7c3a11ff`，须保持独立工件绑定。 [三镜像回下载](https://github.com/chrenguo-stack/HomeAssistant_Anti/actions/runs/47130926214/job/144342959738) · [Fresh bootstrap](https://github.com/chrenguo-stack/HomeAssistant_Anti/actions/runs/47130926112) |
| HA ARM64 目标 | `2026.10.0-0c73235a → 2026.10.4-5881590f`，`IMAGE_ONLY_V1`。冻结 TAR `eba1da958fc9c759c30d1cb34445c364e895bcd8d5e6c0d8392ab6849ece9973`，上游 ZIP `13391983948` `df95749cec1e48796d2cf3241d19739601fe7be78c48638284d10eec786e4fd2`，兼容审查摘要 `8b02e9bb0143fc4fc7900c4c0e4c52b27f92725cd41f1f03b82ba67ffb9e0267` | CI exact-binding 下载并验证前述冻结 TAR。本轮独立核对 OCI manifest `sha256:5881590fca108a6e6b5eb9fff1718baeddda9d6dd5b52d1594e3386fe33b4d66` 与 config `sha256:59160fc724d82aa83186f577f46aa8c8abe40af4052502eb32b621943582a5f6`。2026.11.0 的实体注册表语义迁移在本迁移合同之外。 [HA exact-binding](https://github.com/chrenguo-stack/HomeAssistant_Anti/actions/runs/47130926045/job/144340864869) |
| Broker ARM64 目标 | `2.1.2-3184566d → 2.1.4-5d96ab48`，`IMAGE_ONLY_V1`。OCI manifest `sha256:5d96ab48dab65f1198659af538139d999ab474dd78ee1c231ffff0f4d52552e0`，config `sha256:7242e9c4722390ce92de3f4a9fb4f21ae8b2d4ed27783f4613d431d128f3af3f`，TAR `e20fd5e3abbc9715d82a8f5d3821e746d71ef1b530e3b146053423e8bb133a8c` （27,893,760 字节） | 使用 BOTA-07 固定导出器 `bc6126c700c35686735a9024c31cb601a8922034` 重建，冻结摘要和大小匹配，portable parser、Docker load 与 ARM64 config ID 核对通过。兼容审查 `bdfb41cf68a759b474436e84ff8940ec7844e094222a099c1edf9191b3a5998d` 声明无需数据库或配置迁移，独立测试保留既有模板收敛和回退。 [Broker 冻结证据](../../development/N3W_T1_BROKER_OTA_V1_3_BOTA07_READONLY_PREFLIGHT_CLOSURE_20261127.md) |
| HA 恢复 PYZ 与安装清单 | ZIP `15734243362` `eb45cabfb0befe4a3e8a8302f378523e16290d856ec2d1dc59e49e6dd802f4dd`，`ha-recovery.pyz` `289ad52f0466f22214cb7464a5b721782ee99e51bf2a4def62c8e62f8f1a2aba`，`manifest.json` `bbf8a3b85b4866147acf5584a7a5bb53c628e2054db6bb4d4d3f8c8d73f1d711` | CPython 3.12.14 从精确 Git 源码重建两遍，构建输出逐字节一致。manifest 的 13 个文件摘要、PYZ 内模块对 Git 字节及 `python -I` 帮助和 `MANAGER_RECOVERY_GUARD_V2` 通过。 [恢复包](https://github.com/chrenguo-stack/HomeAssistant_Anti/actions/runs/47130926045/artifacts/15734243362) |
| systemd 单元及 drop-ins | 启动服务 `228ed9e8d5dea24f2a8b22e2be3f23b348156cded5ae78402ce362f9ee1957c1`，重试服务 `9dfc2f62e243eac5406c1ed9832b6c511ec397340030b4638c4678472f5a017a`，重试 timer `28463790f935361a0b53935a2ef68620178c2b90cfbfafa209bbea1024660f8f`，IPC service `101ae89088bf5749e3ec97e853e5c994f2622ac3b72826aba65d89c52a3c4538`，IPC socket `3fe49568640fcd84b53e0b20b1c225b678855fbd28993adabab0fb9048cd5c49` | 五个 unit 在无网络容器内经 `systemd-analyze verify` 通过。三个 drop-in（Broker activation、证书生命周期、HA application activation）分别为 `505345c5749906919542df4746c19a4c74f3ba6ddd9ace91e53ce32ca299bfdc`、`a2b1c31276986d1bfb6f46e6e016663cf95fdf7ad30558c5444f53d187954e20`、`56122da602fb46af0b3fba6b839dab9cd7ac54905b163a6ed18e124fc14910e2`。哈希来自同一恢复 manifest，本轮未安装到宿主。 [单元源码](https://github.com/chrenguo-stack/HomeAssistant_Anti/tree/051ee767a901b52131386470ed8d5fa96a82d2f7/infra/n3w-t1/systemd) |
| 签名发布清单 | S1-06 序号 5 发布 manifest SHA-256 `8fa38363cc0f905af9b9c3dbc5ffd21950ded55b8d8839cbe18696d454db6d19`，运行接受组合 `0.0.6` release ID `9368976c0ff9692e63859f365d2bde3782c29700e03f1b295bbda6b6aff2e29d` | S1-06 的历史签发和已消费授权证据。S1-07 本轮使用合成签名和测试授权复核合同。新候选发布清单、现场高水位与部署授权仍待绑定。 [S1-06 签包](https://github.com/chrenguo-stack/HomeAssistant_Anti/blob/aae9f61c0dd6e34e878fea66c570c77e52cd0d1a/docs/test-evidence/t1-ota-v1.4-s1/20261204-S1-06-manager-mac-signing-preparation.md) |

## 独立复核与隔离回归

固定源码上复核三组件入口至共享锁、验签和 INSTALL 重核、持久事务、恢复与启动门，重点对照 §5.1。比较备用机 R2 与本 head 后单独复核 HA 已提交组合投影，封存证据保留两条谱系。公共仓库安全扫描为 PASS。

- Manager 回归核对共享锁内的本地准入和持久提交，Broker 核对 PREPARE 与 accepted INSTALL 的状态分离及前代身份补验。 [Manager V2 源码](https://github.com/chrenguo-stack/HomeAssistant_Anti/blob/051ee767a901b52131386470ed8d5fa96a82d2f7/tools/n3w_t1_core_updater_v2.py) · [Broker 源码](https://github.com/chrenguo-stack/HomeAssistant_Anti/blob/051ee767a901b52131386470ed8d5fa96a82d2f7/tools/n3w_t1_core_updater_broker.py)
- HA IPC 阻止待投影的已提交账本被新 PREPARE 覆盖。安装入口和恢复定时器补记接受组合，以原签名 pin 和三个组件的实测身份为准。 [HA IPC](https://github.com/chrenguo-stack/HomeAssistant_Anti/blob/051ee767a901b52131386470ed8d5fa96a82d2f7/tools/n3w_t1_core_updater_ha_ipc.py) · [HA 接受组合](https://github.com/chrenguo-stack/HomeAssistant_Anti/blob/051ee767a901b52131386470ed8d5fa96a82d2f7/tools/n3w_t1_core_updater_product_intent.py)

| 判据 | 本轮证据 |
| --- | --- |
| Manager、HA、Broker 独立更新、回滚、中断及数据保护 | 现有组件引擎的隔离模拟与故障 fixture 通过。Manager 数据备份、恢复和恢复后不重放，HA R2 数据快照、介质和启动重入，Broker B4/B9 及 held-back 状态分别验证。生产联机、物理拔插及实际断电未执行。 |
| COMMITTED 保护 | Manager 通用和旧入口的 durable-commit 回归覆盖状态读取或结果层故障，Broker 覆盖提交后启动及结果失败，HA 覆盖持久终态、随后的准备中断及提交组合补记。 |
| A 成功后 B 失败 | `test_broker_failure_preserves_committed_manager_image_ledger_and_new_data` 独立验证 Manager 已提交后 Broker 回退仅影响 Broker，保留 Manager 镜像、账本与新增数据。HA P3 fixture 验证 HA 的定向切换和同伴隔离。 |
| 离线 INSTALL | 三组件断开渠道后重核本地签名、组合、前代/同伴、目标、执行器、恢复点、容量及单次授权。重核失败在停服前拒绝，目标健康通过后才持久提交。 |
| Broker PREPARE 拒绝及 INSTALL 后故障 | 前者进入 `PREPARE_REJECTED` 且不消费 INSTALL。已接受 INSTALL 后的可证明失败进入恢复。身份或健康证据不可用时维持待验证，B4 拒绝把缺证据标成已回滚。 |
| 旧版恢复后跨进程补验 | Manager、HA、Broker 的重入 fixture 验证恢复后持续取证，缺证据期间不重复停服/恢复/消费授权。覆盖 HA 使用实测三组件核对补记接受组合的 5 个情形。 |
| 自然正式 MQTT 与探针非干扰 | 固定 head 的 `isolated-runtime` 作业用真实 HA、Mosquitto 及 Manager test image 证明自然消息、身份隔离、retain 和 HA Recorder 护栏。AMD64 隔离证据仅用于该机制。本轮在同一 head 复跑 attempt 2，确认构建临时包和探针回归步骤均成功。 [独立复跑](https://github.com/chrenguo-stack/HomeAssistant_Anti/actions/runs/47130925818/job/144849387470) |
| Docker 与兼容 | Docker image-ID release 回归另行启用，1 项通过。HA 精确 target-binding 与 Manager KF-144、冻结 pre-U1 CI 为历史包兼容补齐对应检查。 |

本地独立运行 697 项 OTA 软件回归通过，2 项跳过、2 项未选。385 项核心回归（其中另有 1 项跳过）和 55 项 Manager 入口回归为重叠子集。Manager 全量 1,571 项通过，1 项 C++ 实验目标未运行。隔离源码回归验证契约、重启模型和组件边界，Docker 探针证据见固定 CI。相关 CI 见下表。

| 精确 head CI | Run / job | 结果 |
| --- | --- | --- |
| 公共仓库安全、当前权威、快速合同、T1 部署门禁 | `47130926351/144340075460`、`47130926046/144340074991`、`47130926026/144340073814`、`47130926388/144340074969` | PASS |
| Manager A-to-B | `47130925799`，`source` `144340074031`，`kf144-manager-successor-package` `144341072484`，`exact-manager-slice` `144341072859`，`pre-u1-v2-simulation` `144343007542` | PASS |
| HA 源码和冻结目标 | `47130926045`，`source` `144340073973`，`exact-binding` `144340864869` | PASS |
| 独立 HA exact-artifact | `47130925882`，`source` `144340074225`，`exact-artifact` `144340289075` | source PASS，exact-artifact SKIPPED（仓库已存在冻结 target） |
| 原生 ARM64 与回下载 | `47130926214`，`exact-three-image` `144340074710`，`verify-uploaded-artifact` `144342959738` | PASS |
| Fresh bootstrap 部署包 | `47130926112`，`deployable-payload` `144340074467` | PASS |
| HA / Manager / Broker 隔离 MQTT | `47130925818`，首次 `144340074253`，复跑 `144849387470` | 两次 `isolated-runtime` PASS |
| Broker ingress、M2 私有 Mosquitto、DynSec | `47130925828`、`47130926133`、`47130925899` | 各相关 job PASS |
| Manager 通用 CI / 其他 | `47130926121` 的 `test` 成功，`n3w-phase3-cross-language` 跳过。 `47130925929` 的 scope、validate、esp32-c6-board-targets 成功。 | 板卡 job 为 CI 编译证据。 |

## 未执行、初次失败与发布阻断

- 全量 tools 探路运行得到 2,329 PASS、33 FAIL、6 SKIP。涉及权限、旧历史 fixture、绝对 Docker 路径、sudo 及未注入 CI 工件等。首次 Manager 全量 1,534 PASS、37 FAIL、1 SKIP，37 项均在临时目录护栏失败。改用 `umask 022` 和系统临时目录重跑适用范围取得上述结果。旧 pre-U1 包依赖 CI fixture，Compose hybrid 的原测试硬编码 `/usr/bin/docker`，本机 Docker 在 `/usr/local/bin/docker`。其同 head 的 `pre-u1-v2-simulation` 和 HA `source` CI 均有成功记录。冻结 HA 原件和 Docker image-ID 用例在通用本地运行跳过，分别使用 exact-binding CI 和独立启用后的本地 Docker 结果。全仓库探路结果为 FAIL。
- 本地 Buildx docker driver 不支持该 TAR 导出且未提供 ARM64 执行平台。使用已验证的原生 ARM64 CI 工件作为原生构建证据。本地完整三服务运行的 HA 镜像拉取遇到 Docker VFS 空间上限。临时 Manager AMD64 测试镜像经挂载会话 CA 的 Dockerfile 构建成功。三服务实际回归由同一源码的 Actions attempt 2 完成。
- Actions 元数据与 CI 回下载证据成立。云内下载原始 Manager ZIP、HA 恢复 ZIP、三镜像 ZIP 和上游 HA ZIP 的存储重定向被拒绝。环境变更确认未完成，当前云会话仍缺这些 ZIP 的独立字节复算。Repo 中现有签包历史保留。
- 实装到备用 T1 的 R2 和本候选存在 HA 接受组合同步差异。发布清单、现场高水位、前代及同伴、恢复入口、精确工件的实机行为、真实 USB/板卡/电源和生产批准仍是发布边界。S1-07 状态为 `IN_PROGRESS_BLOCKED_EXACT_ARTIFACT_REVERIFY`。补齐云内原件复算及其绑定结论后，再验收 S1-07。

- 最初以交接树作归档父提交时，公共仓库扫描命中九个历史 ZIP 路径。最终归档采用已通过安全扫描的精确实施头为父提交，携带适用的交接文档及台账。原交接树和产品实施引用保留。


### 放行后的云实例复测

- 收到两处存储域名已放行的更新。当前选定实例报告生效规则仍为 revision 1，两个域名均未出现在该实例的生效规则里。两处独立的 HTTPS CONNECT 和四个工件的实际下载请求仍返回代理 403。请求将相同放行同步至当前实例，环境工具返回确认未完成，设置未改变。
- GitHub API 仍可读到四个冻结工件。四者均未过期，ID、归档字节数和 GitHub 报告的摘要与绑定记录一致。PR #12 仍为 OPEN/DRAFT，实施 head、远端 main 和 PR API base 均与首轮一致。原始 ZIP 字节复算继续阻塞。证据为 `EV-20261204-020`。

- 再次复测已确认新环境版本发布成功，但当前运行实例仍绑定旧版本，生效规则仍为 revision 1。两处 HTTPS CONNECT 和四个工件下载仍返回 403。尝试应用会话级变更后，环境工具报告确认未完成。证据为 `EV-20261204-021`。


### HA 恢复包原件通过，另外三份继续待验

新实例操作员回报 HA 恢复 ZIP 的字节复算通过，并在该实例验证了 `EV-20261204-022` 的台账。当前工作区和远端台账未找到该原始条目，保留其编号。本会话重新取得了同一份 HA 恢复 ZIP，并按 GitHub 工件 ID 和冻结 SHA-256 独立复算后将结果登记为 `EV-20261204-023`。PR #12 保持开放草稿，候选 head、PR API base 与远端 main 的实查值均与候选表一致。

| 工件 | 原件复核结果 |
| --- | --- |
| HA 恢复包 `15734243362` | **PASS**。通过 GitHub 连接器取回 180,758 字节的原始 ZIP。ZIP、安装 manifest、PYZ 和 manifest 引用的全部 13 个文件的 SHA-256 均匹配。ZIP 文件集合与 manifest 一致，CRC 检查通过。 |
| Manager `15733014507` | **STOP**。当前实例的 Actions 下载重定向仍返回代理 403。GitHub 连接器可取回该工件的文件引用，62,684,080 字节超过云实例文件传输上限 32 MiB。文件引用的 HTTPS 路径在当前实例也未完成传输。 |
| 三镜像包 `15737700183` | **STOP**。当前实例的 Actions 下载重定向仍返回代理 403，2,539,094,486 字节超过 GitHub 连接器报告的 512 MiB 工件上限。 |
| 上游 HA `13391983948` | **STOP**。新实例操作员回报下载时收到 GitHub API 404。本会话在原仓库的 run 和单件元数据中都查到该工件，未过期，大小 835,314,025 字节，GitHub 报告的摘要与冻结记录一致。当前实例的直连下载重定向返回代理 403，连接器下载超过 512 MiB 工件上限。 |

原始 ZIP 独立复核进度为 **1/4**。新实例已报两个存储域名出现在生效规则里，该实例代理拒绝的具体原因待查。当时 S1-07 为 `IN_PROGRESS_BLOCKED_EXACT_ARTIFACT_REVERIFY`，另外三个原始 ZIP 的处置见 `EV-20261204-024`。


## 原始 ZIP 复算闭环与 S1-07 实验室验收

云实例用完整 GET 重试时，三份 ZIP 的重定向仍返回 403，实际读取均为 0 字节。随后在独立验证分支上启动 GitHub Actions `47299710582`。作业仅持有 Actions 和内容读取权限，按冻结的工件 ID、源 run、源 head、长度及 SHA-256 校验原始 ZIP，并独立校验包内关键文件的字节摘要。作业源码为 `d3291ca0da17b654a649387e8662690981ca7fce`。 [工作流运行](https://github.com/chrenguo-stack/HomeAssistant_Anti/actions/runs/47299710582) · [验证入口](https://github.com/chrenguo-stack/HomeAssistant_Anti/blob/d3291ca0da17b654a649387e8662690981ca7fce/.github/workflows/n3w-t1-fresh-install-exact-arm64-ci.yml)

| 原始 Actions ZIP | 实际复算结果 |
| --- | --- |
| Manager `15733014507` | PASS，62,684,080 字节，ZIP `5929b89197feb402961d092ddaa15b57fb8dedb65171be4715a0716a71d49a15`。内部 Manager TAR、恢复 manifest 和 PYZ 摘要均匹配。 [作业](https://github.com/chrenguo-stack/HomeAssistant_Anti/actions/runs/47299710582/job/144927909483) |
| 三镜像 `15737700183` | PASS，2,539,094,486 字节，ZIP `91dfa9ad12966babf06bab01b16aa5215961cb858d20ce35dd2bc0ea24cd63ba`。Manager、HA 前代和 Broker 前代三个 TAR 摘要均匹配。 [作业](https://github.com/chrenguo-stack/HomeAssistant_Anti/actions/runs/47299710582/job/144927909939) |
| 上游冻结 HA `13391983948` | PASS，835,314,025 字节，ZIP `df95749cec1e48796d2cf3241d19739601fe7be78c48638284d10eec786e4fd2`。内部 HA 目标 TAR.GZ 摘要匹配冻结清单。 [作业](https://github.com/chrenguo-stack/HomeAssistant_Anti/actions/runs/47299710582/job/144927909886) |
| HA 恢复包 `15734243362` | PASS，180,758 字节。沿用本会话已经独立复算的 ZIP、manifest 及 13 个文件的结果 `EV-20261204-023`。 |

四份原始 ZIP 字节复算完成。主计划 v1.44 下的独立源码复核、适用构建和 CI、实验室回归与原件绑定齐备，S1-07 通过限定范围的实验室验收（`COMPLETE_SCOPED_LAB`）。S1-08 可进入阶段验收。先前记录的实机、发布清单、现场高水位和授权要求继续作为发布阻断。云实例的原件下载限制继续作为环境问题记录。


`TEST_EVIDENCE_IDS=EV-20261204-014,EV-20261204-015,EV-20261204-016,EV-20261204-017,EV-20261204-018,EV-20261204-019,EV-20261204-020,EV-20261204-021,EV-20261204-023,EV-20261204-024,EV-20261204-025,EV-20261204-026`
