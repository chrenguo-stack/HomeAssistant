# UOTA-06 · 首次迁移精确构建与隔离复核

2026-12-05（新加坡时间）。评审分支从 S2 集成分支交接提交 `9c7b5a649469f5f406af9691e1490723db81edbb` 建立。离线源提交 `4b5516badb86a8dfd9760b2f2b7a081809d26f6d`，树 `2612ee36ecdb1a79cdb0d02fcff8f5b0b8b41568`。备用 T1 的 R2 和 12 项文件使用既有操作员回执。 [交接现场证据](20261205-UOTA-06-spare-payload-match-and-migration-scope.md)

```text
STATUS=REVIEW_ONLY
PHYSICAL_USE_READY=false
PRODUCTION_AUTHORITY=false
```

| 工件 | 精确绑定 | 用途与复核 |
| --- | --- | --- |
| 兼容前代 `0.1.0` | 源 `4b5516badb86a8dfd9760b2f2b7a081809d26f6d`。该提交的原恢复构建器生成普通 13 载荷 ZIP。内层 `bridge.zip` SHA-256 `ed95076c03532548e40764fa0fba3a55bf66ac40e1b7675d392b4f59704ebec3`，清单 `28dec8900b5a939704a5e0b587caf3632612a769b85b12b44af4d493bb068e06`，PYZ `4ee7ae91f7d08012d9f164e7982da1403d57354e8b40b5da2b87f6553e628c4c`。 | 接管 IPC、兼容既有回执与守卫，作为后续试运行独立回退目标。与冻结候选逐模块比对，差异限于业务写入门禁；试运行准备逻辑沿用已修复版本。 |
| 首次迁移执行器 | 源同上。通过 `experiments/n3w_t1_updater/build_migration.py` 确定性封装。独立 `migration.pyz` SHA-256 `01581b572ca1bdafa18a4ebe031e8dc7998a56ceed6dc3e2cc7567aa50fba5c9`，`migration.zip` `a265568f181c7842bb0e3caceb9cfe17fdc93e1e3c0aa519941e2fe5f5008169`，其清单 `4a2c088876255ca0e8ec740fdf97adc73399a362d97b5e2c407fce57b8632afe`。 | 独立执行 `plan`、`apply` 和 `rollback`。受保护的一次认领绑定备用机、开机身份、空闲与业务快照及精确工件。失败可用同一执行器恢复保全 R2 和原 OTA IPC。 |
| 独立底座 | 源 `80e45af247bf260c2bd54e51acb7689a93d7bdeb` 的 `--updater-bootstrap`。直接纳入原始工件 `15860198124` 内的 `bootstrap.zip`，SHA-256 `83a469085a263adbba3f178932e3ade4fbafd26609f7b9ccf8aabb77fee9a9c2`，清单 `65dd3db1ca66434ecf8fbfd9898841d9f758567a2799724d2455c935072e3bf5`，启动器 `5be405c104cd1c72aaf21ab788666ceec77b10eca15fbe29d8776bb2e8b09e26`。 | `gh.n3w-t1-updater-bootstrap-install/1` 单独登记启动器、恢复 service 与 timer，普通恢复 ZIP 仍为 13 件和一份清单。 |
| 冻结试运行候选 `0.2.0` | 源 `80e45af247bf260c2bd54e51acb7689a93d7bdeb`，原始 Actions 工件 `15860198124`，外层 SHA-256 `1871eaf5b1ea3a52d2ecf2e85a4210b812ed6759f5a42dfc58e9d17a94c431ce`，普通内层 ZIP `a68b2f6a572b8287a07318e18fb69a3633ed70e66528c40bc5d6975aa2820f1b`，PYZ `3f3d275d7e2839fe29d06ce4b69603d2a60339ad0768fce4357cb32d3db8fa05`。 | 原件、源码和原实验验签回执 `15861921743` 均复验。隔离试运行用新的短时实验签名将同一冻结 ZIP 绑定到本次前代。 [UOTA-05 原验收](20261205-UOTA-05-exact-candidate-review.md) |
| 原 R2 | 源 `0a70f10298f5ed333744d45dabfc0615bba74db7`，使用该提交自己的构建器，PYZ SHA-256 `5be82d4e9868fbcfc7ef63c991c06152c43ae6e227b4ce9dc036d25f3e756c28`。 | 首次迁移前的恢复点。现场 12 项配套文件均已归档匹配；隔离里重建原件并与兼容前代和冻结候选逐字节对照。 |

## 首次迁移和签名试运行的边界

- `plan` 完成只读预检和授权输入计算。执行器随后在共享宿主锁内复核空闲状态并持久认领，再读回独立 R2 原件。版本槽位、已接受状态和底座登记均先于固定入口替换。兼容前代在迁移未验收时拒绝新业务写入和新试运行认领。
- 固定入口替换前停止旧 OTA IPC。重载单元、启用独立定时恢复及 IPC 接管后复核实际进程、监听 FD、Manager UID 回执、三项启动守卫和四份原业务账本。固定入口持久化失败或首次迁移未验收时，`rollback` 在新进程中用已认领记录恢复 R2 原字节与原 IPC。进程退出时仍保有恢复责任。成功迁移的重复读回保持同一前代。
- 签名试运行使用独立 Updater 信任与限时授权。试运行前落盘一次认领和高水位。候选无法启动或已认领试运行被中断时，冻结底座可独立选择兼容前代。回退保留 `0.2.0` 高水位和本次试运行授权摘要，重复提交被拒绝。

## 离线验收结果

| 验证 | 结果 |
| --- | --- |
| 定向单元与兼容回归 | 461 项通过。 |
| 首次迁移 | 正常迁移、重复读回和错授权/漂移拒绝通过。对认领、R2 保全、槽位、激活记录、启动器暂存与替换、恢复单元启用、IPC 重启和回退中断共九处执行真实 `SIGKILL`。新进程以模拟变化的启动身份重试原子回退，核对 R2、原 IPC、旧账本和 12 个文件。另覆盖启动器目录同步失败后的自动还原。 |
| 签名试运行 | 候选缺失、`ARMING` 中断、`SWITCHING` 中断、候选槽位目录失败重试均通过。回退保持兼容前代、`0.2.0` 水位和签名授权摘要。同一公钥、无效业务来源和无效业务序列被拒绝。 |

## 离线验证口径

- 原始 Actions 两份 ZIP 按归档 ID 下载，复算长度和 SHA-256、检查 CRC 与精确成员，用回执公钥验证原实验签名。以冻结源重建两种内层 ZIP 与归档逐字节比对。迁移组独立构建两次；单独的标准库读取器重新核对每个源码成员、12 个旧文件、版本槽位和所有清单。
- 断网容器使用真实 PYZ、文件、`fsync`、原子替换、Unix socket、继承监听 FD、Manager UID 和实际 `SIGKILL`。systemd 命令和三项业务镜像观测使用适配器，开机身份变化通过可控输入提供。另用 `systemd-analyze` 对独立恢复 service/timer 与旧 IPC service/socket 做语法核验；真实 systemd 调度、物理断电、备用 T1 业务镜像与 Docker 路径由实机门禁验证。
- 容器首次启动遇到 VFS 空间不足，改用锁定摘要的 Python slim 基础镜像。首次探针发现严格 umask 不允许 Manager UID 读取工件，构建器明确设定公开执行器与工件目录权限。直接的 systemd 语法核验因沙箱 `/run` 只读而停止，使用独立运行目录复核。
- 本机工程验证只使用实验密钥，迁移与签名试运行的现场授权分别办理。恢复执行器、ZIP、清单和外层传输摘要均需在 Mac 校验；获准后在现有 SSH 会话对同一备用 T1 执行。现场采样需重新绑定设备、R2、12 个文件和空闲状态。UOTA-07 继续等待 UOTA-06 实际验收。



## GitHub 原件与 Mac 校验

源提交 `4b5516badb86a8dfd9760b2f2b7a081809d26f6d` 的 GitHub 构建作业重新构建两次，发布原始外层 ZIP 工件 `15869916613`。下载原件长度为 409,971 字节，外层和三件内部文件均经重新复算并与云端构建逐字节比对。 [构建作业](https://github.com/chrenguo-stack/HomeAssistant_Anti/actions/runs/47389947655/job/145240307458) · [原始工件](https://github.com/chrenguo-stack/HomeAssistant_Anti/actions/runs/47389947655/artifacts/15869916613)

独立 GitHub Runner 完成原始 ZIP 回验、12 项配套文件复核、四个 systemd 单元的语法检查和全部 16 个断网场景。回下载证据工件 `15869289264`，原始 ZIP 长 7,555 字节，SHA-256 为 `a880a14af362b5922b1aa775c121c6449e97ad3426d24d29ad4309a163fac86b`。绑定 JSON 与云端独立读取器逐字段相同，16 条末行回执均为 `PASS`。 [独立复核作业](https://github.com/chrenguo-stack/HomeAssistant_Anti/actions/runs/47389947655/job/145240462220) · [证据原件](https://github.com/chrenguo-stack/HomeAssistant_Anti/actions/runs/47389947655/artifacts/15869289264)

进入经授权的现场窗口前，在 Mac 上下载并校验。以下命令只在 Mac 写入临时目录。

```bash
(
  set -euo pipefail
  cd "$(mktemp -d)"
  gh api repos/chrenguo-stack/HomeAssistant_Anti/actions/artifacts/15869916613/zip > actions-migration.zip
  shasum -a 256 -c <<'SHA256'
d4a9caa88b55990996a4bdcb3c22478fb1edfa8ff7471d0ba5798b71d6fe02a0  actions-migration.zip
SHA256
  unzip -q actions-migration.zip
  shasum -a 256 -c <<'SHA256'
01581b572ca1bdafa18a4ebe031e8dc7998a56ceed6dc3e2cc7567aa50fba5c9  migration.pyz
a265568f181c7842bb0e3caceb9cfe17fdc93e1e3c0aa519941e2fe5f5008169  migration.zip
4a2c088876255ca0e8ec740fdf97adc73399a362d97b5e2c407fce57b8632afe  manifest.json
SHA256
  pwd
)
```

备用 T1 从已核验的 Mac 会话通过 SSH 接收工件。在重新比对并获准执行时，将执行器和包放在根权限控制的独立目录，使 Manager UID 可读取公开执行器。以 `/usr/bin/python3 -I` 运行执行器，按上表固定迁移清单摘要。先取得 `plan` 的现场回执，再另行绑定一次性迁移授权。后续签名试运行重新办理独立授权。

`TEST_EVIDENCE_IDS=EV-20261205-016,EV-20261205-017,EV-20261205-018,EV-20261205-019,EV-20261205-020`
